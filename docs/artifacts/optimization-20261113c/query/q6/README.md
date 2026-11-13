# Q6: batch 64 cached float screens through one AVX2 target call

This is a new, rejected optimization round after the merged Q3/Q4/Q5 and write candidate. It does not modify the main repository. `source-context.json` binds the exact merged input; `engine.patch` is the isolated experimental change.

The candidate computes 64 rough float distances in one AVX2-target function, using a bounded 256-byte local array, and then applies the original per-candidate double heap threshold and conservative screening bound. Every admitted candidate still receives the original double distance calculation. Only ascending, cached, 128-dimensional AVX2 queries with K smaller than the candidate count take this path. Other dimensions, descending queries, streaming scans, SSE2 CPUs and all invalid/overflowing rough values preserve their previous paths. Rough distances computed before the first K slots are filled are not used to reject anything. No answers, vector copies or durable query results are cached.

Three alternating pairs use fresh seeds 8571/8572/8573, 10,000 rows, 128 dimensions, 3,000 queries, half filtered. Each benchmark checks every result against an independent full sort and reopens/compares all persisted rows. All filtered/unfiltered recall values are exactly 1.

| Seed | Baseline query seconds | Q6 query seconds |
|---|---:|---:|
| 8571 | 0.236871641 | 0.257745736 |
| 8572 | 0.226898763 | 0.260615743 |
| 8573 | 0.258114587 | 0.265267934 |
| Median | 0.236871641 | 0.260615743 |

The median is **10.02% slower**, with all three pairs slower. Decision: **reject Q6** and keep the already-validated merged production candidate. Reduced target-call count did not compensate for the added two-pass screening/selection work on this host; the timings alone do not isolate the precise microarchitectural cause.

The baseline and Q6 both passed the complete query regression, including the newly added 50,000-row case. Q6 also passed a separately compiled forced-SSE2 regression. `results.json` contains full output, exact compile/run commands, binary hashes and all timing samples. These are native core timings and do not represent formal E or container cgroup B/M.
