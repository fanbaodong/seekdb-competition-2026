"""Freeze source/image identities and validate without consuming a formal attempt."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import uuid
from datetime import datetime, timezone

root=Path(__file__).resolve().parent
repo=root.parent/"repo"
image=subprocess.check_output(["docker","image","inspect","minivectordb:release-20261112","--format","{{.Id}}"],text=True).strip()
baseline="sha256:7356cd9f9f9dc6adda55f91e41b234a2848de2a51fe8ff9d83b10bfc60ba98f4"
def sha(raw):return hashlib.sha256(raw).hexdigest()
paths=["Dockerfile","CMakeLists.txt"]+[str(p.relative_to(repo)).replace("\\","/") for folder in ("src","tools","tests","third_party") for p in (repo/folder).rglob("*") if p.is_file() and "__pycache__" not in str(p)]
manifest={p:sha((repo/p).read_bytes()) for p in sorted(paths)}
context={"image":image,"baseline_image":baseline,"base_commit":"053891820923d4b7f015fadbab747625599b09eb","source_sha256":manifest,
         "official_package_commit":"f4d4e26653af823a7601668802f80e374ad6643c","started_at":datetime.now(timezone.utc).isoformat(),"formal_platform_attempts_used_by_agent":0}
(root/"release-context.json").write_text(json.dumps(context,indent=2))
def run(label,command):
    p=subprocess.run(command,cwd=repo,capture_output=True,text=True)
    result={"label":label,"command":command,"exit_code":p.returncode,"stdout":p.stdout,"stderr":p.stderr}
    (root/(label+".json")).write_text(json.dumps(result,indent=2))
    print(json.dumps(result),flush=True)
    assert p.returncode==0,label
    return result
run("release-core-and-parser",["docker","run","--rm","--network","none","--cpus","2","--memory","256m","--memory-swap","256m","--entrypoint","/bin/sh",image,"-c","core_tests --data-root /data/tests && parser_tests && query_regression /data/query"])
run("release-resource",["docker","run","--rm","--network","none","--cpus","2","--memory","128m","--memory-swap","128m","--entrypoint","/bin/sh",image,"-c","resource_test /data/resource && cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events /sys/fs/cgroup/io.stat"])
run("release-official-public",["python3","protocol_check/run.py","--image",image,"--output",str(root/"official-public-release")])
dest=root/"crash-release";dest.mkdir(exist_ok=False)
old=root/"crash-retest"
for filename in ("run_crash_checks.py","participant-plan-before-test.json"):
    shutil.copyfile(old/filename,dest/filename)
name="mvdb-release-export-"+uuid.uuid4().hex
subprocess.run(["docker","create","--name",name,image],check=True,stdout=subprocess.DEVNULL)
try:subprocess.run(["docker","cp",name+":/usr/local/bin/minivectordb",str(dest/"minivectordb-linux")],check=True)
finally:subprocess.run(["docker","rm",name],check=True,stdout=subprocess.DEVNULL)
(dest/"minivectordb-linux").chmod(0o755)
binary_hash=sha((dest/"minivectordb-linux").read_bytes())
(dest/"binary-context.json").write_text(json.dumps({"docker_image_inspect_id":image,"binary_sha256":binary_hash,
       "participant_plan_sha256":sha((dest/"participant-plan-before-test.json").read_bytes()),"source_context":"../release-context.json"},indent=2))
run("release-stdio",["python3","tests/stdio_regression.py","--command",json.dumps([str(dest/"minivectordb-linux"),"--data","{data_dir}"])])
run("release-crash",["python3",str(dest/"run_crash_checks.py")])
run("release-protocol-five-receipt",["python3","tests/benchmark_protocol.py","--docker","--baseline",baseline,"--candidate",image,"--seeds","6117,6118,6119,6120,6121","--output",str(root/"release-protocol-five.json")])
core_script=(root/"run_core_comparison.py").read_text().replace("sha256:e1f3d6e12d5ff224fbcc007c6530a97ebe8a3f20eac75caecad603e5fb6deb65",image).replace("core-final-five.json","release-core-five.json")
(root/"run_release_core.py").write_text(core_script)
run("release-core-five-receipt",["python3",str(root/"run_release_core.py")])
assert manifest=={p:sha((repo/p).read_bytes()) for p in sorted(paths)},"source changed during verification"
assert not subprocess.check_output(["git","diff","f4d4e26653af823a7601668802f80e374ad6643c","--","STDIO_PROTOCOL.md","mysqltest","protocol_check"],cwd=repo)
context.update({"passed":True,"binary_sha256":binary_hash,"official_files_unchanged":49,"ended_at":datetime.now(timezone.utc).isoformat()})
(root/"release-context.json").write_text(json.dumps(context,indent=2))
print(json.dumps({"passed":True,"image":image,"binary_sha256":binary_hash}),flush=True)
