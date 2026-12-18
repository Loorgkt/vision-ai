"""R8 live check: engine projects (Godot/Unity/Unreal) + honest platform matrix."""
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
REPORT = sys.argv[1] if len(sys.argv) > 1 else '/home/user/r8_engines_live_report.json'

results = []

GOALS = {
    'godot': 'A Godot 4 coin-run game: player moves with arrow keys, coins increase a score HUD',
    'unity': 'A Unity 2D runner: player controller with Update movement and a score manager',
    'unreal': 'An Unreal coin-collector: an actor that counts pickups and prints the score',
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


def main():
    # 1. honest platform matrix
    status, body = request('GET', '/platforms')
    by_target = {t['target']: t for t in body.get('targets', [])}
    ios = by_target.get('iOS (IPA)', {})
    web = by_target.get('Web/PWA', {})
    ok = (status == 200 and ios.get('buildable_here') is False and '$99' in ios.get('note', '')
          and web.get('buildable_here') is True and len(by_target) >= 6)
    record('platform_matrix_honest', ok, 'targets=%s ios_note=%r' % (sorted(by_target), ios.get('note', '')[:120]))

    # 2-4. engine projects on the live model
    only = sys.argv[2] if len(sys.argv) > 2 else None
    for kind in ('godot', 'unity', 'unreal'):
        if only and only not in kind:
            continue
        status, body = request('POST', '/jobs', {'kind': 'studio_run', 'payload': {
            'kind': kind, 'goal': GOALS[kind],
            'allow_external_model': True, 'allow_trusted_execution': True}})
        if status not in (200, 202) or not body.get('id'):
            record('r8_%s' % kind, False, 'submit %s %s' % (status, body))
            continue
        job = wait_job(body['id'])
        result = job.get('result') or {}
        checks = result.get('checks') or []
        engine_checks = [c for c in checks if str(c.get('check', '')).startswith('engine:')]
        failed = [c['check'] for c in checks if not c.get('ok')]
        ok = job.get('state') == 'done' and engine_checks and not failed
        record('r8_%s' % kind, ok,
               'state=%s engine_checks=%d ok=%d failed=%s files=%d' % (
                   job.get('state'), len(engine_checks),
                   sum(1 for c in engine_checks if c['ok']), failed[:5],
                   len(result.get('files') or [])))
        time.sleep(240)  # pace: the free provider throttles bursts

    summary = {'passed': sum(1 for r in results if r['ok']), 'total': len(results), 'results': results}
    with open(REPORT, 'w') as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
    print('SUMMARY %d/%d' % (summary['passed'], summary['total']), flush=True)
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
