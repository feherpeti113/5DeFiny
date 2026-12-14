"""TASK-MATH-10: perimeter centreline offset (kernel + planar slicer integration)."""

import math
from pathlib import Path
import sys
import unittest

import numpy as np
import trimesh

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    from core import slicer
    from core.slicing import extrusion_math
    from core.slicing import perimeter_offset as po
    from core.slicing.planar_contours import ContourTopologyError
    from core.slicing.planar_infill import validate_rings

D = 0.2
TOL = 1e-6


def square(x0, y0, x1, y1, clockwise=False):
    ring = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    ring = ring[::-1] if clockwise else ring
    return [*ring, ring[0]]


def length(ring):
    ring = np.asarray(ring, float)
    return float(np.sum(np.linalg.norm(np.diff(ring, axis=0), axis=1)))


def area(ring):
    ring = np.asarray(ring, float)[:-1]
    x, y = ring[:, 0], ring[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def inside(points, rings):
    """Even-odd membership of points in the region bounded by closed rings."""
    points = np.asarray(points, float)
    hit = np.zeros(len(points), dtype=bool)
    for ring in rings:
        ring = np.asarray(ring, float)
        a, b = ring[:-1], ring[1:]
        for (ax, ay), (bx, by) in zip(a, b):
            straddle = (ay > points[:, 1]) != (by > points[:, 1])
            with np.errstate(divide='ignore', invalid='ignore'):
                x = ax + (points[:, 1] - ay) * (bx - ax) / (by - ay)
            hit ^= straddle & (points[:, 0] < x)
    return hit


def boundary_distance(points, rings):
    points = np.asarray(points, float)
    best = np.full(len(points), np.inf)
    for ring in rings:
        ring = np.asarray(ring, float)
        a, b = ring[:-1], ring[1:]
        ab = b - a
        t = np.clip(((points[:, None, :] - a) * ab).sum(2) / (ab * ab).sum(1), 0, 1)
        closest = a + t[..., None] * ab
        best = np.minimum(best, np.linalg.norm(points[:, None, :] - closest, axis=2).min(1))
    return best


def frame_mesh(outer=20.0, hole=(8.0, 12.0), height=1.0):
    """Watertight plate with a square through-hole (no boolean backend needed)."""
    o = [(0, 0), (outer, 0), (outer, outer), (0, outer)]
    i = [(hole[0], hole[0]), (hole[1], hole[0]), (hole[1], hole[1]), (hole[0], hole[1])]
    vertices = [(*p, 0.0) for p in o + i] + [(*p, height) for p in o + i]
    faces = []
    for k in range(4):
        n = (k + 1) % 4
        ob, ib, ot, it = k, 4 + k, 8 + k, 12 + k
        obn, ibn, otn, itn = n, 4 + n, 8 + n, 12 + n
        faces += [(ob, ibn, obn), (ob, ib, ibn)]          # bottom annulus
        faces += [(ot, otn, itn), (ot, itn, it)]          # top annulus
        faces += [(ob, obn, otn), (ob, otn, ot)]          # outer wall
        faces += [(ib, itn, ibn), (ib, it, itn)]          # hole wall
    mesh = trimesh.Trimesh(vertices, faces, process=True)   # faces wound outward
    return mesh


class KernelTest(unittest.TestCase):
    def offset(self, contours, d=D, **kw):
        stats = {}
        out = po.offset_rings(contours, d, TOL, stats=stats, **kw)
        if out:
            validate_rings([np.asarray(r)[:-1] for r in out], TOL)
        return out, stats

    def test_rectangle_analytic(self):
        out, stats = self.offset([square(0, 0, 20, 20)])
        self.assertEqual(len(out), 1)
        np.testing.assert_allclose(out[0], square(0.2, 0.2, 19.8, 19.8), rtol=0, atol=1e-12)
        self.assertAlmostEqual(length(out[0]), 78.4, places=12)
        self.assertAlmostEqual(area(out[0]), 19.6 ** 2, places=10)
        self.assertEqual(stats['source_island'], [0])

    def test_square_hole_grows_with_miter_corners(self):
        out, stats = self.offset([square(0, 0, 20, 20), square(8, 8, 12, 12, clockwise=True)])
        self.assertEqual(len(out), 2)
        hole = [r for r in out if area(r) < 0][0]
        np.testing.assert_allclose(hole, [(7.8, 7.8), (7.8, 12.2), (12.2, 12.2), (12.2, 7.8),
                                          (7.8, 7.8)], rtol=0, atol=1e-12)
        self.assertAlmostEqual(length(hole), 17.6, places=12)
        self.assertEqual((stats['miter_joins'], stats['source_island']), (4, [0, 0]))

    def test_zero_offset_is_identity(self):
        rings = [square(0, 0, 20, 20), square(8, 8, 12, 12, clockwise=True)]
        out = po.offset_rings(rings, 0.0, TOL)
        for got, want in zip(out, rings):
            self.assertTrue(np.array_equal(got, np.asarray(want, float)))

    def test_invalid_input(self):
        ring = [square(0, 0, 1, 1)]
        for d in (-0.1, math.nan, math.inf):
            self.assertRaises(ValueError, po.offset_rings, ring, d, TOL)
        self.assertRaises(ValueError, po.offset_rings, ring, D, 0.0)
        self.assertRaises(ValueError, po.offset_rings, ring, D, TOL, miter_limit=0.5)
        self.assertRaises(ValueError, po.offset_rings, [[(0, 0), (1, math.nan), (1, 1)]], D, TOL)
        bowtie = [(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)]
        self.assertRaises(ContourTopologyError, po.offset_rings, [bowtie], D, TOL)
        self.assertEqual(po.offset_rings([], D, TOL), [])

    def test_collapse_and_empty_output(self):
        for ring in (square(0, 0, 20, 0.3), square(0, 0, 0.39, 0.39)):
            out, stats = self.offset([ring])
            self.assertEqual((out, stats['collapsed_islands']), ([], [0]))
        out, _ = self.offset([square(0, 0, 0.41, 0.41)])
        np.testing.assert_allclose(out[0], square(0.2, 0.2, 0.21, 0.21), rtol=0, atol=1e-12)

    def test_concave_reflex_miter_and_square_join(self):
        l_shape = [(0, 0), (10, 0), (10, 4), (4, 4), (4, 10), (0, 10), (0, 0)]
        out, stats = self.offset([l_shape], 0.5)
        np.testing.assert_allclose(out[0], [(0.5, 0.5), (9.5, 0.5), (9.5, 3.5), (3.5, 3.5),
                                            (3.5, 9.5), (0.5, 9.5), (0.5, 0.5)], atol=1e-12)
        self.assertEqual(stats['miter_joins'], 1)
        # narrow V notch (reflex turn > 120°): square cut, extension bounded
        notch = [(0, 0), (10, 0), (10, 10), (5.2, 10), (5, 2), (4.8, 10), (0, 10), (0, 0)]
        out, stats = self.offset([notch], 0.3)
        self.assertGreaterEqual(stats['square_joins'], 1)
        self.assertLessEqual(stats['max_join_extension'], po.DEFAULT_MITER_LIMIT + 1e-12)
        self.assertTrue(np.all(boundary_distance(out[0], [notch]) >= 0.3 - 1e-9))

    def test_acute_triangle_matches_incentre_homothety(self):
        tri = np.array([(0.0, 0.0), (10.0, 0.0), (10.0, 0.5)])
        a, b, c = (np.linalg.norm(tri[(k + 1) % 3] - tri[(k + 2) % 3]) for k in range(3))
        incentre = (a * tri[0] + b * tri[1] + c * tri[2]) / (a + b + c)
        r = 2 * abs(area([*tri, tri[0]])) / (a + b + c)
        for d in (0.05, 0.2):
            out, _ = self.offset([[*tri, tri[0]]], d)
            want = incentre + (tri - incentre) * (r - d) / r
            got = np.asarray(out[0])[:-1]
            for vertex in want:
                self.assertLess(np.linalg.norm(got - vertex, axis=1).min(), 1e-9)
        self.assertEqual(self.offset([[*tri, tri[0]]], r * 1.01)[0], [])

    def test_narrow_neck_splits_region(self):
        dumbbell = [(0, 0), (10, 0), (10, 4.85), (12, 4.85), (12, 0), (22, 0), (22, 10),
                    (12, 10), (12, 5.15), (10, 5.15), (10, 10), (0, 10), (0, 0)]
        out, stats = self.offset([dumbbell])
        self.assertEqual(len(out), 2)
        self.assertEqual(stats['source_island'], [0, 0])
        self.assertGreater(stats['crossings'], 4)
        for ring in out:
            self.assertTrue(np.all(boundary_distance(ring, [dumbbell]) >= D - 1e-9))
        wide = [(x, 4.7 if y == 4.85 else 5.3 if y == 5.15 else y) for x, y in dumbbell]
        self.assertEqual(len(self.offset([wide])[0]), 1)

    def test_holes_merge_and_hole_meets_outer(self):
        outer = square(0, 0, 20, 20)
        close = [outer, square(4, 4, 8, 8, True), square(8.3, 4, 12, 8, True)]
        out, _ = self.offset(close)
        self.assertEqual(sorted(area(r) > 0 for r in out), [False, True])  # one merged hole
        apart = [outer, square(4, 4, 8, 8, True), square(8.5, 4, 12, 8, True)]
        self.assertEqual(len(self.offset(apart)[0]), 3)
        near_edge = [outer, square(5, 0.3, 10, 6, True)]                   # gap 0.3 < 2d
        out, _ = self.offset(near_edge)
        self.assertEqual(len(out), 1)
        self.assertGreater(area(out[0]), 0)

    def test_island_in_hole_keeps_nesting_and_ownership(self):
        rings = [square(0, 0, 20, 20), square(5, 5, 15, 15, True), square(8, 8, 12, 12)]
        out, stats = self.offset(rings)
        signs = sorted((round(abs(area(r)), 6), bool(area(r) > 0)) for r in out)
        self.assertEqual(signs, [(12.96, True), (108.16, False), (384.16, True)])
        owner = {round(abs(area(r)), 6): s for r, s in zip(out, stats['source_island'])}
        self.assertEqual((owner[384.16], owner[108.16], owner[12.96]), (0, 0, 2))

    def test_permutation_rotation_orientation_invariance(self):
        rings = [square(0, 0, 20, 20), square(8, 8, 12, 12, True),
                 [(13, 2), (18, 2), (18, 9), (16, 4), (13, 9), (13, 2)]]
        want, _ = self.offset([square(0, 0, 20, 20), rings[1], rings[2]])
        variants = [rings[::-1], [rings[0], rings[2], rings[1]],
                    [r[:-1][::-1] + [r[:-1][::-1][0]] for r in rings],
                    [r[2:-1] + r[:2] + [r[2]] for r in rings]]
        for variant in variants:
            got, _ = self.offset(variant)
            self.assertEqual(len(got), len(want))
            for g, w in zip(got, want):
                self.assertTrue(np.array_equal(g, w))
        again, _ = self.offset(rings)
        self.assertTrue(all(np.array_equal(a, b) for a, b in zip(again, want)))

    def test_distance_oracle_random_star_polygons(self):
        rng = np.random.default_rng(20261129)
        for case in range(12):
            k = int(rng.integers(5, 40))
            angles = np.sort(rng.uniform(0, 2 * np.pi, k))
            radii = rng.uniform(2.0, 10.0, k)
            outer = np.c_[radii * np.cos(angles), radii * np.sin(angles)]
            hole = 0.8 * np.c_[np.cos(angles[::3]), np.sin(angles[::3])][::-1]
            contours = [[*outer, outer[0]]] + ([[*hole, hole[0]]] if len(hole) >= 3 else [])
            for d in (0.1, 0.35, 0.9):
                try:
                    out, _ = self.offset(contours, d)
                except po.PerimeterOffsetError as exc:      # explicit, never silent
                    self.assertTrue(exc.diagnostics)
                    continue
                if out:
                    vertices = np.concatenate([np.asarray(r) for r in out])
                    self.assertTrue(np.all(boundary_distance(vertices, contours) >= d - 1e-9))
                    self.assertTrue(np.all(inside(vertices, contours)))
                grid = np.stack(np.meshgrid(np.linspace(-10, 10, 81),
                                            np.linspace(-10, 10, 81)), -1).reshape(-1, 2)
                material = inside(grid, contours)
                dist = boundary_distance(grid, contours)
                result = inside(grid, out) if out else np.zeros(len(grid), bool)
                self.assertFalse(np.any(result & ~material), case)
                self.assertFalse(np.any(result & (dist < d - 1e-9)), case)
                must = material & (dist > 2.0 * d + 1e-9)
                self.assertFalse(np.any(must & ~result), (case, d))


class SlicerIntegrationTest(unittest.TestCase):
    W, H = 0.4, 0.5

    def slice(self, mesh, placement, **kw):
        return slicer.generate_planar_segments(
            mesh, layer_height=self.H, line_width=self.W, path_step_mm=5.0,
            return_alignment=True, perimeter_placement=placement, **kw)

    def perimeters(self, segments, layer):
        rings = {}
        for s in segments:
            if s.kind == 'external_perimeter' and s.layer_id == layer:
                rings.setdefault(s.island_id, []).extend((p.x, p.y) for p in s.points)
        return [np.asarray(r) for r in rings.values()]

    def test_default_placement_and_unknown_value(self):
        mesh = trimesh.creation.box((20, 20, 1.0))
        default = slicer.generate_planar_segments(mesh, layer_height=self.H, path_step_mm=5.0)
        explicit, alignment = self.slice(mesh, slicer.PERIMETER_BOUNDARY)
        self.assertEqual([(s.kind, s.points) for s in default],
                         [(s.kind, s.points) for s in explicit])
        self.assertNotIn('perimeter', alignment)
        self.assertRaises(ValueError, self.slice, mesh, 'MITER')

    def test_box_end_to_end_geometry_and_extrusion(self):
        mesh = trimesh.creation.box((20, 20, 1.0))
        mesh.apply_translation((10, 10, 0.5))
        segments, alignment = self.slice(mesh, slicer.PERIMETER_HALF_WIDTH_INSET,
                                         include_travel=True)
        area_f = math.pi * (1.75 / 2) ** 2
        for layer in (0, 1):
            ring = self.perimeters(segments, layer)[0]
            self.assertAlmostEqual(ring[:, 0].min(), 0.2, places=9)
            self.assertAlmostEqual(ring[:, 1].max(), 19.8, places=9)
            per = [s for s in segments if s.kind == 'external_perimeter' and s.layer_id == layer]
            path = np.array([(p.x, p.y) for s in per for p in s.points])
            self.assertAlmostEqual(length(path), 78.4, places=9)
            e = [p.e for s in per for p in s.points]
            self.assertAlmostEqual(e[-1] - e[0], self.W * self.H * 78.4 / area_f, places=9)
            infill = np.array([(p.x, p.y) for s in segments if s.kind == 'infill'
                               and s.layer_id == layer for p in s.points])
            self.assertTrue(np.all(boundary_distance(infill, [ring]) >= self.W - 1e-5))
            self.assertTrue(np.all(inside(infill, [ring])))
        for s in segments:
            if not s.extruding:
                self.assertEqual(s.points[0].e, s.points[-1].e)
        info = alignment['perimeter']
        self.assertEqual((info['placement'], info['offset_mm']), ('HALF_WIDTH_INSET_V1', 0.2))
        self.assertEqual(alignment['extrusion']['cross_section_model'],
                         extrusion_math.DEFAULT_MODEL)

    def test_hole_and_island_end_to_end(self):
        island = trimesh.creation.box((2, 2, 1.0))
        island.apply_translation((10, 10, 0.5))
        mesh = trimesh.util.concatenate([frame_mesh(), island])
        segments, alignment = self.slice(mesh, slicer.PERIMETER_HALF_WIDTH_INSET)
        rings = sorted(self.perimeters(segments, 0), key=lambda r: -np.ptp(r[:, 0]))
        spans = [(round(r[:, 0].min(), 9), round(r[:, 0].max(), 9)) for r in rings]
        self.assertEqual(spans, [(0.2, 19.8), (7.8, 12.2), (9.2, 10.8)])
        for r in rings:
            self.assertTrue(np.array_equal(r[0], r[-1]))           # closed, starts at seam
        infill = np.array([(p.x, p.y) for s in segments if s.kind == 'infill'
                           and s.layer_id == 0 for p in s.points])
        self.assertTrue(np.all(inside(infill, rings)))             # rings are closed paths
        self.assertTrue(np.all(boundary_distance(infill, rings) >= self.W - 1e-5))
        self.assertEqual([layer['output_rings'] for layer in alignment['perimeter']['layers']],
                         [3, 3])

    def test_offset_failure_is_reported_with_layer(self):
        original = po.offset_rings

        def failing(*args, **kw):
            raise po.PerimeterOffsetError([{'component': 0, 'code': 'TOUCHING_BOUNDARY',
                                             'layer': None, 'slice_z_mm': None}])
        po.offset_rings = failing
        try:
            with self.assertRaises(po.PerimeterOffsetError) as ctx:
                self.slice(trimesh.creation.box((5, 5, 1.0)), slicer.PERIMETER_HALF_WIDTH_INSET)
        finally:
            po.offset_rings = original
        self.assertEqual(ctx.exception.diagnostics[0]['layer'], 0)
        self.assertIn('0. réteg', str(ctx.exception))


CHILD_CASES = ('KernelTest', 'SlicerIntegrationTest')


class ActivePerimeterOffsetTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_perimeter_offset(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActivePerimeterOffsetTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActivePerimeterOffsetTests, CHILD_CASES)
