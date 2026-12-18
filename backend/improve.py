"""R2: project self-improvement loop.

Analyses an existing project against REAL check results, applies targeted file
edits (overlay semantics — files can be added or changed, never deleted), then
re-runs the full checks. Iteration stops when every check is green N runs in a
row or the explicit round budget is spent. Every change is recorded in a change
journal with its reason and the checks delta.

Checks are real: static syntax/JSON validation plus, when the project contains
test_*.py, a real stdlib unittest run in the limited trusted executor with
per-test results.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'sandbox'))
import agent_workflow as aw  # noqa: E402
from restricted_executor import RestrictedExecutor  # noqa: E402

PYTHON = sys.executable
TEST_LINE = re.compile(r'^(test_\S+) \((\S+)\) \.\.\. (ok|FAIL|ERROR|skipped.*)$', re.M)
PLAN_LIMIT = 12


class ImproveError(aw.WorkflowError):
    pass


def parse_test_results(output):
    """Per-test checks from `python -m unittest discover -v` output."""
    found = []
    for match in TEST_LINE.finditer(output or ''):
        name, cls, status = match.groups()
        found.append({'check': 'unittest:%s' % cls,
                      'ok': status == 'ok' or status.startswith('skipped'),
                      'detail': status})
    return found


def validate_plan(data):
    if not isinstance(data, dict):
        raise ImproveError('Invalid improvement plan')
    items = data.get('improvements')
    if not isinstance(items, list) or not 1 <= len(items) <= PLAN_LIMIT:
        raise ImproveError('Invalid improvement plan')
    clean = []
    for item in items:
        if not isinstance(item, dict):
            raise ImproveError('Invalid improvement entry')
        path = item.get('path')
        change = item.get('change')
        reason = item.get('reason')
        if (not isinstance(path, str) or not 1 <= len(path) <= 300
                or not isinstance(change, str) or not 1 <= len(change) <= 1000
                or not isinstance(reason, str) or not 1 <= len(reason) <= 1000):
            raise ImproveError('Invalid improvement entry')
        clean.append({'path': path, 'change': change, 'reason': reason})
    return {'improvements': clean}


class ImproveRunner:
    """Analyst -> targeted edits -> real re-checks, with a change journal."""

    def __init__(self, gateway, work_root, executor_factory=None, rounds=3, green_streak=2):
        if rounds not in (1, 2, 3, 4, 5):
            raise ImproveError('Rounds must be between 1 and 5')
        if green_streak not in (1, 2, 3):
            raise ImproveError('green_streak must be between 1 and 3')
        self.gateway = gateway
        self.work_root = Path(work_root)
        self.work_root.mkdir(parents=True, exist_ok=True)
        self.executor_factory = executor_factory or (lambda work: RestrictedExecutor(
            work, cpu_seconds=10, wall_seconds=60, memory_mb=256, network='none'))
        self.rounds = rounds
        self.green_streak = green_streak
        self._caller = aw.AgentWorkflow(gateway, self.work_root / 'unused-checkpoint.json')

    # ---------- real checks ----------
    def _write_project(self, files):
        project_dir = self.work_root / 'project'
        if project_dir.exists():
            shutil.rmtree(project_dir)
        project_dir.mkdir(parents=True)
        for f in files:
            target = project_dir / f['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f['content'], encoding='utf-8')
        return project_dir

    def _run_checks(self, files):
        checks = aw.static_checks(files)
        has_tests = any(Path(f['path']).name.startswith('test_') and f['path'].endswith('.py')
                        for f in files)
        if not has_tests:
            return checks
        project_dir = self._write_project(files)
        executor = self.executor_factory(project_dir)
        result = executor.run([PYTHON, '-m', 'unittest', 'discover', '-s', '.', '-p', 'test_*.py', '-v'])
        parsed = parse_test_results((result.stdout or '') + '\n' + (result.stderr or ''))
        if parsed:
            checks.extend(parsed)
        else:
            checks.append({'check': 'unittest', 'ok': result.exit_code == 0 and not result.timed_out,
                           'detail': (result.stderr or result.stdout or 'no output')[-400:]})
        return checks

    # ---------- model steps ----------
    def _analyse(self, goal, files, checks, history=None):
        system = ('You are improving an existing python project. Review the files and the REAL check '
                  'results. Return ONLY {"improvements":[{"path":"...","change":"what to change",'
                  '"reason":"why"}]} with 1..%d targeted improvements: fix failing behaviour first, '
                  'then real weaknesses (unhandled edge cases, crashes on bad input, fragile logic). '
                  'Point at existing files; do not rewrite everything; never claim tests ran.'
                  % PLAN_LIMIT)
        ctx = json.dumps({'goal': goal, 'files': files, 'checks': checks,
                          'project_history': history}, ensure_ascii=False)
        plan, _model = self._caller.call_validated('architect', system, ctx, validate_plan)
        return plan['improvements']

    def _apply(self, goal, files, improvements):
        system = ('Return ONLY {"files":[{"path":"...","content":"FULL new content"}]} containing ONLY '
                  'the files you change (overlay semantics: unchanged files are kept automatically, '
                  'files can be added but never deleted). Apply ONLY these planned improvements '
                  '(reasons attached). Keep tests honest: never weaken assertions to hide failures. '
                  'Full file contents for changed paths; never claim tests ran.')
        ctx = json.dumps({'goal': goal, 'files': files, 'improvements': improvements},
                         ensure_ascii=False)

        def validate(data):
            return validate_overlay(data, files)

        revised, _model = self._caller.call_validated('developer', system, ctx, validate)
        return revised

    # ---------- main loop ----------
    def improve(self, goal, files, history=None):
        if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 4000:
            raise ImproveError('Invalid goal')
        files = aw.validate_files(files)
        state = {'goal': goal.strip(), 'baseline_checks': None, 'final_checks': None,
                 'journal': [], 'rounds': [], 'improvements_made': 0}
        checks = self._run_checks(files)
        state['baseline_checks'] = checks
        green_run = 0
        made = 0
        while made < self.rounds:
            if all(c['ok'] for c in checks):
                green_run += 1
                if green_run >= self.green_streak:
                    break
                checks = self._run_checks(files)
                state['rounds'].append({'type': 'confirmation', 'checks': checks})
                continue
            green_run = 0
            before = sum(1 for c in checks if c['ok'])
            improvements = self._analyse(state['goal'], files, checks, history)
            revised = self._apply(state['goal'], files, improvements)
            added = {f['path'] for f in revised} - {f['path'] for f in files}
            files = revised
            checks = self._run_checks(files)
            after = sum(1 for c in checks if c['ok'])
            made += 1
            for item in improvements:
                state['journal'].append({'round': made, 'path': item['path'],
                                         'change': item['change'], 'reason': item['reason'],
                                         'checks_before': before, 'checks_after': after})
            state['rounds'].append({'type': 'improve', 'round': made,
                                    'improvements': improvements,
                                    'files_added': sorted(added),
                                    'checks_before': before,
                                    'checks_after': after,
                                    'checks_total': len(checks)})
        state['files'] = files
        state['final_checks'] = checks
        state['improvements_made'] = made
        state['improved'] = (sum(1 for c in state['final_checks'] if c['ok'])
                             > sum(1 for c in state['baseline_checks'] if c['ok']))
        return state


def validate_overlay(data, previous):
    """Changed/new files merge over the previous set; deletions are impossible."""
    changed = aw.validate_files(data.get('files') if isinstance(data, dict) else None)
    merged = {f['path']: f for f in previous}
    for f in changed:
        merged[f['path']] = f
    order = [f['path'] for f in previous] + [f['path'] for f in changed if f['path'] not in {p['path'] for p in previous}]
    return [merged[p] for p in order]
