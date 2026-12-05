"""Local diagnostic contrasts; never changes the official adapter or contest score.

Run against an isolated stack started with the published adapter and Mock AI.
Fresh direct sessions retain the adapter's session settings and RR snapshot.
Reused sessions are an explicit diagnostic counterfactual, not a submission fix.
"""
import argparse
import concurrent.futures
import contextlib
import cProfile
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import platform
import pstats
import statistics
import sys
import threading
import time


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False,
                               default=str)+'\n', encoding='utf-8')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def summary(values):
    values = sorted(values)
    return dict(n=len(values), mean=statistics.fmean(values), median=statistics.median(values),
                p99=values[max(0, math.ceil(len(values)*.99)-1)], minimum=values[0], maximum=values[-1])


def proc_stats(pids):
    result = {}
    for name, pid in pids.items():
        proc = Path('/proc')/str(pid)
        raw = (proc/'stat').read_text().rsplit(')', 1)[1].split()
        io = dict(line.split(':', 1) for line in (proc/'io').read_text().splitlines())
        result[name] = dict(pid=pid, user_ticks=int(raw[11]), system_ticks=int(raw[12]),
            rss_bytes=int(raw[21])*os.sysconf('SC_PAGE_SIZE'),
            io={k:int(v) for k,v in io.items()}, affinity=sorted(os.sched_getaffinity(pid)))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--binary', type=Path, required=True)
    args = parser.parse_args()
    here = args.repo/'tests/performance/multimodal_search'
    sys.path.insert(0, str(here))
    sys.path.insert(0, str(here/'benchmark'))
    import pymysql
    from database_adapter import DatabaseAdapter
    from lib.adapter import Adapter
    from lib.oracle import assess, judge, read_jsonl

    out = args.output
    config = json.loads(args.config.read_text())
    data = Path(config['dataset'])
    manifest = json.loads((data/'manifest.json').read_text())
    quality = json.loads((data/'quality.json').read_text())
    searches = list(read_jsonl(data/'searches.jsonl'))
    truths = {x['query_id']:x for x in read_jsonl(data/'initial-truth.jsonl')}
    assert {t['body']['query_id'] for t in searches} == set(truths)
    assert all(digest(data/name)==expected for name,expected in manifest['files'].items())
    adapter_hash = hashlib.sha256((here/'database_adapter.py').read_bytes().replace(b'\r\n',b'\n')).hexdigest()
    assert adapter_hash == '040426cd9162195b2efa2f5ddc56d9b58ca2b77a5a0f5812831bbdb7e3445c9a'
    client = Adapter(here/'config/adapter.local.json')
    direct_config = dict(config, evidence=str(out/'direct-evidence'))
    direct = DatabaseAdapter(direct_config, diagnostics_only=True)
    pids = json.loads((out/'pids.json').read_text())
    pids['probe'] = os.getpid()
    monitor = pymysql.connect(**direct.dsn)
    stack = contextlib.ExitStack()
    stack.callback(monitor.close)
    stack.callback(direct.lockfile.close)
    results = dict(local_only=True, official_submission=False, online_submissions_used=0,
        code_commit='d333437f7d4bd8af70c1b60a8a05c37447be69dd',
        binary_sha256=digest(args.binary), adapter_sha256_normalized=adapter_hash,
        dataset_sha256=manifest['dataset_checksum'], query_file_sha256=digest(data/'searches.jsonl'),
        fixture_files_verified=len(manifest['files']), unique_queries=len(searches),
        frozen_quality_parameters=quality, seed=None,
        sequence='Deterministic cyclic input order; no RNG. Concurrent completion/arrival order is not guaranteed.',
        environment=dict(python=platform.python_version(), platform=platform.platform(),
            pymysql=pymysql.__version__, clock_ticks=os.sysconf('SC_CLK_TCK'),
            affinity=sorted(os.sched_getaffinity(0)), cgroup=Path('/proc/self/cgroup').read_text(),
            limits=Path('/proc/self/limits').read_text(), image='Native WSL binary; no container image'),
        controls=['Official database_adapter.py and client lib/adapter.py are unchanged.',
                  'Same running DB binary, CPU affinity, default resource limits and ports in every arm.',
                  'Same SQL generator, data, ANN budgets, ACLs, vectors, RR snapshot and rollback.',
                  'All timing arms are static: no business writes or new embeddings during the window.',
                  'Single request vs 1000 uses the same query at concurrency 1; concurrency 32 is a separate contrast.'],
        limitations=['Rebuild-first-pass is query/plan cold only; data loading/index construction and OS page cache may already be warm.',
                     'No global cache eviction, no image/resource isolation from unrelated WSL processes.',
                     'Direct timing includes client/protocol/deserialization and is not server CPU time.',
                     'Direct arms omit HTTP framing and the adapter file audit; their delta is a bundled path contrast, not an exact HTTP time slice.',
                     'Oracle checks run outside request latency but inside finite-batch wall time; finite_batch_qps is diagnostic, not the official ranked QPS.',
                     'The plan-stat elapsed/CPU/wait fields can overlap; do not add them as disjoint time slices.',
                     'Concurrent request latencies sum across workers; they are not the test wall time.',
                     'This public fixture is 2000 rows and 4 dimensions, not the hidden formal workload.',
                     'GV$OB_SQL_AUDIT is absent in this seekdb build. Use plan-stat deltas and separate SHOW TRACE samples.'],
        cases=[], traces=[], profiles=[], resets=[])

    plan_fields = ('EXECUTIONS','ELAPSED_TIME','CPU_TIME','APPLICATION_WAIT_TIME',
                   'CONCURRENCY_WAIT_TIME','USER_IO_WAIT_TIME','DISK_READS','BUFFER_GETS','ROWS_PROCESSED')
    def sql(statement, params=()):
        return direct.sql(monitor, statement, params)
    def plan_stats():
        rows = sql('SELECT PLAN_ID,SQL_ID,'+','.join(plan_fields)+
            " FROM oceanbase.V$OB_PLAN_CACHE_PLAN_STAT WHERE QUERY_SQL LIKE 'WITH route\\_0 AS%%'")
        return {str(r['PLAN_ID']):r for r in rows}
    def plan_delta(before, after, count):
        disappeared = sorted(set(before)-set(after))
        totals = {key:sum(int(row[key])-int(before.get(pid,{}).get(key,0))
                         for pid,row in after.items()) for key in plan_fields}
        return dict(totals=totals, elapsed_ms_per_request=totals['ELAPSED_TIME']/count/1000,
                    cpu_ms_per_request=totals['CPU_TIME']/count/1000,
                    query_count_matches=totals['EXECUTIONS']==count,
                    disappeared_plan_ids=disappeared, before=before, after=after)

    versions = {}
    def reset(label):
        print('Reset', label, flush=True)
        body=dict(dataset_checksum=manifest['dataset_checksum'], model_version=quality['model_version'],
                  mock_url=config['mock_url'], scenario='static', round=0)
        answer=client.call('reset',body,'admin',timeout=manifest['build_timeout_seconds']+10)
        assert answer.get('status')=='READY', answer
        rows=sql('SELECT tenant_id,doc_id,content_version FROM docs')
        assert len(rows)==2000
        versions.clear()
        versions.update({(r['tenant_id'],r['doc_id']):r['content_version'] for r in rows})
        results['resets'].append(dict(label=label, rows=len(rows), ready=True,
                                      preparation_seconds=answer['preparation_seconds']))

    def validate(response, task):
        wanted=dict(truths[task['body']['query_id']])
        wanted['snapshot_id']=response['snapshot_id']
        wanted['legal_versions']={str(k[1]):versions[tuple(k)] for k in wanted['legal']}
        checked=assess(wanted,response,False)
        assert not checked['problems'], checked
        assert checked['recall'] is None or checked['recall']>=quality['recall_min'], checked
        assert checked['ndcg'] is None or checked['ndcg']>=quality['ndcg_min'], checked
        return checked

    def request(mode, task, conn=None):
        timing={}
        started=time.perf_counter()
        if mode=='http':
            response=client.call('search',task['body'],task['identity'])
        else:
            t=time.perf_counter()
            statement,params=direct.search_sql(task['body'],task['identity'])
            timing['sql_build_ms']=(time.perf_counter()-t)*1000
            manager=None
            if conn is None:
                t=time.perf_counter()
                manager=direct.connection()
                conn=manager.__enter__()
                timing['connection_and_session_ms']=(time.perf_counter()-t)*1000
            try:
                t=time.perf_counter()
                direct.snapshot(conn)
                timing['snapshot_ms']=(time.perf_counter()-t)*1000
                t=time.perf_counter()
                rows=direct.sql(conn,statement,params)
                timing['sql_roundtrip_ms']=(time.perf_counter()-t)*1000
                t=time.perf_counter()
                conn.rollback()
                timing['rollback_ms']=(time.perf_counter()-t)*1000
            finally:
                if manager:
                    t=time.perf_counter()
                    manager.__exit__(None,None,None)
                    timing['close_ms']=(time.perf_counter()-t)*1000
            assert all(r['legal']==1 for r in rows), 'Unauthorized/stale SQL candidate'
            response=dict(query_id=task['body']['query_id'], snapshot_id='diagnostic-static-snapshot',
                model_version=quality['model_version'],
                hits=[{k:float(r[k]) if k=='fusion_score' else r[k]
                       for k in ('tenant_id','doc_id','content_version','fusion_score')}
                      for r in rows if r['is_hit']],
                candidates=[{k:r[k] for k in ('tenant_id','doc_id','content_version')} for r in rows],
                rerank_inputs=[])
        timing['request_ms']=(time.perf_counter()-started)*1000
        checked=validate(response,task)
        return timing,checked

    def run_case(label,mode,count,concurrency,mixed=True,profiled=False):
        print('Case',label,mode,count,concurrency,flush=True)
        before=plan_stats()
        resources_before=proc_stats(pids)
        records=[]
        record_lock=threading.Lock()
        indices=itertools.count()
        barrier=threading.Barrier(concurrency+1)
        begin=time.perf_counter()
        def worker():
            with contextlib.ExitStack() as local:
                conn=local.enter_context(direct.connection()) if mode=='direct_reuse' else None
                barrier.wait(timeout=90)
                while True:
                    index=next(indices)
                    if index>=count:
                        break
                    task=searches[index%len(searches)] if mixed else searches[0]
                    timing,checked=request(mode,task,conn)
                    row=dict(index=index,query_id=task['body']['query_id'],bucket=task['bucket'],
                             **timing,recall=checked['recall'],ndcg=checked['ndcg'])
                    with record_lock:
                        records.append(row)
        with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
            jobs=[pool.submit(worker) for _ in range(concurrency)]
            barrier.wait(timeout=90)
            service_start=time.perf_counter()
            for job in jobs:
                job.result()
            service_end=time.perf_counter()
        end=time.perf_counter()
        after=plan_stats()
        resources_after=proc_stats(pids)
        assert len(records)==count
        records.sort(key=lambda r:r['index'])
        (out/(label+'-requests.jsonl')).write_text(''.join(json.dumps(r)+'\n' for r in records))
        metrics={key:summary([r[key] for r in records if key in r])
                 for key in records[0] if key.endswith('_ms')}
        record=dict(label=label,mode=mode,count=count,concurrency=concurrency,mixed_queries=mixed,
            profiling_enabled=profiled, service_wall_seconds=service_end-service_start,
            total_wall_seconds=end-begin, worker_startup_ms=(service_start-begin)*1000,
            finite_batch_qps=count/(service_end-service_start), metrics=metrics,
            quality_checks=count, minimum_recall=min(r['recall'] for r in records if r['recall'] is not None),
            minimum_ndcg=min(r['ndcg'] for r in records if r['ndcg'] is not None),
            plan_statistics=plan_delta(before,after,count), resources_before=resources_before,
            resources_after=resources_after)
        results['cases'].append(record)
        save(out/'measurements.json',results)
        print(json.dumps({k:record[k] for k in ('label','finite_batch_qps','minimum_recall')}),
              'request mean',round(metrics['request_ms']['mean'],3),
              'plan',record['plan_statistics']['totals'],flush=True)

    with stack:
        # Each cold observation follows its own data/index rebuild. This does not flush OS caches.
        for mode in ('http','direct_fresh','direct_reuse'):
            reset(mode+'-cold')
            run_case(mode+'-cold',mode,len(searches),32)
            run_case(mode+'-warm-1',mode,1000,32)
        for repeat,modes in [(2,('direct_reuse','direct_fresh','http')),
                             (3,('direct_fresh','http','direct_reuse'))]:
            for mode in modes:
                run_case(mode+'-warm-'+str(repeat),mode,1000,32)
        for mode in ('http','direct_fresh','direct_reuse'):
            for count in (1,1000):
                run_case(mode+'-fixed-'+str(count),mode,count,1,mixed=False)

        # Trace separately: enabling SHOW TRACE and reading it are never included in QPS arms.
        with direct.connection() as conn:
            direct.sql(conn,'SET ob_enable_show_trace=1')
            for task in searches:
                direct.snapshot(conn)
                statement,params=direct.search_sql(task['body'],task['identity'])
                started=time.perf_counter()
                rows=direct.sql(conn,statement,params)
                elapsed=(time.perf_counter()-started)*1000
                trace=direct.sql(conn,'SHOW TRACE')
                conn.rollback()
                results['traces'].append(dict(query_id=task['body']['query_id'],bucket=task['bucket'],
                    sql_roundtrip_ms=elapsed,rows=len(rows),trace=trace))
        save(out/'measurements.json',results)

        # Python profiling runs in this process, and is explicitly separate from timing arms.
        for mode in ('http','direct_fresh'):
            profiler=cProfile.Profile()
            profiler.enable()
            for index in range(30):
                request(mode,searches[index%len(searches)])
            profiler.disable()
            profiler.dump_stats(str(out/(mode+'-python.prof')))
            with (out/(mode+'-python.txt')).open('w') as stream:
                pstats.Stats(profiler,stream=stream).sort_stats('cumulative').print_stats(40)

        # The independent root perf observer starts before releasing each profile window.
        for mode in ('http','direct_reuse'):
            save(out/'profile-request.json',dict(mode=mode,pids=pids))
            marker=out/(mode+'-profile-go')
            deadline=time.monotonic()+90
            while not marker.exists() and time.monotonic()<deadline:
                time.sleep(.2)
            if not marker.exists():
                results['limitations'].append('No external perf observer for '+mode)
                continue
            run_case(mode+'-profile',mode,4000,32,profiled=True)
            results['profiles'].append(mode)
        results['complete']=True
        save(out/'measurements.json',results)
        assert hashlib.sha256((here/'database_adapter.py').read_bytes().replace(b'\r\n',b'\n')).hexdigest()==adapter_hash
        print('All local diagnostic cases completed',flush=True)


if __name__=='__main__':
    main()
