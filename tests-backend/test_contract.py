"""API Contract Validation — cross-file interface checks (benchmark cases)."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


contract = load('contract_t', 'backend/contract.py')
coordinator = load('coordinator_t', 'backend/coordinator.py')


def _viol(files, planned=None):
    return contract.check_contracts(files, planned=planned)['violations']


def _kinds(files, planned=None):
    return [v['kind'] for v in _viol(files, planned)]


# ---- benchmark R1: gui_app imports functions from a class-based module ----
def test_benchmark_gui_missing_export():
    files = [
        {'path': 'tracker_logic.py', 'content':
            'class ExpenseTracker:\n    def add(self, name, amount, category):\n        pass\n'},
        {'path': 'gui_app.py', 'content':
            'from tracker_logic import add_expense\nadd_expense("x", 1, "food")\n'},
    ]
    violations = _viol(files)
    hits = [v for v in violations if v['kind'] == 'missing-export']
    assert hits and 'add_expense' in hits[0]['detail']
    assert 'tracker_logic.py' in hits[0]['related']


# ---- benchmark R2: main imports a missing enum + missing class usage ----
def test_benchmark_missing_class_and_export():
    files = [
        {'path': 'snake_logic.py', 'content': 'INITIAL = (1, 0)\n'},
        {'path': 'main.py', 'content':
            'from snake_logic import Direction, start_game\n'
            'class Sub(Direction):\n    pass\n'
            'start_game()\n'},
    ]
    kinds = _kinds(files)
    assert 'missing-class' in kinds or 'missing-export' in kinds


# ---- benchmark R3: frontend /todos vs backend /api/todos ----
def test_benchmark_api_mismatch():
    files = [
        {'path': 'app.py', 'content':
            "from flask import Flask\napp = Flask(__name__)\n"
            "@app.route('/api/todos', methods=['GET'])\n"
            "@app.route('/api/todos', methods=['POST'])\n"
            "def t():\n    return ''\n"},
        {'path': 'static/app.js', 'content': "fetch('/todos', {method: 'POST'})\n"},
    ]
    violations = _viol(files)
    hits = [v for v in violations if v['kind'] == 'api-mismatch']
    assert hits, violations
    assert '/todos' in hits[0]['detail']
    assert 'app.py' in hits[0]['related']


def test_api_match_ok_and_param_rules():
    files = [
        {'path': 'app.py', 'content':
            "from flask import Flask\napp = Flask(__name__)\n"
            "@app.route('/api/todos', methods=['GET', 'POST'])\n"
            "def t():\n    return ''\n"
            "@app.route('/api/todos/<int:tid>/complete', methods=['PATCH'])\n"
            "def c(tid):\n    return ''\n"},
        {'path': 'static/app.js', 'content':
            "fetch('/api/todos', {method: 'GET'})\n"
            "fetch('/api/todos/${id}/complete', {method: 'PATCH'})\n"},
    ]
    assert not [v for v in _viol(files) if v['kind'] == 'api-mismatch']


# ---- missing-attribute ----
def test_missing_attribute():
    files = [
        {'path': 'lib.py', 'content': 'CONST = 1\n'},
        {'path': 'main.py', 'content': 'import lib\nprint(lib.MISSING)\n'},
    ]
    hits = [v for v in _viol(files) if v['kind'] == 'missing-attribute']
    assert hits and 'MISSING' in hits[0]['detail']


# ---- call-arity ----
def test_call_arity_wrong_arg_count():
    files = [
        {'path': 'lib.py', 'content': 'def add(a, b):\n    return a + b\n'},
        {'path': 'main.py', 'content': 'from lib import add\nadd(1)\nadd(1, 2)\n'},
    ]
    hits = [v for v in _viol(files) if v['kind'] == 'call-arity']
    assert len(hits) == 1
    assert 'needs at least 2' in hits[0]['detail']


def test_call_arity_varargs_and_locals_ok():
    files = [
        {'path': 'lib.py', 'content': 'def log(*args):\n    pass\n'},
        {'path': 'main.py', 'content':
            'from lib import log\nlog(1, 2, 3)\n'
            'def local(a):\n    pass\nlocal(5)\nlocal(1, 2)  # too many\n'},
    ]
    hits = [v for v in _viol(files) if v['kind'] == 'call-arity']
    assert len(hits) == 1 and 'at most 1' in hits[0]['detail']


# ---- missing-module with planned manifest semantics ----
def test_missing_module_fires_only_for_planned_files():
    files = [{'path': 'main.py', 'content': 'from later_mod import x\n'}]
    # planned manifest includes later_mod.py but it was never generated
    assert 'missing-module' in _kinds(files, planned={'later_mod.py', 'main.py'})
    # unknown module = possibly third-party: not flagged
    assert 'missing-module' not in _kinds(files)


# ---- syntax ----
def test_syntax_violation():
    assert 'syntax' in _kinds([{'path': 'bad.py', 'content': 'def f(:\n'}])


# ---- clean project passes ----
def test_clean_project_no_violations():
    files = [
        {'path': 'lib.py', 'content': 'def add(a, b):\n    return a + b\n'},
        {'path': 'main.py', 'content': 'from lib import add\nassert add(1, 2) == 3\n'},
        {'path': 'static/app.js', 'content': "fetch('/api/x', {method: 'GET'})\n"},
        {'path': 'app.py', 'content':
            "from flask import Flask\napp = Flask(__name__)\n"
            "@app.route('/api/x', methods=['GET'])\n"
            "def x():\n    return ''\n"},
    ]
    assert _viol(files) == []


# ---- coordinator.verify_interfaces keeps its contract ----
def test_verify_interfaces_delegation_compatible():
    files = [
        {'path': 'tracker_logic.py', 'content': 'class ExpenseTracker:\n    pass\n'},
        {'path': 'gui_app.py', 'content': 'from tracker_logic import add_expense\n'},
    ]
    result = coordinator.verify_interfaces(files)
    assert result['ok'] is False
    assert any(p['kind'] == 'missing-export' for p in result['problems'])
    good = [
        {'path': 'lib.py', 'content': 'def f():\n    pass\n'},
        {'path': 'use.py', 'content': 'from lib import f\nf()\n'},
    ]
    assert coordinator.verify_interfaces(good)['ok'] is True


def test_contract_summary_text():
    summary = contract.contract_summary(_viol([
        {'path': 'tracker_logic.py', 'content': 'class ExpenseTracker:\n    pass\n'},
        {'path': 'gui_app.py', 'content': 'from tracker_logic import add_expense\n'},
    ]))
    assert 'CONTRACT VIOLATIONS' in summary and 'missing-export' in summary


# ---- benchmark R3 (faithful): function-based backend, no framework routes ----
def test_r3_function_backend_endpoint_drift():
    """api.js calls GET /todos but main.py only serves items_list/health —
    the real benchmark drift, invisible to the routes-only pairing."""
    files = [
        {'path': 'main.py', 'content':
         'def items_list():\n    return []\n\ndef health():\n    return 1\n'},
        {'path': 'api.js', 'content':
         "fetch('/todos', {method: 'GET'})\nfetch('/health', {method: 'GET'})\n"},
    ]
    violations = _viol(files)
    hits = [v for v in violations if v['kind'] == 'missing-export'
            and 'todos' in v['detail']]
    assert hits, violations
    assert '/health' not in hits[0]['detail']


def test_r3_function_backend_family_match_ok():
    """list_todos legitimately serving /todos is NOT drift."""
    files = [
        {'path': 'main.py', 'content':
         'def list_todos():\n    return []\n\ndef health():\n    return 1\n'},
        {'path': 'api.js', 'content':
         "fetch('/todos', {method: 'GET'})\nfetch('/health', {method: 'GET'})\n"},
    ]
    assert _viol(files) == []


# ---- regression: slashless rules/urls must never crash the pairing ----
def test_slashless_rules_and_urls_do_not_crash():
    files = [
        {'path': 'main.py', 'content':
         'import os\nKEY = os.environ.get("LLM_BASE_URL", "x")\n'},
        {'path': 'api.js', 'content': "fetch('todos', {method: 'GET'})\n"},
    ]
    result = contract.check_contracts(files)   # must not raise IndexError
    assert isinstance(result['violations'], list)
