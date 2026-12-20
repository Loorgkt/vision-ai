"""Wiring regression tests for the project-cycle launch chain (PWA -> jobs API).

The launch button has broken in production in two invisible ways before:
journal.js was never <script>-loaded (so the journal could not open) and the
`Backend` bridge was never created (so the submit threw a ReferenceError and
the button hung on «Отправка задачи…»). These tests pin the wiring contract.
"""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / 'web'


def test_journal_script_is_loaded_and_precached():
    html = (WEB / 'index.html').read_text()
    assert '<script src="./journal.js"' in html, 'journal.js must be loaded by index.html'
    sw = (WEB / 'sw.js').read_text()
    assert "'./journal.js'" in sw, 'journal.js must be in the service-worker precache'


def test_backend_bridge_is_created():
    app = (WEB / 'app.js').read_text()
    assert 'window.Backend=new Proxy' in app or 'window.Backend = new Proxy' in app, \
        'app.js must create the window.Backend bridge'
    assert 'backendClient' in app
    # every consumer must be able to reach the bridge methods it uses
    eng = (WEB / 'engineer.js').read_text()
    assert 'Backend.submitAutonomous' in eng
    journal = (WEB / 'journal.js').read_text()
    assert 'Backend.jobs.get' in journal


def test_submit_has_timeout_error_detail_and_idempotency():
    client = (WEB / 'backend-client.js').read_text()
    assert 'AbortController' in client and 'timeoutMs' in client, 'requests need a timeout'
    assert 'timedOut' in client, 'timeout must be reported as such'
    assert 'parsed.error' in client, 'HTTP errors must include the server message'
    eng = (WEB / 'engineer.js').read_text()
    assert 'idempotencyKey' in eng, 'submit must send an Idempotency-Key'
    assert "'engStart').disabled = true" in eng, 'button must be disabled while submitting'
    assert 'submitting' in eng
    # the launch must never be marked started without backend confirmation
    assert 'Backend не подтвердил создание задачи' in eng


def test_engineer_restores_and_recovers():
    eng = (WEB / 'engineer.js').read_text()
    assert 'vision-eng-job' in eng, 'last job must persist for restore'
    assert 'localStorage.getItem(ENG_JOB_KEY)' in eng
    assert 'error.status === 404' in eng, 'a vanished job must clear, not hang'
