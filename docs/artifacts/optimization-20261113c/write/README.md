# 2026-11-13 additional write-path experiments

These four new experiments start from immutable commit `65528018bb2a5f761a317fe764f75a4b17d8fdc3`. They do not reuse earlier experiment counts. No participant answers were used to choose or implement optimizations. Results are local measurements, not official scores.

All variants use GCC 13.3, `-O3`, the same parser, dimensions 128, 10,000 rows, 100-row committed batches, and 1,000 queries (half filtered). Seeds are 8361, 8362 and 8363. Ordering reverses on the middle seed. Other agents suspended compilation and performance work during these measurements. `fdatasync` remains mandatory on every commit. The benchmark independently verifies full float32 row contents after restart and all query results against full-sort truth outside timing.

| Experiment | Change | Median write seconds | Median execute-only seconds | Decision |
| --- | --- | ---: | ---: | --- |
| Baseline | 6552801 | 0.646798 | 0.067045 | Reference |
| W1 | Reuse normalized Row and row payload allocation across one INSERT | 0.655359 | 0.073380 | Reject; no measured gain |
| W2 | Encode each row directly into framed log buffer, avoiding separate payload allocation/copy | 0.588610 | 0.051396 | Combine and retest |
| W3 | INSERT-only undo plus hinted map insertion and hash-set batch duplicate detection | 0.670868 | 0.070508 | Reject; slower |
| W4 | Parse a vector number once with from_chars, preserving legacy fallback for exceptional syntax and range | 0.619067 | 0.055044 | Combine and retest |

The W2 total-time improvement includes a fluctuating commit-sync component: baseline commit median 0.567192 s, W2 0.527985 s. It is therefore not evidence that eliminating a payload copy alone saves 9 percent of end-to-end time. W4 commit median is 0.557351 s. Both need the independent combination retest. Every variant produces 5,650,782 data-file bytes. These are logical file bytes, not physical cgroup I/O.

`context.json` binds each variant to its full source hash. `results.json` keeps all 15 raw records, including slower observations. Each variant also passed 19,480 core assertions. `vector-text-differential.json` records W4's 211,156 comparisons against the unchanged legacy parser, including malformed values, exponents beyond range, signed zero, float32 boundaries and arbitrary finite float bit patterns. Error codes and stored float32 bytes must agree.

W2 preserves `MVDB0001`, the original frame header, FNV hash and commit marker. Its header and payload are assembled in the buffered vector, then length/hash are filled and `end` advances. Only complete frames trigger the 1 MiB buffer write. Any caught statement failure still invokes `truncate(statement_start)` and clears the buffer, including frames already flushed earlier in a large statement. A SIGKILL cannot execute that cleanup; restart still ignores/truncates frames after the last durable commit marker. No successful commit response precedes `fdatasync`.

`large_insert_atomic.cpp` adds a 5,000-row, 128-dimensional INSERT with a duplicate at the end after multiple buffer flushes, retention of an earlier successful statement within the same transaction, commit/restart comparison of all float32 bytes, explicit rollback, and a single 2 MiB VARCHAR frame. `run_combo.py` builds W2+W4, runs these checks and repeats three fresh-seed baseline/combined pairs. It also requires complete on-disk logs to be byte-identical for each seed. Full production-image crash verification remains the release validation's responsibility.

## Initial combination result (superseded by refined-candidate retest)

All combination checks passed. Seeds 8391–8393 produced the following medians:

| Metric | Baseline | W2+W4 |
| --- | ---: | ---: |
| Complete core write (seconds) | 0.633671 | 0.554639 |
| INSERT execution (seconds) | 0.060867 | 0.051839 |
| COMMIT (seconds) | 0.560231 | 0.503173 |
| Complete core query (seconds) | 0.091735 | 0.093383 |
| Data-file bytes | 5,650,782 | 5,650,782 |

Complete write median improved 12.47%, but this includes an appreciable sync-time change that is not attributable solely to the code. The first pair was slower (0.643305 → 0.657731 seconds), so no guarantee of improvement on every run follows. INSERT execution median improved 14.83%. No query improvement is claimed. These core timings exclude JSONL transport and must not substitute for final end-to-end container measurements.

Every pair's complete `records.mvdb` bytes and SHA-256 matched exactly, including every frame header, payload hash and commit marker. The 5,000-row late-duplicate test preserved only the two prior rows, then the valid 5,000-row commit survived restart with every scalar and float32 bit verified. A single payload exceeding 2 MiB also survived restart. The combination additionally passed 19,480 core assertions. The W4 grammar differential passed 211,156 cases again.

These initial combination records are retained in `combined-results-initial.json`; its source is `combined-initial.cpp`. Initial W4 round source is retained in `w4_single_parse-initial.cpp` to preserve the exact hash in the original round manifest.

## Refined combination result

Review found two avoidable allocations in W4: a conditional return expression copied the successful vector, and fallback retained the partly parsed vector while constructing the legacy result. The current candidate uses `if (...) return out` for implicit move and explicitly releases `out` before fallback. No grammar or numeric conversion rule changes. Six additional 4,096-dimensional vectors with underflow/subnormal/float32-boundary final elements extend the differential check to 211,162 cases.

Fresh paired seeds 8411–8413, after these refinements:

| Metric | Baseline | Current W2+W4 |
| --- | ---: | ---: |
| Complete core write (seconds) | 0.661804 | 0.658532 |
| INSERT execution (seconds) | 0.066162 | 0.050919 |
| COMMIT (seconds) | 0.589767 | 0.598569 |
| Complete core query (seconds) | 0.090107 | 0.095631 |

Total write time is essentially unchanged (0.5% difference); the prior 12.47% total gain is not a stable conclusion. INSERT execution improved 23.04%, but sync dominates this workload. This write-only candidate provides no query-speed claim. All core, large-INSERT atomicity, oversized-frame, full restart-bit and differential checks pass again. The complete logs remain byte-identical to baseline on all three seeds.

Current full records, source binding and file digests are in `combined-results.json`. `combined.patch` applies W2+W4 including the two allocation fixes to baseline `src/engine.cpp`; no main-repository source was modified by this experiment agent. Final combined-engine end-to-end measurements and crash regressions are still needed before choosing a release.
