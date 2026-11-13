import json,subprocess,statistics,hashlib,time
from pathlib import Path
root=Path(__file__).resolve().parent;ctx=json.loads((root/'context.json').read_text());build=Path(ctx['build']);records=[];checks={}
for name in ctx['variants']:
 p=subprocess.run([str(build/(name+'-core')),'--data-root',str(build/'checks'/name)],capture_output=True,text=True)
 checks[name]={'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
 assert p.returncode==0,(name,p.stderr,p.stdout)
 print('CORE PASS '+name,flush=True)
(root/'core-checks.json').write_text(json.dumps(checks,indent=2))
for seed in range(8361,8364):
 order=ctx['variants'][:]
 if seed%2==0:order.reverse()
 for name in order:
  p=subprocess.run([str(build/name),'--data-root',str(build/'data'/name),'--seed',str(seed)],capture_output=True,text=True)
  assert p.returncode==0,(name,p.stderr)
  lines=p.stdout.splitlines();r=json.loads(lines[1]);r.update(json.loads(lines[0]));r['variant']=name;records.append(r)
  print(json.dumps({k:r[k] for k in ['variant','seed','write_seconds','write_parse','write_execute','commit','query_seconds']}),flush=True)
summary={name:{k:statistics.median(r[k] for r in records if r['variant']==name) for k in ['write_seconds','write_parse','write_execute','commit','query_seconds','restart_seconds','data_file_bytes']} for name in ctx['variants']}
(root/'results.json').write_text(json.dumps({'context':ctx,'checks':checks,'records':records,'medians':summary},indent=2));print(json.dumps(summary),flush=True)
