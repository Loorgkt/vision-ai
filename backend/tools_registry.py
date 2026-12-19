"""R6: extension/tool registry — real offline tools with safety limits.

Every tool is a pure function over strings: no network, no filesystem, no code
execution. The registry enforces input/output caps, a per-call timeout, and
enable/disable switching; every call is journalled. The `docs_search` tool
searches the offline documentation bundle only — network tools do not exist
here by design.
"""
from __future__ import annotations

import ast
import hashlib
import html.parser
import json
import re
import threading
import time

MAX_INPUT = 200_000
MAX_OUTPUT = 50_000
MAX_JOURNAL = 100
CALL_TIMEOUT_S = 10


class ToolError(ValueError):
    pass


# ---------------- individual tools (pure string -> dict) ----------------

def json_validate(payload):
    """Parse JSON text; report the first decode error with its position."""
    text = payload.get('text', '')
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        return {'ok': False, 'errors': ['line %d col %d: %s' % (error.lineno, error.colno, error.msg)]}
    kind = type(data).__name__
    return {'ok': True, 'errors': [], 'info': 'valid JSON (%s)' % kind}


class _HTMLCheck(html.parser.HTMLParser):
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.errors, self.ids, self.seen_title, self.has_h1 = [], [], {}, False, False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            self.ids[attrs['id']] = self.ids.get(attrs['id'], 0) + 1
        if tag == 'img' and 'alt' not in attrs:
            self.errors.append('img without alt attribute')
        if tag == 'title':
            self.seen_title = True
        if tag == 'h1':
            self.has_h1 = True
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if not self.stack:
            self.errors.append('closing <%s> without opening tag' % tag)
            return
        if self.stack[-1] == tag:
            self.stack.pop()
        elif tag in self.stack:
            while self.stack and self.stack[-1] != tag:
                self.errors.append('unclosed <%s>' % self.stack.pop())
            if self.stack:
                self.stack.pop()
        else:
            self.errors.append('stray closing </%s>' % tag)


def html_check(payload):
    """Structural HTML checks: tag balance, duplicate ids, alt/title/h1 basics."""
    parser = _HTMLCheck()
    try:
        parser.feed(payload.get('text', ''))
        parser.close()
    except Exception as error:  # noqa: BLE001 - report parser failures honestly
        return {'ok': False, 'errors': ['parse error: %s' % error]}
    errors = list(parser.errors)
    for ident, count in parser.ids.items():
        if count > 1:
            errors.append('duplicate id %r (x%d)' % (ident, count))
    errors.extend('unclosed <%s>' % tag for tag in reversed(parser.stack))
    if not parser.seen_title:
        errors.append('missing <title>')
    if not parser.has_h1:
        errors.append('missing <h1>')
    return {'ok': not errors, 'errors': errors[:50]}


def py_lint(payload):
    """AST-based python lint: syntax, unused imports, bare except, '== None'."""
    text = payload.get('text', '')
    errors = []
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return {'ok': False, 'errors': ['syntax error line %d: %s' % (error.lineno or 0, error.msg)]}
    imported = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported[(alias.asname or alias.name.split('.')[0])] = node.lineno
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported[(alias.asname or alias.name)] = node.lineno
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    used |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute):
            base = n
            while isinstance(base, ast.Attribute):
                base = base.value
            if isinstance(base, ast.Name):
                used.add(base.id)
    for name, lineno in imported.items():
        if name not in used and name != '*':
            errors.append('line %d: unused import %r' % (lineno, name))
    for n in ast.walk(tree):
        if isinstance(n, ast.ExceptHandler) and n.type is None:
            errors.append('line %d: bare except' % n.lineno)
        if isinstance(n, ast.Compare):
            for op, comp in zip(n.ops, n.comparators):
                if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(comp, ast.Constant) and comp.value is None:
                    errors.append('line %d: comparison with None (use "is"/"is not")' % n.lineno)
    for i, line in enumerate(text.splitlines(), 1):
        if len(line) > 120:
            errors.append('line %d: too long (%d chars)' % (i, len(line)))
    return {'ok': not errors, 'errors': errors[:50]}


def py_format(payload):
    """Canonical python formatting via ast round-trip + whitespace hygiene."""
    text = payload.get('text', '')
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return {'ok': False, 'errors': ['syntax error line %d: %s' % (error.lineno or 0, error.msg)], 'text': None}
    out = ast.unparse(tree)
    out = '\n'.join(line.rstrip() for line in out.splitlines()) + '\n'
    return {'ok': True, 'errors': [], 'text': out, 'changed': out != text}


def docs_search(payload):
    """Search the OFFLINE docs bundle (string index passed by the caller)."""
    query = (payload.get('query') or '').strip()
    docs = payload.get('docs') or []
    if not query:
        return {'ok': False, 'errors': ['empty query']}
    tokens = [t for t in re.findall(r'[\w.-]+', query, flags=re.U) if t][:8]
    hits = []
    for entry in docs:
        title = str(entry.get('title', ''))[:120]
        body = str(entry.get('body', ''))[:20_000]
        score = sum(body.lower().count(t.lower()) + title.lower().count(t.lower()) * 3 for t in tokens)
        if score:
            snippet_at = max(0, body.lower().find(tokens[0].lower()) - 60) if tokens else 0
            hits.append({'title': title, 'score': score, 'snippet': body[snippet_at:snippet_at + 200]})
    hits.sort(key=lambda h: -h['score'])
    return {'ok': True, 'errors': [], 'hits': hits[:10]}


# ---------------- quality engine checkers (module 1) ----------------

def complexity_check(payload):
    """Quality Engine: per-function size, nesting and branch complexity via AST.

    Pure static analysis — never executes the code it inspects."""
    text = payload.get('text', '')
    findings = []
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return {'ok': False, 'errors': ['syntax error line %d: %s' % (error.lineno or 0, error.msg)],
                'findings': []}

    def span(node):
        return (getattr(node, 'end_lineno', node.lineno) or node.lineno) - node.lineno + 1

    def nesting(node, depth=0):
        deepest = depth
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.If, ast.For, ast.While, ast.With, ast.Try)):
                deepest = max(deepest, nesting(child, depth + 1))
            else:
                deepest = max(deepest, nesting(child, depth))
        return deepest

    def branches(node):
        count = 0
        for child in ast.walk(node):
            if isinstance(child, (ast.If, ast.For, ast.While, ast.ExceptHandler, ast.Assert)):
                count += 1
            elif isinstance(child, ast.BoolOp):
                count += max(0, len(child.values) - 1)
            elif isinstance(child, (ast.IfExp,)):
                count += 1
        return count

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            length = span(node)
            complexity = 1 + branches(node)
            depth = nesting(node)
            problems = []
            if length > 100:
                problems.append('long-function')
            elif length > 50:
                problems.append('sizeable-function')
            if complexity > 20:
                problems.append('high-complexity')
            elif complexity > 10:
                problems.append('elevated-complexity')
            if depth > 4:
                problems.append('deep-nesting')
            findings.append({'function': node.name, 'line': node.lineno, 'lines': length,
                             'complexity': complexity, 'max_nesting': depth, 'problems': problems})
    module_lines = text.count('\n') + 1
    module_problems = ['long-module'] if module_lines > 400 else []
    return {'ok': True, 'errors': [], 'findings': findings,
            'module_lines': module_lines, 'module_problems': module_problems}


_SECRET_NAME = re.compile(r'(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL)', re.I)
_SECRET_VALUE = re.compile(r'^["\'][A-Za-z0-9_\-]{16,}["\']$')
_SQL = re.compile(r'\b(SELECT|INSERT|UPDATE|DELETE|DROP)\b', re.I)


def security_scan(payload):
    """Quality Engine: dangerous-pattern detection with file/line precision.

    Pure static analysis — never executes the code it inspects."""
    text = payload.get('text', '')
    findings = []
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return {'ok': False, 'errors': ['syntax error line %d: %s' % (error.lineno or 0, error.msg)],
                'findings': []}
    lines = text.splitlines()

    def add(kind, severity, line, detail):
        findings.append({'kind': kind, 'severity': severity, 'line': line, 'detail': detail[:160]})

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = ''
            func = node.func
            if isinstance(func, ast.Name):
                name = func.id
            elif isinstance(func, ast.Attribute):
                name = func.attr
            if name in ('eval', 'exec', 'compile', '__import__'):
                add('code-execution', 'high', node.lineno, '%s() call' % name)
            elif name == 'system':
                add('shell-execution', 'high', node.lineno, 'os/system()-style call')
            elif name in ('Popen', 'run', 'call', 'check_output', 'check_call'):
                for kw in node.keywords:
                    if kw.arg == 'shell' and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        add('shell-execution', 'high', node.lineno, 'subprocess with shell=True')
            elif name in ('load', 'loads') and isinstance(func, ast.Attribute) and \
                    isinstance(func.value, ast.Name) and func.value.id == 'pickle':
                add('unsafe-deserialization', 'high', node.lineno, 'pickle.%s — arbitrary code on crafted input' % name)
            elif name == 'load' and isinstance(func, ast.Attribute) and \
                    isinstance(func.value, ast.Name) and func.value.id == 'yaml':
                safe = any(kw.arg == 'Loader' and 'Safe' in ast.dump(kw.value) for kw in node.keywords)
                if not safe:
                    add('unsafe-deserialization', 'medium', node.lineno, 'yaml.load without SafeLoader')
            elif name in ('md5', 'sha1'):
                add('weak-crypto', 'low', node.lineno, 'hashlib.%s is weak' % name)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and _SECRET_NAME.search(target.id):
                    value = node.value
                    if isinstance(value, ast.Constant) and isinstance(value.value, str) and \
                            _SECRET_VALUE.match(repr(value.value).replace('\\', '')) and len(value.value) >= 16:
                        add('hardcoded-secret', 'high', node.lineno,
                            'long literal assigned to %r' % target.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add,)):
            joined = ast.dump(node)
            if _SQL.search(joined):
                add('sql-concatenation', 'medium', node.lineno, 'SQL built by string concatenation')
        if isinstance(node, ast.JoinedStr):
            template = ''.join(v.value for v in node.values if isinstance(v, ast.Constant))
            if _SQL.search(template):
                add('sql-concatenation', 'medium', node.lineno, 'SQL built by f-string')

    for index, line in enumerate(lines, 1):
        if re.search(r'(api[_-]?key|secret|token|password)\s*=\s*["\'][A-Za-z0-9_\-]{16,}["\']', line, re.I):
            if not any(f['line'] == index for f in findings):
                add('hardcoded-secret', 'high', index, 'literal credential in assignment')
    return {'ok': True, 'errors': [], 'findings': findings}


def knowledge_search(payload):
    """Knowledge Engine: offline documentation retrieval (bounded, no network)."""
    import os as _os
    import sys as _sys
    here = _os.path.dirname(_os.path.abspath(__file__))
    if here not in _sys.path:
        _sys.path.insert(0, here)
    import knowledge as _knowledge
    return _knowledge.knowledge_search_tool(payload)


# ---------------- registry ----------------

class ToolRegistry:
    def __init__(self):
        self._lock = threading.Lock()
        self._tools = {
            'json_validate': {'description': 'Validate JSON text and report decode errors', 'handler': json_validate},
            'html_check': {'description': 'Structural HTML checks (tags, ids, alt, title, h1)', 'handler': html_check},
            'py_lint': {'description': 'Python lint via AST (unused imports, bare except, style)', 'handler': py_lint},
            'py_format': {'description': 'Canonical python formatting (AST round-trip)', 'handler': py_format},
            'docs_search': {'description': 'Search the offline documentation bundle', 'handler': docs_search},
            'complexity_check': {'description': 'Quality Engine: per-function size, nesting and branch complexity (AST)', 'handler': complexity_check},
            'security_scan': {'description': 'Quality Engine: dangerous-pattern detection with line precision (AST)', 'handler': security_scan},
            'knowledge_search': {'description': 'Knowledge Engine: offline docs retrieval (python/http/godot/unity/roblox/sql/testing)', 'handler': knowledge_search},
        }
        self._state = {name: {'enabled': True, 'calls': 0, 'errors': 0} for name in self._tools}
        self._journal = []

    # -- management --
    def list(self):
        with self._lock:
            return [{'name': name, 'description': self._tools[name]['description'], **self._state[name]}
                    for name in self._tools]

    def set_enabled(self, name, enabled):
        if name not in self._tools:
            raise ToolError('Unknown tool')
        with self._lock:
            self._state[name]['enabled'] = bool(enabled)

    def journal(self, limit=20):
        with self._lock:
            return list(self._journal[-int(limit):])

    # -- calls --
    def call(self, name, payload):
        started = time.time()
        if name not in self._tools:
            raise ToolError('Unknown tool')
        with self._lock:
            if not self._state[name]['enabled']:
                raise ToolError('Tool disabled')
            self._state[name]['calls'] += 1
        if not isinstance(payload, dict):
            raise ToolError('Expected an object payload')
        text_keys = ('text', 'query')
        for key in text_keys:
            if key in payload and not isinstance(payload[key], str):
                raise ToolError('Payload field %r must be a string' % key)
        size = sum(len(str(v)) for v in payload.values())
        if size > MAX_INPUT:
            raise ToolError('Input too large (max %d chars)' % MAX_INPUT)

        result, failure = None, None

        def target():
            nonlocal result, failure
            try:
                result = self._tools[name]['handler'](payload)
            except Exception as error:  # noqa: BLE001 - honest error, journaled below
                failure = '%s: %s' % (type(error).__name__, error)

        worker = threading.Thread(target=target, daemon=True)
        worker.start()
        worker.join(CALL_TIMEOUT_S)
        if worker.is_alive():
            failure = 'timeout after %ss' % CALL_TIMEOUT_S
        if failure is not None:
            with self._lock:
                self._state[name]['errors'] += 1
            self._record(name, started, False, failure)
            raise ToolError(failure)
        encoded = json.dumps(result, ensure_ascii=False, default=str)
        if len(encoded) > MAX_OUTPUT:
            result = {'ok': False, 'errors': ['output too large (tool contract violation)']}
        self._record(name, started, bool(result.get('ok')), 'ok' if result.get('ok') else 'findings')
        return result

    def _record(self, name, started, ok, note):
        with self._lock:
            self._journal.append({'tool': name, 'ok': bool(ok), 'note': str(note)[:120],
                                  'duration_ms': int((time.time() - started) * 1000),
                                  'at': time.time(),
                                  'input_sha': None})
            del self._journal[:-MAX_JOURNAL]


REGISTRY = ToolRegistry()


def tool_audit_files(files):
    """Run the right validator per file type; return check entries for reports."""
    checks = []
    for f in files:
        path, content = f.get('path', ''), f.get('content', '')
        tool = None
        if path.lower().endswith('.json'):
            tool = 'json_validate'
        elif path.lower().endswith(('.html', '.htm')):
            tool = 'html_check'
        elif path.lower().endswith('.py'):
            tool = 'py_lint'
        if tool is None:
            continue
        try:
            result = REGISTRY.call(tool, {'text': content})
            checks.append({'check': 'tool:%s:%s' % (tool, path), 'ok': result.get('ok', False),
                           'findings': result.get('errors', [])[:10]})
        except ToolError as error:
            checks.append({'check': 'tool:%s:%s' % (tool, path), 'ok': False, 'findings': [str(error)]})
    return checks
