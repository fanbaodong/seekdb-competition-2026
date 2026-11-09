# MiniVectorDB — protocol-independent development snapshot

This C++17 implementation starts from official `2026-competition-round2` commit
`c842a368c3394748d0499386c18f6b465242e141`.

**The organizer has not yet supplied the round-2 protocol or public test package.**
This snapshot provides a database core, supplemental tests, local performance
experiments, and a development-only adapter. It is not a validated formal submission.
Official wire framing, error codes, ready/exit behavior, exact/ann switches, resource
configuration, and test integration remain pending.

## Build and local use

Linux x86_64, C++17, POSIX file operations; no external database or vector library.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j2
./build/core_tests --data-root /data/local-tests
./build/minivectordb --local-protocol --data /data/example
```

The Dockerfile pins builder and runtime images by digest and compiles from source:

```sh
docker build -t minivectordb:round2-local .
docker run --rm -i --network none --cpus 2 --memory 128m --memory-swap 128m \
  -v minivectordb-local-data:/data minivectordb:round2-local --local-protocol
docker run --rm --network none --cpus 2 --memory 128m --memory-swap 128m \
  --entrypoint resource_test minivectordb:round2-local /data/large
```

The default container command displays help. A formal evaluation entry point is
intentionally pending the official wire protocol. Container tests need no network.

The opt-in local adapter accepts **one SQL statement per line**, returning one JSON
result per line. It flushes stdout after every result, sends diagnostics to stderr,
and exits on EOF. This is an internal test interface, **not the official protocol**.
Its local error names are not official error codes. The core API in `src/db.hpp`
does not depend on this adapter.

Example input (execute twice to check committed data survives reopening; use a
fresh directory for the initial CREATE):

```sql
CREATE TABLE docs (id BIGINT PRIMARY KEY, label VARCHAR(30), v VECTOR(2));
INSERT INTO docs VALUES (1,'one','[1,0]'),(2,'two','[0,2]');
SELECT id,label FROM docs WHERE id >= 1 ORDER BY id LIMIT 10;
SELECT id,L2_DISTANCE(v,'[0,0]') AS distance FROM docs ORDER BY distance LIMIT 2;
BEGIN;
UPDATE docs SET label='changed',v='[3,0]' WHERE id=1;
SELECT id FROM docs ORDER BY L2_DISTANCE(v,'[0,0]') LIMIT 1;
ROLLBACK;
BEGIN;
INSERT INTO docs VALUES (3,'committed','[0,0]');
COMMIT;
```

## Local verification and limitations

`tests/core_tests.cpp` is an independent supplemental suite, covering SQL,
transaction statement atomicity, read-your-writes, rollback, Unicode, finite
float32 vectors, exact filtered top-K, and process-kill recovery.

`tests/benchmark.cpp` uses reproducible local uniform random data: 10,000 rows,
128 dimensions, 100-row committed batches, 1,000 queries, K=10, half with an
equality filter. It validates exact results with an independent full-sort oracle
and verifies every persisted row after reopening. The generated input and
validation are outside measured core execution time. Query timing includes
parsing, execution, and local text formatting, but not pipe transport. The
benchmark runs in-process with its data generator, so its RSS includes the harness.
File sizes are not physical I/O. These measurements cannot be substituted for
the official end-to-end T, cgroup B/M, baseline, or score E.

```sh
./build/core_benchmark --data-root /data/bench --seed 6109
./build/core_benchmark --data-root /data/bench --seed 6110
./build/core_benchmark --data-root /data/bench --seed 6111
```

`tests/resource_test.cpp` creates ~246 MB of vector data in bounded batches and
then reopens and queries it. Run it in a container limited to 128 MiB, with swap
disabled, to check data larger than the memory budget. Tests create fresh
subdirectories and retain their files for inspection.

SQL coverage and error behavior follow the supplied prose and the documented
local grammar; compatibility with the unpublished complete official grammar is
unverified. There is no network listener. All database persistence is written to
the configured data directory (use `/data` in containers). `CREATE VECTOR INDEX`
does not select an approximate algorithm; exact search remains the correctness
baseline. Official ann requirements must be checked after the package arrives.

See `docs/validation.md` for actual run results, and `agent/conversation.json` for
the provenance of this development snapshot. Agent-generated implementation and
test evidence must not be attributed to student understanding.
