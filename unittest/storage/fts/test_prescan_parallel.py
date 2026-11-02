#!/usr/bin/env python3
"""Exact result comparison after simultaneous independent DDL sort pipelines.

This is a correctness workload, not a performance benchmark. It replaces only
two named test tables in fts_prescan_regression. Run on the reference server,
then the candidate with --reference. No server is launched or configured.
Use perf stacks/logs separately to prove prescan was reached: successful SQL
alone does not prove the scheduler chose a spill or multiple PX workers.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import time

import pymysql


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port', type=int, default=2895)
    ap.add_argument('--rows', type=int, default=16384)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--reference', type=Path)
    ap.add_argument('--database', default='fts_prescan_regression',
                    help='Dedicated test database; must start with fts_prescan_')
    args = ap.parse_args()
    if not re.fullmatch(r'fts_prescan_[A-Za-z0-9_]+', args.database):
        ap.error('--database must be a dedicated fts_prescan_ identifier')
    if not 1024 <= args.rows <= 65536:
        ap.error('--rows must be between 1024 and 65536')
    options = dict(host='127.0.0.1', port=args.port, user='root', charset='utf8mb4',
                   autocommit=True, read_timeout=300, write_timeout=300)

    def connect():
        conn = pymysql.connect(**options)
        with conn.cursor() as cur:
            cur.execute('SET ob_query_timeout=300000000')
            cur.execute(f'USE `{args.database}`')
        return conn

    conn = pymysql.connect(**options)
    with conn.cursor() as cur:
        cur.execute(f'CREATE DATABASE IF NOT EXISTS `{args.database}`')
        cur.execute(f'USE `{args.database}`')
        for table in ('left_docs', 'right_docs'):
            cur.execute(f'DROP TABLE IF EXISTS {table}')
            cur.execute(f'CREATE TABLE {table}(id BIGINT PRIMARY KEY, k VARBINARY(48), '
                        'v VARCHAR(256) COLLATE utf8mb4_general_ci, '
                        'title VARCHAR(128), content LONGTEXT) '
                        'PARTITION BY HASH(id) PARTITIONS 2')
        batch = []
        # Unique per-document alphabetic tokens, repeated common terms, Unicode,
        # equal prefixes, NULLs, and long payloads exercise compact-row metadata.
        for i in range(args.rows):
            suffix = ''.join(chr(97 + (i // (26**j)) % 26) for j in range(4))
            tokens = ' '.join('lex' + suffix + chr(97+j) for j in range(24))
            title = None if i % 19 == 0 else '数据库 alpha '+suffix
            content = None if i % 31 == 0 else (
                '' if i % 29 == 0 else tokens+' alpha alpha beta 数据库 检索 '+
                ('longpayload '*80 if i % 37 == 0 else ''))
            batch.append((i*17+3, i.to_bytes(8,'big')+b'\0same-prefix',
                          None if i % 13 == 0 else '共同前缀 Résumé '+suffix+' '*(i%3),
                          title, content))
            if len(batch)==256 or i+1==args.rows:
                for table in ('left_docs','right_docs'):
                    cur.executemany(f'INSERT INTO {table} VALUES(%s,%s,%s,%s,%s)',batch)
                batch=[]
    conn.close()

    def build_and_check(table):
        conn = connect()
        report = {'table':table, 'ddl':[], 'results':[]}
        try:
            with conn.cursor() as cur:
                for ddl in (
                    f'CREATE INDEX ix_mixed ON {table}(v,k,id)',
                    f'ALTER TABLE {table} ADD FULLTEXT INDEX ft_all(title,content) WITH PARSER ik',
                    f'ALTER TABLE {table} ADD FULLTEXT INDEX ft_content(content) WITH PARSER beng'):
                    begin=time.perf_counter();cur.execute(ddl)
                    report['ddl'].append({'sql':ddl,'elapsed_sec':time.perf_counter()-begin})
                for phase in ('after_build','after_dml','after_rebuild'):
                    if phase=='after_dml':
                        cur.execute(f"UPDATE {table} SET content='omega alpha 数据库',v='changed' WHERE id MOD 17=3 AND id MOD 11=0")
                        cur.execute(f'DELETE FROM {table} WHERE id MOD 23=0')
                        cur.execute(f"INSERT INTO {table} VALUES(-1,UNHEX('00ff00'),'new prefix','alpha 数据库','omega alpha beta')")
                    elif phase=='after_rebuild':
                        cur.execute(f'ALTER TABLE {table} DROP INDEX ft_content')
                        cur.execute(f'ALTER TABLE {table} ADD FULLTEXT INDEX ft_content(content) WITH PARSER beng')
                    queries = [
                        f'SELECT /*+ INDEX(t ix_mixed) */ id,HEX(v),HEX(k) FROM {table} t ORDER BY v,k,id',
                        f'SELECT id FROM {table} WHERE content IS NULL ORDER BY id',
                        f"SELECT id FROM {table} WHERE MATCH(title,content) AGAINST('数据库 alpha') ORDER BY id",
                        f"SELECT id FROM {table} WHERE MATCH(title,content) AGAINST('+数据库 -omega' IN BOOLEAN MODE) ORDER BY id",
                        f"SELECT id FROM {table} WHERE MATCH(content) AGAINST('alpha beta') ORDER BY id",
                        f"SELECT id FROM {table} WHERE MATCH(content) AGAINST('+omega +alpha' IN BOOLEAN MODE) ORDER BY id",
                        f"SELECT id FROM {table} WHERE MATCH(content) AGAINST('lexaaaaa lexbbaaa longpayload') ORDER BY id",
                        f"SELECT id FROM {table} WHERE MATCH(content) AGAINST('alpha') ORDER BY id LIMIT 257 OFFSET 511",
                    ]
                    for sql in queries:
                        cur.execute(sql); rows=cur.fetchall()
                        payload=json.dumps(rows,ensure_ascii=True,separators=(',',':')).encode()
                        report['results'].append({'phase':phase,'sql':sql,'rows':len(rows),
                                                  'sha256':hashlib.sha256(payload).hexdigest()})
        finally:
            conn.close()
        return report

    with ThreadPoolExecutor(max_workers=2) as pool:
        reports=list(pool.map(build_and_check,('left_docs','right_docs')))
    result={'rows_per_table':args.rows,'workers':2,'reports':reports,
            'prescan_observed':None,
            'note':'No prescan/PX coverage claim without separate perf or server evidence.'}
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    if args.reference:
        baseline=json.loads(args.reference.read_text(encoding='utf-8'))
        def stable(report):
            return {'rows_per_table':report['rows_per_table'],'workers':report['workers'],
                    'reports':[{'table':r['table'],'ddl':[d['sql'] for d in r['ddl']],
                                'results':r['results']} for r in report['reports']]}
        if stable(result)!=stable(baseline):
            raise RuntimeError('Concurrent DDL query results differ from reference')
    print('PASS: 2 simultaneous DDL chains, 48 exact ordered result hashes; prescan coverage requires profiling')


if __name__=='__main__':
    main()
