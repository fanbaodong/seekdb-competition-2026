# AMD V5 round 3: build and search optimization

This revision continues `92cd411b627cd178311a49a610d89b2b35305f01`, whose
reported official score was 14.520/20 (build 1.951x, query 1.994x, gates pass).
It descends from frozen V5 `634888d9b037153fa143d2c913ba4b25503e1d62`.
The results below are local validation, not a new official score. Hidden250K
is unavailable; synthetic 256-dimensional data cannot certify its gates.

## Changes and rationale

The fixed hipVS C API initializes the search algorithm to `SINGLE_CTA`.
Explicitly selecting its supported `AUTO` mode makes the library choose the
kernel for the actual query batch. The SQL workload submits individual queries;
the former default was a substantial bottleneck on the tested gfx1100 GPU.
The hipVS implementation and its search results are not replaced.

NN-Descent now uses final/intermediate graph degrees 192/192 and 30 iterations,
instead of 160/256 and 50. A larger final graph retains candidates while the
smaller intermediate graph reduces construction work. These defaults apply to
all dimensions. Search retains itopk=512, width=8 and two random samplings.
Parameter sweeps with lower recall, including tested IVF-PQ variants, were
rejected. Inputs, stored vectors and external distances remain FP32/L2.

Each index handle retains GPU query/output workspace and its search-parameter
object. Every call uploads and searches its complete input; no results or
input-dependent graphs are cached. A per-handle mutex protects resource and
workspace reuse. Buffer growth preserves the previous allocation on failure;
dimensions/counts are checked before multiplication. Stream synchronization
precedes readback and reuse; distance-copy failures propagate. Shape-specific
parameters are reset on every call. Freeing a handle requires all callers to
have finished, as documented in the C API.

The existing host CPU quota policy and persistent GPU worker from round 2 are
unchanged. The frozen parameter preset remains a tuning diagnostic only: it
does not restore the frozen binary or its host scheduling.

## Environment and source provenance

Validation ran on 2026-11-02 in the Radeon `seekdb-hipvs` workspace, gfx1100,
ROCm 7.2.4, with a 16-CPU cgroup quota. hipVS libraries were the workspace's
preinstalled `/opt/hipvs` binaries. Their SHA256 identities and actual loaded
library paths are recorded in [the evidence directory](validation/round3/).
The fixed upstream revision is
`f96a663d0a4441d6f5344bd3ef552b71ae7b370b`; those library files were not edited.

The bridge and a clean full seekdb build completed with exit 0 using the
official RelWithDebInfo/UNITY/LLD/CUVS=ON/TRACE=OFF settings, eight parallel jobs
and the preinstalled offline dependencies. The full candidate build took
530.66 seconds. LF-normalized local production sources were checked against
the files compiled remotely. Runtime library maps independently confirm that
the new bridge was loaded rather than an older workspace library.

## Correctness and build measurements

`test_search_workspace` passes on the GPU: changing query counts/top-k, fresh
query values, invalid/overflowing dimensions, exact FP64 distance checks,
legal unique IDs, three concurrent callers, and the same cases after snapshot
reload. The existing persistence regression also passes.

Fresh-graph bridge comparisons use 250,000 rows and 4,096 independent queries
per dataset, both top-10 and top-100. The order is old/new/new/old. Exact
references are recomputed for these input files and bound by SHA256; queries
are not selected from indexed rows. See the raw records for both batch and
single-query measurements; only single-query results are summarized here.

| Dataset | Old build seconds, two runs | New build seconds, two runs | New recall@10 | New recall@100 |
| --- | --- | --- | --- | --- |
| Public SIFT 250K x 128 | 10.081 / 9.227 | 6.226 / 6.010 | >=0.99995 | >=0.99996 |
| Independent Gaussian 250K x 256 | 9.713 / 10.721 | 5.938 / 5.991 | >=0.95637 | >=0.91743 |
| Independent clustered 250K x 256 | 11.114 / 10.757 | 7.225 / 6.323 | 1.0 | >=0.99999 |

Compared with the old bridge, single-query throughput increased roughly
2.8x on SIFT, 4.4x on Gaussian data and 3.5x on clustered data. All measured
candidate recalls exceed their local absolute floors and are within 0.005 of
the same-input frozen graph/search-parameter controls. Those controls do not
substitute for a full frozen database comparison.

Device-wide VRAM counters sampled every 20 ms peaked below 5.7 GiB for the
candidate bridge runs, within 1.25x their controls. This is a diagnostic of
visible device counters, not the organizer's per-process profiler gate.

## Full offline SQL regression

The database tests first load all 250,000 vectors without an index, then time
the specified offline `CREATE VECTOR INDEX` plus its first legal query.
They execute all 4,096 single-row SQL queries at each top-k, check arbitrary
non-contiguous ID mapping and exact-reference recall, exercise `lib=vsag`, and
restart the database to verify the persisted GPU graph. New dedicated data
directories are used, with 6 GiB memory budget and a 20 GiB datafile. The test
client's JSON/ID checks are included in local QPS, so these are not official
QPS estimates.

| Dataset | DDL + first query (s) | QPS top-10 / top-100 | Recall@10 / @100 | Restart |
| --- | ---: | --- | --- | --- |
| Public SIFT | 9.2966 | 923.69 / 581.56 | 0.999951 / 0.999966 | PASS |
| Independent Gaussian 256D | 11.1047 | 935.49 / 619.78 | 0.958813 / 0.917886 | PASS |

Both CPU indexes remained queryable with legal unique IDs after restart.
Snapshot lifecycle logs confirm real GPU construction and reload, with no
lazy VSAG fallback. CPU recall is retained as a diagnostic, not subjected to
the GPU recall threshold.

## Reproduction

### Same-machine frozen V5 control

The original frozen V5 source was reconstructed and checked against its Git
blob manifest, then built separately using the same official CMake settings.
Its original bridge build script and library were retained. Both full SQL
controls passed and used the same inputs, exact references, server settings
and test client as the candidate; no candidate host-runtime policy was linked
into the frozen control. The control build completed in 501.70 seconds.

| Dataset | Frozen DDL + first query (s) | Candidate (s) | Build ratio | Query QPS ratio top-10 / top-100 |
| --- | ---: | ---: | ---: | --- |
| Public SIFT | 21.2327 | 9.2966 | 2.284x | 6.756x / 4.529x |
| Independent Gaussian 256D | 23.6750 | 11.1047 | 2.132x | 7.679x / 5.326x |

SIFT recall was identical to the frozen control. Gaussian recall increased
from 0.952979/0.898877 to 0.958813/0.917886. Both controls also passed the CPU
and GPU restart checks. The unrounded inputs and ratios are in
[`full-sql-comparison.json`](validation/round3/full-sql-comparison.json).
**These local build ratios remain below 3x; this revision has not established
a full-score result.** The official data, hardware quota and harness differ.

The candidate's CPU VSAG diagnostic builds took 88.57 seconds on SIFT and
178.87 seconds on Gaussian data. They are basic integration checks, not a
quality-matched CPU/GPU speedup comparison: CPU recall was lower, especially
for Gaussian data. They are not used as the frozen scoring baseline.

### Rejected graph-construction experiments

Direct NN-Descent graph import through the fixed CAGRA API reduced bridge
construction to about 3.2--3.7 seconds, but Gaussian recall fell to about
0.915/0.861 and failed the relative quality gate. Adding reverse edges improved
quality but did not provide a safe recall margin. A 256-degree reverse graph
also failed the fixed search call. These isolated experiments and their
failures are preserved locally; none are part of the production defaults.

### Commands and evidence handling

The current workspace expires after four hours, including its files. Follow
[`INSTANCE_BACKUP.md`](INSTANCE_BACKUP.md) before running these commands.

Build using the official commands in the contest documentation. Add `--bench`
only when building local bridge regression executables:

```bash
HIPVS_ROOT=/opt/hipvs ROCM_ROOT=/opt/rocm \
  tools/hipvs_bridge/build.sh /tmp/amd-round3-bridge/libseekdb_cuvs_bridge.so --bench
export LD_LIBRARY_PATH=/tmp/amd-round3-bridge:/opt/hipvs/lib:/opt/rocm/lib:/opt/rocm/lib/llvm/lib
/tmp/amd-round3-bridge/test_search_workspace
/tmp/amd-round3-bridge/test_persistence
```

For data preparation and exact-reference generation, follow
[`FULLSCALE_COMPARE.md`](../../tools/hipvs_bridge/FULLSCALE_COMPARE.md).
Public SIFT uses the first 250K training vectors and first 4096 test vectors
from the [ANN Benchmarks SIFT file](https://ann-benchmarks.com/sift-128-euclidean.hdf5).
The reference is recomputed for the subset, not copied from the million-row
dataset. `validation/validate_fullscale_sql.py --help` documents the full SQL
runner's required observer, bridge, dataset, reference and new output paths.
It needs NumPy and PyMySQL; the tested client version was PyMySQL 1.1.2.

Official scoring must still run the frozen baseline and candidate in the
same round on both official datasets. Passing these local tests establishes
the recorded functionality and performance only; it does not guarantee a
particular hidden-data score.
