"""TASK-02.7.4: simplified head/beam motion-space map."""
import math
import tempfile
import unittest
from pathlib import Path

try:
    from . import boundary_search as bs
    from . import machine_profiles as mp
    from . import simplified_map as sm
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import machine_profiles as mp
    import simplified_map as sm

SETTINGS = bs.SearchSettings(azimuth_range=(195.0, 225.0), tilt_range=(0.0, 12.0),
                             z_range=(-23.0, 17.0))


class SimplifiedMapTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        src = Path(cls.tmp.name) / 'search'
        search = bs.BoundarySearch(mp.CONFIG_V1_2, src, SETTINGS, log=lambda *_: None)
        assert search.run() == 'complete'
        search.store.close()
        cls.map = sm.SimplifiedMap(src, None, Path(cls.tmp.name) / 'out', mp.CONFIG_V1_2,
                                   log=lambda *_: None)
        assert cls.map.run() == 'complete'
        cls.nodes = list(cls.map.nodes())

    @classmethod
    def tearDownClass(cls):
        cls.map.close()
        cls.tmp.cleanup()

    def test_classification_rules(self):
        c = self.map.classify
        self.assertEqual(c(bs.VALID, 20.0, 30.0, 50.0)[:2], ('FREE', 'HEAD_TO_BED'))
        self.assertEqual(c(bs.CLEARANCE, 3.0, 30.0, None)[:3],
                         ('HEAD_TO_BED', 'HEAD_TO_BED', bs.CLEARANCE))
        self.assertEqual(c(bs.CLEARANCE, 30.0, 2.0, None)[:3],
                         ('BEAM_TO_BED', 'BEAM_TO_BED', bs.CLEARANCE))
        # both violate: contact beats clearance, then the smaller distance
        self.assertEqual(c(bs.INTERSECTION, 0.0, 2.0, None)[:3],
                         ('MIXED', 'HEAD_TO_BED', bs.INTERSECTION))
        self.assertEqual(c(bs.INTERSECTION, 4.0, 0.0, None)[:3],
                         ('MIXED', 'BEAM_TO_BED', bs.INTERSECTION))
        self.assertEqual(c(bs.CLEARANCE, 4.0, 1.5, None)[1], 'BEAM_TO_BED')
        self.assertEqual(c(bs.CLEARANCE, 1.5, 4.0, None)[1], 'HEAD_TO_BED')
        self.assertEqual(c(bs.OUT_OF_LIMITS, None, None, None)[0], 'OUT_OF_LIMITS')
        self.assertEqual(c(bs.CLEARANCE, 30.0, 30.0, 2.0)[0], 'OTHER_PAIR')

    def test_beam_bound(self):
        b = self.map.bound
        self.assertAlmostEqual(b['plate_z_bound_mm'], -50.0 + 5.0 + 200.0 * math.sqrt(2) * 0.5,
                               places=6)
        ev = self.map.evaluator
        z = b['plate_z_bound_mm'] + 0.5
        for az in range(0, 360, 15):
            for tilt in (10.0, 20.0, 30.0):
                r = ev.evaluate(float(az), tilt, z)
                if r.code != bs.OUT_OF_LIMITS:
                    self.assertGreaterEqual(r.distances[sm.BEAM], 5.0, (az, tilt))
        r = ev.evaluate(210.0, 9.1, -2.0)                   # TASK-02.7.1 beam limit
        self.assertLess(r.distances[sm.BEAM], 5.0)

    def test_pair_pass_matches_search(self):
        c = self.map.consistency()
        self.assertGreater(c['direct_nodes_checked'], 0)
        self.assertEqual(c['direct_mismatches'], 0)
        self.assertEqual(c['beam_violations_above_bound'], 0)

    def test_node_records(self):
        lat = self.map.lattice
        self.assertEqual(len(self.nodes), lat.na * lat.nt * lat.nz)
        need = {'azimuth_deg', 'tilt_deg', 'plate_z_mm', 'state', 'critical_pair',
                'min_distance_mm', 'inspection', 'machine_fingerprint'}
        self.assertTrue(need <= set(self.nodes[0]))
        states = {r['state'] for r in self.nodes}
        self.assertTrue(states <= set(sm.CLASSES))
        self.assertIn('HEAD_TO_BED', states)
        for r in self.nodes:
            if r['state'] in ('HEAD_TO_BED', 'BEAM_TO_BED', 'MIXED'):
                self.assertIn(r['critical_pair'], ('HEAD_TO_BED', 'BEAM_TO_BED'))
                self.assertLess(r['min_distance_mm'], 5.0)
        self.assertNotIn('SAFE', states)
        self.assertEqual(set(sm.NOTES), {'NOT_SAFE', 'NOT_FULLY_VALIDATED'})
        self.assertEqual(set(sm.USER_EXCLUDED), {'z_carriage_1', 'z_carriage_2', 'z_carriage_3',
                                                 'telescope_1', 'telescope_2', 'telescope_3'})


if __name__ == '__main__':
    unittest.main()
