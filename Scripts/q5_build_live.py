#!/usr/bin/env python3
"""LIVE acceptance battery for Build & Deploy (six-engine module 5).

Submits REAL build_run jobs against the deployed backend and unpacks the
returned artifacts byte-for-byte. Requires env: LIVE_BASE, LIVE_TOKEN."""
import base64
import json
import os
import sys
import tarfile
import time
import urllib.request
import zipfile
from io import BytesIO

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
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read()), None
    except urllib.error.HTTPError as e:
        return None, 'HTTP %s: %s' % (e.code, e.read().decode()[:160])


def build(kind, files, name='live-app'):
    job, err = call('/jobs', {'kind': 'build_run', 'payload': {'kind': kind, 'files': files, 'name': name}}, method='POST')
    if err or not job.get('id'):
        return None, err or 'no job id'
    jid = job['id']
    for _ in range(20):
        obj, err = call('/jobs/' + jid)
        if (obj or {}).get('state') in ('done', 'error'):
            return obj, err
        time.sleep(2)
    return obj, 'timeout'


SITE = [
    {'path': 'index.html', 'content': '<!doctype html><html><head><title>Live</title></head><body><h1>Build</h1></body></html>'},
    {'path': 'app.js', 'content': 'console.log("live");\n'},
]

# ---- web_static: artifact unpacks with PWA injection ----
obj, err = build('web_static', SITE)
res = (obj or {}).get('result') or {}
art = res.get('artifact') or {}
raw = base64.b64decode(art.get('b64', ''))
names = set()
try:
    with tarfile.open(fileobj=BytesIO(raw)) as tar:
        names = {m.name for m in tar.getmembers()}
except Exception as e:
    names = set()
record('web_static_artifact_unpacks',
       obj and obj.get('state') == 'done' and res.get('ok')
       and {'index.html', 'manifest.webmanifest', 'sw.js', 'icon.svg'} <= names,
       'state=%s files=%s' % (obj.get('state') if obj else None, sorted(names)))

# ---- deterministic: identical bytes on repeat ----
obj2, err = build('web_static', SITE)
art2 = (obj2 or {}).get('result', {}).get('artifact') or {}
record('artifacts_deterministic', art.get('b64') == art2.get('b64') and bool(art.get('b64')),
       'len=%s' % len(art.get('b64') or ''))

# ---- godot: refusal is honest for missing scene ----
obj, err = build('godot_pc', [{'path': 'project.godot', 'content': '[application]\nrun/main_scene="res://missing.tscn"\n'}])
res = (obj or {}).get('result') or {}
record('godot_refusal_honest', res.get('ok') is False and 'missing.tscn' in (res.get('refusals') or [''])[0],
       'refusals=%s' % res.get('refusals'))

# ---- unity: refusal with reason + source packaged ----
obj, err = build('unity_build', SITE)
res = (obj or {}).get('result') or {}
record('unity_refusal_honest', bool(res.get('refusals')) and res.get('artifact', {}).get('format') == 'zip',
       'refusals=%s' % str(res.get('refusals'))[:80])

# ---- docker context has a real Dockerfile ----
obj, err = build('docker_context', SITE)
res = (obj or {}).get('result') or {}
art = res.get('artifact') or {}
files = {}
try:
    with tarfile.open(fileobj=BytesIO(base64.b64decode(art.get('b64', '')))) as tar:
        files = {m.name: tar.extractfile(m).read().decode() for m in tar.getmembers()}
except Exception:
    pass
record('docker_context_buildable', 'Dockerfile' in files and 'FROM python' in files.get('Dockerfile', ''),
       'files=%s' % sorted(files))

# ---- bad path refused by validation ----
obj, err = build('web_static', [{'path': '../evil.txt', 'content': 'x'}])
record('unsafe_path_refused', err is not None and 'unsafe' in err.lower() or (obj or {}).get('error') is not None,
       'err=%s' % (err or (obj or {}).get('error')))

passed = sum(1 for _, ok, _ in RESULTS if ok)
print('SUMMARY %d/%d' % (passed, len(RESULTS)), flush=True)
sys.exit(0 if passed == len(RESULTS) else 1)
