"""Long-Term Project Engine (Level 3, block 8) — durable engineering memory.

File-backed, dependency-free JSON store per project:
  decisions   — the engineering DecisionLog (why things are the way they are)
  checkpoints — named snapshots (file hashes + board + notes) to return to
  runs        — history of autonomous cycles (status counts, journal summary)
  versions    — lightweight version list with per-file hashes for comparison

File CONTENTS are stored only in checkpoints (bounded, pruned); run history
keeps hashes and summaries so long projects stay cheap. Restart-safe: every
write is atomic (tmp + replace).
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

MAX_CHECKPOINTS = 10
MAX_RUNS = 50
MAX_CHECKPOINT_FILES = 500
SNAPSHOT_LIMIT = 20 * 1024 * 1024


class MemoryError_(ValueError):
    pass


def _hash(content):
    return hashlib.sha256(content.encode()).hexdigest()[:16]


class ProjectMemory:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _path(self, project_id):
        if not isinstance(project_id, str) or not 1 <= len(project_id) <= 64 \
                or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789-_.' for c in project_id):
            raise MemoryError_('invalid project id')
        return self.root / (project_id + '.json')

    def _load(self, project_id):
        path = self._path(project_id)
        if not path.exists():
            return {'decisions': [], 'checkpoints': [], 'runs': [], 'versions': []}
        try:
            return json.loads(path.read_text())
        except (ValueError, OSError):
            return {'decisions': [], 'checkpoints': [], 'runs': [], 'versions': []}

    def _save(self, project_id, data):
        path = self._path(project_id)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False))
        os.replace(tmp, path)

    # ---- decisions ----
    def record_decisions(self, project_id, entries):
        data = self._load(project_id)
        for e in entries:
            data['decisions'].append({'at': time.time(), **e})
        data['decisions'] = data['decisions'][-200:]
        with self._lock:
            self._save(project_id, data)

    def decisions(self, project_id):
        return self._load(project_id)['decisions']

    # ---- runs ----
    def record_run(self, project_id, summary):
        allowed = {k: summary.get(k) for k in
                   ('goal', 'status_counts', 'ok', 'build_kind', 'journal_head', 'model_notes')}
        allowed['at'] = time.time()
        allowed['file_hashes'] = summary.get('file_hashes', {})
        data = self._load(project_id)
        data['runs'].append(allowed)
        data['runs'] = data['runs'][-MAX_RUNS:]
        with self._lock:
            self._save(project_id, data)

    def runs(self, project_id):
        return self._load(project_id)['runs']

    # ---- versions (hashes for comparison) ----
    def record_version(self, project_id, files, note=''):
        hashes = {f['path']: _hash(f['content']) for f in files[:MAX_CHECKPOINT_FILES]}
        data = self._load(project_id)
        data['versions'].append({'at': time.time(), 'note': str(note)[:200],
                                 'count': len(hashes), 'hashes': hashes})
        data['versions'] = data['versions'][-30:]
        with self._lock:
            self._save(project_id, data)
        return len(data['versions'])

    def diff_versions(self, project_id, index_a, index_b):
        versions = self._load(project_id)['versions']
        try:
            a, b = versions[index_a], versions[index_b]
        except (IndexError, TypeError):
            raise MemoryError_('unknown version index')
        added = sorted(set(b['hashes']) - set(a['hashes']))
        removed = sorted(set(a['hashes']) - set(b['hashes']))
        changed = sorted(p for p in set(a['hashes']) & set(b['hashes'])
                         if a['hashes'][p] != b['hashes'][p])
        return {'added': added, 'removed': removed, 'changed': changed}

    # ---- checkpoints ----
    def checkpoint(self, project_id, name, files, board=None, note=''):
        if not isinstance(name, str) or not 1 <= len(name) <= 64:
            raise MemoryError_('invalid checkpoint name')
        total = sum(len(f['content'].encode()) for f in files[:MAX_CHECKPOINT_FILES])
        if total > SNAPSHOT_LIMIT:
            raise MemoryError_('snapshot too large for a checkpoint')
        snapshot = {'name': name, 'at': time.time(), 'note': str(note)[:200],
                    'board': board, 'files': [dict(f) for f in files[:MAX_CHECKPOINT_FILES]]}
        data = self._load(project_id)
        data['checkpoints'] = [c for c in data['checkpoints'] if c['name'] != name]
        data['checkpoints'].append(snapshot)
        data['checkpoints'] = data['checkpoints'][-MAX_CHECKPOINTS:]
        with self._lock:
            self._save(project_id, data)
        return snapshot['at']

    def restore(self, project_id, name):
        for c in self._load(project_id)['checkpoints']:
            if c['name'] == name:
                return {'files': c['files'], 'board': c.get('board'), 'at': c['at']}
        raise MemoryError_('checkpoint not found')

    def checkpoints(self, project_id):
        return [{'name': c['name'], 'at': c['at'], 'note': c['note'],
                 'files': len(c['files'])} for c in self._load(project_id)['checkpoints']]

    # ---- resume context for prompts ----
    def resume_context(self, project_id, limit=60):
        data = self._load(project_id)
        lines = ['Previous work on this project (continue, do not regenerate from scratch):']
        versions = data['versions']
        if versions:
            last = versions[-1]
            lines.append('Last version: %d files, note %r.' % (last['count'], last['note']))
        for r in data['runs'][-3:]:
            lines.append('Run at %s: ok=%s status=%s goal=%r.' % (
                time.strftime('%Y-%m-%d %H:%M', time.localtime(r['at'])),
                r.get('ok'), r.get('status_counts'), str(r.get('goal', ''))[:80]))
        for d in data['decisions'][-8:]:
            lines.append('Decision: %s | %s' % (d.get('decision', '')[:100],
                                                d.get('rationale', '')[:100]))
        cps = data['checkpoints']
        if cps:
            lines.append('Checkpoints available: %s.' % ', '.join(c['name'] for c in cps[-5:]))
        if len(lines) == 1:
            return ''
        return '\n'.join(lines)[:3000]
