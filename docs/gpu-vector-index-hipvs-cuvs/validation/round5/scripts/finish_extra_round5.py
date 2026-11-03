#!/usr/bin/env python3
"""Finish diagnostics without replacing earlier failed experiment evidence."""
from pathlib import Path
import csv, hashlib, io, json, os, resource, subprocess, tarfile, time
from extra_validation_round5 import ROOT, BUNDLE, SOURCE, ENV, run, RESULTS

resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
RESULTS.extend(json.loads((ROOT/'extra-results.json').read_text()))
bridge = ROOT/'bridge-candidate'

def checkpoint():
    subprocess.run(['python3',str(BUNDLE/'checkpoint_round5.py')],check=True)

def runtime_probe(kind):
    library = ROOT/kind/'libseekdb_cuvs_bridge.so'
    env = dict(ENV, LD_LIBRARY_PATH=f'{library.parent}:/opt/hipvs/lib:/opt/rocm/lib:/opt/rocm/lib/llvm/lib',
               OB_CUVS_BUILD_TRACE='1')
    ldd = subprocess.run(['ldd',str(bridge/'test_search_workspace')],env=env,
                         text=True,capture_output=True,check=True)
    (ROOT/(kind+'-verified-ldd.log')).write_text(ldd.stdout+ldd.stderr)
    resolved = [line.split('=>',1)[1].split()[0] for line in ldd.stdout.splitlines()
                if 'libseekdb_cuvs_bridge.so' in line and '=>' in line]
    assert len(resolved)==1 and Path(resolved[0]).resolve()==library.resolve()
    start=time.monotonic()
    with (ROOT/(kind+'-verified-runtime.log')).open('w') as log:
        result=subprocess.run([str(bridge/'test_search_workspace')],env=env,
                              stdout=log,stderr=subprocess.STDOUT,timeout=60)
    detail=dict(library=str(library),sha256=hashlib.sha256(library.read_bytes()).hexdigest(),
                resolved=resolved,exit_code=result.returncode,seconds=time.monotonic()-start)
    (ROOT/(kind+'-verified-runtime.json')).write_text(json.dumps(detail,indent=2))
    print('VERIFIED_RUNTIME',detail,flush=True)
    if kind=='bridge-explicit-hidden':
        assert result.returncode==0
        assert 'search workspace PASS' in (ROOT/(kind+'-verified-runtime.log')).read_text()

try:
    for kind in ('bridge-old-auto','bridge-explicit-hidden'):
        runtime_probe(kind)
    checkpoint()
    for label,dim,data in [('sift',128,'public-sift250k-4096'),
                           ('gaussian',256,'gaussian256'),('clustered',256,'clustered256')]:
        run('paired-default-'+label,['python3',str(SOURCE/'fullscale_compare.py'),
            '--bench',str(bridge/'bench_cagra'),'--baseline-bench',str(bridge/'bench_cagra'),
            '--bridge-dir',str(bridge),'--baseline-bridge-dir',str(ROOT/'binaries/candidate'),
            '--data-dir',str(ROOT/data),'--dim',str(dim),'--dataset-label','local '+label,
            '--runtime-config','default','--output',str(ROOT/('paired-default-'+label)),
            '--prepared-dir',str(ROOT/(label+'-reference/reference'))])
        checkpoint()
    ld={'LD_LIBRARY_PATH':str(bridge)+':/opt/hipvs/lib:/opt/rocm/lib:/opt/rocm/lib/llvm/lib',
        'OB_CUVS_BUILD_TRACE':'1'}
    run('gpu-profiler',['/opt/rocm/bin/rocprofv3','--kernel-trace','--hip-trace',
        '--output-format','csv','--output-directory',str(ROOT/'profiler'),
        '--',str(bridge/'test_search_workspace')],ld)
    names=set();files={}
    for path in (ROOT/'profiler').rglob('*'):
        if not path.is_file():continue
        files[str(path.relative_to(ROOT))]=dict(bytes=path.stat().st_size,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        if path.suffix=='.csv':
            for row in csv.DictReader(path.open()):
                for key,value in row.items():
                    if key and 'kernel' in key.lower() and 'name' in key.lower() and value:names.add(value)
    assert files and names,'no recorded GPU kernels'
    assert any('search' in name.lower() for name in names),'no GPU search kernel found'
    (ROOT/'profiler-files.json').write_text(json.dumps(files,indent=2))
    (ROOT/'profiler-kernels.json').write_text(json.dumps(sorted(names),indent=2))
    # The unchanged database executables are already safely stored locally.
    # Save the new bridge and diagnostics as an independently hashed supplement.
    artifact_paths=[p for p in bridge.iterdir() if p.is_file()]
    manifest={str(p.relative_to(ROOT)):dict(bytes=p.stat().st_size,
        sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in artifact_paths}
    target=Path('/workspace/seekdb_hipvs_notebook/amd-round5-validated-bridge.tar.gz')
    payload=json.dumps(manifest,indent=2).encode()
    with tarfile.open(target,'w:gz') as out:
        for p in artifact_paths:out.add(p,arcname=str(p.relative_to(ROOT)),recursive=False)
        info=tarfile.TarInfo('manifest.json');info.size=len(payload);out.addfile(info,io.BytesIO(payload))
    (ROOT/'binary-supplement.json').write_text(json.dumps(dict(archive=target.name,
        bytes=target.stat().st_size,sha256=hashlib.sha256(target.read_bytes()).hexdigest(),files=manifest),indent=2))
    print('BINARY_SUPPLEMENT',hashlib.sha256(target.read_bytes()).hexdigest(),flush=True)
    (ROOT/'extra.complete').write_text('complete\n')
    print('EXTRA_COMPLETE',flush=True)
finally:
    checkpoint()
