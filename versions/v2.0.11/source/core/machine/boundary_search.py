"""TASK-02.7.2 – generational collision-boundary search of the tilting bed.

The search maps the reachable motion space of the build plate of the ACTIVE
machine profile and the boundaries of its states. Nothing here is a new
kinematic model: every pose is solved by the profile's own kinematics
(``bed.set_pose``) and every part is placed by the profile's own component
registry. All machine values (limits, actuator points, plate, beam, head
offset, clearances, coordinate convention) are read from the loaded profile.

Search space (lattice of generation G2; G0 is a coarser sub-lattice):

    azimuth  a  – direction the plate descends towards (``bed.orientation()``),
                  0° = +X, 90° = +Y, cyclic over 0…360°;
    tilt     t  – 0 … profile max tilt;
    plate_z  z  – world Z (+Z down) of the plate-top centre.

Head and beam positions: every part that moves with the CoreXY head (head
parts: XY carriage) or with the beam (Y only) translates without rotation
inside the profile's workspace. The minimum distance from the plate to such a
part over ALL its admissible positions equals the distance to the box swept by
the part (Minkowski sum of the part box and its translation rectangle), which
is exact (not sampled). A pose is VALID only if no admissible head / beam
position violates the clearance ("head anywhere" envelope). For comparison
with TASK-02.7.1 explicit beam positions can be given instead
(``SearchSettings.beam_head_y``).

States (code): 0 VALID, 1 COLLISION/CLEARANCE (0 < d < required),
2 COLLISION/INTERSECTION (d ≤ touch tolerance), 3 OUT_OF_LIMITS,
4 UNKNOWN (geometry missing / not decidable). UNKNOWN is never treated as
collision free. Parts without geometry (``machine_structure``) are reported as
unchecked: VALID means "no violation with the checked, known geometry".

Generations:
    G0  coarse lattice over the whole domain;
    G1  G0 cells whose 8 corners are not all in the same state;
    G2  every lattice node inside those cells (known nodes reused);
    G3  every state change between neighbouring G2 nodes along tilt or plate_z
        bisected separately (non-monotonic lines give several transitions);
    G4  boundary records (pose, actuators, yaw, contour point, cause pair,
        distances, uncertainty) and full-geometry verification.

Storage: one SQLite file per search (never the learning database), committed
per batch; an interrupted search resumes from it, but only with identical
machine / world / registry fingerprints and identical search settings.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import resource
import sqlite3
import sys
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

try:
    from . import machine_geometry as mg
    from . import machine_profiles as mp
    from . import path_point_evaluator as ppe
except ImportError:  # unittest discovery from this directory
    import machine_geometry as mg
    import machine_profiles as mp
    import path_point_evaluator as ppe

SEARCH_VERSION = '1'
PLATE = 'build_plate'
QUALIFICATION = 'NOT_QUALIFIED'          # never SAFE: structure geometry incomplete

VALID, CLEARANCE, INTERSECTION, OUT_OF_LIMITS, UNKNOWN = 0, 1, 2, 3, 4
NOT_EVALUATED = -1
STATE_NAMES = {VALID: ('VALID', None), CLEARANCE: ('COLLISION', 'CLEARANCE'),
               INTERSECTION: ('COLLISION', 'INTERSECTION'),
               OUT_OF_LIMITS: ('OUT_OF_LIMITS', None), UNKNOWN: ('UNKNOWN', None)}
AXES = ('azimuth', 'tilt', 'z')


def state_label(code):
    state, sub = STATE_NAMES[int(code)]
    return state if sub is None else f'{state}:{sub}'


class SearchConfigMismatch(RuntimeError):
    """A stored search belongs to another machine / geometry / setting."""


# ---------------------------------------------------------------------------
# Oriented boxes: exact distances (validated against mg.triangle_distances)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Box:
    center: np.ndarray
    axes: np.ndarray          # columns: unit axes
    half: np.ndarray

    def corners(self):
        signs = np.array(list(itertools.product((-1.0, 1.0), repeat=3)))
        return self.center + (signs * self.half) @ self.axes.T

    def edges(self):
        starts, ends = [], []
        for k in range(3):
            i, j = [n for n in range(3) if n != k]
            for si, sj in itertools.product((-1.0, 1.0), repeat=2):
                base = (self.center + si * self.half[i] * self.axes[:, i]
                        + sj * self.half[j] * self.axes[:, j])
                starts.append(base - self.half[k] * self.axes[:, k])
                ends.append(base + self.half[k] * self.axes[:, k])
        return np.array(starts), np.array(ends)

    def aabb(self):
        c = self.corners()
        return c.min(axis=0), c.max(axis=0)


def box_from_vertices(vertices):
    vertices = np.asarray(vertices, dtype=float)
    if len(vertices) != 8:
        raise ValueError(f'nem téglatest: {len(vertices)} csúcs')
    origin, deltas = vertices[0], vertices[1:] - vertices[0]

    def present(v):
        return np.min(np.linalg.norm(deltas - v, axis=1)) <= 1e-6

    for a, b, c in itertools.combinations(deltas, 3):
        scale = max(np.dot(a, a), np.dot(b, b), np.dot(c, c))
        if max(abs(np.dot(a, b)), abs(np.dot(a, c)), abs(np.dot(b, c))) > 1e-6 * scale:
            continue
        if all(present(v) for v in (a + b, a + c, b + c, a + b + c)):
            edges = np.array([a, b, c])
            lengths = np.linalg.norm(edges, axis=1)
            return Box(origin + edges.sum(axis=0) / 2.0, (edges / lengths[:, None]).T,
                       lengths / 2.0)
    raise ValueError('nem téglatest: nincs három merőleges él')


def boxes_from_triangles(triangles):
    """Split a placed mesh into its connected boxes (ValueError if not boxes)."""
    tri = np.asarray(triangles, dtype=float)
    flat = np.round(tri.reshape(-1, 3), 9)
    unique, inverse = np.unique(flat, axis=0, return_inverse=True)
    parent = list(range(len(unique)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for face in inverse.reshape(-1, 3):
        a, b, c = (find(int(v)) for v in face)
        parent[b] = a
        parent[find(c)] = a
    groups = {}
    for i in range(len(unique)):
        groups.setdefault(find(i), []).append(i)
    if all(len(idx) == 8 for idx in groups.values()):
        return [box_from_vertices(unique[idx]) for _, idx in sorted(groups.items())]
    # Boxes that touch share vertices (e.g. frame profiles at the corners):
    # merged meshes keep 12 consecutive triangles per box.
    if len(tri) % 12:
        raise ValueError('nem téglatestekből álló háló')
    return [box_from_vertices(np.unique(np.round(tri[i:i + 12].reshape(-1, 3), 9), axis=0))
            for i in range(0, len(tri), 12)]


def _point_box_distance(points, box):
    local = (np.asarray(points) - box.center) @ box.axes
    return np.linalg.norm(np.maximum(np.abs(local) - box.half, 0.0), axis=-1)


def _segment_distances(p1, q1, p2, q2):
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a = np.einsum('...i,...i', d1, d1)
    e = np.einsum('...i,...i', d2, d2)
    f = np.einsum('...i,...i', d2, r)
    c = np.einsum('...i,...i', d1, r)
    b = np.einsum('...i,...i', d1, d2)
    denom = a * e - b * b
    safe = np.where(denom > 1e-12, denom, 1.0)
    s = np.where(denom > 1e-12, np.clip((b * f - c * e) / safe, 0, 1), 0.0)
    t = (b * s + f) / e
    s = np.where(t < 0, np.clip(-c / a, 0, 1), np.where(t > 1, np.clip((b - c) / a, 0, 1), s))
    t = np.clip(t, 0, 1)
    return np.linalg.norm(p1 + d1 * s[..., None] - (p2 + d2 * t[..., None]), axis=-1)


def _overlap(a, b, eps=1e-9):
    axes = [a.axes[:, i] for i in range(3)] + [b.axes[:, i] for i in range(3)]
    axes += [np.cross(a.axes[:, i], b.axes[:, j]) for i in range(3) for j in range(3)]
    delta = b.center - a.center
    for axis in axes:
        n = np.linalg.norm(axis)
        if n < 1e-9:
            continue
        axis = axis / n
        ra = np.sum(a.half * np.abs(a.axes.T @ axis))
        rb = np.sum(b.half * np.abs(b.axes.T @ axis))
        if abs(np.dot(delta, axis)) > ra + rb + eps:
            return False
    return True


def box_distance(a, b):
    """Exact distance of two solid oriented boxes (0 when they meet)."""
    if _overlap(a, b):
        return 0.0
    sa, ea = a.edges()
    sb, eb = b.edges()
    edge = _segment_distances(sa[:, None], ea[:, None], sb[None], eb[None]).min()
    return float(min(_point_box_distance(a.corners(), b).min(),
                     _point_box_distance(b.corners(), a).min(), edge))


def _closest_on_box(points, box):
    local = (np.asarray(points) - box.center) @ box.axes
    return box.center + np.clip(local, -box.half, box.half) @ box.axes.T


def box_witness(a, b):
    """(distance, point on a, point on b) of two disjoint boxes; (0, None, None) if they meet."""
    if _overlap(a, b):
        return 0.0, None, None
    best = (math.inf, None, None)
    ca = a.corners()
    pb = _closest_on_box(ca, b)
    d = np.linalg.norm(ca - pb, axis=1)
    k = int(np.argmin(d))
    best = min(best, (float(d[k]), ca[k], pb[k]), key=lambda x: x[0])
    cb = b.corners()
    pa = _closest_on_box(cb, a)
    d = np.linalg.norm(cb - pa, axis=1)
    k = int(np.argmin(d))
    best = min(best, (float(d[k]), pa[k], cb[k]), key=lambda x: x[0])
    sa, ea = a.edges()
    sb, eb = b.edges()
    for i in range(12):
        for j in range(12):
            p, q = _segment_points(sa[i], ea[i], sb[j], eb[j])
            dist = float(np.linalg.norm(p - q))
            if dist < best[0]:
                best = (dist, p, q)
    return best


def _segment_points(p1, q1, p2, q2):
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, f = d1 @ d1, d2 @ d2, d2 @ r
    c, b = d1 @ r, d1 @ d2
    denom = a * e - b * b
    s = float(np.clip((b * f - c * e) / denom, 0, 1)) if denom > 1e-12 else 0.0
    t = (b * s + f) / e
    if t < 0:
        t, s = 0.0, float(np.clip(-c / a, 0, 1))
    elif t > 1:
        t, s = 1.0, float(np.clip((b - c) / a, 0, 1))
    return p1 + d1 * s, p2 + d2 * t


def aabb_gap(a, b):
    amin, amax = a.aabb()
    bmin, bmax = b.aabb()
    gap = np.maximum(np.maximum(amin - bmax, bmin - amax), 0.0)
    return float(np.linalg.norm(gap))


def swept_box(boxes):
    """Box swept by translating one box between the given placements.

    Exact when the placements are the corners of an interval / rectangle of
    translations along the box's own axes (checked: same orientation and
    size, axes aligned with the world axes).
    """
    first = boxes[0]
    for box in boxes[1:]:
        if not (np.allclose(box.axes, first.axes, atol=1e-9)
                and np.allclose(box.half, first.half, atol=1e-9)):
            raise ValueError('a mozgó alkatrész nem tisztán eltolással mozog')
    if not np.allclose(np.abs(first.axes).max(axis=0), 1.0, atol=1e-9):
        raise ValueError('a mozgó alkatrész tengelyei nem a világtengelyekkel párhuzamosak')
    local = np.array([b.center @ first.axes for b in boxes])
    lo, hi = local.min(axis=0), local.max(axis=0)
    return Box(first.axes @ ((lo + hi) / 2.0), first.axes, first.half + (hi - lo) / 2.0)


# ---------------------------------------------------------------------------
# Settings, identity, lattice
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SearchSettings:
    scope: tuple = ()                      # () = every checkable partner of the plate
    azimuth_step0: float = 15.0
    tilt_step0: float = 2.0
    z_step0: float = 10.0
    azimuth_step2: float = 5.0
    tilt_step2: float = 0.5
    z_step2: float = 2.0
    tilt_tol: float = 0.05
    z_tol: float = 0.1
    azimuth_range: tuple = (0.0, 360.0)    # full circle = cyclic
    tilt_range: Optional[tuple] = None     # None: 0 … profile max tilt
    z_range: Optional[tuple] = None        # None: profile actuator range ± one G0 step
    beam_head_y: Optional[tuple] = None    # None: swept beam; else explicit head Y list
    seed: int = 20261124
    batch_size: int = 400
    cache_size: int = 20000
    verify_limit: int = 150

    def to_json(self):
        return {k: (list(v) if isinstance(v, tuple) else v) for k, v in asdict(self).items()}


def identity(profile):
    if profile.registry is None:
        raise mp.ProfileError(f'A(z) {profile.name} profilnak nincs alkatrész-nyilvántartása; '
                              'a határkereséshez gépgeometria kell.')
    machine = profile.fresh_machine()
    config_path = getattr(profile.config, 'path', None)
    return {
        'machine_profile': profile.name,
        'machine_fingerprint': ppe.machine_config_fingerprint(machine),
        'world_fingerprint': ppe.world_fingerprint(profile.world),
        'registry_fingerprint': profile.registry.fingerprint(),
        'profile_config_id': mp.profile_identity(profile, machine)['profile_config_id'],
        'config_sha256': (hashlib.sha256(Path(config_path).read_bytes()).hexdigest()
                          if config_path else None),
    }


def engine_sha256():
    """Hash of this search engine's source: a changed engine never resumes old data."""
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


RUNTIME_ONLY_SETTINGS = ('batch_size', 'cache_size', 'verify_limit')


def search_config_id(ident, settings, domain):
    """Identity of the search result (runtime-only knobs do not change it)."""
    relevant = {k: v for k, v in settings.to_json().items() if k not in RUNTIME_ONLY_SETTINGS}
    payload = json.dumps({'version': SEARCH_VERSION, 'engine_sha256': engine_sha256(),
                          'identity': ident, 'settings': relevant, 'domain': domain},
                         sort_keys=True)
    return 'bsrch-' + hashlib.sha256(payload.encode('utf-8')).hexdigest()[:20]


def _ratio(coarse, fine, name):
    ratio = coarse / fine
    if abs(ratio - round(ratio)) > 1e-9 or round(ratio) < 1:
        raise ValueError(f'{name}: a G0 lépés a G2 lépés egész többszöröse legyen')
    return int(round(ratio))


@dataclass
class Lattice:
    a0: float
    t0: float
    z0: float
    da: float
    dt: float
    dz: float
    na: int
    nt: int
    nz: int
    cyclic: bool
    ratio: tuple

    def value(self, ia, it, iz):
        return ((self.a0 + ia * self.da) % 360.0, self.t0 + it * self.dt, self.z0 + iz * self.dz)

    def to_json(self):
        return asdict(self)


def build_lattice(machine, profile, settings):
    """Domain from the active profile; resolutions from the settings only."""
    ra = _ratio(settings.azimuth_step0, settings.azimuth_step2, 'azimuth')
    rt = _ratio(settings.tilt_step0, settings.tilt_step2, 'tilt')
    rz = _ratio(settings.z_step0, settings.z_step2, 'z')
    a_lo, a_hi = settings.azimuth_range
    cyclic = abs((a_hi - a_lo) - 360.0) < 1e-9
    span_a = a_hi - a_lo
    na = int(round(span_a / settings.azimuth_step2)) + (0 if cyclic else 1)
    if cyclic and na % ra:
        raise ValueError('a teljes kör a G0 irányléptékkel osztható legyen')
    t_lo, t_hi = settings.tilt_range or (0.0, float(machine.bed.max_tilt))
    if t_hi > machine.bed.max_tilt + 1e-9 or t_lo < 0:
        raise ValueError('a dőlési tartomány a gépprofil határán belül legyen')
    nt = int(math.floor((t_hi - t_lo) / settings.tilt_step2 + 1e-9)) + 1
    if settings.z_range is None:
        lo, hi = machine.bed.actuator_limits
        z_levels = []
        for value in (lo, hi):
            probe = profile.fresh_machine()
            probe.bed.set_actuators([value] * 3)
            z_levels.append(float(profile.model_to_world(
                probe.bed.reference_point_world[None])[0, 2]))
        z_lo, z_hi = min(z_levels) - settings.z_step0, max(z_levels) + settings.z_step0
    else:
        z_lo, z_hi = settings.z_range
    nz = int(math.floor((z_hi - z_lo) / settings.z_step2 + 1e-9)) + 1
    # trim so that the G0 sub-lattice covers the ends
    nt = ((nt - 1) // rt) * rt + 1
    nz = ((nz - 1) // rz) * rz + 1
    if not cyclic:
        na = ((na - 1) // ra) * ra + 1
    return Lattice(a_lo, t_lo, z_lo, settings.azimuth_step2, settings.tilt_step2,
                   settings.z_step2, na, nt, nz, cyclic, (ra, rt, rz))


# ---------------------------------------------------------------------------
# Pose evaluation (active profile kinematics + registry geometry)
# ---------------------------------------------------------------------------

@dataclass
class Partner:
    component_id: str
    motion_group: str
    mode: str                      # 'swept_head' | 'swept_beam' | 'beam_positions' | 'fixed' | 'unsupported'
    boxes: list = field(default_factory=list)
    required: float = 0.0
    reason: str = ''


@dataclass
class PoseResult:
    code: int
    cause: Optional[str]
    min_margin: Optional[float]
    distances: dict
    actuators: Optional[list]
    reason: str = ''


class LRU(OrderedDict):
    def __init__(self, size):
        super().__init__()
        self.size = size

    def get_or(self, key, factory):
        if key in self:
            self.move_to_end(key)
            return self[key]
        value = factory()
        self[key] = value
        if len(self) > self.size:
            self.popitem(last=False)
        return value


class PoseEvaluator:
    """State of one plate pose against every checkable partner part."""

    def __init__(self, profile, settings=SearchSettings()):
        self.profile = profile
        self.settings = settings
        self.registry = profile.registry
        self.machine = profile.fresh_machine()
        self.touch = float(mg._TOUCH_TOL_MM)
        self.tolerance = float(self.registry.clearance_tolerance_mm)
        self.cache = LRU(settings.cache_size)
        plate = self.registry.get(PLATE)
        self.plate_geometry_missing = plate.geometry is None
        self.plate_clearance = float(plate.clearance_mm)
        self.partners, self.unchecked, self.allowed = [], [], []
        self._build_partners()

    # -- partners -----------------------------------------------------------
    def _place_boxes(self, component_id):
        placed, why = self.registry.place(self.machine, component_id)
        if placed is None:
            raise ValueError(why)
        return boxes_from_triangles(placed.triangles)

    def _head_corners(self):
        m = self.machine
        xs = (float(m.workspace_x[0]), float(m.workspace_x[1]))
        ys = (float(m.workspace_y[0]), float(m.workspace_y[1]))
        if m.beam is not None and m.beam.axis == 'x':
            lo, hi = m.beam.head_limits
            xs = (max(xs[0], lo), min(xs[1], hi))
        return [(x, y) for x in xs for y in ys]

    def _build_partners(self):
        plate_group = self.registry.get(PLATE).motion_group
        scope = set(self.settings.scope)
        m = self.machine
        home = (m.head.x, m.head.y)
        for spec in self.registry:
            cid = spec.component_id
            if cid == PLATE or spec.motion_group == plate_group:
                continue
            if frozenset((PLATE, cid)) in self.registry.allowed_contacts:
                self.allowed.append(cid)
                continue
            if scope and cid not in scope:
                continue
            required = max(self.plate_clearance, float(spec.clearance_mm))
            if spec.geometry is None:
                self.unchecked.append({'component': cid, 'status': spec.status,
                                       'motion_group': spec.motion_group,
                                       'group': mg.EVOLVE_GROUP_OF.get(cid)})
                continue
            partner = Partner(cid, spec.motion_group, 'unsupported', required=required)
            try:
                if spec.motion_group == mg.XY_CARRIAGE:
                    boxes = []
                    for x, y in self._head_corners():
                        m.set_head_xy(x, y)
                        boxes += self._place_boxes(cid)
                    partner.mode, partner.boxes = 'swept_head', [swept_box(boxes)]
                elif spec.motion_group == mg.XY_BEAM:
                    if self.settings.beam_head_y is not None:
                        boxes = []
                        for y in self.settings.beam_head_y:
                            m.set_head_xy(home[0], float(y))
                            boxes += self._place_boxes(cid)
                        partner.mode, partner.boxes = 'beam_positions', boxes
                    else:
                        boxes = []
                        for x, y in self._head_corners():
                            m.set_head_xy(x, y)
                            boxes += self._place_boxes(cid)
                        partner.mode, partner.boxes = 'swept_beam', [swept_box(boxes)]
                elif spec.motion_group == mg.FIXED:
                    partner.mode, partner.boxes = 'fixed', self._place_boxes(cid)
                else:
                    partner.reason = f'nem támogatott mozgáscsoport: {spec.motion_group}'
            except ValueError as exc:
                partner.mode, partner.boxes = 'unsupported', []
                partner.reason = str(exc)
            finally:
                m.set_head_xy(*home)
            self.partners.append(partner)

    # -- pose ----------------------------------------------------------------
    def model_z(self, plate_z_world):
        return float(self.profile.world_to_model(np.array([[0.0, 0.0, plate_z_world]]))[0, 2])

    def set_pose(self, azimuth, tilt, plate_z):
        """(None, None) on success, else (code, reason). Head is not moved."""
        try:
            self.machine.bed.set_pose(self.model_z(plate_z), float(tilt), float(azimuth))
        except ValueError as exc:
            return OUT_OF_LIMITS, str(exc)
        except Exception as exc:                                # noqa: BLE001
            return UNKNOWN, f'{type(exc).__name__}: {exc}'
        valid, errors = self.machine.bed.validate_mechanical_state()
        if not valid:
            return OUT_OF_LIMITS, '; '.join(errors)
        return None, None

    def plate_box(self):
        placed, why = self.registry.place(self.machine, PLATE)
        if placed is None:
            raise ValueError(why or 'MISSING')
        boxes = boxes_from_triangles(placed.triangles)
        if len(boxes) != 1:
            raise ValueError('az asztal geometriája nem egyetlen téglatest')
        return boxes[0]

    def partner_distance(self, partner, plate):
        best = math.inf
        for box in partner.boxes:
            gap = aabb_gap(box, plate)
            if gap > partner.required + 10.0:          # rigorous lower bound, far away
                best = min(best, gap)
                continue
            best = min(best, box_distance(box, plate))
        return best

    def evaluate(self, azimuth, tilt, plate_z):
        key = (round(azimuth % 360.0, 9), round(tilt, 9), round(plate_z, 9))
        return self.cache.get_or(key, lambda: self._evaluate(*key))

    def _evaluate(self, azimuth, tilt, plate_z):
        code, reason = self.set_pose(azimuth, tilt, plate_z)
        motors = [float(v) for v in self.machine.bed.motors] if code is None else None
        if code is not None:
            return PoseResult(code, _limit_cause(reason) if code == OUT_OF_LIMITS else None,
                              None, {}, motors, reason)
        if self.plate_geometry_missing:
            return PoseResult(UNKNOWN, PLATE, None, {}, motors, 'MISSING: az asztal geometriája')
        try:
            plate = self.plate_box()
        except ValueError as exc:
            return PoseResult(UNKNOWN, PLATE, None, {}, motors, str(exc))
        distances, code, cause, worst_slack, margin = {}, VALID, None, math.inf, math.inf
        unknown = [p.component_id for p in self.partners if p.mode == 'unsupported']
        for partner in self.partners:
            if partner.mode == 'unsupported':
                continue
            d = self.partner_distance(partner, plate)
            distances[partner.component_id] = d
            slack = d - partner.required
            margin = min(margin, slack)
            if d <= self.touch:
                pair_code = INTERSECTION
            elif d < partner.required - self.tolerance:
                pair_code = CLEARANCE
            else:
                pair_code = VALID
            # cause = most severe pair, ties broken by the smallest slack
            if (pair_code, -slack) > (code, -worst_slack):
                code, cause, worst_slack = pair_code, partner.component_id, slack
        if code == VALID and unknown:
            return PoseResult(UNKNOWN, unknown[0], margin, distances, motors,
                              'nem ellenőrizhető partner: ' + ', '.join(unknown))
        return PoseResult(code, cause, margin if math.isfinite(margin) else None,
                          distances, motors, '')

    # -- details for boundary records ---------------------------------------
    def pose_details(self, azimuth, tilt, plate_z, cause=None, contour_per_edge=40):
        code, reason = self.set_pose(azimuth, tilt, plate_z)
        if code is not None:
            return {'reason': reason}
        bed = self.machine.bed
        centre = self.profile.model_to_world(bed.reference_point_world[None])[0]
        real_tilt, real_az = bed.orientation()
        out = {'plate_center_world_mm': [float(v) for v in centre],
               'tilt_actual_deg': real_tilt, 'azimuth_actual_deg': real_az,
               'actuators_mm': [float(v) for v in bed.motors]}
        try:
            plate = self.plate_box()
        except ValueError as exc:
            out['reason'] = str(exc)
            return out
        normal = bed.normal()
        out['yaw_deg'] = plate_yaw_deg(plate, normal)
        labels, points = plate_contour(plate, normal, contour_per_edge)
        world = self.profile.model_to_world(points)
        highest = int(np.argmin(world[:, 2]))
        out['highest_contour_point'] = {'label': labels[highest],
                                        'world_mm': [float(v) for v in world[highest]]}
        partner = next((p for p in self.partners if p.component_id == cause
                        and p.boxes), None)
        if partner is not None:
            d = np.min([_point_box_distance(points, b) for b in partner.boxes], axis=0)
            k = int(np.argmin(d))
            out['critical_contour_point'] = {'label': labels[k], 'world_mm':
                                             [float(v) for v in world[k]],
                                             'distance_mm': float(d[k]),
                                             'partner': cause}
        return out


def _limit_cause(reason):
    if not reason:
        return None
    found = sorted(set(part.split('=')[0].strip() for part in reason.replace(':', ';').split(';')
                       if part.strip().startswith('Z') and '=' in part))
    if found:
        return '+'.join(found)
    if 'dőlés' in reason:
        return 'tilt'
    if 'teleszkóp' in reason:
        return 'telescope'
    return 'limit'


def plate_frame(plate, normal):
    """Plate axes ordered (x, y, z) with z along the plate normal (model frame)."""
    axes = plate.axes
    k = int(np.argmax(np.abs(axes.T @ normal)))
    z = axes[:, k] * np.sign(axes[:, k] @ normal)
    rest = [i for i in range(3) if i != k]
    i = max(rest, key=lambda n: abs(axes[0, n]))
    x = axes[:, i] * np.sign(axes[0, i] or 1.0)
    y = np.cross(z, x)
    return np.column_stack([x, y, z]), np.array([plate.half[i], plate.half[[n for n in rest if n != i][0]],
                                                 plate.half[k]])


def plate_yaw_deg(plate, normal):
    """Rotation about the plate normal left after removing the pure tilt."""
    frame, _ = plate_frame(plate, normal)
    n = frame[:, 2]
    axis = np.cross([0.0, 0.0, 1.0], n)
    s, c = np.linalg.norm(axis), float(n[2])
    if s < 1e-12:
        tilt = np.eye(3)
    else:
        k = axis / s
        kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
        tilt = np.eye(3) + s * kx + (1 - c) * kx @ kx
    rel = tilt.T @ frame
    return float(math.degrees(math.atan2(rel[1, 0], rel[0, 0])))


def plate_contour(plate, normal, per_edge=40):
    """Top-face outline: 4 corners + ``per_edge`` points per edge (model frame)."""
    frame, half = plate_frame(plate, normal)
    top = plate.center + frame[:, 2] * half[2]
    labels, points = [], []
    corners = [(+1, +1), (-1, +1), (-1, -1), (+1, -1)]
    names = {(+1, +1): 'sarok(+x,+y)', (-1, +1): 'sarok(-x,+y)', (-1, -1): 'sarok(-x,-y)',
             (+1, -1): 'sarok(+x,-y)'}
    for sx, sy in corners:
        labels.append(names[(sx, sy)])
        points.append(top + sx * half[0] * frame[:, 0] + sy * half[1] * frame[:, 1])
    for (sx0, sy0), (sx1, sy1), name in zip(corners, corners[1:] + corners[:1],
                                            ('él(+y)', 'él(-x)', 'él(-y)', 'él(+x)')):
        p0 = top + sx0 * half[0] * frame[:, 0] + sy0 * half[1] * frame[:, 1]
        p1 = top + sx1 * half[0] * frame[:, 0] + sy1 * half[1] * frame[:, 1]
        for u in np.linspace(0.0, 1.0, per_edge + 2)[1:-1]:
            labels.append(f'{name}@{u:.3f}')
            points.append(p0 + (p1 - p0) * u)
    return labels, np.array(points)


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS samples (
    ia INTEGER, it INTEGER, iz INTEGER, generation INTEGER NOT NULL,
    azimuth REAL, tilt REAL, z REAL, code INTEGER NOT NULL, cause TEXT,
    min_margin REAL, z1 REAL, z2 REAL, z3 REAL, reason TEXT,
    PRIMARY KEY (ia, it, iz));
CREATE TABLE IF NOT EXISTS cells (
    ia INTEGER, it INTEGER, iz INTEGER, generation INTEGER, PRIMARY KEY (ia, it, iz));
CREATE TABLE IF NOT EXISTS transitions (
    axis TEXT, ia INTEGER, it INTEGER, iz INTEGER, generation INTEGER,
    lo REAL, hi REAL, code_lo INTEGER, code_hi INTEGER, detail TEXT,
    PRIMARY KEY (axis, ia, it, iz, lo));
CREATE TABLE IF NOT EXISTS progress (step TEXT PRIMARY KEY, value TEXT);
"""


class SearchStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.executescript(SCHEMA)

    def meta(self, key):
        row = self.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        return None if row is None else json.loads(row[0])

    def set_meta(self, key, value):
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, json.dumps(value)))

    def done(self, step):
        return self.db.execute('SELECT 1 FROM progress WHERE step=?', (step,)).fetchone() \
            is not None

    def mark(self, step, value=True):
        self.db.execute('INSERT OR REPLACE INTO progress VALUES (?,?)', (step, json.dumps(value)))
        self.db.commit()

    def close(self):
        self.db.commit()
        self.db.close()


# ---------------------------------------------------------------------------
# The generational search
# ---------------------------------------------------------------------------

_WORKER = {}


def _worker_init(profile_source, settings):
    _WORKER['evaluator'] = PoseEvaluator(_load_profile(profile_source), settings)


def _load_profile(source):
    if isinstance(source, str) and source in mp.PROFILES:
        return mp.load_active_profile(source)
    return mp.validate_profile(mp.config_profile(Path(source)))


def _eval_nodes(job):
    lattice, nodes = job
    evaluator = _WORKER['evaluator']
    out = []
    for ia, it, iz in nodes:
        a, t, z = lattice.value(ia, it, iz)
        r = evaluator.evaluate(a, t, z)
        out.append((ia, it, iz, a, t, z, r.code, r.cause, r.min_margin,
                    *(r.actuators or (None, None, None)), r.reason[:300]))
    return out


def bisect_transitions(evaluate_code, lo, hi, code_lo, code_hi, tol):
    """All state changes between lo (code_lo) and hi (code_hi), each to < tol.

    A third state met in the middle splits the interval, so every distinct
    transition is kept (stable for non-monotonic lines).
    """
    found, stack = [], [(lo, hi, code_lo, code_hi)]
    while stack:
        lo, hi, c_lo, c_hi = stack.pop()
        if c_lo == c_hi:
            continue
        if hi - lo <= tol:
            found.append((lo, hi, c_lo, c_hi))
            continue
        mid = (lo + hi) / 2.0
        c_mid = evaluate_code(mid)
        if c_mid == c_lo:
            stack.append((mid, hi, c_mid, c_hi))
        elif c_mid == c_hi:
            stack.append((lo, mid, c_lo, c_mid))
        else:
            stack.append((mid, hi, c_mid, c_hi))
            stack.append((lo, mid, c_lo, c_mid))
    return sorted(found)


def _bisect_job(job):
    lattice, settings, items = job
    evaluator = _WORKER['evaluator']
    out = []
    for axis, ia, it, iz, c_lo, c_hi in items:
        a, t, z = lattice.value(ia, it, iz)
        if axis == 'tilt':
            lo, hi, tol = t, t + lattice.dt, settings.tilt_tol

            def code(x, a=a, z=z):
                return evaluator.evaluate(a, x, z).code
        else:
            lo, hi, tol = z, z + lattice.dz, settings.z_tol

            def code(x, a=a, t=t):
                return evaluator.evaluate(a, t, x).code
        for tlo, thi, clo, chi in bisect_transitions(code, lo, hi, c_lo, c_hi, tol):
            out.append((axis, ia, it, iz, tlo, thi, clo, chi))
    return out


def _details_job(items):
    evaluator = _WORKER['evaluator']
    return [evaluator.pose_details(a, t, z, cause) for (a, t, z), cause in items]


class BoundarySearch:
    def __init__(self, profile_source, out_dir, settings=SearchSettings(), processes=1,
                 log=print):
        self.profile_source = profile_source
        self.profile = _load_profile(profile_source)
        self.settings = settings
        self.processes = max(1, int(processes))
        self.log = log
        self.evaluator = PoseEvaluator(self.profile, settings)
        self.lattice = build_lattice(self.evaluator.machine, self.profile, settings)
        self.identity = identity(self.profile)
        self.config_id = search_config_id(self.identity, settings, self.lattice.to_json())
        self.store = SearchStore(Path(out_dir) / 'search.sqlite')
        self.stats = {}
        self._check_or_init_meta()
        self.evaluations = 0

    # -- resume guard -------------------------------------------------------
    def _check_or_init_meta(self):
        stored = self.store.meta('identity')
        if stored is None:
            self.store.set_meta('identity', self.identity)
            self.store.set_meta('settings', self.settings.to_json())
            self.store.set_meta('lattice', self.lattice.to_json())
            self.store.set_meta('search_config_id', self.config_id)
            self.store.set_meta('version', SEARCH_VERSION)
            self.store.db.commit()
            return
        for key in ('machine_fingerprint', 'world_fingerprint', 'registry_fingerprint',
                    'profile_config_id', 'config_sha256'):
            if stored.get(key) != self.identity.get(key):
                raise SearchConfigMismatch(
                    f'A mentett keresés más géphez tartozik ({key}: {stored.get(key)} ≠ '
                    f'{self.identity.get(key)}); nem folytatható.')
        if self.store.meta('search_config_id') != self.config_id:
            raise SearchConfigMismatch('A mentett keresés más keresési beállítással készült '
                                       f'({self.store.meta("search_config_id")} ≠ '
                                       f'{self.config_id}); nem folytatható.')

    # -- helpers ---------------------------------------------------------------
    def _pool(self, initializer_args):
        if self.processes == 1:
            return None
        from multiprocessing import Pool
        return Pool(self.processes, initializer=_worker_init, initargs=initializer_args)

    def _map(self, pool, func, jobs):
        if pool is None:
            _WORKER['evaluator'] = self.evaluator
            for job in jobs:
                yield func(job)
        else:
            yield from pool.imap(func, jobs)

    def _known(self):
        """Dense int8 state array of the G2 lattice (-1 = not evaluated)."""
        lat = self.lattice
        arr = np.full((lat.na, lat.nt, lat.nz), NOT_EVALUATED, dtype=np.int8)
        for ia, it, iz, code in self.store.db.execute('SELECT ia, it, iz, code FROM samples'):
            arr[ia, it, iz] = code
        return arr

    def _evaluate_nodes(self, nodes, generation, budget):
        """Evaluate missing nodes in batches; returns False if the budget stopped it."""
        lat, size = self.lattice, self.settings.batch_size
        batches = [nodes[i:i + size] for i in range(0, len(nodes), size)]
        if not batches:
            return True
        pool = self._pool((self.profile_source, self.settings))
        try:
            for rows in self._map(pool, _eval_nodes, [(lat, b) for b in batches]):
                self.store.db.executemany(
                    'INSERT OR IGNORE INTO samples (ia,it,iz,azimuth,tilt,z,code,cause,'
                    'min_margin,z1,z2,z3,reason,generation) VALUES '
                    '(?,?,?,?,?,?,?,?,?,?,?,?,?,' + str(generation) + ')', rows)
                self.store.db.commit()
                self.evaluations += len(rows)
                if budget is not None and self.evaluations >= budget:
                    return False
        finally:
            if pool is not None:
                pool.terminate()
        return True

    # -- generations -------------------------------------------------------------
    def g0_nodes(self, known):
        lat = self.lattice
        ra, rt, rz = lat.ratio
        return [(ia, it, iz) for ia in range(0, lat.na, ra) for it in range(0, lat.nt, rt)
                for iz in range(0, lat.nz, rz) if known[ia, it, iz] == NOT_EVALUATED]

    def mixed_cells(self, known):
        """G1: G0 cells whose corner states differ (all corners must be known)."""
        lat = self.lattice
        ra, rt, rz = lat.ratio
        a_cells = range(0, lat.na, ra) if lat.cyclic else range(0, lat.na - 1, ra)
        cells = []
        for ia in a_cells:
            ib = (ia + ra) % lat.na
            for it in range(0, lat.nt - 1, rt):
                for iz in range(0, lat.nz - 1, rz):
                    corners = known[np.ix_([ia, ib], [it, it + rt], [iz, iz + rz])]
                    if np.any(corners == NOT_EVALUATED):
                        continue
                    if corners.min() != corners.max():
                        cells.append((ia, it, iz))
        return cells

    def g2_nodes(self, cells, known):
        lat = self.lattice
        ra, rt, rz = lat.ratio
        seen = set()
        for ia, it, iz in cells:
            for da in range(ra + 1):
                ja = (ia + da) % lat.na if lat.cyclic else ia + da
                for dt in range(rt + 1):
                    for dz in range(rz + 1):
                        node = (ja, it + dt, iz + dz)
                        if known[node] == NOT_EVALUATED:
                            seen.add(node)
        return sorted(seen)

    def g2_transitions(self, known):
        """Neighbouring evaluated G2 nodes (tilt or z axis) in different states."""
        items = []
        for axis, k in (('tilt', 1), ('z', 2)):
            lo = known[:, :-1, :] if k == 1 else known[:, :, :-1]
            hi = known[:, 1:, :] if k == 1 else known[:, :, 1:]
            mask = (lo >= 0) & (hi >= 0) & (lo != hi)
            for ia, it, iz in zip(*np.nonzero(mask)):
                items.append((axis, int(ia), int(it), int(iz), int(lo[ia, it, iz]),
                              int(hi[ia, it, iz])))
        return sorted(items)

    def run(self, budget=None):
        """Run or resume all generations. Returns 'complete' or 'interrupted'."""
        started = time.time()
        timings = self.store.meta('timings') or {}
        try:
            known = self._known()
            if not self.store.done('G0'):
                t0 = time.time()
                nodes = self.g0_nodes(known)
                self.log(f'G0: {len(nodes)} új minta')
                if not self._evaluate_nodes(nodes, 0, budget):
                    return 'interrupted'
                timings['G0'] = timings.get('G0', 0) + time.time() - t0
                self.store.mark('G0')
                known = self._known()
            if not self.store.done('G1'):
                cells = self.mixed_cells(known)
                self.store.db.executemany('INSERT OR IGNORE INTO cells VALUES (?,?,?,1)', cells)
                self.store.mark('G1', len(cells))
                self.log(f'G1: {len(cells)} vegyes állapotú G0-cella')
            if not self.store.done('G2'):
                t0 = time.time()
                cells = [tuple(r) for r in self.store.db.execute(
                    'SELECT ia, it, iz FROM cells ORDER BY ia, it, iz')]
                nodes = self.g2_nodes(cells, known)
                self.log(f'G2: {len(nodes)} új finom minta')
                if not self._evaluate_nodes(nodes, 2, budget):
                    return 'interrupted'
                timings['G2'] = timings.get('G2', 0) + time.time() - t0
                self.store.mark('G2')
                known = self._known()
            if not self.store.done('G3'):
                t0 = time.time()
                if not self._run_g3(known, budget):
                    return 'interrupted'
                timings['G3'] = timings.get('G3', 0) + time.time() - t0
                self.store.mark('G3')
            return 'complete'
        except KeyboardInterrupt:
            return 'interrupted'
        finally:
            timings['total'] = timings.get('total', 0) + time.time() - started
            self.store.set_meta('timings', timings)
            self.store.db.commit()

    def _run_g3(self, known, budget):
        items = self.g2_transitions(known)
        done = {(r[0], r[1], r[2], r[3]) for r in self.store.db.execute(
            'SELECT DISTINCT axis, ia, it, iz FROM transitions')}
        todo = [i for i in items if i[:4] not in done]
        self.log(f'G3: {len(items)} G2-átmenet, {len(todo)} felezendő')
        size = max(1, self.settings.batch_size // 8)
        batches = [todo[i:i + size] for i in range(0, len(todo), size)]
        pool = self._pool((self.profile_source, self.settings))
        try:
            for rows in self._map(pool, _bisect_job,
                                  [(self.lattice, self.settings, b) for b in batches]):
                self.store.db.executemany(
                    'INSERT OR IGNORE INTO transitions (axis,ia,it,iz,lo,hi,code_lo,code_hi,'
                    'generation) VALUES (?,?,?,?,?,?,?,?,3)', rows)
                self.store.db.commit()
                self.evaluations += len(rows)
                if budget is not None and self.evaluations >= budget:
                    return False
        finally:
            if pool is not None:
                pool.terminate()
        # every G2 transition is now bisected
        return True

    # -- G4: boundary records ---------------------------------------------------
    def boundary_records(self):
        lat, ev = self.lattice, self.evaluator
        records = []
        for axis, ia, it, iz, lo, hi, c_lo, c_hi in self.store.db.execute(
                'SELECT axis, ia, it, iz, lo, hi, code_lo, code_hi FROM transitions '
                'ORDER BY axis, ia, it, iz, lo'):
            a, t, z = lat.value(ia, it, iz)
            inside_hi = c_hi < c_lo           # the "better" (lower code) side
            if axis == 'tilt':
                inner = (a, hi if inside_hi else lo, z)
                outer = (a, lo if inside_hi else hi, z)
                unc = {'tilt_deg': (hi - lo) / 2.0, 'z_mm': 0.0}
            else:
                inner = (a, t, hi if inside_hi else lo)
                outer = (a, t, lo if inside_hi else hi)
                unc = {'tilt_deg': 0.0, 'z_mm': (hi - lo) / 2.0}
            r_in, r_out = ev.evaluate(*inner), ev.evaluate(*outer)
            cause = r_out.cause if r_out.code != VALID else r_in.cause
            records.append({
                'axis': axis, 'azimuth_deg': a, 'tilt_deg': inner[1], 'plate_z_mm': inner[2],
                'from_state': state_label(r_in.code), 'to_state': state_label(r_out.code),
                'cause': cause, 'inner': inner, 'outer': outer,
                'min_margin_inner_mm': r_in.min_margin, 'min_margin_outer_mm': r_out.min_margin,
                'distances_inner_mm': r_in.distances, 'distances_outer_mm': r_out.distances,
                'actuators_inner_mm': r_in.actuators, 'actuators_outer_mm': r_out.actuators,
                'reason_outer': r_out.reason[:200],
                'generation': 3,
                'uncertainty': {**unc, 'azimuth_deg': lat.da / 2.0,
                                'distance_tolerance_mm': ev.tolerance},
                'search_config_id': self.config_id,
                'machine_fingerprint': self.identity['machine_fingerprint'],
            })
        return records

    def details(self, records):
        """Pose details of many records (parallel when processes > 1)."""
        partners = {p.component_id for p in self.evaluator.partners}
        items = [(tuple(r['inner']), r['cause'] if r['cause'] in partners else None)
                 for r in records]
        size = max(1, self.settings.batch_size // 4)
        batches = [items[i:i + size] for i in range(0, len(items), size)]
        pool = self._pool((self.profile_source, self.settings))
        out = []
        try:
            for part in self._map(pool, _details_job, batches):
                out += part
        finally:
            if pool is not None:
                pool.terminate()
        return out

    def detail(self, record):
        """Pose details (centre, yaw, contour) of a record's inner pose."""
        a, t, z = record['inner']
        cause = record['cause'] if record['cause'] in {
            p.component_id for p in self.evaluator.partners} else None
        return self.evaluator.pose_details(a, t, z, cause)


# ---------------------------------------------------------------------------
# Full-geometry verification of boundary records
# ---------------------------------------------------------------------------

def _ternary(f, lo, hi, iters=60):
    for _ in range(iters):
        m1, m2 = lo + (hi - lo) / 3.0, hi - (hi - lo) / 3.0
        if f(m1) <= f(m2):
            hi = m2
        else:
            lo = m1
    return (lo + hi) / 2.0


def _plate_samples(plate, n=21):
    """Dense points on the plate surface (corners, edges, both large faces)."""
    u = np.linspace(-1.0, 1.0, n)
    grid = np.array([(x, y, z) for x in u for y in u for z in (-1.0, 1.0)])
    edges = np.array([(x, y, z) for x in u for y in (-1.0, 1.0) for z in (-1.0, 1.0)]
                     + [(x, y, z) for y in u for x in (-1.0, 1.0) for z in (-1.0, 1.0)])
    local = np.vstack([grid, edges, np.array(list(itertools.product((-1.0, 1.0), repeat=3)))])
    return plate.center + (local * plate.half) @ plate.axes.T


def critical_head_position(evaluator, partner_id):
    """Head XY at which ``partner_id`` comes closest to the plate (current pose).

    Disjoint: the witness point q on the swept box gives the head translation
    directly (per axis clamp of q − part centre into the translation range).
    Overlap: a plate sample inside the swept box is used as q. Fallback:
    nested ternary search (convex distance). The verdict is registry.check.
    """
    m, registry = evaluator.machine, evaluator.registry
    partner = next(p for p in evaluator.partners if p.component_id == partner_id)
    home = (m.head.x, m.head.y)
    if partner.mode == 'fixed':
        return home
    plate = evaluator.plate_box()
    placed, _ = registry.place(m, partner_id)
    reference = boxes_from_triangles(placed.triangles)[0]
    corners = evaluator._head_corners()
    xs = (min(c[0] for c in corners), max(c[0] for c in corners))
    ys = (min(c[1] for c in corners), max(c[1] for c in corners))
    if partner.mode == 'beam_positions':
        def d_y(y):
            delta = np.array([0.0, y - home[1], 0.0])
            return box_distance(Box(reference.center + delta, reference.axes, reference.half),
                                plate)
        return home[0], min(evaluator.settings.beam_head_y, key=d_y)
    moves_x = partner.mode == 'swept_head'
    lo = np.array([xs[0] - home[0] if moves_x else 0.0, ys[0] - home[1], 0.0])
    hi = np.array([xs[1] - home[0] if moves_x else 0.0, ys[1] - home[1], 0.0])
    swept = partner.boxes[0]
    d, q, _ = box_witness(swept, plate)
    if q is None:
        samples = _plate_samples(plate)
        local = np.abs((samples - swept.center) @ swept.axes) - swept.half
        inside = np.flatnonzero(np.all(local <= 1e-9, axis=1))
        q = samples[inside[0]] if len(inside) else None
    if q is not None:
        t = np.clip(q - reference.center, lo, hi)
        return home[0] + t[0], home[1] + t[1]

    def d_at(x, y):
        delta = np.array([x - home[0], y - home[1], 0.0])
        return box_distance(Box(reference.center + delta, reference.axes, reference.half), plate)

    if not moves_x:
        return home[0], _ternary(lambda v: d_at(home[0], v), *ys)
    x = _ternary(lambda u: d_at(u, _ternary(lambda v: d_at(u, v), *ys, iters=50)), *xs,
                 iters=50)
    return x, _ternary(lambda v: d_at(x, v), *ys)


def verify_record(evaluator, record):
    """Re-check a boundary with registry.check at the critical head position.

    Both sides: the partner distance from registry.check must equal the
    search distance and give the same state for that pair.
    """
    result = {'ok': True, 'checks': []}
    for side in ('inner', 'outer'):
        a, t, z = record[side]
        r = evaluator.evaluate(a, t, z)
        if r.code in (OUT_OF_LIMITS, UNKNOWN):
            code, _ = evaluator.set_pose(a, t, z)
            ok = code == r.code or r.code == UNKNOWN
            result['checks'].append({'side': side, 'state': state_label(r.code), 'ok': ok})
            result['ok'] &= ok
            continue
        evaluator.set_pose(a, t, z)
        targets = {record.get('cause')}
        if r.distances:
            targets.add(min(r.distances, key=lambda k: r.distances[k] - next(
                p.required for p in evaluator.partners if p.component_id == k)))
        for partner in evaluator.partners:
            if partner.mode == 'unsupported' or partner.component_id not in targets:
                continue
            x, y = critical_head_position(evaluator, partner.component_id)
            home = (evaluator.machine.head.x, evaluator.machine.head.y)
            evaluator.machine.set_head_xy(x, y)
            check = evaluator.registry.check(evaluator.machine)
            evaluator.machine.set_head_xy(*home)
            pair = {PLATE, partner.component_id}
            listed = [d for a_, b_, d in check.distances if {a_, b_} == pair]
            contact = [c for c in check.contacts if {c.component_a, c.component_b} == pair]
            reg_d = min(listed) if listed else math.inf
            search_d = r.distances.get(partner.component_id, math.inf)
            near = search_d < partner.required + 10.0
            same_state = bool(contact) == (search_d < partner.required - evaluator.tolerance
                                           or search_d <= evaluator.touch)
            same_d = (not near) or (math.isfinite(reg_d) and abs(reg_d - search_d) <= 1e-6) \
                or (not math.isfinite(reg_d) and search_d >= partner.required)
            ok = same_state and same_d
            result['checks'].append({'side': side, 'partner': partner.component_id,
                                     'head_xy': [x, y], 'search_distance_mm': search_d,
                                     'registry_distance_mm': reg_d, 'ok': ok})
            result['ok'] &= ok
    return result


# ---------------------------------------------------------------------------
# Maps (direction × plate_z and z intervals)
# ---------------------------------------------------------------------------

def valid_intervals(params, codes, transitions):
    """VALID intervals along one line.

    ``params``/``codes``: ordered samples (code -1 = no sample); ``transitions``:
    {(i, i+1): position} for refined changes between samples i and i+1. A
    change without a refined position is placed in the middle (flagged).
    UNKNOWN or missing samples never count as VALID.
    """
    intervals, start, start_exact = [], None, True
    for i, (p, c) in enumerate(zip(params, codes)):
        if c == VALID and start is None:
            if i == 0:
                start, start_exact = p, True
            else:
                pos = transitions.get((i - 1, i))
                start, start_exact = (pos, True) if pos is not None else \
                    ((params[i - 1] + p) / 2.0, False)
        if c != VALID and start is not None:
            pos = transitions.get((i - 1, i))
            end, end_exact = (pos, True) if pos is not None else \
                ((params[i - 1] + p) / 2.0, False)
            intervals.append((start, end, start_exact and end_exact))
            start = None
    if start is not None:
        intervals.append((start, params[-1], start_exact))
    return intervals


def build_maps(search):
    """Direction × plate_z tilt map and per (direction, tilt) z intervals."""
    lat = search.lattice
    known = search._known()
    ra, rt, rz = lat.ratio
    # inferred states inside uniform G0 cells
    filled = known.copy()
    inferred = np.zeros_like(known, dtype=bool)
    a_cells = range(0, lat.na, ra) if lat.cyclic else range(0, lat.na - 1, ra)
    for ia in a_cells:
        ib = (ia + ra) % lat.na
        for it in range(0, lat.nt - 1, rt):
            for iz in range(0, lat.nz - 1, rz):
                corners = known[np.ix_([ia, ib], [it, it + rt], [iz, iz + rz])]
                if corners.min() == corners.max() and corners.min() >= 0:
                    for da in range(ra + 1):
                        ja = (ia + da) % lat.na if lat.cyclic else ia + da
                        block = filled[ja, it:it + rt + 1, iz:iz + rz + 1]
                        mask = block == NOT_EVALUATED
                        block[mask] = corners.min()
                        inferred[ja, it:it + rt + 1, iz:iz + rz + 1] |= mask
    trans = {}
    for axis, ia, it, iz, lo, hi in search.store.db.execute(
            'SELECT axis, ia, it, iz, lo, hi FROM transitions'):
        trans.setdefault((axis, ia, it, iz), []).append((lo + hi) / 2.0)
    tilt_rows, z_rows = [], []
    tilts = [lat.t0 + i * lat.dt for i in range(lat.nt)]
    zs = [lat.z0 + i * lat.dz for i in range(lat.nz)]
    cause_of = {}
    for ia, it, iz, cause in search.store.db.execute(
            'SELECT ia, it, iz, cause FROM samples WHERE code != 0'):
        cause_of[(ia, it, iz)] = cause
    for ia in range(lat.na):
        a = (lat.a0 + ia * lat.da) % 360.0
        for iz in range(lat.nz):
            codes = [int(c) for c in filled[ia, :, iz]]
            tr = {(it, it + 1): trans[('tilt', ia, it, iz)][0]
                  for it in range(lat.nt - 1) if ('tilt', ia, it, iz) in trans
                  and len(trans[('tilt', ia, it, iz)]) == 1}
            ints = valid_intervals(tilts, codes, tr)
            free = ints[0][1] if ints and codes[0] == VALID else None
            first_bad = next((i for i, c in enumerate(codes) if c != VALID), None)
            tilt_rows.append({
                'azimuth_deg': a, 'plate_z_mm': zs[iz],
                'free_tilt_from_0_deg': free,
                'limit_state': None if first_bad is None else state_label(codes[first_bad]),
                'limit_cause': None if first_bad is None else
                cause_of.get(_nearest_sample(known, ia, first_bad, iz)),
                'valid_intervals_deg': [[round(s, 4), round(e, 4)] for s, e, _ in ints],
                'exact': all(x for _, _, x in ints),
                'unknown_samples': int(sum(c == UNKNOWN for c in codes)),
                'inferred_samples': int(inferred[ia, :, iz].sum()),
            })
        for it in range(lat.nt):
            codes = [int(c) for c in filled[ia, it, :]]
            tr = {(iz, iz + 1): trans[('z', ia, it, iz)][0]
                  for iz in range(lat.nz - 1) if ('z', ia, it, iz) in trans
                  and len(trans[('z', ia, it, iz)]) == 1}
            ints = valid_intervals(zs, codes, tr)
            z_rows.append({'azimuth_deg': a, 'tilt_deg': tilts[it],
                           'valid_z_intervals_mm': [[round(s, 4), round(e, 4)]
                                                    for s, e, _ in ints],
                           'interval_count': len(ints),
                           'exact': all(x for _, _, x in ints),
                           'unknown_samples': int(sum(c == UNKNOWN for c in codes))})
    return tilt_rows, z_rows, {'inferred_nodes': int(inferred.sum()),
                               'evaluated_nodes': int((known >= 0).sum()),
                               'lattice_nodes': int(known.size)}


def _nearest_sample(known, ia, it, iz):
    """Lattice node with a stored sample nearest along tilt (for causes)."""
    for d in range(known.shape[1]):
        for j in (it - d, it + d):
            if 0 <= j < known.shape[1] and known[ia, j, iz] >= 0:
                return (ia, j, iz)
    return (ia, it, iz)


def result_hash(store):
    h = hashlib.sha256()
    for row in store.db.execute('SELECT ia, it, iz, code, cause, min_margin FROM samples '
                                'ORDER BY ia, it, iz'):
        h.update(repr((row[0], row[1], row[2], row[3], row[4],
                       None if row[5] is None else round(row[5], 9))).encode())
    for row in store.db.execute('SELECT axis, ia, it, iz, lo, hi, code_lo, code_hi '
                                'FROM transitions ORDER BY axis, ia, it, iz, lo'):
        h.update(repr((row[0], row[1], row[2], row[3], round(row[4], 9), round(row[5], 9),
                       row[6], row[7])).encode())
    return h.hexdigest()


def memory_mb():
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    children = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    scale = 1 / (1024 * 1024) if sys.platform == 'darwin' else 1 / 1024
    return {'self_peak_mb': round(usage * scale, 1), 'children_peak_mb': round(children * scale, 1)}
