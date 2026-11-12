import json
from pathlib import Path
import statistics
import subprocess

root=Path(__file__).resolve().parent
images={"baseline":"sha256:7356cd9f9f9dc6adda55f91e41b234a2848de2a51fe8ff9d83b10bfc60ba98f4",
        "candidate":"sha256:67f2c2ef38b0e17f888051fa26bfa62a60ca99b512b8ab963cf81c799decefc0"}
report={"kind":"local_core_comparison_not_official","trials":[],"passed":False}
for iteration,seed in enumerate(range(6117,6122)):
    for label in (["baseline","candidate"] if iteration%2==0 else ["candidate","baseline"]):
        command=["docker","run","--rm","--network","none","--cpus","2","--memory","512m","--memory-swap","512m","--entrypoint","core_benchmark",images[label],"--seed",str(seed)]
        result=subprocess.run(command,check=True,capture_output=True,text=True)
        output=json.loads(result.stdout)
        report["trials"].append({"variant":label,"image":images[label],"command":command,"result":output})
        print(json.dumps({"variant":label,**output}),flush=True)
report["median"]={label:{key:statistics.median(row["result"][key] for row in report["trials"] if row["variant"]==label) for key in ("write_seconds","query_seconds")} for label in images}
report["passed"]=True
(root/"release-core-five.json").write_text(json.dumps(report,indent=2))
print(json.dumps({"passed":True,"median":report["median"]}),flush=True)
