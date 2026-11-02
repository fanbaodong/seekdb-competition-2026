#!/usr/bin/env python3
"""Local AMD bridge threading experiment, not an official scoring harness.

Every process builds and frees its own graph. No graph is reused between runs.
The ten configurations are five thread settings crossed with default/PASSIVE
wait policies; two interleaved rounds produce at most twenty measured processes.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time


HERE = Path(__file__).resolve().parent
BUILD_PARAMS = {
    'OB_CUVS_GRAPH_DEGREE': '160',
    'OB_CUVS_INTERMEDIATE_DEGREE': '256',
    'OB_CUVS_NNDESCENT_NITER': '50',
}


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bench', type=Path, default=HERE / 'bridge' / 'bench_cagra',
                        help='already compiled bench_cagra executable')
    parser.add_argument('--bridge-dir', type=Path,
                        help='runtime bridge directory (default: bench executable directory)')
    parser.add_argument('--base', type=Path, default=Path('/seekdb_workspace/datasets/base.f32'))
    parser.add_argument('--query', type=Path, default=Path('/seekdb_workspace/datasets/query.f32'))
    parser.add_argument('--dim', type=int, default=128)
    parser.add_argument('--output', type=Path,
                        default=Path.cwd() / ('thread-sweep-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')),
                        help='new directory for all raw logs, reference IDs and JSON results')
    parser.add_argument('--timeout', type=float, default=90.0, help='per-process timeout in seconds')
    parser.add_argument('--budget', type=float, default=1200.0, help='total wall-time budget in seconds')
    parser.add_argument('--rounds', type=int, default=2, help='interleaved repetitions per configuration')
    parser.add_argument('--skip-warmup', action='store_true',
                        help='omit the separate disposable-graph hardware warmup process')
    args = parser.parse_args()
    if args.dim < 1 or args.timeout <= 0 or args.budget <= 0 or args.rounds < 1:
        parser.error('dim, timeout, budget and rounds must be positive')
    args.bench = args.bench.resolve()
    args.bridge_dir = (args.bridge_dir or args.bench.parent).resolve()
    args.base, args.query, args.output = args.base.resolve(), args.query.resolve(), args.output.resolve()
    return args


def cpu_stat_path():
    candidates = []
    try:
        for line in Path('/proc/self/cgroup').read_text().splitlines():
            fields = line.split(':', 2)
            if len(fields) == 3 and fields[0] == '0' and fields[1] == '':
                candidate = Path('/sys/fs/cgroup') / fields[2].lstrip('/') / 'cpu.stat'
                if '..' not in candidate.parts:
                    candidates.append(candidate)
    except OSError:
        pass
    candidates.append(Path('/sys/fs/cgroup/cpu.stat'))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def read_cpu_stat(path):
    if path is None:
        return {'available': False, 'values': {}}
    try:
        values = {}
        for line in path.read_text().splitlines():
            fields = line.split()
            if len(fields) == 2:
                try:
                    values[fields[0]] = int(fields[1])
                except ValueError:
                    pass
        return {'available': True, 'path': str(path), 'values': values}
    except OSError as exc:
        return {'available': False, 'path': str(path), 'error': str(exc), 'values': {}}


def parse_output(path):
    metrics, snapshots, errors = [], [], []
    for line in path.read_text(errors='replace').splitlines():
        for prefix, target in (('METRIC ', metrics), ('SNAPSHOT ', snapshots)):
            if line.startswith(prefix):
                try:
                    target.append(json.loads(line[len(prefix):]))
                except ValueError as exc:
                    errors.append(str(exc))
    return {'metrics': metrics, 'snapshots': snapshots, 'parse_errors': errors}


def run_one(name, config, command, args, deadline, stat_path):
    remaining = deadline - time.monotonic()
    item = {'name': name, 'omp': dict(config), 'graph_parameters': dict(BUILD_PARAMS),
            'status': 'NOT_RUN_BUDGET', 'exit_code': None}
    if remaining <= 0:
        return item
    timeout = min(args.timeout, remaining)
    stdout_path = args.output / (name + '.stdout.log')
    stderr_path = args.output / (name + '.stderr.log')
    item.update(stdout_file=stdout_path.name, stderr_file=stderr_path.name,
                timeout_seconds=timeout, command=command)
    env = os.environ.copy()
    # These are benchmark controls only. Every process has the same graph
    # parameters and search defaults; no production evaluation phase is altered.
    for key in list(env):
        if key.startswith('OB_CUVS_'):
            env.pop(key)
    env.update(BUILD_PARAMS)
    for key, value in config.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    env['LD_LIBRARY_PATH'] = f'{args.bridge_dir}:/opt/hipvs/lib:/opt/rocm/lib'
    before = read_cpu_stat(stat_path)
    start = time.monotonic()
    print(f'Running {name}: OMP_NUM_THREADS={config["OMP_NUM_THREADS"] or "default"}, '
          f'OMP_WAIT_POLICY={config["OMP_WAIT_POLICY"] or "default"}', file=sys.stderr, flush=True)
    with stdout_path.open('wb') as stdout, stderr_path.open('wb') as stderr:
        process = None
        try:
            process = subprocess.Popen(command, env=env, stdout=stdout, stderr=stderr)
            item['exit_code'] = process.wait(timeout=timeout)
            item['status'] = 'COMPLETED' if item['exit_code'] == 0 else 'FAILED'
        except subprocess.TimeoutExpired:
            process.kill()
            item['exit_code'] = process.wait()
            item['status'] = 'TIMEOUT'
        except OSError as exc:
            item.update(status='LAUNCH_FAILED', error=str(exc))
    item['wall_seconds'] = time.monotonic() - start
    after = read_cpu_stat(stat_path)
    item['cpu_stat_before'], item['cpu_stat_after'] = before, after
    item['cpu_stat_delta'] = {
        key: after['values'][key] - value
        for key, value in before['values'].items() if key in after['values']
    }
    item.update(parse_output(stdout_path))
    if item['status'] == 'COMPLETED' and ({m.get('topk') for m in item['metrics']} != {10, 100}
                                        or item['parse_errors']):
        item['status'] = 'INVALID_BENCH_OUTPUT'
    (args.output / (name + '.json')).write_text(json.dumps(item, indent=2) + '\n')
    return item


def main():
    args = parse_args()
    started = time.monotonic()
    deadline = started + args.budget
    args.output.mkdir(parents=True, exist_ok=False)
    summary = {'scope': 'local bridge threading experiment; no official score or performance assertion',
               'started_utc': datetime.now(timezone.utc).isoformat(),
               'output': str(args.output), 'budget_seconds': args.budget,
               'per_process_timeout_seconds': args.timeout, 'rounds': args.rounds,
               'graph_reuse': False, 'cases': [], 'status': 'RUNNING'}
    exit_code = 0
    try:
        if not args.bench.is_file():
            raise ValueError(f'compiled benchmark missing: {args.bench}')
        import numpy as np
        from exact_ground_truth import exact_topk
        row_bytes = 4 * args.dim
        base_size, query_size = args.base.stat().st_size, args.query.stat().st_size
        if base_size % row_bytes or query_size % row_bytes:
            raise ValueError('raw FP32 file length is not a whole number of rows')
        n, nq = base_size // row_bytes, query_size // row_bytes
        if n < 100 or nq < 1:
            raise ValueError('at least 100 base rows and one query are required')
        base = np.fromfile(args.base, dtype=np.float32).reshape(n, args.dim)
        queries = np.fromfile(args.query, dtype=np.float32).reshape(nq, args.dim)
        print(f'Preparing sorted exact Top-100: n={n}, nq={nq}, dim={args.dim}', file=sys.stderr, flush=True)
        gt = exact_topk(base, queries, k=100)
        gt_path = args.output / 'exact-top100.ivecs'
        with gt_path.open('wb') as stream:
            for row in gt:
                stream.write(np.int32(100).tobytes())
                stream.write(row.astype(np.int32, copy=False).tobytes())
        del base, queries, gt
        summary['dataset'] = {'base': str(args.base), 'query': str(args.query),
                              'rows': n, 'queries': nq, 'dim': args.dim,
                              'reference': str(gt_path), 'reference_order': 'distance_then_id'}
        command = [str(args.bench), '--base', str(args.base), '--n', str(n), '--dim', str(args.dim),
                   '--query', str(args.query), '--nq', str(nq), '--gt', str(gt_path),
                   '--bench-nq', str(nq), '--no-snapshot']
        stat_path = cpu_stat_path()
        summary['cpu_stat_source'] = str(stat_path) if stat_path else None
        configs = []
        for threads in (None, '1', '4', '8', '16'):
            for wait_policy in (None, 'PASSIVE'):
                name = f'threads-{threads or "default"}-wait-{wait_policy or "default"}'
                configs.append((name, {'OMP_NUM_THREADS': threads, 'OMP_WAIT_POLICY': wait_policy}))
        summary['configurations'] = [{'name': name, 'omp': config} for name, config in configs]
        if not args.skip_warmup:
            # Disposable first process warms GPU/runtime state. It exits before
            # measured cases start, so its graph cannot be reused by them.
            summary['warmup'] = run_one('warmup-disposable',
                                       {'OMP_NUM_THREADS': '4', 'OMP_WAIT_POLICY': 'PASSIVE'},
                                       command, args, deadline, stat_path)
        for repeat in range(args.rounds):
            # Each round interleaves all configurations; reverse the second
            # round to reduce a fixed ordering/thermal advantage.
            order = configs if repeat % 2 == 0 else list(reversed(configs))
            for name, config in order:
                summary['cases'].append(run_one(f'round-{repeat + 1}-{name}', config, command,
                                                args, deadline, stat_path))
                summary['elapsed_seconds'] = time.monotonic() - started
                (args.output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
        summary['status'] = ('BUDGET_EXHAUSTED' if any(c['status'] == 'NOT_RUN_BUDGET'
                                                    for c in summary['cases']) else 'FINISHED')
        summary['counts'] = {state: sum(c['status'] == state for c in summary['cases'])
                             for state in sorted({c['status'] for c in summary['cases']})}
    except Exception as exc:
        summary.update(status='SETUP_FAILED', error=f'{type(exc).__name__}: {exc}')
        exit_code = 1
    finally:
        summary['elapsed_seconds'] = time.monotonic() - started
        (args.output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
        # The only stdout document is the final JSON. Progress goes to stderr.
        print(json.dumps(summary, indent=2), flush=True)
    return exit_code


if __name__ == '__main__':
    raise SystemExit(main())
