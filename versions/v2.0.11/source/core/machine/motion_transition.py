"""TASK-02.7.6A – continuous bed-motion transitions between checked grid states.

The head (and the gantry beam that follows it) stays at ONE XY; only the bed
moves (plate height, tilt, azimuth). Two FREE end states do NOT make the move
between them free: this module evaluates the path the machine actually runs.

Interpolation rules
-------------------
``JOINT_LINEAR`` (executed path, default)
    The machine commands only the three bed actuators Z1/Z2/Z3. A coordinated
    move interpolates the commanded axis values linearly and synchronously:
    ``m(u) = m0 + u·(m1 − m0)``, u ∈ [0, 1]. The plate pose at u comes from the
    profile's own forward kinematics. Plate tilt, azimuth and height are NOT
    linear in u, and the plate–part distance is not monotonic.
``POSE_LINEAR`` (comparison only)
    Linear (azimuth along the shorter arc, tilt, plate Z) with inverse
    kinematics at every sample. This is what the TASK-03 ToolpathFollower and the
    TASK-02.7.5 sliver probe sampled; the controller does not run it unless the
    slicer splits the move into small JOINT_LINEAR steps.

Per sample: actuator values, mechanical validity (profile FK: actuator travel,
max tilt, telescope length), head–plate, beam–plate and other-part distances
(exact oriented-box distance, the same ``boundary_search.box_distance`` as the
search), the required clearance (5 mm) with the registry tolerance.

Adaptive sampling with a geometric lower bound
----------------------------------------------
The plate is one rigid box; head, beam and frame are static. For two plate
placements the Hausdorff distance is at most the largest corner displacement
(the displacement field of a rigid motion is affine), and every pair distance
(hence the slack ``min_p d_p − required_p``) is 1-Lipschitz in it. Inside an
interval [ui, uj] every point moves at most its corner arc length, so

    slack(u) ≥ max(slack_i − A(u), slack_j − B(u)) ≥ (slack_i + slack_j − L) / 2,

where A(u) / B(u) is the largest corner path length from the left / right
end and L = arc_safety · max_corner |c_j − c_i| bounds A(u) + B(u).
``arc_safety`` covers arc vs chord and uneven corner speeds; it is checked
numerically (``bound_factor``), it is not derived analytically. Intervals whose bound
reaches the clearance tolerance are closed; others are bisected (risk-driven
densification) down to ``min_du``. An interval that can be neither closed nor
refined keeps the transition UNRESOLVED.

Transition status (never SAFE; the machine stays NOT_QUALIFIED)
    NO_DETECTED_VIOLATION  no violation in the samples and the bound closed
                           every interval. This is not a physical safety proof:
                           missing parts (frame posts, Z carriages) are not checked.
    CLEARANCE_VIOLATION    some sample below the required clearance
    INTERSECTION           some sample with geometric contact / penetration
    ACTUATOR_LIMIT         some sample outside the actuator / mechanical limits
    UNRESOLVED             no violation found, but the path is not bounded
                           (refinement or sample budget exhausted, UNKNOWN parts,
                           endpoint mismatch).
"""
from __future__ import annotations

import hashlib
import inspect
import json
import math
from dataclasses import asdict, dataclass, field
from typing import Optional

import numpy as np

try:
    from . import boundary_search as bs
    from . import head_position_search as hp
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import head_position_search as hp

TRANSITION_VERSION = '1'
SCHEMA_VERSION = '1'
QUALIFICATION = 'NOT_QUALIFIED'

JOINT_LINEAR, POSE_LINEAR = 'JOINT_LINEAR', 'POSE_LINEAR'
RULES = (JOINT_LINEAR, POSE_LINEAR)

NO_DETECTED_VIOLATION = 'NO_DETECTED_VIOLATION'
CLEARANCE_VIOLATION = 'CLEARANCE_VIOLATION'
INTERSECTION = 'INTERSECTION'
ACTUATOR_LIMIT = 'ACTUATOR_LIMIT'
UNRESOLVED = 'UNRESOLVED'
STATUSES = (NO_DETECTED_VIOLATION, CLEARANCE_VIOLATION, INTERSECTION, ACTUATOR_LIMIT,
            UNRESOLVED)
STATUS_CODE = {s: i for i, s in enumerate(STATUSES)}

# flag bits of a transition (several can be set)
F_CLEARANCE = 1           # a sample below the required clearance
F_INTERSECTION = 2        # a sample with contact / penetration
F_ACTUATOR = 4            # a sample outside actuator / mechanical limits
F_UNKNOWN = 8             # a sample with an undecidable part
F_UNBOUNDED = 16          # an interval neither closed by the bound nor refinable
F_BUDGET = 32             # sample budget exhausted before all intervals closed
F_TIE = 64                # a sample within the tolerance of the clearance (numeric tie)
F_ENDPOINT_MISMATCH = 128  # endpoint state differs from the stored grid state
F_INTERIOR_DIP = 256      # interior slack below both endpoints (non-monotonic)
F_ACT_NONMONOTONIC = 512  # an actuator value is non-monotonic along the path
FLAGS = {'CLEARANCE': F_CLEARANCE, 'INTERSECTION': F_INTERSECTION, 'ACTUATOR': F_ACTUATOR,
         'UNKNOWN': F_UNKNOWN, 'UNBOUNDED': F_UNBOUNDED, 'BUDGET': F_BUDGET, 'TIE': F_TIE,
         'ENDPOINT_MISMATCH': F_ENDPOINT_MISMATCH, 'INTERIOR_DIP': F_INTERIOR_DIP,
         'ACT_NONMONOTONIC': F_ACT_NONMONOTONIC}

PAIRS = (None, 'HEAD_TO_BED', 'BEAM_TO_BED', 'OTHER')
PAIR_CODE = {p: i for i, p in enumerate(PAIRS)}


class TransitionError(ValueError):
    pass


@dataclass(frozen=True)
class TransitionSettings:
    rule: str = JOINT_LINEAR
    initial_intervals: int = 4
    min_du: float = 1.0 / 131072.0      # finest interval: 2^-17 of the move (clearance ties)
    max_samples: int = 400              # per transition, endpoints included
    arc_safety: float = 1.05            # arc length ≤ arc_safety · chord (checked numerically)
    worst_precision_mm: float = 0.01    # worst slack of a violating move located to this

    def __post_init__(self):
        if self.rule not in RULES:
            raise TransitionError(f'ismeretlen interpolációs szabály: {self.rule}')
        if self.initial_intervals < 1 or not 0 < self.min_du < 1 or self.arc_safety < 1.0:
            raise TransitionError('érvénytelen átmenet-beállítás')

    def to_json(self):
        return asdict(self)


def module_sha256():
    """Hash of the code that decides transition results (not reporting helpers)."""
    parts = [TRANSITION_VERSION] + [inspect.getsource(obj) for obj in (
        TransitionSettings, Sample, MotionChecker, classify_transition, _sample_order,
        interval_lower_bound, BoxData, _overlap_fast, box_distance_fast, _gap)]
    return hashlib.sha256('\n'.join(parts).encode('utf-8')).hexdigest()


def transition_config_id(identity, search_settings, transition_settings, head_xy):
    payload = json.dumps({
        'version': TRANSITION_VERSION, 'module_sha256': module_sha256(),
        'engine_sha256': bs.engine_sha256(), 'hp_module_sha256': hp.module_sha256(),
        'identity': identity,
        'search_settings': {k: v for k, v in search_settings.to_json().items()
                            if k not in bs.RUNTIME_ONLY_SETTINGS},
        'transition_settings': transition_settings.to_json(),
        'head_xy': [round(float(v), 9) for v in head_xy]}, sort_keys=True)
    return 'mtrans-' + hashlib.sha256(payload.encode('utf-8')).hexdigest()[:20]


# ---------------------------------------------------------------------------
# Samples
# ---------------------------------------------------------------------------

@dataclass
class Sample:
    u: float
    code: int                          # bs.VALID / CLEARANCE / INTERSECTION / OUT_OF_LIMITS / UNKNOWN
    motors: Optional[tuple] = None     # Z1, Z2, Z3 (mm, down-positive)
    slack: Optional[float] = None      # min over partners of d − required (mm)
    d_head: Optional[float] = None
    d_beam: Optional[float] = None
    d_other: Optional[float] = None
    pair: Optional[str] = None         # tightest pair (HEAD_TO_BED / BEAM_TO_BED / OTHER)
    pose: Optional[tuple] = None       # (azimuth, tilt, plate_z world) from FK
    corners: Optional[np.ndarray] = field(default=None, repr=False)
    reason: str = ''

    @property
    def geometric(self):
        return self.code in (bs.VALID, bs.CLEARANCE, bs.INTERSECTION)

    @property
    def min_distance(self):
        vals = [d for d in (self.d_head, self.d_beam, self.d_other)
                if d is not None and math.isfinite(d)]
        return min(vals) if vals else None

    def row(self):
        m = self.motors or (None, None, None)
        p = self.pose or (None, None, None)
        return (self.u, self.code, *m, *p, self.slack, self.d_head, self.d_beam, self.d_other,
                PAIR_CODE[self.pair], self.reason[:200])


def _gap(amin, amax, bmin, bmax):
    """bs.aabb_gap on precomputed AABBs (same arithmetic)."""
    gap = np.maximum(np.maximum(amin - bmax, bmin - amax), 0.0)
    return float(np.linalg.norm(gap))


_SIGNS = np.array([[sx, sy, sz] for sx in (-1.0, 1.0) for sy in (-1.0, 1.0)
                   for sz in (-1.0, 1.0)])
_EDGE_IDX = [(k, i, j, si, sj) for k in range(3) for i, j in [[n for n in range(3) if n != k]]
             for si in (-1.0, 1.0) for sj in (-1.0, 1.0)]


class BoxData:
    """A box with its corners / edges precomputed (same values as bs.Box.corners/edges)."""

    __slots__ = ('box', 'corners', 'starts', 'ends', 'amin', 'amax')

    def __init__(self, box, corners=None):
        self.box = box
        c, ax, h = box.center, box.axes, box.half
        self.corners = (c + (_SIGNS * h) @ ax.T) if corners is None else corners
        starts, ends = [], []
        for k, i, j, si, sj in _EDGE_IDX:
            base = c + si * h[i] * ax[:, i] + sj * h[j] * ax[:, j]
            starts.append(base - h[k] * ax[:, k])
            ends.append(base + h[k] * ax[:, k])
        self.starts, self.ends = np.array(starts), np.array(ends)
        self.amin, self.amax = self.corners.min(axis=0), self.corners.max(axis=0)


def _overlap_fast(a, b, eps=1e-9):
    """bs._overlap (separating-axis test), vectorized over the 15 axes."""
    aa, ba = a.axes.T, b.axes.T                          # rows = unit axes
    cross = np.cross(aa[:, None, :], ba[None, :, :]).reshape(9, 3)
    axes = np.vstack((aa, ba, cross))
    n = np.linalg.norm(axes, axis=1)
    keep = n >= 1e-9
    axes = axes[keep] / n[keep, None]
    ra = np.abs(axes @ a.axes) @ a.half
    rb = np.abs(axes @ b.axes) @ b.half
    sep = np.abs(axes @ (b.center - a.center)) > ra + rb + eps
    return not sep.any()


def box_distance_fast(a, b):
    """bs.box_distance for two BoxData (exact oriented-box distance, 0 when they meet)."""
    if _overlap_fast(a.box, b.box):
        return 0.0
    edge = bs._segment_distances(a.starts[:, None], a.ends[:, None], b.starts[None],
                                 b.ends[None]).min()
    return float(min(bs._point_box_distance(a.corners, b.box).min(),
                     bs._point_box_distance(b.corners, a.box).min(), edge))


def interval_lower_bound(slack_i, slack_j, chord, arc_safety):
    """Lower bound of the slack inside an interval from its two end samples.

    With A(u), B(u) the largest corner path length from the left / right end,
    slack(u) ≥ max(slack_i − A, slack_j − B) and A + B ≤ L = arc_safety · chord
    (checked by ``bound_factor``), hence slack(u) ≥ (slack_i + slack_j − L) / 2.
    """
    lb = 0.5 * (slack_i + slack_j - arc_safety * chord)
    return min(lb, slack_i, slack_j)


def _sample_order(samples):
    return sorted(samples.values(), key=lambda s: s.u)


class MotionChecker:
    """Transitions of the plate with the head / beam fixed at the evaluator's XY."""

    def __init__(self, evaluator, settings=TransitionSettings()):
        if not isinstance(evaluator, hp.HeadPositionEvaluator):
            raise TransitionError('fejpozíciós kiértékelő szükséges (rögzített fej XY)')
        self.ev = evaluator
        self.settings = settings
        self.machine = evaluator.machine
        self.bed = evaluator.machine.bed
        self.profile = evaluator.profile
        self.touch, self.tol = evaluator.touch, evaluator.tolerance
        self.lower, self.upper = self.bed.actuator_limits
        reg = evaluator.registry
        spec = reg.get(bs.PLATE)
        if spec.geometry is None:
            raise TransitionError('az asztal geometriája hiányzik')
        verts = spec.geometry.vertices
        local = (np.c_[verts, np.ones(len(verts))] @ np.asarray(spec.mount).T)[:, :3]
        boxes = bs.boxes_from_triangles(local[spec.geometry.faces])
        if len(boxes) != 1:
            raise TransitionError('az asztal geometriája nem egyetlen téglatest')
        self.plate_local = boxes[0]
        self.partners = []
        self.unknown_partners = []
        for p in evaluator.partners:
            if p.mode == 'unsupported':
                self.unknown_partners.append(p.component_id)
                continue
            if p.component_id in hp.HEAD_PARTS:
                group = 'HEAD_TO_BED'
            elif p.component_id == hp.BEAM:
                group = 'BEAM_TO_BED'
            else:
                group = 'OTHER'
            self.partners.append((p, group, [BoxData(b) for b in p.boxes]))
        self.head_xy = evaluator.head_xy
        self._check_head()

    def _check_head(self):
        m = self.machine
        if abs(m.head.x - self.head_xy[0]) > 1e-9 or abs(m.head.y - self.head_xy[1]) > 1e-9:
            raise TransitionError('a fej elmozdult; a vizsgálat rögzített fej XY-t feltételez')

    # -- kinematics ------------------------------------------------------------
    def pose_motors(self, azimuth, tilt, plate_z):
        """IK of a pose with the search's own rules → (motors, None) or (None, (code, reason))."""
        code, reason = self.ev.set_pose(azimuth, tilt, plate_z)
        if code is not None:
            return None, (code, reason)
        return tuple(float(v) for v in self.bed.motors), None

    def plate_box(self, state):
        """Plate box placed by the FK state (validated against registry.place)."""
        r, t = state.basis, state.reference_point_world
        c = self.plate_local
        return bs.Box(r @ c.center + t, r @ c.axes, c.half)

    def sample(self, u, motors, reason=''):
        """State of the plate at the given actuator values (head not moved)."""
        motors = tuple(float(v) for v in motors)
        try:
            state = self.bed.forward_kinematics(np.array(motors))
        except ValueError as exc:
            return Sample(u, bs.OUT_OF_LIMITS, motors, reason=str(exc))
        except Exception as exc:                                  # noqa: BLE001
            return Sample(u, bs.UNKNOWN, motors, reason=f'{type(exc).__name__}: {exc}')
        plate = BoxData(self.plate_box(state))
        corners, pmin, pmax = plate.corners, plate.amin, plate.amax
        z_world = float(self.profile.model_to_world(np.asarray(
            state.reference_point_world)[None])[0, 2])
        pose = (float(state.rotation_deg), float(state.tilt_deg), z_world)
        dist = {'HEAD_TO_BED': math.inf, 'BEAM_TO_BED': math.inf, 'OTHER': math.inf}
        code, slack, pair = bs.VALID, math.inf, None
        worst = (bs.VALID, -math.inf)
        for partner, group, boxes in self.partners:
            best = math.inf
            for box in boxes:
                gap = _gap(box.amin, box.amax, pmin, pmax)
                if gap > partner.required + 10.0:        # rigorous lower bound, far away
                    best = min(best, gap)
                    continue
                best = min(best, box_distance_fast(box, plate))
            dist[group] = min(dist[group], best)
            s = best - partner.required
            if best <= self.touch:
                pc = bs.INTERSECTION
            elif best < partner.required - self.tol:
                pc = bs.CLEARANCE
            else:
                pc = bs.VALID
            if (pc, -s) > worst:
                worst = (pc, -s)
                code = pc
            if s < slack:
                slack, pair = s, group
        if code == bs.VALID and self.unknown_partners:
            code = bs.UNKNOWN
            reason = 'nem ellenőrizhető partner: ' + ', '.join(self.unknown_partners)

        def fin(v):
            return v if math.isfinite(v) else None
        return Sample(u, code, motors, slack if math.isfinite(slack) else None,
                      fin(dist['HEAD_TO_BED']), fin(dist['BEAM_TO_BED']), fin(dist['OTHER']),
                      pair, pose, corners, reason)

    # -- paths -----------------------------------------------------------------
    def path(self, start_pose, end_pose, rule=None):
        """u → Sample along the move between two poses (azimuth, tilt, plate_z world)."""
        rule = rule or self.settings.rule
        a0, t0, z0 = (float(v) for v in start_pose)
        a1, t1, z1 = (float(v) for v in end_pose)
        if rule == POSE_LINEAR:
            da = (a1 - a0 + 180.0) % 360.0 - 180.0

            def at(u):
                if u == 0.0:
                    pose = (a0, t0, z0)
                elif u == 1.0:
                    pose = (a1, t1, z1)
                else:
                    pose = ((a0 + u * da) % 360.0, t0 + u * (t1 - t0), z0 + u * (z1 - z0))
                m, err = self.pose_motors(*pose)
                if m is None:
                    return Sample(u, err[0], None, reason=err[1] or '', pose=pose)
                return self.sample(u, m)
            return at, None
        m0, e0 = self.pose_motors(a0, t0, z0)
        m1, e1 = self.pose_motors(a1, t1, z1)
        if m0 is None or m1 is None:
            # the move is not defined: an end state is outside the limits
            err = e0 or e1
            return None, err
        m0, m1 = np.array(m0), np.array(m1)

        def at(u):
            if u == 0.0:
                m = m0
            elif u == 1.0:
                m = m1
            else:
                m = m0 + u * (m1 - m0)
            return self.sample(u, m)
        return at, (tuple(m0), tuple(m1))

    # -- adaptive check --------------------------------------------------------
    def check(self, start_pose, end_pose, rule=None, keep_samples=False):
        """Evaluate one move; returns a result dict (see ``classify_transition``)."""
        st = self.settings
        rule = rule or st.rule
        self._check_head()
        at, info = self.path(start_pose, end_pose, rule)
        if at is None:
            code, reason = info
            s = Sample(0.0, code, None, reason=reason or '')
            return classify_transition({0.0: s}, [], self, rule, keep_samples,
                                       endpoint_undefined=True)
        samples = {}
        for k in range(st.initial_intervals + 1):
            u = k / st.initial_intervals
            samples[u] = at(u)
        intervals = []
        budget_hit = False
        while True:
            ordered = _sample_order(samples)
            geo = [s for s in ordered if s.geometric]
            violation = any(s.code in (bs.CLEARANCE, bs.INTERSECTION) for s in ordered)
            best = min((s.slack for s in geo if s.slack is not None), default=math.inf)
            todo, intervals = [], []
            for si, sj in zip(ordered, ordered[1:]):
                rec = {'u0': si.u, 'u1': sj.u, 'lb': None, 'state': 'open'}
                intervals.append(rec)
                if not (si.geometric and sj.geometric) or si.slack is None or sj.slack is None:
                    rec['state'] = 'nongeometric'
                    continue
                chord = float(np.max(np.linalg.norm(sj.corners - si.corners, axis=1)))
                lb = interval_lower_bound(si.slack, sj.slack, chord, st.arc_safety)
                rec['lb'], rec['chord'] = lb, chord
                if lb >= -self.tol:
                    rec['state'] = 'bounded'
                    continue
                if violation and lb >= best - st.worst_precision_mm:
                    rec['state'] = 'located'        # cannot hide a worse minimum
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
        return classify_transition(samples, intervals, self, rule, keep_samples,
                                   budget_hit=budget_hit)


def classify_transition(samples, intervals, checker, rule, keep_samples=False,
                        budget_hit=False, endpoint_undefined=False):
    """Final status + record of one evaluated move."""
    ordered = _sample_order(samples)
    tol = checker.tol
    flags = 0
    codes = [s.code for s in ordered]
    if bs.INTERSECTION in codes:
        flags |= F_INTERSECTION
    if bs.CLEARANCE in codes:
        flags |= F_CLEARANCE
    if bs.OUT_OF_LIMITS in codes:
        flags |= F_ACTUATOR
    if bs.UNKNOWN in codes:
        flags |= F_UNKNOWN
    unbounded = sum(1 for r in intervals if r['state'] == 'unbounded')
    if unbounded:
        flags |= F_UNBOUNDED
    if budget_hit:
        flags |= F_BUDGET
    geo = [s for s in ordered if s.geometric and s.slack is not None]
    if any(abs(s.slack) <= tol for s in geo):
        flags |= F_TIE
    if len(geo) >= 3 and geo[0].u == 0.0 and geo[-1].u == 1.0:
        inner = [s.slack for s in geo[1:-1]]
        if inner and min(inner) < min(geo[0].slack, geo[-1].slack) - tol:
            flags |= F_INTERIOR_DIP
    motors = [s.motors for s in ordered if s.motors is not None]
    if len(motors) >= 3:
        arr = np.array(motors)
        d = np.diff(arr, axis=0)
        eps = 1e-9
        if any(((d[:, k] > eps).any() and (d[:, k] < -eps).any()) for k in range(3)):
            flags |= F_ACT_NONMONOTONIC
    if flags & F_INTERSECTION:
        status = INTERSECTION
    elif flags & F_ACTUATOR:
        status = ACTUATOR_LIMIT
    elif flags & F_CLEARANCE:
        status = CLEARANCE_VIOLATION
    elif flags & (F_UNKNOWN | F_UNBOUNDED | F_BUDGET) or endpoint_undefined:
        status = UNRESOLVED
    else:
        status = NO_DETECTED_VIOLATION
    worst = min(geo, key=lambda s: (s.slack, s.u)) if geo else None
    bad = [s for s in ordered if s.code != bs.VALID]
    lbs = [r['lb'] for r in intervals if r.get('lb') is not None]
    widths = [r['u1'] - r['u0'] for r in intervals]
    bounded = [r for r in intervals if r['state'] == 'bounded']
    act = [min(min(m) - checker.lower, checker.upper - max(m)) for m in motors]
    out = {
        'rule': rule, 'status': status, 'flags': flags, 'samples': len(ordered),
        'min_slack_mm': worst.slack if worst else None,
        'min_distance_mm': worst.min_distance if worst else None,
        'min_pair': worst.pair if worst else None,
        'min_d_head_mm': min((s.d_head for s in geo if s.d_head is not None), default=None),
        'min_d_beam_mm': min((s.d_beam for s in geo if s.d_beam is not None), default=None),
        'min_d_other_mm': min((s.d_other for s in geo if s.d_other is not None), default=None),
        'worst_u': worst.u if worst else (bad[0].u if bad else None),
        'worst_code': worst.code if worst else (bad[0].code if bad else None),
        'worst_motors': worst.motors if worst else None,
        'worst_pose': worst.pose if worst else None,
        'endpoint_slack': (geo[0].slack if geo and geo[0].u == 0.0 else None,
                           geo[-1].slack if geo and geo[-1].u == 1.0 else None),
        'endpoint_codes': (ordered[0].code, ordered[-1].code if ordered[-1].u == 1.0 else None),
        'violation_samples': len(bad),
        'violation_u_range': (bad[0].u, bad[-1].u) if bad else None,
        'violation_codes': sorted({s.code for s in bad}),
        'first_violation_reason': bad[0].reason[:200] if bad else '',
        'bound_lb_mm': min(lbs) if lbs and len(bounded) == len(intervals) else None,
        'min_interval_lb_mm': min(lbs) if lbs else None,
        'intervals': len(intervals), 'intervals_bounded': len(bounded),
        'intervals_unbounded': unbounded,
        'finest_du': min(widths) if widths else None,
        'actuator_margin_min_mm': min(act) if act else None,
        'endpoint_undefined': endpoint_undefined,
    }
    if keep_samples:
        out['sample_rows'] = [s.row() for s in ordered]
    return out


# ---------------------------------------------------------------------------
# Numeric checks of the bound (not part of the decision path)
# ---------------------------------------------------------------------------

def bound_factor(checker, start_pose, end_pose, u0=0.0, u1=1.0, n=32, rule=None):
    """Numeric check of ``arc_safety`` on [u0, u1]: max over u of (A(u) + B(u)) / chord.

    A(u), B(u): largest corner polyline length (n steps) from u0 / to u1; chord:
    largest corner displacement between u0 and u1. None if a sample is not placeable.
    """
    at, _ = checker.path(start_pose, end_pose, rule)
    if at is None:
        return None
    pts = []
    for k in range(n + 1):
        s = at(u0 + (u1 - u0) * k / n)
        if s.corners is None:
            return None
        pts.append(s.corners)
    pts = np.array(pts)                                   # (n+1, 8, 3)
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=2)    # (n, 8)
    cum = np.vstack((np.zeros(8), np.cumsum(seg, axis=0)))
    a = cum.max(axis=1)
    b = (cum[-1] - cum).max(axis=1)
    chord = np.linalg.norm(pts[-1] - pts[0], axis=1).max()
    if chord <= 1e-9:
        return 1.0
    return float((a + b).max() / chord)


def placement_deviation(checker, motors):
    """Max corner distance between the FK placement and registry.place (mm)."""
    sample = checker.sample(0.0, motors)
    if sample.corners is None:
        return None
    checker.bed.set_actuators(np.array(motors))
    ref = checker.ev.plate_box()
    ref_c = ref.corners()
    d = np.linalg.norm(sample.corners[:, None, :] - ref_c[None, :, :], axis=2)
    return float(d.min(axis=1).max())
