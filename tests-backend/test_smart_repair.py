"""Smart Repair Engine — contract-aware repair context and loop guards."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'tests-backend'))
sys.path.insert(0, str(ROOT / 'sandbox'))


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


# ================= Smart Repair Engine FIX (P1–P3, P4 guards) =================

def board_pkg():
    return {'tasks': [{'id': 't1', 'title': 'app', 'deps': [],
                       'files': ['logic.py', 'gui.py'],
                       'verify': ['file:logic.py', 'file:gui.py'],
                       'status': 'pending'}]}


HELPER_FIX = {'files': [
    {'path': 'logic.py', 'content':
        'from shared_utils import _helper\n\n\ndef add_item(x):\n    return _helper(x)\n'},
    {'path': 'shared_utils.py', 'content': 'def _helper(x):\n    return x\n'},
]}


def test_repair_may_create_linked_helper_module(tmp_path):
    """P1: a NEW helper module is admitted when the root cause needs one —
    the dropped api_handlers/_body.py case from the Real Autonomy Challenge."""
    gw = tc.Fake({'architect': [board_pkg()], 'developer': [DRIFT_GEN, HELPER_FIX]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('build tracker')
    paths = {f['path'] for f in state['files']}
    assert 'shared_utils.py' in paths, paths
    phases = [e['phase'] for e in state['events']]
    assert 'repair-added' in phases
    assert state['all_done'] is True, [(e['phase'], e.get('detail')) for e in state['events']]
    assert runner.last_repair_added == ['shared_utils.py'], runner.last_repair_added


def test_repair_drops_unlinked_and_out_of_layout_files_with_reasons(tmp_path):
    """P1: protective guard keeps its role — a new file that serves nothing and
    a file in a brand-new top-level directory are dropped, never silent."""
    overlay = {'files': [
        {'path': 'logic.py', 'content':
            'class Tracker:\n    def add(self, x):\n        pass\n\n\n'
            'def add_item(x):\n    return x\n'},
        {'path': 'orphan.py', 'content': 'NOTE = "unrelated scratch"\n'},
        {'path': 'deep/newpkg/helper.py', 'content': 'def h():\n    return 1\n'},
    ]}
    gw = tc.Fake({'architect': [board_pkg()], 'developer': [DRIFT_GEN, overlay]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('build tracker')
    paths = {f['path'] for f in state['files']}
    assert 'orphan.py' not in paths and 'deep/newpkg/helper.py' not in paths
    reasons = runner.last_repair_drop_reasons
    assert 'not referenced' in reasons.get('orphan.py', ''), reasons
    assert 'layout' in reasons.get('deep/newpkg/helper.py', ''), reasons
    phases = [e['phase'] for e in state['events']]
    assert 'repair-oversized' in phases
    oversize = [e for e in state['events'] if e['phase'] == 'repair-oversized'][0]
    assert 'orphan.py' in oversize['dropped']
    assert 'not referenced' in oversize.get('error', '')


def test_repair_new_file_budget_is_bounded(tmp_path):
    """P1: at most MAX_NEW_FILES_PER_REPAIR new files per attempt."""
    chain = [{'path': 'logic.py', 'content':
              'from a1 import get\n\n\ndef add_item(x):\n    return get(x)\n'}]
    prev = 'a1'
    for name in ('a2', 'a3', 'a4'):
        chain.append({'path': prev + '.py', 'content':
                      'from %s import get\n\ndef get(x):\n    return get(x)\n' % name})
        prev = name
    chain.append({'path': 'a4.py', 'content': 'def get(x):\n    return x\n'})
    gw = tc.Fake({'architect': [board_pkg()],
                  'developer': [DRIFT_GEN, {'files': chain}]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('build tracker')
    added = runner.last_repair_added
    assert len(added) == planning.MAX_NEW_FILES_PER_REPAIR, added
    assert 'a4.py' not in added
    assert 'budget' in runner.last_repair_drop_reasons.get('a4.py', ''), \
        runner.last_repair_drop_reasons


def test_repair_context_carries_related_modules_schema_and_errors(tmp_path):
    """P2+P3: the repair sees import-graph neighbours TWO hops away (gui.py,
    app.py), the declared DB schema, the project manifest and REAL failure
    evidence (test name, traceback, assert expected/actual)."""
    t1_gen = {'files': [
        {'path': 'logic.py', 'content': 'def add_item(x):\n    return x\n'},
        {'path': 'tests/test_logic.py', 'content':
            'import unittest\nimport logic\n\n\nclass T(unittest.TestCase):\n'
            '    def test_v(self):\n        self.assertEqual(logic.add_item(1), 2)\n'},
    ]}
    t2_gen = {'files': [
        {'path': 'gui.py', 'content': 'from logic import add_item\nadd_item(1)\n'},
        {'path': 'app.py', 'content':
            'import gui\n\n'
            'SCHEMA = "CREATE TABLE messages(id INTEGER PRIMARY KEY AUTOINCREMENT, '
            'conversation_id INTEGER, role TEXT, content TEXT)"\n'},
    ]}
    t1_fix = {'files': [
        {'path': 'tests/test_logic.py', 'content':
            'import unittest\nimport logic\n\n\nclass T(unittest.TestCase):\n'
            '    def test_v(self):\n        self.assertEqual(logic.add_item(1), 1)\n'},
    ]}
    board = {'tasks': [
        {'id': 't1', 'title': 'core', 'deps': [],
         'files': ['logic.py', 'tests/test_logic.py'], 'verify': ['tests'],
         'status': 'pending'},
        {'id': 't2', 'title': 'ui', 'deps': ['t1'],
         'files': ['gui.py', 'app.py'], 'verify': ['file:gui.py', 'file:app.py'],
         'status': 'pending'},
    ]}
    gw = tc.Fake({'architect': [board], 'developer': [t1_gen, t2_gen, t1_fix]})

    def factory(project_dir):
        from restricted_executor import RestrictedExecutor
        return RestrictedExecutor(project_dir, cpu_seconds=20, wall_seconds=40,
                                  memory_mb=128, network='none')

    runner = planning.PlanExecutor(gw, tmp_path / 'w', executor_factory=factory)
    state = runner.run('build chat app')
    assert state['all_done'] is True, [(e['phase'], e.get('detail')) for e in state['events']]
    payload = gw.contexts['developer'][2]
    assert 'RELATED FILE gui.py' in payload, payload[:2000]
    assert 'RELATED FILE app.py' in payload
    assert 'DB SCHEMA' in payload and 'CREATE TABLE messages' in payload
    assert 'PROJECT FILES:' in payload
    evidence = gw.systems['developer'][2]
    assert 'CHECK tests [failed]' in evidence
    assert 'FAIL: test_v' in evidence and 'AssertionError' in evidence


def test_repair_history_is_in_the_prompt_and_repeats_are_blocked(tmp_path):
    """P3: previous attempts reach the prompt; P4: a byte-identical overlay of
    an earlier FAILED attempt is skipped instead of burning the attempt."""
    bad = {'files': [{'path': 'logic.py', 'content':
                      'class Tracker:\n    def add(self, x):\n        pass\n\n\n'
                      'SOMETHING_ELSE = 1\n'}]}
    gw = tc.Fake({'architect': [board_pkg()], 'developer': [DRIFT_GEN, bad, bad]})
    runner = planning.PlanExecutor(gw, tmp_path / 'w')
    state = runner.run('build tracker')
    phases = [e['phase'] for e in state['events']]
    assert 'repair-repeat' in phases, phases
    last = state['repair_history'][-1]
    assert 'repeat of a previously failed overlay' in last['result'], state['repair_history']
    assert state['all_done'] is False
    assert 'PREVIOUS REPAIR ATTEMPTS' in gw.systems['developer'][2]
