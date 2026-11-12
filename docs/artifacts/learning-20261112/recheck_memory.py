"""Recheck the flagged seed with the observer outside the measured cgroup."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys

root=Path(__file__).resolve().parent
repo=root.parent/"repo"
context=json.loads((root/"release-context.json").read_bytes())
spec=importlib.util.spec_from_file_location("protocol_bench",repo/"tests/benchmark_protocol.py")
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
def external_metrics(self):
    identity=subprocess.check_output(["docker","inspect","--format","{{.Id}}",self.name],text=True).strip()
    assert re.fullmatch("[0-9a-f]{64}",identity)
    directory="/sys/fs/cgroup/docker/"+identity+"/"
    command=["docker","run","--rm","--network","none","--read-only","--cap-drop=ALL","--security-opt=no-new-privileges",
             "--cgroupns","host","--entrypoint","cat",context["image"]]+[directory+f for f in ("memory.peak","memory.current","memory.events","io.stat")]
    lines=subprocess.check_output(command,text=True).splitlines()
    io_start=next((i for i,line in enumerate(lines[2:],2) if re.match(r"\d+:\d+ ",line)),len(lines))
    return {"memory_peak_bytes":int(lines[0]),"memory_current_bytes":int(lines[1]),
            "memory_events":"\n".join(lines[2:io_start]),"io_stat":"\n".join(lines[io_start:]),
            "observer_scope":"Separate read-only helper cgroup; no docker exec inside database cgroup"}
module.Database.metrics=external_metrics
sys.argv=["benchmark_protocol.py","--docker","--baseline",context["baseline_image"],"--candidate",context["image"],
          "--seeds","6121,6121,6121","--output",str(root/"memory-recheck-raw.json")]
module.main()
report=json.loads((root/"memory-recheck-raw.json").read_bytes())
report["kind"]="flagged_seed_memory_recheck_external_observer"
report["limits"]="Three alternating pairs with identical seed 6121 and the same released binary. Observer reads sibling cgroup counters in a separate read-only helper, excluded from database M. Still local page-cache/accounting conditions, not official B/M. No source change and no platform attempt."
report["source_script_sha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
(root/"memory-recheck.json").write_text(json.dumps(report,indent=2))
print(json.dumps({"peaks":[{"variant":t["variant"],"write":t["write_metrics"]["memory_peak_bytes"],"query":t["query_metrics"]["memory_peak_bytes"]} for t in report["trials"]]}),flush=True)
