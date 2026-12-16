import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKEND_FILE = ROOT / 'backend' / 'vision_backend.py'

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

backend = load('vision_backend_hardening', BACKEND_FILE)


class FakeGateway:
    def complete(self, role, system, user):
        if role == 'architect':
            return json.dumps({'summary': 'demo', 'steps': ['one']}), 'fake-model'
        if role == 'developer':
            return json.dumps({'files': [
                {'path': 'app.py', 'content': 'def add(a, b):\n    return a + b\n'},
                {'path': 'test_app.py', 'content': 'import unittest\nimport app\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(app.add(1, 2), 3)\n'},
            ]}), 'fake-model'
        return 'Review: untested.', 'fake-model'


def start_server(tmp_path, origins='https://loorgkt.github.io', rate='120', extra_env=None):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    token = 'hardening-token-' + 'x' * 32
    env = {**os.environ, 'VISION_BACKEND_TOKEN': token,
           'VISION_ALLOWED_ORIGINS': origins, 'VISION_RATE_LIMIT': rate}
    if extra_env: env.update(extra_env)
    proc = subprocess.Popen([sys.executable, str(BACKEND_FILE), '--data-dir', str(tmp_path), '--port', str(port)],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert 'listening' in proc.stdout.readline()
    return proc, port, token


def request(port, token, path, body=None, method=None, headers=None):
    hdrs = {'Authorization': 'Bearer ' + token}
    if headers: hdrs.update(headers)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f'http://127.0.0.1:{port}' + path, data=data, headers=hdrs, method=method)
    def parse(raw):
        if not raw: return {}
        try: return json.loads(raw)
        except ValueError: return {'raw': raw[:200].decode('utf-8', 'replace')}
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, parse(r.read()), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, parse(e.read()), dict(e.headers)


def test_cors_preflight_and_origin_policy(tmp_path):
    proc, port, token = start_server(tmp_path)
    try:
        status, _, headers = request(port, token, '/jobs', method='OPTIONS',
                                     headers={'Origin': 'https://loorgkt.github.io'})
        assert status == 204
        assert headers.get('Access-Control-Allow-Origin') == 'https://loorgkt.github.io'
        assert 'Authorization' in headers.get('Access-Control-Allow-Headers', '')
        assert headers.get('X-Content-Type-Options') == 'nosniff'
        # foreign origin gets no CORS grant
        status, _, headers = request(port, token, '/health', headers={'Origin': 'https://evil.example'})
        assert status == 200 and headers.get('Access-Control-Allow-Origin') is None
        # allowed origin on a real request
        status, _, headers = request(port, token, '/health', headers={'Origin': 'https://loorgkt.github.io'})
        assert headers.get('Access-Control-Allow-Origin') == 'https://loorgkt.github.io'
    finally:
        proc.terminate(); proc.wait(timeout=5); proc.stdout.close(); proc.stderr.close()


def test_rate_limit_is_real(tmp_path):
    proc, port, token = start_server(tmp_path, rate='5')
    try:
        codes = [request(port, token, '/health')[0] for _ in range(8)]
        assert codes.count(200) <= 6 and 429 in codes
    finally:
        proc.terminate(); proc.wait(timeout=5); proc.stdout.close(); proc.stderr.close()


def test_landing_page_and_bind_default(tmp_path):
    proc, port, token = start_server(tmp_path)
    try:
        req = urllib.request.Request(f'http://127.0.0.1:{port}/')
        with urllib.request.urlopen(req, timeout=5) as r:
            body = r.read().decode()
        assert 'VISION AI backend' in body and 'trusted' in body.lower()
        status, health, _ = request(port, token, '/health')
        assert status == 200 and health['executor'] == 'disabled' and health['trusted_execution'] == 'limited'
    finally:
        proc.terminate(); proc.wait(timeout=5); proc.stdout.close(); proc.stderr.close()


def test_studio_run_requires_both_consents_and_runs_limited(tmp_path):
    proc, port, token = start_server(tmp_path)
    try:
        payload = {'kind': 'program', 'goal': 'tiny adder with tests'}
        status, data, _ = request(port, token, '/jobs', {'kind': 'studio_run', 'payload': payload})
        assert status == 400 and 'allow_external_model' in data['error']
        payload['allow_external_model'] = True
        status, data, _ = request(port, token, '/jobs', {'kind': 'studio_run', 'payload': payload})
        assert status == 400 and 'allow_trusted_execution' in data['error']
        payload['allow_trusted_execution'] = True
        payload['kind'] = 'nonsense'
        status, data, _ = request(port, token, '/jobs', {'kind': 'studio_run', 'payload': payload})
        assert status == 400 and 'kind' in data['error']
    finally:
        proc.terminate(); proc.wait(timeout=5); proc.stdout.close(); proc.stderr.close()


def test_studio_run_end_to_end_with_injected_gateway(tmp_path):
    store = backend.Store(tmp_path)
    worker = backend.Worker(store, gateway_factory=FakeGateway)
    worker.start()
    payload = {'kind': 'program', 'goal': 'tiny adder',
               'allow_external_model': True, 'allow_trusted_execution': True}
    jid, _ = store.submit(payload, kind='studio_run')
    end = time.monotonic() + 30
    while time.monotonic() < end and store.get(jid)['state'] not in backend.TERMINAL:
        time.sleep(.05)
    job = store.get(jid)
    worker.stop()
    assert job['state'] == 'done', job.get('error')
    result = job['result']
    assert result['kind'] == 'program'
    assert any(c['check'] == 'unittest' and c['ok'] for c in result['checks'])
    assert 'trusted mode' in result['execution']
    assert Path(result['project_dir'], 'app.py').exists()
    store.close()
