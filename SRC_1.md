# SOURCES 1 (gateway, read-only)

### backend/agent_workflow.py [1,215p]
```
#!/usr/bin/env python3
"""Opt-in, local Architect→Developer→static checks→Debugger→Reviewer.

Generated files are data only: no execution, no shell, no package installation.
This module does not expose an HTTP endpoint and is not a sandbox.
"""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model_router  # noqa: E402  (R5: role routing + model health)

BASE = 'https://blockrun.ai/api/v1'
ALLOWED_MODELS = frozenset({'nvidia/nemotron-3.5-lightning', 'nvidia/nemotron-3-super-120b'})
MAX_FILES, MAX_FILE_BYTES, MAX_TOTAL = 60, 80_000, 600_000
BATCH_THRESHOLD, BATCH_SIZE = 8, 2
json_only = 'Return only a valid JSON object, no markdown or comments.'


class WorkflowError(Exception): pass


class ModelOutputError(WorkflowError):
    """Model answered, but the content is unusable (bad JSON, truncated, oversized).
    Distinct from transport errors: worth one corrective retry."""


# cause-based classification: 'Model unavailable: TimeoutError' is TEMPORARY,
# 'Model unavailable: provider decommissioned' is PERMANENT (never retried)
_TRANSIENT_MARKERS = ('429', '524', '502', '503', '504', '520', '521', '522', '523',
                      'rate limit', 'timed out', 'timeouterror', 'timeout',
                      'connection', 'unreachable', 'getaddrinfo', 'name resolution',
                      'name or service not known', 'temporarily unavailable',
                      'temporary failure')


def is_transient_error(error):
    """True for TEMPORARY model/HTTP availability problems (429/524/5xx,
    timeouts like 'Model unavailable: TimeoutError'). These must reach the
    pause/retry machinery — never be converted into an ordinary task result.
    Canonical classifier shared by planning/intelligence/autonomous (case
    insensitive: TimeoutError, TIMEOUT, timed out all match)."""
    text = str(error).lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


MODEL_CALL_BUDGET = 420   # hard wall-clock per attempt: a slow-dribbling response
                          # defeats urllib's per-socket timeout (live evidence:
                          # repair calls hanging 20-30+ minutes)


def _open_with_budget(opener, req, call_timeout, budget):
    """HTTP read with BOTH a socket timeout and a wall-clock budget. urllib's
    timeout covers individual socket operations — a response that trickles
    bytes can extend past it indefinitely. On budget expiry raises TimeoutError
    (the existing transient-error machinery retries/rotates honestly)."""
    import concurrent.futures

    def _read():
        with opener.open(req, timeout=call_timeout) as response:
            return response.read(1_000_001)

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        return pool.submit(_read).result(timeout=budget)
    except concurrent.futures.TimeoutError as error:
        raise TimeoutError('Model unavailable: TimeoutError - model call exceeded %ds wall-clock budget' % budget) from error
    finally:
        pool.shutdown(wait=False)


def _complete_with_budget(gateway, role, system, user, budget=None):
    """gateway.complete under a HARD wall-clock budget.

    Live regression evidence: gateway.complete is the transport used by
    call_validated (planning's architect/generate/repair all go through it) and
    free keyless models can dribble bytes for 15-18 minutes without any socket
    timeout firing. The budget bounds ONE model call; on expiry it raises
    WorkflowError, which the existing retry/rotate machinery handles honestly.
    """
    import threading
    budget = MODEL_CALL_BUDGET if budget is None else budget
    result = {}

    def _target():
        try:
            result['value'] = gateway.complete(role, system, user)
        except BaseException as error:  # noqa: BLE001 - recorded, re-raised
            result['error'] = error

    worker = threading.Thread(target=_target, daemon=True)
    worker.start()
    worker.join(budget)
    if worker.is_alive():
        raise WorkflowError('Model unavailable: TimeoutError - model call exceeded wall-clock budget of %ds' % budget)
    if 'error' in result:
        raise result['error']
    return result['value']


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise WorkflowError('Provider redirect refused')


class FreeModelGateway:
    """Explicitly selected keyless provider; never loads API keys or payment headers."""
    def __init__(self, models=None, attempts=2, timeout=120):
        self.models = tuple(models or ('nvidia/nemotron-3.5-lightning', 'nvidia/nemotron-3-super-120b'))
        if not self.models or len(self.models)>2 or any(m not in ALLOWED_MODELS for m in self.models):
            raise WorkflowError('Only the explicitly allowlisted free models may be used')
        if attempts not in (1,2): raise WorkflowError('At most two attempts per model')
        self.attempts,self.timeout=attempts,timeout
        self.opener=urllib.request.build_opener(NoRedirect)
        self.verified=False
        self._rot=None  # legacy rotation removed: R5 routes by role with health fallback

    def _call_timeout(self, role):
        """Per-request timeout for a model call. Design-stage roles
        (architect/reviewer) run the LONGEST reasoning calls (live evidence:
        design 93s, review 130s, refine >150s per attempt) — they get the same
        generous budget as file generation, never the short one (job 234366f0
        died on a 120s timeout during refine_design)."""
        return self.timeout * 2

    def verify_free_prices(self):
        req=urllib.request.Request(BASE+'/models',headers={'Accept':'application/json'})
        try:
            with self.opener.open(req,timeout=self.timeout) as response:
                raw=response.read(1_000_001)
            if len(raw)>1_000_000: raise WorkflowError('Model catalog too large')
            data=json.loads(raw)
            info={m.get('id'):m.get('pricing') for m in data.get('data',[]) if isinstance(m,dict)}
            for name in self.models:
                price=info.get(name)
                if not isinstance(price,dict) or str(price.get('input')) not in ('0','0.0') or str(price.get('output')) not in ('0','0.0'):
                    raise WorkflowError('Model not confirmed free by provider catalog')
        except (urllib.error.URLError,ValueError,TypeError,KeyError) as error:
            raise WorkflowError('Cannot verify free model pricing') from error
        self.verified=True

    def complete(self, role, system, user):
        if not self.verified: self.verify_free_prices()
        if role not in ('architect','developer','debugger','reviewer',
                         'game_designer','engine_auditor','game_debugger','game_reviewer'):
            raise WorkflowError('Unknown role')
        if len(system)+len(user)>200_000: raise WorkflowError('Model context exceeds configured limit')
        last='unavailable'
        for model in model_router.HEALTH.order(role, self.models) or list(self.models):
            for attempt in range(self.attempts):
                if attempt: time.sleep(3*attempt)  # backoff: ride out transient 429/524 blips
                budget=16000 if role in ('developer','debugger') else 12000
                body={'model':model,'messages':[{'role':'system','content':system},{'role':'user','content':user}],
                      'stream':False,'max_tokens':budget}
                # Reasoning models otherwise spend most of the output budget on
                # reasoning_content and truncate the actual answer; 'low' keeps the
                # budget for content (verified against the provider catalog).
                body['reasoning_effort']='low'
                req=urllib.request.Request(BASE+'/chat/completions',data=json.dumps(body,ensure_ascii=False).encode(),
                    headers={'Content-Type':'application/json','Accept':'application/json'},method='POST')
                call_timeout=self._call_timeout(role)
                try:
                    started=time.time()
                    raw=_open_with_budget(self.opener,req,call_timeout,MODEL_CALL_BUDGET)
                    if len(raw)>1_000_000: raise WorkflowError('Model response too large')
                    parsed=json.loads(raw);choice=parsed['choices'][0];text=choice['message']['content']
                    model_router.HEALTH.mark_result(model, True, latency_ms=(time.time()-started)*1000)
                    _record_outcome(model, role, True, latency_ms=(time.time()-started)*1000)
                    served=parsed.get('model') if isinstance(parsed.get('model'),str) else ''
                    if choice.get('finish_reason') in ('length','max_tokens'):
                        raise ModelOutputError('Model response truncated at token budget')
                    if not isinstance(text,str) or not text.strip(): raise ModelOutputError('Model returned empty content')
                    if len(text)>180_000: raise ModelOutputError('Model output too large')
                    return text,(served[:200] or model)  # honest label: report the model the provider actually served
                except urllib.error.HTTPError as error:
                    last=f'HTTP {error.code}'
                    model_router.HEALTH.mark_result(model, False, error=last)
                    _record_outcome(model, role, False)
                    if error.code not in (429,502,503,504,520,521,522,523,524): raise WorkflowError(last) from error
                    if error.code == 429:
                        # Rate limit: honour Retry-After (bounded) before the next attempt.
                        try:
                            wait = float(error.headers.get('Retry-After', '') or 0)
                        except (ValueError, TypeError):
                            wait = 0
                        time.sleep(min(max(wait, 3 * (attempt + 1)), 45))
                        continue
                    time.sleep(2)  # brief pause before switching models on server-side failures
                    break  # server-side failure: switch model now, no point retrying it
                except (urllib.error.URLError,TimeoutError) as error:
                    last=type(error).__name__
                    model_router.HEALTH.mark_result(model, False, error=last)
                    _record_outcome(model, role, False)
                except (ValueError,KeyError,IndexError,TypeError) as error:
                    raise ModelOutputError('Malformed model response') from error
                if attempt+1<self.attempts:time.sleep(5)
        raise WorkflowError('Model unavailable: '+last)


def _record_outcome(model, role, ok, latency_ms=None):
    """Feed real call outcomes to Model Intelligence (never raises)."""
    try:
        import model_intelligence as _mi
        _mi.record_outcome(model, {'architect': 'architecture', 'developer': 'code',
```

### backend/model_router.py [1,$p]
```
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
```

### backend/model_intelligence.py [1,$p]
```
"""Advanced Model Intelligence (Level 3, block 6) — learned model selection.

Tracks per-(model, task_kind) quality from REAL outcomes:
  * every completed call reports ok/latency through `record_outcome`;
  * benchmark micro-tasks (see Scripts/benchmark_l3.py) seed comparable scores;
  * `rank_models` reorders the healthy model list for a given task kind.

Backward compatible by construction: with no recorded scores the ranking is a
stable no-op. Free models only — nothing paid is ever contacted. Scores persist
as JSON (atomic writes) so the knowledge survives restarts.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

TASK_KINDS = ('code', 'architecture', 'debug', 'review', 'design', 'general')
_MIN_SAMPLES = 3
_DEFAULT = {'ok': 0, 'fail': 0, 'score': 0.0, 'latency_ms': None, 'updated': None}

_LOCK = threading.Lock()
_STATE_PATH = os.environ.get('VISION_MODEL_SCORES')  # optional explicit path
_STATE = {}


def configure(path):
    global _STATE_PATH
    _STATE_PATH = str(path) if path else None
    _STATE.clear()


def _path():
    return Path(_STATE_PATH) if _STATE_PATH else None


def _load():
    global _STATE
    path = _path()
    if path and path.exists() and not _STATE:
        try:
            _STATE = json.loads(path.read_text())
        except (ValueError, OSError):
            _STATE = {}


def _flush():
    path = _path()
    if not path:
        return
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(_STATE, ensure_ascii=False))
    os.replace(tmp, path)


def record_outcome(model, task_kind, ok, latency_ms=None, error=None):
    """Record one real outcome. `error` classes are kept for audit only."""
    if task_kind not in TASK_KINDS:
        task_kind = 'general'
    with _LOCK:
        _load()
        key = '%s|%s' % (model, task_kind)
        entry = _STATE.setdefault(key, dict(_DEFAULT))
        if ok:
            entry['ok'] += 1
        else:
            entry['fail'] += 1
        total = entry['ok'] + entry['fail']
        # smoothed success rate with a mild prior so 1 lucky call doesn't dominate
        entry['score'] = round((entry['ok'] + 1.0) / (total + 2.0), 4)
        if latency_ms:
            prev = entry['latency_ms']
            entry['latency_ms'] = int(latency_ms) if not prev else int((prev + latency_ms) / 2)
        entry['updated'] = time.time()
        _flush()


def scores():
    with _LOCK:
        _load()
        return json.loads(json.dumps(_STATE))


def rank_models(models, task_kind='general'):
    """Reorder models for a task kind using recorded quality. Stable when
    there is not enough evidence (>= _MIN_SAMPLES outcomes required)."""
    if task_kind not in TASK_KINDS:
        task_kind = 'general'
    with _LOCK:
        _load()

        def key(model):
            entry = _STATE.get('%s|%s' % (model, task_kind)) or _STATE.get('%s|general' % model)
            if not entry or (entry['ok'] + entry['fail']) < _MIN_SAMPLES:
                return (1, 0.0)  # no evidence: keep original order (stable sort)
            return (0, -entry['score'])

        return sorted(models, key=key)


def summary():
    """Human-readable audit table for reports."""
    with _LOCK:
        _load()
        rows = []
        for key, entry in sorted(_STATE.items()):
            model, kind = key.split('|', 1)
            rows.append({'model': model, 'task_kind': kind, 'ok': entry['ok'],
                         'fail': entry['fail'], 'score': entry['score'],
                         'latency_ms': entry['latency_ms']})
        return rows


def micro_benchmark(models, complete_fn):
    """Run comparable micro-tasks through `complete_fn(model, kind, prompt) -> (ok, latency_ms)`
    and record outcomes. Used by the L3 benchmark; tiny on purpose."""
    prompts = [
        ('code', 'Write a Python function merge_ranges(intervals) that merges overlapping '
                 'integer intervals. Reply with code only.'),
        ('debug', 'This code fails: def mean(xs): return sum(xs)/len(xs) — it crashes on an '
                  'empty list. Reply with the fixed one-line function.'),
        ('architecture', 'A web shop needs catalog, cart, orders and payments. Name the 4 '
                         'components and one interface between them. Be brief.'),
        ('review', 'Review: passwords stored as plain text in users.json. List the top issue '
                   'and the fix. One sentence each.'),
    ]
    results = []
    for model in models:
        for kind, prompt in prompts:
            try:
                ok, latency = complete_fn(model, kind, prompt)
            except Exception as error:  # noqa: BLE001 — benchmark must not crash
                ok, latency = False, None
                results.append({'model': model, 'kind': kind, 'ok': False,
                                'error': str(error)[:120]})
            record_outcome(model, kind, ok, latency_ms=latency)
            results.append({'model': model, 'kind': kind, 'ok': ok, 'latency_ms': latency})
    return results
```

### usage grep
```
backend/creators.py:561:        review, model = self.gateway.complete('reviewer',
backend/creators.py:637:    studio = CreatorStudio(args.kind, aw.FreeModelGateway(), args.work_root)
backend/app_studio.py:105:        review, model = self.gateway.complete('reviewer',
backend/app_studio.py:271:    studio = AppStudio(aw.FreeModelGateway(), args.work_root)
backend/model_router.py:25:class HealthRegistry:
backend/model_router.py:91:            import model_intelligence as _mi
backend/model_router.py:101:HEALTH = HealthRegistry()
backend/model_router.py:131:class HealthProbeThread(threading.Thread):
backend/agent_workflow.py:22:import model_router  # noqa: E402  (R5: role routing + model health)
backend/agent_workflow.py:98:            result['value'] = gateway.complete(role, system, user)
backend/agent_workflow.py:117:class FreeModelGateway:
backend/agent_workflow.py:160:        for model in model_router.HEALTH.order(role, self.models) or list(self.models):
backend/agent_workflow.py:178:                    model_router.HEALTH.mark_result(model, True, latency_ms=(time.time()-started)*1000)
backend/agent_workflow.py:179:                    _record_outcome(model, role, True, latency_ms=(time.time()-started)*1000)
backend/agent_workflow.py:188:                    model_router.HEALTH.mark_result(model, False, error=last)
backend/agent_workflow.py:189:                    _record_outcome(model, role, False)
backend/agent_workflow.py:203:                    model_router.HEALTH.mark_result(model, False, error=last)
backend/agent_workflow.py:204:                    _record_outcome(model, role, False)
backend/agent_workflow.py:211:def _record_outcome(model, role, ok, latency_ms=None):
backend/agent_workflow.py:214:        import model_intelligence as _mi
backend/agent_workflow.py:581:    workflow=AgentWorkflow(FreeModelGateway(),args.checkpoint)
backend/vision_backend.py:619:        self.gateway_factory = gateway_factory  # tests inject a fake; production uses FreeModelGateway
backend/vision_backend.py:676:                    factory = self.gateway_factory or agent.FreeModelGateway
backend/vision_backend.py:690:                    gw_factory = self.gateway_factory or agent_mod.FreeModelGateway
backend/vision_backend.py:705:                    gw_factory = self.gateway_factory or agent_mod.FreeModelGateway
backend/vision_backend.py:714:                    gw_factory = self.gateway_factory or agent_mod.FreeModelGateway
backend/vision_backend.py:738:                    gw_factory = self.gateway_factory or agent_mod.FreeModelGateway
backend/vision_backend.py:879:        factory = self.gateway_factory or creators.aw.FreeModelGateway
backend/vision_backend.py:897:        factory = self.gateway_factory or agent.FreeModelGateway
backend/vision_backend.py:925:        factory = self.gateway_factory or agent.FreeModelGateway
backend/vision_backend.py:1040:            health = agent.model_router.HEALTH
backend/vision_backend.py:1158:                health = agent.model_router.HEALTH
backend/vision_backend.py:1283:                    agent.model_router.HEALTH.set_disabled(model, action == 'disable')
backend/vision_backend.py:1369:        import model_intelligence as _mi
backend/vision_backend.py:1386:        prober = load_agent_module().model_router.HealthProbeThread()
```
