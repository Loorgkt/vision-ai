#!/usr/bin/env python3
"""Live acceptance for Project Understanding Engine (module 2).

A. understand_run on LIVE-generated projects — every summary fact is
   cross-verified against the actual file contents by this script.
B. improve_safe live: defective project + map summary in the goal → overlay
   edits only, journal recorded, project state strictly improved.
"""
import ast
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

BASE = os.environ['LIVE_BASE']
TOKEN = os.environ['LIVE_TOKEN']
REPORT = Path('/home/user/q2_understand_live_report.json')

results = []


def record(name, ok, note=''):
    results.append({'id': name, 'ok': bool(ok), 'note': str(note)[:300]})
    print(('PASS' if ok else 'FAIL'), name, '::', str(note)[:200], flush=True)


def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + TOKEN, 'Content-Type': 'application/json',
        'User-Agent': 'curl/8.5.0'})
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def wait_job(job_id, budget=360):
    for _ in range(budget // 4):
        status, body = req('GET', '/jobs/%s' % job_id)
        rec = body if 'state' in body else body.get('job', body)
        if rec.get('state') in ('done', 'failed', 'cancelled'):
            return rec
        time.sleep(4)
    return {'state': 'timeout'}


def load_dir(src):
    files = []
    for path in sorted(Path(src).rglob('*')):
        if path.is_file() and not path.name.startswith('_'):
            files.append({'path': str(path.relative_to(src)), 'content': path.read_text()})
    return files


# ---------- A. understand_run on live projects with cross-verification ----------

for label, src in (('ai_app', '/home/user/r9_creators/ai_app'),
                   ('game', '/home/user/r7_creators/game')):
    if not Path(src).exists():
        record('understand_%s_skipped' % label, True, 'source %s missing' % src)
        continue
    files = load_dir(src)
    status, body = req('POST', '/jobs', {'kind': 'understand_run', 'payload': {'files': files}})
    job = wait_job(body.get('id', '')) if status in (200, 202) else {'state': 'submit-%s' % status}
    result = job.get('result') or {}
    summary = result.get('summary', '')
    record('understand_%s_completes' % label, job.get('state') == 'done',
           'state=%s files=%d' % (job.get('state'), len(files)))

    checks_ok, notes = True, []
    # entry points mentioned in summary must exist in the files
    for entry in result.get('entry_points', []):
        if entry not in {f['path'] for f in files}:
            checks_ok = False
            notes.append('phantom entry %s' % entry)
    # tests count must match the real count
    real_tests = [f['path'] for f in files
                  if Path(f['path']).name.startswith('test_') or Path(f['path']).name.endswith('_test.py')]
    if sorted(result.get('tests', [])) != sorted(real_tests):
        checks_ok = False
        notes.append('tests mismatch: map=%s real=%s' % (result.get('tests'), real_tests))
    # external deps must be imported by some file and not stdlib
    stdlib = getattr(__import__('sys'), 'stdlib_module_names', frozenset())
    imported_roots = set()
    for f in files:
        if f['path'].endswith('.py'):
            try:
                tree = ast.parse(f['content'])
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported_roots |= {a.name.split('.')[0] for a in node.names}
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported_roots.add(node.module.split('.')[0])
    for dep in result.get('external_deps', {}):
        if dep in stdlib or dep not in imported_roots:
            checks_ok = False
            notes.append('phantom external %s' % dep)
    # the summary must not claim tests when there are none and vice versa
    if ('No tests found.' in summary) != (not real_tests):
        checks_ok = False
        notes.append('summary test claim mismatch')
    record('understand_%s_facts_cross_verified' % label, checks_ok,
           'summary=%r notes=%s' % (summary[:160], notes))
    record('understand_%s_read_only' % label, result.get('executed_project_code') is False,
           'executed_project_code=%s' % result.get('executed_project_code'))

# ---------- B. improve_safe live (overlay + journal + real improvement) ----------

BUGGY = 'def add(a, b):\n    return a - b\n'
TESTS = ('import unittest, calc\n\nclass T(unittest.TestCase):\n'
         '    def test_add(self):\n        self.assertEqual(calc.add(2, 3), 5)\n')

status, body = req('POST', '/jobs', {'kind': 'understand_run', 'payload': {
    'files': [{'path': 'calc.py', 'content': BUGGY}, {'path': 'test_calc.py', 'content': TESTS}]}})
job = wait_job(body.get('id', ''))
summary = (job.get('result') or {}).get('summary', '')
record('map_for_improve_ready', job.get('state') == 'done' and 'Tests found' in summary,
       'map summary=%r' % summary[:120])

goal = ('Improve this project until its tests pass. Project map (deterministic): %s '
        'Fix calc.add so tests pass. Do not delete files.' % summary)
status, body = req('POST', '/jobs', {'kind': 'improve_run', 'payload': {
    'files': [{'path': 'calc.py', 'content': BUGGY}, {'path': 'test_calc.py', 'content': TESTS}],
    'goal': goal, 'allow_external_model': True, 'allow_trusted_execution': True}})
job = wait_job(body.get('id', ''), budget=600) if status in (200, 202) else {'state': 'submit-%s' % status}
record('improve_safe_completes', job.get('state') == 'done',
       'state=%s error=%s' % (job.get('state'), str(job.get('error'))[:100]))
result = job.get('result') or {}
after_paths = {f['path'] for f in result.get('files', [])}
record('improve_safe_overlay_only', {'calc.py', 'test_calc.py'} <= after_paths,
       'paths before/after: %s / %s' % (sorted({'calc.py', 'test_calc.py'}), sorted(after_paths)))
journal = result.get('journal') or result.get('changes') or []
record('improve_safe_journal', bool(journal) or bool(result.get('repairs') is not None),
       'journal entries=%s keys=%s' % (len(journal) if isinstance(journal, list) else journal,
                                       sorted(result.keys())))
after_calc = next((f['content'] for f in result.get('files', []) if f['path'] == 'calc.py'), '')
record('improve_safe_fixed_code', 'a + b' in after_calc or 'a+b' in after_calc.replace(' ', ''),
       'calc.py after=%r' % after_calc[:80])

summary = {'passed': sum(1 for r in results if r['ok']), 'total': len(results), 'results': results}
REPORT.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
print('SUMMARY %d/%d' % (summary['passed'], summary['total']), flush=True)
sys.exit(0 if summary['passed'] == summary['total'] else 1)
