"""R5: model routing and health for the free model catalog.

Routing: simple roles (chat, review) prefer the fast model, heavy roles
(architecture, code, repair) prefer the powerful one; the other tier is always
the fallback order. Health: every real call outcome feeds the registry, a
probe thread re-checks availability, an operator can disable a dead provider
model outright (it is then skipped everywhere with an honest status).
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

CATALOG = {
    'nvidia/nemotron-3.5-lightning': {'tier': 'fast', 'label': 'Nemotron 3.5 Lightning (быстрая)'},
    'nvidia/nemotron-3-super-120b': {'tier': 'powerful', 'label': 'Nemotron 3 Super 120B (мощная)'},
}
ROLE_TIER = {'architect': 'powerful', 'developer': 'powerful', 'debugger': 'powerful',
             'reviewer': 'fast', 'chat': 'fast', 'analysis': 'powerful'}


class HealthRegistry:
    """Process-wide model health: call outcomes, probes, operator disable/enable."""

    def __init__(self):
        self._lock = threading.Lock()
        self._state = {m: {'healthy': True, 'disabled': False, 'last_ok': None,
                           'last_error': None, 'latency_ms': None, 'checks': 0}
                       for m in CATALOG}

    def reset(self):
        with self._lock:
            for s in self._state.values():
                s.update({'healthy': True, 'disabled': False, 'last_ok': None,
                          'last_error': None, 'latency_ms': None, 'checks': 0})

    def snapshot(self):
        with self._lock:
            out = {}
            for m, s in self._state.items():
                entry = dict(s)
                entry['tier'] = CATALOG[m]['tier']
                entry['label'] = CATALOG[m]['label']
                out[m] = entry
            return out

    def mark_result(self, model, ok, latency_ms=None, error=None):
        if model not in self._state:
            return
        with self._lock:
            s = self._state[model]
            s['checks'] += 1
            if ok:
                s['healthy'] = True
                s['last_ok'] = time.time()
                s['last_error'] = None
                if latency_ms is not None:
                    s['latency_ms'] = int(latency_ms)
            else:
                s['healthy'] = False
                s['last_error'] = str(error)[:200]

    def set_disabled(self, model, disabled):
        if model not in self._state:
            raise ValueError('Unknown model')
        with self._lock:
            self._state[model]['disabled'] = bool(disabled)

    def order(self, role, models):
        """Enabled models for a role: preferred healthy tier first, then the rest."""
        available = [m for m in models if m in CATALOG and not self._state[m]['disabled']]
        want = ROLE_TIER.get(role, 'fast')

        def rank(m):
            s = self._state[m]
            tier = 0 if CATALOG[m]['tier'] == want else 1
            health = 0 if s['healthy'] else 1
            learned = self._learned(m, role)
            return (health, tier, learned, -(s['last_ok'] or 0))

        return sorted(available, key=rank)

    @staticmethod
    def _learned(model, role):
        """Model Intelligence tiebreak: same-tier models with proven scores go
        first; unknown models keep their position (0.0)."""
        try:
            import model_intelligence as _mi
            kind = {'architect': 'architecture', 'developer': 'code', 'debugger': 'debug',
                    'reviewer': 'review', 'game_designer': 'design'}.get(role, 'general')
            ranked = _mi.rank_models([model], kind)
            entry = _mi.scores().get('%s|%s' % (model, kind)) or _mi.scores().get('%s|general' % model)
            return -entry['score'] if entry and (entry['ok'] + entry['fail']) >= 3 else 0.0
        except Exception:
            return 0.0


HEALTH = HealthRegistry()


def probe(model, api_base='https://blockrun.ai/api/v1', timeout=25):
    """One minimal completion against the model; feeds the health registry."""
    body = json.dumps({'model': model, 'messages': [{'role': 'user', 'content': 'ping'}],
                       'max_tokens': 4, 'stream': False}).encode()
    req = urllib.request.Request(api_base + '/chat/completions', data=body, method='POST',
                                 headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read(200_000)
        json.loads(raw)
        latency = (time.time() - started) * 1000
        HEALTH.mark_result(model, True, latency_ms=latency)
        return True, latency, None
    except Exception as error:  # noqa: BLE001 - honest status for any failure
        HEALTH.mark_result(model, False, error='%s: %s' % (type(error).__name__, error))
        return False, None, '%s: %s' % (type(error).__name__, error)


def probe_all(api_base='https://blockrun.ai/api/v1'):
    results = {}
    for model in CATALOG:
        ok, latency, error = probe(model, api_base)
        results[model] = {'ok': ok, 'latency_ms': latency, 'error': error}
    return results


class HealthProbeThread(threading.Thread):
    """Periodic availability probe; never raises, stops on demand."""

    def __init__(self, interval=600, api_base='https://blockrun.ai/api/v1'):
        super().__init__(daemon=True, name='model-health-probe')
        self.interval = interval
        self.api_base = api_base
        self._stop = threading.Event()

    def run(self):
        while not self._stop.is_set():
            try:
                probe_all(self.api_base)
            except Exception:  # noqa: BLE001
                pass
            self._stop.wait(self.interval)

    def stop(self):
        self._stop.set()
