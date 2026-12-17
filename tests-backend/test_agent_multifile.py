"""R1: large multi-file projects — manifest-driven batched generation.

Real checks here: 12- and 20-file projects are generated in batches without
truncation, generation resumes from the checkpoint mid-way, and repairs touch
only broken files while the merge never deletes anything.
"""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('agent_workflow', ROOT / 'backend' / 'agent_workflow.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

spec2 = importlib.util.spec_from_file_location('app_studio', ROOT / 'backend' / 'app_studio.py')
studio_mod = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(studio_mod)

MINI_SERVER = (
    'import argparse, json\n'
    'from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler\n'
    'def add(a, b):\n'
    '    return a + b\n'
    'class Handler(BaseHTTPRequestHandler):\n'
    '    def log_message(self, *args):\n'
    '        pass\n'
    '    def do_GET(self):\n'
    '        if self.path == "/health":\n'
    '            body = json.dumps({"status": "ok", "sum": add(2, 3)}).encode()\n'
    '        else:\n'
    '            self.send_response(404); self.end_headers(); return\n'
    '        self.send_response(200)\n'
    '        self.send_header("Content-Length", str(len(body)))\n'
    '        self.end_headers(); self.wfile.write(body)\n'
    'def main():\n'
    '    parser = argparse.ArgumentParser()\n'
    '    parser.add_argument("--port", type=int, default=8765)\n'
    '    args = parser.parse_args()\n'
    '    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()\n'
    'if __name__ == "__main__":\n'
    '    main()\n'
)

MINI_TEST = (
    'import unittest\n'
    'import app\n'
    'class T(unittest.TestCase):\n'
    '    def test_add(self):\n'
    '        self.assertEqual(app.add(2, 3), 5)\n'
)


def make_catalog(n_modules, broken=None):
    cat = {'app.py': MINI_SERVER, 'test_app.py': MINI_TEST}
    for i in range(1, n_modules + 1):
        cat[f'mod_{i:02d}.py'] = f'def value():\n    return {i}\n'
    if broken:
        cat[broken] = 'def broken(:\n    pass\n'
    return cat


class Scripted:
    """Role-keyed gateway: architect plans the manifest, developer fills batches."""

    def __init__(self, manifest, catalog, repair_content=None):
        self.manifest = manifest
        self.catalog = catalog
        self.repair_content = repair_content
        self.roles = []
        self.developer_calls = 0

    def complete(self, role, system, user):
        self.roles.append(role)
        if role == 'architect':
            plan = {'summary': 'large project', 'steps': ['plan', 'build']}
            if self.manifest:
                plan['files'] = self.manifest
            return json.dumps(plan), 'test-model'
        if role == 'developer':
            self.developer_calls += 1
            ctx = json.loads(user.split('\n\n')[0]) if user.lstrip().startswith('{') else {}
            wanted = ctx.get('generate_only') or list(self.catalog)
            files = [{'path': p, 'content': self.catalog[p]} for p in wanted if p in self.catalog]
            return json.dumps({'files': files}), 'test-model'
        if role == 'debugger':
            return json.dumps({'files': [{'path': self.repair_content[0],
                                          'content': self.repair_content[1]}]}), 'test-model'
        return 'Review: untested runtime risks remain.', 'test-model'


def test_twelve_file_project_generated_in_batches(tmp_path):
    catalog = make_catalog(10)
    manifest = sorted(catalog)  # 12 paths: 10 modules + app.py + test_app.py
    gateway = Scripted(manifest, catalog)
    state = m.AgentWorkflow(gateway, tmp_path / 'state.json').start('Big project')
    assert state['stage'] == 'complete'
    assert {f['path'] for f in state['files']} == set(manifest)
    assert gateway.developer_calls == len(manifest) // m.BATCH_SIZE  # batches of two
    assert all(c['ok'] for c in state['checks'])


def test_twenty_file_app_studio_runs_real_tests_and_launch(tmp_path):
    catalog = make_catalog(18)  # 20 files total
    manifest = sorted(catalog)
    gateway = Scripted(manifest, catalog)
    studio = studio_mod.AppStudio(gateway, tmp_path / 'w')
    state = studio.build('HTTP service in 20 modules')
    assert len(state['files']) == 20
    assert {f['path'] for f in state['files']} == set(manifest)
    assert state['test_runs'][-1]['exit_code'] == 0  # REAL unittest run
    assert state['launch']['health'] == 200  # REAL HTTP probe
    assert state['repairs'] == 0


def test_resume_continues_after_checkpoint_mid_generation(tmp_path):
    catalog = make_catalog(8)  # 10 files total
    manifest = sorted(catalog)
    done = manifest[:4]
    checkpoint = tmp_path / 'state.json'
    checkpoint.write_text(json.dumps({
        'version': 1, 'goal': 'Big project', 'stage': 'developer',
        'plan': {'summary': 'large project', 'steps': ['plan', 'build'], 'files': manifest},
        'files': [{'path': p, 'content': catalog[p]} for p in done],
        'checks': [], 'repairs': 0, 'review': None, 'events': [],
    }))
    gateway = Scripted(manifest, catalog)
    state = m.AgentWorkflow(gateway, checkpoint).resume()
    assert state['stage'] == 'complete'
    assert 'architect' not in gateway.roles  # planning is not redone
    assert {f['path'] for f in state['files']} == set(manifest)


def test_large_project_repair_touches_only_broken_file(tmp_path):
    catalog = make_catalog(8, broken='mod_03.py')  # 10 files, one syntactically broken
    manifest = sorted(catalog)
    gateway = Scripted(manifest, catalog, repair_content=('mod_03.py', 'def fixed():\n    return 7\n'))
    state = m.AgentWorkflow(gateway, tmp_path / 'state.json').start('Big project')
    assert state['repairs'] == 1
    assert state['stage'] == 'complete'
    names = {f['path'] for f in state['files']}
    assert set(manifest) <= names  # nothing deleted by the scoped repair
    fixed = next(f for f in state['files'] if f['path'] == 'mod_03.py')
    assert 'fixed' in fixed['content']
    assert all(c['ok'] for c in state['checks'])
