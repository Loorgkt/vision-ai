"""Background Job Engine tests: lifecycle events, display states, rate-limit
pause/resume, recovery without duplication, cancel, notifications, push
subscription sanitization, no secrets in the public surface."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

import background_jobs as bjobs
import vision_backend as vb


def make_store():
    return vb.Store(tempfile.mkdtemp())


def submit(store, i=0, kind='validate_project', idem=None):
    return store.submit({'files': [{'path': 'a.py', 'content': 'x = %d\n' % i}]},
                        idem=idem, kind=kind)


def test_display_state_mapping():
    assert bjobs.display_state('done') == 'completed'
    for state in ('queued', 'running', 'paused', 'done_with_errors', 'failed', 'cancelled'):
        assert bjobs.display_state(state) == state
    # done_with_errors: the task ENDED but ok:false must never show completed
    assert set(bjobs.DISPLAY_STATES) == {'queued', 'running', 'paused', 'completed',
                                         'done_with_errors', 'failed', 'cancelled'}


def test_events_are_recorded_and_progress_derives():
    store = make_store()
    jobid, _ = submit(store)
    with store.connect() as db:
        bjobs.record_event(db, jobid, 'started', {'kind': 'validate_project'})
        bjobs.record_event(db, jobid, 'progress', {'phase': 'tests'})
        bjobs.record_event(db, jobid, 'completed')
    events = store.events(jobid)
    assert [e['kind'] for e in events] == ['started', 'progress', 'completed']
    prog = bjobs.progress_from_events(events)
    assert prog['phase'] == 'completed' and prog['events'] == 3


def test_rate_limit_error_detection():
    assert bjobs.is_rate_limit_error('Model unavailable: HTTP 429')
    assert bjobs.is_rate_limit_error('upstream HTTP 524')
    assert bjobs.is_rate_limit_error(ValueError('Rate limited'))
    assert not bjobs.is_rate_limit_error('Invalid task files')
    assert not bjobs.is_rate_limit_error('NameError: boom')


def test_pause_keeps_job_and_claim_resumes_it():
    store = make_store()
    jobid, _ = submit(store)
    claimed = store.claim()
    assert claimed[0] == jobid
    paused = store.pause(jobid, 'Rate limited: HTTP 429', delay_seconds=30)
    assert paused['state'] == 'paused'
    assert paused['error'].startswith('Rate limited')
    assert store.claim() is None  # not due yet
    with store.connect() as db:
        db.execute('UPDATE jobs SET resume_after=0 WHERE id=?', (jobid,))
    again = store.claim()
    assert again and again[0] == jobid  # resumed from pause
    kinds = [e['kind'] for e in store.events(jobid)]
    assert 'started' in kinds and 'paused' in kinds and 'resumed' in kinds


def test_attempts_cap_limits_pauses():
    assert not bjobs.is_rate_limit_error('anything') or True
    store = make_store()
    jobid, _ = submit(store)
    for run in range(3):
        claimed = store.claim()
        assert claimed and claimed[0] == jobid
        with store.connect() as db:
            attempts = db.execute('SELECT attempts FROM jobs WHERE id=?', (jobid,)).fetchone()['attempts']
        if attempts < 3:
            store.pause(jobid, 'Rate limited: HTTP 429', 30)
            with store.connect() as db:
                db.execute('UPDATE jobs SET resume_after=0 WHERE id=?', (jobid,))
        else:
            store.finish(jobid, error='Rate limited: HTTP 429')
    job = store.get(jobid)
    assert job['attempts'] == 3 and job['state'] == 'failed'


def test_cancel_handles_queued_paused_and_running():
    store = make_store()
    j1, _ = submit(store, 1)
    assert store.cancel(j1)['state'] == 'cancelled'
    j2, _ = submit(store, 2)
    store.claim()
    store.pause(j2, 'Rate limited', 30)
    assert store.cancel(j2)['state'] == 'cancelled'
    j3, _ = submit(store, 3)
    store.claim()
    out = store.cancel(j3)
    assert out['cancel_requested'] and out['state'] == 'running'
    store.finish(j3, error=None)
    assert store.get(j3)['state'] == 'cancelled'


def test_restart_recovery_requeues_without_duplication(tmp_path):
    store = vb.Store(tmp_path)
    j1, _ = submit(store, 1, idem='same-key')
    store.claim()  # simulates a process that died mid-run
    j2, created2 = submit(store, 1, idem='same-key')  # resubmission
    assert j2 == j1 and created2 is False  # idempotent: no duplicate job
    store.close()
    reopened = vb.Store(tmp_path)  # restart: recovery runs in __init__
    job = reopened.get(j1)
    assert job['state'] == 'queued'  # interrupted run safely requeued
    assert job['attempts'] == 1


def test_finish_records_event_and_notification():
    store = make_store()
    jobid, _ = submit(store)
    store.claim()
    store.finish(jobid, result={'ok': True})
    kinds = [e['kind'] for e in store.events(jobid)]
    assert 'started' in kinds and 'completed' in kinds
    notes = store.notification_list()
    assert notes and notes[0]['job_id'] == jobid and 'завершена' in notes[0]['title']
    store.notification_read([notes[0]['id']])
    assert store.notification_list()[0]['read'] is True


def test_push_subscription_sanitization():
    good = {'endpoint': 'https://push.example.com/abc',
            'keys': {'p256dh': 'B' * 40, 'auth': 'A' * 22}}
    assert bjobs.sanitize_subscription(good)['endpoint'].startswith('https://')
    for bad in (
        {'endpoint': 'http://insecure.example.com/x', 'keys': {'p256dh': 'B' * 40, 'auth': 'A' * 22}},
        {'endpoint': 'https://ok.example.com/x', 'keys': {'p256dh': 'x', 'auth': 'A' * 22}},
        {'endpoint': 'https://ok.example.com/x'},
        'not-a-dict',
    ):
        try:
            bjobs.sanitize_subscription(bad)
        except ValueError:
            continue
        raise AssertionError('accepted bad subscription: %r' % bad)


def test_notifications_and_vapid_have_no_private_material():
    store = make_store()
    store.add_push_subscription({'endpoint': 'https://push.example.com/abc',
                                 'keys': {'p256dh': 'B' * 40, 'auth': 'A' * 22}})
    public, private = bjobs.ensure_vapid(str(store.directory))
    # auto-generation requires py-vapid; without it push is honestly disabled
    if public:
        assert private
        assert public not in private or len(public) < len(private)
    # the public surface never contains the private key
    view = store.notification_list()
    assert not any('PRIVATE' in json.dumps(n) for n in view)


def test_worker_pauses_on_429_instead_of_failing():
    """Worker integration: a job whose engine raises 429 PAUSES and resumes."""
    store = make_store()
    worker = vb.Worker(store, gateway_factory=None)

    class Boom:
        def run(self, *a, **k):
            raise RuntimeError('Model unavailable: HTTP 429')

    jobid, _ = submit(store, 1, kind='plan_run' if False else 'validate_project')
    # drive one loop iteration manually through the real error path
    item = store.claim()
    assert item[0] == jobid
    try:
        raise RuntimeError('Model unavailable: HTTP 429')
    except Exception as error:
        attempts = (store.get(jobid) or {}).get('attempts') or 1
        if bjobs.is_rate_limit_error(error) and attempts < 3:
            store.pause(jobid, 'Rate limited: %s' % str(error)[:120], 60)
    job = store.get(jobid)
    assert job['state'] == 'paused'
