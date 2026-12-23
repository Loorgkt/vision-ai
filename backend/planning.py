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

import ast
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
        if isinstance(deps, str):
            deps = [deps]  # minor model sloppiness: one dep as a bare string
        if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
            raise PlanningError('Invalid deps')
        files = item.get('files') or []
        if isinstance(files, str):
            files = [files]  # one file as a bare string — path rules still apply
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
        if isinstance(verify, str):
            verify = [verify]  # one verify spec as a bare string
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
    # tool:name specs must name a REAL registry tool — an invented name crashed
    # run_verify live ('ToolError: Unknown tool'). The error goes back to the
    # architect through the corrective retry.
    known_tools = {t['name'] for t in tr.REGISTRY.list()}
    for task in tasks:
        for spec in task['verify']:
            if not spec.startswith('tool:'):
                continue
            name = spec.split(':', 2)[1] if len(spec.split(':', 2)) == 3 else ''
            if name not in known_tools:
                raise PlanningError(
                    "task %s: verify %r names unknown tool %r — available "
                    "tools: %s" % (task['id'], spec, name,
                                   ', '.join(sorted(known_tools))[:200]))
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


# ---- Smart Repair context (P2) and failure reporting (P3) helpers ----
_IMPORT_LINE_RE = re.compile(r'^\s*(?:from\s+([\w.]+)|import\s+([\w.]+))', re.M)
REPAIR_NEW_FILE_EXTS = ('.py', '.js', '.mjs', '.css', '.html', '.json', '.txt', '.md')
MAX_NEW_FILES_PER_REPAIR = 3


def _excerpt_failures(output, limit=2500):
    """P3: pull failing test names, tracebacks and assert(expected/actual)
    blocks out of a unittest log; passing noise is dropped. Bounded output —
    the repair context gets the error, not the whole log."""
    text = str(output or '')
    starts = [m.start() for m in re.finditer(r'^(?:FAIL|ERROR): ', text, re.M)]
    blocks = []
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(text)
        block = re.split(r'\nRan \d+ test|\n={10,}', text[start:end], maxsplit=1)[0]
        blocks.append(block.strip())
    tail = [ln for ln in text.splitlines()[-4:] if ln.strip()
            and (ln.startswith('FAILED') or ln.startswith('OK') or 'Ran ' in ln)]
    excerpt = '\n'.join(blocks[:6] + tail)
    return excerpt[:limit] if excerpt.strip() else text[-min(limit, 400):]


def _failure_report(outcomes, limit=3000):
    """P3: structured failure summary — check name, error text/traceback,
    expected-vs-actual (assert lines), related files. Bounded."""
    parts = []
    for o in outcomes:
        if o.get('ok'):
            continue
        head = 'CHECK %s [%s]' % (o.get('spec'), o.get('status') or 'failed')
        detail = str(o.get('detail') or '')
        parts.append(head + '\n' + detail[:1100])
        if o.get('related'):
            parts.append('RELATED: %s' % ', '.join(str(r) for r in o['related'][:6]))
    return '\n'.join(parts)[:limit]


def _related_paths(ctx, seed_paths, depth=2):
    """P2: import-graph neighbours of the seed files in BOTH directions
    (who imports them, what they import) up to `depth` hops."""
    modules = ctx.get('modules') or {}
    imported_by = ctx.get('imported_by') or {}
    related, frontier = set(), set(seed_paths)
    for _ in range(depth):
        nxt = set()
        for p in frontier:
            nxt.update(imported_by.get(p) or [])
            nxt.update((modules.get(p) or {}).get('imports_resolved') or [])
        nxt -= frontier
        nxt.discard(None)
        related |= nxt
        frontier = nxt
        if not frontier:
            break
    related -= set(seed_paths)
    return related


def _db_schema_note(files, limit=1800):
    """P2: the SQL schema as the project declares it — every module must agree
    with these table names/columns."""
    chunks = []
    for f in files:
        for m in re.finditer(r'CREATE\s+TABLE[^;]*', f['content'], re.I):
            chunks.append('%s: %s' % (f['path'], ' '.join(m.group(0).split())[:240]))
    return ('DB SCHEMA (all modules must agree with this):\n' + '\n'.join(chunks)[:limit]
            if chunks else '')


def _repair_file_linked(path, content, kept_texts, known_paths):
    """P1 purpose check: a NEW repair file must serve the fix — either the
    edited files import it, or it imports project modules (helper extraction).
    Test modules are admitted by the caller (their purpose is testing)."""
    tail = path[:-3].replace('/', '.').rsplit('.', 1)[-1] if path.endswith('.py') \
        else Path(path).stem
    for text in kept_texts:
        for m in _IMPORT_LINE_RE.finditer(text):
            mod = m.group(1) or m.group(2) or ''
            if tail and (mod == tail or mod.endswith('.' + tail)):
                return True
    if path.endswith('.py'):
        for m in _IMPORT_LINE_RE.finditer(content):
            mod = (m.group(1) or m.group(2) or '').split('.')[0]
            if mod and (mod + '.py' in known_paths
                        or any(k.endswith('/' + mod + '.py') for k in known_paths)):
                return True
    return False


def overlay_signature(files):
    """Stable identity of a repair overlay (paths + contents)."""
    import hashlib
    blob = '\0'.join('%s\0%s' % (f['path'], f['content'])
                     for f in sorted(files, key=lambda x: x['path']))
    return hashlib.sha1(blob.encode('utf-8')).hexdigest()


def _validate_files_strict(raw):
    """P4 REPAIR gate: shape validation (tolerant to flat-map replies) PLUS a
    syntax check for python files. A repair overlay whose .py does not parse
    is a content error — call_validated gives the model one corrective retry
    and NOTHING broken is ever written over existing files. (Generation of NEW
    files keeps the classic flow: component checks catch syntax problems and
    the repair wave fixes them.)"""
    files = aw.validate_files(raw)
    for f in files:
        if f['path'].endswith('.py'):
            try:
                ast.parse(f['content'], filename=f['path'])
            except (SyntaxError, RecursionError, MemoryError, ValueError) as error:
                raise aw.ModelOutputError(
                    'python syntax error in %s: %s — return this file with '
                    'valid syntax (real newlines, plain JSON escaping)'
                    % (f['path'], str(error).split('\n')[0][:160])) from error
    return files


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
            try:
                result = tr.REGISTRY.call(parts[1], {'text': by_path[parts[2]], 'path': parts[2]})
            except Exception as error:  # noqa: BLE001 - unknown tool/tool crash
                # honest failure — an invented tool name must never crash the
                # run (live: plan_run died on ToolError: Unknown tool)
                available = ', '.join(t['name'] for t in tr.REGISTRY.list())[:200]
                outcomes.append({'spec': spec, 'ok': False, 'status': 'failed',
                                 'detail': 'tool check failed: %s (available tools: %s)'
                                           % (str(error)[:120], available)})
                continue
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
            fallback_note = ''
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
                        continue
                    # Bug #4 fix (challenge failure cause): a task whose tests
                    # live in OTHER modules (integration suites that speak HTTP
                    # without importing the code) must not burn repair attempts
                    # on 'tests not run'. Fall back to the project's REAL test
                    # modules — strictly more real testing, never a fake pass;
                    # a testless project is still honestly 'not_run'.
                    all_tests = [p[:-3].replace('/', '.') for p in by_path
                                 if _is_test_path(p)]
                    if not all_tests:
                        outcomes.append({'spec': spec, 'ok': False, 'status': 'not_run',
                                         'detail': 'no test modules exercise this task code '
                                                   '%s — tests not run' % testable})
                        continue
                    modules = all_tests
                    fallback_note = 'fallback: full suite (no test module imports this task code)'
                argv = [sys.executable, '-m', 'unittest'] + modules
            result = executor.run(argv)
            ran_ok = result.exit_code == 0 and not result.timed_out
            # P3: the outcome carries failing test names, tracebacks and
            # assert(expected/actual) lines — bounded, not the whole log.
            detail = ('ran: %s%s\n%s' % (
                ', '.join(modules)[:200],
                ('; ' + fallback_note) if fallback_note else '',
                _excerpt_failures(result.stderr or result.stdout or '')))[:2600]
            outcomes.append({'spec': spec, 'ok': ran_ok,
                             'status': 'passed' if ran_ok else 'failed',
                             'detail': detail})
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
    # Import/export resolution must see the WHOLE project: a helper module
    # created by repair (or by another task) is part of the layout — judging a
    # task's imports against its own files only produced false 'missing
    # module' failures (challenge case api_handlers/_body.py). Problems are
    # still attributed to THIS task's files only.
    report = coord.verify_interfaces(list(all_files))
    owned_paths = set(paths)
    for problem in report['problems']:
        if problem.get('path') not in owned_paths:
            continue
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

    def _admit_repair_file(self, file_obj, overlay, accumulated, admitted):
        """P1: bounded admission of NEW helper modules proposed by repair.
        A new file is accepted only when it (a) has a safe concrete project
        path, (b) is a source/asset type, (c) lives inside the EXISTING project
        layout (no surprise top-level packages), (d) serves the fix (imported
        by the edited files or importing project modules) or is a test module,
        and (e) fits the per-repair budget. Everything else is dropped with a
        reason — the guard keeps its protective role."""
        path = file_obj['path']
        if not _valid_path(path):
            return False, 'invalid path'
        if not path.endswith(REPAIR_NEW_FILE_EXTS):
            return False, 'not a source/asset file type'
        if admitted >= MAX_NEW_FILES_PER_REPAIR:
            return False, 'new-file budget per repair exhausted (%d)' % MAX_NEW_FILES_PER_REPAIR
        parent = str(Path(path).parent)
        known = {f['path'] for f in accumulated}
        if parent not in ('.', ''):
            prefix = parent + '/'
            if not any(k.startswith(prefix) for k in known):
                return False, 'new directory outside the existing project layout'
        if _is_test_path(path):
            return True, ''
        kept_texts = [f['content'] for f in overlay if f['path'] != path]
        if _repair_file_linked(path, file_obj['content'], kept_texts, known):
            return True, ''
        return False, 'not referenced by the fix and imports nothing from the project'

    def _repair_task_files(self, goal, board, task, accumulated, outcomes,
                           previous_attempts=None):
        """One bounded repair attempt for a task whose tests failed — same
        overlay discipline as the Studio improve_safe step. The model may
        return the files it changed AND (P1) a bounded number of new helper
        modules when the root cause needs one."""
        # P3: structured failure evidence (test names, tracebacks,
        # expected/actual), not a bare 'failed=tests' label.
        failure = _failure_report(outcomes)
        history_note = ''
        attempts = previous_attempts or [h for h in self.repair_history
                                         if h.get('task') == task['id']]
        if attempts:
            lines = []
            for h in attempts[-MAX_REPAIRS_PER_TASK:]:
                lines.append('attempt %s: changed %s; failed_before=%s; %s'
                             % (h.get('attempt'), h.get('files'),
                                h.get('failed_before'),
                                h.get('result') or ('failed_after=%s' % h.get('failed_after'))))
            history_note = ('PREVIOUS REPAIR ATTEMPTS (do NOT repeat a failed fix):\n'
                            + '\n'.join(lines)[:1500])
        plan_view = {'tasks': [{'id': t['id'], 'title': t['title']} for t in board['tasks']],
                     'current_task': task['id'], 'repair_of': task['id']}
        allowed_paths = sorted({f['path'] for f in accumulated} | set(task['files']))
        # P2 Smart Repair context: contract violations + API contract + DB
        # schema + the content of import-graph neighbours BOTH directions —
        # so the model sees every side of a broken cross-file contract.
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
            related_paths |= _related_paths(ctx, task['files'], depth=2)
            related_paths.discard(None)
            related_paths -= set(task['files'])
            from project_context import render_contract
            parts = [contract_mod.contract_summary(violations),
                     render_contract(ctx, limit_files=12),
                     _db_schema_note(accumulated)]
            manifest_note = 'PROJECT FILES: ' + ', '.join(
                '%s(%d)' % (f['path'], len(f['content'].splitlines()))
                for f in accumulated)[:1200]
            parts.append(manifest_note)
            contents = [f for f in accumulated if f['path'] in set(task['files'])]
            contents += [f for f in accumulated if f['path'] in related_paths
                         and f['path'] not in set(task['files'])]
            for f in contents[:10]:
                body = '\n'.join(f['content'].splitlines()[:80])
                parts.append('RELATED FILE %s (adjust both sides if the contract is wrong):\n%s'
                             % (f['path'], body))
            context_note = '\n\n'.join(x for x in parts if x)
        except Exception:
            context_note = ''
        note = (multi_agent.mission('debugger') + '\n\n' + self.json_only +
                ' The verification checks for task %s fail.\n%s\n%s\n'
                'Return ONLY the files you change so the checks pass (fix the implementation first; '
                'adjust tests only if they assert wrong behavior). The failing cause often lives in a '
                'dependency file created by another task — you may change ANY project file from %s. '
                'You may ALSO create at most %d NEW helper module(s) inside the existing project '
                'layout (e.g. a shared util that breaks a circular import) — each new file must '
                'be imported by your changed files or import project modules.\n'
                'Shape: {"files":[{"path":"relative/path","content":"full text"}]}. '
                'Imports must work for THIS layout (flat modules import directly); '
                'never invent package names, never copy example text. Never claim tests ran.'
                % (task['id'], failure, history_note, allowed_paths[:40],
                   MAX_NEW_FILES_PER_REPAIR))
        data, model = self._validated(
            'developer', note,
            json.dumps({'goal': goal, 'plan': plan_view,
                        'project_context': context_note[:12000]}, ensure_ascii=False),
            _validate_files_strict)
        allowed = set(allowed_paths) | set(task['files'])
        kept, dropped, reasons = [], [], {}
        admitted = 0
        for f in data:
            if f['path'] in allowed:
                kept.append(f)
                continue
            ok, reason = self._admit_repair_file(f, data, accumulated, admitted)
            if ok:
                kept.append(f)
                admitted += 1
            else:
                dropped.append(f['path'])
                reasons[f['path']] = reason
        # never silent: the caller logs what was dropped and WHY
        self.last_repair_dropped = sorted(dropped)
        self.last_repair_drop_reasons = reasons
        self.last_repair_added = [f['path'] for f in kept if f['path'] not in allowed]
        return kept, model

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
                    previous = [dict(h) for h in self.repair_history
                                if h.get('task') == task['id']]
                    try:
                        fixed, model = self._repair_task_files(
                            goal, board, task, accumulated, outcomes,
                            previous_attempts=previous)
                    except aw.WorkflowError as error:
                        # P4: a hung/failed model call is data, never a crash —
                        # recorded honestly, the run continues.
                        self.repair_history.append(
                            {'task': task['id'], 'attempt': attempt + 1, 'files': [],
                             'failed_before': failed_before,
                             'result': 'model error: %s' % str(error)[:160]})
                        emit({'phase': 'repair-error', 'task': task['id'],
                                      'attempt': attempt + 1, 'error': str(error)[:160]})
                        continue
                    if getattr(self, 'last_repair_dropped', None):
                        reasons = getattr(self, 'last_repair_drop_reasons', {}) or {}
                        emit({'phase': 'repair-oversized', 'task': task['id'],
                                      'dropped': self.last_repair_dropped,
                                      'error': '; '.join('%s: %s' % (p, reasons.get(p, ''))
                                                         for p in self.last_repair_dropped[:4])})
                    if getattr(self, 'last_repair_added', None):
                        emit({'phase': 'repair-added', 'task': task['id'],
                                      'files': self.last_repair_added})
                    if not fixed:
                        self.repair_history.append(
                            {'task': task['id'], 'attempt': attempt + 1, 'files': [],
                             'failed_before': failed_before, 'result': 'no fix returned'})
                        break
                    overlay = {f['path']: f for f in fixed}
                    signature = overlay_signature(fixed)
                    # repeat guard: a byte-identical overlay of an EARLIER
                    # failed attempt can only fail the same way — stop.
                    if any(h.get('signature') == signature for h in previous):
                        self.repair_history.append(
                            {'task': task['id'], 'attempt': attempt + 1,
                             'files': sorted(overlay), 'failed_before': failed_before,
                             'signature': signature,
                             'result': 'repeat of a previously failed overlay — skipped'})
                        emit({'phase': 'repair-repeat', 'task': task['id'],
                                      'attempt': attempt + 1})
                        break
                    # no-progress guard: identical bytes = the model changed
                    # nothing — stop instead of burning the remaining attempts
                    before = {f['path']: f['content'] for f in accumulated}
                    if all(before.get(f['path']) == f['content'] for f in fixed):
                        self.repair_history.append(
                            {'task': task['id'], 'attempt': attempt + 1,
                             'files': sorted(overlay), 'failed_before': failed_before,
                             'signature': signature,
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
                         'failed_before': failed_before, 'signature': signature,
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
