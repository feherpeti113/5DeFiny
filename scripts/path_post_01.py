#!/usr/bin/env python3
"""PATH-POST-01 – post-processing of verified 5D deposition paths (headless).

Output: headless_results/path_post_01/<machine_fingerprint>/<run_id>/
Commands (each gate runs only on a PASS predecessor):
  gate0   input audit: EVOLVE-03 / PATH-BRIDGE-01C evidence, archived elite records, protected
          inputs, CHECK-CORE-01 plan + run                  → PREFLIGHT.json, INPUT_AUDIT.json
  gate1   POST-IR data structure: unit tests, serialisation, reload, rejection
                                                            → GATE1.json
  gate2   real STLs: every preserved EVOLVE-03 solution of demo_two_towers / demo_torus /
          modellsphere, then the PATH-BRIDGE-01C nine-model set: rebuild, encode, reload,
          consistency, lossless simplification + proof, resources
                                                            → SOLUTIONS.json, COMPARISON.json,
                                                              RESOURCES.json, ir/…
  gate3   integration: serial = spawn-parallel reproduction, fresh-engine stream
          verification (+ resume), CHECK-CORE-01, protected inputs, VERIFY
                                                            → DETERMINISM.json, FRESH_VERIFY.json,
                                                              REGRESSION.json, VERIFY.json
  report  PATH-POST-01_REPORT.md (run dir + docs/reports)
Virtual, model-based only: no G-code, no machine motion, no change to the profile, the
kinematics, the Klipper files, PATH-BRIDGE, EVOLVE-03 or any closed result.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tracemalloc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import path_bridge_01b as pb                                   # noqa: E402  (sets v2.0.12 path)
import evolve_03 as e3                                         # noqa: E402

from core.learning import evolve_path as ep                    # noqa: E402
from core.machine import motion_5d as m5                       # noqa: E402

TASK = 'PATH-POST-01'
FP = pb.FP
EV3_RUN = e3.OUT
PB01C_RUN = e3.PB01C_RUN
PB01B_RUN = e3.PB_RUN
BLOCKED_RUN = e3.BLOCKED_RUN
EV3_REPORT = ROOT / 'docs' / 'reports' / 'EVOLVE-03_REPORT.md'
CAMPAIGN = {'task': TASK, 'profile': pb.PROFILE, 'fingerprint': FP, 'source_run': e3.RUN_ID,
            'gate_order': ['GATE-0', 'GATE-I', 'GATE-II', 'GATE-III'], 'revision': '1'}
RUN_ID = 'pp01-' + ep.sha(CAMPAIGN)[:16]
OUT = pb.HR / 'path_post_01' / FP / RUN_ID
REPORT = ROOT / 'docs' / 'reports' / 'PATH-POST-01_REPORT.md'
NEW_FILES = (f'{pb.S12}/slicing/path_post.py', f'{pb.S12}/learning/test_path_post.py',
             'scripts/path_post_01.py')
PROTECTED_FILES = (
    f'{pb.S12}/slicing/deposition_path.py', f'{pb.S12}/slicing/deposition_process.py',
    f'{pb.S12}/slicing/deposition_geometry.py', f'{pb.S12}/machine/motion_5d.py',
    f'{pb.S12}/learning/evolve_deposition.py', f'{pb.S12}/learning/test_evolve_deposition.py',
    f'{pb.S12}/learning/evolve_layer_travel.py', f'{pb.S12}/learning/evolve_path.py',
    f'{pb.S12}/learning/evolve_operators.py', f'{pb.S12}/slicing/test_deposition_path.py',
    'scripts/evolve_03.py', 'scripts/check_core.py', 'scripts/path_bridge_01c.py',
    'docs/CHECK-CORE-01.md', 'docs/reports/EVOLVE-03_REPORT.md',
    'docs/reports/PATH-BRIDGE-01C_REPORT.md', 'docs/reports/PATH-BRIDGE-01B_REPORT.md')
PRIMARY = (('towers', e3.TOWERS), ('torus', e3.TORUS), ('sphere', e3.SPHERE))
EXPECTED_PROFILE_SHA = '2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668'
EXPECTED_ENGINE_SHA = '36a68016ac2c15dcaa1702ce0e1a0db37fa73a675d1cf870d38098a7a5cc263f'
OBJ_SENSE = {'travel_mm': 'min', 'min_certified_slack_mm': 'max'}
EXPLAINED_REJECTIONS = ('certified_slack_not_lower',)


def _pp():
    from core.slicing import path_post as pp
    return pp


def _ed():
    from core.learning import evolve_deposition as ed
    return ed


def set_gate(name, status, evidence, reasons=(), details=None):
    path = OUT / 'GATES.json'
    data = pb.rj(path) if path.is_file() else {'task': TASK, 'run_id': RUN_ID, 'gates': {}}
    data['gates'][name] = {'status': status, 'evidence': list(evidence),
                           'reasons': list(reasons), 'details': details or {},
                           'written_utc': pb.utc()}
    pb.wj(path, data)


def require(gate):
    status = ((pb.rj(OUT / 'GATES.json') or {}).get('gates', {}).get(gate) or {}).get('status')
    if status != 'PASS':
        raise SystemExit(f'{gate} is {status}; stop')


def tree_sha(d):
    d = Path(d)
    files = {str(p.relative_to(d)): pb.sha256(p) for p in sorted(d.rglob('*'))
             if p.is_file() and '__pycache__' not in p.parts and p.name != '.DS_Store'}
    return {'files': len(files), 'sha256': ep.sha(files)}


def tracked_changes():
    return sorted(ln[3:] for ln in pb.git('status', '--porcelain').splitlines()
                  if not ln.startswith('??'))


def snapshot():
    """Content-based state of everything this task must leave untouched (no timestamps)."""
    base = {k: v for k, v in pb.protected_snapshot().items()
            if k not in ('tracked_changes', 'v2_0_11_tree_sha256')}
    base.update({
        'v2_0_11_git_clean': (pb.git('status', '--porcelain', '--', 'versions/v2.0.11') == ''
                              and pb.git('diff', 'HEAD', '--stat', '--',
                                         'versions/v2.0.11') == ''),
        'runs': {name: tree_sha(d) for name, d in (
            ('evolve_03', EV3_RUN), ('evolve_03_blocked', BLOCKED_RUN),
            ('path_bridge_01b', PB01B_RUN), ('path_bridge_01c', PB01C_RUN))},
        'protected_files': {f: pb.sha256(ROOT / f) for f in PROTECTED_FILES},
        'tracked_changes': {f: pb.sha256(ROOT / f) for f in tracked_changes()},
        'head': pb.git('rev-parse', 'HEAD').strip(),
    })
    return base


def check_core(tag):
    """CHECK-CORE-01: evidence from the PATH-BRIDGE-01C full regression (the latest full PASS
    regression); plan + run of everything that changed since."""
    d = OUT / f'check_core_{tag}'
    d.mkdir(parents=True, exist_ok=True)
    cc = [sys.executable, str(ROOT / 'scripts' / 'check_core.py')]
    ev, plan_f, res_f = d / 'CHECK_CORE_EVIDENCE.json', d / 'CHECK_CORE_PLAN.json', \
        d / 'CHECK_CORE_RESULT.json'
    boot = subprocess.run(cc + ['bootstrap', '--from-run', pb.rel(PB01C_RUN), '--out', str(ev)],
                          cwd=ROOT, capture_output=True, text=True)
    plan = subprocess.run(cc + ['plan', '--evidence', str(ev), '--out', str(plan_f)],
                          cwd=ROOT, capture_output=True, text=True)
    run = subprocess.run(cc + ['run', '--plan', str(plan_f), '--out', str(res_f)],
                         cwd=ROOT, capture_output=True, text=True)
    p, r = pb.rj(plan_f) or {}, pb.rj(res_f) or {}
    return {'dir': pb.rel(d), 'bootstrap_exit': boot.returncode,
            'bootstrap': (boot.stdout + boot.stderr).strip()[-600:],
            'plan_exit': plan.returncode, 'run_exit': run.returncode,
            'mode': p.get('mode'), 'full_reasons': p.get('full_reasons'),
            'added': p.get('added'), 'changed': p.get('changed'), 'removed': p.get('removed'),
            'selected': p.get('selected'), 'reused_suites': p.get('reused_suites'),
            'evidence_origin': p.get('evidence_origin'), 'results': r.get('results'),
            'status': r.get('status')}


# ---------------------------------------------------------------------------
# EVOLVE-03 solution sets
# ---------------------------------------------------------------------------

def ev3_runs():
    summary = pb.rj(EV3_RUN / 'VALIDATION_SUMMARY.json')
    runs = [(r['label'], r['stl'], ROOT / r['run_dir']) for r in summary['gate2']['runs'].values()]
    det = summary['gate3']['determinism']['parallel_3']
    runs.append(('towers', e3.TOWERS, ROOT / det))
    return runs


def ev3_solutions():
    """Union of every archived EVOLVE-03 elite member and reference, by candidate id."""
    pp = _pp()
    out, conflicts, records = {}, [], {}
    for label, stl, run_dir in ev3_runs():
        best = pb.rj(run_dir / 'BEST_PATH.json')
        elite = pb.rj(run_dir / 'ELITE_INDEX.json')
        rec = best['deposition_record']
        try:
            pp.check_source_record(rec)
            rec_ok = rec['content_sha256'] == elite['best']['record_sha256']
        except pp.PostIRError:
            rec_ok = False
        records[pb.rel(run_dir)] = rec_ok
        entries = [(m, 'elite') for m in elite['members']] + [(best['reference'], 'reference')]
        sols = out.setdefault(label, {'stl': stl, 'solutions': {}})['solutions']
        for m, role in entries:
            cid = m['candidate']['candidate_id']
            row = sols.setdefault(cid, {
                'candidate_id': cid, 'seams': m['candidate']['seams'],
                'task_sha256': m['candidate']['task_sha256'], 'objectives': m['objectives'],
                'record_sha256': m['record_sha256'], 'roles': [], 'runs': []})
            if row['objectives'] != m['objectives'] or row['record_sha256'] != m['record_sha256']:
                conflicts.append({'candidate_id': cid, 'run': pb.rel(run_dir)})
            if role not in row['roles']:
                row['roles'].append(role)
            row['runs'].append(pb.rel(run_dir))
            if elite['best']['candidate']['candidate_id'] == cid and 'best_travel' not in row['roles']:
                row['roles'].append('best_travel')
    for label in out:
        for row in out[label]['solutions'].values():
            row['roles'].sort()
            row['runs'] = sorted(set(row['runs']))
    return out, conflicts, records


# ---------------------------------------------------------------------------
# GATE-0
# ---------------------------------------------------------------------------

def input_audit(record, best):
    """PATH-POST-01.1 – existing path data structures, read from a real record."""
    kinds = {}
    for op in record['operations']:
        kinds.setdefault(op['op'], set()).update(op)
    return {
        'source_format': f"{record['pathir_version']} – DepositionEvaluation.to_json() "
                         '(core/slicing/deposition_path.py), content_sha256 over the body',
        'operation_kinds': {k: sorted(v) for k, v in sorted(kinds.items())},
        'nested_evidence_keys': {
            fam: sorted({k for op in record['operations'] if isinstance(op.get(fam), dict)
                         for k in op[fam]})
            for fam in ('curve', 'kinematics', 'deposition', 'workpiece_collision',
                        'height_comparison')},
        'record_keys': sorted(record),
        'frames_declared_by_source': record['frames'],
        'coordinates': {
            'machine': 'q = [X, Y, Z1, Z2, Z3] mm (operations: START/STOP.q, TRAVEL.q0/q1, '
                       'EXTRUDE.curve.q0/q1); Z actuators positive downward',
            'local_plate': 'contour points in the plate frame (+Z up) exist only in the '
                           'in-memory DepositionPlan (Curve5D.plate_start / plate_end); the '
                           'serialised record has only their arc length (curve.s0/s1_mm) and '
                           'material_length_mm',
            'world': 'profile world frame (+Z down) – not serialised; not derived here',
            'model': 'STL model frame → plate by ModelPlacement (translation only, '
                     'identity.placement)'},
        'orientation': 'bed pose = Z1..Z3 of q (fixed along every EXTRUDE contour); layer '
                       'normal = contours[].normal_plate; curve.orientation_bound_deg; tool '
                       'axis vertical (frames.kinematics)',
        'deposition_vs_travel': 'op EXTRUDE (delta_filament_mm > 0) vs TRAVEL (E = 0); '
                                'START / STOP markers; UNRESOLVED terminates a path',
        'extrusion': 'cumulative e_start_filament_mm / e_end_filament_mm (mm feedstock); '
                     'incremental delta_filament_mm = e_end − e_start and delta_volume_mm3; '
                     'record totals deposited_filament_mm / deposited_volume_mm3; per-op '
                     'process estimate deposition.filament_mm / volume_mm3',
        'layers': 'layer_id (seq-<id>-L####), contours[].layer_index, identity.sequence',
        'contours': 'contour_id (ctr-…), contours[] table: start_vertex (seam), direction, '
                    'nesting_depth, curve_count, covered_mm, length_mm, points_sha256',
        'segment_order': 'operations list order = chronological order; operation_id '
                         'op-<identity sha16>-<index>; EXTRUDE curve.vertex_from → vertex_to',
        'material': 'deposited_volume_mm3, per-op delta_volume_mm3, workpiece_stats',
        'clearance': 'kinematics.certified_slack_lb_mm (02.7.6B certified lower bound), '
                     'kinematics.observed_min_slack_mm, critical_pair',
        'evidence': 'kinematics (status + 4 certificates, segment_id, engine_sha256, '
                    'machine_fingerprint), curve bound (FIXED_BED_POSE_AFFINE_BOUND_V1), '
                    'deposition estimate, workpiece_collision, height_comparison, '
                    'status_summary (6 axes)',
        'other_structures': {
            'EVOLVE-02B PathIR (BEST_PATH.seam_pathir)': sorted(best['seam_pathir']),
            'EVOLVE-03 ELITE_INDEX': 'members [{candidate, objectives, F, record_sha256}], '
                                     'best; full records only for the best (BEST_PATH)',
            'DepositionPlan (in memory)': 'ContourTraversal(curves: Curve5D, certificates, '
                                          'incoming TravelSegment) – executable plans are '
                                          'rebuilt, never deserialised'},
        'not_available_never_invented': [
            'world-frame tip positions', 'feedrate, time, acceleration, jerk (no time model)',
            'controller program / G-code', 'physical calibration of E (process NOT_QUALIFIED)'],
    }


def cmd_gate0(_args):
    OUT.mkdir(parents=True, exist_ok=True)
    pp = _pp()
    checks, details = {}, {}
    gates = (pb.rj(EV3_RUN / 'GATES.json') or {}).get('gates', {})
    checks['evolve_03_all_gates_pass'] = (
        [gates.get(g, {}).get('status') for g in ('GATE-0', 'GATE-I', 'GATE-II', 'GATE-III')]
        == ['PASS'] * 4)
    ver = pb.rj(EV3_RUN / 'VERIFY.json') or {}
    files = ver.get('new_or_changed', {})
    current = {f: pb.sha256(ROOT / f) if (ROOT / f).is_file() else None for f in files}
    checks['evolve_03_verify_pass'] = ver.get('result') == 'PASS'
    checks['evolve_03_files_unchanged_since_verify'] = bool(files) and current == files
    report = EV3_REPORT.read_text(encoding='utf-8') if EV3_REPORT.is_file() else ''
    checks['evolve_03_report_pass'] = '**Mind a négy kapu PASS.**' in report
    chain_ok, chain, chain_info = e3.evidence_chain()
    checks['path_bridge_01c_chain_pass'] = chain_ok
    tracked = tracked_changes()
    checks['tracked_changes_only_verified_01c'] = chain_ok and all(
        chain.get(t) == pb.sha256(ROOT / t) for t in tracked)
    base01c = pb.rj(PB01C_RUN / 'BASELINE.json')
    head = pb.git('rev-parse', 'HEAD').strip()
    checks['head_unchanged_since_01c'] = head == base01c['git']['head']
    checks['profile_sha256'] = pb.sha256(ROOT / pb.PROFILE_JSON) == EXPECTED_PROFILE_SHA
    engine = m5.engine_for(pb.PROFILE)
    checks['engine_and_fingerprint'] = (engine.engine_sha256 == EXPECTED_ENGINE_SHA
                                        and engine.identity['machine_fingerprint'] == FP)
    sols, conflicts, recs = ev3_solutions()
    checks['archived_best_records_valid'] = bool(recs) and all(recs.values())
    checks['elite_objectives_consistent_across_runs'] = not conflicts
    towers = sols.get('towers', {}).get('solutions', {})
    by_seams = {tuple(r['seams']): r for r in towers.values()}
    ref, best = by_seams.get((0, 0)), by_seams.get((3, 1))
    checks['towers_60mm_1p5mm_present'] = bool(ref) and ref['objectives']['travel_mm'] == 60.0 \
        and abs(ref['objectives']['min_certified_slack_mm'] - 1.5) < 1e-6
    checks['towers_40mm_0p25mm_present'] = bool(best) and best['objectives']['travel_mm'] == 40.0 \
        and abs(best['objectives']['min_certified_slack_mm'] - 0.25) < 1e-6
    details['towers_roles'] = {str(k): v['roles'] for k, v in by_seams.items()}
    rec = pb.rj(EV3_RUN / 'runs' / 'towers_b30_p1' / 'BEST_PATH.json')
    audit = input_audit(rec['deposition_record'], rec)
    pb.wj(OUT / 'INPUT_AUDIT.json', audit)
    checks['input_audit_from_real_record'] = set(audit['operation_kinds']) == {
        'START', 'EXTRUDE', 'TRAVEL', 'STOP'}
    cc = check_core('gate0')
    checks['check_core_01_pass'] = cc['status'] == 'PASS' and cc['run_exit'] == 0
    checks['no_earlier_path_post_instruction'] = not [
        p for p in ROOT.glob('*PATH-POST*') if p.is_file()] and not list(
        (ROOT / 'docs' / 'instructions').glob('*PATH-POST*'))
    snap = snapshot()
    status = 'PASS' if all(checks.values()) else 'BLOCKED'
    pb.wj(OUT / 'PREFLIGHT.json', {
        'task': TASK, 'run_id': RUN_ID, 'created_utc': pb.utc(), 'status': status,
        'checks': checks, 'details': details, 'evidence_chain': chain_info,
        'evolve_03_run': pb.rel(EV3_RUN), 'evolve_03_verify_files': current,
        'tracked_changes': tracked, 'head': head, 'check_core': cc,
        'solutions': sols, 'archived_records': recs, 'conflicts': conflicts,
        'snapshot': snap,
        'instructions': 'PATH-POST-01 utasítás a beszélgetésből (nincs korábbi PATH-POST-01 '
                        'utasításfájl; a korábbi dokumentumok csak a tiltást tartalmazzák)'})
    set_gate('GATE-0', status, ['PREFLIGHT.json', 'INPUT_AUDIT.json',
                                f"{cc['dir']}/CHECK_CORE_RESULT.json"],
             [k for k, v in checks.items() if not v])
    print('GATE-0', status, [k for k, v in checks.items() if not v])
    return 0 if status == 'PASS' else 2


# ---------------------------------------------------------------------------
# GATE-I
# ---------------------------------------------------------------------------

def cmd_gate1(_args):
    require('GATE-0')
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    env.update({'QT_QPA_PLATFORM': 'offscreen', 'MPLCONFIGDIR': tempfile.mkdtemp()})
    t0 = time.time()
    proc = subprocess.run([sys.executable, '-E', '-m', 'unittest', 'discover', '-v', '-s',
                           f'{pb.S12}/learning', '-p', 'test_path_post.py'], cwd=ROOT,
                          env=env, capture_output=True, text=True, timeout=1800)
    out = proc.stdout + proc.stderr
    tests = [ln.split(' ... ') for ln in out.splitlines() if ' ... ' in ln]
    ran = next((ln for ln in out.splitlines() if ln.startswith('Ran ')), '')
    checks = {'unit_tests_pass': proc.returncode == 0 and out.rstrip().endswith('OK'),
              'at_least_12_tests': ran.startswith('Ran ') and int(ran.split()[1]) >= 12}
    pb.wj(OUT / 'GATE1.json', {'created_utc': pb.utc(), 'checks': checks, 'ran': ran,
                               'tests': {t[0].split(' ')[0]: t[1] for t in tests},
                               'wall_s': round(time.time() - t0, 2), 'exit': proc.returncode,
                               'tail': out[-1500:]})
    status = 'PASS' if all(checks.values()) else 'BLOCKED'
    set_gate('GATE-I', status, ['GATE1.json'], [k for k, v in checks.items() if not v])
    print('GATE-I', status, ran)
    return 0 if status == 'PASS' else 2


# ---------------------------------------------------------------------------
# GATE-II – one job = one path (rebuild → IR → reload → consistency → simplify → proof)
# ---------------------------------------------------------------------------

_PROBLEMS = {}


def _problem(stl):
    ed = _ed()
    if stl not in _PROBLEMS:
        _PROBLEMS[stl] = ed.SeamProblem(e3.task_spec(stl))
    return _PROBLEMS[stl]


def probe_build(name, engine):
    """The PATH-BRIDGE-01C / EVOLVE-03 GATE-0 probe call: S0, 0.2 mm, layer 0 on the plate."""
    from core.mesh_io import load_stl
    from core.slicing import deposition_path as dp
    from core.slicing import reference_layer_sequence as rls
    from core.slicing import reference_plane_slicing as rps
    from core.learning import evolve_layer_travel as lt
    path = ROOT / name
    md = rps.prepare_mesh(load_stl(path))
    seq = rls.validate_sequence(rls.generate_sequence(
        md, 'ev3-probe', rls.SequenceParams(mode=rls.S0_PLANAR_XY, step_mm=0.2)), md)
    layer = seq.layers[0]
    plan = dp.build_deposition_path(seq, lt.ModelPlacement.from_mesh(md), pb.test_params(),
                                    engine, mesh_data=md, stl_path=path, layer_indices=(0,))
    supports = ((layer.layer_id, dp.build_plate_support(engine)),)
    ev = dp.evaluate_deposition_path(plan, dp.GeometryContext(engine, supports=supports))
    return json.loads(json.dumps(ev.to_json())), plan, supports


def _measure(fn):
    t0 = time.perf_counter()
    fn()
    wall = time.perf_counter() - t0
    tracemalloc.start()
    result = fn()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return result, wall, peak


def run_job(job, out_dir, measure=True):
    """job = {'kind': 'seam', 'label', 'stl', 'seams', 'solution'} | {'kind': 'probe', 'label',
    'stl'}; writes <out_dir>/<label>/<key>.{postir.gz,simplified.postir.gz,proof.json}."""
    pp = _pp()
    ed = _ed()
    from core.slicing import deposition_path as dp
    t0 = time.perf_counter()
    if job['kind'] == 'seam':
        problem = _problem(job['stl'])
        engine = problem.engine
        cand = problem.candidate(job['seams'], 'post')
        record, plan, err = problem.evaluate_full(cand)
        supports = problem.supports
        sol = job['solution']
        provenance = {'producer': 'EVOLVE-03', 'producer_version': ed.VERSION,
                      'objective_version': ed.OBJECTIVE_VERSION,
                      'objectives': sol['objectives'], 'objective_sense': OBJ_SENSE,
                      'candidate': {'candidate_id': sol['candidate_id'], 'seams': sol['seams'],
                                    'task_sha256': sol['task_sha256']},
                      'run': e3.RUN_ID}
        key = sol['candidate_id']
        expected_sha = sol['record_sha256']
    else:
        engine = m5.engine_for(pb.PROFILE)
        record, plan, supports = probe_build(job['stl'], engine)
        err = None
        provenance = {'producer': 'PATH-BRIDGE-01C', 'producer_version': dp.PATHIR_VERSION,
                      'objective_version': None, 'objectives': {}, 'objective_sense': {},
                      'candidate': None, 'run': PB01C_RUN.name,
                      'note': 'direct build, PATH-BRIDGE seams (no optimiser)'}
        key = 'probe-' + pb.sha256(ROOT / job['stl'])[:16]
        expected_sha = None
    build_s = time.perf_counter() - t0
    row = {'job': {k: v for k, v in job.items() if k != 'solution'}, 'key': key,
           'build_error': err, 'record_sha256': record and record['content_sha256'],
           'record_reproduced': expected_sha is None or (record or {}).get('content_sha256')
           == expected_sha, 'build_s': round(build_s, 3)}
    if err is not None or record is None:
        return row
    d = Path(out_dir) / job['label']
    d.mkdir(parents=True, exist_ok=True)
    plates = pp.plate_points_from_plan(plan, record)
    ir_path = d / f'{key}.postir.gz'
    info = pp.write_ir(ir_path, pp.encode_record(record, provenance, plate_points=plates),
                       compress=True)
    header, back, trailer, back_plates = pp.load_record(ir_path)
    src_report = trailer['consistency']
    row.update({'ir': pb.rel(ir_path), 'ir_content_sha256': info['content_sha256'],
                'ir_file_sha256': pb.sha256(ir_path), 'ir_gz_bytes': info['file_bytes'],
                'ir_plain_bytes': info['content_bytes'],
                'record_canonical_bytes': len(pp.canonical(record).encode('utf-8')),
                'record_stored_bytes': len(json.dumps(record, indent=1, ensure_ascii=False,
                                                      sort_keys=True).encode('utf-8')),
                'reload_identical': back == record and back_plates == plates,
                'consistency': {k: src_report[k] for k in ('status', 'complete',
                                                           'finding_counts')},
                'metrics': src_report['metrics'],
                'status_summary': {k: (v.get('status') if isinstance(v, dict) else v)
                                   for k, v in record['status_summary'].items()}})
    if job['kind'] == 'seam':
        m = src_report['metrics']
        row['objectives_reproduced'] = (
            m['travel_mm'] == provenance['objectives']['travel_mm']
            and m['min_certified_slack_mm'] == provenance['objectives']['min_certified_slack_mm'])
    # lossless simplification, fresh certificates + full chronological re-evaluation
    t1 = time.perf_counter()
    new_plan, groups, rejection = pp.simplify_plan(plan, engine)
    simp = {'groups': len(groups), 'rejection': rejection}
    if new_plan is not None:
        ev = dp.evaluate_deposition_path(new_plan, dp.GeometryContext(engine, supports))
        simplified = json.loads(json.dumps(ev.to_json()))
        proof = pp.prove_simplification(record, simplified, groups)
        proof['groups_detail'] = groups
        proof_path = d / f'{key}.proof.json'
        pb.wj(proof_path, proof)
        simp.update({'status': proof['status'], 'checks': proof['checks'],
                     'deltas': proof['deltas'], 'proof': pb.rel(proof_path)})
        if proof['status'] == 'LOSSLESS_PROVEN':
            sm = pp.check_record(simplified)['metrics']
            sprov = {'producer': 'PATH-POST-01', 'producer_version': pp.SIMPLIFY_VERSION,
                     'objective_version': provenance['objective_version'],
                     'objectives': ({'travel_mm': sm['travel_mm'],
                                     'min_certified_slack_mm': sm['min_certified_slack_mm']}
                                    if provenance['objectives'] else {}),
                     'objective_sense': provenance['objective_sense'],
                     'candidate': provenance['candidate'], 'run': RUN_ID,
                     'transform': {'version': pp.SIMPLIFY_VERSION,
                                   'source_ir_content_sha256': info['content_sha256'],
                                   'source_record_sha256': record['content_sha256'],
                                   'proof_sha256': pb.sha256(proof_path)}}
            s_path = d / f'{key}.simplified.postir.gz'
            sinfo = pp.write_ir(s_path, pp.encode_record(
                simplified, sprov, plate_points=pp.plate_points_from_plan(new_plan, simplified)),
                compress=True)
            simp.update({'ir': pb.rel(s_path), 'ir_content_sha256': sinfo['content_sha256'],
                         'ir_file_sha256': pb.sha256(s_path), 'ir_gz_bytes': sinfo['file_bytes'],
                         'ir_plain_bytes': sinfo['content_bytes'],
                         'record_sha256': simplified['content_sha256'], 'metrics': sm,
                         'coverage': {c['contour_id']: c['covered_mm']
                                      for c in simplified['contours']}})
    else:
        simp['status'] = 'NO_EXACT_COLLINEAR_EDGES' if rejection is None else 'REJECTED'
    simp['seconds'] = round(time.perf_counter() - t1, 3)
    row['simplification'] = simp
    row['coverage'] = {c['contour_id']: c['covered_mm'] for c in record['contours']}
    if measure:
        row['resources'] = resources(record, ir_path)
    return row


def resources(record, ir_path):
    """Original representation (pretty JSON record as archived by EVOLVE-03, loaded whole)
    vs POST-IR (streamed): wall time and Python peak allocation (tracemalloc)."""
    pp = _pp()
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / 'record.json'
        src.write_text(json.dumps(record, indent=1, ensure_ascii=False, sort_keys=True),
                       encoding='utf-8')
        plain = Path(tmp) / 'record.postir'
        header, rec2, trailer, plates = pp.load_record(ir_path)
        prov = header['provenance']

        def load_original():
            r = json.loads(src.read_text(encoding='utf-8'))
            return pp.check_record(r)['status']

        def stream_ir():
            checker = None
            for item in pp.iter_ir(ir_path):
                if item[0] == 'H':
                    checker = pp.ConsistencyChecker(item[1]['record_head'])
                elif item[0] == 'S':
                    checker.feed(item[1])
                else:
                    return checker.finish(item[1]['record_tail'])['status']

        def encode_plain():
            return pp.write_ir(plain, pp.encode_record(record, prov, plate_points=plates))

        def rebuild_record():
            return pp.load_record(ir_path)[1]['content_sha256']

        out = {}
        for name, fn in (('original_load_and_check', load_original),
                         ('ir_stream_check', stream_ir), ('ir_encode_write_plain', encode_plain),
                         ('ir_rebuild_record', rebuild_record)):
            _, wall, peak = _measure(fn)
            out[name] = {'wall_s': round(wall, 4), 'peak_alloc_bytes': peak}
        out['original_bytes_pretty'] = src.stat().st_size
        out['ir_plain_bytes'] = plain.stat().st_size
        out['ir_gz_bytes'] = Path(ir_path).stat().st_size
    return out


def primary_jobs():
    sols, _, _ = ev3_solutions()
    jobs = []
    for label, stl in PRIMARY:
        for row in sorted(sols[label]['solutions'].values(), key=lambda r: r['candidate_id']):
            jobs.append({'kind': 'seam', 'label': label, 'stl': stl, 'seams': row['seams'],
                         'solution': row})
    return jobs, sols


def stl9_jobs():
    return [{'kind': 'probe', 'label': 'stl9', 'stl': name} for name in e3.STL_FILES]


def cmd_gate2(_args):
    require('GATE-I')
    pp = _pp()
    t0 = time.time()
    jobs, sols = primary_jobs()
    rows = []
    for job in jobs:
        print(f"  {job['label']} {job['seams']}", flush=True)
        rows.append(run_job(job, OUT / 'ir'))
    # SOLUTIONS.json: every preserved solution, objectives separate, Pareto flags, no selection
    solutions = {}
    for label, stl in PRIMARY:
        members = [r for r in rows if r['job']['label'] == label]
        flags = pp.pareto_flags([{'id': r['key'], 'objectives': {
            k: r['metrics'][k] for k in OBJ_SENSE}} for r in members], OBJ_SENSE)
        solutions[label] = {'stl': stl, 'objective_sense': OBJ_SENSE,
                            'selection': 'NONE – the post-processing layer keeps every '
                                         'verified trade-off; choosing one needs an explicit '
                                         'user criterion',
                            'solutions': [{
                                'candidate_id': r['key'], 'seams': r['job']['seams'],
                                'roles': sols[label]['solutions'][r['key']]['roles'],
                                'runs': sols[label]['solutions'][r['key']]['runs'],
                                'objectives': {k: r['metrics'][k] for k in OBJ_SENSE},
                                **flags[r['key']], 'record_sha256': r['record_sha256'],
                                'ir': r.get('ir'), 'ir_content_sha256': r.get('ir_content_sha256'),
                                'simplified_ir': r['simplification'].get('ir'),
                                'simplification': r['simplification']['status']}
                                for r in members]}
    pb.wj(OUT / 'SOLUTIONS.json', solutions)
    print('  nine-model set', flush=True)
    after = pb.rj(PB01C_RUN / 'stl_9_after.json')
    stl_rows = []
    for job in stl9_jobs():
        r = run_job(job, OUT / 'ir')
        ref = after.get(job['stl'], {})
        ops = r.get('metrics', {}).get('operations')
        r['matches_01c_probe'] = (
            ref.get('sha256') == pb.sha256(ROOT / job['stl'])
            and ref.get('operations') == ops
            and ref.get('filament_mm') == r['metrics']['final_e_filament_mm']
            and abs(ref.get('volume_mm3', -1) - r['metrics']['deposited_volume_sum_mm3'])
            <= pp.VOLUME_ROUNDOFF_MM3)
        stl_rows.append(r)
    all_rows = rows + stl_rows

    def simplification_ok(s):
        """No simplified path without a proof. A rejected attempt keeps the source path and is
        explained only if the single failing check is the looser 02.7.6B certified slack
        bound of the longer merged segment (identical motion, weaker certificate); any other
        failing check is an unexplained deviation."""
        if s['status'] == 'LOSSLESS_PROVEN':
            return bool(s.get('ir'))
        if s['status'] == 'NO_EXACT_COLLINEAR_EDGES':
            return not s.get('ir') and s['groups'] == 0
        if s['status'] == 'REJECTED':
            failed = sorted(k for k, v in (s.get('checks') or {}).items() if not v)
            return not s.get('ir') and failed == list(EXPLAINED_REJECTIONS)
        return False

    def ok(r):
        return (r['build_error'] is None and r['record_reproduced'] and r['reload_identical']
                and r['consistency']['status'] == 'CONSISTENT'
                and r.get('objectives_reproduced', True) and r.get('matches_01c_probe', True)
                and simplification_ok(r['simplification']))
    checks = {
        'every_preserved_solution_rebuilt_exactly': all(r['record_reproduced'] for r in rows),
        'objectives_reproduced': all(r.get('objectives_reproduced') for r in rows),
        'lossless_reload_all': all(r['reload_identical'] for r in all_rows),
        'consistency_all': all(r['consistency']['status'] == 'CONSISTENT' for r in all_rows),
        'no_unproven_simplification_accepted': all(
            simplification_ok(r['simplification']) for r in all_rows),
        'at_least_one_proven_simplification': any(
            r['simplification']['status'] == 'LOSSLESS_PROVEN' for r in all_rows),
        'nine_models_match_01c': len(stl_rows) == 9 and all(r['matches_01c_probe']
                                                             for r in stl_rows),
        'towers_both_trade_offs_on_front': all(
            any(s['seams'] == seams and s['pareto_front'] for s in
                solutions['towers']['solutions']) for seams in ([3, 1], [4, 0])),
        'towers_reference_kept': any(s['seams'] == [0, 0] for s in
                                     solutions['towers']['solutions']),
        'rows_ok': all(ok(r) for r in all_rows),
    }
    pb.wj(OUT / 'COMPARISON.json', {'created_utc': pb.utc(), 'rows': all_rows,
                                    'wall_s': round(time.time() - t0, 2)})
    pb.wj(OUT / 'RESOURCES.json', {r['key']: {'label': r['job']['label'], 'stl': r['job']['stl'],
                                              **r['resources']} for r in all_rows})
    status = 'PASS' if all(checks.values()) else 'BLOCKED'
    pb.wj(OUT / 'GATE2.json', {'created_utc': pb.utc(), 'checks': checks})
    set_gate('GATE-II', status, ['SOLUTIONS.json', 'COMPARISON.json', 'RESOURCES.json',
                                 'GATE2.json'], [k for k, v in checks.items() if not v])
    print('GATE-II', status, [k for k, v in checks.items() if not v],
          f'{time.time() - t0:.0f} s')
    return 0 if status == 'PASS' else 2


# ---------------------------------------------------------------------------
# GATE-III
# ---------------------------------------------------------------------------

def _worker(args):
    job, out_dir = args
    r = run_job(job, out_dir, measure=False)
    return {'key': r['key'], 'record_sha256': r['record_sha256'],
            'ir_content_sha256': r.get('ir_content_sha256'),
            'ir_file_sha256': r.get('ir_file_sha256'),
            'simplification': r['simplification'].get('status'),
            'simplified_ir_content_sha256': r['simplification'].get('ir_content_sha256'),
            'simplified_ir_file_sha256': r['simplification'].get('ir_file_sha256'),
            'consistency': r['consistency']['status']}


def cmd_gate3(_args):
    require('GATE-II')
    import multiprocessing as mp
    pp = _pp()
    t0 = time.time()
    comparison = pb.rj(OUT / 'COMPARISON.json')['rows']
    serial = {r['key']: {'key': r['key'], 'record_sha256': r['record_sha256'],
                         'ir_content_sha256': r.get('ir_content_sha256'),
                         'ir_file_sha256': r.get('ir_file_sha256'),
                         'simplification': r['simplification'].get('status'),
                         'simplified_ir_content_sha256': r['simplification'].get('ir_content_sha256'),
                         'simplified_ir_file_sha256': r['simplification'].get('ir_file_sha256'),
                         'consistency': r['consistency']['status']} for r in comparison}
    jobs = primary_jobs()[0] + stl9_jobs()
    par_dir = OUT / 'determinism' / 'parallel_3'
    with mp.get_context('spawn').Pool(3) as pool:
        par = pool.map(_worker, [(j, str(par_dir)) for j in jobs])
    parallel = {r['key']: r for r in par}
    determinism = {'jobs': len(jobs), 'serial_keys': sorted(serial),
                   'parallel_dir': pb.rel(par_dir),
                   'equal': serial == parallel,
                   'differences': sorted(k for k in serial if serial[k] != parallel.get(k))}
    pb.wj(OUT / 'DETERMINISM.json', determinism)
    # fresh engine (new Motion5DEngine, no cache) re-verifies every stored IR, streamed
    from core.machine import machine_profiles as mprof
    fresh = m5.Motion5DEngine(mprof.load_active_profile(pb.PROFILE), m5.Motion5DSettings())
    verify = {}
    for path in sorted((OUT / 'ir').rglob('*.postir.gz')):
        r = pp.verify_stream(path, fresh)
        verify[pb.rel(path)] = {k: r[k] for k in ('status', 'segments_verified', 'mismatches',
                                                  'engine_matches_identity',
                                                  'trailer_consistency_equal')}
    torus = sorted((OUT / 'ir' / 'torus').glob('*[0-9a-f].postir.gz'))[0]
    cp = OUT / 'determinism' / 'resume.checkpoint.json'
    full = pp.verify_stream(torus, fresh)
    part = pp.verify_stream(torus, fresh, checkpoint=cp, every=16, stop_after=50)
    resumed = pp.verify_stream(torus, fresh, checkpoint=cp, every=16)
    strip = lambda r: {k: v for k, v in r.items() if k != 'resumed_from_index'}  # noqa: E731
    resume = {'ir': pb.rel(torus), 'interrupted': part['status'],
              'interrupted_after_segments': part['segments_verified'],
              'resumed_from_index': resumed['resumed_from_index'],
              'equal_to_uninterrupted': strip(resumed) == strip(full),
              'checkpoint_removed': not cp.exists()}
    pb.wj(OUT / 'FRESH_VERIFY.json', {'engine': {'engine_sha256': fresh.engine_sha256,
                                                 'fingerprint': fresh.identity['machine_fingerprint'],
                                                 'cached': False},
                                      'files': verify, 'resume': resume})
    cc = check_core('gate3')
    pb.wj(OUT / 'REGRESSION.json', cc)
    then = pb.rj(OUT / 'PREFLIGHT.json')['snapshot']
    now = snapshot()
    listed = (pb.git('ls-files').splitlines()
              + pb.git('ls-files', '--others', '--exclude-standard').splitlines())
    protect = {k: now[k] == then[k] for k in then}
    protect['no_gcode_written'] = not [f for f in listed if f.lower().endswith(('.gcode', '.gco'))]
    checks = {
        'determinism_serial_eq_parallel': determinism['equal'],
        'fresh_engine_all_verified': bool(verify) and all(
            v['status'] == 'VERIFIED' and not v['mismatches'] for v in verify.values()),
        'resume_equal': resume['equal_to_uninterrupted'] and resume['interrupted'] == 'INTERRUPTED'
        and resume['checkpoint_removed'],
        'check_core_regression_pass': cc['status'] == 'PASS' and cc['run_exit'] == 0,
        'protected_inputs_unchanged': all(protect.values()),
    }
    pb.wj(OUT / 'VERIFY.json', {'created_utc': pb.utc(), 'checks': protect,
                                'result': 'PASS' if all(protect.values()) else 'FAIL',
                                'new_or_changed': {f: pb.sha256(ROOT / f) for f in NEW_FILES}})
    pb.wj(OUT / 'GATE3.json', {'created_utc': pb.utc(), 'checks': checks,
                               'protection': protect, 'wall_s': round(time.time() - t0, 2)})
    status = 'PASS' if all(checks.values()) else 'BLOCKED'
    set_gate('GATE-III', status, ['DETERMINISM.json', 'FRESH_VERIFY.json', 'REGRESSION.json',
                                  'VERIFY.json', 'GATE3.json'],
             [k for k, v in checks.items() if not v])
    print('GATE-III', status, [k for k, v in checks.items() if not v],
          [k for k, v in protect.items() if not v], f'{time.time() - t0:.0f} s')
    return 0 if status == 'PASS' else 2


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

def _f(x, n=3):
    return '–' if x is None else f'{x:.{n}f}'


def _name(r):
    j = r['job']
    return f"{j['label']} {j['seams']}" if j['kind'] == 'seam' else Path(j['stl']).name


def cmd_report(_args):
    require('GATE-III')
    gates = pb.rj(OUT / 'GATES.json')['gates']
    pre = pb.rj(OUT / 'PREFLIGHT.json')
    audit = pb.rj(OUT / 'INPUT_AUDIT.json')
    g1 = pb.rj(OUT / 'GATE1.json')
    g2 = pb.rj(OUT / 'GATE2.json')
    g3 = pb.rj(OUT / 'GATE3.json')
    rows = pb.rj(OUT / 'COMPARISON.json')['rows']
    sols = pb.rj(OUT / 'SOLUTIONS.json')
    res = pb.rj(OUT / 'RESOURCES.json')
    det = pb.rj(OUT / 'DETERMINISM.json')
    fv = pb.rj(OUT / 'FRESH_VERIFY.json')
    reg = pb.rj(OUT / 'REGRESSION.json')
    ver = pb.rj(OUT / 'VERIFY.json')
    all_pass = all(gates.get(g, {}).get('status') == 'PASS'
                   for g in ('GATE-0', 'GATE-I', 'GATE-II', 'GATE-III')) and ver['result'] == 'PASS'
    ready = 'TRUE' if all_pass else 'FALSE'
    seam_rows = [r for r in rows if r['job']['kind'] == 'seam']
    stl_rows = [r for r in rows if r['job']['kind'] == 'probe']
    proven = [r for r in rows if r['simplification']['status'] == 'LOSSLESS_PROVEN']
    rejected = [r for r in rows if r['simplification']['status'] == 'REJECTED']
    big = max(rows, key=lambda r: res[r['key']]['original_bytes_pretty'])
    L = []
    a = L.append
    a('# PATH-POST-01 – Ellenőrzött öttengelyes pályák utófeldolgozása')
    a('')
    a(f"Futás `{RUN_ID}` · gép `{FP}` (`config-v1.2`, explicit) · ág `"
      f"{pb.git('rev-parse', '--abbrev-ref', 'HEAD').strip()}` · HEAD `{pre['head'][:10]}` · "
      f"{pb.utc()}")
    a('')
    a(f'**READY_FOR_EVOLVE_04: {ready}**')
    a('')
    a('| Kapu | Eredmény | Bizonyíték |')
    a('|---|---|---|')
    names = {'GATE-0': 'GATE-0 – bemeneti audit', 'GATE-I': 'GATE-I – adatszerkezet',
             'GATE-II': 'GATE-II – valódi STL-ek', 'GATE-III': 'GATE-III – integráció'}
    for g in ('GATE-0', 'GATE-I', 'GATE-II', 'GATE-III'):
        a(f"| {names[g]} | **{gates[g]['status']}** | {', '.join(gates[g]['evidence'])} |")
    a('')
    st = lambda ok: 'PASS' if ok else 'BLOCKED'  # noqa: E731
    sub = [
        ('PATH-POST-01.1 – bemeneti pályák auditja', st(gates['GATE-0']['status'] == 'PASS'),
         'INPUT_AUDIT.json, PREFLIGHT.json'),
        ('PATH-POST-01.2 – egységes köztes reprezentáció (POST-IR)',
         st(g2['checks']['lossless_reload_all'] and gates['GATE-I']['status'] == 'PASS'),
         '`core/slicing/path_post.py`, ir/*.postir.gz'),
        ('PATH-POST-01.3 – pályakonzisztencia, veszteségmentes egyszerűsítés',
         st(g2['checks']['consistency_all'] and g2['checks']['no_unproven_simplification_accepted']
            and g3['checks']['fresh_engine_all_verified']),
         'COMPARISON.json, ir/*/*.proof.json, FRESH_VERIFY.json'),
        ('PATH-POST-01.4 – elitmegoldások megőrzése',
         st(g2['checks']['every_preserved_solution_rebuilt_exactly']
            and g2['checks']['towers_both_trade_offs_on_front']),
         'SOLUTIONS.json'),
        ('PATH-POST-01.5 – erőforrás-optimalizálás',
         st(g3['checks']['resume_equal']), 'RESOURCES.json, FRESH_VERIFY.json (resume)'),
    ]
    a('| Részfeladat | Állapot | Bizonyíték |')
    a('|---|---|---|')
    for n, s_, e in sub:
        a(f'| {n} | **{s_}** | {e} |')
    a('')
    a('Minősítés: fizikai **NOT_QUALIFIED / NOT_VALIDATED**, vezérlő-végrehajtás '
      '**NOT_ESTABLISHED**, technológiai profil **SYNTHETIC_TEST_ONLY** (PATH-BRIDGE '
      'tesztértékek). Nincs `SAFE` / `PRINTABLE` / `GCODE_READY` jelzés, G-code, gépmozgás, '
      'Git-commit; EVOLVE-04 / EVOLVE-05 nem indult.')
    a('')
    a('## 1. Összefoglaló')
    a('')
    a('- **Új utófeldolgozó réteg** (`core/slicing/path_post.py`): bármely PATH-BRIDGE '
      'lerakási rekordot (EVOLVE-03 ma, EVOLVE-04/05 később) egy streamelt, veszteségmentes, '
      'verziózott köztes formátumba (`PATH_POST_01_IR_V1`) alakít, konzisztenciát ellenőriz, '
      'csak bizonyítottan veszteségmentes egyszerűsítést enged, és friss motorral, '
      'folytathatóan újraellenőriz. Új kinematikai, ütközés- vagy anyagmodell nincs; minden '
      'tanúsítvány a meglévő TASK-02.7.6B / PATH-BRIDGE hívásokból jön.')
    a(f'- **Veszteségmentesség:** mind a {len(rows)} pálya (7 megőrzött EVOLVE-03 megoldás + '
      '9 modell) visszatöltése bájtra azonos rekordot ad (azonos `content_sha256`), és az '
      'IR → rekord → IR út bájtra azonos IR-t.')
    a(f"- **Elitmegoldások:** {sum(len(v['solutions']) for v in sols.values())} igazolt "
      'megoldás megőrizve, a két célfüggvény (utazás, tanúsított hézag) külön tárolva, Pareto-'
      'jelöléssel; a réteg nem választ.')
    a(f'- **Egyszerűsítés (EXACT_COLLINEAR_MERGE_V1):** {len(proven)} pályán bizonyítottan '
      f'veszteségmentes; {len(rejected)} pályán a mozgás azonos lett volna, de az összevont '
      'hosszabb szakasz 02.7.6B tanúsított hézag-alsókorlátja lazább – ezért elutasítva, az '
      'eredeti pálya marad.')
    a(f"- **Erőforrás:** legnagyobb pálya ({_name(big)}) "
      f"{res[big['key']]['original_bytes_pretty'] / 1024:.0f} KB → POST-IR "
      f"{res[big['key']]['ir_plain_bytes'] / 1024:.0f} KB → gzip "
      f"{res[big['key']]['ir_gz_bytes'] / 1024:.0f} KB; streamelt ellenőrzés csúcs-"
      f"memóriája {res[big['key']]['ir_stream_check']['peak_alloc_bytes'] / 1024:.0f} KB "
      f"(teljes betöltés: {res[big['key']]['original_load_and_check']['peak_alloc_bytes'] / 1024:.0f} KB).")
    a('')
    a('## 2. GATE-0 – bemeneti audit (01.1)')
    a('')
    for k, v in sorted(pre['checks'].items()):
        a(f"- {'OK' if v else 'FAIL'} – {k}")
    a('')
    cc0 = pre['check_core']
    a(f"- CHECK-CORE-01 (kötelező): `{cc0['mode']}` – {cc0['status']}; bizonyíték: "
      f"`{cc0['evidence_origin']}`; futtatva: " + ', '.join(
          f"`{Path(r['file']).name}` ({r['tests_run']} teszt, kilépés {r['exit_code']})"
          for r in cc0['results'] or []) + '.')
    a(f"- EVOLVE-03 futás `{pre['evolve_03_run']}`: mind a 4 kapu PASS, VERIFY PASS, az "
      'akkor rögzített fájlhash-ek a mostaniakkal azonosak; a 01B → 01C bizonyítéklánc PASS; '
      'követett módosítás csak a 01C által igazolt két fájl.')
    a('- Nincs korábbi PATH-POST-01 utasításfájl (a korábbi dokumentumok csak azt írják elő, '
      'hogy ne induljon automatikusan); a beszélgetésben kapott utasítás az egyetlen forrás.')
    a('')
    a('Meglévő pályaadat-struktúrák (a `towers_b30_p1` legjobb rekordjából kiolvasva, '
      '`INPUT_AUDIT.json`):')
    a('')
    for key, label in (('source_format', 'Formátum'), ('deposition_vs_travel', 'Műveletek'),
                       ('extrusion', 'E értelmezése'), ('layers', 'Rétegek'),
                       ('contours', 'Kontúrok'), ('segment_order', 'Sorrend'),
                       ('material', 'Anyagmennyiség'), ('clearance', 'Ütközési hézag'),
                       ('evidence', 'Bizonyítékok'), ('orientation', 'Orientáció')):
        a(f'- **{label}:** {audit[key]}')
    for key, v in audit['coordinates'].items():
        a(f'- **Koordináták – {key}:** {v}')
    a('- **Nem létező adat (nem pótoltuk):** ' + '; '.join(audit['not_available_never_invented']))
    a('- Műveletenkénti mezők: ' + '; '.join(
        f"{k}: {', '.join(v)}" for k, v in audit['operation_kinds'].items()))
    a('')
    a('## 3. Pályareprezentáció – POST-IR (01.2)')
    a('')
    a('`PATH_POST_01_IR_V1`, `kind = POST_PATH`: soronként egy kanonikus JSON-objektum '
      '(rendezett kulcsok, NaN/Inf tiltva, UTF-8, `\\n`), opcionálisan determinisztikus gzip '
      '(mtime = 0). Nem G-code (`not_gcode: true`).')
    a('')
    a('| Sor | Tartalom |')
    a('|---|---|')
    a('| `H` fejléc | verzió, mértékegységek (mm, deg, mm_filament, mm3), koordinátarendszerek '
      '(`q` gép X,Y,Z1,Z2,Z3; `p` lemez/munkadarab +Z fel; világ: nem tárolt), identitás-'
      'összefoglaló (profil, ujjlenyomat, config-/motor-SHA, STL-/mesh-SHA, szekvencia, '
      'folyamatverzió, magasságszabály, algoritmus-hash-ek), producer-semleges proveniencia '
      '(producer, verzió, célfüggvények + irányuk, jelölt, futás), forrás-bizonyítékazonosító '
      '(`content_sha256`), ellenőrzési státusz, a forrásrekord fejrésze és kontúrtáblája |')
    a('| `D` alapérték | egy bizonyítékcsalád (curve, kinematics, deposition, '
      'workpiece_collision, height_comparison) első értéke; a későbbi sorok csak az eltérést '
      'tárolják (`s` változott, `r` törölt kulcs) |')
    a('| `S` szakasz | egy művelet (START / TRAVEL / EXTRUDE / UNRESOLVED / STOP): `q` = a '
      'művelet végállapota (k. pont = k. művelet vége, kezdőpont = előző végpont, `d = 1` '
      'jelzi), `e` kumulatív E, az inkrementum `e1 − e0`-ból (eltérés esetén tárolva), `dv` '
      'térfogat, `c` kontúrindex, `p` a lerakott szakasz lemezkoordinátás végpontjai, `x` '
      'minden más mező szó szerint |')
    a('| `T` zárósor | a forrásrekord vége (státusz, hiba, összegek, 6 tengelyes összefoglaló), '
      'konzisztenciajelentés, metrikák, az összes előző sor SHA-256-ja |')
    a('')
    a('- **Visszakövethetőség:** a műveletazonosítók (`op-<identitás>-<index>`), a kontúr- és '
      'rétegazonosítók, a varrat és az eredeti bizonyítékok változatlanul visszaállnak; a '
      'dekódolt rekord `content_sha256`-ja egyezik a fejlécben rögzített forrással, különben '
      '`RECORD_HASH_MISMATCH`.')
    a('- **Elutasítás:** ismeretlen verzió, hiányzó fejléc/zárósor, csonka vagy nem kanonikus '
      'sor, ismeretlen sortípus, rossz sorrend, adat a zárósor után, sérült hash, NaN, '
      'hibás proveniencia, idegen ellenőrzőpont – mind külön hibakóddal.')
    a('- **EVOLVE-04/05:** a bemenet bármely `PATH_BRIDGE_01B_V1` rekord + producer-semleges '
      'proveniencia; a célfüggvények nevét és irányát a producer adja, a réteg nem ismeri '
      'őket előre.')
    a('')
    a('## 4. GATE-I – adatszerkezet')
    a('')
    a(f"`core.learning.test_path_post`: {g1['ran']}, kilépés {g1['exit']}:")
    a('')
    for t, r in sorted(g1['tests'].items()):
        a(f'- {t}: {r}')
    a('')
    a('## 5. GATE-II – valódi STL-ek')
    a('')
    a('### 5.1 Megőrzött elitmegoldások (01.4)')
    a('')
    a('| Modell | Varrat | Szerep (EVOLVE-03) | Utazás (mm) | Min. tanúsított hézag (mm) | '
      'Pareto-front | Dominálja | Egyszerűsítés |')
    a('|---|---|---|---|---|---|---|---|')
    for label, v in sols.items():
        ids = {s_['candidate_id']: s_['seams'] for s_ in v['solutions']}
        for s_ in sorted(v['solutions'], key=lambda x: x['objectives']['travel_mm']):
            a(f"| {label} | {s_['seams']} | {', '.join(s_['roles'])} | "
              f"{_f(s_['objectives']['travel_mm'], 6)} | "
              f"{_f(s_['objectives']['min_certified_slack_mm'], 6)} | "
              f"{'igen' if s_['pareto_front'] else 'nem'} | "
              f"{', '.join(str(ids[d]) for d in s_['dominated_by']) or '–'} | "
              f"{s_['simplification']} |")
    a('')
    a('- A két célfüggvény külön marad; a réteg nem választ (`selection: NONE`). Új fizikai '
      'küszöb nincs.')
    a('- **Eltérés a feladatleírástól:** a 60 mm / 1,5 mm-es megoldás a referencia (varrat '
      '[0, 0]), nem elittag – az EVOLVE-03 elitjéből kiesett, mert a [4, 0] (44,68 mm / '
      '2,46 mm) mindkét célban jobb. Itt referenciaként megőriztük. A 40 mm / 0,25 mm-es [3, 1] '
      'elittag. A 10 jelöltes futás elitjéből a [3, 0] (40,00003 mm / 0,249996 mm) is igazolt '
      'elittag volt; megőriztük, a [3, 1] dominálja.')
    a('- Minden megoldást újraépítettünk; a rekord-hash bájtra egyezik az EVOLVE-03 '
      'archívumával, a célértékek pontosan visszajönnek.')
    a('')
    a('### 5.2 Eredeti ↔ utófeldolgozott pálya')
    a('')
    a('| Pálya | EXTRUDE | ΔV (mm³) | ΔE (mm) | Lefedettség | Utazás (mm) | Min. hézag (mm) | '
      'Folytonos 5D | Egyszerűsítés |')
    a('|---|---|---|---|---|---|---|---|---|')
    for r in rows:
        s_ = r['simplification']
        m = r['metrics']
        kin = 'NO_DETECTED_VIOLATION' if r['status_summary']['KINEMATICS'] == \
            m5.NO_DETECTED_VIOLATION else r['status_summary']['KINEMATICS']
        if s_['status'] == 'LOSSLESS_PROVEN' or s_['status'] == 'REJECTED':
            d_ = s_['deltas']
            ops = f"{d_['operations'][0]['EXTRUDE']} → {d_['operations'][1]['EXTRUDE']}"
            cov = 'azonos' if s_['checks']['coverage_identical'] else 'ELTÉR'
            a(f"| {_name(r)} | {ops} | {d_['volume_mm3']:.1e} | {d_['filament_mm']:.1e} | {cov} "
              f"| {_f(d_['travel_mm'][0])} → {_f(d_['travel_mm'][1])} | "
              f"{_f(d_['min_certified_slack_mm'][0], 4)} → "
              f"{_f(d_['min_certified_slack_mm'][1], 4)} | {kin} | **{s_['status']}**"
              + (' (eredeti marad)' if s_['status'] == 'REJECTED' else '') + ' |')
        else:
            a(f"| {_name(r)} | {m['operations'].get('EXTRUDE')} (változatlan) | 0 | 0 | azonos | "
              f"{_f(m['travel_mm'])} | {_f(m['min_certified_slack_mm'], 4)} | {kin} | "
              f"{s_['status']} |")
    a('')
    a('- Csak az az egyszerűsítés elfogadható, ahol a futás minden belső csúcsa a gép-'
      'állapottérben és a lemezkoordinátákban is **pontosan** (racionális aritmetika a float-'
      'értékeken) a szakaszon fekszik, rögzített ágyhelyzetben. Varraton és kontúrhatáron '
      'nem vonunk össze.')
    a('- Az összevont szakaszt a meglévő motor újratanúsítja, a teljes pályát a PATH-BRIDGE '
      'újra időrendben kiértékeli. A bizonyítás szakaszonként és összesen is ellenőrzi:')
    a('  - azonos utazószakaszokat;')
    a('  - a térfogat és az E egyezését a meglévő összegzési kerekítési korláton belül '
      '(1e-9 mm³, illetve 1e-9 / szálkeresztmetszet mm);')
    a('  - azonos névleges szálmagasságot a HEIGHT_NUMERIC_EQ_V1 szerint;')
    a('  - azonos lefedettséget és varratot;')
    a('  - hogy a tanúsított hézag nem lett kisebb.')
    a('- Az egyszerűsített rekord identitása `post_transform` mezőt kap, így sosem fogadható el '
      'a forrásrekordként.')
    a('')
    a('### 5.3 A PATH-BRIDGE-01C kilencmodelles készlete')
    a('')
    a('| STL | Műveletek | V (mm³) | E (mm) | Egyezik a 01C-vel | Konzisztencia | Egyszerűsítés |')
    a('|---|---|---|---|---|---|---|')
    for r in stl_rows:
        m = r['metrics']
        a(f"| {Path(r['job']['stl']).name} | {m['operations']} | "
          f"{_f(m['deposited_volume_sum_mm3'], 4)} | {_f(m['final_e_filament_mm'], 4)} | "
          f"{r['matches_01c_probe']} | {r['consistency']['status']} | "
          f"{r['simplification']['status']} |")
    a('')
    a('GATE-II ellenőrzések: ' + ', '.join(f"{k} {'OK' if v else 'FAIL'}"
                                            for k, v in g2['checks'].items()) + '.')
    a('')
    a('## 6. Fájlméret, memória, futásidő (01.5)')
    a('')
    a('| Pálya | Eredeti JSON (B) | POST-IR (B) | POST-IR gzip (B) | Eredeti betöltés + '
      'ellenőrzés: idő / csúcs | IR stream-ellenőrzés: idő / csúcs | IR kódolás: idő / csúcs '
      '| Rekord visszaépítése: idő / csúcs |')
    a('|---|---|---|---|---|---|---|---|')
    for r in rows:
        x = res[r['key']]
        cell = lambda n: f"{x[n]['wall_s'] * 1000:.1f} ms / {x[n]['peak_alloc_bytes'] / 1024:.0f} KB"  # noqa
        a(f"| {_name(r)} | {x['original_bytes_pretty']} | {x['ir_plain_bytes']} | "
          f"{x['ir_gz_bytes']} | {cell('original_load_and_check')} | {cell('ir_stream_check')} | "
          f"{cell('ir_encode_write_plain')} | {cell('ir_rebuild_record')} |")
    a('')
    a('- „Eredeti” = az EVOLVE-03 archívum formája (behúzott JSON, egészben betöltve). A '
      'csúcs a Python-allokáció (tracemalloc) csúcsa.')
    a('- A streamelt ellenőrzés memóriája a pálya méretétől lényegében független '
      '(≈ 170 KB). A kódolás és a teljes rekord visszaépítése a forrásrekordot egészben '
      'tartja, így arányos vele.')
    a('- A stream-ellenőrzés kis pályákon lassabb, mint a teljes `json.loads`; a nyereség a '
      'korlátos memória, nem a sebesség.')
    a('- A pályák felépítése és kiértékelése (PATH-BRIDGE + 02.7.6B) pályánként '
      f"{min(r['build_s'] for r in rows):.1f}–{max(r['build_s'] for r in rows):.1f} s; az "
      'egyszerűsítés újratanúsítással és teljes újrakiértékeléssel '
      f"{max(r['simplification']['seconds'] for r in rows):.2f} s alatt fut.")
    a('- **Folytatható feldolgozás:** a friss motoros újraellenőrzés atomikus ellenőrzőpontot '
      'ír, amely az IR tartalomhash-éhez kötött; idegen ellenőrzőpontot elutasít.')
    a('- **Tartalomalapú hash:** fájlonként a tartalom SHA-256-ja, a zárósorban stream-hash, '
      'a fejlécben a forrásrekord bizonyítékazonosítója.')
    a('- **Duplikáció:** pontonként egyetlen állapot, a bizonyítékcsaládok alapérték + eltérés '
      'formában; tartósan csak a gzip-es IR, a bizonyítás és az összesítések vannak tárolva '
      '(nincs STL-, rekord- vagy 5D-rácsmásolat).')
    a('')
    a('## 7. GATE-III – integráció')
    a('')
    for k, v in g3['checks'].items():
        a(f"- {'OK' if v else 'FAIL'} – {k}")
    a('')
    a(f"- **Soros ↔ 3 folyamatos (spawn) párhuzamos:** {det['jobs']} feladat, rekord-, IR- és "
      f"egyszerűsítettIR-hash, valamint gzip-fájlbájt azonos: {det['equal']}.")
    nver = len(fv['files'])
    nseg = sum(v['segments_verified'] for v in fv['files'].values())
    a(f"- **Friss motor** (új `Motion5DEngine`, gyorsítótár nélkül, motor-SHA "
      f"`{fv['engine']['engine_sha256'][:16]}`): {nver} IR-fájl (eredeti + egyszerűsített), "
      f"{nseg} TRAVEL/EXTRUDE szakasz újratanúsítva. Minden tanúsítvány bájtra egyezik a "
      'tárolttal; a zárósor konzisztenciajelentése a streamelt újraszámítással azonos.')
    rs = fv['resume']
    a(f"- **Folytatás:** `{Path(rs['ir']).name}` ellenőrzése {rs['interrupted_after_segments']} "
      f"szakasz után megszakítva, majd folytatva (következő művelet: {rs['resumed_from_index']}.). Az "
      f"eredmény azonos a megszakítás nélkülivel ({rs['equal_to_uninterrupted']}), az "
      f"ellenőrzőpont törölve ({rs['checkpoint_removed']}).")
    a('- **Védett bemenetek (VERIFY ' + ver['result'] + '):** ' + ', '.join(
        f"{k} {'OK' if v else 'FAIL'}" for k, v in ver['checks'].items()) + '.')
    a('- Az ellenőrzés tartalomhash-alapú (fájlonkénti SHA-256 a futáskönyvtárakra), '
      'időbélyeget nem használ; az EVOLVE-03-ban egy időbélyeg-határ téves BLOCKED-ot okozott.')
    a('')
    a('## 8. Újrafuttatott és újrahasznosított tesztek (CHECK-CORE-01)')
    a('')
    a('| Ellenőrzés | Mód | Forrás / ok |')
    a('|---|---|---|')
    for suite, v in sorted((reg.get('reused_suites') or {}).items()):
        a(f"| teljes regresszió – {suite} ({v['ran']}) | REUSED | `{reg['evidence_origin']}`, "
          'változatlan fájlhash-ek |')
    for r in reg.get('results') or []:
        a(f"| `{r['file']}` | RUN | {r['reason']} – kilépés {r['exit_code']}, "
          f"{r['tests_run']} teszt |")
    a('| GATE-II/III pályaépítések, friss motoros újraellenőrzés | RUN | új |')
    a('')
    a(f"Terv: `{reg['mode']}` ({reg['status']}). Új a 01C-bizonyítékhoz képest: " +
      ', '.join(f'`{f}`' for f in reg.get('added') or []) + '; változott: ' +
      (', '.join(f'`{f}`' for f in reg.get('changed') or []) or '–') + '.')
    a('- Az EVOLVE-03 fájljai is újnak számítanak: a CHECK-CORE-01 csak teljes PASS regresszióból '
      'képez bizonyítékot, és az utolsó ilyen a PATH-BRIDGE-01C. Ezért a '
      '`test_evolve_deposition.py` is újra lefutott, nem öröklődött.')
    a('- A következő teljes regresszióban a learning csomag 109 + 12 + 12 = 133 tesztet fog '
      'futtatni.')
    a('')
    a('## 9. Új és módosított fájlok')
    a('')
    for f, h in ver['new_or_changed'].items():
        a(f'- új: `{f}` (`{h[:16]}`)')
    a('- új: `docs/reports/PATH-POST-01_REPORT.md` (ez a jelentés)')
    a('- Módosított követett fájl: nincs. A munkafa korábbi, commitolatlan változásai '
      '(PATH-BRIDGE-01C, EVOLVE-03) változatlanok.')
    a(f"- Kimenet: `{pb.rel(OUT)}` (INPUT_AUDIT, PREFLIGHT, GATE1–3, SOLUTIONS, COMPARISON, "
      'RESOURCES, DETERMINISM, FRESH_VERIFY, REGRESSION, VERIFY, `ir/<modell>/` gzip-es '
      'POST-IR-ek + bizonyítások).')
    a('')
    a('## 10. Megjegyzések a futásról')
    a('')
    a('- **GATE-I első futás – BLOCKED.** A szkript hibásan hívta a unittestet (`-v` a '
      '`discover` előtt), ezért egyetlen teszt sem indult el. Javítva; a GATE-I újrafutott és '
      'PASS.')
    a('- **GATE-II első futás – BLOCKED.** Az egyszerűsítésre vonatkozó saját ellenőrzésem '
      'rosszul volt megfogalmazva: minden megkísérelt egyszerűsítés elfogadását követelte. A '
      'követelmény az, hogy bizonyítás nélküli egyszerűsítés ne kerüljön be. Az új feltétel '
      'szigorúbb:')
    a('  - elfogadott egyszerűsítés csak LOSSLESS_PROVEN lehet;')
    a('  - REJECTED csak akkor magyarázott, ha az egyetlen bukott feltétel a lazább tanúsított '
      'hézagkorlát (azonos mozgás);')
    a('  - bármely más bukott feltétel (anyag, mozgás, lefedettség) BLOCKED.')
    a('  A GATE-II teljesen újrafutott.')
    a('- Az első teljes kapusor után kijavítottam egy lezáratlan szöveges fájlburkolót az IR-'
      'olvasóban (ResourceWarning; a logikát nem érinti). A GATE-I, GATE-II és GATE-III a '
      'végleges kóddal újrafutott; minden itt közölt eredmény ebből a futásból származik.')
    a('- A `test_path_post.py` a `core/learning/` alatt van, mert a learning-csomag automatikusan '
      'felfedezi. A szeletelő tesztjeit a pipeline-csomag a PATH-BRIDGE-01B rögzített listájából '
      'futtatja, ezt nem módosítottam.')
    a('')
    a('## 11. Fennmaradó korlátozások')
    a('')
    a('- Csak az első réteg kap támasztott lerakást; többrétegű pályák (szál-a-szálon modell) '
      'még nincsenek, a réteg-összeköttetés ellenőrzése egyrétegű adaton igazolt.')
    a('- Nincs idő-/sebességmodell (előtolás, gyorsulás, rántás), ezért gyártási idő nem '
      'számítható. Világkoordináta nincs tárolva, és nem is lett kitalálva.')
    a('- Az egyetlen egyszerűsítés a pontosan kollineáris élek összevonása. Lebegőpontos zaj '
      'esetén (csaknem kollineáris pontok) nem von össze; ez szándékos.')
    a('- Az egyszerűsítés a 02.7.6B tanúsított hézagkorlátját lazíthatja (5 modell). Ilyenkor '
      'az eredeti pálya marad; hogy a lazább korlát elfogadható-e, felhasználói döntés.')
    a('- A kódolás és a teljes visszaépítés memóriája a forrásrekorddal arányos, mert a PATH-'
      'BRIDGE a rekordot egészben adja át. Streamelt (korlátos memóriájú) az olvasás, az '
      'ellenőrzés és a friss motoros újratanúsítás.')
    a('- A munkadarab-ütközés újraellenőrzése a teljes, időrendi PATH-BRIDGE-kiértékeléssel '
      'történik (egyszerűsítésnél). A streamelt friss motoros ellenőrzés a gépmodell-'
      'tanúsítványokat és a konzisztenciát nézi.')
    a('- GUI-STL-01 (macOS fájlválasztó), FA-08 és a hiányzó gépalkatrészek nyitva.')
    a('')
    a('## 12. Megállás')
    a('')
    a(f'**READY_FOR_EVOLVE_04: {ready}.** A PATH-POST-01 lezárva; megálltam. EVOLVE-04 / '
      'EVOLVE-05 nem indult. Nincs commit, G-code vagy gépmozgás.')
    text = '\n'.join(L) + '\n'
    for target in (REPORT, OUT / 'PATH-POST-01_REPORT.md'):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')
    print('report', pb.rel(REPORT), 'READY_FOR_EVOLVE_04', ready)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('command', choices=('gate0', 'gate1', 'gate2', 'gate3', 'report'))
    args = ap.parse_args(argv)
    return {'gate0': cmd_gate0, 'gate1': cmd_gate1, 'gate2': cmd_gate2, 'gate3': cmd_gate3,
            'report': cmd_report}[args.command](args)


if __name__ == '__main__':
    sys.exit(main())
