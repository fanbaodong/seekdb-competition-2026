// Supplemental local benchmark, not the frozen competition driver or scoring formula.
#include "db.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <iomanip>
#include <iostream>
#include <random>
#include <sstream>
#include <sys/resource.h>
#include <unistd.h>
using namespace mvdb;
using Clock=std::chrono::steady_clock;
static double elapsed(Clock::time_point t){return std::chrono::duration<double>(Clock::now()-t).count();}
static std::string vecsql(const std::vector<float>& v){std::ostringstream s;s<<"'["<<std::setprecision(9);for(size_t i=0;i<v.size();++i){if(i)s<<',';s<<v[i];}s<<"]'";return s.str();}
static std::vector<float> makevec(std::mt19937& gen,size_t dim){std::vector<float> v(dim);for(auto& x:v)x=float(gen()>>8)/float(1<<24);return v;}
int main(int argc,char** argv){try{
 std::string root="/data/benchmark";size_t n=10000,d=128,nq=1000;unsigned seed=6109;
 for(int i=1;i<argc;++i){std::string a=argv[i];if(i+1>=argc)throw std::runtime_error("missing argument");if(a=="--data-root")root=argv[++i];else if(a=="--rows")n=std::stoull(argv[++i]);else if(a=="--queries")nq=std::stoull(argv[++i]);else if(a=="--seed")seed=std::stoul(argv[++i]);else throw std::runtime_error("unknown argument");}
 std::filesystem::create_directories(root);root+="/run-"+std::to_string(getpid())+"-"+std::to_string(seed);
 if(std::filesystem::exists(root))throw std::runtime_error("benchmark directory exists");
 std::mt19937 gen(seed);std::vector<std::vector<float>> vectors;vectors.reserve(n);for(size_t i=0;i<n;++i)vectors.push_back(makevec(gen,d));
 std::vector<std::string> inserts;for(size_t i=0;i<n;i+=100){std::ostringstream s;s<<"INSERT INTO items VALUES ";for(size_t j=i;j<std::min(n,i+100);++j){if(j>i)s<<',';s<<'('<<j<<','<<j%10<<",'row"<<j<<"',"<<vecsql(vectors[j])<<')';}s<<';';inserts.push_back(s.str());}
 struct Q{std::vector<float> v;int group;std::string sql;std::vector<std::pair<double,int64_t>> truth;};std::vector<Q> queries;
 for(size_t qi=0;qi<nq;++qi){Q q;q.v=makevec(gen,d);q.group=qi%2?int((qi/2)%10):-1;auto lit=vecsql(q.v);q.sql="SELECT id, L2_DISTANCE(v,"+lit+") AS distance FROM items"+(q.group<0?std::string():" WHERE bucket = "+std::to_string(q.group))+" ORDER BY distance LIMIT 10;";queries.push_back(std::move(q));}
 double write_s=0,query_s=0,restart_s=0;uint64_t checksum=0;std::vector<Result> results;results.reserve(nq);
 {Engine db(root);db.execute(parse_sql("CREATE TABLE items (id BIGINT PRIMARY KEY, bucket BIGINT, label VARCHAR(32), v VECTOR(128));"));
 auto t=Clock::now();for(auto& sql:inserts){db.execute(Begin{});db.execute(parse_sql(sql));db.execute(Commit{});}write_s=elapsed(t);
 db.execute(parse_sql("CREATE VECTOR INDEX items_v ON items(v);"));
 for(size_t i=0;i<std::min(size_t(10),nq);++i)db.execute(parse_sql(queries[i].sql));
 t=Clock::now();for(auto& q:queries){auto r=db.execute(parse_sql(q.sql));std::ostringstream output;output<<std::setprecision(17);for(auto& row:r.rows){output<<std::get<int64_t>(row[0])<<'\t'<<std::get<double>(row[1])<<'\n';}checksum+=output.str().size();results.push_back(std::move(r));}query_s=elapsed(t);}
 auto t=Clock::now();{Engine reopened(root);restart_s=elapsed(t);auto all=reopened.execute(parse_sql("SELECT id, bucket, label, v FROM items ORDER BY id;"));if(all.rows.size()!=n)throw std::runtime_error("restart row count mismatch");for(size_t i=0;i<n;++i){auto& row=all.rows[i];if(std::get<int64_t>(row[0])!=int64_t(i)||std::get<int64_t>(row[1])!=int64_t(i%10)||std::get<std::string>(row[2])!="row"+std::to_string(i)||std::get<std::vector<float>>(row[3])!=vectors[i])throw std::runtime_error("restart value mismatch");}}
 // Independent full-sort oracle, outside measured query time.
 double recalls[2]={0,0};size_t counts[2]={0,0};t=Clock::now();
 for(size_t qi=0;qi<nq;++qi){auto& q=queries[qi];for(size_t i=0;i<n;++i){if(q.group>=0&&int(i%10)!=q.group)continue;double dist=0;for(size_t j=0;j<d;++j){double delta=double(vectors[i][j])-double(q.v[j]);dist+=delta*delta;}q.truth.emplace_back(std::sqrt(dist),i);}std::sort(q.truth.begin(),q.truth.end());q.truth.resize(std::min(size_t(10),q.truth.size()));auto& r=results[qi];if(r.rows.size()!=q.truth.size())throw std::runtime_error("topk count mismatch");size_t matched=0;std::vector<int64_t> seen;for(auto& row:r.rows){int64_t id=std::get<int64_t>(row[0]);double distance=std::get<double>(row[1]);if(id<0||size_t(id)>=n||(q.group>=0&&id%10!=q.group)||std::find(seen.begin(),seen.end(),id)!=seen.end())throw std::runtime_error("invalid ID/filter/duplicate");seen.push_back(id);for(auto& pair:q.truth)if(pair.second==id){if(std::abs(pair.first-distance)>1e-6*std::max(1.0,pair.first))throw std::runtime_error("distance mismatch");++matched;} }for(size_t i=0;i<q.truth.size();++i)if(std::get<int64_t>(r.rows[i][0])!=q.truth[i].second)throw std::runtime_error("exact topk differs from oracle");if(!q.truth.empty()){int g=q.group>=0;recalls[g]+=double(matched)/q.truth.size();++counts[g];}}
 double oracle_s=elapsed(t);uint64_t bytes=0;for(auto& e:std::filesystem::recursive_directory_iterator(root))if(e.is_regular_file())bytes+=e.file_size();struct rusage usage{};getrusage(RUSAGE_SELF,&usage);
 std::cout<<std::setprecision(9)<<"{\"kind\":\"local_core_not_official\",\"seed\":"<<seed<<",\"rows\":"<<n<<",\"dimensions\":"<<d<<",\"queries\":"<<nq<<",\"write_seconds\":"<<write_s<<",\"query_seconds\":"<<query_s<<",\"restart_seconds\":"<<restart_s<<",\"oracle_seconds\":"<<oracle_s<<",\"recall_unfiltered\":"<<(counts[0]?recalls[0]/counts[0]:1)<<",\"recall_filtered\":"<<(counts[1]?recalls[1]/counts[1]:1)<<",\"data_file_bytes\":"<<bytes<<",\"harness_peak_rss_kib\":"<<usage.ru_maxrss<<",\"output_bytes\":"<<checksum<<"}\n";return 0;
 }catch(const std::exception& e){std::cerr<<"benchmark failed: "<<e.what()<<'\n';return 1;}}
