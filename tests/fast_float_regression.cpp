#include "fast_float/fast_float.h"
#include <charconv>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <iomanip>
#include <iostream>
#include <random>
#include <string>
#include <vector>

uint64_t bits(double value){uint64_t u;std::memcpy(&u,&value,8);return u;}
std::string literal(double x){char b[64];auto r=std::to_chars(b,b+64,x,std::chars_format::general,17);if(r.ec!=std::errc{})std::abort();return {b,r.ptr};}
void check(const std::string& s,size_t& count){
 double a=42,b=42;auto x=std::from_chars(s.data(),s.data()+s.size(),a,std::chars_format::general);
 auto y=fast_float::from_chars(s.data(),s.data()+s.size(),b,fast_float::chars_format::general);
 if(x.ec!=y.ec||x.ptr!=y.ptr||(x.ec==std::errc{}&&std::isfinite(a)&&bits(a)!=bits(b))||
    (x.ec==std::errc{}&&std::isfinite(a)!=std::isfinite(b))){
  std::cerr<<"mismatch: "<<s<<" ec "<<int(x.ec)<<'/'<<int(y.ec)<<" length "<<(x.ptr-s.data())<<'/'<<(y.ptr-s.data())<<'\n';std::exit(1);
 }
 ++count;
}
int main(){
 std::mt19937_64 random(2026111701);size_t count=0;std::vector<std::string> pool;pool.reserve(200000);
 for(const auto* s:{"","0","-0","+0",".5","-.5","1.","1e","1e+","1e-400","1e309","1.0000000596046448","16777217","16777219","2.2250738585072014e-308","4.9406564584124654e-324","nan","NaN(payload)","INF","-infinity","0x12"," 1","--1","1,","1]"})check(s,count);
 for(size_t i=0;i<500000;++i){uint64_t u=random();double x;std::memcpy(&x,&u,8);if(std::isfinite(x))check(literal(x),count);}
 for(size_t i=0;i<250000;++i){std::string s=random()%2?"-":"";size_t n=1+random()%40;
  for(size_t j=0;j<n;++j)s+=char('0'+random()%10);
  if(i%2)s.insert(s.begin()+(s[0]=='-'?1:0)+random()%n,'.');
  s+="e"+std::to_string(int(random()%801)-400);if(i%3==0)s+=",tail";check(s,count);
 }
 for(size_t i=0;i<200000;++i){float f=float(random()>>40)*0x1p-24f;pool.push_back(literal(double(f)));check(pool.back(),count);}
 std::cout<<"Numeric parser differential checks passed: "<<count<<"\n";
}
