#!/usr/bin/env python3
"""LIVE acceptance battery for the Knowledge Engine (six-engine module 4).

Calls the REAL deployed backend (POST /tools/call and the tool_run job kind)
and cross-checks returned snippets against the local corpus byte-for-byte.

Requires env: LIVE_BASE, LIVE_TOKEN. NEVER prints secrets."""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
ROOT = Path(__file__).resolve().parents[1]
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


def call_tool(tool, payload):
    obj, err = call('/tools/call', {'tool': tool, 'payload': payload}, method='POST')
    return obj or {}, err


# ---- registry lists the engine ----
tools, err = call('/tools')
names = [t['name'] for t in (tools or {}).get('tools', [])]
record('registry_lists_knowledge_search', 'knowledge_search' in names, 'tools=%s' % names)

# ---- retrieval: JSON question ranks the JSON section first ----
res, err = call_tool('knowledge_search', {'query': 'как читать JSON в Python json.loads'})
hits = res.get('hits') or []
top = hits[0] if hits else {}
record('retrieval_json_question_top_hit',
       top.get('package') == 'python-stdlib' and top.get('title') == 'JSON',
       'top=%s/%s score=%s' % (top.get('package'), top.get('title'), top.get('score')))

# ---- snippet integrity: returned text exists verbatim in the corpus ----
snippet = top.get('snippet', '')
corpus = (ROOT / 'backend' / 'knowledge' / 'python-stdlib.md').read_text()
record('snippet_verbatim_in_corpus', bool(snippet) and snippet in corpus,
       'snippet_head=%r' % snippet[:60])

# ---- bounds ----
res, err = call_tool('knowledge_search', {'query': 'python test web http sql godot unity roblox'})
hits = res.get('hits') or []
record('bounded_output', len(hits) <= 5 and all(len(h.get('snippet', '')) <= 600 for h in hits),
       'hits=%d max_snippet=%d' % (len(hits), max((len(h.get('snippet', '')) for h in hits), default=0)))

# ---- empty query is safe ----
res, err = call_tool('knowledge_search', {'query': ''})
record('empty_query_safe', err is None and (res.get('count') == 0), 'err=%s count=%s' % (err, res.get('count')))

# ---- async job path (tool_run) works too ----
job, err = call('/jobs', {'kind': 'tool_run',
                          'payload': {'tool': 'knowledge_search',
                                      'payload': {'query': 'leaderstats Points IntValue'}}}, method='POST')
jid = (job or {}).get('id')
obj, res = {}, {}
for _ in range(20):
    obj, err = call('/jobs/' + jid)
    if (obj or {}).get('state') in ('done', 'error'):
        break
    time.sleep(3)
res = (obj or {}).get('result') or {}
record('tool_run_job_path', obj.get('state') == 'done' and res.get('ok'),
       'state=%s hits=%s' % (obj.get('state'), res.get('count')))

# ---- godot question hits godot package (breadth, not just python) ----
res, err = call_tool('knowledge_search', {'query': 'run/main_scene res:// project.godot config_version'})
top = (res.get('hits') or [{}])[0]
record('retrieval_godot_question', top.get('package') == 'godot4-gdscript',
       'top=%s/%s' % (top.get('package'), top.get('title')))

passed = sum(1 for _, ok, _ in RESULTS if ok)
print('SUMMARY %d/%d' % (passed, len(RESULTS)), flush=True)
sys.exit(0 if passed == len(RESULTS) else 1)
