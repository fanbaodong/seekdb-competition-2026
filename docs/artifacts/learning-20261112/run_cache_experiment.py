"""Record genuine predictions first; isolate cache and run participant SQL cases."""
import hashlib
import json
import pathlib
import subprocess
import tempfile
import argparse
from datetime import datetime, timezone

root = pathlib.Path(__file__).resolve().parent
args=argparse.ArgumentParser()
args.add_argument("--label",default="two-hit")
args=args.parse_args()
result_path=root/("cache-experiment-"+args.label+".json")
assert not result_path.exists()
repo = root.parent / "repo"
native = pathlib.Path("/tmp/mvdb-performance-20261112")
out = {"kind": "agent_implemented_participant_cache_plan", "at": datetime.now(timezone.utc).isoformat(),
       "prediction": (root / "cache-prediction.txt").read_text(),
       "adjustment": "Original cat BIGINT with a/b is tested as an error first. Intended sequence then uses cat VARCHAR(1), an explicitly Agent-made schema correction.",
       "measurement_scope": "Native Linux Engine API timings, not official protocol/cgroup scores. Cache and no-cache executables differ only in the cached_scan call. All distance and parsing optimizations are shared.",
       "source_sha256": hashlib.sha256((repo / "src/engine.cpp").read_bytes()).hexdigest()}
out["participant_revision"]=(root/"cache-reflection.txt").read_text()
out["warming_note"]="Each result is checked three times before the next mutation: probation, construction, then a cache hit. This is necessary after adopting second-use admission."
(root / ("cache-before-"+args.label+".json")).write_text(json.dumps(out, ensure_ascii=False, indent=2))

def run_cases(exe):
    directory = tempfile.mkdtemp(prefix="mvdb-cache-case-")
    process = subprocess.Popen([str(exe), "--data", directory], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    ready = json.loads(process.stdout.readline())
    assert ready == {"type": "ready"}
    transcript = []
    def sql(text, expected=None, error=None):
        request = {"id": len(transcript)+1, "op": "execute", "sql": text}
        process.stdin.write(json.dumps(request)+"\n");process.stdin.flush()
        response = json.loads(process.stdout.readline())
        transcript.append({"request":request,"response":response})
        if error:
            assert not response["ok"] and response["error"]["code"] == error
        else:
            assert response["ok"]
            if expected is not None:
                assert response["rows"] == expected, response
        return response
    sql("CREATE TABLE bad (id BIGINT PRIMARY KEY, cat BIGINT, v VECTOR(2));")
    sql("INSERT INTO bad VALUES (1,'a','[0,0]');", error="TYPE")
    sql("CREATE TABLE t (id BIGINT PRIMARY KEY, cat VARCHAR(1), v VECTOR(2));")
    sql("INSERT INTO t VALUES (1,'a','[0,0]'),(2,'a','[3,0]'),(3,'b','[1,0]'),(4,'a','[4,0]');")
    query="SELECT id,L2_DISTANCE(v,'[0,0]') AS d FROM t WHERE cat='a' ORDER BY d LIMIT 3;"
    def queries(expected):
        for _ in range(3):sql(query,expected)
    queries([[1,0],[2,3],[4,4]])
    sql("UPDATE t SET v='[5,0]' WHERE id=2;");queries([[1,0],[4,4],[2,5]])
    sql("BEGIN;");sql("UPDATE t SET cat='b' WHERE id=4;");queries([[1,0],[2,5]])
    sql("ROLLBACK;");queries([[1,0],[4,4],[2,5]])
    sql("INSERT INTO t VALUES (5,'a','[0.5,0]');");queries([[1,0],[5,0.5],[4,4]])
    process.stdin.close();assert process.wait(timeout=10)==0
    return {"passed":True,"transcript":transcript,"data_directory":directory}

out["participant_sequence"] = run_cases(native / "final-candidate/minivectordb")
source=(repo / "src/engine.cpp").read_text()
call="scan=cached_scan(q.table,t,predicates);"
assert source.count(call)==1
no_cache=native / "no-cache.cpp";no_cache.write_text(source.replace(call, "scan=nullptr;"))
for label,engine in (("cache",repo / "src/engine.cpp"),("no_cache",no_cache)):
    target=native / ("cache-workload-"+label)
    command=["g++","-std=c++17","-O3","-DNDEBUG","-I"+str(repo / "src"),str(root / "cache_workload.cpp"),str(engine),"-o",str(target)]
    subprocess.run(command,check=True)
out["trials"]=[]
for round_number in range(3):
    for label in (["cache","no_cache"] if round_number%2==0 else ["no_cache","cache"]):
        process=subprocess.run([str(native / ("cache-workload-"+label)),str(native / ("cache-load-"+label))],check=True,capture_output=True,text=True)
        parsed=[json.loads(line) for line in process.stdout.splitlines()]
        out["trials"].append({"round":round_number,"variant":label,"results":parsed})
        print(json.dumps(out["trials"][-1]),flush=True)
out["passed"]=True
result_path.write_text(json.dumps(out,ensure_ascii=False,indent=2))
print("CACHE_EXPERIMENT PASS",flush=True)
