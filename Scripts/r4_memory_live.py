"""R4 live check on the deployed backend: create → REAL service restart → continue.

The restart is real: the script triggers a Railway redeploy of the backend
service and waits for it to answer again, then proves the project archive
(history and files) survived and accepts a continuation version.
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
RAILWAY = os.environ.get('RAILWAY_TOKEN', '')
REPORT = sys.argv[1] if len(sys.argv) > 1 else '/home/user/r4_memory_live_report.json'

FILES_V1 = [
    {'path': 'planner.py', 'content': 'def plan(day):\n    return ["focus", "build", "review"]\n'},
    {'path': 'test_planner.py', 'content': 'import unittest\nimport planner\n\nclass T(unittest.TestCase):\n'
                                          '    def test_plan(self):\n        self.assertEqual(len(planner.plan("mon")), 3)\n'},
    {'path': 'README.md', 'content': 'Daily planner project.\n'},
]
FILES_V2 = [
    {'path': 'planner.py', 'content': 'def plan(day):\n    return ["focus", "build", "review", "ship"]\n'},
    {'path': 'test_planner.py', 'content': 'import unittest\nimport planner\n\nclass T(unittest.TestCase):\n'
                                          '    def test_plan(self):\n        self.assertEqual(len(planner.plan("mon")), 4)\n'},
    {'path': 'README.md', 'content': 'Daily planner project.\nRevision two ships the plan.\n'},
]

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


def restart_service():
    gql = ('mutation { serviceInstanceRedeploy(serviceId: "2d8bad86-fcd6-4ad3-99f8-a4679b3ec1d2", '
           'environmentId: "38f459d9-8f81-4427-8771-d43b73eab57e") }')
    raw = subprocess.run(['curl', '-sS', 'https://backboard.railway.com/graphql/v2',
                          '-H', 'authorization: Bearer ' + RAILWAY, '-H', 'content-type: application/json',
                          '-H', 'User-Agent: curl/8.5.0', '--data', json.dumps({'query': gql})],
                         capture_output=True, text=True, timeout=90).stdout
    return 'errors' not in raw


def wait_service(deadline_s=600):
    time.sleep(25)  # the container is down while restarting
    deadline = time.time() + deadline_s
    while time.time() < deadline:
        status, _body = request('GET', '/health')
        if status == 200:
            return True
        time.sleep(5)
    return False


def main():
    # 1. create
    status, body = request('POST', '/projects', {
        'name': 'Planner R4 live',
        'goal': 'daily planner with tests',
        'files': FILES_V1,
        'note': 'created by the R4 live check',
        'checks': [{'check': 'unittest:test_planner.T.test_plan', 'ok': True}],
    })
    ok = status == 201 and body.get('id') and body.get('version') == 1
    record('create_project', ok, '%s %s' % (status, body))
    if not ok:
        return finish()
    pid = body['id']

    # 2. read before restart
    status, body = request('GET', '/projects/' + pid)
    ok = status == 200 and body.get('name') == 'Planner R4 live' and len(body.get('files') or []) == 3
    record('read_before_restart', ok, 'status %s versions=%s' % (status, [v['version'] for v in body.get('versions', [])]))

    # 3. REAL restart
    issued = restart_service()
    up = wait_service() if issued else False
    record('service_restarted', issued and up, 'redeploy issued=%s service back=%s' % (issued, up))

    # 4. read after restart — history and files must be intact
    status, body = request('GET', '/projects/' + pid)
    ok = (status == 200 and body.get('name') == 'Planner R4 live'
          and [f['path'] for f in body.get('files') or []] == ['planner.py', 'test_planner.py', 'README.md'])
    record('history_survived_restart', ok, 'status %s versions=%s' % (
        status, [v['version'] for v in (body.get('versions') or [])]))

    # 5. continue: new version
    status, body = request('POST', '/projects/' + pid + '/versions', {
        'files': FILES_V2, 'note': 'continued after restart', 'job_id': None})
    ok = status == 200 and body.get('version') == 2
    record('continue_with_version_2', ok, '%s %s' % (status, body))

    # 6. search finds records
    status, body = request('GET', '/projects?query=planner%20ships')
    ok = status == 200 and any(r.get('id') == pid for r in body.get('results') or [])
    record('search_finds_history', ok, 'hits=%d' % len(body.get('results') or []))

    # 7. model context
    status, body = request('GET', '/projects/' + pid + '/context')
    ok = (status == 200 and body.get('latest', {}).get('version') == 2
          and body.get('latest', {}).get('note') == 'continued after restart'
          and len(body.get('versions') or []) == 2)
    record('model_context', ok, 'versions=%s latest_note=%r' % (
        [v['version'] for v in body.get('versions') or []], body.get('latest', {}).get('note')))
    return finish(pid)


def finish(pid=None):
    summary = {'passed': sum(1 for r in results if r['ok']), 'total': len(results), 'results': results,
               'project_id': pid}
    with open(REPORT, 'w') as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
    print('SUMMARY %d/%d' % (summary['passed'], summary['total']), flush=True)
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
