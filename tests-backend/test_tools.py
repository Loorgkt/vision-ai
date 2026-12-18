"""R6: tool registry — real offline tools, safety limits, disable switch, journal.

Security contract under test: no network imports in the tools module, string
payloads only (no filesystem reach), input/output caps, per-call timeout,
disabled tools refuse to run, unknown tools are rejected.
"""
import ast
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('tools_registry', ROOT / 'backend' / 'tools_registry.py')
tools = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tools)


@pytest.fixture(autouse=True)
def fresh_registry(monkeypatch):
    monkeypatch.setattr(tools, 'REGISTRY', tools.ToolRegistry())


# ---------------- real tools ----------------

def test_json_validate_reports_errors_with_position():
    ok = tools.REGISTRY.call('json_validate', {'text': '{"a": 1}'})
    assert ok['ok'] and 'dict' in ok['info']
    bad = tools.REGISTRY.call('json_validate', {'text': '{"a": '})
    assert not bad['ok'] and 'line 1' in bad['errors'][0]


def test_html_check_finds_real_problems():
    ok = tools.REGISTRY.call('html_check', {'text':
        '<html><head><title>t</title></head><body><h1>x</h1><img src="a.png" alt="a"></body></html>'})
    assert ok['ok']
    bad = tools.REGISTRY.call('html_check', {'text':
        '<html><body><h1>x</h1><img src="a.png"><p id="z"></p><p id="z"></p></body></html>'})
    joined = ' '.join(bad['errors'])
    assert not bad['ok']
    assert 'alt' in joined and 'duplicate id' in joined and 'title' in joined


def test_py_lint_and_format():
    src = 'import os\nimport sys\n\ndef f(x):\n    if x == None:\n        pass\n    except:\n        pass\n'
    src = 'import os\nimport json\n\ndef f(x):\n    return x == None\n'
    lint = tools.REGISTRY.call('py_lint', {'text': src})
    joined = ' '.join(lint['errors'])
    assert not lint['ok'] and 'unused import' in joined and 'is not' in joined
    fmt = tools.REGISTRY.call('py_format', {'text': 'x=1\n\n\n\ny=2'})
    assert fmt['ok'] and fmt['changed'] and fmt['text'].strip() == 'x = 1\ny = 2'.replace('\\n', '\n').strip()
    ast.parse(fmt['text'])  # formatted output is valid python


def test_docs_search_is_offline_full_text():
    docs = [{'title': 'Install guide', 'body': 'pip install vision; configure the token'},
            {'title': 'API', 'body': 'POST /jobs submits a task'}]
    result = tools.REGISTRY.call('docs_search', {'query': 'token configure', 'docs': docs})
    assert result['ok'] and result['hits'][0]['title'] == 'Install guide'


# ---------------- safety limits ----------------

def test_unknown_and_disabled_tools_refuse():
    with pytest.raises(tools.ToolError, match='Unknown tool'):
        tools.REGISTRY.call('rm_rf', {'text': 'x'})
    tools.REGISTRY.set_enabled('py_lint', False)
    with pytest.raises(tools.ToolError, match='disabled'):
        tools.REGISTRY.call('py_lint', {'text': 'x = 1'})
    tools.REGISTRY.set_enabled('py_lint', True)
    tools.REGISTRY.call('py_lint', {'text': 'x = 1'})  # works again


def test_input_and_output_limits():
    with pytest.raises(tools.ToolError, match='Input too large'):
        tools.REGISTRY.call('json_validate', {'text': 'x' * (tools.MAX_INPUT + 1)})
    with pytest.raises(tools.ToolError, match='Unknown tool'):
        tools.REGISTRY.call('nope', {'text': 'x'})
    big = tools.ToolRegistry()
    big._tools['hog'] = {'description': 'violates output cap', 'handler': lambda p: {'data': 'y' * tools.MAX_OUTPUT}}
    big._state['hog'] = {'enabled': True, 'calls': 0, 'errors': 0}
    result = big.call('hog', {'text': 'x'})
    assert not result['ok'] and 'output too large' in result['errors'][0]


def test_timeout_kills_a_hanging_tool():
    reg = tools.ToolRegistry()
    reg._tools['hang'] = {'description': 'hangs', 'handler': lambda p: __import__('time').sleep(30) or {}}
    reg._state['hang'] = {'enabled': True, 'calls': 0, 'errors': 0}
    monkey_calls = []
    original = tools.CALL_TIMEOUT_S
    try:
        tools.CALL_TIMEOUT_S = 0.3
        with pytest.raises(tools.ToolError, match='timeout'):
            reg.call('hang', {'text': 'x'})
    finally:
        tools.CALL_TIMEOUT_S = original
    assert reg.journal()[0]['ok'] is False


def test_payload_type_and_journal():
    with pytest.raises(tools.ToolError, match='object'):
        tools.REGISTRY.call('json_validate', 'not-a-dict')
    with pytest.raises(tools.ToolError, match='string'):
        tools.REGISTRY.call('json_validate', {'text': 123})
    tools.REGISTRY.call('json_validate', {'text': '{}'})
    entry = tools.REGISTRY.journal(1)[0]
    assert entry['tool'] == 'json_validate' and entry['ok'] and entry['duration_ms'] >= 0


# ---------------- security contract ----------------

def test_tools_module_has_no_network_or_fs_access():
    tree = ast.parse((ROOT / 'backend' / 'tools_registry.py').read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split('.')[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split('.')[0])
    banned = {'socket', 'urllib', 'http', 'requests', 'httpx', 'subprocess', 'os', 'shutil', 'pathlib', 'ctypes'}
    assert not (imported & banned), imported & banned


def test_tool_audit_files_maps_extensions():
    files = [
        {'path': 'a.json', 'content': '{"ok": true}'},
        {'path': 'b.py', 'content': 'import sys\nx = 1\n'},
        {'path': 'c.html', 'content': '<html><head><title>t</title></head><body><h1>h</h1></body></html>'},
        {'path': 'd.md', 'content': '# ignored'},
    ]
    checks = tools.tool_audit_files(files)
    names = [c['check'] for c in checks]
    assert 'tool:json_validate:a.json' in names
    assert 'tool:py_lint:b.py' in names
    assert 'tool:html_check:c.html' in names
    assert len(checks) == 3  # md has no tool
    by_name = {c['check']: c for c in checks}
    assert by_name['tool:json_validate:a.json']['ok']
    assert not by_name['tool:py_lint:b.py']['ok']  # unused import sys


def test_tool_run_job_is_accepted_by_submit():
    # The job pipeline must accept tool_run end to end (submit-side validation).
    import importlib.util as _il, tempfile
    spec = _il.spec_from_file_location('vb', ROOT / 'backend' / 'vision_backend.py')
    vb = _il.module_from_spec(spec)
    spec.loader.exec_module(vb)
    store = vb.Store(tempfile.mkdtemp())
    jobid, created = store.submit({'tool': 'json_validate', 'payload': {'text': '{}'}}, kind='tool_run')
    assert created and len(jobid) == 32
    with pytest.raises(ValueError):
        store.submit({'tool': 'x'}, kind='tool_run')
    with pytest.raises(ValueError):
        store.submit({'nope': 1}, kind='tool_run')
