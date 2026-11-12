"""Deliberately remove one invalidation in disposable source copies, not production."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

root=Path(__file__).resolve().parent
repo=root.parent/"repo"
native=Path("/tmp/mvdb-performance-20261112")
source=(repo/"src/engine.cpp").read_text()
needle="if(!std::holds_alternative<Select>(s)){scan_cache.clear();"
assert source.count(needle)==1
records=[]
for omitted in ("Update","Rollback"):
    mutant=native/("cache-mutant-"+omitted+".cpp")
    mutant.write_text(source.replace(needle,"if(!std::holds_alternative<Select>(s)&&!std::holds_alternative<"+omitted+">(s)){scan_cache.clear();"))
    executable=native/("cache-mutant-"+omitted)
    subprocess.run(["g++","-std=c++17","-O3","-DNDEBUG","-I"+str(repo/"src"),"-I"+str(repo/"third_party"),str(mutant),str(native/"final-candidate/parser.o"),str(repo/"tools/stdio_runner.cpp"),"-o",str(executable)],check=True)
    directory=tempfile.mkdtemp(prefix="mvdb-cache-mutant-")
    p=subprocess.Popen([str(executable),"--data",directory],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    assert json.loads(p.stdout.readline())=={"type":"ready"}
    transcript=[];mismatch=None
    def sql(text,expect=None):
        global mismatch
        req={"id":len(transcript),"op":"execute","sql":text};p.stdin.write(json.dumps(req)+"\n");p.stdin.flush()
        raw=p.stdout.readline();res=json.loads(raw) if raw else {"unexpected_eof":True}
        transcript.append({"request":req,"response":res,"expected_rows":expect})
        if not res.get("ok") or (expect is not None and res.get("rows")!=expect):
            mismatch=transcript[-1]
            return False
        return True
    try:
        sql("CREATE TABLE t(id BIGINT PRIMARY KEY,cat VARCHAR(1),v VECTOR(2));")
        sql("INSERT INTO t VALUES(1,'a','[0,0]'),(2,'a','[3,0]'),(3,'b','[1,0]'),(4,'a','[4,0]');")
        q="SELECT id,L2_DISTANCE(v,'[0,0]') AS d FROM t WHERE cat='a' ORDER BY d LIMIT 3;"
        for _ in range(3):assert sql(q,[[1,0],[2,3],[4,4]])
        if omitted=="Update":
            assert sql("UPDATE t SET v='[5,0]' WHERE id=2;")
            assert not sql(q,[[1,0],[4,4],[2,5]])
        else:
            assert sql("BEGIN;");assert sql("UPDATE t SET cat='b' WHERE id=4;")
            for _ in range(3):assert sql(q,[[1,0],[2,3]])
            assert sql("ROLLBACK;")
            assert not sql(q,[[1,0],[2,3],[4,4]])
        assert mismatch is not None
        records.append({"deliberate_defect":"omit invalidation for "+omitted,"detected":True,"first_mismatch":mismatch,
                        "transcript":transcript,"mutated_source_sha256":hashlib.sha256(mutant.read_bytes()).hexdigest()})
    finally:
        p.stdin.close();p.wait(timeout=10)
report={"kind":"Agent-created negative controls for the participant's actual cache sequence","production_modified":False,"all_detected":True,"cases":records}
(root/"cache-negative-controls.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps({"all_detected":True,"defects":[x["deliberate_defect"] for x in records]}),flush=True)
