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

backend = load('vision_backend_for_agent_tests', BACKEND_FILE)


class FakeGateway:
    """Model stand-in returning invented synthetic content; no network, no execution."""
    instances = []

    def __init__(self):
        self.roles = []
        self.goals = []
        FakeGateway.instances.append(self)

    def complete(self, role, system, user):
        self.roles.append(role)
        if role == 'architect':
            self.goals.append(user)
            return json.dumps({'summary': 'tiny demo', 'steps': ['write file']}), 'fake-model'
        if role == 'developer':
            marker = str(ROOT / 'must-never-exist-from-agent')
            content = f"open({marker!r}, 'w').write('executed')\n"
            return json.dumps({'files': [
                {'path': 'main.py', 'content': content},
                {'path': 'meta.json', 'content': '{}'},
            ]}), 'fake-model'
        if role == 'debugger':
            return json.dumps({'files': [
                {'path': 'main.py', 'content': 'x = 1\n'},
                {'path': 'meta.json', 'content': '{}'},
            ]}), 'fake-model'
        return 'Review only from text; runtime behaviour untested.', 'fake-model'


def test_agent_run_requires_explicit_external_model_consent(tmp_path):
    store = backend.Store(tmp_path)
    for payload in (
        {'goal': 'demo'},
        {'goal': 'demo', 'allow_external_model': False},
        {'goal': 'demo', 'allow_external_model': 'true'},
        {'goal': '', 'allow_external_model': True},
        {'goal': 'x' * 20001, 'allow_external_model': True},
    ):
        with pytest.raises(ValueError):
            store.submit(payload, kind='agent_run')
    with pytest.raises(ValueError):
        store.submit({'goal': 'demo', 'allow_external_model': True}, kind='execute')
    jid, created = store.submit({'goal': 'demo', 'allow_external_model': True}, kind='agent_run')
    assert created and store.get(jid)['kind'] == 'agent_run'
    store.close()


def test_agent_job_end_to_end_without_any_execution(tmp_path):
    FakeGateway.instances.clear()
    store = backend.Store(tmp_path)
    worker = backend.Worker(store, gateway_factory=FakeGateway)
    worker.start()
    jid, _ = store.submit({'goal': 'Synthetic demo goal', 'allow_external_model': True}, kind='agent_run')
    end = time.monotonic() + 10
    while time.monotonic() < end and store.get(jid)['state'] not in backend.TERMINAL:
        time.sleep(.02)
    job = store.get(jid)
    worker.stop()
    assert job['state'] == 'done' and job['kind'] == 'agent_run'
    result = job['result']
    assert result['files'][0]['path'] == 'main.py'
    assert all(c['ok'] for c in result['checks'])
    assert result['repairs'] == 0 and 'untested' in result['review']
    assert result['runtime_execution'].startswith('not performed')
    assert 'not executed' in result['events'][2]['message']
    assert Path(result['checkpoint']).exists()
    assert Path(result['checkpoint']).stat().st_mode & 0o777 == 0o600
    # The generated content would create this file if it ever ran.
    assert not (ROOT / 'must-never-exist-from-agent').exists()
    assert FakeGateway.instances[-1].goals == ['Synthetic demo goal']
    assert FakeGateway.instances[-1].roles == ['architect', 'developer', 'reviewer']
    store.close()


def test_agent_job_resumes_checkpoint_instead_of_restarting(tmp_path):
    FakeGateway.instances.clear()
    store = backend.Store(tmp_path)
    jid, _ = store.submit({'goal': 'resume demo', 'allow_external_model': True}, kind='agent_run')
    agent_dir = tmp_path / 'agent'
    agent_dir.mkdir(mode=0o700, exist_ok=True)
    state = {'version': 1, 'goal': 'resume demo', 'stage': 'developer',
             'plan': {'summary': 'already planned', 'steps': ['one']}, 'files': [],
             'checks': [], 'repairs': 0, 'review': None, 'events': []}
    checkpoint = agent_dir / (jid + '.json')
    checkpoint.write_text(json.dumps(state))
    os.chmod(checkpoint, 0o600)
    worker = backend.Worker(store, gateway_factory=FakeGateway)
    worker.start()
    end = time.monotonic() + 10
    while time.monotonic() < end and store.get(jid)['state'] not in backend.TERMINAL:
        time.sleep(.02)
    job = store.get(jid)
    worker.stop()
    assert job['state'] == 'done'
    assert job['result']['plan']['summary'] == 'already planned'
    # resume must not call the architect again
    assert FakeGateway.instances[-1].roles == ['developer', 'reviewer']
    store.close()


def test_agent_job_error_is_persisted_and_consultable(tmp_path):
    class Broken(FakeGateway):
        def complete(self, role, system, user):
            if role == 'architect':
                return 'not json at all', 'fake-model'
            return super().complete(role, system, user)

    store = backend.Store(tmp_path)
    worker = backend.Worker(store, gateway_factory=Broken)
    worker.start()
    jid, _ = store.submit({'goal': 'broken demo', 'allow_external_model': True}, kind='agent_run')
    end = time.monotonic() + 10
    while time.monotonic() < end and store.get(jid)['state'] not in backend.TERMINAL:
        time.sleep(.02)
    job = store.get(jid)
    worker.stop()
    assert job['state'] == 'failed' and 'JSON' in job['error']
    store.close()


def test_real_http_rejects_missing_consent_and_reports_executor_disabled(tmp_path):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    token = 'agent-test-token-' + 'x' * 32
    env = {**os.environ, 'VISION_BACKEND_TOKEN': token}
    proc = subprocess.Popen(
        [sys.executable, str(BACKEND_FILE), '--data-dir', str(tmp_path), '--port', str(port)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert 'listening' in proc.stdout.readline()
    try:
        def request(path, body=None):
            headers = {'Authorization': 'Bearer ' + token}
            data = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(f'http://127.0.0.1:{port}' + path, data=data, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

        assert request('/health')[1]['executor'] == 'disabled'
        version_status, version_data = request('/version')
        assert version_status == 200 and 'build' in version_data
        status, data = request('/jobs', {'kind': 'agent_run', 'payload': {'goal': 'demo'}})
        assert status == 400 and 'allow_external_model' in data['error']
        status, data = request('/jobs', {'kind': 'agent_run', 'payload': {'goal': 'demo', 'allow_external_model': False}})
        assert status == 400 and 'external' in data['error']
        status, data = request('/jobs', {'kind': 'execute', 'payload': {}})
        assert status == 400 and 'code execution is disabled' in data['error']
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        proc.stdout.close()
        proc.stderr.close()
