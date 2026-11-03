#!/usr/bin/env bash

set -Eeuo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HIPVS_ROOT=${HIPVS_ROOT:-/opt/hipvs}
ROCM_ROOT=${ROCM_ROOT:-/opt/rocm}
HIPCC=${HIPCC:-$ROCM_ROOT/bin/hipcc}
# Compilation workers need not expose the evaluation GPU. Always generate the
# Radeon PRO W7900/W7900D code object instead of relying on device discovery.
HIP_ARCH=${HIP_ARCH:-gfx1100}
OUTPUT=${1:-$SCRIPT_DIR/libseekdb_cuvs_bridge.so}
BUILD_BENCH=0
for arg in "$@"; do
  if [[ "$arg" == "--bench" ]]; then
    BUILD_BENCH=1
  fi
done

[[ -x "$HIPCC" ]] || { echo "hipcc is not executable: $HIPCC" >&2; exit 2; }
[[ -f "$HIPVS_ROOT/include/cuvs/core/c_api.h" ]] || {
  echo "hipVS headers are missing under $HIPVS_ROOT/include" >&2
  exit 2
}
[[ -f "$HIPVS_ROOT/lib/libcuvs_c.so" ]] || {
  echo "libcuvs_c.so is missing under $HIPVS_ROOT/lib" >&2
  exit 2
}

mkdir -p "$(dirname "$OUTPUT")"

# Compile startup policy as host C++, without hipcc's HIP device pass. Link the
# same LLVM OpenMP library as the fixed hipVS build; never introduce libgomp.
HOST_OBJECT=$(mktemp "$(dirname "$OUTPUT")/.host_cpu_runtime.XXXXXX.o")
trap 'rm -f -- "$HOST_OBJECT"' EXIT
"$HIPCC" -x c++ -std=c++17 -O2 -fPIC \
  -c "$SCRIPT_DIR/host_cpu_runtime.cpp" -o "$HOST_OBJECT"

"$HIPCC" \
  --offload-arch="$HIP_ARCH" \
  -shared \
  -fPIC \
  -pthread \
  -O2 \
  -D__HIP_PLATFORM_AMD__ \
  -I"$HIPVS_ROOT/include" \
  -I"$ROCM_ROOT/include" \
  "$SCRIPT_DIR/seekdb_cuvs_bridge.c" \
  "$SCRIPT_DIR/device_graph.cpp" \
  -x none \
  "$HOST_OBJECT" \
  -L"$HIPVS_ROOT/lib" \
  -L"$ROCM_ROOT/lib/llvm/lib" \
  -Wl,-soname,libseekdb_cuvs_bridge.so \
  -Wl,-rpath,"$HIPVS_ROOT/lib:$ROCM_ROOT/lib:$ROCM_ROOT/lib/llvm/lib" \
  -lcuvs_c -lomp \
  -o "$OUTPUT"

echo "built $OUTPUT"

if [[ "$BUILD_BENCH" == "1" ]]; then
  OUT_DIR=$(dirname "$OUTPUT")
  "$HIPCC" --offload-arch="$HIP_ARCH" -std=c++17 -O2 -D__HIP_PLATFORM_AMD__ -I"$HIPVS_ROOT/include" \
    "$SCRIPT_DIR/test_device_graph.cpp" -L"$HIPVS_ROOT/lib" \
    -Wl,-rpath,"$HIPVS_ROOT/lib:$ROCM_ROOT/lib" -lcuvs_c -o "$OUT_DIR/test_device_graph"
  "$HIPCC" \
    --offload-arch="$HIP_ARCH" \
    -O2 \
    -D__HIP_PLATFORM_AMD__ \
    -I"$HIPVS_ROOT/include" \
    -I"$ROCM_ROOT/include" \
    "$SCRIPT_DIR/bench_cagra.cpp" \
    -L"$HIPVS_ROOT/lib" -L"$OUT_DIR" \
    -Wl,-rpath,"$HIPVS_ROOT/lib:$ROCM_ROOT/lib:$OUT_DIR" \
    -lcuvs_c -lseekdb_cuvs_bridge \
    -o "$OUT_DIR/bench_cagra"
  "$HIPCC" \
    --offload-arch="$HIP_ARCH" \
    -O2 \
    -D__HIP_PLATFORM_AMD__ \
    -I"$HIPVS_ROOT/include" \
    -I"$ROCM_ROOT/include" \
    "$SCRIPT_DIR/test_persistence.cpp" \
    -L"$HIPVS_ROOT/lib" -L"$OUT_DIR" \
    -Wl,-rpath,"$HIPVS_ROOT/lib:$ROCM_ROOT/lib:$OUT_DIR" \
    -lcuvs_c -lseekdb_cuvs_bridge \
    -o "$OUT_DIR/test_persistence"
  "$HIPCC" \
    --offload-arch="$HIP_ARCH" \
    -O2 -pthread \
    -D__HIP_PLATFORM_AMD__ \
    -I"$HIPVS_ROOT/include" -I"$ROCM_ROOT/include" \
    "$SCRIPT_DIR/test_search_workspace.cpp" \
    -L"$OUT_DIR" \
    -Wl,-rpath,"$HIPVS_ROOT/lib:$ROCM_ROOT/lib:$OUT_DIR" \
    -lseekdb_cuvs_bridge \
    -o "$OUT_DIR/test_search_workspace"
  echo "built $OUT_DIR/bench_cagra $OUT_DIR/test_persistence $OUT_DIR/test_search_workspace"
fi
