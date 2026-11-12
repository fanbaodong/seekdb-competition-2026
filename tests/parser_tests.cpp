// Independent local SQL parser checks; not official contest tests or protocol.
// Compile without -DNDEBUG so assertion-based boundary checks remain enabled.
#include "db.hpp"
#include <cassert>
#include <iostream>
#include <random>
using namespace mvdb;
int main() {
const char* good[]={
"CREATE TABLE t(id BIGINT PRIMARY KEY, s VARCHAR(8), v VECTOR(2))",
"CREATE TABLE t(id BIGINT NOT NULL, v VECTOR(2), PRIMARY KEY(id))",
"CREATE TABLE t (`ID` BIGINT PRIMARY KEY)",
"INSERT INTO t VALUES(-9223372036854775808,'中文',[1,-2e-3]),(9223372036854775807,'O''Brien',[.1,2.])",
"INSERT INTO t(v,id,s) VALUES('[1,2]',+1,'abc')",
"SELECT * FROM t",
"SELECT id, L2_DISTANCE(v, '[1e0,2]') AS distance FROM t WHERE (s='abc' AND id>=1) AND (id<=10) ORDER BY distance DESC LIMIT 10; --ok",
"SELECT id x FROM t ORDER BY x ASC LIMIT 0",
"SELECT id FROM t ORDER BY L2_DISTANCE(v, [0,0]) LIMIT 10",
"UPDATE t SET s='a',v=[-1,2] WHERE id=1", "DELETE FROM t WHERE id<1",
"CREATE VECTOR INDEX vi ON t(v)", "BEGIN", "BEGIN TRANSACTION", "START TRANSACTION", "COMMIT", "ROLLBACK WORK",
"/*before*/ SELECT * FROM t /*after*/;"
};
for(auto s:good) try { parse_sql(s); } catch (const std::exception&e) { std::cerr<<"GOOD rejected: "<<s<<" "<<e.what()<<"\n"; return 1; }
const char* bad[]={
"", "SELECT", "SELECT * FROM t garbage", "SELECT * FROM t; DELETE FROM t",
"SELECT * FROM t LIMIT -1", "SELECT * FROM t LIMIT 1.5", "SELECT * FROM t LIMIT 18446744073709551616",
"SELECT * FROM t WHERE id!=1", "SELECT * FROM t WHERE id<>1", "SELECT * FROM t WHERE id=1 OR id=2",
"SELECT * FROM t ORDER BY id, s", "SELECT SUM(id) FROM t", "SELECT * FROM t JOIN x",
"INSERT INTO t VALUES(9223372036854775808)", "INSERT INTO t VALUES(-9223372036854775809)",
"INSERT INTO t VALUES([NaN])", "INSERT INTO t VALUES([Infinity])", "INSERT INTO t VALUES([1e39])",
"INSERT INTO t VALUES([1e999])", "INSERT INTO t VALUES([1e])", "INSERT INTO t VALUES([1,])",
"INSERT INTO t VALUES(NULL)", "INSERT INTO t VALUES('unterminated)",
"INSERT INTO t(a,a) VALUES(1,2)", "UPDATE t SET x=1,x=2", "DELETE FROM t LIMIT 1",
"CREATE TABLE t(id BIGINT)", "CREATE TABLE t(id VARCHAR(5) PRIMARY KEY)",
"CREATE TABLE t(id BIGINT PRIMARY KEY,a VECTOR(1),b VECTOR(1))",
"CREATE TABLE t(id BIGINT PRIMARY KEY,id BIGINT)", "CREATE TABLE t(id BIGINT PRIMARY KEY,s VARCHAR(0))",
"CREATE TABLE t(id BIGINT PRIMARY KEY, PRIMARY KEY(id))", "CREATE TABLE t(id BIGINT,PRIMARY KEY(other))",
"BEGIN;COMMIT", "ROLLBACK TO SAVEPOINT a", "SELECT * FROM t /*oops"
};
for(auto s:bad) { try { parse_sql(s); std::cerr<<"BAD accepted: "<<s<<"\n"; return 1; } catch (const Error&) {} }
auto ins=std::get<Insert>(parse_sql(good[3]));
assert(std::get<int64_t>(ins.rows[0][0])==INT64_MIN);
assert(std::get<int64_t>(ins.rows[1][0])==INT64_MAX);
assert(std::get<std::string>(ins.rows[1][1])=="O'Brien");
auto sel=std::get<Select>(parse_sql(good[6])); assert(sel.order.distance&&sel.descending&&sel.limit==10&&sel.where.size()==3);
std::string escaped="INSERT INTO t VALUES ('";
for(int i=0;i<20000;++i)escaped+="\\n";
escaped+="');";
auto long_string=std::get<Insert>(parse_sql(escaped));
assert(std::get<std::string>(long_string.rows[0][0])==std::string(20000,'\n'));
auto doubled=std::get<Insert>(parse_sql("INSERT INTO t VALUES ('a''b\\\\c','');"));
assert(std::get<std::string>(doubled.rows[0][0])=="a'b\\c");
assert(std::get<std::string>(doubled.rows[0][1]).empty());
auto tiny=std::get<Select>(parse_sql("SELECT L2_DISTANCE(v,'[1e-1000,-1e-1000,1e-45,+1.]') FROM t;"));
assert(tiny.projection[0].query[0]==0 && tiny.projection[0].query[1]==0);
assert(tiny.projection[0].query[2]>0 && tiny.projection[0].query[3]==1);
std::string deep="SELECT * FROM t WHERE "+std::string(1000,'(')+"id=1"+std::string(1000,')');
try { parse_sql(deep); assert(false); } catch(const Error&) {}
std::mt19937 rng(71); const char alphabet[]="SELECT insert0.1()[];'`\"-+/*abc=,\n";
for(int i=0;i<10000;i++) { std::string sql; for(unsigned n=rng()%300;n;n--) sql+=alphabet[rng()%(sizeof(alphabet)-1)]; try{parse_sql(sql);}catch(const Error&){} }
std::cout<<"parser smoke: 18 valid + 36 invalid + boundary assertions + 10000 fuzz inputs passed\n";
}
