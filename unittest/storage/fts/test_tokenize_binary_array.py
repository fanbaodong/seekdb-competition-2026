#!/usr/bin/env python3
"""Compare TOKENIZE string arrays, storage widths and JSON consumers exactly."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import uuid
import pymysql


def corpus():
    cases = []
    for count in (0, 1, 2, 15, 31, 63, 127, 128, 254, 255, 256, 511, 512, 1024, 2048):
        for width in (5, 15, 63, 84):
            text = ' '.join(('w%04x' % i).ljust(width, 'x') for i in range(count))
            cases.append((text, 'beng', '[{"additional_args":[{"min_token_size":1},{"max_token_size":84}]}]'))
    for count in range(16, 53):
        for width in (5, 6, 7, 8):
            cases.append((' '.join(('k%04x' % i).ljust(width, 'a') for i in range(count)), 'beng', '[]'))
    rng = random.Random(20261102)
    vocabulary = ['数据库', '索引', '中华人民共和国', '一百二十三', '𠮷', '日本語', 'αβγ',
                  'café', 'resume', 'e\u0301', 'Straße', '中文', '中国', 'Hello', 'a', 'a-b', '12.34']
    for index in range(40):
        cases.append((' '.join(rng.choices(vocabulary, k=index * 3)), 'ik', '[]'))
    return cases


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port', type=int, default=2895)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--reference', type=Path)
    args = ap.parse_args()
    cases = corpus()
    results = []
    with pymysql.connect(host='127.0.0.1', port=args.port, user='root', charset='utf8mb4',
                         autocommit=True, read_timeout=180) as connection:
        with connection.cursor() as cursor:
            cursor.execute('SET ob_query_timeout=180000000')
            for text, parser, properties in cases:
                cursor.execute('''SELECT doc, JSON_TYPE(doc), JSON_LENGTH(doc), JSON_STORAGE_SIZE(doc),
                    JSON_EXTRACT(doc, '$[0]'), JSON_EXTRACT(doc, '$[1]'),
                    JSON_SET(doc, '$[0]', 'replacement'), JSON_ARRAY_APPEND(doc, '$', 'tail'),
                    JSON_REMOVE(doc, '$[1]')
                    FROM (SELECT TOKENIZE(%s, %s, %s) AS doc) t''', (text, parser, properties))
                row = list(cursor.fetchone())
                assert row[1] == 'ARRAY' and len(json.loads(row[0])) == row[2], row[:4]
                assert json.loads(row[7])[-1] == 'tail'
                results.append(row)
            # Exercise binary results through JSON-column insert and update.
            cursor.execute('CREATE DATABASE IF NOT EXISTS fts_predicate_regression')
            table = 'fts_predicate_regression.token_array_wire_' + uuid.uuid4().hex
            cursor.execute(f'CREATE TABLE {table}(id INT PRIMARY KEY, doc JSON)')
            try:
                for index in (0, 7, 17, 29, 42, 58, 150, 230):
                    cursor.execute(f'INSERT INTO {table} VALUES (%s,TOKENIZE(%s,%s,%s))', (index, *cases[index]))
                cursor.execute(f"UPDATE {table} SET doc=JSON_ARRAY_APPEND(doc,'$','stored-tail')")
                cursor.execute(f'SELECT id, doc, JSON_STORAGE_SIZE(doc) FROM {table} ORDER BY id')
                stored = [list(row) for row in cursor.fetchall()]
                assert all(json.loads(row[1])[-1] == 'stored-tail' for row in stored)
            finally:
                cursor.execute(f'DROP TABLE {table}')
    report = {'case_count': len(cases), 'corpus_sha256': hashlib.sha256(json.dumps(cases, ensure_ascii=False).encode()).hexdigest(),
              'results': results, 'stored': stored}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if args.reference:
        reference = json.loads(args.reference.read_text(encoding='utf-8'))
        if report != reference:
            differences = [i for i, (old, new) in enumerate(zip(reference['results'], results)) if old != new]
            raise AssertionError(f'Exact TOKENIZE/JSON results differ; case indices={differences[:20]}, stored_equal={reference["stored"] == stored}')
    print('PASS', len(cases), 'array cases, 9 expressions each,', len(stored), 'stored JSON updates')


if __name__ == '__main__':
    main()
