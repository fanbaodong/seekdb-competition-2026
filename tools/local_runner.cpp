// Development transport only. Replace the adapter when the official protocol is published.
#include "db.hpp"
#include <iostream>
#include <iomanip>
#include <sstream>
#include <cmath>
static std::string quote(const std::string& s) {
 std::ostringstream o; o << '"';
 for(unsigned char c:s) { if(c=='"'||c=='\\') o << '\\' << c;
 else if(c<32) o << "\\u" << std::hex << std::setw(4) << std::setfill('0') << int(c) << std::dec;
 else o << c; } o << '"'; return o.str();
}
static void value(const mvdb::Value& v) {
 if(auto x=std::get_if<int64_t>(&v)) std::cout << *x;
 else if(auto x=std::get_if<std::string>(&v)) std::cout << quote(*x);
 else if(auto x=std::get_if<double>(&v)) std::cout << std::setprecision(17) << *x;
 else { std::cout << '['; bool first=true; for(float x:std::get<std::vector<float>>(v)) {if(!first) std::cout<<','; first=false; std::cout<<std::setprecision(9)<<x;} std::cout<<']'; }
}
int main(int argc,char** argv) {
 std::string path="/data"; bool local=false;
 for(int i=1;i<argc;++i) { std::string a=argv[i]; if(a=="--local-protocol") local=true;
 else if(a=="--data"&&i+1<argc) path=argv[++i];
 else { std::cerr<<"Usage: minivectordb --local-protocol [--data /data]\nDevelopment-only: one SQL statement per line; JSON result per line; EOF exits. Official protocol pending.\n";return a=="--help"?0:2; } }
 if(!local) {std::cerr<<"Official protocol not available: explicitly pass --local-protocol for local development.\n";return 2;}
 try { mvdb::Engine db(path); std::string sql;
 while(std::getline(std::cin,sql)) { if(sql.empty())continue;
 try {auto statement=mvdb::parse_sql(sql);
 if(auto query=std::get_if<mvdb::Select>(&statement)) {
 bool first=true;
 db.query(*query,[&](const std::vector<std::string>& columns){std::cout<<"{\"ok\":true,\"affected\":0,\"columns\":[";for(size_t i=0;i<columns.size();++i){if(i)std::cout<<',';std::cout<<quote(columns[i]);}std::cout<<"],\"rows\":[";},[&](const mvdb::Row& row){if(!first)std::cout<<',';first=false;std::cout<<'[';for(size_t i=0;i<row.size();++i){if(i)std::cout<<',';value(row[i]);}std::cout<<']';});
 std::cout<<"]}\n";
 } else {auto r=db.execute(statement); std::cout<<"{\"ok\":true,\"affected\":"<<r.affected<<",\"columns\":[";
 for(size_t i=0;i<r.columns.size();++i){if(i)std::cout<<',';std::cout<<quote(r.columns[i]);} std::cout<<"],\"rows\":[";
 for(size_t i=0;i<r.rows.size();++i){if(i)std::cout<<',';std::cout<<'[';for(size_t j=0;j<r.rows[i].size();++j){if(j)std::cout<<',';value(r.rows[i][j]);}std::cout<<']';}std::cout<<"]}\n";}
 } catch(const mvdb::Error& e){std::cout<<"{\"ok\":false,\"code\":"<<quote(e.code)<<",\"message\":"<<quote(e.what())<<"}\n";}
 std::cout.flush(); }
 } catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;} return 0;
}
