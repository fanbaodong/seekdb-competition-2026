// Run in a fresh container with --memory=128m --memory-swap=128m.
// Dataset (~246 MB) exceeds the cgroup limit; source rows are generated in small batches.
#include "db.hpp"
#include <filesystem>
#include <iostream>
#include <unistd.h>
using namespace mvdb;
int main(int argc,char** argv){try{
 std::string path=argc>1?argv[1]:"/data/resource";path+="-"+std::to_string(getpid());
 if(std::filesystem::exists(path))throw std::runtime_error("test directory exists");
 constexpr int count=15000,dim=4096;
 {Engine db(path);db.execute(Create{"large",{{"id",Type::Integer,0,true},{"v",Type::Vector,dim,false}}});
 for(int base=0;base<count;base+=100){Insert batch;batch.table="large";for(int i=base;i<base+100;++i)batch.rows.push_back({int64_t(i),std::vector<float>(dim,float(i%100))});db.execute(Begin{});db.execute(batch);db.execute(Commit{});}}
 {Engine db(path);Select q;q.table="large";q.projection={{"id",false,{},{}}};q.ordered=true;q.order={"v",true,std::vector<float>(dim,0),{}};q.limit=10;auto r=db.execute(q);if(r.rows.size()!=10)throw std::runtime_error("wrong row count");for(int i=0;i<10;++i)if(std::get<int64_t>(r.rows[i][0])!=i*100)throw std::runtime_error("wrong exact tie order");}
 {Engine db(path);auto statement=parse_sql("SELECT * FROM large ORDER BY id;");size_t seen=0;db.query(std::get<Select>(statement),[](const std::vector<std::string>& names){if(names.size()!=2)throw std::runtime_error("wrong stream columns");},[&](const Row& row){if(std::get<int64_t>(row[0])!=int64_t(seen)||std::get<std::vector<float>>(row[1]).size()!=dim||std::get<std::vector<float>>(row[1])[0]!=float(seen%100))throw std::runtime_error("wrong streamed row");++seen;});if(seen!=count)throw std::runtime_error("stream omitted rows");}
 uint64_t bytes=0;for(auto& e:std::filesystem::recursive_directory_iterator(path))if(e.is_regular_file())bytes+=e.file_size();
 if(bytes<128ull*1024*1024)throw std::runtime_error("dataset did not exceed memory limit");
 std::cout<<"resource PASS rows="<<count<<" dimension="<<dim<<" data_file_bytes="<<bytes<<'\n';return 0;
 }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}}
