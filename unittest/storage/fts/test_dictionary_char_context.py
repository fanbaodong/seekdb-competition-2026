"""Exact serial/concurrent TOKENIZE regression for character-local dictionary reuse.

Build inputs from the actual main dictionary and its 50000-key range rule.
The prefix model only proves input properties, never supplies expected SQL
outputs. Record those on the unchanged binary, then replay on the candidate.
"""
import argparse
from bisect import bisect_left
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import uuid


def corpus(path):
    block = path.read_text(encoding='utf-8').split('static const char *main_dic[] = {', 1)[1].split('};', 1)[0]
    words = re.findall(r'^\s*"([^"\\]*)",?\s*$', block, re.M)
    assert len(words) > 100000
    ranges = []
    begin = 0
    while begin < len(words):
        end = min(begin + 50000, len(words))
        while end < len(words) and words[end][0] == words[end - 1][0]:
            end += 1
        ranges.append((words[begin][0], words[end - 1][0]))
        begin = end
    assert all(a <= b for a, b in ranges)
    assert all(ranges[i - 1][1] < ranges[i][0] for i in range(1, len(ranges)))
    ends = [end for _, end in ranges]
    def owner(ch):
        n = bisect_left(ends, ch)
        return n if n < len(ranges) and ranges[n][0] <= ch else None
    prefixes = {word[:n] for word in words for n in range(1, len(word) + 1)}
    def trace(text):
        active = []
        events = []
        for pos, ch in enumerate(text):
            # Keep only CJK input witnesses, matching the intended processor.
            if not '\u3400' <= ch <= '\u9fff':
                active = []
                continue
            owners = [owner(prefix[0]) for prefix in active]
            if owner(ch) is not None:
                owners.append(owner(ch))
            counts = Counter(x for x in owners if x is not None)
            if any(n > 1 for n in counts.values()) or len(counts) > 1:
                events.append({'position': pos, 'character': ch,
                    'active_prefixes': active[:], 'range_attempts': dict(counts)})
            active = [prefix + ch for prefix in active if prefix + ch in prefixes]
            if ch in prefixes:
                active.append(ch)
        return events
    picked = []
    same = cross = 0
    for text in ['中华人民共和国全国人民代表大会常务委员会', '研究生命起源'] + words:
        if len(text) < 3 or not all('\u3400' <= ch <= '\u9fff' for ch in text):
            continue
        events = trace(text)
        has_same = any(any(v > 1 for v in e['range_attempts'].values()) for e in events)
        has_cross = any(len(e['range_attempts']) > 1 for e in events)
        if (has_same and same < 4) or (has_cross and cross < 4):
            picked.append({'text': text, 'trace': events})
            same += has_same
            cross += has_cross
        if same >= 4 and cross >= 4:
            break
    assert same >= 4 and cross >= 4, (same, cross)
    texts = [x['text'] for x in picked]
    texts += [''.join(texts)[:2000], ('。'.join(texts) + '𠮷😀ＡＢＣ') * 8,
              '中华人民共和国中中华华人人民民共和国' * 12, '', 'a A THE café 中文\x00国𠮷', '〇龘﨑']
    return {'range_bounds': ranges, 'witnesses': picked, 'same_range_cases': same,
            'cross_range_cases': cross, 'texts': texts}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--dictionary', type=Path, required=True)
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=2895)
    ap.add_argument('--database', default='fts_predicate_regression')
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--reference', type=Path)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()
    data = corpus(args.dictionary)
    data['dictionary_sha256'] = hashlib.sha256(args.dictionary.read_bytes()).hexdigest()
    if args.dry_run:
        args.output.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
        print('Input witnesses:', len(data['witnesses']), 'same:',data['same_range_cases'],'cross:',data['cross_range_cases'])
        return
    import pymysql
    table = 'fts_char_context_' + uuid.uuid4().hex[:16]
    def connect():
        return pymysql.connect(host=args.host,port=args.port,user='root',
            password=os.environ.get('SEEKDB_TEST_PASSWORD',''),database=args.database,
            charset='utf8mb4',autocommit=True,connect_timeout=10,read_timeout=120)
    jobs = []
    for mode in ('smart','max_word'):
        props = json.dumps([{'additional_args':[{'ik_mode':mode}]},{'output':'all'}],separators=(',',':'))
        for collation in ('utf8mb4_bin','utf8mb4_general_ci'):
            for i,text in enumerate(data['texts']):
                jobs.append((f'SELECT TOKENIZE(content COLLATE {collation},%s,%s) FROM `{table}` WHERE id=%s',('ik',props,i)))
        jobs.append(('SELECT TOKENIZE(NULL,%s,%s)',('ik',props)))
        for hx in ('c080','eda080','f4908080','ff','00e4b8ad00'):
            jobs.append(('SELECT TOKENIZE(CONVERT(UNHEX(%s) USING utf8mb4),%s,%s)',(hx,'ik',props)))
    def run(conn, job):
        with conn.cursor() as cur:
            try:
                cur.execute(*job)
                return {'rows':[list(row) for row in cur.fetchall()]}
            except pymysql.err.DatabaseError as exc:
                return {'error':list(exc.args)}
    conn = connect()
    created = False
    try:
        with conn.cursor() as cur:
            cur.execute(f'CREATE TABLE `{table}` (id INT PRIMARY KEY,content VARCHAR(8192)) DEFAULT CHARSET=utf8mb4')
            created = True
            cur.executemany(f'INSERT INTO `{table}` VALUES (%s,%s)', list(enumerate(data['texts'])))
        serial = [run(conn,job) for job in jobs]
        assert sum('rows' in x for x in serial) >= len(jobs) // 2
        def concurrent(worker):
            c = connect()
            n = 0
            try:
                for repeat in range(4):
                    for i in range(len(jobs)):
                        index = (i + worker * 7 + repeat) % len(jobs)
                        actual = run(c,jobs[index])
                        assert actual == serial[index], (worker,repeat,index,actual,serial[index])
                        n += 1
            finally:
                c.close()
            return n
        with ThreadPoolExecutor(max_workers=8) as pool:
            concurrent_counts = list(pool.map(concurrent,range(8)))
    finally:
        if created:
            with conn.cursor() as cur: cur.execute(f'DROP TABLE `{table}`')
        conn.close()
    report = {'schema':1,'corpus':data,'serial':serial,'concurrent_queries':sum(concurrent_counts)}
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if args.reference:
        expected=json.loads(args.reference.read_text(encoding='utf-8'))
        # JSON normalizes tuple ranges to lists and integer mapping keys to strings.
        assert expected['corpus']==json.loads(json.dumps(data)), 'Input corpus differs'
        assert expected['serial']==serial,'Exact SQL JSON or error differs'
    print('PASS: serial outcomes:',len(serial),'concurrent exact comparisons:',sum(concurrent_counts))

if __name__=='__main__':
    main()
