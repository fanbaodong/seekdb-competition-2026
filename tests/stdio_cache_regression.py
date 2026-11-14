#!/usr/bin/env python3
"""Black-box cache/borrowed INSERT intersections; place beside stdio_regression.py.

python3 tests/stdio_cache_regression.py --binary ./build/minivectordb
python3 tests/stdio_cache_regression.py \
  --command '["./build/minivectordb", "--data", "{data_dir}"]'

This launches a direct trusted database executable, not a Docker controller.
All data/logs are retained in a fresh test-owned directory. No caller path is deleted.
Only output semantics are asserted; cache construction is not instrumented.
"""
import argparse
import json
import math
from pathlib import Path
import tempfile

from stdio_regression import Session, check


def vector(value):
    return "'[" + ",".join([str(value)] * 128) + "]'"


def exercise(command, root, timeout):
    answers = []

    def verify(session, expected, filtered):
        sql = "SELECT id,L2_DISTANCE(v," + vector(0.5) + ") AS d FROM t"
        if filtered:
            sql += " WHERE bucket=1"
        sql += " ORDER BY d LIMIT 3;"
        for repeat in range(4):
            rows = session.sql(sql)["rows"]
            ids = [row[0] for row in rows]
            check(ids == expected, "cache intersection expected %r, got %r" % (expected, rows))
            for ident, distance in rows:
                delta = 0.0 if ident in (1001, 1003) else 0.125 if ident == 1 else 0.25
                expected_distance = math.sqrt(128.0 * delta * delta)
                check(math.isclose(distance, expected_distance, rel_tol=1e-12, abs_tol=1e-12),
                      "cache intersection distance differs for id %r: %r" % (ident, distance))
            answers.append({"filtered": filtered, "repeat": repeat, "ids": ids})

    data = root / "data"
    logs = root / "logs"
    with Session(command, data, logs, timeout) as db:
        db.sql("CREATE TABLE t (id BIGINT PRIMARY KEY,bucket BIGINT,label VARCHAR(32),v VECTOR(128));")
        for start in range(1, 601, 100):
            rows = ["(%d,%d,'r',%s)" % (i, i % 2, vector(0.625 if i == 1 else 0.25 if i % 2 else 0.75))
                    for i in range(start, start + 100)]
            check(db.sql("INSERT INTO t VALUES " + ",".join(rows) + ";")["affected_rows"] == 100, "initial INSERT count")
        verify(db, [1, 2, 3], False); verify(db, [1, 3, 5], True)
        check(db.sql("INSERT INTO t VALUES (1001,1,'new'," + vector(0.5) + ");")["affected_rows"] == 1, "new INSERT count")
        verify(db, [1001, 1, 2], False); verify(db, [1001, 1, 3], True)
        db.sql("BEGIN;")
        verify(db, [1001, 1, 2], False); verify(db, [1001, 1, 3], True)
        db.sql("INSERT INTO t VALUES (1003,1,'tx'," + vector(0.5) + ");")
        verify(db, [1001, 1003, 1], False); verify(db, [1001, 1003, 1], True)
        db.sql("ROLLBACK;")
        verify(db, [1001, 1, 2], False); verify(db, [1001, 1, 3], True)
        sql = "INSERT INTO t VALUES (1005,1,'bad'," + vector(0.5) + "),(1,1,'duplicate'," + vector(0.5) + ");"
        failed = db.sql(sql, ident="duplicate", success=False)
        check(failed["error"]["code"] == "DUPLICATE_KEY", "wrong failed INSERT error")
        verify(db, [1001, 1, 2], False); verify(db, [1001, 1, 3], True)
        db.finish()
    with Session(command, data, logs, timeout) as db:
        verify(db, [1001, 1, 2], False); verify(db, [1001, 1, 3], True)
        db.finish()
    return {"passed": True, "queries_verified": len(answers), "sessions": 2,
            "scope": "Exact black-box results for repeated 600+ row equality/unfiltered queries, INSERT, in-transaction INSERT, ROLLBACK, failed multirow INSERT and restart; no claim about which internal path executes",
            "answers": answers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    launch = parser.add_mutually_exclusive_group(required=True)
    launch.add_argument("--binary", help="Direct database binary; --data is supplied automatically")
    launch.add_argument("--command", help="JSON array of direct executable and arguments, with {data_dir}")
    parser.add_argument("--data-root", type=Path)
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    command = [str(Path(args.binary).resolve()), "--data", "{data_dir}"] if args.binary else json.loads(args.command)
    if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):
        parser.error("--command must be a nonempty JSON array of strings")
    if not any("{data_dir}" in part for part in command):
        parser.error("--command must contain {data_dir} to isolate test storage")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.data_root:
        args.data_root.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="mvdb-stdio-cache-", dir=args.data_root))
    output = args.output or root / "result.json"
    try:
        result = exercise(command, root, args.timeout)
    except Exception as error:
        result = {"passed": False, "error": repr(error), "data_root": str(root)}
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        raise
    result["data_root"] = str(root)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "answers"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
