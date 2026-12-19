"""Autonomous Engineer: the unified cycle must COMPOSE the existing engines
(no duplication), pass knowledge to the developer, run quality + build steps
and keep one shared journal for every agent action."""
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
import web_control as wc_mod  # noqa: E402  (shared backend copy)

BOARD = {'tasks': [
    {'id': 't1', 'title': 'calculator module and tests', 'deps': [],
     'files': ['calc.py', 'test_calc.py'], 'verify': ['tests'], 'status': 'pending'},
    {'id': 't2', 'title': 'static page', 'deps': ['t1'],
     'files': ['index.html'], 'verify': ['file:index.html'], 'status': 'pending'},
]}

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


def executor_factory(project_dir):
    from restricted_executor import RestrictedExecutor
    return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                              memory_mb=128, network='none')


def run(goal='Build a tiny calculator: a calc module with unit tests and an index.html page',
        gw=None, options=None, browser_factory=None):
    gw = gw or tc.Fake({'architect': [BOARD], 'developer': [T1_FILES, T2_FILES]})
    opts = {'allow_external_model': True, 'allow_trusted_execution': True}
    opts.update(options or {})
    return autonomous.run_autonomous(goal, opts, gw, Path('/tmp/auto_test') / 'w',
                                     executor_factory=executor_factory,
                                     browser_factory=browser_factory), gw


def test_full_cycle_composes_engines_and_journals():
    result, gw = run()
    assert result['ok'] is True
    assert result['status_counts']['done'] == 2
    # quality + build steps ran (and the quality journal line is the success one)
    assert result['quality'] is not None
    qstep = next(e for e in result['journal'] if e['phase'] == 'quality')
    assert qstep['detail'] == 'general checks executed', qstep
    assert result['build']['ok'] and result['build']['artifact']['name'].endswith('tar.gz')
    phases = [e['phase'] for e in result['journal']]
    assert 'knowledge' in phases and 'plan-engine' in phases
    assert 'quality' in phases and 'build' in phases and 'finish' in phases
    # journal is shared and ordered
    steps = [e['step'] for e in result['journal']]
    assert steps == list(range(1, len(steps) + 1))


def test_knowledge_is_passed_to_the_developer():
    result, gw = run(goal='Build a tiny calculator using json persistence with stdlib unittest tests')
    dev_prompts = gw.contexts.get('developer', [])
    assert dev_prompts, 'developer was never called'
    assert any('Relevant reference (offline knowledge base)' in p for p in dev_prompts)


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
    assert result['build'] is None or result['build'].get('ok') is not True
    build_steps = [e for e in result['journal'] if e['phase'] == 'build']
    assert build_steps and build_steps[0].get('ok') is False
    assert result['ok'] is False  # a refused required build must not read as success


def test_failed_work_is_never_reported_ok():
    bad_board = {'tasks': [{'id': 't1', 'title': 'broken', 'deps': [],
                            'files': ['x.py'], 'verify': ['file:missing.py'], 'status': 'pending'}]}
    gw = tc.Fake({'architect': [bad_board],
                  'developer': [{'files': [{'path': 'x.py', 'content': 'X = 1\n'}]}]})
    result, _ = run(gw=gw)
    assert result['ok'] is False
    assert result['status_counts']['failed'] == 1


def test_no_engine_duplication():
    # the orchestrator must not carry its own engine implementations
    assert not hasattr(autonomous, 'plan_board')
    assert not hasattr(autonomous, 'normalize_board')
    assert not hasattr(autonomous, 'build_bundle')
    assert not hasattr(autonomous, 'run_quality')
    assert not hasattr(autonomous, 'run_verify')
    # same engine module the job kind uses — no second implementation
    assert Path(autonomous.planning.__file__).resolve() == Path(planning.__file__).resolve()


def test_model_json_with_raw_control_chars_is_salvaged():
    import agent_workflow as aw
    broken = '{"files": [{"path": "a.html", "content": "<h1>Hi\nthere</h1>"}]}'
    broken = broken.replace('\\n', chr(10))  # a RAW newline inside the string
    parsed = aw.parse_json(broken)
    assert parsed['files'][0]['path'] == 'a.html'
    assert 'there' in parsed['files'][0]['content']


def test_generation_failure_fails_task_but_run_continues():
    board = {'tasks': [
        {'id': 't1', 'title': 'broken', 'deps': [], 'files': ['a.py'], 'verify': [], 'status': 'pending'},
        {'id': 't2', 'title': 'fine', 'deps': [], 'files': ['b.py'], 'verify': ['file:b.py'], 'status': 'pending'},
    ]}

    class FlakyGateway:
        def __init__(self):
            self.dev_calls = 0

        def complete(self, role, system, user):
            import agent_workflow as aw
            if role == 'architect':
                return json.dumps(board), 'flaky-architect'
            self.dev_calls += 1
            if self.dev_calls == 1:
                raise aw.WorkflowError('Model unavailable: HTTP 429')
            return json.dumps({'files': [{'path': 'b.py', 'content': 'B = 2\n'}]}), 'flaky-dev'

    result, _ = run(gw=FlakyGateway())
    assert result['status_counts']['failed'] == 1
    assert result['status_counts']['done'] == 1
    assert result['ok'] is False
    phases = [e['phase'] for e in result['journal']]
    assert 'plan-engine' in phases
