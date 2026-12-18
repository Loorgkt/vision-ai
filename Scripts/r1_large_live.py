"""R1 live checks on the deployed backend: big multi-file studio projects.

Case A: kind=program, at least 12 real files (creation/run/check live).
Case B: kind=app, at least 20 real files (creation/run/check + HTTP probe live).
Case C: kind=program, at least 10 files with a deliberate missing-dependency trap
        (the goal demands the `yaml` package which the stdlib-only executor lacks),
        so the real test run fails first and the live repair path must engage.
"""
import json
import os
import sys
import time
import urllib.request

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
REPORT = sys.argv[1] if len(sys.argv) > 1 else '/home/user/r1_large_live_report.json'

results = []


def record(name, ok, note):
    results.append({'id': name, 'ok': bool(ok), 'note': str(note)[:600]})
    print(('PASS ' if ok else 'FAIL ') + name + ' :: ' + str(note)[:400], flush=True)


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


def wait_job(job_id, budget=2400):
    deadline = time.time() + budget
    while time.time() < deadline:
        status, body = request('GET', '/jobs/' + job_id)
        if status == 200 and body.get('state') in ('done', 'failed', 'killed', 'cancelled'):
            return body
        time.sleep(5)
    return {'state': 'timeout'}


def run_studio(name, kind, goal, min_files, want_repair=False):
    status, body = request('POST', '/jobs', {'kind': 'studio_run', 'payload': {
        'kind': kind, 'goal': goal,
        'allow_external_model': True, 'allow_trusted_execution': True}})
    if status not in (200, 202):
        record(name, False, 'submit %s %s' % (status, body))
        return
    job = wait_job(body['id'])
    res = job.get('result') or {}
    files = res.get('files') or []
    checks = res.get('checks') or []
    ok_checks = [c for c in checks if c.get('ok')]
    repairs = res.get('repairs', 0)
    note = 'state=%s files=%d checks=%s ok=%d repairs=%s' % (
        job.get('state'), len(files), [c.get('check') for c in checks], len(ok_checks), repairs)
    ok = (job.get('state') == 'done' and len(files) >= min_files
          and bool(checks) and len(ok_checks) == len(checks))
    if want_repair:
        # Acceptance allows either convergent repair (all green) or an honest
        # report with reasons: a real failing run (evidence in the output) after
        # repair attempts was made.
        evidence = any(('FAILED' in (c.get('output_tail') or '') or
                        'Error' in (c.get('output_tail') or '')) for c in checks)
        ok = repairs >= 1 and (ok or (job.get('state') == 'done' and bool(checks) and evidence))
    record(name, ok, note)


def main():
    only = sys.argv[2] if len(sys.argv) > 2 else None

    def want(name):
        return not only or only in name

    goal_a = (
        'Create a modular python toolkit in at least 12 files: main.py entry with a --port '
        'argument (unused but accepted), modules mathx.py, textx.py, listx.py, dictx.py, timex.py, '
        'randomx.py, validatex.py, formatx.py, convertx.py, statsx.py each exposing at least two '
        'small pure functions, and test_*.py stdlib unittest tests covering every module. '
        'Tests must be hermetic and re-runnable: tempfile for file state, bind sockets to port 0.')
    if want('r1_program_12_files'):
        run_studio('r1_program_12_files', 'program', goal_a, 12)

    goal_b = (
        'Create an HTTP service in at least 20 files: app.py entry (optional --port, binds '
        '127.0.0.1, GET /health returns JSON {"status":"ok"}), and 18 separate small modules '
        'app_core.py, app_auth.py, app_cache.py, app_config.py, app_db.py, app_events.py, '
        'app_forms.py, app_jobs.py, app_jsonutil.py, app_logs.py, app_mail.py, app_metrics.py, '
        'app_queue.py, app_search.py, app_session.py, app_tasks.py, app_users.py, app_utils.py '
        'each with at least two small functions, plus test_*.py stdlib unittest tests covering '
        'every module and the /health endpoint. Tests must be hermetic and re-runnable: tempfile '
        'for file state, bind sockets to port 0 (never a fixed port).')
    if want('r1_app_20_files'):
        run_studio('r1_app_20_files', 'app', goal_b, 20)

    goal_c = (
        'Create a configuration toolkit in at least 10 files: main.py entry, a config.py that '
        'parses YAML configuration using the `yaml` package (import yaml), helpers loader.py, '
        'schema.py, merge.py, env.py, cli.py, paths.py, defaults.py, plus test_*.py stdlib '
        'unittest tests covering config parsing and every helper. Tests must be hermetic and '
        're-runnable (tempfile for file state).')
    if want('r1_program_repair_live'):
        run_studio('r1_program_repair_live', 'program', goal_c, 10, want_repair=True)

    summary = {'passed': sum(1 for r in results if r['ok']), 'total': len(results), 'results': results}
    with open(REPORT, 'w') as fh:
        json.dump(summary, fh, indent=2)
    print('SUMMARY %s/%s' % (summary['passed'], summary['total']), flush=True)
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
