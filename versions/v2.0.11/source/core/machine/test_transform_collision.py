"""Rigid build-plate and conservative collision regressions."""
import unittest

import numpy as np
import trimesh

try:
    from .build_plate_transform import BuildPlateTransform
    from .collision import Aabb, CollisionWorld
    from .kinematics import MachineSimulator
except ImportError:
    from build_plate_transform import BuildPlateTransform
    from collision import Aabb, CollisionWorld
    from kinematics import MachineSimulator


class BuildPlateTransformTests(unittest.TestCase):
    def test_transform_uses_explicit_machine_reference(self):
        machine = MachineSimulator()
        reference = np.array([12.0, 13.0, 4.0])
        transform = BuildPlateTransform.from_bed(machine.bed, reference)
        self.assertTrue(np.allclose(transform.local_to_world([0.0, 0.0, 0.0]),
                                    reference))
        self.assertTrue(np.allclose(transform.world_to_local(reference),
                                    [0.0, 0.0, 0.0]))

    def test_mesh_and_path_share_actuator_derived_transform_at_0_to_20_degrees(self):
        machine = MachineSimulator()
        local_mesh = trimesh.creation.box(extents=(4.0, 4.0, 2.0))
        local_points = np.array([[-2.0, -2.0, 0.0], [2.0, 2.0, 2.0]])
        for tilt in (0.0, 5.0, 10.0, 15.0, 20.0):
            machine.bed.set_tilt(tilt, 45.0)
            transform = machine.build_plate_transform()
            transformed_mesh = transform.transform_mesh(local_mesh)
            expected_vertices = transform.local_to_world(local_mesh.vertices)
            self.assertTrue(np.allclose(transformed_mesh.vertices,
                                        expected_vertices, atol=1e-9))
            self.assertTrue(np.allclose(machine.bed.local_to_world(local_points),
                                        transform.local_to_world(local_points),
                                        atol=1e-9))
            self.assertAlmostEqual(transform.tilt_deg, tilt, places=5)


class CollisionWorldTests(unittest.TestCase):
    def test_only_extruding_path_segments_enter_material_index(self):
        from core.path import PathPoint, PathSegment

        machine = MachineSimulator()
        world = CollisionWorld()
        travel = PathSegment('travel', (
            PathPoint(0, -30.0, 0.0, 8.0),
            PathPoint(0, 30.0, 0.0, 8.0)), motion_type='TRAVEL',
            extruding=False)
        deposited = PathSegment('external_perimeter', (
            PathPoint(0, -30.0, 0.0, 8.0),
            PathPoint(0, -28.0, 0.0, 8.0)), extruding=True)

        report = world.check_pose(machine, deposited_segments=[travel, deposited])

        self.assertFalse(any(contact.object_b == 'travel'
                             for contact in report.contacts))

    def test_completed_infill_segment_is_a_collision_obstacle(self):
        from core.path import PathPoint, PathSegment

        machine = MachineSimulator()
        infill = PathSegment('infill', (
            PathPoint(0, 0.0, 0.0, 8.0),
            PathPoint(0, 1.0, 0.0, 8.0)),
            motion_type='INFILL', extruding=True)

        report = CollisionWorld().check_pose(
            machine, deposited_segments=[infill])

        self.assertTrue(report.collided)
        self.assertTrue(any(contact.kind == 'heater_block_deposited_material'
                            for contact in report.contacts))

    def test_future_stl_collision_is_separate_from_deposited_material_collision(self):
        machine = MachineSimulator()
        world = CollisionWorld(machine_structure_bounds=())
        workpiece = trimesh.creation.box(extents=(4.0, 4.0, 12.0))
        workpiece.apply_translation([0.0, 0.0, 6.0])
        report = world.check_pose(machine, future_workpiece=workpiece)
        self.assertFalse(report.collided)
        self.assertTrue(report.future_contacts)
        self.assertFalse(report.collision_boxes)
        self.assertTrue(report.future_collision_boxes)
        future_box = report.future_collision_boxes[0]
        self.assertLessEqual(float(np.ptp(future_box.maximum
                                          - future_box.minimum)), 12.0)
        deposited_report = world.check_pose(
            machine, future_workpiece=workpiece,
            deposited_points=[np.array([0.0, 0.0, 8.0])])
        self.assertTrue(deposited_report.collided)
        self.assertEqual(deposited_report.minimum_distance_mm, 0.0)

    def test_nozzle_contact_is_allowed_but_head_body_contact_is_not(self):
        machine = MachineSimulator()
        world = CollisionWorld(machine_structure_bounds=())
        allowed = world.check_pose(
            machine, deposited_points=[np.array([0.0, 0.0, 0.0])])
        self.assertFalse(allowed.collided)
        blocked = world.check_pose(
            machine, deposited_points=[np.array([0.0, 0.0, 8.0])])
        self.assertTrue(blocked.collided)
        self.assertTrue(any('heater_block' in contact.kind
                            for contact in blocked.contacts))

    def test_distant_material_islands_do_not_form_one_false_aabb(self):
        machine = MachineSimulator()
        world = CollisionWorld(machine_structure_bounds=())
        report = world.check_pose(
            machine,
            deposited_segments=[
                (np.array([-30.0, 0.0, 8.0]),
                 np.array([-28.0, 0.0, 8.0])),
                (np.array([28.0, 0.0, 8.0]),
                 np.array([30.0, 0.0, 8.0])),
            ])
        self.assertFalse(report.collided)
        self.assertEqual(report.contacts, ())

    def test_build_plate_and_machine_structure_collision_is_reported(self):
        machine = MachineSimulator()
        plate = Aabb.from_points(machine.bed.platform_corners())
        center = (plate.minimum + plate.maximum) / 2
        world = CollisionWorld(
            machine_structure_bounds=Aabb.from_center_size(
                (plate.minimum[0], center[1], center[2]), (20.0, 20.0, 2.0)))
        report = world.check_pose(machine)
        self.assertTrue(report.collided)
        self.assertTrue(any(contact.kind == 'build_plate_machine_structure'
                            for contact in report.contacts))

    def test_tilted_plate_does_not_collide_with_head_cover_above_its_surface(self):
        machine = MachineSimulator()
        machine.bed.set_pose(-30.0, 20.0, 0.0)
        center = machine.build_plate_transform().reference_point
        machine.set_head_xy(*center[:2])
        machine.head.z = center[2]
        world = CollisionWorld()
        bed_bounds = Aabb.from_points(machine.bed.platform_corners())
        self.assertTrue(bed_bounds.overlaps(world._head_geometry(machine)['head_cover']))

        report = world.check_pose(machine)

        self.assertFalse(report.collided)
        self.assertGreater(report.minimum_distance_mm, 0.0)
        machine.head.z -= world.head_cover_offset_z
        report = world.check_pose(machine)
        self.assertEqual([contact.kind for contact in report.contacts],
                         ['head_cover_build_plate'])
        self.assertEqual(report.minimum_distance_mm, 0.0)

    def test_tilted_plate_does_not_collide_with_frame_inside_its_bounds(self):
        machine = MachineSimulator()
        machine.bed.set_pose(-30.0, 20.0, 0.0)
        center = machine.build_plate_transform().reference_point
        machine.set_head_xy(*center[:2])
        machine.head.z = center[2]
        footprint = Aabb.from_points(machine.bed.platform_corners())
        clear_box = Aabb.from_center_size(center + (0.0, 0.0, 10.0), (4.0,) * 3)
        touching_box = Aabb.from_center_size(center, (4.0,) * 3)
        self.assertTrue(footprint.overlaps(clear_box))
        world = CollisionWorld(machine_structure_bounds=(clear_box, touching_box))

        report = world.check_pose(machine)

        self.assertEqual([contact.kind for contact in report.contacts],
                         ['build_plate_machine_structure'])
        self.assertEqual(report.minimum_distance_mm, 0.0)

    def test_frame_box_intersecting_the_plane_outside_the_plate_is_clear(self):
        machine = MachineSimulator()
        machine.bed.set_pose(-40.0, 20.0, 45.0)
        transform = machine.build_plate_transform()
        center = transform.reference_point
        machine.set_head_xy(*center[:2])
        machine.head.z = center[2]
        # The box lies on the plane beyond the plate's local X edge. It is
        # still inside the enclosing world bounds because the pose is oblique.
        frame_center = transform.local_to_world(
            (machine.bed.platform_width / 2 + 0.5, 0.0, 0.0))
        frame = Aabb.from_center_size(frame_center, (0.2,) * 3)
        self.assertTrue(Aabb.from_points(machine.bed.platform_corners()).overlaps(frame))

        report = CollisionWorld(machine_structure_bounds=frame).check_pose(machine)

        self.assertFalse(report.collided)

    def test_motion_check_samples_actuator_and_angle_interpolation(self):
        machine = MachineSimulator()
        start_motors = machine.bed.motors.copy()
        start_head = machine.nozzle_position()
        machine.bed.set_tilt(20.0, 45.0)
        end_motors = machine.bed.motors.copy()
        end_head = machine.nozzle_position()
        machine.bed.motors[:] = start_motors
        machine.set_head_xy(start_head[0], start_head[1])
        machine.head.z = start_head[2]
        report = CollisionWorld(machine_structure_bounds=()).check_motion(
            machine, start_motors, end_motors, start_head, end_head,
            sample_distance_mm=1.0, sample_angle_deg=1.0)
        self.assertGreaterEqual(report.sampled_states, 20)
        self.assertTrue(np.allclose(machine.bed.motors, end_motors))


if __name__ == '__main__':
    unittest.main()
