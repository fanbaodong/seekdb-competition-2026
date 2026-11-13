"""Local reconstruction of 新赛题.md 3.3; never an official score predictor.

Separate write/query containers and volumes. Each three-seed baseline metric is
frozen at its median; candidate per-seed T/B/M ratios use the stated smoothing
and weights. Docker Desktop io.stat is a LOCAL all-device proxy, not the absent
official dedicated-device counter. No resource counter is replaced with zero.
"""
import argparse
import hashlib
import json
import math
import statistics
import subprocess
import time
from pathlib import Path

import numpy as np
from benchmark_protocol import Database, encode, workload


def io_bytes(metrics):
    assert 'memory_peak_bytes' in metrics and metrics['io_stat'].strip(), 'missing resource counters'
    total=0
    for line in metrics['io_stat'].splitlines():
        fields=dict(item.split('=') for item in line.split()[1:])
        assert 'rbytes' in fields and 'wbytes' in fields
        total+=int(fields['rbytes'])+int(fields['wbytes'])
    events=dict(line.split() for line in metrics['memory_events'].splitlines())
    assert 'oom' in events and 'oom_kill' in events, 'missing OOM counters'
    assert int(events['oom'])==0 and int(events['oom_kill'])==0
    assert math.isfinite(metrics['memory_peak_bytes']) and metrics['memory_peak_bytes']>0
    return total


def verify_rows(db,vectors):
    assert db.sql('SELECT id FROM t ORDER BY id;')['rows']==[[i] for i in range(len(vectors))]
    for first in range(0,len(vectors),100):
        rows=db.sql(f'SELECT * FROM t WHERE id>={first} AND id<{first+100} ORDER BY id;')['rows']
        assert len(rows)==min(100,len(vectors)-first)
        for i,row in enumerate(rows,first):
            assert row[:3]==[i,i%10,'row'+str(i)]
            assert np.asarray(row[3],dtype=np.float32).tobytes()==vectors[i].tobytes()


def phase(image,seed,prepared,kind):
    vectors,inserts,queries,truth=prepared
    db=Database(image,True)
    try:
        db.sql('CREATE TABLE t (id BIGINT PRIMARY KEY,bucket BIGINT,label VARCHAR(32),v VECTOR(128));')
        begin,commit=[encode({'id':0,'op':'execute','sql':s}) for s in ('BEGIN;','COMMIT;')]
        start=time.perf_counter()
        for insert in inserts:
            db.request(begin);assert 0<db.request(insert)['affected_rows']<=100;db.request(commit)
        load_seconds=time.perf_counter()-start
        answers=[]
        if kind=='query':
            db.sql('CREATE VECTOR INDEX t_v ON t(v);')
            for _,wire in queries[:20]:db.request(wire)
            start=time.perf_counter()
            for _,wire in queries:answers.append(db.request(wire)['rows'])
            seconds=time.perf_counter()-start
        else:seconds=load_seconds
        assert math.isfinite(seconds) and seconds>0
        # Finish filesystem writeback through a separate observer cgroup. This
        # cannot inflate the database's memory.peak with a monitor process.
        subprocess.run(['docker','run','--rm','--network','none','--read-only','--cap-drop=ALL',
                        '--security-opt=no-new-privileges','--entrypoint','sync',
                        '--mount','type=volume,src='+db.volume+',dst=/data',image,
                        '-f','/data/records.mvdb'],check=True,capture_output=True)
        # Metrics precede all oracle and restart validation.
        metrics=db.metrics();byte_count=io_bytes(metrics)
        if kind=='query':
            for rows,(ids,distances) in zip(answers,truth):
                assert [row[0] for row in rows]==ids.tolist()
                assert np.allclose([row[1] for row in rows],distances,rtol=1e-10,atol=1e-10)
        db.close_process();db.start();verify_rows(db,vectors);db.close_process()
        return {'phase':kind,'seed':seed,'image':image,'T_seconds':seconds,'B_local_all_devices_bytes':byte_count,
                'M_cgroup_peak_bytes':metrics['memory_peak_bytes'],'resource_snapshot':metrics,
                'container':db.name,'volume':db.volume,'preparation_load_seconds':load_seconds,
                'writeback_barrier':'External helper sync -f (syncfs), excluded from T and database M',
                'exact_oracle_pass':kind=='query','recall_unfiltered':1.0 if kind=='query' else None,
                'recall_filtered':1.0 if kind=='query' else None,'durable_rows_bitwise_verified':len(vectors),
                'answers_sha256':hashlib.sha256(encode(answers)).hexdigest() if answers else None}
    finally:db.dispose()


def aggregate(trials):
    metrics={'T_seconds':(.001,.6),'B_local_all_devices_bytes':(1048576,.2),'M_cgroup_peak_bytes':(1048576,.2)}
    base={p:{m:statistics.median(t[m] for t in trials if t['variant']=='baseline' and t['phase']==p) for m in metrics} for p in ('write','query')}
    scores=[]
    for seed in sorted({t['seed'] for t in trials}):
        parts={}
        for p in base:
            t=next(t for t in trials if t['variant']=='candidate' and t['seed']==seed and t['phase']==p)
            parts[p]=sum(weight*((base[p][m]+epsilon)/(base[p][m]+t[m]+2*epsilon)) for m,(epsilon,weight) in metrics.items())
        scores.append({'seed':seed,'write':parts['write'],'query':parts['query'],'E_local_proxy':(parts['write']+2*parts['query'])/3})
    return {'baseline_medians':base,'per_seed':scores,'median_E_local_proxy':round(statistics.median(r['E_local_proxy'] for r in scores),6)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('baseline','candidate','output'):parser.add_argument('--'+name,required=True)
    parser.add_argument('--seeds',default='8291,8292,8293');args=parser.parse_args()
    seeds=list(map(int,args.seeds.split(',')));assert len(seeds)==3 and len(set(seeds))==3
    output=Path(args.output);assert not output.exists()
    report={'kind':'local_spec_reconstruction','passed':False,'trials':[],
            'scope':'No official baseline/hardware/cache reset/data generator was published in the available package. E_local_proxy has 0..1 range and cannot be converted to platform E=3230 or a 4000 target.',
            'limits':{'cpus':2,'memory_bytes':512*1048576,'swap':False,'network':False,'rows':10000,'dimensions':128,'queries':1000,'K':10,'filtered_fraction':.5,'batch_rows':100,'warmup_queries':20},
            'cache_policy':'Fresh container and data volume per phase; load then fixed warmup. OS-wide cold-cache reset is unavailable and is not claimed.',
            'timing_scope':'External client wall clock includes JSONL transport; oracle and durability checks run after resource capture.'}
    try:
        for i,seed in enumerate(seeds):
            prepared=workload(seed,10000,1000)
            order=[('baseline',args.baseline),('candidate',args.candidate)]
            if i%2:order.reverse()
            for label,image in order:
                for kind in ('write','query'):
                    result=phase(image,seed,prepared,kind);result['variant']=label;report['trials'].append(result)
                    print(json.dumps({k:result[k] for k in ('variant','phase','seed','T_seconds','B_local_all_devices_bytes','M_cgroup_peak_bytes')}),flush=True)
        report['aggregation']=aggregate(report['trials']);report['passed']=True
    finally:
        output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report['aggregation']),flush=True)


if __name__=='__main__':main()
