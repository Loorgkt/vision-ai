"""Computer Control module 6: safety gates for web_control (SSRF, destructive
actions, consent, bounded vocabulary) and session logging."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wc = load('web_control_t', 'backend/web_control.py')


class FakeDriver:
    calls = []

    def navigate(self, url):
        self.calls.append(('navigate', url))
        return {'ok': True, 'url': url, 'title': 'Example'}

    def click(self, target):
        self.calls.append(('click', target))
        return {'ok': True}

    def type(self, target, text):
        self.calls.append(('type', target, text))
        return {'ok': True}

    def press(self, key):
        self.calls.append(('press', key))
        return {'ok': True}

    def read_text(self, target):
        self.calls.append(('read_text', target))
        return {'ok': True, 'text': 'hello world'}

    def screenshot(self):
        self.calls.append(('screenshot',))
        return {'ok': True, 'png_b64': 'AAA'}

    def wait(self, seconds):
        self.calls.append(('wait', seconds))
        return {'ok': True}

    def close(self):
        self.calls.append(('close',))
        return {'ok': True}


def session(actions, **kw):
    FakeDriver.calls = []
    return wc.run_session(actions, driver_factory=FakeDriver,
                          allow_browser_control=kw.pop('allow_browser_control', True), **kw)


def test_consent_required():
    with pytest.raises(wc.ControlError, match='consent'):
        wc.run_session([{'act': 'navigate', 'target': 'https://example.com'}],
                       driver_factory=FakeDriver, allow_browser_control=False)


def test_url_scheme_gate():
    for url in ('file:///etc/passwd', 'ftp://example.com', 'javascript:alert(1)', 'data:text/html,x'):
        with pytest.raises(wc.ControlError):
            session([{'act': 'navigate', 'target': url}])


def test_private_targets_refused():
    for url in ('http://127.0.0.1/admin', 'http://10.0.0.5/', 'http://192.168.1.1/',
                'http://169.254.169.254/latest/meta-data/', 'http://[::1]/',
                'http://localhost:8080/', 'http://router.local/'):
        with pytest.raises(wc.ControlError):
            session([{'act': 'navigate', 'target': url}])


def test_dns_rebinding_guard(monkeypatch):
    import socket
    monkeypatch.setattr(socket, 'getaddrinfo',
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 0))])
    with pytest.raises(wc.ControlError, match='private'):
        session([{'act': 'navigate', 'target': 'http://evil.example.com/'}])


def test_destructive_actions_need_confirmation():
    with pytest.raises(wc.ControlError, match='destructive'):
        session([{'act': 'click', 'target': '#delete-account'}])
    with pytest.raises(wc.ControlError, match='destructive'):
        session([{'act': 'type', 'target': 'input[name=purchase]', 'text': '1'}])
    result = session([{'act': 'click', 'target': '#delete-account', 'confirm': True}])
    assert result['ok']
    assert result['log'][0]['confirm'] is True


def test_vocabulary_is_bounded_no_js_eval():
    assert 'evaluate' not in wc.ACTIONS and 'eval' not in wc.ACTIONS
    with pytest.raises(wc.ControlError, match='unsupported'):
        session([{'act': 'evaluate', 'target': 'alert(1)'}])


def test_action_limits():
    with pytest.raises(wc.ControlError):
        session([])
    with pytest.raises(wc.ControlError):
        session([{'act': 'wait', 'text': '1'}] * (wc.MAX_ACTIONS + 1))


def test_session_logs_every_action():
    result = session([
        {'act': 'navigate', 'target': 'https://example.com'},
        {'act': 'read_text', 'target': 'h1'},
        {'act': 'click', 'target': '#next'},
        {'act': 'close'},
    ])
    assert result['ok'] and result['error'] is None
    kinds = [e['act'] for e in result['log']]
    assert kinds == ['navigate', 'read_text', 'click', 'close']
    assert result['log'][0]['result']['title'] == 'Example'
    assert ('close',) in FakeDriver.calls


def test_driver_failure_is_reported_honestly():
    class Boom(FakeDriver):
        def click(self, target):
            raise RuntimeError('selector not found: %s' % target)

    result = wc.run_session([{'act': 'navigate', 'target': 'https://example.com'},
                             {'act': 'click', 'target': '#x'}],
                            driver_factory=Boom, allow_browser_control=True)
    assert result['ok'] is False
    assert 'selector not found' in result['error']
    assert result['log'][-1]['act'] == 'error'
