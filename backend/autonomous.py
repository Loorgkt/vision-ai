"""Autonomous Engineer LEVEL 3 — the unified development cycle.

Still a thin ORCHESTRATOR over the existing engines, now powered by the L3
blocks. The cycle:

  understand      project_map.build_map (existing code, read-only)
  requirements    intelligence.analyze_requirements
  architecture    intelligence.design_architecture (compared alternatives)
  self-check      intelligence.self_check_design (+ one bounded refinement)
  decisions       intelligence.DecisionLog (persisted to project memory)
  components      coordinator.split_components + conflict detection
  execution       planning.PlanExecutor (parallel over independent batches)
  diagnostics     diagnostics.fix_and_verify second wave for failed tasks
  integrity       coordinator.verify_interfaces + integrity_report
  quality         quality.run_quality
  engine checks   game_dev.engine_checks for game projects (real runs where
                  the engine binary exists; honest refusal otherwise)
  build           builders.build_bundle (auto kind, honest refusals)
  webcheck        web_control (optional, public URLs, explicit consent)
  memory          project_memory (decisions, runs, versions, checkpoint)

Every step lands in the shared `journal`.
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parent / 'sandbox')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import builders  # noqa: E402
import coordinator  # noqa: E402
import diagnostics  # noqa: E402
import game_dev  # noqa: E402
import intelligence  # noqa: E402
import knowledge as kn  # noqa: E402
import planning  # noqa: E402
import project_map  # noqa: E402
import project_memory
import requirement_splitter as req_split  # noqa: E402
import quality  # noqa: E402
import web_control  # noqa: E402

BUILD_KINDS = ('auto',) + builders.KINDS
GAME_KINDS = ('godot_pc', 'unity_build', 'roblox_build')


class _NoMemory:
    """Stand-in used when Project Memory storage is unavailable: the run
    continues and journals the degradation instead of crashing (and never
    pretends the data was saved)."""
    def resume_context(self, project_id, limit=60):
        return ''
    def decisions(self, project_id):
        return []
    def checkpoints(self, project_id):
        return []
    def runs(self, project_id):
        return []
    def record_decisions(self, project_id, entries):
        return None
    def record_run(self, project_id, summary):
        return None
    def record_version(self, project_id, files, note=''):
        return None
    def checkpoint(self, project_id, name, files, board=None, note=''):
        return None


class AutonomousError(Exception):
    pass


class Journal:
    """Shared action journal: one ordered list of every agent/tool step.

    `sink` (optional) receives every entry as it happens — the Project Journal
    feed (job_events). `mark_start` streams honest phase-start markers to the
    sink only, so the result journal stays clean while the UI shows what is
    running RIGHT NOW without inventing progress."""

    def __init__(self, sink=None):
        self.entries = []
        self.sink = sink
        self._t0 = time.time()

    def _push_sink(self, entry):
        if self.sink is not None:
            try:
                self.sink(dict(entry))
            except Exception:
                pass  # the feed is best-effort; execution never breaks for it

    def add(self, phase, detail, **extra):
        entry = {'step': len(self.entries) + 1, 'phase': phase,
                 't_ms': int((time.time() - self._t0) * 1000),
                 'detail': str(detail)[:300]}
        entry.update(extra)
        self.entries.append(entry)
        self._push_sink(entry)
        return entry

    def mark_start(self, phase, detail):
        """Announce that work on `phase` begins (live feed only)."""
        self._push_sink({'step': 0, 'phase': phase, 'started': True,
                         't_ms': int((time.time() - self._t0) * 1000),
                         'detail': str(detail)[:300]})


def _auto_build_kind(files):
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


def _engine_for(kind, files):
    paths = {f['path'] for f in files}
    if kind == 'godot_pc' or 'project.godot' in paths:
        return 'godot4'
    if kind == 'unity_build' or any(p.endswith('.unity') for p in paths):
        return 'unity'
    if kind == 'roblox_build' or 'default.project.json' in paths:
        return None  # Rojo projects: structural checks only (no engine binary)
    return None


def run_autonomous(goal, options, gateway, work_root, executor_factory=None,
                   browser_factory=None, event_sink=None):
    """One full LEVEL-3 autonomous development cycle."""
    if not isinstance(goal, str) or not 3 <= len(goal.strip()) <= 20000:
        raise AutonomousError('goal must be 3..20000 characters')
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
    project_id = options.get('project_id')
    if project_id is not None:
        if not isinstance(project_id, str):
            raise AutonomousError('project_id must be a string')
        project_id = project_id.strip().lower()
        if not 1 <= len(project_id) <= 64 \
                or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789-_.' for c in project_id):
            raise AutonomousError('project_id: только строчные латинские буквы, цифры, '
                                  'дефис, подчёркивание и точка (1..64 символов)')
    workers = options.get('parallel', 1)
    if not isinstance(workers, int) or not 1 <= workers <= coordinator.MAX_WORKERS:
        raise AutonomousError('parallel must be 1..%d' % coordinator.MAX_WORKERS)

    journal = Journal(sink=event_sink)
    work_root = Path(work_root)
    try:
        memory = project_memory.ProjectMemory(options.get('memory_root') or work_root / 'memory')
    except Exception as error:
        journal.add('memory', 'memory unavailable: %s' % str(error)[:120], ok=False)
        memory = _NoMemory()
    log = intelligence.DecisionLog()
    journal.add('start', 'goal accepted', goal=goal[:120], project_id=project_id)

    # ---- goal splitting: 20k input with bounded model calls ----
    split = req_split.split_goal(goal)
    if split['split']:
        journal.add('understand', 'goal split into %d logical parts' % len(split['parts']),
                    total_chars=len(goal), budget=split['budget'],
                    parts=[pt['title'] for pt in split['parts']])

    journal.mark_start('start', 'запуск цикла проекта')
    # ---- 0) understand existing code (if any) ----
    existing = options.get('files')
    existing_map = None
    if existing:
        try:
            existing_map = project_map.build_map(existing)
            journal.add('understand', 'existing project analyzed',
                        files=existing_map.get('files'), stack=existing_map.get('stack'))
        except Exception as error:
            journal.add('understand', 'analysis failed: %s' % str(error)[:120], ok=False)

    resume = ''
    if project_id:
        try:
            resume = memory.resume_context(project_id)
        except Exception as error:
            journal.add('memory', 'resume failed: %s' % str(error)[:120], ok=False)
    if resume:
        journal.add('memory', 'resume context loaded')

    journal.mark_start('requirements', 'анализ требований пользователя')
    # ---- 1..3) requirements, architecture, self-check ----
    # A dead provider must yield a STRUCTURED, auditable result — never an
    # unhandled exception (surfaced by the final validation run).
    requirements = {}
    phase_cursor = 'requirements'
    try:
        if split['split']:
            per_part = []
            for part in split['parts']:
                per_part.append(intelligence.analyze_requirements(part['text'], gateway))
            requirements = req_split.merge_requirements(per_part)
            requirements['source_parts'] = [pt['title'] for pt in split['parts']]
        else:
            requirements = intelligence.analyze_requirements(goal, gateway)
        journal.add('requirements', 'requirements analyzed',
                    functional=len(requirements['functional']),
                    risks=len(requirements['risks']), model=requirements.get('model'))
        phase_cursor = 'architecture'
        journal.mark_start('architecture', 'проектирование архитектуры')
        goal_view = req_split.digest(split) if split['split'] else goal
        design = intelligence.design_architecture(goal_view, requirements, gateway,
                                                  existing=existing_map)
        journal.add('architecture', 'design produced',
                    components=[c['name'] for c in design['components']],
                    choices=[c['chosen'] for c in design['technology_choices']],
                    model=design.get('model'))
        phase_cursor = 'design-review'
        review = intelligence.self_check_design(goal_view, requirements, design, gateway)
        journal.add('design-review', 'review verdict: %s' % review['verdict'],
                    issues=review['issues'][:5], model=review.get('model'))
        if review['verdict'] == 'revise' and review['issues']:
            phase_cursor = 'design'
            design = intelligence.refine_design(goal_view, requirements, design, review, gateway)
            journal.add('architecture', 'design refined after review',
                        components=[c['name'] for c in design['components']],
                        model=design.get('model'))
    except Exception as error:
        journal.add(phase_cursor, '%s failed: %s' % (phase_cursor, str(error)[:160]), ok=False)
        out = {
            'ok': False, 'files': [], 'status_counts': {'unverified': 1}, 'verify': {},
            'quality': {}, 'engine_checks': {}, 'diagnostics': [], 'artifact': None,
            'board': {'goal': goal, 'tasks': [], 'parallel': False},
            'requirements': requirements,
            'goal_original': goal,
            'goal_parts': [pt['title'] for pt in split['parts']] if split['split'] else [],
            'decision_log': log.entries(),
            'journal': list(journal.entries),
            'failed_phase': phase_cursor, 'error': str(error)[:200],
            'error_type': type(error).__name__,
            'traceback_tail': traceback.format_exc()[-600:],
        }
        if project_id:
            out['memory'] = {'decisions': memory.decisions(project_id),
                             'checkpoints': memory.checkpoints(project_id),
                             'history': memory.runs(project_id)}
        return out

    journal.mark_start('coordinator', 'составление плана и распределение задач')
    log.from_design(design)
    if project_id:
        try:
            memory.record_decisions(project_id, log.entries())
        except Exception as error:
            journal.add('memory', 'decisions save failed: %s' % str(error)[:120], ok=False)

    # ---- 4) component split + conflict pre-check ----
    components = coordinator.split_components(
        [{'id': 'plan', 'files': [f for c in design['components'] for f in c['files']]}], design)
    journal.add('coordinator', 'components mapped', components=components)

    # ---- 5) knowledge for everyone ----
    hits = kn.search('%s %s' % (goal, ' '.join(c['name'] for c in design['components'])), k=3)
    journal.add('knowledge', 'reference docs selected',
                hits=[{'package': h['package'], 'title': h['title']} for h in hits])
    goal_context = goal + '\n\nArchitecture plan:\n' + json.dumps(
        {'components': design['components'], 'data_model': design['data_model']},
        ensure_ascii=False)[:2500]
    if resume:
        goal_context += '\n\n' + resume

    # ---- 6) execution via the Planning Engine ----
    journal.mark_start('plan-engine', 'создание файлов, код и тесты')
    planner = planning.PlanExecutor(gateway, work_root / 'plan', executor_factory=executor_factory)
    try:
        if split['split']:
            # long goal: feed the planning system part by part, carrying the
            # generated files forward so later parts build on earlier ones
            states, accumulated = [], []
            for index in range(len(split['parts'])):
                part_context = req_split.parts_context(split, index) + (
                    '\n\nArchitecture plan:\n' + json.dumps(
                        {'components': design['components'], 'data_model': design['data_model']},
                        ensure_ascii=False)[:2500])
                if resume:
                    part_context += '\n\n' + resume
                try:
                    part_state = planner.run(part_context, replan=True, files=accumulated,
                                            event_sink=event_sink)
                except Exception as part_error:
                    journal.add('plan-engine', 'part %d failed: %s' % (index + 1, str(part_error)[:120]),
                                ok=False)
                    part_state = {'board': {'goal': part_context, 'tasks': []}, 'verify': {},
                                  'files': accumulated, 'status_counts': {}, 'events': [],
                                  'all_done': False}
                accumulated = part_state.get('files') or accumulated
                states.append(part_state)
                journal.add('plan-engine', 'part %d/%d executed' % (index + 1, len(split['parts'])),
                            status_counts=part_state.get('status_counts'))
            state = req_split.merge_states(states)
            state['board']['goal'] = goal
        else:
            state = planner.run(goal_context, replan=True, event_sink=event_sink)
    except Exception as error:
        journal.add('plan-engine', 'execution failed: %s' % str(error)[:160], ok=False)
        out = {
            'ok': False, 'files': [], 'status_counts': {'unverified': 1}, 'verify': {},
            'quality': {}, 'engine_checks': {}, 'diagnostics': [], 'artifact': None,
            'board': {'goal': goal, 'tasks': [], 'parallel': False},
            'requirements': requirements, 'design': design, 'review': review,
            'goal_original': goal,
            'goal_parts': [pt['title'] for pt in split['parts']] if split['split'] else [],
            'decision_log': log.entries(),
            'journal': list(journal.entries),
            'failed_phase': 'plan-engine', 'error': str(error)[:200],
            'error_type': type(error).__name__,
            'traceback_tail': traceback.format_exc()[-600:],
        }
        if project_id:
            out['memory'] = {'decisions': memory.decisions(project_id),
                             'checkpoints': memory.checkpoints(project_id),
                             'history': memory.runs(project_id)}
        return out
    for event in state.get('events', []):
        journal.add('plan-engine', '%s %s' % (event.get('phase'), event.get('task') or ''),
                    **{k: v for k, v in event.items() if k not in ('phase', 'task')})
    journal.add('plan-engine', 'execution finished',
                status_counts=state.get('status_counts'), all_done=state.get('all_done'))
    if project_id:
        try:
            memory.checkpoint(project_id, 'plan-engine-%d' % int(time.time()),
                              state.get('files') or [], board=state.get('board'),
                              note='checkpoint после создания файлов')
            journal.add('memory', 'checkpoint after plan-engine saved')
        except Exception as error:
            journal.add('memory', 'checkpoint failed: %s' % str(error)[:120], ok=False)

    journal.mark_start('diagnostics', 'поиск и исправление ошибок')
    # ---- 7) diagnostics second wave for failed tasks ----
    diagnostics_report = []
    board = state['board']
    failed = [t for t in board['tasks'] if t['status'] == 'failed']
    if failed and executor_factory is not None:
        journal.add('diagnostics', 'root-cause wave for %d failed tasks' % len(failed))
        for task in failed[:4]:
            evidence = diagnostics.root_cause_analysis(
                '; '.join(str(o.get('detail', ''))[:200]
                          for o in state['verify'].get(task['id'], [])),
                state['files'], gateway=gateway)
            journal.add('diagnostics', 'root cause %s' % task['id'],
                        kind=evidence['classified']['kind'],
                        hypotheses=[h['hypothesis'][:80] for h in evidence['hypotheses'][:2]])

            def repair_fn(attempt, files, outcomes, evidence=evidence, task=task):
                note = ('Task %s fails. Root cause analysis: %s. Failure: %s. '
                        'Return ONLY changed files from %s. '
                        'Shape: {"files":[{"path":"relative/path","content":"full text"}]}.'
                        % (task['id'], [h['hypothesis'] for h in evidence['hypotheses'][:2]],
                           [str(o.get('detail', ''))[:200] for o in outcomes], sorted(task['files'])))
                try:
                    data, _model = planner._validated(
                        'debugger', note,
                        json.dumps({'goal': goal, 'files': [f['path'] for f in files][:40]}),
                        lambda raw: aw_validate_files(raw))
                except Exception:
                    return []
                allowed = set(task['files']) | {f['path'] for f in files}
                return [f for f in data if f['path'] in allowed]

            def run_verify(files, scope=None, task=task):
                return planning.run_verify(['tests'], files, executor_factory,
                                           scope=list(task['files']))

            result = diagnostics.fix_and_verify(task['id'], state['files'], task.get('verify', []),
                                                run_verify, repair_fn)
            state['files'] = result['files']
            diagnostics_report.append({'task': task['id'], 'ok': result['ok'],
                                       'attempts': result['attempts'],
                                       'regressions': result['regressions'],
                                       'history': result['history'][-2:]})
            if result['ok']:
                task['status'] = 'done'
            journal.add('diagnostics', 'fix wave %s -> %s' % (task['id'], 'done' if result['ok'] else 'failed'),
                        attempts=result['attempts'], regressions=result['regressions'])

    # ---- 8) integrity: interfaces + coordinator verdict ----
    interfaces = coordinator.verify_interfaces(state['files'], design)
    conflicts = coordinator.detect_conflicts(board.get('tasks', []))
    integrity = coordinator.integrity_report(board, state['files'], design)
    journal.add('coordinator', 'integrity report', ok=integrity['ok'],
                issues=integrity['issues'][:6], conflicts=conflicts[:4])

    # ---- 9) quality ----
    quality_result = None
    try:
        quality_result = quality.run_quality(
            state['files'], executor_factory=executor_factory,
            allow_trusted_execution=executor_factory is not None)
        journal.add('quality', 'general checks executed',
                    findings=quality_result.get('findings'),
                    tool_calls=quality_result.get('tool_calls'))
    except Exception as error:
        journal.add('quality', 'general checks failed to run: %s' % str(error)[:120], ok=False)

    # ---- 10) game/engine checks when applicable ----
    kind = build_kind if build_kind != 'auto' else _auto_build_kind(state['files'])
    engine = _engine_for(kind, state['files'])
    engine_result = None
    if engine:
        engine_result = game_dev.engine_checks(engine, state['files'],
                                               executor_factory=executor_factory)
        journal.add('engine', 'engine checks (%s)' % engine, ran=engine_result['ran'],
                    ok=engine_result['ok'], refusal=engine_result.get('refusal'))
    elif kind == 'godot_pc':
        engine_result = game_dev.engine_checks('godot4', state['files'],
                                               executor_factory=executor_factory)
        journal.add('engine', 'engine checks (godot4)', ran=engine_result['ran'],
                    ok=engine_result['ok'], refusal=engine_result.get('refusal'))

    # ---- 11) build ----
    build_result = None
    try:
        build_result = builders.build_bundle(kind, state['files'], name='autonomous')
        journal.add('build', 'packaging kind=%s' % kind, ok=build_result.get('ok'),
                    artifact=(build_result.get('artifact') or {}).get('name'),
                    refusals=build_result.get('refusals'))
    except builders.BuildError as error:
        journal.add('build', 'packaging refused: %s' % str(error)[:150], ok=False)

    # ---- 12) optional web check ----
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

    # ---- 13) long-term memory ----
    if project_id:
        try:
            memory.record_run(project_id, {
                'goal': goal, 'ok': None, 'status_counts': state.get('status_counts'),
                'build_kind': kind,
                'journal_head': [e['phase'] for e in journal.entries[:12]],
                'file_hashes': {f['path']: len(f['content']) for f in state['files'][:200]}})
            memory.record_version(project_id, state['files'], note='autonomous cycle')
            memory.checkpoint(project_id, 'auto-%d' % int(time.time()), state['files'],
                              board=board, note='post-cycle checkpoint')
            journal.add('memory', 'run, version and checkpoint saved', project_id=project_id)
        except Exception as error:
            journal.add('memory', 'save failed: %s' % str(error)[:120], ok=False)

    counts = state.get('status_counts') or {}
    ok = bool(state.get('all_done')) and (build_result or {}).get('ok') is not False \
        and (engine_result is None or engine_result.get('ran') is not False or
             engine_result.get('ok') is True or (build_result or {}).get('ok'))
    journal.add('finish', 'cycle complete', ok=ok)
    return {
        'ok': ok, 'board': state['board'], 'files': state['files'],
        'verify': state['verify'], 'status_counts': counts,
        'blocked': state.get('blocked'), 'final_tests': state.get('final_tests'),
        'requirements': requirements, 'design': design, 'review': review,
        'goal_original': goal,
        'goal_parts': [pt['title'] for pt in split['parts']] if split['split'] else [],
        'decision_log': log.entries(), 'components': components, 'conflicts': conflicts,
        'interfaces': interfaces, 'integrity': integrity,
        'diagnostics': diagnostics_report,
        'quality': quality_result, 'engine_checks': engine_result,
        'build': build_result, 'webcheck': webcheck,
        'build_kind': kind, 'journal': journal.entries,
        'memory': ({'decisions': memory.decisions(project_id),
                    'checkpoints': memory.checkpoints(project_id),
                    'history': memory.runs(project_id)} if project_id else {})}


def aw_validate_files(raw):
    """Local wrapper reusing agent_workflow's file validator (no duplication)."""
    import agent_workflow as aw
    return aw.validate_files(raw.get('files') if isinstance(raw, dict) else raw)
