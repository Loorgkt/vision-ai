"""Requirement splitter tests: no-loss contract, model budgets, 20 000-char
goal validation, and the split flow through the autonomous cycle (long goal →
logical parts → planning system) without changing the engines."""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(ROOT / 'tests-backend'))
sys.path.insert(0, str(ROOT / 'backend'))

rs = load('rs_t', 'backend/requirement_splitter.py')
vb = load('vb_rs', 'backend/vision_backend.py')
tc = load('tc_rs', 'tests-backend/test_creators.py')
autonomous = load('autonomous_rs', 'backend/autonomous.py')

# ---------------- pure splitter behaviour ----------------


def long_goal():
    return ('# ТЗ интернет-магазина\n\n## Каталог\n' + 'Товары, категории, поиск по названию. ' * 120
            + '\n\n## Заказы\n' + 'Оформление заказа, статусы, история покупок. ' * 120)


def test_split_preserves_every_character():
    goal = long_goal()
    split = rs.split_goal(goal, budget=3000)
    assert split['split'] is True
    assert len(split['parts']) >= 2
    assert ''.join(p['text'] for p in split['parts']) == goal, 'no character may be lost'
    assert all(len(p['text']) <= 3000 for p in split['parts'])
    assert all(p['title'] for p in split['parts'])


def test_short_goal_is_not_split():
    split = rs.split_goal('короткая цель')
    assert split['split'] is False
    assert split['parts'][0]['text'] == 'короткая цель'
    assert rs.digest(split) == 'короткая цель'


def test_digest_and_parts_context_are_bounded():
    goal = long_goal() + ' ещё ' + 'текст. ' * 3000
    split = rs.split_goal(goal, budget=3000)
    assert len(rs.digest(split)) <= rs.MODEL_GOAL_BUDGET
    for i in range(len(split['parts'])):
        assert len(rs.parts_context(split, i)) <= rs.MODEL_GOAL_BUDGET + 300
        assert 'часть %d из %d' % (i + 1, len(split['parts'])) in rs.parts_context(split, i)


def test_merge_requirements_keeps_all_deduplicates():
    merged = rs.merge_requirements([
        {'functional': ['a', 'b'], 'risks': ['r1']},
        {'functional': ['b', 'c'], 'risks': ['r1', 'r2'], 'constraints': ['stdlib']},
    ])
    assert merged['functional'] == ['a', 'b', 'c']
    assert merged['risks'] == ['r1', 'r2']
    assert merged['constraints'] == ['stdlib']


def test_merge_states_namespaces_task_ids():
    s1 = {'board': {'goal': '', 'tasks': [{'id': 't1', 'deps': [], 'files': ['a.py'], 'title': 'a'}]},
          'verify': {'t1': [{'spec': 'tests', 'ok': True}]}, 'files': [{'path': 'a.py', 'content': 'x'}],
          'status_counts': {'done': 1}, 'events': [], 'all_done': True}
    s2 = {'board': {'goal': '', 'tasks': [{'id': 't1', 'deps': [], 'files': ['b.py'], 'title': 'b'},
                                          {'id': 't2', 'deps': ['t1'], 'files': [], 'title': 'c'}]},
          'verify': {'t1': []}, 'files': [{'path': 'a.py', 'content': 'x'}, {'path': 'b.py', 'content': 'y'}],
          'status_counts': {'done': 2}, 'events': [], 'all_done': True}
    merged = rs.merge_states([s1, s2])
    ids = [t['id'] for t in merged['board']['tasks']]
    assert ids == ['p1_t1', 'p2_t1', 'p2_t2']
    assert merged['board']['tasks'][2]['deps'] == ['p2_t1']
    assert set(merged['verify']) == {'p1_t1', 'p2_t1'}
    assert merged['status_counts']['done'] == 3
    assert merged['files'][-1]['path'] == 'b.py'


# ---------------- 20 000-char contract ----------------


def test_goal_validators_accept_20000_and_reject_more():
    ok = {'goal': 'g' * 20000, 'allow_external_model': True}
    assert vb.validate_autonomous_run(dict(ok))['goal'] == 'g' * 20000
    vb.validate_plan_run({'goal': 'g' * 20000, 'allow_external_model': True,
                          'allow_trusted_execution': False})
    for validator, payload in (
        (vb.validate_autonomous_run, dict(ok, goal='g' * 20001)),
        (vb.validate_plan_run, {'goal': 'g' * 20001, 'allow_external_model': True,
                                'allow_trusted_execution': False}),
    ):
        try:
            validator(payload)
        except ValueError as error:
            assert 'goal' in str(error).lower()  # explicit rejection, never a silent slice
        else:
            raise AssertionError('over-limit goal accepted')


# ---------------- long goal through the autonomous cycle ----------------

BOARD = {'tasks': [
    {'id': 't1', 'title': 'catalog module and tests', 'deps': [],
     'files': ['calc.py', 'test_calc.py'], 'verify': ['tests'], 'status': 'pending'},
    {'id': 't2', 'title': 'page', 'deps': ['t1'], 'files': ['index.html'],
     'verify': ['file:index.html'], 'status': 'pending'},
]}

REQ_A = {'functional': ['catalog search'], 'constraints': ['stdlib only'], 'risks': ['none']}
REQ_B = {'functional': ['order history'], 'constraints': ['stdlib only'], 'risks': ['scale']}
DESIGN = {'components': [
    {'name': 'core', 'responsibility': 'calculation', 'files': ['calc.py', 'test_calc.py'],
     'interfaces': ['add(a, b)']},
    {'name': 'web', 'responsibility': 'page', 'files': ['index.html'], 'interfaces': []}],
    'data_model': ['numbers'], 'technology_choices': [
        {'decision': 'stack', 'options': [{'name': 'stdlib', 'pros': [], 'cons': []},
                                          {'name': 'flask', 'pros': [], 'cons': []}],
         'chosen': 'stdlib', 'rationale': 'x'}], 'risks': []}
REVIEW = {'verdict': 'pass', 'issues': [], 'checks': ['ok']}
T1 = {'files': [{'path': 'calc.py', 'content': 'def add(a, b):\n    return a + b\n'},
                {'path': 'test_calc.py', 'content': 'import unittest, calc\n\n'
                                                    'class T(unittest.TestCase):\n'
                                                    '    def test_add(self):\n'
                                                    '        self.assertEqual(calc.add(1, 2), 3)\n'}]}
T2 = {'files': [{'path': 'index.html', 'content': '<!doctype html><title>ok</title>'}]}


def executor_factory(project_dir):
    from restricted_executor import RestrictedExecutor
    return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                              memory_mb=128, network='none')


def test_long_goal_is_split_and_every_part_reaches_planning():
    goal = long_goal()  # > 6000 chars -> 2 logical parts
    gw = tc.Fake({'architect': [REQ_A, REQ_B, DESIGN] + [BOARD] * 6,
                  'reviewer': [REVIEW],
                  'developer': [T1, T2, T1, T2] + [T1, T2] * 2})
    import shutil
    shutil.rmtree('/tmp/rs_run', ignore_errors=True)  # fresh work dir: no stale checkpoints
    result = autonomous.run_autonomous(
        goal, {'allow_external_model': True, 'allow_trusted_execution': True,
               'memory_root': '/tmp/rs_memory'}, gw, Path('/tmp/rs_run') / 'w',
        executor_factory=executor_factory)

    # requirement 7: the original text is preserved in full
    assert result['goal_original'] == goal
    assert len(result['goal_parts']) == 2
    # requirement 6: split documented and both parts executed by the planner
    phases = [e['detail'] for e in result['journal']]
    assert any('goal split into 2 logical parts' in d for d in phases)
    assert any('part 1/2 executed' in d for d in phases)
    assert any('part 2/2 executed' in d for d in phases)
    # requirements merged from both parts, nothing lost
    assert 'catalog search' in result['requirements']['functional']
    assert 'order history' in result['requirements']['functional']
    assert 'scale' in result['requirements']['risks']
    # merged boards are namespaced per part
    ids = [t['id'] for t in result['board']['tasks']]
    assert ids == ['p1_t1', 'p1_t2', 'p2_t1', 'p2_t2']
    assert result['status_counts'].get('done', 0) >= 2


# ---------------- Project Journal: live event streaming ----------------

def test_journal_streams_live_events_including_plan_engine():
    """Every real action reaches the event sink as it happens (started markers,
    phase completions and PlanExecutor events), and mark_start never pollutes
    the result journal."""
    collected = []

    def sink(entry):
        collected.append(entry)

    goal = 'Build a tiny calculator: a calc module with unit tests and an index.html page'
    gw = tc.Fake({'architect': [REQ_A, DESIGN] + [BOARD] * 6,
                  'reviewer': [REVIEW],
                  'developer': [T1, T2] + [T1, T2] * 2})
    import shutil
    shutil.rmtree('/tmp/rs_run', ignore_errors=True)  # fresh work dir: no stale checkpoints
    result = autonomous.run_autonomous(
        goal, {'allow_external_model': True, 'allow_trusted_execution': True,
               'memory_root': '/tmp/rs_memory2'}, gw, Path('/tmp/rs_run') / 'j',
        executor_factory=executor_factory, event_sink=sink)

    phases = [(e.get('phase'), e.get('started')) for e in collected]
    # honest start markers for the major phases
    assert ('start', True) in phases and ('requirements', True) in phases
    assert ('plan-engine', True) in phases
    # real completion entries streamed too
    stream_done = [e for e in collected if not e.get('started')]
    assert any(e.get('phase') == 'requirements' for e in stream_done)
    assert any(e.get('phase') == 'finish' for e in stream_done)
    # PlanExecutor events stream live (plan/generate/verify)
    planner_phases = {e.get('phase') for e in collected}
    assert 'plan' in planner_phases and 'generate' in planner_phases and 'verify' in planner_phases
    # mark_start entries stay out of the result journal
    assert not any(e.get('started') for e in result['journal'])
    assert result['ok'] is True


def test_checkpoint_save_failure_is_journaled_not_fatal(monkeypatch):
    """A Project Memory write error degrades with a journal note — the run
    itself still completes and never pretends the checkpoint was saved."""
    def boom(self, *a, **k):
        raise OSError('disk full')
    monkeypatch.setattr(autonomous.project_memory.ProjectMemory, 'checkpoint', boom)
    gw = tc.Fake({'architect': [REQ_A, DESIGN] + [BOARD] * 6,
                  'reviewer': [REVIEW],
                  'developer': [T1, T2] + [T1, T2] * 2})
    import shutil
    shutil.rmtree('/tmp/qg_run', ignore_errors=True)  # fresh work dir: no stale checkpoints
    result = autonomous.run_autonomous(
        'Build a tiny calculator: a calc module with unit tests and an index.html page',
        {'allow_external_model': True, 'allow_trusted_execution': True,
         'memory_root': '/tmp/qg_memory', 'project_id': 'demo-project'},
        gw, Path('/tmp/qg_run') / 'cp',
        executor_factory=executor_factory)
    assert result['ok'] is True
    assert any('checkpoint failed' in str(e.get('detail')) for e in result['journal']),         'the save failure must be visible in the journal'
