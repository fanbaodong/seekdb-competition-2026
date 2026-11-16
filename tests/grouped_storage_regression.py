"""Bounded grouped-frame admission, failure rollback and recovery checks."""
import argparse,hashlib,json,struct,subprocess,tempfile
from pathlib import Path
from benchmark_protocol import Database,encode
from storage_format_regression import decode_file,fnv

def run(binary):
 report={'passed':False,'checks':[],'binary_sha256':hashlib.sha256(Path(binary).read_bytes()).hexdigest()}
 # Schema bound: id8 + bucket8 + vector descriptor4 + four float32 values16.
 limit=(256*1024-(16+1+4+1+4))//36
 for count in [1,limit,limit+1]:
  db=Database(binary,False)
  try:
   db.sql('CREATE TABLE t(id BIGINT PRIMARY KEY,b BIGINT,v VECTOR(4));')
   statement='INSERT INTO t VALUES '+','.join("(%d,%d,'[1,0,0,0]')"%(i,i%2) for i in range(1,count+1))+';'
   answer=db.sql(statement);assert answer['affected_rows']==count
   file=Path(db.directory)/'records.mvdb';decoded=decode_file(file)
   assert decoded['header']=='MVDB0007'
   rowframes=[f for f in decoded['frames'] if f['kind'] in (2,6)]
   assert len(rowframes)==(1 if count==limit else count)
   assert {f['kind'] for f in rowframes}==({6} if count==limit else {2})
   if count==limit:
    original=file.read_bytes();frame=rowframes[0]['offset'];size=rowframes[0]['length']
    for bad_count in [0,count-1,count+1]:
     altered=bytearray(original);struct.pack_into('<I',altered,frame+16+1+4+1,bad_count)
     struct.pack_into('<Q',altered,frame+8,fnv(altered[frame+16:frame+16+size]))
     folder=Path(tempfile.mkdtemp(prefix='group-count-'));(folder/'records.mvdb').write_bytes(altered)
     result=subprocess.run([binary,'--data',str(folder)],input=b'',capture_output=True,timeout=10)
     assert result.returncode==1 and any(x in result.stderr for x in [b'empty grouped frame',b'grouped frame trailing bytes',b'truncated integer'])
     report['checks'].append({'malformed_count':bad_count,'rejected':True})
    for old_header in [b'MVDB0001',b'MVDB0005']:
     folder=Path(tempfile.mkdtemp(prefix='group-legacy-'));(folder/'records.mvdb').write_bytes(old_header+original[8:])
     result=subprocess.run([binary,'--data',str(folder)],input=b'',capture_output=True,timeout=10)
     assert result.returncode==1 and b'grouped frame in legacy database' in result.stderr
     report['checks'].append({'forbidden_legacy_group':old_header.decode(),'rejected':True})
   assert len(decoded['rows']['t'])==count
   expected=[[i,i%2,[1.0,0.0,0.0,0.0]] for i in range(1,count+1)]
   assert db.sql('SELECT id,b,v FROM t ORDER BY id;')['rows']==expected
   db.close_process();db.start()
   assert db.sql('SELECT id,b,v FROM t ORDER BY id;')['rows']==expected
   report['checks'].append({'rows':count,'grouped':count==limit,'restart_fields_match':True})
  finally:db.dispose()
 for count in [300,30000]:
  db=Database(binary,False)
  try:
   db.sql('CREATE TABLE t(id BIGINT PRIMARY KEY,b BIGINT,v VECTOR(4));')
   db.sql("INSERT INTO t VALUES (0,99,'[1,0,0,0]');")
   db.sql('BEGIN;');db.sql("INSERT INTO t VALUES (-1,98,'[0,1,0,0]');")
   file=Path(db.directory)/'records.mvdb';before=file.read_bytes()
   sql='INSERT INTO t VALUES '+','.join("(%d,1,'[0,0,1,0]')"%i for i in range(1,count+1))+",(0,1,'[0,0,0,1]');"
   db.process.stdin.write(encode({'id':'failed','op':'execute','sql':sql}));db.process.stdin.flush()
   answer=db.receive();assert answer['ok'] is False and answer['error']['code']=='DUPLICATE_KEY'
   assert file.read_bytes()==before
   assert db.sql('SELECT id,b FROM t ORDER BY id;')['rows']==[[-1,98],[0,99]]
   db.sql('COMMIT;');db.close_process();db.start()
   assert db.sql('SELECT id,b FROM t ORDER BY id;')['rows']==[[-1,98],[0,99]]
   report['checks'].append({'failed_batch_rows':count+1,'prior_transaction_kept':True,'file_restored':True})
  finally:db.dispose()
 db=Database(binary,False)
 try:
  db.sql('CREATE TABLE t(id BIGINT PRIMARY KEY,s VARCHAR(400000000));')
  db.sql("INSERT INTO t VALUES (1,'a'),(2,'中');")
  result=decode_file(Path(db.directory)/'records.mvdb')
  assert [f['kind'] for f in result['frames'] if f['kind'] in (2,6)]==[2,2]
  assert db.sql('SELECT id,s FROM t ORDER BY id;')['rows']==[[1,'a'],[2,'中']]
  report['checks'].append({'huge_declared_width_small_values':True,'used_original_path':True})
 finally:db.dispose()
 report['passed']=True;return report

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--binary',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 r=run(a.binary);a.output.write_text(json.dumps(r,indent=2)+'\n');print(json.dumps({'passed':True,'checks':len(r['checks'])}))
