"""Multi-Agent Development: specialized agent roles over the existing gateway.

The pipeline keeps its single model gateway (roles 'developer'/'debugger' stay
the routing keys — no model-router changes). This module adds the ARCHITECTURE
of specialized agents on top:

- Architect / Backend / Frontend / Game Developer / AI Developer /
  Tester / Debugger / Reviewer agents — prompt profiles with a shared mission;
- TeamContext — ONE project context (structure, interfaces, contracts) that
  every agent prompt embeds, so independently generated files agree on APIs;
- dispatch: each task/manifest is routed to the agent whose specialty matches
  the files it produces.

Everything here is prompt/context shaping — deterministic, stdlib only.
"""
from __future__ import annotations

from project_context import render_contract

AGENT_ROLES = ('architect', 'backend', 'frontend', 'game_developer',
               'ai_developer', 'tester', 'debugger', 'reviewer')

_MISSIONS = {
    'architect': ('ARCHITECT AGENT — own the overall structure and the single '
                  'source of truth for interfaces. Any file you specify must '
                  'match the PROJECT INTERFACE CONTRACT below.'),
    'backend': ('BACKEND AGENT — server/API/data modules. Export exactly the '
                'names other modules import (see the contract); route paths and '
                'HTTP methods must match what the frontend calls; keep function '
                'signatures stable across files.'),
    'frontend': ('FRONTEND AGENT — HTML/JS/CSS and client logic. Call ONLY the '
                 'backend routes listed in the contract (path AND method); read '
                 'JSON exactly as the backend returns it; keep DOM code '
                 'separated from logic so tests can exercise the logic.'),
    'game_developer': ('GAME DEVELOPER AGENT — game loop, entities and rules. '
                       'Keep game logic pure (no display imports) and expose the '
                       'API the renderer/main module imports (see the contract); '
                       'deterministic step functions for testing.'),
    'ai_developer': ('AI DEVELOPER AGENT — model/API integration modules. Wrap '
                     'network calls behind small functions with fallbacks; the '
                     'wrapper names in the contract are the only ones other '
                     'modules may import; never hardcode secrets.'),
    'tester': ('TESTER AGENT — real tests (unittest/pytest style) that import '
               'the project modules exactly as exported in the contract. Name '
               'files test_*.py or tests.py. Assert real behavior; never claim '
               'tests ran; make tests hermetic (tempfile, port 0).'),
    'debugger': ('DEBUGGER AGENT — repair broken code with minimal diffs. First '
                 'fix the real cause shown in the failure output and the '
                 'CONTRACT VIOLATIONS list; adjust BOTH sides of a broken '
                 'interface if the contract itself is wrong; adjust tests only '
                 'when they assert wrong behavior.'),
    'reviewer': ('REVIEWER AGENT — judge structure, contracts and risks against '
                 'the contract; report concrete issues with file names.'),
}

_GAME_HINTS = ('game', 'snake', 'pygame', 'godot', 'unity', 'roblox', 'renderer',
               'sprite', 'entity', 'player', 'engine', 'puzzle')
_AI_HINTS = ('ai_', 'llm', 'rag', 'agent', 'embedding', 'prompt', 'openai',
             'model_client', 'chat', 'vision', 'inference')


def classify_path(path):
    """Map a file path to the specialist agent that should produce it."""
    low = path.lower()
    name = low.split('/')[-1]
    if name.startswith('test') and name.endswith('.py'):
        return 'tester'
    if name.endswith(('.html', '.htm', '.js', '.jsx', '.ts', '.tsx', '.css')):
        return 'frontend'
    if 'static/' in low or low.startswith('web/') or 'frontend' in low:
        return 'frontend'
    stem = name.rsplit('.', 1)[0]
    if any(hint in stem for hint in _GAME_HINTS):
        return 'game_developer'
    if any(hint in stem for hint in _AI_HINTS):
        return 'ai_developer'
    return 'backend'


def agent_for_paths(paths):
    """Dominant specialist for a manifest; ties resolve to backend."""
    counts = {}
    for path in paths:
        role = classify_path(path)
        counts[role] = counts.get(role, 0) + 1
    if not counts:
        return 'backend'
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ranked[0][0]


def mission(role):
    return _MISSIONS.get(role, _MISSIONS['backend'])


class TeamContext:
    """Shared project context every agent prompt embeds."""

    def __init__(self, context, goal=''):
        self.context = context
        self.goal = goal
        self._contract = render_contract(context) if context else ''

    @property
    def contract(self):
        return self._contract

    def agent_note(self, role, extra=''):
        parts = [mission(role)]
        if self._contract:
            parts.append(self._contract)
        if extra:
            parts.append(extra)
        return '\n\n'.join(parts)


def agent_guidance(role, context=None, extra=''):
    """Prompt guidance for one generation/repair call."""
    team = context if isinstance(context, TeamContext) else TeamContext(context or {}, '')
    return team.agent_note(role, extra=extra)


def plan_team(board_tasks, context=None):
    """Assign every task to its specialist; the shared contract stays one."""
    team = context if isinstance(context, TeamContext) else TeamContext(context or {}, '')
    plan = []
    for task in board_tasks:
        plan.append({
            'task_id': task.get('id'),
            'agent': agent_for_paths(task.get('files') or []),
            'files': list(task.get('files') or []),
        })
    return {'agents': plan, 'contract': team.contract}
