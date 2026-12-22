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


def _is_transient_error(error):
    """Temporary model/HTTP availability problems (429/524/5xx, timeouts).

    Per specification these are NEVER converted into an ordinary task result:
    they propagate to the Worker pause/retry mechanism; after the attempts are
    exhausted the job ends paused/failed with the honest reason. Delegates to
    the canonical classifier in agent_workflow (covers 'Model unavailable:
    TimeoutError' — the exact string that silently killed job 234366f0)."""
    import agent_workflow as aw
    return aw.is_transient_error(error)


CYCLE_CHECKPOINT = 'cycle-checkpoint.json'
REVISE_LIMIT = 2   # bounded design revise cycles (no endless redesigning)


def _load_cycle_ckpt(work_root, goal):
    try:
        data = json.loads((Path(work_root) / CYCLE_CHECKPOINT).read_text(encoding='utf-8'))
        if data.get('version') == 1 and data.get('goal') == goal:
            return data
    except Exception:
        pass
    return {}


def _cleanup_cycle_ckpt(work_root):
    """A returned run is OVER (success or structured failure): remove the stage
    checkpoint. Checkpoints survive only unfinished runs (raise -> pause/crash),
    which is exactly when a resume must not redo confirmed work."""
    try:
        (Path(work_root) / CYCLE_CHECKPOINT).unlink()
    except OSError:
        pass


def _save_cycle_ckpt(work_root, goal, stages, artifacts):
    """Atomic stage checkpoint: a crash resumes from the last CONFIRMED stage.
    Returns False on failure — the caller reports it instead of staying silent
    (silent failures caused full re-runs with zero visible progress)."""
    try:
        path = Path(work_root) / CYCLE_CHECKPOINT
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps({'version': 1, 'goal': goal, 'stages': list(stages),
                                   'artifacts': artifacts}, ensure_ascii=False),
                       encoding='utf-8')
        tmp.replace(path)
        return True
    except Exception:
        return False


def materialize_files(work_root, files):
    """Write the generated project to work_root/files/ as REAL files before the
    checkpoint is cleaned up. Closes the loss window where a crash between the
    run return and the job finish discarded every file (they lived only in the
    result record and the just-deleted checkpoint)."""
    root = Path(work_root) / 'files'
    written = []
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError:
        return written
    for f in files or []:
        rel = str(f.get('path') or '')
        if not rel or rel.startswith('/') or '..' in rel.split('/'):
            continue  # never escape the project root
        target = root / rel
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + '.tmp')
            tmp.write_text(str(f.get('content') or ''), encoding='utf-8')
            tmp.replace(target)
            written.append(rel)
        except OSError:
            continue
    return written


def checkpoint_snapshot(work_root):
    """Durable evidence for error results: files/verify/board/repair history
    recovered from the stage checkpoints — an error result NEVER loses what was
    built or why checks failed (spec: never hide the causes)."""
    root = Path(work_root)
    out = {'files': [], 'verify': {}, 'board': {}, 'status_counts': {},
           'repair_history': []}
    try:
        data = json.loads((root / CYCLE_CHECKPOINT).read_text(encoding='utf-8'))
        arts = dict(data.get('artifacts') or {})
    except Exception:
        arts = {}
    if arts.get('files'):
        for key in out:
            if arts.get(key):
                out[key] = arts[key]
        return out
    candidates = sorted(root.glob('plan-run-part*.json'),
                        key=lambda p: int(p.stem.split('part')[-1])
                        if p.stem.split('part')[-1].isdigit() else -1)
    candidates.append(root / 'plan' / 'plan-run-checkpoint.json')
    for candidate in candidates:
        try:
            data = json.loads(candidate.read_text(encoding='utf-8'))
        except Exception:
            continue
        if isinstance(data.get('files'), list) and data['files']:
            out['files'] = data['files']
            out['board'] = data.get('board') or {}
            out['verify'] = data.get('verify') or {}
            out['repair_history'] = data.get('repair_history') or []
            break
    return out


def _failure_category(verdict, failed_phase=None):
    """Категория неисправимой ошибки (спецификация: определять категорию)."""
    mandatory = ' '.join(verdict.get('mandatory_failures') or [])
    if 'сборка' in mandatory:
        return 'build_failed'
    if 'тесты провалены' in mandatory or 'финальный прогон' in mandatory:
        return 'verification_failed'
    if 'тесты не выполнялись' in mandatory or 'заблокированы' in mandatory:
        return 'tests_missing'
    if 'запуск' in mandatory:
        return 'launch_failed'
    if 'целостность' in mandatory:
        return 'integrity_failed'
    if 'движок' in mandatory:
        return 'engine_unavailable'
    if 'Quality Engine' in mandatory:
        return 'quality_check_failed'
    if 'задачи не завершены' in mandatory:
        return 'generation_or_planning_failed'
    return ('stage_failed:%s' % failed_phase) if failed_phase else 'unknown'


def _final_verdict(board, verify, final_tests, integrity, quality_result, engine_result,
                   engine_required, engine_label, build_result, build_error,
                   status_counts, all_done, launch_result=None):
    """Honest end-of-run verdict (technical specification).

    Success requires EVERY mandatory step: all tasks done, tests really
    executed and passed (missing tests are never success), component test
    coverage, interface integrity, Quality Engine executed, a successful
    build, and engine checks where the project type requires them.
    Environment limitations are reported as limitations AND block success —
    a check that did not run is never counted as passed."""
    tests = {'passed': 0, 'failed': 0, 'not_run': 0, 'blocked': 0}
    failed_tests, unrun_tests, blocked_tests = [], [], []
    for tid, outcomes in (verify or {}).items():
        for o in outcomes:
            if not str(o.get('spec', '')).startswith('tests'):
                continue
            status = o.get('status')
            if status not in tests:
                status = ('passed' if o.get('ok') else
                          ('not_run' if o.get('ok') is None else 'failed'))
            tests[status] = tests.get(status, 0) + 1
            if status == 'failed':
                failed_tests.append(tid)
            elif status == 'not_run' and o.get('ok') is False:
                unrun_tests.append(tid)
            elif status == 'blocked':
                blocked_tests.append(tid)
    missing_coverage = []
    for task in (board or {}).get('tasks', []):
        if 'tests' not in (task.get('verify') or []):
            continue
        code = [f for f in task.get('files', [])
                if f.endswith('.py') and not f.split('/')[-1].startswith('test_')]
        if not code:
            continue
        ran = any(str(o.get('spec', '')).startswith('tests')
                  and o.get('status') in ('passed', 'failed')
                  for o in (verify or {}).get(task['id'], []))
        if not ran:
            missing_coverage.append(task['id'])
    integrity_state = 'passed' if (integrity or {}).get('ok') else 'failed'
    if quality_result is None:
        quality_state = 'not_run'
    elif quality_result.get('ok') is False:
        quality_state = 'failed'
    else:
        quality_state = 'passed'
    if build_error:
        build_state, build_note = 'failed', build_error[:160]
    elif build_result is None:
        build_state, build_note = 'not_run', 'сборка не выполнялась'
    elif build_result.get('ok') is True:
        build_state, build_note = 'passed', ''
    elif build_result.get('refusals'):
        build_state = 'limited'
        build_note = '; '.join(str(r) for r in build_result['refusals'])[:160]
    else:
        build_state, build_note = 'failed', 'сборка вернула ok=false'
    engine_note = str((engine_result or {}).get('refusal') or '')[:160]
    if not engine_required:
        engine_state = 'not_required'
    elif engine_result is None:
        engine_state, engine_note = 'not_run', 'проверки движка не выполнялись'
    elif engine_result.get('ran') is False:
        engine_state = 'limited'
    elif engine_result.get('ok'):
        engine_state = 'passed'
    else:
        engine_state = 'failed'

    launch = launch_result or {}
    launch_state = launch.get('status') or 'not_run'
    mandatory = []
    if not all_done or status_counts.get('failed') or status_counts.get('pending'):
        mandatory.append('не все задачи завершены: %s' % status_counts)
    if tests['failed'] or failed_tests:
        mandatory.append('тесты провалены (failed): %s' % sorted(set(failed_tests))[:6])
    if tests['blocked'] or blocked_tests:
        mandatory.append('тесты заблокированы (blocked): безопасный исполнитель не выдан')
    if unrun_tests or missing_coverage:
        mandatory.append('тесты не выполнялись (not_run) для: %s'
                         % sorted(set(unrun_tests) | set(missing_coverage))[:6])
    final_failed = [o for o in (final_tests or [])
                    if isinstance(o, dict) and not o.get('ok')] if final_tests else []
    if final_tests is not None and final_failed:
        mandatory.append('финальный прогон тестов не пройден: %s'
                         % str(final_failed[0].get('detail'))[:120])
    if integrity_state != 'passed':
        mandatory.append('нарушена целостность архитектуры/интерфейсов: %s'
                         % str((integrity or {}).get('issues'))[:160])
    if quality_state != 'passed':
        mandatory.append('Quality Engine: обязательная проверка не выполнена (%s)' % quality_state)
    if build_state == 'failed':
        mandatory.append('сборка завершилась ошибкой: %s' % build_note)
    elif build_state == 'not_run':
        mandatory.append('сборка не выполнялась — проверка обязательна')
    if engine_required and engine_state != 'passed':
        mandatory.append('проверки движка (%s) не пройдены: %s' % (engine_state, engine_note))
    if launch_state not in ('passed', 'not_required'):
        mandatory.append('запуск приложения не подтверждён (%s): %s'
                         % (launch_state, str(launch.get('detail'))[:120]))

    limitations = []
    if build_state == 'limited':
        limitations.append('сборка — ограничение среды: %s' % build_note)
    if engine_state == 'limited':
        limitations.append('движок «%s» недоступен в этой среде: %s' % (engine_label, engine_note))
    for refusal in (build_result or {}).get('refusals') or []:
        limitations.append('сборка (отказ): %s' % str(refusal)[:160])
    findings = (quality_result or {}).get('findings')
    if isinstance(findings, dict):
        total_findings = sum(len(v) if isinstance(v, (list, dict)) else int(v or 0)
                             for v in findings.values())
    elif isinstance(findings, (list, tuple, set)):
        total_findings = len(findings)
    elif isinstance(findings, (int, float)):
        total_findings = int(findings)
    else:
        total_findings = 0
    if total_findings:
        limitations.append('Quality Engine: замечаний %d (см. отчёт quality)' % total_findings)
    component_failed = sorted({o.get('spec') for outs in (verify or {}).values()
                               for o in outs
                               if str(o.get('spec', '')).split(':')[0]
                               in ('syntax', 'imports', 'structure', 'component')
                               and not o.get('ok')})
    gates = [
        {'stage': 'tasks',
         'status': 'passed' if all_done and not (status_counts.get('failed')
                                                 or status_counts.get('pending')) else 'failed',
         'detail': str(status_counts)},
        {'stage': 'component_checks', 'status': 'failed' if component_failed else 'passed',
         'detail': ', '.join(str(s) for s in component_failed[:6]) or 'syntax/imports/structure ok'},
        {'stage': 'tests', 'status': 'passed' if tests['passed'] and not (tests['failed'] or
               tests['not_run'] or tests['blocked']) else
         ('not_run' if not tests['passed'] else 'failed'),
         'detail': str(tests)},
        {'stage': 'integrity', 'status': integrity_state,
         'detail': str((integrity or {}).get('issues'))[:120]},
        {'stage': 'quality', 'status': quality_state, 'detail': 'Quality Engine'},
        {'stage': 'build', 'status': build_state, 'detail': build_note},
        {'stage': 'launch', 'status': launch_state,
         'detail': str(launch.get('detail'))[:120]},
        {'stage': 'engine', 'status': engine_state, 'detail': engine_note},
    ]
    verdict = {
        'tasks': {'total': len((board or {}).get('tasks', [])),
                  'done': status_counts.get('done', 0),
                  'failed': status_counts.get('failed', 0),
                  'pending': status_counts.get('pending', 0)},
        'tests': tests,
        'test_coverage': {'missing': sorted(set(missing_coverage)),
                          'unrun': sorted(set(unrun_tests))},
        'integrity': integrity_state,
        'quality': quality_state,
        'build': build_state,
        'engine': engine_state,
        'launch': launch_state,
        'gates': gates,
        'limitations': limitations,
        'mandatory_failures': mandatory,
    }
    return (not mandatory), verdict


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
                   browser_factory=None, event_sink=None, cancel_check=None):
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
    # stage checkpoints: a crash/pause resumes from the last CONFIRMED stage and
    # never reruns model work that already finished (spec: no duplicated work)
    ckpt = _load_cycle_ckpt(work_root, goal)
    done_stages = list(ckpt.get('stages') or [])
    arts = dict(ckpt.get('artifacts') or {})

    def mark_stage(name, **extra):
        if name not in done_stages:
            done_stages.append(name)
        arts.update(extra)
        if not _save_cycle_ckpt(work_root, goal, done_stages, arts):
            journal.add('checkpoint', 'чекпоинт этапа %s не сохранён — прогресс '
                        'может потеряться при сбое' % name, ok=False)

    try:
        if 'requirements' in done_stages and isinstance(arts.get('requirements'), dict):
            requirements = arts['requirements']
            journal.add('requirements', 'этап восстановлен из контрольной точки '
                        '(успешные этапы не перезапускаются)',
                        functional=len(requirements.get('functional') or []))
        else:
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
            mark_stage('requirements', requirements=requirements)
        phase_cursor = 'architecture'
        journal.mark_start('architecture', 'проектирование архитектуры')
        goal_view = req_split.digest(split) if split['split'] else goal
        if 'architecture' in done_stages and isinstance(arts.get('design'), dict):
            design, review = arts['design'], arts.get('review') or {'verdict': 'pass'}
            journal.add('architecture', 'этап восстановлен из контрольной точки '
                        '(успешные этапы не перезапускаются)',
                        components=[c['name'] for c in design['components']])
        else:
            # every CONFIRMED piece is checkpointed immediately: a timeout in
            # review/refine must never discard the produced design (job 234366f0
            # lost the whole stage and rebuilt nothing)
            design = arts.get('design') if isinstance(arts.get('design'), dict) else None
            review = arts.get('review') if isinstance(arts.get('review'), dict) else None
            if design is not None:
                journal.add('architecture', 'этап восстановлен из контрольной точки '
                            '(успешные этапы не перезапускаются)',
                            components=[c['name'] for c in design['components']])
            else:
                design = intelligence.design_architecture(goal_view, requirements, gateway,
                                                          existing=existing_map)
                journal.add('architecture', 'design produced',
                            components=[c['name'] for c in design['components']],
                            choices=[c['chosen'] for c in design['technology_choices']],
                            model=design.get('model'))
                mark_stage('architecture-draft', design=design, review=None,
                           review_cycles=0)
            if review is not None:
                journal.add('design-review', 'review restored from checkpoint',
                            verdict=review.get('verdict'))
            else:
                phase_cursor = 'design-review'
                review = intelligence.self_check_design(goal_view, requirements, design, gateway)
                journal.add('design-review', 'review verdict: %s' % review['verdict'],
                            issues=review['issues'][:5], model=review.get('model'))
                mark_stage('architecture-reviewed', design=design, review=review)
            cycles = int(arts.get('review_cycles') or 0)
            while (review.get('verdict') == 'revise' and review.get('issues')
                   and cycles < REVISE_LIMIT):
                phase_cursor = 'design'
                cycles += 1
                design = intelligence.refine_design(goal_view, requirements, design, review, gateway)
                journal.add('architecture', 'design refined after review',
                            cycle=cycles, components=[c['name'] for c in design['components']],
                            model=design.get('model'))
                mark_stage('architecture-draft', design=design, review=None,
                           review_cycles=cycles)
                phase_cursor = 'design-review'
                review = intelligence.self_check_design(goal_view, requirements, design, gateway)
                journal.add('design-review', 'review verdict: %s' % review['verdict'],
                            cycle=cycles, issues=review['issues'][:5],
                            model=review.get('model'))
                mark_stage('architecture-reviewed', design=design, review=review,
                           review_cycles=cycles)
            if review.get('verdict') == 'revise':
                journal.add('design-review',
                            'revisions still requested after %d cycle(s) — continuing '
                            'with the refined design (bounded)' % cycles, ok=False)
            mark_stage('architecture', design=design, review=review, review_cycles=cycles)
    except Exception as error:
        if _is_transient_error(error):
            raise  # temporary model outage (429/524) -> pause/retry machinery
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
            'state': 'done_with_errors',
            'limitations': ['этап «%s» завершился ошибкой' % phase_cursor],
            'failure_category': 'stage_failed:%s' % phase_cursor,
            'repair_history': [],
            'verdict': {'mandatory_failures': ['%s: %s' % (phase_cursor, str(error)[:120])],
                        'limitations': [], 'tests': {}, 'tasks': {}, 'test_coverage': {},
                        'integrity': 'not_run', 'quality': 'not_run', 'build': 'not_run',
                        'engine': 'not_required', 'launch': 'not_run', 'gates': []},
        }
        if project_id:
            out['memory'] = {'decisions': memory.decisions(project_id),
                             'checkpoints': memory.checkpoints(project_id),
                             'history': memory.runs(project_id)}
        materialize_files(work_root, out.get('files') or [])
        _cleanup_cycle_ckpt(work_root)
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
    goal_key = goal_context        # STABLE checkpoint key (no volatile resume)
    if resume:
        goal_context += '\n\n' + resume

    # ---- 6) execution via the Planning Engine ----
    journal.mark_start('plan-engine', 'создание файлов, код и тесты')
    planner = planning.PlanExecutor(gateway, work_root / 'plan',
                                    executor_factory=executor_factory,
                                    cancel_check=cancel_check)
    try:
        if 'plan-engine' in done_stages and isinstance(arts.get('board'), dict):
            state = {'board': arts['board'], 'files': arts.get('files') or [],
                     'verify': arts.get('verify') or {},
                     'status_counts': arts.get('status_counts') or {},
                     'all_done': arts.get('all_done'),
                     'blocked': arts.get('blocked'), 'final_tests': arts.get('final_tests'),
                     'events': []}
            journal.add('plan-engine', 'этап восстановлен из контрольной точки '
                        '(успешные этапы не перезапускаются)',
                        status_counts=state.get('status_counts'))
        elif split['split']:
            # long goal: feed the planning system part by part, carrying the
            # generated files forward so later parts build on earlier ones
            states, accumulated = [], []
            for index in range(len(split['parts'])):
                part_context = req_split.parts_context(split, index) + (
                    '\n\nArchitecture plan:\n' + json.dumps(
                        {'components': design['components'], 'data_model': design['data_model']},
                        ensure_ascii=False)[:2500])
                part_key = part_context   # STABLE key: resume text must not
                if resume:                # invalidate the checkpoint (volatile
                    part_context += '\n\n' + resume   # timestamps change per run)
                try:
                    part_state = planner.run(part_context, replan=True, files=accumulated,
                                            event_sink=event_sink,
                                            checkpoint_path=str(work_root / ('plan-run-part%d.json' % index)),
                                            checkpoint_key=part_key)
                except Exception as part_error:
                    if _is_transient_error(part_error):
                        raise  # temporary model outage -> pause/retry machinery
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
            state = planner.run(goal_context, replan=True, event_sink=event_sink,
                                checkpoint_path=str(work_root / 'plan' / 'plan-run-checkpoint.json'),
                                checkpoint_key=goal_key)
        mark_stage('plan-engine', board=state.get('board'), files=state.get('files'),
                   verify=state.get('verify'), status_counts=state.get('status_counts'),
                   all_done=state.get('all_done'), blocked=state.get('blocked'),
                   final_tests=state.get('final_tests'))
        # durable copy IMMEDIATELY after generation: any later crash (diagnostics,
        # quality, job-finish race) keeps the built files on disk
        materialize_files(work_root, state.get('files') or [])
    except Exception as error:
        if _is_transient_error(error) or (cancel_check is not None and cancel_check()):
            raise  # 429/524/5xx or cancellation -> pause/retry or stop machinery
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
            'state': 'done_with_errors',
            'limitations': ['этап «plan-engine» завершился ошибкой'],
            'failure_category': 'stage_failed:plan-engine',
            'repair_history': (locals().get('state') or {}).get('repair_history') or [],
            'verdict': {'mandatory_failures': ['plan-engine: %s' % str(error)[:120]],
                        'limitations': [], 'tests': {}, 'tasks': {}, 'test_coverage': {},
                        'integrity': 'not_run', 'quality': 'not_run', 'build': 'not_run',
                        'engine': 'not_required', 'launch': 'not_run', 'gates': []},
        }
        if project_id:
            out['memory'] = {'decisions': memory.decisions(project_id),
                             'checkpoints': memory.checkpoints(project_id),
                             'history': memory.runs(project_id)}
        materialize_files(work_root, out.get('files') or [])
        _cleanup_cycle_ckpt(work_root)
        return out
    for event in state.get('events', []):
        journal.add('plan-engine',
                    str(event.get('detail') or event.get('phase') or ''),
                    **{k: v for k, v in event.items()
                       if k not in ('phase', 'task', 'detail', 'step')})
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

    if cancel_check is not None and cancel_check():
        raise RuntimeError('Job cancelled')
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
                contract_note = ''
                try:
                    import contract as _contract
                    verdict = _contract.check_contracts(files)
                    relevant = [v for v in verdict['violations']
                                if v['path'] in set(task['files'])
                                or set(v.get('related') or []) & set(task['files'])]
                    if relevant:
                        contract_note = '\n' + _contract.contract_summary(relevant)[:1500]
                except Exception:
                    contract_note = ''
                note = ('Task %s fails. Root cause analysis: %s. Failure: %s. '
                        'Return ONLY changed files from %s. '
                        'Shape: {"files":[{"path":"relative/path","content":"full text"}]}.'
                        % (task['id'], [h['hypothesis'] for h in evidence['hypotheses'][:2]],
                           [str(o.get('detail', ''))[:200] for o in outcomes], sorted(task['files']))
                        + contract_note)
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
    build_result, build_error = None, None
    try:
        build_result = builders.build_bundle(kind, state['files'], name='autonomous')
        journal.add('build', 'packaging kind=%s' % kind, ok=build_result.get('ok'),
                    artifact=(build_result.get('artifact') or {}).get('name'),
                    refusals=build_result.get('refusals'))
    except builders.BuildError as error:
        build_error = str(error)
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

    # ---- 12b) launch check (Quality Gate: приложение должно запускаться) ----
    launch_result = None
    try:
        launch_result = quality.launch_check(
            state['files'], executor_factory,
            engine_checks=engine_result if (engine or kind == 'godot_pc') else None)
        journal.add('launch', 'app launch check: %s' % launch_result.get('status'),
                    ok=launch_result.get('status') == 'passed',
                    status=launch_result.get('status'),
                    info=str(launch_result.get('detail'))[:160])
    except Exception as error:
        launch_result = {'status': 'failed',
                         'detail': 'launch check crashed: %s' % str(error)[:120]}
        journal.add('launch', 'app launch check crashed: %s' % str(error)[:120], ok=False)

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
    # honest verdict: every mandatory step must have really run and passed
    engine_required = bool(engine) or kind == 'godot_pc'
    engine_label = engine or ('godot4' if kind == 'godot_pc' else kind)
    ok, verdict = _final_verdict(
        board=state['board'], verify=state.get('verify') or {},
        final_tests=state.get('final_tests'), integrity=integrity,
        quality_result=quality_result, engine_result=engine_result,
        engine_required=engine_required, engine_label=engine_label,
        build_result=build_result, build_error=build_error,
        status_counts=counts, all_done=bool(state.get('all_done')),
        launch_result=launch_result)
    journal.add('finish', 'cycle complete', ok=ok,
                mandatory_failures=verdict['mandatory_failures'][:6])
    materialize_files(work_root, state['files'])
    _cleanup_cycle_ckpt(work_root)
    return {
        'ok': ok, 'board': state['board'], 'files': state['files'],
        'verdict': verdict, 'limitations': verdict['limitations'],
        'state': 'done' if ok else 'done_with_errors',
        'failed_reason': ('; '.join(verdict['mandatory_failures'][:3]) or None)
                         if not ok else None,
        'failure_category': None if ok else _failure_category(verdict),
        'quality_gate': {'stages': verdict['gates'], 'completed_allowed': ok},
        'repair_history': state.get('repair_history') or [],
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
