#include "db.hpp"
#include "dense_index.hpp"
#include "packed_vector.hpp"
#include "fraction_codec.hpp"
#define Q7_FAST_UP 1
#include "q7_screen.hpp"
#include "q7_tiles.hpp"
#include "q4_lane_hints.hpp"
#include <cstdio>
#include <new>
#ifdef MVDB_Q7_TEST_COUNTERS
#define MVDB_Q7_COUNT(field,amount) (q7_stats.field+=(amount))
#else
#define MVDB_Q7_COUNT(field,amount) ((void)0)
#endif
#include <algorithm>
#include <array>
#include <cerrno>
#include <charconv>
#include <cmath>
#include <cstring>
#include <filesystem>
#include <fcntl.h>
#include <functional>
#include <map>
#include <optional>
#include <set>
#include <string_view>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <unordered_map>
#ifdef __SSE2__
#include <immintrin.h>
#endif

namespace mvdb {
namespace {
[[noreturn]] void fail(const std::string& code,const std::string& message) { throw Error(code,message); }
[[noreturn]] void ioerror(const char* action) { fail("IO",std::string(action)+": "+std::strerror(errno)); }
size_t utf8_count(std::string_view s) {
 size_t n=0;
 for(size_t i=0;i<s.size();++n) {
  unsigned c=static_cast<unsigned char>(s[i++]);
  if(c<0x80) continue;
  unsigned cp=0, min=0, rest=0;
  if(c>=0xc2&&c<=0xdf){cp=c&31;rest=1;min=0x80;}
  else if(c>=0xe0&&c<=0xef){cp=c&15;rest=2;min=0x800;}
  else if(c>=0xf0&&c<=0xf4){cp=c&7;rest=3;min=0x10000;}
  else fail("INVALID_VALUE","invalid UTF-8");
  if(rest>s.size()-i) fail("INVALID_VALUE","incomplete UTF-8");
  while(rest--){unsigned d=static_cast<unsigned char>(s[i++]);if((d&0xc0)!=0x80)fail("INVALID_VALUE","invalid UTF-8");cp=(cp<<6)|(d&63);}
  if(cp<min||cp>0x10ffff||(cp>=0xd800&&cp<=0xdfff))fail("INVALID_VALUE","invalid Unicode scalar");
 }
 return n;
}
std::vector<float> parse_vector_text_legacy(std::string_view text,size_t dimension=0) {
 const char* p=text.data(); const char* end=p+text.size();
 auto ws=[&]{while(p<end&&(*p==' '||*p=='\n'||*p=='\r'||*p=='\t'))++p;};
 ws();if(p==end||*p++!='[')fail("INVALID_VALUE","vector literal must be [numbers]");
 std::vector<float> out;if(dimension)out.reserve(std::min({dimension,text.size()/2,size_t(4096)}));ws();if(p<end&&*p==']'){++p;ws();if(p!=end)fail("INVALID_VALUE","trailing vector text");return out;}
 for(;;){
  ws();const char* start=p;
  if(p<end&&(*p=='-'||*p=='+'))++p;
  bool digit=false;while(p<end&&*p>='0'&&*p<='9'){++p;digit=true;}
  if(p<end&&*p=='.'){++p;while(p<end&&*p>='0'&&*p<='9'){++p;digit=true;}}
  if(!digit)fail("INVALID_VALUE","vector element must be finite number");
  if(p<end&&(*p=='e'||*p=='E')){++p;if(p<end&&(*p=='+'||*p=='-'))++p;const char* e=p;while(p<end&&*p>='0'&&*p<='9')++p;if(e==p)fail("INVALID_VALUE","invalid exponent");}
  // The syntax scanner above bounds the number. Convert directly from that span,
  // avoiding an allocation and a locale-sensitive conversion for every element.
  const char* number=start;if(*number=='+')++number;
  double d=0;auto parsed=std::from_chars(number,p,d,std::chars_format::general);
  if(parsed.ec==std::errc::result_out_of_range){
   // Preserve strtod's existing subnormal/underflow semantics at the extremes.
   std::string token(start,p);char* q=nullptr;d=std::strtod(token.c_str(),&q);
   if(q!=token.c_str()+token.size())fail("INVALID_VALUE","invalid vector number");
  }else if(parsed.ec!=std::errc{}||parsed.ptr!=p)fail("INVALID_VALUE","invalid vector number");
  float f=static_cast<float>(d);
  if(!std::isfinite(d)||!std::isfinite(f))fail("INVALID_VALUE","vector float32 overflow");
  out.push_back(f);
  ws();if(p==end)fail("INVALID_VALUE","unterminated vector");if(*p==']'){++p;break;}if(*p++!=',')fail("INVALID_VALUE","expected vector comma");
 }
 ws();if(p!=end)fail("INVALID_VALUE","trailing vector text");return out;
}

std::vector<float> parse_vector_text(std::string_view text,size_t dimension=0){
 const char* p=text.data();const char* end=p+text.size();
 auto ws=[&]{while(p<end&&(*p==' '||*p=='\n'||*p=='\r'||*p=='\t'))++p;};
 std::vector<float> out;
 // Preserve the legacy syntax/underflow behavior without keeping two vectors.
 auto fallback=[&]{std::vector<float>().swap(out);return parse_vector_text_legacy(text,dimension);};
 ws();if(p==end||*p++!='[')return fallback();ws();if(dimension)out.reserve(std::min({dimension,text.size()/2,size_t(4096)}));
 if(p<end&&*p==']'){++p;ws();if(p==end)return out;return fallback();}
 for(;;){
  ws();if(p==end)return fallback();const char* first=p;
  if(*first=='+'){++first;if(first==end||*first=='-'||*first=='+')return fallback();}
  double number=0;auto parsed=std::from_chars(first,end,number,std::chars_format::general);
  if(parsed.ec!=std::errc{}||parsed.ptr==first||!std::isfinite(number))return fallback();
  float value=static_cast<float>(number);if(!std::isfinite(value))return fallback();p=parsed.ptr;out.push_back(value);ws();
  if(p==end)return fallback();
  if(*p==']'){++p;ws();if(p==end)return out;return fallback();}
  if(*p++!=',')return fallback();
 }
}
Value normalize(const Value& v,const Column& c) {
 if(c.type==Type::Integer){if(!std::holds_alternative<int64_t>(v))fail("TYPE","BIGINT requires integer literal");}
 else if(c.type==Type::Text){auto s=std::get_if<std::string>(&v);if(!s)fail("TYPE","VARCHAR requires string");if(utf8_count(*s)>c.width)fail("INVALID_VALUE","VARCHAR exceeds character limit");}
 else {
  if(auto s=std::get_if<std::string>(&v)){auto values=parse_vector_text(*s,c.width);if(values.size()!=c.width)fail("INVALID_VALUE","vector dimension mismatch");return values;}
  auto a=std::get_if<std::vector<float>>(&v);if(!a||a->size()!=c.width)fail("INVALID_VALUE","vector dimension mismatch");
  for(float f:*a)if(!std::isfinite(f))fail("INVALID_VALUE","vector must contain finite float32 values");
 }
 return v;
}
Value normalize(const InsertInputValue& input,const Column& column) {
 if(const auto* owned=std::get_if<Value>(&input))return normalize(*owned,column);
 const auto text=std::get<BorrowedText>(input).text;
 if(column.type==Type::Integer)fail("TYPE","BIGINT requires integer literal");
 if(column.type==Type::Text){if(utf8_count(text)>column.width)fail("INVALID_VALUE","VARCHAR exceeds character limit");return std::string(text);}
 auto values=parse_vector_text(text,column.width);
 if(values.size()!=column.width)fail("INVALID_VALUE","vector dimension mismatch");
 return values;
}
uint64_t hash_bytes(const char* p,size_t n) { uint64_t h=1469598103934665603ULL;for(size_t i=0;i<n;++i){h^=static_cast<unsigned char>(p[i]);h*=1099511628211ULL;}return h; }
void u32(std::vector<char>& b,uint32_t n){for(int i=0;i<4;++i)b.push_back(static_cast<char>(n>>(8*i)));}
void u64(std::vector<char>& b,uint64_t n){for(int i=0;i<8;++i)b.push_back(static_cast<char>(n>>(8*i)));}
uint32_t get32(const char* p){uint32_t n=0;for(int i=0;i<4;++i)n|=uint32_t(static_cast<unsigned char>(p[i]))<<(8*i);return n;}
uint64_t get64(const char* p){uint64_t n=0;for(int i=0;i<8;++i)n|=uint64_t(static_cast<unsigned char>(p[i]))<<(8*i);return n;}
void str(std::vector<char>& b,std::string_view s){if(s.size()>UINT32_MAX)fail("LIMIT","string too large");u32(b,static_cast<uint32_t>(s.size()));b.insert(b.end(),s.begin(),s.end());}
struct Reader {
 const char* p;const char* end;
 void need(size_t n){if(n>size_t(end-p))fail("CORRUPT","truncated record");}
 uint32_t n32(){need(4);auto n=get32(p);p+=4;return n;}
 uint64_t n64(){need(8);auto n=get64(p);p+=8;return n;}
 std::string text(){auto n=n32();need(n);std::string s(p,n);p+=n;return s;}
};

#ifdef __SSE2__
float distance_screen_sse2(const char* a,const std::vector<float>& q){
 __m128 acc0=_mm_setzero_ps(),acc1=_mm_setzero_ps();size_t i=0;
 for(;i+8<=q.size();i+=8){
  const __m128 x=_mm_sub_ps(_mm_loadu_ps(reinterpret_cast<const float*>(a+4*i)),_mm_loadu_ps(q.data()+i));
  const __m128 y=_mm_sub_ps(_mm_loadu_ps(reinterpret_cast<const float*>(a+4*i+16)),_mm_loadu_ps(q.data()+i+4));
  acc0=_mm_add_ps(acc0,_mm_mul_ps(x,x));acc1=_mm_add_ps(acc1,_mm_mul_ps(y,y));
 }
 alignas(16) float lanes[4];_mm_store_ps(lanes,_mm_add_ps(acc0,acc1));float sum=(lanes[0]+lanes[1])+(lanes[2]+lanes[3]);
 for(;i<q.size();++i){float f;std::memcpy(&f,a+4*i,4);const float d=f-q[i];sum+=d*d;}return sum;
}

#endif
// Use double arithmetic over stored float32 values, including very large finite floats.
double squared_distance_sse2(const char* a,const std::vector<float>& q) {
 size_t i=0;double sum=0;
#ifdef __SSE2__
 __m128d lo=_mm_setzero_pd(),hi=_mm_setzero_pd();
 for(;i+4<=q.size();i+=4){
  __m128 av=_mm_loadu_ps(reinterpret_cast<const float*>(a+4*i)),bv=_mm_loadu_ps(q.data()+i);
  __m128d x=_mm_sub_pd(_mm_cvtps_pd(av),_mm_cvtps_pd(bv));
  __m128d y=_mm_sub_pd(_mm_cvtps_pd(_mm_movehl_ps(av,av)),_mm_cvtps_pd(_mm_movehl_ps(bv,bv)));
  lo=_mm_add_pd(lo,_mm_mul_pd(x,x));hi=_mm_add_pd(hi,_mm_mul_pd(y,y));
 }
 alignas(16) double lanes[2];_mm_store_pd(lanes,_mm_add_pd(lo,hi));sum=lanes[0]+lanes[1];
#endif
 for(;i<q.size();++i){float f;std::memcpy(&f,a+4*i,4);double d=double(f)-double(q[i]);sum+=d*d;}return sum;
}
#if defined(__GNUC__) && defined(__x86_64__)
__attribute__((target("avx2")))
double squared_distance_avx2(const char* a,const std::vector<float>& q) {
 size_t i=0;
 __m256d acc0=_mm256_setzero_pd(),acc1=_mm256_setzero_pd();
 for(;i+8<=q.size();i+=8){
  __m256d x=_mm256_sub_pd(_mm256_cvtps_pd(_mm_loadu_ps(reinterpret_cast<const float*>(a+4*i))),_mm256_cvtps_pd(_mm_loadu_ps(q.data()+i)));
  __m256d y=_mm256_sub_pd(_mm256_cvtps_pd(_mm_loadu_ps(reinterpret_cast<const float*>(a+4*i+16))),_mm256_cvtps_pd(_mm_loadu_ps(q.data()+i+4)));
  acc0=_mm256_add_pd(acc0,_mm256_mul_pd(x,x));
  acc1=_mm256_add_pd(acc1,_mm256_mul_pd(y,y));
 }
 alignas(32) double lanes[4];_mm256_store_pd(lanes,_mm256_add_pd(acc0,acc1));
 double sum=(lanes[0]+lanes[1])+(lanes[2]+lanes[3]);
 for(;i<q.size();++i){float f;std::memcpy(&f,a+4*i,4);double d=double(f)-double(q[i]);sum+=d*d;}
 return sum;
}
__attribute__((target("avx2")))
float distance_screen_avx2(const char* a,const std::vector<float>& q){
 if(q.size()==128){
 __m256 acc0=_mm256_setzero_ps(),acc1=_mm256_setzero_ps();size_t i=0;
 for(;i<128;i+=16){
  const __m256 x=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(a+4*i)),_mm256_loadu_ps(q.data()+i));
  const __m256 y=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(a+4*i+32)),_mm256_loadu_ps(q.data()+i+8));
  acc0=_mm256_add_ps(acc0,_mm256_mul_ps(x,x));acc1=_mm256_add_ps(acc1,_mm256_mul_ps(y,y));
 }
 alignas(32) float lanes[8];_mm256_store_ps(lanes,_mm256_add_ps(acc0,acc1));
 float sum=((lanes[0]+lanes[1])+(lanes[2]+lanes[3]))+((lanes[4]+lanes[5])+(lanes[6]+lanes[7]));

 return sum;
 }
 __m256 acc0=_mm256_setzero_ps(),acc1=_mm256_setzero_ps();size_t i=0;
 for(;i+16<=q.size();i+=16){
  const __m256 x=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(a+4*i)),_mm256_loadu_ps(q.data()+i));
  const __m256 y=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(a+4*i+32)),_mm256_loadu_ps(q.data()+i+8));
  acc0=_mm256_add_ps(acc0,_mm256_mul_ps(x,x));acc1=_mm256_add_ps(acc1,_mm256_mul_ps(y,y));
 }
 alignas(32) float lanes[8];_mm256_store_ps(lanes,_mm256_add_ps(acc0,acc1));
 float sum=((lanes[0]+lanes[1])+(lanes[2]+lanes[3]))+((lanes[4]+lanes[5])+(lanes[6]+lanes[7]));
 for(;i<q.size();++i){float f;std::memcpy(&f,a+4*i,4);const float d=f-q[i];sum+=d*d;}
 return sum;
}
#endif
double squared_distance(const char* a,const std::vector<float>& q) {
 using Kernel=double(*)(const char*,const std::vector<float>&);
#if defined(__GNUC__) && defined(__x86_64__)
 static const Kernel kernel=__builtin_cpu_supports("avx2")?squared_distance_avx2:squared_distance_sse2;
#else
 static const Kernel kernel=squared_distance_sse2;
#endif
 return kernel(a,q);
}

#if defined(__GNUC__) && defined(__x86_64__)
// Match scalar subtraction, square, scale and downward margin operation order.
// There is no algebraic reassociation or fused operation in this construction.
__attribute__((target("avx2")))
void q4_build_lut(const std::vector<float>& query,double lo,double step,uint8_t* lut){
 const __m256d factor=_mm256_set1_pd(0.55),margin=_mm256_set1_pd(1-1e-10);
 for(size_t j=0;j<query.size();++j){
  const double scaled=(double(query[j])-lo)/step;
  const __m256d value=_mm256_set1_pd(scaled);__m128i part[4];
  for(int group=0;group<4;++group){const int first=4*group;
   const __m256d codes=_mm256_setr_pd(first,first+1,first+2,first+3);
   const __m256d delta=_mm256_sub_pd(value,codes);
   const __m256d square=_mm256_mul_pd(delta,delta);
   const __m256d weighted=_mm256_mul_pd(square,factor);
   const __m256d downward=_mm256_mul_pd(weighted,margin);
   part[group]=_mm256_cvttpd_epi32(_mm256_floor_pd(downward));
  }
  const __m128i low=_mm_packs_epi32(part[0],part[1]),high=_mm_packs_epi32(part[2],part[3]);
  const __m128i bytes=_mm_packus_epi16(low,high);
  _mm256_storeu_si256(reinterpret_cast<__m256i*>(lut+32*j),_mm256_broadcastsi128_si256(bytes));
 }
}
__attribute__((target("avx2")))
void q4_block_lower(const uint8_t* codes,const uint8_t* lut,size_t pairs,uint16_t* result){
 const __m256i mask=_mm256_set1_epi8(15),zero=_mm256_setzero_si256();
 __m256i sumlo=zero,sumhi=zero;
 for(size_t j=0;j<pairs;++j){
  const __m256i x=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(codes+32*j));
  const __m256i a=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(lut+64*j));
  const __m256i b=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(lut+64*j+32));
  const __m256i dl=_mm256_shuffle_epi8(a,_mm256_and_si256(x,mask));
  const __m256i dh=_mm256_shuffle_epi8(b,_mm256_and_si256(_mm256_srli_epi16(x,4),mask));
  const __m256i both=_mm256_add_epi8(dl,dh);
  sumlo=_mm256_add_epi16(sumlo,_mm256_unpacklo_epi8(both,zero));
  sumhi=_mm256_add_epi16(sumhi,_mm256_unpackhi_epi8(both,zero));
 }
 _mm256_storeu_si256(reinterpret_cast<__m256i*>(result),_mm256_permute2x128_si256(sumlo,sumhi,0x20));
 _mm256_storeu_si256(reinterpret_cast<__m256i*>(result+16),_mm256_permute2x128_si256(sumlo,sumhi,0x31));
}
// A block-start threshold is no smaller than subsequent heap thresholds. This
// vectorized rejection can admit extra candidates, but never reject extra ones.
__attribute__((target("avx2")))
uint32_t q4_survivors(const uint16_t* lower,double threshold,size_t count){
 const uint32_t valid=count==32?UINT32_MAX:((uint32_t(1)<<count)-1);
 if(!(threshold>=0)||threshold>=65535)return valid;
 const __m256i bias=_mm256_set1_epi16(-32768);
 const __m256i bound=_mm256_set1_epi16(int(threshold)-32768);
 const __m256i a=_mm256_xor_si256(_mm256_loadu_si256(reinterpret_cast<const __m256i*>(lower)),bias);
 const __m256i b=_mm256_xor_si256(_mm256_loadu_si256(reinterpret_cast<const __m256i*>(lower+16)),bias);
 __m256i rejected=_mm256_packs_epi16(_mm256_cmpgt_epi16(a,bound),_mm256_cmpgt_epi16(b,bound));
 rejected=_mm256_permute4x64_epi64(rejected,0xd8);
 return ~uint32_t(_mm256_movemask_epi8(rejected))&valid;
}

#endif

int compare(const Value& a,const Value& b) {
 if(auto x=std::get_if<int64_t>(&a)){auto y=std::get_if<int64_t>(&b);if(!y)fail("TYPE","comparison type mismatch");return (*x>*y)-(*x<*y);}
 if(auto x=std::get_if<std::string>(&a)){auto y=std::get_if<std::string>(&b);if(!y)fail("TYPE","comparison type mismatch");return x->compare(*y);}
 if(auto x=std::get_if<double>(&a)){auto y=std::get_if<double>(&b);if(!y)fail("TYPE","comparison type mismatch");return (*x>*y)-(*x<*y);}
 fail("TYPE","vector ordering is unsupported");
}
bool matches_op(int cmp,const std::string& op){if(op=="=")return cmp==0;if(op=="<")return cmp<0;if(op=="<=")return cmp<=0;if(op==">")return cmp>0;if(op==">=")return cmp>=0;fail("UNSUPPORTED","unsupported comparison");}
}

struct Engine::Impl {
 struct Ref { uint64_t row=0,vector=0; };
 struct Table {std::vector<Column> columns;size_t primary=0;int vector=-1;DenseIndex<Ref> rows;std::map<std::string,std::string> indexes;uint64_t q4_weak_generation=0;};
 struct Undo {enum Kind{RowChange,TableCreate,IndexCreate} kind;std::string table,name;int64_t id=0;std::optional<Ref> old;};
 struct CP {size_t column;std::string op;Value value;};
 struct CE {size_t column;bool distance;std::vector<float> query;};
 struct ScanRow {int64_t id;uint32_t row,vector;};
 struct ScanCache {std::string table;std::vector<CP> predicates;std::vector<ScanRow> rows;bool ready=false;uint64_t touched=0;};
 int fd=-1;char* mapped=nullptr;size_t mapped_size=0;uint64_t end=0,committed=8,tx_start=8;bool transaction=false;bool packed_storage=false;bool fraction_storage=false;
 mutable uint64_t fraction_cached_offset=UINT64_MAX;mutable std::vector<float> fraction_scratch;
 std::string directory;std::map<std::string,Table> tables;std::vector<Undo> undo;std::vector<char> buffered;
 // Offsets only, never vector copies or query answers. A mutation discards every
 // entry before changing visibility, including statement failure and rollback.
 static constexpr size_t scan_cache_budget=1024*1024;
 std::vector<ScanCache> scan_cache;size_t scan_cache_bytes=0;uint64_t scan_cache_clock=0;
 static constexpr uint32_t magic=0x3146524d;static constexpr size_t header=16;
 explicit Impl(std::string dir):directory(std::move(dir)) {
  std::filesystem::create_directories(directory);std::string path=directory+"/records.mvdb";
  fd=::open(path.c_str(),O_RDWR|O_CREAT|O_CLOEXEC,0600);if(fd<0)ioerror("open data");
  try {
   if(flock(fd,LOCK_EX|LOCK_NB)!=0)ioerror("lock data");
   struct stat st{};if(fstat(fd,&st))ioerror("stat data");end=st.st_size;
   if(!end){const char h[]="MVDB0006";write_all(h,8,0);end=8;if(fdatasync(fd))ioerror("sync header");int dfd=::open(directory.c_str(),O_RDONLY|O_DIRECTORY);if(dfd<0)ioerror("open directory");int rc=fsync(dfd);int saved=errno;close(dfd);errno=saved;if(rc)ioerror("sync directory");}
   remap();if(end<8)fail("CORRUPT","unsupported database header");fraction_storage=std::memcmp(mapped,"MVDB0006",8)==0;packed_storage=fraction_storage||std::memcmp(mapped,"MVDB0005",8)==0;if(!packed_storage&&std::memcmp(mapped,"MVDB0001",8))fail("CORRUPT","unsupported database header");recover();
  }catch(...){if(mapped)munmap(mapped,mapped_size);close(fd);fd=-1;throw;}
 }
 ~Impl(){
#ifdef MVDB_Q7_TEST_COUNTERS
  std::fprintf(stderr,"Q7_TEST {\"builds\":%llu,\"eligible_queries\":%llu,\"scanned\":%llu,\"screened\":%llu,\"rejected\":%llu,\"budget_rejects\":%llu,\"invalidations\":%llu,\"group_rebuilds\":%llu,\"weak_triggers\":%llu,\"peak_index_bytes\":%llu}\n",
   (unsigned long long)q7_stats.builds,(unsigned long long)q7_stats.eligible_queries,(unsigned long long)q7_stats.scanned,(unsigned long long)q7_stats.screened,(unsigned long long)q7_stats.rejected,(unsigned long long)q7_stats.budget_rejects,(unsigned long long)q7_stats.invalidations,(unsigned long long)q7_stats.group_rebuilds,(unsigned long long)q7_stats.weak_triggers,(unsigned long long)q7_stats.peak_index_bytes);
#endif
  if(mapped)munmap(mapped,mapped_size);if(fd>=0)close(fd);
 }
 void write_all(const char* p,size_t n,uint64_t offset){while(n){ssize_t w=pwrite(fd,p,n,static_cast<off_t>(offset));if(w<0){if(errno==EINTR)continue;ioerror("write data");}if(!w)fail("IO","zero-length write");p+=w;n-=w;offset+=w;}}
 void remap(){if(mapped){munmap(mapped,mapped_size);mapped=nullptr;}mapped_size=end;if(end){void* p=mmap(nullptr,mapped_size,PROT_READ,MAP_SHARED,fd,0);if(p==MAP_FAILED)ioerror("map data");mapped=static_cast<char*>(p);}}
 void flush(bool remap_rows=true){if(!buffered.empty()){write_all(buffered.data(),buffered.size(),end-buffered.size());buffered.clear();}if(remap_rows)remap();}
 void truncate(uint64_t offset){buffered.clear();if(ftruncate(fd,offset))ioerror("truncate data");end=offset;remap();}
 uint64_t append(const std::vector<char>& payload){if(payload.size()>UINT32_MAX)fail("LIMIT","record too large");uint64_t at=end+header;u32(buffered,magic);u32(buffered,static_cast<uint32_t>(payload.size()));u64(buffered,hash_bytes(payload.data(),payload.size()));buffered.insert(buffered.end(),payload.begin(),payload.end());end+=header+payload.size();if(buffered.size()>1024*1024){write_all(buffered.data(),buffered.size(),end-buffered.size());buffered.clear();}return at;}
 Table& table(const std::string& n){auto it=tables.find(n);if(it==tables.end())fail("NOT_FOUND","unknown table: "+n);return it->second;}
 size_t column(const Table& t,const std::string& n)const{for(size_t i=0;i<t.columns.size();++i)if(t.columns[i].name==n)return i;fail("NOT_FOUND","unknown column: "+n);}

 size_t vector_span(const char* p,size_t width,const char* limit=nullptr)const{
  if(!limit)limit=mapped+mapped_size;
  if(p>limit)fail("CORRUPT","vector outside row");
  if(!packed_storage){if(width>size_t(limit-p)/4)fail("CORRUPT","truncated raw vector");return 4*width;}
  if(size_t(limit-p)<4)fail("CORRUPT","truncated vector descriptor");
  const unsigned kind=static_cast<unsigned char>(p[0]);const int scale=static_cast<int8_t>(p[1]);
  if(kind>=4){size_t bytes=0;if(!fraction_storage||!fraction_codec::valid(p,width,size_t(limit-p),bytes))fail("CORRUPT","invalid fraction vector");return bytes;}

  if(kind>3||p[2]||p[3]||(kind&&(scale< -126||scale>104)))fail("CORRUPT","invalid vector descriptor");
  const size_t unit=kind?3:4;if(width>(size_t(limit-p)-4)/unit)fail("CORRUPT","truncated encoded vector");return 4+unit*width;
 }
 size_t column_span(const char* p,const Column& c,const char* limit=nullptr)const{
  if(!limit)limit=mapped+mapped_size;
  if(p>limit)fail("CORRUPT","column outside row");
  if(c.type==Type::Integer){if(size_t(limit-p)<8)fail("CORRUPT","truncated integer");return 8;}
  if(c.type==Type::Text){if(size_t(limit-p)<4)fail("CORRUPT","truncated string length");size_t n=get32(p);if(n>size_t(limit-p)-4)fail("CORRUPT","truncated string");return 4+n;}
  return vector_span(p,c.width,limit);
 }
 __attribute__((noinline)) const char* fraction_data(uint64_t offset,size_t width)const{
  if(fraction_cached_offset!=offset||fraction_scratch.size()!=width){
   fraction_cached_offset=UINT64_MAX;fraction_scratch.resize(width);
#if defined(__GNUC__) && defined(__x86_64__)
   if(__builtin_cpu_supports("avx2"))fraction_codec::decode_avx2(mapped+offset,width,fraction_scratch.data());else
#endif
   fraction_codec::decode_scalar(mapped+offset,width,fraction_scratch.data());
   fraction_cached_offset=offset;
  }
  return reinterpret_cast<const char*>(fraction_scratch.data());
 }
 float vector_component(uint64_t offset,size_t i,size_t width)const{
  const char* p=mapped+offset;if(packed_storage&&uint8_t(p[0])>=4){fraction_data(offset,width);return fraction_scratch[i];}if(packed_storage)return packed_vector::scalar(p,i);
  float value;std::memcpy(&value,p+4*i,4);return value;
 }
 double stored_distance(uint64_t offset,const std::vector<float>& query)const{
  const char* p=mapped+offset;
  if(packed_storage&&uint8_t(p[0])>=4)return squared_distance(fraction_data(offset,query.size()),query);
  if(!packed_storage)return squared_distance(p,query);
  if(!p[0])return squared_distance(p+4,query);
#if defined(__GNUC__) && defined(__x86_64__)
  if(__builtin_cpu_supports("avx2"))return packed_vector::exact_avx2(p,query);
#endif
  auto decoded=packed_vector::decode(p,query.size());return squared_distance(reinterpret_cast<const char*>(decoded.data()),query);
 }
#ifdef __SSE2__
 float stored_screen(uint64_t offset,const std::vector<float>& query)const{
  const char* p=mapped+offset;
  if(packed_storage&&uint8_t(p[0])>=4){
#if defined(__GNUC__) && defined(__x86_64__)
   if(__builtin_cpu_supports("avx2")&&uint8_t(p[1])>=24&&uint8_t(p[1])<=230)return fraction_codec::coarse_screen(p,query);
#endif
   const char* values=fraction_data(offset,query.size());
#if defined(__GNUC__) && defined(__x86_64__)
   if(__builtin_cpu_supports("avx2"))return distance_screen_avx2(values,query);
#endif
   return distance_screen_sse2(values,query);
  }

#if defined(__GNUC__) && defined(__x86_64__)
  const bool avx=__builtin_cpu_supports("avx2");
  if(packed_storage&&p[0]&&avx)return packed_vector::screen_avx2(p,query);
#endif
  std::vector<float> decoded;
  if(packed_storage){if(p[0]){decoded=packed_vector::decode(p,query.size());p=reinterpret_cast<const char*>(decoded.data());}else p+=4;}
#if defined(__GNUC__) && defined(__x86_64__)
  if(avx)return distance_screen_avx2(p,query);
#endif
  return distance_screen_sse2(p,query);
 }
#endif

 Ref row_ref(const Table& t,uint64_t offset,const char* record_end=nullptr){if(offset>mapped_size)fail("CORRUPT","row outside file");Ref r{offset,0};const char* p=mapped+offset;for(const auto& c:t.columns){if(c.type==Type::Vector)r.vector=p-mapped;p+=column_span(p,c,record_end);}if(record_end&&p!=record_end)fail("CORRUPT","unexpected row suffix");return r;}
 Value value(const Table& t,const Ref& r,size_t col)const{
  const char* p=mapped+r.row;
  for(size_t i=0;i<col;++i){const auto& c=t.columns[i];p+=column_span(p,c);}
  const auto& c=t.columns[col];if(c.type==Type::Integer)return static_cast<int64_t>(get64(p));if(c.type==Type::Text)return std::string(p+4,get32(p));
  if(packed_storage&&uint8_t(p[0])>=4){fraction_data(uint64_t(p-mapped),c.width);return fraction_scratch;}
  if(packed_storage)return packed_vector::decode(p,c.width);std::vector<float> a(c.width);std::memcpy(a.data(),p,c.width*4);return a;
 }
 Row read_row(const Table& t,const Ref& r)const{Row out;out.reserve(t.columns.size());for(size_t i=0;i<t.columns.size();++i)out.push_back(value(t,r,i));return out;}
 __attribute__((noinline)) void encode_vector(std::vector<char>& out,const std::vector<float>& values){
  const size_t first=out.size();packed_vector::encode(out,values);
  if(fraction_storage&&!out[first]){std::vector<char> next;if(fraction_codec::encode(next,values)){out.resize(first);out.insert(out.end(),next.begin(),next.end());}}
 }
 void encode_row(std::vector<char>& out,const Table& t,const Row& row){for(size_t i=0;i<row.size();++i){auto& c=t.columns[i];if(c.type==Type::Integer)u64(out,static_cast<uint64_t>(std::get<int64_t>(row[i])));else if(c.type==Type::Text)str(out,std::get<std::string>(row[i]));else{auto& a=std::get<std::vector<float>>(row[i]);if(packed_storage)encode_vector(out,a);else{const char* p=reinterpret_cast<const char*>(a.data());out.insert(out.end(),p,p+a.size()*4);}}}}
 uint64_t append_row(const std::string& name,const Table& t,const Row& row){
  // Complete and checksum a frame before writing it. Any exception is handled
  // by execute's statement-start truncate, including earlier buffered frames.
  const size_t frame=buffered.size();u32(buffered,magic);u32(buffered,0);u64(buffered,0);
  const size_t payload=buffered.size();buffered.push_back(2);str(buffered,name);const size_t row_start=buffered.size();encode_row(buffered,t,row);
  const size_t size=buffered.size()-payload;if(size>UINT32_MAX)fail("LIMIT","record too large");
  const auto hash=hash_bytes(buffered.data()+payload,size);for(int i=0;i<4;++i)buffered[frame+4+i]=static_cast<char>(size>>(8*i));for(int i=0;i<8;++i)buffered[frame+8+i]=static_cast<char>(hash>>(8*i));
  const uint64_t result=end+row_start-frame;end+=header+size;
  if(buffered.size()>1024*1024){write_all(buffered.data(),buffered.size(),end-buffered.size());buffered.clear();}return result;
 }
 void apply_frame(uint64_t at){const char* payload=mapped+at+header;Reader r{payload,payload+get32(mapped+at+4)};r.need(1);unsigned kind=static_cast<unsigned char>(*r.p++);if(kind==4)return;
  std::string name=r.text();
  if(kind==1){Table t;uint32_t n=r.n32();for(uint32_t i=0;i<n;++i){Column c;c.name=r.text();auto type=r.n32();if(type>2)fail("CORRUPT","invalid schema type");c.type=static_cast<Type>(type);c.width=r.n32();c.primary=r.n32()!=0;if(c.primary)t.primary=i;if(c.type==Type::Vector)t.vector=static_cast<int>(i);t.columns.push_back(std::move(c));}tables.emplace(name,std::move(t));}
  else if(kind==2){Table& t=table(name);uint64_t offset=r.p-mapped;Ref ref=row_ref(t,offset,r.end);int64_t id=std::get<int64_t>(value(t,ref,t.primary));t.rows[id]=ref;}
  else if(kind==6){
   if(!fraction_storage)fail("CORRUPT","grouped frame in legacy database");
   Table& t=table(name);const uint32_t count=r.n32();if(!count)fail("CORRUPT","empty grouped frame");
   for(uint32_t j=0;j<count;++j){
    Ref ref{uint64_t(r.p-mapped),0};
    for(const auto& c:t.columns){if(c.type==Type::Vector)ref.vector=uint64_t(r.p-mapped);r.p+=column_span(r.p,c,r.end);}
    const int64_t id=std::get<int64_t>(value(t,ref,t.primary));t.rows[id]=ref;
   }
   if(r.p!=r.end)fail("CORRUPT","grouped frame trailing bytes");
  }
  else if(kind==3){table(name).rows.erase(static_cast<int64_t>(r.n64()));}
  else if(kind==5){std::string index=r.text(),col=r.text();table(name).indexes.emplace(std::move(index),std::move(col));}
  else fail("CORRUPT","invalid record type");
 }
 void recover(){uint64_t at=8,start=8;committed=8;while(at+header<=end){const char* h=mapped+at;uint32_t len=get32(h+4);if(get32(h)!=magic||len==0||len>end-at-header)break;if(hash_bytes(h+header,len)!=get64(h+8))break;
   if(static_cast<unsigned char>(h[header])==4){if(len!=1)fail("CORRUPT","invalid commit marker");for(uint64_t p=start;p<at;p+=header+get32(mapped+p+4))apply_frame(p);committed=at+header+len;start=committed;}at+=header+len;
  }if(end!=committed)truncate(committed);tx_start=committed;
 }
 void undo_to(size_t n){while(undo.size()>n){auto u=std::move(undo.back());undo.pop_back();if(u.kind==Undo::TableCreate)tables.erase(u.table);else if(u.kind==Undo::IndexCreate)table(u.table).indexes.erase(u.name);else{auto& rows=table(u.table).rows;if(u.old)rows[u.id]=*u.old;else rows.erase(u.id);}}}
 // Statements already map their new rows. A commit adds only a marker, which
 // queries never read; keep the existing mapping but synchronize all writes.
 void commit(){append(std::vector<char>{4});flush(false);if(fdatasync(fd))ioerror("commit sync");committed=end;tx_start=end;undo.clear();transaction=false;}
 void row_undo(const std::string& name,int64_t id){auto& rows=table(name).rows;auto it=rows.find(id);Undo u{Undo::RowChange,name,"",id,std::nullopt};if(it!=rows.end())u.old=it->second;undo.push_back(std::move(u));}
 std::vector<CP> conditions(const Table& t,const std::vector<Predicate>& in){std::vector<CP> out;for(auto& p:in){size_t col=column(t,p.column);if(t.columns[col].type==Type::Vector)fail("TYPE","vector comparisons are unsupported");matches_op(0,p.op);Value v;
   // A filter string may exceed the column's maximum stored length; it simply cannot equal it.
   if(t.columns[col].type==Type::Text){if(!std::holds_alternative<std::string>(p.value))fail("TYPE","string comparison expected");utf8_count(std::get<std::string>(p.value));v=p.value;}else v=normalize(p.value,t.columns[col]);out.push_back({col,p.op,std::move(v)});
  }return out;
 }
 bool matches(const Table& t,const Ref& ref,const std::vector<CP>& where)const{
  for(auto& predicate:where){
   const char* p=mapped+ref.row;
   for(size_t i=0;i<predicate.column;++i){const auto& c=t.columns[i];p+=column_span(p,c);}
   int cmp;
   if(t.columns[predicate.column].type==Type::Integer){const auto a=static_cast<int64_t>(get64(p)),b=std::get<int64_t>(predicate.value);cmp=(a>b)-(a<b);}
   else cmp=std::string_view(p+4,get32(p)).compare(std::get<std::string>(predicate.value));
   if(!matches_op(cmp,predicate.op))return false;
  }
  return true;
 }
 const std::vector<ScanRow>* cached_scan(const std::string& name,const Table& t,const std::vector<CP>& predicates){
  // Large tables keep the original streaming path. Bound both cache metadata
  // and temporary construction space independently of database/vector size.
  // Persistent offsets stay 64-bit. Only this bounded cache uses 32-bit offsets.
  if(end>UINT32_MAX||t.rows.size()>scan_cache_budget/sizeof(ScanRow)||predicates.size()>16)return nullptr;
  size_t text_bytes=name.size();for(const auto& p:predicates)if(auto s=std::get_if<std::string>(&p.value))text_bytes+=s->size();
  if(text_bytes>4096)return nullptr;
  size_t found=scan_cache.size();
  for(size_t index=0;index<scan_cache.size();++index){auto& entry=scan_cache[index];
   if(entry.table!=name||entry.predicates.size()!=predicates.size())continue;
   bool same=true;for(size_t i=0;i<predicates.size();++i){const auto& a=entry.predicates[i];const auto& b=predicates[i];if(a.column!=b.column||a.op!=b.op||a.value!=b.value){same=false;break;}}
   if(same){found=index;break;}
  }
  auto evict=[&]{auto victim=std::min_element(scan_cache.begin(),scan_cache.end(),[](const ScanCache& a,const ScanCache& b){return a.touched<b.touched;});scan_cache_bytes-=victim->rows.capacity()*sizeof(ScanRow);scan_cache.erase(victim);};
  if(found==scan_cache.size()){
   // First sighting only records a bounded probation entry. One-off filters and
   // a single query between writes do not allocate/build a candidate list.
   if(scan_cache.size()>=16)evict();
   scan_cache.push_back({name,predicates,{},false,++scan_cache_clock});return nullptr;
  }
  scan_cache[found].touched=++scan_cache_clock;
  if(scan_cache[found].ready)return &scan_cache[found].rows;
  scan_cache.erase(scan_cache.begin()+found);
  ScanCache entry{name,predicates,{},true,scan_cache_clock};size_t count=t.rows.size();if(!predicates.empty()){count=0;for(const auto& item:t.rows)count+=matches(t,item.second,predicates);}entry.rows.reserve(count);
  for(const auto& item:t.rows)if(matches(t,item.second,predicates))entry.rows.push_back({item.first,static_cast<uint32_t>(item.second.row),static_cast<uint32_t>(item.second.vector)});

  std::sort(entry.rows.begin(),entry.rows.end(),[](const ScanRow& a,const ScanRow& b){return a.vector<b.vector;});
  const size_t bytes=entry.rows.capacity()*sizeof(ScanRow);
  while(!scan_cache.empty()&&(scan_cache_bytes+bytes>scan_cache_budget||scan_cache.size()>=16)){
   evict();
  }
  scan_cache_bytes+=bytes;scan_cache.push_back(std::move(entry));return &scan_cache.back().rows;
 }


 static constexpr size_t q4_budget=1024*1024,q4_overhead=32768,q4_no_column=SIZE_MAX;
 struct Q4Group {uint32_t first,count,code;};
 std::vector<uint8_t> q4_codes;std::vector<float> q4_radius;std::vector<ScanRow> q4_rows;std::vector<Q4Group> q4_groups;
 std::string q4_table,q4_seen,q4_failed;
 double q4_lo=0,q4_hi=0,q4_step=0,q4_slack=0;
 size_t q4_group_column=q4_no_column;bool q4_group_attempted=false;bool q4_preselection_ready=false;bool q4_cost_guard=false,q4_fractional_majority=false;uint64_t q4_generation=1;bool q4_prefetch_packed=false;
 static constexpr size_t q7_budget=2*1024*1024,q7_overhead=65536;
 std::vector<float> q7_tile_radii;
 q7::Index q7_index;std::string q7_table,q7_failed;
#ifdef MVDB_Q7_TEST_COUNTERS
 struct Q7Stats {uint64_t builds=0,eligible_queries=0,scanned=0,screened=0,rejected=0,budget_rejects=0,invalidations=0,group_rebuilds=0,weak_triggers=0,peak_index_bytes=0;}q7_stats;
#endif
 const char* q4_column_data(const Table& t,const ScanRow& row,size_t column)const{
  const char* p=mapped+row.row;for(size_t i=0;i<column;++i){const auto& c=t.columns[i];p+=column_span(p,c);}return p;
 }
 int q4_compare_rows(const Table& t,const ScanRow& a,const ScanRow& b,size_t col)const{
  const char* x=q4_column_data(t,a,col);const char* y=q4_column_data(t,b,col);
  if(t.columns[col].type==Type::Integer){int64_t i=static_cast<int64_t>(get64(x)),j=static_cast<int64_t>(get64(y));return (i>j)-(i<j);}
  return std::string_view(x+4,get32(x)).compare(std::string_view(y+4,get32(y)));
 }
 int q4_compare_value(const Table& t,const ScanRow& row,const Value& key)const{
  const char* p=q4_column_data(t,row,q4_group_column);
  if(t.columns[q4_group_column].type==Type::Integer){int64_t i=static_cast<int64_t>(get64(p)),j=std::get<int64_t>(key);return (i>j)-(i<j);}
  return std::string_view(p+4,get32(p)).compare(std::get<std::string>(key));
 }
 bool q4_reused_equal_column(const std::string& name,const Table& t,const std::vector<CP>& predicates)const{
  if(predicates.size()!=1||predicates[0].op!="="||predicates[0].column==t.primary)return false;
  const auto& p=predicates[0];
  for(const auto& entry:scan_cache){if(entry.table!=name||entry.predicates.size()!=1)continue;const auto& previous=entry.predicates[0];
   if(p.column==previous.column&&p.op==previous.op)return true;
  }
  return false;
 }
 bool prepare_q4(const std::string& name,Table& t,size_t width,const std::vector<CP>& predicates){
  if(!q7_index.codes.empty()){
   if(q7_table==name)return false;
   // The single coarse-index slot changes table. Never retain two payloads.
   std::vector<float>().swap(q7_tile_radii);q7_index=q7::Index{};q7_table.clear();q4_table.clear();
   std::vector<ScanRow>().swap(q4_rows);std::vector<Q4Group>().swap(q4_groups);q4_group_column=q4_no_column;q4_group_attempted=false;
  }
  if(t.q4_weak_generation==q4_generation)return false;
  const bool same=q4_table==name&&!q4_codes.empty();
  const bool equality=predicates.size()==1&&predicates[0].op=="="&&predicates[0].column!=t.primary;
  if(!predicates.empty()&&!equality)return false;
  size_t grouping=q4_no_column;
  if(equality&&(!same||!q4_group_attempted)&&q4_reused_equal_column(name,t,predicates))grouping=predicates[0].column;
  if(same&&grouping==q4_no_column)return predicates.empty()||(equality&&q4_group_column==predicates[0].column);
  const size_t pairs=(width+1)/2,padded=(t.rows.size()+31)/32*32;
  if(width<32||width>512||t.rows.size()<256||end>UINT32_MAX||name.size()>4096||padded>(q4_budget-q4_overhead)/(pairs+sizeof(ScanRow))||q4_failed==name)return false;
  if(!same&&grouping==q4_no_column){if(equality)return false;if(q4_seen!=name){q4_seen=name;return false;}}
  double lo=INFINITY,hi=-INFINITY;
  for(const auto& item:t.rows)for(size_t j=0;j<width;++j){float f=vector_component(item.second.vector,j,width);lo=std::min(lo,double(f));hi=std::max(hi,double(f));}
  if(!(hi>lo)){q4_failed=name;return false;}
  q4_preselection_ready=false;q4_cost_guard=false;q4_fractional_majority=false;q4_table.clear();std::vector<uint8_t>().swap(q4_codes);std::vector<float>().swap(q4_radius);std::vector<ScanRow>().swap(q4_rows);std::vector<Q4Group>().swap(q4_groups);
  q4_group_attempted=grouping!=q4_no_column;q4_group_column=grouping;
  q4_rows.reserve(t.rows.size());
  for(const auto& item:t.rows)q4_rows.push_back({item.first,static_cast<uint32_t>(item.second.row),static_cast<uint32_t>(item.second.vector)});
  auto sort_physical=[&]{std::sort(q4_rows.begin(),q4_rows.end(),[](const ScanRow&a,const ScanRow&b){return a.vector<b.vector;});};
  size_t groups=1,code_bytes=padded*pairs;
  if(grouping!=q4_no_column){
   std::sort(q4_rows.begin(),q4_rows.end(),[&](const ScanRow&a,const ScanRow&b){int c=q4_compare_rows(t,a,b,grouping);return c<0||(c==0&&a.vector<b.vector);});
   groups=0;code_bytes=0;
   for(size_t first=0;first<q4_rows.size();){size_t last=first+1;while(last<q4_rows.size()&&q4_compare_rows(t,q4_rows[first],q4_rows[last],grouping)==0)++last;++groups;code_bytes+=((last-first+31)/32*32)*pairs;first=last;}
   if(code_bytes+(code_bytes/(32*pairs))*sizeof(float)+q4_rows.capacity()*sizeof(ScanRow)+groups*sizeof(Q4Group)+q4_overhead>q4_budget){
    q4_group_column=q4_no_column;groups=1;code_bytes=padded*pairs;sort_physical();
   }
  }else sort_physical();
  if(code_bytes+(code_bytes/(32*pairs))*sizeof(float)+q4_rows.capacity()*sizeof(ScanRow)+groups*sizeof(Q4Group)+q4_overhead>q4_budget){q4_rows.clear();return false;}
  q4_groups.reserve(groups);q4_codes.resize(code_bytes);q4_radius.assign(code_bytes/(32*pairs),0);
  size_t code_offset=0;
  for(size_t first=0;first<q4_rows.size();){size_t last=q4_rows.size();if(q4_group_column!=q4_no_column){last=first+1;while(last<q4_rows.size()&&q4_compare_rows(t,q4_rows[first],q4_rows[last],q4_group_column)==0)++last;}
   q4_groups.push_back({static_cast<uint32_t>(first),static_cast<uint32_t>(last-first),static_cast<uint32_t>(code_offset)});code_offset+=((last-first+31)/32*32)*pairs;first=last;
  }
  q4_lo=lo;q4_hi=hi;q4_step=(hi-lo)/15;
  q4_slack=64*std::numeric_limits<double>::epsilon()*(std::max(std::abs(lo),std::abs(hi))/q4_step+16);
  const double radius_slack=4*q4_slack*std::sqrt(double(width));
  for(const auto& group:q4_groups)for(size_t i=0;i<group.count;++i){double residual=0;
   for(size_t j=0;j<width;++j){float f=vector_component(q4_rows[group.first+i].vector,j,width);
    const double scaled=(double(f)-lo)/q4_step;const uint8_t code=static_cast<uint8_t>(std::min(15.0,std::max(0.0,std::floor(scaled+0.5))));
    q4_codes[group.code+(i/32)*32*pairs+(j/2)*32+i%32]|=code<<((j%2)*4);
    const double delta=scaled-code;residual+=delta*delta;
   }
   // Includes rounding in residual summation and both source/query normalization.
   const float radius=std::nextafter(static_cast<float>((std::sqrt(residual)*(1+1e-10)+radius_slack)*(1+1e-10)),INFINITY);
   float& block=q4_radius[group.code/(32*pairs)+i/32];block=std::max(block,radius);
  }
  // Packed-only survivor hints avoid imposing extra work on RAW storage.
  q4_prefetch_packed=packed_storage;
  if(q4_prefetch_packed)for(const auto& row:q4_rows)if(!mapped[row.vector]){q4_prefetch_packed=false;break;}
  // Cache the same bounded format sample used by the precision selector.
  q4_fractional_majority=false;
  if(packed_storage&&!q4_rows.empty()){
   const size_t samples=std::min<size_t>(64,q4_rows.size());size_t fractional=0;
   for(size_t i=0;i<samples;++i)fractional+=static_cast<uint8_t>(mapped[q4_rows[i*q4_rows.size()/samples].vector])>=4;
   q4_fractional_majority=fractional*2>=samples;
  }
  q4_table=name;return predicates.empty()||(equality&&q4_group_column==predicates[0].column);
 }


 // Q4 and Q7 share this one visible-row/group layout. Q7's larger explicitly
 // bounded payload is only attempted after Q4 has actually been retired.
 bool prepare_q7(const std::string& name,Table& t,size_t width,const std::vector<CP>& predicates){
  if(width<32||width>512||t.rows.size()<256||end>UINT32_MAX||name.size()>4096||q7_failed==name)return false;
  const bool equality=predicates.size()==1&&predicates[0].op=="="&&predicates[0].column!=t.primary;
  if(!predicates.empty()&&!equality)return false;
  const bool same=q7_table==name&&!q7_index.codes.empty();
  const bool layout=q4_table==name&&q4_rows.size()==t.rows.size()&&!q4_rows.empty();
  size_t grouping=layout?q4_group_column:q4_no_column;
  bool regroup=false;
  if(equality&&grouping!=predicates[0].column){
   if((layout&&q4_group_attempted)||!q4_reused_equal_column(name,t,predicates))return false;
   grouping=predicates[0].column;regroup=true;
  }
  if(same&&!regroup)return true;
  // The compact screen admits more rows for exact refinement. Keep seven
  // bits when refinement usually requires reconstructing fractional bits.
  bool nibbles=__builtin_cpu_supports("avx2") && q4_preselection_ready
             && (same ? q7_index.nibbles : !q4_codes.empty());
  if(nibbles && !same && packed_storage && !q4_rows.empty()){
   const size_t samples=std::min<size_t>(64,q4_rows.size());
   size_t fractional=0;
   for(size_t i=0;i<samples;++i){
    const size_t row=i*q4_rows.size()/samples;
    fractional+=static_cast<uint8_t>(mapped[q4_rows[row].vector])>=4;
   }
   nibbles=fractional*2<samples;
  }
  const size_t stride=(width+31)/32*32, disk_stride=nibbles?stride/2:stride;
  auto reject_budget=[&]{
   MVDB_Q7_COUNT(budget_rejects,1);std::vector<float>().swap(q7_tile_radii);q7_index=q7::Index{};q7_table.clear();q7_failed=name;q4_table.clear();
   std::vector<ScanRow>().swap(q4_rows);std::vector<Q4Group>().swap(q4_groups);q4_group_column=q4_no_column;q4_group_attempted=false;return false;
  };
  if(t.rows.size()>(q7_budget-q7_overhead-sizeof(Q4Group))/(disk_stride+sizeof(ScanRow)+sizeof(int32_t)+sizeof(float)))return reject_budget();
  double lo=q4_lo,hi=q4_hi;
  if(!layout){
   lo=INFINITY;hi=-INFINITY;
   for(const auto& item:t.rows)for(size_t j=0;j<width;++j){const double f=vector_component(item.second.vector,j,width);lo=std::min(lo,f);hi=std::max(hi,f);}
  }
  if(!(hi>lo)){q7_failed=name;return false;}
  // Release the old representation before allocating or regrouping the new one.
  std::vector<float>().swap(q7_tile_radii);q7_index=q7::Index{};q7_table.clear();q4_table.clear();
  std::vector<uint8_t>().swap(q4_codes);std::vector<float>().swap(q4_radius);
  try{
   if(!layout){
    std::vector<ScanRow>().swap(q4_rows);q4_rows.reserve(t.rows.size());
    for(const auto& item:t.rows)q4_rows.push_back({item.first,static_cast<uint32_t>(item.second.row),static_cast<uint32_t>(item.second.vector)});
   }
   auto physical=[&]{std::sort(q4_rows.begin(),q4_rows.end(),[](const ScanRow& a,const ScanRow& b){return a.vector<b.vector;});};
   size_t groups=1;
   if(grouping!=q4_no_column){
    std::sort(q4_rows.begin(),q4_rows.end(),[&](const ScanRow& a,const ScanRow& b){const int c=q4_compare_rows(t,a,b,grouping);return c<0||(c==0&&a.vector<b.vector);});
    groups=0;for(size_t first=0;first<q4_rows.size();){size_t last=first+1;while(last<q4_rows.size()&&q4_compare_rows(t,q4_rows[first],q4_rows[last],grouping)==0)++last;++groups;first=last;}
   }else physical();
   const size_t tile_rows=q7_tiles::round_rows(q4_rows.size());
   const size_t payload=tile_rows*(disk_stride+2*sizeof(int32_t))+(tile_rows/32)*sizeof(float);
   const size_t fixed=payload+q4_rows.capacity()*sizeof(ScanRow)+q7_overhead;
   if(fixed>q7_budget)return reject_budget();
   // High-cardinality grouping may not fit even when the physical index does.
   // Retain a correct ungrouped Q7 index; this predicate uses the old scan cache.
   if(groups>(q7_budget-fixed)/sizeof(Q4Group)){
    MVDB_Q7_COUNT(budget_rejects,1);grouping=q4_no_column;groups=1;physical();
   }
   if(fixed>q7_budget||groups>(q7_budget-fixed)/sizeof(Q4Group))return reject_budget();
   std::vector<Q4Group>().swap(q4_groups);q4_groups.reserve(groups);
   for(size_t first=0;first<q4_rows.size();){size_t last=q4_rows.size();if(grouping!=q4_no_column){last=first+1;while(last<q4_rows.size()&&q4_compare_rows(t,q4_rows[first],q4_rows[last],grouping)==0)++last;}
    q4_groups.push_back({static_cast<uint32_t>(first),static_cast<uint32_t>(last-first),0});first=last;
   }
   // Choose a robust coding interval from a bounded deterministic sample.
   // This affects codes only: normalized_code retains the full clipping
   // residual for every source/query coordinate, including unsampled extremes.
   // Track order statistics with duplicates (not distinct values), so exactly
   // one sampled low/high outlier is trimmed. No sample array is allocated.
   const double data_lo=lo,data_hi=hi;
   const size_t sample_rows=std::min(q4_rows.size(),size_t(8192)/width);
   double low_first=INFINITY,low_second=INFINITY,high_first=-INFINITY,high_second=-INFINITY;
   for(size_t sample=0;sample<sample_rows;++sample){
    const size_t at=static_cast<size_t>(uint64_t(sample)*(q4_rows.size()-1)/(sample_rows-1));
    for(size_t j=0;j<width;++j){
     const double value=vector_component(q4_rows[at].vector,j,width);
     if(value<low_first){low_second=low_first;low_first=value;}else if(value<low_second)low_second=value;
     if(value>high_first){high_second=high_first;high_first=value;}else if(value>high_second)high_second=value;
    }
   }
   if(std::isfinite(low_second)&&std::isfinite(high_second)&&high_second>low_second){
    // Allow a small halo around the sample, preserving most ordinary tails.
    // Endpoints remain finite float32 and never exceed the observed data range.
    const double padding=(high_second-low_second)*0.125;
    const double sampled_lo=double(float(std::max(data_lo,low_second-padding)));
    const double sampled_hi=double(float(std::min(data_hi,high_second+padding)));
    // Keep ordinary distributions on the original interval. Narrow it only
    // when the global span is at least twice the padded sampled span; this
    // is an efficiency heuristic, never a premise of the residual bound.
    if(data_hi-data_lo>2*(sampled_hi-sampled_lo)){
     lo=sampled_lo;hi=sampled_hi;
    }
   }
   auto& index=q7_index;index.rows=q4_rows.size();index.dimensions=width;index.stride=stride;index.lo=lo;index.hi=hi;index.nibbles=nibbles;index.step=(hi-lo)/(nibbles?120.0:127.0);
   const double g2=q7::gamma(2);index.alpha=q7::div_up(g2,q7::downward(1-g2));index.residual_denominator=q7::downward(1-q7::gamma(width+3));index.kernel_denominator=index.residual_denominator;
   const size_t padded = q7_tiles::round_rows(index.rows);
   index.codes.assign(padded*disk_stride,0);index.source_stat.resize(padded);
   q7_tile_radii.assign(padded/32, 0);
   const size_t actual=index.payload_bytes()+q7_tile_radii.capacity()*sizeof(float)+padded*sizeof(int32_t)+q4_rows.capacity()*sizeof(ScanRow)+q4_groups.capacity()*sizeof(Q4Group)+q7_overhead;
   if(actual>q7_budget)return reject_budget();
   // Reuse one bounded scratch row, never a full vector copy of the table.
   std::vector<float> values(width);
   std::vector<uint8_t> code(stride,0);
   for(size_t i=0;i<q4_rows.size();++i){for(size_t j=0;j<width;++j)values[j]=vector_component(q4_rows[i].vector,j,width);
    const float radius=q7::float_up(index.normalized_code(values,code.data(),&index.source_stat[i],nibbles));
    if(nibbles) q7_tiles::pack_nibbles(code,width);
    q7_tiles::store(index.codes.data(),disk_stride,i,code.data());
    q7_tile_radii[i/32]=std::max(q7_tile_radii[i/32],radius);
   }
   q4_lo=data_lo;q4_hi=data_hi;q4_group_column=grouping;q4_group_attempted=regroup||(layout&&q4_group_attempted)||grouping!=q4_no_column;
   q4_table=name;q7_table=name;MVDB_Q7_COUNT(builds,1);if(regroup)MVDB_Q7_COUNT(group_rebuilds,1);
#ifdef MVDB_Q7_TEST_COUNTERS
   q7_stats.peak_index_bytes=std::max(q7_stats.peak_index_bytes,uint64_t(actual));
#endif
   return predicates.empty()||(equality&&grouping==predicates[0].column);
  }catch(const std::bad_alloc&){
   std::vector<float>().swap(q7_tile_radii);q7_index=q7::Index{};q7_table.clear();q7_failed=name;q4_table.clear();
   std::vector<ScanRow>().swap(q4_rows);std::vector<Q4Group>().swap(q4_groups);q4_group_column=q4_no_column;q4_group_attempted=false;return false;
  }
 }

 CE expression(const Table& t,const Expr& e){size_t col=column(t,e.column);if(e.distance){if(t.columns[col].type!=Type::Vector||e.query.size()!=t.columns[col].width)fail("INVALID_VALUE","distance dimension mismatch");for(float f:e.query)if(!std::isfinite(f))fail("INVALID_VALUE","distance query must be finite");}return {col,e.distance,e.query};}
 Value eval(const Table& t,const Ref& r,const CE& e)const{if(e.distance)return std::sqrt(stored_distance(r.vector,e.query));return value(t,r,e.column);}
 void select_into(const Select& q,const std::function<void(const std::vector<std::string>&)>& on_columns,const std::function<void(const Row&)>& on_row){auto& t=table(q.table);auto predicates=conditions(t,q.where);std::vector<CE> projection;std::vector<std::string> names;
  if(q.star){for(size_t i=0;i<t.columns.size();++i){projection.push_back({i,false,{}});names.push_back(t.columns[i].name);}}
  else{if(q.projection.empty())fail("SYNTAX","empty projection");for(auto& e:q.projection){projection.push_back(expression(t,e));names.push_back(e.alias.empty()?(e.distance?"L2_DISTANCE("+e.column+")":e.column):e.alias);}}
  CE order{};if(q.ordered){order=expression(t,q.order);if(!order.distance&&t.columns[order.column].type==Type::Vector)fail("TYPE","cannot ORDER BY vector");}
  on_columns(names);if(q.limit==0)return;
  auto project=[&](const Ref& ref){Row r;r.reserve(projection.size());for(auto& e:projection)r.push_back(eval(t,ref,e));on_row(r);};
  // Primary-key equality narrows both scans and filtered TopK without altering visibility.
  auto first=t.rows.begin(),last=t.rows.end();for(auto& p:predicates)if(p.column==t.primary&&p.op=="="){first=t.rows.find(std::get<int64_t>(p.value));last=first;if(last!=t.rows.end())++last;break;}
  if(!q.ordered||(!order.distance&&order.column==t.primary)){
   size_t emitted=0;
   if(q.ordered&&q.descending){for(auto it=last;it!=first;){--it;if(matches(t,it->second,predicates)){project(it->second);if(++emitted==q.limit)break;}}}
   else{for(auto it=first;it!=last;++it)if(matches(t,it->second,predicates)){project(it->second);if(++emitted==q.limit)break;}}
   return;
  }
  if(order.distance){
   struct DistanceCandidate {int64_t id;Ref ref;double distance;};
   std::vector<DistanceCandidate> best;best.reserve(std::min(q.limit,t.rows.size()));
   auto better=[&](const DistanceCandidate& a,const DistanceCandidate& b){if(a.distance==b.distance)return a.id<b.id;return q.descending?a.distance>b.distance:a.distance<b.distance;};
   bool screen=false;
#ifdef __SSE2__
   screen=!q.descending&&order.query.size()>=32&&order.query.size()<=4096;
#endif
#if defined(__GNUC__) && defined(__x86_64__)
   const bool avx_screen=__builtin_cpu_supports("avx2");(void)avx_screen;
#endif
   // Float SIMD is only a conservative rejection filter. All admitted distances
   // and final ordering still use the original double kernel. For n<=4096 this
   // factor exceeds the accumulated round-to-nearest error of subtraction,
   // squaring and n additions by a wide margin; the absolute term also covers
   // underflow (including flush-to-zero). Overflow/NaN and close ties fall back.
   const double screen_factor=1.0+8.0*(order.query.size()+4)*std::numeric_limits<float>::epsilon();
   const double screen_floor=16.0*order.query.size()*std::numeric_limits<float>::min();
   double fraction_threshold=-1,fraction_root=0;
   const double fraction_dimension=q7::sqrt_up(double(order.query.size()));
   auto consider=[&](int64_t id,const Ref& ref){
#ifdef __SSE2__
    if(screen&&best.size()==q.limit){
#if defined(__GNUC__) && defined(__x86_64__)
     const float rough=stored_screen(ref.vector,order.query);
#else
     const float rough=stored_screen(ref.vector,order.query);
#endif
     double exact_threshold=best.front().distance;
     if(packed_storage&&uint8_t(mapped[ref.vector])>=4){
      const char* descriptor=mapped+ref.vector;
      if(uint8_t(descriptor[1])>=24&&uint8_t(descriptor[1])<=230){
       if(fraction_threshold!=exact_threshold){fraction_threshold=exact_threshold;fraction_root=q7::sqrt_up(q7::mul_up(exact_threshold,1+1e-12));}
       const int exponent=int(uint8_t(descriptor[1]))-150+int(descriptor[0]==5);
       const double radius=q7::mul_up(fraction_dimension,std::ldexp(1.0,exponent));
       const double norm=q7::add_up(fraction_root,radius);exact_threshold=q7::mul_up(norm,norm);
      }
     }
     if(std::isfinite(rough)&&double(rough)>exact_threshold*screen_factor+screen_floor)return;
    }
#else
    (void)screen;(void)screen_factor;(void)screen_floor;
#endif
    DistanceCandidate c{id,ref,stored_distance(ref.vector,order.query)};
    if(best.size()<q.limit){best.push_back(c);std::push_heap(best.begin(),best.end(),better);}
    else if(better(c,best.front())){std::pop_heap(best.begin(),best.end(),better);best.back()=c;std::push_heap(best.begin(),best.end(),better);}
   };
   // Retain the primary-key equality shortcut; do not build a full-table cache
   // for a point lookup. Other scans can reuse contiguous visible row offsets.

#if defined(__GNUC__) && defined(__x86_64__)
   bool fastscan=false,q7_attempted=false;
   auto run_q7=[&]()->bool{
    const auto query=q7_index.query(order.query);if(!query.eligible)return false;
    size_t first_group=0,last_group=q4_groups.size();
    if(!predicates.empty()){
     size_t low=0,high=q4_groups.size();while(low<high){size_t mid=low+(high-low)/2;if(q4_compare_value(t,q4_rows[q4_groups[mid].first],predicates[0].value)<0)low=mid+1;else high=mid;}
     first_group=low;last_group=low;if(low<q4_groups.size()&&q4_compare_value(t,q4_rows[q4_groups[low].first],predicates[0].value)==0)++last_group;
    }
    MVDB_Q7_COUNT(eligible_queries,1);
    if(first_group!=last_group){
     const auto& tail=q4_groups[last_group-1];
#ifdef MVDB_Q7_TEST_COUNTERS
     q7_tiles::ScanStats tile_stats;
     auto* tile_stats_ptr=&tile_stats;
#else
     q7_tiles::ScanStats* tile_stats_ptr=nullptr;
#endif
     try {
      q7_tiles::scan(q7_index,q7_tile_radii,query,q4_groups[first_group].first,size_t(tail.first)+tail.count,
        [&](size_t i){const auto& row=q4_rows[i];consider(row.id,Ref{row.row,row.vector});},
        [&]{return best.size()==q.limit ? best.front().distance : double(INFINITY);},tile_stats_ptr);
     }catch(const std::bad_alloc&){
      // Query-local scratch is optional. Discard any seeds before the
      // existing exact fallback so a row cannot be counted twice.
      best.clear();return false;
     }
#ifdef MVDB_Q7_TEST_COUNTERS
     MVDB_Q7_COUNT(scanned,tile_stats.scanned);MVDB_Q7_COUNT(screened,tile_stats.screened);
     MVDB_Q7_COUNT(rejected,tile_stats.rejected);
#endif
    }
    return true;
   };
   if(screen&&!avx_screen&&t.rows.size()>=256
       && (predicates.empty()||(predicates.size()==1&&predicates[0].op=="="&&predicates[0].column!=t.primary))){
    // First eligible access stays on the existing exact scan. A later access
    // may build the bounded index; existing Q7 still validates table identity.
    if(q7_table==q.table||q4_seen==q.table){
     q7_attempted=true;
     if(prepare_q7(q.table,t,order.query.size(),predicates))fastscan=run_q7();
    }else q4_seen=q.table;
   }
   if(screen&&avx_screen&&q7_table==q.table&&!q7_index.codes.empty()){
    q7_attempted=true;if(prepare_q7(q.table,t,order.query.size(),predicates))fastscan=run_q7();
   }
   if(!fastscan && screen && avx_screen && q4_preselection_ready && q4_table==q.table
      && !q4_codes.empty() && q7_failed!=q.table && predicates.empty()
      && q7_tiles::round_rows(t.rows.size())*((order.query.size()+31)/32*32+2*sizeof(int32_t)) + q4_rows.capacity()*sizeof(ScanRow) + (q7_tiles::round_rows(t.rows.size())/32)*sizeof(float) + q4_groups.size()*sizeof(Q4Group) + q7_overhead <= q7_budget){
      if(!(q4_cost_guard&&q4_fractional_majority))t.q4_weak_generation=q4_generation;
#ifdef MVDB_Q7_TEST_COUNTERS
      else std::fprintf(stderr,"Q4_PROMOTION_GUARD retained=true fractional=true\n");
#endif
    }
    if(!fastscan&&screen&&avx_screen&&prepare_q4(q.table,t,order.query.size(),predicates)){
    bool inside=true;for(float f:order.query)if(double(f)<q4_lo||double(f)>q4_hi){inside=false;break;}
    if(inside){
     const size_t pairs=(order.query.size()+1)/2;
     std::vector<uint8_t> lut(pairs*64);
     q4_build_lut(order.query,q4_lo,q4_step,lut.data());
     double radius_threshold=-1,normalized_threshold=0;
     size_t first_group=0,last_group=q4_groups.size();
     if(!predicates.empty()){
      size_t low=0,high=q4_groups.size();while(low<high){size_t mid=low+(high-low)/2;if(q4_compare_value(t,q4_rows[q4_groups[mid].first],predicates[0].value)<0)low=mid+1;else high=mid;}
      first_group=low;last_group=low;if(low<q4_groups.size()&&q4_compare_value(t,q4_rows[q4_groups[low].first],predicates[0].value)==0)++last_group;
     }
     const size_t selected_rows=predicates.empty()?q4_rows.size():(first_group<last_group?q4_groups[first_group].count:0);
     bool q4_active=q.limit<selected_rows,q4_abandon=false;size_t q4_probe_left=q4_preselection_ready?0:128,q4_probe_rejected=0;size_t q4_observed=0,q4_rejected=0;
     bool look_ready=false;std::vector<uint16_t> look_lower;std::vector<uint8_t> look_seed;Q4LaneHints lane_hints;

     struct Hint {int32_t score;size_t row;};
     auto hint_better=[](const Hint&a,const Hint&b){return a.score<b.score||(a.score==b.score&&a.row<b.row);};
     std::vector<Hint> hints;hints.reserve(32);
     auto offer_hint=[&](int32_t score,size_t row){
      Hint x{score,row};
      if(hints.size()<32){hints.push_back(x);std::push_heap(hints.begin(),hints.end(),hint_better);}
      else if(hint_better(x,hints.front())){std::pop_heap(hints.begin(),hints.end(),hint_better);hints.back()=x;std::push_heap(hints.begin(),hints.end(),hint_better);}
     };

     for(size_t gi=first_group;gi<last_group;++gi){const auto& group=q4_groups[gi];
      for(size_t base=0;base<group.count;base+=32){
       // The original first 128 rejection probes still decide whether Q4 is weak.
       // Afterwards cache each remaining integer bound exactly once, refine a
       // few promising rows first, then visit every other row with the old bound.
       if(q4_active&&!q4_probe_left&&!look_ready&&(best.size()==q.limit||(q4_preselection_ready&&best.empty()))&&q4_rows.size()<65535){
        look_lower.resize(q4_codes.size()/pairs);look_seed.assign(q4_rows.size(),0);
        for(size_t hgi=gi;hgi<last_group;++hgi){const auto& hg=q4_groups[hgi];
         for(size_t hb=hgi==gi?base:0;hb<hg.count;hb+=32){
          uint16_t* dest=look_lower.data()+hg.code/pairs+hb;
          q4_block_lower(q4_codes.data()+hg.code+hb*pairs,lut.data(),pairs,dest);
          lane_hints.offer(dest,hg.first+hb,std::min(size_t(32),size_t(hg.count)-hb));
         }
        }
        for(size_t lane=0;lane<32;++lane)if(lane_hints.rows[lane]!=65535)offer_hint(lane_hints.scores[lane],lane_hints.rows[lane]);
        std::sort(hints.begin(),hints.end(),hint_better);
        for(const auto& h:hints){const auto& row=q4_rows[h.row];look_seed[h.row]=1;consider(row.id,Ref{row.row,row.vector});}
        look_ready=true;
       }
       alignas(32) uint16_t lower[32];
       const bool have_bounds=q4_active&&best.size()==q.limit;
       double block_threshold=0;
       if(have_bounds){
        if(look_ready)std::memcpy(lower,look_lower.data()+group.code/pairs+base,sizeof(lower));
        else q4_block_lower(q4_codes.data()+group.code+base*pairs,lut.data(),pairs,lower);
        if(radius_threshold!=best.front().distance){radius_threshold=best.front().distance;normalized_threshold=(std::sqrt(radius_threshold)/q4_step)*(1+1e-10);}
        const double radius=normalized_threshold+double(q4_radius[group.code/(32*pairs)+base/32]);
        block_threshold=radius*radius*0.55*(1+1e-10);
       }
       if(have_bounds&&!q4_probe_left){
        const size_t observed=std::min(size_t(32),size_t(group.count)-base);
        uint32_t live=q4_survivors(lower,block_threshold,observed);
        q4_observed+=observed;q4_rejected+=observed-size_t(__builtin_popcount(live));
        // Only prefetch rows already admitted by the unchanged conservative
        // mask. Every address is inside even the smallest supported packed span.
        // The second pass visits precisely the same row sequence as before.
        if(q4_prefetch_packed)for(uint32_t warm=live;warm;warm&=warm-1){
         const auto& row=q4_rows[group.first+base+__builtin_ctz(warm)];
         const char* data=mapped+row.vector;
         __builtin_prefetch(data,0,3);
         if(order.query.size()>=64)__builtin_prefetch(data+128,0,3);
         if(order.query.size()>=96)__builtin_prefetch(data+256,0,3);
         if(order.query.size()>=128)__builtin_prefetch(data+384,0,3);
        }
        while(live){const size_t i=base+__builtin_ctz(live);live&=live-1;if(look_ready&&look_seed[group.first+i])continue;const auto& row=q4_rows[group.first+i];consider(row.id,Ref{row.row,row.vector});}
        continue;
       }
       for(size_t i=base;i<std::min(base+32,size_t(group.count));++i){
        if(look_ready&&look_seed[group.first+i])continue;
        if(have_bounds&&q4_active){
         const bool reject=double(lower[i-base])>block_threshold;
         if(q4_probe_left){--q4_probe_left;q4_probe_rejected+=reject;
          // Abandon a weak index and discard partial candidates before the
          // original physical-order scan. No row can enter the heap twice.
          if(!q4_probe_left&&q4_probe_rejected<16){q4_abandon=true;break;}
         }
         if(reject)continue;
        }
        const auto& row=q4_rows[group.first+i];consider(row.id,Ref{row.row,row.vector});
       }
       if(q4_abandon)break;
      }
      if(q4_abandon)break;
     }
     if(q4_abandon){
      best.clear();t.q4_weak_generation=q4_generation;MVDB_Q7_COUNT(weak_triggers,1);
      // Keep only the shared offset/group layout for a bounded Q7 attempt.
      std::vector<uint8_t>().swap(q4_codes);std::vector<float>().swap(q4_radius);
     }else{
      // Reuse an effective index without paying 128 fresh seed probes per query.
      // A changed query distribution can retire it for subsequent queries; the
      // current query has already completed its conservative exact scan.
      if(q4_observed>=128){
       q4_preselection_ready=q4_rejected>=q4_observed/8;
       // Preserve an effective Q4 screen when the Kth result is already within
       // the finer byte quantizer's scale: widening codes is unlikely to
       // eliminate these remaining local neighbors. This is scale invariant.
       const double prospective_step=q4_step*15.0/127.0;
       q4_cost_guard=best.size()==q.limit&&q4_rejected>=q4_observed-q4_observed/8
           &&best.front().distance<=double(order.query.size())*prospective_step*prospective_step;
       if(!q4_preselection_ready){t.q4_weak_generation=q4_generation;std::vector<uint8_t>().swap(q4_codes);std::vector<float>().swap(q4_radius);}
      }
      fastscan=true;
     }
    }
   }
   if(!fastscan&&!q7_attempted&&screen&&avx_screen&&t.q4_weak_generation==q4_generation){
    q7_attempted=true;if(prepare_q7(q.table,t,order.query.size(),predicates))fastscan=run_q7();
   }
   if(!fastscan){
#endif
   const std::vector<ScanRow>* scan=nullptr;
   if(first==t.rows.begin()&&last==t.rows.end())scan=cached_scan(q.table,t,predicates);
   if(scan){for(const auto& row:*scan)consider(row.id,Ref{row.row,row.vector});}
   else{for(auto it=first;it!=last;++it)if(matches(t,it->second,predicates))consider(it->first,it->second);}
#if defined(__GNUC__) && defined(__x86_64__)
   }
#endif
   std::sort(best.begin(),best.end(),better);for(const auto& c:best)project(c.ref);return;
  }
  struct Candidate{int64_t id;Ref ref;Value key;};std::vector<Candidate> best;
  auto better=[&](const Candidate& a,const Candidate& b){int c=compare(a.key,b.key);if(c==0)return a.id<b.id;return q.descending?c>0:c<0;};
  for(auto it=first;it!=last;++it){if(!matches(t,it->second,predicates))continue;Candidate c{it->first,it->second,order.distance?Value(stored_distance(it->second.vector,order.query)):value(t,it->second,order.column)};
   if(best.size()<q.limit){best.push_back(std::move(c));std::push_heap(best.begin(),best.end(),better);}else if(better(c,best.front())){std::pop_heap(best.begin(),best.end(),better);best.back()=std::move(c);std::push_heap(best.begin(),best.end(),better);}
  }std::sort(best.begin(),best.end(),better);for(auto& c:best)project(c.ref);
 }
 Result select(const Select& q){Result out;select_into(q,[&](const std::vector<std::string>& c){out.columns=c;},[&](const Row& r){out.rows.push_back(r);});return out;}
 Result create(const Create& q){if(q.table.empty()||tables.count(q.table))fail("EXISTS","table exists or name is empty");if(q.columns.empty())fail("SCHEMA","table requires columns");Table t;t.columns=q.columns;size_t primaries=0,vectors=0;std::set<std::string> names;
  for(size_t i=0;i<t.columns.size();++i){auto& c=t.columns[i];if(c.name.empty()||!names.insert(c.name).second)fail("SCHEMA","duplicate or empty column name");if(c.primary){++primaries;t.primary=i;if(c.type!=Type::Integer)fail("SCHEMA","primary key must be BIGINT");}if(c.type==Type::Vector){++vectors;t.vector=static_cast<int>(i);}if(c.type!=Type::Integer&&(c.width==0||c.width>UINT32_MAX/4))fail("SCHEMA","invalid column width");}
  if(primaries!=1||vectors>1)fail("SCHEMA","requires one BIGINT primary key and at most one vector");
  std::vector<char> b{1};str(b,q.table);u32(b,t.columns.size());for(auto& c:t.columns){str(b,c.name);u32(b,static_cast<uint32_t>(c.type));u32(b,c.width);u32(b,c.primary?1:0);}append(b);flush();undo.push_back({Undo::TableCreate,q.table,"",0,std::nullopt});tables.emplace(q.table,std::move(t));return {};
 }
 // Bound the entire group before allocating: no extra whole-statement copy.
 // Oversized schemas/batches keep the original streaming per-row append path.
 template<class InsertInput> size_t grouped_bound(const Table& t,const InsertInput& q)const{
  constexpr size_t budget=256*1024,fixed=header+1+4+4;
  if(!fraction_storage||q.rows.size()<2||q.rows.size()>UINT32_MAX||q.table.size()>budget-fixed)return 0;
  size_t row=0;
  for(const auto& c:t.columns){
   size_t bytes=8;
   if(c.type==Type::Text||c.type==Type::Vector){if(c.width>(budget-4)/4)return 0;bytes=4+4*c.width;}
   if(bytes>budget-row)return 0;row+=bytes;
  }
  const size_t remaining=budget-fixed-q.table.size();
  if(!row||q.rows.size()>remaining/row)return 0;
  return fixed-header+q.table.size()+q.rows.size()*row;
 }
 template<class InsertInput> Result insert(const InsertInput& q){auto& t=table(q.table);std::vector<size_t> columns;if(q.columns.empty()){for(size_t i=0;i<t.columns.size();++i)columns.push_back(i);}else{std::set<size_t> seen;for(auto& n:q.columns){size_t i=column(t,n);if(!seen.insert(i).second)fail("SCHEMA","duplicate INSERT column");columns.push_back(i);}}
  if(columns.size()!=t.columns.size())fail("SCHEMA","INSERT must provide all columns");
  if(q.rows.empty())fail("SYNTAX","INSERT requires rows");
  const size_t group=grouped_bound(t,q),frame=buffered.size();
  if(group){buffered.reserve(frame+header+group);u32(buffered,magic);u32(buffered,0);u64(buffered,0);buffered.push_back(6);str(buffered,q.table);u32(buffered,uint32_t(q.rows.size()));}
  std::set<int64_t> seen;std::vector<std::pair<int64_t,uint64_t>> added;added.reserve(q.rows.size());
  for(auto& input:q.rows){if(input.size()!=columns.size())fail("SCHEMA","INSERT column count mismatch");Row row(t.columns.size());for(size_t i=0;i<input.size();++i)row[columns[i]]=normalize(input[i],t.columns[columns[i]]);int64_t id=std::get<int64_t>(row[t.primary]);if(t.rows.count(id)||!seen.insert(id).second)fail("DUPLICATE_KEY","duplicate primary key");if(group){const uint64_t position=end+buffered.size()-frame;encode_row(buffered,t,row);added.emplace_back(id,position);}
   else added.emplace_back(id,append_row(q.table,t,row));
  }
  if(group){
   const size_t payload=frame+header,length=buffered.size()-payload;
   if(length>group)fail("LIMIT","grouped payload bound exceeded");
   const uint64_t checksum=hash_bytes(buffered.data()+payload,length);
   for(int j=0;j<4;++j)buffered[frame+4+j]=char(length>>(8*j));
   for(int j=0;j<8;++j)buffered[frame+8+j]=char(checksum>>(8*j));
   end+=header+length;
  }
  flush();undo.reserve(undo.size()+added.size());for(auto& a:added){row_undo(q.table,a.first);t.rows[a.first]=row_ref(t,a.second);}Result r;r.affected=added.size();return r;
 }
 Result update(const Update& q){auto& t=table(q.table);auto predicates=conditions(t,q.where);std::vector<std::pair<size_t,Value>> assignments;std::set<size_t> seen;for(auto& a:q.assignments){size_t col=column(t,a.first);if(col==t.primary)fail("UNSUPPORTED","primary key updates are unsupported");if(!seen.insert(col).second)fail("SCHEMA","duplicate assignment");assignments.emplace_back(col,normalize(a.second,t.columns[col]));}if(assignments.empty())fail("SYNTAX","empty UPDATE");
  std::vector<std::pair<int64_t,uint64_t>> changed;for(auto& item:t.rows){if(!matches(t,item.second,predicates))continue;Row row=read_row(t,item.second);for(auto& a:assignments)row[a.first]=a.second;std::vector<char> b{2};str(b,q.table);size_t off=b.size();encode_row(b,t,row);uint64_t at=append(b);changed.emplace_back(item.first,at+off);}
  flush();undo.reserve(undo.size()+changed.size());for(auto& a:changed){row_undo(q.table,a.first);t.rows[a.first]=row_ref(t,a.second);}Result r;r.affected=changed.size();return r;
 }
 Result remove(const Delete& q){auto& t=table(q.table);auto predicates=conditions(t,q.where);std::vector<int64_t> removed;for(auto& item:t.rows)if(matches(t,item.second,predicates)){std::vector<char> b{3};str(b,q.table);u64(b,static_cast<uint64_t>(item.first));append(b);removed.push_back(item.first);}flush();undo.reserve(undo.size()+removed.size());for(int64_t id:removed){row_undo(q.table,id);t.rows.erase(id);}Result r;r.affected=removed.size();return r;}
 Result create_index(const CreateIndex& q){auto& t=table(q.table);size_t col=column(t,q.column);if(t.columns[col].type!=Type::Vector)fail("TYPE","vector index requires vector column");if(q.name.empty()||t.indexes.count(q.name))fail("EXISTS","index exists or empty name");std::vector<char> b{5};str(b,q.table);str(b,q.name);str(b,q.column);append(b);flush();undo.push_back({Undo::IndexCreate,q.table,q.name,0,std::nullopt});t.indexes.emplace(q.name,q.column);return {};}
 void invalidate_caches(){q4_preselection_ready=false;q4_cost_guard=false;q4_fractional_majority=false;fraction_cached_offset=UINT64_MAX;if(!q7_index.codes.empty())MVDB_Q7_COUNT(invalidations,1);std::vector<float>().swap(q7_tile_radii);q7_index=q7::Index{};q7_table.clear();q7_failed.clear();if(++q4_generation==0){q4_generation=1;for(auto& item:tables)item.second.q4_weak_generation=0;}scan_cache.clear();scan_cache_bytes=0;scan_cache_clock=0;q4_codes.clear();q4_radius.clear();q4_rows.clear();q4_table.clear();q4_seen.clear();q4_failed.clear();q4_groups.clear();q4_group_column=q4_no_column;q4_group_attempted=false;}
 Result execute_borrowed(const BorrowedInsert& q){
  invalidate_caches();
  const uint64_t start=end;const size_t before=undo.size();
  try{Result result=insert(q);if(!transaction)commit();return result;}
  catch(...){undo_to(before);truncate(start);throw;}
 }
 Result execute(const Statement& s){
  if(!std::holds_alternative<Select>(s))invalidate_caches();
  if(std::holds_alternative<Begin>(s)){if(transaction)fail("TRANSACTION","nested transaction");transaction=true;tx_start=end;return {};}
  if(std::holds_alternative<Commit>(s)){if(!transaction)fail("TRANSACTION","no active transaction");try{commit();}catch(...){undo_to(0);truncate(tx_start);transaction=false;throw;}return {};}
  if(std::holds_alternative<Rollback>(s)){if(!transaction)fail("TRANSACTION","no active transaction");undo_to(0);truncate(tx_start);transaction=false;return {};}
  if(auto q=std::get_if<Select>(&s))return select(*q);
  uint64_t start=end;size_t before=undo.size();try{Result result=std::visit([&](auto&& q)->Result{using T=std::decay_t<decltype(q)>;if constexpr(std::is_same_v<T,Create>)return create(q);else if constexpr(std::is_same_v<T,Insert>)return insert(q);else if constexpr(std::is_same_v<T,Update>)return update(q);else if constexpr(std::is_same_v<T,Delete>)return remove(q);else if constexpr(std::is_same_v<T,CreateIndex>)return create_index(q);else fail("INTERNAL","invalid statement dispatch");},s);if(!transaction)commit();return result;}catch(...){undo_to(before);truncate(start);throw;}
 }
};
Engine::Engine(const std::string& directory):impl(std::make_unique<Impl>(directory)){}
Engine::~Engine()=default;
Result Engine::execute(const Statement& statement){return impl->execute(statement);}
Result Engine::execute(const BorrowedInsert& statement){return impl->execute_borrowed(statement);}
void Engine::query(const Select& statement,const std::function<void(const std::vector<std::string>&)>& on_columns,const std::function<void(const Row&)>& on_row){impl->select_into(statement,on_columns,on_row);}
}

#undef MVDB_Q7_COUNT
