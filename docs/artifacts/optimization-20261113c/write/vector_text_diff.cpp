// Differential check of the new numeric span path against the immutable legacy grammar.
#include "w4_single_parse.cpp"
#include <iostream>
#include <sstream>
#include <iomanip>
#include <random>
int main(){
 std::mt19937_64 gen(118633);size_t checks=0;
 auto check=[&](const std::string& text){
  std::vector<float> a,b;std::string ea,eb;
  try{a=mvdb::parse_vector_text_legacy(text,128);}catch(const mvdb::Error& e){ea=e.code;}
  try{b=mvdb::parse_vector_text(text,128);}catch(const mvdb::Error& e){eb=e.code;}
  ++checks;if(ea!=eb||a.size()!=b.size()||(!a.empty()&&std::memcmp(a.data(),b.data(),a.size()*4))){std::cerr<<"MISMATCH "<<text<<" old="<<ea<<" new="<<eb<<'\n';std::exit(1);}
 };
 const char* edges[]={"0","-0","+0","1","+1","-1",".5","1.","-.5","+.5","1e-500","-1e-500","1e500","3.4028234663852886e38","3.4028235677973366e38","1.401298464324817e-45","7.006492321624085e-46","nan","NaN","inf","infinity","--1","+-1","1e","1e+","0x1p0","1 2","1f","1_0","",".","+","-","1e2x"};
 for(auto s:edges)for(auto a:edges)check(std::string("[ ")+s+", "+a+" ]");
 for(auto tail:{"1e-500","-1e-500","1e-310","-1e-310","7.006492321624085e-46","3.4028234663852886e38"}){
  std::string text="[";for(size_t j=0;j<4095;++j)text+=(j%2?"-0.03125,":"0.125,");text+=tail;text+=']';check(text);
 }
 for(size_t i=0;i<100000;++i){std::ostringstream out;out<<'['<<(gen()%2?"+":"-")<<gen()<<'.'<<gen()<<'e'<<int(gen()%850)-425<<']';check(out.str());}
 for(size_t i=0;i<10000;++i){std::ostringstream out;out<<'['<<std::setprecision(9);for(size_t j=0;j<1+i%32;++j){if(j)out<<',';uint32_t bits=gen();float value;std::memcpy(&value,&bits,4);out<<value;}out<<']';check(out.str());}
 const std::string alphabet="0123456789eE+-. [],\t\r\nNaInfxy";
 for(size_t i=0;i<100000;++i){std::string s="[";for(size_t j=0,n=gen()%35;j<n;++j)s+=alphabet[gen()%alphabet.size()];s+=']';check(s);}
 std::cout<<"{\"status\":\"pass\",\"cases\":"<<checks<<"}\n";
}
