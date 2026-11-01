"""Compare exact IK output over the complete built-in dictionary catalog.

Expected results must be recorded with an unmodified binary. SHA256 covers the
original returned JSON text, including order and frequencies; no normalization
or numeric tolerance is applied. The corpus and every result digest are saved.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time

import pymysql
from test_dictionary_tokenize import dictionary_words


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=2895)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reference', type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3]
    words, _ = dictionary_words(root / 'src/storage/fts/dict/ob_ik_dic.cpp')
    texts = [' 。 '.join(words[i:i+32]) for i in range(0, len(words), 32)]
    report = {'words': len(words), 'blocks': len(texts),
              'corpus_sha256': hashlib.sha256(json.dumps(texts, ensure_ascii=False).encode()).hexdigest(),
              'results': []}
    started = time.perf_counter()
    with pymysql.connect(host='127.0.0.1', port=args.port, user='root', charset='utf8mb4',
                         autocommit=True, connect_timeout=10, read_timeout=180) as connection:
        with connection.cursor() as cursor:
            cursor.execute('SET ob_query_timeout=180000000')
            for index, text in enumerate(texts):
                result = []
                for mode in ('smart', 'max_word'):
                    properties = json.dumps([{'additional_args': [{'ik_mode': mode}]}, {'output': 'all'}])
                    cursor.execute("SELECT TOKENIZE(%s, 'ik', %s) AS tokens", (text, properties))
                    raw = cursor.fetchone()[0]
                    assert isinstance(raw, str), (index, mode)
                    obj = json.loads(raw)
                    assert 'tokens' in obj and 'doc_len' in obj, (index, mode)
                    result.append(hashlib.sha256(raw.encode('utf-8')).hexdigest())
                report['results'].append(result)
                if index % 500 == 0:
                    print('blocks', index + 1, '/', len(texts), flush=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if args.reference:
        assert report == json.loads(args.reference.read_text(encoding='utf-8')), 'Dictionary output changed'
        print('PASS: full dictionary catalog output matches exactly', flush=True)
    print('words', len(words), 'outcomes', len(texts) * 2,
          'elapsed_sec', round(time.perf_counter() - started, 3), flush=True)


if __name__ == '__main__':
    main()
