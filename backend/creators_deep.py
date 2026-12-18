"""R7: deep per-kind creator checklists — real, offline, deterministic.

Each function takes the project files ({path: content}) and returns check
entries with honest ok flags. The game/site checks here are static signals;
the live battery additionally drives the generated game in a real browser
(Playwright) and probes the site at phone width.
"""
from __future__ import annotations

import ast
import json
import re


def _files_map(files):
    return {f['path']: f['content'] for f in files}


def _all_text(files):
    return '\n'.join(f['content'] for f in files)


# ---------------- site ----------------

def deep_site(files):
    fm = _files_map(files)
    htmls = sorted(p for p in fm if p.lower().endswith(('.html', '.htm')))
    css = '\n'.join(fm[p] for p in fm if p.lower().endswith('.css'))
    checks = [{'check': 'deep:site:multi_page', 'ok': len(htmls) >= 2,
               'detail': 'html files: %s' % htmls}]
    broken = []
    for page in htmls:
        for href in re.findall(r'href=["\']([^"\']+)["\']', fm[page], flags=re.I):
            if href.startswith(('http://', 'https://', 'mailto:', '#', 'data:')):
                continue
            target = href.split('#')[0].split('?')[0]
            if target and target not in fm:
                broken.append('%s -> %s' % (page, href))
    checks.append({'check': 'deep:site:links_resolve', 'ok': not broken, 'detail': broken[:10]})
    index = fm.get('index.html', '')
    has_viewport = 'name="viewport"' in index or "name='viewport'" in index
    has_media = '@media' in css or '@media' in index
    checks.append({'check': 'deep:site:responsive', 'ok': has_viewport and has_media,
                   'detail': {'viewport_meta': has_viewport, 'media_queries': has_media}})
    checks.append({'check': 'deep:site:charset', 'ok': 'charset' in index.lower() and '<title' in index.lower()})
    return checks


# ---------------- game ----------------

def deep_game(files):
    text = _all_text(files)
    has_key = bool(re.search(r'addEventListener\(\s*[\'"]key(down|up|press)', text))
    has_touch = bool(re.search(r'addEventListener\(\s*[\'"](touch(start|end|move)|pointer(down|up|move)|mousedown)', text))
    has_loop = 'requestAnimationFrame' in text or 'setInterval' in text
    has_score = bool(re.search(r'score', text, re.I)) and bool(re.search(r'innerHTML|textContent|innerText|fillText', text))
    has_restart = bool(re.search(r'restart|reset', text, re.I))
    has_canvas = '<canvas' in text
    return [
        {'check': 'deep:game:keyboard_input', 'ok': has_key},
        {'check': 'deep:game:touch_input', 'ok': has_touch},
        {'check': 'deep:game:animation_loop', 'ok': has_loop},
        {'check': 'deep:game:score_updates_dom', 'ok': has_score},
        {'check': 'deep:game:restart', 'ok': has_restart},
        {'check': 'deep:game:canvas', 'ok': has_canvas},
    ]


# ---------------- telegram bot ----------------

def deep_telegram(files):
    text = _all_text(files)
    return [
        {'check': 'deep:bot:answer_callback', 'ok': 'answerCallbackQuery' in text},
        {'check': 'deep:bot:inline_keyboard', 'ok': 'inline_keyboard' in text and 'reply_markup' in text},
        {'check': 'deep:bot:photo_handling', 'ok': bool(re.search(r'[\'"]photo[\'"]', text))},
        {'check': 'deep:bot:once_mode', 'ok': '--once' in text and 'getUpdates' in text},
    ]


# ---------------- roblox ----------------

def deep_roblox(files):
    fm = _files_map(files)
    checks = []
    plan_ok, detail = False, {}
    if 'default.project.json' in fm:
        try:
            plan = json.loads(fm['default.project.json'])
            # Rojo plans put the tree at the top level (classic) or under
            # "place" (newer schema) — accept both.
            tree = plan.get('tree') or (plan.get('place') or {}).get('tree') or {}
            refs = []

            def walk(node, parent_path):
                if not isinstance(node, dict):
                    return
                path = node.get('$path')
                child_parent = parent_path
                if isinstance(path, str):
                    # Rojo accepts $path relative to the project dir OR to the
                    # parent's $path folder — a ref is good if either resolves.
                    refs.append((path, parent_path))
                    child_parent = parent_path + '/' + path if parent_path else path
                for key, value in node.items():
                    if key != '$path':
                        walk(value, child_parent)

            def resolved(ref, parent_path):
                candidates = [ref]
                if parent_path:
                    candidates.append(parent_path + '/' + ref)
                for cand in candidates:
                    cand = cand.strip('/')
                    if cand in fm or any(p.startswith(cand + '/') for p in fm):
                        return True
                return False

            walk(tree, '')
            missing = [r for r, parent in refs if not resolved(r, parent)]
            plan_ok = bool(tree) and not missing
            detail = {'refs': [r for r, _ in refs], 'missing': missing}
        except ValueError as error:
            detail = {'error': str(error)[:200]}
    checks.append({'check': 'deep:roblox:rojo_structure', 'ok': plan_ok, 'detail': detail})

    luau_files = [p for p in fm if p.endswith('.luau') or p.endswith('.lua')]
    problems = []
    for path in luau_files:
        problems.extend('%s: %s' % (path, p) for p in _luau_lint(fm[path]))
    checks.append({'check': 'deep:roblox:luau_lint', 'ok': bool(luau_files) and not problems,
                   'detail': {'luau_files': luau_files, 'problems': problems[:10]}})
    return checks


def _luau_lint(text):
    """Offline structural Luau lint (no luau binary in this environment)."""
    problems = []
    stripped = re.sub(r'--[^\n]*', '', text)
    stripped = re.sub(r'--[=[\[][\s\S]*?]?]=', '', stripped)
    stripped = re.sub(r'["\'][^"\']*["\']', '""', stripped)
    if re.search(r'\bfuction\b|\blcoal\b|\bretrun\b|\bretrn\b', stripped):
        problems.append('keyword typo')
    if 'loadstring' in stripped:
        problems.append('loadstring is forbidden')
    opens = len(re.findall(r'\b(function|if|for|while|do)\b', stripped))
    # `do` appears both standalone and in for/while heads; count block closers instead.
    ends = len(re.findall(r'\bend\b', stripped))
    functions = len(re.findall(r'\bfunction\b', stripped))
    ifs = len(re.findall(r'\bif\b', stripped))
    fors = len(re.findall(r'\bfor\b', stripped))
    whiles = len(re.findall(r'\bwhile\b', stripped))
    dos = len(re.findall(r'\bdo\b', stripped))
    repeats = len(re.findall(r'\brepeat\b', stripped))
    untils = len(re.findall(r'\buntil\b', stripped))
    expected_ends = functions + ifs + fors + whiles + max(0, dos - fors - whiles)
    if ends != expected_ends:
        problems.append('block balance: %d end vs %d expected' % (ends, expected_ends))
    if repeats != untils:
        problems.append('repeat/until balance: %d vs %d' % (repeats, untils))
    if re.search(r'\bcontinue\b', stripped):
        problems.append('"continue" is not valid Luau (use "continue" only in Luau 0.53+; prefer if/else)')
    return problems


# ---------------- video ----------------

def deep_video(files):
    fm = _files_map(files)
    checks = []
    if 'video-plan.json' in fm:
        try:
            plan = json.loads(fm['video-plan.json'])
            scenes = plan.get('scenes')
            ok = isinstance(scenes, list) and len(scenes) >= 2
            durations_ok = ok and all(isinstance(s.get('duration_seconds'), (int, float)) and s['duration_seconds'] > 0
                                      and isinstance(s.get('text'), str) and s['text'].strip() for s in scenes)
            total = sum(s.get('duration_seconds', 0) for s in scenes) if ok else 0
            declared = plan.get('duration_seconds')
            consistent = (not isinstance(declared, (int, float))) or abs(total - declared) <= max(2.0, declared * 0.25)
            checks.append({'check': 'deep:video:plan_scenes', 'ok': bool(ok and durations_ok and consistent),
                           'detail': {'scenes': len(scenes or []), 'total': total, 'declared': declared}})
        except ValueError as error:
            checks.append({'check': 'deep:video:plan_scenes', 'ok': False, 'detail': str(error)[:200]})
    else:
        checks.append({'check': 'deep:video:plan_scenes', 'ok': False, 'detail': 'video-plan.json missing'})
    checks.append({'check': 'deep:video:narration', 'ok': 'script.md' in fm and len(fm.get('script.md', '').strip()) > 20})
    return checks


# ---------------- app / program ----------------

def deep_program(files, entry_candidates=('main.py', 'app.py')):
    import sys
    fm = _files_map(files)
    checks = []
    entry = next((p for p in entry_candidates if p in fm), None)
    checks.append({'check': 'deep:program:entry_point', 'ok': entry is not None,
                   'detail': 'entry: %s' % entry})
    stdlib = getattr(sys, 'stdlib_module_names', frozenset())
    project_roots = {p[:-3].replace('/', '.').split('.')[0] for p in fm if p.endswith('.py')}
    broken = []
    for path, content in fm.items():
        if not path.endswith('.py'):
            continue
        try:
            tree = ast.parse(content)
        except SyntaxError as error:
            broken.append('%s: syntax %s' % (path, error.msg))
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [(a.name, 0) for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [(node.module or '', node.level)]
            else:
                continue
            for name, level in names:
                if level > 0:
                    # relative import: its top package must exist in the project
                    continue
                root = name.split('.')[0]
                if not root:
                    continue
                if root in stdlib or root in project_roots:
                    continue
                broken.append('%s: unresolved import %r (not stdlib, not in project)' % (path, name))
    checks.append({'check': 'deep:program:imports_resolve', 'ok': not broken, 'detail': broken[:10]})
    return checks


def deep_app(files):
    return deep_program(files, entry_candidates=('app.py', 'main.py'))


DEEP_CHECKS = {
    'site': deep_site, 'game': deep_game, 'telegram_bot': deep_telegram,
    'roblox': deep_roblox, 'video': deep_video, 'app': deep_app, 'program': deep_program,
}
