"""TASK-MATH-08: exact batched Z-interval triangle candidates for planar slices."""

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
    from core.machine import calibration
    from core.mesh_io import load_stl
    from core.slicing import triangle_index as ti


def fixture(name, sha256):
    """Path of a byte-pinned STL fixture (GEOMETRY-CLOSEOUT-01)."""
    path = ROOT / 'tests' / 'fixtures' / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        raise AssertionError(f'fixture bytes changed: {path}')
    return path


def exhaustive(z_lo, z_hi, lo, hi):
    """Independent per-triangle Python evaluation of the original rule."""
    return [[i for i in range(len(z_lo)) if z_lo[i] <= h and z_hi[i] >= l]
            for l, h in zip(lo, hi)]


def all_candidates(index):
    return [index.candidates(k).tolist() for k in range(index.query_count)]


def digest(segments):
    h = hashlib.sha256()
    for s in segments:
        h.update(repr((s.kind, s.layer_id, s.island_id, bool(s.extruding))).encode())
        h.update(b''.join(struct.pack('<9d', p.layer, p.x, p.y, p.z, p.nx, p.ny, p.nz, p.e,
                                      p.f) for p in s.points))
    return h.hexdigest()


def run_both(fn):
    """Output (or failure + diagnostics) with the index and with the forced full scan
    (the original rule behind the same interface: ``max_entries=-1`` → full_scan)."""
    original = ti.ZIntervalIndex

    def forced(*args, **kwargs):
        index = original(*args, **kwargs, max_entries=-1)
        assert index.mode == 'full_scan'
        return index

    results = []
    for cls in (original, forced):
        ti.ZIntervalIndex = cls
        try:
            try:
                results.append(('OK', digest(fn())))
            except ValueError as exc:    # domain failures only; bugs must surface
                results.append((type(exc).__name__, str(exc),
                                repr(getattr(exc, 'diagnostics', None))))
        finally:
            ti.ZIntervalIndex = original
    return results


class KernelTest(unittest.TestCase):
    def check(self, z_lo, z_hi, lo, hi, mode='indexed', **kw):
        index = ti.ZIntervalIndex(z_lo, z_hi, lo, hi, **kw)
        self.assertEqual(index.mode, mode, index.reason)
        self.assertEqual(all_candidates(index), exhaustive(z_lo, z_hi, lo, hi))
        return index

    def test_empty_inputs_and_no_hit(self):
        self.check([], [], [0.5], [0.6])
        self.check([0.0], [1.0], [], [])
        index = self.check([0.0, 2.0], [1.0, 3.0], [1.4], [1.6])
        self.assertEqual(index.entries, 0)

    def test_boundaries_at_tolerance_and_ulp(self):
        z = 1.0
        eps = 1e-8
        lo, hi = z - eps, z + eps
        down, up = np.nextafter(hi, -np.inf), np.nextafter(hi, np.inf)
        ldown, lup = np.nextafter(lo, -np.inf), np.nextafter(lo, np.inf)
        z_lo = [hi, up, down, 0.0, 0.0, 0.0, z, z]
        z_hi = [5.0, 5.0, 5.0, lo, ldown, lup, z, z]       # coplanar & duplicate last two
        index = self.check(z_lo, z_hi, [lo], [hi])
        self.assertEqual(index.candidates(0).tolist(), [0, 2, 3, 5, 6, 7])

    def test_thin_and_large_coordinates(self):
        for scale in (1e-9, 1.0, 1e7):
            z_lo = np.array([0.0, 1.0, 2.0, 2.0]) * scale
            z_hi = np.array([1.0, 1.0, 2.0, 3.0]) * scale
            qs = np.array([0.0, 1.0, 2.0, 2.5, 3.0]) * scale
            self.check(z_lo, z_hi, qs - scale * 1e-12, qs + scale * 1e-12)

    def test_repeated_reversed_and_random_query_orders(self):
        rng = np.random.default_rng(8)
        z_lo = rng.integers(0, 40, 300) * 0.25
        z_hi = z_lo + rng.integers(0, 12, 300) * 0.25        # many exact ties
        q = np.arange(0.0, 13.0, 0.25)
        for order in (q, q[::-1], rng.permutation(q), np.repeat(q, 3)):
            self.check(z_lo, z_hi, order - 1e-9, order + 1e-9)

    def test_fixed_seed_randomized_against_exhaustive(self):
        rng = np.random.default_rng(20261128)
        for _ in range(60):
            n, m = int(rng.integers(0, 120)), int(rng.integers(0, 40))
            a = rng.normal(size=n).round(int(rng.integers(0, 4)))
            b = a + np.abs(rng.normal(size=n)).round(int(rng.integers(0, 4)))
            z = np.sort(rng.normal(size=m).round(2))
            eps = float(rng.choice([0.0, 1e-9, 0.05]))
            self.check(a, b, z - eps, z + eps)

    def test_fallbacks_are_exact(self):
        # incompatible lo/hi orders: sorting by hi leaves lo decreasing
        self.check([0.0, 0.5, 1.5], [0.2, 1.0, 2.0], [0.9, 0.0], [1.0, 2.0],
                   mode='full_scan')
        self.check([0.0, np.nan], [1.0, 2.0], [0.5], [0.6], mode='full_scan')
        self.check([0.0], [1.0], [0.5], [np.inf], mode='full_scan')
        index = self.check([0.0, 0.0], [1.0, 1.0], [0.5], [0.6], mode='full_scan',
                           max_entries=1)
        self.assertEqual(index.reason, 'MEMORY_BOUND')
        self.assertEqual(index.nbytes, 0)

    def test_shape_errors(self):
        with self.assertRaises(ValueError):
            ti.ZIntervalIndex([0.0], [1.0, 2.0], [0.0], [1.0])
        with self.assertRaises(ValueError):
            ti.ZIntervalIndex([0.0], [1.0], [0.0, 1.0], [1.0])

    def test_stats_and_memory(self):
        index = self.check([0.0, 1.0], [2.0, 3.0], [0.5, 1.5, 2.5], [0.6, 1.6, 2.6])
        stats = index.stats()
        self.assertEqual(stats['candidates'], 4)
        self.assertEqual(stats['full_scan_comparisons'], 6)
        self.assertEqual(stats['version'], ti.INDEX_VERSION)
        self.assertGreater(stats['index_bytes'], 0)


class SlicerIntegrationTest(unittest.TestCase):
    """Indexed outputs are bitwise those of the original full scan (incl. failures)."""

    def assert_same(self, fn):
        indexed, full = run_both(fn)
        self.assertEqual(indexed, full)
        return indexed

    def planar(self, mesh, h=0.5, **kw):
        return lambda: slicer.generate_planar_segments(
            mesh, layer_height=h, infill=20.0, line_width=0.4, include_travel=True,
            path_step_mm=5.0, **kw)

    def raster(self, mesh, h=0.5):
        return lambda: calibration.generate_mesh_raster_segments(
            mesh, layer_height=h, infill=20.0, line_width=0.4, path_step_mm=5.0)

    def test_real_stls(self):
        for name, sha256, h in (
                ('test.stl',
                 'd2dedfa3ee06c212b368fb5926a9d6c6bd2544804ec513a5b57d40aa3820a492', 0.5),
                ('definy test.stl',
                 '076727f7905606ef14920491b12b5ce416b22209b3de2af3c04ced4918103afe', 0.5)):
            mesh = load_stl(str(fixture(name, sha256)))
            self.assertEqual(self.assert_same(self.planar(mesh, h))[0], 'OK')
            self.assertEqual(self.assert_same(self.raster(mesh, h))[0], 'OK')

    def test_failure_and_diagnostics_are_identical(self):
        mesh = load_stl(str(fixture(
            'definy test snakes.stl',
            'a0262842bfe88316b430393a4889cef7caabbde395947e4aaf56c20d175864ea')))
        status = self.assert_same(self.planar(mesh))
        self.assertEqual(status[0], 'ContourTopologyError')

    def test_vertices_on_layer_planes_coplanar_and_degenerate_faces(self):
        # layer midplanes of h=0.5 on a 2 mm box: 0.25, 0.75, ...; put a step face exactly
        # on a midplane (coplanar), vertices on planes and a zero-area sliver
        low = trimesh.creation.box((10, 10, 0.75))
        low.apply_translation((0, 0, 0.375))
        high = trimesh.creation.box((4, 4, 1.25))
        high.apply_translation((0, 0, 0.75 + 0.625))
        mesh = trimesh.util.concatenate([low, high])
        sliver = trimesh.Trimesh(np.vstack([mesh.vertices, [[20, 20, 0.25], [21, 20, 0.25],
                                                            [22, 20, 0.25]]]),
                                 np.vstack([mesh.faces, [[len(mesh.vertices),
                                                          len(mesh.vertices) + 1,
                                                          len(mesh.vertices) + 2]]]),
                                 process=False)
        for candidate in (mesh, sliver):
            self.assert_same(self.planar(candidate))
            self.assert_same(self.raster(candidate))

    def test_permutations_and_m07_invariance(self):
        mesh = trimesh.creation.annulus(3, 6, 2, sections=24)
        rng = np.random.default_rng(4)
        f = np.asarray(mesh.faces)
        variants = [mesh, trimesh.Trimesh(mesh.vertices, f[rng.permutation(len(f))],
                                          process=False),
                    trimesh.Trimesh(mesh.vertices, np.roll(f, 1, axis=1), process=False)]
        digests = {self.assert_same(self.planar(v))[1] for v in variants}
        self.assertEqual(len(digests), 1)

    def test_changed_mesh_and_transform_never_reuse_candidates(self):
        mesh = trimesh.creation.icosphere(3, 5.0)
        first = self.assert_same(self.planar(mesh, 0.3))
        moved = mesh.copy()
        moved.apply_translation((0, 0, 0.123))
        moved.apply_scale(1.01)
        second = self.assert_same(self.planar(moved, 0.3))
        self.assertNotEqual(first, second)
        self.assertEqual(self.assert_same(self.planar(mesh, 0.3)), first)   # repeat: same

    def test_sparse_tall_mesh(self):
        parts = []
        for k in range(30):
            box = trimesh.creation.box((2, 2, 1))
            box.apply_translation((10 * np.cos(k), 10 * np.sin(k), 3.0 * k))
            parts.append(box)
        self.assert_same(self.planar(trimesh.util.concatenate(parts)))


CHILD_CASES = ('KernelTest', 'SlicerIntegrationTest')


class ActiveTriangleIndexTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_triangle_index(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveTriangleIndexTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveTriangleIndexTests, CHILD_CASES)
