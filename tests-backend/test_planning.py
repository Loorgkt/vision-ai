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
    # 'tests:a.py' fails honestly at the early check (no trusted execution /
    # no test module) — F1 forbids verify specs outside the task manifest
    first = board(task('t1', files=['a.py'], verify=['tests:a.py']))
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


def test_tests_verify_scoped_to_task_files():
    def factory(project_dir):
        from restricted_executor import RestrictedExecutor
        return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                                  memory_mb=128, network='none')

    files = [
        {'path': 'a.py', 'content': 'VA = 1\n'},
        {'path': 'test_a.py', 'content': 'import unittest, a\n\nclass T(unittest.TestCase):\n'
                                         '    def test_a(self):\n        self.assertEqual(a.VA, 1)\n'},
        {'path': 'broken.py', 'content': 'import missing_module_xyz\n'},
        {'path': 'test_broken.py', 'content': 'import unittest, broken\n\nclass T(unittest.TestCase):\n'
                                              '    def test_b(self):\n        assert True\n'},
    ]
    # scoped to task A only: the broken module must NOT affect this task
    outcomes = planning.run_verify(['tests'], files, factory, scope=['a.py', 'test_a.py'])
    assert outcomes[0]['ok'] is True, outcomes
    # unscoped aggregate run DOES see the broken module
    outcomes = planning.run_verify(['tests'], files, factory)
    assert outcomes[0]['ok'] is False


def test_failed_task_does_not_block_other_branches(tmp_path):
    first = board(
        task('t1', files=['a.py'], verify=['tests:a.py']),
        task('t2', files=['b.py'], verify=['file:b.py']))
    gw = tc.Fake({'architect': [first],
                  'developer': [{'files': [{'path': 'a.py', 'content': 'A = 1\n'}]},
                                {'files': [{'path': 'b.py', 'content': 'B = 2\n'}]}]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('two branches')
    statuses = {t['id']: t['status'] for t in state['board']['tasks']}
    assert statuses['t1'] == 'failed'
    assert statuses['t2'] == 'done'  # independent work continues
    assert state['all_done'] is False
    assert state['blocked'] == []


def test_deferred_tests_cross_file_layout(tmp_path):
    """A module task whose tests live in a later task is judged at the post-pass."""
    b = board(
        task('t1', files=['calc.py'], verify=['tests']),
        task('t2', files=['tests/test_calc.py'], verify=['tests'], deps=['t1']))
    gw = tc.Fake({'architect': [b],
                  'developer': [
                      {'files': [{'path': 'calc.py',
                                  'content': 'def add(a, b):\n    return a + b\n'}]},
                      {'files': [{'path': 'tests/test_calc.py',
                                  'content': 'import unittest, calc\n\n'
                                             'class T(unittest.TestCase):\n'
                                             '    def test_add(self):\n        self.assertEqual(calc.add(1, 2), 3)\n'}]}]})
    def factory(project_dir):
        from restricted_executor import RestrictedExecutor
        return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                                  memory_mb=128, network='none')

    runner = planning.PlanExecutor(gw, tmp_path / 'w', executor_factory=factory)
    state = runner.run('calc')
    statuses = {t['id']: t['status'] for t in state['board']['tasks']}
    assert statuses == {'t1': 'done', 't2': 'done'}, statuses
    assert state['all_done'] and state['final_tests'] and state['final_tests'][0]['ok']
    phases = [e['phase'] for e in state['events']]
    assert phases.count('verify-late') == 2


def test_scope_matching_handles_package_imports():
    files = [
        {'path': 'task_manager/storage.py', 'content': 'def load():\n    return []\n'},
        {'path': 'tests/test_storage.py',
         'content': 'import unittest\nfrom task_manager.storage import load\n\n'
                    'class T(unittest.TestCase):\n    def test_l(self):\n        self.assertEqual(load(), [])\n'},
        {'path': 'tests/test_unrelated.py',
         'content': 'import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        pass\n'},
    ]
    scope = planning._test_scope_for(['task_manager/storage.py'], files)
    assert scope == ['tests/test_storage.py'], scope


def test_non_testable_tasks_pass_without_tests():
    """__init__/config/static-only tasks with verify tests are not coverage gaps."""
    def factory(project_dir):
        from restricted_executor import RestrictedExecutor
        return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                                  memory_mb=128, network='none')
    outcomes = planning.run_verify(['tests'], [{'path': 'pkg/__init__.py', 'content': ''}],
                                   factory, scope=['pkg/__init__.py'])
    assert outcomes[0]['ok'] is True, outcomes
    outcomes = planning.run_verify(['tests'], [{'path': 'pkg/core.py', 'content': 'X = 1\n'}],
                                   factory, scope=['pkg/core.py'])
    assert outcomes[0]['ok'] is False  # real code without tests stays a gap


def test_repair_loop_fixes_failing_task(tmp_path):
    def factory(project_dir):
        from restricted_executor import RestrictedExecutor
        return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                                  memory_mb=128, network='none')

    broken = {'files': [{'path': 'mod.py', 'content': 'def add(a, b):\n    return a - b\n'},
                        {'path': 'test_mod.py',
                         'content': 'import unittest, mod\n\nclass T(unittest.TestCase):\n'
                                    '    def test_add(self):\n        self.assertEqual(mod.add(1, 2), 3)\n'}]}
    fixed = {'files': [{'path': 'mod.py', 'content': 'def add(a, b):\n    return a + b\n'}]}
    b = board(task('t1', files=['mod.py', 'test_mod.py'], verify=['tests']))
    gw = tc.Fake({'architect': [b], 'developer': [broken, fixed]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w', executor_factory=factory)
    state = runner.run('math module')
    statuses = {t['id']: t['status'] for t in state['board']['tasks']}
    assert statuses == {'t1': 'done'}, statuses
    phases = [e['phase'] for e in state['events']]
    assert 'repair' in phases and phases.count('verify-late') == 1
    final = {f['path']: f['content'] for f in state['files']}
    assert 'a + b' in final['mod.py']


def test_scope_matches_from_package_import():
    files = [
        {'path': 'task_manager/storage.py', 'content': 'def load():\n    return []\n'},
        {'path': 'tests/test_all.py',
         'content': 'import unittest\nfrom task_manager import storage\n\n'
                    'class T(unittest.TestCase):\n    def test_l(self):\n        self.assertEqual(storage.load(), [])\n'},
    ]
    scope = planning._test_scope_for(['task_manager/storage.py'], files)
    assert scope == ['tests/test_all.py'], scope


def test_checkpoint_key_survives_volatile_context(tmp_path):
    """Ключ чекпоинта отделён от model-facing goal: изменчивый resume-контекст
    (таймстемпы) в goal НЕ инвалидирует сохранённую работу (регрессия 6c99029d)."""
    runner = _runner(tmp_path) if '_runner' in globals() else None
    import planning as planning_mod
    executor = planning_mod.PlanExecutor(object(), tmp_path)  # no gateway calls
    board = {'summary': 's', 'steps': [], 'files': ['a.py'],
             'tasks': [{'id': 't1', 'title': 'a', 'deps': [], 'files': ['a.py'],
                        'verify': ['tests'], 'status': 'done'}]}
    files = [{'path': 'a.py', 'content': 'x = 1\n'}]
    ckpt = tmp_path / 'plan-run-checkpoint.json'
    executor._save_run_checkpoint(str(ckpt), 'goal + volatile v1', board, files,
                                  key='goal', verify={'t1': [{'spec': 'tests', 'ok': True}]},
                                  repair_history=[{'task': 't1', 'attempt': 1}])
    # the goal string changed (resume context) but the stable key matches
    restored = executor._load_run_checkpoint(str(ckpt), 'goal + volatile v2', key='goal')
    assert restored is not None
    assert restored['board']['tasks'][0]['status'] == 'done'
    assert restored['files'] == files
    assert restored['verify']['t1'][0]['ok'] is True
    assert restored['repair_history'][0]['task'] == 't1'
    # without a stable key the volatile goal must NOT match (old behavior)
    assert executor._load_run_checkpoint(str(ckpt), 'goal + volatile v2') is None


def test_generation_prompt_has_no_copyable_import_example():
    """Регрессия живого провала (задача 79af0291): модель копировала пример
    импорта из промпта дословно (from task_manager.storage import x) в код,
    и реальные тесты падали. Пример должен быть явно-фиктивным и запрещённым
    к копированию."""
    import planning as planning_mod
    from pathlib import Path
    source = Path(planning_mod.__file__).read_text(encoding='utf-8')
    assert 'task_manager.storage' not in source        # no copyable example left
    assert 'never invent package names' in source      # flat-layout guidance kept


def test_directory_like_file_paths_rejected():
    """A manifest entry must be a CONCRETE file: 'src/' can never be generated
    (live job a000e7cf died on exactly this) -> corrective retry for the
    architect, not a doomed generate round."""
    board = {'tasks': [
        {'id': 't1', 'title': 'core', 'deps': [], 'files': ['src/'], 'verify': []}]}
    with pytest.raises(planning.PlanningError) as exc:
        planning.normalize_board(board)
    assert 'CONCRETE' in str(exc.value)
    board['tasks'][0]['files'] = ['src/core.py']
    ok = planning.normalize_board(board)
    assert ok['tasks'][0]['files'] == ['src/core.py']


def test_verify_specs_must_reference_own_manifest():
    """F1 (job 1ccde8a8): 'file:X'/'tool:n:X' may only reference the task's OWN
    files — a cross-task reference can never pass the early check."""
    live_shape = board(
        task('t_calc', files=['calc.py'], verify=['file:calc_test.py']),
        task('t_tests', deps=['t_calc'], files=['calc_test.py'], verify=['tests']))
    with pytest.raises(planning.PlanningError) as exc:
        planning.normalize_board(live_shape)
    msg = str(exc.value)
    assert 'calc_test.py' in msg and 't_tests' in msg   # points at the owner
    with pytest.raises(planning.PlanningError):
        planning.normalize_board(board(task('t1', files=['a.py'], verify=['file:ghost.py'])))
    with pytest.raises(planning.PlanningError):
        planning.normalize_board(board(task('t1', files=['a.py'], verify=['tool:lint:ghost.py'])))
    ok = planning.normalize_board(board(task('t1', files=['a.py'],
                                             verify=['file:a.py', 'tests'])))
    assert ok['tasks'][0]['verify'] == ['file:a.py', 'tests']


def test_replan_regenerates_done_task_with_new_manifest(tmp_path):
    """F2: after replan a done task whose NEW manifest is not fully generated
    returns to pending and produces the missing files."""
    first = board(task('t1', files=['a.py'], verify=['file:a.py']),
                  task('t2', files=['b.py'], verify=['file:b.py']))
    second = board(task('t1', files=['a.py', 'helper.py'], verify=['file:helper.py']),
                   task('t2', files=['b.py'], verify=['file:b.py']))
    wrong = {'files': [{'path': 'zzz.py', 'content': 'Z = 0\n'}]}
    gw = tc.Fake({'architect': [first, second],
                  'developer': [{'files': [{'path': 'a.py', 'content': 'A = 1\n'}]},
                                wrong, wrong, wrong,   # 3 corrective retries fail
                                {'files': [{'path': 'helper.py', 'content': 'H = 3\n'}]},
                                {'files': [{'path': 'b.py', 'content': 'B = 2\n'}]}]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('grow manifest')
    paths = sorted(f['path'] for f in state['files'])
    assert paths == ['a.py', 'b.py', 'helper.py'], paths
    statuses = {t['id']: t['status'] for t in state['board']['tasks']}
    assert statuses == {'t1': 'done', 't2': 'done'}, statuses


def test_verify_runs_tests_py_module_and_reports_result():
    """Regression (capability benchmark R5): a test module named tests.py must be
    EXECUTED. The old 'test_' prefix detector reported 'no test modules exercise
    this task code' and never ran the tests, leaving repair waves blind."""
    import subprocess
    import types

    class RealExec:
        def __init__(self, project_dir):
            self.project_dir = project_dir

        def run(self, argv):
            proc = subprocess.run(argv, cwd=self.project_dir, capture_output=True,
                                  text=True, timeout=120)
            return types.SimpleNamespace(exit_code=proc.returncode, timed_out=False,
                                         stdout=proc.stdout, stderr=proc.stderr)

    files = [
        {'path': 'calc.py', 'content': 'def add(a, b):\n    return a + b\n'},
        {'path': 'tests.py', 'content': (
            'import unittest\nfrom calc import add\n\n'
            'class T(unittest.TestCase):\n'
            '    def test_add(self):\n'
            '        self.assertEqual(add(1, 2), 3)\n')},
    ]
    outcomes = planning.run_verify(['tests'], files, executor_factory=RealExec)
    tests = {o['spec']: o for o in outcomes}['tests']
    assert tests['status'] == 'passed', tests
    assert tests['ok'] is True

    bad = [dict(files[0]),
           {'path': 'tests.py', 'content': files[1]['content'].replace('3)', '4)')}]
    outcomes = planning.run_verify(['tests'], bad, executor_factory=RealExec)
    tests = {o['spec']: o for o in outcomes}['tests']
    assert tests['status'] == 'failed', tests


# ---- Smart Repair Engine FIX: syntax gate, failure excerpts, bug #4 ----

def test_validate_files_strict_rejects_broken_python_and_recovers_escapes():
    with pytest.raises(Exception) as err:
        planning._validate_files_strict(
            {'files': [{'path': 'app.py', 'content': 'def f(:\n    pass\n'}]})
    assert 'syntax error' in str(err.value) and 'app.py' in str(err.value)
    # flat-map reply shape is tolerated (the observed generate-error shape)
    ok = planning._validate_files_strict({'a.py': 'x = 1\n', 'b.py': 'y = 2\n'})
    assert [f['path'] for f in ok] == ['a.py', 'b.py']
    # the literal-\n artifact is auto-recovered BEFORE the gate
    got = planning._validate_files_strict(
        {'files': [{'path': 'app.py', 'content': 'x = 1\\ny = 2\\nprint(x + y)'}]})
    assert got[0]['content'].count('\n') == 2 and '\\n' not in got[0]['content']


def test_excerpt_failures_keeps_names_tracebacks_and_asserts():
    log = ('test_a (m.T) ... ok\n'
           '======================================================================\n'
           'FAIL: test_v (m.T)\n'
           '----------------------------------------------------------------------\n'
           'Traceback (most recent call last):\n'
           '  File "test_m.py", line 5, in test_v\n'
           '    self.assertEqual(m.V, 2)\n'
           'AssertionError: 1 != 2\n'
           '\n'
           '----------------------------------------------------------------------\n'
           'Ran 1 test in 0.001s\n'
           '\n'
           'FAILED (failures=1)\n')
    ex = planning._excerpt_failures(log)
    assert 'FAIL: test_v (m.T)' in ex
    assert 'Traceback (most recent call last)' in ex
    assert 'AssertionError: 1 != 2' in ex
    assert 'FAILED (failures=1)' in ex
    assert 'test_a' not in ex  # passing noise dropped


def test_verify_scope_falls_back_to_real_suite(tmp_path):
    """Bug #4 fix: integration tests that do not import the task code still
    RUN (full-suite fallback) instead of an unfixable 'tests not run'."""
    def factory(project_dir):
        from restricted_executor import RestrictedExecutor
        return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                                  memory_mb=128, network='none')
    files = [{'path': 'app.py', 'content': 'V = 1\n'},
             {'path': 'tests/test_integration.py',
              'content': 'import unittest\nclass T(unittest.TestCase):\n'
                         '    def test_live(self):\n        self.assertTrue(True)\n'}]
    outcomes = planning.run_verify(['tests'], files, factory, scope=['app.py'])
    assert outcomes[0]['ok'] is True, outcomes
    assert 'fallback: full suite' in outcomes[0]['detail']
    # a project WITHOUT any test module is still honestly not_run
    outcomes = planning.run_verify(['tests'], files[:1], factory, scope=['app.py'])
    assert outcomes[0]['ok'] is False and outcomes[0]['status'] == 'not_run'


def test_failure_report_is_structured_and_bounded():
    outcomes = [
        {'spec': 'tests', 'ok': False, 'status': 'failed',
         'detail': 'FAIL: test_x (m.T)\nAssertionError: 1 != 2\n' + 'x' * 5000},
        {'spec': 'contract', 'ok': False, 'status': 'failed',
         'detail': 'missing export add_item', 'related': ['logic.py', 'gui.py']},
        {'spec': 'component', 'ok': True, 'status': 'passed'},
    ]
    report = planning._failure_report(outcomes)
    assert 'CHECK tests [failed]' in report
    assert 'CHECK contract [failed]' in report
    assert 'RELATED: logic.py, gui.py' in report
    assert 'CHECK component' not in report
    assert len(report) <= 3000


def test_board_tolerates_bare_string_shapes():
    """Minor model sloppiness is flattened (documented intent of
    normalize_board): 'verify'/'deps'/'files' as bare strings — the architect
    must not crash the whole run over a format detail."""
    b = planning.normalize_board({'tasks': [
        {'id': 't1', 'title': 'one', 'deps': [], 'files': 'a.py',
         'verify': 'tests', 'status': 'pending'},
        {'id': 't2', 'title': 'two', 'deps': 't1', 'files': ['b.py'],
         'verify': ['tests'], 'status': 'pending'},
    ]})
    t1 = b['tasks'][0]
    assert t1['files'] == ['a.py'] and t1['verify'] == ['tests']
    assert b['tasks'][1]['deps'] == ['t1']


def test_unknown_tool_name_is_a_plan_error_and_verify_failure():
    """Live crash 'ToolError: Unknown tool' must never kill the run: the
    architect gets a corrective plan error, run_verify an honest failure."""
    with pytest.raises(planning.PlanningError) as err:
        planning.normalize_board(board(
            task('t1', files=['a.py'], verify=['tool:check_imports:a.py'])))
    assert 'unknown tool' in str(err.value) and 'available tools' in str(err.value)
    # a real tool name passes the plan
    planning.normalize_board(board(
        task('t1', files=['a.py'], verify=['tool:py_lint:a.py'])))
    # run_verify reports the unknown tool as a FAILED outcome, not a crash
    outcomes = planning.run_verify(['tool:ghost:a.py'],
                                   [{'path': 'a.py', 'content': 'x = 1\n'}])
    assert outcomes[0]['ok'] is False and 'available tools' in outcomes[0]['detail']
