"""Knowledge Engine (six-engine program, module 4): offline documentation
corpus with retrieval, exposed as the `knowledge_search` registry tool and as
auto-attached context for planning/generation prompts.

Corpus packages live in backend/knowledge/*.md (free, self-written cheat
sheets — no copied commercial manuals). Retrieval is a section-level tf index
(same pattern as the R9 rag template) — deterministic, offline, bounded output.
"""
from __future__ import annotations

import re
import sys
import threading
from pathlib import Path

CORPUS_DIR = Path(__file__).resolve().parent / 'knowledge'
MAX_HITS = 5
SNIPPET = 600

_LOCK = threading.Lock()
_CACHE = None


def _tokenize(text):
    compounds = [t for t in re.findall(r'[a-zA-Zа-яА-ЯёЁ0-9_.-]+', text.lower()) if len(t) > 1]
    subtokens = []
    for t in compounds:
        subtokens.extend(s for s in re.split(r'[._-]', t) if len(s) > 1)
    return compounds + subtokens


def _sections():
    """Split each corpus file into (package, title, body) sections."""
    global _CACHE
    with _LOCK:
        if _CACHE is not None:
            return _CACHE
        sections = []
        for path in sorted(CORPUS_DIR.glob('*.md')):
            package = path.stem
            text = path.read_text()
            title = next((l.lstrip('# ').strip() for l in text.splitlines() if l.startswith('# ')), package)
            current_title, current = title, []
            for line in text.splitlines():
                if line.startswith('## '):
                    if current:
                        sections.append((package, current_title, '\n'.join(current).strip()))
                    current_title, current = line[3:].strip(), []
                else:
                    current.append(line)
            if current:
                sections.append((package, current_title, '\n'.join(current).strip()))
        _CACHE = sections
        return sections


def search(query, k=MAX_HITS):
    """Rank sections by term frequency overlap; returns verbatim snippets."""
    if not isinstance(query, str) or not query.strip():
        return []
    terms = set(_tokenize(query))
    if not terms:
        return []
    scored = []
    for package, title, body in _sections():
        tokens = _tokenize(title + '\n' + body)
        if not tokens:
            continue
        hits = sum(1 for t in terms if t in set(tokens))
        title_hits = sum(1 for t in terms if t in set(_tokenize(title)))
        score = hits + title_hits * 2
        if score:
            scored.append((score, package, title, body))
    scored.sort(key=lambda x: (-x[0], x[1], x[2]))
    out = []
    for score, package, title, body in scored[:min(k, MAX_HITS)]:
        out.append({'package': package, 'title': title, 'score': score,
                    'snippet': body[:SNIPPET]})
    return out


def knowledge_context(text, k=3):
    """Auto-attach block for architect/developer prompts."""
    hits = search(text or '', k=k)
    if not hits:
        return ''
    lines = ['Relevant reference (offline knowledge base):']
    for hit in hits:
        lines.append('[%s / %s] %s' % (hit['package'], hit['title'], hit['snippet'][:400]))
    return '\n'.join(lines)


def knowledge_search_tool(payload):
    """Registry tool wrapper — pure query string in, bounded hits out."""
    query = payload.get('query', '')
    hits = search(query)
    return {'ok': True, 'errors': [], 'hits': hits, 'count': len(hits)}
