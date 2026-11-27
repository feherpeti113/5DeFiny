#!/usr/bin/env python3
"""TASK-02.7.6A – continuous bed-motion transitions between the 02.7.5 grid states.

  .venv-dev/bin/python scripts/task_02_07_06a_transitions.py --phase verify
  .venv-dev/bin/python scripts/task_02_07_06a_transitions.py --phase regression --processes 4
  .venv-dev/bin/python scripts/task_02_07_06a_transitions.py --phase control --processes 4
  .venv-dev/bin/python scripts/task_02_07_06a_transitions.py --phase full --processes 4
  .venv-dev/bin/python scripts/task_02_07_06a_transitions.py --phase report

Head XY fixed per position (the six TASK-02.7.5 positions); the bed moves.
Inputs (read-only, opened with mode=ro, never written):
  headless_results/task_02_07_05_final/<fp>/hpfinal-8a8cfe7f6abe27d7f040/
      validation.sqlite (grid, sliver_probe, transition_checks, extra_transitions),
      final_line_limits.csv
Output: headless_results/task_02_07_06a/<fp>/<run_id>/transitions.sqlite (+ JSON/CSV)

Phases (each resumable; Ctrl-C / SIGTERM stop after the current batch, rerun resumes):
  verify      fingerprints of machine / geometry / evaluator vs the validation run,
              input record counts, input file hashes
  regression  14 known faulty edges (13 clearance slivers + 1 actuator pocket),
              73 clearance-tie intervals, 8 G3 refinements – both rules, twice
              (parallel, then serial in reverse order) for determinism
  control     per position × axis: random and smallest-margin FREE–FREE edges,
              both rules, with numeric check of the arc factor and cost
  full        every FREE–FREE grid edge, JOINT_LINEAR (executed path): node pass,
              endpoint bound screening, adaptive check of the rest
  report      summary JSON + CSV of every non-NO_DETECTED_VIOLATION transition

Nothing here is SAFE: qualification stays NOT_QUALIFIED.
"""
import argparse
import csv
import hashlib
import json
import math
import os
import resource
import signal
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
_SAVED = list(sys.path)
sys.path.insert(0, str(SOURCE))
try:
    import core                                                     # noqa: E402
    from core.machine import boundary_search as bs                  # noqa: E402
    from core.machine import head_position_search as hp             # noqa: E402
    from core.machine import machine_profiles as mp                 # noqa: E402
    from core.machine import motion_transition as mt                # noqa: E402
finally:
    sys.path[:] = _SAVED
if SOURCE not in Path(core.__file__).resolve().parents:
    raise ImportError(f'A core csomag nem az aktív forrásból jött: {core.__file__}')

FP = 'c69fab729cff2435e904'
VALIDATION_RUN = 'hpfinal-8a8cfe7f6abe27d7f040'
VALIDATION_DIR = ROOT / 'headless_results' / 'task_02_07_05_final' / FP / VALIDATION_RUN
VALIDATION_DB = VALIDATION_DIR / 'validation.sqlite'
LINE_LIMITS = VALIDATION_DIR / 'final_line_limits.csv'
OUT_ROOT = ROOT / 'headless_results' / 'task_02_07_06a' / FP
STUDY_VERSION = '1'
EXPECTED_COUNTS = {'grid': 2_134_512, 'line_limits_csv': 34_992, 'sliver_violations': 14,
                   'transition_checks': 81_621, 'registry_ties': 73, 'extra_transitions': 8,
                   'positions': 6}
AXES = ('azimuth', 'tilt', 'z')
AXIS_CODE = {a: i for i, a in enumerate(AXES)}
CAMPAIGNS = ('regression', 'regression_repeat', 'control', 'full')
ORIGINS = ('endpoint_bound', 'adaptive', 'case')
SAMPLE_CODES = tuple(bs.state_label(c) for c in range(5))
CONTROL_PER_STRATUM = 100
NODE_TOL_MM = 1e-6          # recomputed endpoint distance vs stored grid distance
KIN_MARGIN_MM = 0.5         # POSE_LINEAR: endpoint actuator margin that triggers the check
KIN_TILT_DEG = 29.5         # JOINT_LINEAR: an end this close to the 30° limit triggers it
KIN_POINTS = 16             # interior check: u = k / KIN_POINTS
KIN_CONTROL = 150           # random POSE_LINEAR edges above the threshold, per axis × position
CERT_N = 128               # profile intervals per azimuth / tilt edge shape
CERT_FLAGS = {'GEOMETRY_OK': 1024, 'ACTUATOR_OK': 2048, 'MECHANICS_OK': 4096,
              'INTERPOLATION_CHECKED': 8192, 'KINEMATIC_UNCHECKED': 16384}
CERT_BASIS = [
    ('GEOMETRY_OK', '*', '*', 'Lipschitz lower bound of the clearance slack closed every '
     'interval (endpoint bound or adaptive); arc factor 1.05 checked numerically'),
    ('ACTUATOR_OK', 'JOINT_LINEAR', '*', 'proof: actuator values are convex combinations of '
     'the two in-range end values'),
    ('ACTUATOR_OK', 'POSE_LINEAR', 'z', 'proof: IK actuators are F(azimuth, tilt) + Z, so a '
     'Z move is linear in every actuator (convex)'),
    ('ACTUATOR_OK', 'POSE_LINEAR', 'azimuth,tilt', 'edge profile: start motors + D(u) with '
     'D independent of Z (separability checked per edge), 128 intervals, + 2×curvature bound'),
    ('MECHANICS_OK', '*', 'z', 'proof: a common actuator shift translates the plate; tilt '
     'and telescope radii stay constant'),
    ('MECHANICS_OK', '*', 'azimuth,tilt', 'tilt never exceeds the larger end tilt (POSE: '
     'linear; JOINT: plate plane through the carriage joints, gradient affine → |gradient| '
     'convex), checked at 129 points; telescope radius > 1e-9 at 129 points + 2×curvature '
     'bound (Z independent)'),
    ('INTERPOLATION_CHECKED', '*', '*', 'rule of the run applied; edge profile exists and the '
     'stored end motors match it (common shift ≤ 1e-6 mm)'),
]
CERT_SCHEMA = """
CREATE TABLE IF NOT EXISTS edge_profiles (
    rule TEXT, axis TEXT, ia INTEGER, it INTEGER, valid INTEGER, first_invalid_u REAL,
    info TEXT, dmin1 REAL, dmin2 REAL, dmin3 REAL, dmax1 REAL, dmax2 REAL, dmax3 REAL,
    umin1 REAL, umin2 REAL, umin3 REAL, umax1 REAL, umax2 REAL, umax3 REAL,
    err1 REAL, err2 REAL, err3 REAL, mech_lb REAL, intervals INTEGER,
    PRIMARY KEY (rule, axis, ia, it)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS kinematic_findings (
    rule TEXT, position TEXT, axis TEXT, ia INTEGER, it INTEGER, iz INTEGER,
    a0 REAL, t0 REAL, z0 REAL, a1 REAL, t1 REAL, z1 REAL, actuator INTEGER, u REAL,
    value_mm REAL, limit_mm REAL, excess_mm REAL, start_motors TEXT, end_motors TEXT,
    PRIMARY KEY (rule, position, axis, ia, it, iz));
CREATE TABLE IF NOT EXISTS certificate_basis (
    certificate TEXT, rule TEXT, axis TEXT, basis TEXT, PRIMARY KEY (certificate, rule, axis));
DROP VIEW IF EXISTS v_certificates;
CREATE VIEW v_certificates AS
SELECT v.*, (v.flags & 1024) > 0 AS geometry_ok, (v.flags & 2048) > 0 AS actuator_ok,
       (v.flags & 4096) > 0 AS mechanics_ok, (v.flags & 8192) > 0 AS interpolation_checked,
       (v.flags & 16384) > 0 AS kinematic_unchecked,
       (v.flags & 15360) = 15360 AS fully_checked
FROM v_grid_transitions v;
"""
SEVERITY = {mt.NO_DETECTED_VIOLATION: 0, mt.UNRESOLVED: 1, mt.CLEARANCE_VIOLATION: 2,
            mt.ACTUATOR_LIMIT: 3, mt.INTERSECTION: 4}
QUALIFICATION = mt.QUALIFICATION

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS progress (step TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS codes (kind TEXT, code INTEGER, name TEXT, PRIMARY KEY (kind, code));
CREATE TABLE IF NOT EXISTS runs (
    run_key INTEGER PRIMARY KEY, campaign TEXT NOT NULL, rule TEXT NOT NULL,
    position TEXT NOT NULL, head_x REAL, head_y REAL, beam_y REAL, config_id TEXT NOT NULL,
    transition_settings TEXT NOT NULL, created_utc TEXT, UNIQUE (campaign, rule, position));
CREATE TABLE IF NOT EXISTS nodes (
    position TEXT, ia INTEGER, it INTEGER, iz INTEGER, state_id INTEGER,
    z1 REAL, z2 REAL, z3 REAL, code INTEGER, slack REAL, d_head REAL, d_beam REAL,
    d_other REAL, stored_state INTEGER, stored_d_head REAL, stored_d_beam REAL,
    max_abs_diff REAL, ok INTEGER, PRIMARY KEY (position, ia, it, iz)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS grid_transitions (
    run_key INTEGER, axis INTEGER, ia INTEGER, it INTEGER, iz INTEGER,
    start_id INTEGER, end_id INTEGER, status INTEGER, flags INTEGER, samples INTEGER,
    min_slack REAL, min_distance REAL, min_pair INTEGER, worst_u REAL, bound_lb REAL,
    finest_du REAL, origin INTEGER,
    PRIMARY KEY (run_key, axis, ia, it, iz)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS transition_detail (
    run_key INTEGER, tkey TEXT, worst_code INTEGER, worst_motors TEXT, worst_pose TEXT,
    min_d_head REAL, min_d_beam REAL, min_d_other REAL, endpoint_slack TEXT,
    endpoint_codes TEXT, violation_samples INTEGER, violation_u_lo REAL, violation_u_hi REAL,
    violation_codes TEXT, first_violation_reason TEXT, intervals INTEGER,
    intervals_bounded INTEGER, intervals_unbounded INTEGER, min_interval_lb REAL,
    actuator_margin_min REAL, seconds REAL, PRIMARY KEY (run_key, tkey)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS case_transitions (
    run_key INTEGER, case_id TEXT, kind TEXT, position TEXT, axis TEXT,
    ia INTEGER, it INTEGER, iz INTEGER, a0 REAL, t0 REAL, z0 REAL, a1 REAL, t1 REAL, z1 REAL,
    expected TEXT, status TEXT, reproduced INTEGER, flags INTEGER, samples INTEGER,
    min_slack REAL, min_distance REAL, min_pair TEXT, worst_u REAL, bound_lb REAL,
    finest_du REAL, endpoint_codes TEXT, source_record TEXT,
    PRIMARY KEY (run_key, case_id)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS control_metrics (
    run_key INTEGER, axis INTEGER, ia INTEGER, it INTEGER, iz INTEGER, stratum TEXT,
    stored_margin REAL, endpoint_lb REAL, bound_factor REAL, seconds REAL,
    PRIMARY KEY (run_key, axis, ia, it, iz)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS kinematic_checks (
    run_key INTEGER, axis INTEGER, ia INTEGER, it INTEGER, iz INTEGER, stratum TEXT,
    endpoint_margin REAL, points INTEGER, invalid INTEGER, first_invalid_u REAL,
    min_margin REAL, u_min REAL, curvature REAL, lower_bound REAL, max_chord_dev REAL,
    verdict TEXT, prev_status INTEGER, prev_flags INTEGER, new_status INTEGER, reason TEXT,
    PRIMARY KEY (run_key, axis, ia, it, iz)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS samples (
    run_key INTEGER, tkey TEXT, u REAL, code INTEGER, z1 REAL, z2 REAL, z3 REAL,
    azimuth REAL, tilt REAL, plate_z REAL, slack REAL, d_head REAL, d_beam REAL,
    d_other REAL, pair INTEGER, reason TEXT, PRIMARY KEY (run_key, tkey, u)) WITHOUT ROWID;
"""

STOP = {'flag': False}


def _on_signal(signum, _frame):
    STOP['flag'] = True
    print(f'\n[jelzés {signum}] leállás a jelenlegi köteg után; újraindítással folytatható.',
          flush=True)


class Interrupted(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Pure helpers (unit tested)
# ---------------------------------------------------------------------------

def state_id(lat_shape, ia, it, iz):
    """Integer id of a grid state (row-major over azimuth, tilt, z)."""
    _, nt, nz = lat_shape
    return (int(ia) * nt + int(it)) * nz + int(iz)


def neighbour(lat_shape, axis, ia, it, iz):
    """Grid neighbour along +axis (azimuth cyclic) or None at the domain edge."""
    na, nt, nz = lat_shape
    if axis == 'azimuth':
        return ((ia + 1) % na, it, iz)
    if axis == 'tilt':
        return (ia, it + 1, iz) if it + 1 < nt else None
    return (ia, it, iz + 1) if iz + 1 < nz else None


def edge_poses(lat, axis, ia, it, iz):
    a, t, z = lat.value(ia, it, iz)
    if axis == 'azimuth':
        return (a, t, z), ((a + lat.da) % 360.0, t, z)
    if axis == 'tilt':
        return (a, t, z), (a, t + lat.dt, z)
    return (a, t, z), (a, t, z + lat.dz)


def interval_poses(lat, axis, ia, it, iz, lo, hi):
    a, t, z = lat.value(ia, it, iz)
    if axis == 'tilt':
        return (a, lo, z), (a, hi, z)
    if axis == 'z':
        return (a, t, lo), (a, t, hi)
    raise ValueError(f'ismeretlen tengely: {axis}')


def expected_from_code(code):
    """Sample code of the worst probe point → expected transition status."""
    return {bs.CLEARANCE: mt.CLEARANCE_VIOLATION, bs.INTERSECTION: mt.INTERSECTION,
            bs.OUT_OF_LIMITS: mt.ACTUATOR_LIMIT, bs.UNKNOWN: mt.UNRESOLVED}[int(code)]


def result_signature(r):
    """Everything a deterministic re-evaluation must reproduce exactly."""
    return (r['status'], r['flags'], r['samples'], r['min_slack_mm'], r['worst_u'],
            r['min_pair'], r['bound_lb_mm'], r['finest_du'])


def screen_edges(slack0, slack1, corners0, corners1, arc_safety, tol):
    """Endpoint-only bound of many edges at once → (lower bound, closed mask, chord)."""
    chord = np.linalg.norm(corners1 - corners0, axis=-1).max(axis=-1)
    lb = 0.5 * (slack0 + slack1 - arc_safety * chord)
    lb = np.minimum(lb, np.minimum(slack0, slack1))
    return lb, lb >= -tol, chord


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def rss_mb():
    scale = 1024 * 1024 if sys.platform == 'darwin' else 1024
    own = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / scale
    kids = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / scale
    return round(own, 1), round(kids, 1)


def cpu_seconds():
    s = resource.getrusage(resource.RUSAGE_SELF)
    c = resource.getrusage(resource.RUSAGE_CHILDREN)
    return s.ru_utime + s.ru_stime + c.ru_utime + c.ru_stime


# ---------------------------------------------------------------------------
# Workers
# ---------------------------------------------------------------------------

_W = {}


def _worker_init(profile_source, search_settings, head_xy, tsettings):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    ev = hp.HeadPositionEvaluator(bs._load_profile(profile_source), search_settings, head_xy)
    _W['checker'] = mt.MotionChecker(ev, tsettings)


def _node_job(job):
    lat, nodes = job
    ck = _W['checker']
    out = []
    for ia, it, iz in nodes:
        pose = lat.value(ia, it, iz)
        m, err = ck.pose_motors(*pose)
        if m is None:
            out.append((ia, it, iz, None, err[0], None, None, None, None, None))
            continue
        s = ck.sample(0.0, m)
        out.append((ia, it, iz, s.motors, s.code, s.slack, s.d_head, s.d_beam, s.d_other,
                    s.corners))
    return out


def _edge_job(job):
    rule, items = job
    ck = _W['checker']
    out = []
    for key, start, end, keep in items:
        t0 = time.perf_counter()
        r = ck.check(start, end, rule, keep_samples=keep)
        r['seconds'] = time.perf_counter() - t0
        out.append((key, r))
    return out


def _control_job(job):
    rule, items = job
    ck = _W['checker']
    out = []
    for key, start, end in items:
        t0 = time.perf_counter()
        r = ck.check(start, end, rule)
        r['seconds'] = time.perf_counter() - t0
        at, _ = ck.path(start, end, rule)
        elb, factor = None, None
        if at is not None:
            s0, s1 = at(0.0), at(1.0)
            if s0.corners is not None and s1.corners is not None and \
                    s0.slack is not None and s1.slack is not None:
                chord = float(np.linalg.norm(s1.corners - s0.corners, axis=1).max())
                elb = mt.interval_lower_bound(s0.slack, s1.slack, chord,
                                              ck.settings.arc_safety)
            factor = mt.bound_factor(ck, start, end, 0.0, 1.0, 32, rule)
        out.append((key, r, elb, factor))
    return out


def _kin_job(job):
    """Actuator / mechanical validity along the move at u = k / KIN_POINTS (no geometry)."""
    rule, items = job
    ck = _W['checker']
    lo, hi = ck.lower, ck.upper
    h = 1.0 / KIN_POINTS
    out = []
    for key, start, end in items:
        a0, t0, z0 = start
        a1, t1, z1 = end
        da = (a1 - a0 + 180.0) % 360.0 - 180.0
        motors, invalid, first_bad, reason = [], 0, None, ''
        m0 = m1 = None
        if rule == mt.JOINT_LINEAR:
            m0, _ = ck.pose_motors(*start)
            m1, _ = ck.pose_motors(*end)
            m0, m1 = np.array(m0), np.array(m1)
        for k in range(KIN_POINTS + 1):
            u = k * h
            if rule == mt.POSE_LINEAR:
                pose = start if k == 0 else end if k == KIN_POINTS else (
                    (a0 + u * da) % 360.0, t0 + u * (t1 - t0), z0 + u * (z1 - z0))
                m, err = ck.pose_motors(*pose)
                if m is None:
                    invalid += 1
                    first_bad = u if first_bad is None else first_bad
                    reason = reason or (err[1] or '')
                    motors.append(None)
                    continue
            else:
                m = m0 if k == 0 else m1 if k == KIN_POINTS else m0 + u * (m1 - m0)
                try:
                    ck.bed.forward_kinematics(np.array(m))
                except ValueError as exc:
                    invalid += 1
                    first_bad = u if first_bad is None else first_bad
                    reason = reason or str(exc)
                    motors.append(None)
                    continue
            motors.append(tuple(float(v) for v in m))
        good = [(k, m) for k, m in enumerate(motors) if m is not None]
        margins = [min(min(m) - lo, hi - max(m)) for _, m in good]
        kmin = int(np.argmin(margins)) if margins else None
        curv = dev = None
        lb = -math.inf
        if not invalid:
            arr = np.array(motors)
            d2 = arr[2:] - 2 * arr[1:-1] + arr[:-2]
            curv = float(np.abs(d2).max() / h ** 2) if len(d2) else 0.0
            lin = arr[0] + np.linspace(0, 1, len(arr))[:, None] * (arr[-1] - arr[0])
            dev = float(np.abs(arr - lin).max())
            lb = min(margins) - 2.0 * curv * h * h / 8.0      # ×2 safety on the estimate
        out.append((key, {'points': KIN_POINTS + 1, 'invalid': invalid,
                          'first_invalid_u': first_bad,
                          'min_margin_mm': min(margins) if margins else None,
                          'u_min': good[kmin][0] * h if margins else None,
                          'curvature_mm': curv, 'lower_bound_mm': lb,
                          'max_chord_dev_mm': dev, 'reason': reason}))
    return out


def _kin_F(bed, a, t):
    """IK actuators at model plate-centre Z = 0 (no travel check): the Z-free part F."""
    offsets = bed._tilt_offsets(t, a)
    rc, rb, radii = bed._solve_radial_pose(offsets)
    pc, _ = bed._plate_pose(rc, rb)
    return offsets + pc[2]


def _profile_job(job):
    """Kinematic profile of one azimuth / tilt edge shape (valid for every Z)."""
    lat, items = job
    bed = _W['checker'].bed
    attach = bed.mechanical_geometry.attachment_radii()
    out = []
    for rule, axis, ia, it in items:
        a0 = (lat.a0 + ia * lat.da) % 360.0
        t0 = lat.t0 + it * lat.dt
        da, dt = (lat.da, 0.0) if axis == 'azimuth' else (0.0, lat.dt)
        info = {'F0': None, 'F1': None}
        try:
            F0, F1 = _kin_F(bed, a0, t0), _kin_F(bed, a0 + da, t0 + dt)
            info['F0'], info['F1'] = [float(v) for v in F0], [float(v) for v in F1]
        except ValueError as exc:
            out.append((rule, axis, ia, it, 0, 0.0, json.dumps({**info, 'reason': str(exc)}),
                        *([None] * 16), None, CERT_N))
            continue
        vals, tilts, tele_m, bad, reason = [], [], [], None, ''
        for k in range(CERT_N + 1):
            u = k / CERT_N
            try:
                if rule == mt.POSE_LINEAR:
                    v = F0 if k == 0 else F1 if k == CERT_N else _kin_F(bed, a0 + u * da,
                                                                           t0 + u * dt)
                else:
                    v = F0 + u * (F1 - F0)
                _, rb, radii = bed._solve_radial_pose(v)
            except ValueError as exc:
                bad = u if bad is None else bad
                reason = reason or str(exc)
                continue
            vals.append(v)
            tilts.append(bed._orientation_from_normal(rb[:, 2])[0])
            tele_m.append(float(np.min(radii - attach)) - 1e-9)
        if bad is not None:
            info['reason'] = reason
            out.append((rule, axis, ia, it, 0, bad, json.dumps(info), *([None] * 16), None,
                        CERT_N))
            continue
        D = np.array(vals) - np.array(vals[0])
        d2 = np.abs(D[2:] - 2 * D[1:-1] + D[:-2]).max(axis=0)
        err = 2.0 * d2 / 8.0
        tl = np.array(tele_m)
        e_l = 2.0 * np.abs(tl[2:] - 2 * tl[1:-1] + tl[:-2]).max() / 8.0
        # tilt: never above the larger end tilt (POSE: linear in u; JOINT: the plate plane
        # passes through the three carriage joints at fixed XY, its gradient is affine in
        # u, |gradient| is convex) – checked here on every sample
        tilt_excess = float(max(tilts) - max(tilts[0], tilts[-1]))
        tilt_ok = tilt_excess <= 1e-9
        mech_lb = float(tl.min()) - e_l if tilt_ok else -math.inf
        info.update({'tilt_excess_deg': tilt_excess, 'tilt_end_max_deg': max(tilts[0], tilts[-1]),
                     'tele_margin_min': float(tl.min()), 'e_tele': float(e_l)})
        us = np.arange(CERT_N + 1) / CERT_N
        out.append((rule, axis, ia, it, 1, None, json.dumps(info),
                    *[float(x) for x in D.min(axis=0)], *[float(x) for x in D.max(axis=0)],
                    *[float(us[i]) for i in D.argmin(axis=0)],
                    *[float(us[i]) for i in D.argmax(axis=0)],
                    *[float(x) for x in err], mech_lb, CERT_N))
    return out


# ---------------------------------------------------------------------------

class Study:
    def __init__(self, args, log=print):
        self.args, self.log = args, log
        self.t_start = time.time()
        if not VALIDATION_DB.is_file():
            raise FileNotFoundError(VALIDATION_DB)
        self.vdb = sqlite3.connect(f'file:{VALIDATION_DB}?mode=ro', uri=True)
        vfp = json.loads(self.vdb.execute(
            "SELECT value FROM meta WHERE key='fingerprint'").fetchone()[0])
        self.vfp = vfp
        s = {k: (tuple(v) if isinstance(v, list) else v) for k, v in vfp['settings'].items()}
        self.search_settings = bs.SearchSettings(**s)
        self.profile_source = mp.CONFIG_V1_2
        self.profile = bs._load_profile(self.profile_source)
        self.identity = bs.identity(self.profile)
        self.positions = {k: tuple(v) for k, v in vfp['positions'].items()}
        self.tsettings = {rule: mt.TransitionSettings(rule=rule) for rule in mt.RULES}
        ev = hp.HeadPositionEvaluator(self.profile, self.search_settings, self.positions['C'])
        self.lat = bs.build_lattice(ev.machine, self.profile, self.search_settings)
        self.shape = (self.lat.na, self.lat.nt, self.lat.nz)
        self.tol = ev.tolerance
        self.fingerprint_check = self.verify_fingerprints()
        payload = {'study_version': STUDY_VERSION, 'transition_version': mt.TRANSITION_VERSION,
                   'schema_version': mt.SCHEMA_VERSION, 'module_sha256': mt.module_sha256(),
                   'validation_run': VALIDATION_RUN, 'validation_fingerprint': vfp,
                   'identity': self.identity,
                   'transition_settings': {r: s.to_json() for r, s in self.tsettings.items()},
                   'control_per_stratum': CONTROL_PER_STRATUM, 'node_tol_mm': NODE_TOL_MM}
        self.fingerprint = payload
        self.run_id = 'mtrun-' + hashlib.sha256(json.dumps(
            payload, sort_keys=True).encode()).hexdigest()[:20]
        self.out = OUT_ROOT / self.run_id
        self.out.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.out / 'transitions.sqlite'), timeout=600)
        self.db.executescript(SCHEMA)
        stored = self.db.execute("SELECT value FROM meta WHERE key='fingerprint'").fetchone()
        if stored is None:
            self._init_meta()
        elif json.loads(stored[0]) != json.loads(json.dumps(payload, sort_keys=True)):
            raise bs.SearchConfigMismatch('Az átmenet-adatbázis más konfigurációhoz tartozik.')
        self._evaluators = {}

    # -- setup ------------------------------------------------------------------
    def _init_meta(self):
        put = self.db.execute
        put('INSERT INTO meta VALUES (?,?)', ('fingerprint', json.dumps(self.fingerprint,
                                                                         sort_keys=True)))
        for k, v in (('run_id', self.run_id), ('schema_version', mt.SCHEMA_VERSION),
                     ('transition_version', mt.TRANSITION_VERSION),
                     ('qualification', QUALIFICATION),
                     ('lattice', self.lat.to_json()),
                     ('created_utc', datetime.now(timezone.utc).isoformat(timespec='seconds')),
                     ('status_note', 'NO_DETECTED_VIOLATION: a vizsgált mintákon nincs '
                      'kimutatott szabálysértés, és a geometriai alsó korlát minden '
                      'intervallumot lezárt. Nem fizikai biztonsági tanúsítvány.')):
            put('INSERT OR REPLACE INTO meta VALUES (?,?)', (k, json.dumps(v)))
        rows = [('status', i, s) for i, s in enumerate(mt.STATUSES)]
        rows += [('rule', i, r) for i, r in enumerate(mt.RULES)]
        rows += [('axis', i, a) for i, a in enumerate(AXES)]
        rows += [('pair', i, str(p)) for i, p in enumerate(mt.PAIRS)]
        rows += [('sample_code', i, n) for i, n in enumerate(SAMPLE_CODES)]
        rows += [('flag', bit, name) for name, bit in mt.FLAGS.items()]
        rows += [('origin', i, o) for i, o in enumerate(ORIGINS)]
        self.db.executemany('INSERT OR REPLACE INTO codes VALUES (?,?,?)', rows)
        na, nt, nz = self.shape
        lat = self.lat
        self.db.execute('DROP VIEW IF EXISTS v_grid_transitions')
        self.db.execute(f"""
            CREATE VIEW v_grid_transitions AS
            SELECT r.campaign, r.rule, r.position, r.head_x, r.head_y, r.beam_y, r.config_id,
                   ax.name AS axis, g.ia, g.it, g.iz, g.start_id, g.end_id,
                   ((g.ia * {lat.da}) % 360.0) AS a0, ({lat.t0} + g.it * {lat.dt}) AS t0,
                   ({lat.z0!r} + g.iz * {lat.dz}) AS z0,
                   st.name AS status, g.flags, g.samples, g.min_slack, g.min_distance,
                   pr.name AS min_pair, g.worst_u, g.bound_lb, g.finest_du, og.name AS origin
            FROM grid_transitions g JOIN runs r USING (run_key)
            JOIN codes ax ON ax.kind='axis' AND ax.code=g.axis
            JOIN codes st ON st.kind='status' AND st.code=g.status
            JOIN codes pr ON pr.kind='pair' AND pr.code=g.min_pair
            JOIN codes og ON og.kind='origin' AND og.code=g.origin""")
        self.db.commit()

    def verify_fingerprints(self):
        v = self.vfp
        cur = {
            'machine': {k: self.identity.get(k) for k in v['machine']},
            'engine_sha256': bs.engine_sha256(), 'module_sha256': hp.module_sha256()}
        checks = {
            'machine_identity': cur['machine'] == v['machine'],
            'engine_sha256': cur['engine_sha256'] == v['engine_sha256'],
            'hp_module_sha256': cur['module_sha256'] == v['module_sha256'],
            'machine_fingerprint_is_task': self.identity['machine_fingerprint'] == FP,
            'validation_run_id': json.loads(self.vdb.execute(
                "SELECT value FROM meta WHERE key='run_id'").fetchone()[0]) == VALIDATION_RUN,
            'lattice_shape': self.shape == (72, 61, 81),
        }
        bad = [k for k, ok in checks.items() if not ok]
        if bad:
            raise bs.SearchConfigMismatch(
                'Eltérő konfiguráció – a 02.7.5 adatok ellenőrzés nélkül nem használhatók: '
                + ', '.join(bad))
        return {'checks': checks, 'current': cur}

    def input_audit(self):
        q = self.vdb.execute
        counts = {
            'grid': q('SELECT COUNT(*) FROM grid').fetchone()[0],
            'sliver_violations': q('SELECT COUNT(*) FROM sliver_probe WHERE violations>0')
            .fetchone()[0],
            'transition_checks': q('SELECT COUNT(*) FROM transition_checks').fetchone()[0],
            'registry_ties': q('SELECT COUNT(*) FROM transition_checks WHERE registry_lo_ok=0 '
                               'OR registry_hi_ok=0').fetchone()[0],
            'extra_transitions': q('SELECT COUNT(*) FROM extra_transitions').fetchone()[0],
            'positions': q('SELECT COUNT(DISTINCT position) FROM grid').fetchone()[0],
        }
        with LINE_LIMITS.open(encoding='utf-8') as handle:
            counts['line_limits_csv'] = sum(1 for _ in csv.DictReader(handle))
        mism = {k: (counts[k], v) for k, v in EXPECTED_COUNTS.items() if counts[k] != v}
        if mism:
            raise RuntimeError(f'A bemeneti rekordszámok eltérnek: {mism}')
        files = {}
        for p in (VALIDATION_DB, LINE_LIMITS):
            st = p.stat()
            files[p.name] = {'sha256': file_sha256(p), 'bytes': st.st_size,
                             'mtime': st.st_mtime}
        return {'counts': counts, 'files': files}

    def run_key(self, campaign, rule, position):
        row = self.db.execute('SELECT run_key FROM runs WHERE campaign=? AND rule=? AND '
                              'position=?', (campaign, rule, position)).fetchone()
        if row:
            return row[0]
        xy = self.positions[position]
        ev = self.evaluator(position)
        cid = mt.transition_config_id(self.identity, self.search_settings, self.tsettings[rule],
                                      xy)
        cur = self.db.execute(
            'INSERT INTO runs (campaign, rule, position, head_x, head_y, beam_y, config_id, '
            'transition_settings, created_utc) VALUES (?,?,?,?,?,?,?,?,?)',
            (campaign, rule, position, xy[0], xy[1], ev.beam_y(), cid,
             json.dumps(self.tsettings[rule].to_json(), sort_keys=True),
             datetime.now(timezone.utc).isoformat(timespec='seconds')))
        self.db.commit()
        return cur.lastrowid

    def evaluator(self, position):
        if position not in self._evaluators:
            self._evaluators[position] = hp.HeadPositionEvaluator(
                self.profile, self.search_settings, self.positions[position])
        return self._evaluators[position]

    def pool(self, position, rule):
        from multiprocessing import Pool
        return Pool(self.args.processes, initializer=_worker_init,
                    initargs=(self.profile_source, self.search_settings,
                              self.positions[position], self.tsettings[rule]))

    def done(self, step):
        return self.db.execute('SELECT 1 FROM progress WHERE step=?', (step,)).fetchone() \
            is not None

    def mark(self, step, value=True):
        self.db.execute('INSERT OR REPLACE INTO progress VALUES (?,?)', (step, json.dumps(value)))
        self.db.commit()

    def add_meta_number(self, key, value):
        row = self.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        total = (json.loads(row[0]) if row else 0.0) + value
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, json.dumps(total)))
        self.db.commit()

    def check_stop(self):
        if STOP['flag']:
            self.db.commit()
            raise Interrupted('megszakítva')

    def stored_grid(self, position):
        st = np.full(self.shape, -1, dtype=np.int8)
        dh = np.full(self.shape, np.nan)
        dbm = np.full(self.shape, np.nan)
        for ia, it, iz, s, h, b in self.vdb.execute(
                'SELECT ia, it, iz, state, d_head, d_beam FROM grid WHERE position=?',
                (position,)):
            st[ia, it, iz] = s
            if h is not None:
                dh[ia, it, iz] = h
            if b is not None:
                dbm[ia, it, iz] = b
        if (st < 0).any():
            raise RuntimeError(f'{position}: hiányos rács a validációs adatbázisban')
        return st, dh, dbm

    # -- storage helpers -----------------------------------------------------------
    def store_detail(self, run_key, tkey, r):
        vr = r['violation_u_range'] or (None, None)
        self.db.execute(
            'INSERT OR REPLACE INTO transition_detail VALUES '
            '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (run_key, tkey, r['worst_code'], json.dumps(r['worst_motors']),
             json.dumps(r['worst_pose']), r['min_d_head_mm'], r['min_d_beam_mm'],
             r['min_d_other_mm'], json.dumps(r['endpoint_slack']),
             json.dumps(r['endpoint_codes']), r['violation_samples'], vr[0], vr[1],
             json.dumps(r['violation_codes']), r['first_violation_reason'], r['intervals'],
             r['intervals_bounded'], r['intervals_unbounded'], r['min_interval_lb_mm'],
             r['actuator_margin_min_mm'], r.get('seconds')))
        if r.get('sample_rows'):
            self.db.executemany(
                'INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                [(run_key, tkey, *row) for row in r['sample_rows']])

    def grid_row(self, run_key, axis, ia, it, iz, r, origin):
        nb = neighbour(self.shape, axis, ia, it, iz)
        return (run_key, AXIS_CODE[axis], ia, it, iz, state_id(self.shape, ia, it, iz),
                state_id(self.shape, *nb), mt.STATUS_CODE[r['status']], r['flags'],
                r['samples'], r['min_slack_mm'], r['min_distance_mm'],
                mt.PAIR_CODE[r['min_pair']], r['worst_u'], r['bound_lb_mm'], r['finest_du'],
                ORIGINS.index(origin))

    # -- phase: verify ----------------------------------------------------------------
    def phase_verify(self):
        audit = self.input_audit()
        out = {'fingerprints': self.fingerprint_check, 'inputs': audit,
               'positions': {n: list(xy) for n, xy in self.positions.items()},
               'beam_y': {n: self.evaluator(n).beam_y() for n in self.positions},
               'lattice': self.lat.to_json(), 'run_id': self.run_id,
               'output': str(self.out)}
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',
                        ('input_audit', json.dumps(out, sort_keys=True)))
        self.db.commit()
        self.log(json.dumps({'run_id': self.run_id, 'counts': audit['counts'],
                             'fingerprints': self.fingerprint_check['checks']}, indent=1))
        return out

    # -- phase: regression --------------------------------------------------------------
    def regression_cases(self):
        lat, cases = self.lat, []
        for pos, axis, ia, it, iz, margin, pts, viol, wc, wf in self.vdb.execute(
                'SELECT position, axis, ia, it, iz, edge_margin, points, violations, '
                'worst_code, worst_fraction FROM sliver_probe WHERE violations>0 '
                'ORDER BY position, axis, ia, it, iz'):
            start, end = edge_poses(lat, axis, ia, it, iz)
            cases.append({'case_id': f'sliver:{pos}:{axis}:{ia}:{it}:{iz}', 'kind': 'sliver',
                          'position': pos, 'axis': axis, 'idx': (ia, it, iz), 'start': start,
                          'end': end, 'expected': expected_from_code(wc),
                          'expected_rule': mt.POSE_LINEAR, 'expected_endpoints': (0, 0),
                          'source': {'edge_margin': margin, 'points': pts, 'violations': viol,
                                     'worst_code': wc, 'worst_fraction': wf}})
        for row in self.vdb.execute(
                'SELECT position, source, axis, ia, it, iz, lo, hi, code_lo, code_hi, '
                'registry_lo_ok, registry_hi_ok FROM transition_checks WHERE '
                'registry_lo_ok=0 OR registry_hi_ok=0 ORDER BY position, source, axis, ia, it, '
                'iz, lo'):
            pos, src, axis, ia, it, iz, lo, hi, c_lo, c_hi, rl, rh = row
            start, end = interval_poses(lat, axis, ia, it, iz, lo, hi)
            cases.append({'case_id': f'tie:{pos}:{src}:{axis}:{ia}:{it}:{iz}:{lo!r}',
                          'kind': 'tie', 'position': pos, 'axis': axis, 'idx': (ia, it, iz),
                          'start': start, 'end': end, 'expected': None, 'expected_rule': None,
                          'expected_endpoints': (c_lo, c_hi),
                          'source': {'lo': lo, 'hi': hi, 'code_lo': c_lo, 'code_hi': c_hi,
                                     'registry_lo_ok': rl, 'registry_hi_ok': rh}})
        for pos, axis, ia, it, iz, lo, hi, c_lo, c_hi in self.vdb.execute(
                'SELECT position, axis, ia, it, iz, lo, hi, code_lo, code_hi FROM '
                'extra_transitions ORDER BY position, axis, ia, it, iz, lo'):
            start, end = interval_poses(lat, axis, ia, it, iz, lo, hi)
            cases.append({'case_id': f'g3:{pos}:{axis}:{ia}:{it}:{iz}:{lo!r}', 'kind': 'g3',
                          'position': pos, 'axis': axis, 'idx': (ia, it, iz), 'start': start,
                          'end': end, 'expected': expected_from_code(max(c_lo, c_hi)),
                          'expected_rule': None, 'expected_endpoints': (c_lo, c_hi),
                          'source': {'lo': lo, 'hi': hi, 'code_lo': c_lo, 'code_hi': c_hi}})
        return cases

    def case_reproduced(self, case, rule, r):
        ends_ok = tuple(r['endpoint_codes']) == tuple(case['expected_endpoints'])
        if case['kind'] == 'sliver':
            if rule != case['expected_rule']:
                return None                      # informative only (other rule)
            return int(ends_ok and r['status'] == case['expected'])
        if case['kind'] == 'tie':
            tie_ok = bool(r['flags'] & mt.F_TIE)
            return int(ends_ok and tie_ok)
        return int(ends_ok and r['status'] == case['expected'])

    def eval_cases(self, campaign, cases, rule, parallel=True, reverse=False):
        by_pos = defaultdict(list)
        for c in cases:
            by_pos[c['position']].append(c)
        results = {}
        for pos in sorted(by_pos, reverse=reverse):
            items = by_pos[pos][::-1] if reverse else by_pos[pos]
            run_key = self.run_key(campaign, rule, pos)
            done = {r[0] for r in self.db.execute(
                'SELECT case_id FROM case_transitions WHERE run_key=?', (run_key,))}
            todo = [c for c in items if c['case_id'] not in done]
            jobs = [(rule, [(c['case_id'], c['start'], c['end'], True) for c in todo[i:i + 4]])
                    for i in range(0, len(todo), 4)]
            if parallel and jobs:
                pool = self.pool(pos, rule)
                try:
                    for out in pool.imap(_edge_job, jobs):
                        self._store_cases(run_key, rule, {c['case_id']: c for c in todo}, out)
                        self.check_stop()
                finally:
                    pool.terminate()
            elif jobs:
                ck = mt.MotionChecker(hp.HeadPositionEvaluator(
                    self.profile, self.search_settings, self.positions[pos]),
                    self.tsettings[rule])
                for _, its in jobs:
                    out = []
                    for key, s, e, keep in its:
                        t0 = time.perf_counter()
                        r = ck.check(s, e, rule, keep_samples=keep)
                        r['seconds'] = time.perf_counter() - t0
                        out.append((key, r))
                    self._store_cases(run_key, rule, {c['case_id']: c for c in todo}, out)
                    self.check_stop()
            for row in self.db.execute(
                    'SELECT case_id, status, flags, samples, min_slack, worst_u, min_pair, '
                    'bound_lb, finest_du, reproduced, endpoint_codes FROM case_transitions '
                    'WHERE run_key=?', (run_key,)):
                results[(pos, row[0])] = row[1:]
        return results

    def _store_cases(self, run_key, rule, by_id, out):
        for key, r in out:
            c = by_id[key]
            self.db.execute(
                'INSERT OR REPLACE INTO case_transitions VALUES '
                '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (run_key, key, c['kind'], c['position'], c['axis'], *c['idx'], *c['start'],
                 *c['end'], c['expected'], r['status'], self.case_reproduced(c, rule, r),
                 r['flags'], r['samples'], r['min_slack_mm'], r['min_distance_mm'],
                 r['min_pair'], r['worst_u'], r['bound_lb_mm'], r['finest_du'],
                 json.dumps(r['endpoint_codes']), json.dumps(c['source'], sort_keys=True)))
            self.store_detail(run_key, key, r)
        self.db.commit()

    def phase_regression(self):
        cases = self.regression_cases()
        kinds = Counter(c['kind'] for c in cases)
        self.log(f'Regressziós esetek: {dict(kinds)}')
        if kinds != Counter({'sliver': 14, 'tie': 73, 'g3': 8}):
            raise RuntimeError(f'Váratlan regressziós esetszám: {dict(kinds)}')
        t0, c0 = time.time(), cpu_seconds()
        summary = {}
        for rule in mt.RULES:
            first = self.eval_cases('regression', cases, rule, parallel=True)
            again = self.eval_cases('regression_repeat', cases, rule, parallel=False,
                                    reverse=True)
            diff = [k for k in first if first[k][:8] != again.get(k, (None,) * 8)[:8]]
            per_kind = defaultdict(Counter)
            for c in cases:
                row = first[(c['position'], c['case_id'])]
                per_kind[c['kind']][row[0]] += 1
                rep = row[8]
                if rep is not None:
                    per_kind[c['kind']]['reproduced' if rep else 'NOT_reproduced'] += 1
                if row[1] & mt.F_TIE:
                    per_kind[c['kind']]['flag_TIE'] += 1
            summary[rule] = {'by_kind': {k: dict(v) for k, v in per_kind.items()},
                             'determinism_mismatch': len(diff),
                             'determinism_examples': [list(k) for k in diff[:5]]}
            self.log(f'  {rule}: ' + json.dumps(summary[rule], ensure_ascii=False))
        summary['seconds'] = time.time() - t0
        summary['cpu_seconds'] = cpu_seconds() - c0
        summary['rss_mb'] = rss_mb()
        self.mark('regression', summary)
        return summary

    # -- phase: control -----------------------------------------------------------------
    def control_edges(self, position):
        st, dh, dbm = self.stored_grid(position)
        free = st == 0
        with np.errstate(invalid='ignore'):
            margin = np.fmin(dh, dbm) - hp.CLEARANCE_MM
        rng = np.random.default_rng(20261124 + sum(map(ord, position)))
        out = []
        for axis in AXES:
            if axis == 'azimuth':
                pair = free & np.roll(free, -1, axis=0)
                m = np.fmin(margin, np.roll(margin, -1, axis=0))
            elif axis == 'tilt':
                pair = np.zeros_like(free)
                pair[:, :-1, :] = free[:, :-1, :] & free[:, 1:, :]
                m = np.full(self.shape, np.nan)
                m[:, :-1, :] = np.fmin(margin[:, :-1, :], margin[:, 1:, :])
            else:
                pair = np.zeros_like(free)
                pair[:, :, :-1] = free[:, :, :-1] & free[:, :, 1:]
                m = np.full(self.shape, np.nan)
                m[:, :, :-1] = np.fmin(margin[:, :, :-1], margin[:, :, 1:])
            idx = np.argwhere(pair)
            mv = m[pair]
            pick = rng.choice(len(idx), size=min(CONTROL_PER_STRATUM, len(idx)), replace=False)
            chosen = {tuple(int(v) for v in idx[i]): 'random' for i in sorted(pick)}
            for i in np.argsort(mv, kind='stable')[:CONTROL_PER_STRATUM]:
                key = tuple(int(v) for v in idx[i])
                chosen[key] = 'smallest_margin' if key not in chosen else 'random+smallest'
            for key, stratum in sorted(chosen.items()):
                out.append((axis, key, stratum, float(np.nanmin([m[key], np.inf]))))
        return out

    def phase_control(self):
        t0, c0 = time.time(), cpu_seconds()
        for rule in mt.RULES:
            for pos in self.positions:
                step = f'control/{rule}/{pos}'
                if self.done(step):
                    continue
                run_key = self.run_key('control', rule, pos)
                edges = self.control_edges(pos)
                have = {tuple(r) for r in self.db.execute(
                    'SELECT axis, ia, it, iz FROM control_metrics WHERE run_key=?', (run_key,))}
                todo = [e for e in edges if (AXIS_CODE[e[0]], *e[1]) not in have]
                meta = {(e[0], e[1]): e for e in edges}
                items = [((axis, key), *edge_poses(self.lat, axis, *key))
                         for axis, key, _, _ in todo]
                jobs = [(rule, items[i:i + 10]) for i in range(0, len(items), 10)]
                self.log(f'  [{rule} {pos}] kontroll: {len(todo)} él')
                pool = self.pool(pos, rule) if jobs else None
                try:
                    for out in (pool.imap(_control_job, jobs) if pool else []):
                        for (axis, key), r, elb, factor in out:
                            _, _, stratum, sm = meta[(axis, key)]
                            origin = 'adaptive'
                            self.db.execute(
                                'INSERT OR REPLACE INTO grid_transitions VALUES '
                                '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                self.grid_row(run_key, axis, *key, r, origin))
                            self.store_detail(run_key, f'{axis}:{key[0]}:{key[1]}:{key[2]}', r)
                            self.db.execute(
                                'INSERT OR REPLACE INTO control_metrics VALUES (?,?,?,?,?,?,?,?,'
                                '?,?)', (run_key, AXIS_CODE[axis], *key, stratum, sm, elb,
                                         factor, r['seconds']))
                        self.db.commit()
                        self.check_stop()
                finally:
                    if pool is not None:
                        pool.terminate()
                self.mark(step, len(edges))
        summary = self.control_summary()
        summary['seconds'] = time.time() - t0
        summary['cpu_seconds'] = cpu_seconds() - c0
        summary['rss_mb'] = rss_mb()
        self.mark('control', summary)
        self.log(json.dumps(summary, indent=1, ensure_ascii=False))
        return summary

    def control_summary(self):
        out = {}
        q = ('SELECT r.rule, c.axis, c.stratum, g.status, g.samples, c.seconds, c.endpoint_lb, '
             'c.bound_factor, g.min_slack FROM control_metrics c JOIN grid_transitions g '
             'USING (run_key, axis, ia, it, iz) JOIN runs r USING (run_key)')
        agg = defaultdict(lambda: {'edges': 0, 'status': Counter(), 'samples': [],
                                   'seconds': [], 'endpoint_closed': 0, 'bound_factor_max': 0.0,
                                   'adaptive_seconds': []})
        tol = self.tol
        for rule, axis, stratum, status, samples, secs, elb, factor, _ in self.db.execute(q):
            a = agg[(rule, AXES[axis], stratum.split('+')[0])]
            a['edges'] += 1
            a['status'][mt.STATUSES[status]] += 1
            a['samples'].append(samples)
            a['seconds'].append(secs)
            closed = elb is not None and elb >= -tol
            a['endpoint_closed'] += closed
            if not closed:
                a['adaptive_seconds'].append(secs)
            if factor is not None:
                a['bound_factor_max'] = max(a['bound_factor_max'], factor)
        for (rule, axis, stratum), a in sorted(agg.items()):
            out[f'{rule}/{axis}/{stratum}'] = {
                'edges': a['edges'], 'status': dict(a['status']),
                'samples_mean': float(np.mean(a['samples'])),
                'samples_max': int(np.max(a['samples'])),
                'seconds_mean': float(np.mean(a['seconds'])),
                'endpoint_closed': a['endpoint_closed'],
                'adaptive_seconds_mean': (float(np.mean(a['adaptive_seconds']))
                                          if a['adaptive_seconds'] else None),
                'bound_factor_max': a['bound_factor_max']}
        factors = [v['bound_factor_max'] for v in out.values()]
        arc = self.tsettings[mt.JOINT_LINEAR].arc_safety
        out['_bound_factor_max_all'] = max(factors) if factors else None
        out['_bound_factor_ok'] = bool(factors) and max(factors) < arc
        return out

    # -- phase: full --------------------------------------------------------------------
    def node_pass(self, pos, rule, free, stored):
        st, dh, dbm = stored
        nodes = [tuple(int(v) for v in i) for i in np.argwhere(free)]
        slack = np.full(self.shape, np.nan)
        corners = np.full(self.shape + (8, 3), np.nan)
        ok = np.zeros(self.shape, dtype=bool)
        batch = 400
        jobs = [(self.lat, nodes[i:i + batch]) for i in range(0, len(nodes), batch)]
        pool = self.pool(pos, rule)
        rows = []
        stats = Counter()
        try:
            for out in pool.imap(_node_job, jobs):
                for ia, it, iz, motors, code, s, h, b, o, c in out:
                    sh, sb = dh[ia, it, iz], dbm[ia, it, iz]
                    diffs = [abs(x - y) for x, y in ((h, sh), (b, sb))
                             if x is not None and not np.isnan(y)]
                    diffs += [math.inf for x, y in ((h, sh), (b, sb))
                              if (x is None) != bool(np.isnan(y))]
                    mad = max(diffs) if diffs else 0.0
                    good = code == bs.VALID and mad <= NODE_TOL_MM
                    stats['nodes'] += 1
                    stats['ok' if good else 'mismatch'] += 1
                    if good:
                        slack[ia, it, iz] = s
                        corners[ia, it, iz] = c
                        ok[ia, it, iz] = True
                    rows.append((pos, ia, it, iz, state_id(self.shape, ia, it, iz),
                                 *(motors or (None, None, None)), code, s, h, b, o,
                                 int(st[ia, it, iz]), None if np.isnan(sh) else float(sh),
                                 None if np.isnan(sb) else float(sb),
                                 None if math.isinf(mad) else mad, int(good)))
                if len(rows) >= 5000:
                    self.db.executemany('INSERT OR IGNORE INTO nodes VALUES '
                                        '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', rows)
                    self.db.commit()
                    rows = []
                self.check_stop()
        finally:
            pool.terminate()
        if rows:
            self.db.executemany('INSERT OR IGNORE INTO nodes VALUES '
                                '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', rows)
            self.db.commit()
        return slack, corners, ok, stats

    def phase_full(self, rule=mt.JOINT_LINEAR):
        if not self.done('regression') or not self.done('control'):
            raise RuntimeError('A teljes rács csak sikeres regresszió és kontroll után indul.')
        reg = json.loads(self.db.execute("SELECT value FROM progress WHERE step='regression'")
                         .fetchone()[0])
        ctl = json.loads(self.db.execute("SELECT value FROM progress WHERE step='control'")
                         .fetchone()[0])
        if not ctl.get('_bound_factor_ok'):
            raise RuntimeError('A korlát ívtényezője a kontrollmintán nem teljesült.')
        if any(reg[r]['determinism_mismatch'] for r in mt.RULES):
            raise RuntimeError('A regresszió nem determinisztikus.')
        positions = self.args.positions or list(self.positions)
        arc = self.tsettings[rule].arc_safety
        for pos in positions:
            step = f'full/{rule}/{pos}'
            if self.done(step):
                self.log(f'  [{pos}] kész (checkpoint)')
                continue
            run_key = self.run_key('full', rule, pos)
            t0, c0 = time.time(), cpu_seconds()
            stored = self.stored_grid(pos)
            free = stored[0] == 0
            self.log(f'  [{pos}] csomópontok: {int(free.sum())} FREE állapot újraszámolása')
            slack, corners, ok, nstats = self.node_pass(pos, rule, free, stored)
            t_nodes = time.time() - t0
            have = set()
            for a, ia, it, iz in self.db.execute(
                    'SELECT axis, ia, it, iz FROM grid_transitions WHERE run_key=?', (run_key,)):
                have.add((a, ia, it, iz))
            adaptive, screened = [], Counter()
            for axis in AXES:
                ac = AXIS_CODE[axis]
                if axis == 'azimuth':
                    sl1, cr1, ok1, f1 = (np.roll(x, -1, axis=0) for x in (slack, corners, ok, free))
                    sl0, cr0, ok0, f0 = slack, corners, ok, free
                elif axis == 'tilt':
                    sl0, cr0, ok0, f0 = (x[:, :-1] for x in (slack, corners, ok, free))
                    sl1, cr1, ok1, f1 = (x[:, 1:] for x in (slack, corners, ok, free))
                else:
                    sl0, cr0, ok0, f0 = (x[:, :, :-1] for x in (slack, corners, ok, free))
                    sl1, cr1, ok1, f1 = (x[:, :, 1:] for x in (slack, corners, ok, free))
                pair = f0 & f1
                both_ok = pair & ok0 & ok1
                with np.errstate(invalid='ignore'):
                    lb, closed, _ = screen_edges(sl0, sl1, cr0, cr1, arc, self.tol)
                closed = closed & both_ok
                idx_closed = np.argwhere(closed)
                rows = []
                for ia, it, iz in idx_closed:
                    key = (ac, int(ia), int(it), int(iz))
                    screened['closed'] += 1
                    if key in have:
                        continue
                    s0, s1 = float(sl0[ia, it, iz]), float(sl1[ia, it, iz])
                    lo_end = 1.0 if s1 < s0 else 0.0
                    flags = mt.F_TIE if min(abs(s0), abs(s1)) <= self.tol else 0
                    r = {'status': mt.NO_DETECTED_VIOLATION, 'flags': flags, 'samples': 2,
                         'min_slack_mm': min(s0, s1), 'min_distance_mm': None,
                         'min_pair': None, 'worst_u': lo_end,
                         'bound_lb_mm': float(lb[ia, it, iz]), 'finest_du': 1.0}
                    rows.append(self.grid_row(run_key, axis, int(ia), int(it), int(iz), r,
                                              'endpoint_bound'))
                    if len(rows) >= 20000:
                        self.db.executemany('INSERT OR IGNORE INTO grid_transitions VALUES '
                                            '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', rows)
                        self.db.commit()
                        rows = []
                        self.check_stop()
                if rows:
                    self.db.executemany('INSERT OR IGNORE INTO grid_transitions VALUES '
                                        '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', rows)
                    self.db.commit()
                for ia, it, iz in np.argwhere(pair & ~closed):
                    key = (ac, int(ia), int(it), int(iz))
                    screened['adaptive'] += 1
                    screened['endpoint_mismatch'] += int(not both_ok[ia, it, iz])
                    if key not in have:
                        adaptive.append((axis, int(ia), int(it), int(iz),
                                         bool(both_ok[ia, it, iz])))
                screened[f'pairs_{axis}'] = int(pair.sum())
            del corners
            self.log(f'  [{pos}] végpontkorlát lezárt: {screened["closed"]}, adaptív: '
                     f'{screened["adaptive"]} (ebből hátra: {len(adaptive)})')
            mismatch = {(a, ia, it, iz) for a, ia, it, iz, good in adaptive if not good}
            items = [((a, ia, it, iz), *edge_poses(self.lat, a, ia, it, iz), True)
                     for a, ia, it, iz, _ in adaptive]
            # keep samples only for non-NDV results (decided after the check): ask for them
            jobs = [(rule, items[i:i + 25]) for i in range(0, len(items), 25)]
            pool = self.pool(pos, rule) if jobs else None
            n_done, t_ad = 0, time.time()
            try:
                for out in (pool.imap(_edge_job, jobs) if pool else []):
                    for (axis, ia, it, iz), r in out:
                        if (axis, ia, it, iz) in mismatch:
                            r['flags'] |= mt.F_ENDPOINT_MISMATCH
                            if r['status'] == mt.NO_DETECTED_VIOLATION:
                                r['status'] = mt.UNRESOLVED
                        self.db.execute('INSERT OR REPLACE INTO grid_transitions VALUES '
                                        '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                        self.grid_row(run_key, axis, ia, it, iz, r, 'adaptive'))
                        if r['status'] == mt.NO_DETECTED_VIOLATION:
                            r.pop('sample_rows', None)
                        self.store_detail(run_key, f'{axis}:{ia}:{it}:{iz}', r)
                    self.db.commit()
                    n_done += len(out)
                    if n_done % 2000 < 25:
                        rate = n_done / max(1e-9, time.time() - t_ad)
                        self.log(f'    [{pos}] adaptív {n_done}/{len(items)} '
                                 f'({rate:.1f} él/s, hátra ~{(len(items) - n_done) / max(rate, 1e-9) / 60:.1f} perc)')
                    self.check_stop()
            finally:
                if pool is not None:
                    pool.terminate()
            secs = time.time() - t0
            info = {'nodes': dict(nstats), 'screen': dict(screened), 'seconds': secs,
                    'node_seconds': t_nodes, 'cpu_seconds': cpu_seconds() - c0,
                    'rss_mb': rss_mb()}
            self.mark(step, info)
            self.log(f'  [{pos}] kész: {secs:.0f} s ' + json.dumps(info))
        return True

    # -- phase: kinematic interior check ------------------------------------------------
    def kinematic_candidates(self, pos, rule):
        """FREE–FREE edges whose interior may leave the actuator / mechanical limits.

        POSE_LINEAR: endpoint actuator margin < KIN_MARGIN_MM (the actuator value of a
        pose-linear edge departs from its chord by ≤ ~0.13 mm, see the report).
        JOINT_LINEAR: actuators are convex combinations of the ends (cannot leave the
        travel); only edges with an end at ≥ KIN_TILT_DEG are checked (30° tilt limit).
        """
        margin = np.full(self.shape, np.inf)
        tilt_hi = np.zeros(self.shape, dtype=bool)
        lo, hi = self.evaluator(pos).machine.bed.actuator_limits
        for ia, it, iz, a, b, c in self.db.execute(
                'SELECT ia, it, iz, z1, z2, z3 FROM nodes WHERE position=? AND ok=1', (pos,)):
            margin[ia, it, iz] = min(a - lo, b - lo, c - lo, hi - a, hi - b, hi - c)
            tilt_hi[ia, it, iz] = self.lat.t0 + it * self.lat.dt >= KIN_TILT_DEG - 1e-9
        out = []
        fin = np.isfinite(margin)
        for axis in AXES:
            if axis == 'azimuth':
                m = np.minimum(margin, np.roll(margin, -1, axis=0))
                t = tilt_hi | np.roll(tilt_hi, -1, axis=0)
                ok = fin & np.roll(fin, -1, axis=0)
            elif axis == 'tilt':
                m = np.full(self.shape, np.inf)
                t = np.zeros(self.shape, dtype=bool)
                ok = np.zeros(self.shape, dtype=bool)
                m[:, :-1] = np.minimum(margin[:, :-1], margin[:, 1:])
                t[:, :-1] = tilt_hi[:, :-1] | tilt_hi[:, 1:]
                ok[:, :-1] = fin[:, :-1] & fin[:, 1:]
            else:
                m = np.full(self.shape, np.inf)
                t = np.zeros(self.shape, dtype=bool)
                ok = np.zeros(self.shape, dtype=bool)
                m[:, :, :-1] = np.minimum(margin[:, :, :-1], margin[:, :, 1:])
                t[:, :, :-1] = tilt_hi[:, :, :-1] | tilt_hi[:, :, 1:]
                ok[:, :, :-1] = fin[:, :, :-1] & fin[:, :, 1:]
            sel = ok & ((m < KIN_MARGIN_MM) if rule == mt.POSE_LINEAR else t)
            for idx in np.argwhere(sel):
                out.append((axis, *(int(v) for v in idx), float(m[tuple(idx)]), 'candidate'))
            if rule == mt.POSE_LINEAR:       # control: random edges above the threshold
                rest = np.argwhere(ok & ~sel)
                rng = np.random.default_rng(20261125 + AXIS_CODE[axis] + sum(map(ord, pos)))
                for i in rng.choice(len(rest), size=min(KIN_CONTROL, len(rest)), replace=False):
                    idx = rest[i]
                    out.append((axis, *(int(v) for v in idx), float(m[tuple(idx)]), 'control'))
        return out

    def phase_kinematic(self):
        if not all(self.done(f'full/{r}/{p}') for r in mt.RULES for p in self.positions):
            raise RuntimeError('A kinematikai ellenőrzés a teljes futások után indul.')
        t0, c0 = time.time(), cpu_seconds()
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', ('kinematic_settings', json.dumps(
            {'margin_mm': KIN_MARGIN_MM, 'tilt_deg': KIN_TILT_DEG, 'points': KIN_POINTS,
             'control_per_axis_position': KIN_CONTROL, 'curvature_safety': 2.0})))
        self.db.commit()
        for rule in mt.RULES:
            for pos in self.positions:
                step = f'kinematic/{rule}/{pos}'
                if self.done(step):
                    continue
                run_key = self.run_key('full', rule, pos)
                cands = self.kinematic_candidates(pos, rule)
                have = {tuple(r) for r in self.db.execute(
                    'SELECT axis, ia, it, iz FROM kinematic_checks WHERE run_key=?', (run_key,))}
                todo = [c for c in cands if (AXIS_CODE[c[0]], *c[1:4]) not in have]
                kind = {(AXIS_CODE[c[0]], *c[1:4]): (c[4], c[5]) for c in cands}
                items = [((AXIS_CODE[a], ia, it, iz), *edge_poses(self.lat, a, ia, it, iz))
                         for a, ia, it, iz, _, _ in todo]
                jobs = [(rule, items[i:i + 50]) for i in range(0, len(items), 50)]
                self.log(f'  [{rule} {pos}] kinematikai belsőpont-ellenőrzés: {len(todo)} él '
                         f'({sum(1 for c in todo if c[5] == "candidate")} jelölt)')
                pool = self.pool(pos, rule) if jobs else None
                try:
                    for out in (pool.imap(_kin_job, jobs) if pool else []):
                        for key, r in out:
                            self._store_kinematic(run_key, key, r, *kind[key])
                        self.db.commit()
                        self.check_stop()
                finally:
                    if pool is not None:
                        pool.terminate()
                self.mark(step, len(cands))
        summary = self.kinematic_summary()
        summary['seconds'] = time.time() - t0
        summary['cpu_seconds'] = cpu_seconds() - c0
        self.mark('kinematic', summary)
        self.log(json.dumps(summary, indent=1))
        return summary

    def _store_kinematic(self, run_key, key, r, endpoint_margin, stratum):
        ax, ia, it, iz = key
        prev = self.db.execute('SELECT status, flags FROM grid_transitions WHERE run_key=? AND '
                               'axis=? AND ia=? AND it=? AND iz=?', (run_key, *key)).fetchone()
        st, fl = prev
        new_st, new_fl = st, fl
        if r['invalid']:
            new_fl |= mt.F_ACTUATOR
            verdict = mt.ACTUATOR_LIMIT
        elif r['lower_bound_mm'] < 0:
            new_fl |= mt.F_UNBOUNDED
            verdict = mt.UNRESOLVED
        else:
            verdict = 'KINEMATIC_OK'
        if verdict != 'KINEMATIC_OK' and \
                SEVERITY[verdict] > SEVERITY[mt.STATUSES[st]]:
            new_st = mt.STATUS_CODE[verdict]
        if (new_st, new_fl) != (st, fl):
            self.db.execute('UPDATE grid_transitions SET status=?, flags=? WHERE run_key=? AND '
                            'axis=? AND ia=? AND it=? AND iz=?', (new_st, new_fl, run_key, *key))
        self.db.execute(
            'INSERT OR REPLACE INTO kinematic_checks VALUES '
            '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (run_key, ax, ia, it, iz, stratum, endpoint_margin, r['points'], r['invalid'],
             r['first_invalid_u'], r['min_margin_mm'], r['u_min'], r['curvature_mm'],
             r['lower_bound_mm'], r['max_chord_dev_mm'], verdict, st, fl, new_st,
             r['reason'][:200]))

    def kinematic_summary(self):
        out = {}
        for rule, stratum, verdict, n, mn, dev, curv in self.db.execute(
                'SELECT r.rule, k.stratum, k.verdict, COUNT(*), MIN(k.min_margin), '
                'MAX(k.max_chord_dev), MAX(k.curvature) FROM kinematic_checks k '
                'JOIN runs r USING (run_key) GROUP BY 1, 2, 3'):
            out[f'{rule}/{stratum}/{verdict}'] = {'edges': n, 'min_margin_mm': mn,
                                                  'max_chord_dev_mm': dev,
                                                  'max_curvature_mm': curv}
        changed = self.db.execute('SELECT r.rule, COUNT(*) FROM kinematic_checks k JOIN runs r '
                                  'USING (run_key) WHERE k.prev_status != k.new_status '
                                  'GROUP BY 1').fetchall()
        out['status_changed'] = dict(changed)
        return out

    # -- phase: certify (separate geometry / actuator / mechanics / interpolation results) ---
    def phase_certify(self):
        """Per-edge certificates; full NO_DETECTED_VIOLATION only if all four are OK.

        Kinematics of a move does not depend on the plate height: IK actuators are
        F(azimuth, tilt) + Z (checked, slope 1, residual ≤ 2e-11 mm) and the plate
        orientation / telescope radii are invariant under a common actuator shift. So
        every azimuth / tilt edge shape is profiled once (CERT_N intervals) per rule and
        the profile is applied to the edge at every Z with the stored end motors.
        """
        if not self.done('kinematic'):
            raise RuntimeError('Előbb a kinematic fázis (mintavételes keresztellenőrzés).')
        t0, c0 = time.time(), cpu_seconds()
        self._ensure_cert_schema()
        lat = self.lat
        for rule in mt.RULES:
            if self.done(f'profiles/{rule}'):
                continue
            items = [(rule, axis, ia, it) for axis in ('azimuth', 'tilt')
                     for ia in range(lat.na) for it in range(lat.nt - (axis == 'tilt'))]
            jobs = [(lat, items[i:i + 40]) for i in range(0, len(items), 40)]
            self.log(f'  [{rule}] élprofilok: {len(items)} (azimut/dőlés × ia × it), '
                     f'{CERT_N} intervallum')
            pool = self.pool('C', rule)
            try:
                for out in pool.imap(_profile_job, jobs):
                    self.db.executemany('INSERT OR REPLACE INTO edge_profiles VALUES '
                                        '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', out)
                    self.db.commit()
                    self.check_stop()
            finally:
                pool.terminate()
            self.mark(f'profiles/{rule}', len(items))
        summary = {}
        for rule in mt.RULES:
            for pos in self.positions:
                step = f'certify/{rule}/{pos}'
                if self.done(step):
                    summary[step] = json.loads(self.db.execute(
                        'SELECT value FROM progress WHERE step=?', (step,)).fetchone()[0])
                    continue
                summary[step] = self._certify_run(rule, pos)
                self.mark(step, summary[step])
                self.log(f'  [{rule} {pos}] ' + json.dumps(summary[step]))
        out = {'runs': summary, 'seconds': time.time() - t0, 'cpu_seconds': cpu_seconds() - c0}
        self.mark('certify', out)
        return out

    def _ensure_cert_schema(self):
        cols = {r[1] for r in self.db.execute('PRAGMA table_info(grid_transitions)')}
        for c in ('geo_status', 'geo_flags'):
            if c not in cols:
                self.db.execute(f'ALTER TABLE grid_transitions ADD COLUMN {c} INTEGER')
        self.db.executescript(CERT_SCHEMA)
        rows = [('flag', bit, name) for name, bit in CERT_FLAGS.items()]
        self.db.executemany('INSERT OR REPLACE INTO codes VALUES (?,?,?)', rows)
        self.db.executemany('INSERT OR REPLACE INTO certificate_basis VALUES (?,?,?,?)',
                            CERT_BASIS)
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', ('certify_settings', json.dumps(
            {'profile_intervals': CERT_N, 'curvature_safety': 2.0, 'flags': CERT_FLAGS,
             'rule': 'NO_DETECTED_VIOLATION only if GEOMETRY_OK ∧ ACTUATOR_OK ∧ MECHANICS_OK '
                     '∧ INTERPOLATION_CHECKED; otherwise a violation status or UNRESOLVED '
                     '(+KINEMATIC_UNCHECKED when actuator / mechanics are not proven)'})))
        self.db.commit()

    def _certify_run(self, rule, pos):
        run_key = self.run_key('full', rule, pos)
        q = self.db.execute
        # geometric status = the status before any kinematic change (idempotent)
        q('UPDATE grid_transitions SET geo_status=status, geo_flags=flags '
          'WHERE run_key=? AND geo_status IS NULL', (run_key,))
        for ax, ia, it, iz, ps, pf in q('SELECT axis, ia, it, iz, prev_status, prev_flags FROM '
                                        'kinematic_checks WHERE run_key=?', (run_key,)).fetchall():
            q('UPDATE grid_transitions SET geo_status=?, geo_flags=? WHERE run_key=? AND axis=? '
              'AND ia=? AND it=? AND iz=?', (ps, pf, run_key, ax, ia, it, iz))
        self.db.commit()
        lo, hi = self.evaluator(pos).machine.bed.actuator_limits
        shape = self.shape
        M = np.full(shape + (3,), np.nan)
        for ia, it, iz, a, b, c in q('SELECT ia, it, iz, z1, z2, z3 FROM nodes WHERE position=? '
                                     'AND ok=1', (pos,)):
            M[ia, it, iz] = (a, b, c)
        prof = {}
        for row in q('SELECT * FROM edge_profiles WHERE rule=?', (rule,)):
            prof[(row[1], row[2], row[3])] = row
        stats = Counter()
        updates, findings = [], []
        tol = self.tol
        for ax_code, ia, it, iz, gs, gf, bl in q(
                'SELECT axis, ia, it, iz, geo_status, geo_flags, bound_lb FROM grid_transitions '
                'WHERE run_key=?', (run_key,)).fetchall():
            axis = AXES[ax_code]
            nb = neighbour(shape, axis, ia, it, iz)
            S, E = M[ia, it, iz], M[nb]
            flags = gf & ~(sum(CERT_FLAGS.values()))
            gstat = mt.STATUSES[gs]
            # geometry
            geo_ok = bl is not None and bl >= -tol and not (gf & (mt.F_CLEARANCE |
                                                                     mt.F_INTERSECTION))
            if geo_ok:
                flags |= CERT_FLAGS['GEOMETRY_OK']
            act, mech, interp = None, None, None          # True ok / False violated / None
            find = None
            if np.isnan(S).any() or np.isnan(E).any():
                interp = None
            elif axis == 'z':
                act, mech, interp = True, True, True
            else:
                p = prof.get((axis, ia, it))
                if p is None:
                    interp = None
                else:
                    (_, _, _, _, valid, first_bad, reason, d0, d1, d2, D0, D1, D2, u0, u1, u2,
                     U0, U1, U2, e0, e1, e2, mech_lb, _) = p
                    Dmin, Dmax = np.array([d0, d1, d2]), np.array([D0, D1, D2])
                    e = np.array([e0, e1, e2])
                    # separability: stored end motors = profile F + one common shift
                    info = json.loads(reason)
                    end_ok = info.get('F0') is not None and info.get('F1') is not None
                    if end_ok:
                        c0 = S - np.array(info['F0'])
                        c1 = E - np.array(info['F1'])
                        end_ok = (np.ptp(c0) <= 1e-6 and np.ptp(c1) <= 1e-6
                                  and abs(c0.mean() - c1.mean()) <= 1e-6)
                    if not end_ok:
                        stats['separability_mismatch'] += 1
                    interp = end_ok
                    if not valid:
                        mech = False
                    elif mech_lb is not None and mech_lb > 0:
                        mech = True
                    if rule == mt.JOINT_LINEAR:
                        act = True                          # convex combination of the ends
                    elif end_ok and valid:
                        low, up = S + Dmin, S + Dmax
                        if (low < lo - 1e-9).any() or (up > hi + 1e-9).any():
                            act = False
                            k = int(np.argmin(np.minimum(low - lo, hi - up)))
                            below = (low[k] - lo) < (hi - up[k])
                            find = (k + 1, [u0, u1, u2][k] if below else [U0, U1, U2][k],
                                    float(low[k] if below else up[k]), lo if below else hi)
                        elif ((low - e) >= lo).all() and ((up + e) <= hi).all():
                            act = True
            for ok, bit in ((act, 'ACTUATOR_OK'), (mech, 'MECHANICS_OK'),
                            (interp, 'INTERPOLATION_CHECKED')):
                if ok:
                    flags |= CERT_FLAGS[bit]
            if act is False or mech is False:
                flags |= mt.F_ACTUATOR
            if act is None or mech is None:
                flags |= CERT_FLAGS['KINEMATIC_UNCHECKED']
            all_ok = geo_ok and act and mech and interp
            if act is False or mech is False:
                kin_status = mt.ACTUATOR_LIMIT
            elif all_ok:
                kin_status = mt.NO_DETECTED_VIOLATION
            else:
                kin_status = mt.UNRESOLVED
            status = gstat if SEVERITY[gstat] >= SEVERITY[kin_status] else kin_status
            if gstat == mt.NO_DETECTED_VIOLATION and not all_ok and \
                    SEVERITY[kin_status] <= SEVERITY[mt.UNRESOLVED]:
                status = mt.UNRESOLVED
            stats[f'status_{status}'] += 1
            stats['geometry_ok'] += bool(geo_ok)
            stats['actuator_ok'] += bool(act)
            stats['actuator_violated'] += act is False
            stats['actuator_unknown'] += act is None
            stats['mechanics_ok'] += bool(mech)
            stats['mechanics_violated'] += mech is False
            stats['mechanics_unknown'] += mech is None
            stats['interpolation_checked'] += bool(interp)
            stats['fully_checked'] += bool(all_ok)
            updates.append((mt.STATUS_CODE[status], flags, run_key, ax_code, ia, it, iz))
            if find is not None:
                a0, t0, z0 = self.lat.value(ia, it, iz)
                (a1, t1, z1) = edge_poses(self.lat, axis, ia, it, iz)[1]
                findings.append((rule, pos, axis, ia, it, iz, a0, t0, z0, a1, t1, z1,
                                 find[0], find[1], find[2], find[3], find[2] - find[3],
                                 json.dumps([float(v) for v in S]),
                                 json.dumps([float(v) for v in E])))
            if len(updates) >= 50000:
                self.db.executemany('UPDATE grid_transitions SET status=?, flags=? WHERE '
                                    'run_key=? AND axis=? AND ia=? AND it=? AND iz=?', updates)
                self.db.commit()
                updates = []
        if updates:
            self.db.executemany('UPDATE grid_transitions SET status=?, flags=? WHERE run_key=? '
                                'AND axis=? AND ia=? AND it=? AND iz=?', updates)
        q('DELETE FROM kinematic_findings WHERE rule=? AND position=?', (rule, pos))
        self.db.executemany('INSERT INTO kinematic_findings VALUES '
                            '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', findings)
        self.db.commit()
        stats['kinematic_findings'] = len(findings)
        return dict(stats)

    # -- phase: report ------------------------------------------------------------------
    def phase_report(self):
        q = self.db.execute
        out = {'run_id': self.run_id, 'qualification': QUALIFICATION,
               'output': str(self.out),
               'progress': {k: json.loads(v) for k, v in q('SELECT step, value FROM progress')},
               'input_audit': json.loads((q("SELECT value FROM meta WHERE key='input_audit'")
                                          .fetchone() or ['null'])[0])}
        runs = {r[0]: r[1:] for r in q('SELECT run_key, campaign, rule, position, config_id '
                                       'FROM runs')}
        out['runs'] = {k: {'campaign': v[0], 'rule': v[1], 'position': v[2], 'config_id': v[3]}
                       for k, v in runs.items()}
        stat = defaultdict(Counter)
        for rk, status, n, ms in q('SELECT run_key, status, COUNT(*), MIN(min_slack) FROM '
                                   'grid_transitions GROUP BY run_key, status'):
            camp, rule, pos, _ = runs[rk]
            stat[f'{camp}/{rule}/{pos}'][mt.STATUSES[status]] = n
        out['grid_status'] = {k: dict(v) for k, v in stat.items()}
        full = defaultdict(lambda: defaultdict(dict))
        for rk, axis, status, n, mn, smp, orig in q(
                'SELECT run_key, axis, status, COUNT(*), MIN(min_slack), SUM(samples), '
                'SUM(origin=0) FROM grid_transitions GROUP BY run_key, axis, status'):
            camp, rule, pos, _ = runs[rk]
            if camp != 'full':
                continue
            full[pos][AXES[axis]][mt.STATUSES[status]] = {
                'edges': n, 'min_slack_mm': mn, 'samples': smp, 'endpoint_bound': orig}
        out['full_by_axis'] = {p: {a: dict(s) for a, s in v.items()} for p, v in full.items()}
        flags = Counter()
        for rk, f, n in q('SELECT run_key, flags, COUNT(*) FROM grid_transitions WHERE flags>0 '
                          'GROUP BY run_key, flags'):
            if runs[rk][0] != 'full':
                continue
            for name, bit in mt.FLAGS.items():
                if f & bit:
                    flags[name] += n
        out['full_flags'] = dict(flags)
        worst = []
        for row in q('SELECT position, rule, axis, ia, it, iz, a0, t0, z0, status, flags, '
                     'samples, min_slack, min_distance, min_pair, worst_u, bound_lb, finest_du, '
                     'origin, campaign FROM v_grid_transitions WHERE status != '
                     "'NO_DETECTED_VIOLATION' ORDER BY campaign, position, axis, ia, it, iz"):
            worst.append(row)
        cols = ['position', 'rule', 'axis', 'ia', 'it', 'iz', 'azimuth_deg', 'tilt_deg',
                'plate_z_mm', 'status', 'flags', 'samples', 'min_slack_mm', 'min_distance_mm',
                'min_pair', 'worst_u', 'bound_lb_mm', 'finest_du', 'origin', 'campaign']
        with (self.out / 'nonfree_transitions.csv').open('w', newline='', encoding='utf-8') as h:
            w = csv.writer(h)
            w.writerow(cols)
            w.writerows(worst)
        out['nonfree_transitions_csv_rows'] = len(worst)
        cases = defaultdict(Counter)
        for rk, kind, status, rep, n in q(
                'SELECT run_key, kind, status, reproduced, COUNT(*) FROM case_transitions '
                'GROUP BY run_key, kind, status, reproduced'):
            camp, rule, _, _ = runs[rk]
            cases[f'{camp}/{rule}/{kind}'][f'{status}|reproduced={rep}'] += n
        out['cases'] = {k: dict(v) for k, v in cases.items()}
        rows = []
        for row in q('SELECT r.campaign, r.rule, c.case_id, c.status, c.reproduced, c.flags, '
                     'c.samples, c.min_slack, c.min_pair, c.worst_u, c.endpoint_codes, '
                     'c.expected FROM case_transitions c JOIN runs r USING (run_key) '
                     "WHERE c.kind IN ('sliver','g3') AND r.campaign='regression' "
                     'ORDER BY c.case_id, r.rule'):
            rows.append(row)
        out['sliver_and_g3_cases'] = rows
        out['db_bytes'] = (self.out / 'transitions.sqlite').stat().st_size
        out['validation_db_unchanged'] = self.validation_unchanged()
        (self.out / 'transition_summary.json').write_text(
            json.dumps(out, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
        self.log(json.dumps({k: out[k] for k in ('grid_status', 'full_flags', 'cases',
                                                 'validation_db_unchanged')},
                            indent=1, ensure_ascii=False))
        return out

    def validation_unchanged(self):
        row = self.db.execute("SELECT value FROM meta WHERE key='input_audit'").fetchone()
        if row is None:
            return None
        files = json.loads(row[0])['inputs']['files']
        return {name: file_sha256(VALIDATION_DIR / name) == f['sha256']
                for name, f in files.items()}


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--phase', required=True,
                    choices=('verify', 'regression', 'control', 'full', 'kinematic', 'certify',
                             'report'))
    ap.add_argument('--processes', type=int, default=4)
    ap.add_argument('--positions', nargs='*', default=None)
    ap.add_argument('--rule', choices=mt.RULES, default=mt.JOINT_LINEAR,
                    help='full phase: interpolation rule (default: executed JOINT_LINEAR)')
    args = ap.parse_args()
    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    study = Study(args)
    t0, c0 = time.time(), cpu_seconds()
    try:
        if args.phase != 'verify' and study.db.execute(
                "SELECT 1 FROM meta WHERE key='input_audit'").fetchone() is None:
            study.phase_verify()
        if args.phase == 'full':
            result = study.phase_full(args.rule)
        else:
            result = getattr(study, f'phase_{args.phase}')()
    except Interrupted:
        study.add_meta_number(f'wall_s/{args.phase}', time.time() - t0)
        study.add_meta_number(f'cpu_s/{args.phase}', cpu_seconds() - c0)
        print('Megszakítva; az eddigi eredmények mentve, újraindítással folytatható.')
        return 130
    study.add_meta_number(f'wall_s/{args.phase}', time.time() - t0)
    study.add_meta_number(f'cpu_s/{args.phase}', cpu_seconds() - c0)
    print(f'Kész: {args.phase} – {time.time() - t0:.0f} s, run {study.run_id}, '
          f'rss {rss_mb()} MB, kimenet {study.out}')
    return 0 if result is not None else 1


if __name__ == '__main__':
    sys.exit(main())
