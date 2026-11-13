"""Final frozen Docker validation; never launches a formal platform evaluation."""
import hashlib,json,subprocess,shutil,uuid,statistics
from pathlib import Path
from datetime import datetime,timezone
root=Path(__file__).resolve().parent;repo=root.parent/'repo'
image=subprocess.check_output(['docker','image','inspect','minivectordb:release-20261113c','--format','{{.Id}}'],text=True).strip()
baseline='sha256:67f2c2ef38b0e17f888051fa26bfa62a60ca99b512b8ab963cf81c799decefc0'
current='sha256:a3a4bbec2f604f4bca92498ade4becef8ed30cd325b884aa9f22465c28285485'
def sha(raw):return hashlib.sha256(raw).hexdigest()
paths=['Dockerfile','CMakeLists.txt']+[str(p.relative_to(repo)) for d in ('src','tools','tests','third_party') for p in (repo/d).rglob('*') if p.is_file() and '__pycache__' not in str(p)]
manifest={p:sha((repo/p).read_bytes()) for p in sorted(paths)}
context={'base_commit':'65528018bb2a5f761a317fe764f75a4b17d8fdc3','best_reported_performance_commit':'c4936141c7c308bfd8f82f4bcee22e3762e6dc5d','baseline_image':baseline,'current_image':current,'image':image,'source_sha256':manifest,'started_at':datetime.now(timezone.utc).isoformat(),'formal_platform_attempts_used_by_agent':0,'optimization_authorship':'Agent independent implementation/testing; participant Q&A is not performance-design input'}
(root/'release-context.json').write_text(json.dumps(context,indent=2))
def run(label,cmd):
 p=subprocess.run(cmd,cwd=repo,capture_output=True,text=True)
 result={'label':label,'command':cmd,'exit_code':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
 (root/(label+'.json')).write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
 assert p.returncode==0,label
 return result
run('release-core-and-parser',['docker','run','--rm','--network','none','--cpus','2','--memory','256m','--memory-swap','256m','--entrypoint','/bin/sh',image,'-c','core_tests --data-root /data/tests && parser_tests && query_regression /data/query'])
run('release-resource',['docker','run','--rm','--network','none','--cpus','2','--memory','128m','--memory-swap','128m','--entrypoint','/bin/sh',image,'-c','resource_test /data/resource && cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events /sys/fs/cgroup/io.stat'])
run('release-official-public',['python3','protocol_check/run.py','--image',image,'--output',str(root/'official-public-release')])
dest=root/'crash-release';dest.mkdir(exist_ok=False);old=root.parent/'perf-20261112/crash-release'
for name in ('run_crash_checks.py','participant-plan-before-test.json'):shutil.copyfile(old/name,dest/name)
name='mvdb-release-export-'+uuid.uuid4().hex
subprocess.run(['docker','create','--name',name,image],check=True,stdout=subprocess.DEVNULL)
try:subprocess.run(['docker','cp',name+':/usr/local/bin/minivectordb',str(dest/'minivectordb-linux')],check=True)
finally:subprocess.run(['docker','rm',name],check=True,stdout=subprocess.DEVNULL)
(dest/'minivectordb-linux').chmod(0o755);binary=sha((dest/'minivectordb-linux').read_bytes())
(dest/'binary-context.json').write_text(json.dumps({'docker_image_inspect_id':image,'binary_sha256':binary,'participant_plan_sha256':sha((dest/'participant-plan-before-test.json').read_bytes()),'source_context':'../release-context.json','rerun_scope':'Agent correctness regression only, not a learning interaction'},indent=2))
run('release-stdio',['python3','tests/stdio_regression.py','--command',json.dumps([str(dest/'minivectordb-linux'),'--data','{data_dir}'])])
run('release-crash',['python3',str(dest/'run_crash_checks.py')])
run('release-material',['python3','tests/check_material.py'])
assert manifest=={p:sha((repo/p).read_bytes()) for p in sorted(paths)}
assert not subprocess.check_output(['git','diff','f4d4e26653af823a7601668802f80e374ad6643c','--','STDIO_PROTOCOL.md','mysqltest','protocol_check'],cwd=repo)
context.update({'passed_correctness':True,'binary_sha256':binary,'official_files_unchanged':49,'correctness_ended_at':datetime.now(timezone.utc).isoformat()})
(root/'release-context.json').write_text(json.dumps(context,indent=2))
# All compilers, regression processes and other benchmarks must have stopped.
run('release-spec-best-receipt',['python3','tests/benchmark_spec.py','--baseline',baseline,'--candidate',image,'--seeds','8491,8492,8493','--output',str(root/'release-spec-best.json')])
run('release-spec-current-receipt',['python3','tests/benchmark_spec.py','--baseline',current,'--candidate',image,'--seeds','8494,8495,8496','--output',str(root/'release-spec-current.json')])
report={'kind':'local_core_not_official','trials':[],'passed':False};images={'best_baseline':baseline,'current':current,'candidate':image}
for iteration,seed in enumerate(range(8591,8594)):
 order=list(images)
 if iteration%2:order.reverse()
 for label in order:
  cmd=['docker','run','--rm','--network','none','--cpus','2','--memory','512m','--memory-swap','512m','--entrypoint','core_benchmark',images[label],'--seed',str(seed)]
  p=subprocess.run(cmd,capture_output=True,text=True,check=True);result=json.loads(p.stdout)
  report['trials'].append({'variant':label,'image':images[label],'command':cmd,'result':result});print(json.dumps({'variant':label,**result}),flush=True)
report['median']={label:{k:statistics.median(t['result'][k] for t in report['trials'] if t['variant']==label) for k in ('write_seconds','query_seconds')} for label in images};report['passed']=True
(root/'release-core-three.json').write_text(json.dumps(report,indent=2))
assert manifest=={p:sha((repo/p).read_bytes()) for p in sorted(paths)}
context.update({'passed':True,'ended_at':datetime.now(timezone.utc).isoformat()});(root/'release-context.json').write_text(json.dumps(context,indent=2))
print(json.dumps({'passed':True,'core_median':report['median'],'image':image,'binary_sha256':binary}),flush=True)
