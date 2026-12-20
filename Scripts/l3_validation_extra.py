#!/usr/bin/env python3
"""Targeted FINAL VALIDATION items 6 (memory continuation) and 7 (multi-agent
on interrelated components) while the provider window is open. env: LIVE_BASE,
LIVE_TOKEN. Appends to docs/l3-validation-results.json."""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs' / 'l3-validation-results.json'
report = json.loads(OUT.read_text()) if OUT.exists() else {'at': time.time(), 'checks': {}}


def call(path, payload=None, method='GET'):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + TOKEN, 'User-Agent': 'curl/8.5.0',
        'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read()), None
    except Exception as e:
        return None, str(e)[:160]


def wait_job(job_id, patience=2100):
    misses = 0
    for _ in range(patience // 6):
        rec, err = call('/jobs/' + job_id)
        if err:
            misses += 1
            if misses > 10:
                return None, 'network unreachable'
            time.sleep(20)
            continue
        if rec.get('state') in ('done', 'failed', 'error', 'cancelled'):
            return rec, None
        time.sleep(6)
    return None, 'patience exhausted'


def run(payload, need_files=False, tries=3):
    """Submit and wait; when a storm window closes mid-run the engine returns a
    structured degraded result — retry after a cooldown to catch an open window."""
    last = (None, 'no attempt')
    for attempt in range(tries):
        job, err = call('/jobs', {'kind': 'autonomous_run', 'payload': payload}, method='POST')
        if err or not (job or {}).get('id'):
            last = (None, err or 'submit failed')
            time.sleep(60)
            continue
        rec, err = wait_job(job['id'])
        last = (rec, err)
        result = (rec or {}).get('result') or {}
        degraded = not (result.get('files') or (result.get('board') or {}).get('tasks'))
        if rec and rec.get('state') == 'done' and not (need_files and degraded):
            return rec, None
        if attempt < tries - 1:
            time.sleep(240)
    return last


def record(name, ok, detail, extra=None):
    report['checks'][name] = {'ok': ok, 'detail': detail}
    if extra:
        report['checks'][name].update(extra)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print('%-22s %s | %s' % (name, 'OK' if ok else '--', detail[:110]), flush=True)


base = {'allow_external_model': True, 'allow_trusted_execution': True,
        'build_kind': 'docker_context', 'project_id': 'memory-check'}

rec, err = run(dict(base, goal='Build a counter module in Python stdlib: a counter '
                              'module with increment and total functions plus stdlib '
                              'unittest tests. Record the naming decisions.'))
first = (rec or {}).get('result') or {}
record('memory_run1', (rec or {}).get('state') == 'done' and bool(first.get('files')),
       'state=%s | files %d | decisions %d' % ((rec or {}).get('state'),
                                               len(first.get('files') or []),
                                               len((first.get('decision_log') or []))))

rec, err = run(dict(base, goal='Continue the counter project: add a decrement function '
                              'with tests. Keep the existing increment and total '
                              'behaviour and naming decisions from the project memory.'), need_files=True)
second = (rec or {}).get('result') or {}
mem = second.get('memory') or {}
record('memory_run2_continuation',
       (rec or {}).get('state') == 'done' and bool(mem.get('decisions') or mem.get('checkpoints') or mem.get('history')),
       'state=%s | memory decisions %d | checkpoints %d | history %d | files %d' % (
           (rec or {}).get('state'), len(mem.get('decisions') or []),
           len(mem.get('checkpoints') or []), len(mem.get('history') or []),
           len(second.get('files') or [])),
       {'sample_decision': (mem.get('decisions') or [None])[0]})

rec, err = run(dict(base, goal='Build a metrics toolkit in Python stdlib with three '
                              'interrelated modules: storage (atomic JSON writes), '
                              'aggregator (daily summaries reading through storage) '
                              'and reporter (formatting summaries) plus stdlib unittest '
                              'tests. Modules communicate only through the storage '
                              'interface.', project_id='multi-check', parallel=3), need_files=True)
r = (rec or {}).get('result') or {}
board = r.get('board') or {}
tasks = board.get('tasks') or []
record('multi_agent_big_project',
       (rec or {}).get('state') == 'done' and len(tasks) >= 2 and bool(r.get('integrity')),
       'state=%s | tasks %d | done %d | parallel %s | files %d | green %d' % (
           (rec or {}).get('state'), len(tasks),
           sum(1 for t in tasks if t.get('status') == 'done'), board.get('parallel'),
           len(r.get('files') or []),
           sum(1 for outs in (r.get('verify') or {}).values() for o in outs if o.get('ok') is True)),
       {'integrity': r.get('integrity')})

print('done', flush=True)
