#include "db.hpp"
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
std::vector<float> parse_vector_text_legacy(const std::string& text,size_t dimension=0) {
 const char* p=text.c_str(); const char* end=p+text.size();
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

std::vector<float> parse_vector_text(const std::string& text,size_t dimension=0){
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
 struct Table {std::vector<Column> columns;size_t primary=0;int vector=-1;std::map<int64_t,Ref> rows;std::map<std::string,std::string> indexes;};
 struct Undo {enum Kind{RowChange,TableCreate,IndexCreate} kind;std::string table,name;int64_t id=0;std::optional<Ref> old;};
 struct CP {size_t column;std::string op;Value value;};
 struct CE {size_t column;bool distance;std::vector<float> query;};
 struct ScanRow {int64_t id;uint32_t row,vector;};
#if defined(__GNUC__) && defined(__x86_64__)
 // Bounded, query-local rough scores only; exact heap comparisons remain below.
 __attribute__((target("avx2")))
 static void screen_batch128(const char* base,const ScanRow* rows,size_t count,const std::vector<float>& q,float* output){
  for(size_t row=0;row<count;++row){
   const char* a=base+rows[row].vector;
   __m256 acc0=_mm256_setzero_ps(),acc1=_mm256_setzero_ps();
   for(size_t i=0;i<128;i+=16){
    const __m256 x=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(a+4*i)),_mm256_loadu_ps(q.data()+i));
    const __m256 y=_mm256_sub_ps(_mm256_loadu_ps(reinterpret_cast<const float*>(a+4*i+32)),_mm256_loadu_ps(q.data()+i+8));
    acc0=_mm256_add_ps(acc0,_mm256_mul_ps(x,x));acc1=_mm256_add_ps(acc1,_mm256_mul_ps(y,y));
   }
   alignas(32) float lanes[8];_mm256_store_ps(lanes,_mm256_add_ps(acc0,acc1));
   output[row]=((lanes[0]+lanes[1])+(lanes[2]+lanes[3]))+((lanes[4]+lanes[5])+(lanes[6]+lanes[7]));
  }
 }
#endif
 struct ScanCache {std::string table;std::vector<CP> predicates;std::vector<ScanRow> rows;bool ready=false;uint64_t touched=0;};
 int fd=-1;char* mapped=nullptr;size_t mapped_size=0;uint64_t end=0,committed=8,tx_start=8;bool transaction=false;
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
   if(!end){const char h[]="MVDB0001";write_all(h,8,0);end=8;if(fdatasync(fd))ioerror("sync header");int dfd=::open(directory.c_str(),O_RDONLY|O_DIRECTORY);if(dfd<0)ioerror("open directory");int rc=fsync(dfd);int saved=errno;close(dfd);errno=saved;if(rc)ioerror("sync directory");}
   remap();if(end<8||std::memcmp(mapped,"MVDB0001",8))fail("CORRUPT","unsupported database header");recover();
  }catch(...){if(mapped)munmap(mapped,mapped_size);close(fd);fd=-1;throw;}
 }
 ~Impl(){if(mapped)munmap(mapped,mapped_size);if(fd>=0)close(fd);}
 void write_all(const char* p,size_t n,uint64_t offset){while(n){ssize_t w=pwrite(fd,p,n,static_cast<off_t>(offset));if(w<0){if(errno==EINTR)continue;ioerror("write data");}if(!w)fail("IO","zero-length write");p+=w;n-=w;offset+=w;}}
 void remap(){if(mapped){munmap(mapped,mapped_size);mapped=nullptr;}mapped_size=end;if(end){void* p=mmap(nullptr,mapped_size,PROT_READ,MAP_SHARED,fd,0);if(p==MAP_FAILED)ioerror("map data");mapped=static_cast<char*>(p);}}
 void flush(bool remap_rows=true){if(!buffered.empty()){write_all(buffered.data(),buffered.size(),end-buffered.size());buffered.clear();}if(remap_rows)remap();}
 void truncate(uint64_t offset){buffered.clear();if(ftruncate(fd,offset))ioerror("truncate data");end=offset;remap();}
 uint64_t append(const std::vector<char>& payload){if(payload.size()>UINT32_MAX)fail("LIMIT","record too large");uint64_t at=end+header;u32(buffered,magic);u32(buffered,static_cast<uint32_t>(payload.size()));u64(buffered,hash_bytes(payload.data(),payload.size()));buffered.insert(buffered.end(),payload.begin(),payload.end());end+=header+payload.size();if(buffered.size()>1024*1024){write_all(buffered.data(),buffered.size(),end-buffered.size());buffered.clear();}return at;}
 Table& table(const std::string& n){auto it=tables.find(n);if(it==tables.end())fail("NOT_FOUND","unknown table: "+n);return it->second;}
 size_t column(const Table& t,const std::string& n)const{for(size_t i=0;i<t.columns.size();++i)if(t.columns[i].name==n)return i;fail("NOT_FOUND","unknown column: "+n);}
 Ref row_ref(const Table& t,uint64_t offset){Ref r{offset,0};const char* p=mapped+offset;for(size_t i=0;i<t.columns.size();++i){const auto& c=t.columns[i];if(c.type==Type::Integer)p+=8;else if(c.type==Type::Text)p+=4+get32(p);else{r.vector=p-mapped;p+=4*c.width;}}return r;}
 Value value(const Table& t,const Ref& r,size_t col)const{
  const char* p=mapped+r.row;
  for(size_t i=0;i<col;++i){const auto& c=t.columns[i];p+=c.type==Type::Integer?8:c.type==Type::Text?4+get32(p):4*c.width;}
  const auto& c=t.columns[col];if(c.type==Type::Integer)return static_cast<int64_t>(get64(p));if(c.type==Type::Text)return std::string(p+4,get32(p));
  std::vector<float> a(c.width);std::memcpy(a.data(),p,c.width*4);return a;
 }
 Row read_row(const Table& t,const Ref& r)const{Row out;out.reserve(t.columns.size());for(size_t i=0;i<t.columns.size();++i)out.push_back(value(t,r,i));return out;}
 void encode_row(std::vector<char>& out,const Table& t,const Row& row){for(size_t i=0;i<row.size();++i){auto& c=t.columns[i];if(c.type==Type::Integer)u64(out,static_cast<uint64_t>(std::get<int64_t>(row[i])));else if(c.type==Type::Text)str(out,std::get<std::string>(row[i]));else{auto& a=std::get<std::vector<float>>(row[i]);const char* p=reinterpret_cast<const char*>(a.data());out.insert(out.end(),p,p+a.size()*4);}}}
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
  else if(kind==2){Table& t=table(name);uint64_t offset=r.p-mapped;Ref ref=row_ref(t,offset);int64_t id=std::get<int64_t>(value(t,ref,t.primary));t.rows[id]=ref;}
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
   for(size_t i=0;i<predicate.column;++i){const auto& c=t.columns[i];p+=c.type==Type::Integer?8:c.type==Type::Text?4+get32(p):4*c.width;}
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
 CE expression(const Table& t,const Expr& e){size_t col=column(t,e.column);if(e.distance){if(t.columns[col].type!=Type::Vector||e.query.size()!=t.columns[col].width)fail("INVALID_VALUE","distance dimension mismatch");for(float f:e.query)if(!std::isfinite(f))fail("INVALID_VALUE","distance query must be finite");}return {col,e.distance,e.query};}
 Value eval(const Table& t,const Ref& r,const CE& e)const{if(e.distance)return std::sqrt(squared_distance(mapped+r.vector,e.query));return value(t,r,e.column);}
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
   if(q.ordered&&q.descending){for(auto it=std::make_reverse_iterator(last),stop=std::make_reverse_iterator(first);it!=stop;++it)if(matches(t,it->second,predicates)){project(it->second);if(++emitted==q.limit)break;}}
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
   const bool avx_screen=__builtin_cpu_supports("avx2");
#endif
   // Float SIMD is only a conservative rejection filter. All admitted distances
   // and final ordering still use the original double kernel. For n<=4096 this
   // factor exceeds the accumulated round-to-nearest error of subtraction,
   // squaring and n additions by a wide margin; the absolute term also covers
   // underflow (including flush-to-zero). Overflow/NaN and close ties fall back.
   const double screen_factor=1.0+8.0*(order.query.size()+4)*std::numeric_limits<float>::epsilon();
   const double screen_floor=16.0*order.query.size()*std::numeric_limits<float>::min();
   auto consider=[&](int64_t id,const Ref& ref,const float* precomputed=nullptr){
#ifdef __SSE2__
    if(screen&&best.size()==q.limit){
#if defined(__GNUC__) && defined(__x86_64__)
     const float rough=precomputed?*precomputed:(avx_screen?distance_screen_avx2(mapped+ref.vector,order.query):distance_screen_sse2(mapped+ref.vector,order.query));
#else
     const float rough=distance_screen_sse2(mapped+ref.vector,order.query);
#endif
     if(std::isfinite(rough)&&double(rough)>best.front().distance*screen_factor+screen_floor)return;
    }
#else
    (void)screen;(void)screen_factor;(void)screen_floor;
#endif
    DistanceCandidate c{id,ref,squared_distance(mapped+ref.vector,order.query)};
    if(best.size()<q.limit){best.push_back(c);std::push_heap(best.begin(),best.end(),better);}
    else if(better(c,best.front())){std::pop_heap(best.begin(),best.end(),better);best.back()=c;std::push_heap(best.begin(),best.end(),better);}
   };
   // Retain the primary-key equality shortcut; do not build a full-table cache
   // for a point lookup. Other scans can reuse contiguous visible row offsets.
   const std::vector<ScanRow>* scan=nullptr;
   if(first==t.rows.begin()&&last==t.rows.end())scan=cached_scan(q.table,t,predicates);
#if defined(__GNUC__) && defined(__x86_64__)
   if(scan&&screen&&avx_screen&&order.query.size()==128&&q.limit<scan->size()){
    constexpr size_t batch_size=64;alignas(32) float rough[batch_size];
    for(size_t base=0;base<scan->size();base+=batch_size){
     const size_t count=std::min(batch_size,scan->size()-base);
     screen_batch128(mapped,scan->data()+base,count,order.query,rough);
     for(size_t i=0;i<count;++i){const auto& row=(*scan)[base+i];consider(row.id,Ref{row.row,row.vector},rough+i);}
    }
   }else
#endif
   if(scan){for(const auto& row:*scan)consider(row.id,Ref{row.row,row.vector});}
   else{for(auto it=first;it!=last;++it)if(matches(t,it->second,predicates))consider(it->first,it->second);}
   std::sort(best.begin(),best.end(),better);for(const auto& c:best)project(c.ref);return;
  }
  struct Candidate{int64_t id;Ref ref;Value key;};std::vector<Candidate> best;
  auto better=[&](const Candidate& a,const Candidate& b){int c=compare(a.key,b.key);if(c==0)return a.id<b.id;return q.descending?c>0:c<0;};
  for(auto it=first;it!=last;++it){if(!matches(t,it->second,predicates))continue;Candidate c{it->first,it->second,order.distance?Value(squared_distance(mapped+it->second.vector,order.query)):value(t,it->second,order.column)};
   if(best.size()<q.limit){best.push_back(std::move(c));std::push_heap(best.begin(),best.end(),better);}else if(better(c,best.front())){std::pop_heap(best.begin(),best.end(),better);best.back()=std::move(c);std::push_heap(best.begin(),best.end(),better);}
  }std::sort(best.begin(),best.end(),better);for(auto& c:best)project(c.ref);
 }
 Result select(const Select& q){Result out;select_into(q,[&](const std::vector<std::string>& c){out.columns=c;},[&](const Row& r){out.rows.push_back(r);});return out;}
 Result create(const Create& q){if(q.table.empty()||tables.count(q.table))fail("EXISTS","table exists or name is empty");if(q.columns.empty())fail("SCHEMA","table requires columns");Table t;t.columns=q.columns;size_t primaries=0,vectors=0;std::set<std::string> names;
  for(size_t i=0;i<t.columns.size();++i){auto& c=t.columns[i];if(c.name.empty()||!names.insert(c.name).second)fail("SCHEMA","duplicate or empty column name");if(c.primary){++primaries;t.primary=i;if(c.type!=Type::Integer)fail("SCHEMA","primary key must be BIGINT");}if(c.type==Type::Vector){++vectors;t.vector=static_cast<int>(i);}if(c.type!=Type::Integer&&(c.width==0||c.width>UINT32_MAX/4))fail("SCHEMA","invalid column width");}
  if(primaries!=1||vectors>1)fail("SCHEMA","requires one BIGINT primary key and at most one vector");
  std::vector<char> b{1};str(b,q.table);u32(b,t.columns.size());for(auto& c:t.columns){str(b,c.name);u32(b,static_cast<uint32_t>(c.type));u32(b,c.width);u32(b,c.primary?1:0);}append(b);flush();undo.push_back({Undo::TableCreate,q.table,"",0,std::nullopt});tables.emplace(q.table,std::move(t));return {};
 }
 Result insert(const Insert& q){auto& t=table(q.table);std::vector<size_t> columns;if(q.columns.empty()){for(size_t i=0;i<t.columns.size();++i)columns.push_back(i);}else{std::set<size_t> seen;for(auto& n:q.columns){size_t i=column(t,n);if(!seen.insert(i).second)fail("SCHEMA","duplicate INSERT column");columns.push_back(i);}}
  if(columns.size()!=t.columns.size())fail("SCHEMA","INSERT must provide all columns");
  if(q.rows.empty())fail("SYNTAX","INSERT requires rows");
  std::set<int64_t> seen;std::vector<std::pair<int64_t,uint64_t>> added;added.reserve(q.rows.size());
  for(auto& input:q.rows){if(input.size()!=columns.size())fail("SCHEMA","INSERT column count mismatch");Row row(t.columns.size());for(size_t i=0;i<input.size();++i)row[columns[i]]=normalize(input[i],t.columns[columns[i]]);int64_t id=std::get<int64_t>(row[t.primary]);if(t.rows.count(id)||!seen.insert(id).second)fail("DUPLICATE_KEY","duplicate primary key");added.emplace_back(id,append_row(q.table,t,row));}
  flush();undo.reserve(undo.size()+added.size());for(auto& a:added){row_undo(q.table,a.first);t.rows[a.first]=row_ref(t,a.second);}Result r;r.affected=added.size();return r;
 }
 Result update(const Update& q){auto& t=table(q.table);auto predicates=conditions(t,q.where);std::vector<std::pair<size_t,Value>> assignments;std::set<size_t> seen;for(auto& a:q.assignments){size_t col=column(t,a.first);if(col==t.primary)fail("UNSUPPORTED","primary key updates are unsupported");if(!seen.insert(col).second)fail("SCHEMA","duplicate assignment");assignments.emplace_back(col,normalize(a.second,t.columns[col]));}if(assignments.empty())fail("SYNTAX","empty UPDATE");
  std::vector<std::pair<int64_t,uint64_t>> changed;for(auto& item:t.rows){if(!matches(t,item.second,predicates))continue;Row row=read_row(t,item.second);for(auto& a:assignments)row[a.first]=a.second;std::vector<char> b{2};str(b,q.table);size_t off=b.size();encode_row(b,t,row);uint64_t at=append(b);changed.emplace_back(item.first,at+off);}
  flush();undo.reserve(undo.size()+changed.size());for(auto& a:changed){row_undo(q.table,a.first);t.rows[a.first]=row_ref(t,a.second);}Result r;r.affected=changed.size();return r;
 }
 Result remove(const Delete& q){auto& t=table(q.table);auto predicates=conditions(t,q.where);std::vector<int64_t> removed;for(auto& item:t.rows)if(matches(t,item.second,predicates)){std::vector<char> b{3};str(b,q.table);u64(b,static_cast<uint64_t>(item.first));append(b);removed.push_back(item.first);}flush();undo.reserve(undo.size()+removed.size());for(int64_t id:removed){row_undo(q.table,id);t.rows.erase(id);}Result r;r.affected=removed.size();return r;}
 Result create_index(const CreateIndex& q){auto& t=table(q.table);size_t col=column(t,q.column);if(t.columns[col].type!=Type::Vector)fail("TYPE","vector index requires vector column");if(q.name.empty()||t.indexes.count(q.name))fail("EXISTS","index exists or empty name");std::vector<char> b{5};str(b,q.table);str(b,q.name);str(b,q.column);append(b);flush();undo.push_back({Undo::IndexCreate,q.table,q.name,0,std::nullopt});t.indexes.emplace(q.name,q.column);return {};}
 Result execute(const Statement& s){
  if(!std::holds_alternative<Select>(s)){scan_cache.clear();scan_cache_bytes=0;scan_cache_clock=0;}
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
void Engine::query(const Select& statement,const std::function<void(const std::vector<std::string>&)>& on_columns,const std::function<void(const Row&)>& on_row){impl->select_into(statement,on_columns,on_row);}
}
