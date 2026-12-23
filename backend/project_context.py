"""Project Context Engine: structural analysis of a whole project.

Produces a deterministic, stdlib-only context used by API Contract
Validation, Smart Repair and the Multi-Agent team:

- directory tree and module map;
- imports and file dependencies (who imports whom);
- classes, functions and methods with signatures;
- public interfaces (top-level exports);
- backend routes (Flask / FastAPI style decorators);
- frontend HTTP calls (fetch / axios / XHR) for frontend<->backend pairing;
- libraries used (stdlib / third-party / local);
- launch entry candidates.

No project code is ever executed here — parsing only (ast + bounded regex).
"""
from __future__ import annotations

import ast
import re
import sys

MAX_FILE_BYTES = 200_000
MAX_FILES = 500

ENTRY_PREFERENCE = ('app.py', 'main.py', 'gui_app.py', 'run.py', 'cli.py',
                    'server.py', 'game.py', '__main__.py')

_STDLIB = frozenset(getattr(sys, 'stdlib_module_names', ()))

_ROUTE_DECORATOR = re.compile(
    r'@(?:[A-Za-z_][\w.]*)\.(route|get|post|put|delete|patch)\(\s*[\'"]([^\'"]+)[\'"]'
    r'([^)]*)\)')
_ROUTE_METHODS = re.compile(r'methods\s*=\s*\[([^\]]*)\]')
_FETCH_CALL = re.compile(
    r'(?:fetch|axios\.(?:get|post|put|delete|patch)|XMLHttpRequest[^;]{0,40}?\.open)\s*\(')
_STR = re.compile(r'[\'"`]([^\'"`]+)[\'"`]')
_METHOD_IN_OPTIONS = re.compile(r'method\s*:\s*[\'"](\w+)[\'"]', re.I)


class ContextError(ValueError):
    pass


def _py_module_name(path):
    if not path.endswith('.py'):
        return None
    core = path[:-3].replace('/', '.').replace('\\', '.')
    if core.endswith('.__init__'):
        core = core[:-len('.__init__')]
    return core or None


def _signature(node):
    """Positional-arity facts for a function or method definition."""
    args = node.args
    positional = list(args.posonlyargs) + list(args.args)
    defaults = list(args.defaults)
    required = max(0, len(positional) - len(defaults))
    return {
        'args': [a.arg for a in positional],
        'required': required,
        'max_positional': len(positional),
        'has_varargs': args.vararg is not None,
        'has_kwargs': args.kwarg is not None,
        'kwonly': [a.arg for a in args.kwonlyargs],
    }


def _analyze_python(path, content):
    info = {
        'path': path, 'kind': 'python', 'module': _py_module_name(path),
        'functions': [], 'classes': [], 'imports': [], 'routes': [],
        'attr_uses': [], 'calls': [], 'exports': [], 'syntax_error': None,
        'has_main_guard': False, 'entry': False,
    }
    try:
        tree = ast.parse(content)
    except SyntaxError as error:
        info['syntax_error'] = 'invalid syntax (%s, line %s)' % (
            getattr(error, 'msg', error), getattr(error, 'lineno', '?'))
        return info

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            sig = _signature(node)
            sig['name'] = node.name
            info['functions'].append(sig)
            info['exports'].append(node.name)
        elif isinstance(node, ast.ClassDef):
            methods = []
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    msig = _signature(sub)
                    msig['name'] = sub.name
                    methods.append(msig)
            info['classes'].append({
                'name': node.name, 'methods': methods,
                'bases': [ast.unparse(b) if hasattr(ast, 'unparse') else '?' for b in node.bases],
            })
            info['exports'].append(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    info['exports'].append(target.id)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                info['imports'].append({'kind': 'import', 'module': alias.name,
                                        'names': [], 'as': alias.asname,
                                        'lineno': node.lineno})
        elif isinstance(node, ast.ImportFrom):
            info['imports'].append({
                'kind': 'from', 'module': node.module or '',
                'level': node.level or 0,
                'names': [{'name': a.name, 'as': a.asname} for a in node.names],
                'lineno': node.lineno})
        elif isinstance(node, ast.If):
            test = ast.dump(node.test)
            if '__name__' in test and '__main__' in test:
                info['has_main_guard'] = True

    if info['has_main_guard'] or path.split('/')[-1] in ENTRY_PREFERENCE:
        info['entry'] = True

    imported_modules = set()
    for imp in info['imports']:
        if imp['kind'] == 'import':
            imported_modules.add((imp['as'] or imp['module'].split('.')[0], imp['module']))
        elif imp['kind'] == 'from' and imp['module']:
            imported_modules.add((imp['module'].split('.')[0], imp['module']))
    alias_map = {}
    for alias, module in imported_modules:
        alias_map.setdefault(alias, module)

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in alias_map:
                info['attr_uses'].append({'alias': node.value.id, 'attr': node.attr,
                                          'module': alias_map[node.value.id],
                                          'lineno': node.lineno})
        elif isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name):
                info['calls'].append({
                    'name': fn.id,
                    'pos': len([a for a in node.args if not isinstance(a, ast.Starred)]),
                    'kw': [kw.arg for kw in node.keywords if kw.arg],
                    'has_star': any(isinstance(a, ast.Starred) for a in node.args),
                    'has_kwstar': any(kw.arg is None for kw in node.keywords),
                    'lineno': node.lineno})
            elif isinstance(fn, ast.Attribute) and fn.attr in (
                    'route', 'get', 'post', 'put', 'delete', 'patch', 'add_url_rule'):
                # route decorators: app.route('/x', methods=[...]) / FastAPI verbs
                rule = None
                methods = None
                positional = [a for a in node.args if isinstance(a, ast.Constant)
                              and isinstance(a.value, str)]
                if fn.attr == 'add_url_rule' and len(positional) >= 2:
                    rule = positional[0].value
                elif positional:
                    rule = positional[0].value
                for kw in node.keywords:
                    if kw.arg == 'methods' and isinstance(kw.value, (ast.List, ast.Tuple)):
                        methods = {e.value for e in kw.value.elts
                                   if isinstance(e, ast.Constant) and isinstance(e.value, str)}
                if rule is not None and rule.startswith('/'):
                    # a route rule is a URL path: dict.get('key'),
                    # os.environ.get('X') and mock.patch('a.b.c') share the
                    # verb attribute names but are never routes
                    if methods is None:
                        if fn.attr == 'route':
                            methods = {'GET'}
                        elif fn.attr.upper() in ('GET', 'POST', 'PUT', 'DELETE', 'PATCH'):
                            methods = {fn.attr.upper()}
                        else:
                            methods = {'GET'}
                    info['routes'].append({'rule': rule, 'methods': sorted(methods),
                                           'lineno': node.lineno})
    return info


def _analyze_web(path, content):
    info = {'path': path, 'kind': 'web', 'fetches': []}
    for match in _FETCH_CALL.finditer(content):
        window = content[match.start():match.start() + 240]
        strs = _STR.findall(window[:window.find(')') + 1] if ')' in window else window)
        url = strs[0] if strs else None
        if not url or not (url.startswith('/') or url.startswith('http')
                           or '${' in url):
            continue
        method = 'GET'
        head = match.group(0)
        if head.startswith('axios.post'):
            method = 'POST'
        elif head.startswith('axios.put'):
            method = 'PUT'
        elif head.startswith('axios.delete'):
            method = 'DELETE'
        elif head.startswith('axios.patch'):
            method = 'PATCH'
        opt = _METHOD_IN_OPTIONS.search(window)
        if opt:
            method = opt.group(1).upper()
        elif 'XMLHttpRequest' in head:
            if len(strs) >= 2:
                url = strs[1]
                method = strs[0].upper() if strs[0].isalpha() else 'GET'
        line = content[:match.start()].count('\n') + 1
        info['fetches'].append({'url': url, 'method': method, 'lineno': line})
    return info


def _classify_library(name):
    top = (name or '').split('.')[0]
    if not top:
        return 'local'
    if top in _STDLIB or top == '__future__':
        return 'stdlib'
    return 'third_party'


def build_context(files):
    """Build the project context from a list of {path, content} files."""
    if not isinstance(files, list) or len(files) > MAX_FILES:
        raise ContextError('Expected a list of at most %d files' % MAX_FILES)
    modules = {}
    web = {}
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get('path'), str) \
                or not isinstance(f.get('content'), str):
            raise ContextError('Files must be {path, content} objects')
        path = f['path']
        content = f['content']
        if len(content) > MAX_FILE_BYTES:
            content = content[:MAX_FILE_BYTES]
        if path.endswith('.py'):
            modules[path] = _analyze_python(path, content)
        elif path.endswith(('.js', '.jsx', '.ts', '.tsx', '.html', '.htm')):
            web[path] = _analyze_web(path, content)

    module_names = {p: m['module'] for p, m in modules.items() if m['module']}
    by_name = {}
    for p, name in module_names.items():
        by_name.setdefault(name, p)

    def resolve(module):
        if module in by_name:
            return by_name[module]
        core = module.split('.')[0]
        if core in by_name:
            return by_name[core]
        return None

    # dependency edges
    for path, mod in modules.items():
        mod['imports_resolved'] = []
        mod['imports_external'] = []
        for imp in mod['imports']:
            if imp['kind'] == 'from' and imp.get('level'):
                continue  # relative import inside packages: skip resolution
            target = resolve(imp['module'] or '')
            if target and target != path:
                mod['imports_resolved'].append(target)
            elif not target:
                cls = _classify_library(imp['module'])
                if cls != 'stdlib' and imp['module']:
                    mod['imports_external'].append(imp['module'])
    imported_by = {p: [] for p in modules}
    for path, mod in modules.items():
        for target in sorted(set(mod['imports_resolved'])):
            imported_by.setdefault(target, []).append(path)

    libraries = {'stdlib': set(), 'third_party': set(), 'local': set()}
    for mod in modules.values():
        for imp in mod['imports']:
            name = imp['module'] or ''
            if not name:
                continue
            target = resolve(name)
            if target:
                libraries['local'].add(name)
            else:
                libraries[_classify_library(name)].add(name)

    routes = []
    for path, mod in modules.items():
        for route in mod['routes']:
            routes.append(dict(route, path=path))
    fetches = []
    for path, mod in web.items():
        for fetch in mod['fetches']:
            fetches.append(dict(fetch, path=path))

    entry_candidates = []
    for path, mod in sorted(modules.items()):
        if mod['has_main_guard']:
            entry_candidates.append(path)
    for preferred in ENTRY_PREFERENCE:
        if preferred in modules and preferred not in entry_candidates:
            entry_candidates.append(preferred)

    return {
        'tree': sorted(f['path'] for f in files),
        'modules': modules,
        'web': web,
        'module_names': module_names,
        'by_name': by_name,
        'imported_by': {p: sorted(v) for p, v in imported_by.items()},
        'routes': routes,
        'fetches': fetches,
        'libraries': {k: sorted(v) for k, v in libraries.items()},
        'entry_candidates': entry_candidates,
    }


def public_api(path, context):
    """Public interface of one module: exports with signatures."""
    mod = (context.get('modules') or {}).get(path)
    if not mod:
        return []
    sigs = {}
    for fn in mod['functions']:
        sigs[fn['name']] = '%s(%s)' % (fn['name'], ', '.join(fn['args']))
    for cls in mod['classes']:
        methods = ', '.join(m['name'] for m in cls['methods'][:6])
        sigs[cls['name']] = 'class %s(%s)' % (cls['name'], methods or '-')
    out = []
    for name in mod['exports']:
        out.append(sigs.get(name, name))
    return out


def render_contract(context, limit_files=20):
    """Shared INTERFACE CONTRACT text: every agent/repair prompt sees the same
    public interfaces, so independently generated files agree on names and
    signatures. Deterministic output."""
    lines = ['PROJECT INTERFACE CONTRACT (authoritative — do not diverge):']
    for path in sorted(context['modules'])[:limit_files]:
        mod = context['modules'][path]
        if mod.get('syntax_error'):
            lines.append('- %s: SYNTAX ERROR (%s)' % (path, mod['syntax_error']))
            continue
        api = public_api(path, context)
        if api:
            lines.append('- %s exports: %s' % (path, '; '.join(api[:12])))
        if mod['routes']:
            for route in mod['routes'][:8]:
                lines.append('- %s route %s %s' % (path, ','.join(route['methods']),
                                                   route['rule']))
    for fetch in context.get('fetches', [])[:12]:
        lines.append('- %s calls %s %s' % (fetch['path'], fetch['method'], fetch['url']))
    if len(lines) == 1:
        lines.append('(no python modules found)')
    return '\n'.join(lines)
