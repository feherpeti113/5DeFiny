"""EVOLVE-02B – E = 0 travel paths bound to real VIS-03 layer contours.

Scope
-----
* Input (PROTECTED, never modified): a mesh, its VIS-03 layer sequence
  (``reference_layer_sequence`` on top of ``reference_plane_slicing``), the contour
  geometry and the protected layer / contour order. The optimizer only proposes
  E = 0 ``TRAVEL`` moves between machine states that are attached to contour
  vertices; it never changes a contour, never generates extrusion and never
  writes G-code.
* Every travel segment is validated by the UNCHANGED TASK-02.7.6B checker
  through the UNCHANGED EVOLVE-02A optimizer (``evolve_path.Optimizer``).

Frames and the contour → 5D mapping (MAPPING_VERSION)
-----------------------------------------------------
model frame   the mesh / VIS-03 coordinates (mm, +Z up). VIS-03 contours and
              layer planes (origin, normal) live here.
plate frame   the rigid build plate (``BuildPlateTransform`` / bed FK basis), +Z up,
              plate top at z = 0. Placement (GUI rule, ``viewport_gl._local_points``
              and README v2.0.10 "az alsó pont az asztal síkjára kerül"): plate =
              (model − (x_c, y_c, z_min)) · scale, (x_c, y_c) = model XY bounding-box
              centre, z_min = lowest model vertex, scale = 1. A pure translation, so
              plane normals are identical in both frames.
kinematic     the profile's internal frame (+Z up, nozzle tip at z = 0,
model frame   ``MachineProfile.world_to_model``); the configuration world is +Z DOWN
              (``model_to_world`` flips Z). The STL XYZ is NEVER used as X/Y/Z1/Z2/Z3.
tool axis     fixed vertical (``InvertedCupHead.tool_axis`` = +Z); the bed
              orientation is driven by Z1/Z2/Z3 only.

A layer plane with plate-frame normal n is printed with the tool perpendicular to
the layer: the plate pose R must satisfy R·n = tool axis (= +Z). For S0 this is the
level plate. The plate orientation is solved with the profile IK
(``TriPointBed.inverse_kinematics``; Newton on the requested plate normal, the
linkage's own yaw is kept), then every contour vertex p is placed under the nozzle
with the existing GUI/TASK-04 solver ``MachineSimulator.apply_local_target(p,
plate_normal, nozzle_z = tip)`` and checked by an independent FK round trip:
|Rᵀ(tip − t) − p| ≤ POS_TOL_MM and ∠(R·n, +Z) ≤ ORI_TOL_DEG.

A contour is MAPPED only if EVERY vertex maps (no actuator / workspace / beam /
tilt limit, round trip within tolerance). Unreachable contours are a proven
kinematic result (``CONTOUR_UNREACHABLE``), not a mapping failure. Anything that
makes the mapping itself undefined (no placement, non-finite / downward normal,
orientation solve not converged, round trip outside tolerance, nozzle tip not at the
model origin) is ``BLOCKED_PATH_MAPPING``.

Statuses (kept separate, never merged)
--------------------------------------
geometry       the VIS-03 label (GEOMETRY_OK / GEOMETRY_INVALID / UNRESOLVED) – a
               section-geometry statement only;
deposition     DEPOSITION_NOT_QUALIFIED (the VIS-03 step is not a layer height);
machine model  MODEL_MACHINE_VALIDATED only for travels whose every segment is
               NO_DETECTED_VIOLATION with all four certificates (TASK-02.7.6B);
workpiece      NOT_EVALUATED – the 02.7.6B checker has no workpiece / deposited
               material body, so a plan is never PRINT_TRAVEL_VALIDATED / GCODE_READY /
               SAFE;
physical       NOT_QUALIFIED; controller execution NOT_ESTABLISHED.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

from core import mesh_identity
from core.mesh_identity import file_sha256

try:
    from . import evolve_path as ep
    from . import evolve_operators as ops
    from ..slicing import reference_layer_sequence as rls
    from ..slicing import reference_plane_slicing as rps
except (ImportError, ValueError):  # unittest discovery from core/learning (top-level names)
    import importlib
    import importlib.util
    import evolve_path as ep  # noqa: E402
    import evolve_operators as ops  # noqa: E402
    _SL = Path(__file__).resolve().parents[1] / 'slicing'
    _PKG = '_evolve02b_slicing'          # private name: the repo-root ``core`` has no slicing
    if _PKG not in sys.modules:
        _spec = importlib.util.spec_from_file_location(
            _PKG, _SL / '__init__.py', submodule_search_locations=[str(_SL)])
        _pkg = importlib.util.module_from_spec(_spec)
        sys.modules[_PKG] = _pkg
        _spec.loader.exec_module(_pkg)
    rls = importlib.import_module(_PKG + '.reference_layer_sequence')
    rps = importlib.import_module(_PKG + '.reference_plane_slicing')
m5 = ep.m5                               # the very module object the optimizer uses

EVOLVE_02B_VERSION = 'EVOLVE_02B_V1'
PATHIR_VERSION = 'PATHIR_TRAVEL_V1'
MAPPING_VERSION = 'LAYER_NORMAL_TO_TOOL_AXIS_V1'
PLACEMENT_RULE = ('plate = (model − (x_c, y_c, z_min)) · 1; (x_c, y_c) = model XY bbox centre, '
                  'z_min = lowest vertex (viewport_gl._local_points, README v2.0.10)')

# tolerances of the mapping proof
POS_TOL_MM = 1e-9
ORI_TOL_DEG = 1e-9
NEWTON_MAX_IT = 40
SOLVE_CENTER_Z_MM = -150.0      # any in-range common shift: the orientation does not depend on it

# mapping statuses
MAPPED = 'MAPPED'
CONTOUR_UNREACHABLE = 'CONTOUR_UNREACHABLE'
ORIENTATION_UNREACHABLE = 'ORIENTATION_UNREACHABLE'
BLOCKED_PATH_MAPPING = 'BLOCKED_PATH_MAPPING'
LAYER_REJECTED_GEOMETRY = 'LAYER_REJECTED_GEOMETRY'
NOT_IN_WINDOW = 'NOT_IN_WINDOW'

# plan / travel statuses (separate axes)
MODEL_MACHINE_VALIDATED = 'MODEL_MACHINE_VALIDATED'
MODEL_MACHINE_NOT_VALIDATED = 'MODEL_MACHINE_NOT_VALIDATED'
PRINT_TRAVEL_VALIDATED = 'PRINT_TRAVEL_VALIDATED'     # never assigned in this generation
GCODE_READY = 'GCODE_READY'                           # never assigned
SAFE = 'SAFE'                                         # never assigned
NEVER_ASSIGNED = (PRINT_TRAVEL_VALIDATED, GCODE_READY, SAFE)
NOT_EVALUATED = 'NOT_EVALUATED'
DEPOSITION_NOT_QUALIFIED = 'DEPOSITION_NOT_QUALIFIED'
NO_FEASIBLE_SEED = ep.NO_FEASIBLE_SEED
NO_MAPPABLE_WINDOW = 'NO_MAPPABLE_WINDOW'
PLAN_OK = 'OK'

INTRA_LAYER, INTER_LAYER = 'INTRA_LAYER', 'INTER_LAYER'
START_VERTEX_RULE = ('first contour of the window: vertex 0 (VIS-03 chain start); every later '
                     'contour: the MAPPED vertex nearest (plate frame, euclidean) to the previous '
                     'anchor, ties → lowest index; a closed contour ends at its start vertex')
CONTOUR_ORDER_RULE = ('protected: layers in VIS-03 order; inside a layer the VIS-03 contour list '
                      'order; every contour of layer k precedes every contour of layer k+1')


class LayerTravelError(ValueError):
    pass


def sha(x):
    return ep.sha(x)


def array_sha256(a):
    a = np.ascontiguousarray(np.asarray(a))
    h = hashlib.sha256(str(a.dtype).encode() + str(a.shape).encode())
    h.update(a.tobytes())
    return h.hexdigest()


def mesh_sha256(md):
    """Versioned representation SHA-256, shared with sequences and PATH-BRIDGE."""
    return (md.representation_sha256 if isinstance(md, rps.MeshData)
            else mesh_identity.representation_sha256(md))


def _angle_deg(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return math.degrees(math.atan2(float(np.linalg.norm(np.cross(a, b))), float(np.dot(a, b))))


# ---------------------------------------------------------------------------
# placement (model → plate)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ModelPlacement:
    offset: tuple                       # (x_c, y_c, z_min) in model mm
    scale: float = 1.0
    rule: str = PLACEMENT_RULE

    @classmethod
    def from_mesh(cls, md):
        b = np.asarray(md.bounds, dtype=float)
        return cls((float((b[0, 0] + b[1, 0]) / 2.0), float((b[0, 1] + b[1, 1]) / 2.0),
                    float(b[0, 2])))

    def model_to_plate(self, pts):
        return (np.asarray(pts, dtype=float) - np.asarray(self.offset)) * self.scale

    def plate_to_model(self, pts):
        return np.asarray(pts, dtype=float) / self.scale + np.asarray(self.offset)

    def to_json(self):
        return {'offset_mm': list(self.offset), 'offset_hex': [float(v).hex() for v in self.offset],
                'scale': self.scale, 'rule': self.rule, 'kind': 'TRANSLATION_ONLY'}


# ---------------------------------------------------------------------------
# plate orientation for a layer normal and the vertex mapping
# ---------------------------------------------------------------------------

def _plate_normal_from_xy(x):
    r2 = float(x @ x)
    if r2 >= 1.0:
        raise LayerTravelError('plate normal not upward')
    return np.array([x[0], x[1], math.sqrt(1.0 - r2)])


def _tilt_rot(pn):
    tilt = math.degrees(math.atan2(math.hypot(pn[0], pn[1]), pn[2]))
    rot = 0.0 if tilt <= 1e-12 else math.degrees(math.atan2(pn[1], pn[0])) % 360.0
    return tilt, rot


def solve_plate_orientation(bed, layer_normal):
    """Plate normal (world, +Z up) such that the bed FK basis R maps the layer normal
    (plate frame) onto the vertical tool axis: R·n = +Z.

    Returns a dict with ``status`` MAPPED / ORIENTATION_UNREACHABLE /
    BLOCKED_PATH_MAPPING, the plate normal, requested tilt / rotation, the residual
    angle and the Newton iterations."""
    n = np.asarray(layer_normal, dtype=float)
    out = {'status': BLOCKED_PATH_MAPPING, 'layer_normal': n.tolist(), 'plate_normal': None,
           'tilt_deg': None, 'rotation_deg': None, 'residual_deg': None, 'iterations': 0,
           'reason': None}
    if n.shape != (3,) or not np.isfinite(n).all() or np.linalg.norm(n) < 1e-12:
        out['reason'] = 'NONFINITE_OR_ZERO_NORMAL'
        return out
    n = n / np.linalg.norm(n)
    if n[2] <= 0.0:
        out['reason'] = 'DOWNWARD_LAYER_NORMAL'
        return out
    layer_tilt = _angle_deg(n, (0.0, 0.0, 1.0))
    max_tilt = float(bed.max_tilt)
    if layer_tilt > max_tilt + 1e-9:
        out.update(status=ORIENTATION_UNREACHABLE, reason=f'TILT_LIMIT {layer_tilt:.6f}° > '
                   f'{max_tilt:g}°')
        return out
    ez = np.array([0.0, 0.0, 1.0])

    def residual(x):
        pn = _plate_normal_from_xy(x)
        tilt, rot = _tilt_rot(pn)
        st = bed.inverse_kinematics(SOLVE_CENTER_Z_MM, tilt, rot)
        return (st.basis @ n)[:2], st, pn, tilt, rot

    x = np.array([-n[0], -n[1]])                     # minimal-rotation start (reflection)
    try:
        r, st, pn, tilt, rot = residual(x)
        it = 0
        while np.abs(r).max() > 1e-15 and it < NEWTON_MAX_IT:
            J = np.zeros((2, 2))
            h = 1e-7
            for k in range(2):
                d = x.copy()
                d[k] += h
                J[:, k] = (residual(d)[0] - r) / h
            x = x - np.linalg.solve(J, r)
            r, st, pn, tilt, rot = residual(x)
            it += 1
    except (ValueError, np.linalg.LinAlgError) as exc:
        msg = str(exc)
        if 'dőlés meghaladja' in msg or _limit_reason(msg) in ('ACTUATOR_LIMIT',
                                                               'MECHANICAL_LIMIT'):
            # a machine limit hit while solving (e.g. a layer exactly at the 30° limit)
            out.update(status=ORIENTATION_UNREACHABLE, reason='TILT_OR_ACTUATOR_LIMIT_IN_SOLVE',
                       detail=msg[:160])
        else:
            out['reason'] = f'ORIENTATION_SOLVE_FAILED: {msg[:160]}'
        return out
    res_deg = _angle_deg(st.basis @ n, ez)
    out.update(plate_normal=pn.tolist(), tilt_deg=tilt, rotation_deg=rot, residual_deg=res_deg,
               iterations=it, plate_tilt_deg=float(st.tilt_deg), yaw_deg=float(math.degrees(
                   math.atan2(st.basis[1, 0], st.basis[0, 0]))))
    if res_deg > ORI_TOL_DEG:
        out['reason'] = f'ORIENTATION_RESIDUAL {res_deg:.3e}°'
        return out
    if float(st.tilt_deg) > max_tilt + 1e-9:
        out.update(status=ORIENTATION_UNREACHABLE, reason=f'PLATE_TILT_LIMIT {st.tilt_deg:.6f}°')
        return out
    out['status'] = MAPPED
    return out


def _limit_reason(msg):
    m = msg.lower()
    if 'z1=' in m or 'z2=' in m or 'z3=' in m or 'aktuátor' in m:
        return 'ACTUATOR_LIMIT'
    if 'kereszthíd' in m:
        return 'BEAM_LIMIT'
    if 'munkatér' in m:
        return 'WORKSPACE_LIMIT'
    if 'teleszkóp' in m:
        return 'MECHANICAL_LIMIT'
    return 'KINEMATIC_LIMIT'


class ContourMapper:
    """Maps plate-frame contour vertices to 5D machine states (X, Y, Z1, Z2, Z3) with the
    profile kinematics only (no collision check here – that is the 02.7.6B engine's)."""

    def __init__(self, engine):
        self.engine = engine
        self.bed = engine.bed
        self.machine = engine.profile.fresh_machine()
        self.tip_z = ep.nozzle_tip_model_z(engine)
        self._orient = {}

    def orientation(self, layer_normal):
        key = tuple(float(v).hex() for v in layer_normal)
        if key not in self._orient:
            self._orient[key] = solve_plate_orientation(self.bed, layer_normal)
        return self._orient[key]

    def map_point(self, p_plate, orient):
        """(q, info). q is None when the point cannot be reached / mapped."""
        info = {'status': BLOCKED_PATH_MAPPING, 'reason': None, 'pos_err_mm': None,
                'ori_err_deg': None}
        if orient['status'] != MAPPED:
            info.update(status=orient['status'], reason=orient['reason'])
            return None, info
        if abs(self.tip_z) > 0.0:
            info['reason'] = f'NOZZLE_TIP_NOT_AT_MODEL_ORIGIN {self.tip_z}'
            return None, info
        p = np.asarray(p_plate, dtype=float)
        if p.shape != (3,) or not np.isfinite(p).all():
            info['reason'] = 'NONFINITE_POINT'
            return None, info
        m = self.machine
        try:
            m.apply_local_target(p, np.asarray(orient['plate_normal']), nozzle_z=self.tip_z)
        except (ValueError, FloatingPointError) as exc:
            info.update(status=CONTOUR_UNREACHABLE, reason=_limit_reason(str(exc)),
                        detail=str(exc)[:160])
            return None, info
        q = (float(m.head.x), float(m.head.y)) + tuple(float(v) for v in m.bed.motors)
        # independent FK round trip on the ENGINE's bed (same profile)
        try:
            st = self.bed.forward_kinematics(np.asarray(q[2:], dtype=float))
        except ValueError as exc:
            info.update(status=CONTOUR_UNREACHABLE, reason=_limit_reason(str(exc)),
                        detail=str(exc)[:160])
            return None, info
        tip = np.array([q[0], q[1], self.tip_z])
        back = st.basis.T @ (tip - st.reference_point_world)
        n = np.asarray(orient['layer_normal'], dtype=float)
        n = n / np.linalg.norm(n)
        pos_err = float(np.linalg.norm(back - p))
        ori_err = _angle_deg(st.basis @ n, (0.0, 0.0, 1.0))
        info.update(pos_err_mm=pos_err, ori_err_deg=ori_err)
        lo, hi = self.engine.lower, self.engine.upper
        if not all(lo <= v <= hi for v in q[2:]) or not (
                self.engine.ws_x[0] <= q[0] <= self.engine.ws_x[1] and
                self.engine.ws_y[0] <= q[1] <= self.engine.ws_y[1]):
            info.update(status=CONTOUR_UNREACHABLE, reason='LIMIT_AFTER_SNAP')
            return None, info
        if pos_err > POS_TOL_MM or ori_err > ORI_TOL_DEG:
            info['reason'] = f'ROUND_TRIP pos {pos_err:.3e} mm, ori {ori_err:.3e}°'
            return None, info
        info['status'] = MAPPED
        return q, info

    def map_contour(self, pts_plate, orient, keep_states=False):
        """Every vertex; MAPPED only if all vertices map."""
        res = {'status': MAPPED, 'vertices': int(len(pts_plate)), 'mapped': 0,
               'reasons': Counter(), 'first_failure': None, 'max_pos_err_mm': 0.0,
               'max_ori_err_deg': 0.0}
        states = [] if keep_states else None
        for i, p in enumerate(pts_plate):
            q, info = self.map_point(p, orient)
            if q is None:
                res['reasons'][info['reason'] or info['status']] += 1
                if res['first_failure'] is None:
                    res['first_failure'] = {'vertex': i, 'plate_xyz': [float(v) for v in p],
                                            'status': info['status'], 'reason': info['reason'],
                                            'detail': info.get('detail')}
                # the worst status wins: BLOCKED > UNREACHABLE
                if info['status'] == BLOCKED_PATH_MAPPING:
                    res['status'] = BLOCKED_PATH_MAPPING
                elif res['status'] == MAPPED:
                    res['status'] = info['status']
                if states is not None:
                    states.append(None)
                continue
            res['mapped'] += 1
            res['max_pos_err_mm'] = max(res['max_pos_err_mm'], info['pos_err_mm'])
            res['max_ori_err_deg'] = max(res['max_ori_err_deg'], info['ori_err_deg'])
            if states is not None:
                states.append(q)
        res['reasons'] = dict(res['reasons'])
        return res, states


# ---------------------------------------------------------------------------
# references
# ---------------------------------------------------------------------------

def contour_id_for(sequence_id, layer_id, contour_index, points_sha):
    return 'ctr-' + sha({'sequence': sequence_id, 'layer': layer_id, 'index': int(contour_index),
                         'points_sha256': points_sha})[:20]


@dataclass(frozen=True)
class ContourRef:
    contour_id: str
    layer_id: str
    layer_index: int
    contour_index: int
    closed: bool
    nesting_depth: int
    vertices: int
    points_sha256: str
    length_mm: float

    def to_json(self):
        return asdict(self)


def contour_refs(seq, layer):
    out = []
    for ci, c in enumerate(layer.slice_result.contours):
        ps = array_sha256(np.asarray(c.points, dtype=np.float64))
        out.append(ContourRef(contour_id_for(seq.sequence_id, layer.layer_id, ci, ps),
                              layer.layer_id, int(layer.index), ci, bool(c.closed),
                              int(c.nesting_depth), int(len(c.points)), ps,
                              round(float(c.length_mm), 9)))
    return out


def layer_plane_plate(layer, placement):
    """(origin, unit normal) of the layer plane in the plate frame."""
    o = placement.model_to_plate(np.asarray(layer.plane_origin, dtype=float))
    n = np.asarray(layer.plane_normal, dtype=float)
    return o, n / np.linalg.norm(n)


# ---------------------------------------------------------------------------
# whole-sequence mapping table
# ---------------------------------------------------------------------------

def map_sequence(mapper, seq, placement, layers=None):
    """Per layer / contour mapping result (no states kept)."""
    rows = []
    for L in seq.layers:
        if layers is not None and L.index not in layers:
            continue
        o = mapper.orientation(L.plane_normal)
        row = {'layer_id': L.layer_id, 'index': L.index, 'geometric_status': L.geometric_status,
               'tilt_deg': L.tilt_deg, 'direction_id': L.direction_id,
               'orientation': {k: o.get(k) for k in ('status', 'tilt_deg', 'rotation_deg',
                                                     'residual_deg', 'iterations', 'reason',
                                                     'plate_tilt_deg', 'yaw_deg')},
               'contours': []}
        for ref, c in zip(contour_refs(seq, L), L.slice_result.contours):
            if not c.closed:
                row['contours'].append({'contour_id': ref.contour_id, 'status':
                                        BLOCKED_PATH_MAPPING, 'reason': 'OPEN_CHAIN'})
                continue
            res, _ = mapper.map_contour(placement.model_to_plate(c.points), o)
            row['contours'].append({'contour_id': ref.contour_id, **res})
        sts = [c['status'] for c in row['contours']]
        if L.geometric_status != rls.GEOMETRY_OK:
            row['layer_mapping'] = LAYER_REJECTED_GEOMETRY
        elif not sts:
            row['layer_mapping'] = BLOCKED_PATH_MAPPING
        elif all(s == MAPPED for s in sts):
            row['layer_mapping'] = MAPPED
        elif BLOCKED_PATH_MAPPING in sts:
            row['layer_mapping'] = BLOCKED_PATH_MAPPING
        else:
            row['layer_mapping'] = CONTOUR_UNREACHABLE
        rows.append(row)
    return rows


def mapping_summary(rows):
    c = Counter(r['layer_mapping'] for r in rows)
    cc = Counter(x['status'] for r in rows for x in r['contours'])
    errs = [x.get('max_pos_err_mm') for r in rows for x in r['contours']
            if x.get('status') == MAPPED]
    oerr = [x.get('max_ori_err_deg') for r in rows for x in r['contours']
            if x.get('status') == MAPPED]
    reasons = Counter()
    for r in rows:
        for x in r['contours']:
            for k, v in (x.get('reasons') or {}).items():
                reasons[k] += v
    return {'layers': dict(c), 'contours': dict(cc), 'vertex_failure_reasons': dict(reasons),
            'mapped_vertices': int(sum(x.get('mapped', 0) for r in rows for x in r['contours'])),
            'vertices': int(sum(x.get('vertices', 0) for r in rows for x in r['contours'])),
            'max_pos_err_mm': max(errs) if errs else None,
            'max_ori_err_deg': max(oerr) if oerr else None,
            'blocked_path_mapping': cc.get(BLOCKED_PATH_MAPPING, 0)}


def select_window(seq, rows, width=4):
    """Window of ``width`` consecutive layers whose layers are GEOMETRY_OK, whose
    adjacent pairs are VALID and whose every contour is MAPPED; preference (documented):
    windows with a contour topology event, then the largest total orientation change
    (rounded to 1e-6°), then the lowest start index. None if no window qualifies."""
    by = {r['index']: r for r in rows}
    pair = {(p.lower_index, p.upper_index): p for p in seq.pairs}
    best = None
    for s in range(0, len(seq.layers) - width + 1):
        idx = list(range(s, s + width))
        if not all(i in by and by[i]['layer_mapping'] == MAPPED for i in idx):
            continue
        ps = [pair.get((i, i + 1)) for i in idx[:-1]]
        if any(p is None or p.status != rls.PAIR_VALID for p in ps):
            continue
        events = sum(p.splits + p.merges + p.appeared + p.vanished for p in ps)
        orient = sum(p.normal_angle_deg for p in ps)
        key = (0 if events > 0 else 1, -round(orient, 6), s)
        if best is None or key < best[0]:
            best = (key, idx, events, orient)
    if best is None:
        return None
    return {'layers': best[1], 'topology_events': best[2],
            'orientation_change_deg': round(best[3], 9), 'width': width,
            'rule': 'GEOMETRY_OK + VALID pairs + every contour MAPPED; prefer topology event, '
                    'then largest orientation change, then lowest start'}


def find_window(seq, mapper, placement, width=4):
    """Same choice as ``select_window(seq, map_sequence(...))`` but maps only the
    layers of candidate windows, in preference order (lazy; identical result)."""
    pair = {(p.lower_index, p.upper_index): p for p in seq.pairs}
    cands = []
    for s in range(0, len(seq.layers) - width + 1):
        idx = list(range(s, s + width))
        if any(seq.layers[i].geometric_status != rls.GEOMETRY_OK for i in idx):
            continue
        ps = [pair.get((i, i + 1)) for i in idx[:-1]]
        if any(p is None or p.status != rls.PAIR_VALID for p in ps):
            continue
        events = sum(p.splits + p.merges + p.appeared + p.vanished for p in ps)
        orient = sum(p.normal_angle_deg for p in ps)
        cands.append(((0 if events > 0 else 1, -round(orient, 6), s), idx, events, orient))
    memo = {}
    for key, idx, events, orient in sorted(cands, key=lambda c: c[0]):
        ok = True
        for i in idx:
            if i not in memo:
                memo[i] = map_sequence(mapper, seq, placement, layers={i})[0]['layer_mapping']
            if memo[i] != MAPPED:
                ok = False
                break
        if ok:
            return {'layers': idx, 'topology_events': events,
                    'orientation_change_deg': round(orient, 9), 'width': width,
                    'rule': 'GEOMETRY_OK + VALID pairs + every contour MAPPED; prefer topology '
                            'event, then largest orientation change, then lowest start'}
    return None


# ---------------------------------------------------------------------------
# the layer travel problem (protected order, anchors, travels)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ContourAnchor:
    contour_id: str
    vertex_index: int
    plate_xyz: tuple
    q: tuple

    def to_json(self):
        return {'contour_id': self.contour_id, 'vertex_index': self.vertex_index,
                'plate_xyz': list(self.plate_xyz), 'q': list(self.q), 'q_hex': ep.qhex(self.q)}


@dataclass(frozen=True)
class TravelSpec:
    travel_id: str
    index: int
    kind: str
    from_contour: str
    to_contour: str
    problem: ep.PathProblem

    def to_json(self):
        return {'travel_id': self.travel_id, 'index': self.index, 'kind': self.kind,
                'from_contour': self.from_contour, 'to_contour': self.to_contour,
                'problem': self.problem.to_json()}


@dataclass
class LayerTravelProblem:
    name: str
    model: dict                 # name, label, model_id, mesh_sha256, source_file_sha256
    placement: ModelPlacement
    sequence: dict              # sequence_id, mode, params, status, layer_count
    window: dict
    layers: list                # compact layer records (window only)
    contours: list              # ContourRef (window only)
    precedence: list            # [contour_id_a, contour_id_b] (a before b)
    anchors: list               # ContourAnchor in operation order
    travels: list               # TravelSpec
    mapping: dict               # window mapping summary
    machine: dict
    lifts_mm: tuple = (5.0, 15.0)

    def to_json(self):
        return {'name': self.name, 'version': EVOLVE_02B_VERSION, 'model': self.model,
                'placement': self.placement.to_json(), 'sequence': self.sequence,
                'window': self.window, 'layers': self.layers,
                'contours': [c.to_json() for c in self.contours],
                'precedence': self.precedence, 'anchors': [a.to_json() for a in self.anchors],
                'travels': [t.to_json() for t in self.travels], 'mapping': self.mapping,
                'machine': self.machine, 'lifts_mm': list(self.lifts_mm),
                'mapping_version': MAPPING_VERSION, 'start_vertex_rule': START_VERTEX_RULE,
                'contour_order_rule': CONTOUR_ORDER_RULE}

    @property
    def problem_sha256(self):
        return sha(self.to_json())


def machine_record(engine):
    ident = engine.identity
    return {'profile': engine.profile.name, 'machine_fingerprint': ident['machine_fingerprint'],
            'config_sha256': ident['config_sha256'], 'engine_sha256': engine.engine_sha256,
            'rule': m5.JOINT_LINEAR_5D, 'nozzle_tip_model_z_mm': ep.nozzle_tip_model_z(engine),
            'actuator_mm': [engine.lower, engine.upper], 'workspace_x': list(engine.ws_x),
            'workspace_y': list(engine.ws_y), 'max_tilt_deg': float(engine.bed.max_tilt)}


def build_layer_travel_problem(name, engine, mapper, md, model, seq, window, rows=None,
                               lifts_mm=(5.0, 15.0), placement=None):
    """Anchors + travels for the window. Raises LayerTravelError(BLOCKED_PATH_MAPPING /
    LAYER_REJECTED_GEOMETRY / CONTOUR_UNREACHABLE) instead of inventing states."""
    if placement is None:
        raise LayerTravelError(BLOCKED_PATH_MAPPING + ': no model placement')
    if window is None:
        raise LayerTravelError(NO_MAPPABLE_WINDOW)
    mesh_hash = rls.require_matching_mesh(seq, md)
    if model.get('mesh_sha256', mesh_hash) != mesh_hash:
        raise mesh_identity.ModelIdentityError(
            'MODEL_FINGERPRINT_MISMATCH', mesh_hash, model['mesh_sha256'])
    model = {**model, 'model_id': seq.model_id, 'mesh_sha256': mesh_hash,
             'mesh_fingerprint_version': mesh_identity.REPRESENTATION_VERSION}
    idx = list(window['layers'])
    layers = [seq.layers[i] for i in idx]
    for L in layers:
        if L.geometric_status != rls.GEOMETRY_OK:
            raise LayerTravelError(f'{LAYER_REJECTED_GEOMETRY}: {L.layer_id} '
                                   f'{L.geometric_status}')
    pair = {(p.lower_index, p.upper_index): p for p in seq.pairs}
    for a, b in zip(idx, idx[1:]):
        p = pair.get((a, b))
        if p is None or p.status != rls.PAIR_VALID:
            raise LayerTravelError(f'{LAYER_REJECTED_GEOMETRY}: pair {a}-{b} '
                                   f'{None if p is None else p.status}')
    refs, recs, anchors, prec = [], [], [], []
    prev_anchor_plate = None
    layer_recs = []
    mapping_rows = []
    for L in layers:
        o = mapper.orientation(L.plane_normal)
        lr = contour_refs(seq, L)
        porig, pn = layer_plane_plate(L, placement)
        layer_recs.append({'layer_id': L.layer_id, 'index': L.index, 'tilt_deg': L.tilt_deg,
                           'direction_id': L.direction_id, 'azimuth_deg': L.azimuth_deg,
                           'plane_origin_model': [float(v) for v in L.plane_origin],
                           'plane_normal': [float(v) for v in L.plane_normal],
                           'plane_origin_plate': porig.tolist(),
                           'geometric_status': L.geometric_status,
                           'deposition_status': DEPOSITION_NOT_QUALIFIED,
                           'manufacturability_status': L.manufacturability_status,
                           'plate_orientation': {k: o.get(k) for k in (
                               'status', 'plate_normal', 'tilt_deg', 'rotation_deg',
                               'residual_deg', 'iterations', 'yaw_deg')},
                           'contour_ids': [r.contour_id for r in lr]})
        for ref, c in zip(lr, L.slice_result.contours):
            if not c.closed:
                raise LayerTravelError(f'{BLOCKED_PATH_MAPPING}: open chain {ref.contour_id}')
            pts = placement.model_to_plate(c.points)
            res, states = mapper.map_contour(pts, o, keep_states=True)
            mapping_rows.append({'contour_id': ref.contour_id, **res})
            if res['status'] != MAPPED:
                raise LayerTravelError(f"{res['status']}: {ref.contour_id} "
                                       f"{res['first_failure']}")
            if prev_anchor_plate is None:
                vi = 0
            else:
                d = np.linalg.norm(pts - prev_anchor_plate, axis=1)
                vi = int(np.argmin(d))
            anchors.append(ContourAnchor(ref.contour_id, vi, tuple(float(v) for v in pts[vi]),
                                         tuple(states[vi])))
            prev_anchor_plate = pts[vi]
            refs.append(ref)
    # protected precedence: inside a layer the list order; layer k before layer k+1
    by_layer = {}
    for r in refs:
        by_layer.setdefault(r.layer_index, []).append(r.contour_id)
    order = [by_layer[i] for i in idx]
    for ids in order:
        prec += [[a, b] for a, b in zip(ids, ids[1:])]
    for lo, up in zip(order, order[1:]):
        prec += [[a, b] for a in lo for b in up]
    seq_rec = {'sequence_id': seq.sequence_id, 'model_id': seq.model_id,
               'mode': seq.params.mode, 'params': seq.params.canonical(),
               'status': seq.status(), 'layer_count': len(seq.layers),
               'layer_distance_mm': seq.summary()['layer_distance_mm']}
    base = {'name': name, 'model': model, 'sequence': seq_rec['sequence_id'],
            'window': idx, 'placement': placement.to_json()}
    travels = []
    for k, (a, b) in enumerate(zip(anchors, anchors[1:])):
        la = next(r.layer_index for r in refs if r.contour_id == a.contour_id)
        lb = next(r.layer_index for r in refs if r.contour_id == b.contour_id)
        tid = 'trv-' + sha({'base': base, 'from': a.to_json(), 'to': b.to_json(), 'k': k})[:16]
        prob = ep.PathProblem(
            name=f'{name}:T{k}', start_q=a.q, goal_q=b.q,
            seeds=tuple(ops.retract_seed(a.q, b.q, d) for d in lifts_mm),
            description=f'{a.contour_id}[{a.vertex_index}] → {b.contour_id}[{b.vertex_index}]')
        travels.append(TravelSpec(tid, k, INTRA_LAYER if la == lb else INTER_LAYER,
                                  a.contour_id, b.contour_id, prob))
    msum = {'contours': len(refs), 'vertices': int(sum(r['vertices'] for r in mapping_rows)),
            'mapped_vertices': int(sum(r['mapped'] for r in mapping_rows)),
            'max_pos_err_mm': max(r['max_pos_err_mm'] for r in mapping_rows),
            'max_ori_err_deg': max(r['max_ori_err_deg'] for r in mapping_rows),
            'all_mapped': all(r['status'] == MAPPED for r in mapping_rows)}
    return LayerTravelProblem(name=name, model=model, placement=placement, sequence=seq_rec,
                              window=window, layers=layer_recs, contours=refs,
                              precedence=prec, anchors=anchors, travels=travels,
                              mapping=msum, machine=machine_record(engine),
                              lifts_mm=tuple(lifts_mm))


def precedence_ok(order_ids, precedence):
    pos = {c: i for i, c in enumerate(order_ids)}
    return all(a in pos and b in pos and pos[a] < pos[b] for a, b in precedence)


# ---------------------------------------------------------------------------
# statuses
# ---------------------------------------------------------------------------

def travel_status(best_eval, fresh_ok):
    """MODEL_MACHINE_VALIDATED only for a feasible best whose fresh re-check passed."""
    ok = (best_eval is not None and best_eval.get('status') == ep.FEASIBLE_MODEL and
          all(ep.segment_feasible({'status': s['status'], 'certificates': s['certificates']})
              for s in best_eval.get('segments', [])) and bool(fresh_ok))
    return MODEL_MACHINE_VALIDATED if ok else MODEL_MACHINE_NOT_VALIDATED


def qualify_plan(travel_statuses, mapping_all, layers_geometry_ok, workpiece_certificate=None):
    """Plan statuses on separate axes. The TASK-02.7.6B checker has no workpiece /
    deposited-material body; whatever is passed as ``workpiece_certificate`` (e.g. a
    02.7.6B evaluation) cannot certify the workpiece, so the plan never becomes
    PRINT_TRAVEL_VALIDATED / GCODE_READY / SAFE in this generation."""
    machine = MODEL_MACHINE_VALIDATED if (travel_statuses and all(
        s == MODEL_MACHINE_VALIDATED for s in travel_statuses) and mapping_all and
        layers_geometry_ok) else MODEL_MACHINE_NOT_VALIDATED
    wp_reason = ('NO_WORKPIECE_VALIDATOR' if workpiece_certificate is None else
                 'WORKPIECE_GEOMETRY_NOT_IN_VALIDATOR')
    return {'plan_status': machine, 'machine_model': machine,
            'geometry': 'GEOMETRY_OK' if layers_geometry_ok else 'NOT_GEOMETRY_OK',
            'geometry_note': 'VIS-03 metszetgeometriai címke; nem gyárthatóság',
            'deposition': DEPOSITION_NOT_QUALIFIED,
            'manufacturability': NOT_EVALUATED,
            'workpiece_collision': NOT_EVALUATED, 'workpiece_reason': wp_reason,
            'print_travel': 'NOT_' + PRINT_TRAVEL_VALIDATED,
            'physical_qualification': ep.QUALIFICATION,
            'controller_execution': ep.CONTROLLER_EXECUTION,
            'physical_motion_permit': False, 'gcode': 'NOT_GENERATED'}


# ---------------------------------------------------------------------------
# relative-path diagnostics (informational only)
# ---------------------------------------------------------------------------

def rel_length(engine, cand, n):
    tot = 0.0
    for q0, q1 in cand.segments():
        seg = engine.segment(q0, q1, cand.context.rule, cand.context.clearance_mm,
                             extrusion_mm=cand.context.extrusion_mm)
        pts = ep.relative_nozzle_points(engine, seg, n)
        tot += float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
    return tot


def height_above_plane(engine, cand, plane_origin, plane_normal, n=64):
    """min / max signed height of the relative nozzle path over the plane (plate frame);
    interior samples only (u in (0, 1) of the whole path). Informational: the
    workpiece is NOT modelled by the validator."""
    o, nn = np.asarray(plane_origin, float), np.asarray(plane_normal, float)
    hs = []
    segs = cand.segments()
    for k, (q0, q1) in enumerate(segs):
        seg = engine.segment(q0, q1, cand.context.rule, cand.context.clearance_mm,
                             extrusion_mm=cand.context.extrusion_mm)
        pts = ep.relative_nozzle_points(engine, seg, n)
        lo = 1 if k == 0 else 0
        hi = n if k == len(segs) - 1 else n + 1
        hs += [float((p - o) @ nn) for p in pts[lo:hi]]
    if not hs:
        return None
    return {'min_mm': min(hs), 'max_mm': max(hs), 'samples': len(hs)}


# ---------------------------------------------------------------------------
# PathIR (internal plan; NOT G-code)
# ---------------------------------------------------------------------------

def path_ir(problem, travel_results, statuses):
    """Canonical, controller-independent internal plan. ``travel_results``: one dict per
    travel (same order): candidate (PathCandidate json), evaluation segments, status, F,
    objectives, diagnostics."""
    ops_list = []
    anchors = {a.contour_id: a for a in problem.anchors}
    for k, a in enumerate(problem.anchors):
        ops_list.append({'op': 'CONTOUR', 'contour_id': a.contour_id,
                         'start_vertex': a.vertex_index, 'anchor': a.to_json(),
                         'closed_contour_ends_at_start': True,
                         'extrusion': 'NOT_GENERATED'})
        if k < len(problem.travels):
            t, r = problem.travels[k], travel_results[k]
            cand = r['candidate']
            ops_list.append({
                'op': 'TRAVEL', 'travel_id': t.travel_id, 'kind': t.kind,
                'from_contour': t.from_contour, 'to_contour': t.to_contour,
                'rule': cand['context']['rule'], 'extrusion_mm': cand['context']['extrusion_mm'],
                'motion_kind': cand['context']['kind'],
                'start_q_hex': cand['start_q_hex'], 'goal_q_hex': cand['goal_q_hex'],
                'waypoints': cand['waypoints'], 'waypoints_hex': cand['waypoints_hex'],
                'candidate_id': cand['candidate_id'],
                'segments': [{'segment_id': s['segment_id'], 'status': s['status'],
                              'certificates': s['certificates']} for s in r['segments']],
                'status': r['status'], 'objectives': r.get('objectives'),
                'F': r.get('F'), 'baseline_F': r.get('baseline_F'),
                'normalisation': r.get('normalisation')})
            assert anchors[t.from_contour].q == tuple(ep.q_from_hex(cand['start_q_hex']))
    body = {
        'pathir_version': PATHIR_VERSION, 'kind': 'TRAVEL_PLAN', 'not_gcode': True,
        'controller_specific': False, 'units': 'mm, deg',
        'frames': {
            'model': 'mesh / VIS-03 coordinates, +Z up',
            'plate': 'rigid build plate (bed FK basis), +Z up, top at z = 0; '
                     'plate = model − placement.offset',
            'kinematic_model': 'profile internal frame, +Z up, nozzle tip z = 0',
            'world': 'configuration world, +Z DOWN (MachineProfile.model_to_world)',
            'q': 'machine state (X, Y, Z1, Z2, Z3) mm; Z1–Z3 down-positive actuator values',
            'tool_axis': 'vertical (+Z kinematic model); layer normal is mapped onto it'},
        'machine': problem.machine, 'model': problem.model,
        'placement': problem.placement.to_json(), 'sequence': problem.sequence,
        'window': problem.window, 'layers': problem.layers,
        'contours': [c.to_json() for c in problem.contours],
        'precedence': problem.precedence, 'operations': ops_list,
        'mapping_version': MAPPING_VERSION, 'mapping': problem.mapping,
        'problem_sha256': problem.problem_sha256, 'statuses': statuses,
    }
    body['content_sha256'] = sha(body)
    body['plan_id'] = 'pir-' + body['content_sha256'][:20]
    return body


REQUIRED_PATHIR_KEYS = ('pathir_version', 'kind', 'not_gcode', 'machine', 'model', 'placement',
                        'sequence', 'layers', 'contours', 'precedence', 'operations',
                        'statuses', 'content_sha256', 'plan_id')


def check_path_ir(d, resolver=None):
    """Self-contained read-back check (json only). ``resolver(contour_ref) -> points
    sha256 or None`` optionally re-derives the referenced contour geometry."""
    errs = []
    for k in REQUIRED_PATHIR_KEYS:
        if k not in d:
            errs.append('MISSING:' + k)
    if errs:
        return errs
    body = {k: v for k, v in d.items() if k not in ('content_sha256', 'plan_id')}
    if sha(body) != d['content_sha256']:
        errs.append('CONTENT_HASH')
    if d['pathir_version'] != PATHIR_VERSION or d['kind'] != 'TRAVEL_PLAN' or \
            d['not_gcode'] is not True:
        errs.append('KIND')
    if d['statuses'].get('plan_status') in NEVER_ASSIGNED or \
            d['statuses'].get('print_travel') in NEVER_ASSIGNED:
        errs.append('FORBIDDEN_STATUS')
    cids = [c['contour_id'] for c in d['contours']]
    order = [o['contour_id'] for o in d['operations'] if o['op'] == 'CONTOUR']
    if sorted(order) != sorted(cids):
        errs.append('CONTOUR_SET')
    if not precedence_ok(order, d['precedence']):
        errs.append('PRECEDENCE')
    prev = None
    for o in d['operations']:
        if o['op'] == 'CONTOUR':
            if prev is not None and prev['op'] == 'TRAVEL' and \
                    prev['goal_q_hex'] != o['anchor']['q_hex']:
                errs.append('TRAVEL_GOAL_ANCHOR')
        elif o['op'] == 'TRAVEL':
            if prev is None or prev['op'] != 'CONTOUR' or \
                    prev['anchor']['q_hex'] != o['start_q_hex']:
                errs.append('TRAVEL_START_ANCHOR')
            if o['extrusion_mm'] != 0.0 or o['motion_kind'] != ep.TRAVEL:
                errs.append('NOT_E0_TRAVEL')
        else:
            errs.append('UNKNOWN_OP:' + str(o['op']))
        prev = o
    if resolver is not None:
        for c in d['contours']:
            got = resolver(c)
            if got != c['points_sha256']:
                errs.append('CONTOUR_REF:' + c['contour_id'])
    return errs


__all__ = [n for n in dir() if not n.startswith('_')]
