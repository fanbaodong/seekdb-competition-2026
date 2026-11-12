// Isolate cache effects using identical source except the cached_scan call.
#include "db.hpp"
#include <chrono>
#include <filesystem>
#include <iostream>
#include <random>
#include <unistd.h>
using namespace mvdb;
using Clock=std::chrono::steady_clock;
int main(int argc,char** argv){try{
 std::string root=std::string(argv[1])+"-"+std::to_string(getpid());Engine db(root);
 db.execute(Create{"t",{{"id",Type::Integer,0,true},{"bucket",Type::Integer,0,false},{"v",Type::Vector,128,false}}});
 std::mt19937 random(34642);
 for(int base=0;base<10000;base+=100){Insert batch;batch.table="t";for(int i=base;i<base+100;++i){std::vector<float> v(128);for(auto& f:v)f=float(random()%1024)/1024;batch.rows.push_back({int64_t(i),int64_t(i<100?1:2),v});}db.execute(batch);}
 uint64_t checksum=0;
 for(int scenario=0;scenario<4;++scenario){Select q;q.table="t";q.projection={{"id",false,{},{}}};q.ordered=true;q.order={"v",true,std::vector<float>(128,0.5f),{}};q.limit=10;
  q.where={{"bucket","=",int64_t(scenario==1?2:1)}};
  double query=0,write=0;int iterations=scenario==2?120:2500;
  auto first=Clock::now();db.execute(q);double cold=std::chrono::duration<double>(Clock::now()-first).count();
  for(int i=0;i<iterations;++i){
   if(scenario==2){auto start=Clock::now();db.execute(Update{"t",{{"bucket",int64_t(i%2?1:2)}},{{"id","=",int64_t(0)}}});write+=std::chrono::duration<double>(Clock::now()-start).count();}
   if(scenario==3)q.where[0].value=int64_t(i+3);
   q.order.query[i%128]=float((i*17)%1024)/1024;
   auto start=Clock::now();auto result=db.execute(q);query+=std::chrono::duration<double>(Clock::now()-start).count();
   checksum+=result.rows.size();
  }
  std::cout<<"{\"scenario\":\""<<(scenario==0?"one_percent_repeat":scenario==1?"ninety_nine_percent_repeat":scenario==2?"write_before_every_query":"unique_filter_values")<<"\",\"queries\":"<<iterations<<",\"cold_seconds\":"<<cold<<",\"query_seconds\":"<<query<<",\"write_seconds\":"<<write<<",\"checksum\":"<<checksum<<"}\n";
 }
 return 0;
}catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}}
