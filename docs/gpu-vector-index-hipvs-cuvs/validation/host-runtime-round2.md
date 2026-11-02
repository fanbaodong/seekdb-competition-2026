# Host CPU scheduling, AMD V5 round 2

The preceding submission `ae423df40a16d8dc489779806fd93690ecf1017e`
received 11.254/20 in the official assessment, with build=1.510x,
query=2.092x and gates=pass (user-provided result, 2026-11-02).
This change preserves its default NN-Descent graph parameters 160/256/50
and CAGRA search settings 512/8/2.

## Cause and implementation

The development container exposes 128 CPUs in its affinity mask but has a
16-core cgroup quota. Unbounded OpenMP teams and active waiting exhaust the
quota while NN-Descent alternates host processing and GPU kernels. The fixed
hipVS implementation also creates new `std::thread` roots, so setting only the
calling thread's OpenMP ICV does not reliably limit subsequent teams.

At process startup, the bridge reads affinity and applicable cgroup v1/v2 CPU
limits and configures the same LLVM libomp used by hipVS via its public
`kmp_set_defaults` API. It defaults to passive waiting and zero blocktime,
while preserving explicit user waiting settings and lower thread limits.
The policy does no GPU work and changes no graph, vectors, scoring queries,
or library implementation. A local diagnostic environment variable can disable
the policy. This is process-wide startup configuration, not a temporary change
around each index build.

The host C++ source is compiled separately from hipcc's HIP device pass; the
bridge links the fixed libomp and records its ROCm library search directory.

## Measurements and limits

The local comparison baseline is the previous candidate's bridge with the same
graph/search parameters and no new scheduling policy. It is **not** the frozen
`634888d9` official database baseline. Each ABBA process builds a fresh graph,
checks its snapshot, and performs 4096 independent Top-10 and Top-100 searches.
No performance run overlaps database compilation. Exact references are
recomputed from FP32 input using sorted float64 distances.

| Dataset | Previous build seconds (A1/A2) | New build seconds (B1/B2) | Build through first query speedup |
|---|---:|---:|---:|
| Public SIFT, 250K x 128 | 25.6876 / 27.4380 | 10.7812 / 9.8266 | 2.575623x |
| Synthetic Gaussian, 250K x 256 | 26.7497 / 25.3368 | 10.4433 / 10.6556 | 2.464502x |
| Synthetic clustered, 250K x 256 | 26.0035 / 27.1485 | 10.6006 / 10.7089 | 2.489935x |

SIFT single-query recalls exceed 0.9999 for both k values. The worst paired
decrease is 0.000024414 at Top-10. Query throughput is effectively unchanged
(paired geometric ratio 1.005827x).

Gaussian Top-100 recall is approximately 0.914 for **both** implementations;
therefore this diagnostic's absolute 0.95 test fails and is retained as failed.
The worst paired Top-100 decrease is 0.000695801, below the 0.005 comparison
limit. Its query throughput ratio is 1.009359x. This synthetic distribution
does not substitute for the official hidden data.

Clustered Top-10/100 recall is 1.0 for every run, with no paired decrease;
its single-query throughput ratio is 1.006708x.

The first SIFT run uses the pre-review namespace helper; the Gaussian runs use
the corrected helper that ignores unrelated cgroup bind mounts. Both detect
the same actual 16-core quota. The later RUNPATH addition changes library
discovery, not scheduling or graph parameters. Raw reports record each binary
hash so these stages remain distinguishable.

The complete database build passed the official RelWithDebInfo/UNITY/LLD,
CUVS=ON, TRACE=OFF CMake configuration. No compiler, lockfile, or fixed hipVS
implementation was replaced. Cargo's existing offline cache was sufficient.

The local SQL/restart regression passed on 10000 x 128 FP32 vectors and 100
queries with random non-contiguous external IDs. GPU Recall@10/100 is 1.0,
offline DDL through first query is 1.471514 seconds, and Top-10/100 QPS is
477.362927/374.015989. Restart preserves GPU result IDs, and CPU VSAG remains
usable. CPU Recall@10/100 is 0.639/0.6495, identical to the earlier frozen V5
sample; it is retained as a diagnostic, not hidden behind a GPU threshold.
Both actual server processes mapped one fixed ROCm LLVM libomp and the expected
final bridge, with no libgomp. The initial SQL script stopped before database
startup because PyMySQL was missing; that log is retained. Installing its
pinned test-only driver into an isolated directory resolved it.

Selected original reports, logs and source/binary manifests are in
[`results/20261102-round2`](results/20261102-round2). The full local evidence
archive is `amd-round2-final-evidence.tar.gz`, 114525 bytes, SHA256
`a18a764ada91e8158b98bb40a543449c639d96f2fb0687033d167c6e81508cb0`.
All 197 manifested members were verified after downloading. All 24 compiled
bridge/tool source files match the staged Git bytes. Historical upload
manifests describe their earlier snapshots; `FINAL_SOURCE_SHA256.json` and
`FINAL_BINARY_SHA256.json` identify the final SQL-tested artifacts.

These local bridge ratios and small SQL checks cannot establish an official
score, full-size SQL resource gates, or hidden-data recall, and do not guarantee
full marks. Official evaluation remains necessary.

## Reproduction

See `tools/hipvs_bridge/FULLSCALE_COMPARE.md` for the independent-process
comparison and provenance checks. `test_host_cpu_budget.cpp` exercises cgroup
mount/namespace mapping; `test_host_cpu_runtime.cpp` additionally supports a
real fixed-libomp probe that initializes OpenMP before the bridge policy and
checks the main root and a newly created `std::thread`.

The benchmark harness was corrected to compute distance-sorted references and
query Top-10 separately from Top-100. Nine CPU/stub regression checks cover
those semantics, malformed data, invalid IDs and ties. These are harness tests,
not GPU or SQL acceptance tests.
