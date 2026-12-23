"""API Contract Validation: cross-file interface checks BEFORE launch.

Built on the Project Context Engine. Violation kinds:

- syntax            — a project module does not parse;
- missing-module    — a planned module was never generated;
- missing-export    — `from X import name` where X does not export `name`;
- missing-class     — the missing name is used as a class (constructed/subclassed);
- missing-attribute — `import X` + `X.name` where X defines no `name`;
- call-arity        — a project function called with the wrong number of args;
- api-mismatch      — frontend fetch call with no matching backend route.

Every violation carries `related`: the other files on the same contract, so
Smart Repair can gather both sides. Pure parsing — no project code runs here.
"""
from __future__ import annotations

import ast
import re

from project_context import build_context

MAX_VIOLATIONS = 40

_RULE_PARAM = re.compile(r'<[^>]+>')
_URL_PARAM = re.compile(r'\$\{[^}]+\}|<[^>]+>')


class ContractError(ValueError):
    pass


def _rule_regex(rule):
    body = _RULE_PARAM.sub('[^/]+', rule.rstrip('/'))
    return re.compile('^%s$' % re.escape(body).replace(r'\[\^/\]\+', '[^/]+'))


def _normalize_url(url):
    """Fetch URL -> comparable path: absolute URLs lose scheme/host, query and
    trailing slash; ${...} params stay as placeholders for the rule regex."""
    if '://' in url:
        rest = url.split('://', 1)[1]
        url = '/' + rest.split('/', 1)[1] if '/' in rest else '/'
    return url.split('?')[0].rstrip('/') or '/'


def _first_segment(path):
    """First URL segment after the leading slash ('' when there is none) —
    never crashes on slashless rules."""
    parts = path.split('/')
    return parts[1] if len(parts) > 1 else ''


def _exports_map(context):
    exports = {}
    for path, mod in context['modules'].items():
        if mod.get('syntax_error'):
            continue
        exports[path] = set(mod.get('exports') or [])
    return exports


def check_contracts(files, context=None, planned=None):
    """Validate cross-file contracts. `planned` — the full file manifest so a
    module that exists on the board but is not generated yet is not a false
    missing-module hit."""
    if context is None:
        context = build_context(files)
    if not isinstance(planned, (set, frozenset, list, tuple, type(None))):
        raise ContractError('planned must be a collection of paths')
    planned = set(planned or []) | set(context['tree'])
    violations = []

    def add(kind, path, detail, related=(), line=None):
        if len(violations) < MAX_VIOLATIONS:
            violations.append({'kind': kind, 'path': path, 'detail': detail,
                               'related': sorted({p for p in related if p and p != path}),
                               'line': line})

    exports = _exports_map(context)

    # --- syntax ---
    for path, mod in sorted(context['modules'].items()):
        if mod.get('syntax_error'):
            add('syntax', path, '%s: %s' % (path, mod['syntax_error']))

    by_name = context['by_name']

    def resolve(module):
        if not module:
            return None
        if module in by_name:
            return by_name[module]
        core = module.split('.')[0]
        return by_name.get(core)

    # usage facts parsed once per module
    usage = {}
    for path, mod in context['modules'].items():
        if mod.get('syntax_error'):
            continue
        try:
            tree = ast.parse(next(f['content'] for f in files if f['path'] == path))
        except (StopIteration, SyntaxError):
            continue
        base_uses = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    if isinstance(base, ast.Name):
                        base_uses.add(base.id)
        usage[path] = {'base_uses': base_uses, 'tree': tree}

    # --- missing-export / missing-class / missing-module (from X import n) ---
    for path, mod in sorted(context['modules'].items()):
        if mod.get('syntax_error'):
            continue
        tree = usage.get(path, {}).get('tree')
        if tree is None:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or node.level:
                continue
            module = node.module or ''
            target = resolve(module)
            if target is None:
                cand = module.replace('.', '/') + '.py'
                cand_pkg = module.replace('.', '/') + '/__init__.py'
                if cand in planned or cand_pkg in planned:
                    add('missing-module', path,
                        '%s imports from %s — module not generated' % (path, module),
                        related=[p for p in (cand, cand_pkg) if p in planned],
                        line=node.lineno)
                continue
            if target == path:
                continue
            if context['modules'][target].get('syntax_error'):
                continue  # the 'syntax' violation already covers this target
            for alias in node.names:
                if alias.name == '*':
                    continue
                if alias.name in exports.get(target, ()):
                    continue
                used_as_class = alias.name in usage.get(path, {}).get('base_uses', ())
                kind = 'missing-class' if used_as_class else 'missing-export'
                add(kind, path,
                    '%s line %s: %s imports %s from %s — not exported by %s (exports: %s)'
                    % (path, node.lineno, 'uses' if used_as_class else 'imports',
                       alias.name, module, target,
                       ', '.join(sorted(exports.get(target, ()))[:8]) or '(none)'),
                    related=[target], line=node.lineno)

    # --- missing-attribute (import X; X.name) ---
    for path, mod in sorted(context['modules'].items()):
        for use in mod.get('attr_uses', []):
            target = resolve(use['module'])
            if target is None or target == path:
                continue
            if context['modules'][target].get('syntax_error'):
                continue
            if use['attr'].startswith('__') and use['attr'].endswith('__'):
                continue
            if use['attr'] not in exports.get(target, ()):
                add('missing-attribute', path,
                    '%s line %s: %s.%s used but %s does not define %s (exports: %s)'
                    % (path, use['lineno'], use['alias'], use['attr'], target,
                       use['attr'], ', '.join(sorted(exports.get(target, ()))[:8]) or '(none)'),
                    related=[target], line=use['lineno'])

    # --- call-arity (project functions only) ---
    signatures = {}
    for path, mod in context['modules'].items():
        for fn in mod.get('functions', []):
            signatures.setdefault(fn['name'], (path, fn))
    for path, mod in sorted(context['modules'].items()):
        tree = usage.get(path, {}).get('tree')
        if tree is None:
            continue
        local_names = {fn['name'] for fn in mod.get('functions', [])}
        for imp in mod.get('imports', []):
            if imp['kind'] == 'from':
                for alias in imp['names']:
                    local_names.add(alias['as'] or alias['name'])
        for call in (c for c in mod.get('calls', [])):
            name = call['name']
            if name not in local_names or call['has_star'] or call['has_kwstar']:
                continue
            found = signatures.get(name)
            if not found:
                continue
            target, sig = found
            if sig['has_varargs'] or sig['has_kwargs']:
                continue
            pos = call['pos']
            covered = pos + len([k for k in call.get('kw', []) if k in sig['args']])
            bad = None
            if covered < sig['required']:
                bad = 'needs at least %s args, got %s (%s by keyword)' % (
                    sig['required'], covered, covered - pos)
            elif pos > sig['max_positional']:
                bad = 'accepts at most %s positional args, got %s' % (sig['max_positional'], pos)
            if bad:
                add('call-arity', path,
                    '%s line %s: %s(%s) called with %d positional args — %s (defined in %s)'
                    % (path, call['lineno'], name, ', '.join(sig['args']), pos, bad, target),
                    related=[target], line=call['lineno'])

    # --- api-mismatch (frontend fetch vs backend routes) ---
    routes = context.get('routes') or []
    route_rules = [(r, _rule_regex(r['rule'])) for r in routes]
    for fetch in context.get('fetches', []):
        url = _normalize_url(fetch['url'])
        matched = None
        same_prefix = []
        for route, regex in route_rules:
            if regex.match(url):
                if fetch['method'] in route['methods']:
                    matched = route
                    break
                same_prefix.append(route)
        if matched:
            continue
        closest = same_prefix or [
            r for r, _ in route_rules
            if _first_segment(r['rule']) == _first_segment(url)]
        if not closest and not routes:
            # Function-based backend (no framework routes — the R3 benchmark
            # project): the URL's last segment must map to a project function
            # (todos / get_todos / list_todos / todos_handler ...). A frontend
            # call with no such function is real endpoint drift.
            if '://' in fetch['url']:
                continue  # external API — not this project's endpoint
            segment = url.rstrip('/').split('/')[-1]
            if not segment or segment == '/' or '${' in segment:
                continue
            if not signatures:
                continue  # no python functions at all — nothing to pair
            family = {n for n in signatures
                      if n == segment or n.endswith('_' + segment)
                      or n.startswith(segment + '_')}
            candidates = {segment, 'get_' + segment, 'post_' + segment,
                          'put_' + segment, 'delete_' + segment, 'patch_' + segment,
                          'handle_' + segment, 'serve_' + segment, 'list_' + segment,
                          'api_' + segment, segment + '_api', segment + '_handler'}
            if family or (set(signatures) & candidates):
                continue
            add('missing-export', fetch['path'],
                '%s line %s: %s %s — no backend function serves "%s" '
                '(%d project functions checked)'
                % (fetch['path'], fetch['lineno'], fetch['method'], fetch['url'],
                   segment, len(signatures)),
                related=sorted({p for p, _ in signatures.values()})[:4],
                line=fetch['lineno'])
            continue
        add('api-mismatch', fetch['path'],
            '%s line %s: %s %s has no matching backend route%s (routes: %s)'
            % (fetch['path'], fetch['lineno'], fetch['method'], fetch['url'],
               ' (method mismatch)' if closest else '',
               '; '.join('%s %s' % (','.join(r['methods']), r['rule'])
                         for r in (closest or routes)[:4])),
            related=[r['path'] for r in (closest or routes)[:4]], line=fetch['lineno'])

    return {'ok': not violations, 'violations': violations,
            'context': context}


def interface_problems(files):
    """Backward-compatible problems list ({kind, path, detail}) for
    coordinator.verify_interfaces: syntax + import/export level problems only."""
    result = check_contracts(files)
    kinds = {'syntax', 'missing-module', 'missing-export', 'missing-class',
             'missing-attribute'}
    return [{'kind': v['kind'], 'path': v['path'], 'detail': v['detail']}
            for v in result['violations'] if v['kind'] in kinds]


def contract_summary(violations):
    """Compact text for repair prompts / agent context."""
    if not violations:
        return ''
    lines = ['CONTRACT VIOLATIONS (fix these exact problems):']
    for v in violations[:10]:
        lines.append('- [%s] %s' % (v['kind'], v['detail']))
    return '\n'.join(lines)
