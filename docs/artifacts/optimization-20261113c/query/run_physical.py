import json,statistics,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parent
build=json.loads((ROOT/'physical-build.json').read_text());folder=Path(build['build'])
report={'build':build,'trials':[],'regressions':{},'seeds':[8271,8272,8273],'scope':'Independent exact full-sort/restart checked SQL benchmark; shuffled physical insertion order, unchanged mapping from primary key to vector. Physical order cache compared against 6552801. Not official M/B/E.'}
target=ROOT/'physical-results.json';assert not target.exists()
try:
 for label in build['variants']:
  p=subprocess.run([str(folder/label/'query_regression'),str(folder/'physical-regression'/label)],capture_output=True,text=True)
  report['regressions'][label]={'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
  print('REGRESSION '+label+' '+str(p.returncode),flush=True);assert p.returncode==0,p.stderr
 for i,seed in enumerate(report['seeds']):
  labels=list(build['variants']);labels=labels[::-1] if i%2 else labels
  for label in labels:
   command=[str(folder/label/'benchmark'),'--data-root',str(folder/'physical-data'/label),'--seed',str(seed)]
   p=subprocess.run(command,capture_output=True,text=True,check=True);result=json.loads(p.stdout)
   assert result['recall_unfiltered']==result['recall_filtered']==1
   report['trials'].append({'variant':label,'command':command,'result':result});print(json.dumps({'variant':label,**result}),flush=True)
 report['median']={label:{field:statistics.median(x['result'][field] for x in report['trials'] if x['variant']==label) for field in ('write_seconds','query_seconds','restart_seconds','harness_peak_rss_kib')} for label in build['variants']}
 report['passed']=True;print(json.dumps(report['median']),flush=True)
finally:target.write_text(json.dumps(report,indent=2)+'\n')
