"""Summarize actual timing/profile artifacts, retaining incomplete observations."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import re
import statistics


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def cpu_report(path):
    content=path.read_text(encoding='utf-8')
    rows=[]
    for line in content.splitlines():
        match=re.match(r'\s*(\d+\.\d+)%\s+\[.\]\s+(.+?)\s+-\s+-\s*$',line)
        if match:
            rows.append(dict(percent=float(match[1]),symbol=match[2]))
    sample_line=next((line for line in content.splitlines() if line.startswith('# Samples:')),None)
    return dict(sample_header=sample_line,top_symbols=rows[:18],
        rwlock_read_unlock_percent=sum(r['percent'] for r in rows
            if 'pthread_rwlock_rdlock' in r['symbol'] or 'pthread_rwlock_unlock' in r['symbol']))


def scheduler(path):
    """Match target-thread SWITCH OUT/IN by visible TID, not raw host prev_pid."""
    header=re.compile(r'^(.+?)\s+(\d+)\s+\[\d+\]\s+([\d.]+):\s+(.*)$')
    events=[]
    current=None
    lost=0
    def flush():
        if current is None:
            return
        text=current['event']
        if text.startswith('sched:sched_switch:'):
            state=re.search(r'prev_state=(\S+)',text)[1]
            frames=current['frames']
            joined='\n'.join(frames)
            if state.startswith('R'):
                category='runnable_or_preempted'
            elif any(s in joined for s in ('ObPriorityQueue','ObPxPool::run','ObWorker::wait_runnable')):
                category='worker_queue_wait'
            elif 'epoll' in joined:
                category='event_loop_wait'
            elif any(s in joined for s in ('nanosleep','hrtimer_nanosleep')):
                category='timer_sleep'
            elif any(s in joined for s in ('io_schedule','wait_on_page','blk_mq')):
                category='io_wait_stack'
            elif 'futex' in joined:
                category='other_futex_wait'
            else:
                category='other_sleep'
            relevant=[line.strip().split(' (')[0] for line in frames
                if any(s in line for s in ('ObPriorityQueue','ObPxPool','ObWorker','futex','epoll','nanosleep','io_schedule'))]
            events.append((current['time'],len(events),current['tid'],current['comm'],
                           'trace',category,state,relevant[:7]))
        elif text.startswith('PERF_RECORD_SWITCH '):
            direction='out' if re.search(r'\bOUT\b',text) else 'in'
            events.append((current['time'],len(events),current['tid'],current['comm'],direction,None,None,None))
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            if 'PERF_RECORD_LOST' in line:
                lost+=1
            match=header.match(line)
            if match:
                flush()
                current=dict(comm=match[1].strip(),tid=int(match[2]),time=float(match[3]),
                             event=match[4],frames=[])
            elif current is not None and line.startswith('\t'):
                current['frames'].append(line)
        flush()
    events.sort(key=lambda e:(e[0],e[1]))
    traces={}
    outs={}
    categories=collections.defaultdict(lambda:dict(intervals=0,thread_seconds=0.0,example_stack=[]))
    threads=collections.defaultdict(lambda:dict(intervals=0,thread_seconds=0.0))
    matched=0
    missing_start=0
    for stamp,_,tid,comm,kind,category,state,frames in events:
        if kind=='trace':
            traces[tid]=(stamp,category,state,frames)
        elif kind=='out':
            trace=traces.get(tid)
            if not trace or abs(trace[0]-stamp)>.01:
                trace=(stamp,'unclassified_switch',None,[])
            outs[tid]=(stamp,trace)
        elif tid in outs:
            began,trace=outs.pop(tid)
            elapsed=stamp-began
            if elapsed<0:
                continue
            value=categories[trace[1]]
            value['intervals']+=1
            value['thread_seconds']+=elapsed
            if not value['example_stack']:
                value['example_stack']=trace[3]
            threads[comm]['intervals']+=1
            threads[comm]['thread_seconds']+=elapsed
            matched+=1
        else:
            missing_start+=1
    total=sum(v['thread_seconds'] for v in categories.values())
    for value in categories.values():
        value['percent_of_matched_thread_wait']=value['thread_seconds']/total*100 if total else None
    return dict(scheduler_events=sum(e[4]=='trace' for e in events),switch_events=sum(e[4]!='trace' for e in events),
        matched_offcpu_intervals=matched,matched_thread_seconds=total,
        left_censored_or_missing_out=missing_start,right_censored_intervals=len(outs),
        lost_records_observed=lost,categories=dict(sorted(categories.items(),key=lambda x:-x[1]['thread_seconds'])),
        top_thread_names=dict(sorted(threads.items(),key=lambda x:-x[1]['thread_seconds'])[:12]),
        interpretation='Cumulative thread off-CPU time, not request latency. Queue/futex waits include idle workers; scheduler sleep includes run-queue delay. No direct claim of lock contention or disk bottleneck.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--repo',type=Path,required=True)
    parser.add_argument('--mirror',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    root=args.input
    result=read(root/'measurements.json')
    assert result['complete']
    previous=read(args.repo/'tests/performance/results/final-20261205-kernel.json')
    assert result['binary_sha256']==previous['binary_sha256']['kernel']
    hashes=previous['verification']['compiled_source']['unchanged_official_controls']
    verified={}
    for name,expected in hashes.items():
        for folder in (args.repo,args.mirror):
            actual=hashlib.sha256((folder/name).read_bytes().replace(b'\r\n',b'\n')).hexdigest()
            assert actual==expected,(folder,name)
        verified[name]=expected
    result['verified_official_controls']=verified
    result['statistics_configuration']=read(root/'statistics-config.json')
    result['environment']['pymysql']=result['statistics_configuration']['pymysql_distribution_version']
    result['exclusions']=[
        dict(label='direct_fresh-warm-3',scope='aggregate performance contrast',
             reason='A 0.5-second scheduler-capability check overlapped this run. Retain raw results; omit from the headline warm summary.'),
        dict(label='direct_reuse-cold',scope='server-time attribution',
             reason='Only 97 of 128 queries appeared in plan-cache statistics. Returned-result validation passed; do not use incomplete elapsed totals as a share.'),
        dict(label='direct_reuse-profile',scope='server-time attribution',
             reason='Only 3968 of 4000 queries appeared in plan-cache statistics. All profiled runs are already excluded from performance contrasts.'),
        dict(label='initial offcpu profiles',scope='all waiting conclusions',
             reason='Zero samples due to visible-namespace PID filters applied to host-PID trace fields. Corrected with per-process --switch-events capture; no zero-wait claim.')]
    result['metric_definitions']={
        'plan_elapsed':'src/sql/monitor/ob_exec_stat.h:276: executor_end_ts - receive_ts. Search SQL only; includes server queue/processing, not all login/session statements.',
        'plan_cpu':'src/sql/engine/ob_physical_plan.cpp:357: elapsed minus recorded wait and server queue. Not an OS CPU-clock measurement.',
        'wait_counters':'Zero database wait counters alone do not prove no waits. Scheduler capture is independent; its thread sums cannot be added to request wall time.',
        'fraction':'Ratio of search-plan elapsed total/request_count to mean request latency, within each run. Not the entire database share or a formal QPS speedup bound.',
        'readiness':'Official throughput.py measures from write response receipt through the wait_ready HTTP response. Includes client, connection, polling, Mock AI/task scheduling, index readiness; not a pure kernel metric.'}
    aggregates={}
    for mode in ('http','direct_fresh','direct_reuse'):
        cases=[c for c in result['cases'] if c['mode']==mode and '-warm-' in c['label']
               and c['label']!='direct_fresh-warm-3']
        assert all(c['plan_statistics']['query_count_matches'] and not c['plan_statistics']['disappeared_plan_ids'] for c in cases)
        values={key:[c['metrics'][key]['mean'] for c in cases] for key in cases[0]['metrics']}
        aggregates[mode]=dict(runs=[c['label'] for c in cases],
            mean_latency_ms_values=values['request_ms'],
            median_of_run_mean_ms={key:statistics.median(v) for key,v in values.items()},
            median_finite_batch_qps=statistics.median(c['finite_batch_qps'] for c in cases),
            server_sql_elapsed_ms_values=[c['plan_statistics']['elapsed_ms_per_request'] for c in cases],
            median_server_sql_elapsed_ms=statistics.median(c['plan_statistics']['elapsed_ms_per_request'] for c in cases),
            search_sql_share_percent_values=[100*c['plan_statistics']['elapsed_ms_per_request']/c['metrics']['request_ms']['mean'] for c in cases])
    result['warm_summary']=aggregates
    result['cpu_profiles']={mode:{name:cpu_report(root/(mode+'-perf')/(name+'.txt'))
        for name in ('seekdb','adapter','probe')} for mode in ('http','direct_reuse')}
    result['python_profiles']={mode:(root/(mode+'-python.txt')).read_text(encoding='utf-8') for mode in ('http','direct_fresh')}
    result['scheduler_capability']=read(root/'scheduler-capability.json')
    result['scheduler_profiles']={mode:scheduler(root/'offcpu-corrected'/(mode+'-events.txt'))
                                 for mode in ('http','direct_reuse')}
    assert all(x['matched_offcpu_intervals']>0 for x in result['scheduler_profiles'].values())
    result['scheduler_workload']=read(root/'offcpu-corrected/workload.json')
    result['recording_notes']=[
        'Initial CPU captures decoded successfully after disabling DEBUGINFOD_URLS for offline symbol reporting; this changed decoding only.',
        'Initial scheduler PID-filter captures are invalid. Corrected per-process events preserve namespace-translated TIDs and match SWITCH OUT/IN.',
        'Corrected scheduler output is sorted by timestamp before pairing; recording warned about a small number of out-of-order events.',
        'The corrected scheduler workload is a separate static-data profiling run, not part of the unprofiled latency/QPS comparison.',
        'The initial direct_reuse CPU capture includes creation of one SQL session per worker before the barrier. Its SSL samples are startup overhead, not evidence of per-request SSL work during reused-session steady state.',
        'Finite-batch thread-pool barrier release and result validation add harness overhead; no exact additive client/adapter/server/wait decomposition is claimed.']
    result['request_validation']=dict(timing_cases=sum(c['count'] for c in result['cases']),
        unprofiled_cases=sum(c['count'] for c in result['cases'] if not c['profiling_enabled']),
        warm_cases=sum(c['count'] for c in result['cases'] if '-warm-' in c['label']),
        corrected_scheduler_queries=sum(c['queries'] for c in result['scheduler_workload']['records']),
        all_timing_minimum_recall=min(c['minimum_recall'] for c in result['cases']),
        all_timing_minimum_ndcg=min(c['minimum_ndcg'] for c in result['cases']))
    result['artifact_sha256']={str(p.relative_to(root)):digest(p) for p in root.rglob('*')
        if p.is_file() and (p.name.endswith('-requests.jsonl') or p.name in ('measurements.json','http-events.txt','direct_reuse-events.txt','workload.json'))
        and 'instance' not in p.parts and 'evidence' not in p.parts}
    result['diagnostic_source_sha256']={name:digest(args.repo/'tests/performance'/name)
        for name in ('bottleneck_probe.py','bottleneck_offcpu.py','summarize_bottleneck.py')}
    result['agent_interpretation']=[
        'Current public-fixture fixed-adapter HTTP requests spend about 1.7-1.9 percent of mean latency in the main search SQL. This supports investigating connection/client overhead before more JSON micro-optimization.',
        'The direct fresh-session connection/session block consumes about 97 percent of mean request latency under concurrency 32; separate cProfile shows repeated SSL default-certificate initialization.',
        'Connection reuse is a diagnostic counterfactual. The fixed organizer adapter is unchanged, and no reuse gain is claimed for formal submission.',
        'This evidence is specific to 2000 rows and 4-dimensional vectors. It does not rule out a kernel bottleneck on larger/high-dimensional data.',
        'No independent user interpretation or next-step decision has yet been received for these results.']
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps(dict(output=str(args.output),bytes=args.output.stat().st_size,
        requests=result['request_validation'],warm_summary=aggregates,
        scheduler={mode:{k:v for k,v in report.items() if k not in ('categories','top_thread_names')}
                   for mode,report in result['scheduler_profiles'].items()}),ensure_ascii=True))


if __name__=='__main__':
    main()
