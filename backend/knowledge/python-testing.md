# Python testing and hermeticity

## Hermetic tests (required for generated code)
All file state through tempfile (TemporaryDirectory / NamedTemporaryFile).
All sockets bind to port 0 (never a fixed port) and close in finally/tearDown.
Tests must pass repeatedly and in any order; no network beyond loopback.

## Unittest patterns
class T(unittest.TestCase): def test_x(self): self.assertEqual(a, b)
self.assertRaises(ValueError): bad(); with self.subTest(): ... for parametrized cases.
Import the module under test directly (import app) — the discover root is on sys.path.

## Common failures
Address already in use -> fixed port collision; use port 0.
ModuleNotFoundError -> missing __init__.py in packages or wrong cwd.
ResourceWarning: unclosed socket -> close servers/clients in tearDown.
