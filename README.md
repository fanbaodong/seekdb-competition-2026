# MiniVectorDB

C++17 database with self-implemented SQL execution, exact vector search,
append-log persistence, transactions and process-crash recovery.
The default executable implements the official JSONL protocol published in
`oceanbase/seekdb`, branch `2026-competition-round2`, commit
`f4d4e26653af823a7601668802f80e374ad6643c`.

**2026-11-15 restoration:** runtime and build inputs are restored to `5ec7106`,
the user-confirmed version with formal E = 4791.770342. The later polling release
`7054509` passed functionality but scored E = 3889.006948, despite its favorable
local Docker measurements. Bounded stdin polling has therefore been removed.
All nine rebuilt executable hashes match the original baseline image; public,
core, JSONL and cache visibility checks pass. AP material extends the genuine
learning records that received 3.0 in `7054509` with ten tested question topics.
The runtime and AP scores are historical results, not a formal score for this
new combination. See the
[restoration verification](docs/restoration-20261115e.md). Earlier polling
measurements remain as [rejected experiment evidence](docs/validation-20261115d.md).

The engine retains its conservative Q4/Q7 screening, adaptive primary-key index
and lossless packed storage. Earlier changes and measurements remain in the
[previous validation report](docs/validation-20261114-second.md).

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
NumPy is a test-driver dependency only. The complete local T/B/M matrix is
`tests/benchmark_matrix.py`, using `tests/benchmark_cgroup.py` for measurement
and `tests/benchmark_lifecycle.py` for immutable-container exit verification. It uses a
persistent separate observer cgroup, starting only after timed requests finish,
then syncs the data filesystem and reads cgroup counters before correctness
checks. Both variants use the same procedure. Historical reports using older
observers or exploratory ordering are explicitly separate from the final checks.

See [design and limits](docs/design.md) for record layout, durability and remaining
index/sort/log-size limits.

The sole Agent Prompt input is `agent/conversation.json`. It preserves the
November 11 TopK learning process from commit `0538918` and the later genuine
cache prediction, correction and retest chain. Ten additional question topics
contain actual participant predictions, local tests and Agent feedback. There
are 53 records, 17 participant messages and 18 embedded experiment entries.
The original 20 records are unchanged; the eight original experiment outputs
are preserved losslessly using JSON whitespace reduction and documented event
columns. New test excerpts retain the observed outcomes, including mismatches
and the unresolved duplicate-key response-id boundary. Participant answers are
not silently corrected. Agent performance engineering and tests are not
attributed to participant work. The historical 3.0 applies to `7054509`, not to
this expanded material. An Agent-authored `summary` identifies the scope.

All learning evidence is embedded in this single 130,033-byte UTF-8 JSON object,
below the 128 KiB limit. Historical file paths inside it describe original
provenance; the grader does not need external attachments to read the evidence.
Current runtime verification is documented separately in the validation records.
Local JSON, exact-reference and committed-byte checks do not run the unpublished
grader or establish which material digest the platform actually locked. A valid
local check does not guarantee a valid Agent Prompt result.
