"""R7 live check: every creator kind passes its deep checklist on the live model.

For site and game the produced files are also driven in a real browser
(Playwright): the game must change state on input, the site must fit a 375px
phone width and navigate between pages.
"""
import importlib.util
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
OUT_DIR = Path(sys.argv[1] if len(sys.argv) > 1 else '/home/user/r7_creators')
REPORT = OUT_DIR / 'report.json'
OUT_DIR.mkdir(parents=True, exist_ok=True)

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('browser_smoke', ROOT / 'Scripts' / 'browser_smoke.py')
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)

results = []

GOALS = {
    'app': 'Notes app in python stdlib: add/list/search notes saved to notes.json, with unittest tests',
    'program': 'CLI todo tool in python stdlib (add/done/list) with unittest tests',
    'site': 'Website for a small coffee shop with home, menu and contact pages',
    'game': 'Single-file HTML5 snake game: arrow keys and touch, score, restart',
    'telegram_bot': 'Telegram bot: /ping pong, echo, photo replies, /menu inline keyboard, callback answers',
    'roblox': 'Roblox obby with a checkpoint pad that awards points (Rojo layout + Luau scripts)',
    'ai_app': 'An AI chat service: stdlib-only HTTP server exposing POST /chat that forwards to the '
              'configured upstream (AI_BASE_URL/chat/completions with Bearer AI_API_KEY) and returns the '
              'answer; include unittest with a mock upstream and run the service with --port PORT',
    'rag': 'A RAG pipeline over sample project docs: indexer (tokenize + build/save/load index), '
           'retriever (top-k), composer (prompt quoting sources) with unittest coverage',
    'agent_system': 'A tool-calling agent loop: tools.py (calculator, doc_search) and agent.py with a '
                    'bounded step loop (max 8 steps) and unittest with an injected fake model',
    'video': 'A 10 second product teaser plan with three scenes and captions',
}


def record(name, ok, note):
    results.append({'id': name, 'ok': bool(ok), 'note': str(note)[:500]})
    print(('PASS ' if ok else 'FAIL ') + name + ' :: ' + str(note)[:350], flush=True)


def request(method, path, body=None, timeout=60):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'authorization': 'Bearer ' + TOKEN,
                                          'content-type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        try:
            return err.code, json.loads(err.read())
        except Exception:
            return err.code, {}
    except Exception as exc:
        return 0, {'error': '%s: %s' % (type(exc).__name__, exc)}


def wait_job(job_id, timeout_s=1500):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        status, body = request('GET', '/jobs/' + job_id)
        if status == 200 and body.get('state') in ('done', 'failed'):
            return body
        time.sleep(8)
    return {'state': 'timeout'}


def run_kind(kind):
    status, body = request('POST', '/jobs', {'kind': 'studio_run', 'payload': {
        'kind': kind, 'goal': GOALS[kind],
        'allow_external_model': True, 'allow_trusted_execution': True}})
    if status not in (200, 202) or not body.get('id'):
        record('r7_%s' % kind, False, 'submit %s %s' % (status, body))
        return None
    job = wait_job(body['id'])
    result = job.get('result') or {}
    checks = result.get('checks') or []
    ok_checks = [c for c in checks if c.get('ok')]
    deep = [c for c in checks if str(c.get('check', '')).startswith('deep:')]
    deep_ok = bool(deep) and all(c['ok'] for c in deep)
    all_ok = job.get('state') == 'done' and checks and len(ok_checks) == len(checks)
    record('r7_%s' % kind, all_ok,
           'state=%s checks=%d ok=%d deep=%d deep_ok=%s failed=%s' % (
               job.get('state'), len(checks), len(ok_checks), len(deep), deep_ok,
               [c['check'] for c in checks if not c.get('ok')][:6]))
    # save files for browser smoke
    kind_dir = OUT_DIR / kind
    kind_dir.mkdir(exist_ok=True)
    for f in result.get('files') or []:
        path = kind_dir / f['path']
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f['content'])
    (kind_dir / '_checks.json').write_text(json.dumps(checks, indent=2, ensure_ascii=False))
    return result


def main():
    only = sys.argv[2] if len(sys.argv) > 2 else None
    for kind in ('program', 'app', 'site', 'game', 'telegram_bot', 'roblox', 'video',
                 'ai_app', 'rag', 'agent_system'):
        if only and only not in kind:
            continue
        run_kind(kind)

    # real-browser smoke on the LIVE-generated outputs
    game_html = OUT_DIR / 'game' / 'index.html'
    if game_html.exists() and (not only or 'game' in only):
        r = smoke.smoke_game(game_html)
        record('r7_game_playable_smoke', r['loaded'] and r['input_changed_state'] and not r['error'], json.dumps(r))
    site_dir = OUT_DIR / 'site'
    if (site_dir / 'index.html').exists() and (not only or 'site' in only):
        r = smoke.smoke_site(site_dir)
        record('r7_site_phone_smoke', r['loaded'] and r['no_horizontal_overflow'] and r['nav_works'] and not r['error'],
               json.dumps(r))

    summary = {'passed': sum(1 for r in results if r['ok']), 'total': len(results), 'results': results}
    REPORT.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    print('SUMMARY %d/%d' % (summary['passed'], summary['total']), flush=True)
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
