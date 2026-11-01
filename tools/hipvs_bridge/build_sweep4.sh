#!/usr/bin/env bash
# Round-4 sweep: push the frontier around M2 (144/256/50). Probes niter 45/40
# and degree 160 on 256d, and validates M2-class configs on 128d (unified
# default candidate). Upload next to the bridge dir and run:  bash build_sweep4.sh
set -u
cd "$(dirname "$0")" || exit 1
export LD_LIBRARY_PATH="$PWD/bridge:/opt/hipvs/lib:/opt/rocm/lib"
DATA="$PWD/data"

S2="OB_CUVS_SEARCH_WIDTH=8 OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=2"

run128() {
  local name=$1; shift
  echo "----- $name -----"
  for ds in gauss128 clust128; do
    local log=/tmp/s4_${name}_$ds.log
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
    local log=/tmp/s4_${name}_$ds.log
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

echo "======== 256d round 4 ========"
run256 A1 OB_CUVS_GRAPH_DEGREE=144 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=45 $S2
run256 A2 OB_CUVS_GRAPH_DEGREE=144 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=40 $S2
run256 A3 OB_CUVS_GRAPH_DEGREE=160 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=50 $S2

echo "======== 128d round 4 ========"
run128 B1 OB_CUVS_GRAPH_DEGREE=144 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=50 $S2
run128 B2 OB_CUVS_GRAPH_DEGREE=144 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=45 $S2
