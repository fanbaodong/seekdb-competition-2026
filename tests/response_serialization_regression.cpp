#define main original_stdio_entry_for_test
#include "../tools/stdio_runner.cpp"
#undef main
#include <cstring>
#include <limits>
#include <random>

int main(){
 std::mt19937_64 random(45151);size_t count=0;std::string actual;
 const auto verify=[&](const mvdb::Row& row){
  append_row_json(actual,row);
  if(actual!=row_json(row).dump())throw std::runtime_error("direct output differs from original JSON DOM");
  ++count;
 };
 verify({});verify({int64_t(INT64_MIN),int64_t(INT64_MAX),std::string("'\n\t\\中文😀"),-0.0,
                   std::vector<float>{0.0f,-0.0f,std::numeric_limits<float>::denorm_min(),std::numeric_limits<float>::max()}});
 for(size_t i=0;i<20000;++i){
  uint64_t word=random();double value;std::memcpy(&value,&word,8);
  if(!std::isfinite(value))continue;
  int64_t integer;word=random();std::memcpy(&integer,&word,8);
  std::vector<float> values;
  for(size_t j=0;j<i%11;++j){uint32_t bits=uint32_t(random());float f;std::memcpy(&f,&bits,4);if(std::isfinite(f))values.push_back(f);}
  verify({integer,value,std::string("A'\\中\nZ"),std::move(values)});
 }
 if(count<19000)throw std::runtime_error("insufficient serialization cases");
 std::cout<<"response serialization PASS exact_wire_rows="<<count<<"\n";
}
