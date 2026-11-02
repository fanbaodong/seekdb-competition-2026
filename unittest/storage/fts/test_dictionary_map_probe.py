#!/usr/bin/env python3
"""Compare actual dictionary hash/probe functions against a parent and an oracle.

The packed map declaration and production functions are extracted unchanged.
Only ObString and single-word helpers are modeled; the out-of-line fallback
ObString hash for zero/five-byte inputs uses the same FNV implementation in
both versions. SQL dictionary tests separately cover the real dependencies.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def block(text, start):
    begin = text.index(start)
    brace = text.index('{', begin)
    depth = 1
    end = brace + 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[begin:end]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument('--reference-ref', default='8f79b6b4874f846b27c2cccd9e7dfb28027c6930')
    parser.add_argument('--sanitize', action='store_true')
    parser.add_argument('--cxx', default='c++')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    rel = 'src/storage/fts/dict/ob_ft_dat_dict'
    sources = {'new': (args.repo / (rel + '.cpp')).read_text(),
               'old': subprocess.check_output(['git', 'show', args.reference_ref + ':' + rel + '.cpp'], cwd=args.repo).decode()}
    header = (args.repo / (rel + '.h')).read_text()
    declaration = block(header, 'class ObArrayHashMap final').replace('private:', 'public:') + ' __attribute__((packed));\n'
    prelude = r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <random>
#include <string>
#include <unordered_map>
#include <vector>
#include <sys/mman.h>
#include <unistd.h>
#define MEMCPY std::memcpy
#define MEMCMP std::memcmp
#define OB_INLINE inline
#define OB_UNLIKELY(x) (x)
#define OB_FAIL(x) ((ret = (x)) != 0)
constexpr int OB_SUCCESS = 0, OB_ENTRY_NOT_EXIST = -1, OB_NOT_INIT = -2;
constexpr int OB_SIZE_OVERFLOW = -3, OB_INVALID_ARGUMENT = -4;
using ObFTWordCode = int32_t;
struct ObCharset { static constexpr size_t MAX_MB_LEN = 5; };
struct ObString {
  const char *p; int n;
  ObString(int n, const char *p) : p(p), n(n) {}
  const char *ptr() const { return p; }
  int length() const { return n; }
  uint64_t hash() const {
    uint64_t h = 14695981039346656037ULL;
    for (int i = 0; i < n; ++i) h = (h ^ static_cast<unsigned char>(p[i])) * 1099511628211ULL;
    return h;
  }
};
struct ObFTSingleWord {
  char word[5]; uint8_t word_len;
  int set_word(const char *p, int n) {
    if (n < 0 || n > 5) return OB_INVALID_ARGUMENT;
    if (n) std::memcpy(word, p, n);
    word_len = n; return 0;
  }
  ObString get_word() const { return ObString(word_len, word); }
} __attribute__((packed));
'''
    code = prelude
    for version, source in sources.items():
        code += '\nnamespace ' + version + '_version {\n' + declaration
        for signature in ['OB_INLINE uint64_t hash_dictionary_character(',
                          'int ObArrayHashMap::find(const ObString &',
                          'int ObArrayHashMap::insert(']:
            code += block(source, signature) + '\n'
        code += '}\n'
    code += r'''
template<class Map> struct Fixture {
  std::vector<unsigned char> bytes;
  Map *map;
  explicit Fixture(uint32_t capacity) : bytes(sizeof(Map) + capacity * sizeof(typename Map::Entry), 0),
      map(reinterpret_cast<Map *>(bytes.data())) {
    map->header_.capacity_ = capacity;
    // Poison bytes not belonging to the actual key: equality must ignore them.
    for (uint32_t i = 0; i < capacity; ++i) std::memset(map->header_.data[i].word.word, 0xa5, 5);
  }
};
int main() {
  using Old = old_version::ObArrayHashMap;
  using New = new_version::ObArrayHashMap;
  static_assert(sizeof(Old::Entry) == 11 && sizeof(New::Entry) == 11);
  std::mt19937_64 random(0x9a9326);
  unsigned long long checks = 0, inserted = 0, full = 0;
  const size_t page = sysconf(_SC_PAGESIZE);
  char *guard = static_cast<char *>(mmap(nullptr, page * 2, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0));
  assert(guard != MAP_FAILED && mprotect(guard + page, page, PROT_NONE) == 0);
  for (uint32_t capacity : {0, 1, 2, 4, 8, 16, 64, 128, 1024, 4096, 7, 11, 101, 1021}) {
    for (int repetition = 0; repetition < 10; ++repetition) {
      Fixture<Old> old(capacity); Fixture<New> current(capacity);
      std::unordered_map<std::string, int32_t> oracle;
      auto check = [&](const std::string &key, bool boundary) {
        char unaligned[9];
        char *input = boundary ? guard + page - key.size() : unaligned + 1;
        if (!key.empty()) std::memcpy(input, key.data(), key.size());
        const ObString word(key.size(), input);
        int32_t a = -9876, b = -9876;
        int ra = old.map->find(word, a), rb = current.map->find(word, b);
        auto expected = oracle.find(key);
        int want = capacity == 0 ? OB_NOT_INIT : expected == oracle.end() ? OB_ENTRY_NOT_EXIST : OB_SUCCESS;
        assert(ra == rb && ra == want && a == b);
        assert(a == (expected == oracle.end() ? -9876 : expected->second));
        ++checks;
      };
      for (uint32_t i = 0; i < capacity + 32; ++i) {
        std::string key(i % 6, '\0');
        for (char &c : key) c = static_cast<char>(random());
        if (oracle.count(key)) continue;
        check(key, true);
        const int32_t value = static_cast<int32_t>(random());
        const ObString word(key.size(), key.data());
        const int a = old.map->insert(word, value), b = current.map->insert(word, value);
        assert(a == b);
        if (a == OB_SUCCESS) { oracle.emplace(key, value); ++inserted; }
        else { assert(a == (capacity ? OB_SIZE_OVERFLOW : OB_NOT_INIT)); ++full; }
        check(key, false);
      }
      for (const auto &item : oracle) {
        check(item.first, true); check(item.first, false);
        // Prefixes and padded variants must respect the exact key length.
        for (size_t len = 0; len <= 5; ++len) {
          auto key = item.first; key.resize(len, '\0'); check(key, true);
        }
      }
      for (int i = 0; i < 4096; ++i) {
        std::string key(i % 6, '\0');
        for (char &c : key) c = static_cast<char>(random());
        check(key, true);
      }
    }
  }
  assert(munmap(guard, page * 2) == 0);
  std::printf("PASS checks=%llu inserted=%llu full_or_uninitialized=%llu\n", checks, inserted, full);
}
'''
    with tempfile.TemporaryDirectory(prefix='fts-map-probe-') as directory:
        path = Path(directory)
        (path / 'test.cpp').write_text(code)
        flags = ['-std=c++17', '-O2', '-Wall', '-Wextra']
        if args.sanitize:
            flags += ['-fsanitize=address,undefined', '-fno-omit-frame-pointer']
        subprocess.run([args.cxx, *flags, str(path / 'test.cpp'), '-o', str(path / 'test')], check=True)
        result = subprocess.check_output([str(path / 'test')], text=True)
    output = {'reference_ref': args.reference_ref, 'sanitized': args.sanitize,
              'result': result.strip(), 'sources_sha256': {key: hashlib.sha256(value.encode()).hexdigest() for key, value in sources.items()},
              'harness_sha256': hashlib.sha256(code.encode()).hexdigest()}
    args.output.write_text(json.dumps(output, indent=2) + '\n')
    print(result.strip())


if __name__ == '__main__':
    main()
