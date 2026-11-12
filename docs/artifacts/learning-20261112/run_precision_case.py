"""Real JSONL queries for the participant's float-square overflow example."""
import json
import pathlib
import subprocess
import tempfile
import hashlib
from datetime import datetime, timezone
import numpy as np

root=pathlib.Path(__file__).resolve().parent
binary=pathlib.Path("/tmp/mvdb-performance-20261112/final-candidate/minivectordb")
report={"kind":"participant_float32_overflow_counterexample","started_at":datetime.now(timezone.utc).isoformat(),
        "prediction":(root/"precision-prediction.txt").read_text(),
        "agent_transfer":"Participant supplied VECTOR(2). Agent also pads 30 zero coordinates to exercise the SIMD screening path, which starts at 32 dimensions.",
        "binary_sha256":hashlib.sha256(binary.read_bytes()).hexdigest(),"cases":[]}
(root/"precision-before-test.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
for dim in (2,32,128):
    directory=tempfile.mkdtemp(prefix="mvdb-precision-case-")
    process=subprocess.Popen([str(binary),"--data",directory],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    assert json.loads(process.stdout.readline())=={"type":"ready"}
    transcript=[]
    def sql(text,mode="exact"):
        request={"id":len(transcript),"op":"execute","sql":text,"search_mode":mode}
        process.stdin.write(json.dumps(request)+"\n");process.stdin.flush()
        response=json.loads(process.stdout.readline());transcript.append({"request":request,"response":response})
        assert response["ok"], response
        return response
    def literal(first):return "'["+str(first)+",0"*(dim-1)+"]'"
    sql(f"CREATE TABLE t(id BIGINT PRIMARY KEY,v VECTOR({dim}));")
    sql("INSERT INTO t VALUES (1,"+literal("2.0e19")+"),(2,"+literal("1.9e19")+");")
    q="SELECT id,L2_DISTANCE(v,"+literal(0)+") AS d FROM t ORDER BY d LIMIT 1;"
    for mode in ("exact","ann"):
        for _ in range(3):
            result=sql(q,mode)
            assert result["rows"][0][0]==2
            assert result["rows"][0][1]==float(np.float32(1.9e19))
    with np.errstate(over="ignore"):
        rough=[np.float32(x)*np.float32(x) for x in (2.0e19,1.9e19)]
    assert all(np.isinf(x) for x in rough)
    naive=sorted([(float(d),i) for d,i in zip(rough,(1,2))])[0][1]
    assert naive==1
    report["cases"].append({"dimensions":dim,"naive_float32_distances":[str(x) for x in rough],"naive_top1":naive,
                            "actual_top1":2,"distance_uses_stored_float32":float(np.float32(1.9e19)),"transcript":transcript,"passed":True})
    process.stdin.close();assert process.wait(timeout=10)==0
report["passed"]=True
(root/"precision-case-result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps({"passed":True,"dimensions":[2,32,128],"actual_top1":2,"naive_float_top1":1,"queries":18}),flush=True)
