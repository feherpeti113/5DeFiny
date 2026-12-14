import unittest
import numpy as np

try:
    from .collision import Aabb, CollisionWorld
    from .kinematics import (MachineSimulator, MechanicalGeometry,
                             TriPointBed, default_motor_points)
    from .path_follower import build_orientation_test_path
except ImportError:  # unittest discovery from this directory
    from collision import Aabb, CollisionWorld
    from kinematics import (MachineSimulator, MechanicalGeometry,
                             TriPointBed, default_motor_points)
    from path_follower import build_orientation_test_path


class KinematicsTests(unittest.TestCase):
    def test_simulation_actuator_limits_are_minus50_to_300(self):
        machine = MachineSimulator()
        self.assertEqual(machine.bed.actuator_min, -50.0)
        self.assertEqual(machine.bed.actuator_max, 300.0)
        for limit in (-50.0, 300.0):
            motors = [limit] * 3
            state = machine.bed.forward_kinematics(motors)
            np.testing.assert_array_equal(state.actuators, motors)
            self.assertAlmostEqual(state.center_z, -limit)

    def test_corexy_round_trip(self):
        machine = MachineSimulator()
        machine.set_head_xy(37, 81)
        machine.gantry.set_motors(machine.gantry.a, machine.gantry.b)
        self.assertAlmostEqual(machine.head.x, 37)
        self.assertAlmostEqual(machine.head.y, 81)

    def test_three_points_define_plane(self):
        machine = MachineSimulator()
        machine.bed.motors[:] = [1.0, 1.0, 3.0]
        self.assertTrue(np.isfinite(machine.bed.normal()).all())
        first_point = machine.bed.points[0]
        self.assertAlmostEqual(machine.bed.z_at(*first_point), -1.0)

    def test_positive_z_actuator_moves_platform_down(self):
        machine = MachineSimulator()
        machine.bed.motors[:] = [10.0, 10.0, 10.0]
        self.assertAlmostEqual(machine.bed.z_at(*machine.bed.center_xy), -10.0)
        self.assertEqual(machine.head.z, 0.0)

    def test_tilt_and_rotation_drive_z_actuators_not_tool_axis(self):
        machine = MachineSimulator()
        machine.bed.set_tilt(20.0, 90.0)
        self.assertAlmostEqual(machine.head.tool_axis()[2], 1.0)
        self.assertAlmostEqual(machine.bed.orientation()[0], 20.0, places=5)
        self.assertAlmostEqual(machine.bed.orientation()[1], 90.0, places=5)
        self.assertGreaterEqual(float(machine.bed.motors.min()), 0.0)

    def test_bed_reports_down_slope_direction(self):
        machine = MachineSimulator()
        machine.bed.set_tilt(20.0, 180.0)
        self.assertTrue(np.allclose(machine.bed.down_slope_direction(), [-1.0, 0.0]))

    def test_cam_reports_vertical_head_as_90_degrees_to_bed(self):
        machine = MachineSimulator()
        snapshot = machine.snapshot()
        self.assertAlmostEqual(snapshot['head_angle_to_bed'], 90.0)
        self.assertAlmostEqual(snapshot['head_deviation_from_bed_normal'], 0.0)

    def test_passive_center_and_yaw_recover_a_constructed_rigid_pose(self):
        tilt, yaw = np.radians([31., 23.])
        ct, st = np.cos(tilt), np.sin(tilt)
        cy, sy = np.cos(yaw), np.sin(yaw)
        basis = np.array([[ct * cy, -ct * sy, st],
                          [sy, cy, 0.], [-st * cy, st * sy, ct]])
        center = np.array([18., 22., -85.])
        angles = np.radians([-90., 30., 150.])
        rays = np.column_stack((np.cos(angles), np.sin(angles), np.zeros(3)))
        radii = np.array([70., 110., 150.])
        carriages = center + radii[:, None] * (rays @ basis.T)
        bed = TriPointBed(points=carriages[:, :2], motors=-carriages[:, 2])

        forward = bed.forward_kinematics()
        inverse = bed.inverse_kinematics(center[2], 31., 0.)
        expected_yaw = np.degrees(np.arctan2(basis[1, 0], basis[0, 0]))
        for state in (forward, inverse):
            np.testing.assert_allclose(state.reference_point_world, center, atol=1e-9)
            np.testing.assert_allclose(state.normal, basis[:, 2], atol=1e-9)
            np.testing.assert_allclose(state.slider_positions, radii, atol=1e-9)
            np.testing.assert_allclose(state.slider_joints_world, carriages, atol=1e-9)
            np.testing.assert_allclose(state.actuators, -carriages[:, 2], atol=1e-9)
            self.assertAlmostEqual(state.yaw_deg, expected_yaw, places=9)
        self.assertFalse(np.allclose(center[:2], carriages[:, :2].mean(axis=0)))
        np.testing.assert_allclose(bed.platform_corners().mean(axis=0), center, atol=1e-9)
        np.testing.assert_allclose(bed.local_to_world(np.eye(3)), center + basis.T,
                                   atol=1e-9)

    def test_ideal_fixture_z_motors_are_r100_from_platform_center(self):
        points = default_motor_points()
        center = points.mean(axis=0)
        radii = np.linalg.norm(points - center, axis=1)
        self.assertTrue(np.allclose(radii, 100.0))

    def test_machine_level_plate_and_measured_carriage_positions(self):
        machine = MachineSimulator()
        bed = machine.bed
        self.assertEqual(machine.workspace_x, (0.0, 400.0))
        self.assertEqual(machine.workspace_y, (0.0, 400.0))
        np.testing.assert_array_equal(bed.points, [(-8, 80), (416, 80), (200, 420)])
        np.testing.assert_allclose(bed.platform_corners(),
                                   [(0, 0, 0), (400, 0, 0), (400, 400, 0), (0, 400, 0)],
                                   atol=1e-9)
        np.testing.assert_allclose(bed.forward_kinematics().basis, np.eye(3), atol=1e-9)
        self.assertFalse(np.allclose(bed.rail_origin(), bed.center_xy))
        for x, y in ((0, 0), (400, 0), (400, 400), (0, 400)):
            solved = machine.apply_local_target((x - 200, y - 200, 0), (0, 0, 1))
            np.testing.assert_allclose(solved['world_position'], (x, y, 0), atol=1e-9)
        with self.assertRaisesRegex(ValueError, 'munkatéren kívül'):
            machine.apply_local_target((201, 0, 0), (0, 0, 1))

    def test_tilt_keeps_plate_reference_and_120_degree_geometry_consistent(self):
        bed = MachineSimulator().bed
        inverse = bed.inverse_kinematics(-90.0, 22.0, 140.0)
        forward = bed.forward_kinematics(inverse.actuators)
        plate = bed.build_plate_transform(motors=inverse.actuators)
        np.testing.assert_allclose(forward.reference_point_world, plate.reference_point, atol=1e-9)
        np.testing.assert_allclose(inverse.reference_point_world, plate.reference_point, atol=1e-9)
        np.testing.assert_allclose(forward.basis, plate.matrix[:3, :3], atol=1e-9)
        self.assertAlmostEqual(forward.center_z, -90.0, places=9)
        np.testing.assert_array_equal(forward.slider_joints_world[:, :2], bed.points)
        rays = forward.slider_joints_world - forward.platform_joints_world
        unit_rays = rays / np.linalg.norm(rays, axis=1, keepdims=True)
        np.testing.assert_allclose((unit_rays @ unit_rays.T)[np.triu_indices(3, k=1)],
                                   [-0.5, -0.5, -0.5], atol=1e-9)
        with self.assertRaisesRegex(ValueError, 'tartományában'):
            bed.set_tilt(45.0, 0.0)
        bed.set_tilt(45.0, 90.0)
        self.assertAlmostEqual(bed.orientation()[0], 45.0, places=9)

    def test_target_height_is_realized_in_world_coordinates(self):
        machine = MachineSimulator()
        solved = machine.apply_local_target(
            np.array([0.0, 0.0, 12.5]), np.array([0.0, 0.0, 1.0]))
        world_target = solved['world_position']
        self.assertAlmostEqual(world_target[2], 0.0, places=6)
        self.assertAlmostEqual(machine.bed.z_at(*machine.bed.center_xy), -12.5)

    def test_target_orientation_changes_all_z_actuators(self):
        first_machine = MachineSimulator()
        first = first_machine.apply_local_target(
            np.array([0.0, 0.0, 20.0]), np.array([0.0, 0.0, 1.0]))
        second_machine = MachineSimulator()
        tilt = np.radians(10.0)
        second = second_machine.apply_local_target(
            np.array([0.0, 0.0, 20.0]),
            np.array([np.sin(tilt) / np.sqrt(2.0),
                      np.sin(tilt) / np.sqrt(2.0), np.cos(tilt)]))
        self.assertFalse(np.allclose(first['motors'], second['motors']))
        self.assertTrue(np.all(np.abs(first['motors'] - second['motors']) > 1e-6))
        self.assertAlmostEqual(second['tilt'], 10.0, places=5)
        self.assertAlmostEqual(second['rotation'], 45.0, places=5)

    def test_world_to_local_round_trip_uses_forward_kinematics(self):
        machine = MachineSimulator()
        machine.bed.set_pose(-20.0, 15.0, 45.0)
        local = np.array([2.0, -3.0, 1.5])
        world = machine.bed.local_to_world(local)
        recovered = machine.bed.world_to_local(world)
        self.assertTrue(np.allclose(recovered, local, atol=1e-9))

    def test_orientation_probe_path_checks_all_four_stages(self):
        machine = MachineSimulator()
        targets = build_orientation_test_path(samples_per_stage=4)
        expected = ((0.0, 0.0), (10.0, 45.0),
                    (20.0, 135.0), (0.0, 0.0))
        observed = []
        for stage, (tilt_expected, rotation_expected) in enumerate(expected):
            stage_targets = [target for target in targets if target.layer == stage]
            self.assertEqual(len(stage_targets), 4)
            for target in stage_targets:
                solved = machine.apply_local_target(
                    np.array([target.x, target.y, target.z]),
                    np.array([target.nx, target.ny, target.nz]),
                    nozzle_z=0.0)
                tilt, rotation = machine.bed.orientation()
                self.assertAlmostEqual(tilt, tilt_expected, places=5)
                self.assertAlmostEqual(
                    abs((rotation - rotation_expected + 180.0) % 360.0 - 180.0),
                    0.0, places=5)
                self.assertTrue(np.all(machine.bed.motors >= -50.0 - 1e-9))
                self.assertTrue(np.all(machine.bed.motors <= 300.0 + 1e-9))
                observed.append((solved['tilt'], solved['rotation']))
        self.assertEqual(len(observed), 16)

    def test_auto_nozzle_z_preserves_requested_table_tilt(self):
        machine = MachineSimulator()
        tilt = np.radians(5.0)
        solved = machine.apply_local_target(
            np.array([-5.0, -3.75, -65.0]),
            np.array([np.sin(tilt), 0.0, np.cos(tilt)]),
            auto_nozzle_z=True)
        self.assertAlmostEqual(solved['tilt'], 5.0, places=5)
        self.assertLess(solved['nozzle_z'], 0.0)
        self.assertAlmostEqual(machine.bed.motors.min(), -50.0)
        self.assertTrue(np.all(machine.bed.motors <= 300.0 + 1e-9))
        self.assertAlmostEqual(machine.nozzle_position()[2], solved['nozzle_z'])

    def test_fixed_nozzle_z_rejects_target_that_demo_mode_can_reach(self):
        machine = MachineSimulator()
        local = np.array([-5.0, -2.25, 1.5])
        normal = np.array([0.3360785145, 0.0634744872, 0.9396926208])
        with self.assertRaises(ValueError):
            machine.apply_local_target(local, normal, nozzle_z=50.0)
        self.assertTrue(np.allclose(machine.bed.motors, [0.0, 0.0, 0.0]))
        solved = machine.apply_local_target(
            local, normal, nozzle_z=50.0, auto_nozzle_z=True)
        self.assertLess(solved['nozzle_z'], 50.0)

    def test_tilted_bed_preserves_orientation_and_local_geometry(self):
        machine = MachineSimulator()
        machine.bed.set_pose(-40.0, 18.0, 135.0)
        tilt, rotation = machine.bed.orientation()
        self.assertAlmostEqual(tilt, 18.0, places=5)
        self.assertAlmostEqual(rotation, 135.0, places=5)
        point = machine.bed.local_to_world(np.array([4.0, -3.0, 0.0]))
        self.assertTrue(np.isfinite(point).all())

    def test_unreachable_target_is_rejected_by_actuator_limits(self):
        machine = MachineSimulator()
        for center_z in (51.0, -301.0):
            with self.subTest(center_z=center_z), self.assertRaises(ValueError):
                machine.bed.set_pose(center_z, 0.0, 0.0)

    def test_actuator_limit_rejection_is_atomic(self):
        machine = MachineSimulator()
        expected = [1.0, 2.0, 3.0]
        machine.bed.set_actuators(expected)
        previous_sliders = machine.bed.slider_positions.copy()
        outside = (np.nextafter(-50., -np.inf), np.nextafter(300., np.inf))
        for index in range(3):
            for invalid in outside:
                with self.subTest(index=index, invalid=invalid):
                    target = expected.copy()
                    target[index] = invalid
                    with self.assertRaises(ValueError):
                        machine.bed.set_actuators(target)
                    with self.assertRaises(ValueError):
                        machine.bed.forward_kinematics(target)
                    np.testing.assert_array_equal(machine.bed.motors, expected)
                    np.testing.assert_array_equal(machine.bed.slider_positions, previous_sliders)

    def test_forward_inverse_round_trip_for_tilt_and_direction(self):
        for tilt, rotation in ((0.0, 0.0), (5.0, 45.0),
                               (10.0, 135.0), (20.0, 270.0)):
            bed = TriPointBed()
            desired_center_z = -12.0
            state = bed.inverse_kinematics(
                desired_center_z, tilt, rotation)
            recovered = bed.forward_kinematics(
                state.actuators, state.slider_positions)
            rotation_error = abs(
                (recovered.rotation_deg - rotation + 180.0) % 360.0 - 180.0)
            self.assertTrue(np.allclose(recovered.actuators,
                                        state.actuators, atol=1e-9))
            self.assertAlmostEqual(recovered.center_z, desired_center_z,
                                   places=9)
            self.assertAlmostEqual(recovered.tilt_deg, tilt, places=9)
            if tilt > 0.0:
                self.assertAlmostEqual(rotation_error, 0.0, places=9)

    def test_rigid_platform_edge_lengths_are_invariant(self):
        bed = TriPointBed()
        reference = bed.platform_corners()
        reference_lengths = np.linalg.norm(
            reference - np.roll(reference, -1, axis=0), axis=1)
        for tilt, rotation in ((0.0, 0.0), (5.0, 45.0), (20.0, 135.0)):
            bed.set_tilt(tilt, rotation)
            corners = bed.platform_corners()
            lengths = np.linalg.norm(
                corners - np.roll(corners, -1, axis=0), axis=1)
            self.assertTrue(np.allclose(lengths, reference_lengths, atol=1e-9))

    def test_explicit_slider_coordinates_must_match_the_closed_geometry(self):
        bed = TriPointBed()
        expected = bed.inverse_kinematics(-90., 20., 40.)
        wrong = expected.slider_positions.copy()
        wrong[0] += 1.
        explicit = bed.inverse_kinematics(-90., 20., 40., expected.slider_positions)
        np.testing.assert_allclose(explicit.slider_positions,
                                   expected.slider_positions, atol=1e-9)
        with self.assertRaises(ValueError):
            bed.forward_kinematics(expected.actuators, wrong)
        with self.assertRaises(ValueError):
            bed.inverse_kinematics(-90., 20., 40., wrong)

    def test_strict_mode_rejects_unvalidated_mechanics(self):
        bed = TriPointBed(require_validated_mechanics=True)
        with self.assertRaises(ValueError):
            bed.forward_kinematics()

    def test_telescope_lengths_follow_fixed_carriages_and_local_radial_axes(self):
        attachments = np.array([15., 25., 35.])
        bed = TriPointBed(mechanical_geometry=MechanicalGeometry(
            platform_attachment_radii_mm=tuple(attachments)))
        center_z = -90.
        half_diagonal = np.sqrt(3) / 2
        rails = np.array([[0., -1.], [half_diagonal, .5], [-half_diagonal, .5]])
        for tilt in (0, 5, 10, 15, 20, 30):
            for azimuth in range(0, 360, 45):
                with self.subTest(tilt=tilt, azimuth=azimuth):
                    angle, direction = np.radians([tilt, azimuth])
                    down = np.array([np.cos(direction), np.sin(direction)])
                    normal = np.r_[np.sin(angle) * down, np.cos(angle)]
                    state = bed.inverse_kinematics(center_z, tilt, azimuth)
                    transform = bed.build_plate_transform(motors=state.actuators)
                    center = state.reference_point_world
                    z_motors = -center_z + np.tan(angle) * ((bed.points - center[:2]) @ down)
                    np.testing.assert_allclose(state.actuators, z_motors, atol=1e-9)
                    expected_carriages = np.column_stack((bed.points, -z_motors))
                    np.testing.assert_allclose(
                        state.slider_joints_world, expected_carriages, atol=1e-9)
                    axis_vectors = expected_carriages - center
                    radial_distance = np.linalg.norm(axis_vectors, axis=1)
                    np.testing.assert_allclose(state.slider_positions, radial_distance,
                                               atol=1e-9)
                    np.testing.assert_allclose(axis_vectors @ normal, 0., atol=1e-9)
                    expected_local_carriages = np.column_stack((
                        radial_distance[:, None] * rails, np.zeros(3)))
                    np.testing.assert_allclose(transform.world_to_local(expected_carriages),
                                               expected_local_carriages, atol=1e-9)
                    expected_local_attachments = np.column_stack((
                        attachments[:, None] * rails, np.zeros(3)))
                    np.testing.assert_allclose(
                        transform.world_to_local(state.platform_joints_world),
                        expected_local_attachments, atol=1e-9)
                    toward_center = state.platform_joints_world - expected_carriages
                    self.assertTrue(np.all(np.sum(toward_center * axis_vectors, axis=1) < 0.))
                    lengths = np.linalg.norm(toward_center, axis=1)
                    np.testing.assert_allclose(
                        [t.length_current for t in state.telescopes], lengths, atol=1e-9)
                    np.testing.assert_allclose(lengths, radial_distance - attachments, atol=1e-9)
                    self.assertEqual([t.status for t in state.telescopes],
                                     ['NOT_VALIDATED'] * 3)
                    self.assertEqual(state.mechanical_status, 'NOT_VALIDATED')

    def test_legacy_travel_and_telescope_stops_do_not_limit_the_radial_axes(self):
        geometry = MechanicalGeometry(telescope_length_min_mm=(5., 10., None),
                                      telescope_length_max_mm=(8., 20., 7.),
                                      slider_min_mm=1., slider_max_mm=2.)
        bed = TriPointBed(mechanical_geometry=geometry)
        previous = bed.slider_positions.copy()

        state = bed.inverse_kinematics(-120., 50., 0.)
        self.assertAlmostEqual(state.tilt_deg, 50., places=9)
        self.assertTrue(np.all(state.slider_positions > geometry.slider_max_mm))
        self.assertTrue(np.all(state.spherical_joint_distances > geometry.telescope_length_max_mm))
        np.testing.assert_array_equal(bed.slider_positions, previous)

    def test_telescope_cannot_reverse_past_its_inner_attachment(self):
        geometry = MechanicalGeometry(platform_attachment_radii_mm=(130., 0., 0.))
        with self.assertRaises(ValueError):
            bed = TriPointBed(mechanical_geometry=geometry)
            bed.inverse_kinematics(0., 0., 0.)

    def test_unreachable_target_restores_telescopes_and_actuators(self):
        bed = TriPointBed(motors=[11.] * 3)
        machine = MachineSimulator(bed=bed)
        machine.set_head_xy(17., 19.)
        machine.head.z = 4.
        machine.gantry.set_motors(48., 4.)
        before = bed.forward_kinematics()
        head_before = machine.nozzle_position()
        gantry_before = vars(machine.gantry).copy()
        tilted = bed.inverse_kinematics(-10., 20., 0.)
        self.assertFalse(np.allclose(tilted.slider_positions, before.slider_positions))

        tilt = np.radians(20.)
        with self.assertRaisesRegex(ValueError, 'munkatéren'):
            # Local x = -200 mm maps to world x = -50 mm, outside the 0-300 mm workspace.
            machine.apply_local_target([-200., 0., 1.], [np.sin(tilt), 0., np.cos(tilt)])
        np.testing.assert_array_equal(bed.motors, before.actuators)
        np.testing.assert_array_equal(bed.slider_positions, before.slider_positions)
        np.testing.assert_array_equal(machine.nozzle_position(), head_before)
        self.assertEqual(vars(machine.gantry), gantry_before)

    def test_collinear_actuator_points_are_singular(self):
        points = np.array([[0.0, 0.0], [10.0, 0.0], [20.0, 0.0]])
        with self.assertRaises(ValueError):
            bed = TriPointBed(points=points)
            bed.forward_kinematics()

    def test_actuator_triangle_without_a_positive_radial_solution_is_rejected(self):
        points = np.array([[0., 0.], [10., 0.], [-5., 5. * np.sqrt(3)]])
        with self.assertRaises(ValueError):
            bed = TriPointBed(points=points)
            bed.forward_kinematics()

    def test_explicit_transform_reference_is_separate_from_the_solved_center(self):
        geometry = MechanicalGeometry(
            rotation_reference_world=(12.0, 13.0, 4.0))
        bed = TriPointBed(mechanical_geometry=geometry)
        transform = bed.build_plate_transform()
        np.testing.assert_allclose(transform.local_to_world([0., 0., 0.]), [150., 150., 0.])
        override = bed.build_plate_transform(reference_point=(12., 13., 4.))
        np.testing.assert_allclose(override.local_to_world([0., 0., 0.]), [12., 13., 4.])
        np.testing.assert_allclose(bed.forward_kinematics().reference_point_world,
                                   [150., 150., 0.])

    def test_inverse_preserves_requested_pose_across_full_angle_range(self):
        bed = TriPointBed()
        for tilt in range(31):
            angle = np.radians(tilt)
            for azimuth in range(361):
                direction = np.radians(azimuth)
                expected_normal = [np.sin(angle) * np.cos(direction),
                                   np.sin(angle) * np.sin(direction),
                                   np.cos(angle)]
                state = bed.inverse_kinematics(-90.0, tilt, azimuth)
                np.testing.assert_allclose(
                    state.normal, expected_normal, atol=1e-9,
                    err_msg=f'tilt={tilt}, azimuth={azimuth}')
                self.assertAlmostEqual(state.center_z, -90.0, places=9)

    def test_physical_status_stays_unvalidated_with_legacy_validated_flag(self):
        geometry = MechanicalGeometry(
            validated=True, rail_origin_xy=(20., 20.), slider_min_mm=80., slider_max_mm=120.,
            rotation_reference_world=(20., 20., 0.), rail_alignment_tolerance_mm=0.1,
            telescope_length_min_mm=(0., 0., 0.), telescope_length_max_mm=(200.,) * 3)
        bed = TriPointBed(mechanical_geometry=geometry)

        state = bed.inverse_kinematics(0., 0., 0.)
        self.assertEqual([t.status for t in state.telescopes], ['NOT_VALIDATED'] * 3)
        self.assertEqual(state.mechanical_status, 'NOT_VALIDATED')
        with self.assertRaises(ValueError):
            bed.inverse_kinematics(0., 0., 0., require_validated=True)

    def test_custom_actuator_bounds_cannot_widen_the_physical_interval(self):
        bed = TriPointBed(actuator_min=-100., actuator_max=350.)
        for motors in ([-51.] * 3, [301.] * 3):
            with self.subTest(motors=motors), self.assertRaises(ValueError):
                bed.forward_kinematics(motors)

    def test_valid_kinematics_can_collide_and_invalid_motion_raises_separately(self):
        machine = MachineSimulator()
        collision = CollisionWorld(machine_structure_bounds=Aabb.from_center_size(
            [150., 150., 0.], [100., 100., 2.]))

        state = machine.forward_kinematics()
        self.assertTrue(state.valid)
        report = collision.check_pose(machine)
        self.assertTrue(report.collided)
        self.assertIn('build_plate_machine_structure',
                      [contact.kind for contact in report.contacts])

        head = machine.nozzle_position()
        with self.assertRaisesRegex(ValueError, 'Kinematikai végponthiba'):
            collision.check_motion(machine, state.actuators, [0., 301., 0.], head, head)
        np.testing.assert_array_equal(machine.bed.motors, state.actuators)
        np.testing.assert_array_equal(machine.nozzle_position(), head)
