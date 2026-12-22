"""Real Project Validation — the launch gate must really launch the app:
every entry point runs, every module imports, CLI usage is not a false fail."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'sandbox'))


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


quality = load('quality_rpv', 'backend/quality.py')
from restricted_executor import RestrictedExecutor  # noqa: E402


def executor_factory(project_dir):
    return RestrictedExecutor(project_dir, cpu_seconds=15, wall_seconds=30,
                              memory_mb=192, network='none')


def check(files):
    return quality.launch_check(files, executor_factory)


CLI_APP = '''import argparse, sys
p = argparse.ArgumentParser(prog='fetch')
p.add_argument('command', help='one command')
args = p.parse_args()
print('ran', args.command)
'''

CRASH_APP = '''def main():
    raise ValueError('boom at startup')

if __name__ == '__main__':
    main()
'''

BROKEN_HELPER = '''import nonexistent_package_xyz

def help_me():
    return 1
'''

GOOD_APP = '''import helper_mod

if __name__ == '__main__':
    print('app ok', helper_mod.help_me())
'''

GOOD_HELPER = '''def help_me():
    return 42
'''


def test_cli_usage_entry_is_launched_not_failed():
    """R4 case: an argparse CLI exits 2 with a usage line and no traceback —
    that IS a successful launch, not a failed one."""
    result = check([{'path': 'fetch.py', 'content': CLI_APP}])
    assert result['status'] == 'passed', result['detail']
    assert any(p['mode'] == 'run' for p in result['probes'])


def test_crashed_entry_fails_launch():
    result = check([{'path': 'crash.py', 'content': CRASH_APP}])
    assert result['status'] == 'failed'
    assert 'Traceback' in result['detail'] or 'crash' in str(result['probes'])


def test_broken_module_import_fails_launch():
    """R1 case: the entry itself starts fine, but another project module has a
    broken import — the import smoke must catch it."""
    result = check([
        {'path': 'app.py', 'content': GOOD_APP},
        {'path': 'helper_mod.py', 'content': BROKEN_HELPER},
    ])
    assert result['status'] == 'failed', result['detail']
    smoke = [p for p in result['probes'] if p['mode'] == 'import-all']
    assert smoke and not smoke[0]['ok']


def test_multi_entry_all_probed():
    second = '''if __name__ == '__main__':
    print('second entry')
'''
    result = check([
        {'path': 'app.py', 'content': GOOD_APP},
        {'path': 'helper_mod.py', 'content': GOOD_HELPER},
        {'path': 'tool.py', 'content': second},
    ])
    runs = [p for p in result['probes'] if p['mode'] == 'run']
    assert len(runs) == 2, result['probes']
    targets = {p['target'] for p in runs}
    assert targets == {'app.py', 'tool.py'}
    assert result['status'] == 'passed', result['detail']


def test_test_files_excluded_from_smoke():
    broken_test = 'import also_missing_xyz\n'
    result = check([
        {'path': 'app.py', 'content': GOOD_APP},
        {'path': 'helper_mod.py', 'content': GOOD_HELPER},
        {'path': 'tests/test_bad.py', 'content': broken_test},
    ])
    assert result['status'] == 'passed', result['detail']
    smoke = [p for p in result['probes'] if p['mode'] == 'import-all']
    assert smoke and smoke[0]['ok']
    assert 'also_missing_xyz' not in smoke[0]['target']
