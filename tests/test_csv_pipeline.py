import csv
import math
import tempfile
import unittest
import sys
from pathlib import Path

import trimesh

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':               # fresh child: active source only
    sys.path.insert(0, str(SOURCE))
    from core.path import analyze_mesh, export_csv
    from core.slicer import (FIXED_TOOL_TILT_DEG, FIRST_LAYER_INFILL_PERCENT,
                             PATH_FOLLOW_STEP_MM,
                             generate_planar_segments, normalize_mesh_to_bed)


class TestCsvPipeline(unittest.TestCase):
    def test_model_is_placed_on_the_zero_z_plane(self):
        mesh = trimesh.creation.box(extents=(2.0, 2.0, 1.0))
        mesh.apply_translation([4.0, -3.0, 8.0])
        normalized = normalize_mesh_to_bed(mesh)
        self.assertAlmostEqual(normalized.bounds[0, 2], 0.0)
        self.assertAlmostEqual(normalized.bounds[1, 2], 1.0)
        self.assertAlmostEqual(normalized.bounds[0, 0], 3.0)
        self.assertAlmostEqual(normalized.bounds[0, 1], -4.0)

    def test_mesh_analysis_and_planar_generation(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 4.0))
        stats = analyze_mesh(mesh)
        self.assertEqual(stats['faces'], 12)
        segments = generate_planar_segments(mesh, layer_height=1.0,
                                             infill_spacing=2.0)
        self.assertTrue(segments)
        self.assertTrue(all(segment.kind in {'external_perimeter', 'infill'}
                            for segment in segments))
        self.assertFalse(any(segment.kind == 'travel' for segment in segments))
        self.assertEqual(max(point.layer for segment in segments
                             for point in segment.points), 3)

    def test_first_layer_contains_perimeter_then_infill(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 2.0))
        segments = generate_planar_segments(mesh, layer_height=1.0,
                                             infill_spacing=2.0)
        first_layer = [segment.kind for segment in segments
                       if segment.points and segment.points[0].layer == 0]
        self.assertIn('external_perimeter', first_layer)
        self.assertIn('infill', first_layer)
        self.assertLess(first_layer.index('external_perimeter'),
                        first_layer.index('infill'))

    def test_first_layer_infill_stays_inside_perimeter(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 2.0))
        segments = generate_planar_segments(mesh, layer_height=1.0,
                                             infill_spacing=2.0,
                                             line_width=0.4)
        perimeter = [point for segment in segments
                     if segment.kind == 'external_perimeter'
                     and segment.points[0].layer == 0
                     for point in segment.points]
        infill = [point for segment in segments
                  if segment.kind == 'infill' and segment.points[0].layer == 0
                  for point in segment.points]
        self.assertLess(max(point.x for point in infill),
                        max(point.x for point in perimeter))
        self.assertGreater(min(point.x for point in infill),
                           min(point.x for point in perimeter))
        self.assertGreater(min(point.y for point in infill),
                           min(point.y for point in perimeter))
        self.assertLess(max(point.y for point in infill),
                        max(point.y for point in perimeter))
        self.assertGreaterEqual(min(point.y for point in infill)
                                - min(point.y for point in perimeter),
                                0.4 - 1e-6)
        self.assertGreaterEqual(max(point.y for point in perimeter)
                                - max(point.y for point in infill),
                                0.4 - 1e-6)

    def test_infill_spacing_cannot_overlap_parallel_lines(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 2.0))
        segments = generate_planar_segments(mesh, layer_height=1.0,
                                             infill_spacing=0.1,
                                             line_width=0.4)
        first_layer = [segment for segment in segments
                       if segment.kind == 'infill'
                       and segment.points[0].layer == 0]
        y_values = sorted({round(segment.points[0].y, 6)
                           for segment in first_layer})
        self.assertGreaterEqual(min(second - first
                                    for first, second in zip(y_values, y_values[1:])),
                                0.4)

    def test_infill_percentage_controls_line_density(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 2.0))
        sparse = generate_planar_segments(mesh, layer_height=1.0,
                                          infill=20.0)
        dense = generate_planar_segments(mesh, layer_height=1.0,
                                         infill=80.0)
        # Layer zero is intentionally fixed at 97.5%; compare the first
        # configurable layer instead.
        sparse_lines = [segment for segment in sparse
                        if segment.kind == 'infill'
                        and segment.points[0].layer == 1]
        dense_lines = [segment for segment in dense
                       if segment.kind == 'infill'
                       and segment.points[0].layer == 1]
        self.assertLess(len(sparse_lines), len(dense_lines))

    def test_first_layer_density_is_independent_of_ui_infill(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 2.0))
        sparse = generate_planar_segments(mesh, layer_height=1.0,
                                          infill=10.0)
        dense = generate_planar_segments(mesh, layer_height=1.0,
                                         infill=80.0)
        sparse_first = [round(segment.points[0].y, 6) for segment in sparse
                        if segment.kind == 'infill' and segment.points[0].layer == 0]
        dense_first = [round(segment.points[0].y, 6) for segment in dense
                       if segment.kind == 'infill' and segment.points[0].layer == 0]
        self.assertEqual(sparse_first, dense_first)
        self.assertEqual(FIRST_LAYER_INFILL_PERCENT, 97.5)

    def test_second_layer_alignment_reports_overlap(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 2.0))
        segments, alignment = generate_planar_segments(
            mesh, layer_height=1.0, infill=20.0, return_alignment=True)
        self.assertTrue(segments)
        self.assertGreaterEqual(alignment['overlap'], 0.60)
        self.assertEqual(len(alignment['shift']), 2)

    def test_path_is_densified_for_visual_following(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 2.0))
        segments = generate_planar_segments(mesh, layer_height=1.0,
                                             infill=20.0)
        for segment in segments:
            for first, second in zip(segment.points, segment.points[1:]):
                distance = ((second.x - first.x) ** 2
                            + (second.y - first.y) ** 2
                            + (second.z - first.z) ** 2) ** 0.5
                self.assertLessEqual(distance, PATH_FOLLOW_STEP_MM + 1e-9)

    def test_second_layer_tool_axis_has_fixed_tilt(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 2.0))
        segments = generate_planar_segments(mesh, layer_height=1.0,
                                             infill=20.0)
        perimeter = [segment for segment in segments
                     if segment.kind == 'external_perimeter'
                     and segment.points[0].layer == 1]
        center = (mesh.bounds[0, :2] + mesh.bounds[1, :2]) / 2.0
        for segment in perimeter:
            for point in segment.points:
                inward = center - (point.x, point.y)
                lateral = (point.nx, point.ny)
                self.assertGreaterEqual(point.nz, 0.0)
                tilt = math.degrees(math.acos(point.nz))
                self.assertAlmostEqual(tilt, FIXED_TOOL_TILT_DEG,
                                       places=5)

    def test_twenty_degree_tool_tilt_is_explicit_validation_input(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 2.0))
        segments = generate_planar_segments(
            mesh, layer_height=1.0, infill=20.0, tool_tilt_deg=20.0)
        perimeter = [segment for segment in segments
                     if segment.kind == 'external_perimeter'
                     and segment.points[0].layer == 1]
        self.assertTrue(perimeter)
        tilt = math.degrees(math.acos(perimeter[0].points[0].nz))
        self.assertAlmostEqual(tilt, 20.0, places=5)

    def test_only_configured_orientation_layers_receive_five_degree_tilt(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 3.0))
        segments = generate_planar_segments(
            mesh, layer_height=1.0, infill=20.0)
        perimeters = [segment for segment in segments
                      if segment.kind == 'external_perimeter']

        tilts = {
            point.layer: math.degrees(math.acos(point.nz))
            for segment in perimeters
            for point in segment.points
        }
        self.assertAlmostEqual(tilts[0], 0.0, places=5)
        self.assertAlmostEqual(tilts[1], FIXED_TOOL_TILT_DEG, places=5)
        self.assertAlmostEqual(tilts[2], 0.0, places=5)

    def test_geometry_orientation_layers_can_be_extended_explicitly(self):
        mesh = trimesh.creation.box(extents=(10.0, 10.0, 3.0))
        segments = generate_planar_segments(
            mesh, layer_height=1.0, infill=20.0,
            orientation_layers=(1, 2))
        layer_two = [point for segment in segments
                     if segment.kind == 'external_perimeter'
                     for point in segment.points if point.layer == 2]

        self.assertTrue(layer_two)
        tilt = math.degrees(math.acos(layer_two[0].nz))
        self.assertAlmostEqual(tilt, FIXED_TOOL_TILT_DEG, places=5)

    def test_csv_export_contains_only_generated_points(self):
        mesh = trimesh.creation.box(extents=(2.0, 2.0, 1.0))
        segments = generate_planar_segments(mesh, layer_height=0.5,
                                            include_infill=False)
        with tempfile.TemporaryDirectory() as directory:
            filename = Path(directory) / 'output.csv'
            export_csv(segments, filename)
            with filename.open(newline='', encoding='utf-8') as stream:
                rows = list(csv.reader(stream))
        self.assertEqual(rows[0][0], 'segment_type')
        self.assertGreater(len(rows), 1)
        self.assertNotIn('travel', {row[0] for row in rows[1:]})

    def test_invalid_parameters_are_rejected(self):
        mesh = trimesh.creation.box()
        with self.assertRaises(ValueError):
            generate_planar_segments(mesh, layer_height=0)


CHILD_CASES = ('TestCsvPipeline',)


class ActiveCsvPipelineTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_csv_pipeline(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveCsvPipelineTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveCsvPipelineTests, CHILD_CASES)
