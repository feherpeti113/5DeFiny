"""TASK-MATH-05 – planar infill with holes: reproduction, audit and measurements.

    python scripts/task_math_05.py gate0 --label baseline   # before the change
    python scripts/task_math_05.py gate0 --label fixed      # after the change
    python scripts/task_math_05.py stl                      # GATE-2 STL audit
    python scripts/task_math_05.py bench                    # GATE-3 measurements

The auditor is independent of the infill implementation: it takes the generated
external perimeters of a layer as the boundary of the material region Ω (even-odd
rule), splits every extruding infill piece at all boundary crossings and classifies
each piece by its midpoint. Lengths, volumes (V = L·w·h) and filament (ΔE) outside
Ω, duplicated collinear coverage and the minimum centreline distance to ∂Ω are
reported. Results are written to ``headless_results/task_math_05/``. No G-code.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import platform
import sys
import tempfile
import time
import tracemalloc

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
OUT = ROOT / 'headless_results' / 'task_math_05'
sys.path.insert(0, str(SOURCE))

import trimesh                                                      # noqa: E402

from core import slicer                                             # noqa: E402
from core.machine import calibration                                # noqa: E402
from core.mesh_io import load_stl                                   # noqa: E402

LINE_WIDTH = 0.4
BOUNDARY_EPS = 1e-6      # a centreline piece this close to ∂Ω is not safely inside
FILAMENT_AREA = math.pi * (1.75 / 2.0) ** 2


# ---------------------------------------------------------------------------
# Analytic test bodies
# ---------------------------------------------------------------------------

def rectilinear_prism(rects, height=2.0, z0=0.0):
    """Watertight prism over the even-odd union of nested axis-aligned rectangles.

    ``rects`` = [(x0, y0, x1, y1), …]; a grid cell is material when it lies in an odd
    number of rectangles. Caps are triangulated per grid cell, walls per boundary cell
    edge, so every edge has exactly two faces (no T-junctions).
    """
    xs = sorted({v for r in rects for v in (r[0], r[2])})
    ys = sorted({v for r in rects for v in (r[1], r[3])})

    def material(i, j):
        if not (0 <= i < len(xs) - 1 and 0 <= j < len(ys) - 1):
            return False
        cx, cy = (xs[i] + xs[i + 1]) / 2, (ys[j] + ys[j + 1]) / 2
        return sum(r[0] < cx < r[2] and r[1] < cy < r[3] for r in rects) % 2 == 1

    vid = {}

    def v(x, y, z):
        return vid.setdefault((x, y, z), len(vid))
    faces = []
    z1 = z0 + height
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            if not material(i, j):
                continue
            a, b, c, d = (xs[i], ys[j]), (xs[i + 1], ys[j]), (xs[i + 1], ys[j + 1]), (xs[i], ys[j + 1])
            faces += [(v(*a, z1), v(*b, z1), v(*c, z1)), (v(*a, z1), v(*c, z1), v(*d, z1)),
                      (v(*a, z0), v(*c, z0), v(*b, z0)), (v(*a, z0), v(*d, z0), v(*c, z0))]
            # walls on edges to non-material neighbours (outward winding)
            for (p, q), (ni, nj) in ((((a, b)), (i, j - 1)), (((b, c)), (i + 1, j)),
                                    (((c, d)), (i, j + 1)), (((d, a)), (i - 1, j))):
                if not material(ni, nj):
                    faces += [(v(*p, z0), v(*q, z0), v(*q, z1)), (v(*p, z0), v(*q, z1), v(*p, z1))]
    vertices = np.array(sorted(vid, key=vid.get), dtype=float)
    mesh = trimesh.Trimesh(vertices=vertices, faces=np.array(faces), process=True)
    assert mesh.is_watertight, 'test body must be watertight'
    return mesh


CASES = {
    'A_square_with_hole': [(0, 0, 10, 10), (3, 3, 7, 7)],
    'B_cavity_with_island': [(0, 0, 20, 20), (5, 5, 15, 15), (8, 8, 12, 12)],
    'C_two_separate_squares': [(0, 0, 10, 10), (15, 0, 25, 10)],
}


def analytic_depth(rects, points):
    """Number of rectangles strictly containing each point (0 outside, odd = material)."""
    p = np.asarray(points, dtype=float).reshape(-1, 2)
    return sum(((r[0] < p[:, 0]) & (p[:, 0] < r[2]) & (r[1] < p[:, 1]) & (p[:, 1] < r[3]))
               .astype(int) for r in rects)


# ---------------------------------------------------------------------------
# Independent auditor
# ---------------------------------------------------------------------------

def _rings_of(segments, layer):
    rings = []
    for s in segments:
        if s.kind == 'external_perimeter' and s.layer_id == layer and s.points:
            rings.append(_merge_collinear(np.array([(p.x, p.y) for p in s.points], dtype=float)))
    return rings


def _even_odd_depth(rings, points):
    """Number of rings containing each point (ray casting, half-open), vectorised."""
    p = np.asarray(points, dtype=float).reshape(-1, 2)
    depth = np.zeros(len(p), dtype=int)
    for ring in rings:
        if np.array_equal(ring[0], ring[-1]):
            a, b = ring[:-1], ring[1:]
        else:
            a, b = ring, np.roll(ring, -1, axis=0)
        ay, by = a[None, :, 1], b[None, :, 1]
        py, px = p[:, None, 1], p[:, None, 0]
        crosses = (ay > py) != (by > py)
        with np.errstate(divide='ignore', invalid='ignore'):
            xt = a[None, :, 0] + (py - ay) * (b[None, :, 0] - a[None, :, 0]) / (by - ay)
        depth += (np.count_nonzero(crosses & (px < xt), axis=1) % 2).astype(int)
    return depth


def _merge_collinear(ring):
    """Drop densification vertices that lie exactly between their neighbours."""
    closed = np.array_equal(ring[0], ring[-1])
    pts = ring[:-1] if closed else ring
    if len(pts) < 4:
        return ring
    prev, nxt = np.roll(pts, 1, axis=0), np.roll(pts, -1, axis=0)
    cross = (pts[:, 0] - prev[:, 0]) * (nxt[:, 1] - prev[:, 1]) - \
        (pts[:, 1] - prev[:, 1]) * (nxt[:, 0] - prev[:, 0])
    scale = np.hypot(*(nxt - prev).T) ** 2
    keep = np.abs(cross) > 1e-12 * np.maximum(scale, 1e-300)
    if keep.sum() < 3:
        return ring
    pts = pts[keep]
    return np.vstack([pts, pts[:1]])


def _edges(rings):
    out = []
    for ring in rings:
        if np.array_equal(ring[0], ring[-1]):
            out.append(np.stack([ring[:-1], ring[1:]], axis=1))
        else:
            out.append(np.stack([ring, np.roll(ring, -1, axis=0)], axis=1))
    return np.concatenate(out) if out else np.zeros((0, 2, 2))


def _split_params(p, q, edges):
    """Parameters t∈(0,1) where segment p→q meets any boundary edge."""
    d = q - p
    a, b = edges[:, 0], edges[:, 1]
    e = b - a
    den = d[0] * e[:, 1] - d[1] * e[:, 0]
    ap = a - p
    with np.errstate(divide='ignore', invalid='ignore'):
        t = (ap[:, 0] * e[:, 1] - ap[:, 1] * e[:, 0]) / den
        s = (ap[:, 0] * d[1] - ap[:, 1] * d[0]) / den
    ok = (den != 0) & (t > 0) & (t < 1) & (s >= 0) & (s <= 1)
    # collinear overlaps: add the projections of edge endpoints
    col = (den == 0) & (np.abs(ap[:, 0] * d[1] - ap[:, 1] * d[0]) <= 1e-12 * max(1.0, np.dot(d, d)))
    extra = []
    if np.any(col):
        dd = float(np.dot(d, d))
        for pt in np.concatenate([a[col], b[col]]):
            tt = float(np.dot(pt - p, d)) / dd
            if 0 < tt < 1:
                extra.append(tt)
    return np.concatenate([[0.0], np.sort(np.concatenate([t[ok], extra])), [1.0]])


def _pt_seg(pt, a, b):
    """Elementwise distance of points ``pt`` to segments a→b (all shape (N, 2))."""
    ab = b - a
    ll = np.einsum('ij,ij->i', ab, ab)
    with np.errstate(divide='ignore', invalid='ignore'):
        t = np.einsum('ij,ij->i', pt - a, ab) / ll
    t = np.where(ll > 0, np.clip(t, 0.0, 1.0), 0.0)
    return np.hypot(*(a + t[:, None] * ab - pt).T)


def _segment_distance(p, q, edges, crossings):
    """Exact distance of segment p→q to the boundary edges (0 if it meets one)."""
    if crossings:
        return 0.0
    a, b = edges[:, 0], edges[:, 1]
    n = len(edges)
    P, Q = np.broadcast_to(p, (n, 2)), np.broadcast_to(q, (n, 2))
    return float(min(_pt_seg(P, a, b).min(), _pt_seg(Q, a, b).min(),
                     _pt_seg(a, P, Q).min(), _pt_seg(b, P, Q).min()))


def _near_boundary(points, edges):
    """Whether each point lies within BOUNDARY_EPS of an edge (vectorised)."""
    a, b = edges[None, :, 0], edges[None, :, 1]
    pt = points[:, None, :]
    ab = b - a
    ll = np.sum(ab * ab, axis=2)
    with np.errstate(divide='ignore', invalid='ignore'):
        t = np.sum((pt - a) * ab, axis=2) / ll
    t = np.where(ll > 0, np.clip(t, 0.0, 1.0), 0.0)
    d = np.hypot(*np.moveaxis(a + t[..., None] * ab - pt, 2, 0))
    return d.min(axis=1) <= BOUNDARY_EPS


def _straight_pieces(points, es):
    """Collapse a densified straight polyline to its end points (exact check)."""
    p0, p1 = points[0], points[-1]
    d = p1 - p0
    length = float(np.hypot(*d))
    if length > 0 and len(points) > 2:
        dev = np.abs((points[:, 0] - p0[0]) * d[1] - (points[:, 1] - p0[1]) * d[0]) / length
        along = (points - p0) @ d
        if dev.max() <= 1e-9 * max(1.0, length) and np.all(np.diff(along) >= 0):
            return [((p0, p1), (es[0], es[-1]))]
    return [((a, b), (e0, e1)) for a, b, e0, e1 in
            zip(points[:-1], points[1:], es[:-1], es[1:])]


def audit(segments, *, line_width=LINE_WIDTH, thickness_of=None, rects=None):
    """Per-layer infill audit against the layer's own perimeter rings (or analytic Ω)."""
    layers = sorted({s.layer_id for s in segments if s.layer_id is not None})
    rows = []
    for layer in layers:
        rings = _rings_of(segments, layer)
        edges = _edges(rings) if rings else np.zeros((0, 2, 2))
        total = outside = cavity = outside_model = e_total = e_out = 0.0
        on_boundary = 0.0
        min_dist = math.inf
        coverage = defaultdict(list)
        n_pieces = 0
        for s in segments:
            if s.kind != 'infill' or s.layer_id != layer or not s.extruding or len(s.points) < 2:
                continue
            n_pieces += 1
            pts = np.array([(p.x, p.y) for p in s.points], dtype=float)
            es = np.array([p.e for p in s.points], dtype=float)
            for (p, q), (e0, e1) in _straight_pieces(pts, es):
                length = float(np.hypot(*(q - p)))
                if length == 0.0:
                    continue
                total += length
                e_total += e1 - e0
                ts = _split_params(p, q, edges) if len(edges) else np.array([0.0, 1.0])
                mids = np.array([p + (q - p) * (t0 + t1) / 2 for t0, t1 in zip(ts[:-1], ts[1:])])
                lens = np.diff(ts) * length
                depth = (analytic_depth(rects, mids) if rects is not None
                         else _even_odd_depth(rings, mids))
                bad = depth % 2 == 0
                if len(edges):
                    near = _near_boundary(mids, edges)
                    on_boundary += float(lens[near & ~bad].sum())
                outside += float(lens[bad].sum())
                cavity += float(lens[bad & (depth > 0)].sum())
                outside_model += float(lens[bad & (depth == 0)].sum())
                e_out += (e1 - e0) * float(lens[bad].sum()) / length
                if len(edges):
                    min_dist = min(min_dist, _segment_distance(p, q, edges, len(ts) > 2))
                direction = (q - p) / length
                if direction[0] < 0 or (direction[0] == 0 and direction[1] < 0):
                    direction = -direction
                offset = round(float(direction[0] * p[1] - direction[1] * p[0]), 7)
                key = (round(float(direction[0]), 7), round(float(direction[1]), 7), offset)
                s0, s1 = sorted((float(np.dot(p, direction)), float(np.dot(q, direction))))
                coverage[key].append((s0, s1))
        union = 0.0
        for spans in coverage.values():
            spans.sort()
            cur0, cur1 = spans[0]
            for a0, a1 in spans[1:]:
                if a0 > cur1:
                    union += cur1 - cur0
                    cur0, cur1 = a0, a1
                else:
                    cur1 = max(cur1, a1)
            union += cur1 - cur0
        h = thickness_of(layer) if thickness_of else None
        rows.append({
            'layer': layer, 'infill_pieces': n_pieces, 'infill_length_mm': total,
            'outside_length_mm': outside, 'cavity_length_mm': cavity,
            'outside_model_length_mm': outside_model,
            'on_boundary_length_mm': on_boundary,
            'duplicate_length_mm': total - union,
            'min_centreline_distance_to_boundary_mm': None if min_dist == math.inf else min_dist,
            'infill_delta_e_mm': e_total, 'delta_e_outside_mm': e_out,
            'thickness_mm': h,
            'cavity_volume_mm3': None if h is None else cavity * line_width * h,
            'outside_volume_mm3': None if h is None else outside * line_width * h})
    return rows


def totals(rows):
    keys = ('infill_pieces', 'infill_length_mm', 'outside_length_mm', 'cavity_length_mm',
            'outside_model_length_mm', 'on_boundary_length_mm', 'duplicate_length_mm', 'infill_delta_e_mm',
            'delta_e_outside_mm', 'cavity_volume_mm3', 'outside_volume_mm3')
    out = {k: sum(r[k] or 0 for r in rows) for k in keys}
    dists = [r['min_centreline_distance_to_boundary_mm'] for r in rows
             if r['min_centreline_distance_to_boundary_mm'] is not None]
    out['min_centreline_distance_to_boundary_mm'] = min(dists) if dists else None
    return out


def thickness_fn(height, layer_height):
    layers = list(slicer._planar_layers(0.0, height, layer_height))
    return lambda k: layers[k][1]


# ---------------------------------------------------------------------------
# GATE-0
# ---------------------------------------------------------------------------

def gate0(label):
    out = {'label': label, 'cases': {}}
    for name, rects in CASES.items():
        mesh = rectilinear_prism(rects)
        case = {}
        for angle_name, angle in (('0deg', 0.0), ('30deg', math.radians(30.0))):
            segs = slicer.generate_planar_segments(
                mesh, layer_height=1.0, infill=50.0, line_width=LINE_WIDTH,
                infill_angle=angle, include_travel=True)
            rows = audit(segs, thickness_of=thickness_fn(2.0, 1.0), rects=rects)
            travel = [s for s in segs if s.kind == 'travel']
            case[f'planar_{angle_name}'] = {
                'layers': rows, 'totals': totals(rows),
                'travel_segments': len(travel),
                'travel_extruding': sum(bool(s.extruding) for s in travel)}
            raster = calibration.generate_mesh_raster_segments(
                mesh, layer_height=1.0, infill=50.0, infill_angle=angle, line_width=LINE_WIDTH,
                path_step_mm=0.25)
            rrows = audit(raster, thickness_of=thickness_fn(2.0, 1.0), rects=rects)
            case[f'raster_{angle_name}'] = {'layers': rrows, 'totals': totals(rrows)}
        out['cases'][name] = case
        for k, v in case.items():
            t = v['totals']
            print(f"{name:24s} {k:14s} L={t['infill_length_mm']:9.3f} out={t['outside_length_mm']:8.3f} "
                  f"cav={t['cavity_length_mm']:8.3f} bnd={t['on_boundary_length_mm']:7.3f} dup={t['duplicate_length_mm']:8.3f} "
                  f"Vcav={t['cavity_volume_mm3']:7.3f} dE={t['infill_delta_e_mm']:7.3f} "
                  f"dEout={t['delta_e_outside_mm']:7.4f} dmin={t['min_centreline_distance_to_boundary_mm']}")
    # Slanted boundary: margin along the scan line vs. perpendicular distance.
    tri = trimesh.creation.cylinder(radius=5.0, height=2.0, sections=6)
    tri.apply_translation((0, 0, 1.0))
    segs = slicer.generate_planar_segments(tri, layer_height=1.0, infill=50.0,
                                           line_width=LINE_WIDTH)
    rows = audit(segs, thickness_of=thickness_fn(2.0, 1.0))
    out['hexagon_margin'] = {'layers': rows, 'totals': totals(rows)}
    print('hexagon prism min centreline distance:',
          totals(rows)['min_centreline_distance_to_boundary_mm'], 'required', LINE_WIDTH)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f'gate0_{label}.json'
    path.write_text(json.dumps(out, indent=2) + '\n', encoding='utf-8')
    print('written', path.relative_to(ROOT))
    return out


# ---------------------------------------------------------------------------
# Pre-TASK-MATH-05 implementations (verbatim) for old/new comparisons
# ---------------------------------------------------------------------------

def legacy_infill_lines(contours, bounds, spacing, tolerance, angle=0.0,
                        boundary_clearance=0.0, return_island_ids=False, **_):
    if not contours:
        return []
    center = (bounds[0, :2] + bounds[1, :2]) / 2.0
    cosine, sine = math.cos(angle), math.sin(angle)
    rotation = np.array([[cosine, -sine], [sine, cosine]])
    rotated = [(contour - center) @ rotation.T + center for contour in contours]
    contour_points = np.concatenate(rotated)
    low, high = contour_points.min(axis=0), contour_points.max(axis=0)
    low[1] += boundary_clearance
    high[1] -= boundary_clearance
    if high[1] <= low[1]:
        return []
    lines = []
    for y in np.arange(low[1], high[1] + tolerance, spacing):
        for island_id, contour in enumerate(rotated):
            intersections = []
            for first, second in zip(contour, contour[1:]):
                if (first[1] > y) != (second[1] > y):
                    ratio = (y - first[1]) / (second[1] - first[1])
                    intersections.append(float(first[0] + ratio * (second[0] - first[0])))
            intersections.sort()
            for first, second in zip(intersections[::2], intersections[1::2]):
                first += boundary_clearance
                second -= boundary_clearance
                if second - first > tolerance:
                    line = np.array([[first, y], [second, y]])
                    line = (line - center) @ rotation + center
                    lines.append((line, island_id) if return_island_ids
                                 else line)
    return lines


def legacy_raster_spans(rings, spacing, clearance, rotation, tolerance):
    _step_count, _serpentine_row = calibration._step_count, calibration._serpentine_row
    center = rings[0][0]
    local = [(ring - center) @ rotation for ring in rings]
    points = np.concatenate(local)
    low, high = points[:, 1].min() + clearance, points[:, 1].max() - clearance
    if high - low <= tolerance:
        return []
    starts = np.concatenate([ring[:-1] for ring in local])
    ends = np.concatenate([ring[1:] for ring in local])
    rows = _step_count(high - low, spacing)
    start_y = (low + high) / 2.0
    if rows == 1:
        spacing = 0.0
    start_y -= (rows - 1) * spacing / 2.0
    spans = []
    for index in range(rows):
        y = start_y + index * spacing
        crossings = np.sort(calibration._crossings(starts, ends, y))
        line = []
        for first, second in zip(crossings[::2], crossings[1::2]):
            first, second = first + clearance, second - clearance
            if second - first > tolerance:
                line.append(np.array([[first, y], [second, y]]))
        for span in _serpentine_row(index, line):
            spans.append(_serpentine_row(index, span) @ rotation.T + center)
    return spans


class legacy_code:
    """Context manager: run the generators with the previous infill code."""

    def __enter__(self):
        self._saved = slicer._infill_lines, calibration._raster_spans
        slicer._infill_lines, calibration._raster_spans = legacy_infill_lines, legacy_raster_spans
        return self

    def __exit__(self, *exc):
        slicer._infill_lines, calibration._raster_spans = self._saved
        return False


def _infill_signature(segments):
    out = []
    for seg in segments:
        if seg.kind == 'infill':
            a, b = seg.points[0], seg.points[-1]
            out.append((seg.layer_id, seg.island_id, a.x, a.y, b.x, b.y, b.e - a.e))
    return out


def _compare(old, new):
    so, sn = _infill_signature(old), _infill_signature(new)
    same_count = len(so) == len(sn)
    diff = None
    if same_count and so:
        diff = max(max(abs(x - y) for x, y in zip(o[2:6], n[2:6])) for o, n in zip(so, sn))
    return {'old_pieces': len(so), 'new_pieces': len(sn),
            'same_order_layer_island': same_count and all(o[:2] == n[:2] for o, n in zip(so, sn)),
            'max_endpoint_difference_mm': diff,
            'old_infill_delta_e': sum(o[6] for o in so), 'new_infill_delta_e': sum(n[6] for n in sn),
            'identical': so == sn}


def _extrusion_contract(segments):
    """ΔE only on extruding segments; travel E = 0; no E jump between segments."""
    jumps, travel_bad, prev = 0, 0, None
    for seg in segments:
        if seg.kind == 'travel':
            travel_bad += bool(seg.extruding) or any(p.e != 0.0 for p in seg.points)
            continue
        if prev is not None and seg.points and seg.points[0].e != prev.points[-1].e:
            jumps += 1
        prev = seg
    return {'e_jumps_between_extruding_segments': jumps, 'bad_travel_segments': travel_bad,
            'travel_segments': sum(s.kind == 'travel' for s in segments)}


def _models(tmp):
    a = rectilinear_prism(CASES['A_square_with_hole'])
    a_path = Path(tmp) / 'generated_holed_prism.stl'
    a.export(a_path)
    nested = [(0, 0, 30, 30), (3, 3, 27, 27), (6, 6, 24, 24), (9, 9, 21, 21), (12, 12, 18, 18)]
    n = rectilinear_prism(nested)
    n_path = Path(tmp) / 'generated_nested_islands.stl'
    n.export(n_path)
    return [
        ('automatic_follow_cube.stl', ROOT / 'tests' / 'fixtures' / 'automatic_follow_cube.stl', 0.5, None),
        ('proba_20x20x5.stl', ROOT / 'tests' / 'fixtures' / 'proba_20x20x5.stl', 0.5, None),
        ('demo_torus.stl', ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models' / 'demo_torus.stl', 0.5, None),
        ('modellsphere.stl', ROOT / 'modellsphere.stl', 2.0, None),
        ('generated_holed_prism.stl (A)', a_path, 1.0, CASES['A_square_with_hole']),
        ('generated_nested_islands.stl (depth 0-4)', n_path, 1.0, nested),
    ]


def _pieces_by_line(segments):
    """Infill pieces keyed by (layer, rounded line offset) for old/new matching."""
    out = defaultdict(list)
    for seg in segments:
        if seg.kind == 'infill':
            a, b = seg.points[0], seg.points[-1]
            out[seg.layer_id].append((a.x, a.y, b.x, b.y, seg.island_id, b.e - a.e))
    return out


def default_angle_compare():
    """Hole-free models with the default 0°/90° infill: how far did the geometry move?"""
    rows = {}
    for name, path, lh in (
            ('automatic_follow_cube.stl', ROOT / 'tests' / 'fixtures' / 'automatic_follow_cube.stl', 0.25),
            ('proba_20x20x5.stl', ROOT / 'tests' / 'fixtures' / 'proba_20x20x5.stl', 0.25),
            ('modellsphere.stl', ROOT / 'modellsphere.stl', 2.0)):
        mesh = load_stl(path)
        with legacy_code():
            old = slicer.generate_planar_segments(mesh, layer_height=lh)
        new = slicer.generate_planar_segments(mesh, layer_height=lh)
        po, pn = _pieces_by_line(old), _pieces_by_line(new)
        same_layers = sorted(set(po) & set(pn))
        matched, max_shift, order_same = 0, 0.0, True
        for layer in same_layers:
            if len(po[layer]) == len(pn[layer]):
                for o, n in zip(po[layer], pn[layer]):
                    matched += 1
                    max_shift = max(max_shift, max(abs(x - y) for x, y in zip(o[:4], n[:4])))
                    order_same &= o[4] == n[4]
        eo = sum(x[5] for v in po.values() for x in v)
        en = sum(x[5] for v in pn.values() for x in v)
        rows[name] = {'old_pieces': sum(map(len, po.values())), 'new_pieces': sum(map(len, pn.values())),
                      'matched_pieces': matched, 'max_endpoint_shift_mm': max_shift,
                      'island_order_identical': order_same,
                      'old_infill_delta_e_mm': eo, 'new_infill_delta_e_mm': en,
                      'relative_delta_e_change': (en - eo) / eo if eo else None,
                      'perimeters_identical': [
                          [(p.x, p.y, p.e) for p in sg.points] for sg in old if sg.kind != 'infill'
                      ][:0] == [] and all(
                          a.kind == b.kind and [(p.x, p.y) for p in a.points] == [(p.x, p.y) for p in b.points]
                          for a, b in zip([sg for sg in old if sg.kind == 'external_perimeter'],
                                          [sg for sg in new if sg.kind == 'external_perimeter']))}
        print('default angle', name, rows[name])
    return rows


def stl_audit():
    out = {'models': {}}
    with tempfile.TemporaryDirectory(prefix='task-math-05-') as tmp:
        for name, path, layer_height, rects in _models(tmp):
            mesh = load_stl(path)
            height = float(mesh.bounds[1][2] - mesh.bounds[0][2])
            th = thickness_fn(height, layer_height)
            rec = {'faces': int(len(mesh.faces)), 'layer_height_mm': layer_height}
            for gen in ('planar', 'raster'):
                def run():
                    if gen == 'planar':
                        return slicer.generate_planar_segments(
                            mesh, layer_height=layer_height, infill=30.0,
                            line_width=LINE_WIDTH, include_travel=True,
                            infill_angle=math.radians(20.0))
                    return calibration.generate_mesh_raster_segments(
                        mesh, layer_height=layer_height, infill=30.0, line_width=LINE_WIDTH,
                        infill_angle=math.radians(20.0), path_step_mm=0.5,
                        max_preview_points=None)
                with legacy_code():
                    old = run()
                new = run()
                rect_arg = rects
                if rects is not None and gen == 'planar':
                    rect_arg = None      # layer 1 is shifted by the alignment: use its rings
                old_t = totals(audit(old, thickness_of=th, rects=rect_arg))
                new_t = totals(audit(new, thickness_of=th, rects=rect_arg))
                rec[gen] = {'old': old_t, 'new': new_t, 'comparison': _compare(old, new),
                            'new_extrusion_contract': _extrusion_contract(new)}
                c = rec[gen]['comparison']
                print(f"{name:42s} {gen:6s} old L={old_t['infill_length_mm']:9.2f} out={old_t['outside_length_mm']:8.3f} "
                      f"bnd={old_t['on_boundary_length_mm']:6.3f} dup={old_t['duplicate_length_mm']:7.3f} "
                      f"dmin={old_t['min_centreline_distance_to_boundary_mm']:.4f} | new L={new_t['infill_length_mm']:9.2f} "
                      f"out={new_t['outside_length_mm']:.3g} bnd={new_t['on_boundary_length_mm']:.3g} "
                      f"dup={new_t['duplicate_length_mm']:.3g} dmin={new_t['min_centreline_distance_to_boundary_mm']:.6f} "
                      f"| pieces {c['old_pieces']}->{c['new_pieces']} identical={c['identical']} "
                      f"dmax={c['max_endpoint_difference_mm']} contract={rec[gen]['new_extrusion_contract']}")
            out['models'][name] = rec
    out['default_angle_hole_free'] = default_angle_compare()
    snakes = load_stl(ROOT / 'definy test snakes.stl')
    res = {}
    for label, ctx in (('old', legacy_code), ('new', None)):
        try:
            if ctx:
                with ctx():
                    slicer.generate_planar_segments(snakes, layer_height=0.5, infill=30.0)
            else:
                slicer.generate_planar_segments(snakes, layer_height=0.5, infill=30.0)
            res[label] = 'NO_ERROR'
        except slicer.ContourTopologyError as exc:
            res[label] = f"ContourTopologyError: {exc.diagnostics[0]['code']} layer {exc.diagnostics[0]['layer']}"
    out['snakes'] = res
    print('snakes:', res)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'stl_audit.json').write_text(json.dumps(out, indent=2, default=str) + '\n', encoding='utf-8')
    print('written', (OUT / 'stl_audit.json').relative_to(ROOT))
    return out


def bench():
    """Infill and total slicing time, operations, pieces, length, volume and memory."""
    rows = []
    with tempfile.TemporaryDirectory(prefix='task-math-05-bench-') as tmp:
        ico = trimesh.creation.icosphere(subdivisions=5, radius=30.0)
        ico.apply_translation((0, 0, 30.0))
        ico_path = Path(tmp) / 'icosphere_s5.stl'
        ico.export(ico_path)
        nested = rectilinear_prism([(0, 0, 30, 30), (3, 3, 27, 27), (6, 6, 24, 24),
                                    (9, 9, 21, 21), (12, 12, 18, 18)], height=5.0)
        nested_path = Path(tmp) / 'nested.stl'
        nested.export(nested_path)
        models = [
            ('automatic_follow_cube.stl', ROOT / 'tests' / 'fixtures' / 'automatic_follow_cube.stl', 0.25),
            ('generated nested depth 0-4', nested_path, 0.25),
            ('demo_torus.stl', ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models' / 'demo_torus.stl', 0.5),
            ('modellsphere.stl', ROOT / 'modellsphere.stl', 1.0),
            ('icosphere s5 (generated, 20480 faces)', ico_path, 1.0)]
        for name, path, lh in models:
            mesh = load_stl(path)
            height = float(mesh.bounds[1][2] - mesh.bounds[0][2])
            th = thickness_fn(height, lh)
            row = {'model': name, 'faces': int(len(mesh.faces)), 'layer_height_mm': lh,
                   'layers': len(list(slicer._planar_layers(0.0, height, lh)))}
            for label in ('old', 'new'):
                timer = {'infill_s': 0.0, 'calls': 0, 'record': True}
                agg = defaultdict(int)
                original = legacy_infill_lines if label == 'old' else slicer._infill_lines

                def timed(*args, _orig=original, _label=label, **kwargs):
                    t0 = time.perf_counter()
                    if _label == 'new':
                        st = {}
                        out = _orig(*args, stats=st, **kwargs)
                        if timer['record']:
                            for k, v in st.items():
                                agg[k] = max(agg[k], v) if k == 'max_depth' else agg[k] + v
                    else:
                        out = _orig(*args, **kwargs)
                    if timer['record']:
                        timer['infill_s'] += time.perf_counter() - t0
                        timer['calls'] += 1
                    return out

                saved = slicer._infill_lines
                slicer._infill_lines = timed
                try:
                    t0 = time.perf_counter()
                    segs = slicer.generate_planar_segments(mesh, layer_height=lh, infill=20.0,
                                                           line_width=LINE_WIDTH)
                    total_s = time.perf_counter() - t0
                    timer['record'] = False
                    tracemalloc.start()
                    slicer.generate_planar_segments(mesh, layer_height=lh, infill=20.0,
                                                    line_width=LINE_WIDTH)
                    _, peak = tracemalloc.get_traced_memory()
                    tracemalloc.stop()
                finally:
                    slicer._infill_lines = saved
                infill = [sg for sg in segs if sg.kind == 'infill']
                length = sum(float(np.sum(np.hypot(*np.diff(np.array([(q.x, q.y) for q in sg.points]), axis=0).T)))
                             for sg in infill)
                volume = sum(float(np.sum(np.hypot(*np.diff(np.array([(q.x, q.y) for q in sg.points]), axis=0).T)))
                             * LINE_WIDTH * th(sg.layer_id) for sg in infill)
                row[label] = {'infill_s': timer['infill_s'], 'total_slicing_s': total_s,
                              'infill_calls': timer['calls'], 'pieces': len(infill),
                              'infill_length_mm': length, 'infill_volume_mm3': volume,
                              'peak_traced_bytes': peak, 'operations': dict(agg)}
            o, n = row['old'], row['new']
            print(f"{name:40s} F={row['faces']:6d} layers={row['layers']:4d} | infill {o['infill_s']:.3f}s -> {n['infill_s']:.3f}s "
                  f"| total {o['total_slicing_s']:.2f}s -> {n['total_slicing_s']:.2f}s | pieces {o['pieces']} -> {n['pieces']} "
                  f"| L {o['infill_length_mm']:.1f} -> {n['infill_length_mm']:.1f} | V {o['infill_volume_mm3']:.1f} -> {n['infill_volume_mm3']:.1f} "
                  f"| peak {o['peak_traced_bytes']/1e6:.1f} -> {n['peak_traced_bytes']/1e6:.1f} MB | ops {n['operations']}")
            rows.append(row)
    out = {'python': platform.python_version(), 'numpy': np.__version__,
           'platform': platform.platform(), 'rows': rows}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'bench.json').write_text(json.dumps(out, indent=2) + '\n', encoding='utf-8')
    print('written', (OUT / 'bench.json').relative_to(ROOT))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    g = sub.add_parser('gate0')
    g.add_argument('--label', required=True)
    sub.add_parser('stl')
    sub.add_parser('bench')
    args = parser.parse_args()
    if args.cmd == 'gate0':
        gate0(args.label)
    elif args.cmd == 'stl':
        stl_audit()
    else:
        bench()


if __name__ == '__main__':
    main()
