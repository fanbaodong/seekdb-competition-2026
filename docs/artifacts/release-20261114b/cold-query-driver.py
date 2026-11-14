"""First four requests from fresh DB processes; exclusive CPU window required."""
import hashlib
import inspect
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / 'repo/tests'))
os.environ['PATH'] = '/mnt/wsl/docker-desktop/cli-tools/usr/bin:' + os.environ['PATH']
import benchmark_protocol as driver

OUTPUT = ROOT / 'final-simd-cold-results.json'
assert not OUTPUT.exists()
BUILD = Path(tempfile.mkdtemp(prefix='mvdb-final-simd-cold-'))
IMAGES = {
    'baseline': 'sha256:5f2ae4db69536b5047e7dae2c43e850a2a2983c907e20b60f321b1e93d51eb67',
    'simd': 'sha256:cddf1a640af5fd7d1cc977fa25fb20c05d1f0279feed3ca43c12ca8e5056f7dc',
}
SEEDS = [11681, 11682, 11683]
DISTRIBUTIONS = ['default', 'normal', 'uniform64']
report = {
    'passed': False, 'images': IMAGES, 'seeds': SEEDS, 'distributions': DISTRIBUTIONS,
    'scope': 'Native production-image binaries through JSONL; no query warmup before requests 1-4. '
             'Process and candidate-cache cold, not forced cold operating-system page cache. '
             'Ready, insert/commit and CREATE VECTOR INDEX times are reported separately. '
             'Not Docker T/B/M or an official score.',
    'rows': 10000, 'dimensions': 128, 'batch_rows': 100, 'queries': 4,
    'binary_sha256': {}, 'source_sha256': {}, 'runs': [],
}
for path in (Path(__file__), Path(driver.__file__)):
    report['source_sha256'][str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()


def save():
    OUTPUT.write_text(json.dumps(report, indent=2)+'\n')


try:
    for label, image in IMAGES.items():
        container = subprocess.check_output(['docker', 'create', image], text=True, timeout=30).strip()
        try:
            subprocess.run(['docker', 'cp', container+':/usr/local/bin/minivectordb', str(BUILD/label)],
                           check=True, capture_output=True, timeout=30)
        finally:
            subprocess.run(['docker', 'rm', container], check=True, capture_output=True, timeout=30)
        (BUILD/label).chmod(0o755)
        report['binary_sha256'][label] = hashlib.sha256((BUILD/label).read_bytes()).hexdigest()
    source = inspect.getsource(driver.workload)
    for distribution in DISTRIBUTIONS:
        code = source
        if distribution != 'default':
            for count in ('n', 'nq'):
                old = f'rng.random(({count}, 128), dtype=np.float32)'
                new = (f'rng.normal(size=({count}, 128)).astype(np.float32)' if distribution == 'normal'
                       else f'rng.random(({count}, 128)).astype(np.float32)')
                assert code.count(old) == 1
                code = code.replace(old, new)
        namespace = {'np': driver.np, 'encode': driver.encode}
        exec(compile(code, '<cold_'+distribution+'>', 'exec'), namespace)
        for index, seed in enumerate(SEEDS):
            _, inserts, queries, truth = namespace['workload'](seed, 10000, 4)
            order = ['baseline', 'simd'] if index % 2 == 0 else ['simd', 'baseline']
            for label in order:
                db = driver.Database(str(BUILD/label), False)
                try:
                    db.sql('CREATE TABLE t (id BIGINT PRIMARY KEY,bucket BIGINT,label VARCHAR(32),v VECTOR(128));')
                    begin, commit = [driver.encode({'id': 0, 'op': 'execute', 'sql': sql})
                                     for sql in ('BEGIN;', 'COMMIT;')]
                    start = time.perf_counter()
                    for wire in inserts:
                        db.request(begin)
                        db.request(wire)
                        db.request(commit)
                    load = time.perf_counter()-start
                    start = time.perf_counter()
                    db.sql('CREATE VECTOR INDEX t_v ON t(v);')
                    create_index = time.perf_counter()-start
                    samples = []
                    for number, ((group, wire), (ids, distances)) in enumerate(zip(queries, truth), 1):
                        start = time.perf_counter()
                        result = db.request(wire)
                        seconds = time.perf_counter()-start
                        assert [row[0] for row in result['rows']] == ids.tolist()
                        assert driver.np.allclose([row[1] for row in result['rows']], distances,
                                                  rtol=1e-10, atol=1e-10)
                        samples.append({'number': number, 'group': group, 'seconds': seconds})
                    row = {'distribution': distribution, 'seed': seed, 'variant': label,
                           'startup_seconds': db.last_startup_seconds, 'load_seconds': load,
                           'create_vector_index_seconds': create_index, 'first_four': samples,
                           'first_four_total_seconds': sum(item['seconds'] for item in samples),
                           'all_results_match_full_sort': True}
                    report['runs'].append(row)
                    save()
                    print(json.dumps({'distribution': distribution, 'seed': seed, 'variant': label,
                                      'first_four_ms': [round(item['seconds']*1000, 3) for item in samples]}), flush=True)
                    db.close_process()
                finally:
                    db.dispose()
    report['medians'] = {}
    for distribution in DISTRIBUTIONS:
        report['medians'][distribution] = {}
        for label in IMAGES:
            rows = [row for row in report['runs'] if row['distribution'] == distribution and row['variant'] == label]
            report['medians'][distribution][label] = {
                'query_seconds': {str(number): statistics.median(row['first_four'][number-1]['seconds'] for row in rows)
                                  for number in range(1, 5)},
                **{key: statistics.median(row[key] for row in rows) for key in
                   ('first_four_total_seconds', 'create_vector_index_seconds', 'load_seconds', 'startup_seconds')},
            }
    report['passed'] = True
except BaseException:
    report['error'] = traceback.format_exc()
    raise
finally:
    save()
print(json.dumps({'passed': report['passed'], 'medians': report.get('medians')}), flush=True)
