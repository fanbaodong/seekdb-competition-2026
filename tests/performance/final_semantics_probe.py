#!/usr/bin/env python3
"""Integration coverage for final-round input and dependency boundary cases.

Runs against an existing local seekdb and starts its own local mock endpoint.
Uses only a uniquely named temporary database/model and temporary JSONL file.
"""

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import uuid

import pymysql


def run(directory, mock_port):
    root = Path(__file__).resolve().parents[2]
    mock = root / "tools/deploy/mysql_test/test_suite/ai_function/include/ai_column_mock.py"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", mock_port))
    Path(f"/tmp/seekdb_ai_column_mock_{mock_port}").mkdir(exist_ok=True)
    mock_process = subprocess.Popen([sys.executable, str(mock), "serve", str(mock_port)],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    name = "final_probe_" + uuid.uuid4().hex[:16]
    endpoint = name + "_ep"
    dsn = json.loads(os.environ.get("MULTIMODAL_TEST_DSN", "{}"))
    dsn.setdefault("host", "127.0.0.1")
    dsn.setdefault("port", 2881)
    dsn.setdefault("user", "root")
    dsn.update(autocommit=True, charset="utf8mb4")
    checks = []
    created_model = created_endpoint = created_database = False
    try:
        deadline = time.monotonic() + 15
        while True:
            if mock_process.poll() is not None:
                raise RuntimeError("local mock exited before readiness")
            try:
                with socket.create_connection(("127.0.0.1", mock_port), timeout=0.1):
                    break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("local mock did not become ready")
                time.sleep(0.05)
        with pymysql.connect(**dsn) as conn, conn.cursor() as cur, tempfile.TemporaryDirectory(dir=directory) as temporary:
            def sql(statement, params=()):
                cur.execute(statement, params)
                return cur.fetchall() if cur.description else ()

            def check(label, statement, expected, params=()):
                actual = sql(statement, params)
                assert actual == expected, (label, actual, expected)
                checks.append(label)

            def tasks():
                return sql("SELECT a.* FROM oceanbase.__all_ai_column_task a "
                           "JOIN oceanbase.__all_table t ON a.table_id=t.table_id "
                           "JOIN oceanbase.__all_database d ON t.database_id=d.database_id "
                           "WHERE d.database_name=%s ORDER BY a.table_id", (name,))

            try:
                sql(f"CREATE DATABASE `{name}`")
                created_database = True
                sql(f"USE `{name}`")
                sql("SET enable_file_sql=ON")
                source = Path(temporary) / "mixed.jsonl"
                values = ["中文\n\"value\"", [1, {"nested": []}], {}, True, 18446744073709551615, None]
                source.write_text("".join(json.dumps(dict(id=i, value=value), ensure_ascii=False) + "\n"
                                          for i, value in enumerate(values)), encoding="utf-8")
                rows = sql("SELECT id,JSON_TYPE(value),value FROM read_json(%s) ORDER BY id", (str(source),))
                assert [None if row[2] is None else json.loads(row[2]) for row in rows] == values, rows
                assert [row[1] for row in rows] == ["STRING", "ARRAY", "OBJECT", "BOOLEAN", "UNSIGNED INTEGER", None], rows
                checks.append("native_mixed_jsonl_types")
                # References span several bitmap words, including the first
                # and last source columns of a wider generated-column schema.
                columns = ",".join(f"c{i} INT DEFAULT {i}" for i in range(129))
                sql("CREATE TABLE wide(id INT PRIMARY KEY," + columns +
                    ",g INT GENERATED ALWAYS AS(c0+c31+c32+c63+c64+c127+c128) STORED,KEY g_idx(g))")
                sql("INSERT INTO wide(id) VALUES(1)")
                check("wide_generated_column_dependencies", "SELECT g FROM wide", ((445,),))
                sql("START TRANSACTION")
                sql("UPDATE wide SET c32=c32+100,c128=c128+100 WHERE id=1")
                check("wide_generated_index_update", "SELECT /*+ INDEX(wide g_idx) */ id FROM wide WHERE g=645", ((1,),))
                sql("ROLLBACK")
                check("wide_generated_index_rollback", "SELECT /*+ INDEX(wide g_idx) */ id FROM wide WHERE g=445", ((1,),))
                sql("CREATE TABLE wide_copy LIKE wide")
                sql("INSERT INTO wide_copy(id) VALUES(2)")
                check("copied_generated_column_dependencies", "SELECT id,g FROM wide_copy", ((2, 445),))
                sql("CALL DBMS_AI_SERVICE.CREATE_AI_MODEL(%s,%s)",
                    (name, json.dumps(dict(type="dense_embedding", model_name="mock-embed"))))
                created_model = True
                sql("CALL DBMS_AI_SERVICE.CREATE_AI_MODEL_ENDPOINT(%s,%s)",
                    (endpoint, json.dumps(dict(ai_model_name=name, provider="openai", access_key="local-fixture",
                                               url=f"http://127.0.0.1:{mock_port}/v1/embeddings"))))
                created_endpoint = True
                check("missing_input_skips_model_lookup", "SELECT AI_EMBED('no_such_probe_model',JSON_OBJECT('type','image_uri')) IS NULL", ((1,),))
                check("null_dimension", "SELECT AI_EMBED(%s,'vec-ten',NULL) IS NULL", ((1,),), (name,))
                sql(f"CREATE TABLE docs(id INT PRIMARY KEY,content LONGTEXT COLLATE utf8mb4_general_ci,"
                    f"v VECTOR(4) AI COLUMN(AI_EMBED('{name}',content,4)) WITH(sync_mode='async',max_retries=2))")
                large = "vec-ten" + "x" * 20000
                sql("INSERT INTO docs(id,content) VALUES(1,%s),(2,'vec-twenty')", (large,))
                deadline = time.monotonic() + 30
                while sql("SELECT COUNT(*) FROM docs WHERE v IS NOT NULL") != ((2,),) or tasks():
                    if time.monotonic() >= deadline:
                        raise TimeoutError("AI columns did not become ready")
                    time.sleep(0.1)
                sql("CREATE VECTOR INDEX idx_v ON docs(v) WITH(distance=l2,type=hnsw,lib=vsag)")
                deadline = time.monotonic() + 30
                while tasks():
                    if time.monotonic() >= deadline:
                        raise TimeoutError("post-index AI tasks did not drain")
                    time.sleep(0.1)
                sql("START TRANSACTION")
                sql("UPDATE docs SET content=content WHERE id=1")
                assert tasks() == (), ("single_row_noop", tasks())
                sql("ROLLBACK")
                sql("START TRANSACTION")
                sql("UPDATE docs SET content=content")
                check("indexed_lob_noop_preserves_vectors", "SELECT COUNT(*) FROM docs WHERE v IS NOT NULL", ((2,),))
                check("batch_noop_preserves_distinct_vectors", "SELECT id,l2_distance(v,[10,0,0,0]) FROM docs ORDER BY id", ((1, 0), (2, 10)))
                assert tasks() == (), tasks()
                sql("ROLLBACK")
                sql("START TRANSACTION")
                sql("UPDATE docs SET content=%s WHERE id=1", (large,))
                check("equal_lob_literal_preserves_vector", "SELECT v IS NOT NULL FROM docs WHERE id=1", ((1,),))
                sql("ROLLBACK")
                sql("START TRANSACTION")
                sql("UPDATE docs SET content=UPPER(content) WHERE id=1")
                check("case_change_invalidates_lob", "SELECT v IS NULL FROM docs WHERE id=1", ((1,),))
                sql("ROLLBACK")
                sql("START TRANSACTION")
                sql("UPDATE docs SET content=CASE WHEN id=1 THEN content ELSE 'vec-zero' END")
                check("mixed_rows_invalidate_independently", "SELECT id,v IS NULL FROM docs ORDER BY id", ((1, 0), (2, 1)))
                before = tasks()
                assert len(before) == 1, before
                sql("UPDATE docs SET content=content WHERE id=2")
                assert tasks() == before, ("pending request replaced", before, tasks())
                checks.append("noop_retains_pending_request_identity")
                sql("ROLLBACK")
                sql("START TRANSACTION")
                sql("UPDATE docs SET content=CONCAT(content,'!')")
                pending = tasks()
                assert len(pending) == 2 and len({row[3] for row in pending}) == 2, ("batch request UUIDs", pending)
                checks.append("batch_changes_keep_distinct_request_ids")
                sql("ROLLBACK")
                check("indexed_rollback_restores_vector", "SELECT id FROM docs ORDER BY l2_distance(v,[20,0,0,0]) APPROXIMATE LIMIT 1", ((2,),))
            finally:
                conn.rollback()
                if created_database:
                    sql(f"DROP DATABASE `{name}`")
                if created_endpoint:
                    sql("CALL DBMS_AI_SERVICE.DROP_AI_MODEL_ENDPOINT(%s)", (endpoint,))
                if created_model:
                    sql("CALL DBMS_AI_SERVICE.DROP_AI_MODEL(%s)", (name,))
    finally:
        mock_process.terminate()
        try:
            mock_process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            mock_process.kill()
            mock_process.wait()
    return dict(passed=True, checks=checks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True, help="existing local directory readable by seekdb")
    parser.add_argument("--mock-port", type=int, default=19131)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.directory, args.mock_port)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
