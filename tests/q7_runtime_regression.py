"""Untimed Q7 JSONL differential, independent full-sort oracle, and path evidence.

Requires NumPy and repo/tests/stdio_regression.py. Native trusted executables only.
The candidate may be compiled with MVDB_Q7_TEST_COUNTERS; its destructor must emit
Q7_TEST followed by JSON to stderr. Production builds need no diagnostic API.

python3 q7_runtime_regression.py --baseline /tmp/base/minivectordb \
  --candidate /tmp/q7-test/minivectordb --require-counters --output NEW.json

No timing result from this script is a performance claim. All data, full wire
transcripts, and stderr are retained; failed results are never overwritten.
"""
import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile
import traceback

import numpy as np

ROOT = Path(__file__).resolve().parent
# Works beside stdio_regression.py after copying into repo/tests or a frozen gate.
SUPPORT = ROOT if (ROOT / 'stdio_regression.py').is_file() else ROOT.parent / 'repo' / 'tests'
sys.path.insert(0, str(SUPPORT))
from stdio_regression import Session


def vector_literal(vector):
    return "'[" + ','.join(repr(float(value)) for value in vector) + "]'"


def text_literal(value):
    return "'" + value.replace("'", "''") + "'"


def make_rows(count, width, seed, distribution='normal', unique_groups=False):
    rng = np.random.default_rng(seed)
    values = rng.normal(0, 1, size=(count, width)).astype(np.float32)
    if distribution == 'normal':
        # General wide-range data: Q4's global quantization is deliberately weak.
        # This is an independent correctness fixture, not a production heuristic.
        values[0, 0] = -8
        values[1, 0] = 8
    elif distribution == 'near_constant':
        low = np.float32(2.0**100)
        high = np.nextafter(low, np.float32(np.inf))
        values = np.where(rng.integers(0, 2, size=values.shape), high, low).astype(np.float32)
    elif distribution == 'extreme':
        finite_bits = np.array([0, 0x80000000, 1, 0x80000001,
                                0x00800000, 0x80800000,
                                0x3f800000, 0xbf800000], dtype=np.uint32)
        values = finite_bits[rng.integers(0, len(finite_bits), size=values.shape)].view(np.float32)
        # One huge coordinate per selected row keeps the independent oracle's
        # equal-distance groups exact under the engine's different reduction
        # order. Random counts of FLT_MAX coordinates would test associativity
        # of the old kernel rather than whether Q7 preserves that kernel.
        for position in range(count):
            if position % 5:
                values[position, position % width] = np.copysign(np.finfo(np.float32).max,
                                                                 -1 if position % 2 else 1)
    elif distribution == 'signed_zero':
        values = np.where(rng.integers(0, 2, size=values.shape),
                          np.float32(-0.0), np.float32(0.0)).astype(np.float32)
    else:
        raise ValueError(distribution)
    rows = {}
    for position, vector in enumerate(values):
        identity = position + 100
        rows[identity] = dict(id=identity, bucket=position if unique_groups else position % 4,
                              label='g' + str(position % 5), v=vector.copy())
    if distribution == 'normal' and not unique_groups:
        # Late equal-distance candidates exercise the primary-key tie breaker.
        for old in list(rows)[-6:]:
            del rows[old]
        for identity, distance in [(2**63-1, 1), (7, 1), (-17, 1),
                                   (-(2**63), 0), (3, 0), (2**31, 2)]:
            vector = np.zeros(width, dtype=np.float32)
            vector[0] = distance
            rows[identity] = dict(id=identity, bucket=1, label='g1', v=vector)
    return rows


class Exercise:
    def __init__(self, args, folder, report, name):
        self.args, self.folder, self.report, self.name = args, folder / name, report, name
        self.sessions = []
        self.logs = []
        self.tables = {}
        self.oracle_cache = {}
        self.case = dict(name=name, responses=0, oracle_queries=0, oracle_cells=0,
                         restarts=0, counters=[], checkpoints=[])
        report['cases'].append(self.case)

    def start(self):
        assert not self.sessions
        for label, binary in [('baseline', self.args.baseline), ('candidate', self.args.candidate)]:
            session = Session([str(binary), '--data', '{data_dir}'],
                              self.folder / label / 'data', self.folder / label / 'logs',
                              self.args.timeout)
            self.sessions.append(session)
            if label == 'candidate':
                self.logs.append(session.log_path)

    def stop(self):
        for session in self.sessions:
            session.finish()
            session.close()
        self.sessions.clear()

    def close(self):
        for session in self.sessions:
            session.close()
        self.sessions.clear()

    def restart(self):
        self.stop()
        self.start()
        self.case['restarts'] += 1

    def sql(self, sql, ok=True):
        ident = self.name + ':' + str(self.case['responses'])
        answers = [session.sql(sql, ident=ident, success=ok) for session in self.sessions]
        self.case['responses'] += 1
        assert answers[0] == answers[1], ('baseline/candidate mismatch', sql[:180], answers)
        assert answers[0]['ok'] is ok, (sql[:180], answers[0])
        return answers[0]

    def changed(self):
        self.oracle_cache.clear()

    def insert(self, name, rows, ok=True):
        layout = self.tables[name]['layout']
        values = []
        for row in rows:
            values.append('(' + ','.join(vector_literal(row[c]) if c == 'v'
                                         else text_literal(row[c]) if c == 'label'
                                         else str(row[c]) for c in layout) + ')')
        result = self.sql('INSERT INTO ' + name + ' VALUES ' + ','.join(values) + ';', ok)
        if ok:
            assert result['affected_rows'] == len(rows)
        return result

    def create(self, name, width, rows, layout=('label', 'v', 'id', 'bucket')):
        types = dict(id='BIGINT PRIMARY KEY', bucket='BIGINT', label='VARCHAR(32)',
                     v='VECTOR(' + str(width) + ')')
        self.tables[name] = dict(width=width, rows=rows, layout=layout)
        self.sql('CREATE TABLE ' + name + ' (' + ','.join(c + ' ' + types[c] for c in layout) + ');')
        items = list(rows.values())
        for start in range(0, len(items), 100):
            self.insert(name, items[start:start+100])
        self.sql('CREATE VECTOR INDEX ix_' + name + ' ON ' + name + '(v);')

    def query(self, name, query, k=10, where='', predicate=None, descending=False,
              vectors=False, repeat=1):
        table = self.tables[name]
        query = np.asarray(query, dtype=np.float32)
        assert len(query) == table['width']
        key = (name, query.tobytes(), where, descending)
        if key not in self.oracle_cache:
            scored = []
            for row in table['rows'].values():
                if predicate is not None and not predicate(row):
                    continue
                squared = math.fsum((float(a)-float(b))**2 for a, b in zip(row['v'], query))
                scored.append((squared, row['id'], row))
            scored.sort(key=lambda item: ((-1 if descending else 1)*item[0], item[1]))
            self.oracle_cache[key] = scored
        wanted = self.oracle_cache[key][:k]
        projection = 'id,L2_DISTANCE(v,' + vector_literal(query) + ') AS d,bucket,label'
        if vectors:
            projection += ',v'
        sql = 'SELECT ' + projection + ' FROM ' + name
        if where:
            sql += ' WHERE ' + where
        sql += ' ORDER BY d' + (' DESC' if descending else ' ASC') + ' LIMIT ' + str(k) + ';'
        for _ in range(repeat):
            result = self.sql(sql)
            assert result['columns'] == ['id', 'd', 'bucket', 'label'] + (['v'] if vectors else [])
            assert len(result['rows']) == len(wanted), (name, where, k, 'row count')
            for actual, (squared, identity, row) in zip(result['rows'], wanted):
                assert actual[0] == identity, (name, where, k, 'full-sort PK', actual[0], identity)
                expected_distance = math.sqrt(squared)
                assert math.isclose(actual[1], expected_distance, rel_tol=2e-12, abs_tol=1e-300), (
                    name, identity, actual[1], expected_distance)
                assert actual[2:4] == [row['bucket'], row['label']]
                if vectors:
                    assert np.asarray(actual[4], dtype=np.float32).tobytes() == row['v'].tobytes(), (
                        name, identity, 'float32 bits')
                self.case['oracle_cells'] += 4 + int(vectors)
            self.case['oracle_queries'] += 1

    def checkpoint(self, label):
        self.case['checkpoints'].append(dict(label=label, responses=self.case['responses'],
                                              oracle_queries=self.case['oracle_queries']))

    def collect(self, require_screening=False, require_budget=False, require_invalidations=False):
        assert not self.sessions
        totals = {}
        for path in self.logs:
            for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
                if not line.startswith('Q7_TEST '):
                    continue
                value = json.loads(line[len('Q7_TEST '):])
                assert isinstance(value, dict)
                self.case['counters'].append(dict(log=str(path), values=value))
                for key, count in value.items():
                    assert isinstance(count, int) and count >= 0, (key, count)
                    totals[key] = max(totals.get(key, 0), count) if key.startswith('peak_') else totals.get(key, 0) + count
        self.case['counter_totals'] = totals
        self.case['required_path_evidence'] = dict(screening=require_screening,
                                                  budget_rejection=require_budget,
                                                  invalidation=require_invalidations)
        if self.args.require_counters:
            assert self.case['counters'], (self.name, 'missing compile-time Q7_TEST diagnostics')
            assert totals.get('peak_index_bytes', 0) <= 2*1024*1024, (self.name, 'coarse budget exceeded', totals)
            if require_screening:
                assert totals.get('builds', 0) > 0 and totals.get('screened', 0) > 0, (
                    self.name, 'Q7 arithmetic did not execute', totals)
            if require_budget:
                assert totals.get('budget_rejects', 0) > 0, (self.name, 'budget fallback not exercised', totals)
            if require_invalidations:
                assert totals.get('invalidations', 0) > 0 and totals.get('builds', 0) > 1, (
                    self.name, 'stale-generation test did not rebuild Q7', totals)


def mutation_suite(test):
    width = 128
    rows = make_rows(896, width, 12031)
    test.create('t', width, rows)
    zero = np.zeros(width, dtype=np.float32)
    test.query('t', zero, repeat=8)
    test.checkpoint('Q7 warmup before heap boundaries')
    for k in [0, 1, 2, 3, 10, 31, 32, 33, 127, 128, 129, len(rows)-1, len(rows), len(rows)+17]:
        test.query('t', zero, k=k)
    test.query('t', zero, k=20, descending=True, vectors=True)
    test.query('t', zero, where='bucket=1', predicate=lambda row: row['bucket'] == 1, repeat=6)
    test.query('t', zero, where="label='g1'", predicate=lambda row: row['label'] == 'g1', repeat=4)
    test.query('t', zero, where="bucket=1 AND label='g1'",
               predicate=lambda row: row['bucket'] == 1 and row['label'] == 'g1', repeat=3)
    test.query('t', zero, where='bucket>1', predicate=lambda row: row['bucket'] > 1, repeat=3)
    test.query('t', zero, where='bucket=99', predicate=lambda row: row['bucket'] == 99, repeat=3)
    test.query('t', zero, where='id=7', predicate=lambda row: row['id'] == 7, repeat=3)
    outside = zero.copy(); outside[0] = 100
    test.query('t', outside, repeat=3)
    test.checkpoint('group and fallback filters, query outside code range')

    snapshot = copy.deepcopy(rows)
    changed = zero.copy(); changed[0] = 0.25
    test.sql('BEGIN;')
    test.sql('UPDATE t SET v=' + vector_literal(changed) + ",bucket=2,label='tx' WHERE id=7;")
    rows[7].update(v=changed, bucket=2, label='tx')
    test.sql('DELETE FROM t WHERE id=3;'); del rows[3]
    added = dict(id=900001, bucket=1, label='inside', v=zero.copy())
    test.insert('t', [added]); rows[added['id']] = added
    test.changed()
    test.query('t', zero, repeat=6, vectors=True)
    test.query('t', zero, where='bucket=1', predicate=lambda row: row['bucket'] == 1, repeat=5)
    test.sql('ROLLBACK;'); rows = snapshot; test.tables['t']['rows'] = rows; test.changed()
    test.query('t', zero, repeat=6, vectors=True)
    test.query('t', zero, where='bucket=1', predicate=lambda row: row['bucket'] == 1, repeat=5)
    test.checkpoint('transaction visibility and rollback')

    test.sql('BEGIN;')
    earlier = dict(id=900002, bucket=1, label='earlier', v=zero.copy())
    test.insert('t', [earlier]); rows[earlier['id']] = earlier
    abandoned = dict(id=900003, bucket=1, label='abandoned', v=zero.copy())
    failed = test.insert('t', [abandoned, rows[7]], ok=False)
    assert failed['error']['code'] == 'DUPLICATE_KEY'
    test.changed(); test.query('t', zero, repeat=6, vectors=True)
    test.sql('COMMIT;')
    test.sql('UPDATE t SET bucket=3 WHERE id=-17;'); rows[-17]['bucket'] = 3
    test.changed(); test.query('t', zero, where='bucket=1', predicate=lambda row: row['bucket'] == 1, repeat=6)
    test.query('t', zero, repeat=6)
    test.checkpoint('failed statement retained earlier transaction rows')
    test.restart()
    test.query('t', zero, repeat=6, vectors=True)
    test.query('t', zero, where='bucket=1', predicate=lambda row: row['bucket'] == 1, repeat=6)
    other_rows = make_rows(544, 33, 12032)
    test.create('other', 33, other_rows, layout=('id', 'bucket', 'v', 'label'))
    test.query('other', np.zeros(33, dtype=np.float32), repeat=6)
    test.query('t', zero, repeat=6)
    test.checkpoint('restart and alternating table/dimension')


def edge_suite(test, width, distribution):
    rows = make_rows(544, width, 12050 + width, distribution)
    test.create('t', width, rows, layout=('v', 'bucket', 'label', 'id'))
    query = np.zeros(width, dtype=np.float32)
    if distribution == 'near_constant':
        query[:] = np.float32(2.0**100)
    test.query('t', query, repeat=6, vectors=True)
    test.query('t', query, k=1, repeat=3)
    test.query('t', query, k=33, where='bucket=1', predicate=lambda row: row['bucket'] == 1, repeat=4)
    test.query('t', query, k=545)
    test.restart(); test.query('t', query, repeat=5, vectors=True)


def budget_suite(test):
    # Q4 full-table admission fits below 1 MiB. Q7 full-table payload fits
    # below 2 MiB, but 12,400 distinct 12-byte groups plus the 64 KiB workspace
    # exceed that budget. A group rebuild must safely retain/fall back.
    rows = make_rows(12400, 128, 12041, unique_groups=True)
    test.create('t', 128, rows)
    query = np.zeros(128, dtype=np.float32)
    test.query('t', query, repeat=8)
    for group in [5, 100, 12399, 20000]:
        test.query('t', query, where='bucket=' + str(group),
                   predicate=lambda row, group=group: row['bucket'] == group, repeat=3)
    test.query('t', query, repeat=5)
    test.restart(); test.query('t', query, repeat=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=float, default=30)
    parser.add_argument('--require-counters', action='store_true')
    parser.add_argument('--suite', choices=['all', 'mutation', 'edges', 'budget'], default='all')
    args = parser.parse_args()
    args.baseline, args.candidate = args.baseline.resolve(), args.candidate.resolve()
    assert args.baseline.is_file() and args.candidate.is_file()
    assert args.timeout > 0 and not args.output.exists()
    folder = Path(tempfile.mkdtemp(prefix='mvdb-q7-runtime-'))
    report = dict(passed=False, artifact_directory=str(folder), counters_required=args.require_counters,
                  binaries={key: dict(path=str(getattr(args, key)), sha256=hashlib.sha256(getattr(args, key).read_bytes()).hexdigest())
                            for key in ['baseline', 'candidate']},
                  script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), cases=[])
    active = None

    def run(name, function, screening=False, budget=False, invalidation=False):
        nonlocal active
        active = Exercise(args, folder, report, name)
        active.start(); function(active); active.stop()
        active.collect(screening, budget, invalidation)
        active = None

    try:
        if args.suite in ['all', 'mutation']:
            run('mutation', mutation_suite, screening=True, invalidation=True)
        if args.suite in ['all', 'edges']:
            for width in [2, 31, 32, 33, 127, 129, 511, 512, 513, 4096]:
                run('dim-' + str(width), lambda test, width=width: edge_suite(test, width, 'normal'),
                    screening=32 <= width <= 512)
            for distribution in ['near_constant', 'extreme', 'signed_zero']:
                run(distribution, lambda test, distribution=distribution: edge_suite(test, 129, distribution))
        if args.suite in ['all', 'budget']:
            run('budget', budget_suite, screening=True, budget=True)
        report['passed'] = True
    except BaseException:
        report['failure'] = traceback.format_exc()
        raise
    finally:
        if active is not None:
            active.close()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(dict(passed=True, cases=len(report['cases']),
                          oracle_queries=sum(case['oracle_queries'] for case in report['cases']),
                          artifact_directory=str(folder))), flush=True)


if __name__ == '__main__':
    main()
