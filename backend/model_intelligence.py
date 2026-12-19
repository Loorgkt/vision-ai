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
