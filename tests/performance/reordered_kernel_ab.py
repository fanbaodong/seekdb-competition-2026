"""Run A B B A A B with the unchanged official stack and PyMySQL 1.0.2."""
import argparse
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
import subprocess
import sys
import time


def save(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def collect(directory):
    read=lambda p:json.loads(p.read_text())
    path=directory/'summary.json'
    result=read(path)
    qualities=[read(p) for p in sorted(directory.rglob('quality.json'))]
    buckets=[b for q in qualities for b in q['buckets'].values()]
    windows=[read(p) for p in sorted(directory.glob('*/window-*/summary.json'))]
    result.update(summary_sha256=digest(path),
        quality=dict(checkpoints=len(qualities),all_passed=all(q['passed'] for q in qualities),
            minimum_recall=min(b['recall'] for b in buckets),minimum_ndcg=min(b['ndcg'] for b in buckets)),
        writes=dict(offered=sum(w['writes_offered'] for w in windows),
            committed=sum(w['commits'] for w in windows),errors=sum(w['write_errors'] for w in windows)),
        query_failures=sum(w['queries']['failures'] for w in windows))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('repo','results','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    here=args.repo/'tests/performance/multimodal_search'
    binaries={'A':args.results/'final/seekdb','B':args.results/'kernel-scalar/seekdb'}
    expected={'A':'818731a1159ad4155fea0c3965f7870b3772551af34c47138c3b1518c33eeeab',
              'B':'c259d68b26a08eed97173dce3f24ac2de7971815949c31e5b2245b2d04c36585'}
    paths=[here/'database_adapter.py',here/'run_throughput_stack.py']
    paths+=sorted((here/'benchmark').rglob('*.py'))+sorted((here/'config').glob('*.json'))
    sources={str(p.relative_to(here)):hashlib.sha256(p.read_bytes().replace(b'\r\n',b'\n')).hexdigest() for p in paths}
    assert sources['database_adapter.py']=='040426cd9162195b2efa2f5ddc56d9b58ca2b77a5a0f5812831bbdb7e3445c9a'
    assert sources['benchmark/throughput.py']=='ebd4870e90bff79f3cb22f3922cc05995ae056e4929c3a32f5efc2028cae9e72'
    manifest=json.loads((here/'data/manifest.json').read_text())
    import pymysql
    assert importlib.metadata.version('pymysql')=='1.0.2'
    assert platform.python_version_tuple()[:2]==('3','12')
    state=dict(local_only=True,online_submissions_used=0,complete=False,order=['A1','B1','B2','A2','A3','B3'],
        reference_commit='d11a56fdf79e27a0f1321fda15ead21b1beae673',
        implementation_commit='c3cedab31f0a6e1f97329819f9f0ebb59a3267c3',
        submission_head='d333437f7d4bd8af70c1b60a8a05c37447be69dd',
        binary_sha256=expected,harness_sha256=digest(Path(__file__)),official_sources=sources,
        manifest_sha256=digest(here/'data/manifest.json'),dataset_checksum=manifest['dataset_checksum'],
        environment=dict(python=platform.python_version(),pymysql=importlib.metadata.version('pymysql'),
            pymysql_source=pymysql.__file__,openssl=ssl.OPENSSL_VERSION,platform=platform.platform(),
            affinity=sorted(os.sched_getaffinity(0)),meminfo=Path('/proc/meminfo').read_text(),
            cpufreq_available=Path('/sys/devices/system/cpu/cpu0/cpufreq').exists()),
        protocol=dict(query_concurrency=32,write_concurrency=16,rows=2000,dimensions=4,
            fixed_ports=[2881,19130,18080],windows_per_scenario=2,window_seconds=10,
            cache='Warm-state protocol: pre-read and hash both binaries and fixed fixtures before every round; independent new instance; unchanged official dataset reset, index-ready wait, warmup, full initial row/version and quality checks before timed load. No global OS cache eviction; identical cache contents are not claimed.',
            power='Windows wrapper attempts a temporary fixed processor policy with boost disabled and records frequency counters. WSL does not expose a hardware frequency-lock interface; policy is not proof of fixed physical clocks.',
            qps_gate='Current six-run block: preserve median gain >=5 percent and min(B)>max(A); gain <=3 percent triggers the user freeze rule, while 3 to 5 percent remains below the submission threshold.',
            latency_gate='Freeze if median gain >=5 percent but either scenario median P99 worsens >5 percent. Also freeze if median gain >=5 percent and both median P99 checks pass but any adjacent AB/BA pair has B QPS below A. Preserve the earlier conservative paired-P99 check separately.',
            quality_gate='All official gates pass; Recall and NDCG remain exactly 1.0; 20/20 update writes; no query or write errors.',
            readiness='Report maximum ready P99 and margin to public 30000 ms bound; do not treat this metric as an additive score.'),
        rounds=[],started_at=datetime.now(timezone.utc).isoformat())
    save(args.output/'progress.json',state)
    env=dict(os.environ,LD_LIBRARY_PATH=str(args.repo/'deps/3rd/usr/local/oceanbase/deps/devel/lib'))
    env.pop('MM_MOCK_API_KEY',None)
    def interrupted(signum,frame):
        raise SystemExit(128+signum)
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,interrupted)
    try:
        for label in state['order']:
            case=args.output/label
            case.mkdir()
            for port in (2881,19130,18080):
                with socket.socket() as sock:
                    sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                    sock.bind(('127.0.0.1',port))
            for variant,binary in binaries.items():
                assert digest(binary)==expected[variant],variant
            for name,sha in sources.items():
                assert hashlib.sha256((here/name).read_bytes().replace(b'\r\n',b'\n')).hexdigest()==sha,name
            for name,sha in manifest['files'].items():
                assert digest(here/'data'/name)==sha,name
            assert sorted(os.sched_getaffinity(0))==state['environment']['affinity']
            observation=dict(label=label,variant=label[0],started_at=datetime.now(timezone.utc).isoformat(),
                load_average=list(os.getloadavg()),free_disk_bytes=shutil.disk_usage(args.output).free,
                binary_sha256=expected[label[0]],fixed_files_verified=len(sources)+len(manifest['files']))
            save(case/'before.json',observation)
            command=[sys.executable,'-u',str(here/'run_throughput_stack.py'),'--binary',str(binaries[label[0]]),
                     '--base-dir',str(case/'instance')]
            print('START',label,observation['started_at'],flush=True)
            state['current_case']=label
            save(args.output/'progress.json',state)
            lines=[]
            with (case/'stack.log').open('w') as log:
                child=subprocess.Popen(command,cwd=args.repo,env=env,stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,text=True,start_new_session=True)
                try:
                    for line in child.stdout:
                        lines.append(line)
                        log.write(line);log.flush()
                        print(label,line.rstrip(),flush=True)
                    code=child.wait(timeout=60)
                finally:
                    if child.poll() is None:
                        child.send_signal(signal.SIGTERM)
                        child.wait(timeout=60)
            match=re.search(r'Logs and results: (.+)',''.join(lines))
            if match:
                captured=Path(match[1]).resolve()
                assert captured.parent==Path('/tmp') and captured.name.startswith('mm-stack-')
                shutil.copytree(captured,case/'captured')
            assert code==0,(label,code)
            result=collect(case/'captured/benchmark')
            observation.update(finished_at=datetime.now(timezone.utc).isoformat(),result=result)
            state['rounds'].append(observation)
            save(args.output/'progress.json',state)
            assert result['performance_passed'] and result['quality']['all_passed']
            assert result['quality']['checkpoints']==6
            assert result['quality']['minimum_recall']==1.0 and result['quality']['minimum_ndcg']==1.0
            assert result['writes']==dict(offered=20,committed=20,errors=0)
            assert result['query_failures']==0
            print('DONE',label,'sum_qps',result['score'],'ready_p99_ms',result['scenarios']['update']['ready_p99_ms'],flush=True)
        state['complete']=True
        state['finished_at']=datetime.now(timezone.utc).isoformat()
        state.pop('current_case',None)
        save(args.output/'progress.json',state)
    except BaseException as exc:
        state['failure']=dict(type=type(exc).__name__,message=str(exc),at=datetime.now(timezone.utc).isoformat())
        save(args.output/'progress.json',state)
        raise


if __name__=='__main__':
    main()
