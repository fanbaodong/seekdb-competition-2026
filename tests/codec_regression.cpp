// Lightweight format-preserving codec regression; no filesystem or database.
// The floating-point reference encoder is intentionally independent of the
// production bit-field encoder. Compare mode, scale and every encoded byte.
#include "packed_vector.hpp"
#include <iostream>
#include <random>
#include <stdexcept>
namespace reference_encoder {
inline uint32_t bits(float x){uint32_t b;std::memcpy(&b,&x,4);return b;}
inline unsigned mode(const std::vector<float>& a,int& scale){
 if(a.size()<8)return 0;
 bool positive=false,negative=false;scale=104;
 for(float f:a){
  uint32_t b=bits(f),m=b&0x7fffffff;
  if(!m){if(b)return 0;continue;}
  if(m>=0x7f800000)return 0;
  negative|=bool(b>>31);positive|=!(b>>31);
  unsigned e=(m>>23)&255;uint32_t significand=m&0x7fffff;
  int exponent=-149;if(e){significand|=0x800000;exponent=int(e)-150;}
  exponent+=__builtin_ctz(significand);scale=std::min(scale,exponent);
 }
 if(scale < -126 || scale > 104)return 0;
 unsigned kind=positive&&negative?3:negative?2:1;
 for(float f:a){
  double q=std::ldexp(double(f),-scale);
  if(kind==2)q=-q;
  const double low=kind==3?-8388608.0:0.0,high=kind==3?8388607.0:16777215.0;
  if(q<low||q>high||q!=std::trunc(q))return 0;
  float roundtrip=static_cast<float>(std::ldexp(kind==2?-q:q,scale));
  if(bits(roundtrip)!=bits(f))return 0;
 }
 return kind;
}
inline void encode(std::vector<char>& out,const std::vector<float>& a){
 int scale=0;unsigned kind=mode(a,scale);
 out.push_back(static_cast<char>(kind));out.push_back(static_cast<char>(scale));out.push_back(0);out.push_back(0);
 if(!kind){const char* p=reinterpret_cast<const char*>(a.data());out.insert(out.end(),p,p+4*a.size());return;}
 for(float f:a){double q=std::ldexp(double(f),-scale);if(kind==2)q=-q;
  uint32_t n=static_cast<uint32_t>(static_cast<int32_t>(q));
  out.push_back(static_cast<char>(n));out.push_back(static_cast<char>(n>>8));out.push_back(static_cast<char>(n>>16));
 }
}

}
namespace {
size_t checks=0,cases=0,planar_cases=0,modes[4]={};
void check(bool value,const char* message){++checks;if(!value)throw std::runtime_error(message);}
float from_bits(uint32_t bits){float f;std::memcpy(&f,&bits,4);return f;}
void verify(const std::vector<float>& input){
 int expected_scale=17,actual_scale=17;
 unsigned expected=reference_encoder::mode(input,expected_scale),actual=packed_vector::mode(input,actual_scale);
 check(expected==actual,"mode differs from reference");check(expected_scale==actual_scale,"scale differs from reference");++modes[actual];
 std::vector<char> before(cases%23);for(size_t i=0;i<before.size();++i)before[i]=char((i*37+cases)%256);
 auto encoded=before,reference=before;reference_encoder::encode(reference,input);packed_vector::encode(encoded,input);
 check(encoded==reference,"encoded bytes differ from reference");
 const auto decoded=packed_vector::decode(encoded.data()+before.size(),input.size());
 check(input.empty()||std::memcmp(input.data(),decoded.data(),4*input.size())==0,"float32 bit pattern changed");
 reference_encoder::encode(reference,input);packed_vector::encode(encoded,input);
 check(encoded==reference,"appending a second vector changed bytes");
 // Construct the new layout solely from the independent arithmetic encoder.
 std::vector<char> plane_reference;reference_encoder::encode(plane_reference,input);
 if(expected==1){
  auto interleaved=plane_reference;plane_reference[2]=1;
  for(size_t j=0;j<input.size();++j)for(size_t lane=0;lane<3;++lane)
   plane_reference[4+lane*input.size()+j]=interleaved[4+3*j+lane];
  ++planar_cases;
 }
 auto plane_encoded=before,plane_expected=before;
 plane_expected.insert(plane_expected.end(),plane_reference.begin(),plane_reference.end());
 packed_vector::encode(plane_encoded,input,true);
 check(plane_encoded==plane_expected,"planar bytes differ from independent reference");
 const auto plane_decoded=packed_vector::decode(plane_encoded.data()+before.size(),input.size());
 check(input.empty()||std::memcmp(input.data(),plane_decoded.data(),4*input.size())==0,"planar float32 bit pattern changed");
 packed_vector::encode(plane_encoded,input,true);
 plane_expected.insert(plane_expected.end(),plane_reference.begin(),plane_reference.end());
 check(plane_encoded==plane_expected,"appending a second planar vector changed bytes");++cases;
}
}
int main(){try{
 std::mt19937 rng(819941);
 for(size_t n:{0u,1u,7u,8u,9u,16u,17u,32u,33u,128u,129u})for(unsigned trial=0;trial<24;++trial)for(unsigned family=0;family<10;++family){
  std::vector<float> values(n);
  for(float& f:values){uint32_t b=rng();if((b&0x7f800000)==0x7f800000)b^=0x00800000;
   switch(family){
    case 0:f=float(rng()&0xffffff)/16777216;break;
    case 1:f=-float(rng()&0xffffff)/16777216;break;
    case 2:f=float(int(rng()&0xffffff)-8388608)/8388608;break;
    case 3:f=from_bits(b);break;
    case 4:f=0;break;
    case 5:f=-0.0f;break;
    case 6:f=from_bits(b&0x807fffff);break;
    case 7:f=std::ldexp(float(rng()&0xffffff),104);break;
    case 8:f=std::ldexp(float(rng()%255+1),-126);break;
    default:f=from_bits((b&0x807fffff)|((rng()%254+1)<<23));
   }
  }
  if(family==1&&!values.empty())values[0]=0.0f; // Negative-only mode must retain positive zero.
  verify(values);
 }
 for(unsigned sign=0;sign<2;++sign)for(unsigned exponent:{0u,1u,2u,102u,103u,125u,126u,127u,128u,230u,253u,254u})for(uint32_t fraction:{0u,1u,2u,3u,0x3fffffu,0x400000u,0x7ffffeu,0x7fffffu}){
  float f=from_bits((sign<<31)|(exponent<<23)|fraction);verify(std::vector<float>(8,f));
  std::vector<float> mixed(9,f);mixed[0]=-f;mixed.back()=0;verify(mixed);
 }
 for(int scale:{-127,-126,-24,0,104})for(uint32_t bound:{8388607u,8388608u,16777215u,16777216u})for(unsigned signs=0;signs<4;++signs){
  std::vector<float> values(17,std::ldexp(1.0f,scale));values[0]=std::ldexp(float(bound),scale);
  if(signs&1)values[0]=-values[0];if(signs&2)values[1]=-values[1];verify(values);
 }
 // Negative zero encountered early/late must also retain the RAW descriptor.
 for(size_t n:{8u,32u,128u})for(size_t position:{size_t(0),n-1}){std::vector<float> values(n,1);values[position]=-0.0f;verify(values);}
 for(unsigned mode=0;mode<4;++mode)check(modes[mode]>0,"codec mode was not covered");
 check(planar_cases>0,"positive planar codec was not covered");
 std::cout<<"CODEC_REGRESSION passed=true cases="<<cases<<" planar_cases="<<planar_cases<<" assertions="<<checks<<" modes="<<modes[0]<<','<<modes[1]<<','<<modes[2]<<','<<modes[3]<<'\n';return 0;
 }catch(const std::exception& e){std::cerr<<"CODEC_REGRESSION failed: "<<e.what()<<'\n';return 1;}}
