"""Real POSIX-pipe crash checks of the exact exported production executable.

The Agent implements the participant's plan with explicit observation limits.
The independent decoder uses struct/bytes and the documented on-disk fields,
never production recovery code. No runtime source is patched or injected.
"""
import hashlib
import json
import os
import random
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONTEXT = json.loads((ROOT / 'binary-context.json').read_bytes())
RUN = Path(tempfile.mkdtemp(prefix='mvdb-commit-lab-'))
EXE = RUN / 'minivectordb'
shutil.copyfile(ROOT / 'minivectordb-linux', EXE)
EXE.chmod(0o755)
assert hashlib.sha256(EXE.read_bytes()).hexdigest() == CONTEXT['binary_sha256']


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def fnv_payload(raw):
    # This file format uses this exact seed (not the usual FNV-1a offset basis).
    value = 1469598103934665603
    for byte in raw:
        value = ((value ^ byte) * 1099511628211) & ((1 << 64) - 1)
    return value


def decode_file(path):
    data = path.read_bytes()
    assert data[:8] == b'MVDB0001'
    pos, committed_end, frames, markers = 8, 8, 0, 0
    schemas, rows, pending = {}, {}, []
    stop_reason = None
    while pos < len(data):
        if len(data) - pos < 16:
            stop_reason = 'partial_frame_header'
            break
        magic, length, checksum = struct.unpack_from('<IIQ', data, pos)
        if magic != 0x3146524d or length == 0 or pos + 16 + length > len(data):
            stop_reason = 'invalid_or_partial_frame_length'
            break
        payload = data[pos + 16:pos + 16 + length]
        if fnv_payload(payload) != checksum:
            stop_reason = 'payload_hash_mismatch'
            break
        kind, cursor = payload[0], 1
        def u32():
            nonlocal cursor
            value = struct.unpack_from('<I', payload, cursor)[0]
            cursor += 4
            return value
        def text():
            nonlocal cursor
            size = u32()
            value = payload[cursor:cursor + size].decode('utf-8')
            cursor += size
            assert cursor <= len(payload)
            return value
        if kind == 4:
            assert length == 1
            for event in pending:
                if event[0] == 'schema':
                    schemas[event[1]] = event[2]
                elif event[0] == 'row':
                    rows[event[1]][event[2][0]] = event[2]
            pending.clear()
            committed_end = pos + 16 + length
            markers += 1
        else:
            table = text()
            if kind == 1:
                columns = []
                count = u32()
                for _ in range(count):
                    name = text()
                    typ, width, primary = u32(), u32(), u32()
                    columns.append((name, typ, width, primary))
                pending.append(('schema', table, columns))
                rows.setdefault(table, {})
            elif kind == 2:
                values = []
                for name, typ, width, primary in schemas[table]:
                    if typ == 0:
                        values.append(struct.unpack_from('<q', payload, cursor)[0])
                        cursor += 8
                    elif typ == 1:
                        values.append(text())
                    elif typ == 2:
                        size = 4 * width
                        values.append(payload[cursor:cursor + size].hex())
                        cursor += size
                    else:
                        raise AssertionError('Unsupported schema type in test data')
                pending.append(('row', table, tuple(values)))
            else:
                raise AssertionError('Unexpected record type in INSERT-only experiment')
            assert cursor == len(payload), (kind, cursor, len(payload))
        frames += 1
        pos += 16 + length
    return rows.get('t', {}), {
        'file_bytes': len(data), 'file_sha256': sha(data), 'valid_frames': frames,
        'commit_markers': markers, 'committed_prefix_bytes': committed_end,
        'uncommitted_complete_row_frames': sum(event[0] == 'row' for event in pending),
        'bytes_after_last_commit': len(data) - committed_end,
        'stop_reason': stop_reason,
    }


def vector(i, dim):
    return [i / 8.0, -(i + 1) / 16.0, float(i % 3 - 1), -0.0] + [float((j % 9) - 4) / 16.0 for j in range(4, dim)]


def row(i, dim):
    return (i, 'row-%d-数据库' % i, struct.pack('<%df' % dim, *vector(i, dim)).hex())


def insert_sql(ids, dim):
    entries = []
    for i in ids:
        literal = json.dumps(vector(i, dim), separators=(',', ':'))
        entries.append("(%d,'row-%d-数据库','%s')" % (i, i, literal))
    return 'INSERT INTO t VALUES ' + ','.join(entries) + ';'


class Client:
    seq = 0
    def __init__(self, data, label):
        Client.seq += 1
        self.data = data
        self.label = label + '-%03d' % Client.seq
        self.data.mkdir(parents=True, exist_ok=True)
        self.wire = (RUN / (self.label + '-wire.jsonl')).open('w', encoding='utf-8')
        self.err = (RUN / (self.label + '-stderr.txt')).open('wb')
        self.proc = subprocess.Popen([str(EXE), '--data', str(data)], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self.err, bufsize=0)
        self.buffer = b''
        self.request_id = 0
        self.wire.write(json.dumps({'kind': 'start', 'pid': self.proc.pid, 'data': str(data), 'time_ns': time.monotonic_ns()}) + '\n')
        assert self.read() == {'type': 'ready'}
    def read(self):
        deadline = time.monotonic() + 30
        while b'\n' not in self.buffer:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([self.proc.stdout], [], [], max(0, left))[0]:
                raise TimeoutError('response timeout: ' + self.label)
            raw = os.read(self.proc.stdout.fileno(), 65536)
            if not raw:
                raise RuntimeError('unexpected EOF: ' + self.label)
            self.buffer += raw
        line, self.buffer = self.buffer.split(b'\n', 1)
        self.wire.write(json.dumps({'kind': 'received', 'time_ns': time.monotonic_ns(), 'raw': line.decode('utf-8')}, ensure_ascii=False) + '\n')
        self.wire.flush()
        return json.loads(line)
    def send(self, sql):
        self.request_id += 1
        obj = {'id': self.request_id, 'op': 'execute', 'sql': sql, 'search_mode': 'exact'}
        raw = (json.dumps(obj, ensure_ascii=False) + '\n').encode('utf-8')
        self.wire.write(json.dumps({'kind': 'sent', 'time_ns': time.monotonic_ns(), 'request': obj}, ensure_ascii=False) + '\n')
        self.wire.flush()
        pending = memoryview(raw)
        while pending:
            written = os.write(self.proc.stdin.fileno(), pending)
            pending = pending[written:]
        return self.request_id
    def sql(self, text, success=True):
        wanted = self.send(text)
        answer = self.read()
        assert answer['id'] == wanted
        assert isinstance(answer['ok'], bool)
        if success:
            assert answer['ok'], answer
        return answer
    def kill(self):
        os.kill(self.proc.pid, signal.SIGKILL)
        status = self.proc.wait(timeout=10)
        assert status == -signal.SIGKILL
        unread = self.buffer + self.proc.stdout.read()
        self.wire.write(json.dumps({'kind': 'SIGKILL', 'exit_status': status,
                                   'postmortem_unread_stdout': unread.decode('utf-8', errors='replace'),
                                   'note': 'Collected only after kill; never treated as an acknowledgement received before kill.'}) + '\n')
        self.close_files()
        return {'exit_status': status, 'unread_stdout_bytes_after_kill': len(unread),
                'unread_stdout_sha256': sha(unread), 'unread_stdout_excerpt': unread[:200].decode('utf-8', errors='replace')}
    def shutdown(self):
        self.request_id += 1
        raw = (json.dumps({'id': self.request_id, 'op': 'shutdown'}) + '\n').encode()
        os.write(self.proc.stdin.fileno(), raw)
        assert self.read() == {'id': self.request_id, 'ok': True}
        self.proc.stdin.close()
        assert self.proc.wait(timeout=10) == 0
        self.close_files()
    def close_files(self):
        for file in (self.proc.stdin, self.proc.stdout, self.wire, self.err):
            if not file.closed:
                file.close()


def setup(label, dim):
    data = RUN / label
    db = Client(data, label)
    db.sql('CREATE TABLE t (id BIGINT PRIMARY KEY, text VARCHAR(64), v VECTOR(%d));' % dim)
    db.sql(insert_sql([0], dim))
    return data, db


def sql_rows(db, dim):
    response = db.sql('SELECT id,text,v FROM t ORDER BY id;')
    assert response['columns'] == ['id', 'text', 'v']
    result = {}
    for key, text, values in response['rows']:
        assert key not in result and len(values) == dim
        result[key] = (key, text, struct.pack('<%df' % dim, *values).hex())
    return result


def summary_rows(rows):
    return {'count_including_confirmed_sentinel': len(rows),
            'canonical_content_sha256': sha(json.dumps([rows[k] for k in sorted(rows)], ensure_ascii=False, separators=(',', ':')).encode('utf-8'))}


def recover_and_check(data, n, dim, allowed, label, retry=True):
    committed, frames_before = decode_file(data / 'records.mvdb')
    shutil.copyfile(data / 'records.mvdb', RUN / (label + '-before-recovery.mvdb'))
    db = Client(data, label + '-reopen')
    actual = sql_rows(db, dim)
    count = len(actual) - 1
    assert count in allowed, (label, count, allowed)
    expected = {i: row(i, dim) for i in ([0] if count == 0 else range(n + 1))}
    assert actual == expected, 'SQL differs from generated input oracle'
    assert committed == expected, 'Independent committed-frame view differs from input oracle'
    decoded_after, frames_after = decode_file(data / 'records.mvdb')
    assert decoded_after == actual and frames_after['bytes_after_last_commit'] == 0
    # Kill after a completed recovery/read, then reopen. This is NOT a kill
    # during recovery, and the report deliberately states this limitation.
    db.kill()
    repeated = Client(data, label + '-repeat')
    assert sql_rows(repeated, dim) == actual
    result = {'batch_rows_after_recovery': count, 'all_fields_and_float32_bits_match_input': True,
              'independent_frame_view_equals_sql': True, 'before_recovery': frames_before,
              'after_recovery': frames_after, 'reopen_after_completed_recovery_stable': True,
              **summary_rows(actual)}
    if retry:
        response = repeated.sql(insert_sql(range(1, n + 1), dim), success=False)
        if count:
            assert response['ok'] is False and response['error']['code'] == 'DUPLICATE_KEY'
        else:
            assert response['ok'] is True and response['affected_rows'] == n
        after_retry = sql_rows(repeated, dim)
        assert after_retry == {i: row(i, dim) for i in range(n + 1)}
        result['retry_response'] = response
        result['retry_final_rows_and_content_correct'] = True
    repeated.shutdown()
    return result


def commit_case(label, mode, delay):
    n, dim = 64, 4
    data, db = setup(label, dim)
    db.sql('BEGIN;')
    db.sql(insert_sql(range(1, 33), dim))
    db.sql(insert_sql(range(33, 65), dim))
    if mode == 'acknowledged':
        acknowledgement = db.sql('COMMIT;')
    elif mode == 'unread':
        assert not db.buffer
        db.send('COMMIT;')
        if delay:
            time.sleep(delay)
        acknowledgement = None
    else:
        acknowledgement = None
    killed = db.kill()
    allowed = [64] if mode == 'acknowledged' else [0] if mode == 'no_request' else [0, 64]
    return {'id': label, 'mode': mode, 'n': n, 'dimensions': dim,
            'explicit_transaction_successful_insert_statements': 2,
            'requested_sleep_before_kill_seconds': delay,
            'ack_read_before_kill': acknowledgement,
            'kill': killed, **recover_and_check(data, n, dim, allowed, label)}


def large_insert_case(label, explicit, post_growth_delay):
    n, dim = 5000, 128
    data, db = setup(label, dim)
    if explicit:
        db.sql('BEGIN;')
    size_before = (data / 'records.mvdb').stat().st_size
    db.send(insert_sql(range(1, n + 1), dim))
    deadline = time.monotonic() + 5
    while (data / 'records.mvdb').stat().st_size <= size_before and time.monotonic() < deadline:
        time.sleep(0.0001)
    growth_observed = (data / 'records.mvdb').stat().st_size > size_before
    if post_growth_delay:
        time.sleep(post_growth_delay)
    killed = db.kill()
    allowed = [0] if explicit else [0, n]
    return {'id': label, 'n': n, 'dimensions': dim, 'explicit_transaction_no_commit_request': explicit,
            'log_growth_observed_before_kill': growth_observed,
            'post_growth_sleep_seconds': post_growth_delay, 'kill': killed,
            'timing_limit': 'Log growth is observed externally; no claim that the exact middle SQL instruction was targeted. File frame counts show how much had reached the log.',
            **recover_and_check(data, n, dim, allowed, label, retry=False)}


def main():
    output = ROOT / 'crash-check-result.json'
    assert not output.exists()
    plan = (ROOT / 'participant-plan-before-test.json').read_bytes()
    assert sha(plan) == CONTEXT['participant_plan_sha256']
    report = {'kind': 'participant_plan_crash_verification', 'started_at_utc': datetime.now(timezone.utc).isoformat(),
              'binary_context': CONTEXT, 'script_sha256': sha(Path(__file__).read_bytes()),
              'retained_artifact_directory': str(RUN), 'cases': [], 'passed': False,
              'authorship': 'Participant proposed acknowledgement split, random kills, field checks, retries and file cross-checks. Agent chose N=64/dim4 for commit windows, two INSERTs per transaction, 30 seeded delays, and separate 5000-row/dim128 INSERT cases; Agent implemented and ran the harness/decoder.',
              'limits': ['No blocked-COMMIT-response claim: one response may fit in the pipe; unread bytes are collected only after killing.',
                         'No guarantee that a sampled kill occurs during fdatasync or SQL parsing/application; observed file frames and results are recorded.',
                         'Repeated reopening is tested after completed recovery, not an authenticated interruption during recovery.',
                         'Independent decoder is a separate Python implementation of this source-defined file format, not an official baseline; expected row values come from generated inputs, not database success responses.',
                         'Native WSL execution of the exported production binary; not Docker/cgroup performance measurements, disk-power-loss tests, or official scoring.']}
    try:
        rng = random.Random(20261111)
        delays = [0.0, 0.000001, 0.00001] + [10 ** rng.uniform(-5, -2.3) for _ in range(27)]
        for i, delay in enumerate(delays):
            case = commit_case('unread-%02d' % i, 'unread', delay)
            report['cases'].append(case)
            print(json.dumps({'case': case['id'], 'batch_rows': case['batch_rows_after_recovery'],
                              'unread_pipe_bytes': case['kill']['unread_stdout_bytes_after_kill']}) , flush=True)
        for mode in ('acknowledged', 'no_request'):
            case = commit_case(mode, mode, 0)
            report['cases'].append(case)
            print(json.dumps({'case': mode, 'batch_rows': case['batch_rows_after_recovery']}), flush=True)
        for label, explicit, delay in [('large-explicit', True, 0), ('large-autocommit-early', False, 0), ('large-autocommit-later', False, 0.05)]:
            case = large_insert_case(label, explicit, delay)
            report['cases'].append(case)
            print(json.dumps({'case': label, 'batch_rows': case['batch_rows_after_recovery'],
                              'pending_frames_before_recovery': case['before_recovery']['uncommitted_complete_row_frames']}), flush=True)
        report['passed'] = True
        report['summary'] = {
            'unread_commit_trials': 30,
            'unread_commit_row_count_set': sorted({c['batch_rows_after_recovery'] for c in report['cases'] if c.get('mode') == 'unread'}),
            'cases': len(report['cases']),
            'all_confirmed_sentinel_rows_retained': True,
            'all_observed_content_and_float32_bits_correct': True,
            'all_independent_committed_frame_views_match_sql': True,
            'interrupted_recovery_claimed': False,
        }
    except Exception as exc:
        report['error'] = repr(exc)
        raise
    finally:
        report['ended_at_utc'] = datetime.now(timezone.utc).isoformat()
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report['summary']), flush=True)


if __name__ == '__main__':
    main()
