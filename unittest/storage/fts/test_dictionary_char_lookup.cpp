/*
 * Copyright (c) 2025 OceanBase.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

#include "storage/fts/dict/dictionary_char_lookup.h"
#include <array>
#include <cassert>
#include <iostream>
#include <thread>
#include <vector>
using oceanbase::storage::DictionaryCharLookup;
using namespace oceanbase::common;

static void check_context()
{
  const char ch[] = "x";
  const char different_view[] = "x";
  const int owners[9] = {};
  DictionaryCharLookup ctx(ch, 1);
  int calls = 0;
  int32_t code = -1;
  auto lookup = [&](int owner, int answer, int status = OB_SUCCESS) {
    return ctx.find_or_lookup(&owners[owner], ch, 1, code, [&] {
      ++calls; code = answer; return status;
    });
  };
  // Several active prefixes can share a DAT, while another range gives the
  // same input character a different code or has no such character at all.
  assert(lookup(0, 17) == OB_SUCCESS && code == 17);
  assert(lookup(0, 999) == OB_SUCCESS && code == 17 && calls == 1);
  assert(lookup(1, 29) == OB_SUCCESS && code == 29 && calls == 2);
  assert(lookup(0, 999) == OB_SUCCESS && code == 17 && calls == 2);
  assert(lookup(2, 0, OB_ENTRY_NOT_EXIST) == OB_ENTRY_NOT_EXIST && calls == 3);
  assert(lookup(2, 99) == OB_ENTRY_NOT_EXIST && calls == 3);
  // Only SUCCESS and NOT_FOUND may be reused. Transient errors must retry.
  assert(lookup(3, 0, OB_NOT_INIT) == OB_NOT_INIT && calls == 4);
  assert(lookup(3, 37) == OB_SUCCESS && code == 37 && calls == 5);
  assert(lookup(3, 999) == OB_SUCCESS && code == 37 && calls == 5);
  // Four entries are now occupied; uncached owners continue normally.
  assert(lookup(4, 41) == OB_SUCCESS && code == 41 && calls == 6);
  assert(lookup(4, 43) == OB_SUCCESS && code == 43 && calls == 7);
  // An unrelated character/view must never reuse this step's lookup.
  auto separate_view = [&] {
    return ctx.find_or_lookup(&owners[0], different_view, 1, code, [&] {
      ++calls; code = 53; return OB_SUCCESS;
    });
  };
  assert(separate_view() == OB_SUCCESS && code == 53 && calls == 8);
  assert(separate_view() == OB_SUCCESS && code == 53 && calls == 9);
  // A subsequent step gets a new context even when an input buffer is reused.
  DictionaryCharLookup next(ch, 1);
  assert(next.find_or_lookup(&owners[0], ch, 1, code, [&] {
    ++calls; code = 61; return OB_SUCCESS;
  }) == OB_SUCCESS && code == 61 && calls == 10);
  // Arbitrary bytes are opaque; do not normalize, decode, or alias encodings.
  const char invalid[] = {static_cast<char>(0xc0), static_cast<char>(0x80)};
  DictionaryCharLookup malformed(invalid, 2);
  int misses = 0;
  for (int i = 0; i < 2; ++i) {
    assert(malformed.find_or_lookup(&owners[0], invalid, 2, code, [&] {
      ++misses; return OB_ENTRY_NOT_EXIST;
    }) == OB_ENTRY_NOT_EXIST);
  }
  assert(misses == 1);
  DictionaryCharLookup null_input(nullptr, 1);
  int invalid_calls = 0;
  for (int i = 0; i < 2; ++i) {
    assert(null_input.find_or_lookup(&owners[0], nullptr, 1, code, [&] {
      ++invalid_calls; return OB_INVALID_ARGUMENT;
    }) == OB_INVALID_ARGUMENT);
  }
  assert(invalid_calls == 2);
}

int main()
{
  check_context();
  // Immutable owner identities may be shared; all lookup state stays local.
  static const std::array<int, 2> owners = {71, 83};
  std::vector<std::thread> threads;
  for (int t = 0; t < 8; ++t) {
    threads.emplace_back([t] {
      const char ch = static_cast<char>('a' + t);
      for (int n = 0; n < 2000; ++n) {
        DictionaryCharLookup ctx(&ch, 1);
        int32_t code = 0;
        int calls = 0;
        for (int repeat = 0; repeat < 5; ++repeat) {
          for (int range = 0; range < 2; ++range) {
            assert(ctx.find_or_lookup(&owners[range], &ch, 1, code, [&] {
              ++calls; code = owners[range] + t; return OB_SUCCESS;
            }) == OB_SUCCESS);
            assert(code == owners[range] + t);
          }
        }
        assert(calls == 2);
      }
    });
  }
  for (auto &thread : threads) thread.join();
  std::cout << "PASS: identity, missing codes, error retry, bounded fallback, view isolation and 16000 concurrent contexts\n";
}
