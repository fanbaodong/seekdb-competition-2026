# Full-size local bridge comparison

`fullscale_compare.py` is a **local bridge** test on 250,000 FP32 vectors with
exactly 4096 queries. Dimension is selected with `--dim 128` (default) or
`--dim 256`; `--dataset-label` describes the input in every summary and is
propagated to reference preparation. The default label is `public SIFT` for
128d. A 256d invocation requires an explicit label to avoid misidentification.
It is not the official SQL
assessment, does not access hidden data, and cannot establish GPU profiler or
resource gates. Its comparison library is explicitly supplied by the operator
and identified by its SHA256; this is **not** an official frozen V5 score.

Build the corrected `bench_cagra.cpp` against each bridge separately. Pass both
executables and their library directories explicitly. The script records hashes
and checks `ldd` so a preinstalled workspace bridge cannot silently replace the
requested library. It does not disable the candidate runtime policy: both
processes receive a cleaned OpenMP environment, and each library uses its own
normal policy. To compare against the old policy, supply the actual old library;
passing the new library twice is not a baseline comparison.

Required files in the input directory:

- `base.f32`: exactly 128,000,000 bytes (250000 x 128 FP32).
- `queries.f32`: exactly 2,097,152 bytes (4096 x 128 FP32).

For 256d these sizes are 256,000,000 and 4,194,304 bytes respectively. Dimensions
are included in reference manifests and checked before reusing references.

References are computed from these inputs by `exact_ground_truth.py`, using
float64 distances and sorting by distance/ID. A separate subprocess sets BLAS
thread counts to 16 before importing NumPy. Both input files, reference file and
reference tool are hashed. A cached reference is accepted only when all those
identities and dimensions match; no index graph or GPU state is cached.

Prepare references without running GPU code:

```bash
python3 tools/hipvs_bridge/fullscale_compare.py \
  --data-dir /workspace/public-sift250k \
  --output /workspace/sift-reference \
  --prepare-only
```

Run the comparison using already compiled executable/library directories:

```bash
python3 tools/hipvs_bridge/fullscale_compare.py \
  --bench /workspace/candidate-bridge/bench_cagra \
  --bridge-dir /workspace/candidate-bridge \
  --baseline-bench /workspace/passed-bridge/bench_cagra \
  --baseline-bridge-dir /workspace/passed-bridge \
  --data-dir /workspace/public-sift250k \
  --prepared-dir /workspace/sift-reference/reference \
  --output /workspace/sift-abba-1
```

Use actual paths in place of these examples. Output directories must be new.
Omit `--prepared-dir` to compute references within the same run. Preparation-only
needs this script and `exact_ground_truth.py`; the comparison also needs NumPy,
both compiled benchmark executables, the two bridge libraries and fixed hipVS.

The order is A1/B1/B2/A2: two paired repetitions with reversed order. Each run is
a fresh process, builds a new graph, performs independent Top-10 and Top-100
single-query and batch searches, then reports snapshot reload identity checks.
With `--runtime-config legacy` (the historical default), NN-Descent graph
parameters are identical at 160/256/50; search parameters are itopk 512,
multiplier 4, width 8, sampling 2. Use `--runtime-config default` to exercise
each selected library's production defaults with no graph/search overrides;
the summary records this mode and the empty override map. This mode changes
neither input data nor the recall/ID checks. Inherited `OB_CUVS_*`, `OMP_*`,
`KMP_*`, `GOMP_*`, BLAS thread controls and `LD_PRELOAD` are cleared; only removed
variable names and selected test parameters are recorded, never all environment
values. The bridge uses the fixed ROCm/hipVS libraries.

Default limits are 15 minutes per process and 60 minutes overall, including
reference preparation. A timeout kills that process group, preserves its logs,
and allows remaining cases if budget permits. Failed, timed-out or unrun cases
make the comparison incomplete; they are not discarded from the report.

The script checks candidate recall >= 0.95 at both k values and a decrease of no
more than 0.005 against the paired passed bridge, for both single and batch
measurements. Harness ID uniqueness/range and snapshot identity must also pass.
Ratios are reported for the build call and build through first query; these
exclude SQL DDL overhead and must not be substituted for official build scores.
Query ratios use independent single-query Top-10/100 QPS. Snapshot copy/load
times remain separate. `cpu.stat` is collected before and after each process;
it is cgroup-wide telemetry and may also reflect other processes in that group.

Every case has raw stdout/stderr and a JSON record. `summary.json` is checkpointed
between cases and printed once on stdout at completion; progress goes to stderr.
The full-scale run has not been executed merely by creating this tool.

## Independent synthetic 256d diagnostic data

`prepare_synthetic256.py` streams blocks into raw FP32 files with bounded working
memory. It supports Gaussian data and a mixture of 1000 clusters. A fixed seed
spawns independent generator streams for centers, base vectors and query vectors;
queries are fresh draws and are never selected from base rows. It writes only
vectors plus `metadata.json` (configuration, generator version and file hashes).
It never prebuilds a graph, passes known neighbor IDs to a GPU, or accesses hidden
data. The same seed, kind, block size and NumPy implementation are recorded for
reproducibility. These are diagnostic synthetic distributions and **cannot replace
or predict Hidden250K**.

```bash
python3 tools/hipvs_bridge/prepare_synthetic256.py \
  --kind gaussian --seed 20261102 --output /workspace/synthetic-gaussian256

python3 tools/hipvs_bridge/fullscale_compare.py \
  --bench /workspace/candidate-bridge/bench_cagra \
  --bridge-dir /workspace/candidate-bridge \
  --baseline-bench /workspace/passed-bridge/bench_cagra \
  --baseline-bridge-dir /workspace/passed-bridge \
  --data-dir /workspace/synthetic-gaussian256 --dim 256 \
  --dataset-label 'synthetic gaussian 256d' --output /workspace/gaussian256-abba-1
```

Use `--kind clustered` with a new output directory to generate the other
distribution. The local comparison retains its explicit 0.95 absolute recall
check and 0.005 paired recall-delta check for both dimensions. A synthetic case
may not satisfy the 0.95 diagnostic threshold even with the previously passed
library; this is not an official hidden-data gate result. All measured recalls
and paired deltas remain in the report.
