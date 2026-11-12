import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import uuid
from datetime import datetime, timezone

here=Path(__file__).resolve().parent
old=here.parent/"learning-evidence/fresh-session/commit-uncertainty"
dest=here/"crash-retest"
dest.mkdir(exist_ok=False)
shutil.copyfile(old/"run_crash_checks.py",dest/"run_crash_checks.py")
plan=json.loads((old/"participant-plan-before-test.json").read_bytes())
plan["participant_reflection_as_received"]=(here/"transaction-reflection.txt").read_text()
plan["retest_note"]="Repeat the same actual kill cases on the optimized production image after the participant corrected explicit versus autocommit expectations and distinguished process death from restart truncation."
plan["captured_at_utc"]=datetime.now(timezone.utc).isoformat()
plan_raw=(json.dumps(plan,ensure_ascii=False,indent=2)+"\n").encode()
(dest/"participant-plan-before-test.json").write_bytes(plan_raw)
image=subprocess.check_output(["docker","image","inspect","minivectordb:performance-final-20261112","--format","{{.Id}}"],text=True).strip()
name="mvdb-perf-export-"+uuid.uuid4().hex
subprocess.run(["docker","create","--name",name,image],check=True,stdout=subprocess.DEVNULL)
try:subprocess.run(["docker","cp",name+":/usr/local/bin/minivectordb",str(dest/"minivectordb-linux")],check=True)
finally:subprocess.run(["docker","rm",name],check=True,stdout=subprocess.DEVNULL)
context={"docker_image_inspect_id":image,"binary_sha256":hashlib.sha256((dest/"minivectordb-linux").read_bytes()).hexdigest(),
         "participant_plan_sha256":hashlib.sha256(plan_raw).hexdigest(),"source_base_commit":"053891820923d4b7f015fadbab747625599b09eb",
         "runtime_diff_sha256":hashlib.sha256(subprocess.check_output(["git","diff","--","src","tools","Dockerfile"],cwd=here.parent/"repo")).hexdigest()}
(dest/"binary-context.json").write_text(json.dumps(context,ensure_ascii=False,indent=2))
print(json.dumps(context),flush=True)
