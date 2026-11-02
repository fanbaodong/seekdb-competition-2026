#!/usr/bin/env python3
"""Exercise the production range comparator with short, unaligned, guarded views.

Valid inputs use an independent unsigned-byte lexicographic oracle. Invalid
views verify identical dispatch to a stub charset comparator; SQL catalog
tests separately exercise the real UTF8MB4_BIN range lookup.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from test_dictionary_map_probe import block


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[3])
    ap.add_argument('--reference-ref', default='8f79b6b4874f846b27c2cccd9e7dfb28027c6930')
    ap.add_argument('--sanitize', action='store_true')
    ap.add_argument('--output', type=Path, required=True)
    args = ap.parse_args()
    rel = 'src/storage/fts/dict/ob_ft_range_dict.cpp'
    sources = {'old': subprocess.check_output(['git', 'show', args.reference_ref + ':' + rel], cwd=args.repo).decode(),
               'new': (args.repo / rel).read_text()}
    code = r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <random>
#include <string>
#include <sys/mman.h>
#include <unistd.h>
#define OB_INLINE inline
#define OB_UNLIKELY(x) (x)
#define MEMCMP std::memcmp
#define MIN std::min
constexpr int CS_TYPE_UTF8MB4_BIN = 1;
struct ObString {
  int64_t n; const char *p;
  ObString(int64_t n, const char *p) : n(n), p(p) {}
  int64_t length() const { return n; }
  const char *ptr() const { return p; }
};
struct ObCharset {
  static int strcmp(int type, const ObString &, const ObString &) {
    assert(type == CS_TYPE_UTF8MB4_BIN); return 1234567;
  }
};
'''
    for name, text in sources.items():
        code += '\nnamespace ' + name + '_version {\n' + block(text, 'OB_INLINE int compare_range_character(') + '\n}\n'
    code += r'''
int sign(int value) { return (value > 0) - (value < 0); }
int main() {
  const size_t page = sysconf(_SC_PAGESIZE);
  char *storage = static_cast<char *>(mmap(nullptr, page * 4, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0));
  assert(storage != MAP_FAILED);
  assert(mprotect(storage + page, page, PROT_NONE) == 0);
  assert(mprotect(storage + page * 3, page, PROT_NONE) == 0);
  std::mt19937_64 random(0x8d512f);
  unsigned long long checks = 0;
  auto check = [&](const std::string &left, const std::string &right) {
    char *a = storage + page - left.size(), *b = storage + page * 3 - right.size();
    if (!left.empty()) std::memcpy(a, left.data(), left.size());
    if (!right.empty()) std::memcpy(b, right.data(), right.size());
    int expected = 0;
    for (size_t i = 0; i < std::min(left.size(), right.size()); ++i) {
      expected = sign(static_cast<unsigned char>(left[i]) - static_cast<unsigned char>(right[i]));
      if (expected) break;
    }
    if (!expected) expected = (left.size() > right.size()) - (left.size() < right.size());
    const ObString av(left.size(), a), bv(right.size(), b);
    const int old = old_version::compare_range_character(av, bv);
    const int current = new_version::compare_range_character(av, bv);
    assert(sign(old) == expected && sign(current) == expected);
    ++checks;
  };
  for (int n = 0; n <= 12; ++n) {
    for (int m = 0; m <= 12; ++m) {
      for (int i = 0; i < 4096; ++i) {
        std::string a(n, '\0'), b(m, '\0');
        for (char &ch : a) ch = static_cast<char>(random());
        for (char &ch : b) ch = static_cast<char>(random());
        if (i % 2 == 0) std::copy_n(a.data(), std::min(n, m), b.data());
        check(a, b);
        if (n && m) {
          const size_t position = i % std::min(n, m);
          b[position] = static_cast<char>(i & 255);
          check(a, b);
        }
      }
    }
  }
  for (int a = 0; a < 256; ++a) for (int b = 0; b < 256; ++b) {
    check(std::string(1, static_cast<char>(a)), std::string(1, static_cast<char>(b)));
  }
  for (ObString invalid : {ObString(-1, nullptr), ObString(1, nullptr)}) {
    const ObString valid(1, "x");
    assert(new_version::compare_range_character(invalid, valid) == 1234567);
    assert(new_version::compare_range_character(valid, invalid) == 1234567);
    checks += 2;
  }
  assert(munmap(storage, page * 4) == 0);
  std::printf("PASS checks=%llu guarded range comparisons\n", checks);
}
'''
    with tempfile.TemporaryDirectory(prefix='fts-range-compare-') as directory:
        p = Path(directory)
        (p / 'test.cpp').write_text(code)
        flags = ['-std=c++17', '-O2', '-Wall', '-Wextra']
        if args.sanitize:
            flags += ['-fsanitize=address,undefined', '-fno-omit-frame-pointer']
        subprocess.run(['c++', *flags, str(p / 'test.cpp'), '-o', str(p / 'test')], check=True)
        result = subprocess.check_output([str(p / 'test')], text=True)
    args.output.write_text(json.dumps({'reference_ref': args.reference_ref, 'sanitized': args.sanitize,
        'result': result.strip(), 'harness_sha256': hashlib.sha256(code.encode()).hexdigest(),
        'sources_sha256': {k: hashlib.sha256(v.encode()).hexdigest() for k,v in sources.items()}}, indent=2) + '\n')
    print(result.strip())


if __name__ == '__main__':
    main()
