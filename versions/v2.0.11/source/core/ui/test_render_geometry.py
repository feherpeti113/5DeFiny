"""Pure NumPy tests for GPU preview batch transformations."""
import unittest
import sys
from pathlib import Path

import numpy as np
import trimesh

SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from core.machine.kinematics import MachineSimulator, TriPointBed
from core.path import PathPoint, PathSegment
from core.ui.render_geometry import (fixed_z_axis_segments, machine_view_limits,
                                     scene_local_bounds, transform_path_pairs,
                                     transform_triangles)


class RenderGeometryTests(unittest.TestCase):
    def setUp(self):
        self.bed = TriPointBed()
        self.bed.set_actuators([10.0, 13.0, 17.0])

    def test_triangles_match_scalar_transform(self):
        rng = np.random.default_rng(35)
        triangles = rng.uniform(-20, 20, size=(120, 3, 3))
        expected = np.stack([self.bed.local_to_world(triangle)
                             for triangle in triangles])
        np.testing.assert_allclose(
            transform_triangles(self.bed, triangles), expected, atol=1e-12)

    def test_empty_triangles(self):
        actual = transform_triangles(self.bed, np.empty((0, 3, 3)))
        self.assertEqual(actual.shape, (0, 3, 3))

    def test_disconnected_paths_are_not_connected(self):
        first = np.array([[0., 0., 0.], [2., 0., 0.], [2., 2., 0.]])
        second = np.array([[10., 10., 0.], [11., 10., 0.]])
        expected_local = np.vstack((
            np.column_stack((first[:-1], first[1:])).reshape(-1, 3),
            np.column_stack((second[:-1], second[1:])).reshape(-1, 3)))
        expected = self.bed.local_to_world(expected_local)
        np.testing.assert_allclose(
            transform_path_pairs(self.bed, [first, second]), expected, atol=1e-12)

    def test_empty_paths(self):
        self.assertEqual(transform_path_pairs(self.bed, []).shape, (0, 3))

    def test_scene_bounds_include_all_sliced_levels(self):
        mesh = trimesh.creation.box(extents=(2.0, 2.0, 100.0))
        mesh.apply_translation([0.0, 0.0, 50.0])
        segment = PathSegment('external_perimeter', (
            PathPoint(0, -1.0, -1.0, 0.0, 0.0, 0.0, 1.0),
            PathPoint(100, 1.0, 1.0, 100.0, 0.0, 0.0, 1.0),
        ))
        lower, upper = scene_local_bounds(mesh, [segment], 1.0)
        self.assertLessEqual(lower[2], 0.0)
        self.assertGreaterEqual(upper[2], 100.0)

    def test_full_machine_frame_keeps_workspace_and_z_guides_with_tall_model(self):
        machine = MachineSimulator()
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 650.0))
        guides = fixed_z_axis_segments(machine.bed)
        np.testing.assert_array_equal(guides[:, 0, :2], machine.bed.points)
        np.testing.assert_array_equal(guides[:, 1, :2], machine.bed.points)
        xmin, xmax = machine.workspace_x
        ymin, ymax = machine.workspace_y
        top = machine.bed.local_to_world([0.0, 0.0, 650.0])
        points = np.vstack((guides.reshape(-1, 3), top,
                            [[xmin, ymin, 0.0], [xmax, ymax, 0.0]]))
        limits = np.asarray(machine_view_limits(machine, mesh))
        self.assertTrue(np.all(points >= limits[:, 0]))
        self.assertTrue(np.all(points <= limits[:, 1]))


if __name__ == '__main__':
    unittest.main()
