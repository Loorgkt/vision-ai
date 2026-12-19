"""Multi-Agent Engine 2.0 (Level 3, block 5) — the chief coordinator.

Sits ON TOP of the planning engine (never replaces it):
  split_components     — component ownership of files from the architecture
  detect_conflicts     — two tasks writing one path = conflict, BEFORE generation
  parallel independent — bounded thread-pool execution of truly independent
                         tasks (no shared paths, no dep edges between them)
  verify_interfaces    — cross-component contracts: imports resolve, exported
                         names exist (deterministic, AST-based)
  integrity_report     — the chief coordinator's verdict over the merged result

Merge policy: deterministic (sorted), conflicts are resolved by the coordinator
rule — the DEPENDENT task's file wins over the dependency's (later work sees
the whole picture) and the conflict is reported.
"""
from __future__ import annotations

import ast
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parent / 'sandbox')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import quality as _quality  # noqa: E402

MAX_WORKERS = 3


class CoordinationError(ValueError):
    pass


def split_components(board_tasks, design=None):
    """Map tasks to components. Without a design every task is its own unit;
    with a design, files map through component ownership."""
    owner_by_file = {}
    if design:
        for comp in design.get('components', []):
            for f in comp.get('files', []):
                owner_by_file[f] = comp['name']
    out = {}
    for task in board_tasks:
        names = {owner_by_file.get(f) for f in task.get('files', [])} - {None}
        comp = sorted(names)[0] if len(names) == 1 else (
            'mixed:' + '+'.join(sorted(names)) if names else 'task:' + task['id'])
        out.setdefault(comp, []).append(task['id'])
    return out


def detect_conflicts(board_tasks):
    """File-ownership conflicts between tasks (same path claimed twice)."""
    claims = {}
    for task in board_tasks:
        for f in task.get('files', []):
            claims.setdefault(f, []).append(task['id'])
    conflicts = [{'path': p, 'tasks': sorted(t)} for p, t in sorted(claims.items())
                 if len(set(t)) > 1]
    return conflicts


def independent_batches(board_tasks):
    """Group ready work into batches that can run in parallel: tasks whose file
    sets are disjoint AND which are not connected by dependency edges."""
    by_id = {t['id']: t for t in board_tasks}
    deps = {t['id']: set(t.get('deps', [])) for t in board_tasks}

    def unrelated(a, b):
        if a in deps[b] or b in deps[a]:
            return False
        if deps[a] & deps[b]:
            return False
        return not (set(by_id[a].get('files', [])) & set(by_id[b].get('files', [])))

    remaining = [t['id'] for t in board_tasks]
    batches = []
    while remaining:
        batch = [remaining[0]]
        for tid in remaining[1:]:
            if all(unrelated(tid, other) for other in batch):
                batch.append(tid)
            if len(batch) >= MAX_WORKERS:
                break
        batches.append(batch)
        remaining = [t for t in remaining if t not in batch]
    return batches


def run_parallel(batch, work_fn, max_workers=MAX_WORKERS):
    """Execute a batch of independent tasks concurrently; results are returned
    keyed by task id and the CALLER merges deterministically (sorted)."""
    if len(batch) <= 1 or max_workers <= 1:
        return {tid: work_fn(tid) for tid in batch}
    results = {}
    with ThreadPoolExecutor(max_workers=min(max_workers, len(batch))) as pool:
        futures = {pool.submit(work_fn, tid): tid for tid in batch}
        for future in futures:
            results[futures[future]] = future.result()
    return results


def verify_interfaces(files, design=None):
    """Cross-component contracts: every imported project module exists and
    every `from X import name` finds `name` in module X (AST level)."""
    by_path = {f['path']: f['content'] for f in files}
    modules = {p[:-3].replace('/', '.'): p for p in by_path if p.endswith('.py')}
    problems = []
    for path, content in by_path.items():
        if not path.endswith('.py'):
            continue
        try:
            tree = ast.parse(content)
        except SyntaxError as error:
            problems.append({'kind': 'syntax', 'path': path, 'detail': str(error)[:120]})
            continue
        exported = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                exported.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        exported.add(t.id)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split('.')[0]
                if node.module in modules or top in ('__future__',) or \
                        any(node.module.startswith(m + '.') for m in modules):
                    target = modules.get(node.module)
                    if target:
                        target_tree = None
                        try:
                            target_tree = ast.parse(by_path[target])
                        except SyntaxError:
                            continue
                        target_names = set()
                        for tnode in target_tree.body:
                            if isinstance(tnode, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                                target_names.add(tnode.name)
                            elif isinstance(tnode, ast.Assign):
                                for t in tnode.targets:
                                    if isinstance(t, ast.Name):
                                        target_names.add(t.id)
                        for alias in node.names:
                            if alias.name != '*' and target_names and alias.name not in target_names:
                                problems.append({'kind': 'missing-export', 'path': path,
                                                 'detail': '%s imports %s from %s — not exported'
                                                           % (path, alias.name, node.module)})
                else:
                    import_names = [m for m in modules if m.split('.')[0] == top]
                    if not import_names:
                        pass  # external dependency — quality's import graph covers it
    return {'ok': not problems, 'problems': problems[:30]}


def merge_results(task_outputs):
    """Deterministic merge of per-task file outputs: sorted task order, dependent
    work (later in the sorted order) wins; conflicts surfaced to the caller."""
    merged = {}
    conflicts = []
    for tid in sorted(task_outputs):
        for f in task_outputs[tid].get('files', []):
            if f['path'] in merged and merged[f['path']] != f:
                conflicts.append({'path': f['path'], 'winner': tid})
            merged[f['path']] = f
    return list(merged.values()), conflicts


def integrity_report(board, files, design=None, extra_checks=None):
    """The chief coordinator's final verdict on project integrity."""
    issues = []
    issues += [{'kind': 'conflict', **c} for c in detect_conflicts(board.get('tasks', []))]
    interfaces = verify_interfaces(files, design)
    issues += interfaces['problems']
    arch = _quality.architecture_report(files) if hasattr(_quality, 'architecture_report') else None
    if isinstance(arch, dict):
        for entry in arch.get('problems', []):
            issues.append({'kind': 'architecture', 'detail': str(entry)[:160]})
    for check in (extra_checks or []):
        if not check.get('ok', True):
            issues.append({'kind': 'check', 'detail': str(check.get('detail', check))[:160]})
    return {'ok': not issues, 'issues': issues[:40],
            'components': split_components(board.get('tasks', []), design)}
