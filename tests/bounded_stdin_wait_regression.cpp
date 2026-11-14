#define BOUNDED_STDIN_TESTING
#include "bounded_stdin_wait.hpp"
#include <cstdio>
#include <fcntl.h>
#include <stdexcept>
#include <sstream>

static unsigned checks=0;
static void check(bool value){++checks;if(!value)throw std::runtime_error("bounded stdin regression failed");}
struct EndBuffer:std::streambuf{std::streamsize showmanyc()override{return -1;}};
int main(){
 using namespace bounded_stdin;
 for(const std::string good:{"max 100000","200000 100000","300001 100000\n"})check(two_cpu_quota(good));
 for(const std::string bad:{"100000 100000","199999 100000","max 0","0 100000","-1 100000","200000 0","max nope","max 100000 extra","18446744073709551616 1",""})check(!two_cpu_quota(bad));
 check(safe_absolute("/"));check(safe_absolute("/docker/abc"));check(!safe_absolute("/a/../b"));check(!safe_absolute("a"));check(!safe_absolute("/a/./b"));
 int descriptors[2];check(::pipe(descriptors)==0);Wait<32> wait(descriptors[0],true);
 const int original_flags=::fcntl(descriptors[0],F_GETFL);check(original_flags>=0);
 std::istringstream buffered("already buffered\n");errno=EDOM;
 const auto available=wait.before_read(buffered);check(available.buffered&&available.calls==0&&errno==EDOM);
 EndBuffer endbuffer;std::istream ended(&endbuffer);check(wait.before_read(ended).calls==0);
 std::istringstream failed;failed.setstate(std::ios::failbit);check(wait.before_read(failed).calls==0);
 std::istringstream empty;const auto timeout=wait.before_read(empty);check(timeout.timed_out&&timeout.calls>0&&timeout.calls<=8192);
 check(::write(descriptors[1],"x",1)==1);const auto ready=wait.before_read(empty);check(ready.calls==1&&(ready.terminal&POLLIN));
 char byte=0;check(::read(descriptors[0],&byte,1)==1&&byte=='x');
 check(::fcntl(descriptors[0],F_GETFL)==original_flags);
 ::close(descriptors[1]);const auto hup=wait.before_read(empty);check(hup.calls==1&&(hup.terminal&POLLHUP));
 ::close(descriptors[0]);const auto invalid=wait.before_read(empty);check(invalid.calls==1&&(invalid.terminal&POLLNVAL));
 Wait<512> disabled(STDIN_FILENO,false);check(disabled.before_read(empty).calls==0);
 const int regular=::open("/proc/self/cgroup",O_RDONLY);check(regular>=0);check(!resources_allow_poll(regular));::close(regular);
 std::printf("{\"passed\":true,\"checks\":%u,\"live_stdin_policy_enabled\":%s}\n",checks,resources_allow_poll(STDIN_FILENO)?"true":"false");
}
