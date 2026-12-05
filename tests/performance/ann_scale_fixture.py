#!/usr/bin/env python3
"""Build a stopped, restart-verified LOCAL ANN scale fixture from a stopped copy.

Run on Linux/WSL with PyMySQL. This does not run the official benchmark, change
its adapter, or provide a competition score. Existing public truth is NOT valid
for the expanded corpus. The first 2,000 source rows are preserved exactly.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import stat
import struct
import subprocess
import sys
import time


COLUMNS = ('tenant_id', 'doc_id', 'title', 'description', 'image_uri',
           'image_revision', 'tags', 'created_at', 'visibility',
           'allowed_principals', 'content_version', 'text_vec', 'image_vec')
SEED = 20261205
DATABASE = 'ann_scale'
BASE_ROWS = 2000


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), default=str, allow_nan=False)


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str,
                               allow_nan=False) + '\n', encoding='utf-8')


def sha_file(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def tree_inventory(root):
    """Metadata manifest; explicitly not a hash of sparse data-file contents."""
    result = []
    pending = [root]
    while pending:
        current = pending.pop()
        with os.scandir(current) as entries:
            names = sorted(entry.name for entry in entries)
        for name in names:
            path = Path(current) / name
            relative = path.relative_to(root)
            info = path.lstat()
            target = None
            if stat.S_ISLNK(info.st_mode):
                if relative != Path('run/seekdb'):
                    raise ValueError(f'Snapshot symlink is not supported: {path}')
                # seekdb creates this launcher link. Inventory the link itself;
                # never stat, open, or hash its possibly external target.
                target = os.readlink(path)
            elif stat.S_ISDIR(info.st_mode):
                pending.append(path)
            result.append([str(relative), info.st_size, info.st_mtime_ns,
                           info.st_mode, info.st_blocks, target])
    return sorted(result)


def require_stopped(root):
    pidfile = root / 'run/seekdb.pid'
    if pidfile.exists():
        pid = pidfile.read_text().strip()
        if pid.isdigit() and (Path('/proc') / pid).exists():
            try:
                command = (Path('/proc') / pid / 'cmdline').read_bytes().split(b'\0')
                if command and os.path.basename(command[0]) == b'seekdb' and any(os.fsencode(root) in part for part in command):
                    raise RuntimeError(f'Instance PID is live: {pidfile}')
            except (FileNotFoundError, ProcessLookupError):
                pass
            except PermissionError as exc:
                raise RuntimeError(f'Cannot verify PID-file process ownership: {pidfile}') from exc
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            command = (proc / 'cmdline').read_bytes().split(b'\0')
            if any(os.fsencode(root) in part for part in command):
                # This script's own --seed-instance argument is harmless.
                if int(proc.name) != os.getpid() and command and os.path.basename(command[0]) == b'seekdb':
                    raise RuntimeError(f'Seed used by process {proc.name}')
            for fd in (proc / 'fd').iterdir():
                try:
                    target = Path(os.readlink(fd))
                except (OSError, ValueError):
                    continue
                if target.is_absolute() and (target == root or root in target.parents):
                    raise RuntimeError(f'Seed has an open file in process {proc.name}: {target}')
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue


def stop(child):
    report = dict(pid=child.pid, requested_signal=None, forced_kill=False)
    began = time.monotonic()
    if child.poll() is None:
        # This seekdb build deliberately turns SIGTERM into SIGKILL. SIGUSR1
        # invokes prepare_stop()/set_stop() and is its graceful shutdown path.
        report['requested_signal'] = 'SIGUSR1'
        child.send_signal(signal.SIGUSR1)
        try:
            child.wait(timeout=180)
        except subprocess.TimeoutExpired:
            report['forced_kill'] = True
            child.kill()
            child.wait(timeout=30)
            raise RuntimeError('Server needed SIGKILL; snapshot is not certified stopped')
    if child.returncode != 0:
        raise RuntimeError(f'Server exited abnormally: {child.returncode}')
    report.update(exit_code=child.returncode, seconds=time.monotonic()-began)
    return report


def connect(port, timeout=1800, database=None):
    import pymysql
    return pymysql.connect(host='127.0.0.1', port=port, user='root',
                           database=database, autocommit=True, charset='utf8mb4',
                           connect_timeout=3, read_timeout=timeout,
                           write_timeout=timeout)


def start(args, label):
    instance = args.output / 'instance'
    require_stopped(instance)
    launcher = instance / 'run/seekdb'
    if launcher.is_symlink():
        # Only the owned copy is modified. The selected binary recreates its
        # launcher; source snapshots retain their original link unchanged.
        launcher.unlink()
    pidfile = instance / 'run/seekdb.pid'
    if pidfile.exists():
        # A copied PID can now belong to an unrelated process. Ownership/open-FD
        # checks above, rather than PID existence, protect the cloned instance.
        pidfile.unlink()
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(('127.0.0.1', args.port))
    env = dict(os.environ)
    deps = args.repo / 'deps/3rd/usr/local/oceanbase/deps/devel/lib'
    env['LD_LIBRARY_PATH'] = str(deps) + (':' + env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else '')
    command = [str(args.binary), '--nodaemon', '--base-dir=' + str(instance),
               '--port=' + str(args.port)]
    with (args.output / (label + '.log')).open('w') as log:
        child = subprocess.Popen(command, cwd=args.repo, env=env, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.monotonic() + args.timeout
    try:
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError(f'Server exited before SQL readiness: {label}')
            try:
                with connect(args.port, 5) as conn, conn.cursor() as cur:
                    cur.execute('SELECT 1')
                    if cur.fetchone() == (1,):
                        return child, command
            except Exception:
                time.sleep(1)
        raise TimeoutError('SQL startup timeout')
    except BaseException:
        stop(child)
        raise


def sql(cur, statement, params=None):
    cur.execute(statement, params)
    return cur.fetchall()


def vector(value):
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode()
    values = json.loads(value) if isinstance(value, str) else list(value)
    if not values or not all(math.isfinite(float(x)) for x in values):
        raise ValueError('Seed has an invalid vector')
    return [float(x) for x in values]


def perturb(values, copy_number, tenant_id, doc_id, channel):
    """Random-access generation: every larger fixture has identical prefixes."""
    if values is None:
        return None
    norm = math.sqrt(sum(x*x for x in values))
    if norm == 0:
        raise ValueError('Zero seed vector cannot be expanded as a cosine fixture')
    amplitude = 0.04 * norm / math.sqrt(len(values))
    prefix = f'{SEED}:{copy_number}:{tenant_id}:{doc_id}:{channel}:'.encode()
    changed = []
    for axis, value in enumerate(values):
        raw = hashlib.sha256(prefix + str(axis).encode()).digest()
        uniform = int.from_bytes(raw[:8], 'big') / 2**64
        changed.append(value + amplitude * (2*uniform - 1))
    ratio = norm / math.sqrt(sum(x*x for x in changed))
    # Explicit binary32 rounding matches the stored VECTOR element precision.
    return [struct.unpack('<f', struct.pack('<f', x*ratio))[0] for x in changed]


def data_digest(cur, where='', params=None):
    import pymysql
    digest = hashlib.sha256()
    count = 0
    with cur.connection.cursor(pymysql.cursors.SSCursor) as stream:
        stream.execute('SELECT ' + ','.join(COLUMNS) + ' FROM docs ' + where +
                       ' ORDER BY tenant_id,doc_id', params)
        while True:
            rows = stream.fetchmany(1024)
            if not rows:
                break
            for row in rows:
                digest.update((canonical(row) + '\n').encode())
            count += len(rows)
    return dict(rows=count, sha256=digest.hexdigest())


def gather_statistics(cur, expected_rows, state):
    statement = ("CALL DBMS_STATS.GATHER_TABLE_STATS(%s,'docs',NULL,100,FALSE,"
                 "'FOR ALL COLUMNS SIZE 1',1,'ALL',TRUE)")
    report = dict(sql=statement, parameters=[DATABASE], estimate_percent=100,
                  method_opt='FOR ALL COLUMNS SIZE 1', degree=1, cascade=True,
                  passed=False)
    state['statistics'] = report
    began = time.monotonic()
    try:
        sql(cur, statement, (DATABASE,))
        report['table'] = sql(cur, 'SELECT OBJECT_TYPE,NUM_ROWS,SAMPLE_SIZE,LAST_ANALYZED,STALE_STATS '
                             'FROM oceanbase.DBA_TAB_STATISTICS WHERE OWNER=%s AND TABLE_NAME=%s',
                             (DATABASE, 'docs'))
        report['indexes'] = sql(cur, 'SELECT INDEX_NAME,NUM_ROWS,LAST_ANALYZED,STALE_STATS '
                               'FROM oceanbase.DBA_IND_STATISTICS WHERE TABLE_OWNER=%s AND TABLE_NAME=%s',
                               (DATABASE, 'docs'))
        if not any(row[0] == 'TABLE' and row[1] is not None and int(row[1]) == expected_rows
                   and row[3] is not None for row in report['table']):
            raise AssertionError('Full-scan table statistics do not confirm the requested row count')
        report['passed'] = True
    except Exception as exc:
        report['failure'] = dict(type=type(exc).__name__, message=str(exc))
        raise
    finally:
        report['seconds'] = time.monotonic() - began


def compaction_interval(cur):
    rows = sql(cur, "SHOW PARAMETERS LIKE 'ob_compaction_schedule_interval'")
    fields = [item[0].lower() for item in cur.description]
    values = {row[fields.index('value')] for row in rows}
    if len(values) != 1:
        raise ValueError('Cannot identify one original compaction interval')
    return values.pop()


def major_freeze(cur, timeout, state):
    view = 'oceanbase.DBA_OB_MAJOR_COMPACTION'
    before = sql(cur, f'SELECT FROZEN_SCN,STATUS,LAST_SCN,IS_ERROR FROM {view}')
    previous = max(int(row[0]) for row in before)
    original = compaction_interval(cur)
    report = dict(before=before, original_schedule_interval=original,
                  temporary_schedule_interval='10s', schedule_restored=False)
    state['major_compaction'] = report
    try:
        sql(cur, 'ALTER SYSTEM SET ob_compaction_schedule_interval=%s', ('10s',))
        sql(cur, 'ALTER SYSTEM MAJOR FREEZE')
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rows = sql(cur, f'SELECT FROZEN_SCN,STATUS,LAST_SCN,IS_ERROR FROM {view}')
            report['after'] = rows
            if any(row[3] != 'NO' for row in rows):
                raise RuntimeError(f'Major compaction reports an error: {rows}')
            if rows and all(int(r[0]) > previous and r[1] == 'IDLE' and
                            int(r[2]) >= int(r[0]) for r in rows):
                return report
            time.sleep(2)
        raise TimeoutError('Major compaction did not finish; no ready snapshot published')
    finally:
        sql(cur, 'ALTER SYSTEM SET ob_compaction_schedule_interval=%s', (original,))
        report['restored_schedule_interval'] = compaction_interval(cur)
        report['schedule_restored'] = report['restored_schedule_interval'] == original
        if not report['schedule_restored']:
            raise AssertionError('Compaction interval was not restored')


def index_probe(cur, samples, timeout):
    results = {}
    for column, values in samples.items():
        query = (f'SELECT /*+ INDEX(d idx_{column}) */ tenant_id,doc_id FROM docs d '
                 f'WHERE {column} IS NOT NULL ORDER BY cosine_distance({column},%s) '
                 'APPROXIMATE LIMIT 100')
        encoded = canonical(values)
        deadline = time.monotonic() + timeout
        while True:
            rows = sql(cur, query, (encoded,))
            if len(rows) == 100 and len(set(rows)) == 100:
                break
            if time.monotonic() > deadline:
                raise TimeoutError(f'ANN visibility failed for {column}: {len(rows)}')
            time.sleep(1)
        plan = sql(cur, 'EXPLAIN ' + query, (encoded,))
        if 'VECTOR INDEX' not in str(plan).upper():
            raise RuntimeError(f'ANN probe did not use a vector index: {column}')
        results[column] = dict(rows=rows, plan=plan)
    return results


def build(args, state):
    official = args.repo / 'tests/performance/multimodal_search'
    config = json.loads((official / 'config/database.local.json').read_text())
    source = config['database']
    if not re.fullmatch(r'[A-Za-z0-9_]+', source) or source == DATABASE:
        raise ValueError('Unexpected source database')
    with connect(args.port, args.timeout, source) as conn, conn.cursor() as cur:
        sql(cur, f'SET ob_query_timeout={args.timeout * 1000000}')
        rows = sql(cur, 'SELECT ' + ','.join(COLUMNS) + ' FROM docs ORDER BY tenant_id,doc_id')
        if len(rows) != BASE_ROWS:
            raise ValueError(f'Seed requires exactly 2000 ready source rows, found {len(rows)}')
        state['source_data'] = data_digest(cur)
        state['source_ddl'] = sql(cur, 'SHOW CREATE TABLE docs')
        state['source_indexes'] = sql(cur, 'SHOW INDEX FROM docs')
        vectors = [[vector(row[-2]), vector(row[-1])] for row in rows]
        dimensions = {len(v) for pair in vectors for v in pair if v is not None}
        if len(dimensions) != 1:
            raise ValueError('Expected equal, nonempty text/image vector dimensions')
        dimension = dimensions.pop()
        max_id = max(int(row[1]) for row in rows)
        if max_id + args.rows - BASE_ROWS > 2**63-1:
            raise OverflowError('Expanded doc_id would exceed signed BIGINT')
        state.update(source_database=source, dimension=dimension, original_max_doc_id=max_id)
        ddl = state['source_ddl'][0][1]
        storage = ''
        for pattern in (r"COMPRESSION\s*=\s*'[^']+'", r'ROW_FORMAT\s*=\s*\w+',
                        r'BLOCK_SIZE\s*=\s*\d+', r'DEFAULT CHARSET\s*=\s*\w+',
                        r'COLLATE\s*=\s*\w+'):
            match = re.search(pattern, ddl, re.IGNORECASE)
            if match:
                storage += ' ' + match.group(0)
        sql(cur, f'CREATE DATABASE {DATABASE}')
        sql(cur, f'USE {DATABASE}')
        sql(cur, f'''CREATE TABLE docs(
          tenant_id BIGINT NOT NULL,doc_id BIGINT NOT NULL,title VARCHAR(2048),description TEXT,
          image_uri VARCHAR(4096),image_revision BIGINT,tags JSON NOT NULL,created_at DATETIME(6),
          visibility VARCHAR(16) NOT NULL,allowed_principals JSON NOT NULL,content_version BIGINT NOT NULL,
          text_vec VECTOR({dimension}),image_vec VECTOR({dimension}),PRIMARY KEY(tenant_id,doc_id)){storage}''')
        sql(cur, 'INSERT INTO docs(' + ','.join(COLUMNS) + ') SELECT ' + ','.join(COLUMNS) +
            f' FROM `{source}`.docs ORDER BY tenant_id,doc_id')
        if data_digest(cur) != state['source_data']:
            raise AssertionError('Materialized ordinary columns changed the original 2000 rows')
        sql(cur, 'CREATE TABLE _seed_keys(ordinal INT PRIMARY KEY,tenant_id BIGINT,source_doc_id BIGINT)')
        cur.executemany('INSERT INTO _seed_keys VALUES(%s,%s,%s)',
                        [(i, row[0], row[1]) for i, row in enumerate(rows)])
        sql(cur, f'CREATE TABLE _vector_batch(ordinal INT PRIMARY KEY,doc_id BIGINT,text_vec VECTOR({dimension}),image_vec VECTOR({dimension}))')
        seen = [set(), set()]
        duplicates = [0, 0]
        generation_hash = hashlib.sha256()
        prefix_hashes = {str(BASE_ROWS): generation_hash.hexdigest()}
        for copy_number in range(1, args.rows // BASE_ROWS):
            batch = []
            for ordinal, (row, pair) in enumerate(zip(rows, vectors)):
                values = [perturb(v, copy_number, row[0], row[1], channel)
                          for channel, v in enumerate(pair)]
                doc_id = max_id + (copy_number-1)*BASE_ROWS + ordinal + 1
                for channel, value in enumerate(values):
                    if value is not None:
                        key = struct.pack('<' + 'f'*dimension, *value)
                        duplicates[channel] += key in seen[channel]
                        seen[channel].add(key)
                payload = (ordinal, doc_id, *(None if v is None else canonical(v) for v in values))
                generation_hash.update((canonical(payload) + '\n').encode())
                batch.append(payload)
            sql(cur, 'START TRANSACTION')
            for first in range(0, len(batch), 256):
                cur.executemany('INSERT INTO _vector_batch VALUES(%s,%s,%s,%s)', batch[first:first+256])
            metadata = ','.join('d.' + col for col in COLUMNS[2:-2])
            sql(cur, 'INSERT INTO docs(' + ','.join(COLUMNS) + ') '
                f'SELECT d.tenant_id,v.doc_id,{metadata},v.text_vec,v.image_vec '
                f'FROM _vector_batch v JOIN _seed_keys k ON k.ordinal=v.ordinal '
                f'JOIN `{source}`.docs d ON d.tenant_id=k.tenant_id AND d.doc_id=k.source_doc_id '
                'ORDER BY v.ordinal')
            conn.commit()
            sql(cur, 'TRUNCATE TABLE _vector_batch')
            count = (copy_number + 1) * BASE_ROWS
            if count in (20000, 200000):
                prefix_hashes[str(count)] = generation_hash.hexdigest()
            print(f'GENERATED {count}/{args.rows}', flush=True)
        sql(cur, 'DROP TABLE _vector_batch')
        sql(cur, 'DROP TABLE _seed_keys')
        if any(duplicates):
            raise AssertionError(f'Deterministic clone vectors unexpectedly duplicated: {duplicates}')
        state.update(vector_generation_prefix_sha256=prefix_hashes,
                     duplicate_clone_vectors=duplicates)
        for column in ('text_vec', 'image_vec'):
            print('INDEX', column, flush=True)
            sql(cur, f'CREATE VECTOR INDEX idx_{column} ON docs({column}) '
                'WITH(distance=cosine,type=hnsw,lib=vsag,m=16,ef_construction=200,ef_search=200)')
        print('INDEX fts', flush=True)
        sql(cur, 'CREATE FULLTEXT INDEX idx_fts ON docs(title,description) WITH PARSER ngram')
        state['ddl'] = sql(cur, 'SHOW CREATE TABLE docs')
        state['indexes'] = sql(cur, 'SHOW INDEX FROM docs')
        state['table_status'] = sql(cur, "SHOW TABLE STATUS LIKE 'docs'")
        samples = {col: next(pair[i] for pair in vectors if pair[i] is not None)
                   for i, col in enumerate(('text_vec', 'image_vec'))}
        state['index_probes'] = index_probe(cur, samples, args.timeout)
        print('MAJOR COMPACTION', flush=True)
        major_freeze(cur, args.timeout, state)
        print('FULL OPTIMIZER STATISTICS', flush=True)
        gather_statistics(cur, args.rows, state)
        state['table_status_after_compaction'] = sql(cur, "SHOW TABLE STATUS LIKE 'docs'")
        state['vector_index_tasks'] = sql(cur, 'SELECT * FROM oceanbase.DBA_OB_VECTOR_INDEX_TASKS')
        state['data'] = data_digest(cur)
        if state['data']['rows'] != args.rows:
            raise AssertionError('Expanded row count mismatch')
        if data_digest(cur, 'WHERE doc_id<=%s', (max_id,)) != state['source_data']:
            raise AssertionError('Original 2000 row prefix changed')
        state['distribution'] = sql(cur, 'SELECT tenant_id,visibility,COUNT(*) FROM docs GROUP BY tenant_id,visibility ORDER BY tenant_id,visibility')
        state['samples'] = samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('repo', 'binary', 'seed-instance', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--rows', required=True, type=int, choices=(2000, 20000, 200000))
    parser.add_argument('--port', required=True, type=int)
    parser.add_argument('--timeout', type=int, default=1800)
    args = parser.parse_args()
    if os.name != 'posix' or not Path('/proc').is_dir():
        parser.error('Run under Linux/WSL; stopped-source checks require /proc')
    if not 1024 <= args.port <= 65535 or args.timeout < 60:
        parser.error('Invalid port or timeout')
    for key in ('repo', 'binary', 'seed_instance'):
        setattr(args, key, getattr(args, key).resolve(strict=True))
    args.output = args.output.resolve()
    if args.output.exists() or args.seed_instance in args.output.parents or args.output in args.seed_instance.parents:
        parser.error('Output must be new and disjoint from the seed instance')
    if not (args.seed_instance / 'store').is_dir():
        parser.error('Seed is not a seekdb instance directory')
    require_stopped(args.seed_instance)
    before = tree_inventory(args.seed_instance)
    args.output.mkdir(parents=True, exist_ok=False)
    instance = args.output / 'instance'
    instance.mkdir()
    state = dict(complete=False, local_only=True, contest_score=False, database=DATABASE,
                 rows=args.rows, seed=SEED, perturbation_relative_amplitude=0.04,
                 instance=str(instance), seed_instance=str(args.seed_instance),
                 source_description='User-supplied stopped official A2 instance after the update workload; its row/version values, not pristine public initial truth, define the preserved 2000-row prefix.',
                 binary=str(args.binary), binary_sha256=sha_file(args.binary), port=args.port,
                 started_at=datetime.now(timezone.utc).isoformat(),
                 seed_metadata_sha256=hashlib.sha256(canonical(before).encode()).hexdigest(),
                 copy_policy='cp -a --reflink=auto --sparse=always; never hard links; top-level log/ and logs/ recreated empty',
                 stop_policy='SIGUSR1 prepare_stop/set_stop, wait up to 180s; forced SIGKILL or any nonzero exit invalidates the snapshot',
                 semantics='Same official query SQL; ordinary stored vector columns; original 2000 rows unchanged. Expanded vectors are deterministic synthetic variants; expanded quality needs its own exact reference.',
                 tie_policy='Reject duplicate generated vectors after float32 rounding. Distinct vectors can still have tied cosine distances; this does not claim unique ranking boundaries or reuse the public 2000-row oracle.',
                 cold_definition='Stopped snapshot verified by restart; database caches reset by later restart. OS page cache is NOT evicted or claimed cold by this builder.')
    official = args.repo / 'tests/performance/multimodal_search'
    state['official_inputs_sha256'] = {str(path.relative_to(official)): sha_file(path)
        for path in [official / 'database_adapter.py', official / 'data/quality.json',
                     official / 'data/manifest.json', official / 'config/database.local.json']
        + sorted((official / 'data').glob('*queries.jsonl')) if path.is_file()}
    save(args.output / 'manifest.json', state)
    child = None

    def interrupted(signum, frame):
        raise SystemExit(128 + signum)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupted)
    try:
        omitted = [row for row in before if len(Path(row[0]).parts) > 1
                   and Path(row[0]).parts[0] in ('log', 'logs')]
        state['copy_omitted_history_logs'] = dict(entries=len(omitted),
            allocated_bytes=sum(row[4]*512 for row in omitted), roots=['log/', 'logs/'])
        save(args.output / 'manifest.json', state)
        for source_path in sorted(args.seed_instance.iterdir()):
            destination = instance / source_path.name
            source_mode = source_path.lstat().st_mode
            if source_path.name in ('log', 'logs') and stat.S_ISDIR(source_mode):
                destination.mkdir(mode=stat.S_IMODE(source_mode))
            else:
                subprocess.run(['cp', '-a', '--reflink=auto', '--sparse=always',
                                str(source_path), str(destination)], check=True)
        for name, _, _, mode, _, target in before:
            if target is not None or (len(Path(name).parts) > 1 and Path(name).parts[0] in ('log', 'logs')):
                continue
            src_info = (args.seed_instance / name).lstat()
            dst_info = (instance / name).lstat()
            if not stat.S_ISDIR(mode) and (src_info.st_dev, src_info.st_ino) == (dst_info.st_dev, dst_info.st_ino):
                raise RuntimeError('Snapshot copy unexpectedly hard-linked to the original')
        require_stopped(args.seed_instance)
        if tree_inventory(args.seed_instance) != before:
            raise RuntimeError('Seed changed during copying')
        child, command = start(args, 'build-server')
        state['server_command'] = command
        build(args, state)
        save(args.output / 'manifest.json', state)
        state['build_server_stop'] = stop(child)
        child = None
        child, _ = start(args, 'verify-restart-server')
        with connect(args.port, args.timeout, DATABASE) as conn, conn.cursor() as cur:
            sql(cur, f'SET ob_query_timeout={args.timeout * 1000000}')
            restarted = data_digest(cur)
            if restarted != state['data']:
                raise AssertionError('Persisted dataset changed after cold database restart')
            state['restart_data'] = restarted
            state['restart_index_probes'] = index_probe(cur, state['samples'], args.timeout)
            state['restart_ddl'] = sql(cur, 'SHOW CREATE TABLE docs')
            if state['restart_ddl'] != state['ddl']:
                raise AssertionError('DDL changed after restart')
            state['restart_compaction_interval'] = compaction_interval(cur)
            if state['restart_compaction_interval'] != state['major_compaction']['original_schedule_interval']:
                raise AssertionError('Compaction interval changed across restart')
        state['restart_server_stop'] = stop(child)
        child = None
        require_stopped(instance)
        require_stopped(args.seed_instance)
        if tree_inventory(args.seed_instance) != before:
            raise RuntimeError('Seed changed during fixture construction')
        inventory = tree_inventory(instance)
        save(args.output / 'snapshot-files.json', inventory)
        state.update(complete=True, stopped=True, finished_at=datetime.now(timezone.utc).isoformat(),
                     snapshot_allocated_bytes=sum(row[4]*512 for row in inventory),
                     snapshot_metadata_sha256=hashlib.sha256(canonical(inventory).encode()).hexdigest())
        save(args.output / 'manifest.json', state)
        print('READY', canonical(dict(instance=str(instance), database=DATABASE,
                                      rows=args.rows, data=state['data'])), flush=True)
    except BaseException as exc:
        state['failure'] = dict(type=type(exc).__name__, message=str(exc))
        save(args.output / 'manifest.json', state)
        raise
    finally:
        if child is not None:
            stop(child)


if __name__ == '__main__':
    main()
