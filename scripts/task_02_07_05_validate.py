#!/usr/bin/env python3
"""TASK-02.7.5 final – closing validation of the head-position boundary search.

  .venv-dev/bin/python scripts/task_02_07_05_validate.py --processes 4

Read-only inputs (never written):
  run 2  headless_results/task_02_07_05/<fp>/              (closed TASK-02.7.5 run)
  run 1  archived first run (--run1, optional)              (older module fingerprint)
  ref    02.7.2 'all' search + 02.7.4 simplified nodes

Steps per head position (resumable; every expensive step commits per batch):
  1 audit      both runs: G0–G3 progress, identities, config ids, sample counts
  2 direct     every lattice node the search only INFERRED (uniform G0 cells) is
               evaluated directly → the whole 72×61×81 grid is direct
  3 g3extra    neighbouring grid nodes in different states without a search
               bisection record are bisected (same tolerances as the search)
  4 tcheck     every boundary interval: width ≤ tolerance, both ends re-evaluated
               (same code) and checked with registry.check (verify_pose)
  5 probe      VALID–VALID grid edges with the smallest margin: 7 interior points
               each (hidden collision slivers between grid nodes)
  6 grid/lines final 5-class state of every node with origin, line limits,
               reference comparison, run 1 ↔ run 2 ↔ validation differences

Output: headless_results/task_02_07_05_final/<fp>/<run_id>/
  validation.sqlite, final_line_limits.csv, final_summary.json,
  final_polar.png, final_difference_map.png

Nothing here is SAFE: qualification stays NOT_QUALIFIED.
"""
import argparse
import csv
import hashlib
import importlib.util
import json
import math
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('hp_base', ROOT / 'scripts' /
                                               'task_02_07_05_head_position.py')
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
bs, cm, hp, mp, sm = base.bs, base.cm, base.hp, base.mp, base.sm
plt = base.plt

VALIDATION_VERSION = '1'
FP = base.FP
RUN2 = base.OUT
RUN1_DEFAULT = Path('/private/tmp/claude-501/-Users-macbookpro-Downloads-FiveAxis-Slicer/'
                    'd1c588e7-d048-4372-bb24-f9cfb111c8ff/scratchpad/task_02_07_05_run1') / FP
OUT_ROOT = ROOT / 'headless_results' / 'task_02_07_05_final' / FP

F5 = ('FREE', 'HEAD_TO_BED', 'BEAM_TO_BED', 'OUT_OF_LIMITS', 'UNKNOWN')
F5_CODE = {n: i for i, n in enumerate(F5)}
PAIRS = (None, 'HEAD_TO_BED', 'BEAM_TO_BED', 'OTHER')
PAIR_CODE = {n: i for i, n in enumerate(PAIRS)}
ORIGINS = ('none', 'search_sample', 'direct_pass_02_7_5', 'validation_direct')
PROBE_MARGIN_MM = 2.0
PROBE_CAP = 1500                     # edges per axis and position
PROBE_FRACTIONS = tuple(k / 8.0 for k in range(1, 8))
POLAR_Z = (1.0, 11.0, 21.0, 41.0, 61.0, 101.0)
SERIES = ('#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300')   # dataviz slots 1–6
REF_COLOR = '#52514e'

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS progress (step TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS direct_samples (
    position TEXT, ia INTEGER, it INTEGER, iz INTEGER, code INTEGER NOT NULL, cause TEXT,
    min_margin REAL, z1 REAL, z2 REAL, z3 REAL, d_head REAL, d_beam REAL, d_other REAL,
    other TEXT, reason TEXT, PRIMARY KEY (position, ia, it, iz)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS extra_transitions (
    position TEXT, axis TEXT, ia INTEGER, it INTEGER, iz INTEGER, lo REAL, hi REAL,
    code_lo INTEGER, code_hi INTEGER, PRIMARY KEY (position, axis, ia, it, iz, lo));
CREATE TABLE IF NOT EXISTS extra_done (
    position TEXT, axis TEXT, ia INTEGER, it INTEGER, iz INTEGER,
    PRIMARY KEY (position, axis, ia, it, iz));
CREATE TABLE IF NOT EXISTS transition_checks (
    position TEXT, source TEXT, axis TEXT, ia INTEGER, it INTEGER, iz INTEGER,
    lo REAL, hi REAL, code_lo INTEGER, code_hi INTEGER, width REAL, within_tol INTEGER,
    recode_lo_ok INTEGER, recode_hi_ok INTEGER, registry_lo_ok INTEGER, registry_hi_ok INTEGER,
    PRIMARY KEY (position, source, axis, ia, it, iz, lo));
CREATE TABLE IF NOT EXISTS sliver_probe (
    position TEXT, axis TEXT, ia INTEGER, it INTEGER, iz INTEGER, edge_margin REAL,
    points INTEGER, violations INTEGER, worst_code INTEGER, worst_fraction REAL,
    PRIMARY KEY (position, axis, ia, it, iz));
CREATE TABLE IF NOT EXISTS grid (
    position TEXT, ia INTEGER, it INTEGER, iz INTEGER, raw_code INTEGER, state INTEGER,
    primary_pair INTEGER, secondary_pair INTEGER, origin INTEGER, search_code INTEGER,
    search_direct INTEGER, reference_state INTEGER, d_head REAL, d_beam REAL,
    PRIMARY KEY (position, ia, it, iz)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS line_limits (
    position TEXT, azimuth_deg REAL, plate_z_mm REAL, free_tilt_grid_deg REAL,
    free_tilt_exact_deg REAL, exact_width_deg REAL, exact_status TEXT, limited_by TEXT,
    exact_limited_by TEXT,
    secondary_pair TEXT, max_free_tilt_any_deg REAL, reentrant INTEGER, state_changes INTEGER,
    head_first_violation_deg REAL, beam_first_violation_deg REAL, actuator_limit_first_deg REAL,
    reference_free_tilt_grid_deg REAL, reference_free_tilt_exact_deg REAL,
    reference_limited_by TEXT, gain_exact_deg REAL, run2_free_tilt_exact_deg REAL,
    run2_limited_by TEXT, PRIMARY KEY (position, azimuth_deg, plate_z_mm));
CREATE TABLE IF NOT EXISTS run_diff (
    position TEXT, comparison TEXT, category TEXT, item TEXT, count INTEGER, detail TEXT,
    PRIMARY KEY (position, comparison, category, item));
CREATE TABLE IF NOT EXISTS codes (kind TEXT, code INTEGER, name TEXT, PRIMARY KEY (kind, code));
"""


# ---------------------------------------------------------------------------
# Pure helpers (unit tested)
# ---------------------------------------------------------------------------

def final_class(cls, primary):
    """7-class 02.7.4/02.7.5 label → (5-class state, primary pair, secondary pair).

    MIXED (head AND beam violate) → the tighter pair, the other kept as secondary;
    OTHER_PAIR (a third partner) → UNKNOWN (no such pair is expected here).
    """
    if cls in ('FREE', 'OUT_OF_LIMITS', 'UNKNOWN'):
        return cls, None, None
    if cls in ('HEAD_TO_BED', 'BEAM_TO_BED'):
        return cls, cls, None
    if cls == 'MIXED':
        second = 'HEAD_TO_BED' if primary == 'BEAM_TO_BED' else 'BEAM_TO_BED'
        return primary, primary, second
    return 'UNKNOWN', 'OTHER', None


def analyse_line(states, tilts, heads, beams, transitions, dt, tilt_tol):
    """Free tilt of one (azimuth, z) line on the final 5-class grid.

    ``transitions``: {grid index i: [(lo, hi, code_lo, code_hi, verified)]} – bisection
    records inside [tilt_i, tilt_i+1]. Returns a dict; exact_status is RESOLVED only if
    the first FREE→non-FREE change has a verified record with width ≤ tilt_tol.
    """
    n = len(states)
    first_bad = next((i for i, s in enumerate(states) if s != 'FREE'), None)
    free_idx = [i for i, s in enumerate(states) if s == 'FREE']
    changes = sum(1 for i in range(n - 1) if states[i] != states[i + 1])
    reentrant = first_bad is not None and any(i > first_bad for i in free_idx)
    out = {'free_tilt_grid_deg': None, 'free_tilt_exact_deg': None, 'exact_width_deg': None,
           'limited_by': None if first_bad is None else states[first_bad],
           'max_free_tilt_any_deg': tilts[free_idx[-1]] if free_idx else None,
           'reentrant': int(reentrant), 'state_changes': changes,
           'head_first_violation_deg': next((t for t, h in zip(tilts, heads) if h), None),
           'beam_first_violation_deg': next((t for t, b in zip(tilts, beams) if b), None),
           'actuator_limit_first_deg': next((t for t, s in zip(tilts, states)
                                             if s == 'OUT_OF_LIMITS'), None)}
    if first_bad == 0:
        out['exact_status'] = 'CLOSED_AT_ZERO_TILT'
        return out
    if first_bad is None:
        out['free_tilt_grid_deg'] = out['free_tilt_exact_deg'] = tilts[-1]
        out['exact_status'] = 'FREE_TO_TILT_MAX'
        return out
    out['free_tilt_grid_deg'] = tilts[first_bad - 1]
    recs = [r for r in transitions.get(first_bad - 1, []) if r[2] == bs.VALID]
    if not recs:
        out['exact_status'] = 'UNRESOLVED_NO_RECORD'
        return out
    lo, hi, _, code_hi, verified = min(recs)
    out['exact_hi_deg'], out['exact_code_hi'] = hi, code_hi
    out['free_tilt_exact_deg'] = (lo + hi) / 2.0
    out['exact_width_deg'] = hi - lo
    if hi - lo > tilt_tol + 1e-9 or not verified:
        out['exact_status'] = 'UNRESOLVED_TOLERANCE' if hi - lo > tilt_tol + 1e-9 \
            else 'UNRESOLVED_UNVERIFIED'
    else:
        out['exact_status'] = 'RESOLVED'
    return out


def compare_rows(rows_a, rows_b, key_n, numeric_cols=()):
    """Row-by-row comparison of two keyed row lists → Counter of differences."""
    a = {r[:key_n]: r[key_n:] for r in rows_a}
    b = {r[:key_n]: r[key_n:] for r in rows_b}
    out = Counter({'only_first': len(a.keys() - b.keys()), 'only_second': len(b.keys() - a.keys()),
                   'common': len(a.keys() & b.keys())})
    maxabs = defaultdict(float)
    for k in a.keys() & b.keys():
        for i, (x, y) in enumerate(zip(a[k], b[k])):
            if x == y or (isinstance(x, float) and isinstance(y, float)
                          and math.isnan(x) and math.isnan(y)):
                continue
            out[f'col{i + key_n}'] += 1
            if i + key_n in numeric_cols and x is not None and y is not None:
                maxabs[i + key_n] = max(maxabs[i + key_n], abs(float(x) - float(y)))
    return out, dict(maxabs)


# ---------------------------------------------------------------------------
# Worker jobs (pool initializer: hp._hp_worker_init → bs._WORKER['evaluator'])
# ---------------------------------------------------------------------------

def _eval_job(job):
    lat, nodes = job
    ev = bs._WORKER['evaluator']
    out = []
    for ia, it, iz in nodes:
        r = ev.evaluate(*lat.value(ia, it, iz))
        dh, dbm, do, other = ev.pair_distances(r)
        out.append((ia, it, iz, r.code, r.cause, r.min_margin,
                    *(r.actuators or (None, None, None)), dh, dbm, do, other,
                    (r.reason or '')[:200]))
    return out


def _tcheck_job(job):
    lat, settings, items = job
    ev = bs._WORKER['evaluator']
    out = []
    for src, axis, ia, it, iz, lo, hi, c_lo, c_hi in items:
        a, t, z = lat.value(ia, it, iz)
        poses = ((a, lo, z), (a, hi, z)) if axis == 'tilt' else ((a, t, lo), (a, t, hi))
        codes = [ev.evaluate(*p).code for p in poses]
        regs = [bool(hp.verify_pose(ev, *p)['ok']) for p in poses]
        tol = settings.tilt_tol if axis == 'tilt' else settings.z_tol
        out.append((src, axis, ia, it, iz, lo, hi, c_lo, c_hi, hi - lo,
                    int(hi - lo <= tol + 1e-9), int(codes[0] == c_lo), int(codes[1] == c_hi),
                    int(regs[0]), int(regs[1])))
    return out


def _probe_job(job):
    lat, items = job
    ev = bs._WORKER['evaluator']
    out = []
    for axis, ia, it, iz, margin in items:
        a, t, z = lat.value(ia, it, iz)
        bad, worst, worst_f = 0, bs.VALID, None
        for f in PROBE_FRACTIONS:
            if axis == 'tilt':
                p = (a, t + f * lat.dt, z)
            elif axis == 'z':
                p = (a, t, z + f * lat.dz)
            else:
                p = ((a + f * lat.da) % 360.0, t, z)
            c = ev.evaluate(*p).code
            if c != bs.VALID:
                bad += 1
                if worst_f is None or c > worst:
                    worst, worst_f = c, f
        out.append((axis, ia, it, iz, margin, len(PROBE_FRACTIONS), bad, worst, worst_f))
    return out


# ---------------------------------------------------------------------------

class Validation:
    def __init__(self, args, log):
        self.args, self.log = args, log
        self.profile = bs._load_profile(mp.CONFIG_V1_2)
        self.ref_cov = cm.SearchCoverage(base.REF_SEARCH, self.profile)
        lat_ref = self.ref_cov.lattice
        self.settings = bs.SearchSettings(**{**dict(self.ref_cov.settings),
                                             'scope': tuple(self.ref_cov.settings['scope']),
                                             'azimuth_range': tuple(
                                                 self.ref_cov.settings['azimuth_range']),
                                             'z_range': (lat_ref.z0, lat_ref.z0 + base.Z_SPAN)})
        self.identity = bs.identity(self.profile)
        self.ref = base.load_reference(lat_ref)
        self.ref_exact = base.load_ref_exact()
        self.positions = dict(base.POSITIONS)
        # run 2: must be complete and exactly the current configuration
        self.cov2, self.digests = {}, {}
        for name, xy in self.positions.items():
            cov = cm.SearchCoverage(RUN2 / 'positions' / name, self.profile)
            ev = hp.HeadPositionEvaluator(self.profile, self.settings, xy)
            lat = bs.build_lattice(ev.machine, self.profile, self.settings)
            cid = hp.head_position_config_id(self.identity, self.settings, lat.to_json(), xy)
            if cid != cov.search_config_id:
                raise RuntimeError(f'{name}: a 2. futás konfigurációja ({cov.search_config_id}) '
                                   f'nem a jelenlegi ({cid}).')
            self.cov2[name] = cov
            h = hashlib.sha256()
            for row in cov.db.execute('SELECT ia, it, iz, code, min_margin FROM samples '
                                      'ORDER BY ia, it, iz'):
                h.update(repr(row).encode())
            self.digests[name] = h.hexdigest()
        self.lat = next(iter(self.cov2.values())).lattice
        self.nz = self.lat.nz
        ev0 = hp.HeadPositionEvaluator(self.profile, self.settings, self.positions['C'])
        self.touch, self.tol = ev0.touch, ev0.tolerance
        fingerprint = {
            'validation_version': VALIDATION_VERSION,
            'machine': {k: self.identity.get(k) for k in (
                'machine_fingerprint', 'world_fingerprint', 'registry_fingerprint',
                'profile_config_id', 'config_sha256')},
            'engine_sha256': bs.engine_sha256(), 'module_sha256': hp.module_sha256(),
            'settings': {k: v for k, v in self.settings.to_json().items()
                         if k not in bs.RUNTIME_ONLY_SETTINGS},
            'positions': {n: list(xy) for n, xy in self.positions.items()},
            'run2_search_config_ids': {n: c.search_config_id for n, c in self.cov2.items()},
            'run2_sample_digests': self.digests,
            'reference_search_config_id': self.ref_cov.search_config_id,
            'probe': {'margin_mm': PROBE_MARGIN_MM, 'cap': PROBE_CAP,
                      'fractions': list(PROBE_FRACTIONS)}}
        self.fingerprint = fingerprint
        self.run_id = 'hpfinal-' + hashlib.sha256(json.dumps(
            fingerprint, sort_keys=True).encode()).hexdigest()[:20]
        self.out = OUT_ROOT / self.run_id
        self.out.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.out / 'validation.sqlite'))
        self.db.execute('DROP TABLE IF EXISTS line_limits')     # derived, rebuilt every run
        self.db.executescript(SCHEMA)
        stored = self.db.execute("SELECT value FROM meta WHERE key='fingerprint'").fetchone()
        if stored is None:
            self.db.execute('INSERT INTO meta VALUES (?,?)',
                            ('fingerprint', json.dumps(fingerprint, sort_keys=True)))
            self.db.execute('INSERT INTO meta VALUES (?,?)', ('run_id', json.dumps(self.run_id)))
            for kind, names in (('state', F5), ('pair', PAIRS), ('origin', ORIGINS)):
                self.db.executemany('INSERT OR REPLACE INTO codes VALUES (?,?,?)',
                                    [(kind, i, str(n)) for i, n in enumerate(names)])
            self.db.executemany('INSERT OR REPLACE INTO codes VALUES (?,?,?)',
                                [('raw', c, bs.state_label(c)) for c in range(5)])
            self.db.commit()
        elif json.loads(stored[0]) != json.loads(json.dumps(fingerprint, sort_keys=True)):
            raise bs.SearchConfigMismatch('A validációs adatbázis más konfigurációhoz tartozik.')

    # -- helpers ---------------------------------------------------------------
    def pool(self, xy):
        from multiprocessing import Pool
        return Pool(self.args.processes, initializer=hp._hp_worker_init,
                    initargs=(mp.CONFIG_V1_2, self.settings, xy))

    def run_jobs(self, xy, func, jobs, sink):
        if not jobs:
            return
        pool = self.pool(xy)
        try:
            for rows in pool.imap(func, jobs):
                sink(rows)
                self.db.commit()
        finally:
            pool.terminate()

    def done(self, step):
        return self.db.execute('SELECT 1 FROM progress WHERE step=?', (step,)).fetchone() \
            is not None

    def mark(self, step, value=True):
        self.db.execute('INSERT OR REPLACE INTO progress VALUES (?,?)', (step, json.dumps(value)))
        self.db.commit()

    # -- step 1: audit ---------------------------------------------------------
    def audit(self):
        out = {}
        for label, root in (('run1', self.args.run1), ('run2', RUN2)):
            if root is None or not Path(root).is_dir():
                out[label] = {'available': False}
                continue
            runs = {}
            for name in self.positions:
                path = Path(root) / 'positions' / name / 'search.sqlite'
                db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
                meta = {k: json.loads(v) for k, v in db.execute('SELECT key, value FROM meta')}
                steps = sorted(r[0] for r in db.execute('SELECT step FROM progress'))
                ident = meta['identity']
                runs[name] = {
                    'search_config_id': meta['search_config_id'],
                    'module_sha256': meta.get('head_position', {}).get('module_sha256'),
                    'head_xy_mm': meta.get('head_position', {}).get('head_xy_mm'),
                    'steps': steps, 'complete': {'G0', 'G1', 'G2', 'G3'} <= set(steps),
                    'samples': db.execute('SELECT COUNT(*) FROM samples').fetchone()[0],
                    'pair_samples': db.execute('SELECT COUNT(*) FROM pair_samples').fetchone()[0],
                    'transitions': db.execute('SELECT COUNT(*) FROM transitions').fetchone()[0],
                    'identity_matches_current': all(
                        ident.get(k) == self.identity.get(k) for k in (
                            'machine_fingerprint', 'world_fingerprint', 'registry_fingerprint',
                            'profile_config_id', 'config_sha256')),
                    'timings': meta.get('timings')}
                db.close()
            sdb = sqlite3.connect(f'file:{Path(root) / "head_position.sqlite"}?mode=ro', uri=True)
            pos = {r[0]: {'status': r[1], 'direct_nodes': r[2]} for r in sdb.execute(
                'SELECT name, status, direct_nodes FROM positions')}
            ns = dict(sdb.execute('SELECT position, COUNT(*) FROM node_states GROUP BY position'))
            for name in runs:
                runs[name]['study_status'] = pos.get(name, {}).get('status')
                runs[name]['direct_pass_nodes'] = ns.get(name, 0)
            sdb.close()
            out[label] = {'available': True, 'path': str(root), 'positions': runs}
        return out

    # -- step 2: direct evaluation of every inferred node -------------------------
    def direct_pass_nodes(self, name):
        sdb = sqlite3.connect(f'file:{RUN2 / "head_position.sqlite"}?mode=ro', uri=True)
        rows = list(sdb.execute('SELECT ia, it, iz, state, d_head, d_beam, d_other FROM '
                                'node_states WHERE position=?', (name,)))
        sdb.close()
        return rows

    def step_direct(self, name, xy):
        cov = self.cov2[name]
        have = np.array(cov.direct)
        for ia, it, iz, *_ in self.direct_pass_nodes(name):
            have[ia, it, iz] = True
        for ia, it, iz in self.db.execute('SELECT ia, it, iz FROM direct_samples WHERE '
                                          'position=?', (name,)):
            have[ia, it, iz] = True
        todo = [tuple(int(v) for v in idx) for idx in np.argwhere(~have)]
        self.log(f'  [{name}] közvetlen kiértékelés: {len(todo)} csak következtetett rácspont')
        size = self.settings.batch_size
        jobs = [(self.lat, todo[i:i + size]) for i in range(0, len(todo), size)]
        t0 = time.time()
        self.run_jobs(xy, _eval_job, jobs, lambda rows: self.db.executemany(
            'INSERT OR IGNORE INTO direct_samples VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            [(name, *r) for r in rows]))
        self.add_time(f'direct_s/{name}', time.time() - t0)

    def add_time(self, key, seconds):
        row = self.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        total = (json.loads(row[0]) if row else 0.0) + seconds
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, json.dumps(total)))
        self.db.commit()

    # -- grid assembly -----------------------------------------------------------
    def assemble(self, name):
        lat, shape = self.lat, (self.lat.na, self.lat.nt, self.lat.nz)
        raw = np.full(shape, -1, dtype=np.int8)
        origin = np.zeros(shape, dtype=np.int8)
        dist = np.full(shape + (3,), np.nan)
        cov = self.cov2[name]
        cross = Counter()
        for ia, it, iz, code, dh, dbm, do in cov.db.execute(
                'SELECT ia, it, iz, code, d_head, d_beam, d_other FROM pair_samples'):
            raw[ia, it, iz], origin[ia, it, iz] = code, 1
            dist[ia, it, iz] = tuple(np.nan if d is None else d for d in (dh, dbm, do))
        for ia, it, iz, state, dh, dbm, do in self.direct_pass_nodes(name):
            if origin[ia, it, iz] == 1:                    # evaluated twice: must agree
                cls = hp.classify(int(raw[ia, it, iz]), *dist[ia, it, iz], self.touch,
                                  self.tol)[0]
                cross['search_vs_direct_pass_checked'] += 1
                cross['search_vs_direct_pass_mismatch'] += cls != state
                for k, v in enumerate((dh, dbm, do)):
                    a = dist[ia, it, iz, k]
                    if not ((v is None and np.isnan(a)) or (v is not None and (
                            v == a or (math.isinf(v) and math.isinf(a)) or abs(v - a) <= 1e-9))):
                        cross['search_vs_direct_pass_distance_mismatch'] += 1
                continue
            if state == 'OUT_OF_LIMITS':
                code = bs.OUT_OF_LIMITS
            elif state == 'UNKNOWN':
                code = bs.UNKNOWN
            else:
                code = max(hp.pair_state(d, self.touch, self.tol) for d in (dh, dbm, do))
            raw[ia, it, iz], origin[ia, it, iz] = code, 2
            dist[ia, it, iz] = tuple(np.nan if d is None else d for d in (dh, dbm, do))
        for ia, it, iz, code, dh, dbm, do in self.db.execute(
                'SELECT ia, it, iz, code, d_head, d_beam, d_other FROM direct_samples '
                'WHERE position=?', (name,)):
            raw[ia, it, iz], origin[ia, it, iz] = code, 3
            dist[ia, it, iz] = tuple(np.nan if d is None else d for d in (dh, dbm, do))
        if (origin == 0).any():
            raise RuntimeError(f'{name}: {(origin == 0).sum()} rácspont kiértékeletlen.')
        state = np.zeros(shape, dtype=np.int8)
        prim = np.zeros(shape, dtype=np.int8)
        sec = np.zeros(shape, dtype=np.int8)
        head_v = np.zeros(shape, dtype=np.int8)
        beam_v = np.zeros(shape, dtype=np.int8)
        incons = Counter()
        for ia in range(lat.na):
            for it in range(lat.nt):
                for iz in range(lat.nz):
                    code = int(raw[ia, it, iz])
                    dh, dbm, do = (None if np.isnan(x) else float(x) for x in dist[ia, it, iz])
                    cls, pair, _ = hp.classify(code, dh, dbm, do, self.touch, self.tol)
                    s, p, q = final_class(cls, pair)
                    if (code == bs.VALID) != (s == 'FREE'):
                        incons['raw_code_vs_class'] += 1
                    if cls == 'OTHER_PAIR':
                        incons['other_pair'] += 1
                    state[ia, it, iz], prim[ia, it, iz] = F5_CODE[s], PAIR_CODE[p]
                    sec[ia, it, iz] = PAIR_CODE[q]
                    head_v[ia, it, iz] = hp.pair_state(dh, self.touch, self.tol)
                    beam_v[ia, it, iz] = hp.pair_state(dbm, self.touch, self.tol)
        return {'raw': raw, 'origin': origin, 'dist': dist, 'state': state, 'primary': prim,
                'secondary': sec, 'head_v': head_v, 'beam_v': beam_v, 'cross': cross,
                'inconsistent': incons}

    # -- step 3: bisect grid transitions the search never saw ----------------------
    def search_transitions(self, name):
        return list(self.cov2[name].db.execute(
            'SELECT axis, ia, it, iz, lo, hi, code_lo, code_hi FROM transitions'))

    def step_g3extra(self, name, xy, g):
        raw = g['raw']
        have = {(r[0], r[1], r[2], r[3]) for r in self.search_transitions(name)}
        have |= {tuple(r) for r in self.db.execute(
            'SELECT axis, ia, it, iz FROM extra_done WHERE position=?', (name,))}
        items = []
        for axis, k in (('tilt', 1), ('z', 2)):
            lo = raw[:, :-1, :] if k == 1 else raw[:, :, :-1]
            hi = raw[:, 1:, :] if k == 1 else raw[:, :, 1:]
            for ia, it, iz in np.argwhere(lo != hi):
                key = (axis, int(ia), int(it), int(iz))
                if key not in have:
                    items.append((*key, int(lo[ia, it, iz]), int(hi[ia, it, iz])))
        self.log(f'  [{name}] G3-kiegészítés: {len(items)} új rácsátmenet felezése')
        size = max(1, self.settings.batch_size // 8)
        jobs = [(self.lat, self.settings, items[i:i + size]) for i in range(0, len(items), size)]

        def sink(rows, done_items=None):
            self.db.executemany('INSERT OR IGNORE INTO extra_transitions VALUES '
                                '(?,?,?,?,?,?,?,?,?)', [(name, *r) for r in rows])
        # mark every item of a finished batch as done (also those with no record)
        pool = self.pool(xy) if jobs else None
        try:
            for job, rows in zip(jobs, pool.imap(bs._bisect_job, jobs) if pool else []):
                sink(rows)
                self.db.executemany('INSERT OR IGNORE INTO extra_done VALUES (?,?,?,?,?)',
                                    [(name, *it[:4]) for it in job[2]])
                self.db.commit()
        finally:
            if pool is not None:
                pool.terminate()
        return len(items)

    # -- step 4: verify every boundary interval -------------------------------------
    def all_transitions(self, name):
        rows = [('search', *r) for r in self.search_transitions(name)]
        rows += [('validation_g3', *r) for r in self.db.execute(
            'SELECT axis, ia, it, iz, lo, hi, code_lo, code_hi FROM extra_transitions '
            'WHERE position=?', (name,))]
        return rows

    def step_tcheck(self, name, xy):
        done = {tuple(r) for r in self.db.execute(
            'SELECT source, axis, ia, it, iz, lo FROM transition_checks WHERE position=?',
            (name,))}
        todo = [r for r in self.all_transitions(name) if r[:5] + (r[5],) not in done]
        self.log(f'  [{name}] határpont-ellenőrzés: {len(todo)} intervallum')
        size = max(1, self.settings.batch_size // 8)
        jobs = [(self.lat, self.settings, todo[i:i + size]) for i in range(0, len(todo), size)]
        t0 = time.time()
        self.run_jobs(xy, _tcheck_job, jobs, lambda rows: self.db.executemany(
            'INSERT OR IGNORE INTO transition_checks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            [(name, *r) for r in rows]))
        self.add_time(f'tcheck_s/{name}', time.time() - t0)

    # -- step 5: sliver probe ---------------------------------------------------------
    def step_probe(self, name, xy, g):
        if self.done(f'probe/{name}'):
            return
        raw, dist = g['raw'], g['dist']
        with np.errstate(invalid='ignore'):
            margin = np.nanmin(np.where(np.isnan(dist), np.inf, dist), axis=3) - hp.CLEARANCE_MM
        items = []
        lat = self.lat
        for axis in ('tilt', 'z', 'azimuth'):
            if axis == 'azimuth':
                lo_c, hi_c = raw, np.roll(raw, -1, axis=0)
                lo_m, hi_m = margin, np.roll(margin, -1, axis=0)
            else:
                k = 1 if axis == 'tilt' else 2
                sl_lo = (slice(None), slice(None, -1), slice(None)) if k == 1 else \
                    (slice(None), slice(None), slice(None, -1))
                sl_hi = (slice(None), slice(1, None), slice(None)) if k == 1 else \
                    (slice(None), slice(None), slice(1, None))
                lo_c, hi_c, lo_m, hi_m = raw[sl_lo], raw[sl_hi], margin[sl_lo], margin[sl_hi]
            m = np.minimum(lo_m, hi_m)
            mask = (lo_c == bs.VALID) & (hi_c == bs.VALID) & (m < PROBE_MARGIN_MM)
            idx = np.argwhere(mask)
            order = np.argsort(m[mask], kind='stable')[:PROBE_CAP]
            items += [(axis, int(idx[i][0]), int(idx[i][1]), int(idx[i][2]),
                       float(m[tuple(idx[i])])) for i in order]
        self.log(f'  [{name}] rés-szonda: {len(items)} VALID–VALID él (margó < '
                 f'{PROBE_MARGIN_MM} mm), élenként {len(PROBE_FRACTIONS)} belső pont')
        size = 50
        jobs = [(lat, items[i:i + size]) for i in range(0, len(items), size)]
        t0 = time.time()
        self.run_jobs(xy, _probe_job, jobs, lambda rows: self.db.executemany(
            'INSERT OR REPLACE INTO sliver_probe VALUES (?,?,?,?,?,?,?,?,?,?)',
            [(name, *r) for r in rows]))
        self.add_time(f'probe_s/{name}', time.time() - t0)
        self.mark(f'probe/{name}', len(items))

    def registry_failure_kinds(self, name, checks):
        """Re-examine boundary ends where registry.check disagreed.

        'margin_tie': every disagreeing pair has a search distance equal to its required
        clearance (|d − required| ≤ 1e-6) and the registry lists it as not closer
        (inf / ≥ d): registry.check lists pairs only inside the margin, so at exactly
        the margin it may drop the pair depending on 1e-15 mm rounding. Contact /
        no-contact still agree, which is what the state needs. Anything else: 'mismatch'.
        """
        bad = [k for k, v in checks.items() if not v[3]]
        if not bad:
            return {}
        ev = hp.HeadPositionEvaluator(self.profile, self.settings, self.positions[name])
        lat, out = self.lat, {}
        for key in bad:
            src, axis, ia, it, iz, lo = key
            hi = next(r[6] for r in self.all_transitions(name) if r[:6] == key)
            a, t, z = lat.value(ia, it, iz)
            kinds, tie_seen = [], False
            for x in (lo, hi):
                pose = (a, x, z) if axis == 'tilt' else (a, t, x)
                v = hp.verify_pose(ev, *pose)
                for c in v['checks']:
                    req = next(p.required for p in ev.partners
                               if p.component_id == c['partner'])
                    d, rd = c['search_distance_mm'], c['registry_distance_mm']
                    tie = abs(d - req) <= 1e-6
                    tie_seen |= tie
                    if not c['ok']:
                        kinds.append(tie and rd >= d - 1e-6)
            # the failure may not reproduce (rounding-dependent): a tie pair still explains it
            out[key] = 'margin_tie' if tie_seen and all(kinds) else 'mismatch'
        return out

    # -- step 6: final grid, lines, comparisons ---------------------------------------
    def reference5(self):
        if getattr(self, '_ref5', None) is None:
            ref_cls, _, _, ref_primary = self.ref
            ref5 = np.zeros((self.lat.na, self.lat.nt, self.nz), dtype=np.int8)
            for idx in np.ndindex(ref5.shape):
                c = hp.CLASSES[ref_cls[idx]]
                ref5[idx] = F5_CODE[final_class(c, 'BEAM_TO_BED' if ref_primary[idx]
                                                else 'HEAD_TO_BED')[0]]
            self._ref5 = ref5
        return self._ref5

    def finalize(self, name, g):
        lat, nz = self.lat, self.nz
        ref5 = self.reference5()
        cov = self.cov2[name]
        search_code, search_direct = cov.filled, cov.direct
        st, raw = g['state'], g['raw']
        # grid table
        self.db.execute('DELETE FROM grid WHERE position=?', (name,))
        rows = []
        for ia, it, iz in np.ndindex(st.shape):
            dh, dbm, _ = g['dist'][ia, it, iz]
            rows.append((name, ia, it, iz, int(raw[ia, it, iz]), int(st[ia, it, iz]),
                         int(g['primary'][ia, it, iz]), int(g['secondary'][ia, it, iz]),
                         int(g['origin'][ia, it, iz]), int(search_code[ia, it, iz]),
                         int(search_direct[ia, it, iz]), int(ref5[ia, it, iz]),
                         None if np.isnan(dh) else float(dh),
                         None if np.isnan(dbm) else float(dbm)))
        self.db.executemany('INSERT INTO grid VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', rows)
        self.db.commit()
        # inference check: the search's inferred states vs direct values
        inf_mask = ~search_direct
        inf_mismatch = Counter()
        for ia, it, iz in np.argwhere(inf_mask & (search_code != raw)):
            inf_mismatch[f'{bs.state_label(int(search_code[ia, it, iz]))}→'
                         f'{bs.state_label(int(raw[ia, it, iz]))}'] += 1
        # reference comparison (containment: never tighter than 'head anywhere')
        free, ref_free = st == F5_CODE['FREE'], ref5 == F5_CODE['FREE']
        ool, ref_ool = st == F5_CODE['OUT_OF_LIMITS'], ref5 == F5_CODE['OUT_OF_LIMITS']
        ref_col = np.isin(ref5, [F5_CODE['HEAD_TO_BED'], F5_CODE['BEAM_TO_BED']])
        cmp_ref = {'gained_nodes': int((free & ref_col).sum()),
                   'lost_nodes': int((~free & ref_free).sum()),
                   'limit_state_mismatch': int((ool != ref_ool).sum()),
                   'still_collision_nodes': int((~free & ref_col & ~ool).sum())}
        # transitions and their checks
        checks = {}
        for src, axis, ia, it, iz, lo, hi, c_lo, c_hi, w, wt, rl, rh, gl, gh in self.db.execute(
                'SELECT source, axis, ia, it, iz, lo, hi, code_lo, code_hi, width, within_tol, '
                'recode_lo_ok, recode_hi_ok, registry_lo_ok, registry_hi_ok FROM '
                'transition_checks WHERE position=?', (name,)):
            checks[(src, axis, ia, it, iz, lo)] = (w, wt, rl and rh, gl and gh)
        ties = self.registry_failure_kinds(name, checks)
        for key, kind in ties.items():
            if kind == 'margin_tie':                  # state agreement verified, see helper
                w, wt, rc, _ = checks[key]
                checks[key] = (w, wt, rc, True)
        trs = self.all_transitions(name)
        tstat = {'intervals': len(trs), 'checked': 0, 'width_over_tol': 0, 'recode_fail': 0,
                 'registry_fail': 0, 'registry_margin_tie': sum(
                     v == 'margin_tie' for v in ties.values()),
                 'registry_margin_tie_examples': [list(k) for k, v in ties.items()
                                                  if v == 'margin_tie'][:5],
                 'max_width': {'tilt': 0.0, 'z': 0.0},
                 'by_source': Counter(r[0] for r in trs),
                 'multi_transition_cells': 0}
        per_cell = Counter((r[1], r[2], r[3], r[4]) for r in trs)
        tstat['multi_transition_cells'] = sum(1 for v in per_cell.values() if v > 1)
        tilt_tr = defaultdict(list)
        for src, axis, ia, it, iz, lo, hi, c_lo, c_hi in trs:
            ck = checks.get((src, axis, ia, it, iz, lo))
            ok = False
            if ck is not None:
                tstat['checked'] += 1
                w, wt, rc, rg = ck
                tstat['width_over_tol'] += not wt
                tstat['recode_fail'] += not rc
                tstat['registry_fail'] += not rg
                tstat['max_width'][axis] = max(tstat['max_width'][axis], w)
                ok = bool(wt and rc and rg)
            if axis == 'tilt':
                tilt_tr[(ia, iz)].append((it, (lo, hi, c_lo, c_hi, ok)))
        tstat['by_source'] = dict(tstat['by_source'])
        # z-direction non-monotonic free sets
        z_split = 0
        for ia in range(lat.na):
            for it in range(lat.nt):
                f = free[ia, it, :].astype(np.int8)
                z_split += int(np.sum(np.diff(f) == 1) + (f[0] == 1) > 1)
        # probe
        probe = {'edges': 0, 'edges_with_violation': 0, 'points': 0, 'violating_points': 0}
        for axis, edges, bad_edges, pts, bad in self.db.execute(
                'SELECT axis, COUNT(*), SUM(violations > 0), SUM(points), SUM(violations) '
                'FROM sliver_probe WHERE position=? GROUP BY axis', (name,)):
            probe[axis] = {'edges': edges, 'edges_with_violation': bad_edges or 0}
            probe['edges'] += edges
            probe['edges_with_violation'] += bad_edges or 0
            probe['points'] += pts or 0
            probe['violating_points'] += bad or 0
        # lines
        run2 = {}
        sdb = sqlite3.connect(f'file:{RUN2 / "head_position.sqlite"}?mode=ro', uri=True)
        for a, z, fe, lb in sdb.execute('SELECT azimuth_deg, plate_z_mm, free_tilt_exact_deg, '
                                        'limited_by FROM limits WHERE position=?', (name,)):
            run2[(round(a, 3), round(z, 3))] = (fe, lb)
        sdb.close()
        tilts = [lat.t0 + i * lat.dt for i in range(lat.nt)]
        lines, run2_diff, lim_change = [], Counter(), Counter()
        ev = hp.HeadPositionEvaluator(self.profile, self.settings, self.positions[name])
        for ia in range(lat.na):
            a = round((lat.a0 + ia * lat.da) % 360.0, 3)
            for iz in range(nz):
                z = round(lat.z0 + iz * lat.dz, 3)
                names = [F5[c] for c in st[ia, :, iz]]
                tr = defaultdict(list)
                for it, rec in tilt_tr.get((ia, iz), []):
                    tr[it].append(rec)
                r = analyse_line(names, tilts, g['head_v'][ia, :, iz], g['beam_v'][ia, :, iz],
                                 tr, lat.dt, self.settings.tilt_tol)
                rnames = [F5[c] for c in ref5[ia, :, iz]]
                rb = next((i for i, s in enumerate(rnames) if s != 'FREE'), None)
                rfree_grid = None if rb == 0 else tilts[(rb if rb is not None else len(tilts)) - 1]
                rexact = self.ref_exact.get((a, z))
                fb = next((i for i, s in enumerate(names) if s != 'FREE'), None)
                sec = None
                if fb is not None and g['secondary'][ia, fb, iz]:
                    sec = PAIRS[g['secondary'][ia, fb, iz]]
                r2 = run2.get((a, z), (None, None))
                r2_lb = r2[1]
                if r2_lb in ('MIXED_HEAD_PRIMARY', 'MIXED_BEAM_PRIMARY'):
                    r2_lb = 'HEAD_TO_BED' if r2_lb == 'MIXED_HEAD_PRIMARY' else 'BEAM_TO_BED'
                r2_lb = None if r2_lb in (None, 'None') else r2_lb
                if r2_lb != r['limited_by']:
                    run2_diff['limited_by'] += 1
                fe = r['free_tilt_exact_deg']
                if (r2[0] is None) != (fe is None) or (fe is not None and abs(r2[0] - fe) > 1e-6):
                    run2_diff['free_tilt_exact'] += 1
                exact_lb = None
                if r.get('exact_code_hi') is not None:
                    if r['exact_code_hi'] in (bs.OUT_OF_LIMITS, bs.UNKNOWN):
                        exact_lb = F5[F5_CODE['OUT_OF_LIMITS' if r['exact_code_hi'] ==
                                              bs.OUT_OF_LIMITS else 'UNKNOWN']]
                    else:            # pair at the outer end of the bisected interval
                        res = ev.evaluate(a, r['exact_hi_deg'], z)
                        cls, pair, _ = hp.classify(res.code, *ev.pair_distances(res)[:3],
                                                   self.touch, self.tol)
                        exact_lb = final_class(cls, pair)[0]
                lim_change[(r['limited_by'], exact_lb)] += r['limited_by'] != exact_lb
                lines.append({
                    'position': name, 'azimuth_deg': a, 'plate_z_mm': z, **{
                        k: r[k] for k in ('free_tilt_grid_deg', 'free_tilt_exact_deg',
                                          'exact_width_deg', 'exact_status', 'limited_by')},
                    'exact_limited_by': exact_lb,
                    'secondary_pair': sec,
                    **{k: r[k] for k in ('max_free_tilt_any_deg', 'reentrant', 'state_changes',
                                         'head_first_violation_deg', 'beam_first_violation_deg',
                                         'actuator_limit_first_deg')},
                    'reference_free_tilt_grid_deg': rfree_grid,
                    'reference_free_tilt_exact_deg': rexact,
                    'reference_limited_by': None if rb is None else rnames[rb],
                    'gain_exact_deg': None if fe is None else round(fe - (rexact or 0.0), 6),
                    'run2_free_tilt_exact_deg': r2[0], 'run2_limited_by': r2[1]})
        self.db.execute('DELETE FROM line_limits WHERE position=?', (name,))
        self.db.executemany('INSERT INTO line_limits VALUES (' + ','.join('?' * 22) + ')',
                            [tuple(r.values()) for r in lines])
        self.db.commit()
        # per-position summary
        counts = Counter(F5[c] for c in st.ravel())
        orig = Counter(ORIGINS[c] for c in g['origin'].ravel())
        status = Counter(r['exact_status'] for r in lines)
        lim = Counter(r['limited_by'] for r in lines)
        gains = [r['gain_exact_deg'] for r in lines
                 if r['reference_limited_by'] in ('HEAD_TO_BED', 'BEAM_TO_BED')
                 and r['gain_exact_deg'] is not None]
        best_az, best_z = {}, {}
        for r in lines:
            v = r['free_tilt_exact_deg']
            if v is None:
                continue
            if v > best_az.get(r['azimuth_deg'], (-1,))[0]:
                best_az[r['azimuth_deg']] = (v, r['plate_z_mm'])
            if v > best_z.get(r['plate_z_mm'], (-1,))[0]:
                best_z[r['plate_z_mm']] = (v, r['azimuth_deg'])
        alldir = {}
        for z in sorted({r['plate_z_mm'] for r in lines}):
            vals = [r['free_tilt_exact_deg'] for r in lines if r['plate_z_mm'] == z]
            ref_vals = [r['reference_free_tilt_exact_deg'] for r in lines if r['plate_z_mm'] == z]
            alldir[z] = (None if any(v is None for v in vals) else min(vals),
                         None if any(v is None for v in ref_vals) else min(ref_vals))
        n = st.size
        return {
            'head_xy_mm': list(self.positions[name]),
            'lattice_nodes': n,
            'search_direct_nodes': int(search_direct.sum()),
            'search_inferred_nodes': int((~search_direct).sum()),
            'origin_counts': dict(orig),
            'directly_evaluated_nodes': int(sum(v for k, v in orig.items() if k != 'none')),
            'states': {s: counts.get(s, 0) for s in F5},
            'states_total_equals_nodes': sum(counts.values()) == n,
            'free_share': counts.get('FREE', 0) / n,
            'free_share_within_kinematic_limits':
                counts.get('FREE', 0) / max(1, n - counts.get('OUT_OF_LIMITS', 0)),
            'mixed_nodes_with_secondary_pair': int((g['secondary'] > 0).sum()),
            'search_inference_checked': int(inf_mask.sum()),
            'search_inference_mismatch': dict(inf_mismatch),
            'cross_check': dict(g['cross']), 'classification_inconsistent': dict(g['inconsistent']),
            'reference_comparison': cmp_ref,
            'transitions': tstat, 'z_nonmonotonic_lines': z_split,
            'tilt_reentrant_lines': int(sum(r['reentrant'] for r in lines)),
            'sliver_probe': probe,
            'lines': len(lines), 'exact_status': dict(status), 'limited_by': {
                str(k): v for k, v in lim.items()},
            'beam_first_lines': lim.get('BEAM_TO_BED', 0),
            'head_first_lines': lim.get('HEAD_TO_BED', 0),
            'exact_limited_by': {str(k): v for k, v in Counter(
                r['exact_limited_by'] for r in lines).items()},
            'grid_vs_exact_limit_changes': {f'{k[0]}→{k[1]}': v for k, v in lim_change.items()
                                            if v},
            'lines_with_mixed_secondary': int(sum(r['secondary_pair'] is not None
                                                  for r in lines)),
            'gain_exact_deg': {'lines': len(gains),
                               'median': float(np.median(gains)) if gains else None,
                               'mean': float(np.mean(gains)) if gains else None,
                               'max': max(gains) if gains else None,
                               'negative_lines': int(sum(v < -1e-6 for v in gains))},
            'run2_line_differences': dict(run2_diff),
            'best_tilt_per_azimuth': {str(k): v for k, v in sorted(best_az.items())},
            'best_tilt_per_z': {str(k): v for k, v in sorted(best_z.items())},
            'all_directions_free_tilt': {str(k): v for k, v in alldir.items()},
        }, lines

    # -- run 1 ↔ run 2 ------------------------------------------------------------------
    def compare_runs(self):
        root1 = self.args.run1
        if root1 is None or not Path(root1).is_dir():
            return {'available': False}
        out = {}
        s1 = sqlite3.connect(f'file:{Path(root1) / "head_position.sqlite"}?mode=ro', uri=True)
        s2 = sqlite3.connect(f'file:{RUN2 / "head_position.sqlite"}?mode=ro', uri=True)
        for name in self.positions:
            d1 = sqlite3.connect(f'file:{Path(root1) / "positions" / name / "search.sqlite"}'
                                 '?mode=ro', uri=True)
            d2 = self.cov2[name].db
            res = {}
            q = ('SELECT ia, it, iz, generation, azimuth, tilt, z, code, cause, min_margin, '
                 'z1, z2, z3, reason FROM samples')
            c, mx = compare_rows(list(d1.execute(q)), list(d2.execute(q)), 3,
                                 numeric_cols=(4, 5, 6, 9, 10, 11, 12))
            res['samples'] = {'counts': dict(c), 'max_abs': mx}
            q = 'SELECT ia, it, iz, code, d_head, d_beam, d_other, other FROM pair_samples'
            c, mx = compare_rows(list(d1.execute(q)), list(d2.execute(q)), 3,
                                 numeric_cols=(4, 5, 6))
            res['pair_samples'] = {'counts': dict(c), 'max_abs': mx}
            q = 'SELECT axis, ia, it, iz, lo, hi, code_lo, code_hi FROM transitions'
            c, mx = compare_rows(list(d1.execute(q)), list(d2.execute(q)), 5,
                                 numeric_cols=(5,))
            res['transitions'] = {'counts': dict(c), 'max_abs': mx}
            q = ('SELECT ia, it, iz, reference_state, state, primary_pair, state_detail, d_head, '
                 'd_beam, d_other, search_state FROM node_states WHERE position=?')
            c, mx = compare_rows(list(s1.execute(q, (name,))), list(s2.execute(q, (name,))), 3,
                                 numeric_cols=(7, 8, 9))
            res['node_states'] = {'counts': dict(c), 'max_abs': mx}
            q = 'SELECT * FROM limits WHERE position=?'
            c, mx = compare_rows(list(s1.execute(q, (name,))), list(s2.execute(q, (name,))), 3,
                                 numeric_cols=tuple(range(3, 9)))
            res['limits'] = {'counts': dict(c), 'max_abs': mx}
            sm1 = json.loads(s1.execute('SELECT summary FROM positions WHERE name=?',
                                        (name,)).fetchone()[0])
            sm2 = json.loads(s2.execute('SELECT summary FROM positions WHERE name=?',
                                        (name,)).fetchone()[0])
            m1 = json.loads(d1.execute("SELECT value FROM meta WHERE key='head_position'")
                            .fetchone()[0])
            m2 = json.loads(d2.execute("SELECT value FROM meta WHERE key='head_position'")
                            .fetchone()[0])
            diff_keys = sorted(k for k in set(sm1) | set(sm2) if sm1.get(k) != sm2.get(k))
            res['summary_keys_differing'] = diff_keys
            res['configuration'] = {
                'search_config_id': [sm1['search_config_id'], sm2['search_config_id']],
                'module_sha256': [m1.get('module_sha256'), m2.get('module_sha256')],
                'machine_identity_equal': json.loads(d1.execute(
                    "SELECT value FROM meta WHERE key='identity'").fetchone()[0]) == json.loads(
                    d2.execute("SELECT value FROM meta WHERE key='identity'").fetchone()[0]),
                'settings_equal': d1.execute("SELECT value FROM meta WHERE key='settings'")
                .fetchone()[0] == d2.execute("SELECT value FROM meta WHERE key='settings'")
                .fetchone()[0]}
            res['algorithm'] = {'verified_boundaries': [sm1['checks']['verified_boundaries'],
                                                        sm2['checks']['verified_boundaries']]}
            res['timings'] = {'run1': sm1.get('timings'), 'run2': sm2.get('timings')}
            d1.close()
            out[name] = res
            # categorised rows
            cats = {
                ('configuration', 'search_config_id'): int(sm1['search_config_id'] !=
                                                           sm2['search_config_id']),
                ('configuration', 'module_sha256'): int(m1.get('module_sha256') !=
                                                        m2.get('module_sha256')),
                ('algorithm', 'verify_pose_result'): int(sm1['checks']['verified_boundaries'] !=
                                                         sm2['checks']['verified_boundaries']),
                ('sampling', 'sample_set'): res['samples']['counts'].get('only_first', 0) +
                res['samples']['counts'].get('only_second', 0),
                ('sampling', 'transition_set'): res['transitions']['counts'].get('only_first', 0)
                + res['transitions']['counts'].get('only_second', 0),
                ('classification', 'sample_code'): res['samples']['counts'].get('col7', 0),
                ('classification', 'node_state'): res['node_states']['counts'].get('col4', 0),
                ('classification', 'line_limited_by'): res['limits']['counts'].get('col10', 0),
                ('numeric', 'pair_distances'): sum(res['pair_samples']['counts'].get(f'col{i}', 0)
                                                   for i in (4, 5, 6)),
                ('numeric', 'transition_bounds'): res['transitions']['counts'].get('col5', 0),
                ('numeric', 'line_free_tilt_exact'): res['limits']['counts'].get('col7', 0)}
            for (cat, item), cnt in cats.items():
                self.db.execute('INSERT OR REPLACE INTO run_diff VALUES (?,?,?,?,?,?)',
                                (name, 'run1_vs_run2', cat, item, cnt, None))
        self.db.commit()
        s1.close()
        s2.close()
        return out

    # -- figures ---------------------------------------------------------------------
    def draw(self, all_lines):
        lat = self.lat
        az = [(lat.a0 + i * lat.da) % 360.0 for i in range(lat.na)]
        by = {(r['position'], r['azimuth_deg'], r['plate_z_mm']): r for r in all_lines}
        names = list(self.positions)
        theta = np.radians(az + [az[0]])
        fig, axes = plt.subplots(2, 3, figsize=(15, 12), subplot_kw={'projection': 'polar'})
        for ax, z in zip(axes.ravel(), POLAR_Z):
            def series(key, pos):
                v = []
                for a in az:
                    r = by.get((pos, round(a, 3), z))
                    x = None if r is None else r[key]
                    v.append(0.0 if x is None else x)
                return v + v[:1]
            ax.plot(theta, series('reference_free_tilt_exact_deg', names[0]), color=REF_COLOR,
                    lw=2.4, ls='--', label='referencia („fej bárhol”, 02.7.2)')
            for color, pos in zip(SERIES, names):
                ax.plot(theta, series('free_tilt_exact_deg', pos), color=color, lw=1.6,
                        label=f'{pos} {tuple(int(v) for v in self.positions[pos])}')
            ax.set_title(f'asztal Z = {z:g} mm', fontsize=11, pad=18)
            ax.set_rlim(0, 30)
            ax.set_rticks([5, 10, 15, 20, 25, 30])
            ax.tick_params(labelsize=8, colors='#52514e')
            ax.grid(color='#e1e0d9', lw=0.8)
        h, lab = axes[0, 0].get_legend_handles_labels()
        fig.legend(h, lab, loc='lower center', ncol=7, fontsize=9, frameon=False)
        fig.suptitle('TASK-02.7.5 lezárás – folytonosan szabad dőlés 0°-tól (fok) azimut szerint, '
                     'közvetlenül kiértékelt teljes rácson\n' + base.BANNER, fontsize=10)
        fig.tight_layout(rect=(0, 0.05, 1, 0.94), h_pad=4.0)
        fig.savefig(self.out / 'final_polar.png', dpi=110)
        plt.close(fig)
        # difference map: gain over the reference
        from matplotlib.colors import LinearSegmentedColormap
        blues = LinearSegmentedColormap.from_list('blues', ['#f0efec', '#cde2fb', '#86b6ef',
                                                            '#3987e5', '#1c5cab', '#0d366b'])
        blues.set_bad('#d9d8d2')
        zs = [lat.z0 + i * lat.dz for i in range(self.nz)]
        fig, axes = plt.subplots(2, 3, figsize=(15, 9.5), sharex=True, sharey=True)
        vmax = max((r['gain_exact_deg'] or 0) for r in all_lines)
        im = None
        for ax, pos in zip(axes.ravel(), names):
            grid = np.full((len(zs), len(az)), np.nan)
            beam_pts, unres_pts, reent_pts = [], [], []
            for ia, a in enumerate(az):
                for iz, z in enumerate(zs):
                    r = by.get((pos, round(a, 3), round(z, 3)))
                    if r is None:
                        continue
                    if r['reference_limited_by'] in ('HEAD_TO_BED', 'BEAM_TO_BED') and \
                            r['gain_exact_deg'] is not None:
                        grid[iz, ia] = r['gain_exact_deg']
                    if (r['exact_limited_by'] or r['limited_by']) == 'BEAM_TO_BED':
                        beam_pts.append((a, z))
                    if r['exact_status'].startswith('UNRESOLVED'):
                        unres_pts.append((a, z))
                    if r['reentrant']:
                        reent_pts.append((a, z))
            im = ax.imshow(np.ma.masked_invalid(grid), origin='lower', aspect='auto', cmap=blues,
                           vmin=0, vmax=vmax, extent=(az[0] - lat.da / 2, az[-1] + lat.da / 2,
                                                      zs[0] - lat.dz / 2, zs[-1] + lat.dz / 2))
            if beam_pts:
                ax.scatter(*zip(*beam_pts), s=9, facecolors='none', edgecolors='#eb6834', lw=0.9,
                           label='a híd az első korlát')
            if reent_pts:
                ax.scatter(*zip(*reent_pts), s=10, marker='+', color='#0b0b0b', lw=0.7,
                           label='nem monoton (újra szabad)')
            if unres_pts:
                ax.scatter(*zip(*unres_pts), s=12, marker='x', color='#d03b3b', lw=0.9,
                           label='feloldatlan')
            ax.set_title(f'{pos} {tuple(int(v) for v in self.positions[pos])}', fontsize=11)
            ax.set_xticks(range(0, 361, 60))
        for ax in axes[-1]:
            ax.set_xlabel('azimut (°)')
        for ax in axes[:, 0]:
            ax.set_ylabel('asztal Z (mm)')
        cb = fig.colorbar(im, ax=axes, shrink=0.85, pad=0.02)
        cb.set_label('dőlésnyereség a referenciához képest (°); szürke: nem ütközés korlátozta')
        handles = {}
        for ax in axes.ravel():
            for h, lab in zip(*ax.get_legend_handles_labels()):
                handles.setdefault(lab, h)
        if handles:
            fig.legend(handles.values(), handles.keys(), loc='lower center', ncol=3, fontsize=9,
                       frameon=False)
        fig.suptitle('TASK-02.7.5 lezárás – különbségtérkép (fejpozíció − „fej bárhol”)\n'
                     + base.BANNER, fontsize=10)
        fig.savefig(self.out / 'final_difference_map.png', dpi=110, bbox_inches='tight')
        plt.close(fig)

    # -- main --------------------------------------------------------------------------
    def run(self):
        started = time.time()
        self.log(f'Futásazonosító: {self.run_id}')
        audit = self.audit()
        summaries, all_lines = {}, []
        for name, xy in self.positions.items():
            self.log(f'Fejpozíció {name} = {xy}')
            if not self.done(f'direct/{name}'):
                self.step_direct(name, xy)
                self.mark(f'direct/{name}')
            g = self.assemble(name)
            if not self.done(f'g3extra/{name}'):
                n = self.step_g3extra(name, xy, g)
                self.mark(f'g3extra/{name}', n)
            if not self.done(f'tcheck/{name}'):
                self.step_tcheck(name, xy)
                self.mark(f'tcheck/{name}')
            self.step_probe(name, xy, g)
            s, lines = self.finalize(name, g)
            s['seconds'] = {k.split('/')[0]: json.loads(v) for k, v in self.db.execute(
                'SELECT key, value FROM meta WHERE key LIKE ?', (f'%/{name}',))}
            summaries[name] = s
            all_lines += lines
            self.log(f'  [{name}] kész: állapotok {s["states"]}, következtetési eltérés '
                     f'{s["search_inference_mismatch"]}, határpont-hiba '
                     f'{s["transitions"]["width_over_tol"]}/{s["transitions"]["recode_fail"]}/'
                     f'{s["transitions"]["registry_fail"]}, rés {s["sliver_probe"]["edges_with_violation"]}')
        runs = self.compare_runs()
        self.draw(all_lines)
        with (self.out / 'final_line_limits.csv').open('w', encoding='utf-8', newline='') as h:
            w = csv.DictWriter(h, fieldnames=list(all_lines[0]) + ['machine_fingerprint',
                                                                   'run_id'])
            w.writeheader()
            for r in all_lines:
                w.writerow({**r, 'machine_fingerprint': FP, 'run_id': self.run_id})
        summary = {
            'study': 'TASK-02.7.5 final validation', 'run_id': self.run_id,
            'fingerprint': self.fingerprint, 'qualification': bs.QUALIFICATION,
            'user_excluded': {'label': sm.USER_EXCLUSION_LABEL,
                              'components': list(sm.USER_EXCLUDED)},
            'not_fully_validated': [u for u in bs.PoseEvaluator(self.profile).unchecked
                                    if u['component'] not in sm.USER_EXCLUDED],
            'audit': audit, 'positions': summaries, 'run1_vs_run2': runs,
            'wall_time_this_run_s': round(time.time() - started, 1),
            'memory_this_run': bs.memory_mb()}
        (self.out / 'final_summary.json').write_text(
            json.dumps(summary, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',
                        ('summary', json.dumps(summary, default=str)))
        self.db.commit()
        self.db.close()
        self.log(f'Kész: {self.out} ({summary["wall_time_this_run_s"]} s)')
        return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('--processes', type=int, default=4)
    ap.add_argument('--run1', type=Path, default=RUN1_DEFAULT,
                    help='az első (archivált) futás könyvtára; hiányában kimarad')
    args = ap.parse_args(argv)
    if not args.run1.is_dir():
        args.run1 = None
    return Validation(args, lambda m: print(m, flush=True)).run()


if __name__ == '__main__':
    sys.exit(main())
