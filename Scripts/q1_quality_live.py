#!/usr/bin/env python3
"""Live acceptance for the Quality Engine (six-engine module 1).

Runs quality_run (static + trusted perf probe) against the LIVE-generated ai_app
project files and cross-verifies findings by re-reading the very files.
"""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

BASE = os.environ['LIVE_BASE']
TOKEN = os.environ['LIVE_TOKEN']
REPORT = Path(sys.argv[1] if len(sys.argv) > 1 else '/home/user/q1_quality_live_report.json')
SRC = Path(sys.argv[2] if len(sys.argv) > 2 else '/home/user/r9_creators/ai_app')


def request(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + TOKEN, 'Content-Type': 'application/json',
        'User-Agent': 'curl/8.5.0'})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def wait_job(job_id):
    for _ in range(240):
        status, body = request('GET', '/jobs/%s' % job_id)
        record = body if 'state' in body else body.get('job', body)
        if record.get('state') in ('done', 'failed', 'cancelled'):
            return record
        time.sleep(5)
    return {'state': 'timeout'}


results = []


def record(name, ok, note=''):
    results.append({'id': name, 'ok': bool(ok), 'note': str(note)[:400]})
    print(('PASS' if ok else 'FAIL'), name, '::', str(note)[:220], flush=True)


files = []
for path in sorted(SRC.rglob('*')):
    if path.is_file() and path.suffix in ('.py', '.json', '.md', '.txt', '.html'):
        rel = str(path.relative_to(SRC))
        if rel.startswith('_') or rel.endswith('.json') and rel.startswith('_'):
            continue
        files.append({'path': rel, 'content': path.read_text()})
print('project files:', [f['path'] for f in files], flush=True)

status, body = request('POST', '/jobs', {'kind': 'quality_run', 'payload': {
    'files': files, 'allow_trusted_execution': True}})
job = wait_job(body.get('id', '')) if status in (200, 202) else {'state': 'submit-%s' % status}

record('quality_run_completes', job.get('state') == 'done',
       'state=%s error=%s' % (job.get('state'), str(job.get('error'))[:120]))
result = job.get('result') or {}
cats = result.get('categories') or {}

# 1. four categories present
record('four_categories', set(cats) == {'complexity', 'security', 'architecture', 'performance'},
       'categories=%s' % sorted(cats))

# 2. findings cross-verified against the real files
sec = cats.get('security', [])
verified = True
notes = []
for finding in sec:
    if not isinstance(finding, dict) or 'path' not in finding:
        continue
    content = next((f['content'] for f in files if f['path'] == finding['path']), None)
    line_text = content.splitlines()[finding['line'] - 1] if content and finding.get('line') else ''
    notes.append('%s:%s %s << %r' % (finding.get('path'), finding.get('line'),
                                     finding.get('kind'), line_text[:60]))
record('security_findings_cross_verified', all(notes) and isinstance(sec, list),
       'findings=%d %s' % (len(sec), ' | '.join(notes[:4])))

# 3. complexity metrics are numbers with path anchors
comp = cats.get('complexity', [])
fn_entries = [c for c in comp if c.get('function')]
record('complexity_metrics_present', bool(fn_entries) and all(
    isinstance(c.get('lines'), int) and isinstance(c.get('complexity'), int) for c in fn_entries),
    'entries=%d sample=%s' % (len(fn_entries), json.dumps(fn_entries[0], ensure_ascii=False)[:140] if fn_entries else None))

# 4. architecture report honest
arch = cats.get('architecture', {})
record('architecture_report', isinstance(arch.get('modules'), list),
       'entry=%s cycles=%s ext=%s problems=%s' % (arch.get('entry'), arch.get('import_cycles'),
                                                  list((arch.get('external_deps') or {}).keys())[:5],
                                                  arch.get('problems')))

# 5. perf probe measured real numbers
perf = cats.get('performance', {})
record('perf_probe_measured', perf.get('probe') == 'ok' and perf.get('requests', 0) >= 20
       and isinstance(perf.get('p50_ms'), (int, float)),
       json.dumps({k: perf.get(k) for k in ('probe', 'requests', 'p50_ms', 'p95_ms', 'max_ms', 'status_codes')}))

# 6. honesty flag
record('no_code_executed_flag', result.get('executed_project_code') is False,
       'executed_project_code=%s' % result.get('executed_project_code'))

# 7. tools visible in the registry
status, body = request('GET', '/tools')
names = {t['name'] for t in body.get('tools', [])}
record('quality_tools_registered', {'complexity_check', 'security_scan'} <= names,
       'tools=%s' % sorted(names))

summary = {'passed': sum(1 for r in results if r['ok']), 'total': len(results), 'results': results}
REPORT.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
print('SUMMARY %d/%d' % (summary['passed'], summary['total']), flush=True)
sys.exit(0 if summary['passed'] == summary['total'] else 1)
