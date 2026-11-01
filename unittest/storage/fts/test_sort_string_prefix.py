#!/usr/bin/env python3
"""Record/compare exact SQL results for bounded sort-key prefixes.

Run first against the reference binary, then use --reference on the candidate.
Only the dedicated fts_prefix_regression database is recreated. Requires PyMySQL.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import time

import pymysql


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=2895)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reference', type=Path)
    args = parser.parse_args()
    conn = pymysql.connect(host='127.0.0.1', port=args.port, user='root',
                           charset='utf8mb4', autocommit=True, read_timeout=180)
    rng = random.Random(20261101)
    words = ['', ' ', '  ', 'a', 'A ', 'a\0', 'a \0', 'á', 'Ä', 'ß', 'ss',
             'résumé', 'RESUME', '数据库', '数据', '搜索引擎', '😀', '😁', 'a😀',
             '\x01', '\x1f', '\x7f', '1234567', '12345678', '123456789',
             '12345678 ', '12345678\0', '12345678á', '12345678A',
             '共同前缀超过八个字符的第一种', '共同前缀超过八个字符的第二种']
    rows = []
    for i in range(8192):
        v = words[i % len(words)]
        if i % 3 == 0:
            v += ''.join(rng.choice(words[:16]) for _ in range(i % 4))
        b = (i.to_bytes(4, 'little') * 8)[:i % 33]
        if i % 4 == 0:
            b = b'prefix' + b'\0' * (i % 24)
        rows.append((i, i % 11, v, b, None if i % 19 == 0 else v, 7, b'same', None))
    rng.shuffle(rows)
    report = []
    with conn.cursor() as cur:
        cur.execute('SET ob_query_timeout=180000000')
        cur.execute('CREATE DATABASE IF NOT EXISTS fts_prefix_regression')
        cur.execute('USE fts_prefix_regression')
        cur.execute('DROP TABLE IF EXISTS prefix_rows')
        cur.execute('CREATE TABLE prefix_rows(id INT PRIMARY KEY, p INT, '
                    'v VARCHAR(256) COLLATE utf8mb4_general_ci, b VARBINARY(64), '
                    'n VARCHAR(256) COLLATE utf8mb4_general_ci, c1 INT, '
                    'c2 VARBINARY(8), c3 VARCHAR(8), KEY ip(p))')
        for start in range(0, len(rows), 256):
            cur.executemany('INSERT INTO prefix_rows VALUES(%s,%s,%s,%s,%s,%s,%s,%s)', rows[start:start+256])
        for new_sort in ('false', 'true'):
            hint = "/*+ OPT_PARAM('ENABLE_NEWSORT','" + new_sort + "') */"
            queries = []
            for key in ('v,b,id', 'v DESC,b DESC,id DESC', 'b,v,id',
                        'b DESC,v DESC,id DESC', 'n,b,id', 'n DESC,b DESC,id',
                        'v COLLATE utf8mb4_bin,b,id', 'p,v,b,id',
                        'v,v,v,v,v,v,v,v,v,b,id', 'c1,c2,c3,v,b,id',
                        'c1 DESC,c2,c3 DESC,b DESC,v,id', '(id DIV 32),v,b,id',
                        '(id DIV 32),v DESC,b DESC,id DESC'):
                queries.append(f'SELECT {hint} id,HEX(v),HEX(b) FROM prefix_rows ORDER BY {key}')
            queries += [
                f'SELECT {hint} id FROM prefix_rows WHERE id<32 ORDER BY v,b,id',
                f'SELECT {hint} id FROM prefix_rows ORDER BY v,b,id LIMIT 8192 OFFSET 100',
                f'SELECT {hint} id,ROW_NUMBER() OVER (PARTITION BY p ORDER BY v,b,id) rn FROM prefix_rows ORDER BY id',
                f'SELECT {hint} id,DENSE_RANK() OVER (ORDER BY v) dr FROM prefix_rows ORDER BY id',
                f'SELECT {hint} id FROM prefix_rows ORDER BY v,b,id LIMIT 30',
                f'SELECT {hint} id,HEX(v) FROM prefix_rows WHERE n IS NOT NULL ORDER BY v,b,id',
                f'SELECT {hint} id,HEX(v) FROM prefix_rows ORDER BY v DESC,b,id LIMIT 8192',
            ]
            for query in queries:
                started = time.perf_counter()
                cur.execute(query)
                result = cur.fetchall()
                data = json.dumps(result, ensure_ascii=True, separators=(',', ':')).encode('utf-8')
                report.append(dict(query=query, rows=len(result), sha256=hashlib.sha256(data).hexdigest(),
                                   elapsed_ms=(time.perf_counter()-started)*1000))
        # Deliberately malformed UTF-8 prefixes and long valid prefixes with
        # malformed suffixes must use the original comparison where needed.
        for invalid in ('80', 'c0af', 'e08080', 'eda080', 'f4908080', 'ff',
                        '3132333435363738ff', '313233343536373839ff'):
            query = (f"SELECT /*+ OPT_PARAM('ENABLE_NEWSORT','false') */ id FROM prefix_rows "
                     f"ORDER BY CONVERT(CONCAT(b,UNHEX('{invalid}')) USING utf8mb4), id")
            try:
                cur.execute(query)
                result = cur.fetchall()
                data = json.dumps(result, separators=(',', ':')).encode('utf-8')
                report.append(dict(query=query, rows=len(result), sha256=hashlib.sha256(data).hexdigest()))
            except pymysql.MySQLError as exc:
                report.append(dict(query=query, error=list(exc.args)))
        # DDL executes the optimized sort; plain SELECTs above ensure implicit
        # query behavior stays on the original path. Constant, NULL, Unicode
        # and binary leading columns exercise the index-run comparisons.
        for ddl in (
                'CREATE INDEX prefix_composite ON prefix_rows(c1,c2,c3,v,b,id)',
                'CREATE INDEX prefix_binary ON prefix_rows(b,v,id)',
                'ALTER TABLE prefix_rows ADD FULLTEXT INDEX ftv(v) WITH PARSER ik'):
            cur.execute(ddl)
        queries = [
            'SELECT /*+ INDEX(t prefix_composite) */ id,HEX(v),HEX(b) FROM prefix_rows t ORDER BY c1,c2,c3,v,b,id',
            'SELECT /*+ INDEX(t prefix_binary) */ id,HEX(v),HEX(b) FROM prefix_rows t ORDER BY b,v,id',
            "SELECT id FROM prefix_rows WHERE MATCH(v) AGAINST('数据 resume 共同前缀') ORDER BY id",
            "SELECT id FROM prefix_rows WHERE MATCH(v) AGAINST('+数据库' IN BOOLEAN MODE) ORDER BY id",
        ]
        for query in queries:
            cur.execute(query)
            result = cur.fetchall()
            data = json.dumps(result, ensure_ascii=True, separators=(',', ':')).encode('utf-8')
            report.append(dict(query=query, rows=len(result), sha256=hashlib.sha256(data).hexdigest()))
    conn.close()
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    if args.reference:
        clean = lambda rs: [{k:v for k,v in row.items() if k != 'elapsed_ms'} for row in rs]
        expected = json.loads(args.reference.read_text(encoding='utf-8'))
        assert clean(report) == clean(expected), 'Sort results differ from reference'
    print(f'PASS: {len(report)} cases, {sum(r.get("rows",0) for r in report)} result rows', flush=True)


if __name__ == '__main__':
    main()
