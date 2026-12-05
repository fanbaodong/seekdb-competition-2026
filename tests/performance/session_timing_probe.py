"""Compare first/repeated searches after all connection setup has completed.

Uses the official SQL/session implementation and an existing owned static fixture.
No adapter/kernel changes or formal submissions. Never modifies the business rows.
"""
import argparse
import concurrent.futures
from contextlib import ExitStack
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import signal
import socket
import ssl
import statistics
import subprocess
import sys
import threading
import time


def save(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False,default=str)+'\n',
                    encoding='utf-8',newline='\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',type=Path,required=True)
    parser.add_argument('--binary',type=Path,required=True)
    parser.add_argument('--base-dir',type=Path,required=True)
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    here=args.repo/'tests/performance/multimodal_search'
    sys.path[:0]=[str(here),str(here/'benchmark')]
    import pymysql
    from database_adapter import DatabaseAdapter
    from run_throughput_stack import ready,stop
    from lib.oracle import read_jsonl,assess
    args.output.mkdir(parents=True,exist_ok=False)
    config=json.loads(args.config.read_text(encoding='utf-8'))
    config['evidence']=str(args.output/'evidence')
    data=Path(config['dataset'])
    searches=list(read_jsonl(data/'searches.jsonl'))
    truths={r['query_id']:r for r in read_jsonl(data/'initial-truth.jsonl')}
    quality=json.loads((data/'quality.json').read_text())
    os.environ[config['dsn_env']]=json.dumps(dict(host='127.0.0.1',port=2881,user='root'))
    env=dict(os.environ,LD_LIBRARY_PATH=str(args.repo/'deps/3rd/usr/local/oceanbase/deps/devel/lib'))
    result=dict(local_only=True,online_submissions_used=0,kernel_commit='d333437f7d4bd8af70c1b60a8a05c37447be69dd',
        phases=['a_first','a_repeat','b_first','b_repeat'],concurrency_levels=[1,32],repetitions=3,
        source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        environment=dict(python=sys.version,pymysql=importlib.metadata.version('pymysql'),
            openssl=ssl.OPENSSL_VERSION,affinity=sorted(os.sched_getaffinity(0))),
        controls=['Same 128 queries, 2000 rows, four dimensions, official SQL and RR snapshot.',
                  'Warm shared query plans before collecting samples.',
                  'For each query, open sessions A and B before the timing window.',
                  'Run A first, A repeat, B first, B repeat without creating SSL contexts between those phases.',
                  'Both sessions use the official five session SET statements; enable SHOW TRACE equally.',
                  'Measure plan-cache ELAPSED_TIME deltas and per-query SHOW TRACE compilation separately.'],
        limitations=['A first/repeat difference can include shared data-cache locality, not just session-local metadata.',
                     'Native plan elapsed includes server queue/processing; SHOW TRACE begins inside query processing.',
                     'Trace overhead is present equally; this is a causal diagnostic, not an official QPS result.',
                     'No platform dependency versions or private judge image have been confirmed.'],
        rows=[],batches=[],readiness_retries=[],trace_example=None)
    with args.binary.open('rb') as stream:
        result['binary_sha256']=hashlib.file_digest(stream,'sha256').hexdigest()
    assert result['binary_sha256']=='c259d68b26a08eed97173dce3f24ac2de7971815949c31e5b2245b2d04c36585'
    with ExitStack() as stack:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            sock.bind(('127.0.0.1',2881))
        log=stack.enter_context((args.output/'database.log').open('w'))
        db=subprocess.Popen([str(args.binary),'--nodaemon','--base-dir='+str(args.base_dir),'--port=2881'],
            cwd=args.repo,env=env,stdout=log,stderr=subprocess.STDOUT)
        stack.callback(stop,db)
        def interrupted(signum,frame):
            raise SystemExit(128+signum)
        for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):
            signal.signal(sig,interrupted)
        def available():
            try:
                with pymysql.connect(host='127.0.0.1',port=2881,user='root',connect_timeout=2,read_timeout=2) as conn:
                    with conn.cursor() as cur:
                        cur.execute('SELECT 1')
                        return cur.fetchone()==(1,)
            except pymysql.OperationalError:
                return False
        ready('session diagnostic SQL',available,{'database':db},120)
        direct=DatabaseAdapter(config,diagnostics_only=True)
        stack.callback(direct.lockfile.close)
        monitor=stack.enter_context(direct.connection())
        business=direct.sql(monitor,'SELECT tenant_id,doc_id,content_version FROM docs')
        assert len(business)==2000
        versions={(r['tenant_id'],r['doc_id']):r['content_version'] for r in business}
        def validate(rows,task):
            assert all(r['legal']==1 for r in rows)
            keys=('tenant_id','doc_id','content_version')
            actual=dict(query_id=task['body']['query_id'],snapshot_id='static-diagnostic',model_version=quality['model_version'],
                hits=[{k:r[k] for k in keys} for r in rows if r['is_hit']],
                candidates=[{k:r[k] for k in keys} for r in rows],rerank_inputs=[])
            expected=dict(truths[task['body']['query_id']],snapshot_id='static-diagnostic')
            expected['legal_versions']={str(k[1]):versions[tuple(k)] for k in expected['legal']}
            checked=assess(expected,actual,False)
            assert not checked['problems'],checked
            assert checked['recall'] is None or checked['recall']>=quality['recall_min'],checked
            assert checked['ndcg'] is None or checked['ndcg']>=quality['ndcg_min'],checked
            return checked
        def execute(conn,task,tracing=False):
            statement,params=direct.search_sql(task['body'],task['identity'])
            direct.snapshot(conn)
            start=time.perf_counter()
            rows=direct.sql(conn,statement,params)
            roundtrip=(time.perf_counter()-start)*1000
            traces=direct.sql(conn,'SHOW TRACE') if tracing else []
            conn.rollback()
            trace={name:float(r['ElapseTime'].split()[0]) for name in ('com_query_process','sql_compile','sql_execute')
                for r in traces if r['Operation'].endswith(name)}
            if tracing:
                assert len(trace)==3,traces
                if result['trace_example'] is None:
                    result['trace_example']=traces
            return rows,dict(sql_roundtrip_ms=roundtrip,trace_ms=trace,connection_id=conn.thread_id())
        # Recovered ANN indexes must be visible before any first/repeated comparison.
        deadline=time.monotonic()+60
        while True:
            try:
                for task in searches:
                    rows,_=execute(monitor,task)
                    validate(rows,task)
                break
            except AssertionError as exc:
                if time.monotonic()>deadline:
                    raise
                result['readiness_retries'].append(str(exc)[:300])
                time.sleep(.2)
        fields=('EXECUTIONS','ELAPSED_TIME','CPU_TIME','HIT_COUNT')
        def stats():
            rows=direct.sql(monitor,'SELECT PLAN_ID,SQL_ID,'+','.join(fields)+
                " FROM oceanbase.V$OB_PLAN_CACHE_PLAN_STAT WHERE QUERY_SQL LIKE 'WITH route\\_0 AS%%'")
            return {str(r['PLAN_ID']):r for r in rows}
        result['warmed_plans']=stats()
        for concurrency in (1,32):
            for repeat in range(3):
                for offset in range(0,len(searches),concurrency):
                    tasks=searches[offset:offset+concurrency]
                    with ExitStack() as sessions:
                        a=[sessions.enter_context(direct.connection()) for _ in tasks]
                        b=[sessions.enter_context(direct.connection()) for _ in tasks]
                        for conn in a+b:
                            direct.sql(conn,'SET ob_enable_show_trace=1')
                        # This attribute is observed only; TLS settings are never changed.
                        result['local_socket_type']=type(a[0]._sock).__name__
                        with concurrent.futures.ThreadPoolExecutor(max_workers=len(tasks)) as pool:
                            for phase in result['phases']:
                                connections=a if phase.startswith('a_') else b
                                before=stats()
                                barrier=threading.Barrier(len(tasks))
                                def query(index):
                                    barrier.wait(timeout=20)
                                    return execute(connections[index],tasks[index],tracing=True)
                                futures=[pool.submit(query,index) for index in range(len(tasks))]
                                returns=[future.result() for future in futures]
                                after=stats()
                                for _ in range(20):
                                    count=sum(r['EXECUTIONS']-before.get(pid,{}).get('EXECUTIONS',0) for pid,r in after.items())
                                    if count==len(tasks):
                                        break
                                    time.sleep(.005)
                                    after=stats()
                                totals={field:sum(r[field]-before.get(pid,{}).get(field,0) for pid,r in after.items())
                                        for field in fields}
                                record=dict(concurrency=concurrency,repeat=repeat,offset=offset,phase=phase,
                                    request_count=len(tasks),totals=totals,plan_count_ok=totals['EXECUTIONS']==len(tasks),
                                    disappeared_plan_ids=sorted(set(before)-set(after)))
                                result['batches'].append(record)
                                for index,(rows,timing) in enumerate(returns):
                                    checked=validate(rows,tasks[index])
                                    result['rows'].append(dict(concurrency=concurrency,repeat=repeat,
                                        query_id=tasks[index]['body']['query_id'],phase=phase,**timing,
                                        recall=checked['recall'],ndcg=checked['ndcg']))
                print('completed concurrency',concurrency,'repeat',repeat+1,flush=True)
                save(args.output/'session-timing-progress.json',result)
        result['plans_after']=stats()
    result['summary']={}
    for concurrency in result['concurrency_levels']:
        by_phase={}
        for phase in result['phases']:
            rows=[r for r in result['rows'] if r['concurrency']==concurrency and r['phase']==phase]
            batches=[b for b in result['batches'] if b['concurrency']==concurrency and b['phase']==phase]
            good=all(b['plan_count_ok'] and not b['disappeared_plan_ids'] for b in batches)
            by_phase[phase]=dict(n=len(rows),mean_sql_roundtrip_ms=statistics.fmean(r['sql_roundtrip_ms'] for r in rows),
                median_sql_roundtrip_ms=statistics.median(r['sql_roundtrip_ms'] for r in rows),
                mean_trace_ms={name:statistics.fmean(r['trace_ms'][name] for r in rows)
                               for name in ('com_query_process','sql_compile','sql_execute')},
                plan_count_complete=good,
                plan_elapsed_ms_per_query=sum(b['totals']['ELAPSED_TIME'] for b in batches)/len(rows)/1000 if good else None)
        result['summary'][str(concurrency)]=by_phase
    result['validation']=dict(queries=len(result['rows']),
        minimum_recall=min(r['recall'] for r in result['rows'] if r['recall'] is not None),
        minimum_ndcg=min(r['ndcg'] for r in result['rows'] if r['ndcg'] is not None),
        unique_connections=len({r['connection_id'] for r in result['rows']}),
        incomplete_plan_batches=sum(not b['plan_count_ok'] for b in result['batches']))
    result['complete']=True
    save(args.output/'session-timing.json',result)
    print(json.dumps(dict(summary=result['summary'],validation=result['validation'])),flush=True)


if __name__=='__main__':
    main()
