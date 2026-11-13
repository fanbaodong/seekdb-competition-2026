"""Local alternating JSONL benchmark with an independent float64 full-sort oracle.

Requires NumPy in the external test driver only; no runtime database dependency.
The cgroup snapshots include file cache. The reader is in a separate cgroup. Device
io.stat is local diagnostic I/O, not the competition's dedicated-device B value.
This script never computes or predicts an official E or ranking score.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import re
import statistics
import subprocess
import tempfile
import time
import uuid

import numpy as np


def encode(value):
    return (json.dumps(value, separators=(",", ":")) + "\n").encode()


class Database:
    def __init__(self, executable, docker):
        self.docker = docker
        self.image = executable
        self.name = "mvdb-perf-" + uuid.uuid4().hex
        self.directory = tempfile.mkdtemp(prefix="mvdb-protocol-perf-")
        if docker:
            self.volume = self.name + "-data"
            subprocess.run(["docker", "volume", "create", self.volume], check=True, stdout=subprocess.DEVNULL)
            self.command = ["docker", "run", "--rm", "-i", "--name", self.name, "--network", "none", "--read-only",
                            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--cpus", "2", "--memory", "512m",
                            "--memory-swap", "512m", "--pids-limit", "128", "--mount", "type=volume,src="+self.volume+",dst=/data", executable]
        else:
            self.command = [executable, "--data", self.directory]
        self.start()

    def start(self):
        stamp = time.perf_counter()
        self.stderr = open(Path(self.directory) / ("stderr-"+uuid.uuid4().hex+".txt"), "wb")
        self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr)
        assert self.receive() == {"type": "ready"}
        self.last_startup_seconds = time.perf_counter()-stamp

    def receive(self):
        assert select.select([self.process.stdout], [], [], 120)[0], "response timeout"
        raw = self.process.stdout.readline()
        assert raw, "unexpected EOF"
        return json.loads(raw)

    def request(self, wire):
        self.process.stdin.write(wire)
        self.process.stdin.flush()
        response = self.receive()
        assert response.get("ok"), response
        return response

    def sql(self, text):
        return self.request(encode({"id": 1, "op": "execute", "sql": text}))

    def metrics(self):
        if not self.docker:
            return {"scope": "native run; no cgroup M/B measurement"}
        identity = subprocess.check_output(["docker", "inspect", "--format", "{{.Id}}", self.name], text=True).strip()
        assert re.fullmatch("[0-9a-f]{64}", identity)
        directory = "/sys/fs/cgroup/docker/" + identity + "/"
        command = ["docker", "run", "--rm", "--network", "none", "--read-only", "--cap-drop=ALL",
                   "--security-opt=no-new-privileges", "--cgroupns", "host", "--entrypoint", "cat", self.image]
        command += [directory + name for name in ("memory.peak", "memory.current", "memory.events", "io.stat")]
        lines = subprocess.check_output(command, text=True).splitlines()
        start = next((i for i, line in enumerate(lines[2:], 2) if re.match(r"\d+:\d+ ", line)), len(lines))
        return {"memory_peak_bytes": int(lines[0]), "memory_current_bytes": int(lines[1]),
                "memory_events": "\n".join(lines[2:start]), "io_stat": "\n".join(lines[start:]),
                "observer_scope": "Separate helper cgroup; no observer process inside measured database"}

    def close_process(self):
        self.request(encode({"id": "shutdown", "op": "shutdown"}))
        self.process.stdin.close()
        assert self.process.wait(timeout=20) == 0
        self.stderr.close()

    def dispose(self):
        if self.process.poll() is None:
            if self.docker:
                subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)
            else:
                self.process.kill()
            self.process.wait(timeout=20)
        if self.docker:
            subprocess.run(["docker", "volume", "rm", self.volume], check=True, stdout=subprocess.DEVNULL)


def workload(seed, n, nq):
    rng = np.random.default_rng(seed)
    vectors = rng.random((n, 128), dtype=np.float32)
    queries = rng.random((nq, 128), dtype=np.float32)
    def literal(v):
        return "'[" + ",".join(format(float(x), ".9g") for x in v) + "]'"
    insert_batches = []
    for begin in range(0, n, 100):
        sql = "INSERT INTO t VALUES " + ",".join("(%d,%d,'row%d',%s)" % (i, i % 10, i, literal(vectors[i])) for i in range(begin, min(n, begin+100))) + ";"
        insert_batches.append(encode({"id": begin, "op": "execute", "sql": sql}))
    requests, truth = [], []
    source = vectors.astype(np.float64)
    ids = np.arange(n, dtype=np.int64)
    for i, query in enumerate(queries):
        group = (i//2)%10 if i%2 else -1
        vector = literal(query)
        sql = "SELECT id,L2_DISTANCE(v,"+vector+") AS d FROM t"
        if group >= 0:
            sql += " WHERE bucket="+str(group)
        sql += " ORDER BY d LIMIT 10;"
        requests.append((group, encode({"id": i, "op": "execute", "sql": sql, "search_mode": "exact"})))
        selected = ids if group < 0 else ids[ids%10 == group]
        delta = source[selected] - query.astype(np.float64)
        distances = np.sum(delta*delta, axis=1, dtype=np.float64)
        order = np.lexsort((selected, distances))[:10]
        truth.append((selected[order], np.sqrt(distances[order])))
    return vectors, insert_batches, requests, truth


def run_version(label, executable, docker, seed, prepared):
    vectors, inserts, queries, truth = prepared
    database = Database(executable, docker)
    empty_startup = database.last_startup_seconds
    try:
        database.sql("CREATE TABLE t (id BIGINT PRIMARY KEY,bucket BIGINT,label VARCHAR(32),v VECTOR(128));")
        begin, commit = [encode({"id": 0, "op": "execute", "sql": sql}) for sql in ("BEGIN;", "COMMIT;")]
        start = time.perf_counter()
        for insert in inserts:
            database.request(begin)
            result = database.request(insert)
            assert 0 < result["affected_rows"] <= 100
            database.request(commit)
        write_seconds = time.perf_counter()-start
        write_metrics = database.metrics()
        database.sql("CREATE VECTOR INDEX t_v ON t(v);")
        stamp=time.perf_counter()
        database.request(queries[0][1])
        first_query_seconds=time.perf_counter()-stamp
        for _, wire in queries[:20]:
            database.request(wire)
        stamp=time.perf_counter()
        database.request(queries[0][1])
        warmed_query_seconds=time.perf_counter()-stamp
        timings = [[], []]
        answers = []
        start = time.perf_counter()
        for group, wire in queries:
            stamp = time.perf_counter()
            result = database.request(wire)
            timings[group >= 0].append(time.perf_counter()-stamp)
            answers.append(result["rows"])
        query_seconds = time.perf_counter()-start
        query_metrics = database.metrics()
        for rows, (expected_ids, expected_distances) in zip(answers, truth):
            assert [row[0] for row in rows] == expected_ids.tolist(), "TopK differs from independent full-sort truth"
            assert np.allclose([row[1] for row in rows], expected_distances, rtol=1e-10, atol=1e-10), "distance mismatch"
        database.close_process()
        database.start()
        restart_ready_seconds=database.last_startup_seconds
        stamp=time.perf_counter()
        after_restart=database.request(queries[0][1])
        first_after_restart_seconds=time.perf_counter()-stamp
        assert [row[0] for row in after_restart["rows"]]==truth[0][0].tolist()
        # Durability and exact stored float32 values, outside all timed regions.
        checked = 0
        for first in range(0, len(vectors), 100):
            result = database.sql("SELECT * FROM t WHERE id>="+str(first)+" AND id<"+str(first+100)+" ORDER BY id;")
            rows = result["rows"]
            assert len(rows) == min(100, len(vectors)-first)
            for i, row in enumerate(rows, first):
                assert row[:3] == [i, i%10, "row"+str(i)]
                assert np.asarray(row[3], dtype=np.float32).tobytes() == vectors[i].tobytes()
                checked += 1
        database.close_process()
        return {"variant": label, "executable_or_image": executable, "seed": seed, "rows": len(vectors), "queries": len(queries),
                "write_seconds": write_seconds, "query_seconds": query_seconds,
                "startup_diagnostics": {"empty_startup_to_ready_seconds":empty_startup,"restart_to_ready_seconds":restart_ready_seconds,
                    "first_query_after_load_seconds":first_query_seconds,"same_query_after_warmup_seconds":warmed_query_seconds,
                    "first_query_after_restart_seconds":first_after_restart_seconds,
                    "scope":"Process/candidate-cache cold, not a forced cold OS page cache. Startup includes Docker/client overhead."},
                "query_group_seconds": {"unfiltered": sum(timings[0]), "filtered": sum(timings[1])},
                "query_latency_seconds": timings, "write_metrics": write_metrics, "query_metrics": query_metrics,
                "exact_topk_and_distances_verified": True, "recall_unfiltered": 1.0, "recall_filtered": 1.0,
                "durable_rows_bitwise_verified": checked,
                "answers_sha256": hashlib.sha256(encode(answers)).hexdigest()}
    finally:
        database.dispose()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--baseline", required=True)
    p.add_argument("--candidate", required=True)
    p.add_argument("--docker", action="store_true")
    p.add_argument("--output", required=True)
    p.add_argument("--seeds", default="6114,6115,6116")
    p.add_argument("--rows", type=int, default=10000)
    p.add_argument("--queries", type=int, default=1000)
    args = p.parse_args()
    output = Path(args.output)
    assert not output.exists()
    report = {"kind": "local_JSONL_not_official", "docker": args.docker,
              "limits": "Local independent workloads, not frozen official benchmark or scores. Physical device/cache conditions and driver overhead differ. Counter observer, correctness oracle and generator run outside database cgroup.",
              "numpy_version": np.__version__, "trials": [], "passed": False}
    try:
        for round_number, seed in enumerate(map(int, args.seeds.split(","))):
            prepared = workload(seed, args.rows, args.queries)
            order = [("baseline", args.baseline), ("candidate", args.candidate)]
            if round_number%2:
                order.reverse()
            for label, executable in order:
                result = run_version(label, executable, args.docker, seed, prepared)
                report["trials"].append(result)
                print(json.dumps({key: result[key] for key in ("variant", "seed", "write_seconds", "query_seconds", "query_group_seconds", "exact_topk_and_distances_verified")}), flush=True)
        report["median"] = {label: {metric: statistics.median(trial[metric] for trial in report["trials"] if trial["variant"] == label)
                                    for metric in ("write_seconds", "query_seconds")} for label in ("baseline", "candidate")}
        report["passed"] = True
    finally:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2)+"\n")
    print(json.dumps({"passed": True, "median": report["median"]}), flush=True)


if __name__ == "__main__":
    main()
