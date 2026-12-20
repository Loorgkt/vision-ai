"""Autonomous Engineer LEVEL 3: the unified cycle must compose the existing
engines (no duplication), reason before coding (requirements -> design ->
self-check), coordinate components, diagnose failures and keep one shared
journal. Knowledge must reach the developer; refusals stay honest."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(ROOT / 'sandbox'))
sys.path.insert(0, str(ROOT / 'tests-backend'))
sys.path.insert(0, str(ROOT / 'backend'))
tc = load('tc_auto', 'tests-backend/test_creators.py')
autonomous = load('autonomous_t', 'backend/autonomous.py')
planning = load('planning_t3', 'backend/planning.py')

BOARD = {'tasks': [
    {'id': 't1', 'title': 'calculator module and tests', 'deps': [],
     'files': ['calc.py', 'test_calc.py'], 'verify': ['tests'], 'status': 'pending'},
    {'id': 't2', 'title': 'static page', 'deps': ['t1'],
     'files': ['index.html'], 'verify': ['file:index.html'], 'status': 'pending'},
]}

REQUIREMENTS = {'functional': ['add numbers', 'show a page'],
                'non_functional': ['simple'], 'constraints': ['stdlib only'],
                'risks': ['none'], 'assumptions': ['python 3.13']}

DESIGN = {'components': [
    {'name': 'core', 'responsibility': 'calculation', 'files': ['calc.py', 'test_calc.py'],
     'interfaces': ['add(a, b)']},
    {'name': 'web', 'responsibility': 'page', 'files': ['index.html'], 'interfaces': []},
], 'data_model': ['numbers in memory'],
    'technology_choices': [
        {'decision': 'server stack', 'options': [
            {'name': 'stdlib', 'pros': ['no deps'], 'cons': ['basic']},
            {'name': 'flask', 'pros': ['nice'], 'cons': ['dependency']}],
         'chosen': 'stdlib', 'rationale': 'goal says stdlib'}],
    'risks': []}

REVIEW_PASS = {'verdict': 'pass', 'issues': [], 'checks': ['components cover the goal']}

T1_FILES = {'files': [
    {'path': 'calc.py', 'content': 'def add(a, b):\n    return a + b\n'},
    {'path': 'test_calc.py', 'content': 'import unittest, calc\n\n'
                                        'class T(unittest.TestCase):\n'
                                        '    def test_add(self):\n        self.assertEqual(calc.add(1, 2), 3)\n'},
]}
T2_FILES = {'files': [
    {'path': 'index.html', 'content': '<!doctype html><html><head><title>Calc</title></head>'
                                      '<body><h1>Calc</h1></body></html>'},
]}


def scripts(board=BOARD, developer=(T1_FILES, T2_FILES), reviewer=REVIEW_PASS):
    """Full role script for the L3 cycle: architect serves requirements, design
    and (inside the planning engine) the task board — in that order."""
    return {'architect': [REQUIREMENTS, DESIGN, board] + [board] * 2,
            'reviewer': [reviewer],
            'developer': list(developer)}


def executor_factory(project_dir):
    from restricted_executor import RestrictedExecutor
    return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                              memory_mb=128, network='none')


def run(goal='Build a tiny calculator: a calc module with unit tests and an index.html page',
        gw=None, options=None, browser_factory=None):
    gw = gw or tc.Fake(scripts())
    import shutil
    shutil.rmtree('/tmp/auto_l3', ignore_errors=True)  # fresh work dir: no stale checkpoints
    opts = {'allow_external_model': True, 'allow_trusted_execution': True}
    opts.update(options or {})
    if 'memory_root' not in opts:
        opts['memory_root'] = '/tmp/auto_l3_memory'
    return autonomous.run_autonomous(goal, opts, gw, Path('/tmp/auto_l3') / 'w',
                                     executor_factory=executor_factory,
                                     browser_factory=browser_factory), gw


def test_full_l3_cycle_composes_engines_and_journals():
    result, gw = run()
    assert result['ok'] is True
    assert result['status_counts']['done'] == 2
    # reasoning happened before code
    assert result['requirements']['functional']
    assert result['design']['components'] and result['design']['technology_choices'][0]['chosen']
    assert result['review']['verdict'] == 'pass'
    assert result['decision_log'], 'design decisions must be logged'
    # quality + build ran (success journal lines strictly)
    qstep = next(e for e in result['journal'] if e['phase'] == 'quality')
    assert qstep['detail'] == 'general checks executed', qstep
    assert result['build']['ok'] and result['build']['artifact']['name'].endswith('tar.gz')
    phases = [e['phase'] for e in result['journal']]
    for required in ('requirements', 'architecture', 'design-review', 'coordinator',
                     'knowledge', 'plan-engine', 'quality', 'build', 'finish'):
        assert required in phases, required
    steps = [e['step'] for e in result['journal']]
    assert steps == list(range(1, len(steps) + 1))


def test_knowledge_is_passed_to_the_developer():
    result, gw = run(goal='Build a tiny calculator using json persistence with stdlib unittest tests')
    dev_prompts = gw.contexts.get('developer', [])
    assert dev_prompts, 'developer was never called'
    assert any('Relevant reference (offline knowledge base)' in p for p in dev_prompts)


def test_review_can_force_one_refinement():
    review = {'verdict': 'revise', 'issues': ['payments component missing'], 'checks': []}
    refined = dict(DESIGN)
    refined['components'] = DESIGN['components'] + [
        {'name': 'payments', 'responsibility': 'pay', 'files': ['pay.py'], 'interfaces': []}]
    result, gw = run(gw=tc.Fake(scripts(reviewer=review)) | {} if False else tc.Fake({
        'architect': [REQUIREMENTS, DESIGN, refined, BOARD, BOARD],
        'reviewer': [review],
        'developer': [T1_FILES, T2_FILES]}))
    phases = [e['phase'] for e in result['journal']]
    assert 'design-review' in phases
    refined_steps = [e for e in result['journal']
                     if e['phase'] == 'architecture' and 'refined' in e['detail']]
    assert refined_steps, 'a revise verdict must trigger exactly one refinement'


def test_webcheck_requires_browser_consent():
    with pytest.raises(autonomous.AutonomousError, match='allow_browser_control'):
        run(options={'webcheck_url': 'https://example.com'})


def test_webcheck_runs_only_with_consent_and_is_journaled():
    class FakeBrowser:
        def navigate(self, url):
            return {'ok': True, 'url': url, 'title': 'Example Domain'}

        def wait(self, s):
            return {'ok': True}

        def read_text(self, t):
            return {'ok': True, 'text': 'hello public page'}

        def close(self):
            return {'ok': True}

    result, gw = run(options={'webcheck_url': 'https://example.com/live',
                              'allow_browser_control': True},
                     browser_factory=FakeBrowser)
    assert result['webcheck']['ok'] is True
    assert any(e['phase'] == 'webcheck' for e in result['journal'])


def test_build_refusal_propagates_honestly():
    result, gw = run(options={'build_kind': 'godot_pc'})
    build_steps = [e for e in result['journal'] if e['phase'] == 'build']
    assert build_steps and build_steps[0].get('ok') is False
    assert result['ok'] is False


def test_failed_work_is_never_reported_ok():
    bad_board = {'tasks': [{'id': 't1', 'title': 'broken', 'deps': [],
                            'files': ['x.py'], 'verify': ['file:missing.py'], 'status': 'pending'}]}
    gw = tc.Fake({'architect': [REQUIREMENTS, DESIGN, bad_board, bad_board],
                  'reviewer': [REVIEW_PASS],
                  'developer': [{'files': [{'path': 'x.py', 'content': 'X = 1\n'}]}]})
    result, _ = run(gw=gw)
    assert result['ok'] is False
    assert result['status_counts']['failed'] == 1


def test_project_memory_records_the_cycle(tmp_path):
    result, gw = run(options={'project_id': 'demo-project',
                              'memory_root': str(tmp_path / 'mem')})
    import project_memory
    mem = project_memory.ProjectMemory(tmp_path / 'mem')
    runs = mem.runs('demo-project')
    assert runs and runs[-1]['goal']
    assert mem.checkpoints('demo-project')
    assert mem.decisions('demo-project'), 'design decisions must persist'
    assert mem.resume_context('demo-project')


def test_no_engine_duplication():
    assert not hasattr(autonomous, 'plan_board')
    assert not hasattr(autonomous, 'normalize_board')
    assert not hasattr(autonomous, 'build_bundle')
    assert not hasattr(autonomous, 'run_quality')
    assert not hasattr(autonomous, 'run_verify')
    assert not hasattr(autonomous, 'analyze_requirements')
    assert Path(autonomous.planning.__file__).resolve() == Path(planning.__file__).resolve()
    assert Path(autonomous.intelligence.__file__).resolve() == (ROOT / 'backend' / 'intelligence.py').resolve()
