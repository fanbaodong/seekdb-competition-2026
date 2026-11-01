#!/usr/bin/env bash
# Round-3 sweep: squeeze the 128d branch (niter 50/55 probes, recall headroom
# allows it) and confirm the 144-degree dim>128 candidate with samplings=4.
# Upload next to the bridge dir and run:  bash build_sweep3.sh
set -u
cd "$(dirname "$0")" || exit 1
export LD_LIBRARY_PATH="$PWD/bridge:/opt/hipvs/lib:/opt/rocm/lib"
DATA="$PWD/data"

S2="OB_CUVS_SEARCH_WIDTH=8 OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=2"
S4="OB_CUVS_SEARCH_WIDTH=8 OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=4"

run128() {
  local name=$1; shift
  echo "----- $name -----"
  for ds in gauss128 clust128; do
    local log=/tmp/s3_${name}_$ds.log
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
    local log=/tmp/s3_${name}_$ds.log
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

echo "======== 128d round 3 ========"
run128 N1  OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=50 $S2
run128 N2s4 OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=50 $S4
run128 N3  OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=55 $S2
run128 N4s4 OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=55 $S4

echo "======== 256d round 3 ========"
run256 M1s4 OB_CUVS_GRAPH_DEGREE=144 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=60 $S4
run256 M2  OB_CUVS_GRAPH_DEGREE=144 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=50 $S2
run256 M3  OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=65 $S2
