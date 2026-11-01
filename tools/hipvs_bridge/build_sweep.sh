#!/usr/bin/env bash
# Build-param sweep for the seekdb hipVS bridge: finds the fastest CAGRA build
# config whose recall stays within ~0.005 of the baseline preset on BOTH
# synthetic datasets (gauss = hard case, clust = clustered case).
# Upload next to the bridge dir and run:  bash build_sweep.sh
set -u
cd "$(dirname "$0")" || exit 1
export LD_LIBRARY_PATH="$PWD/bridge:/opt/hipvs/lib:/opt/rocm/lib"
DATA="$PWD/data"

# search params fixed at the tuned safe max (itopk<=512, width<=8 on gfx1100)
SEARCH="OB_CUVS_SEARCH_WIDTH=8 OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=2"

run() {
  local name=$1; shift
  echo "----- $name -----"
  for ds in gauss clust; do
    local log=/tmp/sweep_${name}_$ds.log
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
      local diff=$(grep "loop vs batch" "$log" | awk '{print $5, $8}')
      echo "  $ds: build=${b}s batchR10=$br10 batchR100=$br100 loopR10=$lr10 loopR100=$lr100 singleQPS=$sqps diff[$diff]"
    fi
  done
}

run B0 OB_CUVS_CFG_PRESET=baseline
run P1 OB_CUVS_GRAPH_DEGREE=96 OB_CUVS_INTERMEDIATE_DEGREE=192 OB_CUVS_NNDESCENT_NITER=60 $SEARCH
run P2 OB_CUVS_GRAPH_DEGREE=96 OB_CUVS_INTERMEDIATE_DEGREE=192 OB_CUVS_NNDESCENT_NITER=80 $SEARCH
run P3 OB_CUVS_GRAPH_DEGREE=96 OB_CUVS_INTERMEDIATE_DEGREE=192 OB_CUVS_NNDESCENT_NITER=100 $SEARCH
run P4 OB_CUVS_GRAPH_DEGREE=112 OB_CUVS_INTERMEDIATE_DEGREE=224 OB_CUVS_NNDESCENT_NITER=60 $SEARCH
run P5 OB_CUVS_GRAPH_DEGREE=112 OB_CUVS_INTERMEDIATE_DEGREE=224 OB_CUVS_NNDESCENT_NITER=80 $SEARCH
run P6 OB_CUVS_GRAPH_DEGREE=112 OB_CUVS_INTERMEDIATE_DEGREE=224 OB_CUVS_NNDESCENT_NITER=100 $SEARCH
run P7 OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=60 $SEARCH
run P8 OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=80 $SEARCH
# search-side recovery probe: weak graph + extra distillation rounds
run P1s4 OB_CUVS_GRAPH_DEGREE=96 OB_CUVS_INTERMEDIATE_DEGREE=192 OB_CUVS_NNDESCENT_NITER=60 \
  OB_CUVS_SEARCH_WIDTH=8 OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=4
