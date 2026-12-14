"""TASK-02.7.6A: helpers and storage of scripts/task_02_07_06a_transitions.py."""
import argparse
import json
import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('mt_study',
                                               ROOT / 'scripts' / 'task_02_07_06a_transitions.py')
st = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(st)
bs, mt = st.bs, st.mt
SHAPE = (72, 61, 81)


class Lat:
    a0, t0, z0, da, dt, dz = 0.0, 0.0, -22.999999999999996, 5.0, 0.5, 2.0

    def value(self, ia, it, iz):
        return ((self.a0 + ia * self.da) % 360.0, self.t0 + it * self.dt, self.z0 + iz * self.dz)


class HelperTest(unittest.TestCase):
    def test_state_ids_are_unique_and_neighbours_cyclic(self):
        self.assertEqual(st.state_id(SHAPE, 0, 0, 0), 0)
        self.assertEqual(st.state_id(SHAPE, 71, 60, 80), 72 * 61 * 81 - 1)
        self.assertEqual(st.neighbour(SHAPE, 'azimuth', 71, 3, 4), (0, 3, 4))
        self.assertIsNone(st.neighbour(SHAPE, 'tilt', 5, 60, 4))
        self.assertIsNone(st.neighbour(SHAPE, 'z', 5, 6, 80))
        self.assertEqual(st.neighbour(SHAPE, 'z', 5, 6, 7), (5, 6, 8))

    def test_edge_and_interval_poses(self):
        lat = Lat()
        self.assertEqual(st.edge_poses(lat, 'azimuth', 71, 50, 48),
                         ((355.0, 25.0, lat.z0 + 96.0), (0.0, 25.0, lat.z0 + 96.0)))
        a, b = st.edge_poses(lat, 'tilt', 43, 50, 48)
        self.assertEqual((a[1], b[1]), (25.0, 25.5))
        a, b = st.interval_poses(lat, 'z', 44, 47, 45, 67.3125, 67.375)
        self.assertEqual((a[2], b[2], a[1]), (67.3125, 67.375, 23.5))
        with self.assertRaises(ValueError):
            st.interval_poses(lat, 'azimuth', 0, 0, 0, 1.0, 2.0)

    def test_expected_status_of_probe_codes(self):
        self.assertEqual(st.expected_from_code(bs.CLEARANCE), mt.CLEARANCE_VIOLATION)
        self.assertEqual(st.expected_from_code(bs.OUT_OF_LIMITS), mt.ACTUATOR_LIMIT)
        self.assertEqual(st.expected_from_code(bs.INTERSECTION), mt.INTERSECTION)

    def test_vectorised_screen_equals_interval_bound(self):
        rng = np.random.default_rng(3)
        s0, s1 = rng.uniform(-1, 20, 200), rng.uniform(-1, 20, 200)
        c0 = rng.uniform(0, 400, (200, 8, 3))
        c1 = c0 + rng.normal(0, 3, (200, 8, 3))
        lb, closed, chord = st.screen_edges(s0, s1, c0, c1, 1.05, 1e-6)
        for k in range(200):
            want = mt.interval_lower_bound(s0[k], s1[k], chord[k], 1.05)
            self.assertAlmostEqual(lb[k], want, places=12)
            self.assertEqual(bool(closed[k]), want >= -1e-6)

    def test_result_signature_covers_the_decision(self):
        r = {'status': mt.UNRESOLVED, 'flags': 80, 'samples': 9, 'min_slack_mm': 0.0,
             'worst_u': 0.0, 'min_pair': 'HEAD_TO_BED', 'bound_lb_mm': None, 'finest_du': 0.5}
        self.assertNotEqual(st.result_signature(r), st.result_signature({**r, 'flags': 64}))


@unittest.skipUnless(st.VALIDATION_DB.is_file(), 'TASK-02.7.5 validation DB not present')
class StoreTest(unittest.TestCase):
    """Verify phase into a temporary output: inputs read-only, resumable identity."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.saved = st.OUT_ROOT
        st.OUT_ROOT = Path(cls.tmp.name)
        cls.before = st.file_sha256(st.VALIDATION_DB)
        args = argparse.Namespace(processes=1, positions=None)
        cls.study = st.Study(args, log=lambda *_: None)
        cls.audit = cls.study.phase_verify()

    @classmethod
    def tearDownClass(cls):
        cls.study.db.close()
        st.OUT_ROOT = cls.saved
        cls.tmp.cleanup()

    def test_inputs_and_fingerprints(self):
        self.assertEqual(self.audit['inputs']['counts'], st.EXPECTED_COUNTS)
        self.assertTrue(all(self.audit['fingerprints']['checks'].values()))
        self.assertEqual(st.file_sha256(st.VALIDATION_DB), self.before)
        with self.assertRaises(sqlite3.OperationalError):        # opened read-only
            self.study.vdb.execute('CREATE TABLE should_fail (x)')

    def test_regression_cases_are_complete(self):
        cases = self.study.regression_cases()
        kinds = {k: sum(c['kind'] == k for c in cases) for k in ('sliver', 'tie', 'g3')}
        self.assertEqual(kinds, {'sliver': 14, 'tie': 73, 'g3': 8})
        pocket = [c for c in cases if c['kind'] == 'sliver' and
                  c['expected'] == mt.ACTUATOR_LIMIT]
        self.assertEqual(len(pocket), 1)
        self.assertEqual(pocket[0]['case_id'], 'sliver:NE:azimuth:54:53:49')

    def test_run_keys_are_stable_and_interrupt_is_resumable(self):
        k1 = self.study.run_key('control', mt.JOINT_LINEAR, 'NW')
        k2 = self.study.run_key('control', mt.JOINT_LINEAR, 'NW')
        self.assertEqual(k1, k2)
        self.assertNotEqual(k1, self.study.run_key('control', mt.POSE_LINEAR, 'NW'))
        st.STOP['flag'] = True
        try:
            with self.assertRaises(st.Interrupted):
                self.study.check_stop()
        finally:
            st.STOP['flag'] = False
        again = st.Study(argparse.Namespace(processes=1, positions=None), log=lambda *_: None)
        self.assertEqual(again.run_id, self.study.run_id)
        again.db.close()


if __name__ == '__main__':
    unittest.main()


class KinematicCertificateTest(unittest.TestCase):
    """Edge profiles: Z separability and the NE / SW actuator pockets (POSE_LINEAR only)."""

    @classmethod
    def setUpClass(cls):
        profile = bs._load_profile(st.mp.CONFIG_V1_2)
        settings = bs.SearchSettings(z_range=(-22.999999999999996, 137.0))
        ev = st.hp.HeadPositionEvaluator(profile, settings, (210.0, 210.0))
        cls.ck = mt.MotionChecker(ev)
        st._W['checker'] = cls.ck
        cls.lat = bs.build_lattice(ev.machine, profile, settings)

    def test_ik_actuators_are_affine_in_plate_z(self):
        bed = self.ck.bed
        for a, t in ((40.0, 18.0), (270.0, 26.5), (123.0, 7.5)):
            f = st._kin_F(bed, a, t)
            shifts = []
            for z in (90.0, 130.0, 137.0):
                m, err = self.ck.pose_motors(a, t, z)
                self.assertIsNone(err)
                shifts.append(np.array(m) - f)
            for s in shifts:
                self.assertLess(np.ptp(s), 1e-9)                    # one common shift
            self.assertAlmostEqual(shifts[1][0] - shifts[0][0], 40.0, places=9)   # slope 1

    def pocket(self, rule, ia, it, iz):
        row = st._profile_job((self.lat, [(rule, 'azimuth', ia, it)]))[0]
        self.assertEqual(row[4], 1)                                   # profile valid
        start = np.array(self.ck.pose_motors(*self.lat.value(ia, it, iz))[0])
        return start + np.array(row[7:10]), row

    def test_old_ne_and_new_sw_pockets_are_reproduced(self):
        lo = self.ck.lower
        for ia, it, iz, k, depth in ((54, 53, 49, 2, 0.0035), (8, 36, 54, 0, 0.0131)):
            low, row = self.pocket(mt.POSE_LINEAR, ia, it, iz)
            self.assertAlmostEqual(lo - low[k], depth, delta=2e-4)
            self.assertLess(max(row[19:22]), 1e-4)                   # curvature error bound
            low_j, row_j = self.pocket(mt.JOINT_LINEAR, ia, it, iz)
            self.assertTrue((low_j >= lo - 1e-9).all())               # convex: no pocket
            info = json.loads(row_j[6])
            self.assertLessEqual(info['tilt_excess_deg'], 1e-9)
