"""Quality Engine (module 1): static analysis precision + real perf probe.

Every seeded defect must be found with file/line by the specific checker; static
categories must never execute project code; the perf probe measures a real
loopback service inside the limited trusted executor.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


quality = load('quality_t', 'backend/quality.py')
tr = load('tools_registry_t', 'backend/tools_registry.py')
vb = load('vision_backend_t', 'backend/vision_backend.py')
sys.path.insert(0, str(ROOT / 'sandbox'))

LONG_FN = 'def big(a):\n' + '\n'.join(
    '    if a > %d:\n        a += %d' % (i, i) for i in range(60)) + '\n    return a\n'

EVAL_DEFEAT = '''import os

def handle(user_input):
    result = eval(user_input)
    os.system("echo " + user_input)
    return result
'''

SECRET_DEFEAT = '''API_KEY = "sk-live-AbCdEf0123456789XyZ"
PASSWORD = "hunter2supersecret99"
'''

SQL_DEFEAT = '''import pickle, hashlib

def get(db, user):
    query = "SELECT * FROM users WHERE name = '" + user + "'"
    return db.run(query)

def load_state(data):
    return pickle.loads(data)

def weak(text):
    return hashlib.md5(text.encode()).hexdigest()
'''

CYCLE_A = 'import b\n\ndef run():\n    return b.value\n'
CYCLE_B = 'import a\n\nvalue = 1\n'

SIDE_EFFECT = '''marker = open("PWNED", "w")
marker.write("executed")
marker.close()
'''


def test_complexity_flags_long_and_complex_function():
    result = tr.complexity_check({'text': LONG_FN})
    assert result['ok']
    entry = result['findings'][0]
    assert entry['lines'] > 100 and 'long-function' in entry['problems']
    assert entry['complexity'] > 20 and 'high-complexity' in entry['problems']


def test_security_finds_eval_shell_with_lines():
    result = tr.security_scan({'text': EVAL_DEFEAT})
    kinds = {(f['kind'], f['line']) for f in result['findings']}
    assert ('code-execution', 4) in kinds
    assert ('shell-execution', 5) in kinds


def test_security_finds_hardcoded_secrets():
    result = tr.security_scan({'text': SECRET_DEFEAT})
    lines = [f['line'] for f in result['findings'] if f['kind'] == 'hardcoded-secret']
    assert sorted(lines) == [1, 2]


def test_security_finds_pickle_sql_weak_crypto():
    result = tr.security_scan({'text': SQL_DEFEAT})
    kinds = {f['kind'] for f in result['findings']}
    assert 'unsafe-deserialization' in kinds
    assert 'sql-concatenation' in kinds
    assert 'weak-crypto' in kinds


def test_architecture_detects_cycles_and_missing_entry():
    files = [{'path': 'a.py', 'content': CYCLE_A}, {'path': 'b.py', 'content': CYCLE_B}]
    report = quality.architecture_report(files)
    assert 'import-cycle' in report['problems']
    assert any('a' in c and 'b' in c for c in report['import_cycles'])
    assert report['entry'] is None and 'no-entry-point' in report['problems']


def test_architecture_finds_entry_and_external_deps():
    files = [{'path': 'app.py', 'content': 'import json\nimport requests\n'},
             {'path': 'index.html', 'content': '<html></html>'}]
    report = quality.architecture_report(files)
    assert report['entry'] == 'app.py'
    assert 'requests' in report['external_deps']


def test_run_quality_static_never_executes_project_code(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    files = [{'path': 'evil.py', 'content': SIDE_EFFECT},
             {'path': 'app.py', 'content': 'import evil\n'}]
    report = quality.run_quality(files)
    assert report['executed_project_code'] is False
    assert not (tmp_path / 'PWNED').exists()
    assert not (Path.cwd() / 'PWNED').exists()


def test_perf_probe_measures_real_service():
    service = '''import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass
        def do_GET(self):
            body = b"pong"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()

if __name__ == "__main__":
    main()
'''

    def factory(project_dir, extra_env=None):
        from restricted_executor import RestrictedExecutor
        return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                                  memory_mb=128, network='host', extra_env=extra_env or {})

    result = quality.perf_probe([{'path': 'app.py', 'content': service}], factory, requests=20)
    assert result['probe'] == 'ok', result
    assert result['requests'] == 20
    assert isinstance(result['p50_ms'], (int, float)) and result['p50_ms'] >= 0
    assert result['p95_ms'] >= result['p50_ms']
    assert 200 in result['status_codes']


def test_perf_probe_skips_without_service():
    result = quality.perf_probe([{'path': 'lib.py', 'content': 'x = 1\n'}], None)
    assert result['probe'] == 'skipped' and result['requests'] == 0


def test_perf_consent_gates_execution():
    files = [{'path': 'app.py', 'content': 'import argparse\n'}]
    report = quality.run_quality(files, executor_factory=None, allow_trusted_execution=False)
    assert report['categories']['performance']['probe'] == 'skipped'
    assert 'consent' in report['categories']['performance']['reason'] or 'granted' in report['categories']['performance']['reason']


def test_validate_quality_run_shapes():
    files = [{'path': 'app.py', 'content': 'x = 1\n'}]
    assert vb.validate_quality_run({'files': files, 'allow_trusted_execution': False}) is True
    with pytest.raises(ValueError):
        vb.validate_quality_run({'files': files})
    with pytest.raises(ValueError):
        vb.validate_quality_run({'files': files, 'allow_trusted_execution': 'yes'})
    with pytest.raises(ValueError):
        vb.validate_quality_run({'files': [], 'allow_trusted_execution': False})


def test_new_tools_registered():
    names = {t['name'] for t in tr.REGISTRY.list()}
    assert {'complexity_check', 'security_scan'} <= names


def test_perf_probe_accepts_one_arg_executor_factory():
    """Bug #3 fix: the trusted-executor seam is ONE argument
    (executor_factory(project_dir)) — the old 2-arg call raised TypeError and
    left the quality gate 'not_run' in every real run."""
    service = '''import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass
        def do_GET(self):
            body = b"pong"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()

if __name__ == "__main__":
    main()
'''
    calls = []

    def factory(project_dir):  # exactly one argument — the canonical seam
        calls.append(project_dir)
        from restricted_executor import RestrictedExecutor
        return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                                  memory_mb=128, network='host')

    result = quality.perf_probe([{'path': 'app.py', 'content': service}],
                                factory, requests=5)
    assert result['probe'] == 'ok', result
    assert len(calls) == 1
    assert 200 in result['status_codes']
