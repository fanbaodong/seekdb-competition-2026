"""Apply the user's predeclared gates to all six alternating kernel runs."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import socket
import statistics


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def interval(values):
    return dict(values=values,median=statistics.median(values),minimum=min(values),maximum=max(values))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('input','host-evidence','repo','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    run=read(args.input/'progress.json')
    assert run['complete'] and [r['label'] for r in run['rounds']]==run['order']
    assert len(run['rounds'])==6
    assert run['harness_sha256']==digest(args.repo/'tests/performance/alternating_kernel_ab.py')
    power=read(args.host_evidence/'power-state.json')
    assert power['restored'] and power.get('launcher_exit_code')==0,power
    for port in (2881,19130,18080):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            sock.bind(('127.0.0.1',port))
    run['owned_ports_free_after_test']=True
    samples=[json.loads(line) for line in (args.host_evidence/'frequency.jsonl').read_text(encoding='utf-8').splitlines()]
    run['host_power_control']=power
    frequencies=[p['ProcessorFrequency'] for sample in samples for p in sample.get('processors',[]) if p['Name']=='_Total']
    run['host_frequency_summary']=dict(total_samples=len(samples),sampling_errors=sum('sample_error' in s for s in samples),
        counter_mhz=dict(minimum=min(frequencies),median=statistics.median(frequencies),maximum=max(frequencies)),
        observed_power_schemes=sorted({s['active_scheme'] for s in samples if s.get('active_scheme')}),
        observed_battery_states=sorted({b['BatteryStatus'] for s in samples for b in s.get('battery',[])}),
        note='OS-reported counters and power policy observations do not independently verify locked physical clocks.')
    run['host_control_script_sha256']=digest(args.repo/'tests/performance/control_kernel_ab.ps1')
    run['host_evidence_files']={p.name:dict(bytes=p.stat().st_size,sha256=digest(p),path=str(p))
        for p in sorted(args.host_evidence.iterdir()) if p.is_file()}
    for r in run['rounds']:
        r['query_mix']={}
        for scenario in ('static','update'):
            folder=args.input/r['label']/'captured/benchmark'/(scenario+'-1')
            records=[json.loads(line) for path in sorted(folder.glob('window-*/requests.jsonl'))
                for line in path.read_text(encoding='utf-8').splitlines()]
            queries=[q for q in records if q['kind']=='query']
            r['query_mix'][scenario]=dict(total_queries=len(queries),
                bucket_counts=dict(sorted(Counter(q['bucket'] for q in queries).items())),
                note='Fixed official query list and cycling rule; the number completed during each timed window can differ with throughput.')
        begin=datetime.fromisoformat(r['started_at'])
        end=datetime.fromisoformat(r['finished_at'])
        current=[s for s in samples if begin<=datetime.fromisoformat(s['at'])<=end]
        processors=[p for s in current for p in s.get('processors',[])]
        totals=[p for p in processors if p['Name']=='_Total']
        r['host_observations']=dict(samples=len(current),sample_errors=sum('sample_error' in s for s in current),
            processor_frequency_counter_mhz=interval([p['ProcessorFrequency'] for p in totals]) if totals else None,
            total_processor_performance_percent=interval([p['PercentProcessorPerformance'] for p in totals]) if totals else None,
            all_observed_power_schemes_match=all(s['active_scheme']==power['temporary_scheme'] for s in current if s.get('active_scheme')),
            missing_power_scheme_samples=sum(not s.get('active_scheme') for s in current),
            sample_error_messages=[s['sample_error'] for s in current if 'sample_error' in s],
            battery_states=sorted({b['BatteryStatus'] for s in current for b in s.get('battery',[])}))
    variants={}
    for variant in ('A','B'):
        rounds=[r for r in run['rounds'] if r['variant']==variant]
        variants[variant]=dict(labels=[r['label'] for r in rounds],
            qps_sum=interval([r['result']['score'] for r in rounds]),
            static_qps=interval([r['result']['scenarios']['static']['query_qps'] for r in rounds]),
            update_qps=interval([r['result']['scenarios']['update']['query_qps'] for r in rounds]),
            static_p99_ms=interval([r['result']['scenarios']['static']['p99_ms'] for r in rounds]),
            update_p99_ms=interval([r['result']['scenarios']['update']['p99_ms'] for r in rounds]),
            ready_p99_ms=interval([r['result']['scenarios']['update']['ready_p99_ms'] for r in rounds]),
            minimum_recall=min(r['result']['quality']['minimum_recall'] for r in rounds),
            minimum_ndcg=min(r['result']['quality']['minimum_ndcg'] for r in rounds),
            all_official_gates_pass=all(r['result']['performance_passed'] for r in rounds))
    a,b=variants['A'],variants['B']
    pairs=[]
    for index in range(3):
        old,new=run['rounds'][2*index:2*index+2]
        pairs.append(dict(pair=index+1,qps_sum_gain_percent=100*(new['result']['score']/old['result']['score']-1),
            p99_increase_percent={s:100*(new['result']['scenarios'][s]['p99_ms']/old['result']['scenarios'][s]['p99_ms']-1)
                for s in ('static','update')}))
    median_gain=100*(b['qps_sum']['median']/a['qps_sum']['median']-1)
    ranges_overlap=max(a['qps_sum']['minimum'],b['qps_sum']['minimum'])<=min(a['qps_sum']['maximum'],b['qps_sum']['maximum'])
    latency_changes={s:100*(b[s+'_p99_ms']['median']/a[s+'_p99_ms']['median']-1) for s in ('static','update')}
    gates=dict(median_qps_gain_at_least_five_percent=median_gain>=5,
        new_qps_range_strictly_above_old=b['qps_sum']['minimum']>a['qps_sum']['maximum'],
        median_p99_increase_at_most_five_percent=all(v<=5 for v in latency_changes.values()),
        every_paired_p99_increase_at_most_five_percent=all(v<=5 for p in pairs for v in p['p99_increase_percent'].values()),
        all_recall_ndcg_one=all(v['minimum_recall']==1 and v['minimum_ndcg']==1 for v in variants.values()),
        all_official_gates_pass=all(v['all_official_gates_pass'] for v in variants.values()),
        ready_p99_below_public_bound=max(v['ready_p99_ms']['maximum'] for v in variants.values())<30000)
    run.update(variants=variants,paired_comparisons=pairs,median_qps_gain_percent=median_gain,
        observed_qps_ranges_overlap=ranges_overlap,median_p99_increase_percent=latency_changes,
        acceptance_gates=gates,all_numeric_gates_pass=all(gates.values()),
        minimum_ready_margin_factor=30000/max(v['ready_p99_ms']['maximum'] for v in variants.values()),
        report_generated_at=datetime.now(timezone.utc).isoformat(),generator_sha256=digest(Path(__file__)),
        actual_online_submissions=0,
        limitations=[
            'Only three runs per kernel; observed min/max intervals are not confidence intervals or a significance test.',
            'A B A B A B follows the user request. Slow time drift/order effects are not fully eliminated.',
            'Both versions use the same local Python 3.12.3/PyMySQL 1.0.2 and OpenSSL 3.0.13. Platform OpenSSL/image are unconfirmed.',
            'Temporary Windows min/max processor policy and boost control were applied and restored. Frequency counters are observations, not proof of hardware-locked clocks; WSL lacks cpufreq control.',
            'Warm-cache preparation is identical by procedure. OS caches are not flushed and exact cache contents are not guaranteed; shared-host interference remains possible.',
            'QPS is the official static plus update sum. The 117 historical sum and 77 single-scenario value cannot be compared as a performance regression.',
            'The earlier 448/46 ms figures are direct-connection diagnostics, while 511/462 ms are HTTP requests. Their difference does not by itself establish concurrency amortization or critical-path overlap.',
            'The previous main-SQL elapsed values used the same metric. The session experiment weakened a cold-session-plan explanation but did not prove measurement-definition inconsistency.',
            'A 5 percent requirement is the user budget rule. Adjacent leaderboard gaps, not the 0.5 points-per-rank formula alone, determine whether a smaller gain changes rank.',
            'Failure to satisfy the chosen threshold means no demonstrated submission-worthy gain under this protocol; it does not mathematically prove zero performance effect.',
            'No production source, official adapter, data, thresholds or online submission were changed by the A/B experiment.'
        ])
    args.output.write_text(json.dumps(run,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps({k:run[k] for k in ('variants','paired_comparisons','median_qps_gain_percent',
        'observed_qps_ranges_overlap','median_p99_increase_percent','acceptance_gates','minimum_ready_margin_factor')},ensure_ascii=False))


if __name__=='__main__':
    main()
