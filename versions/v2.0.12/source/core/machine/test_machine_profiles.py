"""TASK-02.2: config-v1.2 profile – kinematics, frames and collisions aligned;
the legacy profile and its results stay unchanged."""
import json
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np

try:
    from .calibration import calibration_mesh, generate_calibration_path
    from .calibration_sweep import run_calibration_sweep
    from .collision import CollisionWorld
    from .kinematics import MachineSimulator
    from . import machine_config as mc
    from . import machine_geometry as mg
    from . import machine_profiles as mp
    from . import path_point_evaluator as ppe
except ImportError:  # unittest discovery from this directory
    from calibration import calibration_mesh, generate_calibration_path
    from calibration_sweep import run_calibration_sweep
    from collision import CollisionWorld
    from kinematics import MachineSimulator
    import machine_config as mc
    import machine_geometry as mg
    import machine_profiles as mp
    import path_point_evaluator as ppe

LEGACY_WORLD_FINGERPRINT = '6d8f4e74d4bd442fc3f5'
LEGACY_MACHINE_FINGERPRINT = '15270318703e483673b9'


def normal(tilt, azimuth):
    t, a = math.radians(tilt), math.radians(azimuth)
    return (math.sin(t) * math.cos(a), math.sin(t) * math.sin(a), math.cos(t))


def contacts_between(report, a, b):
    return [c for c in report.contacts if {c.object_a, c.object_b} == {a, b}]


class LegacyProfileTests(unittest.TestCase):
    def test_explicit_legacy_profile_is_unchanged(self):
        # EXFIX-01: legacy is no longer the default; selected by name it is unchanged.
        profile = mp.load_profile(mp.LEGACY)
        self.assertEqual(profile.name, mp.LEGACY)
        machine = profile.machine
        np.testing.assert_array_equal(machine.bed.points,
                                      [[-8.0, 80.0], [416.0, 80.0], [200.0, 420.0]])
        self.assertEqual((machine.workspace_x, machine.workspace_y), ((0.0, 400.0), (0.0, 400.0)))
        self.assertEqual(machine.bed.actuator_limits, (-50.0, 300.0))
        self.assertEqual(machine.bed.level_plate_center_xy, (200.0, 200.0))
        self.assertIsNone(profile.world.component_geometry)
        self.assertEqual(ppe.world_fingerprint(profile.world), LEGACY_WORLD_FINGERPRINT)
        self.assertEqual(ppe.machine_config_fingerprint(machine), LEGACY_MACHINE_FINGERPRINT)
        np.testing.assert_array_equal(profile.model_to_world([[1.0, 2.0, 3.0]]),
                                      [[1.0, 2.0, 3.0]])

    def test_legacy_fast_sweep_results_are_unchanged(self):
        path = generate_calibration_path(calibration_mesh(), layer_height=25.0, spacing_mm=25.0,
                                         max_tilt_deg=20.0, tilt_step_deg=10.0,
                                         azimuth_step_deg=60.0)
        result = run_calibration_sweep(path, mp.legacy_profile().machine)
        self.assertEqual(result['status_counts'], {'KINEMATIC_OK': 1147, 'ACTUATOR_LIMIT': 153})


class ConfigKinematicsTests(unittest.TestCase):
    def setUp(self):
        self.profile = mp.config_profile()
        self.machine = self.profile.machine

    def test_machine_matches_the_configuration(self):
        machine = self.machine
        np.testing.assert_array_equal(machine.bed.points, [[0, 0], [400, 0], [200, 360]])
        self.assertEqual((machine.workspace_x, machine.workspace_y), ((0.0, 420.0), (0.0, 420.0)))
        self.assertEqual(machine.bed.actuator_limits, (7.0, 300.0))   # TASK-02.3 / GUI profile
        self.assertEqual((machine.bed.platform_width, machine.bed.platform_depth), (400.0, 400.0))
        self.assertNotEqual(ppe.machine_config_fingerprint(machine), LEGACY_MACHINE_FINGERPRINT)

    def test_level_home_pose_has_the_plate_centre_at_210_210_and_rays_to_it(self):
        # The profile starts at its home pose: joints at world Z 20, so the level
        # plate top (20 mm above the joints) is at the tip (model Z 0).
        np.testing.assert_allclose(self.machine.bed.motors, (20.0, 20.0, 20.0))
        state = self.machine.bed.forward_kinematics()
        np.testing.assert_allclose(state.reference_point_world, (210.0, 210.0, 0.0), atol=1e-9)
        np.testing.assert_allclose(state.slider_joints_world[:, 2], -20.0, atol=1e-12)
        np.testing.assert_allclose(state.basis, np.eye(3), atol=1e-12)
        self.assertAlmostEqual(state.tilt_deg, 0.0, places=12)
        directions = self.machine.bed.rail_directions()
        for joint, direction in zip(state.slider_joints_world, directions):
            towards = joint[:2] - state.reference_point_world[:2]
            np.testing.assert_allclose(towards / np.linalg.norm(towards), direction, atol=1e-12)
        self.assertNotEqual(sorted(np.round(np.diff(sorted(
            self.machine.bed.mechanical_geometry.rail_angles_deg)), 3)), [120.0, 120.0])

    def test_z_readings_are_the_joint_positions_even_with_an_old_offset_field(self):
        data = mc.load_machine_config(mc.CONFIG_V1_2_PATH).data
        data['z_actuators']['ball_joint_center_z_offset_from_carriage_reference_mm'] = 20.0
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'machine.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            profile = mp.config_profile(path)
        machine = profile.fresh_machine()
        joint_z = np.array([10.0, 20.0, 30.0])
        machine.bed.set_actuators(joint_z)
        state = machine.forward_kinematics()
        np.testing.assert_allclose(profile.model_to_world(state.slider_joints_world)[:, 2], joint_z)
        frames = mg.group_frames(machine)
        for group, joint in zip(mg.Z_CARRIAGE, state.slider_joints_world):
            np.testing.assert_allclose(frames[group].matrix[:3, 3], joint)

    def test_thirty_degree_limit_applies_to_joint_readings_and_requested_poses(self):
        self.assertEqual(self.machine.bed.max_tilt, 30.0)
        at_limit = (10.0, 10.0, 10.0 + 360 * math.tan(math.radians(30)))
        self.assertAlmostEqual(self.machine.forward_kinematics(at_limit).tilt_deg, 30.0)
        above_limit = (10.0, 10.0, 10.0 + 360 * math.tan(math.radians(31)))
        with self.assertRaisesRegex(ValueError, '30°'):
            self.machine.bed.set_actuators(above_limit)
        with self.assertRaisesRegex(ValueError, '30°'):
            self.machine.inverse_kinematics(-120.0, 31.0, 90.0)
        np.testing.assert_array_equal(self.machine.bed.motors, np.full(3, 20.0))

    def test_calibration_sweep_rejects_requested_tilts_above_thirty_degrees(self):
        path = generate_calibration_path(calibration_mesh(), layer_height=100.0, spacing_mm=100.0,
                                         min_tilt_deg=31.0, max_tilt_deg=31.0,
                                         tilt_step_deg=1.0, azimuth_step_deg=120.0)
        result = run_calibration_sweep(path, self.machine)
        self.assertEqual(result['status_counts'], {'UNREACHABLE': len(path.targets)})
        self.assertIn('30°', result['first_failure']['error'])

    def test_tilted_target_is_reached_and_telescopes_stay_in_the_plate_plane(self):
        machine = self.profile.fresh_machine()
        # TASK-02.3: Z min is -13, so 3° is used here (10° at the centre is unreachable).
        machine.apply_local_target((0.0, 0.0, 1.0), normal(3.0, 90.0))
        state = machine.bed.forward_kinematics()
        self.assertAlmostEqual(state.tilt_deg, 3.0, places=6)
        np.testing.assert_allclose(machine.nozzle_position(),
                                   machine.build_plate_transform().local_to_world((0, 0, 1)),
                                   atol=1e-9)
        frames = mg.group_frames(machine)
        for group in mg.TELESCOPE:
            self.assertAlmostEqual(float(frames[group].matrix[:3, 0] @ state.normal), 0.0,
                                   places=9)
        dofs = mg.MachineGeometryRegistry.degrees_of_freedom(machine)
        self.assertNotAlmostEqual(dofs[mg.BED]['center_y']['value'], 210.0, places=1)
        self.assertEqual(dofs[mg.BED]['yaw_deg']['validation'], mg.DOF_UNKNOWN)

    def test_measured_z_minimum_limits_the_tilt_at_the_plate_centre(self):
        # Z min +7 (joint) = the measured highest level plate top (world -13):
        # ~3.54° towards 90° at the plate centre.
        machine = self.profile.fresh_machine()
        self.assertEqual(machine.bed.actuator_limits, (7.0, 300.0))
        machine.apply_local_target((0.0, 0.0, 0.0), normal(3.5, 90.0))
        with self.assertRaisesRegex(ValueError, '7.0..300.0'):
            machine.apply_local_target((0.0, 0.0, 0.0), normal(3.6, 90.0))
        with self.assertRaisesRegex(ValueError, '7.0..300.0'):
            machine.bed.set_actuators([6.9, 6.9, 6.9])
        machine.bed.set_actuators([7.0, 7.0, 7.0])

    def test_joint_offset_is_applied_along_the_plate_normal(self):
        machine = self.profile.fresh_machine()
        self.assertEqual(machine.bed.plate_top_above_joints_mm, 20.0)
        for tilt, azimuth in ((0.0, 0.0), (3.0, 90.0), (6.0, 210.0), (2.0, 45.0)):
            machine.apply_local_target((0.0, 0.0, 0.0), normal(tilt, azimuth))
            state = machine.bed.forward_kinematics()
            # Plate top lies 20 mm from every joint centre, measured along the normal...
            heights = (state.reference_point_world - state.slider_joints_world) @ state.normal
            np.testing.assert_allclose(heights, 20.0, atol=1e-9)
            # ...not as a constant world-Z shift (the joint plane centre is offset in XY).
            joint_plane = state.reference_point_world - 20.0 * state.normal
            np.testing.assert_allclose(
                (state.slider_joints_world - joint_plane) @ state.normal, 0.0, atol=1e-9)
            if tilt:
                self.assertGreater(np.linalg.norm(
                    state.reference_point_world[:2] - joint_plane[:2]), 0.1)
            # plane()/z_at() describe the plate top, not the joint plane.
            x, y, z = state.reference_point_world
            self.assertAlmostEqual(machine.bed.z_at(x, y), z, places=9)
            # Actuator readings stay the joint Z (world, +Z down).
            np.testing.assert_allclose(self.profile.model_to_world(
                state.slider_joints_world)[:, 2], machine.bed.motors, atol=1e-9)

    def test_level_plate_top_is_the_joint_z_minus_20_mm(self):
        machine = self.profile.fresh_machine()
        for q in (7.0, 20.0, 20.5, 300.0):
            machine.bed.set_actuators([q, q, q])
            top = machine.build_plate_transform().local_to_world((0.0, 0.0, 0.0))
            self.assertAlmostEqual(float(self.profile.model_to_world(top)[2]), q - 20.0)
        items = {i.key: i for i in self.profile.items}
        self.assertEqual(items['bed.plate_top_above_ball_joint_center_mm'].outcome, mc.MATCHES)

    def test_legacy_bed_has_no_joint_offset(self):
        self.assertEqual(MachineSimulator().bed.plate_top_above_joints_mm, 0.0)

    def test_fast_sweep_runs_on_the_profile_without_moving_it(self):
        path = generate_calibration_path(calibration_mesh(), layer_height=50.0, spacing_mm=50.0,
                                         max_tilt_deg=10.0, tilt_step_deg=10.0,
                                         azimuth_step_deg=120.0)
        before = self.machine.bed.motors.copy()
        result = run_calibration_sweep(path, self.machine)
        self.assertEqual(result['processed_points'], len(path.targets))
        np.testing.assert_array_equal(self.machine.bed.motors, before)


class FrameConventionTests(unittest.TestCase):
    def test_world_z_is_down_and_round_trips(self):
        profile = mp.config_profile(nozzle_tip_world_z_mm=0.0)
        head_bottom_model = (210.0, 210.0, 10.0)              # 10 mm above the tip
        world = profile.model_to_world(head_bottom_model)
        self.assertEqual(world[2], -10.0)                      # up = negative world Z
        # Config relation: tip_z = head_bottom_z + 10 (world Z positive down).
        self.assertEqual(0.0, world[2] + 10.0)
        np.testing.assert_allclose(profile.world_to_model(world), head_bottom_model)
        shifted = mp.config_profile(nozzle_tip_world_z_mm=12.5)
        self.assertEqual(shifted.model_to_world((0, 0, 0))[2], 12.5)

    def test_absolute_world_z_needs_the_nozzle_tip(self):
        profile = mp.config_profile(nozzle_tip_world_z_mm=None)
        with self.assertRaises(ValueError):
            profile.model_to_world((0.0, 0.0, 0.0))
        with self.assertRaises(ValueError):
            profile.world_to_model((0.0, 0.0, -50.0))


class LoggedMovementTests(unittest.TestCase):
    """The nozzle tip world Z is derived from the latest logged movement."""

    def test_default_profile_uses_the_derived_tip_height(self):
        profile = mp.config_profile()
        self.assertEqual(profile.nozzle_tip_world_z_mm, 0.0)
        source = profile.config.data['head']['nozzle_tip_world_z_source']
        self.assertTrue(source.startswith('DERIVED'))
        self.assertEqual(profile.registry.get('corexy_beam').status, mg.APPROXIMATE)

    def test_logged_fast_cube_movement_is_reproduced_in_both_profiles(self):
        # fastcube-20261121T124317Z-1aedbe22, seq 0: local (-50, -50, 0.5), 0° tilt
        # → Z1 = Z2 = Z3 = 0.5 mm, head (150, 150, 0.0) in the legacy profile.
        legacy = MachineSimulator()
        legacy.apply_local_target((-50.0, -50.0, 0.5), (0.0, 0.0, 1.0))
        np.testing.assert_allclose(legacy.bed.motors, (0.5, 0.5, 0.5), atol=1e-12)
        self.assertEqual(legacy.head.z, 0.0)
        np.testing.assert_allclose((legacy.head.x, legacy.head.y), (150.0, 150.0))
        # Same movement in config-v1.2: the bed top's world Z (+Z down) equals the
        # actuator value, and at actuator 0 it is the nozzle tip's world Z (0).
        # TASK-02.3: the joints are 20 mm below the plate top, so the same target
        # needs joint Z = 20.5 (was 0.5 while the surface was the joint plane).
        profile = mp.config_profile()
        machine = profile.fresh_machine()
        machine.apply_local_target((-50.0, -50.0, 0.5), (0.0, 0.0, 1.0))
        np.testing.assert_allclose(machine.bed.motors, (20.5, 20.5, 20.5), atol=1e-12)
        top = machine.build_plate_transform().local_to_world((-50.0, -50.0, 0.0))
        self.assertAlmostEqual(float(profile.model_to_world(top)[2]), 0.5, places=12)
        machine.bed.set_actuators([20.0, 20.0, 20.0])
        top = machine.build_plate_transform().local_to_world((0.0, 0.0, 0.0))
        self.assertAlmostEqual(float(profile.model_to_world(top)[2]), 0.0, places=12)


class GantryTests(unittest.TestCase):
    def test_gantry_is_not_placed_without_the_nozzle_tip_world_z(self):
        profile = mp.config_profile(nozzle_tip_world_z_mm=None)
        outcome = {i.key: i for i in profile.items}['gantry.bounding_box_mm']
        self.assertEqual(outcome.outcome, mc.STORED)
        self.assertIn('fúvókacsúcs', outcome.detail)
        self.assertEqual(profile.registry.get('corexy_beam').status, mg.MISSING)
        self.assertIn('corexy_beam', dict(profile.registry.check(profile.machine).unchecked))
        self.assertEqual(ppe.geometry_coverage(profile.world)['gantry'], mg.MISSING)

    def test_gantry_spans_x_moves_with_head_y_and_sits_at_world_z_minus_50(self):
        profile = mp.config_profile(nozzle_tip_world_z_mm=0.0)
        machine, registry = profile.machine, profile.registry
        spec = registry.get('corexy_beam')
        self.assertEqual((spec.status, spec.beam_axis), (mg.APPROXIMATE, 'x'))
        machine.set_head_xy(30.0, 100.0)
        vertices = registry.world_vertices(machine, 'corexy_beam')
        # 2026-11-24: beam centre line = head Y + 10 (head 10 mm towards −Y).
        np.testing.assert_allclose(vertices.min(axis=0), (0.0, 100.0, 50.0))
        np.testing.assert_allclose(vertices.max(axis=0), (420.0, 120.0, 70.0))
        world = profile.model_to_world(vertices)
        self.assertAlmostEqual(world[:, 2].max(), -50.0)     # bottom face (Z down)
        self.assertAlmostEqual(world[:, 2].min(), -70.0)
        machine.set_head_xy(390.0, 100.0)                    # X travel: bridge stays
        np.testing.assert_allclose(registry.world_vertices(machine, 'corexy_beam'), vertices)
        machine.set_head_xy(390.0, 300.0)                    # Y travel: bridge follows
        np.testing.assert_allclose(registry.world_vertices(machine, 'corexy_beam')[:, 1],
                                   vertices[:, 1] + 200.0)

    def test_level_plate_cannot_reach_the_bridge_within_the_measured_z_limit(self):
        # TASK-02.3: Z min -13 (was -50, where the plate met the bridge bottom at
        # world Z -50). Highest level plate is 37 mm below the bridge.
        profile = mp.config_profile(nozzle_tip_world_z_mm=0.0)
        machine = profile.machine
        machine.set_head_xy(30.0, 210.0)       # bridge over the plate edge region
        for q in (20.0, 7.0):
            machine.bed.set_actuators([q, q, q])
            hit = contacts_between(profile.world.check_pose(machine),
                                   'build_plate', 'corexy_beam')
            self.assertFalse(hit, q)


class CollisionAlignmentTests(unittest.TestCase):
    def test_built_in_head_checks_use_the_configured_head_box(self):
        profile = mp.config_profile()
        world = profile.world
        self.assertEqual(tuple(world.head_cover_size), (30.0, 50.0, 70.0))
        self.assertEqual(world.head_cover_offset_z, 45.0)
        self.assertEqual(tuple(world.heater_block_size), (30.0, 50.0, 70.0))
        heater = profile.registry.get('heater_block')
        np.testing.assert_allclose(heater.geometry.local_min, (-15, -25, 10))
        self.assertIn('megerősítésre', heater.notes)

    def test_raised_plate_hits_the_head_body_in_both_checks(self):
        profile = mp.config_profile()
        machine = profile.machine
        machine.bed.set_actuators([8.0, 8.0, 8.0])   # plate top 12 mm above the tip (joint − 20)
        report = profile.world.check_pose(machine)
        kinds = {c.kind for c in report.contacts}
        self.assertIn('head_cover_build_plate', kinds)          # built-in (configured box)
        self.assertIn('component_intersection', kinds)          # registry (exact)

    def test_home_contact_is_clear_and_nozzle_penetration_is_reported(self):
        profile = mp.config_profile()
        machine = profile.machine
        # Home = joint Z 20 = level plate at the tip; Z 0 is now outside the limit.
        self.assertFalse(profile.world.check_pose(machine).collided)
        with self.assertRaisesRegex(ValueError, '7.0..300.0'):
            machine.bed.set_actuators([0.0, 0.0, 0.0])
        default = mp.load_profile()
        self.assertFalse(default.world.check_pose(default.machine).collided)
        machine.bed.set_actuators([11.0, 11.0, 11.0])
        report = profile.world.check_pose(machine)
        # TASK-02.5: plate top 9 mm above the tip → head box 1 mm above the plate,
        # below the 5 mm structural clearance (a clearance contact, no intersection).
        head = contacts_between(report, 'head_cover', 'build_plate')
        self.assertEqual([c.kind for c in head], ['component_clearance'])
        self.assertAlmostEqual(head[0].distance_mm, 1.0, places=6)
        nozzle_contacts = contacts_between(report, 'nozzle', 'build_plate')
        self.assertEqual(len(nozzle_contacts), 1)
        self.assertAlmostEqual(nozzle_contacts[0].penetration_depth_mm, 9.0)
        machine.set_head_xy(0.0, 210.0)
        self.assertFalse(contacts_between(profile.world.check_pose(machine), 'nozzle', 'build_plate'))

    def test_engine_never_reports_safe_and_profile_is_not_qualified(self):
        for nozzle in (None, 0.0):
            profile = mp.config_profile(nozzle_tip_world_z_mm=nozzle)
            evaluator = ppe.PathPointEvaluator(profile.fresh_machine(), profile.world)
            result = evaluator.evaluate(ppe.EvaluationRequest((0, 0, 1), (0, 0, 1)))
            self.assertEqual(result.status, ppe.UNKNOWN)
            self.assertIn('machine_structure', result.missing_geometry)
            qualification = mp.collision_safety_qualification(profile)
            self.assertEqual(qualification['verdict'], mp.NOT_QUALIFIED)
            self.assertFalse(qualification['verified'])
        self.assertEqual(mp.collision_safety_qualification(mp.legacy_profile())['verdict'],
                         mp.NOT_QUALIFIED)

    def test_unknown_profile_name_is_rejected(self):
        with self.assertRaises(ValueError):
            mp.load_profile('v9')


if __name__ == '__main__':
    unittest.main()
