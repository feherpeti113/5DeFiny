"""Planar perimeter centreline offset (TASK-MATH-10).

Contract
--------
Input: the validated, pairwise disjoint closed rings of one planar layer section
(``planar_contours.connect_segments``; even-odd material region Ω, TASK-MATH-02/05).
Output: the boundary rings of the inset region Ω_d for a signed distance ``d ≥ 0``
measured *into material*: outer boundaries move inwards, holes grow. The rings are the
perimeter centrelines; for a bead of nominal width w the first centreline uses
``d = w/2``, so the nominal footprint (centreline ⊕ disk w/2) touches ∂Ω from inside.
Units: millimetres in the layer XY frame. Only one perimeter is produced (the slicer
has no perimeter-count/spacing contract).

Construction (miter join, positive winding union)
-------------------------------------------------
1. Every ring is oriented with material on its left (even nesting depth CCW, odd CW).
2. Raw offset path: every edge is shifted by ``d`` along its left normal. Joins:
   * convex material vertex (left turn): the path detours through the original vertex
     (end of previous offset edge → vertex → start of next offset edge); the union
     below cuts it back to the exact intersection of the two offset edges. Nearly
     straight turns (cos θ > 0.9999, trim ≤ half of both edges) use that intersection
     directly;
   * reflex material vertex (right turn): miter point ``v + d(n1+n2)/(1+n1·n2)`` when
     its distance ``d / cos(θ/2)`` is at most ``miter_limit · d``; otherwise a square
     cut perpendicular to the bisector at distance ``d`` from the vertex. Every join
     point stays within ``max(miter_limit, √2)·d`` of its source vertex.
3. All raw segments are intersected exactly (rational arithmetic on the float raw
   coordinates) and split; a split edge is kept when the winding number of the raw
   paths is > 0 on its left and ≤ 0 on its right (positive fill rule). This removes
   reversed edges of collapsing features, separates regions that split at narrow
   necks, merges growing holes and deletes regions thinner than ``2d``.
4. Kept edges are linked into rings, exactly collinear split vertices are removed,
   vertices are rounded to float, and the rings are validated with the TASK-MATH-02/05
   topology checks. Rings whose mean half-width ``|A|/P`` is at most the weld
   tolerance are dropped and reported.

Join points lie at distance ≥ d from their source vertex and offset edges at exactly d
from their source edge, so every centreline point keeps a distance ≥ d (up to float
rounding) from ∂Ω; it is never placed in a void. At reflex corners the miter/square
join lies deeper in the material than the Euclidean round join (corner extension
bounded as above).

Failure semantics: invalid parameters → ``ValueError``; invalid input rings →
``ContourTopologyError`` (TASK-MATH-02); an offset that cannot be emitted as valid
disjoint rings (touching boundaries, orientation/ownership mismatch, rounding faults)
→ ``PerimeterOffsetError`` with diagnostics. ``d == 0`` returns the input rings
unchanged (legacy boundary placement).
"""
from __future__ import annotations

import math
from fractions import Fraction

import numpy as np

from .planar_contours import ContourTopologyError, _turn, nesting
from .planar_infill import _rings, validate_rings
from .reference_plane_slicing import _inside, _shoelace

OFFSET_VERSION = 'PERIMETER_OFFSET_MITER_V1'
DEFAULT_MITER_LIMIT = 2.0
_STRAIGHT_COS = 0.9999


class PerimeterOffsetError(ContourTopologyError):
    """The inset region cannot be emitted as valid, disjoint perimeter rings."""

    status = 'INVALID_PERIMETER_OFFSET'


def _fail(code, **details):
    raise PerimeterOffsetError([{'component': details.pop('component', None), 'code': code,
                                 'layer': None, 'slice_z_mm': None, **details}])


def _material_left(rings):
    areas = [_shoelace(ring - ring[0]) for ring in rings]
    depths, _ = nesting(rings, areas)
    oriented = []
    for ring, area, depth in zip(rings, areas, depths):
        if (area > 0) != (depth % 2 == 0):
            ring = np.concatenate((ring[:1], ring[:0:-1]))
        oriented.append(ring)
    return oriented, areas, depths


def _raw_path(ring, d, limit, stats):
    """Raw offset path of one material-left ring (list of float points)."""
    out = []
    count = len(ring)
    for i in range(count):
        a, v, b = ring[i - 1], ring[i], ring[(i + 1) % count]
        e1, e2 = v - a, b - v
        l1, l2 = math.hypot(*e1), math.hypot(*e2)
        u1, u2 = e1 / l1, e2 / l2
        n1, n2 = np.array([-u1[1], u1[0]]), np.array([-u2[1], u2[0]])
        turn = _turn(_pt(a), _pt(v), _pt(b))
        cosine = float(u1 @ u2)
        denom = 1.0 + float(n1 @ n2)
        if turn == 0 and cosine < 0:
            _fail('DEGENERATE_VERTEX', vertex=(float(v[0]), float(v[1])))
        if turn == 0:
            out.append(v + d * n1)
        elif turn > 0:                                   # convex material vertex
            trim = d * math.sqrt(max(0.0, (1 - cosine) / (1 + cosine)))
            if cosine > _STRAIGHT_COS and trim <= 0.5 * min(l1, l2):
                out.append(v + d * (n1 + n2) / denom)
            else:
                out.extend((v + d * n1, v.copy(), v + d * n2))
                stats['detours'] += 1
        else:                                            # reflex material vertex
            half_cos = math.sqrt(max(0.0, denom / 2.0))
            if half_cos > 0 and 1.0 / half_cos <= limit:
                out.append(v + d * (n1 + n2) / denom)
                stats['miter_joins'] += 1
                stats['max_join_extension'] = max(stats['max_join_extension'], 1.0 / half_cos)
            else:
                bisector = (n1 + n2) / np.linalg.norm(n1 + n2)
                t1 = d * (1.0 - float(n1 @ bisector)) / float(u1 @ bisector)
                t2 = d * (1.0 - float(n2 @ bisector)) / float(-(u2 @ bisector))
                s1, s2 = v + d * n1 + t1 * u1, v + d * n2 - t2 * u2
                out.extend((s1, s2))
                stats['square_joins'] += 1
                stats['max_join_extension'] = max(
                    stats['max_join_extension'], np.linalg.norm(s1 - v) / d,
                    np.linalg.norm(s2 - v) / d)
    return out


def _pt(point):
    return float(point[0]), float(point[1])


def _q(point):
    return Fraction(float(point[0])), Fraction(float(point[1]))


def _cross(ax, ay, bx, by):
    return ax * by - ay * bx


def _split_parameters(segments):
    """Exact split parameters (0..1) of every raw segment at all its intersections."""
    count = len(segments)
    splits = [{Fraction(0), Fraction(1)} for _ in range(count)]
    if not count:
        return splits, 0
    p = np.array([s[0] for s in segments])
    q = np.array([s[1] for s in segments])
    xmin, xmax = np.minimum(p[:, 0], q[:, 0]), np.maximum(p[:, 0], q[:, 0])
    ymin, ymax = np.minimum(p[:, 1], q[:, 1]), np.maximum(p[:, 1], q[:, 1])
    order = np.argsort(xmin, kind='stable')
    sorted_xmin = xmin[order]
    crossings = 0
    for rank, i in enumerate(order):
        hi = int(np.searchsorted(sorted_xmin, xmax[i], side='right'))
        others = order[rank + 1:hi]
        others = others[(ymin[others] <= ymax[i]) & (ymax[others] >= ymin[i])]
        a, b = _pt(p[i]), _pt(q[i])
        for j in others:
            c, e = _pt(p[j]), _pt(q[j])
            shared = (a == c) + (a == e) + (b == c) + (b == e)
            if shared == 1:
                # two segments with exactly one common endpoint meet only there unless
                # they are collinear (overlap): that endpoint is already a split (0 / 1)
                other = e if c in (a, b) else c
                if _turn(a, b, other) != 0:
                    continue
            o1, o2 = _turn(a, b, c), _turn(a, b, e)
            o3, o4 = _turn(c, e, a), _turn(c, e, b)
            if o1 * o2 > 0 or o3 * o4 > 0:
                continue
            A, B, C, E = _q(a), _q(b), _q(c), _q(e)
            rx, ry = B[0] - A[0], B[1] - A[1]
            sx, sy = E[0] - C[0], E[1] - C[1]
            if o1 == 0 and o2 == 0:                       # collinear: overlap ends
                if o3 != 0 or o4 != 0:
                    continue
                rr, ss = rx * rx + ry * ry, sx * sx + sy * sy
                for point in (C, E):
                    t = ((point[0] - A[0]) * rx + (point[1] - A[1]) * ry) / rr
                    if 0 <= t <= 1:
                        splits[i].add(t)
                for point in (A, B):
                    t = ((point[0] - C[0]) * sx + (point[1] - C[1]) * sy) / ss
                    if 0 <= t <= 1:
                        splits[j].add(t)
                continue
            den = _cross(rx, ry, sx, sy)
            t = _cross(C[0] - A[0], C[1] - A[1], sx, sy) / den
            u = _cross(C[0] - A[0], C[1] - A[1], rx, ry) / den
            splits[i].add(t)
            splits[j].add(u)
            if 0 < t < 1 or 0 < u < 1:
                crossings += 1
    return splits, crossings


class _Arrangement:
    """Split raw edges with exact endpoints and their winding classification."""

    def __init__(self, paths):
        segments, owner = [], []
        for ring_index, path in enumerate(paths):
            for k in range(len(path)):
                a, b = path[k], path[(k + 1) % len(path)]
                if a[0] != b[0] or a[1] != b[1]:
                    segments.append((np.asarray(a, float), np.asarray(b, float)))
                    owner.append(ring_index)
        splits, self.crossings = _split_parameters(segments)
        self.edges, self.ring_of_edge = [], []
        for (a, b), params, ring_index in zip(segments, splits, owner):
            A, B = _q(a), _q(b)
            points = []
            for t in sorted(params):
                point = A if t == 0 else B if t == 1 else (A[0] + t * (B[0] - A[0]),
                                                            A[1] + t * (B[1] - A[1]))
                if not points or points[-1] != point:
                    points.append(point)
            for start, end in zip(points, points[1:]):
                self.edges.append((start, end))
                self.ring_of_edge.append(ring_index)
        self.incidence = {}
        self.groups = {}
        for index, (start, end) in enumerate(self.edges):
            self.incidence[start] = self.incidence.get(start, 0) + 1
            self.incidence[end] = self.incidence.get(end, 0) + 1
            self.groups.setdefault(frozenset((start, end)), []).append(index)
        exact = np.array([[float(s[0]), float(s[1]), float(e[0]), float(e[1])]
                          for s, e in self.edges]).reshape(-1, 4)
        self.scale = float(np.abs(exact).max()) + 1.0 if len(exact) else 1.0
        # frames: 0 = (x, y), 1 = rotated by -90° (y, -x) for horizontal edges
        self.float_frames = [exact, np.stack((exact[:, 1], -exact[:, 0], exact[:, 3],
                                              -exact[:, 2]), axis=1)]

    @staticmethod
    def _frame(point, frame):
        return point if frame == 0 else (point[1], -point[0])

    def _winding(self, m, frame, exclude):
        """Winding number just on the +x side (in ``frame``) of the point ``m``."""
        mx, my = self._frame(m, frame)
        f = self.float_frames[frame]
        mxf, myf = float(mx), float(my)
        margin = self.scale * 2.0 ** -40
        candidates = np.flatnonzero(
            (np.minimum(f[:, 1], f[:, 3]) <= myf + margin)
            & (np.maximum(f[:, 1], f[:, 3]) >= myf - margin)
            & (np.maximum(f[:, 0], f[:, 2]) >= mxf - margin))
        winding = 0
        for k in candidates:
            if k in exclude:
                continue
            (ax, ay), (bx, by) = (self._frame(p, frame) for p in self.edges[k])
            if ay <= my < by:
                if (bx - ax) * (my - ay) - (by - ay) * (mx - ax) > 0:
                    winding += 1
            elif by <= my < ay:
                if (bx - ax) * (my - ay) - (by - ay) * (mx - ax) < 0:
                    winding -= 1
        return winding

    def classify(self, index):
        """(left, right) winding of the raw paths beside split edge ``index``."""
        start, end = self.edges[index]
        group = self.groups[frozenset((start, end))]
        delta = sum(1 if self.edges[k][0] == start else -1 for k in group)
        frame = 0 if start[1] != end[1] else 1
        s, e = self._frame(start, frame), self._frame(end, frame)
        m = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        ray_side = self._winding(m, frame, set(group))
        if e[1] - s[1] < 0:                    # +x side is the left side
            return ray_side, ray_side - delta
        return ray_side + delta, ray_side

    def boundary(self):
        """Directed boundary edges of {winding > 0}, chain by chain."""
        kept, done = [], set()
        chain_class = None
        previous_end = None
        for index, (start, end) in enumerate(self.edges):
            group = self.groups[frozenset((start, end))]
            if len(group) > 1:
                if min(group) in done:
                    continue
                done.add(min(group))
                left, right = self.classify(index)
                if left > 0 >= right:
                    kept.append((start, end))
                elif right > 0 >= left:
                    kept.append((end, start))
                chain_class = None
                continue
            # one chain continues through a vertex used only by this path (incidence 2)
            if not (chain_class is not None and previous_end == start
                    and self.incidence[start] == 2):
                chain_class = self.classify(index)
            previous_end = end
            left, right = chain_class
            if left > 0 >= right:
                kept.append((start, end))
            elif right > 0 >= left:
                kept.append((end, start))
        return kept


def _link(edges):
    outgoing = {}
    for start, end in edges:
        if start in outgoing:
            _fail('TOUCHING_BOUNDARY', vertex=(float(start[0]), float(start[1])))
        outgoing[start] = end
    rings, seen = [], set()
    for first in sorted(outgoing):
        if first in seen:
            continue
        ring, point = [], first
        while point not in seen:
            seen.add(point)
            ring.append(point)
            point = outgoing.get(point)
            if point is None:
                _fail('OPEN_BOUNDARY', vertex=(float(ring[-1][0]), float(ring[-1][1])))
        if point != first:
            _fail('OPEN_BOUNDARY', vertex=(float(point[0]), float(point[1])))
        rings.append(ring)
    return rings


def _drop_collinear_splits(ring, incidence):
    changed = True
    while changed and len(ring) > 3:
        changed = False
        for i in range(len(ring)):
            a, v, b = ring[i - 1], ring[i], ring[(i + 1) % len(ring)]
            if incidence.get(v, 2) <= 2:
                continue
            cross = (v[0] - a[0]) * (b[1] - v[1]) - (v[1] - a[1]) * (b[0] - v[0])
            dot = (v[0] - a[0]) * (b[0] - v[0]) + (v[1] - a[1]) * (b[1] - v[1])
            if cross == 0 and dot > 0:
                del ring[i]
                changed = True
                break
    return ring


def _canonical(ring):
    start = min(range(len(ring)), key=lambda i: (ring[i, 0], ring[i, 1]))
    return np.concatenate((ring[start:], ring[:start]))


def _float_points(ring):
    """Float vertices of an exact ring without consecutive equal points (rounding
    duplicates), and the number of points removed that way."""
    points = np.array([(float(x), float(y)) for x, y in ring])
    keep = np.any(points != np.roll(points, 1, axis=0), axis=1)
    return points[keep], int(np.count_nonzero(~keep))


def _emit(exact_rings, tolerance):
    """(float rings, dropped exact ring indices, rounding duplicates): rings below the
    resolution (``|A| <= tolerance · P`` or fewer than 3 vertices) are dropped; the others
    start at their lexicographic minimum and are sorted by it."""
    output, dropped, duplicates = [], [], 0
    for index, ring in enumerate(exact_rings):
        points, removed = _float_points(ring)
        duplicates += removed
        if len(points) < 3:
            dropped.append(index)
            continue
        area = _shoelace(points - points[0])
        perimeter = float(np.sum(np.linalg.norm(points - np.roll(points, 1, axis=0), axis=1)))
        if abs(area) <= tolerance * perimeter:
            dropped.append(index)
            continue
        output.append(_canonical(points))
    output.sort(key=lambda ring: (ring[0, 0], ring[0, 1]))
    return output, dropped, duplicates


def offset_rings(contours, distance, tolerance, *, miter_limit=DEFAULT_MITER_LIMIT,
                 stats=None, normalizer=None):
    """Perimeter centreline rings of the even-odd region of ``contours`` inset by ``distance``.

    Returns closed paths (``(k + 1, 2)`` arrays, last == first), material on the left
    (outer CCW, holes CW), each starting at its lexicographically smallest vertex and
    sorted by it. ``stats`` (dict) receives counts, the source island (input outer
    ring index) of every output ring and the input islands that disappeared.

    ``normalizer`` (PERIMETER-ROBUSTNESS-01, opt-in; None = unchanged): a
    ``core.slicing.perimeter_normalization.PerimeterNormalizer``. It is asked only when the
    output validation fails; it may merge output vertices that the contour tolerance cannot
    tell apart, or raise the same error. Sections that pass are returned unchanged.
    """
    distance, tolerance, miter_limit = float(distance), float(tolerance), float(miter_limit)
    if not math.isfinite(distance) or distance < 0.0:
        raise ValueError('A perimeter-eltolás legyen véges és nemnegatív.')
    if not math.isfinite(tolerance) or tolerance <= 0.0:
        raise ValueError('A perimeter-eltolás toleranciája legyen véges és pozitív.')
    if not math.isfinite(miter_limit) or miter_limit < 1.0:
        raise ValueError('A miter-korlát legyen véges és legalább 1.')
    info = {'version': OFFSET_VERSION, 'distance_mm': distance, 'miter_limit': miter_limit,
            'input_rings': 0, 'output_rings': 0, 'crossings': 0, 'detours': 0,
            'miter_joins': 0, 'square_joins': 0, 'max_join_extension': 0.0,
            'dropped_rings': 0, 'source_island': [], 'collapsed_islands': []}
    rings = _rings(contours)
    info['input_rings'] = len(rings)
    if stats is not None:
        stats.update(info)
    if not rings:
        return []
    validate_rings(rings, tolerance)
    if distance == 0.0:
        info.update(output_rings=len(rings), source_island=None)
        if stats is not None:
            stats.update(info)
        return [np.concatenate((ring, ring[:1])) for ring in rings]
    oriented, areas, depths = _material_left(rings)
    paths = [_raw_path(ring, distance, miter_limit, info) for ring in oriented]
    arrangement = _Arrangement(paths)
    info['crossings'] = arrangement.crossings
    exact_rings = [_drop_collinear_splits(ring, arrangement.incidence)
                   for ring in _link(arrangement.boundary())]
    output, dropped, _ = _emit(exact_rings, tolerance)
    info['dropped_rings'] = len(dropped)
    if output:
        try:
            validate_rings(output, tolerance)
        except ContourTopologyError as exc:
            error = PerimeterOffsetError([{**d, 'code': 'INVALID_OFFSET_RING:' + d['code']}
                                          for d in exc.diagnostics])
            if normalizer is None:
                raise error from exc
            output = normalizer.resolve(exact_rings, error, rings, distance, tolerance)
        out_areas = [_shoelace(ring - ring[0]) for ring in output]
        out_depths, _ = nesting(output, out_areas)
        for index, (area, depth) in enumerate(zip(out_areas, out_depths)):
            if (area > 0) != (depth % 2 == 0):
                _fail('ORIENTATION_MISMATCH', component=index)
    owners = []
    for index, ring in enumerate(output):
        sample = ring[0]
        containing = [k for k, source in enumerate(rings)
                      if _inside(sample - source[0], source - source[0])]
        if not containing:
            _fail('OWNERSHIP', component=index)
        innermost = min(containing, key=lambda k: abs(areas[k]))
        if depths[innermost] % 2:
            _fail('OWNERSHIP', component=index)
        owners.append(innermost)
    info['source_island'] = owners
    info['collapsed_islands'] = [k for k, depth in enumerate(depths)
                                 if depth % 2 == 0 and k not in owners]
    info['output_rings'] = len(output)
    if normalizer is not None:
        normalizer.finish(rings, areas, depths, exact_rings, dropped, output, owners, info)
    if stats is not None:
        stats.update(info)
    return [np.concatenate((ring, ring[:1])) for ring in output]
