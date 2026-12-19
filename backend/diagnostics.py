"""Advanced Autonomous Debugging (Level 3, block 4).

Goes beyond patching error text: CLASSIFIES the failure, traces the ROOT CAUSE
through the import graph and runtime evidence, proposes a targeted fix, applies
it safely (overlay-only), re-runs the checks and evaluates regressions.

  classify_error          — deterministic error taxonomy with file/line
  related_files           — files connected through imports (real graph)
  root_cause_analysis     — evidence + hypotheses (deterministic, plus a model
                            hypothesis pass when a gateway is provided)
  fix_and_verify          — bounded fix -> re-verify -> regression comparison
  ImprovementReport       — did the fix actually help?

No engine is duplicated: the import graph comes from quality, generation and
verification come from planning's helpers.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parent / 'sandbox')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import agent_workflow as aw  # noqa: E402
import quality as _quality  # noqa: E402

MAX_FIX_ATTEMPTS = 3

ERROR_PATTERNS = [
    ('syntax', re.compile(r'SyntaxError|IndentationError|TabError')),
    ('import', re.compile(r'ModuleNotFoundError|ImportError|cannot import name')),
    ('assertion', re.compile(r'AssertionError|FAILED \(failures')),
    ('attribute', re.compile(r'AttributeError')),
    ('type', re.compile(r'TypeError')),
    ('value', re.compile(r'ValueError|KeyError|IndexError')),
    ('timeout', re.compile(r'timed?\s*out|TimeoutError|TIMEOUT', re.I)),
    ('oserror', re.compile(r'OSError|FileNotFoundError|PermissionError|Address already in use')),
    ('test-failure', re.compile(r'FAILED \(|Ran \d+ test')),
]
LOCATION = re.compile(r'File "([^"]+)", line (\d+)')


def classify_error(output):
    """Deterministic taxonomy: kind, location and normalized message."""
    text = str(output or '')
    kind = 'unknown'
    for name, pattern in ERROR_PATTERNS:
        if pattern.search(text):
            kind = name
            break
    file, line = None, None
    matches = LOCATION.findall(text)
    if matches:
        # the LAST project frame is the most relevant location
        file, line = matches[-1][0], int(matches[-1][1])
        for f, ln in reversed(matches):
            if '/plan_verify_' not in f and 'unittest/loader' not in f and 'site-packages' not in f:
                file, line = f, int(ln)
                break
    message = ''
    for raw in text.strip().splitlines()[::-1]:
        stripped = raw.strip()
        if stripped and not stripped.startswith(('Ran ', 'FAILED', 'OK', '-', '=')):
            message = stripped[:300]
            break
    return {'kind': kind, 'file': file, 'line': line, 'message': message}


def _to_module(path):
    return path[:-3].replace('/', '.') if path.endswith('.py') else path


def related_files(path, files, max_depth=3):
    """Files connected to `path` through the import graph (both directions)."""
    graph = _quality.internal_graph(files)
    path_to_module = {f['path']: _to_module(f['path']) for f in files}
    module_to_path = {m: p for p, m in path_to_module.items()}
    if path.startswith('/'):
        for f in files:
            if path.endswith('/' + f['path']) or path.endswith(f['path']):
                path = f['path']
                break
    node = path_to_module.get(path, _to_module(path))
    reverse = {}
    for p, deps in graph.items():
        for dep in deps:
            reverse.setdefault(dep, set()).add(p)
    seen, frontier = {node}, [node]
    out = []
    for _ in range(max_depth):
        nxt = []
        for cur in frontier:
            for neighbor in list(graph.get(cur, ())) + list(reverse.get(cur, ())):
                if neighbor not in seen:
                    seen.add(neighbor)
                    nxt.append(neighbor)
                    out.append(module_to_path.get(neighbor, neighbor))
        frontier = nxt
    return out


def root_cause_analysis(output, files, gateway=None, hypothesis_count=3):
    """Evidence bundle + ranked hypotheses. Deterministic core, optional model
    hypotheses (debugger role) for semantic failures."""
    classified = classify_error(output)
    related = related_files(classified['file'], files) if classified['file'] else []
    evidence = {'classified': classified, 'related_files': related[:12],
                'hypotheses': [], 'source': 'deterministic'}
    # deterministic hypotheses from the taxonomy
    hints = {
        'import': 'broken or missing module — check package paths and generated dependencies',
        'syntax': 'generated code is malformed — repair the file around the reported line',
        'assertion': 'behavior mismatch — the code runs but computes the wrong result',
        'timeout': 'possible infinite loop, blocking call or too-small limit',
        'attribute': 'interface mismatch between modules — an expected name is missing',
        'type': 'contract mismatch between caller and callee',
        'oserror': 'environment or resource issue — paths, ports, permissions',
    }
    base = hints.get(classified['kind'], 'inspect the failing frame and its callers')
    evidence['hypotheses'].append({'rank': 1, 'hypothesis': base, 'source': 'taxonomy'})
    if gateway is not None:
        try:
            user = 'Error output:\n%s\n\nClassified: %s\n\nProject files: %s' % (
                str(output)[:2000], classified, [f['path'] for f in files][:60])
            system = ('Return only a valid JSON object. Shape: {"hypotheses": '
                      '[{"hypothesis": "...", "suspected_files": ["..."]}]}. '
                      'Given the failure, list the %d most likely ROOT CAUSES '
                      '(not symptoms), most likely first.' % hypothesis_count)
            data, model = aw.AgentWorkflow(gateway, Path('/dev/null')).call_validated(
                'debugger', system, user,
                lambda d: _validate_hypotheses(d, hypothesis_count))
            for i, h in enumerate(data['hypotheses'], start=1):
                evidence['hypotheses'].append({'rank': i, 'hypothesis': h['hypothesis'],
                                               'suspected_files': h['suspected_files'],
                                               'source': model})
            evidence['source'] = 'deterministic+model'
        except aw.WorkflowError:
            pass  # deterministic analysis still stands
    return evidence


def _validate_hypotheses(data, limit):
    if not isinstance(data, dict) or not isinstance(data.get('hypotheses'), list):
        raise aw.WorkflowError('hypotheses shape')
    out = []
    for h in data['hypotheses'][:limit]:
        if not isinstance(h, dict) or not isinstance(h.get('hypothesis'), str):
            raise aw.WorkflowError('hypothesis shape')
        files = h.get('suspected_files', [])
        if not isinstance(files, list) or any(not isinstance(x, str) for x in files):
            raise aw.WorkflowError('suspected_files shape')
        out.append({'hypothesis': h['hypothesis'][:300], 'suspected_files': files[:10]})
    return {'hypotheses': out}


def fix_and_verify(task_id, files, verify, run_verify, repair_fn, scope=None,
                   max_attempts=MAX_FIX_ATTEMPTS):
    """Bounded diagnose -> fix -> re-verify loop with regression accounting.

    `repair_fn(attempt, files, outcomes, evidence)` returns overlay files.
    `run_verify(files, scope)` returns outcomes list. Previous passing specs
    are tracked so a fix that breaks them is reported as a REGRESSION."""
    history = []
    current = [dict(f) for f in files]
    previous_green = set()
    for attempt in range(1, max_attempts + 1):
        outcomes = run_verify(current, scope)
        green = {o['spec'] for o in outcomes if o.get('ok')}
        red = [o for o in outcomes if not o.get('ok')]
        regressions = sorted(previous_green - green) if previous_green else []
        history.append({'attempt': attempt, 'ok': not red,
                        'failed': [o['spec'] for o in red], 'regressions': regressions,
                        'detail': [str(o.get('detail', ''))[:200] for o in red]})
        if not red:
            return {'ok': True, 'task': task_id, 'attempts': attempt, 'files': current,
                    'history': history, 'regressions': regressions}
        previous_green = green
        evidence = root_cause_analysis(
            '; '.join(str(o.get('detail', '')) for o in red), current)
        overlay = repair_fn(attempt, current, red, evidence)
        if not overlay:
            break
        by_path = {f['path']: f for f in current}
        for f in overlay:
            by_path[f['path']] = f
        current = list(by_path.values())
    return {'ok': False, 'task': task_id, 'attempts': max_attempts, 'files': current,
            'history': history, 'regressions': history[-1].get('regressions', []) if history else []}
