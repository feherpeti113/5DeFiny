"""TASK-MATH-18 – nonplanar (curved) reference layers of the unchanged STL.

Kernel ``NONPLANAR_HEIGHT_FIELD_V1``. Opt-in and standalone: the planar slicer, the
VIS-01/VIS-03 plane system, the SliceCache (M04), PATH-BRIDGE and every default are
unchanged, and no live caller is connected (integration PLANNED). Nothing here moves a
machine, emits extrusion, travel or G-code, or claims printability; physical status is
NOT_QUALIFIED.

Surface family (``PIECEWISE_AFFINE_PROFILE_FIELD_V1``)
------------------------------------------------------
Model frame = the mesh coordinates (mm, +Z up), never shifted or warped. A layer k is the
height-field surface

    S_k = { (x, y, z) : z = φ(u) + s_k },     u = d · (x, y),  |d| = 1,

with φ continuous and piecewise affine in the profile coordinate u: knots
u_0 < u_1 < … < u_m and values Z_j = φ(u_j); patch j (0 ≤ j < m) is the strip
u_j ≤ u ≤ u_(j+1) where φ(u) = Z_j + m_j (u − u_j), m_j = (Z_(j+1) − Z_j)/(u_(j+1) − u_j).
The first and last patch extend affinely to ±∞, so the field is defined on all of R².
Patch boundaries are the explicit straight knot lines u = u_j (1 ≤ j < m); inside a patch
the surface is a plane, across a knot line the normal is DISCONTINUOUS (reported, never
smoothed). Upward unit normal of patch j: n_j = (−m_j d, 1)/√(1 + m_j²); in the
TASK-MATH-15 slope form g_j = −∇φ = −m_j d. ``build_sequence`` refuses a field whose
patch tilt atan|m_j| exceeds the profile maximum (config-v1.2: 30°, VIS-01 slack 1e-9°;
TILT_ABOVE_LIMIT). m = 1 is a single (tilted or flat)
plane: the analytic reduction to VIS-03 S0 / S1. A layer is NONPLANAR when its section
crosses a knot line (normal varies WITHIN the layer); a tilted planar layer (S1) or a
curved path on a plane is not.

A smooth profile is never intersected directly: ``ProfileField.from_bezier_profile``
replaces it by the certified chord interpolant of TASK-MATH-13 (Bézier hodograph bound,
exact rational test), and the reported vertical deviation bound
|φ_smooth(u) − φ(u)| ≤ ε·√(1 + L²) (ε = M13 two-sided bound, L = max chord slope, exact)
is PROVEN on the knot interval [u_0, u_m] only. A faceted field is a nonplanar
approximation, not an exact smooth surface.

Section (exact linear intersection on a refined mesh)
-----------------------------------------------------
1. Refinement (independent of s): every mesh edge whose endpoints lie strictly on both
   sides of an interior knot line is split there (one node per (edge, knot), computed
   from the canonically ordered edge, so both faces share it); every face is clipped to
   the strips into convex pieces (the face's boundary nodes that belong to the strip, in
   cyclic order). Nodes exactly on a knot belong to both strips; a vertical face lying in
   a knot plane is owned by the upper strip only; pieces with < 3 nodes are empty. On a
   piece the field is one affine function, so h = z − φ is affine on it. A closed
   2-manifold mesh (every edge in exactly two faces, else UNSUPPORTED_MESH) gives a
   refined mesh whose every piece edge is shared by exactly two pieces (checked).
2. Layer s: g = h − s per node (one value per node: knot nodes use Z_j exactly). Sign
   rule g ≥ 0 ↔ positive (symbolic perturbation s → s − 0), so no node is "on" the
   surface. A piece with mixed signs has exactly two cut boundary edges (otherwise
   NONAFFINE_SIGN_PATTERN); the cut point of a refined edge is computed once from its
   coordinate-ordered endpoints a < b as P_a + t (P_b − P_a), t = g_a/(g_a − g_b) (the
   VIS-01 ``slice_mesh`` formula; t = 1 returns P_b itself). No nonlinear intersection
   is ever inferred from end signs: every cut is a zero of an affine function. A change
   of patch between consecutive segments must happen at a knot point
   (PATCH_CHANGE_OFF_KNOT otherwise).
3. Segments are chained by cut-edge identity (each cut edge has degree 2, else
   OPEN_OR_BRANCHED). Every maximal run of consecutive points with XY distance ≤ the
   weld tolerance (exact duplicates included) collapses to ONE point: the knot point of
   the run (mandatory; two different knots in one run: MANDATORY_CORNERS_COINCIDE), else
   the lexicographically smallest (x, y, z) – independent of the loop start and
   direction. Exact / near merges and the largest move are counted. A loop that
   collapses below three points is TANGENT_LOOP.
4. Degeneracies (tolerance τ_g = 0.1·τ): a piece with every |g| ≤ τ_g is COINCIDENT_FACE;
   a near-zero node whose incident pieces have non-zero nodes of one sign only is
   TANGENT_POINT; a near-zero piece edge whose two pieces lie on the same side is
   TANGENT_EDGE. Each makes the layer UNRESOLVED (no geometry is returned as valid). A
   transversal crossing through a node / along an edge is kept and flagged.
5. Topology (M02): the height field projects injectively to XY, so the XY projection of a
   section is a planar arrangement; ``planar_contours.connect_segments`` validates it
   (closure, no branch, no self/mutual intersection, no duplicate or zero edge) and
   orients it (outer CCW, holes CW in parameter XY). The M05 even-odd region
   (``planar_infill.ScanRegion``) gives nesting depth, parent and island; M07
   (``seam_selection.select_layer_seams``, no cross-layer anchor) gives the canonical
   contour order and start vertex. Any failure → layer UNRESOLVED with diagnostics.
6. Lift: every ring vertex maps back to its exact computed 3D cut point (z from the mesh
   intersection, not re-evaluated); the patch of every segment is the emitting piece's.

Parameter space vs physical surface
-----------------------------------
XY (u, v) lengths and areas are PARAMETER quantities. Reported physical values: 3D
polyline length; surface area of the section region = Σ_j A_j √(1 + m_j²), A_j the exact
parameter area of the region inside strip j (Green: A_j = −Σ (v_a + v_b)/2 (u_b − u_a)
over the ring segments in patch j; knot lines have du = 0). Infill (M05 scanlines),
perimeter inset (M10), bead containment and support (M11B metric) are planar-parameter
constructions and are NOT lifted here (PLANNED).

Layer schedule, spacing and thickness
-------------------------------------
h(p) = z − φ ranges over [s_min, s_max] on the refined nodes (affine extremes are at
nodes). Default schedule ``M01_MID_SLAB``: TASK-MATH-01 ``_planar_layers(s_min, s_max, Δs)``
→ s_k = s_min + midpoint_k, vertical slab thickness h_k (last slab may be partial);
``EXPLICIT_OFFSETS`` accepts strictly increasing offsets (VIS-03 reproduction). Δs is a
VERTICAL level spacing, not a normal layer thickness: S_(k+1) = S_k + (s_(k+1) − s_k) e_z
never crosses S_k (vertical translate of a graph, PROVEN), and the Euclidean distance
t_n(p) = dist(p, S_(k+1)) of a point of S_k satisfies Δ·cos θ_max ≤ t_n ≤ Δ (Lipschitz
graph bound); inside a patch away from knots t_n = Δ cos θ_j, at a valley knot t_n = Δ.
t_n is computed exactly (2D point-to-polyline distance in the (u, z) profile plane) at
the contour vertices – a sample of the contour, not a contour-wide minimum.

Representation (AI-01)
----------------------
Centreline points of the layer REFERENCE MID-SURFACE (the planar slicer's slab mid-plane
convention, M01), kind ``SECTION_BOUNDARY`` (boundary of the material region on the
layer surface, not a perimeter path), per-segment upward patch normal, vertical slab
height h_k; width not applied; bead top / nozzle TCP (PATH-BRIDGE: bead top +
tip_clearance along the normal) NOT DEFINED – no deposition (M19 / EXTRUSION-SYNC-01).

Identity
--------
Separate from the planar SliceCache V2: ``layer_key`` = schema
``FIVEAXIS_NONPLANAR_LAYER_KEY_V1`` + algorithm + M03 mesh representation hash + exact
float64 bits of direction, knots, values, offset and tolerances. ``sequence_id`` binds
the mesh hash (M03 ``context_sha256``) to the field, schedule and tolerances. The layer
``content_sha256`` covers the emitted geometry only (points, patches, knot marks, depth;
not the representation-specific source face numbers), so it is independent of triangle
order, in-face rotation and winding (tested). There is no cache (PLANNED); the
refinement is reused across the layers of one sequence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import hashlib
import json
import math
import struct
import time
from typing import List, Optional

import numpy as np

from core import mesh_identity
from core.slicer import _planar_layers                      # TASK-MATH-01 slab schedule
from . import planar_contours as _contours                  # TASK-MATH-02 topology
from . import planar_infill as _region                      # TASK-MATH-05 even-odd region
from . import reference_plane_slicing as rps                # VIS-01 MeshData, plane system
from . import seam_selection as _seam                       # TASK-MATH-07 order + seam

ALGORITHM_VERSION = 'NONPLANAR_HEIGHT_FIELD_V1'
FIELD_VERSION = 'PIECEWISE_AFFINE_PROFILE_FIELD_V1'
KEY_SCHEMA = 'FIVEAXIS_NONPLANAR_LAYER_KEY_V1'
SCHEDULE_M01 = 'M01_MID_SLAB'
SCHEDULE_EXPLICIT = 'EXPLICIT_OFFSETS'
REFERENCE_SURFACE = 'MID_LAYER_CENTRELINE'
CONTOUR_KIND = 'SECTION_BOUNDARY'
TCP_CONVENTION = 'NOT_DEFINED (no deposition; M19 / EXTRUSION-SYNC-01)'
PHYSICAL_STATUS = 'NOT_QUALIFIED'

VALID = 'VALID'
EMPTY = 'EMPTY'
UNRESOLVED = 'UNRESOLVED'
NOT_EVALUATED = 'NOT_EVALUATED'

MAX_PATCHES = 64
DEFAULT_MAX_TILT_DEG = rps.DEFAULT_MAX_TILT_DEG      # config-v1.2 (historical constant)
# EXFIX-01: build_sequence takes its tilt limit and identity from the selected machine
# profile (machine_profiles.select_profile); these keys bind later stages to it.
MACHINE_IDENTITY_KEYS = ('machine_profile', 'profile_config_id', 'config_sha256',
                         'machine_fingerprint')
TILT_SLACK_DEG = 1e-9                                # VIS-01 usable-tilt slack
DEFAULT_MAX_LAYERS = 2000
HARD_LAYER_CAP = 5000
DEFAULT_MAX_NODES = 2_000_000
DEFAULT_MAX_LAYER_SEGMENTS = 500_000
UNIT_DIRECTION_TOL = 1e-12

_F8 = struct.Struct('<d')


class NonplanarError(ValueError):
    """Explicit refusal (invalid / unsupported input or exhausted budget); UNRESOLVED."""

    status = UNRESOLVED

    def __init__(self, code, **diagnostics):
        self.code = code
        self.diagnostics = {'code': code, 'status': UNRESOLVED, **diagnostics}
        super().__init__(f'{code}: {diagnostics}' if diagnostics else code)


def _finite(value):
    return (isinstance(value, (int, float, np.integer, np.floating))
            and not isinstance(value, (bool, np.bool_)) and math.isfinite(float(value)))


def _bits(values):
    return b''.join(_F8.pack(float(v)) for v in values)


def _float_up(value):
    """Smallest float ≥ the rational ``value``."""
    result = float(value)
    if Fraction(result) < value:
        result = math.nextafter(result, math.inf)
    return result


def _sqrt_up(value):
    """A float r with r² ≥ the non-negative rational ``value`` (exactly checked)."""
    r = math.sqrt(float(value))
    while Fraction(r) * Fraction(r) < value:
        r = math.nextafter(r, math.inf)
    return r


# ---------------------------------------------------------------------------------------------
# Field
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True, eq=False)
class ProfileField:
    """Continuous piecewise-affine height field φ(d·(x, y)); see the module contract."""

    direction: tuple
    knots: tuple
    values: tuple
    approximation: Optional[dict] = None

    def __post_init__(self):
        try:
            direction = tuple(float(c) for c in self.direction)
            knots = tuple(float(c) for c in self.knots)
            values = tuple(float(c) for c in self.values)
        except (TypeError, ValueError):
            raise NonplanarError('INVALID_FIELD', reason='non-numeric parameters') from None
        if len(direction) != 2 or not all(map(math.isfinite, direction)):
            raise NonplanarError('INVALID_FIELD', reason='direction must be two finite floats')
        norm2 = direction[0] * direction[0] + direction[1] * direction[1]
        if abs(norm2 - 1.0) > UNIT_DIRECTION_TOL:
            raise NonplanarError('INVALID_FIELD', reason='direction must be a unit vector',
                                 norm_squared=norm2)
        if not 2 <= len(knots) <= MAX_PATCHES + 1 or len(values) != len(knots):
            raise NonplanarError('INVALID_FIELD', reason='need 2 … MAX_PATCHES + 1 knots and '
                                 'one value per knot', knots=len(knots), values=len(values))
        if not all(map(math.isfinite, knots + values)):
            raise NonplanarError('INVALID_FIELD', reason='non-finite knot or value')
        if any(not a < b for a, b in zip(knots, knots[1:])):
            raise NonplanarError('INVALID_FIELD', reason='knots must be strictly increasing')
        slopes = tuple((values[j + 1] - values[j]) / (knots[j + 1] - knots[j])
                       for j in range(len(knots) - 1))
        if not all(map(math.isfinite, slopes)):
            raise NonplanarError('INVALID_FIELD', reason='slope overflow')
        object.__setattr__(self, 'direction', direction)
        object.__setattr__(self, 'knots', knots)
        object.__setattr__(self, 'values', values)
        object.__setattr__(self, 'slopes', slopes)

    # --- constructors ---------------------------------------------------------------------
    @classmethod
    def flat(cls):
        return cls((1.0, 0.0), (0.0, 1.0), (0.0, 0.0))

    @classmethod
    def from_reference_plane(cls, plane):
        """(field, offset) of a VIS-01 ``ReferencePlane``: n·(p − o) = 0 ⇔ z = φ(u) + o_z."""
        if not isinstance(plane, rps.ReferencePlane):
            raise NonplanarError('INVALID_FIELD', reason='a ReferencePlane is required')
        n = tuple(float(c) for c in plane.normal)
        o = tuple(float(c) for c in plane.origin)
        if plane.tilt_deg == 0.0:
            return cls.flat(), o[2]
        phi = math.radians(plane.azimuth_deg)
        d = (math.cos(phi), math.sin(phi))                  # the rps expression
        slope = -(n[0] * d[0] + n[1] * d[1]) / n[2]
        u0 = d[0] * o[0] + d[1] * o[1]
        return cls(d, (u0, u0 + 1.0), (0.0, slope)), o[2]

    @classmethod
    def from_bezier_profile(cls, control_uz, position_tol_mm, *, direction=(1.0, 0.0),
                            max_points=4096):
        """Certified chord interpolant (TASK-MATH-13) of a polynomial Bézier profile.

        ``control_uz`` = Bézier control points (u, z) with strictly increasing u (a graph);
        the knots are the M13 vertices. ``approximation`` records the M13 certificate
        and the PROVEN vertical bound ε·√(1 + L²) on [u_0, u_m].
        """
        from . import path_subdivision as m13
        try:
            control = tuple((float(u), float(z)) for u, z in control_uz)
        except (TypeError, ValueError):
            raise NonplanarError('INVALID_FIELD', reason='control points (u, z)') from None
        if any(not a[0] < b[0] for a, b in zip(control, control[1:])):
            raise NonplanarError('INVALID_FIELD', reason='control u must increase (graph)')
        span = m13.BezierSpan(tuple((u, 0.0, z) for u, z in control))
        try:
            result = m13.subdivide_span(span, position_tol_mm=position_tol_mm,
                                        max_points=int(max_points))
        except m13.SubdivisionError as exc:
            raise NonplanarError('APPROXIMATION_UNRESOLVED', m13=exc.diagnostics) from exc
        if result.status != m13.CERTIFIED:
            raise NonplanarError('APPROXIMATION_UNRESOLVED', m13_status=result.status)
        knots = tuple(p[0] for p in result.points)
        values = tuple(p[2] for p in result.points)
        if any(p[1] != 0.0 for p in result.points):
            raise NonplanarError('APPROXIMATION_UNRESOLVED', reason='profile left its plane')
        lipschitz2 = max((Fraction(b) - Fraction(a)) ** 2 / (Fraction(v) - Fraction(u)) ** 2
                         for u, v, a, b in zip(knots, knots[1:], values, values[1:]))
        eps = Fraction(result.max_error_bound_mm)
        vertical = _float_up(eps * Fraction(_sqrt_up(1 + lipschitz2)))
        approximation = {
            'source': f'BEZIER_DEGREE_{len(control) - 1}_PROFILE',
            'control_uz': [list(p) for p in control],
            'kernel': m13.KERNEL_VERSION, 'm13_status': result.status,
            'bound_sources': list(result.bound_sources),
            'assumptions': list(result.assumptions),
            'position_tol_mm': float(position_tol_mm),
            'parametric_bound_mm': result.max_error_bound_mm,
            'max_chord_slope': float(math.sqrt(lipschitz2)),
            'vertical_bound_mm': vertical,
            'vertical_bound_rule': 'eps * sqrt(1 + L^2), L = max chord slope (exact); '
                                   'PROVEN on [u_0, u_m] only',
            'domain_u': [knots[0], knots[-1]], 'points': len(knots)}
        return cls(direction, knots, values, approximation)

    # --- evaluation ------------------------------------------------------------------------
    @property
    def patch_count(self):
        return len(self.knots) - 1

    @property
    def interior(self):
        return np.array(self.knots[1:-1], dtype=float)

    def u_of(self, xy):
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        return xy[:, 0] * self.direction[0] + xy[:, 1] * self.direction[1]

    def v_of(self, xy):
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        return xy[:, 1] * self.direction[0] - xy[:, 0] * self.direction[1]

    def strip_of(self, u):
        """Patch index of profile coordinates (a knot belongs to its upper patch here)."""
        return np.searchsorted(self.interior, np.asarray(u, dtype=float), side='right')

    def value(self, u, patch=None):
        u = np.asarray(u, dtype=float)
        j = self.strip_of(u) if patch is None else np.asarray(patch)
        k = np.asarray(self.knots)[j]
        z = np.asarray(self.values)[j]
        m = np.asarray(self.slopes)[j]
        return z + m * (u - k)

    def evaluate(self, xy):
        """φ at XY points (measurement helper)."""
        return self.value(self.u_of(xy))

    def gradient(self, patch):
        m = self.slopes[patch]
        return (m * self.direction[0], m * self.direction[1])

    def normal(self, patch):
        gx, gy = self.gradient(patch)
        n = np.array([-gx, -gy, 1.0])
        return n / np.linalg.norm(n)

    def slope_g(self, patch):
        """TASK-MATH-15 slope form g = (n_x, n_y)/n_z = −∇φ."""
        gx, gy = self.gradient(patch)
        return np.array([-gx, -gy])

    def tilt_deg(self, patch):
        return math.degrees(math.atan(abs(self.slopes[patch])))

    @property
    def max_tilt_deg(self):
        return max(self.tilt_deg(j) for j in range(self.patch_count))

    def continuity_defect(self):
        """max |Z_j + m_j (u_(j+1) − u_j) − Z_(j+1)| (float rounding of the slopes)."""
        return max(abs(self.values[j] + self.slopes[j] * (self.knots[j + 1] - self.knots[j])
                       - self.values[j + 1]) for j in range(self.patch_count))

    def canonical(self):
        d = {'version': FIELD_VERSION, 'direction': list(self.direction),
             'knots': list(self.knots), 'values': list(self.values)}
        if self.approximation is not None:
            d['approximation'] = {'source': self.approximation['source'],
                                  'position_tol_mm': self.approximation['position_tol_mm'],
                                  'kernel': self.approximation['kernel']}
        return d

    def identity(self):
        payload = b'\0'.join((FIELD_VERSION.encode('ascii'), _bits(self.direction),
                              _bits(self.knots), _bits(self.values)))
        return 'fld-' + hashlib.sha256(payload).hexdigest()

    def to_json(self):
        return {**self.canonical(), 'field_id': self.identity(),
                'slopes': list(self.slopes), 'patches': self.patch_count,
                'patch_tilt_deg': [round(self.tilt_deg(j), 9) for j in range(self.patch_count)],
                'patch_normals': [np.round(self.normal(j), 12).tolist()
                                  for j in range(self.patch_count)],
                'continuity_defect': self.continuity_defect(),
                'approximation': self.approximation,
                'domain': 'R^2 (first / last patch extended affinely)',
                'boundaries': 'knot lines u = u_j, 1 <= j < m (explicit, normals discontinuous)'}


def layer_key(mesh_sha256, profile, offset, tolerances):
    """Exact identity of one nonplanar section (separate from the planar SliceCache V2)."""
    if not mesh_identity.is_sha256(mesh_sha256):
        raise NonplanarError('INVALID_IDENTITY', reason='mesh SHA-256 required')
    if not _finite(offset):
        raise NonplanarError('INVALID_IDENTITY', reason='offset must be finite')
    payload = b'\0'.join((
        KEY_SCHEMA.encode('ascii'), ALGORITHM_VERSION.encode('ascii'),
        mesh_sha256.encode('ascii'), _bits(profile.direction), _bits(profile.knots),
        _bits(profile.values), _bits((offset,)),
        _bits((tolerances['weld_mm'], tolerances['touch_mm']))))
    return 'npk-' + hashlib.sha256(payload).hexdigest(), payload


# ---------------------------------------------------------------------------------------------
# Refinement (independent of the layer offset)
# ---------------------------------------------------------------------------------------------

class _Refinement:
    def __init__(self, md, profile, max_nodes):
        V, faces = md.vertices, md.faces
        bad = {k: c for k, c in md.edge_face_count.items() if c != 2}
        if bad:
            raise NonplanarError('UNSUPPORTED_MESH', reason='closed 2-manifold mesh required',
                                 edges_not_in_two_faces=len(bad))
        n = len(V)
        interior = profile.interior
        knots = np.asarray(profile.knots)
        values = np.asarray(profile.values)
        slopes = np.asarray(profile.slopes)
        u = V[:, 0] * profile.direction[0] + V[:, 1] * profile.direction[1]
        left = np.searchsorted(interior, u, side='left')
        right = np.searchsorted(interior, u, side='right')
        on = right != left                                # exactly on interior knot left+1
        knot = np.where(on, left + 1, -1)
        strip = np.where(on, left, right)                 # patch of an off-knot vertex
        F = np.where(on, values[np.minimum(left + 1, len(values) - 1)],
                     values[strip] + slopes[strip] * (u - knots[strip]))
        lo = np.where(on, left, right)
        hi = np.where(on, left + 1, right)
        # split nodes: one per (canonical edge a < b, interior knot strictly between)
        splits = {}
        P, Fl, K, LO, HI = [V], [F], [knot], [lo], [hi]
        extra = []
        coincident = 0
        for (a, b) in sorted(md.edge_face_count):
            ua, ub = u[a], u[b]
            if ua == ub:
                continue
            first, second = (ua, ub) if ua < ub else (ub, ua)
            i0 = int(np.searchsorted(interior, first, side='right'))
            i1 = int(np.searchsorted(interior, second, side='left'))
            if i0 >= i1:
                continue
            ids = []
            for i in range(i0, i1):
                kv = interior[i]
                t = (kv - ua) / (ub - ua)
                p = V[a] + t * (V[b] - V[a])
                if np.array_equal(p, V[a]) or np.array_equal(p, V[b]):
                    coincident += 1
                ids.append((t, i + 1, p))
            ids.sort(key=lambda item: item[0])               # along a → b
            node_ids = []
            for t, j, p in ids:
                node_ids.append(n + len(extra))
                extra.append((p, values[j], j))
            splits[(a, b)] = node_ids
            if n + len(extra) > max_nodes:
                raise NonplanarError('BUDGET_EXHAUSTED', resource='refined nodes',
                                     limit=max_nodes)
        if extra:
            P.append(np.array([p for p, _, _ in extra]))
            Fl.append(np.array([f for _, f, _ in extra]))
            K.append(np.array([j for _, _, j in extra]))
            LO.append(np.array([j - 1 for _, _, j in extra]))
            HI.append(np.array([j for _, _, j in extra]))
        self.P = np.concatenate(P).astype(float)
        self.F = np.concatenate(Fl).astype(float)
        self.knot = np.concatenate(K).astype(int)
        self.lo = np.concatenate(LO).astype(int)
        self.hi = np.concatenate(HI).astype(int)
        self.H = self.P[:, 2] - self.F
        self.coincident_split_nodes = coincident
        self.vertex_count, self.split_count = n, len(extra)
        order = np.lexsort((self.P[:, 2], self.P[:, 1], self.P[:, 0]))
        self.rank = np.empty(len(self.P), dtype=np.int64)
        self.rank[order] = np.arange(len(self.P))
        # pieces
        pieces, patch, owner = [], [], []
        on_knot_faces = 0
        for f, face in enumerate(faces):
            i0, i1, i2 = (int(x) for x in face)
            if (knot[i0] < 0 and knot[i1] < 0 and knot[i2] < 0
                    and strip[i0] == strip[i1] == strip[i2]):
                pieces.append((i0, i1, i2))                   # fast path: one strip
                patch.append(int(strip[i0]))
                owner.append(f)
                continue
            loop = []
            for ia, ib in ((i0, i1), (i1, i2), (i2, i0)):
                loop.append(ia)
                key = (ia, ib) if ia < ib else (ib, ia)
                inner = splits.get(key, [])
                loop.extend(inner if ia < ib else inner[::-1])
            ks = sorted({k for node in loop for k in range(self.lo[node], self.hi[node] + 1)})
            for k in ks:
                piece = tuple(node for node in loop if self.lo[node] <= k <= self.hi[node])
                if len(piece) < 3:
                    continue
                knots_of = {int(self.knot[node]) for node in piece}
                if len(knots_of) == 1 and -1 not in knots_of:   # face inside a knot plane
                    if k != next(iter(knots_of)):
                        continue                              # owned by the upper strip
                    on_knot_faces += 1
                pieces.append(piece)
                patch.append(k)
                owner.append(f)
        self.pieces = pieces
        self.patch = np.array(patch, dtype=int)
        self.owner = np.array(owner, dtype=int)
        self.on_knot_faces = on_knot_faces
        sizes = np.array([len(p) for p in pieces])
        flat = np.fromiter((node for p in pieces for node in p), dtype=np.int64,
                           count=int(sizes.sum()))
        starts = np.concatenate(([0], np.cumsum(sizes)[:-1]))
        hv = self.H[flat]
        self.hmin = np.minimum.reduceat(hv, starts)
        self.hmax = np.maximum.reduceat(hv, starts)
        # every piece edge in exactly two pieces (refined closed 2-manifold)
        edge_pieces = {}
        for index, piece in enumerate(pieces):
            for a, b in zip(piece, piece[1:] + piece[:1]):
                edge_pieces.setdefault((a, b) if a < b else (b, a), []).append(index)
        wrong = sum(1 for v in edge_pieces.values() if len(v) != 2)
        if wrong:
            raise NonplanarError('REFINEMENT_INCONSISTENT', piece_edges_not_in_two_pieces=wrong)
        self.edge_pieces = edge_pieces
        self._node_pieces = None
        self._vertical = None
        self.V, self.faces = V, faces
        self.s_min = float(self.H.min())
        self.s_max = float(self.H.max())

    def node_pieces(self):
        if self._node_pieces is None:
            table = {}
            for index, piece in enumerate(self.pieces):
                for node in piece:
                    table.setdefault(node, []).append(index)
            self._node_pieces = table
        return self._node_pieces

    def face_normals(self):
        a, b, c = (self.V[self.faces[:, i]] for i in range(3))
        n = np.cross(b - a, c - a)
        return n / np.linalg.norm(n, axis=1)[:, None]

    def face_vertical(self):
        """Exactly vertical faces: z-component of (b − a) × (c − a) is 0 in rationals."""
        if self._vertical is None:
            a, b, c = (self.V[self.faces[:, i]] for i in range(3))
            cz = ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1])
                  - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
            scale = np.abs(self.V).max() ** 2 + 1.0
            vertical = np.zeros(len(self.faces), dtype=bool)
            for f in np.flatnonzero(np.abs(cz) <= 1e-9 * scale).tolist():
                pa, pb, pc = ([Fraction(float(x)) for x in self.V[i][:2]] for i in self.faces[f])
                exact = (pb[0] - pa[0]) * (pc[1] - pa[1]) - (pb[1] - pa[1]) * (pc[0] - pa[0])
                vertical[f] = exact == 0
            self._vertical = vertical
        return self._vertical

    def stats(self):
        per_face = np.bincount(self.owner, minlength=len(self.faces))
        return {'vertices': self.vertex_count, 'faces': int(len(self.faces)),
                'split_nodes': self.split_count, 'pieces': len(self.pieces),
                'faces_split': int(np.count_nonzero(per_face > 1)),
                'vertical_faces_in_knot_planes': self.on_knot_faces,
                'coincident_split_nodes': self.coincident_split_nodes,
                'h_range': [self.s_min, self.s_max]}


# ---------------------------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------------------------

@dataclass
class NonplanarContour:
    xyz: np.ndarray                  # (N, 3) closed ring, no repeated end, starts at the seam
    xy: np.ndarray                   # (N, 2) parameter coordinates (= xyz[:, :2])
    segment_patch: np.ndarray        # (N,) patch of segment i → i + 1 (cyclic)
    segment_face: np.ndarray         # (N,) source mesh face of segment i → i + 1
    vertex_knot: np.ndarray          # (N,) interior knot index of a mandatory point, else −1
    depth: int                       # 0 outer, 1 hole, 2 island in a hole …
    parent: Optional[int]            # enclosing contour (output index) or None
    island: int                      # output index of the outer contour of its island
    param_area_mm2: float            # signed shoelace in XY (outer > 0, hole < 0)
    length_mm: float                 # 3D polyline length
    param_length_mm: float           # XY polyline length

    @property
    def crosses_knot(self):
        return bool(len(set(self.segment_patch.tolist())) > 1)

    def to_json(self, decimals=6, points=True):
        out = {'points': int(len(self.xyz)), 'depth': self.depth, 'parent': self.parent,
               'island': self.island, 'role': 'outer' if self.depth % 2 == 0 else 'hole',
               'kind': CONTOUR_KIND, 'reference_surface': REFERENCE_SURFACE,
               'patches': sorted(set(int(p) for p in self.segment_patch)),
               'knot_points': int(np.count_nonzero(self.vertex_knot >= 0)),
               'crosses_patch_boundary': self.crosses_knot,
               'length_mm': round(self.length_mm, 9),
               'param_length_mm': round(self.param_length_mm, 9),
               'param_area_mm2': round(self.param_area_mm2, 9)}
        if points:
            out['xyz'] = np.round(self.xyz, decimals).tolist()
            out['segment_patch'] = self.segment_patch.tolist()
            out['segment_face'] = self.segment_face.tolist()
            out['vertex_knot'] = self.vertex_knot.tolist()
        return out


@dataclass
class NonplanarLayer:
    layer_id: str
    index: int
    offset_mm: float                  # s_k
    slab_thickness_mm: Optional[float]   # M01 vertical slab thickness (None: explicit)
    key: str
    status: str
    flags: List[str] = field(default_factory=list)
    diagnostics: List[dict] = field(default_factory=list)
    contours: List[NonplanarContour] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    content_sha256: Optional[str] = None
    compute_ms: float = 0.0
    machine_identity: dict = field(default_factory=dict)    # EXFIX-01 provenance

    @property
    def nonplanar(self):
        return any(c.crosses_knot for c in self.contours)

    def to_json(self, points=True):
        return {'layer_id': self.layer_id, 'index': self.index,
                'offset_mm': self.offset_mm, 'slab_thickness_mm': self.slab_thickness_mm,
                'key': self.key, 'status': self.status, 'flags': list(self.flags),
                'diagnostics': self.diagnostics[:20], 'nonplanar': self.nonplanar,
                'contour_count': len(self.contours),
                'contours': [c.to_json(points=points) for c in self.contours],
                'stats': self.stats, 'content_sha256': self.content_sha256,
                'manufacturability': NOT_EVALUATED, 'material': NOT_EVALUATED,
                'machine_identity': self.machine_identity,
                'compute_ms': round(self.compute_ms, 3)}


@dataclass
class NonplanarSequence:
    sequence_id: str
    model_id: str
    mesh_sha256: str
    mesh_geometry_sha256: str
    profile: ProfileField
    schedule: str
    spacing_mm: Optional[float]
    tolerances: dict
    max_tilt_deg: float
    refinement: dict
    layers: List[NonplanarLayer] = field(default_factory=list)
    pairs: List[dict] = field(default_factory=list)
    generation_s: float = 0.0
    machine_identity: dict = field(default_factory=dict)    # EXFIX-01 provenance

    def status(self):
        if not self.layers:
            return UNRESOLVED
        if any(l.status == UNRESOLVED for l in self.layers):
            return UNRESOLVED
        if any(p['status'] != VALID for p in self.pairs):
            return UNRESOLVED
        return VALID

    def summary(self):
        counts = {s: sum(1 for l in self.layers if l.status == s) for s in (VALID, EMPTY,
                                                                            UNRESOLVED)}
        tn = [p['normal_thickness_mm'] for p in self.pairs if p.get('normal_thickness_mm')]
        return {'sequence_id': self.sequence_id, 'model_id': self.model_id,
                'algorithm': ALGORITHM_VERSION, 'mesh_sha256': self.mesh_sha256,
                'mesh_geometry_sha256': self.mesh_geometry_sha256,
                'field': self.profile.to_json(), 'schedule': self.schedule,
                'spacing_mm': self.spacing_mm, 'tolerances': self.tolerances,
                'max_tilt_deg': self.max_tilt_deg, 'refinement': self.refinement,
                'layer_count': len(self.layers), 'layer_status': counts,
                'nonplanar_layers': sum(1 for l in self.layers if l.nonplanar),
                'sequence_status': self.status(),
                'normal_thickness_mm': None if not tn else {
                    'min': min(t['min'] for t in tn), 'max': max(t['max'] for t in tn)},
                'reference_surface': REFERENCE_SURFACE, 'tcp': TCP_CONVENTION,
                'manufacturability': NOT_EVALUATED, 'material': NOT_EVALUATED,
                'physical_status': PHYSICAL_STATUS,
                'machine_identity': self.machine_identity,
                'generation_s': round(self.generation_s, 6)}

    def to_json(self, points=True):
        return {**self.summary(), 'layers': [l.to_json(points=points) for l in self.layers],
                'pairs': self.pairs}


# ---------------------------------------------------------------------------------------------
# One layer
# ---------------------------------------------------------------------------------------------

def _degeneracies(ref, g, touch):
    """COINCIDENT_FACE / TANGENT_POINT / TANGENT_EDGE (UNRESOLVED) and crossing flags."""
    zero = np.abs(g) <= touch
    if not zero.any():
        return [], []
    found, flags = [], []
    node_pieces = ref.node_pieces()
    zero_nodes = np.flatnonzero(zero)
    for node in zero_nodes.tolist():
        signs = set()
        for index in node_pieces.get(node, ()):
            piece = ref.pieces[index]
            values = g[list(piece)]
            nz = values[np.abs(values) > touch]
            if not len(nz):
                found.append({'code': 'COINCIDENT_FACE', 'face': int(ref.owner[index]),
                              'patch': int(ref.patch[index])})
                continue
            signs.update(np.sign(nz).astype(int).tolist())
        if len(signs) == 1:
            found.append({'code': 'TANGENT_POINT', 'node': node,
                          'xyz': ref.P[node].tolist()})
        elif len(signs) == 2:
            flags.append('VERTEX_ON_SURFACE')
    for (a, b), (p1, p2) in ref.edge_pieces.items():
        if not (zero[a] and zero[b]):
            continue
        sides = []
        for index in (p1, p2):
            values = g[list(ref.pieces[index])]
            nz = values[np.abs(values) > touch]
            sides.append(set(np.sign(nz).astype(int).tolist()))
        if all(len(s) == 1 for s in sides) and sides[0] == sides[1]:
            found.append({'code': 'TANGENT_EDGE', 'edge': [ref.P[a].tolist(), ref.P[b].tolist()]})
        elif all(sides):
            flags.append('EDGE_ON_SURFACE')
    unique = []
    for item in found:
        if item not in unique:
            unique.append(item)
    return unique, sorted(set(flags))


def _merge_loop(points, patches, knots, weld):
    """Collapse runs of consecutive points closer than ``weld`` (XY) to one point.

    A run is a maximal cyclic sequence of points whose consecutive XY distances are
    ≤ weld (exact duplicates included). Its representative is the mandatory knot point
    (two different knots in one run: MANDATORY_CORNERS_COINCIDE), otherwise the
    lexicographically smallest (x, y, z) – so the result does not depend on the loop's
    start or direction. ``patches[i]`` belongs to segment i → i + 1; the segment leaving a
    run keeps its patch. Returns (points, patches, knots, exact, near, moved_mm).
    """
    n = len(points)
    close = [math.hypot(points[i][0] - points[(i + 1) % n][0],
                        points[i][1] - points[(i + 1) % n][1]) <= weld for i in range(n)]
    if all(close):
        return [points[0]], [patches[0]], [knots[0]], 0, 0, 0.0
    start = next(i for i in range(n) if not close[i - 1])
    pts = points[start:] + points[:start]
    pat = patches[start:] + patches[:start]
    kn = knots[start:] + knots[:start]
    close = close[start:] + close[:start]
    out_pts, out_pat, out_kn = [], [], []
    exact = near = 0
    moved = 0.0
    i = 0
    while i < n:
        j = i
        while j < n - 1 and close[j]:
            j += 1
        run = list(range(i, j + 1))
        mandatory = [r for r in run if kn[r] >= 0]
        if len({kn[r] for r in mandatory}) > 1:
            raise NonplanarError('MANDATORY_CORNERS_COINCIDE',
                                 xyz=[list(pts[r]) for r in mandatory])
        rep = min(mandatory or run, key=lambda r: pts[r])
        for r in run[:-1]:
            if pts[r] == pts[r + 1]:
                exact += 1
            else:
                near += 1
        moved = max([moved] + [math.dist(pts[rep], pts[r]) for r in run])
        out_pts.append(pts[rep])
        out_kn.append(kn[rep] if mandatory else -1)
        out_pat.append(pat[j])
        i = j + 1
    return out_pts, out_pat, out_kn, exact, near, moved


def _key(x, y):
    return (float(x) or 0.0, float(y) or 0.0)


def _content_digest(profile, offset, contours):
    h = hashlib.sha256(ALGORITHM_VERSION.encode('ascii') + b'\0')
    h.update(_bits(profile.direction) + _bits(profile.knots) + _bits(profile.values))
    h.update(_bits((offset,)))
    for c in contours:
        h.update(struct.pack('<qq', c.depth, len(c.xyz)))
        h.update(np.ascontiguousarray(c.xyz, dtype='<f8').tobytes())
        h.update(np.ascontiguousarray(c.segment_patch, dtype='<i8').tobytes())
        h.update(np.ascontiguousarray(c.vertex_knot, dtype='<i8').tobytes())
    return h.hexdigest()


def _section(ref, profile, s, tol, *, layer_index=None, max_segments=DEFAULT_MAX_LAYER_SEGMENTS):
    """(status, flags, diagnostics, contours, stats) of the surface z = φ + s."""
    weld, touch = tol['weld_mm'], tol['touch_mm']
    g = ref.H - s
    pos = g >= 0.0
    stats = {'touching_nodes': int(np.count_nonzero(np.abs(g) <= touch))}
    problems, flags = _degeneracies(ref, g, touch)
    if problems:
        return UNRESOLVED, sorted({p['code'] for p in problems}), problems, [], stats
    candidates = np.flatnonzero((ref.hmin - s < 0.0) & (ref.hmax - s >= 0.0))
    stats['crossed_pieces'] = int(len(candidates))
    if not len(candidates):
        return EMPTY, flags, [], [], stats
    if len(candidates) > max_segments:
        raise NonplanarError('BUDGET_EXHAUSTED', resource='segments per layer',
                             limit=max_segments, layer=layer_index)
    P, rank, knot = ref.P, ref.rank, ref.knot
    cut = {}

    def cut_point(a, b):
        key = (a, b) if rank[a] < rank[b] else (b, a)
        hit = cut.get(key)
        if hit is None:
            i, j = key
            t = g[i] / (g[i] - g[j])
            # g_j == 0 gives t == 1 exactly; P_i + (P_j − P_i) need not round to P_j
            p = P[j].copy() if t == 1.0 else P[i] + t * (P[j] - P[i])
            mark = -1
            if knot[i] >= 1 and knot[i] == knot[j]:
                mark = int(knot[i])                     # chord on a knot line
            elif np.array_equal(p, P[i]) and knot[i] >= 1:
                mark = int(knot[i])
            elif np.array_equal(p, P[j]) and knot[j] >= 1:
                mark = int(knot[j])
            hit = cut[key] = (key, p, mark)
        return hit

    segments = []
    adjacency = {}
    for index in candidates.tolist():
        piece = ref.pieces[index]
        signs = pos[list(piece)]
        cuts = [cut_point(a, b) for a, b, sa, sb in zip(piece, piece[1:] + piece[:1], signs,
                                                         np.roll(signs, -1)) if sa != sb]
        if len(cuts) != 2:
            return (UNRESOLVED, ['NONAFFINE_SIGN_PATTERN'],
                    [{'code': 'NONAFFINE_SIGN_PATTERN', 'face': int(ref.owner[index]),
                      'cuts': len(cuts)}], [], stats)
        seg = len(segments)
        segments.append((cuts[0][0], cuts[1][0], (int(ref.patch[index]), int(ref.owner[index]))))
        adjacency.setdefault(cuts[0][0], []).append(seg)
        adjacency.setdefault(cuts[1][0], []).append(seg)
    stats['segments'] = len(segments)
    if any(len(v) != 2 for v in adjacency.values()):
        return (UNRESOLVED, ['OPEN_OR_BRANCHED'],
                [{'code': 'OPEN_OR_BRANCHED',
                  'degrees': sorted({len(v) for v in adjacency.values()})}], [], stats)
    # chain by cut-edge identity
    used = [False] * len(segments)
    loops = []
    for start in range(len(segments)):
        if used[start]:
            continue
        a, b, patch = segments[start]
        used[start] = True
        keys, pats = [a], [patch]
        current, previous = b, start
        while current != a:
            nxt = [k for k in adjacency[current] if k != previous and not used[k]]
            if not nxt:
                return (UNRESOLVED, ['OPEN_OR_BRANCHED'],
                        [{'code': 'OPEN_OR_BRANCHED', 'reason': 'chain did not close'}], [],
                        stats)
            k = nxt[0]
            used[k] = True
            ka, kb, kp = segments[k]
            keys.append(current)
            pats.append(kp)
            current = kb if ka == current else ka
            previous = k
        loops.append((keys, pats))
    stats['loops'] = len(loops)
    exact = near = 0
    moved = 0.0
    lookup, edge_patch = {}, {}
    xy_segments = []
    for keys, pats in loops:
        pts = [tuple(float(c) for c in cut[k][1]) for k in keys]
        marks = [cut[k][2] for k in keys]
        # a patch change must happen on a knot line
        for i in range(len(pts)):
            if pats[i - 1][0] != pats[i][0] and marks[i] < 0:
                return (UNRESOLVED, ['PATCH_CHANGE_OFF_KNOT'],
                        [{'code': 'PATCH_CHANGE_OFF_KNOT', 'xyz': list(pts[i])}], [], stats)
        try:
            pts, pats, marks, e, n_, mv = _merge_loop(pts, pats, marks, weld)
        except NonplanarError as exc:
            return UNRESOLVED, [exc.code], [exc.diagnostics], [], stats
        exact, near, moved = exact + e, near + n_, max(moved, mv)
        if len(pts) < 3:
            return (UNRESOLVED, ['TANGENT_LOOP'],
                    [{'code': 'TANGENT_LOOP', 'xyz': [list(p) for p in pts]}], [], stats)
        for i, p in enumerate(pts):
            key = _key(p[0], p[1])
            if key in lookup and lookup[key][0] != p:
                return (UNRESOLVED, ['XY_COLLISION'],
                        [{'code': 'XY_COLLISION', 'xy': list(key)}], [], stats)
            lookup[key] = (p, marks[i])
            q = pts[(i + 1) % len(pts)]
            kq = _key(q[0], q[1])
            edge_patch[frozenset((key, kq))] = pats[i]
            xy_segments.append((key, kq))
    stats.update(exact_duplicates_removed=exact, near_points_merged=near,
                 max_merge_distance_mm=moved)
    try:
        rings = _contours.connect_segments(xy_segments, weld, layer=layer_index, slice_z=s,
                                           preserve_order=False)
    except _contours.ContourTopologyError as exc:
        return (UNRESOLVED, ['INVALID_CONTOUR_TOPOLOGY'], exc.diagnostics[:20], [], stats)
    region = _region.ScanRegion(rings, weld)                       # M05 even-odd region
    paths, seams, _ = _seam.select_layer_seams(rings, None)        # M07 order + seam
    out_index = {source: i for i, (source, _, _) in enumerate(seams)}
    contours = []
    for path, (source, _, _) in zip(paths, seams):
        ring = [_key(p[0], p[1]) for p in path[:-1]]
        missing = [k for k in ring if k not in lookup]
        if missing:
            return (UNRESOLVED, ['RING_POINT_NOT_IN_SECTION'],
                    [{'code': 'RING_POINT_NOT_IN_SECTION', 'xy': list(missing[0])}], [], stats)
        xyz = np.array([lookup[k][0] for k in ring], dtype=float)
        marks = np.array([lookup[k][1] for k in ring], dtype=np.int64)
        patches, faces = [], []
        for a, b in zip(ring, ring[1:] + ring[:1]):
            p = edge_patch.get(frozenset((a, b)))
            if p is None:
                return (UNRESOLVED, ['RING_EDGE_NOT_IN_SECTION'],
                        [{'code': 'RING_EDGE_NOT_IN_SECTION', 'xy': [list(a), list(b)]}], [],
                        stats)
            patches.append(p[0])
            faces.append(p[1])
        xy = xyz[:, :2].copy()
        loop = np.vstack([xyz, xyz[:1]])
        parent = region.parents[source]
        outer = region.island_of_ring[source]
        contours.append(NonplanarContour(
            xyz=xyz, xy=xy, segment_patch=np.array(patches, dtype=np.int64),
            segment_face=np.array(faces, dtype=np.int64),
            vertex_knot=marks, depth=int(region.depths[source]),
            parent=None if parent is None else out_index[parent],
            island=out_index[outer],
            param_area_mm2=float(rps._shoelace(xy - xy[0])),
            length_mm=float(np.linalg.norm(np.diff(loop, axis=0), axis=1).sum()),
            param_length_mm=float(np.linalg.norm(np.diff(loop[:, :2], axis=0), axis=1).sum())))
    return VALID, flags, [], contours, stats


def _approximation_metrics(ref, profile, contours):
    """Faceted vs smooth section (only for a field built by ``from_bezier_profile``)."""
    approx = profile.approximation
    eps_v = approx['vertical_bound_mm']
    lo, hi = approx['domain_u']
    vertical = ref.face_vertical()
    normals = ref.face_normals()
    inside = all(bool(np.all((profile.u_of(c.xy) >= lo) & (profile.u_of(c.xy) <= hi)))
                 for c in contours)
    on_vertical = other = 0
    estimate = 0.0
    for c in contours:
        for patch, face in zip(c.segment_patch.tolist(), c.segment_face.tolist()):
            if vertical[face]:
                on_vertical += 1
                continue
            other += 1
            gx, gy = profile.gradient(patch)
            big_n = np.array([-gx, -gy, 1.0])
            nf = normals[face]
            gamma = float(np.linalg.norm(big_n - (big_n @ nf) * nf))
            estimate = max(estimate, math.inf if gamma == 0.0 else eps_v / gamma)
    if not inside:
        status = 'NOT_APPLICABLE_OUTSIDE_APPROXIMATION_DOMAIN'
    elif other == 0:
        status = 'PROVEN_PER_VERTICAL_FACE_PLANE'
    else:
        status = 'CONDITIONAL_TRANSVERSALITY_ESTIMATE'
    return {'surface_vertical_bound_mm': eps_v,
            'surface_bound_status': 'PROVEN (M13 certificate, Lipschitz conversion)'
            if inside else 'NOT_APPLICABLE',
            'segments_on_vertical_faces': on_vertical, 'segments_on_other_faces': other,
            'section_bound_status': status,
            'section_bound_mm': eps_v if status == 'PROVEN_PER_VERTICAL_FACE_PLANE' else None,
            'section_displacement_estimate_mm': estimate if other else None,
            'section_bound_rule': 'vertical face: both sections are graphs z(w) over the same '
                                  'face line, |dz| <= eps_v while both stay on that face '
                                  'plane; other faces: first-order eps_v / |grad_face(z - phi)| '
                                  '(estimate, not a bound)'}


def _layer_metrics(profile, contours, offset):
    """Per-patch parameter / surface area, normals, knot jumps, residuals, coplanarity."""
    d = profile.direction
    per_patch = {}
    for c in contours:
        u = profile.u_of(c.xy)
        v = profile.v_of(c.xy)
        un, vn = np.roll(u, -1), np.roll(v, -1)
        contrib = -(v + vn) / 2.0 * (un - u)
        for patch, value in zip(c.segment_patch.tolist(), contrib.tolist()):
            per_patch[patch] = per_patch.get(patch, 0.0) + value
    area = math.fsum(c.param_area_mm2 for c in contours)
    surface = math.fsum(a * math.sqrt(1.0 + profile.slopes[j] ** 2) for j, a in per_patch.items())
    jumps = []
    from core.machine import orientation_interpolation as m15        # diagnostics only
    for c in contours:
        prev = np.roll(c.segment_patch, 1)
        for i in np.flatnonzero(prev != c.segment_patch).tolist():
            a, b = int(prev[i]), int(c.segment_patch[i])
            jumps.append(math.degrees(m15.angular_distance(profile.normal(a), profile.normal(b))))
    residual = 0.0
    coplanarity = 0.0
    for c in contours:
        residual = max(residual, float(np.max(np.abs(c.xyz[:, 2] - profile.evaluate(c.xy)
                                                     - offset))))
        centred = c.xyz - c.xyz.mean(axis=0)
        coplanarity = max(coplanarity, float(np.linalg.svd(centred, compute_uv=False)[-1]
                                             / math.sqrt(len(c.xyz))))
    patches = sorted({int(p) for c in contours for p in c.segment_patch})
    return {'param_area_mm2': area,
            'param_area_by_patch_mm2': {str(k): per_patch[k] for k in sorted(per_patch)},
            'param_area_patch_sum_mm2': math.fsum(per_patch.values()),
            'surface_area_mm2': surface,
            'length_mm': math.fsum(c.length_mm for c in contours),
            'param_length_mm': math.fsum(c.param_length_mm for c in contours),
            'patches': patches,
            'patch_normals': {str(j): np.round(profile.normal(j), 12).tolist() for j in patches},
            'patch_tilt_deg': {str(j): round(profile.tilt_deg(j), 9) for j in patches},
            'knot_crossings': len(jumps),
            'normal_jump_deg': None if not jumps else {'min': min(jumps), 'max': max(jumps)},
            'surface_residual_mm': residual,
            'rms_plane_residual_mm': coplanarity,
            'contours': len(contours),
            'outer': sum(1 for c in contours if c.depth % 2 == 0),
            'holes': sum(1 for c in contours if c.depth % 2 == 1)}


# ---------------------------------------------------------------------------------------------
# Thickness (exact distance to the next layer surface, in the (u, z) profile plane)
# ---------------------------------------------------------------------------------------------

def distance_to_surface(profile, points, offset):
    """Euclidean distance from 3D points to S = {z = φ(u) + offset} (exact form).

    φ does not depend on v, so the distance is the 2D distance from (u, z) to the profile
    polyline (u_j, Z_j + offset) extended by its two end rays.
    """
    pts = np.asarray(points, dtype=float).reshape(-1, 3)
    u = profile.u_of(pts[:, :2])
    z = pts[:, 2]
    knots = np.asarray(profile.knots)
    values = np.asarray(profile.values) + offset
    best = np.full(len(pts), np.inf)
    m = profile.patch_count
    for j in range(m):
        a = np.array([knots[j], values[j]])
        b = np.array([knots[j + 1], values[j + 1]])
        e = b - a
        t = ((u - a[0]) * e[0] + (z - a[1]) * e[1]) / (e @ e)
        lo = -np.inf if j == 0 else 0.0
        hi = np.inf if j == m - 1 else 1.0
        t = np.clip(t, lo, hi)
        du = u - (a[0] + t * e[0])
        dz = z - (a[1] + t * e[1])
        best = np.minimum(best, np.hypot(du, dz))
    return best


def _pair(profile, lower, upper, max_slope):
    gap = upper.offset_mm - lower.offset_mm
    out = {'lower': lower.index, 'upper': upper.index, 'vertical_gap_mm': gap,
           'noncrossing': 'PROVEN (vertical translate of one graph, gap > 0)' if gap > 0
           else 'INVALID', 'status': VALID if gap > 0 else UNRESOLVED}
    cos_max = 1.0 / math.sqrt(1.0 + max_slope * max_slope)
    out['normal_thickness_bounds_mm'] = [gap * cos_max, gap]
    pts = [c.xyz for c in lower.contours]
    if lower.status == VALID and pts:
        tn = distance_to_surface(profile, np.vstack(pts), upper.offset_mm)
        out['normal_thickness_mm'] = {'min': float(tn.min()), 'max': float(tn.max()),
                                      'samples': int(len(tn)),
                                      'semantics': 'exact distance at contour vertices '
                                                   '(sample of the contour)'}
        lo, hi = out['normal_thickness_bounds_mm']
        slack = 1e-9 * max(1.0, abs(gap))
        out['within_bounds'] = bool(tn.min() >= lo - slack and tn.max() <= hi + slack)
        if not out['within_bounds']:
            out['status'] = UNRESOLVED
    if lower.status != VALID or upper.status != VALID:
        out['status'] = UNRESOLVED if UNRESOLVED in (lower.status, upper.status) else out['status']
    return out


# ---------------------------------------------------------------------------------------------
# Sequence
# ---------------------------------------------------------------------------------------------

def tolerances_for(md):
    """Weld tolerance of the planar slicer (M02 contract) and the touch band 0.1·weld."""
    extent = float(np.ptp(md.bounds, axis=0).max())
    weld = max(extent * 1e-7, 1e-8)
    return {'weld_mm': weld, 'touch_mm': 0.1 * weld,
            'rule': 'weld = max(1e-7 * max XYZ extent, 1e-8) (planar slicer M02 tolerance); '
                    'touch = 0.1 * weld (degeneracy band, never a geometry shift)'}


def machine_context(machine_profile=None):
    """(tilt limit, identity) of the selected machine profile (EXFIX-01).

    ``machine_profile``: ``None`` (shared rule: $FIVEAXIS_MACHINE_PROFILE → config-v1.2),
    a profile name or a loaded ``MachineProfile``. Invalid selections raise ProfileError.
    """
    from core.machine import machine_profiles as mp            # lazy: no import cycle
    selected = mp.select_profile(machine_profile)
    bed = selected.machine.bed
    limit = float(bed.max_tilt)
    return limit, {**mp.profile_identity(selected), 'max_tilt_deg': limit,
                   'max_tilt_enforced': bool(bed.enforce_max_tilt)}


def build_sequence(mesh, profile, *, spacing_mm=None, offsets=None,
                   max_tilt_deg=None, machine_profile=None, max_layers=DEFAULT_MAX_LAYERS,
                   max_nodes=DEFAULT_MAX_NODES,
                   max_layer_segments=DEFAULT_MAX_LAYER_SEGMENTS) -> NonplanarSequence:
    """Nonplanar reference layers of ``mesh`` (MeshData or trimesh-like; never modified).

    The tilt limit is the selected machine profile's (``max_tilt_deg=None``); an explicit
    ``max_tilt_deg`` may only narrow it.
    """
    t0 = time.perf_counter()
    if not isinstance(profile, ProfileField):
        raise NonplanarError('INVALID_FIELD', reason='ProfileField required')
    machine_limit, machine_identity = machine_context(machine_profile)
    if max_tilt_deg is None:
        max_tilt_deg = machine_limit
    if not _finite(max_tilt_deg) or not 0.0 <= max_tilt_deg < 90.0:
        raise NonplanarError('INVALID_PARAMETER', name='max_tilt_deg')
    if float(max_tilt_deg) > machine_limit + TILT_SLACK_DEG:
        raise NonplanarError('TILT_ABOVE_LIMIT', max_tilt_deg=float(max_tilt_deg),
                             machine_profile=machine_identity['machine_profile'],
                             profile_max_tilt_deg=machine_limit,
                             reason='requested limit above the machine profile limit')
    if profile.max_tilt_deg > float(max_tilt_deg) + TILT_SLACK_DEG:
        raise NonplanarError('TILT_ABOVE_LIMIT', max_field_tilt_deg=profile.max_tilt_deg,
                             max_tilt_deg=float(max_tilt_deg))
    if isinstance(max_layers, bool) or not isinstance(max_layers, int) or \
            not 1 <= max_layers <= HARD_LAYER_CAP:
        raise NonplanarError('INVALID_PARAMETER', name='max_layers', value=repr(max_layers))
    md = mesh if isinstance(mesh, rps.MeshData) else rps.prepare_mesh(mesh)
    mesh_sha = md.representation_sha256
    ref = _Refinement(md, profile, int(max_nodes))
    tol = tolerances_for(md)
    if (spacing_mm is None) == (offsets is None):
        raise NonplanarError('INVALID_PARAMETER', reason='give exactly one of spacing_mm, offsets')
    if offsets is not None:
        offs = [float(s) for s in offsets]
        if not offs or not all(map(math.isfinite, offs)) or any(
                not a < b for a, b in zip(offs, offs[1:])):
            raise NonplanarError('INVALID_PARAMETER', name='offsets',
                                 reason='finite, strictly increasing, non-empty')
        schedule, slabs, spacing = SCHEDULE_EXPLICIT, [None] * len(offs), None
    else:
        if not _finite(spacing_mm) or spacing_mm <= 0.0:
            raise NonplanarError('INVALID_PARAMETER', name='spacing_mm')
        spacing = float(spacing_mm)
        try:
            levels = list(_planar_layers(ref.s_min, ref.s_max, spacing))
        except ValueError as exc:
            raise NonplanarError('DEGENERATE_EXTENT', reason=str(exc)) from exc
        offs = [ref.s_min + mid for mid, _ in levels]
        slabs = [thickness for _, thickness in levels]
        schedule = SCHEDULE_M01
    if len(offs) > max_layers:
        raise NonplanarError('BUDGET_EXHAUSTED', resource='layers', limit=max_layers,
                             requested=len(offs))
    settings = {'kind': 'NONPLANAR_LAYER_SEQUENCE', 'algorithm': ALGORITHM_VERSION,
                'field': profile.canonical(), 'schedule': schedule,
                'spacing_mm': spacing, 'offsets': offs if schedule == SCHEDULE_EXPLICIT else None,
                'tolerances': {'weld_mm': tol['weld_mm'], 'touch_mm': tol['touch_mm']},
                'max_tilt_deg': float(max_tilt_deg)}
    sequence_id = 'nps-' + mesh_identity.context_sha256(mesh_sha, parameters=settings)
    seq = NonplanarSequence(
        sequence_id=sequence_id, model_id='mdl-' + mesh_sha, mesh_sha256=mesh_sha,
        mesh_geometry_sha256=mesh_identity.geometry_sha256(md), profile=profile,
        schedule=schedule, spacing_mm=spacing, tolerances=tol,
        max_tilt_deg=float(max_tilt_deg), refinement=ref.stats(),
        machine_identity=machine_identity)
    for k, (s, slab) in enumerate(zip(offs, slabs)):
        t1 = time.perf_counter()
        key, _ = layer_key(mesh_sha, profile, s, tol)
        status, flags, diagnostics, contours, stats = _section(
            ref, profile, s, tol, layer_index=k, max_segments=int(max_layer_segments))
        layer = NonplanarLayer(layer_id=f'{sequence_id}-L{k:04d}', index=k, offset_mm=s,
                               slab_thickness_mm=slab, key=key, status=status,
                               flags=list(flags), diagnostics=list(diagnostics),
                               contours=contours, stats=stats,
                               machine_identity=machine_identity)
        if status == VALID:
            layer.stats.update(_layer_metrics(profile, contours, s))
            if profile.approximation is not None:
                layer.stats['approximation'] = _approximation_metrics(ref, profile, contours)
            layer.content_sha256 = _content_digest(profile, s, contours)
        layer.compute_ms = (time.perf_counter() - t1) * 1e3
        seq.layers.append(layer)
    max_slope = max(abs(m) for m in profile.slopes)
    seq.pairs = [_pair(profile, a, b, max_slope) for a, b in zip(seq.layers, seq.layers[1:])]
    seq.generation_s = time.perf_counter() - t0
    return seq


def section_at(mesh, profile, offset, *, max_tilt_deg=None, machine_profile=None):
    """One layer (explicit offset); convenience wrapper around ``build_sequence``."""
    return build_sequence(mesh, profile, offsets=[offset], max_tilt_deg=max_tilt_deg,
                          machine_profile=machine_profile).layers[0]


def contract():
    """Machine-readable summary of the declared contract (evidence / report)."""
    return {
        'algorithm': ALGORITHM_VERSION, 'field_family': FIELD_VERSION,
        'surface': 'z = phi(d . (x, y)) + s_k, phi continuous piecewise affine, explicit knot '
                   'lines, first/last patch extended affinely (domain R^2)',
        'frame': 'model frame (mesh mm, +Z up); the STL is never shifted or warped',
        'machine_profile': 'tilt limit and identity of the selected profile (EXFIX-01: '
                           'explicit → $FIVEAXIS_MACHINE_PROFILE → config-v1.2); an explicit '
                           'max_tilt_deg may only narrow it; identity outside sequence_id',
        'intersection': 'faces split at knot lines; exact linear cut per convex piece; '
                        'sign rule g >= 0 positive; chaining by cut-edge identity',
        'topology': 'M02 connect_segments on the injective XY projection; M05 even-odd '
                    'region (depth, parent, island); M07 canonical order + seam',
        'schedule': f'{SCHEDULE_M01} (M01 _planar_layers on [s_min, s_max]) or '
                    f'{SCHEDULE_EXPLICIT}',
        'spacing_vs_thickness': 'vertical level spacing; normal thickness in '
                                '[gap*cos(theta_max), gap], exact distance at vertices',
        'noncrossing': 'PROVEN by construction (vertical translates of one graph)',
        'normals': 'per patch, upward unit; discontinuous across knot lines (reported)',
        'degeneracies': ['COINCIDENT_FACE', 'TANGENT_POINT', 'TANGENT_EDGE', 'TANGENT_LOOP',
                         'NONAFFINE_SIGN_PATTERN', 'OPEN_OR_BRANCHED', 'PATCH_CHANGE_OFF_KNOT',
                         'XY_COLLISION', 'INVALID_CONTOUR_TOPOLOGY',
                         'MANDATORY_CORNERS_COINCIDE'],
        'refusals': ['INVALID_FIELD', 'TILT_ABOVE_LIMIT', 'UNSUPPORTED_MESH',
                     'REFINEMENT_INCONSISTENT', 'BUDGET_EXHAUSTED', 'INVALID_PARAMETER',
                     'DEGENERATE_EXTENT', 'APPROXIMATION_UNRESOLVED'],
        'representation': {'reference_surface': REFERENCE_SURFACE, 'kind': CONTOUR_KIND,
                           'tcp': TCP_CONVENTION, 'width': 'not applied',
                           'height': 'M01 vertical slab thickness; normal thickness bounds'},
        'not_provided': ['infill / perimeter inset / bead containment on the surface (PLANNED)',
                         'material / extrusion (M19)', 'travel, motion, collision, G-code',
                         'cache (identity key only)', 'live slicer / PATH-BRIDGE wiring'],
        'physical_status': PHYSICAL_STATUS}
