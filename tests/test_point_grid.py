"""TASK-MATH-09: grid fixed-radius support search == exhaustive pairwise search."""

from fractions import Fraction
import hashlib
from pathlib import Path
import struct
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
    from core.slicing import point_grid as pg


def independent(current, support, radius):
    """Per-pair Python evaluation of fl(dx*dx + dy*dy) <= fl(r*r)."""
    rr = radius * radius
    mask = []
    for cx, cy in np.asarray(current, dtype=float).reshape(-1, 2).tolist():
        mask.append(any((cx - px) * (cx - px) + (cy - py) * (cy - py) <= rr
                        for px, py in np.asarray(support, dtype=float).reshape(-1, 2).tolist()))
    return np.array(mask, dtype=bool)


def digest(segments):
    h = hashlib.sha256()
    for s in segments:
        h.update(repr((s.kind, s.layer_id, s.island_id, bool(s.extruding))).encode())
        h.update(b''.join(struct.pack('<9d', p.layer, p.x, p.y, p.z, p.nx, p.ny, p.nz, p.e,
                                      p.f) for p in s.points))
    return h.hexdigest()


class KernelTest(unittest.TestCase):
    def check(self, current, support, radius, mode='grid', **kw):
        grid = pg.SupportGrid(support, radius, **kw)
        if mode is not None:
            self.assertEqual(grid.mode, mode, grid.reason)
        got = grid.coverage(current)
        self.assertEqual(got, pg.coverage_exhaustive(current, support, radius))
        mask = grid.covered(current)
        if mask is not None and len(np.asarray(current).reshape(-1, 2)) <= 400:
            self.assertTrue(np.array_equal(mask, independent(current, support, radius)))
        return grid, got

    def test_empty(self):
        self.check(np.empty((0, 2)), [(0.0, 0.0)], 0.4)
        self.check([(0.0, 0.0)], np.empty((0, 2)), 0.4)
        self.assertEqual(pg.SupportGrid([], 0.4).coverage([(1.0, 1.0)]), 0.0)

    def test_radius_boundary_and_ulp(self):
        r = 0.5
        for d in (0.5, np.nextafter(0.5, 1.0), np.nextafter(0.5, 0.0)):
            for direction in ((1, 0), (0, -1), (-1, 0)):
                p = (direction[0] * d, direction[1] * d)
                _, got = self.check([p], [(0.0, 0.0)], r)
                self.assertEqual(got, 1.0 if d <= 0.5 else 0.0)

    def test_float_predicate_not_real_distance(self):
        # pairs whose rounded squared distance passes although the real one exceeds r
        rng = np.random.default_rng(3)
        found = 0
        for _ in range(20000):
            r = float(rng.uniform(0.1, 1.0))
            a = float(rng.uniform(-1, 1))
            dx = float(rng.uniform(0, r))
            dy = float(np.sqrt(max(r * r - dx * dx, 0.0)))
            dy = float(np.nextafter(dy, 2.0))
            cx, cy = a + dx, dy
            fl_ok = (cx - a) * (cx - a) + cy * cy <= r * r
            exact = (Fraction(cx) - Fraction(a)) ** 2 + Fraction(cy) ** 2 <= Fraction(r) ** 2
            if fl_ok != exact:
                found += 1
                self.check([(cx, cy)], [(a, 0.0)], r)
        self.assertGreater(found, 0)

    def test_cell_boundaries_negative_coordinates(self):
        r = 0.4
        h = 1.25 * r
        xs = []
        for k in range(-4, 5):
            for e in (-1e-12, 0.0, 1e-12):
                xs.append(k * h + e)
        pts = np.array([(x, y) for x in xs for y in xs[::5]])
        shifted = pts + np.array([0.39999, -0.2])
        self.check(pts, shifted, r)
        self.check(shifted, pts, r)

    def test_extreme_nonfinite_and_zero_radius_fall_back(self):
        grid, _ = self.check([(1e15, 0.0)], [(1e15 + 0.1, 0.0)], 0.4, mode='exhaustive')
        self.assertEqual(grid.reason, 'COORDINATE_RANGE')
        self.check([(1e300, 0.0)], [(-1e300, 0.0)], 0.4, mode='exhaustive')
        grid, _ = self.check([(0.0, 0.0)], [(np.nan, 0.0), (0.1, 0.0)], 0.4,
                             mode='exhaustive')
        self.assertEqual(grid.reason, 'NON_FINITE')
        self.check([(0.0, 0.0)], [(np.inf, 0.0)], 0.4, mode='exhaustive')
        for r in (0.0, -1.0, np.inf, np.nan, 1e-200):
            self.check([(0.0, 0.0), (1.0, 0.0)], [(0.0, 0.0)], r, mode='exhaustive')
        grid, _ = self.check([(0.0, 0.0)], [(0.0, 0.0), (1e8, 1e8), (-1e8, -1e8)], 1e-6,
                             mode='exhaustive')
        self.assertEqual(grid.reason, 'KEY_RANGE')
        # non-finite or far query against a valid grid: exact exhaustive answer
        grid = pg.SupportGrid([(0.0, 0.0)], 0.4)
        self.assertEqual(grid.mode, 'grid')
        for q in ([(np.nan, 0.0)], [(1e16, 0.0)]):
            self.assertEqual(grid.coverage(q), pg.coverage_exhaustive(q, [(0.0, 0.0)], 0.4))

    def test_subnormal_squared_radius_falls_back(self):
        # fl(r²) subnormal: absolute rounding accepts a pair whose cells are 2 apart
        a = float(np.sqrt(np.nextafter(0.0, 1.0)))
        r = 0.72 * a
        current = np.array([(0.85 * a, 0.0)] * 200)
        support = np.array([(2.05 * a, 0.0)] * 200)
        self.assertTrue(0.0 < r * r < np.finfo(np.float64).tiny)
        h = 1.25 * r
        self.assertEqual(np.floor(support[0, 0] / h) - np.floor(current[0, 0] / h), 2.0)
        self.assertGreaterEqual(len(current) * len(support), pg.GRID_MIN_PAIRS)
        self.assertEqual(pg.coverage_exhaustive(current, support, r), 1.0)
        grid, got = self.check(current, support, r, mode='exhaustive')
        self.assertEqual((grid.reason, got), ('RADIUS', 1.0))
        self.assertEqual(pg.coverage(current, support, r), 1.0)          # dispatcher
        self.assertEqual(slicer._point_coverage_xy(current, support, r), 1.0)

    def test_smallest_normal_squared_radius_keeps_grid_exact(self):
        tiny = np.finfo(np.float64).tiny
        r = float(np.sqrt(tiny))                       # 2^-511, r·r == tiny exactly
        below = float(np.nextafter(r, 0.0))
        self.assertEqual((r * r, below * below < tiny), (tiny, True))
        self.assertEqual(pg.SupportGrid([(0.0, 0.0)], r).mode, 'grid')
        self.assertEqual(pg.SupportGrid([(0.0, 0.0)], below).reason, 'RADIUS')
        rng = np.random.default_rng(17)
        for k in range(12):
            rk = r * (1 + k / 4)
            for spread in (4.0, 1e-3):                # incl. subnormal squared differences
                current = rng.uniform(-spread, spread, size=(200, 2)) * rk
                support = rng.uniform(-spread, spread, size=(200, 2)) * rk
                support[:20] = current[:20] + rng.uniform(-1.3, 1.3, size=(20, 2)) * rk
                self.check(current, support, rk)       # grid mode, mask == independent

    def test_duplicates_dense_cells_and_chunking(self):
        support = np.zeros((5000, 2))
        current = np.array([(0.0, 0.0), (0.3, 0.0), (0.5, 0.0)])
        _, got = self.check(current, support, 0.4, max_pairs=7)
        self.assertAlmostEqual(got, 2 / 3)
        single = pg.SupportGrid(support, 0.4, max_pairs=7)
        single.covered(current)
        self.assertEqual(single.pairs_tested, 3 * 5000)   # all three see the duplicate cell

    def test_existence_is_not_transitive(self):
        current = [(0.0, 0.0), (0.35, 0.0), (0.7, 0.0), (1.05, 0.0)]
        _, got = self.check(current, [(0.0, 0.0)], 0.4)
        self.assertEqual(got, 0.5)

    def test_permutations_repeated_queries_and_input_isolation(self):
        rng = np.random.default_rng(5)
        current = rng.normal(size=(300, 2)).round(2)
        support = rng.normal(size=(300, 2)).round(2)
        grid = pg.SupportGrid(support, 0.15)
        first = grid.coverage(current)
        for _ in range(3):
            self.assertEqual(grid.coverage(current), first)
            self.assertEqual(pg.SupportGrid(rng.permutation(support), 0.15)
                             .coverage(rng.permutation(current)), first)
        support[:] = 1e9                                    # caller mutates its array
        self.assertEqual(grid.coverage(current), first)

    def test_fixed_seed_randomized(self):
        rng = np.random.default_rng(20261128)
        modes = []
        for _ in range(150):
            n, m = int(rng.integers(0, 120)), int(rng.integers(0, 120))
            scale = float(rng.choice([1e-3, 1.0, 50.0, 1e5]))
            current = (rng.normal(size=(n, 2)) * scale).round(int(rng.integers(0, 4)))
            support = (rng.normal(size=(m, 2)) * scale).round(int(rng.integers(0, 4)))
            radius = float(rng.choice([0.4, 1e-6, scale * 0.2, scale]))
            grid, _ = self.check(current, support, radius, mode=None)   # KEY_RANGE may apply
            modes.append(grid.mode)
        self.assertGreater(modes.count('grid'), 100)

    def test_dispatcher_threshold(self):
        rng = np.random.default_rng(11)
        support = rng.normal(size=(64, 2)).round(1)
        for n in (pg.GRID_MIN_PAIRS // 64 - 1, pg.GRID_MIN_PAIRS // 64,
                  pg.GRID_MIN_PAIRS // 64 + 1, 2000):
            current = rng.normal(size=(n, 2)).round(1)
            for radius in (0.1, 0.4):
                self.assertEqual(pg.coverage(current, support, radius),
                                 pg.coverage_exhaustive(current, support, radius))
                self.assertEqual(pg.coverage(current, support, radius, min_pairs=0),
                                 pg.coverage_exhaustive(current, support, radius))
        self.assertEqual(slicer._point_coverage_xy(current, support, 0.4),
                         pg.coverage_exhaustive(current, support, 0.4))

    def test_reference_is_the_original_function(self):
        # the exhaustive reference must stay the former slicer body (oracle integrity)
        text = (SOURCE / 'core' / 'slicing' / 'point_grid.py').read_text(encoding='utf-8')
        self.assertIn('closest_squared = np.sum(difference * difference, axis=2).min(axis=1)',
                      text)
        self.assertIn('block_size = max(1, 250_000 // max(1, len(previous)))', text)


class SlicerIntegrationTest(unittest.TestCase):
    """Full slicer output with the grid == with the exhaustive search."""

    def outputs(self, mesh, **kw):
        results = []
        original = slicer._point_grid.SupportGrid

        class Exhaustive:
            def __init__(self, support, radius):
                self.support, self.radius = support, radius

            def coverage(self, current):
                return pg.coverage_exhaustive(current, self.support, self.radius)

        for cls in (original, Exhaustive):
            slicer._point_grid.SupportGrid = cls
            try:
                segments, alignment = slicer.generate_planar_segments(
                    mesh, layer_height=0.5, infill=20.0, line_width=0.4,
                    include_travel=True, path_step_mm=5.0, return_alignment=True, **kw)
                results.append((digest(segments), repr({k: alignment[k] for k in (
                    'overlap', 'original_overlap', 'shift')})))
            finally:
                slicer._point_grid.SupportGrid = original
        return results

    def test_dense_layer_and_tilted_bed(self):
        mesh = trimesh.creation.cylinder(radius=10, height=2, sections=600)
        for kw in ({}, {'bed_tilt_deg': 12.0, 'bed_rotation_deg': 40.0}):
            grid, exhaustive = self.outputs(mesh, **kw)
            self.assertEqual(grid, exhaustive)

    def test_shifted_second_layer_and_islands(self):
        a = trimesh.creation.box((10, 10, 0.5))
        a.apply_translation((0, 0, 0.25))
        b = trimesh.creation.box((10, 10, 1.0))
        b.apply_translation((0.7, -0.4, 1.0))                 # offset second layer
        c = trimesh.creation.cylinder(radius=2, height=1.5, sections=40)
        c.apply_translation((20, 5, 0.75))
        grid, exhaustive = self.outputs(trimesh.util.concatenate([a, b, c]))
        self.assertEqual(grid, exhaustive)

    def test_measure_layer_overlap_unchanged(self):
        mesh = trimesh.creation.icosphere(3, 8.0)
        segments = slicer.generate_planar_segments(mesh, layer_height=0.5, path_step_mm=5.0)
        got = slicer.measure_layer_overlap(segments, 0.4, 5.0, 20.0)
        previous = slicer._project_bed_xy(slicer._segment_points(segments, 0), 5.0, 20.0)
        current = slicer._project_bed_xy(slicer._segment_points(segments, 1), 5.0, 20.0)
        self.assertEqual(got, pg.coverage_exhaustive(current, previous, 0.4))


CHILD_CASES = ('KernelTest', 'SlicerIntegrationTest')


class ActivePointGridTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_point_grid(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActivePointGridTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActivePointGridTests, CHILD_CASES)
