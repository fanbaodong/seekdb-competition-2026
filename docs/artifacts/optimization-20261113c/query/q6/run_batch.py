import hashlib,json,statistics,subprocess,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent/'q6-batch64'
build=Path(tempfile.mkdtemp(prefix='mvdb-batch64-'))
report={'source_context':json.loads((ROOT/'source-context.json').read_text()),'build':str(build),'commands':[],'trials':[],'regressions':{},'seeds':[8571,8572,8573],'scope':'New Q6 experimental round from merged production candidate. Native core 3000-query exact full-sort + restart check, 3 alternating fresh-seed pairs. Not official E/M/B.'}
target=ROOT/'results.json';assert not target.exists()
try:
 for name in ('baseline','candidate'):
  d=build/name;d.mkdir()
  for path in (ROOT/name).iterdir(): (d/path.name).write_bytes(path.read_bytes())
  for command in ([ 'g++','-std=c++17','-O3','-DNDEBUG','-I'+str(d),str(d/'benchmark.cpp'),str(d/'engine.cpp'),str(d/'parser.cpp'),'-o',str(d/'benchmark')],[ 'g++','-std=c++17','-O3','-DNDEBUG','-I'+str(d),str(d/'query_regression.cpp'),'-o',str(d/'query_regression')]):
   report['commands'].append(command);subprocess.run(command,check=True)
  p=subprocess.run([str(d/'query_regression'),str(build/'regression'/name)],capture_output=True,text=True);report['regressions'][name]={'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr};assert p.returncode==0,p.stderr
  print('REGRESSION PASS '+name,flush=True)
 for i,seed in enumerate(report['seeds']):
  for name in (('baseline','candidate') if i%2==0 else ('candidate','baseline')):
   command=[str(build/name/'benchmark'),'--data-root',str(build/'data'/name),'--seed',str(seed),'--queries','3000']
   p=subprocess.run(command,capture_output=True,text=True,check=True);result=json.loads(p.stdout);assert result['recall_filtered']==result['recall_unfiltered']==1
   report['trials'].append({'variant':name,'command':command,'result':result});print(json.dumps({'variant':name,**result}),flush=True)
 report['median']={name:{field:statistics.median(x['result'][field] for x in report['trials'] if x['variant']==name) for field in ('write_seconds','query_seconds')} for name in ('baseline','candidate')}
 d=build/'sse';d.mkdir()
 for path in (build/'candidate').glob('*.cpp'):(d/path.name).write_text(path.read_text().replace('__builtin_cpu_supports("avx2")','false /* forced SSE2 validation */'))
 (d/'db.hpp').write_bytes((build/'candidate'/'db.hpp').read_bytes())
 command=['g++','-std=c++17','-O3','-DNDEBUG','-I'+str(d),str(d/'query_regression.cpp'),'-o',str(d/'query_regression')];report['commands'].append(command);subprocess.run(command,check=True)
 p=subprocess.run([str(d/'query_regression'),str(build/'regression'/'forced-sse')],capture_output=True,text=True);report['regressions']['forced-sse']={'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr};assert p.returncode==0,p.stderr
 report['binary_sha256']={name:hashlib.sha256((build/name/'benchmark').read_bytes()).hexdigest() for name in ('baseline','candidate')}
 report['passed']=True;print(json.dumps(report['median']),flush=True)
finally:target.write_text(json.dumps(report,indent=2)+'\n')
