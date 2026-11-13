import hashlib,json,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parent
record=json.loads((ROOT/'build.json').read_text())
build=Path(record['build'])
source=(build/'baseline'/'engine.cpp').read_text()
needle='  const size_t bytes=entry.rows.capacity()*sizeof(ScanRow);'
candidate=source.replace(needle,'  std::sort(entry.rows.begin(),entry.rows.end(),[](const ScanRow& a,const ScanRow& b){return a.ref.vector<b.ref.vector;});\n'+needle)
assert candidate!=source
report={'base':record['base'],'build':str(build),'variants':{}}
for name,engine in [('physical_baseline',source),('q5_physical_order',candidate)]:
 d=build/name;d.mkdir()
 (d/'engine.cpp').write_text(engine)
 (ROOT/(name+'.cpp')).write_text(engine)
 for f in ('db.hpp','parser.cpp','query_regression.cpp'):(d/f).write_bytes((build/'baseline'/f).read_bytes())
 benchmark=(build/'baseline'/'benchmark.cpp').read_text()
 benchmark=benchmark.replace(' std::vector<std::string> inserts;',' std::vector<size_t> insertion_order(n);for(size_t i=0;i<n;++i)insertion_order[i]=i;std::shuffle(insertion_order.begin(),insertion_order.end(),gen);\n std::vector<std::string> inserts;')
 benchmark=benchmark.replace("s<<'('<<j<<','<<j%10<<\",'row\"<<j<<\"',\"<<vecsql(vectors[j])<<')';","const size_t id=insertion_order[j];s<<'('<<id<<','<<id%10<<\",'row\"<<id<<\"',\"<<vecsql(vectors[id])<<')';")
 assert 'id=insertion_order[j]' in benchmark
 (d/'benchmark.cpp').write_text(benchmark)
 commands=[['g++','-std=c++17','-O3','-DNDEBUG','-I'+str(d),str(d/'benchmark.cpp'),str(d/'engine.cpp'),str(d/'parser.cpp'),'-o',str(d/'benchmark')],['g++','-std=c++17','-O3','-DNDEBUG','-I'+str(d),str(d/'query_regression.cpp'),'-o',str(d/'query_regression')]]
 for command in commands:subprocess.run(command,check=True)
 report['variants'][name]={'engine_sha256':hashlib.sha256(engine.encode()).hexdigest(),'benchmark_sha256':hashlib.sha256(benchmark.encode()).hexdigest(),'commands':commands}
 print('BUILT '+name,flush=True)
(ROOT/'physical-build.json').write_text(json.dumps(report,indent=2)+'\n')
