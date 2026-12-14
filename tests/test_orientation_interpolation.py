"""TASK-MATH-15: slope-linear orientation interpolation against independent references."""

import math
from pathlib import Path
import sys
import unittest

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    import numpy as np
    from core.machine import machine_profiles as mp
    from core.machine import orientation_interpolation as oi

US = (0.0, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0)


def polar_normal(tilt_deg, azimuth_deg):
    """Independent spherical-coordinate reference (no slope involved)."""
    t, a = math.radians(tilt_deg), math.radians(azimuth_deg)
    return np.array([math.sin(t) * math.cos(a), math.sin(t) * math.sin(a), math.cos(t)])


def arc_angle(n0, n1):
    """Reference angle by arccos of the clipped dot product of unit vectors."""
    a, b = n0 / np.linalg.norm(n0), n1 / np.linalg.norm(n1)
    return math.acos(max(-1.0, min(1.0, float(np.dot(a, b)))))


def code(func, *args, **kw):
    try:
        func(*args, **kw)
    except oi.OrientationError as exc:
        return exc.code
    return None


class ConversionTest(unittest.TestCase):
    def test_level_tilted_and_live_convention(self):
        np.testing.assert_array_equal(oi.normal_to_slope((0.0, 0.0, 1.0)), [0.0, 0.0])
        self.assertEqual(oi.slope_to_angles((0.0, 0.0)), (0.0, 0.0))
        for tilt, az in ((30.0, 45.0), (5.0, 359.0), (12.0, 200.0), (0.5, 90.0)):
            g = oi.angles_to_slope(tilt, az)
            n = polar_normal(tilt, az)
            np.testing.assert_allclose(oi.slope_to_normal(g), n, atol=1e-15)
            np.testing.assert_allclose(oi.normal_to_slope(n), g, atol=1e-15)
            t, a = oi.slope_to_angles(g)
            self.assertAlmostEqual(t, tilt, places=12)
            self.assertAlmostEqual(a, az, places=10)
        for name in (mp.LEGACY, mp.CONFIG_V1_2):              # M14 convention, both profiles
            bed = mp.load_active_profile(name).machine.bed
            D = bed.points - bed.points.mean(axis=0)
            for tilt, az in ((0.0, 0.0), (4.0, 30.0), (9.0, 250.0)):
                g = oi.angles_to_slope(tilt, az)
                np.testing.assert_allclose(D @ g, bed._tilt_offsets(tilt, az), atol=1e-12)
                state = bed.inverse_kinematics(-40.0 if name != mp.LEGACY else 0.0, tilt, az)
                np.testing.assert_allclose(oi.normal_to_slope(state.normal), g, atol=1e-13)


class LawTest(unittest.TestCase):
    def test_identical_and_endpoints(self):
        g0 = oi.angles_to_slope(17.0, 123.0)
        for u in US:
            np.testing.assert_array_equal(oi.interpolate_slope(g0, g0, u), g0)
        g1 = oi.angles_to_slope(3.0, 300.0)
        np.testing.assert_array_equal(oi.interpolate_slope(g0, g1, 0.0), g0)
        np.testing.assert_array_equal(oi.interpolate_slope(g0, g1, 1.0), g1)
        for u in US:
            n = oi.slope_to_normal(oi.interpolate_slope(g0, g1, u))
            self.assertAlmostEqual(float(np.linalg.norm(n)), 1.0, places=15)
            back = oi.interpolate_slope(g1, g0, 1.0 - u)               # reversal
            np.testing.assert_allclose(back, oi.interpolate_slope(g0, g1, u), atol=1e-16)

    def test_horizontal_to_tilted(self):
        theta = 25.0
        g1 = oi.angles_to_slope(theta, 140.0)
        for u in US[1:]:
            t, a = oi.slope_to_angles(oi.interpolate_slope((0.0, 0.0), g1, u))
            self.assertAlmostEqual(t, math.degrees(math.atan(u * math.tan(math.radians(theta)))),
                                   places=12)                          # reference law
            self.assertAlmostEqual(a, 140.0, places=10)                # azimuth fixed

    def test_opposing_azimuths_through_level(self):
        theta = 10.0
        g0, g1 = oi.angles_to_slope(theta, 0.0), oi.angles_to_slope(theta, 180.0)
        mid = oi.interpolate_slope(g0, g1, 0.5)
        self.assertLess(float(np.linalg.norm(mid)), 1e-16)             # sin(pi) != 0 in float
        tilt_mid, az_mid = oi.slope_to_angles(mid)
        self.assertLess(tilt_mid, oi.POLAR_TILT_EPS_DEG)
        self.assertEqual(az_mid, 0.0)                                  # canonical report
        np.testing.assert_array_equal(oi.interpolate_slope(g0, -g0, 0.5), [0.0, 0.0])  # exact tie
        for u in US:
            t, _ = oi.slope_to_angles(oi.interpolate_slope(g0, g1, u))
            ref = math.degrees(math.atan(abs(1 - 2 * u) * math.tan(math.radians(theta))))
            self.assertAlmostEqual(t, ref, places=10)
        steps = np.linspace(0.45, 0.55, 101)                           # vector continuity
        normals = [oi.slope_to_normal(oi.interpolate_slope(g0, g1, float(u))) for u in steps]
        jumps = [np.linalg.norm(b - a) for a, b in zip(normals, normals[1:])]
        self.assertLess(max(jumps), 1.1 * min(jumps) + 1e-15)

    def test_wrap_359_to_1_short_crossing(self):
        theta = 20.0
        g0, g1 = oi.angles_to_slope(theta, 359.0), oi.angles_to_slope(theta, 1.0)
        omega = math.acos(math.cos(math.radians(theta)) ** 2
                          + math.sin(math.radians(theta)) ** 2 * math.cos(math.radians(2.0)))
        self.assertAlmostEqual(oi.angle_from_start(g0, g1, 1.0), omega, places=12)
        for u in US:
            _, a = oi.slope_to_angles(oi.interpolate_slope(g0, g1, u))
            self.assertLessEqual(min(a, 360.0 - a), 1.0 + 1e-9)       # never the long way

    def test_orthogonal_azimuths_trace_and_speed_law(self):
        theta = 40.0
        n0, n1 = polar_normal(theta, 0.0), polar_normal(theta, 90.0)
        g0, g1 = oi.normal_to_slope(n0), oi.normal_to_slope(n1)
        omega = arc_angle(n0, n1)
        self.assertAlmostEqual(omega, math.acos(math.cos(math.radians(theta)) ** 2), places=12)
        plane = np.cross(n0, n1)
        a = math.tan(math.radians(theta))
        alphas = []
        for u in US:
            n = oi.slope_to_normal(oi.interpolate_slope(g0, g1, u))
            self.assertLess(abs(float(np.dot(n, plane))), 1e-15)           # great circle
            norm_u = math.sqrt(a * a * ((1 - u) ** 2 + u * u) + 1)
            ref = math.acos((a * a * (1 - u) + 1) / (math.sqrt(a * a + 1) * norm_u))
            alphas.append(oi.angle_from_start(g0, g1, u))
            self.assertAlmostEqual(alphas[-1], ref, places=7)
            nl = (1 - u) * n0 + u * n1                                     # slicer nlerp
            self.assertLess(abs(float(np.dot(nl / np.linalg.norm(nl), plane))), 1e-15)
        self.assertEqual(alphas, sorted(alphas))                           # monotone angle
        self.assertAlmostEqual(alphas[3], omega / 2, places=12)            # symmetric midpoint
        self.assertGreater(abs(alphas[2] - omega / 4), 1e-3)               # ≠ SLERP u·Ω
        mid = oi.angular_speed(g0, g1, 0.5)
        end = oi.angular_speed(g0, g1, 0.0)
        self.assertGreater(mid, end)                                       # not constant speed
        h = 1e-6
        fd = (oi.angle_from_start(g0, g1, 0.5 + h) - oi.angle_from_start(g0, g1, 0.5 - h)) / (2 * h)
        self.assertAlmostEqual(fd, mid, places=7)

    def test_tilt_bound_near_zero_and_near_coincident(self):
        g0, g1 = oi.angles_to_slope(30.0, 10.0), oi.angles_to_slope(12.0, 250.0)
        for u in np.linspace(0.0, 1.0, 201):
            t, _ = oi.slope_to_angles(oi.interpolate_slope(g0, g1, float(u)))
            self.assertLessEqual(t, 30.0 + 1e-12)
        tiny = oi.angles_to_slope(1e-12, 77.0)
        self.assertEqual(oi.slope_to_angles(tiny), (oi.slope_to_angles(tiny)[0], 0.0))
        path = [oi.interpolate_slope(tiny, -tiny, float(u)) for u in np.linspace(0, 1, 11)]
        self.assertTrue(all(np.isfinite(p).all() for p in path))
        near = g0 + np.array([1e-15, -1e-15])
        values = [oi.angle_from_start(g0, near, u) for u in (0.0, 0.5, 1.0)]
        self.assertEqual(values[0], 0.0)
        self.assertLess(values[2], 1e-14)


class ContractTest(unittest.TestCase):
    def test_invalid_inputs(self):
        g = (0.1, 0.2)
        self.assertEqual(code(oi.normal_to_slope, (0.0, 0.0, 0.0)), 'ZERO_NORMAL')
        self.assertEqual(code(oi.normal_to_slope, (1.0, 0.0, 0.0)), 'UNSUPPORTED_HEMISPHERE')
        self.assertEqual(code(oi.normal_to_slope, (0.1, 0.2, -1.0)), 'UNSUPPORTED_HEMISPHERE')
        self.assertEqual(code(oi.normal_to_slope, (math.nan, 0.0, 1.0)), 'INVALID_INPUT')
        self.assertEqual(code(oi.normal_to_slope, (1.0, 0.0, 1e-320)), 'INVALID_INPUT')
        self.assertEqual(code(oi.normal_to_slope, (0.0, 1.0)), 'INVALID_INPUT')
        self.assertEqual(code(oi.normal_to_slope, polar_normal(35.0, 0.0), max_tilt_deg=30.0),
                         'OUT_OF_DOMAIN')
        for u in (-0.1, 1.1, math.nan, math.inf, True):
            self.assertIn(code(oi.interpolate_slope, g, g, u), ('OUT_OF_DOMAIN', 'INVALID_INPUT'))
        self.assertEqual(code(oi.interpolate_slope, (math.inf, 0.0), g, 0.5), 'INVALID_INPUT')
        self.assertEqual(code(oi.angles_to_slope, 90.0, 0.0), 'OUT_OF_DOMAIN')
        self.assertEqual(code(oi.angles_to_slope, -1.0, 0.0), 'OUT_OF_DOMAIN')
        self.assertEqual(code(oi.interpolate_normal, (0, 0, 1), (0, 0, -1), 0.5),
                         'UNSUPPORTED_HEMISPHERE')                         # antipode

    def test_machine_joint_linear_and_m14_rate(self):
        for name, h in ((mp.LEGACY, 0.0), (mp.CONFIG_V1_2, -40.0)):
            machine = mp.load_active_profile(name).machine
            bed = machine.bed
            z0 = bed.inverse_kinematics(h, 8.0, 20.0).actuators
            z1 = bed.inverse_kinematics(h, 8.0, 200.0).actuators       # opposite azimuth
            g0 = oi.normal_to_slope(bed.forward_kinematics(z0).normal)
            g1 = oi.normal_to_slope(bed.forward_kinematics(z1).normal)
            for u in US:                                              # executed JOINT_LINEAR
                n = bed.forward_kinematics(z0 + u * (z1 - z0)).normal
                np.testing.assert_allclose(oi.normal_to_slope(n), oi.interpolate_slope(g0, g1, u),
                                           atol=1e-13)
            p = (10.0, -5.0, 2.0)

            def q(u):
                g = oi.interpolate_slope(g0, g1, u)
                res = machine.apply_local_target(np.asarray(p), np.r_[g, 1.0], nozzle_z=h)
                return np.r_[machine.head.x, machine.head.y, res['motors']]
            for u in (0.25, 0.5, 0.8):
                rate, jac = oi.machine_orientation_rate(machine, p, g0, g1, u, h)
                fd = (q(u + 1e-6) - q(u - 1e-6)) / 2e-6
                np.testing.assert_allclose(rate, fd, atol=2e-6)       # mm per unit u
                self.assertEqual(jac.status_g, 'OK')


CHILD_CASES = ('ConversionTest', 'LawTest', 'ContractTest')


class ActiveOrientationInterpolationTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_orientation_interpolation(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveOrientationInterpolationTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveOrientationInterpolationTests, CHILD_CASES)
