"""TASK-MATH-11B: geometry-preserving alignment policy and the arc-length support metric."""

import math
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
    sys.path.insert(0, str(ROOT / 'tests'))
    from core import slicer
    from core.path import PathPoint, PathSegment
    from core.slicing import point_grid as pg
    import test_layer_alignment as T
    from test_perimeter_offset import boundary_distance, inside

W = 0.4
SEED = 20261129


# ---------------------------------------------------------------- independent reference
def point_segment_distance(points, a, b):
    """Exact Euclidean distance of every point to every segment [a_j, b_j] → (n, m)."""
    d = b - a
    dd = np.einsum('ij,ij->i', d, d)
    rel = points[:, None, :] - a[None, :, :]
    with np.errstate(divide='ignore', invalid='ignore'):
        t = np.where(dd > 0, np.einsum('nmk,mk->nm', rel, d) / dd, 0.0)
    t = np.clip(t, 0.0, 1.0)
    foot = a[None, :, :] + t[:, :, None] * d[None, :, :]
    return np.linalg.norm(points[:, None, :] - foot, axis=2)


def sampled_coverage(current, previous, radius, samples=20000):
    """Midpoint-rule covered length of polylines ``current`` w.r.t. ``previous``."""
    a = np.concatenate([p[:-1] for p in previous if len(p) > 1] +
                       [p for p in previous if len(p) == 1])
    b = np.concatenate([p[1:] for p in previous if len(p) > 1] +
                       [p for p in previous if len(p) == 1])
    total = covered = 0.0
    for line in current:
        for start, end in zip(line[:-1], line[1:]):
            length = float(np.hypot(*(end - start)))
            if length == 0.0:
                continue
            t = (np.arange(samples) + 0.5) / samples
            pts = start + t[:, None] * (end - start)
            ok = (point_segment_distance(pts, a, b) <= radius).any(axis=1)
            total += length
            covered += length * ok.mean()
    return total, covered


def geometry_digest(segments):
    """T.digest without ``segment_id`` (a process-global counter in core.path)."""
    import hashlib
    h = hashlib.sha256()
    for s in segments:
        h.update(repr((s.kind, s.island_id, s.layer_id, s.motion_type, s.extruding,
                       s.extrusion_model)).encode())
        for p in s.points:
            values = (p.x, p.y, p.z, p.nx, p.ny, p.nz, p.e, p.f)
            h.update(struct.pack('<q8d', p.layer, *values))
            h.update(','.join(type(v).__name__ for v in values).encode())
    return h.hexdigest()


def ring(layer, xy, z=None):
    z = 0.5 * layer if z is None else z
    return PathSegment('external_perimeter',
                       tuple(PathPoint(layer, float(x), float(y), float(z)) for x, y in xy),
                       island_id=0, layer_id=layer, extruding=True)


def square(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def islands(offset=(0.0, 0.0), h=0.5):
    """Two disjoint 4×4 islands 11 mm apart; layer 1 displaced by ``offset``."""
    parts = []
    for cx in (0.0, 15.0):
        for layer, (dx, dy) in ((0, (0.0, 0.0)), (1, offset)):
            box = trimesh.creation.box((4.0, 4.0, h))
            box.apply_translation((cx + dx, dy, h * (layer + 0.5)))
            parts.append(box)
    return trimesh.util.concatenate(parts)


class PolicyTest(unittest.TestCase):
    def capture(self, mesh, h, **kw):
        """Pre-alignment segments handed to the default policy, and the slicer output."""
        box = {}
        original = slicer._preserve_second_layer

        def spy(segments, *args, **kwargs):
            box['call'] = (segments, args, kwargs)
            result = original(segments, *args, **kwargs)
            box['result'] = result
            return result
        slicer._preserve_second_layer = spy
        try:
            out = slicer.generate_planar_segments(mesh, layer_height=h, line_width=W,
                                                  path_step_mm=5.0, include_travel=True,
                                                  return_alignment=True, **kw)
        finally:
            slicer._preserve_second_layer = original
        return box, out

    def fixtures(self):
        tilt = math.degrees(math.atan(0.5))
        yield 'identical', T.stacked(), 0.5, {}
        yield 'displaced 1 mm', T.stacked((1.0, 0.0)), 0.5, {}
        yield 'displaced 2 mm', T.stacked((2.0, 0.0)), 0.5, {}
        yield 'tilted bed', T.stacked(h=1.0), 1.0, {'bed_tilt_deg': tilt,
                                                    'bed_rotation_deg': 30.0}
        yield 'hole + island', T.hole_island(), 0.5, {}
        yield 'disjoint islands, displaced', islands((1.0, 0.5)), 0.5, {}

    def test_default_policy_and_validation(self):
        mesh = trimesh.creation.box((4, 4, 1.0))
        _, al = slicer.generate_planar_segments(mesh, layer_height=0.5,
                                                return_alignment=True)
        self.assertEqual((al['policy'], al['policy_preserves_geometry'], al['shift']),
                         ('GEOMETRY_PRESERVING_V1', True, (0.0, 0.0)))
        with self.assertRaises(ValueError):
            slicer.generate_planar_segments(mesh, layer_height=0.5, alignment_policy='X')

    def test_xy_unchanged_and_axes_as_before(self):
        for name, mesh, h, kw in self.fixtures():
            for mode in slicer.PERIMETER_PLACEMENTS:
                box, (out, al) = self.capture(mesh, h, perimeter_placement=mode, **kw)
                pre, args, kwargs = box['call']
                got, meta = box['result']
                self.assertEqual(meta['shift'], (0.0, 0.0))
                for s_pre, s_got in zip(pre, got):            # every layer and path kind
                    self.assertEqual((s_pre.kind, s_pre.layer_id, s_pre.island_id),
                                     (s_got.kind, s_got.layer_id, s_got.island_id))
                    for p, q in zip(s_pre.points, s_got.points):
                        self.assertEqual(struct.pack('<5d', p.x, p.y, p.z, p.e, p.f),
                                         struct.pack('<5d', q.x, q.y, q.z, q.e, q.f))
                        self.assertEqual(type(p.x), type(q.x))
                ref = T.ref_tool_axes(slicer, pre, kwargs['tool_tilt_deg'],
                                      kwargs['orientation_layers'])
                self.assertEqual(T.digest(got), T.digest(ref), (name, mode))
                expected = slicer._densify_segments(slicer._insert_travel_segments(pre), 5.0)
                self.assertEqual(len(out), len(expected))
                for s_exp, s_out in zip(expected, out):       # final path: same positions, E
                    self.assertEqual(
                        [(p.x, p.y, p.z, p.e) for p in s_exp.points],
                        [(p.x, p.y, p.z, p.e) for p in s_out.points], (name, mode))
                    if not s_out.extruding:
                        self.assertEqual({p.e for p in s_out.points}, {0.0})
                for s in out:
                    if s.kind == 'external_perimeter':
                        tilt = math.degrees(math.acos(s.points[0].nz))
                        self.assertAlmostEqual(
                            tilt, slicer.FIXED_TOOL_TILT_DEG if s.layer_id == 1 else 0.0,
                            places=9)

    def test_inset_kept_where_legacy_breaks_it(self):
        for dx, legacy_inset in ((1.0, -0.8), (2.0, -1.8)):
            mesh = T.stacked((dx, 0.0))
            material = [np.array([(p.x, p.y) for p in s.points]) for s in
                        slicer.generate_planar_segments(mesh, layer_height=0.5,
                                                        path_step_mm=5.0)
                        if s.kind == 'external_perimeter' and s.layer_id == 1]
            for policy, want in ((slicer.ALIGNMENT_GEOMETRY_PRESERVING, 0.2),
                                 (slicer.ALIGNMENT_LEGACY_VERTEX_SHIFT, legacy_inset)):
                out, al = slicer.generate_planar_segments(
                    mesh, layer_height=0.5, path_step_mm=5.0, return_alignment=True,
                    perimeter_placement=slicer.PERIMETER_HALF_WIDTH_INSET,
                    alignment_policy=policy)
                pts = np.array([(p.x, p.y) for s in out if s.kind == 'external_perimeter'
                                and s.layer_id == 1 for p in s.points])
                signed = np.where(inside(pts, material), 1.0, -1.0) * \
                    boundary_distance(pts, material)
                self.assertAlmostEqual(float(signed.min()), want, places=9)
                status = al['perimeter']['second_layer_shift']['status']
                self.assertEqual(status, 'INSET_PRESERVED' if want > 0
                                 else 'INSET_NOT_GUARANTEED')
                self.assertEqual(al['policy_preserves_geometry'], want > 0)

    def test_legacy_explicit_grid_equals_exhaustive(self):
        original = slicer._point_grid.SupportGrid

        class Exhaustive:
            def __init__(self, support, radius):
                self.support, self.radius = support, radius

            def coverage(self, current):
                return pg.coverage_exhaustive(current, self.support, self.radius)
        results = []
        for cls in (original, Exhaustive):
            slicer._point_grid.SupportGrid = cls
            try:
                out, al = slicer.generate_planar_segments(
                    T.ring_pair(), layer_height=0.5, path_step_mm=5.0, return_alignment=True,
                    alignment_policy=slicer.ALIGNMENT_LEGACY_VERTEX_SHIFT)
            finally:
                slicer._point_grid.SupportGrid = original
            results.append((geometry_digest(out), al['shift'], al['overlap']))
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0][1], (-1.0, 0.0))


class SupportMetricTest(unittest.TestCase):
    def support(self, previous, current, **kw):
        segments = [ring(0, xy) for xy in previous] + [ring(1, xy) for xy in current]
        return slicer.layer_support(segments, W, **kw)

    def test_straight_segments_analytic(self):
        base = [[(0, 0), (10, 0)]]
        cases = [([(2, 0.3), (8, 0.3)], 6.0),                    # fully supported
                 ([(2, 1.0), (8, 1.0)], 0.0),                    # unsupported
                 ([(5, 0.3), (15, 0.3)], 5.0 + math.sqrt(0.16 - 0.09)),   # end disk
                 ([(2, 0.4), (8, 0.4)], 6.0),                    # radius boundary: closed
                 ([(2, float(np.nextafter(0.4, 1))), (8, float(np.nextafter(0.4, 1)))], 0.0),
                 ([(-3, -0.2), (13, -0.2)], 10.0 + 2 * math.sqrt(0.16 - 0.04))]
        for current, covered in cases:
            got = self.support(base, [current])
            self.assertAlmostEqual(got['covered_mm'], covered, places=12, msg=current)
        tangent = self.support(base, [[(10.4, -1.0), (10.4, 1.0)]])
        self.assertLess(tangent['covered_mm'], 1e-7)             # one point → measure 0

    def test_disjoint_rings_have_no_connector(self):
        got = self.support([[(0, 0), (2, 0)], [(10, 0), (12, 0)]],
                           [[(0, 0.1), (12, 0.1)], square(30, 30, 31, 31)])
        reach = math.sqrt(0.16 - 0.01)
        self.assertAlmostEqual(got['rings'][0]['covered_mm'], 2 * (2 + reach), places=12)
        self.assertEqual(got['rings'][1]['covered_mm'], 0.0)     # separate ring, no support
        self.assertEqual(len(got['rings']), 2)

    def test_collinear_vertices_and_reversal(self):
        rng = np.random.default_rng(SEED)
        prev = [square(0, 0, 10, 10), [(3, 3), (7, 4), (5, 8)]]
        cur = [[(1, -0.2), (9.5, 0.3), (10.3, 9), (0.1, 10.2), (1, -0.2)],
               [(4, 4), (6.5, 4.6)]]
        ref = self.support(prev, cur)['covered_mm']

        def split(line):
            out = [line[0]]
            for a, b in zip(line[:-1], line[1:]):
                for t in sorted(rng.uniform(0, 1, size=3)):
                    out.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
                out.append(b)
            return out
        worst = 0.0
        for variant in range(6):
            p = [split(x) if variant % 2 else x for x in prev]
            c = [split(x) for x in cur] if variant >= 2 else cur
            if variant >= 4:
                c = [x[::-1] for x in c]
                p = [x[::-1] for x in p]
            got = self.support(p, c)['covered_mm']
            worst = max(worst, abs(got - ref))
        self.assertLess(worst, 1e-11)

    def test_duplicates_and_empty(self):
        got = self.support([[(0, 0), (0, 0), (10, 0)]], [[(2, 0.3), (2, 0.3), (8, 0.3)]])
        self.assertAlmostEqual(got['covered_mm'], 6.0, places=12)
        point = self.support([[(5, 0)]], [[(0, 0.3), (10, 0.3)]])      # single-point support
        self.assertAlmostEqual(point['covered_mm'], 2 * math.sqrt(0.16 - 0.09), places=12)
        self.assertEqual(self.support([], [[(0, 0), (1, 0)]])['status'],
                         'NO_PREVIOUS_PERIMETER')
        none = self.support([[(0, 0), (1, 0)]], [])
        self.assertEqual((none['status'], none['score']), ('NO_CURRENT_PERIMETER', None))
        zero = self.support([[(0, 0), (1, 0)]], [[(3, 3), (3, 3)]])
        self.assertEqual((zero['status'], zero['length_mm']), ('NO_CURRENT_PERIMETER', 0.0))

    def test_random_against_sampling_reference(self):
        rng = np.random.default_rng(SEED + 1)
        worst = 0.0
        for _ in range(8):
            prev = [rng.uniform(-3, 3, size=(rng.integers(2, 7), 2)) for _ in range(2)]
            cur = [rng.uniform(-3, 3, size=(rng.integers(2, 6), 2))]
            got = self.support([p.tolist() for p in prev], [c.tolist() for c in cur])
            total, covered = sampled_coverage(cur, prev, W)
            self.assertAlmostEqual(got['length_mm'], total, places=9)
            worst = max(worst, abs(got['covered_mm'] - covered) / total)
        self.assertLess(worst, 2e-4)                              # midpoint rule, h = L/20000

    def test_tilted_frame_reported_not_reshaped(self):
        tilt = math.degrees(math.atan(0.5))
        sq = square(-5, -5, 5, 5)
        flat = self.support([sq], [sq])
        self.assertEqual(flat['score'], 1.0)
        layers = [ring(0, sq, z=0.0), ring(1, sq, z=1.0)]        # Δz = 1: offset 0.447 > r
        bent = slicer.layer_support(layers, W, bed_tilt_deg=tilt, bed_rotation_deg=0.0)
        prev = slicer._project_bed_xy(layers[0].points, tilt, 0.0)
        cur = slicer._project_bed_xy(layers[1].points, tilt, 0.0)
        total, covered = sampled_coverage([cur], [prev], W)
        self.assertAlmostEqual(bent['length_mm'], total, places=9)
        self.assertAlmostEqual(bent['covered_mm'] / total, covered / total, delta=2e-4)
        self.assertLess(bent['score'], 0.6)
        self.assertEqual(bent['frame']['bed_tilt_deg'], tilt)


CHILD_CASES = ('PolicyTest', 'SupportMetricTest')


class ActiveGeometryPreservingTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_geometry_preserving(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveGeometryPreservingTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveGeometryPreservingTests, CHILD_CASES)
