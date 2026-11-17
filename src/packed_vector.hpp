#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <vector>
#include <immintrin.h>

// General lossless adaptive coding. The input bit patterns decide whether a
// vector fits a common binary scale and 24-bit integers. Arbitrary finite
// float32 vectors, including negative zero and subnormals, have a RAW fallback.
// Four descriptor bytes are followed by either 3*n packed bytes or 4*n raw.
namespace packed_vector {
inline uint32_t bits(float x){uint32_t b;std::memcpy(&b,&x,4);return b;}
inline size_t bytes(const char* p,size_t n){return 4+(p[0]?3:4)*n;}
inline unsigned mode(const std::vector<float>& a,int& scale){
 if(a.size()<8)return 0;
 bool positive=false,negative=false;scale=104;
 int unsigned_required=std::numeric_limits<int>::min(),signed_required=unsigned_required;
 for(float f:a){
  uint32_t b=bits(f),m=b&0x7fffffff;
  if(!m){if(b)return 0;continue;}
  if(m>=0x7f800000)return 0;
  negative|=bool(b>>31);positive|=!(b>>31);
  unsigned e=(m>>23)&255;uint32_t significand=m&0x7fffff;
  int exponent=-149;if(e){significand|=0x800000;exponent=int(e)-150;}
  // Keep the original scale calculation and early exits byte-for-byte.
  // Any nonzero subnormal ultimately gives scale<-126 and the RAW fallback.
  unsigned_required=std::max(unsigned_required,exponent);
  const int required=exponent+((!(b>>31)||significand!=0x800000)?1:0);
  signed_required=std::max(signed_required,required);
  exponent+=__builtin_ctz(significand);scale=std::min(scale,exponent);
 }
 if(scale < -126 || scale > 104)return 0;
 unsigned kind=positive&&negative?3:negative?2:1;
 // For normal inputs M has 24 significant bits. Unsigned N fits iff S>=p.
 // Signed positive N needs S>=p+1; a negative power of two permits S==p.
 if(scale<(kind==3?signed_required:unsigned_required))return 0;
 return kind;
}
inline void encode(std::vector<char>& out,const std::vector<float>& a){
 int scale=0;unsigned kind=mode(a,scale);
 const size_t start=out.size(),unit=kind?3:4;
 if(start>out.max_size()-4||a.size()>(out.max_size()-start-4)/unit)throw std::length_error("packed vector too large");
 out.resize(start+4+unit*a.size());char* p=out.data()+start;
 p[0]=static_cast<char>(kind);p[1]=static_cast<char>(scale);p[2]=p[3]=0;p+=4;
 if(!kind){if(!a.empty())std::memcpy(p,a.data(),4*a.size());return;}
 for(float f:a){
  const uint32_t b=bits(f),m=b&0x7fffffff;uint32_t n=0;
  if(m){const uint32_t significand=(m&0x7fffff)|0x800000;const int exponent=int((m>>23)&255)-150;
   // mode proved 0 <= S-p <= ctz(M) <= 23. This shift is exact, not rounding.
   const unsigned shift=static_cast<unsigned>(scale-exponent);n=significand>>shift;
   if(kind==3&&(b>>31))n=0u-n;
  }
  p[0]=static_cast<char>(n);p[1]=static_cast<char>(n>>8);p[2]=static_cast<char>(n>>16);p+=3;
 }
}
inline float scalar(const char* p,size_t i){
 unsigned kind=static_cast<unsigned char>(p[0]);if(!kind){float f;std::memcpy(&f,p+4+4*i,4);return f;}
 int scale=static_cast<int8_t>(p[1]);const unsigned char* v=reinterpret_cast<const unsigned char*>(p+4+3*i);
 int32_t n=int32_t(v[0])|(int32_t(v[1])<<8)|(int32_t(v[2])<<16);
 if(kind==3)n=static_cast<int32_t>(static_cast<uint32_t>(n)<<8)>>8;else if(kind==2)n=-n;
 return static_cast<float>(std::ldexp(double(n),scale));
}
inline std::vector<float> decode(const char* p,size_t n){std::vector<float> a(n);for(size_t i=0;i<n;++i)a[i]=scalar(p,i);return a;}
#if defined(__GNUC__) && defined(__x86_64__)
__attribute__((target("avx2")))
inline __m256 load8(const char* p,unsigned kind,__m256 scale,bool final=false){
 // The final group reads exactly 24 bytes, never the following frame or page.
 const __m128i shuffle=_mm_setr_epi8(0,1,2,-1,3,4,5,-1,6,7,8,-1,9,10,11,-1);
 __m128i lo=_mm_shuffle_epi8(_mm_loadu_si128(reinterpret_cast<const __m128i*>(p)),shuffle);
 __m128i hi;
 if(final){uint32_t last;std::memcpy(&last,p+20,4);hi=_mm_or_si128(_mm_loadl_epi64(reinterpret_cast<const __m128i*>(p+12)),_mm_slli_si128(_mm_cvtsi32_si128(last),8));}
 else hi=_mm_loadu_si128(reinterpret_cast<const __m128i*>(p+12));
 hi=_mm_shuffle_epi8(hi,shuffle);
 __m256i q=_mm256_inserti128_si256(_mm256_castsi128_si256(lo),hi,1);
 if(kind==3)q=_mm256_srai_epi32(_mm256_slli_epi32(q,8),8);
 else if(kind==2)q=_mm256_sub_epi32(_mm256_setzero_si256(),q);
 return _mm256_mul_ps(_mm256_cvtepi32_ps(q),scale);
}
__attribute__((target("avx2")))
inline float screen_avx2(const char* p,const std::vector<float>& query){
 unsigned kind=static_cast<unsigned char>(p[0]);
 if(!kind){p+=4;__m256 acc0=_mm256_setzero_ps(),acc1=_mm256_setzero_ps();size_t i=0;
  for(;i+16<=query.size();i+=16){__m256 x=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(p+4*i)),_mm256_loadu_ps(query.data()+i));__m256 y=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(p+4*i+32)),_mm256_loadu_ps(query.data()+i+8));acc0=_mm256_add_ps(acc0,_mm256_mul_ps(x,x));acc1=_mm256_add_ps(acc1,_mm256_mul_ps(y,y));}
  alignas(32)float a[8];_mm256_store_ps(a,_mm256_add_ps(acc0,acc1));float s=((a[0]+a[1])+(a[2]+a[3]))+((a[4]+a[5])+(a[6]+a[7]));for(;i<query.size();++i){float f;std::memcpy(&f,p+4*i,4);float d=f-query[i];s+=d*d;}return s;
 }
 const int exponent=static_cast<int8_t>(p[1]);const __m256 scale=_mm256_set1_ps(std::ldexp(1.0f,exponent));
 __m256 acc0=_mm256_setzero_ps(),acc1=_mm256_setzero_ps();size_t i=0;
 for(;i+16<=query.size();i+=16){__m256 x=_mm256_sub_ps(load8(p+4+3*i,kind,scale),_mm256_loadu_ps(query.data()+i));__m256 y=_mm256_sub_ps(load8(p+4+3*i+24,kind,scale,i+18>query.size()),_mm256_loadu_ps(query.data()+i+8));acc0=_mm256_add_ps(acc0,_mm256_mul_ps(x,x));acc1=_mm256_add_ps(acc1,_mm256_mul_ps(y,y));}
 alignas(32)float a[8];_mm256_store_ps(a,_mm256_add_ps(acc0,acc1));float s=((a[0]+a[1])+(a[2]+a[3]))+((a[4]+a[5])+(a[6]+a[7]));
 for(;i<query.size();++i){float d=scalar(p,i)-query[i];s+=d*d;}return s;
}

__attribute__((target("avx2,fma"),noinline,optimize("fp-contract=off")))
inline float screen_fma_kernel(const char* p,const std::vector<float>& query){
 unsigned kind=static_cast<unsigned char>(p[0]);
 if(!kind){p+=4;__m256 acc0=_mm256_setzero_ps(),acc1=_mm256_setzero_ps();size_t i=0;
  for(;i+16<=query.size();i+=16){__m256 x=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(p+4*i)),_mm256_loadu_ps(query.data()+i));__m256 y=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(p+4*i+32)),_mm256_loadu_ps(query.data()+i+8));acc0=_mm256_fmadd_ps(x,x,acc0);acc1=_mm256_fmadd_ps(y,y,acc1);}
  alignas(32)float a[8];_mm256_store_ps(a,_mm256_add_ps(acc0,acc1));float s=((a[0]+a[1])+(a[2]+a[3]))+((a[4]+a[5])+(a[6]+a[7]));for(;i<query.size();++i){float f;std::memcpy(&f,p+4*i,4);float d=f-query[i];s+=d*d;}return s;
 }
 const int exponent=static_cast<int8_t>(p[1]);const __m256 scale=_mm256_set1_ps(std::ldexp(1.0f,exponent));
 __m256 acc0=_mm256_setzero_ps(),acc1=_mm256_setzero_ps();size_t i=0;
 for(;i+16<=query.size();i+=16){__m256 x=_mm256_sub_ps(load8(p+4+3*i,kind,scale),_mm256_loadu_ps(query.data()+i));__m256 y=_mm256_sub_ps(load8(p+4+3*i+24,kind,scale,i+18>query.size()),_mm256_loadu_ps(query.data()+i+8));acc0=_mm256_fmadd_ps(x,x,acc0);acc1=_mm256_fmadd_ps(y,y,acc1);}
 alignas(32)float a[8];_mm256_store_ps(a,_mm256_add_ps(acc0,acc1));float s=((a[0]+a[1])+(a[2]+a[3]))+((a[4]+a[5])+(a[6]+a[7]));
 for(;i<query.size();++i){float d=scalar(p,i)-query[i];s+=d*d;}return s;
}

__attribute__((target("avx2")))
inline double exact_avx2(const char* p,const std::vector<float>& query){
 const unsigned kind=static_cast<unsigned char>(p[0]);
 const __m256 scale=_mm256_set1_ps(kind?std::ldexp(1.0f,static_cast<int8_t>(p[1])):1.0f);
 __m256d acc0=_mm256_setzero_pd(),acc1=_mm256_setzero_pd();size_t i=0;
 for(;i+8<=query.size();i+=8){
  __m256 values=kind?load8(p+4+3*i,kind,scale,i+10>query.size()):_mm256_loadu_ps(reinterpret_cast<const float*>(p+4+4*i));
  __m256d x=_mm256_sub_pd(_mm256_cvtps_pd(_mm256_castps256_ps128(values)),_mm256_cvtps_pd(_mm_loadu_ps(query.data()+i)));
  __m256d y=_mm256_sub_pd(_mm256_cvtps_pd(_mm256_extractf128_ps(values,1)),_mm256_cvtps_pd(_mm_loadu_ps(query.data()+i+4)));
  acc0=_mm256_add_pd(acc0,_mm256_mul_pd(x,x));acc1=_mm256_add_pd(acc1,_mm256_mul_pd(y,y));
 }
 alignas(32)double lanes[4];_mm256_store_pd(lanes,_mm256_add_pd(acc0,acc1));double sum=(lanes[0]+lanes[1])+(lanes[2]+lanes[3]);
 for(;i<query.size();++i){double d=double(scalar(p,i))-double(query[i]);sum+=d*d;}return sum;
}
#endif
}
