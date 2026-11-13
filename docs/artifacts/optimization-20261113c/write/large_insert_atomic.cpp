#include "db.hpp"
#include <filesystem>
#include <cstring>
#include <iostream>
#include <unistd.h>
using namespace mvdb;
static void check(bool ok){if(!ok)throw std::runtime_error("large INSERT atomicity mismatch");}
int main(){try{
 const std::string root="/tmp/mvdb-large-append-"+std::to_string(getpid());
 Insert batch;batch.table="t";
 for(int64_t id=1;id<=5000;++id){std::vector<float> v(128);for(size_t j=0;j<128;++j)v[j]=float(id%17)*.125f-float(j)*.03125f;batch.rows.push_back(Row{id,std::string("row-")+std::to_string(id),v});}
 Insert sentinel;sentinel.table="t";sentinel.rows={Row{int64_t(0),std::string("sentinel"),std::vector<float>(128,0)}};
 {Engine e(root);e.execute(parse_sql("CREATE TABLE t(id BIGINT PRIMARY KEY,s VARCHAR(64),v VECTOR(128))"));e.execute(sentinel);
 e.execute(Begin{});auto prior=sentinel;prior.rows[0][0]=int64_t(-1);e.execute(prior);
 auto failed=batch;failed.rows.push_back(sentinel.rows[0]);bool rejected=false;
 try{e.execute(failed);}catch(const Error& error){rejected=error.code=="DUPLICATE_KEY";}check(rejected);
 check(e.execute(parse_sql("SELECT id FROM t")).rows.size()==2);e.execute(Commit{});
 }
 {Engine e(root);check(e.execute(parse_sql("SELECT id FROM t")).rows.size()==2);e.execute(batch);
 e.execute(Begin{});auto extra=sentinel;extra.rows[0][0]=int64_t(6001);e.execute(extra);e.execute(Rollback{});
 e.execute(parse_sql("CREATE TABLE large(id BIGINT PRIMARY KEY,s VARCHAR(3000000))"));
 Insert huge;huge.table="large";huge.rows={Row{int64_t(1),std::string(2*1024*1024,'X')}};e.execute(huge);
 }
 {Engine e(root);auto all=e.execute(parse_sql("SELECT id,s,v FROM t ORDER BY id"));check(all.rows.size()==5002);
 for(size_t i=0;i<5000;++i){const auto& row=all.rows[i+2];const auto& expected=batch.rows[i];check(row[0]==expected[0]&&row[1]==expected[1]);const auto& a=std::get<std::vector<float>>(row[2]);const auto& b=std::get<std::vector<float>>(expected[2]);check(a.size()==b.size()&&std::memcmp(a.data(),b.data(),a.size()*4)==0);}
 auto huge=e.execute(parse_sql("SELECT s FROM large WHERE id=1"));check(huge.rows.size()==1&&std::get<std::string>(huge.rows[0][0])==std::string(2*1024*1024,'X'));
 }
 std::cout<<"{\"status\":\"pass\",\"multirow_insert\":5000,\"single_frame_payload\":2097152,\"checked\":\"late duplicate rollback, earlier transaction survivor, commit restart full float32 bits, rollback, single oversized frame\"}\n";return 0;
 }catch(const std::exception&e){std::cerr<<e.what()<<'\n';return 1;}}
