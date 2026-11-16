#include "packed_vector.hpp"
#include "fraction_codec.hpp"
#define Q7_FAST_UP 1
#include "q7_screen.hpp"
#include <cfenv>
#include <iostream>
#include <random>
#include <sys/mman.h>
#include <unistd.h>
static size_t checks=0,encoded_count=0,rejections=0,planar_count=0;
void check(bool value){++checks;if(!value)throw std::runtime_error("fraction numeric check failed");}
double bound(const char* p,size_t n,double T){
 const double root=q7::sqrt_up(q7::mul_up(T,1+1e-12));
 const double radius=q7::mul_up(q7::sqrt_up(double(n)),std::ldexp(1.0,int(uint8_t(p[1]))-150+int(p[0]==5)));
 const double norm=q7::add_up(root,radius);
 return q7::mul_up(norm,norm)*(1+8.0*(n+4)*std::numeric_limits<float>::epsilon())+16.0*n*std::numeric_limits<float>::min();
}
int main(){
 if(!__builtin_cpu_supports("avx2"))return 77;
 const unsigned saved=_mm_getcsr();const int saved_round=std::fegetround();
 for(bool planar:{false,true}){
 const size_t encoded_before=encoded_count,rejected_before=rejections;
 std::mt19937_64 rng(40151);
 for(int rounding:{FE_TONEAREST,FE_DOWNWARD,FE_UPWARD,FE_TOWARDZERO})for(bool ftz:{false,true}){
  std::fesetround(rounding);unsigned control=_mm_getcsr();_mm_setcsr(ftz?control|0x8040u:control&~0x8040u);
  for(size_t n:{1u,2u,7u,8u,9u,31u,32u,33u,127u,128u,129u,511u,512u,513u,4096u})
  for(unsigned iteration=0;iteration<80;++iteration){
   std::vector<float> v(n),query(n),decoded(n),scalar(n);
   const unsigned exponent=24+unsigned(rng()%207);const bool sign=iteration%2;
   for(size_t i=0;i<n;++i){
    unsigned e=exponent-unsigned(rng()%8);uint32_t b=(e<<23)|(uint32_t(rng())&0x7fffffu);
    if(sign&&(rng()&1))b|=0x80000000u;std::memcpy(&v[i],&b,4);
    if(iteration%5==0)query[i]=v[i];
    else if(iteration%5==1)query[i]=std::nextafter(v[i],INFINITY);
    else if(iteration%5==2)query[i]=-v[i];
    else {b=(e<<23)|(uint32_t(rng())&0x7fffffu);if(sign&&(rng()&1))b|=0x80000000u;std::memcpy(&query[i],&b,4);}
   }
   if(iteration%7==0)v[0]=0;
   std::vector<char> data;if(!fraction_codec::encode(data,v,planar))continue;++encoded_count;
   check(data[2]==char(planar&&data[0]==4)&&data[3]==0);if(data[2])++planar_count;
   size_t span=0;check(fraction_codec::valid(data.data(),n,data.size(),span)&&span==data.size());
   fraction_codec::decode_avx2(data.data(),n,decoded.data());fraction_codec::decode_scalar(data.data(),n,scalar.data());
   check(std::memcmp(v.data(),decoded.data(),n*4)==0);check(std::memcmp(v.data(),scalar.data(),n*4)==0);
   long double exact=0;for(size_t i=0;i<n;++i){const long double d=static_cast<long double>(v[i])-query[i];exact+=d*d;}
   const float rough=fraction_codec::coarse_screen(data.data(),query);
   if(uint8_t(data[1])>=24&&uint8_t(data[1])<=230&&std::isfinite(rough)){
    // These are retained candidates, including exact ties and close values.
    for(double ratio:{1.0,1.000000000001,2.0})check(!(double(rough)>bound(data.data(),n,double(exact)*ratio)));
    const double T=double(exact)*0.5;
    if(double(rough)>bound(data.data(),n,T)){check(exact>T);++rejections;}
   }
   if(iteration<2){
    size_t page=size_t(sysconf(_SC_PAGESIZE)),alloc=(data.size()+page-1)/page*page;
    void* m=mmap(nullptr,alloc+page,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);check(m!=MAP_FAILED);
    check(mprotect(static_cast<char*>(m)+alloc,page,PROT_NONE)==0);
    char* p=static_cast<char*>(m)+alloc-data.size();std::memcpy(p,data.data(),data.size());
    fraction_codec::decode_avx2(p,n,decoded.data());check(std::memcmp(v.data(),decoded.data(),n*4)==0);
    fraction_codec::coarse_screen(p,query);munmap(m,alloc+page);
   }
  }
 }

 // The exact decoder also covers exponents outside coarse-screen admission.
 // No floating multiplication is used to reconstruct these values.
 for(unsigned exponent:{1u,2u,23u,231u,253u,254u})for(bool sign:{false,true})for(size_t n:{33u,128u,4096u}){
  std::vector<float> values(n),scalar(n),simd(n);
  for(size_t i=0;i<n;++i){const unsigned lost=unsigned(rng()%std::min(exponent,6u));
   uint32_t word=((exponent-lost)<<23)|(uint32_t(rng())&0x7fffffu);
   if(sign&&(i%2))word|=0x80000000u;std::memcpy(&values[i],&word,4);
  }
  std::vector<char> data;check(fraction_codec::encode(data,values,planar));
  size_t span=0;check(fraction_codec::valid(data.data(),n,data.size(),span)&&span==data.size());
  fraction_codec::decode_scalar(data.data(),n,scalar.data());fraction_codec::decode_avx2(data.data(),n,simd.data());
  check(std::memcmp(values.data(),scalar.data(),n*4)==0);check(std::memcmp(values.data(),simd.data(),n*4)==0);
 }
 std::fesetround(saved_round);_mm_setcsr(saved);
 check(encoded_count-encoded_before>4000&&rejections-rejected_before>1000);
 for(float edge:{-0.0f,std::numeric_limits<float>::denorm_min(),-std::numeric_limits<float>::denorm_min(),INFINITY,NAN}){
  std::vector<float> v(128,1);v[0]=edge;std::vector<char> data{42};check(!fraction_codec::encode(data,v,planar)&&data==std::vector<char>{42});
 }
 }
 check(planar_count>0);
 std::cout<<"fraction numeric PASS checks="<<checks<<" encoded="<<encoded_count<<" planar_count="<<planar_count<<" safe_rejections="<<rejections<<"\n";
}
