"""Multi-Agent Development — roles, dispatch and shared project context."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'tests-backend'))


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ma = load('multi_agent_t', 'backend/multi_agent.py')
planning = load('planning_agents', 'backend/planning.py')


def test_classify_paths_by_specialty():
    assert ma.classify_path('app.py') == 'backend'
    assert ma.classify_path('models.py') == 'backend'
    assert ma.classify_path('static/app.js') == 'frontend'
    assert ma.classify_path('index.html') == 'frontend'
    assert ma.classify_path('style.css') == 'frontend'
    assert ma.classify_path('tests/test_api.py') == 'tester'
    assert ma.classify_path('tests.py') == 'tester'
    assert ma.classify_path('snake_logic.py') == 'game_developer'
    assert ma.classify_path('renderer.py') == 'game_developer'
    assert ma.classify_path('rag_search.py') == 'ai_developer'
    assert ma.classify_path('llm_client.py') == 'ai_developer'


def test_agent_for_paths_dominance():
    assert ma.agent_for_paths(['app.py', 'models.py', 'static/app.js']) == 'backend'
    assert ma.agent_for_paths(['static/a.js', 'static/b.js', 'app.py']) == 'frontend'
    assert ma.agent_for_paths([]) == 'backend'


def test_missions_cover_all_roles():
    for role in ma.AGENT_ROLES:
        text = ma.mission(role)
        assert role.split('_')[0].upper() in text.upper() or 'AGENTS' in text
    assert 'DEBUGGER AGENT' in ma.mission('debugger')
    assert 'TESTER AGENT' in ma.mission('tester')


def test_agent_guidance_embeds_shared_contract():
    context = ma.TeamContext({'modules': {}, 'tree': [], 'routes': [], 'fetches': []})
    note = ma.agent_guidance('backend', context=context)
    assert 'BACKEND AGENT' in note
    context2 = ma.TeamContext({}, goal='g')
    note2 = ma.agent_guidance('frontend', context=context2)
    assert 'FRONTEND AGENT' in note2


def test_plan_team_assigns_agents():
    tasks = [
        {'id': 't1', 'files': ['app.py']},
        {'id': 't2', 'files': ['static/app.js']},
        {'id': 't3', 'files': ['tests/test_x.py']},
    ]
    plan = ma.plan_team(tasks)
    agents = {a['task_id']: a['agent'] for a in plan['agents']}
    assert agents == {'t1': 'backend', 't2': 'frontend', 't3': 'tester'}


class CaptureGateway:
    """Records every (role, system, user) call and scripts file responses."""

    def __init__(self, script):
        self.script = script
        self.calls = []

    def complete(self, role, system, user):
        self.calls.append({'role': role, 'system': system, 'user': user})
        item = self.script[min(len(self.calls) - 1, len(self.script) - 1)]
        return (json.dumps(item) if isinstance(item, dict) else item), 'capture-model'


def test_generation_prompt_carries_agent_and_contract(tmp_path):
    """Integration: a frontend manifest goes to the FRONTEND profile and both
    prompts embed the same interface contract; the event names the agent."""
    board = {'tasks': [{'id': 't1', 'title': 'ui', 'deps': [],
                        'files': ['static/app.js'],
                        'verify': ['file:static/app.js'], 'status': 'pending'}]}
    generated = {'files': [{'path': 'static/app.js',
                            'content': "fetch('/api/x', {method: 'GET'})\n"}]}
    gw = CaptureGateway([board, generated])
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('build ui')
    assert state['all_done'] is True
    dev_calls = [c for c in gw.calls if c['role'] == 'developer']
    assert dev_calls
    joined = dev_calls[0]['system'] + dev_calls[0]['user']
    assert 'FRONTEND AGENT' in joined
    assert 'PROJECT INTERFACE CONTRACT' in joined
    gen_events = [e for e in state['events'] if e['phase'] == 'generate']
    assert gen_events and gen_events[0].get('agent') == 'frontend'
