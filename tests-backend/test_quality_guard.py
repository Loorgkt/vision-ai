"""Quality guard tests: the preflight gate, the project-id contract (bug
783f5fe3: 'invalid project id' killed a run before requirements), and failure
diagnostics — a project run must never crash naked and never report a false
success."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(ROOT / 'tests-backend'))
sys.path.insert(0, str(ROOT / 'backend'))

vb = load('vb_qg', 'backend/vision_backend.py')
autonomous = load('autonomous_qg', 'backend/autonomous.py')
pf = load('preflight_qg', 'backend/preflight.py')


class StormGateway:
    """PERMANENTLY dead provider: every call fails non-transiently. (Temporary
    429/524 outages now propagate to the Worker pause/retry machinery by
    specification; a permanent failure still ends as a structured result.)"""
    def complete(self, *a, **k):
        raise RuntimeError('Model unavailable: provider decommissioned')


class FakeGw:
    def __init__(self, *a, **k):
        pass
    def verify_free_prices(self):
        return None


class DownGw:
    def __init__(self, *a, **k):
        pass
    def verify_free_prices(self):
        raise OSError('network unreachable')


def fake_load_auton():
    class Mod:
        @staticmethod
        def run_autonomous():
            return None
    return Mod


class FakeTools:
    REGISTRY = object()


def fake_load_tools():
    return FakeTools()


def make_store(tmp_path):
    return vb.Store(str(tmp_path / 'jobs'))


GOAL = 'Build a tiny module with unit tests and an index page'


# ---------------- project id contract (bug 783f5fe3) ----------------

def test_project_id_is_normalized_to_the_memory_slug():
    out = vb.validate_autonomous_run({'goal': GOAL, 'allow_external_model': True,
                                      'project_id': 'ANIMATIONAISTUDIO'})
    assert out['project_id'] == 'animationaistudio'
    out = vb.validate_autonomous_run({'goal': GOAL, 'allow_external_model': True,
                                      'project_id': ' My.Project.1 '})
    assert out['project_id'] == 'my.project.1'


def test_project_id_invalid_charset_rejected_with_clear_message():
    try:
        vb.validate_autonomous_run({'goal': GOAL, 'allow_external_model': True,
                                    'project_id': 'плохой/ид!'})
    except ValueError as error:
        assert 'project_id' in str(error) and 'строчные' in str(error)
    else:
        raise AssertionError('invalid project_id accepted')


def test_bug_783f5fe3_regression_uppercase_project_no_crash(tmp_path):
    """The exact production failure: an uppercase project id reached Project
    Memory and raised 'invalid project id' between goal-accepted and
    requirements. Now it normalizes and the run proceeds structurally."""
    out = autonomous.run_autonomous(
        GOAL, {'goal': GOAL, 'allow_external_model': True,
               'project_id': 'ANIMATIONAISTUDIO'},
        StormGateway(), tmp_path)
    assert isinstance(out, dict), 'run must return a structured result, never raise'
    assert out['ok'] is False
    assert out['failed_phase'] == 'requirements'
    assert out['journal'], 'failures must be journaled'
    assert 'Model unavailable' in out['error']
    assert out.get('error_type') == 'RuntimeError'
    assert out.get('state') == 'done_with_errors'


def test_memory_storage_failure_degrades_with_journal_note(monkeypatch, tmp_path):
    def boom(root):
        raise OSError('disk full')
    monkeypatch.setattr(autonomous.project_memory, 'ProjectMemory', boom)
    out = autonomous.run_autonomous(
        GOAL, {'goal': GOAL, 'allow_external_model': True},
        StormGateway(), tmp_path)
    assert out['ok'] is False
    assert any('memory unavailable' in str(e.get('detail')) for e in out['journal'])


# ---------------- preflight gate ----------------

def test_preflight_passes_when_chain_is_healthy(monkeypatch, tmp_path):
    monkeypatch.setenv('VISION_BACKEND_TOKEN', 'x' * 40)
    pre = pf.run_preflight(make_store(tmp_path), FakeGw, fake_load_auton,
                           fake_load_tools, worker_alive=lambda: True)
    assert pre['ok'] is True
    assert len(pre['checks']) == 6 and all(c['ok'] for c in pre['checks'])


def test_preflight_blocks_without_worker_and_names_the_reason(monkeypatch, tmp_path):
    monkeypatch.setenv('VISION_BACKEND_TOKEN', 'x' * 40)
    pre = pf.run_preflight(make_store(tmp_path), FakeGw, fake_load_auton,
                           fake_load_tools, worker_alive=lambda: False)
    assert pre['ok'] is False
    assert 'Worker' in pf.format_failures(pre['checks'])


def test_preflight_model_outage_is_marked_pausable(monkeypatch, tmp_path):
    monkeypatch.setenv('VISION_BACKEND_TOKEN', 'x' * 40)
    pre = pf.run_preflight(make_store(tmp_path), DownGw, fake_load_auton,
                           fake_load_tools, worker_alive=lambda: True)
    assert pre['ok'] is False
    msg = pf.format_failures(pre['checks'])
    assert 'Model unavailable' in msg
    # the engine will PAUSE such a job and retry later instead of failing forever
    assert vb.bjobs.is_rate_limit_error(msg)


def test_preflight_missing_token_fails_auth_check(monkeypatch, tmp_path):
    monkeypatch.delenv('VISION_BACKEND_TOKEN', raising=False)
    pre = pf.run_preflight(make_store(tmp_path), FakeGw, fake_load_auton,
                           fake_load_tools, worker_alive=lambda: True,
                           probe_model=False)
    assert pre['ok'] is False
    assert 'авторизация' in pf.format_failures(pre['checks'])


# ---------------- failure diagnostics ----------------

def test_finish_keeps_diagnostics_on_failure(tmp_path):
    store = make_store(tmp_path)
    jobid, _ = store.submit({'files': []}, kind='validate_project')
    assert store.claim()[0] == jobid
    diag = {'ok': False, 'failed_phase': 'plan-engine', 'error': 'boom',
            'diagnostics': {'error_type': 'RuntimeError', 'cause': 'boom'}}
    store.finish(jobid, result=diag, error=RuntimeError('boom'))
    rec = store.get(jobid)
    assert rec['state'] == 'failed'
    assert rec['error'] == 'boom'
    assert rec['result']['failed_phase'] == 'plan-engine', \
        'a failed job must keep its diagnostic result'


def test_worker_tracks_failed_phase_and_saves_traceback(tmp_path):
    store = make_store(tmp_path)
    jobid, _ = store.submit({'files': []}, kind='validate_project')
    with store.connect() as db:
        vb.bjobs.record_event(db, jobid, 'phase',
                              {'phase': 'requirements', 'started': True,
                               'detail': 'анализ требований пользователя'})
    worker = vb.Worker(store)
    assert worker._last_started_phase(jobid) == 'requirements'
    path = worker._save_traceback(jobid, 'Traceback (most recent call last):\nRuntimeError: boom')
    assert path and 'RuntimeError: boom' in Path(path).read_text()
