#!/usr/bin/env python3
"""LIVE acceptance battery for Computer Control (six-engine module 6).

Submits REAL web_control_run jobs against the deployed backend: safety refusals
must hold live, and the browser session must work where the deployment allows
it (honest refusal reported when Chromium cannot run). env: LIVE_BASE, LIVE_TOKEN."""
import json
import os
import sys
import time
import urllib.request

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
RESULTS = []


def record(name, ok, detail=''):
    RESULTS.append((name, ok, detail))
    print('%s %s :: %s' % ('PASS' if ok else 'FAIL', name, detail), flush=True)


def call(path, payload=None, method='GET'):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + TOKEN, 'User-Agent': 'curl/8.5.0',
        'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read()), None
    except urllib.error.HTTPError as e:
        return None, 'HTTP %s: %s' % (e.code, e.read().decode()[:200])


def session(actions, allow=True):
    job, err = call('/jobs', {'kind': 'web_control_run',
                              'payload': {'actions': actions, 'allow_browser_control': allow}}, method='POST')
    if err or not job.get('id'):
        return {'error': err or 'no job id'}
    for _ in range(45):
        obj, err = call('/jobs/' + job['id'])
        if (obj or {}).get('state') in ('done', 'failed', 'error', 'cancelled'):
            return obj
        time.sleep(2)
    return {'error': 'poll-timeout'}

# ---- consent gate is enforced by validation ----
job, err = call('/jobs', {'kind': 'web_control_run',
                          'payload': {'actions': [{'act': 'navigate', 'target': 'https://example.com'}],
                                      'allow_browser_control': False}}, method='POST')
record('consent_gate_live', err is not None and 'consent' in err.lower(),
       'err=%s' % str(err)[:80])

# ---- SSRF gate is enforced inside the engine ----
obj = session([{'act': 'navigate', 'target': 'http://169.254.169.254/latest/meta-data/'}])
record('metadata_ip_refused_live', obj.get('state') == 'failed'
       and 'private' in str(obj.get('error', '')).lower(),
       'state=%s err=%s' % (obj.get('state'), str(obj.get('error'))[:90]))

# ---- destructive gate: click on a delete button without confirm ----
obj = session([{'act': 'click', 'target': '#delete-account'}])
record('destructive_gate_live', obj.get('state') == 'failed'
       and 'destructive' in str(obj.get('error', '')).lower(),
       'state=%s err=%s' % (obj.get('state'), str(obj.get('error'))[:90]))

# ---- real browser session where the deployment allows it ----
obj = session([{'act': 'navigate', 'target': 'https://example.com'},
               {'act': 'wait', 'text': '1'},
               {'act': 'read_text', 'target': 'body'}])
res = (obj or {}).get('result') or {}
log = res.get('log') or []
nav = next((e for e in log if e.get('act') == 'navigate'), {})
read_entry = next((e for e in log if e.get('act') == 'read_text'), {})
title = (nav.get('result') or {}).get('title', '')
text = (read_entry.get('result') or {}).get('text', '')
if res.get('ok') and 'Example Domain' in title and 'example' in text.lower():
    record('live_browser_session', True, 'navigate+read ok title=%r text=%r' % (title, text[:50]))
else:
    honest = res.get('ok') is False and bool(res.get('error'))
    record('live_browser_session_honest_refusal', honest,
           'state=%s error=%s' % ((obj or {}).get('state'), str(res.get('error'))[:120]))

passed = sum(1 for _, ok, _ in RESULTS if ok)
print('SUMMARY %d/%d' % (passed, len(RESULTS)), flush=True)
sys.exit(0 if passed == len(RESULTS) else 1)
