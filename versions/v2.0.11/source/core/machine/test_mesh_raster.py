"""Geometric regressions for raster slicing of imported meshes."""
import math
import unittest

import trimesh

try:
    from .calibration import calibration_mesh, generate_calibration_path, generate_mesh_raster_segments
except ImportError:  # unittest discovery from this directory
    from calibration import calibration_mesh, generate_calibration_path, generate_mesh_raster_segments


class MeshRasterTests(unittest.TestCase):
    def test_cube_keeps_the_layer_grid_and_orientation_sweep(self):
        # The configured UI sweep: 100 mm cube, 5 mm grid, 0-20 deg tilt in 5 deg steps,
        # azimuth every 30 deg, 2 mm layers.
        path = generate_calibration_path(
            calibration_mesh(), spacing_mm=5.0, layer_height=2.0,
            max_tilt_deg=20.0, tilt_step_deg=5.0, azimuth_step_deg=30.0)
        self.assertEqual([len(segment.points) for segment in path.segments], [441] * 50)
        self.assertEqual(path.samples_per_point, 49)
        self.assertEqual(len(path.targets), 1080450)
        positions = [(point.x, point.y, point.z) for point in path.segments[0].points]
        self.assertEqual(positions[:21], [(-50 + 5 * index, -50, 1) for index in range(21)])
        self.assertEqual((path.segments[1].points[0].x, path.segments[1].points[0].y),
                         positions[-1][:2])

    def test_hole_contours_share_an_island_and_infill_stays_out_of_void(self):
        mesh = trimesh.creation.annulus(r_min=3, r_max=6, height=1, sections=32)
        mesh.apply_translation([0, 0, .5])
        segments = generate_mesh_raster_segments(mesh, layer_height=.6, infill=50,
                                                 infill_angle=math.pi / 7,
                                                 path_step_mm=.3)
        for layer, z in ((0, .3), (1, .8)):
            perimeter = [segment for segment in segments if segment.kind == 'external_perimeter'
                         and segment.layer_id == layer]
            self.assertEqual(len(perimeter), 2)
            self.assertEqual(len({segment.island_id for segment in perimeter}), 1)
            infill = [segment for segment in segments if segment.kind == 'infill'
                      and segment.layer_id == layer]
            self.assertTrue(infill)
            for segment in infill:
                for point in segment.points:
                    radius = math.hypot(point.x, point.y)
                    self.assertGreaterEqual(radius, 3 * math.cos(math.pi / 32) - 1e-8)
                    self.assertLessEqual(radius, 6 + 1e-8)
                    self.assertAlmostEqual(point.z, z)

    def test_disconnected_islands_are_linked_only_by_travel(self):
        first = trimesh.creation.box(extents=(4, 4, 1))
        second = first.copy()
        second.apply_translation([10, 0, 0])
        mesh = trimesh.util.concatenate((first, second))
        segments = generate_mesh_raster_segments(mesh, layer_height=1, infill=0)
        self.assertEqual([segment.kind for segment in segments],
                         ['external_perimeter', 'travel', 'external_perimeter'])
        self.assertNotEqual(segments[0].island_id, segments[2].island_id)
        self.assertFalse(segments[1].extruding)
        self.assertTrue(any(2 < point.x < 8 for point in segments[1].points))
        self.assertTrue(all(point.x <= 2 for point in segments[0].points))
        self.assertTrue(all(point.x >= 8 for point in segments[2].points))
