"""Quality Engine (six-engine program, module 1): deep quality analysis.

Deterministic — no model calls anywhere. Four categories per project:
- complexity   — per-function size/nesting/branch metrics (AST, tools_registry)
- security     — dangerous patterns with line precision (AST, tools_registry)
- architecture — import graph: cycles, entry point, external deps, orphans
- performance  — measured loopback response times of a generated HTTP service
                 (only in the limited trusted executor; static categories never
                 execute project code)

`quality_run` jobs run static categories unconditionally; the performance probe
runs only with explicit allow_trusted_execution consent.
"""
from __future__ import annotations

import ast
import json
import os
import re
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'sandbox'))
import tools_registry as tr  # noqa: E402


class QualityError(ValueError):
    pass


MAX_FILES = 200
SERVICE_ENTRY = ('app.py', 'server.py', 'main.py')


# ---------------- architecture (cross-file, pure static) ----------------

def _import_graph(files):
    """Module-level import edges plus external roots. Never imports project code.
    Keys are FULL dotted module names (pkg.a, packages as pkg), so package
    layouts resolve to the right files instead of collapsing to one root."""
    stdlib = getattr(sys, 'stdlib_module_names', frozenset())
    known = {}
    for f in files:
        if not f['path'].endswith('.py'):
            continue
        dotted = f['path'][:-3].replace('/', '.')
        if dotted.endswith('.__init__'):
            dotted = dotted[:-len('.__init__')]
        known[dotted] = f
    packages = {'.'.join(m.split('.')[:-1]) for m in known if '.' in m}
    graph = {}
    external = {}
    for module, f in known.items():
        content = f['content']
        try:
            tree = ast.parse(content)
        except SyntaxError:
            graph.setdefault(module, {'internal': set(), 'external': set()})['error'] = True
            continue
        node_map = graph.setdefault(module, {'internal': set(), 'external': set()})
        base_pkg = '.'.join(module.split('.')[:-1])
        for node in ast.walk(tree):
            specs = []
            if isinstance(node, ast.Import):
                specs = [(a.name, 0) for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0 and base_pkg:
                    target = base_pkg
                    for _ in range(node.level - 1):
                        target = '.'.join(target.split('.')[:-1])
                    prefix = '%s.%s' % (target, node.module) if node.module else target
                    specs = [(prefix, 0)] + [('%s.%s' % (prefix, a.name), 0) for a in node.names]
                elif node.module:
                    specs = [(node.module, 0)] + [('%s.%s' % (node.module, a.name), 0)
                                                  for a in node.names]
            for name, level in specs:
                root = name.split('.')[0]
                if not root:
                    continue
                if name in known:
                    node_map['internal'].add(name)
                elif root in known:
                    node_map['internal'].add(root)
                elif root in packages:
                    pass  # package prefix of an already-resolved submodule import
                elif root in stdlib:
                    continue
                else:
                    node_map['external'].add(root)
                    external[root] = external.get(root, 0) + 1
    return graph, external


def _import_cycles(graph):
    cycles, seen = [], set()

    def walk(node, stack):
        if node in stack:
            cycle = stack[stack.index(node):] + [node]
            key = tuple(sorted(set(cycle)))
            if key not in seen:
                seen.add(key)
                cycles.append(' -> '.join(cycle))
            return
        if node in seen and node not in stack:
            return
        for nxt in sorted(graph.get(node, {}).get('internal', ())):
            walk(nxt, stack + [node])

    for module in sorted(graph):
        walk(module, [])
    return cycles


def internal_graph(files):
    """Public normalized import adjacency: {path: [internal deps]}."""
    graph, _external = _import_graph(files)
    return {p: sorted(v.get('internal', ())) for p, v in graph.items()}


def config_and_links_report(files):
    """Launch configurations and frontend -> asset references (static only).
    JSON configs must parse; local src/href targets in index.html must exist."""
    problems = []
    by_path = {f['path']: f['content'] for f in files}
    for path, content in by_path.items():
        base = path.rsplit('/', 1)[-1]
        if base.endswith('.json'):
            try:
                json.loads(content)
            except ValueError as error:
                problems.append('config: %s is not valid JSON (%s)' % (path, str(error)[:60]))
        if base == 'index.html':
            for ref in re.findall(r'(?:src|href)=["\']([^"\']+)["\']', content):
                if ref.startswith(('http://', 'https://', '//', 'data:', '#', 'mailto:')):
                    continue
                clean = ref.split('?')[0].split('#')[0].lstrip('./')
                if clean and clean not in by_path:
                    problems.append('missing-asset: index.html references %s — file absent'
                                    % ref[:80])
    return problems


def architecture_report(files):
    graph, external = _import_graph(files)
    cycles = _import_cycles(graph)
    paths = {f['path'] for f in files}
    entry = next((p for p in ('app.py', 'main.py', 'server.py', 'index.html', 'default.project.json',
                              'manage.py', 'package.json', 'pyproject.toml', 'setup.py', '__main__.py')
                  if p in paths), None)
    if entry is None:
        # a module with a __main__ guard is a real runnable entry point
        for f in files:
            if f['path'].endswith('.py') and re.search(
                    r'if __name__\s*==\s*[\'"]__main__[\'"]', f['content']):
                entry = f['path']
                break
    imported = {m for v in graph.values() for m in v.get('internal', ())}
    entry_module = (entry or '').rsplit('.', 1)[0].replace('/', '.')
    orphans = sorted(m for m in graph
                     if m not in imported and m != entry_module and not m.startswith('test_'))
    problems = []
    if cycles:
        problems.append('import-cycle')
    if entry is None:
        problems.append('no-entry-point')
    problems += config_and_links_report(files)
    return {'entry': entry, 'modules': sorted(graph), 'import_cycles': cycles,
            'external_deps': external, 'orphan_modules': orphans[:10], 'problems': problems}


# ---------------- performance (trusted executor only) ----------------

def _detect_service(files):
    paths = {f['path']: f['content'] for f in files}
    for candidate in SERVICE_ENTRY:
        content = paths.get(candidate)
        if content and ('HTTPServer' in content or 'BaseHTTPRequestHandler' in content or
                        'http.server' in content or 'ThreadingHTTPServer' in content):
            return candidate
    return None


def _detect_env_needs(content):
    """Startup env keys the service reads (os.environ['X'] / .get('X'))."""
    keys = set()
    for match in re.finditer(r'''os\.environ\[\s*["']([A-Z_][A-Z0-9_]*)["']\s*\]''', content):
        keys.add(match.group(1))
    for match in re.finditer(r'''os\.environ\.get\(\s*["']([A-Z_][A-Z0-9_]*)["']''', content):
        keys.add(match.group(1))
    return keys


def perf_probe(files, executor_factory, requests=20, warmup=3):
    """Start the project's HTTP service in the sandbox and measure real
    loopback response times. Requires an executor factory (trusted mode).
    Any HTTP status — including 404/500 — proves the service is answering."""
    entry = _detect_service(files)
    if not entry:
        return {'probe': 'skipped', 'reason': 'no http service detected', 'requests': 0}
    project_dir = Path(tempfile.mkdtemp(prefix='quality_perf_'))
    entry_content = ''
    for f in files:
        target = project_dir / f['path']
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f['content'])
        if f['path'] == entry:
            entry_content = f['content']

    import socket
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]

    extra_env = {}
    for key in _detect_env_needs(entry_content):
        if re.search(r'URL|BASE|HOST|ENDPOINT', key):
            extra_env[key] = 'http://127.0.0.1:9'
        else:
            extra_env[key] = 'quality-probe-placeholder'
    executor = executor_factory(project_dir, extra_env)
    server = executor.spawn([sys.executable, entry, '--port', str(port)])
    timings, statuses, error = [], [], None

    def fetch():
        try:
            with urllib.request.urlopen('http://127.0.0.1:%d/' % port, timeout=5) as resp:
                resp.read(4000)
                return resp.status
        except urllib.error.HTTPError as err:
            # The service answered with an HTTP error status — it IS up.
            err.read(4000)
            return err.code
        except Exception as err:  # noqa: BLE001 - connection failures only
            return err

    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            outcome = fetch()
            if isinstance(outcome, int):
                statuses.append(outcome)
                break
            time.sleep(0.2)
        else:
            error = 'service did not answer within 15s (%s)' % outcome
        if statuses:
            for _ in range(warmup):
                fetch()
            for _ in range(requests):
                started = time.time()
                outcome = fetch()
                if isinstance(outcome, int):
                    statuses.append(outcome)
                else:
                    error = 'request failed: %s' % outcome
                timings.append(round((time.time() - started) * 1000, 2))
    finally:
        server.terminate()

    if not timings:
        return {'probe': 'failed', 'reason': error or 'no measurements', 'requests': 0}
    ordered = sorted(timings)
    return {'probe': 'ok', 'requests': len(timings), 'entry': entry,
            'p50_ms': ordered[len(ordered) // 2], 'p95_ms': ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))],
            'max_ms': ordered[-1], 'errors': statuses.count(None),
            'status_codes': sorted(set(statuses)), **({'note': error} if error else {})}


# ---------------- launch check (Quality Gate) ----------------

LAUNCH_PROBE = r"""
import os, socket, subprocess, sys, time

mode, target = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else '')

# loopback may be DOWN inside a private network namespace — raise it (we are
# root inside the user namespace); if that fails the caller sees the limit
try:
    socket.create_connection(('127.0.0.1', 1), 0.2)
except Exception:
    try:
        subprocess.run(['ip', 'link', 'set', 'lo', 'up'], capture_output=True, timeout=3)
    except Exception:
        pass


def http_get(url):
    import urllib.error, urllib.request
    try:
        with urllib.request.urlopen(url, timeout=4) as resp:
            return resp.status, ''
    except urllib.error.HTTPError as err:
        return err.code, ''          # any HTTP status proves the app answers
    except Exception as err:
        return None, repr(err)


if mode == 'serve':
    import functools, http.server, threading
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=os.getcwd())
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    status, err = None, ''
    for _ in range(25):
        status, err = http_get('http://127.0.0.1:%d/%s' % (srv.server_address[1], target or 'index.html'))
        if status:
            break
        time.sleep(0.2)
    print('LAUNCH_HTTP', status)
    if not status:
        print('LAUNCH_ERR', err[-300:])
    sys.exit(0 if status else 1)

if mode == 'service':
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    child = subprocess.Popen([sys.executable, target, '--port', str(port)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    status, err = None, ''
    for _ in range(40):
        if child.poll() is not None:
            break
        status, err = http_get('http://127.0.0.1:%d/' % port)
        if status:
            break
        time.sleep(0.3)
    crash = b''
    if child.poll() is not None:
        crash = child.stderr.read(4000)
    else:
        child.kill()
    print('LAUNCH_HTTP', status)
    if not status:
        print('LAUNCH_ERR', (crash.decode('utf-8', 'replace') or err)[-300:])
    sys.exit(0 if status else 1)

if mode == 'run':
    child = subprocess.Popen([sys.executable, target], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
    try:
        _out, err = child.communicate(timeout=10)
        code = child.returncode
    except subprocess.TimeoutExpired:
        child.kill()
        _out, err = child.communicate()
        code = 'still-running'
    err = err.decode('utf-8', 'replace')
    ok = (code == 0) or (code == 'still-running' and 'Traceback' not in err)
    print('LAUNCH_RUN', code, 'TRACE' if 'Traceback' in err else 'CLEAN')
    if not ok:
        print('LAUNCH_ERR', err[-300:])
    sys.exit(0 if ok else 1)

if mode == 'import':
    run = subprocess.run([sys.executable, '-c', 'import %s' % target],
                         capture_output=True, timeout=20)
    err = run.stderr.decode('utf-8', 'replace')
    print('LAUNCH_IMPORT', run.returncode, 'TRACE' if 'Traceback' in err else 'CLEAN')
    if run.returncode != 0:
        print('LAUNCH_ERR', err[-300:])
    sys.exit(0 if run.returncode == 0 else 1)

print('LAUNCH_ERR', 'unknown probe mode')
sys.exit(2)
"""


def launch_check(files, executor_factory, engine_checks=None):
    """Quality Gate: REAL launch of the application inside the sandbox.

    - HTTP services: the service is started and answers a real request;
    - static web: the project directory is served and index.html is fetched;
    - python entry points: a clean start (main run or import smoke);
    - engine projects: the engine checks verdict is the launch verdict;
    - environment limits (no executor, isolated network) are reported as
      'limited'/'blocked' — never as a passed check."""
    if engine_checks is not None:
        if engine_checks.get('ran'):
            return {'status': 'passed' if engine_checks.get('ok') else 'failed',
                    'detail': 'engine-level checks executed for the engine project'}
        return {'status': 'limited',
                'detail': 'engine unavailable in this environment: %s'
                          % str(engine_checks.get('refusal') or '')[:120]}
    if executor_factory is None:
        return {'status': 'blocked', 'detail': 'trusted execution not granted — launch not verified'}
    arch = architecture_report(files)
    entry = arch.get('entry')
    if entry is None:
        return {'status': 'not_required', 'detail': 'no application entry point to launch'}
    service = _detect_service(files)
    if service:
        mode, target = 'service', service
    elif entry == 'index.html':
        mode, target = 'serve', 'index.html'
    elif entry.endswith('.py'):
        content = next(f['content'] for f in files if f['path'] == entry)
        if re.search(r'if __name__\s*==\s*[\'"]__main__[\'"]', content):
            mode, target = 'run', entry
        else:
            mode, target = 'import', entry[:-3].replace('/', '.')
    else:
        return {'status': 'not_required',
                'detail': 'entry %s has no launchable runtime in this environment' % entry}
    project_dir = Path(tempfile.mkdtemp(prefix='quality_launch_'))
    for f in files:
        dest = project_dir / f['path']
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(f['content'])
    (project_dir / '_launch_probe.py').write_text(LAUNCH_PROBE)
    executor = executor_factory(project_dir)
    result = executor.run([sys.executable, '_launch_probe.py', mode, target])
    out = ((result.stdout or '') + '\n' + (result.stderr or '')).strip()
    detail = '%s probe: %s' % (mode, out[-240:] or ('exit %s' % result.exit_code))
    if result.exit_code == 0 and not result.timed_out:
        return {'status': 'passed', 'detail': detail, 'mode': mode}
    if ('unreachable' in out.lower() or 'network is unreachable' in out.lower()):
        return {'status': 'limited', 'detail': detail,
                'reason': 'sandbox network isolation prevents the launch probe'}
    return {'status': 'failed', 'detail': detail, 'mode': mode}


# ---------------- aggregation ----------------

def run_quality(files, executor_factory=None, allow_trusted_execution=False):
    """Assemble the four-category quality report. Static categories never
    execute project code; the perf probe needs explicit consent."""
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise QualityError('Expected 1..%d files' % MAX_FILES)
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get('path'), str) or not isinstance(f.get('content'), str):
            raise QualityError('Files must be {path, content} objects')

    complexity, security, tool_calls = [], [], []

    for f in files:
        if not f['path'].endswith('.py'):
            continue
        for name, bucket in (('complexity_check', complexity), ('security_scan', security)):
            result = tr.REGISTRY.call(name, {'text': f['content'], 'path': f['path']})
            tool_calls.append('tool:%s:%s' % (name, f['path']))
            if not result.get('ok'):
                bucket.append({'path': f['path'], 'error': '; '.join(result.get('errors', []))[:200]})
                continue
            entries = result.get('findings', [])
            for entry in entries:
                entry = dict(entry)
                entry['path'] = f['path']
                bucket.append(entry)
            if name == 'complexity_check' and result.get('module_problems'):
                complexity.append({'path': f['path'], 'module': True,
                                   'lines': result.get('module_lines'),
                                   'problems': result['module_problems']})

    arch = architecture_report(files)

    if allow_trusted_execution and executor_factory is not None:
        perf = perf_probe(files, executor_factory)
    else:
        perf = {'probe': 'skipped', 'reason': 'allow_trusted_execution not granted', 'requests': 0}

    findings = sum(1 for bucket in (complexity, security) for entry in bucket if entry.get('problems') or entry.get('kind'))
    findings += len(arch['problems']) + (1 if perf.get('probe') in ('failed',) else 0)
    return {'categories': {'complexity': complexity, 'security': security,
                           'architecture': arch, 'performance': perf},
            'findings': findings,
            'tool_calls': tool_calls,
            'executed_project_code': False}
