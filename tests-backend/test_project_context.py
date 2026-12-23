"""Project Context Engine — structural analysis tests."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ctx = load('project_context_t', 'backend/project_context.py')

APP = '''from flask import Flask
from tracker_logic import add_expense, ExpenseTracker

app = Flask(__name__)


@app.route('/api/todos', methods=['GET', 'POST'])
def todos():
    return add_expense('x', 1, 'food')


@app.route('/api/todos/<int:todo_id>', methods=['DELETE'])
def drop(todo_id):
    return ExpenseTracker()
'''

TRACKER = '''class ExpenseTracker:
    def add(self, name, amount, category):
        return True


def add_expense(name, amount, category):
    return ExpenseTracker().add(name, amount, category)
'''

FRONT = '''async function load() {
  const r = await fetch('/api/todos', {method: 'GET'});
  await fetch('/api/todos', {method: 'POST'});
  axios.get('/other');
  return r;
}
'''


def _ctx():
    return ctx.build_context([
        {'path': 'app.py', 'content': APP},
        {'path': 'tracker_logic.py', 'content': TRACKER},
        {'path': 'static/app.js', 'content': FRONT},
        {'path': 'requirements.txt', 'content': 'flask\n'},
    ])


def test_functions_classes_and_signatures():
    context = _ctx()
    tracker = context['modules']['tracker_logic.py']
    fn = tracker['functions'][0]
    assert fn['name'] == 'add_expense'
    assert fn['args'] == ['name', 'amount', 'category']
    assert fn['required'] == 3
    assert tracker['classes'][0]['name'] == 'ExpenseTracker'
    assert tracker['classes'][0]['methods'][0]['name'] == 'add'
    assert 'add_expense' in tracker['exports']
    assert 'ExpenseTracker' in tracker['exports']


def test_imports_resolved_and_library_classes():
    context = _ctx()
    app = context['modules']['app.py']
    assert 'tracker_logic.py' in app['imports_resolved']
    assert context['imported_by']['tracker_logic.py'] == ['app.py']
    libs = context['libraries']
    assert 'flask' in libs['third_party']
    assert 'tracker_logic' in libs['local'] or 'tracker_logic' in str(libs)


def test_routes_extracted_with_methods():
    routes = {r['rule']: set(r['methods']) for r in _ctx()['routes']}
    assert routes['/api/todos'] == {'GET', 'POST'}
    assert routes['/api/todos/<int:todo_id>'] == {'DELETE'}


def test_fetches_extracted_with_methods():
    fetches = {(f['url'], f['method']) for f in _ctx()['fetches']}
    assert ('/api/todos', 'GET') in fetches
    assert ('/api/todos', 'POST') in fetches
    assert ('/other', 'GET') in fetches


def test_attr_uses_and_calls_recorded():
    context = _ctx()
    app = context['modules']['app.py']
    names = {c['name'] for c in app['calls']}
    assert 'add_expense' in names
    broken = ctx.build_context([{'path': 'x.py', 'content': 'import os\nos.getcwd()\n'}])
    attrs = broken['modules']['x.py']['attr_uses']
    assert attrs and attrs[0]['attr'] == 'getcwd'


def test_entry_candidates_and_main_guard():
    context = ctx.build_context([
        {'path': 'gui_app.py', 'content': 'def main():\n    pass\n\nif __name__ == "__main__":\n    main()\n'},
        {'path': 'logic.py', 'content': 'x = 1\n'},
    ])
    assert 'gui_app.py' in context['entry_candidates']
    assert context['modules']['gui_app.py']['has_main_guard'] is True
    assert context['modules']['logic.py']['has_main_guard'] is False


def test_syntax_error_is_reported_not_raised():
    context = ctx.build_context([{'path': 'bad.py', 'content': 'def broken(:\n'}])
    assert context['modules']['bad.py']['syntax_error']


def test_render_contract_lists_interfaces():
    text = ctx.render_contract(_ctx())
    assert 'PROJECT INTERFACE CONTRACT' in text
    assert 'add_expense(name, amount, category)' in text
    assert '/api/todos' in text
    assert 'GET,POST' in text or 'GET' in text


def test_context_validates_input():
    with pytest.raises(ctx.ContextError):
        ctx.build_context('nope')
    with pytest.raises(ctx.ContextError):
        ctx.build_context([{'path': 'x'}])


def test_verb_calls_on_non_paths_are_not_routes():
    """dict.get('key'), os.environ.get('X') and mock.patch('a.b.c') share the
    verb attribute names with route registration — they are NOT routes."""
    files = [
        {'path': 'config.py', 'content':
         'import os, unittest.mock\n'
         'A = os.environ.get("LLM_BASE_URL", "x")\n'
         'B = {"message": 1}.get("message")\n'
         'C = unittest.mock.patch("ai_client.llm.urllib.request.Request")\n'
         'def f():\n    pass\n'},
        {'path': 'app.py', 'content':
         'from flask import Flask\napp = Flask(__name__)\n\n'
         '@app.route("/api/ping", methods=["GET"])\ndef ping():\n    return 1\n'},
    ]
    built = ctx.build_context(files)
    rules = {r['rule'] for r in built['routes']}
    assert rules == {'/api/ping'}, rules
