import json, subprocess, tempfile, hashlib
from pathlib import Path
root=Path(__file__).resolve().parent; repo=root.parents[1]/'repo'
base='65528018bb2a5f761a317fe764f75a4b17d8fdc3'
def original(p):return subprocess.check_output(['git','show',base+':'+p],cwd=repo).decode()
engine=original('src/engine.cpp'); build=Path(tempfile.mkdtemp(prefix='mvdb-write-ten-'))
for name in ['db.hpp','parser.cpp']:(build/name).write_text(original('src/'+name))
bench=original('tests/benchmark.cpp').replace('double write_s=0,query_s=0,restart_s=0;', 'double wp=0,we=0,wc=0;double write_s=0,query_s=0,restart_s=0;')
bench=bench.replace('for(auto& sql:inserts){db.execute(Begin{});db.execute(parse_sql(sql));db.execute(Commit{});}', 'for(auto& sql:inserts){db.execute(Begin{});auto p=Clock::now();auto statement=parse_sql(sql);wp+=elapsed(p);p=Clock::now();db.execute(statement);we+=elapsed(p);p=Clock::now();db.execute(Commit{});wc+=elapsed(p);}')
bench=bench.replace('std::cout<<std::setprecision(9)', 'std::cout<<"{\\\"write_parse\\\":"<<wp<<",\\\"write_execute\\\":"<<we<<",\\\"commit\\\":"<<wc<<"}\\n";std::cout<<std::setprecision(9)')
(build/'benchmark.cpp').write_text(bench)
(build/'core_tests.cpp').write_text(original('tests/core_tests.cpp'))

old='for(auto& input:q.rows){if(input.size()!=columns.size())fail("SCHEMA","INSERT column count mismatch");Row row(t.columns.size());'
reused=engine.replace(old, 'Row row(t.columns.size());std::vector<char> b{2};str(b,q.table);size_t off=b.size();for(auto& input:q.rows){if(input.size()!=columns.size())fail("SCHEMA","INSERT column count mismatch");')
start=reused.index('Result insert('); end=reused.index('Result update(',start)
part=reused[start:end].replace('std::vector<char> b{2};str(b,q.table);size_t off=b.size();encode_row(b,t,row);','b.resize(off);encode_row(b,t,row);')
reused=reused[:start]+part+reused[end:]

direct_helper='''
 uint64_t append_row(const std::string& name,const Table& t,const Row& row){
  const size_t frame=buffered.size();u32(buffered,magic);u32(buffered,0);u64(buffered,0);
  const size_t payload=buffered.size();buffered.push_back(2);str(buffered,name);const size_t row_start=buffered.size();encode_row(buffered,t,row);
  const size_t size=buffered.size()-payload;if(size>UINT32_MAX)fail("LIMIT","record too large");
  const auto hash=hash_bytes(buffered.data()+payload,size);for(int i=0;i<4;++i)buffered[frame+4+i]=static_cast<char>(size>>(8*i));for(int i=0;i<8;++i)buffered[frame+8+i]=static_cast<char>(hash>>(8*i));
  const uint64_t result=end+row_start-frame;end+=header+size;
  if(buffered.size()>1024*1024){write_all(buffered.data(),buffered.size(),end-buffered.size());buffered.clear();}return result;
 }
'''
direct=engine.replace(' void apply_frame(',direct_helper+' void apply_frame(')
direct=direct.replace('std::vector<char> b{2};str(b,q.table);size_t off=b.size();encode_row(b,t,row);uint64_t at=append(b);added.emplace_back(id,at+off);', 'added.emplace_back(id,append_row(q.table,t,row));')

lookup=engine.replace('#include <unordered_map>','#include <unordered_map>\n#include <unordered_set>')
lookup=lookup.replace('std::set<int64_t> seen;std::vector<std::pair<int64_t,uint64_t>> added;', 'std::unordered_set<int64_t> seen;seen.reserve(q.rows.size());std::vector<std::pair<int64_t,uint64_t>> added;')
lookup=lookup.replace('row_undo(q.table,a.first);t.rows[a.first]=row_ref(t,a.second);', 'undo.push_back({Undo::RowChange,q.table,"",a.first,std::nullopt});t.rows.emplace_hint(t.rows.end(),a.first,row_ref(t,a.second));',1)

fast=engine.replace('std::vector<float> parse_vector_text(', 'std::vector<float> parse_vector_text_legacy(',1)
fast_helper='''
std::vector<float> parse_vector_text(const std::string& text,size_t dimension=0){
 const char* p=text.data();const char* end=p+text.size();
 auto ws=[&]{while(p<end&&(*p==' '||*p=='\\n'||*p=='\\r'||*p=='\\t'))++p;};
 std::vector<float> out;auto fallback=[&]{std::vector<float>().swap(out);return parse_vector_text_legacy(text,dimension);};
 ws();if(p==end||*p++!='[')return fallback();ws();if(dimension)out.reserve(std::min({dimension,text.size()/2,size_t(4096)}));
 if(p<end&&*p==']'){++p;ws();if(p==end)return out;return fallback();}
 for(;;){
  ws();if(p==end)return fallback();const char* first=p;
  if(*first=='+'){++first;if(first==end||*first=='-'||*first=='+')return fallback();}
  double number=0;auto parsed=std::from_chars(first,end,number,std::chars_format::general);
  if(parsed.ec!=std::errc{}||parsed.ptr==first||!std::isfinite(number))return fallback();
  float value=static_cast<float>(number);if(!std::isfinite(value))return fallback();p=parsed.ptr;out.push_back(value);ws();
  if(p==end)return fallback();if(*p==']'){++p;ws();if(p==end)return out;return fallback();}if(*p++!=',')return fallback();
 }
}
'''
fast=fast.replace('Value normalize(',fast_helper+'Value normalize(',1)
variants={'baseline':engine,'w1_reuse_payload':reused,'w2_direct_frame':direct,'w3_map_insert':lookup,'w4_single_parse':fast}
manifest={}
for name,source in variants.items():
 assert name=='baseline' or source!=engine
 (build/(name+'.cpp')).write_text(source);(root/(name+'.cpp')).write_text(source)
 subprocess.run(['g++','-std=c++17','-O3','-DNDEBUG','-I'+str(build),str(build/'benchmark.cpp'),str(build/'parser.cpp'),str(build/(name+'.cpp')),'-o',str(build/name)],check=True)
 subprocess.run(['g++','-std=c++17','-O3','-I'+str(build),str(build/'core_tests.cpp'),str(build/'parser.cpp'),str(build/(name+'.cpp')),'-o',str(build/(name+'-core'))],check=True)
 manifest[name]=hashlib.sha256(source.encode()).hexdigest();print('built '+name,flush=True)
ctx={'build':str(build),'base':base,'variants':list(variants),'source_sha256':manifest}
(root/'context.json').write_text(json.dumps(ctx,indent=2));print('READY '+str(build),flush=True)
