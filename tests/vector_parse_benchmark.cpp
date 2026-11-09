// Local differential microbenchmark of the previous strtod parser and current parser.
// Not an official competition benchmark; no protocol or ranking claims.
// Build independently (engine.cpp is included, do not link mvdb_core again):
// g++ -std=c++17 -O3 -Wall -Wextra -Wpedantic -Isrc tests/vector_parse_benchmark.cpp -o vector_parse_benchmark
// The reference function below is the actual parser preceding the from_chars change.
#include "engine.cpp"
#include <chrono>
#include <iomanip>
#include <iostream>
#include <random>
#include <sstream>
namespace mvdb {
std::vector<float> parse_vector_text_reference(const std::string& text) {
 const char* p=text.c_str(); const char* end=p+text.size();
 auto ws=[&]{while(p<end&&(*p==' '||*p=='\n'||*p=='\r'||*p=='\t'))++p;};
 ws();if(p==end||*p++!='[')fail("INVALID_VALUE","vector literal must be [numbers]");
 std::vector<float> out;ws();if(p<end&&*p==']'){++p;ws();if(p!=end)fail("INVALID_VALUE","trailing vector text");return out;}
 for(;;){
  ws();const char* start=p;
  if(p<end&&(*p=='-'||*p=='+'))++p;
  bool digit=false;while(p<end&&*p>='0'&&*p<='9'){++p;digit=true;}
  if(p<end&&*p=='.'){++p;while(p<end&&*p>='0'&&*p<='9'){++p;digit=true;}}
  if(!digit)fail("INVALID_VALUE","vector element must be finite number");
  if(p<end&&(*p=='e'||*p=='E')){++p;if(p<end&&(*p=='+'||*p=='-'))++p;const char* e=p;while(p<end&&*p>='0'&&*p<='9')++p;if(e==p)fail("INVALID_VALUE","invalid exponent");}
  std::string token(start,p);char* q=nullptr;double d=std::strtod(token.c_str(),&q);float f=static_cast<float>(d);
  if(!std::isfinite(d)||!std::isfinite(f)||q!=token.c_str()+token.size())fail("INVALID_VALUE","vector float32 overflow");
  out.push_back(f);
  ws();if(p==end)fail("INVALID_VALUE","unterminated vector");if(*p==']'){++p;break;}if(*p++!=',')fail("INVALID_VALUE","expected vector comma");
 }
 ws();if(p!=end)fail("INVALID_VALUE","trailing vector text");return out;
}

}

int main(){
 std::mt19937 generator(445291);std::uniform_real_distribution<float> uniform(-1.0f,1.0f);
 std::vector<std::string> inputs;
 for(int i=0;i<10000;++i){std::ostringstream out;out<<'['<<std::setprecision(9);for(int j=0;j<128;++j){if(j)out<<',';out<<uniform(generator);}out<<']';inputs.push_back(out.str());}
 inputs.push_back("[+1,-0,.5,1.,1e-1000,-1e-1000,1e-45,3.402823466e38]");
 for(auto& in:inputs){auto a=mvdb::parse_vector_text_reference(in),b=mvdb::parse_vector_text(in);if(a.size()!=b.size()||std::memcmp(a.data(),b.data(),a.size()*4))return 2;}
 for(auto in:{"[1e999]","[-1e999]","[3.4028236e38]","[NaN]","[1e]","[+Infinity]"}){int throws=0;try{mvdb::parse_vector_text_reference(in);}catch(const mvdb::Error&){++throws;}try{mvdb::parse_vector_text(in);}catch(const mvdb::Error&){++throws;}if(throws!=2)return 3;}
 volatile double sink=0;
 auto run=[&](bool optimized){auto start=std::chrono::steady_clock::now();for(auto& in:inputs){auto row=optimized?mvdb::parse_vector_text(in):mvdb::parse_vector_text_reference(in);sink+=row.front();}return std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count();};
 std::vector<double> old_times,new_times;
 for(int i=0;i<5;++i){if(i%2){new_times.push_back(run(true));old_times.push_back(run(false));}else{old_times.push_back(run(false));new_times.push_back(run(true));}}
 std::sort(old_times.begin(),old_times.end());std::sort(new_times.begin(),new_times.end());
 std::cout<<"{\"vectors\":10001,\"main_dimensions\":128,\"trials_each\":5,\"bitwise_equal\":true,\"reference_median_seconds\":"<<old_times[2]<<",\"from_chars_median_seconds\":"<<new_times[2]<<",\"speedup\":"<<old_times[2]/new_times[2]<<"}\n";
}
