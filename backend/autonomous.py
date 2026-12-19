"""Autonomous Engineer — the unified autonomous development cycle.

This module is a thin ORCHESTRATOR. It does not re-implement any engine; it
composes the existing ones into one cycle and merges their records into a
single action journal:

  Planning Engine   -> planning.PlanExecutor (plan, generate, verify, repair)
  Knowledge Engine  -> knowledge.knowledge_context (docs passed to planner AND
                       the developer inside the planning engine)
  Quality Engine    -> quality.run_quality (final general checks)
  Build & Deploy    -> builders.build_bundle (packaging, honest refusals)
  Computer Control  -> web_control.run_session (optional safe web check of a
                       PUBLIC url, only with explicit browser consent)

Every step of every agent lands in `journal` — the shared action log of all
agents and tools for this run.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parent / 'sandbox')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import builders  # noqa: E402
import knowledge as kn  # noqa: E402
import planning  # noqa: E402
import project_map  # noqa: E402
import quality  # noqa: E402
import web_control  # noqa: E402

BUILD_KINDS = ('auto',) + builders.KINDS


class AutonomousError(Exception):
    pass


class Journal:
    """Shared action journal: one ordered list of every agent/tool step."""

    def __init__(self):
        self.entries = []
        self._t0 = time.time()

    def add(self, phase, detail, **extra):
        entry = {'step': len(self.entries) + 1, 'phase': phase,
                 't_ms': int((time.time() - self._t0) * 1000),
                 'detail': str(detail)[:300]}
        entry.update(extra)
        self.entries.append(entry)
        return entry


def _auto_build_kind(files):
    """Pick a packaging kind from the real stack of the produced files."""
    try:
        project = project_map.build_map(files)
        stack = ' '.join(project.get('stack') or []).lower()
    except Exception:
        stack = ''
    paths = {f['path'] for f in files}
    if 'godot' in stack or 'project.godot' in paths:
        return 'godot_pc'
    if 'roblox' in stack or 'default.project.json' in paths:
        return 'roblox_build'
    if 'unity' in stack or any(p.endswith('.unity') or p.endswith('.csproj') for p in paths):
        return 'unity_build'
    if 'index.html' in paths:
        return 'web_static'
    return 'docker_context'


def run_autonomous(goal, options, gateway, work_root, executor_factory=None,
                   browser_factory=None):
    """One full autonomous development cycle. Returns the unified result with
    the shared journal. Raises AutonomousError only on bad configuration."""
    if not isinstance(goal, str) or not 3 <= len(goal.strip()) <= 2000:
        raise AutonomousError('goal must be 3..2000 characters')
    if not isinstance(options, dict):
        raise AutonomousError('options must be an object')
    if options.get('allow_external_model') is not True:
        raise AutonomousError('allow_external_model consent is required')
    webcheck_url = options.get('webcheck_url')
    if webcheck_url and options.get('allow_browser_control') is not True:
        raise AutonomousError('webcheck_url requires allow_browser_control consent')
    build_kind = options.get('build_kind', 'auto')
    if build_kind not in BUILD_KINDS:
        raise AutonomousError('unknown build_kind %r' % (build_kind,))

    journal = Journal()
    journal.add('start', 'goal accepted', goal=goal[:120])
    hits = kn.search(goal, k=3)
    journal.add('knowledge', 'reference docs selected for planner and developer',
                hits=[{'package': h['package'], 'title': h['title']} for h in hits])

    # 1) Planning Engine: plan -> generate -> verify -> repair (its own loop)
    planner = planning.PlanExecutor(gateway, work_root, executor_factory=executor_factory)
    state = planner.run(goal, replan=True)
    for event in state.get('events', []):
        journal.add('plan-engine', '%s %s' % (event.get('phase'), event.get('task') or ''),
                    **{k: v for k, v in event.items() if k not in ('phase', 'task')})
    journal.add('plan-engine', 'execution finished',
                status_counts=state.get('status_counts'), all_done=state.get('all_done'))

    # 2) Quality Engine: final general checks over the produced files
    quality_result = None
    try:
        quality_result = quality.run_quality(
            state['files'], executor_factory=executor_factory,
            allow_trusted_execution=executor_factory is not None)
        findings = quality_result.get('findings') or []
        journal.add('quality', 'general checks executed',
                    findings=len(findings), tool_calls=quality_result.get('tool_calls'))
    except Exception as error:
        journal.add('quality', 'general checks failed to run: %s' % str(error)[:120], ok=False)

    # 3) Build & Deploy: package the result (honest refusals passed through)
    kind = build_kind if build_kind != 'auto' else _auto_build_kind(state['files'])
    build_result = None
    try:
        build_result = builders.build_bundle(kind, state['files'], name='autonomous')
        journal.add('build', 'packaging kind=%s' % kind, ok=build_result.get('ok'),
                    artifact=(build_result.get('artifact') or {}).get('name'),
                    refusals=build_result.get('refusals'))
    except builders.BuildError as error:
        journal.add('build', 'packaging refused: %s' % str(error)[:150], ok=False)

    # 4) Computer Control: optional, only for a PUBLIC url with consent
    webcheck = None
    if webcheck_url:
        try:
            webcheck = web_control.run_session(
                [{'act': 'navigate', 'target': webcheck_url},
                 {'act': 'wait', 'text': '1'},
                 {'act': 'read_text', 'target': 'body'}],
                driver_factory=browser_factory,
                allow_browser_control=options.get('allow_browser_control') is True)
            journal.add('webcheck', 'browser check of public url', ok=webcheck.get('ok'),
                        error=webcheck.get('error'))
        except web_control.ControlError as error:
            journal.add('webcheck', 'refused: %s' % str(error)[:150], ok=False)
            webcheck = {'ok': False, 'error': str(error)}

    ok = bool(state.get('all_done')) and (build_result or {}).get('ok') is not False
    journal.add('finish', 'cycle complete', ok=ok)
    return {'ok': ok, 'board': state['board'], 'files': state['files'],
            'verify': state['verify'], 'status_counts': state['status_counts'],
            'blocked': state.get('blocked'), 'final_tests': state.get('final_tests'),
            'quality': quality_result, 'build': build_result, 'webcheck': webcheck,
            'build_kind': kind, 'journal': journal.entries}
