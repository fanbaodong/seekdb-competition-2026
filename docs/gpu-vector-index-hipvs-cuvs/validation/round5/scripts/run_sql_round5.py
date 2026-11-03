#!/usr/bin/env python3
from pathlib import Path
import os,subprocess,json,time,signal,hashlib,sys
BUNDLE=Path(__file__).resolve().parent
r=Path(Path('/workspace/amd-round5-current-path.txt').read_text().strip())
kind=sys.argv[1];assert kind in ('frozen','candidate','round4')
binary=r/'binaries'/('frozen' if kind=='frozen' else 'candidate')/'seekdb'
bridge=(r/'bridge-candidate' if kind=='candidate' else r/'binaries'/('frozen' if kind=='frozen' else 'candidate'))/'libseekdb_cuvs_bridge.so'
env=dict(os.environ,PYTHONPATH=str(r/'test-python'),OPENBLAS_NUM_THREADS='16',OMP_NUM_THREADS='16')
result_path=r/('sql-round5-'+kind+'-driver-results.json')
results=json.loads(result_path.read_text()) if result_path.exists() else []
for label,dim,data,reference in [('sift',128,'public-sift250k-4096','sift-reference'),('gaussian',256,'gaussian256','gaussian-reference')]:
    if len(sys.argv)>2 and label!=sys.argv[2]:continue
    output=r/('sql-'+kind+'-'+label)
    command=['python3','-u',str(BUNDLE/'validate_fullscale_sql_mem.py'),'--observer',str(binary),'--bridge',str(bridge),'--output',str(output),'--base',str(r/data/'base.f32'),'--query',str(r/data/'queries.f32'),'--reference',str(r/reference/'reference'),'--dim',str(dim)]
    if kind in ('frozen','round4'):command.append('--baseline-only')
    print('RUN',kind,label,flush=True);started=time.monotonic();paths=set();vram=[]
    counters=list(Path('/sys/class/drm').glob('card[0-9]*/device/mem_info_vram_used'))
    with (r/('sql-'+kind+'-'+label+'.log')).open('w') as log:
        p=subprocess.Popen(command,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        last_scan=0
        while p.poll() is None and time.monotonic()-started<1500:
            if time.monotonic()-last_scan>1:
                last_scan=time.monotonic()
                for proc in Path('/proc').glob('[0-9]*'):
                    try:
                        if (proc/'exe').resolve()!=binary.resolve():continue
                        for line in (proc/'maps').read_text().splitlines():
                            if any(s in line for s in ('libseekdb_cuvs','libcuvs','libomp','libgomp')):paths.add(line.split()[-1])
                    except OSError:pass
            try:vram.append(sum(int(v.read_text()) for v in counters))
            except OSError:pass
            time.sleep(.02)
        if p.poll() is None:
            os.killpg(p.pid,signal.SIGTERM)
            try:p.wait(timeout=30)
            except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
    item=dict(kind=kind,label=label,exit_code=p.returncode,elapsed_seconds=time.monotonic()-started,peak_vram_bytes=max(vram,default=0),sample_period_seconds=.02,loaded_libraries={s:hashlib.sha256(Path(s).read_bytes()).hexdigest() for s in paths if Path(s).is_file()})
    results.append(item);result_path.write_text(json.dumps(results,indent=2));print('END',item,flush=True)
    subprocess.run(['python3',str(BUNDLE/'checkpoint_round5.py')],check=True)
    if p.returncode:raise SystemExit(p.returncode)
print('SQL_ALL_COMPLETE',flush=True)
