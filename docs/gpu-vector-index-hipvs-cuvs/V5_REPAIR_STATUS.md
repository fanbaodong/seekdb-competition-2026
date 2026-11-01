# V5 repair status — 2026-11-02

The candidate passes the local validation described below. It has not yet
passed the official competition evaluation.

Base: `b320e5608b427e2662cff3c8e32b1d032946548e` from the existing
`amd-v5-optimize` branch. It descends from the required V5 frozen commit
`634888d9b037153fa143d2c913ba4b25503e1d62`. The previous delivery branch did not.

The inherited branch uses `lib=cuvs` and the fixed hipVS CAGRA search API.
This repair preserves its graph, snapshot and search implementation.

## Worker fixes

The prior persistent worker ignored pthread startup failure, then waited for a
job that no thread could execute. Its single condition variable could also wake
a submitting caller instead of the worker when raw batch and index callers
overlapped. A detached worker could remain waiting during static condition
variable destruction at process exit.

`CuvsWorker` checks startup errors, serializes submitting callers through their
own job completion, separates work/completion notifications, propagates job
exceptions, and stops/joins before destroying synchronization objects. Startup
failure can be retried. Captured arguments stay alive until synchronous return.
All four call sites now check dispatch failure before interpreting outputs.

## Completed validation

Standalone Linux C++17 test, `-O2 -Wall -Wextra -Werror -pthread`, passed:

- injected pthread attribute-init, stack-size and thread-create failures;
- retry after each failure without executing the failed job;
- recovery after a throwing job;
- 8 concurrent producers, 8000 jobs, exactly one execution per job and correct
  per-caller result visibility, all using the same worker thread;
- clean shutdown of an idle worker.

Run from the repository root (output directory must already exist):

```bash
g++ -std=c++17 -O2 -Wall -Wextra -Werror -pthread -Isrc/oblib \
  unittest/storage/test_cuvs_worker.cpp \
  -Wl,--wrap=pthread_create,--wrap=pthread_attr_init,--wrap=pthread_attr_setstacksize \
  -o /tmp/test_cuvs_worker
timeout 30 /tmp/test_cuvs_worker
```

## Real AMD validation (2026-11-02)

- Official RelWithDebInfo/UNITY/LLD/CUVS=ON/TRACE=OFF bridge and full seekdb
  builds completed with exit 0 on the Radeon workspace (GCC 13.3, CMake
  3.31.10, Rust 1.97.1, ROCm 7.2.4). Eight parallel compile jobs were used.
  The workspace's preloaded dependency cache and offline Cargo registry were
  used; organizer vendor-package hashes were not independently available.
- The same worker failure/concurrency test passed on the AMD host.
- The bridge graph roundtrip passed at 10000 x 32 and 10000 x 64: build, copy
  graph, release, reconstruct, and identical top-10 IDs/distances.
- `validation/validate_offline_sql.py` ran against the candidate-built observer
  and bridge. At 10000 x 128, 100 single-row queries, GPU Recall@10/@100 were
  both 1.0. It loaded vectors before offline DDL with the official SQL index
  parameters, used randomized non-contiguous IDs, and checked exactly k unique
  valid IDs. Restart preserved the first query's top-100 IDs; CPU VSAG remained
  queryable. Snapshot logs showed GPU construction/load and no lazy CPU fallback.
- The first SQL run stopped on a test-only CPU recall threshold of 0.85; its
  measured CPU recall was 0.639. The rules require CPU basic SQL operation,
  not the GPU recall gate. The second run retained CPU recall as a diagnostic
  (0.639 at 10, 0.6495 at 100), retained the local GPU recall assertion, and
  completed successfully. Original failed output is preserved.

The workspace's default LD_LIBRARY_PATH pointed to its older preinstalled
bridge. The first independent persistence test therefore failed to resolve the
new graph-copy symbol. Explicitly loading the candidate bridge resolved this;
all successful runs isolate their library search path. Do not mistake a source
build's RUNPATH for proof that the runtime selected that same library.

Source transport used a Git archive because two cloud Git clones failed.
Windows archive CRLF conversion was repaired only when LF normalization matched
original Git blob IDs: 9000 inherited files matched b320e560 (six export-ignore
files and the separately hashed modified adaptor were excluded). The worker
repair archive had its own SHA256. The archive has no .git directory; the
version string inherited the outer notebook repository's revision and is not
used as source provenance. Source manifests and binary hashes are recorded.

## Remaining official validation limits

These are small local regressions, not official 250K/4096-query score runs.
Hidden250K is not public. No official score, full-size resource gate or hidden
recall gate is claimed. Compare performance to the real frozen V5 binary,
not to CPU VSAG or a parameter preset in the modified binary.

Registration independently requires the read-only credential URL. The user
confirmed saving it; token metadata has read-only access to the correct repo.
No token value is read or recorded. The repository's private-visibility rule
still requires the owner's decision because this repository is shared.
