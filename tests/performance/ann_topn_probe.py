"""Reproduce one local ANN Top-N SQL probe on a disposable storage copy.

Requires Linux, the repository's SQL adapter and its Python dependencies. All
four paths are explicit; --snapshot must be a stopped, consistent instance.
The source is never started, modified or deleted. Output must not already exist.
This public-fixture, single-session SQL probe is not the official QPS workload.
The timer covers adapter.sql (including protocol/fetch/decoding), excluding
connection/setup, EXPLAIN, snapshot creation, rollback and output validation.
"""

import argparse
from contextlib import ExitStack
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import ssl
import stat
import statistics
import subprocess
import sys
import time


def file_sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def rows_sha256(rows):
    # Keep byte-for-byte compatibility with the original inspect-plan-66r.py.
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def summarize_timings(timing, tasks):
    if not timing or any(len(sweep) != len(tasks) for sweep in timing):
        raise ValueError('each sweep must contain one latency per ordered query')
    buckets = {}
    for index, task in enumerate(tasks):
        key = task['body']['query_id']
        bucket = task.get('bucket', task.get('query_bucket', key))
        buckets.setdefault(bucket, []).append(index)
    return {
        'sweep_mean_ms': [statistics.mean(sweep) for sweep in timing],
        'all_sweeps_mean_ms': statistics.mean(value for sweep in timing for value in sweep),
        'post_first_sweep_mean_ms': (
            statistics.mean(value for sweep in timing[1:] for value in sweep)
            if len(timing) > 1 else None),
        'bucket_sweep_mean_ms': {
            bucket: [statistics.mean(sweep[index] for index in indices) for sweep in timing]
            for bucket, indices in buckets.items()
        },
    }


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def copy_snapshot(source, target, skip_runtime_logs=False):
    source, target = Path(source), Path(target)
    if target.exists() or target.is_symlink():
        raise ValueError('snapshot copy destination must not exist: ' + str(target))
    runtime_link = None
    # The database records its executable at run/seekdb. Inspect the link itself;
    # never dereference it, and remove only the copied link before startup.
    for directory, directories, files in os.walk(source, followlinks=False):
        for name in directories + files:
            path = Path(directory) / name
            if stat.S_ISLNK(path.lstat().st_mode):
                if path.relative_to(source) != Path('run/seekdb'):
                    raise ValueError('snapshot contains an unsupported symlink: ' + str(path))
                runtime_link = os.readlink(path)
    skipped = {path.name for path in source.iterdir()
               if skip_runtime_logs and path.name in ('log', 'logs')
               and stat.S_ISDIR(path.lstat().st_mode)}
    if sys.platform.startswith('linux') and shutil.which('cp'):
        if skipped:
            target.mkdir()
            entries = [str(path) for path in source.iterdir() if path.name not in skipped]
            if entries:
                subprocess.run(['cp', '-a', '--reflink=auto', '--sparse=always', '--',
                                *entries, str(target)], check=True)
        else:
            subprocess.run(['cp', '-a', '--reflink=auto', '--sparse=always', '--',
                            str(source), str(target)], check=True)
        method = 'cp -a --reflink=auto --sparse=always (no source hard links)'
    else:
        def ignore(directory, names):
            return skipped if Path(directory) == source else set()
        shutil.copytree(source, target, symlinks=True, copy_function=shutil.copy2, ignore=ignore)
        method = 'shutil.copytree(copy2, symlinks=True)'
    for name in sorted(skipped):
        (target / name).mkdir()
        shutil.copystat(source / name, target / name, follow_symlinks=False)
    if skipped:
        shutil.copystat(source, target, follow_symlinks=False)
        method += '; empty top-level runtime log directories: ' + ', '.join(sorted(skipped))
    if runtime_link is not None:
        copied_link = target / 'run/seekdb'
        if (copied_link.parent.is_symlink()
                or not stat.S_ISLNK(copied_link.lstat().st_mode)
                or os.readlink(copied_link) != runtime_link):
            raise ValueError('copied runtime link differs from the inspected snapshot')
        copied_link.unlink()
        method += '; copied run/seekdb link removed without dereferencing'
    return method


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('binary', 'repo', 'snapshot', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--port', type=int, default=2881)
    parser.add_argument('--sweeps', type=int, default=5)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    repo = args.repo.resolve(strict=True)
    snapshot = args.snapshot.resolve(strict=True)
    out = args.output.resolve()
    if not binary.is_file() or not repo.is_dir() or not snapshot.is_dir():
        parser.error('binary must be a file; repo and snapshot must be directories')
    if out.exists() or out.is_relative_to(snapshot) or snapshot.is_relative_to(out):
        parser.error('output must be new and must not overlap the source snapshot')
    if args.sweeps < 1 or not 1 <= args.port <= 65535:
        parser.error('positive sweeps and a valid TCP port are required')
    here = repo / 'tests/performance/multimodal_search'
    data = here / 'data'
    tasks = [json.loads(line) for line in (data / 'searches.jsonl').read_text(encoding='utf-8').splitlines()]
    query_ids = [task['body']['query_id'] for task in tasks]
    if not tasks or len(query_ids) != len(set(query_ids)):
        parser.error('queries must be nonempty with unique query_id values')
    # Bind before allocating a copy; never connect to an existing server.
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(('127.0.0.1', args.port))
    sys.path.insert(0, str(here))
    import pymysql
    from database_adapter import DatabaseAdapter
    from run_throughput_stack import ready, stop

    out.mkdir(parents=True, exist_ok=False)
    metadata = {
        'binary': str(binary), 'binary_sha256': file_sha256(binary),
        'repo': str(repo), 'snapshot': str(snapshot), 'output': str(out),
        'port': args.port, 'python': sys.version,
        'pymysql': getattr(pymysql, '__version__', None),
        'pymysql_distribution': importlib.metadata.version('PyMySQL'),
        'openssl': ssl.OPENSSL_VERSION,
        'query_ids_in_order': query_ids,
        'source_hashes': {str(path.relative_to(repo)): file_sha256(path) for path in (
            here / 'database_adapter.py', data / 'searches.jsonl',
            data / 'manifest.json', data / 'quality.json')},
        'probe_sha256': file_sha256(__file__),
        'timed_scope': 'adapter.sql only; includes protocol, fetch and decoding',
        'excluded': ['connection and five SETs', 'EXPLAIN', 'snapshot', 'rollback',
                     'row digest and legal checks', 'HTTP'],
        'cache_scope': 'no cache eviction; five sweeps by default, first includes untimed EXPLAIN per bucket',
        'status': 'preparing',
    }
    write_json(out / 'metadata.json', metadata)
    metadata['copy_method'] = copy_snapshot(snapshot, out / 'instance')
    cfg = json.loads((here / 'config/database.local.json').read_text(encoding='utf-8'))
    cfg.update(evidence=str(out / 'evidence'), dataset=str(data))
    dsn = dict(host='127.0.0.1', port=args.port, user='root')
    os.environ[cfg['dsn_env']] = json.dumps(dsn)
    env = os.environ.copy()
    lib = repo / 'deps/3rd/usr/local/oceanbase/deps/devel/lib'
    env['LD_LIBRARY_PATH'] = str(lib) + (':' + env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else '')

    def interrupted(signum, frame):
        raise SystemExit(128 + signum)

    with ExitStack() as stack:
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous = signal.signal(sig, interrupted)
            stack.callback(signal.signal, sig, previous)
        log = stack.enter_context((out / 'db.log').open('w', encoding='utf-8'))
        process = subprocess.Popen([str(binary), '--nodaemon', '--base-dir=' + str(out / 'instance'),
                                    '--port=' + str(args.port)], cwd=repo, env=env,
                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        stack.callback(stop, process)
        metadata.update(pid=process.pid, status='started')
        write_json(out / 'metadata.json', metadata)

        def sql_ready():
            try:
                with pymysql.connect(**dsn, connect_timeout=2, read_timeout=2):
                    return True
            except pymysql.OperationalError:
                return False

        ready('SQL', sql_ready, {'seekdb': process}, 120)
        adapter = DatabaseAdapter(cfg, diagnostics_only=True)
        stack.callback(adapter.lockfile.close)
        plans, keys, timing = {}, {}, []
        with adapter.connection() as conn:
            metadata['docs_count'] = adapter.sql(conn, 'SELECT COUNT(*) AS n FROM docs')[0]['n']
            metadata['version'] = adapter.sql(conn, 'SELECT VERSION() AS version')
            for iteration in range(args.sweeps):
                elapsed = []
                for task in tasks:
                    body = task['body']
                    key = body['query_id']
                    bucket = task.get('bucket', task.get('query_bucket', key))
                    statement, params = adapter.search_sql(body, task['identity'])
                    if iteration == 0 and bucket not in plans:
                        plans[bucket] = '\n'.join(str(list(row.values())[0]) for row in adapter.sql(conn, 'EXPLAIN ' + statement, params))
                    adapter.snapshot(conn)
                    try:
                        started = time.perf_counter_ns()
                        rows = adapter.sql(conn, statement, params)
                        elapsed.append((time.perf_counter_ns() - started) / 1e6)
                    finally:
                        conn.rollback()
                    digest = rows_sha256(rows)
                    if not all(row['legal'] == 1 for row in rows):
                        raise AssertionError('illegal result row: ' + key)
                    if key in keys and keys[key] != digest:
                        raise AssertionError('result changed between sweeps: ' + key)
                    keys[key] = digest
                timing.append(elapsed)
                write_json(out / 'plans.json', plans)
                write_json(out / 'result.json', dict(keys=keys, timing=timing, plans_count=len(plans)))
                print(iteration, len(keys), 'mean_ms', statistics.mean(elapsed), flush=True)
        write_json(out / 'summary.json', summarize_timings(timing, tasks))
        metadata['status'] = 'complete'
        write_json(out / 'metadata.json', metadata)


if __name__ == '__main__':
    main()
