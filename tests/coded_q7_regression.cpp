// Standalone numeric regression: include production headers only.
// Requires the block4 Q7 API; no engine.cpp, fixtures, Python or snapshot path.
#ifndef Q7_FAST_UP
#define Q7_FAST_UP 1
#endif
#include "q7_screen.hpp"
#include "packed_vector.hpp"
#include <array>
#include <iostream>
#include <memory>
#include <random>
#include <string>
#ifdef __linux__
#include <sys/mman.h>
#include <unistd.h>
#endif

namespace {
uint64_t checks=0,dispatch_masks=0,coded_explicit_masks=0,fallback_masks=0,guarded_vnni_blocks=0,all_width_cases=0;
void require(bool value,const char* reason){++checks;if(!value)throw std::runtime_error(reason);}
uint32_t checked_screen(const q7::Index& index,size_t first,const q7::Query& query,double threshold){
 require(!index.direct&&!index.wide,"seven-bit test entered a different storage path");
 require(index.ceiling()==127&&index.center()==64,"seven-bit quantization contract changed");
 ++dispatch_masks;
 const uint32_t dispatched=index.survivors4(first,query,threshold);
 if(q7::avx_vnni_supported()){
  // An explicit production-method call proves execution of the new fused body;
  // equality also checks the ordinary production dispatch. No header hooks.
  const uint32_t explicit_mask=index.coded_survivors4(first,query,threshold);
  ++coded_explicit_masks;require(dispatched==explicit_mask,"coded dispatch differs from explicit fused method");
 }else ++fallback_masks;
 return dispatched;
}
float from_bits(uint32_t bits){float value;std::memcpy(&value,&bits,4);return value;}
uint64_t double_bits(double value){uint64_t bits;std::memcpy(&bits,&value,8);return bits;}
double reference_distance(const std::vector<float>& row,const std::vector<float>& query){
 // RAW descriptor forces the unchanged original-order exact double kernel.
 // It does not invoke the adaptive encoder or any Q7 helper.
 std::vector<char> raw(4+row.size()*4,0);std::memcpy(raw.data()+4,row.data(),row.size()*4);
 return packed_vector::exact_avx2(raw.data(),query);
}
int32_t reference_integer(const q7::Index& index,size_t row,const q7::Query& query){
 int64_t total=0;for(size_t j=0;j<index.dimensions;++j){const int64_t d=int(index.codes[row*index.stride+j])-int(query.code[j]);total+=d*d;}
 require(total>=0&&total<=int64_t(index.dimensions)*index.ceiling()*index.ceiling(),"integer reference range");return int32_t(total);
}
void next_up_cases(){
 auto one=[](uint64_t bits){double value;std::memcpy(&value,&bits,8);const double actual=q7::upward(value),expected=std::nextafter(value,INFINITY);
  if(std::isnan(expected))require(std::isnan(actual),"next-up NaN class");else require(double_bits(actual)==double_bits(expected),"next-up bit mismatch");
 };
 for(uint64_t bits:{uint64_t(0),uint64_t(0x8000000000000000ull),uint64_t(1),uint64_t(0x8000000000000001ull),uint64_t(0x000fffffffffffffull),uint64_t(0x0010000000000000ull),uint64_t(0x7fefffffffffffffull),uint64_t(0xffefffffffffffffull),uint64_t(0x7ff0000000000000ull),uint64_t(0xfff0000000000000ull),uint64_t(0x7ff0000000000001ull),uint64_t(0x7ff8000000000001ull)})one(bits);
 std::mt19937_64 rng(0x7170);for(unsigned i=0;i<100000;++i)one(rng());
}

#ifdef __linux__
class GuardedBytes {
 void* memory_=MAP_FAILED;size_t page_=0;
public:
 const uint8_t* data=nullptr;
 GuardedBytes(const void* bytes,size_t size){
  page_=size_t(sysconf(_SC_PAGESIZE));require(size<=page_,"guard payload size");
  memory_=mmap(nullptr,page_*2,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
  if(memory_==MAP_FAILED)throw std::runtime_error("guard mmap failed");
  if(mprotect(static_cast<char*>(memory_)+page_,page_,PROT_NONE)){munmap(memory_,page_*2);memory_=MAP_FAILED;throw std::runtime_error("guard mprotect failed");}
  auto* address=reinterpret_cast<uint8_t*>(memory_)+page_-size;std::memcpy(address,bytes,size);data=address;
 }
 ~GuardedBytes(){if(memory_!=MAP_FAILED)munmap(memory_,page_*2);}
 GuardedBytes(const GuardedBytes&)=delete;GuardedBytes& operator=(const GuardedBytes&)=delete;
};
#endif
void guarded_block(const q7::Index& index,const q7::Query& query){
#ifdef __linux__
 std::array<std::unique_ptr<GuardedBytes>,5> pages;const uint8_t* sources[4];int32_t statistic[4],result[4];
 for(size_t lane=0;lane<4;++lane){const size_t row=(lane*7)%index.rows;pages[lane]=std::make_unique<GuardedBytes>(index.codes.data()+row*index.stride,index.stride);sources[lane]=pages[lane]->data;statistic[lane]=index.source_stat[row];}
 pages[4]=std::make_unique<GuardedBytes>(query.shifted.data(),index.stride);
 if(index.wide)q7::integer_distance4_vnni_raw(sources,index.stride,reinterpret_cast<const int8_t*>(pages[4]->data),statistic,query.norm,result);
 else q7::integer_distance4_raw(sources,index.stride,reinterpret_cast<const int8_t*>(pages[4]->data),statistic,query.norm,result);
 for(size_t lane=0;lane<4;++lane)require(result[lane]==reference_integer(index,(lane*7)%index.rows,query),"guarded block result");
 if(q7::avx_vnni_supported()){
  q7::integer_distance4_vnni_raw(sources,index.stride,reinterpret_cast<const int8_t*>(pages[4]->data),statistic,query.norm,result);
  ++guarded_vnni_blocks;
  for(size_t lane=0;lane<4;++lane)require(result[lane]==reference_integer(index,(lane*7)%index.rows,query),"guarded seven-bit VNNI result");
 }

#else
 (void)index;(void)query;
#endif
}

void verify_index(const std::vector<std::vector<float>>& rows,const q7::Index& index,const std::vector<std::vector<float>>& queries){
 for(size_t row=0;row<rows.size();++row){long double norm=0;
  for(size_t j=0;j<index.dimensions;++j){const long double z=(static_cast<long double>(rows[row][j])-index.lo)/index.step;const long double d=z-index.codes[row*index.stride+j];norm+=d*d;}
  require(static_cast<long double>(index.radius[row])>=std::sqrt(norm),"source residual underbound");
  for(size_t j=index.dimensions;j<index.stride;++j)require(index.codes[row*index.stride+j]==0,"source tail padding");
 }
 for(const auto& values:queries){const auto query=index.query(values);require(query.eligible,"inside-range query declined");long double norm=0;
  for(size_t j=0;j<index.dimensions;++j){const long double z=(static_cast<long double>(values[j])-index.lo)/index.step;const long double d=z-query.code[j];norm+=d*d;require(query.shifted[j]==int(query.code[j])-index.center(),"signed query code");}
  require(static_cast<long double>(query.radius)>=std::sqrt(norm),"query residual underbound");
  for(size_t j=index.dimensions;j<index.stride;++j){require(query.code[j]==0,"query code padding");require(query.shifted[j]==-index.center(),"shifted query padding");}
  for(size_t first=0;first+4<=rows.size();first+=4){
   for(size_t chosen=0;chosen<4;++chosen){
    const double accurate=reference_distance(rows[first+chosen],values);
    for(double threshold:{0.0,accurate,std::nextafter(accurate,INFINITY),std::nextafter(accurate,0.0),std::numeric_limits<double>::infinity()}){
     const double normalized=index.normalized_threshold(threshold,query);
     const uint32_t mask=checked_screen(index,first,query,normalized);
     uint32_t expected_mask=0;
     for(unsigned lane=0;lane<4;++lane){
      const int32_t distance=reference_integer(index,first+lane,query);
      const double total=q7::add_up(normalized,double(index.radius[first+lane]));
      if(!(double(distance)>q7::mul_up(total,total)))expected_mask|=1u<<lane;
      if(reference_distance(rows[first+lane],values)<=threshold)require(mask&(1u<<lane),"SIMD row-bound rejects a better/equal exact candidate");
     }
     require(mask==expected_mask,"SIMD per-row mask differs from independent scalar outward bound");
    }
   }
  }
  for(size_t row=0;row<rows.size();++row){
   const int32_t expected=reference_integer(index,row,query);require(index.scalar_distance(row,query)==expected,"scalar code distance");require(index.integer_distance(row,query)==expected,"SIMD code distance");
   const double distance=reference_distance(rows[row],values);
   require(!index.reject(row,query,index.normalized_threshold(distance,query)),"equal original-double distance rejected");
   require(!index.reject(row,query,index.normalized_threshold(std::nextafter(distance,INFINITY),query)),"better original-double distance rejected");
   const size_t ids[4]={row,(row+7)%rows.size(),(row+13)%rows.size(),(row+19)%rows.size()};int32_t batch[4];index.integer_distance4(ids,query,batch);
   double maximum=0;for(size_t lane=0;lane<4;++lane)maximum=std::max(maximum,double(index.radius[ids[lane]]));
   for(size_t lane=0;lane<4;++lane){require(batch[lane]==reference_integer(index,ids[lane],query),"batch lane distance");
    const double threshold=reference_distance(rows[ids[lane]],values);const double total=q7::add_up(index.normalized_threshold(threshold,query),maximum);
    require(double(batch[lane])<=q7::mul_up(total,total),"block maximum radius rejected equality");
   }
  }
 }
 guarded_block(index,index.query(queries.front()));
 auto invalid=queries.front();invalid[0]=INFINITY;require(!index.query(invalid).eligible,"infinite query accepted");
 invalid[0]=NAN;require(!index.query(invalid).eligible,"NaN query accepted");
 invalid=queries.front();invalid.pop_back();require(!index.query(invalid).eligible,"wrong dimension query accepted");
 invalid=queries.front();invalid[0]=std::nextafter(static_cast<float>(index.hi),INFINITY);require(index.query(invalid).eligible==std::isfinite(invalid[0]),"finite clipped query eligibility");
}

struct Candidate{size_t id;double distance;};
bool better(const Candidate& a,const Candidate& b){return a.distance<b.distance||(a.distance==b.distance&&a.id<b.id);}
std::vector<Candidate> heap_query(const std::vector<std::vector<float>>& rows,const q7::Index& index,const std::vector<float>& values,const std::vector<size_t>& ids,size_t limit,bool block){
 std::vector<Candidate> heap;if(!limit)return heap;heap.reserve(std::min(limit,ids.size()));const auto query=index.query(values);require(query.eligible,"heap query eligibility");
 auto consider=[&](size_t id){Candidate c{id,reference_distance(rows[id],values)};if(heap.size()<limit){heap.push_back(c);std::push_heap(heap.begin(),heap.end(),better);}else if(better(c,heap.front())){std::pop_heap(heap.begin(),heap.end(),better);heap.back()=c;std::push_heap(heap.begin(),heap.end(),better);}};
 const size_t seed=std::min(size_t(32),ids.size());for(size_t i=0;i<seed;++i)consider(ids[i]);
 size_t cached_first=SIZE_MAX;int32_t cached[4]={};double cached_bound=INFINITY;
 for(size_t i=seed;i<ids.size();++i){bool reject=false;
  if(heap.size()==limit){const double threshold=index.normalized_threshold(heap.front().distance,query);
   if(block&&(i-seed)%4==0&&i+4<=ids.size()){
    index.integer_distance4(ids.data()+i,query,cached);cached_first=i;double maximum=0;
    for(size_t lane=0;lane<4;++lane)maximum=std::max(maximum,double(index.radius[ids[i+lane]]));
    const double total=q7::add_up(threshold,maximum);cached_bound=q7::mul_up(total,total);
   }
   if(block&&cached_first!=SIZE_MAX&&i-cached_first<4)reject=double(cached[i-cached_first])>cached_bound;
   else reject=index.reject(ids[i],query,threshold);
   if(reject)require(reference_distance(rows[ids[i]],values)>heap.front().distance,"dynamic heap false rejection");
  }
  if(!reject)consider(ids[i]);
 }
 std::sort(heap.begin(),heap.end(),better);return heap;
}
void heap_tail_cases(const std::vector<std::vector<float>>& rows,const q7::Index& index){
 for(size_t count:{size_t(0),size_t(1),size_t(2),size_t(3),size_t(9),size_t(10),size_t(11),size_t(31),size_t(32),size_t(33),size_t(34),size_t(35),size_t(36),size_t(37),size_t(39),size_t(40)}){
  std::vector<size_t> ids;for(size_t i=0;i<count;++i)ids.push_back((i*7)%rows.size());
  for(size_t limit:{size_t(0),size_t(1),size_t(10),size_t(31),size_t(32),size_t(33),size_t(50)}){
   std::vector<Candidate> expected;for(size_t id:ids)expected.push_back({id,reference_distance(rows[id],rows[0])});std::sort(expected.begin(),expected.end(),better);expected.resize(std::min(limit,expected.size()));
   for(bool block:{false,true}){const auto actual=heap_query(rows,index,rows[0],ids,limit,block);require(actual.size()==expected.size(),"heap result count");for(size_t i=0;i<actual.size();++i){require(actual[i].id==expected[i].id,"heap result identity");require(actual[i].distance==expected[i].distance,"heap result distance");}}
  }
 }
}
void numeric_cases(){
 std::mt19937 rng(11751);
 for(size_t width:{size_t(32),size_t(33),size_t(63),size_t(64),size_t(127),size_t(128),size_t(129),size_t(511),size_t(512)}){
  for(unsigned kind=0;kind<6;++kind){std::vector<std::vector<float>> rows(40,std::vector<float>(width));
   for(size_t i=0;i<rows.size();++i)for(size_t j=0;j<width;++j){uint32_t bits;
    if(kind==0)bits=(uint32_t(rng())&0x807fffffu)|(uint32_t(1+rng()%254)<<23);
    else if(kind==1)bits=(uint32_t(rng())&0x80000000u)|uint32_t(1+rng()%1000);
    else if(kind==2)bits=0x7f7fff00u+uint32_t(rng()%256);
    else if(kind==3)bits=0x3f7fff00u+uint32_t(rng()%513);
    else if(kind==4)bits=uint32_t((i+j)%3==0?0x80000000u:(i+j)%3==1?0u:1u);
    else{rows[i][j]=float(int((i+j)%255)-127);continue;}
    rows[i][j]=from_bits(bits);
   }
   const auto index=q7::Index::build(rows);std::vector<std::vector<float>> queries(rows.begin(),rows.begin()+8);verify_index(rows,index,queries);
   if(width==33&&(kind==3||kind==4))heap_tail_cases(rows,index);
  }
  std::vector<std::vector<float>> endpoints(2,std::vector<float>(width));std::fill(endpoints[1].begin(),endpoints[1].end(),127.0f);
  const auto index=q7::Index::build(endpoints);verify_index(endpoints,index,endpoints);
  require(index.integer_distance(0,index.query(endpoints[1]))==int32_t(width*index.ceiling()*index.ceiling()),"maximum integer distance forward");
  require(index.integer_distance(1,index.query(endpoints[0]))==int32_t(width*index.ceiling()*index.ceiling()),"maximum integer distance reverse");
 }
}

q7::Index index_with_clipped_range(const std::vector<std::vector<float>>& rows,float low,float high){
 // The range is a test input, independent of any sampling policy. Production
 // normalization, quantization, and radius routines perform every conversion.
 q7::Index index;index.rows=rows.size();index.dimensions=rows[0].size();index.stride=(index.dimensions+31)/32*32;
 index.lo=low;index.hi=high;index.step=(index.hi-index.lo)/double(index.ceiling());
 require(index.step>0&&std::isfinite(index.step),"clipped test scale");
 const double g2=q7::gamma(2);index.alpha=q7::div_up(g2,q7::downward(1-g2));
 index.residual_denominator=q7::downward(1-q7::gamma(index.dimensions+3));index.kernel_denominator=index.residual_denominator;
 index.codes.assign(index.rows*index.stride,0);index.source_stat.resize(index.rows);index.radius.resize(index.rows);
 for(size_t i=0;i<index.rows;++i)index.radius[i]=q7::float_up(index.normalized_code(rows[i],index.codes.data()+i*index.stride,&index.source_stat[i]));
 return index;
}

// Every supported dimension, including every possible padding length.
// The integer fixture is independent of normalized_code/build/query conversion.
void all_padded_widths(){
 std::mt19937 rng(0x7c0ded);
 for(size_t width=32;width<=512;++width){
  q7::Index index;index.rows=4;index.dimensions=width;index.stride=(width+31)/32*32;
  index.codes.assign(4*index.stride,0);index.source_stat.assign(4,0);index.radius.assign(4,0);
  for(size_t row=0;row<4;++row)for(size_t j=0;j<width;++j){
   const int c=row==0?0:row==1?127:row==2?int((j%2)*127):int(rng()%128);
   index.codes[row*index.stride+j]=uint8_t(c);index.source_stat[row]+=c*c-128*c;
  }
  for(unsigned kind=0;kind<4;++kind){
   q7::Query query;query.eligible=true;query.code.assign(index.stride,0);query.shifted.assign(index.stride,-64);
   for(size_t j=0;j<width;++j){const int c=kind==0?0:kind==1?127:kind==2?int((j%2)*127):64;
    query.code[j]=uint8_t(c);query.shifted[j]=int8_t(c-64);query.norm+=c*c;}
   int32_t distances[4];const size_t ids[4]={0,1,2,3};index.integer_distance4(ids,query,distances);
   for(size_t row=0;row<4;++row){require(distances[row]==reference_integer(index,row,query),"all-width batch integer");
    require(index.integer_distance(row,query)==distances[row],"all-width scalar SIMD integer");}
   for(double threshold:{0.0,1.0,std::sqrt(double(distances[3])),std::nextafter(std::sqrt(double(distances[3])),0.0),double(INFINITY)}){
    uint32_t expected=0;
    for(size_t row=0;row<4;++row){const double sum=q7::add_up(threshold,double(index.radius[row]));
     if(!(double(reference_integer(index,row,query))>q7::mul_up(sum,sum)))expected|=1u<<row;}
    require(checked_screen(index,0,query,threshold)==expected,"all-width fused outward mask");
   }
   if((width==32||width==33||width==511||width==512)&&kind==3)guarded_block(index,query);
   ++all_width_cases;
  }
 }
}

void clipped_range_cases(){
 const float largest=std::numeric_limits<float>::max(),tiny=std::numeric_limits<float>::denorm_min();
 require(std::isinf(q7::float_up(double(largest)*2)),"overflowing source radius must become infinity");
 require(std::isinf(q7::float_up(std::numeric_limits<double>::max())),"huge source radius must become infinity");
 require(std::isinf(q7::float_up(INFINITY)),"infinite source radius must remain infinity");
 const float large=std::ldexp(1.0f,100);
 const std::array<std::array<float,2>,5> ranges={{{-1,1},{0,tiny},{1,std::nextafter(1.0f,INFINITY)},
                                                {-largest/2,largest/2},{large,std::nextafter(large,INFINITY)}}};
 std::mt19937 rng(0x71626f75);uint64_t infinite_sources=0,outside_sources=0,outside_queries=0;
 for(size_t width:{size_t(32),size_t(33),size_t(127),size_t(128),size_t(129),size_t(511),size_t(512)}){
  for(const auto& range:ranges){
   std::vector<std::vector<float>> rows(40,std::vector<float>(width));
   for(size_t i=0;i<rows.size();++i)for(size_t j=0;j<width;++j){
    const uint32_t bits=(uint32_t(rng())&0x807fffffu)|(uint32_t(1+rng()%254)<<23);rows[i][j]=from_bits(bits);
   }
   const std::array<float,10> special={0.0f,-0.0f,range[0],range[1],largest,-largest,tiny,-tiny,0.5f,-0.5f};
   for(size_t i=0;i<special.size();++i)std::fill(rows[i].begin(),rows[i].end(),special[i]);
   // Late equal-distance rows must survive clipping even after an earlier
   // candidate fills the heap. Rows 38/39 also test bit-identical duplicates.
   rows[38]=rows[0];rows[39]=rows[0];
   const auto index=index_with_clipped_range(rows,range[0],range[1]);
   for(size_t i=0;i<rows.size();++i){infinite_sources+=std::isinf(index.radius[i]);for(float value:rows[i])outside_sources+=double(value)<index.lo||double(value)>index.hi;}
   std::vector<std::vector<float>> queries(rows.begin(),rows.begin()+10);
   auto adjacent=rows[0];adjacent[0]=std::nextafter(range[1],INFINITY);require(std::isfinite(adjacent[0]),"finite adjacent test query");queries.push_back(adjacent);
   for(const auto& query:queries)for(float value:query)outside_queries+=double(value)<index.lo||double(value)>index.hi;
   verify_index(rows,index,queries);
   heap_tail_cases(rows,index);
   // An infinite radius must disable rejection for that source even when the
   // integer code distance is maximal and the heap threshold is zero.
   const auto q=index.query(queries.front());const double threshold=index.normalized_threshold(0,q);
   for(size_t i=0;i<rows.size();++i)if(std::isinf(index.radius[i]))require(!index.reject(i,q,threshold),"infinite source radius rejected");
   // Explicitly visit all rows in reverse so equal-distance smaller IDs arrive
   // after larger IDs. Independent full sorting decides the expected TopK.
   std::vector<size_t> ids;for(size_t i=rows.size();i>0;--i)ids.push_back(i-1);
   for(size_t limit:{size_t(1),size_t(2),size_t(3),size_t(10),size_t(33),size_t(50)}){
    std::vector<Candidate> expected;for(size_t id:ids)expected.push_back({id,reference_distance(rows[id],queries[0])});
    std::sort(expected.begin(),expected.end(),better);expected.resize(std::min(limit,expected.size()));
    for(bool block:{false,true}){const auto actual=heap_query(rows,index,queries[0],ids,limit,block);
     require(actual.size()==expected.size(),"clipped heap size");for(size_t i=0;i<actual.size();++i){require(actual[i].id==expected[i].id,"clipped equal-distance primary key");require(actual[i].distance==expected[i].distance,"clipped exact distance");}
    }
   }
  }
 }
 require(infinite_sources>0&&outside_sources>0&&outside_queries>0,"clipped tests did not exercise intended domain");
 std::cout<<"CLIPPED_DOMAIN infinite_sources="<<infinite_sources<<" outside_sources="<<outside_sources<<" outside_queries="<<outside_queries<<'\n';
}

}
int main(){
#if defined(__GNUC__) && defined(__x86_64__)
 if(!__builtin_cpu_supports("avx2")){std::cout<<"Q7 numeric regression skipped: AVX2 unavailable\n";return 77;}
#else
 std::cout<<"Q7 numeric regression skipped: unsupported target\n";return 77;
#endif
 try{
require(!q7::Index{}.wide&&!q7::Index{}.direct,"default Index must stay seven-bit coded");
#ifdef MVDB_Q7_DISABLE_VNNI
 require(!q7::avx_vnni_supported(),"forced VNNI disable not active");
#else
 if(!q7::avx_vnni_supported()){std::cout<<"Coded numeric unavailable: production VNNI path not exercised\n";return 77;}
#endif
 next_up_cases();numeric_cases();clipped_range_cases();all_padded_widths();
 require(dispatch_masks>0&&all_width_cases==481*4,"missing fused mask/dimension coverage");
#ifdef MVDB_Q7_DISABLE_VNNI
 require(coded_explicit_masks==0&&fallback_masks==dispatch_masks&&guarded_vnni_blocks==0,"fallback path coverage mismatch");
#else
 require(coded_explicit_masks==dispatch_masks&&fallback_masks==0&&guarded_vnni_blocks>0,"production fused path not covered");
#endif
 std::cout<<"{\"passed\":true,\"checks\":"<<checks<<",\"block4\":true,\"guard_pages\":";
#ifdef __linux__
  std::cout<<"true";
#else
  std::cout<<"false";
#endif
  std::cout<<",\"wide\":false,\"direct\":false,\"dispatch_masks\":"<<dispatch_masks
   <<",\"coded_explicit_masks\":"<<coded_explicit_masks<<",\"fallback_masks\":"<<fallback_masks
   <<",\"guarded_vnni_blocks\":"<<guarded_vnni_blocks<<",\"all_width_cases\":"<<all_width_cases<<"}\n";return 0;
 }catch(const std::exception& error){std::cerr<<"Q7 numeric regression: "<<error.what()<<'\n';return 1;}
}
