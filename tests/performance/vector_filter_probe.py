#!/usr/bin/env python3
"""Independent high-dimensional ANN/filter diagnostic, not a competition score.

Requires NumPy and PyMySQL. Uses deterministic synthetic data in a temporary
database; leaves the official fixture, oracle and benchmark unchanged.
"""

import argparse
import json
import os
from pathlib import Path
import time
import uuid

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np
import pymysql


def run(rows, dimensions, queries, repetitions):
    rng = np.random.default_rng(20261205)
    centers = rng.normal(size=(128, dimensions)).astype(np.float32)
    centers /= np.linalg.norm(centers, axis=1, keepdims=True)
    vectors = centers[np.arange(rows) % len(centers)] + rng.normal(
        scale=0.05, size=(rows, dimensions)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    query_vectors = vectors[rng.choice(rows, queries, replace=False)].copy()
    query_vectors += rng.normal(scale=0.01, size=query_vectors.shape).astype(np.float32)
    query_vectors /= np.linalg.norm(query_vectors, axis=1, keepdims=True)
    # Float64 reference reduces ambiguity around the nearest-neighbor boundary.
    reference = vectors.astype(np.float64)
    reference /= np.linalg.norm(reference, axis=1, keepdims=True)
    dsn = json.loads(os.environ.get("MULTIMODAL_TEST_DSN", "{}"))
    dsn.setdefault("host", "127.0.0.1")
    dsn.setdefault("port", 2881)
    dsn.setdefault("user", "root")
    dsn.update(autocommit=True, charset="utf8mb4", read_timeout=300)
    database = "vector_probe_" + uuid.uuid4().hex
    result = dict(rows=rows, dimensions=dimensions, queries=queries,
                  repetitions=repetitions, seed=20261205, measurements={})
    with pymysql.connect(**dsn) as conn, conn.cursor() as cur:
        cur.execute("SET ob_query_timeout=300000000")
        cur.execute(f"CREATE DATABASE `{database}`")
        try:
            cur.execute(f"USE `{database}`")
            cur.execute(f"CREATE TABLE docs(id INT PRIMARY KEY,tags JSON,v VECTOR({dimensions}))")
            start = time.perf_counter()
            for first in range(0, rows, 128):
                batch = []
                for i in range(first, min(first + 128, rows)):
                    tags = [f"mod{mod}" for mod in (10, 100, 1000) if i % mod == 0]
                    batch.append((i, json.dumps(tags), json.dumps(vectors[i].tolist())))
                cur.executemany("INSERT INTO docs VALUES (%s,%s,%s)", batch)
            result["insert_seconds"] = time.perf_counter() - start
            start = time.perf_counter()
            cur.execute("CREATE VECTOR INDEX idx_v ON docs(v) WITH("
                        "distance=cosine,type=hnsw,lib=vsag,m=16,"
                        "ef_construction=200,ef_search=200)")
            result["index_seconds"] = time.perf_counter() - start
            # DDL completion can precede asynchronous index visibility. Keep
            # readiness separate from timed queries and never treat empty ANN
            # results as a successful correctness check.
            ready_start = time.perf_counter()
            ready_query = "SELECT id FROM docs ORDER BY cosine_distance(v,%s) APPROXIMATE LIMIT 10"
            while True:
                cur.execute(ready_query, (json.dumps(query_vectors[0].tolist()),))
                ready_rows = cur.fetchall()
                if len(ready_rows) == 10:
                    break
                if time.perf_counter() - ready_start > 30:
                    raise AssertionError(("ANN index not ready", ready_rows))
                time.sleep(0.2)
            result["index_ready_seconds"] = time.perf_counter() - ready_start
            ids = np.arange(rows)
            for mod in (1, 10, 100, 1000):
                predicate = "1=1" if mod == 1 else f"JSON_CONTAINS(tags,'\"mod{mod}\"')"
                prefix = f"SELECT id FROM docs WHERE {predicate} ORDER BY cosine_distance(v,%s)"
                sql = prefix + " APPROXIMATE LIMIT 10"
                cur.execute("EXPLAIN " + sql, (json.dumps(query_vectors[0].tolist()),))
                plan = [list(row) for row in cur.fetchall()]
                plan_times = []
                for _ in range(21):
                    start = time.perf_counter()
                    cur.execute("EXPLAIN " + sql, (json.dumps(query_vectors[0].tolist()),))
                    cur.fetchall()
                    plan_times.append((time.perf_counter() - start) * 1000)
                eligible = ids[ids % mod == 0]
                recalls, milliseconds, exact_checked = [], [], 0
                for index, vector in enumerate(query_vectors):
                    encoded = json.dumps(vector.tolist())
                    normalized = vector.astype(np.float64)
                    normalized /= np.linalg.norm(normalized)
                    distances = 1 - reference[eligible] @ normalized
                    expected = eligible[np.lexsort((eligible, distances))[:10]].tolist()
                    if index < 3:
                        cur.execute(prefix + ",id LIMIT 10", (encoded,))
                        exact = [int(row[0]) for row in cur.fetchall()]
                        assert exact == expected, ("exact SQL/reference mismatch", mod, exact, expected)
                        exact_checked += 1
                    for repeat in range(repetitions + 1):
                        start = time.perf_counter()
                        cur.execute(sql, (encoded,))
                        actual = [int(row[0]) for row in cur.fetchall()]
                        elapsed = (time.perf_counter() - start) * 1000
                        assert len(actual) == len(set(actual)), ("duplicate results", mod)
                        assert all(doc_id % mod == 0 for doc_id in actual), ("filter violation", mod)
                        assert len(actual) == len(expected), ("missing ANN results", mod, actual)
                        recall = len(set(actual) & set(expected)) / len(expected)
                        assert recall >= 0.95, ("insufficient ANN recall", mod, index, recall)
                        if repeat:
                            milliseconds.append(elapsed)
                            recalls.append(recall)
                result["measurements"][f"selectivity_1_in_{mod}"] = dict(
                    count=len(eligible), mean_recall=float(np.mean(recalls)),
                    minimum_recall=min(recalls), median_ms=float(np.median(milliseconds)),
                    p99_ms=float(np.percentile(milliseconds, 99)),
                    plan_median_ms=float(np.median(plan_times)),
                    exact_reference_checks=exact_checked, plan=plan, milliseconds=milliseconds)
            result["correctness_passed"] = True
        finally:
            cur.execute(f"DROP DATABASE `{database}`")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--dimensions", type=int, default=384)
    parser.add_argument("--queries", type=int, default=32)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.rows < 1000 or not 1 <= args.dimensions <= 4096 or not 1 <= args.queries <= args.rows or args.repetitions < 1:
        parser.error("invalid dataset or repetition size")
    output = run(args.rows, args.dimensions, args.queries, args.repetitions)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in output.items() if key != "measurements"}, ensure_ascii=False))
    for name, measurement in output["measurements"].items():
        print(name, json.dumps({k: v for k, v in measurement.items() if k not in ("milliseconds", "plan")}))
