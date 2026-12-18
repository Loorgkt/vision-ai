"""R8: engine project validators (Godot/Unity/Unreal) and the honest platform matrix."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('engines', ROOT / 'backend' / 'engines.py')
engines = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engines)


def ok_map(checks):
    return {c['check']: c['ok'] for c in checks}


# ---------------- Godot ----------------

GOOD_GODOT = [
    {'path': 'project.godot', 'content':
        'config_version=5\n\n[application]\n\nconfig/name="Coin Run"\nrun/main_scene="res://main.tscn"\n'},
    {'path': 'main.tscn', 'content':
        '[gd_scene load_steps=3 format=3]\n\n[ext_resource type="Script" path="res://player.gd" id="1"]\n\n'
        '[node name="Main" type="Node2D"]\n'},
    {'path': 'hud.tscn', 'content':
        '[gd_scene load_steps=2 format=3]\n\n[ext_resource type="Script" path="res://hud.gd" id="1"]\n\n'
        '[node name="Hud" type="CanvasLayer"]\n'},
    {'path': 'player.gd', 'content':
        'extends CharacterBody2D\n\nfunc _physics_process(delta):\n    velocity = Vector2(1, 0)\n'
        '    move_and_slide()\n'},
    {'path': 'hud.gd', 'content':
        'extends CanvasLayer\n\nfunc set_score(value):\n    $Label.text = str(value)\n'},
]


def test_godot_project_validates():
    checks = engines.check_godot(GOOD_GODOT)
    assert all(c['ok'] for c in checks), checks


def test_godot_missing_scene_ref_and_typos_fail():
    broken = [dict(f) for f in GOOD_GODOT]
    broken[1] = {'path': 'main.tscn', 'content':
        '[gd_scene format=3]\n[ext_resource type="Script" path="res://ghost.gd" id="1"]\n'}
    checks = engines.check_godot(broken)
    assert not ok_map(checks)['engine:godot:scenes']
    bad_script = [dict(f) for f in GOOD_GODOT]
    bad_script[3] = {'path': 'player.gd', 'content': 'extends CharacterBody2D\nfunc f():\n    retrun 1\n'}
    checks = engines.check_godot(bad_script)
    assert not ok_map(checks)['engine:godot:gdscript']


# ---------------- Unity ----------------

GOOD_UNITY = [
    {'path': 'ProjectSettings/ProjectVersion.txt', 'content': 'm_EditorVersion: 2022.3.20f1\n'},
    {'path': 'Assets/Scripts/Game.asmdef', 'content': json.dumps({'name': 'Game'})},
    {'path': 'Assets/Scripts/Player.cs', 'content':
        'using UnityEngine;\nnamespace Game {\n    public class Player : MonoBehaviour {\n'
        '        void Update() {\n            transform.Translate(1, 0, 0);\n        }\n    }\n}\n'},
    {'path': 'Assets/Scripts/Score.cs', 'content':
        'namespace Game {\n    public class Score {\n        public int value;\n    }\n}\n'},
    {'path': 'Assets/Scenes/Main.unity', 'content': '%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n--- !u!29\n'},
]


def test_unity_project_validates():
    checks = engines.check_unity(GOOD_UNITY)
    assert all(c['ok'] for c in checks), checks
    bad = [dict(f) for f in GOOD_UNITY]
    bad[2] = {'path': 'Assets/Scripts/Player.cs', 'content': 'class Player {\n'}
    checks = engines.check_unity(bad)
    assert not ok_map(checks)['engine:unity:scripts']


# ---------------- Unreal ----------------

GOOD_UNREAL = [
    {'path': 'CoinRun.uproject', 'content': json.dumps({
        'FileVersion': 3, 'EngineAssociation': '5.3', 'Modules': [{'Name': 'CoinRun', 'Type': 'Runtime'}]})},
    {'path': 'Source/CoinRun/CoinRun.Build.cs', 'content':
        'using UnrealBuildTool;\npublic class CoinRun : ModuleRules {\n    public CoinRun(ReadOnlyTargetRules Target) : base(Target) {}\n}\n'},
    {'path': 'Source/CoinRun/CoinRun.Target.cs', 'content':
        'using UnrealBuildTool;\npublic class CoinRunTarget : TargetRules {\n    public CoinRunTarget(TargetInfo Target) : base(Target) {}\n}\n'},
    {'path': 'Source/CoinRun/CoinRun.h', 'content': '#pragma once\n#include "CoreMinimal.h"\nclass ACoinRunActor;\n'},
    {'path': 'Source/CoinRun/CoinRun.cpp', 'content': '#include "CoinRun.h"\nvoid ACoinRunActor::Tick() {\n}\n'},
]


def test_unreal_project_validates():
    checks = engines.check_unreal(GOOD_UNREAL)
    assert all(c['ok'] for c in checks), checks
    bad = [dict(f) for f in GOOD_UNREAL]
    bad[4] = {'path': 'Source/CoinRun/CoinRun.cpp', 'content': '#include "CoinRunMissing.h"\nint x = 1;\n'}
    checks = engines.check_unreal(bad)
    assert not ok_map(checks)['engine:unreal:sources']


# ---------------- platform matrix ----------------

def test_platform_matrix_is_honest():
    matrix = engines.platform_matrix()
    by_target = {t['target']: t for t in matrix['targets']}
    assert by_target['iOS (IPA)']['buildable_here'] is False
    assert 'Apple Developer Program' in by_target['iOS (IPA)']['note'] and '$99' in by_target['iOS (IPA)']['note']
    assert by_target['Web/PWA']['buildable_here'] is True
    assert by_target['Unity (Windows/Android/iOS/WebGL)']['verifiable_here'] is True
    assert isinstance(matrix['detected_here']['godot_headless'], bool)


def test_engine_kinds_accepted_by_submit():
    import importlib.util as _il, tempfile
    spec = _il.spec_from_file_location('vb', ROOT / 'backend' / 'vision_backend.py')
    vb = _il.module_from_spec(spec)
    spec.loader.exec_module(vb)
    store = vb.Store(tempfile.mkdtemp())
    for kind in ('godot', 'unity', 'unreal'):
        jobid, created = store.submit({'kind': kind, 'goal': 'x' * 20,
                                       'allow_external_model': True, 'allow_trusted_execution': True},
                                      kind='studio_run')
        assert created
    with pytest.raises(ValueError):
        store.submit({'kind': 'cryengine', 'goal': 'x', 'allow_external_model': True,
                      'allow_trusted_execution': True}, kind='studio_run')


def test_godot_project_allows_spaced_ini():
    files = [
        {'path': 'project.godot', 'content':
         '[config]\nconfig_version = 5\n\n[application]\nconfig/name = "Coin Run"\n'
         'run/main_scene = "res://main.tscn"\n'},
        {'path': 'main.tscn', 'content': '[gd_scene format=3]\n'},
    ]
    checks = engines.check_godot(files)
    ok = {c['check']: c for c in checks}
    assert ok['engine:godot:project_file']['ok'], ok['engine:godot:project_file']
