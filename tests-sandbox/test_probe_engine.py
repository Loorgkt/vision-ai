import importlib.util
import os
from pathlib import Path
import shutil
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'sandbox'))
import probe_engine as engine

class ContractTests(unittest.TestCase):
    def test_interface_requires_concrete_implementation(self):
        with self.assertRaises(TypeError): engine.ProbeBackend()
    def test_fixed_allowlist_no_arbitrary_execution_api(self):
        self.assertEqual(set(engine.PROBES),{'filesystem_secret','network','disk','cpu_pids','process_limit','memory','timeout'})
        self.assertFalse(hasattr(engine.DockerProbeBackend,'execute_project'))
        adapter=object.__new__(engine.DockerProbeBackend)
        with self.assertRaises(ValueError): adapter._run('user-provided-command','/tmp/x')
    def test_missing_runtime_fails_closed(self):
        if shutil.which('docker'): self.skipTest('Docker exists')
        with self.assertRaises(RuntimeError): engine.DockerProbeBackend()

class DockerIntegrationTests(unittest.TestCase):
    def test_trusted_isolation_probes(self):
        if not shutil.which('docker'):
            if os.environ.get('VISION_REQUIRE_DOCKER_TESTS')=='1': self.fail('Docker required but unavailable')
            self.skipTest('Docker not installed; isolation NOT verified')
        results=engine.DockerProbeBackend().run_probes()
        for result in results:
            print(f'PROBE {result.name}: {"PASS" if result.passed else "FAIL"} {result.detail[:300]}',flush=True)
        self.assertTrue(all(r.passed for r in results),'Some isolation probes failed')

if __name__=='__main__': unittest.main()
