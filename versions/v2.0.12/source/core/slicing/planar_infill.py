"""TASK-MATH-05 – planar infill as scanline ∩ composite material region.

Material region
---------------
A layer section is a set of validated, pairwise disjoint closed rings
(``planar_contours.connect_segments``). The material region Ω is given by the
even-odd rule over ALL rings of the layer: a point is material when it lies inside an
odd number of rings. With the TASK-MATH-02 nesting depth (``planar_contours.nesting``)
this is: depth 0 outer boundary, 1 hole, 2 island in a hole, 3 hole in that island …
(any depth). Each material component is identified by its outer (even-depth) ring.

Scanlines
---------
Infill lines are L_k = {p : p·n = d0 + k·spacing}. Callers rotate the rings into a scan
frame where n = (0, 1), so L_k is the horizontal line y = y_k. For every line

    X_k = sorted{ x : edge (a, b) of any ring with (a_y > y_k) ≠ (b_y > y_k) }

(half-open crossing rule: a vertex on the line is counted by exactly one of its two
edges or by none, edges lying on the line are never counted). |X_k| is even and
I_k = L_k ∩ Ω = ⋃_i [X_k[2i], X_k[2i+1]].

Clearance (margin)
------------------
For a margin c ≥ 0 the infill centreline must lie in the inset region
Ω_c = {p ∈ Ω : dist(p, ∂Ω) ≥ c}: the outer boundaries move inwards, holes grow. On a
line, the points closer than r to an edge (a, b) form the intersection of the line
with the capsule {p : dist(p, [a, b]) < r}, a convex set and therefore one open
interval (union of the two end disks and the band |(p − a)·n̂| < r, 0 ≤ (p − a)·û ≤ |b − a|).
The centreline set is I_k minus the union of these intervals over all edges, i.e. an
exact Euclidean inset (not a shift along the scan direction).

The radius is r = max(c − τ, τ), τ = the contour weld tolerance: coordinates closer
than τ are one point of the contour model, so a centreline within τ of ∂Ω (on an
edge, through a vertex, tangent) is numerically undecidable and is never extruded,
and the requested margin is met up to τ. Pieces of length ≤ τ are dropped.

Guarantee: the extruded centreline lies in Ω_{c−τ}. With c ≥ w/2 + τ the nominal 2-D
footprint of a strand of width w (centreline ⊕ disk w/2) lies inside Ω of the
section plane. This is NOT a proof that the 3-D strand volume fits the part between
the slab faces; the slab section is taken at the layer mid-plane (TASK-MATH-01).
"""
from __future__ import annotations

import math

import numpy as np

from .planar_contours import ContourTopologyError, connect_segments, nesting
from .reference_plane_slicing import _shoelace

INFILL_ALGORITHM = 'FIVEAXIS_PLANAR_EVEN_ODD_INFILL_V1'


def _rings(contours):
    """Finite (N, 2) arrays without the repeated closing vertex."""
    rings = []
    for contour in contours:
        ring = np.asarray(contour, dtype=float).reshape(-1, 2)
        if not np.isfinite(ring).all():
            raise ValueError('Az infill kontúrja nem véges koordinátákat tartalmaz.')
        if len(ring) > 1 and np.array_equal(ring[0], ring[-1]):
            ring = ring[:-1]
        rings.append(ring)
    return rings


def validate_rings(rings, tolerance):
    """Reject open, degenerate, self-intersecting or mutually intersecting rings.

    Uses the TASK-MATH-02 graph and geometry checks; raises ContourTopologyError.
    """
    segments = [(tuple(a), tuple(b)) for ring in rings
                for a, b in zip(ring, np.roll(ring, -1, axis=0))]
    connect_segments(segments, tolerance)
    if any(len(ring) < 3 for ring in rings):
        raise ContourTopologyError([{'component': i, 'code': 'DEGENERATE_CONTOUR',
                                     'layer': None, 'slice_z_mm': None}
                                    for i, ring in enumerate(rings) if len(ring) < 3])


class ScanRegion:
    """Even-odd material region of one layer in a scan frame (lines y = const).

    Built once per layer and scan direction: edge arrays sorted by their lower y,
    ring nesting and the island (outer ring) of every ring. ``intervals(y)`` then
    costs O(log E + m log m) plus the candidate edges m of that line.
    """

    def __init__(self, rings, tolerance, *, island_ids=None):
        self.tolerance = float(tolerance)
        if not math.isfinite(self.tolerance) or self.tolerance <= 0.0:
            raise ValueError('Az infill toleranciája legyen véges és pozitív.')
        self.rings = _rings(rings)
        areas = [_shoelace(ring - ring[0]) for ring in self.rings]
        self.depths, self.parents = nesting(self.rings, areas)
        outer = []
        for index, depth in enumerate(self.depths):
            outer.append(index if depth % 2 == 0 else self.parents[index])
        ids = list(range(len(self.rings))) if island_ids is None else list(island_ids)
        self.island_of_ring = [ids[ring] for ring in outer]
        if self.rings:
            a = np.concatenate([ring for ring in self.rings])
            b = np.concatenate([np.roll(ring, -1, axis=0) for ring in self.rings])
            owner = np.concatenate([np.full(len(ring), i) for i, ring in enumerate(self.rings)])
        else:
            a = b = np.zeros((0, 2))
            owner = np.zeros(0, dtype=int)
        low_y, high_y = np.minimum(a[:, 1], b[:, 1]), np.maximum(a[:, 1], b[:, 1])
        order = np.argsort(low_y, kind='stable')
        self.a, self.b, self.owner = a[order], b[order], owner[order]
        self.low_y, self.high_y = low_y[order], high_y[order]
        self.max_span = float((self.high_y - self.low_y).max()) if len(order) else 0.0
        self.stats = {'lines': 0, 'edge_tests': 0, 'crossings': 0, 'capsule_tests': 0,
                      'material_intervals': 0, 'pieces': 0, 'dropped_short': 0,
                      'odd_parity_lines': 0}

    def clearance_radius(self, clearance):
        clearance = float(clearance)
        if not math.isfinite(clearance) or clearance < 0.0:
            raise ValueError('Az infill margója legyen véges és nemnegatív.')
        return max(clearance - self.tolerance, self.tolerance)

    def _candidates(self, y, reach):
        # edges with low_y ≤ y + reach and high_y ≥ y − reach
        stop = int(np.searchsorted(self.low_y, y + reach, side='right'))
        start = int(np.searchsorted(self.low_y, y - reach - self.max_span, side='left'))
        index = np.arange(start, stop)
        return index[self.high_y[start:stop] >= y - reach]

    def material(self, y):
        """[(x0, x1, island_id)] = L ∩ Ω on the line y, or None if parity is odd."""
        cand = self._candidates(y, 0.0)
        self.stats['edge_tests'] += len(cand)
        a, b = self.a[cand], self.b[cand]
        crosses = (a[:, 1] > y) != (b[:, 1] > y)
        first, second, owner = a[crosses], b[crosses], self.owner[cand][crosses]
        xs = first[:, 0] + ((y - first[:, 1]) / (second[:, 1] - first[:, 1])
                            * (second[:, 0] - first[:, 0]))
        self.stats['crossings'] += len(xs)
        if len(xs) % 2:
            self.stats['odd_parity_lines'] += 1         # numerically undecidable
            return None
        order = np.argsort(xs, kind='stable')
        xs, owner = xs[order], owner[order]
        return [(float(xs[i]), float(xs[i + 1]), self.island_of_ring[int(owner[i])])
                for i in range(0, len(xs), 2)]

    def forbidden(self, y, radius):
        """Sorted, merged open intervals of points on y closer than ``radius`` to ∂Ω."""
        cand = self._candidates(y, radius)
        self.stats['capsule_tests'] += len(cand)
        if not len(cand):
            return []
        a, b = self.a[cand], self.b[cand]
        lo = np.full(len(cand), np.inf)
        hi = np.full(len(cand), -np.inf)
        for end in (a, b):                                       # end disks
            dy = y - end[:, 1]
            inside = np.abs(dy) < radius
            half = np.sqrt(np.maximum(radius * radius - dy * dy, 0.0))
            lo = np.where(inside, np.minimum(lo, end[:, 0] - half), lo)
            hi = np.where(inside, np.maximum(hi, end[:, 0] + half), hi)
        d = b - a
        length = np.hypot(d[:, 0], d[:, 1])
        ok = length > 0
        with np.errstate(divide='ignore', invalid='ignore'):
            ux, uy = d[:, 0] / length, d[:, 1] / length
        nx, ny = -uy, ux
        dy = y - a[:, 1]
        band_lo = np.full(len(cand), -np.inf)
        band_hi = np.full(len(cand), np.inf)
        with np.errstate(divide='ignore', invalid='ignore'):
            # 0 ≤ (x − a_x)·u_x + dy·u_y ≤ |d|
            s0, s1 = (0.0 - dy * uy) / ux, (length - dy * uy) / ux
            vertical = ux == 0
            along = (dy * uy >= 0) & (dy * uy <= length)
            band_lo = np.where(vertical, np.where(along, -np.inf, np.inf),
                               a[:, 0] + np.minimum(s0, s1))
            band_hi = np.where(vertical, np.where(along, np.inf, -np.inf),
                               a[:, 0] + np.maximum(s0, s1))
            # |(x − a_x)·n_x + dy·n_y| < r
            t0, t1 = (-radius - dy * ny) / nx, (radius - dy * ny) / nx
            horizontal = nx == 0
            near = np.abs(dy * ny) < radius
            n_lo = np.where(horizontal, np.where(near, -np.inf, np.inf),
                            a[:, 0] + np.minimum(t0, t1))
            n_hi = np.where(horizontal, np.where(near, np.inf, -np.inf),
                            a[:, 0] + np.maximum(t0, t1))
        b_lo, b_hi = np.maximum(band_lo, n_lo), np.minimum(band_hi, n_hi)
        band = ok & (b_lo < b_hi)
        lo = np.where(band, np.minimum(lo, b_lo), lo)
        hi = np.where(band, np.maximum(hi, b_hi), hi)
        keep = lo < hi
        spans = sorted(zip(lo[keep].tolist(), hi[keep].tolist()))
        merged = []
        for s0, s1 in spans:
            if merged and s0 <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], s1)
            else:
                merged.append([s0, s1])
        return merged

    def intervals(self, y, clearance):
        """Centreline pieces (x0, x1, island_id) of the line y inside Ω_c."""
        self.stats['lines'] += 1
        material = self.material(y)
        if not material:
            return []
        self.stats['material_intervals'] += len(material)
        blocked = self.forbidden(y, self.clearance_radius(clearance))
        pieces = []
        for x0, x1, island in material:
            cursor = x0
            for f0, f1 in blocked:
                if f1 <= cursor or f0 >= x1:
                    continue
                if f0 > cursor:
                    pieces.append((cursor, f0, island))
                cursor = max(cursor, f1)
                if cursor >= x1:
                    break
            if cursor < x1:
                pieces.append((cursor, x1, island))
        out = []
        for x0, x1, island in pieces:
            if x1 - x0 > self.tolerance:
                out.append((x0, x1, island))
            else:
                self.stats['dropped_short'] += 1
        self.stats['pieces'] += len(out)
        return out


def infill_lines(contours, bounds, spacing, tolerance, angle=0.0, boundary_clearance=0.0,
                 return_island_ids=False, *, validate=True, stats=None):
    """Planar infill lines clipped to the even-odd region of ALL contours of a layer.

    Line family and frame are those of the previous per-contour implementation: the
    rings are rotated by ``angle`` about the XY centre of ``bounds``, lines run at
    y = y_min + c + k·spacing up to y_max − c of the rotated contours, and each piece
    is rotated back. Pieces of one line are ordered by island (outer ring index),
    then by x. ``validate`` re-checks the ring topology (callers that pass the output
    of ``connect_segments`` with the same tolerance may skip it).
    """
    if not contours:
        return []
    spacing, tolerance = float(spacing), float(tolerance)
    if not math.isfinite(spacing) or spacing <= 0.0:
        raise ValueError('Az infill sortávolsága legyen véges és pozitív.')
    if not math.isfinite(float(angle)):
        raise ValueError('Az infill szöge legyen véges.')
    rings = _rings(contours)
    if validate:
        validate_rings(rings, tolerance)
    center = (np.asarray(bounds, dtype=float)[0, :2] + np.asarray(bounds, dtype=float)[1, :2]) / 2.0
    cosine, sine = math.cos(angle), math.sin(angle)
    rotation = np.array([[cosine, -sine], [sine, cosine]])
    rotated = [(ring - center) @ rotation.T + center for ring in rings]
    region = ScanRegion(rotated, tolerance)
    contour_points = np.concatenate(rotated)
    low, high = contour_points.min(axis=0), contour_points.max(axis=0)
    low[1] += boundary_clearance
    high[1] -= boundary_clearance
    lines = []
    if high[1] > low[1]:
        for y in np.arange(low[1], high[1] + tolerance, spacing):
            pieces = sorted(region.intervals(float(y), boundary_clearance),
                            key=lambda piece: (piece[2], piece[0]))
            for x0, x1, island in pieces:
                line = np.array([[x0, y], [x1, y]])
                line = (line - center) @ rotation + center
                lines.append((line, island) if return_island_ids else line)
    if stats is not None:
        stats.update(region.stats)
        stats['edges'] = int(len(region.a))
        stats['rings'] = len(rings)
        stats['max_depth'] = max(region.depths, default=0)
    return lines
