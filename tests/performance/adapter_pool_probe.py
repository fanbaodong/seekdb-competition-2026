#!/usr/bin/env python3
"""Exercise connection leases against a real seekdb, outside timed benchmarks."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import uuid

import pymysql

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'multimodal_search'))
from database_adapter import AdapterError, ConnectionPool, DatabaseAdapter


def run():
    dsn = json.loads(os.environ.get('MULTIMODAL_TEST_DSN', '{}'))
    dsn.setdefault('host', '127.0.0.1')
    dsn.setdefault('port', 2881)
    dsn.setdefault('user', 'root')
    dsn.update(autocommit=True, charset='utf8mb4')
    database = 'pool_probe_' + uuid.uuid4().hex[:20]
    checks = []
    with tempfile.TemporaryDirectory(prefix='adapter-pool-probe-') as directory:
        config = json.loads((HERE/'multimodal_search/config/database.local.json').read_text())
        config.update(database=database, dataset=str(HERE/'multimodal_search/data'), evidence=directory)
        previous = os.environ.get(config['dsn_env'])
        os.environ[config['dsn_env']] = json.dumps(dsn)
        try:
            adapter = DatabaseAdapter(config, diagnostics_only=True)
        finally:
            if previous is None:
                os.environ.pop(config['dsn_env'])
            else:
                os.environ[config['dsn_env']] = previous
        adapter.connections = ConnectionPool(adapter.new_connection, capacity=4, timeout=.25)
        sql = adapter.sql

        def value(conn, statement):
            return next(iter(sql(conn, statement)[0].values()))

        with pymysql.connect(**dsn) as control, control.cursor() as cur:
            cur.execute(f'CREATE DATABASE `{database}`')
            try:
                cur.execute(f'CREATE TABLE `{database}`.leases(id INT PRIMARY KEY,v INT)')
                cur.execute(f'INSERT INTO `{database}`.leases VALUES(1,0)')
                with adapter.connection() as conn:
                    first_id = value(conn, 'SELECT CONNECTION_ID()')
                    sql(conn, 'START TRANSACTION')
                    sql(conn, 'UPDATE leases SET v=1 WHERE id=1')
                with adapter.connection() as conn:
                    assert value(conn, 'SELECT CONNECTION_ID()') == first_id
                    assert value(conn, 'SELECT v FROM leases') == 0
                checks.append('reuse_rolls_back_uncommitted_changes')

                try:
                    with adapter.connection() as conn:
                        sql(conn, 'START TRANSACTION')
                        sql(conn, 'UPDATE leases SET v=9 WHERE id=1')
                        raise RuntimeError('intentional caller failure')
                except RuntimeError:
                    pass
                with adapter.connection() as conn:
                    assert value(conn, 'SELECT CONNECTION_ID()') != first_id
                    assert value(conn, 'SELECT v FROM leases') == 0
                checks.append('exception_discards_connection_and_transaction')

                with adapter.connection() as reader:
                    sql(reader, 'START TRANSACTION WITH CONSISTENT SNAPSHOT')
                    assert value(reader, 'SELECT v FROM leases') == 0
                    with adapter.connection() as writer:
                        assert value(reader, 'SELECT CONNECTION_ID()') != value(writer, 'SELECT CONNECTION_ID()')
                        sql(writer, 'UPDATE leases SET v=2 WHERE id=1')
                    assert value(reader, 'SELECT v FROM leases') == 0
                with adapter.connection() as conn:
                    assert value(conn, 'SELECT v FROM leases') == 2
                checks.append('independent_repeatable_read_and_new_snapshot')

                leases = [adapter.connection() for _ in range(4)]
                connections = [lease.__enter__() for lease in leases]
                try:
                    began = time.monotonic()
                    try:
                        with adapter.connection():
                            raise AssertionError('capacity exceeded')
                    except AdapterError as exc:
                        assert exc.status == 503 and time.monotonic() - began >= .2
                    checks.append('bounded_capacity_and_timeout')

                    def borrower():
                        with adapter.connection() as borrowed:
                            return value(borrowed, 'SELECT 1')

                    with ThreadPoolExecutor(max_workers=1) as executor:
                        waiting = executor.submit(borrower)
                        time.sleep(.05)
                        assert not waiting.done()
                        leases.pop().__exit__(None, None, None)
                        assert waiting.result(timeout=3) == 1
                    checks.append('waiting_borrower_resumes_after_release')
                finally:
                    for lease in leases:
                        lease.__exit__(None, None, None)

                with adapter.connection() as conn:
                    retired = value(conn, 'SELECT CONNECTION_ID()')
                    adapter.connections.clear()
                    assert value(conn, 'SELECT 1') == 1
                    with adapter.connection() as newer:
                        assert value(newer, 'SELECT CONNECTION_ID()') != retired
                with adapter.connection() as conn:
                    assert value(conn, 'SELECT CONNECTION_ID()') != retired
                    killed = value(conn, 'SELECT CONNECTION_ID()')
                cur.execute('KILL CONNECTION %s', (killed,))
                with adapter.connection() as conn:
                    assert value(conn, 'SELECT CONNECTION_ID()') != killed
                checks.extend(['invalidation_retires_active_and_idle_connections',
                               'dead_idle_connection_replaced_before_lease'])

                with adapter.connection() as conn:
                    original = value(conn, 'SELECT @@enable_file_sql')
                with adapter.connection(reuse=False) as private:
                    sql(private, 'SET SESSION enable_file_sql=ON')
                    private_id = value(private, 'SELECT CONNECTION_ID()')
                with adapter.connection() as conn:
                    assert value(conn, 'SELECT @@enable_file_sql') == original
                    assert value(conn, 'SELECT CONNECTION_ID()') != private_id
                checks.append('private_file_sql_session_does_not_leak')

                active, lock = set(), threading.Lock()
                # Distinct keys isolate lease ownership from expected RR write
                # conflicts when concurrent transactions update the same row.
                cur.executemany(f'INSERT INTO `{database}`.leases VALUES(%s,0)',
                                [(worker + 2,) for worker in range(8)])

                def increment(worker):
                    for _ in range(10):
                        with adapter.connection() as conn:
                            connection_id = value(conn, 'SELECT CONNECTION_ID()')
                            with lock:
                                assert connection_id not in active
                                active.add(connection_id)
                            try:
                                sql(conn, 'START TRANSACTION')
                                sql(conn, 'UPDATE leases SET v=v+1 WHERE id=%s', (worker + 2,))
                                conn.commit()
                            finally:
                                with lock:
                                    active.remove(connection_id)

                with ThreadPoolExecutor(max_workers=8) as executor:
                    list(executor.map(increment, range(8)))
                with adapter.connection() as conn:
                    assert value(conn, 'SELECT SUM(v) FROM leases') == 82
                checks.append('concurrent_leases_are_exclusive_and_commits_preserved')
                adapter.connections.clear(close=True)
                try:
                    with adapter.connection():
                        raise AssertionError('closed pool accepted a lease')
                except AdapterError as exc:
                    assert exc.status == 503
                checks.append('closed_pool_rejects_new_leases')
            finally:
                adapter.connections.clear(close=True)
                adapter.lockfile.close()
                cur.execute(f'DROP DATABASE `{database}`')
    return dict(passed=True, checks=checks)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = run()
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
