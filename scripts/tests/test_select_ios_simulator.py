import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('selector', Path(__file__).resolve().parents[1] / 'select_ios_simulator.py')
selector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(selector)

class SelectorTests(unittest.TestCase):
    def test_does_not_choose_newer_runtime(self):
        data = {'devices': {
            'com.apple.CoreSimulator.SimRuntime.iOS-27-2': [{'name': 'iPhone 17', 'udid': 'A' * 36, 'isAvailable': True}],
            'com.apple.CoreSimulator.SimRuntime.iOS-27-1': [{'name': 'iPhone 17', 'udid': 'B' * 36, 'isAvailable': True}],
        }}
        self.assertEqual(selector.select(data, '27.1'), 'B' * 36)
    def test_rejects_unavailable_and_newer(self):
        data = {'devices': {'com.apple.CoreSimulator.SimRuntime.iOS-27-2': [{'name': 'iPhone 17', 'udid': 'A' * 36, 'isAvailable': True}]}}
        with self.assertRaises(ValueError):
            selector.select(data, '27.1')
    def test_ignores_watch(self):
        data = {'devices': {'com.apple.CoreSimulator.SimRuntime.watchOS-27-0': [{'name': 'iPhone 17', 'udid': 'A' * 36, 'isAvailable': True}]}}
        with self.assertRaises(ValueError):
            selector.select(data, '27.1')

if __name__ == '__main__':
    unittest.main()
