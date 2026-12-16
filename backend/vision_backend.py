#!/usr/bin/env python3
"""Local-only durable job API. Does not execute generated code.

The only supported job validates a supplied project's JSON files and paths.
It is intentionally not a production/public service or a sandbox.
"""
from __future__ import annotations
import argparse
import fcntl
import hashlib
import hmac
import json
import os
import re
import signal
import sqlite3
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

MAX_BODY = 2_000_000
MAX_FILES = 200
MAX_CONTENT = 1_000_000
TERMINAL = {'done', 'failed', 'cancelled'}


def validate_project(payload):
    if not isinstance(payload, dict) or set(payload) != {'files'} or not isinstance(payload['files'], list):
        raise ValueError('Expected an object with files array')
    files = payload['files']
    if len(files) > MAX_FILES:
        raise ValueError('Too many files')
    seen, problems, checked, size = set(), [], 0, 0
    for f in files:
        if not isinstance(f, dict) or set(f) != {'path', 'content'}:
            raise ValueError('Each file must contain path and content')
        path, content = f['path'], f['content']
        if not isinstance(path, str) or not isinstance(content, str):
            raise ValueError('File path and content must be strings')
        parts = path.split('/')
        if (not path or len(path) > 240 or path.startswith('/') or path.endswith('/')
                or re.search(r'[\\\x00-\x1f\x7f:]', path)
                or any(p in ('', '.', '..') or p.lower().startswith('.git') for p in parts)):
            raise ValueError('Invalid file path')
        if path in seen:
            raise ValueError('Duplicate file path')
        seen.add(path)
        size += len(content.encode('utf-8'))
        if size > MAX_CONTENT:
            raise ValueError('Project too large')
        if path.lower().endswith('.json'):
            checked += 1
            try:
                json.loads(content, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonstandard JSON value')))
            except (ValueError, RecursionError) as error:
                problems.append({'path': path, 'message': str(error)[:200]})
    return {'file_count': len(files), 'json_checked': checked, 'json_errors': problems,
            'passed': not problems, 'scope': 'JSON syntax only; no code execution or project tests'}


def validate_agent_run(payload):
    # Agent jobs describe work for a free external model. Generated code is never executed.
    if not isinstance(payload, dict) or set(payload) != {'goal', 'allow_external_model'}:
        raise ValueError('Expected an object with goal and allow_external_model')
    goal = payload['goal']
    if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 5000:
        raise ValueError('Invalid goal')
    if payload['allow_external_model'] is not True:
        raise ValueError('agent_run sends the goal to an external free model provider; set allow_external_model to true after consent')
    return True


_AGENT_MODULE = None


def load_agent_module():
    # Lazy sibling import keeps the validation-only path dependency-free.
    global _AGENT_MODULE
    if _AGENT_MODULE is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'vision_agent_workflow', Path(__file__).resolve().parent / 'agent_workflow.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _AGENT_MODULE = module
    return _AGENT_MODULE


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.directory, 0o700)
        self.lockfile = open(self.directory / 'worker.lock', 'a+')
        try:
            fcntl.flock(self.lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lockfile.close()
            raise RuntimeError('Another backend process owns this database')
        self.db_path = self.directory / 'jobs.sqlite3'
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('''CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, state TEXT NOT NULL,
                payload TEXT NOT NULL, digest TEXT NOT NULL, idempotency TEXT UNIQUE,
                result TEXT, error TEXT, cancel_requested INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, updated REAL NOT NULL)''')
            # One process holds the exclusive worker lock. An active row is from a dead process.
            db.execute("""UPDATE jobs SET
                state=CASE WHEN cancel_requested=1 THEN 'cancelled' WHEN attempts>=3 THEN 'failed' ELSE 'queued' END,
                error=CASE WHEN cancel_requested=0 AND attempts>=3 THEN 'Recovery limit exceeded' ELSE NULL END,
                updated=? WHERE state='running'""", (time.time(),))
        os.chmod(self.db_path, 0o600)

    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def close(self):
        fcntl.flock(self.lockfile, fcntl.LOCK_UN)
        self.lockfile.close()

    def submit(self, payload, idem=None, kind='validate_project'):
        # Validate *before* queueing, but expose findings as asynchronous result.
        if kind == 'validate_project':
            validate_project(payload)
        elif kind == 'agent_run':
            validate_agent_run(payload)
        else:
            raise ValueError('Unsupported job kind')
        encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        digest = hashlib.sha256((kind + ':' + encoded).encode()).hexdigest()
        now = time.time()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if idem:
                existing = db.execute('SELECT id,digest FROM jobs WHERE idempotency=?', (idem,)).fetchone()
                if existing:
                    if existing['digest'] != digest:
                        raise ValueError('Idempotency key already used with different request')
                    return existing['id'], False
            usage = db.execute('SELECT COUNT(*), COALESCE(SUM(LENGTH(CAST(payload AS BLOB))),0) FROM jobs').fetchone()
            if usage[0] >= 100 or usage[1] + len(encoded.encode('utf-8')) > 20_000_000:
                raise ValueError('Job storage limit reached')
            jobid = uuid.uuid4().hex
            db.execute('INSERT INTO jobs(id,kind,state,payload,digest,idempotency,created,updated) VALUES(?,?,?,?,?,?,?,?)',
                       (jobid, kind, 'queued', encoded, digest, idem, now, now))
        return jobid, True

    def get(self, jobid):
        with self.connect() as db:
            row = db.execute('SELECT id,kind,state,result,error,attempts,created,updated,cancel_requested FROM jobs WHERE id=?', (jobid,)).fetchone()
        if not row:
            return None
        obj = dict(row)
        if obj['result'] is not None:
            obj['result'] = json.loads(obj['result'])
        obj['cancel_requested'] = bool(obj['cancel_requested'])
        return obj

    def list_jobs(self):
        with self.connect() as db:
            rows = db.execute("SELECT id,kind,state,attempts,created,updated,cancel_requested FROM jobs ORDER BY created DESC,id DESC LIMIT 100").fetchall()
        return [{**dict(row), 'cancel_requested': bool(row['cancel_requested'])} for row in rows]

    def delete(self, jobid):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT state FROM jobs WHERE id=?', (jobid,)).fetchone()
            if not row:
                return 'not_found'
            if row['state'] not in TERMINAL:
                return 'active'
            db.execute('DELETE FROM jobs WHERE id=?', (jobid,))
            return 'deleted'

    def cancel(self, jobid):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT state FROM jobs WHERE id=?', (jobid,)).fetchone()
            if not row:
                return None
            if row['state'] == 'queued':
                db.execute("UPDATE jobs SET state='cancelled',cancel_requested=1,updated=? WHERE id=?", (time.time(), jobid))
            elif row['state'] == 'running':
                db.execute('UPDATE jobs SET cancel_requested=1,updated=? WHERE id=?', (time.time(), jobid))
        return self.get(jobid)

    def claim(self):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT id,kind,payload FROM jobs WHERE state='queued' ORDER BY created,id LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE jobs SET state='running',attempts=attempts+1,updated=? WHERE id=?", (time.time(), row['id']))
                return row['id'], row['kind'], json.loads(row['payload'])
        return None

    def finish(self, jobid, result=None, error=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT state,cancel_requested FROM jobs WHERE id=?', (jobid,)).fetchone()
            if not row or row['state'] != 'running':
                return
            state = 'cancelled' if row['cancel_requested'] else ('failed' if error else 'done')
            data = json.dumps(result, ensure_ascii=False) if result is not None and state == 'done' else None
            db.execute('UPDATE jobs SET state=?, result=?, error=?, updated=? WHERE id=?', (state, data, str(error)[:300] if error and state == 'failed' else None, time.time(), jobid))


class Worker:
    def __init__(self, store, gateway_factory=None):
        self.store, self.halt = store, threading.Event()
        self.gateway_factory = gateway_factory  # tests inject a fake; production uses FreeModelGateway
        self.thread = threading.Thread(target=self.loop, daemon=True)
    def start(self): self.thread.start()
    def stop(self):
        self.halt.set()
        if self.thread.ident is not None: self.thread.join(timeout=3)
    def loop(self):
        while not self.halt.is_set():
            item = self.store.claim()
            if item is None:
                self.halt.wait(0.1)
                continue
            jobid, kind, payload = item
            try:
                if kind == 'validate_project':
                    result = validate_project(payload)
                elif kind == 'agent_run':
                    result = self.run_agent(jobid, payload)
                else:
                    raise ValueError('Unsupported job kind')
                self.store.finish(jobid, result=result)
            except Exception as error: self.store.finish(jobid, error=error)

    def run_agent(self, jobid, payload):
        # Architect->Developer->static checks->Debugger->Reviewer against a free model.
        # Files are generated as data and saved only to the private checkpoint;
        # no generated code is imported or executed. A checkpoint left by a dead
        # process is resumed, so a crash cannot silently restart the plan.
        agent = load_agent_module()
        checkpoint = Path(self.store.directory) / 'agent' / (jobid + '.json')
        factory = self.gateway_factory or agent.FreeModelGateway
        workflow = agent.AgentWorkflow(
            factory(), checkpoint,
            should_cancel=lambda: bool(self.store.get(jobid)['cancel_requested']))
        state = workflow.resume() if checkpoint.exists() else workflow.start(payload['goal'])
        return {'plan': state['plan'], 'files': state['files'], 'checks': state['checks'],
                'repairs': state['repairs'], 'review': state['review'], 'events': state['events'],
                'runtime_execution': 'not performed; generated code was never imported or run',
                'checkpoint': str(checkpoint)}


def make_handler(store, token):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_): pass  # never log secrets or submitted projects
        def reply(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status); self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body))); self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(body)
        def authorized(self):
            header = self.headers.get('Authorization', '')
            return hmac.compare_digest(header.encode('utf-8'), ('Bearer ' + token).encode('utf-8'))
        def do_GET(self):
            if not self.authorized(): return self.reply(401, {'error': 'unauthorized'})
            path = urlsplit(self.path).path
            if path == '/health': return self.reply(200, {'status': 'ok', 'executor': 'disabled'})
            if path == '/jobs': return self.reply(200, {'jobs': store.list_jobs()})
            m = re.fullmatch(r'/jobs/([0-9a-f]{32})', path)
            if not m: return self.reply(404, {'error': 'not found'})
            result = store.get(m.group(1))
            return self.reply(200, result) if result else self.reply(404, {'error': 'not found'})
        def do_DELETE(self):
            if not self.authorized(): return self.reply(401, {'error': 'unauthorized'})
            m = re.fullmatch(r'/jobs/([0-9a-f]{32})', urlsplit(self.path).path)
            if not m: return self.reply(404, {'error': 'not found'})
            result = store.delete(m.group(1))
            if result == 'not_found': return self.reply(404, {'error': 'not found'})
            if result == 'active': return self.reply(409, {'error': 'cancel active job first'})
            return self.reply(200, {'deleted': True})
        def do_POST(self):
            if not self.authorized(): return self.reply(401, {'error': 'unauthorized'})
            path = urlsplit(self.path).path
            m = re.fullmatch(r'/jobs/([0-9a-f]{32})/cancel', path)
            if m:
                result = store.cancel(m.group(1))
                return self.reply(200, result) if result else self.reply(404, {'error': 'not found'})
            if path != '/jobs': return self.reply(404, {'error': 'not found'})
            if self.headers.get('Transfer-Encoding'): return self.reply(400, {'error': 'transfer encoding unsupported'})
            try:
                length = int(self.headers.get('Content-Length', ''))
                if not 0 < length <= MAX_BODY: return self.reply(413, {'error': 'invalid body size'})
                raw = self.rfile.read(length)
                if len(raw) != length: return self.reply(400, {'error': 'incomplete body'})
                obj = json.loads(raw)
                if not isinstance(obj, dict) or set(obj) != {'kind', 'payload'} or obj['kind'] not in ('validate_project', 'agent_run'):
                    return self.reply(400, {'error': 'only validate_project and agent_run are supported; code execution is disabled'})
                idem = self.headers.get('Idempotency-Key')
                if idem is not None and not re.fullmatch(r'[A-Za-z0-9._-]{1,100}', idem):
                    return self.reply(400, {'error': 'invalid idempotency key'})
                jobid, created = store.submit(obj['payload'], idem, obj['kind'])
                return self.reply(202 if created else 200, {'id': jobid, 'created': created})
            except (ValueError, UnicodeDecodeError, RecursionError) as error:
                # Messages are fixed developer strings or parser positions; never echo the payload.
                return self.reply(400, {'error': str(error)[:200] or 'invalid request'})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()
    token = os.environ.get('VISION_BACKEND_TOKEN', '')
    if len(token) < 32 or not token.isascii() or not token.isprintable() or any(ch.isspace() for ch in token):
        parser.error('VISION_BACKEND_TOKEN must be an ASCII token of at least 32 characters')
    store = Store(args.data_dir)
    worker = Worker(store)
    try:
        # Never expose this development API directly to the network.
        server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(store, token))
        server.daemon_threads = True
        worker.start()
        def shutdown(*_): threading.Thread(target=server.shutdown, daemon=True).start()
        signal.signal(signal.SIGTERM, shutdown); signal.signal(signal.SIGINT, shutdown)
        print(f'VISION backend listening on loopback port {server.server_port}; execution disabled', flush=True)
        server.serve_forever(poll_interval=0.1)
    finally:
        worker.stop()
        if 'server' in locals(): server.server_close()
        store.close()

if __name__ == '__main__': main()
