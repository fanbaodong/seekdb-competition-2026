# Local bridge benchmark validation

These programs are development tools. They do not reproduce the official SQL
scoring pipeline, Hidden250K, resource gates, or the actual frozen baseline binary.

## Corrected reference and search measurements

Earlier `cloud_bench.py` / `make_data128.py` stored an **unordered** partition of
the closest 100 neighbors. Reading its first ten IDs as exact Top-10 was invalid.
The version-2 generators use `exact_ground_truth.py`, sort by distance then row
ID, and invalidate old generated ground truth using a versioned metadata file.
Existing files without the matching `truth128-v2.json` / `truth256-v2.json` marker
are regenerated. Earlier synthetic Recall@10 results must not be used to choose
production parameters; rerun the comparison with corrected references.

`bench_cagra` now makes independent searches with `k=10` and `k=100` by default.
It prints one `METRIC` JSON object per k, including the build call, build through
first query, batch and single-query timings, QPS, actual recall, and disagreement
counts. `--topk K` selects one k safely; `--bench-nq N` may not exceed query rows.
Default query count is `min(4096, available rows)` and is always printed.
Returned IDs must be unique and in range. Malformed vector files, mismatched
dimensions, non-finite input, and invalid or unsorted references fail the run.
Snapshot checks compare the first query IDs after reload and report copy/load
times separately. The first-query and snapshot measurements are bridge-only;
they are **not** official DDL build timings.

The legacy two-recall lines remain for the sweep scripts, but their R10 now comes
from independent Top-10 searches. The legacy `single-query loop` QPS denotes
Top-100; the JSON output is the unambiguous source for both k values.

## Explicit source provenance

Upload the six bridge source files named in `cloud_bench.py`, that script, and
`exact_ground_truth.py` together. `cloud_bench.py` copies explicit local source
files, records their SHA256 values, and never downloads a historical production
commit. It requires `/opt/hipvs` from the official workspace. Its `baseline`
preset compares bridge parameters only, not the true frozen seekdb binary.
Source code, raw results, and original vectors must be preserved separately from
any ephemeral cloud instance. Synthetic data cannot stand in for official SIFT
or hidden data, and no hidden data is accessed or inferred by these tools.

## CPU-only tooling tests

```bash
python3 tools/hipvs_bridge/test_bench_tooling.py
```

Requires NumPy and g++. This compiles the harness with a temporary **test stub**
and exercises independent Top-10 / Top-100 measurements, sorted exact references
with ties, query bounds, truncation, dimensions, duplicate results, and non-finite
input. These tests deliberately have no GPU and provide no performance evidence.
Run the real bridge and SQL regressions on AMD before publishing a candidate.
