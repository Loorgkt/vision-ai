import importlib.util
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sandbox'))
from restricted_executor import netns_supported  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'sandbox'))

spec = importlib.util.spec_from_file_location('creators_mod', ROOT / 'backend' / 'creators.py')
creators = importlib.util.module_from_spec(spec)
spec.loader.exec_module(creators)

BOT_OK = '''import argparse, json, os, urllib.request

def call(api_base, token, method, payload):
    req = urllib.request.Request(f"{api_base}/bot{token}/{method}",
        data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--once", action="store_true")
    p.add_argument("--api-base", default="https://api.telegram.org")
    p.add_argument("--token", default=os.environ.get("BOT_TOKEN", ""))
    args = p.parse_args()
    updates = call(args.api_base, args.token, "getUpdates", {"timeout": 0})
    for u in updates.get("result", []):
        msg = u.get("message", {})
        text = msg.get("text", "")
        chat = msg.get("chat", {}).get("id")
        reply = "pong" if text == "/ping" else "echo: " + text
        call(args.api_base, args.token, "sendMessage", {"chat_id": chat, "text": reply})
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
'''

BOT_BROKEN = 'import sys\nprint("connection failed", file=sys.stderr)\nsys.exit(3)\n'

INDEX_HTML = '<!doctype html><html><head><title>Test Site</title></head><body><h1>hello</h1></body></html>'

PY_OK = 'def add(a, b):\n    return a + b\n'
PY_TEST = 'import unittest\nimport app\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(app.add(2, 3), 5)\n'


class Fake:
    def __init__(self, responses):
        # responses: dict role -> list of file-sets or texts, cycled by call count
        self.responses = responses
        self.roles = []
        self.contexts = {}
        self.counts = {}

    def complete(self, role, system, user):
        self.roles.append(role)
        self.contexts.setdefault(role, []).append(user)
        n = self.counts.get(role, 0)
        self.counts[role] = n + 1
        script = self.responses.get(role, ['Review: untested runtime risks remain.'])
        item = script[min(n, len(script) - 1)]
        return json.dumps(item) if isinstance(item, dict) else item, 'fake-model'


def files_resp(*pairs):
    return {'files': [{'path': p, 'content': c} for p, c in pairs]}


PLAN = {'summary': 'build it', 'steps': ['one', 'two']}


def test_site_creator_serves_real_http(tmp_path):
    gw = Fake({'architect': [PLAN], 'developer': [files_resp(('index.html', INDEX_HTML))]})
    studio = creators.CreatorStudio('site', gw, tmp_path / 'w')
    state = studio.build('a landing page')
    names = [c['check'] for c in state['checks']]
    assert names == ['static_html', 'http_serve']
    assert all(c['ok'] for c in state['checks'])
    assert state['checks'][1]['detail']['has_title'] is True
    assert Path(state['project_dir'], 'index.html').exists()


def test_telegram_bot_creator_runs_against_mock_and_repairs(tmp_path):
    gw = Fake({'architect': [PLAN],
               'developer': [files_resp(('bot.py', BOT_BROKEN))],
               'debugger': [files_resp(('bot.py', BOT_OK))]})
    studio = creators.CreatorStudio('telegram_bot', gw, tmp_path / 'w')
    state = studio.build('echo bot')
    assert state['repairs'] == 1
    ok = {c['check']: c for c in state['checks']}
    assert ok['bot_once_run']['ok'] and ok['bot_replied_pong']['ok']
    # the debugger received the REAL failing run output
    assert 'connection failed' in gw.contexts['debugger'][0]
    assert 'bot.py' in gw.contexts['debugger'][0]
    # mock really saw a sendMessage with pong
    detail = ok['bot_replied_pong']['detail']
    assert detail['updates_consumed'] == 1
    assert any('pong' in json.dumps(m) for m in detail['sent'])


def test_program_creator_runs_real_unittest(tmp_path):
    gw = Fake({'architect': [PLAN], 'developer': [files_resp(('app.py', PY_OK), ('test_app.py', PY_TEST))]})
    studio = creators.CreatorStudio('program', gw, tmp_path / 'w')
    state = studio.build('tiny calculator')
    assert state['checks'][0]['check'] == 'unittest' and state['checks'][0]['ok']
    assert state['checks'][0]['network_isolated'] == netns_supported()


def test_roblox_export_is_static_and_honest(tmp_path):
    project = {'default.project.json': '{"name":"demo"}', 'src/main.server.luau': 'print("hi")\n'}
    gw = Fake({'architect': [PLAN], 'developer': [files_resp(*project.items())]})
    studio = creators.CreatorStudio('roblox', gw, tmp_path / 'w')
    state = studio.build('obby game')
    runtime = [c for c in state['checks'] if c['check'] == 'runtime'][0]
    assert 'static export only' in runtime['detail'] and 'Roblox Studio' in runtime['detail']
    assert all(c['ok'] for c in state['checks'])
    # missing lua scripts is rejected (twice -> fail closed)
    bad = Fake({'architect': [PLAN], 'developer': [files_resp(('default.project.json', '{}'))]})
    with pytest.raises(Exception, match='lua'):
        creators.CreatorStudio('roblox', bad, tmp_path / 'w2').build('obby')


def test_video_export_requires_plan_and_script(tmp_path):
    files = [('video-plan.json', '{"duration_seconds": 10, "scenes": [{"text": "hi", "duration_seconds": 10}]}'),
             ('script.md', '# script\nhello\n')]
    gw = Fake({'architect': [PLAN], 'developer': [files_resp(*files)]})
    studio = creators.CreatorStudio('video', gw, tmp_path / 'w')
    state = studio.build('short clip')
    assert all(c['ok'] for c in state['checks'])
    assert any(c['check'] == 'json_syntax' for c in state['checks'])


def test_unknown_kind_and_bad_goal_rejected(tmp_path):
    with pytest.raises(creators.StudioError, match='kind'):
        creators.CreatorStudio('spaceship', Fake({}), tmp_path / 'w')
    studio = creators.CreatorStudio('site', Fake({'architect': [PLAN]}), tmp_path / 'w2')
    with pytest.raises(creators.StudioError, match='goal'):
        studio.build('   ')

def test_mock_telegram_accepts_query_string_api_calls(tmp_path):
    # Real bots may pass parameters in the URL query (GET style), not the body.
    BOT_QUERY = (
        'import argparse, json, urllib.parse, urllib.request\n'
        'p=argparse.ArgumentParser()\n'
        'p.add_argument("--once",action="store_true")\n'
        'p.add_argument("--api-base",default="https://api.telegram.org")\n'
        'p.add_argument("--token",default="")\n'
        'a=p.parse_args()\n'
        'def call(method,params):\n'
        '    url=a.api_base+"/bot"+a.token+"/"+method+"?"+urllib.parse.urlencode(params)\n'
        '    with urllib.request.urlopen(urllib.request.Request(url),timeout=10) as r:\n'
        '        return json.load(r)\n'
        'for u in call("getUpdates",{"timeout":0}).get("result",[]):\n'
        '    m=u.get("message",{});t=m.get("text","")\n'
        '    call("sendMessage",{"chat_id":m.get("chat",{}).get("id"),"text":"pong" if t=="/ping" else "echo: "+t})\n'
    )
    gw = Fake({'architect': [PLAN], 'developer': [files_resp(('bot.py', BOT_QUERY))]})
    studio = creators.CreatorStudio('telegram_bot', gw, tmp_path / 'w')
    state = studio.build('query-style bot')
    ok = {c['check']: c for c in state['checks']}
    assert ok['bot_replied_pong']['ok'], ok['bot_replied_pong']
    assert ok['bot_replied_pong']['detail']['sent'][0]['body']['text'] == 'pong'

def test_overlay_repair_cannot_delete_files(tmp_path):
    calls = {'n': 0}

    class FlakyBot(Fake):
        def complete(self, role, system, user):
            if role == 'developer':
                return json.dumps(files_resp(('bot.py', BOT_BROKEN), ('README.md', '# bot'))), 'fake-model'
            if role == 'debugger':
                # returns ONLY the changed file — README.md must survive
                return json.dumps(files_resp(('bot.py', BOT_OK))), 'fake-model'
            return super().complete(role, system, user)

    gw = FlakyBot({'architect': [PLAN]})
    studio = creators.CreatorStudio('telegram_bot', gw, tmp_path / 'w')
    state = studio.build('echo bot')
    paths = {f['path'] for f in state['files']}
    assert paths == {'bot.py', 'README.md'}
    assert all(c['ok'] for c in state['checks'])
