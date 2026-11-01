# AMD V5 validation evidence, 2026-11-02

These are local workspace results, not official competition scores.
Candidate source: `b320e5608b427e2662cff3c8e32b1d032946548e` plus the worker
repair committed with this report. Frozen baseline:
`634888d9b037153fa143d2c913ba4b25503e1d62`.

Both were built with the official RelWithDebInfo/UNITY/LLD/CUVS settings and
TRACE=OFF. The baseline's 8992 exported tracked files were checked against
original Git blobs; six export-ignored attribute/ignore files were absent.
The baseline was actually rebuilt, not simulated using candidate parameters.

## Same-host sample comparison

10000 x 128 FP32 vectors, 100 independent query vectors from the workspace,
random non-contiguous external IDs. Each query was an individual SQL statement.
Each run had a fresh isolated database directory and a new offline index.

| Measurement | Frozen V5 | Candidate |
|---|---:|---:|
| GPU DDL through first query, seconds | 5.479747 | 7.409619 |
| GPU Top-10 QPS | 154.069719 | 485.285291 |
| GPU Top-100 QPS | 149.512449 | 410.649566 |
| GPU Recall@10 / @100 | 1.0 / 1.0 | 1.0 / 1.0 |
| CPU Recall@10 / @100 | 0.639 / 0.6495 | 0.639 / 0.6495 |
| Restart GPU IDs identical, CPU query usable | yes | yes |

Query ratio geometric mean: **2.941284x**. Build ratio: **0.739545x**;
the candidate is slower on this small sample. This single small-data pair
cannot establish official performance, full-size resource use or hidden-data
recall. No samples were removed. `sql-smoke-1/result.json` preserves the first
run's test-only CPU recall gate failure; CPU behavior was subsequently checked
against the actual unchanged V5 binary and is identical.

## GPU evidence

The independent graph persistence executable passed at 10000 x 32 and
10000 x 64. rocprofv3 recorded **771 kernel dispatches, 15 distinct kernels**,
including NN-descent, CAGRA graph pruning and CAGRA search. This profile is for
the bridge roundtrip executable, not a claim that the official SQL profiler gate
has passed. SQL snapshot lifecycle markers are preserved separately.

## Archive and provenance

The full downloaded archive is `amd-v5-evidence-20261102.tar.gz`, 2502239 bytes.
SHA256: `6f7813bc96df15e59f5d1115043d3ed58aff35b033a3ab51db64263ca7775e7f`.
Its 49 manifested members all passed SHA256 verification after download.
The archive contains full build/configuration logs, original failed attempts,
the profiler SQLite database, and SQL results. This directory includes selected
small original files plus the derived kernel summary. `EVIDENCE_SHA256.json`
describes the full archive, including files not copied into Git.

Candidate observer SHA256:
`d60b3d675de4a5a045327ef86bbc7175394b041ca953dfe1d5c41ec1b772ac5c`.
Candidate bridge SHA256:
`824673065246cbb00d97e23fbe20386320734a8514b4f557fa2d1b78d6803999`.
The tested Python script matches the committed script byte-for-byte at
SHA256 `95cf42bf742700f056a5614e4bfdfca3c92ae20f7d02c0857c024cdd1da5818f`.

Public SIFT download returned HTTP 403 in this workspace. Official 250K/4096
query runs, memory limits and Hidden250K remain for platform evaluation.
