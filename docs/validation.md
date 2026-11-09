# Local validation — 2026-11-09

This is a pre-protocol development snapshot. No official tests or platform scores
are available. Test inputs and reported metrics below are supplemental local ones.

## Correctness

- Final Linux Docker image: 9 core suites, **19,480 assertions, 0 failures**.
- Parser: 18 accepted / 36 rejected statements, boundary checks and 10,000
  deterministic random inputs passed. The earlier standalone parser and core
  builds also passed ASan/UBSan before the final performance changes.
- Fork/SIGKILL tests preserve confirmed commits, discard uncommitted transactions,
  allow an unacknowledged batch entirely or not at all, and reopen repeatedly.
  They do not claim deterministic fault injection at every recovery instruction.
- Actual stdin/stdout adapter smoke passed JSON framing, streaming, Unicode,
  errors, transaction rollback and EOF/reopen rollback. This checks only the
  opt-in local transport, not an official protocol.
- A container with **128 MiB memory, no swap, 2 CPU quota and no network** stored
  **246,272,640 bytes** (15,000 vectors, 4,096 dimensions), reopened, returned exact
  TopK, and streamed all rows in PK order. `memory.events` reported `oom=0`,
  `oom_kill=0`; its 128 MiB peak includes reclaimable file cache. `max` events are
  memory reclaim pressure, not successful allocation of unlimited RAM.

Raw results are in `artifacts/core-tests.txt`, `resource-test.txt` and
`adapter-test.txt`. The resource/adapter run used the AVX2+streaming build; the
final change only replaced numeric parsing and was covered by final core tests
and all three final benchmark rounds.

## Performance experiments

10,000 rows / 128 float32 dimensions / 100-row committed batches / 1,000 queries /
K=10 / half filtered. Seeds 6109, 6110 and 6111. Each round uses a fresh named
Docker volume, 2 CPU quota, 512 MiB limit, no swap and no network. Queries use
exact scanning. All returned IDs/order/distances match an independent full-sort
oracle; every row is verified after reopening. Both filtered/unfiltered recalls
are **1.0 in every round**.

| Build | Write time median (s) | 1,000-query time median (s) |
|---|---:|---:|
| Initial SSE2 development build | 0.583919 | 0.380701 |
| AVX2 dispatch + streaming | 0.683299 | 0.217785 |
| Final, also direct numeric parsing | 0.567290 | 0.217976 |

Final query time is about **42.7% lower** than the initial build. Initial-to-final
write timing differs only modestly and disk timing varied across rounds; no strong
end-to-end write speedup is claimed. A separate alternating five-round parse
microbenchmark measured 89.862 ms versus 29.884 ms (3.01x) for 10,001 vectors, with
identical float32 results and extreme-value behavior. Its source and raw output
are included as `tests/vector_parse_benchmark.cpp` and
`artifacts/vector-parse-benchmark.txt`.

All benchmark files are ~5.65 MB. `harness_peak_rss_kib` includes the generator,
stored queries, independent oracle and the engine: **it is not database-only
memory or official cgroup M**. File size is not physical I/O B. Timing excludes
external pipe transport, process launch and the independent correctness check;
it is not official T. No official E, rank or score has been computed.

| Final seed | Write (s) | Query (s) | Restart (s) |
|---|---:|---:|---:|
| 6109 | 0.591217 | 0.227786 | 0.005213 |
| 6110 | 0.540552 | 0.205268 | 0.005159 |
| 6111 | 0.567290 | 0.217976 | 0.005334 |

Raw JSON: `artifacts/initial-*.json`, `optimized-*.json`, `final-*.json`.
Initial image ID: `sha256:e5a3b8d634f6ed3d9ff509e121c27120dd9a5f9e9cab88c4df3aa7a3869f1725`.
Final image ID: `sha256:c01f4afe2d8a78680de21b2370c3782d0b22ca55861c3469d03deb325118098d`.
These are local build identifiers, not platform-locked images.

Example reproduction from repository root:

```sh
docker build -t minivectordb:round2-local .
docker run --rm --network none --cpus 2 --memory 256m --memory-swap 256m \
  --entrypoint core_tests minivectordb:round2-local --data-root /data/tests
docker run --rm --network none --cpus 2 --memory 512m --memory-swap 512m \
  --entrypoint core_benchmark minivectordb:round2-local --data-root /data/bench --seed 6109
python tools/check_local_adapter.py --image minivectordb:round2-local
```

## Next official integration

Read the frozen package before defining transport/errors/ready/exit/mode behavior;
run public correctness and recovery tests; verify official limits and workloads;
address any data/index/sort/compaction constraints listed in `design.md`; measure
official baseline and cgroup I/O/memory; then build a formal submission. Current
Docker defaults to help rather than pretending the development transport is final.
