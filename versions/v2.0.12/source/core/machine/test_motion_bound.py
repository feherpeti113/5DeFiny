"""TASK-02.7.6A.1: proven geometric bound (GEOM_BOUND_V2) for continuous bed moves."""
import math
import unittest
from fractions import Fraction

import numpy as np

try:
    from . import boundary_search as bs
    from . import head_position_search as hp
    from . import machine_profiles as mp
    from . import motion_bound as mb
    from . import motion_transition as mt
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import head_position_search as hp
    import machine_profiles as mp
    import motion_bound as mb
    import motion_transition as mt

SETTINGS = bs.SearchSettings(z_range=(-22.999999999999996, 137.0))
NW, NE, N, SW = (30.0, 390.0), (390.0, 390.0), (210.0, 390.0), (30.0, 30.0)
NW_SLIVER = ((215.0, 25.0, 73.0), (220.0, 25.0, 73.0))         # NW azimuth 43:50:48
NE_POCKET = ((270.0, 26.5, 75.0), (275.0, 26.5, 75.0))         # NE azimuth 54:53:49
SW_TIE = ((175.0, 0.0, -5.0), (175.0, 0.5, -5.0))              # SW tilt 35:0:9 (5.000 mm start)
N_BUDGET = ((270.0, 11.5, 35.0), (275.0, 11.5, 35.0))          # N POSE azimuth 54:23:29


class IntervalArithmeticTest(unittest.TestCase):
    def test_primitives_enclose_the_exact_result(self):
        rng = np.random.default_rng(3)
        for _ in range(500):
            x, y = (float(v) for v in rng.normal(0, 50, 2))
            X, Y = mb.Iv(x), mb.Iv(y)
            exact = {'+': Fraction(x) + Fraction(y), '-': Fraction(x) - Fraction(y),
                     '*': Fraction(x) * Fraction(y), '/': Fraction(x) / Fraction(y)}
            got = {'+': X + Y, '-': X - Y, '*': X * Y, '/': X / Y}
            for op, iv in got.items():
                self.assertLessEqual(Fraction(float(iv.lo)), exact[op], op)
                self.assertGreaterEqual(Fraction(float(iv.hi)), exact[op], op)
            r = mb.Iv(abs(x)).sqrt()
            self.assertLessEqual(Fraction(float(r.lo)) ** 2, Fraction(abs(x)))
            self.assertGreaterEqual(Fraction(float(r.hi)) ** 2, Fraction(abs(x)))

    def test_trig_and_division_guards(self):
        rng = np.random.default_rng(5)
        lo = rng.uniform(-7, 7, 200)
        hi = lo + rng.uniform(0, 0.5, 200)
        X = mb.Iv(lo, hi)
        c, s = mb.iv_cos(X), mb.iv_sin(X)
        for k in range(200):
            for x in np.linspace(lo[k], hi[k], 9):
                self.assertTrue(c.lo[k] <= math.cos(x) <= c.hi[k])
                self.assertTrue(s.lo[k] <= math.sin(x) <= s.hi[k])
        T = mb.iv_tan(mb.Iv([0.0], [math.radians(30.5)]))
        self.assertLessEqual(T.lo[0], 0.0)
        self.assertGreaterEqual(T.hi[0], math.tan(math.radians(30.5)))
        with self.assertRaises(mb.BoundError):
            mb.Iv(1.0) / mb.Iv(-1.0, 1.0)


class CertifiedBoundTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = bs._load_profile(mp.CONFIG_V1_2)
        cls.ev = {xy: hp.HeadPositionEvaluator(cls.profile, SETTINGS, xy)
                  for xy in (NW, NE, N, SW)}
        cls.ck = {xy: mb.CertifiedMotionChecker(ev) for xy, ev in cls.ev.items()}

    def test_enclosure_contains_the_float_fk(self):
        ck = self.ck[NW]
        rng = np.random.default_rng(11)
        n = 0
        while n < 40:
            pose = (rng.uniform(0, 360), rng.uniform(0, 30), rng.uniform(-23, 137))
            m, _ = ck.pose_motors(*pose)
            if m is None:
                continue
            outside, width = mb.fk_point_error(ck, m, ck.model)
            self.assertEqual(outside, 0.0)
            self.assertLess(width, 1e-9)
            n += 1

    def test_speed_bound_dominates_measured_speed(self):
        ck = self.ck[NW]
        for rule in mt.RULES:
            for start, end in (NW_SLIVER, ((137.0, 20.0, 120.0), (137.0, 20.5, 120.0)),
                               ((45.0, 20.0, 100.0), (45.0, 20.0, 102.0))):
                at, info = ck.path(start, end, rule)
                prof = mb.speed_profile(ck.model, mb.path_spec(ck, start, end, rule, info))
                n = 256
                pts = np.array([at(k / n).corners for k in range(n + 1)])
                step = np.linalg.norm(np.diff(pts, axis=0), axis=2).max(axis=1) * n
                piece = (np.arange(n) * prof.pieces) // n
                self.assertTrue(np.all(step <= prof.V[piece]), rule)
                seg = np.linalg.norm(np.diff(pts, axis=0), axis=2)
                cum = np.vstack((np.zeros(8), np.cumsum(seg, axis=0)))
                ab = (cum.max(axis=1) + (cum[-1] - cum).max(axis=1)).max()
                self.assertLessEqual(ab, prof.total())
                chord = np.linalg.norm(pts[-1] - pts[0], axis=1).max()
                self.assertLess(prof.total(), 1.05 * chord + 1e-9)   # here tighter than V1

    def test_special_states(self):
        ck = self.ck[NW]
        for rule in mt.RULES:
            # 0° tilt: an azimuth move does not move the plate
            p = mb.path_spec(ck, (10.0, 0.0, 41.0), (15.0, 0.0, 41.0), rule)
            self.assertLess(mb.speed_profile(ck.model, p).total(), 1e-12)  # trig widening only
            # a Z move is a pure translation by 2 mm
            p = mb.path_spec(ck, (45.0, 20.0, 100.0), (45.0, 20.0, 102.0), rule)
            self.assertAlmostEqual(mb.speed_profile(ck.model, p).total(), 2.0, delta=1e-8)
            # up to the 30° tilt limit
            p = mb.path_spec(ck, (90.0, 29.5, 100.0), (90.0, 30.0, 100.0), rule)
            self.assertGreater(mb.speed_profile(ck.model, p).total(), 0.0)

    def test_separation_never_exceeds_the_distance(self):
        ck = self.ck[N]
        rng = np.random.default_rng(13)
        n = 0
        while n < 25:
            pose = (rng.uniform(0, 360), rng.uniform(0, 30), rng.uniform(-23, 137))
            m, _ = ck.pose_motors(*pose)
            if m is None:
                continue
            plate = mt.BoxData(ck.plate_box(ck.bed.forward_kinematics(np.array(m))))
            spec = mb.PathSpec(mt.JOINT_LINEAR, m0=tuple(m))
            for _, _, boxes in ck.partners:
                for b in boxes:
                    lb = mb.separation_lower_bound(ck.model, spec, 0.0, 0.0, b.corners,
                                                   b.box.axes, pieces=1)
                    self.assertLessEqual(lb, mt.box_distance_fast(b, plate) + 1e-9)
            n += 1

    def test_tie_start_is_certified_by_separation(self):
        for rule in mt.RULES:
            ck = mb.CertifiedMotionChecker(self.ev[SW], mt.TransitionSettings(rule=rule))
            old = mt.MotionChecker(self.ev[SW], mt.TransitionSettings(rule=rule))
            self.assertEqual(old.check(*SW_TIE, rule)['status'], mt.UNRESOLVED)
            r = ck.check(*SW_TIE, rule)
            self.assertEqual(r['status'], mt.NO_DETECTED_VIOLATION, rule)
            self.assertTrue(r['flags'] & mb.F_SEPARATION)
            self.assertTrue(r['flags'] & mt.F_TIE)
            self.assertGreaterEqual(r['bound_lb_mm'], -1e-6)

    def test_budget_edge_and_known_violation(self):
        ck = mb.CertifiedMotionChecker(self.ev[N], mt.TransitionSettings(rule=mt.POSE_LINEAR))
        r = ck.check(*N_BUDGET, mt.POSE_LINEAR)
        self.assertEqual(r['status'], mt.NO_DETECTED_VIOLATION)
        self.assertGreaterEqual(r['bound_lb_mm'], -1e-6)
        for rule in mt.RULES:
            ck = mb.CertifiedMotionChecker(self.ev[NW], mt.TransitionSettings(rule=rule))
            r = ck.check(*NW_SLIVER, rule)
            self.assertEqual(r['status'], mt.CLEARANCE_VIOLATION, rule)
            self.assertLess(r['min_slack_mm'], -0.6)

    def test_actuator_pocket_rule_dependence_is_kept(self):
        ck = self.ck[NE]
        lo, _ = ck.bed.actuator_limits
        K = mb.kinematic_enclosure(ck.model, mb.path_spec(ck, *NE_POCKET, mt.POSE_LINEAR))
        self.assertLess(K['motor_hi'][:, 2].min(), lo)          # proven below 7 mm (Z3)
        K = mb.kinematic_enclosure(ck.model, mb.path_spec(ck, *NE_POCKET, mt.JOINT_LINEAR))
        self.assertGreaterEqual(K['motor_lo'].min(), lo)        # convex combination of the ends

    def test_bound_is_independent_of_the_empirical_factor(self):
        a = mb.CertifiedMotionChecker(self.ev[NW], mt.TransitionSettings(arc_safety=1.0))
        b = mb.CertifiedMotionChecker(self.ev[NW], mt.TransitionSettings(arc_safety=3.0))
        ra, rb = a.check(*NW_SLIVER), b.check(*NW_SLIVER)
        for k in ('status', 'flags', 'samples', 'min_slack_mm', 'bound_lb_mm', 'worst_u'):
            self.assertEqual(ra[k], rb[k], k)
        self.assertEqual(ra['bound_version'], mb.BOUND_VERSION)
        self.assertIn(ra['status'], mt.STATUSES)
        self.assertNotIn('SAFE', mt.STATUSES)


if __name__ == '__main__':
    unittest.main()
