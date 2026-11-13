import hashlib,json,shutil,subprocess,tempfile
from pathlib import Path
root=Path(__file__).resolve().parent;repo=root.parent/'repo';area=Path(tempfile.mkdtemp(prefix='mvdb-r3-sse-'))
(area/'src').mkdir();(area/'tests').mkdir()
source=(repo/'src/engine.cpp').read_text();forced=source.replace('__builtin_cpu_supports("avx2")','false')
assert source!=forced
(area/'src/engine.cpp').write_text(forced)
shutil.copyfile(repo/'src/db.hpp',area/'src/db.hpp');shutil.copyfile(repo/'tests/query_regression.cpp',area/'tests/query_regression.cpp')
cmd=['g++','-std=c++17','-O3','-DNDEBUG','-I'+str(area/'src'),str(area/'tests/query_regression.cpp'),'-o',str(area/'query-sse')]
subprocess.run(cmd,check=True)
run=subprocess.run([str(area/'query-sse'),str(area/'data')],capture_output=True,text=True)
report={'scope':'Force only CPU dispatch to SSE2 in an isolated source copy; not a claim about official hardware','production_engine_sha256':hashlib.sha256(source.encode()).hexdigest(),'forced_engine_sha256':hashlib.sha256(forced.encode()).hexdigest(),'command':cmd,'exit_code':run.returncode,'stdout':run.stdout,'stderr':run.stderr}
(root/'release-forced-sse.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
assert run.returncode==0
