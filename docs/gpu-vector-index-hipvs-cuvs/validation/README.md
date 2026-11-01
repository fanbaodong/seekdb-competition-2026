# AMD V5 local validation

The official frozen ancestor is
`634888d9b037153fa143d2c913ba4b25503e1d62`.
The local regression below does not replace the organizer's scoring program.

## Build

From the repository root, with the provided offline dependency/vendor cache:

```bash
git merge-base --is-ancestor 634888d9b037153fa143d2c913ba4b25503e1d62 HEAD
mkdir -p "$PWD/validation-output/bridge"
HIPVS_ROOT=/opt/hipvs ROCM_ROOT=/opt/rocm \
  tools/hipvs_bridge/build.sh "$PWD/validation-output/bridge/libseekdb_cuvs_bridge.so"
cmake -S . -B build_release -G "Unix Makefiles" \
  -DCMAKE_BUILD_TYPE=RelWithDebInfo \
  -DOB_ENABLE_UNITY=ON -DOB_USE_LLD=ON \
  -DOB_BUILD_CUVS=ON -DOB_BUILD_CUVS_TRACE=OFF \
  -DCUVS_BRIDGE_LIB="$PWD/validation-output/bridge/libseekdb_cuvs_bridge.so"
CARGO_NET_OFFLINE=true CMAKE_BUILD_PARALLEL_LEVEL=8 \
  cmake --build build_release --target seekdb
```

## SQL regression on the workspace's sample vectors

Requires NumPy and PyMySQL in the test runner. These are test-only dependencies,
not additions to the offline database build.

```bash
python3 docs/gpu-vector-index-hipvs-cuvs/validation/validate_offline_sql.py \
  --observer "$PWD/build_release/src/observer/seekdb" \
  --bridge "$PWD/validation-output/bridge/libseekdb_cuvs_bridge.so" \
  --output "$PWD/validation-output/sql-sample-1" \
  --base /seekdb_workspace/datasets/base.f32 \
  --query /seekdb_workspace/datasets/query.f32 \
  --dim 128 --port 2899
```

The output directory must not already exist, and the port must be free. The
script starts and stops only its own database process and isolates the data
directory and runtime bridge path. It loads FP32 vectors before index creation,
checks non-contiguous primary keys and unique legal results, computes reference
neighbors independently, exercises CPU VSAG, and checks GPU snapshot restart.
All measured CPU and GPU recalls are retained. The local GPU smoke threshold
is not an official dataset threshold.

For real performance comparison, build the unchanged frozen V5 commit in a
separate checkout with the same build commands and environment. Parameter
presets in the candidate bridge are not the frozen baseline binary. Official
scoring uses 250K vectors and 4096 individual SQL queries on both datasets,
with paired baseline runs, recall-delta, throughput, GPU-path and memory gates.
Hidden250K can only be validated by the organizer.
