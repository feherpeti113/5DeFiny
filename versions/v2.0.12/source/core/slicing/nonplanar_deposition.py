"""TASK-MATH-19 – chronological multilayer deposition model on M18 nonplanar layers.

Kernel ``NONPLANAR_DEPOSITION_V1``. Opt-in, standalone, model level: no live caller, no
default changed, no machine motion, no G-code, no physical claim (NOT_QUALIFIED). The STL,
the M18 layers and every input path are used unchanged (no shift, warp, smoothing, lift).

Frames and quantities
---------------------
Model frame = mesh mm, +Z up (M18). Field φ(u), u = d·(x, y), piecewise affine (M18
``PIECEWISE_AFFINE_PROFILE_FIELD_V1``); patch j: slope m_j, upward unit normal
n_j = (−m_j d, 1)/√(1 + m_j²); σ_j(p) = z − φ_j(u) is the vertical offset from the patch
plane (affine, dσ/dn = √(1 + m_j²)).

Slabs (M01 ``_planar_layers`` on the M18 range [s_min, s_max] of h = z − φ): boundary
levels b_k = s_min + k·Δs (k < K), b_K = s_max; slab k = {b_k ≤ z − φ(u) ≤ b_(k+1)},
vertical slab thickness h_k = b_(k+1) − b_k (the last slab may be partial). The M18
reference offset s_k (= s_min + M01 midpoint, checked bitwise) is the mid-slab centre;
the adjacent CENTRE spacing s_(k+1) − s_k = (h_k + h_(k+1))/2 differs from h_k next to
a partial slab. Inside ONE patch the two slab boundaries are parallel planes at the
perpendicular distance h_n = h_k / √(1 + m_j²) (local plane-normal thickness). The
nearest-surface distance dist(p, S_(k+1)) (M18 ``distance_to_surface``) is a different
quantity: next to a valley knot it exceeds the local formula (tested counterexample).
The M18 30° limit is a geometric field limit, not machine reachability.

Bead (one straight path piece inside one patch strip of one layer)
-------------------------------------------------------------------
Input path = explicit XY polyline (model XY, the injective parameter of the layer
surface) assigned to layer k. Every polyline segment is split at the interior knot lines
into pieces (mandatory boundaries); a piece belongs to the patch of its midpoint. A piece
lying on a knot line is UNRESOLVED (no one-sided patch). The piece is lifted exactly onto
the mid-slab surface: centre point c = (x, y, φ_j(u) + s_k) – a straight segment, since
the patch is a plane. Local frame: t = (c1 − c0)/L (L = true 3D length), n = n_j,
b = n × t (in the patch plane). Bead = rectangular prism
{c(λ) + β b + ν n : λ ∈ [0, 1], |β| ≤ w/2, ν ∈ [ν_lo, ν_hi]},
ν_lo = (b_k − s_k)/√(1 + m_j²), ν_hi = (b_(k+1) − s_k)/√(1 + m_j²), so its bottom face
lies in σ_j = b_k and its top face in σ_j = b_(k+1) and the bead height along n is h_n.
Bead centreline = c (mid-slab), bead top = c + ν_hi n, TCP (PATH-BRIDGE convention) =
top + tip_clearance·n. A translation-only placement (PATH-BRIDGE ModelPlacement) moves
points by its offset and leaves t, b, n unchanged; no plate-frame record is produced.
The prism is the PATH-BRIDGE ``BeadSegment`` (top centreline, normal, width, height).

Checks (separate axes, never merged into one label)
---------------------------------------------------
* SLAB: all eight prism corners in the closed patch strip (± numeric margin) ⇒ the
  prism lies in slab k (PROVEN: inside the strip φ = φ_j, so σ = s_k + ν√(1 + m²) ∈
  [b_k, b_(k+1)]). Otherwise KNOT_CROSSING_UNRESOLVED (never extruded through a knot).
* REGION: declared layer region D_k = (XY region of the M18 section of layer k) × slab k
  (the planar slicer's 2.5D convention, expressed in s). Proven test: no section edge
  meets the margin-inset XY hull of the prism (else NOT_CONTAINED: points on the outer
  side of that edge lie in the bead) and the hull centroid is inside (even-odd).
  The 3D deviation of the STL inside the slab (staircase) is NOT evaluated.
* MATERIAL: separating-axis test (15 axes) against every committed prior bead
  (M16 ``MaterialSpatialIndex`` broad phase, append-only, no miss): interiors overlapping
  by more than the margin ⇒ MATERIAL_CONFLICT; touching is allowed. The direct chain
  neighbour (shared joint) is exempt and reported (rectangular-joint overlap).
* SUPPORT (``FULL_BOTTOM_FACE_COVER_V1``): the bottom face must be covered by the union of
  the top faces of COMMITTED prior beads lying in the same plane (same patch, top level
  b_k) and of declared horizontal bases (``FlatSupport``) in that plane. Exact convex
  subtraction in XY (affine image of the plane): no residual piece wider than the margin
  ⇒ SUPPORTED; a residual piece with a verified witness point ⇒ UNSUPPORTED (with the
  unsupported fraction); otherwise SUPPORT_UNKNOWN. No candidate: layer 0 on a sloped
  patch ⇒ SUPPORT_UNKNOWN (NONPLANAR_FIRST_LAYER – a nonplanar first layer is not
  supported by a flat bed automatically); no declared bed ⇒ SUPPORT_UNKNOWN; layer ≥ 1
  ⇒ UNSUPPORTED (no prior material below). Bottom corners below a declared base face
  (inside its rectangle) ⇒ BASE_PENETRATION. Current and future beads never support.
* TIP: the TCP segment against committed prior beads (and bases): a point strictly inside
  by more than the margin ⇒ TIP_PENETRATION (forbidden); boundary contact or zero
  clearance ⇒ DEPOSITION_CONTACT (intentional, allowed); else TIP_CLEAR. Nozzle body,
  head and machine bodies: NOT_EVALUATED (machine / M20).
* CROSS_SECTION: M06 ``CrossSection`` with h = h_n (RECTANGULAR_V1 default, ROUNDED opt-in,
  domain errors UNRESOLVED). V = A·L, ΔE = V / A_filament (exact on a straight piece with
  constant A; M12 is not needed and not used). Travel and transitions: ΔE = 0.

Chronology: operations are evaluated in the given order against ONE persistent history
(no reset at layer boundaries). Only ACCEPTED beads (all checks pass) are committed and
add to the cumulative E; a rejected or unresolved bead is not material. A knot crossing
inside a path is a ``KNOT_TRANSITION`` record (one-sided normals, jump angle from M15 as a
diagnostic) that is UNVALIDATED and blocks whole-path acceptance (M20 owns transitions).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from numbers import Real

import numpy as np

from core import mesh_identity                                          # M03 identity
from core.machine.collision import Aabb, MaterialCell, MaterialSpatialIndex   # M16 broad phase
from core.slicer import _planar_layers                                  # M01 slab schedule
from . import deposition_geometry as _geometry                          # PATH-BRIDGE bead prism
from . import deposition_process as _process                            # ProcessParams, FlatSupport
from . import extrusion_math as m06                                     # M06 cross-section, E
from . import nonplanar_layers as m18                                   # M18 field / layers

KERNEL_VERSION = 'NONPLANAR_DEPOSITION_V1'
PATH_POLICY = 'EXPLICIT_XY_POLYLINES_SPLIT_AT_KNOTS_V1'
SLAB_RULE = 'M01_SLAB_STRIP_CONTAINMENT_V1'
REGION_RULE = 'SECTION_REGION_TIMES_SLAB_V1'
SUPPORT_RULE = 'FULL_BOTTOM_FACE_COVER_V1'
MATERIAL_RULE = 'PRIOR_BEAD_SAT15_V1'
TIP_RULE = 'TCP_SEGMENT_VS_PRIOR_MATERIAL_V1'
INSET_POLICY = 'SECTION_INSET_CAPSULE_V1'
CENTRELINE = 'MID_SLAB (M18 reference surface)'
TCP_CONVENTION = 'bead top + tip_clearance_mm along the patch normal (PATH-BRIDGE)'
PHYSICAL_STATUS = 'NOT_QUALIFIED'
NOT_EVALUATED = 'NOT_EVALUATED'

ACCEPTED, REJECTED, UNRESOLVED = 'ACCEPTED', 'REJECTED', 'UNRESOLVED'
FORBIDDEN_LABELS = ('PRINTABLE', 'SAFE', 'READY_FOR_GCODE', 'GCODE_READY',
                    'PRINT_TRAVEL_VALIDATED')
_SIGNS = np.array([(-1, -1, -1), (-1, -1, 1), (-1, 1, -1), (-1, 1, 1),
                   (1, -1, -1), (1, -1, 1), (1, 1, -1), (1, 1, 1)], dtype=float)


class DepositionError(ValueError):
    """Refusal: invalid input, inconsistent identity / schedule or exhausted budget."""

    def __init__(self, code, **diagnostics):
        self.code = code
        self.diagnostics = {'code': code, **diagnostics}
        detail = ', '.join(f'{k}={v!r}' for k, v in diagnostics.items())
        super().__init__(f'Nemsík lerakás: {code}' + (f' ({detail})' if detail else ''))


def _finite(value):
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _sha(data):
    text = json.dumps(data, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(',', ':'), default=_jsonable)
    return hashlib.sha256(text.encode('ascii')).hexdigest()


def _jsonable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(type(value).__name__)


def _vec(values):
    return [float(v) for v in values]


# ---------------------------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class DepositionPolicy:
    cross_section_model: str = m06.RECTANGULAR_V1
    numeric_margin_mm: float = _process.NUMERIC_MARGIN_MM
    cell_size_mm: float = 4.0
    max_operations: int = 20_000
    max_support_pieces: int = 4_096
    max_candidates: int = 50_000

    def problems(self):
        found = []
        if self.cross_section_model not in m06.MODELS:
            found.append('cross_section_model')
        for name in ('numeric_margin_mm', 'cell_size_mm'):
            value = getattr(self, name)
            if not _finite(value) or value <= 0.0:
                found.append(name)
        for name in ('max_operations', 'max_support_pieces', 'max_candidates'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                found.append(name)
        return tuple(found)

    def to_json(self):
        return {'kernel': KERNEL_VERSION, 'path_policy': PATH_POLICY,
                'cross_section_model': self.cross_section_model,
                'cross_section_kernel': m06.KERNEL_VERSION,
                'numeric_margin_mm': float(self.numeric_margin_mm),
                'cell_size_mm': float(self.cell_size_mm),
                'rules': {'slab': SLAB_RULE, 'region': REGION_RULE, 'support': SUPPORT_RULE,
                          'material': MATERIAL_RULE, 'tip': TIP_RULE},
                'budgets': {'max_operations': self.max_operations,
                            'max_support_pieces': self.max_support_pieces,
                            'max_candidates': self.max_candidates}}


@dataclass(frozen=True)
class PathInput:
    """Explicit XY polyline (model XY = layer parameter) assigned to one layer."""

    path_id: str
    layer_index: int
    xy: tuple
    closed: bool = False

    def validated(self, layer_count):
        if not isinstance(self.path_id, str) or not self.path_id.strip():
            raise DepositionError('INVALID_INPUT', reason='path_id required')
        if (isinstance(self.layer_index, bool) or not isinstance(self.layer_index, int)
                or not 0 <= self.layer_index < layer_count):
            raise DepositionError('INVALID_INPUT', path=self.path_id, reason='layer index')
        try:
            points = [(float(x), float(y)) for x, y in self.xy]
        except (TypeError, ValueError):
            raise DepositionError('INVALID_INPUT', path=self.path_id,
                                  reason='xy must be (x, y) pairs') from None
        if len(points) < (3 if self.closed else 2) or not all(
                math.isfinite(c) for p in points for c in p):
            raise DepositionError('INVALID_INPUT', path=self.path_id,
                                  reason='finite points, >= 2 (open) / >= 3 (closed)')
        if self.closed and points[0] == points[-1]:
            points = points[:-1]
        pairs = list(zip(points, points[1:] + (points[:1] if self.closed else [])))
        if any(a == b for a, b in pairs):
            raise DepositionError('INVALID_INPUT', path=self.path_id,
                                  reason='zero-length segment')
        return points, pairs

    def to_json(self):
        return {'path_id': self.path_id, 'layer_index': self.layer_index,
                'closed': bool(self.closed),
                'xy': [[float(x).hex(), float(y).hex()] for x, y in self.xy]}


# ---------------------------------------------------------------------------------------------
# Slabs and thickness quantities
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Slab:
    index: int
    lower: float            # b_k
    upper: float            # b_(k+1)
    centre: float           # s_k (M18 offset, M01 mid-slab)
    m01_thickness: float    # M01 effective thickness

    @property
    def thickness(self):
        return self.upper - self.lower

    def to_json(self):
        return {'index': self.index, 'lower_s_mm': self.lower, 'upper_s_mm': self.upper,
                'centre_s_mm': self.centre, 'slab_thickness_mm': self.thickness,
                'm01_thickness_mm': self.m01_thickness,
                'thickness_rounding_mm': abs(self.thickness - self.m01_thickness),
                'centre_offset_from_mid_mm': self.centre - (self.lower + self.upper) / 2.0,
                'nominal_spacing_mm': self._nominal,
                # M01's own branch (thickness != Δs); a rounding-level difference counts too
                'm01_partial_branch': self.m01_thickness != self._nominal,
                'thickness_ratio_to_nominal': self.thickness / self._nominal}

    _nominal: float = field(default=float('nan'), repr=False, compare=False)


def slab_table(sequence):
    """Exact slab boundaries of an M18 ``M01_MID_SLAB`` sequence (adjacent slabs share
    one float boundary); refuses explicit offsets (no slab) and schedule mismatches."""
    if not isinstance(sequence, m18.NonplanarSequence):
        raise DepositionError('INVALID_INPUT', reason='M18 NonplanarSequence required')
    if sequence.schedule != m18.SCHEDULE_M01 or sequence.spacing_mm is None:
        raise DepositionError('SLAB_UNDEFINED', schedule=sequence.schedule,
                              reason='explicit offsets carry no slab thickness')
    s_min, s_max = (float(v) for v in sequence.refinement['h_range'])
    spacing = float(sequence.spacing_mm)
    levels = list(_planar_layers(s_min, s_max, spacing))
    if len(levels) != len(sequence.layers):
        raise DepositionError('SLAB_SCHEDULE_MISMATCH', m01=len(levels),
                              layers=len(sequence.layers))
    bounds = [s_min + k * spacing for k in range(len(levels))] + [s_max]
    slabs = []
    for k, ((mid, thickness), layer) in enumerate(zip(levels, sequence.layers)):
        centre = s_min + mid
        if (layer.index != k or layer.offset_mm != centre
                or not bounds[k] < bounds[k + 1] or not bounds[k] <= centre <= bounds[k + 1]):
            raise DepositionError('SLAB_SCHEDULE_MISMATCH', layer=k)
        slabs.append(Slab(k, bounds[k], bounds[k + 1], centre, thickness, spacing))
    return tuple(slabs)


def thickness_table(sequence, slabs=None):
    """Slab thickness, centre spacing and per-patch plane-normal thickness (distinct)."""
    slabs = slab_table(sequence) if slabs is None else slabs
    profile = sequence.profile
    rows = []
    for k, slab in enumerate(slabs):
        row = slab.to_json()
        row['centre_spacing_to_next_mm'] = (slabs[k + 1].centre - slab.centre
                                            if k + 1 < len(slabs) else None)
        row['normal_thickness_by_patch_mm'] = {
            str(j): slab.thickness / math.sqrt(1.0 + m * m)
            for j, m in enumerate(profile.slopes)}
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------------------------
# Small exact-orientation 2D / 3D helpers (convex pieces only)
# ---------------------------------------------------------------------------------------------

def _hull(points):
    pts = sorted(set((float(x), float(y)) for x, y in points))
    if len(pts) < 3:
        return np.array(pts, dtype=float)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return np.array(lower[:-1] + upper[:-1], dtype=float)          # CCW


def _area(poly):
    if len(poly) < 3:
        return 0.0
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _halfplanes(poly):
    """(outward unit normals N, offsets c): inside ⇔ N·p ≤ c, CCW convex polygon."""
    e = np.roll(poly, -1, axis=0) - poly
    normals = np.column_stack((e[:, 1], -e[:, 0]))
    norms = np.linalg.norm(normals, axis=1)
    keep = norms > 0.0
    normals = normals[keep] / norms[keep, None]
    return normals, np.einsum('ij,ij->i', normals, poly[keep])


def _clip(poly, normal, offset):
    """Sutherland–Hodgman: the part of a convex polygon with normal·p ≤ offset."""
    out = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        da, db = float(normal @ a) - offset, float(normal @ b) - offset
        if da <= 0.0:
            out.append(a)
        if (da < 0.0 < db) or (db < 0.0 < da):
            out.append(a + (da / (da - db)) * (b - a))
    return np.array(out, dtype=float).reshape(-1, 2)


def _inset(poly, margin):
    normals, offsets = _halfplanes(poly)
    for normal, offset in zip(normals, offsets):
        poly = _clip(poly, normal, offset - margin)
        if len(poly) < 3:
            break
    return poly


def _subtract(poly, other):
    """Convex pieces of poly \\ int(other) (both convex, CCW)."""
    pieces = []
    rest = poly
    normals, offsets = _halfplanes(other)
    for normal, offset in zip(normals, offsets):
        outside = _clip(rest, -normal, -offset)
        if len(outside) >= 3 and _area(outside) > 0.0:
            pieces.append(outside)
        rest = _clip(rest, normal, offset)
        if len(rest) < 3:
            break
    return pieces


def _width(poly):
    """Minimum width of a convex polygon (rotating-caliper definition, O(n²))."""
    normals, offsets = _halfplanes(poly)
    if not len(normals):
        return 0.0
    return float(min(offset - float(np.min(poly @ normal))
                     for normal, offset in zip(normals, offsets)))


def _outside_all(point, polys):
    for poly in polys:
        normals, offsets = _halfplanes(poly)
        if float(np.max(normals @ point - offsets)) <= 0.0:
            return False
    return True


def _segments_hit_convex(a, b, poly):
    """Boolean per segment [a_i, b_i]: does it meet the closed convex polygon?"""
    normals, offsets = _halfplanes(poly)
    d = b - a
    num = offsets[None, :] - a @ normals.T                  # (E, H)
    den = d @ normals.T
    t0 = np.zeros(len(a))
    t1 = np.ones(len(a))
    ok = np.ones(len(a), dtype=bool)
    with np.errstate(divide='ignore', invalid='ignore'):
        ratio = num / den
    parallel = den == 0.0
    ok &= ~np.any(parallel & (num < 0.0), axis=1)
    upper = np.where(den > 0.0, ratio, np.inf)
    lower = np.where(den < 0.0, ratio, -np.inf)
    t1 = np.minimum(t1, upper.min(axis=1))
    t0 = np.maximum(t0, lower.max(axis=1))
    return ok & (t0 <= t1)


def _inside_even_odd(point, a, b):
    x, y = float(point[0]), float(point[1])
    straddle = (a[:, 1] > y) != (b[:, 1] > y)
    if not np.any(straddle):
        return False
    aa, bb = a[straddle], b[straddle]
    xs = aa[:, 0] + (y - aa[:, 1]) * (bb[:, 0] - aa[:, 0]) / (bb[:, 1] - aa[:, 1])
    return bool(np.count_nonzero(x < xs) % 2)


def _sat(va, vb, axes, margin):
    """Separating-axis classification of two convex polytopes (vertex sets).

    DISJOINT: an axis separates them by more than ``margin`` (proven); OVERLAP: every
    candidate axis overlaps by more than ``margin`` (interiors intersect, proven);
    TOUCH: otherwise (within the numeric margin)."""
    deep = True
    for axis in axes:
        norm = float(np.linalg.norm(axis))
        if norm <= 1e-12:
            continue
        axis = axis / norm
        pa, pb = va @ axis, vb @ axis
        gap = max(float(pb.min() - pa.max()), float(pa.min() - pb.max()))
        if gap > margin:
            return 'DISJOINT'
        if gap > -margin:
            deep = False
    return 'OVERLAP' if deep else 'TOUCH'


def _box_axes(ax, bx):
    return [*ax.T, *bx.T, *(np.cross(p, q) for p in ax.T for q in bx.T)]


def _clip_segment_box(p0, p1, box, delta):
    """Parameter interval of segment ∩ {|local| ≤ half + delta} or None."""
    a = (p0 - box.center) @ box.axes
    d = (p1 - p0) @ box.axes
    half = box.half + delta
    t0, t1 = 0.0, 1.0
    for i in range(3):
        if d[i] == 0.0:
            if abs(a[i]) > half[i]:
                return None
            continue
        lo, hi = sorted(((-half[i] - a[i]) / d[i], (half[i] - a[i]) / d[i]))
        t0, t1 = max(t0, lo), min(t1, hi)
        if t0 > t1:
            return None
    return t0, t1


# ---------------------------------------------------------------------------------------------
# Bead geometry
# ---------------------------------------------------------------------------------------------

@dataclass
class BeadGeometry:
    layer_index: int
    patch: int
    slab: Slab
    centre: np.ndarray           # (2, 3)
    top: np.ndarray              # (2, 3)
    tcp: np.ndarray              # (2, 3)
    frame: np.ndarray            # columns t, b, n
    length_mm: float
    param_length_mm: float
    height_n_mm: float
    width_mm: float
    corners: np.ndarray          # (8, 3)
    bottom: np.ndarray           # (4, 3) bottom-face corners (σ = b_k)
    bottom_xy: np.ndarray        # CCW (4, 2)
    top_xy: np.ndarray           # CCW (4, 2)
    box: object                  # deposition_geometry Box
    bead: object                 # deposition_geometry BeadSegment

    def to_json(self):
        return {'layer_index': self.layer_index, 'patch': self.patch,
                'centre_start': _vec(self.centre[0]), 'centre_end': _vec(self.centre[1]),
                'top_start': _vec(self.top[0]), 'top_end': _vec(self.top[1]),
                'tcp_start': _vec(self.tcp[0]), 'tcp_end': _vec(self.tcp[1]),
                'tangent': _vec(self.frame[:, 0]), 'across': _vec(self.frame[:, 1]),
                'normal': _vec(self.frame[:, 2]), 'length_mm': self.length_mm,
                'param_length_mm': self.param_length_mm,
                'bead_height_normal_mm': self.height_n_mm,
                'slab_thickness_mm': self.slab.thickness, 'width_mm': self.width_mm}


def _strip(profile, j):
    m = profile.patch_count
    lo = -math.inf if j == 0 else profile.knots[j]
    hi = math.inf if j == m - 1 else profile.knots[j + 1]
    return lo, hi


def bead_geometry(profile, slab, patch, a_xy, b_xy, width_mm, clearance_mm, operation_id,
                  layer_id):
    """Prism of one piece (exact lift onto the mid-slab surface of patch ``patch``)."""
    d = profile.direction
    knot, value, slope = profile.knots[patch], profile.values[patch], profile.slopes[patch]
    pts = []
    for x, y in (a_xy, b_xy):
        u = x * d[0] + y * d[1]
        pts.append((x, y, value + slope * (u - knot) + slab.centre))
    centre = np.array(pts, dtype=float)
    length = float(np.linalg.norm(centre[1] - centre[0]))
    if not math.isfinite(length) or length <= 0.0:
        raise DepositionError('INVALID_INPUT', reason='degenerate piece')
    sec = math.sqrt(1.0 + slope * slope)
    normal = np.array(profile.normal(patch), dtype=float)
    tangent = (centre[1] - centre[0]) / length
    across = np.cross(normal, tangent)
    across /= np.linalg.norm(across)
    nu_lo, nu_hi = (slab.lower - slab.centre) / sec, (slab.upper - slab.centre) / sec
    top = centre + nu_hi * normal
    tcp = top + clearance_mm * normal
    height = nu_hi - nu_lo
    bead = _geometry.BeadSegment(operation_id, layer_id, tuple(top[0]), tuple(top[1]),
                                 tuple(normal), width_mm, height)
    box = bead.box()
    corners = box.center + (_SIGNS * box.half) @ box.axes.T
    half_w = 0.5 * width_mm
    quads = [np.array([centre[0] - half_w * across + nu * normal,
                       centre[1] - half_w * across + nu * normal,
                       centre[1] + half_w * across + nu * normal,
                       centre[0] + half_w * across + nu * normal]) for nu in (nu_lo, nu_hi)]
    frame = np.column_stack((tangent, across, normal))
    return BeadGeometry(slab.index, patch, slab, centre, top, tcp, frame, length,
                        float(math.hypot(b_xy[0] - a_xy[0], b_xy[1] - a_xy[1])), height,
                        float(width_mm), corners, quads[0], _hull(quads[0][:, :2]),
                        _hull(quads[1][:, :2]), box, bead)


def split_at_knots(profile, pairs):
    """Pieces (a, b, patch, segment index) and the knot index at each internal cut."""
    interior = profile.knots[1:-1]
    d = profile.direction
    pieces = []
    for index, (p, q) in enumerate(pairs):
        up, uq = p[0] * d[0] + p[1] * d[1], q[0] * d[0] + q[1] * d[1]
        if up == uq and up in interior:
            pieces.append((p, q, None, index))                  # on a knot line
            continue
        lo, hi = min(up, uq), max(up, uq)
        ts = sorted((k - up) / (uq - up) for k in interior if lo < k < hi)
        points = [p] + [(p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])) for t in ts] + [q]
        for a, b in zip(points, points[1:]):
            if a == b:
                continue
            um = (a[0] + b[0]) * 0.5 * d[0] + (a[1] + b[1]) * 0.5 * d[1]
            patch = int(np.searchsorted(np.asarray(interior), um, side='right'))
            pieces.append((a, b, patch, index))
    return pieces


# ---------------------------------------------------------------------------------------------
# Chronological evaluation
# ---------------------------------------------------------------------------------------------

class _History:
    """Committed material only: declared prior beads, then accepted plan beads."""

    def __init__(self, policy, bases):
        self.margin = float(policy.numeric_margin_mm)
        self.policy = policy
        self.index = MaterialSpatialIndex((), policy.cell_size_mm)      # append-only (M16B)
        self.beads = {}
        self.top_faces = {}                                            # (patch, level) → list
        self.bases = tuple(bases)
        self.committed = []

    def commit(self, op_id, geom, kind):
        volume = Aabb.from_points(geom.corners).expanded(self.margin)
        self.index.add(MaterialCell(volume, op_id))
        self.beads[op_id] = geom
        poly = geom.top_xy
        self.top_faces.setdefault((geom.patch, geom.slab.index + 1), []).append(
            (op_id, poly, poly.min(axis=0), poly.max(axis=0)))
        self.committed.append({'operation_id': op_id, 'kind': kind,
                               'layer_index': geom.layer_index, 'patch': geom.patch})

    def _candidates(self, points):
        volume = Aabb.from_points(points).expanded(self.margin)
        found = [cell for cell in self.index.query(volume) if volume.overlaps(cell.volume)]
        if len(found) > self.policy.max_candidates:
            return None
        return found

    # --- material ---------------------------------------------------------------------------
    def material(self, geom, exempt):
        cells = self._candidates(geom.corners)
        if cells is None:
            return {'status': UNRESOLVED, 'reason': 'BUDGET_EXHAUSTED'}
        touches, joints = 0, []
        for cell in cells:
            prior = self.beads[cell.label]
            result = _sat(geom.corners, prior.corners, _box_axes(geom.box.axes, prior.box.axes),
                          self.margin)
            if result == 'OVERLAP':
                if cell.label in exempt:
                    joints.append(cell.label)
                    continue
                return {'status': REJECTED, 'reason': 'MATERIAL_CONFLICT',
                        'with': cell.label, 'candidates': len(cells)}
            touches += result == 'TOUCH'
        return {'status': ACCEPTED, 'reason': 'NO_INTERIOR_OVERLAP', 'candidates': len(cells),
                'touching': touches, 'joint_overlap_exempt': joints}

    # --- support ----------------------------------------------------------------------------
    def support(self, geom, profile):
        j, k, margin = geom.patch, geom.layer_index, self.margin
        slope = profile.slopes[j]
        bottom = geom.bottom_xy
        lo, hi = bottom.min(axis=0), bottom.max(axis=0)
        bottom_z = geom.bottom[:, 2]
        # base penetration (any layer): bottom corners below a declared support face
        for base in self.bases:
            x0, y0, x1, y1 = base.bounds_xy_mm
            for corner in geom.corners:
                if (x0 < corner[0] < x1 and y0 < corner[1] < y1
                        and corner[2] < base.z_mm - margin):
                    return {'status': REJECTED, 'reason': 'BASE_PENETRATION',
                            'base': base.source_id, 'depth_mm': base.z_mm - float(corner[2])}
        candidates = []
        for op_id, poly, plo, phi in self.top_faces.get((j, k), ()):
            if np.all(plo <= hi + margin) and np.all(lo <= phi + margin):
                candidates.append(('BEAD', op_id, poly))
        plane_z = profile.values[j] + geom.slab.lower if slope == 0.0 else None
        for base in self.bases:
            if plane_z is not None and abs(plane_z - base.z_mm) <= margin:
                x0, y0, x1, y1 = base.bounds_xy_mm
                candidates.append(('BASE', base.source_id,
                                   np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], float)))
        area = _area(bottom)
        if not candidates:
            if k == 0 and slope != 0.0:
                gaps = [float(bottom_z.min() - b.z_mm) for b in self.bases]
                return {'status': UNRESOLVED, 'reason': 'NONPLANAR_FIRST_LAYER',
                        'detail': 'sloped bottom face; a flat bed supports at most a line',
                        'min_gap_to_bases_mm': gaps}
            if k == 0 and not self.bases:
                return {'status': UNRESOLVED, 'reason': 'NO_DECLARED_BED'}
            reason = 'GAP_ABOVE_BASE' if k == 0 else 'NO_PRIOR_MATERIAL_BELOW'
            return {'status': REJECTED, 'reason': reason, 'covered_fraction': 0.0,
                    'witness_xy': _vec(bottom.mean(axis=0))}
        pieces = [bottom]
        for _, _, poly in candidates:
            pieces = [part for piece in pieces for part in _subtract(piece, poly)]
            if len(pieces) > self.policy.max_support_pieces:
                return {'status': UNRESOLVED, 'reason': 'BUDGET_EXHAUSTED',
                        'support_pieces': len(pieces)}
            if not pieces:
                break
        wide = [p for p in pieces if _width(p) > margin]
        sources = sorted({(kind, ident) for kind, ident, _ in candidates})
        residual = math.fsum(_area(p) for p in pieces)
        out = {'candidates': [list(s) for s in sources], 'bottom_area_xy_mm2': area,
               'residual_area_xy_mm2': residual,
               'covered_fraction': max(0.0, 1.0 - residual / area) if area > 0 else None}
        if not wide:
            return {**out, 'status': ACCEPTED,
                    'reason': 'FULL_COVER' if not pieces else 'FULL_COVER_WITHIN_MARGIN'}
        largest = max(wide, key=_area)
        witness = largest.mean(axis=0)
        if _outside_all(witness, [poly for _, _, poly in candidates]):
            unsupported = math.fsum(_area(p) for p in wide)
            return {**out, 'status': REJECTED, 'reason': 'PARTIAL_SUPPORT',
                    'unsupported_area_xy_mm2': unsupported,
                    'unsupported_area_plane_mm2': unsupported * math.sqrt(1 + slope * slope),
                    'witness_xy': _vec(witness)}
        return {**out, 'status': UNRESOLVED, 'reason': 'COVER_WITNESS_UNVERIFIED'}

    # --- tip --------------------------------------------------------------------------------
    def tip(self, geom, clearance):
        a, b = geom.tcp
        for base in self.bases:
            x0, y0, x1, y1 = base.bounds_xy_mm
            for p in (a, b):
                if x0 < p[0] < x1 and y0 < p[1] < y1 and p[2] < base.z_mm - self.margin:
                    return {'status': REJECTED, 'reason': 'TIP_PENETRATION',
                            'with': base.source_id, 'witness': _vec(p)}
        cells = self._candidates(np.vstack([a, b]))
        if cells is None:
            return {'status': UNRESOLVED, 'reason': 'BUDGET_EXHAUSTED'}
        contact = []
        for cell in cells:
            box = self.beads[cell.label].box
            inside = _clip_segment_box(a, b, box, -self.margin)
            if inside is not None:
                t = 0.5 * (inside[0] + inside[1])
                return {'status': REJECTED, 'reason': 'TIP_PENETRATION', 'with': cell.label,
                        'witness': _vec(a + t * (b - a))}
            if _clip_segment_box(a, b, box, self.margin) is not None:
                contact.append(cell.label)
        if contact or clearance <= self.margin:
            return {'status': ACCEPTED, 'reason': 'DEPOSITION_CONTACT',
                    'own_bead_top': clearance <= self.margin, 'prior_contact': contact,
                    'head_bodies': NOT_EVALUATED}
        return {'status': ACCEPTED, 'reason': 'TIP_CLEAR', 'head_bodies': NOT_EVALUATED}


def _region_arrays(layer):
    if layer.status != m18.VALID or not layer.contours:
        return None
    a = np.vstack([c.xy for c in layer.contours])
    b = np.vstack([np.roll(c.xy, -1, axis=0) for c in layer.contours])
    return a, b


def _region_check(geom, region, margin):
    if region is None:
        return {'status': UNRESOLVED, 'reason': 'LAYER_NOT_VALID'}
    hull = _hull(geom.corners[:, :2])
    inset = _inset(hull, margin)
    if len(inset) < 3 or _area(inset) <= 0.0:
        return {'status': UNRESOLVED, 'reason': 'DEGENERATE_FOOTPRINT'}
    a, b = region
    hits = _segments_hit_convex(a, b, inset)
    if np.any(hits):
        edge = int(np.flatnonzero(hits)[0])
        return {'status': REJECTED, 'reason': 'REGION_BOUNDARY_CROSSES_BEAD',
                'edges': int(np.count_nonzero(hits)), 'first_edge': [_vec(a[edge]), _vec(b[edge])]}
    centroid = inset.mean(axis=0)
    if _inside_even_odd(centroid, a, b):
        return {'status': ACCEPTED, 'reason': 'CONTAINED', 'hull_area_xy_mm2': _area(hull)}
    return {'status': REJECTED, 'reason': 'BEAD_OUTSIDE_REGION', 'witness_xy': _vec(centroid)}


def _slab_check(profile, geom, margin):
    lo, hi = _strip(profile, geom.patch)
    u = geom.corners[:, :2] @ np.asarray(profile.direction)
    excursion = max(0.0, float(lo - u.min()), float(u.max() - hi))
    if excursion <= margin:
        return {'status': ACCEPTED, 'reason': 'IN_PATCH_STRIP', 'strip_excursion_mm': excursion,
                'normal_thickness_mm': geom.height_n_mm,
                'analytic_normal_thickness_mm': geom.slab.thickness
                / math.sqrt(1 + profile.slopes[geom.patch] ** 2)}
    return {'status': UNRESOLVED, 'reason': 'KNOT_CROSSING_UNRESOLVED',
            'strip_excursion_mm': excursion}


@dataclass
class DepositionModel:
    identity: dict
    plan_id: str
    slabs: tuple
    operations: list
    committed: list
    summary: dict
    content_sha256: str
    # EXFIX-01: profile of the M18 sequence (its tilt limit is already in sequence_id, so
    # this provenance stays outside the hashed identity; M20 checks it against its engine).
    machine_identity: dict = field(default_factory=dict)

    def to_json(self, geometry=True):
        ops = self.operations if geometry else [
            {k: v for k, v in op.items() if k not in ('geometry', 'checks')}
            for op in self.operations]
        return {'kernel': KERNEL_VERSION, 'plan_id': self.plan_id, 'identity': self.identity,
                'slabs': [s.to_json() for s in self.slabs], 'operations': ops,
                'committed': self.committed, 'summary': self.summary,
                'content_sha256': self.content_sha256,
                'machine_identity': self.machine_identity}


def plan_identity(sequence, process_params, paths, bases, prior_paths, policy):
    profile = sequence.profile
    return {'kernel': KERNEL_VERSION, 'sequence_id': sequence.sequence_id,
            'mesh_sha256': sequence.mesh_sha256, 'field_id': profile.identity(),
            'field': profile.canonical(), 'schedule': sequence.schedule,
            'spacing_mm': float(sequence.spacing_mm).hex(),
            'process': process_params.to_json(), 'policy': policy.to_json(),
            'paths': [p.to_json() for p in paths],
            'prior_paths': [p.to_json() for p in prior_paths],
            'bases': [b.to_json() for b in bases],
            'conventions': {'centreline': CENTRELINE, 'tcp': TCP_CONVENTION,
                            'frame': 'model frame (mesh mm, +Z up)'}}


def evaluate_plan(sequence, mesh, process_params, paths, *, bases=(), prior_paths=(),
                  policy=None):
    """Chronological deposition model of explicit paths on M18 layers (see module doc)."""
    policy = DepositionPolicy() if policy is None else policy
    if not isinstance(policy, DepositionPolicy) or policy.problems():
        raise DepositionError('INVALID_PARAMETER', policy=getattr(policy, 'problems',
                                                                  lambda: 'type')())
    slabs = slab_table(sequence)
    md = mesh if isinstance(mesh, m18.rps.MeshData) else m18.rps.prepare_mesh(mesh)
    if md.representation_sha256 != sequence.mesh_sha256:
        raise DepositionError('MODEL_IDENTITY_MISMATCH', expected=sequence.mesh_sha256,
                              actual=md.representation_sha256)
    if not isinstance(process_params, _process.ProcessParams):
        raise DepositionError('INVALID_PROCESS', reason='ProcessParams required')
    invalid = process_params.invalid_parameters()
    if invalid:
        raise DepositionError('INVALID_PROCESS', invalid=list(invalid))
    if process_params.layer_height_mm != sequence.spacing_mm:
        raise DepositionError('PROCESS_SPACING_MISMATCH',
                              layer_height_mm=process_params.layer_height_mm,
                              spacing_mm=sequence.spacing_mm)
    bases = tuple(bases)
    if any(not isinstance(b, _process.FlatSupport) for b in bases):
        raise DepositionError('INVALID_INPUT', reason='bases must be FlatSupport')
    paths, prior_paths = tuple(paths), tuple(prior_paths)
    ids = [p.path_id for p in prior_paths + paths if isinstance(p, PathInput)]
    if len(ids) != len(prior_paths) + len(paths) or len(set(ids)) != len(ids):
        raise DepositionError('INVALID_INPUT', reason='unique PathInput objects required')
    profile = sequence.profile
    width = float(process_params.extrusion_width_mm)
    clearance = float(process_params.tip_clearance_mm)
    sections = m06.CrossSectionCache(policy.cross_section_model, width,
                                     float(process_params.filament_diameter_mm))
    prepared = [(p, *p.validated(len(slabs))) for p in prior_paths + paths]
    total = sum(len(split_at_knots(profile, pairs)) for _, _, pairs in prepared)
    if total > policy.max_operations:
        raise DepositionError('BUDGET_EXHAUSTED', resource='operations',
                              limit=policy.max_operations, requested=total)
    identity = plan_identity(sequence, process_params, paths, bases, prior_paths, policy)
    plan_id = 'npd-' + mesh_identity.context_sha256(sequence.mesh_sha256, parameters=identity)
    history = _History(policy, bases)
    regions = {}
    margin = history.margin
    ops = []
    e = volume = 0.0
    max_layer = -1
    prev_tcp = None
    from core.machine import orientation_interpolation as m15          # diagnostics only

    def add(op):
        op['op_index'] = len(ops)
        op['operation_id'] = f'{plan_id[:20]}-{len(ops):06d}'
        ops.append(op)
        return op

    for position, (path, points, pairs) in enumerate(prepared):
        declared = position < len(prior_paths)
        k = path.layer_index
        layer = sequence.layers[k]
        if k not in regions:
            regions[k] = _region_arrays(layer)
        pieces = split_at_knots(profile, pairs)
        chain = []                       # per piece: operation id if committed, else None
        first_tcp = None
        order_flag = None
        if not declared:
            if k < max_layer:
                order_flag = 'LAYER_ORDER_DECREASES'
            max_layer = max(max_layer, k)
        previous_patch = None
        for p_index, (a, b, patch, seg) in enumerate(pieces):
            base = {'path_id': path.path_id, 'piece_index': p_index, 'segment_index': seg,
                    'layer_index': k, 'patch': patch, 'declared_prior': declared}
            if patch is not None and previous_patch is not None and patch != previous_patch:
                jump = math.degrees(m15.angular_distance(profile.normal(previous_patch),
                                                         profile.normal(patch)))
                if not declared:
                    add({**base, 'op': 'KNOT_TRANSITION', 'status': UNRESOLVED,
                         'reason': 'TRANSITION_UNVALIDATED', 'from_patch': previous_patch,
                         'to_patch': patch, 'normal_jump_deg': jump, 'at_xy': list(a),
                         'delta_e_mm': 0.0, 'e_start_mm': e, 'e_end_mm': e,
                         'motion': NOT_EVALUATED})
            previous_patch = patch
            geom = reason = None
            if patch is None:
                reason = 'PATH_ON_KNOT_LINE'
            else:
                try:
                    geom = bead_geometry(profile, slabs[k], patch, a, b, width, clearance,
                                         f'{path.path_id}#{p_index}', layer.layer_id)
                except ValueError as exc:                 # BeadSegment / degenerate piece
                    reason = 'DEGENERATE_PIECE'
                    base['detail'] = str(exc)[:160]
            if geom is None:
                if declared:
                    raise DepositionError('INVALID_PRIOR', path=path.path_id, reason=reason)
                add({**base, 'op': 'EXTRUDE', 'status': UNRESOLVED, 'reasons': [reason],
                     'delta_e_mm': 0.0, 'e_start_mm': e, 'e_end_mm': e})
                chain.append(None)
                continue
            if declared:
                slab_ok = _slab_check(profile, geom, margin)
                if slab_ok['status'] != ACCEPTED:
                    raise DepositionError('INVALID_PRIOR', path=path.path_id,
                                          reason=slab_ok['reason'])
                history.commit(f'prior-{path.path_id}-{p_index}', geom, 'DECLARED_PRIOR')
                continue
            if first_tcp is None:
                first_tcp = geom.tcp[0]
                if prev_tcp is not None:
                    add({'op': 'TRAVEL', 'path_id': path.path_id, 'layer_index': k,
                         'from_tcp': _vec(prev_tcp), 'to_tcp': _vec(first_tcp),
                         'length_mm': float(np.linalg.norm(first_tcp - prev_tcp)),
                         'status': NOT_EVALUATED, 'reason': 'MOTION_AND_COLLISION_M20',
                         'delta_e_mm': 0.0, 'volume_mm3': 0.0, 'e_start_mm': e, 'e_end_mm': e})
            checks = {'slab': _slab_check(profile, geom, margin),
                      'region': _region_check(geom, regions[k], margin)}
            try:
                section = sections.section(geom.height_n_mm)
                bead_volume = section.volume_mm3(geom.length_mm)
                bead_e = section.filament_mm(geom.length_mm)
                checks['cross_section'] = {'status': ACCEPTED, 'reason': 'M06',
                                           **section.to_json()}
            except m06.ExtrusionModelError as exc:
                section, bead_volume, bead_e = None, None, None
                checks['cross_section'] = {'status': UNRESOLVED, 'reason': exc.code,
                                           'diagnostics': exc.diagnostics}
            exempt = {chain[-1]} if chain and chain[-1] else set()       # shared joint only
            if path.closed and p_index == len(pieces) - 1 and chain and chain[0]:
                exempt.add(chain[0])
            checks['material'] = history.material(geom, exempt)
            checks['support'] = history.support(geom, profile)
            checks['tip'] = history.tip(geom, clearance)
            statuses = [c['status'] for c in checks.values()]
            status = (ACCEPTED if all(s == ACCEPTED for s in statuses) else
                      REJECTED if REJECTED in statuses else UNRESOLVED)
            reasons = [f"{name}:{c['reason']}" for name, c in checks.items()
                       if c['status'] != ACCEPTED]
            op = add({**base, 'op': 'EXTRUDE', 'status': status, 'reasons': reasons,
                      'order_flag': order_flag, 'geometry': geom.to_json(), 'checks': checks,
                      'area_mm2': None if section is None else section.bead_area_mm2,
                      'volume_mm3': bead_volume, 'planned_delta_e_mm': bead_e,
                      'e_start_mm': e})
            chain.append(op['operation_id'] if status == ACCEPTED else None)
            if status == ACCEPTED:
                history.commit(op['operation_id'], geom, 'ACCEPTED')
                e += bead_e
                volume += bead_volume
            op['delta_e_mm'] = bead_e if status == ACCEPTED else 0.0
            op['e_end_mm'] = e
            prev_tcp = geom.tcp[1]
        closing = (pieces[-1][2], pieces[0][2])
        if (not declared and path.closed and None not in closing
                and closing[0] != closing[1]):                # closure point on a knot
            add({'path_id': path.path_id, 'piece_index': len(pieces), 'segment_index': None,
                 'layer_index': k, 'patch': closing[1], 'declared_prior': False,
                 'op': 'KNOT_TRANSITION', 'status': UNRESOLVED,
                 'reason': 'TRANSITION_UNVALIDATED', 'from_patch': closing[0],
                 'to_patch': closing[1], 'normal_jump_deg': math.degrees(m15.angular_distance(
                     profile.normal(closing[0]), profile.normal(closing[1]))),
                 'at_xy': list(pieces[0][0]), 'delta_e_mm': 0.0, 'e_start_mm': e,
                 'e_end_mm': e, 'motion': NOT_EVALUATED})
        if not declared and first_tcp is not None and path.closed:
            prev_tcp = first_tcp
    summary = _summary(ops, e, volume, history)
    body = {'identity': identity, 'operations': ops}
    model = DepositionModel(identity, plan_id, slabs, ops, history.committed, summary,
                            _sha(body),
                            dict(getattr(sequence, 'machine_identity', None) or {}))
    assert not any(label in str(summary['plan_status']) for label in FORBIDDEN_LABELS)
    return model


def _summary(ops, e, volume, history):
    extrude = [op for op in ops if op['op'] == 'EXTRUDE']
    count = {s: sum(1 for op in extrude if op['status'] == s)
             for s in (ACCEPTED, REJECTED, UNRESOLVED)}
    axes = {}
    for op in extrude:
        for name, check in op.get('checks', {}).items():
            row = axes.setdefault(name, {})
            key = f"{check['status']}:{check['reason']}"
            row[key] = row.get(key, 0) + 1
    transitions = [op for op in ops if op['op'] == 'KNOT_TRANSITION']
    order = [op['operation_id'] for op in extrude if op.get('order_flag')]
    blocking = next((op for op in ops if op['op'] in ('EXTRUDE', 'KNOT_TRANSITION')
                     and op['status'] != ACCEPTED), None)
    complete = extrude and count[ACCEPTED] == len(extrude) and not transitions and not order
    status = ('MODEL_ACCEPTED' if complete else
              'PARTIAL' if count[ACCEPTED] else 'UNRESOLVED')
    return {'plan_status': status, 'extrude_operations': len(extrude), 'by_status': count,
            'by_check': axes, 'knot_transitions_blocked': len(transitions),
            'travel_operations': sum(1 for op in ops if op['op'] == 'TRAVEL'),
            'layer_order_violations': order,
            'first_blocking_operation': None if blocking is None else {
                'operation_id': blocking['operation_id'], 'op': blocking['op'],
                'reasons': blocking.get('reasons') or [blocking.get('reason')]},
            'committed_beads': len(history.committed),
            'committed_volume_mm3': volume, 'committed_e_mm': e,
            'travel_e_mm': 0.0, 'motion': NOT_EVALUATED + ' (M20)',
            'head_and_machine_collision': NOT_EVALUATED, 'gcode': 'NOT_PRODUCED',
            'physical_status': PHYSICAL_STATUS}


# ---------------------------------------------------------------------------------------------
# Real-STL adapter (opt-in): conservative section inset paths
# ---------------------------------------------------------------------------------------------

def section_inset_paths(sequence, layer_indices, width_mm, *, slabs=None):
    """Closed paths = M10 inset of each section region by r_k = √((w/2)² + (h_k/2)²).

    Every bead point is within XY distance r_k of its centreline segment (projection is
    1-Lipschitz, |β b + ν n| ≤ r_k), so an inset of r_k targets a contained prism; the
    evaluator still checks containment independently. Paths are not a perimeter claim."""
    from . import perimeter_offset as m10                              # M10 kernel
    slabs = slab_table(sequence) if slabs is None else slabs
    tolerance = sequence.tolerances['weld_mm']
    paths, report = [], []
    for k in layer_indices:
        layer = sequence.layers[k]
        inset = math.hypot(0.5 * width_mm, 0.5 * slabs[k].thickness)
        row = {'layer_index': k, 'layer_status': layer.status, 'inset_mm': inset,
               'policy': INSET_POLICY}
        if layer.status != m18.VALID:
            report.append({**row, 'status': UNRESOLVED, 'reason': 'LAYER_NOT_VALID'})
            continue
        stats = {}
        try:
            rings = m10.offset_rings([c.xy for c in layer.contours], inset, tolerance,
                                     stats=stats)
        except ValueError as exc:
            report.append({**row, 'status': UNRESOLVED, 'reason': 'INSET_UNRESOLVED',
                           'detail': str(exc)[:200]})
            continue
        for i, ring in enumerate(rings):
            paths.append(PathInput(f'L{k:03d}-R{i:03d}', k,
                                   tuple(map(tuple, np.asarray(ring)[:-1].tolist())), True))
        report.append({**row, 'status': 'PATHS', 'rings': len(rings),
                       'dropped_rings': stats.get('dropped_rings'),
                       'collapsed_islands': stats.get('collapsed_islands')})
    return paths, report


def contract():
    return {
        'kernel': KERNEL_VERSION, 'path_policy': PATH_POLICY,
        'source': 'M18 NONPLANAR_HEIGHT_FIELD_V1 sequence with the M01_MID_SLAB schedule',
        'frame': 'model frame (mesh mm, +Z up); translation-only placement leaves t, b, n',
        'slab': 'b_k = s_min + k*ds, b_K = s_max; h_k = b_(k+1) - b_k (partial last slab); '
                'centre s_k = M18 offset; centre spacing (h_k + h_(k+1))/2',
        'normal_thickness': 'h_n = h_k / sqrt(1 + m_j^2) inside patch j only',
        'nearest_surface_distance': 'M18 distance_to_surface; differs near a valley knot',
        'bead': 'rectangular prism, centreline mid-slab, height h_n along n_j, width w '
                'along b = n x t; top = centre + nu_hi n; TCP = top + tip_clearance n',
        'material': 'M06 CrossSection(h = h_n): V = A*L (3D length), dE = V / A_filament; '
                    'travel and transitions dE = 0; M12 not used (constant integrand)',
        'checks': {'slab': SLAB_RULE, 'region': REGION_RULE, 'material': MATERIAL_RULE,
                   'support': SUPPORT_RULE, 'tip': TIP_RULE},
        'chronology': 'one persistent history; only ACCEPTED beads commit material and E',
        'knots': 'mandatory piece boundaries; one-sided normals; transitions UNVALIDATED '
                 '(block whole-path acceptance); no smoothing, lift, rotation or travel',
        'not_provided': ['surface perimeter / infill generation', 'continuous transitions',
                         'machine motion, reachability, head / nozzle-body collision (M20)',
                         'STL deviation inside a slab (staircase)', 'G-code',
                         'live PATH-BRIDGE wiring (planar-only API, one normal per layer)',
                         'EXTRUSION-SYNC-01 / PATH-REVALIDATE-01'],
        'physical_status': PHYSICAL_STATUS}
