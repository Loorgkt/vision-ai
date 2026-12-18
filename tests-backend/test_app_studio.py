import importlib.util
import json
from pathlib import Path
import socket
import sys
import urllib.request

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sandbox'))
from restricted_executor import netns_supported  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'sandbox'))

spec = importlib.util.spec_from_file_location('app_studio', ROOT / 'backend' / 'app_studio.py')
studio_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(studio_mod)

APP_FIXED = '''import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NOTES = []

def add_note(text):
    NOTES.append({'text': text})
    return NOTES[-1]

def list_notes():
    return list(NOTES)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_GET(self):
        if self.path == '/health':
            body = json.dumps({'status': 'ok'}).encode()
        elif self.path == '/notes':
            body = json.dumps(list_notes()).encode()
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    server.serve_forever()

if __name__ == '__main__':
    main()
'''

APP_BROKEN = APP_FIXED.replace(
    "NOTES.append({'text': text})\n    return NOTES[-1]",
    "NOTES.append({'wrong': text})\n    return NOTES[-1]")

TEST_APP = '''import unittest
import app

class NoteTests(unittest.TestCase):
    def setUp(self):
        app.NOTES.clear()
    def test_add_and_list(self):
        app.add_note('hello')
        self.assertEqual(app.list_notes(), [{'text': 'hello'}])
'''


class Fake:
    """Model stand-in returning invented synthetic project code; no network."""
    broken_first = True

    def __init__(self):
        self.roles = []
        self.contexts = {}

    def complete(self, role, system, user):
        self.roles.append(role)
        self.contexts.setdefault(role, []).append(user)
        if role == 'architect':
            return json.dumps({'summary': 'notes service', 'steps': ['app', 'tests']}), 'fake-model'
        if role == 'developer':
            content = APP_BROKEN if self.broken_first else APP_FIXED
            return json.dumps({'files': [
                {'path': 'app.py', 'content': content},
                {'path': 'test_app.py', 'content': TEST_APP},
            ]}), 'fake-model'
        if role == 'debugger':
            return json.dumps({'files': [
                {'path': 'app.py', 'content': APP_FIXED},
                {'path': 'test_app.py', 'content': TEST_APP},
            ]}), 'fake-model'
        return 'Review from text only; results above are the source of truth.', 'fake-model'


def test_build_runs_real_tests_repairs_from_real_output_and_launches(tmp_path):
    gateway = Fake()
    gateway.broken_first = True
    studio = studio_mod.AppStudio(gateway, tmp_path / 'work')
    state = studio.build('Notes service with unittest tests')
    assert state['repairs'] == 1
    assert state['test_runs'][0]['exit_code'] != 0
    assert state['test_runs'][1]['exit_code'] == 0
    assert state['test_runs'][0]['network_isolated'] == netns_supported()
    # the debugger received the REAL unittest failure output
    debug_ctx = gateway.contexts['debugger'][0]
    assert 'AssertionError' in debug_ctx and 'test_add_and_list' in debug_ctx
    assert state['launch']['health'] == 200 and 'ok' in state['launch']['health_body']
    saved = Path(state['project_dir'])
    assert (saved / 'app.py').exists() and (saved / 'vision-build-report.json').exists()
    report = json.loads((saved / 'vision-build-report.json').read_text())
    assert report['repairs'] == 1 and 'trusted mode' in report['execution']


def test_sabotage_is_repaired_from_real_test_output(tmp_path):
    gateway = Fake()
    gateway.broken_first = False
    studio = studio_mod.AppStudio(gateway, tmp_path / 'work')
    state = studio.build('Notes service')
    assert state['repairs'] == 0 and state['test_runs'][-1]['exit_code'] == 0
    broken = [{'path': 'app.py', 'content': APP_BROKEN}, {'path': 'test_app.py', 'content': TEST_APP}]
    repaired = studio.repair_with_real_output(broken, goal='fix sabotage')
    assert repaired['repairs'] == 1
    assert repaired['test_runs'][0]['exit_code'] != 0
    assert repaired['test_runs'][-1]['exit_code'] == 0
    assert 'AssertionError' in gateway.contexts['debugger'][-1]


def test_build_refuses_without_real_tests(tmp_path):
    studio = studio_mod.AppStudio(Fake(), tmp_path / 'w')
    with pytest.raises(studio_mod.StudioError, match='run_tests'):
        studio.build('goal', run_tests=False)


def test_model_cannot_drop_tests_or_hide_failure(tmp_path):
    class Dropper(Fake):
        broken_first = True

        def complete(self, role, system, user):
            if role == 'debugger':
                return json.dumps({'files': [{'path': 'app.py', 'content': APP_FIXED}]}), 'fake-model'
            return super().complete(role, system, user)

    studio = studio_mod.AppStudio(Dropper(), tmp_path / 'w')
    state = studio.build('goal')
    names = {f['path'] for f in state['files']}
    assert any(n.startswith('test_') for n in names)  # dropped tests survive via merge
    assert state['test_runs'][-1]['exit_code'] == 0  # real tests really ran and passed


def test_files_must_include_python_and_unit_tests(tmp_path):
    class Minimal(Fake):
        broken_first = False

        def complete(self, role, system, user):
            if role == 'developer':
                return json.dumps({'files': [{'path': 'app.py', 'content': 'print(1)\n'}]}), 'fake-model'
            return super().complete(role, system, user)

    studio = studio_mod.AppStudio(Minimal(), tmp_path / 'w')
    with pytest.raises(studio_mod.aw.WorkflowError, match='unit tests'):
        studio.build('goal')
