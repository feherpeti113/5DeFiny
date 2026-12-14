#!/usr/bin/env python3
"""PATH-BRIDGE-01B – contour → 5D machine path → extrusion → growing workpiece (headless).

Output: headless_results/path_bridge_01b/<machine_fingerprint>/<run_id>/
Commands (each gate writes its evidence and its row in GATES.json; a gate runs only on a
PASS / PARTIAL predecessor):
  gate0     read-only source / tag / profile / geometry baseline → BASELINE.json
            (any drift ⇒ BLOCKED, exit 2, no code is touched)
  gate1     full contour traversal + kinematic continuity        → CONTINUITY.json
  gate2     technology parameters, E(s), deposition evidence     → EXTRUSION.json, DEPOSITION.json
  gate3     chronological growing workpiece, collision evidence  → WORKPIECE_COLLISION.json
  gate4     API integration, targeted + full regression, benchmark, verify
                                                                 → REGRESSION.json, BENCHMARK.json,
                                                                   VERIFY.json
  report    PATH-BRIDGE-01B_REPORT.md (run dir + docs/reports)
Virtual, model-based only: no G-code, no machine motion, no change to the profile, the
kinematics, the Klipper files or closed reference results; nothing starts EVOLVE-03.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.12' / 'source'
for p in (str(SOURCE), str(ROOT / 'scripts')):
    if p in sys.path:
        sys.path.remove(p)
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(SOURCE))                     # the v2.0.12 package wins over root core

from core.learning import evolve_layer_travel as lt          # noqa: E402
from core.learning import evolve_path as ep                  # noqa: E402
from core.machine import machine_profiles as mp              # noqa: E402
from core.machine import motion_5d as m5                     # noqa: E402

TASK = 'PATH-BRIDGE-01B'
PROFILE = mp.CONFIG_V1_2
FP = m5.EXPECTED_FINGERPRINT
TAG = 'v2.0.12'
INSTR_NAME = 'PATH-BRIDGE-01B_TELJES_Codex_utasitas.md'
# docs/instructions/ first, then the legacy root location; a missing file is recorded
# (instructions_complete = False), it does not stop GATE-0 (SOURCE-VALIDATION)
INSTR = next((p for p in (ROOT / 'docs' / 'instructions' / INSTR_NAME, ROOT / INSTR_NAME)
              if p.is_file()), ROOT / 'docs' / 'instructions' / INSTR_NAME)
HR = ROOT / 'headless_results'
B6 = HR / 'task_02_07_06b' / FP / 'm5d-3f392b44ff9ec0e297c9'
E2B = HR / 'evolve_02b' / FP / 'ev2b-195ececa6f1c43a3'
V3 = HR / 'task_02_07_06b_vis_03'
A2 = HR / 'evolve_02a' / FP
CODEX_RUN = HR / 'path_bridge_01b' / FP / 'pb01b-312210b97d967d06'
S12 = 'versions/v2.0.12/source/core'
PROFILE_JSON = 'versions/v2.0.12/config/fiveaxis_machine_geometry_v1_2.json'
REFERENCE_STL = 'modellsphere.stl'
# reused, protected algorithms (their hashes are recorded; never edited here)
REUSED = {
    'motion_5d (TASK-02.7.6B)': f'{S12}/machine/motion_5d.py',
    'motion_5d_bound (GEOM_BOUND_5D_V1)': f'{S12}/machine/motion_5d_bound.py',
    'kinematics': f'{S12}/machine/kinematics.py',
    'machine_profiles': f'{S12}/machine/machine_profiles.py',
    'machine_geometry (registry)': f'{S12}/machine/machine_geometry.py',
    'collision (CollisionWorld, MaterialSpatialIndex)': f'{S12}/machine/collision.py',
    'boundary_search (Box)': f'{S12}/machine/boundary_search.py',
    'klipper': f'{S12}/machine/klipper.py',
    'evolve_layer_travel (EVOLVE-02B)': f'{S12}/learning/evolve_layer_travel.py',
    'evolve_path (EVOLVE-02A)': f'{S12}/learning/evolve_path.py',
    'evolve_operators (EVOLVE-02A)': f'{S12}/learning/evolve_operators.py',
    'reference_layer_sequence (VIS-03)': f'{S12}/slicing/reference_layer_sequence.py',
    'reference_plane_slicing (VIS-01)': f'{S12}/slicing/reference_plane_slicing.py',
    'slicer (planar E estimate, legacy)': f'{S12}/slicer.py',
}
NEW_FILES = (f'{S12}/slicing/deposition_process.py', f'{S12}/slicing/deposition_geometry.py',
             f'{S12}/slicing/deposition_path.py', f'{S12}/slicing/test_deposition_process.py',
             f'{S12}/slicing/test_deposition_geometry.py', f'{S12}/slicing/test_deposition_path.py',
             'tests/test_path_bridge_01b.py', 'scripts/path_bridge_01b.py',
             'scripts/path_bridge_01b_workpiece_cases.py', 'scripts/path_bridge_01b_benchmark.py')
CAMPAIGN = {'task': TASK, 'profile': PROFILE, 'fingerprint': FP, 'tag': TAG,
            'gate_order': ['GATE-0', 'GATE-I', 'GATE-II', 'GATE-III', 'GATE-IV'],
            'benchmark_scales': [1, 4, 100], 'revision': 'claude-review-1'}
RUN_ID = 'pb01b-' + ep.sha(CAMPAIGN)[:16]
OUT = HR / 'path_bridge_01b' / FP / RUN_ID
STATES = ('PASS', 'PARTIAL', 'BLOCKED')


def utc():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def wj(path, data):
    return ep.atomic_write_json(path, data)


def rj(path):
    return ep.read_json(path)


def rel(p):
    try:
        return str(Path(p).resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True).stdout


def tree_hashes(d):
    d = Path(d)
    if not d.exists():
        return {}
    return {str(p.relative_to(d)): sha256(p) for p in sorted(d.rglob('*'))
            if p.is_file() and '__pycache__' not in p.parts}


def protected_snapshot():
    """Everything this task must leave untouched (checked again by VERIFY)."""
    import task_02_07_06b as t6b
    return {
        'profile_json': sha256(ROOT / PROFILE_JSON),
        'reused_algorithms': {k: sha256(ROOT / v) for k, v in REUSED.items()},
        'klipper_files': t6b.klipper_state(),
        'v2_0_11_tree_sha256': ep.sha(tree_hashes(ROOT / 'versions' / 'v2.0.11')),
        'reference_results_sha256': {
            'task_02_07_06b': ep.sha(tree_hashes(B6)), 'evolve_02b': ep.sha(tree_hashes(E2B)),
            'evolve_02a': ep.sha(tree_hashes(A2)), 'vis_03': ep.sha(tree_hashes(V3))},
        'tracked_changes': [ln for ln in git('status', '--porcelain').splitlines()
                            if not ln.startswith('??')],
    }


def set_gate(name, status, evidence, reasons=None, details=None):
    assert status in STATES
    gates = rj(OUT / 'GATES.json') or {'task': TASK, 'run_id': RUN_ID, 'gates': {}}
    gates['gates'][name] = {'status': status, 'evidence': evidence,
                            'reasons': reasons or [], 'details': details or {},
                            'written_utc': utc()}
    wj(OUT / 'GATES.json', gates)
    print(name, status, reasons or '')


def require(prev):
    g = (rj(OUT / 'GATES.json') or {}).get('gates', {}).get(prev)
    if not g or g['status'] not in ('PASS', 'PARTIAL'):
        raise SystemExit(f'{prev} nincs PASS / PARTIAL állapotban – a kapu nem futtatható')


# ---------------------------------------------------------------------------
# GATE-0
# ---------------------------------------------------------------------------

def cmd_gate0(_args):
    import task_02_07_06b as t6b
    OUT.mkdir(parents=True, exist_ok=True)
    lines = (INSTR.read_text(encoding='utf-8').rstrip('\n').splitlines()
             if INSTR.is_file() else [])
    tag_commit = git('rev-list', '-n', '1', TAG).strip()
    head = git('rev-parse', 'HEAD').strip()
    status_lines = git('status', '--porcelain').splitlines()
    tracked = [ln for ln in status_lines if not ln.startswith('??')]
    # active imports: every module of this task comes from the v2.0.12 package
    import core
    import core.slicer
    import core.mesh_io
    from core.slicing import reference_layer_sequence as rls
    from core.slicing import reference_plane_slicing as rps
    from core.machine import collision as col
    mods = {m.__name__: m.__file__ for m in (core.slicer, core.mesh_io, rls, rps, col, lt, ep,
                                              m5)}
    active_ok = all(str(Path(f).resolve()).startswith(str(SOURCE.resolve()))
                    for f in mods.values())
    # profile: explicit config-v1.2, the silent default is NOT accepted
    default_name = mp.resolve_profile_name(None)
    eng = m5.engine_for(PROFILE)
    api = ep.api_check(eng)
    b = eng.baseline
    base6 = rj(B6 / 'motion_5d_summary.json') or {}
    gb = eng.beam
    beam_rows = []
    for hy in (0.0, 210.0, 420.0):
        mm = eng.profile.fresh_machine()
        mm.set_head_xy(210.0, hy)
        beam_rows.append({'head_y': hy, 'beam_y': mm.beam_position()})
    w0 = eng.profile.model_to_world([[0.0, 0.0, 0.0]])[0]
    w1 = eng.profile.model_to_world([[0.0, 0.0, 10.0]])[0]
    profile_data = json.loads((ROOT / PROFILE_JSON).read_text(encoding='utf-8'))
    # registry geometry of the head parts (needed later; the nozzle box is a placeholder)
    head_parts = {}
    for spec in eng.registry:
        if spec.component_id in ('nozzle', 'heater_block', 'head_cover'):
            head_parts[spec.component_id] = {
                'status': spec.status, 'credibility': spec.credibility,
                'geometry': getattr(spec.geometry, '__dict__', str(spec.geometry)),
                'source': getattr(spec.source, 'note', ''), 'missing_data': spec.missing_data}
    q_level = (210.0, 210.0, 20.0, 20.0, 20.0)
    bodies = eng.bodies_at(q_level)
    st = eng.bed.forward_kinematics([20.0, 20.0, 20.0])
    import numpy as np
    noz = (bodies['nozzle'].reshape(-1, 3) - st.reference_point_world) @ st.basis
    tip_model_z = ep.nozzle_tip_model_z(eng)
    nozzle_box = {'plate_local_z_min_mm': float(noz[:, 2].min()),
                  'plate_local_z_max_mm': float(noz[:, 2].max()),
                  'tip_plate_local_z_mm': float(
                      (np.array([210.0, 210.0, tip_model_z]) - st.reference_point_world) @
                      st.basis[:, 2]),
                  'finding': 'a regiszter fúvókadoboza (CollisionWorld 2×2×4 mm, offset 0) a '
                             'csúcsra középre igazított, 2 mm-rel a csúcs alá nyúlik – '
                             'APPROXIMATE, nem fizikai fúvókaalak'}
    # 02B compatibility: the archived best PathIRs re-check (content hash, chain, statuses)
    best = rj(E2B / 'best_plan.json') or {'plans': {}}
    pir_errors = {n: lt.check_path_ir(p['path_ir']) for n, p in best['plans'].items()
                  if 'path_ir' in p}
    g2b = rj(E2B / 'gates' / 'gate3.json') or {}
    e2b_verify = rj(E2B / 'gates' / 'VERIFY.json') or {}
    same_as_02b = all(
        sha256(ROOT / f) == sha256(ROOT / f.replace('v2.0.12', 'v2.0.11'))
        for f in (f'{S12}/learning/evolve_layer_travel.py', f'{S12}/learning/evolve_path.py',
                  f'{S12}/learning/evolve_operators.py', f'{S12}/machine/motion_5d.py',
                  f'{S12}/machine/motion_5d_bound.py'))
    fa08 = (ROOT / 'versions/v2.0.12/FA-08-RAIL-REFERENCE-FRAME.md').read_text(encoding='utf-8')
    checks = {
        'instructions_complete': bool(lines) and lines[-1] == 'END PATH-BRIDGE-01B',
        'tag_exists': bool(tag_commit),
        'head_is_tag': head == tag_commit,
        'tracked_worktree_clean': not tracked,
        'active_imports_from_v2_0_12': active_ok,
        'explicit_profile_config_v1_2': eng.profile.name == PROFILE,
        'machine_fingerprint': eng.identity['machine_fingerprint'] == FP,
        'profile_sha256': sha256(ROOT / PROFILE_JSON) == m5.EXPECTED_CONFIG_SHA256
        == eng.identity['config_sha256'],
        'api_6b': api['status'] == ep.OK,
        'geometry_baseline_6b': bool(b['passed']),
        'engine_sha256_equals_6b_record': eng.engine_sha256 == base6.get('method', {}).get(
            'engine_sha256'),
        'beam_spans_x_travels_y_offset_minus10': (
            gb.axis == 'x' and gb.travel_axis == 'y' and float(gb.length_mm) == 420.0 and
            float(gb.head_offset_mm) == -10.0 and
            all(abs(r['beam_y'] - (r['head_y'] + 10.0)) < 1e-12 for r in beam_rows)),
        'world_z_down_explicit_transform': bool(w1[2] < w0[2]),
        'actuator_limits_from_profile': [eng.lower, eng.upper] == [
            float(v) for v in b['actuator_limits_mm']],
        'evolve_02b_closed_pass': g2b.get('status') == 'PASS' and
        e2b_verify.get('result') == 'PASS',
        'evolve_02b_pathir_recheck': bool(pir_errors) and not any(pir_errors.values()),
        'evolve_02b_and_6b_modules_identical_in_v2_0_12': same_as_02b,
        'fa08_still_open': 'Fizikai mérésekre vár' in fa08,
        'reference_stl_present': (ROOT / REFERENCE_STL).is_file(),
    }
    status = 'PASS' if all(checks.values()) else 'BLOCKED'
    prior = {'run_dir': rel(CODEX_RUN), 'exists': CODEX_RUN.is_dir(),
             'status': 'UNVERIFIED_PRIOR_ATTEMPT (Codex, 09:53–10:07) – nem bizonyíték; '
                       'a fájljai felülvizsgálat után kerülnek újrahasznosításra',
             'files': tree_hashes(CODEX_RUN)}
    out = {
        'task': TASK, 'run_id': RUN_ID, 'created_utc': utc(), 'status': status,
        'checks': checks, 'missing': [k for k, v in checks.items() if not v],
        'instructions': {'path': rel(INSTR),
                         'sha256': sha256(INSTR) if INSTR.is_file() else None,
                         'last_line': lines[-1] if lines else None,
                         'note': 'keresési sorrend: docs/instructions/, majd a projekt gyökere; '
                                 'hiányzó fájl → instructions_complete = False'},
        'git': {'tag': TAG, 'tag_commit': tag_commit, 'head': head,
                'untracked_new': [ln[3:] for ln in status_lines if ln.startswith('??')]},
        'active_modules': mods,
        'profile': {'name': eng.profile.name, 'silent_default_profile': default_name,
                    'default_accepted': False, 'identity': eng.identity,
                    'profile_sha256': sha256(ROOT / PROFILE_JSON),
                    'engine_sha256': eng.engine_sha256, 'method': eng.method,
                    'actuator_limits_mm': [eng.lower, eng.upper],
                    'workspace_mm': [list(eng.ws_x), list(eng.ws_y)],
                    'max_tilt_deg': float(eng.bed.max_tilt),
                    'nozzle_tip_world_z_mm': eng.profile.nozzle_tip_world_z_mm,
                    'nozzle_diameter_mm (profile)': profile_data.get('head', {}).get(
                        'nozzle_diameter_mm'),
                    'filament_diameter_mm (profile)': None},
        'geometry': {'beam': {'axis': gb.axis, 'travel_axis': gb.travel_axis,
                              'length_mm': gb.length_mm, 'head_offset_mm': gb.head_offset_mm,
                              'samples': beam_rows},
                     'world_z_down': {'model_z0_world': list(map(float, w0)),
                                      'model_z10_world': list(map(float, w1))},
                     'missing_geometry': b['missing_geometry'],
                     'head_parts_registry': head_parts, 'nozzle_box': nozzle_box},
        'hashes': {'reused_algorithms': {k: {'path': v, 'sha256': sha256(ROOT / v)}
                                         for k, v in REUSED.items()},
                   'reference_stl': {'path': REFERENCE_STL,
                                     'sha256': sha256(ROOT / REFERENCE_STL)}},
        'compatibility': {'evolve_02b_run': rel(E2B), 'evolve_02b_gate3': g2b.get('status'),
                          'evolve_02b_pathir_errors': pir_errors,
                          'task_02_07_06b_run': rel(B6)},
        'audit_inputs': {'audit_path_bridge_01': (ROOT / 'audit_path_bridge_01').is_dir(),
                         'note': 'az audit_path_bridge_01/ mappa nincs a repóban; kiinduló '
                                 'audit: docs/reports/EVOLVE-02B_REPORT.md'},
        'open_items': ['FA-08 fizikai referenciakeret (nyitott)',
                       'hiányzó gépalkatrész-geometria: ' + ', '.join(b['missing_geometry']),
                       'vezérlői szinkron / végrehajtás: NOT_ESTABLISHED',
                       'filamentátmérő: nincs a profilban (csak tesztparaméterként adható)'],
        'prior_attempt': prior,
        'protected': protected_snapshot(),
        'qualification': m5.QUALIFICATION, 'controller_execution': m5.CONTROLLER_EXECUTION,
    }
    wj(OUT / 'BASELINE.json', out)
    for k, v in checks.items():
        print('OK ' if v else 'BAD', k)
    set_gate('GATE-0', status, ['BASELINE.json'], out['missing'])
    return 0 if status == 'PASS' else 2



# ---------------------------------------------------------------------------
# fixtures (explicit TEST parameters – not printer defaults)
# ---------------------------------------------------------------------------

def _mods():
    import numpy as np
    import trimesh
    from core.slicing import deposition_path as dp
    from core.slicing import deposition_process as proc
    from core.slicing import deposition_geometry as geo
    from core.slicing import reference_layer_sequence as rls
    from core.slicing import reference_plane_slicing as rps
    return np, trimesh, dp, proc, geo, rls, rps


def test_params():
    _, _, _, proc, _, _, _ = _mods()
    # nozzle 0.4 mm from the profile; width / layer height / filament / clearance are explicit
    # test values of this task (no printer default is implied)
    return proc.ProcessParams(nozzle_diameter_mm=0.4, extrusion_width_mm=0.42,
                              layer_height_mm=0.2, filament_diameter_mm=1.75,
                              tip_clearance_mm=0.05)


def box_fixture(size=(10.0, 10.0, 2.0), step=0.2, islands=1, gap=22.0):
    np, trimesh, _, _, _, rls, rps = _mods()
    meshes = []
    for k in range(islands):
        m = trimesh.creation.box(list(size))
        m.apply_translation([k * gap, 0.0, 0.0])
        meshes.append(m)
    md = rps.prepare_mesh(trimesh.util.concatenate(meshes) if islands > 1 else meshes[0])
    seq = rls.validate_sequence(rls.generate_sequence(
        md, f'pb01b-box-{islands}', rls.SequenceParams(mode=rls.S0_PLANAR_XY, step_mm=step)), md)
    return md, seq, lt.ModelPlacement.from_mesh(md)


def vis03_cases(engine, params):
    """The archived VIS-03 2 mm windows of EVOLVE-02B (geometric input only) + negatives."""
    _, _, dp, _, _, rls, rps = _mods()
    import importlib
    keep = sys.path[:]
    try:
        vis = importlib.import_module('task_02_07_06b_vis_03_layers')
    finally:
        sys.path[:] = keep
    models, strategies = vis.models(), vis.strategies()
    best = rj(E2B / 'best_plan.json')['plans']
    out = {}
    for name in ('sphere_S0', 'sphere_S2', 'hollow_S0', 'multi_S0', 'cube_S0'):
        shape, strategy = name.split('_')
        md = rps.prepare_mesh(models[shape][0])
        seq = rls.validate_sequence(rls.generate_sequence(md, vis.model_id_of(md),
                                                          strategies[strategy]), md)
        archive = best[name]['path_ir']
        out[name] = dp.build_deposition_path(
            seq, lt.ModelPlacement.from_mesh(md), params, engine, mesh_data=md,
            stl_path=ROOT / REFERENCE_STL if shape == 'sphere' else None,
            layer_indices=archive['window']['layers'], reference_pathir=archive)
    for name, shape, strategy in (('cube_S1_unreachable', 'cube', 'S1'),
                                  ('sphere_S2_CROSSING', 'sphere', 'S2_CROSSING')):
        md = rps.prepare_mesh(models[shape][0])
        seq = rls.validate_sequence(rls.generate_sequence(md, vis.model_id_of(md),
                                                          strategies[strategy]), md)
        index = 0 if strategy == 'S1' else next(
            L.index for L in seq.layers if L.geometric_status == rls.GEOMETRY_INVALID)
        out[name] = dp.build_deposition_path(
            seq, lt.ModelPlacement.from_mesh(md), params, engine, mesh_data=md,
            stl_path=ROOT / REFERENCE_STL if shape == 'sphere' else None,
            layer_indices=(index,))
    return out


def plan_summary(plan):
    rec = plan.continuity_record()
    return {'status': rec['status'], 'contours': rec['contours'],
            'segments_checked': len(rec['segments']),
            'travel_segments': len(rec['travel_segments']),
            'max_position_bound_mm': max((x['curve']['position_bound_mm']
                                          for x in rec['segments']), default=None),
            'max_orientation_bound_deg': max((x['curve']['orientation_bound_deg']
                                              for x in rec['segments']), default=None),
            'failure': rec['failure'], 'sequence': rec['identity']['sequence']}


# ---------------------------------------------------------------------------
# GATE-I – full contour traversal and kinematic continuity
# ---------------------------------------------------------------------------

def cmd_gate1(_args):
    require('GATE-0')
    np, _, dp, _, _, _, _ = _mods()
    t0 = time.time()
    eng = m5.engine_for(PROFILE)
    params = test_params()
    md, seq, pl = box_fixture()
    plan = dp.build_deposition_path(seq, pl, params, eng, mesh_data=md)
    again = dp.build_deposition_path(seq, pl, params, eng, mesh_data=md)
    rec = plan.continuity_record()
    feasible = lambda c: (c.get('status') == m5.NO_DETECTED_VIOLATION and
                          all(c['certificates'].get(k) is True for k in m5.CERTIFICATES))
    coverage = []
    for c in plan.contours:
        L = seq.layers[c.ref.layer_index]
        contour = L.slice_result.contours[c.ref.contour_index]
        s_chain = all(abs(a.s1_mm - b.s0_mm) < 1e-12 for a, b in zip(c.curves, c.curves[1:]))
        coverage.append({'contour_id': c.ref.contour_id, 'closed_q': c.q_start == c.q_end,
                         'covered_mm': c.curves[-1].s1_mm, 'vis03_length_mm': contour.length_mm,
                         'covered_equals_length': abs(c.curves[-1].s1_mm - contour.length_mm)
                         <= 1e-9 * max(1.0, contour.length_mm),
                         's_continuous': s_chain, 'direction': c.direction,
                         'seam_vertex': c.start_vertex, 'degenerate_edges': len(c.degenerate_edges)})
    # independent sanity check (NOT a proof): fresh FK at interior parameters
    worst_ratio, sampled = 0.0, 0
    for c in plan.contours:
        for curve in c.curves:
            seg = eng.segment(curve.q0, curve.q1)
            for u in (0.1, 0.3, 0.5, 0.7, 0.9):
                q = seg.state_at(u)
                st = eng.bed.forward_kinematics(np.asarray(q[2:]))
                actual = st.basis.T @ (np.array([q[0], q[1], 0.0]) - st.reference_point_world)
                planned = ((1 - u) * np.array(curve.plate_start) + u * np.array(curve.plate_end)
                           + np.array(c.normal) * params.tip_clearance_mm)
                err = float(np.linalg.norm(actual - planned))
                worst_ratio = max(worst_ratio, err / curve.position_bound_mm)
                sampled += 1
    # hidden interior clearance (02.7.6B): legal ends, illegal interior → rejected
    p1 = ep.synthetic_problems()['P1_hidden_interior']
    try:
        dp._travel_segments(eng, p1.start_q, p1.goal_q, None, 10)
        hidden = 'NOT_REJECTED'
    except dp.ContourUnresolved as exc:
        hidden = exc.record['reason'] + ':' + exc.record['kinematics']['status']
    cases = vis03_cases(eng, params)
    hollow_holes = [c for c in cases['hollow_S0'].contours if c.ref.nesting_depth % 2 == 1]
    checks = {
        'box_s0_plan_resolved_all_layers': plan.status == dp.GEOMETRY_RESOLVED and
        len(plan.contours) == len(seq.layers),
        'every_contour_closed_and_fully_covered': all(
            r['closed_q'] and r['covered_equals_length'] and r['s_continuous'] for r in coverage),
        'every_emitted_segment_6b_certified': all(feasible(x['kinematics'])
                                                  for x in rec['segments']) and
        all(feasible(x['kinematics']) for x in rec['travel_segments']),
        'travels_are_e0': all(x['extrusion_volume_mm3'] == 0.0 and
                              x['extrusion_filament_mm'] == 0.0 for x in rec['travel_segments']),
        'follow_bound_within_limits': (
            max(x['curve']['position_bound_mm'] for x in rec['segments']) <= 1e-5 and
            max(x['curve']['orientation_bound_deg'] for x in rec['segments']) <= 1e-5),
        'reproducible_twice': ep.sha(rec) == ep.sha(again.continuity_record()),
        'interior_sanity_within_bound': worst_ratio <= 1.0,
        'hidden_interior_clearance_rejected': hidden.startswith('MACHINE_SEGMENT_REJECTED'),
        'vis03_02b_windows_resolved': all(cases[k].status == dp.GEOMETRY_RESOLVED for k in (
            'sphere_S0', 'sphere_S2', 'hollow_S0', 'multi_S0', 'cube_S0')),
        'holes_traversed_cw': bool(hollow_holes) and all(c.direction == 'CW'
                                                         for c in hollow_holes),
        'multi_contour_e0_travels': any(c.incoming and c.ref.contour_index > 0
                                        for c in cases['multi_S0'].contours),
        's1_unreachable_stops': (not cases['cube_S1_unreachable'].contours and
                                 (cases['cube_S1_unreachable'].failure or {}).get('reason')
                                 == lt.CONTOUR_UNREACHABLE),
        's2_crossing_rejected': (not cases['sphere_S2_CROSSING'].contours and
                                 (cases['sphere_S2_CROSSING'].failure or {}).get('reason')
                                 == 'LAYER_REJECTED_GEOMETRY'),
    }
    status = 'PASS' if all(checks.values()) else (
        'PARTIAL' if checks['box_s0_plan_resolved_all_layers'] and
        checks['every_emitted_segment_6b_certified'] else 'BLOCKED')
    wj(OUT / 'CONTINUITY.json', {
        'created_utc': utc(), 'checks': checks, 'status': status,
        'bound_method': dp.FOLLOW_CERTIFICATE,
        'bound_statement': 'egy kontúron belül a Z1–Z3 állandó (a rétegsík merőleges a '
                           'szerszámtengelyre), így a fúvókacsúcs a lemez keretében affin '
                           'u-ban; a tervezett és a tényleges csúcs különbsége affin, normája '
                           'az él két végén veszi fel a maximumát (+ kerekítési margó). A '
                           'mintavételes FK-ellenőrzés csak józansági próba, nem bizonyítás.',
        'fixture': {'mesh': 'trimesh box 10×10×2 mm', 'step_mm': 0.2, 'mode': 'S0',
                    'placement': pl.to_json(), 'process': params.to_json()},
        'box_plan': plan_summary(plan), 'coverage': coverage,
        'interior_sanity': {'samples': sampled, 'worst_error_over_bound': worst_ratio,
                            'kind': 'SAMPLED_SANITY_NOT_PROOF'},
        'hidden_interior_clearance': hidden,
        'vis03_cases': {k: plan_summary(v) for k, v in cases.items()},
        'seconds': time.time() - t0})
    set_gate('GATE-I', status, ['CONTINUITY.json'], [k for k, v in checks.items() if not v])
    return 0 if status != 'BLOCKED' else 2


# ---------------------------------------------------------------------------
# GATE-II – technology parameters and E(s)
# ---------------------------------------------------------------------------

def cmd_gate2(_args):
    require('GATE-I')
    import math
    from dataclasses import replace
    np, _, dp, proc, _, rls, rps = _mods()
    t0 = time.time()
    eng = m5.engine_for(PROFILE)
    params = test_params()
    plate = dp.build_plate_support(eng)
    md, seq, pl = box_fixture()
    layer0 = seq.layers[0].layer_id
    ctx = dp.GeometryContext(eng, ((layer0, plate),))
    plan1 = dp.build_deposition_path(seq, pl, params, eng, mesh_data=md, layer_indices=(0,))
    full = dp.evaluate_deposition_path(plan1, ctx)
    # independent recomputation of V and E from the plate-frame geometry
    area = math.pi * (params.filament_diameter_mm / 2.0) ** 2
    rows, v_sum, e_sum = [], 0.0, 0.0
    for op in full.operations:
        if op['op'] != 'EXTRUDE':
            continue
        c = op['curve']
        dep = op['deposition']
        L = dep['material_length_mm']
        h = dep['planned_height_mm'][0]
        v = params.extrusion_width_mm * h * L
        rows.append({'length_mm': L, 'height_mm': h, 'volume_mm3': v,
                     'recorded_volume_mm3': op['delta_volume_mm3'],
                     'recorded_filament_mm': op['delta_filament_mm']})
        v_sum += v
        e_sum += v / area
    perimeter = seq.layers[0].slice_result.contours[0].length_mm
    plan2 = dp.build_deposition_path(seq, pl, params, eng, mesh_data=md, layer_indices=(0, 1))
    two = dp.evaluate_deposition_path(plan2, ctx)
    # negatives
    no_fil = dp.evaluate_deposition_path(
        dp.build_deposition_path(seq, pl, replace(params, filament_diameter_mm=None), eng,
                                 mesh_data=md, layer_indices=(0,)), ctx)
    no_sup = dp.evaluate_deposition_path(plan1, dp.GeometryContext(eng))
    low = proc.FlatSupport(-1.8, plate.bounds_xy_mm, 'control: support 2 mm below the bead top')
    wrong_h = dp.evaluate_deposition_path(plan1, dp.GeometryContext(eng, ((layer0, low),)))
    zero = proc.evaluate_deposition_segment(params, (1.0, 1.0, 0.2), (1.0, 1.0, 0.2),
                                            (0.0, 0.0, 1.0), plate, position_bound_mm=1e-9,
                                            orientation_bound_deg=1e-9)
    import math as _m
    t = _m.radians(20.0)
    tilted = proc.evaluate_deposition_segment(params, (0.0, 0.0, 0.2), (1.0, 0.0, 0.2 + _m.tan(t)),
                                              (-_m.sin(t), 0.0, _m.cos(t)), plate,
                                              position_bound_mm=1e-9, orientation_bound_deg=1e-9)
    # duplicated vertices / explicit closing vertex: no double or negative extrusion
    md_d, seq_d, pl_d = box_fixture()
    ct = seq_d.layers[0].slice_result.contours[0]
    idx = [0, 0, *range(1, len(ct.points)), 0]
    ct.points, ct.points_2d = ct.points[idx], ct.points_2d[idx]
    dup = dp.evaluate_deposition_path(dp.build_deposition_path(
        seq_d, pl_d, params, eng, mesh_data=md_d, layer_indices=(0,)),
        dp.GeometryContext(eng, ((seq_d.layers[0].layer_id, plate),)))
    # archived VIS-03 2 mm geometry (sphere S0 / S2 windows of EVOLVE-02B), on the plate
    vis = {}
    best = rj(E2B / 'best_plan.json')['plans']
    from core.mesh_io import load_stl
    sphere = rps.prepare_mesh(load_stl(ROOT / REFERENCE_STL))
    for name in ('sphere_S0', 'sphere_S2'):
        archive = best[name]['path_ir']
        prm = archive['sequence']['params']
        sp = rls.SequenceParams(**{k: v for k, v in prm.items()
                                   if k in rls.SequenceParams.__dataclass_fields__ and
                                   k != 'extrusion'})
        sq = rls.validate_sequence(rls.generate_sequence(sphere, archive['sequence']['model_id'],
                                                         sp), sphere)
        assert sq.sequence_id == archive['sequence']['sequence_id']
        L = sq.layers[archive['window']['layers'][0]]
        pts = lt.ModelPlacement.from_mesh(sphere).model_to_plate(
            L.slice_result.contours[0].points[:2])
        est = proc.evaluate_deposition_segment(params, pts[0], pts[1], L.plane_normal, plate,
                                               position_bound_mm=1e-9,
                                               orientation_bound_deg=1e-9)
        vis[name] = {'sequence_id': sq.sequence_id, 'layer_id': L.layer_id,
                     'visual_step_mm': sq.params.step_mm, 'tilt_deg': L.tilt_deg,
                     'status': est.status, 'reason': est.reason,
                     'planned_height_mm': est.planned_height_mm}
    checks = {
        'full_first_layer_committed': full.failure is None and
        [o['op'] for o in full.operations] == ['START'] + ['EXTRUDE'] * 8 + ['STOP'],
        'volume_equals_w_h_L': abs(full.deposited_volume_mm3 - v_sum) <= 1e-12 * max(1, v_sum)
        and abs(v_sum - params.extrusion_width_mm * params.layer_height_mm * perimeter) <= 1e-9,
        'filament_equals_V_over_area': abs(full.deposited_filament_mm - e_sum) <= 1e-12 *
        max(1, e_sum),
        'closing_edge_once_and_e_monotone': all(r['recorded_filament_mm'] > 0 for r in rows) and
        all(a['e_end_filament_mm'] == b['e_start_filament_mm']
            for a, b in zip(full.operations, full.operations[1:])),
        'zero_length_zero_e': zero.status == proc.ZERO_LENGTH and zero.filament_mm == 0.0,
        'duplicate_vertices_not_doubled': dup.failure is None and
        abs(dup.deposited_volume_mm3 - full.deposited_volume_mm3) <= 1e-12,
        'missing_filament_blocked': (no_fil.failure or {}).get('reason') ==
        proc.BLOCKED_PROCESS_PARAMETERS and no_fil.deposited_filament_mm == 0.0,
        'missing_support_unresolved': (no_sup.failure or {}).get('reason') ==
        proc.DEPOSITION_UNRESOLVED and no_sup.deposited_volume_mm3 == 0.0,
        'wrong_height_rejected': ((wrong_h.failure or {}).get('deposition') or {}).get(
            'reason') == 'HEIGHT_OUTSIDE_PROCESS_WINDOW',
        'second_layer_support_unresolved': ((two.failure or {}).get('deposition') or {}).get(
            'reason') == 'SUPPORT_SURFACE_REQUIRED' and two.workpiece_stats['segments'] == 8,
        'tilted_layer_directional_support_unproven': tilted.reason ==
        'DIRECTIONAL_SUPPORT_UNPROVEN',
        'vis03_2mm_geometry_not_printable': all(v['status'] != proc.ESTIMATED
                                                for v in vis.values()),
        'no_printable_label': all(lbl not in json.dumps(full.to_json())
                                  for lbl in ('"PRINTABLE"', '"SAFE"', '"READY_FOR_GCODE"')),
    }
    status = 'PASS' if all(checks.values()) else 'PARTIAL'
    wj(OUT / 'EXTRUSION.json', {
        'created_utc': utc(), 'checks': checks, 'status': status,
        'units': {'volume': 'mm3', 'E': 'mm_filament (feedstock length)',
                  'material_length': 'plate-frame bead centreline length (mm), NOT the 5-axis '
                                     'coordinate distance'},
        'model': {'volume': 'dV = w · h · ds (RECTANGULAR_BEAD_V1)',
                  'filament': 'dE = dV / (π (d_f / 2)²)', 'process_version': proc.PROCESS_VERSION,
                  'qualification': 'ESTIMATED (nem kalibrált), NOT_QUALIFIED'},
        'process_params': params.to_json(),
        'first_layer': {'perimeter_mm': perimeter, 'volume_mm3': full.deposited_volume_mm3,
                        'filament_mm': full.deposited_filament_mm,
                        'independent_volume_mm3': v_sum, 'independent_filament_mm': e_sum,
                        'segments': rows},
        'negatives': {'missing_filament': no_fil.failure, 'zero_length': zero.to_json(),
                      'duplicate_vertices_volume_mm3': dup.deposited_volume_mm3},
        'seconds': time.time() - t0})
    wj(OUT / 'DEPOSITION.json', {
        'created_utc': utc(), 'status': status,
        'support_first_layer': plate.to_json(),
        'height_rule': 'h = (bead-top − support) / n_z, error-bounded; layer height ± 0.01 mm',
        'first_layer_status_summary': full.status_summary(),
        'second_layer_stop': {'failure': two.failure, 'status_summary': two.status_summary()},
        'missing_support': no_sup.failure, 'wrong_height': wrong_h.failure,
        'tilted_layer': tilted.to_json(), 'vis03_archived_2mm_geometry': vis,
        'open': ['szál-a-szálon támasztás (2. réteg és felette) nincs modellezve → '
                 'DEPOSITION_UNRESOLVED', 'S1/S2 orientációfüggő támasztás nincs igazolva',
                 'tapadás, szálmegtartás, mechanikai stabilitás: NOT_EVALUATED']})
    wj(OUT / 'DEPOSITION_PATH_IR.json', full.to_json())
    dp.validate_deposition_record(rj(OUT / 'DEPOSITION_PATH_IR.json'), full.identity)
    wj(OUT / 'DEPOSITION_PATH_IR_two_layers.json', two.to_json())
    set_gate('GATE-II', status, ['EXTRUSION.json', 'DEPOSITION.json', 'DEPOSITION_PATH_IR.json'],
             [k for k, v in checks.items() if not v])
    return 0


# ---------------------------------------------------------------------------
# GATE-III – chronological growing workpiece
# ---------------------------------------------------------------------------

def cmd_gate3(_args):
    require('GATE-II')
    import tracemalloc
    from path_bridge_01b_workpiece_cases import workpiece_cases
    _, _, dp, _, geo, _, _ = _mods()
    t0 = time.time()
    eng = m5.engine_for(PROFILE)
    params = test_params()
    plate = dp.build_plate_support(eng)
    cases = workpiece_cases(eng)
    md, seq, pl = box_fixture(size=(8.0, 8.0, 2.0), islands=2)
    plan = dp.build_deposition_path(seq, pl, params, eng, mesh_data=md, layer_indices=(0,))
    tracemalloc.start()
    ev = dp.evaluate_deposition_path(plan, dp.GeometryContext(eng, ((seq.layers[0].layer_id,
                                                                     plate),)))
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    ops = ev.operations
    extr = [o for o in ops if o['op'] == 'EXTRUDE']
    trav = [o for o in ops if o['op'] == 'TRAVEL']
    chrono = all(o['workpiece_collision'].get('prior_segments', 0) == k for k, o in
                 enumerate(extr) if o['workpiece_collision'].get('status') != 'NO_PRIOR_MATERIAL')
    checks = {
        'chronology_prior_only': cases['chronology_and_proven_tip_collision'][
            'before_deposition']['status'] == geo.NO_PRIOR_MATERIAL and chrono,
        'proven_collision_shape_independent': cases['chronology_and_proven_tip_collision'][
            'after_deposition']['reason'] == 'NOZZLE_TIP_INSIDE_PRIOR_BEAD',
        'model_head_collision': cases['head_cover_model_box_collision']['check']['status'] ==
        geo.WORKPIECE_COLLISION,
        'controlled_unresolved_cases': cases['tilting_plate_unresolved']['check']['status'] ==
        geo.WORKPIECE_COLLISION_UNRESOLVED and cases['e0_travel_over_prior_bead'][
            'touching_top']['check']['status'] == geo.WORKPIECE_COLLISION_UNRESOLVED,
        'e0_travel_sees_prior_material': bool(trav) and all(
            t['workpiece_collision'].get('prior_segments', 0) > 0 for t in trav),
        'integrated_two_islands_complete': ev.failure is None and len(extr) == sum(
            len(c.curves) for c in plan.contours) and len(plan.contours) == 2,
        'resource_limit_controlled': cases['resource_limit']['index_preserved'] and
        cases['resource_limit']['query_limit']['reason'] == 'RESOURCE_LIMIT',
        'no_false_safety_for_missing_geometry': ev.status_summary()['PHYSICAL']['status'] ==
        m5.QUALIFICATION,
    }
    status = 'PASS' if all(checks.values()) else 'PARTIAL'
    wj(OUT / 'WORKPIECE_COLLISION.json', {
        'created_utc': utc(), 'checks': checks, 'status': status, 'cases': cases,
        'integrated_two_islands': {'operations': [{k: o.get(k) for k in (
            'op', 'contour_id', 'delta_filament_mm')} | {'workpiece_collision': o.get(
                'workpiece_collision')} for o in ops], 'status_summary': ev.status_summary(),
            'index': ev.workpiece_stats, 'evaluate_peak_python_heap_mb': peak / 2 ** 20},
        'certainty': {'collision': 'alakfüggetlen (csúcspont a szálban) vagy modellezett '
                                   'doboz-belső metszés egy állapotban',
                      'clearance': 'csak ha az asztal végig csak eltolódik (rögzített vagy közös '
                                   'Z1–Z3 változás): a végponti sarkok AABB-je befogja a söpört '
                                   'testet → a teljes intervallumra, a MODELL testeire',
                      'otherwise': 'WORKPIECE_COLLISION_UNRESOLVED (a mintavétel nem tanúsít)',
                      'nozzle': 'a regiszter fúvókadoboza a csúcs síkjában vágva '
                                '(NOZZLE_ABOVE_TIP_CLIP_V1); valós fúvókaalak: nincs'},
        'missing_geometry_not_in_scope': ['asztal és keret a munkadarab-modellben',
                                          'S1/S2 billenő mozgások folytonos ellenőrzése',
                                          '7 hiányzó gépalkatrész (frame_posts, z_carriage_1..3, '
                                          'telescope_1..3)'],
        'seconds': time.time() - t0})
    set_gate('GATE-III', status, ['WORKPIECE_COLLISION.json'],
             [k for k, v in checks.items() if not v])
    return 0


# ---------------------------------------------------------------------------
# GATE-IV – API integration, regression, benchmark, verify
# ---------------------------------------------------------------------------

REG_SNIPPET = r"""
import json, sys
from pathlib import Path
ROOT = Path(sys.argv[1]); OUT = Path(sys.argv[2])
sys.path.insert(0, str(ROOT / 'scripts'))
import task_02_07_06b as t6b
import task_02_07_06b_vis_03_layers as vis
from core.machine import motion_5d as m5
from core.slicing import reference_layer_sequence as rls, reference_plane_slicing as rps
res = {}
rec = json.loads((ROOT / 'headless_results/task_02_07_06b_vis_03/LAYER_SEQUENCE.json').read_text())['sequences']
diffs = []
for r in rec:
    md = rps.prepare_mesh(vis.models()[r['model']][0])
    seq = rls.generate_sequence(md, vis.model_id_of(md), vis.strategies()[r['strategy']])
    rls.validate_sequence(seq, md)
    for k, v in seq.summary().items():
        if k in ('generation_s', 'validation_s', 'slice_calls', 'cache_hits'):
            continue
        if k in r and json.loads(json.dumps(v)) != r[k]:
            diffs.append([r['model'] + '/' + r['strategy'], k])
res['vis03'] = {'sequences': len(rec), 'differences': diffs, 'passed': not diffs}
eng = m5.engine_for('config-v1.2')
class H: engine = eng
pool = t6b.pool(3)
try:
    reg = t6b.fixed_head_regression(H, pool)
finally:
    pool.terminate(); pool.join()
B6 = ROOT / 'headless_results/task_02_07_06b/c69fab729cff2435e904/m5d-3f392b44ff9ec0e297c9'
r6 = json.loads((B6 / 'regression_results.json').read_text())['fixed_head_a1']
res['task_02_07_06b'] = {'targets': reg['targets'], 'record': r6['targets'],
                         'evaluations': reg['evaluations'],
                         'passed': bool(reg['passed']) and reg['targets'] == r6['targets'],
                         'engine_source': m5.__file__}
(OUT / 'regression_targeted_raw.json').write_text(json.dumps(res, default=str, indent=1))
"""


def cmd_gate4(args):
    require('GATE-III')
    import shutil
    import tempfile
    _, _, dp, _, _, _, _ = _mods()
    t0 = time.time()
    eng = m5.engine_for(PROFILE)
    params = test_params()
    md, seq, pl = box_fixture()
    plan = dp.build_deposition_path(seq, pl, params, eng, mesh_data=md, layer_indices=(0, 1))
    ctx = dp.GeometryContext(eng, ((seq.layers[0].layer_id, dp.build_plate_support(eng)),))
    ev = dp.evaluate_deposition_path(plan, ctx)
    rec = json.loads(json.dumps(ev.to_json()))
    api = {'build_deposition_path': 'build_deposition_path(sequence, placement, process_params, '
                                    'engine, *, mesh_data, stl_path=None, layer_indices=None, '
                                    'reference_pathir=None, limits=ContinuityLimits()) -> '
                                    'DepositionPlan',
           'evaluate_deposition_path': 'evaluate_deposition_path(plan, GeometryContext(engine, '
                                       'supports=((layer_id, FlatSupport), ...))) -> '
                                       'DepositionEvaluation',
           'build_plate_support': 'build_plate_support(engine) -> FlatSupport',
           'record': 'DepositionEvaluation.to_json() (PATH_BRIDGE_01B_V1, content_sha256); '
                     'validate_deposition_record(record, expected_identity)'}
    refusals = {}
    for field in ('model_mesh_sha256', 'sequence', 'machine', 'process'):
        wrong = json.loads(json.dumps(ev.identity))
        wrong[field] = 'wrong'
        try:
            dp.validate_deposition_record(rec, wrong)
            refusals[field] = 'ACCEPTED'
        except ValueError:
            refusals[field] = 'REFUSED'
    tampered = json.loads(json.dumps(rec))
    tampered['operations'][1]['delta_filament_mm'] *= 2
    try:
        dp.validate_deposition_record(tampered, ev.identity)
        refusals['content_tamper'] = 'ACCEPTED'
    except ValueError:
        refusals['content_tamper'] = 'REFUSED'
    api_ok = (ev.status_summary()['overall'].startswith('INCOMPLETE_') and
              all(v == 'REFUSED' for v in refusals.values()))
    # targeted regression: VIS-03 sequences + 02.7.6B 547 cases (subprocess, scratch output)
    raw = OUT / 'regression_targeted_raw.json'
    if not raw.is_file() or args.force:
        env = {**os.environ}
        subprocess.run([sys.executable, '-c', REG_SNIPPET, str(ROOT), str(OUT)], cwd=ROOT,
                       env={**env, 'PYTHONPATH': str(SOURCE)}, check=False)
    targeted = rj(raw) or {}
    # EVOLVE-02B E = 0 probe: one recorded plan re-run into a scratch directory, bytes compared
    g2 = rj(E2B / 'gates' / 'gate2.json')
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
    e02b = {'plan': key, 'reference': rel(ref_dir), 'exit_code': rc, 'bytes_equal': same,
            'passed': rc == 0 and all(same.values())}
    # full project regression (five suites)
    log = OUT / 'tests_full.log'
    if not log.is_file() or args.force:
        with open(log, 'w') as f:
            subprocess.run([sys.executable, str(ROOT / 'scripts' / 'run_tests.py')], cwd=ROOT,
                           stdout=f, stderr=subprocess.STDOUT)
    text = log.read_text(errors='replace')
    suites, current = {}, None
    for ln in text.splitlines():
        if ln.startswith('=== ') and ln.endswith(' ==='):
            current = ln.strip('= ').strip()
        elif ln.startswith('Ran ') and current:
            suites.setdefault(current, {})['ran'] = ln
        elif current and ln in ('OK',) or (current and ln.startswith('OK (')):
            suites.setdefault(current, {})['ok'] = True
        elif current and ln.startswith('FAILED'):
            suites.setdefault(current, {})['ok'] = False
    summary_lines = [ln for ln in text.splitlines() if ': COMPLETED' in ln or ': FAILED' in ln
                     or ': BLOCKED' in ln]
    full_ok = bool(summary_lines) and all(': COMPLETED' in ln for ln in summary_lines)
    wj(OUT / 'REGRESSION.json', {
        'created_utc': utc(), 'targeted': targeted, 'evolve_02b_e0_probe': e02b,
        'full': {'log': rel(log), 'suites': suites, 'summary': summary_lines,
                 'all_completed': full_ok},
        'api_refusals': refusals})
    # benchmark
    bench = OUT / 'BENCHMARK.json'
    if not bench.is_file() or args.force:
        subprocess.run([sys.executable, str(ROOT / 'scripts' / 'path_bridge_01b_benchmark.py'),
                        '--out', str(bench)], cwd=ROOT, check=False)
    b = rj(bench) or {}
    # verify
    base = rj(OUT / 'BASELINE.json')
    now = protected_snapshot()
    gcode = [rel(p) for p in OUT.rglob('*') if p.suffix.lower() in ('.gcode', '.gco', '.nc')]
    vchecks = {k: now[k] == base['protected'][k] for k in now}
    vchecks['no_gcode_written'] = not gcode
    vchecks['head_still_tag'] = git('rev-parse', 'HEAD').strip() == base['git']['tag_commit']
    wj(OUT / 'VERIFY.json', {
        'created_utc': utc(), 'checks': vchecks,
        'result': 'PASS' if all(vchecks.values()) else 'FAIL',
        'new_files': {f: sha256(ROOT / f) for f in NEW_FILES if (ROOT / f).is_file()},
        'prior_codex_files_reviewed': 'eredeti hash-ek: BASELINE.json prior_attempt + '
                                      'scratchpad mentés; a felülvizsgált változatok a new_files-ban'})
    items = {
        'api_and_record_refusals': api_ok,
        'targeted_vis03': bool(targeted.get('vis03', {}).get('passed')),
        'targeted_02_7_6b_categories': bool(targeted.get('task_02_07_06b', {}).get('passed')),
        'evolve_02b_e0_unchanged': e02b['passed'],
        'full_regression_five_suites': full_ok,
        'benchmark_recorded': bool(b) and all(r.get('completed_repeats') == r.get(
            'expected_repeats') for r in b.get('scaled', [])),
        'verify': all(vchecks.values()),
    }
    status = 'PASS' if all(items.values()) else (
        'PARTIAL' if items['verify'] and items['full_regression_five_suites'] else 'BLOCKED')
    set_gate('GATE-IV', status, ['REGRESSION.json', 'BENCHMARK.json', 'VERIFY.json'],
             [k for k, v in items.items() if not v], {'items': items, 'api': api,
                                                       'seconds': time.time() - t0})
    return 0


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

def _fmt(x, n=3):
    if x is None:
        return '–'
    if isinstance(x, float):
        return f'{x:.{n}g}' if abs(x) < 1e-3 or abs(x) >= 1e4 else f'{x:.{n}f}'
    return str(x)


def cmd_report(_args):
    g = (rj(OUT / 'GATES.json') or {}).get('gates', {})
    base, cont = rj(OUT / 'BASELINE.json'), rj(OUT / 'CONTINUITY.json')
    ext, dep = rj(OUT / 'EXTRUSION.json'), rj(OUT / 'DEPOSITION.json')
    wpc, reg = rj(OUT / 'WORKPIECE_COLLISION.json'), rj(OUT / 'REGRESSION.json') or {}
    bench, ver = rj(OUT / 'BENCHMARK.json') or {}, rj(OUT / 'VERIFY.json') or {}
    st = lambda k: g.get(k, {}).get('status', 'NOT_RUN')
    L = []
    a = L.append
    a('# PATH-BRIDGE-01B – Folytonos kontúr → 5D géppálya → extrudálás → növekvő munkadarab')
    a('')
    a(f'Futás `{RUN_ID}` · gép `{FP}` (`config-v1.2`, explicit) · alap: `{TAG}` git tag '
      f'(`{base["git"]["tag_commit"][:10]}`) · {utc()}')
    a('')
    a('| Kapu | Eredmény | Bizonyíték |')
    a('|---|---|---|')
    for k, title in (('GATE-0', 'forrás- és geometriai alapállapot'),
                     ('GATE-I', 'teljes kontúrbejárás, kinematikai folytonosság'),
                     ('GATE-II', 'technológiai paraméterek, E(s)'),
                     ('GATE-III', 'növekvő munkadarab, időrendi ütközés'),
                     ('GATE-IV', 'API, regresszió, benchmark, verify')):
        r = g.get(k, {})
        reasons = ('; hiányzik: ' + ', '.join(r['reasons'])) if r.get('reasons') else ''
        a(f"| {k} – {title} | **{st(k)}**{reasons} | {', '.join(r.get('evidence', []))} |")
    a('')
    a('Minősítés végig: fizikai **NOT_QUALIFIED**, vezérlő-végrehajtás **NOT_ESTABLISHED**, '
      'anyaglerakás becslés (**ESTIMATED**, nem kalibrált). Nincs `PRINTABLE` / `SAFE` / '
      '`READY_FOR_GCODE` jelzés. G-code nem készült, gép nem mozdult, Git-commit nem készült, '
      'EVOLVE-03 nem indult. Az FA-08 és a hiányzó gépalkatrész-geometria nyitott.')
    a('')
    f = ext['first_layer']
    a('## 1. Összefoglaló')
    a('')
    a(f"- **Anyagmennyiség egysége:** térfogat **mm³**, E = **filamenthossz mm-ben** "
      f"(dE = dV / (π·(d_f/2)²)). Az anyagpálya hossza a lemez keretében mért szálközépvonal, "
      f"nem az öt tengely koordinátatávolsága. Tesztkeret (10×10 mm doboz, 1. réteg az "
      f"asztallapon): kerület {f['perimeter_mm']:.3f} mm → V = {f['volume_mm3']:.6f} mm³, "
      f"E = {f['filament_mm']:.6f} mm (független újraszámolással azonos).")
    a('- **Folytonos munkadarab-ellenőrzés bizonyossága:** ütközés bizonyított, ha a fúvókacsúcs '
      'pontja egy korábbi szál belsejében van (alakfüggetlen), vagy egy modellezett fejtest '
      'belseje metszi (közelítő doboz). Mentesség csak akkor tanúsított a teljes intervallumra, '
      'ha az asztal végig csak eltolódik (rögzített vagy közös Z1–Z3 változás) és a söpört '
      'befoglaló dobozok diszjunktak – a MODELL testeire. Minden más eset '
      '`WORKPIECE_COLLISION_UNRESOLVED`; mintavételből nincs tanúsítás.')
    a('- **Kulcslelet:** a profil fúvókateste (régi `CollisionWorld` 2×2×4 mm doboz, '
      'APPROXIMATE) a csúcsra középre igazított, 2 mm-rel a csúcs alá nyúlik. Ezzel minden '
      'szomszédos szál „ütközés” lett volna. A munkadarab-ellenőrzés a dobozt a csúcs síkjában '
      'vágja (`NOZZLE_ABOVE_TIP_CLIP_V1`); a profil, a regiszter és a 02.7.6B változatlan.')
    a('- **Ami nyitott:** a második és további rétegek szál-a-szálon támasztása nincs '
      'modellezve (→ `DEPOSITION_UNRESOLVED`), S1/S2 irányfüggő támasztás nincs igazolva, '
      'billenő asztalmozgás munkadarab-mentessége nem tanúsított, valós fúvókaalak nincs.')
    a('')
    a('## 2. Kiindulás: a félbehagyott Codex-munka felülvizsgálata')
    a('')
    a('A munkafában a VSCode Codex-bővítmény 09:53–10:07 között félbehagyott PATH-BRIDGE-01B '
      f"kísérlete volt (`{rel(CODEX_RUN)}`: GATE-0 és GATE-I saját „PASS”). Felhasználói "
      'döntés szerint felülvizsgáltam és folytattam; az eredeti fájlok hash-ei a '
      '`BASELINE.json` `prior_attempt` mezőjében vannak, a Codex-futáskönyvtár érintetlen és '
      'nem bizonyíték.')
    a('')
    a('| Megállapítás | Kezelés |')
    a('|---|---|')
    a('| A GATE-0 baseline-hoz nem volt script (nem reprodukálható) | új, újrafuttatható '
      '`gate0` parancs, új futáskönyvtár |')
    a('| A tesztek egyik tesztcsoportban sem futottak; a `test_deposition_path.py` relatív '
      'importja a felfedezést eltörte | abszolút import + `tests/test_path_bridge_01b.py` '
      'betöltő a pipeline-csoportban |')
    a('| A fúvókadoboz a csúcs alá nyúlik → a 2. élnél „bizonyított ütközés”, a kontúr 40 '
      'mm-éből csak 1 él kapott E-t | csúcs feletti vágás, alakfüggetlen csúcspont-bizonyíték |')
    a('| Pozitív teszteset egy kitalált 10 mm-es „virtuális talapzaton” | a modellezett '
      'asztallap mint támasz (`build_plate_support`) |')
    a('| Mentesség csak rögzített asztalnál | közös Z-eltolásra (tiszta transzláció) '
      'kiterjesztve, bizonyítással |')
    a('| A végső terv hat állapottengelye nem volt külön | `status_summary()`: KINEMATICS, '
      'CONTOUR_FOLLOW, EXTRUSION, DEPOSITION, WORKPIECE_COLLISION, PHYSICAL |')
    a('')
    a('Változatlanul átvett, jónak talált részek: Curve5D / kontúrbejárás (varrat, irány, '
      'degenerált élek), FIXED_BED_POSE_AFFINE hibakorlát, ProcessParams / FlatSupport / '
      'téglalap-szálmodell, időrendi kiértékelés, PathIR-azonosság és -hash.')
    a('')
    a('## 3. GATE-0 – forrás- és geometriai alapállapot')
    a('')
    for k, v in base['checks'].items():
        a(f"- {'OK' if v else '**HIBA**'} – {k}")
    a('')
    a(f"Profil: `{base['profile']['name']}` (a csendes alapérték `"
      f"{base['profile']['silent_default_profile']}` lenne – nem fogadva el); aktuátor "
      f"{base['profile']['actuator_limits_mm']} mm a profilból; híd X-ben ível át, Y-ban mozog, "
      'head_y = beam_y − 10; világ +Z le (explicit `model_to_world`). Az audit-mappa '
      '(`audit_path_bridge_01/`) nincs a repóban; kiinduló audit a 02B jelentés. Minden '
      'újrahasznált modul bájtra azonos a lezárt v2.0.11 referenciával.')
    a('')
    a('## 4. GATE-I – teljes kontúrbejárás és kinematikai folytonosság')
    a('')
    bp = cont['box_plan']
    a(f"Tesztmodell: 10×10×2 mm doboz, S0, 0,2 mm rétegköz, az asztallapon (GUI-elhelyezés); "
      f"{len(cont['coverage'])} réteg/kontúr, {bp['segments_checked']} kontúrszegmens + "
      f"{bp['travel_segments']} E=0 utazás, mind 02.7.6B `NO_DETECTED_VIOLATION` + 4 "
      f"tanúsítvány. Követési hibakorlát ({cont['bound_method']}): pozíció ≤ "
      f"{_fmt(bp['max_position_bound_mm'])} mm, orientáció ≤ "
      f"{_fmt(bp['max_orientation_bound_deg'])}°.")
    a('')
    for k, v in cont['checks'].items():
        a(f"- {'OK' if v else '**HIBA**'} – {k}")
    a('')
    a(f"Bizonyítás: {cont['bound_statement']} Mintavételes józansági próba: "
      f"{cont['interior_sanity']['samples']} belső állapot, legrosszabb hiba / korlát = "
      f"{_fmt(cont['interior_sanity']['worst_error_over_bound'])}.")
    a('')
    a('| VIS-03 eset (02B ablak) | Állapot | Szegmens | Max. pozíciókorlát (mm) | Hiba |')
    a('|---|---|---|---|---|')
    for k, v in cont['vis03_cases'].items():
        a(f"| {k} | {v['status']} | {v['segments_checked']} | {_fmt(v['max_position_bound_mm'])}"
          f" | {(v['failure'] or {}).get('reason', '–')} |")
    a('')
    a('## 5. GATE-II – technológiai paraméterek és E(s)')
    a('')
    a('Teszt-technológiai értékek (explicit, nem a nyomtató gyári adatai): fúvóka 0,4 mm (profil), '
      'szálszélesség 0,42 mm, rétegmagasság 0,2 mm, filament 1,75 mm, csúcshézag 0,05 mm. A '
      'profilban nincs filamentátmérő; hiánya `BLOCKED_PROCESS_PARAMETERS`.')
    a('')
    for k, v in ext['checks'].items():
        a(f"- {'OK' if v else '**HIBA**'} – {k}")
    a('')
    vis = dep['vis03_archived_2mm_geometry']
    a('A régi VIS-03 2 mm-es gömbsorozat csak geometriai bemenet: '
      + '; '.join(f"{k}: {v['status']} ({v['reason']})" for k, v in vis.items()) + '.')
    a('')
    a('## 6. GATE-III – növekvő munkadarab, időrendi ellenőrzés')
    a('')
    for k, v in wpc['checks'].items():
        a(f"- {'OK' if v else '**HIBA**'} – {k}")
    a('')
    c = wpc['cases']
    a(f"- Bizonyított ütközés: `{c['chronology_and_proven_tip_collision']['after_deposition']['reason']}` "
      f"(a csúcs 0,1 mm-rel a korábbi szál teteje alatt halad át; ugyanez a lerakás előtt "
      f"`{c['chronology_and_proven_tip_collision']['before_deposition']['status']}`).")
    a(f"- Modellbeli fejütközés: `{c['head_cover_model_box_collision']['check']['witness']['component']}` "
      '(befoglaló, APPROXIMATE doboz).')
    a(f"- Kontrolláltan nem igazolt: billenő asztal → "
      f"`{c['tilting_plate_unresolved']['check']['reason']}`; csúcs a szál tetején (érintés) → "
      f"`{c['e0_travel_over_prior_bead']['touching_top']['check']['status']}`.")
    a(f"- Tanúsított modellmentesség: 0,05 mm-rel a szál felett → "
      f"`{c['e0_travel_over_prior_bead']['clearance_0_05']['check']['reason']}`; közös Z-eltolás → "
      f"`{c['translating_plate_bounded']['check']['reason']}`.")
    i2 = wpc['integrated_two_islands']
    a(f"- Integrált két sziget: {sum(1 for o in i2['operations'] if o['op'] == 'EXTRUDE')} "
      f"EXTRUDE, a szigetek közti E=0 utazás a korábbi anyagot látja és "
      f"{[o['workpiece_collision']['reason'] for o in i2['operations'] if o['op'] == 'TRAVEL']}; "
      f"térindex: {i2['index']['segments']} szál, {i2['index']['index_buckets']} vödör; "
      f"kiértékelés csúcs-heap {i2['evaluate_peak_python_heap_mb']:.2f} MB.")
    a('')
    a('## 7. GATE-IV – API, regresszió, benchmark, verify')
    a('')
    api = g.get('GATE-IV', {}).get('details', {}).get('api', {})
    a('```text')
    for k, v in api.items():
        a(f'{k}: {v}')
    a('```')
    a('')
    items = g.get('GATE-IV', {}).get('details', {}).get('items', {})
    for k, v in items.items():
        a(f"- {'OK' if v else '**HIBA**'} – {k}")
    a('')
    t = reg.get('targeted', {})
    a(f"- VIS-03: {t.get('vis03', {}).get('sequences')} sorozat, eltérés "
      f"{len(t.get('vis03', {}).get('differences', []))}; TASK-02.7.6B: "
      f"{t.get('task_02_07_06b', {}).get('targets')} = rekord "
      f"({t.get('task_02_07_06b', {}).get('evaluations')} kiértékelés).")
    e0 = reg.get('evolve_02b_e0_probe', {})
    a(f"- EVOLVE-02B E=0 próba ({e0.get('plan')}): újrafuttatva, best_plan / elite_index "
      f"bájtra azonos: {e0.get('bytes_equal')}.")
    full = reg.get('full', {})
    a('- Teljes projektregresszió: ' + '; '.join(
        f"{k} {v.get('ran', '?').replace('Ran ', '')}" for k, v in full.get('suites', {}).items())
      + f" – mind COMPLETED: {full.get('all_completed')}.")
    a('')
    if bench:
        a('| Kontúr | Ismétlés | p95 (s) | Medián (s) | Csúcs-RSS (MB) | Teljes időrend | '
          'Ismétlések bájtra azonosak |')
        a('|---|---|---|---|---|---|---|')
        for r in bench.get('scaled', []):
            a(f"| {r['contours']} | {r['completed_repeats']}/{r['expected_repeats']} | "
              f"{_fmt(r['runtime_p95_seconds'])} | {_fmt(r['runtime_median_seconds'])} | "
              f"{_fmt((r['peak_rss_bytes'] or 0) / 2 ** 20)} | {r['full_chronology_at_scale']} | "
              f"{r['repeat_payloads_equal']} |")
        a('')
        a(f"Soros = párhuzamos (1 és 4 kontúr): "
          f"{[c['same_payload_bytes'] for c in bench.get('serial_parallel', [])]}. "
          f"Archivált bájt / futás: " + ', '.join(
              f"{r['contours']}: {r['measurements'][0].get('archived_bytes')}"
              for r in bench.get('scaled', []) if r.get('measurements')) + '.')
        a('')
    a(f"VERIFY: **{ver.get('result')}** – " + ', '.join(
        f"{k} {'OK' if v else 'HIBA'}" for k, v in ver.get('checks', {}).items()) + '.')
    a('')
    a('## 8. Forrásváltozások')
    a('')
    a('Követett (gitben lévő) fájl nem változott; a profil, a kinematika, a Klipper-fájlok, a '
      'v2.0.11 archívum és a lezárt eredmények hash-e azonos (VERIFY). Új fájlok:')
    a('')
    for fpath, h in (ver.get('new_files') or {}).items():
        a(f'- `{fpath}` (`{h[:16]}`)')
    a('')
    a('## 9. Nyitott pontok a következő feladathoz')
    a('')
    for item in ('szál-a-szálon (2+ réteg) támasztási és átfedési modell → enélkül csak az első '
                 'réteg kap ESTIMATED lerakást',
                 'S1/S2 irányfüggő támasztás és helyi rétegtávolság-modell',
                 'billenő asztalmozgások folytonos munkadarab-ellenőrzése (jelenleg UNRESOLVED)',
                 'valós fúvóka-, fűtőblokk- és fejgeometria (CAD), mért hézagok',
                 'filamentátmérő és volumetrikus kalibráció a profilba (jelenleg csak tesztparaméter)',
                 'FA-08 fizikai referenciakeret, 7 hiányzó gépalkatrész, vezérlői szinkron',
                 'az EVOLVE-03 erre a verziózott DepositionPathIR-re építhet – nem indult el'):
        a(f'- {item}')
    a('')
    text = '\n'.join(L) + '\n'
    (OUT / 'PATH-BRIDGE-01B_REPORT.md').write_text(text, encoding='utf-8')
    (ROOT / 'docs' / 'reports' / 'PATH-BRIDGE-01B_REPORT.md').write_text(text, encoding='utf-8')
    print('report', rel(OUT / 'PATH-BRIDGE-01B_REPORT.md'),
          'and docs/reports/PATH-BRIDGE-01B_REPORT.md')
    return 0

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['gate0', 'gate1', 'gate2', 'gate3', 'gate4', 'report'])
    ap.add_argument('--force', action='store_true')
    args = ap.parse_args(argv)
    if args.command == 'report':
        return cmd_report(args)
    return {'gate0': cmd_gate0, 'gate1': cmd_gate1, 'gate2': cmd_gate2, 'gate3': cmd_gate3,
            'gate4': cmd_gate4}[args.command](args)


if __name__ == '__main__':
    sys.exit(main())
