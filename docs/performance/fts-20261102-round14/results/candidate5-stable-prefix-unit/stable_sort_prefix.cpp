#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <numeric>
#include <random>
#include <vector>

#define OB_SUCCESS 0
#define OB_UNLIKELY(x) (x)
#define MEMCMP std::memcmp
namespace lib { using std::sort; template<class I,class C> void ob_sort(I a,I b,C c){std::sort(a,b,c);} }
struct Row { std::vector<unsigned char> key; int64_t tail; uint64_t id; };
struct PrefixRow { Row *row; unsigned char key[16]; uint32_t length; bool complete; };
enum class KeyCompareKind { BINARY_STRING, UTF8_GENERAL_CI_STRING };
struct Context {
  int calls = 0, fail_at = -1;
  int check_status() { return ++calls == fail_at ? -4001 : 0; }
};
struct Compare {
  int ret_ = 0;
  Context *exec_ctx_;
  bool first_asc, tail_asc;
  int tail_calls = 0, fail_at = -1;
  bool oracle(const Row *l,const Row *r,int start=0) const {
    if (start == 0 && l->key != r->key) return first_asc ? l->key < r->key : r->key < l->key;
    if (l->tail != r->tail) return tail_asc ? l->tail < r->tail : r->tail < l->tail;
    return l->id < r->id;
  }
  bool compare_rows(const Row *l,const Row *r,int start) {
    if (++tail_calls == fail_at) ret_ = -4002;
    // Keep a total comparator even after an injected error; production uses
    // its own error ordering. Failed sorts must not publish any output rows.
    return oracle(l,r,start);
  }
};

void run(std::vector<Row> &input,bool asc,bool tail_asc,int status_failure,int comparison_failure) {
  const int64_t count = input.size();
  std::vector<PrefixRow> allocation(2 * count);
  PrefixRow *storage = allocation.data(), *keys = storage;
  std::vector<uint32_t> indices(2 * count);
  uint32_t *order = indices.data(), *scratch = order + count;
  std::iota(order, order + count, 0);
  std::vector<Row*> row_storage;
  for (auto &row : input) row_storage.push_back(&row);
  Row **rows = row_storage.data();
  const auto original = row_storage;
  Context ctx; ctx.fail_at = status_failure;
  Compare comp{0,&ctx,asc,tail_asc,0,comparison_failure};
  auto expected = row_storage;
  std::sort(expected.begin(),expected.end(),[&](Row *l,Row *r){return comp.oracle(l,r);});
  struct { bool is_ascending_; } collation{asc};
  const auto kind = KeyCompareKind::BINARY_STRING;
  const int first = 0;
  bool eligible = true;
  for (int64_t i=0;i<count;++i) {
    keys[i].row = rows[i];
    keys[i].length = rows[i]->key.size();
    keys[i].complete = rows[i]->key.size() <= 16;
    std::memset(keys[i].key,0,16);
    if (!rows[i]->key.empty()) std::memcpy(keys[i].key,rows[i]->key.data(),std::min<size_t>(16,rows[i]->key.size()));
  }
  if (eligible) {
    // Stable byte distribution preserves the input order within equal prefix
    // groups. Index expansion often already orders their remaining document
    // keys, which can then be proved in linear time instead of sorted again.
    // Prefix records remain stationary; only 32-bit indices move between
    // passes. Decorated records plus indices are bounded to 10 MiB in total.
    // Inspect the contiguous records once to identify constant bytes. Short
    // words have many padded bytes; do not gather every index just to prove
    // those buckets are uniform again on each radix pass.
    unsigned char differing_bytes[sizeof(keys[0].key)] = {};
    for (int64_t i = 1; OB_SUCCESS == comp.ret_ && i < count; ++i) {
      if (OB_UNLIKELY((i & 8191) == 0
          && OB_SUCCESS != (comp.ret_ = comp.exec_ctx_->check_status()))) {
        break;
      }
      for (int byte = 0; byte < sizeof(keys[0].key); ++byte) {
        differing_bytes[byte] |= keys[i].key[byte] ^ keys[0].key[byte];
      }
    }
    for (int byte = sizeof(keys[0].key) - 1; OB_SUCCESS == comp.ret_ && byte >= 0; --byte) {
      if (OB_SUCCESS != (comp.ret_ = comp.exec_ctx_->check_status())) {
        break;
      } else if (differing_bytes[byte] == 0) {
        continue;
      }
      int64_t offsets[256] = {};
      for (int64_t i = 0; i < count; ++i) {
        ++offsets[keys[order[i]].key[byte]];
      }
      int64_t total = 0;
      for (int bucket = 0; bucket < 256; ++bucket) {
        const int value = collation.is_ascending_ ? bucket : 255 - bucket;
        const int64_t size = offsets[value];
        offsets[value] = total;
        total += size;
      }
      for (int64_t i = 0; i < count; ++i) {
        scratch[offsets[keys[order[i]].key[byte]]++] = order[i];
      }
      std::swap(order, scratch);
    }
    const auto compare_ties = [&](const uint32_t left, const uint32_t right) {
      const PrefixRow &l = keys[left];
      const PrefixRow &r = keys[right];
      const bool equal = l.complete && r.complete
          && (kind != KeyCompareKind::BINARY_STRING || l.length == r.length);
      return comp.compare_rows(l.row, r.row, equal ? first + 1 : first);
    };
    for (int64_t begin = 0; OB_SUCCESS == comp.ret_ && begin < count;) {
      int64_t end = begin + 1;
      while (end < count && MEMCMP(keys[order[begin]].key, keys[order[end]].key, sizeof(keys[0].key)) == 0) {
        ++end;
      }
      bool ordered_ties = true;
      for (int64_t i = begin + 1; ordered_ties && OB_SUCCESS == comp.ret_ && i < end; ++i) {
        ordered_ties = !compare_ties(order[i], order[i - 1]);
      }
      if (OB_SUCCESS == comp.ret_ && !ordered_ties) {
        lib::ob_sort(order + begin, order + end, compare_ties);
      }
      if (OB_SUCCESS == comp.ret_) {
        comp.ret_ = comp.exec_ctx_->check_status();
      }
      begin = end;
    }
    if (OB_SUCCESS == comp.ret_) {
      for (int64_t i = 0; i < count; ++i) {
        rows[i] = keys[order[i]].row;
      }
    }
  }

  if (comp.ret_ == 0) assert(row_storage == expected);
  else assert(row_storage == original);
  if (status_failure == 1) assert(comp.ret_ == -4001);
}

int main() {
  std::mt19937_64 rng(20261102);
  uint64_t cases = 0, rows = 0;
  for (size_t size : {1,2,255,256,257,511,4096}) {
    for (int shape=0;shape<8;++shape) {
      std::vector<Row> input;
      for (size_t i=0;i<size;++i) {
        Row row;
        size_t len = rng()%65;
        if (shape == 0) len = 0;
        if (shape == 1) len = 16;
        if (shape == 2) len = 15 + i%3;
        row.key.resize(len);
        for (auto &b: row.key) b = shape < 4 ? 0 : rng()%256;
        if (shape == 3 || shape == 4) {
          std::fill_n(row.key.begin(),std::min<size_t>(len,16),0x80);
        }
        if (shape == 5 && len) row.key[0] = i%4;
        row.tail = shape == 6 ? -static_cast<int64_t>(i) : static_cast<int64_t>(rng()%11) - 5;
        row.id = i;
        input.push_back(std::move(row));
      }
      for (bool asc:{false,true}) for (bool tail:{false,true}) {
        for (int order=0;order<3;++order) {
          Compare oracle{0,nullptr,asc,tail};
          if (order==0) std::shuffle(input.begin(),input.end(),rng);
          if (order==1) std::sort(input.begin(),input.end(),[&](const Row &a,const Row &b){return oracle.oracle(&a,&b);});
          if (order==2) std::reverse(input.begin(),input.end());
          run(input,asc,tail,-1,-1); ++cases; rows += size;
          for (int failure : {1,2,8,17,33}) {
            run(input,asc,tail,failure,-1); ++cases;
            run(input,asc,tail,-1,failure); ++cases;
          }
        }
      }
    }
  }
  // Exercise index values beyond uint16 and the full original 8 MiB prefix
  // capacity. These runs were excluded by the first two-record-array design.
  for (size_t size : {131073,209716,262144}) {
    std::vector<Row> input;
    input.reserve(size);
    for (size_t i=0;i<size;++i) {
      Row row;
      row.key = {static_cast<unsigned char>((i*17)%255),0,0,
                 static_cast<unsigned char>((i*31)%251)};
      row.tail = static_cast<int64_t>(rng()%100);
      row.id = i;
      input.push_back(std::move(row));
    }
    run(input,false,true,-1,-1); ++cases; rows += size;
  }
  std::cout << "PASS cases=" << cases << " sorted_rows=" << rows << "\n";
}
