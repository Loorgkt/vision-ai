"""Regression tests for the two engine defects surfaced by benchmark_l3
(commit f2361624): job-storage cap bricking the queue, and validate_autonomous_run
rejecting the whole Level 3 contract."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

import vision_backend as vb


def _submit(store, i):
    return store.submit({'files': [{'path': 'a.py', 'content': 'x = %d\n' % i}]},
                        idem='k%d' % i, kind='validate_project')


def test_job_storage_evicts_finished_jobs_at_cap_and_keeps_active():
    store = vb.Store(tempfile.mkdtemp())
    ids = []
    jobid, created = _submit(store, 0)
    assert created
    ids.append(jobid)
    # protect a job that is RUNNING at eviction time — it must NEVER be evicted
    with store.connect() as db:
        db.execute('UPDATE jobs SET state=? WHERE id=?', ('running', jobid))
    for i in range(1, 130):
        jobid, created = _submit(store, i)
        assert created
        ids.append(jobid)
        with store.connect() as db:
            db.execute('UPDATE jobs SET state=? WHERE id=?', ('done', jobid))
    for i in range(130, 150):
        jobid, created = _submit(store, i)
        assert created, 'submit must succeed after eviction at i=%d' % i
        ids.append(jobid)
        with store.connect() as db:
            db.execute('UPDATE jobs SET state=? WHERE id=?', ('done', jobid))
    with store.connect() as db:
        states = [r['state'] for r in db.execute('SELECT state FROM jobs')]
        total = len(states)
    assert total < 130, 'old finished jobs must be evicted'
    assert states.count('running') == 1, 'active jobs must never be evicted'
    # the surviving 'running' job is the protected one
    assert store.get(ids[0])['state'] == 'running'


def test_validate_autonomous_run_accepts_the_l3_contract():
    payload = {
        'goal': 'Build a notes app with tests',
        'allow_external_model': True,
        'allow_trusted_execution': True,
        'build_kind': 'docker_context',
        'project_id': 'my-project.1',
        'parallel': 3,
        'memory_root': '/data/memory',
        'files': [{'path': 'calc.py', 'content': 'def add(a, b):\n    return a + b\n'}],
        'webcheck_url': 'https://example.com',
        'allow_browser_control': True,
    }
    out = vb.validate_autonomous_run(payload)
    assert out['project_id'] == 'my-project.1'
    assert out['parallel'] == 3


def test_validate_autonomous_run_rejects_bad_l3_fields():
    base = {'goal': 'g' * 10, 'allow_external_model': True}
    for bad in (
        dict(base, parallel=9),
        dict(base, parallel='two'),
        dict(base, project_id='bad/id!'),
        dict(base, project_id='x' * 65),
        dict(base, memory_root=42),
        dict(base, files='not-a-list'),
        dict(base, surprise=1),
    ):
        try:
            vb.validate_autonomous_run(bad)
        except ValueError:
            continue
        raise AssertionError('accepted invalid payload: %r' % bad)


def test_permanent_model_failure_yields_structured_result_not_a_crash(tmp_path):
    """Final validation: a PERMANENT provider failure must produce a
    structured, auditable run result (journal + honest ok=False + failing
    stage), never an unhandled exception."""
    import importlib
    auton = importlib.import_module('autonomous')

    class DeadGateway:
        def complete(self, *a, **k):
            raise RuntimeError('Model unavailable: provider decommissioned')

    out = auton.run_autonomous('Build a notes app',
                               {'goal': 'Build a notes app', 'allow_external_model': True},
                               DeadGateway(), tmp_path)
    assert out['ok'] is False
    assert out['failed_phase'] == 'requirements'  # the failing stage is recorded
    assert out.get('error_type') == 'RuntimeError'
    assert out.get('state') == 'done_with_errors'   # never done/completed
    assert out['status_counts'] == {'unverified': 1}


def test_transient_429_propagates_to_the_pause_retry_machinery(tmp_path):
    """Specification contract (supersedes the old "429 -> structured result"
    contract): temporary model/HTTP errors must reach the Worker pause/retry
    mechanism — run_autonomous re-raises them and never converts them into an
    ordinary task result."""
    import importlib
    import pytest
    auton = importlib.import_module('autonomous')

    class StormGateway:
        def complete(self, *a, **k):
            raise RuntimeError('Model unavailable: HTTP 429')

    with pytest.raises(Exception) as excinfo:
        auton.run_autonomous('Build a notes app',
                             {'goal': 'Build a notes app', 'allow_external_model': True},
                             StormGateway(), tmp_path)
    assert '429' in str(excinfo.value)


def test_board_rejects_malformed_file_paths_with_feedback_for_the_architect():
    """Specification contract (supersedes "drop invalid paths silently"):
    invalid file paths are never dropped — the error names them and goes back
    to the architect for correction (call_validated corrective retry)."""
    import importlib
    import pytest
    planning = importlib.import_module('planning')
    with pytest.raises(planning.PlanningError) as excinfo:
        planning.normalize_board({'tasks': [
            {'id': 't1', 'title': 'one', 'deps': [], 'files': ['good.py', '/abs/bad.py', 42],
             'verify': ['tests'], 'status': 'pending'},
            {'id': 't2', 'title': 'two', 'deps': ['t1'], 'files': ['../escape.py', 'ok2.py'],
             'verify': ['tests'], 'status': 'pending'},
        ]})
    message = str(excinfo.value)
    assert 'invalid file path' in message
    assert '/abs/bad.py' in message or '42' in message   # the error names the paths
    # a valid board still normalizes cleanly
    board = planning.normalize_board({'tasks': [
        {'id': 't1', 'title': 'one', 'deps': [], 'files': ['good.py'],
         'verify': ['tests'], 'status': 'pending'},
        {'id': 't2', 'title': 'two', 'deps': ['t1'], 'files': ['ok2.py'],
         'verify': ['tests'], 'status': 'pending'},
    ]})
    assert board['tasks'][0]['files'] == ['good.py']
