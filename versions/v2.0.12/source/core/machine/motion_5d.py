"""TASK-02.7.6B – continuous simultaneous 5-axis motion validation (modelled machine).

A move is given by two commanded machine states of the SAME profile

    Q0 = (X0, Y0, Z1_0, Z2_0, Z3_0),   Q1 = (X1, Y1, Z1_1, Z2_1, Z3_1)

and an interpolation rule. The checker decides whether the WHOLE move – not
only its end points – satisfies the geometric and mechanical conditions of the
modelled FiveAxis config-v1.2 machine. No state grid is built: intermediate
states are computed on demand (adaptive, risk-driven), in RAM, and nothing is
written to disk (``evaluate_motion_5d`` has no side effects).

Machine (config-v1.2, geometry decision (a), user, final)
--------------------------------------------------------
* CoreXY head X / Y. The 420 mm beam SPANS X and TRAVELS in Y with the head;
  along X the head runs on the beam. head_y = beam_y − 10 mm, i.e.
  beam_y = head_y + 10 mm (``GantryBeam(axis='x', head_offset_mm=-10)``).
* Three independent Z actuators Z1, Z2, Z3 (ball-joint centre world Z, world +Z
  down), rigid plate on radial telescopes (``TriPointBed``).
* Withdrawn and NOT used: "beam spans Y and travels in X", "head offset −10 mm
  in X" (SUPERSEDED_TASK_DESCRIPTION – not a profile error).

Interpolation rules (never merged)
----------------------------------
JOINT_LINEAR_5D (primary)  Q(u) = Q0 + u·(Q1 − Q0) on all five commanded axes;
    plate pose by the profile FK, beam_y = head_y + 10.
POSE_LINEAR_5D (comparison)  head X/Y linear; plate pose (azimuth along the
    shorter arc, tilt, plate reference-point model Z) linear; Z1–Z3 by the
    profile IK at every u. The end poses are FK(Q0), FK(Q1). Definitions fixed
    here: the azimuth of a zero-tilt end (tilt ≤ 1e-9°) is undefined and taken
    from the other end (both zero → 0°); an azimuth step of exactly ±180° is
    ambiguous → UNRESOLVED (POSE_AMBIGUOUS); IK(FK(Q)) must reproduce Q within
    ``pose_endpoint_tol_mm`` else UNRESOLVED (ENDPOINT_MISMATCH).
Both describe the ideal coordinated axis path. Controller synchronisation,
following error, speed and acceleration are a separate validation item.

Certificates (kept separate; NO_DETECTED_VIOLATION needs all four)
------------------------------------------------------------------
GEOMETRY_OK            every interval of [0, 1] closed by GEOM_BOUND_5D
                       (``motion_5d_bound``: relative Lipschitz bound with the
                       certified speeds of BOTH bodies, or the two-body
                       separating-plane certificate); no sample violation.
ACTUATOR_OK            X / Y workspace and beam ends, Z1–Z3 travel along the path
                       (JOINT: convex combinations, proven from the ends; POSE:
                       interval enclosure of the IK + FK decision).
MECHANICS_OK           max tilt (profile 30°), telescope radii > attachment,
                       radial linkage solvable on the whole path (interval
                       enclosure), FK end states valid.
INTERPOLATION_CHECKED  the rule's own path was evaluated on all of [0, 1].
A proven violation gives a concrete status; missing evidence gives UNRESOLVED.
Physical qualification: NOT_QUALIFIED; controller execution: NOT_ESTABLISHED.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import math
import time
from dataclasses import asdict, dataclass, field
from typing import Optional

import numpy as np

try:
    from . import boundary_search as bs
    from . import machine_geometry as mg
    from . import machine_profiles as mp
    from . import motion_bound as mb
    from . import motion_transition as mt
    from . import motion_5d_bound as m5b
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import machine_geometry as mg
    import machine_profiles as mp
    import motion_bound as mb
    import motion_transition as mt
    import motion_5d_bound as m5b

MOTION_5D_VERSION = '1'
METHOD = 'MOTION_5D_V1+' + m5b.BOUND_5D_VERSION
QUALIFICATION = 'NOT_QUALIFIED'
CONTROLLER_EXECUTION = 'NOT_ESTABLISHED'

# expected identity of the approved profile (TASK-02.7.6B baseline gate)
EXPECTED_PROFILE = 'config-v1.2'
EXPECTED_CONFIG_SHA256 = '2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668'
EXPECTED_FINGERPRINT = 'c69fab729cff2435e904'
EXPECTED_BEAM = {'axis': 'x', 'travel_axis': 'y', 'length_mm': 420.0, 'center_mm': 210.0,
                 'head_offset_mm': -10.0, 'head_limits': (0.0, 420.0)}
SUPERSEDED_TASK_DESCRIPTION = (
    'TASK-02.7.6B első szövege: „a híd Y irányban ível át és X irányban mozog”, „a fej '
    'X-ben −10 mm-re eltolt” – a felhasználó 2026-11-24-i javítása és a 2026-11-25-i '
    '(a) döntés visszavonta; nem gépprofilhiba.')

JOINT_LINEAR_5D, POSE_LINEAR_5D = 'JOINT_LINEAR_5D', 'POSE_LINEAR_5D'
RULES = (JOINT_LINEAR_5D, POSE_LINEAR_5D)
_RULE_3D = {JOINT_LINEAR_5D: mt.JOINT_LINEAR, POSE_LINEAR_5D: mt.POSE_LINEAR}

NO_DETECTED_VIOLATION = 'NO_DETECTED_VIOLATION'
CLEARANCE_VIOLATION = 'CLEARANCE_VIOLATION'
INTERSECTION = 'INTERSECTION'
AXIS_LIMIT = 'AXIS_LIMIT'
ACTUATOR_LIMIT = 'ACTUATOR_LIMIT'
MECHANICAL_LIMIT = 'MECHANICAL_LIMIT'
UNRESOLVED = 'UNRESOLVED'
INVALID_SEGMENT = 'INVALID_SEGMENT'
SEVERITY = {NO_DETECTED_VIOLATION: 0, UNRESOLVED: 1, CLEARANCE_VIOLATION: 2, AXIS_LIMIT: 3,
            ACTUATOR_LIMIT: 4, MECHANICAL_LIMIT: 5, INTERSECTION: 6, INVALID_SEGMENT: 7}
STATUSES = tuple(SEVERITY)
CERTIFICATES = ('GEOMETRY_OK', 'ACTUATOR_OK', 'MECHANICS_OK', 'INTERPOLATION_CHECKED')

FLAG_NAMES = (
    'CLEARANCE', 'INTERSECTION', 'AXIS', 'ACTUATOR', 'MECHANICS', 'UNKNOWN_PART', 'UNBOUNDED',
    'BUDGET', 'TIE', 'INTERIOR_DIP', 'ACT_NONMONOTONIC', 'SEPARATION_CERTIFICATE',
    'ENDPOINT_MISMATCH', 'POSE_AMBIGUOUS', 'BOUND_ERROR', 'GEOMETRY_BASELINE_BLOCKED',
    'MISSING_GEOMETRY_EXCLUDED', 'PLANNED_CONTACT_EXCLUDED', 'STRUCTURAL_CONNECTION_EXCLUDED',
    'ZERO_LENGTH', 'PROFILE_MISMATCH', 'INVALID_INPUT', 'KINEMATIC_UNCHECKED',
    'HEAD_MOVES', 'PLATE_MOVES')
FLAG_BIT = {name: 1 << i for i, name in enumerate(FLAG_NAMES)}

GROUPS = ('HEAD_TO_BED', 'BEAM_TO_BED', 'BED_TO_FRAME', 'HEAD_TO_FRAME', 'BEAM_TO_FRAME',
          'HEAD_TO_BEAM')
_GROUP_OF = {frozenset((mg.BED, mg.XY_CARRIAGE)): 'HEAD_TO_BED',
             frozenset((mg.BED, mg.XY_BEAM)): 'BEAM_TO_BED',
             frozenset((mg.BED, mg.FIXED)): 'BED_TO_FRAME',
             frozenset((mg.XY_CARRIAGE, mg.FIXED)): 'HEAD_TO_FRAME',
             frozenset((mg.XY_BEAM, mg.FIXED)): 'BEAM_TO_FRAME',
             frozenset((mg.XY_CARRIAGE, mg.XY_BEAM)): 'HEAD_TO_BEAM'}


class Motion5DError(ValueError):
    pass


# ---------------------------------------------------------------------------
# Settings, segment, evaluation record
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Motion5DSettings:
    initial_intervals: int = 4
    min_du: float = 1.0 / 131072.0          # finest interval 2^-17 (as TASK-02.7.6A/A.1)
    max_samples: int = 400                  # per segment, end points included
    worst_precision_mm: float = 0.01        # a violating move's minimum located to this
    pieces: int = mb.PIECES                 # plate speed-profile pieces
    sep_pieces: int = mb.SEP_PIECES
    sep_trigger: float = mb.SEP_TRIGGER
    act_margin_mm: float = 1e-9             # interval actuator check (as A.1)
    pose_endpoint_tol_mm: float = 1e-9      # |IK(FK(Q)) − Q| for POSE_LINEAR_5D
    strict_missing_geometry: bool = False   # True: a part without geometry → UNRESOLVED

    def __post_init__(self):
        if self.initial_intervals < 1 or not 0 < self.min_du < 1 or self.max_samples < 3:
            raise Motion5DError('érvénytelen 5D-beállítás')

    def to_json(self):
        return asdict(self)


@dataclass(frozen=True)
class Motion5DSegment:
    """One commanded move; intermediate states are computed on demand, never stored."""
    q0: tuple                               # (X, Y, Z1, Z2, Z3) mm
    q1: tuple
    rule: str = JOINT_LINEAR_5D
    profile: str = EXPECTED_PROFILE
    machine_fingerprint: str = EXPECTED_FINGERPRINT
    config_sha256: str = EXPECTED_CONFIG_SHA256
    geometry_model: str = ''                # registry fingerprint ('' = not stated)
    clearance_mm: float = 0.0               # required clearance (≥ the registry value)
    segment_id: str = ''
    feed_mm_s: Optional[float] = None       # optional metadata (not evaluated)
    extrusion_mm: Optional[float] = None
    path_id: Optional[str] = None

    def __post_init__(self):
        object.__setattr__(self, 'q0', tuple(float(v) for v in self.q0))
        object.__setattr__(self, 'q1', tuple(float(v) for v in self.q1))
        if not self.segment_id:
            object.__setattr__(self, 'segment_id', self.content_id())

    def content_id(self):
        payload = json.dumps({'q0': [repr(v) for v in self.q0], 'q1': [repr(v) for v in self.q1],
                              'rule': self.rule, 'profile': self.profile,
                              'fp': self.machine_fingerprint, 'cfg': self.config_sha256,
                              'geom': self.geometry_model,
                              'clearance': repr(float(self.clearance_mm))}, sort_keys=True)
        return 'm5d-' + hashlib.sha256(payload.encode('utf-8')).hexdigest()[:20]

    def reversed(self):
        d = asdict(self)
        d.update(q0=self.q1, q1=self.q0, segment_id='')
        return Motion5DSegment(**d)

    def state_at(self, u, engine=None):
        """Commanded state at u ∈ [0, 1] (deterministic; exact at the ends).

        JOINT_LINEAR_5D: Q0 + u·(Q1 − Q0). POSE_LINEAR_5D needs the profile IK:
        pass the engine (``Motion5DEngine.pose_state_at``)."""
        u = float(u)
        if not 0.0 <= u <= 1.0:
            raise Motion5DError('u ∈ [0, 1] szükséges')
        if self.rule == POSE_LINEAR_5D:
            if engine is None:
                raise Motion5DError('a POSE_LINEAR_5D állapotához a gépmodell kell')
            return engine.pose_state_at(self, u)
        if u == 0.0:
            return self.q0
        if u == 1.0:
            return self.q1
        return tuple(a + u * (b - a) for a, b in zip(self.q0, self.q1))

    def to_json(self):
        return asdict(self)


@dataclass
class MotionEvaluation:
    status: str
    certificates: dict
    flags: list
    flag_bits: int
    segment_id: str
    rule: str
    identity: dict
    method: dict
    observed_min_distance_mm: Optional[float] = None
    observed_min_slack_mm: Optional[float] = None
    observed_min_exact: Optional[bool] = None   # exact distance when ≤ 10 mm of slack, else
                                                # a rigorous lower bound (AABB gap)
    certified_slack_lb_mm: Optional[float] = None
    certified_distance_lb_mm: Optional[float] = None
    group_lb_mm: dict = field(default_factory=dict)
    group_min_slack_mm: dict = field(default_factory=dict)      # observed, per pair group
    critical_u: Optional[float] = None
    critical_pair: Optional[str] = None
    critical_group: Optional[str] = None
    actuator_margins_mm: Optional[dict] = None
    axis_margins_mm: Optional[dict] = None
    samples: int = 0
    intervals_checked: int = 0
    intervals_closed: int = 0
    intervals_separation: int = 0
    unresolved_intervals: list = field(default_factory=list)
    violation: Optional[dict] = None
    unchecked_components: list = field(default_factory=list)
    excluded_pairs: list = field(default_factory=list)
    reason: str = ''
    runtime_s: float = 0.0
    qualification: str = QUALIFICATION
    controller_execution: str = CONTROLLER_EXECUTION

    def to_json(self):
        return asdict(self)

    def certificate(self):
        """Compact verification certificate (what a later optimizer may store)."""
        return {'segment_id': self.segment_id, 'rule': self.rule, 'status': self.status,
                'certificates': self.certificates, 'flag_bits': self.flag_bits,
                'certified_slack_lb_mm': self.certified_slack_lb_mm,
                'observed_min_slack_mm': self.observed_min_slack_mm,
                'critical_u': self.critical_u, 'critical_pair': self.critical_pair,
                'method': self.method['method'], 'engine_sha256': self.method['engine_sha256'],
                'machine_fingerprint': self.identity['machine_fingerprint']}


# ---------------------------------------------------------------------------
# Geometry baseline gate
# ---------------------------------------------------------------------------

def geometry_baseline(profile, machine=None):
    """Read-only check of the approved geometry (a); ``passed`` False blocks every move."""
    machine = machine or profile.fresh_machine()
    reg = profile.registry
    ident = bs.identity(profile)
    checks = {}
    beam = machine.beam
    checks['profile_name'] = profile.name == EXPECTED_PROFILE
    checks['config_sha256'] = ident['config_sha256'] == EXPECTED_CONFIG_SHA256
    checks['machine_fingerprint'] = ident['machine_fingerprint'] == EXPECTED_FINGERPRINT
    beam_info = None
    if beam is not None:
        beam_info = {'axis': beam.axis, 'travel_axis': beam.travel_axis,
                     'length_mm': float(beam.length_mm), 'center_mm': float(beam.center_mm),
                     'head_offset_mm': float(beam.head_offset_mm),
                     'head_limits': tuple(float(v) for v in beam.head_limits)}
    checks['beam_spans_x_travels_y_offset_minus10'] = beam_info == EXPECTED_BEAM
    # placement of the beam / head parts at several head XY (registry = shared transform)
    placements = []
    home = (float(machine.head.x), float(machine.head.y))
    ok_beam = ok_head = True
    ref = {}
    for x, y in ((0.0, 0.0), (420.0, 0.0), (0.0, 420.0), (420.0, 420.0), (210.0, 210.0),
                 (37.5, 311.25)):
        machine.set_head_xy(x, y)
        bp, why = reg.place(machine, 'corexy_beam')
        if bp is None:
            ok_beam = False
            placements.append({'head_xy': [x, y], 'error': why})
            continue
        bmin, bmax = bp.triangles.reshape(-1, 3).min(0), bp.triangles.reshape(-1, 3).max(0)
        beam_y = 0.5 * (bmin[1] + bmax[1])
        rec = {'head_xy': [x, y], 'beam_x_span': [float(bmin[0]), float(bmax[0])],
               'beam_y_center': float(beam_y), 'beam_z_span': [float(bmin[2]), float(bmax[2])],
               'beam_position_model': machine.beam_position()}
        ok_beam &= (abs(bmin[0] - 0.0) < 1e-9 and abs(bmax[0] - 420.0) < 1e-9 and
                    abs(beam_y - (y + 10.0)) < 1e-9 and
                    abs(machine.beam_position() - (y + 10.0)) < 1e-12)
        for cid in mt.hp.HEAD_PARTS:
            hpl, _ = reg.place(machine, cid)
            c = hpl.triangles.reshape(-1, 3)
            centre = 0.5 * (c.min(0) + c.max(0))
            rel = centre - np.array([x, y, 0.0])
            if cid in ref:
                ok_head &= bool(np.allclose(rel, ref[cid], atol=1e-9))
            else:
                ref[cid] = rel
            rec[f'{cid}_center_minus_head'] = [float(v) for v in rel]
        placements.append(rec)
    machine.set_head_xy(*home)
    checks['registry_beam_follows_head_y_plus_10'] = ok_beam
    checks['registry_head_parts_translate_with_head_xy'] = ok_head
    # +Z down: larger actuator values move the plate away from the nozzle (world Z grows)
    m_lo, m_hi = np.array([20.0, 20.0, 20.0]), np.array([30.0, 30.0, 30.0])
    s_lo = machine.bed.forward_kinematics(m_lo)
    s_hi = machine.bed.forward_kinematics(m_hi)
    zw = profile.model_to_world(np.array([s_lo.reference_point_world,
                                          s_hi.reference_point_world]))[:, 2]
    checks['world_z_down'] = bool(zw[1] - zw[0] > 9.999)
    lower, upper = machine.bed.actuator_limits
    checks['actuator_limits'] = (float(lower), float(upper)) == (7.0, 300.0)
    checks['max_tilt_30_enforced'] = (float(machine.bed.max_tilt) == 30.0 and
                                      bool(machine.bed.enforce_max_tilt))
    checks['workspace'] = (tuple(machine.workspace_x), tuple(machine.workspace_y)) == \
        ((0.0, 420.0), (0.0, 420.0))
    missing = sorted(s.component_id for s in reg if s.geometry is None)
    zones = sorted(tuple(sorted(k)) for k in getattr(reg, 'connection_zones', {}) or {})
    allowed = sorted(tuple(sorted(k)) for k in reg.allowed_contacts)
    out = {
        'identity': ident, 'beam': beam_info, 'expected_beam': EXPECTED_BEAM,
        'superseded_task_description': SUPERSEDED_TASK_DESCRIPTION,
        'placements': placements, 'head_reference_offsets': {k: [float(x) for x in v]
                                                             for k, v in ref.items()},
        'plate_world_z_at_motors_20_30': [float(v) for v in zw],
        'actuator_limits_mm': [float(lower), float(upper)],
        'max_tilt_deg': float(machine.bed.max_tilt),
        'nozzle_tip_world_z_mm': profile.nozzle_tip_world_z_mm,
        'missing_geometry': missing, 'connection_zones': zones, 'allowed_contacts': allowed,
        'checks': checks}
    out['passed'] = all(checks.values())
    return out


# ---------------------------------------------------------------------------
# Bodies and samples
# ---------------------------------------------------------------------------

def _shift(bd, off):
    """BoxData translated by ``off`` (same arithmetic as building it there)."""
    n = object.__new__(mt.BoxData)
    n.box = bs.Box(bd.box.center + off, bd.box.axes, bd.box.half)
    n.corners, n.starts, n.ends = bd.corners + off, bd.starts + off, bd.ends + off
    n.amin, n.amax = bd.amin + off, bd.amax + off
    return n


@dataclass
class _Pair:
    group: str
    a: str
    b: str
    kind_a: str
    kind_b: str
    required: float


@dataclass
class _Sample:
    u: float
    code: int
    q: tuple
    motors: Optional[tuple] = None
    slack: Optional[float] = None
    distance: Optional[float] = None
    gslack: dict = field(default_factory=dict)
    gdist: dict = field(default_factory=dict)
    pair: Optional[str] = None
    group: Optional[str] = None
    tilt: Optional[float] = None
    reason: str = ''
    kind: str = ''                     # ACTUATOR / MECHANICS for non-geometric samples

    @property
    def geometric(self):
        return self.code in (bs.VALID, bs.CLEARANCE, bs.INTERSECTION)


_ORDER = {m5b.PLATE: 0, 'HEAD': 1, 'BEAM': 2, m5b.FIXED: 3}


def _limit_kind(reason):
    r = reason or ''
    if 'dőlés' in r or 'teleszkóp' in r or 'radiális' in r or 'csukló' in r or 'asztalsík' in r:
        return 'MECHANICS'
    return 'ACTUATOR'


class Motion5DEngine:
    """5D move checker on the active profile; independent of DB, GUI and Klipper."""

    def __init__(self, profile=None, settings=Motion5DSettings()):
        self.profile = profile if profile is not None else mp.load_active_profile()
        self.settings = settings
        self.machine = self.profile.fresh_machine()
        self.bed = self.machine.bed
        self.registry = self.profile.registry
        self.identity = bs.identity(self.profile)
        self.baseline = geometry_baseline(self.profile, self.machine)
        self.blocked = not self.baseline['passed']
        self.touch = float(mg._TOUCH_TOL_MM)
        self.tol = float(self.registry.clearance_tolerance_mm)
        self.lower, self.upper = (float(v) for v in self.bed.actuator_limits)
        self.ws_x = tuple(float(v) for v in self.machine.workspace_x)
        self.ws_y = tuple(float(v) for v in self.machine.workspace_y)
        self.beam = self.machine.beam
        self.ref_xy = (float(self.machine.head.x), float(self.machine.head.y))
        self.attach = self.bed.mechanical_geometry.attachment_radii()
        self._build_bodies()
        self.model = mb.BedModel.from_checker(self)
        self.engine_sha256 = engine_sha256()
        self.method = {'method': METHOD, 'motion_5d_version': MOTION_5D_VERSION,
                       'bound_5d_version': m5b.BOUND_5D_VERSION,
                       'bound_v2_version': mb.BOUND_VERSION,
                       'engine_sha256': self.engine_sha256,
                       'settings': settings.to_json()}
        self._profiles = {}

    # -- bodies ---------------------------------------------------------------
    def _build_bodies(self):
        reg, m = self.registry, self.machine
        spec = reg.get(bs.PLATE)
        if spec.geometry is None:
            raise Motion5DError('az asztal geometriája hiányzik')
        verts = spec.geometry.vertices
        local = (np.c_[verts, np.ones(len(verts))] @ np.asarray(spec.mount).T)[:, :3]
        boxes = bs.boxes_from_triangles(local[spec.geometry.faces])
        if len(boxes) != 1:
            raise Motion5DError('az asztal geometriája nem egyetlen téglatest')
        self.plate_local = boxes[0]
        m.set_head_xy(*self.ref_xy)
        self.kind, self.ref_boxes, self.unchecked, self.unsupported = {}, {}, [], []
        for s in reg:
            cid, group = s.component_id, s.motion_group
            if group == mg.BED:
                self.kind[cid] = m5b.PLATE
                continue
            if s.geometry is None:
                self.unchecked.append({'component': cid, 'status': s.status,
                                       'motion_group': group})
                continue
            if group == mg.XY_CARRIAGE:
                self.kind[cid] = 'HEAD'
            elif group == mg.XY_BEAM:
                self.kind[cid] = 'BEAM'
            elif group == mg.FIXED:
                self.kind[cid] = m5b.FIXED
            else:
                self.unsupported.append(cid)
                continue
            placed, why = reg.place(m, cid)
            if placed is None:
                self.unsupported.append(cid)
                continue
            self.ref_boxes[cid] = [mt.BoxData(b) for b in bs.boxes_from_triangles(placed.triangles)]
        zones = set(getattr(reg, 'connection_zones', {}) or {})
        allowed = set(reg.allowed_contacts)
        groups_of = {cid: reg.get(cid).motion_group for cid in self.kind}
        self.pairs, self.excluded = [], []
        ids = list(self.kind)
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                ga, gb = groups_of[a], groups_of[b]
                if ga == gb:
                    continue                                   # rigidly joined / both fixed
                key = frozenset((a, b))
                gname = _GROUP_OF.get(frozenset((ga, gb)))
                if key in allowed:
                    self.excluded.append({'pair': sorted(key), 'reason': 'PLANNED_CONTACT'
                                          if bs.PLATE in key else 'ALLOWED_CONTACT'})
                    continue
                if key in zones:
                    self.excluded.append({'pair': sorted(key),
                                          'reason': 'STRUCTURAL_CONNECTION'})
                    continue
                if gname is None:
                    continue
                # body A: plate before head before beam before frame
                first, second = (a, b) if _ORDER[self.kind[a]] <= _ORDER[self.kind[b]] else (b, a)
                req = max(float(reg.get(a).clearance_mm), float(reg.get(b).clearance_mm))
                self.pairs.append(_Pair(gname, first, second, self.kind[first],
                                        self.kind[second], req))
        # pairs whose partner has no geometry (missing parts stay visible)
        for item in self.unchecked:
            self.excluded.append({'pair': ['*', item['component']], 'reason': 'MISSING_GEOMETRY',
                                  'status': item['status']})
        for cid in self.unsupported:
            self.excluded.append({'pair': ['*', cid], 'reason': 'UNSUPPORTED_MOTION_GROUP'})
        self.pairs.sort(key=lambda p: (GROUPS.index(p.group), p.a, p.b))
        self.groups = {}
        for p in self.pairs:
            self.groups.setdefault(p.group, []).append(p)

    # -- identity / input -------------------------------------------------------
    def segment(self, q0, q1, rule=JOINT_LINEAR_5D, clearance_mm=None, **meta):
        """A segment stamped with this engine's profile / machine / geometry identity."""
        return Motion5DSegment(
            q0=tuple(q0), q1=tuple(q1), rule=rule, profile=self.profile.name,
            machine_fingerprint=self.identity['machine_fingerprint'],
            config_sha256=self.identity['config_sha256'] or '',
            geometry_model=self.identity['registry_fingerprint'],
            clearance_mm=float(clearance_mm if clearance_mm is not None else 0.0), **meta)

    def _input_errors(self, seg):
        errs, flags = [], set()
        if seg.rule not in RULES:
            errs.append(f'ismeretlen interpolációs szabály: {seg.rule}')
            flags.add('INVALID_INPUT')
        for name, q in (('Q0', seg.q0), ('Q1', seg.q1)):
            if len(q) != 5 or not all(math.isfinite(v) for v in q):
                errs.append(f'{name}: öt véges koordináta szükséges')
                flags.add('INVALID_INPUT')
        if not math.isfinite(seg.clearance_mm) or seg.clearance_mm < 0:
            errs.append('érvénytelen előírt hézag')
            flags.add('INVALID_INPUT')
        ident = self.identity
        if (seg.profile != self.profile.name or
                seg.machine_fingerprint != ident['machine_fingerprint'] or
                seg.config_sha256 != (ident['config_sha256'] or '') or
                (seg.geometry_model and seg.geometry_model != ident['registry_fingerprint'])):
            errs.append('a szegmens más profilhoz / géphez / geometriához tartozik')
            flags.add('PROFILE_MISMATCH')
        return errs, flags

    # -- kinematics ---------------------------------------------------------------
    def plate_box(self, state):
        r, t = state.basis, state.reference_point_world
        c = self.plate_local
        return bs.Box(r @ c.center + t, r @ c.axes, c.half)

    def _pose_of(self, q):
        st = self.bed.forward_kinematics(np.asarray(q[2:], dtype=float))
        return float(st.rotation_deg), float(st.tilt_deg), float(st.center_z)

    def pose_path(self, seg):
        """POSE_LINEAR_5D end poses → (a0, da, t0, dt, z0, dz) or raises Motion5DError."""
        a0, t0, z0 = self._pose_of(seg.q0)
        a1, t1, z1 = self._pose_of(seg.q1)
        if t0 <= 1e-9 and t1 <= 1e-9:
            a0 = a1 = 0.0
        elif t0 <= 1e-9:
            a0 = a1
        elif t1 <= 1e-9:
            a1 = a0
        da = (a1 - a0 + 180.0) % 360.0 - 180.0
        if abs(abs(a1 - a0) % 360.0 - 180.0) <= 1e-9 and max(t0, t1) > 1e-9:
            raise Motion5DError('POSE_AMBIGUOUS: ±180°-os azimutlépés')
        return a0, da, t0, t1 - t0, z0, z1 - z0

    def _ik_motors(self, a, t, z):
        st = self.bed.inverse_kinematics(z, t, a % 360.0)
        return tuple(float(v) for v in st.actuators)

    def pose_state_at(self, seg, u):
        a0, da, t0, dt, z0, dz = self.pose_path(seg)
        xy = seg.q0[:2] if u == 0.0 else seg.q1[:2] if u == 1.0 else \
            tuple(p + u * (r - p) for p, r in zip(seg.q0[:2], seg.q1[:2]))
        return tuple(xy) + self._ik_motors(a0 + u * da, t0 + u * dt, z0 + u * dz)

    # -- bodies at one state ----------------------------------------------------------
    def _boxes(self, q, state):
        """Every checked body at state q: plate by FK, head (X, Y), beam (Y only, beam_y =
        head_y + 10 through the reference placement), frame fixed."""
        plate = mt.BoxData(self.plate_box(state))
        hoff = np.array([q[0] - self.ref_xy[0], q[1] - self.ref_xy[1], 0.0])
        boff = np.array([0.0, q[1] - self.ref_xy[1], 0.0])
        boxes = {}
        for cid, kind in self.kind.items():
            if kind == m5b.PLATE:
                boxes[cid] = [plate]
            elif kind == 'HEAD':
                boxes[cid] = [_shift(b, hoff) for b in self.ref_boxes[cid]]
            elif kind == 'BEAM':
                boxes[cid] = [_shift(b, boff) for b in self.ref_boxes[cid]]
            else:
                boxes[cid] = self.ref_boxes[cid]
        return boxes

    def bodies_at(self, q):
        """{component: (n, 8, 3) box corners} at the commanded state q (FK for the plate)."""
        state = self.bed.forward_kinematics(np.asarray(q[2:], dtype=float))
        return {cid: np.array([b.corners for b in bl])
                for cid, bl in self._boxes(tuple(float(v) for v in q), state).items()}

    def placement_deviation(self, q):
        """Largest corner distance between ``bodies_at`` and ``registry.place`` (mm)."""
        m = self.profile.fresh_machine()
        m.set_head_xy(float(q[0]), float(q[1]))
        m.bed.set_actuators(np.asarray(q[2:], dtype=float))
        mine = self.bodies_at(q)
        worst = 0.0
        for cid, corners in mine.items():
            placed, why = self.registry.place(m, cid)
            if placed is None:
                return math.inf
            ref = np.array([b.corners() for b in bs.boxes_from_triangles(placed.triangles)])
            if ref.shape != corners.shape:
                return math.inf
            for a in corners:
                d = np.linalg.norm(a[:, None, :] - ref.reshape(-1, 3)[None], axis=2).min(axis=1)
                worst = max(worst, float(d.max()))
        return worst

    # -- one sample -----------------------------------------------------------------
    def _sample(self, u, xy, motors, required_extra, reason='', exact=False):
        q = (float(xy[0]), float(xy[1])) + tuple(float(v) for v in motors)
        try:
            state = self.bed.forward_kinematics(np.asarray(motors, dtype=float))
        except ValueError as exc:
            return _Sample(u, bs.OUT_OF_LIMITS, q, tuple(motors), reason=str(exc),
                           kind=_limit_kind(str(exc)))
        except Exception as exc:                                  # noqa: BLE001
            return _Sample(u, bs.UNKNOWN, q, tuple(motors), reason=f'{type(exc).__name__}: {exc}')
        boxes = self._boxes(q, state)
        code, slack, dist, pair, group = bs.VALID, math.inf, math.inf, None, None
        worst = (bs.VALID, -math.inf)
        gslack, gdist = {}, {}
        for p in self.pairs:
            req = max(p.required, required_extra)
            best = math.inf
            for ba in boxes[p.a]:
                for bb in boxes[p.b]:
                    gap = mt._gap(ba.amin, ba.amax, bb.amin, bb.amax)
                    if not exact and gap > req + 10.0:
                        # far: the AABB gap is a rigorous LOWER bound of the distance; the
                        # interval bound stays valid (d is 1-Lipschitz and gap ≤ d)
                        best = min(best, gap)
                        continue
                    best = min(best, mt.box_distance_fast(ba, bb))
            s = best - req
            if best <= self.touch:
                pc = bs.INTERSECTION
            elif best < req - self.tol:
                pc = bs.CLEARANCE
            else:
                pc = bs.VALID
            if (pc, -s) > worst:
                worst, code = (pc, -s), pc
            if s < gslack.get(p.group, math.inf):
                gslack[p.group] = s
            if best < gdist.get(p.group, math.inf):
                gdist[p.group] = best
            if s < slack:
                slack, dist, pair, group = s, best, f'{p.a}|{p.b}', p.group
        if self.unsupported and code == bs.VALID:
            code = bs.UNKNOWN
            reason = 'nem ellenőrizhető alkatrész: ' + ', '.join(self.unsupported)
        if (self.settings.strict_missing_geometry and self.unchecked and code == bs.VALID):
            code = bs.UNKNOWN
            reason = 'hiányzó geometria (szigorú mód): ' + ', '.join(
                c['component'] for c in self.unchecked)
        return _Sample(u, code, q, tuple(float(v) for v in motors),
                       slack if math.isfinite(slack) else None,
                       dist if math.isfinite(dist) else None, gslack, gdist, pair, group,
                       float(state.tilt_deg), reason)

    # -- the move ---------------------------------------------------------------------
    def _path(self, seg, exact=False):
        """(at(u), PathSpec or None, error) for the segment's rule (``exact``: no far-pair
        shortcut – used by the dense test oracle)."""
        x0, y0 = seg.q0[:2]
        x1, y1 = seg.q1[:2]
        req = float(seg.clearance_mm)

        def xy_at(u):
            if u == 0.0:
                return (x0, y0)
            if u == 1.0:
                return (x1, y1)
            return (x0 + u * (x1 - x0), y0 + u * (y1 - y0))

        if seg.rule == JOINT_LINEAR_5D:
            m0, m1 = np.array(seg.q0[2:]), np.array(seg.q1[2:])

            def at(u):
                m = m0 if u == 0.0 else m1 if u == 1.0 else m0 + u * (m1 - m0)
                return self._sample(u, xy_at(u), m, req, exact=exact)
            spec = mb.PathSpec(mt.JOINT_LINEAR, m0=tuple(float(v) for v in m0),
                               dm=tuple(float(v) for v in m1 - m0))
            return at, spec, None
        a0, da, t0, dt, z0, dz = self.pose_path(seg)

        def at(u):
            a, t, z = (a0, t0, z0) if u == 0.0 else (a0 + da, t0 + dt, z0 + dz) if u == 1.0 \
                else (a0 + u * da, t0 + u * dt, z0 + u * dz)
            try:
                m = self._ik_motors(a, t, z)
            except ValueError as exc:
                return _Sample(u, bs.OUT_OF_LIMITS, tuple(xy_at(u)) + (None, None, None),
                               reason=str(exc), kind=_limit_kind(str(exc)))
            return self._sample(u, xy_at(u), m, req, exact=exact)
        spec = mb.PathSpec(mt.POSE_LINEAR, a0=a0, da=da, t0=t0, dt=dt, z0=z0, dz=dz)
        return at, spec, None

    def _plate_profile(self, spec):
        moving = any(spec.dm) if spec.rule == mt.JOINT_LINEAR else any(
            (spec.da, spec.dt, spec.dz))
        if not moving:
            return None
        prof = self._profiles.get(spec)
        if prof is None:
            prof = mb.speed_profile(self.model, spec, self.settings.pieces)
            if len(self._profiles) > 256:
                self._profiles.clear()
            self._profiles[spec] = prof
        return prof

    def _pair_frames(self, kind, cid, seg, duals, slot, plate_frames):
        if kind == m5b.PLATE:
            return [plate_frames]
        boxes = self.ref_boxes[cid]
        x0, y0 = seg.q0[:2]
        dx, dy = seg.q1[0] - seg.q0[0], seg.q1[1] - seg.q0[1]
        if kind == 'HEAD':
            off, w = np.array([x0 - self.ref_xy[0], y0 - self.ref_xy[1], 0.0]), (dx, dy, 0.0)
        elif kind == 'BEAM':
            off, w = np.array([0.0, y0 - self.ref_xy[1], 0.0]), (0.0, dy, 0.0)
        else:
            off, w = np.zeros(3), (0.0, 0.0, 0.0)
        return [m5b.translating_frames(b.corners + off, b.box.axes, w, duals, slot)
                for b in boxes]

    def _speeds(self, seg):
        dx, dy = seg.q1[0] - seg.q0[0], seg.q1[1] - seg.q0[1]
        w = {'HEAD': (dx, dy, 0.0), 'BEAM': (0.0, dy, 0.0), m5b.FIXED: (0.0, 0.0, 0.0),
             m5b.PLATE: (0.0, 0.0, 0.0)}
        out = {}
        for g, pairs in self.groups.items():
            p = pairs[0]
            ka = m5b.PLATE if p.kind_a == m5b.PLATE else m5b.TRANSLATING
            kb = m5b.PLATE if p.kind_b == m5b.PLATE else m5b.TRANSLATING
            const = m5b.pair_speed_const(ka, w[p.kind_a], kb, w[p.kind_b])
            uses_plate = m5b.PLATE in (p.kind_a, p.kind_b)
            # every pair of a group has the same body kinds
            assert all((q.kind_a, q.kind_b) == (p.kind_a, p.kind_b) for q in pairs)
            out[g] = (uses_plate, const)
        return out

    def _group_separation(self, seg, spec, group, u0, u1, cache):
        key = (group, u0, u1)
        if key in cache['sep']:
            return cache['sep'][key]
        st = self.settings
        h, duals = m5b.piece_duals(u0, u1, st.sep_pieces)
        best = math.inf
        try:
            pf = None
            pairs = self.groups[group]
            if any(m5b.PLATE in (p.kind_a, p.kind_b) for p in pairs):
                pk = (u0, u1)
                pf = cache['plate'].get(pk)
                if pf is None:
                    pf = m5b.plate_frames(self.model, spec, duals)
                    cache['plate'] = {pk: pf}
            for p in pairs:
                # one frame list per box of each body (the plate is one box)
                la = self._pair_frames(p.kind_a, p.a, seg, duals, 'A', pf)
                lb_ = self._pair_frames(p.kind_b, p.b, seg, duals, 'B', pf)
                req = max(p.required, float(seg.clearance_mm))
                for A in la:
                    for B in lb_:
                        val = m5b.separation_lower_bound(A, B, h) - req - m5b.EVAL_MARGIN_MM
                        best = min(best, val)
        except mb.BoundError:
            best = -math.inf
        cache['sep'][key] = best
        cache['calls'] += 1
        return best

    def evaluate(self, seg):
        t_start = time.perf_counter()
        st = self.settings
        ident = {'profile': self.profile.name,
                 'machine_fingerprint': self.identity['machine_fingerprint'],
                 'config_sha256': self.identity['config_sha256'],
                 'geometry_model': self.identity['registry_fingerprint']}
        info_flags = set()
        if self.unchecked:
            info_flags.add('MISSING_GEOMETRY_EXCLUDED')
        if any(e['reason'] == 'PLANNED_CONTACT' for e in self.excluded):
            info_flags.add('PLANNED_CONTACT_EXCLUDED')
        if any(e['reason'] == 'STRUCTURAL_CONNECTION' for e in self.excluded):
            info_flags.add('STRUCTURAL_CONNECTION_EXCLUDED')

        def finish(status, certs, flags, **kw):
            flags = sorted(set(flags) | info_flags)
            bits = 0
            for f in flags:
                bits |= FLAG_BIT[f]
            return MotionEvaluation(
                status=status, certificates=certs, flags=flags, flag_bits=bits,
                segment_id=seg.segment_id, rule=seg.rule, identity=ident, method=self.method,
                unchecked_components=[c['component'] for c in self.unchecked],
                excluded_pairs=self.excluded, runtime_s=time.perf_counter() - t_start, **kw)

        no_certs = {c: None for c in CERTIFICATES}
        if self.blocked:
            return finish(UNRESOLVED, no_certs, {'GEOMETRY_BASELINE_BLOCKED'},
                          reason='a geometriai alapállapot-kapu nem teljesül')
        errs, fl = self._input_errors(seg)
        if errs:
            return finish(INVALID_SEGMENT, no_certs, fl, reason='; '.join(errs))
        flags = set()
        if seg.q0 == seg.q1:
            flags.add('ZERO_LENGTH')
        if seg.q0[:2] != seg.q1[:2]:
            flags.add('HEAD_MOVES')
        if seg.q0[2:] != seg.q1[2:]:
            flags.add('PLATE_MOVES')
        # -- path / bound preparation
        bound_error = ''
        try:
            at, spec, _ = self._path(seg)
        except Motion5DError as exc:
            flags.add('POSE_AMBIGUOUS')
            return finish(UNRESOLVED, {**no_certs, 'INTERPOLATION_CHECKED': False}, flags,
                          reason=str(exc))
        except ValueError as exc:                     # FK of an end state (POSE poses)
            return self._endpoint_failure(seg, finish, flags, str(exc))
        try:
            profile = self._plate_profile(spec)
            profile_ok = True
        except mb.BoundError as exc:
            profile, profile_ok, bound_error = None, False, str(exc)
            flags.add('BOUND_ERROR')
        speeds = self._speeds(seg)
        cache = {'sep': {}, 'plate': {}, 'calls': 0}
        # -- adaptive sampling with the certified 5D bound
        samples = {}
        for k in range(st.initial_intervals + 1):
            u = k / st.initial_intervals
            samples[u] = at(u)
        budget_hit = False
        intervals = []
        while True:
            ordered = sorted(samples.values(), key=lambda s: s.u)
            geo = [s for s in ordered if s.geometric]
            violation = any(s.code in (bs.CLEARANCE, bs.INTERSECTION) for s in ordered)
            best = min((s.slack for s in geo if s.slack is not None), default=math.inf)
            todo, intervals = [], []
            for si, sj in zip(ordered, ordered[1:]):
                rec = {'u0': si.u, 'u1': sj.u, 'lb': None, 'state': 'open', 'method': None,
                       'glb': None}
                intervals.append(rec)
                if not (si.geometric and sj.geometric) or si.slack is None or sj.slack is None:
                    rec['state'] = 'nongeometric'
                    continue
                if not profile_ok:
                    rec['state'] = 'unbounded'
                    continue
                ends_ok = si.slack >= -self.tol and sj.slack >= -self.tol
                lb, method, glb = self._interval_bound(seg, spec, profile, speeds, si, sj,
                                                       ends_ok and not violation, cache)
                rec['lb'], rec['method'], rec['glb'] = lb, method, glb
                if lb >= -self.tol:
                    rec['state'] = 'bounded'
                    continue
                if violation and lb >= best - st.worst_precision_mm:
                    rec['state'] = 'located'
                    continue
                if sj.u - si.u <= st.min_du * (1 + 1e-9):
                    rec['state'] = 'unbounded'
                    continue
                todo.append(0.5 * (si.u + sj.u))
            if not todo:
                break
            if len(samples) + len(todo) > st.max_samples:
                budget_hit = True
                for rec in intervals:
                    if rec['state'] == 'open':
                        rec['state'] = 'unbounded'
                break
            for u in todo:
                samples[u] = at(u)
        ordered = sorted(samples.values(), key=lambda s: s.u)
        return self._classify(seg, spec, ordered, intervals, budget_hit, flags, bound_error,
                              cache, finish)

    def _endpoint_failure(self, seg, finish, flags, reason):
        """POSE_LINEAR_5D end pose not computable (FK of an end state failed)."""
        kin = self._kinematics_endpoints(seg)
        status = kin['status'] or UNRESOLVED
        certs = {'GEOMETRY_OK': None, 'ACTUATOR_OK': kin['act'], 'MECHANICS_OK': kin['mech'],
                 'INTERPOLATION_CHECKED': False}
        flags = set(flags) | kin['flags']
        return finish(status, certs, flags, reason=reason, axis_margins_mm=kin['axis_margins'],
                      actuator_margins_mm=kin['act_margins'], violation=kin['violation'])

    def _interval_bound(self, seg, spec, profile, speeds, si, sj, try_sep, cache):
        st = self.settings
        lb, method, glb = math.inf, m5b.BOUND_5D_VERSION + ':LIPSCHITZ', {}
        for g in self.groups:
            sa, sb = si.gslack.get(g), sj.gslack.get(g)
            uses_plate, const = speeds[g]
            travel = m5b.pair_travel(profile, uses_plate, const, si.u, sj.u)
            val = m5b.lipschitz_lower(sa, sb, travel)
            how = 'L'
            hopeless = (sa is not None and sb is not None and
                        min(sa, sb) < st.sep_trigger * travel)
            if val < -self.tol and try_sep and hopeless and spec is not None:
                sep = self._group_separation(seg, spec, g, si.u, sj.u, cache)
                if sep > val:
                    val, how = sep, 'S'
            glb[g] = (val, how)
            lb = min(lb, val)
            if how == 'S':
                method = m5b.BOUND_5D_VERSION + ':SEPARATION'
        return lb, method, glb

    # -- kinematic certificates -----------------------------------------------------
    def _axis_check(self, seg):
        """X / Y workspace and beam ends along the head path (linear → ends; PROVEN)."""
        lo_x, hi_x = self.ws_x
        lo_y, hi_y = self.ws_y
        bl, bh = self.beam.head_limits
        tol = self.beam.tolerance_mm
        margins, bad = [], None
        for name, q in (('Q0', seg.q0), ('Q1', seg.q1)):
            x, y = q[0], q[1]
            mx = min(x - lo_x, hi_x - x)
            my = min(y - lo_y, hi_y - y)
            mb_ = min(x - bl, bh - x) + tol
            margins.append((mx, my, mb_))
            if (mx < 0 or my < 0 or mb_ < 0) and bad is None:
                bad = {'end': name, 'x': x, 'y': y,
                       'reason': 'X/Y a munkatéren vagy a kereszthíd végein kívül'}
        m = np.array(margins)
        return bad is None, {'x_mm': float(m[:, 0].min()), 'y_mm': float(m[:, 1].min()),
                             'beam_mm': float(m[:, 2].min())}, bad

    def _kinematics_endpoints(self, seg):
        """End-state checks shared by both rules (used when the path cannot be built)."""
        ok_axis, axis_m, bad_axis = self._axis_check(seg)
        act, mech, flags, violation = True, True, set(), None
        mins = []
        for name, q in (('Q0', seg.q0), ('Q1', seg.q1)):
            m = np.asarray(q[2:], float)
            mins.append((m - self.lower, self.upper - m))
            valid, errors = self.bed.validate_actuators(m)
            if not valid:
                act = False
                violation = violation or {'end': name, 'reason': '; '.join(errors)}
                mech = None if mech is not False else False
                continue
            try:
                self.bed.forward_kinematics(m)
            except ValueError as exc:
                mech = False
                violation = violation or {'end': name, 'reason': str(exc)}
        status = None
        if not ok_axis:
            flags.add('AXIS')
            status = AXIS_LIMIT
            violation = violation or bad_axis
        if act is False:
            flags.add('ACTUATOR')
            status = ACTUATOR_LIMIT
        if mech is False:
            flags.add('MECHANICS')
            status = MECHANICAL_LIMIT
        lo = np.min([a for a, _ in mins], axis=0)
        hi = np.min([b for _, b in mins], axis=0)
        return {'act': (act and ok_axis) if act is not None else None, 'mech': mech,
                'axis_ok': ok_axis, 'status': status, 'flags': flags, 'violation': violation,
                'axis_margins': axis_m,
                'act_margins': {f'Z{k + 1}': {'to_min': float(lo[k]), 'to_max': float(hi[k])}
                                for k in range(3)}}

    def _kinematics(self, seg, spec, ordered):
        """(axis_ok, act_z, mech, interp, detail) – True ok / False violated / None unknown."""
        st = self.settings
        ends = self._kinematics_endpoints(seg)
        axis_ok = ends['axis_ok']
        detail = {'axis_margins': ends['axis_margins'], 'violation': ends['violation']}
        if seg.rule == JOINT_LINEAR_5D:
            # PROVEN: Z1–Z3 are convex combinations of the end values → ends decide
            act_z = all(self.bed.validate_actuators(np.asarray(q[2:], float))[0]
                        for q in (seg.q0, seg.q1))
            detail['act_margins'] = ends['act_margins']
            mech = ends['mech']
            radius_lo = None
            if act_z and mech:
                # tilt ≤ larger end tilt (affine joint-plane gradient, convex norm); the end
                # FK enforced the profile limit. Telescopes / solvability: interval enclosure.
                try:
                    K = mb.kinematic_enclosure(self.model, spec, st.pieces)
                    radius_lo = K['radius_lo'].min(axis=0)
                    if not np.all(radius_lo - self.attach > 1e-9):
                        mech = None
                except mb.BoundError as exc:
                    mech = None
                    detail['bound_error'] = str(exc)
            detail['radius_lo'] = None if radius_lo is None else [float(v) for v in radius_lo]
            return axis_ok, act_z, mech, True, detail
        # POSE_LINEAR_5D
        act_z, mech = True, None
        try:
            K = mb.kinematic_enclosure(self.model, spec, st.pieces)
        except mb.BoundError as exc:
            detail['bound_error'] = str(exc)
            K = None
            act_z = None
        if K is not None:
            mlo, mhi = K['motor_lo'], K['motor_hi']
            detail['act_margins'] = {f'Z{k + 1}': {'to_min': float(mlo[:, k].min() - self.lower),
                                                   'to_max': float(self.upper - mhi[:, k].max())}
                                     for k in range(3)}
            bad = np.argwhere((mlo < self.lower + st.act_margin_mm) |
                              (mhi > self.upper - st.act_margin_mm))
            if len(bad):
                act_z = None
                at, _, _ = self._path(seg)
                for p, k in bad:
                    u = (p + 0.5) / mlo.shape[0]
                    smp = at(float(u))
                    if smp.code == bs.OUT_OF_LIMITS:
                        act_z = False
                        m = smp.motors
                        detail['violation'] = {'u': u, 'actuator': int(k) + 1,
                                               'value': None if m is None or m[k] is None
                                               else float(m[k]), 'reason': smp.reason[:200]}
                        break
                    if mhi[p, k] < self.lower or mlo[p, k] > self.upper:
                        act_z = False
                        detail['violation'] = {'u': u, 'actuator': int(k) + 1,
                                               'enclosure': [float(mlo[p, k]), float(mhi[p, k])]}
                        break
            rmin = K['radius_lo'].min(axis=0)
            detail['radius_lo'] = [float(v) for v in rmin]
            t0 = spec.t0
            t1 = spec.t0 + spec.dt
            # POSE: tilt is linear in u → max at an end
            if max(t0, t1) <= self.bed.max_tilt + 1e-9 and np.all(rmin - self.attach > 1e-9):
                mech = True
            elif max(t0, t1) > self.bed.max_tilt + 1e-9:
                mech = False
        # end-pose consistency IK(FK(Q)) = Q
        dev = 0.0
        for u, q in ((0.0, seg.q0), (1.0, seg.q1)):
            try:
                m = self.pose_state_at(seg, u)[2:]
                dev = max(dev, float(np.max(np.abs(np.asarray(m) - np.asarray(q[2:])))))
            except ValueError:
                dev = math.inf
        detail['endpoint_deviation_mm'] = dev
        interp = dev <= st.pose_endpoint_tol_mm
        return axis_ok, act_z, mech, interp, detail

    # -- classification ------------------------------------------------------------------
    def _classify(self, seg, spec, ordered, intervals, budget_hit, flags, bound_error, cache,
                  finish):
        tol = self.tol
        codes = [s.code for s in ordered]
        flags = set(flags)
        if bs.INTERSECTION in codes:
            flags.add('INTERSECTION')
        if bs.CLEARANCE in codes:
            flags.add('CLEARANCE')
        if bs.UNKNOWN in codes:
            flags.add('UNKNOWN_PART')
        limit_samples = [s for s in ordered if s.code == bs.OUT_OF_LIMITS]
        unbounded = [r for r in intervals if r['state'] in ('unbounded', 'open')]
        nongeo = [r for r in intervals if r['state'] == 'nongeometric']
        if unbounded:
            flags.add('UNBOUNDED')
        if budget_hit:
            flags.add('BUDGET')
        geo = [s for s in ordered if s.geometric and s.slack is not None]
        if any(abs(s.slack) <= tol for s in geo):
            flags.add('TIE')
        if len(geo) >= 3 and geo[0].u == 0.0 and geo[-1].u == 1.0:
            inner = [s.slack for s in geo[1:-1]]
            if inner and min(inner) < min(geo[0].slack, geo[-1].slack) - tol:
                flags.add('INTERIOR_DIP')
        motors = [s.motors for s in ordered if s.motors is not None and None not in s.motors]
        if len(motors) >= 3:
            d = np.diff(np.array(motors), axis=0)
            if any(((d[:, k] > 1e-9).any() and (d[:, k] < -1e-9).any()) for k in range(3)):
                flags.add('ACT_NONMONOTONIC')
        nsep = sum(1 for r in intervals if r['state'] == 'bounded' and
                   r['method'] and r['method'].endswith('SEPARATION'))
        if nsep:
            flags.add('SEPARATION_CERTIFICATE')
        # geometric status
        if 'INTERSECTION' in flags:
            geo_status = INTERSECTION
        elif 'CLEARANCE' in flags:
            geo_status = CLEARANCE_VIOLATION
        elif unbounded or nongeo or budget_hit or 'UNKNOWN_PART' in flags or not intervals:
            geo_status = UNRESOLVED
        else:
            geo_status = NO_DETECTED_VIOLATION
        all_bounded = bool(intervals) and all(r['state'] == 'bounded' for r in intervals)
        geometry_ok = geo_status == NO_DETECTED_VIOLATION and all_bounded
        # kinematic certificates (separate from the geometry)
        axis_ok, act_z, mech, interp, kin = self._kinematics(seg, spec, ordered)
        for s_ in limit_samples:                   # FK / IK proved a limit violation at u
            if s_.kind == 'MECHANICS':
                mech = False
            else:
                act_z = False
            kin['violation'] = kin.get('violation') or {'u': s_.u, 'reason': s_.reason[:200]}
        if not axis_ok or act_z is False:
            act = False
        elif act_z is None:
            act = None
        else:
            act = True
        if interp is False:
            flags.add('ENDPOINT_MISMATCH')
        if geo_status in (CLEARANCE_VIOLATION, INTERSECTION):
            geometry_cert = False
        elif geometry_ok:
            geometry_cert = True
        else:
            geometry_cert = None
        certs = {'GEOMETRY_OK': geometry_cert, 'ACTUATOR_OK': act, 'MECHANICS_OK': mech,
                 'INTERPOLATION_CHECKED': interp}
        kin_status = None
        if not axis_ok:
            flags.add('AXIS')
            kin_status = AXIS_LIMIT
        if act_z is False:
            flags.add('ACTUATOR')
            kin_status = ACTUATOR_LIMIT
        if mech is False:
            flags.add('MECHANICS')
            kin_status = MECHANICAL_LIMIT
        if act is None or mech is None:
            flags.add('KINEMATIC_UNCHECKED')
        status = geo_status
        if kin_status is not None and SEVERITY[kin_status] > SEVERITY[status]:
            status = kin_status
        if status == NO_DETECTED_VIOLATION and not all(v is True for v in certs.values()):
            status = UNRESOLVED
        # results
        worst = min(geo, key=lambda s: (s.slack, s.u)) if geo else None
        glb = {}
        for r in intervals:
            for g, (v, _) in (r['glb'] or {}).items():
                glb[g] = min(glb.get(g, math.inf), v)
        lbs = [r['lb'] for r in intervals if r['lb'] is not None]
        cert_lb = min(lbs) if (all_bounded and lbs) else None
        cert_dist = None
        if cert_lb is not None:
            req = float(seg.clearance_mm)
            cert_dist = min(v + max(max(p.required for p in self.groups[g]), req)
                            for g, v in glb.items()) if glb else None
        gmin = {}
        for s_ in geo:
            for g, v in s_.gslack.items():
                gmin[g] = min(gmin.get(g, math.inf), v)
        unres = [{'u0': r['u0'], 'u1': r['u1'], 'state': r['state']}
                 for r in intervals if r['state'] in ('unbounded', 'open', 'nongeometric')][:50]
        reason = '' if status == NO_DETECTED_VIOLATION else self._reason(
            status, flags, bound_error, kin, unres)
        return finish(
            status, certs, flags,
            observed_min_distance_mm=worst.distance if worst else None,
            observed_min_slack_mm=worst.slack if worst else None,
            observed_min_exact=(worst.slack <= 10.0) if worst else None,
            certified_slack_lb_mm=cert_lb, certified_distance_lb_mm=cert_dist,
            group_lb_mm={g: (v if math.isfinite(v) else None) for g, v in sorted(glb.items())}
            if all_bounded else {},
            group_min_slack_mm={g: v for g, v in sorted(gmin.items())},
            critical_u=worst.u if worst else (limit_samples[0].u if limit_samples else None),
            critical_pair=worst.pair if worst else None,
            critical_group=worst.group if worst else None,
            actuator_margins_mm=kin.get('act_margins'), axis_margins_mm=kin.get('axis_margins'),
            samples=len(ordered), intervals_checked=len(intervals),
            intervals_closed=sum(1 for r in intervals if r['state'] == 'bounded'),
            intervals_separation=nsep, unresolved_intervals=unres,
            violation=kin.get('violation'), reason=reason)

    @staticmethod
    def _reason(status, flags, bound_error, kin, unres):
        if status in (CLEARANCE_VIOLATION, INTERSECTION):
            return 'mintában kimutatott hézagsértés' if status == CLEARANCE_VIOLATION else \
                'mintában kimutatott áthatás'
        if status in (AXIS_LIMIT, ACTUATOR_LIMIT, MECHANICAL_LIMIT):
            v = kin.get('violation') or {}
            return f"határsértés: {v.get('reason', '')}"[:300]
        parts = []
        if bound_error:
            parts.append('korlát nem számítható: ' + bound_error)
        for f in ('UNKNOWN_PART', 'BUDGET', 'UNBOUNDED', 'ENDPOINT_MISMATCH',
                  'KINEMATIC_UNCHECKED'):
            if f in flags:
                parts.append(f)
        if unres:
            parts.append(f'{len(unres)} nem lezárt intervallum')
        return '; '.join(parts)[:300] or 'hiányzó igazolás'


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_ENGINES = {}


def engine_for(profile_name=None, settings=Motion5DSettings()):
    """Return the checker for the selected profile, subject to the geometry gate."""
    profile_name = mp.resolve_profile_name(profile_name)
    key = (profile_name, settings)
    eng = _ENGINES.get(key)
    if eng is None:
        eng = Motion5DEngine(mp.load_active_profile(profile_name), settings)
        _ENGINES[key] = eng
    return eng


def evaluate_motion_5d(segment, settings=Motion5DSettings(), engine=None):
    """MotionEvaluation of one segment. No log, no file, no point generation, no optimizer."""
    eng = engine if engine is not None else engine_for(settings=settings)
    return eng.evaluate(segment)


def engine_sha256():
    parts = [MOTION_5D_VERSION, m5b.module_sha256(), mt.module_sha256()] + [
        inspect.getsource(obj) for obj in (
            Motion5DSettings, Motion5DSegment, geometry_baseline, _shift, _Pair, _Sample,
            _limit_kind, Motion5DEngine)] + [repr(_ORDER)]
    return hashlib.sha256('\n'.join(parts).encode('utf-8')).hexdigest()
