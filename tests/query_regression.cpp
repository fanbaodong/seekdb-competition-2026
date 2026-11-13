// Supplemental independent oracles for the bounded scan cache and SIMD screen.
// Include the engine to test the rejection bound directly, without exposing a
// production diagnostic API. Do not link engine.o a second time.
#include "engine.cpp"
#include <chrono>
#include <iostream>
#include <random>

using namespace mvdb;
namespace {
size_t checks=0;
void check(bool value,const char* message){++checks;if(!value)throw std::runtime_error(message);}
std::vector<int64_t> ids(const Result& result){std::vector<int64_t> out;for(const auto& row:result.rows)out.push_back(std::get<int64_t>(row[0]));return out;}
Select query(size_t dimension,size_t limit=10){Select q;q.table="t";q.projection={{"id",false,{},{}},{"v",true,std::vector<float>(dimension,0),"d"}};q.ordered=true;q.order=q.projection[1];q.limit=limit;return q;}

void screening_bound(){
#if defined(__GNUC__) && defined(__x86_64__)
 if(!__builtin_cpu_supports("avx2")){std::cout<<"SKIP SIMD direct test: AVX2 unavailable\n";return;}
 std::mt19937 gen(6915723);size_t rejected=0;
 for(size_t n:{32u,33u,63u,64u,127u,128u,129u,511u,1024u,4096u}){
  const double factor=1+8.0*(n+4)*std::numeric_limits<float>::epsilon();
  const double floor=16.0*n*std::numeric_limits<float>::min();
  std::vector<float> a(n),b(n);
  for(size_t trial=0;trial<1200;++trial){
   for(size_t j=0;j<n;++j){
    // Uniform, almost equal, subnormal, overflowing float-square, and arbitrary
    // finite float32 bit patterns. Source data and SQL results remain finite.
    if(trial%5==0){a[j]=float(int(gen()%20001)-10000)/1024;b[j]=float(int(gen()%20001)-10000)/1024;}
    else if(trial%5==1){a[j]=float(gen()%10000)/4096;b[j]=std::nextafter(a[j],(j%2)?INFINITY:-INFINITY);}
    else if(trial%5==2){a[j]=float(int(gen()%201)-100)*std::numeric_limits<float>::denorm_min();b[j]=-a[j];}
    else if(trial%5==3){a[j]=(j%2?1.0f:-1.0f)*std::numeric_limits<float>::max()/2;b[j]=-a[j];}
    else {uint32_t x=gen(),y=gen();if((x&0x7f800000)==0x7f800000)x^=0x00800000;if((y&0x7f800000)==0x7f800000)y^=0x00800000;std::memcpy(&a[j],&x,4);std::memcpy(&b[j],&y,4);}
   }
   const auto* raw=reinterpret_cast<const char*>(a.data());
   const double exact=squared_distance(raw,b);const float rough=distance_screen_avx2(raw,b);
   for(double threshold:{exact,std::nextafter(exact,INFINITY),exact*1.01,exact*0.99,exact*0.5,0.0}){
    const bool discard=std::isfinite(rough)&&double(rough)>threshold*factor+floor;
    check(!discard||exact>threshold,"screen rejected an admissible exact distance");rejected+=discard;
   }
  }
 }
 check(rejected>1000,"screen never exercised rejection");
 std::cout<<"PASS screening_bound discarded="<<rejected<<"\n";
#endif
}

void quantized_bound(){
#if defined(__GNUC__) && defined(__x86_64__)
 if(!__builtin_cpu_supports("avx2"))return;
 std::mt19937 gen(713978);size_t discarded=0;
 for(size_t n:{32u,33u,63u,128u,129u,511u,4096u}){
  std::vector<float> a(n),b(n);std::vector<uint8_t> ac(n),bc(n);
  for(size_t trial=0;trial<240;++trial){
   double lo=INFINITY,hi=-INFINITY;
   for(size_t i=0;i<n;++i){
    if(trial%6==0){a[i]=float(gen()%100000)/100000;b[i]=float(gen()%100000)/100000;}
    else if(trial%6==1){a[i]=1;b[i]=std::nextafter(1.0f,i%2?INFINITY:0);}
    else if(trial%6==2){a[i]=float(int(gen()%201)-100)*std::numeric_limits<float>::denorm_min();b[i]=-a[i];}
    else if(trial%6==3){a[i]=std::numeric_limits<float>::max();b[i]=std::nextafter(a[i],0.0f);}
    else if(trial%6==4){a[i]=i%2?std::numeric_limits<float>::max():-std::numeric_limits<float>::max();b[i]=-a[i];}
    else{uint32_t x=gen(),y=gen();if((x&0x7f800000)==0x7f800000)x^=0x00800000;if((y&0x7f800000)==0x7f800000)y^=0x00800000;std::memcpy(&a[i],&x,4);std::memcpy(&b[i],&y,4);}
    lo=std::min({lo,double(a[i]),double(b[i])});hi=std::max({hi,double(a[i]),double(b[i])});
   }
   check(hi>lo,"quantized test needs a nonzero range");const double step=(hi-lo)/255;
   uint32_t scalar=0;
   for(size_t i=0;i<n;++i){ac[i]=quantize(a[i],lo,step);bc[i]=quantize(b[i],lo,step);int d=int(ac[i])-int(bc[i]);scalar+=d*d;
    for(auto pair:{std::pair<float,uint8_t>{a[i],ac[i]},{b[i],bc[i]}}){
     const long double error=std::abs(static_cast<long double>(pair.first)-lo-static_cast<long double>(step)*pair.second);
     check(error<=0.501L*step,"quantization reconstruction exceeds bound");
    }
   }
   const auto integer=quantized_distance(ac.data(),bc.data(),n);check(integer==scalar,"integer SIMD differs from scalar sum");
   const double exact=squared_distance(reinterpret_cast<const char*>(a.data()),b);
   for(double threshold:{exact,std::nextafter(exact,INFINITY),exact*1.01,exact*0.99,exact*0.5,0.0}){
    const bool discard=double(integer)>quantized_threshold(threshold,step,n);
    check(!discard||exact>threshold,"byte index rejected admissible candidate");discarded+=discard;
   }
  }
 }
 check(discarded>1000,"byte rejection path not exercised");
 std::cout<<"PASS quantized_bound discarded="<<discarded<<"\n";
#endif
}

void quantized_visibility(const std::string& path){
 using Item=std::pair<int64_t,std::vector<float>>;
 std::map<int64_t,Item> model;
 auto q=query(33,10);q.where={{"bucket","=",int64_t(1)}};
 auto verify=[&](Engine& db){
  std::vector<std::pair<long double,int64_t>> truth;
  for(const auto& row:model){if(!q.where.empty()&&row.second.first!=std::get<int64_t>(q.where[0].value))continue;
   long double d=0;for(size_t i=0;i<33;++i){long double delta=static_cast<long double>(row.second.second[i])-q.order.query[i];d+=delta*delta;}truth.emplace_back(d,row.first);}
  std::sort(truth.begin(),truth.end(),[&](auto a,auto b){if(a.first==b.first)return a.second<b.second;return q.descending?a.first>b.first:a.first<b.first;});truth.resize(std::min(q.limit,truth.size()));
  for(int repeat=0;repeat<4;++repeat){auto rows=db.execute(q).rows;check(rows.size()==truth.size(),"byte index visibility row count");for(size_t i=0;i<rows.size();++i){check(std::get<int64_t>(rows[i][0])==truth[i].second,"byte index stale ID/order");check(std::abs(std::get<double>(rows[i][1])-std::sqrt(truth[i].first))<1e-10L*std::max(1.0L,std::sqrt(truth[i].first)),"byte index stale distance");}}
 };
 {
  Engine db(path);db.execute(Create{"t",{{"id",Type::Integer,0,true},{"bucket",Type::Integer,0,false},{"v",Type::Vector,33,false}}});
  db.execute(Create{"other",{{"id",Type::Integer,0,true},{"bucket",Type::Integer,0,false},{"v",Type::Vector,33,false}}});
  Insert in;in.table="t";std::mt19937 gen(83471);
  for(int64_t i=299;i>=0;--i){std::vector<float> v(33);for(auto& x:v)x=float(int(gen()%4001)-2000)/1000;model[i]={i%3,v};in.rows.push_back({i,i%3,v});}
  db.execute(in);in.table="other";std::reverse(in.rows.begin(),in.rows.end());db.execute(in);
  verify(db);q.table="other";verify(db);q.table="t";verify(db);
  const auto saved=model;
  db.execute(Begin{});db.execute(Update{"t",{{"v",std::vector<float>(33,0)}},{{"id","=",int64_t(100)}}});model[100].second.assign(33,0);verify(db);
  db.execute(Update{"t",{{"bucket",int64_t(2)}},{{"id","=",int64_t(100)}}});model[100].first=2;verify(db);
  db.execute(Delete{"t",{{"id","=",int64_t(1)}}});model.erase(1);verify(db);
  db.execute(Rollback{});model=saved;verify(db);
  db.execute(Begin{});try{db.execute(Insert{"t",{},{{int64_t(999),int64_t(1),std::vector<float>(33,0)},{int64_t(1),int64_t(1),std::vector<float>(33,0)}}});check(false,"duplicate accepted");}catch(const Error& e){check(e.code=="DUPLICATE_KEY","unexpected insert failure");}
  verify(db);db.execute(Commit{});verify(db);
  db.execute(Insert{"t",{},{{int64_t(999),int64_t(1),std::vector<float>(33,0)}}});model[999]={1,std::vector<float>(33,0)};verify(db);
  // Out-of-range queries must use the original float/double path; DESC also bypasses the index.
  q.order.query.assign(33,100);q.projection[1].query=q.order.query;verify(db);q.descending=true;verify(db);q.descending=false;
  q.order.query.assign(33,0);q.projection[1].query=q.order.query;q.where.clear();q.limit=500;verify(db);
 }
 Engine reopened(path);verify(reopened);
 // Constant data has no usable quantization scale and must retain exact ties.
 reopened.execute(Update{"t",{{"v",std::vector<float>(33,1)}},{}});for(auto& row:model)row.second.second.assign(33,1);verify(reopened);
 std::cout<<"PASS quantized_visibility tables update delete rollback failed_insert restart constant out_of_range\n";
}

void visibility(const std::string& path){
 Engine db(path);db.execute(Create{"t",{{"id",Type::Integer,0,true},{"cat",Type::Text,1,false},{"v",Type::Vector,2,false}}});
 db.execute(Insert{"t",{},{{int64_t(1),std::string("a"),std::vector<float>{0,0}},{int64_t(2),std::string("a"),std::vector<float>{3,0}},{int64_t(3),std::string("b"),std::vector<float>{1,0}},{int64_t(4),std::string("a"),std::vector<float>{4,0}}}});
 auto q=query(2,3);q.where={{"cat","=",std::string("a")}};
 auto expect=[&](std::vector<int64_t> want){for(int i=0;i<3;++i)check(ids(db.execute(q))==want,"stale cached candidate list");};
 expect({1,2,4});
 db.execute(Update{"t",{{"v",std::vector<float>{5,0}}},{{"id","=",int64_t(2)}}});expect({1,4,2});
 db.execute(Begin{});db.execute(Update{"t",{{"cat",std::string("b")}},{{"id","=",int64_t(4)}}});expect({1,2});
 db.execute(Rollback{});expect({1,4,2});
 db.execute(Insert{"t",{},{{int64_t(5),std::string("a"),std::vector<float>{0.5f,0}}}});expect({1,5,4});
 db.execute(Begin{});db.execute(Delete{"t",{{"id","=",int64_t(1)}}});expect({5,4,2});db.execute(Rollback{});expect({1,5,4});
 db.execute(Begin{});
 try{db.execute(Insert{"t",{},{{int64_t(6),std::string("a"),std::vector<float>{0,0}},{int64_t(1),std::string("a"),std::vector<float>{0,0}}}});check(false,"duplicate insert accepted");}catch(const Error& e){check(e.code=="DUPLICATE_KEY","wrong duplicate error");}
 expect({1,5,4});db.execute(Commit{});expect({1,5,4});
 std::cout<<"PASS cached_visibility\n";
}

void numeric_rank(const std::string& path){
 for(int mode=0;mode<3;++mode){
  const size_t dimension=mode==2?4096:128;
  Engine db(path+"-"+std::to_string(mode));db.execute(Create{"t",{{"id",Type::Integer,0,true},{"v",Type::Vector,dimension,false}}});
  std::vector<float> a(dimension,0),b(dimension,0);
  if(mode==0){a[0]=2.0e19f;b[0]=1.9e19f;}
  else if(mode==1){a[0]=b[0]=std::ldexp(1.0f,63);a[1]=std::ldexp(1.0f,50);}
  else{
   b[0]=1;for(size_t i=16;i<dimension;i+=16)b[i]=std::nextafter(std::ldexp(1.0f,-12),INFINITY);
   long double distance=0;for(float x:b)distance+=static_cast<long double>(x)*x;
   a[0]=static_cast<float>(std::sqrt(distance*(1+1e-6L)));
  }
  long double da=0,db_squared=0;for(size_t i=0;i<dimension;++i){da+=static_cast<long double>(a[i])*a[i];db_squared+=static_cast<long double>(b[i])*b[i];}
  check(db_squared<da,"numeric example independent oracle");
  db.execute(Insert{"t",{},{{int64_t(1),a},{int64_t(2),b}}});
  auto q=query(dimension,1);for(int repeat=0;repeat<3;++repeat)check(ids(db.execute(q))==std::vector<int64_t>{2},"numeric screening lost true winner");
  q.limit=2;check(ids(db.execute(q))==std::vector<int64_t>({2,1}),"numeric exact rank");
 }
 std::cout<<"PASS numeric_rank overflow finite_tie accumulated_error\n";
}

void exact_oracle(const std::string& path,size_t n,size_t dim){
 Engine db(path);db.execute(Create{"t",{{"id",Type::Integer,0,true},{"bucket",Type::Integer,0,false},{"v",Type::Vector,dim,false}}});
 std::mt19937 gen(682723);std::vector<std::vector<float>> vectors(n);
 for(size_t base=0;base<n;base+=100){Insert in;in.table="t";
  for(size_t i=base;i<std::min(n,base+100);++i){auto& v=vectors[i];v.resize(dim);for(auto& x:v)x=float(int(gen()%33)-16)/8;
   // Exact ties and adjacent float32 coordinates must retain the primary-key rule.
   if(i%13==0)v.assign(dim,1);
   if(i%17==0)v.assign(dim,std::nextafter(1.0f,2.0f));
   in.rows.push_back({int64_t(i)-100,int64_t(i%32),v});}
  db.execute(in);
 }
 for(size_t trial=0;trial<72;++trial){auto q=query(dim,trial%9?10:n+1);q.descending=trial%7==0;
  for(auto& x:q.order.query)x=float(int(gen()%17)-8)/4;
  q.projection[1].query=q.order.query;
  int group=trial%3?int(trial%32):-1;if(group>=0)q.where={{"bucket","=",int64_t(group)}};
  std::vector<std::pair<long double,int64_t>> truth;
  for(size_t i=0;i<n;++i){if(group>=0&&int(i%32)!=group)continue;long double distance=0;for(size_t j=0;j<dim;++j){long double d=static_cast<long double>(vectors[i][j])-q.order.query[j];distance+=d*d;}truth.emplace_back(distance,int64_t(i)-100);}
  std::sort(truth.begin(),truth.end(),[&](auto a,auto b){if(a.first==b.first)return a.second<b.second;return q.descending?a.first>b.first:a.first<b.first;});truth.resize(std::min(q.limit,truth.size()));
  for(int repeat=0;repeat<2;++repeat){auto result=db.execute(q);check(result.rows.size()==truth.size(),"oracle row count");for(size_t i=0;i<truth.size();++i){check(std::get<int64_t>(result.rows[i][0])==truth[i].second,"exact oracle ID/tie mismatch");double distance=std::get<double>(result.rows[i][1]);check(std::abs(distance-std::sqrt(truth[i].first))<=1e-10L*std::max(1.0L,std::sqrt(truth[i].first)),"oracle distance mismatch");}}
 }
 std::cout<<"PASS exact_oracle rows="<<n<<" dimensions="<<dim<<"\n";
}
}
int main(int argc,char** argv){try{
 std::string root=argc>1?argv[1]:"/data/query-regression";root+="-"+std::to_string(getpid());
 check(!std::filesystem::exists(root),"test path exists");
 screening_bound();quantized_bound();quantized_visibility(root+"/quantized");visibility(root+"/visibility");numeric_rank(root+"/numeric");exact_oracle(root+"/screen",1100,128);exact_oracle(root+"/tail",140,33);exact_oracle(root+"/large",70000,2);
 std::cout<<"QUERY_REGRESSION passed=true assertions="<<checks<<"\n";return 0;
 }catch(const std::exception& e){std::cerr<<"QUERY_REGRESSION failed: "<<e.what()<<"\n";return 1;}}
