#pragma once
#include <map>
#include <vector>
#include <iterator>
#include <limits>
#include <cstdint>
#include <utility>
#include <algorithm>

// Direct addressing is only enabled when the *observed* primary key span is
// dense enough. No insertion order, key sign, or benchmark data is assumed.
// Sparse keys use the original ordered tree, and new outliers return to it.
// Ref.row==0 is reserved for absence; real log offsets are always >= 8.
template<class Ref>class DenseIndex {
 using Tree=std::map<int64_t,Ref>;
 Tree tree_;std::vector<Ref> slots_;int64_t base_=0,min_=0,max_=0;
 size_t count_=0,next_attempt_=256;
 static constexpr size_t limit_=size_t(1)<<24;
 bool dense()const{return !slots_.empty();}
 size_t offset(int64_t id)const{if(id<base_)return slots_.size();uint64_t delta=static_cast<uint64_t>(id)-static_cast<uint64_t>(base_);return delta<slots_.size()?size_t(delta):slots_.size();}
 static size_t capacity_for(int64_t low,int64_t high,size_t population){
  const uint64_t delta=static_cast<uint64_t>(high)-static_cast<uint64_t>(low);
  if(delta>=limit_)return 0;
  size_t n=256;while(n<=delta)n*=2;
  if(population>std::numeric_limits<size_t>::max()/4)return 0;
  return n<=population*4?n:0;
 }
 void promote(){
  if(tree_.size()<next_attempt_)return;
  next_attempt_=tree_.size()>std::numeric_limits<size_t>::max()/2?std::numeric_limits<size_t>::max():tree_.size()*2;
  int64_t low=tree_.begin()->first,high=tree_.rbegin()->first;
  size_t n=capacity_for(low,high,tree_.size());if(!n)return;
  // Construct before swapping: allocation failure leaves the tree untouched.
  std::vector<Ref> replacement(n);
  for(const auto& item:tree_)replacement[size_t(static_cast<uint64_t>(item.first)-static_cast<uint64_t>(low))]=item.second;
  count_=tree_.size();base_=min_=low;max_=high;slots_.swap(replacement);tree_.clear();
 }
 void to_tree(){
  Tree replacement;
  for(size_t i=0;i<slots_.size();++i)if(slots_[i].row)replacement.emplace_hint(replacement.end(),base_+static_cast<int64_t>(i),slots_[i]);
  tree_.swap(replacement);std::vector<Ref>().swap(slots_);
  next_attempt_=std::max(size_t(256),count_>std::numeric_limits<size_t>::max()/2?std::numeric_limits<size_t>::max():count_*2);
 }
 public:
 class iterator {
  friend class DenseIndex;const DenseIndex* owner_=nullptr;typename Tree::const_iterator tree_it_;size_t pos_=0;
  mutable std::pair<int64_t,Ref> value_;
  iterator(const DenseIndex* owner,size_t pos):owner_(owner),pos_(pos){}
  iterator(const DenseIndex* owner,typename Tree::const_iterator it):owner_(owner),tree_it_(it){}
  public:
  using iterator_category=std::bidirectional_iterator_tag;
  using value_type=std::pair<int64_t,Ref>;using difference_type=std::ptrdiff_t;using pointer=const value_type*;using reference=const value_type&;
  iterator()=default;
  reference operator*()const{if(owner_->dense())value_={owner_->base_+static_cast<int64_t>(pos_),owner_->slots_[pos_]};else value_={tree_it_->first,tree_it_->second};return value_;}
  pointer operator->()const{return &operator*();}
  iterator& operator++(){if(owner_->dense()){do{++pos_;}while(pos_<owner_->slots_.size()&&!owner_->slots_[pos_].row);}else ++tree_it_;return *this;}
  iterator operator++(int){iterator out=*this;++*this;return out;}
  iterator& operator--(){if(owner_->dense()){do{--pos_;}while(!owner_->slots_[pos_].row);}else --tree_it_;return *this;}
  iterator operator--(int){iterator out=*this;--*this;return out;}
  bool operator==(const iterator& other)const{if(owner_!=other.owner_)return false;if(!owner_)return true;return owner_->dense()?pos_==other.pos_:tree_it_==other.tree_it_;}
  bool operator!=(const iterator& other)const{return !(*this==other);}
 };
 size_t size()const{return dense()?count_:tree_.size();}
 bool empty()const{return !size();}
 iterator begin()const{if(!dense())return iterator(this,tree_.begin());size_t p=0;while(p<slots_.size()&&!slots_[p].row)++p;return iterator(this,p);}
 iterator end()const{return dense()?iterator(this,slots_.size()):iterator(this,tree_.end());}
 iterator find(int64_t id)const{if(!dense())return iterator(this,tree_.find(id));size_t p=offset(id);return p<slots_.size()&&slots_[p].row?iterator(this,p):end();}
 size_t count(int64_t id)const{return find(id)!=end();}
 Ref& operator[](int64_t id){
  if(!dense()){
   auto [it,inserted]=tree_.try_emplace(id);if(inserted){it->second.row=1;promote();}
   if(dense())return slots_[offset(id)];return it->second;
  }
  size_t p=offset(id);
  if(p==slots_.size()){
   const int64_t low=std::min(min_,id),high=std::max(max_,id);size_t n=capacity_for(low,high,count_+1);
   if(!n){to_tree();return (*this)[id];}
   std::vector<Ref> replacement(n);
   for(size_t i=0;i<slots_.size();++i)if(slots_[i].row){int64_t key=base_+static_cast<int64_t>(i);replacement[size_t(static_cast<uint64_t>(key)-static_cast<uint64_t>(low))]=slots_[i];}
   base_=low;min_=low;max_=high;slots_.swap(replacement);p=offset(id);
  }
  if(!slots_[p].row){slots_[p].row=1;++count_;min_=std::min(min_,id);max_=std::max(max_,id);}
  return slots_[p];
 }
 size_t erase(int64_t id){if(!dense())return tree_.erase(id);size_t p=offset(id);if(p==slots_.size()||!slots_[p].row)return 0;slots_[p]=Ref{};--count_;return 1;}
 bool uses_dense()const{return dense();}
 size_t slot_bytes()const{return slots_.capacity()*sizeof(Ref);}
};
