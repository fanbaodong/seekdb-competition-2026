#!/usr/bin/env python3
"""Isolated local SQL regression. This is not the official scoring harness.

Creates its own observer data directory and database. Uses preloaded FP32
vectors and the competition's offline DDL / single-query SQL shape, then
checks arbitrary ID mapping, exact-reference recall, CPU indexes and restart.
Requires numpy and pymysql; never downloads dependencies or modifies hipVS.
"""
import threading
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import signal
import socket
import subprocess
import time
import traceback

import numpy as np
import pymysql


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline-only', action='store_true', help='Frozen baseline timing and recall only; no new snapshot API expected')
    parser.add_argument('--observer', type=Path, required=True)
    parser.add_argument('--bridge', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--query', type=Path, required=True)
    parser.add_argument('--dim', type=int, default=128)
    parser.add_argument('--port', type=int, default=2899)
    parser.add_argument('--reference', type=Path, required=True, help='verified exact reference directory')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    runtime = args.output / 'runtime'
    runtime.mkdir()
    base = np.fromfile(args.base, dtype=np.float32).reshape(-1, args.dim)
    queries = np.fromfile(args.query, dtype=np.float32).reshape(-1, args.dim)
    assert len(base) >= 10000 and len(queries) > 0
    assert np.isfinite(base).all() and np.isfinite(queries).all()
    rng = np.random.default_rng(739113)
    external_ids = rng.permutation(len(base)).astype(np.int64) * 17 + 1000003
    legal = set(map(int, external_ids))
    tsv = args.output / 'vectors.tsv'
    with tsv.open('w') as out:
        for row_id, vector in zip(external_ids, base):
            out.write(f'{row_id}\t' + json.dumps(vector.tolist(), separators=(',', ':')) + '\n')
    # Reuse only exact reference vectors, never a graph. Bind them to these
    # exact FP32 input files and the separately recorded reference generator.
    manifest = json.loads((args.reference / 'manifest.json').read_text())
    identity = manifest['input']
    for name, path, rows in [('base.f32', args.base, len(base)), ('queries.f32', args.query, len(queries))]:
        assert identity[name]['sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert identity[name]['bytes'] == rows * args.dim * 4
    assert identity['rows'] == len(base) and identity['queries'] == len(queries)
    assert identity['dim'] == args.dim and identity['ordering'] == 'distance_then_id'
    reference_file = args.reference / 'exact-top100.ivecs'
    assert manifest['reference_sha256'] == hashlib.sha256(reference_file.read_bytes()).hexdigest()
    packed = np.fromfile(reference_file, dtype=np.int32).reshape(len(queries),101)
    assert np.all(packed[:,0] == 100)
    assert np.all(packed[:,1:] >= 0) and np.all(packed[:,1:] < len(base))
    truth = external_ids[packed[:,1:]]
    results = {'status': 'RUNNING', 'scope': 'local offline SQL regression, not official scoring',
               'rows': len(base), 'dim': args.dim, 'queries': len(queries),
               'observer_sha256': hashlib.sha256(args.observer.read_bytes()).hexdigest(),
               'bridge_sha256': hashlib.sha256(args.bridge.read_bytes()).hexdigest(),
               'reference_manifest': manifest, 'cpu': {}, 'gpu': {}, 'restart': {}}
    process = None
    connection = None
    logs = []
    stage = 'startup'
    error = None
    lifecycle_markers = set()

    def collect_lifecycle():
        for path in sorted((runtime / 'log').glob('seekdb.log*')):
            if path.is_file() and not path.is_symlink():
                with path.open(errors='replace') as stream:
                    for line in stream:
                        if 'GPU CAGRA snapshot' in line or 'lazily built VSAG fallback' in line:
                            lifecycle_markers.add(line.rstrip())
        (args.output / 'lifecycle.log').write_text('\n'.join(sorted(lifecycle_markers)) + '\n')

    def connect():
        return pymysql.connect(host='127.0.0.1', port=args.port, user='root',
                               autocommit=True, connect_timeout=3,
                               read_timeout=300, write_timeout=300, local_infile=True)

    def sql(statement):
        with connection.cursor() as cur:
            cur.execute(statement)
            return cur.fetchall()

    def stop():
        nonlocal process, connection
        if connection is not None:
            connection.close()
            connection = None
        if process is not None and process.poll() is None:
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=15)

    def start(label):
        nonlocal process, connection
        with socket.socket() as probe:
            assert probe.connect_ex(('127.0.0.1', args.port)) != 0, 'port already occupied'
        env = os.environ.copy()
        env['LD_LIBRARY_PATH'] = f'{args.bridge.parent}:/opt/hipvs/lib:/opt/rocm/lib'
        for key in list(env):
            if key.startswith('OB_CUVS_') or key in ('OB_VSAG_USE_CUVS', 'HIP_VISIBLE_DEVICES', 'ROCR_VISIBLE_DEVICES'):
                env.pop(key)
        stream = (args.output / f'{label}.log').open('wb')
        logs.append(stream)
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        resource.setrlimit(resource.RLIMIT_NOFILE, (min(65535, hard), hard))
        command = [str(args.observer), '--nodaemon', '--port', str(args.port),
                   '--base-dir', str(runtime), '--data-dir', str(runtime / 'store')]
        for setting in ('__min_full_resource_pool_memory=2147483648', 'memory_budget=6G',
                        'datafile_size=12G', 'cpu_count=24', 'local_ip=127.0.0.1'):
            command += ['--parameter', setting]
        process = subprocess.Popen(command, env=env, stdout=stream, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            assert process.poll() is None, f'observer exited {process.returncode}'
            try:
                connection = connect()
                sql('select 1')
                sql('set ob_query_timeout=300000000')
                return
            except pymysql.Error:
                if connection is not None:
                    connection.close()
                    connection = None
                time.sleep(1)
        raise RuntimeError('observer did not become ready within 180 seconds')

    def query_ids(table, query, k):
        literal = json.dumps(query.tolist(), separators=(',', ':'))
        rows = sql(f"select id from amd_v5_local.{table} order by l2_distance(v,'{literal}') approximate limit {k}")
        ids = [int(row[0]) for row in rows]
        assert len(ids) == k and len(set(ids)) == k, 'missing or duplicate result IDs'
        assert set(ids) <= legal, 'invalid ID mapping'
        return ids

    try:
        start('first-start')
        results['version'] = sql('select version()')[0][0]
        sql('alter system set ob_vector_memory_limit_percentage=50')
        sql('create database amd_v5_local')
        sql('use amd_v5_local')
        for table, library, result_name in ((('items', 'cuvs', 'gpu'),) if args.baseline_only else (('items', 'cuvs', 'gpu'), ('cpu_items', 'vsag', 'cpu'))):
            sample_stop = threading.Event()
            samples = []
            counters = list(Path('/sys/class/drm').glob('card[0-9]*/device/mem_info_vram_used'))
            def sample_stage():
                while not sample_stop.wait(.02):
                    try: samples.append(sum(int(p.read_text()) for p in counters))
                    except OSError: pass
            sampler = threading.Thread(target=sample_stage, daemon=True)
            sampler.start()
            stage = f'{library} load'
            sql(f'create table {table}(id bigint primary key,v vector({args.dim}))')
            sql(f"load data local infile '{tsv}' into table {table} fields terminated by '\\t' lines terminated by '\\n' (id,v)")
            assert sql(f'select count(*) from {table}')[0][0] == len(base)
            stage = f'{library} offline DDL'
            before = time.monotonic()
            sql(f'create vector index idx_{table} on {table}(v) with (distance=l2,type=hnsw,lib={library},m=16,ef_construction=200,ef_search=64)')
            query_ids(table, queries[0], 10)
            results[result_name]['ddl_and_first_query_seconds'] = time.monotonic() - before
            collect_lifecycle()
            for k in (10, 100):
                stage = f'{library} query top{k}'
                hits = 0
                before = time.monotonic()
                for query, reference in zip(queries, truth):
                    ids = query_ids(table, query, k)
                    hits += len(set(ids) & set(map(int, reference[:k])))
                seconds = time.monotonic() - before
                recall = hits / (len(queries) * k)
                results[result_name][f'recall_at_{k}'] = recall
                results[result_name][f'qps_top{k}'] = len(queries) / seconds
                # This local GPU smoke gate is not an official dataset gate.
                # CPU VSAG is checked for usable legal results and restart;
                # retain its measured recall as a diagnostic, not a GPU gate.
                if library == 'cuvs':
                    floor = .95 if args.dim == 128 else (.90 if k == 10 else .85)
                    assert recall >= floor, f'{library} local recall at {k} too low: {recall}'
            sample_stop.set()
            sampler.join()
            results[result_name]['stage_peak_vram_bytes'] = max(samples, default=0)
        if not args.baseline_only:
            stage = 'restart'
            before_restart = query_ids('items', queries[0], 100)
            stop()
            start('restart')
            after_restart = query_ids('items', queries[0], 100)
            # MULTI_CTA is approximate and may differ even on repeated searches
            # of one unchanged handle. Validate post-restart quality over all queries.
            query_ids('cpu_items', queries[0], 100)
            results['restart'] = {'first_query_ids_equal': before_restart == after_restart, 'cpu_query_ok': True}
            for k in (10, 100):
                hits = sum(len(set(query_ids('items', query, k)) & set(map(int, reference[:k]))) for query, reference in zip(queries, truth))
                recall = hits / (len(queries) * k)
                results['restart'][f'recall_at_{k}'] = recall
                floor = .95 if args.dim == 128 else (.90 if k == 10 else .85)
                assert recall >= floor and recall >= results['gpu'][f'recall_at_{k}'] - .005, 'restart recall regressed'
            collect_lifecycle()
            markers = sorted(lifecycle_markers)
            for log in sorted((runtime / 'log').glob('seekdb.log*')):
                if log.is_file() and not log.is_symlink():
                    with log.open(errors='replace') as stream:
                        for line in stream:
                            if 'GPU CAGRA snapshot' in line or 'lazily built VSAG fallback' in line:
                                markers.append(line.rstrip())
            (args.output / 'lifecycle.log').write_text('\n'.join(markers) + '\n')
            assert any('serialized GPU CAGRA snapshot' in line and 'built=true' in line for line in markers)
            assert any('deserialized GPU CAGRA snapshot' in line for line in markers)
            assert not any('lazily built VSAG fallback' in line for line in markers)
        results['status'] = 'PASS'
    except Exception:
        error = traceback.format_exc()
        results.update(status='FAIL', stage=stage, error=error)
    finally:
        stop()
        for stream in logs:
            stream.close()
        (args.output / 'result.json').write_text(json.dumps(results, indent=2) + '\n')
        print(json.dumps(results, indent=2), flush=True)
    if error is not None:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
