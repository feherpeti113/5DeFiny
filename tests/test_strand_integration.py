"""STRAND-01 strand integration: the active-source strand identity / orientation / support-graph
tests, run through the child protocol.

The tests live in the active source (versions/v<VERSION>/source/core/slicing/
test_strand_integration.py: deterministic REGION/LAYER/SECTION/ISLAND/STRAND/ORIENTATION/POSE/
EXECUTION identities, S0/S1/S2 and independently tilted islands, orientation candidates with the
tilt map of the active profile, strand support and the dependency graph against bead_scheduling
and M17, spatial strands and M19 chains). They run in a fresh ``-E -B`` child interpreter
(tests/child_protocol.py) with the ACTIVE version's source first on ``sys.path``, because other
pipeline tests may have imported ``core`` from an older version folder. Discovery sees only the
wrapper below; in the child the mirror classes inherit the source test classes, so every source
test reports its own ID, and the parent checks the IDs against the frozen registry. The child
fails closed if the source module gains or loses a TestCase class, or defines module
fixtures."""
import sys
import unittest
from pathlib import Path

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
# source test module → its TestCase classes, mirrored below under the same names
SOURCE_CASES = {
    'core.slicing.test_strand_integration': (
        'IdentityTests', 'SectionTests', 'OrientationTests', 'SupportTests', 'GraphTests',
        'SpatialTests'),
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


class IdentityTests(_BASES['IdentityTests']):
    """Mirror of core.slicing.test_strand_integration.IdentityTests (child only)."""


class SectionTests(_BASES['SectionTests']):
    """Mirror of core.slicing.test_strand_integration.SectionTests (child only)."""


class OrientationTests(_BASES['OrientationTests']):
    """Mirror of core.slicing.test_strand_integration.OrientationTests (child only)."""


class SupportTests(_BASES['SupportTests']):
    """Mirror of core.slicing.test_strand_integration.SupportTests (child only)."""


class GraphTests(_BASES['GraphTests']):
    """Mirror of core.slicing.test_strand_integration.GraphTests (child only)."""


class SpatialTests(_BASES['SpatialTests']):
    """Mirror of core.slicing.test_strand_integration.SpatialTests (child only)."""


class ActiveStrandIntegrationTests(unittest.TestCase):
    """Run the strand integration suite in a fresh interpreter on the active source."""

    def test_active_strand_integration(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveStrandIntegrationTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveStrandIntegrationTests, CHILD_CASES)
