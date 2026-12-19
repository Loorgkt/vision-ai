"""Project Understanding Engine (six-engine program, module 2): read-only
analysis of existing projects, deterministic — no model calls.

- build_map(files): file tree, entry points, detected stack, tests, external
  dependencies, size stats, security risk highlights, and a fact-based summary
  composed from the files themselves (every statement is traceable to a file).
- load_zip(data): safe archive import (path-traversal and size limits).

The map is designed to feed the existing ImproveRunner (R2) as `history`
context — improve_safe = map + the already-proven overlay edit loop, never a
parallel implementation. Nothing here executes project code.
"""
from __future__ import annotations

import ast
import io
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, os_path := str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'sandbox'))
import quality as _quality  # noqa: E402  (shared import graph — no duplication)
import tools_registry as tr  # noqa: E402


class ProjectMapError(ValueError):
    pass


MAX_ZIP_FILES = 500
MAX_ZIP_TOTAL = 20_000_000
MAX_FILE = 1_000_000

STACK_SIGNATURES = (
    ('godot', ('project.godot',), ('.tscn', '.gd')),
    ('unreal', ('.uproject',), ('.Build.cs', '.uasset')),
    ('unity', ('ProjectSettings/ProjectVersion.txt', '.asmdef'), ('.cs',)),
    ('roblox', ('default.project.json',), ('.luau', '.lua')),
    ('node', ('package.json',), ('.js', '.ts')),
    ('python', ('requirements.txt', 'setup.py', 'pyproject.toml'), ('.py',)),
    ('python-plain', tuple(), ('.py',)),
    ('web-static', ('index.html',), ('.html', '.css', '.js')),
)


def load_zip(data):
    """Import a project archive safely: bounded size, no traversal, text only."""
    if not isinstance(data, (bytes, bytearray)):
        raise ProjectMapError('Archive must be bytes')
    if len(data) > MAX_ZIP_TOTAL:
        raise ProjectMapError('Archive too large')
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as error:
        raise ProjectMapError('Bad archive: %s' % error)
    files = []
    total = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = info.filename.replace('\\', '/')
        if name.startswith('/') or '..' in name.split('/') or ':' in name:
            raise ProjectMapError('Unsafe path in archive: %s' % name)
        if len(files) >= MAX_ZIP_FILES:
            raise ProjectMapError('Too many files (max %d)' % MAX_ZIP_FILES)
        if info.file_size > MAX_FILE:
            continue  # skip oversized blobs, keep the map usable
        total += info.file_size
        if total > MAX_ZIP_TOTAL:
            raise ProjectMapError('Uncompressed archive too large')
        try:
            content = zf.read(info).decode('utf-8')
        except UnicodeDecodeError:
            continue  # binary assets are listed as skipped, not imported
        files.append({'path': name, 'content': content})
    if not files:
        raise ProjectMapError('No text files in archive')
    return files


def _detect_stack(paths):
    stack = []
    lowered = {p.lower() for p in paths}
    for name, signatures, extensions in STACK_SIGNATURES:
        hit = any(sig in lowered for sig in signatures) or (
            not signatures and any(p.endswith(extensions) for p in paths))
        if hit and not any(s[0] == name or (name == 'python-plain' and s[0] == 'python') for s in stack):
            stack.append((name, 'signature' if signatures else 'extension'))
        if name == 'unreal' and any(p.endswith('.Build.cs') or p.endswith('Build.cs') for p in paths):
            if not any(s[0] == 'unreal' for s in stack):
                stack.append(('unreal', 'signature'))
    return [name for name, _ in stack]


def _count_python_defs(content):
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return 0, 0
    funcs = sum(1 for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
    classes = sum(1 for n in ast.walk(tree) if isinstance(n, ast.ClassDef))
    return funcs, classes


def build_map(files):
    """Deterministic project map. Every summary sentence is composed from
    counted facts — nothing is guessed or model-generated."""
    if not isinstance(files, list) or not 1 <= len(files) <= 500:
        raise ProjectMapError('Expected 1..500 files')
    paths = []
    total_lines = 0
    per_file = []
    test_files = []
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get('path'), str) or not isinstance(f.get('content'), str):
            raise ProjectMapError('Files must be {path, content} objects')
        if f['path'].startswith('/') or '..' in f['path'].split('/'):
            raise ProjectMapError('Unsafe path: %s' % f['path'])
        paths.append(f['path'])
        lines = f['content'].count('\n') + 1
        total_lines += lines
        funcs, classes = _count_python_defs(f['content']) if f['path'].endswith('.py') else (0, 0)
        per_file.append({'path': f['path'], 'lines': lines, 'functions': funcs, 'classes': classes})
        name = Path(f['path']).name
        if name.startswith('test_') or name.endswith('_test.py') or '/tests/' in f['path'] or f['path'].startswith('tests/'):
            test_files.append(f['path'])

    graph, external = _quality._import_graph(files)
    arch = _quality.architecture_report(files)
    stack = _detect_stack(paths)

    security = []
    for f in files:
        if not f['path'].endswith('.py'):
            continue
        result = tr.REGISTRY.call('security_scan', {'text': f['content']})
        for finding in result.get('findings', []):
            security.append({'path': f['path'], **finding})

    entry_points = [p for p in ('app.py', 'main.py', 'server.py', 'index.html',
                                'default.project.json', 'project.godot') if p in set(paths)]
    risky = [s for s in security if s.get('severity') == 'high']

    facts = []
    facts.append('Project contains %d files (%d lines) in stack: %s.' %
                 (len(files), total_lines, ', '.join(stack) or 'unknown'))
    facts.append('Entry points: %s.' % (', '.join(entry_points) if entry_points else 'NONE DETECTED'))
    if test_files:
        facts.append('Tests found: %d (%s).' % (len(test_files), ', '.join(test_files[:5])))
    else:
        facts.append('No tests found.')
    if external:
        facts.append('External dependencies: %s.' % ', '.join(sorted(external)))
    else:
        facts.append('External dependencies: none beyond stdlib/project.')
    if arch['import_cycles']:
        facts.append('Import cycles: %s.' % '; '.join(arch['import_cycles'][:3]))
    biggest = max(per_file, key=lambda x: x['lines'], default=None)
    if biggest and biggest['lines'] > 200:
        facts.append('Largest file: %s (%d lines).' % (biggest['path'], biggest['lines']))
    if risky:
        facts.append('Security risks: %d high-severity findings (%s).' %
                     (len(risky), ', '.join('%s:%s:%s' % (r['path'], r['line'], r['kind']) for r in risky[:3])))
    else:
        facts.append('Security risks: no high-severity findings.')

    return {
        'files': sorted(paths),
        'file_stats': per_file,
        'total_lines': total_lines,
        'stack': stack,
        'entry_points': entry_points,
        'tests': test_files,
        'external_deps': external,
        'import_cycles': arch['import_cycles'],
        'security_findings': security[:50],
        'summary': ' '.join(facts),
        'executed_project_code': False,
    }
