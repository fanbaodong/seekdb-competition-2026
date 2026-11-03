# Round5 evidence

These are local Radeon results, not official platform results. See
[ROUND5_VALIDATION.md](../../ROUND5_VALIDATION.md) for the interpretation and limits.

- `sql/`: all five full SQL result files and lifecycle logs; 250K vectors and
  4096 independent queries per top-k. Includes old round4 and frozen V5 controls.
- `extra/paired-default-*`: fresh-graph ABBA comparisons using actual library
  defaults. All three pass the unchanged recall, ID and snapshot assertions.
- `extra/paired-gaussian`: preserved unsuccessful legacy-parameter experiment.
- `runtime/`: compiler/runtime diagnosis, binary/library identities, tests,
  driver exit codes and raw profiler file identities. The old hidden-GPU build
  emits gfx906 and segfaults; the explicit gfx1100 build passes.
- `data/`: complete input/reference provenance and hashes. Generated 256D data
  is not Hidden250K. No input or benchmark has been reduced to improve results.
- `scripts/`: exact local drivers used in the temporary workspace bundle.
  They use `/workspace/amd-round5-current-path.txt` to find the recovered root.
  They are diagnostic scripts, not the official build or scoring entry point.
- `tested-source-sha256.json`: canonical LF hashes of the 26 uploaded source
  and bridge test scripts; verified against the local working tree.
- `profiler-kernel-counts.json`: actual kernel counts from the small workspace
  regression. Timing tests ran before profiling, serially.
- `local-*-verification.json`: downloaded archives validated by both cloud
  archive SHA256 and each member hash. Full raw trace CSV files are retained
  in the local checkpoint, with their hashes in `runtime/profiler-files.json`.

The script's initial expected compilation failure was not observed: old hipcc
returned 0. Later object inspection and runtime execution revealed the real
target mismatch. Neither that assumption nor the legacy recall failure is
discarded. The failed online run has no diagnostic log, so its precise cause
remains unproven.
