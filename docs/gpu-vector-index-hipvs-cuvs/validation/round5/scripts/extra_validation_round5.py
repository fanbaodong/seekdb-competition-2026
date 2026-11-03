#!/usr/bin/env python3
"""Run after SQL measurements, so compiler/profiler work cannot affect timing."""
from pathlib import Path
import csv,hashlib,json,os,shutil,subprocess,time
BUNDLE=Path(__file__).resolve().parent
ROOT=Path(Path('/workspace/amd-round5-current-path.txt').read_text().strip())
SOURCE=BUNDLE/'source/tools/hipvs_bridge'
ENV={k:v for k,v in os.environ.items() if not k.startswith(('OB_CUVS_','OMP_','KMP_','GOMP_')) and k!='LD_PRELOAD'}
RESULTS=[]
def run(label,cmd,extra=None,expected=0,timeout=900):
    start=time.monotonic();print('RUN',label,flush=True)
    with (ROOT/(label+'.log')).open('w') as f:
        try:rc=subprocess.run(cmd,env=dict(ENV,**(extra or {})),stdout=f,stderr=subprocess.STDOUT,timeout=timeout).returncode
        except subprocess.TimeoutExpired:rc=124
    RESULTS.append(dict(label=label,exit_code=rc,seconds=time.monotonic()-start,expected=expected))
    (ROOT/'extra-results.json').write_text(json.dumps(RESULTS,indent=2))
    print('END',RESULTS[-1],flush=True)
    if expected=='nonzero':assert rc not in (0,124),label
    else:assert rc==expected,label
    return rc

def main():
    deadline=time.monotonic()+1800
    while time.monotonic()<deadline:
        last=ROOT/'sql-round5-round4-driver-results.json'
        if last.exists():
            report=json.loads(last.read_text());assert all(x['exit_code']==0 for x in report)
            break
        time.sleep(5)
    else:raise RuntimeError('SQL sequence has not finished; do not overlap GPU/compile work')
    old=ROOT/'old-architecture-source';shutil.copytree(SOURCE,old)
    shutil.copyfile(BUNDLE/'old-round4-build.sh',old/'build.sh')
    # Reproduce an unsupported auto-discovered target. This is a controlled
    # compiler portability test, not evidence of the platform's actual cause.
    hidden={'HCC_AMDGPU_TARGET':'gfx000','ROCR_VISIBLE_DEVICES':'-1','HIP_VISIBLE_DEVICES':'-1','HIPCC_VERBOSE':'7'}
    run('old-auto-target-gfx000',['bash',str(old/'build.sh'),str(ROOT/'bridge-old-auto/libseekdb_cuvs_bridge.so')],hidden,expected='nonzero')
    run('new-explicit-target-hidden-gpu',['bash',str(SOURCE/'build.sh'),str(ROOT/'bridge-explicit-hidden/libseekdb_cuvs_bridge.so')],hidden)
    run('new-offload-object',['/opt/rocm/lib/llvm/bin/llvm-objdump','--offloading',str(ROOT/'bridge-explicit-hidden/libseekdb_cuvs_bridge.so')])
    bridge=ROOT/'bridge-candidate'
    ld={'LD_LIBRARY_PATH':str(bridge)+':/opt/hipvs/lib:/opt/rocm/lib:/opt/rocm/lib/llvm/lib'}
    for label,dim,data in [('sift',128,'public-sift250k-4096'),('gaussian',256,'gaussian256'),('clustered',256,'clustered256')]:
        run('paired-bridge-'+label,['python3',str(SOURCE/'fullscale_compare.py'),'--bench',str(bridge/'bench_cagra'),'--baseline-bench',str(bridge/'bench_cagra'),'--bridge-dir',str(bridge),'--baseline-bridge-dir',str(ROOT/'binaries/candidate'),'--data-dir',str(ROOT/data),'--dim',str(dim),'--dataset-label','local '+label,'--output',str(ROOT/('paired-'+label)),'--prepared-dir',str(ROOT/(label+'-reference/reference'))],{'OPENBLAS_NUM_THREADS':'16','OMP_NUM_THREADS':'16'})
    run('gpu-profiler',['/opt/rocm/bin/rocprofv3','--kernel-trace','--hip-trace','--output-format','csv','--output-directory',str(ROOT/'profiler'),'--',str(bridge/'test_search_workspace')],ld)
    files={str(p.relative_to(ROOT)):dict(bytes=p.stat().st_size,sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in (ROOT/'profiler').rglob('*') if p.is_file()}
    assert files,'profiler produced no files'
    (ROOT/'profiler-files.json').write_text(json.dumps(files,indent=2))
    (ROOT/'extra.complete').write_text('complete\n')
    print('EXTRA_COMPLETE',flush=True)

if __name__=='__main__':
    try:main()
    finally:subprocess.run(['python3',str(BUNDLE/'checkpoint_round5.py')],check=True)
