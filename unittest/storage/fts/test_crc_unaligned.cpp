#include <array>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <limits>
#include <random>
#include <sys/mman.h>
#include <unistd.h>
#include <vector>

uint64_t original_crc(uint64_t, const char *, int64_t);
uint64_t candidate_crc(uint64_t, const char *, int64_t);
static uint32_t table[256];
static uint64_t checks;

static uint64_t reference(uint64_t seed, const char *data, int64_t len)
{
  if (!data || len <= 0) return seed;
  uint32_t crc = static_cast<uint32_t>(seed);
  for (int64_t i = 0; i < len; ++i)
    crc = table[(crc ^ static_cast<unsigned char>(data[i])) & 255] ^ (crc >> 8);
  return crc;
}
static void check(uint64_t seed, const char *data, int64_t len, uint64_t expected)
{
  const uint64_t before = original_crc(seed, data, len);
  const uint64_t after = candidate_crc(seed, data, len);
  if (before != expected || after != expected) {
    std::cerr << "mismatch seed=" << seed << " length=" << len << " original=" << before
              << " candidate=" << after << " expected=" << expected << '\n';
    std::exit(1);
  }
  ++checks;
}
int main()
{
  __builtin_cpu_init();
  if (!__builtin_cpu_supports("sse4.2")) return 77;
  for (unsigned i = 0; i < 256; ++i) {
    uint32_t value = i;
    for (int bit = 0; bit < 8; ++bit) value = (value>>1) ^ ((value&1) ? 0x82F63B78U : 0);
    table[i] = value;
  }
  if ((reference(0xffffffffU,"123456789",9) ^ 0xffffffffU) != 0xe3069283U) return 2;
  std::mt19937_64 rng(0x1bf62a3492ULL);
  std::vector<char> input(65536+128);
  for (char &value : input) value = static_cast<char>(rng());
  const std::array<uint64_t,6> seeds{{0,1,0xffffffffU,0xffffffffffffffffULL,0x12345678ffffffffULL,rng()}};
  for (uint64_t seed : seeds) {
    for (int offset=0; offset<64; ++offset) {
      uint64_t expected=seed;
      for (int len=0; len<=4096; ++len) {
        if (len) expected=reference(expected,input.data()+offset+len-1,1);
        check(seed,input.data()+offset,len,expected);
      }
    }
    for (int64_t len : {std::numeric_limits<int64_t>::min(),int64_t(-1),int64_t(0),int64_t(1),std::numeric_limits<int64_t>::max()})
      check(seed,nullptr,len,seed);
    check(seed,input.data(),-4096,seed);
    check(seed,input.data(),0,seed);
  }
  const long page=sysconf(_SC_PAGESIZE);
  void *mapping=mmap(nullptr,page*3,PROT_NONE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
  if (mapping==MAP_FAILED) return 3;
  char *active=static_cast<char*>(mapping)+page;
  if (mprotect(active,page,PROT_READ|PROT_WRITE)) return 4;
  std::memcpy(active,input.data(),page);
  for (uint64_t seed : seeds) for (int len=0;len<=page;++len) {
    const char *end=active+page-len;
    check(seed,end,len,reference(seed,end,len));
    check(seed,active,len,reference(seed,active,len));
  }
  munmap(mapping,page*3);
  for (int i=0;i<10000;++i) {
    const auto seed=rng(); const int offset=rng()%64; const int len=rng()%65537;
    const auto expected=reference(seed,input.data()+offset,len);
    check(seed,input.data()+offset,len,expected);
    const int split=rng()%(len+1);
    const auto a=candidate_crc(seed,input.data()+offset,split);
    const auto b=candidate_crc(a,input.data()+offset+split,len-split);
    if (b!=expected) return 5;
  }
  std::cout << "PASS " << checks << " exact three-way checks; independent Castagnoli byte reference; guards and split invariance\n";
  return 0;
}
