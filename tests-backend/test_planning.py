"""Planning Engine (module 3): DAG validation, dependency-ordered execution,
real verification, single re-planning round, resume semantics.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


planning = load('planning_t', 'backend/planning.py')
vb = load('vision_backend_t3', 'backend/vision_backend.py')
sys.path.insert(0, str(ROOT / 'sandbox'))
sys.path.insert(0, str(ROOT / 'tests-backend'))
tc = load('tc_planning', 'tests-backend/test_creators.py')


def board(*tasks):
    return {'tasks': list(tasks)}


def task(tid, deps=None, files=None, verify=None, status='pending'):
    return {'id': tid, 'title': 'task ' + tid, 'deps': deps or [],
            'files': files or [], 'verify': verify or [], 'status': status}


def test_cycle_rejected():
    with pytest.raises(planning.PlanningError):
        planning.normalize_board(board(
            task('a', deps=['b'], files=['a.py']),
            task('b', deps=['a'], files=['b.py'])))


def test_unknown_dep_and_duplicate_id_rejected():
    with pytest.raises(planning.PlanningError):
        planning.normalize_board(board(task('a', deps=['ghost'])))
    with pytest.raises(planning.PlanningError):
        planning.normalize_board(board(task('a'), task('a')))
    with pytest.raises(planning.PlanningError):
        planning.normalize_board(board(task('a', deps=['a'])))


def test_ready_tasks_respect_deps():
    b = planning.normalize_board(board(
        task('t1', files=['a.py']),
        task('t2', deps=['t1'], files=['b.py'])))
    ids = [t['id'] for t in planning.ready_tasks(b)]
    assert ids == ['t1']


def test_executor_runs_in_dependency_order(tmp_path):
    files_a = {'files': [{'path': 'a.py', 'content': 'A = 1\n'}]}
    files_b = {'files': [{'path': 'b.py', 'content': 'B = 2\n'}]}
    gw = tc.Fake({'architect': [board(
        task('t1', files=['a.py'], verify=['file:a.py']),
        task('t2', deps=['t1'], files=['b.py'], verify=['file:b.py']))],
        'developer': [files_a, files_b]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('build both modules')
    assert state['all_done'] is True
    assert [t['status'] for t in state['board']['tasks']] == ['done', 'done']
    assert sorted(f['path'] for f in state['files']) == ['a.py', 'b.py']
    phases = [e['phase'] for e in state['events']]
    assert phases.index('generate') < len(phases)
    generated = [e['task'] for e in state['events'] if e['phase'] == 'generate']
    assert generated == ['t1', 't2']  # dependency order


def test_failed_verify_triggers_single_replan(tmp_path):
    first = board(task('t1', files=['a.py'], verify=['file:missing.py']))
    second = board(task('t1', files=['a.py'], verify=['file:a.py']))
    gw = tc.Fake({'architect': [first, second],
                  'developer': [{'files': [{'path': 'a.py', 'content': 'A = 1\n'}]}]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')  # no executor: tests verify would fail
    state = runner.run('build module')
    phases = [e['phase'] for e in state['events']]
    assert 'replan' in phases, state['events']
    assert state['all_done'] is True, state['board']
    assert gw.counts.get('architect') == 2


def test_resume_skips_done_tasks(tmp_path):
    resume_board = board(
        task('t1', files=['a.py'], verify=['file:a.py'], status='done'),
        task('t2', deps=['t1'], files=['b.py'], verify=['file:b.py']))
    gw = tc.Fake({'developer': [{'files': [{'path': 'b.py', 'content': 'B = 2\n'}]}]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('continue', board=resume_board,
                       files=[{'path': 'a.py', 'content': 'A = 1\n'}])
    assert state['all_done'] is True
    assert gw.counts.get('architect') is None  # no new planning
    assert gw.counts.get('developer') == 1  # only the pending task's files


def test_verify_tests_runs_real_unittest(tmp_path):
    def factory(project_dir):
        from restricted_executor import RestrictedExecutor
        return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                                  memory_mb=128, network='none')

    good = [{'path': 'm.py', 'content': 'V = 1\n'},
            {'path': 'test_m.py', 'content': 'import unittest, m\n\nclass T(unittest.TestCase):\n'
                                             '    def test_v(self):\n        self.assertEqual(m.V, 1)\n'}]
    outcomes = planning.run_verify(['tests'], good, factory)
    assert outcomes[0]['ok'] is True, outcomes
    bad = [{'path': 'm.py', 'content': 'V = 1\n'},
           {'path': 'test_m.py', 'content': 'import unittest, m\n\nclass T(unittest.TestCase):\n'
                                            '    def test_v(self):\n        self.assertEqual(m.V, 2)\n'}]
    outcomes = planning.run_verify(['tests'], bad, factory)
    assert outcomes[0]['ok'] is False


def test_validate_plan_run_shapes():
    payload = {'goal': 'build', 'allow_external_model': True, 'allow_trusted_execution': False}
    assert vb.validate_plan_run(payload) is True
    with pytest.raises(ValueError):
        vb.validate_plan_run({'goal': 'x', 'allow_external_model': False, 'allow_trusted_execution': False})
    with pytest.raises(ValueError):
        vb.validate_plan_run({'goal': 'x', 'allow_external_model': True, 'allow_trusted_execution': 'yes'})
    with pytest.raises(ValueError):
        vb.validate_plan_run({'goal': 'x', 'allow_external_model': True, 'allow_trusted_execution': True,
                              'extra': 1})
