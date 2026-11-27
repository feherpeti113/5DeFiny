#!/usr/bin/env python3
"""TASK-02.7.1 – CoreXY beam ↔ tilting build plate collision range (config-v1.2).

Read-only study: nothing in the kinematics, the machine limits, the legacy
profile or the learning database is changed. Every result is bound to the
machine / world / registry fingerprints of the profile it was computed with.

Parts:
  A  the generated-state CSV (headless ``--generate``): every COLLISION row is
     re-checked with the full ``registry.check``; the beam–plate rows are
     extracted (position, Z1–Z3, tilt, tilt direction, plate height, distance).
  B  targeted grid search: azimuth × plate-centre height × tilt × beam position,
     state per point (VALID / COLLISION / OUT_OF_LIMITS / UNKNOWN) for the
     beam–plate pair, boundary tilt per cell, worst case refined by bisection.
  C  global minimum by a local refinement around the worst grid cell.
  D  sensitivity to the unverified beam bottom plane (in-memory profile
     copies; the configuration file is not written).
  S  self-checks (PASS/FAIL): fast box distance = library triangle distance,
     fast classification = ``registry.check``, boundary bracketing.

Conventions: world +Z down (config frame). ``azimuth`` = ``bed.orientation()``
rotation = direction (0° = +X, 90° = +Y) the plate descends towards; the
rising side is azimuth + 180°. ``plate_z`` = world Z of the plate-top centre
(smaller = higher). Head X is fixed at 210 mm: the beam spans the whole X
travel, so its position depends on head Y only (beam Y = head Y + 10).
"""
import argparse
import copy
import csv
import hashlib
import itertools
import json
import math
import sys
import tempfile
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
# The active source must win over the root ``core`` package, but only for this
# import: leaving it at the front of sys.path would shadow other same-named
# modules (e.g. export_source) for everything imported later in the process.
_SAVED_PATH = list(sys.path)
sys.path.insert(0, str(SOURCE))
try:
    import core                                          # noqa: E402
    from core.machine import machine_config as mc        # noqa: E402
    from core.machine import machine_geometry as mg      # noqa: E402
    from core.machine import machine_profiles as mp      # noqa: E402
    from core.machine import path_point_evaluator as ppe  # noqa: E402
finally:
    sys.path[:] = _SAVED_PATH
if SOURCE not in Path(core.__file__).resolve().parents:
    raise ImportError(f'A core csomag nem az aktív forrásból jött: {core.__file__}')

STUDY = 'TASK-02.7.1'
STATES = ('VALID', 'COLLISION', 'OUT_OF_LIMITS', 'UNKNOWN')
BEAM, PLATE = 'corexy_beam', 'build_plate'
HEAD_X = 210.0
QUALIFICATION = 'NOT_QUALIFIED'      # never SAFE: structure geometry is unverified

FULL_GRID = {
    'azimuth_deg': [float(a) for a in range(0, 360, 10)],
    'plate_z_world_mm': [-13.0] + [float(z) for z in range(-10, 151, 5)],
    'tilt_deg': [round(0.5 * i, 2) for i in range(61)],            # 0 … 30
    'head_y_mm': [float(y) for y in range(0, 421, 10)],
}
SENSITIVITY_BEAM_BOTTOM = (-40.0, -45.0, -50.0, -55.0, -60.0)
SENSITIVITY_GRID = {
    'azimuth_deg': [float(a) for a in range(0, 360, 15)],
    'plate_z_world_mm': FULL_GRID['plate_z_world_mm'],
    'tilt_deg': [float(t) for t in range(31)],
    'head_y_mm': [float(y) for y in range(0, 421, 20)],
}
BISECT_STEPS = 7                  # 0.5° bracket → < 0.004°


# ---------------------------------------------------------------------------
# Exact box ↔ box distance (validated against mg.triangle_distances)
# ---------------------------------------------------------------------------

def box_from_triangles(triangles):
    """(center, R (columns = unit axes), half extents) of a placed box mesh."""
    vertices = np.unique(np.round(np.asarray(triangles, float).reshape(-1, 3), 9), axis=0)
    if len(vertices) != 8:
        raise ValueError(f'nem téglatest: {len(vertices)} csúcs')
    origin = vertices[0]
    deltas = vertices[1:] - origin
    def present(v):
        return np.min(np.linalg.norm(deltas - v, axis=1)) <= 1e-6

    for a, b, c in itertools.combinations(deltas, 3):
        scale = max(np.dot(a, a), np.dot(b, b), np.dot(c, c))
        if max(abs(np.dot(a, b)), abs(np.dot(a, c)), abs(np.dot(b, c))) > 1e-6 * scale:
            continue
        if all(present(v) for v in (a + b, a + c, b + c, a + b + c)):
            edges = np.array([a, b, c])
            lengths = np.linalg.norm(edges, axis=1)
            return origin + edges.sum(axis=0) / 2.0, (edges / lengths[:, None]).T, lengths / 2.0
    raise ValueError('nem téglatest: nincs három merőleges él')


def _box_corners(box):
    center, axes, half = box
    signs = np.array(list(itertools.product((-1.0, 1.0), repeat=3)))
    return center + (signs * half) @ axes.T


def _box_edges(box):
    center, axes, half = box
    starts, ends = [], []
    for k in range(3):
        i, j = [n for n in range(3) if n != k]
        for si, sj in itertools.product((-1.0, 1.0), repeat=2):
            base = center + si * half[i] * axes[:, i] + sj * half[j] * axes[:, j]
            starts.append(base - half[k] * axes[:, k])
            ends.append(base + half[k] * axes[:, k])
    return np.array(starts), np.array(ends)


def _point_box_distance(points, box):
    center, axes, half = box
    local = (points - center) @ axes
    return np.linalg.norm(np.maximum(np.abs(local) - half, 0.0), axis=-1)


def _segment_distances(p1, q1, p2, q2):
    """Closest distance of segment pairs (vectorized, Ericson 5.1.9)."""
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a = np.einsum('...i,...i', d1, d1)
    e = np.einsum('...i,...i', d2, d2)
    f = np.einsum('...i,...i', d2, r)
    c = np.einsum('...i,...i', d1, r)
    b = np.einsum('...i,...i', d1, d2)
    denom = a * e - b * b
    s = np.where(denom > 1e-12, np.clip((b * f - c * e) / np.where(denom > 1e-12, denom, 1), 0, 1), 0.0)
    t = (b * s + f) / e
    s = np.where(t < 0, np.clip(-c / a, 0, 1), np.where(t > 1, np.clip((b - c) / a, 0, 1), s))
    t = np.clip(t, 0, 1)
    return np.linalg.norm(p1 + d1 * s[..., None] - (p2 + d2 * t[..., None]), axis=-1)


def _boxes_overlap(box_a, box_b, eps=1e-9):
    """Separating axis test for two oriented boxes (touching counts as overlap)."""
    ca, ra, ha = box_a
    cb, rb, hb = box_b
    axes = [ra[:, i] for i in range(3)] + [rb[:, i] for i in range(3)]
    axes += [np.cross(ra[:, i], rb[:, j]) for i in range(3) for j in range(3)]
    delta = cb - ca
    for axis in axes:
        norm = np.linalg.norm(axis)
        if norm < 1e-9:
            continue
        axis = axis / norm
        radius_a = np.sum(ha * np.abs(ra.T @ axis))
        radius_b = np.sum(hb * np.abs(rb.T @ axis))
        if abs(np.dot(delta, axis)) > radius_a + radius_b + eps:
            return False
    return True


def box_distance(box_a, box_b):
    """Exact Euclidean distance of two solid oriented boxes (0 when they meet)."""
    if _boxes_overlap(box_a, box_b):
        return 0.0
    ea, eb = _box_edges(box_a), _box_edges(box_b)
    edge = _segment_distances(ea[0][:, None], ea[1][:, None], eb[0][None], eb[1][None]).min()
    return float(min(_point_box_distance(_box_corners(box_a), box_b).min(),
                     _point_box_distance(_box_corners(box_b), box_a).min(), edge))


def box_distances_translated(centers, axes, half, plate):
    """Exact distances of many equally oriented boxes (centers (n,3)) to ``plate``.

    Same algorithm as :func:`box_distance`, vectorized over the translations.
    """
    centers = np.asarray(centers, dtype=float)
    pc, pr, ph = plate
    candidates = [axes[:, i] for i in range(3)] + [pr[:, i] for i in range(3)]
    candidates += [np.cross(axes[:, i], pr[:, j]) for i in range(3) for j in range(3)]
    sep = np.zeros(len(centers), dtype=bool)
    for axis in candidates:
        norm = np.linalg.norm(axis)
        if norm < 1e-9:
            continue
        axis = axis / norm
        reach = np.sum(half * np.abs(axes.T @ axis)) + np.sum(ph * np.abs(pr.T @ axis))
        sep |= np.abs((pc - centers) @ axis) > reach + 1e-9
    template = (np.zeros(3), axes, half)
    corners = _box_corners(template)                              # (8,3) at origin
    starts, ends = _box_edges(template)                           # (12,3)
    beam_corners = centers[:, None, :] + corners[None]            # (n,8,3)
    d1 = _point_box_distance(beam_corners, plate).min(axis=1)
    plate_corners = _box_corners(plate)                           # (8,3)
    local = (plate_corners[None] - centers[:, None, :]) @ axes    # (n,8,3)
    d2 = np.linalg.norm(np.maximum(np.abs(local) - half, 0.0), axis=-1).min(axis=1)
    ps, pe = _box_edges(plate)
    bs = centers[:, None, :] + starts[None]                       # (n,12,3)
    be = centers[:, None, :] + ends[None]
    d3 = _segment_distances(bs[:, :, None, :], be[:, :, None, :],
                            ps[None, None], pe[None, None]).reshape(len(centers), -1).min(axis=1)
    return np.where(sep, np.minimum(np.minimum(d1, d2), d3), 0.0)


# ---------------------------------------------------------------------------
# Profile context
# ---------------------------------------------------------------------------

def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_profile(config_path=None):
    if config_path is None:
        return mp.load_active_profile(mp.CONFIG_V1_2)
    return mp.validate_profile(mp.config_profile(Path(config_path)))


def identity(profile):
    machine = profile.fresh_machine()
    return {
        'machine_profile': profile.name,
        'machine_fingerprint': ppe.machine_config_fingerprint(machine),
        'world_fingerprint': ppe.world_fingerprint(profile.world),
        'registry_fingerprint': profile.registry.fingerprint(),
        'profile_config_id': mp.profile_identity(profile, machine)['profile_config_id'],
        'config_sha256': file_sha256(profile.config.path),
    }


class Context:
    """One profile + machine; pose evaluation for the beam–plate pair only."""

    def __init__(self, config_path=None):
        self.profile = load_profile(config_path)
        self.registry = self.profile.registry
        self.machine = self.profile.fresh_machine()
        beam = self.registry.get(BEAM)
        plate = self.registry.get(PLATE)
        self.required = max(float(beam.clearance_mm), float(plate.clearance_mm))
        self.tolerance = float(self.registry.clearance_tolerance_mm)
        self._beam_boxes = {}

    def model_z(self, plate_z_world):
        return float(self.profile.world_to_model(np.array([[0.0, 0.0, plate_z_world]]))[0, 2])

    def beam_box(self, head_y):
        key = float(head_y)
        if key not in self._beam_boxes:
            self.machine.set_head_xy(HEAD_X, key)
            valid, errors = self.machine.validate_state()
            placed, why = self.registry.place(self.machine, BEAM)
            if placed is None or not all('kereszthíd' not in e and 'munkatéren' not in e
                                         for e in errors):
                self._beam_boxes[key] = None
            else:
                box = box_from_triangles(placed.triangles)
                reference = next((b for b in self._beam_boxes.values() if b is not None), None)
                if reference is not None and not (
                        np.allclose(box[1], reference[1], atol=1e-12)
                        and np.allclose(box[2], reference[2], atol=1e-12)):
                    raise RuntimeError('A híd nem tisztán eltolással mozog.')
                self._beam_boxes[key] = box
        return self._beam_boxes[key]

    def set_pose(self, azimuth, plate_z, tilt):
        """(state, plate placement or reason). The bed is moved; head untouched."""
        try:
            self.machine.bed.set_pose(self.model_z(plate_z), tilt, azimuth)
        except ValueError as exc:
            return 'OUT_OF_LIMITS', str(exc)
        except Exception as exc:                                # noqa: BLE001
            return 'UNKNOWN', f'{type(exc).__name__}: {exc}'
        valid, errors = self.machine.bed.validate_mechanical_state()
        if not valid:
            return 'OUT_OF_LIMITS', '; '.join(errors)
        placed, why = self.registry.place(self.machine, PLATE)
        if placed is None:
            return 'UNKNOWN', why
        return 'PLACED', placed

    def classify(self, distance):
        if not math.isfinite(distance):
            return 'UNKNOWN'
        if distance <= mg._TOUCH_TOL_MM or distance < self.required - self.tolerance:
            return 'COLLISION'
        return 'VALID'

    def evaluate(self, azimuth, plate_z, tilt, head_ys):
        """States and distances for one plate pose and many beam positions."""
        state, placed = self.set_pose(azimuth, plate_z, tilt)
        if state != 'PLACED':
            return [state] * len(head_ys), [math.nan] * len(head_ys), placed
        plate = box_from_triangles(placed.triangles)
        boxes = [self.beam_box(y) for y in head_ys]
        known = [i for i, b in enumerate(boxes) if b is not None]
        distances = [math.nan] * len(head_ys)
        if known:
            _, axes, half = boxes[known[0]]    # the beam only translates (beam_box)
            values = box_distances_translated([boxes[i][0] for i in known], axes, half, plate)
            for i, d in zip(known, values):
                distances[i] = float(d)
        return [self.classify(d) for d in distances], distances, None

    def plate_geometry(self):
        """Plate-top centre (world), highest plate point (world), tilt, azimuth."""
        bed = self.machine.bed
        centre = self.profile.model_to_world(bed.reference_point_world[None])[0]
        world = self.profile.model_to_world(self.registry.world_vertices(self.machine, PLATE))
        highest = world[np.argmin(world[:, 2])]
        tilt, azimuth = bed.orientation()
        return centre, highest, tilt, azimuth


# ---------------------------------------------------------------------------
# Part A – the generated CSV
# ---------------------------------------------------------------------------

def generated_summary(csv_path):
    path = Path(csv_path).with_name('fiveaxis_mesh_generated_summary.json')
    return json.loads(path.read_text(encoding='utf-8'))


def analyse_generated(ctx, csv_path):
    summary = generated_summary(csv_path)
    used = summary.get('machine_profile') or {}
    ident = identity(ctx.profile)
    if used.get('machine_fingerprint') != ident['machine_fingerprint']:
        raise SystemExit(f'A CSV más gépre készült ({used.get("machine_fingerprint")}); '
                         f'aktív: {ident["machine_fingerprint"]}. Futtasd újra a generálást.')
    counts = {s: 0 for s in STATES}
    rows, pair_counts, recheck_mismatch, world_kinds = [], {}, 0, {}
    machine, registry = ctx.machine, ctx.registry
    with Path(csv_path).open(encoding='utf-8') as handle:
        for row in csv.DictReader(handle):
            status = row['status'] if row['status'] in STATES else 'UNKNOWN'
            counts[status] += 1
            if status != 'COLLISION':
                continue
            machine.set_head_xy(float(row['x_mm']), float(row['y_mm']))
            machine.bed.set_actuators([float(row['z1_mm']), float(row['z2_mm']),
                                       float(row['z3_mm'])])
            report = ctx.profile.world.check_pose(machine)   # the headless verdict
            if not report.collided:
                recheck_mismatch += 1
            for contact in report.contacts:
                if not contact.allowed:
                    world_kinds[contact.kind] = world_kinds.get(contact.kind, 0) + 1
            result = registry.check(machine)                 # part-pair breakdown
            for contact in result.contacts:
                key = (*sorted((contact.component_a, contact.component_b)), contact.kind)
                pair_counts[key] = pair_counts.get(key, 0) + 1
            beam = [c for c in result.contacts if BEAM in (c.component_a, c.component_b)]
            if not beam:
                continue
            centre, highest, tilt, azimuth = ctx.plate_geometry()
            plate_placed, _ = registry.place(machine, PLATE)
            beam_placed, _ = registry.place(machine, BEAM)
            distance = box_distance(box_from_triangles(beam_placed.triangles),
                                    box_from_triangles(plate_placed.triangles))
            others = sorted({f'{c.component_a}+{c.component_b}' for c in result.contacts
                             if BEAM not in (c.component_a, c.component_b)})
            rows.append({
                'index': int(row['index']), 'x_mm': float(row['x_mm']),
                'y_mm': float(row['y_mm']), 'beam_y_mm': machine.beam_position(),
                'z1_mm': float(row['z1_mm']), 'z2_mm': float(row['z2_mm']),
                'z3_mm': float(row['z3_mm']),
                'tilt_deg': tilt, 'azimuth_deg': azimuth,
                'rising_side_deg': (azimuth + 180.0) % 360.0,
                'plate_center_world_z_mm': centre[2],
                'plate_highest_world_xyz_mm': [float(v) for v in highest],
                'beam_plate_kind': beam[0].kind,
                'beam_plate_distance_mm': beam[0].distance_mm,
                'beam_plate_distance_box_mm': distance,
                'other_contacts': others,
            })
    rows.sort(key=lambda r: r['index'])
    return {'csv': str(csv_path), 'csv_sha256': file_sha256(csv_path),
            'generated_machine_fingerprint': used.get('machine_fingerprint'),
            'state_counts': counts, 'collision_rows_rechecked': counts['COLLISION'],
            'recheck_without_collision': recheck_mismatch,
            'world_contact_kinds': dict(sorted(world_kinds.items())),
            'pair_counts': [{'a': k[0], 'b': k[1], 'kind': k[2], 'rows': v}
                            for k, v in sorted(pair_counts.items())],
            'beam_rows': rows}


def describe_rows(rows):
    if not rows:
        return {'count': 0}
    tilt = np.array([r['tilt_deg'] for r in rows])
    out = {'count': len(rows), 'tilt_min_deg': float(tilt.min()), 'tilt_max_deg': float(tilt.max()),
           'tilt_median_deg': float(np.median(tilt))}
    for key, step in (('rising_side_deg', 45.0), ('plate_center_world_z_mm', 20.0),
                      ('beam_y_mm', 60.0), ('tilt_deg', 5.0)):
        values = np.array([r[key] for r in rows])
        if key == 'rising_side_deg':
            bins = ((values + step / 2) % 360 // step * step) % 360
        else:
            bins = np.floor(values / step) * step
        out[f'{key}_bins'] = {f'{b:g}': int(n) for b, n in
                              zip(*np.unique(bins, return_counts=True))}
    kinds = {}
    for r in rows:
        kinds[r['beam_plate_kind']] = kinds.get(r['beam_plate_kind'], 0) + 1
    out['kinds'] = kinds
    out['with_other_contacts'] = sum(bool(r['other_contacts']) for r in rows)
    return out


# ---------------------------------------------------------------------------
# Part B – grid search
# ---------------------------------------------------------------------------

_WORKER = {}


def _init(config_path):
    _WORKER['ctx'] = Context(config_path)


def _boundary(ctx, azimuth, plate_z, lo, hi, head_ys, predicate):
    """Bisection on tilt between lo (predicate False) and hi (True)."""
    for _ in range(BISECT_STEPS):
        mid = (lo + hi) / 2.0
        states, distances, _ = ctx.evaluate(azimuth, plate_z, mid, head_ys)
        if predicate(states, distances):
            hi = mid
        else:
            lo = mid
    return lo, hi


def _any_collision(states, distances):
    return any(s == 'COLLISION' for s in states)


def _any_contact(states, distances):
    return any(math.isfinite(d) and d <= mg._TOUCH_TOL_MM for d in distances)


def scan_azimuth(job):
    """Coarse scan + worst-case refinement for one azimuth (all heights)."""
    azimuth, grid, refine = job
    ctx = _WORKER['ctx']
    ys, tilts = grid['head_y_mm'], grid['tilt_deg']
    cells, worst, counts = [], [], {s: 0 for s in STATES}
    for plate_z in grid['plate_z_world_mm']:
        table = []                                   # [tilt][y] → state
        dist = []
        for tilt in tilts:
            states, distances, _ = ctx.evaluate(azimuth, plate_z, tilt, ys)
            table.append(states)
            dist.append(distances)
            for s in states:
                counts[s] += 1
        table = np.array(table)
        dist = np.array(dist, dtype=float)
        for j, y in enumerate(ys):
            column = table[:, j]
            hits = np.flatnonzero(column == 'COLLISION')
            reach = np.flatnonzero(column != 'OUT_OF_LIMITS')
            first = int(hits[0]) if len(hits) else None
            cells.append({
                'azimuth_deg': azimuth, 'plate_z_world_mm': plate_z, 'head_y_mm': y,
                'beam_y_mm': y + 10.0,
                'reachable_tilt_min_deg': tilts[reach[0]] if len(reach) else None,
                'reachable_tilt_max_deg': tilts[reach[-1]] if len(reach) else None,
                'first_collision_tilt_deg': tilts[first] if first is not None else None,
                'state_before_first_collision': (None if first is None else
                                                 'NONE' if first == 0 else column[first - 1]),
                'non_monotonic': bool(first is not None and
                                      np.any(column[first:] == 'VALID')),
                'unknown_points': int(np.sum(column == 'UNKNOWN')),
                'min_distance_mm': (float(np.nanmin(dist[:, j]))
                                    if np.isfinite(dist[:, j]).any() else None),
            })
        any_hit = np.flatnonzero((table == 'COLLISION').any(axis=1))
        record = {'azimuth_deg': azimuth, 'plate_z_world_mm': plate_z,
                  'collision_tilt_deg': None, 'contact_tilt_deg': None,
                  'worst_head_y_mm': None, 'lower_state': None, 'bracket_deg': None,
                  'distance_at_boundary_mm': None}
        if len(any_hit):
            k = int(any_hit[0])
            record['lower_state'] = 'NONE' if k == 0 else (
                'VALID' if (table[k - 1] == 'VALID').any() else
                'OUT_OF_LIMITS' if (table[k - 1] == 'OUT_OF_LIMITS').all() else 'UNKNOWN')
            if refine and k > 0:
                lo, hi = _boundary(ctx, azimuth, plate_z, tilts[k - 1], tilts[k], ys,
                                   _any_collision)
            else:
                lo, hi = (tilts[k - 1] if k else tilts[k]), tilts[k]
            states, distances, _ = ctx.evaluate(azimuth, plate_z, hi, ys)
            j = int(np.nanargmin(np.array(distances, dtype=float)))
            record.update(collision_tilt_deg=hi, bracket_deg=[lo, hi],
                          worst_head_y_mm=ys[j], distance_at_boundary_mm=distances[j])
            contact = np.flatnonzero((dist <= mg._TOUCH_TOL_MM).any(axis=1))
            if len(contact):
                c = int(contact[0])
                if refine and c > 0:
                    clo, chi = _boundary(ctx, azimuth, plate_z, tilts[c - 1], tilts[c], ys,
                                         _any_contact)
                else:
                    chi = tilts[c]
                record['contact_tilt_deg'] = chi
        worst.append(record)
    return azimuth, cells, worst, counts


def run_grid(config_path, grid, refine, processes):
    jobs = [(a, grid, refine) for a in grid['azimuth_deg']]
    with Pool(processes, initializer=_init, initargs=(config_path,)) as pool:
        results = pool.map(scan_azimuth, jobs)
    results.sort(key=lambda r: r[0])
    cells = [c for r in results for c in r[1]]
    worst = [w for r in results for w in r[2]]
    counts = {s: sum(r[3][s] for r in results) for s in STATES}
    return cells, worst, counts


def global_minimum(ctx, worst, span_az=5.0, span_z=5.0, window=3.0):
    """Targeted search around the lowest worst-case grid boundary.

    Azimuth ±5° (1° steps) × plate height ±5 mm (1 mm steps) × beam position
    every 5 mm; tilt scanned in 0.25° steps within ±3° of the seed, then the
    first VALID → COLLISION step is bisected to < 0.001°.
    """
    candidates = [w for w in worst if w['collision_tilt_deg'] is not None
                  and w['lower_state'] == 'VALID']
    if not candidates:
        return None
    seed = min(candidates, key=lambda w: (w['collision_tilt_deg'], w['azimuth_deg'],
                                          w['plate_z_world_mm']))
    ys = [float(y) for y in np.arange(0.0, 420.0 + 1e-9, 5.0)]
    t0 = max(0.0, seed['collision_tilt_deg'] - window)
    tilts = [float(t) for t in np.arange(t0, min(30.0, seed['collision_tilt_deg'] + window)
                                         + 1e-9, 0.25)]
    best = None
    for da in np.arange(-span_az, span_az + 1e-9, 1.0):
        azimuth = float((seed['azimuth_deg'] + da) % 360.0)
        for dz in np.arange(-span_z, span_z + 1e-9, 1.0):
            plate_z = float(seed['plate_z_world_mm'] + dz)
            previous = None
            for tilt in tilts:
                states, _, _ = ctx.evaluate(azimuth, plate_z, tilt, ys)
                if _any_collision(states, None):
                    break
                previous = (tilt, states)
            else:
                continue
            if previous is None or not any(s == 'VALID' for s in previous[1]):
                continue                     # no VALID side: reach edge, not a boundary
            lo, hi = previous[0], tilt
            for _ in range(10):              # 0.25° / 2^10 < 0.001°
                mid = (lo + hi) / 2.0
                states, _, _ = ctx.evaluate(azimuth, plate_z, mid, ys)
                if _any_collision(states, None):
                    hi = mid
                else:
                    lo = mid
            if best is None or hi < best['collision_tilt_deg']:
                states, distances, _ = ctx.evaluate(azimuth, plate_z, hi, ys)
                j = int(np.nanargmin(np.array(distances, dtype=float)))
                ctx.machine.set_head_xy(HEAD_X, ys[j])
                centre, highest, _, _ = ctx.plate_geometry()
                best = {'azimuth_deg': azimuth, 'rising_side_deg': (azimuth + 180.0) % 360,
                        'plate_z_world_mm': plate_z, 'collision_tilt_deg': hi,
                        'valid_tilt_deg': lo, 'head_y_mm': ys[j], 'beam_y_mm': ys[j] + 10.0,
                        'distance_mm': distances[j],
                        'actuators_mm': [float(v) for v in ctx.machine.bed.motors],
                        'plate_highest_world_xyz_mm': [float(v) for v in highest]}
    if best is not None:
        best['seed'] = {k: seed[k] for k in ('azimuth_deg', 'plate_z_world_mm',
                                             'collision_tilt_deg')}
        best['search'] = {'azimuth_span_deg': span_az, 'plate_z_span_mm': span_z,
                          'tilt_window_deg': window, 'head_y_step_mm': 5.0}
    return best


# ---------------------------------------------------------------------------
# Part D – sensitivity of the unverified beam height
# ---------------------------------------------------------------------------

def variant_config(tmpdir, bottom):
    data = copy.deepcopy(mc.load_machine_config(mc.CONFIG_V1_2_PATH).data)
    data['gantry']['bottom_world_z_mm'] = float(bottom)
    path = Path(tmpdir) / f'beam_bottom_{bottom:g}.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def sensitivity(processes):
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for bottom in SENSITIVITY_BEAM_BOTTOM:
            path = variant_config(tmp, bottom)
            _, worst, _ = run_grid(str(path), SENSITIVITY_GRID, False, processes)
            hits = [w for w in worst if w['collision_tilt_deg'] is not None
                    and w['lower_state'] == 'VALID']
            low = min(hits, key=lambda w: w['collision_tilt_deg']) if hits else None
            ctx = Context(str(path))
            out.append({'beam_bottom_world_z_mm': bottom,
                        'gap_to_highest_level_plate_mm': -13.0 - bottom,
                        'machine_fingerprint': ppe.machine_config_fingerprint(
                            ctx.profile.fresh_machine()),
                        'min_collision_tilt_deg_grid_1deg': None if low is None
                        else low['collision_tilt_deg'],
                        'at': None if low is None else {k: low[k] for k in (
                            'azimuth_deg', 'plate_z_world_mm', 'worst_head_y_mm')},
                        'cells_with_collision': len(hits)})
    return out


# ---------------------------------------------------------------------------
# Part S – self-checks
# ---------------------------------------------------------------------------

def self_checks(ctx, worst, generated, samples=600, seed=20261124):
    rng = np.random.default_rng(seed)
    checks = []
    # S1: fast box distance == library triangle distance; S2: == registry.check
    worst_diff, mismatch, done = 0.0, 0, 0
    machine, registry = ctx.machine, ctx.registry
    while done < samples:
        azimuth = float(rng.uniform(0, 360))
        plate_z = float(rng.uniform(-13, 150))
        tilt = float(rng.uniform(0, 30))
        y = float(rng.uniform(0, 420))
        state, placed = ctx.set_pose(azimuth, plate_z, tilt)
        if state != 'PLACED':
            continue
        machine.set_head_xy(HEAD_X, y)
        beam, _ = registry.place(machine, BEAM)
        exact = float(mg.triangle_distances(
            np.repeat(beam.triangles, len(placed.triangles), axis=0),
            np.tile(placed.triangles, (len(beam.triangles), 1, 1))).min())
        beam_box = box_from_triangles(beam.triangles)
        plate_box = box_from_triangles(placed.triangles)
        fast = box_distance(beam_box, plate_box)
        vector = float(box_distances_translated([beam_box[0]], beam_box[1], beam_box[2],
                                                plate_box)[0])
        worst_diff = max(worst_diff, abs(exact - vector))
        worst_diff = max(worst_diff, abs(exact - fast))
        result = registry.check(machine)
        lib = any(BEAM in (c.component_a, c.component_b) and PLATE in
                  (c.component_a, c.component_b) for c in result.contacts)
        mismatch += lib != (ctx.classify(fast) == 'COLLISION')
        done += 1
    checks.append({'id': 'S1', 'name': 'box_distance és vektorizált változata = triangle_distances (600 véletlen póz)',
                   'max_abs_diff_mm': worst_diff, 'pass': worst_diff <= 1e-6})
    checks.append({'id': 'S2', 'name': 'gyors osztályozás = registry.check (600 véletlen póz)',
                   'mismatches': mismatch, 'pass': mismatch == 0})
    # S3: every refined boundary brackets VALID below / COLLISION above
    bad, tested = 0, 0
    for w in worst:
        if w['collision_tilt_deg'] is None or w['lower_state'] != 'VALID' or not w['bracket_deg']:
            continue
        lo, hi = w['bracket_deg']
        ys = FULL_GRID['head_y_mm']
        s_lo, _, _ = ctx.evaluate(w['azimuth_deg'], w['plate_z_world_mm'], lo, ys)
        s_hi, d_hi, _ = ctx.evaluate(w['azimuth_deg'], w['plate_z_world_mm'], hi, ys)
        tested += 1
        bad += _any_collision(s_lo, None) or not _any_collision(s_hi, None)
    checks.append({'id': 'S3', 'name': 'határpontok: alatta VALID, felette COLLISION',
                   'cells': tested, 'failures': bad, 'pass': tested > 0 and bad == 0})
    # S4: generated CSV collisions all reproduced
    if generated is not None:
        rows = generated['beam_rows']
        diff = max((abs(r['beam_plate_distance_mm'] - r['beam_plate_distance_box_mm'])
                    for r in rows), default=0.0)
        checks.append({'id': 'S4', 'name': 'a generált CSV ütközései újraszámolva',
                       'rows': generated['collision_rows_rechecked'],
                       'not_collided_on_recheck': generated['recheck_without_collision'],
                       'beam_rows': len(rows), 'max_distance_diff_mm': diff,
                       'pass': generated['recheck_without_collision'] == 0 and diff <= 1e-6})
    # S5: the beam does not depend on head X
    machine.set_head_xy(0.0, 123.0)
    a = registry.world_vertices(machine, BEAM)
    machine.set_head_xy(420.0, 123.0)
    b = registry.world_vertices(machine, BEAM)
    checks.append({'id': 'S5', 'name': 'a híd helyzete független a fej X-étől',
                   'pass': bool(np.allclose(a, b, atol=1e-12))})
    return checks


# ---------------------------------------------------------------------------

def canonical_hash(payload):
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=float)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def write_csv(path, rows):
    if not rows:
        path.write_text('', encoding='utf-8')
        return
    keys = list(rows[0].keys())
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=keys)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (json.dumps(v) if isinstance(v, (list, dict)) else v)
                             for k, v in row.items()})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--generated-csv', type=Path, default=None,
                        help='headless --generate CSV (config-v1.2, aktuális ujjlenyomat)')
    parser.add_argument('--out', type=Path, default=ROOT / 'headless_results' / 'task_02_07_01')
    parser.add_argument('--processes', type=int, default=4)
    parser.add_argument('--skip-sensitivity', action='store_true')
    args = parser.parse_args(argv)
    started = time.time()
    config_before = file_sha256(mc.CONFIG_V1_2_PATH)
    ctx = Context()
    ident = identity(ctx.profile)
    beam_spec = mc.load_machine_config(mc.CONFIG_V1_2_PATH).data['gantry']
    out = args.out / ident['machine_fingerprint']
    out.mkdir(parents=True, exist_ok=True)
    print(f'{STUDY}: profil={ident["machine_profile"]} gép={ident["machine_fingerprint"]} '
          f'világ={ident["world_fingerprint"]}', flush=True)

    generated = None
    if args.generated_csv is not None:
        generated = analyse_generated(ctx, args.generated_csv)
        print(f'A: {len(generated["beam_rows"])} híd–asztal sor a '
              f'{generated["collision_rows_rechecked"]} ütközésből', flush=True)
    cells, worst, counts = run_grid(None, FULL_GRID, True, args.processes)
    print(f'B: {len(cells)} cella, {sum(counts.values())} állapot: {counts}', flush=True)
    best = global_minimum(ctx, worst)
    print(f'C: legkisebb ütköző dőlés: {best and round(best["collision_tilt_deg"], 4)}°', flush=True)
    sens = [] if args.skip_sensitivity else sensitivity(args.processes)
    if sens:
        print('D: ' + ', '.join(f'{s["beam_bottom_world_z_mm"]:g}→'
                                f'{s["min_collision_tilt_deg_grid_1deg"]}' for s in sens),
              flush=True)
    checks = self_checks(ctx, worst, generated)
    config_after = file_sha256(mc.CONFIG_V1_2_PATH)
    checks.append({'id': 'S6', 'name': 'a konfigurációs fájl változatlan',
                   'pass': config_before == config_after})
    legacy = mp.load_active_profile(mp.LEGACY)
    checks.append({'id': 'S7', 'name': 'legacy ujjlenyomatok változatlanok',
                   'pass': ppe.machine_config_fingerprint(legacy.machine) == '15270318703e483673b9'
                   and ppe.world_fingerprint(legacy.world) == '6d8f4e74d4bd442fc3f5'})

    hits = [w for w in worst if w['collision_tilt_deg'] is not None]
    valid_hits = [w for w in hits if w['lower_state'] == 'VALID']
    results = {
        'study': STUDY, 'identity': ident, 'qualification': QUALIFICATION,
        'beam_geometry': {k: beam_spec.get(k) for k in (
            'bounding_box_mm', 'spans_axis', 'travel_axis', 'bottom_world_z_mm',
            'head_offset_from_beam_mm', 'beam_center_world_mm')},
        'beam_bottom_status': 'UNVERIFIED (nincs fizikai mérés)',
        'clearance_mm': ctx.required, 'clearance_tolerance_mm': ctx.tolerance,
        'grid': FULL_GRID, 'bisect_steps': BISECT_STEPS,
        'state_counts_grid': counts,
        'cells_total': len(cells),
        'cells_with_collision': sum(c['first_collision_tilt_deg'] is not None for c in cells),
        'cells_non_monotonic': sum(c['non_monotonic'] for c in cells),
        'cells_unknown_points': sum(c['unknown_points'] for c in cells),
        'worst_case_rows': len(worst), 'worst_case_with_collision': len(hits),
        'worst_case_collision_after_valid': len(valid_hits),
        'worst_case_collision_at_reach_edge': len(hits) - len(valid_hits),
        'collision_tilt_range_deg': ([min(w['collision_tilt_deg'] for w in valid_hits),
                                      max(w['collision_tilt_deg'] for w in valid_hits)]
                                     if valid_hits else None),
        'global_minimum': best,
        'sensitivity': sens,
        'generated': None if generated is None else {
            k: v for k, v in generated.items() if k != 'beam_rows'},
        'generated_beam_summary': None if generated is None else describe_rows(
            generated['beam_rows']),
        'checks': checks,
        'all_checks_pass': all(c['pass'] for c in checks),
    }
    results['result_sha256'] = canonical_hash(results)
    (out / 'study_summary.json').write_text(
        json.dumps(results, indent=2, ensure_ascii=False, default=float) + '\n', encoding='utf-8')
    write_csv(out / 'boundary_map_cells.csv', cells)
    write_csv(out / 'boundary_worst_case.csv', worst)
    if generated is not None:
        write_csv(out / 'generated_beam_plate_collisions.csv', generated['beam_rows'])
    print(f'S: {"PASS" if results["all_checks_pass"] else "FAIL"} · '
          + ', '.join(f'{c["id"]}={"PASS" if c["pass"] else "FAIL"}' for c in checks), flush=True)
    print(f'Kész {time.time() - started:.0f} s · {out}', flush=True)
    return 0 if results['all_checks_pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
