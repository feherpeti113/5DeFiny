#!/usr/bin/env python3
"""TASK-02.7.6A.1 – proven geometric bound (GEOM_BOUND_V2) and re-qualification.

Phases (in this order; each refuses to start before the previous one passed):

  verify      inputs read-only, SHA-256 against the recorded baseline, identity,
              codebook v2 extends v1, old .fxcb readable
  math   (A)  interval enclosure contains the float FK, speed bound ≥ every
              measured step speed, special states, separation ≤ exact distance
  known  (B)  95 regression cases × 2 rules, 13 POSE actuator pockets (JOINT: none)
  unresolved (C)  the 165 + 166 UNRESOLVED transitions, one record each
  control (D) random / near-boundary / non-monotonic edges, both rules
  profiles    certified speed / actuator / telescope profile of every edge shape
  full   (E)  every FREE–FREE edge: endpoint re-qualification from the stored node
              data where the V2 bound closes, otherwise a fresh adaptive V2 check
  store       transitions_v2.fxcb (LOG-CODE-01 format, codebook v2)
  report      requalification_summary.json

The old transitions.sqlite / transitions.fxcb / validation.sqlite are opened
read-only and never written. Machine qualification stays NOT_QUALIFIED.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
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
    from core.machine import motion_bound as mb                     # noqa: E402
    from core.logcode import codebook as cbk                        # noqa: E402
    from core.logcode import blockstore as bsf                      # noqa: E402
finally:
    sys.path[:] = _SAVED
if SOURCE not in Path(core.__file__).resolve().parents:
    raise ImportError(f'A core csomag nem az aktív forrásból jött: {core.__file__}')


def _load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / f'{name}.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


old = _load_script('task_02_07_06a_transitions')       # helpers only (no Study is created)
lc = _load_script('log_code_01')

FP = old.FP
OLD_RUN = 'mtrun-df53c9ed31c06f63cb9e'
OLD_DIR = ROOT / 'headless_results' / 'task_02_07_06a' / FP / OLD_RUN
OLD_DB = OLD_DIR / 'transitions.sqlite'
OLD_FXCB = ROOT / 'headless_results' / 'log_code_01' / OLD_RUN / 'transitions.fxcb'
BASELINE = ROOT / 'headless_results' / 'task_02_07_06a_1' / 'baseline_sha256.txt'
OUT_ROOT = ROOT / 'headless_results' / 'task_02_07_06a_1' / FP
STUDY_VERSION = '1'
QUALIFICATION = 'NOT_QUALIFIED'
AXES = old.AXES
AXIS_CODE = old.AXIS_CODE
CERT = old.CERT_FLAGS
CERT_ALL = sum(CERT.values())
KIN_BITS = CERT['ACTUATOR_OK'] | CERT['MECHANICS_OK'] | CERT['INTERPOLATION_CHECKED']
SEVERITY = {mt.NO_DETECTED_VIOLATION: 0, mt.UNRESOLVED: 1, mt.CLEARANCE_VIOLATION: 2,
            mt.ACTUATOR_LIMIT: 3, mt.INTERSECTION: 4}
GEO_METHODS = {'NONE': 0, 'ENDPOINT_SPEED_V2': 1, 'ADAPTIVE_SPEED_V2': 2,
               'ADAPTIVE_SEPARATION_V2': 3, 'SAMPLE_VIOLATION': 4}
REASONS = {'NONE': 0, 'BOUND_NOT_CLOSED_AT_MIN_DU': 1, 'SAMPLE_BUDGET': 2,
           'ENDPOINT_MISMATCH': 3, 'UNKNOWN_PART': 4, 'BOUND_ERROR': 5,
           'KINEMATIC_UNCHECKED': 6, 'ENDPOINT_UNDEFINED': 7, 'VIOLATION': 8}
STRATA = {'random': 0, 'near_boundary': 1, 'nonmonotonic': 2, 'separation': 3}
CONTROL_N = 12                 # per rule × position × axis × stratum
MATH_STATES = 3000
MATH_EDGES = 240
ACT_MARGIN_MM = 1e-9           # interval actuator check: ok if ≥ limit + this
STOP = {'flag': False}

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS progress (step TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS codes (kind TEXT, code INTEGER, name TEXT, PRIMARY KEY (kind, code));
CREATE TABLE IF NOT EXISTS runs (
    run_key INTEGER PRIMARY KEY, rule TEXT, position TEXT, head_x REAL, head_y REAL,
    old_config_id TEXT, config_id TEXT);
CREATE TABLE IF NOT EXISTS math_checks (
    name TEXT PRIMARY KEY, passed INTEGER, value REAL, detail TEXT);
CREATE TABLE IF NOT EXISTS shapes (
    rule TEXT, axis TEXT, ia INTEGER, it INTEGER, ok INTEGER, error TEXT,
    pieces INTEGER, travel_mm REAL, v_max REAL, chord_mm REAL, travel_over_chord REAL,
    polyline_factor REAL, m_lo1 REAL, m_lo2 REAL, m_lo3 REAL, m_hi1 REAL, m_hi2 REAL,
    m_hi3 REAL, u_lo1 REAL, u_lo2 REAL, u_lo3 REAL, radius_lo REAL, f0 TEXT, dm TEXT,
    seconds REAL, PRIMARY KEY (rule, axis, ia, it)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS edge_results (
    run_key INTEGER, axis INTEGER, ia INTEGER, it INTEGER, iz INTEGER, origin TEXT,
    status INTEGER, flags INTEGER, geo_status INTEGER, geo_flags INTEGER, geo_method INTEGER,
    reason INTEGER, samples INTEGER, min_slack REAL, min_distance REAL, min_pair INTEGER,
    worst_u REAL, worst_motors TEXT, worst_pose TEXT, bound_lb REAL, min_interval_lb REAL,
    intervals INTEGER, intervals_unbounded INTEGER, finest_du REAL,
    separation_intervals INTEGER, travel_mm REAL, kin TEXT, seconds REAL,
    PRIMARY KEY (run_key, axis, ia, it, iz)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS samples (
    tkey TEXT, campaign TEXT, u REAL, code INTEGER, z1 REAL, z2 REAL, z3 REAL,
    azimuth REAL, tilt REAL, plate_z REAL, slack REAL, d_head REAL, d_beam REAL,
    d_other REAL, pair INTEGER, reason TEXT, PRIMARY KEY (tkey, campaign, u)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS case_results (
    case_id TEXT, rule TEXT, kind TEXT, position TEXT, axis TEXT, ia INTEGER, it INTEGER,
    iz INTEGER, expected TEXT, old_status TEXT, status TEXT, geo_status TEXT, reproduced INTEGER,
    flags INTEGER, samples INTEGER, min_slack REAL, bound_lb REAL, separation_intervals INTEGER,
    kin TEXT, PRIMARY KEY (case_id, rule));
CREATE TABLE IF NOT EXISTS pocket_regression (
    rule TEXT, position TEXT, axis TEXT, ia INTEGER, it INTEGER, iz INTEGER,
    actuator INTEGER, old_u REAL, old_value REAL, interval_lo REAL, interval_hi REAL,
    piece_u0 REAL, piece_u1 REAL, sample_code INTEGER, sample_value REAL,
    joint_interval_lo REAL, joint_sample_code INTEGER, v2_status TEXT, v2_geo_status TEXT,
    v2_flags INTEGER, joint_v2_status TEXT, ok INTEGER,
    PRIMARY KEY (rule, position, axis, ia, it, iz));
CREATE TABLE IF NOT EXISTS unresolved_review (
    run_key INTEGER, rule TEXT, position TEXT, axis TEXT, ia INTEGER, it INTEGER, iz INTEGER,
    start_id INTEGER, end_id INTEGER, start_pose TEXT, end_pose TEXT, head_xy TEXT,
    start_motors TEXT, end_motors TEXT,
    old_status TEXT, old_flags INTEGER, old_samples INTEGER, old_min_slack REAL,
    old_bound_lb REAL, status TEXT, geo_status TEXT, flags INTEGER, samples INTEGER,
    min_slack REAL, min_distance REAL, min_pair TEXT, proven_lb REAL,
    numeric_margin REAL, worst_u REAL, worst_motors TEXT, worst_pose TEXT, method TEXT,
    reason TEXT, explanation TEXT, kin TEXT,
    PRIMARY KEY (run_key, axis, ia, it, iz));
CREATE TABLE IF NOT EXISTS control (
    stratum INTEGER, rule TEXT, position TEXT, axis INTEGER, ia INTEGER, it INTEGER,
    iz INTEGER, old_status INTEGER, old_origin INTEGER, old_bound_lb REAL,
    endpoint_v2_lb REAL, endpoint_v2_closed INTEGER, status TEXT, geo_status TEXT,
    flags INTEGER, samples INTEGER, min_slack REAL, bound_lb REAL, consistent INTEGER,
    note TEXT, PRIMARY KEY (stratum, rule, position, axis, ia, it, iz));
CREATE TABLE IF NOT EXISTS changes (
    run_key INTEGER, axis INTEGER, ia INTEGER, it INTEGER, iz INTEGER, old_status INTEGER,
    status INTEGER, old_flags INTEGER, flags INTEGER, geo_method INTEGER, reason INTEGER,
    PRIMARY KEY (run_key, axis, ia, it, iz)) WITHOUT ROWID;
CREATE VIEW IF NOT EXISTS v_changes AS
SELECT r.rule, r.position, c.*, s0.name AS old_status_name, s1.name AS status_name
FROM changes c JOIN runs r USING (run_key)
LEFT JOIN codes s0 ON s0.kind='status' AND s0.code=c.old_status
LEFT JOIN codes s1 ON s1.kind='status' AND s1.code=c.status;
"""


# ---------------------------------------------------------------------------

def file_sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def ro(path):
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True)


def cpu_seconds():
    import resource
    s = resource.getrusage(resource.RUSAGE_SELF)
    c = resource.getrusage(resource.RUSAGE_CHILDREN)
    return s.ru_utime + s.ru_stime + c.ru_utime + c.ru_stime


def rss_mb():
    import resource
    scale = 1024 * 1024 if sys.platform == 'darwin' else 1024
    own = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / scale
    kids = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / scale
    return round(own, 1), round(kids, 1)


def _on_signal(signum, _frame):
    STOP['flag'] = True


class Interrupted(RuntimeError):
    pass


def jdump(x):
    return json.dumps(x, sort_keys=True, default=float)


def baseline_hashes():
    out = {}
    for line in BASELINE.read_text().splitlines():
        if line.strip():
            h, p = line.split(None, 1)
            out[p.strip()] = h
    return out


def combine(geo_status, geo_ok, act, mech, interp):
    """Final status from the geometric result and the three kinematic certificates.

    NO_DETECTED_VIOLATION only if GEOMETRY_OK ∧ ACTUATOR_OK ∧ MECHANICS_OK ∧
    INTERPOLATION_CHECKED; a proven violation keeps its status; otherwise UNRESOLVED."""
    if act is False or mech is False:
        kin = mt.ACTUATOR_LIMIT
    elif geo_ok and act and mech and interp:
        kin = mt.NO_DETECTED_VIOLATION
    else:
        kin = mt.UNRESOLVED
    status = geo_status if SEVERITY[geo_status] >= SEVERITY[kin] else kin
    if status == mt.NO_DETECTED_VIOLATION and not (geo_ok and act and mech and interp):
        status = mt.UNRESOLVED
    return status


def cert_flags(geo_ok, act, mech, interp):
    f = 0
    if geo_ok:
        f |= CERT['GEOMETRY_OK']
    if act:
        f |= CERT['ACTUATOR_OK']
    if mech:
        f |= CERT['MECHANICS_OK']
    if interp:
        f |= CERT['INTERPOLATION_CHECKED']
    if act is None or mech is None:
        f |= CERT['KINEMATIC_UNCHECKED']
    if act is False or mech is False:
        f |= mt.F_ACTUATOR
    return f


def geo_reason(r):
    f = r['flags']
    if r['status'] in (mt.CLEARANCE_VIOLATION, mt.INTERSECTION, mt.ACTUATOR_LIMIT):
        return 'VIOLATION'
    if r.get('endpoint_undefined'):
        return 'ENDPOINT_UNDEFINED'
    if f & mt.F_ENDPOINT_MISMATCH:
        return 'ENDPOINT_MISMATCH'
    if r.get('bound_error'):
        return 'BOUND_ERROR'
    if f & mt.F_UNKNOWN:
        return 'UNKNOWN_PART'
    if f & mt.F_BUDGET:
        return 'SAMPLE_BUDGET'
    if f & mt.F_UNBOUNDED:
        return 'BOUND_NOT_CLOSED_AT_MIN_DU'
    return 'NONE'


def geo_method(r):
    if r['status'] in (mt.CLEARANCE_VIOLATION, mt.INTERSECTION, mt.ACTUATOR_LIMIT):
        return 'SAMPLE_VIOLATION'
    if r['status'] != mt.NO_DETECTED_VIOLATION:
        return 'NONE'
    return 'ADAPTIVE_SEPARATION_V2' if r['flags'] & mb.F_SEPARATION else 'ADAPTIVE_SPEED_V2'


# ---------------------------------------------------------------------------
# Single-edge certificate (geometry V2 + interval kinematics)
# ---------------------------------------------------------------------------

def edge_kinematics(ck, start, end, rule, info=None):
    """(act, mech, interp, detail) with True ok / False violated / None unknown.

    Actuators: interval enclosure of Z1..Z3 on 256 pieces; a piece whose
    enclosure leaves the travel is decided by the FK sample at its midpoint.
    Mechanics: plate tilt ≤ larger end tilt (POSE linear; JOINT: affine plane
    gradient, convex norm), end states valid, telescope radius enclosure
    > attachment + 1e-9 mm. Interpolation: the rule's own path is evaluated."""
    detail = {}
    at, pinfo = ck.path(start, end, rule)
    if at is None:
        return None, None, None, {'error': 'végpont nem érhető el'}
    s0, s1 = at(0.0), at(1.0)
    if s0.motors is None or s1.motors is None or s0.code == bs.OUT_OF_LIMITS or \
            s1.code == bs.OUT_OF_LIMITS:
        return False, None, True, {'error': 'végpont a határon kívül'}
    try:
        spec = mb.path_spec(ck, start, end, rule, pinfo)
        K = mb.kinematic_enclosure(ck.model, spec)
    except mb.BoundError as exc:
        return None, None, True, {'error': str(exc)}
    lo, hi = ck.lower, ck.upper
    mlo, mhi = K['motor_lo'], K['motor_hi']
    act = True
    bad = np.argwhere((mlo < lo + ACT_MARGIN_MM) | (mhi > hi - ACT_MARGIN_MM))
    detail['motor_lo'] = [float(v) for v in mlo.min(axis=0)]
    detail['motor_hi'] = [float(v) for v in mhi.max(axis=0)]
    if len(bad):
        act = None
        for p, k in bad:
            u = (p + 0.5) / mlo.shape[0]
            smp = at(float(u))
            if smp.code == bs.OUT_OF_LIMITS:
                act = False
                m = smp.motors
                detail['violation'] = {'u': u, 'actuator': int(k) + 1,
                                       'value': None if m is None else float(m[k]),
                                       'reason': smp.reason[:200]}
                break
            if mhi[p, k] < lo or mlo[p, k] > hi:
                act = False
                detail['violation'] = {'u': u, 'actuator': int(k) + 1,
                                       'enclosure': [float(mlo[p, k]), float(mhi[p, k])]}
                break
    attach = ck.bed.mechanical_geometry.attachment_radii()
    rmin = K['radius_lo'].min(axis=0)
    detail['radius_lo'] = [float(v) for v in rmin]
    tilts = (s0.pose[1], s1.pose[1]) if s0.pose and s1.pose else None
    mech = None
    if tilts is not None and max(tilts) <= ck.bed.max_tilt + 1e-9 and \
            np.all(rmin - attach > 1e-9):
        mech = True
    return act, mech, True, detail


def certify_edge(ck, start, end, rule, keep_samples=False):
    """Geometric V2 check + interval kinematics → (record dict)."""
    t0 = time.perf_counter()
    r = ck.check(start, end, rule, keep_samples=keep_samples)
    geo_status = r['status']
    geo_ok = geo_status == mt.NO_DETECTED_VIOLATION and r['bound_lb_mm'] is not None
    act, mech, interp, kin = edge_kinematics(ck, start, end, rule)
    status = combine(geo_status, geo_ok, act, mech, interp)
    r['geo_status'], r['geo_flags'] = geo_status, r['flags']
    r['flags'] = (r['flags'] & ~CERT_ALL) | cert_flags(geo_ok, act, mech, interp)
    r['status'] = status
    r['kin'] = {'act': act, 'mech': mech, 'interp': interp, **kin}
    r['reason'] = geo_reason({**r, 'status': geo_status})
    if r['reason'] == 'NONE' and status == mt.UNRESOLVED:
        r['reason'] = 'KINEMATIC_UNCHECKED'
    r['geo_method'] = geo_method({**r, 'status': geo_status})
    r['seconds'] = time.perf_counter() - t0
    return r


# ---------------------------------------------------------------------------
# Workers
# ---------------------------------------------------------------------------

_W = {}


def _worker_init(profile_source, search_settings, head_xy):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    ev = hp.HeadPositionEvaluator(bs._load_profile(profile_source), search_settings, head_xy)
    _W['ck'] = {rule: mb.CertifiedMotionChecker(ev, mt.TransitionSettings(rule=rule))
                for rule in mt.RULES}


def _edge_job(job):
    out = []
    for key, rule, start, end, keep in job:
        r = certify_edge(_W['ck'][rule], start, end, rule, keep_samples=keep)
        if r['status'] == mt.NO_DETECTED_VIOLATION and not keep:
            r.pop('sample_rows', None)
        out.append((key, r))
    return out


def _shape_job(job):
    """Certified profiles of edge shapes (z-independent, head-independent)."""
    lat, items = job
    ck = _W['ck'][mt.JOINT_LINEAR]
    bed, model, ev = ck.bed, ck.model, ck.ev
    dzm = ev.model_z(lat.z0 + lat.dz) - ev.model_z(lat.z0)
    out = []
    for rule, axis, ia, it in items:
        t0 = time.perf_counter()
        a0 = (lat.a0 + ia * lat.da) % 360.0
        t_0 = lat.t0 + it * lat.dt
        da, dt, dz = {'azimuth': (lat.da, 0.0, 0.0), 'tilt': (0.0, lat.dt, 0.0),
                      'z': (0.0, 0.0, dzm)}[axis]
        rec = {'rule': rule, 'axis': axis, 'ia': ia, 'it': it, 'ok': 0, 'error': ''}
        try:
            F0 = old._kin_F(bed, a0, t_0)
            F1 = old._kin_F(bed, a0 + da, t_0 + dt)
            dm = (F1 - F0) - dz
            if rule == mt.JOINT_LINEAR:
                spec = mb.PathSpec(rule, m0=tuple(float(v) for v in F0),
                                   dm=tuple(float(v) for v in dm), delta=mb.MOTOR_DELTA_MM)
            else:
                spec = mb.PathSpec(rule, a0=a0, da=da, t0=t_0, dt=dt, z0=0.0, dz=dz)
            prof = mb.speed_profile(model, spec)
            K = mb.kinematic_enclosure(model, spec)
            # corner positions (degenerate enclosures) for the chord / polyline factor
            us = np.arange(65, dtype=float) / 64
            rc, rb = mb.plate_frame(model, spec, mb._u_dual(us, us))
            cs = mb.corners(model, rc, rb)
            P = np.stack([0.5 * (c.v.lo + c.v.hi) for c in cs], axis=-1)   # (65, 8, 3)
            seg = np.linalg.norm(np.diff(P, axis=0), axis=2)
            cum = np.vstack((np.zeros(8), np.cumsum(seg, axis=0)))
            ab = cum.max(axis=1) + (cum[-1] - cum).max(axis=1)
            chord = float(np.linalg.norm(P[-1] - P[0], axis=1).max())
            k = K['motor_lo'].argmin(axis=0)
            rec.update(ok=1, pieces=prof.pieces, travel_mm=prof.total(),
                       v_max=float(prof.V.max()), chord_mm=chord,
                       travel_over_chord=(prof.total() / chord if chord > 1e-12 else None),
                       polyline_factor=(float(ab.max()) / chord if chord > 1e-12 else None),
                       m_lo=[float(v) for v in K['motor_lo'].min(axis=0)],
                       m_hi=[float(v) for v in K['motor_hi'].max(axis=0)],
                       u_lo=[float((i + 0.5) / prof.pieces) for i in k],
                       radius_lo=float(K['radius_lo'].min()),
                       f0=[float(v) for v in F0], dm=[float(v) for v in dm])
        except (ValueError, mb.BoundError) as exc:
            rec['error'] = f'{type(exc).__name__}: {exc}'[:300]
        rec['seconds'] = time.perf_counter() - t0
        out.append(rec)
    return out


def _math_edge_job(job):
    """Speed bound vs measured step speeds (FK samples) on whole edges."""
    out = []
    for key, rule, start, end in job:
        ck = _W['ck'][rule]
        at, info = ck.path(start, end, rule)
        if at is None:
            continue
        try:
            spec = mb.path_spec(ck, start, end, rule, info)
            prof = mb.speed_profile(ck.model, spec)
        except mb.BoundError as exc:
            out.append((key, rule, None, str(exc)))
            continue
        n = 1024
        pts = []
        for k in range(n + 1):
            s = at(k / n)
            if s.corners is None:
                pts = None
                break
            pts.append(s.corners)
        if pts is None:
            continue
        pts = np.array(pts)
        step = np.linalg.norm(np.diff(pts, axis=0), axis=2).max(axis=1) * n   # mean speed
        piece = (np.arange(n) * prof.pieces) // n
        ratio = float((step / np.maximum(prof.V[piece], 1e-300)).max()) if prof.V.max() > 0 \
            else float(step.max())
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=2)
        cum = np.vstack((np.zeros(8), np.cumsum(seg, axis=0)))
        ab = float((cum.max(axis=1) + (cum[-1] - cum).max(axis=1)).max())
        excess = float((step - prof.V[piece]).max())
        out.append((key, rule, {'max_step_over_V': ratio, 'max_step_minus_V': excess,
                                'polyline_ab': ab,
                                'travel': prof.total(), 'v_zero': bool(prof.V.max() == 0.0),
                                'chord': float(np.linalg.norm(pts[-1] - pts[0], axis=1).max())},
                    ''))
    return out


# ---------------------------------------------------------------------------

class Requalify:
    def __init__(self, args, log=print):
        self.args, self.log = args, log
        for p in (OLD_DB, OLD_FXCB, old.VALIDATION_DB, BASELINE):
            if not Path(p).is_file():
                raise FileNotFoundError(p)
        self.odb = ro(OLD_DB)
        self.vdb = ro(old.VALIDATION_DB)
        vfp = json.loads(self.vdb.execute(
            "SELECT value FROM meta WHERE key='fingerprint'").fetchone()[0])
        s = {k: (tuple(v) if isinstance(v, list) else v) for k, v in vfp['settings'].items()}
        self.search_settings = bs.SearchSettings(**s)
        self.profile_source = mp.CONFIG_V1_2
        self.profile = bs._load_profile(self.profile_source)
        self.identity = bs.identity(self.profile)
        self.positions = {k: tuple(v) for k, v in vfp['positions'].items()}
        ev = hp.HeadPositionEvaluator(self.profile, self.search_settings, self.positions['C'])
        self.lat = bs.build_lattice(ev.machine, self.profile, self.search_settings)
        self.shape = (self.lat.na, self.lat.nt, self.lat.nz)
        self.tol = ev.tolerance
        self.ck = mb.CertifiedMotionChecker(ev)
        self.base = baseline_hashes()
        old_meta = dict(self.odb.execute('SELECT key, value FROM meta'))
        payload = {'study_version': STUDY_VERSION, 'bound_version': mb.BOUND_VERSION,
                   'bound_module_sha256': mb.module_sha256(),
                   'transition_module_sha256': mt.module_sha256(),
                   'old_run_id': OLD_RUN, 'old_db_sha256': self.base[str(OLD_DB.relative_to(ROOT))],
                   'old_fingerprint_sha256': hashlib.sha256(
                       old_meta['fingerprint'].encode()).hexdigest(),
                   'identity': self.identity, 'codebook_version': cbk.CODEBOOK_VERSION,
                   'codebook_sha256': cbk.DEFAULT.sha256(),
                   'settings': {'pieces': mb.PIECES, 'sep_pieces': mb.SEP_PIECES,
                                'sep_trigger': mb.SEP_TRIGGER,
                                'eval_margin_mm': mb.EVAL_MARGIN_MM,
                                'motor_delta_mm': mb.MOTOR_DELTA_MM,
                                'trig_widen': mb.TRIG_WIDEN,
                                'transition': mt.TransitionSettings().to_json(),
                                'act_margin_mm': ACT_MARGIN_MM}}
        self.fingerprint = payload
        self.run_id = 'mtq-' + hashlib.sha256(jdump(payload).encode()).hexdigest()[:20]
        self.out = OUT_ROOT / self.run_id
        self.out.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.out / 'requalification.sqlite'), timeout=600)
        self.db.executescript(SCHEMA)
        stored = self.db.execute("SELECT value FROM meta WHERE key='fingerprint'").fetchone()
        if stored is None:
            self._init_meta()
        elif json.loads(stored[0]) != json.loads(jdump(payload)):
            raise bs.SearchConfigMismatch('Az újraminősítő adatbázis más konfigurációhoz tartozik.')
        self.runs = {}
        for rk, rule, pos, hx, hy, cid in self.odb.execute(
                "SELECT run_key, rule, position, head_x, head_y, config_id FROM runs "
                "WHERE campaign='full'"):
            self.runs[(rule, pos)] = rk
            self.db.execute('INSERT OR IGNORE INTO runs VALUES (?,?,?,?,?,?,?)',
                            (rk, rule, pos, hx, hy, cid, self.config_id(rule, pos)))
        self.db.commit()

    # -- bookkeeping -----------------------------------------------------------------
    def config_id(self, rule, pos):
        payload = {'run_id': self.run_id, 'rule': rule, 'head_xy': self.positions[pos]}
        return 'mtq2-' + hashlib.sha256(jdump(payload).encode()).hexdigest()[:20]

    def _init_meta(self):
        put = self.db.execute
        put('INSERT INTO meta VALUES (?,?)', ('fingerprint', jdump(self.fingerprint)))
        for k, v in (('run_id', self.run_id), ('qualification', QUALIFICATION),
                     ('bound_version', mb.BOUND_VERSION),
                     ('geometry_basis', {
                         'GEOM_BOUND_V1': 'TASK-02.7.6A: L = 1.05 · max corner chord '
                                          '(empirical, not proven) – historical only',
                         'GEOM_BOUND_V2': 'Lipschitz bound with L = ∫ max_k |c_k\'| '
                                          '(interval forward-mode enclosure, outward rounding) '
                                          'per partner group, or the separating-plane '
                                          'certificate; sample slack − 1e-9 mm'}),
                     ('lattice', self.lat.to_json()),
                     ('created_utc', datetime.now(timezone.utc).isoformat(timespec='seconds')),
                     ('status_note', 'NO_DETECTED_VIOLATION = GEOMETRY_OK(V2) ∧ ACTUATOR_OK ∧ '
                                     'MECHANICS_OK ∧ INTERPOLATION_CHECKED on the modelled '
                                     'machine; never SAFE')):
            put('INSERT INTO meta VALUES (?,?)', (k, jdump(v)))
        rows = []
        for kind, ns in cbk.SOURCE_KINDS['requalification_02761'].items():
            n = cbk.DEFAULT.ns[ns]
            rows += [(kind, c, name) for c, name in n['codes'].items()]
        put('DELETE FROM codes')
        self.db.executemany('INSERT INTO codes VALUES (?,?,?)', rows)
        self.db.commit()

    def done(self, step):
        return self.db.execute('SELECT 1 FROM progress WHERE step=?', (step,)).fetchone() is not None

    def get(self, step):
        row = self.db.execute('SELECT value FROM progress WHERE step=?', (step,)).fetchone()
        return json.loads(row[0]) if row else None

    def mark(self, step, value):
        self.db.execute('INSERT OR REPLACE INTO progress VALUES (?,?)', (step, jdump(value)))
        self.db.commit()

    def check_stop(self):
        if STOP['flag']:
            raise Interrupted('megszakítva – a kész részek mentve')

    def require(self, *steps):
        for s in steps:
            v = self.get(s)
            if v is None or not v.get('passed', False):
                raise RuntimeError(f'A(z) {s} fázis még nem futott le sikeresen.')

    def pool(self, pos):
        from multiprocessing import Pool
        return Pool(self.args.processes, initializer=_worker_init,
                    initargs=(self.profile_source, self.search_settings, self.positions[pos]))

    def store_samples(self, tkey, campaign, rows):
        if not rows:
            return
        self.db.executemany('INSERT OR REPLACE INTO samples VALUES '
                            '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            [(tkey, campaign, *r) for r in rows])

    # -- phase: verify -----------------------------------------------------------------
    def phase_verify(self):
        checks = {}
        rel = {str(p.relative_to(ROOT)): p for p in (OLD_DB, OLD_FXCB)}
        for name, path in rel.items():
            h = file_sha256(path)
            checks[f'sha256:{name}'] = {'baseline': self.base.get(name), 'now': h,
                                        'ok': self.base.get(name) == h}
        old_meta = dict(self.odb.execute('SELECT key, value FROM meta'))
        audit = json.loads(old_meta.get('input_audit', '{}'))['inputs']['files']
        for name, path in (('validation.sqlite', old.VALIDATION_DB),
                           ('final_line_limits.csv', old.LINE_LIMITS)):
            want = audit[name]['sha256']
            h = file_sha256(path)
            checks[f'sha256:{name}'] = {'recorded': want, 'now': h, 'ok': want == h}
        fp = json.loads(old_meta['fingerprint'])
        checks['identity'] = {'ok': fp['identity'] == json.loads(jdump(self.identity))}
        with bsf.BlockReader(OLD_FXCB) as r:
            v1 = cbk.Codebook.from_json(r.header['codebook'])
            checks['codebook_v2_extends_v1'] = {'ok': cbk.DEFAULT.extends(v1),
                                                'v1': v1.version, 'v2': cbk.DEFAULT.version}
            n_fx = r.row_count('grid_transitions')
            checks['old_fxcb'] = {'ok': bool(r.status['committed']) and
                                  not r.status['damaged_blocks'],
                                  'status': r.status, 'grid_rows': n_fx}
        n_db = self.odb.execute('SELECT COUNT(*) FROM grid_transitions').fetchone()[0]
        checks['old_fxcb_rows'] = {'ok': n_db == n_fx, 'sqlite': n_db, 'fxcb': n_fx}
        probs = cbk.DEFAULT.verify_source_codes(
            'transitions_0276a', self.odb.execute('SELECT kind, code, name FROM codes'))
        checks['source_codes'] = {'ok': not probs, 'problems': probs}
        full = self.odb.execute("SELECT COUNT(*) FROM runs WHERE campaign='full'").fetchone()[0]
        checks['old_full_runs'] = {'ok': full == 12, 'runs': full}
        passed = all(v['ok'] for v in checks.values())
        self.mark('verify', {'passed': passed, 'checks': checks})
        self.log(json.dumps(checks, indent=1, default=str)[:3000])
        if not passed:
            raise RuntimeError('A bemenetek ellenőrzése nem sikerült.')
        return checks

    # -- phase A: mathematics ------------------------------------------------------------
    def _random_pose(self, rng):
        a = float(rng.integers(0, 72) * 5.0)
        t = float(rng.choice([0.0, 0.5, 29.5, 30.0]) if rng.random() < 0.2
                  else rng.integers(0, 61) * 0.5)
        z = float(self.lat.z0 + rng.integers(0, self.lat.nz) * self.lat.dz)
        return a, t, z

    def phase_math(self):
        self.require('verify')
        rng = np.random.default_rng(20261125)
        ck = self.ck
        res = {}
        # A1: interval FK enclosure contains the float FK of random valid states
        worst, width, n = 0.0, 0.0, 0
        while n < MATH_STATES:
            a, t, z = self._random_pose(rng)
            m, err = ck.pose_motors(a, t, z)
            if m is None:
                continue
            e = mb.fk_point_error(ck, m, ck.model)
            if e is None:
                continue
            worst, width, n = max(worst, e[0]), max(width, e[1]), n + 1
        res['fk_inside_enclosure'] = (worst == 0.0, width,
                                      {'states': n, 'max_outside_mm': worst,
                                       'max_enclosure_width_mm': width})
        # A2: interval arithmetic primitives against exact rationals
        from fractions import Fraction as Fr
        bad = 0
        for _ in range(4000):
            x, y = rng.normal(0, 100, 2)
            X, Y = mb.Iv(x), mb.Iv(y)
            for op, ex in ((X + Y, Fr(x) + Fr(y)), (X - Y, Fr(x) - Fr(y)),
                           (X * Y, Fr(x) * Fr(y)),
                           (X / Y if y != 0 else X, Fr(x) / Fr(y) if y != 0 else Fr(x))):
                if not (Fr(float(op.lo)) <= ex <= Fr(float(op.hi))):
                    bad += 1
            q = abs(x)
            r = mb.Iv(q).sqrt()
            if not (Fr(float(r.lo)) ** 2 <= Fr(q) <= Fr(float(r.hi)) ** 2):
                bad += 1
        res['interval_primitives'] = (bad == 0, bad, {'cases': 4000 * 5})
        # A3: speed bound ≥ every measured mean step speed (1024 FK samples per edge)
        items = []
        while len(items) < MATH_EDGES:
            ia = int(rng.integers(0, 72))
            it = int(rng.integers(0, 60))
            iz = int(rng.integers(0, self.lat.nz - 1))
            axis = AXES[len(items) % 3]
            if len(items) % 20 == 0:
                it = 0                                     # 0° tilt (azimuth undefined)
            if len(items) % 20 == 1:
                it = 59                                    # 29.5° → 30°
            rule = mt.RULES[(len(items) // 3) % 2]
            s, e = old.edge_poses(self.lat, axis, ia, it, iz)
            items.append(((axis, ia, it, iz), rule, s, e))
        pool = self.pool('C')
        rows = []
        try:
            for out in pool.imap_unordered(_math_edge_job,
                                           [items[i:i + 6] for i in range(0, len(items), 6)]):
                rows.extend(out)
        finally:
            pool.terminate()
        ok_rows = [r for r in rows if r[2] is not None]
        max_ratio = max(r[2]['max_step_over_V'] for r in ok_rows)
        max_excess = max(r[2]['max_step_minus_V'] for r in ok_rows)
        # measured step speeds come from float FK corners; |float − exact| ≤ enclosure width
        # (A1, proven), so a step speed may exceed the exact mean speed by ≤ 2·1024·width
        meas_err = 2.0 * 1024 * max(width, 1e-15)
        ab_ok = all(r[2]['polyline_ab'] <= r[2]['travel'] + 2 * 8 * width for r in ok_rows)
        zero_tilt_az = [r for r in ok_rows if r[0][0] == 'azimuth' and r[0][2] == 0]
        z_edges = [r for r in ok_rows if r[0][0] == 'z']
        res['speed_bound'] = (max_excess <= meas_err and ab_ok, max_ratio,
                              {'edges': len(ok_rows), 'bound_errors': len(rows) - len(ok_rows),
                               'max_step_speed_over_bound': max_ratio,
                               'max_step_speed_minus_bound': max_excess,
                               'measurement_error_allowance': meas_err,
                               'polyline_AB_le_travel': ab_ok,
                               'max_travel_over_chord': max(
                                   (r[2]['travel'] / r[2]['chord'] for r in ok_rows
                                    if r[2]['chord'] > 1e-9), default=None)})
        res['special_zero_tilt_azimuth'] = (
            all(r[2]['travel'] <= 1e-12 for r in zero_tilt_az), len(zero_tilt_az),
            {'edges': len(zero_tilt_az),
             'max_travel': max((r[2]['travel'] for r in zero_tilt_az), default=None)})
        dzm = self.ck.ev.model_z(self.lat.z0 + self.lat.dz) - self.ck.ev.model_z(self.lat.z0)
        res['special_z_edge_translation'] = (
            all(abs(r[2]['travel'] - abs(dzm)) <= 1e-8 for r in z_edges), len(z_edges),
            {'edges': len(z_edges), 'dz_model': dzm,
             'travel_range': [min((r[2]['travel'] for r in z_edges), default=None),
                              max((r[2]['travel'] for r in z_edges), default=None)]})
        # A4: separating-plane bound ≤ exact box distance (degenerate intervals)
        viol, tight, n = 0.0, [], 0
        evs = {p: hp.HeadPositionEvaluator(self.profile, self.search_settings, xy)
               for p, xy in self.positions.items()}
        cks = {p: mb.CertifiedMotionChecker(e) for p, e in evs.items()}
        while n < 600:
            pos = list(self.positions)[n % 6]
            c = cks[pos]
            a, t, z = self._random_pose(rng)
            m, err = c.pose_motors(a, t, z)
            if m is None:
                continue
            st = c.bed.forward_kinematics(np.array(m))
            plate = mt.BoxData(c.plate_box(st))
            spec = mb.PathSpec(mt.JOINT_LINEAR, m0=tuple(m))
            for p, g, boxes in c.partners:
                for b in boxes:
                    d = mt.box_distance_fast(b, plate)
                    lb = mb.separation_lower_bound(c.model, spec, 0.0, 0.0, b.corners, b.box.axes,
                                                   pieces=1)
                    viol = max(viol, lb - d)
                    if d > 0:
                        tight.append(lb / d)
            n += 1
        res['separation_le_distance'] = (viol <= 1e-9, viol,
                                         {'states': n, 'max_lb_minus_distance_mm': viol,
                                          'median_lb_over_distance': float(np.median(tight)),
                                          'share_tight_1e-9': float(np.mean(
                                              np.abs(np.array(tight) - 1) < 1e-9))})
        for name, (ok, value, detail) in res.items():
            self.db.execute('INSERT OR REPLACE INTO math_checks VALUES (?,?,?,?)',
                            (name, int(bool(ok)), value, jdump(detail)))
        passed = all(bool(v[0]) for v in res.values())
        self.mark('math', {'passed': passed,
                           'checks': {k: {'ok': bool(v[0]), **v[2]} for k, v in res.items()}})
        self.log(json.dumps({k: {'ok': bool(v[0]), **v[2]} for k, v in res.items()},
                            indent=1, default=float))
        if not passed:
            raise RuntimeError('A matematikai ellenőrzés nem sikerült.')

    # -- phase B: known failures ----------------------------------------------------------
    def cases(self):
        rows = self.odb.execute(
            "SELECT c.case_id, c.kind, c.position, c.axis, c.ia, c.it, c.iz, c.a0, c.t0, c.z0, "
            "c.a1, c.t1, c.z1, c.expected, c.status, r.rule FROM case_transitions c JOIN runs r "
            "USING (run_key) WHERE r.campaign='regression'").fetchall()
        return rows

    def phase_known(self):
        self.require('math')
        rows = self.cases()
        by_pos = defaultdict(list)
        for row in rows:
            (cid, kind, pos, axis, ia, it, iz, a0, t0, z0, a1, t1, z1, exp, ost, rule) = row
            by_pos[pos].append(((cid, kind, pos, axis, ia, it, iz, exp, ost), rule,
                                (a0, t0, z0), (a1, t1, z1), True))
        stats = Counter()
        for pos, items in by_pos.items():
            pool = self.pool(pos)
            try:
                for out in pool.imap(_edge_job, [items[i:i + 4] for i in range(0, len(items), 4)]):
                    for (cid, kind, p, axis, ia, it, iz, exp, ost), r in out:
                        rule = r['rule']
                        # expectation: the case status of TASK-02.7.6A for this rule
                        repro = int(r['status'] == ost or r['geo_status'] == ost)
                        stats[f'{kind}:{rule}:{"ok" if repro else "diff"}'] += 1
                        self.db.execute(
                            'INSERT OR REPLACE INTO case_results VALUES '
                            '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (cid, rule, kind, p, axis, ia, it, iz, exp, ost, r['status'],
                             r['geo_status'], repro, r['flags'], r['samples'],
                             r['min_slack_mm'], r['bound_lb_mm'], r['separation_intervals'],
                             jdump(r['kin'])))
                        self.store_samples(f'case:{cid}:{rule}', 'known', r.get('sample_rows'))
                self.db.commit()
            finally:
                pool.terminate()
        # the 13 POSE actuator pockets (TASK-02.7.6A kinematic_findings)
        pockets = self.odb.execute(
            'SELECT rule, position, axis, ia, it, iz, a0, t0, z0, a1, t1, z1, actuator, u, '
            'value_mm, limit_mm FROM kinematic_findings').fetchall()
        pocket_ok = 0
        for (rule, pos, axis, ia, it, iz, a0, t0, z0, a1, t1, z1, act, u, val, lim) in pockets:
            ev = hp.HeadPositionEvaluator(self.profile, self.search_settings, self.positions[pos])
            res = {}
            for rr in mt.RULES:
                ck = mb.CertifiedMotionChecker(ev, mt.TransitionSettings(rule=rr))
                res[rr] = certify_edge(ck, (a0, t0, z0), (a1, t1, z1), rr)
                at, info = ck.path((a0, t0, z0), (a1, t1, z1), rr)
                spec = mb.path_spec(ck, (a0, t0, z0), (a1, t1, z1), rr, info)
                K = mb.kinematic_enclosure(ck.model, spec)
                p = int(np.argmin(K['motor_lo'][:, act - 1]))
                res[rr + ':K'] = (float(K['motor_lo'][p, act - 1]),
                                  float(K['motor_hi'][p, act - 1]), p / mb.PIECES,
                                  (p + 1) / mb.PIECES)
                smp = at(float(u))
                res[rr + ':S'] = (smp.code, None if smp.motors is None else smp.motors[act - 1])
            P, J = res[mt.POSE_LINEAR], res[mt.JOINT_LINEAR]
            pk, jk = res[mt.POSE_LINEAR + ':K'], res[mt.JOINT_LINEAR + ':K']
            ok = (P['status'] == mt.ACTUATOR_LIMIT and pk[1] < lim and
                  res[mt.POSE_LINEAR + ':S'][0] == bs.OUT_OF_LIMITS and
                  J['status'] != mt.ACTUATOR_LIMIT and jk[0] >= lim and
                  res[mt.JOINT_LINEAR + ':S'][0] != bs.OUT_OF_LIMITS)
            pocket_ok += ok
            self.db.execute('INSERT OR REPLACE INTO pocket_regression VALUES '
                            '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (rule, pos, axis, ia, it, iz, act, u, val, pk[0], pk[1], pk[2], pk[3],
                             res[mt.POSE_LINEAR + ':S'][0], res[mt.POSE_LINEAR + ':S'][1], jk[0],
                             res[mt.JOINT_LINEAR + ':S'][0], P['status'], P['geo_status'],
                             P['flags'], J['status'], int(ok)))
        self.db.commit()
        n_cases = len(rows)
        diffs = sum(v for k, v in stats.items() if k.endswith(':diff'))
        info = {'cases': n_cases, 'stats': dict(stats), 'case_differences': diffs,
                'pockets': len(pockets), 'pockets_ok': pocket_ok}
        info['passed'] = diffs == 0 and len(pockets) == 13 and pocket_ok == 13
        self.mark('known', info)
        self.log(json.dumps(info, indent=1))
        if not info['passed']:
            raise RuntimeError('Az ismert hibák regressziója eltér.')

    # -- phase C: the 331 UNRESOLVED -----------------------------------------------------
    def phase_unresolved(self):
        self.require('known')
        rows = self.odb.execute(
            "SELECT t.run_key, r.rule, r.position, t.axis, t.ia, t.it, t.iz, t.start_id, "
            "t.end_id, t.status, t.flags, t.samples, t.min_slack, t.bound_lb FROM "
            "grid_transitions t JOIN runs r USING (run_key) WHERE r.campaign='full' AND "
            "t.status=?", (mt.STATUS_CODE[mt.UNRESOLVED],)).fetchall()
        by_pos = defaultdict(list)
        meta = {}
        for row in rows:
            rk, rule, pos, ax, ia, it, iz = row[:7]
            s, e = old.edge_poses(self.lat, AXES[ax], ia, it, iz)
            key = (rk, ax, ia, it, iz)
            meta[key] = row
            by_pos[pos].append((key, rule, s, e, True))
        stats = Counter()
        for pos, items in by_pos.items():
            ev = hp.HeadPositionEvaluator(self.profile, self.search_settings, self.positions[pos])
            pool = self.pool(pos)
            try:
                for out in pool.imap(_edge_job, [items[i:i + 4] for i in range(0, len(items), 4)]):
                    for key, r in out:
                        row = meta[key]
                        rk, rule, p, ax, ia, it, iz, sid, eid, ost, ofl, osm, oms, olb = row
                        s, e = old.edge_poses(self.lat, AXES[ax], ia, it, iz)
                        m0, _ = mt.MotionChecker(ev).pose_motors(*s)
                        m1, _ = mt.MotionChecker(ev).pose_motors(*e)
                        expl = self.explain(r)
                        stats[f'{rule}:{r["status"]}'] += 1
                        self.db.execute(
                            'INSERT OR REPLACE INTO unresolved_review VALUES '
                            '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (rk, rule, p, AXES[ax], ia, it, iz, sid, eid, jdump(s), jdump(e),
                             jdump(self.positions[p]), jdump(m0), jdump(m1),
                             mt.STATUSES[ost], ofl, osm, oms, olb, r['status'], r['geo_status'],
                             r['flags'], r['samples'], r['min_slack_mm'], r['min_distance_mm'],
                             r['min_pair'], r['bound_lb_mm'],
                             mb.EVAL_MARGIN_MM, r['worst_u'], jdump(r['worst_motors']),
                             jdump(r['worst_pose']), r['geo_method'], r['reason'], expl,
                             jdump(r['kin'])))
                        self.store_samples(f'{rk}:{ax}:{ia}:{it}:{iz}', 'unresolved',
                                           r.get('sample_rows'))
                self.db.commit()
            finally:
                pool.terminate()
        info = {'records': len(rows), 'stats': dict(stats),
                'expected': {'JOINT_LINEAR': 165, 'POSE_LINEAR': 166}}
        per_rule = Counter(r[1] for r in rows)
        info['passed'] = (per_rule[mt.JOINT_LINEAR] == 165 and per_rule[mt.POSE_LINEAR] == 166
                          and self.db.execute('SELECT COUNT(*) FROM unresolved_review')
                          .fetchone()[0] == 331)
        self.mark('unresolved', info)
        self.log(json.dumps(info, indent=1))
        if not info['passed']:
            raise RuntimeError('Nem minden UNRESOLVED rekord értékelődött újra.')

    @staticmethod
    def explain(r):
        if r['status'] == mt.NO_DETECTED_VIOLATION:
            how = ('szeparálósík-igazolás (lemez/partner SAT-tengelyek, középérték-alak)'
                   if r['flags'] & mb.F_SEPARATION else 'Lipschitz-korlát igazolt sarokúttal')
            return (f'minden intervallum lezárva ({how}); igazolt alsó korlát '
                    f'{r["bound_lb_mm"]:.3e} mm ≥ −1e-6 mm; aktuátor/mechanika/interpoláció '
                    f'igazolva')
        if r['status'] == mt.UNRESOLVED:
            return (f'nincs kimutatott sértés, de nincs igazolás: {r["reason"]}; legkisebb '
                    f'intervallumkorlát {r["min_interval_lb_mm"]}')
        return f'kimutatott sértés: {r["status"]} (minta), legkisebb hézagtöbblet {r["min_slack_mm"]}'

    # -- shape profiles (needed by D and E) -------------------------------------------------
    def phase_profiles(self):
        self.require('unresolved')
        have = {tuple(r) for r in self.db.execute('SELECT rule, axis, ia, it FROM shapes')}
        items = []
        for rule in mt.RULES:
            for axis in AXES:
                nt = self.lat.nt - 1 if axis == 'tilt' else self.lat.nt
                for ia in range(self.lat.na):
                    for it in range(nt):
                        if (rule, axis, ia, it) not in have:
                            items.append((rule, axis, ia, it))
        self.log(f'  élalak-profilok: {len(items)} hátra')
        t0, c0 = time.time(), cpu_seconds()
        pool = self.pool('C')
        n = 0
        try:
            for out in pool.imap_unordered(_shape_job, [(self.lat, items[i:i + 24])
                                                        for i in range(0, len(items), 24)]):
                rows = []
                for r in out:
                    g = r.get
                    rows.append((r['rule'], r['axis'], r['ia'], r['it'], r['ok'], r['error'],
                                 g('pieces'), g('travel_mm'), g('v_max'), g('chord_mm'),
                                 g('travel_over_chord'), g('polyline_factor'),
                                 *(g('m_lo') or [None] * 3), *(g('m_hi') or [None] * 3),
                                 *(g('u_lo') or [None] * 3), g('radius_lo'),
                                 jdump(g('f0')), jdump(g('dm')), r['seconds']))
                self.db.executemany('INSERT OR REPLACE INTO shapes VALUES '
                                    '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', rows)
                self.db.commit()
                n += len(out)
                if n % 2400 < 24:
                    self.log(f'    {n}/{len(items)}')
                self.check_stop()
        finally:
            pool.terminate()
        total = self.db.execute('SELECT COUNT(*), SUM(ok) FROM shapes').fetchone()
        expect = 2 * self.lat.na * (2 * self.lat.nt + self.lat.nt - 1)
        stat = self.db.execute(
            "SELECT rule, axis, COUNT(*), SUM(ok), MAX(travel_over_chord), "
            "MAX(polyline_factor), SUM(travel_over_chord > 1.05), SUM(polyline_factor > 1.05) "
            "FROM shapes GROUP BY rule, axis").fetchall()
        info = {'shapes': total[0], 'ok': total[1], 'expected': expect,
                'seconds': time.time() - t0, 'cpu_seconds': cpu_seconds() - c0,
                'by_rule_axis': [dict(zip(('rule', 'axis', 'n', 'ok', 'max_travel_over_chord',
                                           'max_polyline_factor', 'n_travel_gt_1.05',
                                           'n_polyline_gt_1.05'), r)) for r in stat]}
        info['passed'] = total[0] == expect
        self.mark('profiles', info)
        self.log(json.dumps(info, indent=1, default=float))

    def shape_arrays(self, rule):
        """Per axis: travel (na, nt), ok mask, F0 (na, nt, 3), dm (na, nt, 3), act lo/hi, radius."""
        out = {}
        na, nt = self.lat.na, self.lat.nt
        for axis in AXES:
            T = np.full((na, nt), np.nan)
            OK = np.zeros((na, nt), bool)
            F0 = np.full((na, nt, 3), np.nan)
            DM = np.full((na, nt, 3), np.nan)
            MLO = np.full((na, nt, 3), np.nan)
            MHI = np.full((na, nt, 3), np.nan)
            RLO = np.full((na, nt), np.nan)
            for ia, it, ok, tr, f0, dm, l1, l2, l3, h1, h2, h3, rl in self.db.execute(
                    'SELECT ia, it, ok, travel_mm, f0, dm, m_lo1, m_lo2, m_lo3, m_hi1, m_hi2, '
                    'm_hi3, radius_lo FROM shapes WHERE rule=? AND axis=?', (rule, axis)):
                if not ok:
                    continue
                OK[ia, it] = True
                T[ia, it] = tr
                F0[ia, it] = json.loads(f0)
                DM[ia, it] = json.loads(dm)
                MLO[ia, it] = (l1, l2, l3)
                MHI[ia, it] = (h1, h2, h3)
                RLO[ia, it] = rl
            out[axis] = {'travel': T, 'ok': OK, 'F0': F0, 'dm': DM, 'mlo': MLO, 'mhi': MHI,
                         'rlo': RLO}
        return out

    def node_arrays(self, pos):
        shp = self.shape
        M = np.full(shp + (3,), np.nan)
        D = np.full(shp + (3,), np.nan)
        OK = np.zeros(shp, bool)
        for ia, it, iz, a, b, c, dh, dbm, do, ok in self.odb.execute(
                'SELECT ia, it, iz, z1, z2, z3, d_head, d_beam, d_other, ok FROM nodes '
                'WHERE position=?', (pos,)):
            if a is not None:
                M[ia, it, iz] = (a, b, c)
            D[ia, it, iz] = [np.inf if v is None else v for v in (dh, dbm, do)]
            OK[ia, it, iz] = bool(ok)
        return M, D, OK

    def endpoint_v2(self, rule, pos, axis, SH, nodes):
        """Vectorised V2 endpoint bound for every edge of one axis →
        (lb, closed, residual_ok, both_ok) arrays over the lattice (edge at start index)."""
        M, D, OK = nodes
        sh = SH[axis]
        if axis == 'azimuth':
            M1, D1, OK1 = (np.roll(x, -1, axis=0) for x in (M, D, OK))
            M0, D0, OK0 = M, D, OK
        elif axis == 'tilt':
            M0, D0, OK0 = M[:, :-1], D[:, :-1], OK[:, :-1]
            M1, D1, OK1 = M[:, 1:], D[:, 1:], OK[:, 1:]
        else:
            M0, D0, OK0 = M[:, :, :-1], D[:, :, :-1], OK[:, :, :-1]
            M1, D1, OK1 = M[:, :, 1:], D[:, :, 1:], OK[:, :, 1:]
        ntt = M0.shape[1]
        travel = sh['travel'][:, :ntt, None]
        shape_ok = sh['ok'][:, :ntt, None]
        req = np.array([self.ck.groups[g]['required'] if g in self.ck.groups else 0.0
                        for g in mb.GROUPS])
        with np.errstate(invalid='ignore'):
            a = D0 - req - mb.EVAL_MARGIN_MM
            b = D1 - req - mb.EVAL_MARGIN_MM
            lip = np.minimum(np.minimum(0.5 * (a + b - travel[..., None]), a), b)
            lip = np.where(np.isinf(D0) & np.isinf(D1), np.inf, lip)
            lb = lip.min(axis=-1)
            if rule == mt.JOINT_LINEAR:
                F0 = sh['F0'][:, :ntt, None, :]
                DM = sh['dm'][:, :ntt, None, :]
                c0 = M0 - F0
                r0 = np.abs(c0 - c0.mean(axis=-1, keepdims=True)).max(axis=-1)
                r1 = np.abs((M1 - M0) - DM).max(axis=-1)
                resid = np.maximum(r0, r1)
                res_ok = resid <= mb.MOTOR_DELTA_MM
            else:
                resid = np.zeros(lb.shape)
                res_ok = np.ones(lb.shape, bool)
        both = OK0 & OK1
        closed = both & shape_ok & res_ok & (lb >= -self.tol)
        return lb, closed, res_ok, both, resid

    def kin_check(self, rule, axis, SH, M0, ia, it, act_old):
        """Interval cross-check of the old ACTUATOR_OK for POSE azimuth / tilt edges."""
        sh = SH[axis]
        lo, hi = self.ck.lower, self.ck.upper
        F0 = sh['F0'][ia, it]
        low = M0 + (sh['mlo'][ia, it] - F0)
        up = M0 + (sh['mhi'][ia, it] - F0)
        if np.any(np.isnan(low)):
            return None
        if np.all(low >= lo + ACT_MARGIN_MM) and np.all(up <= hi - ACT_MARGIN_MM):
            return True
        return None

    # -- phase D: stratified control --------------------------------------------------------
    def phase_control(self):
        self.require('unresolved', 'profiles')
        rng = np.random.default_rng(7)
        stats = Counter()
        for rule in mt.RULES:
            SH = self.shape_arrays(rule)
            for pos in self.positions:
                rk = self.runs[(rule, pos)]
                if self.done(f'control/{rule}/{pos}'):
                    continue
                nodes = self.node_arrays(pos)
                rows = self.odb.execute(
                    'SELECT axis, ia, it, iz, status, origin, bound_lb, flags FROM '
                    'grid_transitions WHERE run_key=?', (rk,)).fetchall()
                arr = np.array([r[:6] for r in rows], dtype=np.int64)
                blb = np.array([np.nan if r[6] is None else r[6] for r in rows])
                fl = np.array([r[7] for r in rows], dtype=np.int64)
                items, meta = [], {}
                for ax, axis in enumerate(AXES):
                    lbv2, closed, _, _, _ = self.endpoint_v2(rule, pos, axis, SH, nodes)
                    sel = arr[:, 0] == ax
                    idx = np.nonzero(sel)[0]
                    endp = idx[arr[idx, 5] == 0]
                    picks = {
                        'random': rng.choice(endp, min(CONTROL_N, len(endp)), replace=False),
                        'near_boundary': endp[np.argsort(blb[endp])[:CONTROL_N]],
                        'nonmonotonic': idx[(fl[idx] & (mt.F_INTERIOR_DIP |
                                                        mt.F_ACT_NONMONOTONIC)) > 0][:CONTROL_N],
                    }
                    for stratum, sel_idx in picks.items():
                        for i in sel_idx:
                            _, ia, it, iz, st, org = (int(v) for v in arr[i])
                            s, e = old.edge_poses(self.lat, axis, ia, it, iz)
                            key = (STRATA[stratum], ax, ia, it, iz)
                            meta[key] = (st, org, None if np.isnan(blb[i]) else float(blb[i]),
                                         float(lbv2[ia, it, iz]), bool(closed[ia, it, iz]))
                            items.append((key, rule, s, e, False))
                pool = self.pool(pos)
                try:
                    for out in pool.imap(_edge_job, [items[i:i + 4]
                                                     for i in range(0, len(items), 4)]):
                        for (stratum, ax, ia, it, iz), r in out:
                            st, org, olb, elb, eclosed = meta[(stratum, ax, ia, it, iz)]
                            old_st = mt.STATUSES[st]
                            # consistency: an endpoint-closed V2 edge must not show a geometric
                            # violation; a V1 violation must persist; a V1 NDV may only become
                            # UNRESOLVED, never a violation (else the V1 result was wrong)
                            viol = r['geo_status'] in (mt.CLEARANCE_VIOLATION, mt.INTERSECTION)
                            cons = True
                            note = ''
                            if eclosed and viol:
                                cons, note = False, 'V2 végpontkorlát zár, de a minta sért'
                            if old_st in (mt.CLEARANCE_VIOLATION, mt.INTERSECTION) and not viol:
                                cons, note = False, 'korábbi sértés eltűnt'
                            if old_st == mt.NO_DETECTED_VIOLATION and viol:
                                cons, note = False, 'korábbi NDV-n új sértés'
                            stats[f'{rule}:{"consistent" if cons else "INCONSISTENT"}'] += 1
                            stats[f'{rule}:{old_st}->{r["status"]}'] += 1
                            self.db.execute(
                                'INSERT OR REPLACE INTO control VALUES '
                                '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                (stratum, rule, pos, ax, ia, it, iz, st, org, olb, elb,
                                 int(eclosed), r['status'], r['geo_status'], r['flags'],
                                 r['samples'], r['min_slack_mm'], r['bound_lb_mm'], int(cons),
                                 note))
                    self.db.commit()
                finally:
                    pool.terminate()
                self.mark(f'control/{rule}/{pos}', {'passed': True})
                self.check_stop()
        agg = self.db.execute('SELECT COUNT(*), SUM(consistent) FROM control').fetchone()
        info = {'evaluated': agg[0], 'consistent': agg[1], 'stats': dict(stats)}
        info['passed'] = agg[0] > 0 and agg[0] == agg[1]
        self.mark('control', info)
        self.log(json.dumps(info, indent=1))
        if not info['passed']:
            raise RuntimeError('A kontrollvizsgálat ellentmondást talált.')

    # -- phase E: full re-qualification -----------------------------------------------------
    def phase_full(self):
        self.require('control', 'profiles')
        for rule in mt.RULES:
            SH = self.shape_arrays(rule)
            for pos in self.positions:
                step = f'full/{rule}/{pos}'
                if self.done(step):
                    self.log(f'  [{rule} {pos}] kész (checkpoint)')
                    continue
                t0, c0 = time.time(), cpu_seconds()
                info = self._full_run(rule, pos, SH)
                info.update(seconds=time.time() - t0, cpu_seconds=cpu_seconds() - c0,
                            rss_mb=rss_mb(), passed=True)
                self.mark(step, info)
                self.log(f'  [{rule} {pos}] kész: ' + jdump(info))
                self.check_stop()
        self.mark('full', {'passed': True})

    def _full_run(self, rule, pos, SH):
        rk = self.runs[(rule, pos)]
        nodes = self.node_arrays(pos)
        M = nodes[0]
        rows = self.odb.execute(
            'SELECT axis, ia, it, iz, status, flags, geo_status, geo_flags, bound_lb, origin '
            'FROM grid_transitions WHERE run_key=?', (rk,)).fetchall()
        have = {tuple(r) for r in self.db.execute(
            'SELECT axis, ia, it, iz FROM edge_results WHERE run_key=?', (rk,))}
        stats = Counter()
        ep = {axis: self.endpoint_v2(rule, pos, axis, SH, nodes) for axis in AXES}
        queue, meta = [], {}
        out_rows = []
        for ax, ia, it, iz, st, fl, gs, gf, blb, org in rows:
            axis = AXES[ax]
            lb, closed, res_ok, both, resid = (x[ia, it, iz] for x in ep[axis])
            key = (ax, ia, it, iz)
            stats['edges'] += 1
            if org == 0 and closed:
                # V2 endpoint certificate: geometry from the stored node data
                geo_ok = True
                act_old = bool(fl & CERT['ACTUATOR_OK'])
                mech_old = bool(fl & CERT['MECHANICS_OK'])
                interp = bool(fl & CERT['INTERPOLATION_CHECKED'])
                act = act_old if act_old else (False if st == mt.STATUS_CODE[mt.ACTUATOR_LIMIT]
                                               else None)
                mech = mech_old if mech_old else (False if (fl & mt.F_ACTUATOR) and
                                                  act is not False else None)
                if rule == mt.POSE_LINEAR and axis != 'z' and act_old:
                    chk = self.kin_check(rule, axis, SH, M[ia, it, iz], ia, it, act_old)
                    if chk is not True:
                        stats['act_interval_not_confirmed'] += 1
                        act = None
                if axis != 'z' and mech:
                    if not (SH[axis]['rlo'][ia, it] > 1e-9):
                        stats['mech_interval_not_confirmed'] += 1
                        mech = None
                gflags = (gf & ~CERT_ALL & ~(mb.F_SEPARATION | mb.F_GEOM_V1_ONLY))
                status = combine(mt.NO_DETECTED_VIOLATION, geo_ok, act, mech, interp)
                flags = gflags | cert_flags(geo_ok, act, mech, interp)
                if act is False or mech is False:
                    flags |= mt.F_ACTUATOR
                reason = 'NONE' if status == mt.NO_DETECTED_VIOLATION else (
                    'VIOLATION' if status == mt.ACTUATOR_LIMIT else 'KINEMATIC_UNCHECKED')
                out_rows.append((rk, ax, ia, it, iz, mt.STATUS_CODE[status], flags,
                                 mt.STATUS_CODE[mt.NO_DETECTED_VIOLATION], gflags,
                                 GEO_METHODS['ENDPOINT_SPEED_V2'], REASONS[reason], float(lb),
                                 st, fl, gs, blb, org))
                stats[f'endpoint_v2:{status}'] += 1
                continue
            stats['adaptive_v1' if org == 1 else 'endpoint_v1_not_closed_v2'] += 1
            if org == 0:
                stats[f'v2_open_reason:{"nodes" if not both else "residual" if not res_ok else "bound"}'] += 1
            meta[key] = (st, fl, gs, gf, blb, org, bool(both))
            if key in have:
                continue
            s, e = old.edge_poses(self.lat, axis, ia, it, iz)
            queue.append((key, rule, s, e, True))
        self.log(f'  [{rule} {pos}] végpont-V2: {len(out_rows)}, adaptív V2: {len(meta)} '
                 f'(hátra {len(queue)})')
        self._store_endpoint_rows(out_rows)
        del out_rows
        # adaptive V2 checks (fresh samples, interval kinematics)
        pool = self.pool(pos) if queue else None
        n_done, t_ad = 0, time.time()
        try:
            jobs = [queue[i:i + 8] for i in range(0, len(queue), 8)]
            for out in (pool.imap(_edge_job, jobs) if pool else []):
                batch = []
                for key, r in out:
                    st, fl, gs, gf, blb, org, both = meta[key]
                    if not both:
                        r['flags'] |= mt.F_ENDPOINT_MISMATCH
                        if r['status'] == mt.NO_DETECTED_VIOLATION:
                            r['status'] = mt.UNRESOLVED
                        if r['geo_status'] == mt.NO_DETECTED_VIOLATION:
                            r['geo_status'] = mt.UNRESOLVED
                            r['flags'] &= ~CERT['GEOMETRY_OK']
                            r['reason'] = 'ENDPOINT_MISMATCH'
                    batch.append((key, r))
                self._store_adaptive(rk, batch, meta)
                n_done += len(out)
                if n_done % 2000 < 8:
                    rate = n_done / max(1e-9, time.time() - t_ad)
                    self.log(f'    [{rule} {pos}] adaptív {n_done}/{len(queue)} '
                             f'({rate:.1f} él/s)')
                self.check_stop()
        finally:
            if pool is not None:
                pool.terminate()
        stats['adaptive_total'] = len(meta)
        for (status,) in self.db.execute(
                'SELECT status FROM edge_results WHERE run_key=? AND origin="adaptive_v2"', (rk,)):
            stats[f'adaptive_v2:{mt.STATUSES[status]}'] += 1
        return dict(stats)

    def _store_endpoint_rows(self, rows):
        # endpoint-certified edges: only changed / kinematically open ones are kept in SQLite
        # (the complete table is transitions_v2.fxcb); here: changes vs the old status
        ch = [(r[0], r[1], r[2], r[3], r[4], r[12], r[5], r[13], r[6], r[9], r[10])
              for r in rows if r[5] != r[12] or (r[13] & CERT_ALL) != (r[6] & CERT_ALL)]
        self.db.executemany('INSERT OR REPLACE INTO changes VALUES (?,?,?,?,?,?,?,?,?,?,?)', ch)
        self.db.commit()
        np_rows = np.array([(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9],
                             r[10], r[11], r[12], r[13], r[14],
                             np.nan if r[15] is None else r[15], r[16]) for r in rows],
                           dtype=float) if rows else np.zeros((0, 17))
        rk = int(rows[0][0]) if rows else None
        if rk is not None:
            np.save(self.out / f'endpoint_v2_{rk}.npy', np_rows)

    def _store_adaptive(self, rk, batch, meta):
        res, ch = [], []
        for (ax, ia, it, iz), r in batch:
            st, fl, gs, gf, blb, org, both = meta[(ax, ia, it, iz)]
            status = mt.STATUS_CODE[r['status']]
            gstat = mt.STATUS_CODE[r['geo_status']]
            flags = r['flags']
            if (fl & CERT['GEOMETRY_OK']) and not (flags & CERT['GEOMETRY_OK']):
                flags |= mb.F_GEOM_V1_ONLY
            res.append((rk, ax, ia, it, iz, 'adaptive_v2', status, flags, gstat, r['geo_flags'],
                        GEO_METHODS[r['geo_method']], REASONS[r['reason']], r['samples'],
                        r['min_slack_mm'], r['min_distance_mm'], mt.PAIR_CODE[r['min_pair']],
                        r['worst_u'], jdump(r['worst_motors']), jdump(r['worst_pose']),
                        r['bound_lb_mm'], r['min_interval_lb_mm'], r['intervals'],
                        r['intervals_unbounded'], r['finest_du'], r['separation_intervals'],
                        r['travel_mm'], jdump(r['kin']), r['seconds']))
            if status != st or (flags & CERT_ALL) != (fl & CERT_ALL):
                ch.append((rk, ax, ia, it, iz, st, status, fl, flags,
                           GEO_METHODS[r['geo_method']], REASONS[r['reason']]))
            if status != mt.STATUS_CODE[mt.NO_DETECTED_VIOLATION]:
                self.store_samples(f'{rk}:{ax}:{ia}:{it}:{iz}', 'full', r.get('sample_rows'))
        self.db.executemany('INSERT OR REPLACE INTO edge_results VALUES '
                            '(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', res)
        self.db.executemany('INSERT OR REPLACE INTO changes VALUES (?,?,?,?,?,?,?,?,?,?,?)', ch)
        self.db.commit()

    # -- store: transitions_v2.fxcb -----------------------------------------------------------
    COLUMNS = ('run_key', 'axis', 'ia', 'it', 'iz', 'start_id', 'end_id', 'status', 'flags',
               'geo_status', 'geo_flags', 'geo_method', 'reason', 'bound_lb', 'travel',
               'old_status', 'old_flags', 'old_geo_status', 'old_bound_lb', 'old_origin')

    def phase_store(self):
        self.require('full')
        lat = lc.lattice_params(self.odb)
        dst = self.out / 'transitions_v2.fxcb'
        tmp = self.out / 'transitions_v2.fxcb.part'
        meta = {'task': 'TASK-02.7.6A.1', 'run_id': self.run_id, 'old_run_id': OLD_RUN,
                'bound_version': mb.BOUND_VERSION, 'qualification': QUALIFICATION,
                'fingerprint_sha256': hashlib.sha256(jdump(self.fingerprint).encode()).hexdigest()}
        codes = cbk.COLUMN_CODES_02761['grid_transitions_v2']
        derive = {'start_id': ['state_id', ['ia', 'it', 'iz'], lat],
                  'end_id': ['neighbour_id', ['axis', 'ia', 'it', 'iz'], lat]}
        counts = Counter()
        t0 = time.time()
        with bsf.BlockWriter(tmp, meta) as w:
            w.add_table('grid_transitions_v2', list(self.COLUMNS),
                        ['run_key', 'axis', 'ia', 'it', 'iz'], codes=codes,
                        partition={'column': 'status', 'common': [0]}, derive=derive)
            for rk in sorted(self.runs.values()):
                rows = self._v2_rows(rk)
                for i in range(0, len(rows), 16384):
                    w.append('grid_transitions_v2', rows[i:i + 16384])
                counts[rk] = len(rows)
            w.flush_table('grid_transitions_v2')
        tmp.replace(dst)
        # read back: row count, all keys, spot lookups
        with bsf.BlockReader(dst) as r:
            n = r.row_count('grid_transitions_v2')
            bad = 0
            rng = np.random.default_rng(3)
            for rk in sorted(self.runs.values()):
                rows = self._v2_rows(rk)
                for i in rng.choice(len(rows), 50, replace=False):
                    got = r.lookup('grid_transitions_v2', rows[i][:5])
                    if got is None or tuple(got) != tuple(rows[i]):
                        bad += 1
        info = {'rows': n, 'per_run': dict(counts), 'bytes': dst.stat().st_size,
                'seconds': time.time() - t0, 'spot_lookup_mismatch': bad,
                'expected_rows': 2 * 3_510_930}
        info['passed'] = n == 2 * 3_510_930 and bad == 0
        if info['passed']:
            # the per-run endpoint arrays are intermediate: every row is now in the .fxcb
            for p in self.out.glob('endpoint_v2_*.npy'):
                p.unlink()
            info['intermediate_npy_removed'] = True
        self.mark('store', info)
        self.log(json.dumps(info, indent=1, default=str))
        if not info['passed']:
            raise RuntimeError('A transitions_v2.fxcb ellenőrzése nem sikerült.')

    def _v2_rows(self, rk):
        """All V2 rows of one run, sorted by key, as python tuples in COLUMNS order."""
        shp = self.shape
        out = {}
        arr = np.load(self.out / f'endpoint_v2_{rk}.npy')
        for r in arr:
            (rk_, ax, ia, it, iz, status, flags, gst, gfl, gm, rs, lb, st, fl, gs, blb, org) = r
            ax, ia, it, iz = int(ax), int(ia), int(it), int(iz)
            out[(ax, ia, it, iz)] = (int(status), int(flags), int(gst), int(gfl), int(gm), int(rs),
                                     float(lb), int(st), int(fl), int(gs),
                                     None if np.isnan(blb) else float(blb), int(org))
        oldv = {(a, i, t, z): (st, fl, gs, blb, org) for a, i, t, z, st, fl, gs, blb, org in
                self.odb.execute('SELECT axis, ia, it, iz, status, flags, geo_status, bound_lb, '
                                 'origin FROM grid_transitions WHERE run_key=?', (rk,))}
        travel = {}
        for (ax, ia, it, iz, status, flags, gst, gfl, gm, rs, lb, tr) in self.db.execute(
                'SELECT axis, ia, it, iz, status, flags, geo_status, geo_flags, geo_method, '
                'reason, bound_lb, travel_mm FROM edge_results WHERE run_key=?', (rk,)):
            st, fl, gs, blb, org = oldv[(ax, ia, it, iz)]
            out[(ax, ia, it, iz)] = (status, flags, gst, gfl, gm, rs, lb, st, fl, gs, blb, org)
            travel[(ax, ia, it, iz)] = tr
        rule = self.db.execute('SELECT rule FROM runs WHERE run_key=?', (rk,)).fetchone()[0]
        T = {a: dict(((ia, it), tr) for ia, it, tr in self.db.execute(
            'SELECT ia, it, travel_mm FROM shapes WHERE rule=? AND axis=?', (rule, a)))
            for a in AXES}
        rows = []
        for key in sorted(out):
            ax, ia, it, iz = key
            (status, flags, gst, gfl, gm, rs, lb, st, fl, gs, blb, org) = out[key]
            nb = old.neighbour(shp, AXES[ax], ia, it, iz)
            tr = travel.get(key, T[AXES[ax]].get((ia, it)))
            rows.append((rk, ax, ia, it, iz, old.state_id(shp, ia, it, iz),
                         old.state_id(shp, *nb), status, flags, gst, gfl, gm, rs, lb, tr,
                         st, fl, gs, blb, org))
        if len(rows) != len(oldv):
            raise RuntimeError(f'run {rk}: {len(rows)} V2 sor, {len(oldv)} régi')
        return rows

    # -- report -------------------------------------------------------------------------
    def phase_report(self):
        self.require('store')
        summ = {'run_id': self.run_id, 'qualification': QUALIFICATION,
                'bound_version': mb.BOUND_VERSION, 'fingerprint': self.fingerprint,
                'phases': {r[0]: json.loads(r[1]) for r in
                           self.db.execute('SELECT step, value FROM progress')}}
        with bsf.BlockReader(self.out / 'transitions_v2.fxcb') as r:
            raw = r.read_columns('grid_transitions_v2', ['run_key', 'status', 'geo_status',
                                                         'flags', 'old_status', 'geo_method',
                                                         'reason'])
            st = {c: np.asarray(v[0], dtype=np.int64) for c, v in raw.items()}
        runs = {rk: (rule, pos) for (rule, pos), rk in self.runs.items()}
        rk_rule = np.array([mt.RULES.index(runs[int(k)][0]) for k in st['run_key']])
        tab = {}
        for ri, rule in enumerate(mt.RULES):
            m = rk_rule == ri
            s, o, g, f = st['status'][m], st['old_status'][m], st['geo_status'][m], st['flags'][m]
            tab[rule] = {
                'edges': int(m.sum()),
                'status': {mt.STATUSES[k]: int((s == k).sum()) for k in range(5)},
                'old_status': {mt.STATUSES[k]: int((o == k).sum()) for k in range(5)},
                'geo_status': {mt.STATUSES[k]: int((g == k).sum()) for k in range(5)},
                'geometry_ok': int(((f & CERT['GEOMETRY_OK']) > 0).sum()),
                'fully_checked': int(((f & CERT_ALL & ~CERT['KINEMATIC_UNCHECKED'])
                                      == (CERT_ALL & ~CERT['KINEMATIC_UNCHECKED'])).sum()),
                'kinematic_unchecked': int(((f & CERT['KINEMATIC_UNCHECKED']) > 0).sum()),
                'separation': int(((f & mb.F_SEPARATION) > 0).sum()),
                'geom_v1_only': int(((f & mb.F_GEOM_V1_ONLY) > 0).sum()),
                'transitions': {f'{mt.STATUSES[a]}->{mt.STATUSES[b]}': int(((o == a) & (s == b))
                                                                         .sum())
                                for a in range(5) for b in range(5)
                                if ((o == a) & (s == b)).any()},
                'geo_method': {k: int((st['geo_method'][m] == v).sum())
                               for k, v in GEO_METHODS.items()},
            }
        summ['results'] = tab
        summ['old_files_unchanged'] = {
            str(p.relative_to(ROOT)): file_sha256(p) == self.base[str(p.relative_to(ROOT))]
            for p in (OLD_DB, OLD_FXCB)}
        # TASK-02.7.6A.1 audit: the last write to requalification.sqlite (this phase's own
        # progress row) is committed and the connection closed BEFORE the file hashes are
        # taken; otherwise the summary would describe the pre-commit file.
        self.mark('report', {'passed': all(summ['old_files_unchanged'].values())})
        summ['phases']['report'] = self.get('report')
        self.db.close()
        self.db = None
        summ['files'] = {p.name: {'bytes': p.stat().st_size, 'sha256': file_sha256(p)}
                         for p in sorted(self.out.iterdir()) if p.suffix in ('.sqlite', '.fxcb')}
        summ['files_hashed_after_final_commit'] = True
        (self.out / 'requalification_summary.json').write_text(
            json.dumps(summ, indent=1, ensure_ascii=False, default=str))
        self.log(json.dumps(tab, indent=1))


PHASES = ('verify', 'math', 'known', 'unresolved', 'profiles', 'control', 'full', 'store',
          'report')


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('phase', choices=PHASES + ('all',))
    ap.add_argument('--processes', type=int, default=4)
    args = ap.parse_args()
    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    q = Requalify(args, log=lambda *a: print(*a, flush=True))
    print(f'futásazonosító: {q.run_id} → {q.out}', flush=True)
    phases = PHASES if args.phase == 'all' else (args.phase,)
    try:
        for ph in phases:
            t0 = time.time()
            print(f'== {ph} ==', flush=True)
            getattr(q, f'phase_{ph}')()
            print(f'   {ph}: {time.time() - t0:.0f} s', flush=True)
    except Interrupted as exc:
        print(str(exc), flush=True)
        sys.exit(130)


if __name__ == '__main__':
    main()
