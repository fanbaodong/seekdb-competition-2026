#!/usr/bin/env python3
"""Compare materialized compound indexes with full scans before/after DML.

Only fts_secondary_prefix_regression is recreated. Requires a dedicated seekdb
instance and PyMySQL. The scan is an independent oracle for index-build order;
--reference additionally compares all exact output digests with an older binary.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random

import pymysql


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port', type=int, default=2895)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--reference', type=Path)
    args = ap.parse_args()
    rng = random.Random(20261102)
    words = ['', ' ', 'A', 'a ', 'á', 'Ä', 'resume', 'résumé', 'ß', 'ss',
             '\x00', '\x01', '\x1f', '数据库', '数据', '😀', '😁',
             '12345678', '12345678 ', '12345678\0', '12345678á',
             '共同前缀超过八个字符的第一种', '共同前缀超过八个字符的第二种']
    binary = [b'', b'\0', b'\0\0', b'\0\0\1', b'\xff', b'\x80',
              b'common\0prefix', b'prefix' + b'\0' * 10,
              b'prefix' + b'\0' * 11, b'prefix' + b'\0' * 10 + b'\1',
              bytes(range(32)), b'\xff' * 16, b'\xff' * 17]
    rows = [(i, words[i % len(words)], words[rng.randrange(len(words))],
             binary[rng.randrange(len(binary))],
             (i.to_bytes(8, 'big') * 3)[:i % 25]) for i in range(4096)]
    rng.shuffle(rows)
    report = []
    conn = pymysql.connect(host='127.0.0.1', port=args.port, user='root',
                           charset='utf8mb4', autocommit=True, read_timeout=180)
    with conn.cursor() as cur:
        cur.execute('SET ob_query_timeout=180000000')
        cur.execute('DROP DATABASE IF EXISTS fts_secondary_prefix_regression')
        cur.execute('CREATE DATABASE fts_secondary_prefix_regression')
        cur.execute('USE fts_secondary_prefix_regression')
        for nullable in (False, True):
            table = 'nullable_rows' if nullable else 'nonnull_rows'
            cur.execute(f'CREATE TABLE {table}(id INT PRIMARY KEY, '
                        'v VARCHAR(128) COLLATE utf8mb4_general_ci, '
                        'w VARCHAR(128) COLLATE utf8mb4_general_ci, '
                        'b VARBINARY(64), c VARBINARY(64))')
            data = [(i, v, None if nullable and i % 19 == 0 else w,
                     None if nullable and i % 23 == 0 else b, c)
                    for i, v, w, b, c in rows]
            for start in range(0, len(data), 256):
                cur.executemany(f'INSERT INTO {table} VALUES(%s,%s,%s,%s,%s)', data[start:start+256])
            indexes = [('vb', 'v,b,id'), ('bv', 'b,v,id'),
                       ('vw', 'v,w,id'), ('bc', 'b,c,id'),
                       ('vw_desc', 'v DESC,w DESC,id'),
                       ('vb_mixed', 'v,b DESC,id'),
                       ('bv_mixed', 'b DESC,v,id')]
            for name, keys in indexes:
                cur.execute(f'CREATE INDEX secondary_{name} ON {table}({keys})')
            for phase in ('built', 'updated'):
                if phase == 'updated':
                    cur.execute(f"UPDATE {table} SET w='résumé ',b=UNHEX('00000001') WHERE id%13=0")
                    cur.execute(f'DELETE FROM {table} WHERE id%41=0')
                    cur.executemany(f'INSERT INTO {table} VALUES(%s,%s,%s,%s,%s)',
                                    [(5000+i, v, w, b, c) for i, v, w, b, c in rows[:257]])
                for name, keys in indexes:
                    projection = 'id,HEX(v),HEX(w),HEX(b),HEX(c)'
                    scan = f'SELECT /*+ FULL(t) */ {projection} FROM {table} t ORDER BY {keys}'
                    index = f'SELECT /*+ INDEX(t secondary_{name}) */ {projection} FROM {table} t ORDER BY {keys}'
                    cur.execute(scan)
                    expected = cur.fetchall()
                    cur.execute(index)
                    actual = cur.fetchall()
                    assert actual == expected, (table, phase, name)
                    cur.execute('EXPLAIN ' + index)
                    plan = '\n'.join(str(row) for row in cur.fetchall())
                    assert 'secondary_' + name in plan, (name, plan)
                    encoded = json.dumps(actual, ensure_ascii=True, separators=(',', ':')).encode()
                    report.append(dict(table=table, phase=phase, index=name, rows=len(actual),
                                       sha256=hashlib.sha256(encoded).hexdigest()))
    conn.close()
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if args.reference:
        assert report == json.loads(args.reference.read_text(encoding='utf-8')), 'Reference mismatch'
    print(f'PASS: {len(report)} compound-index checks, {sum(r["rows"] for r in report)} exact rows', flush=True)


if __name__ == '__main__':
    main()
