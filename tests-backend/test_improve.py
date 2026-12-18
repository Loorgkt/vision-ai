"""R2: improve_run — analyse -> targeted edits -> real re-checks, change journal.

Uses a scripted gateway and a scripted test executor so the loop, the overlay
merge and the journal are checked deterministically; the live battery verifies
the same flow against the real model and real unittest runs.
"""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('improve', ROOT / 'backend' / 'improve.py')
improve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(improve)

FAIL_OUTPUT = ('test_a (test_calc.T.test_a) ... ok\n'
               'test_b (test_calc.T.test_b) ... FAIL\n'
               'test_c (test_calc.T.test_c) ... ERROR\n')
PASS_OUTPUT = ('test_a (test_calc.T.test_a) ... ok\n'
               'test_b (test_calc.T.test_b) ... ok\n'
               'test_c (test_calc.T.test_c) ... ok\n')

BUGGY = 'def add(a, b):\n    return a - b\n'
FIXED = 'def add(a, b):\n    return a + b\n'
TESTS = 'import unittest, calc\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n'
EXTRA = 'Notes for the project.\n'


class FakeExecutor:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.runs = 0

    def run(self, argv):
        self.runs += 1
        output = self.outputs.pop(0) if self.outputs else PASS_OUTPUT
        exit_code = 0 if 'FAIL' not in output and 'ERROR' not in output else 1
        return SimpleNamespace(argv=argv, exit_code=exit_code, stdout=output, stderr='',
                               timed_out=False, truncated=False, duration=0.0, isolated=False)


class FakeGateway:
    def __init__(self, fixed=FIXED, plan=None):
        self.fixed = fixed
        self.plan = plan or [{'path': 'calc.py', 'change': 'fix add() to actually add',
                              'reason': 'test_b fails because add subtracts'}]
        self.roles = []

    def complete(self, role, system, user):
        self.roles.append(role)
        if role == 'architect':
            return json.dumps({'improvements': self.plan}), 'fake-model'
        return json.dumps({'files': [{'path': 'calc.py', 'content': self.fixed}]}), 'fake-model'


def make_files():
    return [{'path': 'calc.py', 'content': BUGGY},
            {'path': 'test_calc.py', 'content': TESTS},
            {'path': 'README.md', 'content': EXTRA}]


def run_improve(tmp_path, executor, gateway=None, rounds=3, green_streak=2, files=None):
    runner = improve.ImproveRunner(gateway or FakeGateway(), tmp_path / 'w',
                                   executor_factory=lambda work: executor,
                                   rounds=rounds, green_streak=green_streak)
    return runner.improve('Make the calculator correct', files or make_files())


def test_improve_fixes_failures_and_journals_reasons(tmp_path):
    executor = FakeExecutor([FAIL_OUTPUT, PASS_OUTPUT, PASS_OUTPUT])
    state = run_improve(tmp_path, executor)
    base_ok = sum(1 for c in state['baseline_checks'] if c['ok'])
    final_ok = sum(1 for c in state['final_checks'] if c['ok'])
    assert state['improved'] is True
    assert final_ok > base_ok  # more real checks pass after the mode than before
    assert state['improvements_made'] == 1
    assert executor.runs == 3  # baseline + after-edit + confirmation
    entry = state['journal'][0]
    assert entry['path'] == 'calc.py'
    assert entry['reason'] == 'test_b fails because add subtracts'
    assert entry['checks_after'] > entry['checks_before']
    calc = next(f for f in state['files'] if f['path'] == 'calc.py')
    assert calc['content'] == FIXED  # targeted edit applied


def test_improve_never_deletes_files(tmp_path):
    executor = FakeExecutor([FAIL_OUTPUT, PASS_OUTPUT, PASS_OUTPUT])
    state = run_improve(tmp_path, executor)
    assert {f['path'] for f in state['files']} == {'calc.py', 'test_calc.py', 'README.md'}


def test_improve_round_cap_terminates(tmp_path):
    executor = FakeExecutor([FAIL_OUTPUT] * 10)
    state = run_improve(tmp_path, executor, rounds=3)
    assert state['improvements_made'] == 3
    assert state['improved'] is False
    assert len(state['journal']) == 3
    assert executor.runs == 4  # baseline + three improve rounds, never hangs


def test_improve_static_only_project_exits_without_executor(tmp_path):
    executor = FakeExecutor([])
    files = [{'path': 'notes.txt', 'content': 'hello'}]
    state = run_improve(tmp_path, executor, files=files)
    assert executor.runs == 0  # no tests -> no execution
    assert all(c['ok'] for c in state['final_checks'])
    assert state['journal'] == []


def test_parse_test_results_granular(tmp_path):
    checks = improve.parse_test_results(FAIL_OUTPUT)
    assert [c['check'] for c in checks] == ['unittest:test_calc.T.test_a', 'unittest:test_calc.T.test_b',
                                           'unittest:test_calc.T.test_c']
    assert [c['ok'] for c in checks] == [True, False, False]
