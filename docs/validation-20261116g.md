# 2026-11-16 local performance validation

The candidate adds a bounded Q7 coding interval for data ranges dominated by isolated extremes. It preserves full clipping residuals, exact distance/primary-key ordering, storage format and commit synchronization. Sampling examines at most 8192 coordinates; the Q7 budget remains 2 MiB. The sampled interval is used only when the observed global span is more than twice its padded span.

AP remains byte-for-byte unchanged: 130033 bytes, SHA-256 4def5a74a748e4a0c7ee3a3b88c8e897894ff4caaf0384b0a1a3c8391b331a75.

## Production confirmation

Three fresh seeds (69151-69153), unmodified local driver, 10000 rows, 128 dimensions, 1000 queries, half filtered, K=10. Each phase uses a fresh 2-CPU/512-MiB cgroup. Every result is checked against independent full-sort truth and restart data bits. All trials, including slower ones, are retained in the adjacent JSON receipt.

| Data | Write T vs 35ec | Query T vs 35ec | Query B vs 35ec | Query M vs 35ec | Local E vs 35ec | Local E vs confirmed 5ec |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| default | -8.66% | +3.39% | +0.00% | -0.38% | 0.500848 | 0.502298 |
| normal | +1.36% | -3.32% | +0.00% | -0.74% | 0.503292 | 0.513952 |
| uniform64 | +6.49% | -11.41% | +0.00% | -1.03% | 0.510943 | 0.512612 |

Percent changes above are ratios of each version's medians, not medians of paired ratios. Default query T regressed in all three matched trials. Normal query T was mixed (two slower trials); its median comparison is not evidence of stable improvement.

| Data | Matched query T changes (seeds 69151 / 69152 / 69153) | Per-seed local E vs 35ec |
| --- | --- | --- |
| default | +0.28% / +3.71% / +11.50% | 0.501510 / 0.500848 / 0.491209 |
| normal | +34.83% / -5.86% / +1.01% | 0.464239 / 0.503292 / 0.507870 |
| uniform64 | -8.85% / +3.44% / -15.25% | 0.506423 / 0.513869 / 0.510943 |

The write path is unchanged. Observed write-time differences are retained but are not claimed as a causal write-performance improvement. Individual local E trials vary; these medians do not prove every workload or future run will improve.

Local E uses the documented epsilon-weighted formula; its reference is 0.5. It is not a platform score. No official baseline or verified conversion to platform 5500 is available. Online evaluation was not invoked.

## Additional distributions and adverse evidence

| Native heldout case | Current T (s) | Candidate T (s) | Ratio of medians | Median paired ratio |
| --- | ---: | ---: | ---: | ---: |
| clustered | 0.132365 | 0.119225 | 0.9007 | 1.0829 |
| one_outlier | 0.312192 | 0.102509 | 0.3284 | 0.3300 |
| selectivity_1_90 | 0.115622 | 0.134192 | 1.1606 | 1.1383 |
| cache_32 | 0.099389 | 0.098313 | 0.9892 | 0.9892 |

Heldout native timings do not measure cgroup B/M. The one-outlier case is the strongest repeatable gain. The clustered ratio of medians and paired ratio disagree; this is not evidence of a robust clustered speedup. Interactive 1%/90% selectivity regressed in all three trials. A separate 12000-request CPU replay found about 1%-2% CPU regressions on clustered/selectivity cases, not the full interactive increase; neither result is discarded.

A fixed-input Docker ABBA/BAAB diagnostic (8 trials, seed 64152) found guard query T and CPU both about 1.6%-1.8% lower. All throttling counts were zero. Individual pairs varied, and the first baseline incurred extra read I/O; no cold-cache parity is asserted.

## Correctness and resources

- Unmodified official public driver: 20 cases; JSONL: 623 assertions; cache visibility: 56 queries.
- Existing production Q7 runtime: 15 cases / 389 oracle queries; independent storage decoder: 18980 checks; grouped storage: 11 cases.
- 35 original crash scenarios plus 35 fraction-coded scenarios; process-kill coverage, not hardware power-loss claims.
- CMake/CTest: 11 targets; clipping numerical suite: 1112487 checks in both optimized and ASan/UBSan builds.
- New integration: 198 independent-oracle queries with extreme float32, subnormals, adjacent values, regrouping, UPDATE/DELETE, ROLLBACK, and restart; full-row float32-bit verification.
- Separate instrumented build establishes Q7 build/regroup/invalidation execution and the 2 MiB cap; instrumented timings are never performance evidence.
- At 128 MiB, datasets of 184892640 and 205372640 bytes complete without OOM/OOM kill.

The measured image and executable hashes are in the JSON receipt. Before publication, the committed archive must rebuild to the same nine executable hashes and runtime container configuration.

Earlier unsuccessful variants and the Python diagnostic import setup failure remain in the local perf-20261115g directory. Performance engineering and its evidence are Agent-authored; AP material is untouched.
