#!/usr/bin/env python3
"""Preserve the successful old compile, inspect actual targets and test runtime."""
from pathlib import Path
import hashlib,json,os,resource,subprocess,time
from extra_validation_round5 import ROOT,BUNDLE,SOURCE,ENV,run,RESULTS
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
RESULTS.extend(json.loads((ROOT/'extra-results.json').read_text()))
hidden={'HCC_AMDGPU_TARGET':'gfx000','ROCR_VISIBLE_DEVICES':'-1','HIP_VISIBLE_DEVICES':'-1','HIPCC_VERBOSE':'7'}
try:
    run('old-hidden-offload-object',['/opt/rocm/lib/llvm/bin/llvm-objdump','--offloading',str(ROOT/'bridge-old-auto/libseekdb_cuvs_bridge.so')])
    run('new-explicit-target-hidden-gpu',['bash',str(SOURCE/'build.sh'),str(ROOT/'bridge-explicit-hidden/libseekdb_cuvs_bridge.so')],hidden)
    run('new-offload-object',['/opt/rocm/lib/llvm/bin/llvm-objdump','--offloading',str(ROOT/'bridge-explicit-hidden/libseekdb_cuvs_bridge.so')])
    bridge=ROOT/'bridge-candidate'
    for kind in ('bridge-old-auto','bridge-explicit-hidden'):
        ld={'LD_LIBRARY_PATH':str(ROOT/kind)+':/opt/hipvs/lib:/opt/rocm/lib:/opt/rocm/lib/llvm/lib'}
        label=kind+'-visible-gpu-runtime';started=time.monotonic()
        with (ROOT/(label+'.log')).open('w') as f:
            p=subprocess.run([str(bridge/'test_search_workspace')],env=dict(ENV,**ld),stdout=f,stderr=subprocess.STDOUT,timeout=60)
        RESULTS.append(dict(label=label,exit_code=p.returncode,seconds=time.monotonic()-started,note='Both successful and failed old-runtime outcomes are diagnostic, not an assumed platform cause.'))
        (ROOT/'extra-results.json').write_text(json.dumps(RESULTS,indent=2))
        print('RUNTIME',kind,p.returncode,flush=True)
        if kind=='bridge-explicit-hidden':assert p.returncode==0
    for label,dim,data in [('sift',128,'public-sift250k-4096'),('gaussian',256,'gaussian256'),('clustered',256,'clustered256')]:
        run('paired-bridge-'+label,['python3',str(SOURCE/'fullscale_compare.py'),'--bench',str(bridge/'bench_cagra'),'--baseline-bench',str(bridge/'bench_cagra'),'--bridge-dir',str(bridge),'--baseline-bridge-dir',str(ROOT/'binaries/candidate'),'--data-dir',str(ROOT/data),'--dim',str(dim),'--dataset-label','local '+label,'--output',str(ROOT/('paired-'+label)),'--prepared-dir',str(ROOT/(label+'-reference/reference'))],{'OPENBLAS_NUM_THREADS':'16','OMP_NUM_THREADS':'16'})
    ld={'LD_LIBRARY_PATH':str(bridge)+':/opt/hipvs/lib:/opt/rocm/lib:/opt/rocm/lib/llvm/lib'}
    run('gpu-profiler',['/opt/rocm/bin/rocprofv3','--kernel-trace','--hip-trace','--output-format','csv','--output-directory',str(ROOT/'profiler'),'--',str(bridge/'test_search_workspace')],ld)
    files={str(p.relative_to(ROOT)):dict(bytes=p.stat().st_size,sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in (ROOT/'profiler').rglob('*') if p.is_file()}
    assert files
    (ROOT/'profiler-files.json').write_text(json.dumps(files,indent=2))
    (ROOT/'extra.complete').write_text('complete\n')
    print('EXTRA_COMPLETE',flush=True)
finally:subprocess.run(['python3',str(BUNDLE/'checkpoint_round5.py')],check=True)
