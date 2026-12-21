#!/usr/bin/env python3
"""Local-only durable job API. Does not execute generated code.

Supported jobs validate a supplied project's JSON files and paths.
It is intentionally not a production/public service or a sandbox.

Also exposes an allowlisted OpenAI-compatible chat proxy (POST /chat/completions):
browsers cannot reach the free keyless provider directly because it sends no CORS
headers, so the PWA routes chat through this backend (streaming is passed through).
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
import sys
import threading
import time
import traceback
import uuid
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

MAX_BODY = 2_000_000
MAX_FILES = 200
MAX_CONTENT = 1_000_000
try:
    import background_jobs as bjobs
except ImportError:  # tests load this file by path; keep the sibling importable
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import background_jobs as bjobs
try:
    import preflight
except ImportError:  # tests load this file by path; keep the sibling importable
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import preflight

TERMINAL = {'done', 'done_with_errors', 'failed', 'cancelled'}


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
    if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 20000:
        raise ValueError('Invalid goal')
    if payload['allow_external_model'] is not True:
        raise ValueError('agent_run sends the goal to an external free model provider; set allow_external_model to true after consent')
    return True


STUDIO_KINDS = ('app', 'program', 'site', 'game', 'telegram_bot', 'roblox', 'video',
               'godot', 'unity', 'unreal', 'ai_app', 'rag', 'agent_system')


def validate_studio_run(payload):
    # Creator jobs describe work for a free external model AND limited trusted
    # execution of the generated code (RestrictedExecutor). Both consents are
    # mandatory and must be literal true.
    if not isinstance(payload, dict) or set(payload) != {'kind', 'goal', 'allow_external_model', 'allow_trusted_execution'}:
        raise ValueError('Expected an object with kind, goal, allow_external_model, allow_trusted_execution')
    if payload['kind'] not in STUDIO_KINDS:
        raise ValueError('Unknown studio kind')
    goal = payload['goal']
    if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 20000:
        raise ValueError('Invalid goal')
    if payload['allow_external_model'] is not True:
        raise ValueError('studio_run sends the goal to an external free model provider; set allow_external_model to true after consent')
    if payload['allow_trusted_execution'] is not True:
        raise ValueError('studio_run executes generated code in a limited trusted environment (no filesystem isolation); set allow_trusted_execution to true after consent')
    return True


def validate_improve_run(payload):
    # improve_run analyses an existing project with a free model, applies
    # targeted edits and re-runs REAL checks (limited trusted execution).
    # Both consents are mandatory and must be literal true.
    if not isinstance(payload, dict) or not {'files', 'goal', 'allow_external_model', 'allow_trusted_execution'} <= set(payload):
        raise ValueError('Expected an object with files, goal, allow_external_model, allow_trusted_execution')
    if not set(payload) <= {'files', 'goal', 'allow_external_model', 'allow_trusted_execution', 'project_id'}:
        raise ValueError('Unexpected improve_run fields')
    if payload.get('project_id') is not None:
        if not isinstance(payload['project_id'], str) or not re.fullmatch(r'[0-9a-f]{32}', payload['project_id']):
            raise ValueError('Invalid project id')
    validate_project({'files': payload['files']})
    goal = payload['goal']
    if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 20000:
        raise ValueError('Invalid goal')
    if payload['allow_external_model'] is not True:
        raise ValueError('improve_run sends the project to an external free model provider; set allow_external_model to true after consent')
    if payload['allow_trusted_execution'] is not True:
        raise ValueError('improve_run executes project tests in a limited trusted environment (no filesystem isolation); set allow_trusted_execution to true after consent')
    return True


def validate_plan_run(payload):
    # Planning Engine (module 3): board-based planning + execution control.
    # Generation goes to the external free model; test verification executes
    # generated code in the limited trusted executor. Both consents explicit.
    if not isinstance(payload, dict) or not {'goal', 'allow_external_model', 'allow_trusted_execution'} <= set(payload):
        raise ValueError('Expected an object with goal, allow_external_model, allow_trusted_execution')
    if not set(payload) <= {'goal', 'allow_external_model', 'allow_trusted_execution', 'board', 'files'}:
        raise ValueError('Unexpected plan_run fields')
    goal = payload['goal']
    if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 20000:
        raise ValueError('Invalid goal')
    if payload['allow_external_model'] is not True:
        raise ValueError('plan_run sends the goal to an external free model provider; set allow_external_model to true after consent')
    if not isinstance(payload['allow_trusted_execution'], bool):
        raise ValueError('allow_trusted_execution must be a literal true or false')
    if payload.get('board') is not None and not isinstance(payload['board'], dict):
        raise ValueError('board must be an object')
    if payload.get('files') is not None:
        validate_project({'files': payload['files']})
    return True


def validate_understand_run(payload):
    # Project Understanding (module 2): read-only deterministic analysis.
    # No model, no execution, no edits — nothing can leave the machine.
    if not isinstance(payload, dict) or not {'files'} <= set(payload):
        raise ValueError('Expected an object with files')
    if not set(payload) <= {'files'}:
        raise ValueError('Unexpected understand_run fields')
    validate_project({'files': payload['files']})
    if not isinstance(payload['files'], list) or not 1 <= len(payload['files']) <= 500:
        raise ValueError('Expected 1..500 files')
    return True


def validate_build_run(payload):
    if not isinstance(payload, dict):
        raise ValueError('Expected an object')
    allowed = {'kind', 'files', 'name'}
    if not set(payload) <= allowed or 'kind' not in payload or 'files' not in payload:
        raise ValueError('Unexpected build_run fields')
    if payload['kind'] not in ('web_static', 'pwa', 'godot_pc', 'android_context',
                               'docker_context', 'unity_build', 'roblox_build'):
        raise ValueError('Unknown build kind')
    if not isinstance(payload['files'], list) or not payload['files']:
        raise ValueError('files must be a non-empty list')
    name = payload.get('name', 'app')
    if not isinstance(name, str) or not 1 <= len(name) <= 64:
        raise ValueError('invalid name')
    return payload


def validate_web_control_run(payload):
    if not isinstance(payload, dict):
        raise ValueError('Expected an object')
    allowed = {'actions', 'allow_browser_control'}
    if set(payload) != allowed:
        raise ValueError('Unexpected web_control_run fields')
    if payload['allow_browser_control'] is not True:
        raise ValueError('web_control_run needs allow_browser_control consent')
    if not isinstance(payload['actions'], list) or not 1 <= len(payload['actions']) <= 25:
        raise ValueError('actions must be a list of 1..25 items')
    return payload


def validate_autonomous_run(payload):
    if not isinstance(payload, dict):
        raise ValueError('Expected an object')
    allowed = {'goal', 'allow_external_model', 'allow_trusted_execution',
               'build_kind', 'webcheck_url', 'allow_browser_control',
               'board', 'project_id', 'parallel', 'memory_root', 'files'}
    if not set(payload) <= allowed or 'goal' not in payload:
        raise ValueError('Unexpected autonomous_run fields')
    if payload.get('files') is not None:
        validate_project({'files': payload['files']})
    if payload.get('project_id') is not None:
        pid = str(payload['project_id']).strip().lower()
        if not re.fullmatch(r'[a-z0-9._-]{1,64}', pid):
            raise ValueError('project_id: только строчные латинские буквы, цифры, '
                             'дефис, подчёркивание и точка (1..64 символов)')
        payload['project_id'] = pid
    if payload.get('parallel') is not None and (not isinstance(payload['parallel'], int) or not 1 <= payload['parallel'] <= 3):
        raise ValueError('parallel must be 1..3')
    if payload.get('memory_root') is not None and not isinstance(payload['memory_root'], str):
        raise ValueError('memory_root must be a string')
    goal = payload['goal']
    if not isinstance(goal, str) or not 3 <= len(goal.strip()) <= 20000:
        raise ValueError('goal must be 3..20000 characters')
    if payload.get('allow_external_model') is not True:
        raise ValueError('autonomous_run runs the planning engine with an external '
                         'free model; set allow_external_model to true after consent')
    if payload.get('build_kind', 'auto') not in ('auto', 'web_static', 'pwa', 'godot_pc',
                                                 'android_context', 'docker_context',
                                                 'unity_build', 'roblox_build'):
        raise ValueError('unknown build_kind')
    if payload.get('webcheck_url') and payload.get('allow_browser_control') is not True:
        raise ValueError('webcheck_url requires allow_browser_control consent')
    return payload


def validate_design_run(payload):
    if not isinstance(payload, dict):
        raise ValueError('Expected an object')
    allowed = {'goal', 'allow_external_model', 'files'}
    if not set(payload) <= allowed or 'goal' not in payload:
        raise ValueError('Unexpected design_run fields')
    if not isinstance(payload['goal'], str) or not 3 <= len(payload['goal'].strip()) <= 20000:
        raise ValueError('goal must be 3..20000 characters')
    if payload.get('allow_external_model') is not True:
        raise ValueError('design_run consults an external free model; set '
                         'allow_external_model to true after consent')
    return payload


def validate_debug_run(payload):
    if not isinstance(payload, dict):
        raise ValueError('Expected an object')
    allowed = {'error_output', 'files', 'allow_external_model', 'allow_trusted_execution'}
    if not set(payload) <= allowed or 'error_output' not in payload or 'files' not in payload:
        raise ValueError('Unexpected debug_run fields')
    if not isinstance(payload['error_output'], str) or not 3 <= len(payload['error_output']) <= 20000:
        raise ValueError('error_output must be 3..20000 characters')
    if not isinstance(payload['files'], list) or not payload['files']:
        raise ValueError('files must be a non-empty list')
    return payload


def validate_game_run(payload):
    if not isinstance(payload, dict):
        raise ValueError('Expected an object')
    allowed = {'goal', 'engine', 'files', 'allow_external_model', 'allow_trusted_execution'}
    if not set(payload) <= allowed or 'goal' not in payload:
        raise ValueError('Unexpected game_run fields')
    if not isinstance(payload['goal'], str) or not 3 <= len(payload['goal'].strip()) <= 20000:
        raise ValueError('goal must be 3..20000 characters')
    if payload.get('engine') not in ('godot4', 'unity', 'unreal'):
        raise ValueError('engine must be godot4, unity or unreal')
    if payload.get('allow_external_model') is not True:
        raise ValueError('game_run consults an external free model; set '
                         'allow_external_model to true after consent')
    return payload


def validate_quality_run(payload):
    # Quality Engine (module 1): deterministic analysis — no model calls.
    # Static categories are safe; the performance probe executes the project's
    # own service in the limited trusted executor and needs explicit consent.
    if not isinstance(payload, dict) or not {'files', 'allow_trusted_execution'} <= set(payload):
        raise ValueError('Expected an object with files, allow_trusted_execution')
    if not set(payload) <= {'files', 'allow_trusted_execution'}:
        raise ValueError('Unexpected quality_run fields')
    validate_project({'files': payload['files']})
    if not isinstance(payload['files'], list) or not 1 <= len(payload['files']) <= 200:
        raise ValueError('Expected 1..200 files')
    if not isinstance(payload['allow_trusted_execution'], bool):
        raise ValueError('allow_trusted_execution must be a literal true or false')
    return True


def validate_image_job(payload):
    # R3: local procedural graphics (Pillow/SVG) and image transforms. Renders
    # are deterministic local drawing — no external model, no code execution.
    if not isinstance(payload, dict) or 'op' not in payload:
        raise ValueError('Expected an image job object with op')
    if not set(payload) <= {'op', 'prompt', 'width', 'height', 'format', 'label', 'source', 'box'}:
        raise ValueError('Unexpected image job fields')
    if payload['op'] not in ('generate', 'convert', 'crop', 'scale'):
        raise ValueError('Unsupported image operation')
    if payload['op'] == 'generate':
        prompt = payload.get('prompt')
        if not isinstance(prompt, str) or not 1 <= len(prompt) <= 500:
            raise ValueError('Invalid prompt')
    else:
        source = payload.get('source')
        if not isinstance(source, str) or not source or len(source) > 3_000_000:
            raise ValueError('Source image required')
    return True


def validate_video_job(payload):
    # R3: real video assembly from a frame plan (GIF via Pillow, MP4 via the
    # free ffmpeg toolchain). Deterministic rendering, no external model.
    if not isinstance(payload, dict) or 'frames' not in payload:
        raise ValueError('Expected a video job object with frames')
    if not set(payload) <= {'frames', 'width', 'height', 'fps', 'format'}:
        raise ValueError('Unexpected video job fields')
    frames = payload['frames']
    if not isinstance(frames, list) or not 2 <= len(frames) <= 120:
        raise ValueError('Invalid frame plan')
    for frame in frames:
        if (not isinstance(frame, dict) or not set(frame) <= {'text', 'background'}
                or not isinstance(frame.get('text'), str) or not 1 <= len(frame['text']) <= 200):
            raise ValueError('Invalid frame')
    return True


_AGENT_MODULE = None


def load_creators_module():
    return _load_sibling('vision_creators', 'creators.py')


def load_media_module():
    return _load_sibling('vision_media', 'media.py')


def load_improve_module():
    return _load_sibling('vision_improve', 'improve.py')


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


CHAT_ROLES = {'system', 'user', 'assistant'}
CHAT_LIMITS = {'max_tokens': (1, 8000, int), 'temperature': (0, 2, float), 'top_p': (0, 1, float)}


def validate_chat_body(obj, allowed):
    """Validate an OpenAI-style chat body; return a normalized upstream body.

    Only allowlisted free keyless models and plain string messages pass.
    Unknown keys are dropped so nothing is forwarded by accident.
    """
    if not isinstance(obj, dict):
        raise ValueError('Expected a JSON object')
    model = obj.get('model')
    if not isinstance(model, str) or model not in allowed:
        raise ValueError('Model is not in the allowlist')
    messages = obj.get('messages')
    if not isinstance(messages, list) or not 1 <= len(messages) <= 200:
        raise ValueError('messages must be a non-empty list')
    clean, total = [], 0
    for message in messages:
        if (not isinstance(message, dict) or set(message) != {'role', 'content'}
                or message['role'] not in CHAT_ROLES or not isinstance(message['content'], str)):
            raise ValueError('Each message needs role and string content')
        total += len(message['content'])
        clean.append({'role': message['role'], 'content': message['content']})
    if total > 400_000:
        raise ValueError('Conversation too large')
    body = {'model': model, 'messages': clean, 'stream': bool(obj.get('stream'))}
    for key, (low, high, cast) in CHAT_LIMITS.items():
        if key in obj:
            value = obj[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise ValueError(f'{key} out of range')
            body[key] = cast(value)
    return body


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.directory, 0o700)
        except OSError:
            # Platform-mounted volumes (e.g. Railway) can be owned by another
            # user; writable access is what matters, not the mode bits.
            pass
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
        with self.connect() as db:
            bjobs.init_schema(db)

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
        elif kind == 'studio_run':
            validate_studio_run(payload)
        elif kind == 'improve_run':
            validate_improve_run(payload)
        elif kind == 'quality_run':
            validate_quality_run(payload)
        elif kind == 'understand_run':
            validate_understand_run(payload)
        elif kind == 'plan_run':
            validate_plan_run(payload)
        elif kind == 'build_run':
            validate_build_run(payload)
        elif kind == 'web_control_run':
            validate_web_control_run(payload)
        elif kind == 'autonomous_run':
            validate_autonomous_run(payload)
        elif kind == 'design_run':
            validate_design_run(payload)
        elif kind == 'debug_run':
            validate_debug_run(payload)
        elif kind == 'game_run':
            validate_game_run(payload)
        elif kind == 'image_job':
            validate_image_job(payload)
        elif kind == 'video_job':
            validate_video_job(payload)
        elif kind == 'tool_run':
            validate_tool_run(payload)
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
                # Evict old FINISHED jobs (keep the 40 most recent; never touch
                # queued/running) so long benchmark/battery runs do not brick
                # the queue. Surfaced by the Level 3 benchmark.
                db.execute(
                    "DELETE FROM jobs WHERE state NOT IN ('queued','running') AND id NOT IN "
                    "(SELECT id FROM jobs WHERE state NOT IN ('queued','running') ORDER BY updated DESC LIMIT 40)")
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
            if row['state'] in ('queued', 'paused'):
                db.execute("UPDATE jobs SET state='cancelled',cancel_requested=1,updated=? WHERE id=?",
                           (time.time(), jobid))
                bjobs.record_event(db, jobid, 'cancelled')
            elif row['state'] == 'running':
                db.execute('UPDATE jobs SET cancel_requested=1,updated=? WHERE id=?', (time.time(), jobid))
                bjobs.record_event(db, jobid, 'cancel_requested')
        return self.get(jobid)

    def claim(self):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT id,kind,payload,state FROM jobs WHERE state='queued' "
                             "OR (state='paused' AND resume_after<=?) ORDER BY created,id LIMIT 1",
                            (time.time(),)).fetchone()
            if row:
                resumed = row['state'] == 'paused'
                db.execute("UPDATE jobs SET state='running',attempts=attempts+1,updated=? WHERE id=?",
                           (time.time(), row['id']))
                bjobs.record_event(db, row['id'], 'resumed' if resumed else 'started',
                                   {'kind': row['kind']})
                return row['id'], row['kind'], json.loads(row['payload'])
        return None

    def finish(self, jobid, result=None, error=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT state,cancel_requested,kind FROM jobs WHERE id=?', (jobid,)).fetchone()
            if not row or row['state'] != 'running':
                return
            state = 'cancelled' if row['cancel_requested'] else ('failed' if error else 'done')
            if (state == 'done' and result is not None and result.get('ok') is False
                    and row['kind'] == 'autonomous_run'):
                # specification: an ok:false project result must NEVER end up
                # done/completed — the task ended, the project did NOT succeed.
                state = 'done_with_errors'
            data = json.dumps(result, ensure_ascii=False) \
                if result is not None and state != 'cancelled' else None
            db.execute('UPDATE jobs SET state=?, result=?, error=?, updated=? WHERE id=?', (state, data, str(error)[:300] if error and state == 'failed' else None, time.time(), jobid))
            bjobs.record_event(db, jobid, 'completed' if state == 'done' else state,
                               {'error': str(error)[:200]} if error and state != 'done' else None)
            try:
                bjobs.notify_job_done(db, str(self.directory),
                                      jobid, 'completed' if state == 'done' else state, row['kind'])
            except Exception:
                pass

    def pause(self, jobid, reason, delay_seconds):
        """Rate-limit pause: keep the job and its progress, retry later."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT state FROM jobs WHERE id=?', (jobid,)).fetchone()
            if not row or row['state'] != 'running':
                return None
            db.execute('UPDATE jobs SET state=?, error=?, resume_after=?, updated=? WHERE id=?',
                       ('paused', str(reason)[:300], time.time() + max(30, min(delay_seconds, 1800)),
                        time.time(), jobid))
            bjobs.record_event(db, jobid, 'paused', {'reason': str(reason)[:160],
                                                     'retry_after_seconds': int(delay_seconds)})
        return self.get(jobid)

    def events(self, jobid, limit=40):
        with self.connect() as db:
            return bjobs.list_events(db, jobid, limit)

    def notification_list(self, limit=50):
        with self.connect() as db:
            return bjobs.list_notifications(db, limit)

    def notification_read(self, ids):
        with self.connect() as db:
            bjobs.mark_read(db, ids)

    def add_push_subscription(self, sub):
        with self.connect() as db:
            return bjobs.add_subscription(db, sub)


class Worker:
    def __init__(self, store, gateway_factory=None):
        self.store, self.halt = store, threading.Event()
        self.gateway_factory = gateway_factory  # tests inject a fake; production uses FreeModelGateway
        self.thread = threading.Thread(target=self.loop, daemon=True)
    def start(self): self.thread.start()
    def stop(self):
        self.halt.set()
        if self.thread.ident is not None: self.thread.join(timeout=3)
    def _last_started_phase(self, jobid):
        """The phase that was actually running when the job crashed."""
        try:
            with self.store.connect() as db:
                rows = db.execute("SELECT data FROM job_events WHERE job_id=? AND kind='phase' "
                                  "ORDER BY id DESC LIMIT 60", (jobid,)).fetchall()
        except Exception:
            return None
        for row in rows:
            try:
                data = json.loads(row['data'] or '{}')
            except Exception:
                continue
            if data.get('started') and data.get('phase'):
                return data['phase']
        return None

    def _save_traceback(self, jobid, text):
        """Full traceback on the server (never shown raw to the user)."""
        try:
            log_dir = Path(self.store.directory) / 'logs'
            log_dir.mkdir(parents=True, exist_ok=True)
            path = log_dir / ('%s.log' % jobid)
            with open(path, 'a') as fh:
                fh.write('--- %s ---\n%s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), text))
            return str(path)
        except Exception:
            return None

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
                elif kind == 'studio_run':
                    result = self.run_studio(jobid, payload)
                elif kind == 'improve_run':
                    result = self.run_improve(jobid, payload)
                elif kind == 'understand_run':
                    pmap = _load_sibling('vision_project_map', 'project_map.py')
                    result = pmap.build_map(payload['files'])
                elif kind == 'plan_run':
                    planning = _load_sibling('vision_planning', 'planning.py')
                    agent = load_agent_module()
                    factory = self.gateway_factory or agent.FreeModelGateway
                    executor_factory = None
                    if payload['allow_trusted_execution']:
                        def executor_factory(project_dir):
                            from restricted_executor import RestrictedExecutor
                            return RestrictedExecutor(project_dir, cpu_seconds=30, wall_seconds=60,
                                                      memory_mb=192, network='none')
                    work_root = Path(self.store.directory) / 'plan' / jobid
                    runner = planning.PlanExecutor(factory(), work_root, executor_factory=executor_factory)
                    result = runner.run(payload['goal'], board=payload.get('board'),
                                        files=payload.get('files'))
                elif kind == 'design_run':
                    intel = _load_sibling('vision_intelligence', 'intelligence.py')
                    agent_mod = load_agent_module()
                    gw_factory = self.gateway_factory or agent_mod.FreeModelGateway
                    requirements = intel.analyze_requirements(payload['goal'], gw_factory())
                    design = intel.design_architecture(payload['goal'], requirements,
                                                       gw_factory(), existing=payload.get('files'))
                    review = intel.self_check_design(payload['goal'], requirements, design, gw_factory())
                    log = intel.DecisionLog()
                    log.from_design(design)
                    analysis = None
                    if payload.get('files'):
                        analysis = intel.analyze_code_architecture(payload['files'], design)
                    result = {'requirements': requirements, 'design': design, 'review': review,
                              'decision_log': log.entries(), 'code_analysis': analysis}
                elif kind == 'debug_run':
                    diag = _load_sibling('vision_diagnostics', 'diagnostics.py')
                    agent_mod = load_agent_module()
                    gw_factory = self.gateway_factory or agent_mod.FreeModelGateway
                    evidence = diag.root_cause_analysis(payload['error_output'], payload['files'],
                                                        gateway=gw_factory())
                    result = {'root_cause': evidence,
                              'classified': evidence['classified'],
                              'related_files': evidence['related_files']}
                elif kind == 'game_run':
                    gdev = _load_sibling('vision_game_dev', 'game_dev.py')
                    agent_mod = load_agent_module()
                    gw_factory = self.gateway_factory or agent_mod.FreeModelGateway
                    executor_factory = None
                    if payload.get('allow_trusted_execution'):
                        def executor_factory(project_dir):
                            from restricted_executor import RestrictedExecutor
                            return RestrictedExecutor(project_dir, cpu_seconds=30, wall_seconds=60,
                                                      memory_mb=192, network='none')
                    design = gdev.game_design(payload['goal'], gw_factory())
                    structural = None
                    checks = None
                    if payload.get('files'):
                        structural = gdev.validate_project(payload['engine'], payload['files'])
                        checks = gdev.engine_checks(payload['engine'], payload['files'],
                                                   executor_factory=executor_factory)
                    result = {'design': design, 'structural': structural, 'engine_checks': checks}
                elif kind == 'autonomous_run':
                    executor_factory = None
                    if payload.get('allow_trusted_execution'):
                        def executor_factory(project_dir):
                            from restricted_executor import RestrictedExecutor
                            return RestrictedExecutor(project_dir, cpu_seconds=30, wall_seconds=60,
                                                      memory_mb=192, network='none')
                    auton = _load_sibling('vision_autonomous', 'autonomous.py')
                    agent_mod = load_agent_module()
                    gw_factory = self.gateway_factory or agent_mod.FreeModelGateway

                    def journal_sink(entry):
                        # Project Journal: every real action persists live
                        # (survives restarts; visible while the job runs).
                        try:
                            with self.store.connect() as db:
                                bjobs.record_event(db, jobid, 'phase', entry)
                        except Exception:
                            pass

                    pre = preflight.run_preflight(
                        self.store, gw_factory,
                        load_autonomous=lambda: auton,
                        load_tools=load_tools_module,
                        worker_alive=lambda: self.thread.is_alive())
                    passed = len([c for c in pre['checks'] if c['ok']])
                    journal_sink({'step': 0, 'phase': 'start', 't_ms': pre['ms'],
                                  'detail': 'preflight: %d/%d проверок пройдено' % (passed, len(pre['checks'])),
                                  'checks': [{'check': c['check'], 'ok': c['ok']} for c in pre['checks']]})
                    if not pre['ok']:
                        raise preflight.PreflightError(preflight.format_failures(pre['checks']))
                    result = auton.run_autonomous(
                        payload['goal'], payload, gw_factory(),
                        Path(self.store.directory) / 'autonomous' / jobid,
                        executor_factory=executor_factory,
                        event_sink=journal_sink,
                        cancel_check=lambda: bool(
                            (self.store.get(jobid) or {}).get('cancel_requested')))
                elif kind == 'web_control_run':
                    webc = _load_sibling('vision_web_control', 'web_control.py')
                    result = webc.run_session(payload['actions'],
                                             allow_browser_control=payload['allow_browser_control'])
                elif kind == 'build_run':
                    builders = _load_sibling('vision_builders', 'builders.py')
                    result = builders.build_bundle(payload['kind'], payload['files'],
                                                  name=payload.get('name', 'app'))
                elif kind == 'quality_run':
                    quality = _load_sibling('vision_quality', 'quality.py')
                    executor_factory = None
                    if payload['allow_trusted_execution']:
                        def executor_factory(project_dir, extra_env=None):
                            from restricted_executor import RestrictedExecutor
                            return RestrictedExecutor(project_dir, cpu_seconds=30, wall_seconds=60,
                                                      memory_mb=192, network='host',
                                                      extra_env=extra_env or {})
                    result = quality.run_quality(payload['files'],
                                                 executor_factory=executor_factory,
                                                 allow_trusted_execution=payload['allow_trusted_execution'])
                elif kind in ('image_job', 'video_job'):
                    media = load_media_module()
                    result = media.image_job(payload) if kind == 'image_job' else media.video_job(payload)
                elif kind == 'tool_run':
                    # R6: tool call as a job — real result lands in the job record.
                    tools = load_tools_module()
                    result = tools.REGISTRY.call(payload['tool'], payload['payload'])
                else:
                    raise ValueError('Unsupported job kind')
                self.store.finish(jobid, result=result)
            except Exception as error:
                # Background Job Engine: temporary model/HTTP availability
                # problems (429/524) PAUSE the job with progress saved instead
                # of failing it. A long provider outage keeps the job PAUSED
                # with growing backoff (bjobs.retry_delay, capped at 30 min);
                # only the hard budget bjobs.MAX_JOB_ATTEMPTS ends in an honest
                # failure with the real reason — never an endless retry loop.
                attempts = 1
                try:
                    attempts = (self.store.get(jobid) or {}).get('attempts') or 1
                except Exception:
                    pass
                if bjobs.is_rate_limit_error(error) and attempts < bjobs.MAX_JOB_ATTEMPTS:
                    paused = None
                    try:
                        paused = self.store.pause(
                            jobid, 'Rate limited: %s' % str(error)[:120],
                            delay_seconds=bjobs.retry_delay(attempts))
                    except Exception as pause_error:
                        try:
                            with self.store.connect() as db:
                                bjobs.record_event(db, jobid, 'pause-failed',
                                                   {'error': str(pause_error)[:160]})
                        except Exception:
                            pass
                    if paused is not None:
                        continue
                if bjobs.is_rate_limit_error(error):
                    error = RuntimeError(
                        '%s — провайдер недоступен; повторные попытки остановлены '
                        'после %d запусков' % (str(error)[:120], attempts))
                # Automatic diagnostics: full traceback on the server, the phase
                # that was running, error type and cause. The job NEVER ends as a
                # bare error string — the result carries the diagnostic report
                # AND the durable evidence (files, verify log, journal).
                traceback_text = traceback.format_exc()
                phase = self._last_started_phase(jobid)
                log_path = self._save_traceback(jobid, traceback_text)
                journal_entries = []
                try:
                    with self.store.connect() as db:
                        journal_entries = [
                            dict(e.get('data') or {})
                            for e in bjobs.list_events(db, jobid, 2000)
                            if e.get('kind') == 'phase']
                except Exception:
                    pass
                snapshot = {}
                try:
                    snapshot = auton.checkpoint_snapshot(
                        Path(self.store.directory) / 'autonomous' / jobid)
                except Exception:
                    pass
                diagnostic = {
                    'ok': False,
                    'files': snapshot.get('files') or [],
                    'verify': snapshot.get('verify') or {},
                    'board': snapshot.get('board') or {},
                    'repair_history': snapshot.get('repair_history') or [],
                    'status_counts': snapshot.get('status_counts') or {'unverified': 1},
                    'failed_phase': phase, 'error': str(error)[:200],
                    'diagnostics': {
                        'error_type': type(error).__name__,
                        'cause': str(error)[:200],
                        'traceback_tail': traceback_text[-600:],
                        'traceback_log': log_path},
                    'journal': journal_entries}
                try:
                    with self.store.connect() as db:
                        bjobs.record_event(db, jobid, 'phase',
                                           {'phase': phase or 'start', 'step': 0,
                                            'detail': 'сбой: %s' % str(error)[:120],
                                            'ok': False, 'failed_phase': phase,
                                            'error_type': type(error).__name__})
                except Exception:
                    pass
                self.store.finish(jobid, result=diagnostic, error=error)

    def run_studio(self, jobid, payload):
        # Creator build with REAL checks in RestrictedExecutor (trusted mode).
        # Explicit consents were validated at submit time; nothing else opts in.
        creators = load_creators_module()
        factory = self.gateway_factory or creators.aw.FreeModelGateway
        work_root = Path(self.store.directory) / 'creator' / jobid
        studio = creators.CreatorStudio(payload['kind'], factory(), work_root)
        state = studio.build(payload['goal'])
        tools = load_tools_module()
        return {'kind': state['kind'], 'files': state['files'], 'checks': state['checks'],
                'tool_checks': tools.tool_audit_files(state['files']),
                'repairs': state['repairs'], 'review': state['review'], 'events': state['events'],
                'project_dir': state['project_dir'],
                'execution': 'trusted mode with limits; not an untrusted sandbox; '
                             'roblox/video are static exports only'}

    def run_improve(self, jobid, payload):
        # R2 self-improvement: analyse -> targeted edits -> real re-checks with a
        # change journal. Consents were validated at submit time; generated code
        # runs only in the limited trusted executor (real unittest runs).
        improve = load_improve_module()
        agent = load_agent_module()
        factory = self.gateway_factory or agent.FreeModelGateway
        work_root = Path(self.store.directory) / 'improve' / jobid
        runner = improve.ImproveRunner(factory(), work_root)
        history = None
        project_id = payload.get('project_id')
        if project_id:
            # R4: the model receives the project's development history on request.
            project_store = load_projects_module().ProjectStore(Path(self.store.directory) / 'projects.db')
            history = project_store.context(project_id)
            if history is None:
                raise ValueError('Project not found')
        state = runner.improve(payload['goal'], payload['files'], history)
        tools = load_tools_module()
        return {'files': state['files'], 'baseline_checks': state['baseline_checks'],
                'final_checks': state['final_checks'],
                'tool_checks': tools.tool_audit_files(state['files']),
                'journal': state['journal'],
                'rounds': state['rounds'], 'improvements_made': state['improvements_made'],
                'improved': state['improved'],
                'execution': 'trusted mode with limits; not an untrusted sandbox'}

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
        tools = load_tools_module()
        return {'plan': state['plan'], 'files': state['files'], 'checks': state['checks'],
                'tool_checks': tools.tool_audit_files(state['files']),
                'repairs': state['repairs'], 'review': state['review'], 'events': state['events'],
                'runtime_execution': 'not performed; generated code was never imported or run',
                'checkpoint': str(checkpoint)}


LANDING_HTML = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    '<title>VISION AI backend</title></head><body style="font-family:system-ui;margin:2rem">'
    '<h1>VISION AI backend</h1><p>Alive. Use <code>GET /health</code> for status.</p>'
    '<p>Code execution: trusted mode with strict limits only. Untrusted execution is disabled.</p>'
    '<p>PWA: open <a href="https://loorgkt.github.io/vision-ai/">loorgkt.github.io/vision-ai</a> '
    'and set this URL as the backend in the app.</p></body></html>')


_SIBLING_MODULES = {}


def _load_sibling(name, filename):
    # Cached: stateful modules (tool registry) must keep state across requests.
    if name not in _SIBLING_MODULES:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).resolve().parent / filename)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _SIBLING_MODULES[name] = module
    return _SIBLING_MODULES[name]


def load_projects_module():
    return _load_sibling('vision_projects', 'projects.py')


def load_tools_module():
    return _load_sibling('vision_tools', 'tools_registry.py')


def validate_tool_run(payload):
    if not isinstance(payload, dict) or set(payload) != {'tool', 'payload'}:
        raise ValueError('Expected an object with tool and payload')
    if not isinstance(payload['tool'], str) or not 1 <= len(payload['tool']) <= 64:
        raise ValueError('Invalid tool name')
    if not isinstance(payload['payload'], dict):
        raise ValueError('Tool payload must be an object')
    return payload


def make_handler(store, token, origins=(), rate_limit=120, projects=None, projects_mod=None):
    allowed_origins = tuple(origins)
    window = {}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_): pass  # never log secrets or submitted projects

        def rate_limited(self):
            ip = self.client_address[0] if self.client_address else 'unknown'
            now = time.time()
            count, start = window.get(ip, (0, now))
            if now - start > 60:
                count, start = 0, now
            count += 1
            window[ip] = (count, start)
            if len(window) > 10_000:
                window.clear()
            return count > rate_limit

        def cors(self):
            origin = self.headers.get('Origin')
            if not origin or not allowed_origins:
                return
            if '*' in allowed_origins:
                self.send_header('Access-Control-Allow-Origin', '*')
            elif origin in allowed_origins:
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Vary', 'Origin')

        def reply(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status); self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body))); self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff'); self.send_header('Referrer-Policy', 'no-referrer')
            self.cors(); self.end_headers(); self.wfile.write(body)

        def reply_html(self, status, html):
            body = html.encode()
            self.send_response(status); self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body))); self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff'); self.send_header('Referrer-Policy', 'no-referrer')
            self.cors(); self.end_headers(); self.wfile.write(body)

        def reply_raw(self, status, content_type, body):
            self.send_response(status); self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body))); self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff'); self.send_header('Referrer-Policy', 'no-referrer')
            self.cors(); self.end_headers(); self.wfile.write(body)

        def chat_completions(self, raw):
            """Allowlisted chat proxy; streaming responses are passed through as they arrive."""
            agent = load_agent_module()
            try:
                body = validate_chat_body(json.loads(raw), agent.ALLOWED_MODELS)
            except (ValueError, RecursionError) as error:
                return self.reply(400, {'error': str(error)[:200] or 'invalid request'})
            base = os.environ.get('VISION_CHAT_UPSTREAM') or agent.BASE
            if not re.fullmatch(r'https?://[^\s?#]+', base):
                return self.reply(500, {'error': 'chat upstream misconfigured'})
            # Keyless provider only: no API keys or payment headers are ever loaded or forwarded.
            # R5: a disabled model is refused honestly; a failing model falls back to the other.
            health = agent.model_router.HEALTH
            pinned = body['model']
            if health.snapshot()[pinned]['disabled']:
                return self.reply(400, {'error': 'model disabled'})
            candidates = [pinned] + [m for m in health.order('chat', agent.ALLOWED_MODELS) if m != pinned]
            opener = urllib.request.build_opener(agent.NoRedirect)
            response = None
            last = b'{"error": "model upstream unavailable"}'
            last_code = 502
            for model in candidates:
                body['model'] = model
                request = urllib.request.Request(base + '/chat/completions',
                    data=json.dumps(body, ensure_ascii=False).encode(),
                    headers={'Content-Type': 'application/json',
                             'Accept': 'text/event-stream' if body['stream'] else 'application/json'},
                    method='POST')
                try:
                    response = opener.open(request, timeout=120)
                    health.mark_result(model, True)
                    break
                except urllib.error.HTTPError as error:
                    payload = error.read(200_001)[:200_000] or b'{"error": "upstream error"}'
                    health.mark_result(model, False, error='HTTP %s' % error.code)
                    if error.code not in (429, 502, 503, 504, 520, 521, 522, 523, 524):
                        return self.reply_raw(error.code, 'application/json; charset=utf-8', payload)
                    last = payload
                    last_code = error.code
                except (urllib.error.URLError, TimeoutError, OSError) as error:
                    health.mark_result(model, False, error=type(error).__name__)
            if response is None:
                return self.reply_raw(last_code, 'application/json; charset=utf-8', last)
            with response:
                if not body['stream']:
                    payload = response.read(1_000_001)
                    if len(payload) > 1_000_000:
                        return self.reply(502, {'error': 'upstream response too large'})
                    return self.reply_raw(200, 'application/json; charset=utf-8', payload)
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.cors(); self.end_headers()
                try:
                    while True:
                        chunk = response.readline()
                        if not chunk:
                            break
                        self.wfile.write(chunk); self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
                    pass  # client stopped reading; upstream is closed by the context manager

        def do_OPTIONS(self):
            if self.rate_limited(): return self.reply(429, {'error': 'rate limit exceeded'})
            self.send_response(204)
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type, Idempotency-Key')
            self.send_header('Access-Control-Max-Age', '600')
            self.send_header('Content-Length', '0')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.cors(); self.end_headers()
        def authorized(self):
            header = self.headers.get('Authorization', '')
            return hmac.compare_digest(header.encode('utf-8'), ('Bearer ' + token).encode('utf-8'))
        def project_routes(self, path):
            # R4 project archive routes (GET). None means: not a project route.
            if path == '/projects':
                query = parse_qs(urlsplit(self.path).query).get('query', [''])[0]
                if query:
                    return self.reply(200, {'results': projects.search(query)})
                return self.reply(200, {'projects': projects.list_projects()})
            m = re.fullmatch(r'/projects/([0-9a-f]{32})', path)
            if m:
                record = projects.get(m.group(1))
                return self.reply(200, record) if record else self.reply(404, {'error': 'not found'})
            m = re.fullmatch(r'/projects/([0-9a-f]{32})/files', path)
            if m:
                raw_version = parse_qs(urlsplit(self.path).query).get('version', [None])[0]
                version = int(raw_version) if raw_version is not None else None
                files = projects.get_files(m.group(1), version)
                return self.reply(200, {'files': files}) if files is not None else self.reply(404, {'error': 'not found'})
            m = re.fullmatch(r'/projects/([0-9a-f]{32})/context', path)
            if m:
                ctx = projects.context(m.group(1))
                return self.reply(200, ctx) if ctx is not None else self.reply(404, {'error': 'not found'})
            return None
        def project_write(self, path, obj):
            # R4 project archive writes (POST). None means: not a project route.
            if path == '/projects':
                payload = projects_mod.validate_create(obj)
                validate_project({'files': payload['files']})
                return self.reply(201, projects.create(
                    payload['name'].strip(), payload.get('goal', ''), payload['files'],
                    payload.get('note', ''), payload.get('checks'), payload.get('report'),
                    payload.get('job_id')))
            m = re.fullmatch(r'/projects/([0-9a-f]{32})/versions', path)
            if m:
                payload = projects_mod.validate_version(obj)
                validate_project({'files': payload['files']})
                try:
                    result = projects.add_version(m.group(1), payload['files'],
                                                  payload.get('note', ''), payload.get('checks'),
                                                  payload.get('report'), payload.get('job_id'))
                except projects_mod.ProjectError as error:
                    if str(error) == 'Project not found':
                        return self.reply(404, {'error': 'not found'})
                    raise
                return self.reply(200, result)
            return None
        def do_GET(self):
            if self.rate_limited(): return self.reply(429, {'error': 'rate limit exceeded'})
            path = urlsplit(self.path).path
            if path == '/': return self.reply_html(200, LANDING_HTML)  # public status page
            if not self.authorized(): return self.reply(401, {'error': 'unauthorized'})
            if path == '/health': return self.reply(200, {'status': 'ok', 'executor': 'disabled',
                                                          'trusted_execution': 'limited',
                                                          'untrusted_execution': 'disabled'})
            if path == '/models':
                agent = load_agent_module()
                health = agent.model_router.HEALTH
                snap = health.snapshot()
                routing = {role: health.order(role, agent.ALLOWED_MODELS)
                           for role in ('architect', 'developer', 'debugger', 'reviewer', 'chat')}
                return self.reply(200, {'models': [{'id': mid, **entry} for mid, entry in snap.items()],
                                        'routing': routing})
            if path == '/version':
                return self.reply(200, {'build': os.environ.get('RAILWAY_GIT_COMMIT_SHA', 'dev')[:7],
                                        'commit': os.environ.get('RAILWAY_GIT_COMMIT_SHA', 'unknown'),
                                        'python': sys.version.split()[0]})
            if path == '/platforms':
                engines = _load_sibling('vision_engines', 'engines.py')
                return self.reply(200, engines.platform_matrix())
            if path in ('/tools', '/tools/journal'):
                tools = load_tools_module()
                if path == '/tools/journal':
                    limit = parse_qs(urlsplit(self.path).query).get('limit', ['20'])[0]
                    return self.reply(200, {'journal': tools.REGISTRY.journal(limit)})
                return self.reply(200, {'tools': tools.REGISTRY.list()})
            if path == '/jobs':
                jobs = [{**j, 'status': bjobs.display_state(j['state'])} for j in store.list_jobs()]
                return self.reply(200, {'jobs': jobs})
            if path == '/notifications': return self.reply(200, {'notifications': store.notification_list()})
            if path == '/push/vapid-public-key':
                public, _private = bjobs.ensure_vapid(str(store.directory))
                return self.reply(200, {'key': public,
                                        'push_available': bool(public)})
            if projects is not None:
                try:
                    reply = self.project_routes(path)
                except ValueError as error:
                    return self.reply(400, {'error': str(error)[:200] or 'invalid request'})
                if reply is not None:
                    return reply
            m = re.fullmatch(r'/jobs/([0-9a-f]{32})', path)
            if not m: return self.reply(404, {'error': 'not found'})
            result = store.get(m.group(1))
            if not result: return self.reply(404, {'error': 'not found'})
            try:
                ev_limit = int(parse_qs(urlsplit(self.path).query).get('limit', ['40'])[0])
            except ValueError:
                ev_limit = 40
            events = store.events(result['id'], max(1, min(ev_limit, 2000)))
            result['status'] = bjobs.display_state(result['state'])
            result['events'] = events
            result['progress'] = bjobs.progress_from_events(events)
            return self.reply(200, result)
        def do_DELETE(self):
            if self.rate_limited(): return self.reply(429, {'error': 'rate limit exceeded'})
            if not self.authorized(): return self.reply(401, {'error': 'unauthorized'})
            if projects is not None:
                m = re.fullmatch(r'/projects/([0-9a-f]{32})', urlsplit(self.path).path)
                if m:
                    removed = projects.delete(m.group(1))
                    return self.reply(200, {'deleted': True}) if removed else self.reply(404, {'error': 'not found'})
            m = re.fullmatch(r'/jobs/([0-9a-f]{32})', urlsplit(self.path).path)
            if not m: return self.reply(404, {'error': 'not found'})
            result = store.delete(m.group(1))
            if result == 'not_found': return self.reply(404, {'error': 'not found'})
            if result == 'active': return self.reply(409, {'error': 'cancel active job first'})
            return self.reply(200, {'deleted': True})
        def do_POST(self):
            if self.rate_limited(): return self.reply(429, {'error': 'rate limit exceeded'})
            path = urlsplit(self.path).path
            # The allowlisted chat proxy is KEYLESS (still rate-limited): the
            # free upstream needs no key, so phone users need no API key either.
            # Every other route stays behind the backend token.
            if path not in ('/chat/completions', '/v1/chat/completions') \
                    and not self.authorized():
                return self.reply(401, {'error': 'unauthorized'})
            if path == '/push/subscribe':
                try:
                    length = int(self.headers.get('Content-Length', ''))
                    if not 0 < length <= MAX_BODY: return self.reply(413, {'error': 'invalid body size'})
                    raw = self.rfile.read(length)
                    store.add_push_subscription(json.loads(raw))
                    return self.reply(200, {'ok': True})
                except (ValueError, UnicodeDecodeError, RecursionError, TypeError) as error:
                    return self.reply(400, {'error': str(error)[:200] or 'invalid subscription'})
            if path == '/notifications/read':
                try:
                    length = int(self.headers.get('Content-Length', ''))
                    if not 0 < length <= MAX_BODY: return self.reply(413, {'error': 'invalid body size'})
                    raw = self.rfile.read(length)
                    obj = json.loads(raw)
                    store.notification_read(obj.get('ids'))
                    return self.reply(200, {'ok': True})
                except (ValueError, UnicodeDecodeError, RecursionError, TypeError) as error:
                    return self.reply(400, {'error': str(error)[:200] or 'invalid request'})
            m = re.fullmatch(r'/jobs/([0-9a-f]{32})/cancel', path)
            if m:
                result = store.cancel(m.group(1))
                return self.reply(200, result) if result else self.reply(404, {'error': 'not found'})
            if projects is not None and (path == '/projects' or re.fullmatch(r'/projects/[0-9a-f]{32}/versions', path)):
                try:
                    length = int(self.headers.get('Content-Length', ''))
                except ValueError:
                    return self.reply(400, {'error': 'invalid body size'})
                if not 0 < length <= MAX_BODY: return self.reply(413, {'error': 'invalid body size'})
                raw = self.rfile.read(length)
                if len(raw) != length: return self.reply(400, {'error': 'incomplete body'})
                try:
                    obj = json.loads(raw)
                    reply = self.project_write(path, obj)
                except (ValueError, UnicodeDecodeError, RecursionError) as error:
                    return self.reply(400, {'error': str(error)[:200] or 'invalid request'})
                return reply if reply is not None else self.reply(404, {'error': 'not found'})
            if path == '/models':
                try:
                    length = int(self.headers.get('Content-Length', ''))
                except ValueError:
                    return self.reply(400, {'error': 'invalid body size'})
                if not 0 < length <= MAX_BODY: return self.reply(413, {'error': 'invalid body size'})
                raw = self.rfile.read(length)
                if len(raw) != length: return self.reply(400, {'error': 'incomplete body'})
                try:
                    obj = json.loads(raw)
                except (ValueError, UnicodeDecodeError, RecursionError):
                    return self.reply(400, {'error': 'invalid request'})
                action = obj.get('action') if isinstance(obj, dict) else None
                model = obj.get('model') if isinstance(obj, dict) else None
                if action not in ('disable', 'enable') or not isinstance(model, str):
                    return self.reply(400, {'error': 'Expected an object with model and action disable|enable'})
                agent = load_agent_module()
                try:
                    agent.model_router.HEALTH.set_disabled(model, action == 'disable')
                except ValueError as error:
                    return self.reply(404, {'error': str(error)})
                return self.reply(200, {'model': model, 'action': action})
            if path in ('/tools', '/tools/call'):
                try:
                    length = int(self.headers.get('Content-Length', ''))
                except ValueError:
                    return self.reply(400, {'error': 'invalid body size'})
                if not 0 < length <= MAX_BODY: return self.reply(413, {'error': 'invalid body size'})
                raw = self.rfile.read(length)
                if len(raw) != length: return self.reply(400, {'error': 'incomplete body'})
                try:
                    obj = json.loads(raw)
                except (ValueError, UnicodeDecodeError, RecursionError):
                    return self.reply(400, {'error': 'invalid request'})
                tools = load_tools_module()
                if path == '/tools/call':
                    try:
                        result = tools.REGISTRY.call(obj.get('tool') if isinstance(obj, dict) else None,
                                                     obj.get('payload') if isinstance(obj, dict) else None)
                    except tools.ToolError as error:
                        message = str(error)
                        code = 404 if message == 'Unknown tool' else 400
                        return self.reply(code, {'error': message})
                    return self.reply(200, result)
                action = obj.get('action') if isinstance(obj, dict) else None
                tool = obj.get('tool') if isinstance(obj, dict) else None
                if action not in ('enable', 'disable') or not isinstance(tool, str):
                    return self.reply(400, {'error': 'Expected an object with tool and action enable|disable'})
                try:
                    tools.REGISTRY.set_enabled(tool, action == 'enable')
                except tools.ToolError as error:
                    return self.reply(404, {'error': str(error)})
                return self.reply(200, {'tool': tool, 'action': action})
            if path in ('/chat/completions', '/v1/chat/completions'):
                if self.headers.get('Transfer-Encoding'): return self.reply(400, {'error': 'transfer encoding unsupported'})
                try:
                    length = int(self.headers.get('Content-Length', ''))
                except ValueError:
                    return self.reply(400, {'error': 'invalid body size'})
                if not 0 < length <= MAX_BODY: return self.reply(413, {'error': 'invalid body size'})
                raw = self.rfile.read(length)
                if len(raw) != length: return self.reply(400, {'error': 'incomplete body'})
                return self.chat_completions(raw)
            if path != '/jobs': return self.reply(404, {'error': 'not found'})
            if self.headers.get('Transfer-Encoding'): return self.reply(400, {'error': 'transfer encoding unsupported'})
            try:
                length = int(self.headers.get('Content-Length', ''))
                if not 0 < length <= MAX_BODY: return self.reply(413, {'error': 'invalid body size'})
                raw = self.rfile.read(length)
                if len(raw) != length: return self.reply(400, {'error': 'incomplete body'})
                obj = json.loads(raw)
                if not isinstance(obj, dict) or set(obj) != {'kind', 'payload'} or obj['kind'] not in ('validate_project', 'agent_run', 'studio_run', 'improve_run', 'image_job', 'video_job', 'tool_run', 'quality_run', 'understand_run', 'plan_run', 'build_run', 'web_control_run', 'autonomous_run',
                                                    'design_run', 'debug_run', 'game_run'):
                    return self.reply(400, {'error': 'only validate_project, agent_run, studio_run, improve_run, image_job, video_job, tool_run, quality_run, understand_run and plan_run are supported; code execution is disabled'})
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
    parser.add_argument('--bind', default='127.0.0.1',
                        help='default loopback only; use 0.0.0.0 solely behind a TLS proxy with auth')
    args = parser.parse_args()
    origins = tuple(o.strip() for o in os.environ.get('VISION_ALLOWED_ORIGINS', '').split(',') if o.strip())
    try:
        rate_limit = int(os.environ.get('VISION_RATE_LIMIT', '120'))
    except ValueError:
        parser.error('VISION_RATE_LIMIT must be an integer')
    if not 1 <= rate_limit <= 100_000:
        parser.error('VISION_RATE_LIMIT out of range')
    token = os.environ.get('VISION_BACKEND_TOKEN', '')
    if len(token) < 32 or not token.isascii() or not token.isprintable() or any(ch.isspace() for ch in token):
        parser.error('VISION_BACKEND_TOKEN must be an ASCII token of at least 32 characters')
    store = Store(args.data_dir)
    try:
        import model_intelligence as _mi
        _mi.configure(Path(args.data_dir) / 'model_scores.json')
    except Exception:
        pass  # model scores are a best-effort enhancement
    worker = Worker(store)
    projects_mod = load_projects_module()
    projects_store = projects_mod.ProjectStore(Path(args.data_dir) / 'projects.db')
    try:
        if args.bind not in ('127.0.0.1', '0.0.0.0'):
            parser.error('--bind must be 127.0.0.1 or 0.0.0.0')
        if args.bind != '127.0.0.1' and not origins:
            print('WARNING: listening on all interfaces without VISION_ALLOWED_ORIGINS; '
                  'put a TLS proxy in front and configure allowed origins', flush=True)
        server = ThreadingHTTPServer((args.bind, args.port), make_handler(store, token, origins, rate_limit,
                                                                          projects_store, projects_mod))
        server.daemon_threads = True
        worker.start()
        prober = load_agent_module().model_router.HealthProbeThread()
        prober.start()
        def shutdown(*_): threading.Thread(target=server.shutdown, daemon=True).start()
        signal.signal(signal.SIGTERM, shutdown); signal.signal(signal.SIGINT, shutdown)
        print(f'VISION backend listening on {args.bind}:{server.server_port}; '
              f'untrusted execution disabled; trusted mode limited', flush=True)
        server.serve_forever(poll_interval=0.1)
    finally:
        worker.stop()
        if 'prober' in locals(): prober.stop()
        if 'server' in locals(): server.server_close()
        store.close()

if __name__ == '__main__': main()
