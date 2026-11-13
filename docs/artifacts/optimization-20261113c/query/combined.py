import difflib,hashlib,json,statistics,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parent
build=json.loads((ROOT/'build.json').read_text());folder=Path(build['build'])
baseline=(ROOT/'baseline.cpp').read_text()
source=(ROOT/'q3_fixed_128.cpp').read_text()
source=source.replace('struct ScanRow {int64_t id;Ref ref;};','struct ScanRow {int64_t id;uint32_t row,vector;};')
source=source.replace('if(t.rows.size()>scan_cache_budget/sizeof(ScanRow)||predicates.size()>16)return nullptr;','if(end>UINT32_MAX||t.rows.size()>scan_cache_budget/sizeof(ScanRow)||predicates.size()>16)return nullptr;')
source=source.replace('entry.rows.push_back({item.first,item.second});','entry.rows.push_back({item.first,static_cast<uint32_t>(item.second.row),static_cast<uint32_t>(item.second.vector)});')
source=source.replace('consider(row.id,row.ref);','consider(row.id,Ref{row.row,row.vector});')
source=source.replace('  const size_t bytes=entry.rows.capacity()*sizeof(ScanRow);','  std::sort(entry.rows.begin(),entry.rows.end(),[](const ScanRow& a,const ScanRow& b){return a.vector<b.vector;});\n  const size_t bytes=entry.rows.capacity()*sizeof(ScanRow);')
(ROOT/'engine-candidate.cpp').write_text(source)
(ROOT/'engine.patch').write_text(''.join(difflib.unified_diff(baseline.splitlines(True),source.splitlines(True),fromfile='a/src/engine.cpp',tofile='b/src/engine.cpp')))
d=folder/'combined';d.mkdir(exist_ok=True)
(d/'engine.cpp').write_text(source)
for name in ('db.hpp','parser.cpp','query_regression.cpp'):(d/name).write_bytes((folder/'baseline'/name).read_bytes())
report={'base':build['base'],'engine_sha256':hashlib.sha256(source.encode()).hexdigest(),'commands':[],'trials':[],'scope':'Combination Q3/Q4/Q5, fresh seeds and 3000 queries per trial, separate sequential/shuffled primary-key arrival order; independent exact full-sort and persistence checks. Native core timing, not official E or cgroup M/B.'}
target=ROOT/'combined-results.json';assert not target.exists()
try:
 for component in ('engine','parser'):
  cmd=['g++','-std=c++17','-O3','-DNDEBUG','-I'+str(d),'-c',str(d/(component+'.cpp')),'-o',str(d/(component+'.o'))];report['commands'].append(cmd);subprocess.run(cmd,check=True)
 for name,origin in [('benchmark','baseline'),('physical-benchmark','physical_baseline')]:
  src=d/(name+'.cpp');src.write_bytes((folder/origin/'benchmark.cpp').read_bytes())
  cmd=['g++','-std=c++17','-O3','-DNDEBUG','-I'+str(d),str(src),str(d/'engine.o'),str(d/'parser.o'),'-o',str(d/name)];report['commands'].append(cmd);subprocess.run(cmd,check=True)
 cmd=['g++','-std=c++17','-O3','-DNDEBUG','-I'+str(d),str(d/'query_regression.cpp'),'-o',str(d/'query_regression')];report['commands'].append(cmd);subprocess.run(cmd,check=True)
 p=subprocess.run([str(d/'query_regression'),str(folder/'combined-regression')],capture_output=True,text=True);report['regression']={'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr};assert p.returncode==0,p.stderr
 print('COMBINED REGRESSION PASS',flush=True)
 for workload in ('sequential','shuffled'):
  for i,seed in enumerate((8371,8372,8373)):
   order=['baseline','candidate'] if i%2==0 else ['candidate','baseline']
   for variant in order:
    binary=folder/('baseline' if workload=='sequential' else 'physical_baseline')/'benchmark' if variant=='baseline' else d/('benchmark' if workload=='sequential' else 'physical-benchmark')
    command=[str(binary),'--data-root',str(folder/'combined-data'/workload/variant),'--seed',str(seed),'--queries','3000']
    p=subprocess.run(command,capture_output=True,text=True,check=True);result=json.loads(p.stdout);assert result['recall_filtered']==result['recall_unfiltered']==1
    report['trials'].append({'workload':workload,'variant':variant,'command':command,'result':result});print(json.dumps({'workload':workload,'variant':variant,**result}),flush=True)
 report['median']={workload:{variant:{field:statistics.median(x['result'][field] for x in report['trials'] if x['variant']==variant and x['workload']==workload) for field in ('write_seconds','query_seconds','restart_seconds')} for variant in ('baseline','candidate')} for workload in ('sequential','shuffled')}
 report['passed']=True;print(json.dumps(report['median']),flush=True)
finally:target.write_text(json.dumps(report,indent=2)+'\n')
