"""TASK-MATH-14: analytic FiveAxis Jacobians against the live kinematics (both profiles)."""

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
    from core.machine import kinematic_jacobian as kj
    from core.machine import kinematics
    from core.machine import machine_profiles as mp

POSES = (((0.0, 0.0, 0.0), 0.5, 0.0), ((0.0, 0.0, 0.0), 0.5, 180.0),
         ((10.0, -5.0, 2.0), 5.0, 30.0), ((-20.0, 15.0, 0.0), 12.0, 200.0),
         ((5.0, 5.0, 1.0), 3.0, 270.0))
NOZZLE = {'legacy': 0.0, 'config-v1.2': -40.0}
CENTER_Z = {'legacy': 1.0, 'config-v1.2': -40.0}    # keeps Z inside each profile's limits


def live_q(machine, p, g, nozzle):
    """The live map: apply_local_target(p, normal = (g, 1), nozzle) → (X, Y, Z1, Z2, Z3)."""
    result = machine.apply_local_target(np.asarray(p, float), np.array([g[0], g[1], 1.0]),
                                        nozzle_z=nozzle)
    return np.r_[machine.head.x, machine.head.y, result['motors']]


def central(func, u, step):
    u = np.asarray(u, float)
    cols = []
    for j in range(len(u)):
        e = np.zeros(len(u))
        e[j] = step
        cols.append((func(u + e) - func(u - e)) / (2 * step))
    return np.column_stack(cols)


class Profiles:
    @classmethod
    def setUpClass(cls):
        cls.machines = {name: mp.load_active_profile(name).machine
                        for name in (mp.LEGACY, mp.CONFIG_V1_2)}


class StructureTest(Profiles, unittest.TestCase):
    def test_flat_pose_vertical_and_xy(self):
        for name, machine in self.machines.items():
            J = kj.machine_jacobian(machine, (0.0, 0.0, 0.0), 0.0, 0.0, NOZZLE[name])
            self.assertEqual(J.domain, kj.INTERIOR)
            np.testing.assert_allclose(J.jacobian_g[:, :3],
                                       [[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 1], [0, 0, 1]],
                                       atol=1e-12)                 # level plate: B = I
            np.testing.assert_array_equal(J.dq_dnozzle, [0, 0, -1, -1, -1])
            bed = kj.bed_jacobian(machine.bed, 0.0, 0.0, 0.0)
            np.testing.assert_array_equal(bed.jacobian_g[:, 0], [-1.0, -1.0, -1.0])
            q = lambda z: machine.bed.inverse_kinematics(z, 0.0, 0.0).actuators  # noqa: E731
            np.testing.assert_allclose((q(1.0) - q(-1.0)) / 2.0, [-1, -1, -1], atol=1e-12)
            np.testing.assert_allclose(J.inverse_g[:3, :2], [[1, 0], [0, 1], [0, 0]],
                                       atol=1e-12)                 # head X/Y move p only

    def test_actuator_differences_sign_frame_order(self):
        """Z = D g + s·1  ⇒  ∂(Zᵢ − Zⱼ)/∂g = (xyᵢ − xyⱼ) exactly (down-positive Z)."""
        for name, machine in self.machines.items():
            xy = machine.bed.points
            for p, tilt, rot in POSES:
                J = kj.machine_jacobian(machine, p, tilt, rot, NOZZLE[name])
                for i, j in ((0, 1), (1, 2), (2, 0)):
                    np.testing.assert_allclose(J.jacobian_g[2 + i, 3:] - J.jacobian_g[2 + j, 3:],
                                               xy[i] - xy[j], atol=1e-10)
                    np.testing.assert_allclose(J.jacobian_g[2 + i, :3], J.jacobian_g[2 + j, :3],
                                               atol=0.0)
            J = kj.machine_jacobian(machine, (0, 0, 0), 0.0, 0.0, NOZZLE[name])
            tilt_x = J.jacobian_pose[2:, 3]                        # tilt toward +X (φ = 0)
            self.assertGreater(tilt_x[1] - tilt_x[0], 0.0)         # +X carriage goes down
            self.assertAlmostEqual(tilt_x[1] - tilt_x[0], (xy[1, 0] - xy[0, 0]) * math.pi / 180,
                                   places=12)

    def test_profile_dependence(self):
        a = kj.machine_jacobian(self.machines['legacy'], (0, 0, 0), 5.0, 30.0, 0.0)
        b = kj.machine_jacobian(self.machines['config-v1.2'], (0, 0, 0), 5.0, 30.0, -40.0)
        self.assertGreater(np.max(np.abs(a.jacobian_g - b.jacobian_g)), 1.0)


class ReferenceTest(Profiles, unittest.TestCase):
    def test_central_differences_step_sweep(self):
        for name, machine in self.machines.items():
            for p, tilt, rot in POSES:
                J = kj.machine_jacobian(machine, p, tilt, rot, NOZZLE[name])
                u = np.r_[p, J.gradient]
                f = lambda v: live_q(machine, v[:3], v[3:], NOZZLE[name])  # noqa: E731
                errors = [np.max(np.abs(central(f, u, s) - J.jacobian_g))
                          for s in (1e-3, 1e-4, 1e-5, 1e-6)]
                self.assertLess(min(errors), 1e-7, (name, p, tilt, rot, errors))
                self.assertLess(errors[1], errors[0])               # truncation regime
                bed = kj.bed_jacobian(machine.bed, CENTER_Z[name], tilt, rot)
                g = lambda v: machine.bed.inverse_kinematics(*v).actuators  # noqa: E731
                fd = central(g, (CENTER_Z[name], tilt, rot), 1e-5)
                np.testing.assert_allclose(fd, bed.jacobian_pose, atol=1e-7)
                np.testing.assert_allclose(fd[:, 1:] * 180 / math.pi,        # per radian
                                           bed.jacobian_pose[:, 1:] * 180 / math.pi, atol=1e-5)

    def test_directional_derivative_and_linearisation(self):
        machine = self.machines['config-v1.2']
        J = kj.machine_jacobian(machine, (10.0, -5.0, 2.0), 5.0, 30.0, -40.0)
        u = np.r_[(10.0, -5.0, 2.0), J.gradient]
        v = np.array([0.3, -0.7, 0.2, 0.004, -0.003])
        q0 = live_q(machine, u[:3], u[3:], -40.0)
        ratios = []
        for eps in (1.0, 0.1, 0.01):
            step = u + eps * v
            rest = live_q(machine, step[:3], step[3:], -40.0) - q0 - eps * (J.jacobian_g @ v)
            ratios.append(np.max(np.abs(rest)) / eps ** 2)
        self.assertLess(max(ratios) / min(ratios), 1.5)             # O(eps²) remainder

    def test_forward_jacobian_and_composition(self):
        for name, machine in self.machines.items():
            bed = machine.bed
            for p, tilt, rot in POSES:
                B = kj.bed_jacobian(bed, CENTER_Z[name], tilt, rot)
                np.testing.assert_allclose(B.forward[2:] @ B.jacobian_g, np.eye(3), atol=1e-12)
                np.testing.assert_allclose(B.inverse_pose @ B.jacobian_pose, np.eye(3),
                                           atol=1e-9)

                def fk(z):
                    state = bed.forward_kinematics(z)
                    n = state.normal
                    return np.r_[state.reference_point_world, n[:2] / n[2]]
                fd = central(fk, B.actuators, 1e-5)
                np.testing.assert_allclose(fd, B.forward, atol=1e-8)
                M = kj.machine_jacobian(machine, p, tilt, rot, NOZZLE[name])
                np.testing.assert_allclose(M.inverse_g @ M.jacobian_g, np.eye(5), atol=1e-12)
                np.testing.assert_allclose(M.inverse_pose @ M.jacobian_pose, np.eye(5), atol=1e-9)


class ContractTest(Profiles, unittest.TestCase):
    def test_polar_degeneracy_and_conditioning(self):
        machine = self.machines['legacy']
        flat = kj.machine_jacobian(machine, (5.0, 0.0, 0.0), 0.0, 77.0, 0.0)
        self.assertEqual((flat.status_pose, flat.status_g), (kj.POLAR_DEGENERATE, kj.OK))
        self.assertIsNone(flat.inverse_pose)
        np.testing.assert_array_equal(flat.jacobian_pose[:, 4], np.zeros(5))
        self.assertEqual(flat.singular_values_pose[-1], 0.0)
        f = lambda v: live_q(machine, v[:3], v[3:], 0.0)  # noqa: E731
        fd = central(f, np.r_[5.0, 0.0, 0.0, 0.0, 0.0], 1e-5)     # g = 0 is interior in g
        np.testing.assert_allclose(fd, flat.jacobian_g, atol=1e-7)
        conds = [kj.machine_jacobian(machine, (0, 0, 0), t, 0.0, 0.0).cond_pose
                 for t in (1e-1, 1e-3, 1e-5)]
        self.assertGreater(conds[1] / conds[0], 50)                # ∝ 1/tan θ
        self.assertGreater(conds[2] / conds[1], 50)
        tiny = kj.machine_jacobian(machine, (0, 0, 0), 1e-5, 0.0, 0.0, cond_limit=1e5)
        self.assertEqual(tiny.status_pose, kj.ILL_CONDITIONED)
        self.assertIsNone(tiny.inverse_pose)
        self.assertEqual(kj.machine_jacobian(machine, (0, 0, 0), 1e-12, 0.0).status_pose,
                         kj.POLAR_DEGENERATE)

    def test_invalid_unreachable_and_boundary(self):
        legacy, config = self.machines['legacy'], self.machines['config-v1.2']
        for args in (((0, 0, math.nan), 1.0, 0.0), ((0, 0), 1.0, 0.0), ((0, 0, 0), -1.0, 0.0),
                     ((0, 0, 0), 90.0, 0.0), ((0, 0, 0), 1.0, math.inf), ((0, 0, 0), True, 0.0)):
            with self.assertRaises(kj.JacobianError) as ctx:
                kj.machine_jacobian(legacy, *args)
            self.assertEqual(ctx.exception.code, 'INVALID_INPUT')
        cases = ((config, (0, 0, 0), 31.0, 0.0, -40.0),              # tilt > enforced 30°
                 (config, (0, 0, 0), 0.0, 0.0, 15.0),                # Z = 5 mm below 7 mm
                 (legacy, (0, 0, 0), 0.0, 0.0, -400.0),              # Z above 300 mm
                 (legacy, (300, 0, 0), 0.0, 0.0, 0.0))               # X outside workspace
        for machine, p, tilt, rot, h in cases:
            with self.assertRaises(kj.JacobianError) as ctx:
                kj.machine_jacobian(machine, p, tilt, rot, h)
            self.assertEqual(ctx.exception.code, 'UNREACHABLE', (p, tilt, h))
        bed = config.bed
        lower, _ = bed.actuator_limits
        z = kj.bed_jacobian(bed, -40.0, 4.0, 10.0).actuators
        edge = kj.bed_jacobian(bed, -40.0 + float(min(z) - lower), 4.0, 10.0)   # min Z = lower
        self.assertEqual(edge.domain, kj.ON_LIMIT_BOUNDARY)
        reversed_rays = kinematics.TriPointBed(
            mechanical_geometry=kinematics.MechanicalGeometry(rail_angles_deg=(150.0, 30.0, -90.0)))
        with self.assertRaises(kj.JacobianError) as ctx:
            kj.bed_jacobian(reversed_rays, 0.0, 1.0, 0.0)
        self.assertEqual(ctx.exception.code, 'UNSUPPORTED_MODEL')

    def test_enclosure_and_model_match(self):
        for name, machine in self.machines.items():
            J = kj.machine_jacobian(machine, (10.0, -5.0, 2.0), 5.0, 30.0, NOZZLE[name])
            self.assertLess(J.enclosure_width, 1e-10)
            self.assertLess(J.model_mismatch_mm, 1e-11)
            self.assertEqual(J.to_json()['physical_status'], 'NOT_QUALIFIED')


CHILD_CASES = ('StructureTest', 'ReferenceTest', 'ContractTest')


class ActiveKinematicJacobianTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_kinematic_jacobian(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveKinematicJacobianTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveKinematicJacobianTests, CHILD_CASES)
