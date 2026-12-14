"""TASK-MATH-20 – bounded integration of M19 deposition records with the five-axis chain.

Kernel ``NONPLANAR_MOTION_BRIDGE_V1``. Opt-in and standalone: no live caller, no default
changed, no profile edit, no G-code, no machine command; physical status NOT_QUALIFIED,
controller execution NOT_ESTABLISHED. It does NOT pass a nonplanar layer to the planar
PATH-BRIDGE API (one normal per layer); it reuses that API's building blocks per span.

Frames (config-v1.2, unchanged)
-------------------------------
model    the mesh / M18 / M19 frame (mm, +Z up).
plate    rigid build plate, +Z up, plate top z = 0; reached by the translation-only
         EVOLVE-02B / PATH-BRIDGE ``ModelPlacement`` (normals unchanged).
kin.     the profile's internal frame (+Z up, nozzle tip at z = 0); world is +Z DOWN.
q        (X, Y, Z1, Z2, Z3) mm, Z actuators down-positive, limits [7, 300] mm; joint
         datum +7 = −13 (highest level plate top) + 20 (joint → plate top along n).
Targets  M19 bead centreline (mid-slab) → bead top (+ν_hi n) → TCP = top + clearance·n.
         The TCP is placed under the vertical nozzle with the plate pose R·n = +Z
         (``ContourMapper``: profile IK + independent FK round trip). The 30° field cap
         of M18 is not reachability: the real actuator / workspace limits decide.

Spans (fixed-orientation deposition)
-------------------------------------
One accepted M19 bead = one span on one patch: constant normal ⇒ the plate pose is
fixed. PATH-BRIDGE ``_fixed_pose_contour`` keeps the motors of the first end; the
executed law is ``JOINT_LINEAR_5D`` with q0[2:] == q1[2:] (only X, Y move), so the plate
frame is fixed and both the target and the actual plate-local tip are affine in u: the
whole-span position error is bounded by the larger end error (PROVEN), the orientation
error is constant. This is fixed-orientation deposition, never simultaneous deposition.
Tip clearance over the span is proven only if clearance − position bound > the PATH-BRIDGE
numeric margin; zero clearance (intentional contact) is therefore UNRESOLVED here.

Certificates (separate scopes, never merged)
--------------------------------------------
MACHINE    ``Motion5DEngine.evaluate`` (TASK-02.7.6B, GEOM_BOUND_5D / GEOM_BOUND_V2,
           unchanged): machine body pairs only, all four certificates required; its
           excluded pairs (planned nozzle–plate contact, structural connections) and
           unchecked components (missing geometry) are reported, never extended.
WORKPIECE  head bodies vs deposited material, two sufficient proofs, either one closes:
           (a) ``WorkpieceModel.check_segment`` (PATH-BRIDGE 01B: sweep-AABB disjoint for a
           stationary / translating plate; sampling never certifies; it never checks the
           pending bead); (b) ``TIP_PLANE_SEPARATION_V1`` (this module): for a stationary or
           translating plate (common Z shift, basis unchanged) every material corner moves
           affinely, so max z over the move = max at the ends; the head moves in X / Y only,
           the nozzle is the registry box clipped at the tip plane (PATH-BRIDGE
           ``NOZZLE_ABOVE_TIP_CLIP_V1``) and heater block / head cover / beam lie above the
           tip plane, so material strictly below the tip plane (margin) is separated from
           them for the WHOLE move. The pending (growing) bead is covered only by (b).
           A rotating plate has no continuous workpiece proof: UNRESOLVED unless no
           material exists (vacuous). A sampled collision witness is a proven collision.
           Material ↔ frame / carriages / telescopes and material ↔ plate are NOT evaluated.
MODEL      the M19 record (support, region, material, tip point, cross-section).
E          M19 / M06 exact value per span; travel ΔE = 0; only committed spans add E.
TIME       TIME_LAW_UNRESOLVED: the profile has no velocity / acceleration / jerk / feed
           limits; only the geometric parameter u and dq/du are reported.

Chronology: one material history (declared prior beads first, with provenance, then
accepted spans). A span commits only if model, mapping, clearance, machine and workpiece
pass. Non-accepted M19 operations stay in the record (BLOCKED_BY_MODEL), knot transitions
stay BLOCKED (no extruding transition law), M19 TRAVEL placeholders are SUPERSEDED by E = 0
JOINT_LINEAR_5D travels validated here, and a bead supported by a non-committed bead is
BLOCKED_BY_PREDECESSOR. Plan acceptance needs every operation accepted; declared prior
material makes it CONDITIONAL. No SAFE / PRINTABLE label.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from core import mesh_identity                                         # M03
from core.learning import evolve_layer_travel as _travel               # placement, mapper
from core.learning import evolve_path as _evolve                       # 02.7.6B API gate
from core.machine import motion_5d as m5                               # continuous checker
from . import deposition_geometry as _geometry                         # WorkpieceModel, beads
from . import deposition_path as _bridge                               # fixed pose, certs
from . import deposition_process as _process                           # flat-support reference
from . import extrusion_math as m06
from . import nonplanar_deposition as m19

KERNEL_VERSION = 'NONPLANAR_MOTION_BRIDGE_V1'
INTERPOLATION = m5.JOINT_LINEAR_5D
TIP_PLANE_RULE = 'TIP_PLANE_SEPARATION_V1'
TIME_LAW = 'TIME_LAW_UNRESOLVED'
PHYSICAL_STATUS = m5.QUALIFICATION
CONTROLLER = m5.CONTROLLER_EXECUTION
ACCEPTED, REJECTED, UNRESOLVED = 'ACCEPTED', 'REJECTED', 'UNRESOLVED'
BLOCKED_BY_MODEL = 'BLOCKED_BY_MODEL'
BLOCKED_BY_PREDECESSOR = 'BLOCKED_BY_PREDECESSOR'
BLOCKED_BY_TRAVEL = 'BLOCKED_BY_TRAVEL'
BLOCKED_TRANSITION = 'BLOCKED_TRANSITION'
SUPERSEDED = 'SUPERSEDED'
FORBIDDEN_LABELS = m19.FORBIDDEN_LABELS
HEAD_COMPONENTS = _geometry.HEAD_COMPONENTS
_MARGIN = _geometry._MARGIN_MM


class BridgeError(ValueError):
    """Refusal: stale / mismatched identity, unsupported policy, invalid input, budget."""

    def __init__(self, code, **diagnostics):
        self.code = code
        self.diagnostics = {'code': code, **diagnostics}
        detail = ', '.join(f'{k}={v!r}' for k, v in diagnostics.items())
        super().__init__(f'Nemsík mozgáshíd: {code}' + (f' ({detail})' if detail else ''))


def _vec(values):
    return [float(v) for v in values]


def _sha(data):
    text = json.dumps(data, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(',', ':'), default=m19._jsonable)
    return hashlib.sha256(text.encode('ascii')).hexdigest()


@dataclass(frozen=True)
class BridgePolicy:
    limits: _bridge.ContinuityLimits = field(default_factory=_bridge.ContinuityLimits)
    workpiece_cell_mm: float = 4.0
    max_beads: int = 10_000
    max_operations: int = 20_000

    def problems(self):
        found = []
        if not isinstance(self.limits, _bridge.ContinuityLimits):
            found.append('limits')
        if not m19._finite(self.workpiece_cell_mm) or self.workpiece_cell_mm <= 0:
            found.append('workpiece_cell_mm')
        for name in ('max_beads', 'max_operations'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                found.append(name)
        return tuple(found)

    def to_json(self):
        return {'kernel': KERNEL_VERSION, 'interpolation': INTERPOLATION,
                'limits': asdict(self.limits), 'workpiece_cell_mm': self.workpiece_cell_mm,
                'max_beads': self.max_beads, 'max_operations': self.max_operations,
                'workpiece_rules': [_geometry.WORKPIECE_GEOMETRY_VERSION, TIP_PLANE_RULE],
                'nozzle_rule': _geometry.NOZZLE_BODY_RULE, 'margin_mm': _MARGIN,
                'machine_clearance': 'registry clearance (PathContext clearance 0)',
                'time_law': TIME_LAW}


# ---------------------------------------------------------------------------------------------
# Identity of the M19 input
# ---------------------------------------------------------------------------------------------

def verify_m19_model(model, sequence, mesh, process_params):
    """The M19 record must be current: content hash, sequence, mesh, process, RECTANGULAR."""
    if not isinstance(model, m19.DepositionModel):
        raise BridgeError('INVALID_INPUT', reason='M19 DepositionModel required')
    if model.identity.get('kernel') != m19.KERNEL_VERSION:
        raise BridgeError('STALE_M19_MODEL', reason='kernel version')
    if m19._sha({'identity': model.identity, 'operations': model.operations}) != \
            model.content_sha256:
        raise BridgeError('STALE_M19_MODEL', reason='content hash mismatch')
    if model.identity.get('sequence_id') != getattr(sequence, 'sequence_id', None):
        raise BridgeError('STALE_M19_MODEL', reason='sequence identity')
    md = mesh if isinstance(mesh, m19.m18.rps.MeshData) else m19.m18.rps.prepare_mesh(mesh)
    if md.representation_sha256 != model.identity.get('mesh_sha256') or \
            md.representation_sha256 != sequence.mesh_sha256:
        raise BridgeError('MODEL_IDENTITY_MISMATCH', actual=md.representation_sha256)
    if not isinstance(process_params, _process.ProcessParams) or \
            process_params.to_json() != model.identity.get('process'):
        raise BridgeError('STALE_M19_MODEL', reason='process parameters')
    model_cs = model.identity.get('policy', {}).get('cross_section_model')
    if model_cs != m06.RECTANGULAR_V1:
        raise BridgeError('UNSUPPORTED_CROSS_SECTION', cross_section_model=model_cs,
                          reason='the M19 prism equals the rectangular cross-section only')
    return md


def verify_machine_profile(model, sequence, engine):
    """EXFIX-01: M18/M19 evidence is reusable only on the engine's own machine profile.

    The identity keys of the M18 sequence and of the M19 model must equal the engine's
    (missing = mismatch), and the M18 tilt limit may not exceed the engine profile's.
    """
    keys = m19.m18.MACHINE_IDENTITY_KEYS
    expected = {k: (engine.identity or {}).get(k) for k in keys}
    for source, ident in (('m18_sequence', getattr(sequence, 'machine_identity', None)),
                          ('m19_model', getattr(model, 'machine_identity', None))):
        actual = {k: (ident or {}).get(k) for k in keys}
        if actual != expected or None in actual.values():
            raise BridgeError('MODEL_MACHINE_PROFILE_MISMATCH', source=source,
                              expected=expected, actual=actual)
    limit = float(engine.bed.max_tilt)
    if float(getattr(sequence, 'max_tilt_deg', math.inf)) > limit + m19.m18.TILT_SLACK_DEG:
        raise BridgeError('MODEL_MACHINE_PROFILE_MISMATCH', source='m18_sequence',
                          reason='tilt limit above the engine profile',
                          max_tilt_deg=getattr(sequence, 'max_tilt_deg', None),
                          profile_max_tilt_deg=limit)


def declared_prior_beads(model, sequence):
    """Declared prior material rebuilt with M19's own functions from its identity (exact
    float hex), in M19 commit order and with M19's ids; provenance = the caller's
    declaration recorded in the M19 identity (not deposited by this plan)."""
    process = model.identity['process']
    width, clearance = float(process['extrusion_width_mm']), float(process['tip_clearance_mm'])
    slabs = m19.slab_table(sequence)
    out = []
    for raw in model.identity.get('prior_paths', []):
        path = m19.PathInput(raw['path_id'], raw['layer_index'],
                             tuple((float.fromhex(x), float.fromhex(y)) for x, y in raw['xy']),
                             raw['closed'])
        _, pairs = path.validated(len(slabs))
        layer = sequence.layers[path.layer_index]
        for index, (a, b, patch, _) in enumerate(m19.split_at_knots(sequence.profile, pairs)):
            geom = m19.bead_geometry(sequence.profile, slabs[path.layer_index], patch, a, b,
                                     width, clearance, f'{path.path_id}#{index}', layer.layer_id)
            out.append((f'prior-{path.path_id}-{index}', geom,
                        {'provenance': 'DECLARED_PRIOR (M19 identity prior_paths)',
                         'path_id': path.path_id, 'layer_index': path.layer_index}))
    return out


# ---------------------------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------------------------

def plate_bead(op_id, layer_id, top_start, top_end, normal, width, height, placement):
    top = placement.model_to_plate(np.array([top_start, top_end], dtype=float))
    return _geometry.BeadSegment(op_id, layer_id, tuple(top[0]), tuple(top[1]),
                                 tuple(float(v) for v in normal), width, height)


def machine_check(engine, q0, q1, extrusion_mm=0.0):
    """TASK-02.7.6B evaluation of one JOINT_LINEAR_5D move plus its certificate match."""
    seg = engine.segment(q0, q1, INTERPOLATION, 0.0, extrusion_mm=float(extrusion_mm))
    ev = engine.evaluate(seg)
    cert = ev.certificate()
    feasible = (ev.status == m5.NO_DETECTED_VIOLATION
                and all(ev.certificates.get(c) is True for c in m5.CERTIFICATES))
    matches = feasible and _bridge._matches_certificate(seg, cert, engine)
    record = {'status': ev.status, 'certificates': dict(ev.certificates), 'flags': list(ev.flags),
              'reason': ev.reason, 'rule': ev.rule, 'segment_id': ev.segment_id,
              'certified_slack_lb_mm': ev.certified_slack_lb_mm,
              'critical_u': ev.critical_u, 'critical_pair': ev.critical_pair,
              'actuator_margins_mm': ev.actuator_margins_mm,
              'axis_margins_mm': ev.axis_margins_mm, 'samples': ev.samples,
              'excluded_pairs': list(ev.excluded_pairs),
              'unchecked_components': list(ev.unchecked_components),
              'certificate': cert, 'certificate_matches_segment': matches,
              'scope': 'machine body pairs of the profile registry (no deposited material)'}
    return seg, record, bool(feasible and matches)


def _covered_components(engine, tip_z):
    """Head / beam components entirely above the tip plane (z ranges independent of q)."""
    bodies = engine.bodies_at((210.0, 210.0, 20.0, 20.0, 20.0))
    covered, excluded = [], []
    for cid, corners in sorted(bodies.items()):
        kind = engine.kind.get(cid)
        if kind in ('HEAD', 'BEAM'):
            low = tip_z if cid == 'nozzle' else float(corners[..., 2].min())
            (covered if low >= tip_z else excluded).append(cid)
        elif kind != m5.m5b.PLATE:
            excluded.append(cid)
    # components without registry geometry are absent here (see the machine record's
    # unchecked_components); they are not covered either
    return covered, excluded


def tip_plane_certificate(engine, q0, q1, beads):
    """``TIP_PLANE_SEPARATION_V1`` (see module doc) for plate-frame beads."""
    tip_z = _evolve.nozzle_tip_model_z(engine)
    d = np.asarray(q1[2:], float) - np.asarray(q0[2:], float)
    if float(np.ptp(d)) > 1e-12:
        return {'status': 'NOT_APPLICABLE', 'reason': 'PLATE_ROTATES', 'rule': TIP_PLANE_RULE}
    states = [engine.bed.forward_kinematics(np.asarray(q[2:], float)) for q in (q0, q1)]
    if float(np.max(np.abs(states[0].basis - states[1].basis))) > 1e-12:
        return {'status': 'NOT_APPLICABLE', 'reason': 'PLATE_ROTATES', 'rule': TIP_PLANE_RULE}
    covered, excluded = _covered_components(engine, tip_z)
    out = {'rule': TIP_PLANE_RULE, 'nozzle_rule': _geometry.NOZZLE_BODY_RULE,
           'covered_components': covered, 'excluded_components': excluded,
           'material_beads': len(beads)}
    if not beads:
        return {**out, 'status': 'NO_MATERIAL'}
    corners = np.vstack([b.box().corners() for b in beads])
    top = max(float(np.max((corners @ st.basis.T + st.reference_point_world)[:, 2]))
              for st in states)
    out['max_material_z_minus_tip_mm'] = top - tip_z
    out['status'] = 'SEPARATED' if top < tip_z - _MARGIN else 'NOT_PROVEN'
    return out


def workpiece_check(engine, index, committed, seg, pending=None):
    """Head bodies vs deposited material for the whole move (two sufficient proofs)."""
    kind = 'EXTRUDE' if pending is not None else 'TRAVEL'
    wp = index.check_segment(engine, seg, kind=kind, pending_bead=pending)
    prior = tip_plane_certificate(engine, seg.q0, seg.q1, committed)
    own = (tip_plane_certificate(engine, seg.q0, seg.q1, [pending]) if pending is not None
           else {'status': 'NO_MATERIAL'})
    record = {'workpiece_model': wp.to_json(), 'tip_plane_prior': prior,
              'tip_plane_pending': own,
              'scope': 'head components (+ beam when above the tip plane) vs deposited '
                       'material; material vs frame / carriages / telescopes / plate NOT '
                       'evaluated'}
    if wp.status == _geometry.WORKPIECE_COLLISION:
        return {**record, 'status': REJECTED, 'reason': wp.reason}
    prior_ok = (wp.status in (_geometry.NO_PRIOR_MATERIAL, _geometry.MODEL_WORKPIECE_CLEAR)
                or prior['status'] in ('SEPARATED', 'NO_MATERIAL'))
    own_ok = own['status'] in ('SEPARATED', 'NO_MATERIAL')
    if prior_ok and own_ok:
        return {**record, 'status': ACCEPTED,
                'reason': 'CONTINUOUS_SEPARATION_PROVEN' if committed else 'NO_PRIOR_MATERIAL'}
    reason = ('PENDING_BEAD_SEPARATION_UNPROVEN' if prior_ok else
              'ROTATING_PLATE_NO_CONTINUOUS_BOUND' if prior['status'] == 'NOT_APPLICABLE'
              else 'CONTINUOUS_SEPARATION_UNPROVEN')
    return {**record, 'status': UNRESOLVED, 'reason': reason}


def kinematic_diagnostic(mapper, placement, geometry):
    """Reachability of a NON-accepted bead's TCP ends (diagnostic, never acceptance)."""
    n = np.asarray(geometry['normal'], float)
    orient = mapper.orientation(n)
    out = {'orientation': orient['status'], 'tilt_deg': orient.get('tilt_deg')}
    if orient['status'] != _travel.MAPPED:
        return {**out, 'ends': None, 'reason': orient.get('reason')}
    ends = []
    for p in placement.model_to_plate(np.array([geometry['tcp_start'], geometry['tcp_end']])):
        q, info = mapper.map_point(p, orient)
        ends.append(info['status'] if q is not None else f"{info['status']}:{info['reason']}")
    return {**out, 'ends': ends}


def simultaneous_motion_report(engine, q0, q1, samples=8):
    """Axis variation, FK trace, M15 slope law and M14 differential diagnostic of one
    JOINT_LINEAR_5D move (evidence for SIMULTANEOUS travel; no workpiece / time claim)."""
    from core.machine import kinematic_jacobian as m14            # diagnostics only
    from core.machine import orientation_interpolation as m15
    q0, q1 = np.asarray(q0, float), np.asarray(q1, float)
    dq = q1 - q0
    tip_z = _evolve.nozzle_tip_model_z(engine)
    us = np.linspace(0.0, 1.0, samples + 1)
    rows, slopes, tips = [], [], []
    for u in us:
        q = q0 + u * dq if 0.0 < u < 1.0 else (q0 if u == 0.0 else q1)
        st = engine.bed.forward_kinematics(q[2:])
        n = st.basis[:, 2]
        g = m15.normal_to_slope(n)
        tip = st.basis.T @ (np.array([q[0], q[1], tip_z]) - st.reference_point_world)
        slopes.append(g)
        tips.append(tip)
        rows.append({'u': float(u), 'q': _vec(q), 'tilt_deg': float(st.tilt_deg),
                     'slope_g': _vec(g), 'tcp_plate': _vec(tip)})
    g0, g1 = slopes[0], slopes[-1]
    law = max(float(np.max(np.abs(g - m15.interpolate_slope(g0, g1, u))))
              for g, u in zip(slopes, us))
    chord = np.asarray(tips[-1]) - np.asarray(tips[0])
    dev = 0.0
    for tip, u in zip(tips, us):
        dev = max(dev, float(np.linalg.norm(np.asarray(tip) - (tips[0] + u * chord))))
    interior = [r['q'] for r in rows[1:-1]]
    strictly = all(min(a, b) < v < max(a, b) for q in interior
                   for v, a, b in zip(q, q0, q1)) if all(dq != 0) else False
    diag = {}
    for u in (0.0, 0.5):
        q = q0 + u * dq
        st = engine.bed.forward_kinematics(q[2:])
        tip = st.basis.T @ (np.array([q[0], q[1], tip_z]) - st.reference_point_world)
        try:
            jac = m14.machine_jacobian(engine.profile.fresh_machine(), tip, float(st.tilt_deg),
                                       float(st.rotation_deg), tip_z)
            predicted = jac.inverse_g @ dq if jac.inverse_g is not None else None
        except Exception as exc:                                   # diagnostic only
            diag[str(u)] = {'status': 'NOT_AVAILABLE', 'detail': str(exc)[:120]}
            continue
        h = 1e-6
        qa, qb = q0 + (u + h) * dq, q0 + (u - h if u > 0 else u) * dq
        fd = []
        for qq in (qa, qb):
            s = engine.bed.forward_kinematics(qq[2:])
            t = s.basis.T @ (np.array([qq[0], qq[1], tip_z]) - s.reference_point_world)
            fd.append(np.concatenate((t, m15.normal_to_slope(s.basis[:, 2]))))
        step = h if u == 0.0 else 2 * h
        numeric = (fd[0] - fd[1]) / step
        diag[str(u)] = {'m14_dp_dg_du': None if predicted is None else _vec(predicted),
                        'finite_difference': _vec(numeric),
                        'max_abs_difference': None if predicted is None else
                        float(np.max(np.abs(predicted - numeric))),
                        'status_g': jac.status_g, 'domain': jac.domain}
    return {'dq_du': _vec(dq), 'all_axes_move': bool(np.all(dq != 0.0)),
            'interior_strictly_between_ends': strictly, 'samples': rows,
            'tilt_range_deg': [min(r['tilt_deg'] for r in rows), max(r['tilt_deg'] for r in rows)],
            'slope_law_max_deviation': law,
            'slope_law': 'executed JOINT_LINEAR_5D orientation = M15 slope-linear law',
            'tcp_chord_max_deviation_mm': dev,
            'tcp_law': 'plate-frame TCP is NOT linear in u under varying orientation '
                       '(sampled deviation from the chord; diagnostic)',
            'm14_differential_diagnostic': diag, 'time_law': TIME_LAW,
            'parameter': 'geometric u in [0, 1]; no time parameterisation'}


# ---------------------------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------------------------

@dataclass
class BridgePlan:
    identity: dict
    bridge_id: str
    operations: list
    summary: dict
    committed: list
    content_sha256: str

    def to_json(self):
        return {'kernel': KERNEL_VERSION, 'bridge_id': self.bridge_id, 'identity': self.identity,
                'operations': self.operations, 'committed': self.committed,
                'summary': self.summary, 'content_sha256': self.content_sha256}


def _algorithm_hashes():
    here = Path(__file__).resolve()
    names = {'nonplanar_motion': here, 'nonplanar_deposition': here.with_name(
        'nonplanar_deposition.py'), 'deposition_path': here.with_name('deposition_path.py'),
        'deposition_geometry': here.with_name('deposition_geometry.py')}
    return {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in sorted(names.items())}


def bridge_plan(model, sequence, mesh, process_params, engine, placement=None, *,
                policy=None):
    """Chronological machine / workpiece validation of an M19 deposition model."""
    policy = BridgePolicy() if policy is None else policy
    if not isinstance(policy, BridgePolicy) or policy.problems():
        raise BridgeError('INVALID_PARAMETER', problems=getattr(policy, 'problems',
                                                                lambda: 'type')())
    api = _evolve.api_check(engine)
    if api['status'] != _evolve.OK:
        raise BridgeError('ENGINE_BLOCKED', api=api['status'])
    md = verify_m19_model(model, sequence, mesh, process_params)
    verify_machine_profile(model, sequence, engine)                     # EXFIX-01
    placement = _travel.ModelPlacement.from_mesh(md) if placement is None else placement
    if (not isinstance(placement, _travel.ModelPlacement) or placement.scale != 1.0
            or placement.rule != _travel.PLACEMENT_RULE or len(placement.offset) != 3
            or not all(math.isfinite(v) for v in placement.offset)):
        raise BridgeError('INVALID_INPUT', reason='translation-only ModelPlacement required')
    if len(model.operations) > policy.max_operations:
        raise BridgeError('BUDGET_EXHAUSTED', resource='operations',
                          limit=policy.max_operations, requested=len(model.operations))
    identity = {'kernel': KERNEL_VERSION, 'm19_plan_id': model.plan_id,
                'm19_content_sha256': model.content_sha256,
                'machine': _bridge._machine(engine), 'placement': placement.to_json(),
                'policy': policy.to_json(), 'algorithm_sha256': _algorithm_hashes(),
                'frames': {'model': 'mesh mm +Z up', 'plate': 'model - offset (translation)',
                           'q': 'X, Y, Z1, Z2, Z3 mm; Z down-positive'}}
    bridge_id = 'nmb-' + mesh_identity.context_sha256(md.representation_sha256,
                                                      parameters=identity)
    mapper = _travel.ContourMapper(engine)
    index = _geometry.WorkpieceModel(cell_size_mm=policy.workpiece_cell_mm,
                                     max_segments=policy.max_beads)
    committed_beads, committed, ops = [], [], []
    history = hashlib.sha256(b'NONPLANAR_MOTION_HISTORY_V1').hexdigest()
    for prior_id, geom, provenance in declared_prior_beads(model, sequence):
        bead = plate_bead(prior_id, f'L{geom.layer_index}', geom.top[0], geom.top[1],
                          geom.frame[:, 2], geom.width_mm, geom.height_n_mm, placement)
        if not index.deposit(bead):
            raise BridgeError('BUDGET_EXHAUSTED', resource='workpiece beads')
        committed_beads.append(bead)
        history = hashlib.sha256((history + prior_id).encode()).hexdigest()
        committed.append({'id': prior_id, 'kind': 'DECLARED_PRIOR', **provenance,
                          'history_sha256': history})
    alive = {c['id'] for c in committed}
    e = volume = 0.0
    cursor = None
    limits = policy.limits
    segments = 0

    def add(op):
        op['op_index'] = len(ops)
        op['operation_id'] = f'{bridge_id[:20]}-{len(ops):06d}'
        ops.append(op)
        return op

    for m19op in model.operations:
        base = {'m19_operation_id': m19op['operation_id'], 'm19_op': m19op['op'],
                'path_id': m19op.get('path_id'), 'layer_index': m19op.get('layer_index'),
                'patch': m19op.get('patch'), 'm19_status': m19op.get('status')}
        if m19op['op'] == 'TRAVEL':
            add({**base, 'op': 'M19_TRAVEL', 'status': SUPERSEDED,
                 'reason': 'REPLACED_BY_VALIDATED_E0_TRAVEL', 'delta_e_mm': 0.0})
            continue
        if m19op['op'] == 'KNOT_TRANSITION':
            add({**base, 'op': 'KNOT_TRANSITION', 'status': BLOCKED_TRANSITION,
                 'reason': 'NO_VALIDATED_EXTRUDING_TRANSITION_LAW',
                 'normal_jump_deg': m19op.get('normal_jump_deg'), 'delta_e_mm': 0.0})
            continue
        geom = m19op.get('geometry')
        if m19op['status'] != m19.ACCEPTED:
            add({**base, 'op': 'SPAN', 'status': BLOCKED_BY_MODEL,
                 'reasons': list(m19op.get('reasons') or []), 'delta_e_mm': 0.0,
                 'kinematic_diagnostic': None if geom is None else
                 kinematic_diagnostic(mapper, placement, geom)})
            continue
        deps = [ident for kind, ident in m19op['checks']['support'].get('candidates', [])
                if kind == 'BEAD']
        missing = [d for d in deps if d not in alive]
        if missing:
            add({**base, 'op': 'SPAN', 'status': BLOCKED_BY_PREDECESSOR,
                 'reasons': ['support bead not committed'], 'missing_support': missing,
                 'delta_e_mm': 0.0})
            continue
        record = {**base, 'op': 'SPAN', 'interpolation': INTERPOLATION,
                  'model': {k: m19op['checks'][k]['status'] for k in m19op['checks']},
                  'history_before_sha256': history, 'time_law': TIME_LAW}
        tcp = placement.model_to_plate(np.array([geom['tcp_start'], geom['tcp_end']]))
        normal = np.asarray(geom['normal'], float)
        try:
            q, error, angle = _bridge._fixed_pose_contour(mapper, tcp, normal, limits)
        except _bridge.ContourUnresolved as exc:
            status = (REJECTED if exc.record.get('reason') in (
                _travel.CONTOUR_UNREACHABLE, _travel.ORIENTATION_UNREACHABLE) else UNRESOLVED)
            mapping = exc.record.get('mapping') or {}
            add({**record, 'status': status, 'reasons': [f"mapping:{exc.record['reason']}"],
                 'mapping': {**{k: v for k, v in exc.record.items() if k != 'mapping'},
                             'first_failure': mapping.get('first_failure')},
                 'delta_e_mm': 0.0})
            continue
        q0, q1 = tuple(q[0]), tuple(q[1])
        bound = float(max(error))
        clearance = float(process_params.tip_clearance_mm)
        record['mapping'] = {'q0': _vec(q0), 'q1': _vec(q1), 'fixed_motors': q0[2:] == q1[2:],
                             'position_bound_mm': bound, 'orientation_error_deg': float(angle),
                             'bound_rule': _bridge.FOLLOW_CERTIFICATE,
                             'tcp_plate_start': _vec(tcp[0]), 'tcp_plate_end': _vec(tcp[1])}
        record['clearance'] = {
            'tip_clearance_mm': clearance, 'position_bound_mm': bound,
            'status': (ACCEPTED if clearance - bound > _process.NUMERIC_MARGIN_MM
                       else UNRESOLVED),
            'reason': ('TIP_CLEARANCE_PROVEN' if clearance - bound > _process.NUMERIC_MARGIN_MM
                       else 'TIP_CLEARANCE_UNPROVEN (intentional contact not certifiable)')}
        segments += 2
        if segments > limits.max_segments:
            raise BridgeError('BUDGET_EXHAUSTED', resource='segments', limit=limits.max_segments)
        if cursor is not None and cursor != q0:
            seg, motion, ok = machine_check(engine, cursor, q0)
            work = workpiece_check(engine, index, committed_beads, seg)
            travel_ok = ok and work['status'] == ACCEPTED
            rotates = float(np.ptp(np.asarray(q0[2:]) - np.asarray(cursor[2:]))) > 1e-12
            add({'op': 'TRAVEL', 'to_span': m19op['operation_id'], 'q0': _vec(cursor),
                 'q1': _vec(q0), 'interpolation': INTERPOLATION, 'delta_e_mm': 0.0,
                 'simultaneous_five_axis': bool(np.all(np.asarray(q0) != np.asarray(cursor)))
                 and rotates, 'plate_rotates': rotates, 'machine': motion, 'workpiece': work,
                 'status': ACCEPTED if travel_ok else (
                     REJECTED if (motion['status'] != m5.UNRESOLVED and not ok)
                     or work['status'] == REJECTED else UNRESOLVED),
                 'time_law': TIME_LAW, 'history_sha256': history})
            if not travel_ok:
                add({**record, 'status': BLOCKED_BY_TRAVEL, 'delta_e_mm': 0.0,
                     'reasons': ['travel to span not accepted']})
                continue
        cursor = q0
        bead = plate_bead(m19op['operation_id'], f"L{m19op['layer_index']}", geom['top_start'],
                          geom['top_end'], normal, geom['width_mm'],
                          geom['bead_height_normal_mm'], placement)
        seg, motion, ok = machine_check(engine, q0, q1, m19op['delta_e_mm'])
        work = workpiece_check(engine, index, committed_beads, seg, pending=bead)
        record.update(machine=motion, workpiece=work)
        checks = [record['clearance']['status'], ACCEPTED if ok else UNRESOLVED, work['status']]
        if not ok and motion['status'] != m5.UNRESOLVED:
            checks.append(REJECTED)
        status = (ACCEPTED if all(c == ACCEPTED for c in checks) else
                  REJECTED if REJECTED in checks else UNRESOLVED)
        record['reasons'] = [name for name, c in (('clearance', checks[0]), ('machine', checks[1]),
                                                  ('workpiece', checks[2])) if c != ACCEPTED]
        record['e_start_mm'] = e
        if status == ACCEPTED:
            if not index.deposit(bead):
                status, record['reasons'] = UNRESOLVED, ['workpiece index budget']
            else:
                committed_beads.append(bead)
                alive.add(m19op['operation_id'])
                history = hashlib.sha256((history + m19op['operation_id']).encode()).hexdigest()
                committed.append({'id': m19op['operation_id'], 'kind': 'ACCEPTED_SPAN',
                                  'history_sha256': history})
                e += m19op['delta_e_mm']
                volume += m19op['volume_mm3']
                cursor = q1
        record.update(status=status, delta_e_mm=m19op['delta_e_mm'] if status == ACCEPTED
                      else 0.0, e_end_mm=e, volume_mm3=m19op['volume_mm3'],
                      planned_delta_e_mm=m19op.get('planned_delta_e_mm'))
        add(record)
    summary = _summary(ops, model, committed, e, volume)
    body = {'identity': identity, 'operations': ops}
    plan = BridgePlan(identity, bridge_id, ops, summary, committed, _sha(body))
    assert not any(label in str(summary['plan_status']) for label in FORBIDDEN_LABELS)
    return plan


def _summary(ops, model, committed, e, volume):
    count = {}
    for op in ops:
        key = f"{op['op']}:{op['status']}"
        count[key] = count.get(key, 0) + 1
    spans = [op for op in ops if op['op'] == 'SPAN']
    travels = [op for op in ops if op['op'] == 'TRAVEL']
    prior = any(c['kind'] == 'DECLARED_PRIOR' for c in committed)
    complete = (spans and all(op['status'] == ACCEPTED for op in spans)
                and all(op['status'] == ACCEPTED for op in travels)
                and not any(op['op'] == 'KNOT_TRANSITION' for op in ops)
                and model.summary['plan_status'] == 'MODEL_ACCEPTED')
    accepted = sum(1 for op in spans if op['status'] == ACCEPTED)
    status = ('CONDITIONAL_ON_DECLARED_PRIOR' if complete and prior else
              'MODEL_AND_MACHINE_ACCEPTED' if complete else
              'PARTIAL' if accepted else 'BLOCKED')
    simultaneous = [op for op in travels if op['simultaneous_five_axis']]
    return {'plan_status': status, 'operations': count, 'spans': len(spans),
            'accepted_spans': accepted, 'committed_material': len(committed),
            'declared_prior_used': prior, 'committed_e_mm': e, 'committed_volume_mm3': volume,
            'm19_plan_status': model.summary['plan_status'],
            'capabilities': {
                'FIXED_ORIENTATION_DEPOSITION': (
                    'ACCEPTED_SPANS' if accepted else 'NONE_ACCEPTED'),
                'SIMULTANEOUS_TRAVEL': {
                    'moves': len(simultaneous),
                    'machine_certified': sum(1 for op in simultaneous
                                             if op['machine']['certificate_matches_segment']),
                    'workpiece_accepted': sum(1 for op in simultaneous
                                              if op['workpiece']['status'] == ACCEPTED)},
                'SIMULTANEOUS_DEPOSITION': 'UNRESOLVED (PLANNED: no M19 varying-normal '
                                           'extruding span, no continuous law / bound)',
                'TIME_LAW': TIME_LAW},
            'execution_readiness': 'NOT_ESTABLISHED (time law, controller, physical '
                                   'qualification)',
            'physical_status': PHYSICAL_STATUS, 'controller_execution': CONTROLLER,
            'gcode': 'NOT_PRODUCED'}


def verify_bridge_plan(plan, engine):
    """Re-check every recorded move certificate against its segment, rule and engine."""
    if _sha({'identity': plan.identity, 'operations': plan.operations}) != plan.content_sha256:
        raise BridgeError('STALE_BRIDGE_PLAN', reason='content hash mismatch')
    if plan.identity['machine'] != _bridge._machine(engine):
        raise BridgeError('STALE_BRIDGE_PLAN', reason='engine identity')
    checked = 0
    for op in plan.operations:
        if op['op'] not in ('SPAN', 'TRAVEL') or op['status'] != ACCEPTED:
            continue
        q0, q1 = (op['mapping']['q0'], op['mapping']['q1']) if op['op'] == 'SPAN' else \
            (op['q0'], op['q1'])
        cert = op['machine']['certificate']
        seg = engine.segment(tuple(q0), tuple(q1), cert.get('rule', INTERPOLATION), 0.0)
        if cert.get('rule') != INTERPOLATION or \
                not _bridge._matches_certificate(seg, cert, engine):
            raise BridgeError('CERTIFICATE_MISMATCH', operation=op['operation_id'])
        checked += 1
    return checked


def contract():
    return {
        'kernel': KERNEL_VERSION, 'source': 'M19 NONPLANAR_DEPOSITION_V1 model (RECTANGULAR_V1)',
        'frames': 'model -> plate (translation-only ModelPlacement) -> q via ContourMapper '
                  '(IK + FK round trip, 1e-9 mm / 1e-9 deg)',
        'target': 'TCP = bead top + tip_clearance * n (M19 / PATH-BRIDGE)',
        'span_law': 'JOINT_LINEAR_5D with fixed motors (fixed orientation): plate-frame TCP '
                    'affine in u, position bound = max end error (PROVEN)',
        'machine_certificate': 'Motion5DEngine (02.7.6B, GEOM_BOUND_5D / V2), machine pairs',
        'machine_profile_gate': 'M18 sequence and M19 model identity (profile, config id, '
                                'config sha, machine fingerprint) = engine identity, M18 tilt '
                                'limit <= engine profile; else MODEL_MACHINE_PROFILE_MISMATCH '
                                '(EXFIX-01)',
        'workpiece_certificate': [_geometry.WORKPIECE_GEOMETRY_VERSION + ' sweep AABB',
                                  TIP_PLANE_RULE + ' (stationary / translating plate)'],
        'not_certified': ['workpiece during plate rotation (UNRESOLVED)',
                          'material vs frame / carriages / telescopes / plate',
                          'simultaneous (varying-normal) deposition (PLANNED)',
                          'extruding knot transitions (BLOCKED)', 'time law, controller',
                          'physical qualification'],
        'time_law': TIME_LAW, 'physical_status': PHYSICAL_STATUS,
        'controller_execution': CONTROLLER}
