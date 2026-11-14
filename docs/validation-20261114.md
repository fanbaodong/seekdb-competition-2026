# Independent optimization and release validation, 2026-11-14

Reference runtime: commit `584bfacb406b6ef94011f6d1582459f9adbeb5b7`
(user-reported formal E=3901.497126). Its runtime is identical to its parent
2a48e2a. The tested reference image is
`sha256:702662601e3838319e74193807ebe5e10d7735ef3925006fcdef6c20994858b7`.
The frozen candidate image is
`sha256:4c6adcaecbdfc7177701c169083481a05ed0184b724ff7cfea57cb590fd9f436`.

These are Agent-designed engineering experiments, independent of participant
answers. They are not added to the historical student evidence file. No formal
platform evaluation was started during this work.

## Adopted changes

- MVDB0005 stores eligible vectors with exact 24-bit integer coordinates and a
  common binary exponent. Arbitrary finite float32 values retain a RAW fallback;
  negative zero and subnormal bits are preserved. Existing MVDB0001 files retain
  their original read/write format. See [storage format](storage-format.md).
- A bounded, grouped 4-bit interval index can reject only provably worse rows.
  A weak screen drops its partial heap and returns to the original scan; the
  table stays on that path until a visibility change. See [the bound](q4-screen.md).
- A dedicated immediate INSERT API borrows long unescaped strings while their
  request is alive; the ordinary parser remains owning. Both write paths share
  complete cache invalidation. The JSON callback parser moves its completed
  token instead of copying the SQL string. Strict validation is retained.

## Final performance procedure and results

The full JSONL client measures end-to-end T. Each phase has its own database
container, volume and cgroup: 2 CPUs, 512 MiB including swap, swap disabled,
10,000 rows, 128 dimensions, 100-row committed batches, 1,000 queries, K=10,
half filtered, and 20 fixed warmup queries. An external observer starts only
after T, completes writeback and reads cgroup metrics. B/M include startup,
loading, index preparation and warmup; independent query and bitwise restart
checks occur after metrics. There is no query-answer cache or omitted fsync.

The final three seeds are 11521/11522/11523, with order AB, BA, AB. The matching
Desktop client and daemon are both 29.2.1. All 36 final phases pass, including
normal shutdown under the original 20-second exit deadline. Raw results,
individual resource counters, attempted phases and workload functions are in
[the artifact directory](artifacts/release-20261114/benchmark-rollup.json).

The default local generator produces uniform float32 values directly. The other
variants use normal values or float64 uniform values rounded to float32, for
both rows and queries. These extra distributions test fallback behavior; they
are not claims about the organizer's unpublished data generator.

| Distribution | Phase | T seconds, old -> new | B local bytes, old -> new | M peak bytes, old -> new |
| --- | --- | --- | --- | --- |
| default | write | 0.742093 -> 0.742534 | 6918144 -> 4788224 | 9027584 -> 6615040 |
| default | query | 0.629951 -> 0.606468 | 6029312 -> 4792320 | 8060928 -> 6873088 |
| normal | write | 0.760626 -> 0.804252 | 6025216 -> 6066176 | 8327168 -> 7905280 |
| normal | query | 0.649597 -> 0.625363 | 6029312 -> 6070272 | 8237056 -> 8183808 |
| uniform64 | write | 0.818599 -> 0.781665 | 6025216 -> 6066176 | 8237056 -> 7892992 |
| uniform64 | query | 0.612040 -> 0.588810 | 6029312 -> 6070272 | 8433664 -> 8355840 |

Default query median improves 3.73%; write time is essentially unchanged.
Default query B falls 20.52% and M falls 14.74%. Write B/M also fall, but their
reference has additional cold image-page charging in two rounds; do not describe
that entire difference as data compression. Across earlier stable runs, the
regular write-byte reduction is about 20.5%.

The float64-to-float32 uniform case improves write and query T by about 4.51%
and 3.80%. The normal case is mixed: write T increases 5.74%, query T decreases
3.73%, and the local aggregate is near parity. There is no universal speedup.
Incompressible vectors use four descriptor bytes more than the old RAW format;
normal/uniform64 B consequently increases by about 0.68%.

Using the old engine's three metric medians as normalization references, the
candidate local aggregate medians are 0.524029 / 0.500546 / 0.506933 for these
three distributions. **These are not platform scores, and 0.524029 does not
mean that the submission scores 5240.** The independent reference engine and
baseline values from the organizer are not available. Local B sums reported
block devices, rather than an isolated official data device; no global OS-cache
reset is claimed. Median results do not remove all host noise.

## Rejected or revised experiments

Early full tests rejected dynamic C++ runtime linkage, gc-sections/stripping as
an unreliable tiny gain, dense primary-key slots on the default workload,
row-wise Q4 lookup, the first grouped screen, and fastscan plus mremap as a
combined default optimization. A standalone packed-vector decoder was slower;
packing only became worthwhile when combined with safe screening and reduced
input copying. Dense slots and mremap did help distinct large/update workloads,
but those gains were not substituted for the scored default workload.

The first combined Q4 version regressed normal queries by roughly 10% in Docker.
Per-query bypass alone still traversed groups in an unfavorable order. The
adopted generation fallback discards partial candidates, releases Q4 arrays and
restores the original scan instead. All failed and negative exploratory runs
remain recorded in the [ledger](artifacts/release-20261114/exploration-ledger.json).

The exploratory matrix's two-variant rotation canceled its reversal, always
running the baseline first. It was replaced for the published final comparison
by the established driver's explicit AB/BA/AB ordering. Two later exploratory
runs stopped on Docker CLI exit waits after shutdown ACK (one old binary and one
new binary). They were not reclassified as passing. Bounded diagnostics observed
40 successful shutdowns, including 16 retained containers with exited/0/Pid0,
but did not reproduce the hang or prove its cause. Matching the Desktop client
is an environment control; it is not a claimed fix to an established root cause.

## What 5000 would require

The displayed number must rise by 28.1559% from 3901.497126 to 5000. The published
formula has E between 0 and 1; the platform's display conversion and its six
baseline metrics have not been disclosed, so this is not the required speedup.

For illustration only, assume display = 10000*E and that all six current
normalized components are equal. Reaching 5000 then requires about 36.03% lower
cost across all six epsilon-adjusted metrics; improving only both time metrics
requires about 2.10x speed, or only query time about 3.10x. These assumptions are
not verified platform facts. The measured changes here cannot establish that
the formal score exceeds 5000.

## Reproduction

Build the reference and candidate from their exact Git revisions using the
pinned Dockerfile. The runtime is unchanged by the selected test client version.
Run the full default driver on Linux/WSL, using fresh output paths:

```sh
python3 tests/benchmark_cgroup.py --baseline <old-immutable-image> \
  --candidate <new-immutable-image> --seeds 11521,11522,11523 \
  --output /path/to/new-result.json
```

The stored alternative workload functions retain the same measurement and
validation procedure, varying only the input distribution. NumPy is a driver
requirement, not a runtime dependency. Official public checks and storage/crash
validation are separate release gates; their final receipts are recorded below.

## Final correctness gates

All checks below used the frozen candidate runtime. The unmodified official
checker ran serially with the matching Docker client and passed all 20 public
cases without timeout. The image's exported binary passed 623 JSONL assertions
and 56 cross-cache queries including independently checked distances. CTest
passed 5/5: parser (10,000 fuzz inputs), core (19,480 assertions), query
(4,041,722), codec (3,110 cases / 15,554 assertions), and grouped TopK (2,235).

All 35 process-crash scenarios pass. The 30 unread-COMMIT trials happened to
recover all 64 rows, never a partial batch; this does not claim both legal
outcomes were observed. Confirmed commits, unrequested commits and large INSERT
cases also check expected content, float32 bits and an independent frame view.
Repeated reopening is checked after completed recovery; interruption during
recovery and power-loss behavior are not claimed by this suite.

The independent storage-format suite passed 8,351 checks, including original
001 read/write roundtrips with the old executable, RAW/packed mutation,
statement failure, rollback, descriptor corruption and frame-local truncation.
The 128 MiB/no-swap resource checks passed with 184,892,640-byte packed and
205,372,640-byte mixed RAW/packed files, including streamed fields, restart and
exact tie results. Both reached the memory cap under reclaim, with oom=0 and
oom_kill=0. This is resource correctness, not a scored performance measurement.

The original binary rebuilt from the final source context exactly matches the
exported tested-image binary:
`acc4d2c7c8df35222052d5429ca075116dbc1319d4968a1bd0aaa3dc39b0c93b`.
Source hashes, individual check receipts and scope limits are retained in the
artifact directory. A release additionally checks the committed Git blobs and
rebuilds from a clean Git archive before pushing. These local gates do not
replace hidden official cases or guarantee a formal score.
