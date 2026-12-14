"""PERIMETER-ROBUSTNESS-01: the active-source perimeter normalization tests, run through the
child protocol.

The tests live next to their module (versions/v<VERSION>/source/core/slicing/
test_perimeter_normalization.py: residual offset edges, invariance, topology changes,
rejections, the region certificate, preservation of MATH-10 and GEOMETRY-REPAIR /
-INTEGRATION, the planar slicer and batch workflow, records and knowledge).
Other pipeline tests may already have imported ``core`` from an older version folder in
this interpreter (``sys.modules`` is shared), so the tests run in a fresh ``-E -B`` child
interpreter (tests/child_protocol.py) with the ACTIVE version's source first on
``sys.path``. Discovery sees only the wrapper below. In the child the mirror classes inherit
the source test classes, so every source test reports its own ID
(``test_perimeter_normalization.<Class>.<method>``), and the parent checks the IDs against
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
    'core.slicing.test_perimeter_normalization': (
        'ResidualEdgeTests', 'InvarianceTests', 'TopologyChangeTests', 'RejectionTests',
        'CertificateTests', 'PreservationTests', 'SlicerTests', 'RecordTests'),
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


class ResidualEdgeTests(_BASES['ResidualEdgeTests']):
    """Mirror of core.slicing.test_perimeter_normalization.ResidualEdgeTests (child only)."""


class InvarianceTests(_BASES['InvarianceTests']):
    """Mirror of core.slicing.test_perimeter_normalization.InvarianceTests (child only)."""


class TopologyChangeTests(_BASES['TopologyChangeTests']):
    """Mirror of core.slicing.test_perimeter_normalization.TopologyChangeTests (child only)."""


class RejectionTests(_BASES['RejectionTests']):
    """Mirror of core.slicing.test_perimeter_normalization.RejectionTests (child only)."""


class CertificateTests(_BASES['CertificateTests']):
    """Mirror of core.slicing.test_perimeter_normalization.CertificateTests (child only)."""


class PreservationTests(_BASES['PreservationTests']):
    """Mirror of core.slicing.test_perimeter_normalization.PreservationTests (child only)."""


class SlicerTests(_BASES['SlicerTests']):
    """Mirror of core.slicing.test_perimeter_normalization.SlicerTests (child only)."""


class RecordTests(_BASES['RecordTests']):
    """Mirror of core.slicing.test_perimeter_normalization.RecordTests (child only)."""


class ActivePerimeterNormalizationTests(unittest.TestCase):
    """Run the perimeter normalization suite in a fresh interpreter on the active source."""

    def test_active_perimeter_normalization(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActivePerimeterNormalizationTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActivePerimeterNormalizationTests, CHILD_CASES)
