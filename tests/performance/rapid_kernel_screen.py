#!/usr/bin/env python3
"""Rapid local HTTP kernel comparison; NOT an official competition score.

Reuse the official load loop, complete row verification, quality judge and
visibility audit. Save time by resetting once per binary and parallelizing
checkpoint query transport. The update phase follows the static phase in the
same database, so this screen cannot replace the unchanged official benchmark.
"""
import argparse
import concurrent.futures
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import socket
import ssl
import statistics
import subprocess
import sys
import time
import uuid


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n',
                    encoding='utf-8', newline='\n')


def new_instance(out):
    instance = out/'instance'
    instance.mkdir(exist_ok=False)
    info = instance.stat()
    owner = dict(path=str(instance.resolve(strict=True)), nonce=uuid.uuid4().hex,
                 device=info.st_dev, inode=info.st_ino)
    save(out/'instance-owner.json', owner)
    return owner


def cleanup_instance(out, root, owner, processes, owned_pids, keep=False):
    """Remove only this invocation's stopped, summarized, newly owned instance."""
    instance = out/'instance'
    receipt = dict(deleted=False, path=str(instance), owned_pids=owned_pids)
    if keep:
        receipt['reason'] = 'Explicit --keep-instances'
    else:
        # Resolve and verify the final deletion target before any recursive delete.
        if (out.is_symlink() or instance.is_symlink() or out.parent.resolve() != root.resolve()
                or instance.resolve(strict=True) != out.resolve(strict=True)/'instance'
                or str(instance.resolve(strict=True)) != owner['path']):
            raise ValueError('refusing instance cleanup: ownership/path mismatch')
        if json.loads((out/'instance-owner.json').read_text()) != owner:
            raise ValueError('refusing instance cleanup: ownership marker mismatch')
        info = instance.stat()
        if (info.st_dev, info.st_ino) != (owner['device'], owner['inode']):
            raise ValueError('refusing instance cleanup: directory was replaced')
        summary = out/'summary.json'
        result = json.loads(summary.read_text())
        if not (result.get('diagnostic_passed') or result.get('performance_passed')):
            raise ValueError('refusing instance cleanup: successful summary missing')
        if not processes or not owned_pids or any(p.poll() is None for p in processes):
            raise ValueError('refusing instance cleanup: child process is not stopped')
        # Every spawned process uses its own session. Refuse deletion if any
        # recorded group still exists, even if its original parent has exited.
        if not hasattr(os, 'killpg'):
            raise RuntimeError('instance cleanup requires POSIX process-group verification')
        for pid in owned_pids:
            try:
                os.killpg(pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise ValueError('refusing instance cleanup: owned process group remains live')
        receipt['summary_sha256'] = digest(summary)
        receipt['process_exit_codes'] = [p.returncode for p in processes]
        # The marker and all benchmark evidence live outside this directory.
        shutil.rmtree(instance)
        receipt['deleted'] = True
    save(out/'instance-cleanup.json', receipt)
    return receipt


def official_run(args, binary, out, env, here, stop):
    """Execute the unchanged official driver with all six checkpoints."""
    lines = []
    with ExitStack() as stack:
        log = stack.enter_context((out/'official-stack.log').open('w'))
        process = subprocess.Popen([sys.executable, '-u', '-B', str(here/'run_throughput_stack.py'),
            '--binary', str(binary), '--base-dir', str(out/'instance')],
            cwd=args.repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, start_new_session=True)
        stack.callback(stop, process)
        for line in process.stdout:
            lines.append(line)
            log.write(line)
            log.flush()
            print(line.rstrip(), flush=True)
        code = process.wait()
    output = ''.join(lines)
    match = re.search(r'^Logs and results: (.+)$', output, re.MULTILINE)
    if match is None:
        raise ValueError('official result directory was not reported')
    captured = Path(match[1])
    if captured.is_symlink() or captured.resolve().parent != Path('/tmp') or not captured.name.startswith('mm-stack-'):
        raise ValueError('unexpected official evidence directory')
    shutil.copytree(captured, out/'official-captured', symlinks=True)
    result = json.loads((out/'official-captured/benchmark/summary.json').read_text())
    save(out/'summary.json', result)
    if code != 0 or not result.get('performance_passed'):
        raise ValueError('official benchmark failed; retained instance and evidence')
    qualities = [json.loads(p.read_text()) for p in (out/'official-captured/benchmark').rglob('quality.json')]
    if len(qualities) != 6 or any(not q.get('passed') for q in qualities):
        raise ValueError('six successful official quality checkpoints required')
    if any(b['recall'] != 1.0 or b['ndcg'] != 1.0 for q in qualities for b in q['buckets'].values()):
        raise ValueError('official verification requires Recall/NDCG exactly 1.0')
    owned_pids = [process.pid] + [int(pid) for pid in re.findall(r'^Started \w+ \(PID (\d+)\)$', output, re.MULTILINE)]
    if len(owned_pids) != 5:
        raise ValueError('all four official child process identities required before cleanup')
    return result, [process], owned_pids


def parallel_quality(adapter, point, root, config, out, token, deadline, versions, api):
    queries = list(api.read_jsonl(root/point['queries']))
    truth = list(api.read_jsonl(root/point['truth']))
    if {q['query_id'] for q in queries} != {t['query_id'] for t in truth}:
        raise ValueError('quality query/truth mismatch')

    def request(query):
        body = api.search_body(query)
        protocol_id = uuid.uuid4().hex
        body.update(mode='ann', rerank=False, checkpoint_token=token,
                    query_id=protocol_id, request_id=protocol_id)
        try:
            remaining = deadline-time.monotonic()
            if remaining <= 0:
                raise TimeoutError('quality checkpoint deadline')
            response = api.checked(adapter.call('search', body, query['identity'],
                timeout=min(adapter.timeout, remaining)))
            if response.get('query_id') != protocol_id:
                raise ValueError('query id mismatch')
            response['protocol_query_id'] = protocol_id
            response['query_id'] = query['query_id']
            return response
        except Exception as exc:
            return dict(query_id=query['query_id'], error=type(exc).__name__)

    # No custom opener or SSL/session cache: call the unchanged official client.
    # The official adapter itself serializes the shared checkpoint SQL session.
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
        responses = list(pool.map(request, queries))
    for target in truth:
        target['snapshot_id'] = token
        target['legal_versions'] = {str(k[1]): versions[tuple(k)] for k in target['legal']}
    report = api.judge(truth, responses, config)
    report['checkpoint_deadline_passed'] = time.monotonic() <= deadline
    report['passed'] = report.get('passed', False) and report['checkpoint_deadline_passed']
    out.mkdir()
    (out/'responses.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in responses), encoding='utf-8')
    save(out/'quality.json', report)
    if not report['passed']:
        raise ValueError('quality checkpoint failed')
    if any(b['recall'] != 1.0 or b['ndcg'] != 1.0 for b in report['buckets'].values()):
        raise ValueError('screen requires Recall/NDCG exactly 1.0')
    return report


def exercise(adapter, manifest, data, out, api):
    searches, quality_config = api.validate_plan(data, manifest)
    admin = manifest['admin_identity']
    plans = manifest['scenarios']
    capabilities = api.checked(adapter.call('capabilities', {}, admin))
    required = ('database_ai_columns', 'typed_image_input', 'database_fusion',
                'snapshot_reads', 'ready_includes_indexes', 'full_process_resources',
                'concurrent_visibility_audit')
    if any(capabilities.get(k) is not True for k in required):
        raise ValueError('adapter lacks required capabilities')
    save(out/'capabilities.json', capabilities)
    reset = api.checked(adapter.call('reset', dict(dataset_checksum=manifest['dataset_checksum'],
        scenario='update', round=1, mock_url=manifest['mock_url'],
        model_version=quality_config['model_version']), admin,
        timeout=manifest['build_timeout_seconds']))
    if reset.get('status') != 'READY' or reset.get('dataset_checksum') != manifest['dataset_checksum']:
        raise ValueError('reset did not restore the ready fixture')
    save(out/'reset.json', reset)
    for i in range(plans['static'].get('warmup_queries', 10)):
        task = searches[i % len(searches)]
        body = dict(task['body'], query_id=uuid.uuid4().hex)
        body['request_id'] = body['query_id']
        api.checked(adapter.call('search', body, task['identity']))
    previous, tokens, checks, checkpoint_samples = {}, [], [], []
    timeout = plans['update']['load']['checkpoint_timeout_seconds']

    def checkpoint(point, label):
        began = time.monotonic()
        barrier = api.checked(adapter.call('checkpoint', dict(commit_tokens=tokens,
            label=label, timeout_seconds=timeout), admin, timeout=timeout+1))
        if barrier.get('status') != 'READY' or not barrier.get('snapshot_id'):
            raise ValueError('checkpoint not ready')
        token = barrier['snapshot_id']
        versions = api.verify_rows(adapter, point, data, token, admin, began+timeout, previous)
        quality = parallel_quality(adapter, point, data, quality_config, out/label,
                                   token, began+timeout, versions, api)
        sample = api.checked(adapter.call('stats', {}, admin))
        if sample.get('backlog') != 0:
            raise ValueError('checkpoint backlog did not drain')
        checkpoint_samples.append(sample)
        checks.append(dict(label=label, seconds=time.monotonic()-began, quality=quality))
        save(out/label/'versions.json', [dict(tenant_id=k[0], doc_id=k[1], content_version=v)
                                       for k, v in versions.items()])
        print('CHECKPOINT', label, 'quality=1.0', 'seconds=%.3f' % checks[-1]['seconds'], flush=True)

    checkpoint(plans['static']['checkpoints'][0], 'quality-initial')
    results, all_records = {}, []
    for scenario in ('static', 'update'):
        plan = plans[scenario]
        cfg = dict(plan['load'], admin_identity=admin)
        if cfg['query_concurrency'] != 32 or cfg['write_concurrency'] != 16:
            raise ValueError('expected frozen concurrency 32 queries / 16 writers')
        windows, samples, records = [], [], []
        for index, write_file in enumerate(plan['windows']):
            directory = out/f'{scenario}-window-{index}'
            window, committed, resource = api.run_window(adapter, searches,
                list(api.read_jsonl(data/write_file)), cfg, directory,
                f'rapid-{scenario}-{index}', ranked=True)
            windows.append(window)
            tokens.extend(committed)
            samples.extend(resource)
            records.extend(api.read_jsonl(directory/'requests.jsonl'))
            if window['queries']['failures'] or window['write_errors']:
                raise ValueError('load query or write error')
            if window['commits'] != window['writes_offered']:
                raise ValueError('missing write acknowledgement')
            print('WINDOW', scenario, index, 'qps=%.3f' % window['query_qps'],
                  'p99_ms=', window['queries']['p99_ms'], 'writes=', window['commits'], flush=True)
            # Static has no writes. Its initial and final row/quality audits
            # bracket both windows; update retains every before/after checkpoint.
            if scenario == 'update' or index == len(plan['windows'])-1:
                checkpoint(plan['checkpoints'][index+1], f'quality-{scenario}-{index+1}')
        report = api.gates(windows, samples+checkpoint_samples,
                           [c['quality'] for c in checks], manifest['limits'])
        report['p99_ms'] = api.percentile([r['latency_ms'] for r in records
                                         if r['kind'] == 'query' and 'latency_ms' in r])
        report['ready_p99_ms'] = api.percentile([r['ready_ms'] for r in records if 'ready_ms' in r])
        if scenario == 'update':
            bound = manifest['limits']['ready_p99_max_ms']
            if report['ready_p99_ms'] is None or report['ready_p99_ms'] > bound:
                report['reasons'].append('ready_p99_max_ms')
        report['windows'] = windows
        report['passed'] = not report['reasons']
        results[scenario] = report
        all_records.extend(records)
        if not report['passed']:
            raise ValueError('scenario gates failed: ' + ','.join(report['reasons']))
    audit = api.checked(adapter.call('audit', dict(scenario='update', round=1), admin))
    returned = sum(r['kind'] == 'query' and r['status'] == 'ok' for r in all_records)
    if (audit.get('passed') is not True or audit.get('checked_queries', 0) < max(1, returned)
            or audit.get('violations') != 0 or audit.get('scope') != 'candidates_and_results'
            or audit.get('scenario') != 'update' or audit.get('round') != 1):
        raise ValueError('missing or failed concurrent visibility audit')
    result = dict(local_only=True, official_score=False, diagnostic_passed=True,
        diagnostic_qps_sum=sum(r['query_qps'] for r in results.values()), scenarios=results,
        checkpoints=checks, audit=audit)
    save(out/'summary.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('repo', 'baseline', 'candidate', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--order', nargs='+', choices=('A', 'F'), default=['A', 'F', 'F', 'A'])
    parser.add_argument('--official', action='store_true', help='Run the unchanged official stack with all six quality checkpoints.')
    parser.add_argument('--keep-instances', action='store_true', help='Keep successful database instances instead of reclaiming their space.')
    args = parser.parse_args()
    args.repo = args.repo.resolve(strict=True)
    args.output = args.output.resolve()
    here = args.repo/'tests/performance/multimodal_search'
    sys.path[:0] = [str(here), str(here/'benchmark')]
    import pymysql
    import throughput as api
    from lib.adapter import Adapter
    from run_throughput_stack import ready, stop
    if importlib.metadata.version('pymysql') != '1.0.2':
        raise ValueError('requires pinned PyMySQL 1.0.2')
    if platform.python_version_tuple()[:2] != ('3', '12'):
        raise ValueError('requires Python 3.12')
    args.output.mkdir(parents=True, exist_ok=False)
    config = json.loads((here/'config/database.local.json').read_text())
    data = (here/'config'/config['dataset']).resolve(strict=True)
    manifest = json.loads((data/'manifest.json').read_text())
    api.validate_plan(data, manifest)
    binaries = {'A': args.baseline.resolve(strict=True), 'F': args.candidate.resolve(strict=True)}
    hashes = {k: digest(v) for k, v in binaries.items()}
    frozen = [here/'database_adapter.py', here/'run_throughput_stack.py']
    frozen += sorted((here/'benchmark').rglob('*.py')) + sorted((here/'config').glob('*.json'))
    frozen += [data/'manifest.json'] + [data/name for name in manifest['files']]
    files = {str(p): digest(p) for p in frozen}
    for relative, expected in {
        'database_adapter.py': '040426cd9162195b2efa2f5ddc56d9b58ca2b77a5a0f5812831bbdb7e3445c9a',
        'benchmark/throughput.py': 'ebd4870e90bff79f3cb22f3922cc05995ae056e4929c3a32f5efc2028cae9e72',
    }.items():
        normalized = (here/relative).read_bytes().replace(b'\r\n', b'\n')
        if hashlib.sha256(normalized).hexdigest() != expected:
            raise ValueError('expected unchanged official source: '+relative)
    ap = Path(__file__).resolve().parents[2]/'agent/conversation.json'
    ap_hash = digest(ap)
    labels, counts = [], {'A': 0, 'F': 0}
    for variant in args.order:
        counts[variant] += 1
        labels.append(variant+str(counts[variant]))
    state = dict(local_only=True, official_score=False, online_submissions_used=0,
        complete=False, mode='official' if args.official else 'rapid', order=labels, rounds=[], binary_sha256=hashes, frozen_files_sha256=files,
        ap_sha256=ap_hash, harness_sha256=digest(Path(__file__)),
        environment=dict(python=platform.python_version(), pymysql=importlib.metadata.version('pymysql'),
            openssl=ssl.OPENSSL_VERSION, affinity=sorted(os.sched_getaffinity(0))),
        protocol=dict(query_concurrency=32, write_concurrency=16, windows='unchanged manifest windows and durations',
            resets_per_variant=1, quality_query_concurrency=32, quality_checkpoints=4,
            writes='Both original update write files, 20 writes for the published fixture.',
            limitations=['Diagnostic only, not official score or a submission qualification.',
                'Update follows static without a second reset and therefore has a different cache history.',
                'Quality HTTP transport is parallel; the unchanged adapter serializes checkpoint SQL.',
                'The two static windows have initial/final quality audits, not a quality audit between them.',
                'The script does not change host power or CPU affinity; control and record them externally.',
                'All timed requests retain the unchanged official HTTP/SSL/session model.']),
        started_at=datetime.now(timezone.utc).isoformat())
    if args.official:
        state['protocol'] = dict(driver='Unchanged official run_throughput_stack.py and throughput.py',
            query_concurrency=32, write_concurrency=16, resets_per_variant=2,
            quality_query_concurrency=1, quality_checkpoints=6, writes=20,
            local_only=True, online_submission=False,
            instance_cleanup='Only the fresh owned instance, after successful summary and process-group exit verification.',
            limitations=['Local official-harness results are not a platform submission.',
                         'Host power and CPU affinity must be controlled externally.'])
    save(args.output/'progress.json', state)
    env = dict(os.environ, LD_LIBRARY_PATH=str(args.repo/'deps/3rd/usr/local/oceanbase/deps/devel/lib'))
    env.pop('MM_MOCK_API_KEY', None)
    dsn = dict(host='127.0.0.1', port=2881, user='root')
    env[config['dsn_env']] = json.dumps(dsn)

    def interrupted(signum, frame):
        raise SystemExit(128+signum)

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    try:
        for label in labels:
            assert digest(ap) == ap_hash
            for k, binary in binaries.items():
                assert digest(binary) == hashes[k]
            for path, sha in files.items():
                assert digest(Path(path)) == sha, path
            for port in (2881, 18080, 19130):
                with socket.socket() as sock:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind(('127.0.0.1', port))
            out = args.output/label
            out.mkdir()
            owner = new_instance(out)
            record = dict(label=label, started_at=datetime.now(timezone.utc).isoformat())
            state['current_case'] = label
            save(args.output/'progress.json', state)
            print('START', label, flush=True)
            if args.official:
                record['result'], stopped_processes, owned_pids = official_run(
                    args, binaries[label[0]], out, env, here, stop)
            else:
                with ExitStack() as stack:
                    children = {}

                    def start(name, command):
                        log = stack.enter_context((out/(name+'.log')).open('w'))
                        child = subprocess.Popen([str(x) for x in command], cwd=args.repo, env=env,
                            stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                        stack.callback(stop, child)
                        children[name] = child
                        return child

                    db = start('seekdb', [binaries[label[0]], '--nodaemon', '--base-dir='+str(out/'instance'), '--port=2881'])
                    case_config = dict(config, dataset=str(data), evidence=str(out/'evidence'))
                    server_config = out/'database.json'
                    save(server_config, case_config)
                    env[config['database_pid_env']] = str(db.pid)
                    start('mock', [sys.executable, '-u', '-B', here/'benchmark/mock_ai.py', '--host', '127.0.0.1',
                        '--port', '19130', '--fixture', data/manifest['mock_fixture'], '--dimension', manifest['model_dimension'],
                        '--audit', out/'mock-requests.jsonl'])

                    def sql_ready():
                        try:
                            with pymysql.connect(**dsn, connect_timeout=2, read_timeout=2) as connection:
                                with connection.cursor() as cursor:
                                    cursor.execute('SELECT 1')
                                    return cursor.fetchone() == (1,)
                        except pymysql.OperationalError:
                            return False

                    import urllib.request
                    def mock_ready():
                        with urllib.request.urlopen(config['mock_url']+'/health', timeout=3) as response:
                            return json.load(response)['status'] == 'ok'

                    ready('Mock AI', mock_ready, children, 120)
                    ready('SQL', sql_ready, children, 300)
                    start('adapter', [sys.executable, '-u', '-B', here/'database_adapter.py', '--config', server_config])
                    adapter = Adapter(here/'config/adapter.local.json')
                    ready('adapter', lambda: adapter.call('capabilities', {}, manifest['admin_identity'], timeout=3)
                          .get('database_ai_columns') is True, children, 600)
                    record['result'] = exercise(adapter, manifest, data, out, api)
                stopped_processes = list(children.values())
                owned_pids = [p.pid for p in stopped_processes]
            record['finished_at'] = datetime.now(timezone.utc).isoformat()
            state['rounds'].append(record)
            save(args.output/'progress.json', state)
            record['cleanup'] = cleanup_instance(out, args.output, owner, stopped_processes, owned_pids, args.keep_instances)
            save(args.output/'progress.json', state)
            print('DONE', label, 'qps_sum=', record['result'].get('diagnostic_qps_sum', record['result'].get('score')),
                  'instance_removed=', record['cleanup']['deleted'], flush=True)
        assert digest(ap) == ap_hash
        state['complete'] = True
        state.pop('current_case', None)
        state['finished_at'] = datetime.now(timezone.utc).isoformat()
        state['descriptive_qps_sums'] = {v: dict(values=values, median=statistics.median(values))
            for v in ('A', 'F') if (values := [r['result'].get('diagnostic_qps_sum', r['result'].get('score'))
                for r in state['rounds'] if r['label'].startswith(v)])}
        save(args.output/'progress.json', state)
    except BaseException as exc:
        state['failure'] = dict(type=type(exc).__name__, message=str(exc))
        save(args.output/'progress.json', state)
        raise


if __name__ == '__main__':
    main()
