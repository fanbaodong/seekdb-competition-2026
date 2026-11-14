# MiniVectorDB

C++17 database with self-implemented SQL execution, exact vector search,
append-log persistence, transactions and process-crash recovery.
The default executable implements the official JSONL protocol published in
`oceanbase/seekdb`, branch `2026-competition-round2`, commit
`f4d4e26653af823a7601668802f80e374ad6643c`.

**2026-11-14 revision:** new databases use lossless adaptive vector storage,
with exact SIMD screening and a fallback for ineffective indexes. Immediate
INSERT parsing reduces input copies while preserving strict validation and
transaction durability. Local validation passes all 20 public cases, 623 JSONL
assertions, 35 crash scenarios, format compatibility and two datasets larger
than a 128 MiB memory cap. A three-seed default JSONL comparison reduces query
T by 3.7%, query I/O by 20.5% and query peak memory by 14.7%, with write time
approximately unchanged. Other distributions have mixed tradeoffs, including
slower normal-data writes. These local measurements do not establish an official
E above 5000. See [results, limitations and reproduction](docs/validation-20261114.md).

## Build and run

The Dockerfile pins both image digests and builds from source. The JSON parser is
vendored nlohmann/json v3.11.3 (MIT); the engine has no database/index dependencies.
No runtime network, server port, package installation or download is required.

```sh
docker build -t minivectordb:release-20261114 .
docker run --rm -i --network none --cpus 2 --memory 2g --memory-swap 2g \
  --read-only --cap-drop ALL --security-opt no-new-privileges \
  -v minivectordb-data:/data minivectordb:release-20261114
```

The default entry point restores `/data`, proactively emits exactly
`{"type":"ready"}`, and reads one JSON object per physical stdin line. Each response
echoes the original request id and flushes immediately. Logs go to stderr.
No private command-line argument is needed by the judge.

Example requests (each is a separate line):

```json
{"id":1,"op":"execute","sql":"CREATE TABLE docs (id BIGINT PRIMARY KEY, label VARCHAR(30), v VECTOR(2));","search_mode":"exact"}
{"id":2,"op":"execute","sql":"INSERT INTO docs VALUES (1,'one','[1,0]'),(2,'two','[0,2]');","search_mode":"exact"}
{"id":3,"op":"execute","sql":"SELECT id,L2_DISTANCE(v,'[0,0]') AS distance FROM docs ORDER BY distance LIMIT 2;","search_mode":"exact"}
{"id":4,"op":"execute","sql":"BEGIN;"}
{"id":5,"op":"execute","sql":"UPDATE docs SET label='changed' WHERE id=1;"}
{"id":6,"op":"execute","sql":"ROLLBACK;"}
{"id":7,"op":"shutdown"}
```

`shutdown` rolls back any outstanding transaction, closes storage, responds with
the same id and `ok:true`, then exits 0 without further output. EOF also rolls
back. Reuse the named volume to verify committed data survives restart.
SQL errors return `ok:false` and nonempty `error.code`; the process continues.
Malformed JSON, duplicate keys and invalid modes are rejected. BIGINT remains an
integer throughout parsing/storage/JSON output. `ann` requests use exact search,
with exact results and shared transaction/index visibility.

## Official local checks

Use Linux/WSL Python 3.9+ and Docker. The upstream transport uses POSIX pipes and
selectors; do not run it directly in native Windows Python. The protocol, config,
cases and driver are included unchanged from the official commit above.
Each output path must be new.

```sh
python3 protocol_check/run.py --image minivectordb:release-20261114 \
  --handshake-only --output protocol-results/handshake
python3 protocol_check/run.py --image minivectordb:release-20261114 \
  --output protocol-results/public
```

## Core and supplemental tests

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j2
ctest --test-dir build --output-on-failure
python3 tests/stdio_regression.py \
  --command '["./build/minivectordb","--data","{data_dir}"]'
python3 tests/stdio_cache_regression.py --binary ./build/minivectordb
python3 tests/storage_format_regression.py --binary ./build/minivectordb \
  --legacy-binary /path/to/original-001/minivectordb
docker run --rm --network none --cpus 2 --memory 128m --memory-swap 128m \
  --entrypoint resource_test minivectordb:release-20261114 /data/large
```

`minivectordb-local --local-protocol` remains a separate developer tool accepting
SQL lines. It is not the container's default entry point.

The local core benchmark uses 10,000 rows, 128 dimensions, 100-row committed
batches and 1,000 exact TopK queries (K=10, half filtered). Independent truth and
persistence checks run outside the timing window. It excludes transport cost;
harness RSS/file size are not official cgroup M or physical I/O B. No official
E/rank/score is claimed; this public package contains no performance baseline.

`tests/benchmark_protocol.py` repeats the workload through the real JSONL
transport with an independent NumPy oracle and bitwise restart verification.
NumPy is a test-driver dependency only. The complete local T/B/M driver is `tests/benchmark_cgroup.py`. It uses a
persistent separate observer cgroup, starting only after timed requests finish,
then syncs the data filesystem and reads cgroup counters before correctness
checks. Both variants use the same procedure. Historical reports using older
observers or exploratory ordering are explicitly separate from the final checks.

See [design and limits](docs/design.md) for record layout, durability and remaining
index/sort/log-size limits. `agent/conversation.json` contains real development
excerpts and actual local evidence; root `conversation.json` is an identical
compatibility copy. The canonical input contains 45 historical records, including
15 actual participant answers and selected results from 21 experiments. One
answer is explicitly marked as an exact original excerpt ending at a complete
sentence. Five topics organize the evidence without assigning scores. These
November 11–12 records are historical, not tests of the current engine; later
Agent-only performance work is not attributed to participant learning.

All graded evidence is embedded in `agent/conversation.json`. The file is 88,275
bytes, below 128 KiB. `agent/material.sha256` identifies the delivered bytes; it
is not a receipt showing what the platform actually read. No extra manifest or
external experiment file is required to interpret the selected evidence.

```sh
python3 agent/package_material.py
python3 tests/check_material.py
```

Packaging copies the current canonical input without rewriting it or restoring
an older fixture. The check validates strict JSON, size, copies, checksums and
the supplied exact citation pointers. It does not run the unpublished grader,
verify authorship by itself, or verify the platform's material lock. Release
validation also reads the final commit's Git blobs rather than relying only on
the working tree. A valid local check does not guarantee a valid AP score.
