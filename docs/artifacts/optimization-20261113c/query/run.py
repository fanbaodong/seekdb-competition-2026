import hashlib,json,statistics,subprocess,time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
build=json.loads((ROOT/'build.json').read_text())
folder=Path(build['build'])
report={'base':build['base'],'build':build,'trials':[],'regressions':{},'seeds':[8171,8172,8173], 'scope':'Isolated native core SQL and formatting workload, exact full-sort and restart validation outside query timer. Harness RSS is NOT container M. Every variant is an independent change from 6552801. No formal E claimed.'}
target=ROOT/'results.json'
assert not target.exists()
try:
 for label in build['variants']:
  p=subprocess.run([str(folder/label/'query_regression'),str(folder/'regression'/label)],capture_output=True,text=True)
  report['regressions'][label]={'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
  print('REGRESSION '+label+' '+str(p.returncode),flush=True)
  assert p.returncode==0,p.stderr
 for ri,seed in enumerate(report['seeds']):
  names=list(build['variants'])
  if ri==1:names.reverse()
  elif ri==2:names=names[2:]+names[:2]
  for label in names:
   command=[str(folder/label/'benchmark'),'--data-root',str(folder/'data'/label),'--seed',str(seed)]
   p=subprocess.run(command,capture_output=True,text=True,check=True)
   record=json.loads(p.stdout)
   assert record['recall_unfiltered']==record['recall_filtered']==1
   report['trials'].append({'variant':label,'command':command,'result':record})
   print(json.dumps({'variant':label,**record}),flush=True)
 report['median']={label:{field:statistics.median(x['result'][field] for x in report['trials'] if x['variant']==label) for field in ('write_seconds','query_seconds','restart_seconds','harness_peak_rss_kib')} for label in build['variants']}
 report['passed']=True
 print(json.dumps(report['median']),flush=True)
finally:target.write_text(json.dumps(report,indent=2)+'\n')
