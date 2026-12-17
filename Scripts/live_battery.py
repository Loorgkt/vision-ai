#!/usr/bin/env python3
"""Live acceptance battery against the deployed VISION backend.

Runs the post-deploy checklist ordered for the release: health/auth, CORS,
streamed chat with the real model, validate_project, all seven creators via
studio_run (model generates, tests run, fixes are attempted), an agent_run,
and records job ids for the persistence-after-restart check.

Usage: LIVE_BASE=https://... LIVE_TOKEN=... python3 Scripts/live_battery.py
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
REPORT_PATH = os.environ.get('LIVE_REPORT', '/home/user/live_battery_report.json')

KINDS = ('app', 'program', 'site', 'game', 'telegram_bot', 'roblox', 'video')
KINDS = tuple(k for k in os.environ.get('LIVE_KINDS', '').split(',') if k) or KINDS
GOALS = {
    'app': 'Notes app skeleton in python stdlib: add/list/search notes, saved to notes.json, with tests',
    'program': 'CLI todo list in python stdlib (add/done/list) with unittest tests',
    'site': 'Landing page for a small coffee shop: inline CSS, hero, menu, contact section',
    'game': 'Single-file HTML5 snake game with inline CSS/JS, keyboard controls, score',
    'telegram_bot': 'Telegram bot in python stdlib: /start greeting, /echo text, long polling',
    'roblox': 'Roblox obby experience with Rojo layout: default.project.json and a checkpoint script in Luau',
    'video': 'A 12 second product teaser video plan with scene breakdown and captions',
}

results = []


def record(name, ok, detail=''):
    results.append({'name': name, 'ok': bool(ok), 'detail': str(detail)[:400]})
    print(('PASS ' if ok else 'FAIL ') + name + (' :: ' + str(detail)[:200] if detail else ''), flush=True)


def raw_request(method, path, body=None, timeout=60, stream=False, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header('Authorization', 'Bearer ' + TOKEN)
    if data is not None:
        req.add_header('Content-Type', 'application/json')
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    return _open(req, timeout)


def _open(req, timeout):
    return urllib.request.urlopen(req, timeout=timeout)


def request(method, path, body=None, timeout=60):
    last = None
    for attempt in range(5):
        try:
            with raw_request(method, path, body, timeout) as resp:
                payload = json.loads(resp.read().decode())
                return resp.status, payload
        except urllib.error.HTTPError as err:
            try:
                payload = json.loads(err.read().decode())
            except Exception:
                payload = {}
            return err.code, payload
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as err:
            last = err
            time.sleep(5 + 10 * attempt)
    raise RuntimeError('network unavailable: %r' % (last,))


def wait_job(job_id, budget=660):
    end = time.monotonic() + budget
    while time.monotonic() < end:
        status, job = request('GET', '/jobs/' + job_id)
        if status == 200 and job.get('state') in ('done', 'failed', 'cancelled', 'error'):
            return job
        time.sleep(3)
    return {'state': 'timeout'}


def main():
    # 1. Public page
    try:
        with _open(urllib.request.Request(BASE + '/'), 30) as resp:
            record('root_public', resp.status == 200, 'status ' + str(resp.status))
    except Exception as exc:
        record('root_public', False, exc)

    # 2. Health with and without token
    status, body = request('GET', '/health')
    record('health_authed', status == 200 and body.get('status') == 'ok', json.dumps(body)[:200])
    try:
        req = urllib.request.Request(BASE + '/health')
        with _open(req, 30) as resp:
            record('health_no_token_rejected', False, 'unexpected ' + str(resp.status))
    except urllib.error.HTTPError as err:
        record('health_no_token_rejected', err.code == 401, 'status ' + str(err.code))

    # 3. CORS preflight for the PWA origin
    req = urllib.request.Request(BASE + '/chat/completions', method='OPTIONS')
    req.add_header('Origin', 'https://loorgkt.github.io')
    req.add_header('Access-Control-Request-Method', 'POST')
    req.add_header('Access-Control-Request-Headers', 'authorization,content-type')
    try:
        with _open(req, 30) as resp:
            allow = resp.headers.get('Access-Control-Allow-Origin', '')
            record('cors_preflight', resp.status in (200, 204) and allow == 'https://loorgkt.github.io',
                   'status %s allow=%s' % (resp.status, allow))
    except Exception as exc:
        record('cors_preflight', False, exc)

    # 4. Streamed chat with the real model
    body = {'model': 'nvidia/nemotron-3.5-lightning', 'stream': True,
            'messages': [{'role': 'user', 'content': 'Скажи одним словом: готов?'}]}
    req = urllib.request.Request(BASE + '/chat/completions', data=json.dumps(body).encode(), method='POST')
    req.add_header('Authorization', 'Bearer ' + TOKEN)
    req.add_header('Content-Type', 'application/json')
    try:
        text = ''
        with _open(req, 120) as resp:
            for raw in resp:
                line = raw.decode('utf-8', 'replace').strip()
                if not line.startswith('data:'):
                    continue
                chunk = line[5:].strip()
                if chunk == '[DONE]':
                    break
                try:
                    delta = json.loads(chunk)['choices'][0].get('delta', {})
                except Exception:
                    continue
                text += delta.get('content') or ''
        record('chat_stream_real_model', bool(text.strip()), 'content: ' + text.strip()[:120])
    except Exception as exc:
        record('chat_stream_real_model', False, exc)

    # 5. validate_project job
    status, body = request('POST', '/jobs', {'kind': 'validate_project',
                                             'payload': {'files': [{'path': 'ok.json', 'content': '{}'}]}})
    if status in (200, 202):
        job = wait_job(body['id'], 60)
        record('validate_project_job', job.get('state') == 'done', 'state ' + str(job.get('state')))
    else:
        record('validate_project_job', False, 'submit %s %s' % (status, body))

    # 6. All creators through studio_run (real model + checks + fix attempts)
    for kind in KINDS:
        payload = {'kind': kind, 'goal': GOALS[kind],
                   'allow_external_model': True, 'allow_trusted_execution': True}
        status, body = request('POST', '/jobs', {'kind': 'studio_run', 'payload': payload})
        if status not in (200, 202):
            record('creator_' + kind, False, 'submit %s %s' % (status, body))
            continue
        job = wait_job(body['id'], 720)
        result = job.get('result') or {}
        checks = result.get('checks') or []
        passed = [c for c in checks if c.get('ok')]
        record('creator_' + kind,
               job.get('state') == 'done' and bool(checks) and len(passed) >= max(1, len(checks) - 1),
               'state=%s checks=%s files=%s' % (job.get('state'),
                                                [c.get('check') for c in checks],
                                                len(result.get('files') or [])))

    # 7. agent_run smoke
    status, body = request('POST', '/jobs', {'kind': 'agent_run',
                                             'payload': {'goal': 'Create a tiny python module mathx.py with function add(a, b) and unittest tests in test_mathx.py',
                                                         'allow_external_model': True}})
    if status in (200, 202):
        job = wait_job(body['id'], 300)
        record('agent_run', job.get('state') == 'done', 'state ' + str(job.get('state')) + ' ' +
               json.dumps(job.get('result'))[:150])
    else:
        record('agent_run', False, 'submit %s %s' % (status, body))

    # 8. Record job ids for the persistence-after-restart check
    status, body = request('GET', '/jobs')
    ids = sorted(j['id'] for j in body.get('jobs', []))
    record('jobs_listed', status == 200 and len(ids) >= 1, 'count ' + str(len(ids)))
    if os.environ.get('LIVE_SKIP_IDS') != '1':
        with open('/home/user/live_battery_jobs_before.json', 'w') as fh:
            json.dump(ids, fh)

    summary = {'passed': sum(1 for r in results if r['ok']),
               'total': len(results), 'results': results}
    with open(REPORT_PATH, 'w') as fh:
        json.dump(summary, fh, indent=2)
    print('SUMMARY %s/%s' % (summary['passed'], summary['total']), flush=True)
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
