#!/usr/bin/env python3
"""Check extracted COUNT(*) helpers against row iteration, with ASan/UBSan.

Only the surrounding selector interfaces are doubles. Both production helper
bodies and the range popcount implementation are extracted verbatim. This is
an algorithm test; test_aggregate_batch_count_sql.py covers the actual executor.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--cxx', default='c++')
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[3]
    source = (root / 'src/sql/engine/aggregate/ob_aggregate_processor.cpp').read_text()
    start = source.index('uint16_t count_selected_rows(')
    helpers = source[start:source.index('} // namespace', start)]
    source = (root / 'src/share/vector/ob_bit_vector.h').read_text()
    start = source.index('inline int64_t ObBitVectorImpl<WordType>::accumulate_bit_cnt(const int64_t start_idx,')
    bitmap = 'template<typename WordType>\n' + source[start:source.index('template<typename WordType>', start)]
    code = r'''
#include <cstdint>
#include <vector>
#include <random>
#include <iostream>
#include <stdexcept>
#include <algorithm>
template<class WordType> struct ObBitVectorImpl {
  static constexpr int64_t WORD_BITS = 64;
  std::vector<WordType> data_;
  static int64_t popcount64(WordType v) { return __builtin_popcountll(v); }
  int64_t accumulate_bit_cnt(int64_t, int64_t) const;
  bool at(int i) const { return (data_.at(i / 64) >> (i % 64)) & 1; }
};
struct Rows { const ObBitVectorImpl<uint64_t> *skip_; };
struct ObAggregateProcessor {
  struct ObSelector { uint16_t count_; };
  struct ObBatchRowsSlice { const Rows *brs_; uint16_t begin_pos_, end_pos_; };
};
''' + bitmap + helpers + r'''
int main() {
  std::mt19937_64 rng(20261102);
  uint64_t checked = 0;
  const auto verify = [&](const Rows *rows, int begin, int end) {
    const ObAggregateProcessor::ObBatchRowsSlice slice{rows,
      static_cast<uint16_t>(begin), static_cast<uint16_t>(end)};
    uint16_t expected = 0;
    for (int i = begin; i < end; ++i) expected += !rows->skip_->at(i);
    if (count_selected_rows(slice) != expected) throw std::runtime_error("slice count mismatch");
    ++checked;
  };
  // Empty/reversed slices need no bitmap, even at a nonzero word boundary.
  for (int pos : {0, 1, 63, 64, 65, 65535}) {
    verify(nullptr, pos, pos); verify(nullptr, pos, 0);
  }
  for (int size : {1, 2, 7, 63, 64, 65, 127, 128, 129, 255, 256, 257, 1023, 1024, 65535}) {
    for (int pattern = 0; pattern < 8; ++pattern) {
      ObBitVectorImpl<uint64_t> bits; bits.data_.resize((size + 63) / 64);
      for (auto &word : bits.data_) {
        word = pattern == 0 ? 0 : pattern == 1 ? UINT64_MAX
            : pattern == 2 ? UINT64_C(0xaaaaaaaaaaaaaaaa)
            : pattern == 3 ? UINT64_C(0x5555555555555555) : rng();
      }
      Rows rows{&bits};
      if (size < 130) {
        for (int begin = 0; begin <= size; ++begin)
          for (int end = begin; end <= size; ++end) verify(&rows, begin, end);
      } else {
        verify(&rows, 0, size);
        for (int trial = 0; trial < 500; ++trial) {
          int begin = rng() % (size + 1), end = rng() % (size + 1);
          if (begin > end) std::swap(begin, end);
          verify(&rows, begin, end);
        }
      }
    }
  }
  for (int count = 0; count <= 65535; ++count) {
    if (count_selected_rows(ObAggregateProcessor::ObSelector{static_cast<uint16_t>(count)}) != count)
      throw std::runtime_error("explicit selector count mismatch");
    ++checked;
  }
  std::cout << "PASS checks=" << checked << " exact_helper_extraction=true\n";
}
'''
    with tempfile.TemporaryDirectory(prefix='aggregate-count-') as temp:
        src, exe = Path(temp) / 'test.cpp', Path(temp) / 'test'
        src.write_text(code)
        subprocess.run([args.cxx, '-std=c++17', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-fno-omit-frame-pointer', str(src), '-o', str(exe)],
                       check=True)
        result = subprocess.run([str(exe)], text=True, capture_output=True)
    report = dict(exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr,
                  helpers_sha256=hashlib.sha256(helpers.encode()).hexdigest(),
                  bitmap_sha256=hashlib.sha256(bitmap.encode()).hexdigest(),
                  sanitizers='address,undefined')
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    if result.returncode:
        raise SystemExit(result.returncode)


if __name__ == '__main__':
    main()
