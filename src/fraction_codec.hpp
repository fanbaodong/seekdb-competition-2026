#pragma once
// Lossless extension for MVDB0006; low significand bits are retained exactly.
#include <algorithm>
#include "packed_vector.hpp"
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <vector>
#include <immintrin.h>
namespace fraction_codec {
inline uint32_t bits(float x){uint32_t u;std::memcpy(&u,&x,4);return u;}
inline uint32_t u32(const char* p){uint32_t u;std::memcpy(&u,p,4);return u;}
inline unsigned extra(uint32_t q){return q?unsigned(__builtin_clz(q)-8):0;}
inline int32_t base(const char* p,size_t i){
 const auto* b=reinterpret_cast<const uint8_t*>(p+8+3*i);
 uint32_t q=uint32_t(b[0])|(uint32_t(b[1])<<8)|(uint32_t(b[2])<<16);
 return p[0]==5?(int32_t(q<<8)>>8):int32_t(q);
}
inline bool encode(std::vector<char>& out,const std::vector<float>& values){
 if(values.empty()||values.size()>4096)return false;
 unsigned maximum=0;bool sign=false;
 for(float f:values){uint32_t b=bits(f);unsigned e=(b>>23)&255;
  if(e==255||(e==0&&b!=0))return false;
  maximum=std::max(maximum,e);sign|=(b>>31)!=0;
 }
 if(!maximum)return false;
 uint64_t total=0;
 for(float f:values){uint32_t b=bits(f);unsigned e=(b>>23)&255;if(!e)continue;
  const unsigned lost=maximum+unsigned(sign)-e;if(lost>=24)return false;
  total+=lost;
 }
 const size_t n=values.size(),size=12+3*n+(size_t(total)+7)/8;
 if(size>=4+4*n)return false;
 const size_t start=out.size();out.resize(start+size,0);char* p=out.data()+start;
 p[0]=sign?5:4;p[1]=char(maximum);uint32_t count=uint32_t(total);std::memcpy(p+4,&count,4);
 char* residual=p+8+3*n;size_t at=0;
 for(size_t i=0;i<n;++i){const uint32_t b=bits(values[i]);const unsigned e=(b>>23)&255;
  if(!e)continue;
  const unsigned lost=maximum+unsigned(sign)-e;const uint32_t mant=(b&0x7fffff)|0x800000;
  const uint32_t magnitude=mant>>lost;const int32_t q=b>>31?-int32_t(magnitude):int32_t(magnitude);
  p[8+3*i]=char(q);p[9+3*i]=char(uint32_t(q)>>8);p[10+3*i]=char(uint32_t(q)>>16);
  const uint32_t tail=mant&((uint32_t(1)<<lost)-1);
  uint32_t word=u32(residual+at/8);word|=tail<<unsigned(at%8);std::memcpy(residual+at/8,&word,4);at+=lost;
 }
 return true;
}
// Validate every length and inferred exponent before any scalar/SIMD decode.
inline bool valid(const char* p,size_t n,size_t available,size_t& length){
 if(available<12||n>4096||!n||(p[0]!=4&&p[0]!=5)||p[2]||p[3])return false;
 const unsigned maximum=uint8_t(p[1]);if(!maximum||maximum>=255)return false;
 const uint32_t count=u32(p+4);if(count>23*n)return false;
 length=12+3*n+(size_t(count)+7)/8;if(length>available)return false;
 size_t expected=0;
 for(size_t i=0;i<n;++i){const int32_t q=base(p,i);if(!q)continue;
  const uint32_t mag=q<0?uint32_t(-q):uint32_t(q);
  if(p[0]==5&&mag>=0x800000)return false;
  const unsigned lost=extra(mag);const int exponent=int(maximum)+int(p[0]==5)-int(lost);
  if(exponent<1||exponent>int(maximum))return false;expected+=lost;
 }
 if(expected!=count)return false;
 const char* tail=p+8+3*n+(size_t(count)+7)/8;
 if(u32(tail))return false;
 if(count%8&&((uint8_t(tail[-1])>>(count%8))!=0))return false;
 return true;
}
inline uint32_t decode_bits(const char* p,size_t n,size_t i,size_t& bit_offset){
 const int32_t q=base(p,i);if(!q)return 0;
 const uint32_t magnitude=q<0?uint32_t(-q):uint32_t(q);const unsigned lost=extra(magnitude);
 const char* residual=p+8+3*n;
 const uint32_t tail=(u32(residual+bit_offset/8)>>unsigned(bit_offset%8))&((uint32_t(1)<<lost)-1);bit_offset+=lost;
 const uint32_t exponent=uint8_t(p[1])+unsigned(p[0]==5)-lost;
 return (q<0?0x80000000u:0u)|(exponent<<23)|(((magnitude<<lost)|tail)&0x7fffff);
}
inline void decode_scalar(const char* p,size_t n,float* out){size_t offset=0;for(size_t i=0;i<n;++i){uint32_t b=decode_bits(p,n,i,offset);std::memcpy(out+i,&b,4);}}
__attribute__((target("avx2")))
inline __m256 decode8(const char* p,size_t n,size_t first,size_t& bit_offset){
 // Exactly 24 bytes; no load from the following vector is required.
 const __m128i a=_mm_loadu_si128(reinterpret_cast<const __m128i*>(p+8+3*first));
 const __m128i b=_mm_loadu_si128(reinterpret_cast<const __m128i*>(p+8+3*first+8));
 const __m128i lo=_mm_shuffle_epi8(a,_mm_setr_epi8(0,1,2,-1,3,4,5,-1,6,7,8,-1,9,10,11,-1));
 const __m128i hi=_mm_shuffle_epi8(b,_mm_setr_epi8(4,5,6,-1,7,8,9,-1,10,11,12,-1,13,14,15,-1));
 __m256i q=_mm256_inserti128_si256(_mm256_castsi128_si256(lo),hi,1);
 if(p[0]==5)q=_mm256_srai_epi32(_mm256_slli_epi32(q,8),8);
 const __m256i magnitude=_mm256_abs_epi32(q),zero=_mm256_setzero_si256();
 const __m256i exponent=_mm256_srli_epi32(_mm256_castps_si256(_mm256_cvtepi32_ps(magnitude)),23);
 const __m256i lost=_mm256_andnot_si256(_mm256_cmpeq_epi32(q,zero),_mm256_sub_epi32(_mm256_set1_epi32(150),exponent));
 __m256i prefix=_mm256_add_epi32(lost,_mm256_slli_si256(lost,4));
 prefix=_mm256_add_epi32(prefix,_mm256_slli_si256(prefix,8));
 const __m128i lowlast=_mm_shuffle_epi32(_mm256_castsi256_si128(prefix),0xff);
 prefix=_mm256_add_epi32(prefix,_mm256_inserti128_si256(zero,lowlast,1));
 const __m256i offsets=_mm256_add_epi32(_mm256_sub_epi32(prefix,lost),_mm256_set1_epi32(int32_t(bit_offset)));
 bit_offset+=uint32_t(_mm256_extract_epi32(prefix,7));
 const __m256i packed=_mm256_i32gather_epi32(reinterpret_cast<const int*>(p+8+3*n),_mm256_srli_epi32(offsets,3),1);
 const __m256i mask=_mm256_sub_epi32(_mm256_sllv_epi32(_mm256_set1_epi32(1),lost),_mm256_set1_epi32(1));
 const __m256i tail=_mm256_and_si256(_mm256_srlv_epi32(packed,_mm256_and_si256(offsets,_mm256_set1_epi32(7))),mask);
 const __m256i mant=_mm256_or_si256(_mm256_sllv_epi32(magnitude,lost),tail);
 const __m256i exp=_mm256_sub_epi32(_mm256_set1_epi32(uint8_t(p[1])+int(p[0]==5)),lost);
 const __m256i sign=_mm256_and_si256(q,_mm256_set1_epi32(int32_t(0x80000000u)));
 __m256i result=_mm256_or_si256(sign,_mm256_or_si256(_mm256_slli_epi32(exp,23),_mm256_and_si256(mant,_mm256_set1_epi32(0x7fffff))));
 result=_mm256_andnot_si256(_mm256_cmpeq_epi32(q,zero),result);
 return _mm256_castsi256_ps(result);
}
__attribute__((target("avx2")))
inline void decode_avx2(const char* p,size_t n,float* out){
 size_t i=0,offset=0;for(;i+8<=n;i+=8)_mm256_storeu_ps(out+i,decode8(p,n,i,offset));
 for(;i<n;++i){uint32_t b=decode_bits(p,n,i,offset);std::memcpy(out+i,&b,4);}
}
// A truncation toward zero has per-coordinate absolute error < 2^scale.
// The caller expands its distance threshold using that error norm. This
// function never supplies a final result distance or determines tie order.
__attribute__((target("avx2")))
inline float coarse_screen(const char* p,const std::vector<float>& query){
 const unsigned kind=p[0]==5?3:1;
 const int exponent=int(uint8_t(p[1]))-150+int(p[0]==5);
 const __m256 scale=_mm256_set1_ps(std::ldexp(1.0f,exponent));
 __m256 a=_mm256_setzero_ps(),b=_mm256_setzero_ps();size_t i=0;
 for(;i+16<=query.size();i+=16){
  const __m256 x=_mm256_sub_ps(packed_vector::load8(p+8+3*i,kind,scale),_mm256_loadu_ps(query.data()+i));
  const __m256 y=_mm256_sub_ps(packed_vector::load8(p+8+3*i+24,kind,scale,i+18>query.size()),_mm256_loadu_ps(query.data()+i+8));
  a=_mm256_add_ps(a,_mm256_mul_ps(x,x));b=_mm256_add_ps(b,_mm256_mul_ps(y,y));
 }
 alignas(32)float lanes[8];_mm256_store_ps(lanes,_mm256_add_ps(a,b));
 float sum=((lanes[0]+lanes[1])+(lanes[2]+lanes[3]))+((lanes[4]+lanes[5])+(lanes[6]+lanes[7]));
 for(;i<query.size();++i){const float value=std::ldexp(float(base(p,i)),exponent);const float d=value-query[i];sum+=d*d;}
 return sum;
}
__attribute__((target("avx2,fma"),noinline,optimize("fp-contract=off")))
inline float coarse_fma_kernel(const char* p,const std::vector<float>& query){
 const unsigned kind=p[0]==5?3:1;
 const int exponent=int(uint8_t(p[1]))-150+int(p[0]==5);
 const __m256 scale=_mm256_set1_ps(std::ldexp(1.0f,exponent));
 __m256 a=_mm256_setzero_ps(),b=_mm256_setzero_ps();size_t i=0;
 for(;i+16<=query.size();i+=16){
  const __m256 x=_mm256_sub_ps(packed_vector::load8(p+8+3*i,kind,scale),_mm256_loadu_ps(query.data()+i));
  const __m256 y=_mm256_sub_ps(packed_vector::load8(p+8+3*i+24,kind,scale,i+18>query.size()),_mm256_loadu_ps(query.data()+i+8));
  a=_mm256_fmadd_ps(x,x,a);b=_mm256_fmadd_ps(y,y,b);
 }
 alignas(32)float lanes[8];_mm256_store_ps(lanes,_mm256_add_ps(a,b));
 float sum=((lanes[0]+lanes[1])+(lanes[2]+lanes[3]))+((lanes[4]+lanes[5])+(lanes[6]+lanes[7]));
 for(;i<query.size();++i){const float value=std::ldexp(float(base(p,i)),exponent);const float d=value-query[i];sum+=d*d;}
 return sum;
}


}
