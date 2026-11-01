#!/usr/bin/env bash
# One-shot CAGRA search-param isolation matrix for the seekdb hipVS bridge.
# Upload next to the bridge dir and run:  bash param_matrix.sh
set -u
cd "$(dirname "$0")" || exit 1
export LD_LIBRARY_PATH="$PWD/bridge:/opt/hipvs/lib:/opt/rocm/lib"

echo "== GPU =="
rocm-smi --showproductname 2>/dev/null | grep -m2 "Card" || true

run() {
  local name=$1; shift
  local log=/tmp/pm_$name.log
  env "$@" ./bridge/test_persistence >"$log" 2>&1
  local rc=$?
  if [ "$rc" -eq 0 ]; then
    echo "$name: PASS"
  else
    echo "$name: FAIL rc=$rc"
    if [ -s "$log" ]; then
      tail -3 "$log" | sed 's/^/    /'
    else
      echo "    (empty log - process crashed before any output)"
    fi
  fi
}

run B0 OB_CUVS_CFG_PRESET=baseline
run A  OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4 OB_CUVS_SEARCH_WIDTH=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=1
run D  OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=100 OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4 OB_CUVS_SEARCH_WIDTH=8 OB_CUVS_NUM_RANDOM_SAMPLINGS=1
run E  OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=100 OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4 OB_CUVS_SEARCH_WIDTH=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=2
# out-of-range probes: bridge clamps itopk to 512 and width to 8, so these must
# pass instead of throwing rc=15 (gfx1100 hipVS fails past 8 CTAs per query)
run F  OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=100 OB_CUVS_ITOPK_MIN=640 OB_CUVS_ITOPK_MULT=4 OB_CUVS_SEARCH_WIDTH=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=1
run G  OB_CUVS_GRAPH_DEGREE=128 OB_CUVS_INTERMEDIATE_DEGREE=256 OB_CUVS_NNDESCENT_NITER=100 OB_CUVS_ITOPK_MIN=768 OB_CUVS_ITOPK_MULT=4 OB_CUVS_SEARCH_WIDTH=4 OB_CUVS_NUM_RANDOM_SAMPLINGS=1
run H  OB_CUVS_SEARCH_WIDTH=10 OB_CUVS_ITOPK_MIN=512 OB_CUVS_ITOPK_MULT=4
run T
