"""ModelHub: multi-provider model gateway for the existing backend.

Same interface as agent_workflow.FreeModelGateway:
    complete(role, system, user) -> (text, served_model_label)
Without a models.json it reproduces the current behaviour (two free blockrun
models). Keys are read from environment variable NAMES only; the journal never
stores prompts or keys.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROLE_MAP = {
    'architect': 'planner', 'game_designer': 'planner',
    'developer': 'developer',
    'debugger': 'fixer', 'game_debugger': 'fixer',
    'reviewer': 'reviewer', 'engine_auditor': 'reviewer', 'game_reviewer': 'reviewer',
}
HUB_ROLES = ('planner', 'developer', 'fixer', 'reviewer')
MAX_CONTEXT = 200_000
_ENV_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$')

DEFAULT_CONFIG = {
    'providers': {'blockrun': {'base_url': 'https://blockrun.ai/api/v1', 'key_env': '',
                               'extra': {'reasoning_effort': 'low'}}},
    'models': {
        'fast': {'provider': 'blockrun', 'model': 'nvidia/nemotron-3.5-lightning', 'max_out': 16000},
        'strong': {'provider': 'blockrun', 'model': 'nvidia/nemotron-3-super-120b', 'max_out': 16000},
    },
    'roles': {'planner': ['strong', 'fast'], 'developer': ['strong', 'fast'],
              'fixer': ['strong', 'fast'], 'reviewer': ['fast', 'strong']},
}

COOL = {'rate': 30, 'timeout': 60, 'network': 60, 'server': 60, 'http': 300, 'refused': 300, 'output': 0}


def parse_config(raw):
    """Validate and normalise a config. Raises ValueError on any problem."""
    if not isinstance(raw, dict):
        raise ValueError('config must be an object')
    provs, models = raw.get('providers'), raw.get('models')
    if not isinstance(provs, dict) or not provs:
        raise ValueError('providers: non-empty object required')
    if not isinstance(models, dict) or not models:
        raise ValueError('models: non-empty object required')
    P = {}
    for n, p in provs.items():
        if not isinstance(p, dict):
            raise ValueError('provider %s must be an object' % n)
        url = p.get('base_url')
        if not isinstance(url, str) or not url.startswith(('http://', 'https://')):
            raise ValueError('provider %s: base_url must start with http:// or https://' % n)
        env = p.get('key_env') or ''
        if env and (not isinstance(env, str) or not _ENV_RE.match(env)):
            raise ValueError('provider %s: key_env must be an environment variable NAME, not a key' % n)
        extra = p.get('extra') or {}
        if not isinstance(extra, dict):
            raise ValueError('provider %s: extra must be an object' % n)
        P[str(n)] = {'base_url': url.rstrip('/'), 'key_env': env, 'extra': dict(extra)}
    M = {}
    for n, m in models.items():
        if not isinstance(m, dict) or m.get('provider') not in P:
            raise ValueError('model %s: unknown provider' % n)
        mid = m.get('model')
        if not isinstance(mid, str) or not mid.strip():
            raise ValueError('model %s: model id required' % n)
        mo = m.get('max_out', 8000)
        if isinstance(mo, bool) or not isinstance(mo, int):
            raise ValueError('model %s: max_out must be an integer' % n)
        M[str(n)] = {'provider': m['provider'], 'model': mid.strip(), 'max_out': max(256, min(mo, 64000))}
    roles = raw.get('roles') or {}
    if not isinstance(roles, dict):
        raise ValueError('roles must be an object')
    for r in roles:
        if r not in HUB_ROLES:
            raise ValueError('unknown role %s' % r)
    R = {}
    for r in HUB_ROLES:
        lst = roles.get(r)
        if lst is None:
            lst = list(M)
        if not isinstance(lst, list) or not lst or any(x not in M for x in lst):
            raise ValueError('roles.%s: non-empty list of known model names required' % r)
        R[r] = list(dict.fromkeys(lst))
    return {'providers': P, 'models': M, 'roles': R}


class _Fail(Exception):
    def __init__(self, kind, msg, transient=False, retry_after=0.0):
        super().__init__(msg)
        self.kind, self.msg, self.transient, self.retry_after = kind, msg, transient, retry_after


class ModelHub:
    def __init__(self, config_path=None, journal_path=None, env=None,
                 sleep=time.sleep, clock=time.time):
        import os
        self.config_path = Path(config_path) if config_path else None
        self.journal_path = Path(journal_path) if journal_path else None
        self.env = os.environ if env is None else env
        self.sleep, self.clock = sleep, clock
        self.config_error = None
        self._lock = threading.Lock()
        self._jl = threading.Lock()
        self._cfg = parse_config(DEFAULT_CONFIG)
        self._mtime = -1
        self._cool = {}
        if self.journal_path:
            self.journal_path.parent.mkdir(parents=True, exist_ok=True)
            with self._jl:
                con = sqlite3.connect(str(self.journal_path), timeout=10)
                try:
                    con.execute('CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY AUTOINCREMENT,'
                                ' ts REAL, call_id TEXT, role TEXT, hub_role TEXT, model_name TEXT,'
                                ' provider TEXT, model TEXT, served TEXT, ok INTEGER, kind TEXT,'
                                ' ms INTEGER, fallback INTEGER, chars_in INTEGER, chars_out INTEGER)')
                    con.commit()
                finally:
                    con.close()

    # ---- config (hot reload, keeps last good) ----
    def config(self):
        p = self.config_path
        if p is not None:
            try:
                m = p.stat().st_mtime_ns
            except OSError:
                m = None
            with self._lock:
                if m != self._mtime:
                    self._mtime = m
                    if m is None:
                        self._cfg = parse_config(DEFAULT_CONFIG)
                        self.config_error = None
                    else:
                        try:
                            self._cfg = parse_config(json.loads(p.read_text('utf-8')))
                            self.config_error = None
                        except (ValueError, OSError, TypeError, KeyError, AttributeError) as e:
                            self.config_error = ('%s: %s' % (type(e).__name__, e))[:300]
        with self._lock:
            return self._cfg

    # ---- routing ----
    def candidates(self, role, avoid=None):
        cfg = self.config()
        hub_role = ROLE_MAP.get(role, role if role in HUB_ROLES else 'developer')
        names = cfg['roles'][hub_role]
        now = self.clock()
        with self._lock:
            ready = [n for n in names if self._cool.get(n, 0) <= now]
        order = ready + [n for n in names if n not in ready]
        if avoid in order and len(order) > 1:
            order.remove(avoid)
            order.append(avoid)
        return order, cfg

    def cool(self, name, seconds):
        with self._lock:
            self._cool[name] = self.clock() + seconds

    def clear_cool(self, name):
        with self._lock:
            self._cool.pop(name, None)

    # ---- journal (no prompts, no keys) ----
    def log(self, call_id, role, hub_role, name, provider, model, served, ok, kind, ms, fallback, cin, cout):
        if not self.journal_path:
            return
        try:
            with self._jl:
                con = sqlite3.connect(str(self.journal_path), timeout=10)
                try:
                    con.execute('INSERT INTO usage(ts,call_id,role,hub_role,model_name,provider,model,served,'
                                'ok,kind,ms,fallback,chars_in,chars_out) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                (time.time(), call_id, role, hub_role, name, provider, model, served,
                                 int(ok), kind, int(ms), int(fallback), int(cin), int(cout)))
                    con.commit()
                finally:
                    con.close()
        except Exception:  # noqa: BLE001 - journal must never break a model call
            pass

    def journal(self, limit=100):
        if not self.journal_path:
            return []
        with self._jl:
            con = sqlite3.connect(str(self.journal_path), timeout=10)
            con.row_factory = sqlite3.Row
            try:
                rows = con.execute('SELECT * FROM usage ORDER BY id DESC LIMIT ?', (int(limit),)).fetchall()
                return [dict(r) for r in rows]
            finally:
                con.close()

    def summary(self):
        if not self.journal_path:
            return []
        with self._jl:
            con = sqlite3.connect(str(self.journal_path), timeout=10)
            con.row_factory = sqlite3.Row
            try:
                rows = con.execute('SELECT model_name, provider, model, COUNT(*) AS calls, SUM(ok) AS ok,'
                                   ' CAST(AVG(ms) AS INTEGER) AS avg_ms FROM usage'
                                   ' GROUP BY model_name ORDER BY calls DESC').fetchall()
                return [dict(r) for r in rows]
            finally:
                con.close()

    def gateway(self, aw, **kw):
        return HubGateway(self, aw, **kw)


class HubGateway:
    """Drop-in replacement for FreeModelGateway (one instance per job)."""
    verified = True

    def __init__(self, hub, aw, attempts=2, timeout=240, budget=None):
        self.hub, self.aw = hub, aw
        self.attempts = max(1, int(attempts))
        self.timeout = timeout
        self.budget = aw.MODEL_CALL_BUDGET if budget is None else budget
        self.opener = urllib.request.build_opener(aw.NoRedirect)
        self.last_by_role = {}
        self.models = ()  # compatibility attribute

    def verify_free_prices(self):
        self.verified = True

    def _request(self, prov, spec, key, hub_role, system, user):
        aw = self.aw
        cap = 16000 if hub_role in ('developer', 'fixer') else 12000
        body = {'model': spec['model'],
                'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
                'stream': False, 'max_tokens': min(spec['max_out'], cap)}
        for k, v in prov['extra'].items():
            body.setdefault(k, v)
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
        if key:
            headers['Authorization'] = 'Bearer ' + key
        req = urllib.request.Request(prov['base_url'] + '/chat/completions',
                                     data=json.dumps(body, ensure_ascii=False).encode(),
                                     headers=headers, method='POST')
        try:
            raw = aw._open_with_budget(self.opener, req, self.timeout, self.budget)
        except urllib.error.HTTPError as e:
            code = e.code
            if code == 429:
                try:
                    ra = min(float(e.headers.get('Retry-After', '') or 0), 300)
                except (ValueError, TypeError):
                    ra = 0.0
                raise _Fail('rate', 'HTTP 429', True, ra)
            if code in (500, 502, 503, 504, 520, 521, 522, 523, 524):
                raise _Fail('server', 'HTTP %d' % code, True)
            raise _Fail('http', 'HTTP %d' % code)
        except TimeoutError:
            raise _Fail('timeout', 'TimeoutError (timeout)', True)
        except urllib.error.URLError as e:
            if isinstance(e.reason, TimeoutError):
                raise _Fail('timeout', 'TimeoutError (timeout)', True)
            raise _Fail('network', 'connection error: %s' % type(e.reason).__name__, True)
        except aw.WorkflowError as e:
            raise _Fail('refused', str(e)[:100])
        except OSError as e:
            raise _Fail('network', 'connection error: %s' % type(e).__name__, True)
        if len(raw) > 1_000_000:
            raise _Fail('output', 'Model response too large')
        try:
            parsed = json.loads(raw)
            choice = parsed['choices'][0]
            text = choice['message']['content']
            finish = choice.get('finish_reason')
            served = parsed.get('model') if isinstance(parsed.get('model'), str) else ''
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise _Fail('output', 'Malformed model response')
        if finish in ('length', 'max_tokens'):
            raise _Fail('output', 'Model response truncated at token budget')
        if not isinstance(text, str) or not text.strip():
            raise _Fail('output', 'Model returned empty content')
        if len(text) > 180_000:
            raise _Fail('output', 'Model output too large')
        return text, served[:200]

    def complete(self, role, system, user):
        aw, hub = self.aw, self.hub
        hub_role = ROLE_MAP.get(role)
        if hub_role is None:
            raise aw.WorkflowError('Unknown role')
        if len(system) + len(user) > MAX_CONTEXT:
            raise aw.WorkflowError('Model context exceeds configured limit')
        avoid = self.last_by_role.get('developer') if hub_role == 'reviewer' else None
        names, cfg = hub.candidates(role, avoid)
        call_id = uuid.uuid4().hex[:12]
        cin = len(system) + len(user)
        transient = out_err = last_err = None
        tried = 0
        for pos, name in enumerate(names):
            spec = cfg['models'][name]
            pname = spec['provider']
            prov = cfg['providers'][pname]
            key = ''
            if prov['key_env']:
                key = str(hub.env.get(prov['key_env']) or '').strip()
                if not key:
                    hub.log(call_id, role, hub_role, name, pname, spec['model'], '', 0, 'nokey', 0, pos, cin, 0)
                    continue
            tried += 1
            wait = 0
            for attempt in range(self.attempts):
                if wait:
                    hub.sleep(wait)
                    wait = 0
                t0 = time.time()
                try:
                    text, served = self._request(prov, spec, key, hub_role, system, user)
                except _Fail as f:
                    ms = (time.time() - t0) * 1000
                    hub.log(call_id, role, hub_role, name, pname, spec['model'], '', 0, f.kind, ms, pos, cin, 0)
                    if f.kind == 'output':
                        out_err = f.msg
                    elif f.transient:
                        transient = f.msg
                    else:
                        last_err = f.msg
                    cool = COOL.get(f.kind, 0)
                    if f.kind == 'rate':
                        cool = max(cool, f.retry_after)
                    if f.kind == 'http' and f.msg in ('HTTP 401', 'HTTP 403'):
                        cool = 600
                    if cool:
                        hub.cool(name, cool)
                    if f.kind == 'rate' and attempt + 1 < self.attempts:
                        wait = min(max(f.retry_after, 3 * (attempt + 1)), 45)
                        continue
                    if f.kind in ('timeout', 'network') and attempt + 1 < self.attempts:
                        wait = 5
                        continue
                    if f.kind == 'server':
                        hub.sleep(2)
                    break
                ms = (time.time() - t0) * 1000
                hub.log(call_id, role, hub_role, name, pname, spec['model'], served, 1, 'ok', ms, pos, cin, len(text))
                hub.clear_cool(name)
                self.last_by_role[hub_role] = name
                return text, (served or spec['model'])
        if transient:
            raise aw.WorkflowError('Model unavailable: ' + transient)
        if out_err:
            raise aw.ModelOutputError(out_err)
        if last_err:
            raise aw.WorkflowError('Model unavailable: ' + last_err)
        if not tried:
            raise aw.WorkflowError('No model available: API key is not configured for role ' + hub_role)
        raise aw.WorkflowError('Model unavailable: no models configured')
