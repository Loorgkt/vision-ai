#!/usr/bin/env python3
"""LIVE acceptance battery for the Autonomous Engineer (unified cycle).

Runs ONE real autonomous_run job against the deployed backend: the planning
engine must plan and execute, tests must really run, quality checks must land,
a build artifact must come back, and the shared journal must cover every stage.
Requires env: LIVE_BASE, LIVE_TOKEN."""
import base64
import json
import os
import sys
import tarfile
import time
import urllib.request
from io import BytesIO

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
RESULTS = []

GOAL = ('Build a small notes web app in Python stdlib only: a notes storage module '
        '(JSON file persistence), a validation module, an HTTP API module using '
        'http.server, a static index.html frontend, and stdlib unittest tests for '
        'EVERY module. Use json module APIs correctly. Break the work into at least '
        '6 small tasks with dependencies.')


def record(name, ok, detail=''):
    RESULTS.append((name, ok, detail))
    print('%s %s :: %s' % ('PASS' if ok else 'FAIL', name, detail), flush=True)


def call(path, payload=None, method='GET'):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + TOKEN, 'User-Agent': 'curl/8.5.0',
        'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read()), None
    except urllib.error.HTTPError as e:
        return None, 'HTTP %s: %s' % (e.code, e.read().decode()[:200])


# ---- one full autonomous cycle (with storm cooldowns) ----
result, state, error = {}, 'none', ''
for attempt in range(3):
    job, err = call('/jobs', {'kind': 'autonomous_run', 'payload': {
        'goal': GOAL, 'allow_external_model': True, 'allow_trusted_execution': True,
        'build_kind': 'auto'}}, method='POST')
    if err or not (job or {}).get('id'):
        record('autonomous_submits', False, 'err=%s' % err)
        break
    jid = job['id']
    for _ in range(120):
        obj, err = call('/jobs/' + jid)
        state = (obj or {}).get('state')
        if state in ('done', 'failed', 'error', 'cancelled'):
            result = obj or {}
            break
        time.sleep(6)
    error = str(result.get('error') or '')
    if state != 'failed' or 'Model unavailable' not in error:
        break
    print('... model storm (429), cooldown 300s before retry', flush=True)
    time.sleep(300)

record('autonomous_cycle_completes', state == 'done', 'state=%s error=%s' % (state, error[:100]))
res = result.get('result') or {}
journal = res.get('journal') or []
board = res.get('board') or {}
tasks = board.get('tasks') or []

# ---- planning engine actually planned ----
record('planning_produced_tasks', len(tasks) >= 6, 'tasks=%d ids=%s' % (len(tasks), [t['id'] for t in tasks][:8]))

# ---- work executed with real verification ----
counts = res.get('status_counts') or {}
green = sum(1 for outs in (res.get('verify') or {}).values()
            for o in outs if o.get('spec') == 'tests' and o.get('ok') is True)
record('execution_verified', counts.get('done', 0) >= 1 and green >= 1,
       'counts=%s green_tests=%d' % (counts, green))

# ---- quality engine step in the journal ----
qstep = next((e for e in journal if e['phase'] == 'quality'), {})
record('quality_step_present', bool(qstep), 'detail=%s' % qstep.get('detail', '')[:60])

# ---- build step produced a real artifact ----
build = res.get('build') or {}
art = build.get('artifact') or {}
files = set()
try:
    with tarfile.open(fileobj=BytesIO(base64.b64decode(art.get('b64', '')))) as tar:
        files = {m.name for m in tar.getmembers()}
except Exception:
    pass
record('build_artifact_real', bool(art.get('b64')) and len(files) >= 3 and
       ('index.html' in files or 'Dockerfile' in files),
       'artifact=%s files=%s' % (art.get('name'), sorted(files)[:6]))

# ---- knowledge reached the developer ----
kstep = next((e for e in journal if e['phase'] == 'knowledge'), {})
gen_steps = [e for e in journal if e.get('phase') == 'plan-engine' and 'generate' in str(e.get('detail'))]
record('knowledge_in_cycle', bool(kstep) and bool(kstep.get('hits')), 'hits=%s' % kstep.get('hits'))
record('journal_covers_all_stages',
       {'knowledge', 'plan-engine', 'quality', 'build', 'finish'} <= {e['phase'] for e in journal},
       'phases=%s' % sorted({e['phase'] for e in journal}))

# ---- honesty: ok flag matches the real board state ----
ok_flag = res.get('ok')
honest = (ok_flag is True and counts.get('failed', 0) == 0 and counts.get('pending', 0) == 0) or \
         (ok_flag is False and (counts.get('failed', 0) > 0 or counts.get('pending', 0) > 0
                                or not art.get('b64')))
record('ok_flag_is_honest', bool(honest), 'ok=%s counts=%s' % (ok_flag, counts))

passed = sum(1 for _, ok, _ in RESULTS if ok)
print('SUMMARY %d/%d' % (passed, len(RESULTS)), flush=True)
sys.exit(0 if passed == len(RESULTS) else 1)
