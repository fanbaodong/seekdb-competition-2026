import json,subprocess,statistics,hashlib,shutil
from pathlib import Path
root=Path(__file__).resolve().parent;ctx=json.loads((root/'context.json').read_text());build=Path(ctx['build']);records=[]
if (root/'combined-results.json').exists():shutil.copyfile(root/'combined-results.json',root/'combined-results-initial.json')
shutil.copyfile(root/'combined.cpp',build/'combined.cpp')
for entry,output in [('benchmark.cpp','combined'),('core_tests.cpp','combined-core')]:
 subprocess.run(['g++','-std=c++17','-O3','-I'+str(build),str(build/entry),str(build/'parser.cpp'),str(build/'combined.cpp'),'-o',str(build/output)],check=True)
subprocess.run(['g++','-std=c++17','-O3','-I'+str(build),str(root/'large_insert_atomic.cpp'),str(build/'parser.cpp'),str(build/'combined.cpp'),'-o',str(build/'large-atomic')],check=True)
subprocess.run(['g++','-std=c++17','-O3','-I'+str(build),str(root/'vector_text_diff.cpp'),'-o',str(build/'vector_text_diff')],check=True)
checks={}
for key,args in [('core',[str(build/'combined-core'),'--data-root',str(build/'combo-checks')]),('large_atomic',[str(build/'large-atomic')]),('vector_differential',[str(build/'vector_text_diff')])]:
 p=subprocess.run(args,capture_output=True,text=True);checks[key]={'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr};assert p.returncode==0,checks[key];print(key+' '+p.stdout,flush=True)
for seed in range(8411,8414):
 for name in (['baseline','combined'] if seed%2 else ['combined','baseline']):
  p=subprocess.run([str(build/name),'--data-root',str(build/'combo-data'/name),'--seed',str(seed)],capture_output=True,text=True);assert p.returncode==0,p.stderr
  lines=p.stdout.splitlines();r=json.loads(lines[1]);r.update(json.loads(lines[0]));r['variant']=name;records.append(r);print(json.dumps(r),flush=True)
summary={name:{k:statistics.median(r[k] for r in records if r['variant']==name) for k in ['write_seconds','write_parse','write_execute','commit','query_seconds','restart_seconds','data_file_bytes']} for name in ['baseline','combined']}
log_equal={}
for seed in range(8411,8414):
 a=list((build/'combo-data'/'baseline').glob('run-*-'+str(seed)+'/records.mvdb'));b=list((build/'combo-data'/'combined').glob('run-*-'+str(seed)+'/records.mvdb'))
 assert len(a)==len(b)==1
 sha_a=hashlib.sha256(a[0].read_bytes()).hexdigest();sha_b=hashlib.sha256(b[0].read_bytes()).hexdigest();assert sha_a==sha_b;log_equal[str(seed)]=sha_a
result={'base':ctx['base'],'combined_sha256':hashlib.sha256((root/'combined.cpp').read_bytes()).hexdigest(),'checks':checks,'records':records,'medians':summary,'identical_log_bytes_sha256':log_equal}
(root/'combined-results.json').write_text(json.dumps(result,indent=2));print(json.dumps(summary),flush=True)
