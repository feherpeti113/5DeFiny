"""ADAPT-01.4 rebuilt contour graph: the active-source tests, run through the child
protocol.

The tests live in the active source (versions/v<VERSION>/source/core/slicing/
test_contour_graph.py: sections closed again from the mesh only where every region is covered
0 times or once; open, overlapping, inverted and point-touching solids stay unresolved).
They run in a
fresh ``-E -B`` child interpreter (tests/child_protocol.py) with the ACTIVE version's source
first on ``sys.path``, because other pipeline tests may have imported ``core`` from an older
version folder. Discovery sees only the wrapper below; in the child the mirror classes inherit
the source test classes, so every source test reports its own ID, and the parent checks the IDs
against the frozen registry. The child fails closed if the source module gains or loses a
TestCase class, or defines module fixtures."""
import sys
import unittest
from pathlib import Path

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
# source test module → its TestCase classes, mirrored below under the same names
SOURCE_CASES = {
    'core.slicing.test_contour_graph': (
        'RebuildTests', 'RefusalTests', 'CutTests'),
}
CHILD_CASES = tuple(name for names in SOURCE_CASES.values() for name in names)

if __name__ == '__main__':               # fresh child: active source only
    import importlib
    sys.path.insert(0, str(SOURCE))
    _BASES = {}
    for _module_name, _names in SOURCE_CASES.items():
        _module = importlib.import_module(_module_name)
        _found = sorted(n for n, o in vars(_module).items()
                        if isinstance(o, type) and issubclass(o, unittest.TestCase)
                        and o.__module__ == _module.__name__)
        if _found != sorted(_names):
            raise cp.ChildProtocolError(f'{_module_name}: TestCase classes {_found} are not '
                                        f'the mirrored {sorted(_names)}')
        _fixtures = [n for n in ('setUpModule', 'tearDownModule', 'load_tests')
                     if hasattr(_module, n)]
        if _fixtures:
            raise cp.ChildProtocolError(f'{_module_name} defines {_fixtures}; mirroring would '
                                        f'not run them')
        _BASES.update((n, getattr(_module, n)) for n in _names)
else:                                    # discovery: placeholders; only the wrapper runs
    _BASES = dict.fromkeys(CHILD_CASES, unittest.TestCase)


class RebuildTests(_BASES['RebuildTests']):
    """Mirror of core.slicing.test_contour_graph.RebuildTests (child only)."""


class RefusalTests(_BASES['RefusalTests']):
    """Mirror of core.slicing.test_contour_graph.RefusalTests (child only)."""


class CutTests(_BASES['CutTests']):
    """Mirror of core.slicing.test_contour_graph.CutTests (child only)."""


class ActiveContourGraphTests(unittest.TestCase):
    """Run the contour graph suite in a fresh interpreter on the active source."""

    def test_active_contour_graph(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveContourGraphTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveContourGraphTests, CHILD_CASES)
