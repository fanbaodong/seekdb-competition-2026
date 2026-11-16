# Core design and current limits

The core is independent of transport. `tools/stdio_runner.cpp` implements the
official JSONL protocol from upstream commit
`f4d4e26653af823a7601668802f80e374ad6643c` (2026-11-10).

- `parser.cpp` parses a complete statement into typed commands. Trailing SQL,
  unsupported expressions and malformed literals fail before execution.
- `records.mvdb` stores a file version header and length/hash-protected append
  frames for schema, row replacement, row deletion, index metadata and commit.
  Integers and lengths are little endian; float32 bytes use Linux x86_64 layout.
- A transaction accumulates changes plus an undo trail. Successful statements
  are immediately visible in the current session. Failure rolls back only that
  statement's changes and truncates its suffix. ROLLBACK reverts the whole
  transaction. Commit appends a marker and calls `fdatasync` before success.
  Rows are mapped at statement completion. The commit-only marker needs no
  remapping for queries; recovery and truncation still map the complete file.
  INSERT encodes directly into the log buffer, fills length/hash only after the
  complete frame is constructed and retains the same statement-start rollback
  boundary. New databases use the lossless MVDB0007 vector representation;
  existing MVDB0001/MVDB0005/MVDB0006 files retain their original representation.
  Commit synchronization is unchanged. See [storage format](storage-format-v7.md).
- Startup validates frame boundaries and hashes, replays only complete committed
  groups, and truncates an incomplete/uncommitted suffix. It does not modify the
  committed prefix. File creation also synchronizes the parent directory.
- Row payloads remain in the mapped file; the adaptive primary-key index stores
  offsets. Full-vector payloads remain mapped; the new codec retains at most
  one decoded 16 KiB vector. File pages can be
  reclaimed under cgroup memory pressure. One process holds an exclusive file lock.
- Admitted L2 candidates and final ordering use the original double kernel over
  stored float32 values. For ascending queries with 32–4096 dimensions, an AVX2 or SSE2
  float32 screen can reject only candidates outside a conservative relative and
  absolute error bound. Overflow, close candidates and unsupported paths use
  double. Runtime AVX2 dispatch retains the SSE2 fallback. No `-ffast-math`,
  approximate search, FMA contraction or external vector library is used. See
  [the rejection bound](numeric-screen.md).
  The 128-dimensional AVX2 screen has a fixed loop bound for compiler unrolling;
  its accumulation order and conservative rejection bound are unchanged.
- A bounded 4-bit interval index can reject candidates using integer SIMD LUT
  sums. It contains conservative coordinate intervals, not query answers. It is
  limited to 1 MiB including row/group metadata and to supported dimensions and
  offsets. Reused ordinary equality columns can share grouped layouts. Final
  candidates still use the original double comparator. A weak first probe
  discards its partial heap, releases the index, and runs the original
  candidate scan. That table remains on the original path until a visibility change;
  unrelated tables are independent. See [the full bound and fallback](q4-screen.md).
- Eligible positive planar vectors share their mapped high-byte plane with the
  Q7 screen, avoiding a duplicate coordinate-code array. Per-row source residuals
  include all low bytes and fractional bits, with outward numerical bounds. Four-row
  AVX-VNNI screening and bounded prefetch keep exact final distance/primary-key
  ordering. Ineligible CPUs, layouts or scales retain the original paths; mutation
  invalidation occurs before remapping. Non-direct seven-bit Q7 codes also use
  a fused distance/radius routine when AVX-VNNI is available, with the original
  codes, residuals, AVX2 fallback and scalar tails. This adds no format or precision
  change. See [v7 storage and screening](storage-format-v7.md).
- WHERE is evaluated before candidate selection. A bounded heap retains K
  candidates, ordered by distance (or ordinary key) and primary key. The result
  reports Euclidean distance. Index declarations are persisted metadata; queries
  still use exact scanning and therefore always reflect current visible records.
- Scalar filters compare mapped integer/string bytes without allocating a Value
  per predicate. Distance selection uses a numeric candidate heap. A bounded LRU
  stores contiguous visible row offsets for repeated table/predicate combinations: first
  occurrence registers a probation entry, second occurrence builds the list.
  There are at most 16 entries and 1 MiB of retained candidate capacity, with
  bounded predicate metadata. Every non-SELECT execution invalidates all entries
  before changes, including transaction boundaries and failed writes. The cache
  contains no vectors or query answers and does not alter persistent storage.
  Each cached candidate is 16 bytes (64-bit primary key, two 32-bit offsets),
  sorted by vector offset to scan in physical log order. Final output still uses
  the distance/primary-key total order. Persistent/map offsets remain 64-bit;
  files beyond UINT32_MAX bytes bypass the compact cache before any cast.
  Tables over 65,536 rows use the streaming scan on x86_64. Filtered construction
  counts matches before allocating exactly the needed list, avoiding a full-table
  temporary and shrink-to-fit copy. A new list can occupy at most 1 MiB before
  old entries are evicted; these index limits are not a total cgroup memory bound.
- The lexer copies an unescaped quoted span in one operation and retains the
  existing scanner for doubled quotes/escapes. Escape searches are bounded to the
  current span. Floating literals use `from_chars`, with the previous `strtod`
  path for out-of-range conversion so finite subnormal/underflow behavior stays
  intact. Nonfinite values remain rejected.
- The ordinary `parse_sql` API retains ownership of all values. The separate
  immediate-execution INSERT parser may borrow unescaped text spans from the
  live request; escaped text remains owned. It validates the complete syntax
  before execution. Borrowed values are consumed synchronously into durable row
  frames and never escape into tables, undo records or later requests. Both write
  entry points invalidate the same scan/Q4 state before changing visibility.
- The vendored JSON callback parser moves its completed string token into the
  DOM, avoiding a second large SQL-string copy. The parser still validates UTF-8,
  nesting depth, duplicate keys, number grammar and trailing content. See
  `third_party/README.md` for the one-line patch and source hashes.
- Vector normalization reads the input by const reference and reserves a bounded
  initial result capacity; it avoids an intermediate copy of the quoted vector.
  Common vector numbers use a single `from_chars` scan. Uncommon syntax or
  numeric boundaries use the original parser, releasing the partial fast-path
  vector first. Normal returns move the vector without a conditional-expression
  copy. Differential checks cover syntax errors, negative zero and underflow.
- Ordinary quoted query vectors parse directly from character spans without
  allocating a token string per coordinate. Uncommon syntax, comments and numeric
  boundaries fall back to the original parser, preserving its accepted grammar
  and errors. This adds no query-result cache.
- `query()` streams rows through callbacks. Unordered scans and primary-key
  ascending/descending order do not retain output rows. `execute(Select)` is a
  convenience materializing API used by bounded tests/benchmarks. Callbacks must
  not reenter or mutate the same engine.

## Explicit remaining limits

The primary-key metadata and transaction undo trail grow with row/change count.
This is not yet an on-disk B-tree with a fixed memory cap. Non-primary ORDER BY
without LIMIT retains all candidate keys, and there is no external merge sort.
The append log has no checkpoint/compaction, so long update-heavy histories grow
and recovery replays historical records. The resource test demonstrates a large
vector payload under a small memory cap, not every possible oversized workload.

BIGINT uses integer literals without implicit decimal/string conversion. The
prose does not freeze every coercion rule. The JSONL adapter accepts exact/ann,
uses exact search for both, preserves request ids, and implements shutdown/EOF
rollback before exit. Official public `error_codes` is currently empty; failures
return stable nonempty internal error names as accepted by the public driver.
The actual 20 public cases pass; no hidden-case or formal performance result is
claimed. Full platform results must still be verified against the submitted SHA.
