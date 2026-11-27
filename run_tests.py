"""Run each active FiveAxis test group in an isolated Python process."""

import argparse
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
ACTIVE = f'versions/v{VERSION}/source/core'
SUITES = {
    'pipeline': ('tests', 'test*.py', ('numpy', 'trimesh')),
    'machine': (f'{ACTIVE}/machine', 'test*.py', ('numpy', 'trimesh')),
    'learning': (f'{ACTIVE}/learning', 'test*.py', ('numpy', 'trimesh')),
    'render': (f'{ACTIVE}/ui', 'test_render_geometry.py', ('numpy',)),
    # GUI-PROFILE-01 / TASK-02.4: machine-profile GUI (offscreen Qt).
    'gui': (f'{ACTIVE}/ui', 'test_[hm]*.py', ('numpy', 'PySide6')),
}


def run_python(arguments, env):
    return subprocess.run(
        [sys.executable, '-E', *arguments], cwd=ROOT, env=env, check=False,
    ).returncode


def run_suite(name, directory, pattern, dependencies, env):
    print(f'\n=== {name} ===', flush=True)
    if not any((ROOT / directory).glob(pattern)):
        return f'FAILED (no test files in {directory} matching {pattern})', 1

    missing = [module for module in dependencies if find_spec(module) is None]
    if missing:
        return f'BLOCKED (missing modules: {", ".join(missing)})', 2

    result = run_python(
        ['-m', 'unittest', 'discover', '-s', directory, '-p', pattern, '-v'], env,
    )
    if result:
        return f'FAILED (unittest exited with {result})', 1
    return 'COMPLETED (see unittest counts and skips above)', 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', action='append', choices=SUITES,
                        help='Run only this group. Repeat to select several.')
    selected = parser.parse_args().suite
    results = {}
    with tempfile.TemporaryDirectory(prefix='fiveaxis-mpl-') as cache:
        env = {
            **os.environ,
            'QT_QPA_PLATFORM': 'offscreen',
            'QT_API': 'pyside6',
            'MPLCONFIGDIR': cache,
        }
        for name, suite in SUITES.items():
            if selected is None or name in selected:
                results[name] = run_suite(name, *suite, env)

    print('\n=== Summary ===')
    for name, (message, _) in results.items():
        print(f'{name}: {message}')
    codes = {code for _, code in results.values()}
    return 1 if 1 in codes else max(codes)


if __name__ == '__main__':
    sys.exit(main())
