#pragma once
#include <cstddef>
#include <new>
#include <string>

namespace input_buffer_reclaim {
// Per-input-stream history, independent of SQL, operation names and payloads.
class State {
  unsigned consecutive_short_ = 0;
 public:
  // Call AFTER a successful getline, BEFORE making any view of this request.
  // Views belonging to the preceding loop iteration must already be destroyed.
  bool after_read(std::string& line) noexcept {
    const std::size_t capacity = line.capacity();
    if (capacity < 64 * 1024 || line.size() > capacity / 16) {
      consecutive_short_ = 0;
      return false;
    }
    if (++consecutive_short_ < 3) return false;
    // Reset before allocation. A failed attempt retries only after three more
    // qualifying requests, avoiding repeated allocation failures on every read.
    consecutive_short_ = 0;
    try {
      std::string small(line);
      if (small.capacity() >= capacity) return false;
      line.swap(small);
      return true;
    } catch (const std::bad_alloc&) {
      // Construction failed before swap: bytes, pointer and capacity are intact.
      return false;
    }
  }
};
}
