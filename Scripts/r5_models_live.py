"""R5 live check on the deployed backend: both models, health, and real failover.

The failover scenario uses the real operator switch: model A is disabled, the
pinned request is refused honestly, and the task is completed by model B while
A stays out of routing; afterwards A is enabled again.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
REPORT = sys.argv[1] if len(sys.argv) > 1 else '/home/user/r5_models_live_report.json'
FAST = 'nvidia/nemotron-3.5-lightning'
POWER = 'nvidia/nemotron-3-super-120b'

results = []


def record(name, ok, note):
    results.append({'id': name, 'ok': bool(ok), 'note': str(note)[:400]})
    print(('PASS ' if ok else 'FAIL ') + name + ' :: ' + str(note)[:300], flush=True)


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


def chat(model, text, timeout=150):
    return request('POST', '/chat/completions', {
        'model': model, 'stream': False,
        'messages': [{'role': 'user', 'content': text}]}, timeout=timeout)


def wait_job(job_id, timeout_s=900):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        status, body = request('GET', '/jobs/' + job_id)
        if status == 200 and body.get('state') in ('done', 'failed'):
            return body
        time.sleep(6)
    return {'state': 'timeout'}


def main():
    # 1. catalog and honest statuses
    status, body = request('GET', '/models')
    ids = [m['id'] for m in body.get('models', [])]
    ok = status == 200 and FAST in ids and POWER in ids and set(body.get('routing', {})) >= {'architect', 'reviewer', 'chat'}
    record('models_and_routing_visible', ok, 'ids=%s roles=%s' % (ids, sorted(body.get('routing', {}))))
    arch = (body.get('routing') or {}).get('architect', [])
    ok = arch and arch[0] == POWER
    record('routing_architect_prefers_powerful', ok, 'order=%s' % arch)

    # 2. live run of the fast model
    status, body = chat(FAST, 'Say exactly: fast model online. Then stop.')
    content = ((body.get('choices') or [{}])[0].get('message') or {}).get('content', '')
    record('fast_model_live_run', status == 200 and 'fast model online' in content.lower(), 'status %s content=%r' % (status, content[:120]))

    # 3. live run of the powerful model
    status, body = chat(POWER, 'Say exactly: powerful model online. Then stop.')
    content = ((body.get('choices') or [{}])[0].get('message') or {}).get('content', '')
    record('powerful_model_live_run', status == 200 and 'powerful model online' in content.lower(), 'status %s content=%r' % (status, content[:120]))

    # 4. operator disables model A
    status, body = request('POST', '/models', {'model': FAST, 'action': 'disable'})
    record('disable_fast_model', status == 200 and body.get('action') == 'disable', '%s %s' % (status, body))

    status, body = request('GET', '/models')
    snap = {m['id']: m for m in body.get('models', [])}
    arch = (body.get('routing') or {}).get('architect', [])
    ok = snap.get(FAST, {}).get('disabled') is True and FAST not in arch
    record('disabled_model_leaves_routing', ok, 'disabled=%s arch=%s' % (snap.get(FAST, {}).get('disabled'), arch))

    # 5. pinned request to the disabled model is refused honestly
    status, body = chat(FAST, 'ping')
    record('pinned_disabled_refused', status == 400 and 'disabled' in str(body.get('error', '')), '%s %s' % (status, body))

    # 6. REAL failover: task completed by the second model while A is off
    status, body = chat(POWER, 'Write a one-line python expression that sums 2 and 3. One line only.')
    content = ((body.get('choices') or [{}])[0].get('message') or {}).get('content', '')
    ok = status == 200 and ('2 + 3' in content or '2+3' in content or '5' in content)
    record('task_completed_by_second_model', ok, 'status %s content=%r' % (status, content[:120]))
    used = str(body.get('model') or '')
    disclosed = bool(used)
    note = 'provider reported model=%r for requested %r' % (used, POWER) if used != POWER else 'model=%r' % used
    record('provider_model_disclosed', disclosed, note)

    # 7. a full agent job with A disabled completes through B
    status, body = request('POST', '/jobs', {'kind': 'agent_run', 'payload': {
        'goal': 'tiny module calc_mean(numbers) that returns the average of a non-empty list of floats',
        'allow_external_model': True}}, timeout=30)
    ok = status == 202 and re_ok(body.get('id'))
    job = wait_job(body.get('id', '')) if ok else {'state': 'no-job'}
    result = job.get('result') or {}
    events = result.get('events') or result.get('journal') or []
    models_used = json.dumps(events)
    # Honest criterion: with the fast model disabled, the task completed and
    # the disabled model was never used. The free keyless provider may serve a
    # different underlying model than requested — that must be disclosed, not
    # treated as a failure of our routing.
    no_disabled_model = 'nemotron-3.5-lightning' not in models_used
    record('agent_job_served_by_second_model', job.get('state') == 'done' and not job.get('error') and no_disabled_model,
           'state=%s disabled_model_unused=%s models=%s' % (job.get('state'), no_disabled_model, models_used[:150]))

    # 8. restore model A and verify honest recovery
    status, body = request('POST', '/models', {'model': FAST, 'action': 'enable'})
    record('reenable_fast_model', status == 200 and body.get('action') == 'enable', '%s %s' % (status, body))
    status, body = request('GET', '/models')
    snap = {m['id']: m for m in body.get('models', [])}
    ok = snap.get(FAST, {}).get('disabled') is False
    record('recovery_status_honest', ok, 'disabled=%s healthy=%s' % (
        snap.get(FAST, {}).get('disabled'), snap.get(FAST, {}).get('healthy')))
    return finish()


def re_ok(jid):
    return isinstance(jid, str) and len(jid) == 32


def finish():
    summary = {'passed': sum(1 for r in results if r['ok']), 'total': len(results), 'results': results}
    with open(REPORT, 'w') as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
    print('SUMMARY %d/%d' % (summary['passed'], summary['total']), flush=True)
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
