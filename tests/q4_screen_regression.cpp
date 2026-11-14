// Independent scalar/long-double oracles for the Q4 screen, not engine results.
// Include the implementation to reach its internal kernels; do not link engine.o.
// Example: g++ -std=c++17 -O3 -Isrc tests/q4_screen_regression.cpp -o q4_screen_regression
#include "engine.cpp"
#include <iostream>
#include <random>

using namespace mvdb;
namespace {
size_t checks=0,valid_rejections=0;
void check(bool ok,const char* message){++checks;if(!ok)throw std::runtime_error(message);}

#if defined(__GNUC__) && defined(__x86_64__)
void masks(){
 alignas(32) uint16_t lower[32];
 // Traverse every uint16 value; the other lanes deliberately cross signed and
 // packing boundaries. The scalar oracle has no bias, pack, or permutation.
 for(unsigned value=0;value<65536;++value){
  for(size_t i=0;i<32;++i)lower[i]=uint16_t(value+i*1999);
  for(double threshold:{0.0,0.1,255.9,32767.9,32768.0,62976.0,65534.9,65535.0})
   for(size_t n:{0u,1u,7u,16u,31u,32u}){
    uint32_t expected=0;for(size_t i=0;i<n;++i)if(double(lower[i])<=threshold)expected|=uint32_t(1)<<i;
    check(q4_survivors(lower,threshold,n)==expected,"mask unsigned order, threshold, lane or tail");
   }
 }
 for(double threshold:{-1.0,std::numeric_limits<double>::quiet_NaN(),std::numeric_limits<double>::infinity()})
  check(q4_survivors(lower,threshold,32)==UINT32_MAX,"unsupported threshold must retain all");
}

void maximum_sum(){
 for(size_t dimension:{32u,33u,127u,128u,511u,512u}){
  const size_t pairs=(dimension+1)/2;
  std::vector<uint8_t> codes(32*pairs,255),lut(64*pairs,123);
  if(dimension%2)std::fill(lut.end()-32,lut.end(),0);
  alignas(32)uint16_t lower[32];q4_block_lower(codes.data(),lut.data(),pairs,lower);
  for(auto value:lower)check(value==dimension*123,"maximum sum or odd tail overflow");
  check(q4_survivors(lower,double(dimension*123),32)==UINT32_MAX,"equal integer threshold discarded");
  check(q4_survivors(lower,double(dimension*123)-0.25,32)==0,"strict integer threshold not discarded");
 }
}

void residual_geometry(){
 std::mt19937 random(110214);
 for(size_t n:{32u,33u,128u,511u,512u})for(unsigned distribution=0;distribution<8;++distribution)for(unsigned trial=0;trial<20;++trial){
  std::vector<float> data(32*n),query(n);double lo=INFINITY,hi=-INFINITY;
  auto sample=[&](){
   if(distribution==0)return float(int(random()%40001)-20000)/10000;
   if(distribution==1)return std::ldexp(float(int(random()%40001)-20000)/10000,126);
   if(distribution==2)return std::ldexp(float(int(random()%40001)-20000)/10000,-146);
   if(distribution==3)return std::nextafter(1e30f,random()%2?INFINITY:-INFINITY);
   if(distribution==4)return std::nextafter(-1e30f,random()%2?INFINITY:-INFINITY);
   if(distribution==5){uint32_t bits=random()&0xfeffffff;float value;std::memcpy(&value,&bits,4);return value;}
   if(distribution==6)return std::ldexp(float(int(random()%101)-50),int(random()%200)-100);
   return random()%2?0.0f:1.0f;
  };
  for(auto& value:data){value=sample();lo=std::min(lo,double(value));hi=std::max(hi,double(value));}
  for(size_t j=0;j<n;++j){query[j]=trial%4?sample():data[j];lo=std::min(lo,double(query[j]));hi=std::max(hi,double(query[j]));}
  if(!(hi>lo))continue;
  if(trial%8==1)std::fill(query.begin(),query.end(),float(lo));
  if(trial%8==2)std::fill(query.begin(),query.end(),float(hi));
  const double step=(hi-lo)/15;
  const double slack=64*std::numeric_limits<double>::epsilon()*(std::max(std::abs(lo),std::abs(hi))/step+16);
  const size_t pairs=(n+1)/2;std::vector<uint8_t>codes(pairs*32),lut(pairs*64);float radius=0;
  for(size_t row=0;row<32;++row){double residual=0;
   for(size_t j=0;j<n;++j){const double y=(double(data[row*n+j])-lo)/step;const unsigned code=unsigned(std::min(15.0,std::max(0.0,std::floor(y+0.5))));
    codes[(j/2)*32+row]|=code<<((j%2)*4);const double delta=y-code;residual+=delta*delta;
   }
   radius=std::max(radius,std::nextafter(float((std::sqrt(residual)*(1+1e-10)+4*slack*std::sqrt(double(n)))*(1+1e-10)),INFINITY));
  }
  q4_build_lut(query,lo,step,lut.data());
  for(size_t j=0;j<n;++j)for(unsigned code=0;code<16;++code){const double y=(double(query[j])-lo)/step,delta=std::abs(y-code);
   const double value=std::floor(delta*delta*0.55*(1-1e-10));check(value>=0&&value<=123,"LUT entry outside proved range");
   check(lut[32*j+code]==uint8_t(value)&&lut[32*j+16+code]==uint8_t(value),"production SIMD LUT differs from original scalar bytes");
  }
  alignas(32)uint16_t lower[32];q4_block_lower(codes.data(),lut.data(),pairs,lower);
  for(size_t row=0;row<32;++row){unsigned scalar=0;long double real_distance=0,center=0,residual=0,query_error=0;
   for(size_t j=0;j<n;++j){const unsigned code=(codes[(j/2)*32+row]>>((j%2)*4))&15;scalar+=lut[32*j+code];
    const long double delta=static_cast<long double>(data[row*n+j])-query[j];real_distance+=delta*delta;
    const long double z=(static_cast<long double>(data[row*n+j])-lo)/step,zq=(static_cast<long double>(query[j])-lo)/step;
    const double computed=(double(query[j])-lo)/step;
    const long double dc=static_cast<long double>(computed)-code,dr=z-code,dq=zq-computed;
    center+=dc*dc;residual+=dr*dr;query_error+=dq*dq;
   }
   check(lower[row]==scalar,"SIMD lookup differs from independent integer sum");
   check(static_cast<long double>(lower[row])<=center*static_cast<long double>(0.55),"center LUT exceeds true center distance");
   check(static_cast<long double>(radius)>=std::sqrt(residual)+std::sqrt(query_error),"radius does not cover measured and query residuals");
   const long double normalized=std::max(0.0L,std::sqrt(static_cast<long double>(lower[row])/static_cast<long double>(0.55))-radius);
   check(normalized*normalized*step*step<=real_distance,"triangle bound exceeds true distance");
   const double reference=squared_distance(reinterpret_cast<const char*>(data.data()+row*n),query);
   for(double threshold:{reference,std::nextafter(reference,INFINITY),reference*1.01,reference*0.99,reference*0.5,0.0}){
    double upper=(std::sqrt(threshold)/step)*(1+1e-10)+double(radius);upper=upper*upper*0.55*(1+1e-10);
    const bool rejected=double(lower[row])>upper;
    check(!rejected||reference>threshold,"screen discarded a better or tied original-double candidate");
    check(bool(q4_survivors(lower,upper,32)&(uint32_t(1)<<row))==!rejected,"SIMD mask disagrees with geometric decision");
    valid_rejections+=rejected;
   }
  }
 }
 check(valid_rejections>1000,"insufficient exercised rejections");
}
#endif
}

int main(){try{
#if defined(__GNUC__) && defined(__x86_64__)
 if(!__builtin_cpu_supports("avx2")){std::cout<<"Q4_SCREEN_REGRESSION skipped: AVX2 unavailable\n";return 0;}
 masks();maximum_sum();residual_geometry();
 std::cout<<"Q4_SCREEN_REGRESSION passed=true assertions="<<checks<<" valid_rejections="<<valid_rejections<<'\n';
#else
 std::cout<<"Q4_SCREEN_REGRESSION skipped: unsupported architecture\n";
#endif
 return 0;
 }catch(const std::exception& error){std::cerr<<error.what()<<'\n';return 1;}}
