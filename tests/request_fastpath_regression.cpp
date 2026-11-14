#define main mvdb_transport_program_main
#include "../tools/stdio_runner.cpp"
#undef main
#include <algorithm>
#include <array>
#include <cstring>
#include <iostream>
#include <random>
#include <stdexcept>
#include <sys/mman.h>
#include <unistd.h>

struct Outcome {bool ok=false;std::string detail;Json request;};
size_t checks=0,fast=0;
Outcome baseline(const std::string& line){try{return {true,"",strict_request(line)};}catch(const mvdb::Error& e){return {false,e.code+":"+e.what(),{}};}catch(const Json::exception& e){return {false,"JSON:"+std::string(e.what()),{}};}}
void check(const std::string& line){
 auto expected=baseline(line);Outcome actual;
 try{std::string_view sql;bool borrowed=false;Json result=strict_request_borrowed(line,sql,borrowed);
  if(borrowed){++fast;if(sql.data()<line.data()||sql.data()+sql.size()>line.data()+line.size())throw std::runtime_error("view lifetime/range failure");result["sql"]=std::string(sql);}
  actual={true,"",std::move(result)};
 }catch(const mvdb::Error& e){actual={false,e.code+":"+e.what(),{}};}catch(const Json::exception& e){actual={false,"JSON:"+std::string(e.what()),{}};}
 ++checks;if(expected.ok!=actual.ok||expected.detail!=actual.detail||(expected.ok&&expected.request.dump()!=actual.request.dump()))throw std::runtime_error("JSON differential mismatch at case "+std::to_string(checks));
}
std::string wire(const std::string& sql,const std::string& id="7"){return "{\"id\":"+id+",\"op\":\"execute\",\"sql\":"+Json(sql).dump()+",\"search_mode\":\"exact\"}";}
int main(){try{
 const std::string longsql="SELECT id FROM t WHERE id=1;"+std::string(1300,' ');
 const std::vector<std::string> ids={"0","-0","1.5","1e2","-9223372036854775808","18446744073709551615","18446744073709551616","null","true","false","\"hello\"","[]","{}","{\"sql\":\"nested\"}","1e999","01","+1","NaN"};
 const std::vector<std::string> tails={""," ","\t\r\n","x","{}",",","\0"};
 std::array<int,4> order={0,1,2,3};
 do{for(const auto& id:ids){std::array<std::string,4> fields={"\"id\":"+id,"\"op\":\"execute\"","\"sql\":"+Json(longsql).dump(),"\"search_mode\":\"exact\""};
  std::string s="{";for(int i:order){if(s.size()>1)s+=", ";s+=fields[i];}s+="}";
  for(const auto& tail:tails)check(s+tail);
 }}while(std::next_permutation(order.begin(),order.end()));
 for(size_t padding=0;padding<32;++padding)for(size_t n:{0u,1u,15u,16u,17u,1023u,1024u,1025u,1039u,1040u,1041u,4096u}){
  const std::string sql(n,'x');const auto s=std::string(padding,' ')+wire(sql);check(s);
  for(unsigned char byte:{0u,1u,9u,10u,13u,31u,34u,92u,127u,128u,191u,192u,255u})for(size_t position:{0u,15u,16u,17u}){
   if(position>=n)continue;auto v=sql;v[position]=char(byte);if(byte<128)check(std::string(padding,' ')+wire(v));
   // A raw byte inside JSON, not automatically escaped by Json::dump.
   auto bad=s;const size_t begin=bad.find("\"sql\":\"")+7;bad[begin+position]=char(byte);check(bad);
  }
 }
 for(const auto& id:ids){auto s=wire(longsql,id);const auto close=s.size()-1;
  for(const std::string field:std::vector<std::string>{"\"id\":1","\"sql\":\"duplicate\"","\"s\\u0071l\":\"escaped duplicate\"","\"op\":\"shutdown\"","\"extra\":{\"sql\":"+Json(longsql).dump()+"}"})check(s.substr(0,close)+","+field+"}");
 }
 for(const std::string sql:{longsql+"\\n",longsql+"é",longsql+"中文",longsql+"\"",longsql+"\n",std::string(1u<<20,' ')+"SELECT 1;"})check(wire(sql));
 check("{\"id\":{\"sql\":"+Json(longsql).dump()+"},\"op\":\"execute\",\"sql\":\"SELECT 2;\"}");
 check("{\"id\":7,\"op\":\"execute\",\"sql\":"+Json(longsql).dump()+",\"extra\":"+std::string(140,'[')+"0"+std::string(140,']')+"}");
 std::mt19937 random(114221);const auto original=wire(longsql);
 for(size_t i=0;i<16000;++i){auto s=original;unsigned mode=random()%5;
  if(mode==0)s[random()%s.size()]=char(random());
  if(mode==1)s.insert(random()%(s.size()+1),1,char(random()));
  if(mode==2)s.erase(random()%s.size(),1+random()%17);
  if(mode==3)s.resize(random()%s.size());
  if(mode==4)s+=char(random());
  check(s);
 }
 // SIMD final chunk must never overread the protected next page.
 const size_t page=static_cast<size_t>(sysconf(_SC_PAGESIZE));
 auto* memory=static_cast<char*>(mmap(nullptr,page*2,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0));
 if(memory==MAP_FAILED||mprotect(memory+page,page,PROT_NONE))throw std::runtime_error("guard allocation failed");
 for(size_t n=1;n<=128;++n){char* start=memory+page-n;std::memset(start,'x',n);start[n-1]='"';auto end=request_fastpath::ascii_end(std::string_view(start,n),0,n);if(!end||*end!=n-1)throw std::runtime_error("guard scanner mismatch");++checks;}
 munmap(memory,page*2);
 if(fast<1000)throw std::runtime_error("fast path not exercised");
 std::cout<<"JSON_DIFFERENTIAL passed=true checks="<<checks<<" fast="<<fast<<"\n";
}catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}}
