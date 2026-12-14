#!/usr/bin/env python3
"""TASK-02.7.6B – continuous simultaneous 5-axis motion validation campaign.

Commands (output: headless_results/task_02_07_06b/<machine_fingerprint>/<run_id>/)
  baseline     read-only geometry / source gate → GEOMETRY_BASELINE_CHECK.json, run_config.json
               (BLOCKED, exit 2, if the active profile contradicts geometry decision (a))
  regression   fixed-head TASK-02.7.6A.1 targeted regression + X / Y / Z / simultaneous
               stages → regression_results.json
  determinism  serial (twice) vs parallel evaluation of the same segments
  bench N      staged benchmark tier (100 / 1000 / 10000), checkpointed, SIGINT/SIGTERM safe,
               resumable with the same fingerprint → benchmark.json
  interrupt    checkpoint test: interrupt a tier, refuse a foreign fingerprint, resume
  unit         the new unit tests (core/machine/test_motion_5d.py)
  tests        every existing test suite with exit codes (full regression)
  verify       protected sources / profile / reference results / Klipper files unchanged
  gate1        gate I: baseline, API, bound, targeted regression, unit tests, 100 + 1000
  gate2        gate II: 10000, determinism, full regression, verify → motion_5d_summary.json
  report       TASK-02_07_06B_REPORT.md
Nothing here writes to the profile, the geometry, the kinematics, earlier results or the
Klipper files; no G-code, no machine motion, no optimisation, no 5D state grid.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import resource
import signal
import sqlite3
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
if str(SOURCE) not in sys.path:
    sys.path.insert(0, str(SOURCE))

from core.machine import boundary_search as bs                      # noqa: E402
from core.machine import head_position_search as hp                 # noqa: E402
from core.machine import machine_profiles as mp                     # noqa: E402
from core.machine import motion_5d as m5                            # noqa: E402
from core.machine import motion_5d_bound as m5b                     # noqa: E402
from core.machine import motion_bound as mb                         # noqa: E402
from core.machine import motion_transition as mt                    # noqa: E402

FP = m5.EXPECTED_FINGERPRINT
HR = ROOT / 'headless_results'
OUT_BASE = Path(os.environ.get('T027_6B_OUT_BASE', HR / 'task_02_07_06b' / FP))
A_DB = HR / 'task_02_07_06a' / FP / 'mtrun-df53c9ed31c06f63cb9e' / 'transitions.sqlite'
A1_DIR = HR / 'task_02_07_06a_1' / FP / 'mtq-955a72e14e1052aa4f2c'
A1_DB = A1_DIR / 'requalification.sqlite'
A1_BASELINE = HR / 'task_02_07_06a_1' / 'baseline_sha256.txt'
KLIPPER_DIR = Path.home() / 'Downloads' / 'config'
GENERATOR_VERSION = '1'
SEED = 20261125
TIERS = (100, 1000, 10000)
CHUNK = 25
S = 'versions/v2.0.11/source/core'
NEW_FILES = (f'{S}/machine/motion_5d.py', f'{S}/machine/motion_5d_bound.py',
             f'{S}/machine/test_motion_5d.py', 'scripts/task_02_07_06b.py')
INSPECTED = {   # spec §1: the implementations read before the change
    'kinematics.py (TriPointBed, GantryBeam, MachineSimulator)': f'{S}/machine/kinematics.py',
    'radial_geometry.py': f'{S}/machine/radial_geometry.py',
    'motion_transition.py (TASK-02.7.6A)': f'{S}/machine/motion_transition.py',
    'motion_bound.py (GEOM_BOUND_V2)': f'{S}/machine/motion_bound.py',
    'boundary_search.py': f'{S}/machine/boundary_search.py',
    'head_position_search.py': f'{S}/machine/head_position_search.py',
    'machine_geometry.py (registry, connection zones)': f'{S}/machine/machine_geometry.py',
    'machine_profiles.py': f'{S}/machine/machine_profiles.py',
    'logcode/codebook.py': f'{S}/logcode/codebook.py',
    'logcode/blockstore.py': f'{S}/logcode/blockstore.py',
    'v1.2 profile JSON': 'versions/v2.0.11/config/fiveaxis_machine_geometry_v1_2.json',
    'A.1 requalify script': 'scripts/task_02_07_06a_1_requalify.py',
    'A.1 closing audit script': 'scripts/task_02_07_06a_1_closing_audit.py',
    'A.1 closing audit zip': 'headless_results/task_02_07_06a_1/closing_audit/20261125T094557Z/'
                             'TASK-02_07_06A_1_closing_audit.zip',
    'A.1 report': 'TASK-02_07_06A_1_REPORT.md',
    'A.1 math proof': 'TASK-02_07_06A_1_MATH_PROOF.md',
    'CONFIG-SYNC-01 rev1 comparison': 'headless_results/config_sync_01/'
                                      'COMPARISON_REV1_config-v1.2.json',
}
PROTECTED = {
    **{k: v for k, v in INSPECTED.items() if not k.startswith(('A.1 report', 'A.1 math'))},
    'machine_config.py': f'{S}/machine/machine_config.py',
    'collision.py': f'{S}/machine/collision.py',
    'simplified_map.py': f'{S}/machine/simplified_map.py',
    'klipper_config.py': f'{S}/machine/klipper_config.py',
    'klipper_profile_sync.py': f'{S}/machine/klipper_profile_sync.py',
    'root slicer': 'core/slicer.py',
    '02.7.6A transitions.sqlite': str(A_DB.relative_to(ROOT)),
    'A.1 requalification.sqlite': str(A1_DB.relative_to(ROOT)),
    'A.1 transitions_v2.fxcb': str((A1_DIR / 'transitions_v2.fxcb').relative_to(ROOT)),
    'LOG-CODE-01 transitions.fxcb': 'headless_results/log_code_01/mtrun-df53c9ed31c06f63cb9e/'
                                    'transitions.fxcb',
}
STOP = {'flag': False, 'signal': None}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def utc():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def jdump(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, default=str)


def wj(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str))
    os.replace(tmp, path)


def rj(path):
    return json.loads(Path(path).read_text()) if Path(path).is_file() else None


def ro(path):
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True)


def rss_peak_mb():
    self_ = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    kids = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    div = 1024 * 1024 if sys.platform == 'darwin' else 1024
    return round(self_ / div, 1), round(kids / div, 1)


def klipper_state():
    if not KLIPPER_DIR.is_dir():
        return {}
    return {p.name: sha256(p) for p in sorted(KLIPPER_DIR.iterdir()) if p.is_file()}


def _on_signal(signum, _frame):
    STOP['flag'], STOP['signal'] = True, signum


def canonical(ev_json):
    d = dict(ev_json)
    d.pop('runtime_s', None)
    return d


# ---------------------------------------------------------------------------
# run context
# ---------------------------------------------------------------------------

class Run:
    def __init__(self):
        self.engine = m5.Motion5DEngine()
        self.identity = self.engine.identity
        payload = {'task': 'TASK-02.7.6B', 'identity': self.identity,
                   'engine_sha256': self.engine.engine_sha256,
                   'bound_5d_sha256': m5b.module_sha256(),
                   'bound_v2_sha256': mb.module_sha256(),
                   'settings': self.engine.settings.to_json(),
                   'generator_version': GENERATOR_VERSION, 'seed': SEED, 'tiers': TIERS}
        self.fingerprint = payload
        self.run_id = 'm5d-' + hashlib.sha256(jdump(payload).encode()).hexdigest()[:20]
        self.out = OUT_BASE / self.run_id
        self.out.mkdir(parents=True, exist_ok=True)

    def config(self):
        return {'created_utc': utc(), 'run_id': self.run_id, 'fingerprint': self.fingerprint,
                'profile': self.identity['machine_profile'],
                'rules': list(m5.RULES), 'primary_rule': m5.JOINT_LINEAR_5D,
                'generator': generator_spec(), 'chunk': CHUNK,
                'qualification': m5.QUALIFICATION,
                'controller_execution': m5.CONTROLLER_EXECUTION,
                'python': sys.version.split()[0], 'numpy': np.__version__,
                'cpu_count': os.cpu_count()}


# ---------------------------------------------------------------------------
# baseline gate
# ---------------------------------------------------------------------------

def source_snapshot():
    files = sorted([*SOURCE.joinpath('core').rglob('*.py'), *ROOT.joinpath('scripts').glob('*.py'),
                    *ROOT.joinpath('tests').glob('*.py'), ROOT / 'core' / 'slicer.py'])
    return {str(p.relative_to(ROOT)): sha256(p) for p in files if p.is_file()}


def cmd_baseline(run, _args):
    eng = run.engine
    base = eng.baseline
    inspected = {}
    for name, rel in INSPECTED.items():
        p = ROOT / rel
        inspected[name] = {'path': rel, 'exists': p.is_file(),
                           'sha256': sha256(p) if p.is_file() else None}
    a1 = {}
    if A1_BASELINE.is_file():
        for line in A1_BASELINE.read_text().splitlines():
            if line.strip():
                h, p = line.split(None, 1)
                a1[p.strip()] = h
    a1_check = {}
    for rel, h in a1.items():
        p = ROOT / rel
        now = sha256(p) if p.is_file() else None
        note = ''
        if rel.endswith('logcode/codebook.py'):
            note = 'A.1-ben csak hozzáfűzés történt (7244…→678e…); a referencia az A.1 utáni érték'
            h = None
        a1_check[rel] = {'a1_before': h, 'now': now,
                         'unchanged_since_a1': (now == h) if h else None, 'note': note}
    codebook_now = inspected['logcode/codebook.py']['sha256']
    code_hits = {}
    for name, rel in (('GantryBeam', f'{S}/machine/kinematics.py'),
                      ('_beam_frame', f'{S}/machine/machine_geometry.py'),
                      ('connection_zones', f'{S}/machine/machine_geometry.py'),
                      ('CertifiedMotionChecker', f'{S}/machine/motion_bound.py')):
        lines = (ROOT / rel).read_text().splitlines()
        code_hits[name] = [f'{rel}:{i + 1}' for i, ln in enumerate(lines)
                           if f'class {name}' in ln or f'def {name}' in ln or
                           (name == 'connection_zones' and 'connection_zones' in ln and
                            'def ' in ln)][:3]
    cs = rj(HR / 'config_sync_01' / 'COMPARISON_REV1_config-v1.2.json') or {}
    interp = cs.get('interpretation', {})
    checks = dict(base['checks'])
    checks['inspected_sources_exist'] = all(v['exists'] for v in inspected.values())
    checks['a1_modules_unchanged'] = all(v['unchanged_since_a1'] in (True, None)
                                         for v in a1_check.values())
    checks['codebook_is_a1_final'] = codebook_now.startswith('678e202c58b405bd')
    passed = all(checks.values())
    out = {
        'created_utc': utc(), 'task': 'TASK-02.7.6B', 'run_id': run.run_id,
        'status': 'PASS' if passed else 'BLOCKED',
        'decision': '(a) – a 420 mm-es híd X irányban ível át, Y irányban mozog; head_y = '
                    'beam_y − 10 mm; GantryBeam(axis="x", head_offset_mm=-10); világ +Z lefelé',
        'superseded_task_description': {
            'status': 'SUPERSEDED_TASK_DESCRIPTION', 'text': m5.SUPERSEDED_TASK_DESCRIPTION,
            'not_a_profile_error': True},
        'identity': run.identity, 'profile_sha256': run.identity['config_sha256'],
        'machine_fingerprint': run.identity['machine_fingerprint'],
        'geometry': {k: v for k, v in base.items() if k not in ('checks', 'passed')},
        'checks': checks,
        'inspected_sources': inspected, 'code_locations': code_hits,
        'a1_reference_hashes': a1_check,
        'config_sync_01': {'source': 'headless_results/config_sync_01/'
                                     'COMPARISON_REV1_config-v1.2.json',
                           'config_sync_status': interp.get('config_sync_status'),
                           'virtual_motion_depends_on_klipper':
                               interp.get('virtual_motion_depends_on_klipper'),
                           'note': 'a Klipper printer.cfg szándékosan egyszerűsített; a '
                                   'kinematika forrása a v1.2 profil (EXPECTED_CONFIG_DIFFERENCE)'},
        'engine': run.engine.method, 'pairs': [vars(p) for p in eng.pairs],
        'excluded_pairs': eng.excluded, 'unchecked_components': eng.unchecked,
        'source_snapshot': source_snapshot(), 'klipper_files': klipper_state(),
        'protected_sha256': {k: (sha256(ROOT / v) if (ROOT / v).is_file() else None)
                             for k, v in PROTECTED.items()}}
    wj(run.out / 'GEOMETRY_BASELINE_CHECK.json', out)
    wj(run.out / 'run_config.json', run.config())
    print('baseline', out['status'], {k: v for k, v in checks.items() if not v})
    return 0 if passed else 2


# ---------------------------------------------------------------------------
# segment generator (deterministic per index; no grid)
# ---------------------------------------------------------------------------

KIND_WEIGHTS = (('short', 0.40), ('medium', 0.20), ('long', 0.15), ('x_only', 0.08),
                ('y_only', 0.08), ('z_only', 0.09))


def generator_spec():
    return {'version': GENERATOR_VERSION, 'seed': SEED, 'kinds': dict(KIND_WEIGHTS),
            'state': 'head XY uniform 0…420; tilt 30·sqrt(U)°, azimuth U(0,360); common '
                     'actuator shift: 50 % near the nozzle (Z ≤ 60), 50 % over the reachable '
                     'range; short: |ΔXY| ≤ 20 mm, |ΔZk| ≤ 2 mm; medium: ≤ 100 / ≤ 15 mm; '
                     'long: two independent states; *_only: one axis group',
            'rule': m5.JOINT_LINEAR_5D, 'rng': 'numpy default_rng([seed, index])'}


def _random_state(eng, rng):
    bed = eng.bed
    for _ in range(64):
        t = 30.0 * math.sqrt(rng.random())
        a = 360.0 * rng.random()
        off = bed._tilt_offsets(t, a)
        lo, hi = eng.lower - off.min(), eng.upper - off.max()
        if lo > hi:
            continue
        if rng.random() < 0.5:
            hi = min(hi, max(lo, 60.0 - off.max()))
        shift = lo + (hi - lo) * rng.random()
        m = off + shift
        try:
            bed.forward_kinematics(m)
        except ValueError:
            continue
        return (420.0 * rng.random(), 420.0 * rng.random()) + tuple(float(v) for v in m)
    raise RuntimeError('nem sikerült érvényes állapotot sorsolni')


def make_segment(eng, index, rule=m5.JOINT_LINEAR_5D):
    rng = np.random.default_rng([SEED, int(index)])
    r = rng.random()
    acc = 0.0
    kind = KIND_WEIGHTS[-1][0]
    for k, w in KIND_WEIGHTS:
        acc += w
        if r < acc:
            kind = k
            break
    q0 = _random_state(eng, rng)
    if kind == 'long':
        q1 = _random_state(eng, rng)
    else:
        dxy, dz = {'short': (20.0, 2.0), 'medium': (100.0, 15.0)}.get(kind, (200.0, 20.0))
        d = np.r_[rng.uniform(-dxy, dxy, 2), rng.uniform(-dz, dz, 3)]
        if kind == 'x_only':
            d[1:] = 0.0
        elif kind == 'y_only':
            d[0] = 0.0
            d[2:] = 0.0
        elif kind == 'z_only':
            d[:2] = 0.0
            d[2:] = rng.uniform(-dz, dz) + rng.uniform(-2.0, 2.0, 3)
        q1 = tuple(float(v) for v in np.asarray(q0) + d)
    return kind, eng.segment(q0, q1, rule, path_id=f'bench:{index}')


# ---------------------------------------------------------------------------
# workers
# ---------------------------------------------------------------------------

_W = {}


def _worker_init():
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    _W['eng'] = m5.Motion5DEngine()


def _eval_job(job):
    eng = _W['eng']
    out = []
    for key, seg_json in job:
        seg = m5.Motion5DSegment(**seg_json)
        out.append((key, eng.evaluate(seg).to_json()))
    return out


def _bench_job(job):
    eng = _W['eng']
    rule, indices = job
    out = []
    for i in indices:
        kind, seg = make_segment(eng, i, rule)
        t0 = time.perf_counter()
        ev = eng.evaluate(seg)
        dt = time.perf_counter() - t0
        out.append({'i': i, 'kind': kind, 'id': seg.segment_id, 'status': ev.status,
                    'certs': ev.certificates, 'flags': ev.flag_bits, 'samples': ev.samples,
                    'lb': ev.certified_slack_lb_mm, 'min': ev.observed_min_slack_mm,
                    'seconds': dt, 'cert': ev.certificate() if ev.status != m5.NO_DETECTED_VIOLATION
                    else None, 'q0': seg.q0, 'q1': seg.q1})
    return out


def _dense_job(job):
    eng = _W['eng']
    out = []
    for i, rule, n in job:
        _, seg = make_segment(eng, i, rule)
        ev = eng.evaluate(seg)
        if ev.status != m5.NO_DETECTED_VIOLATION:
            continue
        at, _, _ = eng._path(seg, exact=True)
        vals = [at(k / (n - 1)) for k in range(n)]
        dmin = min(s.slack for s in vals if s.slack is not None)
        out.append({'i': i, 'lb': ev.certified_slack_lb_mm, 'dense_min': dmin,
                    'ok': dmin >= ev.certified_slack_lb_mm - 1e-9 and dmin >= -eng.tol})
    return out


def pool(n=None):
    from multiprocessing import get_context
    return get_context('spawn').Pool(n or max(1, (os.cpu_count() or 2) - 1),
                                      initializer=_worker_init)


# ---------------------------------------------------------------------------
# regression: fixed head (02.7.6A.1) + stages
# ---------------------------------------------------------------------------

def _motors_from_pose(eng, a, t, zw):
    zm = float(eng.profile.world_to_model(np.array([[0.0, 0.0, zw]]))[0, 2])
    st = eng.bed.inverse_kinematics(zm, t, a % 360.0)
    eng.bed.forward_kinematics(st.actuators)
    return tuple(float(v) for v in st.actuators)


def _rule5(rule3):
    return m5.JOINT_LINEAR_5D if rule3 == mt.JOINT_LINEAR else m5.POSE_LINEAR_5D


def _same_status(old, new):
    if old == new:
        return True
    return old == mt.ACTUATOR_LIMIT and new in (m5.ACTUATOR_LIMIT, m5.MECHANICAL_LIMIT)


def fixed_head_regression(run, p):
    eng = run.engine
    a, a1 = ro(A_DB), ro(A1_DB)
    pos = {name: (hx, hy) for _, _, name, hx, hy, _, _ in a1.execute('SELECT * FROM runs')}
    final = {(c, r): (s, ms) for c, r, s, ms in a1.execute(
        'SELECT case_id, rule, status, min_slack FROM case_results')}
    jobs, meta = [], {}
    rows = a.execute(
        "SELECT c.case_id, c.kind, c.position, c.a0, c.t0, c.z0, c.a1, c.t1, c.z1, r.rule "
        "FROM case_transitions c JOIN runs r USING (run_key) WHERE r.campaign='regression' "
        "ORDER BY r.rule, c.case_id").fetchall()
    for cid, kind, name, pa0, pt0, pz0, pa1, pt1, pz1, rule in rows:
        hx, hy = pos[name]
        m0, m1 = _motors_from_pose(eng, pa0, pt0, pz0), _motors_from_pose(eng, pa1, pt1, pz1)
        seg = eng.segment((hx, hy) + m0, (hx, hy) + m1, _rule5(rule), path_id=f'case:{cid}')
        key = f'case|{cid}|{rule}'
        jobs.append((key, seg.to_json()))
        exp, ems = final[(cid, rule)]
        meta[key] = {'kind': kind, 'position': name, 'rule': rule, 'expected': exp,
                     'a1_min_slack': ems}
    pockets = a1.execute('SELECT rule, position, axis, ia, it, iz, actuator, v2_status, '
                         'joint_v2_status FROM pocket_regression').fetchall()
    kf = {(r, ps, ax, ia, it, iz): (a0_, t0_, z0_, a1_, t1_, z1_) for
          r, ps, ax, ia, it, iz, a0_, t0_, z0_, a1_, t1_, z1_ in a.execute(
              'SELECT rule, position, axis, ia, it, iz, a0, t0, z0, a1, t1, z1 FROM '
              'kinematic_findings')}
    for rule, name, ax, ia, it, iz, act, v2s, jv2s in pockets:
        a0_, t0_, z0_, a1_, t1_, z1_ = kf[(rule, name, ax, ia, it, iz)]
        hx, hy = pos[name]
        m0, m1 = _motors_from_pose(eng, a0_, t0_, z0_), _motors_from_pose(eng, a1_, t1_, z1_)
        for r3, exp in ((mt.POSE_LINEAR, v2s), (mt.JOINT_LINEAR, jv2s)):
            seg = eng.segment((hx, hy) + m0, (hx, hy) + m1, _rule5(r3),
                              path_id=f'pocket:{name}:{ax}:{ia}:{it}:{iz}')
            key = f'pocket|{name}|{ax}|{ia}|{it}|{iz}|{r3}'
            jobs.append((key, seg.to_json()))
            meta[key] = {'kind': 'pocket', 'position': name, 'rule': r3, 'expected': exp,
                         'actuator': act}
    for (rk, rule, name, ax, ia, it, iz, hxy, sm, em, st, lb) in a1.execute(
            'SELECT run_key, rule, position, axis, ia, it, iz, head_xy, start_motors, '
            'end_motors, status, proven_lb FROM unresolved_review ORDER BY run_key, axis, ia, '
            'it, iz'):
        hx, hy = json.loads(hxy)
        seg = eng.segment((hx, hy) + tuple(json.loads(sm)), (hx, hy) + tuple(json.loads(em)),
                          _rule5(rule), path_id=f'unresolved:{rk}:{ax}:{ia}:{it}:{iz}')
        key = f'unres|{rk}|{ax}|{ia}|{it}|{iz}'
        jobs.append((key, seg.to_json()))
        meta[key] = {'kind': 'requalified_331', 'position': name, 'rule': rule, 'expected': st,
                     'a1_proven_lb': lb}
    results = {}
    t0 = time.time()
    chunks = [jobs[i:i + 8] for i in range(0, len(jobs), 8)]
    for out in p.imap(_eval_job, chunks):
        for key, ev in out:
            results[key] = ev
    stats, diffs, max_dslack = Counter(), [], 0.0
    lb_min = math.inf
    for key, ev in results.items():
        mt_ = meta[key]
        ok = _same_status(mt_['expected'], ev['status'])
        if mt_['kind'] == 'pocket' and mt_['rule'] == mt.JOINT_LINEAR:
            ok = ev['status'] != m5.ACTUATOR_LIMIT and mt_['expected'] != mt.ACTUATOR_LIMIT
        if mt_.get('a1_min_slack') is not None and ev['observed_min_slack_mm'] is not None:
            max_dslack = max(max_dslack, abs(ev['observed_min_slack_mm'] - mt_['a1_min_slack']))
        if mt_['kind'] == 'requalified_331' and ev['certified_slack_lb_mm'] is not None:
            lb_min = min(lb_min, ev['certified_slack_lb_mm'])
        stats[(mt_['kind'], mt_['rule'], mt_['expected'], ev['status'])] += 1
        if not ok:
            diffs.append({'key': key, **mt_, 'status': ev['status'], 'flags': ev['flags'],
                          'reason': ev['reason']})
    by = defaultdict(Counter)
    for (kind, rule, exp, got), n in stats.items():
        by[f'{kind}:{rule}'][f'{exp}→{got}'] += n
    viol = Counter()
    for key, ev in results.items():
        mt_ = meta[key]
        if mt_['kind'] in ('sliver', 'g3', 'tie', 'pocket'):
            viol[(mt_['rule'], ev['status'])] += 1
    target = {
        'JOINT clearance (sliver)': sum(1 for k, ev in results.items()
                                        if meta[k]['kind'] == 'sliver' and
                                        meta[k]['rule'] == mt.JOINT_LINEAR and
                                        ev['status'] == m5.CLEARANCE_VIOLATION),
        'JOINT actuator (all cases)': sum(1 for k, ev in results.items()
                                          if meta[k]['rule'] == mt.JOINT_LINEAR and
                                          meta[k]['kind'] != 'requalified_331' and
                                          ev['status'] in (m5.ACTUATOR_LIMIT,
                                                           m5.MECHANICAL_LIMIT)),
        'POSE clearance (sliver)': sum(1 for k, ev in results.items()
                                       if meta[k]['kind'] == 'sliver' and
                                       meta[k]['rule'] == mt.POSE_LINEAR and
                                       ev['status'] == m5.CLEARANCE_VIOLATION),
        'POSE actuator (pockets)': sum(1 for k, ev in results.items()
                                       if meta[k]['kind'] == 'pocket' and
                                       meta[k]['rule'] == mt.POSE_LINEAR and
                                       ev['status'] == m5.ACTUATOR_LIMIT),
        'requalified_331 NDV': sum(1 for k, ev in results.items()
                                   if meta[k]['kind'] == 'requalified_331' and
                                   ev['status'] == m5.NO_DETECTED_VIOLATION),
        'ties CLEARANCE (both rules)': sum(1 for k, ev in results.items()
                                           if meta[k]['kind'] == 'tie' and
                                           ev['status'] == m5.CLEARANCE_VIOLATION),
    }
    expected_target = {'JOINT clearance (sliver)': 10, 'JOINT actuator (all cases)': 0,
                       'POSE clearance (sliver)': 13, 'POSE actuator (pockets)': 13,
                       'requalified_331 NDV': 331, 'ties CLEARANCE (both rules)': 146}
    return {
        'source': {'cases': str(A_DB.relative_to(ROOT)), 'a1': str(A1_DB.relative_to(ROOT))},
        'note': 'a célzott A.1-esetek rögzített fejjel (ΔX = ΔY = 0), az új 5D motorral; '
                'teljes, többmilliós eredményegyezést ez nem állít',
        'evaluations': len(results), 'seconds': round(time.time() - t0, 1),
        'by_kind': {k: dict(v) for k, v in sorted(by.items())},
        'targets': target, 'expected_targets': expected_target,
        'targets_ok': target == expected_target,
        'status_differences': diffs, 'max_abs_min_slack_diff_mm': max_dslack,
        'requalified_331_min_certified_lb_mm': lb_min if math.isfinite(lb_min) else None,
        'passed': not diffs and target == expected_target}


def _summ(ev):
    return {k: ev[k] for k in ('status', 'certificates', 'flags', 'observed_min_slack_mm',
                               'observed_min_distance_mm', 'certified_slack_lb_mm',
                               'critical_u', 'critical_pair', 'critical_group', 'samples',
                               'intervals_checked', 'intervals_separation', 'reason',
                               'runtime_s')}


def stage_cases(run):
    """(stage, name, segment, check(ev, ctx) -> (ok, note)) – deterministic."""
    eng = run.engine
    S_ = eng.segment
    J, P = m5.JOINT_LINEAR_5D, m5.POSE_LINEAR_5D
    NDV, CLR = m5.NO_DETECTED_VIOLATION, m5.CLEARANCE_VIOLATION
    cases = []

    def add(stage, name, seg, expect, extra=None):
        cases.append((stage, name, seg, expect, extra))
    # 3 X only (head on the beam; beam Y and plate fixed)
    add('X_ONLY', 'x_free_level', S_((20, 200, 60, 60, 60), (400, 200, 60, 60, 60)), NDV,
        'beam_fixed')
    add('X_ONLY', 'x_clearance_level_4mm', S_((20, 200, 14, 14, 14), (400, 200, 14, 14, 14)), CLR)
    add('X_ONLY', 'x_near_limit_5.05mm', S_((20, 200, 15.05, 15.05, 15.05),
                                            (400, 200, 15.05, 15.05, 15.05)), NDV, 'near')
    add('X_ONLY', 'x_tie_exact_5mm', S_((100, 200, 15, 15, 15), (300, 200, 15, 15, 15)), NDV,
        'tie')
    add('X_ONLY', 'x_beam_end_limit', S_((200, 200, 60, 60, 60), (425, 200, 60, 60, 60)),
        m5.AXIS_LIMIT)
    add('X_ONLY', 'x_tilted_plate', S_((20, 200, 40, 20, 30), (400, 200, 40, 20, 30)), NDV)
    # 4 Y only (head and beam together, −10 mm kept)
    add('Y_ONLY', 'y_free_level', S_((200, 20, 60, 60, 60), (200, 400, 60, 60, 60)), NDV,
        'beam_follows')
    add('Y_ONLY', 'y_clearance_level_4mm', S_((200, 20, 14, 14, 14), (200, 400, 14, 14, 14)), CLR)
    add('Y_ONLY', 'y_workspace_limit', S_((200, 200, 60, 60, 60), (200, 425, 60, 60, 60)),
        m5.AXIS_LIMIT)
    add('Y_ONLY', 'y_tilted_plate', S_((200, 20, 30, 30, 15), (200, 400, 30, 30, 15)), None,
        'beam_follows')
    # 5 Z only: see z_only_vs_a1 (random, compared with the A.1 checker)
    add('Z_ONLY', 'z_level_up_down', S_((210, 210, 60, 60, 60), (210, 210, 20, 20, 20)), NDV)
    add('Z_ONLY', 'z_tilt_change', S_((210, 210, 20, 20, 20), (210, 210, 30, 40, 50)), NDV)
    # 6 simultaneous
    add('SIMULTANEOUS', 'compliant', S_((100, 100, 60, 60, 60), (300, 250, 80, 70, 90)), NDV)
    add('SIMULTANEOUS', 'compliant_pose_rule', S_((100, 100, 60, 60, 60), (300, 250, 80, 70, 90),
                                                  P), NDV)
    add('SIMULTANEOUS', 'hidden_interior_clearance', S_((30, 200, 20, 8, 14),
                                                        (390, 200, 8, 20, 14)), CLR, 'hidden')
    add('SIMULTANEOUS', 'same_ends_pose_rule_recorded', S_((30, 200, 20, 8, 14),
                                                           (390, 200, 8, 20, 15), P), None)
    add('SIMULTANEOUS', 'clearance_head_over_rising_plate', S_((50, 50, 40, 40, 40),
                                                               (370, 370, 12, 12, 12)), CLR)
    add('SIMULTANEOUS', 'interior_minimum_compliant', S_((50, 60, 40, 50, 30),
                                                         (340, 300, 25, 20, 45)), NDV)
    add('SIMULTANEOUS', 'actuator_end_below_7', S_((100, 100, 60, 60, 60), (150, 120, 6.5, 60, 60)),
        m5.ACTUATOR_LIMIT)
    add('SIMULTANEOUS', 'mechanical_tilt_over_30', S_((100, 100, 60, 60, 60), (150, 120, 20, 250, 60)),
        m5.MECHANICAL_LIMIT)
    add('SIMULTANEOUS', 'axis_x_over_420', S_((100, 100, 60, 60, 60), (430, 120, 61, 60, 60)),
        m5.AXIS_LIMIT)
    add('SIMULTANEOUS', 'near_limit_level_moving_head', S_((50, 50, 15.05, 15.05, 15.05),
                                                           (370, 370, 15.05, 15.05, 15.05)), NDV,
        'near')
    add('SIMULTANEOUS', 'tie_moving_head', S_((60, 80, 15, 15, 15), (350, 330, 15, 15, 15)), NDV,
        'tie')
    add('SIMULTANEOUS', 'zero_length', S_((210, 210, 20, 20, 20), (210, 210, 20, 20, 20)), NDV,
        'zero')
    rev = S_((50, 60, 40, 50, 30), (340, 300, 25, 20, 45))
    add('SIMULTANEOUS', 'reversed', rev.reversed(), NDV, ('reversed', rev))
    add('SIMULTANEOUS', 'numeric_edge_tilted_tie', S_((210, 210, 20, 20, 20),
                                                      (210, 210, 20, 20, 20 + 1e-12)), NDV)
    add('SIMULTANEOUS', 'pose_ambiguous_180', S_((210, 210, 30, 40, 50), (150, 250, 60, 45, 30),
                                                 P), m5.UNRESOLVED, 'pose_ambiguous')
    add('SIMULTANEOUS', 'joint_same_ends_as_ambiguous', S_((210, 210, 30, 40, 50),
                                                           (150, 250, 60, 45, 30)), None)
    # POSE interior actuator pocket (02.7.6A NE pocket) with the head moving
    a = ro(A_DB)
    row = a.execute("SELECT position, a0, t0, z0, a1, t1, z1 FROM kinematic_findings WHERE "
                    "position='NE' ORDER BY axis, ia, it, iz LIMIT 1").fetchone()
    if row:
        name, pa0, pt0, pz0, pa1, pt1, pz1 = row
        m0, m1 = _motors_from_pose(eng, pa0, pt0, pz0), _motors_from_pose(eng, pa1, pt1, pz1)
        add('SIMULTANEOUS', 'pose_interior_actuator_pocket_moving_head',
            S_((380, 380) + m0, (400, 395) + m1, P), m5.ACTUATOR_LIMIT)
        add('SIMULTANEOUS', 'joint_same_pocket_moving_head', S_((380, 380) + m0, (400, 395) + m1),
            None, 'not_actuator')
    # non-monotonic actuators under POSE (azimuth sweep at 10°)
    zm = float(eng.bed.forward_kinematics(np.array([120.0, 120.0, 120.0])).center_z)
    q0 = (60.0, 60.0) + tuple(float(v) for v in eng.bed.inverse_kinematics(zm, 10.0, 0.0).actuators)
    q1 = (360.0, 300.0) + tuple(float(v) for v in
                                eng.bed.inverse_kinematics(zm, 10.0, 150.0).actuators)
    add('SIMULTANEOUS', 'pose_nonmonotonic_actuators', S_(q0, q1, P), None, 'nonmono')
    add('SIMULTANEOUS', 'profile_mismatch', __import__('dataclasses').replace(
        S_((100, 100, 60, 60, 60), (120, 100, 60, 60, 60)), machine_fingerprint='0' * 20,
        segment_id=''), m5.INVALID_SEGMENT)
    return cases


def run_stages(run):
    eng = run.engine
    out = []
    for stage, name, seg, expect, extra in stage_cases(run):
        ev = eng.evaluate(seg).to_json()
        ok, notes = True, []
        if expect is not None and ev['status'] != expect:
            ok = False
            notes.append(f'várt {expect}')
        if ev['status'] == m5.NO_DETECTED_VIOLATION:
            ok &= all(v is True for v in ev['certificates'].values())
        if extra == 'beam_fixed':
            ys = [0.5 * (b[:, 1].min() + b[:, 1].max()) for b in
                  (eng.bodies_at(seg.state_at(u))['corexy_beam'][0] for u in (0, 0.37, 1))]
            ok &= max(abs(y - 210.0) for y in ys) < 1e-9
            notes.append(f'híd Y: {ys}')
        if extra == 'beam_follows':
            dev, ys = 0.0, []
            for u in (0.0, 0.25, 0.5, 0.75, 1.0):
                q = seg.state_at(u)
                b = eng.bodies_at(q)['corexy_beam'][0]
                ys.append((q[1], 0.5 * (b[:, 1].min() + b[:, 1].max())))
                dev = max(dev, eng.placement_deviation(q))
            ok &= all(abs(by - (hy + 10.0)) < 1e-9 for hy, by in ys) and dev < 1e-8
            notes.append(f'beam_y − head_y = {[round(by - hy, 9) for hy, by in ys]}; '
                         f'registry eltérés {dev:.2e} mm')
        if extra == 'near':
            ok &= 0.0 < ev['observed_min_slack_mm'] < 0.1 and \
                ev['certified_slack_lb_mm'] is not None and ev['certified_slack_lb_mm'] > -1e-6
        if extra == 'tie':
            ok &= 'TIE' in ev['flags']
        if extra == 'zero':
            ok &= 'ZERO_LENGTH' in ev['flags']
        if extra == 'hidden':
            ends = [eng.evaluate(eng.segment(q, q, seg.rule)).status for q in (seg.q0, seg.q1)]
            ok &= ends == [m5.NO_DETECTED_VIOLATION] * 2 and ev['critical_u'] is not None \
                and 0.0 < ev['critical_u'] < 1.0
            notes.append(f'végpontok: {ends}, kritikus u = {ev["critical_u"]}')
        if isinstance(extra, tuple) and extra[0] == 'reversed':
            fw = eng.evaluate(extra[1])
            ok &= fw.status == ev['status'] and abs(fw.observed_min_slack_mm -
                                                    ev['observed_min_slack_mm']) < 1e-9
            notes.append(f'előre {fw.status} {fw.observed_min_slack_mm}')
        if extra == 'pose_ambiguous':
            ok &= 'POSE_AMBIGUOUS' in ev['flags']
        if extra == 'not_actuator':
            ok &= ev['status'] not in (m5.ACTUATOR_LIMIT,)
        if extra == 'nonmono':
            ok &= 'ACT_NONMONOTONIC' in ev['flags']
        out.append({'stage': stage, 'name': name, 'rule': seg.rule, 'q0': seg.q0, 'q1': seg.q1,
                    'expected': expect, 'ok': bool(ok), 'notes': notes, **_summ(ev)})
    return out


def z_only_vs_a1(run, n_per_pos=10):
    """Z-only moves: the new engine vs the TASK-02.7.6A.1 CertifiedMotionChecker."""
    eng = run.engine
    a1 = ro(A1_DB)
    pos = {name: (hx, hy) for _, _, name, hx, hy, _, _ in a1.execute('SELECT * FROM runs')}
    rows, ok_all, max_d = [], True, 0.0
    for name, head in sorted(pos.items()):
        ev = hp.HeadPositionEvaluator(eng.profile, bs.SearchSettings(), head)
        cks = {r: mb.CertifiedMotionChecker(ev, mt.TransitionSettings(rule=r)) for r in mt.RULES}
        rng = np.random.default_rng([SEED, 77, sorted(pos).index(name)])
        for k in range(n_per_pos):
            q0 = _random_state(eng, rng)[2:]
            q1 = tuple(float(v) for v in np.asarray(q0) + rng.uniform(-25, 25, 3))
            for r3 in mt.RULES:
                seg = eng.segment(head + q0, head + q1, _rule5(r3))
                r5 = eng.evaluate(seg)
                try:
                    poses = []
                    for m in (q0, q1):
                        st = eng.bed.forward_kinematics(np.array(m, float))
                        zw = float(eng.profile.model_to_world(
                            np.array([st.reference_point_world]))[0, 2])
                        poses.append((st.rotation_deg, st.tilt_deg, zw))
                    r1 = cks[r3].check(*poses)
                except ValueError as exc:
                    r1 = {'status': 'ENDPOINT_INVALID', 'min_slack_mm': None, 'error': str(exc)}
                g5 = r5.certificates['GEOMETRY_OK']
                # A.1 checks only plate pairs: compare the plate groups of the 5D record
                plate_min = min((v for g, v in r5.group_min_slack_mm.items()
                                 if g in ('HEAD_TO_BED', 'BEAM_TO_BED', 'BED_TO_FRAME')),
                                default=None)
                if r1['status'] == 'ENDPOINT_INVALID':
                    # the A.1 path is undefined; 5D: a proven limit violation (an
                    # intersection found on the valid part of the path is more severe)
                    same = r5.certificates['ACTUATOR_OK'] is False or \
                        r5.certificates['MECHANICS_OK'] is False
                else:
                    a1s = r1['status']
                    same = ((a1s == mt.NO_DETECTED_VIOLATION) == (g5 is True) and
                            (a1s in (mt.CLEARANCE_VIOLATION, mt.INTERSECTION)) ==
                            (g5 is False))
                    if r1.get('min_slack_mm') is not None and plate_min is not None:
                        max_d = max(max_d, abs(r1['min_slack_mm'] - plate_min))
                ok_all &= same
                rows.append({'position': name, 'rule': r3, 'q0': q0, 'q1': q1,
                             'a1_geo_status': r1['status'], 'a1_min_slack': r1.get('min_slack_mm'),
                             'status_5d': r5.status, 'geometry_ok_5d': g5,
                             'certificates_5d': r5.certificates, 'plate_min_slack_5d': plate_min,
                             'same': same})
    ok_all &= max_d < 1e-6
    return {'segments': len(rows), 'passed': ok_all, 'max_abs_min_slack_diff_mm': max_d,
            'comparison': 'GEOMETRY_OK(5D) ↔ A.1 geometriai státusz; legkisebb asztalos '
                          'csoport-tartalék ↔ A.1 min_slack; a kinematikai igazolás külön',
            'kinematic_unresolved_5d': sum(1 for r in rows if r['status_5d'] == m5.UNRESOLVED
                                           and r['geometry_ok_5d'] is True),
            'status_pairs': dict(Counter(f"{r['a1_geo_status']}→{r['status_5d']}" for r in rows)),
            'rows': rows}


def cmd_regression(run, _args):
    t0 = time.time()
    p = pool()
    try:
        fixed = fixed_head_regression(run, p)
    finally:
        p.terminate()
    print('fixed head', fixed['passed'], fixed['targets'], round(time.time() - t0, 1), 's',
          flush=True)
    stages = run_stages(run)
    print('stages', sum(s['ok'] for s in stages), '/', len(stages), flush=True)
    zonly = z_only_vs_a1(run)
    print('z only vs A.1', zonly['passed'], zonly['status_pairs'], flush=True)
    by_stage = defaultdict(lambda: [0, 0])
    for s in stages:
        by_stage[s['stage']][0] += s['ok']
        by_stage[s['stage']][1] += 1
    out = {'created_utc': utc(), 'run_id': run.run_id, 'fixed_head_a1': fixed,
           'stages': stages, 'stage_summary': {k: {'ok': v[0], 'total': v[1]}
                                               for k, v in by_stage.items()},
           'z_only_vs_a1': zonly,
           'passed': fixed['passed'] and all(s['ok'] for s in stages) and zonly['passed'],
           'seconds': round(time.time() - t0, 1)}
    wj(run.out / 'regression_results.json', out)
    print('regression', 'PASS' if out['passed'] else 'FAIL')
    return 0 if out['passed'] else 1


# ---------------------------------------------------------------------------
# determinism
# ---------------------------------------------------------------------------

def cmd_determinism(run, args):
    n = getattr(args, 'n', None) or 300
    eng = run.engine
    segs = []
    for i in range(n):
        rule = m5.JOINT_LINEAR_5D if i % 3 else m5.POSE_LINEAR_5D
        segs.append((f'd{i}', make_segment(eng, 10_000_000 + i, rule)[1].to_json()))

    def digest(results):
        h = hashlib.sha256()
        for key, ev in sorted(results):
            h.update(key.encode())
            h.update(jdump(canonical(ev)).encode())
        return h.hexdigest()
    serial1 = [(k, eng.evaluate(m5.Motion5DSegment(**s)).to_json()) for k, s in segs]
    fresh = m5.Motion5DEngine()
    serial2 = [(k, fresh.evaluate(m5.Motion5DSegment(**s)).to_json()) for k, s in segs]
    p = pool(4)
    try:
        par = []
        for out in p.imap_unordered(_eval_job, [segs[i:i + 7] for i in range(0, len(segs), 7)]):
            par += out
    finally:
        p.terminate()
    d1, d2, d3 = digest(serial1), digest(serial2), digest(par)
    res = {'created_utc': utc(), 'segments': n, 'rules': dict(Counter(
        s['rule'] for _, s in segs)), 'serial_digest': d1, 'serial_fresh_engine_digest': d2,
        'parallel_4_workers_unordered_digest': d3, 'identical': d1 == d2 == d3,
        'statuses': dict(Counter(ev['status'] for _, ev in serial1))}
    wj(run.out / 'determinism.json', res)
    print('determinism', res['identical'], res['statuses'])
    return 0 if res['identical'] else 1


# ---------------------------------------------------------------------------
# benchmark with checkpoint
# ---------------------------------------------------------------------------

def tier_fingerprint(run, n, rule):
    return {'run_id': run.run_id, 'engine_sha256': run.engine.engine_sha256,
            'identity': run.identity, 'tier': n, 'rule': rule, 'seed': SEED,
            'generator_version': GENERATOR_VERSION, 'chunk': CHUNK}


def _percentile(xs, q):
    if not xs:
        return None
    return float(np.percentile(np.asarray(xs, float), q))


def cmd_bench(run, args, n=None, tier_name=None, rule=m5.JOINT_LINEAR_5D, processes=None,
              stop_after_s=None):
    n = int(n or args.n)
    name = tier_name or f'tier_{n}'
    ck_path = run.out / f'checkpoint_{name}.json'
    viol_path = run.out / f'violations_{name}.jsonl'
    fpr = tier_fingerprint(run, n, rule)
    ck = rj(ck_path)
    if ck is not None:
        if ck['fingerprint'] != json.loads(jdump(fpr)):
            print('A checkpoint más ujjlenyomathoz tartozik – nem folytatom.', file=sys.stderr)
            return 3
        if ck['state'] == 'COMPLETE':
            print(name, 'már kész')
            return 0
    else:
        ck = {'fingerprint': json.loads(jdump(fpr)), 'state': 'RUNNING', 'next_index': 0,
              'ids_sha256': hashlib.sha256().hexdigest(), 'ids_chain': '',
              'counts': {}, 'kinds': {}, 'runtimes': [], 'samples': [], 'violation_lines': 0,
              'wall_seconds': 0.0, 'started_utc': utc(), 'resumes': 0}
    if viol_path.exists():                       # keep only the lines the checkpoint covers
        lines = viol_path.read_text().splitlines()[:ck['violation_lines']]
        viol_path.write_text(''.join(ln + '\n' for ln in lines))
    if ck['next_index'] > 0:
        ck['resumes'] += 1
    ck['state'] = 'RUNNING'
    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    STOP['flag'] = False
    p = pool(processes)
    t_start = time.time()
    idx = list(range(ck['next_index'], n))
    chunks = [(rule, idx[i:i + CHUNK]) for i in range(0, len(idx), CHUNK)]
    unsound = []
    try:
        with open(viol_path, 'a') as vf:
            for out in p.imap(_bench_job, chunks):
                for rec in out:
                    h = hashlib.sha256((ck['ids_sha256'] + rec['id']).encode()).hexdigest()
                    ck['ids_sha256'] = h
                    ck['counts'][rec['status']] = ck['counts'].get(rec['status'], 0) + 1
                    ck['kinds'][rec['kind']] = ck['kinds'].get(rec['kind'], 0) + 1
                    ck['runtimes'].append(round(rec['seconds'], 6))
                    ck['samples'].append(rec['samples'])
                    if rec['status'] == m5.NO_DETECTED_VIOLATION and not all(
                            v is True for v in rec['certs'].values()):
                        unsound.append(rec['i'])
                    if rec['status'] != m5.NO_DETECTED_VIOLATION:
                        vf.write(jdump({'i': rec['i'], 'kind': rec['kind'], 'q0': rec['q0'],
                                        'q1': rec['q1'], **rec['cert']}) + '\n')
                        ck['violation_lines'] += 1
                    ck['next_index'] = rec['i'] + 1
                vf.flush()
                ck['wall_seconds'] += time.time() - t_start
                t_start = time.time()
                if STOP['flag'] or (stop_after_s is not None and ck['wall_seconds'] > stop_after_s):
                    ck['state'] = 'INTERRUPTED'
                    ck['interrupted_utc'] = utc()
                    wj(ck_path, ck)
                    print(name, 'megszakítva', ck['next_index'], '/', n, flush=True)
                    return 130
                wj(ck_path, ck)
    finally:
        p.terminate()
        signal.signal(signal.SIGINT, signal.default_int_handler)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
    if ck['next_index'] != n:
        ck['state'] = 'INTERRUPTED'
        wj(ck_path, ck)
        return 130
    # soundness gate: dense uniform sampling of NDV segments never goes below the bound
    dense_n = min(n, {100: 100, 1000: 200, 10000: 400}.get(n, 100))
    pick = list(range(0, n, max(1, n // dense_n)))[:dense_n]
    p = pool(processes)
    try:
        dense = []
        for out in p.imap(_dense_job, [[(i, rule, 257) for i in pick[k:k + 10]]
                                       for k in range(0, len(pick), 10)]):
            dense += out
    finally:
        p.terminate()
    rt = ck['runtimes']
    files = [ck_path, viol_path]
    ck['state'] = 'COMPLETE'
    ck['completed_utc'] = utc()
    wj(ck_path, ck)
    persistent = sum(f.stat().st_size for f in files if f.exists())
    res = {
        'tier': n, 'rule': rule, 'segments': n, 'kinds': ck['kinds'],
        'statuses': ck['counts'], 'wall_seconds': round(ck['wall_seconds'], 2),
        'segments_per_second': round(n / ck['wall_seconds'], 2) if ck['wall_seconds'] else None,
        'processes': processes or max(1, (os.cpu_count() or 2) - 1),
        'per_segment_seconds': {'mean': float(np.mean(rt)), 'p95': _percentile(rt, 95),
                                'max': float(np.max(rt))},
        'adaptive_samples': {'mean': float(np.mean(ck['samples'])),
                             'p95': _percentile(ck['samples'], 95),
                             'max': int(np.max(ck['samples']))},
        'peak_rss_mb': {'main': rss_peak_mb()[0], 'children_max': rss_peak_mb()[1]},
        'persistent_bytes': persistent,
        'persistent_files': {f.name: f.stat().st_size for f in files if f.exists()},
        'resumes': ck['resumes'], 'ids_sha256': ck['ids_sha256'],
        'ndv_without_four_certificates': unsound,
        'dense_check': {'segments_checked': len(dense), 'samples_per_segment': 257,
                        'all_ok': all(d['ok'] for d in dense),
                        'min_margin_mm': min((d['dense_min'] - d['lb'] for d in dense),
                                             default=None)},
        'grid': 'nincs 5D rács: a szegmensek indexből generálódnak, a minták RAM-ban maradnak'}
    res['passed'] = (not unsound and res['dense_check']['all_ok'] and
                     sum(ck['counts'].values()) == n and
                     all(s in m5.STATUSES for s in ck['counts']))
    bench = rj(run.out / 'benchmark.json') or {'created_utc': utc(), 'run_id': run.run_id,
                                                'tiers': {}}
    bench['tiers'][name] = res
    bench['updated_utc'] = utc()
    wj(run.out / 'benchmark.json', bench)
    print(name, 'PASS' if res['passed'] else 'FAIL', res['statuses'], res['segments_per_second'],
          'seg/s', flush=True)
    return 0 if res['passed'] else 1


def cmd_interrupt(run, _args):
    """Checkpoint behaviour: interrupt → INTERRUPTED (not complete); foreign fingerprint →
    refused; resume → COMPLETE with the same ids digest as an uninterrupted run."""
    name = 'interrupt_test_300'
    for f in (run.out / f'checkpoint_{name}.json', run.out / f'violations_{name}.jsonl'):
        if f.exists():
            f.unlink()
    code = (f'import sys; sys.path.insert(0, {str(ROOT / "scripts")!r}); '
            'import task_02_07_06b as t; r = t.Run(); '
            f'sys.exit(t.cmd_bench(r, None, n=300, tier_name={name!r}, processes=2))')
    proc = subprocess.Popen([sys.executable, '-c', code], cwd=str(ROOT))
    ck_path = run.out / f'checkpoint_{name}.json'
    t0 = time.time()
    while time.time() - t0 < 120:
        c = rj(ck_path)
        if c and c['next_index'] >= 50:
            break
        time.sleep(0.2)
    proc.send_signal(signal.SIGINT)
    rc_int = proc.wait(timeout=120)
    ck = rj(ck_path)
    interrupted = {'returncode': rc_int, 'state': ck['state'], 'next_index': ck['next_index'],
                   'complete_marked': ck['state'] == 'COMPLETE'}
    # foreign fingerprint
    foreign = dict(ck)
    foreign['fingerprint'] = dict(ck['fingerprint'], engine_sha256='0' * 64)
    wj(ck_path, foreign)
    rc_foreign = cmd_bench(run, None, n=300, tier_name=name, processes=2)
    wj(ck_path, ck)
    rc_resume = cmd_bench(run, None, n=300, tier_name=name, processes=2)
    done = rj(ck_path)
    # reference: uninterrupted digest of the same 300 indices
    h = hashlib.sha256().hexdigest()
    eng = run.engine
    for i in range(300):
        h = hashlib.sha256((h + make_segment(eng, i)[1].segment_id).encode()).hexdigest()
    res = {'interrupted': interrupted, 'foreign_fingerprint_returncode': rc_foreign,
           'resume_returncode': rc_resume, 'resumed_state': done['state'],
           'resumes': done['resumes'], 'ids_digest_matches_uninterrupted': done['ids_sha256'] == h,
           'segments': sum(done['counts'].values())}
    res['passed'] = (rc_int == 130 and interrupted['state'] == 'INTERRUPTED' and
                     not interrupted['complete_marked'] and 0 < interrupted['next_index'] < 300 and
                     rc_foreign == 3 and rc_resume == 0 and done['state'] == 'COMPLETE' and
                     res['ids_digest_matches_uninterrupted'] and res['segments'] == 300)
    bench = rj(run.out / 'benchmark.json') or {'run_id': run.run_id, 'tiers': {}}
    bench.setdefault('tiers', {}).pop(name, None)
    bench['checkpoint_test'] = res
    wj(run.out / 'benchmark.json', bench)
    print('interrupt test', 'PASS' if res['passed'] else 'FAIL', res)
    return 0 if res['passed'] else 1


# ---------------------------------------------------------------------------
# tests, verify, gates
# ---------------------------------------------------------------------------

def cmd_unit(run, _args):
    log = run.out / 'unit_test_motion_5d.log'
    with open(log, 'w') as f:
        rc = subprocess.run([sys.executable, '-m', 'unittest', '-v', 'test_motion_5d'],
                            cwd=str(SOURCE / 'core' / 'machine'), stdout=f,
                            stderr=subprocess.STDOUT).returncode
    ran = [ln for ln in log.read_text().splitlines() if ln.startswith('Ran ')]
    wj(run.out / 'unit_tests.json', {'created_utc': utc(), 'returncode': rc,
                                     'ran': ran[-1] if ran else None, 'log': log.name})
    print('unit', rc, ran[-1] if ran else '')
    return rc


def cmd_tests(run, _args):
    spec = importlib.util.spec_from_file_location('ex', ROOT / 'scripts' /
                                                  'task_02_07_06a_1_export.py')
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    ex.TEST_DIR = run.out / f'tests_{utc()}'
    rc = ex.cmd_tests(None)
    res = json.loads((ex.TEST_DIR / 'test_exit_codes.json').read_text())
    wj(run.out / 'full_regression.json', {'directory': str(ex.TEST_DIR.relative_to(ROOT)),
                                          **res, 'result': 'PASS' if rc == 0 else 'FAIL'})
    return rc


def cmd_verify(run, _args):
    base = rj(run.out / 'GEOMETRY_BASELINE_CHECK.json')
    prot = {}
    for k, rel in PROTECTED.items():
        now = sha256(ROOT / rel) if (ROOT / rel).is_file() else None
        prot[k] = {'path': rel, 'baseline': base['protected_sha256'].get(k), 'now': now,
                   'unchanged': now == base['protected_sha256'].get(k)}
    snap_now = source_snapshot()
    snap0 = base['source_snapshot']
    changed = sorted(f for f in set(snap0) | set(snap_now)
                     if snap0.get(f) != snap_now.get(f) and f not in NEW_FILES)
    new_files = {f: snap_now.get(f) for f in NEW_FILES}
    ident = m5.Motion5DEngine().identity
    checks = {'protected_unchanged': all(v['unchanged'] for v in prot.values()),
              'no_other_source_changed_since_baseline': not changed,
              'klipper_files_unchanged': klipper_state() == base['klipper_files'],
              'profile_identity_unchanged': ident == base['identity'],
              'geometry_a_still_holds': m5.Motion5DEngine().baseline['passed']}
    out = {'created_utc': utc(), 'checks': checks, 'protected': prot,
           'changed_sources': changed, 'new_files': new_files,
           'result': 'PASS' if all(checks.values()) else 'FAIL'}
    wj(run.out / 'VERIFY.json', out)
    for k, v in checks.items():
        print('OK ' if v else 'BAD', k)
    if changed:
        print('changed:', changed)
    return 0 if out['result'] == 'PASS' else 1


def _ok(path, key='passed'):
    d = rj(path)
    return bool(d and d.get(key))


def gate_state(run):
    o = run.out
    base = rj(o / 'GEOMETRY_BASELINE_CHECK.json') or {}
    bench = (rj(o / 'benchmark.json') or {}).get('tiers', {})
    unit = rj(o / 'unit_tests.json') or {}
    full = rj(o / 'full_regression.json') or {}
    g1 = {'baseline': base.get('status') == 'PASS',
          'unit_tests (API + relative bound)': unit.get('returncode') == 0,
          'targeted_regression': _ok(o / 'regression_results.json'),
          'checkpoint_test': bool((rj(o / 'benchmark.json') or {}).get('checkpoint_test', {})
                                  .get('passed')),
          'bench_100': bool(bench.get('tier_100', {}).get('passed')),
          'bench_1000': bool(bench.get('tier_1000', {}).get('passed'))}
    g2 = {'bench_10000': bool(bench.get('tier_10000', {}).get('passed')),
          'determinism': _ok(o / 'determinism.json', 'identical'),
          'full_regression': full.get('result') == 'PASS',
          'verify': (rj(o / 'VERIFY.json') or {}).get('result') == 'PASS'}
    return g1, g2


def cmd_gate1(run, _args):
    steps = [('baseline', cmd_baseline), ('unit', cmd_unit), ('regression', cmd_regression),
             ('interrupt', cmd_interrupt)]
    for name, fn in steps:
        rc = fn(run, _args)
        if rc != 0:
            print(f'I. kapu: BLOCKED ({name}, kód {rc})')
            return rc
    for n in (100, 1000):
        rc = cmd_bench(run, None, n=n)
        if rc != 0:
            print(f'I. kapu: BLOCKED (bench {n}, kód {rc})')
            return rc
    g1, _ = gate_state(run)
    print('I. kapu', 'PASS' if all(g1.values()) else 'BLOCKED', g1)
    return 0 if all(g1.values()) else 1


def cmd_gate2(run, _args):
    g1, _ = gate_state(run)
    if not all(g1.values()):
        print('Az I. kapu nem teljesült – a II. kapu nem indul.', g1)
        return 1
    for name, fn in (('bench_10000', lambda r, a: cmd_bench(r, None, n=10000)),
                     ('determinism', cmd_determinism), ('tests', cmd_tests),
                     ('verify', cmd_verify)):
        rc = fn(run, _args)
        if rc != 0:
            print(f'II. kapu: BLOCKED ({name}, kód {rc})')
            return rc
    write_summary(run)
    _, g2 = gate_state(run)
    print('II. kapu', 'PASS' if all(g2.values()) else 'BLOCKED', g2)
    return 0 if all(g2.values()) else 1


def write_summary(run):
    g1, g2 = gate_state(run)
    reg = rj(run.out / 'regression_results.json') or {}
    bench = rj(run.out / 'benchmark.json') or {}
    eng = run.engine
    out = {
        'created_utc': utc(), 'task': 'TASK-02.7.6B', 'run_id': run.run_id,
        'identity': run.identity, 'method': eng.method,
        'api': {'function': 'core.machine.motion_5d.evaluate_motion_5d(segment) -> '
                            'MotionEvaluation',
                'segment': 'Motion5DSegment(q0, q1, rule, profile, machine_fingerprint, '
                           'config_sha256, geometry_model, clearance_mm, segment_id, feed_mm_s, '
                           'extrusion_mm, path_id); state_at(u)',
                'rules': list(m5.RULES), 'statuses': list(m5.STATUSES),
                'certificates': list(m5.CERTIFICATES), 'flags': m5.FLAG_BIT,
                'side_effects': 'nincs: nem ír naplót / fájlt, nem indít pontgenerálást vagy '
                                'optimalizálást; adatbázistól, GUI-tól és Klippertől független'},
        'bodies': {'pairs': [vars(p) for p in eng.pairs], 'excluded': eng.excluded,
                   'unchecked_components': eng.unchecked},
        'gates': {'I': g1, 'II': g2, 'I_passed': all(g1.values()), 'II_passed': all(g2.values())},
        'regression': {'fixed_head_targets': reg.get('fixed_head_a1', {}).get('targets'),
                       'stage_summary': reg.get('stage_summary'),
                       'z_only_vs_a1': {k: v for k, v in (reg.get('z_only_vs_a1') or {}).items()
                                        if k != 'rows'}},
        'benchmark': {k: {kk: v.get(kk) for kk in ('statuses', 'segments_per_second',
                                                   'per_segment_seconds', 'persistent_bytes',
                                                   'passed')}
                      for k, v in bench.get('tiers', {}).items()},
        'qualification': m5.QUALIFICATION, 'controller_execution': m5.CONTROLLER_EXECUTION}
    wj(run.out / 'motion_5d_summary.json', out)
    return out


# ---------------------------------------------------------------------------

def _rel(p):
    try:
        return str(Path(p).relative_to(ROOT))
    except ValueError:
        return str(p)


def _fmt(v, nd=4):
    if v is None:
        return '–'
    if isinstance(v, float):
        if v != 0 and (abs(v) < 1e-3 or abs(v) >= 1e6):
            return f'{v:.3e}'
        return f'{v:.{nd}f}'.rstrip('0').rstrip('.') if '.' in f'{v:.{nd}f}' else f'{v}'
    return str(v)


def write_report(run):
    o = run.out
    base = rj(o / 'GEOMETRY_BASELINE_CHECK.json') or {}
    cfg = rj(o / 'run_config.json') or {}
    reg = rj(o / 'regression_results.json') or {}
    bench = rj(o / 'benchmark.json') or {}
    det = rj(o / 'determinism.json') or {}
    unit = rj(o / 'unit_tests.json') or {}
    full = rj(o / 'full_regression.json') or {}
    ver = rj(o / 'VERIFY.json') or {}
    summ = write_summary(run)
    g1, g2 = summ['gates']['I'], summ['gates']['II']
    fixed = reg.get('fixed_head_a1', {})
    tiers = bench.get('tiers', {})
    eng = run.engine
    passed = summ['gates']['I_passed'] and summ['gates']['II_passed']
    L = []
    a = L.append
    a('# TASK-02.7.6B – Folytonos, szimultán ötengelyes mozgásszegmens-ellenőrzés\n')
    a(f"- **Állapot: {'PASS' if passed else 'BLOCKED'}** · I. kapu: "
      f"{'PASS' if summ['gates']['I_passed'] else 'BLOCKED'} · II. kapu: "
      f"{'PASS' if summ['gates']['II_passed'] else 'BLOCKED'}")
    a(f"- Futás: `{run.run_id}` · kimenet: `{_rel(o)}`")
    a(f"- Gép: `{run.identity['machine_profile']}`, gépazonosító "
      f"`{run.identity['machine_fingerprint']}`, profil SHA-256 `{run.identity['config_sha256']}`")
    a(f"- Módszer: `{eng.method['method']}` (motor SHA `{eng.engine_sha256[:16]}…`), "
      f"alap: `{mb.BOUND_VERSION}` (A.1)")
    a('- **Minősítés: NOT_QUALIFIED.** Minden állítás a modellezett gépre vonatkozik; a '
      '`NO_DETECTED_VIOLATION` nem fizikai SAFE. Vezérlő-végrehajtás: **NOT_ESTABLISHED**.')
    a('- Nem változott: v1.2 profil, hídgeometria, kinematika, ütközési modell, Klipper-fájlok, '
      'korábbi referenciaeredmények. Nem készült G-code, gépmozgás, genetikus optimalizálás, '
      '5D állapotrács, commit. EVOLVE-02A nem indult.\n')
    a('## 0. Összefoglaló\n')
    a('- **Új motor:** `core/machine/motion_5d.py` (szegmens, értékelés, motor, API) és '
      '`core/machine/motion_5d_bound.py` (két mozgó test relatív korlátja). Tetszőleges '
      '`Q0 → Q1` 5D szegmenst a teljes u ∈ [0, 1] szakaszon ellenőriz, állapotrács nélkül.')
    t = fixed.get('targets', {})
    a(f"- **Célzott A.1-regresszió rögzített fejjel: {'PASS' if fixed.get('passed') else 'FAIL'}** "
      f"– JOINT {t.get('JOINT clearance (sliver)')} hézagsértés / "
      f"{t.get('JOINT actuator (all cases)')} aktuátorsértés; POSE "
      f"{t.get('POSE clearance (sliver)')} hézagsértés / {t.get('POSE actuator (pockets)')} "
      f"aktuátorsértés; {t.get('requalified_331 NDV')}/331 újraminősített NDV; "
      f"{t.get('ties CLEARANCE (both rules)')}/146 döntetlen (73 × 2 szabály). Legnagyobb "
      f"hézageltérés az A.1-hez képest: {_fmt(fixed.get('max_abs_min_slack_diff_mm'))} mm.")
    ss = reg.get('stage_summary', {})
    a('- **Fokozatos tesztek:** ' + ', '.join(f"{k} {v['ok']}/{v['total']}" for k, v in ss.items())
      + f"; csak-Z az A.1 ellenőrzővel: {(reg.get('z_only_vs_a1') or {}).get('segments')} "
        f"szegmens, egyezés: {(reg.get('z_only_vs_a1') or {}).get('passed')}.")
    if 'tier_10000' in tiers:
        tt = tiers['tier_10000']
        a(f"- **10 000 szegmens:** {tt['segments_per_second']} szegmens/s "
          f"({tt['processes']} folyamat), átlag {_fmt(tt['per_segment_seconds']['mean'], 3)} s, "
          f"p95 {_fmt(tt['per_segment_seconds']['p95'], 3)} s; tartós kimenet "
          f"{tt['persistent_bytes'] / 1024:.0f} KiB; sűrű ellenőrzés: "
          f"{tt['dense_check']['segments_checked']} NDV-szegmens, mind a korlát felett: "
          f"{tt['dense_check']['all_ok']}.")
    hid = next((x for x in reg.get('stages', []) if x['name'] == 'hidden_interior_clearance'),
               None)
    if hid:
        a(f"- **Kulcslelet:** a mozgó fej miatt a végpontok önmagukban nem elegendők – "
          f"`hidden_interior_clearance` ({hid['q0']} → {hid['q1']}): mindkét végállapot "
          f"szabályos, a szakasz belsejében a vízszintesbe forduló asztal "
          f"{_fmt(hid['observed_min_slack_mm'], 3)} mm-es hézagtartalékot ad "
          f"(u* = {_fmt(hid['critical_u'], 4)}, {hid['critical_pair'].replace('|', ' – ')}): "
          f"{hid['status']}.\n")
    # 1 geometry
    a('## 1. Aktív hídgeometria és a visszavont leírás\n')
    a(f"- **Döntés (a), végleges:** {base.get('decision')}.")
    geo = base.get('geometry', {})
    a(f"- Profil/modell: `GantryBeam` {geo.get('beam')}; a nyilvántartás a hidat "
      "`(0, head_y + 10, 0)` eltolással, a fejrészeket `(X, Y, 0)` eltolással helyezi el "
      "(`machine_geometry.group_frames` / `_beam_frame`), forgatás nélkül.")
    a('- Ellenőrzött fejpozíciók (híd X-tartomány, híd Y-közép − fej Y):')
    a('\n| Fej XY | Híd X | Híd Y-közép | − fej Y | Híd Z |')
    a('|---|---|---|---|---|')
    for p in geo.get('placements', []):
        if 'beam_y_center' in p:
            a(f"| {p['head_xy']} | {p['beam_x_span']} | {_fmt(p['beam_y_center'])} | "
              f"{_fmt(p['beam_y_center'] - p['head_xy'][1])} | {p['beam_z_span']} |")
    a(f"\n- Világ +Z lefelé: Z1–Z3 = 20 → 30 mm-nél az asztal referenciapontjának világ-Z-je "
      f"{[round(v, 6) for v in geo.get('plate_world_z_at_motors_20_30', [])]} (nő = távolodik a fúvókától). Aktuátorhatár "
      f"{geo.get('actuator_limits_mm')} mm (csuklóközéppont), dőléshatár "
      f"{geo.get('max_tilt_deg')}° (kényszerítve), fúvókacsúcs világ-Z "
      f"{geo.get('nozzle_tip_world_z_mm')}.")
    sup = base.get('superseded_task_description', {})
    a(f"- **{sup.get('status')}:** {sup.get('text')}")
    a('- A korábbi jelentésben szereplő `beam_y = head_y + 10` összefüggés **egyezik** a profillal '
      'és a modellel; nincs eltérés, ezért nincs blokkoló geometriai ellentmondás.')
    a('- Kapuellenőrzések: ' + ', '.join(f"{k}: {'OK' if v else 'HIBA'}"
                                         for k, v in base.get('checks', {}).items()) + '.\n')
    # 2 sources
    a('## 2. Források és hash-ek\n')
    a('| Forrás | Útvonal | SHA-256 (16) |')
    a('|---|---|---|')
    for k, v in base.get('inspected_sources', {}).items():
        a(f"| {k} | `{v['path']}` | `{(v['sha256'] or '–')[:16]}` |")
    a('\nAz A.1 alapállapot-fájlja (`baseline_sha256.txt`) szerinti modulok és adatbázisok '
      'változatlanok: ' + ', '.join(
          f"`{Path(k).name}`: {'igen' if v['unchanged_since_a1'] else ('–' if v['unchanged_since_a1'] is None else 'NEM')}"
          for k, v in base.get('a1_reference_hashes', {}).items()) + ' (a codebook az A.1-ben '
      'csak hozzáfűzést kapott; most az A.1 utáni `678e202c…` érték).')
    cl = base.get('code_locations', {})
    a('Kódhelyek: ' + '; '.join(f"`{k}` {', '.join(v)}" for k, v in cl.items()) + '.')
    cs = base.get('config_sync_01', {})
    a(f"\nCONFIG-SYNC-01: konfigurációszinkron `{cs.get('config_sync_status')}`, "
      f"virtual_motion_depends_on_klipper = {cs.get('virtual_motion_depends_on_klipper')} – "
      f"{cs.get('note')}. A 5D motor nem olvas Klipper-adatot.\n")
    # 3 API
    a('## 3. Szegmens- és API-specifikáció\n')
    a('```')
    a('Motion5DSegment(q0, q1, rule=JOINT_LINEAR_5D, profile, machine_fingerprint, config_sha256,')
    a('                geometry_model, clearance_mm, segment_id, feed_mm_s, extrusion_mm, path_id)')
    a('  q = (X, Y, Z1, Z2, Z3) mm; state_at(u) determinisztikus (u = 0 / 1 pontosan a vég);')
    a('  a köztes állapotokat nem tárolja; segment_id = tartalomhash.')
    a('evaluate_motion_5d(segment) -> MotionEvaluation   # nincs napló, fájl, pontgenerálás,')
    a('                                                  # optimalizálás; DB-, GUI-, Klipper-független')
    a('```\n')
    a('**JOINT_LINEAR_5D (elsődleges):** Q(u) = Q0 + u·(Q1 − Q0) mind az öt vezérelt tengelyen; '
      'asztalpóz a profil FK-jából, beam_y = head_y + 10.')
    a('**POSE_LINEAR_5D (összehasonlító):** fej X/Y lineáris; asztalpóz (azimut a rövidebb ív '
      'mentén, dőlés, referenciapont modell-Z) lineáris, Z1–Z3 a profil IK-jából minden u-ra. '
      'Rögzített definíciók: a végpózok FK(Q0), FK(Q1); 0 dőlésű vég azimutja a másik végé (mindkettő '
      '0 → 0°); pontosan ±180°-os azimutlépés → UNRESOLVED (`POSE_AMBIGUOUS`); |IK(FK(Q)) − Q| ≤ '
      '1e-9 mm, különben UNRESOLVED (`ENDPOINT_MISMATCH`). A két szabály eredménye sosem vonódik '
      'össze; a szabály minden eredmény része. Mindkettő az ideális koordinált tengelypálya; a vezérlő '
      'szinkronizációja, követési hibája, sebessége, gyorsulása külön validációs tétel.\n')
    a('**MotionEvaluation mezők:** `status`; `certificates` {GEOMETRY_OK, ACTUATOR_OK, '
      'MECHANICS_OK, INTERPOLATION_CHECKED} (True/False/None); `flags` + `flag_bits`; '
      '`segment_id`, `rule`, `identity` (profil, gépazonosító, profil-SHA, geometriamodell), '
      '`method` (verziók, motor-SHA, beállítások); `observed_min_slack_mm` / '
      '`observed_min_distance_mm` / `observed_min_exact`; `certified_slack_lb_mm`, '
      '`certified_distance_lb_mm`, csoportonként `group_lb_mm` és `group_min_slack_mm`; '
      '`critical_u`, `critical_pair`, `critical_group`; `actuator_margins_mm`, `axis_margins_mm`; '
      '`samples`, `intervals_checked/closed/separation`, `unresolved_intervals`; `violation`; '
      '`unchecked_components`, `excluded_pairs`; `runtime_s`; `qualification`, '
      '`controller_execution`. `certificate()` = tömör (< 800 bájt) tanúsítvány.\n')
    a('| Státusz | Jelentés |')
    a('|---|---|')
    for k, v in (('NO_DETECTED_VIOLATION', 'mind a négy igazolás True (modellezett rendszer)'),
                 ('CLEARANCE_VIOLATION / INTERSECTION', 'mintában kimutatott hézagsértés / áthatás'),
                 ('AXIS_LIMIT', 'X/Y munkatér vagy kereszthíd-vég'),
                 ('ACTUATOR_LIMIT', 'Z1–Z3 lökethatár (bizonyított)'),
                 ('MECHANICAL_LIMIT', 'dőlés > 30°, teleszkóp, radiális megoldhatóság'),
                 ('UNRESOLVED', 'nincs sértés, de valamelyik igazolás hiányzik'),
                 ('INVALID_SEGMENT', 'hibás bemenet vagy más profil/gép/geometria')):
        a(f'| `{k}` | {v} |')
    a('')
    # 4 math
    a('## 4. A relatív korlát matematikája (GEOM_BOUND_5D_V1)\n')
    a('Testek: **asztal** (merev, FK/IK), **eltolódó** testek c(u) = c(0) + u·w (fejrészek w = (ΔX, '
      'ΔY, 0); híd w = (0, ΔY, 0)), **rögzített** váz (w = 0).\n')
    a('**L1 – relatív Lipschitz-korlát (bizonyított).** Merev T, S mozgásra és konvex A, B testre '
      'd(TA, SB) ≥ d(A, B) − max_k|Ta_k − a_k| − max_j|Sb_j − b_j| (a merev mozgás elmozdulásmezeje '
      'affin, normája konvex, maximuma téglatesten csúcsban van). Az [a, b] intervallumon')
    a('```')
    a('s(u) ≥ max(s(a) − D(a,u), s(b) − D(u,b)) ≥ (s(a) + s(b) − L_ab) / 2,')
    a('L_ab = ∫_a^b (V_A(u) + V_B(u)) du')
    a('```')
    a('bármilyen (nem monoton) pályára. V_asztal: az A.1 V2 intervallum-sebességprofilja (256 darab, '
      'kifelé kerekítve); eltolódó test: |w| felfelé kerekítve; két eltolódó test: |w_A − w_B| (közös '
      'eltolás nem változtat a távolságon). A régi empirikus 1,05·húr szabály **nincs** használva. '
      'A mintabeli értékekből `EVAL_MARGIN = 1e-9 mm` levonódik. 10 mm-nél nagyobb tartaléknál a '
      'mintaérték az AABB-rés (szigorú alsó becslés, rés ≤ d); mivel d 1-Lipschitz, a korlát így '
      'is érvényes.\n')
    a('**L2 – szeparálósík két mozgó testre (bizonyított).** Bármely n(u) egységvektorra d(A(u), '
      'B(u)) ≥ min_{j,k} n(u)·(b_j(u) − a_k(u)). f(u) középértéktételes burka egy darabon: f(u) ∈ '
      'f(u0) + f′([u])·([u] − u0), mindkét végről; b_j(u) duális szám w deriválttal, az asztal sarkai '
      'és tengelyei a V2 duálisai – így **mindkét test mozgása és a változó normális** is belép '
      'f′-be. Jelöltek: 3 + 3 tengely, 9 vektoriális szorzat (mindkét előjellel); az esetleg nullává '
      'váló szorzat kiesik, nullával való osztás nem csúszhat át.\n')
    a('**Adaptív felezés:** 4 kezdő intervallum; egy intervallum lezárul, ha a csoportonkénti '
      '(fej–asztal, híd–asztal, asztal–váz, fej–váz, híd–váz, fúvóka–híd) korlát ≥ −1e-6 mm; '
      'különben – ha a végek tartaléka < útbecslés/16 – L2-t próbál, végül felez 2⁻¹⁷-ig, legfeljebb '
      '400 mintáig. Ami nem zárul: `UNRESOLVED`. A megfigyelt minimum és az igazolt alsó korlát '
      'külön mező.\n')
    a('**Kinematikai igazolások.** JOINT: Z1–Z3 a végértékek konvex kombinációja → a lökethatár a '
      'végekből bizonyított; a dőlés ≤ a nagyobbik végdőlés (a csuklósík gradiense u-ban affin, '
      'normája konvex); a teleszkópsugarak alsó burka (V2 `kinematic_enclosure`) > csatlakozási '
      'sugár + 1e-9; a radiális szerkezet megoldhatósága = a burok kiszámíthatósága (nincs '
      'nulla osztó). POSE: a motorértékek intervallumburka 256 darabon, határsértő darabnál FK/IK-'
      'minta dönt (A.1-szabály); dőlés lineáris → végek. X/Y: lineáris → végek (munkatér 0…420, '
      'híd 0…420).\n')
    # 5 numeric
    a('## 5. Numerikus feltevések\n')
    a('- **F1** – libm sin/cos/tan hibája ≤ 1e-15 (az intervallumokat ennyivel bővítjük): feltevés.')
    a('- **F2** – a lebegőpontos FK + dobozt távolság hibája ≤ `EVAL_MARGIN = 1e-9 mm`: feltevés '
      '(mérnöki ráhagyás, nem bizonyítás).')
    a('- A gyors elhelyezés (FK-doboz + eltolt fej/híd) és a `registry.place` legnagyobb '
      'sarokeltérése a mért pózokban ≈ 1,5·10⁻⁹ mm (A.1: ~1e-9); a fej/híd elhelyezés tisztán '
      'eltolás (≤ 6·10⁻¹⁴ mm).')
    a('- POSE végponti konzisztencia: 1e-9 mm. Pontosan 7,000 mm-es (határon lévő) POSE-végpontnál '
      'a burok −5·10⁻¹² mm-rel a határ alá lóghat; ilyenkor a helyes válasz `UNRESOLVED` '
      '(`KINEMATIC_UNCHECKED`), nem NDV.')
    a('- A döntetlen (pontosan 5,000 mm) szakaszok −1e-9 mm alsó korláttal zárulnak, így csak a '
      '1e-6 mm-es tűrésszabály mellett megfelelők (`TIE` jelölés).\n')
    # 6 bodies
    a('## 6. Mozgó alkatrészek és ellenőrzött párok\n')
    a('| Csoport | A test | B test | Előírt hézag (mm) |')
    a('|---|---|---|---|')
    for p in eng.pairs:
        a(f'| {p.group} | `{p.a}` | `{p.b}` | {p.required:g} |')
    a('\n| Kizárt pár / hiányzó alkatrész | Ok |')
    a('|---|---|')
    for e in eng.excluded:
        a(f"| `{' – '.join(e['pair'])}` | {e['reason']}{' (' + e['status'] + ')' if 'status' in e else ''} |")
    a('\n- A fúvóka–asztal pár a nyilvántartás tervezett kontaktusa (`PLANNED_CONTACT`); ez nem '
      'mentesíti a fejburkolatot és a fűtőblokkot, azok 5 mm-es hézaggal ellenőrzöttek.')
    a('- A fejburok/fűtőblokk–híd a csatlakozási zóna (`STRUCTURAL_CONNECTION`); a fúvóka–híd '
      'pár ellenőrzött.')
    a('- A fejburok és a fűtőblokk geometriája névlegesen azonos doboz (a profil szerint megerősítendő); '
      'két külön pár, de ugyanazt a távolságot adják – hamis eredményt nem okoz.')
    a('- A 7 hiányzó geometriájú alkatrész (vázoszlopok, 3 Z-kocsi, 3 teleszkóp) minden '
      'eredményben látszik (`MISSING_GEOMETRY_EXCLUDED`, `unchecked_components`); szigorú módban '
      '(`strict_missing_geometry`) UNRESOLVED-et adnak. A teljes fizikai gép nem minősül '
      'biztonságosnak.\n')
    # 7 tests
    a('## 7. Tesztek és célzott regressziók\n')
    a(f"**Egységtesztek** (`core/machine/test_motion_5d.py`): {unit.get('ran')}, kód "
      f"{unit.get('returncode')}.\n")
    a('**7.1 Rögzített fej – TASK-02.7.6A.1 célzott regresszió** (ΔX = ΔY = 0, új 5D motor; '
      'részleges minta, teljes többmilliós egyezést nem állít):\n')
    a('| Cél | Várt | Kapott |')
    a('|---|---|---|')
    for k, v in fixed.get('expected_targets', {}).items():
        a(f"| {k} | {v} | {t.get(k)} |")
    a(f"\nÖsszesen {fixed.get('evaluations')} értékelés; státuszeltérés: "
      f"{len(fixed.get('status_differences', []))}; legnagyobb |Δ min. tartalék| "
      f"{_fmt(fixed.get('max_abs_min_slack_diff_mm'))} mm; a 331 újraminősített él legkisebb "
      f"igazolt alsó korlátja {_fmt(fixed.get('requalified_331_min_certified_lb_mm'))} mm.\n")
    a('| Esetfajta : szabály | várt → kapott (darab) |')
    a('|---|---|')
    for k, v in fixed.get('by_kind', {}).items():
        a(f"| {k} | {', '.join(f'{kk}: {vv}' for kk, vv in v.items())} |")
    a('\n**7.2 Fokozatos tesztek (3–6. lépés)**\n')
    a('| Lépés | Eset | Szabály | Várt | Kapott | Min. tartalék | Igazolt alsó korlát | u* | Pár | '
      'Minta | OK |')
    a('|---|---|---|---|---|---|---|---|---|---|---|')
    for s_ in reg.get('stages', []):
        a(f"| {s_['stage']} | `{s_['name']}` | {s_['rule'].replace('_LINEAR_5D', '')} | "
          f"{s_['expected'] or '(rögzítve)'} | {s_['status']} | "
          f"{_fmt(s_['observed_min_slack_mm'])} | {_fmt(s_['certified_slack_lb_mm'])} | "
          f"{_fmt(s_['critical_u'])} | {(s_['critical_pair'] or '–').replace('|', ' – ')} | {s_['samples']} | "
          f"{'✔' if s_['ok'] else '✘'} |")
    z = reg.get('z_only_vs_a1', {})
    a(f"\n**Csak Z vs. A.1 `CertifiedMotionChecker`:** {z.get('segments')} szegmens (6 pozíció × 10 "
      f"× 2 szabály), egyezés {z.get('passed')}, legnagyobb |Δ asztalos tartalék| "
      f"{_fmt(z.get('max_abs_min_slack_diff_mm'))} mm. Párok: {z.get('status_pairs')}. Az A.1 "
      'ENDPOINT_INVALID sorainál (határon kívüli vég) az 5D motor bizonyított határsértést ad; a '
      f"{z.get('kinematic_unresolved_5d')} geometriailag egyező, de kinematikailag UNRESOLVED sor a "
      'pontosan 7,000 mm-es POSE-végpont esete (5. fejezet).\n')
    a(f"**7.3 Determinizmus:** {det.get('segments')} szegmens ({det.get('rules')}), soros = friss "
      f"motor = 4 folyamatos párhuzamos (rendezetlen) futás: **{det.get('identical')}** "
      f"(`{(det.get('serial_digest') or '')[:16]}…`).\n")
    ck = bench.get('checkpoint_test', {})
    a(f"**7.4 Megszakítás és checkpoint:** SIGINT → kód {ck.get('interrupted', {}).get('returncode')}, "
      f"állapot {ck.get('interrupted', {}).get('state')} "
      f"({ck.get('interrupted', {}).get('next_index')}/300, nincs késznek jelölve); idegen "
      f"ujjlenyomat → kód {ck.get('foreign_fingerprint_returncode')} (elutasítva); folytatás → "
      f"{ck.get('resumed_state')}, az azonosító-összeg egyezik a megszakítás nélküli futáséval: "
      f"{ck.get('ids_digest_matches_uninterrupted')}. Eredmény: "
      f"{'PASS' if ck.get('passed') else 'FAIL'}.\n")
    a('**7.5 Teljes regresszió** (meglévő tesztcsoportok, kilépési kódokkal):\n')
    a('| Csomag | Kód | Futás |')
    a('|---|---|---|')
    for k, v in (full.get('suites') or {}).items():
        a(f"| {k} | {v['exit_code']} | {v.get('ran') or ''} |")
    a(f"\nForrásfa a futás alatt változatlan: {full.get('source_unchanged_during_tests')}; "
      f"könyvtár `{full.get('directory')}`.\n")
    # 8 perf
    a('## 8. Idő, memória, méret (benchmark)\n')
    a('| Lépcső | Szegmens/s | Átlag s | p95 s | Max s | Minta átl./p95/max | Csúcs RSS (fő/dolgozó) MB | '
      'Tartós bájt | Sűrű ellenőrzés | PASS |')
    a('|---|---|---|---|---|---|---|---|---|---|')
    for name in ('tier_100', 'tier_1000', 'tier_10000'):
        tt = tiers.get(name)
        if not tt:
            continue
        ps, sm_ = tt['per_segment_seconds'], tt['adaptive_samples']
        a(f"| {tt['segments']} | {tt['segments_per_second']} | {_fmt(ps['mean'], 3)} | "
          f"{_fmt(ps['p95'], 3)} | {_fmt(ps['max'], 3)} | {_fmt(sm_['mean'], 1)} / "
          f"{_fmt(sm_['p95'], 0)} / {sm_['max']} | {tt['peak_rss_mb']['main']} / "
          f"{tt['peak_rss_mb']['children_max']} | {tt['persistent_bytes']} | "
          f"{tt['dense_check']['segments_checked']} × 257, min. tartalék "
          f"{_fmt(tt['dense_check']['min_margin_mm'])} mm | {'✔' if tt['passed'] else '✘'} |")
    a('\n| Lépcső | Státuszok | Fajták |')
    a('|---|---|---|')
    for name in ('tier_100', 'tier_1000', 'tier_10000'):
        tt = tiers.get(name)
        if tt:
            a(f"| {tt['segments']} | {tt['statuses']} | {tt['kinds']} |")
    a(f"\nGenerátor: {generator_spec()['state']} (mag {SEED}, index szerinti `default_rng`). "
      'Nincs 5D rács, nincs ideiglenes jelöltnapló: a minták RAM-ban maradnak; tartósan csak a '
      'checkpoint (összesítők, azonosító-összeg, folytatási hely) és a nem-NDV szegmensek tömör '
      'tanúsítványa (`violations_tier_*.jsonl`) marad. Kis futáshoz nem kell adatbázis; FXCB '
      '(LOG-CODE-01) nagy kampánynál opcionális, itt nem használt.\n')
    # 9 errors
    a('## 9. Hibák és feloldatlanok\n')
    for name in ('tier_10000',):
        tt = tiers.get(name)
        if tt:
            a(f"- 10 000-es lépcső: UNRESOLVED {tt['statuses'].get('UNRESOLVED', 0)}; NDV négy "
              f"igazolás nélkül: {len(tt['ndv_without_four_certificates'])}.")
    a('- A sértő szegmensek egy része a 400-as mintakeretet eléri (`BUDGET`) a minimum 0,01 mm-es '
      'pontosságú lokalizálása közben; a státuszuk ettől még bizonyított sértés (mintában kimutatott).')
    a('- A `observed_min_slack_mm` 10 mm feletti értéke alsó becslés lehet (AABB-rés, '
      '`observed_min_exact = False`); az igazolt korlátot ez nem érinti.')
    a('- Fejlesztés közben a sűrű ellenőrzés egyszer hamis riasztást adott: az orákulum is a '
      'réses gyorsítást használta, és a rés nem 1-Lipschitz. Javítva: az orákulum pontos '
      'távolsággal fut (`_path(exact=True)`); a motor korlátja nem változott.')
    a('- POSE_LINEAR_5D: pontosan ellentétes dőlésirányú végeknél ±180°-os azimutlépés → '
      '`POSE_AMBIGUOUS` (UNRESOLVED), a JOINT ettől független és kiértékelt.\n')
    # 10 evolve
    a('## 10. Későbbi EVOLVE-interfész\n')
    a('- Hívás: `m5.evaluate_motion_5d(m5.engine_for().segment(q0, q1))` → `MotionEvaluation`; '
      'a motor folyamatonként egyszer épül (~0,5 s), utána szegmensenként tiszta függvény.')
    a('- Szűrőként: elfogadás csak `status == NO_DETECTED_VIOLATION` és mind a négy igazolás True; '
      'rangsoroláshoz `certified_slack_lb_mm`, `critical_u`, `critical_pair`, `actuator_margins_mm`.')
    a('- Tárolás: `MotionEvaluation.certificate()` (< 800 bájt). Sikertelen jelöltek részletei '
      'eldobhatók; a már igazolt géphatárok, a történeti kritikus regressziós esetek '
      '(`regression_results.json`), a konfigurációk és a hibabizonyítékok (`violations_*.jsonl`) '
      'megmaradnak.')
    a('- EVOLVE-02A **nem** készült el és nem indult.\n')
    # 11 open
    a('## 11. Nyitott fizikai korlátok\n')
    a('- Hiányzó geometria: vázoszlopok, Z-kocsik, teleszkópok; a híd végtámaszai és sínjei; a '
      'valódi fejkocsi. A fűtőblokk doboza névleges (= fejdoboz).')
    a('- A fúvóka tervezett munkadarab-érintkezési tartománya nincs modellezve (a fúvóka–asztal pár '
      'tervezett kontaktus).')
    a('- Vezérlő: szinkronizáció, követési hiba, sebesség, gyorsulás, rántás – nem vizsgált '
      '(`controller_execution = NOT_ESTABLISHED`). A Klipper printer.cfg szándékosan egyszerűsített; '
      'fizikai G-code-végrehajtásra ebből alkalmasság nem következik.')
    a('- A modell 30°-os dőléshatára és a 7…300 mm-es aktuátorhatár profiladat, nem mért gépi határ.')
    a('- Fizikai minősítés: **NOT_QUALIFIED**.\n')
    # 12 files
    a('## 12. Fájlok és biztonság\n')
    a('Új fájlok: ' + ', '.join(f'`{f}`' for f in NEW_FILES) + '. Más forrásfájl nem változott.\n')
    for k, v in (ver.get('checks') or {}).items():
        a(f"- {k}: {'OK' if v else 'HIBA'}")
    a('\nKimenet: `GEOMETRY_BASELINE_CHECK.json`, `run_config.json`, `motion_5d_summary.json`, '
      '`regression_results.json`, `benchmark.json`, `determinism.json`, `unit_tests.json`, '
      '`full_regression.json`, `VERIFY.json`, `checkpoint_tier_*.json`, `violations_tier_*.jsonl`, '
      '`gate1.log`, `gate2.log`, ez a jelentés.\n')
    a('**Kapuk:**\n')
    a('| Kapu | Elem | Eredmény |')
    a('|---|---|---|')
    for gname, g in (('I', g1), ('II', g2)):
        for k, v in g.items():
            a(f"| {gname} | {k} | {'PASS' if v else 'BLOCKED'} |")
    a(f"\n**{'PASS' if passed else 'BLOCKED'}.** A II. kapu után a munka megáll; az EVOLVE-02A "
      'nem indul automatikusan. Commit nem készült.')
    (o / 'TASK-02_07_06B_REPORT.md').write_text('\n'.join(L) + '\n')
    print('report', 'PASS' if passed else 'BLOCKED', o / 'TASK-02_07_06B_REPORT.md')
    return 0 if passed else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['baseline', 'regression', 'determinism', 'bench',
                                        'interrupt', 'unit', 'tests', 'verify', 'gate1', 'gate2',
                                        'summary', 'report', 'run_id'])
    ap.add_argument('n', nargs='?', type=int)
    args = ap.parse_args(argv)
    run = Run()
    if args.command == 'run_id':
        print(run.run_id, run.out)
        return 0
    if args.command == 'report':
        return write_report(run)
    if args.command == 'summary':
        write_summary(run)
        return 0
    fn = {'baseline': cmd_baseline, 'regression': cmd_regression, 'determinism': cmd_determinism,
          'bench': cmd_bench, 'interrupt': cmd_interrupt, 'unit': cmd_unit, 'tests': cmd_tests,
          'verify': cmd_verify, 'gate1': cmd_gate1, 'gate2': cmd_gate2}[args.command]
    return fn(run, args)


if __name__ == '__main__':
    sys.exit(main())
