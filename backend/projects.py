"""R4: durable project archive with version history and full-text search.

One row per project, one row per version (files snapshot + real checks +
reports + optional originating job id), and an FTS5 index over names, goals,
notes, file paths and file bodies so history is searchable. Everything lives
on the persistent volume, so «create → restart service → continue» works.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path

MAX_NAME = 200
MAX_GOAL = 4000
MAX_NOTE = 1000
MAX_BLOB = 2_000_000
MAX_FTS_BODY = 50_000
ID_RE = re.compile(r'^[0-9a-f]{32}$')


class ProjectError(ValueError):
    pass


def _now():
    return time.time()


def _json_dumps(value, limit):
    if value is None:
        return None
    try:
        text = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ProjectError('Report is not valid JSON') from error
    if len(text) > limit:
        raise ProjectError('Report too large')
    return text


class ProjectStore:
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)
        os.chmod(self.db_path, 0o600)

    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    # ---------- writes ----------
    def create(self, name, goal, files, note='', checks=None, report=None, job_id=None):
        project_id = uuid.uuid4().hex
        now = _now()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT INTO projects(id, name, goal, created, updated) VALUES(?,?,?,?,?)',
                       (project_id, name, goal or '', now, now))
            version = self._insert_version(db, project_id, 1, name, goal or '', files,
                                           note or '', checks, report, job_id, now)
        return {'id': project_id, 'version': version}

    def add_version(self, project_id, files, note='', checks=None, report=None, job_id=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT name, goal FROM projects WHERE id=?', (project_id,)).fetchone()
            if not row:
                raise ProjectError('Project not found')
            nxt = db.execute('SELECT COALESCE(MAX(version), 0) + 1 AS v FROM project_versions '
                             'WHERE project_id=?', (project_id,)).fetchone()['v']
            version = self._insert_version(db, project_id, nxt, row['name'], row['goal'], files,
                                           note or '', checks, report, job_id, _now())
            db.execute('UPDATE projects SET updated=? WHERE id=?', (_now(), project_id))
        return {'version': version}

    def _insert_version(self, db, project_id, version, name, goal, files, note, checks, report, job_id, created):
        paths = '\n'.join(f['path'] for f in files)
        body = '\n'.join(f['content'] for f in files)[:MAX_FTS_BODY]
        files_text = json.dumps(files, ensure_ascii=False)
        if len(files_text) > MAX_BLOB:
            raise ProjectError('Files snapshot too large')
        checks_text = _json_dumps(checks, MAX_BLOB)
        report_text = _json_dumps(report, MAX_BLOB)
        cur = db.execute(
            'INSERT INTO project_versions(project_id, version, note, files, checks, report, job_id, created) '
            'VALUES(?,?,?,?,?,?,?,?)',
            (project_id, version, note, files_text, checks_text, report_text, job_id, created))
        db.execute('INSERT INTO project_fts(rowid, name, goal, note, paths, body) VALUES(?,?,?,?,?,?)',
                   (cur.lastrowid, name, goal, note, paths, body))
        return version

    def delete(self, project_id):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT id FROM projects WHERE id=?', (project_id,)).fetchone()
            if not row:
                return False
            ids = [r['id'] for r in db.execute(
                'SELECT id FROM project_versions WHERE project_id=?', (project_id,)).fetchall()]
            for vid in ids:
                db.execute('DELETE FROM project_fts WHERE rowid=?', (vid,))
            db.execute('DELETE FROM project_versions WHERE project_id=?', (project_id,))
            db.execute('DELETE FROM projects WHERE id=?', (project_id,))
        return True

    # ---------- reads ----------
    def list_projects(self, limit=50):
        rows = self.connect().execute(
            'SELECT p.id, p.name, p.goal, p.created, p.updated, COUNT(v.id) AS versions '
            'FROM projects p LEFT JOIN project_versions v ON v.project_id = p.id '
            'GROUP BY p.id ORDER BY p.updated DESC LIMIT ?', (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    def get(self, project_id, include_latest=True):
        db = self.connect()
        row = db.execute('SELECT * FROM projects WHERE id=?', (project_id,)).fetchone()
        if not row:
            return None
        out = dict(row)
        versions = db.execute(
            'SELECT version, note, job_id, created, checks, LENGTH(files) AS files_bytes '
            'FROM project_versions WHERE project_id=? ORDER BY version', (project_id,)).fetchall()
        out['versions'] = []
        for v in versions:
            checks = json.loads(v['checks']) if v['checks'] else None
            ok = total = 0
            for c in checks or []:
                total += 1
                if isinstance(c, dict) and c.get('ok'):
                    ok += 1
            out['versions'].append({'version': v['version'], 'note': v['note'], 'job_id': v['job_id'],
                                    'created': v['created'], 'files_bytes': v['files_bytes'],
                                    'checks_ok': ok, 'checks_total': total})
        if include_latest:
            latest = db.execute('SELECT files FROM project_versions WHERE project_id=? '
                                'ORDER BY version DESC LIMIT 1', (project_id,)).fetchone()
            out['files'] = json.loads(latest['files']) if latest else []
        return out

    def get_files(self, project_id, version=None):
        db = self.connect()
        if version is None:
            row = db.execute('SELECT files FROM project_versions WHERE project_id=? '
                             'ORDER BY version DESC LIMIT 1', (project_id,)).fetchone()
        else:
            row = db.execute('SELECT files FROM project_versions WHERE project_id=? AND version=?',
                             (project_id, int(version))).fetchone()
        return json.loads(row['files']) if row else None

    def search(self, query, limit=20):
        tokens = [t for t in re.findall(r'[\w.-]+', query or '', flags=re.U) if t][:12]
        if not tokens:
            raise ProjectError('Empty search query')
        match = ' '.join('"%s"' % t.replace('"', '') for t in tokens)
        rows = self.connect().execute(
            'SELECT p.id, p.name, v.version, snippet(project_fts, 4, "[", "]", "…", 12) AS hit '
            'FROM project_fts f JOIN project_versions v ON v.id = f.rowid '
            'JOIN projects p ON p.id = v.project_id '
            'WHERE project_fts MATCH ? ORDER BY rank LIMIT ?', (match, int(limit))).fetchall()
        return [dict(r) for r in rows]

    def context(self, project_id):
        """Model-facing development context: history, latest files, checks."""
        record = self.get(project_id)
        if not record:
            return None
        latest = self.connect().execute(
            'SELECT note, checks, report, job_id, files, version FROM project_versions '
            'WHERE project_id=? ORDER BY version DESC LIMIT 1', (project_id,)).fetchone()
        checks = json.loads(latest['checks']) if latest and latest['checks'] else None
        report = json.loads(latest['report']) if latest and latest['report'] else None
        return {'id': record['id'], 'name': record['name'], 'goal': record['goal'],
                'created': record['created'], 'updated': record['updated'],
                'versions': record['versions'],
                'latest': {'version': latest['version'] if latest else 0,
                           'note': latest['note'] if latest else '',
                           'job_id': latest['job_id'] if latest else None,
                           'files': json.loads(latest['files']) if latest else [],
                           'checks': checks, 'report': report}}


SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
    id TEXT PRIMARY KEY, name TEXT NOT NULL, goal TEXT NOT NULL DEFAULT '',
    created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS project_versions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL, version INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '',
    files TEXT NOT NULL, checks TEXT, report TEXT, job_id TEXT, created REAL);
CREATE UNIQUE INDEX IF NOT EXISTS versions_idx ON project_versions(project_id, version);
CREATE VIRTUAL TABLE IF NOT EXISTS project_fts USING fts5(
    name, goal, note, paths, body, tokenize='unicode61');
"""


def validate_create(payload):
    if not isinstance(payload, dict) or 'files' not in payload:
        raise ProjectError('Expected an object with files')
    if not set(payload) <= {'name', 'goal', 'files', 'note', 'checks', 'report', 'job_id'}:
        raise ProjectError('Unexpected project fields')
    name = payload.get('name')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= MAX_NAME:
        raise ProjectError('Invalid project name')
    goal = payload.get('goal', '')
    if not isinstance(goal, str) or len(goal) > MAX_GOAL:
        raise ProjectError('Invalid goal')
    note = payload.get('note', '')
    if not isinstance(note, str) or len(note) > MAX_NOTE:
        raise ProjectError('Invalid note')
    job_id = payload.get('job_id')
    if job_id is not None and (not isinstance(job_id, str) or not ID_RE.fullmatch(job_id)):
        raise ProjectError('Invalid job id')
    return payload


def validate_version(payload):
    if not isinstance(payload, dict) or 'files' not in payload:
        raise ProjectError('Expected an object with files')
    if not set(payload) <= {'files', 'note', 'checks', 'report', 'job_id'}:
        raise ProjectError('Unexpected version fields')
    note = payload.get('note', '')
    if not isinstance(note, str) or len(note) > MAX_NOTE:
        raise ProjectError('Invalid note')
    job_id = payload.get('job_id')
    if job_id is not None and (not isinstance(job_id, str) or not ID_RE.fullmatch(job_id)):
        raise ProjectError('Invalid job id')
    return payload
