import hashlib,json,subprocess,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
REPO=ROOT.parent.parent/'repo'
BASE='65528018bb2a5f761a317fe764f75a4b17d8fdc3'
def get(path): return subprocess.check_output(['git','show',BASE+':'+path],cwd=REPO).decode()
source=get('src/engine.cpp')
variants={'baseline':source}

# Round Q1: TopK already has an exact distance. Reuse only identical expressions.
s=source.replace('std::sort(best.begin(),best.end(),better);for(const auto& c:best)project(c.ref);return;', '''std::vector<bool> same_distance;for(const auto& e:projection)same_distance.push_back(e.distance&&e.column==order.column&&e.query==order.query);
   std::sort(best.begin(),best.end(),better);for(const auto& c:best){Row r;r.reserve(projection.size());for(size_t i=0;i<projection.size();++i)r.push_back(same_distance[i]?Value(std::sqrt(c.distance)):eval(t,c.ref,projection[i]));on_row(r);}return;''')
assert s!=source
variants['q1_reuse_projection']=s

# Round Q2: conservative float partial screening after 64 coordinates.
s=source.replace('float distance_screen_avx2(const char* a,const std::vector<float>& q){','float distance_screen_avx2(const char* a,const std::vector<float>& q,double threshold=std::numeric_limits<double>::infinity()){')
start=s.index('float distance_screen_avx2(')
point=s.index('acc1=_mm256_add_ps(acc1,_mm256_mul_ps(y,y));',start)+len('acc1=_mm256_add_ps(acc1,_mm256_mul_ps(y,y));')
s=s[:point]+'''\n  if(i==48){alignas(32) float part[8];_mm256_store_ps(part,_mm256_add_ps(acc0,acc1));float partial=((part[0]+part[1])+(part[2]+part[3]))+((part[4]+part[5])+(part[6]+part[7]));if(std::isfinite(partial)&&double(partial)>threshold)return partial;}'''+s[point:]
s=s.replace('distance_screen_avx2(mapped+ref.vector,order.query):','distance_screen_avx2(mapped+ref.vector,order.query,best.front().distance*screen_factor+screen_floor):')
variants['q2_partial_screen']=s

# Round Q3: specialize the dominant dimension without changing arithmetic order.
start=source.index('float distance_screen_avx2(')
body_start=source.index(' __m256 acc0=',start)
body_end=source.index('\n}\n#endif',body_start)
body=source[body_start:body_end]
fixed=body.replace('i+16<=q.size()','i<128')
fixed=fixed[:fixed.index(' for(;i<q.size();')]+ '\n return sum;'
s=source[:body_start]+' if(q.size()==128){\n'+fixed+'\n }\n'+source[body_start:]
variants['q3_fixed_128']=s

# Round Q4: offsets fit in 32 bits for small logs; full engine offsets stay 64-bit.
s=source.replace('struct ScanRow {int64_t id;Ref ref;};','struct ScanRow {int64_t id;uint32_t row,vector;};')
s=s.replace('if(t.rows.size()>scan_cache_budget/sizeof(ScanRow)||predicates.size()>16)return nullptr;','if(end>UINT32_MAX||t.rows.size()>scan_cache_budget/sizeof(ScanRow)||predicates.size()>16)return nullptr;')
s=s.replace('entry.rows.push_back({item.first,item.second});','entry.rows.push_back({item.first,static_cast<uint32_t>(item.second.row),static_cast<uint32_t>(item.second.vector)});')
s=s.replace('consider(row.id,row.ref);','consider(row.id,Ref{row.row,row.vector});')
variants['q4_compact_offsets']=s

build=Path(tempfile.mkdtemp(prefix='mvdb-qrounds-'))
report={'base':BASE,'build':str(build),'variants':{}}
for name,engine in variants.items():
 d=build/name;d.mkdir()
 (d/'engine.cpp').write_text(engine)
 (ROOT/(name+'.cpp')).write_text(engine)
 for rel in ('src/db.hpp','src/parser.cpp','tests/benchmark.cpp','tests/query_regression.cpp'):(d/Path(rel).name).write_text(get(rel))
 commands=[['g++','-std=c++17','-O3','-DNDEBUG','-I'+str(d),str(d/'benchmark.cpp'),str(d/'engine.cpp'),str(d/'parser.cpp'),'-o',str(d/'benchmark')],['g++','-std=c++17','-O3','-DNDEBUG','-I'+str(d),str(d/'query_regression.cpp'),'-o',str(d/'query_regression')]]
 for cmd in commands: subprocess.run(cmd,check=True)
 report['variants'][name]={'engine_sha256':hashlib.sha256(engine.encode()).hexdigest(),'commands':commands,'binary_sha256':hashlib.sha256((d/'benchmark').read_bytes()).hexdigest()}
 print('BUILT '+name,flush=True)
(ROOT/'build.json').write_text(json.dumps(report,indent=2)+'\n')
