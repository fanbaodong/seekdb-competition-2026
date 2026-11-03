# AMD V5 round 5: bounded graph scratch and explicit GPU target

Base: `2236e12a1df752ea4838c36579a7d5d0adc8f31c`.
Branch: `competition/24-amd-v5-round5`.
The officially passing round3 branch remains available.

## Problem and change

Round4's SIFT GPU-stage peak was previously measured at 1,230,348,288
bytes, over 1.25 times an older frozen-control measurement. That comparison
used different sampler frequencies. The platform subsequently reported
execution failure without a diagnostic code, so the specific online cause
cannot be established from that result alone.

This change reduces scratch lifetimes without changing the graph algorithm:

- Allocate the ranked graph only after distance sorting has released its
  temporary FP32 vector copy.
- Merge reverse edges into the ranked graph itself. Each block reads only
  its own graph row, and all inputs are loaded before the first barrier and
  any output write. The separate merged graph allocation is eliminated.
- Keep the existing release of all graph scratch before CAGRA index attach.
- Compile HIP device code explicitly for `gfx1100` by default, including
  test executables. `HIP_ARCH` permits an explicit operator override.
  The official build command needs no additional arguments or dependency.

The in-place merge is checked edge-for-edge against both the former
out-of-place GPU merge and an independent CPU insertion reference. Raw
detour input and output remain separate because that stage reads other rows.
All vectors remain FP32. Graph/search parameters, dataset size, fixed hipVS
libraries, CPU SQL behavior and evaluation scripts are unchanged.

## Environment and build provenance

New ephemeral Radeon instance started approximately 2026-11-03 12:17 +08.
ROCm 7.2.4, gfx1100, 16-core CPU quota. Restored database executables were
compiled from source in round4; all eight archive members were rehashed.
Database sources are unchanged this round. The candidate bridge and all
bridge tests were rebuilt from the new sources on this instance.
This reuse is only for local diagnostics; the submission contains source,
and the platform builds it using the official procedure.

| Artifact | SHA256 |
| --- | --- |
| Candidate database | `587998013ed13131a8900ab7e4c716051a656750c344d6537aefeb8feaafcf69` |
| New candidate bridge | `5e8cb0675ed01775ccf5143457bda291b6af01c283e299e33f65052212dea29a` |
| Frozen V5 database | `ff69e34b57d009e58f8179614fc99e23e0d349aacf9ce8f49f07fe3cd3e19c1e` |
| Fixed libcuvs_c.so | `b63211897276e0a6911bb534fe77c8b0b59f31c50af1df2f108845f06ad46ebf` |
| Fixed libcuvs.so | `5ccf012af5923c687cd2d22149740a410ca69e0aa51223a6386ba6fc129c967a` |

Frozen source commit: `634888d9b037153fa143d2c913ba4b25503e1d62`.
Both fixed libraries match the preceding instance byte-for-byte.

## Full SQL comparison

Each run imports all 250,000 FP32 vectors and executes 4,096 individual
queries for each of top-10 and top-100, using independently recomputed exact
references. Build time includes fresh DDL and the first valid query.
Candidate runs also verify CPU index availability, arbitrary external ID
mapping, unique legal result IDs, full post-restart recall, real GPU snapshot
restoration and no CPU fallback. All five SQL runs pass.

The order is candidate SIFT, frozen SIFT, frozen Gaussian, candidate
Gaussian, then the previous round4 binary on SIFT. No compiler or profiler
work overlaps these measurements. All use the same local configuration,
including a 12G datafile and a 6G memory budget in separate data directories.

| Dataset | Frozen build s | Candidate build s | Build ratio | Query QPS geometric ratio | Candidate Recall@10 / @100 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Public SIFT 128D | 20.543861 | 5.568214 | 3.6895x | 3.9557x | 0.999976 / 0.999973 |
| Independent Gaussian 256D | 22.143127 | 7.273131 | 3.0445x | 3.2099x | 0.985864 / 0.974846 |

Restart recall is 0.999976 / 0.999973 for SIFT and 0.985645 / 0.974849
for Gaussian. The small ANN difference is below 0.005; all result IDs remain
valid and unique. The frozen Gaussian recall is 0.953345 / 0.899116.

## Matched memory measurement

Both frozen and candidate use the same 20 ms GPU-stage sampler. An external
20 ms driver sampler and actual loaded-library hashes are also recorded.
The stage includes data load, GPU index build and top-10/top-100 queries;
CPU and restart measurements are separate. Sampling does not prove an
instantaneous allocation maximum, but the observed margin is now substantial.

| Dataset | Frozen stage peak bytes | Candidate stage peak bytes | Ratio |
| --- | ---: | ---: | ---: |
| SIFT | 930402304 | 988151808 | 1.062069x |
| Gaussian | 1058598912 | 1116332032 | 1.054537x |

The old round4 binary on the same new instance measured 1,100,324,864 bytes
for SIFT (1.182633x), lower than its earlier 1,230,348,288-byte observation.
Both measurements are retained: this variation means memory cannot be
claimed as the proven cause of the platform's execution failure. Round5
reduces simultaneously live graph allocations regardless of sampling.

## Correctness and additional diagnostics

Eight CPU-reference graph-stage cases pass, with dimensions 37/128/256,
non-power-of-two row counts and degrees 32 through 256. Invalid inputs,
workspace growth/reuse, changed query shapes, concurrent searches,
persistence and the original fixed-library fallback also pass.

Three default-configuration ABBA comparisons also pass: public SIFT 128D,
independent Gaussian 256D and independent clustered 256D. Each comparison
builds four fresh graphs on all 250K vectors and evaluates all 4096 queries
at both k values in separate single-query and batch calls. The comparison
library is the preceding round4 bridge, not the frozen scoring baseline.
Every candidate recall is at least 0.95 and no paired recall drop exceeds
0.005. Gaussian single-query R@10 is 0.986084–0.986304 and R@100 is
0.974746–0.974917; its batch R@100 is 0.958552–0.958569. These repetitions
show no meaningful performance change from round4: the memory change is
intended to improve delivery and resource reliability, not claim a new
algorithmic speedup over that version.

An earlier local comparison failed its stricter 0.95 Top-100 threshold
because it explicitly selected historical experiment settings (160/256,
50 iterations, two random entries) instead of the production defaults.
Both libraries returned about 0.915–0.918 with those settings and all paired
deltas passed. That failure is preserved in `extra/paired-gaussian`; it is
not relabeled as a pass. `--runtime-config default` now tests the actual
library defaults with no overrides. Input, exact references and all recall
assertions remain unchanged.

### Reproduced compiler portability failure

Compile the same current sources using the preceding build script, while
GPU visibility is disabled (`ROCR_VISIBLE_DEVICES=-1`,
`HIP_VISIBLE_DEVICES=-1`). The controlled environment also sets
`HCC_AMDGPU_TARGET=gfx000`; this value does not determine hipcc's result in
this installation. Compilation unexpectedly succeeds, but inspecting the
binary shows a `gfx906` device object. Running the workspace regression on
the real gfx1100 GPU then terminates with SIGSEGV (return code -11), twice.
`ldd` verifies that this exact library is loaded.

Under the same hidden-GPU compilation environment, the new build script
emits `gfx1100`; the same regression exits 0 and prints `search workspace
PASS`. This establishes a reproducible build portability defect and its
fix. It does not establish whether the competition worker used that exact
environment in the failed online attempt. The original expected-compile-
failure assertion is retained in the logs as a failed diagnostic assumption.

### Real GPU trace

After all timing comparisons, `rocprofv3 --kernel-trace --hip-trace` runs
the workspace/shape/concurrency regression. It exits 0 and captures 19
distinct kernel names, including fixed-library NN-Descent kernels, custom
`sort_edges`, `detour_rank`, `reverse_column`, `merge_reverse`, and the
fixed-library `cagra::detail::multi_cta_search::search_kernel`.
This is a local small-suite GPU execution trace, not the organizer's GPU
gate verdict. Raw kernel/HIP CSV files are in the locally verified archive;
kernel counts, names and raw-file hashes are committed as evidence.

### Evidence

See [validation/round5](validation/round5/README.md), including every SQL
result, both failed diagnostic attempts, runtime library resolution,
source/binary hashes, repeated comparisons and trace summaries. All 26
bridge source/script files match the uploaded tested contents after normal
LF normalization. No database source changed after the round4 full build.

## Limits and recovery

These are local measurements, not an official score. Gaussian and clustered
data do not replace Hidden250K, and an opaque platform failure cannot be
guaranteed absent without the platform's own result. No platform submission
is performed by the assistant.

Sources and scripts originate locally. Follow `INSTANCE_BACKUP.md`: the
instance and its files expire every four hours. Each stage is downloaded
and checked by archive SHA256 and per-file hashes. Exact Git blob recovery
archives are generated after commit, without export-subst transformations.

Final local checkpoint: `amd-round5-checkpoint-20261103T050628852618Z.tar.gz`,
222 verified files, SHA256
`d28ee9113b272af17518e443561095ac87d996d43f7ed4de20edc295555d23f6`.
New bridge/test binaries: `amd-round5-validated-bridge.tar.gz`, seven verified
files, SHA256 `9457e629bfbc7f4676303d370769b09f0c552240308bfd8530fab5b604d8a3b9`.
The unchanged candidate/frozen database binaries remain in the separately
verified `amd-round4-n8-validated-binaries.tar.gz` archive.
