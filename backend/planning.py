"""Planning Engine (six-engine program, module 3): board-based planning for
larger projects — decomposition, dependencies, execution control.

- normalize_board: task DAG validation (unique ids, existing deps, no cycles).
- PlanExecutor: runs ready tasks in dependency order, generates each task's
  files with the proven R1 fill_files machinery, verifies with REAL checks
  (unittest in the limited trusted executor + registry tool checks + file
  presence), marks statuses, and performs ONE re-planning round via the
  architect when a task fails verification.

The board is plain JSON so a run can resume with the same board after any
restart (statuses are preserved; done tasks are never re-executed).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'sandbox'))
import agent_workflow as aw  # noqa: E402
import knowledge as kn  # noqa: E402
import tools_registry as tr  # noqa: E402
import contract as contract_mod  # noqa: E402
import multi_agent  # noqa: E402


class PlanningError(aw.WorkflowError):
    pass


def _is_transient_model_error(error):
    """Temporary model/HTTP availability problems (429/524/5xx, timeouts).
    Delegates to the canonical classifier in agent_workflow."""
    return aw.is_transient_error(error)


MAX_TASKS = 50
_DEPS_CACHE = {}          # requirements-hash -> (ok, note); one install per content
DEPS_INSTALL_TIMEOUT = 180


def install_dependencies(requirements_text):
    """Bounded real install of a Python requirements.txt (stage 7).
    Returns (ok, note). Honest failure — never silently skipped or faked.
    Cached per content so repeated verify passes do not re-install."""
    import hashlib, subprocess, tempfile
    key = hashlib.sha1(str(requirements_text).encode('utf-8')).hexdigest()[:16]
    if key in _DEPS_CACHE:
        return _DEPS_CACHE[key]
    tmp = Path(tempfile.mkdtemp(prefix='plan_deps_'))
    (tmp / 'requirements.txt').write_text(str(requirements_text), encoding='utf-8')
    try:
        proc = subprocess.run(
            [sys.executable, '-m', 'pip', 'install', '--quiet',
             '--disable-pip-version-check', '-r', str(tmp / 'requirements.txt')],
            capture_output=True, text=True, timeout=DEPS_INSTALL_TIMEOUT)
        note = '' if proc.returncode == 0 else (proc.stderr or proc.stdout or '')[-300:]
        result = (proc.returncode == 0, note)
    except subprocess.TimeoutExpired:
        result = (False, 'установка зависимостей не уложилась в %ds' % DEPS_INSTALL_TIMEOUT)
    except Exception as error:
        result = (False, str(error)[:200])
    _DEPS_CACHE[key] = result
    return result
MAX_REPAIRS_PER_TASK = 2
MODEL_RETRY_ATTEMPTS = 4       # in-process transient retries per model call
transient_sleep = time.sleep   # seam: tests replace it to stay fast
STATUSES = ('pending', 'done', 'failed')
PATH_RE = re.compile(r'^[A-Za-z0-9_./-]{1,160}$')


def _valid_path(p):
    # a manifest entry must name a FILE: directories ('src/', 'src') can never
    # be produced by generation (live job a000e7cf: task files=['src/'] made
    # every generate round fail with 'Generate exactly these files: src/')
    return (isinstance(p, str) and PATH_RE.fullmatch(p) and not p.startswith('/')
            and '..' not in p.split('/') and not p.endswith('/')
            and p.split('/')[-1] not in ('', '.', '..')
            and not p.split('/')[-1].endswith('.'))


def normalize_board(data):
    """Validate the task DAG; flatten tolerates minor model sloppiness."""
    if not isinstance(data, dict):
        raise PlanningError('Invalid board')
    raw_tasks = data.get('tasks')
    if not isinstance(raw_tasks, list) or not 1 <= len(raw_tasks) <= MAX_TASKS:
        raise PlanningError('Invalid task count')
    tasks, ids = [], set()
    for item in raw_tasks:
        if not isinstance(item, dict):
            raise PlanningError('Invalid task')
        tid = item.get('id')
        if not isinstance(tid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', tid) or tid in ids:
            raise PlanningError('Invalid or duplicate task id')
        ids.add(tid)
        title = item.get('title')
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 300:
            raise PlanningError('Invalid task title')
        deps = item.get('deps') or []
        if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
            raise PlanningError('Invalid deps')
        files = item.get('files') or []
        if not isinstance(files, list):
            raise PlanningError('Invalid task files')
        # Specification: invalid file paths are NEVER dropped silently. The
        # error is recorded and returned to the architect for correction (the
        # call_validated corrective retry feeds this message back to the model).
        bad = [str(p)[:60] for p in files if not isinstance(p, str) or not _valid_path(p)]
        if bad:
            raise PlanningError('task %s: invalid file path(s) %s — declare CONCRETE '
                                'files (e.g. src/app.py), never directories or partial '
                                'paths; absolute paths, spaces, backslashes or ".." '
                                'are not allowed' % (tid, bad[:4]))
        if not files:
            raise PlanningError('task %s: the file manifest is empty — every task must '
                                'declare the files it produces' % tid)
        verify = item.get('verify') or []
        if not isinstance(verify, list) or any(not isinstance(v, str) for v in verify):
            raise PlanningError('Invalid verify list')
        status = item.get('status', 'pending')
        if status not in STATUSES:
            raise PlanningError('Invalid task status')
        tasks.append({'id': tid, 'title': title.strip(), 'deps': list(deps),
                      'files': list(files), 'verify': list(verify), 'status': status})
    claimed = {}
    for task in tasks:
        for path in task['files']:
            if path in claimed:
                raise PlanningError('file conflict: %r is claimed by tasks %s and %s — '
                                    'each file must belong to exactly one task'
                                    % (path, claimed[path], task['id']))
            claimed[path] = task['id']
    # verify semantics: 'file:X' / 'tool:name:path' may only reference files
    # from THIS task's own manifest. A spec pointing at another task's file can
    # never pass the early per-task check (the file is generated later) — live
    # job 1ccde8a8 died exactly this way (t1 verified t4's calculator_test.py).
    owned = {t['id']: set(t['files']) for t in tasks}
    for task in tasks:
        for spec in task['verify']:
            ref = None
            if spec.startswith('file:'):
                ref = spec[5:]
            elif spec.startswith('tool:'):
                parts = spec.split(':', 2)
                if len(parts) == 3:
                    ref = parts[2]
            if ref is None or ref in owned[task['id']]:
                continue
            owner = sorted(tid for tid, paths in owned.items() if ref in paths)
            raise PlanningError(
                "task %s: verify %r references %r which is NOT in this task's "
                "file manifest — add it to this task's 'files' or use 'tests'; "
                "%s" % (task['id'], spec, ref,
                        ('%r is produced by task %s' % (ref, owner[0])) if owner
                        else 'no task produces %r' % ref))
    for task in tasks:
        for dep in task['deps']:
            if dep not in ids:
                raise PlanningError('Unknown dependency %r' % dep)
            if dep == task['id']:
                raise PlanningError('Self dependency')
    order = _topo_order(tasks)
    return {'tasks': tasks, 'order': order}


def _topo_order(tasks):
    by_id = {t['id']: t for t in tasks}
    order, state = [], {}

    def visit(tid, stack):
        if state.get(tid) == 'done':
            return
        if tid in stack:
            raise PlanningError('Dependency cycle: %s' % ' -> '.join(stack + [tid]))
        if state.get(tid) == 'visiting':
            return
        state[tid] = 'visiting'
        for dep in by_id[tid]['deps']:
            visit(dep, stack + [tid])
        state[tid] = 'done'
        order.append(tid)

    for task in tasks:
        visit(task['id'], [])
    return order


def ready_tasks(board):
    """Tasks whose deps are all done and that are still pending."""
    status = {t['id']: t['status'] for t in board['tasks']}
    return [t for t in board['tasks']
            if t['status'] == 'pending' and all(status[d] == 'done' for d in t['deps'])]


def _is_test_path(path):
    """True for python test modules. Accepts the pytest conventions
    test_*.py and *_test.py plus plain tests.py — a file named tests.py was
    silently ignored by the old 'test_' prefix check, which left its tests
    'not_run' and made repair waves blind (capability benchmark R5)."""
    name = Path(path).name
    return name.endswith('.py') and (name.startswith('test') or name.endswith('_test.py'))


def run_verify(verify, files, executor_factory=None, scope=None):
    """Real verification: file presence, registry tools, real unittest runs.

    `scope` limits 'tests' verification to the task's own test modules so a
    task is never blocked by modules that later tasks have not generated yet;
    without scope the full suite runs (aggregate checks)."""
    outcomes = []
    by_path = {f['path']: f['content'] for f in files}
    for spec in verify:
        if spec.startswith('file:'):
            path = spec[5:]
            # presence check: a legitimately empty file (e.g. __init__.py) is
            # still produced; content quality is judged by real tests, not here
            ok = path in by_path and isinstance(by_path[path], str)
            outcomes.append({'spec': spec, 'ok': ok,
                             'status': 'passed' if ok else 'failed'})
        elif spec.startswith('tool:'):
            parts = spec.split(':', 2)
            if len(parts) != 3 or parts[2] not in by_path:
                outcomes.append({'spec': spec, 'ok': False, 'detail': 'bad tool spec'})
                continue
            result = tr.REGISTRY.call(parts[1], {'text': by_path[parts[2]], 'path': parts[2]})
            bad = [e for e in result.get('errors', []) if e]
            tool_ok = result.get('ok', False) and not bad
            outcomes.append({'spec': spec, 'ok': tool_ok,
                             'status': 'passed' if tool_ok else 'failed',
                             'detail': (result.get('errors') or result.get('findings') or [])[:3]})
        elif spec == 'tests' or spec.startswith('tests:'):
            if executor_factory is None:
                outcomes.append({'spec': spec, 'ok': False, 'status': 'blocked',
                                 'detail': 'trusted execution not granted — tests blocked, '
                                           'not passed'})
                continue
            import tempfile
            req = by_path.get('requirements.txt')
            if req:
                dep_ok, dep_note = install_dependencies(req)
                if not dep_ok:
                    outcomes.append({'spec': spec, 'ok': False, 'status': 'blocked',
                                     'detail': 'зависимости не установлены — тесты не '
                                               'запускались: %s' % dep_note})
                    continue
            project_dir = Path(tempfile.mkdtemp(prefix='plan_verify_'))
            for f in files:
                target = project_dir / f['path']
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f['content'])
            executor = executor_factory(project_dir)
            if spec.startswith('tests:'):
                wanted = spec[6:].split(',')
            elif scope is not None:
                wanted = list(scope)
            else:
                wanted = None
            if wanted is None:
                modules = [p[:-3].replace('/', '.') for p in by_path
                           if _is_test_path(p)]
                if not modules:
                    # Specification: missing tests are NEVER success. They are
                    # 'not_run' — failing when testable code exists, and an
                    # honest not-applicable note for assets/config only.
                    testable = [p for p in by_path
                                if p.endswith('.py') and not _is_test_path(p)
                                and Path(p).name != '__init__.py']
                    if testable:
                        outcomes.append({'spec': spec, 'ok': False, 'status': 'not_run',
                                         'detail': 'no tests to run — uncovered testable '
                                                   'modules: %s' % testable[:6]})
                    else:
                        outcomes.append({'spec': spec, 'ok': True, 'status': 'not_run',
                                         'detail': 'no testable code (assets/config only)'})
                    continue
                argv = [sys.executable, '-m', 'unittest'] + modules
            else:
                modules = [p[:-3].replace('/', '.') for p in wanted
                           if p in by_path and _is_test_path(p)]
                if not modules:
                    candidates = wanted if wanted else list(by_path)
                    testable = [p for p in candidates
                                if p.endswith('.py') and not _is_test_path(p)
                                and Path(p).name != '__init__.py']
                    if not testable:
                        outcomes.append({'spec': spec, 'ok': True, 'status': 'not_run',
                                         'detail': 'no testable code in scope (assets/config only)'})
                    else:
                        outcomes.append({'spec': spec, 'ok': False, 'status': 'not_run',
                                         'detail': 'no test modules exercise this task code '
                                                   '%s — tests not run' % testable})
                    continue
                argv = [sys.executable, '-m', 'unittest'] + modules
            result = executor.run(argv)
            ran_ok = result.exit_code == 0 and not result.timed_out
            outcomes.append({'spec': spec, 'ok': ran_ok,
                             'status': 'passed' if ran_ok else 'failed',
                             'detail': (result.stderr or result.stdout or '')[-400:]})
        else:
            outcomes.append({'spec': spec, 'ok': False, 'status': 'failed',
                             'detail': 'unknown verify spec'})
    return outcomes


def component_checks(task_files, all_files):
    """Automatic per-component checks after generation (spec): file structure,
    Python syntax and import/export contracts. Deterministic AST work, REUSING
    coordinator.verify_interfaces — no duplicated checker logic."""
    import coordinator as coord
    outcomes = []
    paths = [f if isinstance(f, str) else f.get('path') for f in task_files]
    by_path = {f['path']: f['content'] for f in all_files}
    for path in paths:
        if not path or path not in by_path or not isinstance(by_path.get(path), str):
            outcomes.append({'spec': 'structure:%s' % path, 'ok': False, 'status': 'failed',
                             'detail': 'file missing after generation'})
    scoped = [f for f in all_files if f['path'] in set(paths)]
    report = coord.verify_interfaces(scoped)
    for problem in report['problems']:
        kind = 'syntax' if problem.get('kind') == 'syntax' else 'imports'
        outcomes.append({'spec': '%s:%s' % (kind, problem.get('path', '?')),
                         'ok': False, 'status': 'failed',
                         'detail': str(problem.get('detail'))[:200]})
    if not outcomes:
        outcomes.append({'spec': 'component', 'ok': True, 'status': 'passed',
                         'detail': 'syntax/imports/structure ok'})
    return outcomes


def _test_scope_for(task_files, all_files):
    """Tests that belong to a task: its own test files plus accumulated tests
    that import the task's modules (cross-file test layout is common)."""
    own = [p for p in task_files if _is_test_path(p)]
    module_refs = {p[:-3].replace('/', '.'): Path(p).stem for p in task_files
                   if p.endswith('.py') and not _is_test_path(p)}
    if not module_refs:
        return own
    import ast as _ast

    def _imports_match(names):
        for name in names:
            for ref, stem in module_refs.items():
                if name == ref or name == stem or name.endswith('.' + stem) or name.endswith('.' + ref):
                    return True
        return False

    extra = []
    for f in all_files:
        path = f['path']
        if path in task_files or not _is_test_path(path):
            continue
        try:
            tree = _ast.parse(f['content'])
        except SyntaxError:
            continue
        for node in _ast.walk(tree):
            names = []
            if isinstance(node, _ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, _ast.ImportFrom) and node.module:
                names = [node.module] + ['%s.%s' % (node.module, a.name) for a in (node.names or [])]
                names += [a.name for a in (node.names or [])]
            if _imports_match(names):
                extra.append(path)
                break
    return own + extra



class PlanExecutor:
    """Executes a task board with real generation and real verification."""

    def __init__(self, gateway, work_root, executor_factory=None, cancel_check=None):
        self.gateway = gateway
        self.work_root = Path(work_root)
        self.work_root.mkdir(parents=True, exist_ok=True)
        self.executor_factory = executor_factory
        self.cancel_check = cancel_check
        self.repair_history = []   # bounded repair attempts with change log
        self.json_only = 'Return only a valid JSON object, no markdown or comments.'

    def _load_run_checkpoint(self, checkpoint_path, goal, key=None):
        """Restore the board + generated files after a pause/crash.

        The checkpoint is keyed by `key or goal`. The KEY MUST BE STABLE across
        resumes: the model-facing goal may carry volatile context (memory
        resume text with timestamps), and an exact-goal match would silently
        discard all finished work and re-plan a divergent board."""
        try:
            data = json.loads(Path(checkpoint_path).read_text(encoding='utf-8'))
            wanted = key or goal
            if data.get('version') == 1 and data.get('key') == wanted \
                    and isinstance(data.get('board'), dict) \
                    and isinstance(data.get('files'), list):
                return {'board': normalize_board(data['board']),
                        'files': [dict(f) for f in data['files']],
                        'verify': data.get('verify') or {},
                        'repair_history': data.get('repair_history') or []}
        except Exception:
            pass
        return None

    def _save_run_checkpoint(self, checkpoint_path, goal, board, accumulated,
                             key=None, verify=None, repair_history=None):
        """Atomic checkpoint. Returns False on failure (the caller must NOT
        stay silent about it — silent best-effort hid no-progress loops)."""
        try:
            path = Path(checkpoint_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix('.tmp')
            tmp.write_text(json.dumps({'version': 1, 'key': key or goal, 'goal': goal,
                                       'board': board, 'files': accumulated,
                                       'verify': verify or {},
                                       'repair_history': repair_history or []},
                                      ensure_ascii=False),
                           encoding='utf-8')
            tmp.replace(path)
            return True
        except Exception:
            return False

    def _validated(self, role, system, user, validator):
        # bounded retries with exponential backoff: the free provider has 429
        # storms. NOTE: real transport 429s surface as WorkflowError (the parent
        # class) — catching only ModelOutputError silently disabled this retry.
        last = None
        for attempt in range(MODEL_RETRY_ATTEMPTS):
            try:
                return aw.AgentWorkflow(self.gateway, self.work_root / 'plan-checkpoint.json').call_validated(
                    role, system, user, validator)
            except aw.WorkflowError as error:
                if not _is_transient_model_error(error):
                    raise
                last = error
                if attempt + 1 < MODEL_RETRY_ATTEMPTS:
                    transient_sleep(8 * (2 ** attempt))
        raise last

    def plan_board(self, goal, previous=None):
        extra = ''
        if previous is not None:
            extra = (' Previous board (keep done tasks and their ids unchanged): '
                     + json.dumps({'tasks': previous['tasks']}, ensure_ascii=False))
        goal_with_knowledge = goal
        context = kn.knowledge_context(goal)
        if context:
            goal_with_knowledge = goal + '\n\n' + context
        data, model = self._validated('architect',
            self.json_only + ' Shape: {"tasks":[{"id":"t1","title":"...","deps":[],"files":["path"],'
            '"verify":["tests"| "file:path" | "tool:name:path"],"status":"pending"}]} with 2..'
            '%d tasks forming a dependency DAG for the goal. EVERY task MUST include a non-empty '
            '"files" array listing the exact paths it creates — never add meta-tasks without files; '
            'valid relative paths only. Use verify "tests" for code tasks. Never claim work ran.%s'
            % (MAX_TASKS, extra),
            goal_with_knowledge, normalize_board)
        return data, model

    def _generate_task_files(self, goal, board, task, accumulated):
        manifest = task['files']
        # batch progress checkpoint: batches already generated survive a
        # 429/timeout mid-task — without it every retry redid the whole task
        # (no-progress loops on big manifests; 'returns to file generation')
        progress_path = self.work_root / ('batch-progress-%s.json' % task['id'])
        existing = []
        try:
            if progress_path.exists():
                saved = json.loads(progress_path.read_text(encoding='utf-8'))
                wanted = set(manifest)
                existing = [dict(f) for f in (saved or [])
                            if isinstance(f, dict) and f.get('path') in wanted
                            and isinstance(f.get('content'), str)]
        except Exception:
            existing = []
        if existing:
            self.last_batch_restored = [f['path'] for f in existing]
        else:
            self.last_batch_restored = []

        def on_batch(files):
            try:
                tmp = progress_path.with_suffix('.tmp')
                tmp.write_text(json.dumps(files, ensure_ascii=False),
                               encoding='utf-8')
                tmp.replace(progress_path)
            except Exception:
                pass  # best-effort side checkpoint
        plan_view = {'tasks': [{'id': t['id'], 'title': t['title']} for t in board['tasks']],
                     'current_task': task['id']}
        # Multi-Agent dispatch: the manifest goes to its specialist profile and
        # every prompt embeds the SAME interface contract (consistent APIs).
        self.last_agent = multi_agent.agent_for_paths(manifest)
        try:
            ctx_result = contract_mod.check_contracts(
                accumulated or [], planned=set(manifest) | {f['path'] for f in accumulated or []})
            agent_note = multi_agent.agent_guidance(self.last_agent,
                                                    context=ctx_result['context'])
        except Exception:
            agent_note = multi_agent.agent_guidance(self.last_agent)
        knowledge = kn.knowledge_context('%s %s %s' % (goal, task.get('title', ''),
                                                       ' '.join(manifest)))
        self.last_knowledge = knowledge
        small_prompt = (agent_note + ' Shape: {"files":[{"path":"relative/path","content":"full text"}]} with EXACTLY '
                        'the files requested in "generate_only", consistent with "files_done". '
                        'Hermetic tests (tempfile, port 0). No secrets; never claim tests ran. '
                        'Imports must WORK for THIS layout: flat sibling modules import directly '
                        '(import shapes); use a package prefix ONLY when the manifest really '
                        'contains that package (__init__.py). Never invent package names; '
                        'never copy example text into code. '
                        'Plain JSON escaping; keep each file under 250 lines.')
        batch_prompt = (agent_note + ' Shape: {"files":[{"path":"relative/path","content":"full text"}]}. Generate ONLY '
                        'the files in "generate_only" — exactly those paths, complete contents. '
                        'Imports must WORK for THIS layout: flat sibling modules import directly '
                        '(import shapes); use a package prefix ONLY when the manifest really '
                        'contains that package (__init__.py). Never invent package names; '
                        'never copy example text into code. '
                        'Plain JSON escaping; keep each file under 250 lines.')
        files, model = aw.fill_files(
            lambda role, system, user, validate: self._validated(role, system, user, validate),
            goal + ('\n\n' + knowledge if knowledge else ''), plan_view, manifest, existing,
            small_prompt, batch_prompt,
            aw.validate_files, validate_batch=lambda lst: aw.validate_files(lst),
            max_batch=2, batch_always=True, on_batch=on_batch)
        try:
            progress_path.unlink()
        except OSError:
            pass
        return files, model

    def _repair_task_files(self, goal, board, task, accumulated, outcomes):
        """One bounded repair attempt for a task whose tests failed — same
        overlay discipline as the Studio improve_safe step. The model may
        return ONLY the files it actually changed (subset of the task files)."""
        failure = '; '.join('%s: %s' % (o['spec'], str(o.get('detail', ''))[:300])
                            for o in outcomes if not o.get('ok'))
        plan_view = {'tasks': [{'id': t['id'], 'title': t['title']} for t in board['tasks']],
                     'current_task': task['id'], 'repair_of': task['id']}
        allowed_paths = sorted({f['path'] for f in accumulated} | set(task['files']))
        # Smart Repair context: contract violations + the interfaces of related
        # files, so the model sees BOTH sides of a broken cross-file contract.
        context_note = ''
        try:
            contract_result = contract_mod.check_contracts(accumulated)
            violations = [v for v in contract_result['violations']
                          if v['path'] in set(task['files'])]
            related_paths = set()
            for v in contract_result['violations']:
                if v['path'] in set(task['files']):
                    related_paths.update(v.get('related') or [])
            ctx = contract_result['context']
            for pth in task['files']:
                related_paths.update(ctx.get('imported_by', {}).get(pth, []))
                related_paths.update(ctx.get('modules', {}).get(pth, {}).get(
                    'imports_resolved', []))
            related_paths.discard(None)
            from project_context import public_api, render_contract
            parts = [contract_mod.contract_summary(violations),
                     render_contract(ctx, limit_files=12)]
            contents = [f for f in accumulated if f['path'] in related_paths][:3]
            for f in contents:
                body = '\n'.join(f['content'].splitlines()[:120])
                parts.append('RELATED FILE %s (adjust both sides if the contract is wrong):\n%s'
                             % (f['path'], body))
            context_note = '\n\n'.join(x for x in parts if x)
        except Exception:
            context_note = ''
        note = (multi_agent.mission('debugger') + '\n\n' + self.json_only +
                ' The verification checks for task %s fail. Failure output: %s. '
                'Return ONLY the files you change so the checks pass (fix the implementation first; '
                'adjust tests only if they assert wrong behavior). The failing cause often lives in a '
                'dependency file created by another task — you may change ANY project file from %s. '
                'Shape: {"files":[{"path":"relative/path","content":"full text"}]}. '
                'Imports must work for THIS layout (flat modules import directly); '
                'never invent package names, never copy example text. Never claim tests ran.'
                % (task['id'], failure, allowed_paths[:40]))
        data, model = self._validated(
            'developer', note,
            json.dumps({'goal': goal, 'plan': plan_view,
                        'project_context': context_note[:6000]}, ensure_ascii=False),
            lambda raw: aw.validate_files(raw.get('files') if isinstance(raw, dict) else raw))
        allowed = set(allowed_paths) | set(task['files'])
        files = [f for f in data if f['path'] in allowed]
        # never silent: the caller logs what the model returned out of manifest
        self.last_repair_dropped = sorted({f['path'] for f in data if f['path'] not in allowed})
        return files, model

    def run(self, goal, board=None, files=None, replan=True, event_sink=None,
            checkpoint_path=None, cancel_check=None, checkpoint_key=None):
        events = []
        cancel_check = cancel_check or getattr(self, 'cancel_check', None)

        def emit(entry):
            """Record an execution event and stream it live (Project Journal).
            Every event carries 'step' and a human-readable 'detail' — raw
            events used to render as 'undefined' in the UI (job journals)."""
            entry.setdefault('step', len(events) + 1)
            if 'detail' not in entry:
                bits = [str(entry.get('phase') or '')]
                if entry.get('task'):
                    bits.append(str(entry['task']))
                for key in ('files', 'failed', 'error', 'dropped', 'after',
                            'tasks', 'done', 'checks', 'model'):
                    val = entry.get(key)
                    if val not in (None, [], ''):
                        bits.append('%s=%s' % (key, ','.join(str(v) for v in val[:6])
                                               if isinstance(val, (list, tuple)) else val))
                entry['detail'] = ' '.join(bits)[:300]
            events.append(entry)
            if event_sink is not None:
                try:
                    event_sink(dict(entry))
                except Exception:
                    pass  # the feed is best-effort; execution never breaks for it
        # resume support FIRST: the checkpoint keeps the board (with done
        # statuses) and generated files, so neither the architect nor finished
        # tasks are ever re-run after a pause/crash/restart
        restored = self._load_run_checkpoint(checkpoint_path, goal,
                                             key=checkpoint_key) if checkpoint_path else None
        if restored is not None:
            board, accumulated = restored['board'], restored['files']
            for t in board['tasks']:  # a resume retries failed work, keeps done
                if t['status'] == 'failed':
                    t['status'] = 'pending'
            emit({'phase': 'checkpoint-restored', 'tasks': len(board['tasks']),
                  'done': sum(1 for t in board['tasks'] if t['status'] == 'done')})
        if board is None:
            board, model = self.plan_board(goal)
            emit({'phase': 'plan', 'model': model, 'tasks': len(board['tasks'])})
        else:
            board = normalize_board(board)
            for t in board['tasks']:  # a fresh session retries failed work
                if t['status'] == 'failed':
                    t['status'] = 'pending'
        accumulated = [dict(f) for f in (accumulated if restored is not None else (files or []))]
        have = {f['path'] for f in accumulated}
        verify_log = dict(restored.get('verify') or {}) if restored is not None else {}
        failed_ids = set()

        def save_checkpoint():
            if checkpoint_path is not None:
                ok = self._save_run_checkpoint(checkpoint_path, goal, board, accumulated,
                                               key=checkpoint_key, verify=verify_log,
                                               repair_history=list(self.repair_history))
                if not ok:
                    emit({'phase': 'checkpoint', 'ok': False,
                          'error': 'чекпоинт не сохранён — прогресс может быть '
                                   'потерян при сбое'})

        for _ in range(MAX_TASKS * 2):
            if cancel_check is not None and cancel_check():
                raise aw.WorkflowError('Job cancelled')
            pending = ready_tasks(board)
            if not pending:
                break
            task = pending[0]
            missing = [p for p in task['files'] if p not in have]
            if missing:
                try:
                    task_files, model = self._generate_task_files(
                        goal, board, {'id': task['id'], 'title': task['title'], 'files': missing},
                        accumulated)
                except aw.WorkflowError as error:
                    if _is_transient_model_error(error):
                        # temporary model outage (429/524/5xx): hand over to the
                        # pause+retry machinery instead of failing the task
                        raise
                    # a generation failure fails THIS task but never aborts the run
                    task['status'] = 'failed'
                    failed_ids.add(task['id'])
                    verify_log.setdefault(task['id'], []).append(
                        {'spec': 'generate', 'ok': False, 'detail': str(error)[:200]})
                    emit({'phase': 'generate-error', 'task': task['id'],
                                   'error': str(error)[:200]})
                    if replan:
                        replan = False
                        prev_status = {t['id']: t['status'] for t in board['tasks']}
                        board, model = self.plan_board(goal, previous=board)
                        for t in board['tasks']:
                            if prev_status.get(t['id']) == 'done':
                                # a done task whose NEW manifest is not fully
                                # generated must regenerate the missing files
                                t['status'] = ('done' if all(p in have for p in t['files'])
                                               else 'pending')
                        emit({'phase': 'replan', 'model': model,
                                       'tasks': len(board['tasks']), 'after': 'generate-error'})
                    continue
                accumulated.extend(task_files)
                have |= {f['path'] for f in task_files}
                save_checkpoint()
                emit({'phase': 'generate', 'task': task['id'], 'files': missing, 'model': model,
                               'agent': getattr(self, 'last_agent', None),
                               'knowledge_attached': bool(getattr(self, 'last_knowledge', ''))})
            outcomes = run_verify([s for s in task['verify'] if s != 'tests'],
                                 accumulated, self.executor_factory, scope=task['files'])
            # manifest completeness: files the task promised but never produced
            missing_manifest = [p for p in task['files'] if p not in have]
            if missing_manifest:
                outcomes.append({'spec': 'manifest', 'ok': False, 'status': 'failed',
                                 'detail': 'file manifest incomplete — not generated: %s'
                                           % missing_manifest[:6]})
            deferred_tests = 'tests' in task['verify']
            verify_log[task['id']] = outcomes + ([{'spec': 'tests', 'ok': None, 'detail': 'deferred'}]
                                                 if deferred_tests else [])
            if all(o['ok'] for o in outcomes):
                task['status'] = 'done'
                save_checkpoint()
                emit({'phase': 'verify', 'task': task['id'], 'ok': True,
                               'deferred_tests': deferred_tests})
            else:
                task['status'] = 'failed'
                failed_ids.add(task['id'])
                save_checkpoint()
                emit({'phase': 'verify', 'task': task['id'], 'ok': False,
                               'failed': [o['spec'] for o in outcomes if not o['ok']]})
                if replan:
                    # exactly one re-planning round for the whole run
                    replan = False
                    prev_status = {t['id']: t['status'] for t in board['tasks']}
                    board, model = self.plan_board(goal, previous=board)
                    for t in board['tasks']:
                        if prev_status.get(t['id']) == 'done':
                            # a done task whose NEW manifest is not fully
                            # generated must regenerate the missing files
                            t['status'] = ('done' if all(p in have for p in t['files'])
                                           else 'pending')
                    # failed ids re-enter the new board as the architect decides —
                    # one honest retry under the re-planned shape
                    emit({'phase': 'replan', 'model': model, 'tasks': len(board['tasks'])})
                # a failed task never blocks the engine: the loop continues with
                # other ready tasks; dependents of failed tasks are reported as
                # blocked instead of silently stalling.

        # deferred 'tests' verification runs once all generation is finished so
        # cross-file test layouts (tests in later tasks) are judged honestly
        if cancel_check is not None and cancel_check():
            raise aw.WorkflowError('Job cancelled')
        for task in board['tasks']:
            if task['status'] != 'done':
                continue

            def recheck(task=task):
                # component verification (syntax/imports/structure) + real tests
                checks = component_checks(task['files'], accumulated)
                if 'tests' in task['verify']:
                    scope = _test_scope_for(task['files'], accumulated) + list(task['files'])
                    checks = checks + run_verify(['tests'], accumulated,
                                                 self.executor_factory, scope=scope)
                # API contract validation: cross-file interface violations that
                # belong to this task are repairable failures, surfaced BEFORE
                # launch (missing exports, wrong arity, frontend/backend drift)
                try:
                    contract_result = contract_mod.check_contracts(accumulated)
                    owned = [v for v in contract_result['violations']
                             if v['path'] in set(task['files'])]
                    for v in owned[:6]:
                        checks.append({'spec': 'contract', 'ok': False,
                                       'status': 'failed', 'detail': v['detail'],
                                       'kind': v['kind'], 'related': v['related']})
                except Exception:
                    pass  # contract validation never blocks verification
                return checks

            outcomes = recheck()
            if not all(o['ok'] for o in outcomes):
                for attempt in range(MAX_REPAIRS_PER_TASK):
                    failed_before = [o['spec'] for o in outcomes if not o['ok']]
                    fixed, model = self._repair_task_files(goal, board, task, accumulated, outcomes)
                    if getattr(self, 'last_repair_dropped', None):
                        emit({'phase': 'repair-oversized', 'task': task['id'],
                                      'dropped': self.last_repair_dropped})
                    if not fixed:
                        self.repair_history.append(
                            {'task': task['id'], 'attempt': attempt + 1, 'files': [],
                             'failed_before': failed_before, 'result': 'no fix returned'})
                        break
                    overlay = {f['path']: f for f in fixed}
                    # no-progress guard: identical bytes = the model changed
                    # nothing — stop instead of burning the remaining attempts
                    before = {f['path']: f['content'] for f in accumulated}
                    if all(before.get(f['path']) == f['content'] for f in fixed):
                        self.repair_history.append(
                            {'task': task['id'], 'attempt': attempt + 1,
                             'files': sorted(overlay), 'failed_before': failed_before,
                             'result': 'no change returned — stopped (no progress)'})
                        emit({'phase': 'repair-nochange', 'task': task['id'],
                                      'attempt': attempt + 1})
                        break
                    accumulated = [overlay.get(f['path'], f) for f in accumulated] + \
                                  [f for f in fixed if f['path'] not in {x['path'] for x in accumulated}]
                    emit({'phase': 'repair', 'task': task['id'], 'model': model,
                                   'attempt': attempt + 1, 'files': sorted(overlay)})
                    outcomes = recheck()
                    self.repair_history.append(
                        {'task': task['id'], 'attempt': attempt + 1, 'files': sorted(overlay),
                         'failed_before': failed_before,
                         'failed_after': [o['spec'] for o in outcomes if not o['ok']]})
                    if all(o['ok'] for o in outcomes):
                        break
            save_checkpoint()
            verify_log[task['id']] = [o for o in verify_log.get(task['id'], []) if o.get('ok') is not None] + outcomes
            if not all(o['ok'] for o in outcomes):
                task['status'] = 'failed'
                emit({'phase': 'verify-late', 'task': task['id'], 'ok': False,
                               'failed': [o['spec'] for o in outcomes if not o['ok']]})
            else:
                emit({'phase': 'verify-late', 'task': task['id'], 'ok': True,
                               'checks': [o['spec'] for o in outcomes]})

        # aggregate check: the FULL suite once at the end when nothing failed
        status_counts = {s: sum(1 for t in board['tasks'] if t['status'] == s) for s in STATUSES}
        blocked = sorted(t['id'] for t in board['tasks'] if t['status'] == 'pending')
        final_tests = None
        if status_counts['failed'] == 0 and status_counts['pending'] == 0 and accumulated:
            final_tests = run_verify(['tests'], accumulated, self.executor_factory)
        if cancel_check is not None and cancel_check():
            raise aw.WorkflowError('Job cancelled')
        if checkpoint_path:
            try:
                Path(checkpoint_path).unlink()
            except OSError:
                pass  # the run FINISHED: nothing left to resume
        return {'board': board, 'files': accumulated, 'verify': verify_log, 'events': events,
                'status_counts': status_counts, 'blocked': blocked, 'final_tests': final_tests,
                'repair_history': list(self.repair_history),
                'all_done': status_counts['failed'] == 0 and status_counts['pending'] == 0}
