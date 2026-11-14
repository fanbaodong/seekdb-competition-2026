"""Alternating local T/B/M matrix with independent oracle and audited exits.

Requires Linux/WSL, NumPy, Docker and the same cgroup layout supported by
benchmark_cgroup.py. Run from the repository root, without Python -O:

    python3 tests/benchmark_matrix.py matrix.json results.json

Select a matching Docker client explicitly when PATH contains another version:

    python3 tests/benchmark_matrix.py matrix.json results.json \
        --docker-client /mnt/wsl/docker-desktop/cli-tools/usr/bin/docker

Example matrix.json (replace both placeholder image IDs with full local IDs):
    {
      "images": {"baseline": "sha256:<64 hex digits>",
                 "candidate": "sha256:<64 hex digits>"},
      "seeds": [11671, 11672, 11673],
      "distribution": "default"
    }

Distribution may be default, normal or uniform64. Two variants run AB/BA/AB;
three or more rotate their order unless an explicit three-row orders list is
provided. Output must be new. On any failure the matrix stops, retains evidence,
and remains passed=false: no automatic retry, score substitution or timeout
relaxation. This reports a local baseline comparison, never an official score.
"""
import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import traceback

import benchmark_cgroup as driver
import benchmark_lifecycle as lifecycle


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('config', type=Path, help='JSON images/seeds/distribution configuration')
    parser.add_argument('output', type=Path, help='New report JSON path; never overwritten')
    parser.add_argument('--docker-client', type=Path,
                        help='Docker executable; defaults to docker on PATH. Client/server versions must match.')
    args = parser.parse_args()
    assert __debug__, 'Run without Python -O: assertions enforce correctness and lifecycle checks'
    config = json.loads(args.config.read_text())
    output = args.output
    assert not output.exists(), 'Report already exists'
    assert not Path(str(output) + '.lifecycle').exists(), 'Lifecycle evidence directory already exists'
    assert not Path(str(output) + '.workload.py').exists(), 'Workload evidence file already exists'
    output.parent.mkdir(parents=True, exist_ok=True)
    driver.BoundedDatabase = lifecycle.ExplicitDatabase
    lifecycle.EVIDENCE = Path(str(output) + '.lifecycle')
    lifecycle.LIFECYCLES.clear()
    client = args.docker_client or Path(shutil.which('docker') or '')
    assert client.is_file() and client.name == 'docker', 'Provide a Linux Docker executable via --docker-client'
    client = client.resolve()
    os.environ['PATH'] = str(client.parent) + os.pathsep + os.environ['PATH']
    version = json.loads(driver.docker(['version', '--format', '{{json .}}'], 30).stdout)
    assert version['Client']['Version'] == version['Server']['Version'], 'Docker client/server version mismatch'
    images = config['images']
    assert 'baseline' in images and len(images) >= 2
    assert all(re.fullmatch('sha256:[0-9a-f]{64}', image) for image in images.values())
    seeds = config['seeds']
    assert len(seeds) == 3 and len(set(seeds)) == 3
    names = list(images)
    orders = config.get('orders', [names[i % len(names):] + names[:i % len(names)] for i in range(3)])
    assert len(orders) == 3 and all(sorted(order) == sorted(names) for order in orders)
    if len(names) == 2:
        assert orders == [names, names[::-1], names]
    mode = config.get('distribution', 'default')
    assert mode in ('default', 'normal', 'uniform64')
    source = inspect.getsource(driver.workload)
    if mode != 'default':
        for count in ('n', 'nq'):
            old = f'rng.random(({count}, 128), dtype=np.float32)'
            new = (f'rng.normal(size=({count}, 128)).astype(np.float32)' if mode == 'normal'
                   else f'rng.random(({count}, 128)).astype(np.float32)')
            assert source.count(old) == 1
            source = source.replace(old, new)
    namespace = {'np': driver.np, 'encode': driver.encode}
    exec(compile(source, '<explicit_workload>', 'exec'), namespace)
    Path(str(output) + '.workload.py').write_text(source)
    root = Path(__file__).resolve().parent
    sources = (Path(__file__), Path(driver.__file__), Path(lifecycle.__file__),
               root / 'benchmark_protocol.py', root / 'benchmark_spec.py')
    report = dict(
        passed=False, kind='local_spec_matrix_not_official', images=images, seeds=seeds,
        distribution=mode, orders=orders, trials=[], attempts=[], failures=[],
        scope='Baseline is the configured local image, not an organizer baseline. No official score conversion.',
        limits=dict(cpus=2, memory_mib=512, swap=False, rows=10000, dimensions=128,
                    queries=1000, K=10, batch_rows=100, warmup_queries=20),
        docker_versions={key: version[key]['Version'] for key in ('Client', 'Server')},
        docker_client=str(client),
        source_sha256={str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in sources},
        transport_lifecycle='Unique names per generation, explicit immutable-ID exit inspection and non-forced removal; '
                            'CLI exit deadline 20 seconds, Docker controls 30 seconds, phase deadline 300 seconds. '
                            'Any failure is retained and stops the matrix.',
    )
    driver.save(output, report)
    try:
        for seed, order in zip(seeds, orders):
            prepared = namespace['workload'](seed, 10000, 1000)
            for label in order:
                for kind in ('write', 'query'):
                    lifecycle_start = len(lifecycle.LIFECYCLES)
                    state = dict(variant=label, phase=kind, seed=seed, image=images[label],
                                 status='started', stage='initializing')
                    report['attempts'].append(state)
                    driver.save(output, report)
                    try:
                        with driver.deadline(300):
                            result = driver.phase(images[label], seed, prepared, kind, 30, state)
                        result['variant'] = label
                        result['container_lifecycle'] = lifecycle.LIFECYCLES[lifecycle_start:]
                        report['trials'].append(result)
                        state.update(status='passed', stage='complete')
                        driver.save(output, report)
                        print(json.dumps({key: result[key] for key in
                                          ('variant', 'phase', 'seed', 'T_seconds',
                                           'B_local_all_devices_bytes', 'M_cgroup_peak_bytes')}), flush=True)
                    except BaseException as error:
                        state['status'] = 'failed'
                        state['container_lifecycle'] = lifecycle.LIFECYCLES[lifecycle_start:]
                        report['failures'].append(dict(state, error_type=type(error).__name__,
                                                      error=repr(error), traceback=traceback.format_exc()))
                        raise
        assert len(report['trials']) == 6 * len(names) and not report['failures']
        report['aggregation'] = {}
        for name in names:
            if name != 'baseline':
                pair = [dict(trial, variant='candidate' if trial['variant'] == name else 'baseline')
                        for trial in report['trials'] if trial['variant'] in ('baseline', name)]
                report['aggregation'][name] = driver.aggregate(pair)
        report['medians'] = {
            name: {phase: {key: statistics.median(trial[key] for trial in report['trials']
                                                 if trial['variant'] == name and trial['phase'] == phase)
                           for key in ('T_seconds', 'B_local_all_devices_bytes', 'M_cgroup_peak_bytes')}
                   for phase in ('write', 'query')} for name in names
        }
        report['passed'] = True
    finally:
        driver.save(output, report)
    print(json.dumps({'passed': report['passed'], 'medians': report.get('medians'),
                      'aggregation': report.get('aggregation')}), flush=True)


if __name__ == '__main__':
    main()
