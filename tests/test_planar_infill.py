"""TASK-MATH-05 – planar infill on composite (even-odd) material regions.

Every analytic case checks the produced pieces against an oracle that is independent
of the implementation: each piece must lie inside Ω (even-odd over all rings) with an
exact segment-to-boundary distance ≥ r, it must be maximal (a point just beyond each
end is outside Ω or closer than r to ∂Ω) and the pieces must cover every sampled
point of the line that is safely inside Ω_c. Endpoints alone are never sufficient.
"""

import hashlib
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
    from core.slicing import planar_infill as infill
    from core.slicing.planar_contours import ContourTopologyError


def fixture(name, sha256):
    """Path of a byte-pinned STL fixture (GEOMETRY-CLOSEOUT-01)."""
    path = ROOT / 'tests' / 'fixtures' / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        raise AssertionError(f'fixture bytes changed: {path}')
    return path


TAU = 1e-6
C = 0.4
R = C - TAU                       # clearance radius used by the implementation


def rect(x0, y0, x1, y1, reverse=False):
    ring = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    ring = ring[::-1] if reverse else ring
    return np.array(ring + ring[:1], dtype=float)


def poly(points):
    return np.array(list(points) + [points[0]], dtype=float)


def ngon(cx, cy, radius, n, reverse=False):
    t = np.arange(n) * 2 * math.pi / n
    pts = [(cx + radius * math.cos(a), cy + radius * math.sin(a)) for a in t]
    return poly(pts[::-1] if reverse else pts)


def bounds_of(contours):
    pts = np.concatenate([np.asarray(c)[:, :2] for c in contours])
    return np.array([[*pts.min(axis=0), 0.0], [*pts.max(axis=0), 1.0]])


# ---------------------------------------------------------------------------
# Independent oracle
# ---------------------------------------------------------------------------

def edges_of(contours):
    out = []
    for c in contours:
        c = np.asarray(c, dtype=float)
        if np.array_equal(c[0], c[-1]):
            c = c[:-1]
        out.append(np.stack([c, np.roll(c, -1, axis=0)], axis=1))
    return np.concatenate(out)


def depth(contours, pts):
    """Number of rings containing each point (ray casting)."""
    pts = np.asarray(pts, dtype=float).reshape(-1, 2)
    total = np.zeros(len(pts), dtype=int)
    for c in contours:
        e = edges_of([c])
        a, b = e[None, :, 0], e[None, :, 1]
        py, px = pts[:, None, 1], pts[:, None, 0]
        crosses = (a[..., 1] > py) != (b[..., 1] > py)
        with np.errstate(divide='ignore', invalid='ignore'):
            xt = a[..., 0] + (py - a[..., 1]) * (b[..., 0] - a[..., 0]) / (b[..., 1] - a[..., 1])
        total += np.count_nonzero(crosses & (px < xt), axis=1) % 2
    return total


def point_distance(edges, pts):
    pts = np.asarray(pts, dtype=float).reshape(-1, 2)
    a, b = edges[None, :, 0], edges[None, :, 1]
    p = pts[:, None, :]
    ab = b - a
    ll = np.sum(ab * ab, axis=2)
    t = np.clip(np.sum((p - a) * ab, axis=2) / np.where(ll > 0, ll, 1), 0, 1)
    return np.hypot(*np.moveaxis(a + t[..., None] * ab - p, 2, 0)).min(axis=1)


def segment_distance(edges, p, q):
    """Exact distance from segment p→q to the boundary (0 when they cross).

    A proper crossing (strict orientation signs) gives 0; otherwise the minimum of
    the four endpoint-to-segment distances is exact (touching cases give 0 there).
    """
    a, b = edges[:, 0], edges[:, 1]

    def orient(u, v, w):
        return (v[..., 0] - u[..., 0]) * (w[..., 1] - u[..., 1]) - \
            (v[..., 1] - u[..., 1]) * (w[..., 0] - u[..., 0])
    P, Q = np.broadcast_to(p, a.shape), np.broadcast_to(q, a.shape)
    if np.any((orient(P, Q, a) * orient(P, Q, b) < 0) & (orient(a, b, P) * orient(a, b, Q) < 0)):
        return 0.0
    seg = np.array([[p, q]])
    return float(min(point_distance(edges, [p, q]).min(), point_distance(seg, a).min(),
                     point_distance(seg, b).min()))


class Oracle:
    def check_line(self, contours, y, pieces, radius=R, samples=4001):
        """pieces = [(x0, x1, …)] on the horizontal line y (scan frame)."""
        edges = edges_of(contours)
        xs = np.concatenate([edges[..., 0].ravel()])
        lo, hi = xs.min() - 1.0, xs.max() + 1.0
        for x0, x1, *_ in pieces:
            p, q = np.array([x0, y]), np.array([x1, y])
            self.assertGreater(x1 - x0, TAU)
            self.assertGreaterEqual(segment_distance(edges, p, q), radius - 1e-9)
            self.assertEqual(depth(contours, [(p + q) / 2])[0] % 2, 1, 'piece outside Ω')
            for x in (x0 - 1e-7, x1 + 1e-7):                         # maximality
                outside = depth(contours, [(x, y)])[0] % 2 == 0
                self.assertTrue(outside or point_distance(edges, [(x, y)])[0] < radius + 1e-9)
        grid = np.linspace(lo, hi, samples)
        pts = np.column_stack([grid, np.full(samples, y)])
        safe = (depth(contours, pts) % 2 == 1) & (point_distance(edges, pts) >= radius + 1e-6)
        covered = np.zeros(samples, dtype=bool)
        for x0, x1, *_ in pieces:
            covered |= (grid >= x0) & (grid <= x1)
        self.assertFalse(np.any(safe & ~covered), 'a safe material point is not covered')
        for (a0, a1, *_), (b0, b1, *_) in zip(sorted(pieces), sorted(pieces)[1:]):
            self.assertLess(a1, b0, 'overlapping pieces')

    def check_lines(self, contours, lines, angle, bounds):
        """Check world-frame infill lines by rotating them back into the scan frame."""
        center = (bounds[0, :2] + bounds[1, :2]) / 2.0
        cosine, sine = math.cos(angle), math.sin(angle)
        rot = np.array([[cosine, -sine], [sine, cosine]])
        rotated = [(np.asarray(c) - center) @ rot.T + center for c in contours]
        by_y = {}
        for line, island in lines:
            local = (line - center) @ rot.T + center
            self.assertAlmostEqual(local[0, 1], local[1, 1], delta=1e-9)
            by_y.setdefault(round(float(local[0, 1]), 9), []).append(
                (min(local[:, 0]), max(local[:, 0]), island))
        for y, pieces in by_y.items():
            self.check_line(rotated, y, pieces)
        return by_y


def run(contours, spacing=1.0, angle=0.0, clearance=C, validate=True, stats=None):
    bounds = bounds_of(contours)
    return infill.infill_lines(contours, bounds, spacing, TAU, angle, clearance,
                               return_island_ids=True, validate=validate, stats=stats), bounds


def region(contours):
    return infill.ScanRegion([np.asarray(c)[:-1] for c in contours], TAU)


def prism(rects, height=2.0):
    """Watertight prism over the even-odd union of nested axis-aligned rectangles."""
    xs = sorted({v for r in rects for v in (r[0], r[2])})
    ys = sorted({v for r in rects for v in (r[1], r[3])})

    def material(i, j):
        if not (0 <= i < len(xs) - 1 and 0 <= j < len(ys) - 1):
            return False
        cx, cy = (xs[i] + xs[i + 1]) / 2, (ys[j] + ys[j + 1]) / 2
        return sum(r[0] < cx < r[2] and r[1] < cy < r[3] for r in rects) % 2 == 1
    vid, faces = {}, []

    def v(x, y, z):
        return vid.setdefault((x, y, z), len(vid))
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            if not material(i, j):
                continue
            a, b, c, d = (xs[i], ys[j]), (xs[i + 1], ys[j]), (xs[i + 1], ys[j + 1]), (xs[i], ys[j + 1])
            faces += [(v(*a, height), v(*b, height), v(*c, height)),
                      (v(*a, height), v(*c, height), v(*d, height)),
                      (v(*a, 0), v(*c, 0), v(*b, 0)), (v(*a, 0), v(*d, 0), v(*c, 0))]
            for (p, q), (ni, nj) in (((a, b), (i, j - 1)), ((b, c), (i + 1, j)),
                                     ((c, d), (i, j + 1)), ((d, a), (i - 1, j))):
                if not material(ni, nj):
                    faces += [(v(*p, 0), v(*q, 0), v(*q, height)),
                              (v(*p, 0), v(*q, height), v(*p, height))]
    mesh = trimesh.Trimesh(np.array(sorted(vid, key=vid.get), dtype=float), np.array(faces))
    assert mesh.is_watertight
    return mesh


class PlanarInfillTests(Oracle, unittest.TestCase):
    def pieces_at(self, contours, y, clearance=C):
        return region(contours).intervals(y, clearance)

    def assert_pieces(self, actual, expected, delta=1e-9):
        self.assertEqual(len(actual), len(expected), actual)
        for (x0, x1, *_), (e0, e1) in zip(actual, expected):
            self.assertAlmostEqual(x0, e0, delta=delta)
            self.assertAlmostEqual(x1, e1, delta=delta)

    # 1
    def test_simple_square(self):
        sq = [rect(0, 0, 10, 10)]
        lines, bounds = run(sq)
        by_y = self.check_lines(sq, lines, 0.0, bounds)
        self.assertEqual(sorted(by_y), [round(0.4 + k, 9) for k in range(10)])
        for pieces in by_y.values():
            self.assert_pieces(pieces, [(R, 10 - R)])

    # 2
    def test_square_with_one_hole(self):
        a = [rect(0, 0, 10, 10), rect(3, 3, 7, 7)]
        self.assert_pieces(self.pieces_at(a, 5.0), [(R, 3 - R), (7 + R, 10 - R)])
        k = math.sqrt(R * R - 0.2 ** 2)          # grown hole: rounded corner of radius r
        self.assert_pieces(self.pieces_at(a, 2.8), [(R, 3 - k), (7 + k, 10 - R)])
        self.assert_pieces(self.pieces_at(a, 2.5), [(R, 10 - R)])
        lines, bounds = run(a, spacing=0.37)
        self.check_lines(a, lines, 0.0, bounds)
        self.assertEqual({island for _, island in lines}, {0})

    # 3
    def test_several_holes(self):
        c = [rect(0, 0, 20, 10), rect(2, 2, 6, 8), rect(10, 2, 14, 8, reverse=True)]
        self.assert_pieces(self.pieces_at(c, 5.0),
                           [(R, 2 - R), (6 + R, 10 - R), (14 + R, 20 - R)])
        lines, bounds = run(c, spacing=0.3, angle=0.3)
        self.check_lines(c, lines, 0.3, bounds)

    # 4
    def test_island_inside_a_cavity(self):
        b = [rect(0, 0, 20, 20), rect(5, 5, 15, 15), rect(8, 8, 12, 12)]
        pieces = self.pieces_at(b, 10.0)
        self.assert_pieces(pieces, [(R, 5 - R), (8 + R, 12 - R), (15 + R, 20 - R)])
        self.assertEqual([p[2] for p in pieces], [0, 2, 0])
        lines, bounds = run(b, spacing=0.41, angle=math.radians(30))
        self.check_lines(b, lines, math.radians(30), bounds)

    # 5
    def test_four_and_more_nesting_depths(self):
        nested = [rect(3 * i, 3 * i, 30 - 3 * i, 30 - 3 * i) for i in range(5)]
        reg = region(nested)
        self.assertEqual(reg.depths, [0, 1, 2, 3, 4])
        self.assertEqual(reg.parents, [None, 0, 1, 2, 3])
        pieces = reg.intervals(15.0, C)
        self.assert_pieces(pieces, [(R, 3 - R), (6 + R, 9 - R), (12 + R, 18 - R),
                                    (21 + R, 24 - R), (27 + R, 30 - R)])
        self.assertEqual([p[2] for p in pieces], [0, 2, 4, 2, 0])
        lines, bounds = run(nested[::-1], spacing=0.5, angle=math.radians(10))
        self.check_lines(nested[::-1], lines, math.radians(10), bounds)

    # 6
    def test_two_separate_outer_contours(self):
        c = [rect(0, 0, 10, 10), rect(15, 0, 25, 10)]
        pieces = self.pieces_at(c, 5.0)
        self.assert_pieces(pieces, [(R, 10 - R), (15 + R, 25 - R)])
        self.assertEqual([p[2] for p in pieces], [0, 1])
        for angle in (0.0, math.pi / 2):     # the 90° layer of the old code ran on x = 10
            lines, bounds = run(c, spacing=0.8, angle=angle)
            self.check_lines(c, lines, angle, bounds)

    # 7
    def test_concave_l_shape(self):
        ell = [poly([(0, 0), (10, 0), (10, 4), (4, 4), (4, 10), (0, 10)])]
        self.assert_pieces(self.pieces_at(ell, 7.0), [(R, 4 - R)])
        self.assert_pieces(self.pieces_at(ell, 2.0), [(R, 10 - R)])
        self.assert_pieces(self.pieces_at(ell, 3.8), [(R, 4 - math.sqrt(R * R - 0.04))])
        for angle in (math.radians(45), math.radians(-45), 1.0):
            lines, bounds = run(ell, spacing=0.35, angle=angle)
            self.check_lines(ell, lines, angle, bounds)

    # 8
    def test_concave_c_shape(self):
        cee = [poly([(0, 0), (10, 0), (10, 3), (3, 3), (3, 7), (10, 7), (10, 10), (0, 10)])]
        self.assert_pieces(self.pieces_at(cee, 5.0), [(R, 3 - R)])
        lines, bounds = run(cee, spacing=0.5, angle=math.pi / 2)
        by_y = self.check_lines(cee, lines, math.pi / 2, bounds)
        # a vertical line through the opening is split into two pieces over the void
        split = [pieces for pieces in by_y.values() if len(pieces) == 2]
        self.assertTrue(split)

    # 9
    def test_round_hole(self):
        c = [rect(-10, -10, 10, 10), ngon(0, 0, 4, 64)]
        inscribed = 4 * math.cos(math.pi / 64)
        for angle in (0.0, 0.7):
            lines, bounds = run(c, spacing=0.4, angle=angle)
            self.check_lines(c, lines, angle, bounds)
            for line, _ in lines:
                p, q = line                    # closest point of the piece to the centre
                t = np.clip(np.dot(-p, q - p) / np.dot(q - p, q - p), 0, 1)
                self.assertGreaterEqual(np.linalg.norm(p + t * (q - p)), inscribed + R - 1e-9)

    # 10
    def test_infill_angles(self):
        a = [rect(0, 0, 10, 10), rect(3, 3, 7, 7)]
        lengths = {}
        for deg in (0.0, 45.0, 90.0, 37.3):
            lines, bounds = run(a, spacing=0.5, angle=math.radians(deg))
            self.check_lines(a, lines, math.radians(deg), bounds)
            lengths[deg] = sum(np.linalg.norm(line[1] - line[0]) for line, _ in lines)
        self.assertAlmostEqual(lengths[0.0], lengths[90.0], delta=1e-6)

    # 11
    def test_line_through_a_contour_vertex(self):
        diamond = [poly([(0, -5), (5, 0), (0, 5), (-5, 0)])]
        reach = math.sqrt(2) * TAU
        self.assert_pieces(self.pieces_at(diamond, 0.0, 0.0), [(-5 + reach, 5 - reach)],
                           delta=1e-12)
        self.assertEqual(self.pieces_at(diamond, 5.0, 0.0), [])      # tangent at the top
        self.assertEqual(self.pieces_at(diamond, -5.0, 0.0), [])     # tangent at the bottom
        self.check_line(diamond, 0.0, self.pieces_at(diamond, 0.0, 0.0), radius=TAU)
        # concave vertex: the line through the reflex corner of the L
        ell = [poly([(0, 0), (10, 0), (10, 4), (4, 4), (4, 10), (0, 10)])]
        self.check_line(ell, 4.0, self.pieces_at(ell, 4.0, 0.0), radius=TAU)
        self.assert_pieces(self.pieces_at(ell, 4.0, 0.0), [(TAU, 4 - TAU)])

    # 12
    def test_line_running_on_a_contour_edge(self):
        a = [rect(0, 0, 10, 10), rect(3, 3, 7, 7)]
        for y in (0.0, 10.0):
            self.assertEqual(self.pieces_at(a, y, 0.0), [])
            self.assertEqual(self.pieces_at(a, y, C), [])
        self.assert_pieces(self.pieces_at(a, 3.0), [(R, 3 - R), (7 + R, 10 - R)])
        self.assert_pieces(self.pieces_at(a, 3.0, 0.0), [(TAU, 3 - TAU), (7 + TAU, 10 - TAU)])
        self.assert_pieces(self.pieces_at(a, 0.4), [(R, 10 - R)])   # exactly c from the edge

    # 13
    def test_very_narrow_material(self):
        self.assertEqual(run([rect(0, 0, 10, 0.79)], spacing=0.1)[0], [])
        lines, bounds = run([rect(0, 0, 10, 0.81)], spacing=1.0)
        self.assertEqual(len(lines), 1)
        self.check_lines([rect(0, 0, 10, 0.81)], lines, 0.0, bounds)
        # c = 0: a strip thinner than 2τ is numerically undecidable and gets no infill
        self.assertEqual(self.pieces_at([rect(0, 0, 10, 1.5e-6)], 7.5e-7, 0.0), [])
        self.assert_pieces(self.pieces_at([rect(0, 0, 10, 1e-3)], 5e-4, 0.0),
                           [(TAU, 10 - TAU)])

    # 14
    def test_very_narrow_cavity(self):
        slot = [rect(0, 0, 10, 10), rect(2, 4.9, 8, 5.1)]
        self.assert_pieces(self.pieces_at(slot, 5.0), [(R, 2 - R), (8 + R, 10 - R)])
        lines, bounds = run(slot, spacing=0.05)
        by_y = self.check_lines(slot, lines, 0.0, bounds)
        for y, pieces in by_y.items():
            if abs(y - 5.0) < 0.1 + R:
                self.assertTrue(all(x1 <= 2 or x0 >= 8 for x0, x1, _ in pieces))

    # 15
    def test_large_absolute_coordinates(self):
        local = [rect(0, 0, 10, 10), rect(3, 3, 7, 7)]
        shift = np.array([1e6, -1e6])
        far = [c + shift for c in local]
        near_pieces = self.pieces_at(local, 5.0)
        far_pieces = self.pieces_at(far, 5.0 - 1e6)
        self.assert_pieces(far_pieces, [(x0 + 1e6, x1 + 1e6) for x0, x1, _ in near_pieces],
                           delta=1e-8)
        lines, bounds = run(far, spacing=0.5, angle=0.4)
        self.check_lines(far, lines, 0.4, bounds)

    # 16
    def test_reversed_contour_orientation(self):
        a = [rect(0, 0, 10, 10), rect(3, 3, 7, 7)]
        rev = [rect(0, 0, 10, 10, reverse=True), rect(3, 3, 7, 7, reverse=True)]
        mixed = [rect(0, 0, 10, 10, reverse=True), rect(3, 3, 7, 7)]
        base, bounds = run(a, spacing=0.3, angle=0.5)
        for other in (rev, mixed):
            lines, _ = run(other, spacing=0.3, angle=0.5)
            self.assertEqual(len(lines), len(base))
            for (l0, i0), (l1, i1) in zip(base, lines):
                np.testing.assert_allclose(l0, l1, atol=1e-12)
                self.assertEqual(i0, i1)

    # 17
    def test_reordered_input_contours(self):
        b = [rect(0, 0, 20, 20), rect(5, 5, 15, 15), rect(8, 8, 12, 12)]
        perm = [b[2], b[0], b[1]]
        base, _ = run(b, spacing=0.45, angle=0.2)
        other, _ = run(perm, spacing=0.45, angle=0.2)
        relabel = {2: 0, 0: 1}                       # b index → perm index (outer rings)
        key = lambda item: (round(float(item[0][0, 0]), 9), round(float(item[0][0, 1]), 9))
        self.assertEqual(len(base), len(other))
        for (l0, i0), (l1, i1) in zip(sorted(base, key=key), sorted(other, key=key)):
            np.testing.assert_allclose(l0, l1, atol=1e-12)
            self.assertEqual(relabel[i0], i1)

    # 18
    def test_empty_fill_region(self):
        self.assertEqual(infill.infill_lines([], np.zeros((2, 3)), 1.0, TAU), [])
        self.assertEqual(run([rect(0, 0, 0.7, 0.7)], spacing=0.05)[0], [])
        ring = [rect(0, 0, 10, 10), rect(0.5, 0.5, 9.5, 9.5)]     # 0.5 mm wall, c = 0.4
        self.assertEqual(run(ring, spacing=0.05)[0], [])
        mesh = prism([(0, 0, 10, 10), (0.5, 0.5, 9.5, 9.5)])
        segments = slicer.generate_planar_segments(mesh, layer_height=1.0, infill=50.0)
        self.assertFalse([s for s in segments if s.kind == 'infill'])

    # 19
    def test_partial_last_layer_and_extrusion(self):
        mesh = prism([(0, 0, 10, 10), (3, 3, 7, 7)], height=2.1)
        w, area = 0.4, math.pi * (1.75 / 2) ** 2
        segments = slicer.generate_planar_segments(mesh, layer_height=0.5, infill=50.0,
                                                   line_width=w, include_travel=True,
                                                   cross_section_model='RECTANGULAR_V1')
        layers = list(slicer._planar_layers(0.0, 2.1, 0.5))
        self.assertAlmostEqual(layers[-1][1], 0.1, delta=1e-12)
        previous = None
        for seg in segments:
            if seg.kind == 'travel':
                self.assertFalse(seg.extruding)
                self.assertTrue(all(p.e == 0.0 for p in seg.points))
                continue
            if previous is not None:
                self.assertEqual(seg.points[0].e, previous.points[-1].e)   # no E across gaps
            previous = seg
            if seg.kind == 'infill':
                pts = np.array([(p.x, p.y) for p in seg.points])
                length = float(np.sum(np.hypot(*np.diff(pts, axis=0).T)))
                h = layers[seg.layer_id][1]
                self.assertAlmostEqual(seg.points[-1].e - seg.points[0].e,
                                       length * w * h / area, delta=1e-9)
        last = [s for s in segments if s.kind == 'infill' and s.layer_id == len(layers) - 1]
        self.assertTrue(last)
        # pieces split by the hole: separate extruding segments joined by travel only
        kinds = [s.kind for s in segments if s.layer_id == 0]
        self.assertIn('travel', kinds)

    # 20
    def test_invalid_or_self_intersecting_contours_are_rejected(self):
        bowtie = [poly([(0, 0), (10, 10), (10, 0), (0, 10)])]
        overlapping = [rect(0, 0, 10, 10), rect(5, 5, 15, 15)]
        touching = [rect(0, 0, 10, 10), rect(0, 3, 4, 7)]
        for contours in (bowtie, overlapping, touching):
            with self.assertRaises(ContourTopologyError):
                run(contours)
        with self.assertRaises(ContourTopologyError):
            run([np.array([(0, 0), (1, 1), (0, 0)], dtype=float)])
        with self.assertRaises(ValueError):
            run([rect(0, 0, math.nan, 10)])
        snakes = slicer.normalize_mesh_to_bed(trimesh.load(fixture(
            'definy test snakes.stl',
            'a0262842bfe88316b430393a4889cef7caabbde395947e4aaf56c20d175864ea')))
        with self.assertRaises(ContourTopologyError):
            slicer.generate_planar_segments(snakes, layer_height=0.5)

    # GATE-2 style invariant on a sliced prism, against the analytic region
    def test_prism_with_hole_has_no_extrusion_outside_material(self):
        rects = [(0, 0, 20, 20), (5, 5, 15, 15), (8, 8, 12, 12)]
        mesh = prism(rects)
        segments = slicer.generate_planar_segments(mesh, layer_height=1.0, infill=60.0,
                                                   infill_angle=0.3, align_to_bed=True)
        tolerance = max(20.0 * 1e-7, 1e-8)          # generate_planar_segments τ
        radius = C - tolerance
        for layer in (0, 1):
            rings = [np.array([(p.x, p.y) for p in s.points]) for s in segments
                     if s.kind == 'external_perimeter' and s.layer_id == layer]
            edges = edges_of(rings)
            infill_segments = [s for s in segments if s.kind == 'infill' and s.layer_id == layer]
            self.assertTrue(infill_segments)
            for s in infill_segments:
                p = np.array([s.points[0].x, s.points[0].y])
                q = np.array([s.points[-1].x, s.points[-1].y])
                self.assertGreaterEqual(segment_distance(edges, p, q), radius - 1e-9)
                self.assertEqual(depth(rings, [(p + q) / 2])[0] % 2, 1)

    def test_statistics_and_single_region_build(self):
        stats = {}
        b = [rect(0, 0, 20, 20), rect(5, 5, 15, 15), rect(8, 8, 12, 12)]
        lines, _ = run(b, spacing=0.5, stats=stats)
        self.assertEqual(stats['rings'], 3)
        self.assertEqual(stats['max_depth'], 2)
        self.assertEqual(stats['pieces'], len(lines))
        self.assertEqual(stats['odd_parity_lines'], 0)
        self.assertLessEqual(stats['edge_tests'], stats['lines'] * stats['edges'])


CHILD_CASES = ('PlanarInfillTests',)


class ActivePlanarInfillTests(unittest.TestCase):
    def test_active_planar_infill(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActivePlanarInfillTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActivePlanarInfillTests, CHILD_CASES)
