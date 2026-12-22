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
import re
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'tests-backend'))

import vision_backend as backend  # noqa: E402
import agent_workflow as aw  # noqa: E402
import background_jobs as bjobs  # noqa: E402
import planning as planning_mod  # noqa: E402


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


def timeout_error():
    """The EXACT string a live model timeout produces (job 234366f0:
    'design failed: Model unavailable: TimeoutError')."""
    return aw.WorkflowError('Model unavailable: TimeoutError')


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
    # one model call per _validated attempt (pause-flow tests must see every
    # transient) and no real backoff sleeps in tests
    monkeypatch.setattr(planning_mod, 'MODEL_RETRY_ATTEMPTS', 1)
    monkeypatch.setattr(planning_mod, 'transient_sleep', lambda s: None)
    import intelligence as intel_mod
    monkeypatch.setattr(intel_mod, 'MODEL_RETRY_ATTEMPTS', 1)
    monkeypatch.setattr(intel_mod, 'transient_sleep', lambda s: None)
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
        while time.monotonic() < deadline:
            job = store.get(jid)
            if job['state'] in TERMINAL:
                return store, jid, job
            if job['state'] == 'paused':
                # count ENGINE pause events, not state polls: attempts can be
                # faster than the poll window and would be missed otherwise
                pauses = len([e for e in store.events(jid, limit=2000)
                              if e.get('kind') == 'paused'])
                if pauses > rounds:
                    return store, jid, job
                unpause(store, jid)   # idempotent: simulate the retry delay passing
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
    # Quality Gate: every mandatory gate green, launch really verified
    assert verdict['launch'] == 'passed'
    assert result['quality_gate']['completed_allowed'] is True
    assert all(g['status'] in ('passed', 'not_required')
               for g in result['quality_gate']['stages'])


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
    monkeypatch.setattr(planning_mod, 'MODEL_RETRY_ATTEMPTS', 1)   # see every 524
    monkeypatch.setattr(planning_mod, 'transient_sleep', lambda s: None)
    import intelligence as intel_mod
    monkeypatch.setattr(intel_mod, 'MODEL_RETRY_ATTEMPTS', 1)
    monkeypatch.setattr(intel_mod, 'transient_sleep', lambda s: None)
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
    assert result['failure_category'] == 'build_failed'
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
    assert verdict['launch'] == 'limited'      # engine projects: engine verdict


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
    monkeypatch.setattr(planning_mod, 'MODEL_RETRY_ATTEMPTS', 1)   # see every 429
    monkeypatch.setattr(planning_mod, 'transient_sleep', lambda s: None)
    import intelligence as intel_mod
    monkeypatch.setattr(intel_mod, 'MODEL_RETRY_ATTEMPTS', 1)
    monkeypatch.setattr(intel_mod, 'transient_sleep', lambda s: None)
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
    """После ИСЧЕРПАНИЯ бюджета повторов — честный failed с причиной
    (в пределах бюджета длительный 429 держит задачу в paused — см. S19)."""
    monkeypatch.setattr(bjobs, 'MAX_JOB_ATTEMPTS', 3)   # exhaust within the test
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2, transport_error(429)],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, transport_error(429)],
    }, rounds=6)
    assert job['state'] == 'failed', (job['state'], job.get('error'))
    err = str(job.get('error'))
    assert '429' in err or 'unavailable' in err.lower() or 'недоступен' in err
    assert 'повторные попытки остановлены' in err      # honest, explicit reason
    events = [e.get('kind') for e in store.events(jid, limit=100)]
    assert 'paused' in events            # retries happened through pause first


BAD_SYNTAX_PAIR = ('calc.py', 'def add(a b)\n    return a + b\n')
FIXED_CALC_FILES = files_resp(
    ('calc.py', CALC_PY), ('test_calc.py', TEST_CALC_PY))


def real_executor_factory(project_dir, extra_env=None):
    from restricted_executor import RestrictedExecutor
    return RestrictedExecutor(project_dir, cpu_seconds=30, wall_seconds=60,
                              memory_mb=192, network='none')


def test_scenario_13_generation_error_triggers_auto_fix(monkeypatch, tmp_path):
    """Сценарий 13: ошибка генерации кода (синтаксис) → компонентные проверки
    → модуль исправления → повторные проверки → проект успешен."""
    store, jid, job = run_job(monkeypatch, tmp_path, scripts={
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [files_resp(BAD_SYNTAX_PAIR, ('test_calc.py', TEST_CALC_PY)),
                      APP_FILES,
                      FIXED_CALC_FILES],          # repair wave
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    result = job['result']
    assert result['ok'] is True
    # the syntax problem was caught by component checks and repaired
    history = result['repair_history']
    assert history and history[0]['task'] == 't_calc'
    assert any(str(s).startswith('syntax:') for s in history[0]['failed_before'])
    assert history[0]['failed_after'] == []
    # repaired code really works
    assert result['verdict']['tests']['passed'] >= 2
    component_gates = [g for g in result['quality_gate']['stages']
                       if g['stage'] == 'component_checks']
    assert component_gates and component_gates[0]['status'] == 'passed'


def test_scenario_14_failed_repair_ends_honestly(monkeypatch, tmp_path):
    """Сценарий 14: неудачное автоисправление — попытки ограничены,
    итог честный (не успех), история попыток сохранена, категория ясна."""
    broken = files_resp(BAD_SYNTAX_PAIR, ('test_calc.py', TEST_CALC_PY))
    hypotheses = {'hypotheses': [
        {'hypothesis': 'syntax error in calc.py', 'suspected_files': ['calc.py'],
         'confidence': 0.9}]}
    store, jid, job = run_job(monkeypatch, tmp_path, scripts={
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [broken],                     # always the same broken code
        'debugger': [hypotheses, broken],          # diagnostics wave: no fix helps
    })
    assert job['state'] == 'done_with_errors', job['state']
    result = job['result']
    assert result['ok'] is False
    history = result['repair_history']
    # bounded attempts, all logged; the no-progress guard may stop after the
    # first proven identical repair (task: prevent endless repair loops)
    assert len(history) >= 1
    assert all('attempt' in h for h in history)
    assert any(h['task'] == 't_calc' for h in history)
    assert result['failure_category'] in ('verification_failed',
                                          'tests_missing',
                                          'generation_or_planning_failed')
    assert result['verdict']['mandatory_failures']
    assert result['verdict']['launch'] in ('not_run', 'failed', 'not_required')


def test_scenario_15_checkpoint_recovery_without_rework(tmp_path, monkeypatch):
    """Сценарий 15: восстановление из checkpoint после обрыва (524):
    вторая попытка продолжает с последнего этапа, успешные задачи
    не генерируются заново."""
    import pytest
    import autonomous as auton_mod
    monkeypatch.setenv('VISION_BACKEND_TOKEN', 'x' * 40)
    monkeypatch.setattr(planning_mod, 'MODEL_RETRY_ATTEMPTS', 1)
    monkeypatch.setattr(planning_mod, 'transient_sleep', lambda s: None)
    import intelligence as intel_mod
    monkeypatch.setattr(intel_mod, 'MODEL_RETRY_ATTEMPTS', 1)
    monkeypatch.setattr(intel_mod, 'transient_sleep', lambda s: None)
    MockLLM.scripts = {'architect': [REQ, DESIGN, BOARD_2], 'reviewer': [REVIEW_PASS],
                       'developer': [CALC_FILES, transport_error(524)]}
    MockLLM.calls = []
    MockLLM.log = []
    work = tmp_path / 'work'
    options = {'goal': 'build a small calculator app', 'allow_external_model': True,
               'allow_trusted_execution': True, 'build_kind': 'web_static',
               'memory_root': str(tmp_path / 'mem')}
    with pytest.raises(Exception) as excinfo:
        auton_mod.run_autonomous('build a small calculator app', options,
                                 MockLLM(), work,
                                 executor_factory=real_executor_factory)
    assert '524' in str(excinfo.value)
    # checkpoint survives the crash
    assert (work / 'cycle-checkpoint.json').exists()
    assert (work / 'plan' / 'plan-run-checkpoint.json').exists()
    assert 't_calc' in generation_tasks_called()
    # resume with the same work dir: only the unfinished task is generated
    MockLLM.scripts['developer'] = [APP_FILES]
    result = auton_mod.run_autonomous('build a small calculator app', options,
                                      MockLLM(), work,
                                      executor_factory=real_executor_factory)
    assert result['ok'] is True
    called = generation_tasks_called()
    assert called.count('t_calc') == 1      # done work was NOT regenerated
    assert called.count('t_app') >= 1       # the unfinished task continued
    assert {f['path'] for f in result['files']} == {
        'calc.py', 'test_calc.py', 'app.py', 'test_app.py'}
    # after a successful run the checkpoint is gone (self-cleanup)
    assert not (work / 'plan' / 'plan-run-checkpoint.json').exists()


def test_scenario_16_successful_final_check_completes(tmp_path, monkeypatch):
    """Сценарий 16: успешная финальная проверка — сборка, тесты, целостность
    и реальный запуск подтверждены; completed разрешён только при этом."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, APP_FILES],
    })
    assert job['state'] == 'done'
    result = job['result']
    assert result['ok'] is True
    assert result['failure_category'] is None
    gate = result['quality_gate']
    assert gate['completed_allowed'] is True
    by_stage = {g['stage']: g['status'] for g in gate['stages']}
    assert by_stage['tasks'] == 'passed'
    assert by_stage['component_checks'] == 'passed'
    assert by_stage['tests'] == 'passed'
    assert by_stage['integrity'] == 'passed'
    assert by_stage['build'] == 'passed'
    assert by_stage['launch'] == 'passed'
    phases = [ (e.get('data') or {}).get('phase') for e in store.events(jid, limit=200)
               if e.get('kind') == 'phase' ]
    assert 'launch' in phases
    assert result['repair_history'] == []


# ---------------- recovery-system scenarios (429 sequences) ----------------

def test_scenario_17_several_429s_then_full_recovery(monkeypatch, tmp_path):
    """Сценарий 17: несколько HTTP 429 подряд на разных этапах
    (требования и генерация) с последующим успешным восстановлением:
    каждая пауза отрабатывает, успешная работа не перегенерируется."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [transport_error(429), REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, transport_error(429), APP_FILES],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    result = job['result']
    assert result['ok'] is True
    events = store.events(jid, limit=2000)
    pauses = [e for e in events if e.get('kind') == 'paused']
    assert len(pauses) >= 2                       # both 429s became pauses
    assert all('Rate limited' in str((e.get('data') or {}).get('reason', ''))
               for e in pauses)
    resumes = [e for e in events if e.get('kind') == 'resumed']
    assert len(resumes) >= 2                      # automatic resume each time
    # done work survived both pauses: t_calc generated exactly once
    assert generation_tasks_called().count('t_calc') == 1
    phases = [(e.get('data') or {}).get('phase') for e in events if e.get('kind') == 'phase']
    assert 'checkpoint-restored' in phases     # plan resumed, not re-planned
    assert {f['path'] for f in result['files']} == {
        'calc.py', 'test_calc.py', 'app.py', 'test_app.py'}
    assert result['quality_gate']['completed_allowed'] is True


def test_scenario_18_429s_beyond_old_limit_still_recover(monkeypatch, tmp_path):
    """Сценарий 18 (регрессия 6c99029d): 429 после исчерпания СТАРОГО лимита
    (3 запуска) не должен убивать задачу — паузы продолжаются, задача
    завершается успехом, когда провайдер оживает."""
    errs = [transport_error(429) for _ in range(4)]
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES] + errs + [APP_FILES],
    }, rounds=12)
    assert job['state'] == 'done', (job['state'], job.get('error'))
    result = job['result']
    assert result['ok'] is True
    events = store.events(jid, limit=2000)
    pauses = [e for e in events if e.get('kind') == 'paused']
    assert len(pauses) >= 4        # old code FAILED on pause #3
    assert generation_tasks_called().count('t_calc') == 1
    assert {f['path'] for f in result['files']} == {
        'calc.py', 'test_calc.py', 'app.py', 'test_app.py'}


def test_scenario_19_long_outage_stays_paused_not_failed(monkeypatch, tmp_path):
    """Сценарий 18 ТЗ: длительная недоступность провайдера держит задачу
    в paused (с растущей паузой), а НЕ завершает её преждевременным failed."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, transport_error(429)],   # 429 forever
    }, rounds=3)
    assert job['state'] == 'paused'          # returned between pause cycles
    assert 'Rate limited' in str(job.get('error'))
    events = store.events(jid, limit=2000)
    pauses = [e for e in events if e.get('kind') == 'paused']
    assert len(pauses) >= 3
    delays = [(e.get('data') or {}).get('retry_after_seconds') or 0 for e in pauses]
    assert delays == sorted(delays)           # backoff grows (monotone)
    assert job.get('error') and 'повторные' not in str(job.get('error'))  # not terminal


def test_scenario_19b_budget_exhausted_is_honest_failure(monkeypatch, tmp_path):
    """Контроль расходов: жёсткий бюджет попыток существует, но исчерпание —
    это честная финальная ошибка с причиной, а не тихий сбой."""
    monkeypatch.setattr(bjobs, 'MAX_JOB_ATTEMPTS', 3)
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, transport_error(429)],   # 429 forever
    }, rounds=12)
    assert job['state'] == 'failed'
    assert 'повторные попытки остановлены' in str(job.get('error'))
    events = store.events(jid, limit=2000)
    assert len([e for e in events if e.get('kind') == 'paused']) == 2  # bounded


def test_scenario_20_resume_keeps_plan_and_done_work(monkeypatch, tmp_path):
    """Сценарий 19 ТЗ (регрессия 6c99029d): resume НЕ сбрасывает выполненные
    задачи и НЕ создаёт дублирующий/расходящийся план, даже когда
    memory-resume-контекст (изменчивый) входит в goal между запусками."""
    import autonomous as auton_mod
    monkeypatch.setenv('VISION_BACKEND_TOKEN', 'x' * 40)
    monkeypatch.setattr(planning_mod, 'MODEL_RETRY_ATTEMPTS', 1)
    monkeypatch.setattr(planning_mod, 'transient_sleep', lambda s: None)
    import intelligence as intel_mod
    monkeypatch.setattr(intel_mod, 'MODEL_RETRY_ATTEMPTS', 1)
    monkeypatch.setattr(intel_mod, 'transient_sleep', lambda s: None)
    # the real ProjectMemory resume text CHANGES between runs (timestamps,
    # new run entries) — exactly what invalidated checkpoints before the fix
    monkeypatch.setattr(
        auton_mod.project_memory.ProjectMemory, 'resume_context',
        lambda self, pid, limit=60: 'Previous work: run at %r (volatile).' % time.time())
    MockLLM.scripts = {'architect': [REQ, DESIGN, BOARD_2], 'reviewer': [REVIEW_PASS],
                       'developer': [CALC_FILES, transport_error(429), APP_FILES]}
    MockLLM.calls = []
    MockLLM.log = []
    work = tmp_path / 'work'
    options = {'goal': 'build a small calculator app', 'allow_external_model': True,
               'allow_trusted_execution': True, 'build_kind': 'web_static',
               'project_id': 'p_volatile', 'memory_root': str(tmp_path / 'mem')}
    with pytest.raises(Exception) as excinfo:
        auton_mod.run_autonomous('build a small calculator app', options,
                                 MockLLM(), work,
                                 executor_factory=real_executor_factory)
    assert '429' in str(excinfo.value)
    assert (work / 'plan' / 'plan-run-checkpoint.json').exists()
    run2_events = []
    result = auton_mod.run_autonomous('build a small calculator app', options,
                                      MockLLM(), work,
                                      executor_factory=real_executor_factory,
                                      event_sink=run2_events.append)
    assert result['ok'] is True
    # NO re-planning on resume: the stable checkpoint key matched despite the
    # volatile resume context appended to the model-facing goal
    assert not [e for e in run2_events if e.get('phase') == 'plan']
    assert [e for e in run2_events if e.get('phase') == 'checkpoint-restored']
    # done work not regenerated, no duplicated tasks
    assert generation_tasks_called().count('t_calc') == 1
    assert {t['id'] for t in result['board']['tasks']} == {'t_calc', 't_app'}
    assert len(result['board']['tasks']) == 2
    assert {f['path'] for f in result['files']} == {
        'calc.py', 'test_calc.py', 'app.py', 'test_app.py'}


def test_scenario_21_failure_keeps_journal_files_and_causes(monkeypatch, tmp_path):
    """Улики не теряются: финальная ошибка сохраняет журнал, файлы и
    ПРИЧИНЫ провалов (verify с деталями), а не пустой снимок."""
    broken = files_resp(BAD_SYNTAX_PAIR, ('test_calc.py', TEST_CALC_PY))
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [broken],
        'debugger': [RuntimeError('debugger crash')],   # non-transient crash
    })
    assert job['state'] == 'failed'
    result = job['result']
    assert result.get('journal'), 'journal must survive the failure'
    assert result.get('files'), 'generated files must survive the failure'
    assert result.get('verify'), 'verify log with failure causes must survive'
    failed_outcomes = [o for outs in result['verify'].values()
                       for o in outs if not o.get('ok')]
    assert failed_outcomes, 'the real causes of the failure must stay visible'
    assert any(str(o.get('detail', '')) for o in failed_outcomes)
    assert result.get('failed_phase')


def test_in_process_retry_absorbs_short_429_storm(monkeypatch, tmp_path):
    """In-process retry/backoff реально поглощает короткие штормы 429
    (до фикса перехватывался не тот класс исключений и ретраев не было)."""
    import planning as planning_mod
    monkeypatch.setattr(planning_mod, 'transient_sleep', lambda s: None)
    import intelligence as intel_mod
    monkeypatch.setattr(intel_mod, 'MODEL_RETRY_ATTEMPTS', 1)
    monkeypatch.setattr(intel_mod, 'transient_sleep', lambda s: None)
    monkeypatch.setenv('VISION_BACKEND_TOKEN', 'x' * 40)
    MockLLM.scripts = {'architect': [REQ, DESIGN, BOARD_2], 'reviewer': [REVIEW_PASS],
                       'developer': [CALC_FILES, transport_error(429),
                                     transport_error(429), APP_FILES]}
    MockLLM.calls = []
    MockLLM.log = []
    runner = planning_mod.PlanExecutor(
        MockLLM(), tmp_path / 'plan',
        executor_factory=real_executor_factory)
    state = runner.run('build a small calculator app')
    assert state['all_done'] is True          # the storm was absorbed, no pause
    assert generation_tasks_called().count('t_calc') == 1
    assert {f['path'] for f in state['files']} == {
        'calc.py', 'test_calc.py', 'app.py', 'test_app.py'}


BOARD_SPLIT_TESTS = {'summary': 'lib + tests', 'steps': ['lib', 'tests'],
                     'files': ['shapes.py', 'report.py', 'test_shapes.py'],
                     'tasks': [
                         {'id': 't_lib', 'title': 'library modules', 'deps': [],
                          'files': ['shapes.py', 'report.py'],
                          'verify': ['file:shapes.py', 'file:report.py'],
                          'status': 'pending'},
                         {'id': 't_tests', 'title': 'tests', 'deps': ['t_lib'],
                          'files': ['test_shapes.py'],
                          'verify': ['tests'],
                          'status': 'pending'}]}

SHAPES_PY = ('import math\n\n\ndef rect_area(w, h):\n    return w * h\n\n\n'
             'def circle_area(r):\n    return math.pi * r * r\n')
REPORT_BAD = ('from myproject.shapes import rect_area, circle_area\n\n\n'  # invented pkg
              'def summary(w, h):\n'
              '    return "rect=%s" % rect_area(w, h)\n\n\n'
              "if __name__ == '__main__':\n"
              '    print(summary(2, 3))\n')
REPORT_OK = ('from shapes import rect_area, circle_area\n\n\n'
             'def summary(w, h):\n'
             '    return "rect=%s" % rect_area(w, h)\n\n\n'
             "if __name__ == '__main__':\n"
             '    print(summary(2, 3))\n')
TEST_SHAPES = ('import unittest\nimport shapes\nimport report\n\n'
               'class T(unittest.TestCase):\n'
               '    def test_area(self):\n'
               '        self.assertEqual(shapes.rect_area(2, 3), 6)\n'
               '    def test_report(self):\n'
               '        self.assertIn("6", report.summary(2, 3))\n')


def test_scenario_22_repair_fixes_dependency_file_of_other_task(monkeypatch, tmp_path):
    """Регрессия живого провала (79af0291/226edfc7): тесты одной задачи падают
    из-за файла, созданного ДРУГОЙ задачей (выдуманный импорт-пакет в report.py).
    Модуль исправления должен иметь право чинить любой файл проекта, а не только
    файлы своей задачи."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_SPLIT_TESTS],
        'reviewer': [REVIEW_PASS],
        'developer': [files_resp(('shapes.py', SHAPES_PY), ('report.py', REPORT_BAD)),
                      files_resp(('test_shapes.py', TEST_SHAPES)),
                      files_resp(('report.py', REPORT_OK))],   # repair wave
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    result = job['result']
    assert result['ok'] is True
    history = result['repair_history']
    assert history and history[0]['task'] == 't_tests'
    assert 'report.py' in history[0]['files']        # dependency file repaired
    assert history[0]['failed_after'] == []
    assert result['verdict']['tests']['passed'] >= 1
    assert result['final_tests'] and result['final_tests'][0]['ok'] is True


REVIEW_REVISE = {'verdict': 'revise', 'issues': ['add a settings component'],
                 'checks': ['components cover the goal']}


def pause_count(store, jid):
    return len([e for e in store.events(jid, limit=2000) if e.get('kind') == 'paused'])


def test_s23_timeout_after_design_produced_reuses_design(monkeypatch, tmp_path):
    """S23 (п.8): timeout AFTER 'design produced' (review call). The job pauses
    with the design checkpointed; the resume reuses that design (NOT rebuilt)
    and completes."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [timeout_error(), REVIEW_PASS],
        'developer': [CALC_FILES, APP_FILES],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    assert pause_count(store, jid) >= 1
    assert len(phase_entries(store, jid, 'design produced')) == 1, \
        'the confirmed design must NOT be recreated on resume'
    assert phase_entries(store, jid, 'восстановлен'), \
        'resume must restore the design from the checkpoint'
    assert len(phase_entries(store, jid, 'requirements analyzed')) == 1


def test_s24_timeout_after_revise_resumes_at_refine(monkeypatch, tmp_path):
    """S24 (п.8): refine_design times out. The resume continues at the refine
    step (design + review restored from checkpoints), never restarting
    requirements/design."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, timeout_error(), DESIGN, BOARD_2],
        'reviewer': [REVIEW_REVISE, REVIEW_PASS],
        'developer': [CALC_FILES, APP_FILES],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    assert len(phase_entries(store, jid, 'design produced')) == 1
    assert len(phase_entries(store, jid, 'design refined after review')) == 1, \
        'exactly one refine survives the pause'
    assert phase_entries(store, jid, 'review restored from checkpoint')
    assert phase_entries(store, jid, 'восстановлен')


def test_s25_recovery_after_multiple_design_timeouts(monkeypatch, tmp_path):
    """S25 (п.8): SUCCESSFUL recovery after several transient failures on the
    design stage (review timeout, then refine timeout) — progress is never
    discarded and the run completes."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, timeout_error(), DESIGN, BOARD_2],
        'reviewer': [timeout_error(), REVIEW_REVISE, REVIEW_PASS],
        'developer': [CALC_FILES, APP_FILES],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    assert pause_count(store, jid) >= 2
    assert len(phase_entries(store, jid, 'design produced')) == 1
    assert len(phase_entries(store, jid, 'design refined after review')) == 1


def test_s26_repeated_provider_outage_stays_paused(monkeypatch, tmp_path):
    """S26 (п.8): repeated provider refusals (persistent timeout) leave the job
    PAUSED — not failed, not silently errored — with the design preserved and
    NOT recreated across resumes (п.5/п.7)."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [timeout_error()],
        'developer': [CALC_FILES, APP_FILES],
    }, rounds=3)
    assert job['state'] == 'paused', (job['state'], job.get('error'))
    assert pause_count(store, jid) >= 2
    assert len(phase_entries(store, jid, 'design produced')) == 1, \
        'the design is checkpointed once and reused across resumes'
    assert len(phase_entries(store, jid, 'requirements analyzed')) == 1


def test_intelligence_retry_absorbs_timeouts(monkeypatch):
    """п.3: bounded in-process retry with backoff absorbs transient timeouts and
    succeeds; persistent trouble re-raises after MODEL_RETRY_ATTEMPTS tries."""
    import intelligence as intel_mod
    monkeypatch.setattr(intel_mod, 'transient_sleep', lambda seconds: None)

    class Stub:
        def __init__(self, fail_times):
            self.calls, self.fail_times = 0, fail_times

        def complete(self, role, system, user):
            self.calls += 1
            if self.calls <= self.fail_times:
                raise timeout_error()
            return json.dumps({'functional': ['x'], 'non_functional': [],
                               'constraints': [], 'risks': [],
                               'assumptions': []}), 'stub'

    gw = Stub(2)
    data = intel_mod.analyze_requirements('goal', gw)
    assert gw.calls == 3 and data['functional']
    dead = Stub(99)
    with pytest.raises(aw.WorkflowError):
        intel_mod.analyze_requirements('goal', dead)
    assert dead.calls == 3


def test_timeout_errors_are_transient_everywhere():
    """The exact live error string must be classified as TEMPORARY by every
    pause/retry classifier (п.1/п.7)."""
    err = timeout_error()
    assert aw.is_transient_error(err)
    assert planning_mod._is_transient_model_error(err)
    import autonomous as auton_mod
    assert auton_mod._is_transient_error(err)
    assert bjobs.is_rate_limit_error(err)
    assert aw.is_transient_error(aw.WorkflowError('connection reset by peer'))
    assert not aw.is_transient_error(aw.WorkflowError('Invalid design shape'))


def test_design_roles_get_long_call_timeout():
    """п.2: design-stage roles (architect/reviewer) get the generous 2x timeout
    (live design/review/refine calls run 90-310s — the old 120s starved them)."""
    gw = aw.FreeModelGateway()
    assert gw._call_timeout('architect') == gw.timeout * 2
    assert gw._call_timeout('reviewer') == gw.timeout * 2
    assert gw._call_timeout('developer') == gw.timeout * 2


def test_s27_directory_path_in_board_gets_corrective_retry(monkeypatch, tmp_path):
    """S27: the planner emits a directory-like file path ('src/'); the board
    validator rejects it and the corrective retry feeds the message back —
    the regenerated board completes the project (live job a000e7cf class)."""
    board_bad = {'kind': 'plan_board', 'tasks': [
        {'id': 't_calc', 'title': 'calculator core', 'deps': [],
         'files': ['src/'], 'verify': []},
        {'id': 't_app', 'title': 'app entry', 'deps': ['t_calc'],
         'files': ['app.py', 'test_app.py'], 'verify': []}]}
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, board_bad, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, APP_FILES],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    assert generation_tasks_called().count('t_calc') == 1


# ---- PHASE 2: manifest <-> verify consistency (live job 1ccde8a8) ----

BOARD_CROSS = {'summary': 'calc app', 'steps': ['calc module', 'app entry'],
               'files': ['calc.py', 'app.py', 'test_calc.py', 'test_app.py'],
               'tasks': [
                   {'id': 't_calc', 'title': 'calc module', 'deps': [],
                    'files': ['calc.py'],
                    'verify': ['file:test_calc.py'],        # чужой файл (живой баг)
                    'status': 'pending'},
                   {'id': 't_app', 'title': 'app entry', 'deps': ['t_calc'],
                    'files': ['app.py', 'test_calc.py', 'test_app.py'],
                    'verify': ['tests'], 'status': 'pending'}]}


def test_s28_cross_task_verify_spec_gets_corrective_retry(monkeypatch, tmp_path):
    """S28 (регрессия 1ccde8a8): verify-спека t1 требует файл задачи t2 —
    normalize_board отвергает план с подсказкой, corrective retry возвращает
    корректный план, проект завершается."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_CROSS, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, APP_FILES],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    assert any('NOT in this task' in user and 't_app' in user
               for role, user in MockLLM.log if role.startswith('architect')), \
        'the corrective message must reach the architect'
    assert generation_tasks_called().count('t_calc') == 1


CORE = files_resp(('core.py', 'def add(a, b):\n    return a + b\n'),
                  ('test_core.py', 'import unittest\nfrom core import add\n\n'
                                   'class T(unittest.TestCase):\n'
                                   '    def test_add(self):\n'
                                   '        self.assertEqual(add(1, 2), 3)\n'))
HELPER = files_resp(('helper.py', 'def mul(a, b):\n    return a * b\n'),
                    ('test_helper.py', 'import unittest\nfrom helper import mul\n\n'
                                       'class T(unittest.TestCase):\n'
                                       '    def test_mul(self):\n'
                                       '        self.assertEqual(mul(2, 3), 6)\n'))
APP2 = files_resp(('app.py', 'def main():\n    return "ok"\n'),
                  ('test_app.py', 'import unittest\nfrom app import main\n\n'
                                  'class T(unittest.TestCase):\n'
                                  '    def test_main(self):\n'
                                  '        self.assertEqual(main(), "ok")\n'))

BOARD_GROW_1 = {'summary': 'grow', 'steps': ['core', 'app'], 'files': [],
                'tasks': [
                    {'id': 't1', 'title': 'core', 'deps': [],
                     'files': ['core.py', 'test_core.py'],
                     'verify': ['file:core.py', 'tests'], 'status': 'pending'},
                    {'id': 't2', 'title': 'app', 'deps': ['t1'],
                     'files': ['app.py', 'test_app.py'],
                     'verify': ['file:app.py', 'tests'], 'status': 'pending'}]}
BOARD_GROW_2 = {'summary': 'grow', 'steps': ['core', 'app'], 'files': [],
                'tasks': [
                    {'id': 't1', 'title': 'core + helper', 'deps': [],
                     'files': ['core.py', 'test_core.py', 'helper.py', 'test_helper.py'],
                     'verify': ['file:helper.py', 'tests'], 'status': 'pending'},
                    {'id': 't2', 'title': 'app', 'deps': ['t1'],
                     'files': ['app.py', 'test_app.py'],
                     'verify': ['file:app.py', 'tests'], 'status': 'pending'}]}


def test_s29_replan_regenerates_done_task_with_new_manifest(monkeypatch, tmp_path):
    """S29 (F2): replan расширяет манифест done-задачи — она возвращается в
    работу и догенерирует недостающие файлы, а не остаётся done с дырой."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_GROW_1, BOARD_GROW_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CORE, aw.WorkflowError('batch content rejected'),
                      HELPER, APP2],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    paths = sorted(f['path'] for f in job['result']['files'])
    assert 'helper.py' in paths and 'test_helper.py' in paths
    assert generation_tasks_called().count('t1') == 2, \
        't1 must regenerate its grown manifest after the replan'
    assert any((e.get('data') or {}).get('phase') == 'replan'
               for e in store.events(jid, limit=2000))


def test_s30_429_mid_batch_leaves_no_manifest_drift(monkeypatch, tmp_path):
    """S30 (п.6 аудита): 429 посреди батча генерации -> pause -> resume —
    манифест и файлы остаются консистентными (без дублей и потерь)."""
    X_B1 = files_resp(('x1.py', 'def one():\n    return 1\n'),
                      ('test_x1.py', 'import unittest\nfrom x1 import one\n\n'
                                     'class T(unittest.TestCase):\n'
                                     '    def test_one(self):\n'
                                     '        self.assertEqual(one(), 1)\n'))
    X_B2 = files_resp(('x3.py', 'def three():\n    return 3\n'))
    board3 = {'summary': 'batched', 'steps': ['x', 'app'], 'files': [],
              'tasks': [
                  {'id': 't1', 'title': 'x module', 'deps': [],
                   'files': ['x1.py', 'test_x1.py', 'x3.py'],
                   'verify': ['file:x1.py', 'file:x3.py', 'tests'], 'status': 'pending'},
                  {'id': 't2', 'title': 'app', 'deps': ['t1'],
                   'files': ['app.py', 'test_app.py'],
                   'verify': ['file:app.py', 'tests'], 'status': 'pending'}]}
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, board3],
        'reviewer': [REVIEW_PASS],
        'developer': [X_B1, transport_error(429), X_B1, X_B2, APP2],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    assert job['result']['ok'] is True
    paths = [f['path'] for f in job['result']['files']]
    assert sorted(paths) == ['app.py', 'test_app.py', 'test_x1.py', 'x1.py', 'x3.py']
    assert len(paths) == len(set(paths)), 'no duplicated files after resume'
    events = store.events(jid, limit=2000)
    assert any(e.get('kind') == 'paused' for e in events)
    assert any(e.get('kind') == 'resumed' for e in events)


# ---- FULL TECHNICAL AUDIT: stage/recovery/persistence coverage ----

def _dev_generate_only_calls():
    """[paths] of every generation batch the model was asked for."""
    out = []
    for role, user in MockLLM.log:
        if not role.startswith('developer'):
            continue
        m = re.search(r'"generate_only":\s*\[([^\]]*)\]', user)
        if m:
            out.append(re.findall(r'"([^"]+)"', m.group(1)))
    return out


def test_audit_batch_progress_survives_transient_failure(monkeypatch, tmp_path):
    """P1/вопросы 2+3: 429 посреди батчей задачи — повторный запуск продолжает
    с НЕЗАВЕРШЁННОГО батча, а не создаёт файлы заново (раньше: полный повтор
    задачи каждый раз — 'бесконечное создание структуры файлов')."""
    X_B1 = files_resp(('x1.py', 'def one():\n    return 1\n'),
                      ('test_x1.py', 'import unittest\nfrom x1 import one\n\n'
                                     'class T(unittest.TestCase):\n'
                                     '    def test_one(self):\n'
                                     '        self.assertEqual(one(), 1)\n'))
    X_B2 = files_resp(('x3.py', 'def three():\n    return 3\n'))
    board3 = {'summary': 'batched', 'steps': ['x', 'app'], 'files': [],
              'tasks': [
                  {'id': 't1', 'title': 'x module', 'deps': [],
                   'files': ['x1.py', 'test_x1.py', 'x3.py'],
                   'verify': ['file:x1.py', 'file:x3.py', 'tests'], 'status': 'pending'},
                  {'id': 't2', 'title': 'app', 'deps': ['t1'],
                   'files': ['app.py', 'test_app.py'],
                   'verify': ['file:app.py', 'tests'], 'status': 'pending'}]}
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, board3],
        'reviewer': [REVIEW_PASS],
        'developer': [X_B1, transport_error(429), X_B2, APP2],
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    batches = _dev_generate_only_calls()
    # run1: [x1,test_x1], [x3->429]; run2 (resume): ONLY [x3], then t2 batch
    assert batches[0] == ['x1.py', 'test_x1.py']
    assert batches[2] == ['x3.py'], \
        'resume must continue from the unfinished batch, not regenerate batch 1'
    assert [b for b in batches].count(['x1.py', 'test_x1.py']) == 1
    paths = [f['path'] for f in job['result']['files']]
    assert len(paths) == len(set(paths))


def test_audit_checkpoint_restored_events_carry_detail(monkeypatch, tmp_path):
    """P2/вопрос 1: событие 'checkpoint-restored' (и все phase-события) несут
    человекочитаемый detail — в UI больше нет 'checkpoint-restored: undefined'."""
    X_B1 = files_resp(('x1.py', 'def one():\n    return 1\n'),
                      ('test_x1.py', 'import unittest\nfrom x1 import one\n\n'
                                     'class T(unittest.TestCase):\n'
                                     '    def test_one(self):\n'
                                     '        self.assertEqual(one(), 1)\n'))
    board3 = {'summary': 'b', 'steps': [], 'files': [],
              'tasks': [{'id': 't1', 'title': 'x', 'deps': [],
                         'files': ['x1.py', 'test_x1.py'],
                         'verify': ['tests'], 'status': 'pending'},
                        {'id': 't2', 'title': 'app', 'deps': ['t1'],
                         'files': ['app.py', 'test_app.py'],
                         'verify': ['tests'], 'status': 'pending'}]}
    # t1 completes (checkpoint saved) -> t2 hits 429 -> resume restores t1
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, board3],
        'reviewer': [REVIEW_PASS],
        'developer': [X_B1, transport_error(429), APP2, APP2],
    })
    events = [e for e in store.events(jid, limit=2000) if e.get('kind') == 'phase']
    assert events
    missing = [e for e in events if not (e.get('data') or {}).get('detail')]
    assert not missing, 'phase events without detail: %s' % [e.get('data') for e in missing[:3]]
    restored = [e for e in events
                if (e.get('data') or {}).get('phase') == 'checkpoint-restored']
    assert restored, 'resume must surface a checkpoint-restored event'
    assert 'undefined' not in json.dumps([e.get('data') for e in events])


def test_audit_files_materialized_on_success(monkeypatch, tmp_path):
    """P3/вопрос 4: файлы проекта пишутся на диск (work_root/files/) ДО очистки
    чекпоинта — падение между завершением цикла и записью job-результата больше
    не уничтожает проект."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [CALC_FILES, APP_FILES],
    })
    assert job['state'] == 'done'
    files_dir = Path(tmp_path) / 'autonomous' / jid / 'files'
    assert (files_dir / 'calc.py').exists(), files_dir
    assert (files_dir / 'test_calc.py').exists()
    assert 'def ' in (files_dir / 'calc.py').read_text(encoding='utf-8')


def test_audit_files_materialized_on_failure(monkeypatch, tmp_path):
    """P3: провальный прогон тоже материализует созданные файлы — улики и
    наработки не теряются (отдельный tmp_path: Store держит flock)."""
    broken = files_resp(BAD_SYNTAX_PAIR, ('test_calc.py', TEST_CALC_PY))
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [broken],
        'debugger': [RuntimeError('debugger crash')],
    })
    files_dir = Path(tmp_path) / 'autonomous' / jid / 'files'
    assert files_dir.exists() and any(files_dir.rglob('*.py')), \
        'a failed run must still materialize its files'


def test_audit_dependency_failure_blocks_tests_honestly(monkeypatch):
    """P4/этап 7+направление 9: заявленные зависимости устанавливаются по-настоящему;
    ошибка установки — честный 'blocked', а не молчаливый провал тестов."""
    import planning as planning_mod
    files = [{'path': 'requirements.txt', 'content': 'requests==2.31.0\n'},
             {'path': 'app.py', 'content': 'import requests\n'},
             {'path': 'test_app.py', 'content': 'import unittest\n'}]
    monkeypatch.setattr(planning_mod, 'install_dependencies',
                        lambda text: (False, 'нет сети до индекса пакетов'))
    outcomes = planning_mod.run_verify(['tests'], files, lambda d: None)
    assert outcomes[0]['status'] == 'blocked'
    assert 'зависимости' in outcomes[0]['detail']
    class FakeExec:
        def __init__(self, project_dir):
            pass

        def run(self, argv):
            return type('R', (), {'exit_code': 0, 'timed_out': False,
                                  'stdout': 'OK', 'stderr': ''})()
    monkeypatch.setattr(planning_mod, 'install_dependencies', lambda text: (True, ''))
    outcomes = planning_mod.run_verify(['tests'], files, FakeExec)
    assert outcomes[0]['status'] != 'blocked'
    # real call: empty requirements installs cleanly (offline-safe)
    ok, note = planning_mod.install_dependencies('')
    assert ok is True, note


def test_audit_full_14_stage_coverage(monkeypatch, tmp_path):
    """Этап 4 (задача): один реальный прогон покрывает все 14 этапов —
    запуск, требования, план, архитектура, структура файлов, код, зависимости
    (нет заявленных — проверены отдельным тестом), запуск, тесты, обнаружение
    ошибок, исправление, повторное тестирование, проверка результата, финал."""
    store, jid, job = run_job(monkeypatch, tmp_path, {
        'architect': [REQ, DESIGN, BOARD_2],
        'reviewer': [REVIEW_PASS],
        'developer': [BROKEN_CALC, APP_FILES, CALC_FILES],   # gen -> fail -> repair
    })
    assert job['state'] == 'done', (job['state'], job.get('error'))
    result = job['result']
    events = store.events(jid, limit=2000)
    kinds = {(e.get('kind')) for e in events}
    data = [e.get('data') or {} for e in events if e.get('kind') == 'phase']
    phases = [d.get('phase') for d in data]
    journal = result.get('journal') or []
    jphases = [e.get('phase') for e in journal]

    def has(name):
        return name in phases or name in jphases

    # 1 запуск
    assert 'started' in kinds or has('start')
    # 2 требования
    assert has('requirements')
    # 3 план (создание плана + plan-engine)
    assert has('plan') and has('plan-engine')
    # 4 архитектура
    assert has('architecture') and has('design-review')
    # 5 структура файлов
    assert any(d.get('phase') == 'generate' and d.get('files') for d in data)
    # 6 код (содержимое файлов реально сгенерировано)
    assert result['files'] and all(f.get('content') for f in result['files'])
    # 7 зависимости — в этом проекте нет requirements.txt (проверено отдельно)
    assert 'requirements.txt' not in {f['path'] for f in result['files']}
    # 8 запуск проекта
    assert has('launch') or result['verdict'].get('launch') in ('passed', 'not_required')
    # 9 тесты
    assert any(d.get('phase') == 'verify' for d in data)
    assert result['verdict']['tests']['passed'] >= 1
    # 10 обнаружение ошибок
    assert any(d.get('phase') == 'verify' and d.get('ok') is False for d in data) \
        or has('diagnostics')
    # 11 исправление
    assert any(d.get('phase') == 'repair' for d in data) or has('diagnostics')
    # 12 повторное тестирование
    assert any(d.get('phase') == 'verify-late' for d in data)
    # 13 проверка результата
    assert has('quality') and has('coordinator')
    assert result['verdict']['gates']
    # 14 завершение
    assert has('finish') and result['ok'] is True
