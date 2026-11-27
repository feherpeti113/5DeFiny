"""PATH-BRIDGE-01B: runs the active-source deposition tests in the pipeline suite.

The tests live next to their modules (versions/v<VERSION>/source/core/slicing). Other
pipeline tests may already have imported ``core`` from an older version folder in this
interpreter (``sys.modules`` is shared), so the deposition tests run in a clean child
interpreter with the ACTIVE version's source first on ``sys.path``. This keeps the result
independent of test order; one test case per module reports the child's full output."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
MODULES = ('test_deposition_process', 'test_deposition_geometry', 'test_deposition_path')

_CHILD = (
    'import sys, unittest\n'
    'sys.path.insert(0, sys.argv[1])\n'
    'import core\n'
    'assert core.__file__.startswith(sys.argv[1]), core.__file__\n'
    'suite = unittest.defaultTestLoader.loadTestsFromName("core.slicing." + sys.argv[2])\n'
    'result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(suite)\n'
    'print("CHILD_RUN", result.testsRun)\n'
    'sys.exit(0 if result.wasSuccessful() and result.testsRun > 0 else 1)\n')


class ActiveSourceDepositionTests(unittest.TestCase):
    def _run(self, module):
        env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
        proc = subprocess.run([sys.executable, '-c', _CHILD, str(SOURCE), module],
                              cwd=str(SOURCE), env=env, capture_output=True, text=True,
                              timeout=900)
        output = proc.stdout + proc.stderr
        # indented, so the child's "Ran"/"OK"/"FAILED" lines are never read as the suite's own
        indented = ''.join('    | ' + ln for ln in output.splitlines(True))
        sys.stdout.write(f'\n    --- {module} (v{VERSION}, child interpreter) ---\n{indented}\n')
        self.assertEqual(proc.returncode, 0, output[-4000:])


for _name in MODULES:
    setattr(ActiveSourceDepositionTests, f'test_{_name}',
            lambda self, _m=_name: self._run(_m))
