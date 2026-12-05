"""Collect completed runtime/session diagnostics without converting them to a contest score."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import statistics


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('input','repo','mirror','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    benchmark=Path('tests/performance/multimodal_search')
    official_commit='c41d1c5005ab8df538765e1a5e477191ddf089e2'
    report=dict(local_only=True,online_submissions_used=0,
        generated_at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
        implementation_commit='d333437f7d4bd8af70c1b60a8a05c37447be69dd',
        generator_sha256=digest(Path(__file__)),
        platform_runtime_reported_by_user=dict(python='3.12',pymysql='1.0.2',openssl='unknown',
            source_message_id='01a244cb-1617-7792-acbd-c83c2ade8b9e'),
        official_source_check=dict(upstream='https://github.com/oceanbase/seekdb',
            branch='2026-competition-final',remote_head_verified=official_commit,
            verification='Anonymous git ls-remote during this turn; normalized workspace files compared with git show at this commit.'),
        artifacts={},runtime_arms={},runtime_summary={},dependency_sources={})
    for name in ('database_adapter.py','benchmark/throughput.py','benchmark/lib/adapter.py','data/searches.jsonl','data/manifest.json'):
        left=(args.repo/benchmark/name).read_bytes().replace(b'\r\n',b'\n')
        right=(args.mirror/benchmark/name).read_bytes().replace(b'\r\n',b'\n')
        assert left==right,name
        report['official_source_check'][name]=hashlib.sha256(left).hexdigest()
    searches=[json.loads(line) for line in (args.repo/benchmark/'data/searches.jsonl').read_text().splitlines()]
    report['official_source_check']['requests']=len(searches)
    report['official_source_check']['requests_with_checkpoint_token']=sum('checkpoint_token' in x['body'] for x in searches)
    def artifact(name,path):
        report['artifacts'][name]=dict(path=str(path),bytes=path.stat().st_size,sha256=digest(path))
    for suffix,version in (('124','1.2.4'),('102','1.0.2')):
        folder=args.input/('ap-runtime'+suffix+'-20261205')
        source=folder/'runtime-results.json'
        arm=read(source)
        assert arm['complete'] and len(arm['cases'])==9
        assert arm['environment']['pymysql']==version
        assert arm['source_sha256']==digest(args.repo/'tests/performance/runtime_alignment_probe.py')
        assert all(c['plan_count_ok'] and c['queries']==1000 for c in arm['cases'])
        artifact('runtime_'+version,source)
        arm['python_profiles']={mode:(folder/(mode+'-python.txt')).read_text() for mode in ('direct_fresh','http')}
        report['runtime_arms'][version]=arm
        source_path=Path(arm['environment']['pymysql_source']).parent/'connections.py'
        source_lines=source_path.read_text().splitlines()
        indexes=set()
        for index,line in enumerate(source_lines):
            if 'if ssl:' in line or 'elif SSL_ENABLED' in line:
                indexes.update(range(max(0,index-2),min(len(source_lines),index+10)))
        report['dependency_sources'][version]=dict(path=str(source_path),sha256=digest(source_path),
            context=[dict(line=index+1,text=source_lines[index]) for index in sorted(indexes)])
        summary={}
        for mode in ('http','direct_fresh','direct_reuse'):
            cases=[c for c in arm['cases'] if c['mode']==mode]
            summary[mode]=dict(rounds=len(cases),requests=sum(c['queries'] for c in cases),
                median_run_mean_ms={key:statistics.median(c['metrics'][key]['mean'] for c in cases)
                                    for key in cases[0]['metrics']},
                finite_batch_qps_values=[c['finite_batch_qps'] for c in cases],
                median_finite_batch_qps=statistics.median(c['finite_batch_qps'] for c in cases),
                median_server_sql_ms=statistics.median(c['server_sql_elapsed_ms'] for c in cases),
                server_sql_share_percent_values=[100*c['server_sql_elapsed_ms']/c['metrics']['request_ms']['mean'] for c in cases],
                minimum_recall=min(c['minimum_recall'] for c in cases),minimum_ndcg=min(c['minimum_ndcg'] for c in cases))
            for c in cases:
                artifact('requests_'+version+'_'+mode+'_'+str(c['repeat']),folder/(mode+'-'+str(c['repeat'])+'-requests.jsonl'))
        report['runtime_summary'][version]=summary
    old,new=(report['runtime_arms'][v] for v in ('1.2.4','1.0.2'))
    for key in ('binary_sha256','source_sha256','official_source_sha256'):
        assert old[key]==new[key],key
    for key in ('python','openssl','affinity'):
        assert old['environment'][key]==new['environment'][key],key
    session_path=args.input/'ap-session-check-v124/session-timing.json'
    session=read(session_path)
    assert session['complete'] and session['source_sha256']==digest(args.repo/'tests/performance/session_timing_probe.py')
    assert session['validation']['incomplete_plan_batches']==0
    artifact('session_timing',session_path)
    report['first_repeat_session_check']={key:session[key] for key in ('environment','source_sha256','binary_sha256',
        'controls','limitations','summary','validation','local_socket_type','trace_example')}
    report['first_repeat_session_check']['collection_note']='Collected with local PyMySQL 1.2.4. The original per-run limitations predate the user report of platform Python/PyMySQL versions; keep them as historical metadata.'
    report['first_repeat_session_check']['failed_attempt']='An earlier run completed SQL but failed JSON serialization of a datetime in SHOW TRACE. No numeric conclusion is taken from that run; serialization was fixed and the complete run was repeated.'
    official_folder=args.input/'runtime102-official'
    official=read(official_folder/'benchmark/summary.json')
    assert official['performance_passed']
    report['official_full_stack_pymysql102']=official
    report['official_full_stack_runtime']=read(official_folder/'runtime-observation.json')
    report['pymysql102_wheel']=read(args.repo.parents[1]/'tmp/final-performance/pymysql102-wheel.json')
    artifact('official_summary',official_folder/'benchmark/summary.json')
    report['interpretation']=[
        'Official load requests create a fresh DB connection; quality checks carrying checkpoint_token reuse a saved snapshot connection.',
        'The earlier 461 ms connection cost and 1.8 percent main-SQL share are measurements of local PyMySQL 1.2.4, not platform facts.',
        'Changing only the isolated PyMySQL import aligns the user-reported driver version. It is an environment correction, not a submitted kernel optimization.',
        'PyMySQL 1.2.4 constructs a default SSL context without explicit SSL arguments; 1.0.2 only creates it when SSL arguments are supplied. No TLS options were changed by this diagnostic.',
        'For the first/repeat probe at concurrency 32, fresh session B after A repetition is close to repeated A. Plan compilation is approximately 0.04 ms, not the earlier approximately 4 ms difference. Shared cache/arrival/CPU effects are not fully isolated.',
        'The published performance score is static QPS plus update QPS after gates pass; ready P99 is a gate with a public bound of 30000 ms, not an additive scoring term.'
    ]
    report['limitations']=[
        'Python 3.12 minor and PyMySQL 1.0.2 follow the user-reported platform versions; platform Python patch version, OpenSSL, CA bundle and image remain unknown.',
        'All diagnostics use the public 2000-row four-dimensional fixture, warm shared caches and 32 workers. They do not represent hidden platform data or ranking.',
        'The WSL host is shared, with no new CPU/memory quota imposed and no OS cache eviction. Sequential runtime arms and three repeats reduce but do not eliminate environmental drift.',
        'Main-SQL elapsed/request elapsed is not total kernel time and is not a rigorously measured throughput ceiling. Other session SQL, protocol work, queues and overlapping stages remain.',
        'Finite-batch diagnostic QPS includes different windows from official closed-loop duration QPS. Do not compare their absolute values as contest scores.',
        'Only one official full-stack run was performed under the aligned dependency. It validates the environment and gates; it is not a kernel before/after comparison.',
        'No larger data/high-dimensional experiment, readiness five-way split, kernel change or online submission was performed in this turn.'
    ]
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps(dict(output=str(args.output),bytes=args.output.stat().st_size,
        runtime_summary=report['runtime_summary'],official=official),ensure_ascii=False))


if __name__=='__main__':
    main()
