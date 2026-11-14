"""Benchmark transport with explicit owned-container exit and removal.

The JSONL workload, database flags, cgroup observer, time measurement and oracle
remain in benchmark_cgroup. Install with benchmark_cgroup.BoundedDatabase =
ExplicitDatabase before running a NEW complete matrix. No timeout is relaxed and
failed phases are never retried or accepted. This is not a database change.

tests/benchmark_matrix.py installs this transport and writes per-container
evidence alongside its output JSON. All control operations are outside timed T.
"""
import json
from pathlib import Path
import re
import subprocess
import time
import traceback

import benchmark_cgroup as original
from benchmark_protocol import encode


EVIDENCE = Path('benchmark-lifecycle-evidence')
LIFECYCLES = []


class ExplicitDatabase(original.BoundedDatabase):
    def __init__(self, image, docker_timeout):
        self.generation = 0
        self.lifecycle = []
        self.owned = {}
        self.pending_name = None
        self.current_id = None
        self.base_name = None
        super().__init__(image, docker_timeout)

    def record(self, stage, **fields):
        item = dict(stage=stage, time=time.time(), **fields)
        self.lifecycle.append(item)
        LIFECYCLES.append(item)
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        (EVIDENCE / (self.base_name + '.json')).write_text(
            json.dumps(self.lifecycle, indent=2) + '\n')

    def control(self, args):
        return original.docker(args, self.docker_timeout)

    def inspect(self, identity):
        data = json.loads(self.control(['inspect', identity]).stdout)
        assert len(data) == 1 and data[0]['Id'] == identity
        return data[0]

    def failure_snapshot(self, reason):
        evidence = {'reason': reason, 'name': self.name, 'identity': self.current_id,
                    'cli_returncode': self.process.poll() if self.process is not None else None}
        for label, args in (
            ('inspect', ['inspect', self.current_id or self.name]),
            ('top', ['top', self.current_id or self.name, '-eo', 'pid,ppid,stat,comm']),
            ('events', ['events', '--since', str(int(self.started_epoch)-1),
                        '--until', str(int(time.time())), '--filter',
                        'container=' + (self.current_id or self.name), '--format', '{{json .}}']),
        ):
            try:
                result = self.control(args)
                evidence[label] = result.stdout
            except Exception as exc:
                evidence[label + '_error'] = repr(exc)
        self.record('failure_before_cleanup', **evidence)

    def start(self):
        assert self.current_id is None, 'Previous container must be confirmed exited and removed before restart'
        if self.base_name is None:
            self.base_name = self.name
            self.command.remove('--rm')
        self.generation += 1
        self.name = self.base_name + '-g' + str(self.generation)
        self.command[self.command.index('--name')+1] = self.name
        self.pending_name = self.name
        self.started_epoch = time.time()
        # Original start measures ready latency and uses exactly the original
        # process pipes and protocol. Inspection happens AFTER startup timing.
        try:
            super().start()
            identity = self.control(['inspect', '--format', '{{.Id}}', self.name]).stdout.strip()
            assert re.fullmatch('[0-9a-f]{64}', identity), 'Invalid immutable container ID'
            self.current_id = identity
            self.owned[identity] = self.name
            self.pending_name = None
            self.record('started', name=self.name, identity=identity, image=self.image)
        except BaseException:
            self.failure_snapshot(traceback.format_exc())
            raise

    def close_process(self):
        try:
            ack = self.request(encode({'id': 'shutdown', 'op': 'shutdown'}))
            self.process.stdin.close()
            code = self.process.wait(timeout=20)
            assert code == 0, ('Docker CLI nonzero exit', code)
            data = self.inspect(self.current_id)
            state = data['State']
            assert data['Name'] == '/' + self.name
            assert state['Status'] == 'exited' and not state['Running'], state
            assert state['ExitCode'] == 0 and not state['OOMKilled'] and not state['Error'], state
            assert state['FinishedAt'] != '0001-01-01T00:00:00Z', state
            self.record('confirmed_exit', name=self.name, identity=self.current_id,
                        cli_exit=code, shutdown_ack=ack, state=state)
            # No force: an unexpected running container causes removal to fail.
            self.control(['rm', self.current_id])
            self.record('removed', name=self.name, identity=self.current_id, forced=False)
            del self.owned[self.current_id]
            self.current_id = None
            self.stderr.close()
        except BaseException:
            self.failure_snapshot(traceback.format_exc())
            raise

    def dispose(self):
        errors = []
        # If start failed before getting the immutable ID, resolve only its
        # exact newly generated name. No enumeration, wildcard or daemon kill.
        if self.pending_name is not None:
            try:
                result = self.control(['inspect', self.pending_name])
                item = json.loads(result.stdout)[0]
                assert item['Name'] == '/' + self.pending_name
                self.owned[item['Id']] = self.pending_name
            except subprocess.CalledProcessError as exc:
                if 'No such' not in exc.stderr:
                    errors.append(repr(exc))
            except Exception as exc:
                errors.append(repr(exc))
        for identity, name in tuple(self.owned.items()):
            try:
                item = self.inspect(identity)
                assert item['Name'] == '/' + name
                force = item['State']['Running']
                self.control(['rm'] + (['-f'] if force else []) + [identity])
                self.record('cleanup', identity=identity, name=name, forced=force,
                            accepted_success=False)
                del self.owned[identity]
            except Exception as exc:
                errors.append(repr(exc))
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired as exc:
                self.process.kill()  # This owned client only; failure already recorded.
                self.process.wait(timeout=10)
                errors.append(repr(exc))
        if getattr(self, 'stderr', None) is not None:
            self.stderr.close()
        try:
            self.control(['volume', 'rm', self.volume])
        except Exception as exc:
            errors.append(repr(exc))
        if errors:
            raise RuntimeError('Explicit database cleanup failed: ' + '; '.join(errors))
