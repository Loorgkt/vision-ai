"""R2 live check on the deployed backend: improve_run on a deliberately flawed project.

calc.py has a clamp() boundary bug and average() crashes on an empty list;
test_calc.py has 4 tests of which 2 fail. After improve_run the real unittest
must pass strictly more checks than before, with a change journal, and no file
may disappear.
"""
import json
import os
import sys
import time
import urllib.request

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
REPORT = sys.argv[1] if len(sys.argv) > 1 else '/home/user/r2_improve_live_report.json'

CALC = '''def clamp(value, low, high):
    if value < low:
        return value
    if value > high:
        return high
    return value


def average(numbers):
    return sum(numbers) / len(numbers)


def add(a, b):
    return a + b
'''

TESTS = '''import unittest
import calc


class T(unittest.TestCase):
    def test_add(self):
        self.assertEqual(calc.add(2, 3), 5)

    def test_clamp_low(self):
        self.assertEqual(calc.clamp(-5, 0, 10), 0)

    def test_clamp_high(self):
        self.assertEqual(calc.clamp(15, 0, 10), 10)

    def test_average_empty(self):
        self.assertIsNone(calc.average([]))
'''

FILES = [
    {'path': 'calc.py', 'content': CALC},
    {'path': 'test_calc.py', 'content': TESTS},
    {'path': 'README.md', 'content': 'Calculator project.\n'},
]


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


def main():
    status, body = request('POST', '/jobs', {'kind': 'improve_run', 'payload': {
        'files': FILES,
        'goal': 'Fix the failing behaviour and harden the edge cases of this calculator project.',
        'allow_external_model': True, 'allow_trusted_execution': True}})
    if status not in (200, 202):
        print('FAIL submit %s %s' % (status, body))
        return 1
    job_id = body['id']
    print('submitted', job_id[:8], flush=True)
    job = {}
    deadline = time.time() + 1500
    while time.time() < deadline:
        st, job = request('GET', '/jobs/' + job_id)
        if st == 200 and job.get('state') in ('done', 'failed', 'killed', 'cancelled'):
            break
        time.sleep(5)
    res = job.get('result') or {}
    baseline = [c for c in (res.get('baseline_checks') or []) if c.get('ok')]
    final = [c for c in (res.get('final_checks') or []) if c.get('ok')]
    journal = res.get('journal') or []
    names = {f['path'] for f in (res.get('files') or [])}
    checks = [
        ('state_done', job.get('state') == 'done', job.get('state')),
        ('more_checks_green', len(final) > len(baseline), '%d -> %d' % (len(baseline), len(final))),
        ('improved_flag', res.get('improved') is True, res.get('improved')),
        ('journal_has_reasons', bool(journal) and all(e.get('reason') for e in journal), len(journal)),
        ('files_not_deleted', {'calc.py', 'test_calc.py', 'README.md'} <= names, sorted(names)),
    ]
    ok = all(c[1] for c in checks)
    for name, passed, note in checks:
        print(('PASS ' if passed else 'FAIL ') + name + ' :: ' + str(note), flush=True)
    summary = {'passed': sum(1 for c in checks if c[1]), 'total': len(checks),
               'checks': [{'id': c[0], 'ok': c[1], 'note': str(c[2])} for c in checks],
               'journal': journal, 'baseline_ok': len(baseline), 'final_ok': len(final)}
    with open(REPORT, 'w') as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
    print('SUMMARY %d/%d' % (summary['passed'], summary['total']), flush=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
