#!/usr/bin/env bash
# Round-2 sweep: fine-tune around the P7 winner (128/256/60) and validate the
# dim<=128 branch on 128d data (the eval's SIFT250K is 128d).
# Requires make_data128.py to have run once. Upload next to the bridge dir and
# run:  bash build_sweep2.sh
set -u
cd "$(dirname "$0")" || exit 1
export LD_LIBRARY_PATH="$PWD/bridge:/opt/hipvs/lib:/opt/rocm/lib"
DATA="$PWD/data"

S2="OB_CUVS_SEARCH_WIDTH=8 OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=2"
S4="OB_CUVS_SEARCH_WIDTH=8 OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=4"

run() {
  local name=$1; shift
  local ds1=$1; shift
  local ds2=$1; shift
  echo "----- $name -----"
  for ds in $ds1 $ds2; do
    local log=/tmp/s2_${name}_$ds.log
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

run256() { run "$1" gauss clust "${@:2}"; }
run128() {
  local name=$1; shift
  echo "----- $name -----"
  for ds in gauss128 clust128; do
    local log=/tmp/s2_${name}_$ds.log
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

echo "======== 256d round 2 ========"
run256 P7   OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=60 $S2
run256 R1   OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=192 OB_CUVS_NNDESCENT_NITER=60 $S2
run256 R2   OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=224 OB_CUVS_NNDESCENT_NITER=60 $S2
run256 R3   OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=224 OB_CUVS_NNDESCENT_NITER=70 $S2
run256 R4   OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=50 $S2
run256 R5   OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=70 $S2
run256 R7s4 OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=60 $S4
run256 R8   OB_CUVS_GRAPH_DEGREE=144 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=60 $S2

echo "======== 128d (SIFT proxy) ========"
run128 B0  OB_CUVS_CFG_PRESET=baseline
run128 P7  OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=60 $S2
run128 Q1  OB_CUVS_GRAPH_DEGREE=112 OB_CUVS_INTERMEDIATE_DEGREE=224 OB_CUVS_NNDESCENT_NITER=60 $S2
run128 Q2  OB_CUVS_GRAPH_DEGREE=96 OB_CUVS_INTERMEDIATE_DEGREE=192 OB_CUVS_NNDESCENT_NITER=60 $S2
run128 Q3  OB_CUVS_GRAPH_DEGREE=64 OB_CUVS_INTERMEDIATE_DEGREE=128 OB_CUVS_NNDESCENT_NITER=35 $S2
run128 Q4s4 OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=60 $S4
