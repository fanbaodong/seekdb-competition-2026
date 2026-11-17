#include "common_request.hpp"
#include <algorithm>
#include <iostream>
#include <random>
#include <set>
#include <stdexcept>
using Json=nlohmann::json;
size_t checked=0,accepted=0,declined=0;
void check(const std::string& line){
 ++checked;common_request::Decoded fast;
 const bool ok=common_request::decode(line,fast);
 if(!ok){++declined;return;}
 ++accepted;std::vector<std::set<std::string>> keys;
 const Json parsed=Json::parse(line,[&](int,Json::parse_event_t event,Json& value){
  if(event==Json::parse_event_t::object_start)keys.emplace_back();
  else if(event==Json::parse_event_t::object_end)keys.pop_back();
  else if(event==Json::parse_event_t::key&&!keys.back().insert(value.get<std::string>()).second)throw std::runtime_error("duplicate accepted");
  return true;
 });
 if(!parsed.is_object()||!parsed.contains("id")||!parsed.contains("sql")||!parsed.contains("op")||parsed["op"]!="execute")throw std::runtime_error("illegal envelope");
 if(parsed.contains("search_mode")&&parsed["search_mode"]!="exact"&&parsed["search_mode"]!="ann")throw std::runtime_error("illegal mode");
 if(parsed["id"].type()!=fast.id.type()||parsed["id"]!=fast.id||parsed["sql"].get<std::string>()!=fast.sql)throw std::runtime_error("typed content mismatch");
}
int main(){
 std::mt19937 rng(2026121401);const std::string sql="SELECT '"+std::string(1100,'x')+"';";
 std::vector<std::string> fields={"\"id\":7","\"op\":\"execute\"","\"sql\":\""+sql+"\"","\"search_mode\":\"exact\""};
 std::sort(fields.begin(),fields.end());
 do{std::string line="{";for(auto& field:fields){if(line.size()>1)line+=",";line+=field;}line+="}";check(line);}while(std::next_permutation(fields.begin(),fields.end()));
 for(auto id:{"-0","0","-1","9223372036854775807","18446744073709551615","-9223372036854775808","18446744073709551616","-9223372036854775809","00","01","-01","1.0","1e3","true","null","\"7\"","\"07\"","\"a\\nb\"","[7]","{\"x\":7}"}){
  check("{\"id\":"+std::string(id)+",\"op\":\"execute\",\"sql\":\""+sql+"\"}");
 }
 const std::string seed="{\"id\":7,\"op\":\"execute\",\"sql\":\""+sql+"\",\"search_mode\":\"exact\"}";
 for(int i=0;i<60000;++i){std::string line=seed;
  for(int n=0;n<1+i%3;++n){size_t p=rng()%line.size();switch(rng()%4){
   case 0:line[p]=char(rng()%256);break;
   case 1:line.insert(p,1,char(rng()%256));break;
   case 2:line.erase(p,1);break;
   default:line.insert(p,",\"id\":9");break;
  }}check(line);
 }
 if(accepted<100||declined<100)throw std::runtime_error("insufficient branches");
 std::cout<<"{\"passed\":true,\"checked\":"<<checked<<",\"accepted\":"<<accepted<<",\"declined\":"<<declined<<"}\n";
}
