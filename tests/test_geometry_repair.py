"""GEOMETRY-REPAIR-01/02: the active-source geometry repair tests, run through the child protocol.

The tests live next to their modules (versions/v<VERSION>/source/core/slicing/
test_geometry_normalization.py, GEOMETRY-REPAIR-01: the eight mesh/section rules, and
test_geometry_robustness.py, GEOMETRY-REPAIR-02: arrangement fixtures, section pipeline,
mesh gates, shared preprocessing API, knowledge store, preservation of the GR-01 rules).
Other pipeline tests may already have imported ``core`` from an older version folder in
this interpreter (``sys.modules`` is shared), so the tests run in a fresh ``-E -B`` child
interpreter (tests/child_protocol.py) with the ACTIVE version's source first on
``sys.path``. Discovery sees only the wrapper below. In the child the mirror classes inherit
the source test classes, so every source test reports its own ID
(``test_geometry_repair.<Class>.<method>``), and the parent checks the IDs against the
frozen registry, one ``success`` each, no skips, first-party origin and the sanitised
profile. The child fails closed if a source module gains or loses a TestCase class, or
defines module fixtures that mirroring would not run."""
import sys
import unittest
from pathlib import Path

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
# source test module → its TestCase classes, mirrored below under the same names
SOURCE_CASES = {
    'core.slicing.test_geometry_normalization': ('MeshRuleCaseTests', 'SectionRuleCaseTests'),
    'core.slicing.test_geometry_robustness': ('ArrangementFixtureTests', 'SectionPipelineTests',
                                              'MeshGateTests', 'SharedPreprocessTests',
                                              'KnowledgeStoreTests', 'PreservationTests'),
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


class MeshRuleCaseTests(_BASES['MeshRuleCaseTests']):
    """Mirror of core.slicing.test_geometry_normalization.MeshRuleCaseTests (child only)."""


class SectionRuleCaseTests(_BASES['SectionRuleCaseTests']):
    """Mirror of core.slicing.test_geometry_normalization.SectionRuleCaseTests (child only)."""


class ArrangementFixtureTests(_BASES['ArrangementFixtureTests']):
    """Mirror of core.slicing.test_geometry_robustness.ArrangementFixtureTests (child only)."""


class SectionPipelineTests(_BASES['SectionPipelineTests']):
    """Mirror of core.slicing.test_geometry_robustness.SectionPipelineTests (child only)."""


class MeshGateTests(_BASES['MeshGateTests']):
    """Mirror of core.slicing.test_geometry_robustness.MeshGateTests (child only)."""


class SharedPreprocessTests(_BASES['SharedPreprocessTests']):
    """Mirror of core.slicing.test_geometry_robustness.SharedPreprocessTests (child only)."""


class KnowledgeStoreTests(_BASES['KnowledgeStoreTests']):
    """Mirror of core.slicing.test_geometry_robustness.KnowledgeStoreTests (child only)."""


class PreservationTests(_BASES['PreservationTests']):
    """Mirror of core.slicing.test_geometry_robustness.PreservationTests (child only)."""


class ActiveGeometryRepairTests(unittest.TestCase):
    """Run the geometry repair suites in a fresh interpreter on the active source."""

    def test_active_geometry_repair(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveGeometryRepairTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveGeometryRepairTests, CHILD_CASES)
