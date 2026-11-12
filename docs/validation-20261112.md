# Release validation — 2026-11-12

The submitted baseline is `053891820923d4b7f015fadbab747625599b09eb` on
`2026-competition-round2`. The user reported its formal gate PASS, performance
`E=2711.933059`, and Agent raw score `1.5`. Earlier scores belong to other
submissions. This release has not consumed a formal platform attempt and has no
new official score. Public and local checks cannot guarantee the hidden gate,
performance improvement on the platform, or an Agent rank.

## Tested artifact identity

- Baseline image ID: `sha256:7356cd9f9f9dc6adda55f91e41b234a2848de2a51fe8ff9d83b10bfc60ba98f4`.
- Final image ID: `sha256:67f2c2ef38b0e17f888051fa26bfa62a60ca99b512b8ab963cf81c799decefc0` (`minivectordb:release-20261112`).
- Final executable SHA-256: `1635332204beef5f54dc3da93b9bdff846efc6e4e607eac4970572c23e9415a0`.
- [Frozen build-input manifest](artifacts/learning-20261112/release-context.json): source, Dockerfile, CMake, dependencies and tests. Git objects are checked against these hashes when committing.
- Official package: `oceanbase/seekdb`, branch `2026-competition-round2`, commit `f4d4e26653af823a7601668802f80e374ad6643c`; all 49 protocol/driver/case files remain unchanged.

The image ID is a locally inspected content identity, not a platform lock receipt
or a published registry digest. Documentation/material additions after testing
do not change compiled build inputs. The final lexer fix was followed by a new
build and the entire final check set; intermediate-image results are labeled
separately in the archive.

## Correctness and resource checks

| Check | Final result | Evidence |
|---|---|---|
| Unmodified official driver, Docker default entry point | 20/20 public cases, 95 SQL statements, handshake PASS | [official report](artifacts/learning-20261112/official-public-release/result.json) |
| Core | 9 suites, 19,480 assertions, no failures | [receipt](artifacts/learning-20261112/release-core-and-parser.json) |
| Parser | 18 valid, 36 invalid, boundaries and 10,000 fuzz inputs PASS | same receipt |
| Query regression | 1,526,773 assertions PASS | same receipt |
| Supplemental JSONL | 4 suites, 623 assertions, 9 sessions PASS | [receipt](artifacts/learning-20261112/release-stdio.json) |
| Crash/acknowledgement/recovery | 35 scenarios PASS | [complete report](artifacts/learning-20261112/transaction-final.json) |
| Dataset larger than memory | 15,000 rows, 4096 dimensions, 246,272,640-byte file under 128 MiB without swap; write/reopen/query/stream PASS | [receipt](artifacts/learning-20261112/release-resource.json) |

The query regression explicitly includes `cached_visibility`,
`numeric_rank overflow finite_tie accumulated_error`, and independent
`exact_oracle` runs at 128, 33 and 2 dimensions. It covers update, transaction
visibility, rollback, deletion, failed multi-row insert, exact ties, primary-key
ordering, descending/no-limit queries and the large-table cache fallback. The
4096-dimensional counterexample that breaks a fixed `1e-5` screen is included.
Two temporary intentionally incorrect cache implementations, omitting UPDATE
or ROLLBACK invalidation, were both detected; neither mutation is retained.

All 30 final unread-COMMIT kills recovered all 64 rows. Both 0 and 64 were
allowed; observing both is not required. The acknowledged commit retained 64,
the no-COMMIT case retained 0. The 5000-row explicit uncommitted case recovered
0, and two autocommit cases recovered 0 and 5000. Every committed sentinel and
every observed field/float32 bit pattern matched; an independent Python frame
decoder agreed with SQL. The final explicit case had 217 complete pending row
frames before recovery. The earlier participant discussion of 57 frames and
32,768→684 bytes belongs to the earlier experiment, not this rerun.

These are process-SIGKILL tests. An unread short response does not prove a full
pipe, random delays do not prove a particular instruction was interrupted, and
reopening after completed recovery does not prove a kill inside recovery. The
resource run reached its 128 MiB limit with 5205 `max` events but zero OOM or
OOM-kill events; reclaim worked. This does not establish a fixed memory cap for
arbitrarily large primary-key metadata or transaction undo trails.

## Five-round performance comparison

Same machine, 2 CPUs, 512 MiB with no swap, no network. Each variant loads 10,000
128-dimensional vectors in committed batches of 100 and runs 1000 TopK queries
(K=10, half filtered). Seeds 6117–6121 alternate variant order. NumPy float64
full-sort truth is computed outside the database cgroup and timed operations.
All returned IDs/distances and all 10,000 persisted rows, including vector bits,
are checked for every run. These are local workloads, not an official baseline.

| Seed | Baseline write s | Final write s | Baseline query s | Final query s |
|---|---:|---:|---:|---:|
| 6117 | 0.804545 | 0.774791 | 0.774946 | 0.630432 |
| 6118 | 0.790481 | 0.775610 | 0.774768 | 0.631841 |
| 6119 | 0.775400 | 0.783183 | 0.806741 | 0.625358 |
| 6120 | 0.799874 | 0.774783 | 0.776319 | 0.642474 |
| 6121 | 0.825775 | 0.789300 | 0.752338 | 0.614608 |
| Median | **0.799874** | **0.775610** | **0.774946** | **0.630432** |

Median JSONL query time decreases **18.65%** (1.229x throughput for this batch);
write time decreases **3.03%**. The separately measured core workload goes from
0.229445 to 0.090516 seconds (**2.535x**) for queries and 0.646435 to 0.626938
seconds for writes. Core and transport timings have different scopes and cannot
be subtracted to invent a fixed overhead.

The first-query median is 1.586→1.336 ms; single repeated warm-query medians are
0.811→0.867 ms and are noisy. Neither diagnostic proves a 0.51-second fixed
cost. They are process/cache-cold checks, not forced cold OS page-cache tests.

The original sampler uses `docker exec` inside the measured cgroup, so its short
reader process contributes to the observed peak. Median query peak is
11,128,832→11,030,528 bytes; write peak is 11,067,392→10,633,216 bytes. All ten
runs report 6,029,312 local device write bytes at the query endpoint. This
`io.stat` device is not the official dedicated-device B measurement.

Complete raw runs and command receipts:
[JSONL](artifacts/learning-20261112/release-protocol-five.json),
[command](artifacts/learning-20261112/release-protocol-five-receipt.json),
[core](artifacts/learning-20261112/release-core-five.json).

### Memory exception and recheck

The seed-6121 original pair had query peaks 11,096,064→12,124,160 bytes
(+9.3%), crossing the participant's 5% reassessment threshold. It is retained
in the report. A separate read-only helper then read the database's cgroup from
outside that cgroup. The same images and seed were rerun in three alternating
pairs, without changing runtime code or mixing these observations into the
original five-round sample.

| Pair | Baseline query peak bytes | Final query peak bytes | Change |
|---|---:|---:|---:|
| 1 | 10,260,480 | 9,621,504 | −6.23% |
| 2 | 8,232,960 | 8,101,888 | −1.59% |
| 3 | 8,114,176 | 8,151,040 | +0.45% |

All six exact-query and bitwise persistence checks passed; device write bytes
remained 6,029,312. Query medians in this separate sample were 0.843118→0.742227
seconds, write medians 0.809108→0.804125. The >5% regression did not recur.
This resolves the local reassessment, not the causal attribution: page-cache
accounting and environment changed too, so the original outlier cannot be
attributed entirely to the reader process. No promise is made that official M
will stay unchanged. [Raw recheck](artifacts/learning-20261112/memory-recheck.json).

## Learning material and release decision

The default `agent/conversation.json` and root compatibility copy are identical
UTF-8 JSON objects, **129,911 bytes**, below 131,072. They retain 15 actual
participant messages in five problem groups and 21 experiment records. Earlier
mistakes, Agent corrections, measured outcomes, authorship and evidence-selection
limits remain visible. All necessary selected results are embedded; external
files are supplemental. Exact excerpts and JSON pointers are checked.

Material SHA-256: `971dad743a9dbaa9dc7ed5e05f5384a8e120da49e84d80b1efa89e22b8a1b35e`.
See [validation](artifacts/learning-20261112/material-validation.json).

This is a local release candidate with the requested checks completed. Git
source/material objects and remote SHA are verified at push time. No formal
attempt is launched here. Question count does not imply points, independent
instances are decided by the grader, raw Agent scores are unbounded, and the
40-point contest maximum depends on rank. The normalized scoring function
cannot be used to predict an official 2700-scale E without the platform's
actual inputs and baseline.
