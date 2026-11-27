"""Graph and STL regressions for deterministic planar contours."""

import math
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import trimesh


ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
TOL = 1e-6
SQUARE = ((0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0))

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    from core import slicer
    from core.mesh_io import load_stl


def edges(points, *, closed=True):
    following = (*points[1:], points[0]) if closed else points[1:]
    return [(np.array(first), np.array(second))
            for first, second in zip(points, following)]


def contour_coordinates(contours):
    return tuple(tuple(tuple(point) for point in path) for path in contours)


def area(path):
    # Translation before the determinants avoids cancellation at large X/Y.
    local = np.asarray(path) - path[0]
    return 0.5 * math.fsum(x * v - u * y
                           for (x, y), (u, v) in zip(local, local[1:]))


class PlanarContourTopologyTests(unittest.TestCase):
    def closed_contour(self, paths, vertices=None):
        self.assertEqual(len(paths), 1)
        path = paths[0]
        np.testing.assert_array_equal(path[0], path[-1])
        unique = {tuple(point) for point in path[:-1]}
        self.assertGreaterEqual(len(unique), 3)
        self.assertEqual(len(unique), len(path) - 1)
        if vertices is not None:
            self.assertEqual(unique, set(vertices))
        return path

    def assert_diagnostics(self, error, code, *, layer=None):
        self.assertIsInstance(error, slicer.ContourTopologyError)
        self.assertIsInstance(error.diagnostics, list)
        matching = [item for item in error.diagnostics if item['code'] == code]
        self.assertTrue(matching, error.diagnostics)
        for item in matching:
            self.assertIsInstance(item['component'], int)
            self.assertGreaterEqual(item['component'], 0)
            if layer is not None:
                self.assertEqual(item['layer'], layer)

    def assert_fault(self, segments, code, tolerance=TOL):
        with self.assertRaises(ValueError) as raised:
            slicer._connect_segments(segments, tolerance)
        self.assert_diagnostics(raised.exception, code)
        diagnostics = []
        self.assertEqual(
            slicer._connect_segments(segments, tolerance, diagnostics=diagnostics), [])
        self.assertIn((code, 0), [(item['code'], item['component']) for item in diagnostics])

    def test_closed_triangle(self):
        vertices = ((0.0, 0.0), (4.0, 0.0), (1.0, 3.0))
        path = self.closed_contour(slicer._connect_segments(edges(vertices), TOL), vertices)
        self.assertAlmostEqual(abs(area(path)), 6.0)

    def test_closed_square(self):
        path = self.closed_contour(slicer._connect_segments(edges(SQUARE), TOL), SQUARE)
        self.assertAlmostEqual(abs(area(path)), 16.0)

    def test_open_three_segment_chain(self):
        self.assert_fault(edges(SQUARE, closed=False), 'OPEN_CHAIN')

    def test_nearly_closed_endpoints_across_rounding_boundary(self):
        points = ((0.49, 0.0), (5.0, 0.0), (5.0, 5.0),
                  (0.0, 5.0), (0.51, 0.0))
        self.closed_contour(slicer._connect_segments(edges(points, closed=False), 1.0))

    def test_same_rounded_cell_does_not_close_a_wider_gap(self):
        points = ((-0.45, -0.45), (5.0, 0.0), (5.0, 5.0),
                  (0.0, 5.0), (0.45, 0.45))
        self.assertGreater(math.dist(points[0], points[-1]), 1.0)
        self.assert_fault(edges(points, closed=False), 'OPEN_CHAIN', 1.0)

    def test_t_branch(self):
        spokes = (((0.0, 0.0), (4.0, 0.0)), ((0.0, 0.0), (-4.0, 0.0)),
                  ((0.0, 0.0), (0.0, 4.0)))
        segments = [(np.array(first), np.array(second)) for first, second in spokes]
        self.assert_fault(segments, 'BRANCHED_GRAPH')

    def test_degree_four_vertex_shared_by_two_cycles(self):
        first = ((0.0, 0.0), (4.0, 0.0), (0.0, 4.0))
        second = ((0.0, 0.0), (-4.0, 0.0), (0.0, -4.0))
        self.assert_fault(edges(first) + edges(second), 'BRANCHED_GRAPH')

    def test_two_disjoint_closed_components(self):
        second = tuple((x + 8.0, y) for x, y in SQUARE)
        paths = slicer._connect_segments(edges(SQUARE) + edges(second), TOL)
        self.assertEqual(len(paths), 2)
        components = {frozenset(map(tuple, path[:-1])) for path in paths}
        self.assertEqual(components, {frozenset(SQUARE), frozenset(second)})
        for path in paths:
            self.closed_contour([path])

    def test_outer_boundary_and_hole_remain_separate(self):
        hole = ((1.0, 1.0), (3.0, 1.0), (3.0, 3.0), (1.0, 3.0))
        paths = slicer._connect_segments(edges(hole) + edges(SQUARE), TOL)
        self.assertEqual(sorted(area(path) for path in paths), [-4.0, 16.0])
        for path in paths:
            self.closed_contour([path])

    def test_duplicate_edge_in_both_directions(self):
        square = edges(SQUARE)
        for duplicate in (square[0], square[0][::-1]):
            with self.subTest(duplicate=duplicate):
                self.assert_fault(square + [duplicate], 'DUPLICATE_EDGE')

    def test_reverse_single_valid_edge(self):
        square = edges(SQUARE)
        expected = contour_coordinates(slicer._connect_segments(square, TOL))
        square[1] = square[1][::-1]
        actual = slicer._connect_segments(square, TOL)
        self.closed_contour(actual, SQUARE)
        self.assertEqual(contour_coordinates(actual), expected)

    def test_zero_length_edge(self):
        point = np.array((0.0, 0.0))
        self.assert_fault([(point, point.copy())], 'ZERO_LENGTH_EDGE')

    def test_self_crossing_bow_tie(self):
        vertices = ((0.0, 0.0), (4.0, 4.0), (0.0, 4.0), (4.0, 0.0))
        self.assert_fault(edges(vertices), 'SELF_INTERSECTION')

    def test_positive_but_sub_tolerance_area(self):
        vertices = ((0.0, 0.0), (0.002, 0.0), (0.001, 1e-13))
        self.assertLess(0.002 * 1e-13 / 2.0, TOL**2)
        self.assert_fault(edges(vertices), 'DEGENERATE_CONTOUR')

    def test_overlapping_edges_with_nonzero_area(self):
        vertices = ((0.0, 0.0), (5.0, 0.0), (2.0, 0.0),
                    (2.0, 3.0), (0.0, 3.0))
        self.assert_fault(edges(vertices), 'OVERLAPPING_EDGE')

    def test_seeded_edge_shuffle_and_reversal(self):
        triangle = ((8.0, 0.0), (12.0, 0.0), (9.0, 3.0))
        segments = edges(SQUARE) + edges(triangle)
        expected = contour_coordinates(slicer._connect_segments(segments, TOL))
        self.assertEqual(len(expected), 2)
        rng = random.Random(20261126)
        for _ in range(24):
            permuted = [segment[::-1] if rng.getrandbits(1) else segment for segment in segments]
            rng.shuffle(permuted)
            self.assertEqual(
                contour_coordinates(slicer._connect_segments(permuted, TOL)), expected)

    def test_large_absolute_coordinates_small_local_polygon(self):
        size = 0.125
        vertices = tuple((1e12 + x, -1e12 + y)
                         for x, y in ((0, 0), (size, 0), (size, size), (0, size)))
        path = self.closed_contour(slicer._connect_segments(edges(vertices), 1e-8),
                                   vertices)
        self.assertAlmostEqual(abs(area(path)), size**2)

    def test_inclusive_tolerance_boundary(self):
        tolerance = 0.5
        for gap in (math.nextafter(tolerance, 0.0), tolerance,
                    math.nextafter(tolerance, math.inf)):
            with self.subTest(gap=gap):
                points = (*SQUARE, (-gap, 0.0))
                segments = edges(points, closed=False)
                if gap <= tolerance:
                    self.closed_contour(slicer._connect_segments(segments, tolerance))
                else:
                    self.assert_fault(segments, 'OPEN_CHAIN', tolerance)

    def test_proximity_chain_does_not_merge_endpoints_beyond_tolerance(self):
        first, bridge, last = (0.0, 0.0), (0.75, -0.1), (1.5, 0.0)
        for endpoint in (first, last):
            self.assertLess(math.dist(endpoint, bridge), 1.0)
        self.assertGreater(math.dist(first, last), 1.0)
        chain = edges((first, (5.0, 0.0), (5.0, 5.0), (0.0, 5.0), last),
                      closed=False)
        stray = edges((bridge, (0.75, -4.0)), closed=False)
        self.assert_fault(chain + stray, 'AMBIGUOUS_VERTEX', 1.0)

    def test_separate_graph_loops_cross_or_touch(self):
        crossing = ((2.0, -2.0), (6.0, -2.0), (6.0, 2.0), (2.0, 2.0))
        touching = ((2.0, 0.0), (1.0, -2.0), (3.0, -2.0))
        for vertices in (crossing, touching):
            with self.subTest(vertices=vertices):
                segments = edges(SQUARE) + edges(vertices)
                self.assert_fault(segments, 'INTERSECTING_CONTOURS')
                diagnostics = []
                slicer._connect_segments(segments, TOL, diagnostics=diagnostics)
                self.assertEqual(
                    {item['component'] for item in diagnostics
                     if item['code'] == 'INTERSECTING_CONTOURS'}, {0, 1})

    def test_valid_and_bad_components_mixed(self):
        broken = tuple((x + 8.0, y) for x, y in SQUARE)
        segments = edges(broken, closed=False) + edges(SQUARE)
        diagnostics = []
        valid = slicer._connect_segments(segments, TOL, diagnostics=diagnostics)
        self.closed_contour(valid, SQUARE)
        self.assertEqual([item['code'] for item in diagnostics], ['OPEN_CHAIN'])
        with self.assertRaises(ValueError) as raised:
            slicer._connect_segments(segments, TOL)
        self.assert_diagnostics(raised.exception, 'OPEN_CHAIN')
        self.assertEqual(raised.exception.diagnostics, diagnostics)

    def test_diagnostics_are_invariant_under_edge_order_and_direction(self):
        branch = [(np.array((0.0, 0.0)), np.array((-2.0, 0.0)))]
        segments = edges(SQUARE) + branch + [edges(SQUARE)[1][::-1]]
        diagnostics, permuted_diagnostics = [], []
        self.assertEqual(slicer._connect_segments(segments, TOL, diagnostics=diagnostics), [])
        self.assertEqual(slicer._connect_segments(
            [pair[::-1] for pair in reversed(segments)], TOL,
            diagnostics=permuted_diagnostics), [])
        self.assertEqual(diagnostics, permuted_diagnostics)


class PlanarContourStlTests(unittest.TestCase):
    @staticmethod
    def export_load(mesh):
        with tempfile.TemporaryDirectory() as directory:
            filename = Path(directory) / 'topology.stl'
            filename.write_bytes(mesh.export(file_type='stl'))
            return load_stl(filename)

    def test_reference_box_stl_keeps_geometry_and_extrusion(self):
        mesh = load_stl(ROOT / 'tests' / 'fixtures' / 'automatic_follow_cube.stl')
        segments = slicer.generate_planar_segments(
            mesh, layer_height=0.5, include_infill=False, path_step_mm=1.0,
            cross_section_model='RECTANGULAR_V1')
        perimeters = [item for item in segments if item.kind == 'external_perimeter']
        self.assertEqual([item.layer_id for item in perimeters], [0, 1, 2, 3])
        filament_area = math.pi * (1.75 / 2.0)**2
        for layer, item in enumerate(perimeters):
            coordinates = [(p.x, p.y, p.z) for p in item.points]
            self.assertEqual(coordinates[0], coordinates[-1])
            self.assertTrue(all(z == 0.25 + 0.5 * layer for _x, _y, z in coordinates))
            length = math.fsum(math.dist(first, second)
                               for first, second in zip(coordinates, coordinates[1:]))
            self.assertAlmostEqual(length, 40.0)
            volume = filament_area * (item.points[-1].e - item.points[0].e)
            self.assertAlmostEqual(volume, 40.0 * 0.4 * 0.5)

    def test_closed_stl_cut_through_shared_equatorial_edges(self):
        vertices = ((1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0),
                    (0, 0, 1), (0, 0, -1))
        faces = ((0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4),
                 (1, 0, 5), (2, 1, 5), (3, 2, 5), (0, 3, 5))
        mesh = self.export_load(trimesh.Trimesh(vertices, faces, process=False))
        self.assertTrue(mesh.is_watertight)
        segments = slicer.generate_planar_segments(mesh, layer_height=2.0, path_step_mm=1.0)
        perimeters = [item for item in segments if item.kind == 'external_perimeter']
        self.assertEqual(len(perimeters), 1)
        coordinates = [(point.x, point.y) for point in perimeters[0].points]
        self.assertEqual(coordinates[0], coordinates[-1])
        self.assertAlmostEqual(math.fsum(math.dist(first, second)
                                         for first, second in zip(coordinates, coordinates[1:])),
                               4.0 * math.sqrt(2.0))

    def test_same_side_shared_edge_is_a_tangent_on_a_closed_stl(self):
        box = trimesh.creation.box(extents=(4.0, 4.0, 2.0))
        vertices = ((10.0, 0.0, 0.0), (12.0, 0.0, 0.0),
                    (10.0, 2.0, 1.0), (10.0, -2.0, 1.0))
        faces = ((0, 1, 2), (1, 0, 3), (0, 2, 3), (2, 1, 3))
        tetrahedron = trimesh.Trimesh(vertices, faces, process=False)
        mesh = self.export_load(trimesh.util.concatenate((box, tetrahedron)))
        self.assertTrue(mesh.is_watertight)
        segments = slicer.generate_planar_segments(mesh, layer_height=2.0, path_step_mm=1.0)
        perimeters = [segment for segment in segments if segment.kind == 'external_perimeter']
        self.assertEqual(len(perimeters), 1)
        self.assertTrue(all(point.x <= 2.0 for point in perimeters[0].points))

    def test_reference_torus_stl_preserves_inner_and_outer_paths(self):
        filename = (ROOT / 'headless_results' / 'task_02_07_06b_vis_01'
                    / 'models' / 'demo_torus.stl')
        mesh = load_stl(filename)
        segments = slicer.generate_planar_segments(
            mesh, layer_height=12.0, include_infill=False, path_step_mm=2.0)
        perimeters = [item for item in segments if item.kind == 'external_perimeter']
        self.assertEqual(sorted(item.layer_id for item in perimeters), [0, 0, 1, 1])
        for layer in (0, 1):
            paths = [[(point.x, point.y) for point in item.points]
                     for item in perimeters if item.layer_id == layer]
            for path in paths:
                self.assertEqual(path[0], path[-1])
            max_radii = sorted(max(math.hypot(x, y) for x, y in path) for path in paths)
            # A 40 mm major radius and 12 mm tube radius at 6 mm axial offset.
            delta = math.sqrt(12.0**2 - 6.0**2)
            for measured, expected in zip(max_radii, (40.0 - delta, 40.0 + delta)):
                self.assertAlmostEqual(measured, expected, delta=0.25)

    def test_open_stl_reports_affected_layer_and_returns_no_path(self):
        base = trimesh.creation.box(extents=(4.0, 4.0, 1.0))
        open_top = base.copy()
        open_top.update_faces(open_top.face_normals[:, 0] < 0.9)
        open_top.apply_translation((0.0, 0.0, 1.0))
        mesh = self.export_load(trimesh.util.concatenate([base, open_top]))
        self.assertFalse(mesh.is_watertight)
        with self.assertRaises(ValueError) as raised:
            slicer.generate_planar_segments(mesh, layer_height=1.0, path_step_mm=1.0)
        self.assertIsInstance(raised.exception, slicer.ContourTopologyError)
        self.assertIn(('OPEN_CHAIN', 1, 0),
                      [(item['code'], item['layer'], item['component'])
                       for item in raised.exception.diagnostics])

    def test_distinct_stl_shells_with_coincident_cut_edges_are_rejected(self):
        outer = trimesh.creation.box(extents=(4.0, 4.0, 2.0))
        coincident = trimesh.creation.box(extents=(4.0, 4.0, 1.0))
        unrelated = outer.copy().apply_translation((8.0, 0.0, 0.0))
        mesh = self.export_load(trimesh.util.concatenate([outer, coincident, unrelated]))
        self.assertTrue(mesh.is_watertight)
        with self.assertRaises(ValueError) as raised:
            slicer.generate_planar_segments(mesh, layer_height=2.0, path_step_mm=1.0)
        self.assertIsInstance(raised.exception, slicer.ContourTopologyError)
        self.assertIn(('DUPLICATE_EDGE', 0),
                      [(item['code'], item['layer']) for item in raised.exception.diagnostics])


class ActivePlanarContourTopologyTests(unittest.TestCase):
    def test_active_planar_contour_topology(self):
        # Archived versions also register a core package during pipeline discovery.
        result = subprocess.run(
            [sys.executable, '-E', '-B', __file__, '-v'],
            cwd=SOURCE, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


def load_tests(loader, _tests, _pattern):
    if __name__ != '__main__':
        return loader.loadTestsFromTestCase(ActivePlanarContourTopologyTests)
    return unittest.TestSuite(loader.loadTestsFromTestCase(case)
                              for case in (PlanarContourTopologyTests, PlanarContourStlTests))


if __name__ == '__main__':
    unittest.main()
