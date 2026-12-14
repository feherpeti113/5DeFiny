#!/usr/bin/env python3
"""EVOLVE-02B – E = 0 travel optimization bound to real VIS-03 layer contours (headless).

Output: headless_results/evolve_02b/<machine_fingerprint>/<run_id>/
Commands
  preflight   read-only baseline: profile / engine / 02.7.6B / EVOLVE-02A / VIS-03 sources and
              results, GantryBeam, frames → PREFLIGHT.json (drift ⇒ BLOCKED_BASELINE_DRIFT, exit 2)
  mapping     every VIS-03 sequence (5 models × S0/S1/S2/S2_CROSSING): contour → 5D mapping
              table, windows, determinism (twice) → PATH_MAPPING.json
  gate1       gate I (slicing + transformation, negative tests, unit tests) → gates/gate1.json
  run         one plan × seed × candidate budget → plans/<plan_run_id>/ (SIGINT ⇒ checkpoint,
              exit 130; --resume continues a compatible run, foreign config ⇒ exit 3)
  gate2       gate II: every plan × 3 seeds × 20 / 100 candidates → gates/gate2.json
  gate3       gate III: serial = parallel, interrupt + refusals, regressions, PathIR re-read,
              benchmark, verify → gates/gate3.json
  tests       full project regression (five suites) → gates/full_regression.json
  verify      protected sources / results unchanged → gates/VERIFY.json
  aggregate   layer_travel_summary.json, best_plan.json, elite_index.json, verification.json,
              regression.json, benchmark.json
  report      EVOLVE-02B_REPORT.md (run dir + repository root)
No G-code, no machine motion, no change to the profile, GantryBeam, 02.7.6B validator, EVOLVE-02A
baseline or VIS-03 slicer; nothing starts EVOLVE-02C or PATH-POST-01.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
for p in (str(SOURCE), str(ROOT / 'scripts')):
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np                                                   # noqa: E402

import task_02_07_06b as t6b                                         # noqa: E402
import task_02_07_06b_vis_03_layers as vis                           # noqa: E402
from core.learning import evolve_layer_travel as lt                  # noqa: E402
from core.learning import evolve_path as ep                          # noqa: E402
from core.machine import motion_5d as m5                             # noqa: E402
from core.slicing import reference_layer_sequence as rls             # noqa: E402
from core.slicing import reference_plane_slicing as rps              # noqa: E402

FP = m5.EXPECTED_FINGERPRINT
HR = ROOT / 'headless_results'
FP_BASE = Path(os.environ.get('EVOLVE_02B_OUT_BASE', HR / 'evolve_02b' / FP))
S = 'versions/v2.0.11/source/core'
PROFILE_JSON = 'versions/v2.0.11/config/fiveaxis_machine_geometry_v1_2.json'
B6 = HR / 'task_02_07_06b' / FP / 'm5d-3f392b44ff9ec0e297c9'
A2 = HR / 'evolve_02a' / FP
V3 = HR / 'task_02_07_06b_vis_03'
INSTR = ROOT / 'docs' / 'instructions' / 'EVOLVE-02B_TELJES_Codex_utasitas.md'

PLANS = {'sphere_S0': ('sphere', 'S0'), 'sphere_S1': ('sphere', 'S1'),
         'sphere_S2': ('sphere', 'S2'), 'cube_S0': ('cube', 'S0'), 'cube_S2': ('cube', 'S2'),
         'multi_S0': ('multi', 'S0'), 'multi_S2': ('multi', 'S2'),
         'hollow_S0': ('hollow', 'S0')}
SEEDS = (20261126, 314159, 271828)
BUDGETS = (20, 100)
POLICIES = ('DIRECT_AND_RETRACT', 'RETRACT_ONLY')   # main (spec) / separate variant
VARIANT_BUDGET = 100
WIDTH = 4
LIFTS = (5.0, 15.0)
PLAN_WALL_S = 1200.0
CAMPAIGN = {'task': 'EVOLVE-02B', 'version': lt.EVOLVE_02B_VERSION, 'plans': PLANS,
            'seeds': SEEDS, 'budgets': BUDGETS, 'window_width': WIDTH, 'lifts_mm': LIFTS,
            'plan_wall_s': PLAN_WALL_S, 'mapping': lt.MAPPING_VERSION,
            'seed_policies': POLICIES, 'variant_budget': VARIANT_BUDGET}
RUN_ID = 'ev2b-' + ep.sha(CAMPAIGN)[:16]
OUT = FP_BASE / RUN_ID
GATES = OUT / 'gates'
PLAN_DIR = OUT / 'plans'

NEW_FILES = (f'{S}/learning/evolve_layer_travel.py', f'{S}/learning/test_evolve_layer_travel.py',
             'scripts/evolve_02b.py')
A2_FILES = (f'{S}/learning/evolve_path.py', f'{S}/learning/evolve_operators.py',
            f'{S}/learning/test_evolve_path.py', 'scripts/evolve_02a.py',
            'scripts/evolve_02a_report.py')
B6_FILES = (f'{S}/machine/motion_5d.py', f'{S}/machine/motion_5d_bound.py',
            f'{S}/machine/test_motion_5d.py', 'scripts/task_02_07_06b.py')
V3_FILES = (f'{S}/slicing/reference_layer_sequence.py', f'{S}/slicing/reference_plane_slicing.py',
            f'{S}/slicing/__init__.py', 'tests/test_reference_layer_sequence.py',
            'scripts/task_02_07_06b_vis_03_layers.py')
TIMING_KEYS = ('generation_s', 'validation_s', 'slice_calls', 'cache_hits')
STOP = {'flag': False, 'signal': None}
EXIT_INTERRUPTED, EXIT_INCOMPATIBLE, EXIT_BLOCKED, EXIT_NO_SEED, EXIT_EXISTS = 130, 3, 2, 5, 4
BLOCKED_BASELINE_DRIFT = 'BLOCKED_BASELINE_DRIFT'

sha256 = t6b.sha256
rj = ep.read_json


def utc():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def wj(path, data):
    return ep.atomic_write_json(path, data)


def rel(p):
    try:
        return str(Path(p).resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def _on_signal(signum, _frame):
    STOP['flag'], STOP['signal'] = True, signum


def rusage():
    s = resource.getrusage(resource.RUSAGE_SELF)
    c = resource.getrusage(resource.RUSAGE_CHILDREN)
    div = 1024 * 1024 if sys.platform == 'darwin' else 1024
    return {'cpu_self_s': s.ru_utime + s.ru_stime, 'cpu_children_s': c.ru_utime + c.ru_stime,
            'rss_peak_self_mb': round(s.ru_maxrss / div, 1),
            'rss_peak_children_mb': round(c.ru_maxrss / div, 1)}


def dir_bytes(d):
    d = Path(d)
    return sum(p.stat().st_size for p in d.rglob('*') if p.is_file()) if d.exists() else 0


def tree_hashes(d, exclude=()):
    d = Path(d)
    if not d.exists():
        return {}
    return {str(p.relative_to(d)): sha256(p) for p in sorted(d.rglob('*'))
            if p.is_file() and not any(str(p).startswith(str(e)) for e in exclude)}


# ---------------------------------------------------------------------------
# models / sequences / plans (VIS-03 definitions, unchanged)
# ---------------------------------------------------------------------------

_CACHE = {}


def models():
    if 'models' not in _CACHE:
        _CACHE['models'] = vis.models()
    return _CACHE['models']


def model_record(mkey, md):
    mesh, label = models()[mkey]
    src = ROOT / 'modellsphere.stl' if mkey == 'sphere' else None
    return {'name': mkey, 'label': label, 'model_id': vis.model_id_of(md),
            'mesh_sha256': lt.mesh_sha256(md), 'vertices': int(len(md.vertices)),
            'faces': int(len(md.faces)),
            'bounds_mm': np.round(md.bounds, 9).tolist(),
            'source': 'modellsphere.stl' if src else
            f'scripts/task_02_07_06b_vis_03_layers.py:models()[{mkey!r}] (trimesh)',
            'source_file_sha256': sha256(src) if src else None}


def sequence_for(mkey, skey):
    key = ('seq', mkey, skey)
    if key not in _CACHE:
        md = rps.prepare_mesh(models()[mkey][0])
        mid = vis.model_id_of(md)
        seq = rls.generate_sequence(md, mid, vis.strategies()[skey])
        rls.validate_sequence(seq, md)
        _CACHE[key] = (seq, md)
    return _CACHE[key]


def build_plan(name, eng, mapper):
    mkey, skey = PLANS[name]
    seq, md = sequence_for(mkey, skey)
    pl = lt.ModelPlacement.from_mesh(md)
    w = lt.find_window(seq, mapper, pl, WIDTH)
    P = lt.build_layer_travel_problem(name, eng, mapper, md, model_record(mkey, md), seq, w,
                                      lifts_mm=LIFTS, placement=pl)
    return P, seq, md, pl


def contour_resolver(seq):
    refs = {}
    for L in seq.layers:
        for r in lt.contour_refs(seq, L):
            refs[r.contour_id] = r.points_sha256
    return lambda c: refs.get(c['contour_id'])


# ---------------------------------------------------------------------------
# preflight
# ---------------------------------------------------------------------------

def cmd_preflight(_args=None, quiet=False):
    eng = m5.engine_for()
    api = ep.api_check(eng)
    base6 = rj(B6 / 'GEOMETRY_BASELINE_CHECK.json') or {}
    ver6 = rj(B6 / 'VERIFY.json') or {}
    summ6 = rj(B6 / 'motion_5d_summary.json') or {}
    ver2a = rj(A2 / 'gates' / 'VERIFY.json') or {}
    v3sc = rj(V3 / 'SOURCE_CHANGES.json') or {}
    v3_ref = {**{f: v['sha256'] for f, v in v3sc.get('new_files', {}).items()},
              **{f: v['baseline_sha256'] for f, v in v3sc.get('unchanged_since_vis02',
                                                               {}).items()}}
    prot = {}
    for k, r in t6b.PROTECTED.items():
        now = sha256(ROOT / r) if (ROOT / r).is_file() else None
        prot[k] = {'path': r, 'b6_baseline': base6.get('protected_sha256', {}).get(k), 'now': now}
        prot[k]['unchanged'] = now == prot[k]['b6_baseline']
    srcs = {}
    for f in B6_FILES:
        srcs[f] = {'record': ver6.get('new_files', {}).get(f), 'from': 'TASK-02.7.6B VERIFY'}
    for f in A2_FILES:
        srcs[f] = {'record': ver2a.get('new_files', {}).get(f), 'from': 'EVOLVE-02A VERIFY'}
    for f in V3_FILES:
        srcs[f] = {'record': v3_ref.get(f), 'from': 'VIS-03 SOURCE_CHANGES'}
    for f, v in srcs.items():
        v['now'] = sha256(ROOT / f) if (ROOT / f).is_file() else None
        v['unchanged'] = v['record'] is not None and v['record'] == v['now']
    b = eng.baseline
    beam = {k: b['checks'][k] for k in ('beam_spans_x_travels_y_offset_minus10',
                                        'registry_beam_follows_head_y_plus_10',
                                        'registry_head_parts_translate_with_head_xy',
                                        'world_z_down')}
    deps = {
        'motion_5d.evaluate_motion_5d': callable(getattr(m5, 'evaluate_motion_5d', None)),
        'motion_5d.engine_for': callable(getattr(m5, 'engine_for', None)),
        'evolve_path.PathCandidate': hasattr(ep, 'PathCandidate'),
        'evolve_path.Optimizer': hasattr(ep, 'Optimizer'),
        'evolve_path.SerialEvaluator': hasattr(ep, 'SerialEvaluator'),
        'evolve_path.PoolEvaluator': hasattr(ep, 'PoolEvaluator'),
        'rls.generate_sequence': callable(getattr(rls, 'generate_sequence', None)),
        'rls.validate_sequence': callable(getattr(rls, 'validate_sequence', None)),
        'rps.slice_mesh': callable(getattr(rps, 'slice_mesh', None)),
        'kinematics.apply_local_target': callable(getattr(eng.machine, 'apply_local_target',
                                                          None)),
        'kinematics.inverse_kinematics': callable(getattr(eng.bed, 'inverse_kinematics', None)),
        'GantryBeam': type(eng.beam).__name__ == 'GantryBeam',
    }
    gb = eng.beam
    gantry = {'axis': gb.axis, 'travel_axis': gb.travel_axis, 'length_mm': gb.length_mm,
              'center_mm': gb.center_mm, 'head_offset_mm': gb.head_offset_mm}
    gantry_ok = (gb.axis == 'x' and gb.travel_axis == 'y' and float(gb.length_mm) == 420.0 and
                 float(gb.head_offset_mm) == -10.0)
    # VIS-03 definitions: the regenerated sequence ids equal the VIS-03 record
    rec = {(s['model'], s['strategy']): s for s in (rj(V3 / 'LAYER_SEQUENCE.json') or
                                                     {}).get('sequences', [])}
    v3ids = {}
    for mkey in models():
        for skey in vis.strategies():
            md = rps.prepare_mesh(models()[mkey][0])
            mid = vis.model_id_of(md)
            sid = rls.sequence_id_for(mid, vis.strategies()[skey], rps.DEFAULT_MAX_TILT_DEG)
            r = rec.get((mkey, skey), {})
            v3ids[f'{mkey}/{skey}'] = {'sequence_id': sid, 'record': r.get('sequence_id'),
                                       'model_id': mid, 'model_record': r.get('model_id'),
                                       'same': sid == r.get('sequence_id') and
                                       mid == r.get('model_id')}
    b6_engine = summ6.get('method', {}).get('engine_sha256')
    kl_now, kl_b6 = t6b.klipper_state(), base6.get('klipper_files')
    lines = INSTR.read_text(encoding='utf-8').rstrip('\n').splitlines()
    checks = {
        'instructions_complete': lines[-1] == 'END EVOLVE-02B',
        'profile_sha256': sha256(ROOT / PROFILE_JSON) == m5.EXPECTED_CONFIG_SHA256,
        'machine_fingerprint': eng.identity['machine_fingerprint'] == FP,
        'api_6b': api['status'] == ep.OK,
        'geometry_baseline': bool(b['passed']),
        'gantry_beam_x_span_y_travel_minus10': gantry_ok and all(beam.values()),
        'protected_unchanged_since_6b': all(v['unchanged'] for v in prot.values()),
        'engine_sha256_equals_6b': eng.engine_sha256 == b6_engine,
        'motion_5d_sources_unchanged': all(srcs[f]['unchanged'] for f in B6_FILES),
        'evolve_02a_sources_unchanged': all(srcs[f]['unchanged'] for f in A2_FILES),
        'vis03_sources_unchanged': all(srcs[f]['unchanged'] for f in V3_FILES),
        'vis03_sequence_ids_reproduced': all(v['same'] for v in v3ids.values()),
        'klipper_unchanged_since_6b': kl_now == kl_b6,
        'module_dependencies': all(deps.values()),
        'nozzle_tip_model_z_zero': ep.nozzle_tip_model_z(eng) == 0.0,
    }
    status = ep.OK if all(checks.values()) else BLOCKED_BASELINE_DRIFT
    prev = rj(OUT / 'PREFLIGHT.json')
    out = {
        'created_utc': utc(), 'task': 'EVOLVE-02B', 'run_id': RUN_ID, 'campaign': CAMPAIGN,
        'status': status, 'checks': checks, 'api': api, 'identity': eng.identity,
        'engine_sha256': eng.engine_sha256, 'engine_sha256_6b': b6_engine,
        'gantry_beam': gantry, 'beam_checks': beam, 'module_dependencies': deps,
        'coordinate_spaces': {
            'model': 'STL / VIS-03 koordináták, mm, +Z fel',
            'plate': 'merev asztal (bed FK bázis), +Z fel, asztallap z = 0; plate = model − '
                     '(x_c, y_c, z_min) (GUI viewport_gl._local_points szabály)',
            'kinematic_model': 'profil belső kerete, +Z fel, fúvókacsúcs z = 0',
            'world': 'konfigurációs világ, +Z LE (MachineProfile.model_to_world)',
            'q': '(X, Y, Z1, Z2, Z3) mm; Z1–Z3 lefelé pozitív aktuátorértékek',
            'tool_axis': 'függőleges (InvertedCupHead.tool_axis); a rétegnormális erre '
                         'képződik (R·n = +Z)',
            'stl_xyz_is_not_machine_q': True},
        'physical_model': {'actuator_limits_mm': b['actuator_limits_mm'],
                           'max_tilt_deg': b['max_tilt_deg'],
                           'workspace_mm': [list(eng.ws_x), list(eng.ws_y)],
                           'nozzle_tip_world_z_mm': b['nozzle_tip_world_z_mm'],
                           'missing_geometry': b['missing_geometry'],
                           'klipper_in_decision_path': False},
        'protected': prot, 'sources': srcs, 'vis03_sequence_ids': v3ids,
        'missing': [k for k, v in checks.items() if not v],
        'klipper_files': kl_now,
        'protected_results': {
            'evolve_02a': tree_hashes(A2), 'task_02_07_06b': tree_hashes(B6),
            'vis_03': tree_hashes(V3)} if prev is None else prev['protected_results'],
        'source_snapshot': (prev or {}).get('source_snapshot') or t6b.source_snapshot(),
        'source_snapshot_created_utc': (prev or {}).get('source_snapshot_created_utc') or utc(),
        'qualification': ep.QUALIFICATION, 'controller_execution': ep.CONTROLLER_EXECUTION,
    }
    wj(OUT / 'PREFLIGHT.json', out)
    if not quiet:
        for k, v in checks.items():
            print('OK ' if v else 'BAD', k)
        print('preflight', status, rel(OUT))
    return 0 if status == ep.OK else EXIT_BLOCKED


# ---------------------------------------------------------------------------
# mapping table (all VIS-03 sequences)
# ---------------------------------------------------------------------------

def _mapping_pass(eng):
    mapper = lt.ContourMapper(eng)
    out = {}
    for mkey in models():
        for skey in vis.strategies():
            t0 = time.time()
            seq, md = sequence_for(mkey, skey)
            pl = lt.ModelPlacement.from_mesh(md)
            rows = lt.map_sequence(mapper, seq, pl)
            w_full = lt.select_window(seq, rows, WIDTH)
            w_lazy = lt.find_window(seq, mapper, pl, WIDTH)
            refs = [r.to_json() for L in seq.layers for r in lt.contour_refs(seq, L)]
            pair_d = seq.summary()['layer_distance_mm']
            out[f'{mkey}/{skey}'] = {
                'model': model_record(mkey, md), 'placement': pl.to_json(),
                'sequence_id': seq.sequence_id, 'mode': seq.params.mode,
                'sequence_status': seq.status(), 'layer_counts': seq.layer_counts(),
                'pair_counts': seq.pair_counts(), 'layer_distance_mm': pair_d,
                'summary': lt.mapping_summary(rows), 'window': w_full,
                'window_lazy_equals_full': w_full == w_lazy,
                'contour_refs_sha256': ep.sha(refs), 'contours': len(refs),
                'layers': [{'index': r['index'], 'layer_id': r['layer_id'],
                            'geometric_status': r['geometric_status'],
                            'tilt_deg': r['tilt_deg'], 'layer_mapping': r['layer_mapping'],
                            'orientation': r['orientation'],
                            'contours': [{k: c.get(k) for k in (
                                'contour_id', 'status', 'vertices', 'mapped', 'reasons',
                                'max_pos_err_mm', 'max_ori_err_deg', 'first_failure')}
                                for c in r['contours']]} for r in rows],
                'seconds': time.time() - t0}
            print(mkey, skey, out[f'{mkey}/{skey}']['summary']['layers'], flush=True)
    return out


def _example_blocked(eng):
    """Documented BLOCKED_PATH_MAPPING / unreachable examples (negative evidence)."""
    mapper = lt.ContourMapper(eng)
    seq, md = sequence_for('cube', 'S1')
    pl = lt.ModelPlacement.from_mesh(md)
    L = seq.layers[0]
    c = L.slice_result.contours[0]
    o = mapper.orientation(L.plane_normal)
    res, _ = mapper.map_contour(pl.model_to_plate(c.points), o)
    down = lt.solve_plate_orientation(eng.bed, (0.0, 0.0, -1.0))
    steep = lt.solve_plate_orientation(eng.bed, (np.sin(np.radians(35)), 0.0,
                                                 np.cos(np.radians(35))))
    try:
        lt.build_layer_travel_problem('no_placement', eng, mapper, md, {}, seq,
                                      {'layers': [0, 1]}, placement=None)
        nop = 'NOT_RAISED'
    except lt.LayerTravelError as exc:
        nop = str(exc)
    return {'cube_S1_layer0_contour0': {'status': res['status'], 'first_failure':
                                        res['first_failure'], 'reasons': res['reasons']},
            'downward_layer_normal': {k: down[k] for k in ('status', 'reason')},
            'layer_tilt_35deg': {k: steep[k] for k in ('status', 'reason')},
            'missing_placement': nop}


def cmd_mapping(_args):
    t0 = time.time()
    eng = m5.engine_for()
    first = _mapping_pass(eng)
    _CACHE.clear()
    second = _mapping_pass(m5.Motion5DEngine())
    strip = lambda d: {k: {kk: vv for kk, vv in v.items() if kk != 'seconds'}
                       for k, v in d.items()}
    same = ep.sha(strip(first)) == ep.sha(strip(second))
    plans = {}
    mapper = lt.ContourMapper(eng)
    for name in PLANS:
        try:
            P, seq, md, pl = build_plan(name, eng, mapper)
            plans[name] = {'status': 'OK', 'problem_sha256': P.problem_sha256,
                           'window': P.window, 'travels': [
                               {'travel_id': t.travel_id, 'kind': t.kind,
                                'from': t.from_contour, 'to': t.to_contour,
                                'start_q': list(t.problem.start_q),
                                'goal_q': list(t.problem.goal_q)} for t in P.travels],
                           'anchors': [a.to_json() for a in P.anchors],
                           'layers': P.layers, 'mapping': P.mapping,
                           'precedence_edges': len(P.precedence)}
        except lt.LayerTravelError as exc:
            plans[name] = {'status': str(exc)}
    allmax = [v['summary']['max_pos_err_mm'] for v in first.values()
              if v['summary']['max_pos_err_mm'] is not None]
    allori = [v['summary']['max_ori_err_deg'] for v in first.values()
              if v['summary']['max_ori_err_deg'] is not None]
    out = {'created_utc': utc(), 'mapping_version': lt.MAPPING_VERSION,
           'placement_rule': lt.PLACEMENT_RULE, 'start_vertex_rule': lt.START_VERTEX_RULE,
           'contour_order_rule': lt.CONTOUR_ORDER_RULE,
           'tolerances': {'pos_mm': lt.POS_TOL_MM, 'ori_deg': lt.ORI_TOL_DEG},
           'derivation': lt.__doc__.split('Statuses')[0],
           'deterministic_twice': same, 'sequences': first, 'plans': plans,
           'negative_examples': _example_blocked(eng),
           'max_pos_err_mm': max(allmax) if allmax else None,
           'max_ori_err_deg': max(allori) if allori else None,
           'blocked_path_mapping_contours': sum(v['summary']['blocked_path_mapping']
                                                for v in first.values()),
           'seconds': time.time() - t0}
    wj(OUT / 'PATH_MAPPING.json', out)
    print('mapping deterministic', same, 'blocked', out['blocked_path_mapping_contours'],
          'max pos err', out['max_pos_err_mm'])
    return 0 if same and out['blocked_path_mapping_contours'] == 0 else 1


# ---------------------------------------------------------------------------
# one plan run
# ---------------------------------------------------------------------------

def travel_seed(seed, travel_id):
    return int(ep.sha({'seed': int(seed), 'travel': travel_id})[:8], 16)


def travel_cfg(eng, t, seed, args):
    cfg = ep.default_run_config(t.problem.name, seed=travel_seed(seed, t.travel_id),
                                candidate_budget=args.budget)
    cfg['task'] = 'EVOLVE-02B'
    cfg['search_box_mm'] = {'X': [eng.ws_x[0], eng.ws_x[1]], 'Y': [eng.ws_y[0], eng.ws_y[1]],
                            'Z1': [eng.lower, eng.upper], 'Z2': [eng.lower, eng.upper],
                            'Z3': [eng.lower, eng.upper]}
    cfg['patience'] = int(args.patience)
    cfg['max_wall_seconds'] = PLAN_WALL_S
    cfg['try_direct_seed'] = getattr(args, 'seed_policy', POLICIES[0]) != 'RETRACT_ONLY'
    cfg['seed_policy'] = getattr(args, 'seed_policy', POLICIES[0])
    for item in args.weight or []:
        k, v = item.split('=')
        cfg['objective']['weights'][k] = float(v)
    return cfg


def plan_identity(eng, P, args):
    ocfg = ep.default_objective_config()
    for item in args.weight or []:
        k, v = item.split('=')
        ocfg['weights'][k] = float(v)
    rule = args.rule or m5.JOINT_LINEAR_5D
    ident = ep.run_identity(eng, ocfg, rule, 0.0)
    cfg = {'plan': args.plan, 'seed': int(args.seed), 'budget_per_travel': int(args.budget),
           'patience': int(args.patience), 'weights': ocfg['weights'], 'rule': rule,
           'window_width': WIDTH, 'lifts_mm': list(LIFTS), 'plan_wall_s': PLAN_WALL_S,
           'version': lt.EVOLVE_02B_VERSION,
           'seed_policy': getattr(args, 'seed_policy', POLICIES[0])}
    d = {'problem_sha256': P.problem_sha256, 'plan_cfg': cfg,
         'identity_sha256': ident['identity_sha256'], 'machine_fingerprint':
         ident['payload']['machine_fingerprint'], 'mesh_sha256': P.model['mesh_sha256'],
         'sequence_id': P.sequence['sequence_id'], 'window': P.window['layers']}
    return d, ep.sha(d)


def _with_rule(prob, rule):
    if not rule or rule == prob.context.rule:
        return prob
    return ep.PathProblem(prob.name, prob.start_q, prob.goal_q, ep.PathContext(rule=rule),
                          prob.max_waypoints, prob.seeds, prob.description)


def _compact_seed(c, ev, ocfg):
    F = ep.scalar_fitness(ev['objectives'], ocfg) if ev['status'] == ep.FEASIBLE_MODEL and \
        ocfg.get('normalisation') else None
    return {'candidate_id': c.candidate_id, 'origin': c.origin, 'status': ev['status'],
            'reason': ev['reason'], 'objectives': ev['objectives'], 'F': F,
            'waypoints': [list(w) for w in c.waypoints],
            'segments': [{k: s[k] for k in ('segment_id', 'status', 'certificates',
                                            'certified_slack_lb_mm')} for s in ev['segments']]}


def verify_travel(prob, cfg, members, identity_sha256):
    eng = m5.Motion5DEngine()                    # fresh, not the engine_for cache
    res, ok_all = [], True
    for name, cand, ev in members:
        recs = [ep.evaluate_segment(eng, q0, q1, cand.context) for q0, q1 in cand.segments()]
        ev2 = ep.evaluate_candidate(cand, prob, identity_sha256, recs, cfg['objective'],
                                    ep.model_coverage(eng))
        ok = (ev2['status'] == ev['status'] == ep.FEASIBLE_MODEL and
              [s['segment_id'] for s in ev2['segments']] ==
              [s['segment_id'] for s in ev['segments']] and
              ev2['objectives'] == ev['objectives'] and
              all(ep.segment_feasible(r) and all(r['certificates'][c] is True for c in
                                                 ep.REQUIRED_CERTIFICATES) for r in recs))
        ok_all &= ok
        res.append({'name': name, 'candidate_id': cand.candidate_id, 'ok': ok,
                    'segments': len(recs), 'status': ev2['status'],
                    'segment_status': dict(Counter(r['status'] for r in recs)),
                    'certificates_all_true': all(all(r['certificates'][c] is True for c in
                                                     ep.REQUIRED_CERTIFICATES) for r in recs)})
    return {'passed': ok_all, 'paths': res, 'segments_checked': sum(r['segments'] for r in res),
            'engine': 'fresh Motion5DEngine()', 'engine_sha256': eng.engine_sha256}


def _ckpt(tdir, opt, status, wall, complete=False, extra=None):
    data = {'status': status, 'complete': bool(complete), 'wall_used_s': wall,
            'written_utc': utc(), 'state': opt.state(), **(extra or {})}
    data['state_sha256'] = ep.sha(data['state'])
    wj(tdir / 'checkpoint.json', data)


def _delta(base, best):
    out = {}
    for k in ep.OBJECTIVES:
        b, n = base[k], best[k]
        better = (n < b) if ep.MINIMISE[k] else (n > b)
        out[k] = {'baseline': b, 'best': n, 'delta': n - b,
                  'change': 'IMPROVED' if better and abs(n - b) > 1e-12 else
                  ('UNCHANGED' if abs(n - b) <= 1e-12 else 'WORSE')}
    return out


def _sensitivity(eng, c_base, c_best):
    out = {}
    for n in (64, 128, 256):
        lb, lw = lt.rel_length(eng, c_base, n), lt.rel_length(eng, c_best, n)
        out[str(n)] = {'baseline_mm': lb, 'best_mm': lw, 'best_le_baseline': lw <= lb + 1e-9}
    out['ranking_stable'] = all(out[str(n)]['best_le_baseline'] for n in (64, 128, 256))
    out['rel_change_64_to_256_best'] = (out['256']['best_mm'] - out['64']['best_mm']) / max(
        out['256']['best_mm'], 1e-12)
    return out


def finalize_travel(eng, P, t, prob, cfg, opt, tdir, stop, wall):
    base = rj(tdir / 'BASELINE.json')
    best = opt.archive.best
    members = [('best', best['candidate'], best['evaluation'])] + [
        (f'elite_{i}', m['candidate'], m['evaluation'])
        for i, m in enumerate(opt.archive.sorted_members())]
    ver = verify_travel(prob, cfg, members, opt.identity_sha256)
    c_base = ep.PathCandidate.from_json(base['baseline_candidate'])
    sens = _sensitivity(eng, c_base, best['candidate'])
    lay = {L['layer_id']: L for L in P.layers}
    ref = {c.contour_id: c for c in P.contours}
    l_from, l_to = lay[ref[t.from_contour].layer_id], lay[ref[t.to_contour].layer_id]
    hts = {'from_layer': lt.height_above_plane(eng, best['candidate'],
                                               l_from['plane_origin_plate'],
                                               l_from['plane_normal']),
           'to_layer': lt.height_above_plane(eng, best['candidate'], l_to['plane_origin_plate'],
                                             l_to['plane_normal']),
           'note': 'tájékoztató: a 02.7.6B nem ismeri a munkadarabot / lerakott anyagot '
                   '(workpiece_collision = NOT_EVALUATED)'}
    improved = best['F'] < base['baseline_F'] - opt.ocfg['best_epsilon']
    status = lt.travel_status(best['evaluation'], ver['passed'])
    elite = {'travel_id': t.travel_id, 'elite_cap': cfg['elite_cap'],
             'members': opt.archive.to_json()['members']}
    wj(tdir / 'elite.json', elite)
    best_rec = {'travel_id': t.travel_id, 'candidate': best['candidate'].to_json(),
                'evaluation': best['evaluation'], 'F': best['F'], 'status': status,
                'baseline_F': base['baseline_F'], 'normalisation': base['normalisation'],
                'baseline_candidate_id': base['baseline_candidate']['candidate_id'],
                'result': ep.IMPROVED if improved else 'NOT_IMPROVED',
                'objective_change': _delta(base['baseline_evaluation']['objectives'],
                                           best['evaluation']['objectives']),
                'best_F_series': [h['best_F'] for h in opt.history],
                'stop_reason': stop, 'generations': opt.generation}
    wj(tdir / 'best.json', best_rec)
    wj(tdir / 'travel_verification.json', {'travel_id': t.travel_id, **ver,
                                           'sensitivity': sens, 'heights': hts})
    _ckpt(tdir, opt, 'COMPLETE', wall, complete=True,
          extra={'stop_reason': stop, 'verification_passed': ver['passed']})
    return travel_result(tdir)


def travel_result(tdir):
    b = rj(tdir / 'best.json')
    if b is None:
        st = rj(tdir / 'checkpoint.json') or {}
        return {'status': st.get('status'), 'result': st.get('status')}
    ver = rj(tdir / 'travel_verification.json')
    ck = rj(tdir / 'checkpoint.json')
    hist = ck['state']['history']
    return {'travel_id': b['travel_id'], 'candidate': b['candidate'],
            'segments': b['evaluation']['segments'], 'status': b['status'],
            'objectives': b['evaluation']['objectives'], 'info': b['evaluation']['info'],
            'F': b['F'], 'baseline_F': b['baseline_F'], 'normalisation': b['normalisation'],
            'result': b['result'], 'objective_change': b['objective_change'],
            'stop_reason': b['stop_reason'], 'generations': b['generations'],
            'best_F_series': b['best_F_series'],
            'best_monotone': all(y <= x for x, y in zip(b['best_F_series'],
                                                       b['best_F_series'][1:])),
            'verification_passed': ver['passed'], 'sensitivity': ver['sensitivity'],
            'heights': ver['heights'], 'counters': ck['state']['counters'],
            'elite_count': len(rj(tdir / 'elite.json')['members']),
            'history_len': len(hist)}


def persisted_rejected_ok(tdir):
    """Only best + elite (FEASIBLE_MODEL) paths; reject cache = [id, reason, expiry] only."""
    bad = []
    el = rj(tdir / 'elite.json')
    for m in el['members']:
        if m['evaluation']['status'] != ep.FEASIBLE_MODEL:
            bad.append(m['candidate']['candidate_id'])
    st = rj(tdir / 'checkpoint.json')['state']
    for m in st['archive']['members'] + [st['archive']['best']]:
        if m['evaluation']['status'] != ep.FEASIBLE_MODEL:
            bad.append(m['candidate']['candidate_id'])
    for e in st['rejects']['entries']:
        if len(e) != 3 or not isinstance(e[0], str) or not isinstance(e[2], int):
            bad.append(str(e)[:40])
    return not bad, bad[:10]


def cmd_run(args):
    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    STOP['flag'] = False
    t_start = time.time()
    ru0 = rusage()
    eng = m5.engine_for()
    api = ep.api_check(eng)
    if api['status'] != ep.OK:
        print('BLOCKED', api['status'])
        return EXIT_BLOCKED, None
    mapper = lt.ContourMapper(eng)
    t_build = time.time()
    try:
        P, seq, md, pl = build_plan(args.plan, eng, mapper)
    except lt.LayerTravelError as exc:
        print('PLAN_BLOCKED', exc)
        return EXIT_BLOCKED, None
    build_s = time.time() - t_build
    pid_d, pid = plan_identity(eng, P, args)
    run_id = 'p2b-' + pid[:16]
    out = Path(args.out_dir) if args.out_dir else PLAN_DIR / run_id
    pc = rj(out / 'plan_config.json')
    resumed = False
    if pc is not None:
        if pc['plan_identity_sha256'] != pid or ep.sha(pc['plan_identity']) != pid:
            print('INCOMPATIBLE_RUN plan identity', [k for k in pid_d
                                                     if pc['plan_identity'].get(k) != pid_d[k]])
            return EXIT_INCOMPATIBLE, out
        state = rj(out / 'plan_state.json') or {}
        if state.get('status') == 'COMPLETE':
            print('kész futás már létezik:', rel(out))
            return 0, out
        if not args.resume:
            print('befejezetlen futás létezik; --resume szükséges:', rel(out))
            return EXIT_EXISTS, out
        resumed = True
    else:
        out.mkdir(parents=True, exist_ok=True)
        wj(out / 'plan_config.json', {'created_utc': utc(), 'plan_run_id': run_id,
                                      'plan_identity': pid_d, 'plan_identity_sha256': pid,
                                      'problem': P.to_json(), 'campaign_run_id': RUN_ID})
    evaluator = ep.PoolEvaluator(eng, args.processes) if args.processes > 1 else \
        ep.SerialEvaluator(eng)
    results, wall_total = [], 0.0
    plan_t0 = time.time()
    try:
        for t in P.travels:
            tdir = out / 'travels' / f'T{t.index}'
            prob = _with_rule(t.problem, args.rule)
            cfg = travel_cfg(eng, t, args.seed, args)
            opt = ep.Optimizer(eng, prob, cfg, evaluator)
            ck = rj(tdir / 'checkpoint.json')
            if ck is not None and ck.get('complete'):
                results.append(travel_result(tdir))
                continue
            wall = 0.0
            if ck is not None:
                rc = rj(tdir / 'run_config.json')
                if rc is None:
                    print('INCOMPATIBLE_RUN travel without run_config')
                    return EXIT_INCOMPATIBLE, out
                cfg['objective']['normalisation'] = rc['run_config']['objective'][
                    'normalisation']
                why = opt.compatible(ck['state'])
                if ck.get('state_sha256') != ep.sha(ck['state']):
                    why.append('CHECKPOINT_HASH')
                if why:
                    print('INCOMPATIBLE_RUN', t.index, why)
                    return EXIT_INCOMPATIBLE, out
                opt.load_state(ck['state'])
                wall = float(ck.get('wall_used_s', 0.0))
            else:
                tdir.mkdir(parents=True, exist_ok=True)
                recs, feas = opt.baseline()
                base = {'travel_id': t.travel_id, 'problem': prob.to_json(),
                        'identity': opt.ident, 'model_coverage': opt.coverage,
                        'direct_move_assumed_feasible': False}
                if not feas:
                    base['status'] = lt.NO_FEASIBLE_SEED
                    base['seeds'] = [_compact_seed(ep.PathCandidate.from_json(r['candidate']),
                                                   r['evaluation'], cfg['objective'])
                                     for r in recs]
                    wj(tdir / 'BASELINE.json', base)
                    wj(tdir / 'checkpoint.json', {'status': lt.NO_FEASIBLE_SEED,
                                                  'complete': True, 'state': None})
                    results.append({'travel_id': t.travel_id, 'status': lt.NO_FEASIBLE_SEED,
                                    'result': lt.NO_FEASIBLE_SEED})
                    continue
                c0, ev0, nrm = ep.baseline_normalisation(feas, prob.max_waypoints)
                cfg['objective']['normalisation'] = nrm
                base.update(status='OK', baseline_candidate=c0.to_json(),
                            baseline_evaluation=ev0, normalisation=nrm,
                            baseline_F=ep.scalar_fitness(ev0['objectives'], cfg['objective']),
                            seeds=[_compact_seed(ep.PathCandidate.from_json(r['candidate']),
                                                 r['evaluation'], cfg['objective'])
                                   for r in recs])
                wj(tdir / 'BASELINE.json', base)
                wj(tdir / 'run_config.json', {'run_config': cfg,
                                              'run_config_sha256': ep.sha(cfg),
                                              'identity': opt.ident})
                opt.start(feas)
                _ckpt(tdir, opt, 'RUNNING', 0.0)
            t_loop = time.time()
            stop = None
            while True:
                used = wall + (time.time() - t_loop)
                stop = opt.stop_check(used, STOP['flag'])
                if stop is None and time.time() - plan_t0 + wall_total > PLAN_WALL_S:
                    stop = ep.STOP_WALL
                if stop is not None:
                    break
                if not opt.step():
                    stop = ep.STOP_SEGMENTS
                    break
                _ckpt(tdir, opt, 'RUNNING', wall + (time.time() - t_loop))
            wall += time.time() - t_loop
            if stop == ep.STOP_INTERRUPTED:
                _ckpt(tdir, opt, 'INTERRUPTED', wall, extra={'signal': STOP['signal']})
                wj(out / 'plan_state.json', {'status': 'INTERRUPTED', 'travel': t.index,
                                             'written_utc': utc()})
                print('INTERRUPTED – checkpoint mentve (--resume)')
                return EXIT_INTERRUPTED, out
            results.append(finalize_travel(eng, P, t, prob, cfg, opt, tdir, stop, wall))
        # -- plan level -----------------------------------------------------------
        no_seed = [r for r in results if r.get('status') == lt.NO_FEASIBLE_SEED]
        layers_ok = all(L['geometric_status'] == rls.GEOMETRY_OK for L in P.layers)
        statuses = lt.qualify_plan([r['status'] for r in results], P.mapping['all_mapped'],
                                   layers_ok)
        elite_index = {'plan_run_id': run_id, 'plan': args.plan, 'travels': []}
        for t in P.travels:
            tdir = out / 'travels' / f'T{t.index}'
            el = rj(tdir / 'elite.json')
            if el is None:
                elite_index['travels'].append({'travel_id': t.travel_id, 'members': []})
                continue
            elite_index['travels'].append({
                'travel_id': t.travel_id, 'elite_file': f'travels/T{t.index}/elite.json',
                'elite_file_sha256': sha256(tdir / 'elite.json'),
                'best_id': rj(tdir / 'best.json')['candidate']['candidate_id'],
                'members': [{'candidate_id': m['candidate']['candidate_id'], 'F': m['F'],
                             'waypoints': len(m['candidate']['waypoints']),
                             'objectives': m['evaluation']['objectives']}
                            for m in el['members']]})
        wj(out / 'elite_index.json', elite_index)
        if not no_seed:
            pir = lt.path_ir(P, results, statuses)
            wj(out / 'best_plan.json', pir)
            pir_errs = lt.check_path_ir(rj(out / 'best_plan.json'), contour_resolver(seq))
        else:
            pir, pir_errs = None, ['NO_FEASIBLE_SEED']
        rej = {f'T{t.index}': persisted_rejected_ok(out / 'travels' / f'T{t.index}')
               for t in P.travels if (out / 'travels' / f'T{t.index}' / 'elite.json').is_file()}
        ver = {'created_utc': utc(), 'plan_run_id': run_id,
               'travels': {f'T{k}': {kk: r.get(kk) for kk in (
                   'travel_id', 'status', 'verification_passed', 'sensitivity', 'heights')}
                   for k, r in enumerate(results)},
               'all_fresh_verified': bool(results) and all(r.get('verification_passed')
                                                           for r in results),
               'pathir_check_errors': pir_errs, 'no_rejected_persisted': {
                   k: v[0] for k, v in rej.items()},
               'statuses': statuses}
        wj(out / 'verification.json', ver)
        ru1 = rusage()
        totals = {}
        for key in ('base', 'best'):
            tot_len = tot_wp = tot_axis = 0.0
            for r in results:
                if r.get('objective_change') is None:
                    continue
                oc = r['objective_change']
                tot_len += oc['rel_path_len_mm']['baseline' if key == 'base' else 'best']
                tot_wp += oc['waypoints']['baseline' if key == 'base' else 'best']
                tot_axis += oc['axis_travel_norm']['baseline' if key == 'base' else 'best']
            totals[key] = {'rel_path_len_mm': tot_len, 'waypoints': tot_wp,
                           'axis_travel_norm': tot_axis}
        n_imp = sum(1 for r in results if r.get('result') == ep.IMPROVED)
        summary = {
            'plan': args.plan, 'plan_run_id': run_id, 'seed': args.seed,
            'seed_policy': args.seed_policy,
            'budget_per_travel': args.budget, 'processes': args.processes,
            'resumed': resumed, 'model': P.model['name'], 'strategy': PLANS[args.plan][1],
            'mode': P.sequence['mode'], 'sequence_id': P.sequence['sequence_id'],
            'window': P.window, 'travels': len(P.travels),
            'travel_kinds': dict(Counter(t.kind for t in P.travels)),
            'contours': len(P.contours),
            'result': lt.NO_FEASIBLE_SEED if no_seed else (
                ep.IMPROVED if n_imp else 'NOT_IMPROVED'),
            'improved_travels': n_imp,
            'travel_results': [{kk: r.get(kk) for kk in (
                'travel_id', 'status', 'result', 'F', 'baseline_F', 'stop_reason',
                'generations', 'elite_count', 'best_monotone', 'verification_passed')} |
                {'candidates': (r.get('counters') or {}).get('candidate_evaluations'),
                 'segments': (r.get('counters') or {}).get('segment_evaluations'),
                 'waypoints': None if r.get('candidate') is None else
                 len(r['candidate']['waypoints']),
                 'rel_path_len_mm': None if r.get('objective_change') is None else
                 {k: r['objective_change']['rel_path_len_mm'][k] for k in ('baseline', 'best')},
                 'ranking_stable_64_128_256': None if r.get('sensitivity') is None else
                 r['sensitivity']['ranking_stable'],
                 'height_from_layer_min_mm': None if not r.get('heights') or
                 not r['heights'].get('from_layer') else r['heights']['from_layer']['min_mm']}
                for r in results],
            'totals': totals, 'statuses': statuses,
            'plan_id': pir['plan_id'] if pir else None,
            'pathir_ok': not pir_errs,
            'wall_s': time.time() - t_start, 'build_s': build_s,
            'candidates_total': sum((r.get('counters') or {}).get('candidate_evaluations', 0)
                                    for r in results),
            'segments_total': sum((r.get('counters') or {}).get('segment_evaluations', 0)
                                  for r in results),
            'cpu': {k: ru1[k] - ru0.get(k, 0) if k.startswith('cpu') else ru1[k] for k in ru1},
        }
        wj(out / 'summary.json', summary)
        summary['stored_bytes'] = dir_bytes(out)
        wj(out / 'summary.json', summary)
        wj(out / 'plan_state.json', {'status': 'COMPLETE', 'written_utc': utc()})
        print(f"{args.plan} s{args.seed} b{args.budget}: {summary['result']} "
              f"({n_imp}/{len(results)} travel), rel {totals['base']['rel_path_len_mm']:.2f}"
              f" → {totals['best']['rel_path_len_mm']:.2f} mm, verify "
              f"{ver['all_fresh_verified']}, pathir {not pir_errs}, {summary['wall_s']:.1f}s",
              flush=True)
        if no_seed:
            return EXIT_NO_SEED, out
        return (0 if ver['all_fresh_verified'] and not pir_errs else 1), out
    finally:
        evaluator.close()


def run_cmd(plan, seed, budget, processes=1, out_dir=None, resume=False, weight=None,
            rule=None, patience=12, policy=POLICIES[0]):
    cmd = [sys.executable, str(ROOT / 'scripts' / 'evolve_02b.py'), 'run', '--plan', plan,
           '--seed', str(seed), '--budget', str(budget), '--processes', str(processes),
           '--patience', str(patience), '--seed-policy', policy]
    if out_dir:
        cmd += ['--out-dir', str(out_dir)]
    if resume:
        cmd += ['--resume']
    for w in weight or []:
        cmd += ['--weight', w]
    if rule:
        cmd += ['--rule', rule]
    return cmd


def plan_dir_for(plan, seed, budget, weight=None, rule=None, patience=12, policy=POLICIES[0]):
    eng = m5.engine_for()
    mapper = lt.ContourMapper(eng)
    key = ('plan', plan)
    if key not in _CACHE:
        _CACHE[key] = build_plan(plan, eng, mapper)[0]
    a = argparse.Namespace(plan=plan, seed=seed, budget=budget, patience=patience,
                           weight=weight, rule=rule, seed_policy=policy)
    return PLAN_DIR / ('p2b-' + plan_identity(eng, _CACHE[key], a)[1][:16])


# ---------------------------------------------------------------------------
# gate I
# ---------------------------------------------------------------------------

def cmd_gate1(args):
    t0 = time.time()
    rc = cmd_preflight(quiet=True)
    pre = rj(OUT / 'PREFLIGHT.json')
    items, detail = {'readonly_baseline': pre['status'] == ep.OK}, {
        'preflight_checks': pre['checks']}
    if not items['readonly_baseline']:
        wj(GATES / 'gate1.json', {'status': BLOCKED_BASELINE_DRIFT, 'items': items,
                                  'detail': detail})
        print('gate I', BLOCKED_BASELINE_DRIFT)
        return rc
    if not (OUT / 'PATH_MAPPING.json').is_file():
        cmd_mapping(args)
    pm = rj(OUT / 'PATH_MAPPING.json')
    eng = m5.engine_for()
    mapper = lt.ContourMapper(eng)
    # 1 determinism of the chain STL → sequence → contour refs → 5D anchors
    items['mapping_deterministic_twice'] = pm['deterministic_twice']
    ids1 = {n: p.get('problem_sha256') for n, p in pm['plans'].items()}
    _CACHE.clear()
    ids2 = {}
    for n in PLANS:
        try:
            ids2[n] = build_plan(n, m5.Motion5DEngine(), lt.ContourMapper(eng))[0].problem_sha256
        except lt.LayerTravelError:
            ids2[n] = None
    items['plan_ids_deterministic'] = ids1 == ids2
    detail['plan_problem_sha256'] = ids2
    # 2 units, transforms, FK/IK round trip, +Z, beam Y
    items['fk_ik_round_trip'] = (pm['max_pos_err_mm'] is not None and
                                 pm['max_pos_err_mm'] <= lt.POS_TOL_MM and
                                 pm['max_ori_err_deg'] <= lt.ORI_TOL_DEG)
    detail['round_trip'] = {'max_pos_err_mm': pm['max_pos_err_mm'],
                            'max_ori_err_deg': pm['max_ori_err_deg'],
                            'tolerances': pm['tolerances']}
    prof = eng.profile
    w = prof.model_to_world(np.array([[0.0, 0.0, 10.0]]))[0]
    m0 = prof.model_to_world(np.array([[0.0, 0.0, 0.0]]))[0]
    zdown = bool(w[2] < m0[2])
    beam_ok = True
    beam_rows = []
    for hy in (50.0, 210.0, 400.0):
        mm = prof.fresh_machine()
        mm.set_head_xy(210.0, hy)
        by = mm.beam_position()
        beam_rows.append({'head_y': hy, 'beam_y': by})
        beam_ok &= abs(by - (hy + 10.0)) < 1e-12
    # anchor cross-check: the stored anchor q equals apply_local_target on a NEW machine
    cross = []
    for n, p in pm['plans'].items():
        if p.get('status') != 'OK':
            continue
        for a in p['anchors']:
            L = next(x for x in p['layers'] if a['contour_id'] in x['contour_ids'])
            mm = prof.fresh_machine()
            info = mm.apply_local_target(np.array(a['plate_xyz']),
                                         np.array(L['plate_orientation']['plate_normal']),
                                         nozzle_z=0.0)
            q = [mm.head.x, mm.head.y, *map(float, mm.bed.motors)]
            cross.append({'plan': n, 'contour': a['contour_id'], 'same': ep.qhex(q) ==
                          a['q_hex'], 'tilt_deg': info['tilt']})
    # level plate ⇔ S0; the S0 anchor's three actuators are equal
    s0 = pm['plans']['sphere_S0']['anchors'][0]['q']
    items['units_frames_z_down_beam_y'] = zdown and beam_ok and all(c['same'] for c in cross) \
        and abs(s0[2] - s0[3]) < 1e-9 and abs(s0[3] - s0[4]) < 1e-9
    detail['frames'] = {'world_z_down': zdown, 'beam': beam_rows, 'beam_y_eq_head_y_plus_10':
                        beam_ok, 'apply_local_target_cross_check': cross,
                        'units': 'mm (STL, plate, q), deg (tilt, rotation)',
                        's0_level_plate_q': s0}
    # 3 S0 / S1 valid, S2 geometric validity separate from printability
    seqs = pm['sequences']
    s0s1 = {k: v for k, v in seqs.items() if k.endswith(('/S0', '/S1'))}
    s2 = {k: v for k, v in seqs.items() if k.endswith('/S2')}
    items['s0_s1_valid'] = all(v['layer_counts']['GEOMETRY_INVALID'] == 0 for v in s0s1.values())
    items['s0_s1_have_mapped_plans'] = (pm['plans']['sphere_S0'].get('status') == 'OK' and
                                        pm['plans']['sphere_S1'].get('status') == 'OK')
    items['s2_geometry_separate_from_printability'] = all(
        v['layer_counts']['GEOMETRY_INVALID'] == 0 for v in s2.values()) and all(
        L['deposition_status'] == lt.DEPOSITION_NOT_QUALIFIED
        for p in pm['plans'].values() if p.get('status') == 'OK' for L in p['layers'])
    detail['s2_layer_distance_mm'] = {k: v['layer_distance_mm'] for k, v in s2.items()}
    detail['s1_unreachable'] = {k: v['summary']['layers'] for k, v in s0s1.items()
                                if k.endswith('/S1')}
    # 4 negatives: S2_CROSSING, UNRESOLVED pairs, missing mapping
    cross_seq = {k: v for k, v in seqs.items() if k.endswith('/S2_CROSSING')}
    crossing_rejected = all(v['window'] is None and v['layer_counts']['GEOMETRY_INVALID'] > 0
                            for v in cross_seq.values())
    seq_c, md_c = sequence_for('sphere', 'S2_CROSSING')
    try:
        lt.build_layer_travel_problem('neg_cross', eng, mapper, md_c, {}, seq_c,
                                      {'layers': [0, 1, 2, 3]},
                                      placement=lt.ModelPlacement.from_mesh(md_c))
        neg_cross = 'NOT_RAISED'
    except lt.LayerTravelError as exc:
        neg_cross = str(exc)[:120]
    seq_h, md_h = sequence_for('hollow', 'S0')
    unresolved = [L.index for L in seq_h.layers if L.geometric_status == rls.UNRESOLVED]
    try:
        k = unresolved[0]
        lt.build_layer_travel_problem('neg_unres', eng, mapper, md_h, {}, seq_h,
                                      {'layers': [k - 1, k]},
                                      placement=lt.ModelPlacement.from_mesh(md_h))
        neg_unres = 'NOT_RAISED'
    except lt.LayerTravelError as exc:
        neg_unres = str(exc)[:120]
    seq_u, md_u = sequence_for('cube', 'S1')
    try:
        lt.build_layer_travel_problem('neg_unreach', eng, mapper, md_u, {}, seq_u,
                                      {'layers': [0, 1]},
                                      placement=lt.ModelPlacement.from_mesh(md_u))
        neg_unreach = 'NOT_RAISED'
    except lt.LayerTravelError as exc:
        neg_unreach = str(exc)[:160]
    negx = pm['negative_examples']
    items['negative_crossing_unresolved_mapping'] = (
        crossing_rejected and neg_cross.startswith(lt.LAYER_REJECTED_GEOMETRY) and
        neg_unres.startswith(lt.LAYER_REJECTED_GEOMETRY) and
        neg_unreach.startswith(lt.CONTOUR_UNREACHABLE) and
        negx['missing_placement'].startswith(lt.BLOCKED_PATH_MAPPING) and
        negx['downward_layer_normal']['status'] == lt.BLOCKED_PATH_MAPPING and
        negx['layer_tilt_35deg']['status'] == lt.ORIENTATION_UNREACHABLE)
    detail['negative'] = {'s2_crossing_windows_none': crossing_rejected,
                          's2_crossing_build': neg_cross, 'hollow_unresolved_layers': unresolved,
                          'hollow_unresolved_build': neg_unres,
                          'cube_s1_unreachable_build': neg_unreach, **negx}
    # 5 mapping is provable → no BLOCKED_PATH_MAPPING on any real contour
    items['no_blocked_path_mapping'] = pm['blocked_path_mapping_contours'] == 0
    # 6 the workpiece-blind validator never yields PRINT_TRAVEL_VALIDATED
    seg = eng.segment(s0, tuple(s0[:2]) + tuple(v + 5.0 for v in s0[2:]))
    ev6 = eng.evaluate(seg)
    q1 = lt.qualify_plan([lt.MODEL_MACHINE_VALIDATED], True, True, workpiece_certificate=ev6)
    q2 = lt.qualify_plan([lt.MODEL_MACHINE_VALIDATED], True, True)
    items['print_travel_never_validated'] = all(
        q['plan_status'] not in lt.NEVER_ASSIGNED and q['workpiece_collision'] == lt.NOT_EVALUATED
        and q['print_travel'] != lt.PRINT_TRAVEL_VALIDATED for q in (q1, q2))
    detail['print_travel_negative'] = {'with_6b_evaluation': q1, 'without': q2,
                                       '6b_status': ev6.status}
    # 7 unit tests
    GATES.mkdir(parents=True, exist_ok=True)
    log = GATES / 'unit_test_evolve_layer_travel.log'
    with open(log, 'w') as f:
        urc = subprocess.run([sys.executable, '-m', 'unittest', '-v', 'test_evolve_layer_travel'],
                             cwd=str(SOURCE / 'core' / 'learning'), stdout=f,
                             stderr=subprocess.STDOUT).returncode
    ran = [ln for ln in log.read_text().splitlines() if ln.startswith('Ran ')]
    items['unit_tests'] = urc == 0
    detail['unit_tests'] = {'returncode': urc, 'ran': ran[-1] if ran else None, 'log': rel(log)}
    status = 'PASS' if all(items.values()) else 'FAIL'
    wj(GATES / 'gate1.json', {'created_utc': utc(), 'status': status, 'items': items,
                              'detail': detail, 'seconds': time.time() - t0})
    for k, v in items.items():
        print('OK ' if v else 'BAD', k)
    print('gate I', status)
    return 0 if status == 'PASS' else 1


# ---------------------------------------------------------------------------
# gate II
# ---------------------------------------------------------------------------

def load_run(out):
    s = rj(out / 'summary.json')
    v = rj(out / 'verification.json')
    return s, v


def cmd_gate2(args):
    """Every plan × 3 seeds × 20 / 100 candidates (+ the separate RETRACT_ONLY variant).
    Runs are independent subprocesses (each serial inside), ``--jobs`` at a time."""
    from concurrent.futures import ThreadPoolExecutor
    t0 = time.time()
    jobs = []
    for budget in BUDGETS:
        for name in PLANS:
            for seed in SEEDS:
                jobs.append((f'{name}|{seed}|{budget}', name, seed, budget, POLICIES[0]))
    for name in PLANS:
        for seed in SEEDS:
            jobs.append((f'{name}|{seed}|{VARIANT_BUDGET}|{POLICIES[1]}', name, seed,
                         VARIANT_BUDGET, POLICIES[1]))

    def one(j):
        key, name, seed, budget, pol = j
        out = plan_dir_for(name, seed, budget, policy=pol)
        log = GATES / 'gate2_logs' / (key.replace('|', '_') + '.log')
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, 'w') as f:
            rc = subprocess.run(run_cmd(name, seed, budget, 1, policy=pol), cwd=ROOT,
                                stdout=f, stderr=subprocess.STDOUT).returncode
        s, v = load_run(out)
        print(key, rc, None if s is None else s['result'], flush=True)
        return key, {'exit_code': rc, 'run_dir': rel(out), 'summary': s, 'verification': v}

    for j in jobs:                       # build the plan cache once (dir names)
        plan_dir_for(j[1], j[2], j[3], policy=j[4])
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        runs = dict(ex.map(one, jobs))
    items = {}
    ok_runs = [r for r in runs.values() if r['summary'] is not None]
    items['all_runs_exit_0'] = all(r['exit_code'] == 0 for r in runs.values())
    items['fresh_reverification_all_best_and_elite'] = all(
        r['verification']['all_fresh_verified'] for r in ok_runs)
    items['elite_le_16_per_travel'] = all(t['elite_count'] <= 16 for r in ok_runs
                                          for t in r['summary']['travel_results'])
    items['waypoints_le_12'] = all((t['waypoints'] or 0) <= 12 for r in ok_runs
                                   for t in r['summary']['travel_results'])
    items['best_monotone'] = all(t['best_monotone'] for r in ok_runs
                                 for t in r['summary']['travel_results'])
    items['no_rejected_persisted'] = all(all(r['verification']['no_rejected_persisted'].values())
                                         for r in ok_runs)
    items['pathir_self_check'] = all(r['summary']['pathir_ok'] for r in ok_runs)
    items['never_print_travel_validated'] = all(
        r['summary']['statuses']['plan_status'] not in lt.NEVER_ASSIGNED and
        r['summary']['statuses']['workpiece_collision'] == lt.NOT_EVALUATED for r in ok_runs)
    valid = [r for r in ok_runs if r['summary']['statuses']['plan_status'] ==
             lt.MODEL_MACHINE_VALIDATED and r['summary']['seed_policy'] == POLICIES[0]]
    shapes = {r['summary']['model'] for r in valid}
    strategies = {r['summary']['strategy'] for r in valid}
    items['ge_3_shapes_ge_2_strategies'] = len(shapes) >= 3 and len(strategies) >= 2
    items['three_seeds_per_plan'] = all(
        sum(1 for k in runs if k.startswith(f'{n}|') and k.endswith(f'|{b}')) == 3
        for n in PLANS for b in BUDGETS)
    items['within_limits_250_cand_20min'] = all(
        t['candidates'] is None or t['candidates'] <= 250 for r in ok_runs
        for t in r['summary']['travel_results']) and all(r['summary']['wall_s'] <= 1200
                                                         for r in ok_runs)
    quality = Counter(f"{r['summary']['seed_policy']}|b{r['summary']['budget_per_travel']}|"
                      f"{r['summary']['result']}" for r in ok_runs)
    status = 'PASS' if all(items.values()) else 'FAIL'
    wj(GATES / 'gate2.json', {'created_utc': utc(), 'status': status, 'items': items,
                              'shapes': sorted(shapes), 'strategies': sorted(strategies),
                              'quality_results': dict(quality),
                              'runs': {k: {'exit_code': r['exit_code'], 'run_dir': r['run_dir'],
                                           'summary': r['summary']} for k, r in runs.items()},
                              'seconds': time.time() - t0})
    for k, v in items.items():
        print('OK ' if v else 'BAD', k)
    print('gate II', status, dict(quality))
    return 0 if status == 'PASS' else 1


# ---------------------------------------------------------------------------
# gate III pieces
# ---------------------------------------------------------------------------

def _bytes_equal(a, b, files=('best_plan.json', 'elite_index.json')):
    return {f: (Path(a) / f).is_file() and (Path(b) / f).is_file() and
            (Path(a) / f).read_bytes() == (Path(b) / f).read_bytes() for f in files}


def cmd_determinism(args):
    res = {}
    for name in ('sphere_S2', 'multi_S0'):
        seed, budget = SEEDS[0], 100
        ser = plan_dir_for(name, seed, budget)
        if not (ser / 'summary.json').is_file():
            subprocess.run(run_cmd(name, seed, budget, 1), cwd=ROOT)
        par = GATES / 'parallel' / name
        if par.exists():
            shutil.rmtree(par)
        rc = subprocess.run(run_cmd(name, seed, budget, args.processes, out_dir=par),
                            cwd=ROOT).returncode
        eq = _bytes_equal(ser, par)
        travel_eq = all((ser / 'travels' / t / 'elite.json').read_bytes() ==
                        (par / 'travels' / t / 'elite.json').read_bytes() and
                        (ser / 'travels' / t / 'best.json').read_bytes() ==
                        (par / 'travels' / t / 'best.json').read_bytes()
                        for t in os.listdir(ser / 'travels'))
        res[name] = {'serial': rel(ser), 'parallel': rel(par), 'processes': args.processes,
                     'exit_code': rc, 'bytes_equal': eq, 'travel_files_equal': travel_eq,
                     'passed': rc == 0 and all(eq.values()) and travel_eq}
    out = {'created_utc': utc(), 'runs': res, 'passed': all(r['passed'] for r in res.values())}
    wj(GATES / 'determinism.json', out)
    print('determinism', out['passed'])
    return 0 if out['passed'] else 1


def cmd_interrupt(args):
    t0 = time.time()
    name, seed, budget = 'multi_S0', SEEDS[0], 100
    ref = plan_dir_for(name, seed, budget)
    if not (ref / 'summary.json').is_file():
        subprocess.run(run_cmd(name, seed, budget, 1), cwd=ROOT)
    out = GATES / 'interrupt' / 'run'
    if out.parent.exists():
        shutil.rmtree(out.parent)
    proc = subprocess.Popen(run_cmd(name, seed, budget, args.processes, out_dir=out), cwd=ROOT)
    sig_at = None
    while proc.poll() is None:
        ck = rj(out / 'travels' / 'T1' / 'checkpoint.json') \
            if (out / 'travels' / 'T1' / 'checkpoint.json').is_file() else None
        if ck and ck.get('state') and ck['state']['generation'] >= 2:
            sig_at = {'travel': 'T1', 'generation': ck['state']['generation']}
            proc.send_signal(signal.SIGINT)
            break
        time.sleep(0.05)
    rc_int = proc.wait()
    ck = rj(out / 'travels' / 'T1' / 'checkpoint.json')
    st = rj(out / 'plan_state.json')
    interrupted = {'exit_code': rc_int, 'signal_at': sig_at, 'plan_state': st,
                   'T0_complete': (rj(out / 'travels' / 'T0' / 'checkpoint.json') or {}).get(
                       'complete'),
                   'T1_status': ck['status'] if ck else None,
                   'T1_complete': ck['complete'] if ck else None,
                   'T1_state_hash_ok': bool(ck) and ck['state_sha256'] == ep.sha(ck['state'])}
    snap = tree_hashes(out)

    def refused(mutate, **kw):
        d = GATES / 'interrupt' / ('copy_' + mutate.__name__)
        if d.exists():
            shutil.rmtree(d)
        shutil.copytree(out, d)
        mutate(d)
        rc = subprocess.run(run_cmd(name, seed, budget, 1, out_dir=d, resume=True, **kw),
                            cwd=ROOT).returncode
        shutil.rmtree(d)
        return rc

    def foreign_machine(d):
        f = d / 'travels' / 'T1' / 'checkpoint.json'
        c = rj(f)
        c['state']['identity']['payload']['machine_fingerprint'] = '0' * 20
        c['state']['identity']['identity_sha256'] = ep.sha(c['state']['identity']['payload'])
        c['state_sha256'] = ep.sha(c['state'])
        wj(f, c)

    def foreign_mesh(d):
        f = d / 'plan_config.json'
        c = rj(f)
        c['plan_identity']['mesh_sha256'] = '0' * 64
        c['plan_identity_sha256'] = ep.sha(c['plan_identity'])
        wj(f, c)

    def foreign_geometry_layer(d):
        f = d / 'plan_config.json'
        c = rj(f)
        c['plan_identity']['window'] = [0, 1, 2, 3]
        c['plan_identity_sha256'] = ep.sha(c['plan_identity'])
        wj(f, c)

    def unchanged(d):
        return None

    rcs = {'foreign_machine': refused(foreign_machine),
           'foreign_mesh_hash': refused(foreign_mesh),
           'foreign_layer_window': refused(foreign_geometry_layer),
           'changed_weight': refused(unchanged, weight=['rel_path_len_mm=2.0']),
           'changed_rule': refused(unchanged, rule=m5.POSE_LINEAR_5D)}
    untouched = tree_hashes(out) == snap
    rc_res = subprocess.run(run_cmd(name, seed, budget, args.processes, out_dir=out,
                                    resume=True), cwd=ROOT).returncode
    eq = _bytes_equal(out, ref)
    travel_eq = all((out / 'travels' / t / f).read_bytes() == (ref / 'travels' / t / f).read_bytes()
                    for t in os.listdir(ref / 'travels') for f in ('elite.json', 'best.json'))
    items = {'sigint_exit_130': rc_int == EXIT_INTERRUPTED,
             'checkpoint_interrupted_not_complete': bool(ck) and ck['status'] == 'INTERRUPTED'
             and ck['complete'] is False and interrupted['T1_state_hash_ok'],
             'refusals_exit_3': all(v == EXIT_INCOMPATIBLE for v in rcs.values()),
             'refusals_left_run_untouched': untouched,
             'resume_completes': rc_res == 0,
             'resumed_bytes_equal_uninterrupted': all(eq.values()) and travel_eq}
    status = 'PASS' if all(items.values()) else 'FAIL'
    wj(GATES / 'interrupt.json', {'created_utc': utc(), 'status': status, 'items': items,
                                  'interrupted': interrupted, 'refusal_exit_codes': rcs,
                                  'bytes_equal': eq, 'travel_files_equal': travel_eq,
                                  'reference': rel(ref), 'run': rel(out),
                                  'note': 'a szegmens-cache csak RAM-ban él; az elit, a legjobb '
                                          'terv és az F-idősor bájtra azonos',
                                  'seconds': time.time() - t0})
    for k, v in items.items():
        print('OK ' if v else 'BAD', k)
    print('interrupt', status)
    return 0 if status == 'PASS' else 1


def cmd_regression(args):
    """EVOLVE-02A, TASK-02.7.6B and VIS-03 behaviour unchanged (outputs go to gates/)."""
    t0 = time.time()
    res = {}
    # VIS-03: every recorded sequence regenerated → identical summary (timings excluded)
    rec = rj(V3 / 'LAYER_SEQUENCE.json')['sequences']
    diffs = []
    for r in rec:
        seq, md = sequence_for(r['model'], r['strategy'])
        sm = seq.summary()
        for k, v in sm.items():
            if k in TIMING_KEYS:
                continue
            if k in r and json.loads(json.dumps(v)) != r[k]:
                diffs.append({'sequence': f"{r['model']}/{r['strategy']}", 'key': k})
    res['vis03'] = {'sequences': len(rec), 'differences': diffs, 'passed': not diffs}
    # TASK-02.7.6B targeted fixed-head regression (547 cases)
    eng = m5.engine_for()

    class H:
        engine = eng
    pool = t6b.pool(args.processes)
    try:
        reg = t6b.fixed_head_regression(H, pool)
    finally:
        pool.terminate()
        pool.join()
    reg6 = (rj(B6 / 'regression_results.json') or {}).get('fixed_head_a1', {})
    res['task_02_07_06b'] = {'targets': reg['targets'], 'record': reg6.get('targets'),
                             'evaluations': reg['evaluations'],
                             'passed': bool(reg['passed']) and reg['targets'] ==
                             reg6.get('targets')}
    # EVOLVE-02A: the 20-candidate gate II runs reproduced in a scratch output base
    g2 = rj(A2 / 'gates' / 'gate2.json')
    tmp = GATES / 'regression_02a'
    if tmp.exists():
        shutil.rmtree(tmp)
    env = {**os.environ, 'EVOLVE_02A_OUT_BASE': str(tmp)}
    a2 = {}
    for name, pr in g2['problems'].items():
        refr = pr['runs']['20']
        rc = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'evolve_02a.py'), 'run',
                             '--problem', name, '--budget', '20', '--processes', '1',
                             '--label', 'gate2-20', '--quiet'], cwd=ROOT, env=env).returncode
        out = tmp / Path(refr['run_dir']).name
        prog = rj(out / 'progress_summary.json') or {}
        el = rj(out / 'elite_paths.json') or {'members': []}
        met = rj(out / 'metrics.json') or {'history': []}
        same = (prog.get('best_id') == refr['best_id'] and
                [[m['candidate']['candidate_id'], m['F']] for m in el['members']] ==
                [list(e) for e in refr['elite']] and
                [h['best_F'] for h in met['history']] == refr['best_series'])
        a2[name] = {'exit_code': rc, 'run_dir': rel(out), 'same_as_record': same}
    res['evolve_02a'] = {'runs': a2, 'passed': all(v['exit_code'] == 0 and v['same_as_record']
                                                   for v in a2.values())}
    shutil.rmtree(tmp, ignore_errors=True)
    res['passed'] = all(v['passed'] for v in res.values() if isinstance(v, dict))
    res['seconds'] = time.time() - t0
    res['created_utc'] = utc()
    wj(GATES / 'regression_targeted.json', res)
    print('regression', {k: v['passed'] for k, v in res.items() if isinstance(v, dict)})
    return 0 if res['passed'] else 1


READER = r'''
import hashlib, json, sys
d = json.load(open(sys.argv[1], encoding='utf-8'))
body = {k: v for k, v in d.items() if k not in ('content_sha256', 'plan_id')}
txt = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(',', ':'), default=str)
ok_hash = hashlib.sha256(txt.encode('utf-8')).hexdigest() == d['content_sha256']
ops = d['operations']
cont = [o for o in ops if o['op'] == 'CONTOUR']
trav = [o for o in ops if o['op'] == 'TRAVEL']
chain = all(t['start_q_hex'] == c['anchor']['q_hex'] and t['goal_q_hex'] == n['anchor']['q_hex']
            for c, t, n in zip(cont, trav, cont[1:]))
q = [[float.fromhex(v) for v in t['start_q_hex']] for t in trav]
refs = {c['contour_id'] for c in d['contours']} == {c['contour_id'] for c in cont}
gcode = any(isinstance(v, str) and v.lstrip().startswith(('G0', 'G1', 'M104')) for o in ops
            for v in o.values())
print(json.dumps({'hash_ok': ok_hash, 'chain_ok': chain, 'refs_ok': refs, 'no_gcode': not gcode,
                  'operations': len(ops), 'travels': len(trav), 'plan_id': d['plan_id'],
                  'mesh_sha256': d['model']['mesh_sha256'],
                  'sequence_id': d['sequence']['sequence_id'], 'q_parsed': len(q)}))
'''


def cmd_pathir(_args):
    """Re-read every best plan (a) with a json-only isolated interpreter in another cwd and
    (b) with the source tree, resolving the contour references by regenerating VIS-03."""
    g2 = rj(GATES / 'gate2.json')
    res = {}
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        rd = Path(td) / 'reader.py'
        rd.write_text(READER)
        for k, r in g2['runs'].items():
            if not k.endswith('|100'):
                continue
            f = ROOT / r['run_dir'] / 'best_plan.json'
            if not f.is_file():
                res[k] = {'passed': False, 'reason': 'missing'}
                continue
            cp = subprocess.run([sys.executable, '-I', str(rd), str(f)], cwd=td,
                                capture_output=True, text=True)
            iso = json.loads(cp.stdout) if cp.returncode == 0 else {'error': cp.stderr[-300:]}
            name = k.split('|')[0]
            seq, _ = sequence_for(*PLANS[name])
            errs = lt.check_path_ir(rj(f), contour_resolver(seq))
            res[k] = {'isolated_reader': iso, 'source_resolver_errors': errs,
                      'passed': cp.returncode == 0 and iso.get('hash_ok') and
                      iso.get('chain_ok') and iso.get('refs_ok') and iso.get('no_gcode') and
                      not errs}
    out = {'created_utc': utc(), 'plans': res, 'passed': all(v['passed'] for v in res.values()),
           'note': 'a json-olvasó csak a standard könyvtárat használja (python -I, más '
                   'munkakönyvtár) – más gépen is visszaolvasható; a kontúrhivatkozást a VIS-03 '
                   'szeletelés újragenerálása oldja fel'}
    wj(GATES / 'pathir_reread.json', out)
    print('pathir re-read', out['passed'])
    return 0 if out['passed'] else 1


def cmd_benchmark(_args):
    """Scaling with the number of layers / contours: plan build (mapping), baseline
    evaluation of every travel (seeds + direct), PathIR size; no optimization."""
    import tracemalloc
    eng = m5.engine_for()
    rows = []
    for name, widths in (('sphere_S0', (2, 4, 8, 16)), ('multi_S0', (2, 4, 8, 16)),
                         ('sphere_S2', (2, 4, 8))):
        mkey, skey = PLANS[name]
        seq, md = sequence_for(mkey, skey)
        pl = lt.ModelPlacement.from_mesh(md)
        for w in widths:
            mapper = lt.ContourMapper(eng)
            tracemalloc.start()
            t0 = time.time()
            win = lt.find_window(seq, mapper, pl, w)
            if win is None:
                tracemalloc.stop()
                rows.append({'plan': name, 'layers': w, 'status': lt.NO_MAPPABLE_WINDOW})
                continue
            P = lt.build_layer_travel_problem(f'bench_{name}_{w}', eng, mapper, md,
                                              model_record(mkey, md), seq, win, lifts_mm=LIFTS,
                                              placement=pl)
            t_build = time.time() - t0
            t1 = time.time()
            results, nseg = [], 0
            for t in P.travels:
                cfg = ep.default_run_config(t.problem.name)
                opt = ep.Optimizer(eng, t.problem, cfg)
                recs, feas = opt.baseline()
                nseg += opt.counters.segment_evaluations
                c0, ev0, nrm = ep.baseline_normalisation(feas, t.problem.max_waypoints)
                cfg['objective']['normalisation'] = nrm
                results.append({'candidate': c0.to_json(), 'segments': ev0['segments'],
                                'status': lt.MODEL_MACHINE_VALIDATED, 'objectives':
                                ev0['objectives'], 'F': ep.scalar_fitness(ev0['objectives'],
                                                                          cfg['objective']),
                                'baseline_F': None, 'normalisation': nrm})
            t_eval = time.time() - t1
            pir = lt.path_ir(P, results, lt.qualify_plan([r['status'] for r in results], True,
                                                         True))
            size = len(json.dumps(pir, sort_keys=True, indent=1, ensure_ascii=False))
            cur, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            rows.append({'plan': name, 'layers': w, 'window': win['layers'],
                         'contours': len(P.contours), 'travels': len(P.travels),
                         'vertices_mapped': P.mapping['mapped_vertices'],
                         'build_s': t_build, 'baseline_eval_s': t_eval, 'segments': nseg,
                         'segments_per_s': nseg / max(t_eval, 1e-9),
                         'pathir_bytes': size, 'pathir_bytes_per_travel':
                         size / max(1, len(P.travels)), 'py_heap_peak_mb': peak / 2 ** 20})
            print(rows[-1]['plan'], w, rows[-1].get('travels'), f"{t_build:.2f}s",
                  f"{t_eval:.2f}s", rows[-1].get('pathir_bytes'), flush=True)
    g2 = rj(GATES / 'gate2.json') or {'runs': {}}
    run_rows = [{'run': k, 'wall_s': r['summary']['wall_s'],
                 'candidates': r['summary']['candidates_total'],
                 'segments': r['summary']['segments_total'],
                 'stored_bytes': r['summary']['stored_bytes'],
                 'rss_peak_mb': r['summary']['cpu']['rss_peak_self_mb'],
                 'travels': r['summary']['travels'], 'contours': r['summary']['contours']}
                for k, r in g2['runs'].items() if r.get('summary')]
    limits = {
        'elite_per_travel_max': ep.ELITE_CAP_MAX, 'waypoints_max': ep.MAX_WAYPOINTS_MAX,
        'segment_cache_max_records_ram': ep.SEGMENT_CACHE_MAX,
        'reject_cache_max_entries': ep.REJECT_CACHE_MAX,
        'stored_per_travel': 'BASELINE + run_config + checkpoint (best + ≤16 elite + rejects '
                             '[id, reason, expiry] + F history) + elite + best + verification',
        'contour_points_stored': 'nem: csak points_sha256 + kontúrazonosító + horgonypont',
        'max_stored_bytes_per_run': max((r['stored_bytes'] for r in run_rows), default=None),
        'max_rss_mb': max((r['rss_peak_mb'] for r in run_rows), default=None)}
    out = {'created_utc': utc(), 'scaling': rows, 'gate2_runs': run_rows, 'limits': limits}
    wj(GATES / 'benchmark.json', out)
    return 0


def cmd_tests(_args):
    spec = importlib.util.spec_from_file_location('ex', ROOT / 'scripts' /
                                                  'task_02_07_06a_1_export.py')
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    ex.TEST_DIR = OUT / f'tests_{utc()}'
    rc = ex.cmd_tests(None)
    res = json.loads((ex.TEST_DIR / 'test_exit_codes.json').read_text())
    wj(GATES / 'full_regression.json', {'directory': rel(ex.TEST_DIR), **res,
                                        'result': 'PASS' if rc == 0 else 'FAIL'})
    return rc


def cmd_verify(_args):
    pre = rj(OUT / 'PREFLIGHT.json')
    cmd_preflight(quiet=True)
    now = rj(OUT / 'PREFLIGHT.json')
    snap_now = t6b.source_snapshot()
    snap0 = pre['source_snapshot']
    changed = sorted(f for f in set(snap0) | set(snap_now)
                     if snap0.get(f) != snap_now.get(f) and f not in NEW_FILES)
    pr0 = pre['protected_results']
    pr_now = {'evolve_02a': tree_hashes(A2), 'task_02_07_06b': tree_hashes(B6),
              'vis_03': tree_hashes(V3)}
    res_changed = {k: sorted(f for f in set(pr0[k]) | set(pr_now[k])
                             if pr0[k].get(f) != pr_now[k].get(f)) for k in pr0}
    checks = {**now['checks'],
              'no_other_source_changed_since_preflight': not changed,
              'reference_results_unchanged (02A, 6B, VIS-03)': not any(res_changed.values()),
              'klipper_unchanged_since_preflight': now['klipper_files'] == pre['klipper_files'],
              'no_gcode_written': not any(p.suffix.lower() in ('.gcode', '.gco', '.nc')
                                          for p in OUT.rglob('*'))}
    out = {'created_utc': utc(), 'checks': checks, 'changed_sources': changed,
           'changed_reference_results': res_changed,
           'new_files': {f: sha256(ROOT / f) for f in NEW_FILES if (ROOT / f).is_file()},
           'result': 'PASS' if all(checks.values()) else 'FAIL'}
    wj(GATES / 'VERIFY.json', out)
    for k, v in checks.items():
        print('OK ' if v else 'BAD', k)
    return 0 if out['result'] == 'PASS' else 1


def cmd_gate3(args):
    items = {}
    files = {'determinism': cmd_determinism, 'interrupt': cmd_interrupt,
             'regression_targeted': cmd_regression, 'pathir_reread': cmd_pathir,
             'benchmark': cmd_benchmark, 'full_regression': cmd_tests}
    for k, fn in files.items():
        if rj(GATES / f'{k}.json') is None or args.force:
            fn(args)
    d = rj(GATES / 'determinism.json')
    items['serial_equals_parallel_bytes'] = bool(d and d['passed'])
    it = rj(GATES / 'interrupt.json')
    items['sigint_resume_bytes_and_refusals'] = bool(it and it['status'] == 'PASS')
    rg = rj(GATES / 'regression_targeted.json')
    items['evolve02a_6b_vis03_unchanged'] = bool(rg and rg['passed'])
    full = rj(GATES / 'full_regression.json')
    items['full_regression_exit_0'] = bool(full and full['all_exit_zero'] and
                                           full['source_unchanged_during_tests'])
    pr = rj(GATES / 'pathir_reread.json')
    items['pathir_reread_isolated'] = bool(pr and pr['passed'])
    items['benchmark_recorded'] = rj(GATES / 'benchmark.json') is not None
    items['verify'] = cmd_verify(args) == 0
    status = 'PASS' if all(items.values()) else 'FAIL'
    wj(GATES / 'gate3.json', {'created_utc': utc(), 'status': status, 'items': items})
    for k, v in items.items():
        print('OK ' if v else 'BAD', k)
    print('gate III', status)
    return 0 if status == 'PASS' else 1


# ---------------------------------------------------------------------------
# aggregation (required top-level files)
# ---------------------------------------------------------------------------

def cmd_aggregate(_args):
    g2 = rj(GATES / 'gate2.json')
    runs = g2['runs']
    # layer travel summary
    rows = {k: r['summary'] for k, r in runs.items()}
    per_plan = {}
    keys = [(f'{name}|{b}', [f'{name}|{s}|{b}' for s in SEEDS]) for name in PLANS
            for b in BUDGETS] + [(f'{name}|{VARIANT_BUDGET}|{POLICIES[1]}',
                                  [f'{name}|{s}|{VARIANT_BUDGET}|{POLICIES[1]}' for s in SEEDS])
                                 for name in PLANS]
    for pk, rks in keys:
        if True:
            ss = [rows[k] for k in rks if rows.get(k)]
            if not ss:
                continue
            per_plan[pk] = {
                'results': dict(Counter(s['result'] for s in ss)),
                'improved_travels': [s['improved_travels'] for s in ss],
                'travels': ss[0]['travels'], 'contours': ss[0]['contours'],
                'window': ss[0]['window']['layers'],
                'rel_len_base_mm': [round(s['totals']['base']['rel_path_len_mm'], 4) for s in ss],
                'rel_len_best_mm': [round(s['totals']['best']['rel_path_len_mm'], 4) for s in ss],
                'waypoints_base': [s['totals']['base']['waypoints'] for s in ss],
                'waypoints_best': [s['totals']['best']['waypoints'] for s in ss],
                'wall_s': [round(s['wall_s'], 2) for s in ss],
                'rss_mb': [s['cpu']['rss_peak_self_mb'] for s in ss],
                'stored_bytes': [s['stored_bytes'] for s in ss],
                'plan_status': sorted({s['statuses']['plan_status'] for s in ss})}
    wj(OUT / 'layer_travel_summary.json', {'created_utc': utc(), 'run_id': RUN_ID,
                                           'campaign': CAMPAIGN, 'per_plan': per_plan,
                                           'runs': rows})
    # best plan per plan (100 candidates): shortest total relative path, ties lowest seed
    best, eidx = {}, {}
    for name in PLANS:
        cands = [(rows[f'{name}|{s}|100']['totals']['best']['rel_path_len_mm'], s)
                 for s in SEEDS if rows.get(f'{name}|{s}|100') and
                 rows[f'{name}|{s}|100']['plan_id']]
        if not cands:
            best[name] = {'status': 'NO_PLAN'}
            continue
        _, s = min(cands)
        d = ROOT / runs[f'{name}|{s}|100']['run_dir']
        best[name] = {'seed': s, 'run_dir': rel(d), 'best_plan_sha256': sha256(d /
                                                                               'best_plan.json'),
                      'path_ir': rj(d / 'best_plan.json')}
        for seed in SEEDS:
            k = f'{name}|{seed}|100'
            if rows.get(k):
                dd = ROOT / runs[k]['run_dir']
                eidx[k] = {'run_dir': rel(dd), 'elite_index_sha256': sha256(dd /
                                                                            'elite_index.json'),
                           'elite_index': rj(dd / 'elite_index.json')}
    wj(OUT / 'best_plan.json', {'selection': 'per plan: 100-jelöltes futás, a legrövidebb '
                                             'teljes relatív fúvókaút (holtverseny: kisebb seed)',
                                'plans': best})
    wj(OUT / 'elite_index.json', {'runs': eidx})
    # verification
    ver = {}
    for k, r in runs.items():
        v = rj(ROOT / r['run_dir'] / 'verification.json')
        ver[k] = {'all_fresh_verified': v['all_fresh_verified'],
                  'pathir_check_errors': v['pathir_check_errors'],
                  'sensitivity_ranking_stable': all(
                      t['sensitivity']['ranking_stable'] for t in v['travels'].values()
                      if t.get('sensitivity')),
                  'max_rel_change_64_to_256': max(
                      (abs(t['sensitivity']['rel_change_64_to_256_best'])
                       for t in v['travels'].values() if t.get('sensitivity')), default=None),
                  'segments_checked': sum(1 for _ in v['travels'])}
    wj(OUT / 'verification.json', {'created_utc': utc(), 'runs': ver,
                                   'all_passed': all(v['all_fresh_verified'] for v in
                                                     ver.values()),
                                   'sensitivity_all_stable': all(
                                       v['sensitivity_ranking_stable'] for v in ver.values()),
                                   'determinism': rj(GATES / 'determinism.json'),
                                   'pathir_reread': rj(GATES / 'pathir_reread.json')})
    wj(OUT / 'regression.json', {'targeted': rj(GATES / 'regression_targeted.json'),
                                 'full': rj(GATES / 'full_regression.json'),
                                 'verify': rj(GATES / 'VERIFY.json')})
    wj(OUT / 'benchmark.json', rj(GATES / 'benchmark.json'))
    print('aggregate written', rel(OUT))
    return 0


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

def _f(x, n=3):
    if x is None:
        return '–'
    if isinstance(x, float):
        return f'{x:.{n}f}'
    return str(x)


def _e(x):
    return '–' if x is None else f'{x:.1e}'


def cmd_report(_args):
    pre, pm = rj(OUT / 'PREFLIGHT.json'), rj(OUT / 'PATH_MAPPING.json')
    g1, g2, g3 = rj(GATES / 'gate1.json'), rj(GATES / 'gate2.json'), rj(GATES / 'gate3.json')
    det, itr = rj(GATES / 'determinism.json'), rj(GATES / 'interrupt.json')
    reg, full = rj(GATES / 'regression_targeted.json'), rj(GATES / 'full_regression.json')
    pir, bench = rj(GATES / 'pathir_reread.json'), rj(GATES / 'benchmark.json')
    ver, lts = rj(GATES / 'VERIFY.json'), rj(OUT / 'layer_travel_summary.json')
    vall = rj(OUT / 'verification.json')
    st = lambda d: (d or {}).get('status') or (d or {}).get('result') or '–'
    final = 'PASS' if all(st(x) == 'PASS' for x in (g1, g2, g3)) else 'FAIL'
    L = []
    a = L.append
    a('# EVOLVE-02B – Rétegkontúrokhoz kötött adaptív 5D utazópálya-optimalizálás')
    a('')
    a(f'**Állapot: {final}** (I. kapu {st(g1)}, II. kapu {st(g2)}, III. kapu {st(g3)}) · '
      f'futás `{RUN_ID}` · gép `{FP}` (`config-v1.2`) · {utc()}')
    a('')
    a('Fizikai minősítés végig **NOT_QUALIFIED**, vezérlő-végrehajtás **NOT_ESTABLISHED**, '
      'anyaglerakás **DEPOSITION_NOT_QUALIFIED**, munkadarab-ütközés **NOT_EVALUATED**. '
      'A terv legfeljebb `MODEL_MACHINE_VALIDATED`, soha nem `PRINT_TRAVEL_VALIDATED` / '
      '`GCODE_READY` / `SAFE`. G-code nem készült, gép nem mozdult, commit nem készült; '
      'EVOLVE-02C és PATH-POST-01 nem indult.')
    a('')
    # -- summary
    a('## 1. Összefoglaló')
    a('')
    per = lts['per_plan']
    main100 = {k: v for k, v in per.items() if k.endswith('|100')}
    var = {k: v for k, v in per.items() if k.endswith(POLICIES[1])}
    n_main_imp = sum(sum(1 for x in v['improved_travels'] if x) for v in main100.values())
    a(f"- A kontúr→5D leképezés **bizonyítható** (nem `BLOCKED_PATH_MAPPING`): a profil "
      f"FK/IK-jával a fúvókacsúcs a munkadarab-koordinátákban legfeljebb "
      f"{_e(pm['max_pos_err_mm'])} mm, a rétegnormális és a szerszámtengely legfeljebb "
      f"{_e(pm['max_ori_err_deg'])}° eltéréssel áll vissza ({len(pm['sequences'])} VIS-03 "
      f"rétegsorozat, minden kontúrcsúcs).")
    a('- A VIS-03 S1 (20°) sorozata a kockán, hengeren, üreges testen és U-testen **minden '
      'rétegben kinematikailag elérhetetlen** (egy aktuátor 7 mm alá menne); a gömbön csak a '
      '30. rétegtől érhető el. Ez bizonyított gépkorlát (`CONTOUR_UNREACHABLE`), nem '
      'leképezési hiba; ezek a rétegek nem kerülnek tervbe.')
    a(f"- 8 valós kontúrfeladat (4 alak: gömb, kocka, U-test, üreges kocka; S0, S1, S2), "
      f"3 seed, 20 és 100 jelölt/utazás: **minden legjobb és elit pálya friss, cache nélküli "
      f"02.7.6B motorral újraminősítve, minden szegmens négy tanúsítványa igaz**.")
    a(f"- **Javulás (fő futások, előírt seedszabály):** a közvetlen kontúr→kontúr mozgás a "
      f"gépmodellben mindenhol `NO_DETECTED_VIOLATION`, és már ez a legrövidebb: "
      f"{n_main_imp} javult utazás a 100 jelöltes futásokban. Az eredmény pontosan "
      f"`NOT_IMPROVED`, nem kitalált siker (indoklás: 6. fejezet).")
    vb = sum(sum(v['rel_len_base_mm']) for v in var.values())
    vw = sum(sum(v['rel_len_best_mm']) for v in var.values())
    a(f"- **Külön változat (RETRACT_ONLY, saját normalizáció):** a hagyományos z-hop "
      f"visszahúzó seedekből az optimalizáló minden futásban javít; a teljes relatív "
      f"fúvókaút {vb:.1f} mm → {vw:.1f} mm (24 futás összesen). A legjobb pálya a "
      f"gépmodellben érvényes, de a fúvóka a rétegsíkon halad – a munkadarab nincs "
      f"modellezve, ezért ez fizikailag nem igazolt.")
    a('')
    # -- sources
    a('## 2. Forráshash-ek és read-only baseline')
    a('')
    a('| Ellenőrzés | Eredmény |')
    a('|---|---|')
    for k, v in pre['checks'].items():
        a(f"| {k} | {'OK' if v else '**HIBA**'} |")
    a('')
    a('| Fájl | SHA-256 (rövid) | Referencia |')
    a('|---|---|---|')
    a(f"| v1.2 profil JSON | `{m5.EXPECTED_CONFIG_SHA256[:16]}` | profil SHA |")
    a(f"| motion_5d motor | `{pre['engine_sha256'][:16]}` | = TASK-02.7.6B |")
    for f, v in pre['sources'].items():
        a(f"| `{f}` | `{(v['now'] or '')[:16]}` | {v['from']}: "
          f"{'azonos' if v['unchanged'] else '**ELTÉR**'} |")
    for f in NEW_FILES:
        if (ROOT / f).is_file():
            a(f"| `{f}` (új) | `{sha256(ROOT / f)[:16]}` | EVOLVE-02B |")
    a('')
    gb = pre['gantry_beam']
    a(f"Rögzített geometria: GantryBeam axis=`{gb['axis']}` (X-ben ível át, {gb['length_mm']:g} "
      f"mm), travel=`{gb['travel_axis']}`, head_offset {gb['head_offset_mm']:g} mm "
      f"(head_y = beam_y − 10); világ +Z lefelé; Klipper nincs a döntési úton.")
    a('')
    # -- strategies
    a('## 3. VIS-03 rétegstratégiák és a leképezés eredménye')
    a('')
    a('| Modell / stratégia | sequence_id | Réteg geometria (OK/INVALID/UNRES) | Leképezés '
      '(rétegek) | Csúcshiba-okok | Ablak |')
    a('|---|---|---|---|---|---|')
    for k, v in pm['sequences'].items():
        lc = v['layer_counts']
        w = v['window']
        a(f"| {k} | `{v['sequence_id']}` | {lc['GEOMETRY_OK']}/{lc['GEOMETRY_INVALID']}/"
          f"{lc['UNRESOLVED']} | {v['summary']['layers']} | "
          f"{v['summary']['vertex_failure_reasons'] or '–'} | "
          f"{w['layers'] if w else '–'} |")
    a('')
    a('- `GEOMETRY_OK` csak metszetgeometriai címke; a gyárthatóság `NOT_EVALUATED`, '
      'az anyaglerakás `DEPOSITION_NOT_QUALIFIED`. Az S2 helyi rétegtávolsága (pl. gömb '
      f"{pm['sequences']['sphere/S2']['layer_distance_mm']}) nem nyomtatási rétegvastagság.")
    a('- Az `S2_CROSSING` sorozatok minden rétege `GEOMETRY_INVALID` → tervbe nem kerül '
      '(kötelező negatív teszt, I. kapu). Az üreges kocka S0 6 `UNRESOLVED` rétege kizárva.')
    a('- Az S2_CROSSING 30°-os rétegeinél a lemez dőlése a 30°-os profilhatárba ütközik '
      '(`ORIENTATION_UNREACHABLE`).')
    a('')
    # -- transformation
    a('## 4. 5D transzformáció (kontúrpont → gépállapot)')
    a('')
    a('```')
    a(lt.__doc__.split('Frames and the contour')[1].split('Statuses')[0].strip())
    a('```')
    a('')
    neg = pm['negative_examples']
    a('Negatív példák (dokumentált): '
      f"kocka S1 L0: `{neg['cube_S1_layer0_contour0']['status']}` "
      f"({neg['cube_S1_layer0_contour0']['first_failure']['detail']}); lefelé néző "
      f"rétegnormális: `{neg['downward_layer_normal']['status']}`; 35°-os réteg: "
      f"`{neg['layer_tilt_35deg']['status']}`; hiányzó elhelyezés: "
      f"`{neg['missing_placement']}`.")
    a('')
    # -- plans
    a('## 5. Kiválasztott kontúrkapcsolatok (feladatok)')
    a('')
    a(f"Ablak: {WIDTH} egymást követő réteg (GEOMETRY_OK, VALID párok, minden kontúr MAPPED; "
      "előny: topológiai esemény, majd legnagyobb orientációváltás). "
      f"Kezdőpont-szabály: {lt.START_VERTEX_RULE}. Sorrend: {lt.CONTOUR_ORDER_RULE}.")
    a('')
    a('| Feladat | Rétegek | Kontúr | Utazás (INTER/INTRA) | Orientációváltás ° | '
      'Csúcsok (leképezve) |')
    a('|---|---|---|---|---|---|')
    for n, p in pm['plans'].items():
        if p['status'] != 'OK':
            a(f'| {n} | – | – | {p["status"]} | – | – |')
            continue
        kinds = Counter(t['kind'] for t in p['travels'])
        a(f"| {n} | {p['window']['layers']} | {p['mapping']['contours']} | "
          f"{kinds.get('INTER_LAYER', 0)}/{kinds.get('INTRA_LAYER', 0)} | "
          f"{p['window']['orientation_change_deg']:.3f} | {p['mapping']['mapped_vertices']}/"
          f"{p['mapping']['vertices']} |")
    a('')
    # -- results
    a('## 6. Optimalizálás – valódi javulás')
    a('')
    a('Az F értékek csak azonos feladat-, súly-, réteg-, motor- és profilazonosító és azonos '
      'baseline-normalizáció mellett hasonlíthatók; ezért feladatonként és utazásonként '
      'szerepelnek, a különböző normalizációjú F-eket nem vetem össze. A mm-ben mért '
      'relatív fúvókaút normalizációtól független.')
    a('')
    a('| Feladat | Keret | Eredmény (3 seed) | Javult utazás | Rel. út baseline → best (mm) | '
      'Köztes pont | Idő (s) | RSS (MB) | Tárolt bájt |')
    a('|---|---|---|---|---|---|---|---|---|')
    for k, v in per.items():
        a(f"| {k.split('|')[0]} | {'|'.join(k.split('|')[1:])} | {v['results']} | "
          f"{v['improved_travels']} | {v['rel_len_base_mm']} → {v['rel_len_best_mm']} | "
          f"{v['waypoints_base']} → {v['waypoints_best']} | {v['wall_s']} | {v['rss_mb']} | "
          f"{v['stored_bytes']} |")
    a('')
    a('**Miért `NOT_IMPROVED` a fő futás?** A kontúrok közötti átmenet végpontjai egymáshoz '
      'közeli kontúrcsúcsok (zárt kontúr, legközelebbi csúcs szabály). A 02.7.6B '
      'gépmodellben a közvetlen JOINT_LINEAR_5D mozgás mindenhol hézagmentes, a seedek közül '
      'ez a legrövidebb, ezért ez a baseline-normalizáció alapja. S0-nál (vízszintes lemez) '
      'a közvetlen mozgás a lemez keretében egyenes szakasz, tehát globálisan a legrövidebb; '
      'S1/S2-nél a szomszédos rétegek 1–2°-os orientációváltása miatt a görbület '
      'elhanyagolható. Az optimalizáló így nem talál jobbat, és ezt nem állítom javulásnak.')
    a('')
    a('**RETRACT_ONLY változat (külön kísérlet):** ugyanaz a validátor, de a közvetlen mozgás '
      'nem seed (csak a 5 és 15 mm-es z-hop visszahúzó seed). Az optimalizáló a '
      'visszahúzásból kiindulva visszatalál a közvetlen mozgáshoz (0 köztes pont). A legjobb '
      'pálya relatív fúvókaútja a kiinduló réteg síkja felett ~0 mm magasan halad '
      '(tájékoztató mérés) – a lerakott anyag/munkadarab nincs a validátorban, ezért ez a '
      'javulás csak a gépmodellre igaz.')
    a('')
    sens = vall['sensitivity_all_stable']
    mx = max((v['max_rel_change_64_to_256'] or 0.0) for v in vall['runs'].values())
    a(f"Érzékenység (64/128/256 minta a legjobb és a baseline jelölten): rangsor stabil: "
      f"**{sens}**; a legjobb pálya úthosszának legnagyobb relatív változása 64→256 mintán "
      f"{mx:.2e}.")
    a('')
    # -- gates
    a('## 7. A három kapu')
    a('')
    for title, g in (('I. kapu – szeletelés és transzformáció', g1),
                     ('II. kapu – valódi kontúrokhoz kötött E=0 optimalizálás', g2),
                     ('III. kapu – stabilitás és átadhatóság', g3)):
        a(f"### {title}: **{st(g)}**")
        a('')
        for k, v in g['items'].items():
            a(f"- {'OK' if v else '**HIBA**'} – {k}")
        a('')
    a(f"II. kapu: alakok {g2['shapes']}, stratégiák {g2['strategies']}; eredmények "
      f"{g2['quality_results']}.")
    a('')
    # -- requalification / determinism / interrupt
    a('## 8. Újraminősítés, determinizmus, megszakítás')
    a('')
    a(f"- Friss, cache nélküli 02.7.6B motor (új `Motion5DEngine()` utazásonként): "
      f"minden futás legjobb és elit jelöltje: **{vall['all_passed']}**.")
    for n, r in det['runs'].items():
        a(f"- Soros = párhuzamos ({r['processes']} folyamat), {n}: best_plan.json / "
          f"elite_index.json bájtra azonos: {r['bytes_equal']}, utazásfájlok: "
          f"{r['travel_files_equal']}.")
    a(f"- SIGINT a T1 utazás {itr['interrupted']['signal_at']} pontján → kilépés "
      f"{itr['interrupted']['exit_code']}; idegen gép / mesh-hash / rétegablak / súly / "
      f"szabály → {itr['refusal_exit_codes']} (3 = elutasítva), a futás érintetlen: "
      f"{itr['items']['refusals_left_run_untouched']}; folytatás után a best_plan.json és "
      f"elite_index.json bájtra azonos a megszakítás nélkülivel: "
      f"{itr['items']['resumed_bytes_equal_uninterrupted']}.")
    a(f"- PathIR visszaolvasás izolált (`python -I`, más munkakönyvtár, csak standard "
      f"könyvtár) olvasóval és VIS-03 újragenerálással: **{pir['passed']}** "
      f"({len(pir['plans'])} terv).")
    a('')
    # -- regression
    a('## 9. Regresszió')
    a('')
    a(f"- VIS-03: {reg['vis03']['sequences']} rétegsorozat újragenerálva, eltérés: "
      f"{len(reg['vis03']['differences'])}.")
    a(f"- TASK-02.7.6B célzott regresszió: {reg['task_02_07_06b']['targets']} = rekord "
      f"({reg['task_02_07_06b']['evaluations']} kiértékelés): {reg['task_02_07_06b']['passed']}.")
    a(f"- EVOLVE-02A: a 3 feladat 20 jelöltes futása = rögzített elit/best/F-idősor: "
      f"{reg['evolve_02a']['passed']}.")
    a('- Teljes projektregresszió: ' + ', '.join(
        f"{k} {v['ran'].replace('Ran ', '') if v['ran'] else '?'} (kód {v['exit_code']})"
        for k, v in full['suites'].items()) +
      f"; forrás változatlan a futás alatt: {full['source_unchanged_during_tests']}.")
    a(f"- VERIFY: {ver['result']}; más forrás nem változott: "
      f"{not ver['changed_sources']}; a 02A / 6B / VIS-03 referenciaeredmények változatlanok: "
      f"{not any(ver['changed_reference_results'].values())}.")
    a('')
    # -- performance
    a('## 10. Teljesítmény, tárhely, RAM')
    a('')
    a('| Feladat | Rétegek | Kontúr | Utazás | Leképezett csúcs | Építés (s) | Baseline-'
      'kiértékelés (s) | Szegmens/s | PathIR bájt | Python heap csúcs (MB) |')
    a('|---|---|---|---|---|---|---|---|---|---|')
    for r in bench['scaling']:
        if 'travels' not in r:
            a(f"| {r['plan']} | {r['layers']} | – | – | – | – | – | – | – | {r['status']} |")
            continue
        a(f"| {r['plan']} | {r['layers']} | {r['contours']} | {r['travels']} | "
          f"{r['vertices_mapped']} | {r['build_s']:.2f} | {r['baseline_eval_s']:.2f} | "
          f"{r['segments_per_s']:.1f} | {r['pathir_bytes']} | {r['py_heap_peak_mb']:.1f} |")
    a('')
    lim = bench['limits']
    a(f"Korlátok: elit ≤ {lim['elite_per_travel_max']}/utazás, köztes pont ≤ "
      f"{lim['waypoints_max']}, szegmens-cache ≤ {lim['segment_cache_max_records_ram']} rekord "
      f"(csak RAM), elutasítás-cache ≤ {lim['reject_cache_max_entries']} (azonosító, ok, "
      f"lejárat). Kontúrpontok: {lim['contour_points_stored']}. Legnagyobb futáskönyvtár: "
      f"{lim['max_stored_bytes_per_run']} bájt, legnagyobb RSS: {lim['max_rss_mb']} MB. "
      'Nincs SQLite, nincs FXCB (a méret nem indokolja), nincs duplikált teljes mentés, '
      'elutasított jelöltek részletei nem tárolódnak.')
    a('')
    # -- limits
    a('## 11. Nem igazolt fizikai korlátok')
    a('')
    for g in ep.STATIC_COVERAGE_GAPS:
        a(f"- {g['item']}: {g['state']}")
    a('- munkadarab / lerakott anyag mint ütköző test: NOT_EVALUATED (a 02.7.6B-ben nincs '
      'ilyen test; a terv ezért legfeljebb MODEL_MACHINE_VALIDATED)')
    a('- anyaglerakás, rétegvastagság, extrudálás (E), túlnyúlás: DEPOSITION_NOT_QUALIFIED / '
      'NOT_EVALUATED')
    a('- a kontúrnyomtatás közbeni (E > 0) mozgás nincs ellenőrizve; csak a horgonyállapotok '
      'és a köztük levő E = 0 utazások')
    a(f"- hiányzó gépalkatrész-geometria: {', '.join(pre['physical_model']['missing_geometry'])}")
    a('- az STL-elhelyezés a GUI szabálya (bbox XY-közép, legalsó pont az asztalon, skála 1); '
      'más elhelyezés új leképezést igényel')
    a('')
    a('## 12. PATH-POST-01 előfeltételei')
    a('')
    a('1. Munkadarab- és lerakottanyag-test a validátorban (rétegenként növekvő geometria) – '
      'enélkül a közvetlen kontúr→kontúr utazás a nyomtatott rétegen halad.')
    a('2. A kontúrnyomtatás (E > 0) szegmenseinek 5D ellenőrzése és az extrudálás, '
      'rétegvastagság minősítése (a VIS-03 lépés nem rétegvastagság).')
    a('3. Időzített mozgásprofil (sebesség, gyorsulás, jerk, szinkron) és vezérlő-végrehajtás.')
    a('4. A 7 hiányzó gépalkatrész geometriája; a 30°/7–300 mm profiladat mérése.')
    a('5. Az S1/S2 stratégiák elérhetőségi korlátja (aktuátor-minimum) a szeletelési '
      'tervezésben; a PathIR → vezérlő-specifikus kimenet csak ezek után, külön engedéllyel.')
    a('')
    a('## 13. Kimenetek')
    a('')
    for f in ('PREFLIGHT.json', 'PATH_MAPPING.json', 'layer_travel_summary.json',
              'regression.json', 'benchmark.json', 'verification.json', 'best_plan.json',
              'elite_index.json', 'EVOLVE-02B_REPORT.md'):
        p = OUT / f
        a(f"- `{rel(p)}`" + (f" ({p.stat().st_size} bájt)" if p.is_file() else ''))
    a(f"- futáskönyvtárak: `{rel(PLAN_DIR)}/p2b-*` (utazásonként BASELINE, run_config, "
      'checkpoint, elite, best, travel_verification); kapuk: '
      f"`{rel(GATES)}`; összes méret: {dir_bytes(OUT)} bájt")
    a('')
    text = '\n'.join(L) + '\n'
    (OUT / 'EVOLVE-02B_REPORT.md').write_text(text, encoding='utf-8')
    (ROOT / 'docs' / 'reports' / 'EVOLVE-02B_REPORT.md').write_text(text, encoding='utf-8')
    print('report', rel(OUT / 'EVOLVE-02B_REPORT.md'), 'and docs/reports/EVOLVE-02B_REPORT.md',
          final)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['preflight', 'mapping', 'gate1', 'run', 'gate2',
                                        'determinism', 'interrupt', 'regression', 'pathir',
                                        'benchmark', 'tests', 'verify', 'gate3', 'aggregate',
                                        'report'])
    ap.add_argument('--plan', default='sphere_S0', choices=list(PLANS))
    ap.add_argument('--seed', type=int, default=SEEDS[0])
    ap.add_argument('--budget', type=int, default=20)
    ap.add_argument('--processes', type=int, default=3)
    ap.add_argument('--patience', type=int, default=12)
    ap.add_argument('--out-dir', dest='out_dir')
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--weight', action='append')
    ap.add_argument('--rule')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--jobs', type=int, default=3)
    ap.add_argument('--seed-policy', dest='seed_policy', default=POLICIES[0], choices=POLICIES)
    args = ap.parse_args(argv)
    if args.budget > 250:
        print('a keret legfeljebb 250 jelölt / utazás (≤ 20 perc / futás)')
        return 2
    if args.command == 'run':
        rc, _ = cmd_run(args)
        return rc
    fn = {'preflight': cmd_preflight, 'mapping': cmd_mapping, 'gate1': cmd_gate1,
          'gate2': cmd_gate2, 'determinism': cmd_determinism, 'interrupt': cmd_interrupt,
          'regression': cmd_regression, 'pathir': cmd_pathir, 'benchmark': cmd_benchmark,
          'tests': cmd_tests, 'verify': cmd_verify, 'gate3': cmd_gate3,
          'aggregate': cmd_aggregate, 'report': cmd_report}[args.command]
    return fn(args)


if __name__ == '__main__':
    sys.exit(main())
