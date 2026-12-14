"""TASK-02.7.6A: continuous bed-motion transitions with the head XY fixed."""
import math
import types
import unittest

import numpy as np

try:
    from . import boundary_search as bs
    from . import head_position_search as hp
    from . import machine_profiles as mp
    from . import motion_transition as mt
    from . import path_point_evaluator as ppe
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import head_position_search as hp
    import machine_profiles as mp
    import motion_transition as mt
    import path_point_evaluator as ppe

# the TASK-02.7.5 validation lattice settings (5° / 0.5° / 2 mm, Z from −23 mm)
SETTINGS = bs.SearchSettings(z_range=(-22.999999999999996, 137.0))
NW, NE, C = (30.0, 390.0), (390.0, 390.0), (210.0, 210.0)
# grid edges of the TASK-02.7.5 sliver probe (lattice values)
NW_SLIVER = ((215.0, 25.0, 73.0), (220.0, 25.0, 73.0))         # NW azimuth 43:50:48
NE_POCKET = ((270.0, 26.5, 75.0), (275.0, 26.5, 75.0))         # NE azimuth 54:53:49
NW_NEAR = ((220.0, 22.5, 63.0), (225.0, 22.5, 63.0))           # NW azimuth 44:45:43


class MotionTransitionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = bs._load_profile(mp.CONFIG_V1_2)
        cls.ev = {xy: hp.HeadPositionEvaluator(cls.profile, SETTINGS, xy) for xy in (NW, NE, C)}
        cls.ck = {xy: mt.MotionChecker(ev) for xy, ev in cls.ev.items()}

    def test_fast_box_distance_is_the_engine_distance(self):
        ck = self.ck[NW]
        rng = np.random.default_rng(7)
        checked = 0
        while checked < 60:
            pose = (rng.uniform(0, 360), rng.uniform(0, 30), rng.uniform(-23, 137))
            m, _ = ck.pose_motors(*pose)
            if m is None:
                continue
            plate = ck.plate_box(ck.bed.forward_kinematics(np.array(m)))
            for _, _, boxes in ck.partners:
                for b in boxes:
                    self.assertEqual(mt.box_distance_fast(b, mt.BoxData(plate)),
                                     bs.box_distance(b.box, plate))
            checked += 1

    def test_placement_and_endpoint_state_match_the_search(self):
        ck, ev = self.ck[NW], self.ev[NW]
        for pose in (NW_SLIVER[0], (137.0, 20.0, 120.0), (45.0, 20.0, 100.0), (300.0, 0.0, -5.0)):
            m, err = ck.pose_motors(*pose)
            self.assertIsNone(err)
            self.assertLess(mt.placement_deviation(ck, m), 1e-8)
            s, r = ck.sample(0.0, m), ev.evaluate(*pose)
            self.assertEqual(s.code, r.code)
            self.assertAlmostEqual(s.d_beam, r.distances[hp.BEAM], delta=1e-6)
            self.assertAlmostEqual(s.d_head, min(r.distances[k] for k in hp.HEAD_PARTS
                                                 if k in r.distances), delta=1e-6)
            if pose[1] > 0:                  # at 0° tilt the azimuth is undefined (FK gives 0)
                self.assertAlmostEqual(s.pose[0], pose[0], places=6)
            self.assertAlmostEqual(s.pose[1], pose[1], places=6)
            self.assertAlmostEqual(s.pose[2], pose[2], places=6)

    def test_free_endpoints_do_not_make_a_free_move(self):
        ck = self.ck[NW]
        for rule in mt.RULES:
            r = ck.check(*NW_SLIVER, rule=rule, keep_samples=True)
            self.assertEqual(r['endpoint_codes'], (bs.VALID, bs.VALID))
            self.assertEqual(r['status'], mt.CLEARANCE_VIOLATION, rule)
            self.assertTrue(r['flags'] & mt.F_INTERIOR_DIP)
            self.assertLess(r['min_slack_mm'], -0.6)
            self.assertEqual(r['min_pair'], 'BEAM_TO_BED')
            self.assertGreater(r['samples'], 2)
            self.assertTrue(0.0 < r['worst_u'] < 1.0)
            self.assertEqual(len(r['sample_rows']), r['samples'])

    def test_actuator_pocket_depends_on_the_interpolation(self):
        ck = self.ck[NE]
        pose_lin = ck.check(*NE_POCKET, rule=mt.POSE_LINEAR)
        self.assertEqual(pose_lin['status'], mt.ACTUATOR_LIMIT)
        self.assertEqual(pose_lin['endpoint_codes'], (bs.VALID, bs.VALID))
        joint = ck.check(*NE_POCKET, rule=mt.JOINT_LINEAR, keep_samples=True)
        self.assertFalse(joint['flags'] & mt.F_ACTUATOR)
        self.assertGreaterEqual(joint['actuator_margin_min_mm'], 0.0)
        self.assertIn(joint['status'], (mt.NO_DETECTED_VIOLATION, mt.UNRESOLVED))

    def test_joint_linear_moves_the_actuators_linearly(self):
        ck = self.ck[NW]
        at, (m0, m1) = ck.path(*NW_SLIVER, rule=mt.JOINT_LINEAR)
        for u in (0.25, 0.3, 0.9):
            want = np.array(m0) + u * (np.array(m1) - np.array(m0))
            np.testing.assert_allclose(at(u).motors, want, rtol=0, atol=1e-12)
        # the plate pose is not linear in u: the middle tilt is below both ends
        self.assertLess(at(0.5).pose[1], 25.0 - 1e-3)

    def test_clearance_tie_is_deterministic(self):
        # 0° tilt, plate Z −5 mm at the centre position: head–plate distance is exactly 5 mm
        path = ((0.0, 0.0, -5.0), (0.0, 0.0, -4.9375))
        first = self.ck[C].check(*path)
        fresh = mt.MotionChecker(hp.HeadPositionEvaluator(self.profile, SETTINGS, C))
        fresh.check((90.0, 3.0, 20.0), (95.0, 3.0, 20.0))          # other work first
        again = fresh.check(*path)
        self.assertTrue(first['flags'] & mt.F_TIE)
        self.assertEqual(first['endpoint_codes'][0], bs.VALID)
        for key in ('status', 'flags', 'samples', 'min_slack_mm', 'worst_u', 'bound_lb_mm'):
            self.assertEqual(first[key], again[key], key)

    def test_unresolved_is_kept_when_the_budget_ends(self):
        ev = hp.HeadPositionEvaluator(self.profile, SETTINGS, NW)
        tight = mt.MotionChecker(ev, mt.TransitionSettings(max_samples=12))
        r = tight.check(*NW_NEAR)
        self.assertEqual(r['status'], mt.UNRESOLVED)
        self.assertTrue(r['flags'] & mt.F_BUDGET)
        self.assertGreater(r['intervals_unbounded'], 0)
        self.assertIsNone(r['bound_lb_mm'])

    def test_status_priority(self):
        ck = types.SimpleNamespace(tol=1e-6, lower=7.0, upper=300.0)

        def s(u, code, slack=1.0):
            if slack is None:                          # not placeable: no geometry
                return mt.Sample(u, code, (10.0, 10.0, 10.0), reason='Z1 kívül esik')
            return mt.Sample(u, code, (10.0, 10.0, 10.0), slack, slack + 5, None, None,
                             'HEAD_TO_BED', (0.0, 0.0, 0.0))
        base = {0.0: s(0.0, bs.VALID), 1.0: s(1.0, bs.VALID)}
        bounded = [{'u0': 0.0, 'u1': 1.0, 'lb': 0.5, 'state': 'bounded'}]
        self.assertEqual(mt.classify_transition(base, bounded, ck, mt.JOINT_LINEAR)['status'],
                         mt.NO_DETECTED_VIOLATION)
        open_ = [{'u0': 0.0, 'u1': 1.0, 'lb': -1.0, 'state': 'unbounded'}]
        self.assertEqual(mt.classify_transition(base, open_, ck, mt.JOINT_LINEAR)['status'],
                         mt.UNRESOLVED)
        cases = [({0.5: s(0.5, bs.CLEARANCE, -0.1)}, mt.CLEARANCE_VIOLATION),
                 ({0.5: s(0.5, bs.CLEARANCE, -0.1), 0.6: s(0.6, bs.OUT_OF_LIMITS, None)},
                  mt.ACTUATOR_LIMIT),
                 ({0.5: s(0.5, bs.INTERSECTION, -5.0), 0.6: s(0.6, bs.OUT_OF_LIMITS, None)},
                  mt.INTERSECTION)]
        for extra, want in cases:
            got = mt.classify_transition({**base, **extra}, open_, ck, mt.JOINT_LINEAR)
            self.assertEqual(got['status'], want)
        self.assertNotIn('SAFE', mt.STATUSES)
        self.assertEqual(mt.QUALIFICATION, 'NOT_QUALIFIED')

    def test_interval_bound(self):
        self.assertEqual(mt.interval_lower_bound(2.0, 2.0, 1.0, 1.0), 1.5)
        self.assertEqual(mt.interval_lower_bound(0.1, 3.0, 0.0, 1.05), 0.1)   # never above an end
        self.assertLess(mt.interval_lower_bound(1.0, 1.0, 4.0, 1.05), 0.0)
        ck = self.ck[NW]
        for edge in (NW_SLIVER, NW_NEAR, ((215.0, 10.0, 73.0), (215.0, 10.5, 73.0)),
                     ((215.0, 10.0, 73.0), (215.0, 10.0, 75.0))):
            factor = mt.bound_factor(ck, *edge)
            self.assertIsNotNone(factor, edge)
            self.assertGreaterEqual(factor, 1.0 - 1e-12)
            self.assertLess(factor, mt.TransitionSettings().arc_safety)

    def test_machine_geometry_is_not_modified(self):
        profile = bs._load_profile(mp.CONFIG_V1_2)
        before = (profile.registry.fingerprint(),
                  ppe.machine_config_fingerprint(profile.fresh_machine()))
        ck = mt.MotionChecker(hp.HeadPositionEvaluator(profile, SETTINGS, NW))
        ck.check(*NW_SLIVER)
        ck.check(*NE_POCKET, rule=mt.POSE_LINEAR)
        after = (profile.registry.fingerprint(),
                 ppe.machine_config_fingerprint(profile.fresh_machine()))
        self.assertEqual(before, after)
        self.assertEqual((ck.machine.head.x, ck.machine.head.y), NW)

    def test_config_id_depends_on_rule_and_head(self):
        ident = bs.identity(self.profile)
        ids = {mt.transition_config_id(ident, SETTINGS, mt.TransitionSettings(rule=r), xy)
               for r in mt.RULES for xy in (NW, NE)}
        self.assertEqual(len(ids), 4)
        with self.assertRaises(mt.TransitionError):
            mt.TransitionSettings(rule='LINEAR_SOMETHING')


if __name__ == '__main__':
    unittest.main()
