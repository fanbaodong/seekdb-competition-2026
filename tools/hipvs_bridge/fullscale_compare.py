#!/usr/bin/env python3
"""Compare candidate and previously passed bridge on 250K FP32 vectors.

This is a local bridge experiment, not SQL, an official frozen-baseline run,
Hidden250K validation, or a claim that all competition gates have passed.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


HERE = Path(__file__).resolve().parent
N, NQ, K = 250000, 4096, 100
PARAMS = {
    'OB_CUVS_BUILD_ALGO': 'nn_descent',
    'OB_CUVS_GRAPH_DEGREE': '160',
    'OB_CUVS_INTERMEDIATE_DEGREE': '256',
    'OB_CUVS_NNDESCENT_NITER': '50',
    'OB_CUVS_ITOPK_MIN': '512',
    'OB_CUVS_ITOPK_MULT': '4',
    'OB_CUVS_SEARCH_WIDTH': '8',
    'OB_CUVS_NUM_RANDOM_SAMPLINGS': '2',
}
BLAS_THREADS = {'OPENBLAS_NUM_THREADS': '16', 'MKL_NUM_THREADS': '16',
                'BLIS_NUM_THREADS': '16', 'OMP_NUM_THREADS': '16',
                'VECLIB_MAXIMUM_THREADS': '16', 'NUMEXPR_NUM_THREADS': '16'}


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bench', type=Path, help='candidate executable, built with the corrected benchmark harness')
    p.add_argument('--baseline-bench', type=Path,
                   help='same harness linked to the previously passed bridge without the new runtime policy')
    p.add_argument('--bridge-dir', type=Path, help='candidate library directory; defaults to bench parent')
    p.add_argument('--baseline-bridge-dir', type=Path, help='passed library directory; defaults to baseline bench parent')
    p.add_argument('--data-dir', type=Path, required=True, help='base.f32 and queries.f32 directory')
    p.add_argument('--dim', type=int, choices=(128, 256), default=128)
    p.add_argument('--dataset-label', default='public SIFT', help='descriptive provenance label; use a synthetic label for generated data')
    p.add_argument('--runtime-config', choices=('legacy', 'default'), default='legacy',
                   help='legacy uses the original explicit experiment settings; default tests the selected libraries without parameter overrides')
    p.add_argument('--output', type=Path, required=True, help='new output directory; existing directories are never overwritten')
    p.add_argument('--prepare-only', action='store_true', help='compute exact sorted references without running any GPU process')
    p.add_argument('--prepared-dir', type=Path, help='reuse only verified reference artifacts, never graphs, from a prior reference directory')
    p.add_argument('--case-timeout', type=float, default=900.0, help='per-process limit, at most 900 seconds')
    p.add_argument('--budget', type=float, default=3600.0, help='total wall budget including reference preparation, at most 3600 seconds')
    p.add_argument('--prepare-worker', action='store_true', help=argparse.SUPPRESS)
    a = p.parse_args()
    if not a.dataset_label.strip():
        p.error('--dataset-label must not be empty')
    if a.dim == 256 and a.dataset_label == 'public SIFT':
        p.error('--dim 256 requires an explicit --dataset-label; it must not be mislabeled as public SIFT')
    if not 0 < a.case_timeout <= 900 or not 0 < a.budget <= 3600:
        p.error('case-timeout must be in (0,900], budget in (0,3600]')
    if not a.prepare_only and (a.bench is None or a.baseline_bench is None):
        p.error('--bench and --baseline-bench are required unless --prepare-only is used')
    for name in ('data_dir', 'output', 'prepared_dir', 'bench', 'baseline_bench',
                 'bridge_dir', 'baseline_bridge_dir'):
        value = getattr(a, name)
        if value is not None:
            setattr(a, name, value.resolve())
    return a


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(data)
    return h.hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')


def identity(data_dir, dim):
    result = {'rows': N, 'dim': dim, 'queries': NQ, 'topk': K,
              'reference_version': 2, 'ordering': 'distance_then_id',
              'reference_tool_sha256': sha256(HERE / 'exact_ground_truth.py')}
    for name, rows in (('base.f32', N), ('queries.f32', NQ)):
        path = data_dir / name
        if path.stat().st_size != rows * dim * 4:
            raise ValueError(f'{name} must contain exactly {rows} x {dim} FP32 values')
        result[name] = {'sha256': sha256(path), 'bytes': path.stat().st_size}
    return result


def clean_environment():
    env = os.environ.copy()
    removed = []
    for key in list(env):
        if (key.startswith(('OB_CUVS_', 'OMP_', 'KMP_', 'GOMP_')) or
                key in BLAS_THREADS or key == 'LD_PRELOAD'):
            removed.append(key)
            del env[key]
    return env, sorted(removed)


def prepare_worker(args):
    # The parent starts this process with a bounded wall timeout and with BLAS
    # limits set before NumPy or its backend is imported.
    import numpy as np
    from exact_ground_truth import exact_topk
    args.output.mkdir(parents=True, exist_ok=False)
    data_identity = identity(args.data_dir, args.dim)
    base = np.fromfile(args.data_dir / 'base.f32', dtype=np.float32).reshape(N, args.dim)
    query = np.fromfile(args.data_dir / 'queries.f32', dtype=np.float32).reshape(NQ, args.dim)
    print(f'Computing sorted exact Top-100 for {args.dataset_label}: {N} x {args.dim}, {NQ} queries',
          file=sys.stderr, flush=True)
    gt = exact_topk(base, query, k=K, block_size=64)
    target = args.output / 'exact-top100.ivecs'
    with target.open('wb') as stream:
        for row in gt:
            stream.write(np.int32(K).tobytes())
            stream.write(row.astype(np.int32, copy=False).tobytes())
    write_json(args.output / 'manifest.json', {'input': data_identity,
               'reference_sha256': sha256(target), 'reference_bytes': target.stat().st_size,
               'blas_threads': BLAS_THREADS})
    return 0


def cpu_stat_path():
    candidates = []
    try:
        for line in Path('/proc/self/cgroup').read_text().splitlines():
            fields = line.split(':', 2)
            if len(fields) == 3 and fields[:2] == ['0', '']:
                path = Path('/sys/fs/cgroup') / fields[2].lstrip('/') / 'cpu.stat'
                if '..' not in path.parts:
                    candidates.append(path)
    except OSError:
        pass
    candidates.append(Path('/sys/fs/cgroup/cpu.stat'))
    return next((path for path in candidates if path.is_file()), None)


def cpu_stat(path):
    values = {}
    if path is not None:
        try:
            for line in path.read_text().splitlines():
                fields = line.split()
                if len(fields) == 2:
                    try:
                        values[fields[0]] = int(fields[1])
                    except ValueError:
                        pass
        except OSError:
            pass
    return values


def subprocess_log(command, env, prefix, timeout):
    stdout_path, stderr_path = Path(str(prefix) + '.stdout.log'), Path(str(prefix) + '.stderr.log')
    result = {'command': command, 'timeout_seconds': timeout, 'exit_code': None,
              'stdout_file': str(stdout_path), 'stderr_file': str(stderr_path)}
    start = time.monotonic()
    with stdout_path.open('wb') as out, stderr_path.open('wb') as err:
        process = None
        try:
            process = subprocess.Popen(command, env=env, stdout=out, stderr=err,
                                       start_new_session=(os.name == 'posix'))
            result['exit_code'] = process.wait(timeout=max(0.001, timeout))
            result['status'] = 'COMPLETED' if result['exit_code'] == 0 else 'FAILED'
        except subprocess.TimeoutExpired:
            if os.name == 'posix':
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
            result.update(status='TIMEOUT', exit_code=process.wait())
        except OSError as exc:
            result.update(status='LAUNCH_FAILED', error=str(exc))
    result['wall_seconds'] = time.monotonic() - start
    return result


def verify_reference(reference_dir, expected):
    manifest = json.loads((reference_dir / 'manifest.json').read_text())
    gt = reference_dir / 'exact-top100.ivecs'
    if manifest['input'] != expected or manifest['reference_sha256'] != sha256(gt):
        raise ValueError('reference input/tool/file identity mismatch')
    if gt.stat().st_size != NQ * (K + 1) * 4:
        raise ValueError('reference file length mismatch')
    return gt


def reject_nonfinite(value):
    raise ValueError(f'non-finite JSON number {value}')


def parse_metrics(path):
    metrics, snapshots = [], []
    for line in path.read_text(errors='replace').splitlines():
        for prefix, result in (('METRIC ', metrics), ('SNAPSHOT ', snapshots)):
            if line.startswith(prefix):
                result.append(json.loads(line[len(prefix):], parse_constant=reject_nonfinite))
    if len(metrics) != 2 or {m.get('topk') for m in metrics} != {10, 100}:
        raise ValueError('missing or duplicate independent Top-10 / Top-100 metrics')
    if len(snapshots) != 1 or snapshots[0].get('first_query_ids_equal') is not True:
        raise ValueError('missing successful snapshot reload identity check')
    for metric in metrics:
        if metric.get('nq') != NQ:
            raise ValueError('benchmark did not query all 4096 rows')
        for field in ('build_s', 'build_first_query_s', 'batch_seconds', 'batch_qps',
                      'single_seconds', 'single_qps'):
            value = metric.get(field, -1)
            if not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f'invalid measurement {field}')
        for field in ('batch_recall', 'single_recall'):
            if not 0 <= metric.get(field, -1) <= 1:
                raise ValueError(f'invalid recall {field}')
    return metrics, snapshots


def run_case(label, bench, bridge_dir, args, reference, deadline, stat_path):
    item = {'name': label, 'status': 'NOT_RUN_BUDGET'}
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return item
    env, removed = clean_environment()
    parameters = PARAMS if args.runtime_config == 'legacy' else {}
    env.update(parameters)
    env['LD_LIBRARY_PATH'] = f'{bridge_dir}:/opt/hipvs/lib:/opt/rocm/lib'
    item.update(parameters=parameters, runtime_config=args.runtime_config, cleared_environment_names=removed,
                thread_environment={}, thread_policy='library default (no external OMP/KMP overrides)',
                bridge_directory=str(bridge_dir))
    command = [str(bench), '--base', str(args.data_dir / 'base.f32'), '--n', str(N),
               '--dim', str(args.dim), '--query', str(args.data_dir / 'queries.f32'),
               '--nq', str(NQ), '--gt', str(reference), '--bench-nq', str(NQ)]
    before = cpu_stat(stat_path)
    print(f'Running {label}: fresh graph, default library thread policy', file=sys.stderr, flush=True)
    item.update(subprocess_log(command, env, args.output / label, min(args.case_timeout, remaining)))
    after = cpu_stat(stat_path)
    item.update(cpu_stat_source=str(stat_path) if stat_path else None,
                cpu_stat_before=before, cpu_stat_after=after,
                cpu_stat_delta={key: after[key] - value for key, value in before.items() if key in after})
    if item['status'] == 'COMPLETED':
        try:
            item['metrics'], item['snapshots'] = parse_metrics(Path(item['stdout_file']))
        except (ValueError, KeyError, TypeError) as exc:
            item.update(status='INVALID_BENCH_OUTPUT', error=str(exc))
    write_json(args.output / (label + '.json'), item)
    return item


def compare(cases):
    if any(case['status'] != 'COMPLETED' for case in cases) or len(cases) != 4:
        return {'status': 'INCOMPLETE', 'gates': 'not established'}
    pairs = []
    for bidx, cidx in ((0, 1), (3, 2)):
        baseline, candidate = cases[bidx], cases[cidx]
        b = {m['topk']: m for m in baseline['metrics']}
        c = {m['topk']: m for m in candidate['metrics']}
        checks, deltas = {}, {}
        for k in (10, 100):
            for kind in ('single', 'batch'):
                delta = c[k][kind + '_recall'] - b[k][kind + '_recall']
                label = f'{kind}_top{k}'
                deltas[label] = delta
                checks[label + '_minimum'] = c[k][kind + '_recall'] >= 0.95
                checks[label + '_baseline_delta'] = delta >= -0.005 - 1e-12
        pairs.append({'baseline': baseline['name'], 'candidate': candidate['name'],
                      'build_call_ratio': b[10]['build_s'] / c[10]['build_s'],
                      'build_first_query_ratio': b[10]['build_first_query_s'] / c[10]['build_first_query_s'],
                      'single_query_ratio_geomean': math.sqrt((c[10]['single_qps'] / b[10]['single_qps']) *
                                                              (c[100]['single_qps'] / b[100]['single_qps'])),
                      'recall_deltas': deltas, 'recall_checks': checks,
                      'recall_pass': all(checks.values())})
    return {'status': 'COMPLETE', 'gates': 'local recall and harness ID/snapshot checks only',
            'recall_pass': all(pair['recall_pass'] for pair in pairs), 'pairs': pairs,
            'build_first_query_ratio_geomean': math.sqrt(pairs[0]['build_first_query_ratio'] * pairs[1]['build_first_query_ratio']),
            'single_query_ratio_geomean': math.sqrt(pairs[0]['single_query_ratio_geomean'] * pairs[1]['single_query_ratio_geomean'])}


def main():
    args = arguments()
    if args.prepare_worker:
        return prepare_worker(args)
    args.output.mkdir(parents=True, exist_ok=False)
    started, stat_path = time.monotonic(), cpu_stat_path()
    deadline = started + args.budget
    summary = {'scope': f'{args.dataset_label}: local {N} x {args.dim} bridge ABBA comparison; not SQL or official scoring',
               'dataset_label': args.dataset_label,
               'baseline_kind': 'explicitly selected comparison library; see binary hashes, not an official frozen-baseline score',
               'runtime_config': args.runtime_config,
               'started_utc': datetime.now(timezone.utc).isoformat(), 'cases': [],
               'graph_reuse': False, 'order': ['baseline-1', 'candidate-1', 'candidate-2', 'baseline-2'],
               'limitations': ['No Hidden250K', 'No SQL DDL lifecycle timing',
                               'No official frozen-baseline score', 'No GPU profiler or resource gate verdict']}
    exit_code = 0
    try:
        expected = identity(args.data_dir, args.dim)
        summary['input'] = expected
        reference_dir = args.prepared_dir or args.output / 'reference'
        if args.prepared_dir is None:
            env, removed = clean_environment()
            env.update(BLAS_THREADS)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('budget exhausted before reference preparation')
            command = [sys.executable, str(Path(__file__).resolve()), '--prepare-only', '--prepare-worker',
                       '--data-dir', str(args.data_dir), '--output', str(reference_dir),
                       '--dim', str(args.dim), '--dataset-label', args.dataset_label]
            summary['preparation'] = subprocess_log(command, env, args.output / 'prepare',
                                                   min(args.case_timeout, remaining))
            summary['preparation'].update(blas_threads=BLAS_THREADS, cleared_environment_names=removed)
            if summary['preparation']['status'] != 'COMPLETED':
                raise RuntimeError('reference preparation did not complete; inspect prepare logs')
        reference = verify_reference(reference_dir, expected)
        summary['reference'] = str(reference)
        if args.prepare_only:
            summary['status'] = 'REFERENCE_READY_NO_GPU_RUN'
        else:
            bridge_dirs = [args.baseline_bridge_dir or args.baseline_bench.parent,
                           args.bridge_dir or args.bench.parent]
            programs = [args.baseline_bench, args.bench]
            summary['binaries'] = {}
            for name, bench, bridge_dir in zip(('baseline', 'candidate'), programs, bridge_dirs):
                library = bridge_dir / 'libseekdb_cuvs_bridge.so'
                summary['binaries'][name] = {'bench': str(bench), 'bench_sha256': sha256(bench),
                                            'bridge': str(library), 'bridge_sha256': sha256(library)}
                env, _ = clean_environment()
                env['LD_LIBRARY_PATH'] = f'{bridge_dir}:/opt/hipvs/lib:/opt/rocm/lib'
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('budget exhausted before runtime-library verification')
                ldd = subprocess_log(['ldd', str(bench)], env, args.output / (name + '-ldd'),
                                     min(30.0, remaining))
                summary['binaries'][name]['loader_check'] = ldd
                lines = Path(ldd['stdout_file']).read_text(errors='replace').splitlines()
                resolved = [line.split('=>', 1)[1].strip().split()[0]
                            for line in lines if 'libseekdb_cuvs_bridge.so' in line and '=>' in line]
                if (ldd['status'] != 'COMPLETED' or len(resolved) != 1 or
                        Path(resolved[0]).resolve() != library.resolve()):
                    raise ValueError(f'{name} loader did not resolve the selected bridge library')
            for name, index in (('baseline-1', 0), ('candidate-1', 1), ('candidate-2', 1), ('baseline-2', 0)):
                summary['cases'].append(run_case(name, programs[index], bridge_dirs[index], args,
                                                 reference, deadline, stat_path))
                summary['elapsed_seconds'] = time.monotonic() - started
                write_json(args.output / 'summary.json', summary)
            summary['comparison'] = compare(summary['cases'])
            summary['status'] = summary['comparison']['status']
            if summary['status'] != 'COMPLETE' or not summary['comparison']['recall_pass']:
                exit_code = 1
    except Exception as exc:
        summary.update(status='FAILED', error=f'{type(exc).__name__}: {exc}')
        exit_code = 1
    finally:
        summary['elapsed_seconds'] = time.monotonic() - started
        write_json(args.output / 'summary.json', summary)
        print(json.dumps(summary, indent=2, allow_nan=False), flush=True)
    return exit_code


if __name__ == '__main__':
    raise SystemExit(main())
