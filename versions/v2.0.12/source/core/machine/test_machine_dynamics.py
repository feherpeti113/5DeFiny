"""STRAND-01: provisional machine dynamics kept apart from the validated geometry
(core.machine.machine_dynamics).

Expected values are the owner's STRAND-01 table and closed-form trapezoid times written out here;
the geometry binding is checked against the profile's own configuration hash.
"""
import json
import math
from pathlib import Path
import tempfile
import unittest

try:
    from . import machine_dynamics as md
    from . import machine_profiles as mp
except ImportError:  # unittest discovery from this directory
    import machine_dynamics as md
    import machine_profiles as mp

CONFIG = Path(__file__).resolve().parents[3] / 'config'
GEOMETRY_SHA256 = '2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668'


def write(folder, data, name='config-v1.2.json'):
    path = Path(folder) / name
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


class DynamicsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = mp.load_profile('config-v1.2')
        cls.raw = json.loads(md.dynamics_path('config-v1.2').read_text(encoding='utf-8'))

    def test_owner_values_are_loaded_and_provisional(self):
        d = md.load_dynamics(self.profile)
        self.assertEqual(d.xy_nominal_mm_s, (60.0, 120.0))
        self.assertEqual(d.xy_max_resultant_mm_s, 120.0)
        self.assertEqual((d.x_accel_mm_s2, d.y_accel_mm_s2), (18000.0, 12000.0))
        self.assertEqual(d.z_nominal_mm_s, (10.0, 25.0))
        self.assertEqual(d.z_max_mm_s, (25.0, 25.0, 25.0))
        self.assertEqual(d.z_accel_mm_s2, (2000.0, 2000.0, 2000.0))
        self.assertTrue(d.provisional)
        self.assertEqual(set(d.status.values()), {md.PROVISIONAL})
        record = d.to_json()
        self.assertEqual(record['contract'], md.CONTRACT)
        self.assertEqual(set(record['unknown']), {'jerk_mm_s3', 'extruder_volumetric_flow_mm3_s',
                                                  'controller_time_law'})
        self.assertEqual(d.sha256(), md.load_dynamics(self.profile).sha256())

    def test_dynamics_are_bound_to_the_unchanged_geometry(self):
        # the validated geometry file is the one the dynamics were written for, unchanged
        self.assertEqual(self.profile.config.sha256, GEOMETRY_SHA256)
        self.assertEqual(md.load_dynamics(self.profile).geometry_config_sha256, GEOMETRY_SHA256)
        self.assertEqual(md.dynamics_path('config-v1.2').parent, CONFIG / 'machine_dynamics')
        # a flat glob of config/*.json (the geometry files) does not see the dynamics
        self.assertNotIn('machine_dynamics', {p.parent.name for p in CONFIG.glob('*.json')})
        with tempfile.TemporaryDirectory() as tmp:
            other = write(tmp, {**self.raw, 'geometry_config_sha256': '0' * 64})
            with self.assertRaises(md.DynamicsError) as cm:
                md.load_dynamics(self.profile, path=other)
            self.assertEqual(cm.exception.code, 'GEOMETRY_CONFIG_MISMATCH')
            renamed = write(tmp, {**self.raw, 'machine_profile': 'legacy'}, 'x.json')
            with self.assertRaises(md.DynamicsError) as cm:
                md.load_dynamics(self.profile, path=renamed)
            self.assertEqual(cm.exception.code, 'MACHINE_PROFILE_MISMATCH')
            contract = write(tmp, {**self.raw, 'contract': 'OTHER'}, 'c.json')
            with self.assertRaises(md.DynamicsError) as cm:
                md.load_dynamics(self.profile, path=contract)
            self.assertEqual(cm.exception.code, 'CONTRACT_MISMATCH')
        with self.assertRaises(md.DynamicsError) as cm:
            md.load_dynamics(machine_profile='legacy')
        self.assertEqual(cm.exception.code, 'NO_DYNAMICS_FOR_PROFILE')

    def test_values_are_validated_and_overrides_recorded(self):
        d = md.load_dynamics(self.profile)
        faster = d.overridden(xy_max_resultant_mm_s=150.0)
        self.assertEqual(faster.xy_max_resultant_mm_s, 150.0)
        self.assertEqual(faster.status['xy_max_resultant_mm_s'], md.OVERRIDDEN)
        self.assertEqual({k for k, v in faster.status.items() if v == md.OVERRIDDEN},
                         {'xy_max_resultant_mm_s'})
        self.assertNotEqual(faster.sha256(), d.sha256())
        self.assertEqual(d.xy_max_resultant_mm_s, 120.0)               # the original stays
        for bad in ({'xy_max_resultant_mm_s': 100.0},                  # nominal 120 > max
                    {'z_max_mm_s': (25.0, 20.0, 25.0)},                # nominal 25 > max
                    {'x_accel_mm_s2': 0.0}, {'y_accel_mm_s2': math.nan},
                    {'z_accel_mm_s2': (2000.0, 2000.0)}):
            with self.assertRaises(md.DynamicsError):
                d.overridden(**bad)
        with self.assertRaises(md.DynamicsError) as cm:
            d.overridden(jerk_mm_s3=1.0)
        self.assertEqual(cm.exception.code, 'UNKNOWN_FIELD')

    def test_trapezoid_closed_form(self):
        self.assertAlmostEqual(md.trapezoid_time_s(10.0, 25.0, 2000.0), 10 / 25 + 25 / 2000,
                               delta=1e-15)
        # v²/a = 0.3125 mm ≥ 0.1 mm: never reaches the speed, a triangle
        self.assertAlmostEqual(md.trapezoid_time_s(0.1, 25.0, 2000.0),
                               2 * math.sqrt(0.1 / 2000), delta=1e-15)
        self.assertEqual(md.trapezoid_time_s(0.0, 25.0, 2000.0), 0.0)
        self.assertEqual(md.trapezoid_time_s(-10.0, 25.0, 2000.0),
                         md.trapezoid_time_s(10.0, 25.0, 2000.0))

    def test_joint_linear_estimate_takes_the_slowest_axis(self):
        d = md.load_dynamics(self.profile)
        at = (210.0, 210.0, 50.0, 50.0, 50.0)
        z = md.joint_linear_time_s(at, (210.0, 210.0, 60.0, 60.0, 60.0), d)
        self.assertAlmostEqual(z['time_s'], 10 / 25 + 25 / 2000, delta=1e-12)
        self.assertEqual(z['limiting'], {'speed': 'Z1', 'acceleration': 'Z1'})
        self.assertEqual((z['status'], z['time_law'], z['provisional']),
                         (md.ESTIMATE, md.TIME_LAW, True))
        x = md.joint_linear_time_s(at, (310.0, 210.0, 50.0, 50.0, 50.0), d)
        self.assertAlmostEqual(x['time_s'], 100 / 120 + 120 / 18000, delta=1e-12)
        y = md.joint_linear_time_s(at, (210.0, 310.0, 50.0, 50.0, 50.0), d)
        self.assertAlmostEqual(y['time_s'], 100 / 120 + 120 / 12000, delta=1e-12)
        # 60 + 80 → 100 mm resultant: u' ≤ 120/100, u'' ≤ min(18000/60, 12000/80) = 150
        xy = md.joint_linear_time_s(at, (270.0, 290.0, 50.0, 50.0, 50.0), d)
        self.assertAlmostEqual(xy['time_s'], 1 / 1.2 + 1.2 / 150, delta=1e-12)
        self.assertEqual(xy['limiting'], {'speed': 'XY', 'acceleration': 'Y'})
        # one actuator of three: the plate tilts, Z2 alone sets the time
        tilt = md.joint_linear_time_s(at, (210.0, 210.0, 50.0, 55.0, 50.0), d)
        self.assertAlmostEqual(tilt['time_s'], md.trapezoid_time_s(5.0, 25.0, 2000.0),
                               delta=1e-12)
        self.assertEqual(md.joint_linear_time_s(at, at, d)['time_s'], 0.0)
        with self.assertRaises(md.DynamicsError):
            md.joint_linear_time_s(at, (210.0, math.inf, 50.0, 50.0, 50.0), d)
        with self.assertRaises(md.DynamicsError):
            md.joint_linear_time_s(at[:4], at, d)


if __name__ == '__main__':
    unittest.main()
