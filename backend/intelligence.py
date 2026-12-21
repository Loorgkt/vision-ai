"""Deep Programming Intelligence (Level 3, block 1).

Structured engineering reasoning BEFORE code generation:
  analyze_requirements  — functional / non-functional / constraints / risks
  design_architecture   — components, interfaces, data model, technology
                          choices with compared ALTERNATIVES and rationale
  self_check_design     — an independent reviewer pass over the design;
                          issues are returned for one bounded revision
  analyze_code_architecture — deterministic architectural problem detection
                          over existing code (cycles, coupling, god-files,
                          layering violations against the design)
  DecisionLog           — every engineering decision with rationale, persisted
                          as text (feeds the Long-Term Project Engine)

Everything returns validated plain structures; no engine is duplicated:
model calls go through agent_workflow's call_validated, code analysis reuses
quality's import graph and project facts.
"""
from __future__ import annotations

import json
import time
import sys
import threading
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parent / 'sandbox')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import agent_workflow as aw  # noqa: E402
import quality as _quality  # noqa: E402

MAX_ITEMS = 24


class IntelligenceError(aw.WorkflowError):
    pass


# ---------------- validators ----------------

def _str_list(value, field, allow_empty=True):
    if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
        raise IntelligenceError('%s must be a list of non-empty strings' % field)
    if not allow_empty and not value:
        raise IntelligenceError('%s must not be empty' % field)
    if len(value) > MAX_ITEMS:
        raise IntelligenceError('%s too long' % field)
    return [x.strip()[:300] for x in value]


def validate_requirements(data):
    if not isinstance(data, dict):
        raise IntelligenceError('requirements must be an object')
    out = {}
    for key in ('functional', 'non_functional', 'constraints', 'risks', 'assumptions'):
        out[key] = _str_list(data.get(key, []), key, allow_empty=(key != 'functional'))
    if not out['functional']:
        raise IntelligenceError('functional requirements must not be empty')
    return out


def validate_design(data):
    if not isinstance(data, dict):
        raise IntelligenceError('design must be an object')
    components = data.get('components')
    if not isinstance(components, list) or not 1 <= len(components) <= MAX_ITEMS:
        raise IntelligenceError('components must be a non-empty list')
    seen = set()
    out_components = []
    for c in components:
        if not isinstance(c, dict) or not isinstance(c.get('name'), str):
            raise IntelligenceError('each component needs a name')
        name = c['name'].strip()[:80]
        if name in seen:
            raise IntelligenceError('duplicate component name %r' % name)
        seen.add(name)
        out_components.append({
            'name': name,
            'responsibility': str(c.get('responsibility', ''))[:400],
            'files': _str_list(c.get('files', []), 'component files'),
            'interfaces': _str_list(c.get('interfaces', []), 'component interfaces'),
        })
    choices = data.get('technology_choices')
    if not isinstance(choices, list) or not 1 <= len(choices) <= MAX_ITEMS:
        raise IntelligenceError('technology_choices must be a non-empty list')
    out_choices = []
    for ch in choices:
        if not isinstance(ch, dict) or not isinstance(ch.get('decision'), str):
            raise IntelligenceError('each technology choice needs a decision')
        options = ch.get('options')
        if not isinstance(options, list) or not 1 <= len(options) <= 6:
            raise IntelligenceError('each choice needs 1..6 compared options')
        out_options = []
        for opt in options:
            if not isinstance(opt, dict) or not isinstance(opt.get('name'), str):
                raise IntelligenceError('each option needs a name')
            out_options.append({'name': opt['name'][:80],
                                'pros': _str_list(opt.get('pros', []), 'option pros'),
                                'cons': _str_list(opt.get('cons', []), 'option cons')})
        chosen = ch.get('chosen')
        names = {o['name'] for o in out_options}
        if chosen not in names:
            # Models often paraphrase the chosen value; snap to the closest
            # option (case-insensitive) and fall back to the first option so a
            # wording mismatch never fails the whole design step.
            lowered = {o['name'].lower(): o['name'] for o in out_options}
            chosen = lowered.get(str(chosen).strip().lower()) or out_options[0]['name']
        out_choices.append({'decision': ch['decision'][:200], 'options': out_options,
                            'chosen': chosen, 'rationale': str(ch.get('rationale', ''))[:400]})
    return {
        'components': out_components,
        'data_model': _str_list(data.get('data_model', []), 'data_model'),
        'technology_choices': out_choices,
        'risks': _str_list(data.get('risks', []), 'design risks'),
    }


def validate_review(data):
    if not isinstance(data, dict):
        raise IntelligenceError('review must be an object')
    verdict = data.get('verdict')
    if verdict not in ('pass', 'revise'):
        raise IntelligenceError('verdict must be pass or revise')
    return {'verdict': verdict,
            'issues': _str_list(data.get('issues', []), 'issues'),
            'checks': _str_list(data.get('checks', []), 'checks')}


# ---------------- model-backed phases ----------------

MODEL_RETRY_ATTEMPTS = 3       # in-process tries per model call (bounded)
transient_sleep = time.sleep   # seam: tests replace it to stay fast


def _call(gateway, role, system, user, validate):
    """Model call with a BOUNDED retry + exponential backoff for temporary
    errors and timeouts (429/524/5xx/'Model unavailable: TimeoutError').
    Exhausted retries re-raise so the job-level pause machinery takes over
    with the stage checkpoint already saved."""
    last = None
    for attempt in range(MODEL_RETRY_ATTEMPTS):
        try:
            return aw.AgentWorkflow(gateway, Path('/dev/null')).call_validated(
                role, system, user, validate)
        except Exception as error:
            if not aw.is_transient_error(error):
                raise
            last = error
            if attempt + 1 < MODEL_RETRY_ATTEMPTS:
                transient_sleep(8 * (2 ** attempt))
    raise last


def analyze_requirements(goal, gateway):
    """Structured requirements analysis for a complex goal."""
    system = ('Return only a valid JSON object. Shape: {"functional": ["..."], '
              '"non_functional": ["..."], "constraints": ["..."], "risks": ["..."], '
              '"assumptions": ["..."]}. Analyze the goal as a senior engineer: '
              'extract concrete functional requirements (testable), non-functional '
              'requirements (performance, security, usability), hard constraints, '
              'project risks and assumptions. 3..20 items per list, no fluff.')
    data, model = _call(gateway, 'architect', system, goal, validate_requirements)
    data['model'] = model
    return data


def design_architecture(goal, requirements, gateway, existing=None):
    """Architecture design with COMPARED alternatives and explicit choices."""
    user = json.dumps({'goal': goal, 'requirements': requirements,
                       'existing_project': existing or None}, ensure_ascii=False)
    system = ('Return only a valid JSON object. Shape: {"components": [{"name", '
              '"responsibility", "files": ["path"], "interfaces": ["..."]}], '
              '"data_model": ["..."], "technology_choices": [{"decision", '
              '"options": [{"name", "pros": [], "cons": []}], "chosen", '
              '"rationale"}], "risks": ["..."]}. Design the architecture: split '
              'the system into 2..12 components with clear responsibilities and '
              'file ownership (no file appears in two components). For EVERY '
              'technology choice compare at least 2 real options with pros/cons '
              'and pick one with rationale. Interfaces describe how components '
              'talk (imports, API shapes).')
    data, model = _call(gateway, 'architect', system, user, validate_design)
    data['model'] = model
    return data


def self_check_design(goal, requirements, design, gateway):
    """Independent reviewer pass: finds design issues before any code exists."""
    user = json.dumps({'goal': goal, 'requirements': requirements, 'design': design},
                      ensure_ascii=False)
    system = ('Return only a valid JSON object. Shape: {"verdict": "pass"|"revise", '
              '"issues": ["..."], "checks": ["..."]}. Review the design as a '
              'principal engineer: missing requirements, component overlaps, '
              'unclear interfaces, technology choices without trade-offs, risks '
              'without mitigation. List every concrete check you performed. '
              'Verdict "pass" only when the design is implementable as-is.')
    data, model = _call(gateway, 'reviewer', system, user, validate_review)
    data['model'] = model
    return data


def refine_design(goal, requirements, design, review, gateway):
    """One bounded revision addressing the review issues."""
    user = json.dumps({'goal': goal, 'requirements': requirements,
                       'design': design, 'review_issues': review.get('issues')},
                      ensure_ascii=False)
    system = ('Return only a valid JSON object with the SAME design Shape '
              '({"components", "data_model", "technology_choices", "risks"}). '
              'Revise the design to resolve every review issue. Keep what works.')
    data, model = _call(gateway, 'architect', system, user, validate_design)
    data['model'] = model
    return data


# ---------------- deterministic code analysis ----------------

def analyze_code_architecture(files, design=None):
    """Architectural problems over real code: cycles, coupling, god-files and
    (when a design is given) layering violations and file-ownership conflicts."""
    graph = _quality.internal_graph(files)
    module_to_path = {f['path'][:-3].replace('/', '.'): f['path']
                      for f in files if f['path'].endswith('.py')}
    sizes = {f['path']: len(f['content'].splitlines()) for f in files}
    fan_out = {p: len(set(deps)) for p, deps in graph.items()}
    fan_in = {}
    for p, deps in graph.items():
        for d in deps:
            fan_in[d] = fan_in.get(d, 0) + 1
    def _as_path(node):
        return module_to_path.get(node, node)
    problems = []
    for p, n in fan_out.items():
        if n >= 8:
            problems.append({'kind': 'high-fan-out', 'path': _as_path(p), 'detail': '%d outgoing imports' % n})
    for p, n in fan_in.items():
        if n >= 8:
            problems.append({'kind': 'high-fan-in', 'path': _as_path(p), 'detail': '%d incoming imports' % n})
    for p, n in sizes.items():
        if n >= 500:
            problems.append({'kind': 'god-file', 'path': p, 'detail': '%d lines' % n})
    # simple cycle detection (bounded depth)
    def _find_cycle():
        stack, onstack = [], set()
        visited = set()

        def dfs(node):
            if node in onstack:
                return stack[stack.index(node):] + [node]
            if node in visited or len(stack) > 40:
                return None
            visited.add(node)
            stack.append(node)
            onstack.add(node)
            for nxt in graph.get(node, ()):
                found = dfs(nxt)
                if found:
                    return found
            stack.pop()
            onstack.discard(node)
            return None

        for node in list(graph):
            found = dfs(node)
            if found:
                return found
        return None

    cycle = _find_cycle()
    if cycle:
        problems.append({'kind': 'import-cycle', 'path': _as_path(cycle[0]), 'detail': ' -> '.join(cycle[:8])})
    if design:
        owners = {}
        for comp in design.get('components', []):
            for f in comp.get('files', []):
                owners.setdefault(f, []).append(comp['name'])
        for f, comps in owners.items():
            if len(comps) > 1:
                problems.append({'kind': 'ownership-conflict', 'path': f,
                                 'detail': 'claimed by %s' % ', '.join(comps)})
        name_by_file = {f: comp['name'] for comp in design.get('components', [])
                        for f in comp.get('files', [])}
        for p, deps in graph.items():
            src = name_by_file.get(p)
            for d in deps:
                dst = name_by_file.get(d)
                if src and dst and src != dst:
                    cross = '%s -> %s' % (src, dst)
                    problems.append({'kind': 'cross-component-import', 'path': p,
                                     'detail': cross})
    return {'problems': problems,
            'metrics': {'files': len(files), 'edges': sum(fan_out.values()),
                        'max_fan_out': max(fan_out.values(), default=0),
                        'max_fan_in': max(fan_in.values(), default=0),
                        'max_lines': max(sizes.values(), default=0)}}


# ---------------- decision log ----------------

class DecisionLog:
    """Ordered engineering decisions with rationale (shared, thread-safe)."""

    def __init__(self, entries=None):
        self._lock = threading.Lock()
        self._entries = [dict(e) for e in (entries or [])]

    def decide(self, decision, rationale, alternatives=None, source='engineer'):
        entry = {'at': time.time(), 'decision': str(decision)[:300],
                 'rationale': str(rationale)[:500], 'source': source[:40],
                 'alternatives': [str(a)[:120] for a in (alternatives or [])][:8]}
        with self._lock:
            self._entries.append(entry)
        return entry

    def from_design(self, design):
        for choice in design.get('technology_choices', []):
            self.decide('%s: chose %s' % (choice['decision'], choice['chosen']),
                        choice.get('rationale', ''),
                        [o['name'] for o in choice.get('options', [])],
                        source='design')

    def entries(self):
        with self._lock:
            return [dict(e) for e in self._entries]

    def render(self, limit=12):
        lines = ['Engineering decisions (most recent last):']
        for e in self._entries[-limit:]:
            lines.append('- %s | %s | alternatives: %s' % (
                e['decision'], e['rationale'][:120], ', '.join(e['alternatives']) or 'none'))
        return '\n'.join(lines)
