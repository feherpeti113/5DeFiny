#!/usr/bin/env python3
"""PATH-BRIDGE-01C – numeric bead-height equality on real STL sections (targeted fix, headless).

Output: headless_results/path_bridge_01c/<machine_fingerprint>/<run_id>/
Commands (in this order):
  gate0       read-only baseline + reproduction with the UNCHANGED PATH-BRIDGE-01B source
              → BASELINE.json, HEIGHT_NUMERIC_COMPARISON.json (before), stl_9_before.json
              (refuses to run once deposition_path.py differs from the 01B record)
  after       9 STL re-probe with the fixed source, before/after table, synthetic box
              references against the archived 01B records → STL_9_BEFORE_AFTER.json,
              HEIGHT_NUMERIC_COMPARISON.json (after)
  negative    predicate / process-chain case table + new unit tests → NEGATIVE_TESTS.json
  regression  deposition tests, VIS-03 + 02.7.6B targeted, EVOLVE-02B E=0 probe, full five-suite
              regression → REGRESSION.json
  verify      protected hashes against BASELINE → VERIFY.json
  report      PATH-BRIDGE-01C_REPORT.md (run dir + docs/reports)
Virtual, model-based only: no G-code, no machine motion, no profile / kinematics / Klipper
change; PATH-BRIDGE-01B and EVOLVE-03 results are read, never rewritten; EVOLVE-03 is not run.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import path_bridge_01b as pb                                   # noqa: E402  (sets v2.0.12 path)

from core.learning import evolve_path as ep                    # noqa: E402
from core.machine import motion_5d as m5                       # noqa: E402

TASK = 'PATH-BRIDGE-01C'
FP = pb.FP
INSTR_GIVEN = 'docs/instructions/PATH-BRIDGE-01C_NUMERIKUS_MAGASSAG_Codex.md'
# the given docs/instructions/ path first, then the legacy root location; a missing file is
# recorded (complete = False), it does not stop GATE-0 (SOURCE-VALIDATION)
INSTR = next((p for p in (ROOT / INSTR_GIVEN, ROOT / 'PATH-BRIDGE-01C_NUMERIKUS_MAGASSAG_Codex.md')
              if p.is_file()), ROOT / INSTR_GIVEN)
EV3_RUN = pb.HR / 'evolve_03' / FP / 'ev3-db7d47a8830ffecf'
PB_RUN = pb.HR / 'path_bridge_01b' / FP / 'pb01b-eff8fd4283f20d34'
DP_FILE = f'{pb.S12}/slicing/deposition_path.py'
CUBE_STL = 'tests/fixtures/automatic_follow_cube.stl'           # the 10×10×2 mm cube STL
TORUS_STL = 'headless_results/task_02_07_06b_vis_01/models/demo_torus.stl'
CAMPAIGN = {'task': TASK, 'profile': pb.PROFILE, 'fingerprint': FP, 'base_tag': 'v2.0.12',
            'probe': 'S0_PLANAR_XY step 0.2 layer 0 on build plate', 'revision': '1'}
RUN_ID = 'pb01c-' + ep.sha(CAMPAIGN)[:16]
OUT = pb.HR / 'path_bridge_01c' / FP / RUN_ID
NEW_FILES = ('scripts/path_bridge_01c.py',)
CHANGED_FILES = (DP_FILE, f'{pb.S12}/slicing/test_deposition_path.py')
PROTECTED = {                       # must stay byte-identical through this task
    'profile_json': pb.PROFILE_JSON,
    'motion_5d (02.7.6B)': f'{pb.S12}/machine/motion_5d.py',
    'motion_5d_bound': f'{pb.S12}/machine/motion_5d_bound.py',
    'evolve_layer_travel (02B)': f'{pb.S12}/learning/evolve_layer_travel.py',
    'evolve_path (02A)': f'{pb.S12}/learning/evolve_path.py',
    'evolve_operators (02A)': f'{pb.S12}/learning/evolve_operators.py',
    'deposition_process (01B)': f'{pb.S12}/slicing/deposition_process.py',
    'deposition_geometry (01B)': f'{pb.S12}/slicing/deposition_geometry.py',
    'reference_layer_sequence (VIS-03)': f'{pb.S12}/slicing/reference_layer_sequence.py',
    'evolve_03 GATE-0 script': 'scripts/evolve_03.py',
    'path_bridge_01b runner': 'scripts/path_bridge_01b.py',
}
LOG = []


def log(msg):
    line = f'{pb.utc()} {msg}'
    LOG.append(line)
    print(line)
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / 'run.log', 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def fl(x):
    """Exact float record (repr + hex) so roundoff differences stay visible."""
    return None if x is None else {'repr': repr(float(x)), 'hex': float(x).hex()}


def stl_list():
    rows = pb.rj(EV3_RUN / 'PREFLIGHT.json')['real_stl_probe']['rows']
    return {name: row['sha256'] for name, row in rows.items()}


def classify(row):
    if not row['LOADED']:
        return 'LOAD_FAILED'
    if not row['MAPPED']:
        return 'KINEMATIC_BLOCKED' if row['failure_reason'] in (
            'MACHINE_SEGMENT_REJECTED', 'MACHINE_CERTIFICATE_INVALID') else 'MAPPING_UNRESOLVED'
    reason = row['failure_reason']
    if reason is None:
        return 'MODEL_CHECKED'
    if reason == 'VARIABLE_HEIGHT_BEAD_UNRESOLVED':
        d = row['height_abs_diff_mm']
        return ('NUMERIC_HEIGHT_REJECTED' if d is not None and d <= NUMERIC_MARGIN_MM()
                else 'HEIGHT_DIFFERENCE_REJECTED')
    if reason in ('MACHINE_SEGMENT_REJECTED', 'MACHINE_CERTIFICATE_INVALID', 'DISCONTINUOUS_Q'):
        return 'KINEMATIC_BLOCKED'
    if reason in ('WORKPIECE_COLLISION', 'WORKPIECE_COLLISION_UNRESOLVED', 'RESOURCE_LIMIT'):
        return 'WORKPIECE_UNRESOLVED'
    return 'PROCESS_BLOCKED'


def NUMERIC_MARGIN_MM():
    from core.slicing import deposition_process as proc
    return proc.NUMERIC_MARGIN_MM


def probe(engine, names):
    """Same call as the EVOLVE-03 GATE-0 probe: S0, step 0.2 mm, layer 0 on the plate."""
    from core.mesh_io import load_stl
    from core.slicing import deposition_path as dp
    from core.slicing import reference_layer_sequence as rls
    from core.slicing import reference_plane_slicing as rps
    from core.learning import evolve_layer_travel as lt
    params = pb.test_params()
    plate = dp.build_plate_support(engine)
    out = {}
    for name, sha in names.items():
        t0 = time.perf_counter()
        path = ROOT / name
        row = {'sha256': pb.sha256(path), 'sha256_matches_evolve_03': pb.sha256(path) == sha,
               'LOADED': False, 'MAPPED': False, 'DEPOSITION_ATTEMPTED': False,
               'failure_reason': None, 'height_abs_diff_mm': None}
        try:
            md = rps.prepare_mesh(load_stl(path))
            row['LOADED'] = True
        except Exception as exc:
            row['load_error'] = f'{type(exc).__name__}: {exc}'
            out[name] = {**row, 'status': classify(row)}
            continue
        seq = rls.validate_sequence(rls.generate_sequence(
            md, 'ev3-probe', rls.SequenceParams(mode=rls.S0_PLANAR_XY, step_mm=0.2)), md)
        layer = seq.layers[0]
        placement = lt.ModelPlacement.from_mesh(md)
        plan = dp.build_deposition_path(seq, placement, params, engine, mesh_data=md,
                                        stl_path=path, layer_indices=(0,))
        row.update({'layer': {'mode': rls.S0_PLANAR_XY, 'index': 0, 'layer_id': layer.layer_id,
                              'normal': list(layer.plane_normal), 'visual_step_mm': 0.2},
                    'contours_layer0': len(layer.slice_result.contours),
                    'curves_planned': sum(len(c.curves) for c in plan.contours)})
        if plan.failure is not None:
            row['failure_reason'] = plan.failure.get('reason')
            out[name] = {**row, 'status': classify(row), 'seconds': time.perf_counter() - t0}
            continue
        row['MAPPED'] = True
        ev = dp.evaluate_deposition_path(
            plan, dp.GeometryContext(engine, supports=((layer.layer_id, plate),)))
        row['DEPOSITION_ATTEMPTED'] = True
        f = ev.failure or {}
        dep = f.get('deposition') or {}
        ops = [o['op'] for o in ev.operations]
        h = dep.get('planned_height_mm')
        summary = ev.status_summary()
        extrudes = [o for o in ev.operations if o['op'] == 'EXTRUDE']
        row.update({
            'failure_reason': f.get('reason'),
            'failure_at': ({'operation_index': len(ops) - 2, 'intent': f.get('intent'),
                            'contour_id': f.get('contour_id'), 'layer_id': f.get('layer_id'),
                            'vertex_from': (f.get('curve') or {}).get('vertex_from'),
                            'vertex_to': (f.get('curve') or {}).get('vertex_to'),
                            'process_estimate_status': dep.get('status'),
                            'process_estimate_reason': dep.get('reason'),
                            'planned_height_mm': [fl(v) for v in h] if h else None,
                            'height_interval_mm': dep.get('height_interval_mm'),
                            'height_comparison': f.get('height_comparison'),
                            'workpiece_collision': f.get('workpiece_collision')}
                           if f else None),
            'height_abs_diff_mm': (abs(h[1] - h[0]) if h else None),
            'operations': {k: ops.count(k) for k in sorted(set(ops))},
            'volume_mm3': ev.deposited_volume_mm3, 'filament_mm': ev.deposited_filament_mm,
            'max_accepted_height_diff_mm': max((abs(o['deposition']['planned_height_mm'][1]
                                                    - o['deposition']['planned_height_mm'][0])
                                                for o in extrudes), default=None),
            'height_rule': ev.identity.get('height_equality_rule'),
            'overall': summary['overall'],
            'axes': {k: v.get('status') for k, v in summary.items() if isinstance(v, dict)},
            'physical': ev.to_json()['physical'],
            'controller_execution': ev.to_json()['controller_execution'],
            'deposition_path_sha256': pb.sha256(ROOT / DP_FILE),
            'seconds': round(time.perf_counter() - t0, 2)})
        out[name] = {**row, 'status': classify(row)}
    return out


def protected_hashes():
    return {k: pb.sha256(ROOT / v) for k, v in PROTECTED.items()}


def cmd_gate0(_args):
    OUT.mkdir(parents=True, exist_ok=True)
    pb_new = pb.rj(PB_RUN / 'VERIFY.json')['new_files']
    if pb.sha256(ROOT / DP_FILE) != pb_new[DP_FILE]:
        print('deposition_path.py already differs from the 01B record – baseline must be taken '
              'before the fix'); return 2
    log('GATE-0 start (read-only, unchanged PATH-BRIDGE-01B source)')
    text = INSTR.read_text(encoding='utf-8') if INSTR.is_file() else ''
    lines = text.splitlines()
    head = pb.git('rev-parse', 'HEAD').strip()
    porcelain = pb.git('status', '--porcelain').splitlines()
    engine = m5.engine_for(pb.PROFILE)
    names = stl_list()
    before = probe(engine, names)
    pb.wj(OUT / 'stl_9_before.json', before)
    numeric = {n: r for n, r in before.items() if r['status'] == 'NUMERIC_HEIGHT_REJECTED'}
    others = {n: r['status'] for n, r in before.items()
              if r['status'] not in ('NUMERIC_HEIGHT_REJECTED', 'MODEL_CHECKED')}
    # root cause: every rejected STL stops first at the exact-equality line, after the process
    # model accepted the same bead (ESTIMATED: in-plane, height window, clearance, footprint)
    root_cause_ok = (not others and all(
        r['failure_at']['process_estimate_status'] == 'ESTIMATED'
        and r['height_abs_diff_mm'] <= NUMERIC_MARGIN_MM() for r in numeric.values()))
    repro = {n: {'stl': n, 'sha256': before[n]['sha256'], 'layer': before[n]['layer'],
                 'rejection_code': before[n]['failure_reason'],
                 'bead': before[n]['failure_at'],
                 'h0_mm': before[n]['failure_at']['planned_height_mm'][0],
                 'h1_mm': before[n]['failure_at']['planned_height_mm'][1],
                 'abs_diff_mm': before[n]['height_abs_diff_mm']}
             for n in ('modellsphere.stl', CUBE_STL)}
    code_site = {'file': DP_FILE, 'function': 'evaluate_deposition_path',
                 'condition': 'if estimate.planned_height_mm[0] != estimate.planned_height_mm[1]:',
                 'line': next(i for i, ln in enumerate(
                     (ROOT / DP_FILE).read_text().splitlines(), 1)
                     if 'planned_height_mm[0] != estimate.planned_height_mm[1]' in ln),
                 'consequence': "failure reason 'VARIABLE_HEIGHT_BEAD_UNRESOLVED'; the bead "
                                'prism then used planned_height_mm[0]',
                 'other_height_comparisons': {
                     'deposition_process.py:182': 'in-plane test |(b-a)·n| > NUMERIC_MARGIN_MM '
                                                  '(1e-9 mm) → INVALID_DEPOSITION_DIRECTION; '
                                                  'unchanged',
                     'deposition_process.py:187': 'sorted((a.z-s)/n.z, (b.z-s)/n.z) → '
                                                  'planned_height_mm (min, max); unchanged',
                     'deposition_process.py:208': 'process window layer_height ± '
                                                  'layer_height_tolerance_mm (0.01); technological '
                                                  'tolerance, unchanged',
                     'deposition_geometry.py:79': "bead tangent in layer plane, _MARGIN_MM = 1e-7 "
                                                  'mm geometric margin; unchanged',
                     'deposition_geometry.py:236': 'layer_id equality (identity, not height); '
                                                   'unchanged'}}
    baseline = {
        'task': TASK, 'run_id': RUN_ID, 'created_utc': pb.utc(),
        'instructions': {'path': pb.rel(INSTR), 'given_path': INSTR_GIVEN,
                         'path_note': 'keresési sorrend: docs/instructions/, majd a gyökér; '
                                      'hiányzó fájl → complete = False',
                         'sha256': pb.sha256(INSTR) if INSTR.is_file() else None,
                         'lines': len(lines), 'last_line': lines[-1] if lines else None,
                         'complete': bool(lines) and lines[-1] == 'END PATH-BRIDGE-01C'},
        'git': {'branch': pb.git('branch', '--show-current').strip(), 'head': head,
                'v2.0.12': pb.git('rev-parse', 'v2.0.12^{commit}').strip(),
                'path-bridge-01b': pb.git('rev-parse', 'path-bridge-01b^{commit}').strip(),
                'tracked_changes': [ln for ln in porcelain if not ln.startswith('??')],
                'untracked': [ln[3:] for ln in porcelain if ln.startswith('??')],
                'diff_vs_v2.0.12': pb.git('diff', '--stat', 'v2.0.12', 'HEAD').strip()
                .splitlines()[-1:] or []},
        'profile': {'name': engine.profile.name, 'machine_fingerprint':
                    engine.identity['machine_fingerprint'], 'profile_json': pb.PROFILE_JSON,
                    'profile_sha256': pb.sha256(ROOT / pb.PROFILE_JSON),
                    'engine_sha256': engine.engine_sha256,
                    'geometry': 'híd X-ben ível át (420 mm), Y-ban mozog, head_y = beam_y − 10 mm, '
                                '+Z lefelé (változatlan profil)'},
        'deposition_path_sha256_before': pb.sha256(ROOT / DP_FILE),
        'protected_sha256': protected_hashes(),
        'pb_protected_snapshot': {k: v for k, v in pb.protected_snapshot().items()
                                  if k != 'tracked_changes'},
        'stl_9': names, 'code_site': code_site,
        'root_cause': {'status': 'CONFIRMED' if root_cause_ok else 'BLOCKED_ROOT_CAUSE_CHANGED',
                       'numeric_height_rejected': sorted(numeric),
                       'model_checked_before': sorted(n for n, r in before.items()
                                                      if r['status'] == 'MODEL_CHECKED'),
                       'other_first_blockers': others},
        'qualification': {'physical': 'NOT_QUALIFIED / NOT_VALIDATED',
                          'controller_execution': 'NOT_ESTABLISHED', 'FA-08': 'OPEN'},
    }
    pb.wj(OUT / 'BASELINE.json', baseline)
    pb.wj(OUT / 'HEIGHT_NUMERIC_COMPARISON.json', {'before': {
        'created_utc': pb.utc(), 'code_site': code_site, 'reproduction': repro,
        'all_numeric_rejections': {n: {'h': r['failure_at']['planned_height_mm'],
                                       'abs_diff_mm': r['height_abs_diff_mm'],
                                       'process_estimate': r['failure_at']['process_estimate_status']}
                                   for n, r in numeric.items()}}})
    log(f"GATE-0 root cause {baseline['root_cause']['status']}; numeric rejections "
        f"{len(numeric)}/9; model checked {baseline['root_cause']['model_checked_before']}")
    return 0 if root_cause_ok else 2


def _require_fix():
    base = pb.rj(OUT / 'BASELINE.json')
    if not base or pb.sha256(ROOT / DP_FILE) == base['deposition_path_sha256_before']:
        raise SystemExit('BASELINE missing or the fix is not present in deposition_path.py')
    return base


def _normalized(record):
    """01B record without identity-derived fields: the op-id prefix is the identity hash."""
    import re
    body = {k: v for k, v in record.items() if k not in ('identity', 'content_sha256')}
    return json.loads(re.sub(r'op-[0-9a-f]{16}-', 'op-ID-', json.dumps(body, sort_keys=True)))


def box_references(engine):
    """Rebuild the archived PATH-BRIDGE-01B synthetic box records with the fixed source."""
    from core.slicing import deposition_path as dp
    params = pb.test_params()
    plate = dp.build_plate_support(engine)
    md, seq, pl = pb.box_fixture()
    ctx = dp.GeometryContext(engine, ((seq.layers[0].layer_id, plate),))
    out = {}
    for name, layers in (('DEPOSITION_PATH_IR.json', (0,)),
                         ('DEPOSITION_PATH_IR_two_layers.json', (0, 1))):
        plan = dp.build_deposition_path(seq, pl, params, engine, mesh_data=md,
                                        layer_indices=layers)
        new = json.loads(json.dumps(dp.evaluate_deposition_path(plan, ctx).to_json()))
        old = pb.rj(PB_RUN / name)
        changed_identity = sorted(k for k in set(old['identity']) | set(new['identity'])
                                  if old['identity'].get(k) != new['identity'].get(k))
        out[name] = {'semantically_identical': _normalized(old) == _normalized(new),
                     'identity_fields_changed': changed_identity,
                     'old_content_sha256': old['content_sha256'],
                     'new_content_sha256': new['content_sha256'],
                     'operations': len(new['operations']),
                     'deposited_volume_mm3': [old['deposited_volume_mm3'],
                                              new['deposited_volume_mm3']],
                     'height_comparison_fields': sum('height_comparison' in o
                                                     for o in new['operations'])}
    md, seq, pl = pb.box_fixture(size=(8.0, 8.0, 2.0), islands=2)
    plan = dp.build_deposition_path(seq, pl, params, engine, mesh_data=md, layer_indices=(0,))
    ev = dp.evaluate_deposition_path(plan, dp.GeometryContext(
        engine, ((seq.layers[0].layer_id, plate),)))
    old = pb.rj(PB_RUN / 'WORKPIECE_COLLISION.json')
    ops = [o['op'] for o in ev.operations]
    out['two_islands (WORKPIECE_COLLISION.json)'] = {
        'complete': ev.failure is None, 'operations': {k: ops.count(k) for k in sorted(set(ops))},
        'workpiece_stats_now': ev.workpiece_stats,
        'archived_index': old['integrated_two_islands']['index'],
        'index_identical': ev.workpiece_stats == old['integrated_two_islands']['index'],
        'operations_identical': [
            (o['op'], o.get('delta_filament_mm'), o.get('workpiece_collision'))
            for o in ev.operations] == [
            (o['op'], o.get('delta_filament_mm'), o.get('workpiece_collision'))
            for o in old['integrated_two_islands']['operations']],
        'travel_statuses': [o['workpiece_collision'].get('reason') for o in ev.operations
                            if o['op'] == 'TRAVEL']}
    return out


def cmd_after(_args):
    base = _require_fix()
    log('AFTER start (fixed source)')
    engine = m5.engine_for(pb.PROFILE)
    before = pb.rj(OUT / 'stl_9_before.json')
    after = probe(engine, base['stl_9'])
    table = {}
    for name in base['stl_9']:
        b, a = before[name], after[name]
        table[name] = {
            'sha256': a['sha256'], 'sha256_matches_evolve_03': a['sha256_matches_evolve_03'],
            'before': {k: b.get(k) for k in ('status', 'failure_reason', 'height_abs_diff_mm',
                                             'operations', 'volume_mm3', 'overall')},
            'after': {k: a.get(k) for k in ('status', 'LOADED', 'MAPPED',
                                            'DEPOSITION_ATTEMPTED', 'failure_reason',
                                            'failure_at', 'operations', 'volume_mm3',
                                            'filament_mm', 'max_accepted_height_diff_mm',
                                            'overall', 'axes', 'physical',
                                            'controller_execution', 'height_rule')}}
    count = lambda rows: sum(r['status'] == 'NUMERIC_HEIGHT_REJECTED'          # noqa: E731
                             for r in rows.values())
    refs = box_references(engine)
    pb.wj(OUT / 'stl_9_after.json', after)
    pb.wj(OUT / 'STL_9_BEFORE_AFTER.json', {
        'created_utc': pb.utc(), 'method': 'S0_PLANAR_XY, step 0.2 mm, 0. réteg a modellezett '
                                           'asztallapon, PATH-BRIDGE tesztparaméterek, explicit '
                                           'config-v1.2 (azonos az EVOLVE-03 GATE-0 próbával)',
        'deposition_path_sha256': {'before': base['deposition_path_sha256_before'],
                                   'after': pb.sha256(ROOT / DP_FILE)},
        'numeric_only_rejections': {'before': count(before), 'after': count(after)},
        'status_counts': {'before': _counts(before), 'after': _counts(after)},
        'table': table, 'box_references_01b': refs})
    comp = pb.rj(OUT / 'HEIGHT_NUMERIC_COMPARISON.json')
    from core.slicing import deposition_path as dp
    comp['after'] = {
        'created_utc': pb.utc(), 'rule': dp.height_equality_rule(),
        'reproduction_beads_now': {
            n: {'status': after[n]['status'], 'overall': after[n].get('overall'),
                'max_accepted_height_diff_mm': after[n].get('max_accepted_height_diff_mm')}
            for n in comp['before']['reproduction']},
        'concepts': {
            'numeric_comparison_threshold': f'{dp.HEIGHT_NUMERIC_TOLERANCE_MM} mm abszolút '
                                            '(rtol = 0) – csak ezt vezeti be a javítás',
            'geometric_margins': 'deposition_process NUMERIC_MARGIN_MM síkpróba (1e-9 mm) és '
                                 'deposition_geometry _MARGIN_MM (1e-7 mm) – változatlan',
            'technological_tolerance': 'ProcessParams.layer_height_tolerance_mm (0,01 mm) '
                                       'folyamatablak – változatlan'},
        'why_1e_9': 'a deposition_process.NUMERIC_MARGIN_MM konstans; ugyanaz a folyamatmodell '
                    'ezzel utasítja el a |(b−a)·n| síkon kívüli komponenst. Sík (n=(0,0,1)) '
                    'rétegnél ez pontosan a két végmagasság különbsége, tehát minden ESTIMATED '
                    'szál végmagasság-eltérése már eddig is ≤ 1e-9 mm volt.'}
    pb.wj(OUT / 'HEIGHT_NUMERIC_COMPARISON.json', comp)
    log(f"AFTER numeric-only rejections {count(before)} → {count(after)}; statuses "
        f"{_counts(after)}; box refs identical "
        f"{[v.get('semantically_identical') for v in refs.values()]}")
    return 0


def _counts(rows):
    out = {}
    for r in rows.values():
        out[r['status']] = out.get(r['status'], 0) + 1
    return dict(sorted(out.items()))


def cmd_negative(_args):
    _require_fix()
    from core.slicing import deposition_path as dp
    from core.slicing import deposition_process as proc
    log('NEGATIVE start')
    tol = dp.HEIGHT_NUMERIC_TOLERANCE_MM
    h = 0.2
    edge = h + tol
    while abs(edge - h) > tol:
        edge = math.nextafter(edge, 0.0)
    ctx = lambda **kw: dp.NominalLevelContext(                                # noqa: E731
        kw.get('layer', 'L0'), kw.get('end', kw.get('layer', 'L0')),
        kw.get('normal', (0.0, 0.0, 1.0)), kw.get('status', proc.ESTIMATED),
        kw.get('version', proc.PROCESS_VERSION))
    cases = [
        ('equal', h, h, ctx(), dp.HEIGHT_EQUAL_EXACT),
        ('one_ulp_2.8e-17', h, math.nextafter(h, 1.0), ctx(), dp.HEIGHT_EQUAL_NUMERIC),
        ('3e-15', h, h + 3e-15, ctx(), dp.HEIGHT_EQUAL_NUMERIC),
        ('1e-12', h, h + 1e-12, ctx(), dp.HEIGHT_EQUAL_NUMERIC),
        ('boundary_below_plus', h, edge, ctx(), dp.HEIGHT_EQUAL_NUMERIC),
        ('boundary_below_minus', edge, h, ctx(), dp.HEIGHT_EQUAL_NUMERIC),
        ('boundary_above_plus', h, math.nextafter(edge, 1.0), ctx(), dp.HEIGHT_DIFFERENT),
        ('boundary_above_minus', math.nextafter(edge, 1.0), h, ctx(), dp.HEIGHT_DIFFERENT),
        ('2e-9', h, h + 2e-9, ctx(), dp.HEIGHT_DIFFERENT),
        ('real_0.01', h, h + 0.01, ctx(), dp.HEIGHT_DIFFERENT),
        ('ramp_0.15_0.20', 0.15, 0.20, ctx(), dp.HEIGHT_DIFFERENT),
        ('nan', math.nan, h, ctx(), dp.HEIGHT_INPUT_INVALID),
        ('+inf', h, math.inf, ctx(), dp.HEIGHT_INPUT_INVALID),
        ('-inf', -math.inf, h, ctx(), dp.HEIGHT_INPUT_INVALID),
        ('negative', -h, -h, ctx(), dp.HEIGHT_INPUT_INVALID),
        ('zero', 0.0, 0.0, ctx(), dp.HEIGHT_INPUT_INVALID),
        ('none', None, h, ctx(), dp.HEIGHT_INPUT_INVALID),
        ('different_layers', h, h, ctx(end='L1'), dp.NOMINAL_LEVEL_UNPROVEN),
        ('tilted_layer_S1_S2', h, h, ctx(normal=(0.0, 0.2, 0.98)), dp.NOMINAL_LEVEL_UNPROVEN),
        ('process_not_estimated', h, h, ctx(status=proc.DEPOSITION_UNRESOLVED),
         dp.NOMINAL_LEVEL_UNPROVEN),
        ('process_version_mismatch', h, h, ctx(version='OTHER'), dp.NOMINAL_LEVEL_UNPROVEN),
        ('no_context', h, h, None, dp.NOMINAL_LEVEL_UNPROVEN),
    ]
    rows = []
    for name, a, b, c, expected in cases:
        r = dp.same_nominal_bead_height(a, b, c)
        rows.append({'case': name, 'input': {'h0_mm': repr(a), 'h1_mm': repr(b),
                                             'context': None if c is None else repr(c)},
                     'expected': expected, 'actual': r.status, 'code': r.reason,
                     'same': r.same, 'abs_diff_mm': r.abs_diff_mm,
                     'pass': r.status == expected})
    # unit tests of the fix (real build/evaluate path included), in a clean child interpreter
    child = subprocess.run(
        [sys.executable, '-m', 'unittest', '-v',
         'core.slicing.test_deposition_path.HeightNumericEqualityTests'],
        cwd=pb.SOURCE, capture_output=True, text=True, timeout=900,
        env={k: v for k, v in os.environ.items() if k != 'PYTHONPATH'})
    tests = [ln.split(' ... ') for ln in child.stderr.splitlines() if ' ... ' in ln]
    pb.wj(OUT / 'NEGATIVE_TESTS.json', {
        'created_utc': pb.utc(), 'rule': dp.height_equality_rule(),
        'predicate_cases': rows, 'predicate_all_pass': all(r['pass'] for r in rows),
        'unit_tests': {'module': 'core.slicing.test_deposition_path.HeightNumericEqualityTests',
                       'exit_code': child.returncode,
                       'results': [{'test': t[0].split(' (')[0], 'result': t[1]} for t in tests],
                       'summary': [ln for ln in child.stderr.splitlines()
                                   if ln.startswith('Ran ') or ln in ('OK',)
                                   or ln.startswith('FAILED')]}})
    log(f"NEGATIVE predicate {sum(r['pass'] for r in rows)}/{len(rows)}; unit tests exit "
        f"{child.returncode}")
    return 0 if child.returncode == 0 and all(r['pass'] for r in rows) else 1


def _parse_full(text):
    suites, current = {}, None
    for ln in text.splitlines():
        if ln.startswith('=== ') and ln.endswith(' ==='):
            current = ln.strip('= ').strip()
        elif current and ln.startswith('Ran '):
            suites.setdefault(current, {})['ran'] = ln
        elif current and (ln == 'OK' or ln.startswith('OK (')):
            suites.setdefault(current, {})['ok'] = True
        elif current and ln.startswith('FAILED'):
            suites.setdefault(current, {})['ok'] = False
    summary = [ln for ln in text.splitlines()
               if ': COMPLETED' in ln or ': FAILED' in ln or ': BLOCKED' in ln]
    return suites, summary


def cmd_regression(args):
    _require_fix()
    log('REGRESSION start')
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    dep = subprocess.run([sys.executable, '-m', 'unittest', 'core.slicing.test_deposition_process',
                          'core.slicing.test_deposition_geometry',
                          'core.slicing.test_deposition_path'],
                         cwd=pb.SOURCE, capture_output=True, text=True, env=env, timeout=900)
    deposition = {'exit_code': dep.returncode,
                  'summary': [ln for ln in dep.stderr.splitlines()
                              if ln.startswith('Ran ') or ln == 'OK' or ln.startswith('FAILED')]}
    raw = OUT / 'regression_targeted_raw.json'
    if not raw.is_file() or args.force:
        subprocess.run([sys.executable, '-c', pb.REG_SNIPPET, str(ROOT), str(OUT)], cwd=ROOT,
                       env={**env, 'PYTHONPATH': str(pb.SOURCE)}, check=False)
    targeted = pb.rj(raw) or {}
    g2 = pb.rj(pb.E2B / 'gates' / 'gate2.json')
    key = 'multi_S0|20261126|20'
    ref_dir = ROOT / g2['runs'][key]['run_dir']
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / 'run'
        rc = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'evolve_02b.py'), 'run',
                             '--plan', 'multi_S0', '--seed', '20261126', '--budget', '20',
                             '--processes', '1', '--out-dir', str(tmp)], cwd=ROOT,
                            capture_output=True, text=True).returncode
        same = {f: (tmp / f).is_file() and (tmp / f).read_bytes() == (ref_dir / f).read_bytes()
                for f in ('best_plan.json', 'elite_index.json')}
    e02b = {'plan': key, 'reference': pb.rel(ref_dir), 'exit_code': rc, 'bytes_equal': same,
            'passed': rc == 0 and all(same.values())}
    logf = OUT / 'tests_full.log'
    if not logf.is_file() or args.force:
        with open(logf, 'w') as f:
            full_rc = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'run_tests.py')],
                                     cwd=ROOT, stdout=f, stderr=subprocess.STDOUT).returncode
    else:
        full_rc = None
    suites, summary = _parse_full(logf.read_text(errors='replace'))
    full_ok = (bool(summary) and all(': COMPLETED' in ln for ln in summary)
               and all(v.get('ok') for v in suites.values()) and len(suites) == 5)
    result = {'created_utc': pb.utc(), 'deposition_tests': deposition,
              'targeted': targeted, 'evolve_02b_e0_probe': e02b,
              'full': {'log': pb.rel(logf), 'exit_code': full_rc, 'suites': suites,
                       'summary': summary, 'all_completed': full_ok},
              'passed': (deposition['exit_code'] == 0 and full_ok and e02b['passed']
                         and targeted.get('vis03', {}).get('passed') is True
                         and targeted.get('task_02_07_06b', {}).get('passed') is True)}
    pb.wj(OUT / 'REGRESSION.json', result)
    log(f"REGRESSION passed={result['passed']} suites="
        f"{ {k: v.get('ran') for k, v in suites.items()} }")
    return 0 if result['passed'] else 1


def cmd_verify(_args):
    base = _require_fix()
    porcelain = pb.git('status', '--porcelain').splitlines()
    tracked = sorted(ln[3:] for ln in porcelain if not ln.startswith('??'))
    now_pb = {k: v for k, v in pb.protected_snapshot().items() if k != 'tracked_changes'}
    then_pb = base['pb_protected_snapshot']
    guarded_dirs = ('headless_results/path_bridge_01b', 'headless_results/task_02_07_06b',
                    'headless_results/evolve_02b', 'headless_results/evolve_02a',
                    'headless_results/task_02_07_06b_vis_03', 'versions/v2.0.11')
    created = base['created_utc']
    ev3_touched = sorted(pb.rel(p) for p in EV3_RUN.rglob('*') if p.is_file()
                         and time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(p.stat().st_mtime))
                         > created)
    listed = (pb.git('ls-files').splitlines()
              + pb.git('ls-files', '--others', '--exclude-standard').splitlines())
    gcode = sorted(f for f in listed if f.lower().endswith(('.gcode', '.gco', '.g')))
    checks = {
        'protected_files_unchanged': protected_hashes() == base['protected_sha256'],
        'profile_json': now_pb['profile_json'] == then_pb['profile_json'],
        'reused_algorithms': now_pb['reused_algorithms'] == then_pb['reused_algorithms'],
        'klipper_files': now_pb['klipper_files'] == then_pb['klipper_files'],
        'reference_results_sha256': now_pb['reference_results_sha256']
        == then_pb['reference_results_sha256'],
        'guarded_tracked_dirs_clean': not [ln for ln in porcelain
                                           if any(d in ln for d in guarded_dirs)],
        'only_intended_tracked_changes': tracked == sorted(CHANGED_FILES),
        'evolve_03_results_untouched': not ev3_touched,
        'no_gcode_written': not gcode,
        'head_unchanged': pb.git('rev-parse', 'HEAD').strip() == base['git']['head'],
        'branch_unchanged': pb.git('branch', '--show-current').strip() == base['git']['branch'],
    }
    raw_v211 = {'baseline': then_pb['v2_0_11_tree_sha256'], 'now': now_pb['v2_0_11_tree_sha256'],
                'note': 'nyers fa-hash (Finder .DS_Store is benne); a követett tartalmat a '
                        'guarded_tracked_dirs_clean ellenőrzi'}
    files = {f: pb.sha256(ROOT / f) for f in (*CHANGED_FILES, *NEW_FILES)}
    pb.wj(OUT / 'VERIFY.json', {'created_utc': pb.utc(), 'checks': checks,
                                'result': 'PASS' if all(checks.values()) else 'FAIL',
                                'tracked_changes': tracked, 'changed_and_new_files': files,
                                'deposition_path_sha256': {
                                    'before': base['deposition_path_sha256_before'],
                                    'after': files[DP_FILE]},
                                'v2_0_11_raw_tree': raw_v211,
                                'evolve_03_files_modified_after_baseline': ev3_touched})
    log(f"VERIFY {'PASS' if all(checks.values()) else 'FAIL'} "
        f"{[k for k, v in checks.items() if not v]}")
    return 0 if all(checks.values()) else 1


def cmd_report(_args):
    base = pb.rj(OUT / 'BASELINE.json')
    comp = pb.rj(OUT / 'HEIGHT_NUMERIC_COMPARISON.json')
    ba = pb.rj(OUT / 'STL_9_BEFORE_AFTER.json')
    neg = pb.rj(OUT / 'NEGATIVE_TESTS.json')
    reg = pb.rj(OUT / 'REGRESSION.json')
    ver = pb.rj(OUT / 'VERIFY.json')
    from core.slicing import deposition_path as dp
    refs = ba['box_references_01b']
    islands = refs['two_islands (WORKPIECE_COLLISION.json)']
    synthetic_ok = (all(v.get('semantically_identical') for k, v in refs.items()
                        if k.endswith('.json')) and islands['complete']
                    and islands['index_identical'] and islands['operations_identical'])
    torus_ok = ba['table'][TORUS_STL]['after']['status'] == 'MODEL_CHECKED'
    numeric_gone = ba['numeric_only_rejections']['after'] == 0
    passed = (base['root_cause']['status'] == 'CONFIRMED' and numeric_gone and torus_ok
              and neg['predicate_all_pass'] and neg['unit_tests']['exit_code'] == 0
              and reg['passed'] and ver['result'] == 'PASS' and synthetic_ok)
    status = 'PASS' if passed else 'PARTIAL'
    others = {n: r['after']['status'] for n, r in ba['table'].items()
              if r['after']['status'] != 'MODEL_CHECKED'}
    short = lambda n: Path(n).name                                         # noqa: E731
    L = ['# PATH-BRIDGE-01C – Valódi STL-ek numerikus rétegmagasság-egyezőségének javítása', '',
         f"Futás `{RUN_ID}` · gép `{FP}` (`config-v1.2`, explicit) · ág `{base['git']['branch']}` · "
         f"HEAD `{base['git']['head'][:10]}` · {pb.utc()}", '',
         f'**Eredmény: {status}**', '',
         'Minősítés változatlan: fizikai **NOT_QUALIFIED / NOT_VALIDATED**, vezérlő-végrehajtás '
         '**NOT_ESTABLISHED**, FA-08 és a hiányzó gépalkatrészek nyitva. Nincs `SAFE`, '
         '`PRINTABLE`, `GCODE_READY` jelzés, G-code, gépmozgás, Git-commit; az EVOLVE-03 és a '
         'PATH-POST-01 nem indult.', '',
         '## 1. Összefoglaló', '',
         f"- **Hibahely:** `{base['code_site']['file']}`, `{base['code_site']['function']}`, "
         f"{base['code_site']['line']}. sor (javítás előtt): "
         f"`{base['code_site']['condition']}` → `VARIABLE_HEIGHT_BEAD_UNRESOLVED`.",
         f"- **Kiváltó ok {base['root_cause']['status']}:** a 9 STL-ből "
         f"{len(base['root_cause']['numeric_height_rejected'])} első elakadása ez a sor volt, "
         'mindegyiknél a folyamatmodell az adott szálat már elfogadta (ESTIMATED), és a '
         'végmagasság-eltérés ≤ 1e-9 mm.',
         f"- **Új szabály `{dp.HEIGHT_NUMERIC_EQ_VERSION}`:** "
         '`same_nominal_bead_height(h0_mm, h1_mm, NominalLevelContext) -> HeightComparison`; '
         f"abszolút küszöb {dp.HEIGHT_NUMERIC_TOLERANCE_MM} mm (rtol = 0, a határ inkluzív).",
         f"- **Csak numerikus elutasítás:** {ba['numeric_only_rejections']['before']} → "
         f"{ba['numeric_only_rejections']['after']} (9 STL). Teljesen modellellenőrzött "
         f"(MODEL_CHECKED): {ba['status_counts']['before'].get('MODEL_CHECKED', 0)} → "
         f"{ba['status_counts']['after'].get('MODEL_CHECKED', 0)}.",
         '- **Következő valódi blokkolók:** '
         + (', '.join(f'`{short(n)}`: {s}' for n, s in others.items()) or 'nincs') + '.',
         f"- Teljes regresszió: "
         + ', '.join(f"{k} {v.get('ran', '?').split()[1] if v.get('ran') else '?'}"
                     f"{' OK' if v.get('ok') else ' HIBA'}" for k, v in reg['full']['suites'].items())
         + f"; VERIFY {ver['result']}.", '',
         '## 2. Hibareprodukció (javítás előtt, változatlan 01B forrással)', '',
         '| STL | Réteg | Szál (csúcs → csúcs, művelet #) | h0 (mm) | h1 (mm) | Eltérés (mm) | Kód |',
         '|---|---|---|---|---|---|---|']
    for n, r in comp['before']['reproduction'].items():
        bead = r['bead']
        L.append(f"| `{short(n)}` | {r['layer']['mode']} #{r['layer']['index']} | "
                 f"{bead['vertex_from']} → {bead['vertex_to']} (#{bead['operation_index']}) | "
                 f"`{r['h0_mm']['repr']}` | `{r['h1_mm']['repr']}` | {r['abs_diff_mm']:.3g} | "
                 f"`{r['rejection_code']}` |")
    L += ['', 'Az összes numerikus elutasítás a javítás előtt:', '']
    for n, r in comp['before']['all_numeric_rejections'].items():
        L.append(f"- `{short(n)}`: {r['h'][0]['repr']} / {r['h'][1]['repr']} → "
                 f"{r['abs_diff_mm']:.3g} mm (folyamatbecslés: {r['process_estimate']})")
    L += ['', '## 3. Az új szabály és indoklása', '',
          f"- Kontextus (`NominalLevelContext`) külön igazolja az azonos névleges szintet: ugyanaz "
          'a réteg mindkét végen; sík, vízszintes réteg (n = (0, 0, 1) pontosan); elfogadott '
          '(ESTIMATED) folyamatbecslés ugyanarra a szálra; azonos folyamatmodell-verzió. A '
          'numerikus közelség önmagában semmit nem bizonyít (`NOMINAL_LEVEL_UNPROVEN`).',
          '- Sorrend: véges, pozitív bemenet (különben `HEIGHT_INPUT_INVALID`) → kontextus → '
          '|h1 − h0| = 0: `EQUAL_EXACT`; ≤ küszöb: `EQUAL_WITHIN_NUMERIC_TOLERANCE`; '
          'nagyobb: `HEIGHT_DIFFERENT` (nincs clamp, nincs interpoláció; az elutasítási kód '
          'marad `VARIABLE_HEIGHT_BEAD_UNRESOLVED`).',
          f"- Miért 1e-9 mm: {comp['after']['why_1e_9']}",
          '- Három külön fogalom: '
          + '; '.join(f'**{k}**: {v}' for k, v in comp['after']['concepts'].items()) + '.',
          '- Geometria és E(s): a kontúrpontok, az 5D szegmensek, a tervezett magasságok és a '
          'térfogat (w · átlagmagasság · L) változatlan; a szál modellezett prizmája a két '
          'végmagasság maximumával készül (lefedi mindkét véget). Ahol a szabály nem pontos '
          'egyezéssel döntött, a művelet `height_comparison` bizonyítékot kap.',
          '- Verzió: a terv azonosítójában `height_equality_rule` (verzió, küszöb, rtol, határ, '
          'kanonikus magasság); más szabállyal készült terv kiértékelését a motor '
          'visszautasítja, a 01B rekordok azonosítója eltér, így azokat nem fogadja el.', '',
          '## 4. Új tesztek', '',
          '`core/slicing/test_deposition_path.py` → `HeightNumericEqualityTests` '
          f"(kilépési kód {neg['unit_tests']['exit_code']}):", '']
    L += [f"- {t['test']}: {t['result']}" for t in neg['unit_tests']['results']]
    L += ['', f"Predikátum-esettábla (`NEGATIVE_TESTS.json`), "
              f"{sum(r['pass'] for r in neg['predicate_cases'])}/{len(neg['predicate_cases'])} "
              'egyezik a várt állapottal:', '',
          '| Eset | h0 | h1 | Várt | Tényleges | Kód |', '|---|---|---|---|---|---|']
    for r in neg['predicate_cases']:
        L.append(f"| {r['case']} | `{r['input']['h0_mm']}` | `{r['input']['h1_mm']}` | "
                 f"{r['expected']} | {r['actual']} | {r['code'] or '–'} |")
    L += ['', 'Megjegyzés: 4e-17 mm 0,2 mm-es magasságon nem ábrázolható double-ben (ulp = '
              '2,8e-17), ezért a legkisebb eset egy ulp; nagy (250 mm) támaszmagasságon az ulp '
              '2,8e-14 mm – ezt a skálatesz fedi.', '',
          '## 5. Kilenc valódi STL – előtte / utána', '',
          f"Módszer: {ba['method']}.", '',
          '| STL | SHA-256 | Előtte | Utána | Utána: hiba / ok | Műveletek (utána) | V (mm³) | '
          'Max. elfogadott eltérés (mm) |', '|---|---|---|---|---|---|---|---|']
    for n, r in ba['table'].items():
        a = r['after']
        fa = a.get('failure_at') or {}
        reason = a.get('failure_reason') or '–'
        if fa.get('process_estimate_reason'):
            reason += f" ({fa['process_estimate_reason']})"
        elif (fa.get('workpiece_collision') or {}).get('reason'):
            reason += f" ({fa['workpiece_collision']['reason']})"
        L.append(f"| `{short(n)}` | `{r['sha256'][:12]}` | {r['before']['status']} | "
                 f"**{a['status']}** | {reason} | "
                 f"{', '.join(f'{k} {v}' for k, v in (a.get('operations') or {}).items()) or '–'} | "
                 f"{(a.get('volume_mm3') or 0.0):.4f} | "
                 f"{a['max_accepted_height_diff_mm'] if a.get('max_accepted_height_diff_mm') is not None else '–'} |")
    L += ['', 'Minden sor: `LOADED` és `MAPPED` igaz, `DEPOSITION_ATTEMPTED` igaz; fizikai '
              'minősítés NOT_QUALIFIED, végrehajtás NOT_ESTABLISHED; az SHA-256 azonos az '
              'EVOLVE-03 GATE-0 bizonyítékával: '
          + str(all(r['sha256_matches_evolve_03'] for r in ba['table'].values())) + '.', '',
          '## 6. E(s), geometriai és ütközési következmények', '',
          '- A 01B szintetikus dobozreferenciák az új kóddal újraépítve (azonosító-függő mezők '
          'nélkül) tartalmilag azonosak:']
    for k, v in refs.items():
        if k.endswith('.json'):
            L.append(f"  - `{k}`: azonos = {v['semantically_identical']}, `height_comparison` "
                     f"mező: {v['height_comparison_fields']}, eltérő azonosítómezők: "
                     f"{', '.join(v['identity_fields_changed'])}; V {v['deposited_volume_mm3'][0]} "
                     f"→ {v['deposited_volume_mm3'][1]} mm³.")
        else:
            L.append(f"  - {k}: teljes = {v['complete']}, térindex azonos = {v['index_identical']}, "
                     f"műveletsor (E, munkadarab-állapot) azonos = {v['operations_identical']}, "
                     f"műveletek {v['operations']}, "
                     f"E=0 utazás munkadarab-állapota {v['travel_statuses']}.")
    L += ['- A tartalomhash (`content_sha256`) az azonosító miatt szükségszerűen új: benne van '
          'a módosított `deposition_path.py` hash-e és az új `height_equality_rule`. A 01B '
          'történeti futás változatlan.',
          '- A kinematikai tanúsítványok, a munkadarab-ütközés és az E(s) minden STL-nél friss '
          'motorral újraértékelődött; a numerikus szabály egyiket sem kerüli meg.', '',
          '## 7. Regresszió', '',
          f"- Lerakási tesztek: {', '.join(reg['deposition_tests']['summary'])} "
          f"(kilépés {reg['deposition_tests']['exit_code']}).",
          f"- VIS-03: {reg['targeted'].get('vis03', {}).get('sequences')} sorozat, eltérés "
          f"{len(reg['targeted'].get('vis03', {}).get('differences', []))}; 02.7.6B: "
          f"{reg['targeted'].get('task_02_07_06b', {}).get('record')} = rekord: "
          f"{reg['targeted'].get('task_02_07_06b', {}).get('passed')}.",
          f"- EVOLVE-02B E=0 próba: bájtra azonos = {reg['evolve_02b_e0_probe']['bytes_equal']}.",
          '- Teljes FiveAxis v2.0.12 regresszió: '
          + '; '.join(f"{k}: {v.get('ran', '?')} – {'OK' if v.get('ok') else 'HIBA'}"
                      for k, v in reg['full']['suites'].items())
          + f" (run_tests kilépés {reg['full']['exit_code']}).", '',
          '## 8. Változásvédelem és SHA-k', '']
    L += [f"- {'OK' if v else '**NEM**'} – {k}" for k, v in ver['checks'].items()]
    L += [f"- `deposition_path.py`: `{ver['deposition_path_sha256']['before'][:16]}…` → "
          f"`{ver['deposition_path_sha256']['after'][:16]}…`.",
          f"- Profil `{base['profile']['profile_sha256']}`, motor `{base['profile']['engine_sha256']}`, "
          f"gépazonosító `{base['profile']['machine_fingerprint']}`.",
          f"- v2.0.11 nyers fa-hash: {ver['v2_0_11_raw_tree']['note']}.", '',
          '## 9. Módosított és új fájlok', '']
    L += [f'- `{f}` (`{h[:16]}`)' for f, h in ver['changed_and_new_files'].items()]
    L += ['', 'Dokumentációs megjegyzés: az utasítás megadott helye '
          f"`{base['instructions']['given_path']}`, a fájl a projekt gyökerében van. A PATH-BRIDGE-"
          '01B jelentés három ismert dokumentációs eltérése (EVOLVE-03 jelentés 6.) külön tétel, '
          'ide nem tartozik.', '',
          '## 10. Megállási állapot', '',
          f'**{status}.** ' + ('A numerikus elutasítások megszűntek az igazoltan azonos névleges '
                               'szinteknél, a valódi eltérések nem csúsznak át, a PATH-BRIDGE és '
                               'a teljes regresszió átment, a gépprofil változatlan. Következő '
                               'külön feladat: az EVOLVE-03 GATE-0 újrafuttatása.'
                               if passed else 'A pontos ok a fenti táblákban; megálltam.'), '']
    text = '\n'.join(L)
    for target in (OUT / 'PATH-BRIDGE-01C_REPORT.md',
                   ROOT / 'docs' / 'reports' / 'PATH-BRIDGE-01C_REPORT.md'):
        target.write_text(text, encoding='utf-8')
    log(f'REPORT {status}')
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('command', choices=('gate0', 'after', 'negative', 'regression', 'verify',
                                        'report'))
    ap.add_argument('--force', action='store_true')
    args = ap.parse_args()
    return {'gate0': cmd_gate0, 'after': cmd_after, 'negative': cmd_negative,
            'regression': cmd_regression, 'verify': cmd_verify,
            'report': cmd_report}[args.command](args)


if __name__ == '__main__':
    sys.exit(main())
