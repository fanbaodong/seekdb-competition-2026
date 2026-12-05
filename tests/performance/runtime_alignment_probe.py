"""Measure the same unchanged adapter/SQL paths under an isolated PyMySQL version."""
import argparse
import concurrent.futures
from contextlib import ExitStack
import cProfile
import hashlib
import importlib.metadata
import itertools
import json
import os
from pathlib import Path
import platform
import pstats
import ssl
import sys
import threading
import time

from bottleneck_probe import summary,save


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('repo','config','output','binary'):
        parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    here=args.repo/'tests/performance/multimodal_search'
    sys.path[:0]=[str(here),str(here/'benchmark')]
    import pymysql
    from database_adapter import DatabaseAdapter
    from lib.adapter import Adapter
    from lib.oracle import read_jsonl,assess
    config=json.loads(args.config.read_text())
    data=Path(config['dataset'])
    manifest=json.loads((data/'manifest.json').read_text())
    quality=json.loads((data/'quality.json').read_text())
    tasks=list(read_jsonl(data/'searches.jsonl'))
    truth={x['query_id']:x for x in read_jsonl(data/'initial-truth.jsonl')}
    client=Adapter(here/'config/adapter.local.json')
    result=dict(local_only=True,online_submissions_used=0,fixture_rows=2000,dimension=4,
        source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        environment=dict(python=platform.python_version(),pymysql=importlib.metadata.version('pymysql'),
            pymysql_source=pymysql.__file__,openssl=ssl.OPENSSL_VERSION,affinity=sorted(os.sched_getaffinity(0))),
        cases=[],controls='Only the isolated PyMySQL import path differs between runtime arms; no TLS options, official source, data, budgets or kernel binary changed.',
        limitations=['Finite-batch diagnostic QPS is not the official static-plus-update score.',
                     'Other platform dependencies such as OpenSSL/CA bundle remain unconfirmed.',
                     'Direct contrasts omit HTTP and file audit. Timing validation runs outside request latency.'])
    result['official_source_sha256']={name:hashlib.sha256((here/name).read_bytes().replace(b'\r\n',b'\n')).hexdigest()
        for name in ('database_adapter.py','benchmark/lib/adapter.py','benchmark/throughput.py')}
    with args.binary.open('rb') as stream:
        result['binary_sha256']=hashlib.file_digest(stream,'sha256').hexdigest()
    assert result['binary_sha256']=='c259d68b26a08eed97173dce3f24ac2de7971815949c31e5b2245b2d04c36585'
    for name,expected in manifest['files'].items():
        assert hashlib.sha256((data/name).read_bytes()).hexdigest()==expected
    answer=client.call('reset',dict(dataset_checksum=manifest['dataset_checksum'],
        model_version=quality['model_version'],mock_url=config['mock_url'],scenario='static',round=0),'admin',timeout=610)
    assert answer['status']=='READY'
    with ExitStack() as stack:
        direct=DatabaseAdapter(dict(config,evidence=str(args.output/'direct-evidence')),diagnostics_only=True)
        stack.callback(direct.lockfile.close)
        monitor=stack.enter_context(direct.connection())
        rows=direct.sql(monitor,'SELECT tenant_id,doc_id,content_version FROM docs')
        assert len(rows)==2000
        versions={(r['tenant_id'],r['doc_id']):r['content_version'] for r in rows}
        def validate(response,task):
            expected=dict(truth[task['body']['query_id']],snapshot_id=response['snapshot_id'])
            expected['legal_versions']={str(k[1]):versions[tuple(k)] for k in expected['legal']}
            checked=assess(expected,response,False)
            assert not checked['problems'],checked
            assert checked['recall'] is None or checked['recall']>=quality['recall_min'],checked
            assert checked['ndcg'] is None or checked['ndcg']>=quality['ndcg_min'],checked
            return checked
        def request(mode,task,conn=None):
            begin=time.perf_counter()
            metrics={}
            if mode=='http':
                response=client.call('search',task['body'],task['identity'])
            else:
                statement,params=direct.search_sql(task['body'],task['identity'])
                manager=None
                if conn is None:
                    start=time.perf_counter()
                    manager=direct.connection()
                    conn=manager.__enter__()
                    metrics['connection_and_session_ms']=(time.perf_counter()-start)*1000
                try:
                    direct.snapshot(conn)
                    start=time.perf_counter()
                    rows=direct.sql(conn,statement,params)
                    metrics['sql_roundtrip_ms']=(time.perf_counter()-start)*1000
                    conn.rollback()
                finally:
                    if manager:
                        manager.__exit__(None,None,None)
                assert all(r['legal']==1 for r in rows)
                keys=('tenant_id','doc_id','content_version')
                response=dict(query_id=task['body']['query_id'],snapshot_id='runtime-static',model_version=quality['model_version'],
                    hits=[{k:r[k] for k in keys} for r in rows if r['is_hit']],
                    candidates=[{k:r[k] for k in keys} for r in rows],rerank_inputs=[])
            metrics['request_ms']=(time.perf_counter()-begin)*1000
            checked=validate(response,task)
            return dict(**metrics,recall=checked['recall'],ndcg=checked['ndcg'])
        for task in tasks:
            request('http',task)
        fields=('EXECUTIONS','ELAPSED_TIME','CPU_TIME')
        def stats():
            return {str(r['PLAN_ID']):r for r in direct.sql(monitor,'SELECT PLAN_ID,'+','.join(fields)+
                " FROM oceanbase.V$OB_PLAN_CACHE_PLAN_STAT WHERE QUERY_SQL LIKE 'WITH route\\_0 AS%%'")}
        for repeat,modes in enumerate((('http','direct_fresh','direct_reuse'),
            ('direct_reuse','direct_fresh','http'),('direct_fresh','http','direct_reuse'))):
            for mode in modes:
                before=stats()
                records=[]
                lock=threading.Lock()
                barrier=threading.Barrier(33)
                indices=itertools.count()
                def worker():
                    with ExitStack() as local:
                        conn=local.enter_context(direct.connection()) if mode=='direct_reuse' else None
                        barrier.wait(timeout=30)
                        while True:
                            index=next(indices)
                            if index>=1000:
                                break
                            row=request(mode,tasks[index%len(tasks)],conn)
                            with lock:
                                records.append(dict(index=index,**row))
                with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
                    futures=[pool.submit(worker) for _ in range(32)]
                    barrier.wait(timeout=30)
                    begin=time.perf_counter()
                    for future in futures:
                        future.result()
                    elapsed=time.perf_counter()-begin
                after=stats()
                for _ in range(20):
                    if sum(r['EXECUTIONS']-before.get(pid,{}).get('EXECUTIONS',0) for pid,r in after.items())==1000:
                        break
                    time.sleep(.005)
                    after=stats()
                totals={field:sum(r[field]-before.get(pid,{}).get(field,0) for pid,r in after.items()) for field in fields}
                assert len(records)==1000
                result['cases'].append(dict(mode=mode,repeat=repeat+1,queries=len(records),concurrency=32,
                    finite_batch_qps=1000/elapsed,
                    metrics={key:summary([r[key] for r in records]) for key in records[0] if key.endswith('_ms')},
                    plan_count_ok=totals['EXECUTIONS']==1000 and not(set(before)-set(after)),
                    plan_totals=totals,server_sql_elapsed_ms=totals['ELAPSED_TIME']/1000/1000,
                    minimum_recall=min(r['recall'] for r in records if r['recall'] is not None),
                    minimum_ndcg=min(r['ndcg'] for r in records if r['ndcg'] is not None)))
                name=mode+'-'+str(repeat+1)
                (args.output/(name+'-requests.jsonl')).write_text(''.join(json.dumps(r)+'\n' for r in sorted(records,key=lambda x:x['index'])))
                save(args.output/'runtime-results.json',result)
                print(name,json.dumps(result['cases'][-1]),flush=True)
        for mode in ('direct_fresh','http'):
            profiler=cProfile.Profile()
            profiler.enable()
            for index in range(30):
                request(mode,tasks[index%len(tasks)])
            profiler.disable()
            with (args.output/(mode+'-python.txt')).open('w') as stream:
                pstats.Stats(profiler,stream=stream).sort_stats('cumulative').print_stats(40)
        result['complete']=True
        save(args.output/'runtime-results.json',result)


if __name__=='__main__':
    main()
