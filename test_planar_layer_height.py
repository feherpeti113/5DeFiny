"""Regression tests for planar layer midpoints and effective thickness."""

import csv
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import trimesh


ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
LINE_WIDTH = 0.4
FILAMENT_DIAMETER = 1.75
FILAMENT_AREA = math.pi * (FILAMENT_DIAMETER / 2.0) ** 2

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    from core import slicer
    from core.mesh_io import load_stl
    from core.path import export_csv


class PlanarLayerHeightTests(unittest.TestCase):
    @staticmethod
    def prism(height, z_min=0.0, width=2.0, depth=2.0):
        mesh = trimesh.creation.box(extents=(width, depth, height))
        mesh.apply_translation((0.0, 0.0, z_min + height / 2.0))
        return mesh

    @staticmethod
    def slice(mesh, layer_height, **kwargs):
        # The E assertions of this file are the w·h model (TASK-MATH-06: explicit).
        kwargs.setdefault('cross_section_model', 'RECTANGULAR_V1')
        return slicer.generate_planar_segments(
            mesh, layer_height=layer_height, line_width=LINE_WIDTH,
            filament_diameter=FILAMENT_DIAMETER, path_step_mm=1.0,
            **kwargs)

    def assert_layer_midpoints(self, segments, expected):
        printed = [segment for segment in segments if segment.extruding]
        self.assertEqual({segment.layer_id for segment in printed},
                         set(range(len(expected))))
        for segment in printed:
            for point in segment.points:
                self.assertEqual(point.layer, segment.layer_id)
                self.assertAlmostEqual(point.z, expected[point.layer], places=10)

    def assert_extrusion(self, segments, thicknesses):
        for segment in segments:
            if not segment.extruding:
                self.assertTrue(all(point.e == 0.0 for point in segment.points))
                continue
            length = math.fsum(
                math.hypot(end.x - start.x, end.y - start.y)
                for start, end in zip(segment.points, segment.points[1:]))
            expected = LINE_WIDTH * length * thicknesses[segment.layer_id]
            estimated = FILAMENT_AREA * (segment.points[-1].e - segment.points[0].e)
            self.assertGreater(estimated, 0.0)
            self.assertAlmostEqual(estimated, expected, places=10)

    def test_quarter_millimeter_height_table(self):
        cases = (
            (0.10, [0.10]),
            (0.25, [0.25]),
            (0.50, [0.25, 0.25]),
            (0.60, [0.25, 0.25, 0.10]),
            (1.10, [0.25] * 4 + [0.10]),
            (10.00, [0.25] * 40),
        )
        for height, thicknesses in cases:
            with self.subTest(height=height):
                mesh = self.prism(height)
                segments = self.slice(mesh, 0.25, include_infill=False)
                midpoints = [math.fsum(thicknesses[:layer]) + thickness / 2.0
                             for layer, thickness in enumerate(thicknesses)]
                self.assert_layer_midpoints(segments, midpoints)
                self.assert_extrusion(segments, thicknesses)

    def test_decimal_multiples_do_not_create_phantom_layers(self):
        cases = ((0.0, math.nextafter(0.3, 0.0)),
                 (0.0, 0.3),
                 (0.0, math.nextafter(0.3, math.inf)),
                 (3.7, 0.3),
                 (10.0, 0.3))
        for z_min, height in cases:
            with self.subTest(z_min=z_min, height=height):
                mesh = self.prism(height, z_min=z_min)
                segments = self.slice(mesh, 0.1, align_to_bed=False)
                self.assert_layer_midpoints(
                    segments, [z_min + z for z in (0.05, 0.15, 0.25)])
                self.assert_extrusion(segments, [0.1, 0.1, 0.1])

    def test_exact_decimal_multiple_does_not_slice_an_extra_plane(self):
        # Both quotients round up despite the exact decimal layer count.
        for z_min, z_max, step, layers in ((0.0, 0.081, 0.009, 9),
                                          (-19.8, -19.737, 0.009, 7)):
            with self.subTest(z_min=z_min, z_max=z_max):
                mesh = self.prism(1.0)
                bottom = mesh.vertices[:, 2] == 0.0
                mesh.vertices[bottom, 2] = z_min
                mesh.vertices[~bottom, 2] = z_max
                with patch.object(slicer, '_slice_contours',
                                  wraps=slicer._slice_contours) as slice_contours:
                    segments = self.slice(mesh, step, include_infill=False)
                self.assertEqual(slice_contours.call_count, layers)
                self.assert_layer_midpoints(
                    segments, [step * (layer + 0.5) for layer in range(layers)])

    def test_aligned_midpoint_between_adjacent_large_z_coordinates(self):
        mesh = self.prism(1.0)
        bottom = mesh.vertices[:, 2] == 0.0
        mesh.vertices[bottom, 2] = 1e15
        mesh.vertices[~bottom, 2] = 1e15 + 0.125
        self.assertEqual(mesh.extents[2], 0.125)
        for step, midpoints, thicknesses in (
                (0.125, [0.0625], [0.125]),
                (0.10, [0.05, 0.1125], [0.10, 0.025]),
                (0.09, [0.045, 0.1075], [0.09, 0.035])):
            with self.subTest(step=step):
                segments = self.slice(mesh, step, include_infill=False)
                self.assert_layer_midpoints(segments, midpoints)
                self.assert_extrusion(segments, thicknesses)

    def test_small_real_remainder_is_retained(self):
        mesh = self.prism(0.30001)
        segments = self.slice(mesh, 0.1, include_infill=False)
        self.assert_layer_midpoints(segments, [0.05, 0.15, 0.25, 0.300005])
        self.assert_extrusion(segments, [0.1, 0.1, 0.1, 0.00001])

    def test_a_full_step_cannot_be_discarded_as_ulp_noise(self):
        # At subnormal magnitudes an entire layer can be only one ULP.
        step = math.ulp(0.0)
        layers = list(slicer._planar_layers(0.0, 2 * step, step))
        self.assertEqual([thickness for _, thickness in layers], [step, step])

    def test_subnanometer_remainder_and_standalone_thin_mesh(self):
        cases = ((0.6000000001, 0.20, 3, 0.60000000005, 1e-10),
                 (1e-8, 0.20, 0, 5e-9, 1e-8))
        for height, step, layer, midpoint, thickness in cases:
            with self.subTest(height=height):
                mesh = self.prism(height)
                segments = self.slice(mesh, step, include_infill=False)
                perimeters = [s for s in segments if s.layer_id == layer
                              and s.kind == 'external_perimeter']
                self.assertEqual(len(perimeters), 1)
                points = perimeters[0].points
                self.assertTrue(all(math.isclose(p.z, midpoint, rel_tol=0.0,
                                                 abs_tol=1e-13) for p in points))
                volume = FILAMENT_AREA * (points[-1].e - points[0].e)
                self.assertTrue(math.isclose(volume, 8.0 * LINE_WIDTH * thickness,
                                             rel_tol=1e-5, abs_tol=0.0), volume)

    def test_bed_alignment_preserves_relative_centers_and_extrusion(self):
        mesh = self.prism(0.60, z_min=7.125)
        raw = self.slice(mesh, 0.25, align_to_bed=False, bed_z=-0.75)
        aligned = self.slice(mesh, 0.25, bed_z=-0.75)
        self.assert_layer_midpoints(raw, [7.25, 7.50, 7.675])
        self.assert_layer_midpoints(aligned, [-0.625, -0.375, -0.20])
        self.assert_extrusion(raw, [0.25, 0.25, 0.10])
        self.assert_extrusion(aligned, [0.25, 0.25, 0.10])

    def test_total_prism_perimeter_volume_matches_analytic_model(self):
        width, depth, height = 0.50, 0.60, 1.10
        mesh = self.prism(height, width=width, depth=depth)
        segments = self.slice(mesh, 0.25, include_infill=False)
        # Both sides are below two line widths, leaving only the perimeter.
        self.assertEqual({segment.kind for segment in segments},
                         {'external_perimeter'})
        volume = FILAMENT_AREA * math.fsum(
            segment.points[-1].e - segment.points[0].e for segment in segments)
        expected = 2.0 * (width + depth) * LINE_WIDTH * height
        self.assertAlmostEqual(volume, expected, places=10)

    def test_partial_top_infill_and_travel(self):
        mesh = self.prism(0.70)
        segments = self.slice(mesh, 0.25, infill=100.0, include_travel=True)
        self.assertEqual({segment.kind for segment in segments
                          if segment.layer_id == 2},
                         {'external_perimeter', 'infill', 'travel'})
        self.assert_layer_midpoints(segments, [0.125, 0.375, 0.60])
        self.assert_extrusion(segments, [0.25, 0.25, 0.20])

    def test_partial_midpoint_is_used_for_the_mesh_intersection(self):
        mesh = self.prism(0.70)
        mesh.vertices[:, 0] += mesh.vertices[:, 2]
        segments = self.slice(mesh, 0.25, include_infill=False)
        points = [point for segment in segments if segment.layer_id == 2
                  for point in segment.points]
        self.assertTrue(points)
        # The shear x'=x+z moves the original [-1, 1] interval by the slice Z.
        self.assertAlmostEqual(min(point.x for point in points), -0.40, places=10)
        self.assertAlmostEqual(max(point.x for point in points), 1.60, places=10)

    def test_real_stl_and_csv_preserve_partial_layer(self):
        mesh = load_stl(ROOT / 'tests' / 'fixtures' / 'automatic_follow_cube.stl')
        self.assertAlmostEqual(mesh.extents[2], 2.0, places=10)
        segments = self.slice(mesh, 0.60, include_infill=False)
        with tempfile.TemporaryDirectory() as directory:
            filename = Path(directory) / 'planar.csv'
            export_csv(segments, filename)
            with filename.open(newline='', encoding='utf-8') as stream:
                rows = list(csv.DictReader(stream))

        self.assertEqual({int(row['layer']) for row in rows}, {0, 1, 2, 3})
        last = [row for row in rows if row['layer'] == '3']
        for row in last:
            self.assertEqual(row['layer_id'], '3')
            self.assertAlmostEqual(float(row['z_mm']), 1.90, places=10)
        self.assertEqual({row['segment_type'] for row in last},
                         {'external_perimeter'})
        volume = FILAMENT_AREA * (float(last[-1]['e_est_mm']) - float(last[0]['e_est_mm']))
        self.assertAlmostEqual(volume, 40.0 * LINE_WIDTH * 0.20, places=10)

    def test_invalid_layer_and_mesh_heights_are_rejected(self):
        for height in (0.0, -0.25, math.nan, math.inf):
            with self.subTest(layer_height=height), self.assertRaises(ValueError):
                self.slice(self.prism(1.0), height)
        with self.assertRaises(ValueError):
            self.slice(self.prism(0.0), 0.25)

    def test_nonfinite_numeric_parameters_are_rejected(self):
        mesh = self.prism(1.0)
        for name in ('feed', 'filament_diameter', 'infill_spacing', 'bed_z'):
            for value in (math.nan, math.inf, -math.inf):
                with self.subTest(parameter=name, value=value):
                    with self.assertRaises(ValueError):
                        slicer.generate_planar_segments(mesh, **{name: value})


class ActivePlanarLayerHeightTests(unittest.TestCase):
    def test_active_planar_layer_height(self):
        # The pipeline also imports archived releases under the name core.
        result = subprocess.run(
            [sys.executable, '-E', '-B', __file__, '-v'],
            cwd=SOURCE, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


def load_tests(loader, _tests, _pattern):
    case = PlanarLayerHeightTests if __name__ == '__main__' else ActivePlanarLayerHeightTests
    return loader.loadTestsFromTestCase(case)


if __name__ == '__main__':
    unittest.main()
