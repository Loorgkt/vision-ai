import importlib.util
import json
import os
from pathlib import Path
import socket
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('restricted_executor', ROOT / 'sandbox' / 'restricted_executor.py')
ex = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ex)


def test_runs_and_captures_with_minimal_environment(tmp_path):
    work = tmp_path / 'proj'
    work.mkdir()
    os.environ['VISION_BACKEND_TOKEN'] = 'must-never-leak'
    try:
        executor = ex.RestrictedExecutor(work, network='none')
        result = executor.run([sys.executable, '-c',
            "import os,json;print(json.dumps({'cwd':os.getcwd(),'secret':os.environ.get('VISION_BACKEND_TOKEN'),'home':os.environ.get('HOME')}))"])
        assert result.exit_code == 0 and not result.timed_out
        data = json.loads(result.stdout)
        assert data['secret'] is None and data['cwd'] == str(work)
        assert data['home'] == str(work)
    finally:
        del os.environ['VISION_BACKEND_TOKEN']


def test_cpu_bomb_is_killed_by_real_limits(tmp_path):
    executor = ex.RestrictedExecutor(tmp_path / 'p', cpu_seconds=1, wall_seconds=8, network='none')
    started = time.monotonic()
    result = executor.run([sys.executable, '-c', 'while True: pass'])
    elapsed = time.monotonic() - started
    assert elapsed < 8 and result.exit_code != 0
    assert result.timed_out or result.exit_code in (-9, -24)  # SIGKILL or SIGXCPU


def test_memory_bomb_fails_inside_rlimit(tmp_path):
    executor = ex.RestrictedExecutor(tmp_path / 'p', memory_mb=64, wall_seconds=10, network='none')
    result = executor.run([sys.executable, '-c', 'a=bytearray(400*1024*1024)'])
    assert result.exit_code != 0
    assert 'MemoryError' in result.stderr or result.exit_code in (-9, -6)


def test_fork_bomb_is_bounded_and_host_survives(tmp_path):
    executor = ex.RestrictedExecutor(tmp_path / 'p', max_processes=16, wall_seconds=8, network='none')
    result = executor.run([sys.executable, '-c',
        'import os\n'
        'count=0\n'
        'try:\n'
        '    while True:\n'
        '        os.fork();count+=1\n'
        'except OSError:\n'
        '    print("fork refused after",count)\n'])
    assert result.duration < 8
    assert 'fork refused after' in result.stdout
    assert int(result.stdout.split()[-1]) <= 16
    # host itself still works (child must not continue the pytest session)
    pid = os.fork()
    if pid == 0:
        os._exit(0)
    assert pid > 0
    os.waitpid(pid, 0)


def test_network_is_disabled_inside_executor(tmp_path):
    if not ex._probe_netns():
        pytest.skip('user/network namespaces unavailable')
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        port = listener.getsockname()[1]
        executor = ex.RestrictedExecutor(tmp_path / 'p', network='none')
        result = executor.run([sys.executable, '-c',
            f"import socket,sys;s=socket.socket();s.settimeout(2);sys.exit(0 if s.connect_ex(('127.0.0.1',{port}))!=0 else 1)"])
        assert result.isolated and result.exit_code == 0
    # host-network mode is explicit and works
    executor = ex.RestrictedExecutor(tmp_path / 'p2', network='host')
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        port = listener.getsockname()[1]
        result = executor.run([sys.executable, '-c',
            f"import socket,sys;s=socket.socket();s.settimeout(2);sys.exit(0 if s.connect_ex(('127.0.0.1',{port}))==0 else 1)"])
        assert not result.isolated and result.exit_code == 0


def test_output_is_capped(tmp_path):
    executor = ex.RestrictedExecutor(tmp_path / 'p', max_output=1000, file_size_mb=5, network='none')
    result = executor.run([sys.executable, '-c', "print('x'*2000000)"])
    assert result.truncated and len(result.stdout) <= 1000


def test_filesystem_containment_is_honestly_not_provided(tmp_path):
    # Documents the known gap: limits do NOT stop writes outside work_dir on this host.
    # Untrusted execution must remain disabled until a verified container host exists.
    outside = tmp_path / 'outside'
    outside.mkdir()
    executor = ex.RestrictedExecutor(tmp_path / 'work', network='none')
    result = executor.run([sys.executable, '-c',
        f"open({str(outside / 'marker')!r},'w').write('escaped')"])
    assert result.exit_code == 0
    assert (outside / 'marker').read_text() == 'escaped'


def test_argv_and_mode_validation(tmp_path):
    executor = ex.RestrictedExecutor(tmp_path / 'p')
    for bad in ([], [''], ['python3', 'x' * 5000], ['python3', 'a\x00b'], 'python3 -c x'):
        with pytest.raises(ValueError):
            executor.run(bad)
    with pytest.raises(ValueError):
        ex.RestrictedExecutor(tmp_path / 'p', network='sometimes')
