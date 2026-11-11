# Official protocol integration — 2026-11-11

## Scope and sources

Official package: `https://github.com/oceanbase/seekdb`, branch
`2026-competition-round2`, SHA `f4d4e26653af823a7601668802f80e374ad6643c`.
`STDIO_PROTOCOL.md`, `mysqltest/` and `protocol_check/` were copied unchanged.
The official driver and expectations were not adjusted to match our output.

The prior version defaulted to `--help` and offered only a SQL-line developer
adapter. The default is now official JSONL: recovery before ready, execute and
shutdown requests, original id types, correct response fields, immediate flush,
rollback and close on shutdown/EOF. The core engine/parser remain unchanged.
nlohmann/json v3.11.3 is vendored solely for transport serialization.

## Executed checks

Image: `minivectordb:protocol-20261111` (Linux x86_64, built from source).
Local image ID: `sha256:6b4ed4ee3473d5e869b4ea8d6e2844fc704679967da97a9ae00f1032844d5948`.

| Check | Result | Evidence |
|---|---|---|
| Official Docker ready/shutdown | PASS | `artifacts/official-handshake-20261111/result.json` |
| Official public cases | 20 / 20 PASS, 95 SQL | `artifacts/official-public-20261111/result.json` |
| Supplemental JSONL tests | 4 suites, 623 assertions, 9 sessions, 0 failures | `artifacts/stdio-regression-20261111.txt` |
| Core regression | 9 suites, 19,480 assertions, 0 failures | `artifacts/core-tests-20261111.txt` |

Official tests ran in WSL with the unmodified official Python driver against the
actual Docker image, without extra entrypoint arguments. The driver enforced
no network, read-only root filesystem, dropped capabilities, 2 CPUs, 2 GiB,
no swap, 128 PID, original timeouts and float tolerances. Each case had a separate
data volume; restart reused that case's volume.

Supplemental tests used a native Linux build over real stdin/stdout pipes. They
covered string/integer id values, BIGINT min/max, Unicode, semicolons/newlines in
SQL strings, duplicate JSON keys, invalid UTF-8/nonfinite inputs, errors followed
by valid requests, shutdown/EOF rollback, SIGKILL durability and repeated reopening.
They do not claim fault injection at every recovery instruction.

Commands from repository root (Linux/WSL):

```sh
docker build -t minivectordb:protocol-20261111 .
python3 protocol_check/run.py --image minivectordb:protocol-20261111 --handshake-only --output docs/artifacts/official-handshake-20261111
python3 protocol_check/run.py --image minivectordb:protocol-20261111 --output docs/artifacts/official-public-20261111
python3 tests/stdio_regression.py --command '["./build/minivectordb","--data","{data_dir}"]'
docker run --rm --network none --cpus 2 --memory 256m --memory-swap 256m --entrypoint core_tests minivectordb:protocol-20261111 --data-root /data/tests
```

## Local core performance regression

Same 10,000-row / 128-dimensional / 1,000-query workload as the previous local
check. Fresh containers, 2 CPU quota, 512 MiB, no swap/network. Both recall groups
were 1.0 every round; all persisted rows were verified.

| Seed | Write seconds | Query seconds | Restart seconds |
|---|---:|---:|---:|
| 6109 | 0.640448 | 0.215820 | 0.005413 |
| 6110 | 0.613626 | 0.211975 | 0.005404 |
| 6111 | 0.606263 | 0.214626 | 0.005152 |

Median write: 0.613626 s; median query: 0.214626 s. Previous query median was
0.217976 s, so no material regression was observed. This is core timing, not
official end-to-end timing or a score. Generator/oracle memory is included in
harness RSS; file size is not physical I/O. Raw output:
`artifacts/protocol-core-{6109,6110,6111}.json`.

## Remaining verification

Official hidden cases and platform ranking were not run. Public tests cannot
prove all 29 formal cases pass. Known index/sort/log-growth limits in `design.md`
remain documented. No platform submission was triggered by these local checks.
Submit the final branch/SHA to obtain the formal result.
