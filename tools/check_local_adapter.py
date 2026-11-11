"""Smoke the explicitly local adapter through actual container stdin/stdout."""
import argparse
import json
import subprocess
import time

p = argparse.ArgumentParser()
p.add_argument('--image', default='minivectordb:optimized')
a = p.parse_args()
volume = 'mvdb-local-adapter-' + str(time.time_ns())
command = ['docker', 'run', '--rm', '--network', 'none', '-i', '--cpus', '2',
           '--memory', '128m', '--memory-swap', '128m', '--mount',
           f'type=volume,source={volume},target=/data', '--entrypoint',
           'minivectordb-local', a.image, '--local-protocol']

def run(sql):
    process = subprocess.run(command, input=sql, text=True, encoding='utf-8',
                             capture_output=True, timeout=30, check=True)
    return [json.loads(line) for line in process.stdout.splitlines()]

rows = run("""CREATE TABLE t (id BIGINT PRIMARY KEY, text VARCHAR(10), v VECTOR(2));
INSERT INTO t VALUES (1,'中文','[1,0]'),(2,'x','[0,2]');
SELECT id,text FROM t ORDER BY id;
BEGIN;
UPDATE t SET text='pending' WHERE id=1;
SELECT text FROM t WHERE id=1;
ROLLBACK;
SELECT id FROM t ORDER BY L2_DISTANCE(v,'[0,0]') LIMIT 1;
SELECT missing FROM t;
SELECT id FROM t ORDER BY id DESC;
BEGIN;
DELETE FROM t WHERE id=1;
""")
assert len(rows) == 12
assert rows[2]['rows'] == [[1, '中文'], [2, 'x']]
assert rows[5]['rows'] == [['pending']]
assert rows[7]['rows'] == [[1]]
assert rows[8]['ok'] is False
assert rows[9]['rows'] == [[2], [1]]
assert run('SELECT id,text FROM t ORDER BY id;\n')[0]['rows'] == [[1, '中文'], [2, 'x']]
print('LOCAL_ADAPTER_PASS JSON framing, streaming, Unicode, errors, rollback, EOF recovery')
print('retained volume=' + volume)
