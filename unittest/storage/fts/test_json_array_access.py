#!/usr/bin/env python3
"""SQL differential regression for read-only JSON array child access.

Checks exact wire results and errors, independently decodes stored JSON against
the input documents, and exercises large/escaped/nested arrays plus partial
updates and array entry-size boundaries. Uses one exclusively created database.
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
    ap.add_argument('--output', required=True, type=Path)
    ap.add_argument('--reference', type=Path)
    args = ap.parse_args()
    rng = random.Random(180321)
    atoms = [None, True, False, 0, -1, 127, 128, 255, 256, 32767, 32768,
             -32769, 65535, 65536, 2**63-1, 2**64-1, -2**63, 1.25, -0.000125,
             '', 'simple', '中国ＡＢＣ😀𠮷', '\x00\b\f\n\r\t"\\',
             'café e\u0301', '\u2028\u2029', {'z': 3, 'a': [1, None, True]}, []]
    documents = [[], atoms, [atoms, [], {'nested': [atoms]}]]
    for size in [1, 2, 15, 127, 128, 255, 256, 257, 1024, 4096]:
        documents.append([rng.choice(atoms) for _ in range(size)])
    for size in [127, 128, 255, 256, 4095, 4096, 65535, 65536, 100000]:
        documents.append(['x' * size, '\\"\n中国' * 97, [None, size], {'end': '😀'}])
    nested = 'leaf'
    for _ in range(30):
        nested = [nested, None]
    documents.append(nested)
    for _ in range(40):
        documents.append([[rng.choice(atoms) for _ in range(rng.randrange(1, 13))]
                          for _ in range(rng.randrange(1, 9))])
    corpus = json.dumps(documents, ensure_ascii=False, separators=(',', ':'))
    result = {'corpus_sha256': hashlib.sha256(corpus.encode()).hexdigest(),
              'documents': len(documents), 'checks': [], 'independent_json_checks': 0}
    conn = pymysql.connect(host='127.0.0.1', port=args.port, user='root',
                           charset='utf8mb4', autocommit=True, read_timeout=120)
    database = 'fts_json_array_round18'
    owned = False
    try:
        with conn.cursor() as cur:
            def check(label, sql, params=None, expected=None, oracle=False):
                record = {'label': label}
                try:
                    cur.execute(sql, params)
                    rows = cur.fetchall()
                    encoded = json.dumps(rows, ensure_ascii=False, separators=(',', ':'), default=str)
                    record.update(rows=len(rows), bytes=len(encoded.encode()),
                                  sha256=hashlib.sha256(encoded.encode()).hexdigest())
                    if oracle:
                        assert len(rows) == 1 and json.loads(rows[0][0]) == expected, label
                        result['independent_json_checks'] += 1
                except pymysql.MySQLError as error:
                    record['error'] = list(error.args)
                    if oracle:
                        raise
                result['checks'].append(record)

            cur.execute('CREATE DATABASE ' + database)
            owned = True
            cur.execute('USE ' + database)
            cur.execute('SET ob_query_timeout=120000000')
            cur.execute('CREATE TABLE arrays(id INT PRIMARY KEY, doc JSON)')
            for i, doc in enumerate(documents):
                cur.execute('INSERT INTO arrays VALUES (%s, CAST(%s AS JSON))',
                            (i, json.dumps(doc, ensure_ascii=False)))
                check(f'stored/{i}', 'SELECT doc FROM arrays WHERE id=%s', (i,), doc, True)
                check(f'pretty/{i}', 'SELECT JSON_PRETTY(doc) FROM arrays WHERE id=%s', (i,), doc, True)
                for path in ['$[0]', '$[1]', '$[last]', '$[9000]', '$[*]', '$[0][0]', '$**[0]']:
                    check(f'extract/{i}/{path}', 'SELECT JSON_EXTRACT(doc,%s) FROM arrays WHERE id=%s', (path, i))
                check(f'length-type/{i}', 'SELECT JSON_LENGTH(doc),JSON_TYPE(doc),JSON_DEPTH(doc),JSON_STORAGE_SIZE(doc) FROM arrays WHERE id=%s', (i,))

            check('all-arrays', 'SELECT id,doc FROM arrays ORDER BY id')
            check('aggregate-array', 'SELECT JSON_ARRAYAGG(JSON_ARRAY(id,doc)) FROM arrays')
            # Grow, shrink, add and remove nested elements. The implementation
            # must preserve forward entries and all inline scalar forms.
            for step, expression in enumerate([
                "JSON_SET(doc, '$[0]', REPEAT('expanded😀', 10000))",
                "JSON_SET(doc, '$[0]', 1, '$[1]', CAST('[null,true,false,{},[]]' AS JSON))",
                "JSON_ARRAY_APPEND(doc, '$', CAST('[1,2,3]' AS JSON))",
                "JSON_ARRAY_INSERT(doc, '$[0]', CAST('[4,5,null]' AS JSON))",
                "JSON_REMOVE(doc, '$[1]', '$[3]')",
            ]):
                cur.execute('UPDATE arrays SET doc=' + expression + ' WHERE id IN (1,2,10,20)')
                check(f'updated/{step}', 'SELECT id,doc,JSON_PRETTY(doc),JSON_EXTRACT(doc,\'$[*]\') FROM arrays WHERE id IN (1,2,10,20) ORDER BY id')
            for label, sql in [
                ('sql-types', "SELECT JSON_ARRAY(CAST('2026-11-02' AS DATE), CAST('01:02:03' AS TIME), CAST('12345.678900' AS DECIMAL(20,6)), CAST('2026-11-02 01:02:03.123456' AS DATETIME(6)))"),
                ('nested-functions', "SELECT JSON_ARRAY(JSON_ARRAY(1,2), JSON_OBJECT('a', JSON_ARRAY(NULL,TRUE,FALSE)), JSON_EXTRACT('[{\"a\":[1,2]}]', '$[0].a'))"),
                ('invalid-json', "SELECT CAST('[1,2,]' AS JSON)"),
                ('bad-path', "SELECT JSON_EXTRACT('[1,2]', '$[')"),
            ]:
                check(label, sql)
    finally:
        if owned:
            with conn.cursor() as cur:
                cur.execute('DROP DATABASE ' + database)
        conn.close()
    result['check_count'] = len(result['checks'])
    if args.reference:
        reference = json.loads(args.reference.read_text())
        assert result == reference, 'JSON result/error mismatch against parent revision'
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(f"PASS JSON arrays: {result['check_count']} exact result/error checks; "
          f"{result['independent_json_checks']} independent document comparisons")


if __name__ == '__main__':
    main()
