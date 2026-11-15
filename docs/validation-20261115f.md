# 2026-11-15 performance validation

This candidate starts from the restored 5ec7106 runtime (user-reported online
E=4791.770342). AP material remains byte-for-byte unchanged: 130,033 bytes,
SHA-256 4def5a74a748e4a0c7ee3a3b88c8e897894ff4caaf0384b0a1a3c8391b331a75.

The changes reduce storage traffic and memory: lossless residual float32 coding
for previously RAW vectors, bounded in-buffer grouped INSERT frames, and direct
numeric JSON row serialization using the existing vendored float converter.
Final distances and distance/primary-key ordering remain exact. Commit
synchronization is unchanged. See [format and bounds](storage-format-v6.md).

## Fresh confirmation

The selected production binary passed the complete release gates before this
confirmation. New seeds were 46151, 46152 and 46153. Each distribution used three
interleaved baseline/candidate rounds, separate write/query cgroups, unchanged
JSONL workload, independent full-sort truth and bitwise restart checks.
10,000 rows, 128 dimensions, 100-row commits, 1,000 queries, K=10, half filtered.
CPU=2, memory=512 MiB for measurement; no network or swap. No cold-OS-cache
claim. The separate observer ran only after timing completed.

Changes below are candidate versus baseline medians; negative means less.

| Data | Write T | Write B | Write M | Query T | Query B | Query M |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| default | -2.40% | -4.62% | -4.69% | -0.27% | -4.53% | -2.95% |
| normal | -0.72% | -14.25% | -15.17% | +1.31% | -14.24% | -11.38% |
| uniform64 | -1.38% | -20.66% | -18.88% | +2.14% | -20.65% | -15.89% |

The local weighted proxy medians are 0.504351, 0.510982 and 0.514671; the local
reference is 0.5. Query time is slightly worse on two distributions, while B/M
and write time improve enough to raise each combined median. Individual rounds
still vary; the complete final three rounds and preceding screening rounds are
retained in [the machine-readable receipt](validation-20261115f.json).

The main confirmed gain is lower I/O and memory, not a claimed broad query-time
speedup. This proxy is not an official score. The official baseline and a
verified conversion from the published 0–1 formula to platform 5000 are absent.
No online evaluation was invoked, and reaching 5000 is not established locally.

## Verification

- Unmodified official public driver: 20/20 cases.
- JSONL regression: 623 assertions; repeated filter/cache visibility: 56 queries.
- Production Q7/numeric boundary regression: 15 cases, 389 oracle queries.
- Independent storage decoder: 18980 checks,
  including old001 and old005 writer/new writer/old reader roundtrips, exact
  float32 bits, malformed descriptors and frame boundaries.
- Grouped storage: 11 cases, including 7281/7282-row admission boundary,
  zero/incorrect counts, forbidden old-file group frames, huge VARCHAR schema,
  statement failure at 301/30001 rows and earlier transaction preservation.
- 35 original crash scenarios plus the same 35 with new-codec vectors. These
  test process kills and repeated reopening; they do not claim hardware
  power-loss coverage or a precise instruction-level kill point.
- CMake/CTest: 11/11 targets. Numerical tests also pass ASan/UBSan:
  39,967 checks, 6,399 coded vectors and 2,491 safe rejections; four rounding
  modes, FTZ on/off, guard-page ends, fallback preservation and extreme exponents.
- Direct numeric output is compared byte-for-byte with the original JSON DOM.
- At 128 MiB, datasets of 184,892,640 and 205,372,640 bytes both complete
  without OOM or OOM kill. The cgroup reaches its limit; this is a functional
  resource gate, separate from scored measurements.
- Both same datasets also pass at 64 MiB, exceeding twice that memory limit,
  with zero OOM events. Production executables are unchanged.
- Rebuilding after test additions preserves all nine production executable
  hashes. A final committed-archive build must match those same hashes.

After the full gate, a test-summary duplicate invocation was removed and
additional group-count/old-header/schema boundary checks were added. The focused
final storage checks passed; no runtime or benchmark code changed.

## Experiments retained, not published as improvements

Host compiler probes, production LTO and Q4 residual ordering did not show a
stable broad benefit. An alternative residual-window SIMD decoder regressed
the weighted normal-data result and was rejected. A prepared Q7 layout was
stopped before build because it duplicated an older experiment. The first
JSON-converter reuse build failed on an append overload and was corrected;
that failed build did not generate performance results.

All trial results, failed build diagnostics and manifests remain in the local
MiniVectorDB/perf-20261115f directory. Experimental results are separate from
the final fresh confirmation above. AP content and the official driver are
unchanged. Performance engineering and its evidence are Agent-authored.
