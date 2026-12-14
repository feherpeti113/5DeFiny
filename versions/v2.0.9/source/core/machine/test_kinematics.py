import unittest
import numpy as np

try:
    from .kinematics import MachineSimulator, default_motor_points
    from .path_follower import build_orientation_test_path
except ImportError:  # unittest discovery from this directory
    from kinematics import MachineSimulator, default_motor_points
    from path_follower import build_orientation_test_path


class KinematicsTests(unittest.TestCase):
    def test_simulation_actuator_limits_are_minus20_to_200(self):
        machine = MachineSimulator()
        self.assertEqual(machine.bed.actuator_min, -20.0)
        self.assertEqual(machine.bed.actuator_max, 200.0)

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

    def test_platform_center_stays_at_z_axis_centroid(self):
        machine = MachineSimulator()
        machine.bed.motors[:] = [2.0, 8.0, 14.0]
        center = machine.bed.center_xy
        self.assertTrue(np.allclose(center, machine.bed.points.mean(axis=0)))
        corners = machine.bed.platform_corners()
        self.assertAlmostEqual(corners[:, 0].mean(), center[0])
        self.assertAlmostEqual(corners[:, 1].mean(), center[1])

    def test_z_motors_are_r100_from_platform_center(self):
        points = default_motor_points()
        center = points.mean(axis=0)
        radii = np.linalg.norm(points - center, axis=1)
        self.assertTrue(np.allclose(radii, 100.0))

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
                self.assertTrue(np.all(machine.bed.motors >= -1e-9))
                self.assertTrue(np.all(machine.bed.motors <= 200.0 + 1e-9))
                observed.append((solved['tilt'], solved['rotation']))
        self.assertEqual(len(observed), 16)

    def test_auto_nozzle_z_preserves_requested_table_tilt(self):
        machine = MachineSimulator()
        tilt = np.radians(5.0)
        solved = machine.apply_local_target(
            np.array([-5.0, -3.75, -20.0]),
            np.array([np.sin(tilt), 0.0, np.cos(tilt)]),
            auto_nozzle_z=True)
        self.assertAlmostEqual(solved['tilt'], 5.0, places=5)
        self.assertLess(solved['nozzle_z'], 0.0)
        self.assertTrue(np.all(machine.bed.motors >= -20.0 - 1e-9))
        self.assertTrue(np.all(machine.bed.motors <= 200.0 + 1e-9))
        self.assertAlmostEqual(machine.nozzle_position()[2], solved['nozzle_z'])

    def test_fixed_nozzle_z_rejects_target_that_demo_mode_can_reach(self):
        machine = MachineSimulator()
        local = np.array([-5.0, -2.25, 1.5])
        normal = np.array([0.3360785145, 0.0634744872, 0.9396926208])
        with self.assertRaises(ValueError):
            machine.apply_local_target(local, normal, nozzle_z=0.0)
        self.assertTrue(np.allclose(machine.bed.motors, [0.0, 0.0, 0.0]))
        solved = machine.apply_local_target(
            local, normal, nozzle_z=0.0, auto_nozzle_z=True)
        self.assertNotAlmostEqual(solved['nozzle_z'], 0.0)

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
        with self.assertRaises(ValueError):
            machine.bed.set_pose(-250.0, 0.0, 0.0)

    def test_actuator_limit_rejection_is_atomic(self):
        machine = MachineSimulator()
        machine.bed.set_actuators([1.0, 2.0, 3.0])
        with self.assertRaises(ValueError):
            machine.bed.set_actuators([1.0, 201.0, 3.0])
        self.assertTrue(np.allclose(machine.bed.motors, [1.0, 2.0, 3.0]))
