# Parallel INSERT: not implemented this round

Root stopped this implementation route after the current fixed-5ec diagnostic. No worker or parallel INSERT runtime was created, and the canonical repository remains unchanged. The baseline archive, instrumented source, patch, full profile-result.json, per-process stderr and restart evidence are preserved. No further CPU profiling or performance run is authorized for this route.

| Distribution | Normalize wall ms | PK wall ms | Append wall ms | Flush wall ms | 100 fdatasync wall ms | External write wall ms |
|---|---:|---:|---:|---:|---:|---:|
| default | 22.947 | 0.921 | 10.350 | 6.481 | 537.098 | 627.227 |
| normal | 30.137 | 0.887 | 9.457 | 6.493 | 534.355 | 637.655 |
| uniform64 | 21.708 | 0.915 | 10.054 | 6.625 | 495.229 | 589.287 |

All three distributions used seed 18131, 10,000 rows, 128 dimensions and 100 explicit 100-row transactions. Each run restarted and verified all 10,000 rows with float32 bit equality. Counters reset at the first INSERT; the timed sync count is exactly 100.

The suggested ideal halving of both measured normalize and append intervals saves only about 16-20 ms in these particular observations. This is an optimistic scenario, not a guaranteed upper bound on other hosts or an online score prediction: append includes serial framing/checksum/buffering/I/O work, and a practical worker adds payload copying, bounded arenas, handoff and wakeup costs. The experiment provides insufficient expected benefit to justify implementing the more complex threading semantics this round.

Limits: these are instrumented steady_clock wall intervals, not thread CPU measurements. The session was not a formal quiet production comparison; other agents could perform light static work. Timer overhead and scheduling affect these values. Native temporary-directory storage differs from Docker volume or official storage. insert_ns is an inclusive counter overlapping its child segments and must not be added to them. No counter total is an exact identity with external protocol wall time. There is no performance adoption, commit, push, official-score conversion or claim that parallel normalization can never help another workload.

If revisited with evidence of a substantially different bottleneck, retain the design constraints from the independent review: per-row normalize and encode exception staging, original input-order PK/WAL/undo ownership on main, bounded caches, wait/join before borrowed inputs or mapped storage can be released, conservative CPU quota/affinity gating, and thread linkage across direct engine.cpp include tests, Docker commands and external resource helpers. The audit checklist is perf-20261115d-audit/parallel-validation-and-release-readiness.md.
