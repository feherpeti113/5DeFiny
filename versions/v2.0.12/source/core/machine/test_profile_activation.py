"""GUI-PROFILE-01: one validated machine profile feeds every subsystem.

Covers profile validation (no silent fallback to built-in limits), the motion
limits summary, the v1.2 values (Z min +7, joint offset 20 mm) and that the
legacy profile, its fingerprints and the old configuration stay unchanged.
"""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

try:
    from . import machine_config as mc
    from . import machine_profiles as mp
    from . import path_point_evaluator as ppe
    from .calibration import calibration_mesh, generate_calibration_path
    from .calibration_sweep import run_calibration_sweep
    from .path_point_evaluator import normal_from_angles as normal
except ImportError:  # unittest discovery from this directory
    import machine_config as mc
    import machine_profiles as mp
    import path_point_evaluator as ppe
    from calibration import calibration_mesh, generate_calibration_path
    from calibration_sweep import run_calibration_sweep
    from path_point_evaluator import normal_from_angles as normal

LEGACY_WORLD_FINGERPRINT = '6d8f4e74d4bd442fc3f5'
LEGACY_MACHINE_FINGERPRINT = '15270318703e483673b9'


def v12_data():
    return copy.deepcopy(mc.load_machine_config(mc.CONFIG_V1_2_PATH).data)


def profile_from(data):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'cfg.json'
        path.write_text(json.dumps(data), encoding='utf-8')
        return mp.validate_profile(mp.config_profile(path))


class LegacyProfileTests(unittest.TestCase):
    def test_legacy_limits_and_fingerprints_are_unchanged(self):
        profile = mp.load_active_profile(mp.LEGACY)
        limits = mp.motion_limits(profile)
        self.assertEqual(limits['actuator_mm'], (-50.0, 300.0))
        self.assertEqual((limits['workspace_x_mm'], limits['workspace_y_mm']),
                         ((0.0, 400.0), (0.0, 400.0)))
        self.assertEqual((limits['max_tilt_deg'], limits['max_tilt_enforced']), (45.0, False))
        self.assertEqual(limits['plate_top_above_joints_mm'], 0.0)
        self.assertEqual(ppe.machine_config_fingerprint(profile.machine),
                         LEGACY_MACHINE_FINGERPRINT)
        self.assertEqual(ppe.world_fingerprint(profile.world), LEGACY_WORLD_FINGERPRINT)
        np.testing.assert_array_equal(profile.machine.bed.motors, np.zeros(3))

    def test_old_schema_1_1_config_still_loads_unchanged(self):
        config = mc.load_machine_config(mc.DEFAULT_CONFIG_PATH)
        self.assertEqual(config.schema_version, '1.1')
        self.assertEqual(config.sha256,
                         hashlib.sha256(Path(mc.DEFAULT_CONFIG_PATH).read_bytes()).hexdigest())


class ConfigV12ProfileTests(unittest.TestCase):
    def setUp(self):
        self.profile = mp.load_active_profile(mp.CONFIG_V1_2)

    def test_v1_2_limits_come_from_the_configuration(self):
        limits = mp.motion_limits(self.profile)
        self.assertEqual(limits['actuator_mm'], (7.0, 300.0))
        self.assertEqual(limits['plate_top_above_joints_mm'], 20.0)
        self.assertEqual((limits['workspace_x_mm'], limits['workspace_y_mm']),
                         ((0.0, 420.0), (0.0, 420.0)))
        self.assertEqual((limits['max_tilt_deg'], limits['max_tilt_enforced']), (30.0, True))
        data = self.profile.config.data
        self.assertEqual(data['z_actuators']['limits_mm'], {'min': 7.0, 'max': 300.0})
        self.assertIn('+7', data['z_actuators']['limits_mm_source'])
        self.assertEqual(data['bed']['plate_top_above_ball_joint_center_mm'], 20.0)

    def test_home_pose_is_the_level_plate_at_the_tip_and_inside_the_limits(self):
        machine = self.profile.machine
        np.testing.assert_allclose(machine.bed.motors, (20.0, 20.0, 20.0))
        top = machine.build_plate_transform().local_to_world((0.0, 0.0, 0.0))
        self.assertAlmostEqual(float(self.profile.model_to_world(top)[2]), 0.0, places=9)
        self.assertEqual(mp.home_actuator_mm(self.profile.config.data), 20.0)

    def test_fresh_machines_share_the_profile_fingerprint(self):
        reference = ppe.machine_config_fingerprint(self.profile.machine)
        self.assertNotEqual(reference, LEGACY_MACHINE_FINGERPRINT)
        self.assertEqual(ppe.machine_config_fingerprint(self.profile.fresh_machine()), reference)
        self.assertEqual(ppe.machine_config_fingerprint(copy.deepcopy(self.profile.machine)),
                         reference)

    def test_limits_are_enforced_for_moves_targets_and_sweeps(self):
        machine = self.profile.fresh_machine()
        with self.assertRaisesRegex(ValueError, '7.0..300.0'):
            machine.bed.set_actuators([6.9, 20.0, 20.0])
        with self.assertRaisesRegex(ValueError, '7.0..300.0'):
            machine.bed.set_actuators([20.0, 20.0, 300.1])
        np.testing.assert_allclose(machine.bed.motors, (20.0, 20.0, 20.0))
        with self.assertRaisesRegex(ValueError, '7.0..300.0'):
            machine.apply_local_target((0.0, 0.0, 0.0), normal(10.0, 90.0))
        np.testing.assert_allclose(machine.bed.motors, (20.0, 20.0, 20.0))  # rolled back
        path = generate_calibration_path(calibration_mesh(), layer_height=50.0, spacing_mm=50.0,
                                         max_tilt_deg=20.0, tilt_step_deg=10.0,
                                         azimuth_step_deg=120.0)
        result = run_calibration_sweep(path, machine)
        self.assertGreater(result['status_counts'].get('ACTUATOR_LIMIT', 0), 0)
        np.testing.assert_allclose(machine.bed.motors, (20.0, 20.0, 20.0))


class InvalidProfileTests(unittest.TestCase):
    def assert_rejected(self, data, pattern):
        with self.assertRaisesRegex(mp.ProfileError, pattern):
            profile_from(data)

    def test_missing_actuator_limits_are_rejected(self):
        data = v12_data()
        del data['z_actuators']['limits_mm']
        self.assert_rejected(data, 'limits_mm')

    def test_missing_workspace_limits_are_rejected(self):
        data = v12_data()
        del data['corexy']['x_limits_mm']
        self.assert_rejected(data, 'x_limits_mm')

    def test_non_numeric_or_reversed_limits_are_rejected(self):
        for bad in ({'min': 'low', 'max': 300.0}, {'min': 300.0, 'max': 7.0},
                    {'min': 7.0, 'max': float('inf')}):
            data = v12_data()
            data['z_actuators']['limits_mm'] = bad
            self.assert_rejected(data, 'limits_mm')

    def test_limits_outside_the_simulator_range_are_not_clipped_silently(self):
        data = v12_data()
        data['z_actuators']['limits_mm']['min'] = -60.0
        self.assert_rejected(data, 'csendes levágás')

    def test_home_pose_outside_the_limits_is_rejected(self):
        data = v12_data()
        data['z_actuators']['limits_mm']['min'] = 25.0    # home is 20
        self.assert_rejected(data, 'kiinduló helyzet')

    def test_unknown_or_unreadable_profiles_raise_profile_error(self):
        with self.assertRaises(mp.ProfileError):
            mp.load_active_profile('nincs-ilyen')
        with self.assertRaises(mp.ProfileError):
            mp.load_active_profile(mp.CONFIG_V1_2, path=Path('/nonexistent/cfg.json'))

    def test_a_machine_that_drifted_from_its_configuration_is_rejected(self):
        profile = mp.load_active_profile(mp.CONFIG_V1_2)
        profile.machine.bed.actuator_min = -13.0
        with self.assertRaisesRegex(mp.ProfileError, 'konfiguráció'):
            mp.validate_profile(profile)
        profile = mp.load_active_profile(mp.CONFIG_V1_2)
        profile.machine.bed.plate_top_above_joints_mm = 0.0
        with self.assertRaisesRegex(mp.ProfileError, 'eltolás'):
            mp.validate_profile(profile)

    def test_a_profile_clipped_by_built_in_limits_is_rejected(self):
        profile = mp.load_active_profile(mp.LEGACY)
        profile.machine.bed.actuator_min = -80.0           # would be clipped to -50
        with self.assertRaisesRegex(mp.ProfileError, 'csendben'):
            mp.validate_profile(profile)


if __name__ == '__main__':
    unittest.main()


class SharedProfileServiceTests(unittest.TestCase):
    """TASK-02.4.4: one selection rule and one identity for every module."""

    def test_selection_order_is_argument_environment_config_v1_2(self):
        # EXFIX-01: the default is config-v1.2; legacy only when named (argument or env).
        env = {mp.PROFILE_ENV: mp.CONFIG_V1_2}
        self.assertEqual(mp.resolve_profile_name('legacy', env), 'legacy')
        self.assertEqual(mp.resolve_profile_name(None, env), mp.CONFIG_V1_2)
        self.assertEqual(mp.resolve_profile_name(None, {mp.PROFILE_ENV: mp.LEGACY}), mp.LEGACY)
        self.assertEqual(mp.resolve_profile_name(None, {}), mp.CONFIG_V1_2)
        self.assertEqual(mp.resolve_profile_name(None, {mp.PROFILE_ENV: ''}), '')  # → rejected
        self.assertEqual(mp.PROFILE_ENV, 'FIVEAXIS_MACHINE_PROFILE')

    def test_copies_share_the_configuration_identity(self):
        profile = mp.load_active_profile(mp.CONFIG_V1_2)
        reference = mp.profile_identity(profile)
        for machine in (profile.fresh_machine(), copy.deepcopy(profile.machine)):
            self.assertEqual(mp.profile_identity(profile, machine), reference)
        again = mp.profile_identity(mp.load_active_profile(mp.CONFIG_V1_2))
        self.assertEqual(again, reference)
        self.assertTrue(reference['profile_config_id'].startswith('mcfg-'))
        self.assertEqual(reference['config_sha256'], profile.config.sha256)

    def test_a_diverging_machine_copy_is_flagged(self):
        profile = mp.load_active_profile(mp.CONFIG_V1_2)
        machine = profile.fresh_machine()
        machine.bed.actuator_min = 10.0
        identity = mp.profile_identity(profile, machine)
        self.assertFalse(identity['matches_profile'])
        self.assertNotEqual(identity['machine_fingerprint'],
                            identity['profile_machine_fingerprint'])

    def test_report_contains_identity_limits_and_collision_setup(self):
        report = mp.profile_report(mp.load_active_profile(mp.CONFIG_V1_2))
        for key in ('machine_profile', 'profile_config_id', 'config_sha256',
                    'machine_fingerprint', 'world_fingerprint', 'actuator_limits_mm',
                    'workspace_x_mm', 'workspace_y_mm', 'plate_top_above_joints_mm',
                    'max_tilt_deg', 'collision_parts', 'collision_geometry_coverage'):
            self.assertIn(key, report)
        self.assertEqual(report['actuator_limits_mm'], [7.0, 300.0])
        legacy = mp.profile_report(mp.load_active_profile(mp.LEGACY))
        self.assertIsNone(legacy['config_sha256'])
        self.assertEqual(legacy['machine_fingerprint'], LEGACY_MACHINE_FINGERPRINT)
