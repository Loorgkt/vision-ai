"""Background Job Engine — small lifecycle layer over the existing persistent
job Store/Worker (vision_backend). It does NOT replace any engine: it adds

  * job lifecycle events (progress/log stream persisted in SQLite),
  * a display state machine queued/running/paused/completed/failed(+cancelled),
  * rate-limit (HTTP 429/524) handling: a job PAUSES with its progress saved
    and resumes later instead of failing outright (bounded retries),
  * completion notifications (in-app record + optional Web Push for installed
    PWAs). Push is strictly optional: without keys/library it degrades to
    in-app records, and nothing in the frontend holds a secret.

Everything is stdlib-only except the optional pywebpush/py-vapid pair used for
real push delivery; missing packages only disable push, never the engine."""
import hashlib
import json
import os
import time

# Display states required by the product contract. Internal 'done' maps to
# 'completed'; everything else passes through unchanged.
DISPLAY_STATES = ('queued', 'running', 'paused', 'completed', 'done_with_errors',
                  'failed', 'cancelled')
TERMINAL_DISPLAY = ('completed', 'done_with_errors', 'failed', 'cancelled')

# cause-based: timeouts/429/5xx pause+retry; a PERMANENT outage ('Model
# unavailable: provider decommissioned') must fail honestly, not loop
_RATE_MARKERS = ('429', '524', 'rate limited', 'rate limit', 'timed out',
                 'timeouterror', 'timeout', 'connection', 'unreachable',
                 'getaddrinfo', 'name resolution', 'name or service not known',
                 'temporary failure')

# Rate-limit recovery policy (spec: a long provider outage must keep the job
# PAUSED, never fail it prematurely; requests must stay bounded). Each resumed
# run makes ONE bounded attempt; the wait grows from 2 min to 30 min. The hard
# cap (~25 runs spread over ~10 hours) only then yields an honest failure with
# the real reason — never an endless retry loop.
MAX_JOB_ATTEMPTS = 25
MAX_RETRY_DELAY = 1800          # 30 minutes between late attempts


def retry_delay(attempts):
    """Pause before retry N+1: 120s, 240s, ... capped at 30 minutes."""
    return min(60 * (2 ** max(0, attempts - 1)), MAX_RETRY_DELAY)


def display_state(state):
    """Map an internal job state to the user-facing state name."""
    return 'completed' if state == 'done' else (state if state in DISPLAY_STATES else 'failed')


def is_rate_limit_error(text):
    """True for temporary model/HTTP availability errors worth a PAUSE+retry
    (429/524, timeouts like 'Model unavailable: TimeoutError')."""
    text = str(text).lower()
    return any(marker in text for marker in _RATE_MARKERS)


# ---------------- schema ----------------

def init_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS job_events(
        id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
        ts REAL NOT NULL, kind TEXT NOT NULL, data TEXT)''')
    db.execute('CREATE INDEX IF NOT EXISTS job_events_job ON job_events(job_id, id)')
    db.execute('''CREATE TABLE IF NOT EXISTS notifications(
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, job_id TEXT,
        title TEXT NOT NULL, body TEXT NOT NULL, read INTEGER NOT NULL DEFAULT 0)''')
    db.execute('''CREATE TABLE IF NOT EXISTS push_subscriptions(
        endpoint_hash TEXT PRIMARY KEY, endpoint TEXT NOT NULL,
        subscription TEXT NOT NULL, created REAL NOT NULL)''')
    # pause/resume support on the existing jobs table (added in place)
    cols = {row[1] for row in db.execute('PRAGMA table_info(jobs)')}
    if 'resume_after' not in cols:
        db.execute('ALTER TABLE jobs ADD COLUMN resume_after REAL NOT NULL DEFAULT 0')


# ---------------- events (progress + logs) ----------------

def record_event(db, job_id, kind, data=None):
    db.execute('INSERT INTO job_events(job_id, ts, kind, data) VALUES(?,?,?,?)',
               (job_id, time.time(), kind,
                json.dumps(data, ensure_ascii=False)[:2000] if data is not None else None))


def list_events(db, job_id, limit=40):
    rows = db.execute('SELECT ts, kind, data FROM job_events WHERE job_id=? '
                      'ORDER BY id DESC LIMIT ?', (job_id, limit)).fetchall()
    out = []
    for row in reversed(rows):
        entry = {'ts': row['ts'], 'kind': row['kind']}
        if row['data']:
            try:
                entry['data'] = json.loads(row['data'])
            except ValueError:
                entry['data'] = row['data'][:200]
        out.append(entry)
    return out


def progress_from_events(events):
    """Derive a compact progress snapshot from the event stream."""
    phase = 'queued'
    for event in events:
        if event.get('kind') in ('started', 'resumed'):
            phase = 'running'
        elif event.get('kind') == 'paused':
            phase = 'paused'
        elif event.get('kind') in ('completed', 'done_with_errors', 'failed', 'cancelled'):
            phase = event['kind']
        elif event.get('kind') == 'progress':
            phase = str((event.get('data') or {}).get('phase', phase))[:60]
    return {'phase': phase, 'events': len(events)}


# ---------------- notifications + optional Web Push ----------------

def add_notification(db, job_id, title, body):
    db.execute('INSERT INTO notifications(ts, job_id, title, body) VALUES(?,?,?,?)',
               (time.time(), job_id, str(title)[:120], str(body)[:400]))
    return db.execute('SELECT last_insert_rowid() AS id').fetchone()['id']


def list_notifications(db, limit=50):
    rows = db.execute('SELECT id, ts, job_id, title, body, read FROM notifications '
                      'ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
    return [dict(row, read=bool(row['read'])) for row in rows]


def mark_read(db, ids):
    if not isinstance(ids, list):
        raise ValueError('ids must be a list')
    for item in ids[:200]:
        db.execute('UPDATE notifications SET read=1 WHERE id=?', (int(item),))


def sanitize_subscription(sub):
    """Validate a Web Push subscription. No secrets are stored beyond the
    public subscription itself (endpoint + public keys)."""
    if not isinstance(sub, dict):
        raise ValueError('subscription must be an object')
    endpoint = sub.get('endpoint')
    keys = sub.get('keys')
    if not isinstance(endpoint, str) or not endpoint.startswith('https://') or len(endpoint) > 2000:
        raise ValueError('invalid endpoint')
    if not isinstance(keys, dict):
        raise ValueError('invalid keys')
    p256dh, auth = keys.get('p256dh'), keys.get('auth')
    if not all(isinstance(v, str) and 8 <= len(v) <= 500 for v in (p256dh, auth)):
        raise ValueError('invalid key material')
    return {'endpoint': endpoint, 'keys': {'p256dh': p256dh, 'auth': auth}}


def add_subscription(db, sub):
    sub = sanitize_subscription(sub)
    digest = hashlib.sha256(sub['endpoint'].encode()).hexdigest()
    db.execute('INSERT OR REPLACE INTO push_subscriptions(endpoint_hash, endpoint, subscription, created) '
               'VALUES(?,?,?,?)', (digest, sub['endpoint'], json.dumps(sub), time.time()))
    return digest


def ensure_vapid(data_dir):
    """Return (public_key, private_key) for Web Push, or (None, None).

    Priority: platform env vars (server-side only), then an on-disk key in the
    private data dir, then auto-generation when py-vapid is installed."""
    public = os.environ.get('VISION_VAPID_PUBLIC', '')
    private = os.environ.get('VISION_VAPID_PRIVATE', '')
    if public and private:
        return public, private
    path = os.path.join(data_dir, 'vapid.json')
    try:
        if os.path.exists(path):
            with open(path) as handle:
                stored = json.load(handle)
            return stored['public'], stored['private']
        from py_vapid import Vapid01  # optional dependency
        vapid = Vapid01()
        vapid.generate_keys()
        private_pem = vapid.private_pem().decode()
        # pywebpush accepts PEM private key + raw url-safe public key
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.backends import default_backend
        key = serialization.load_pem_private_key(
            private_pem.encode(), password=None, backend=default_backend())
        numbers = key.public_key().public_numbers()
        import base64
        x = numbers.x.to_bytes(32, 'big')
        y = numbers.y.to_bytes(32, 'big')
        public_key = base64.urlsafe_b64encode(b'\x04' + x + y).decode().rstrip('=')
        stored = {'public': public_key, 'private': private_pem}
        tmp = path + '.tmp'
        with open(tmp, 'w') as handle:
            json.dump(stored, handle)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        return public_key, private_pem
    except Exception:
        return None, None  # push stays disabled; in-app records keep working


def send_push(subscription, title, body, vapid_private, vapid_claims):
    """Best-effort Web Push delivery. Returns True on accepted delivery."""
    try:
        import pywebpush
    except ImportError:
        return False
    try:
        pywebpush.webpush(
            subscription_info=subscription,
            data=json.dumps({'title': title, 'body': body}),
            vapid_private_key=vapid_private,
            vapid_claims=vapid_claims)
        return True
    except Exception:
        return False


def notify_job_done(db, data_dir, job_id, status, kind):
    """Record a completion notification and attempt optional push delivery."""
    titles = {'completed': 'Задача завершена',
              'done_with_errors': 'Задача завершена с ошибками — проект не создан успешно',
              'failed': 'Задача не выполнена',
              'cancelled': 'Задача отменена'}
    title = titles.get(status, 'Задача %s' % status)
    body = '%s · job %s' % (kind, job_id[:8])
    add_notification(db, job_id, title, body)
    public, private = ensure_vapid(data_dir)
    if not public or not private:
        return {'push': 'disabled (no VAPID keys)'}
    sent = 0
    rows = db.execute('SELECT subscription FROM push_subscriptions').fetchall()
    claims = {'sub': 'mailto:admin@localhost'}
    for row in rows:
        try:
            sub = json.loads(row['subscription'])
        except ValueError:
            continue
        if send_push(sub, title, body, private, claims):
            sent += 1
    return {'push': 'sent %d/%d' % (sent, len(rows))}
