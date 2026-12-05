#!/usr/bin/env python3
"""Local A/G2 x concurrency 1/32 HTTP diagnostic, never an official score.

Each arm starts an independent non-hard-linked copy of the same stopped final
update snapshot. The official adapter's main/preflight would DROP its tables;
the explicit diagnostic bootstrap below instead validates the existing fixture
and serves the original authenticated handler/search/session/audit methods.
No reset, schema change, Mock AI, cache flush, SQL tagging, or session reuse.
Only the startup readiness gate and a read-only operation allowlist differ.
"""

import argparse
from collections import Counter, defaultdict
import concurrent.futures
from contextlib import ExitStack
import copy
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import signal
import socket
import ssl
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import uuid

from ann_topn_probe import copy_snapshot, file_sha256
from ann_scale_fixture import require_stopped, tree_inventory, stop as stop_database
from bottleneck_probe import proc_stats, summary as timing_summary
from rapid_kernel_screen import cleanup_instance


ADAPTER_SHA256 = '040426cd9162195b2efa2f5ddc56d9b58ca2b77a5a0f5812831bbdb7e3445c9a'
PLAN_VIEW = 'oceanbase.V$OB_PLAN_CACHE_PLAN_STAT'
PLAN_FIELDS = ('EXECUTIONS', 'ELAPSED_TIME', 'CPU_TIME', 'APPLICATION_WAIT_TIME',
               'CONCURRENCY_WAIT_TIME', 'USER_IO_WAIT_TIME', 'DISK_READS',
               'BUFFER_GETS', 'ROWS_PROCESSED')
PLAN_IDENTITY = ('DB_ID', 'SQL_ID', 'PLAN_ID', 'FIRST_LOAD_TIME', 'PLAN_HASH')


def save(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2,
        allow_nan=False, default=str) + '\n', encoding='utf-8', newline='\n')
    os.replace(temporary, path)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False, default=str)


def digest_value(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def import_official(repo):
    here = repo / 'tests/performance/multimodal_search'
    normalized = hashlib.sha256((here / 'database_adapter.py').read_bytes().replace(b'\r\n', b'\n')).hexdigest()
    if normalized != ADAPTER_SHA256:
        raise ValueError('official database_adapter.py hash mismatch')
    if sys.version_info[:2] != (3, 12) or importlib.metadata.version('PyMySQL') != '1.0.2':
        raise ValueError('this matched diagnostic requires Python 3.12 and PyMySQL distribution 1.0.2')
    sys.path.insert(0, str(here))
    sys.path.insert(0, str(here / 'benchmark'))
    import database_adapter
    import throughput
    from lib.adapter import Adapter, search_body
    from lib.oracle import assess, judge, read_jsonl
    from run_throughput_stack import ready, stop
    return dict(here=here, module=database_adapter, throughput=throughput,
                Adapter=Adapter, search_body=search_body, assess=assess,
                judge=judge, read_jsonl=read_jsonl, ready=ready, stop=stop)


def fixture(api):
    data = api['here'] / 'data'
    manifest = json.loads((data / 'manifest.json').read_text())
    quality = json.loads((data / 'quality.json').read_text())
    for name, expected in manifest['files'].items():
        if file_sha256(data / name) != expected:
            raise ValueError('public fixture hash mismatch: ' + name)
    point = manifest['scenarios']['update']['checkpoints'][-1]
    queries = list(api['read_jsonl'](data / point['queries']))
    truths = list(api['read_jsonl'](data / point['truth']))
    tasks = [dict(identity=q['identity'], bucket=q['bucket'], body=api['search_body'](q)) for q in queries]
    keys = [q['body']['query_id'] for q in tasks]
    if len(keys) != 128 or len(set(keys)) != 128 or set(keys) != {q['query_id'] for q in truths}:
        raise ValueError('expected all 128 distinct final-update public queries/truths')
    if any('checkpoint_token' in q['body'] or q['body'].get('rerank') or q['body'].get('mode') != 'ann' for q in tasks):
        raise ValueError('expected ordinary ANN searches without checkpoint tokens or reranking')
    return data, manifest, quality, point, tasks, truths


def verify_existing(adapter, api):
    """Reuse the official row oracle on a short private read snapshot; no reset."""
    data, manifest, quality, point, tasks, truths = fixture(api)
    token = 'diagnostic-verify-' + uuid.uuid4().hex
    deadline = time.monotonic() + 120
    with adapter.connection() as conn:
        owner = adapter.sql(conn, 'SELECT owner FROM adapter_owner')
        if owner != [{'owner': 'multimodal-throughput-v1'}]:
            raise ValueError('existing database lacks official fixture ownership marker')
        adapter.snapshot(conn)
        adapter.snapshots[token] = dict(conn=conn, lock=threading.Lock(), deadline=deadline, closed=False)
        class ReadOnlyRows:
            timeout = 30
            def call(self, operation, body, identity, timeout=None):
                if operation != 'read_rows' or identity != manifest['admin_identity']:
                    raise ValueError('verification permits only official read_rows')
                return adapter.read_rows(body, identity)
        try:
            versions = api['throughput'].verify_rows(ReadOnlyRows(), point, data, token,
                manifest['admin_identity'], deadline, {})
            queue = adapter.tasks(conn)
            if queue['backlog'] != 0 or queue['failed_task_count'] != 0:
                raise ValueError('source fixture is not quiescent; Mock AI will not be started')
            derived = adapter.sql(conn, 'SELECT tenant_id,doc_id,content_version,text_vec,image_vec FROM docs ORDER BY tenant_id,doc_id')
            missing = adapter.sql(conn, "SELECT COUNT(*) AS n FROM docs WHERE ((COALESCE(title,'')<>'' OR COALESCE(description,'')<>'') AND text_vec IS NULL) OR (COALESCE(image_uri,'')<>'' AND image_vec IS NULL)")
            if missing != [{'n': 0}]:
                raise ValueError('existing fixture has missing required vectors')
            indexes = adapter.sql(conn, 'SHOW INDEX FROM docs')
            names = {row['Key_name'] for row in indexes}
            if not {'idx_text_vec', 'idx_image_vec', 'idx_fts'} <= names:
                raise ValueError('existing fixture is missing official indexes')
        finally:
            adapter.snapshots.pop(token, None)
            conn.rollback()
    result = dict(checkpoint=point, rows=len(versions), versions=[dict(tenant_id=k[0], doc_id=k[1], content_version=v)
                for k, v in sorted(versions.items())],
                derived_rows_sha256=digest_value(derived), backlog=queue,
                index_names=sorted(names), business_rows_match_official_final_update=True)
    return json.loads(canonical(result))


def serve_existing(args):
    """Explicit diagnostic startup, without changing imported official source."""
    api = import_official(args.repo)
    module = api['module']
    config = json.loads(args.serve_config.read_text())
    class ExistingFixtureAdapter(module.DatabaseAdapter):
        def dispatch(self, operation, body, identity):
            if operation not in {'search', 'stats', 'capabilities'}:
                raise module.AdapterError('read-only diagnostic endpoint', 403)
            return super().dispatch(operation, body, identity)
    adapter = ExistingFixtureAdapter(config)  # normal bearer/PID/listener checks
    try:
        state = verify_existing(adapter, api)
        adapter.epoch = uuid.uuid4().hex
        adapter.scenario = 'diagnostic-final-update-readonly'
        adapter.round = 0
        adapter.usable = True
        # verified remains False: the destructive official preflight was not run.
        class Server(module.ThreadingHTTPServer):
            def service_actions(self):
                adapter.reap_snapshots()
        server = Server((config['listen_host'], config['listen_port']), module.handler(adapter))
        def interrupted(signum, frame):
            raise SystemExit(128 + signum)
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, interrupted)
        try:
            save(args.serve_config.parent / 'adapter-ready.json', dict(state=state,
                pid=os.getpid(), db_pid=adapter.db_pid, epoch=adapter.epoch,
                destructive_preflight_run=False, official_capabilities_certified=False))
            print('Read-only existing-fixture adapter listening', flush=True)
            server.serve_forever()
        finally:
            server.server_close()
    finally:
        adapter.close_snapshots()
        adapter.lockfile.close()


def read_plan_stats(direct, monitor, db_id):
    fields = ','.join(PLAN_IDENTITY + ('QUERY_SQL',) + PLAN_FIELDS)
    rows = direct.sql(monitor, 'SELECT ' + fields + ' FROM ' + PLAN_VIEW +
        ' WHERE DB_ID=%s AND QUERY_SQL LIKE %s', (db_id, r'WITH route\_0 AS%'))
    result = {}
    for row in rows:
        key = canonical([str(row[name]) for name in PLAN_IDENTITY])
        if key in result:
            raise ValueError('duplicate plan generation identity')
        for field in PLAN_FIELDS:
            if row[field] is None or int(row[field]) < 0:
                raise ValueError('unavailable or invalid real plan counter: ' + field)
            row[field] = int(row[field])
        result[key] = row
    return result


def plan_delta(before, after, expected_by_sql=None, *, allow_new=False):
    issues = []
    disappeared = sorted(set(before) - set(after))
    new = sorted(set(after) - set(before))
    if disappeared:
        issues.append('plan_generations_disappeared')
    if new and not allow_new:
        issues.append('new_unwarmed_plan_generations')
    groups = defaultdict(lambda: {field: 0 for field in PLAN_FIELDS})
    for key, row in after.items():
        old = before.get(key, {})
        for field in PLAN_FIELDS:
            value = row[field] - old.get(field, 0)
            if value < 0:
                issues.append('counter_decreased:' + field)
            groups[row['SQL_ID']][field] += value
    totals = {field: sum(group[field] for group in groups.values()) for field in PLAN_FIELDS}
    coverage = {}
    if expected_by_sql is not None:
        for sql_id in sorted(set(expected_by_sql) | set(groups)):
            expected = expected_by_sql.get(sql_id, 0)
            observed = groups.get(sql_id, {}).get('EXECUTIONS', 0)
            coverage[sql_id] = dict(expected=expected, observed=observed,
                fraction=observed / expected if expected else None, matches=observed == expected)
            if observed != expected:
                issues.append('execution_coverage_mismatch:' + sql_id)
    return dict(valid=not issues, issues=sorted(set(issues)), totals=totals,
                by_sql_id=dict(groups), coverage=coverage,
                disappeared_generations=disappeared, new_generations=new)


def settle_stats(direct, monitor, db_id, before, count, timeout):
    deadline = time.monotonic() + timeout
    while True:
        after = read_plan_stats(direct, monitor, db_id)
        delta = plan_delta(before, after, allow_new=True)
        if delta['totals']['EXECUTIONS'] >= count or delta['disappeared_generations'] or time.monotonic() >= deadline:
            return after
        time.sleep(0.05)


def http_request(client, task, index):
    body = dict(task['body'])
    protocol_id = uuid.uuid4().hex
    body.update(query_id=protocol_id, request_id=protocol_id)
    start = time.perf_counter_ns()
    try:
        response = client.call('search', body, task['identity'])
        error = None
    except Exception as exc:
        response, error = None, dict(type=type(exc).__name__, message=str(exc))
    end = time.perf_counter_ns()
    return dict(index=index, query_id=task['body']['query_id'], protocol_query_id=protocol_id,
                bucket=task['bucket'], start_ns=start, end_ns=end,
                request_ms=(end-start)/1e6, response=response, error=error)


def http_batch(client, tasks, repeats, concurrency):
    count = len(tasks) * repeats
    cursor = iter(range(count))
    lock = threading.Lock()
    records = []
    clock = {}
    barrier = threading.Barrier(concurrency + 1, action=lambda: clock.update(start_ns=time.perf_counter_ns()))
    def worker():
        local = []
        barrier.wait(timeout=60)
        while True:
            with lock:
                index = next(cursor, None)
            if index is None:
                break
            local.append(http_request(client, tasks[index % len(tasks)], index))
        return local
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(worker) for _ in range(concurrency)]
        barrier.wait(timeout=60)
        for future in futures:
            records.extend(future.result())
    records.sort(key=lambda row: row['index'])
    if [row['index'] for row in records] != list(range(count)):
        raise ValueError('fixed batch request accounting mismatch')
    wall = (max(row['end_ns'] for row in records)-clock['start_ns'])/1e9
    success = sum(row['error'] is None and isinstance(row['response'], dict)
                  and not row['response'].get('error') for row in records)
    return records, dict(requests=count, concurrency=concurrency, wall_seconds=wall,
        finite_batch_qps=count/wall, successful_http_qps=success/wall, http_successes=success,
        latency_ms=timing_summary([row['request_ms'] for row in records]),
        bucket_latency_ms={bucket: timing_summary([row['request_ms'] for row in records if row['bucket'] == bucket])
            for bucket in sorted({row['bucket'] for row in records})})


def validate_records(records, truths, quality, versions, api, expected_hashes):
    truth_by_id = {row['query_id']: row for row in truths}
    reports = []
    for offset in range(0, len(records), len(truths)):
        chunk = records[offset:offset+len(truths)]
        wanted, actual = [], []
        for record in chunk:
            if record['error'] or not isinstance(record['response'], dict):
                raise ValueError('HTTP request failed: ' + record['query_id'])
            response = copy.deepcopy(record['response'])
            if response.get('query_id') != record['protocol_query_id'] or not response.get('snapshot_id'):
                raise ValueError('missing/wrong HTTP query or snapshot identity')
            target = copy.deepcopy(truth_by_id[record['query_id']])
            target['snapshot_id'] = response['snapshot_id']
            target['legal_versions'] = {str(k[1]): versions[tuple(k)] for k in target['legal']}
            response['query_id'] = record['query_id']
            assessed = api['assess'](target, response, False)
            if assessed['problems'] or any(assessed[name] is not None and assessed[name] != 1.0 for name in ('recall', 'ndcg')):
                raise ValueError('official oracle quality mismatch: ' + canonical(assessed))
            # The oracle checks candidate legality; additionally verify versions
            # at every candidate/rerank boundary, not only final hits.
            for boundary in ('candidates', 'rerank_inputs', 'hits'):
                for row in response[boundary]:
                    key = (row['tenant_id'], row['doc_id'])
                    if key not in versions or row.get('content_version') != versions[key]:
                        raise ValueError('stale candidate/result version')
            result_hash = digest_value({name: response[name] for name in
                ('model_version', 'candidates', 'hits', 'rerank_inputs')})
            key = record['query_id']
            if key in expected_hashes and expected_hashes[key] != result_hash:
                raise ValueError('cross-version/cross-concurrency full result mismatch: ' + key)
            expected_hashes.setdefault(key, result_hash)
            record['quality'] = assessed
            record['result_sha256'] = result_hash
            wanted.append(target)
            actual.append(response)
        report = api['judge'](wanted, actual, quality)
        if not report['passed']:
            raise ValueError('full 128-query official judge failed')
        reports.append(report)
    return reports


def make_schedule(groups):
    rows = []
    for group in range(groups):
        concurrencies = (1, 1, 32, 32) if group % 2 == 0 else (32, 32, 1, 1)
        for position, (variant, concurrency) in enumerate(zip('AGGA', concurrencies), 1):
            rows.append(dict(label=f'g{group+1}-{position}-{variant}-c{concurrency}',
                             group=group+1, position=position, variant=variant, concurrency=concurrency))
    return rows


def compare_arms(arms):
    cells = {}
    for variant in ('A', 'G'):
        for concurrency in (1, 32):
            selected = [a for a in arms if a['variant'] == variant and a['concurrency'] == concurrency]
            if not selected:
                continue
            valid_sql = [a for a in selected if a['server_plan_statistics']['valid']]
            cells[f'{variant}/c{concurrency}'] = dict(labels=[a['label'] for a in selected],
                qps_values=[a['http']['finite_batch_qps'] for a in selected],
                qps_median=statistics.median(a['http']['finite_batch_qps'] for a in selected),
                request_mean_ms_median=statistics.median(a['http']['latency_ms']['mean'] for a in selected),
                request_p99_ms_median=statistics.median(a['http']['latency_ms']['p99'] for a in selected),
                server_complete_arms=len(valid_sql),
                server_elapsed_ms_median=(statistics.median(a['server_plan_statistics']['per_request_ms']['ELAPSED_TIME'] for a in valid_sql)
                    if len(valid_sql) == len(selected) else None),
                server_cpu_ms_median=(statistics.median(a['server_plan_statistics']['per_request_ms']['CPU_TIME'] for a in valid_sql)
                    if len(valid_sql) == len(selected) else None))
    comparisons = {}
    for concurrency in (1, 32):
        a, g = cells.get(f'A/c{concurrency}'), cells.get(f'G/c{concurrency}')
        if not a or not g:
            continue
        comparisons[str(concurrency)] = {name: (g[name]/a[name] if a[name] and g[name] is not None else None)
            for name in ('qps_median', 'request_mean_ms_median', 'request_p99_ms_median',
                         'server_elapsed_ms_median', 'server_cpu_ms_median')}
    interaction = {}
    if {'1', '32'} <= set(comparisons):
        for name in comparisons['1']:
            low, high = comparisons['1'][name], comparisons['32'][name]
            interaction[name] = high/low if low and high is not None else None
    return dict(cells=cells, candidate_over_baseline_ratios=comparisons,
                ratio_at_c32_divided_by_ratio_at_c1=interaction,
                decision_threshold=None, note='Descriptive ratios only. No user acceptance boundary has been invented.')


def run_arm(args, arm, api, binaries, hashes, source_inventory, reference_results, reference_state):
    out = args.output / arm['label']
    out.mkdir()
    for port in (args.port, args.http_port):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(('127.0.0.1', port))
    require_stopped(args.snapshot)
    if tree_inventory(args.snapshot) != source_inventory:
        raise ValueError('source stopped snapshot metadata changed')
    instance = out / 'instance'
    copy_method = copy_snapshot(args.snapshot, instance, skip_runtime_logs=True)
    # Verify every regular copied inode is independent before starting it.
    for directory, _, files in os.walk(instance, followlinks=False):
        for name in files:
            path = Path(directory) / name
            source = args.snapshot / path.relative_to(instance)
            if not path.is_symlink() and source.exists() and os.path.samefile(path, source):
                raise ValueError('copy unexpectedly shares source inode')
    pidfile = instance / 'run/seekdb.pid'
    if pidfile.exists():
        pidfile.unlink()  # copied stale runtime PID only
    st = instance.stat()
    owner = dict(path=str(instance.resolve()), nonce=uuid.uuid4().hex, device=st.st_dev, inode=st.st_ino)
    save(out / 'instance-owner.json', owner)
    result = dict(arm, copy_method=copy_method, source_snapshot=str(args.snapshot))
    cfg = json.loads((api['here'] / 'config/database.local.json').read_text())
    cfg.update(dataset=str(api['here'] / 'data'), evidence=str(out / 'adapter-evidence'),
               listen_host='127.0.0.1', listen_port=args.http_port)
    save(out / 'database.json', cfg)
    client_cfg = json.loads((api['here'] / 'config/adapter.local.json').read_text())
    client_cfg['base_url'] = f'http://127.0.0.1:{args.http_port}'
    save(out / 'client.json', client_cfg)
    dsn = dict(host='127.0.0.1', port=args.port, user='root')
    env = dict(os.environ)
    env[cfg['dsn_env']] = json.dumps(dsn)
    env.pop('MM_MOCK_API_KEY', None)
    env['LD_LIBRARY_PATH'] = str(args.repo / 'deps/3rd/usr/local/oceanbase/deps/devel/lib')
    children = {}
    with ExitStack() as stack:
        def start(name, command, stopper):
            log = stack.enter_context((out / (name + '.log')).open('w'))
            process = subprocess.Popen([str(x) for x in command], cwd=args.repo, env=env,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            stack.callback(stopper, process)
            children[name] = process
            return process
        db = start('seekdb', [binaries[arm['variant']], '--nodaemon', '--base-dir=' + str(instance),
                            '--port=' + str(args.port)], stop_database)
        import pymysql
        def sql_ready():
            try:
                with pymysql.connect(**dsn, connect_timeout=2, read_timeout=2):
                    return True
            except pymysql.OperationalError:
                return False
        api['ready']('SQL', sql_ready, children, 180)
        if file_sha256(Path('/proc') / str(db.pid) / 'exe') != hashes[arm['variant']]:
            raise ValueError('running server executable does not match selected binary')
        env[cfg['database_pid_env']] = str(db.pid)
        start('adapter', [sys.executable, '-u', '-B', Path(__file__).resolve(), '--repo', args.repo,
                         '--serve-config', out / 'database.json'], api['stop'])
        api['ready']('existing fixture HTTP adapter', lambda: (out / 'adapter-ready.json').exists(), children, 180)
        ready_state = json.loads((out / 'adapter-ready.json').read_text())
        state = ready_state['state']
        if reference_state and state != reference_state:
            raise ValueError('snapshot business versions/vector state changed across arms')
        reference_state.update(state)
        result['fixture'] = state
        versions = {(r['tenant_id'], r['doc_id']): r['content_version'] for r in state['versions']}
        client = api['Adapter'](out / 'client.json')
        bad_config = copy.deepcopy(client_cfg)
        bad_config['identity_tokens']['alice'] = 'deliberately-invalid-diagnostic-token'
        save(out / 'invalid-auth-client.json', bad_config)
        try:
            api['Adapter'](out / 'invalid-auth-client.json').call('search', {}, 'alice')
        except urllib.error.HTTPError as exc:
            if exc.code != 401:
                raise ValueError('authentication check returned unexpected HTTP status') from exc
        else:
            raise ValueError('adapter accepted an invalid bearer token')
        os.environ[cfg['dsn_env']] = env[cfg['dsn_env']]
        direct = api['module'].DatabaseAdapter(dict(cfg, evidence=str(out / 'monitor-evidence')), diagnostics_only=True)
        stack.callback(direct.lockfile.close)
        monitor = stack.enter_context(direct.connection())
        db_rows = direct.sql(monitor, 'SELECT database_id FROM oceanbase.__all_database WHERE database_name=%s', (cfg['database'],))
        if len(db_rows) != 1:
            raise ValueError('could not uniquely identify fixture database ID')
        db_id = db_rows[0]['database_id']
        data, manifest, quality, point, tasks, truths = fixture(api)
        mapping, calibration, warm_records = {}, [], []
        before = read_plan_stats(direct, monitor, db_id)
        for index, task in enumerate(tasks):
            record = http_request(client, task, index)
            warm_records.append(record)
            after = settle_stats(direct, monitor, db_id, before, 1, args.stats_settle_seconds)
            delta = plan_delta(before, after, allow_new=True)
            changed = [sql_id for sql_id, values in delta['by_sql_id'].items() if values['EXECUTIONS'] != 0]
            mapped = (delta['valid'] and delta['totals']['EXECUTIONS'] == 1 and len(changed) == 1
                      and delta['by_sql_id'][changed[0]]['EXECUTIONS'] == 1)
            mapping[task['body']['query_id']] = changed[0] if mapped else None
            calibration.append(dict(query_id=task['body']['query_id'], sql_id=mapping[task['body']['query_id']], delta=delta))
            before = after
        save(out / 'warmup-responses.json', warm_records)
        save(out / 'query-sql-calibration.json', calibration)
        result['warmup_quality'] = validate_records(warm_records, truths, quality, versions, api, reference_results)
        save(out / 'warmup-responses.json', warm_records)
        # All warmup and verification SQL have completed before this baseline.
        before = read_plan_stats(direct, monitor, db_id)
        pids = {name: child.pid for name, child in children.items()}
        pids['client'] = os.getpid()
        result['resources_before'] = proc_stats(pids)
        records, result['http'] = http_batch(client, tasks, args.repeats, arm['concurrency'])
        result['resources_after'] = proc_stats(pids)
        after = settle_stats(direct, monitor, db_id, before, len(records), args.stats_settle_seconds)
        save(out / 'plan-before.json', before)
        save(out / 'plan-after.json', after)
        save(out / 'responses.json', records)
        expected = Counter(mapping[task['body']['query_id']] for task in tasks
                           for _ in range(args.repeats) if mapping[task['body']['query_id']] is not None)
        delta = plan_delta(before, after, expected)
        if any(value is None for value in mapping.values()):
            delta['valid'] = False
            delta['issues'].append('query_to_sql_id_calibration_incomplete')
        delta.update(view=PLAN_VIEW, query_to_sql_id=mapping,
            expected_requests=len(records), observed_executions=delta['totals']['EXECUTIONS'],
            aggregate_execution_coverage=delta['totals']['EXECUTIONS']/len(records),
            calibrated_queries=sum(value is not None for value in mapping.values()),
            sql_id_to_query_ids={sql_id: [key for key, value in mapping.items() if value == sql_id]
                for sql_id in sorted(set(mapping.values()) - {None})},
            time_counter_unit='microseconds',
            per_request_ms=({field: delta['totals'][field]/len(records)/1000
                for field in PLAN_FIELDS if field.endswith('_TIME')} if delta['valid'] else None),
            per_sql_id_ms_per_execution=({sql_id: {field: values[field]/values['EXECUTIONS']/1000
                for field in PLAN_FIELDS if field.endswith('_TIME')} for sql_id, values in delta['by_sql_id'].items()
                if values['EXECUTIONS'] > 0} if delta['valid'] else None),
            scope='Search SQL only. Shared parameterized SQL_IDs cannot identify each parameter-query latency. Elapsed/CPU/waits may overlap; do not add or subtract as disjoint phases.')
        result['server_plan_statistics'] = delta
        result['quality'] = validate_records(records, truths, quality, versions, api, reference_results)
        save(out / 'responses.json', records)
        final_state = verify_existing(direct, api)
        if final_state != state:
            raise ValueError('business rows, versions, vectors or index state changed during readonly probe')
        result.update(diagnostic_passed=True, official_score=False,
                      authentication_checked=True, stopped=False,
                      full_candidates_and_hits_identical=True, fixture_unchanged=True)
        save(out / 'summary.json', result)
    result['stopped'] = True
    save(out / 'summary.json', result)
    result['cleanup'] = cleanup_instance(out, args.output, owner, list(children.values()),
        [p.pid for p in children.values()], args.keep_instances)
    save(out / 'summary.json', result)
    if tree_inventory(args.snapshot) != source_inventory:
        raise ValueError('source stopped snapshot metadata changed after run')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, required=True)
    for name in ('baseline', 'candidate', 'snapshot', 'output'):
        parser.add_argument('--' + name, type=Path)
    parser.add_argument('--baseline-sha256')
    parser.add_argument('--candidate-sha256')
    parser.add_argument('--port', type=int, default=2881)
    parser.add_argument('--http-port', type=int, default=18080)
    parser.add_argument('--groups', type=int, default=2, help='even number of mirrored AGGA groups, at least two')
    parser.add_argument('--repeats', type=int, default=2, help='full 128-query measured sweeps per arm, at least two')
    parser.add_argument('--stats-settle-seconds', type=float, default=2.0)
    parser.add_argument('--keep-instances', action='store_true')
    parser.add_argument('--serve-config', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.repo = args.repo.resolve(strict=True)
    if args.serve_config:
        return serve_existing(args)
    if not sys.platform.startswith('linux'):
        parser.error('run on Linux/WSL; --help and static parsing are platform independent')
    if any(getattr(args, name) is None for name in ('baseline', 'candidate', 'snapshot', 'output')):
        parser.error('--baseline --candidate --snapshot --output are required')
    if args.groups < 2 or args.groups % 2 or args.repeats < 2 or args.stats_settle_seconds <= 0:
        parser.error('require an even number of groups >=2, repeats >=2 and positive statistics settle time')
    if not all(1 <= p <= 65535 for p in (args.port, args.http_port)) or args.port == args.http_port:
        parser.error('distinct valid SQL/HTTP ports are required')
    args.snapshot = args.snapshot.resolve(strict=True)
    args.output = args.output.resolve()
    if args.output.exists() or args.output.is_relative_to(args.snapshot) or args.snapshot.is_relative_to(args.output):
        parser.error('output must be new and disjoint from the source snapshot')
    binaries = {'A': args.baseline.resolve(strict=True), 'G': args.candidate.resolve(strict=True)}
    hashes = {label: file_sha256(path) for label, path in binaries.items()}
    for label, wanted in (('A', args.baseline_sha256), ('G', args.candidate_sha256)):
        if wanted and hashes[label] != wanted.lower():
            parser.error('selected binary does not match supplied SHA256: ' + label)
    api = import_official(args.repo)
    data, manifest, quality, point, tasks, truths = fixture(api)
    require_stopped(args.snapshot)
    source_inventory = tree_inventory(args.snapshot)
    args.output.mkdir(parents=True, exist_ok=False)
    save(args.output / 'source-snapshot-inventory.json', source_inventory)
    ap = Path(__file__).resolve().parents[2] / 'agent/conversation.json'
    files = [Path(__file__).resolve(), Path(__file__).with_name('ann_topn_probe.py'),
             Path(__file__).with_name('ann_scale_fixture.py'), Path(__file__).with_name('rapid_kernel_screen.py'),
             Path(__file__).with_name('bottleneck_probe.py'), ap,
             api['here'] / 'database_adapter.py', api['here'] / 'benchmark/throughput.py',
             api['here'] / 'benchmark/lib/adapter.py', api['here'] / 'benchmark/lib/oracle.py',
             api['here'] / 'config/database.local.json', api['here'] / 'config/adapter.local.json',
             data / 'manifest.json'] + [data / name for name in manifest['files']]
    frozen = {str(path): file_sha256(path) for path in files}
    state = dict(local_diagnostic=True, official_score=False, online_submissions_used=0,
        status='running', started_at=datetime.now(timezone.utc).isoformat(),
        binary_paths={k: str(v) for k, v in binaries.items()}, binary_sha256=hashes,
        frozen_file_sha256=frozen, snapshot=str(args.snapshot),
        snapshot_inventory_sha256=digest_value(source_inventory),
        snapshot_inventory_scope='Size/mtime/mode/allocated bytes/link metadata; not sparse-file content hashes.',
        environment=dict(python=platform.python_version(), pymysql=importlib.metadata.version('PyMySQL'),
            openssl=ssl.OPENSSL_VERSION, affinity=sorted(os.sched_getaffinity(0)),
            platform=platform.platform(), cgroup=Path('/proc/self/cgroup').read_text()),
        protocol=dict(schedule=make_schedule(args.groups), warmup_requests_per_arm=128,
            warmup_concurrency=1, measured_requests_per_arm=128*args.repeats,
            measured_query_order=[q['body']['query_id'] for q in tasks]*args.repeats,
            sql_port=args.port, http_port=args.http_port, oracle_checkpoint=point,
            unchanged_http_client=True, unchanged_search_sql=True, unchanged_five_session_sets=True,
            checkpoint_token_in_timed_requests=False, global_cache_or_statistics_reset=False),
        limitations=[
            'Read-only diagnostic startup replaces destructive preflight; official capability certification remains false.',
            'Only local search/stats/capabilities are allowed by the wrapper; original authenticated HTTP handler and search path are unchanged.',
            'No mock or business writes run; this is a static final-update corpus diagnostic, not the official mixed update score.',
            'Each arm is a fresh independently copied process followed by identical sequential warmup. Host/OS/device caches are not made cold.',
            'Fixed cyclic query submission order; concurrent arrival/completion order depends on scheduling.',
            'Finite-batch QPS includes complete official HTTP/connection/session/snapshot/search/audit/rollback path, excluding offline oracle validation.',
            'Server plan counters cover search SQL only, not five SETs, snapshot queries, connection handling or HTTP; wait fields may overlap.',
            'Parameterized SQL_IDs can be shared across queries; no individual query SQL latency is invented for shared groups.',
            'Missing/evicted/replaced plans or incomplete execution counts invalidate SQL attribution while preserving HTTP observations.',
            'Power, thermal state, competing processes and host resource isolation must be controlled externally; no causal claim from ratios alone.',
            'No numerical equivalence or submission threshold is assigned to the user.'
        ], arms=[])
    save(args.output / 'progress.json', state)
    def interrupted(signum, frame):
        raise SystemExit(128 + signum)
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    reference_results, reference_state = {}, {}
    try:
        for arm in state['protocol']['schedule']:
            for path, wanted in frozen.items():
                if file_sha256(path) != wanted:
                    raise ValueError('frozen source/data/AP changed: ' + path)
            if any(file_sha256(path) != hashes[k] for k, path in binaries.items()):
                raise ValueError('binary changed between arms')
            print('START', arm['label'], flush=True)
            state['current_arm'] = arm['label']
            save(args.output / 'progress.json', state)
            result = run_arm(args, arm, api, binaries, hashes, source_inventory, reference_results, reference_state)
            state['arms'].append(result)
            state['comparison'] = compare_arms(state['arms'])
            save(args.output / 'progress.json', state)
            save(args.output / 'cross-arm-result-hashes.json', reference_results)
            print('DONE', arm['label'], 'QPS', result['http']['finite_batch_qps'],
                  'SQL coverage', result['server_plan_statistics']['aggregate_execution_coverage'],
                  'SQL valid', result['server_plan_statistics']['valid'], flush=True)
        if any(file_sha256(path) != wanted for path, wanted in frozen.items()):
            raise ValueError('frozen source/data/AP changed during final arm')
        state.update(status='complete', finished_at=datetime.now(timezone.utc).isoformat(),
                     all_sql_attribution_valid=all(a['server_plan_statistics']['valid'] for a in state['arms']))
        state.pop('current_arm', None)
        save(args.output / 'summary.json', state)
        save(args.output / 'progress.json', state)
    except BaseException as exc:
        state.update(status='failed', failure=dict(type=type(exc).__name__, message=str(exc)))
        save(args.output / 'progress.json', state)
        raise


if __name__ == '__main__':
    main()
