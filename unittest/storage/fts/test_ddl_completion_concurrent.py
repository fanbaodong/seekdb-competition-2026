#!/usr/bin/env python3
"""Build indexes concurrently with DML and check complete results and failures.

Recreates only fts_ddl_completion_regression on a dedicated test instance.
Requires PyMySQL. No benchmark data, timers or expected scores are changed.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import threading

import pymysql


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port', type=int, default=2895)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--reference', type=Path)
    args = ap.parse_args()
    database = 'fts_ddl_completion_regression'

    def connect(use_db=True):
        conn = pymysql.connect(host='127.0.0.1', port=args.port, user='root',
                               database=database if use_db else None,
                               charset='utf8mb4', autocommit=True, read_timeout=180)
        with conn.cursor() as cur:
            cur.execute('SET ob_query_timeout=180000000')
        return conn

    conn = connect(False)
    rows = [(i, i % 11, ('alphaengine ' if i % 2 == 0 else 'betatoken ') +
             ('gammasearch ' if i % 5 == 0 else '') + str(i)) for i in range(4000)]
    with conn.cursor() as cur:
        cur.execute(f'DROP DATABASE IF EXISTS {database}')
        cur.execute(f'CREATE DATABASE {database}')
        cur.execute(f'USE {database}')
        for table in range(4):
            cur.execute(f'CREATE TABLE docs{table}(id INT PRIMARY KEY,g INT,content VARCHAR(128))')
            for offset in range(0, len(rows), 500):
                cur.executemany(f'INSERT INTO docs{table} VALUES(%s,%s,%s)', rows[offset:offset+500])
    gate = threading.Barrier(5)

    def build(table):
        with connect() as worker:
            with worker.cursor() as cur:
                gate.wait(timeout=30)
                cur.execute(f'ALTER TABLE docs{table} ADD FULLTEXT INDEX ft(content) WITH PARSER beng')
                cur.execute(f'CREATE INDEX composite ON docs{table}(g,content,id)')

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(build, table) for table in range(4)]
        gate.wait(timeout=30)
        with conn.cursor() as cur:
            for table in range(4):
                cur.execute(f"UPDATE docs{table} SET content='deltaengine gammasearch' WHERE id%17=0")
                cur.execute(f'DELETE FROM docs{table} WHERE id%41=0')
                cur.executemany(f'INSERT INTO docs{table} VALUES(%s,%s,%s)',
                                [(10000+i, i%11, 'alphaengine gammasearch') for i in range(201)])
        for future in futures:
            future.result()

    report = []
    with conn.cursor() as cur:
        for table in range(4):
            for term in ('alphaengine', 'betatoken', 'gammasearch', 'deltaengine'):
                cur.execute(f'SELECT /*+ FULL(t) */ id FROM docs{table} t WHERE INSTR(content,%s)>0 ORDER BY id', (term,))
                expected = cur.fetchall()
                cur.execute(f'SELECT id FROM docs{table} WHERE MATCH(content) AGAINST(%s) ORDER BY id', (term,))
                actual = cur.fetchall()
                assert actual == expected, (table, term)
                report.append(dict(table=table, term=term, rows=len(actual),
                    sha256=hashlib.sha256(json.dumps(actual).encode()).hexdigest()))
            try:
                cur.execute(f'CREATE UNIQUE INDEX must_fail ON docs{table}(g)')
            except pymysql.MySQLError as exc:
                assert exc.args[0] == 1062, exc.args
                report.append(dict(table=table, unique_index_error=exc.args[0]))
            else:
                raise AssertionError('Duplicate unique index unexpectedly succeeded')
            cur.execute(f'SELECT /*+ FULL(t) */ id,g,content FROM docs{table} t ORDER BY g,content,id')
            expected = cur.fetchall()
            cur.execute(f'SELECT /*+ INDEX(t composite) */ id,g,content FROM docs{table} t ORDER BY g,content,id')
            actual = cur.fetchall()
            assert actual == expected, table
            report.append(dict(table=table, composite_rows=len(actual),
                sha256=hashlib.sha256(json.dumps(actual).encode()).hexdigest()))
    conn.close()
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    if args.reference:
        assert report == json.loads(args.reference.read_text()), 'Reference mismatch'
    print(f'PASS: four concurrent builds with DML, {len(report)} exact/error checks', flush=True)


if __name__ == '__main__':
    main()
