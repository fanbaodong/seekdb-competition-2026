#ifdef NDEBUG
#undef NDEBUG
#endif
#include "input_buffer_reclaim.hpp"
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <new>
#include <sstream>
#include <string_view>

static bool fail_next_allocation = false;
static unsigned allocation_attempts = 0;
void* operator new(std::size_t size) {
  ++allocation_attempts;
  if (fail_next_allocation) { fail_next_allocation = false; throw std::bad_alloc(); }
  if (void* ptr = std::malloc(size ? size : 1)) return ptr;
  throw std::bad_alloc();
}
void operator delete(void* ptr) noexcept { std::free(ptr); }
void operator delete(void* ptr, std::size_t) noexcept { std::free(ptr); }

int main() {
  using input_buffer_reclaim::State;
  {
    State state;
    std::string line="small";
    const auto capacity=line.capacity();
    for(int i=0;i<7;++i)assert(!state.after_read(line));
    assert(line=="small" && line.capacity()==capacity);
    line.reserve(128*1024);
    // Small-capacity observations must not carry over into a later burst.
    assert(!state.after_read(line));
    assert(!state.after_read(line));
    assert(state.after_read(line));
    assert(line=="small" && line.capacity()<64*1024);
  }
  {
    State state;
    std::string line;
    line.reserve(128*1024);
    const auto capacity=line.capacity();
    const char* const pointer=line.data();
    line.assign(capacity/2,'L');
    assert(!state.after_read(line)); // big
    line.assign(64,'s');
    assert(!state.after_read(line)); // short 1
    assert(!state.after_read(line)); // short 2
    line.assign(capacity/2,'N');
    assert(!state.after_read(line)); // big resets the streak
    assert(line.capacity()==capacity && line.data()==pointer);
    assert(line==std::string(capacity/2,'N'));
    line.assign(64,'t');
    assert(!state.after_read(line));
    assert(!state.after_read(line));
    assert(state.after_read(line));  // exactly three new short requests
    assert(line==std::string(64,'t') && line.capacity()<capacity);
  }
  {
    State state;
    std::string line;
    line.reserve(64*1024);
    const auto capacity=line.capacity();
    line.assign(capacity/16,'b'); // inclusive boundary
    assert(!state.after_read(line));
    assert(!state.after_read(line));
    line.push_back('x'); // just outside boundary resets the streak
    assert(!state.after_read(line));
    line.pop_back();
    assert(!state.after_read(line));
    assert(!state.after_read(line));
    assert(state.after_read(line));
    assert(line==std::string(capacity/16,'b') && line.capacity()<capacity);
  }
  {
    State state;
    std::string line;
    line.reserve(128*1024);
    line.assign(128,'f'); // exceeds SSO, so copying must allocate
    const auto expected=line;
    const auto capacity=line.capacity();
    const char* const pointer=line.data();
    assert(!state.after_read(line));
    assert(!state.after_read(line));
    fail_next_allocation=true;
    assert(!state.after_read(line)); // third short, forced bad_alloc
    assert(!fail_next_allocation);
    assert(line==expected && line.capacity()==capacity && line.data()==pointer);
    const auto attempts=allocation_attempts;
    assert(!state.after_read(line));
    assert(!state.after_read(line));
    assert(allocation_attempts==attempts); // failed allocation enters cooldown
    assert(state.after_read(line)); // retry after three new short requests
    assert(line==expected && line.capacity()<capacity);
  }
  {
    // Reclamation is byte-preserving: it does not inspect JSON/SQL or UTF-8.
    State state;
    std::string line;
    line.reserve(128*1024);
    line.assign("x\0\xe4\xb8\xad\n",6);
    const auto expected=line;
    assert(!state.after_read(line));
    assert(!state.after_read(line));
    assert(state.after_read(line));
    assert(line==expected);
  }
  {
    State state;
    std::string line;
    line.reserve(64*1024);
    line.clear();
    assert(!state.after_read(line));
    assert(!state.after_read(line));
    assert(state.after_read(line));
    assert(line.empty());
  }
  {
    // Mirrors the runner's ownership order. Each view is created only after
    // after_read and dies inside this iteration before the next getline.
    State state;
    std::string line;
    line.reserve(128*1024);
    const auto large_capacity=line.capacity();
    std::istringstream input("first\nsecond\nthird\nfourth\n");
    const char* expected[]={"first","second","third","fourth"};
    unsigned i=0,reclaims=0;
    while(std::getline(input,line)) {
      reclaims+=state.after_read(line);
      {const std::string_view view(line);assert(view==expected[i]);}
      ++i;
    }
    assert(i==4 && reclaims==1 && line.capacity()<large_capacity);
  }
  std::puts("small-reset/big-short-short-big/three-short/boundary/bad_alloc-cooldown/bytes/empty/view-order: PASS");
}
