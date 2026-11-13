# Query rounds, 2026-11-13

All experiments are independent Agent performance work. They are not participant learning evidence. No online evaluation or push was performed. Base commit: `65528018bb2a5f761a317fe764f75a4b17d8fdc3`.

The benchmarks run in Ubuntu WSL with g++ `-std=c++17 -O3 -DNDEBUG`, no fast-math. CPU-heavy work was serialized with the parent and write agent. Each trial performs SQL parsing and result formatting, an independent full-sort oracle for every query, and a reopen/full-row comparison. Oracle and post-run persistence checks are outside the reported query timer. The native harness RSS includes its oracle and must not be called container memory M. These timings are not formal E.

## Five distinct optimization rounds

Each of Q1-Q4 is one independent change from the immutable base, using three fresh seeds 8171/8172/8173, alternating/rotating variant order, 10,000 rows, 128 dimensions, 1,000 queries, K=10, half filtered. All raw values, source/binary hashes and commands are in `build.json` and `results.json`.

| Round | Hypothesis and change | Median query seconds | Decision |
|---|---|---:|---|
| Baseline | Current 6552801 | 0.096747715 | Reference |
| Q1 | Reuse exact heap distances for identical projected distance expressions | 0.091362155 | Deferred: modest observed gain and extra output-path logic; combine fewer changes first |
| Q2 | Check a conservative partial squared-distance sum after 64 coordinates | 0.102053387 | Rejected: extra reduction/branch work exceeds saved computation in this workload |
| Q3 | Fixed 128-dimensional SIMD loop, preserving arithmetic order and exact fallback | 0.083732883 | Retained for combined validation |
| Q4 | Cache id + two 32-bit offsets in 16 bytes, guarded by log end <= UINT32_MAX | 0.089446451 | Retained for combined validation |

Q5 tests a separate workload: primary-key insertion order is shuffled, while the (id, vector) mapping and independent truth remain intact. A cache built in primary-key order unnecessarily scatters physical reads. Sorting cached visible entries by vector offset restores physical traversal. Three alternating pairs use new seeds 8271/8272/8273.

| Round | Median query seconds | Decision |
|---|---:|---|
| Shuffled baseline | 0.121510645 | Reference |
| Q5 physical order | 0.096179026 | Retained: 20.85% shorter, wins all three pairs |

`physical-build.json` and `physical-results.json` retain all results and commands. No query answer, distance, or full vector is cached.

All five variants passed the existing 2,439,018-assertion query regression suite: numerical overflow/near-ties/4096-dimensional cancellation, independent exact ordering, visibility after updates/deletes/rollback/failed writes/restart, filtered caches, and large-table streaming fallback. Every benchmark reported filtered and unfiltered recall exactly 1 with exact ID order, not merely >=0.95.

## Combined confirmation

Q3+Q4+Q5 were combined without Q1/Q2. `combined.py` produced `engine-candidate.cpp` and the reviewable `engine.patch`; the engine SHA-256 is `1ac7d597fa33363d5c8628d0e0c8b688ae43305e64b50748df2a9dcc2638f576`.

This confirmation uses fresh seeds 8371/8372/8373 and 3,000 queries per run, three alternating pairs for each insertion order. Every paired run improved query time. The combined engine passed all 2,439,018 query assertions and all full-sort/restart checks. Full records: `combined-results.json`.

| Workload | Baseline query median | Combined median | Reduction |
|---|---:|---:|---:|
| Sequential insertion | 0.272945482 s | 0.246431725 s | 9.71% |
| Shuffled insertion | 0.348889804 s | 0.253701309 s | 27.28% |

The sequential write medians are 0.623748888 and 0.624950936 seconds; query-only changes should not be credited for observed write fluctuations. Files remain exactly 5,650,782 bytes in these trials.

## Integration notes

- Apply `engine.patch` to the engine; it does not edit the parser or write path, and can be combined with the write agent's patch by the parent.
- Full engine offsets remain 64-bit. When the log exceeds UINT32_MAX, candidate caching returns null and uses the original 64-bit streaming path. Every mutation already invalidates all cached offsets before changing visibility.
- The 1 MiB cache budget remains unchanged. Smaller entries increase the eligible row-count ceiling from 43,690 to 65,536. Add a 50,000-row exact-oracle regression to cover the newly eligible range during final integration.
- Physical traversal order does not decide output ties: the existing exact `(distance, primary key)` heap and final sorting remain unchanged.
- The parent must test the final merged Docker image for JSONL, public cases, crashes, resource limits and cgroup T/B/M against both historical baselines before deciding to publish.
