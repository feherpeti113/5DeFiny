"""GEOMETRY-CLOSEOUT-01: the active-source closeout tests, run through the child protocol.

The tests live in the active source (versions/v<VERSION>/source/core/slicing/
test_geometry_closeout.py: model files under stl/, atomic knowledge writes, store merge,
failure stages, collection of refused models and perimeter records, option propagation, the
fail-closed branches of the perimeter normalization).
Other pipeline tests may already have imported ``core`` from an older version folder in
this interpreter (``sys.modules`` is shared), so the tests run in a fresh ``-E -B`` child
interpreter (tests/child_protocol.py) with the ACTIVE version's source first on
``sys.path``. Discovery sees only the wrapper below. In the child the mirror classes inherit
the source test classes, so every source test reports its own ID
(``test_geometry_closeout.<Class>.<method>``), and the parent checks the IDs against
the frozen registry. The child fails closed if the source module gains or loses a TestCase
class, or defines module fixtures that mirroring would not run."""
import sys
import unittest
from pathlib import Path

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
# source test module → its TestCase classes, mirrored below under the same names
SOURCE_CASES = {
    'core.slicing.test_geometry_closeout': (
        'ModelFileTests', 'KnowledgeStoreTests', 'StageTests', 'CollectionTests',
        'ErrorCategoryTests', 'PerimeterFailClosedTests'),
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


class ModelFileTests(_BASES['ModelFileTests']):
    """Mirror of core.slicing.test_geometry_closeout.ModelFileTests (child only)."""


class KnowledgeStoreTests(_BASES['KnowledgeStoreTests']):
    """Mirror of core.slicing.test_geometry_closeout.KnowledgeStoreTests (child only)."""


class StageTests(_BASES['StageTests']):
    """Mirror of core.slicing.test_geometry_closeout.StageTests (child only)."""


class CollectionTests(_BASES['CollectionTests']):
    """Mirror of core.slicing.test_geometry_closeout.CollectionTests (child only)."""


class ErrorCategoryTests(_BASES['ErrorCategoryTests']):
    """Mirror of core.slicing.test_geometry_closeout.ErrorCategoryTests (child only)."""


class PerimeterFailClosedTests(_BASES['PerimeterFailClosedTests']):
    """Mirror of core.slicing.test_geometry_closeout.PerimeterFailClosedTests (child only)."""


class ActiveGeometryCloseoutTests(unittest.TestCase):
    """Run the closeout suite in a fresh interpreter on the active source."""

    def test_active_geometry_closeout(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveGeometryCloseoutTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveGeometryCloseoutTests, CHILD_CASES)
