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

#define USING_LOG_PREFIX STORAGE_FTS

#include "storage/fts/dict/ob_ft_dat_dict.h"

#include "lib/utility/alloc_assist.h"
#include "lib/alloc/alloc_struct.h"
#include "lib/allocator/ob_allocator.h"
#include "lib/allocator/page_arena.h"
#include "lib/list/ob_list.h"
#include "lib/oblog/ob_log_module.h"
#include "lib/utility/ob_macro_utils.h"
#include "share/rc/ob_server_runtime.h"
#include "storage/fts/dict/ob_ft_trie.h"
namespace oceanbase
{
namespace storage
{
namespace
{
// Character maps are built and consumed inside one process. The same hash is
// used for insertion, lookup and compaction; dictionary codes stay unchanged.
// Pack common UTF-8/UTF-16 characters without overreading unaligned input.
OB_INLINE uint64_t hash_dictionary_character(const ObString &key)
{
  uint32_t packed = 0;
  uint16_t first = 0;
  switch (key.length()) {
  case 1: packed = static_cast<unsigned char>(key.ptr()[0]); break;
  case 2: MEMCPY(&first, key.ptr(), 2); packed = first; break;
  case 3:
    MEMCPY(&first, key.ptr(), 2);
    packed = first | (static_cast<uint32_t>(static_cast<unsigned char>(key.ptr()[2])) << 16);
    break;
  case 4: MEMCPY(&packed, key.ptr(), 4); break;
  default: return key.hash();
  }
  // Mix length along with bytes; equality still checks the complete original key.
  const uint32_t input = packed ^ (static_cast<uint32_t>(key.length()) * 0x9e3779b9U);
  // Use the high half of a multiplicative hash: low UTF-8 continuation bits
  // alone are not well distributed for a power-of-two table. Insertion and
  // lookup share this function; stored character codes are independent of it.
  return (static_cast<uint64_t>(input) * UINT64_C(0x9e3779b97f4a7c15)) >> 32;
}
} // namespace

template <typename DATA_TYPE>
int ObFTDATBuilder<DATA_TYPE>::init(ObFTTrie<DATA_TYPE> &trie)
{
  int ret = OB_SUCCESS;
  if (IS_INIT) {
    ret = OB_INIT_TWICE;
  } else {
    size_t map_size = ObArrayHashMap::estimate_size(trie.node_num());
    size_t array_size = trie.node_num() * 6; // by experience.
    size_t base_size = array_size * sizeof(int32_t);
    size_t check_size = base_size;
    size_t total_size = sizeof(ObFTDAT) + map_size + base_size + check_size;

    if (OB_ISNULL(dat_ = static_cast<ObFTDAT *>(alloc_.alloc(total_size)))) {
      ret = OB_ALLOCATE_MEMORY_FAILED;
    } else {
      memset(dat_, 0, total_size);
      dat_->mem_block_size_ = total_size;
      dat_->array_size_ = array_size;
      dat_->base_offset_ = map_size;
      dat_->check_offset_ = dat_->base_offset_ + base_size;
      map_ = dat_->get_map();
      if (OB_FAIL(map_->init(trie.node_num()))) {
      }
    }
  }
  return ret;
}

template <typename DATA_TYPE>
int ObFTDATBuilder<DATA_TYPE>::build_from_trie(ObFTTrie<DATA_TYPE> &trie)
{
  typedef typename ObFTTrieNode<DATA_TYPE>::NodeIndex NodeIndex;

  int ret = OB_SUCCESS;
  if (OB_ISNULL(dat_) || OB_ISNULL(dat_->buff)) {
    ret = OB_ERR_UNEXPECTED;
  } else {
    int32_t *base = reinterpret_cast<int32_t *>(dat_->buff + dat_->base_offset_);
    int32_t *check = reinterpret_cast<int32_t *>(dat_->buff + dat_->check_offset_);
    base[ObFTDAT::FIRST_INDEX] = 1;
    ObArenaAllocator alloc(lib::ObMemAttr("Tmp dfs"));
    ObList<ObFTTrieNode<DATA_TYPE> *, ObIAllocator> dfs_queue(alloc);

    // Start to build the DAT.
    trie.root()->dat_build_info_.state_index_ = ObFTDAT::FIRST_BASE;
    dfs_queue.push_back(trie.root());

    int next_base_offset = 0;
    int level = 1;

    while (OB_SUCC(ret) && !dfs_queue.empty()) {
      ObFTTrieNode<DATA_TYPE> *node = dfs_queue.get_first();
      dfs_queue.pop_front();

      int rootIdx = node->dat_build_info_.state_index_;

      // mark as leaf
      if (node->is_leaf_) {
        base[rootIdx] = -1;
      }

      if (level != node->dat_build_info_.level_) {
        level = node->dat_build_info_.level_;
        next_base_offset = 0;
      }

      if (node->is_empty()) {
        // nothing
      } else {
        int try_base = 1;
        try_base += next_base_offset;
        int start = try_base;
        bool need_code = true;
        int try_step = 1;

        for (; try_base < dat_->array_size_; try_base += try_step) {
          bool conflict = false;

          if (node->is_empty()) {
          } else {
            for (typename ObList<NodeIndex, ObIAllocator>::iterator iter = node->children_->begin();
                 iter != node->children_->end();
                 ++iter) {
              ObFTWordCode child_code;
              NodeIndex &child_index = *iter;
              if (need_code) {
                if (OB_FAIL(encode(child_index.word_.get_word(), child_code, true))) {
                  LOG_WARN("Failed to encode");
                  break;
                }
                child_index.child_->dat_build_info_.code_ = child_code;
              }
              child_code = child_index.child_->dat_build_info_.code_;
              if (check[try_base + child_code] != 0) {
                conflict = true;
                // The first attempt must still assign codes to every child.
                // Later attempts only test occupied slots; one collision is
                // enough to reject this base without visiting other children.
                if (!need_code) {
                  break;
                }
              }
            }
          }

          if (OB_FAIL(ret)) {
          } else {
            need_code = false;

            if (!conflict) {
              if (node->is_leaf_) {
                base[rootIdx] = -try_base;
              } else {
                base[rootIdx] = try_base;
              }
              break;
            }
            try_step = MAX(1, (try_base - start) / 20);
          }
        }

        if (OB_FAIL(ret) || try_base >= dat_->array_size_) {
          break;
        } else {
          // try_average_.add(try_base + 1 - start);
          if (try_base - start > 100) {
            next_base_offset += try_base - start;
          }

          if (node->is_empty()) {
          } else {
            for (typename ObList<NodeIndex, ObIAllocator>::iterator iter = node->children_->begin();
                 iter != node->children_->end();
                 iter++) {
              typename ObFTTrieNode<DATA_TYPE>::NodeIndex &child_index = *iter;
              int my_index = abs(try_base) + child_index.child_->dat_build_info_.code_;
              // max_used = MAX(max_used, my_index);

              if (my_index >= dat_->array_size_) {
                expand();
                base = reinterpret_cast<int32_t *>(dat_->buff + dat_->base_offset_);
                check = reinterpret_cast<int32_t *>(dat_->buff + dat_->check_offset_);
              }
              child_index.child_->dat_build_info_.state_index_ = my_index;
              check[my_index] = rootIdx;
              dfs_queue.push_back(child_index.child_);
            }
          }
        }
      }

    } // while

    if (OB_FAIL(ret)) {
      // already logged
    } else if (OB_FAIL(trie.get_start_word(dat_->start_word_))) {
    } else if (OB_FAIL(trie.get_end_word(dat_->end_word_))) {
    } else if (OB_FAIL(compact_code_map())) {
    } else {
      compact_state_arrays();
    }
    LOG_INFO("build dat finished", K(dat_->start_word_.get_word()), K(dat_->end_word_.get_word()));

    dfs_queue.reset();
    alloc.reset();
  }

  return ret;
}

template <typename DATA_TYPE>
int ObFTDATBuilder<DATA_TYPE>::compact_code_map()
{
  int ret = OB_SUCCESS;
  // The construction map is sized by trie nodes, but contains only distinct
  // characters. Repeated prefixes can make the original map much larger than
  // its working set. Keep at most a half-full, power-of-two map for readers.
  size_t capacity = 128;
  const size_t char_count = map_->size();
  while (capacity / 2 < char_count && capacity < map_->capacity()) {
    capacity *= 2;
  }
  const size_t old_map_size = dat_->base_offset_;
  const size_t new_map_size = sizeof(ObArrayHashMap::Header)
                              + capacity * sizeof(ObArrayHashMap::Entry);
  if (new_map_size < old_map_size) {
    ObArenaAllocator scratch_alloc(lib::ObMemAttr("FTCharMap"));
    ObArrayHashMap *compact_map = static_cast<ObArrayHashMap *>(scratch_alloc.alloc(new_map_size));
    if (OB_ISNULL(compact_map)) {
      // Compaction is optional. The existing dictionary is already complete.
      LOG_WARN("cannot allocate compact character map; retain construction map");
    } else if (OB_FAIL(map_->rehash_into(*compact_map, capacity))) {
      LOG_WARN("failed to compact dictionary character map", K(ret));
    } else {
      const size_t saved_bytes = old_map_size - new_map_size;
      const size_t tail_size = dat_->mem_block_size_ - sizeof(ObFTDAT) - old_map_size;
      // No reader sees this builder-owned buffer yet. All character codes and
      // base/check entries remain unchanged; only their byte offsets move.
      MEMMOVE(dat_->buff + new_map_size, dat_->buff + old_map_size, tail_size);
      MEMCPY(dat_->buff, compact_map, new_map_size);
      dat_->base_offset_ = new_map_size;
      dat_->check_offset_ -= saved_bytes;
      if (dat_->data_index_offset_ != 0) {
        dat_->data_index_offset_ -= saved_bytes;
      }
      if (dat_->data_offset_ != 0) {
        dat_->data_offset_ -= saved_bytes;
      }
      dat_->mem_block_size_ -= saved_bytes;
    }
  }
  return ret;
}

template <typename DATA_TYPE>
void ObFTDATBuilder<DATA_TYPE>::compact_state_arrays()
{
  // The builder reserves six states per trie node. Only the populated prefix
  // needs to be published in the immutable dictionary cache. A failed edge
  // lookup also reads check[abs(base[state]) + code], so retain that entire
  // transition envelope, not just the last occupied state.
  if (0 == dat_->data_index_offset_ && 0 == dat_->data_offset_) {
    const size_t old_size = dat_->array_size_;
    const int32_t *base = reinterpret_cast<const int32_t *>(dat_->buff + dat_->base_offset_);
    const int32_t *check = reinterpret_cast<const int32_t *>(dat_->buff + dat_->check_offset_);
    size_t required = ObFTDAT::FIRST_INDEX + 1;
    size_t largest_base = 1;
    for (size_t i = 0; i < old_size; ++i) {
      if (0 != base[i] || 0 != check[i]) {
        required = MAX(required, i + 1);
        const int64_t value = base[i];
        largest_base = MAX(largest_base, static_cast<size_t>(value < 0 ? -value : value));
      }
    }
    // Codes allocated by this builder range from 1 to next_code_ - 1.
    required = MAX(required, largest_base + static_cast<size_t>(next_code_));
    const size_t new_size = (required + 63) / 64 * 64;
    if (new_size < old_size) {
      const size_t saved_per_array = (old_size - new_size) * sizeof(int32_t);
      const size_t new_check_offset = dat_->check_offset_ - saved_per_array;
      MEMMOVE(dat_->buff + new_check_offset, check, new_size * sizeof(int32_t));
      dat_->check_offset_ = new_check_offset;
      dat_->array_size_ = new_size;
      dat_->mem_block_size_ -= 2 * saved_per_array;
      LOG_INFO("compacted immutable dictionary state arrays", K(old_size), K(new_size));
    }
  }
}

template <typename DATA_TYPE>
int ObFTDATBuilder<DATA_TYPE>::expand()
{
  int ret = OB_SUCCESS;
  size_t array_size = dat_->array_size_;
  size_t base_inc = array_size * sizeof(int32_t);
  size_t check_inc = array_size * sizeof(int32_t);
  size_t buffer_size = dat_->mem_block_size_ + base_inc + check_inc;

  ObFTDAT *new_dat = nullptr;
  if (OB_ISNULL(new_dat = static_cast<ObFTDAT *>(alloc_.alloc(buffer_size)))) {
    ret = OB_ALLOCATE_MEMORY_FAILED;
  } else {
    memset(new_dat, 0, buffer_size);
    new_dat->mem_block_size_ = buffer_size;
    new_dat->array_size_ = array_size * 2;
    new_dat->base_offset_ = dat_->base_offset_;
    new_dat->check_offset_ = dat_->check_offset_ + base_inc;
    // map and base
    MEMCPY(new_dat->buff, dat_->buff, dat_->check_offset_ - 0);
    // check
    size_t check_size = array_size * sizeof(int32_t);
    MEMCPY(new_dat->buff + new_dat->check_offset_, dat_->buff + dat_->check_offset_, check_size);
    alloc_.free(dat_);
    dat_ = new_dat;
    map_ = dat_->get_map();
  }
  return ret;
}

template <typename DATA_TYPE>
int ObFTDATBuilder<DATA_TYPE>::encode(const ObString &word, ObFTWordCode &code, bool add)
{
  int ret = OB_SUCCESS;
  ObFTWordCode code_value;
  ObFTSingleWord single_word;
  single_word.set_word(word.ptr(), word.length());
  ret = map_->find(single_word, code);
  if (OB_ENTRY_NOT_EXIST == ret) {
    if (add) {
      code = next_code_++;
      ret = map_->insert(word, code);
      if (OB_SUCCESS != ret) {
      }
    } else {
      // do nothing
    }
  } else {
    // nothing
  }
  return ret;
}


template class ObFTDATBuilder<void>;
template class ObFTDATReader<void>;

ObArrayHashMap *ObFTDAT::get_map() { return reinterpret_cast<ObArrayHashMap *>(buff); }

int ObArrayHashMap::find(const ObFTSingleWord &word, ObFTWordCode &code) const
{
  return find(word.get_word(), code);
}

int ObArrayHashMap::find(const ObString &word, ObFTWordCode &code) const
{
  int ret = OB_ENTRY_NOT_EXIST;
  const uint64_t hash = hash_dictionary_character(word);
  const uint64_t capacity = header_.capacity_;
  if (OB_UNLIKELY(capacity == 0)) {
    return OB_NOT_INIT;
  }
  const bool power_of_two = (capacity & (capacity - 1)) == 0;
  uint64_t index = power_of_two ? hash & (capacity - 1) : hash % capacity;
#if (defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__) || defined(_WIN32)
  if (power_of_two && word.length() >= 1 && word.length() <= 4) {
    // Compact character maps use power-of-two capacities. Select this layout
    // once, outside the probe loop, and compare the significant bytes with a
    // single unaligned-safe word load. Every stored key owns MAX_MB_LEN bytes;
    // input keys are copied with their exact length and never overread.
    static_assert(ObCharset::MAX_MB_LEN >= sizeof(uint32_t));
    uint32_t input = 0;
    switch (word.length()) {
      case 1: MEMCPY(&input, word.ptr(), 1); break;
      case 2: MEMCPY(&input, word.ptr(), 2); break;
      case 3: MEMCPY(&input, word.ptr(), 3); break;
      case 4: MEMCPY(&input, word.ptr(), 4); break;
    }
    const uint32_t mask = UINT32_MAX >> ((4 - word.length()) * 8);
    for (uint64_t probes = 0; probes < capacity && header_.data[index].used; ++probes) {
      const Entry &entry = header_.data[index];
      uint32_t stored = 0;
      MEMCPY(&stored, entry.word.word, sizeof(stored));
      if (entry.word.word_len == word.length() && (stored & mask) == input) {
        code = entry.code;
        return OB_SUCCESS;
      }
      index = (index + 3) & (capacity - 1);
    }
    return OB_ENTRY_NOT_EXIST;
  }
#endif
  for (uint64_t probes = 0; probes < capacity && header_.data[index].used; ++probes) {
    const ObFTSingleWord &stored = header_.data[index].word;
    bool equal = stored.word_len == word.length();
    if (equal) {
      // Dictionary keys are usually one UTF-8 character. Constant copy sizes
      // let the compiler compare unaligned bytes without a libc call. Keep
      // the exact length check and the full comparison for other encodings.
      switch (word.length()) {
        case 0: break;
        case 1: equal = stored.word[0] == word.ptr()[0]; break;
        case 2: equal = MEMCMP(stored.word, word.ptr(), 2) == 0; break;
        case 3: equal = MEMCMP(stored.word, word.ptr(), 3) == 0; break;
        case 4: equal = MEMCMP(stored.word, word.ptr(), 4) == 0; break;
        default: equal = MEMCMP(stored.word, word.ptr(), word.length()) == 0; break;
      }
    }
    if (equal) {
      code = header_.data[index].code;
      ret = OB_SUCCESS;
      break;
    } else {
      if (power_of_two) {
        index = (index + 3) & (capacity - 1);
      } else {
        index += 3;
        if (index >= capacity) index -= capacity;
      }
    }
  }
  return ret;
}

int ObArrayHashMap::insert(const ObString &key, ObFTWordCode code)
{
  int ret = OB_SIZE_OVERFLOW;
  const uint64_t hash = hash_dictionary_character(key);
  const uint64_t capacity = header_.capacity_;
  if (OB_UNLIKELY(capacity == 0)) {
    return OB_NOT_INIT;
  }
  const bool power_of_two = (capacity & (capacity - 1)) == 0;
  uint64_t index = power_of_two ? hash & (capacity - 1) : hash % capacity;
  for (uint64_t probes = 0; probes < capacity; ++probes) {
    if (!header_.data[index].used) {
      if (OB_FAIL(header_.data[index].word.set_word(key.ptr(), key.length()))) {
      } else {
        header_.data[index].code = code;
        header_.data[index].used = true;
        header_.count_++;
      }
      break;
    }
    if (power_of_two) {
      index = (index + 3) & (capacity - 1);
    } else {
      index += 3;
      if (index >= capacity) index -= capacity;
    }
  }
  return ret;
}

int ObArrayHashMap::rehash_into(ObArrayHashMap &target, size_t capacity) const
{
  int ret = OB_SUCCESS;
  const size_t buffer_size = sizeof(Header) + capacity * sizeof(Entry);
  if (OB_UNLIKELY(&target == this || capacity <= header_.count_
                  || capacity > UINT32_MAX || buffer_size > UINT32_MAX)) {
    ret = OB_INVALID_ARGUMENT;
  } else {
    MEMSET(&target, 0, buffer_size);
    target.header_.buffer_size_ = buffer_size;
    target.header_.capacity_ = capacity;
    for (size_t i = 0; OB_SUCC(ret) && i < header_.capacity_; ++i) {
      if (header_.data[i].used
          && OB_FAIL(target.insert(header_.data[i].word.get_word(), header_.data[i].code))) {
      }
    }
  }
  return ret;
}

int ObArrayHashMap::init(size_t word_num)
{
  int ret = OB_SUCCESS;
  size_t capacity = estimate_capacity(word_num);
  size_t size = estimate_size(word_num);

  memset(this, 0, size);
  header_.buffer_size_ = size;
  header_.capacity_ = capacity;
  header_.count_ = 0;
  return OB_SUCCESS;
}

size_t ObArrayHashMap::estimate_size(size_t word_num)
{
  size_t capacity = estimate_capacity(word_num);
  size_t size = sizeof(Header) + capacity * sizeof(Entry);
  return size;
}

size_t ObArrayHashMap::estimate_capacity(size_t word_num)
{
  constexpr size_t MIN_CAPACITY = 101;                   // prime
  size_t capacity = MAX(word_num * 4 / 3, MIN_CAPACITY); // 75%
  return capacity;
}
} //  namespace storage
} //  namespace oceanbase
