# Independent optimization after 88687c5, 2026-11-14

The reference is commit `88687c507c71e1564ef7f94f4c8f221dc4637638`, whose
user-reported formal result is MySQL pass and E=4203.681454. The reference image
is `sha256:5f2ae4db69536b5047e7dae2c43e850a2a2983c907e20b60f321b1e93d51eb67`.
The selected, frozen SIMD image is
`sha256:cddf1a640af5fd7d1cc977fa25fb20c05d1f0279feed3ca43c12ca8e5056f7dc`;
its production executable SHA-256 is
`a9032b8c4f11b5f980ed73bb18638316406b1383f242235defcd06323c127e43`.

These engineering decisions and tests were performed independently by the Agent.
They are not participant learning evidence. No formal platform attempt was used.

## Selected changes

- Q4 screening stores a conservative residual radius per 32-row block. A
  triangle bound excludes only rows that cannot beat the original double-distance
  threshold. SIMD lookup construction and survivor masks reduce scalar work.
  Strict rejection, row order, tie handling and the weak-screen fallback remain.
  The full numeric argument and integer limits are in [q4-screen.md](q4-screen.md).
- Dense primary-key spans use bounded direct-address slots. Observed sparse
  ranges and outliers retain or restore an ordered tree. This avoids tree-node
  allocation and traversal for dense data without assuming a particular key sign
  or arrival order.
- Long unescaped ASCII SQL borrows its input span. A conservative admission
  scanner only recognizes known top-level scalar keys. The original strict JSON
  parser validates the reduced envelope; errors are reparsed against the original
  request to preserve diagnostics. Other shapes use the original parser.

The log format, commit fsync and response order are unchanged. No approximate
answer or result cache is introduced. Center-distance ordering and Q5 were
tested but are absent from this candidate.

## Complete Docker comparison

Each distribution uses seeds 11661/11662/11663 and balanced orders
baseline/SIMD/center, center/baseline/SIMD, SIMD/center/baseline. All 54 phases
completed with independent query and bitwise restart checks. The workload is
10,000 rows, 128 dimensions, 100-row committed batches, 1,000 TopK queries,
K=10, half filtered, and 20 warmup queries. Containers have 2 CPUs, 512 MiB,
no swap and fresh data volumes. Client and daemon are both Docker 29.2.1.

T covers actual JSONL request/response time. B and M include startup, loading,
index construction and warmup; they are captured before the independent oracle
and restart verification. An external observer completes writeback and reads
cgroup counters after timing. B sums local reported devices; it is not an
isolated organizer data-device measurement. No OS-wide cold-cache claim is made.

The following are medians of the three samples, not selected best runs:

| Distribution | Phase | Old T (s) | New T (s) | B both (bytes) | Old M (bytes) | New M (bytes) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| default | write | 0.865369 | 0.790026 | 4788224 | 6684672 | 6025216 |
| default | query | 0.673814 | 0.637059 | 4792320 | 6950912 | 6717440 |
| normal | write | 0.874498 | 0.828885 | 6066176 | 8048640 | 7241728 |
| normal | query | 0.680313 | 0.666161 | 6070272 | 8273920 | 8036352 |
| uniform64 | write | 0.838644 | 0.802028 | 6066176 | 7958528 | 7163904 |
| uniform64 | query | 0.620809 | 0.576465 | 6070272 | 8273920 | 7839744 |

Default write/query time decreases 8.7%/5.5%. Normal write decreases 5.2%;
normal query's 2.1% median improvement has overlapping ranges, so it is not
evidence of a stable query gain. Uniform64 write/query decreases 4.4%/7.1%.
Write peak memory decreases about 10% across the distributions. B medians are
unchanged. Initial baseline and SIMD write samples include extra cold executable
I/O; all samples and counters remain in the raw files.

Using the reference engine's metric medians as normalization, SIMD's local
aggregate medians are 0.512557, 0.507624 and 0.513865. They improve over the
0.5 local reference but **are not platform scores**. The organizer baseline and
display conversion are unknown. Raw results, including the rejected center
variant, are in [the evidence directory](artifacts/release-20261114b/manifest.json).

## Production binary JSONL and cold queries

The unchanged `tests/benchmark_protocol.py` separately compares the production
binaries with seeds 11671/11672/11673, alternating order and the same independent
full-sort oracle. Write median falls 0.770850088 to 0.663494570 seconds (13.93%);
query falls 0.165744041 to 0.125606707 (24.22%, 1.320x). All three paired trials
improve. All 6,000 timed query responses and all 10,000 rows after each restart
pass. These measurements exclude Docker/cgroup costs and cannot replace the
complete T/B/M comparison above. The earlier 33.55% query gain belonged to the
rejected center variant, not this release.

An additional process-cold comparison uses seeds 11681/11682/11683, with no query
warmup. All 72 queries match independent results. The first four queries' summed
median rises 42.636 to 45.262 ms (default), 11.552 to 12.183 ms (normal), and
24.709 to 26.467 ms (uniform64). Deferred construction costs an extra 0.6–2.6 ms;
the candidate is therefore not universally faster for short-lived workloads.
This tests process/index coldness, not forcibly cold OS page caches.

## Rejected experiments and lifecycle evidence

- A RAW-encoding early exit is correct but its measured upper bound is below
  0.34% of write time; it is not included.
- Prebroadcast alone was slightly slower. Combining it with the survivor mask
  and SIMD lookup construction produced the selected improvements.
- Q5 cut one raw-vector candidate count by 52%, but increased core time by
  7.77%/14.79%/5.21% on the three distributions. Reduced candidate count alone
  was not used as an acceptance criterion.
- Center ordering performed best on default data but worse in the other two
  Docker aggregates. Normal query median regressed 2.66%; it was not selected.
- Sparse file growth and `posix_fallocate` were about 2.4% slower in the microtest.
  Prezeroing reduced a sync microtest by 47.76% but wrote 2.164x application bytes;
  prior physical-I/O experiments showed that this tradeoff can erase score gains.
  No new preallocation or durability change was adopted.

The earlier implicit-container-lifecycle matrix failed on a Docker CLI exit wait
after shutdown ACK. That failed attempt remains marked failed. Captured events
and 12 successful diagnostic exits did not establish its root cause. The final
matrix uses unique container names and immutable IDs, retains containers until
it verifies CLI exit 0 and Docker exited/0/not-OOM/no-error state, then removes
them without force. The original 20-second exit and 30-second control deadlines
remain; any timeout still fails. All 54 final phases passed this procedure.
This is stronger exit evidence, not a claim that the earlier issue was fixed.

## Correctness and resource gates

The frozen production image passes the unmodified 20-case official public driver,
623 JSONL assertions, 56 cache/visibility queries, 8,351 storage compatibility
checks and 35 process-crash scenarios. The adopted source passes all eight CTest
targets, including parser/core/query/codec/grouped tests and three new regression
targets for Q4 bounds, dense indexes and strict request parsing.

Q4's production SIMD lookup is compared byte-for-byte with a scalar expression;
the bound/mask suite has 9,781,456 assertions. DenseIndex has 10,789,983 independent
ordered-map comparisons. The request fast path is compared with the original
strict parser on 44,274 cases, including 8,092 admitted cases. Targeted sanitizer
and guard-page checks were run during development; CTest is a Release build.

The selected image and a matching-source mixed RAW/packed resource driver both
pass with datasets larger than the 128 MiB memory cap, swap disabled and zero OOM
events. The mixed driver's source build reproduces the selected production binary.
Raw gate receipts and source/image identities accompany the report. Public tests
are not a substitute for the unpublished formal cases; process kills do not
simulate power loss.

## Gap to 5500

4203.681454 to 5500 is a 30.8377% increase in the displayed number. That is not
the required speedup: the documented E is a bounded weighted function of six
ratios, with epsilon smoothing, and its display mapping and reference metrics
have not been supplied.

As an explicitly conditional lower bound, if display=10000*E, the required
delta is 0.1296318546. For f(R)=R/(1+R), the largest possible improvement from
factor s is `(sqrt(s)-1)/(sqrt(s)+1)`. Even at the most favorable unknown starting
ratios, attaining this delta requires at least 1.6845x improvement of all six
epsilon-adjusted costs, or 2.4062x of both time costs with B/M fixed, or 3.8374x
of query time alone. These are optimistic necessary bounds, not sufficient
targets, and do not establish that this candidate reaches 5500.

## Reproduction

Build the reference and candidate from their exact commits with the pinned
Dockerfile. Then use three fresh output paths and run serially:

```sh
python3 tests/benchmark_matrix.py matrix.json results.json \
  --docker-client /path/to/matching/docker
```

The script documents the configuration: immutable image IDs, exactly three
distinct seeds, distribution `default`, `normal` or `uniform64`, and optional
balanced orders. The archived configuration includes the rejected center image;
replace it with the two exact built images to reproduce AB/BA/AB comparisons.
NumPy is a test dependency only. `benchmark_lifecycle.py` implements the exit
checks; workload/oracle/resource accounting remain in the existing drivers.
The archived cold-query driver records its original local paths and binary hashes;
adapt those paths to freshly exported exact-image binaries before reproducing it.
