"""R4: project archive — versions, persistence across restart, FTS search, context.

The «restart» case re-opens a fresh ProjectStore on the same database file,
which is exactly what a service restart does with the /data volume.
"""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('projects', ROOT / 'backend' / 'projects.py')
projects = importlib.util.module_from_spec(spec)
spec.loader.exec_module(projects)

FILES_V1 = [
    {'path': 'calc.py', 'content': 'def add(a, b):\n    return a + b\n'},
    {'path': 'test_calc.py', 'content': 'import unittest\nimport calc\n'},
]
FILES_V2 = [
    {'path': 'calc.py', 'content': 'def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b\n'},
    {'path': 'test_calc.py', 'content': 'import unittest\nimport calc\n'},
]


def make_store(tmp_path):
    return projects.ProjectStore(tmp_path / 'projects.db')


def test_create_get_and_files(tmp_path):
    store = make_store(tmp_path)
    created = store.create('Calculator', 'tiny math toolkit', FILES_V1, note='first cut',
                           checks=[{'check': 'unittest', 'ok': True}])
    assert created['version'] == 1
    record = store.get(created['id'])
    assert record['name'] == 'Calculator' and record['goal'] == 'tiny math toolkit'
    assert record['files'] == FILES_V1
    assert record['versions'][0]['checks_ok'] == 1 and record['versions'][0]['checks_total'] == 1
    assert store.get_files(created['id']) == FILES_V1


def test_versions_are_immutable_history(tmp_path):
    store = make_store(tmp_path)
    created = store.create('Calculator', '', FILES_V1)
    second = store.add_version(created['id'], FILES_V2, note='added sub()')
    assert second['version'] == 2
    assert store.get_files(created['id'], 1) == FILES_V1
    assert store.get_files(created['id'], 2) == FILES_V2
    record = store.get(created['id'])
    assert [v['version'] for v in record['versions']] == [1, 2]
    assert record['versions'][1]['note'] == 'added sub()'


def test_restart_then_continue_and_search(tmp_path):
    store = make_store(tmp_path)
    created = store.create('Weather service', 'HTTP weather microservice', FILES_V1,
                           note='bootstrap with forecast parser')
    store.close = lambda: None  # nothing to close; reopen is the restart
    # service restart: brand-new store object over the same database file
    reopened = make_store(tmp_path)
    record = reopened.get(created['id'])
    assert record and record['files'] == FILES_V1
    continued = reopened.add_version(created['id'], FILES_V2, note='continue after restart')
    assert continued['version'] == 2
    hits = reopened.search('forecast parser')
    assert any(h['id'] == created['id'] for h in hits)
    hits = reopened.search('Weather')
    assert hits and hits[0]['id'] == created['id']
    hits = reopened.search('sub')  # matches v2 file body
    assert any(h['id'] == created['id'] and h['version'] == 2 for h in hits)


def test_context_gives_model_the_history(tmp_path):
    store = make_store(tmp_path)
    created = store.create('Notes app', 'notes with search', FILES_V1, note='v1')
    store.add_version(created['id'], FILES_V2, note='v2', report={'rounds': 1})
    ctx = store.context(created['id'])
    assert ctx['name'] == 'Notes app' and ctx['goal'] == 'notes with search'
    assert [v['version'] for v in ctx['versions']] == [1, 2]
    assert ctx['latest']['version'] == 2 and ctx['latest']['note'] == 'v2'
    assert ctx['latest']['report'] == {'rounds': 1}
    assert ctx['latest']['files'] == FILES_V2


def test_search_rejects_empty_and_delete_removes(tmp_path):
    store = make_store(tmp_path)
    created = store.create('Temp', '', FILES_V1)
    with pytest.raises(projects.ProjectError):
        store.search('   ')
    assert store.delete(created['id']) is True
    assert store.get(created['id']) is None
    assert store.search('Temp') == []
    assert store.delete(created['id']) is False


def test_validation_rejects_bad_payloads():
    with pytest.raises(projects.ProjectError):
        projects.validate_create({'name': '', 'files': []})
    with pytest.raises(projects.ProjectError):
        projects.validate_create({'name': 'ok', 'files': [], 'surprise': 1})
    with pytest.raises(projects.ProjectError):
        projects.validate_version({'files': [], 'job_id': 'not-a-job-id'})
