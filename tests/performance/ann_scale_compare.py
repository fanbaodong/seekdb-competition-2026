"""Compare one public joint/all query on separate stopped-snapshot copies.

Linux only. Uses ABBA by default, one first query then ten repeated queries per
fresh database process. The first query precedes EXPLAIN and any docs count.
Only copied files are fsync'ed and given POSIX_FADV_DONTNEED; no global cache
drop, source eviction, hard-link copy, or source deletion is performed.
mincore observes guest OS file-page residency; /proc/PID/io observes this
process, including its background work. Neither proves cold host/device caches.
A fresh process has a fresh database cache, but startup and the adapter's
mandatory snapshot SELECT of one docs row can warm it before the first query.
"""

import argparse
from contextlib import ExitStack
import ctypes
import json
import mmap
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

from ann_topn_probe import copy_snapshot, file_sha256, rows_sha256, write_json


def instance_files(instance):
    root = Path(instance).resolve(strict=True)
    for directory, directories, files in os.walk(root, followlinks=False):
        for name in list(directories) + files:
            path = Path(directory) / name
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                if path.relative_to(root) != Path('run/seekdb'):
                    raise ValueError('instance contains an unsupported symlink: ' + str(path))
                os.readlink(path)
                if name in directories:
                    directories.remove(name)
                continue
            if stat.S_ISREG(mode):
                yield path


def evict_copy(instance, source):
    """Flush and advise only the new copy; shared source inodes are forbidden."""
    if not hasattr(os, 'posix_fadvise') or not hasattr(os, 'POSIX_FADV_DONTNEED'):
        raise RuntimeError('Linux POSIX_FADV_DONTNEED is required')
    instance, source = Path(instance).resolve(), Path(source).resolve()
    if instance == source or instance.is_relative_to(source) or source.is_relative_to(instance):
        raise ValueError('eviction target must be a separate disposable copy')
    files = list(instance_files(instance))
    # Validate the complete set before performing the first eviction.
    for path in files:
        original = source / path.relative_to(instance)
        if original.exists() and os.path.samefile(path, original):
            raise ValueError('copy shares an inode with source: ' + str(path))
    result = {'files': 0, 'logical_bytes': 0, 'allocated_bytes': 0,
              'method': 'per-copy-file fsync then POSIX_FADV_DONTNEED; no global sync/drop_caches'}
    started = time.monotonic()
    for path in files:
        descriptor = os.open(path, os.O_RDONLY)
        try:
            stat = os.fstat(descriptor)
            os.fsync(descriptor)
            os.posix_fadvise(descriptor, 0, 0, os.POSIX_FADV_DONTNEED)
            result['files'] += 1
            result['logical_bytes'] += stat.st_size
            result['allocated_bytes'] += stat.st_blocks * 512
        finally:
            os.close(descriptor)
    result['elapsed_seconds'] = time.monotonic() - started
    return result


def residency(instance):
    """Query mincore without reading mapped pages (Linux guest cache only)."""
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_ubyte)]
    libc.mincore.restype = ctypes.c_int
    page = mmap.PAGESIZE
    chunk = 256 * 1024 * 1024
    result = {'page_size': page, 'files': 0, 'pages': 0, 'resident_pages': 0,
              'logical_bytes': 0, 'allocated_bytes': 0, 'errors': [],
              'scope': 'regular private-instance files; run/seekdb runtime symlink is skipped without dereferencing; sparse holes count as logical pages'}
    details = []
    started = time.monotonic()
    for path in instance_files(instance):
        descriptor = None
        try:
            descriptor = os.open(path, os.O_RDONLY)
            stat = os.fstat(descriptor)
            pages = resident = 0
            for offset in range(0, stat.st_size, chunk):
                length = min(chunk, stat.st_size - offset)
                count = (length + page - 1) // page
                vector = (ctypes.c_ubyte * count)()
                with mmap.mmap(descriptor, length, flags=mmap.MAP_PRIVATE,
                               prot=mmap.PROT_READ | mmap.PROT_WRITE, offset=offset) as mapped:
                    anchor = ctypes.c_char.from_buffer(mapped)
                    address = ctypes.addressof(anchor)
                    try:
                        if libc.mincore(address, length, vector):
                            raise OSError(ctypes.get_errno(), 'mincore failed')
                        resident += sum(value & 1 for value in vector)
                        pages += count
                    finally:
                        del anchor
            detail = {'file': str(path.relative_to(instance)), 'pages': pages,
                      'resident_pages': resident, 'logical_bytes': stat.st_size,
                      'allocated_bytes': stat.st_blocks * 512}
            details.append(detail)
            result['files'] += 1
            for key in ('pages', 'resident_pages', 'logical_bytes', 'allocated_bytes'):
                result[key] += detail[key]
        except (OSError, ValueError) as error:
            result['errors'].append({'file': str(path.relative_to(instance)), 'error': str(error)})
        finally:
            if descriptor is not None:
                os.close(descriptor)
    result['resident_fraction'] = result['resident_pages'] / result['pages'] if result['pages'] else None
    result['largest_files'] = sorted(details, key=lambda value: value['logical_bytes'], reverse=True)[:20]
    result['elapsed_seconds'] = time.monotonic() - started
    return result


def process_metrics(pid):
    proc = Path('/proc') / str(pid)
    io = {}
    for line in (proc / 'io').read_text().splitlines():
        name, value = line.split(':', 1)
        io[name] = int(value.strip())
    fields = (proc / 'stat').read_text().rsplit(')', 1)[1].split()
    return {'pid': pid, 'start_ticks': int(fields[19]),
            'counters': dict(io, minor_faults=int(fields[7]), major_faults=int(fields[9]),
                             user_cpu_ticks=int(fields[11]), system_cpu_ticks=int(fields[12])),
            'rss_pages': int(fields[21]), 'threads': int(fields[17])}


def metric_delta(before, after):
    if before['pid'] != after['pid'] or before['start_ticks'] != after['start_ticks']:
        raise RuntimeError('database process changed while collecting counters')
    return {key: after['counters'][key] - value for key, value in before['counters'].items()}


def inode_identity(path):
    stat = Path(path).lstat()
    return {'device': stat.st_dev, 'inode': stat.st_ino}


def discard_copy(folder, output, source, expected_identity, process):
    """Remove only this owned stopped copy, after retaining runtime logs."""
    folder, output, source = (Path(value).resolve(strict=True) for value in (folder, output, source))
    instance = folder / 'instance'
    if process.poll() is None or process.returncode is None:
        raise RuntimeError('refusing cleanup: owned process has not stopped')
    if folder.parent != output or instance.is_symlink() or instance.resolve() != instance:
        raise ValueError('refusing cleanup: unexpected output/instance path')
    if source.is_relative_to(instance) or instance.is_relative_to(source):
        raise ValueError('refusing cleanup: instance overlaps source')
    if inode_identity(instance) != expected_identity:
        raise ValueError('refusing cleanup: instance inode changed')
    persisted = json.loads((folder / 'result.json').read_text(encoding='utf-8'))
    comparison = json.loads((output / 'comparison.json').read_text(encoding='utf-8'))
    if (persisted.get('status') != 'complete' or persisted.get('pid') != process.pid
            or persisted.get('stopped_exit_code') != process.returncode
            or persisted.get('instance_identity') != expected_identity
            or not any(run.get('pid') == process.pid and run.get('status') == 'complete'
                       for run in comparison['runs'])):
        raise ValueError('refusing cleanup: completed result was not persisted')
    proc = Path('/proc') / str(process.pid)
    if proc.exists():
        current = process_metrics(process.pid)
        if current['start_ticks'] == persisted['process_at_ready']['start_ticks']:
            raise RuntimeError('refusing cleanup: original database PID is still visible')
    files = list(instance_files(instance))
    for path in files:
        original = source / path.relative_to(instance)
        if original.exists() and os.path.samefile(path, original):
            raise ValueError('refusing cleanup: source inode found in copy')
    retained = folder / 'retained-instance-logs'
    retained.mkdir(exist_ok=False)
    preserved = []
    # Keep server text logs as well as the db.log and evidence outside instance.
    for name in ('log', 'logs'):
        path = instance / name
        if path.is_dir():
            path.rename(retained / name)
            preserved.append(name + '/')
    for path in list(instance_files(instance)):
        if '.log' in path.name:
            relative = path.relative_to(instance)
            destination = retained / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            path.rename(destination)
            preserved.append(str(relative))
    if inode_identity(instance) != expected_identity or instance.resolve() != folder / 'instance':
        raise ValueError('refusing cleanup: instance changed before removal')
    shutil.rmtree(instance)
    return {'status': 'discarded', 'verified_instance_identity': expected_identity,
            'owned_process_exit_code': process.returncode, 'retained_logs': preserved,
            'retained_log_directory': str(retained),
            'scope': 'only this run instance; source, db.log and result/plan/rows artifacts retained'}


def execute_query(adapter, conn, statement, params, pid, instance, observe_pages=False):
    before_snapshot = process_metrics(pid)
    started = time.perf_counter_ns()
    adapter.snapshot(conn)
    snapshot_ms = (time.perf_counter_ns() - started) / 1e6
    after_snapshot = process_metrics(pid)
    pages = residency(instance) if observe_pages else None
    before_sql = process_metrics(pid)
    try:
        started = time.perf_counter_ns()
        rows = adapter.sql(conn, statement, params)
        elapsed = (time.perf_counter_ns() - started) / 1e6
        after_sql = process_metrics(pid)
    finally:
        conn.rollback()
    return {
        'sql_ms': elapsed, 'snapshot_ms': snapshot_ms, 'row_count': len(rows),
        'rows_sha256': rows_sha256(rows), 'all_legal': all(row['legal'] == 1 for row in rows),
        'snapshot_process_counter_delta': metric_delta(before_snapshot, after_snapshot),
        'sql_process_counter_delta': metric_delta(before_sql, after_sql),
        'process_before_sql': before_sql, 'process_after_sql': after_sql,
        'residency_after_snapshot_before_sql': pages,
    }, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('repo', 'baseline', 'candidate', 'snapshot', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--size-label', required=True)
    parser.add_argument('--database', default='ann_scale')
    parser.add_argument('--hot-queries', type=int, default=10)
    parser.add_argument('--order', default='ABBA', help='balanced sequence of A and B; default ABBA')
    parser.add_argument('--cycles', type=int, default=1)
    parser.add_argument('--discard-copies', action='store_true',
                        help='after each stopped/persisted run, discard only its private instance; keep logs and results')
    args = parser.parse_args()
    if not sys.platform.startswith('linux'):
        parser.error('this probe requires Linux mincore, /proc and POSIX_FADV_DONTNEED')
    if (not args.order or set(args.order) != {'A', 'B'}
            or args.order.count('A') != args.order.count('B')):
        parser.error('order must contain equal, positive numbers of A and B')
    if args.hot_queries < 1 or args.cycles < 1 or not 1 <= args.port <= 65535:
        parser.error('hot-queries/cycles must be positive and port must be valid')
    repo, snapshot = args.repo.resolve(strict=True), args.snapshot.resolve(strict=True)
    binaries = {'A': args.baseline.resolve(strict=True), 'B': args.candidate.resolve(strict=True)}
    out = args.output.resolve()
    if not repo.is_dir() or not snapshot.is_dir() or not all(path.is_file() for path in binaries.values()):
        parser.error('repo/snapshot must be directories and binaries must be files')
    if out.exists() or out.is_relative_to(snapshot) or snapshot.is_relative_to(out):
        parser.error('output must be new and must not overlap the snapshot')
    pidfile = snapshot / 'run/seekdb.pid'
    if pidfile.exists():
        pid = pidfile.read_text().strip()
        cmdline = Path('/proc') / pid / 'cmdline'
        if pid.isdigit() and cmdline.exists():
            if ('--base-dir=' + str(snapshot)).encode() in cmdline.read_bytes().split(b'\0'):
                parser.error('the source snapshot is running; supply a stopped snapshot')
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(('127.0.0.1', args.port))
    here = repo / 'tests/performance/multimodal_search'
    data = here / 'data'
    tasks = [json.loads(line) for line in (data / 'searches.jsonl').read_text(encoding='utf-8').splitlines()]
    task = next(task for task in tasks if task['bucket'] == 'joint/all')
    sys.path.insert(0, str(here))
    import pymysql
    import importlib.metadata
    from database_adapter import DatabaseAdapter
    from run_throughput_stack import ready, stop

    cfg_template = json.loads((here / 'config/database.local.json').read_text(encoding='utf-8'))
    cfg_template.update(database=args.database, dataset=str(data))
    dsn = dict(host='127.0.0.1', port=args.port, user='root')
    os.environ[cfg_template['dsn_env']] = json.dumps(dsn)
    out.mkdir(parents=True, exist_ok=False)
    env = os.environ.copy()
    lib = repo / 'deps/3rd/usr/local/oceanbase/deps/devel/lib'
    env['LD_LIBRARY_PATH'] = str(lib) + (':' + env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else '')
    report = {
        'status': 'running', 'size_label': args.size_label, 'database': args.database,
        'repo': str(repo), 'source_snapshot': str(snapshot), 'output': str(out), 'port': args.port,
        'binary_sha256': {label: file_sha256(path) for label, path in binaries.items()},
        'binaries': {label: str(path) for label, path in binaries.items()},
        'python': sys.version, 'pymysql_distribution': importlib.metadata.version('PyMySQL'),
        'pymysql_module_version': getattr(pymysql, '__version__', None),
        'openssl': ssl.OPENSSL_VERSION, 'script_sha256': file_sha256(__file__),
        'source_hashes': {str(path.relative_to(repo)): file_sha256(path) for path in (
            here / 'database_adapter.py', data / 'searches.jsonl', data / 'quality.json')},
        'query': task, 'order': args.order * args.cycles, 'hot_queries_per_run': args.hot_queries,
        'discard_copies': args.discard_copies,
        'copy_scope': 'Top-level log/ and logs/ history omitted; empty directories created. All store/redo contents and other paths copied unchanged.',
        'timing_scope': 'adapter.sql only: SQL execution, local TCP, fetchall and row decoding',
        'excluded_from_sql_timer': ['connection and SETs', 'snapshot including one docs-row read',
                                    'EXPLAIN', 'rollback', 'hash/legality checks', 'mincore', 'proc counters'],
        'cache_scope': {
            'database': 'Fresh process per copy. Startup and mandatory adapter.snapshot may warm DB caches.',
            'guest_os': 'Only private clone files: fsync plus POSIX_FADV_DONTNEED, observed with mincore.',
            'host_device': 'Not evicted or measured; copying/reflinks and other workloads may warm lower layers.',
            'warning': 'first_query is not asserted absolutely cold; sparse logical pages and background I/O affect counters.',
        },
        'quality_scope': 'Same public query and fixed adapter budgets; exact output comparison and legal flags, no independent Recall/NDCG.',
        'runs': [],
    }
    write_json(out / 'comparison.json', report)

    def interrupted(signum, frame):
        raise SystemExit(128 + signum)

    try:
        with ExitStack() as signals:
            for sig in (signal.SIGINT, signal.SIGTERM):
                previous = signal.signal(sig, interrupted)
                signals.callback(signal.signal, sig, previous)
            for ordinal, label in enumerate(report['order']):
                folder = out / ('%02d-%s' % (ordinal, label))
                folder.mkdir(exist_ok=False)
                instance = folder / 'instance'
                run = {'ordinal': ordinal, 'variant': label, 'status': 'preparing',
                       'instance': str(instance), 'binary_sha256': report['binary_sha256'][label]}
                report['runs'].append(run)
                run['copy_method'] = copy_snapshot(snapshot, instance, skip_runtime_logs=True)
                run['instance_identity'] = inode_identity(instance)
                run['source_identity'] = inode_identity(snapshot)
                run['residency_before_eviction'] = residency(instance)
                run['eviction'] = evict_copy(instance, snapshot)
                run['residency_after_eviction'] = residency(instance)
                with socket.socket() as sock:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind(('127.0.0.1', args.port))
                with ExitStack() as stack:
                    log = stack.enter_context((folder / 'db.log').open('w', encoding='utf-8'))
                    process = subprocess.Popen([str(binaries[label]), '--nodaemon', '--base-dir=' + str(instance),
                                                '--port=' + str(args.port)], cwd=repo, env=env,
                                               stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                    stack.callback(stop, process)
                    run.update(pid=process.pid, status='started')
                    write_json(out / 'comparison.json', report)

                    def sql_ready():
                        try:
                            with pymysql.connect(**dsn, connect_timeout=2, read_timeout=2):
                                return True
                        except pymysql.OperationalError:
                            return False

                    ready('SQL', sql_ready, {'seekdb': process}, 120)
                    config = dict(cfg_template, evidence=str(folder / 'evidence'))
                    adapter = DatabaseAdapter(config, diagnostics_only=True)
                    stack.callback(adapter.lockfile.close)
                    statement, params = adapter.search_sql(task['body'], task['identity'])
                    write_json(folder / 'query.json', dict(statement=statement, params=params))
                    with adapter.connection() as conn:
                        run['process_at_ready'] = process_metrics(process.pid)
                        run['residency_after_startup_and_sets'] = residency(instance)
                        first, rows = execute_query(adapter, conn, statement, params, process.pid, instance, True)
                        run['first_query'] = first
                        # Retain the materialized first result, preserving exact original types for hashing above.
                        (folder / 'rows.json').write_text(json.dumps(rows, indent=2, sort_keys=True, default=str) + '\n', encoding='utf-8')
                        run['rows_artifact_sha256'] = file_sha256(folder / 'rows.json')
                        run['residency_after_first_query'] = residency(instance)
                        run['hot_queries'] = []
                        for index in range(args.hot_queries):
                            sample, repeated = execute_query(adapter, conn, statement, params, process.pid, instance)
                            sample['index'] = index
                            run['hot_queries'].append(sample)
                        # EXPLAIN and VERSION are deliberately after both measured phases.
                        explain = '\n'.join(str(list(row.values())[0]) for row in adapter.sql(conn, 'EXPLAIN ' + statement, params))
                        (folder / 'explain.txt').write_text(explain + '\n', encoding='utf-8')
                        run['explain_sha256'] = file_sha256(folder / 'explain.txt')
                        run['version'] = adapter.sql(conn, 'SELECT VERSION() AS version')
                        run['residency_after_hot_queries_and_explain'] = residency(instance)
                        run['hot_mean_ms'] = statistics.mean(sample['sql_ms'] for sample in run['hot_queries'])
                        run['hot_median_ms'] = statistics.median(sample['sql_ms'] for sample in run['hot_queries'])
                        run['within_run_output_equal'] = all(sample['rows_sha256'] == first['rows_sha256'] for sample in run['hot_queries'])
                        run['all_legal'] = first['all_legal'] and all(sample['all_legal'] for sample in run['hot_queries'])
                    run['status'] = 'complete'
                run['stopped_exit_code'] = process.returncode
                write_json(folder / 'result.json', run)
                write_json(out / 'comparison.json', report)
                if args.discard_copies:
                    run['copy_cleanup'] = discard_copy(folder, out, snapshot, run['instance_identity'], process)
                    write_json(folder / 'result.json', run)
                    write_json(out / 'comparison.json', report)
                print(run['ordinal'], label, 'first_ms', first['sql_ms'], 'hot_mean_ms', run['hot_mean_ms'], flush=True)
        report['all_outputs_equal'] = len({run['first_query']['rows_sha256'] for run in report['runs']}) == 1 and all(run['within_run_output_equal'] for run in report['runs'])
        report['all_legal'] = all(run['all_legal'] for run in report['runs'])
        report['summary'] = {}
        for label in ('A', 'B'):
            selected = [run for run in report['runs'] if run['variant'] == label]
            report['summary'][label] = {
                'first_query_ms': [run['first_query']['sql_ms'] for run in selected],
                'hot_mean_ms': [run['hot_mean_ms'] for run in selected],
                'hot_median_ms': [run['hot_median_ms'] for run in selected],
                'first_query_median_ms': statistics.median(run['first_query']['sql_ms'] for run in selected),
                'hot_run_mean_median_ms': statistics.median(run['hot_mean_ms'] for run in selected),
            }
        report['status'] = 'complete' if report['all_outputs_equal'] and report['all_legal'] else 'output_check_failed'
        write_json(out / 'comparison.json', report)
        if report['status'] != 'complete':
            raise RuntimeError('output hash equality or legal-row check failed; inspect comparison.json')
    except BaseException as error:
        report.update(status='failed', error=type(error).__name__ + ': ' + str(error))
        write_json(out / 'comparison.json', report)
        raise


if __name__ == '__main__':
    main()
