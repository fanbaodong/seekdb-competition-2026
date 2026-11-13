import difflib,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent/'q6-batch64'
ROOT.mkdir(exist_ok=True)
REPO=ROOT.parent.parent.parent/'repo'
names=('src/engine.cpp','src/parser.cpp','src/db.hpp','tests/benchmark.cpp','tests/query_regression.cpp')
original={name:(REPO/name).read_bytes() for name in names}
baseline=original['src/engine.cpp'].decode()
source=baseline
marker=' struct ScanCache {'
point=source.index(marker)
batch='''#if defined(__GNUC__) && defined(__x86_64__)
 // Bounded, query-local rough scores only; exact heap comparisons remain below.
 __attribute__((target("avx2")))
 static void screen_batch128(const char* base,const ScanRow* rows,size_t count,const std::vector<float>& q,float* output){
  for(size_t row=0;row<count;++row){
   const char* a=base+rows[row].vector;
   __m256 acc0=_mm256_setzero_ps(),acc1=_mm256_setzero_ps();
   for(size_t i=0;i<128;i+=16){
    const __m256 x=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(a+4*i)),_mm256_loadu_ps(q.data()+i));
    const __m256 y=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(a+4*i+32)),_mm256_loadu_ps(q.data()+i+8));
    acc0=_mm256_add_ps(acc0,_mm256_mul_ps(x,x));acc1=_mm256_add_ps(acc1,_mm256_mul_ps(y,y));
   }
   alignas(32) float lanes[8];_mm256_store_ps(lanes,_mm256_add_ps(acc0,acc1));
   output[row]=((lanes[0]+lanes[1])+(lanes[2]+lanes[3]))+((lanes[4]+lanes[5])+(lanes[6]+lanes[7]));
  }
 }
#endif
'''
source=source[:point]+batch+source[point:]
source=source.replace('auto consider=[&](int64_t id,const Ref& ref){','auto consider=[&](int64_t id,const Ref& ref,const float* precomputed=nullptr){')
source=source.replace('const float rough=avx_screen?distance_screen_avx2(mapped+ref.vector,order.query):distance_screen_sse2(mapped+ref.vector,order.query);','const float rough=precomputed?*precomputed:(avx_screen?distance_screen_avx2(mapped+ref.vector,order.query):distance_screen_sse2(mapped+ref.vector,order.query));')
old='   if(scan){for(const auto& row:*scan)consider(row.id,Ref{row.row,row.vector});}'
new='''#if defined(__GNUC__) && defined(__x86_64__)
   if(scan&&screen&&avx_screen&&order.query.size()==128&&q.limit<scan->size()){
    constexpr size_t batch_size=64;alignas(32) float rough[batch_size];
    for(size_t base=0;base<scan->size();base+=batch_size){
     const size_t count=std::min(batch_size,scan->size()-base);
     screen_batch128(mapped,scan->data()+base,count,order.query,rough);
     for(size_t i=0;i<count;++i){const auto& row=(*scan)[base+i];consider(row.id,Ref{row.row,row.vector},rough+i);}
    }
   }else
#endif
   if(scan){for(const auto& row:*scan)consider(row.id,Ref{row.row,row.vector});}'''
assert old in source
source=source.replace(old,new)
assert source!=baseline
for variant,engine in [('baseline',baseline),('candidate',source)]:
 d=ROOT/variant;d.mkdir(exist_ok=True)
 for name,raw in original.items():
  (d/Path(name).name).write_bytes(engine.encode() if name=='src/engine.cpp' else raw)
(ROOT/'engine.patch').write_text(''.join(difflib.unified_diff(baseline.splitlines(True),source.splitlines(True),fromfile='a/src/engine.cpp',tofile='b/src/engine.cpp')),encoding='utf8')
(ROOT/'source-context.json').write_text(json.dumps({'base_source_sha256':{name:hashlib.sha256(raw).hexdigest() for name,raw in original.items()},'candidate_engine_sha256':hashlib.sha256(source.encode()).hexdigest(),'scope':'Q6 batch 64 cached candidates through one AVX2 target call; exact acceptance with unchanged original bound. Source generation only, no compilation or timing.'},indent=2)+'\n')
print('Prepared Q6; no compilation or benchmark executed.')
