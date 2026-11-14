"""Same local spec workload and T/B/M rules, with one live observer per phase.

Only observer lifetime differs from tests/benchmark_spec.py: sync and cgroup
reads use docker exec in an already-running, separate-cgroup sleep container.
No official score is predicted. This script never changes repository sources.
"""
import argparse
import hashlib
import json
import math
import os
import re
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
sys.path.insert(0, str(REPO / 'tests'))
import numpy as np
from benchmark_protocol import Database, encode, workload
from benchmark_spec import aggregate, io_bytes, verify_rows


def docker(args, timeout):
    """Every control-plane operation is bounded and its status is checked."""
    return subprocess.run(['docker'] + args, check=True, capture_output=True,
                          text=True, timeout=timeout)


class BoundedDatabase(Database):
    """Original DB flags/protocol, with bounded volume setup and disposal."""
    def __init__(self, image, docker_timeout):
        self.docker = True
        self.image = image
        self.docker_timeout = docker_timeout
        self.name = 'mvdb-perf-' + uuid.uuid4().hex
        self.directory = tempfile.mkdtemp(prefix='mvdb-protocol-perf-')
        self.volume = self.name + '-data'
        self.process = None
        docker(['volume', 'create', self.volume], docker_timeout)
        self.command = [
            'docker', 'run', '--rm', '-i', '--name', self.name,
            '--network', 'none', '--read-only', '--cap-drop=ALL',
            '--security-opt=no-new-privileges', '--cpus', '2',
            '--memory', '512m', '--memory-swap', '512m', '--pids-limit', '128',
            '--mount', 'type=volume,src=' + self.volume + ',dst=/data', image,
        ]
        try:
            self.start()
        except BaseException:
            self.dispose()
            raise

    def dispose(self):
        errors = []
        if self.process is not None and self.process.poll() is None:
            try:
                docker(['rm', '-f', self.name], self.docker_timeout)
            except Exception as exc:
                errors.append(repr(exc))
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired as exc:
                # This is only the owned Docker CLI. The rm attempt above owns
                # database-container cleanup; never terminate unrelated daemons.
                self.process.kill()
                self.process.wait(timeout=10)
                errors.append(repr(exc))
        if getattr(self, 'stderr', None) is not None:
            self.stderr.close()
        try:
            docker(['volume', 'rm', self.volume], self.docker_timeout)
        except Exception as exc:
            errors.append(repr(exc))
        if errors:
            raise RuntimeError('database cleanup failed: ' + '; '.join(errors))


class Observer:
    def __init__(self, db, timeout):
        self.timeout = timeout
        self.name = db.name + '-observer'
        self.identity = None
        self.db_identity = docker(['inspect', '--format', '{{.Id}}', db.name], timeout).stdout.strip()
        assert re.fullmatch('[0-9a-f]{64}', self.db_identity), 'invalid database container ID'
        self.directory = '/sys/fs/cgroup/docker/' + self.db_identity + '/'
        try:
            result = docker([
                'run', '-d', '--name', self.name, '--network', 'none', '--read-only',
                '--cap-drop=ALL', '--security-opt=no-new-privileges',
                '--memory', '64m', '--memory-swap', '64m', '--pids-limit', '32',
                '--cgroupns', 'host', '--mount', 'type=volume,src=' + db.volume + ',dst=/data',
                '--entrypoint', 'sleep', db.image, '600',
            ], timeout)
            self.identity = result.stdout.strip()
            assert re.fullmatch('[0-9a-f]{64}', self.identity), 'invalid observer container ID'
            assert self.identity != self.db_identity
            self.cgroup = docker(['exec', self.name, 'cat', '/proc/self/cgroup'], timeout).stdout.strip()
            assert self.identity in self.cgroup and self.db_identity not in self.cgroup, 'observer must have its own cgroup'
        except BaseException:
            self.dispose()
            raise

    def sync(self):
        docker(['exec', self.name, 'sync', '-f', '/data/records.mvdb'], self.timeout)

    def metrics(self):
        # The four paths and split logic match Database.metrics exactly.
        paths = [self.directory + name for name in
                 ('memory.peak', 'memory.current', 'memory.events', 'io.stat')]
        lines = docker(['exec', self.name, 'cat'] + paths, self.timeout).stdout.splitlines()
        assert len(lines) >= 3, 'missing cgroup metric output'
        start = next((i for i, line in enumerate(lines[2:], 2)
                      if re.match(r'\d+:\d+ ', line)), len(lines))
        metrics = {
            'memory_peak_bytes': int(lines[0]), 'memory_current_bytes': int(lines[1]),
            'memory_events': '\n'.join(lines[2:start]), 'io_stat': '\n'.join(lines[start:]),
            'observer_scope': 'Persistent separate observer cgroup; no observer process inside measured database',
        }
        io_bytes(metrics)  # Missing/invalid counters and OOM must fail, never zero-fill.
        return metrics

    def dispose(self):
        docker(['rm', '-f', self.name], self.timeout)


@contextmanager
def deadline(seconds):
    """Bound an entire phase, including a blocked pipe or Docker startup."""
    def alarm(signum, frame):
        raise TimeoutError('whole phase exceeded ' + str(seconds) + ' seconds')
    previous = signal.signal(signal.SIGALRM, alarm)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def phase(image, seed, prepared, kind, docker_timeout, state):
    """Measurement and validation copied from benchmark_spec.phase."""
    vectors, inserts, queries, truth = prepared
    db = None
    observer = None
    cleanup_errors = []
    active_error = None
    try:
        state['stage'] = 'database_start'
        db = BoundedDatabase(image, docker_timeout)
        state.update(container=db.name, volume=db.volume)
        db.sql('CREATE TABLE t (id BIGINT PRIMARY KEY,bucket BIGINT,label VARCHAR(32),v VECTOR(128));')
        begin, commit = [encode({'id': 0, 'op': 'execute', 'sql': s}) for s in ('BEGIN;', 'COMMIT;')]
        state['stage'] = 'load'
        start = time.perf_counter()
        for insert in inserts:
            db.request(begin)
            assert 0 < db.request(insert)['affected_rows'] <= 100
            db.request(commit)
        load_seconds = time.perf_counter() - start
        answers = []
        if kind == 'query':
            state['stage'] = 'query_prepare'
            db.sql('CREATE VECTOR INDEX t_v ON t(v);')
            for _, wire in queries[:20]:
                db.request(wire)
            state['stage'] = 'query_timed'
            start = time.perf_counter()
            for _, wire in queries:
                answers.append(db.request(wire)['rows'])
            seconds = time.perf_counter() - start
        else:
            seconds = load_seconds
        assert math.isfinite(seconds) and seconds > 0
        # Match the original helper creation point: do not start the observer
        # until T ends, so shared system-page charging is not warmed in advance.
        state['stage'] = 'observer_start'
        observer = Observer(db, docker_timeout)
        state['observer'] = observer.name
        state['stage'] = 'observer_sync'
        observer.sync()
        state['stage'] = 'observer_metrics'
        metrics = observer.metrics()
        byte_count = io_bytes(metrics)
        state['stage'] = 'oracle'
        if kind == 'query':
            assert len(answers) == len(truth)
            for rows, (ids, distances) in zip(answers, truth):
                assert [row[0] for row in rows] == ids.tolist()
                assert np.allclose([row[1] for row in rows], distances, rtol=1e-10, atol=1e-10)
        state['stage'] = 'restart_durability'
        db.close_process()
        db.start()
        verify_rows(db, vectors)
        db.close_process()
        result = {
            'phase': kind, 'seed': seed, 'image': image, 'T_seconds': seconds,
            'B_local_all_devices_bytes': byte_count, 'M_cgroup_peak_bytes': metrics['memory_peak_bytes'],
            'resource_snapshot': metrics, 'container': db.name, 'volume': db.volume,
            'preparation_load_seconds': load_seconds,
            'writeback_barrier': 'Persistent external observer docker exec sync -f (syncfs), excluded from T and database M',
            'observer': {'container': observer.name, 'id': observer.identity, 'cgroup': observer.cgroup,
                         'database_id': observer.db_identity, 'memory_limit_bytes': 64 * 1048576,
                         'started_after_timing_before_sync': True, 'metrics_read_before_oracle': True},
            'exact_oracle_pass': kind == 'query', 'recall_unfiltered': 1.0 if kind == 'query' else None,
            'recall_filtered': 1.0 if kind == 'query' else None,
            'durable_rows_bitwise_verified': len(vectors),
            'answers_sha256': hashlib.sha256(encode(answers)).hexdigest() if answers else None,
        }
        state['stage'] = 'cleanup'
        return result
    except BaseException as exc:
        active_error = exc
        raise
    finally:
        if observer is not None:
            try:
                observer.dispose()
            except Exception as exc:
                cleanup_errors.append('observer: ' + repr(exc))
        if db is not None:
            try:
                db.dispose()
            except Exception as exc:
                cleanup_errors.append('database: ' + repr(exc))
        state['cleanup_errors'] = cleanup_errors
        if cleanup_errors and active_error is None:
            raise RuntimeError('phase cleanup failed: ' + '; '.join(cleanup_errors))


def save(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + '.tmp')
    pending.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    os.replace(pending, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True)
    parser.add_argument('--candidate', required=True)
    parser.add_argument('--output', default=str(ROOT / 'release-spec-observer.json'))
    parser.add_argument('--seeds', default='9811,9812,9813')
    parser.add_argument('--docker-timeout', type=float, default=30)
    parser.add_argument('--phase-timeout', type=float, default=300)
    args = parser.parse_args()
    assert os.name == 'posix', 'Run this pipe/select driver under Linux or WSL'
    assert args.docker_timeout > 0 and args.phase_timeout > args.docker_timeout
    assert all(re.fullmatch('sha256:[0-9a-f]{64}', image) for image in (args.baseline, args.candidate))
    seeds = list(map(int, args.seeds.split(',')))
    assert len(seeds) == 3 and len(set(seeds)) == 3
    output = Path(args.output)
    assert not output.exists(), 'Never overwrite or silently resume a prior run'
    report = {
        'kind': 'local_spec_reconstruction_persistent_observer', 'passed': False,
        'images': {'baseline': args.baseline, 'candidate': args.candidate}, 'seeds': seeds,
        'trials': [], 'attempts': [], 'failures': [],
        'scope': 'Local T/B/M proxy only. Same workload, timing, oracle, restart and aggregation as benchmark_spec; only observer lifecycle changes. No official E prediction.',
        'limits': {'cpus': 2, 'memory_bytes': 512 * 1048576, 'swap': False, 'network': False,
                   'rows': 10000, 'dimensions': 128, 'queries': 1000, 'K': 10,
                   'filtered_fraction': .5, 'batch_rows': 100, 'warmup_queries': 20},
        'cache_policy': 'Fresh database container and data volume per phase; load then fixed warmup. No OS-wide cold-cache reset claimed.',
        'observer_lifecycle': 'One separate live sleep600 container per phase, started only after T ends; exec sync and cat; forced removal in finally before volume disposal.',
        'timing_scope': 'External JSONL client wall clock; observer startup/sync/read/cleanup, oracle and restart are outside T.',
        'timeouts': {'docker_seconds': args.docker_timeout, 'phase_seconds': args.phase_timeout,
                     'response_seconds': 120, 'shutdown_seconds': 20},
        'source_sha256': {str(p.relative_to(ROOT.parent)).replace('\\', '/'): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in (Path(__file__), REPO / 'tests' / 'benchmark_spec.py', REPO / 'tests' / 'benchmark_protocol.py')},
    }
    save(output, report)
    try:
        for iteration, seed in enumerate(seeds):
            prepared = workload(seed, 10000, 1000)
            order = [('baseline', args.baseline), ('candidate', args.candidate)]
            if iteration % 2:
                order.reverse()
            for label, image in order:
                for kind in ('write', 'query'):
                    state = {'variant': label, 'phase': kind, 'seed': seed, 'image': image,
                             'status': 'started', 'stage': 'initializing'}
                    report['attempts'].append(state)
                    save(output, report)
                    try:
                        with deadline(args.phase_timeout):
                            result = phase(image, seed, prepared, kind, args.docker_timeout, state)
                        result['variant'] = label
                        report['trials'].append(result)
                        state.update(status='passed', stage='complete')
                        save(output, report)
                        print(json.dumps({k: result[k] for k in
                              ('variant', 'phase', 'seed', 'T_seconds', 'B_local_all_devices_bytes', 'M_cgroup_peak_bytes')}), flush=True)
                    except BaseException as exc:
                        state['status'] = 'failed'
                        failure = dict(state, error_type=type(exc).__name__, error=repr(exc), traceback=traceback.format_exc())
                        for attr in ('stdout', 'stderr'):
                            text = getattr(exc, attr, None)
                            if text is not None:
                                failure[attr] = text.decode(errors='replace') if isinstance(text, bytes) else text
                        report['failures'].append(failure)
                        save(output, report)
                        raise
        assert len(report['trials']) == 12 and not report['failures']
        report['aggregation'] = aggregate(report['trials'])
        report['medians'] = {
            label: {kind: {metric: statistics.median(t[metric] for t in report['trials']
                              if t['variant'] == label and t['phase'] == kind)
                          for metric in ('T_seconds', 'B_local_all_devices_bytes', 'M_cgroup_peak_bytes')}
                    for kind in ('write', 'query')}
            for label in ('baseline', 'candidate')
        }
        report['passed'] = True
    finally:
        save(output, report)
    print(json.dumps({'passed': True, 'medians': report['medians'], 'aggregation': report['aggregation']}), flush=True)


if __name__ == '__main__':
    main()
