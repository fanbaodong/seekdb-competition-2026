#!/usr/bin/env python3
"""Supplemental black-box JSONL checks; not the official hidden test suite.

Example (Linux, from repository root):
  python3 tests/stdio_regression.py \
    --command '["./build/minivectordb", "--data", "{data_dir}"]' \
    --data-root /tmp/mvdb-stdio-tests

Every process uses a fresh test-owned directory, except intentional reopen tests.
Artifacts are retained. The harness never removes caller directories. Reader and
writer threads put all pipe operations behind per-operation timeouts on Windows
as well as Unix. The command must directly launch the trusted database executable;
this is not a Docker-controller or an arbitrary descendant-process cleanup tool.
"""
import argparse
import json
import math
import queue
import subprocess
import tempfile
import threading
import time
from pathlib import Path


ASSERTIONS = 0
MAX_LINE = 16 * 1024 * 1024


def check(condition, message):
    global ASSERTIONS
    ASSERTIONS += 1
    if not condition:
        raise AssertionError(message)


def strict_json(raw):
    def constant(value):
        raise ValueError("non-standard JSON constant: " + value)

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate response key: " + key)
            result[key] = value
        return result

    obj = json.loads(raw.decode("utf-8"), parse_constant=constant,
                     object_pairs_hook=pairs)

    def finite(value):
        if isinstance(value, float):
            check(math.isfinite(value), "response contains non-finite number")
        elif isinstance(value, list):
            for item in value:
                finite(item)
        elif isinstance(value, dict):
            for item in value.values():
                finite(item)
    finite(obj)
    return obj


class Session:
    counter = 0

    def __init__(self, command, data, logs, timeout):
        Session.counter += 1
        self.timeout = timeout
        self.data = data
        data.mkdir(parents=True, exist_ok=True)
        logs.mkdir(parents=True, exist_ok=True)
        self.log_path = logs / ("stderr-%03d.log" % Session.counter)
        self.log = self.log_path.open("wb")
        self.transcript = (logs / ("wire-%03d.jsonl" % Session.counter)).open(
            "w", encoding="utf-8", newline="\n")
        self.queue = queue.Queue()
        self.proc = None
        self.thread = None
        try:
            argv = [part.replace("{data_dir}", str(data)) for part in command]
            self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=self.log,
                                         bufsize=0)
            self.thread = threading.Thread(target=self._read_lines, daemon=True)
            self.thread.start()
            # No input is sent before this read: ready must be proactive/flushed.
            check(self.read() == {"type": "ready"}, "ready object differs")
        except BaseException:
            self.close()
            raise

    def _read_lines(self):
        try:
            while True:
                line = self.proc.stdout.readline(MAX_LINE + 1)
                if not line:
                    self.queue.put(("eof", b""))
                    return
                if len(line) > MAX_LINE or not line.endswith(b"\n"):
                    self.queue.put(("error", "oversized or unterminated response"))
                    return
                self.queue.put(("line", line))
        except Exception as error:
            self.queue.put(("error", repr(error)))

    def _event(self):
        try:
            return self.queue.get(timeout=self.timeout)
        except queue.Empty as error:
            raise TimeoutError("response timeout; stderr=" + str(self.log_path)) from error

    def read(self):
        kind, payload = self._event()
        check(kind == "line", "expected response, got %s: %r" % (kind, payload))
        check(payload != b"\n", "blank stdout line")
        obj = strict_json(payload)
        check(isinstance(obj, dict), "response is not an object")
        self.transcript.write(json.dumps({"direction": "out", "message": obj},
                                         ensure_ascii=False, allow_nan=False) + "\n")
        self.transcript.flush()
        return obj

    def send_raw(self, payload):
        check(self.queue.empty(), "unsolicited stdout before request")
        result = queue.Queue(maxsize=1)

        def write():
            try:
                data = memoryview(payload)
                while data:
                    count = self.proc.stdin.write(data)
                    if not count:
                        raise BrokenPipeError("zero-byte request write")
                    data = data[count:]
                self.proc.stdin.flush()
                result.put(None)
            except Exception as error:
                result.put(error)

        threading.Thread(target=write, daemon=True).start()
        try:
            error = result.get(timeout=self.timeout)
        except queue.Empty as error:
            raise TimeoutError("request write timeout") from error
        if error is not None:
            raise error

    def request(self, obj):
        self.transcript.write(json.dumps({"direction": "in", "message": obj},
                                         ensure_ascii=False, allow_nan=False) + "\n")
        self.transcript.flush()
        self.send_raw((json.dumps(obj, ensure_ascii=False, allow_nan=False) + "\n").encode())
        response = self.read()
        check(type(response.get("id")) is type(obj["id"]), "id type changed")
        check(response.get("id") == obj["id"], "id value changed")
        check(type(response.get("ok")) is bool, "ok must be a JSON boolean")
        return response

    def sql(self, sql, ident=1, mode="exact", success=True):
        response = self.request({"id": ident, "op": "execute", "sql": sql,
                                 "search_mode": mode})
        if success:
            check(response["ok"] is True, "SQL failed: %s: %r" % (sql, response))
        else:
            error_response(response)
        return response

    def finish(self, shutdown=True):
        if shutdown:
            response = self.request({"id": "shutdown-关闭", "op": "shutdown"})
            check(response == {"id": "shutdown-关闭", "ok": True},
                  "shutdown response differs")
        self.proc.stdin.close()
        code = self.proc.wait(timeout=self.timeout)
        check(code == 0, "normal exit must return zero")
        kind, payload = self._event()
        check(kind == "eof", "extra stdout after shutdown/EOF: %r" % (payload,))

    def crash(self):
        self.proc.kill()  # SIGKILL on POSIX; terminate-process on Windows.
        self.proc.wait(timeout=self.timeout)
        check(self.proc.returncode != 0, "crash did not terminate the process")

    def close(self):
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.kill()
            self.proc.wait(timeout=self.timeout)
            if self.thread is not None:
                self.thread.join(timeout=min(1.0, self.timeout))
            for stream in (self.proc.stdin, self.proc.stdout):
                if stream is not None and not stream.closed:
                    stream.close()
        self.log.close()
        self.transcript.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def error_response(response):
    check(response.get("ok") is False, "request should fail: %r" % response)
    error = response.get("error")
    check(isinstance(error, dict), "error must be an object")
    check(isinstance(error.get("code"), str) and bool(error["code"]),
          "error.code must be a nonempty string")


def affected(response, count):
    check(type(response.get("affected_rows")) is int, "affected_rows must be integer")
    check(response["affected_rows"] == count, "affected row count differs")


def rows(response, columns, wanted):
    check(response.get("columns") == columns, "column names/order differ")
    check(response.get("rows") == wanted, "rows differ: %r" % response.get("rows"))


def transport_and_types(factory):
    smallest, largest = -(2 ** 63), 2 ** 63 - 1
    text = "值;第二行\n'OceanBase' 🚀"
    literal = text.replace("'", "''")
    with factory() as db:
        db.sql("CREATE TABLE docs (id BIGINT PRIMARY KEY, n BIGINT, text VARCHAR(64), v VECTOR(3));")
        affected(db.sql("INSERT INTO docs VALUES (%d,%d,'%s','[1,0,0]'),(%d,%d,'另一个','[0,2,0]');" %
                        (smallest, largest, literal, largest, smallest)), 2)
        for ident in [0, -1, smallest, largest, 2 ** 64 - 1, "用户-id;\n中文"]:
            result = db.sql("SELECT id,n,text,v FROM docs ORDER BY id;", ident=ident)
            rows(result, ["id", "n", "text", "v"],
                 [[smallest, largest, text, [1, 0, 0]], [largest, smallest, "另一个", [0, 2, 0]]])
            for row in result["rows"]:
                check(type(row[0]) is int and type(row[1]) is int, "BIGINT became non-integer")
        rows(db.sql("SELECT id,text FROM docs WHERE n = 0;"), ["id", "text"], [])
        statement = "SELECT id,L2_DISTANCE(v,'[0,0,0]') AS distance FROM docs ORDER BY distance LIMIT 2;"
        exact = db.sql(statement)
        ann = db.sql(statement, mode="ann", ident="ann")
        rows(exact, ["id", "distance"], [[smallest, 1], [largest, 2]])
        check(ann["rows"] == exact["rows"], "small ann query differs from exact")
        db.finish()


def failures_and_continuation(factory):
    with factory() as db:
        db.sql("CREATE TABLE t (id BIGINT PRIMARY KEY, name VARCHAR(16));")
        affected(db.sql("INSERT INTO t VALUES (1,'original');"), 1)
        error_response(db.request({"id": "unknown-op", "op": "not_an_operation"}))
        db.sql("INSERT INTO t VALUES (2,'invalid-mode');", mode="not_a_mode", success=False)
        db.sql("ALTER TABLE t ADD x BIGINT;", success=False)
        db.sql("INSERT INTO t VALUES (3,'must-not-stay'),(1,'duplicate');", success=False)
        # Incoming malformed JSON has no unambiguous id contract. Require an
        # error and no database mutation, but do not assert its response id.
        malformed = [
            b'{"id":"duplicate-key","op":"execute","sql":"INSERT INTO t VALUES (4,\'a\');","sql":"INSERT INTO t VALUES (5,\'b\');","search_mode":"exact"}\n',
            b'{"id":"bad-number","op":"execute","sql":"DELETE FROM t;","search_mode":"exact","extra":NaN}\n',
            b'{"id":"bad-utf8","op":"execute","sql":"DELETE FROM t;","extra":"\xff"}\n',
        ]
        for raw in malformed:
            db.send_raw(raw)
            error_response(db.read())
            rows(db.sql("SELECT id,name FROM t ORDER BY id;"), ["id", "name"], [[1, "original"]])
        db.sql("BEGIN;")
        affected(db.sql("INSERT INTO t VALUES (6,'earlier');"), 1)
        db.sql("INSERT INTO t VALUES (7,'must-not-stay'),(6,'duplicate');", success=False)
        rows(db.sql("SELECT id FROM t ORDER BY id;"), ["id"], [[1], [6]])
        db.sql("COMMIT;")
        db.finish()


def shutdown_and_eof(factory):
    with factory() as db:
        db.sql("CREATE TABLE durable (id BIGINT PRIMARY KEY, name VARCHAR(16));")
        db.sql("INSERT INTO durable VALUES (1,'committed');")
        db.sql("BEGIN;")
        db.sql("INSERT INTO durable VALUES (2,'uncommitted');")
        rows(db.sql("SELECT id FROM durable ORDER BY id;"), ["id"], [[1], [2]])
        db.finish()
    with factory() as db:
        rows(db.sql("SELECT id,name FROM durable;"), ["id", "name"], [[1, "committed"]])
        db.sql("BEGIN;")
        db.sql("DELETE FROM durable WHERE id=1;")
        db.sql("INSERT INTO durable VALUES (3,'eof-pending');")
        db.finish(shutdown=False)
    with factory() as db:
        rows(db.sql("SELECT id,name FROM durable;"), ["id", "name"], [[1, "committed"]])
        db.finish()


def crash_and_repeated_recovery(factory):
    with factory() as db:
        db.sql("CREATE TABLE events (id BIGINT PRIMARY KEY, name VARCHAR(24), v VECTOR(2));")
        db.sql("INSERT INTO events VALUES (1,'autocommit','[1,0]');")
        db.sql("BEGIN;")
        db.sql("UPDATE events SET name='committed' WHERE id=1;")
        db.sql("INSERT INTO events VALUES (2,'committed','[0,2]');")
        db.sql("COMMIT;")
        db.sql("BEGIN;")
        db.sql("DELETE FROM events WHERE id=1;")
        db.sql("INSERT INTO events VALUES (3,'uncommitted','[0,0]');")
        db.crash()
    # Repeated recovery after a completed reopen is tested. This is not a claim
    # of deterministic fault injection in the middle of the recovery algorithm.
    for attempt in range(3):
        with factory() as db:
            rows(db.sql("SELECT id,name FROM events ORDER BY id;"),
                 ["id", "name"], [[1, "committed"], [2, "committed"]])
            rows(db.sql("SELECT id FROM events WHERE id >= 1 ORDER BY L2_DISTANCE(v,'[0,0]') LIMIT 2;"),
                 ["id"], [[1], [2]])
            if attempt < 2:
                db.crash()
            else:
                db.finish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command", required=True, help="JSON array of executable argv")
    parser.add_argument("--data-root", help="parent of a newly created retained test directory")
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args()
    command = json.loads(args.command)
    if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
        parser.error("--command must be a nonempty JSON array of strings")
    if not any("{data_dir}" in part for part in command):
        parser.error("--command must contain {data_dir} to isolate test storage")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.data_root:
        Path(args.data_root).mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="mvdb-stdio-", dir=args.data_root)).resolve()
    suites = [transport_and_types, failures_and_continuation,
              shutdown_and_eof, crash_and_repeated_recovery]
    reports = []
    started = time.monotonic()
    for suite in suites:
        area = root / suite.__name__
        factory = lambda: Session(command, area / "data", area / "logs", args.timeout)
        try:
            suite(factory)
            reports.append({"suite": suite.__name__, "passed": True})
            print("PASS " + suite.__name__, flush=True)
        except Exception as error:
            reports.append({"suite": suite.__name__, "passed": False,
                            "error": type(error).__name__ + ": " + str(error)})
            print("FAIL %s: %s" % (suite.__name__, reports[-1]["error"]), flush=True)
    report = {"kind": "supplemental_stdio_regression", "passed": all(x["passed"] for x in reports),
              "assertions": ASSERTIONS, "sessions": Session.counter,
              "seconds": time.monotonic() - started, "suites": reports,
              "retained_data": str(root)}
    (root / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                       encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, allow_nan=False), flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
