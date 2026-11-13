# Release validation — 2026-11-13

The comparison baseline is `c4936141c7c308bfd8f82f4bcee22e3762e6dc5d`.
The participant reported its formal MySQL gate PASS, E=3817.384752 and invalid
Agent result. This candidate has no official score. All work below is local;
the Agent has not initiated a formal platform attempt.

## Artifact identity

- Baseline image: `sha256:67f2c2ef38b0e17f888051fa26bfa62a60ca99b512b8ab963cf81c799decefc0`.
- Candidate image: `sha256:c97aca7fa6d4d1d8adff21d08de255372137e5571cb0b056ef32746e740db8d8`, local tag `minivectordb:release-20261113`.
- Candidate executable SHA-256: `49c63d5b0f78e0c1f2718622afe77895c9c3b8dcb07be0607e6af0ff5761c2ac`.
- [Frozen build-input hashes](artifacts/release-20261113/release-context.json) cover source, Dockerfile, dependencies and tests. Source did not change during final validation.
- All 49 official protocol/driver/case files remain unchanged from official
  `oceanbase/seekdb` branch `2026-competition-round2`, commit
  `f4d4e26653af823a7601668802f80e374ad6643c`.

The image identity is locally inspected, not a platform lock receipt or published
registry digest. The Dockerfile retains the same pinned compiler/runtime images
and arithmetic options. An exploratory LTO build was not selected.

## Independent implementation and verification

Stage profiling of immutable c493 found query execution dominant in the core
query loop, and commit synchronization dominant in writes. The Agent designed
the bounded byte rejection index and compact candidate references independently
of participant learning answers. No new user learning evidence is claimed.
The [quantization bound](quantized-screen.md) preserves exact double admission,
tie ordering and returned distances. Commit synchronization and the persistent
format are unchanged. The byte index is capped at 2 MiB; candidate lists retain
at most 1 MiB. Filtered lists allocate the match count rather than a full-table
temporary. These are index limits, not a total cgroup memory bound.

| Check | Candidate result |
|---|---|
| Unmodified official driver and default Docker entry point | 20/20 public cases PASS |
| Core | 9 suites, 19,480 assertions PASS |
| Parser | 18 valid, 36 invalid, boundaries and 10,000 fuzz inputs PASS |
| Query regression | 4,776,619 assertions PASS |
| JSONL supplemental | 623 assertions, 9 sessions PASS |
| Process crashes/recovery | 35 scenarios PASS |
| Data larger than memory | 246,272,640 bytes, 15,000 vectors of 4096 dimensions under 128 MiB, no swap; write/reopen/exact query/stream PASS; zero OOM/kill events |
| Native ASan/UBSan | Same source, 4,776,619 query assertions PASS; separate instrumented executable |
| Material input | Strict Python and independent Node parsing, byte limits, identical copies, hashes and exact excerpts PASS |

The new tests cover integer SIMD versus scalar sums, reconstruction error with
long double, threshold equality, float32 extrema/subnormals, index rebuilds,
table switches, UPDATE/DELETE/failed INSERT, transaction queries and rollback,
restart, constant ranges, out-of-range query coordinates and non-vector-sized
tails. A 70,000-row case exercises the candidate-cache fallback.

Thirty unread-COMMIT kills recovered only 0 or 64 rows. Acknowledged commits
retained 64; the no-COMMIT case retained zero. The 5000-row explicit transaction
retained zero, while the two autocommit cuts retained zero and 5000. Confirmed
sentinels, contents and float32 bits matched, and an independent frame decoder
agreed with SQL. These are process kills, not power-loss or deterministic
interruption-at-every-instruction tests. The existing historical crash harness
was rerun as a regression, not represented as a new learning interaction.

Receipts: [core/parser/query](artifacts/release-20261113/release-core-and-parser.json),
[public driver](artifacts/release-20261113/official-public-result.json),
[JSONL](artifacts/release-20261113/release-stdio.json),
[crash detail](artifacts/release-20261113/crash-full.json),
[resource](artifacts/release-20261113/release-resource.json),
[sanitizers](artifacts/release-20261113/sanitizers.json).

## Five alternating performance pairs

Each run uses a fresh volume, 2 CPU quota, 512 MiB and no swap/network. Seeds
7141–7145 are new to the development comparisons. Each loads 10,000 128-dimensional
vectors in committed batches of 100, then runs 1,000 exact TopK queries, K=10,
half filtered. NumPy full-sort truth and persistence verification run outside
the measured time and database cgroup. Every result and all 10,000 persisted
rows/float32 bit patterns pass in all ten runs.

| Seed | Baseline write s | Candidate write s | Baseline query s | Candidate query s |
|---|---:|---:|---:|---:|
| 7141 | 0.736000 | 0.739923 | 0.606183 | 0.545098 |
| 7142 | 0.752845 | 0.755834 | 0.597684 | 0.553532 |
| 7143 | 0.738223 | 0.766958 | 0.628911 | 0.545877 |
| 7144 | 0.752659 | 0.772609 | 0.601183 | 0.553590 |
| 7145 | 0.744761 | 0.718030 | 0.575999 | 0.535302 |
| Median | **0.744761** | **0.755834** | **0.601183** | **0.545877** |

Query median time decreases **9.20%**, with every paired seed faster. The separate
core median decreases 0.089113→0.065038 seconds (**27.02%**). Write median time
increases **1.49%** in the protocol workload; intervals overlap and storage timing
varies, so this is not a claim of write improvement. Core write median is
0.582504→0.595871 seconds. The core and transport scopes differ.

| Resource median | Baseline | Candidate |
|---|---:|---:|
| Write cgroup peak bytes | 8,249,344 | 8,130,560 |
| Query cgroup peak bytes | 8,249,344 | 9,170,944 |
| Device write bytes after write phase | 6,025,216 | 6,025,216 |
| Device write bytes after query phase | 6,029,312 | 6,029,312 |

The query peak increases **921,600 bytes / 11.17%**. This is a measured memory
cost of the speedup. Unlike the older sampler, both variants here use the same
external read-only helper cgroup; no `docker exec` observer runs inside the
database cgroup. File cache is included. All device rbytes samples were zero
under these local cache conditions; this does not imply zero official I/O.
The local device counter is not the organizer's dedicated-device B.

The latency gain supports releasing a tested candidate, but the memory tradeoff
means it is not uniformly better in all metrics. No official E increment or
guaranteed score increase is inferred without the frozen reference measurements
and actual platform results. No performance or Agent rank is claimed.

Full data: [JSONL five pairs](artifacts/release-20261113/release-protocol-five.json),
[core five pairs](artifacts/release-20261113/release-core-five.json),
[summary](artifacts/release-20261113/summary.json).

## Agent material

The [input investigation](agent-input-check-20261113.md) separates confirmed
local checks from unconfirmed backend hypotheses. The material is now 78,283
bytes; common alternative serializations remain below 120,000 bytes. All 15
real participant messages and all 45 conversation contents remain unchanged.
Source, Dockerfile and material are bound to the same release commit. Without
the organizer report, input checks cannot certify grader output or clear a
pending review.

## Reproduction

```sh
docker build -t minivectordb:release-20261113 .
python3 tests/check_material.py
python3 protocol_check/run.py --image minivectordb:release-20261113 --output /tmp/new-public-result
docker run --rm --network none --cpus 2 --memory 256m --memory-swap 256m --entrypoint /bin/sh minivectordb:release-20261113 -c 'core_tests --data-root /data/core && parser_tests && query_regression /data/query'
python3 tests/benchmark_protocol.py --docker --baseline sha256:67f2c2ef38b0e17f888051fa26bfa62a60ca99b512b8ab963cf81c799decefc0 --candidate minivectordb:release-20261113 --seeds 7141,7142,7143,7144,7145 --output /tmp/new-performance-result.json
```

Use Linux/WSL and new result paths. The old image must be present locally or built
from c493. The external observer expects Docker's cgroup-v2 `docker/<container-id>`
layout and fails visibly if unavailable; it never substitutes a missing metric
with zero. ASan/UBSan uses the command in its receipt and a fresh data directory.
