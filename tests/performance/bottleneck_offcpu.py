"""Observe task-scoped scheduler switches without assuming host/guest PID equality.

Run `stack` as the normal WSL user and `observe` as root against the same output.
This is a separate profiling run; its throughput is not used as a performance score.
"""
import argparse
import concurrent.futures
from contextlib import ExitStack
import hashlib
import itertools
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('role',choices=['stack','observe'])
    parser.add_argument('--repo',type=Path,required=True)
    parser.add_argument('--binary',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--perf',default='/usr/lib/linux-tools/6.8.0-151-generic/perf')
    args=parser.parse_args()
    out=args.output
    if args.role=='observe':
        env=dict(os.environ,DEBUGINFOD_URLS='')
        for mode in ('http','direct_reuse'):
            marker=out/(mode+'-ready.json')
            deadline=time.monotonic()+600
            while not marker.exists():
                if time.monotonic()>deadline:
                    raise TimeoutError(str(marker))
                time.sleep(.2)
            spec=json.loads(marker.read_text())
            pid=spec['database_pid']
            assert str(out/'instance').encode() in Path('/proc',str(pid),'cmdline').read_bytes()
            destination=out/(mode+'.data')
            command=[args.perf,'record','-e','sched:sched_switch','--switch-events','-g',
                '-p',str(pid),'-o',str(destination),'--','sleep','10']
            with (out/(mode+'-record.log')).open('w') as log:
                process=subprocess.Popen(command,env=env,stdout=log,stderr=subprocess.STDOUT)
                time.sleep(.25)
                (out/(mode+'-go')).write_text('per-process context-switch capture armed\n')
                status=process.wait()
            assert status==0,(mode,status)
            with (out/(mode+'-events.txt')).open('w') as stream:
                result=subprocess.run([args.perf,'script','--show-switch-events','-i',str(destination)],
                    env=env,stdout=stream,stderr=subprocess.PIPE,text=True,timeout=45)
            (out/(mode+'-decode.json')).write_text(json.dumps(dict(exit=result.returncode,stderr=result.stderr)))
            assert result.returncode==0,result.stderr
            (out/(mode+'-observed')).write_text('capture and decode completed\n')
            print(mode,'scheduler capture complete',flush=True)
        return

    import pymysql
    here=args.repo/'tests/performance/multimodal_search'
    sys.path[:0]=[str(here),str(here/'benchmark')]
    from run_throughput_stack import ready,stop
    from database_adapter import DatabaseAdapter
    from lib.adapter import Adapter
    from lib.oracle import read_jsonl,assess
    out.mkdir(parents=True,exist_ok=False)
    config=json.loads((here/'config/database.local.json').read_text())
    config['dataset']=str((here/'config'/config['dataset']).resolve())
    config['evidence']=str(out/'evidence')
    (out/'database.json').write_text(json.dumps(config))
    data=Path(config['dataset'])
    manifest=json.loads((data/'manifest.json').read_text())
    quality=json.loads((data/'quality.json').read_text())
    searches=list(read_jsonl(data/'searches.jsonl'))
    truths={r['query_id']:r for r in read_jsonl(data/'initial-truth.jsonl')}
    dsn=dict(host='127.0.0.1',port=2881,user='root')
    os.environ[config['dsn_env']]=json.dumps(dsn)
    env=dict(os.environ,LD_LIBRARY_PATH=str(args.repo/'deps/3rd/usr/local/oceanbase/deps/devel/lib'))
    env.pop('MM_MOCK_API_KEY',None)
    children={}
    def sql_ready():
        try:
            with pymysql.connect(**dsn,connect_timeout=2,read_timeout=2) as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT 1')
                    return cur.fetchone()==(1,)
        except pymysql.OperationalError:
            return False
    def http_json(req):
        with urllib.request.urlopen(req,timeout=3) as response:
            return json.load(response)
    with ExitStack() as stack:
        for port in (2881,19130,18080):
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                sock.bind(('127.0.0.1',port))
        def start(name,cmd):
            log=stack.enter_context((out/(name+'.log')).open('w'))
            process=subprocess.Popen(cmd,cwd=args.repo,env=env,stdout=log,stderr=subprocess.STDOUT)
            stack.callback(stop,process)
            children[name]=process
            return process
        def interrupted(signum,frame):
            raise SystemExit(128+signum)
        for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):
            signal.signal(sig,interrupted)
        db=start('seekdb',[str(args.binary),'--nodaemon','--base-dir='+str(out/'instance'),'--port=2881'])
        env[config['database_pid_env']]=str(db.pid)
        py=[sys.executable,'-u','-B']
        start('mock',py+[str(here/'benchmark/mock_ai.py'),'--host','127.0.0.1','--port','19130',
            '--fixture',str(data/manifest['mock_fixture']),'--dimension','4','--audit',str(out/'mock.jsonl')])
        ready('Mock',lambda:http_json(config['mock_url']+'/health')['status']=='ok',children,120)
        ready('SQL',sql_ready,children,300)
        start('adapter',py+[str(here/'database_adapter.py'),'--config',str(out/'database.json')])
        req=urllib.request.Request('http://127.0.0.1:18080/capabilities',data=b'{}',
            headers={'Authorization':'Bearer '+config['identity_tokens']['admin'],'Content-Type':'application/json'})
        ready('adapter',lambda:http_json(req).get('database_ai_columns') is True,children,600)
        client=Adapter(here/'config/adapter.local.json')
        result=client.call('reset',dict(dataset_checksum=manifest['dataset_checksum'],
            model_version=quality['model_version'],mock_url=config['mock_url'],scenario='static',round=0),
            'admin',timeout=610)
        assert result['status']=='READY'
        direct=DatabaseAdapter(dict(config,evidence=str(out/'direct-evidence')),diagnostics_only=True)
        stack.callback(direct.lockfile.close)
        records=[]
        for mode in ('http','direct_reuse'):
            (out/(mode+'-ready.json')).write_text(json.dumps(dict(database_pid=db.pid,mode=mode)))
            deadline=time.monotonic()+120
            while not (out/(mode+'-go')).exists():
                if time.monotonic()>deadline:
                    raise TimeoutError('No scheduler observer')
                time.sleep(.1)
            end=time.monotonic()+14
            indices=itertools.count()
            lock=threading.Lock()
            mode_records=[]
            def worker():
                with ExitStack() as local:
                    conn=local.enter_context(direct.connection()) if mode=='direct_reuse' else None
                    while time.monotonic()<end:
                        index=next(indices)
                        task=searches[index%len(searches)]
                        if mode=='http':
                            response=client.call('search',task['body'],task['identity'])
                        else:
                            direct.snapshot(conn)
                            statement,params=direct.search_sql(task['body'],task['identity'])
                            rows=direct.sql(conn,statement,params)
                            conn.rollback()
                            assert all(r['legal']==1 for r in rows)
                            keys=('tenant_id','doc_id','content_version')
                            response=dict(query_id=task['body']['query_id'],snapshot_id='static-profile',
                                model_version=quality['model_version'],hits=[{k:r[k] for k in keys} for r in rows if r['is_hit']],
                                candidates=[{k:r[k] for k in keys} for r in rows],rerank_inputs=[])
                        expected=dict(truths[task['body']['query_id']],snapshot_id=response['snapshot_id'])
                        expected['legal_versions']={str(k[1]):1 for k in expected['legal']}
                        checked=assess(expected,response,False)
                        assert not checked['problems'],checked
                        assert checked['recall'] is None or checked['recall']>=quality['recall_min']
                        assert checked['ndcg'] is None or checked['ndcg']>=quality['ndcg_min']
                        with lock:
                            mode_records.append(checked)
            with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
                futures=[pool.submit(worker) for _ in range(32)]
                for future in futures:
                    future.result()
            records.append(dict(mode=mode,queries=len(mode_records),
                minimum_recall=min(r['recall'] for r in mode_records if r['recall'] is not None),
                minimum_ndcg=min(r['ndcg'] for r in mode_records if r['ndcg'] is not None)))
            (out/'workload.json').write_text(json.dumps(dict(records=records,profiling_only=True),indent=2))
            print(mode,records[-1],flush=True)
        deadline=time.monotonic()+60
        while not (out/'direct_reuse-observed').exists():
            if time.monotonic()>deadline:
                raise TimeoutError('Observer did not finish')
            time.sleep(.2)


if __name__=='__main__':
    main()
