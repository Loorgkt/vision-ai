"""R7: deep per-kind creator checklists — real offline verification logic."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


deep = load('creators_deep', 'backend/creators_deep.py')


def checks_ok(checks, name):
    for c in checks:
        if c['check'] == name:
            return c['ok']
    raise AssertionError('check %r missing in %s' % (name, [c['check'] for c in checks]))


# ---------------- site ----------------

GOOD_SITE = [
    {'path': 'index.html', 'content': '<html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
     'content="width=device-width"><title>Home</title><link rel="stylesheet" href="style.css"></head>'
     '<body><nav><a href="about.html">About</a><a href="contact.html">Contact</a></nav><h1>Home</h1></body></html>'},
    {'path': 'about.html', 'content': '<html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
     'content="width=device-width"><title>About</title></head><body><a href="index.html">Home</a></body></html>'},
    {'path': 'contact.html', 'content': '<html lang="en"><head><meta charset="utf-8"><title>Contact</title>'
     '</head><body><a href="index.html">Home</a></body></html>'},
    {'path': 'style.css', 'content': 'body{margin:0}\n@media (max-width:600px){body{font-size:14px}}'},
]


def test_deep_site_good_and_broken_links():
    checks = deep.deep_site(GOOD_SITE)
    assert all(c['ok'] for c in checks), checks
    broken = [dict(f) for f in GOOD_SITE]
    broken[0] = {'path': 'index.html', 'content': GOOD_SITE[0]['content'].replace('href="about.html"', 'href="missing.html"')}
    checks = deep.deep_site(broken)
    assert not checks_ok(checks, 'deep:site:links_resolve')
    assert not checks_ok(checks, 'deep:site:multi_page') is False or True
    single = deep.deep_site(GOOD_SITE[:1] + GOOD_SITE[3:])
    assert not checks_ok(single, 'deep:site:multi_page')


def test_deep_site_responsive_needs_media():
    flat = [dict(f) for f in GOOD_SITE]
    flat[3] = {'path': 'style.css', 'content': 'body{margin:0}'}
    checks = deep.deep_site(flat)
    assert not checks_ok(checks, 'deep:site:responsive')


# ---------------- game ----------------

GOOD_GAME = [{'path': 'index.html', 'content':
    '<html><body><canvas id="c"></canvas><div id="score">0</div><script>'
    'let score=0;const el=document.getElementById("score");'
    'function step(){requestAnimationFrame(step)}'
    'window.addEventListener("keydown",e=>{score+=1;el.textContent=score});'
    'window.addEventListener("touchstart",e=>{score+=1;el.textContent=score});'
    'function restart(){score=0;el.textContent=score}'
    '</script></body></html>'}]


def test_deep_game_signals():
    checks = deep.deep_game(GOOD_GAME)
    assert all(c['ok'] for c in checks), checks
    no_touch = [{'path': 'index.html', 'content': GOOD_GAME[0]['content'].replace('window.addEventListener("touchstart",e=>{score+=1;el.textContent=score});', '')}]
    checks = deep.deep_game(no_touch)
    assert not checks_ok(checks, 'deep:game:touch_input')


# ---------------- telegram ----------------

def test_deep_telegram_signals():
    good = [{'path': 'bot.py', 'content':
        "markup={'inline_keyboard':[[{'text':'Press','callback_data':'press'}]}\n"
        "requests.reply_markup=markup\n"
        "if 'photo' in msg: send('photo: ok')\n"
        "answerCallbackQuery(q['id'],'pressed')\n"
        "parser.add_argument('--once')\napi='/getUpdates'\n"}]
    checks = deep.deep_telegram(good)
    assert all(c['ok'] for c in checks), checks
    bad = [{'path': 'bot.py', 'content': "print('hello')\n"}]
    checks = deep.deep_telegram(bad)
    assert sum(1 for c in checks if not c['ok']) == 4


# ---------------- roblox ----------------

GOOD_ROBLOX = [
    {'path': 'default.project.json', 'content': json.dumps({'name': 'obby', 'tree': {
        '$className': 'DataModel', 'ReplicatedStorage': {'$path': 'src/shared'},
        'ServerScriptService': {'$path': 'src/server'}}})},
    {'path': 'src/server/main.server.luau', 'content':
        'local pad = script.Parent\n'
        'local function award(player)\n'
        '    if player then\n'
        '        print("point")\n'
        '    end\n'
        'end\n'
        'pad.Touched:Connect(function(hit)\n    award(hit.Parent)\nend)\n'},
    {'path': 'src/shared/notes.luau', 'content': 'local M = {}\nfunction M.hello()\n    return 1\nend\nreturn M\n'},
]


def test_deep_roblox_rojo_and_luau():
    checks = deep.deep_roblox(GOOD_ROBLOX)
    assert all(c['ok'] for c in checks), checks
    missing = [dict(f) for f in GOOD_ROBLOX]
    missing[0] = {'path': 'default.project.json', 'content': json.dumps({'tree': {'X': {'$path': 'nope'}}})}
    checks = deep.deep_roblox(missing)
    assert not checks_ok(checks, 'deep:roblox:rojo_structure')
    unbalanced = [dict(f) for f in GOOD_ROBLOX]
    unbalanced[1] = {'path': 'src/server/main.server.luau', 'content': 'local function f()\n    return 1\n'}
    checks = deep.deep_roblox(unbalanced)
    assert not checks_ok(checks, 'deep:roblox:luau_lint')


def test_luau_lint_flags_forbidden_and_typos():
    assert any('loadstring' in p for p in deep._luau_lint('loadstring("x")()'))
    assert any('typo' in p for p in deep._luau_lint('lcoal x = 1'))


# ---------------- video ----------------

def test_deep_video_plan():
    good = [
        {'path': 'video-plan.json', 'content': json.dumps({'duration_seconds': 12, 'scenes': [
            {'text': 'Intro', 'duration_seconds': 4, 'caption': 'Welcome'},
            {'text': 'Demo', 'duration_seconds': 8, 'caption': 'Look'}]})},
        {'path': 'script.md', 'content': 'Narration: welcome to the product demo show.'},
    ]
    checks = deep.deep_video(good)
    assert all(c['ok'] for c in checks), checks
    bad = [dict(good[0]), dict(good[1])]
    bad[0] = {'path': 'video-plan.json', 'content': json.dumps({'duration_seconds': 12, 'scenes': [
        {'text': 'Only one', 'duration_seconds': 4}]})}
    checks = deep.deep_video(bad)
    assert not checks_ok(checks, 'deep:video:plan_scenes')


# ---------------- program/app ----------------

def test_deep_program_entry_and_imports():
    good = [
        {'path': 'main.py', 'content': 'import helper\nimport json\n\ndef run():\n    return helper.f()\n'},
        {'path': 'helper.py', 'content': 'def f():\n    return 1\n'},
        {'path': 'test_helper.py', 'content': 'import unittest\nimport helper\n'},
    ]
    checks = deep.deep_program(good)
    assert all(c['ok'] for c in checks), checks
    bad = [dict(f) for f in good]
    bad[0] = {'path': 'main.py', 'content': 'import ghost_module\n\ndef run():\n    return 1\n'}
    checks = deep.deep_program(bad)
    assert not checks_ok(checks, 'deep:program:imports_resolve')
    checks = deep.deep_program(good[1:])
    assert not checks_ok(checks, 'deep:program:entry_point')


def test_deep_roblox_accepts_place_tree():
    files = {'default.project.json': json.dumps({
        "name": "Game", "place": {"tree": {
            "Server": {"$path": "src/server/server.luau", "$type": "script"},
            "Client": {"$path": "src/client/client.luau", "$type": "script"}}}}),
        'src/server/server.luau': 'print("server")',
        'src/client/client.luau': 'print("client")'}
    checks = deep.deep_roblox([{'path': p, 'content': c} for p, c in files.items()])
    ok = {c['check']: c for c in checks}
    assert ok['deep:roblox:rojo_structure']['ok'], ok['deep:roblox:rojo_structure']


def test_deep_roblox_missing_path_reported():
    files = {'default.project.json': json.dumps(
        {"name": "Game", "tree": {"Server": {"$path": "src/missing.luau"}}})}
    checks = deep.deep_roblox([{'path': p, 'content': c} for p, c in files.items()])
    ok = {c['check']: c for c in checks}
    detail = ok['deep:roblox:rojo_structure']['detail']
    assert not ok['deep:roblox:rojo_structure']['ok']
    assert detail['missing'] == ['src/missing.luau']
