"""Smart Repair Engine — contract-aware repair context and loop guards."""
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


tc = load('tc_repair', 'tests-backend/test_creators.py')
planning = load('planning_repair', 'backend/planning.py')


def board_one():
    return {'tasks': [{'id': 't1', 'title': 'app', 'deps': [],
                       'files': ['logic.py', 'gui.py'],
                       'verify': ['file:logic.py', 'file:gui.py'],
                       'status': 'pending'}]}


DRIFT_GEN = {'files': [
    {'path': 'logic.py', 'content': 'class Tracker:\n    def add(self, x):\n        pass\n'},
    {'path': 'gui.py', 'content': 'from logic import add_item\nadd_item(1)\n'},
]}
DRIFT_FIX = {'files': [
    {'path': 'logic.py', 'content':
        'class Tracker:\n    def add(self, x):\n        pass\n\n\n'
        'def add_item(x):\n    return Tracker().add(x)\n'},
]}


def test_contract_drift_repaired_with_project_context(tmp_path):
    """Missing export across files is a repairable 'contract' failure, and the
    repair prompt carries the shared INTERFACE CONTRACT + related file content."""
    gw = tc.Fake({'architect': [board_one()],
                  'developer': [DRIFT_GEN, DRIFT_FIX]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('build tracker')
    assert state['all_done'] is True, state['board']
    assert state['board']['tasks'][0]['status'] == 'done'
    history = state['repair_history']
    assert history and history[0]['task'] == 't1'
    assert 'contract' in history[0]['failed_before'], history
    repair_prompt = gw.contexts['developer'][1]
    assert 'CONTRACT VIOLATIONS' in repair_prompt
    assert 'PROJECT INTERFACE CONTRACT' in repair_prompt
    assert 'RELATED FILE' in repair_prompt and 'logic.py' in repair_prompt
    phases = [e['phase'] for e in state['events']]
    assert 'repair' in phases


def test_repair_no_progress_guard_stops_loop(tmp_path):
    """A repair that returns identical bytes is not progress — the engine stops
    instead of burning the remaining attempts."""
    same = {'files': [
        {'path': 'logic.py', 'content': 'class Tracker:\n    def add(self, x):\n        pass\n'},
        {'path': 'gui.py', 'content': 'from logic import add_item\nadd_item(1)\n'},
    ]}
    gw = tc.Fake({'architect': [board_one()], 'developer': [DRIFT_GEN, same]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('build tracker')
    # generation + exactly ONE repair attempt (guard fired before attempt 2)
    assert gw.counts.get('developer') == 2, gw.counts
    last = state['repair_history'][-1]
    assert 'no change returned' in last['result'], state['repair_history']
    phases = [e['phase'] for e in state['events']]
    assert 'repair-nochange' in phases
    assert state['all_done'] is False  # honestly not done


def test_clean_project_no_contract_outcomes(tmp_path):
    clean_gen = {'files': [
        {'path': 'logic.py', 'content': 'def add_item(x):\n    return x\n'},
        {'path': 'gui.py', 'content': 'from logic import add_item\nadd_item(1)\n'},
    ]}
    gw = tc.Fake({'architect': [board_one()], 'developer': [clean_gen]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('build tracker')
    assert state['all_done'] is True
    assert not state['repair_history']
    for entries in state['verify'].values():
        assert all(e['spec'] != 'contract' for e in entries)
