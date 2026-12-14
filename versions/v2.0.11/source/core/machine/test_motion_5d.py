"""TASK-02.7.6B – continuous simultaneous 5-axis motion validation (motion_5d)."""
import math
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np

try:
    from . import motion_5d as m5
    from . import motion_5d_bound as m5b
    from . import motion_bound as mb
    from . import motion_transition as mt
    from . import head_position_search as hp
    from . import boundary_search as bs
except ImportError:  # unittest discovery from this directory
    import motion_5d as m5
    import motion_5d_bound as m5b
    import motion_bound as mb
    import motion_transition as mt
    import head_position_search as hp
    import boundary_search as bs

NDV = m5.NO_DETECTED_VIOLATION
ENG = None


def setUpModule():
    global ENG
    ENG = m5.Motion5DEngine()


def seg(q0, q1, rule=m5.JOINT_LINEAR_5D, **kw):
    return ENG.segment(q0, q1, rule, **kw)


def dense_min_slack(engine, segment, n=257):
    """Uniform dense sampling of the rule's own path (test oracle, not a proof)."""
    at, _, _ = engine._path(segment, exact=True)
    vals = [at(k / (n - 1)) for k in range(n)]
    return min(s.slack for s in vals if s.slack is not None)


class BaselineTest(unittest.TestCase):
    def test_geometry_decision_a(self):
        b = ENG.baseline
        self.assertTrue(b['passed'], b['checks'])
        self.assertEqual(b['beam']['axis'], 'x')
        self.assertEqual(b['beam']['travel_axis'], 'y')
        self.assertEqual(b['beam']['head_offset_mm'], -10.0)
        for rec in b['placements']:
            self.assertAlmostEqual(rec['beam_y_center'], rec['head_xy'][1] + 10.0, places=9)
            self.assertEqual(rec['beam_x_span'], [0.0, 420.0])
        self.assertIn('SUPERSEDED', ' '.join(dir(m5)))
        self.assertEqual(sorted(b['missing_geometry']),
                         ['frame_posts', 'telescope_1', 'telescope_2', 'telescope_3',
                          'z_carriage_1', 'z_carriage_2', 'z_carriage_3'])

    def test_bodies_follow_registry(self):
        for q in [(0, 0, 20, 20, 20), (420, 420, 30, 40, 50), (37.5, 311.25, 60, 45, 30)]:
            self.assertLess(ENG.placement_deviation(q), 1e-8)

    def test_pairs_cover_required_moving_pairs(self):
        groups = {p.group for p in ENG.pairs}
        for g in ('HEAD_TO_BED', 'BEAM_TO_BED', 'BED_TO_FRAME', 'HEAD_TO_FRAME',
                  'BEAM_TO_FRAME'):
            self.assertIn(g, groups)
        reasons = {tuple(e['pair']): e['reason'] for e in ENG.excluded}
        self.assertEqual(reasons[('build_plate', 'nozzle')], 'PLANNED_CONTACT')
        self.assertEqual(reasons[('corexy_beam', 'head_cover')], 'STRUCTURAL_CONNECTION')
        # the planned nozzle contact is no exemption for the other head parts
        bed_pairs = {(p.a, p.b) for p in ENG.groups['HEAD_TO_BED']}
        self.assertEqual(bed_pairs, {('build_plate', 'head_cover'),
                                     ('build_plate', 'heater_block')})

    def test_blocked_baseline_never_passes(self):
        eng = m5.Motion5DEngine(ENG.profile)
        eng.blocked = True
        r = eng.evaluate(eng.segment((100, 100, 60, 60, 60), (120, 100, 60, 60, 60)))
        self.assertEqual(r.status, m5.UNRESOLVED)
        self.assertIn('GEOMETRY_BASELINE_BLOCKED', r.flags)


class SegmentTest(unittest.TestCase):
    def test_state_at_and_identity(self):
        s = seg((10, 20, 30, 40, 50), (30, 60, 20, 40, 80))
        self.assertEqual(s.state_at(0.0), s.q0)
        self.assertEqual(s.state_at(1.0), s.q1)
        np.testing.assert_allclose(s.state_at(0.25), (15, 30, 27.5, 40, 57.5))
        self.assertEqual(s.segment_id, seg((10, 20, 30, 40, 50), (30, 60, 20, 40, 80)).segment_id)
        self.assertNotEqual(s.segment_id, s.reversed().segment_id)
        self.assertEqual(s.machine_fingerprint, m5.EXPECTED_FINGERPRINT)
        with self.assertRaises(m5.Motion5DError):
            s.state_at(1.5)
        p = seg((100, 100, 60, 60, 60), (120, 100, 60, 70, 60), m5.POSE_LINEAR_5D)
        np.testing.assert_allclose(p.state_at(0.0, ENG)[2:], p.q0[2:], atol=1e-9)

    def test_invalid_input(self):
        r = ENG.evaluate(seg((math.nan, 0, 20, 20, 20), (0, 0, 20, 20, 20)))
        self.assertEqual(r.status, m5.INVALID_SEGMENT)
        s = replace(seg((0, 0, 20, 20, 20), (10, 0, 20, 20, 20)), machine_fingerprint='x')
        r = ENG.evaluate(s)
        self.assertEqual(r.status, m5.INVALID_SEGMENT)
        self.assertIn('PROFILE_MISMATCH', r.flags)
        r = ENG.evaluate(seg((0, 0, 20, 20, 20), (10, 0, 20, 20, 20), 'SPLINE'))
        self.assertEqual(r.status, m5.INVALID_SEGMENT)


class AxisStageTest(unittest.TestCase):
    def test_x_only_beam_does_not_move(self):
        s = seg((20, 200, 60, 60, 60), (400, 200, 60, 60, 60))
        r = ENG.evaluate(s)
        self.assertEqual(r.status, NDV)
        self.assertNotIn('PLATE_MOVES', r.flags)
        for u in (0.0, 0.3, 1.0):
            b = ENG.bodies_at(s.state_at(u))['corexy_beam'][0]
            self.assertAlmostEqual(0.5 * (b[:, 1].min() + b[:, 1].max()), 210.0, places=9)
        # the tightest pair (nozzle–beam) keeps its distance along X: the beam is fixed in X
        z = ENG.evaluate(seg(s.q0, s.q0))
        self.assertEqual(r.critical_pair, 'nozzle|corexy_beam')
        self.assertAlmostEqual(r.observed_min_distance_mm, z.observed_min_distance_mm, places=9)

    def test_y_only_beam_follows_head(self):
        s = seg((200, 20, 60, 60, 60), (200, 400, 60, 60, 60))
        r = ENG.evaluate(s)
        self.assertEqual(r.status, NDV)
        for u in (0.0, 0.5, 1.0):
            q = s.state_at(u)
            b = ENG.bodies_at(q)['corexy_beam'][0]
            self.assertAlmostEqual(0.5 * (b[:, 1].min() + b[:, 1].max()), q[1] + 10.0, places=9)
            self.assertLess(ENG.placement_deviation(q), 1e-8)

    def test_z_only_matches_task_02_7_6a1(self):
        for head, m0, m1 in [((210, 210), (20, 20, 20), (30, 40, 50)),
                             ((390, 390), (60, 45, 30), (40, 60, 80)),
                             ((30, 30), (16, 16, 16), (12, 14, 18))]:
            ev = hp.HeadPositionEvaluator(ENG.profile, bs.SearchSettings(), head)
            ck = mb.CertifiedMotionChecker(ev)
            r5 = ENG.evaluate(seg(head + m0, head + m1))
            poses = []
            for m in (m0, m1):
                st = ck.bed.forward_kinematics(np.array(m, float))
                zw = float(ENG.profile.model_to_world(np.array([st.reference_point_world]))[0, 2])
                poses.append((st.rotation_deg, st.tilt_deg, zw))
            r1 = ck.check(*poses)
            self.assertEqual(r5.certificates['GEOMETRY_OK'] is True,
                             r1['status'] == mt.NO_DETECTED_VIOLATION)
            self.assertAlmostEqual(r5.observed_min_slack_mm, r1['min_slack_mm'], places=7)


class SimultaneousTest(unittest.TestCase):
    def test_hidden_interior_violation(self):
        # both end states keep the clearance, the level plate in the middle does not
        s = seg((30, 200, 20, 8, 14), (390, 200, 8, 20, 14))
        for q in (s.q0, s.q1):
            self.assertEqual(ENG.evaluate(seg(q, q)).status, NDV)
        r = ENG.evaluate(s)
        self.assertEqual(r.status, m5.CLEARANCE_VIOLATION)
        self.assertIn('INTERIOR_DIP', r.flags)
        self.assertTrue(0.2 < r.critical_u < 0.8)
        self.assertLess(r.observed_min_slack_mm, -0.9)
        self.assertEqual(r.certificates['GEOMETRY_OK'], False)
        self.assertIs(r.certificates['ACTUATOR_OK'], True)

    def test_compliant_move_is_certified_and_sound(self):
        s = seg((100, 100, 60, 60, 60), (300, 250, 80, 70, 90))
        r = ENG.evaluate(s)
        self.assertEqual(r.status, NDV)
        self.assertTrue(all(v is True for v in r.certificates.values()))
        self.assertIsNotNone(r.certified_slack_lb_mm)
        self.assertLessEqual(r.certified_slack_lb_mm, r.observed_min_slack_mm)
        self.assertGreaterEqual(dense_min_slack(ENG, s), r.certified_slack_lb_mm - 1e-9)
        self.assertEqual(r.qualification, 'NOT_QUALIFIED')

    def test_limits(self):
        self.assertEqual(ENG.evaluate(seg((100, 100, 60, 60, 60), (100, 100, 6.5, 60, 60)))
                         .status, m5.ACTUATOR_LIMIT)
        self.assertEqual(ENG.evaluate(seg((100, 100, 60, 60, 60), (430, 100, 60, 60, 60)))
                         .status, m5.AXIS_LIMIT)
        r = ENG.evaluate(seg((100, 100, 60, 60, 60), (100, 100, 20, 250, 60)))
        self.assertEqual(r.status, m5.MECHANICAL_LIMIT)
        self.assertIs(r.certificates['MECHANICS_OK'], False)

    def test_zero_length_reversed_and_tie(self):
        z = ENG.evaluate(seg((210, 210, 20, 20, 20), (210, 210, 20, 20, 20)))
        self.assertEqual(z.status, NDV)
        self.assertIn('ZERO_LENGTH', z.flags)
        s = seg((50, 60, 40, 50, 30), (340, 300, 25, 20, 45))
        a, b = ENG.evaluate(s), ENG.evaluate(s.reversed())
        self.assertEqual(a.status, b.status)
        self.assertAlmostEqual(a.observed_min_slack_mm, b.observed_min_slack_mm, places=9)
        t = ENG.evaluate(seg((100, 200, 15, 15, 15), (300, 200, 15, 15, 15)))   # exactly 5 mm
        self.assertEqual(t.status, NDV)
        self.assertIn('TIE', t.flags)
        self.assertIn('SEPARATION_CERTIFICATE', t.flags)

    def test_pose_rule_kept_separate(self):
        q0, q1 = (210, 210, 30, 40, 50), (150, 250, 60, 45, 30)   # opposite tilt directions
        j = ENG.evaluate(seg(q0, q1))
        p = ENG.evaluate(seg(q0, q1, m5.POSE_LINEAR_5D))
        self.assertEqual((j.rule, p.rule), (m5.JOINT_LINEAR_5D, m5.POSE_LINEAR_5D))
        self.assertEqual(p.status, m5.UNRESOLVED)
        self.assertIn('POSE_AMBIGUOUS', p.flags)
        self.assertNotEqual(j.status, m5.INVALID_SEGMENT)
        q = ENG.evaluate(seg((100, 100, 60, 60, 60), (300, 250, 80, 70, 90), m5.POSE_LINEAR_5D))
        self.assertEqual(q.status, NDV)
        self.assertTrue(all(v is True for v in q.certificates.values()))

    def test_missing_geometry_strict_mode(self):
        r = ENG.evaluate(seg((100, 100, 60, 60, 60), (120, 100, 60, 60, 60)))
        self.assertIn('MISSING_GEOMETRY_EXCLUDED', r.flags)
        self.assertEqual(len(r.unchecked_components), 7)
        strict = m5.Motion5DEngine(ENG.profile, m5.Motion5DSettings(strict_missing_geometry=True))
        r = strict.evaluate(strict.segment((100, 100, 60, 60, 60), (120, 100, 60, 60, 60)))
        self.assertEqual(r.status, m5.UNRESOLVED)
        self.assertIn('UNKNOWN_PART', r.flags)


class BoundTest(unittest.TestCase):
    def test_relative_speed(self):
        self.assertEqual(m5b.pair_speed_const('TRANSLATING', (3, 4, 0), 'TRANSLATING',
                                              (0, 4, 0)), m5b.speed_upper((3, 0, 0)))
        self.assertGreaterEqual(m5b.speed_upper((3, 4, 0)), 5.0)
        self.assertLess(m5b.speed_upper((3, 4, 0)), 5.0 + 1e-12)
        self.assertEqual(m5b.pair_travel(None, False, 0.0, 0.2, 0.7), 0.0)

    def test_two_moving_boxes_separation(self):
        # unit cubes, A moves +x by 4, B moves −x by 4 → gap 10 − 8 = 2 at u = 1
        ca = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
        cb = ca + np.array([11.0, 0, 0])
        h, duals = m5b.piece_duals(0.0, 1.0)
        fa = m5b.translating_frames(ca, np.eye(3), (4, 0, 0), duals, 'A')
        fb = m5b.translating_frames(cb, np.eye(3), (-4, 0, 0), duals, 'B')
        lb = m5b.separation_lower_bound(fa, fb, h)
        self.assertLessEqual(lb, 2.0 + 1e-12)
        self.assertGreater(lb, 2.0 - 1e-9)

    def test_lipschitz_needs_whole_interval(self):
        # two end slacks of 1 mm with 4 mm of travel cannot close: (1 + 1 − 4) / 2 < 0
        self.assertLess(m5b.lipschitz_lower(1.0, 1.0, 4.0), 0)
        self.assertAlmostEqual(m5b.lipschitz_lower(3.0, 3.0, 4.0), 1.0 - 1e-9)


class ApiTest(unittest.TestCase):
    def test_api_has_no_side_effects_and_no_gui_db_klipper(self):
        code = ('import sys; sys.path.insert(0, "."); '
                'from core.machine import motion_5d as m5; '
                's = m5.engine_for().segment((100,100,60,60,60),(120,110,61,60,59)); '
                'r = m5.evaluate_motion_5d(s); '
                'bad = [m for m in sys.modules if m.startswith(("PySide6", "core.ui", '
                '"core.learning")) or "klipper" in m]; '
                'print(r.status, len(bad))')
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            before = sorted(os.listdir(tmp))
            out = subprocess.run([sys.executable, '-c', code], cwd=str(root), capture_output=True,
                                 text=True, env={**os.environ, 'TMPDIR': tmp}, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(out.stdout.split(), ['NO_DETECTED_VIOLATION', '0'])
            self.assertEqual(sorted(os.listdir(tmp)), before)

    def test_evaluation_record(self):
        r = m5.evaluate_motion_5d(seg((100, 100, 60, 60, 60), (120, 110, 61, 60, 59)), engine=ENG)
        d = r.to_json()
        for k in ('status', 'certificates', 'flags', 'segment_id', 'rule', 'identity', 'method',
                  'observed_min_distance_mm', 'certified_slack_lb_mm', 'critical_u',
                  'critical_pair', 'actuator_margins_mm', 'intervals_checked',
                  'unresolved_intervals', 'runtime_s'):
            self.assertIn(k, d)
        self.assertEqual(r.identity['machine_fingerprint'], m5.EXPECTED_FINGERPRINT)
        self.assertEqual(r.method['engine_sha256'], m5.engine_sha256())
        self.assertEqual(set(r.certificates), set(m5.CERTIFICATES))
        self.assertEqual(r.controller_execution, 'NOT_ESTABLISHED')
        c = r.certificate()
        self.assertLess(len(str(c)), 800)


if __name__ == '__main__':
    unittest.main()
