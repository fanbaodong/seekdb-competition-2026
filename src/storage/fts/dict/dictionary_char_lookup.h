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

#pragma once

#include <cstdint>
#include "lib/ob_errno.h"

namespace oceanbase
{
namespace storage
{
// Caller-owned scratch for one immutable input character. A CJK step can
// advance several prefixes in the same DAT; encoding that character once is
// sufficient. Never retain this context in a dictionary or across characters.
class DictionaryCharLookup final
{
public:
  DictionaryCharLookup(const char *word, const int64_t length)
      : word_(word), length_(length), count_(0) {}

  template <typename Lookup>
  int find_or_lookup(const void *identity, const char *word, const int64_t length,
                    int32_t &code, Lookup lookup)
  {
    // Accept only the immutable view used to construct this character step.
    // Other views and invalid inputs retain the normal dictionary operation.
    const bool applicable = identity != nullptr && word != nullptr && length > 0
        && word == word_ && length == length_;
    if (applicable) {
      for (int64_t i = 0; i < count_; ++i) {
        if (entries_[i].identity_ == identity) {
          if (entries_[i].result_ == common::OB_SUCCESS) {
            code = entries_[i].code_;
          }
          return entries_[i].result_;
        }
      }
    }
    const int result = lookup();
    if (applicable && count_ < CAPACITY
        && (result == common::OB_SUCCESS || result == common::OB_ENTRY_NOT_EXIST)) {
      Entry &entry = entries_[count_++];
      entry.identity_ = identity;
      entry.result_ = result;
      entry.code_ = result == common::OB_SUCCESS ? code : 0;
    }
    return result;
  }

private:
  static constexpr int64_t CAPACITY = 4;
  struct Entry {
    const void *identity_;
    int32_t code_;
    int result_;
  };
  const char *word_;
  int64_t length_;
  int64_t count_;
  Entry entries_[CAPACITY];
  DictionaryCharLookup(const DictionaryCharLookup &) = delete;
  DictionaryCharLookup &operator=(const DictionaryCharLookup &) = delete;
};
} // namespace storage
} // namespace oceanbase
