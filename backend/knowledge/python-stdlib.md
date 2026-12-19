# Python stdlib quick reference

## JSON
json.loads(text) -> object; json.dumps(obj, ensure_ascii=False) -> str.
json.JSONDecodeError carries .lineno/.colno of the first error.

## Files and paths
pathlib.Path: .read_text()/.write_text(), .exists(), .mkdir(parents=True, exist_ok=True).
open(path, encoding='utf-8') with the `with` statement auto-closes.

## Subprocess and processes
subprocess.run([...], capture_output=True, text=True, timeout=N) — never shell=True with input.
Use sys.executable to re-invoke the same interpreter.

## Temporaries and sockets
tempfile.TemporaryDirectory()/NamedTemporaryFile() for scratch state.
socket.bind(('127.0.0.1', 0)) picks a free port; getsockname()[1] reads it back.

## Unittest
python -m unittest discover -s . -p 'test_*.py' collects test_*.py modules.
setUp/tearDown per test; self.assertEqual(a, b); assertRaises for errors.

## AST parsing
ast.parse(text) -> tree; ast.walk(tree) visits all nodes; node.lineno is 1-based.
SyntaxError from ast.parse carries .lineno and .msg.

## Argparse
argparse.ArgumentParser(); parser.add_argument('--port', type=int, default=8080);
args = parser.parse_args() reads sys.argv.

## HTTP servers (stdlib)
http.server.BaseHTTPRequestHandler subclass with do_GET/do_POST;
ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever().
Always send Content-Length and end_headers() before wfile.write().
