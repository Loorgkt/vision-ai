"""R9: AI-system creators — real proxy protocol check, RAG and agent-loop fixtures.

The ai_app fixture is a working stdlib chat proxy; CreatorStudio must verify it
end to end against MockLLM (request forwarded with Bearer key, answer streamed
back). RAG and agent_system fixtures run their real pipelines in unittest.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


creators = load('creators_r9', 'backend/creators.py')

sys.path.insert(0, str(ROOT / 'tests-backend'))
tc = load('tc_r9', 'tests-backend/test_creators.py')

AI_APP = '''import argparse, json, os, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8080)
    args = p.parse_args()
    base = os.environ["AI_BASE_URL"].rstrip("/")
    key = os.environ.get("AI_API_KEY", "")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            req = urllib.request.Request(base + "/chat/completions", data=raw,
                headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    body = resp.read(200000)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except Exception as error:
                body = json.dumps({"error": str(error)}).encode()
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.serve_forever()

if __name__ == "__main__":
    main()
'''

AI_APP_TEST = '''import json, os, socket, threading, unittest, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import app

class MockUpstream(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        body = json.dumps({"choices": [{"message": {"content": "mock-answer"}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

class T(unittest.TestCase):
    def test_proxy_roundtrip(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            up_port = probe.getsockname()[1]
        up = ThreadingHTTPServer(("127.0.0.1", up_port), MockUpstream)
        threading.Thread(target=up.serve_forever, daemon=True).start()
        os.environ["AI_BASE_URL"] = "http://127.0.0.1:%d" % up_port
        os.environ["AI_API_KEY"] = "test-key"
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        import subprocess, sys
        proc = subprocess.Popen([sys.executable, "app.py", "--port", str(port)])
        try:
            import time
            for _ in range(50):
                time.sleep(0.1)
                try:
                    req = urllib.request.Request("http://127.0.0.1:%d/chat" % port,
                        data=json.dumps({"messages": [{"role": "user", "content": "hi"}]}).encode(),
                        headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        text = resp.read().decode()
                    self.assertIn("mock-answer", text)
                    break
                except OSError:
                    continue
            else:
                self.fail("service did not answer")
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            up.shutdown()
'''

RAG = '''import re

def tokenize(text):
    return [t for t in re.findall(r"[a-zA-Zа-яА-ЯёЁ0-9]+", text.lower()) if len(t) > 2]

def build_index(docs):
    index = {}
    for name, text in docs.items():
        tokens = tokenize(text)
        for token in tokens:
            index.setdefault(token, {}).setname = None
    return index
'''

# The RAG fixture must actually work; write it properly below.
RAG_INDEXER = '''import re, json
from pathlib import Path

def tokenize(text):
    return [t for t in re.findall(r"[a-zA-Zа-яА-ЯёЁ0-9]+", text.lower()) if len(t) > 2]

def build_index(docs):
    index = {}
    for name, text in docs.items():
        for token in set(tokenize(text)):
            index.setdefault(token, {})[name] = index.setdefault(token, {}).get(name, 0) + 1
    return index

def save_index(index, path):
    Path(path).write_text(json.dumps(index, ensure_ascii=False))

def load_index(path):
    return json.loads(Path(path).read_text())
'''

RAG_RETRIEVER = '''from indexer import tokenize

def retrieve(index, query, docs, k=2):
    scores = {}
    for token in tokenize(query):
        for name, count in index.get(token, {}).items():
            scores[name] = scores.get(name, 0) + count
    ranked = sorted(scores, key=lambda n: -scores[n])[:k]
    return [(name, docs[name]) for name in ranked]
'''

RAG_COMPOSER = '''def compose_prompt(question, chunks):
    quoted = "\\n\\n".join("[%s]\\n%s" % (name, text) for name, text in chunks)
    return ("Answer ONLY from the sources.\\n\\nSources:\\n%s\\n\\nQuestion: %s" % (quoted, question))
'''

RAG_TEST = '''import unittest, tempfile, os
from pathlib import Path
import indexer, retriever, composer

DOCS = {
    "planets.md": "Mars is the fourth planet from the Sun. It is red because of iron oxide.",
    "oceans.md": "The Pacific Ocean is the largest ocean on Earth. It is very deep.",
    "birds.md": "The eagle is a large bird of prey. Eagles build big nests.",
}

class T(unittest.TestCase):
    def setUp(self):
        self.index = indexer.build_index(DOCS)
    def test_retrieval_finds_mars(self):
        chunks = retriever.retrieve(self.index, "which planet is red", DOCS)
        self.assertEqual(chunks[0][0], "planets.md")
    def test_prompt_quotes_sources(self):
        chunks = retriever.retrieve(self.index, "largest ocean", DOCS)
        prompt = composer.compose_prompt("largest ocean", chunks)
        self.assertIn("Pacific Ocean is the largest", prompt)
        self.assertIn("Question: largest ocean", prompt)
    def test_index_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "index.json")
            indexer.save_index(self.index, path)
            self.assertEqual(indexer.load_index(path), self.index)
'''

AGENT_TOOLS = '''import ast, re

def calculator(expression):
    node = ast.parse(expression, mode="eval")
    for n in ast.walk(node):
        if not isinstance(n, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
                              ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.USub, ast.UAdd)):
            raise ValueError("unsupported expression")
    return eval(compile(node, "<calc>", "eval"), {"__builtins__": {}}, {})

def doc_search(docs, query):
    words = [w for w in re.findall(r"\\w+", query.lower()) if len(w) > 2]
    best, best_score = None, 0
    for name, text in docs.items():
        score = sum(text.lower().count(w) for w in words)
        if score > best_score:
            best, best_score = name, score
    return best
'''

AGENT_LOOP = '''from tools import calculator, doc_search

MAX_STEPS = 8

def run_agent(model, question, docs):
    observations = []
    for step in range(MAX_STEPS):
        reply = model(question, observations)
        if reply.get("final"):
            return {"answer": reply["final"], "steps": step + 1, "observations": observations}
        tool = reply.get("tool")
        args = reply.get("args", {})
        if tool == "calculator":
            result = calculator(args.get("expression", ""))
        elif tool == "doc_search":
            result = doc_search(docs, args.get("query", ""))
        else:
            result = "unknown tool"
        observations.append({"tool": tool, "result": result})
    return {"answer": "step limit reached", "steps": MAX_STEPS, "observations": observations}
'''

AGENT_TEST = '''import unittest
from agent import run_agent, MAX_STEPS

DOCS = {"a.md": "the capital of France is Paris", "b.md": "water boils at 100 degrees"}

class T(unittest.TestCase):
    def test_tool_call_and_final(self):
        script = [
            {"tool": "doc_search", "args": {"query": "capital of france"}},
            {"final": "The capital is Paris (from a.md)."},
        ]
        def model(question, observations):
            return script[len(observations)]
        out = run_agent(model, "capital of france?", DOCS)
        self.assertIn("Paris", out["answer"])
        self.assertEqual(out["observations"][0]["tool"], "doc_search")
        self.assertEqual(out["observations"][0]["result"], "a.md")

    def test_step_bound_terminates(self):
        def model(question, observations):
            return {"tool": "calculator", "args": {"expression": "1+1"}}
        out = run_agent(model, "loop", DOCS)
        self.assertEqual(out["steps"], MAX_STEPS)
        self.assertEqual(out["answer"], "step limit reached")
'''

PLAN = {'summary': 'build it', 'steps': ['one', 'two']}


def build_with(kind, files, goal):
    gw = tc.Fake({'architect': [PLAN], 'developer': [tc.files_resp(*files.items())]})
    studio = creators.CreatorStudio(kind, gw, Path('/tmp/r9_%s' % kind) / 'w')
    return studio.build(goal)


def test_ai_app_passes_real_proxy_protocol(tmp_path):
    files = {'app.py': AI_APP, 'test_app.py': AI_APP_TEST}
    gw = tc.Fake({'architect': [PLAN], 'developer': [tc.files_resp(*files.items())]})
    studio = creators.CreatorStudio('ai_app', gw, tmp_path / 'w')
    state = studio.build('chat proxy service')
    ok = {c['check']: c for c in state['checks']}
    assert ok['unittest']['ok'], ok['unittest']
    assert ok['ai_proxy_protocol']['ok'], ok['ai_proxy_protocol']
    assert ok['ai_proxy_protocol']['detail']['bearer_sent'] is True
    assert ok['ai_proxy_protocol']['detail']['answer_seen'] is True


def test_rag_pipeline_tests_pass(tmp_path):
    files = {'indexer.py': RAG_INDEXER, 'retriever.py': RAG_RETRIEVER,
             'composer.py': RAG_COMPOSER, 'test_rag.py': RAG_TEST}
    gw = tc.Fake({'architect': [PLAN], 'developer': [tc.files_resp(*files.items())]})
    studio = creators.CreatorStudio('rag', gw, tmp_path / 'w')
    state = studio.build('rag over project docs')
    ok = {c['check']: c for c in state['checks']}
    assert ok['unittest']['ok'], ok['unittest']


def test_agent_system_tests_pass(tmp_path):
    files = {'tools.py': AGENT_TOOLS, 'agent.py': AGENT_LOOP, 'test_agent.py': AGENT_TEST}
    gw = tc.Fake({'architect': [PLAN], 'developer': [tc.files_resp(*files.items())]})
    studio = creators.CreatorStudio('agent_system', gw, tmp_path / 'w')
    state = studio.build('tool-calling agent')
    ok = {c['check']: c for c in state['checks']}
    assert ok['unittest']['ok'], ok['unittest']


def test_extra_env_is_explicit_and_safe():
    from restricted_executor import RestrictedExecutor
    import tempfile
    ex = RestrictedExecutor(tempfile.mkdtemp(), extra_env={'AI_BASE_URL': 'http://127.0.0.1:1'})
    assert ex._clean_env()['AI_BASE_URL'] == 'http://127.0.0.1:1'
    with pytest.raises(ValueError):
        RestrictedExecutor(tempfile.mkdtemp(), extra_env={'VISION_SECRET': 'x'})
    with pytest.raises(ValueError):
        RestrictedExecutor(tempfile.mkdtemp(), extra_env={'lower': 'x'})
    with pytest.raises(ValueError):
        RestrictedExecutor(tempfile.mkdtemp(), extra_env={'OK': 'x' * 600})


def _mod(name, value):
    return ('V = %d\n\ndef main():\n    return V\n\n\nif __name__ == "__main__":\n    print(main())\n' % value)


def _tmod(name, value):
    return ('import unittest\nimport %s\n\nclass T(unittest.TestCase):\n'
            '    def test_%s(self):\n        self.assertEqual(%s.V, %d)\n'
            % (name, name, name, value))


def test_batched_generation_survives_token_budget(tmp_path):
    """Big projects are generated in batches of <=2 files per call (R1 machinery)
    — a single oversized response can never truncate the project."""
    plan = {'summary': 'split', 'steps': ['one', 'two'],
            'files': ['main.py', 'util.py', 'test_main.py', 'test_util.py']}
    gw = tc.Fake({'architect': [plan],
                  'developer': [tc.files_resp(('main.py', _mod('main', 1)),
                                              ('util.py', _mod('util', 2))),
                                tc.files_resp(('test_main.py', _tmod('main', 1)),
                                              ('test_util.py', _tmod('util', 2)))]})
    studio = creators.CreatorStudio('program', gw, tmp_path / 'w')
    state = studio.build('two small modules with tests')
    paths = sorted(f['path'] for f in state['files'])
    assert paths == ['main.py', 'test_main.py', 'test_util.py', 'util.py']
    ok = {c['check']: c for c in state['checks']}
    assert ok['unittest']['ok'], ok['unittest']


def test_batch_rejects_wrong_paths(tmp_path):
    plan = {'summary': 'split', 'steps': ['one'],
            'files': ['main.py', 'util.py', 'test_main.py']}
    gw = tc.Fake({'architect': [plan],
                  'developer': [tc.files_resp(('wrong.py', 'nope')),  # rejected: not the batch
                                tc.files_resp(('main.py', _mod('main', 1)), ('util.py', _mod('util', 2))),
                                tc.files_resp(('test_main.py', _tmod('main', 1)))]})
    studio = creators.CreatorStudio('program', gw, tmp_path / 'w')
    state = studio.build('module with tests')
    paths = sorted(f['path'] for f in state['files'])
    assert paths == ['main.py', 'test_main.py', 'util.py']


def test_batched_project_still_enforces_kind_rules(tmp_path):
    plan = {'summary': 'no tests', 'steps': ['one'], 'files': ['main.py']}
    gw = tc.Fake({'architect': [plan], 'developer': [tc.files_resp(('main.py', _mod('main', 1)))]})
    studio = creators.CreatorStudio('program', gw, tmp_path / 'w')
    try:
        studio.build('program without tests')
    except Exception:
        pass  # kind rule (test_*.py required) must reject the batched result
    else:
        raise AssertionError('kind rules must apply to batched generation too')


def test_batch_tolerates_flat_map_reply(tmp_path):
    """The model sometimes replies {"path": "content"} instead of {"files": [...]}
    — batches must accept both shapes."""
    plan = {'summary': 'split', 'steps': ['one'], 'files': ['main.py', 'test_main.py']}
    flat = {'main.py': _mod('main', 1), 'test_main.py': _tmod('main', 1)}
    gw = tc.Fake({'architect': [plan], 'developer': [flat]})
    studio = creators.CreatorStudio('program', gw, tmp_path / 'w')
    state = studio.build('module with tests')
    paths = sorted(f['path'] for f in state['files'])
    assert paths == ['main.py', 'test_main.py']


def test_extract_files_pairs_salvages_broken_envelope():
    broken = ('garbage before {"files": [{"path": "app.py", "content": "print(1)\\n"}, '
              '{"path": "test_app.py", "content": "def test_x():\\n    assert True\\n"}]} trailing junk {')
    data = creators.aw.extract_files_pairs(broken)
    assert data and [f['path'] for f in data['files']] == ['app.py', 'test_app.py']
    assert data['files'][0]['content'] == 'print(1)\n'


def test_extract_files_pairs_skips_truncated_string():
    broken = '{"files": [{"path": "app.py", "content": "cut off mid string without end'
    assert creators.aw.extract_files_pairs(broken) is None
