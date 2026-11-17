#define MVDB_FMA_TEST_COUNTERS 1
#include "packed_vector.hpp"
#include "fraction_codec.hpp"
#define Q7_FAST_UP 1
#include "q7_screen.hpp"
#include <cfenv>
#include <iostream>
#include <random>
#include <sys/mman.h>
#include <unistd.h>
namespace {
size_t checks=0,rejections=0,fraction_cases=0,nonfinite=0;
void check(bool ok,const char* reason){++checks;if(!ok)throw std::runtime_error(reason);}
float from_bits(uint32_t word){float f;std::memcpy(&f,&word,4);return f;}
uint32_t bits(float f){uint32_t word;std::memcpy(&word,&f,4);return word;}
double exact(const std::vector<float>& values,const std::vector<float>& query){
 std::vector<char> raw(4+4*values.size(),0);std::memcpy(raw.data()+4,values.data(),4*values.size());
 return packed_vector::exact_avx2(raw.data(),query);
}
double upper(const char* descriptor,size_t n,double threshold,bool fractional){
 if(fractional){
  const double root=q7::sqrt_up(q7::mul_up(threshold,1+1e-12));
  const int exponent=int(uint8_t(descriptor[1]))-150+int(descriptor[0]==5);
  const double radius=q7::mul_up(q7::sqrt_up(double(n)),std::ldexp(1.0,exponent));
  const double norm=q7::add_up(root,radius);threshold=q7::mul_up(norm,norm);
 }
 return threshold*(1+8.0*(n+4)*std::numeric_limits<float>::epsilon())+16.0*n*std::numeric_limits<float>::min();
}
void verify(const std::vector<float>& values,const std::vector<float>& query){
 const size_t n=values.size();const double distance=exact(values,query);
 std::vector<char> packed;packed_vector::encode(packed,values);
 std::vector<char> fraction;bool fraction_ok=fraction_codec::encode(fraction,values);
 if(fraction_ok)fraction_ok=uint8_t(fraction[1])>=24&&uint8_t(fraction[1])<=230;
 for(bool fractional:{false,true}){
  if(fractional&&!fraction_ok)continue;const auto& data=fractional?fraction:packed;

  const float rough=fractional?fraction_codec::coarse_fma_kernel(data.data(),query):packed_vector::screen_fma_kernel(data.data(),query);

  fraction_cases+=fractional;nonfinite+=!std::isfinite(rough);
  for(double threshold:{distance,std::nextafter(distance,INFINITY),distance*1.01,std::nextafter(distance,0.0),distance*.99,distance*.5,0.0}){
   const bool rejected=std::isfinite(rough)&&double(rough)>upper(data.data(),n,threshold,fractional);
   check(!rejected||distance>threshold,"FMA excluded a candidate no worse than the double threshold");rejections+=rejected;
  }
  const size_t page=size_t(sysconf(_SC_PAGESIZE)),writable=(data.size()+page-1)/page*page;
  void* memory=mmap(nullptr,writable+page,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);check(memory!=MAP_FAILED,"mmap");
  check(mprotect(static_cast<char*>(memory)+writable,page,PROT_NONE)==0,"guard protection");
  char* guarded=static_cast<char*>(memory)+writable-data.size();std::memcpy(guarded,data.data(),data.size());
  const float guarded_rough=fractional?fraction_codec::coarse_fma_kernel(guarded,query):packed_vector::screen_fma_kernel(guarded,query);
  check(bits(guarded_rough)==bits(rough),"guard page changed FMA output");munmap(memory,writable+page);
 }
}
void numeric(){
 std::mt19937 rng(161611);
 for(size_t n:{32u,33u,47u,63u,64u,127u,128u,129u,511u,512u,513u,4095u,4096u}){
  for(unsigned trial=0;trial<120;++trial){
   std::vector<float> a(n),q(n);
   for(size_t i=0;i<n;++i){
    switch(trial%8){
     case 0:a[i]=float(int(rng()%20001)-10000)/1024;q[i]=float(int(rng()%20001)-10000)/1024;break;
     case 1:a[i]=float(rng()%10000)/4096;q[i]=std::nextafter(a[i],i%2?INFINITY:-INFINITY);break;
     case 2:a[i]=float(int(rng()%201)-100)*std::numeric_limits<float>::denorm_min();q[i]=-a[i];break;
     case 3:a[i]=(i%2?1.0f:-1.0f)*std::numeric_limits<float>::max()/2;q[i]=-a[i];break;
     case 4:{uint32_t x=rng(),y=rng();if((x&0x7f800000)==0x7f800000)x^=0x00800000;if((y&0x7f800000)==0x7f800000)y^=0x00800000;a[i]=from_bits(x);q[i]=from_bits(y);break;}
     case 5:a[i]=from_bits(((119+rng()%8)<<23)|(rng()&0x7fffffu));q[i]=-a[i];break;
     case 6:a[i]=std::ldexp(float(1+rng()%100),-80);q[i]=0;break;
     default:a[i]=std::ldexp(float(1+rng()%100),-65);q[i]=0;break;
    }
   }
   verify(a,q);
  }
 }
 // Preserve the prior 4096-dimensional accumulated-error trap: fixed 1e-5
 // screening is not the implementation's bound, and equality cannot be lost.
 std::vector<float> a(4096,0),q(4096,0);a[0]=1;
 for(size_t i=16;i<a.size();i+=16)a[i]=std::nextafter(std::ldexp(1.0f,-12),INFINITY);
 verify(a,q);q=a;verify(a,q);
}

}
int main(){
 if(!__builtin_cpu_supports("avx2")||!__builtin_cpu_supports("fma"))return 77;
 const unsigned saved=_mm_getcsr();const int old_round=std::fegetround();
 try{
  std::fesetround(FE_TONEAREST);_mm_setcsr(_mm_getcsr()&~0xe040u);
  numeric();check(rejections>1000,"too few safe rejections");check(fraction_cases>100,"fraction path not exercised");check(nonfinite>100,"overflow path not exercised");
  std::fesetround(old_round);_mm_setcsr(saved);
  std::cout<<"{\"passed\":true,\"checks\":"<<checks<<",\"safe_rejections\":"<<rejections<<",\"fraction_cases\":"<<fraction_cases<<",\"nonfinite_fallbacks\":"<<nonfinite<<"}\n";
 }catch(const std::exception& e){std::fesetround(old_round);_mm_setcsr(saved);std::cerr<<e.what()<<'\n';return 1;}
}
