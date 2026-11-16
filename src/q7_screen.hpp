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
#include <cpuid.h>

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

// AVX2 detection includes OS YMM-state support. AVX-VNNI adds CPUID 7.1:EAX[4].
// This ordinary-query lazy initialization does not run in an early IFUNC resolver.
inline bool avx_vnni_supported(){
#ifdef MVDB_Q7_DISABLE_VNNI
 return false;
#else
 static const bool supported=[](){
  if(!__builtin_cpu_supports("avx2"))return false;
  unsigned a=0,b=0,c=0,d=0;
  if(__get_cpuid_max(0,nullptr)<7)return false;
  __cpuid_count(7,0,a,b,c,d);if(a<1)return false;
  __cpuid_count(7,1,a,b,c,d);return (a&bit_AVXVNNI)!=0;
 }();
 return supported;
#endif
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
// Eight-bit codes use a nonsaturating VNNI dot product. On other CPUs the
// original seven-bit code range and AVX2 arithmetic remain unchanged.
__attribute__((target("avx2,avxvnni")))
inline int32_t integer_distance_vnni_raw(const uint8_t* source,size_t stride,const int8_t* shifted,int32_t statistic,int32_t norm){
 __m256i accumulator=_mm256_setzero_si256();
 for(size_t j=0;j<stride;j+=32){
  const __m256i c=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(source+j));
  const __m256i q=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(shifted+j));
  accumulator=_mm256_dpbusd_avx_epi32(accumulator,c,q);
 }
 return statistic+norm-2*horizontal(accumulator);
}
__attribute__((target("avx2,avxvnni")))
inline void integer_distance4_vnni_raw(const uint8_t* const* source,size_t stride,const int8_t* shifted,const int32_t* statistic,int32_t norm,int32_t* result){
 __m256i a0=_mm256_setzero_si256(),a1=a0,a2=a0,a3=a0;
 for(size_t j=0;j<stride;j+=32){
  const __m256i q=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(shifted+j));
  const __m256i c0=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(source[0]+j));
  const __m256i c1=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(source[1]+j));
  const __m256i c2=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(source[2]+j));
  const __m256i c3=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(source[3]+j));
  a0=_mm256_dpbusd_avx_epi32(a0,c0,q);a1=_mm256_dpbusd_avx_epi32(a1,c1,q);
  a2=_mm256_dpbusd_avx_epi32(a2,c2,q);a3=_mm256_dpbusd_avx_epi32(a3,c3,q);
 }
 result[0]=statistic[0]+norm-2*horizontal(a0);result[1]=statistic[1]+norm-2*horizontal(a1);
 result[2]=statistic[2]+norm-2*horizontal(a2);result[3]=statistic[3]+norm-2*horizontal(a3);
}
// The MVDB0007 high-byte plane contains one byte per coordinate.
// Eligible dimensions are multiples of 32; the final load stays in that plane.
__attribute__((target("avx2")))
inline __m256i direct_high32(const uint8_t* p){
 return _mm256_loadu_si256(reinterpret_cast<const __m256i*>(p));
}
__attribute__((target("avx2,avxvnni")))
inline int32_t direct_distance(const uint8_t* source,size_t dimensions,const int8_t* shifted,int32_t statistic,int32_t norm){
 __m256i accumulator=_mm256_setzero_si256();
 for(size_t j=0;j<dimensions;j+=32)accumulator=_mm256_dpbusd_avx_epi32(accumulator,direct_high32(source+j),_mm256_loadu_si256(reinterpret_cast<const __m256i*>(shifted+j)));
 return statistic+norm-2*horizontal(accumulator);
}
__attribute__((target("avx2,avxvnni")))
inline void direct_distance4(const uint8_t* const* source,size_t dimensions,const int8_t* shifted,const int32_t* statistic,int32_t norm,int32_t* result){
 __m256i a0=_mm256_setzero_si256(),a1=a0,a2=a0,a3=a0;
 for(size_t j=0;j<dimensions;j+=32){
  const __m256i q=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(shifted+j));
  a0=_mm256_dpbusd_avx_epi32(a0,direct_high32(source[0]+j),q);
  a1=_mm256_dpbusd_avx_epi32(a1,direct_high32(source[1]+j),q);
  a2=_mm256_dpbusd_avx_epi32(a2,direct_high32(source[2]+j),q);
  a3=_mm256_dpbusd_avx_epi32(a3,direct_high32(source[3]+j),q);
 }
 result[0]=statistic[0]+norm-2*horizontal(a0);result[1]=statistic[1]+norm-2*horizontal(a1);
 result[2]=statistic[2]+norm-2*horizontal(a2);result[3]=statistic[3]+norm-2*horizontal(a3);
}
struct Index {
 bool wide=false,direct=false;
 // The mapping is stable for this cache lifetime: every mutating statement
 // invalidates the whole Index before any remap/truncate/write.
 const char* direct_base=nullptr;
 std::vector<uint32_t> direct_offsets;
 bool active()const{return direct||!codes.empty();}
 int ceiling()const{return wide?255:127;}
 int center()const{return wide?128:64;}

 size_t rows=0,dimensions=0,stride=0;
 double lo=0,hi=0,step=0,alpha=0,residual_denominator=0,kernel_denominator=0;
 std::vector<uint8_t> codes;
 std::vector<int32_t> source_stat;
 std::vector<float> radius;
 size_t payload_bytes()const{return codes.capacity()+direct_offsets.capacity()*sizeof(uint32_t)+source_stat.capacity()*sizeof(int32_t)+radius.capacity()*sizeof(float);}

 // A complete forward bound, covering normalization and residual arithmetic.
 // The supported float32 domain keeps all nonzero intermediate double
 // differences/squares normal; gamma assumes RN with no fast-math/FMA change.
 double normalized_code(const std::vector<float>& value,uint8_t* code,int32_t* stat)const{
  double residual=0,max_abs_normalized=0;int32_t statistic=0;
  for(size_t j=0;j<dimensions;++j){
   const double z=(double(value[j])-lo)/step;
   const uint8_t c=static_cast<uint8_t>(std::min(double(ceiling()),std::max(0.0,std::floor(z+0.5))));
   code[j]=c;const double d=z-double(c);residual+=d*d;
   max_abs_normalized=std::max(max_abs_normalized,std::abs(z));
   statistic+=int32_t(c)*int32_t(c)-2*center()*int32_t(c);
  }
  if(stat)*stat=statistic;
  const double norm_error=mul_up(mul_up(alpha,sqrt_up(double(dimensions))),max_abs_normalized);
  return add_up(sqrt_up(div_up(residual,residual_denominator)),norm_error);
 }
 // Source code is the actual high byte, not a re-quantized nearest code.
 // The residual proof uses that chosen code and the original float32 value.
 double direct_source_radius(const std::vector<float>& value,const uint8_t* bytes,int32_t* stat)const{
  double residual=0,max_abs_normalized=0;int32_t statistic=0;
  for(size_t j=0;j<dimensions;++j){
   const double z=(double(value[j])-lo)/step;
   const int32_t c=bytes[j];const double d=z-double(c);residual+=d*d;
   max_abs_normalized=std::max(max_abs_normalized,std::abs(z));statistic+=c*c-256*c;
  }
  *stat=statistic;
  const double norm_error=mul_up(mul_up(alpha,sqrt_up(double(dimensions))),max_abs_normalized);
  return add_up(sqrt_up(div_up(residual,residual_denominator)),norm_error);
 }
 static Index build(const std::vector<std::vector<float>>& values){
  if(values.empty()||values[0].size()<32||values[0].size()>512)throw std::invalid_argument("unsupported Q7 dimensions");
  Index index;index.rows=values.size();index.dimensions=values[0].size();index.stride=(index.dimensions+31)/32*32;
  index.lo=INFINITY;index.hi=-INFINITY;
  for(const auto& row:values){if(row.size()!=index.dimensions)throw std::invalid_argument("ragged data");for(float x:row){if(!std::isfinite(x))throw std::invalid_argument("nonfinite source");index.lo=std::min(index.lo,double(x));index.hi=std::max(index.hi,double(x));}}
  if(!(index.hi>index.lo))throw std::invalid_argument("constant range");
  index.step=(index.hi-index.lo)/double(index.ceiling());if(!(index.step>0)||!std::isfinite(index.step))throw std::invalid_argument("bad step");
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
  q.code.assign(stride,0);q.shifted.assign(stride,int8_t(-center()));
  q.radius=normalized_code(values,q.code.data(),nullptr);
  for(size_t j=0;j<dimensions;++j){q.norm+=int32_t(q.code[j])*int32_t(q.code[j]);q.shifted[j]=int8_t(int(q.code[j])-center());}
  q.eligible=std::isfinite(q.radius);return q;
 }
 int32_t scalar_distance(size_t row,const Query& q)const{
  int32_t result=0;for(size_t j=0;j<dimensions;++j){const int d=int(direct?uint8_t(direct_base[direct_offsets[row]+j]):codes[row*stride+j])-int(q.code[j]);result+=d*d;}return result;
 }
 __attribute__((target("avx2")))
 int32_t integer_distance(size_t row,const Query& q)const{
  if(direct)return direct_distance(reinterpret_cast<const uint8_t*>(direct_base+direct_offsets[row]),dimensions,q.shifted.data(),source_stat[row],q.norm);
  if(wide)return integer_distance_vnni_raw(codes.data()+row*stride,stride,q.shifted.data(),source_stat[row],q.norm);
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
  for(unsigned i=0;i<4;++i){source[i]=direct?reinterpret_cast<const uint8_t*>(direct_base+direct_offsets[row[i]]):codes.data()+row[i]*stride;statistic[i]=source_stat[row[i]];}
  if(direct){direct_distance4(source,dimensions,q.shifted.data(),statistic,q.norm,result);return;}
  if(wide)integer_distance4_vnni_raw(source,stride,q.shifted.data(),statistic,q.norm,result);
  else integer_distance4_raw(source,stride,q.shifted.data(),statistic,q.norm,result);
 }
 // Each lane uses its own outward source radius. All quantities are
 // nonnegative. Incrementing the binary64 encoding rounds the preceding
 // basic operation outward; infinity/NaN is mapped to infinity (admit).
 // Direct-only fusion: the original VNNI loop, four horizontal reductions,
 // integer expressions and outward per-row bound execute in one ISA target.
 __attribute__((target("avx2,avxvnni")))
 uint32_t direct_survivors4(size_t first,const Query& q,double threshold)const{
  const uint8_t* p0=reinterpret_cast<const uint8_t*>(direct_base+direct_offsets[first]);
  const uint8_t* p1=reinterpret_cast<const uint8_t*>(direct_base+direct_offsets[first+1]);
  const uint8_t* p2=reinterpret_cast<const uint8_t*>(direct_base+direct_offsets[first+2]);
  const uint8_t* p3=reinterpret_cast<const uint8_t*>(direct_base+direct_offsets[first+3]);
  __m256i a0=_mm256_setzero_si256(),a1=a0,a2=a0,a3=a0;
  for(size_t j=0;j<dimensions;j+=32){
   const __m256i shifted=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(q.shifted.data()+j));
   a0=_mm256_dpbusd_avx_epi32(a0,direct_high32(p0+j),shifted);
   a1=_mm256_dpbusd_avx_epi32(a1,direct_high32(p1+j),shifted);
   a2=_mm256_dpbusd_avx_epi32(a2,direct_high32(p2+j),shifted);
   a3=_mm256_dpbusd_avx_epi32(a3,direct_high32(p3+j),shifted);
  }
  const int32_t d0=source_stat[first]+q.norm-2*horizontal(a0);
  const int32_t d1=source_stat[first+1]+q.norm-2*horizontal(a1);
  const int32_t d2=source_stat[first+2]+q.norm-2*horizontal(a2);
  const int32_t d3=source_stat[first+3]+q.norm-2*horizontal(a3);
  const __m128i values=_mm_setr_epi32(d0,d1,d2,d3);
  if(_mm_movemask_ps(_mm_castsi128_ps(_mm_cmplt_epi32(values,_mm_setzero_si128()))))throw std::logic_error("negative block code distance");
  const __m256i one=_mm256_set1_epi64x(1);
  const __m256d infinity=_mm256_set1_pd(INFINITY);
  __m256d total=_mm256_add_pd(_mm256_set1_pd(threshold),_mm256_cvtps_pd(_mm_loadu_ps(radius.data()+first)));
  total=_mm256_min_pd(_mm256_castsi256_pd(_mm256_add_epi64(_mm256_castpd_si256(total),one)),infinity);
  __m256d bound=_mm256_mul_pd(total,total);
  bound=_mm256_min_pd(_mm256_castsi256_pd(_mm256_add_epi64(_mm256_castpd_si256(bound),one)),infinity);
  const __m256d exact_integer=_mm256_cvtepi32_pd(values);
  return (~uint32_t(_mm256_movemask_pd(_mm256_cmp_pd(exact_integer,bound,_CMP_GT_OQ))))&15u;
 }
 // Seven-bit codes retain ceiling 127, center 64, original query bytes and
 // source statistics. Padded source bytes are zero, so stride-wide VNNI loads
 // contribute exactly zero for padding. The four independent reductions and
 // outward bound below are identical to the proven direct fused routine.
 // Dispatch requires AVX-VNNI and !wide; the ordinary AVX2 fallback is retained.
 __attribute__((target("avx2,avxvnni")))
 uint32_t coded_survivors4(size_t first,const Query& q,double threshold)const{
  const uint8_t* p0=codes.data()+(first)*stride;
  const uint8_t* p1=codes.data()+(first+1)*stride;
  const uint8_t* p2=codes.data()+(first+2)*stride;
  const uint8_t* p3=codes.data()+(first+3)*stride;
  __m256i a0=_mm256_setzero_si256(),a1=a0,a2=a0,a3=a0;
  for(size_t j=0;j<stride;j+=32){
   const __m256i shifted=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(q.shifted.data()+j));
   a0=_mm256_dpbusd_avx_epi32(a0,_mm256_loadu_si256(reinterpret_cast<const __m256i*>(p0+j)),shifted);
   a1=_mm256_dpbusd_avx_epi32(a1,_mm256_loadu_si256(reinterpret_cast<const __m256i*>(p1+j)),shifted);
   a2=_mm256_dpbusd_avx_epi32(a2,_mm256_loadu_si256(reinterpret_cast<const __m256i*>(p2+j)),shifted);
   a3=_mm256_dpbusd_avx_epi32(a3,_mm256_loadu_si256(reinterpret_cast<const __m256i*>(p3+j)),shifted);
  }
  const int32_t d0=source_stat[first]+q.norm-2*horizontal(a0);
  const int32_t d1=source_stat[first+1]+q.norm-2*horizontal(a1);
  const int32_t d2=source_stat[first+2]+q.norm-2*horizontal(a2);
  const int32_t d3=source_stat[first+3]+q.norm-2*horizontal(a3);
  const __m128i values=_mm_setr_epi32(d0,d1,d2,d3);
  if(_mm_movemask_ps(_mm_castsi128_ps(_mm_cmplt_epi32(values,_mm_setzero_si128()))))throw std::logic_error("negative block code distance");
  const __m256i one=_mm256_set1_epi64x(1);
  const __m256d infinity=_mm256_set1_pd(INFINITY);
  __m256d total=_mm256_add_pd(_mm256_set1_pd(threshold),_mm256_cvtps_pd(_mm_loadu_ps(radius.data()+first)));
  total=_mm256_min_pd(_mm256_castsi256_pd(_mm256_add_epi64(_mm256_castpd_si256(total),one)),infinity);
  __m256d bound=_mm256_mul_pd(total,total);
  bound=_mm256_min_pd(_mm256_castsi256_pd(_mm256_add_epi64(_mm256_castpd_si256(bound),one)),infinity);
  const __m256d exact_integer=_mm256_cvtepi32_pd(values);
  return (~uint32_t(_mm256_movemask_pd(_mm256_cmp_pd(exact_integer,bound,_CMP_GT_OQ))))&15u;
 }
 __attribute__((target("avx2")))
 uint32_t survivors4(size_t first,const Query& q,double threshold)const{
  if(direct)return direct_survivors4(first,q,threshold);
  if(!wide&&avx_vnni_supported())return coded_survivors4(first,q,threshold);
  const size_t rows[4]={first,first+1,first+2,first+3};int32_t distances[4];
  integer_distance4(rows,q,distances);
  const __m128i values=_mm_loadu_si128(reinterpret_cast<const __m128i*>(distances));
  if(_mm_movemask_ps(_mm_castsi128_ps(_mm_cmplt_epi32(values,_mm_setzero_si128()))))throw std::logic_error("negative block code distance");
  const __m256i one=_mm256_set1_epi64x(1);
  const __m256d infinity=_mm256_set1_pd(INFINITY);
  __m256d total=_mm256_add_pd(_mm256_set1_pd(threshold),_mm256_cvtps_pd(_mm_loadu_ps(radius.data()+first)));
  total=_mm256_min_pd(_mm256_castsi256_pd(_mm256_add_epi64(_mm256_castpd_si256(total),one)),infinity);
  __m256d bound=_mm256_mul_pd(total,total);
  bound=_mm256_min_pd(_mm256_castsi256_pd(_mm256_add_epi64(_mm256_castpd_si256(bound),one)),infinity);
  const __m256d exact_integer=_mm256_cvtepi32_pd(values);
  return (~uint32_t(_mm256_movemask_pd(_mm256_cmp_pd(exact_integer,bound,_CMP_GT_OQ))))&15u;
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
