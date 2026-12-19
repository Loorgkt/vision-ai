"""Advanced Game Development (Level 3, block 3) — Godot 4, Unity, Unreal.

  game_design            — mechanics, scenes, entities, controllers, camera,
                           physics, interactions, UI, saves (validated doc)
  validate_project       — engine-aware structural validation of a REAL project
                           (scene references resolve, scripts parse, layout ok)
  engine_checks          — runs the REAL engine toolchain where it exists
                           (godot --headless --check-only / --quit-after smoke);
                           returns an explicit, honest refusal otherwise
  run_engine_checks maps to quality's execution contract via RestrictedExecutor

The rule from the stage brief is enforced by design: generating files is NEVER
reported as a working game — only engine-verified runs are, and missing engine
tooling produces a clear limitation, never a silent pass.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parent / 'sandbox')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import agent_workflow as aw  # noqa: E402

ENGINES = ('godot4', 'unity', 'unreal')
DESIGN_SECTIONS = ('mechanics', 'scenes', 'entities', 'controls', 'camera',
                   'physics', 'interactions', 'ui', 'saves', 'assets')


class GameDevError(aw.WorkflowError):
    pass


# ---------------- design ----------------

def _str_list(value, field, min_len=1):
    if not isinstance(value, list) or not min_len <= len(value) <= 30:
        raise GameDevError('%s must be a list of %d..30 strings' % (field, min_len))
    if any(not isinstance(x, str) or not x.strip() for x in value):
        raise GameDevError('%s items must be non-empty strings' % field)
    return [x.strip()[:200] for x in value]


def validate_game_design(data):
    if not isinstance(data, dict):
        raise GameDevError('game design must be an object')
    out = {}
    for section in DESIGN_SECTIONS:
        out[section] = _str_list(data.get(section, []), section, min_len=0 if section in ('camera', 'assets') else 1)
    out['engine'] = data.get('engine')
    if out['engine'] not in ENGINES:
        raise GameDevError('engine must be one of %s' % (ENGINES,))
    out['save_schema'] = _str_list(data.get('save_schema', ['progress state as JSON']), 'save_schema', min_len=1)
    return out


def game_design(goal, gateway):
    user = goal
    system = ('Return only a valid JSON object. Shape: {"engine": "godot4"|"unity"|"unreal", '
              '"mechanics": [...], "scenes": [...], "entities": [...], "controls": [...], '
              '"camera": [...], "physics": [...], "interactions": [...], "ui": [...], '
              '"saves": [...], "assets": [...], "save_schema": [...]}. Design a complete, '
              'IMPLEMENTABLE game: core loop mechanics, scene list with purpose, entities with '
              'components, input scheme, camera behavior, physics rules, win/lose interactions, '
              'menu/settings UI and what exactly gets saved. Pick the engine that fits the goal '
              '(godot4 for 2D/3D GDScript projects, unity for C#, unreal only when the goal '
              'explicitly needs its strengths).')
    data, model = aw.AgentWorkflow(gateway, Path('/dev/null')).call_validated(
        'game_designer', system, user, validate_game_design)
    data['model'] = model
    return data


# ---------------- structural validation ----------------

def validate_project(engine, files):
    """Engine-aware structural checks — deterministic, no engine required."""
    if engine not in ENGINES:
        raise GameDevError('unknown engine %r' % engine)
    by_path = {f['path']: f['content'] for f in files}
    problems = []
    if engine == 'godot4':
        if 'project.godot' not in by_path:
            problems.append({'kind': 'missing', 'detail': 'project.godot missing'})
        else:
            text = by_path['project.godot']
            for line in text.splitlines():
                if 'run/main_scene' in line and '=' in line:
                    scene = line.split('=', 1)[1].strip().strip('"')
                    target = scene.replace('res://', '')
                    if target and target not in by_path:
                        problems.append({'kind': 'broken-scene-ref',
                                         'detail': 'run/main_scene -> missing %s' % scene})
            if 'config_version' not in text:
                problems.append({'kind': 'config', 'detail': 'project.godot lacks config_version'})
        for path, content in by_path.items():
            if path.endswith('.tscn'):
                for m in re.finditer(r'path="res://([^"]+)"', content):
                    if m.group(1) not in by_path:
                        problems.append({'kind': 'broken-scene-ref',
                                         'detail': '%s references missing %s' % (path, m.group(1))})
                if not content.lstrip().startswith('[gd_scene'):
                    problems.append({'kind': 'scene-format', 'detail': '%s lacks [gd_scene] header' % path})
            if path.endswith('.gd'):
                if 'extends ' not in content and 'tool' not in content.splitlines()[:2]:
                    problems.append({'kind': 'script-format',
                                     'detail': '%s lacks extends declaration' % path})
                for m in re.finditer(r'preload\("res://([^"]+)"\)', content):
                    if m.group(1) not in by_path:
                        problems.append({'kind': 'broken-scene-ref',
                                         'detail': '%s preloads missing %s' % (path, m.group(1))})
                if content.count('(') != content.count(')'):
                    problems.append({'kind': 'script-syntax', 'detail': '%s has unbalanced parentheses' % path})
    elif engine == 'unity':
        if not any(p.endswith('.unity') for p in by_path):
            problems.append({'kind': 'missing', 'detail': 'no .unity scene files'})
        if not any(p.endswith('.cs') for p in by_path):
            problems.append({'kind': 'missing', 'detail': 'no C# scripts in Assets/'})
        for path in by_path:
            if path.endswith('.cs') and not path.startswith('Assets/'):
                problems.append({'kind': 'layout', 'detail': '%s must live under Assets/' % path})
        version = by_path.get('ProjectSettings/ProjectVersion.txt', '')
        if not version:
            problems.append({'kind': 'config', 'detail': 'ProjectSettings/ProjectVersion.txt missing'})
        for path, content in by_path.items():
            if path.endswith('.cs'):
                if content.count('{') != content.count('}'):
                    problems.append({'kind': 'script-syntax', 'detail': '%s has unbalanced braces' % path})
    else:  # unreal
        uproject = next((p for p in by_path if p.endswith('.uproject')), None)
        if not uproject:
            problems.append({'kind': 'missing', 'detail': 'no .uproject descriptor'})
        else:
            try:
                descriptor = json.loads(by_path[uproject])
                if 'FileVersion' not in descriptor:
                    problems.append({'kind': 'config', 'detail': '.uproject lacks FileVersion'})
            except ValueError:
                problems.append({'kind': 'config', 'detail': '.uproject is not valid JSON'})
        if not any(p.endswith(('.uasset', '.umap')) for p in by_path) and \
                not any('Content/' in p for p in by_path):
            problems.append({'kind': 'layout', 'detail': 'no Content/ assets (binary assets cannot '
                                                         'be generated server-side — see limitations)'})
    return {'ok': not problems, 'engine': engine, 'problems': problems}


# ---------------- real engine checks ----------------

def engine_checks(engine, files, executor_factory=None):
    """Run the REAL engine toolchain where available. Honest refusal otherwise."""
    if engine == 'godot4':
        binary = shutil.which('godot') or shutil.which('godot4') or shutil.which('Godot_v4')
        if not binary:
            return {'ok': False, 'ran': False, 'engine': engine, 'checks': [],
                    'refusal': 'the Godot editor/runtime binary is not installed in this '
                               'deployment — script/scene checks ran structurally only; '
                               'install godot4-headless for engine-level verification'}
        if executor_factory is None:
            return {'ok': False, 'ran': False, 'engine': engine, 'checks': [],
                    'refusal': 'engine checks need trusted execution consent'}
        import tempfile
        project_dir = Path(tempfile.mkdtemp(prefix='godot_check_'))
        for f in files:
            target = project_dir / f['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f['content'])
        executor = executor_factory(project_dir)
        checks = []
        scripts = [f['path'] for f in files if f['path'].endswith('.gd')]
        for script in scripts[:12]:
            result = executor.run([binary, '--headless', '--check-only', '--script', 'res://' + script])
            checks.append({'check': 'check-only %s' % script,
                           'ok': result.exit_code == 0 and not result.timed_out,
                           'detail': (result.stderr or result.stdout or '')[-300:]})
        if 'project.godot' in {f['path'] for f in files}:
            result = executor.run([binary, '--headless', '--quit-after', '3', '--path', '.'])
            checks.append({'check': 'project smoke run',
                           'ok': result.exit_code == 0 and not result.timed_out,
                           'detail': (result.stderr or result.stdout or '')[-300:]})
        ok = all(c['ok'] for c in checks) if checks else False
        return {'ok': ok, 'ran': True, 'engine': engine, 'checks': checks, 'refusal': None}
    return {'ok': False, 'ran': False, 'engine': engine, 'checks': [],
            'refusal': ('%s editor/CI toolchain is not available on this server — '
                        'projects are generated and structurally validated only; '
                        'build/run must happen in %s locally' % (engine, engine))}
