"""L3 blocks: multi-agent coordinator, autonomous debugging, game dev."""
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


sys.path.insert(0, str(ROOT / 'sandbox'))
sys.path.insert(0, str(ROOT / 'backend'))
coordinator = load('coordinator_t', 'backend/coordinator.py')
diagnostics = load('diagnostics_t', 'backend/diagnostics.py')
game_dev = load('game_dev_t', 'backend/game_dev.py')

TASKS = [
    {'id': 't1', 'files': ['core.py'], 'deps': []},
    {'id': 't2', 'files': ['ui.py'], 'deps': []},
    {'id': 't3', 'files': ['app.py'], 'deps': ['t1', 't2']},
]


def test_conflict_detection():
    conflicts = coordinator.detect_conflicts([
        {'id': 'a', 'files': ['x.py']},
        {'id': 'b', 'files': ['x.py', 'y.py']}])
    assert conflicts and conflicts[0]['path'] == 'x.py' and set(conflicts[0]['tasks']) == {'a', 'b'}


def test_independent_batches_and_parallel_map():
    batches = coordinator.independent_batches(TASKS)
    assert batches[0] == ['t1', 't2']  # independent first batch
    out = coordinator.run_parallel(['t1', 't2'], lambda tid: {'files': [{'path': tid + '.py', 'content': 'X\n'}]})
    assert set(out) == {'t1', 't2'}
    merged, conflicts = coordinator.merge_results(out)
    assert not conflicts and len(merged) == 2


def test_merge_reports_conflicts():
    merged, conflicts = coordinator.merge_results({
        'a': {'files': [{'path': 'x.py', 'content': 'A\n'}]},
        'b': {'files': [{'path': 'x.py', 'content': 'B\n'}]}})
    assert conflicts and merged[0]['content'] == 'B\n'  # later wins deterministically


def test_interface_verification_finds_missing_exports():
    files = [
        {'path': 'core.py', 'content': 'def run():\n    return 1\n'},
        {'path': 'app.py', 'content': 'from core import missing_name\n'},
    ]
    result = coordinator.verify_interfaces(files)
    assert not result['ok']
    assert any(p['kind'] == 'missing-export' for p in result['problems'])


def test_interface_verification_accepts_real_exports():
    files = [
        {'path': 'core.py', 'content': 'def run():\n    return 1\n'},
        {'path': 'app.py', 'content': 'from core import run\n\nprint(run())\n'},
    ]
    assert coordinator.verify_interfaces(files)['ok']


def test_integrity_report():
    files = [{'path': 'core.py', 'content': 'def run():\n    return 1\n'},
             {'path': 'app.py', 'content': 'from core import run\n'}]
    report = coordinator.integrity_report({'tasks': TASKS}, files, design=None)
    assert 'components' in report and 'issues' in report


def test_classify_error_taxonomy():
    assert diagnostics.classify_error('IndentationError: bad')['kind'] == 'syntax'
    assert diagnostics.classify_error('ModuleNotFoundError: no x')['kind'] == 'import'
    assert diagnostics.classify_error('AssertionError: 1 != 2')['kind'] == 'assertion'
    loc = diagnostics.classify_error('File "/proj/pkg/mod.py", line 12\nValueError: boom')
    assert loc['file'].endswith('pkg/mod.py') and loc['line'] == 12
    assert loc['message'].startswith('ValueError')


def test_related_files_follow_imports():
    files = [
        {'path': 'pkg/a.py', 'content': 'from pkg import b\n'},
        {'path': 'pkg/b.py', 'content': 'X = 1\n'},
        {'path': 'pkg/c.py', 'content': 'from pkg.b import X\n'},
    ]
    related = diagnostics.related_files('pkg/b.py', files)
    assert set(related) == {'pkg/a.py', 'pkg/c.py'}


def test_root_cause_analysis_deterministic():
    files = [{'path': 'a.py', 'content': 'import missing_module\n'}]
    evidence = diagnostics.root_cause_analysis('ModuleNotFoundError: missing_module', files)
    assert evidence['classified']['kind'] == 'import'
    assert evidence['hypotheses'][0]['source'] == 'taxonomy'


def test_fix_and_verify_reports_regressions():
    good = [{'path': 'm.py', 'content': 'def add(a, b):\n    return a + b\n'},
            {'path': 'test_m.py', 'content': 'import unittest, m\n\n'
                                             'class T(unittest.TestCase):\n'
                                             '    def test_add(self):\n        self.assertEqual(m.add(1, 2), 3)\n'}]

    def run_verify(files, scope=None):
        by = {f['path']: f['content'] for f in files}
        ok = 'a + b' in by.get('m.py', '')
        return [{'spec': 'tests', 'ok': ok, 'detail': '' if ok else 'assert 3 == -1'}]

    attempts = []

    def repair_fn(attempt, files, outcomes, evidence):
        attempts.append(attempt)
        return [{'path': 'm.py', 'content': 'def add(a, b):\n    return a + b\n'}]

    result = diagnostics.fix_and_verify('t1', [{'path': 'm.py', 'content': 'def add(a, b):\n    return a - b\n'},
                                               good[1]], ['tests'], run_verify, repair_fn)
    assert result['ok'] and result['attempts'] == 2  # one failed round + one green round
    assert attempts == [1]  # exactly one repair was needed


def test_fix_and_verify_stops_at_budget():
    def run_verify(files, scope=None):
        return [{'spec': 'tests', 'ok': False, 'detail': 'always fails'}]

    calls = []

    def repair_fn(attempt, files, outcomes, evidence):
        calls.append(evidence['classified']['kind'])
        return []

    result = diagnostics.fix_and_verify('t1', [{'path': 'a.py', 'content': 'X\n'}], ['tests'],
                                        run_verify, repair_fn)
    assert result['ok'] is False and result['attempts'] <= diagnostics.MAX_FIX_ATTEMPTS


def test_game_design_validation():
    with pytest.raises(game_dev.GameDevError):
        game_dev.validate_game_design({'engine': 'flash'})
    design = game_dev.validate_game_design({
        'engine': 'godot4', 'mechanics': ['jump'], 'scenes': ['level'], 'entities': ['player'],
        'controls': ['arrows'], 'camera': [], 'physics': ['gravity'], 'interactions': ['coins'],
        'ui': ['menu'], 'saves': ['progress'], 'assets': [], 'save_schema': ['level int']})
    assert design['engine'] == 'godot4'


def test_godot_structural_validation():
    files = [
        {'path': 'project.godot', 'content': '[application]\nconfig_version=5\n'
                                             'run/main_scene="res://main.tscn"\n'},
        {'path': 'main.tscn', 'content': '[gd_scene load_steps=2 format=3]\n'
                                         '[ext_resource type="Script" path="res://player.gd" id="1"]\n'},
        {'path': 'player.gd', 'content': 'extends CharacterBody3D\nfunc _physics_process(d):\n'
                                         '    move_and_slide()\n'},
    ]
    assert game_dev.validate_project('godot4', files)['ok'] is True
    broken = [files[0], {'path': 'main.tscn', 'content': '[gd_scene format=3]\n'
                          '[ext_resource path="res://missing.gd" id="1"]\n'}]
    result = game_dev.validate_project('godot4', broken)
    assert not result['ok'] and any(p['kind'] == 'broken-scene-ref' for p in result['problems'])


def test_unreal_honest_limitation():
    result = game_dev.validate_project('unreal', [{'path': 'Game.uproject',
                                                   'content': '{"FileVersion": 3}'}])
    assert any('Content/' in p['detail'] for p in result['problems'])
    checks = game_dev.engine_checks('unreal', [], executor_factory=None)
    assert checks['ran'] is False and 'not available' in checks['refusal']


def test_engine_checks_honest_without_binary(monkeypatch):
    monkeypatch.setattr(game_dev.shutil, 'which', lambda name: None)
    result = game_dev.engine_checks('godot4', [{'path': 'a.gd', 'content': 'extends Node\n'}],
                                    executor_factory=lambda d: None)
    assert result['ran'] is False and 'godot' in result['refusal'].lower()
