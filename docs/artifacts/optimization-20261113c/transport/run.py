import importlib.util,json,subprocess,statistics
from pathlib import Path
root=Path(__file__).resolve().parent;repo=root.parent.parent/'repo'
meta=json.loads((root/'build.json').read_text());build=Path(meta['path'])
spec=importlib.util.spec_from_file_location('protocol',repo/'tests/benchmark_protocol.py')
protocol=importlib.util.module_from_spec(spec);spec.loader.exec_module(protocol)
records=[];checks={}
for name in meta['variants']:
    p=subprocess.run(['python3',str(repo/'tests/stdio_regression.py'),'--command',json.dumps([str(build/name),'--data','{data_dir}'])],capture_output=True,text=True)
    checks[name]={'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
    assert p.returncode==0,checks[name]
for iteration,seed in enumerate((8181,8182,8183)):
    prepared=protocol.workload(seed,10000,1000)
    names=list(meta['variants'])
    if iteration%2:names.reverse()
    for name in names:
        result=protocol.run_version(name,str(build/name),False,seed,prepared)
        records.append(result)
        print(json.dumps({k:result[k] for k in ('variant','seed','write_seconds','query_seconds')}),flush=True)
summary={name:{m:statistics.median(r[m] for r in records if r['variant']==name) for m in ('write_seconds','query_seconds')} for name in meta['variants']}
(root/'results.json').write_text(json.dumps({'source_build':meta,'correctness':checks,'records':records,'medians':summary,'passed':True},indent=2))
print(json.dumps(summary),flush=True)
