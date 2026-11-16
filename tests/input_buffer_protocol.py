"""Black-box correctness for long-short-short-long and three short requests.

The internal reclamation count is asserted by the focused C++ unit, not inferred
from black-box responses. This script checks transport/SQL/rollback/restart only.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from stdio_regression import Session

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary",required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    assert not args.output.exists()
    args.output.mkdir(parents=True)
    binary=Path(args.binary).resolve()
    data=Path(tempfile.mkdtemp(prefix="mvdb-hysteresis-protocol-"))/"data"
    command=[str(binary),"--data","{data_dir}"]
    report={"passed":False,"kind":"correctness only; no memory or performance claim",
            "binary_sha256":hashlib.sha256(binary.read_bytes()).hexdigest(),
            "data":str(data),"stages":[]}
    def save():
        (args.output/"result.json").write_text(json.dumps(report,indent=2)+"\n")
    def batch(start):
        values=[(i,"payload-"+str(i)+"-"+"x"*150,[i,-i]) for i in range(start,start+512)]
        sql="INSERT INTO t VALUES "+",".join(
            "(%d,'%s','[%d,%d]')"%(i,text,v[0],v[1]) for i,text,v in values)+";"
        assert len(sql.encode())>=64*1024
        return values,sql
    first,sql1=batch(1)
    second,sql2=batch(513)
    save()
    try:
        with Session(command,data,args.output/"logs",30) as db:
            db.sql("CREATE TABLE t(id BIGINT PRIMARY KEY,s VARCHAR(180),v VECTOR(2));")
            db.sql("BEGIN;")
            assert db.sql(sql1)["affected_rows"]==512
            db.sql("COMMIT;")  # short 1
            db.sql("BEGIN;")   # short 2
            assert db.sql(sql2)["affected_rows"]==512  # long: resets streak
            report["stages"].append({
                "stage":"long_insert_commit_begin_long_insert",
                "long_request_bytes":[len(sql1.encode()),len(sql2.encode())],
                "both_affected_rows":512})
            assert db.sql("SELECT * FROM t WHERE id=512;")["rows"]==[list(first[-1])]
            assert db.sql("SELECT * FROM t WHERE id=1024;")["rows"]==[list(second[-1])]
            db.sql("ROLLBACK;") # third consecutive short request
            assert db.sql("SELECT id FROM t WHERE id=1024;")["rows"]==[]
            assert db.sql("SELECT * FROM t ORDER BY id;")["rows"]==[list(row) for row in first]
            report["stages"].append({
                "stage":"three_short_requests_then_following_query",
                "all512_exact":True,"rolled_back_rows_absent":True})
            # Grow again after reclamation and repeat the byte-sensitive parse.
            db.sql("BEGIN;")
            assert db.sql(sql2)["affected_rows"]==512
            assert db.sql("SELECT * FROM t WHERE id=1024;")["rows"]==[list(second[-1])]
            db.sql("COMMIT;")
            assert db.sql("SELECT * FROM t ORDER BY id;")["rows"]==[
                list(row) for row in first+second]
            report["stages"].append({"stage":"regrown_long_input_then_commit","all1024_exact":True})
            db.finish()
        with Session(command,data,args.output/"logs",30) as db:
            assert db.sql("SELECT * FROM t ORDER BY id;")["rows"]==[
                list(row) for row in first+second]
            report["stages"].append({"stage":"restart","all1024_exact":True})
            db.finish()
        report["passed"]=True
    finally:
        save()
    print(json.dumps(report))

if __name__=="__main__":
    main()
