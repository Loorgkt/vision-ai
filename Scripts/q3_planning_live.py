#!/usr/bin/env python3
"""Live acceptance for Planning Engine (module 3).

A. plan_run on a goal that decomposes into >= 12 tasks — board executes to
   done with per-task real verification (unittest in the sandbox).
B. The final project passes general checks (quality_run).
C. Resume: the same board re-submitted continues without re-planning or
   re-generating done tasks.
"""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

BASE = os.environ['LIVE_BASE']
TOKEN = os.environ['LIVE_TOKEN']
REPORT = Path('/home/user/q3_planning_live_report.json')
results = []


def record(name, ok, note=''):
    results.append({'id': name, 'ok': bool(ok), 'note': str(note)[:300]})
    print(('PASS' if ok else 'FAIL'), name, '::', str(note)[:220], flush=True)


def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + TOKEN, 'Content-Type': 'application/json',
        'User-Agent': 'curl/8.5.0'})
    try:
        with urllib.request.urlopen(r, timeout=90) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def wait_job(job_id, budget=3600):
    for _ in range(budget // 6):
        status, body = req('GET', '/jobs/%s' % job_id)
        rec = body if 'state' in body else body.get('job', body)
        if rec.get('state') in ('done', 'failed', 'cancelled'):
            return rec
        time.sleep(6)
    return {'state': 'timeout'}


GOAL = ('Build a small but complete task-manager product in Python stdlib only: '
        'a storage module (JSON file persistence), a validation module, a CLI entry point, '
        'an HTTP API module (http.server), a static index.html frontend, and stdlib unittest '
        'tests for EVERY module. Break the work into AT LEAST 12 small tasks with '
        'dependencies between them. Each task lists exactly the files it adds.')

result = {}
job = {}
for attempt in range(3):
    status, body = req('POST', '/jobs', {'kind': 'plan_run', 'payload': {
        'goal': GOAL, 'allow_external_model': True, 'allow_trusted_execution': True}})
    job = wait_job(body.get('id', '')) if status in (200, 202) else {'state': 'submit-%s' % status}
    if job.get('state') != 'failed' or 'Model unavailable' not in str(job.get('error') or ''):
        break
    print('... model storm (429), cooldown 300s before retry', flush=True)
    time.sleep(300)
if job.get('state') == 'timeout' and body.get('id'):
    late = wait_job(body['id'], budget=120)  # late completion check
    if late.get('state') in ('done', 'failed'):
        job = late
record('plan_run_completes', job.get('state') == 'done',
       'state=%s error=%s' % (job.get('state'), str(job.get('error'))[:140]))
result = job.get('result') or {}
board = result.get('board') or {}
tasks = board.get('tasks') or []
record('board_has_12plus_tasks', len(tasks) >= 12, 'tasks=%d ids=%s' % (
    len(tasks), [t['id'] for t in tasks][:14]))
record('execution_all_done', result.get('all_done') is True
       and all(t['status'] == 'done' for t in tasks),
       'status_counts=%s' % result.get('status_counts'))
verify = result.get('verify') or {}
tests_verified = [tid for tid, outs in verify.items()
                  if any(o.get('spec') == 'tests' and o.get('ok') for o in outs)]
record('real_tests_verified_per_task', len(tests_verified) >= 6,
       'tasks with green tests verify: %s' % tests_verified[:10])
files = result.get('files') or []
record('files_generated', len(files) >= 12, 'files=%s' % sorted(f['path'] for f in files)[:15])

# B. general checks on the final project
status, body = req('POST', '/jobs', {'kind': 'quality_run', 'payload': {
    'files': files, 'allow_trusted_execution': True}})
qjob = wait_job(body.get('id', ''), budget=600) if status in (200, 202) else {'state': 'submit-%s' % status}
record('final_project_quality_run', qjob.get('state') == 'done',
       'state=%s findings=%s' % (qjob.get('state'), (qjob.get('result') or {}).get('findings')))

# C. resume: same board + files, expect no planning and no generation
status, body = req('POST', '/jobs', {'kind': 'plan_run', 'payload': {
    'goal': GOAL, 'allow_external_model': True, 'allow_trusted_execution': True,
    'board': board, 'files': files}})
rjob = wait_job(body.get('id', ''), budget=600) if status in (200, 202) else {'state': 'submit-%s' % status}
rresult = rjob.get('result') or {}
phases = [e.get('phase') for e in rresult.get('events', [])]
record('resume_completes', rjob.get('state') == 'done' and rresult.get('all_done') is True,
       'state=%s all_done=%s phases=%s' % (rjob.get('state'), rresult.get('all_done'), phases[:8]))
done_before = {t['id'] for t in (board.get('tasks') or []) if t.get('status') == 'done'}
regen_done = [e.get('task') for e in rresult.get('events', [])
              if e.get('phase') == 'generate' and e.get('task') in done_before]
record('resume_no_replan_no_rework', 'plan' not in phases and not regen_done,
       'phases=%s regen_done=%s done_preserved=%s' % (
           phases[:10], regen_done,
           [t['id'] for t in (rresult.get('board') or {}).get('tasks', []) if t.get('status') == 'done'][:8]))

summary = {'passed': sum(1 for r in results if r['ok']), 'total': len(results), 'results': results}
REPORT.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
print('SUMMARY %d/%d' % (summary['passed'], summary['total']), flush=True)
sys.exit(0 if summary['passed'] == summary['total'] else 1)
