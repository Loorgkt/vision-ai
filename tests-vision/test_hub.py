import copy
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (ROOT, os.path.join(ROOT, 'backend')):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import agent_workflow as aw  # noqa: E402
from vision import hub as hubmod  # noqa: E402


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, data, headers=()):
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        body = json.loads(self.rfile.read(n) or b'{}')
        seg = self.path.strip('/').split('/')[0]
        self.server.log.append({'seg': seg, 'auth': self.headers.get('Authorization', ''),
                                'model': body.get('model'), 'max_tokens': body.get('max_tokens')})

        def ok(finish='stop'):
            return json.dumps({'model': 'served-' + str(body.get('model')),
                               'choices': [{'message': {'content': 'hello'}, 'finish_reason': finish}]}).encode()
        try:
            if seg == 'ok':
                self._send(200, ok())
            elif seg == 'rate':
                self._send(429, b'{}', [('Retry-After', '0')])
            elif seg == 'srv':
                self._send(503, b'{}')
            elif seg == 'auth':
                self._send(401, b'{}')
            elif seg == 'trunc':
                self._send(200, ok('length'))
            elif seg == 'junk':
                self._send(200, b'not json')
            elif seg == 'slow':
                time.sleep(1.0)
                self._send(200, ok())
            else:
                self._send(404, b'{}')
        except OSError:
            pass


@pytest.fixture()
def srv():
    s = ThreadingHTTPServer(('127.0.0.1', 0), H)
    s.daemon_threads = True
    s.log = []
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def build_cfg(srv, spec):
    base = 'http://127.0.0.1:%d' % srv.server_port
    return {'providers': {n: {'base_url': '%s/%s' % (base, seg), 'key_env': k} for n, seg, k in spec},
            'models': {n: {'provider': n, 'model': 'm_' + n, 'max_out': 1000} for n, _, _ in spec},
            'roles': {r: [n for n, _, _ in spec] for r in ('planner', 'developer', 'fixer', 'reviewer')}}


def make(tmp_path, srv, spec, env=None, timeout=3):
    path = tmp_path / 'models.json'
    path.write_text(json.dumps(build_cfg(srv, spec)))
    sleeps = []
    hub = hubmod.ModelHub(config_path=path, journal_path=tmp_path / 'usage.db',
                          env={'KEY': 'k123'} if env is None else env, sleep=sleeps.append)
    return hub, hub.gateway(aw, attempts=2, timeout=timeout, budget=10), sleeps, path


def touch(path, k):
    os.utime(path, ns=(k * 10 ** 9, k * 10 ** 9))


def test_default_config_reproduces_old_routing():
    hub = hubmod.ModelHub()
    assert hub.candidates('developer')[0][0] == 'strong'
    assert hub.candidates('architect')[0][0] == 'strong'
    assert hub.candidates('debugger')[0][0] == 'strong'
    assert hub.candidates('reviewer')[0][0] == 'fast'
    assert hub.config()['models']['strong']['model'] == 'nvidia/nemotron-3-super-120b'


def _bad_url(c): c['providers']['blockrun']['base_url'] = 'ftp://x'
def _real_key(c): c['providers']['blockrun']['key_env'] = 'sk-abc123-REAL'
def _bad_provider(c): c['models']['fast']['provider'] = 'nope'
def _bad_role_model(c): c['roles']['developer'] = ['nope']
def _bad_role_name(c): c['roles']['wizard'] = ['fast']
def _empty_list(c): c['roles']['planner'] = []


@pytest.mark.parametrize('mutate', [_bad_url, _real_key, _bad_provider, _bad_role_model, _bad_role_name, _empty_list])
def test_parse_config_rejects_bad(mutate):
    cfg = copy.deepcopy(hubmod.DEFAULT_CONFIG)
    mutate(cfg)
    with pytest.raises(ValueError):
        hubmod.parse_config(cfg)


def test_ok_call_journal_has_no_secrets(tmp_path, srv):
    hub, gw, _, _ = make(tmp_path, srv, [('ok', 'ok', 'KEY')])
    text, model = gw.complete('developer', 'SECRETPROMPT-sys', 'SECRETPROMPT-usr')
    assert text == 'hello' and model == 'served-m_ok'
    assert srv.log[0]['auth'] == 'Bearer k123'
    assert srv.log[0]['max_tokens'] == 1000
    rows = hub.journal()
    assert len(rows) == 1 and rows[0]['ok'] == 1 and rows[0]['role'] == 'developer'
    assert hub.summary()[0]['calls'] == 1
    raw = (tmp_path / 'usage.db').read_bytes()
    assert b'k123' not in raw and b'SECRETPROMPT' not in raw


def test_fallback_chain_rate_then_server_then_ok(tmp_path, srv):
    hub, gw, sleeps, _ = make(tmp_path, srv, [('a', 'rate', ''), ('b', 'srv', ''), ('c', 'ok', '')])
    text, model = gw.complete('architect', 's', 'u')
    assert model == 'served-m_c'
    assert [x['seg'] for x in srv.log] == ['rate', 'rate', 'srv', 'ok']
    assert sleeps == [3, 2]
    rows = hub.journal()
    assert len(rows) == 4 and rows[0]['ok'] == 1 and rows[0]['fallback'] == 2
    assert rows[0]['role'] == 'architect' and rows[0]['hub_role'] == 'planner'


def test_auth_errors_are_not_transient(tmp_path, srv):
    _, gw, _, _ = make(tmp_path, srv, [('x', 'auth', ''), ('y', 'auth', '')])
    with pytest.raises(aw.WorkflowError) as e:
        gw.complete('developer', 's', 'u')
    assert 'HTTP 401' in str(e.value) and not aw.is_transient_error(e.value)


def test_all_rate_limited_is_transient(tmp_path, srv):
    _, gw, _, _ = make(tmp_path, srv, [('a', 'rate', ''), ('b', 'srv', '')])
    with pytest.raises(aw.WorkflowError) as e:
        gw.complete('developer', 's', 'u')
    assert aw.is_transient_error(e.value)


@pytest.mark.parametrize('seg', ['trunc', 'junk'])
def test_bad_output_raises_model_output_error(tmp_path, srv, seg):
    _, gw, _, _ = make(tmp_path, srv, [('t', seg, '')])
    with pytest.raises(aw.ModelOutputError):
        gw.complete('developer', 's', 'u')


def test_missing_key_is_skipped_without_request(tmp_path, srv):
    hub, gw, _, _ = make(tmp_path, srv, [('k', 'ok', 'MISSING_KEY'), ('o', 'ok', '')], env={})
    assert gw.complete('developer', 's', 'u')[1] == 'served-m_o'
    assert len(srv.log) == 1
    assert 'nokey' in [r['kind'] for r in hub.journal()]


def test_timeout_then_fallback(tmp_path, srv):
    hub, gw, sleeps, _ = make(tmp_path, srv, [('s', 'slow', ''), ('o', 'ok', '')], timeout=0.3)
    assert gw.complete('developer', 's', 'u')[1] == 'served-m_o'
    assert 5 in sleeps
    assert 'timeout' in [r['kind'] for r in hub.journal()]


def test_unknown_role(tmp_path, srv):
    _, gw, _, _ = make(tmp_path, srv, [('o', 'ok', '')])
    with pytest.raises(aw.WorkflowError, match='Unknown role'):
        gw.complete('wizard', 's', 'u')


def test_hot_reload_keeps_last_good(tmp_path, srv):
    hub, gw, _, path = make(tmp_path, srv, [('ok', 'ok', '')])
    assert gw.complete('developer', 's', 'u')[1] == 'served-m_ok'
    path.write_text('{broken')
    touch(path, 1)
    assert hub.config()['models']['ok']['model'] == 'm_ok'
    assert hub.config_error
    assert gw.complete('developer', 's', 'u')[1] == 'served-m_ok'
    path.write_text(json.dumps(build_cfg(srv, [('ok2', 'ok', '')])))
    touch(path, 2)
    assert gw.complete('developer', 's', 'u')[1] == 'served-m_ok2'
    assert hub.config_error is None


def test_reviewer_avoids_developer_model(tmp_path, srv):
    _, gw, _, _ = make(tmp_path, srv, [('a', 'ok', ''), ('b', 'ok', '')])
    assert gw.complete('developer', 's', 'u')[1] == 'served-m_a'
    assert gw.complete('reviewer', 's', 'u')[1] == 'served-m_b'
    assert [x['model'] for x in srv.log] == ['m_a', 'm_b']


def test_failed_model_cools_down(tmp_path, srv):
    hub, gw, _, _ = make(tmp_path, srv, [('a', 'rate', ''), ('b', 'ok', '')])
    assert gw.complete('developer', 's', 'u')[1] == 'served-m_b'
    assert hub.candidates('developer')[0] == ['b', 'a']
