#!/usr/bin/env python3
"""Exercise real batch COUNT(*) with independent counts and baseline results."""
import argparse
import collections
import decimal
import json
from pathlib import Path
import uuid
import pymysql


def normal(rows):
    return [[int(value) if isinstance(value, decimal.Decimal) else value for value in row] for row in rows]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port', type=int, default=2895)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--reference', type=Path)
    args = ap.parse_args()
    table = 'fts_predicate_regression.batch_count_' + uuid.uuid4().hex
    data = [(i, None if i % 13 == 0 else i % 17, None if i % 7 == 0 else i % 29) for i in range(5027)]
    results, plans = [], []
    with pymysql.connect(host='127.0.0.1', port=args.port, user='root',
                         autocommit=True, charset='utf8mb4', read_timeout=180) as con:
        with con.cursor() as cur:
            cur.execute('CREATE DATABASE IF NOT EXISTS fts_predicate_regression')
            cur.execute(f'CREATE TABLE {table}(id INT PRIMARY KEY, g INT NULL, v INT NULL)')
            try:
                for start in range(0, len(data), 251):
                    cur.executemany(f'INSERT INTO {table} VALUES(%s,%s,%s)', data[start:start+251])

                def check(sql, expected):
                    cur.execute(sql)
                    actual = normal(cur.fetchall())
                    assert actual == expected, (sql.replace(table, '{table}'), actual, expected)
                    results.append(dict(sql=sql.replace(table, '{table}'), rows=actual))

                predicates = [('TRUE', lambda row: True), ('FALSE', lambda row: False),
                              ('v IS NULL', lambda row: row[2] is None),
                              ('v IS NOT NULL', lambda row: row[2] is not None)]
                for n in (1, 2, 63, 64, 65, 127, 128, 129, 255, 256, 257, 1023, 1024, 1025, 5027):
                    predicates.append((f'id < {n}', lambda row, n=n: row[0] < n))
                    predicates.append((f'id >= {n} AND id % 7 = 3', lambda row, n=n: row[0] >= n and row[0] % 7 == 3))
                for predicate, include in predicates:
                    selected = [row for row in data if include(row)]
                    values = [row[2] for row in selected if row[2] is not None]
                    check(f'SELECT COUNT(*),COUNT(1),COUNT(id),COUNT(NULL),COUNT(v),COUNT(DISTINCT v) FROM {table} WHERE {predicate}',
                          [[len(selected), len(selected), len(selected), 0, len(values), len(set(values))]])
                    for hint in ('USE_HASH_AGGREGATION', 'NO_USE_HASH_AGGREGATION'):
                        groups = collections.defaultdict(list)
                        for row in selected:
                            groups[row[1]].append(row[2])
                        expected = [[g, len(vals), sum(v is not None for v in vals)]
                                    for g, vals in sorted(groups.items(), key=lambda item: -1 if item[0] is None else item[0])]
                        sql = f'SELECT /*+ {hint} */ g,COUNT(*),COUNT(v) FROM {table} WHERE {predicate} GROUP BY g ORDER BY g'
                        check(sql, expected)
                        if predicate == 'TRUE':
                            cur.execute('EXPLAIN ' + sql)
                            plans.append(dict(hint=hint, rows=normal(cur.fetchall())))
                for offset in (0, 1, 63, 64, 65, 127, 255, 5020, 5027, 6000):
                    for size in (0, 1, 63, 65, 257):
                        check(f'SELECT COUNT(*) FROM (SELECT id FROM {table} ORDER BY id LIMIT {size} OFFSET {offset}) s',
                              [[len(data[offset:offset+size])]])
                check(f'SELECT COUNT(*) FROM (SELECT id FROM {table} WHERE id < 65 UNION ALL SELECT id FROM {table} WHERE id < 65) s', [[130]])
                # Duplicated join rows must contribute separately to COUNT(*).
                check(f'SELECT COUNT(*) FROM {table} a JOIN {table} b ON a.id % 5=b.id % 5 WHERE a.id<67 AND b.id<65',
                      [[sum(a % 5 == b % 5 for a in range(67) for b in range(65))]])
                check(f'SELECT COUNT(*),COUNT(b.id) FROM {table} a LEFT JOIN {table} b ON a.id+5020=b.id WHERE a.id<65',
                      [[65, 7]])
                cur.execute(f"PREPARE batch_count_stmt FROM 'SELECT COUNT(*) FROM {table} WHERE id < ?'")
                try:
                    for n in (0, 1, 64, 65, 5027):
                        cur.execute('SET @batch_count_bound=%s', (n,))
                        check('EXECUTE batch_count_stmt USING @batch_count_bound', [[n]])
                finally:
                    cur.execute('DEALLOCATE PREPARE batch_count_stmt')
                cur.execute(f'DELETE FROM {table}')
                check(f'SELECT COUNT(*),COUNT(v) FROM {table}', [[0, 0]])
                check(f'SELECT g,COUNT(*) FROM {table} GROUP BY g', [])
            finally:
                cur.execute(f'DROP TABLE {table}')
    report = dict(case_count=len(results), source_rows=len(data), results=results,
                  plans=[dict(hint=p['hint'], rows=[[str(v).replace(table.split('.')[-1], '{table}') for v in row] for row in p['rows']]) for p in plans])
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    if args.reference:
        reference = json.loads(args.reference.read_text())
        assert report['results'] == reference['results'], 'Baseline SQL results differ'
    print('PASS', len(results), 'SQL checks against independent expected rows')


if __name__ == '__main__':
    main()
