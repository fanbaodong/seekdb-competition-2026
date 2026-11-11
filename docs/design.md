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
- Startup validates frame boundaries and hashes, replays only complete committed
  groups, and truncates an incomplete/uncommitted suffix. It does not modify the
  committed prefix. File creation also synchronizes the parent directory.
- Row payloads remain in the mapped file; a `std::map` primary-key index stores
  offsets. There is no full vector copy resident in the engine. File pages can be
  reclaimed under cgroup memory pressure. One process holds an exclusive file lock.
- L2 computes differences and sums in double over stored float32 values. Runtime
  AVX2 dispatch uses an SSE2 fallback. No `-ffast-math`, approximate search, FMA
  contraction, external vector library or precomputed query answers are used.
- WHERE is evaluated before candidate selection. A bounded heap retains K
  candidates, ordered by distance (or ordinary key) and primary key. The result
  reports Euclidean distance. Index declarations are persisted metadata; queries
  still use exact scanning and therefore always reflect current visible records.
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
