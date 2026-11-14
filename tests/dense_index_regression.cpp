#include "dense_index.hpp"
#include <iostream>
#include <random>
#include <stdexcept>
struct Ref{uint64_t row=0,vector=0;};
size_t checks=0;
void check(bool ok){++checks;if(!ok)throw std::runtime_error("index regression failure");}
void verify(const DenseIndex<Ref>& index,const std::map<int64_t,Ref>& oracle){
 check(index.size()==oracle.size());auto j=index.begin();for(const auto& v:oracle){check(j!=index.end());check(j->first==v.first&&j->second.row==v.second.row&&j->second.vector==v.second.vector);++j;}check(j==index.end());
 j=index.end();for(auto k=oracle.rbegin();k!=oracle.rend();++k){--j;check(j->first==k->first&&j->second.row==k->second.row);}check(j==index.begin());
}
int main(){try{
 for(uint64_t seed:{17301u,17302u,17303u}){
  std::mt19937_64 random(seed);DenseIndex<Ref> index;std::map<int64_t,Ref> oracle;
  for(int64_t id=0;id<4096;++id){Ref v{uint64_t(id)+8,99};index[id]=v;oracle[id]=v;}
  check(index.uses_dense());verify(index,oracle);
  for(int64_t id=0;id<4096;id+=2){check(index.erase(id)==oracle.erase(id));}verify(index,oracle);
  for(size_t step=0;step<20000;++step){int64_t id=int64_t(random()%16384)-8192;bool remove=random()%3==0;if(remove)check(index.erase(id)==oracle.erase(id));else{Ref v{random()|8,random()};index[id]=v;oracle[id]=v;}check(index.count(id)==oracle.count(id));if(step%100==0)verify(index,oracle);}
  verify(index,oracle);index[INT64_MAX]={111,222};oracle[INT64_MAX]={111,222};check(!index.uses_dense());index[INT64_MIN]={333,444};oracle[INT64_MIN]={333,444};verify(index,oracle);
  for(int64_t start:{INT64_MIN,INT64_MAX-4095}){DenseIndex<Ref> extreme;std::map<int64_t,Ref> expected;for(int64_t i=0;i<4096;++i){Ref v{uint64_t(i)+8,55};extreme[start+i]=v;expected[start+i]=v;}check(extreme.uses_dense());verify(extreme,expected);}
 }
 std::cout<<"{\"index_checks\":"<<checks<<",\"passed\":true}\n";
}catch(const std::exception&e){std::cerr<<e.what()<<'\n';return 1;}}
