// Local supplemental tests. These are not the unpublished official MySQL cases.
#include "db.hpp"
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <csignal>
#include <filesystem>
#include <functional>
#include <iostream>
#include <limits>
#include <map>
#include <poll.h>
#include <random>
#include <set>
#include <sstream>
#include <string>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

namespace fs = std::filesystem;
using namespace mvdb;
namespace {
size_t assertions = 0;
void check(bool condition, const std::string& message) {
  ++assertions;
  if (!condition) throw std::runtime_error(message);
}
template<class F> void rejected(F&& f, const std::string& message) {
  bool threw = false;
  try { f(); } catch (const Error&) { threw = true; }
  check(threw, message);
}
Result sql(Engine& e, const std::string& statement) { return e.execute(parse_sql(statement)); }
int64_t integer(const Value& v) {
  check(std::holds_alternative<int64_t>(v), "expected BIGINT result");
  return std::get<int64_t>(v);
}
double number(const Value& v) {
  if (auto p = std::get_if<double>(&v)) return *p;
  if (auto p = std::get_if<int64_t>(&v)) return static_cast<double>(*p);
  throw std::runtime_error("expected numeric result");
}
std::vector<int64_t> ids(const Result& r) {
  std::vector<int64_t> out;
  for (const auto& row : r.rows) { check(!row.empty(), "nonempty row"); out.push_back(integer(row[0])); }
  return out;
}
void equal_ids(const Result& r, std::initializer_list<int64_t> expected, const std::string& message) {
  check(ids(r) == std::vector<int64_t>(expected), message);
}
void near(double actual, double expected, const std::string& message) {
  check(std::isfinite(actual) && std::abs(actual-expected) <= 1e-6 * std::max(1.0, std::abs(expected)), message);
}
void basic_sql(const fs::path& path) {
  Engine e(path.string());
  sql(e,"CREATE TABLE docs (id BIGINT PRIMARY KEY, category BIGINT, title VARCHAR(12), embedding VECTOR(2));");
  sql(e,"INSERT INTO docs VALUES (3,2,'three','[3,4]'),(1,1,'one','[0,0]'),(2,1,'two','[1,0]');");
  equal_ids(sql(e,"SELECT id FROM docs ORDER BY id;"),{1,2,3},"insert/read ordering");
  auto all=sql(e,"SELECT * FROM docs WHERE id=2;");
  check(all.rows.size()==1 && all.rows[0].size()==4,"SELECT * projection shape");
  check(integer(all.rows[0][1])==1 && std::get<std::string>(all.rows[0][2])=="two","SELECT * values");
  check(std::get<std::vector<float>>(all.rows[0][3])==std::vector<float>({1,0}),"SELECT * vector");
  equal_ids(sql(e,"SELECT id FROM docs WHERE id>=1 AND id<3 ORDER BY id DESC LIMIT 1;"),{2},"AND/descending/limit");
  equal_ids(sql(e,"SELECT id FROM docs WHERE id>1 AND id<=3 ORDER BY id;"),{2,3},"comparison boundaries");
  equal_ids(sql(e,"SELECT id FROM docs ORDER BY category DESC;"),{3,1,2},"ordinary descending ties use ascending PK");
  check(sql(e,"SELECT id FROM docs LIMIT 0;").rows.empty(),"LIMIT 0");
  sql(e,"UPDATE docs SET title='changed', category=4 WHERE id>=2;");
  equal_ids(sql(e,"SELECT id FROM docs WHERE category=4 ORDER BY id;"),{2,3},"conditional update");
  sql(e,"DELETE FROM docs WHERE category=4 AND id<3;");
  equal_ids(sql(e,"SELECT id FROM docs ORDER BY id;"),{1,3},"conditional delete");
  sql(e,"INSERT INTO docs (title,embedding,category,id) VALUES ('again','[2,3]',5,2);");
  equal_ids(sql(e,"SELECT id FROM docs ORDER BY id;"),{1,2,3},"insert reordered columns");
  rejected([&]{sql(e,"INSERT INTO docs VALUES (4,4,'ok','[0,0]'),(1,1,'duplicate','[0,0]');");},"duplicate existing PK rejected");
  equal_ids(sql(e,"SELECT id FROM docs WHERE id=4;"),{},"failed multi-insert leaves no first row");
  rejected([&]{sql(e,"INSERT INTO docs VALUES (5,4,'ok','[0,0]'),(5,1,'duplicate','[0,0]');");},"duplicate in same statement rejected");
  equal_ids(sql(e,"SELECT id FROM docs WHERE id=5;"),{},"batch internal duplicate atomic");
  rejected([&]{sql(e,"UPDATE docs SET id=99 WHERE id=1;");},"PK update rejected");
  rejected([&]{sql(e,"UPDATE docs SET title='bad', missing=3 WHERE id>=1;");},"unknown assignment rejected");
  check(std::get<std::string>(sql(e,"SELECT title FROM docs WHERE id=1;").rows[0][0])=="one","failed update leaves values intact");
  rejected([&]{sql(e,"SELECT missing FROM docs;");},"unknown projection rejected");
  rejected([&]{sql(e,"SELECT id FROM docs WHERE missing=1;");},"unknown filter rejected");
  rejected([&]{sql(e,"SELECT id FROM docs ORDER BY missing;");},"unknown order rejected");
}

void unicode_and_numbers(const fs::path& path) {
  Engine e(path.string());
  sql(e,"CREATE TABLE u (id BIGINT PRIMARY KEY, text VARCHAR(2), v VECTOR(2));");
  sql(e,u8"INSERT INTO u VALUES (1,'中文','[0,0]'),(2,'😀a','[0,0]'),(3,'é','[0,0]'),(4,'a','[0,0]');");
  rejected([&]{sql(e,u8"INSERT INTO u VALUES (5,'三个字','[0,0]');");},"Unicode length is codepoints");
  rejected([&]{sql(e,u8"UPDATE u SET text='😀ab' WHERE id=2;");},"Unicode update length rejected");
  equal_ids(sql(e,"SELECT id FROM u ORDER BY text;"),{4,3,1,2},"Unicode codepoint collation");
  sql(e,"INSERT INTO u VALUES (-9223372036854775808,'lo','[0,0]'),(9223372036854775807,'hi','[0,0]');");
  equal_ids(sql(e,"SELECT id FROM u WHERE id<0;"),{std::numeric_limits<int64_t>::min()},"int64 minimum exact");
  equal_ids(sql(e,"SELECT id FROM u WHERE id>9223372036854775806;"),{std::numeric_limits<int64_t>::max()},"int64 maximum filter exact");
  rejected([&]{sql(e,"INSERT INTO u VALUES (9223372036854775808,'xx','[0,0]');");},"int64 overflow rejected");
  rejected([&]{sql(e,"INSERT INTO u VALUES (-9223372036854775809,'xx','[0,0]');");},"int64 underflow rejected");
  for (const std::string vec : {"[1]","[1,2,3]","[NaN,0]","[Infinity,0]","[1e100,0]"}) {
    rejected([&]{sql(e,"INSERT INTO u VALUES (9,'xx','"+vec+"');");},"invalid vector rejected: "+vec);
    check(sql(e,"SELECT id FROM u WHERE id=9;").rows.empty(),"invalid vector has no mutation");
  }
  Insert ins; ins.table="u"; ins.rows={Row{int64_t(9),std::string("xx"),std::vector<float>{std::numeric_limits<float>::quiet_NaN(),0}}};
  rejected([&]{e.execute(ins);},"typed API also rejects NaN");
  ins.rows[0][2]=std::vector<float>{std::numeric_limits<float>::infinity(),0};
  rejected([&]{e.execute(ins);},"typed API also rejects infinity");
  sql(e,"CREATE TABLE floats (id BIGINT PRIMARY KEY, v VECTOR(2));");
  sql(e,"INSERT INTO floats VALUES (1,'[16777217,0]'),(2,'[1e20,-1e20]');");
  auto d=sql(e,"SELECT L2_DISTANCE(v,'[16777216,0]') FROM floats WHERE id=1;");
  near(number(d.rows[0][0]),0,"distance uses stored float32 rounding");
  d=sql(e,"SELECT L2_DISTANCE(v,'[0,0]') FROM floats WHERE id=2;");
  near(number(d.rows[0][0]),std::sqrt(2.0)*static_cast<double>(1e20f),"large finite float32 has finite double distance");
}

void vectors(const fs::path& path) {
  Engine e(path.string());
  sql(e,"CREATE TABLE points (id BIGINT PRIMARY KEY, group_id BIGINT, v VECTOR(2));");
  sql(e,"INSERT INTO points VALUES (4,1,'[1,0]'),(2,1,'[-1,0]'),(3,2,'[0,0]'),(7,1,'[3,4]');");
  auto r=sql(e,"SELECT id,L2_DISTANCE(v,'[0,0]') AS d FROM points ORDER BY d LIMIT 3;");
  equal_ids(r,{3,2,4},"exact TopK distance and PK tie");
  near(number(r.rows[1][1]),1,"L2 is euclidean");
  r=sql(e,"SELECT id,L2_DISTANCE(v,'[0,0]') FROM points WHERE group_id=1 ORDER BY L2_DISTANCE(v,'[0,0]') LIMIT 9;");
  equal_ids(r,{2,4,7},"filter before TopK and fewer-than-K results");
  near(number(r.rows[2][1]),5,"3-4 vector distance is 5");
  equal_ids(sql(e,"SELECT id FROM points WHERE group_id=1 ORDER BY L2_DISTANCE(v,'[0,0]') LIMIT 1;"),{2},"filtered Top1 not global Top1 then filter");
  equal_ids(sql(e,"SELECT id FROM points WHERE group_id=9 ORDER BY L2_DISTANCE(v,'[0,0]') LIMIT 10;"),{},"empty filtered TopK");
  sql(e,"CREATE VECTOR INDEX p_idx ON points(v);");
  sql(e,"INSERT INTO points VALUES (8,1,'[0,0]');");
  sql(e,"UPDATE points SET v='[9,9]' WHERE id=2;");
  sql(e,"DELETE FROM points WHERE id=4;");
  equal_ids(sql(e,"SELECT id FROM points WHERE group_id=1 ORDER BY L2_DISTANCE(v,'[0,0]') LIMIT 3;"),{8,7,2},"index maintenance after insert/update/delete");
  rejected([&]{sql(e,"SELECT id FROM points ORDER BY L2_DISTANCE(v,'[0]') LIMIT 2;");},"query vector dimension rejected");
}

void transactions(const fs::path& path) {
  {
    Engine e(path.string());
    sql(e,"CREATE TABLE t (id BIGINT PRIMARY KEY, tag VARCHAR(8), v VECTOR(2));");
    sql(e,"INSERT INTO t VALUES (1,'base','[1,0]'),(2,'base','[2,0]');");
    sql(e,"CREATE VECTOR INDEX tx_idx ON t(v);");
    sql(e,"BEGIN;");
    sql(e,"UPDATE t SET tag='tx',v='[8,0]' WHERE id=1;");
    sql(e,"DELETE FROM t WHERE id=2;");
    sql(e,"INSERT INTO t VALUES (3,'new','[0,0]');");
    equal_ids(sql(e,"SELECT id FROM t ORDER BY L2_DISTANCE(v,'[0,0]') LIMIT 2;"),{3,1},"transaction vector reads own writes");
    rejected([&]{sql(e,"INSERT INTO t VALUES (4,'ok','[0,0]'),(3,'dup','[0,0]');");},"failed statement inside transaction");
    equal_ids(sql(e,"SELECT id FROM t ORDER BY id;"),{1,3},"failure leaves prior transaction changes intact");
    sql(e,"ROLLBACK;");
    equal_ids(sql(e,"SELECT id FROM t ORDER BY L2_DISTANCE(v,'[0,0]') LIMIT 2;"),{1,2},"rollback restores vector view");
    check(std::get<std::string>(sql(e,"SELECT tag FROM t WHERE id=1;").rows[0][0])=="base","rollback restores scalar value");
    sql(e,"BEGIN;");
    sql(e,"INSERT INTO t VALUES (3,'commit','[3,0]');");
    rejected([&]{sql(e,"INSERT INTO t VALUES (4,'ok','[0,0]'),(1,'dup','[0,0]');");},"second tx failed statement");
    sql(e,"UPDATE t SET tag='changed' WHERE id=2;");
    sql(e,"COMMIT;");
    sql(e,"BEGIN;");
    sql(e,"DELETE FROM t WHERE id>=1;");
    // Normal destruction must not commit this transaction.
  }
  {
    Engine e(path.string());
    equal_ids(sql(e,"SELECT id FROM t ORDER BY id;"),{1,2,3},"committed state survives, destructor rolls back open tx");
    check(std::get<std::string>(sql(e,"SELECT tag FROM t WHERE id=2;").rows[0][0])=="changed","commit after failed statement durable");
    sql(e,"BEGIN;"); sql(e,"DELETE FROM t WHERE id=1;"); sql(e,"INSERT INTO t VALUES (1,'replace','[9,0]');"); sql(e,"ROLLBACK;");
    check(std::get<std::string>(sql(e,"SELECT tag FROM t WHERE id=1;").rows[0][0])=="base","delete/reinsert rollback");
  }
}

void schema_and_parser(const fs::path& path) {
  Engine e(path.string());
  sql(e,"CREATE TABLE `quoted` (`id` BIGINT, `name` VARCHAR(16), PRIMARY KEY (`id`));");
  sql(e,"INSERT INTO `quoted` (`id`,`name`) VALUES (1,'it''s SQL');");
  check(std::get<std::string>(sql(e,"SELECT `name` FROM `quoted` WHERE `id`=1;").rows[0][0])=="it's SQL","escaped SQL string and identifier");
  const std::vector<std::string> invalid={
    "CREATE TABLE no_pk (a BIGINT);", "CREATE TABLE bad_pk (a VARCHAR(4) PRIMARY KEY);",
    "CREATE TABLE two_vec (id BIGINT PRIMARY KEY, a VECTOR(2), b VECTOR(3));",
    "CREATE TABLE dup (id BIGINT PRIMARY KEY,id BIGINT);",
    "CREATE TABLE bad_dim (id BIGINT PRIMARY KEY,v VECTOR(0));",
    "INSERT INTO quoted VALUES (2,'x') trailing;",
    "SELECT id FROM quoted; DELETE FROM quoted;",
    "SELECT id FROM quoted WHERE id=1 OR id=2;",
    "SELECT COUNT(*) FROM quoted;", "SELECT q.id FROM quoted q JOIN quoted x ON q.id=x.id;",
    "ALTER TABLE quoted ADD x BIGINT;", "SELECT id FROM quoted LIMIT -1;",
    "INSERT INTO quoted VALUES (2,NULL);", "SELECT id FROM quoted WHERE name IS NULL;"
  };
  for (const auto& s : invalid) rejected([&]{sql(e,s);},"unsupported/invalid SQL rejected: "+s);
  equal_ids(sql(e,"SELECT id FROM quoted ORDER BY id;"),{1},"invalid statements have no side effects");
}

void randomized_exact(const fs::path& path) {
  Engine e(path.string());
  sql(e,"CREATE TABLE random_vectors (id BIGINT PRIMARY KEY, category BIGINT, v VECTOR(7));");
  std::mt19937 gen(194875);
  std::uniform_real_distribution<float> dist(-5,5);
  std::vector<std::vector<float>> stored(193,std::vector<float>(7));
  Insert ins; ins.table="random_vectors";
  for(size_t i=0;i<stored.size();++i) {
    for(float& x:stored[i]) x=dist(gen);
    ins.rows.push_back(Row{int64_t(i+1),int64_t(i%5),stored[i]});
  }
  e.execute(ins);
  for(size_t q=0;q<40;++q) {
    std::vector<float> query(7); for(float& x:query)x=dist(gen);
    Select s; s.table="random_vectors"; s.projection={Expr{"id",false,{},""},Expr{"v",true,query,"distance"}};
    s.ordered=true; s.order=Expr{"v",true,query,""}; s.limit=q%4==0?300:(q%13);
    bool filtered=q%2; if(filtered)s.where={Predicate{"category","=",int64_t(q%5)}};
    std::vector<std::pair<double,int64_t>> truth;
    for(size_t i=0;i<stored.size();++i) {
      if(filtered && i%5!=q%5)continue;
      double squared=0; for(size_t j=0;j<7;++j){double delta=double(stored[i][j])-query[j];squared+=delta*delta;}
      truth.emplace_back(std::sqrt(squared),i+1);
    }
    std::sort(truth.begin(),truth.end()); if(truth.size()>s.limit)truth.resize(s.limit);
    auto got=e.execute(s); check(got.rows.size()==truth.size(),"random TopK count");
    std::set<int64_t> unique;
    for(size_t i=0;i<truth.size();++i) {
      check(integer(got.rows[i][0])==truth[i].second,"random exact TopK ID");
      check(unique.insert(integer(got.rows[i][0])).second,"TopK no duplicate");
      near(number(got.rows[i][1]),truth[i].first,"random TopK distance");
    }
  }
}

void randomized_mutations(const fs::path& path) {
  struct Item { int64_t category; std::vector<float> v; };
  std::map<int64_t,Item> model;
  std::mt19937 gen(387912);
  auto verify=[&](Engine& e,const std::map<int64_t,Item>& expected) {
    auto all=sql(e,"SELECT id,category,v FROM changing ORDER BY id;");
    check(all.rows.size()==expected.size(),"random mutation visible record count");
    size_t i=0;
    for(const auto& item:expected) {
      check(integer(all.rows[i][0])==item.first,"random mutation PK");
      check(integer(all.rows[i][1])==item.second.category,"random mutation scalar value");
      check(std::get<std::vector<float>>(all.rows[i][2])==item.second.v,"random mutation vector value");
      ++i;
    }
    auto top=sql(e,"SELECT id,L2_DISTANCE(v,'[0,0]') FROM changing WHERE category=1 ORDER BY L2_DISTANCE(v,'[0,0]') LIMIT 7;");
    std::vector<std::pair<double,int64_t>> truth;
    for(const auto& item:expected)if(item.second.category==1) {
      double a=item.second.v[0],b=item.second.v[1];truth.emplace_back(std::sqrt(a*a+b*b),item.first);
    }
    std::sort(truth.begin(),truth.end());if(truth.size()>7)truth.resize(7);
    check(top.rows.size()==truth.size(),"random mutation filtered TopK size");
    for(size_t j=0;j<truth.size();++j) {
      check(integer(top.rows[j][0])==truth[j].second,"random mutation filtered TopK ID");
      near(number(top.rows[j][1]),truth[j].first,"random mutation distance");
    }
  };
  {
    Engine e(path.string());
    sql(e,"CREATE TABLE changing (id BIGINT PRIMARY KEY, category BIGINT, v VECTOR(2));");
    sql(e,"CREATE VECTOR INDEX changing_idx ON changing(v);");
    for(int round=0;round<40;++round) {
      auto tentative=model;sql(e,"BEGIN;");
      for(int step=0;step<5;++step) {
        int64_t id=1+gen()%30;
        if(gen()%4==0) {
          Delete del;del.table="changing";del.where={{"id","=",id}};e.execute(del);tentative.erase(id);
        } else {
          Item item{static_cast<int64_t>(gen()%3),{static_cast<float>(int(gen()%21)-10),static_cast<float>(int(gen()%21)-10)}};
          if(tentative.count(id)) {
            Update update;update.table="changing";update.where={{"id","=",id}};
            update.assignments={{"category",item.category},{"v",item.v}};e.execute(update);
          } else {
            Insert insert;insert.table="changing";insert.rows={{id,item.category,item.v}};e.execute(insert);
          }
          tentative[id]=item;
        }
      }
      verify(e,tentative);
      if(round%3==0) sql(e,"ROLLBACK;");
      else {sql(e,"COMMIT;");model=tentative;}
      verify(e,model);
    }
  }
  Engine e(path.string());verify(e,model);
}

// Child tells the parent that all prior calls returned, then is SIGKILLed.
// There are no inherited open Engine objects across fork.
void killed_after(const fs::path& path, const std::function<void(Engine&)>& actions) {
  int ready[2]; if(pipe(ready)!=0)throw std::runtime_error("pipe failed");
  const pid_t child=fork();
  if(child<0)throw std::runtime_error("fork failed");
  if(child==0) {
    close(ready[0]);
    try { Engine e(path.string()); actions(e); char marker='R'; if(write(ready[1],&marker,1)!=1)_exit(72); for(;;)pause(); }
    catch(const std::exception& ex){std::cerr<<"crash child: "<<ex.what()<<'\n';_exit(71);}
  }
  close(ready[1]); char marker=0; ssize_t n;
  pollfd event{ready[0],POLLIN,0};
  if(poll(&event,1,30000)<=0){kill(child,SIGKILL);waitpid(child,nullptr,0);close(ready[0]);throw std::runtime_error("crash child checkpoint timeout");}
  do { n=read(ready[0],&marker,1); } while(n<0 && errno==EINTR);
  close(ready[0]);
  if(n!=1 || marker!='R'){int status=0;waitpid(child,&status,0);throw std::runtime_error("child did not reach crash checkpoint");}
  kill(child,SIGKILL); int status=0; while(waitpid(child,&status,0)<0 && errno==EINTR){}
  check(WIFSIGNALED(status) && WTERMSIG(status)==SIGKILL,"child actually SIGKILLed");
}
void crash_recovery(const fs::path& path) {
  killed_after(path,[](Engine& e){
    sql(e,"CREATE TABLE durable (id BIGINT PRIMARY KEY, text VARCHAR(20), v VECTOR(2));");
    sql(e,"INSERT INTO durable VALUES (1,'autocommit','[1,0]');");
    sql(e,"BEGIN;");sql(e,"INSERT INTO durable VALUES (2,'committed','[2,0]'),(3,'committed','[3,0]');");sql(e,"COMMIT;");
    sql(e,"BEGIN;");sql(e,"UPDATE durable SET text='uncommitted',v='[9,0]' WHERE id=1;");
    sql(e,"DELETE FROM durable WHERE id=2;");sql(e,"INSERT INTO durable VALUES (4,'uncommitted','[4,0]');");
  });
  {
    Engine e(path.string()); equal_ids(sql(e,"SELECT id FROM durable ORDER BY id;"),{1,2,3},"kill drops uncommitted insert/delete");
    check(std::get<std::string>(sql(e,"SELECT text FROM durable WHERE id=1;").rows[0][0])=="autocommit","kill drops uncommitted update");
    equal_ids(sql(e,"SELECT id FROM durable ORDER BY L2_DISTANCE(v,'[0,0]') LIMIT 3;"),{1,2,3},"recovered vector view");
  }
  // Kill another opened recovery instance without graceful destruction, then
  // recover again. This exercises idempotence after an earlier incomplete tail.
  killed_after(path,[](Engine& e){ equal_ids(sql(e,"SELECT id FROM durable ORDER BY id;"),{1,2,3},"repeat recovery child"); });
  {
    Engine e(path.string()); equal_ids(sql(e,"SELECT id FROM durable ORDER BY id;"),{1,2,3},"repeat recovery idempotent");
    sql(e,"INSERT INTO durable VALUES (4,'after-recovery','[4,0]');");
  }
  Engine e(path.string()); equal_ids(sql(e,"SELECT id FROM durable ORDER BY id;"),{1,2,3,4},"write after recovered tail remains durable");
}

void crash_unconfirmed_request(const fs::path& path) {
  // Timing varies across hosts. These attempts do not claim a deterministic
  // internal WAL fault-injection point, or interruption *during* recovery.
  // A request without an acknowledged response may commit entirely or not at
  // all, while the previously acknowledged prefix must always survive.
  for(useconds_t delay : {100u,10000u,50000u}) {
    fs::path attempt=path/std::to_string(delay);
    {
      Engine e(attempt.string());
      sql(e,"CREATE TABLE request (id BIGINT PRIMARY KEY, text VARCHAR(4096));");
      sql(e,"INSERT INTO request VALUES (0,'confirmed');");
    }
    int ready[2];if(pipe(ready)!=0)throw std::runtime_error("pipe failed");
    pid_t child=fork();if(child<0)throw std::runtime_error("fork failed");
    if(child==0) {
      close(ready[0]);
      try {
        Engine e(attempt.string());
        Insert insert;insert.table="request";insert.rows.reserve(8192);
        for(int64_t i=1;i<=8192;++i)insert.rows.push_back(Row{i,std::string(4096,'a')});
        char marker='R';if(write(ready[1],&marker,1)!=1)_exit(72);
        e.execute(insert);
        for(;;)pause();
      } catch(const std::exception& ex){std::cerr<<"request child: "<<ex.what()<<'\n';_exit(71);}
    }
    close(ready[1]);pollfd event{ready[0],POLLIN,0};char marker=0;
    if(poll(&event,1,30000)<=0 || read(ready[0],&marker,1)!=1 || marker!='R') {
      kill(child,SIGKILL);waitpid(child,nullptr,0);close(ready[0]);throw std::runtime_error("request child setup failed");
    }
    close(ready[0]);usleep(delay);kill(child,SIGKILL);int status=0;
    while(waitpid(child,&status,0)<0 && errno==EINTR){}
    check(WIFSIGNALED(status) && WTERMSIG(status)==SIGKILL,"in-flight request child SIGKILLed");
    Engine e(attempt.string());
    auto result=sql(e,"SELECT id FROM request ORDER BY id;");
    check(result.rows.size()==1 || result.rows.size()==8193,"unconfirmed request entirely absent or present");
    check(integer(result.rows[0][0])==0,"confirmed prefix survives interrupted request");
    for(size_t i=0;i<result.rows.size();++i)check(integer(result.rows[i][0])==static_cast<int64_t>(i),"no gaps in atomic unconfirmed request");
    check(std::get<std::string>(sql(e,"SELECT text FROM request WHERE id=0;").rows[0][0])=="confirmed","confirmed prefix content intact");
  }
}
}

int main(int argc,char** argv) {
  if(argc!=3 || std::string(argv[1])!="--data-root") {
    std::cerr<<"Usage: core_tests --data-root /path/to/test-area\n";
    return 2;
  }
  fs::path root;
  try {
    fs::path base=fs::absolute(argv[2]); fs::create_directories(base);
    auto stamp=std::chrono::steady_clock::now().time_since_epoch().count();
    root=base/("core-tests-"+std::to_string(getpid())+"-"+std::to_string(stamp));
    check(fs::create_directory(root),"create unique test directory");
    size_t failed=0;
    const std::vector<std::pair<std::string,std::function<void(const fs::path&)>>> suites={
      {"basic_sql",basic_sql},{"unicode_and_numbers",unicode_and_numbers},{"vectors",vectors},
      {"transactions",transactions},{"schema_and_parser",schema_and_parser},
      {"randomized_exact",randomized_exact},{"randomized_mutations",randomized_mutations},
      {"crash_recovery",crash_recovery},
      {"crash_unconfirmed_request",crash_unconfirmed_request}
    };
    for(const auto& entry:suites) {
      try {entry.second(root/entry.first);std::cout<<"PASS "<<entry.first<<'\n';}
      catch(const std::exception& ex){++failed;std::cout<<"FAIL "<<entry.first<<": "<<ex.what()<<'\n';}
      std::cout.flush();
    }
    std::cout<<"LOCAL_SUPPLEMENTAL_TESTS suites="<<suites.size()<<" failed="<<failed<<" assertions="<<assertions<<'\n';
    std::cout<<"Test data retained at "<<root.string()<<'\n';
    return failed?1:0;
  } catch(const std::exception& ex) { std::cerr<<"test harness failed: "<<ex.what()<<'\n';return 2; }
}
