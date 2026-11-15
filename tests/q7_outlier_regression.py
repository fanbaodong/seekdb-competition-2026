"""Untimed independent black-box checks for bounded robust Q7 coding.

Run with Linux Python + NumPy:
  python3 outlier_guard_integration.py --binary /absolute/minivectordb --output NEW.json

Inputs, wire transcripts, stderr and exact float32 fixture bits are retained.
This is not a performance benchmark or an official checker. Optional compile-time
Q7_TEST counters can establish that build/regroup/invalidation paths executed;
without counters the report claims only black-box result correctness.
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
SUPPORT = ROOT
sys.path.insert(0, str(SUPPORT))
from stdio_regression import Session


def literal(values):
    # Every finite float32 is represented exactly as a Python double; repr
    # round-trips that double, and hence preserves the input float32 bit pattern.
    return "'[" + ','.join(repr(float(value)) for value in values) + "]'"


def fingerprint(rows):
    h = hashlib.sha256()
    for identity in sorted(rows):
        row = rows[identity]
        h.update(json.dumps([identity, row['bucket'], row['label']],
                            separators=(',', ':')).encode())
        h.update(row['v'].astype('<f4', copy=False).tobytes())
    return h.hexdigest()


def fixture(kind, width, count, seed):
    rng = np.random.default_rng(seed)
    if kind == 'wide':
        # Dyadic coordinates make normal distances and deliberate ties exactly
        # representable under any ordinary float64 reduction order.
        vectors = (rng.integers(-1024, 1025, size=(count, width)) / 256).astype(np.float32)
    elif kind == 'subnormal':
        bits = rng.integers(0, 16, size=(count, width), dtype=np.uint32)
        vectors = bits.view(np.float32)
    elif kind == 'adjacent':
        bits = np.uint32(0x3f800000) + rng.integers(0, 2, size=(count, width), dtype=np.uint32)
        vectors = bits.view(np.float32)
    else:
        raise ValueError(kind)
    rows = {}
    for pos, vector in enumerate(vectors):
        identity = 1000 + pos
        rows[identity] = dict(id=identity, bucket=pos % 4, label='g'+str((pos*3) % 5),
                              v=vector.copy())
    # Extremely wide global range, but one large scalar per exceptional row.
    # One-term huge distances avoid testing reduction-order differences in the
    # old exact kernel instead of the new screening algorithm.
    maximum = np.finfo(np.float32).max
    rows[1000]['v'][0] = maximum
    rows[1001]['v'][1] = -maximum
    anchor = np.zeros(width, dtype=np.float32) if kind != 'adjacent' else np.ones(width, dtype=np.float32)
    for identity in [2**63-1, 2**53+1, 2**53, -(2**63), -7, 7]:
        rows[identity] = dict(id=identity, bucket=2, label='ties', v=anchor.copy())
    rows[7]['v'][2] = np.float32(-0.0) if kind != 'adjacent' else np.float32(1.0)
    return rows, anchor


class Exercise:
    def __init__(self, args, root, report, name, width, rows):
        self.args, self.root, self.name = args, root / name, name
        self.width, self.rows = width, rows
        self.root.mkdir()
        self.session = None
        self.logs = []
        self.result = dict(name=name, width=width, initial_rows=len(rows), queries=0,
                           responses=0, full_row_bitwise_checks=0, checkpoints=[],
                           sample_layouts=[], counters=[])
        report['cases'].append(self.result)
        ordered = list(rows)
        np.save(self.root / 'initial-vector-bits.npy',
                np.stack([rows[i]['v'] for i in ordered]).view(np.uint32), allow_pickle=False)
        (self.root / 'initial-metadata.json').write_text(json.dumps(
            [[i, rows[i]['bucket'], rows[i]['label']] for i in ordered], indent=2)+'\n')
        self.result['initial_state_sha256'] = fingerprint(rows)

    def start(self):
        assert self.session is None
        self.session = Session([str(self.args.binary), '--data', '{data_dir}'],
                               self.root / 'data', self.root / 'logs', self.args.timeout)
        self.logs.append(self.session.log_path)

    def stop(self):
        if self.session:
            self.session.finish()
            self.session.close()
            self.session = None

    def close(self):
        if self.session:
            self.session.close()
            self.session = None

    def sql(self, statement):
        self.result['responses'] += 1
        return self.session.sql(statement, ident=self.name+':'+str(self.result['responses']))

    def create(self):
        self.sql('CREATE TABLE t (id BIGINT PRIMARY KEY, bucket BIGINT, label VARCHAR(16),'
                 'v VECTOR('+str(self.width)+'));')
        ordered = list(self.rows.values())
        for first in range(0, len(ordered), 64):
            batch = ordered[first:first+64]
            text = ','.join('('+str(r['id'])+','+str(r['bucket'])+",'"+r['label']+"',"+literal(r['v'])+')'
                            for r in batch)
            answer = self.sql('INSERT INTO t VALUES '+text+';')
            assert answer['affected_rows'] == len(batch)
        self.sql('CREATE VECTOR INDEX ix_t ON t(v);')

    def query(self, query, bucket=None, label=None, k=10, repeats=1):
        query = np.asarray(query, dtype=np.float32)
        assert len(query) == self.width and np.isfinite(query).all()
        eligible = [r for r in self.rows.values()
                    if (bucket is None or r['bucket'] == bucket)
                    and (label is None or r['label'] == label)]
        # Independent vectorized float64 full distance computation + complete
        # Python sorting. BIGINT IDs remain Python integers, never float64 keys.
        if eligible:
            matrix = np.stack([r['v'] for r in eligible]).astype(np.float64)
            delta = matrix - query.astype(np.float64)
            squares = np.sum(delta * delta, axis=1, dtype=np.float64)
            wanted = sorted(zip(squares.tolist(), eligible),
                            key=lambda pair: (pair[0], pair[1]['id']))[:k]
        else:
            wanted = []
        predicates = []
        if bucket is not None:
            predicates.append('bucket='+str(bucket))
        if label is not None:
            predicates.append("label='"+label+"'")
        sql = 'SELECT id,L2_DISTANCE(v,'+literal(query)+') AS d,bucket,label,v FROM t'
        if predicates:
            sql += ' WHERE '+' AND '.join(predicates)
        sql += ' ORDER BY d LIMIT '+str(k)+';'
        for _ in range(repeats):
            answer = self.sql(sql)
            assert answer['columns'] == ['id', 'd', 'bucket', 'label', 'v']
            actual = answer['rows']
            assert len(actual) == len(wanted), ('count', self.name, bucket, label)
            for got, (squared, row) in zip(actual, wanted):
                assert type(got[0]) is int and got[0] == row['id'], (
                    'exact PK order', self.name, bucket, label, got[0], row['id'])
                assert math.isclose(got[1], math.sqrt(squared), rel_tol=2e-12, abs_tol=0.0), (
                    'distance', self.name, row['id'], got[1], math.sqrt(squared))
                assert got[2:4] == [row['bucket'], row['label']]
                assert np.asarray(got[4], dtype='<f4').tobytes() == row['v'].astype('<f4', copy=False).tobytes(), (
                    'returned vector bits', self.name, row['id'])
            self.result['queries'] += 1

    def verify_all_rows(self):
        actual = self.sql('SELECT id,bucket,label,v FROM t ORDER BY id;')['rows']
        assert len(actual) == len(self.rows)
        for got, identity in zip(actual, sorted(self.rows)):
            row = self.rows[identity]
            assert type(got[0]) is int and got[:3] == [identity, row['bucket'], row['label']]
            assert np.asarray(got[3], dtype='<f4').tobytes() == row['v'].astype('<f4', copy=False).tobytes()
            self.result['full_row_bitwise_checks'] += 1

    def sample_layout(self, name, grouped):
        # This independent model records that the fixture's deterministic
        # sample changes under grouping. It is NOT internal path evidence.
        physical = list(self.rows.values())
        positions = {r['id']: i for i, r in enumerate(physical)}
        layout = sorted(physical, key=lambda r: (r['bucket'], positions[r['id']])) if grouped else physical
        size = min(len(layout), 8192 // self.width)
        selected = [layout[i*(len(layout)-1)//(size-1)] for i in range(size)]
        sample = np.concatenate([r['v'] for r in selected])
        order = np.sort(sample.astype(np.float64))
        low, high = float(order[1]), float(order[-2])
        all_values = np.stack([r['v'] for r in physical]).astype(np.float64)
        data_low, data_high = float(all_values.min()), float(all_values.max())
        padding = (high-low)*0.125
        candidate_low = float(np.float32(max(data_low, low-padding)))
        candidate_high = float(np.float32(min(data_high, high+padding)))
        narrowed = candidate_high > candidate_low and data_high-data_low > 2*(candidate_high-candidate_low)
        self.result['sample_layouts'].append(dict(name=name, grouped=grouped,
            ids=[r['id'] for r in selected], samples_sha256=hashlib.sha256(sample.tobytes()).hexdigest(),
            global_interval=[data_low, data_high], sampled_interval=[candidate_low, candidate_high],
            modeled_guard_narrows=narrowed))

    def checkpoint(self, label):
        self.result['checkpoints'].append(dict(label=label, queries=self.result['queries'],
            rows=len(self.rows), state_sha256=fingerprint(self.rows)))

    def counters(self):
        total = {}
        for path in self.logs:
            for line in path.read_text(errors='replace').splitlines():
                if line.startswith('Q7_TEST '):
                    counter = json.loads(line[len('Q7_TEST '):])
                    self.result['counters'].append(counter)
                    for k, v in counter.items():
                        total[k] = max(total.get(k, 0), v) if k.startswith('peak_') else total.get(k, 0)+v
        self.result['counter_totals'] = total
        if self.args.require_counters:
            assert total.get('builds', 0) >= 2 and total.get('group_rebuilds', 0) >= 1
            assert total.get('screened', 0) > 0 and total.get('invalidations', 0) > 0
            assert total.get('peak_index_bytes', 0) <= 2*1024*1024


def exercise(args, root, report, kind, width, count, seed):
    rows, anchor = fixture(kind, width, count, seed)
    case = Exercise(args, root, report, kind, width, rows)
    try:
        case.start()
        case.create()
        case.verify_all_rows()
        case.sample_layout('before-regroup', False)
        case.query(anchor, repeats=5)
        case.checkpoint('unfiltered warmup, extreme global range')
        # First equal filter builds a cache; subsequent uses permit Q7 regroup.
        case.query(anchor, bucket=2, repeats=5)
        case.query(anchor, bucket=0, repeats=3)
        case.query(anchor, repeats=3)
        case.sample_layout('after-regroup', True)
        before, after = case.result['sample_layouts']
        assert before['ids'] != after['ids'], 'fixture failed to change sample row layout'
        assert before['modeled_guard_narrows'] and after['modeled_guard_narrows']
        case.checkpoint('regroup changes samples after strong range narrowing')
        # Query both source outliers exactly, then query beyond the coding
        # interval at another coordinate. All finite values retain exact TopK.
        case.query(case.rows[1000]['v'], repeats=2)
        case.query(case.rows[1001]['v'], repeats=2)
        far = anchor.copy(); far[3] = np.finfo(np.float32).max
        case.query(far, repeats=2)
        case.query(far, bucket=3, repeats=2)
        case.query(anchor, label='ties', repeats=2)
        case.query(anchor, bucket=99, repeats=2)
        case.checkpoint('clipped queries, exact PK ties, and empty filter')
        original = copy.deepcopy(case.rows)
        case.sql('BEGIN;')
        changed = anchor.copy(); changed[0] = np.finfo(np.float32).max
        case.sql('UPDATE t SET v='+literal(changed)+',bucket=2 WHERE id=1003;')
        case.rows[1003]['v'] = changed
        case.rows[1003]['bucket'] = 2
        case.sql('DELETE FROM t WHERE id=1000;')
        del case.rows[1000]
        case.query(anchor, repeats=4)
        case.query(anchor, bucket=2, repeats=4)
        case.query(changed, repeats=2)
        case.verify_all_rows()
        case.checkpoint('transaction sees UPDATE and DELETE, rebuild then regroup')
        case.sql('ROLLBACK;')
        case.rows = original
        case.query(anchor, repeats=4)
        case.query(anchor, bucket=2, repeats=4)
        case.query(case.rows[1000]['v'], repeats=2)
        case.verify_all_rows()
        case.checkpoint('ROLLBACK restores original rows, offsets and repeated query results')
        # Committed mutations remove one extreme and move the other. Regrouping
        # must recompute against this visible version and survive reopening.
        changed = anchor.copy(); changed[-1] = -np.finfo(np.float32).max
        case.sql('UPDATE t SET v='+literal(changed)+',bucket=3 WHERE id=1002;')
        case.rows[1002]['v'] = changed
        case.rows[1002]['bucket'] = 3
        case.sql('DELETE FROM t WHERE id=1001;')
        del case.rows[1001]
        case.query(anchor, repeats=4)
        case.query(anchor, bucket=3, repeats=4)
        case.verify_all_rows()
        case.stop()
        case.start()
        case.query(anchor, repeats=4)
        case.query(anchor, bucket=3, repeats=4)
        case.query(changed, repeats=2)
        case.verify_all_rows()
        case.checkpoint('committed UPDATE/DELETE and restart preserve exact bits')
        case.stop()
        case.counters()
    finally:
        case.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=float, default=30)
    parser.add_argument('--require-counters', action='store_true')
    args = parser.parse_args()
    assert __debug__, 'Assertions must remain enabled'
    args.binary = args.binary.resolve()
    args.output = args.output.resolve()
    assert args.binary.is_file() and not args.output.exists()
    root = Path(str(args.output)+'.artifacts')
    assert not root.exists()
    root.mkdir(parents=True)
    report = dict(passed=False, kind='untimed independent black-box integration',
                  binary=str(args.binary), binary_sha256=hashlib.sha256(args.binary.read_bytes()).hexdigest(),
                  script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  helper_sha256=hashlib.sha256((SUPPORT/'stdio_regression.py').read_bytes()).hexdigest(),
                  artifacts=str(root), cases=[],
                  path_evidence='required compile-time counters' if args.require_counters else
                                'black-box outputs only; no claim an internal index path executed')
    try:
        for kind, width, count, seed in [('wide',128,768,61161), ('subnormal',33,640,61162),
                                          ('adjacent',32,640,61163)]:
            exercise(args, root, report, kind, width, count, seed)
        report['passed'] = True
    except BaseException:
        report['error'] = traceback.format_exc()
        raise
    finally:
        args.output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({k: report[k] for k in ['passed','binary_sha256','artifacts']}))


if __name__ == '__main__':
    main()
