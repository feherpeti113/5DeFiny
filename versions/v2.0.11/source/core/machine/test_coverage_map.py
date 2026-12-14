"""TASK-02.7.3: coverage view of a 02.7.2 search (read-only, classes, data rows)."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

try:
    from . import boundary_search as bs
    from . import coverage_map as cm
    from . import machine_config as mc
    from . import machine_profiles as mp
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import coverage_map as cm
    import machine_config as mc
    import machine_profiles as mp

SETTINGS = bs.SearchSettings(azimuth_range=(0.0, 30.0), tilt_range=(0.0, 6.0),
                             z_range=(-23.0, 37.0))


class CoverageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.profile = mp.load_active_profile(mp.CONFIG_V1_2)
        cls.dir = Path(cls.tmp.name) / 'search'
        search = bs.BoundarySearch(mp.CONFIG_V1_2, cls.dir, SETTINGS, log=lambda *_: None)
        assert search.run() == 'complete'
        search.store.close()
        cls.db = cls.dir / 'search.sqlite'
        cls.before = hashlib.sha256(cls.db.read_bytes()).hexdigest()
        cls.cov = cm.SearchCoverage(cls.dir, cls.profile)

    @classmethod
    def tearDownClass(cls):
        cls.cov.close()
        cls.tmp.cleanup()

    def test_read_only(self):
        self.cov.counts()
        list(self.cov.node_rows())
        self.cov.boundaries()
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).hexdigest(), self.before)

    def test_every_node_classified_once(self):
        c = self.cov.counts()
        samples = self.cov.db.execute('SELECT COUNT(*) FROM samples').fetchone()[0]
        self.assertEqual(c['direct'], samples)
        self.assertEqual(c['direct'] + c['inferred'] + c['not_examined'], c['lattice_nodes'])
        self.assertEqual(sum(c['by_class'].values()), c['lattice_nodes'])
        self.assertEqual(c['not_examined'], 0)

    def test_inferred_nodes_follow_their_uniform_cell(self):
        cov, lat = self.cov, self.cov.lattice
        ra, rt, rz = lat.ratio
        mixed = set(cov.mixed_cells)
        for ia, it, iz in zip(*np.nonzero(cov.inferred)):
            owner = tuple(int(v) for v in cov.cell_of[ia, it, iz])
            self.assertNotIn(owner, mixed)
            oa, ot, oz = owner
            corner = cov.code[oa, ot, oz]
            self.assertEqual(cov.filled[ia, it, iz], corner)
        grid = cov.class_grid()
        self.assertTrue(np.all(grid[cov.inferred & (cov.filled == bs.VALID)] == 'INFERRED_VALID'))
        self.assertTrue(np.all(grid[cov.direct & (cov.filled == bs.VALID)] == 'DIRECT_VALID'))

    def test_node_rows_fields(self):
        rows = list(self.cov.node_rows())
        self.assertEqual(len(rows), self.cov.code.size)
        keys = {'inspection', 'class', 'generation', 'azimuth_deg', 'tilt_deg', 'plate_z_mm',
                'critical_part', 'min_distance_mm', 'uncertainty_azimuth_deg',
                'uncertainty_tilt_deg', 'uncertainty_z_mm', 'machine_fingerprint',
                'search_config_id'}
        self.assertEqual(set(rows[0]), keys)
        fp = bs.identity(self.profile)['machine_fingerprint']
        direct = [r for r in rows if r['inspection'] == 'direct']
        inferred = [r for r in rows if r['inspection'] == 'inferred']
        self.assertTrue(direct and inferred)
        self.assertTrue(all(r['machine_fingerprint'] == fp for r in rows))
        self.assertTrue(all(r['generation'] in (0, 2) for r in direct))
        self.assertTrue(all(r['min_distance_mm'] is None and r['uncertainty_tilt_deg'] > 0
                            for r in inferred))
        ev = bs.PoseEvaluator(self.profile)
        for r in direct[::97]:
            if r['class'] in ('OUT_OF_LIMITS', 'UNKNOWN_GEOMETRY'):
                continue
            res = ev.evaluate(r['azimuth_deg'], r['tilt_deg'], r['plate_z_mm'])
            self.assertAlmostEqual(r['min_distance_mm'], min(res.distances.values()), places=5)

    def test_boundaries(self):
        b = self.cov.boundaries()
        n = self.cov.db.execute('SELECT COUNT(*) FROM transitions').fetchone()[0]
        self.assertEqual(len(b), n)
        for row in b:
            lo, hi = row['interval']
            self.assertLessEqual(hi - lo, max(SETTINGS.tilt_tol, SETTINGS.z_tol))
            self.assertIn(row['inner_tilt_deg' if row['axis'] == 'tilt' else 'inner_plate_z_mm'],
                          (lo, hi))

    def test_other_machine_or_incomplete_search_refused(self):
        data = copy.deepcopy(mc.load_machine_config(mc.CONFIG_V1_2_PATH).data)
        data['gantry']['bottom_world_z_mm'] = -45.0
        path = Path(self.tmp.name) / 'variant.json'
        path.write_text(json.dumps(data), encoding='utf-8')
        other = mp.validate_profile(mp.config_profile(path))
        with self.assertRaises(cm.CoverageError):
            cm.SearchCoverage(self.dir, other)
        partial = Path(self.tmp.name) / 'partial'
        search = bs.BoundarySearch(mp.CONFIG_V1_2, partial, SETTINGS, log=lambda *_: None)
        self.assertEqual(search.run(budget=10), 'interrupted')
        search.store.close()
        with self.assertRaises(cm.CoverageError):
            cm.SearchCoverage(partial, self.profile)

    def test_drawing_geometry(self):
        ev = bs.PoseEvaluator(self.profile)
        outline = cm.plate_outline(ev, 210.0, 10.0, 60.0)
        labels, pts = bs.plate_contour(ev.plate_box(), ev.machine.bed.normal(), per_edge=0)
        np.testing.assert_allclose(outline, self.profile.model_to_world(pts), atol=1e-9)
        s, z = cm.plate_section(ev, 210.0, 10.0, 60.0)
        k = int(np.argmin(np.abs(s)))
        centre = self.profile.model_to_world(ev.machine.bed.reference_point_world[None])[0]
        self.assertAlmostEqual(z[k], centre[2], delta=0.5)
        self.assertGreater(z[-1], z[0])                 # descends towards the azimuth
        self.assertIsNone(cm.plate_outline(ev, 0.0, 30.0, -13.0))     # unreachable pose
        scene = cm.scene_geometry(self.profile)
        np.testing.assert_allclose(scene['joints_xy'], ev.machine.bed.points)
        self.assertEqual({u['component'] for u in scene['unchecked']},
                         {'frame_posts', 'z_carriage_1', 'z_carriage_2', 'z_carriage_3'})
        self.assertIn('telescope_1', scene['allowed'])


if __name__ == '__main__':
    unittest.main()
