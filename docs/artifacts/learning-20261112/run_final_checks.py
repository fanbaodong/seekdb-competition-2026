import json,subprocess,pathlib,concurrent.futures
root=pathlib.Path(__file__).resolve().parent
checks=[["core-and-parser",["docker","run","--rm","--network","none","--cpus","2","--memory","256m","--memory-swap","256m","--entrypoint","/bin/sh","sha256:e1f3d6e12d5ff224fbcc007c6530a97ebe8a3f20eac75caecad603e5fb6deb65","-c","core_tests --data-root /data/tests && parser_tests && query_regression /data/query"]],["resource",["docker","run","--rm","--network","none","--cpus","2","--memory","128m","--memory-swap","128m","--entrypoint","/bin/sh","sha256:e1f3d6e12d5ff224fbcc007c6530a97ebe8a3f20eac75caecad603e5fb6deb65","-c","resource_test /data/resource && cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events /sys/fs/cgroup/io.stat"]],["binary-sha",["docker","run","--rm","--network","none","--entrypoint","sha256sum","sha256:e1f3d6e12d5ff224fbcc007c6530a97ebe8a3f20eac75caecad603e5fb6deb65","/usr/local/bin/minivectordb"]]]
def run(item):
 name,command=item
 p=subprocess.run(command,capture_output=True,text=True)
 result={'name':name,'command':command,'exit_code':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
 (root/(name+'-final.json')).write_text(json.dumps(result,indent=2))
 return result
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
 for result in pool.map(run,checks):
  print(json.dumps(result),flush=True)
  assert result['exit_code']==0
