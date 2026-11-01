#!/usr/bin/env bash
# Round-5 sweep: probe the 2.0x tier. niter 40 just misses recall at degree
# 144 (A2: gauss R10 0.9008 vs gate 0.9021); degree 160 may compensate enough
# to pass while the build stays under 21.6s (43.2/2.0). C2 is the safe fallback
# (1.9x, niter 42). Upload next to the bridge dir and run:  bash build_sweep5.sh
set -u
cd "$(dirname "$0")" || exit 1
export LD_LIBRARY_PATH="$PWD/bridge:/opt/hipvs/lib:/opt/rocm/lib"
DATA="$PWD/data"

S2="OB_CUVS_SEARCH_WIDTH=8 OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=2"

run128() {
  local name=$1; shift
  echo "----- $name -----"
  for ds in gauss128 clust128; do
    local log=/tmp/s5_${name}_$ds.log
    env "$@" ./bridge/bench_cagra --base "$DATA/${ds}_base.fvecs" \
      --query "$DATA/query128.fvecs" --gt "$DATA/${ds}_gt.ivecs" \
      --nq 1000 --bench-nq 1000 >"$log" 2>&1
    local rc=$?
    if [ "$rc" -ne 0 ]; then
      echo "  $ds: FAIL rc=$rc"
      tail -2 "$log" | sed 's/^/    /'
    else
      local b=$(grep "== build:" "$log" | awk '{print $3}')
      local br10=$(grep "batch recall" "$log" | awk '{print $4}')
      local br100=$(grep "batch recall" "$log" | awk '{print $6}')
      local lr10=$(grep "loop recall" "$log" | awk '{print $4}')
      local lr100=$(grep "loop recall" "$log" | awk '{print $6}')
      local sqps=$(grep "single-query loop" "$log" | awk '{print $8}')
      echo "  $ds: build=${b}s batchR10=$br10 batchR100=$br100 loopR10=$lr10 loopR100=$lr100 singleQPS=$sqps"
    fi
  done
}

run256() {
  local name=$1; shift
  echo "----- $name -----"
  for ds in gauss clust; do
    local log=/tmp/s5_${name}_$ds.log
    env "$@" ./bridge/bench_cagra --base "$DATA/${ds}_base.fvecs" \
      --query "$DATA/query.fvecs" --gt "$DATA/${ds}_gt.ivecs" \
      --nq 1000 --bench-nq 1000 >"$log" 2>&1
    local rc=$?
    if [ "$rc" -ne 0 ]; then
      echo "  $ds: FAIL rc=$rc"
      tail -2 "$log" | sed 's/^/    /'
    else
      local b=$(grep "== build:" "$log" | awk '{print $3}')
      local br10=$(grep "batch recall" "$log" | awk '{print $4}')
      local br100=$(grep "batch recall" "$log" | awk '{print $6}')
      local lr10=$(grep "loop recall" "$log" | awk '{print $4}')
      local lr100=$(grep "loop recall" "$log" | awk '{print $6}')
      local sqps=$(grep "single-query loop" "$log" | awk '{print $8}')
      echo "  $ds: build=${b}s batchR10=$br10 batchR100=$br100 loopR10=$lr10 loopR100=$lr100 singleQPS=$sqps"
    fi
  done
}

echo "======== 256d round 5 ========"
run256 C1 OB_CUVS_GRAPH_DEGREE=160 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=40 $S2
run256 C2 OB_CUVS_GRAPH_DEGREE=160 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=42 $S2

echo "======== 128d round 5 ========"
run128 C3 OB_CUVS_GRAPH_DEGREE=160 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=40 $S2
run128 C4 OB_CUVS_GRAPH_DEGREE=160 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=42 $S2
