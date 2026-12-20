"""Mandatory integration tests: REAL Worker + REAL Planning Engine + REAL
verification (RestrictedExecutor) with a scripted MockLLM.

Twelve end-to-end scenarios demanded by the technical specification:
  1. successful project
  2. HTTP 429 on requirements analysis
  3. HTTP 429 on architecture/design
  4. HTTP 429 during file generation
  5. HTTP 524 mid-run (resume must not redo finished work)
  6. backend restart during a job
  7. test failure + automatic repair
  8. build error
  9. missing tests are NOT success
 10. game engine cannot be launched -> explicit limitation
 11. cancellation
 12. pause + resume
plus: exhausted rate-limit retries end in an honest FAILED state (spec: "after
the attempts are exhausted show an honest paused/failed state with the reason").

MockLLM scripts are reproducible: per role a list of replies (dict -> JSON,
str -> raw text, Exception instance -> raised); the last item repeats.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'tests-backend'))

import vision_backend as backend  # noqa: E402
import agent_workflow as aw  # noqa: E402


# ---------------- scripted mock model ----------------

class MockLLM:
    """Scripted gateway for reproducible scenarios.

    scripts: role -> list of items. dict -> JSON text, str -> raw text,
    Exception instance -> raised as if the provider failed. The LAST item
    repeats forever. Role names are routed on the part before ':' so both
    'developer' and 'developer:task-id' hit the same script.
    """
    scripts: dict = {}
    calls: list = []          # role names in order
    log: list = []            # (role, user) in order

    def __init__(self, **kwargs):
        pass

    def verify_free_prices(self):
        return True

    def complete(self, role, system, user):
        MockLLM.calls.append(role)
        MockLLM.log.append((role, user))
        base = role.split(':')[0]
        items = MockLLM.scripts.get(base)
        if items is None:
            raise AssertionError('unexpected model role %r (scripts: %s)'
                                 % (role, sorted(MockLLM.scripts)))
        item = items.pop(0) if len(items) > 1 else items[0]
        if isinstance(item, Exception):
            raise item
        return (json.dumps(item) if isinstance(item, dict) else item), 'mock-llm'


def transport_error(code):
    """The real gateway raises WorkflowError for transport failures."""
    return aw.WorkflowError('Model unavailable: HTTP %s' % code)


# ---------------- project fixtures (real content, real tests) ----------------

REQ = {'functional': ['add two numbers', 'expose a main entry', 'tests for both'],
       'non_functional': ['deterministic'], 'constraints': ['python stdlib'],
       'risks': ['none'], 'assumptions': ['python available']}
DESIGN = {'components': [{'name': 'core', 'responsibility': 'calc logic',
                          'interfaces': ['add(a, b)'], 'files': ['calc.py']},
                         {'name': 'app', 'responsibility': 'entry point',
                          'interfaces': ['main()'], 'files': ['app.py']}],
          'data_model': ['history'], 'technology_choices': [
              {'decision': 'language',
               'options': [{'name': 'python', 'pros': [], 'cons': []}],
               'chosen': 'python', 'rationale': 'std'}],
          'risks': []}
REVIEW_PASS = {'verdict': 'pass', 'issues': [], 'checks': ['design reviewed']}

CALC_PY = 'def add(a, b):\n    return a + b\n'
TEST_CALC_PY = ('import unittest\nfrom calc import add\n\n'
                'class T(unittest.TestCase):\n'
                '    def test_add(self):\n'
                '        self.assertEqual(add(1, 2), 3)\n')
APP_PY = "from calc import add\n\ndef main():\n    return 'ok'\n"
TEST_APP_PY = ('import unittest\nfrom app import main\n\n'
               'class T(unittest.TestCase):\n'
               '    def test_main(self):\n'
               "        self.assertEqual(main(), 'ok')\n")


def files_resp(*pairs):
    return {'files': [{'path': p, 'content': c} for p, c in pairs]}


CALC_FILES = files_resp(('calc.py', CALC_PY), ('test_calc.py', TEST_CALC_PY))
APP_FILES = files_resp(('app.py', APP_PY), ('test_app.py', TEST_APP_PY))

BOARD_2 = {'summary': 'build calc app', 'steps': ['calc module', 'app entry'],
           'files': ['calc.py', 'test_calc.py', 'app.py', 'test_app.py'],
           'tasks': [
               {'id': 't_calc', 'title': 'calc module', 'deps': [],
                'files': ['calc.py', 'test_calc.py'],
                'verify': ['file:calc.py', 'file:test_calc.py', 'tests'],
                'status': 'pending'},
               {'id': 't_app', 'title': 'app entry', 'deps': ['t_calc'],
                'files': ['app.py', 'test_app.py'],
                'verify': ['file:app.py', 'file:test_app.py', 'tests'],
                'status': 'pending'}]}

BOARD_1_NOTEST = {'summary': 'calc only', 'steps': ['calc module', 'docs'],
                  'files': ['calc.py'],
                  'tasks': [
                      {'id': 't_calc', 'title': 'calc module', 'deps': [],
                       'files': ['calc.py'],
                       'verify': ['file:calc.py', 'tests'],
                       'status': 'pending'}]}

BOARD_GODOT = {'summary': 'tiny game', 'steps': ['scene', 'script'],
               'files': ['main.gd'],
               'tasks': [
                   {'id': 't_game', 'title': 'game script', 'deps': [],
                    'files': ['main.gd'],
                    'verify': ['file:main.gd'],
                    'status': 'pending'}]}


# ---------------- harness ----------------

TERMINAL = ('done', 'done_with_errors', 'failed', 'cancelled')


def unpause(store, jobid):
    """Simulate the retry delay passing (Store.pause clamps >= 30s)."""
    with store.connect() as db:
        db.execute('UPDATE jobs SET resume_after=0 WHERE id=?', (jobid,))


def phase_entries(store, jobid, needle):
    out = []
    for event in store.events(jobid, limit=200):
        if event.get('kind') != 'phase':
            continue
        data = event.get('data') or {}
        text = '%s %s %s' % (data.get('phase', ''), data.get('step', ''),
                             data.get('detail', ''))
        if needle in text:
            out.append(data)
    return out


def generation_tasks_called():
    """Task ids that the developer generation was asked for (plan_view
    carries 'current_task')."""
    found = []
    for role, user in MockLLM.log:
        if not role.startswith('developer'):
            continue
        marker = '"current_task": "'
        if marker in user:
            start = user.index(marker) + len(marker)
            found.append(user[start:user.index('"', start)])
    return found


def run_job(monkeypatch, tmp_path, scripts, goal='build a small calculator app',
            build_kind='web_static', rounds=14, extra_payload=None):
    monkeypatch.setenv('VISION_BACKEND_TOKEN', 'x' * 40)
    MockLLM.scripts = {k: list(v) for k, v in scripts.items()}
    MockLLM.calls = []
    MockLLM.log = []
    store = backend.Store(tmp_path)
    payload = {'goal': goal, 'allow_external_model': True,
               'allow_trusted_execution': True, 'build_kind': build_kind,
               'memory_root': str(tmp_path / 'mem')}
    payload.update(extra_payload or {})
    jid, _ = store.submit(payload, kind='autonomous_run')
    worker = backend.Worker(store, gateway_factory=lambda **kw: MockLLM())
    worker.start()
    try:
        deadline = time.monotonic() + 180
        paused = 0
        prev = None
        while time.monotonic() < deadline:
            job = store.get(jid)
            if job['state'] in TERMINAL:
                return store, jid, job
            if job['state'] == 'paused':
                if prev != 'paused':
                    paused += 1
                    if paused > rounds:
                        return store, jid, job
                unpause(store, jid)   # idempotent: simulate the retry delay passing
            prev = job['state']
            time.sleep(0.02)
        return store, jid, store.get(jid)
    finally:
        worker.stop()


def new_worker(store):
    """Simulate a backend restart over the same data directory."""
    worker = backend.Worker(store, gateway_factory=lambda **kw: MockLLM())
    worker.start()
    return worker


# ---------------- 1. successful project ----------------

def test_scenario_1_successful_project(monkeypatch, tmp_path):
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, APP_FILES],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    result = job['result']
    assert result['ok'] is True
    verdict = result['verdict']
    assert verdict['tests']['passed'] >= 2          # real unittest runs
    assert verdict['tests']['failed'] == 0
    assert verdict['integrity'] == 'passed'
    assert verdict['build'] == 'passed'
    assert verdict['engine'] == 'not_required'
    assert verdict['mandatory_failures'] == []
    assert {f['path'] for f in result['files']} == {
        'calc.py', 'test_calc.py', 'app.py', 'test_app.py'}


# ---------------- 2. 429 on requirements ----------------

def test_scenario_2_rate_limit_on_requirements(monkeypatch, tmp_path):
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [transport_error(429), transport_error(429), REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, APP_FILES],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    result = job['result']
    assert result['ok'] is True
    # the temporary error went to the PAUSE+RETRY mechanism, twice
    events = store.events(jid, limit=200)
    paused = [e for e in events if e.get('kind') == 'paused']
    assert len(paused) >= 2
    # the requirements stage ran exactly once (no duplicated work)
    assert len(phase_entries(store, jid, 'requirements analyzed')) == 1


# ---------------- 3. 429 on design ----------------

def test_scenario_3_rate_limit_on_design(monkeypatch, tmp_path):
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, transport_error(429), transport_error(429), DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, APP_FILES],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    events = store.events(jid, limit=200)
    assert len([e for e in events if e.get('kind') == 'paused']) >= 2
    # requirements must NOT be re-run after the pause
    assert len(phase_entries(store, jid, 'requirements analyzed')) == 1
    assert len(phase_entries(store, jid, 'design produced')) == 1


# ---------------- 4. 429 during generation ----------------

def test_scenario_4_rate_limit_during_file_generation(monkeypatch, tmp_path):
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [transport_error(429), CALC_FILES, APP_FILES],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    assert len([e for e in store.events(jid, limit=200) if e.get('kind') == 'paused']) >= 1
    # no stage was restarted: requirements and architecture ran once
    assert len(phase_entries(store, jid, 'requirements analyzed')) == 1
    assert len(phase_entries(store, jid, 'design produced')) == 1
    # every task was generated exactly once (the failed attempt retried the
    # same task, tasks already DONE were never regenerated)
    assert generation_tasks_called().count('t_calc') == 2  # 1 fail + 1 success
    assert generation_tasks_called().count('t_app') == 1


# ---------------- 5. 524 mid-run ----------------

def test_scenario_5_gateway_524_mid_run_resumes_without_rework(monkeypatch, tmp_path):
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, transport_error(524), APP_FILES],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    called = generation_tasks_called()
    # t_calc completed BEFORE the 524 — it must not be generated again
    assert called.count('t_calc') == 1
    assert called.count('t_app') == 2  # failed attempt + retry after resume
    assert len([e for e in store.events(jid, limit=200) if e.get('kind') == 'paused']) >= 1


# ---------------- 6. backend restart ----------------

def test_scenario_6_backend_restart_resumes_without_losing_files(monkeypatch, tmp_path):
    monkeypatch.setenv('VISION_BACKEND_TOKEN', 'x' * 40)
    MockLLM.scripts = {'architect': [REQ, DESIGN, BOARD_2],
                       'reviewer': [REVIEW_PASS],
                       'developer': [CALC_FILES, transport_error(524), APP_FILES]}
    MockLLM.calls = []
    MockLLM.log = []
    store = backend.Store(tmp_path)
    payload = {'goal': 'build a small calculator app', 'allow_external_model': True,
               'allow_trusted_execution': True, 'build_kind': 'web_static',
               'memory_root': str(tmp_path / 'mem')}
    jid, _ = store.submit(payload, kind='autonomous_run')
    worker = backend.Worker(store, gateway_factory=lambda **kw: MockLLM())
    worker.start()
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        job = store.get(jid)
        if job['state'] == 'paused':
            break
        assert job['state'] not in TERMINAL, (job['state'], job.get('error'))
        time.sleep(0.02)
    worker.stop()  # <- backend goes down with the job paused mid-task
    assert store.get(jid)['state'] == 'paused'
    called_before = generation_tasks_called()
    assert 't_calc' in called_before            # first task already generated
    store.close()                               # the old process releases its lock

    # a fresh backend process over the same data directory
    store2 = backend.Store(tmp_path)
    unpause(store2, jid)
    worker2 = new_worker(store2)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        job = store2.get(jid)
        if job['state'] in TERMINAL:
            break
        time.sleep(0.02)
    worker2.stop()
    job = store2.get(jid)
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    called = generation_tasks_called()
    # files generated before the restart were NOT lost and NOT regenerated
    assert called.count('t_calc') == 1
    assert called.count('t_app') == 2


# ---------------- 7. test failure + auto repair ----------------

BROKEN_CALC = files_resp(('calc.py', 'def add(a, b):\n    return a - b\n'),
                         ('test_calc.py', TEST_CALC_PY))

def test_scenario_7_test_failure_triggers_auto_repair(monkeypatch, tmp_path):
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [BROKEN_CALC, APP_FILES, CALC_FILES],  # gen -> (repair) -> fix
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    result = job['result']
    assert result['ok'] is True
    verdict = result['verdict']
    assert verdict['tests']['failed'] == 0
    assert verdict['tests']['passed'] >= 2          # tests really ran and passed
    repair_calls = [r for r, u in MockLLM.log if r.startswith('developer')
                    and 'fail' in u.lower()]
    assert repair_calls or MockLLM.calls.count('developer') >= 3


# ---------------- 8. build error ----------------

def test_scenario_8_build_error_reports_honest_status(monkeypatch, tmp_path):
    import builders

    def boom(kind, files, name='app'):
        raise builders.BuildError('toolchain exploded')

    monkeypatch.setattr(builders, 'build_bundle', boom)
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, APP_FILES],
    })
    # the job processed to the end, but the PROJECT was not built successfully
    assert job['state'] == 'done_with_errors', (job['state'], job.get('error'))
    result = job['result']
    assert result['ok'] is False
    assert result['verdict']['build'] == 'failed'
    assert result['verdict']['mandatory_failures']
    assert result.get('failed_reason') or result['verdict']['limitations']
    # notifications/statuses follow the real result — never plain 'completed'
    events = [e.get('kind') for e in store.events(jid, limit=50)]
    assert 'done_with_errors' in events


# ---------------- 9. missing tests are not success ----------------

def test_scenario_9_missing_tests_are_not_success(monkeypatch, tmp_path):
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_1_NOTEST],
        'reviewer': [REVIEW_PASS],
        'developer': [files_resp(('calc.py', CALC_PY))],   # never returns tests
        # the real Level-3 diagnostics wave also tries to repair — and must
        # NOT be able to declare tests passed without tests existing
        'debugger': [files_resp(('calc.py', CALC_PY))],
    })
    assert job['state'] == 'done_with_errors', (job['state'], job.get('error'))
    result = job['result']
    assert result['ok'] is False
    test_outcomes = [o for outs in (result.get('verify') or {}).values()
                     for o in outs if str(o.get('spec', '')).startswith('tests')]
    assert test_outcomes, result.get('verify')
    # absence of tests must be classified as NOT RUN, never as passed
    assert all(o.get('status') != 'passed' for o in test_outcomes)
    assert any(o.get('status') == 'not_run' and o.get('ok') is False
               for o in test_outcomes)


# ---------------- 10. engine cannot run -> limitation ----------------

def test_scenario_10_unavailable_engine_reports_limitation(monkeypatch, tmp_path):
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_GODOT],
        'reviewer': [REVIEW_PASS],
        'developer': [files_resp(('main.gd', 'extends Node2D\n'))],
    }, build_kind='godot_pc')
    assert job['state'] == 'done_with_errors', (job['state'], job.get('error'))
    result = job['result']
    assert result['ok'] is False
    engine = result['engine_checks']
    assert engine and engine.get('ran') is False       # honest refusal
    verdict = result['verdict']
    assert verdict['engine'] in ('limited', 'failed')
    text = ' '.join(verdict['limitations']) + ' ' + str(engine.get('refusal'))
    assert 'odot' in text or 'engine' in text.lower() or 'движок' in text
    assert verdict['mandatory_failures']


# ---------------- 11. cancellation ----------------

def test_scenario_11_cancellation_stops_promptly(monkeypatch, tmp_path):
    monkeypatch.setenv('VISION_BACKEND_TOKEN', 'x' * 40)
    MockLLM.calls = []
    MockLLM.log = []
    store = backend.Store(tmp_path)
    payload = {'goal': 'build a small calculator app', 'allow_external_model': True,
               'allow_trusted_execution': True, 'build_kind': 'web_static',
               'memory_root': str(tmp_path / 'mem')}
    jid, _ = store.submit(payload, kind='autonomous_run')

    class Cancelling(MockLLM):
        def complete(self, role, system, user):
            if '"current_task": "t_app"' in user:
                store.cancel(jid)          # user presses stop during the run
            return super().complete(role, system, user)

    MockLLM.scripts = {'architect': [REQ, DESIGN, BOARD_2],
                       'reviewer': [REVIEW_PASS],
                       'developer': [CALC_FILES, APP_FILES]}
    worker = backend.Worker(store, gateway_factory=lambda **kw: Cancelling())
    worker.start()
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        job = store.get(jid)
        if job['state'] in TERMINAL:
            break
        time.sleep(0.02)
    worker.stop()
    job = store.get(jid)
    assert job['state'] == 'cancelled', (job['state'], job.get('error'))
    events = [e.get('kind') for e in store.events(jid, limit=50)]
    assert 'cancel_requested' in events or 'cancelled' in events


# ---------------- 12. pause + resume ----------------

def test_scenario_12_pause_then_resume_completes(monkeypatch, tmp_path):
    monkeypatch.setenv('VISION_BACKEND_TOKEN', 'x' * 40)
    MockLLM.scripts = {'architect': [REQ, DESIGN, BOARD_2],
                       'reviewer': [REVIEW_PASS],
                       'developer': [CALC_FILES, transport_error(429), APP_FILES]}
    MockLLM.calls = []
    MockLLM.log = []
    store = backend.Store(tmp_path)
    payload = {'goal': 'build a small calculator app', 'allow_external_model': True,
               'allow_trusted_execution': True, 'build_kind': 'web_static',
               'memory_root': str(tmp_path / 'mem')}
    jid, _ = store.submit(payload, kind='autonomous_run')
    worker = backend.Worker(store, gateway_factory=lambda **kw: MockLLM())
    worker.start()
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        job = store.get(jid)
        if job['state'] == 'paused':
            break
        assert job['state'] not in TERMINAL, (job['state'], job.get('error'))
        time.sleep(0.02)
    job = store.get(jid)
    assert job['state'] == 'paused'
    assert job.get('error') and '429' in str(job['error'])   # honest reason

    unpause(store, jid)                       # user/system resumes the job
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        job = store.get(jid)
        if job['state'] in TERMINAL:
            break
        time.sleep(0.02)
    worker.stop()
    job = store.get(jid)
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    events = [e.get('kind') for e in store.events(jid, limit=100)]
    assert 'paused' in events and 'resumed' in events


# ---------------- exhausted retries -> honest FAILED ----------------

def test_scenario_2b_exhausted_retries_end_failed_with_reason(monkeypatch, tmp_path):
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2, transport_error(429)],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, transport_error(429)],
    }, rounds=6)
    assert job['state'] == 'failed', (job['state'], job.get('error'))
    assert '429' in str(job.get('error')) or 'unavailable' in str(job.get('error')).lower()
    events = [e.get('kind') for e in store.events(jid, limit=100)]
    assert 'paused' in events            # retries happened through pause
