#!/usr/bin/env python3
"""TASK-02.7.6A.1 – closing audit and verified export (no recomputation).

  tests    run every test group separately (scripts/run_tests.py --suite X), keep each
           log and exit code, and record the source tree digest before / after
  export   audit the finished run ``mtq-955a72e14e1052aa4f2c``:
           * requalification.sqlite: no open journal / WAL, integrity_check, header
             change counter consistent, file unchanged during the export
           * the summary SHA-256 mismatch: rebuild the pre-'report' state on a copy and
             compare with the hash recorded in requalification_summary.json
           * closed snapshot through the SQLite backup API, row-by-row equal to the source
           * 331 re-qualifications, 10 / 13 / 13 violations, from the snapshot and the .fxcb
           * the empirical 1.05 factor takes no part in a V2 decision
           then a new export directory (never overwrites): bundle/ with snapshot, .fxcb,
           corrected summary (+ the original), report, proof sources, unit tests, test
           logs, audit.json and manifest.json; a .tar.gz of bundle/ and its SHA-256; the
           archive is extracted again and every file re-hashed against the manifest.

The run directory and every earlier result stay untouched (opened read-only).
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
FP = 'c69fab729cff2435e904'
RUN_ID = 'mtq-955a72e14e1052aa4f2c'
TASK_DIR = ROOT / 'headless_results' / 'task_02_07_06a_1'
RUN_DIR = TASK_DIR / FP / RUN_ID
EXPORT_ROOT = TASK_DIR / 'final_export'
TEST_DIR = TASK_DIR / 'final_tests'
SUITES = ('pipeline', 'machine', 'learning', 'render', 'gui')
EXPECTED = {'unresolved': {'JOINT_LINEAR': 165, 'POSE_LINEAR': 166},
            'JOINT_LINEAR': {'CLEARANCE_VIOLATION': 10, 'ACTUATOR_LIMIT': 0, 'UNRESOLVED': 0},
            'POSE_LINEAR': {'CLEARANCE_VIOLATION': 13, 'ACTUATOR_LIMIT': 13, 'UNRESOLVED': 0}}
PROOF_SOURCES = [
    'versions/v2.0.11/source/core/machine/motion_bound.py',
    'versions/v2.0.11/source/core/machine/motion_transition.py',
    'versions/v2.0.11/source/core/machine/radial_geometry.py',
    'versions/v2.0.11/source/core/machine/kinematics.py',
    'versions/v2.0.11/source/core/logcode/codebook.py',
    'versions/v2.0.11/source/core/logcode/blockstore.py',
    'scripts/task_02_07_06a_1_requalify.py',
    'scripts/task_02_07_06a_1_export.py',
]
UNIT_TESTS = [
    'versions/v2.0.11/source/core/machine/test_motion_bound.py',
    'versions/v2.0.11/source/core/machine/test_motion_transition.py',
    'tests/test_requalify_study.py',
    'tests/test_requalify_export.py',
    'tests/test_logcode.py',
]
EARLIER_LOGS = ['tests_baseline.log', 'tests_final.log', 'tests_final_pipeline.log',
                'run_all.log', 'run_store.log', 'baseline_sha256.txt']


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def now_utc():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def source_tree_digest():
    """SHA-256 over (path, sha256) of every .py file of the active source, scripts, tests."""
    files = sorted([*SOURCE.joinpath('core').rglob('*.py'), *ROOT.joinpath('scripts').glob('*.py'),
                    *ROOT.joinpath('tests').glob('*.py')])
    h = hashlib.sha256()
    for p in files:
        h.update(f'{p.relative_to(ROOT)}\0{sha256(p)}\n'.encode())
    return h.hexdigest(), len(files)


# ---------------------------------------------------------------------------
# SQLite audit helpers
# ---------------------------------------------------------------------------

def db_state(path):
    """Closed-file checks of an SQLite database (read-only)."""
    path = Path(path)
    side = [str(p.name) for p in path.parent.glob(path.name + '-*')]
    head = path.read_bytes()[:100]
    counter, valid_for = struct.unpack('>I', head[24:28])[0], struct.unpack('>I', head[92:96])[0]
    mode = integrity = None
    error = ''
    if not side:                       # a leftover journal / WAL: not a closed file
        con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        try:
            mode = con.execute('PRAGMA journal_mode').fetchone()[0]
            integrity = con.execute('PRAGMA integrity_check').fetchone()[0]
        except sqlite3.Error as exc:
            error = str(exc)
        finally:
            con.close()
    return {'error': error,'side_files': side, 'journal_mode': mode, 'integrity_check': integrity,
            'change_counter': counter, 'version_valid_for': valid_for,
            'header_consistent': counter == valid_for,
            'closed': not side and integrity == 'ok' and counter == valid_for}


def rebuild_without_row(path, table, key_col, key, counter, work):
    """Copy ``path``, delete one row, restore the header change counter to ``counter`` and
    zero the unallocated area of the touched b-tree pages (SQLite leaves a few stale bytes
    there; a never-written area is zero). Returns the SHA-256 of the rebuilt bytes."""
    tmp = Path(work) / 'rebuild.sqlite'
    shutil.copyfile(path, tmp)
    before = tmp.read_bytes()
    con = sqlite3.connect(tmp)
    con.execute(f'DELETE FROM {table} WHERE {key_col}=?', (key,))
    con.commit()
    ps = con.execute('PRAGMA page_size').fetchone()[0]
    con.close()
    data = bytearray(tmp.read_bytes())
    for off in (24, 92):
        data[off:off + 4] = struct.pack('>I', counter)
    touched = [i for i in range(len(data) // ps)
               if i > 0 and data[i * ps:(i + 1) * ps] != before[i * ps:(i + 1) * ps]]
    for i in touched:
        base = i * ps
        kind = data[base]
        hdr = 8 if kind in (10, 13) else 12
        ncell = struct.unpack('>H', data[base + 3:base + 5])[0]
        start = struct.unpack('>H', data[base + 5:base + 7])[0] or 65536
        lo, hi = base + hdr + 2 * ncell, base + start
        data[lo:hi] = bytes(hi - lo)
    tmp.unlink()
    return hashlib.sha256(bytes(data)).hexdigest(), [i + 1 for i in touched]


def snapshot(src, dst):
    """Consistent copy through the SQLite online backup API (read-only source)."""
    s = sqlite3.connect(f'file:{src}?mode=ro', uri=True)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
        d.execute('PRAGMA journal_mode=DELETE')
        d.commit()
    finally:
        d.close()
        s.close()


def table_digests(path):
    """{name: (rows, sha256 of every row in stored order)} for every table, plus the schema."""
    con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    out = {}
    try:
        schema = con.execute("SELECT type, name, tbl_name, sql FROM sqlite_master "
                             "ORDER BY type, name").fetchall()
        out['__schema__'] = (len(schema), hashlib.sha256(repr(schema).encode()).hexdigest())
        for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                   "ORDER BY name").fetchall():
            h, n = hashlib.sha256(), 0
            for row in con.execute(f'SELECT * FROM "{name}"'):
                h.update(repr(row).encode())
                n += 1
            out[name] = (n, h.hexdigest())
    finally:
        con.close()
    return out


def write_manifest(bundle, extra=None):
    files = {}
    for p in sorted(bundle.rglob('*')):
        if p.is_file() and p.name != 'manifest.json':
            files[str(p.relative_to(bundle))] = {'bytes': p.stat().st_size, 'sha256': sha256(p)}
    manifest = {'created_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                'run_id': RUN_ID, 'files': files, **(extra or {})}
    (bundle / 'manifest.json').write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
    return manifest


def verify_manifest(bundle):
    """Every file listed exists with its SHA-256, and no unlisted file is present."""
    manifest = json.loads((Path(bundle) / 'manifest.json').read_text())
    problems = []
    listed = set(manifest['files'])
    for rel, info in manifest['files'].items():
        p = Path(bundle) / rel
        if not p.is_file():
            problems.append(f'hiányzik: {rel}')
        elif sha256(p) != info['sha256'] or p.stat().st_size != info['bytes']:
            problems.append(f'eltér: {rel}')
    for p in Path(bundle).rglob('*'):
        if p.is_file() and p.name != 'manifest.json' and \
                str(p.relative_to(bundle)) not in listed:
            problems.append(f'nem listázott: {p.relative_to(bundle)}')
    return problems


# ---------------------------------------------------------------------------
# Result checks
# ---------------------------------------------------------------------------

def result_checks(snap, fxcb):
    sys.path.insert(0, str(SOURCE))
    from core.logcode import blockstore as bsf
    from core.machine import motion_transition as mt
    import numpy as np
    out = {}
    con = sqlite3.connect(f'file:{snap}?mode=ro', uri=True)
    try:
        runs = dict(con.execute('SELECT run_key, rule FROM runs'))
        rows = con.execute('SELECT rule, status, geo_status, flags FROM unresolved_review').fetchall()
        per_rule = {r: sum(1 for x in rows if x[0] == r) for r in mt.RULES}
        all_four = 1024 | 2048 | 4096 | 8192
        out['unresolved_review'] = {
            'records': len(rows), 'per_rule': per_rule,
            'all_ndv': all(x[1] == mt.NO_DETECTED_VIOLATION and x[2] == mt.NO_DETECTED_VIOLATION
                           for x in rows),
            'all_four_certificates': all((x[3] & all_four) == all_four and not (x[3] & 16384)
                                         for x in rows)}
        keys331 = {tuple(r) for r in con.execute(
            'SELECT run_key, (CASE axis WHEN "azimuth" THEN 0 WHEN "tilt" THEN 1 ELSE 2 END), '
            'ia, it, iz FROM unresolved_review')}
    finally:
        con.close()
    with bsf.BlockReader(fxcb) as r:
        out['fxcb_status'] = {'committed': bool(r.status['committed']),
                              'damaged_blocks': r.status['damaged_blocks']}
        raw = r.read_columns('grid_transitions_v2', ['run_key', 'axis', 'ia', 'it', 'iz', 'status',
                                                     'old_status', 'flags'])
        c = {k: np.asarray(v[0], dtype=np.int64) for k, v in raw.items()}
        rule = np.array([runs[int(k)] for k in c['run_key']])
        counts = {}
        for rl in mt.RULES:
            m = rule == rl
            counts[rl] = {s: int((c['status'][m] == mt.STATUS_CODE[s]).sum()) for s in mt.STATUSES}
            counts[rl]['edges'] = int(m.sum())
        out['fxcb_counts'] = counts
        # the 331: old UNRESOLVED → V2 NO_DETECTED_VIOLATION, the same keys as the review
        was = c['old_status'] == mt.STATUS_CODE[mt.UNRESOLVED]
        k = {tuple(int(x) for x in t) for t in
             zip(c['run_key'][was], c['axis'][was], c['ia'][was], c['it'][was], c['iz'][was])}
        out['requalified_331'] = {
            'old_unresolved': int(was.sum()), 'same_keys_as_review': k == keys331,
            'now_ndv': int((c['status'][was] == 0).sum())}
        # violations keep their keys
        for s in (mt.CLEARANCE_VIOLATION, mt.ACTUATOR_LIMIT):
            code = mt.STATUS_CODE[s]
            old_k = set(map(tuple, np.stack([c[x][c['old_status'] == code] for x in
                                             ('run_key', 'axis', 'ia', 'it', 'iz')], 1).tolist()))
            new_k = set(map(tuple, np.stack([c[x][c['status'] == code] for x in
                                             ('run_key', 'axis', 'ia', 'it', 'iz')], 1).tolist()))
            out[f'same_edges_{s}'] = old_k == new_k
    ok = (out['unresolved_review']['records'] == 331 and
          out['unresolved_review']['per_rule'] == EXPECTED['unresolved'] and
          out['unresolved_review']['all_ndv'] and out['unresolved_review']['all_four_certificates']
          and out['requalified_331'] == {'old_unresolved': 331, 'same_keys_as_review': True,
                                         'now_ndv': 331}
          and out['same_edges_CLEARANCE_VIOLATION'] and out['same_edges_ACTUATOR_LIMIT']
          and out['fxcb_status']['committed'] and not out['fxcb_status']['damaged_blocks']
          and all(out['fxcb_counts'][rl][s] == n for rl in ('JOINT_LINEAR', 'POSE_LINEAR')
                  for s, n in EXPECTED[rl].items()))
    out['passed'] = bool(ok)
    return out


def empirical_factor_check():
    """The V1 factor (TransitionSettings.arc_safety = 1.05) must not enter a V2 decision."""
    sys.path.insert(0, str(SOURCE))
    from core.machine import motion_bound as mb
    from core.machine import motion_transition as mt
    banned = ('arc_safety', 'interval_lower_bound', 'bound_factor')
    decision = {'motion_bound.CertifiedMotionChecker': inspect.getsource(mb.CertifiedMotionChecker),
                'motion_bound.group_lower_bound': inspect.getsource(mb.group_lower_bound),
                'motion_bound.travel_bound': inspect.getsource(mb.travel_bound),
                'motion_bound.speed_profile': inspect.getsource(mb.speed_profile),
                'motion_bound.SeparationContext': inspect.getsource(mb.SeparationContext)}
    req = (ROOT / 'scripts' / 'task_02_07_06a_1_requalify.py').read_text()
    for name in ('def endpoint_v2', 'def _full_run', 'def certify_edge', 'def edge_kinematics'):
        start = req.index(name)
        end = req.find('\n    def ', start + 10)
        end2 = req.find('\ndef ', start + 10)
        stop = min(x for x in (end, end2, len(req)) if x > 0)
        decision[f'requalify.{name[4:]}'] = req[start:stop]
    hits = {k: [b for b in banned if b in src] for k, src in decision.items()}
    overrides = 'check' in mb.CertifiedMotionChecker.__dict__
    return {'banned_names': banned, 'hits': hits, 'check_overridden': overrides,
            'historical_setting': {'TransitionSettings.arc_safety': mt.TransitionSettings().arc_safety,
                                   'role': 'kept in TransitionSettings / run fingerprint only '
                                           '(V1 history); not read by the V2 decision code'},
            'passed': overrides and not any(hits.values())}


# ---------------------------------------------------------------------------
# ChatGPT / LLM package: decoded, self-describing extracts of the closed snapshot
# ---------------------------------------------------------------------------

README_LLM = """# TASK-02.7.6A.1 – results for an assistant (ChatGPT etc.)

This folder is a SELF-CONTAINED, DECODED extract of a finished verification run.
Every number below is also in `results_summary.json`; every CSV uses names, not codes.
Language note: the full engineering report (`TASK-02_07_06A_1_REPORT.md`) is in Hungarian.

## 1. What was checked
- Machine model: FiveAxis Slicer v2.0.11, profile `config-v1.2`, machine id `c69fab729cff2435e904`.
  A tilting build plate (tri-point bed: three vertical Z actuators Z1..Z3, travel 7..300 mm,
  max plate tilt 30 deg). The print head (and the gantry beam above it) is FIXED at one of
  six XY positions: C(210,210), SW(30,30), SE(390,30), NW(30,390), NE(390,390), N(210,390).
- Grid of plate states: azimuth 0..355 deg step 5 (index ia), tilt 0..30 deg step 0.5 (it),
  plate Z -23..137 mm step 2 (iz). pose = (azimuth = 5*ia, tilt = 0.5*it, z = -23 + 2*iz).
- An EDGE is a continuous plate move between two neighbouring FREE grid states along one axis
  (azimuth, tilt or z). 3,510,930 edges per interpolation rule (all six head positions).
- Two interpolation rules:
  * JOINT_LINEAR = the move the machine executes: Z1..Z3 change linearly together.
  * POSE_LINEAR  = comparison rule: azimuth/tilt/z change linearly, inverse kinematics each step
    (what a slicer gets if it splits a move into small pose steps).
- Requirement: every plate-to-part distance >= 5 mm (head, gantry beam, frame), with the
  registry tolerance 1e-6 mm; actuators inside 7..300 mm; mechanics valid.

## 2. Status vocabulary (per edge)
- NO_DETECTED_VIOLATION (NDV): all four certificates hold on the MODELLED machine:
  GEOMETRY_OK (clearance proven along the whole move), ACTUATOR_OK, MECHANICS_OK,
  INTERPOLATION_CHECKED. It is NOT a physical safety certificate ("SAFE" does not exist).
- CLEARANCE_VIOLATION: some sampled state is closer than 5 mm - 1e-6 mm (proven by the sample).
- INTERSECTION: contact (none found).
- ACTUATOR_LIMIT: some state of the move is outside actuator travel / mechanics (proven).
- UNRESOLVED: no violation found but not proven either (none left after this task).
- geo_status = the geometric result alone; status = geometry combined with kinematics.
- geo_method: ENDPOINT_SPEED_V2 (proven from the two end states with the certified corner
  travel), ADAPTIVE_SPEED_V2 (adaptive sampling + same bound), ADAPTIVE_SEPARATION_V2
  (separating-plane certificate closed at least one interval), SAMPLE_VIOLATION.
- Flag bits: see `codebook.json`, namespace `t0276a.flag` (e.g. 64 TIE = a state exactly at
  5.000 mm within 1e-6; 32768 SEPARATION_CERTIFICATE; 65536 GEOM_V1_ONLY).

## 3. What changed in this task (TASK-02.7.6A.1)
- The earlier geometric bound used an EMPIRICAL factor 1.05 (corner path <= 1.05 x chord).
  It was replaced by GEOM_BOUND_V2, a PROVEN bound: an interval-arithmetic (outward rounded)
  upper bound of the plate-corner speed integrated over the move, plus a separating-plane
  certificate. The 1.05 factor no longer takes part in any decision (machine-checked).
- The 331 edges that were UNRESOLVED (165 JOINT, 166 POSE) were re-evaluated: all 331 are now
  NDV with all four certificates. 330 of them start in a state at exactly 5.000 mm (tie) and
  are proven >= 5 - 1e-9 mm along the move (compliant under the 1e-6 tolerance rule, NOT
  proven >= 5.000 strictly). One (N, azimuth 270->275, tilt 11.5, z 35, POSE) is proven
  with +1.1e-6 mm margin.
- All previous violations are kept on exactly the same edges (see violations.csv).
- No edge went from NDV to a violation or to UNRESOLVED.

## 4. Key results
{results_table}

## 5. Files in this folder
| file | content |
|---|---|
| results_summary.json | all counts, audit results, test exit codes, file hashes |
| status_by_position.csv | rule x head position x status, before (V1) and after (V2) |
| violations.csv | every non-NDV edge after V2 (36 rows), with poses and minimum slack |
| requalified_331.csv | the 331 formerly UNRESOLVED edges: before/after, proven lower bound |
| actuator_pockets.csv | the 13 POSE_LINEAR actuator-limit edges with interval enclosures |
| regression_cases.csv | 95 known cases x 2 rules (ties, G3, slivers) reproduced |
| control_sample.csv | 1,044 stratified control edges, old vs new, consistency |
| edge_shapes.csv | 26,208 edge shapes: certified travel vs chord, actuator and telescope bounds |
| codebook.json | central code dictionary v2 (namespaces, values, flag bits) |
| manifest.json | SHA-256 of every file in this folder |

Columns: `slack_mm` = distance - 5 mm (negative = violation); `proven_lb_mm` = proven lower
bound of the slack over the whole move; `u` = position along the move in [0,1];
`motors` = Z1,Z2,Z3 in mm (down-positive).

## 6. Limits of validity (important for interpretation)
- Results hold for the modelled machine only: qualification stays NOT_QUALIFIED.
  Frame posts have no geometry; Z carriages / telescopes are excluded from collision checks.
- Two documented (not proven) numerical assumptions: libm sin/cos/tan error <= 1e-15, and a
  1e-9 mm margin subtracted from every sampled distance for floating-point error.
- POSE_LINEAR actuator pockets are real if a slicer splits moves into pose-linear steps;
  JOINT_LINEAR (what the controller runs) has none.
- Full per-edge data (7,021,860 rows) are in the main export (`data/transitions_v2.fxcb`,
  LOG-CODE-01 format, readable with core/logcode/blockstore.py) and `data/requalification.sqlite`.
"""


def _pose(lat, ia, it, iz):
    return (round((lat['a0'] + ia * lat['da']) % 360.0, 6), round(lat['t0'] + it * lat['dt'], 6),
            round(lat['z0'] + iz * lat['dz'], 6))


def _end(lat, axis, ia, it, iz):
    if axis == 'azimuth':
        return _pose(lat, (ia + 1) % lat['na'], it, iz)
    if axis == 'tilt':
        return _pose(lat, ia, it + 1, iz)
    return _pose(lat, ia, it, iz + 1)


def write_csv(path, header, rows):
    import csv
    with open(path, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def llm_package(snap, fxcb, dest, audit, tests):
    """Decoded CSV / JSON extracts + README for a language-model assistant."""
    sys.path.insert(0, str(SOURCE))
    from core.logcode import blockstore as bsf
    from core.logcode import codebook as cbk
    from core.machine import motion_transition as mt
    import numpy as np
    dest.mkdir(parents=True)
    book = cbk.DEFAULT
    flags = lambda v: book.name('t0276a.flag', int(v)) if v is not None else ''   # noqa: E731
    AX = ('azimuth', 'tilt', 'z')
    con = sqlite3.connect(f'file:{snap}?mode=ro', uri=True)
    raw = con.execute("SELECT value FROM meta WHERE key='lattice'").fetchone()[0]
    lat = json.loads(raw)
    lat = json.loads(lat) if isinstance(lat, str) else lat
    runs = {rk: (rule, pos, hx, hy) for rk, rule, pos, hx, hy in con.execute(
        'SELECT run_key, rule, position, head_x, head_y FROM runs')}
    # status by position (from the FXCB)
    with bsf.BlockReader(fxcb) as r:
        raw = r.read_columns('grid_transitions_v2', ['run_key', 'axis', 'ia', 'it', 'iz', 'status',
                                                     'geo_status', 'old_status', 'flags',
                                                     'geo_method', 'bound_lb'])
    c = {k: np.asarray(v[0]) for k, v in raw.items()}
    rows = []
    for rk, (rule, pos, hx, hy) in sorted(runs.items()):
        m = c['run_key'] == rk
        for s in mt.STATUSES:
            code = mt.STATUS_CODE[s]
            rows.append((rule, pos, hx, hy, s, int((c['old_status'][m] == code).sum()),
                         int((c['status'][m] == code).sum())))
    write_csv(dest / 'status_by_position.csv',
              ('rule', 'position', 'head_x', 'head_y', 'status', 'edges_before_V1',
               'edges_after_V2'), rows)
    # violations (every non-NDV V2 edge)
    detail = {(rk, ax, ia, it, iz): (ms, wu, pair, wm) for rk, ax, ia, it, iz, ms, wu, pair, wm in
              con.execute('SELECT run_key, axis, ia, it, iz, min_slack, worst_u, min_pair, '
                          'worst_motors FROM edge_results')}
    bad = np.nonzero(c['status'] != 0)[0]
    vrows = []
    pairs = dict(enumerate(mt.PAIRS))
    for i in bad:
        rk, ax, ia, it, iz = (int(c[k][i]) for k in ('run_key', 'axis', 'ia', 'it', 'iz'))
        rule, pos, hx, hy = runs[rk]
        ms, wu, pair, wm = detail.get((rk, ax, ia, it, iz), (None, None, None, None))
        vrows.append((rule, pos, hx, hy, AX[ax], ia, it, iz, *_pose(lat, ia, it, iz),
                      *_end(lat, AX[ax], ia, it, iz), mt.STATUSES[int(c['status'][i])],
                      mt.STATUSES[int(c['geo_status'][i])],
                      mt.STATUSES[int(c['old_status'][i])], ms, wu,
                      pairs.get(pair) if pair is not None else '',
                      book.name('t02761.geo_method', int(c['geo_method'][i])),
                      flags(c['flags'][i])))
    vrows.sort(key=lambda r: (r[0], r[14], r[17] if r[17] is not None else 0, r[1]))
    write_csv(dest / 'violations.csv',
              ('rule', 'position', 'head_x', 'head_y', 'axis', 'ia', 'it', 'iz', 'start_azimuth',
               'start_tilt', 'start_z', 'end_azimuth', 'end_tilt', 'end_z', 'status_V2',
               'geo_status_V2', 'status_before', 'min_slack_mm', 'worst_u', 'tightest_pair',
               'geo_method', 'flags'), vrows)
    # the 331
    q = con.execute('SELECT rule, position, head_xy, axis, ia, it, iz, start_pose, end_pose, '
                    'old_status, old_flags, old_samples, old_min_slack, status, geo_status, '
                    'flags, samples, min_slack, proven_lb, numeric_margin, worst_u, worst_motors, '
                    'method, reason, explanation FROM unresolved_review ORDER BY rule, position, '
                    'axis, ia, it, iz').fetchall()
    write_csv(dest / 'requalified_331.csv',
              ('rule', 'position', 'head_xy', 'axis', 'ia', 'it', 'iz', 'start_pose',
               'end_pose', 'status_before', 'flags_before', 'samples_before',
               'min_slack_before_mm', 'status_after', 'geo_status_after', 'flags_after',
               'samples_after', 'min_slack_after_mm', 'proven_lb_mm', 'numeric_margin_mm',
               'worst_u', 'worst_motors', 'method', 'open_reason', 'explanation_hu'),
              [(*r[:10], flags(r[10]), *r[11:15], flags(r[15]), *r[16:]) for r in q])
    q = con.execute('SELECT * FROM pocket_regression ORDER BY ia, it, iz, position').fetchall()
    cols = [d[1] for d in con.execute('PRAGMA table_info(pocket_regression)')]
    write_csv(dest / 'actuator_pockets.csv', cols, q)
    q = con.execute('SELECT * FROM case_results ORDER BY kind, case_id, rule').fetchall()
    cols = [d[1] for d in con.execute('PRAGMA table_info(case_results)')]
    write_csv(dest / 'regression_cases.csv', cols, q)
    strata = {v: k for k, v in book.ns['t02761.stratum']['codes'].items()}
    q = con.execute('SELECT * FROM control ORDER BY stratum, rule, position').fetchall()
    cols = [d[1] for d in con.execute('PRAGMA table_info(control)')]
    write_csv(dest / 'control_sample.csv', cols,
              [(book.name('t02761.stratum', r[0]), r[1], r[2], AX[r[3]], *r[4:7],
                mt.STATUSES[r[7]], book.name('t0276a.origin', r[8]), *r[9:]) for r in q])
    q = con.execute('SELECT rule, axis, ia, it, travel_mm, chord_mm, travel_over_chord, '
                    'polyline_factor, v_max, m_lo1, m_lo2, m_lo3, m_hi1, m_hi2, m_hi3, '
                    'radius_lo FROM shapes ORDER BY rule, axis, ia, it').fetchall()
    write_csv(dest / 'edge_shapes.csv',
              ('rule', 'axis', 'ia', 'it', 'start_azimuth', 'start_tilt',
               'certified_travel_mm', 'chord_mm', 'travel_over_chord',
               'measured_polyline_factor', 'max_corner_speed_bound', 'F_min_Z1', 'F_min_Z2',
               'F_min_Z3', 'F_max_Z1', 'F_max_Z2', 'F_max_Z3', 'telescope_radius_lower_bound_mm'),
              [(r[0], r[1], r[2], r[3], *_pose(lat, r[2], r[3], 0)[:2], *r[4:]) for r in q])
    con.close()
    (dest / 'codebook.json').write_text(json.dumps(book.to_json(), indent=1, ensure_ascii=False))
    res = audit['results']['fxcb_counts']
    summary = {
        'task': 'TASK-02.7.6A.1', 'run_id': RUN_ID, 'qualification': 'NOT_QUALIFIED',
        'machine': {'profile': 'config-v1.2', 'machine_id': FP,
                    'head_positions': {pos: [hx, hy] for _, (rule, pos, hx, hy) in runs.items()},
                    'lattice': lat},
        'bound': {'version': 'GEOM_BOUND_V2', 'replaces': 'GEOM_BOUND_V1 (empirical factor 1.05)',
                  'empirical_factor_used_in_V2_decisions': not audit['empirical_factor']['passed'],
                  'assumptions': ['libm sin/cos/tan error <= 1e-15',
                                  'eval margin 1e-9 mm per sampled distance']},
        'results_after_V2': res,
        'requalified_331': audit['results']['requalified_331'],
        'violations_same_edges': {'CLEARANCE_VIOLATION': audit['results'][
            'same_edges_CLEARANCE_VIOLATION'], 'ACTUATOR_LIMIT': audit['results'][
            'same_edges_ACTUATOR_LIMIT']},
        'sha_mismatch_audit': {k: audit['sha_mismatch'][k] for k in
                               ('actual_sha256', 'summary_sha256', 'rebuilt_equals_summary',
                                'cause')},
        'tests': {k: {'exit_code': v['exit_code'], 'ran': v['ran']}
                  for k, v in tests['suites'].items()},
        'audit_passed': audit['passed']}
    (dest / 'results_summary.json').write_text(json.dumps(summary, indent=1, ensure_ascii=False,
                                                          default=str))
    table = ['| rule | NDV | CLEARANCE_VIOLATION | ACTUATOR_LIMIT | UNRESOLVED | edges |',
             '|---|---|---|---|---|---|']
    for rl in ('JOINT_LINEAR', 'POSE_LINEAR'):
        x = res[rl]
        table.append(f"| {rl} | {x['NO_DETECTED_VIOLATION']:,} | {x['CLEARANCE_VIOLATION']} | "
                     f"{x['ACTUATOR_LIMIT']} | {x['UNRESOLVED']} | {x['edges']:,} |")
    table.append('')
    table.append('Before (V1): JOINT 3,510,755 NDV / 10 CLEARANCE / 0 ACTUATOR / 165 UNRESOLVED; '
                 'POSE 3,510,738 NDV / 13 CLEARANCE / 13 ACTUATOR / 166 UNRESOLVED.')
    ran = ', '.join(f"{k}: {v['ran']}, exit {v['exit_code']}" for k, v in tests['suites'].items())
    ok = all(v['exit_code'] == 0 for v in tests['suites'].values())
    table.append(f'Final regression (all exit codes 0 = {ok}): {ran}.')
    (dest / 'README_CHATGPT.md').write_text(README_LLM.replace('{results_table}',
                                                               '\n'.join(table)))
    write_manifest(dest, {'purpose': 'decoded extract for a language-model assistant'})
    zpath = dest.parent / 'TASK-02_07_06A_1_chatgpt.zip'
    import zipfile
    with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED) as z:
        for p in sorted(dest.iterdir()):
            z.write(p, arcname=f'TASK-02_07_06A_1_chatgpt/{p.name}')
    return zpath


# ---------------------------------------------------------------------------

def cmd_tests(args):
    if TEST_DIR.exists() and any(TEST_DIR.iterdir()):
        raise SystemExit(f'{TEST_DIR} már létezik – nem írom felül')
    TEST_DIR.mkdir(parents=True, exist_ok=True)
    before = source_tree_digest()
    res = {'started_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
           'python': sys.executable, 'source_tree_before': before, 'suites': {}}
    for suite in SUITES:
        log = TEST_DIR / f'tests_{suite}.log'
        t0 = time.time()
        with open(log, 'w') as f:
            rc = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'run_tests.py'), '--suite',
                                 suite], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT).returncode
        text = log.read_text(errors='replace')
        ran = [line for line in text.splitlines() if line.startswith('Ran ')]
        res['suites'][suite] = {'exit_code': rc, 'ran': ran[-1] if ran else None,
                                'ok_line': 'OK' in text.splitlines(), 'seconds': time.time() - t0,
                                'log': log.name, 'log_sha256': sha256(log)}
        print(suite, rc, ran[-1] if ran else '', flush=True)
    res['source_tree_after'] = source_tree_digest()
    res['source_unchanged_during_tests'] = (list(res['source_tree_before']) ==
                                            list(res['source_tree_after']))
    res['all_exit_zero'] = all(v['exit_code'] == 0 for v in res['suites'].values())
    (TEST_DIR / 'test_exit_codes.json').write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v['exit_code'] for k, v in res['suites'].items()}), flush=True)
    return 0 if res['all_exit_zero'] and res['source_unchanged_during_tests'] else 1


def cmd_export(args):
    db, fx, summ_path = RUN_DIR / 'requalification.sqlite', RUN_DIR / 'transitions_v2.fxcb', \
        RUN_DIR / 'requalification_summary.json'
    tests = json.loads((TEST_DIR / 'test_exit_codes.json').read_text())
    if not (tests['all_exit_zero'] and tests['source_unchanged_during_tests']):
        raise SystemExit('A végső tesztfutás nem sikeres – nincs export.')
    if list(tests['source_tree_after']) != list(source_tree_digest()):
        raise SystemExit('A forrás a tesztfutás óta változott – futtasd újra a teszteket.')
    out = EXPORT_ROOT / f'{RUN_ID}_{now_utc()}'
    if out.exists():
        raise SystemExit(f'{out} már létezik')
    bundle = out / 'bundle'
    for sub in ('data', 'source', 'tests', 'logs'):
        (bundle / sub).mkdir(parents=True)
    audit = {'run_id': RUN_ID, 'qualification': 'NOT_QUALIFIED'}
    orig = {p.name: sha256(p) for p in (db, fx, summ_path)}
    # 1. state of the database and the mismatch
    st = db_state(db)
    summary = json.loads(summ_path.read_text())
    recorded = summary['files']['requalification.sqlite']['sha256']
    with tempfile.TemporaryDirectory() as work:
        rebuilt, pages = rebuild_without_row(db, 'progress', 'step', 'report',
                                             st['change_counter'] - 1, work)
    con = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
    report_row = con.execute("SELECT value FROM progress WHERE step='report'").fetchone()
    con.close()
    audit['sqlite_state'] = st
    audit['sha_mismatch'] = {
        'actual_sha256': orig['requalification.sqlite'], 'summary_sha256': recorded,
        'summary_lists_report_phase': 'report' in summary['phases'],
        'db_has_report_progress_row': report_row is not None,
        'rebuilt_pre_report_sha256': rebuilt, 'rebuilt_equals_summary': rebuilt == recorded,
        'touched_pages': pages,
        'cause': ("phase_report hashed requalification.sqlite and wrote the summary, THEN "
                  "committed its own progress row 'report' (self.mark). That commit changed "
                  "the file (change counter +1, one progress leaf page, its index page). The "
                  "rebuild removes exactly that row on a copy and reproduces the recorded hash "
                  "bit for bit, so no other write and no unfinished transaction is involved."),
        'fix': 'phase_report now commits and closes the DB before hashing '
               '(files_hashed_after_final_commit)'}
    # 2. closed snapshot
    snap = bundle / 'data' / 'requalification.sqlite'
    snapshot(db, snap)
    d_src, d_snap = table_digests(db), table_digests(snap)
    st_snap = db_state(snap)
    os.chmod(snap, 0o444)
    audit['snapshot'] = {'method': 'sqlite3 online backup API from a read-only connection',
                         'tables_equal': d_src == d_snap, 'tables': {k: v[0] for k, v in
                                                                      d_snap.items()},
                         'state': st_snap, 'sha256': sha256(snap),
                         'source_unchanged_during_export': sha256(db) == orig[
                             'requalification.sqlite']}
    # 3. FXCB copy
    fx_dst = bundle / 'data' / 'transitions_v2.fxcb'
    shutil.copyfile(fx, fx_dst)
    os.chmod(fx_dst, 0o444)
    audit['fxcb'] = {'sha256': sha256(fx_dst), 'equals_run_file': sha256(fx_dst) == orig[
        'transitions_v2.fxcb'], 'summary_sha256': summary['files']['transitions_v2.fxcb']['sha256']}
    # 4. result and proof checks
    audit['results'] = result_checks(snap, fx_dst)
    audit['empirical_factor'] = empirical_factor_check()
    # 5. corrected summary (+ the original, unchanged)
    shutil.copyfile(summ_path, bundle / 'data' / 'requalification_summary.original.json')
    fixed = json.loads(json.dumps(summary))
    con = sqlite3.connect(f'file:{snap}?mode=ro', uri=True)
    fixed['phases']['report'] = json.loads(con.execute(
        "SELECT value FROM progress WHERE step='report'").fetchone()[0])
    con.close()
    fixed['files'] = {'requalification.sqlite': {'bytes': snap.stat().st_size,
                                                 'sha256': sha256(snap),
                                                 'note': 'closed snapshot (backup API) of the '
                                                         'run database; original run file '
                                                         f'sha256 {orig["requalification.sqlite"]}'},
                      'transitions_v2.fxcb': {'bytes': fx_dst.stat().st_size,
                                              'sha256': sha256(fx_dst)}}
    fixed['export_audit'] = {'summary_corrected_utc': datetime.now(timezone.utc).isoformat(
        timespec='seconds'), 'original_summary_sha256': orig['requalification_summary.json'],
        'reason': audit['sha_mismatch']['cause']}
    (bundle / 'data' / 'requalification_summary.json').write_text(
        json.dumps(fixed, indent=1, ensure_ascii=False, default=str))
    # 6. report, sources, unit tests, logs
    shutil.copyfile(ROOT / 'TASK-02_07_06A_1_REPORT.md', bundle / 'TASK-02_07_06A_1_REPORT.md')
    for rel in PROOF_SOURCES:
        shutil.copyfile(ROOT / rel, bundle / 'source' / Path(rel).name)
    for rel in UNIT_TESTS:
        shutil.copyfile(ROOT / rel, bundle / 'tests' / Path(rel).name)
    for name in EARLIER_LOGS:
        if (TASK_DIR / name).is_file():
            shutil.copyfile(TASK_DIR / name, bundle / 'logs' / name)
    (bundle / 'logs' / 'final_tests').mkdir()
    for p in TEST_DIR.iterdir():
        shutil.copyfile(p, bundle / 'logs' / 'final_tests' / p.name)
    audit['tests'] = {k: tests[k] for k in ('suites', 'all_exit_zero',
                                            'source_unchanged_during_tests', 'source_tree_after')}
    audit['earlier_results_untouched'] = {
        'run_dir': {p.name: sha256(p) == orig[p.name] for p in (db, fx, summ_path)}}
    audit['passed'] = bool(
        st['closed'] and audit['sha_mismatch']['rebuilt_equals_summary'] and
        audit['snapshot']['tables_equal'] and st_snap['closed'] and
        audit['snapshot']['source_unchanged_during_export'] and audit['fxcb']['equals_run_file']
        and audit['results']['passed'] and audit['empirical_factor']['passed'] and
        tests['all_exit_zero'] and all(audit['earlier_results_untouched']['run_dir'].values()))
    (bundle / 'audit.json').write_text(json.dumps(audit, indent=1, ensure_ascii=False,
                                                  default=str))
    llm_zip = llm_package(snap, fx_dst, bundle / 'chatgpt', audit, tests)
    shutil.move(str(llm_zip), str(out / llm_zip.name))
    manifest = write_manifest(bundle, {'audit_passed': audit['passed']})
    # 7. archive, then extract it again and re-hash everything
    arc = out / f'TASK-02_07_06A_1_export_{RUN_ID}.tar.gz'
    with tarfile.open(arc, 'w:gz') as t:
        t.add(bundle, arcname='bundle')
    arc_sha = sha256(arc)
    (out / (arc.name + '.sha256')).write_text(f'{arc_sha}  {arc.name}\n')
    with tempfile.TemporaryDirectory() as work:
        with tarfile.open(arc) as t:
            t.extractall(work)
        problems = verify_manifest(Path(work) / 'bundle')
    zp = out / 'TASK-02_07_06A_1_chatgpt.zip'
    import zipfile
    with tempfile.TemporaryDirectory() as work:
        with zipfile.ZipFile(zp) as z:
            z.extractall(work)
        llm_problems = verify_manifest(Path(work) / 'TASK-02_07_06A_1_chatgpt')
    (out / (zp.name + '.sha256')).write_text(f'{sha256(zp)}  {zp.name}\n')
    verify = {'archive': arc.name, 'archive_sha256': arc_sha, 'files': len(manifest['files']),
              'chatgpt_zip': zp.name, 'chatgpt_zip_sha256': sha256(zp),
              'chatgpt_zip_bytes': zp.stat().st_size, 'chatgpt_manifest_problems': llm_problems,
              'bundle_manifest_problems': verify_manifest(bundle),
              'extracted_manifest_problems': problems, 'audit_passed': audit['passed']}
    verify['passed'] = (audit['passed'] and not problems and not verify['bundle_manifest_problems']
                        and not llm_problems)
    (out / 'EXPORT_VERIFICATION.json').write_text(json.dumps(verify, indent=1))
    print(json.dumps({'export': str(out.relative_to(ROOT)), **verify}, indent=1))
    print(json.dumps({k: audit[k] for k in ('sha_mismatch', 'results', 'empirical_factor')},
                     indent=1, default=str)[:6000])
    return 0 if verify['passed'] else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=('tests', 'export'))
    args = ap.parse_args()
    sys.exit(cmd_tests(args) if args.command == 'tests' else cmd_export(args))


if __name__ == '__main__':
    main()
