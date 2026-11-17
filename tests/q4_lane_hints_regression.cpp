#include "q4_lane_hints.hpp"
#include <array>
#include <cstdio>
#include <random>
#include <set>
#include <stdexcept>
#include <sys/mman.h>
#include <unistd.h>

int main(){
 if(!__builtin_cpu_supports("avx2"))return 77;
 std::mt19937 rng(2026111931);size_t checks=0;
 for(size_t trial=0;trial<3000;++trial){
  Q4LaneHints h;std::array<uint16_t,32> values,score,row;
  score.fill(65535);row.fill(65535);size_t first=trial%2?65000:0;
  for(size_t block=0;block<16;++block){
   size_t count=std::min(size_t(rng()%33),size_t(65535-first));
   for(size_t lane=0;lane<32;++lane)values[lane]=trial%7?uint16_t(rng()):uint16_t(trial%3);
   for(size_t lane=0;lane<count;++lane)if(values[lane]<score[lane]){score[lane]=values[lane];row[lane]=uint16_t(first+lane);}
   h.offer(values.data(),first,count);
   for(size_t lane=0;lane<32;++lane){if(h.scores[lane]!=score[lane]||h.rows[lane]!=row[lane])throw std::runtime_error("lane mismatch");++checks;}
   first+=count;
  }
  std::set<uint16_t> used;
  for(size_t lane=0;lane<32;++lane)if(h.rows[lane]!=65535){if(!used.insert(h.rows[lane]).second)throw std::runtime_error("duplicate row");++checks;}
 }
 // The routine may load the full 32-value lower-bound block even for a tail,
 // but must never load one byte beyond that block.
 size_t page=size_t(sysconf(_SC_PAGESIZE));
 char* mem=static_cast<char*>(mmap(nullptr,2*page,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0));
 if(mem==MAP_FAILED||mprotect(mem+page,page,PROT_NONE))return 2;
 uint16_t* end=reinterpret_cast<uint16_t*>(mem+page-64);
 for(size_t j=0;j<32;++j)end[j]=uint16_t(j);
 for(size_t count=0;count<=32;++count){Q4LaneHints h;h.offer(end,65535-count,count);for(size_t j=0;j<32;++j){if(h.rows[j]!=(j<count?65535-count+j:65535))throw std::runtime_error("tail mask");++checks;}}
 munmap(mem,2*page);std::printf("PASS %zu independent lane/tail/uniqueness checks\n",checks);
}
