"""R8: game-engine project validation (Godot/Unity/Unreal) and platform matrix.

Everything here is offline and deterministic. Godot projects get the deepest
validation (INI + scene graph + GDScript structure); Unity/Unreal get real
structural checks (the editors themselves are not available on this host).
The platform matrix reports honest buildability: which free toolchain each
target needs and what is verifiable here.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess


# ---------------- Godot ----------------

def check_godot(files):
    fm = {f['path']: f['content'] for f in files}
    checks = []

    # project.godot: INI-like with config_version and app name
    ok_project, detail = False, {}
    if 'project.godot' in fm:
        text = fm['project.godot']
        has_version = bool(re.search(r'^\s*config_version\s*=\s*\d+', text, re.M))
        has_name = bool(re.search(r'^\s*config/name\s*=\s*"[^"]+"', text, re.M))
        main_scene = re.search(r'^\s*run/main_scene\s*=\s*"res://([^"]+)"', text, re.M)
        scene_ok = True
        if main_scene:
            scene_ok = 'res://' + main_scene.group(1) in _res_paths(fm)
        ok_project = has_version and has_name and scene_ok
        detail = {'config_version': has_version, 'name': has_name,
                  'main_scene': main_scene.group(1) if main_scene else None, 'scene_resolves': scene_ok}
    checks.append({'check': 'engine:godot:project_file', 'ok': ok_project, 'detail': detail})

    scenes = [p for p in fm if p.endswith('.tscn')]
    scene_problems = []
    for scene in scenes:
        text = fm[scene]
        if not text.lstrip().startswith('[gd_scene'):
            scene_problems.append('%s: missing [gd_scene] header' % scene)
        for res in re.findall(r'\[ext_resource[^\]]*path\s*=\s*"res://([^"]+)"[^\]]*\]', text):
            if 'res://' + res not in _res_paths(fm):
                scene_problems.append('%s: ext_resource res://%s missing' % (scene, res))
    checks.append({'check': 'engine:godot:scenes', 'ok': bool(scenes) and not scene_problems,
                   'detail': {'scenes': scenes, 'problems': scene_problems[:10]}})

    scripts = [p for p in fm if p.endswith('.gd')]
    script_problems = []
    for path in scripts:
        script_problems.extend('%s: %s' % (path, p) for p in _gd_lint(fm[path], _res_paths(fm)))
    checks.append({'check': 'engine:godot:gdscript', 'ok': len(scripts) >= 2 and not script_problems,
                   'detail': {'scripts': scripts, 'problems': script_problems[:10]}})
    return checks


def _res_paths(fm):
    return {'res://' + p for p in fm}


def _gd_lint(text, res_paths):
    problems = []
    lines = text.splitlines()
    if not re.search(r'^extends\s+\w+', text, re.M):
        problems.append('missing "extends" declaration')
    if not re.search(r'^func\s+\w+\s*\(', text, re.M):
        problems.append('no functions defined')
    for i, line in enumerate(lines, 1):
        if '\t' in line and line.lstrip().startswith(' ') and ' ' * 4 in line:
            problems.append('line %d: mixed tabs/spaces indentation' % i)
            break
    for m in re.finditer(r'(?:load|preload)\(\s*"res://([^"]+)"', text):
        if 'res://' + m.group(1) not in res_paths:
            problems.append('load("res://%s") targets a missing file' % m.group(1))
    if re.search(r'\bfuction\b|\bfunctoin\b|\bretrun\b', text):
        problems.append('keyword typo')
    # block balance: func/if/for/while/match bodies are indentation-based, so check
    # that every ":" line ending a header is followed by an indented line.
    for i, line in enumerate(lines[:-1]):
        stripped = line.rstrip()
        if stripped.endswith(':') and re.match(r'\s*(func|if|elif|else|for|while|match)\b', stripped):
            nxt = lines[i + 1]
            if nxt.strip() and not (len(nxt) - len(nxt.lstrip())) > (len(line) - len(line.lstrip())):
                problems.append('line %d: block header without indented body' % (i + 1))
    return problems


# ---------------- Unity ----------------

def check_unity(files):
    fm = {f['path']: f['content'] for f in files}
    checks = []
    version_ok = 'ProjectSettings/ProjectVersion.txt' in fm and \
        bool(re.search(r'm_EditorVersion:\s*\S+', fm.get('ProjectSettings/ProjectVersion.txt', '')))
    checks.append({'check': 'engine:unity:project_version', 'ok': version_ok})

    asmdefs = [p for p in fm if p.endswith('.asmdef')]
    asmdef_ok = True
    for path in asmdefs:
        try:
            data = json.loads(fm[path])
            if not isinstance(data.get('name'), str):
                asmdef_ok = False
        except ValueError:
            asmdef_ok = False
    checks.append({'check': 'engine:unity:asmdef', 'ok': asmdef_ok and len(asmdefs) >= 1,
                   'detail': {'asmdefs': asmdefs}})

    scripts = [p for p in fm if p.endswith('.cs')]
    problems = []
    lifecycle = re.compile(r'\b(Awake|Start|Update|FixedUpdate|OnTriggerEnter|OnCollisionEnter)\s*\(')
    has_lifecycle = False
    for path in scripts:
        text = fm[path]
        if text.count('{') != text.count('}'):
            problems.append('%s: unbalanced braces' % path)
        if not re.search(r'\bclass\s+\w+', text):
            problems.append('%s: no class declaration' % path)
        if lifecycle.search(text):
            has_lifecycle = True
    checks.append({'check': 'engine:unity:scripts', 'ok': len(scripts) >= 2 and not problems and has_lifecycle,
                   'detail': {'scripts': scripts, 'problems': problems[:10], 'has_lifecycle': has_lifecycle}})

    scenes = [p for p in fm if p.endswith('.unity')]
    scenes_ok = all(fm[p].lstrip().startswith('%YAML') for p in scenes)
    checks.append({'check': 'engine:unity:scenes', 'ok': bool(scenes) and scenes_ok,
                   'detail': {'scenes': scenes}})
    return checks


# ---------------- Unreal ----------------

def check_unreal(files):
    fm = {f['path']: f['content'] for f in files}
    checks = []
    uprojects = [p for p in fm if p.endswith('.uproject')]
    ok = False
    detail = {}
    if uprojects:
        try:
            data = json.loads(fm[uprojects[0]])
            modules = data.get('Modules')
            ok = bool(data.get('EngineAssociation')) and isinstance(modules, list) and bool(modules)
            detail = {'engine': data.get('EngineAssociation'), 'modules': modules}
        except ValueError as error:
            detail = {'error': str(error)[:200]}
    checks.append({'check': 'engine:unreal:uproject', 'ok': ok, 'detail': detail})

    builds = [p for p in fm if p.endswith('.build.cs') or p.endswith('.Build.cs')]
    targets = [p for p in fm if p.endswith('.target.cs') or p.endswith('.Target.cs')]
    build_ok = all('ModuleRules' in fm[p] or 'Rules' in fm[p] for p in builds) and len(targets) >= 1
    checks.append({'check': 'engine:unreal:build_rules', 'ok': bool(builds) and build_ok,
                   'detail': {'build': builds, 'targets': targets}})

    sources = [p for p in fm if p.endswith(('.h', '.cpp', '.hpp'))]
    prefixes = {Path(p).stem for p in uprojects}
    prefixes |= {Path(p).stem for p in sources}
    if isinstance(detail.get('modules'), list):
        prefixes |= {str(m.get('Name', '')) for m in detail['modules'] if isinstance(m, dict)}
    problems = []
    for path in sources:
        text = fm[path]
        if text.count('{') != text.count('}'):
            problems.append('%s: unbalanced braces' % path)
        for inc in re.findall(r'#include\s+"([^"]+)"', text):
            stem = Path(inc).stem
            looks_project_local = any(stem.startswith(pref) for pref in prefixes if pref)
            if looks_project_local and not any(p.endswith(inc) or p.endswith('/' + inc) for p in fm):
                problems.append('%s: include "%s" missing' % (path, inc))
    checks.append({'check': 'engine:unreal:sources', 'ok': len(sources) >= 2 and not problems,
                   'detail': {'sources': sources, 'problems': problems[:10]}})
    return checks


# ---------------- platform matrix (honest) ----------------

def _which(cmd):
    return shutil.which(cmd)


def platform_matrix():
    godot = _which('godot') or _which('godot4') or _which('Godot')
    return {
        'detected_here': {'godot_headless': bool(godot), 'path': godot},
        'targets': [
            {'target': 'Godot 4 (desktop/web)', 'buildable_here': bool(godot),
             'verifiable_here': True,
             'note': 'Projects validated structurally; with the free Godot headless binary '
                     'scripts can also be checked with --check-only.' if godot else
                     'Structural validation only (no Godot binary on this host). '
                     'Free toolchain: godot --headless from godotengine.org.'},
            {'target': 'Unity (Windows/Android/iOS/WebGL)', 'buildable_here': False,
             'verifiable_here': True,
             'note': 'Structural validation only. Building requires the free Unity Personal '
                     'editor (download ~5 GB); device export additionally needs platform modules.'},
            {'target': 'Unreal (Windows/Android/iOS)', 'buildable_here': False,
             'verifiable_here': True,
             'note': 'Structural validation only. Building requires Unreal Engine (free for '
                     'learning; ~30+ GB) and a C++ toolchain; iOS needs macOS+Xcode.'},
            {'target': 'Windows (native/packaged)', 'buildable_here': False,
             'verifiable_here': False,
             'note': 'Requires MSVC Build Tools (free) on Windows; python/stdlib projects run '
                     'as-is. Not buildable on this Linux host.'},
            {'target': 'Android (APK)', 'buildable_here': False,
             'verifiable_here': False,
             'note': 'Requires the free Android SDK (cmdline-tools) + JDK; a debug APK is free '
                     'to build. Not available on this host.'},
            {'target': 'iOS (IPA)', 'buildable_here': False,
             'verifiable_here': False,
             'note': 'Requires macOS + Xcode (free); installing on a device requires the paid '
                     'Apple Developer Program ($99/year) — not purchased without consent.'},
            {'target': 'Web/PWA', 'buildable_here': True, 'verifiable_here': True,
             'note': 'Fully supported today: generated sites/apps ship as PWA-ready assets and '
                     'are checked in a real browser.'},
        ],
    }


ENGINE_CHECKS = {'godot': check_godot, 'unity': check_unity, 'unreal': check_unreal}
