#pragma once
// Independent feasibility experiment; not a database/index-format patch.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <vector>
#include <immintrin.h>

namespace q7 {
inline double upward(double value){
#ifdef Q7_FAST_UP
 if(value>=0&&std::isfinite(value)){
  if(value==0)return std::numeric_limits<double>::denorm_min();
  uint64_t bits;std::memcpy(&bits,&value,8);++bits;std::memcpy(&value,&bits,8);return value;
 }
#endif
 return std::nextafter(value,std::numeric_limits<double>::infinity());
}
inline double downward(double value){return std::nextafter(value,-std::numeric_limits<double>::infinity());}
inline double add_up(double a,double b){return upward(a+b);}
inline double mul_up(double a,double b){return upward(a*b);}
inline double div_up(double a,double b){return upward(a/b);}
inline double sqrt_up(double value){return upward(std::sqrt(value));}
inline double gamma(size_t k){const double ku=mul_up(double(k),0x1p-53);return div_up(ku,downward(1-ku));}
inline float float_up(double value){
 // A clipping residual can exceed float32 even though all input coordinates
 // are finite. Infinity disables rejection for that row/block conservatively.
 if(value>double(std::numeric_limits<float>::max()))return std::numeric_limits<float>::infinity();
 return std::nextafter(static_cast<float>(value),std::numeric_limits<float>::infinity());
}

struct Query {
 bool eligible=false;int32_t norm=0;double radius=0;
 std::vector<uint8_t> code;std::vector<int8_t> shifted;
};
__attribute__((target("avx2")))
inline int32_t horizontal(__m256i accumulator){
 __m128i sum=_mm_add_epi32(_mm256_castsi256_si128(accumulator),_mm256_extracti128_si256(accumulator,1));
 sum=_mm_hadd_epi32(sum,sum);sum=_mm_hadd_epi32(sum,sum);return _mm_cvtsi128_si32(sum);
}
__attribute__((target("avx2")))
inline void integer_distance4_raw(const uint8_t* const* source,size_t stride,const int8_t* shifted,const int32_t* statistic,int32_t norm,int32_t* result){
 __m256i a0=_mm256_setzero_si256(),a1=a0,a2=a0,a3=a0;
 const __m256i ones=_mm256_set1_epi16(1);
 for(size_t j=0;j<stride;j+=32){
  const __m256i q=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(shifted+j));
  const __m256i c0=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(source[0]+j));
  const __m256i c1=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(source[1]+j));
  const __m256i c2=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(source[2]+j));
  const __m256i c3=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(source[3]+j));
  a0=_mm256_add_epi32(a0,_mm256_madd_epi16(_mm256_maddubs_epi16(c0,q),ones));
  a1=_mm256_add_epi32(a1,_mm256_madd_epi16(_mm256_maddubs_epi16(c1,q),ones));
  a2=_mm256_add_epi32(a2,_mm256_madd_epi16(_mm256_maddubs_epi16(c2,q),ones));
  a3=_mm256_add_epi32(a3,_mm256_madd_epi16(_mm256_maddubs_epi16(c3,q),ones));
 }
 result[0]=statistic[0]+norm-2*horizontal(a0);result[1]=statistic[1]+norm-2*horizontal(a1);
 result[2]=statistic[2]+norm-2*horizontal(a2);result[3]=statistic[3]+norm-2*horizontal(a3);
}
struct Index {
 size_t rows=0,dimensions=0,stride=0;
 bool nibbles=false;
 double lo=0,hi=0,step=0,alpha=0,residual_denominator=0,kernel_denominator=0;
 std::vector<uint8_t> codes;
 std::vector<int32_t> source_stat;
 std::vector<float> radius;
 size_t payload_bytes()const{return codes.capacity()+source_stat.capacity()*sizeof(int32_t)+radius.capacity()*sizeof(float);}

 // A complete forward bound, covering normalization and residual arithmetic.
 // The supported float32 domain keeps all nonzero intermediate double
 // differences/squares normal; gamma assumes RN with no fast-math/FMA change.
 double normalized_code(const std::vector<float>& value,uint8_t* code,int32_t* stat,bool coarse=false)const{
  double residual=0,max_abs_normalized=0;int32_t statistic=0;
  for(size_t j=0;j<dimensions;++j){
   const double z=(double(value[j])-lo)/step;
   const uint8_t c=coarse ? 8*uint8_t(std::clamp(std::floor(z/8+0.5),0.0,15.0)) : uint8_t(std::clamp(std::floor(z+0.5),0.0,127.0));
   code[j]=c;const double d=z-double(c);residual+=d*d;
   max_abs_normalized=std::max(max_abs_normalized,std::abs(z));
   statistic+=int32_t(c)*int32_t(c)-128*int32_t(c);
  }
  if(stat)*stat=statistic;
  const double norm_error=mul_up(mul_up(alpha,sqrt_up(double(dimensions))),max_abs_normalized);
  return add_up(sqrt_up(div_up(residual,residual_denominator)),norm_error);
 }
 static Index build(const std::vector<std::vector<float>>& values){
  if(values.empty()||values[0].size()<32||values[0].size()>512)throw std::invalid_argument("unsupported Q7 dimensions");
  Index index;index.rows=values.size();index.dimensions=values[0].size();index.stride=(index.dimensions+31)/32*32;
  index.lo=INFINITY;index.hi=-INFINITY;
  for(const auto& row:values){if(row.size()!=index.dimensions)throw std::invalid_argument("ragged data");for(float x:row){if(!std::isfinite(x))throw std::invalid_argument("nonfinite source");index.lo=std::min(index.lo,double(x));index.hi=std::max(index.hi,double(x));}}
  if(!(index.hi>index.lo))throw std::invalid_argument("constant range");
  index.step=(index.hi-index.lo)/127.0;if(!(index.step>0)||!std::isfinite(index.step))throw std::invalid_argument("bad step");
  const double g2=gamma(2);index.alpha=div_up(g2,downward(1-g2));
  index.residual_denominator=downward(1-gamma(index.dimensions+3));index.kernel_denominator=index.residual_denominator;
  if(index.rows>std::numeric_limits<size_t>::max()/index.stride)throw std::length_error("index too large");
  index.codes.assign(index.rows*index.stride,0);index.source_stat.resize(index.rows);index.radius.resize(index.rows);
  for(size_t i=0;i<index.rows;++i)index.radius[i]=float_up(index.normalized_code(values[i],index.codes.data()+i*index.stride,&index.source_stat[i]));
  return index;
 }
 Query query(const std::vector<float>& values)const{
  Query q;if(values.size()!=dimensions)return q;
  // Out-of-interval values remain eligible because normalized_code measures
  // the actual unclipped z minus the clamped code in the certified radius.
  for(float x:values)if(!std::isfinite(x))return q;
  q.code.assign(stride,0);q.shifted.assign(stride,int8_t(-64));
  q.radius=normalized_code(values,q.code.data(),nullptr);
  for(size_t j=0;j<dimensions;++j){q.norm+=int32_t(q.code[j])*int32_t(q.code[j]);q.shifted[j]=int8_t(int(q.code[j])-64);}
  q.eligible=std::isfinite(q.radius);return q;
 }
 int32_t scalar_distance(size_t row,const Query& q)const{
  int32_t result=0;for(size_t j=0;j<dimensions;++j){const int d=int(codes[row*stride+j])-int(q.code[j]);result+=d*d;}return result;
 }
 __attribute__((target("avx2")))
 int32_t integer_distance(size_t row,const Query& q)const{
  __m256i acc=_mm256_setzero_si256();const __m256i ones=_mm256_set1_epi16(1);
  for(size_t j=0;j<stride;j+=32){
   const __m256i source=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(codes.data()+row*stride+j));
   const __m256i shifted=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(q.shifted.data()+j));
   acc=_mm256_add_epi32(acc,_mm256_madd_epi16(_mm256_maddubs_epi16(source,shifted),ones));
  }
  __m128i sum=_mm_add_epi32(_mm256_castsi256_si128(acc),_mm256_extracti128_si256(acc,1));
  sum=_mm_hadd_epi32(sum,sum);sum=_mm_hadd_epi32(sum,sum);
  const int32_t dot=_mm_cvtsi128_si32(sum);
  return source_stat[row]+q.norm-2*dot;
 }
 __attribute__((target("avx2")))
 void integer_distance4(const size_t* row,const Query& q,int32_t* result)const{
  const uint8_t* source[4];int32_t statistic[4];
  for(unsigned i=0;i<4;++i){source[i]=codes.data()+row[i]*stride;statistic[i]=source_stat[row[i]];}
  integer_distance4_raw(source,stride,q.shifted.data(),statistic,q.norm,result);
 }
 double normalized_threshold(double threshold,const Query& q)const{
  if(!(threshold>=0)||!std::isfinite(threshold)||!q.eligible)return INFINITY;
  const double norm=div_up(sqrt_up(div_up(threshold,kernel_denominator)),step);
  return add_up(norm,q.radius);
 }
 bool reject_distance(size_t row,int32_t b,double normalized_threshold)const{
  if(!std::isfinite(normalized_threshold))return false;
  if(b<0)throw std::logic_error("negative code distance");
  const double total=add_up(normalized_threshold,double(radius[row]));
  return double(b)>mul_up(total,total);
 }
 bool reject(size_t row,const Query& q,double normalized_threshold)const{
  if(!q.eligible||!std::isfinite(normalized_threshold))return false;
  return reject_distance(row,integer_distance(row,q),normalized_threshold);
 }
};
}
