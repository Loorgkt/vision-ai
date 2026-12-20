"""Requirement splitter — lets the project goal grow to 20 000 characters while
every model call stays inside a bounded context budget.

Contract:
  * NO silent truncation: parts are exact slices of the original text and
    ``''.join(parts) == goal`` always holds; the full original is preserved in
    the run result (`goal_original`).
  * Long goals are divided into LOGICAL parts (markdown headers, numbered
    sections, paragraphs; hard-split at sentences only when a single block is
    larger than the budget) and fed to the planning system part by part.
  * `digest()`/`parts_context()` build bounded model-facing views; a digest is
    an outline, never a replacement for the preserved original.

Pure stdlib; no engine imports — used by run_autonomous as a small extension."""
import re

# Characters of goal text allowed into ONE model call. The free gateway is
# fragile with large payloads and 3000-token outputs; 6000 chars keeps input
# ~2k tokens and leaves room for instructions and structured output.
MODEL_GOAL_BUDGET = 6000

_SENTENCE = re.compile(r'[.!?…]\s|\n')
_HEADER = re.compile(r'(?m)^(#{1,6}\s|[-*]\s|\d{1,3}[.)]\s|[A-ZА-ЯЁ][^\n]{0,60}:\s*$)')


def _blocks(goal):
    """Logical blocks as (start, end) offsets over the original text."""
    starts = {0, len(goal)}
    for match in re.finditer(r'\n\s*\n', goal):
        starts.add(match.end())
    for match in _HEADER.finditer(goal):
        starts.add(match.start())
    ordered = sorted(s for s in starts if s <= len(goal))
    return [(ordered[i], ordered[i + 1]) for i in range(len(ordered) - 1) if ordered[i] < ordered[i + 1]]


def _hard_split(text, budget):
    """Split an oversized block at sentence/newline boundaries."""
    pieces, start = [], 0
    while start < len(text):
        if len(text) - start <= budget:
            pieces.append(text[start:])
            break
        window = text[start:start + budget]
        cut = -1
        for match in _SENTENCE.finditer(window):
            cut = max(cut, match.end())
        if cut < budget // 3:  # no good boundary — hard cut at the budget
            cut = budget
        pieces.append(text[start:start + cut])
        start += cut
    return [p for p in pieces if p]


def split_goal(goal, budget=MODEL_GOAL_BUDGET):
    """Split `goal` into logical parts of at most `budget` characters.

    Returns {'full', 'parts': [{'index', 'title', 'start', 'end', 'text'}],
             'split': bool, 'budget': int} — parts are exact slices."""
    if not isinstance(goal, str):
        raise ValueError('goal must be a string')
    goal_len = len(goal)
    if goal_len <= budget:
        return {'full': goal, 'split': False, 'budget': budget,
                'parts': [{'index': 0, 'title': _title(goal), 'start': 0,
                           'end': goal_len, 'text': goal}]}
    pieces = []
    for start, end in _blocks(goal):
        block = goal[start:end]
        if len(block) <= budget:
            pieces.append((start, end))
        else:
            offset = start
            for piece in _hard_split(block, budget):
                pieces.append((offset, offset + len(piece)))
                offset += len(piece)
    # greedy-pack adjacent small blocks up to the budget
    packed, cur = [], [pieces[0]]
    for span in pieces[1:]:
        if (span[1] - cur[0][0]) <= budget:
            cur.append(span)
        else:
            packed.append(cur)
            cur = [span]
    packed.append(cur)
    parts = []
    for i, group in enumerate(packed):
        start, end = group[0][0], group[-1][1]
        text = goal[start:end]
        parts.append({'index': i, 'title': _title(text), 'start': start,
                      'end': end, 'text': text})
    assert ''.join(p['text'] for p in parts) == goal, 'splitter must not lose text'
    return {'full': goal, 'split': True, 'budget': budget, 'parts': parts}


def _title(text, limit=80):
    for line in text.splitlines():
        line = line.strip().lstrip('#*-').strip()
        if line:
            return (line[:limit] + '…') if len(line) > limit else line
    return '(без заголовка)'


def digest(split, budget=MODEL_GOAL_BUDGET):
    """Bounded outline of the WHOLE goal for calls that need the big picture:
    every part title plus the first lines of each part. Never the only copy."""
    if not split['split']:
        return split['full'][:budget]
    lines = ['Исходное ТЗ (%d символов) разделено на %d частей. Заголовки частей:'
             % (len(split['full']), len(split['parts']))]
    for part in split['parts']:
        first = part['text'].strip().splitlines()[:2]
        lines.append('%d) %s — %s' % (part['index'] + 1, part['title'],
                                      ' '.join(l.strip() for l in first)[:200]))
    out = '\n'.join(lines)
    return out[:budget]


def parts_context(split, index, budget=MODEL_GOAL_BUDGET):
    """Model-facing context for processing part `index`: the part itself in
    full plus the manifest of sibling parts (so nothing is contradicted)."""
    part = split['parts'][index]
    header = ('Требования — часть %d из %d: %s\n(Всего частей: %d; остальные '
              'части обрабатываются отдельно. Реализуй требования ЭТОЙ части, '
              'не дублируя и не противореча другим.)\n\n'
              % (index + 1, len(split['parts']), part['title'], len(split['parts'])))
    body = part['text']
    if len(header) + len(body) <= budget:
        return header + body
    return header + body[:budget - len(header)]  # only if a part exceeded budget


def merge_requirements(per_part):
    """Merge per-part requirement dicts without losing entries (dedupe exact)."""
    merged = {}
    for key in ('functional', 'constraints', 'acceptance', 'risks',
                'entities', 'non_functional', 'assumptions'):
        seen, out = set(), []
        for req in per_part:
            for item in (req.get(key) or []):
                text = str(item).strip()
                if text and text.lower() not in seen:
                    seen.add(text.lower())
                    out.append(text)
        if out:
            merged[key] = out
    merged.setdefault('functional', [])
    return merged


def merge_states(states):
    """Merge PlanExecutor states from sequential parts: task ids namespaced per
    part (p1_t1, p2_t1…) so boards never collide; files carried forward."""
    merged = {'board': {'goal': '', 'tasks': []}, 'verify': {}, 'files': [],
              'status_counts': {}, 'events': [], 'all_done': True, 'blocked': None,
              'final_tests': None}
    multi = len(states) > 1
    for i, state in enumerate(states):
        prefix = 'p%d_' % (i + 1) if multi else ''
        for task in (state.get('board') or {}).get('tasks') or []:
            item = dict(task)
            item['id'] = prefix + str(item.get('id'))
            item['deps'] = [prefix + str(d) for d in (item.get('deps') or [])]
            merged['board']['tasks'].append(item)
        for tid, outs in (state.get('verify') or {}).items():
            merged['verify'][prefix + str(tid)] = outs
        for key, value in (state.get('status_counts') or {}).items():
            merged['status_counts'][key] = merged['status_counts'].get(key, 0) + value
        for event in state.get('events') or []:
            item = dict(event)
            if item.get('task'):
                item['task'] = prefix + str(item['task'])
            merged['events'].append(item)
        merged['all_done'] = merged['all_done'] and bool(state.get('all_done'))
        if state.get('files'):
            merged['files'] = state['files']
        merged['blocked'] = state.get('blocked') or merged['blocked']
        merged['final_tests'] = state.get('final_tests') or merged['final_tests']
    return merged
