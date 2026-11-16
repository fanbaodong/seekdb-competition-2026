from pathlib import Path
import argparse,importlib.util,json,tempfile,traceback
R=Path(__file__).resolve().parent
sp=importlib.util.spec_from_file_location('q7suite',R/'q7_runtime_regression.py');m=importlib.util.module_from_spec(sp);sp.loader.exec_module(m)
p=argparse.ArgumentParser();p.add_argument('--baseline',required=True);p.add_argument('--candidate',required=True);p.add_argument('--output',required=True);p.add_argument('--require-counters',action='store_true');args=p.parse_args();args.timeout=30
out=Path(args.output);assert not out.exists();folder=Path(tempfile.mkdtemp(prefix='mvdb-g-q7-boundary-'))
report={'passed':False,'cases':[],'artifact_directory':str(folder),'scope':'untimed independent-oracle boundary regression'}
t=m.Exercise(args,folder,report,'group-tail-seed-boundaries')
try:
 rows=m.make_rows(800,128,53511,'normal');sizes=[1,2,3,4,5,7,9,10,11,29,30,31,32,33,34,35,63,64,65]
 pos=0;items=list(rows.values())
 for group,count in enumerate(sizes,1):
  for row in items[pos:pos+count]:row['bucket']=group
  pos+=count
 for row in items[pos:]:row['bucket']=99
 t.start();t.create('t',128,rows)
 query=m.np.zeros(128,dtype=m.np.float32)
 t.query('t',query,10,repeat=5)
 for group in [0,1,2,3,4,5,7,9,10,11,12,13,14,15,16,17,18,19,99]:
  for k in [0,1,2,3,4,7,10,31,32,33,65,1000]:
   t.query('t',query,k,'bucket='+str(group),lambda row,g=group:row['bucket']==g,repeat=2)
 t.query('t',query,32,repeat=2);t.query('t',query,33,repeat=2);t.query('t',query,1000,repeat=2)
 t.checkpoint('small-selected-groups-and-four-lane-tails')
 t.stop();t.collect(require_screening=True);report['passed']=True
except BaseException:report['error']=traceback.format_exc();raise
finally:t.close();out.write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report),flush=True)
