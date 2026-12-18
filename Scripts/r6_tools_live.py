"""R6 live check on the deployed backend: real tools end-to-end with limits."""
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
REPORT = sys.argv[1] if len(sys.argv) > 1 else '/home/user/r6_tools_live_report.json'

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


def wait_job(job_id, timeout_s=900):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        status, body = request('GET', '/jobs/' + job_id)
        if status == 200 and body.get('state') in ('done', 'failed'):
            return body
        time.sleep(6)
    return {'state': 'timeout'}


def main():
    # 1. registry visible
    status, body = request('GET', '/tools')
    names = [t['name'] for t in body.get('tools', [])]
    ok = status == 200 and {'json_validate', 'html_check', 'py_lint', 'py_format', 'docs_search'} <= set(names)
    record('registry_visible', ok, 'tools=%s' % names)

    # 2. real tool calls
    status, body = request('POST', '/tools/call', {'tool': 'json_validate', 'payload': {'text': '{"ok": true}'}})
    record('json_validate_ok', status == 200 and body.get('ok') is True, '%s %s' % (status, body))
    status, body = request('POST', '/tools/call', {'tool': 'json_validate', 'payload': {'text': '{"ok": '}})
    record('json_validate_reports_error', status == 200 and body.get('ok') is False and body.get('errors'),
           '%s %s' % (status, body))
    status, body = request('POST', '/tools/call', {'tool': 'py_lint', 'payload': {
        'text': 'import os\nimport json\n\ndef f(x):\n    return x == None\n'}})
    joined = ' '.join(body.get('errors') or [])
    record('py_lint_real_findings', status == 200 and 'unused import' in joined and 'is not' in joined,
           'errors=%s' % body.get('errors'))

    # 3. limits and refusals are honest
    status, body = request('POST', '/tools/call', {'tool': 'rm_rf', 'payload': {'text': 'x'}})
    record('unknown_tool_refused', status == 404, '%s %s' % (status, body))
    status, body = request('POST', '/tools/call', {'tool': 'json_validate', 'payload': {'text': 'x' * 250000}})
    record('oversize_input_refused', status == 400 and 'large' in str(body.get('error', '')).lower(),
           '%s %s' % (status, body))

    # 4. disable/enable switch with honest refusal in between
    status, body = request('POST', '/tools', {'tool': 'py_lint', 'action': 'disable'})
    record('disable_tool', status == 200 and body.get('action') == 'disable', '%s %s' % (status, body))
    status, body = request('POST', '/tools/call', {'tool': 'py_lint', 'payload': {'text': 'x = 1'}})
    record('disabled_tool_refused', status == 400 and 'disabled' in str(body.get('error', '')), '%s %s' % (status, body))
    request('POST', '/tools', {'tool': 'py_lint', 'action': 'enable'})

    # 5. task -> tool call -> result in the report (job kind tool_run)
    status, body = request('POST', '/jobs', {'kind': 'tool_run', 'payload': {
        'tool': 'html_check', 'payload': {'text': '<html><body><h1>x</h1></body></html>'}}})
    ok = status in (200, 202) and body.get('id')
    job = wait_job(body.get('id', '')) if ok else {'state': 'no-job'}
    result = job.get('result') or {}
    record('tool_run_job_report', job.get('state') == 'done' and result.get('ok') is False
           and any('title' in e for e in result.get('errors') or []),
           'state=%s result=%s' % (job.get('state'), json.dumps(result)[:150]))

    # 6. journal records the calls honestly
    status, body = request('GET', '/tools/journal?limit=20')
    journal = body.get('journal') or []
    tools_seen = {e.get('tool') for e in journal}
    record('journal_has_calls', status == 200 and {'json_validate', 'py_lint', 'html_check'} <= tools_seen,
           'entries=%d tools=%s' % (len(journal), sorted(tools_seen)))

    # 7. workflow report carries tool_checks (small agent job)
    status, body = request('POST', '/jobs', {'kind': 'agent_run', 'payload': {
        'goal': 'tiny module greet.py with function hello(name) and unittest tests in test_greet.py',
        'allow_external_model': True}})
    ok = status in (200, 202) and body.get('id')
    job = wait_job(body.get('id', ''), 900) if ok else {'state': 'no-job'}
    result = job.get('result') or {}
    tool_checks = result.get('tool_checks')
    record('workflow_report_has_tool_checks', job.get('state') == 'done' and isinstance(tool_checks, list)
           and any(c.get('check', '').startswith('tool:') for c in tool_checks or []),
           'state=%s tool_checks=%s' % (job.get('state'), json.dumps(tool_checks)[:150]))
    return finish()


def finish():
    summary = {'passed': sum(1 for r in results if r['ok']), 'total': len(results), 'results': results}
    with open(REPORT, 'w') as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
    print('SUMMARY %d/%d' % (summary['passed'], summary['total']), flush=True)
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
