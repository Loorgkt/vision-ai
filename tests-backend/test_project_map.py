"""Project Understanding Engine (module 2): deterministic maps, safe zip
import, read-only guarantees, and map→ImproveRunner integration (improve_safe).
"""
import importlib.util
import io
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pmap = load('project_map_t', 'backend/project_map.py')
vb = load('vision_backend_t2', 'backend/vision_backend.py')
sys.path.insert(0, str(ROOT / 'sandbox'))

FIXTURE = [
    {'path': 'app.py', 'content': 'import json\nimport requests\n\ndef main():\n    return 1\n'},
    {'path': 'util.py', 'content': 'VALUE = 2\n'},
    {'path': 'requirements.txt', 'content': 'requests==2.31.0\n'},
]


def test_map_reports_entry_stack_tests_and_external_deps():
    result = pmap.build_map(FIXTURE + [{'path': 'test_app.py', 'content': 'def test_x():\n    assert True\n'}])
    assert result['entry_points'] == ['app.py']
    assert 'python' in result['stack']
    assert result['tests'] == ['test_app.py']
    assert 'requests' in result['external_deps']
    assert result['executed_project_code'] is False


def test_stdlib_is_not_external():
    result = pmap.build_map(FIXTURE)
    assert 'json' not in result['external_deps']
    assert 'requests' in result['external_deps']


def test_summary_states_missing_tests_verbatim():
    result = pmap.build_map(FIXTURE)
    assert 'No tests found.' in result['summary']
    assert 'Entry points: app.py.' in result['summary']


def test_summary_counts_tests_when_present():
    result = pmap.build_map(FIXTURE + [{'path': 'test_app.py', 'content': 'def test_x():\n    assert True\n'}])
    assert 'Tests found: 1 (test_app.py).' in result['summary']


def test_map_never_executes_project_code(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    evil = [{'path': 'evil.py', 'content': 'open("PWNED", "w").write("x")\n'}]
    pmap.build_map(evil)
    assert not (tmp_path / 'PWNED').exists()


def test_zip_import_roundtrip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        zf.writestr('app.py', 'x = 1\n')
        zf.writestr('docs/readme.md', '# hi\n')
    files = pmap.load_zip(buf.getvalue())
    assert sorted(f['path'] for f in files) == ['app.py', 'docs/readme.md']


def test_zip_rejects_path_traversal():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        zf.writestr('../escape.py', 'x = 1\n')
    with pytest.raises(pmap.ProjectMapError):
        pmap.load_zip(buf.getvalue())


def test_zip_rejects_garbage():
    with pytest.raises(pmap.ProjectMapError):
        pmap.load_zip(b'not a zip at all')


def test_validate_understand_run_shapes():
    files = [{'path': 'app.py', 'content': 'x = 1\n'}]
    assert vb.validate_understand_run({'files': files}) is True
    with pytest.raises(ValueError):
        vb.validate_understand_run({})
    with pytest.raises(ValueError):
        vb.validate_understand_run({'files': files, 'allow_external_model': True})
    with pytest.raises(ValueError):
        vb.validate_understand_run({'files': []})


def test_map_feeds_improve_runner_overlay_safe(tmp_path):
    """improve_safe = deterministic map as history + the proven overlay loop."""
    ti = load('test_improve_t', 'tests-backend/test_improve.py')
    files = ti.make_files()
    result = pmap.build_map(files)
    assert 'summary' in result and result['summary']
    outcome = ti.run_improve(tmp_path, ti.FakeExecutor([ti.FAIL_OUTPUT, ti.PASS_OUTPUT, ti.PASS_OUTPUT]), files=files)
    after = {f['path'] for f in outcome['files']}
    before = {f['path'] for f in files}
    assert before <= after  # overlay semantics: nothing deleted
    assert outcome.get('journal'), 'improvement journal must be recorded'
