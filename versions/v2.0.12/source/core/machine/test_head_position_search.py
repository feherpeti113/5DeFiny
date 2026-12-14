"""TASK-02.7.5: head-position dependent boundary search."""
import math
import tempfile
import unittest
from pathlib import Path

try:
    from . import boundary_search as bs
    from . import head_position_search as hp
    from . import machine_profiles as mp
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import head_position_search as hp
    import machine_profiles as mp

SETTINGS = bs.SearchSettings(azimuth_range=(195.0, 225.0), tilt_range=(0.0, 12.0),
                             z_range=(-23.0, 17.0))
POSES = [(210.0, 9.1, -2.0), (210.0, 9.5, 41.0), (30.0, 9.0, 41.0), (120.0, 20.0, 81.0),
         (300.0, 12.0, 5.0), (0.0, 0.0, 15.0)]


class HeadPositionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = bs._load_profile(mp.CONFIG_V1_2)
        cls.swept = bs.PoseEvaluator(cls.profile, SETTINGS)
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.ref = bs.BoundarySearch(mp.CONFIG_V1_2, root / 'swept', SETTINGS, log=lambda *_: None)
        assert cls.ref.run() == 'complete'
        cls.search = hp.HeadPositionSearch(mp.CONFIG_V1_2, root / 'nw', (30.0, 390.0), SETTINGS,
                                           log=lambda *_: None)
        assert cls.search.run() == 'complete'

    @classmethod
    def tearDownClass(cls):
        cls.ref.store.close()
        cls.search.store.close()
        cls.tmp.cleanup()

    def test_never_tighter_than_swept(self):
        for xy in ((210.0, 210.0), (30.0, 30.0), (390.0, 390.0), (0.0, 420.0)):
            ev = hp.HeadPositionEvaluator(self.profile, SETTINGS, xy)
            self.assertAlmostEqual(ev.beam_y(), xy[1] + 10.0, places=9)   # head_y = beam_y − 10
            for pose in POSES:
                r, s = ev.evaluate(*pose), self.swept.evaluate(*pose)
                self.assertEqual(r.code == bs.OUT_OF_LIMITS, s.code == bs.OUT_OF_LIMITS)
                self.assertLessEqual(r.code, s.code, (xy, pose))
                for k, d in s.distances.items():
                    self.assertGreaterEqual(r.distances[k], d - 1e-9, (xy, pose, k))

    def test_swept_is_tight_at_critical_position(self):
        # TASK-02.7.1: beam limit at beam Y 400 → head Y 390 gives the swept beam distance
        ev = hp.HeadPositionEvaluator(self.profile, SETTINGS, (210.0, 390.0))
        pose = (210.0, 9.1, -2.0)
        self.assertAlmostEqual(ev.evaluate(*pose).distances[hp.BEAM],
                               self.swept.evaluate(*pose).distances[hp.BEAM], places=9)

    def test_beam_becomes_first_limit(self):
        ev = hp.HeadPositionEvaluator(self.profile, SETTINGS, (30.0, 390.0))
        r = ev.evaluate(210.0, 9.1, -2.0)
        d_head, d_beam, d_other, _ = ev.pair_distances(r)
        cls, pair, code = hp.classify(r.code, d_head, d_beam, d_other, ev.touch, ev.tolerance)
        self.assertEqual((cls, pair, code), ('BEAM_TO_BED', 'BEAM_TO_BED', bs.CLEARANCE))
        self.assertGreater(d_head, 5.0)

    def test_registry_check_agrees(self):
        for xy in ((210.0, 210.0), (30.0, 390.0)):
            ev = hp.HeadPositionEvaluator(self.profile, SETTINGS, xy)
            for pose in POSES:
                self.assertTrue(hp.verify_pose(ev, *pose)['ok'], (xy, pose))

    def test_registry_beyond_margin_is_upper_bound(self):
        # registry.check is exact only up to the 5 mm margin: at 13.1 mm it
        # reports a larger value, which must not count as a disagreement
        ev = hp.HeadPositionEvaluator(self.profile, SETTINGS, (210.0, 390.0))
        v = hp.verify_pose(ev, 140.0, 2.5, -0.6875)
        self.assertTrue(v['ok'])
        head = next(c for c in v['checks'] if c['partner'] == 'head_cover')
        self.assertAlmostEqual(head['search_distance_mm'], 13.1072, places=3)
        self.assertGreater(head['registry_distance_mm'], head['search_distance_mm'])

    def test_out_of_range_rejected(self):
        with self.assertRaises(hp.HeadPositionError):
            hp.HeadPositionEvaluator(self.profile, SETTINGS, (500.0, 10.0))

    def test_search_pairs_and_monotonic(self):
        db = self.search.store.db
        n = db.execute('SELECT COUNT(*) FROM samples').fetchone()[0]
        self.assertGreater(n, 0)
        self.assertEqual(db.execute('SELECT COUNT(*) FROM pair_samples').fetchone()[0], n)
        ref = {(a, t, z): c for a, t, z, c in self.ref.store.db.execute(
            'SELECT ia, it, iz, code FROM samples')}
        compared = freed = 0
        for ia, it, iz, code in db.execute('SELECT ia, it, iz, code FROM samples'):
            rc = ref.get((ia, it, iz))
            if rc is None:
                continue
            compared += 1
            if rc in (bs.VALID, bs.OUT_OF_LIMITS):
                self.assertEqual(code, rc)
            else:
                self.assertLessEqual(code, rc)
                freed += code == bs.VALID
        self.assertGreater(compared, 0)
        self.assertGreater(freed, 0)                 # poses excluded by 'head anywhere'

    def test_identity_and_resume_guard(self):
        self.assertTrue(self.search.config_id.startswith('hpsrch-'))
        other = hp.head_position_config_id(self.search.identity, SETTINGS,
                                           self.search.lattice.to_json(), (31.0, 390.0))
        self.assertNotEqual(other, self.search.config_id)
        with self.assertRaises(bs.SearchConfigMismatch):
            hp.HeadPositionSearch(mp.CONFIG_V1_2, Path(self.tmp.name) / 'nw', (31.0, 390.0),
                                  SETTINGS, log=lambda *_: None)

    def test_classify_and_line_limits(self):
        c = hp.classify
        self.assertEqual(c(bs.VALID, 20.0, 30.0, 50.0, 1e-6, 1e-6)[0], 'FREE')
        self.assertEqual(c(bs.INTERSECTION, 0.0, 2.0, None, 1e-6, 1e-6)[:2],
                         ('MIXED', 'HEAD_TO_BED'))
        self.assertEqual(c(bs.CLEARANCE, 4.0, 1.0, None, 1e-6, 1e-6)[:2],
                         ('MIXED', 'BEAM_TO_BED'))
        self.assertEqual(c(bs.OUT_OF_LIMITS, None, None, None, 1e-6, 1e-6)[0], 'OUT_OF_LIMITS')
        states = ['FREE', 'FREE', 'BEAM_TO_BED', 'MIXED', 'OUT_OF_LIMITS']
        heads = [0, 0, 0, 2, None]
        beams = [0, 0, 1, 2, None]
        free, limited, h1, b1, act = hp.line_limits(states, heads, beams, [0, 1, 2, 3, 4])
        self.assertEqual((free, limited, h1, b1, act), (1, 'BEAM_TO_BED', 3, 2, 4))
        self.assertTrue(math.isfinite(hp.CLEARANCE_MM))


if __name__ == '__main__':
    unittest.main()
