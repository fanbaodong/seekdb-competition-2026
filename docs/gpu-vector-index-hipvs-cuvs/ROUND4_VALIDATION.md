# AMD V5 round 4: GPU graph refinement

Base: `4ba139f09a98796c18c634a1be3af6234f7184f7` (official 16.488/20,
build 2.277x, query 3.828x, gates pass). Branch:
`competition/24-amd-v5-round4`. The previous passing branch is preserved.

**Delivery status:** complete local build, correctness and SQL/restart checks
pass. Resource-gate verification is incomplete: SIFT's higher-frequency
stage sampler exceeds 1.25x the earlier frozen-control peak. Do not treat
this candidate as already passing the official memory gate or as full-score.
The user requested this current candidate for online evaluation before the
remaining same-sampler control was retrieved. No platform submission is made
by the assistant.

## Change and rationale

Stage timing isolated host-driven graph refinement after fixed-library
NN-Descent as avoidable work. The bridge moves FP32 distance ordering,
detour ranking, reverse-edge selection and stable unique merging to the GPU.
A shared ID-to-rank hash table replaces repeated linear neighbor lookups.
Rank-ordered reverse kernels retain reference rank priority. The completed
graph is attached to the fixed hipVS CAGRA index and queried by its original
search implementation.

The algorithm reference is hipVS `f96a663d0a4441d6f5344bd3ef552b71ae7b370b`,
`cpp/src/neighbors/detail/cagra/graph_core.cuh`. Installed hipVS libraries
are unchanged. Every input row is processed at original FP32 precision.
The CPU index implementation and SQL behavior are inherited unchanged.

Global defaults: graph/intermediate degree 192/192, NN-Descent internal
pool 288, eight NN-Descent iterations, CAGRA AUTO search with 128 random
entry samplings, search width 8 and internal top-k minimum 512. More query
entry exploration preserves recall margin while reducing construction work.
No configuration depends on dataset identity, query text or benchmark size.
Unsupported algorithms/shapes retain the original fixed-library path;
`OB_CUVS_DEVICE_GRAPH=0` selects it explicitly. The baseline preset also
retains the original path unless explicitly overridden.

Device scratch is released at last use: vectors after distance sorting, raw
graph after detour ranking, and all graph scratch after synchronous host
copy, before allocating the persistent CAGRA index. RAII handles failures.
This reduces the measured GPU-stage peaks from 1.423/1.551 GB in the preceding
candidate to 1.230/1.294 GB for SIFT/Gaussian.

## Validation

Real AMD Radeon PRO W7900 (`gfx1100`), ROCm 7.2.4, fixed `/opt/hipvs`,
16-core CPU quota. Candidate and frozen V5 databases were compiled from
source. Frozen commit: `634888d9b037153fa143d2c913ba4b25503e1d62`.
All 8,998 frozen Git blobs and 9,138 restored round3 blobs were checked.
Seventeen missing locked Rust packages were recovered from the official
registry and verified against Cargo.lock without modifying the lock file.
The final bridge was compiled and the database relinked against that exact
library. Source/binary hashes and exit codes are in `validation/round4`.

- Eight stage cases compare against an independent CPU reference: distance
  ordering, detour counts/ranks, reverse indegrees and rank priority, and
  insertion-style merging. Dimensions 37/128/256, non-power-of-two row counts,
  and degrees 32 through 256 pass.
- Invalid build inputs, changed query shapes, concurrent searches, workspace
  reuse, persistence and explicit original-path fallback pass.
- SIFT 128D, independent Gaussian 256D and clustered 256D use 250,000 vectors
  and 4,096 queries with recomputed exact top-100 references and input hashes.
  A separate Gaussian rebuild also passes. Batch results are diagnostic only.
- Full SQL on SIFT/Gaussian includes fresh DDL and the first legal query in
  build time, 4,096 individual top-10 and top-100 queries, arbitrary external
  IDs, unique legal results, CPU index availability, restart and full recall
  after restarting. Lifecycle logs verify GPU construction, GPU snapshot
  restoration and no CPU fallback.

## Same-instance full SQL comparison

Each row is one fresh full SQL run, not a three-run median. Control is the
frozen V5 GPU implementation, not CPU VSAG. This is local diagnostic data,
not the official hidden dataset or an official score.

| Dataset | Frozen build s | Candidate build s | Build ratio | Candidate Recall@10 / @100 | Query QPS geometric ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| sift | 21.804682 | 5.576764 | 3.910x | 0.999951 / 0.999976 | 4.238x |
| gaussian | 22.487365 | 7.478341 | 3.007x | 0.985938 / 0.974744 | 3.351x |

## Resource status: still requires verification

The candidate has a 20 ms internal stage sampler and an external driver
sampler. The older frozen GPU-only run used a 100 ms external sampler.
Their observed peaks differ; neither sampler proves an instantaneous peak.
The larger candidate stage measurement must not be discarded just because
the external driver missed it.

| Dataset | Earlier frozen peak bytes | Candidate GPU-stage peak bytes | Candidate driver peak bytes | Stage/control ratio |
| --- | ---: | ---: | ---: | ---: |
| sift | 930410496 | 1230348288 | 1100324864 | 1.322x |
| gaussian | 1058582528 | 1293508608 | 1165582336 | 1.222x |

SIFT's 1.322x comparison is above the 1.25x limit; Gaussian's comparison is
below it. A frozen-control rerun with the same 20 ms stage sampler was
started, but its result has not been retrieved at this delivery point.
Possible online resource-gate failure remains a known limitation.
No official test, timing/scoring logic, dataset or fixed hipVS library changed.

## Restart checks

An earlier local assertion demanded identical approximate neighbor lists.
Repeated searches on the same live handle also had small differences; a
250K graph round-trip verified every graph edge bit for bit. The SQL check
therefore validates legal unique IDs, complete post-restart recall with a
maximum decline of 0.005, CPU availability, real GPU restore and no fallback.
Initial lifecycle markers are saved before log rotation. Original failed
experiments remain in the topic's local checkpoints.

## Reproduction and recovery

Follow `INSTANCE_BACKUP.md`. The cloud instance expires after four hours,
including its files. Sources/scripts originate locally; completed results
and logs are downloaded with archive and per-file SHA256 verification.

```bash
HIPVS_ROOT=/opt/hipvs ROCM_ROOT=/opt/rocm \
  tools/hipvs_bridge/build.sh /tmp/amd-round4-bridge/libseekdb_cuvs_bridge.so --bench
export LD_LIBRARY_PATH=/tmp/amd-round4-bridge:/opt/hipvs/lib:/opt/rocm/lib:/opt/rocm/lib/llvm/lib
/tmp/amd-round4-bridge/test_device_graph
/tmp/amd-round4-bridge/test_search_workspace
/tmp/amd-round4-bridge/test_persistence
OB_CUVS_DEVICE_GRAPH=0 /tmp/amd-round4-bridge/test_search_workspace
```

Build seekdb using the official procedure with `OB_BUILD_CUVS=ON` and
`CUVS_BRIDGE_LIB` pointing at the exact library above. Dataset generation and
exact references: `tools/hipvs_bridge/FULLSCALE_COMPARE.md`. The SIFT subset
uses the first 250K training vectors and first 4096 test vectors, recomputing
truth for this subset. `validation/round4/validate_fullscale_sql_mem.py --help`
describes observer, bridge, data, reference and new output paths. This adds
stage memory sampling to the existing SQL regression, requiring NumPy and
PyMySQL 1.1.2. Use a dedicated disposable test instance: the runner creates
its own database and restarts its own observer process.

Latest local full-results checkpoint: `20261103T032829Z`, 623 verified files,
archive SHA256 `225ede3fd765a0a809e682eb0b995ebc8776f59523be4d93828a2dac376729b1`.
Complete exact source recovery is packaged again after the final Git commit.
The N binary archive was created in the instance; its local download was
not confirmed before browser control was stopped. The locally saved exact
source, offline toolchain and validation records permit rebuilding.
