#!/usr/bin/env python3
"""Executor for explicitly trusted project code, with hard resource limits.

This is NOT a sandbox for untrusted code. It provides real limits — CPU time,
address space, process count, file size, output size, wall clock, minimal
environment — and disables networking inside a private network namespace when
`unshare` is available. It does NOT provide filesystem containment: code can
still read/write host paths visible to the user running it. Untrusted execution
stays disabled until a verified container/VM host exists (see
docs/sandbox-and-hosting-research.md). Never run code you have not approved.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
import resource
import shutil
import signal
import subprocess
import tempfile
import time

MAX_ARGV = 64
MAX_ARG_LEN = 4096
_UNSHARE = shutil.which('unshare')
_NETNS_PROBED = False
_NETNS_OK = False


def _probe_netns():
    global _NETNS_PROBED, _NETNS_OK
    if not _UNSHARE:
        _NETNS_PROBED = True
        return False
    if not _NETNS_PROBED:
        try:
            run = subprocess.run([_UNSHARE, '-Urn', '--', 'true'], capture_output=True, timeout=5)
            _NETNS_OK = run.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            _NETNS_OK = False
        _NETNS_PROBED = True
    return _NETNS_OK


class ExecResult:
    def __init__(self, argv, exit_code, stdout, stderr, timed_out, truncated, duration, isolated):
        self.argv, self.exit_code = argv, exit_code
        self.stdout, self.stderr = stdout, stderr
        self.timed_out, self.truncated = timed_out, truncated
        self.duration, self.isolated = duration, isolated  # isolated: network namespace active

    def as_dict(self):
        return {'argv': self.argv, 'exit_code': self.exit_code, 'stdout': self.stdout,
                'stderr': self.stderr, 'timed_out': self.timed_out, 'truncated': self.truncated,
                'duration': round(self.duration, 3), 'network_isolated': self.isolated}


class LaunchedProcess:
    """Background process started by RestrictedExecutor.spawn with the same limits."""

    def __init__(self, proc, out_path, err_path):
        self.proc, self.out_path, self.err_path = proc, out_path, err_path

    def exited(self):
        return self.proc.poll() is not None

    def read_output(self):
        def read_capped(path):
            if not path.exists():
                return ''
            data = path.read_bytes()[:200_000]
            return data.decode('utf-8', errors='replace')
        return read_capped(self.out_path), read_capped(self.err_path)

    def terminate(self):
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                self.proc.kill()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
        self.out_path.unlink(missing_ok=True)
        self.err_path.unlink(missing_ok=True)


def netns_supported():
    """True when unprivileged network namespaces work on this host (public probe)."""
    return _probe_netns()


class RestrictedExecutor:
    def __init__(self, work_dir, *, cpu_seconds=5, wall_seconds=30, memory_mb=256,
                 max_processes=24, max_output=200_000, file_size_mb=10, network='none',
                 extra_env=None):
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        (self.work_dir / 'tmp').mkdir(exist_ok=True)
        self.cpu_seconds = int(cpu_seconds)
        self.wall_seconds = float(wall_seconds)
        self.memory_bytes = int(memory_mb) * 1024 * 1024
        self.max_processes = max(4, int(max_processes))
        self.max_output = int(max_output)
        self.file_bytes = int(file_size_mb) * 1024 * 1024
        if network not in ('none', 'host'):
            raise ValueError("network must be 'none' or 'host'")
        self.network = network
        # Explicit probe configuration only: the caller's environment is never
        # passed through. Keys must look like config, never like secrets of ours.
        self.extra_env = {}
        for key, value in (extra_env or {}).items():
            if not isinstance(key, str) or not re.fullmatch(r'[A-Z_][A-Z0-9_]*', key):
                raise ValueError('invalid extra_env key')
            if key.startswith('VISION_'):
                raise ValueError('VISION_ variables must never reach project code')
            if not isinstance(value, str) or len(value) > 500:
                raise ValueError('invalid extra_env value')
            self.extra_env[key] = value

    def _limits(self):
        def setlimits():
            resource.setrlimit(resource.RLIMIT_CPU, (self.cpu_seconds, self.cpu_seconds + 1))
            resource.setrlimit(resource.RLIMIT_AS, (self.memory_bytes, self.memory_bytes))
            # Threads count against RLIMIT_NPROC per uid: on busy hosts (CI
            # runners) the user already owns hundreds of tasks, so a tight cap
            # makes threaded servers unable to spawn a request thread at all.
            # The floor keeps real fork-bomb protection while allowing threads.
            nproc = max(self.max_processes * 8, 512)
            resource.setrlimit(resource.RLIMIT_NPROC, (nproc, nproc))
            resource.setrlimit(resource.RLIMIT_FSIZE, (self.file_bytes, self.file_bytes))
            resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            os.setsid()
        return setlimits

    def spawn(self, argv):
        """Start a long-running process (e.g. a server) with the same limits/env.

        Caller must terminate() it. Wall timeout does not apply; RLIMITs do.
        """
        clean = self._validated_argv(argv)
        env = self._clean_env()
        isolated = self.network == 'none' and _probe_netns()
        cmd = ([_UNSHARE, '-Urn', '--'] if isolated else []) + clean
        stamp = str(os.getpid()) + '-' + str(time.monotonic_ns())
        out_path = self.work_dir / 'tmp' / f'launch-{stamp}-out.bin'
        err_path = self.work_dir / 'tmp' / f'launch-{stamp}-err.bin'
        out = open(out_path, 'wb+')
        err = open(err_path, 'wb+')
        proc = subprocess.Popen(cmd, cwd=str(self.work_dir), env=env, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=err, preexec_fn=self._limits())
        out.close()
        err.close()
        return LaunchedProcess(proc, out_path, err_path)

    def _validated_argv(self, argv):
        if not isinstance(argv, (list, tuple)) or not 1 <= len(argv) <= MAX_ARGV:
            raise ValueError('argv must be a list of 1..' + str(MAX_ARGV))
        clean = []
        for part in argv:
            if not isinstance(part, str) or not part or len(part) > MAX_ARG_LEN or '\x00' in part:
                raise ValueError('invalid argv entry')
            clean.append(part)
        return clean

    def _clean_env(self):
        # Never pass a parent secret or the caller's environment to project code.
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.work_dir), 'TMPDIR': str(self.work_dir / 'tmp'),
               'LANG': 'C.UTF-8', 'PYTHONDONTWRITEBYTECODE': '1', 'LC_ALL': 'C.UTF-8'}
        env.update(getattr(self, 'extra_env', {}))
        assert not any(k.startswith('VISION_') for k in env)
        return env

    def run(self, argv, timeout=None):
        clean = self._validated_argv(argv)
        env = self._clean_env()
        isolated = self.network == 'none' and _probe_netns()
        cmd = ([_UNSHARE, '-Urn', '--'] if isolated else []) + clean
        out_path = self.work_dir / 'tmp' / 'exec-stdout.bin'
        err_path = self.work_dir / 'tmp' / 'exec-stderr.bin'
        started = time.monotonic()
        timed_out = False
        with open(out_path, 'wb+') as out, open(err_path, 'wb+') as err:
            proc = subprocess.Popen(cmd, cwd=str(self.work_dir), env=env, stdin=subprocess.DEVNULL,
                                    stdout=out, stderr=err, preexec_fn=self._limits())
            try:
                proc.wait(timeout=timeout or self.wall_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    proc.kill()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
        duration = time.monotonic() - started

        def read_capped(path):
            data = path.read_bytes()[: self.max_output]
            try:
                return data.decode('utf-8', errors='replace')
            finally:
                path.unlink(missing_ok=True)

        truncated = out_path.stat().st_size > self.max_output or err_path.stat().st_size > self.max_output
        stdout, stderr = read_capped(out_path), read_capped(err_path)
        return ExecResult(list(clean), proc.returncode, stdout, stderr, timed_out,
                          truncated, duration, isolated)
