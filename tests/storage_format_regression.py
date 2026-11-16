"""Independent v1/v5/v6/v7 decoder, transaction, crash and compatibility tests.

Run on Linux/WSL from tests/ alongside benchmark_protocol.py. NumPy is a
test-driver dependency only. No experiment build manifest or fixed temporary
directory is needed. Example:
  python3 tests/storage_format_regression.py --binary build/minivectordb \
      --legacy-binary /path/to/original-001/minivectordb --output result.json
Omitting --legacy-binary explicitly skips cross-version checks.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import numpy as np
from benchmark_protocol import Database,encode
checks=0
def check(ok):
 global checks
 checks+=1
 assert ok
def fnv(data):
 h=1469598103934665603
 for value in data:h=((h^value)*1099511628211)&((1<<64)-1)
 return h

def decode_file(file):
 data=Path(file).read_bytes();header=data[:8];check(header in (b'MVDB0001',b'MVDB0005',b'MVDB0006',b'MVDB0007'))
 schemas={};rows={};pending=[];at=8;committed=8;modes={};vector_positions=[];frames=[]
 while at+16<=len(data):
  magic,length,checksum=struct.unpack_from('<IIQ',data,at)
  if magic!=0x3146524d or not length or at+16+length>len(data):break
  payload=data[at+16:at+16+length]
  if fnv(payload)!=checksum:break
  kind=payload[0];pos=1
  def take(n):
   nonlocal pos
   check(pos+n<=len(payload));out=payload[pos:pos+n];pos+=n;return out
  def integer():return struct.unpack('<I',take(4))[0]
  def text():return take(integer()).decode('utf-8')
  if kind==4:
   check(length==1)
   for table,pk,row in pending:
    if row is None:rows[table].pop(pk,None)
    else:rows[table][pk]=row
   pending=[];committed=at+16+length
  else:
   name=text()
   if kind==1:
    columns=[]
    for _ in range(integer()):columns.append((text(),integer(),integer(),integer()))
    schemas[name]=columns;rows[name]={}
   elif kind in (2,6):
    count=integer() if kind==6 else 1
    check(count>0 and (kind==2 or header in (b'MVDB0006',b'MVDB0007')))
    for _row_number in range(count):
     row={};pk=None
     for col,typ,width,primary in schemas[name]:
      if typ==0:value=struct.unpack('<q',take(8))[0]
      elif typ==1:value=text()
      else:
       if header==b'MVDB0001':value=take(4*width)
       else:
        descriptor_at=at+16+pos;kindv,scale,one,two=struct.unpack('<BbBB',take(4));check(kindv<=(5 if header in (b'MVDB0006',b'MVDB0007') else 3) and two==0)
        check(one==0 or (header==b'MVDB0007' and one==1 and kindv in (1,4)))
        if 0<kindv<=3:check(-126<=scale<=104)
        modes[kindv]=modes.get(kindv,0)+1;vector_positions.append((at,descriptor_at,kindv))
        if not kindv:value=take(4*width)
        elif kindv>=4:
         # Independent rational decoder: integer plus exact binary fraction,
         # scaled arithmetically. No production IEEE-bit assembly is reused.
         exponent=scale&255;check(1<=exponent<=254 and 0<width<=4096)
         bits=integer();check(bits<=23*width)
         base_bytes=take(3*width)
         bases=[(base_bytes[j]|(base_bytes[width+j]<<8)|(base_bytes[2*width+j]<<16)) if one else int.from_bytes(base_bytes[3*j:3*j+3],'little') for j in range(width)]
         stream=take((bits+7)//8);guard=take(4);check(guard==b'\0'*4)
         packed=int.from_bytes(stream,'little');offset=0;values=[]
         for q in bases:
          if kindv==5 and q&(1<<23):q-=1<<24
          magnitude=abs(q)
          if not magnitude:values.append(struct.pack('<f',0.0));continue
          lost=24-magnitude.bit_length()
          check(0<=lost<24 and 1<=exponent+(kindv==5)-lost<=exponent)
          residual=(packed>>offset)&((1<<lost)-1);offset+=lost
          number=math.ldexp(magnitude+math.ldexp(residual,-lost),exponent-150+(kindv==5))
          values.append(struct.pack('<f',-number if q<0 else number))
         check(offset==bits and packed>>bits==0);value=b''.join(values)
        else:
         values=[];base_bytes=take(3*width)
         for j in range(width):
          q=(base_bytes[j]|(base_bytes[width+j]<<8)|(base_bytes[2*width+j]<<16)) if one else int.from_bytes(base_bytes[3*j:3*j+3],'little');q=q-(1<<24) if kindv==3 and q&(1<<23) else q
          if kindv==2:q=-q
          values.append(struct.pack('<f',math.ldexp(q,scale)))
         value=b''.join(values)
      row[col]=value
      if primary:pk=value
     pending.append((name,pk,row))
   elif kind==3:pending.append((name,struct.unpack('<q',take(8))[0],None))
   elif kind==5:text();text()
   else:raise AssertionError('frame kind')
   check(pos==len(payload))
  frames.append({'offset':at,'length':length,'kind':kind});at+=16+length
 return {'header':header.decode(),'rows':rows,'schemas':schemas,'committed':committed,'length':len(data),'modes':modes,'vector_positions':vector_positions,'frames':frames,'pending_count':len(pending)}

def literal(v):return "'["+','.join(format(float(x),'.9g') for x in v)+"]'"
def row_sql(columns,row):
 values={'id':str(row['id']),'b':str(row['b']),'s':"'"+row['s']+"'",'v':literal(row['v'])}
 return '('+','.join(values[c] for c in columns)+')'
def fail_sql(db,sql):
 db.process.stdin.write(encode({'id':'bad','op':'execute','sql':sql}));db.process.stdin.flush();check(db.receive().get('ok') is False)
def verify(db,expected):
 for table,rows in expected.items():
  actual=db.sql('SELECT id,b,s,v FROM '+table+' ORDER BY id;')['rows'];check(len(actual)==len(rows))
  for got,(pk,row) in zip(actual,sorted(rows.items())):
   check(got[:3]==[pk,row['b'],row['s']]);check(np.asarray(got[3],dtype=np.float32).tobytes()==row['v'].tobytes())
  # Predicates following the vector and distance projections both cross codecs.
  check(db.sql('SELECT id FROM '+table+' WHERE b=1 ORDER BY id;')['rows']==[[k] for k,r in sorted(rows.items()) if r['b']==1])
  q=np.zeros(33,dtype=np.float32);truth=sorted((float(np.sum(r['v'].astype(np.float64)**2)),k) for k,r in rows.items())[:5]
  got=db.sql('SELECT id,L2_DISTANCE(v,'+literal(q)+') AS d FROM '+table+' ORDER BY d LIMIT 5;')['rows']
  check([r[0] for r in got]==[k for _,k in truth])
  for r,(squared,_) in zip(got,truth):check(math.isclose(r[1],math.sqrt(squared),rel_tol=1e-12,abs_tol=1e-12))
def independent_matches(path,expected):
 decoded=decode_file(path)
 for table,rows in expected.items():
  check(set(decoded['rows'][table])==set(rows))
  for pk,row in rows.items():
   actual=decoded['rows'][table][pk];check(actual['id']==pk and actual['b']==row['b'] and actual['s']==row['s']);check(actual['v']==row['v'].tobytes())
 return decoded

def scenarios(binary,old_binary=None):
 db=Database(str(old_binary or binary),False);expected={};column_orders={'first':['v','id','b','s'],'middle':['id','v','b','s'],'last':['id','b','s','v']};rng=np.random.default_rng(17801)
 base=rng.random(33,dtype=np.float32);vectors=[base,base*2-1,-base,np.zeros(33,dtype=np.float32),np.full(33,-0.0,dtype=np.float32),rng.normal(size=33).astype(np.float32),np.full(33,np.finfo(np.float32).smallest_subnormal),np.full(33,np.finfo(np.float32).max),np.ldexp(base,90),np.ldexp(base,-120),rng.random(33).astype(np.float32),-base.copy()];vectors[-1][0]=0.0
 try:
  for table,columns in column_orders.items():
   declarations={'id':'id BIGINT PRIMARY KEY','b':'b BIGINT','s':'s VARCHAR(12)','v':'v VECTOR(33)'}
   db.sql('CREATE TABLE '+table+'('+','.join(declarations[c] for c in columns)+');');rows={}
   for i,v in enumerate(vectors):
    pk=9007199254741001 if i==10 else -9223372036854775801 if i==11 else i+1
    rows[pk]={'id':pk,'b':i%2,'s':'字'+str(i),'v':v}
   db.sql('INSERT INTO '+table+' VALUES '+','.join(row_sql(columns,row) for row in rows.values())+';');expected[table]=rows
  initial_file=Path(db.directory)/'records.mvdb';initial_raw=initial_file.read_bytes();initial_header=initial_raw[:8].decode()
  if not old_binary:
   initial_decoded=decode_file(initial_file)
   check({kind for _,at,kind in initial_decoded['vector_positions'] if initial_raw[at+2]==1}=={1,4})
  verify(db,expected);db.close_process()
  if old_binary:db.command[0]=str(binary)
  db.start();verify(db,expected)
  for table,columns in column_orders.items():
   # compressed -> RAW and RAW -> compressed, including fields after vector.
   raw=rng.normal(size=33).astype(np.float32);packed=-rng.random(33,dtype=np.float32);packed[0]=0.0
   for pk,v in ((1,raw),(6,packed)):
    db.sql('UPDATE '+table+' SET v='+literal(v)+',b=1 WHERE id='+str(pk)+';');expected[table][pk]=dict(expected[table][pk],v=v,b=1)
   db.sql('BEGIN;');db.sql('UPDATE '+table+' SET v='+literal(base)+' WHERE id=1;');db.sql('ROLLBACK;')
   db.sql('BEGIN;');row={'id':100,'b':1,'s':'earlier','v':base};db.sql('INSERT INTO '+table+' VALUES '+row_sql(columns,row)+';')
   newrow=dict(row,id=101);duplicate=expected[table][1]
   fail_sql(db,'INSERT INTO '+table+' VALUES '+row_sql(columns,newrow)+','+row_sql(columns,duplicate)+';');db.sql('COMMIT;');expected[table][100]=row
  verify(db,expected);file=Path(db.directory)/'records.mvdb';before=independent_matches(file,expected)
  check(before['header']==initial_header);check(old_binary or initial_header=='MVDB0007')
  # Explicit transaction killed after an INSERT response and before COMMIT.
  db.sql('BEGIN;');db.sql('INSERT INTO first VALUES '+row_sql(column_orders['first'],{'id':102,'b':0,'s':'pending','v':base})+';')
  pending=decode_file(file);check(pending['pending_count']>0 and pending['committed']==before['committed'])
  db.process.kill();check(db.process.wait(timeout=10)==-9);db.stderr.close();db.start();verify(db,expected)
  after=independent_matches(file,expected);check(after['length']==before['committed']);db.close_process()
  if old_binary:
   db.command[0]=str(old_binary);db.start();verify(db,expected);db.close_process()
  return {'directory':db.directory,'header':after['header'],'modes':after['modes'],'legacy_roundtrip':bool(old_binary),'rows_per_table':len(expected['first']),'file_sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'descriptor_targets':after['vector_positions'][:5]}
 finally:db.dispose()

def corruption(binary,source):
 data=(Path(source['directory'])/'records.mvdb').read_bytes();decoded=decode_file(Path(source['directory'])/'records.mvdb')
 frame,descriptor,mode=next(x for x in decoded['vector_positions'] if 0<x[2]<=3)
 results=[]
 for kind in ('mode','reserved','exponent','layout_2','layout_128','layout_255'):
  altered=bytearray(data)
  if kind=='mode':altered[descriptor]=255
  elif kind=='reserved':altered[descriptor+3]=1
  elif kind.startswith('layout_'):altered[descriptor+2]=int(kind.split('_')[1])
  else:altered[descriptor+1]=127
  length=struct.unpack_from('<I',altered,frame+4)[0];struct.pack_into('<Q',altered,frame+8,fnv(altered[frame+16:frame+16+length]))
  folder=Path(tempfile.mkdtemp(prefix='packed-corrupt-'));(folder/'records.mvdb').write_bytes(altered)
  p=subprocess.run([str(binary),'--data',str(folder)],input=b'',capture_output=True,timeout=10)
  check(p.returncode==1 and (b'invalid vector descriptor' in p.stderr or b'invalid fraction vector' in p.stderr));results.append({'kind':kind,'returncode':p.returncode,'stderr':p.stderr.decode(errors='replace')})
 for kept in (3,4):
  # The following frames remain valid and adjacent, so only a frame-local
  # boundary (not the mmap end) can reject this malformed committed row.
  old_length=struct.unpack_from('<I',data,frame+4)[0]
  payload=data[frame+16:descriptor+kept]
  replacement=struct.pack('<IIQ',0x3146524d,len(payload),fnv(payload))+payload
  altered=data[:frame]+replacement+data[frame+16+old_length:]
  folder=Path(tempfile.mkdtemp(prefix='packed-frame-bound-'));(folder/'records.mvdb').write_bytes(altered)
  p=subprocess.run([str(binary),'--data',str(folder)],input=b'',capture_output=True,timeout=10)
  check(p.returncode==1 and b'truncated' in p.stderr)
  results.append({'kind':'frame_local_truncated_'+str(kept),'returncode':p.returncode,'stderr':p.stderr.decode(errors='replace')})
 return results

def fraction_corruption(binary,source):
 file=Path(source['directory'])/'records.mvdb';data=file.read_bytes();decoded=decode_file(file)
 targets=[x for x in decoded['vector_positions'] if x[2]>=4];check(targets)
 results=[]
 for frame,descriptor,mode in targets[:2]:
  width=33;count=struct.unpack_from('<I',data,descriptor+4)[0]
  guard=descriptor+8+3*width+(count+7)//8
  for mutation in ['exponent_zero','exponent_nan','reserved','count_too_large','count_mismatch','guard','minimum_signed_base']:
   altered=bytearray(data)
   if mutation=='exponent_zero':altered[descriptor+1]=0
   elif mutation=='exponent_nan':altered[descriptor+1]=255
   elif mutation=='reserved':altered[descriptor+3]=1
   elif mutation=='count_too_large':struct.pack_into('<I',altered,descriptor+4,23*width+1)
   elif mutation=='count_mismatch':struct.pack_into('<I',altered,descriptor+4,count+1)
   elif mutation=='guard':altered[guard]=1
   else:
    # A signed descriptor cannot carry the positive planar flag. Preserve
    # the other integer bases while making this one deliberately invalid.
    if altered[descriptor+2]==1:
     base=bytes(altered[descriptor+8:descriptor+8+3*width])
     altered[descriptor+8:descriptor+8+3*width]=bytes(base[plane*width+j] for j in range(width) for plane in range(3))
    altered[descriptor]=5;altered[descriptor+2]=0;altered[descriptor+8:descriptor+11]=b'\0\0\x80'
   length=struct.unpack_from('<I',altered,frame+4)[0]
   struct.pack_into('<Q',altered,frame+8,fnv(altered[frame+16:frame+16+length]))
   folder=Path(tempfile.mkdtemp(prefix='fraction-corrupt-'));(folder/'records.mvdb').write_bytes(altered)
   p=subprocess.run([str(binary),'--data',str(folder)],input=b'',capture_output=True,timeout=10)
   expected_error=b'invalid vector descriptor' if mutation=='reserved' else b'invalid fraction vector'
   check(p.returncode==1 and expected_error in p.stderr)
   check((folder/'records.mvdb').read_bytes()==bytes(altered))
   results.append({'mode':mode,'mutation':mutation,'returncode':p.returncode,'expected_error':expected_error.decode()})
  for kept in [4,7,8,8+3*width-1,guard-descriptor,guard-descriptor+3]:
   length=struct.unpack_from('<I',data,frame+4)[0];payload=data[frame+16:descriptor+kept]
   altered=data[:frame]+struct.pack('<IIQ',0x3146524d,len(payload),fnv(payload))+payload+data[frame+16+length:]
   folder=Path(tempfile.mkdtemp(prefix='fraction-truncated-'));(folder/'records.mvdb').write_bytes(altered)
   p=subprocess.run([str(binary),'--data',str(folder)],input=b'',capture_output=True,timeout=10)
   check(p.returncode==1 and b'invalid fraction vector' in p.stderr)
   results.append({'mode':mode,'mutation':'frame_boundary','kept':kept,'returncode':p.returncode})
 return results

def main():
 p=argparse.ArgumentParser(description="Independent v1/v5/v6/v7 storage, compatibility and SIGKILL regression. Run on Linux/WSL next to benchmark_protocol.py; NumPy is only a test-driver dependency.")
 p.add_argument("--binary",required=True,help="Path to the candidate Linux stdio executable")
 p.add_argument("--legacy-binary",help="Optional original MVDB0001 executable for bidirectional old-format checks")
 p.add_argument("--packed-legacy-binary",help="Optional MVDB0005 executable for bidirectional compatibility")
 p.add_argument("--output",type=Path,help="Optional JSON result path")
 args=p.parse_args();binary=Path(args.binary).resolve();check(binary.is_file())
 old=Path(args.legacy_binary).resolve() if args.legacy_binary else None
 if old:check(old.is_file())
 fresh=scenarios(binary)
 result={"fresh":fresh,"corrupt_descriptors_and_frame_boundaries":corruption(binary,fresh),"legacy_checks_run":bool(old),"fraction_corruption":fraction_corruption(binary,fresh)}
 if old:
  result["old001_read_write_compatibility"]=scenarios(binary,old)
  old_result=subprocess.run([str(old),"--data",fresh["directory"]],input=b"",capture_output=True,timeout=10)
  check(old_result.returncode==1);result["old_engine_rejects007"]=True
 if args.packed_legacy_binary:result["old005_read_write_compatibility"]=scenarios(binary,Path(args.packed_legacy_binary).resolve())
 result.update(checks=checks,passed=True,candidate_binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest())
 if args.output:args.output.write_text(json.dumps(result,indent=2)+"\n")
 print(json.dumps({"passed":True,"checks":checks,"legacy_checks_run":bool(old),"fraction_corruption_cases":len(result["fraction_corruption"])}),flush=True)
if __name__=="__main__":main()
