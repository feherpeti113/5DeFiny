"""EVOLVE-02A – bounded, steady-state evolutionary 5D travel-path optimizer.

Scope (EVOLVE-02A, first iteration)
-----------------------------------
* Non-extruding TRAVEL paths only (E = 0). No contour / infill / deposition, no
  nozzle–workpiece contact, no topology change, no G-code, no machine motion.
* Every segment of every candidate is validated by the UNCHANGED TASK-02.7.6B
  checker (``motion_5d.Motion5DEngine.segment`` + ``evaluate``; one engine per
  process). The optimizer never edits the validator, the profile, the
  kinematics or the geometry.
* A candidate is ``FEASIBLE_MODEL`` only if EVERY segment is
  ``NO_DETECTED_VIOLATION`` with all four certificates True
  (GEOMETRY_OK ∧ ACTUATOR_OK ∧ MECHANICS_OK ∧ INTERPOLATION_CHECKED) and the path
  is continuous with the fixed start / goal. Anything else is a rejection and is
  never rewarded. ``FEASIBLE_MODEL`` is a statement about the modelled machine:
  physical qualification stays ``NOT_QUALIFIED`` and controller execution
  ``NOT_ESTABLISHED``; it is never a physical motion permit.

Objectives (all measured on feasible candidates only)
-----------------------------------------------------
rel_path_len_mm   length of the nozzle-tip path relative to the workpiece (= the
                  build-plate frame, which carries the workpiece): p(u) =
                  Rᵀ(u)·(tip(u) − t(u)), tip = (X, Y, model Z of the profile's
                  nozzle tip), (R, t) = profile FK of (Z1, Z2, Z3). Measured as a
                  polyline with ``REL_SAMPLES`` equal steps of u per segment (the
                  same rule for all candidates; a lower approximation of the arc
                  length). NOT the euclidean length of the 5 commanded axes.
axis_travel_norm  Σ_axes |Δq_axis| / range_axis (dimensionless; X, Y over 420 mm,
                  Z1–Z3 over the 293 mm actuator range); the per-axis mm values are
                  reported separately.
turn_deg          sum of direction changes of the relative path at the waypoints
                  (geometric smoothness proxy – NOT a dynamic guarantee).
waypoints         number of interior nodes (complexity).
slack_capped_mm   min over segments of ``certified_slack_lb_mm`` capped at
                  ``slack_cap_mm`` (maximised; identical certification settings for
                  every candidate, so no reward for different numeric tightness
                  beyond the cap).
act_margin_capped_mm  min Z1–Z3 margin to the actuator limits (JOINT: proven from
                  the ends), capped (maximised).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
from collections import Counter, OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

try:
    from ..machine import motion_5d as m5
except (ImportError, ValueError):  # unittest discovery from core/learning
    _MACHINE = Path(__file__).resolve().parents[1] / 'machine'
    if str(_MACHINE) not in sys.path:
        sys.path.insert(0, str(_MACHINE))
    import motion_5d as m5  # noqa: E402

EVOLVE_VERSION = 'EVOLVE_02A_V1'
QUALIFICATION = m5.QUALIFICATION                 # NOT_QUALIFIED (unchanged)
CONTROLLER_EXECUTION = m5.CONTROLLER_EXECUTION   # NOT_ESTABLISHED (unchanged)
PHYSICAL_MOTION_PERMIT = False

FEASIBLE_MODEL = 'FEASIBLE_MODEL'
REJECTED = 'REJECTED'
REQUIRED_CERTIFICATES = tuple(m5.CERTIFICATES)
REJECT_STATUSES = tuple(s for s in m5.STATUSES if s != m5.NO_DETECTED_VIOLATION)

# run-level results
OK, BLOCKED, INCOMPATIBLE_API, NO_FEASIBLE_SEED = 'OK', 'BLOCKED', 'INCOMPATIBLE_API', \
    'NO_FEASIBLE_SEED'
IMPROVED, PLATEAU = 'IMPROVED', 'PLATEAU'
STOP_PATIENCE, STOP_BUDGET, STOP_SEGMENTS, STOP_WALL, STOP_INTERRUPTED = (
    'PATIENCE_PLATEAU', 'CANDIDATE_BUDGET', 'SEGMENT_BUDGET', 'WALL_CLOCK', 'INTERRUPTED')

TRAVEL = 'TRAVEL'
REL_SAMPLES = 64
REL_METRIC = f'NOZZLE_TIP_IN_PLATE_FRAME_POLYLINE_{REL_SAMPLES}'
AXES = ('X', 'Y', 'Z1', 'Z2', 'Z3')
SEGMENT_CACHE_MAX = 4096
REJECT_CACHE_MAX = 1024
ELITE_CAP_MAX = 16
MAX_WAYPOINTS_MAX = 12

OBJECTIVES = ('rel_path_len_mm', 'axis_travel_norm', 'turn_deg', 'waypoints',
              'slack_capped_mm', 'act_margin_capped_mm')
MINIMISE = {'rel_path_len_mm': True, 'axis_travel_norm': True, 'turn_deg': True,
            'waypoints': True, 'slack_capped_mm': False, 'act_margin_capped_mm': False}

# Known model gaps every candidate inherits (spec §3; TASK-02.7.6B report §6 / §11).
STATIC_COVERAGE_GAPS = (
    {'item': 'beam_end_supports_and_rails', 'state': 'NOT_MODELLED'},
    {'item': 'real_head_carriage', 'state': 'NOT_MODELLED'},
    {'item': 'heater_block_box', 'state': 'NOMINAL (= head box, to be confirmed)'},
    {'item': 'nozzle_workpiece_contact_zone', 'state': 'NOT_MODELLED (planned contact pair)'},
    {'item': 'workpiece_geometry_collision', 'state': 'NOT_CERTIFIED'},
    {'item': 'timed_motion_profile (speed, acceleration, jerk, step loss, sync)',
     'state': 'NOT_ESTABLISHED'},
    {'item': 'tilt 30° / actuator 7…300 mm', 'state': 'PROFILE_DATA (not measured)'},
    {'item': 'numeric assumptions F1 (libm ≤ 1e-15), F2 (EVAL_MARGIN 1e-9 mm)',
     'state': 'ASSUMED'},
)


class EvolveError(ValueError):
    pass


# ---------------------------------------------------------------------------
# hashing / lossless coordinates / atomic files
# ---------------------------------------------------------------------------

def jdump(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                      default=str)


def sha(x):
    return hashlib.sha256((x if isinstance(x, str) else jdump(x)).encode('utf-8')).hexdigest()


def qhex(q):
    """Lossless canonical encoding of a 5D state (float.hex of each coordinate)."""
    return [float(v).hex() for v in q]


def q_from_hex(h):
    return tuple(float.fromhex(v) for v in h)


def module_sha256():
    here = Path(__file__).resolve()
    parts = [here.read_bytes()]
    ops = here.with_name('evolve_operators.py')
    if ops.is_file():
        parts.append(ops.read_bytes())
    return hashlib.sha256(b'\n'.join(parts)).hexdigest()


def atomic_write_json(path, data):
    """temp + fsync + rename + directory fsync, then read back and compare the hash."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True, default=str)
    raw = text.encode('utf-8')
    tmp = path.with_name(path.name + f'.tmp{os.getpid()}')
    with open(tmp, 'wb') as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:
        dfd = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass
    back = path.read_bytes()
    if hashlib.sha256(back).hexdigest() != hashlib.sha256(raw).hexdigest():
        raise EvolveError(f'atomikus írás ellenőrzése sikertelen: {path}')
    return hashlib.sha256(raw).hexdigest()


def read_json(path):
    path = Path(path)
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


# ---------------------------------------------------------------------------
# API gate (spec §1 / gate 1)
# ---------------------------------------------------------------------------

REQUIRED_EVAL_FIELDS = ('status', 'certificates', 'flags', 'flag_bits', 'segment_id', 'rule',
                        'identity', 'method', 'certified_slack_lb_mm', 'observed_min_slack_mm',
                        'critical_u', 'critical_pair', 'actuator_margins_mm',
                        'axis_margins_mm', 'unchecked_components', 'qualification',
                        'controller_execution')


def api_check(engine):
    """Read-only compatibility check of the TASK-02.7.6B API and identity.

    Returns {'status': OK | BLOCKED | INCOMPATIBLE_API, 'checks': {...}}. Nothing is
    changed when it fails (spec gate 1)."""
    checks = {}
    checks['segment_factory'] = callable(getattr(engine, 'segment', None))
    checks['evaluate'] = callable(getattr(engine, 'evaluate', None))
    checks['public_evaluate_motion_5d'] = callable(getattr(m5, 'evaluate_motion_5d', None))
    checks['engine_for'] = callable(getattr(m5, 'engine_for', None))
    seg_fields = set(getattr(m5.Motion5DSegment, '__dataclass_fields__', {}))
    checks['segment_fields'] = {'q0', 'q1', 'rule', 'profile', 'machine_fingerprint',
                                'config_sha256', 'geometry_model', 'clearance_mm',
                                'extrusion_mm'} <= seg_fields
    ev_fields = set(getattr(m5.MotionEvaluation, '__dataclass_fields__', {}))
    checks['evaluation_fields'] = set(REQUIRED_EVAL_FIELDS) <= ev_fields
    checks['certificates'] = tuple(m5.CERTIFICATES) == ('GEOMETRY_OK', 'ACTUATOR_OK',
                                                        'MECHANICS_OK', 'INTERPOLATION_CHECKED')
    checks['rules'] = tuple(m5.RULES) == ('JOINT_LINEAR_5D', 'POSE_LINEAR_5D')
    checks['labels'] = (m5.QUALIFICATION == 'NOT_QUALIFIED' and
                        m5.CONTROLLER_EXECUTION == 'NOT_ESTABLISHED')
    api_ok = all(checks.values())
    ident = getattr(engine, 'identity', {}) or {}
    prof = {
        'profile_name': getattr(getattr(engine, 'profile', None), 'name', None) ==
        m5.EXPECTED_PROFILE,
        'machine_fingerprint': ident.get('machine_fingerprint') == m5.EXPECTED_FINGERPRINT,
        'config_sha256': ident.get('config_sha256') == m5.EXPECTED_CONFIG_SHA256,
        'geometry_baseline_passed': bool(getattr(engine, 'baseline', {}).get('passed')),
        'engine_not_blocked': not getattr(engine, 'blocked', True),
    }
    status = OK if api_ok and all(prof.values()) else (INCOMPATIBLE_API if not api_ok
                                                       else BLOCKED)
    return {'status': status, 'api_checks': checks, 'profile_checks': prof}


def model_coverage(engine):
    """Model coverage every candidate inherits (missing geometry + known gaps)."""
    return {
        'missing_geometry': sorted(c['component'] for c in engine.unchecked),
        'excluded_pairs': [{'pair': e['pair'], 'reason': e['reason']} for e in engine.excluded],
        'known_gaps': [dict(g) for g in STATIC_COVERAGE_GAPS],
        'checked_pair_groups': sorted(engine.groups),
        'qualification': QUALIFICATION, 'controller_execution': CONTROLLER_EXECUTION,
        'physical_motion_permit': PHYSICAL_MOTION_PERMIT,
    }


def coverage_ref(coverage):
    """Compact inherited coverage (the full record is stored once per run)."""
    return {'sha256': sha(coverage), 'missing_geometry': list(coverage['missing_geometry']),
            'known_gaps': len(coverage['known_gaps']),
            'qualification': coverage['qualification'],
            'controller_execution': coverage['controller_execution'],
            'physical_motion_permit': coverage['physical_motion_permit']}


# ---------------------------------------------------------------------------
# identity
# ---------------------------------------------------------------------------

def run_identity(engine, objective_cfg, rule, clearance_mm):
    """Full machine / geometry / evaluator / limit / numeric / objective identity."""
    ident = engine.identity
    payload = {
        'evolve_version': EVOLVE_VERSION,
        'machine_profile': engine.profile.name,
        'machine_fingerprint': ident['machine_fingerprint'],
        'config_sha256': ident['config_sha256'],
        'registry_fingerprint': ident['registry_fingerprint'],
        'method': engine.method['method'],
        'engine_sha256': engine.engine_sha256,
        'evaluator_settings': engine.settings.to_json(),
        'limits': {'actuator_mm': [engine.lower, engine.upper], 'workspace_x': list(engine.ws_x),
                   'workspace_y': list(engine.ws_y),
                   'max_tilt_deg': float(engine.bed.max_tilt)},
        'numeric': {'clearance_tolerance_mm': engine.tol, 'touch_mm': engine.touch,
                    'eval_margin_mm': 1e-9, 'F1': 'libm ≤ 1e-15 (assumed)',
                    'F2': 'EVAL_MARGIN 1e-9 mm (assumed)'},
        'rule': rule, 'clearance_mm': float(clearance_mm),
        'rel_metric': REL_METRIC,
        # the baseline normalisation is part of the run_config hash, not of the identity
        'objective_sha256': sha({k: v for k, v in objective_cfg.items()
                                 if k != 'normalisation'}),
    }
    return {'payload': payload, 'identity_sha256': sha(payload)}


# ---------------------------------------------------------------------------
# path model
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PathContext:
    kind: str = TRAVEL
    extrusion_mm: float = 0.0
    rule: str = m5.JOINT_LINEAR_5D
    clearance_mm: float = 0.0          # 0 → the registry clearance (5 mm) applies

    def to_json(self):
        return asdict(self)


@dataclass(frozen=True)
class PathCandidate:
    start_q: tuple
    goal_q: tuple
    waypoints: tuple = ()
    context: PathContext = PathContext()
    identity_sha256: str = ''
    origin: str = ''                   # operator / seed label (not part of the id)

    def __post_init__(self):
        object.__setattr__(self, 'start_q', tuple(float(v) for v in self.start_q))
        object.__setattr__(self, 'goal_q', tuple(float(v) for v in self.goal_q))
        object.__setattr__(self, 'waypoints',
                           tuple(tuple(float(v) for v in w) for w in self.waypoints))

    @property
    def rule(self):
        return self.context.rule

    @property
    def nodes(self):
        return (self.start_q,) + self.waypoints + (self.goal_q,)

    def segments(self):
        n = self.nodes
        return list(zip(n, n[1:]))

    @property
    def candidate_id(self):
        payload = {'start': qhex(self.start_q), 'goal': qhex(self.goal_q),
                   'wp': [qhex(w) for w in self.waypoints], 'ctx': self.context.to_json(),
                   'identity': self.identity_sha256}
        return 'pc-' + sha(payload)[:24]

    def to_json(self):
        return {'candidate_id': self.candidate_id, 'start_q': list(self.start_q),
                'goal_q': list(self.goal_q), 'waypoints': [list(w) for w in self.waypoints],
                'start_q_hex': qhex(self.start_q), 'goal_q_hex': qhex(self.goal_q),
                'waypoints_hex': [qhex(w) for w in self.waypoints],
                'context': self.context.to_json(), 'identity_sha256': self.identity_sha256,
                'origin': self.origin}

    @classmethod
    def from_json(cls, d):
        return cls(start_q=q_from_hex(d['start_q_hex']), goal_q=q_from_hex(d['goal_q_hex']),
                   waypoints=tuple(q_from_hex(w) for w in d['waypoints_hex']),
                   context=PathContext(**d['context']), identity_sha256=d['identity_sha256'],
                   origin=d.get('origin', ''))


@dataclass(frozen=True)
class PathProblem:
    name: str
    start_q: tuple
    goal_q: tuple
    context: PathContext = PathContext()
    max_waypoints: int = MAX_WAYPOINTS_MAX
    seeds: tuple = ()                  # tuples of interior waypoints supplied by the user
    description: str = ''

    def __post_init__(self):
        object.__setattr__(self, 'start_q', tuple(float(v) for v in self.start_q))
        object.__setattr__(self, 'goal_q', tuple(float(v) for v in self.goal_q))
        object.__setattr__(self, 'seeds', tuple(tuple(tuple(float(v) for v in w) for w in s)
                                                for s in self.seeds))

    def to_json(self):
        return {'name': self.name, 'start_q': list(self.start_q), 'goal_q': list(self.goal_q),
                'start_q_hex': qhex(self.start_q), 'goal_q_hex': qhex(self.goal_q),
                'context': self.context.to_json(), 'max_waypoints': self.max_waypoints,
                'seeds': [[list(w) for w in s] for s in self.seeds],
                'description': self.description}

    @classmethod
    def from_json(cls, d):
        return cls(name=d['name'], start_q=q_from_hex(d['start_q_hex']),
                   goal_q=q_from_hex(d['goal_q_hex']), context=PathContext(**d['context']),
                   max_waypoints=d['max_waypoints'],
                   seeds=tuple(tuple(tuple(w) for w in s) for s in d['seeds']),
                   description=d.get('description', ''))

    def candidate(self, waypoints, identity_sha256, origin=''):
        return PathCandidate(self.start_q, self.goal_q, tuple(waypoints), self.context,
                             identity_sha256, origin)


def structure_errors(cand, problem, identity_sha256):
    """Hard structural checks: fixed ends (bitwise), rule, E = 0, TRAVEL, waypoint cap,
    identity, finite 5D nodes, continuity of the node chain."""
    errs = []
    if qhex(cand.start_q) != qhex(problem.start_q) or qhex(cand.goal_q) != qhex(problem.goal_q):
        errs.append('ENDPOINT_CHANGED')
    if cand.context != problem.context:
        errs.append('CONTEXT_CHANGED')
    if cand.context.kind != TRAVEL or cand.context.extrusion_mm != 0.0:
        errs.append('NOT_E0_TRAVEL')
    if cand.context.rule not in m5.RULES:
        errs.append('UNKNOWN_RULE')
    if len(cand.waypoints) > problem.max_waypoints:
        errs.append('TOO_MANY_WAYPOINTS')
    if cand.identity_sha256 != identity_sha256:
        errs.append('IDENTITY_MISMATCH')
    for w in cand.nodes:
        if len(w) != 5 or not all(math.isfinite(v) for v in w):
            errs.append('NONFINITE_OR_NOT_5D')
            break
    segs = cand.segments()
    if not segs or segs[0][0] != cand.start_q or segs[-1][1] != cand.goal_q or any(
            a[1] != b[0] for a, b in zip(segs, segs[1:])):
        errs.append('DISCONTINUOUS')
    return errs


# ---------------------------------------------------------------------------
# relative nozzle path (kinematics only; no new collision engine)
# ---------------------------------------------------------------------------

def nozzle_tip_model_z(engine):
    tip_w = np.array([[0.0, 0.0, float(engine.profile.nozzle_tip_world_z_mm)]])
    return float(engine.profile.world_to_model(tip_w)[0, 2])


def relative_nozzle_points(engine, seg, n=REL_SAMPLES):
    """Nozzle tip in the build-plate (workpiece) frame at u = k/n, k = 0…n."""
    tz = nozzle_tip_model_z(engine)
    pts = []
    for k in range(n + 1):
        q = seg.state_at(k / n, engine)
        st = engine.bed.forward_kinematics(np.asarray(q[2:], dtype=float))
        tip = np.array([q[0], q[1], tz])
        pts.append(st.basis.T @ (tip - st.reference_point_world))
    return np.array(pts)


def segment_metrics(engine, seg, n=REL_SAMPLES):
    """Relative path length (polyline) + end tangents; None when the FK fails."""
    try:
        pts = relative_nozzle_points(engine, seg, n)
    except ValueError:
        return None
    d = np.diff(pts, axis=0)
    lens = np.linalg.norm(d, axis=1)
    nz = np.nonzero(lens > 1e-9)[0]
    t0 = (d[nz[0]] / lens[nz[0]]).tolist() if len(nz) else None
    t1 = (d[nz[-1]] / lens[nz[-1]]).tolist() if len(nz) else None
    return {'rel_len_mm': float(lens.sum()), 't0': t0, 't1': t1,
            'p0': pts[0].tolist(), 'p1': pts[-1].tolist()}


# ---------------------------------------------------------------------------
# segment evaluation (unchanged TASK-02.7.6B result + metric) and caches
# ---------------------------------------------------------------------------

def evaluate_segment(engine, q0, q1, ctx, with_metric=True):
    """Compact record of the unchanged ``engine.evaluate`` result for one segment."""
    seg = engine.segment(q0, q1, ctx.rule, ctx.clearance_mm, extrusion_mm=ctx.extrusion_mm)
    ev = engine.evaluate(seg)
    act = ev.actuator_margins_mm or {}
    act_min = None
    if act:
        act_min = min(min(v['to_min'], v['to_max']) for v in act.values())
    rec = {'segment_id': ev.segment_id, 'status': ev.status,
           'certificates': dict(ev.certificates), 'flag_bits': ev.flag_bits,
           'flags': list(ev.flags), 'certified_slack_lb_mm': ev.certified_slack_lb_mm,
           'observed_min_slack_mm': ev.observed_min_slack_mm, 'critical_u': ev.critical_u,
           'critical_pair': ev.critical_pair, 'actuator_margin_min_mm': act_min,
           'axis_margins_mm': ev.axis_margins_mm, 'samples': ev.samples,
           'unchecked_components': list(ev.unchecked_components),
           'qualification': ev.qualification, 'controller_execution': ev.controller_execution,
           'certificate': ev.certificate(), 'reason': ev.reason, 'runtime_s': ev.runtime_s}
    rec['metric'] = segment_metrics(engine, seg) if (with_metric and segment_feasible(rec)) \
        else None
    return rec


def segment_feasible(rec):
    return (rec.get('status') == m5.NO_DETECTED_VIOLATION and
            all(rec.get('certificates', {}).get(c) is True for c in REQUIRED_CERTIFICATES))


def segment_key(q0, q1, ctx, identity_sha256):
    """Full cache key: exact segment content, direction, rule, clearance, E, identity
    (machine, geometry, engine, settings, numeric conditions, objective)."""
    return sha({'q0': qhex(q0), 'q1': qhex(q1), 'ctx': ctx.to_json(),
                'identity': identity_sha256, 'metric': REL_METRIC})


class SegmentCache:
    """In-memory LRU of compact segment records (≤ 4096); bound to one identity."""

    def __init__(self, identity_sha256, maxsize=SEGMENT_CACHE_MAX):
        if not 0 < maxsize <= SEGMENT_CACHE_MAX:
            raise EvolveError('szegmens-cache mérete 1…4096')
        self.identity_sha256 = identity_sha256
        self.maxsize = maxsize
        self._d = OrderedDict()
        self.hits = self.misses = self.evictions = 0

    def key(self, q0, q1, ctx):
        return segment_key(q0, q1, ctx, self.identity_sha256)

    def get(self, key):
        rec = self._d.get(key)
        if rec is None:
            self.misses += 1
            return None
        self._d.move_to_end(key)
        self.hits += 1
        return rec

    def peek(self, key):
        return self._d.get(key)

    def put(self, key, rec):
        self._d[key] = rec
        self._d.move_to_end(key)
        while len(self._d) > self.maxsize:
            self._d.popitem(last=False)
            self.evictions += 1

    def rebind(self, identity_sha256):
        if identity_sha256 != self.identity_sha256:
            self._d.clear()
            self.identity_sha256 = identity_sha256

    def __len__(self):
        return len(self._d)


class RejectCache:
    """≤ 1024 recently rejected candidate ids with expiry (in generations).

    Not a learning database: ids + reason only, cleared on an identity change."""

    def __init__(self, identity_sha256, maxsize=REJECT_CACHE_MAX, ttl_generations=8):
        if not 0 < maxsize <= REJECT_CACHE_MAX:
            raise EvolveError('elutasítás-cache mérete 1…1024')
        self.identity_sha256 = identity_sha256
        self.maxsize, self.ttl = maxsize, ttl_generations
        self._d = OrderedDict()
        self.hits = 0

    def add(self, cid, reason, generation):
        self._d[cid] = (reason, generation + self.ttl)
        self._d.move_to_end(cid)
        while len(self._d) > self.maxsize:
            self._d.popitem(last=False)

    def get(self, cid, generation):
        item = self._d.get(cid)
        if item is None:
            return None
        if item[1] < generation:
            del self._d[cid]
            return None
        self.hits += 1
        return item[0]

    def expire(self, generation):
        for k in [k for k, (_, exp) in self._d.items() if exp < generation]:
            del self._d[k]

    def rebind(self, identity_sha256):
        if identity_sha256 != self.identity_sha256:
            self._d.clear()
            self.identity_sha256 = identity_sha256

    def to_json(self):
        return {'identity_sha256': self.identity_sha256, 'ttl': self.ttl,
                'entries': [[k, r, e] for k, (r, e) in self._d.items()]}

    def load(self, d):
        if d.get('identity_sha256') != self.identity_sha256:
            return
        self._d = OrderedDict((k, (r, e)) for k, r, e in d['entries'])

    def __len__(self):
        return len(self._d)


# ---------------------------------------------------------------------------
# candidate evaluation
# ---------------------------------------------------------------------------

def _angle_deg(a, b):
    if a is None or b is None:
        return 0.0
    c = float(np.clip(np.dot(a, b), -1.0, 1.0))
    return math.degrees(math.acos(c))


def objectives(cand, seg_recs, ocfg):
    """Objective values of a feasible candidate (see module docstring)."""
    nodes = np.array(cand.nodes)
    d = np.abs(np.diff(nodes, axis=0)).sum(axis=0)
    ranges = ocfg['axis_ranges_mm']
    axis_mm = {a: float(d[i]) for i, a in enumerate(AXES)}
    axis_norm = float(sum(d[i] / ranges[a] for i, a in enumerate(AXES)))
    rel = float(sum(r['metric']['rel_len_mm'] for r in seg_recs))
    turn = 0.0
    for r0, r1 in zip(seg_recs, seg_recs[1:]):
        turn += _angle_deg(r0['metric']['t1'], r1['metric']['t0'])
    jturn = 0.0
    dirs = []
    for a, b in cand.segments():
        v = np.array(b) - np.array(a)
        v = v / np.array([ranges[x] for x in AXES])
        n = np.linalg.norm(v)
        dirs.append(v / n if n > 1e-12 else None)
    for a, b in zip(dirs, dirs[1:]):
        jturn += _angle_deg(a, b)
    lbs = [r['certified_slack_lb_mm'] for r in seg_recs]
    slack = min(lbs) if lbs and all(v is not None for v in lbs) else None
    acts = [r['actuator_margin_min_mm'] for r in seg_recs]
    act = min(acts) if acts and all(v is not None for v in acts) else None
    obj = {
        'rel_path_len_mm': rel,
        'axis_travel_norm': axis_norm,
        'turn_deg': turn,
        'waypoints': len(cand.waypoints),
        'slack_capped_mm': None if slack is None else min(slack, ocfg['slack_cap_mm']),
        'act_margin_capped_mm': None if act is None else min(act, ocfg['act_cap_mm']),
    }
    info = {'axis_travel_mm': axis_mm, 'axis_travel_total_mm': float(d.sum()),
            'certified_slack_lb_mm': slack, 'actuator_margin_min_mm': act,
            'joint_turn_deg': jturn, 'rel_metric': REL_METRIC,
            'segments': len(seg_recs)}
    return obj, info


def evaluate_candidate(cand, problem, identity_sha256, seg_recs, ocfg, coverage):
    """CandidateEvaluation as a dict. seg_recs: compact records in segment order."""
    out = {'candidate_id': cand.candidate_id, 'status': REJECTED, 'reason': None,
           'objectives': None, 'info': None, 'segments': [],
           'model_coverage': coverage_ref(coverage), 'qualification': QUALIFICATION,
           'controller_execution': CONTROLLER_EXECUTION,
           'physical_motion_permit': PHYSICAL_MOTION_PERMIT}
    errs = structure_errors(cand, problem, identity_sha256)
    if errs:
        out['reason'] = 'STRUCTURE:' + ','.join(errs)
        return out
    if seg_recs is None or len(seg_recs) != len(cand.segments()):
        out['reason'] = 'STRUCTURE:SEGMENT_RECORDS'
        return out
    for k, rec in enumerate(seg_recs):
        out['segments'].append({'index': k, 'segment_id': rec['segment_id'],
                                'status': rec['status'],
                                'certificates': rec['certificates'],
                                'certified_slack_lb_mm': rec['certified_slack_lb_mm'],
                                'flag_bits': rec['flag_bits']})
    for rec in seg_recs:
        if rec['status'] != m5.NO_DETECTED_VIOLATION:
            out['reason'] = rec['status']
            return out
        if not segment_feasible(rec):
            out['reason'] = 'CERTIFICATE_MISSING'
            return out
        if rec.get('qualification') != QUALIFICATION or \
                rec.get('controller_execution') != CONTROLLER_EXECUTION:
            out['reason'] = 'LABEL_CHANGED'
            return out
        if rec.get('metric') is None:
            out['reason'] = 'METRIC_UNAVAILABLE'
            return out
    obj, info = objectives(cand, seg_recs, ocfg)
    if obj['slack_capped_mm'] is None or obj['act_margin_capped_mm'] is None:
        out['reason'] = 'OBJECTIVE_UNDEFINED'
        return out
    out.update(status=FEASIBLE_MODEL, reason=None, objectives=obj, info=info)
    return out


# ---------------------------------------------------------------------------
# objective configuration, scalar fitness, Pareto elite
# ---------------------------------------------------------------------------

def default_objective_config():
    return {
        'objectives': list(OBJECTIVES),
        'minimise': dict(MINIMISE),
        'epsilon': {'rel_path_len_mm': 0.05, 'axis_travel_norm': 1e-3, 'turn_deg': 0.5,
                    'waypoints': 0.5, 'slack_capped_mm': 1e-3, 'act_margin_capped_mm': 1e-3},
        'weights': {'rel_path_len_mm': 1.0, 'axis_travel_norm': 0.5, 'turn_deg': 0.1,
                    'waypoints': 0.05, 'slack_capped_mm': 0.1, 'act_margin_capped_mm': 0.05},
        'slack_cap_mm': 1.0, 'act_cap_mm': 5.0,
        'axis_ranges_mm': {'X': 420.0, 'Y': 420.0, 'Z1': 293.0, 'Z2': 293.0, 'Z3': 293.0},
        'best_epsilon': 1e-6,
        'max_scalar_degradation': 0.25,
        'normalisation': None,            # filled from the baseline before the run starts
    }


def scalar_fitness(obj, ocfg):
    """F (lower is better) – fixed for the whole run by the run_config.

    F = w_len·L/L0 + w_axis·T/T0 + w_turn·turn/180 + w_wp·n/max_wp
        − w_slack·slack_capped/slack_cap − w_act·act_capped/act_cap
    (L0, T0 = values of the validated baseline seed)."""
    w = ocfg['weights']
    nrm = ocfg['normalisation']
    return (w['rel_path_len_mm'] * obj['rel_path_len_mm'] / nrm['rel_path_len_mm'] +
            w['axis_travel_norm'] * obj['axis_travel_norm'] / nrm['axis_travel_norm'] +
            w['turn_deg'] * obj['turn_deg'] / 180.0 +
            w['waypoints'] * obj['waypoints'] / nrm['max_waypoints'] -
            w['slack_capped_mm'] * obj['slack_capped_mm'] / ocfg['slack_cap_mm'] -
            w['act_margin_capped_mm'] * obj['act_margin_capped_mm'] / ocfg['act_cap_mm'])


def _minform(obj):
    return [obj[k] if MINIMISE[k] else -obj[k] for k in OBJECTIVES]


def eps_dominates(a, b, ocfg):
    """a ε-dominates b: a is no worse than b + ε in every objective (minimisation form)."""
    eps = [ocfg['epsilon'][k] for k in OBJECTIVES]
    return all(x <= y + e for x, y, e in zip(_minform(a), _minform(b), eps))


def strictly_dominates(a, b, ocfg):
    """a dominates b by more than ε in at least one objective and is no worse elsewhere."""
    eps = [ocfg['epsilon'][k] for k in OBJECTIVES]
    xa, xb = _minform(a), _minform(b)
    return all(x <= y for x, y in zip(xa, xb)) and any(x < y - e for x, y, e in
                                                         zip(xa, xb, eps))


class EliteArchive:
    """≤ elite_cap feasible candidates + one never-worsening best-so-far record.

    Admission of a FEASIBLE_MODEL candidate c (documented formula):
      1. c.id not in the archive (else DUPLICATE);
      2. no member e ε-dominates c, i.e. ∄e: ∀k  e_k ≤ c_k + ε_k  (minimisation form;
         else DOMINATED – this also rejects neutral / worse values);
      3. F(c) ≤ F(best) + max_scalar_degradation (else DEGRADED);
    then every member strictly dominated by c is removed and, while |archive| > cap,
    the member with the largest F (never the best) is removed, ties by larger id.
    best-so-far changes only when F(c) < F(best) − best_epsilon (never worsens)."""

    def __init__(self, ocfg, cap=ELITE_CAP_MAX):
        if not 0 < cap <= ELITE_CAP_MAX:
            raise EvolveError('elite_cap 1…16')
        self.ocfg, self.cap = ocfg, cap
        self.members = {}              # id -> {'candidate', 'evaluation', 'F'}
        self.best = None

    def sorted_members(self):
        return sorted(self.members.values(), key=lambda m: (m['F'], m['candidate'].candidate_id))

    def consider(self, cand, evaluation):
        if evaluation.get('status') != FEASIBLE_MODEL:
            return False, 'NOT_FEASIBLE'
        cid = cand.candidate_id
        if cid in self.members or (self.best and self.best['candidate'].candidate_id == cid):
            return False, 'DUPLICATE'
        obj = evaluation['objectives']
        F = scalar_fitness(obj, self.ocfg)
        for m in self.members.values():
            if eps_dominates(m['evaluation']['objectives'], obj, self.ocfg):
                return False, 'DOMINATED'
        if self.best is not None and F > self.best['F'] + self.ocfg['max_scalar_degradation']:
            return False, 'DEGRADED'
        entry = {'candidate': cand, 'evaluation': evaluation, 'F': F}
        for k in [k for k, m in self.members.items()
                  if strictly_dominates(obj, m['evaluation']['objectives'], self.ocfg)]:
            del self.members[k]
        self.members[cid] = entry
        improved = False
        if self.best is None or F < self.best['F'] - self.ocfg['best_epsilon']:
            self.best = entry
            improved = True
        best_id = self.best['candidate'].candidate_id
        while len(self.members) > self.cap:
            victim = max((m for k, m in self.members.items() if k != best_id),
                         key=lambda m: (m['F'], m['candidate'].candidate_id))
            del self.members[victim['candidate'].candidate_id]
        return True, 'IMPROVED_BEST' if improved else 'ADMITTED'

    def to_json(self):
        return {'cap': self.cap,
                'members': [{'candidate': m['candidate'].to_json(), 'evaluation':
                             m['evaluation'], 'F': m['F']} for m in self.sorted_members()],
                'best': None if self.best is None else
                {'candidate': self.best['candidate'].to_json(),
                 'evaluation': self.best['evaluation'], 'F': self.best['F']}}

    def load(self, d):
        self.members = {}
        for m in d['members']:
            c = PathCandidate.from_json(m['candidate'])
            self.members[c.candidate_id] = {'candidate': c, 'evaluation': m['evaluation'],
                                            'F': m['F']}
        b = d.get('best')
        self.best = None if b is None else {'candidate': PathCandidate.from_json(b['candidate']),
                                            'evaluation': b['evaluation'], 'F': b['F']}


# ---------------------------------------------------------------------------
# evaluators (serial / process pool), deterministic order
# ---------------------------------------------------------------------------

_W = {}


def _worker_init(profile_name):
    import signal
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    _W['engine'] = m5.engine_for(profile_name)      # one engine per process, reused


def _worker_eval(job):
    q0, q1, ctx_json = job
    return evaluate_segment(_W['engine'], tuple(q0), tuple(q1), PathContext(**ctx_json))


class SerialEvaluator:
    def __init__(self, engine):
        self.engine = engine
        self.processes = 1

    def map(self, jobs):
        return [evaluate_segment(self.engine, q0, q1, ctx) for q0, q1, ctx in jobs]

    def close(self):
        pass


class PoolEvaluator:
    """Spawned worker processes; results are returned in job order (stable)."""

    def __init__(self, engine, processes):
        from multiprocessing import get_context
        self.engine, self.processes = engine, processes
        self.pool = get_context('spawn').Pool(processes, initializer=_worker_init,
                                              initargs=(engine.profile.name,))

    def map(self, jobs):
        return self.pool.map(_worker_eval, [(list(q0), list(q1), ctx.to_json())
                                            for q0, q1, ctx in jobs], chunksize=1)

    def close(self):
        self.pool.terminate()
        self.pool.join()


# ---------------------------------------------------------------------------
# steady-state optimizer
# ---------------------------------------------------------------------------

@dataclass
class Counters:
    candidate_evaluations: int = 0
    segment_evaluations: int = 0
    cache_hits: int = 0
    reject_cache_hits: int = 0
    improvements: int = 0
    admitted: int = 0
    plateau_generations: int = 0
    generations: int = 0
    rejected_by_status: dict = field(default_factory=dict)
    rejected_by_reason: dict = field(default_factory=dict)
    operators: dict = field(default_factory=dict)
    operators_admitted: dict = field(default_factory=dict)

    def to_json(self):
        return asdict(self)


class Optimizer:
    """Steady-state search with a bounded elite; see EliteArchive for admission.

    One generation: ``batch`` children are proposed from the archive state at the start
    of the generation (per-child RNG = f(seed, generation, index)); the uncached
    segments of all children are evaluated (serially or in a pool – identical
    results); children are then processed in index order; failed mutation children
    get one smaller-step repair child (second wave, same rule). Every changed segment
    is validated; a rejected child never becomes a parent."""

    def __init__(self, engine, problem, run_cfg, evaluator=None, operators=None):
        try:
            from . import evolve_operators as ops
        except ImportError:
            import evolve_operators as ops
        self.ops = operators or ops
        self.engine, self.problem, self.cfg = engine, problem, run_cfg
        self.ocfg = run_cfg['objective']
        self.ident = run_identity(engine, self.ocfg, problem.context.rule,
                                  problem.context.clearance_mm)
        self.identity_sha256 = self.ident['identity_sha256']
        self.coverage = model_coverage(engine)
        self.evaluator = evaluator or SerialEvaluator(engine)
        self.cache = SegmentCache(self.identity_sha256, run_cfg['segment_cache_max'])
        self.rejects = RejectCache(self.identity_sha256, run_cfg['reject_cache_max'],
                                   run_cfg['reject_cache_ttl_generations'])
        self.archive = EliteArchive(self.ocfg, run_cfg['elite_cap'])
        self.counters = Counters()
        self.history = []
        self.generation = 0
        self.stop_reason = None

    # -- evaluation of many candidates (deterministic) ----------------------------
    def evaluate_many(self, cands, limit_segments=None):
        """[(candidate, evaluation)] in input order; None if the segment budget would be
        exceeded (nothing is evaluated then). Records needed by this call are pinned
        locally, so an LRU eviction cannot drop one between evaluation and use."""
        local, jobs, lookups = {}, [], 0
        for c in cands:
            for q0, q1 in c.segments():
                lookups += 1
                k = self.cache.key(q0, q1, c.context)
                if k in local:
                    continue
                rec = self.cache.peek(k)
                if rec is not None:
                    self.cache.get(k)                    # LRU touch
                    local[k] = rec
                else:
                    local[k] = None
                    jobs.append((k, (q0, q1, c.context)))
        if limit_segments is not None and \
                self.counters.segment_evaluations + len(jobs) > limit_segments:
            return None
        if jobs:
            recs = self.evaluator.map([j for _, j in jobs])
            for (k, _), rec in zip(jobs, recs):
                local[k] = rec
                self.cache.put(k, rec)
            self.counters.segment_evaluations += len(jobs)
        self.counters.cache_hits += lookups - len(jobs)
        out = []
        for c in cands:
            recs = [local[self.cache.key(q0, q1, c.context)] for q0, q1 in c.segments()]
            out.append((c, evaluate_candidate(c, self.problem, self.identity_sha256, recs,
                                              self.ocfg, self.coverage)))
        return out

    # -- seeds / baseline ------------------------------------------------------------
    def baseline(self):
        """Validate the supplied seeds (+ the direct move, never assumed feasible)."""
        P = self.problem
        seeds = [P.candidate(w, self.identity_sha256, f'seed:{i}') for i, w in
                 enumerate(P.seeds)]
        direct = P.candidate((), self.identity_sha256, 'direct')
        tried = seeds + ([direct] if self.cfg['try_direct_seed'] else [])
        evals = self.evaluate_many(tried)
        recs = []
        for c, ev in evals:
            recs.append({'candidate': c.to_json(), 'evaluation': ev})
        feas = [(c, ev) for c, ev in evals if ev['status'] == FEASIBLE_MODEL]
        return recs, feas

    def start(self, feasible_seeds):
        """Fix the normalisation from the best seed, then admit the seeds."""
        if not feasible_seeds:
            raise EvolveError(NO_FEASIBLE_SEED)
        ocfg = self.ocfg
        if ocfg.get('normalisation') is None:
            raise EvolveError('a normalizáció a run_config része (baseline után rögzítendő)')
        for c, ev in sorted(feasible_seeds, key=lambda x: (scalar_fitness(
                x[1]['objectives'], ocfg), x[0].candidate_id)):
            self.archive.consider(c, ev)
        self.history.append(self._hist_row(0, 0))

    # -- main loop -------------------------------------------------------------------
    def _hist_row(self, gen, improved):
        b = self.archive.best
        return {'generation': gen, 'candidate_evaluations': self.counters.candidate_evaluations,
                'segment_evaluations': self.counters.segment_evaluations,
                'best_F': b['F'], 'best_id': b['candidate'].candidate_id,
                'best_objectives': b['evaluation']['objectives'],
                'elite_count': len(self.archive.members), 'improved_best': improved}

    def stop_check(self, wall_used, stop_flag):
        cfg = self.cfg
        if stop_flag:
            return STOP_INTERRUPTED
        if self.counters.candidate_evaluations >= cfg['candidate_budget']:
            return STOP_BUDGET
        if self.counters.segment_evaluations >= cfg['segment_eval_budget']:
            return STOP_SEGMENTS
        if wall_used >= cfg['max_wall_seconds']:
            return STOP_WALL
        if self.counters.plateau_generations >= cfg['patience']:
            return STOP_PATIENCE
        return None

    def _bump(self, d, key):
        d[key] = d.get(key, 0) + 1

    def _process(self, child, op, ev, gen):
        C = self.counters
        C.candidate_evaluations += 1
        self._bump(C.operators, op)
        if ev['status'] != FEASIBLE_MODEL:
            reason = ev['reason'] or 'UNKNOWN'
            status = reason if reason in m5.STATUSES else (
                'STRUCTURE' if reason.startswith('STRUCTURE') else reason)
            self._bump(C.rejected_by_status, status)
            self._bump(C.rejected_by_reason, reason)
            self.rejects.add(child.candidate_id, reason, gen)
            return False, False
        ok, why = self.archive.consider(child, ev)
        if not ok:
            self._bump(C.rejected_by_status, 'FEASIBLE_NOT_ADMITTED')
            self._bump(C.rejected_by_reason, why)
            self.rejects.add(child.candidate_id, why, gen)
            return False, False
        C.admitted += 1
        self._bump(C.operators_admitted, op)
        if why == 'IMPROVED_BEST':
            C.improvements += 1
            return True, True
        return True, False

    def step(self):
        """One generation. Returns False when the segment budget stops it (nothing done)."""
        cfg = self.cfg
        gen = self.generation + 1
        remaining = cfg['candidate_budget'] - self.counters.candidate_evaluations
        n = min(cfg['batch'], remaining)
        parents = [m['candidate'] for m in self.archive.sorted_members()]
        best = self.archive.best['candidate']
        proposals = []
        for idx in range(n):
            rng = self.ops.child_rng(cfg['seed'], gen, idx)
            op, wps, pids, meta = self.ops.propose(rng, parents, best, self.problem, cfg)
            child = self.problem.candidate(wps, self.identity_sha256, f'{op}@g{gen}i{idx}')
            proposals.append((idx, op, child, meta))
        self.rejects.expire(gen)
        # cheap pre-filter: duplicates / recently rejected (no segment evaluation)
        todo, pre = [], {}
        for idx, op, child, meta in proposals:
            cid = child.candidate_id
            cached = self.rejects.get(cid, gen)
            if cid in self.archive.members or (
                    self.archive.best and self.archive.best['candidate'].candidate_id == cid):
                pre[idx] = 'DUPLICATE'
            elif cached is not None:
                pre[idx] = cached
            else:
                todo.append(child)
        evals = self.evaluate_many(todo, cfg['segment_eval_budget'])
        if evals is None:
            return False
        evmap = {c.candidate_id: ev for c, ev in evals}
        improved_any = False
        repairs = []
        for idx, op, child, meta in proposals:
            if idx in pre:
                C = self.counters
                C.candidate_evaluations += 1
                self._bump(C.operators, op)
                C.reject_cache_hits += 1
                self._bump(C.rejected_by_status, 'DUPLICATE_OR_CACHED')
                self._bump(C.rejected_by_reason, 'CACHED:' + pre[idx]
                           if pre[idx] != 'DUPLICATE' else 'DUPLICATE')
                continue
            ev = evmap[child.candidate_id]
            ok, imp = self._process(child, op, ev, gen)
            improved_any |= imp
            if (not ok and ev['status'] != FEASIBLE_MODEL and meta.get('repairable') and
                    cfg['repair_attempts'] > 0):
                repairs.append((idx, op, meta))
        # second wave: smaller-step repairs of failed mutation children
        rem = cfg['candidate_budget'] - self.counters.candidate_evaluations
        rep = []
        for idx, op, meta in repairs[:max(0, rem)]:
            rng = self.ops.child_rng(cfg['seed'], gen, 1000 + idx)
            wps = self.ops.repair(rng, meta, self.problem, cfg)
            if wps is None:
                continue
            child = self.problem.candidate(wps, self.identity_sha256, f'repair@g{gen}i{idx}')
            rep.append(child)
        if rep:
            fresh = [c for c in rep if c.candidate_id not in self.archive.members and
                     self.rejects.get(c.candidate_id, gen) is None]
            ev2 = self.evaluate_many(fresh, cfg['segment_eval_budget'])
            if ev2 is None:
                ev2 = []
            evmap2 = {c.candidate_id: ev for c, ev in ev2}
            for c in rep:
                if c.candidate_id in evmap2:
                    ok, imp = self._process(c, 'repair', evmap2[c.candidate_id], gen)
                    improved_any |= imp
                else:
                    C = self.counters
                    C.candidate_evaluations += 1
                    self._bump(C.operators, 'repair')
                    self._bump(C.rejected_by_status, 'DUPLICATE_OR_CACHED')
                    self._bump(C.rejected_by_reason, 'DUPLICATE_OR_CACHED')
        self.generation = gen
        self.counters.generations = gen
        self.counters.plateau_generations = 0 if improved_any else \
            self.counters.plateau_generations + 1
        self.history.append(self._hist_row(gen, improved_any))
        return True

    # -- checkpoint ------------------------------------------------------------------
    def state(self):
        return {'evolve_version': EVOLVE_VERSION, 'identity': self.ident,
                'run_config_sha256': sha(self.cfg), 'problem': self.problem.to_json(),
                'generation': self.generation, 'counters': self.counters.to_json(),
                'archive': self.archive.to_json(), 'rejects': self.rejects.to_json(),
                'history': self.history,
                'rng': {'kind': 'numpy PCG64(SeedSequence([seed, generation, child_index]))',
                        'seed': self.cfg['seed'], 'next_generation': self.generation + 1}}

    def compatible(self, st):
        """Reasons why a checkpoint cannot be resumed by this optimizer ([] = ok)."""
        why = []
        if st.get('evolve_version') != EVOLVE_VERSION:
            why.append('EVOLVE_VERSION')
        if st.get('identity', {}).get('identity_sha256') != self.identity_sha256:
            p0 = st.get('identity', {}).get('payload', {})
            p1 = self.ident['payload']
            diff = sorted(k for k in set(p0) | set(p1) if p0.get(k) != p1.get(k))
            why.append('IDENTITY:' + ','.join(diff))
        if st.get('run_config_sha256') != sha(self.cfg):
            why.append('RUN_CONFIG')
        if st.get('problem') != self.problem.to_json():
            why.append('PROBLEM')
        return why

    def load_state(self, st):
        why = self.compatible(st)
        if why:
            raise EvolveError('inkompatibilis checkpoint: ' + '; '.join(why))
        self.generation = st['generation']
        c = st['counters']
        self.counters = Counters(**c)
        self.archive.load(st['archive'])
        self.rejects.load(st['rejects'])
        self.history = list(st['history'])


# ---------------------------------------------------------------------------
# synthetic, non-extruding test problems (gate II / III)
# ---------------------------------------------------------------------------

def synthetic_problems():
    """Travel problems (E = 0, JOINT_LINEAR_5D) whose DIRECT move is not assumed
    feasible; the user-style seeds are retract paths (proposals – validated before use).

    P1  TASK-02.7.6B ``hidden_interior_clearance``: both ends legal, the direct move
        dips to −1.026 mm slack inside (u* = 0.4648).
    P2/P3  random near-nozzle tilted states (seeded search, both ends ≥ 0.5 mm slack)
        whose direct move violates the clearance inside."""
    try:
        from . import evolve_operators as ops
    except ImportError:
        import evolve_operators as ops
    defs = (
        ('P1_hidden_interior', (30.0, 200.0, 20.0, 8.0, 14.0), (390.0, 200.0, 8.0, 20.0, 14.0),
         (30.0, 15.0), 'TASK-02.7.6B hidden_interior_clearance ends'),
        ('P2_diagonal_tilt', (372.4, 360.8, 9.9, 14.6, 17.2), (115.8, 87.2, 27.3, 9.5, 12.8),
         (35.0, 20.0), 'diagonal travel between two tilted near-nozzle states'),
        ('P3_cross_tilt', (275.7, 269.7, 9.0, 27.3, 12.4), (88.6, 213.7, 21.3, 24.9, 15.2),
         (35.0, 20.0), 'travel with opposite tilt change near the nozzle'),
    )
    out = {}
    for name, s, g, lifts, desc in defs:
        out[name] = PathProblem(name=name, start_q=s, goal_q=g,
                                seeds=tuple(ops.retract_seed(s, g, d) for d in lifts),
                                description=desc)
    return out


def baseline_normalisation(feasible, max_waypoints):
    """Normalisation from the baseline seed = the feasible seed with the shortest
    relative path (ties: candidate id). Fixed in run_config for the whole run."""
    c, ev = min(feasible, key=lambda x: (x[1]['objectives']['rel_path_len_mm'],
                                         x[0].candidate_id))
    o = ev['objectives']
    return c, ev, {'rel_path_len_mm': max(o['rel_path_len_mm'], 1e-6),
                   'axis_travel_norm': max(o['axis_travel_norm'], 1e-9),
                   'max_waypoints': max(1, int(max_waypoints))}


def default_run_config(problem_name, seed=20261126, candidate_budget=20, label=''):
    try:
        from . import evolve_operators as ops
    except ImportError:
        import evolve_operators as ops
    cfg = {
        'task': 'EVOLVE-02A', 'evolve_version': EVOLVE_VERSION, 'label': label,
        'problem': problem_name, 'seed': int(seed), 'batch': 8,
        'candidate_budget': int(candidate_budget), 'segment_eval_budget': 4000,
        'max_wall_seconds': 1800.0, 'patience': 12, 'elite_cap': ELITE_CAP_MAX,
        'max_waypoints': MAX_WAYPOINTS_MAX, 'segment_cache_max': SEGMENT_CACHE_MAX,
        'reject_cache_max': REJECT_CACHE_MAX, 'reject_cache_ttl_generations': 8,
        'repair_attempts': 1, 'try_direct_seed': True,
        'store_rejected_details': False,
        'objective': default_objective_config(),
    }
    cfg.update(ops.default_operator_config())
    return cfg
