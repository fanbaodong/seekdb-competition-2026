#!/usr/bin/env python3
"""Check JSON_CONTAINS execution semantics and time real SQL scans.

Uses an isolated, temporary database on an already running seekdb. Set
MULTIMODAL_TEST_DSN to a PyMySQL connection dictionary when needed. These are
diagnostic measurements, not the competition throughput score.
"""

import argparse
import json
import os
from pathlib import Path
import statistics
import time
import uuid

import pymysql


def run(rows, repetitions):
    dsn = json.loads(os.environ.get("MULTIMODAL_TEST_DSN", "{}"))
    dsn.setdefault("host", "127.0.0.1")
    dsn.setdefault("port", 2881)
    dsn.setdefault("user", "root")
    dsn.update(autocommit=True, charset="utf8mb4")
    database = "json_probe_" + uuid.uuid4().hex
    checks = []
    timings = {}
    with pymysql.connect(**dsn) as connection, connection.cursor() as cursor:
        cursor.execute("SET ob_query_timeout=120000000")
        cursor.execute(f"CREATE DATABASE `{database}`")
        try:
            cursor.execute(f"USE `{database}`")
            cursor.execute("CREATE TABLE docs (id INT PRIMARY KEY, tags JSON, probe JSON, doc JSON, path VARCHAR(32))")
            cursor.execute("CREATE TABLE anchors (id INT PRIMARY KEY, tags JSON)")
            cursor.executemany("INSERT INTO anchors VALUES (%s,%s)", [(0, '["item","even"]'), (1, '["item","even"]')])
            for begin in range(0, rows, 500):
                batch = []
                for index in range(begin, min(rows, begin + 500)):
                    tags = ["item", "even" if index % 2 == 0 else "odd", "商品😀"]
                    probe = "even" if index % 3 == 0 else "absent"
                    batch.append((index, json.dumps(tags, ensure_ascii=False), json.dumps(probe),
                                  json.dumps({"tags": tags, "nested": {"value": index % 2}}, ensure_ascii=False),
                                  "$.tags" if index % 2 == 0 else "$.missing"))
                cursor.executemany("INSERT INTO docs VALUES (%s,%s,%s,%s,%s)", batch)

            def check(name, sql, expected, parameters=None):
                cursor.execute(sql, parameters)
                actual = cursor.fetchone()[0]
                if actual != expected:
                    raise AssertionError(f"{name}: expected {expected!r}, got {actual!r}")
                checks.append(name)

            even = (rows + 1) // 2
            cases = [
                ("scalar_constant", "SELECT SUM(JSON_CONTAINS(tags,%s)) FROM docs", ('"even"',), even),
                ("array_constant", "SELECT SUM(JSON_CONTAINS(tags,%s)) FROM docs", ('["item","even"]',), even),
                ("object_constant", "SELECT SUM(JSON_CONTAINS(doc,%s)) FROM docs", ('{"nested":{"value":0}}',), even),
                ("constant_path", "SELECT SUM(JSON_CONTAINS(doc,%s,'$.tags')) FROM docs", ('"even"',), even),
                ("changing_path", "SELECT SUM(JSON_CONTAINS(doc,%s,path)) FROM docs", ('"even"',), even),
                ("changing_candidate", "SELECT SUM(JSON_CONTAINS(tags,probe)) FROM docs", None, (rows + 5) // 6),
                ("unicode", "SELECT SUM(JSON_CONTAINS(tags,%s)) FROM docs", (json.dumps("商品😀", ensure_ascii=False),), rows),
                ("empty_array", "SELECT SUM(JSON_CONTAINS(tags,'[]')) FROM docs", None, rows),
            ]
            for name, sql, parameters, expected in cases:
                check(name, sql, expected, parameters)
            check("correlated_parameter", "SELECT SUM((SELECT /*+ NO_UNNEST */ JSON_CONTAINS(a.tags,d.probe) FROM anchors a WHERE a.id=MOD(d.id,2))) FROM docs d", (rows + 2) // 3)
            check("sql_null_candidate", "SELECT SUM(JSON_CONTAINS(tags,NULL)) FROM docs", None)
            check("sql_null_target", "SELECT JSON_CONTAINS(NULL,'[]')", None)
            check("json_null", "SELECT JSON_CONTAINS('null','null')", 1)
            check("nested_array", "SELECT JSON_CONTAINS('[1,[2,3]]','[1,2]')", 1)
            check("null_then_value", "SELECT SUM(JSON_CONTAINS(IF(MOD(id,2)=0,NULL,tags),'\"odd\"')) FROM docs", rows // 2)

            cursor.execute("PREPARE contains_probe FROM %s", ("SELECT SUM(JSON_CONTAINS(tags,?)) FROM docs",))
            try:
                for index, (candidate, expected) in enumerate([
                    ('"even"', even), ('"odd"', rows // 2), ('"absent"', 0),
                    (None, None), ('["item"]', rows), ('["item","even"]', even),
                ]):
                    cursor.execute("SET @needle=%s", (candidate,))
                    check(f"prepared_reexecute_{index}", "EXECUTE contains_probe USING @needle", expected)
            finally:
                cursor.execute("DEALLOCATE PREPARE contains_probe")

            error_codes = {}
            for name, sql, parameters in [
                ("malformed_candidate", "SELECT SUM(JSON_CONTAINS(tags,%s)) FROM docs", ("[",)),
                ("malformed_path", "SELECT SUM(JSON_CONTAINS(doc,'0',%s)) FROM docs", ("$[",)),
                ("wildcard_path", "SELECT SUM(JSON_CONTAINS(doc,'0',%s)) FROM docs", ("$.*",)),
            ]:
                try:
                    cursor.execute(sql, parameters)
                except pymysql.MySQLError as error:
                    error_codes[name] = error.args[0]
                    checks.append(name)
                else:
                    raise AssertionError(f"{name}: invalid input was accepted")
            check("after_error", cases[0][1], even, cases[0][2])

            cursor.execute("CREATE TABLE large_docs (id INT PRIMARY KEY, doc JSON)")
            large = {"pad": "x" * 70000, "tags": ["商品😀", "even"], "n": 1}
            cursor.executemany("INSERT INTO large_docs VALUES (%s,%s)",
                               [(i, json.dumps(large, ensure_ascii=False)) for i in range(4)])
            check("large_lob_target", "SELECT SUM(JSON_CONTAINS(doc,'{\"n\":1}')) FROM large_docs", 4)
            check("large_lob_missing", "SELECT SUM(JSON_CONTAINS(doc,'{\"n\":2}')) FROM large_docs", 0)
            check("json_set_target", "SELECT SUM(JSON_CONTAINS(JSON_SET(doc,'$.n',2),'{\"n\":2}')) FROM large_docs", 4)
            check("json_remove_target", "SELECT SUM(JSON_CONTAINS(JSON_REMOVE(doc,'$.n'),'{\"n\":1}')) FROM large_docs", 0)
            connection.begin()
            cursor.execute("UPDATE large_docs SET doc=JSON_SET(doc,'$.n',2) WHERE id<2")
            check("partial_update_visible", "SELECT SUM(JSON_CONTAINS(doc,'{\"n\":2}')) FROM large_docs", 2)
            connection.rollback()
            check("partial_update_rollback", "SELECT SUM(JSON_CONTAINS(doc,'{\"n\":1}')) FROM large_docs", 4)

            cursor.execute("CREATE TABLE text_docs (id INT PRIMARY KEY, doc LONGTEXT)")
            cursor.executemany("INSERT INTO text_docs VALUES (%s,%s)", [(0, '[\"even\"]'), (1, '[')])
            try:
                cursor.execute("SELECT SUM(JSON_CONTAINS(doc,'\"even\"')) FROM text_docs")
            except pymysql.MySQLError as error:
                error_codes["malformed_later_target"] = error.args[0]
                checks.append("malformed_later_target")
            else:
                raise AssertionError("later malformed target was accepted")

            for name, sql, parameters, expected in cases:
                for _ in range(2):
                    cursor.execute(sql, parameters)
                    cursor.fetchall()
                samples = []
                for _ in range(repetitions):
                    start = time.perf_counter()
                    cursor.execute(sql, parameters)
                    actual = cursor.fetchone()[0]
                    samples.append((time.perf_counter() - start) * 1000)
                    if actual != expected:
                        raise AssertionError(f"{name}: timed query changed its result")
                median = statistics.median(samples)
                timings[name] = {"milliseconds": samples, "median_ms": median,
                                 "rows_per_second": rows * 1000 / median}
            return {"passed": True, "rows": rows, "checks": checks,
                    "expected_error_codes": error_codes, "diagnostic_sql_scans": timings}
        finally:
            cursor.execute(f"DROP DATABASE `{database}`")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--repetitions", type=int, default=7)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.rows < 1 or args.repetitions < 1:
        parser.error("rows and repetitions must be positive")
    result = run(args.rows, args.repetitions)
    rendered = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
