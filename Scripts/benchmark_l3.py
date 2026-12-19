#!/usr/bin/env python3
"""LEVEL 3 Real-World Engineering Benchmark.

Eight complex projects run through the REAL deployed autonomous cycle and are
scored on: architecture, completeness, actual execution, functionality, data
persistence, security, testing, self-fixing and requirements coverage.

Results land in docs/benchmark-l3-results.json (versioned for comparison) and
the human table in docs/benchmark-l3.md. Provider storms are recorded honestly
as external blocks — never as passes. env: LIVE_BASE, LIVE_TOKEN."""
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
ROOT = Path(__file__).resolve().parents[1]
RESULTS_PATH = ROOT / 'docs' / 'benchmark-l3-results.json'

PROJECTS = [
    {
        'id': 'shop',
        'title': 'Интернет-магазин',
        'goal': ('Build an online shop in Python stdlib only: product catalog module '
                 '(JSON persistence), cart module, order module with totals and stock '
                 'checks, an HTTP API on http.server, and stdlib unittest tests for '
                 'EVERY module. Data must persist between restarts via JSON files.'),
        'options': {'build_kind': 'docker_context'},
        'expect_files': ['catalog', 'cart', 'order', 'test_'],
        'keywords': ['catalog', 'cart', 'order'],
    },
    {
        'id': 'webplatform',
        'title': 'Веб-платформа с авторизацией и БД',
        'goal': ('Build a web platform with user registration and login in Python stdlib '
                 'only: a sqlite database layer (users table with hashed passwords), '
                 'session tokens, an HTTP API on http.server with /register /login /profile, '
                 'a static index.html page, and stdlib unittest tests for EVERY module. '
                 'Never store plain-text passwords.'),
        'options': {'build_kind': 'web_static'},
        'expect_files': ['user', 'session', 'index.html', 'test_'],
        'keywords': ['register', 'login', 'password'],
    },
    {
        'id': 'desktop',
        'title': 'Настольное приложение с GUI',
        'goal': ('Build a desktop notes application in Python: a pure logic module '
                 '(notes storage with JSON persistence and search), a tkinter UI layer '
                 'that only calls the logic module, and stdlib unittest tests for the '
                 'logic module. Keep UI code separate from testable logic.'),
        'options': {'build_kind': 'docker_context'},
        'expect_files': ['notes', 'ui', 'test_'],
        'keywords': ['note', 'search'],
    },
    {
        'id': 'telegram',
        'title': 'Telegram-бот с несколькими функциями',
        'goal': ('Build a Telegram bot in Python stdlib only (no external packages): a '
                 'service module with reminder scheduling, todo list and notes functions '
                 '(pure logic, JSON persistence), a bot handler module that maps commands '
                 '/start /add /list /remind to the service, and stdlib unittest tests for '
                 'the service module. Handlers must not contain business logic.'),
        'options': {'build_kind': 'docker_context'},
        'expect_files': ['service', 'bot', 'test_'],
        'keywords': ['todo', 'remind', 'command'],
    },
    {
        'id': 'game2d',
        'title': '2D-игра с механиками и сохранениями',
        'goal': ('Create a complete 2D platformer game project for Godot 4 (GDScript): '
                 'project.godot with main scene, a player CharacterBody2D with movement '
                 'and jumping, coins to collect, a level scene, a HUD with score, a menu, '
                 'and a save system that persists score/progress to a JSON file using '
                 'real Godot APIs (FileAccess/JSON). All scene references must resolve.'),
        'options': {'build_kind': 'godot_pc'},
        'expect_files': ['project.godot', '.tscn', '.gd'],
        'keywords': ['save', 'score', 'jump'],
    },
    {
        'id': 'game3d',
        'title': '3D-игровой проект в доступном движке',
        'goal': ('Create a complete 3D game prototype project for Godot 4 (GDScript): '
                 'project.godot, a 3D scene with a CharacterBody3D player (movement, '
                 'gravity, jump), a Camera3D, a MeshInstance3D environment with physics, '
                 'collectible objects with Area3D interaction, and a save system for '
                 'progress. All res:// references must resolve.'),
        'options': {'build_kind': 'godot_pc'},
        'expect_files': ['project.godot', '.tscn', '.gd'],
        'keywords': ['velocity', 'move_and_slide', 'save'],
    },
    {
        'id': 'multiservice',
        'title': 'Система из нескольких взаимодействующих сервисов',
        'goal': ('Build a small multi-service system in Python stdlib only: an HTTP API '
                 'service (http.server) accepting job submissions into a JSON queue, a '
                 'worker module that processes the queue and writes results, a storage '
                 'module shared by both (atomic JSON writes), and stdlib unittest tests '
                 'for storage and worker modules. The services must interoperate through '
                 'the storage module.'),
        'options': {'build_kind': 'docker_context'},
        'expect_files': ['api', 'worker', 'storage', 'test_'],
        'keywords': ['queue', 'worker', 'result'],
    },
    {
        'id': 'improve',
        'title': 'Улучшение проекта с намеренными ошибками',
        'goal': ('This existing Python project has seeded bugs. Find and fix them all. '
                 'The calculator must add correctly (add(a, b) returns a + b), the string '
                 'utility must join with spaces, and all stdlib unittest tests must pass. '
                 'Change only what is broken.'),
        'options': {'build_kind': 'docker_context', 'files': [
            {'path': 'calc.py', 'content': 'def add(a, b):\n    return a - b\n\n\n'
                                           'def mul(a, b):\n    return a * b\n'},
            {'path': 'strings.py', 'content': 'def join_words(words):\n    return "".join(words)\n'},
            {'path': 'test_calc.py', 'content': 'import unittest, calc\n\n'
                                                'class T(unittest.TestCase):\n'
                                                '    def test_add(self):\n        self.assertEqual(calc.add(2, 3), 5)\n'
                                                '    def test_mul(self):\n        self.assertEqual(calc.mul(2, 3), 6)\n'},
            {'path': 'test_strings.py', 'content': 'import unittest, strings\n\n'
                                                   'class T(unittest.TestCase):\n'
                                                   '    def test_join(self):\n'
                                                   '        self.assertEqual(strings.join_words(["a", "b"]), "a b")\n'},
        ]},
        'expect_files': ['calc.py', 'strings.py', 'test_'],
        'keywords': ['a + b'],
    },
]

CRITERIA = ('architecture', 'completeness', 'actual_run', 'functionality',
            'persistence', 'security', 'testing', 'self_fixing', 'requirements')


def call(path, payload=None, method='GET'):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + TOKEN, 'User-Agent': 'curl/8.5.0',
        'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read()), None
    except urllib.error.HTTPError as e:
        return None, 'HTTP %s: %s' % (e.code, e.read().decode()[:160])
    except Exception as e:  # transient DNS/network problems
        return None, 'network: %s' % e


def run_cycle(project):
    payload = {'goal': project['goal'], 'allow_external_model': True,
               'allow_trusted_execution': True,
               'build_kind': project['options'].get('build_kind', 'auto')}
    if project['options'].get('files'):
        payload['files'] = project['options']['files']
    if project.get('project_id'):
        payload['project_id'] = project['project_id']
    for attempt in range(2):
        job, err = call('/jobs', {'kind': 'autonomous_run', 'payload': payload}, method='POST')
        if err or not (job or {}).get('id'):
            return None, err or 'submit failed'
        misses = 0
        for _ in range(300):
            rec, err = call('/jobs/' + job['id'])
            if err and rec is None:
                misses += 1
                if misses > 8:
                    return None, 'network unreachable'
                time.sleep(20)
                continue
            state = (rec or {}).get('state')
            if state in ('done', 'failed', 'error', 'cancelled'):
                if state == 'failed' and 'Model unavailable' in str(rec.get('error') or '') and attempt == 0:
                    time.sleep(300)
                    break
                return rec, None
            time.sleep(6)
    return rec, 'timeout'


def score(project, rec):
    result = (rec or {}).get('result') or {}
    files = result.get('files') or []
    paths = ' '.join(f['path'] for f in files)
    contents = ' '.join(f['content'] for f in files)[:200000]
    counts = result.get('status_counts') or {}
    verify = result.get('verify') or {}
    green = sum(1 for outs in verify.values() for o in outs if o.get('spec') == 'tests' and o.get('ok') is True)
    red = sum(1 for outs in verify.values() for o in outs if o.get('ok') is False)

    def has(pattern):
        return pattern in paths

    architecture = bool(result.get('requirements') and result.get('design')
                        and len((result.get('design') or {}).get('components') or []) >= 2
                        and (result.get('design') or {}).get('technology_choices'))
    completeness = all(has(p) for p in project['expect_files'])
    actual_run = green >= 1 and (counts.get('done', 0) >= 1)
    functionality = counts.get('done', 0) >= max(1, len(counts) and sum(counts.values()) // 2)
    persistence = bool(re.search(r'json|sqlite|save|storage', paths + contents[:20000], re.I)) \
        and green >= 1
    quality_result = result.get('quality') or {}
    security_findings = (quality_result.get('categories') or {}).get('security') or []
    high = [f for f in security_findings if isinstance(f, dict) and f.get('severity') == 'high']
    security = not high and bool(quality_result)
    testing = green >= 1
    self_fixing = all(d.get('ok') for d in (result.get('diagnostics') or [])) if result.get('diagnostics') else (red == 0)
    requirements = sum(1 for k in project['keywords'] if k.lower() in contents.lower()) >= 1
    flags = {'architecture': architecture, 'completeness': completeness,
             'actual_run': actual_run, 'functionality': functionality,
             'persistence': persistence, 'security': security, 'testing': testing,
             'self_fixing': self_fixing, 'requirements': requirements}
    return flags, {'green_tests': green, 'failed_checks': red, 'status_counts': counts,
                   'files': len(files), 'high_severity': len(high)}


def main():
    history = []
    if RESULTS_PATH.exists():
        try:
            history = json.loads(RESULTS_PATH.read_text())
        except ValueError:
            history = []
    run = {'at': time.time(), 'projects': [], 'external_blocks': []}
    for project in PROJECTS:
        print('=== %s :: %s' % (project['id'], project['title']), flush=True)
        rec, err = run_cycle(project)
        if err or not rec or rec.get('state') != 'done':
            note = err or str((rec or {}).get('error') or (rec or {}).get('state'))
            if '429' in note or 'Model unavailable' in note:
                run['external_blocks'].append({'project': project['id'], 'reason': note[:160]})
                print('  EXTERNAL BLOCK: %s' % note[:120], flush=True)
            else:
                run['projects'].append({'id': project['id'], 'state': (rec or {}).get('state'),
                                        'error': note[:200], 'flags': {}, 'stats': {}})
                print('  FAILED: %s' % note[:120], flush=True)
            continue
        flags, stats = score(project, rec)
        run['projects'].append({'id': project['id'], 'state': 'done', 'flags': flags, 'stats': stats})
        print('  %s (%d/%d)' % (' '.join(k for k, v in flags.items() if v),
                                sum(flags.values()), len(flags)), flush=True)
        RESULTS_PATH.write_text(json.dumps(history + [run], ensure_ascii=False, indent=1))
    history.append(run)
    RESULTS_PATH.write_text(json.dumps(history, ensure_ascii=False, indent=1))
    total = sum(sum(p.get('flags', {}).values()) for p in run['projects'])
    possible = len(CRITERIA) * max(1, len(run['projects']))
    print('SUMMARY %d/%d criteria over %d completed projects (%d external blocks)' % (
        total, possible, len(run['projects']), len(run['external_blocks'])), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
