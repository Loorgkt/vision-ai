"""Knowledge Engine (module 4): offline corpus retrieval quality (recall),
bounded and network-free operation, registry tool, auto-attach to planning.
"""
import importlib.util
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


knowledge = load('knowledge_t', 'backend/knowledge.py')
tr = load('tools_registry_t2', 'backend/tools_registry.py')
planning = load('planning_t2', 'backend/planning.py')
sys.path.insert(0, str(ROOT / 'sandbox'))
sys.path.insert(0, str(ROOT / 'tests-backend'))
tc = load('tc_kn', 'tests-backend/test_creators.py')

QUESTIONS = [
    ('как читать JSON в Python json.loads', 'python-stdlib', 'JSON'),
    ('subprocess run timeout capture output', 'python-stdlib', 'Subprocess and processes'),
    ('tempfile TemporaryDirectory socket port 0', 'python-stdlib', 'Temporaries and sockets'),
    ('ast parse lineno SyntaxError', 'python-stdlib', 'AST parsing'),
    ('argparse add_argument default', 'python-stdlib', 'Argparse'),
    ('http server BaseHTTPRequestHandler do_GET', 'python-stdlib', 'HTTP servers (stdlib)'),
    ('статус 404 429 500 http', 'web-http', 'Request lifecycle'),
    ('Authorization Bearer Content-Type header', 'web-http', 'Headers that matter'),
    ('viewport meta tag 375px horizontal overflow', 'web-http', 'Static sites'),
    ('JSON API POST error 201', 'web-http', 'JSON APIs'),
    ('config_version project.godot ini', 'godot4-gdscript', 'project.godot (INI-like)'),
    ('run/main_scene res:// main.tscn', 'godot4-gdscript', 'project.godot (INI-like)'),
    ('ext_resource gd_scene format=3', 'godot4-gdscript', 'Scenes (.tscn)'),
    ('move_and_slide CharacterBody2D velocity', 'godot4-gdscript', 'GDScript basics'),
    ('default.project.json $path Rojo tree', 'roblox-luau', 'Rojo project (default.project.json)'),
    ('leaderstats Points IntValue player', 'roblox-luau', 'Leaderstats'),
    ('Instance.new Part Touched', 'roblox-luau', 'Instances'),
    ('MonoBehaviour Start Update transform', 'unity-cs-basics', 'MonoBehaviour lifecycle'),
    ('Build Settings WebGL Android iOS Xcode', 'unity-cs-basics', 'Build settings'),
    ('SQL injection parameter placeholders', 'sql-basics', 'Safety'),
]


def test_recall_at_1_on_20_questions():
    hits_at_1 = 0
    misses = []
    for question, package, title in QUESTIONS:
        hits = knowledge.search(question, k=3)
        top = hits[0] if hits else None
        if top and top['package'] == package and top['title'] == title:
            hits_at_1 += 1
        else:
            misses.append((question, (top or {}).get('package'), (top or {}).get('title')))
    recall = hits_at_1 / len(QUESTIONS)
    assert recall >= 0.8, 'recall@1=%.2f misses=%s' % (recall, misses)


def test_search_is_bounded():
    hits = knowledge.search('python test', k=50)
    assert len(hits) <= knowledge.MAX_HITS
    for hit in hits:
        assert len(hit['snippet']) <= knowledge.SNIPPET


def test_search_never_touches_network(monkeypatch):
    def explode(*args, **kwargs):
        raise AssertionError('network access attempted')
    monkeypatch.setattr(socket, 'socket', explode)
    monkeypatch.setattr(socket, 'create_connection', explode)
    assert knowledge.search('json')  # pure in-memory retrieval


def test_empty_query_returns_nothing():
    assert knowledge.search('') == []
    assert knowledge.search('   ') == []


def test_registry_tool_returns_hits():
    result = tr.REGISTRY.call('knowledge_search', {'query': 'json loads python'})
    assert result['ok'] and result['count'] >= 1
    assert result['hits'][0]['package'] == 'python-stdlib'


def test_planning_auto_attaches_knowledge():
    board = {'tasks': [{'id': 't1', 'title': 'godot scene', 'deps': [],
                        'files': ['main.tscn'], 'verify': [], 'status': 'pending'}]}
    gw = tc.Fake({'architect': [board], 'developer': [
        {'files': [{'path': 'main.tscn', 'content': '[gd_scene format=3]\n'}]}]})
    runner = planning.PlanExecutor(gw, Path('/tmp/kn_attach') / 'w')
    runner.run('Create a Godot 4 scene with run/main_scene res://main.tscn and ext_resource scripts')
    prompt = gw.contexts['architect'][0]
    assert 'Relevant reference (offline knowledge base)' in prompt
    assert 'godot4-gdscript' in prompt
