# 2026-11-17 performance validation

Baseline: `4ead8987220857132d535425575635c49a602701`, confirmed online E=5062.570027. The new candidate has not been evaluated online.

New v7 files store lossless packed-vector planes for direct screening. The exact query path uses midpoint screening with outward error bounds, bounded lookahead, and four-row fused VNNI kernels for direct and seven-bit coded inputs. Survivors still receive the exact double-distance calculation. Existing AVX2 and scalar fallbacks remain.

Six fixed new seeds (2026111711–2026111716), three distributions, 72 complete write/query phases, AB/BA ordering, unchanged synchronous 1000-query driver and 20 warmups. Every sample is retained. Scores use each actual whole round before taking medians. The separate B-neutral sensitivity removes local image-read accounting effects without altering raw measurements.

| Distribution | Query T old/new (s) | Write T old/new (s) | Query peak old/new (MiB) | Local composite old/new | B-neutral wins |
| --- | --- | --- | --- | --- | --- |
| default | 0.557261 / 0.541173 | 0.703412 / 0.718266 | 5.923828 / 5.576172 | 0.499962 / 0.502990 | 5/6 |
| normal | 0.562853 / 0.554284 | 0.725035 / 0.712306 | 7.185547 / 7.208984 | 0.501154 / 0.501621 | 4/6 |
| uniform64 | 0.577823 / 0.581739 | 0.713901 / 0.719503 | 6.152344 / 5.671875 | 0.499781 / 0.502013 | 4/6 |

All preregistered local acceptance checks passed, including positive raw and B-neutral comparisons in each distribution, the pooled paired bootstrap check, limits on write time and memory, unchanged median actual write bytes, and independent native CPU confirmation. This supports selecting this candidate; it does not guarantee an online score or convert the local 0–1 comparison to platform E.

Validation passed: 20 public protocol cases; stdio/cache/exact-oracle regressions; 70 crash scenarios; both 128 MiB resource cases with data larger than memory; v7 codec and numeric regressions; 512,644 legacy-format/non-final-vector checks; 11,163,766 coded-kernel checks across production, forced AVX2 fallback, and sanitizer builds; all delivery CTest targets. Forced fallback is not a test on a physical non-VNNI machine.

New files use MVDB0007. This release can continue reading and appending existing v1/v5/v6 files in their original format. Old binaries cannot open new v7 files; switching back requires keeping compatible data or exporting it. Commit markers, checksums, fdatasync-before-success, and crash atomicity are retained.

The preceding direct-only fused candidate failed its normal-distribution confirmation and was not selected. The separate new coded-kernel candidate and fresh confirmation are recorded here; prior failed runs and the development slow sample are retained in the workspace.

AP is restored byte-for-byte from `c51a647754edcae83984aa6df965867ede0993ba:agent/conversation.json`, the selected 14.5-score material. SHA-256: `4def5a74a748e4a0c7ee3a3b88c8e897894ff4caaf0384b0a1a3c8391b331a75`. No new AP content or fields were added.

Raw receipts and frozen tools remain in the workspace under `MiniVectorDB/perf-20261117k-coded/`; the companion JSON contains summaries and evidence hashes. The exact committed archive must reproduce all nine tested ELF hashes and the runtime Docker Config before push.
