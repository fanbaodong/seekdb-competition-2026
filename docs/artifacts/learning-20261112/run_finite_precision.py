import hashlib
import json
import pathlib
import subprocess
import tempfile
from datetime import datetime, timezone
import numpy as np

root=pathlib.Path(__file__).resolve().parent
repo=root.parent/"repo"
native=pathlib.Path("/tmp/mvdb-performance-20261112")
binary=native/"final-candidate/minivectordb"
report={"kind":"finite_precision_retest","started_at":datetime.now(timezone.utc).isoformat(),
        "participant_example":(root/"precision-finite-answer.txt").read_text(),
        "participant_bound_revision":(root/"precision-bound-answer.txt").read_text(),
        "binary_sha256":hashlib.sha256(binary.read_bytes()).hexdigest(),"cases":[]}
(root/"finite-precision-before.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
subprocess.run(["g++","-std=c++17","-O3","-I"+str(repo/"src"),str(root/"fixed_margin_counterexample.cpp"),"-o",str(native/"margin-counterexample")],check=True)
counter=json.loads(subprocess.check_output([str(native/"margin-counterexample")],text=True))
report["agent_designed_fixed_margin_counterexample"]=counter
for dim in (2,32,128,4096):
    directory=tempfile.mkdtemp(prefix="mvdb-finite-precision-")
    p=subprocess.Popen([str(binary),"--data",directory],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    assert json.loads(p.stdout.readline())=={"type":"ready"}
    transcript=[]
    def sql(text):
        req={"id":len(transcript),"op":"execute","sql":text}
        p.stdin.write(json.dumps(req)+"\n");p.stdin.flush()
        res=json.loads(p.stdout.readline());transcript.append({"request":req,"response":res});assert res["ok"];return res
    if dim<4096:
        a=np.zeros(dim,dtype=np.float32);a[0]=2**63;a[1]=2**50
        b=np.zeros(dim,dtype=np.float32);b[0]=2**63
    else:
        a=np.zeros(dim,dtype=np.float32);a[0]=counter["heap_vector_first"]
        b=np.zeros(dim,dtype=np.float32);b[0]=1;b[16::16]=counter["candidate_small_coordinate"]
    def literal(v):return "'["+",".join(format(float(x),".9g") for x in v)+"]'"
    sql(f"CREATE TABLE t(id BIGINT PRIMARY KEY,v VECTOR({dim}));")
    sql("INSERT INTO t VALUES (1,"+literal(a)+"),(2,"+literal(b)+");")
    query="SELECT id,L2_DISTANCE(v,"+literal(np.zeros(dim,dtype=np.float32))+") AS d FROM t ORDER BY d LIMIT 2;"
    response=sql(query);assert [row[0] for row in response["rows"]]==[2,1]
    for _ in range(3):
        top=sql(query.replace("LIMIT 2","LIMIT 1"));assert top["rows"][0][0]==2
    exact=np.sum(np.stack([a,b]).astype(np.float64)**2,axis=1)
    if dim<4096:
        rough=np.sum(np.stack([a,b])**2,axis=1,dtype=np.float32)
        assert np.all(np.isfinite(rough)) and rough[0]==rough[1] and exact[0]>exact[1]
    report["cases"].append({"dimensions":dim,"expected_ids":[2,1],"actual_rows":response["rows"],"queries":4,
                            "transcript":transcript,"passed":True,"authorship":"User power-of-two example, padded by Agent" if dim<4096 else "Agent constructed an additional long-sum counterexample to the user's fixed 1e-5 margin"})
    p.stdin.close();assert p.wait(timeout=10)==0
report["passed"]=True
(root/"finite-precision-result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps({"passed":True,"dimensions":[2,32,128,4096],"actual_ids":[2,1],"fixed_margin_counterexample":counter}),flush=True)
