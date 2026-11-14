#pragma once
// Bounded readiness observation only. std::getline remains the sole reader.
#include <cerrno>
#include <chrono>
#include <cstdint>
#include <fstream>
#include <istream>
#include <limits>
#include <sstream>
#include <string>
#include <vector>
#include <poll.h>
#include <sched.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <unistd.h>

namespace bounded_stdin {
inline bool decimal(const std::string& text,uint64_t& result){
 if(text.empty())return false;result=0;
 for(unsigned char c:text){if(c<'0'||c>'9'||result>(std::numeric_limits<uint64_t>::max()-(c-'0'))/10)return false;result=result*10+(c-'0');}
 return true;
}
inline bool two_cpu_quota(const std::string& text){
 std::istringstream input(text);std::string quota,period,extra;uint64_t p=0,q=0;
 if(!(input>>quota>>period)||input>>extra||!decimal(period,p)||!p)return false;
 return quota=="max"||(decimal(quota,q)&&p<=std::numeric_limits<uint64_t>::max()/2&&q>=2*p);
}
inline bool safe_absolute(const std::string& path){
 if(path.empty()||path[0]!='/'||path.size()>4096)return false;
 std::istringstream input(path);std::string component;
 while(std::getline(input,component,'/'))if(component=="."||component==".."||component.find('\\')!=std::string::npos)return false;
 return true;
}
inline bool read_small(const std::string& path,std::string& text){
 std::ifstream input(path);if(!input)return false;char buffer[16385];input.read(buffer,sizeof(buffer));
 if(input.bad()||input.gcount()==static_cast<std::streamsize>(sizeof(buffer)))return false;
 text.assign(buffer,static_cast<size_t>(input.gcount()));return true;
}
inline bool visible_cpu_quota(){
 // Only the standard cgroup-v2 mount is recognized; unknown setups fall back.
 const std::string mount="/sys/fs/cgroup";
 struct statfs filesystem{};if(::statfs(mount.c_str(),&filesystem)||static_cast<unsigned long>(filesystem.f_type)!=0x63677270UL)return false;
 std::string membership,mountinfo;if(!read_small("/proc/self/cgroup",membership)||!read_small("/proc/self/mountinfo",mountinfo))return false;
 std::string self,root,line;std::istringstream memberships(membership),mounts(mountinfo);
 while(std::getline(memberships,line))if(line.compare(0,3,"0::")==0){if(!self.empty())return false;self=line.substr(3);}
 if(!safe_absolute(self))return false;
 while(std::getline(mounts,line)){
  const auto separator=line.find(" - cgroup2 ");if(separator==std::string::npos)continue;
  std::istringstream fields(line.substr(0,separator));std::string id,parent,device,candidate_root,point;
  if(!(fields>>id>>parent>>device>>candidate_root>>point))return false;
  if(point==mount){if(!root.empty())return false;root=candidate_root;}
 }
 if(!safe_absolute(root))return false;
 std::string suffix;
 if(root=="/")suffix=self=="/"?"":self;
 else if(self==root)suffix="";
 else if(self.compare(0,root.size()+1,root+"/")==0)suffix=self.substr(root.size());
 else return false;
 std::string current=mount+suffix;
 for(unsigned depth=0;depth<512;++depth){
  std::string value;if(!read_small(current+"/cpu.max",value)||!two_cpu_quota(value))return false;
  if(current==mount)return true;
  const auto slash=current.rfind('/');if(slash==std::string::npos||slash<mount.size())return false;
  current.resize(slash);
 }
 return false;
}
inline bool resources_allow_poll(int fd)noexcept{
 const int saved=errno;bool allowed=false;
 try{
  struct stat status{};cpu_set_t cpus;CPU_ZERO(&cpus);
  allowed=::fstat(fd,&status)==0&&(S_ISFIFO(status.st_mode)||S_ISSOCK(status.st_mode))&&
          ::sched_getaffinity(0,sizeof(cpus),&cpus)==0&&CPU_COUNT(&cpus)>=2&&visible_cpu_quota();
 }catch(...){allowed=false;}
 errno=saved;return allowed;
}
struct Result {unsigned calls=0;bool buffered=false;bool timed_out=false;int terminal=0;};
template<unsigned Microseconds>
class Wait {
 static_assert(Microseconds>0&&Microseconds<=512,"polling window must be bounded");
 int fd_;bool enabled_;
 public:
 explicit Wait(int fd=STDIN_FILENO)noexcept:fd_(fd),enabled_(resources_allow_poll(fd)){}
#ifdef BOUNDED_STDIN_TESTING
 Wait(int fd,bool allowed)noexcept:fd_(fd),enabled_(allowed){}
#endif
 bool enabled()const noexcept{return enabled_;}
 Result before_read(std::istream& input)const noexcept{
  Result result;const int saved=errno;
  try{
   if(!enabled_||!input.good()||!input.rdbuf()){errno=saved;return result;}
   const auto available=input.rdbuf()->in_avail();
   if(available!=0){result.buffered=available>0;errno=saved;return result;}
   const auto deadline=std::chrono::steady_clock::now()+std::chrono::microseconds(Microseconds);
   // A second independent bound prevents an unbounded loop even if the clock
   // behaves unexpectedly. No syscall here waits for input or changes flags.
   for(unsigned attempt=0;attempt<8192;++attempt){
    pollfd descriptor{fd_,POLLIN,0};++result.calls;
    const int status=::poll(&descriptor,1,0);
    if(status!=0){result.terminal=status<0?-errno:descriptor.revents;errno=saved;return result;}
    if(std::chrono::steady_clock::now()>=deadline){result.timed_out=true;errno=saved;return result;}
   }
   result.timed_out=true;
  }catch(...){/* The original blocking reader handles the request and errors. */}
  errno=saved;return result;
 }
};
}
