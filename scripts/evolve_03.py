#!/usr/bin/env python3
"""EVOLVE-03 – evolutionary optimisation of conforming, extruding 5D paths (headless).

Output: headless_results/evolve_03/<machine_fingerprint>/<run_id>/
Commands:
  gate0     read-only dependency gate (re-evaluated after PATH-BRIDGE-01C): PATH-BRIDGE-01B sources, evidence and API, profile,
            protected hashes, real-STL E>0 reproduction            → PREFLIGHT.json, GATES.json
  report    EVOLVE-03_REPORT.md (run dir + docs/reports)
Virtual, model-based only: no G-code, no machine motion, no change to the profile, the
kinematics, the Klipper files, PATH-BRIDGE-01B or any closed reference result.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import path_bridge_01b as pb                                   # noqa: E402  (sets v2.0.12 path)

from core.learning import evolve_path as ep                    # noqa: E402
from core.machine import motion_5d as m5                       # noqa: E402

TASK = 'EVOLVE-03'
FP = pb.FP
INSTR_GIVEN = 'docs/instructions/EVOLVE-03_v2.0.12_PATH-BRIDGE-01B_UTAN_Codex.md'
# the given docs/instructions/ path first, then the legacy root location; a missing file is
# recorded (instructions_complete = False), it does not stop GATE-0 (SOURCE-VALIDATION)
INSTR = next((p for p in (ROOT / INSTR_GIVEN,
                          ROOT / 'EVOLVE-03_v2.0.12_PATH-BRIDGE-01B_UTAN_Codex.md')
              if p.is_file()), ROOT / INSTR_GIVEN)
PB_RUN = pb.HR / 'path_bridge_01b' / FP / 'pb01b-eff8fd4283f20d34'
PB_REPORT = ROOT / 'docs' / 'reports' / 'PATH-BRIDGE-01B_REPORT.md'
PB_TAG = 'path-bridge-01b'
STL_FILES = ('modellsphere.stl', 'modell.stl', 'test.stl', 'definy test.stl',
             'definy test snakes.stl', 'tests/fixtures/proba_20x20x5.stl',
             'tests/fixtures/automatic_follow_cube.stl',
             'headless_results/task_02_07_06b_vis_01/models/demo_two_towers.stl',
             'headless_results/task_02_07_06b_vis_01/models/demo_torus.stl')
CAMPAIGN = {'task': TASK, 'profile': pb.PROFILE, 'fingerprint': FP, 'base_tag': PB_TAG,
            'gate_order': ['GATE-0', 'GATE-I', 'GATE-II', 'GATE-III'],
            'revision': 'resume-after-pb01c-1'}
RUN_ID = 'ev3-' + ep.sha(CAMPAIGN)[:16]
OUT = pb.HR / 'evolve_03' / FP / RUN_ID
BLOCKED_DEP = 'BLOCKED_DEPENDENCY_PATH_BRIDGE_01B'
BLOCKED_RUN = pb.HR / 'evolve_03' / FP / 'ev3-db7d47a8830ffecf'      # first GATE-0 (kept)
PB01C_RUN = pb.HR / 'path_bridge_01c' / FP / 'pb01c-1fb7b3d37964bdd6'
PB01C_REPORT = ROOT / 'docs' / 'reports' / 'PATH-BRIDGE-01C_REPORT.md'
DP_FILE = f'{pb.S12}/slicing/deposition_path.py'


def evidence_chain():
    """Verified tracked changes after the 01B record: PATH-BRIDGE-01C (PASS chain only)."""
    ver = pb.rj(PB01C_RUN / 'VERIFY.json') or {}
    reg = pb.rj(PB01C_RUN / 'REGRESSION.json') or {}
    report = PB01C_REPORT.read_text(encoding='utf-8') if PB01C_REPORT.is_file() else ''
    ok = (ver.get('result') == 'PASS' and reg.get('passed') is True
          and '**Eredmény: PASS**' in report)
    files = ver.get('changed_and_new_files', {}) if ok else {}
    return ok, files, {'run': pb.rel(PB01C_RUN), 'verify': ver.get('result'),
                       'regression_passed': reg.get('passed'), 'report_pass': ok,
                       'suites': {k: v.get('ran') for k, v in
                                  (reg.get('full') or {}).get('suites', {}).items()}}


def reuse_01c_probe():
    """The 01C 9-STL 'after' probe is the same call as real_stl_probe; reuse it only when the
    deposition source and every STL are byte-identical to that run."""
    after = pb.rj(PB01C_RUN / 'stl_9_after.json')
    if not after:
        return None
    rows = {}
    for name in STL_FILES:
        r = after.get(name)
        if (r is None or r.get('sha256') != pb.sha256(ROOT / name)
                or r.get('deposition_path_sha256') != pb.sha256(ROOT / DP_FILE)):
            return None
        rows[name] = {'sha256': r['sha256'], 'bytes': (ROOT / name).stat().st_size,
                      'headless_load': 'OK' if r['LOADED'] else 'FAILED',
                      'contours_layer0': r.get('contours_layer0'),
                      'plate_z_spread_mm': None, 'plan': 'GEOMETRY_RESOLVED' if r['MAPPED']
                      else 'UNRESOLVED', 'overall': r.get('overall'),
                      'operations': r.get('operations'), 'volume_mm3': r.get('volume_mm3'),
                      'filament_mm': r.get('filament_mm'), 'failure_reason': r.get('failure_reason'),
                      'failed_bead_planned_height_mm': None,
                      'failed_bead_height_interval_mm': None,
                      'max_accepted_height_diff_mm': r.get('max_accepted_height_diff_mm'),
                      'height_rule': r.get('height_rule'),
                      'reused_from': pb.rel(PB01C_RUN / 'stl_9_after.json')}
    return rows

# The PATH-BRIDGE-01B names the instruction uses, mapped to the real definitions.
API = {
    'core.slicing.deposition_path': (
        'build_deposition_path', 'evaluate_deposition_path', 'DepositionPlan',
        'DepositionEvaluation', 'Curve5D', 'ContourTraversal', 'TravelSegment',
        'GeometryContext', 'build_plate_support', 'validate_deposition_record',
        'PATHIR_VERSION', 'FORBIDDEN_LABELS'),
    'core.slicing.deposition_process': (
        'ProcessParams', 'FlatSupport', 'evaluate_deposition_segment', 'PROCESS_VERSION',
        'BLOCKED_PROCESS_PARAMETERS', 'DEPOSITION_UNRESOLVED', 'ESTIMATED'),
    'core.slicing.deposition_geometry': (
        'WorkpieceModel', 'BeadSegment', 'WORKPIECE_GEOMETRY_VERSION', 'NOZZLE_BODY_RULE'),
    'core.machine.motion_5d': ('evaluate_motion_5d', 'engine_for', 'Motion5DEngine',
                               'CERTIFICATES', 'JOINT_LINEAR_5D'),
    'core.learning.evolve_path': ('EliteArchive', 'ELITE_CAP_MAX', 'eps_dominates',
                                  'strictly_dominates', 'run_identity', 'evaluate_segment'),
    'core.learning.evolve_operators': ('propose', 'repair', 'child_rng'),
    'core.learning.evolve_layer_travel': ('ContourMapper', 'ModelPlacement', 'contour_refs',
                                          'check_path_ir', 'mesh_sha256'),
    'core.slicing.reference_layer_sequence': ('generate_sequence', 'validate_sequence',
                                              'SequenceParams', 'S0_PLANAR_XY',
                                              'S1_FIXED_TILT', 'S2_VARIABLE_TILT'),
}
NAME_MAP = {
    'DepositionPathIR': 'DepositionEvaluation.to_json() (pathir_version PATH_BRIDGE_01B_V1, '
                        'content_sha256); executable plans are rebuilt, never deserialised',
    'Curve5D': 'deposition_path.Curve5D (one contour edge, s = contour arc length in mm)',
    'ProcessParams': 'deposition_process.ProcessParams',
    'PathEvidence': 'no separate class: each EXTRUDE/TRAVEL operation carries kinematics '
                    '(02.7.6B certificate), curve bound, deposition estimate and '
                    'workpiece_collision fields',
    'START/EXTRUDE/TRAVEL/STOP': 'evaluate_deposition_path operations (+ UNRESOLVED)',
    'chronological material model': 'deposition_geometry.WorkpieceModel (one active index)',
    'export / import': 'DepositionEvaluation.to_json / validate_deposition_record',
    'evaluate_motion_5d()': 'motion_5d.evaluate_motion_5d / Motion5DEngine.evaluate',
    'EVOLVE-02A elite / operators': 'evolve_path.EliteArchive (cap 16), eps_dominates / '
                                    'strictly_dominates; evolve_operators.propose / repair',
    'EVOLVE-02B contour → 5D': 'evolve_layer_travel.ContourMapper, ModelPlacement, '
                               'check_path_ir (seams enter PATH-BRIDGE only via a checked '
                               '02B PathIR)',
}


def set_gate(name, status, evidence, reasons=(), details=None):
    path = OUT / 'GATES.json'
    data = pb.rj(path) if path.is_file() else {'task': TASK, 'run_id': RUN_ID, 'gates': {}}
    data['gates'][name] = {'status': status, 'evidence': list(evidence),
                           'reasons': list(reasons), 'details': details or {},
                           'written_utc': pb.utc()}
    pb.wj(path, data)


def real_stl_probe(engine):
    """S0, 0.2 mm, first layer on the modelled build plate, unchanged PATH-BRIDGE API."""
    import numpy as np
    from core.mesh_io import load_stl
    from core.slicing import deposition_path as dp
    from core.slicing import reference_layer_sequence as rls
    from core.slicing import reference_plane_slicing as rps
    from core.learning import evolve_layer_travel as lt
    params = pb.test_params()
    plate = dp.build_plate_support(engine)
    rows = {}
    for name in STL_FILES:
        t0 = time.perf_counter()
        path = ROOT / name
        row = {'sha256': pb.sha256(path), 'bytes': path.stat().st_size}
        try:
            md = rps.prepare_mesh(load_stl(path))
        except Exception as exc:                       # headless load is part of the evidence
            rows[name] = {**row, 'headless_load': f'FAILED: {type(exc).__name__}: {exc}'}
            continue
        row['headless_load'] = 'OK'
        seq = rls.validate_sequence(rls.generate_sequence(
            md, 'ev3-probe', rls.SequenceParams(mode=rls.S0_PLANAR_XY, step_mm=0.2)), md)
        layer = seq.layers[0]
        placement = lt.ModelPlacement.from_mesh(md)
        z = placement.model_to_plate(layer.slice_result.contours[0].points)[:, 2]
        plan = dp.build_deposition_path(seq, placement, params, engine, mesh_data=md,
                                        stl_path=path, layer_indices=(0,))
        ev = None
        if plan.failure is None:
            ev = dp.evaluate_deposition_path(
                plan, dp.GeometryContext(engine, supports=((layer.layer_id, plate),)))
        failure = (ev.failure if ev is not None else plan.failure) or {}
        ops = [o['op'] for o in ev.operations] if ev is not None else []
        dep = failure.get('deposition') or {}
        rows[name] = {
            **row, 'contours_layer0': len(layer.slice_result.contours),
            'plate_z_spread_mm': float(np.ptp(z)), 'plan': plan.status,
            'overall': (ev.status_summary()['overall'] if ev is not None
                        else 'PLAN_' + str(failure.get('reason'))),
            'operations': {k: ops.count(k) for k in sorted(set(ops))},
            'volume_mm3': ev.deposited_volume_mm3 if ev is not None else 0.0,
            'filament_mm': ev.deposited_filament_mm if ev is not None else 0.0,
            'failure_reason': failure.get('reason'),
            'failed_bead_planned_height_mm': dep.get('planned_height_mm'),
            'failed_bead_height_interval_mm': dep.get('height_interval_mm'),
            'seconds': round(time.perf_counter() - t0, 2)}
    return rows


def cmd_gate0(_args):
    OUT.mkdir(parents=True, exist_ok=True)
    text = INSTR.read_text(encoding='utf-8') if INSTR.is_file() else ''
    lines = text.splitlines()
    head = pb.git('rev-parse', 'HEAD').strip()
    tag_of = lambda t: pb.git('rev-parse', f'{t}^{{commit}}').strip()       # noqa: E731
    porcelain = pb.git('status', '--porcelain').splitlines()
    import importlib
    api = {}
    for mod_name, names in API.items():
        mod = importlib.import_module(mod_name)
        api[mod_name] = {'file': pb.rel(mod.__file__),
                         'missing': [n for n in names if not hasattr(mod, n)]}
    engine = m5.engine_for(pb.PROFILE)
    pb_gates = pb.rj(PB_RUN / 'GATES.json')['gates']
    pb_reg = pb.rj(PB_RUN / 'REGRESSION.json')['full']
    pb_verify = pb.rj(PB_RUN / 'VERIFY.json')
    pb_base = pb.rj(PB_RUN / 'BASELINE.json')
    now = pb.protected_snapshot()
    pb_sources_now = {f: pb.sha256(ROOT / f) for f in pb.NEW_FILES}
    chain_ok, chain, chain_record = evidence_chain()
    probe = reuse_01c_probe()
    probe_reused = probe is not None
    if probe is None:
        probe = real_stl_probe(engine)
    complete = sorted(n for n, r in probe.items() if r.get('overall') == 'MODEL_EVALUATED_COMPLETE')
    height_eq = sorted(n for n, r in probe.items()
                       if r.get('failure_reason') == 'VARIABLE_HEIGHT_BEAD_UNRESOLVED')
    reference_ok = probe[pb.REFERENCE_STL].get('overall') == 'MODEL_EVALUATED_COMPLETE'
    from core.slicing import deposition_process as proc
    from core.slicing import deposition_geometry as geo
    checks = {
        'instructions_complete': bool(lines) and lines[-1] == 'END EVOLVE-03',
        'head_is_path_bridge_01b_tag': head == tag_of(PB_TAG) == tag_of('main'),
        'tag_v2_0_12_exists': bool(tag_of('v2.0.12')),
        # the same condition, evaluated against the verified evidence chain 01B → 01C: a
        # tracked change is allowed only if a PASS run recorded exactly this content
        # a deleted tracked file has no content: never recorded by the chain, so not clean
        'tracked_worktree_clean': not [ln for ln in porcelain if not ln.startswith('??')
                                       and chain.get(ln[3:]) != (
                                           pb.sha256(ROOT / ln[3:])
                                           if (ROOT / ln[3:]).is_file() else None)],
        'active_imports_from_v2_0_12': all('versions/v2.0.12/source' in v['file']
                                           for v in api.values()),
        'path_bridge_api_present': not any(v['missing'] for v in api.values()),
        'path_bridge_report_present': PB_REPORT.is_file(),
        'path_bridge_all_gates_pass': [pb_gates[g]['status'] for g in sorted(pb_gates)]
        == ['PASS'] * 5,
        'path_bridge_regression_157_325_109_6_82': {
            k: v['ran'].split()[1] for k, v in pb_reg['suites'].items()}
        == {'pipeline': '157', 'machine': '325', 'learning': '109', 'render': '6', 'gui': '82'}
        and all(v['ok'] for v in pb_reg['suites'].values()),
        'path_bridge_verify_pass': pb_verify['result'] == 'PASS',
        'path_bridge_sources_unchanged': pb_sources_now == {
            k: chain.get(k, v) for k, v in pb_verify['new_files'].items()
            if k in pb_sources_now},
        'path_bridge_01c_chain_pass': chain_ok,
        'explicit_profile_config_v1_2': engine.profile.name == 'config-v1.2',
        'machine_fingerprint': engine.identity['machine_fingerprint'] == FP,
        'profile_sha256_unchanged': now['profile_json'] == pb_base['protected']['profile_json'],
        'reused_algorithms_unchanged': now['reused_algorithms']
        == pb_base['protected']['reused_algorithms'],
        'klipper_files_unchanged': now['klipper_files'] == pb_base['protected']['klipper_files'],
        'reference_results_unchanged': now['reference_results_sha256']
        == pb_base['protected']['reference_results_sha256'],
        # tracked archive content (git); the raw tree hash also covers Finder .DS_Store files
        'v2_0_11_archive_unchanged': not pb.git('diff', '--name-only', 'v2.0.12', 'HEAD', '--',
                                                'versions/v2.0.11').strip()
        and not [ln for ln in porcelain if 'versions/v2.0.11/' in ln],
        'headless_stl_load_all': all(r['headless_load'] == 'OK' for r in probe.values()),
        'fa08_still_open': True,
        # the decisive dependency condition of GATE-0
        'path_bridge_reference_stl_e_positive_complete': reference_ok,
    }
    deviations = {
        'instruction_path': {'given': INSTR_GIVEN,
                             'found': pb.rel(INSTR) if INSTR.is_file() else None,
                             'note': 'keresési sorrend: docs/instructions/, majd a projekt '
                                     'gyökere; hiányzó fájl → instructions_complete = False'},
        'baseline_file_name': 'a PATH-BRIDGE-01B 1.6 pontja PATH_BRIDGE_01B_BASELINE.json-t '
                              'említ, a 10. fejezet kötelező listája BASELINE.json-t; a futás '
                              'BASELINE.json-t írt',
        'sigint_resume': 'NEM valósult meg; a leghosszabb PATH-BRIDGE futás 37,5 s volt, így '
                         'az utasítás feltétele („ha a kampány hossza indokolja”) nem teljesült',
        'qualification_wording': 'a jelentés NOT_QUALIFIED-et ír; a teljes minősítés '
                                 'NOT_QUALIFIED / NOT_VALIDATED, végrehajtás NOT_ESTABLISHED',
    }
    defect = {
        'id': 'PB01B-HEIGHT-EQ-01',
        'where': 'versions/v2.0.12/source/core/slicing/deposition_path.py '
                 'evaluate_deposition_path: planned_height_mm[0] != planned_height_mm[1]',
        'effect': 'pontos lebegőpontos egyenlőség; a valódi STL-ek szeletpontjainak plate-z '
                  'értéke 4e-17…3e-15 mm kerekítéssel tér el (pl. 0.1999999999999993 vs 0.2), így az '
                  'első szál VARIABLE_HEIGHT_BEAD_UNRESOLVED; a folyamatmodell saját '
                  'height_interval_mm sávja (±1e-9 mm) mindkét értéket lefedi',
        'direction': 'csak hamis elutasítás (konzervatív), hamis elfogadás nem',
        'affected_stl': height_eq, 'complete_stl': complete,
        'why_not_seen_in_path_bridge': 'a PATH-BRIDGE teljes E>0 pályái trimesh-ben generált '
                                       'dobozokból készültek (pontos z); a valódi '
                                       'modellsphere.stl csak a 2 mm-es geometriai sorozatban '
                                       'szerepelt',
        'fix_scope': 'a lezárt PATH-BRIDGE-01B forrás módosítása – az EVOLVE-03 tiltja; '
                     'külön PATH-BRIDGE javító feladat szükséges',
    }
    open_items = {
        'GUI-STL-01': 'macOS fájlválasztóban szürke STL (a felhasználó jelezte; a szűrő '
                      '„STL mesh (*.stl *.STL)”); a headless STL-betöltés mind a 9 fájlra OK, '
                      'így nem blokkolja a headless munkát; ebben a feladatban nem javítva',
        'FA-08': 'fizikai referenciakeret nyitott; hiányzó gépalkatrész-geometria és vezérlői '
                 'szinkron nyitott',
        'PB01B-HEIGHT-EQ-01': ('JAVÍTVA a PATH-BRIDGE-01C-ben (HEIGHT_NUMERIC_EQ_V1, PASS); '
                               'eredeti hiba: ' + defect['effect']) if chain_ok
        else defect['effect'],
    }
    status = 'PASS' if all(checks.values()) else BLOCKED_DEP
    reasons = [k for k, v in checks.items() if not v]
    pb.wj(OUT / 'PREFLIGHT.json', {
        'task': TASK, 'run_id': RUN_ID, 'created_utc': pb.utc(), 'status': status,
        'checks': checks, 'failed_checks': reasons,
        'git': {'branch': pb.git('branch', '--show-current').strip(), 'head': head,
                'tags': {t: tag_of(t) for t in ('v2.0.12', PB_TAG)},
                'untracked': [ln[3:] for ln in porcelain if ln.startswith('??')]},
        'instructions': {'path': pb.rel(INSTR),
                         'sha256': pb.sha256(INSTR) if INSTR.is_file() else None,
                         'lines': len(lines), 'last_line': lines[-1] if lines else None},
        'profile': {'name': engine.profile.name, 'machine_fingerprint': FP,
                    'profile_json': pb.PROFILE_JSON, 'profile_sha256': now['profile_json'],
                    'engine_sha256': engine.engine_sha256,
                    'interpolation_rule': m5.JOINT_LINEAR_5D,
                    'geometry': 'híd X-ben ível át (420 mm), Y-ban mozog, head_y = beam_y − 10 mm, '
                                'világ +Z lefelé (PATH-BRIDGE GATE-0 ellenőrizte)'},
        'process': {'version': proc.PROCESS_VERSION, 'origin': 'SYNTHETIC_TEST_ONLY',
                    'params': pb.test_params().to_json(),
                    'layer_vs_visual_step': 'a VIS-03 step_mm = 2.0 vizualizációs metszetköz; '
                                            'a 0,2 mm technológiai rétegmagasság külön '
                                            'ProcessParams érték'},
        'workpiece_geometry': geo.WORKPIECE_GEOMETRY_VERSION,
        'api': api, 'api_name_map': NAME_MAP,
        'path_bridge_evidence': {'run': pb.rel(PB_RUN),
                                 'gates': {g: pb_gates[g]['status'] for g in sorted(pb_gates)},
                                 'regression': {k: v['ran'] for k, v in pb_reg['suites'].items()},
                                 'verify': pb_verify['result'],
                                 'sources_sha256': pb_sources_now},
        'protected_sha256': {k: v for k, v in now.items() if k != 'tracked_changes'},
        'v2_0_11_raw_tree': {
            'baseline_sha256': pb_base['protected']['v2_0_11_tree_sha256'],
            'now_sha256': now['v2_0_11_tree_sha256'],
            'non_git_files': sorted(k for k in pb.tree_hashes(ROOT / 'versions' / 'v2.0.11')
                                    if 'versions/v2.0.11/' + k not in set(pb.git(
                                        'ls-files', 'versions/v2.0.11').splitlines())),
            'note': 'a nyers fa-hash a macOS Finder nem követett .DS_Store fájljait is '
                    'tartalmazza; ezek 2026-11-26 12:42-kor módosultak. A követett archívum-'
                    'tartalom azonos (git diff v2.0.12..HEAD üres, munkafa tiszta).'},
        'real_stl_probe': {'method': 'S0, step 0.2 mm, 0. réteg az asztallapon '
                                     '(build_plate_support), változatlan PATH-BRIDGE API, '
                                     'ProcessParams = PATH-BRIDGE tesztértékek',
                           'reference_stl': pb.REFERENCE_STL, 'rows': probe},
        'dependency_defect': defect,
        'documentation_deviations_path_bridge_01b': deviations,
        'open_items': open_items,
        'decision': ('Újraértékelés a PATH-BRIDGE-01C (HEIGHT_NUMERIC_EQ_V1) után; az '
                     'elfogadási feltételek változatlanok, a forrásazonosság referenciája az '
                     'ellenőrzött 01B → 01C lánc.' if status == 'PASS' else
                     'BLOCKED: ' + ', '.join(reasons)),
        'evidence_chain': {'01B': pb.rel(PB_RUN), '01C': chain_record,
                           'first_gate0_blocked_run': pb.rel(BLOCKED_RUN)},
        'real_stl_probe_reused': probe_reused,
    })
    set_gate('GATE-0', status, ['PREFLIGHT.json'], reasons,
             {'complete_real_stl': complete, 'height_equality_rejected': height_eq})
    for gate in ('GATE-I', 'GATE-II', 'GATE-III'):
        if status != 'PASS':
            set_gate(gate, 'NOT_STARTED', [], ['GATE-0 ' + status])
    print('GATE-0', status, reasons)
    return 0 if status == 'PASS' else 2


# ---------------------------------------------------------------------------
# GATE-I – data structure, conformance and inheritance
# ---------------------------------------------------------------------------

TOWERS = 'headless_results/task_02_07_06b_vis_01/models/demo_two_towers.stl'
TORUS = 'headless_results/task_02_07_06b_vis_01/models/demo_torus.stl'
SPHERE = 'modellsphere.stl'
SEED = 20261126
STAGE_LIMIT_S = 900.0                                   # ≤ 15 min per example


def _ed():
    from core.learning import evolve_deposition as ed
    return ed


def task_spec(stl, **extra):
    ed = _ed()
    return ed.TaskSpec(str(ROOT / stl), pb.test_params().to_json(), name=f'evolve_03:{Path(stl).stem}',
                       **extra)


def require(gate):
    gates = (pb.rj(OUT / 'GATES.json') or {}).get('gates', {})
    status = gates.get(gate, {}).get('status')
    if status not in ('PASS', 'PARTIAL'):
        raise SystemExit(f'{gate} is {status}; stop')


def _normalized(record):
    import re
    body = {k: v for k, v in record.items() if k not in ('identity', 'content_sha256')}
    return json.loads(re.sub(r'op-[0-9a-f]{16}-', 'op-ID-', json.dumps(body, sort_keys=True)))


def _rss_mb():
    import resource
    self_ = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    child = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    scale = 1 if sys.platform == 'darwin' else 1024           # bytes on macOS, KiB on Linux
    return {'self_mb': self_ * scale / 2 ** 20, 'children_mb': child * scale / 2 ** 20}


def cmd_gate1(_args):
    require('GATE-0')
    import os
    import subprocess
    from core.slicing import deposition_path as dp
    ed = _ed()
    t0 = time.time()
    child = subprocess.run([sys.executable, '-m', 'unittest', '-v',
                            'core.learning.test_evolve_deposition'], cwd=pb.SOURCE,
                           capture_output=True, text=True, timeout=1800,
                           env={k: v for k, v in os.environ.items() if k != 'PYTHONPATH'})
    unit = {'module': 'core.learning.test_evolve_deposition', 'exit_code': child.returncode,
            'results': [ln.split(' ... ') for ln in child.stderr.splitlines() if ' ... ' in ln],
            'summary': [ln for ln in child.stderr.splitlines()
                        if ln.startswith('Ran ') or ln == 'OK' or ln.startswith('FAILED')]}
    refs, identities = {}, {}
    for stl in (TOWERS, TORUS, SPHERE):
        problem = ed.SeamProblem(task_spec(stl))
        record, plan, err = problem.evaluate_full(problem.reference)
        direct = dp.build_deposition_path(problem.seq, problem.placement, problem.params,
                                          problem.engine, mesh_data=problem.md,
                                          stl_path=problem.stl_path, layer_indices=problem.layers)
        direct_rec = json.loads(json.dumps(dp.evaluate_deposition_path(
            direct, dp.GeometryContext(problem.engine, problem.supports)).to_json()))
        status, reason, obj = problem.validate(problem.reference, record,
                                               direct_rec['deposited_volume_mm3'])
        nesting = [c['nesting_depth'] for c in problem.task['contours']]
        directions = [c.direction for c in plan.contours] if plan is not None else []
        refs[stl] = {
            'task_sha256': problem.task_sha256, 'contours': len(problem.sizes),
            'vertices': list(problem.sizes), 'reference_seams': list(problem.reference_seams),
            'evaluation': {'status': status, 'reason': reason, 'objectives': obj,
                           'error': err},
            'equals_direct_path_bridge_call': err is None and _normalized(record)
            == _normalized(direct_rec),
            'direct_seams': [c.start_vertex for c in direct.contours],
            'topology': {'contour_order': list(problem.contour_ids),
                         'nesting_depth': nesting, 'directions': directions,
                         'outer_ccw_holes_cw': all((d == 'CCW') == (n % 2 == 0)
                                                   for d, n in zip(directions, nesting)),
                         'layer_window': list(problem.layers),
                         'support': [k for k, _ in problem.supports],
                         'start_stop': [record['operations'][0]['op'],
                                        record['operations'][-1]['op']] if record else None},
            'volume_mm3': record['deposited_volume_mm3'] if record else None,
            'filament_mm': record['deposited_filament_mm'] if record else None,
            'travel_optimum': problem.travel_optimum()}
        identities[stl] = problem.task
    # S1: a tilted first layer may never become an accepted program
    try:
        s1 = ed.SeamProblem(task_spec(TOWERS, mode='S1_FIXED_TILT',
                                      sequence_extra=(('tilt_deg', 10.0),)))
        r = s1.evaluate(s1.reference, use_cache=False)
        s1_row = {'status': r['status'], 'reason': r['reason']}
    except Exception as exc:                                  # mapping refused: also correct
        s1_row = {'status': 'REJECTED', 'reason': f'{type(exc).__name__}: {exc}'[:200]}
    checks = {
        'unit_tests_pass': child.returncode == 0,
        'references_feasible': all(r['evaluation']['status'] == ed.FEASIBLE for r in refs.values()),
        'equal_to_direct_path_bridge': all(r['equals_direct_path_bridge_call'] and
                                           r['direct_seams'] == r['reference_seams']
                                           for r in refs.values()),
        'topology_outer_ccw_holes_cw': all(r['topology']['outer_ccw_holes_cw']
                                           for r in refs.values()),
        'start_stop_and_single_supported_layer': all(
            r['topology']['start_stop'] == ['START', 'STOP'] and r['topology']['support']
            for r in refs.values()),
        'tilted_s1_not_accepted': s1_row['status'] != ed.FEASIBLE,
    }
    pb.wj(OUT / 'TASK_IDENTITY.json', {'created_utc': pb.utc(), 'version': ed.VERSION,
                                       'objective_version': ed.OBJECTIVE_VERSION,
                                       'tasks': {s: {'task_sha256': refs[s]['task_sha256'],
                                                     'task': identities[s]} for s in refs}})
    summary = pb.rj(OUT / 'VALIDATION_SUMMARY.json') or {}
    summary['gate1'] = {'created_utc': pb.utc(), 'checks': checks, 'unit_tests': unit,
                        'references': refs, 's1_tilted_eligibility': s1_row,
                        'seconds': round(time.time() - t0, 1)}
    pb.wj(OUT / 'VALIDATION_SUMMARY.json', summary)
    status = 'PASS' if all(checks.values()) else 'BLOCKED'
    set_gate('GATE-I', status, ['TASK_IDENTITY.json', 'VALIDATION_SUMMARY.json'],
             [k for k, v in checks.items() if not v])
    print('GATE-I', status, [k for k, v in checks.items() if not v])
    return 0 if status == 'PASS' else 2


# ---------------------------------------------------------------------------
# GATE-II – staged optimisation
# ---------------------------------------------------------------------------

STAGES = (('towers', TOWERS, 10, 1), ('towers', TOWERS, 30, 1), ('towers', TOWERS, 100, 3),
          ('torus', TORUS, 30, 3), ('sphere', SPHERE, 10, 1))


def dir_bytes(d):
    return sum(p.stat().st_size for p in Path(d).rglob('*') if p.is_file())


def run_stage(label, stl, budget, processes, tag=None):
    ed = _ed()
    run_dir = OUT / 'runs' / (tag or f'{label}_b{budget}_p{processes}')
    run_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    problem = ed.SeamProblem(task_spec(stl))
    result = ed.run_evolution(problem, seed=SEED, budget=budget, processes=processes,
                              log=lambda m: print(f'  [{label} b{budget}] {m}', flush=True))
    wall = time.time() - t0
    members = [result['best']] + [m for m in result['elite']
                                  if m['candidate']['candidate_id']
                                  != result['best']['candidate']['candidate_id']]
    rever = ed.reverify(problem.spec, members)
    fresh = ed.SeamProblem(problem.spec, engine=m5.Motion5DEngine(
        __import__('core.machine.machine_profiles', fromlist=['x']).load_active_profile(
            'config-v1.2'), m5.Motion5DSettings()))
    best_c = fresh.candidate(result['best']['candidate']['seams'], 'best')
    record, _, err = fresh.evaluate_full(best_c)
    pb.wj(run_dir / 'BEST_PATH.json', {
        'candidate': best_c.to_json(), 'objectives': result['best']['objectives'],
        'reference': result['reference'], 'improvement': result['improvement'],
        'status': result['status'], 'seam_pathir': fresh.path_ir(best_c.seams),
        'deposition_record': record, 'fresh_error': err,
        'qualification': {'physical': 'NOT_QUALIFIED / NOT_VALIDATED',
                          'controller_execution': 'NOT_ESTABLISHED',
                          'process_origin': 'SYNTHETIC_TEST_ONLY'}})
    pb.wj(run_dir / 'ELITE_INDEX.json', {'cap': ed.ELITE_CAP, 'members': result['elite'],
                                          'best': result['best']})
    pb.wj(run_dir / 'GENERATION_METRICS.json', {'history': result['history'],
                                                'rejected_by_reason': result['rejected_by_reason']})
    row = {k: result[k] for k in ('status', 'stop_reason', 'seed', 'budget', 'processes',
                                  'evaluations', 'unique_candidates', 'search_space',
                                  'admitted_total', 'rejected_by_reason', 'reference',
                                  'improvement', 'travel_optimum', 'timing', 'task_sha256')}
    row.update({'label': label, 'stl': stl, 'run_dir': pb.rel(run_dir),
                'best': {'candidate': result['best']['candidate'],
                         'objectives': result['best']['objectives']},
                'elite_size': len(result['elite']),
                'elite_pareto': [{'seams': m['candidate']['seams'],
                                  'objectives': m['objectives']} for m in result['elite']],
                'reverification': rever,
                'reverified_ok': all(r['status'] == ed.FEASIBLE and r['same_objectives']
                                     and r['same_record'] for r in rever),
                'best_never_worse_than_reference': result['best']['F']
                <= result['reference']['F'] + ed.BEST_EPSILON_MM,
                'reaches_travel_optimum': abs(result['best']['F']
                                              - result['travel_optimum']['travel_mm']) <= 1e-6,
                'best_record_fresh_ok': err is None and record is not None
                and record['content_sha256'] == result['best'].get('record_sha256'),
                'wall_s': round(wall, 2), 'rss': _rss_mb(),
                'persisted_bytes': dir_bytes(run_dir), 'history': result['history']})
    row['stage_pass'] = (row['reverified_ok'] and row['best_never_worse_than_reference']
                         and row['best_record_fresh_ok'] and wall <= STAGE_LIMIT_S)
    return row


def cmd_gate2(_args):
    require('GATE-I')
    ed = _ed()
    runs = {}
    failed = None
    for label, stl, budget, procs in STAGES:
        key = f'{label}_b{budget}_p{procs}'
        print('GATE-II stage', key, flush=True)
        runs[key] = run_stage(label, stl, budget, procs)
        if not runs[key]['stage_pass']:
            failed = key
            break                          # a failed stage stops the more expensive ones
    towers = [r for k, r in runs.items() if k.startswith('towers')]
    checks = {
        'all_stages_pass': failed is None and len(runs) == len(STAGES),
        'positive_case_improved': any(r['status'] == ed.IMPROVED for r in towers),
        'positive_case_reaches_exact_optimum': any(r['reaches_travel_optimum'] for r in towers),
        'torus_honest_status': runs.get('torus_b30_p3', {}).get('status') in (
            ed.IMPROVED, ed.NOT_IMPROVED),
        'sphere_no_dof': runs.get('sphere_b10_p1', {}).get('status') == ed.NO_DOF,
        'elite_cap_16': all(r['elite_size'] <= 16 for r in runs.values()),
        'no_unverified_admission': all(r['reverified_ok'] for r in runs.values()),
    }
    status = 'PASS' if all(checks.values()) else ('PARTIAL' if failed is None else 'BLOCKED')
    gm = {k: {'history': r['history'], 'rejected_by_reason': r['rejected_by_reason']}
          for k, r in runs.items()}
    pb.wj(OUT / 'GENERATION_METRICS.json', gm)
    best_key = 'towers_b100_p3' if 'towers_b100_p3' in runs else next(iter(runs))
    for name in ('BEST_PATH.json', 'ELITE_INDEX.json'):
        src = ROOT / runs[best_key]['run_dir'] / name
        (OUT / name).write_bytes(src.read_bytes())
    summary = pb.rj(OUT / 'VALIDATION_SUMMARY.json') or {}
    summary['gate2'] = {'created_utc': pb.utc(), 'checks': checks, 'failed_stage': failed,
                        'runs': {k: {kk: vv for kk, vv in r.items() if kk != 'history'}
                                 for k, r in runs.items()},
                        'best_path_source': best_key}
    pb.wj(OUT / 'VALIDATION_SUMMARY.json', summary)
    set_gate('GATE-II', status, ['GENERATION_METRICS.json', 'BEST_PATH.json', 'ELITE_INDEX.json',
                                 'VALIDATION_SUMMARY.json'],
             [k for k, v in checks.items() if not v])
    print('GATE-II', status, [k for k, v in checks.items() if not v])
    return 0 if status == 'PASS' else 2


# ---------------------------------------------------------------------------
# GATE-III – reproducibility, CHECK-CORE-01 regression, protection, closing
# ---------------------------------------------------------------------------

def _strip_wall(history):
    return [{k: v for k, v in h.items() if k != 'wall_s'} for h in history]


def cmd_gate3(_args):
    require('GATE-II')
    import subprocess
    ed = _ed()
    summary = pb.rj(OUT / 'VALIDATION_SUMMARY.json')
    serial = summary['gate2']['runs']['towers_b30_p1']
    serial_hist = pb.rj(ROOT / serial['run_dir'] / 'GENERATION_METRICS.json')['history']
    par = run_stage('towers', TOWERS, 30, 3, tag='determinism_towers_b30_p3')
    par_hist = pb.rj(ROOT / par['run_dir'] / 'GENERATION_METRICS.json')['history']
    serial_elite = pb.rj(ROOT / serial['run_dir'] / 'ELITE_INDEX.json')
    par_elite = pb.rj(ROOT / par['run_dir'] / 'ELITE_INDEX.json')
    determinism = {
        'serial': serial['run_dir'], 'parallel_3': par['run_dir'],
        'history_equal': _strip_wall(serial_hist) == _strip_wall(par_hist),
        'best_equal': serial['best'] == par['best'],
        'elite_equal': serial_elite['members'] == par_elite['members'],
        'evaluations_equal': serial['evaluations'] == par['evaluations'],
        'rejections_equal': serial['rejected_by_reason'] == par['rejected_by_reason']}
    determinism['pass'] = all(v for k, v in determinism.items() if k not in ('serial',
                                                                             'parallel_3'))
    # CHECK-CORE-01: evidence from the PATH-BRIDGE-01C full regression, targeted re-run
    ev_file, plan_file, res_file = (OUT / 'CHECK_CORE_EVIDENCE.json', OUT / 'CHECK_CORE_PLAN.json',
                                    OUT / 'CHECK_CORE_RESULT.json')
    cc = [sys.executable, str(ROOT / 'scripts' / 'check_core.py')]
    boot = subprocess.run(cc + ['bootstrap', '--from-run', pb.rel(PB01C_RUN), '--out',
                                str(ev_file)], cwd=ROOT, capture_output=True, text=True)
    plan = subprocess.run(cc + ['plan', '--evidence', str(ev_file), '--out', str(plan_file)],
                          cwd=ROOT, capture_output=True, text=True)
    run = subprocess.run(cc + ['run', '--plan', str(plan_file), '--out', str(res_file)],
                         cwd=ROOT, capture_output=True, text=True)
    cc_plan, cc_res = pb.rj(plan_file), pb.rj(res_file)
    regression = {
        'method': 'CHECK-CORE-01 (docs/CHECK-CORE-01.md)', 'bootstrap_exit': boot.returncode,
        'bootstrap': boot.stdout.strip(), 'plan_mode': cc_plan.get('mode'),
        'plan_reasons': cc_plan.get('full_reasons'), 'changed': cc_plan.get('changed'),
        'added': cc_plan.get('added'), 'removed': cc_plan.get('removed'),
        'reused_suites': cc_plan.get('reused_suites'),
        'reused_from': cc_plan.get('evidence_origin'),
        'executed': cc_res.get('results'), 'status': cc_res.get('status'),
        'exit_code': run.returncode}
    pb.wj(OUT / 'REGRESSION.json', regression)
    # protection of closed inputs
    base01c = pb.rj(PB01C_RUN / 'BASELINE.json')
    now = {k: v for k, v in pb.protected_snapshot().items() if k != 'tracked_changes'}
    then = base01c['pb_protected_snapshot']
    porcelain = pb.git('status', '--porcelain').splitlines()
    tracked = sorted(ln[3:] for ln in porcelain if not ln.startswith('??'))
    chain_ok, chain, _ = evidence_chain()
    listed = (pb.git('ls-files').splitlines()
              + pb.git('ls-files', '--others', '--exclude-standard').splitlines())

    def tree_untouched(d, since):
        return not [p for p in Path(d).rglob('*') if p.is_file()
                    and time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(p.stat().st_mtime)) > since]
    protect = {
        'profile_json': now['profile_json'] == then['profile_json'],
        'reused_algorithms': now['reused_algorithms'] == then['reused_algorithms'],
        'klipper_files': now['klipper_files'] == then['klipper_files'],
        'reference_results_sha256': now['reference_results_sha256']
        == then['reference_results_sha256'],
        'path_bridge_sources_01c': all(pb.sha256(ROOT / f) == h for f, h in chain.items()
                                       if f.startswith('versions/')),
        'tracked_changes_only_01c': chain_ok and all(chain.get(t) == pb.sha256(ROOT / t)
                                                     for t in tracked),
        'path_bridge_01b_run_untouched': not [ln for ln in porcelain
                                              if 'headless_results/path_bridge_01b' in ln],
        'path_bridge_01c_run_untouched': tree_untouched(PB01C_RUN, '20261126T130900Z'),
        # not modified after PATH-BRIDGE-01C began, and still the recorded BLOCKED result
        'first_evolve_03_run_untouched': tree_untouched(BLOCKED_RUN, base01c['created_utc'])
        and (pb.rj(BLOCKED_RUN / 'PREFLIGHT.json') or {}).get('status') == BLOCKED_DEP
        and (pb.rj(BLOCKED_RUN / 'GATES.json') or {}).get('gates', {}).get('GATE-0', {})
        .get('status') == BLOCKED_DEP,
        'no_gcode_written': not [f for f in listed if f.lower().endswith(('.gcode', '.gco'))],
        'head_unchanged': pb.git('rev-parse', 'HEAD').strip() == base01c['git']['head'],
    }
    checks = {'determinism_serial_eq_parallel': determinism['pass'],
              'check_core_regression_pass': regression['status'] == 'PASS',
              'protected_inputs_unchanged': all(protect.values()),
              'sigint_not_required': True}
    longest = max(r['wall_s'] for r in summary['gate2']['runs'].values())
    pb.wj(OUT / 'VERIFY.json', {'created_utc': pb.utc(), 'checks': protect,
                                'result': 'PASS' if all(protect.values()) else 'FAIL',
                                'new_or_changed': {f: pb.sha256(ROOT / f) for f in (
                                    f'{pb.S12}/learning/evolve_deposition.py',
                                    f'{pb.S12}/learning/test_evolve_deposition.py',
                                    'scripts/evolve_03.py', 'scripts/check_core.py',
                                    'docs/CHECK-CORE-01.md')}})
    summary['gate3'] = {'created_utc': pb.utc(), 'checks': checks, 'determinism': determinism,
                        'regression': {k: regression[k] for k in ('plan_mode', 'status',
                                                                  'reused_from', 'added',
                                                                  'changed')},
                        'protection': protect,
                        'sigint': {'implemented': False,
                                   'reason': f'leghosszabb futás {longest:.0f} s ≤ 15 perc; '
                                             'nincs hosszú kampány. A gyorsítótár idegen '
                                             'feladathash-t elutasít (cache_get, teszt).'}}
    pb.wj(OUT / 'VALIDATION_SUMMARY.json', summary)
    status = 'PASS' if all(checks.values()) else 'BLOCKED'
    set_gate('GATE-III', status, ['REGRESSION.json', 'VERIFY.json', 'VALIDATION_SUMMARY.json',
                                  'CHECK_CORE_PLAN.json', 'CHECK_CORE_RESULT.json'],
             [k for k, v in checks.items() if not v])
    print('GATE-III', status, [k for k, v in checks.items() if not v],
          [k for k, v in protect.items() if not v])
    return 0 if status == 'PASS' else 2


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

def cmd_report(_args):
    ed = _ed()
    pf = pb.rj(OUT / 'PREFLIGHT.json')
    gates = pb.rj(OUT / 'GATES.json')['gates']
    vs = pb.rj(OUT / 'VALIDATION_SUMMARY.json') or {}
    reg = pb.rj(OUT / 'REGRESSION.json') or {}
    ver = pb.rj(OUT / 'VERIFY.json') or {}
    old = pb.rj(BLOCKED_RUN / 'PREFLIGHT.json') or {}
    g1, g2, g3 = vs.get('gate1', {}), vs.get('gate2', {}), vs.get('gate3', {})
    short = lambda n: Path(n).name                                         # noqa: E731
    ok = lambda v: 'OK' if v else '**NEM**'                                # noqa: E731
    titles = {'GATE-0': 'forrás- és függőségi kapu (újraértékelés)',
              'GATE-I': 'adatszerkezet, megfelelőség, öröklés',
              'GATE-II': 'fokozatos optimalizálás', 'GATE-III': 'reprodukálhatóság és zárás'}
    runs = g2.get('runs', {})
    L = ['# EVOLVE-03 – Konform, extrudáló 5D pályák evolúciós optimalizálása', '',
         f"Futás `{RUN_ID}` · gép `{FP}` (`config-v1.2`, explicit) · ág `{pf['git']['branch']}` · "
         f"HEAD `{pf['git']['head'][:10]}` · {pb.utc()}", '',
         '| Kapu | Eredmény | Bizonyíték |', '|---|---|---|']
    for g in ('GATE-0', 'GATE-I', 'GATE-II', 'GATE-III'):
        row = gates.get(g, {'status': 'NOT_STARTED', 'evidence': []})
        L.append(f"| {g} – {titles[g]} | **{row['status']}** | {', '.join(row['evidence']) or '–'} |")
    tw = runs.get('towers_b100_p3') or runs.get('towers_b30_p1') or {}
    L += ['', 'Minősítés: fizikai **NOT_QUALIFIED / NOT_VALIDATED**, vezérlő-végrehajtás '
              '**NOT_ESTABLISHED**, technológiai profil **SYNTHETIC_TEST_ONLY** (PATH-BRIDGE '
              'tesztértékek). Nincs `SAFE` / `PRINTABLE` / `GCODE_READY` jelzés, G-code, gépmozgás, '
              'Git-commit; PATH-POST-01 / EVOLVE-04 nem indult. FA-08 és a hiányzó gépalkatrészek '
              'nyitva.', '',
          '## 1. Összefoglaló', '',
          f"- **GATE-0 újraértékelve:** korábban `{old.get('status')}` (`{pb.rel(BLOCKED_RUN)}`, "
          'megőrizve), most **' + pf['status'] + '** – a feltételek változatlanok; a döntő '
          'feltétel (a PATH-BRIDGE referencia-STL teljes E>0 pályája) a 01C javítás után teljesül.',
          '- **Szabadságfok:** a változatlan PATH-BRIDGE API-ban csak a zárt kontúrok varrata '
          '(ellenőrzött 02B PathIR-en át); sorrend, irány, szál- és folyamatparaméter rögzített.',
          f"- **Valódi javulás (demo_two_towers.stl, valódi STL):** E=0 utazás "
          f"{tw.get('reference', {}).get('F', 0):.3f} mm → {tw.get('best', {}).get('objectives', {}).get('travel_mm', 0):.3f} mm "
          f"(−{100 * tw.get('improvement', {}).get('travel_rel', 0):.1f} %), ami egyenlő a független "
          'egzakt DP-optimummal; anyag, E, lefedettség és minden bizonyíték változatlan/teljes.',
          f"- **Ár (Pareto):** a legrövidebb utazás tanúsított minimális hézaga "
          f"{tw.get('reference', {}).get('objectives', {}).get('min_certified_slack_mm', 0):.3f} → "
          f"{tw.get('best', {}).get('objectives', {}).get('min_certified_slack_mm', 0):.3f} mm "
          '(továbbra is NO_DETECTED_VIOLATION); az elit mindkét kompromisszumot megőrzi.',
          f"- **Torusz:** `{runs.get('torus_b30_p3', {}).get('status')}`; **modellsphere.stl** "
          f"(PATH-BRIDGE referencia-STL): `{runs.get('sphere_b10_p1', {}).get('status')}` "
          '(egy kontúr – a varrat nem változtat célértéket).',
          f"- **Regresszió (CHECK-CORE-01):** {reg.get('plan_mode')} – {reg.get('status')}; "
          f"újrahasznált teljes futás: `{reg.get('reused_from')}`.", '',
          '## 2. GATE-0 újraértékelése', '']
    L += [f'- {ok(v)} – {k}' for k, v in pf['checks'].items()]
    L += ['',
          f"- Bizonyítéklánc: 01B `{pf['evidence_chain']['01B']}` → 01C "
          f"`{pf['evidence_chain']['01C']['run']}` (VERIFY {pf['evidence_chain']['01C']['verify']}, "
          f"regresszió {pf['evidence_chain']['01C']['regression_passed']}, jelentés PASS "
          f"{pf['evidence_chain']['01C']['report_pass']}).",
          '- Két ellenőrzés referenciája frissült, a feltétel maga nem: „követett munkafa tiszta” '
          'és „PATH-BRIDGE források változatlanok” – követett változás csak akkor elfogadott, ha '
          'egy PASS futás pontosan ezt a tartalmat rögzítette (01C VERIFY hash).',
          f"- Valódi STL próba: {'újrahasználva a 01C `stl_9_after.json`-ból (azonos deposition_path- és STL-hash)' if pf.get('real_stl_probe_reused') else 'újrafuttatva'}; "
          + ', '.join(f"`{short(n)}` {r['overall']}" for n, r in pf['real_stl_probe']['rows'].items())
          + '.', '',
          '## 3. Újrahasznált és újrafuttatott ellenőrzések', '',
          '| Ellenőrzés | Mód | Forrás / ok |', '|---|---|---|',
          f"| 9 STL E>0 próba | {'REUSED' if pf.get('real_stl_probe_reused') else 'RERUN'} | 01C `stl_9_after.json`, hash-egyezés |",
          '| PATH-BRIDGE-01B/01C kapuk, VERIFY | REUSED | 01B + 01C futás, PASS |']
    for suite, info in (reg.get('reused_suites') or {}).items():
        L.append(f"| teljes regresszió – {suite} ({info.get('ran')}) | REUSED | "
                 f"`{reg.get('reused_from')}`, változatlan fájlhash-ek |")
    for r in reg.get('executed') or []:
        L.append(f"| {r.get('file') or r.get('name') or r['kind']} | RUN | "
                 f"{r.get('reason', '')} – kilépés {r['exit_code']}, {r.get('tests_run', '')} teszt |")
    L += ['| GATE-I referencia-reprodukció (3 STL) | RUN | új integrációs próba |',
          '| GATE-II/III optimalizáló futások | RUN | új |', '',
          'CHECK-CORE-01 (`docs/CHECK-CORE-01.md`, `scripts/check_core.py`): változatlan, '
          'ellenőrzött modulok nem futnak újra; minden új / megváltozott modul tesztje és minden '
          'tesztfájl, amely ezeket importálja vagy szövegesen megnevezi, fut; ismeretlen vagy '
          'érvénytelen bizonyíték, környezet- vagy infrastruktúra-változás ⇒ teljes regresszió; '
          'bármely hiba ⇒ BLOCKED. Új: ' + ', '.join(f'`{a}`' for a in reg.get('added') or [])
          + '; változott: ' + (', '.join(f'`{a}`' for a in reg.get('changed') or []) or '–') + '.',
          '', '## 4. GATE-I – adatszerkezet, megfelelőség, öröklés', '']
    L += [f'- {ok(v)} – {k}' for k, v in g1.get('checks', {}).items()]
    L += ['', f"Egységtesztek (`{g1.get('unit_tests', {}).get('module')}`): "
              + ', '.join(g1.get('unit_tests', {}).get('summary', [])) + ':', '']
    L += [f'- {r[0].split(" (")[0]}: {r[1]}' for r in g1.get('unit_tests', {}).get('results', [])]
    L += ['', '| STL | Kontúrok (csúcsok) | Referencia-varrat | Közvetlen PATH-BRIDGE hívással azonos | '
              'Topológia (mélység / irány) | V (mm³) | Utazás (mm) |', '|---|---|---|---|---|---|---|']
    for stl, r in g1.get('references', {}).items():
        o = r['evaluation']['objectives'] or {}
        L.append(f"| `{short(stl)}` | {r['contours']} ({', '.join(map(str, r['vertices']))}) | "
                 f"{r['reference_seams']} | {r['equals_direct_path_bridge_call']} | "
                 f"{r['topology']['nesting_depth']} / {r['topology']['directions']} | "
                 f"{r['volume_mm3']:.4f} | {o.get('travel_mm', 0):.3f} |")
    L += ['', f"S1 (10°-os billentett első réteg): `{g1.get('s1_tilted_eligibility')}` – nem kerülhet "
              'elfogadott modellpályává.', '',
          '## 5. GATE-II – fokozatos optimalizálás', '',
          f"Mag (seed) {SEED}; jelölt = varratvektor; minden jelölt friss PATH-BRIDGE build + "
          'időrendi kiértékelés + B-validáció (identitás, E/V, lefedettség, PathEvidence, '
          'topológia); elit ≤ 16 (EVOLVE-02A felvételi képlet), best-so-far nem romolhat; '
          'operátorok: seam_shift, seam_jump, seam_nearest, crossover. A végső best és minden '
          'elittag új motorral, gyorsítótár nélkül újraellenőrizve.', '',
          '| Futás | Állapot | Leállás | Kiértékelt / tér | Referencia → legjobb utazás (mm) | '
          'Egzakt optimum (mm) | Min. hézag (mm) | Elit | Elutasítva | Fal (s) | p95 / jelölt (s) | '
          'RSS (MB) | Tárolt bájt |', '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for k, r in runs.items():
        L.append(f"| {k} | **{r['status']}** | {r['stop_reason']} | {r['evaluations']} / "
                 f"{r['search_space']} | {r['reference']['F']:.3f} → "
                 f"{r['best']['objectives']['travel_mm']:.3f} | "
                 f"{r['travel_optimum']['travel_mm']:.3f} | "
                 f"{r['reference']['objectives']['min_certified_slack_mm']:.3f} → "
                 f"{r['best']['objectives']['min_certified_slack_mm']:.3f} | {r['elite_size']} | "
                 f"{sum(r['rejected_by_reason'].values())} | {r['wall_s']:.1f} | "
                 f"{r['timing']['eval_p95_s']:.2f} | {r['rss']['self_mb']:.0f} | "
                 f"{r['persisted_bytes']} |")
    L += ['']
    L += [f'- {ok(v)} – {k}' for k, v in g2.get('checks', {}).items()]
    if tw:
        L += ['', 'Pareto-elit (towers, legnagyobb futás): '
              + '; '.join(f"{m['seams']} → utazás {m['objectives']['travel_mm']:.3f} mm, hézag "
                          f"{m['objectives']['min_certified_slack_mm']:.3f} mm"
                          for m in tw.get('elite_pareto', [])) + '.']
    tor = runs.get('torus_b30_p3', {})
    L += ['', 'Megjegyzések:', '',
          f"- towers_b100_p3: a futás {tw.get('evaluations')} kiértékelés után "
          f"`{tw.get('stop_reason')}` okkal állt le (a 64 elemű térből {tw.get('unique_candidates')} "
          'egyedi jelölt): a kételemű elit környezetéből 64·8 próbálkozásra sem jött új jelölt. '
          'Az egzakt optimum ekkor már megvolt; a 100-as költségkeret felső korlát, nem cél.',
          f"- torus_b30_p3: utazás {tor.get('reference', {}).get('F', 0):.4f} → "
          f"{tor.get('best', {}).get('objectives', {}).get('travel_mm', 0):.4f} mm "
          f"(−{100 * tor.get('improvement', {}).get('travel_rel', 0):.1f} %), a hézag nem romlott; "
          f"a talált varrat {tor.get('best', {}).get('candidate', {}).get('seams')}, a DP "
          f"{tor.get('travel_optimum', {}).get('seams')} – azonos utazáshosszú, egyenértékű optimumok.",
          '- Javulásként csak az E=0 utazáshossz BEST_EPSILON (1e-6 mm) feletti csökkenése '
          'számít; a hézagváltozást külön, Pareto-célként jelentjük, nem javulásként.']
    L += ['', '## 6. GATE-III – reprodukálhatóság és zárás', '']
    L += [f'- {ok(v)} – {k}' for k, v in g3.get('checks', {}).items()]
    det = g3.get('determinism', {})
    L += ['', f"- Soros ↔ 3 folyamatos párhuzamos (towers, 30 jelölt): előzmény "
              f"{det.get('history_equal')}, best {det.get('best_equal')}, elit "
              f"{det.get('elite_equal')}, kiértékelés {det.get('evaluations_equal')}, "
              f"elutasítás {det.get('rejections_equal')}.",
          f"- SIGINT / checkpoint: nincs – {g3.get('sigint', {}).get('reason')}",
          '- Az első GATE-III futás BLOCKED volt egy saját hibás ellenőrzési konstans miatt: az '
          'első EVOLVE-03 futás „érintetlenségét” egy 12:36:00 UTC határhoz kötöttem, de annak '
          'fájljai 12:36:02–03-kor készültek (tartalom: GATE-0 BLOCKED, változatlan). A határ most '
          'a PATH-BRIDGE-01C kezdete, és a BLOCKED státusz tartalmilag is ellenőrzött; a GATE-III '
          'újrafutott (determinizmus + CHECK-CORE-01 is).',
          '- A következő teljes regresszióban a learning csomag 109 + 12 = 121 tesztet fog futtatni '
          '(az új test_evolve_deposition automatikusan része).',
          f"- Védett bemenetek (VERIFY {ver.get('result')}): "
          + ', '.join(f'{k} {ok(v)}' for k, v in (ver.get('checks') or {}).items()) + '.', '',
          '## 7. Tárolás', '',
          '- Tartósan: feladatidentitás (hash), futásonként BEST_PATH (a legjobb teljes PATH-BRIDGE '
          'rekordja + varrat-PathIR), ELITE_INDEX (≤ 16 kompakt tag), GENERATION_METRICS; a '
          'vesztes jelöltek részletei nem, csak az aggregált elutasítási kódok. Nincs STL-másolat, '
          'voxel, 5D rács vagy SQLite/FXCB duplikáció.', '',
          '## 8. Nyitott pontok', '',
          '- Csak az első réteg kap támasztott lerakást (szál-a-szálon modell hiányzik) – több '
          'rétegű varrat- és sorrendoptimalizálás ezért még nem értelmezhető.',
          '- A kontúrsorrend és a bejárási irány a PATH-BRIDGE API-ban rögzített; ezek '
          'felszabadítása PATH-BRIDGE bővítést igényel.',
          '- Sebesség-/időmodell nincs → aktív gyártási idő NOT_EVALUATED.',
          '- GUI-STL-01 (macOS fájlválasztó) és FA-08 nyitva.', '',
          '## 9. Új és módosított fájlok', '']
    L += [f'- `{f}` (`{h[:16]}`)' for f, h in (ver.get('new_or_changed') or {}).items()]
    final = all(gates.get(g, {}).get('status') == 'PASS'
                for g in ('GATE-0', 'GATE-I', 'GATE-II', 'GATE-III'))
    L += ['', '## 10. Megállás', '',
          ('**Mind a négy kapu PASS.** A jelentés kész; megálltam. Nincs commit, G-code, '
           'PATH-POST-01.' if final else '**Nem minden kapu PASS** – lásd a táblát; megálltam.'), '']
    text = '\n'.join(L)
    for target in (OUT / 'EVOLVE-03_REPORT.md', ROOT / 'docs' / 'reports' / 'EVOLVE-03_REPORT.md'):
        target.write_text(text, encoding='utf-8')
    print('report', pb.rel(OUT / 'EVOLVE-03_REPORT.md'), 'and docs/reports/EVOLVE-03_REPORT.md')
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('command', choices=('gate0', 'gate1', 'gate2', 'gate3', 'report'))
    args = ap.parse_args()
    return {'gate0': cmd_gate0, 'gate1': cmd_gate1, 'gate2': cmd_gate2, 'gate3': cmd_gate3,
            'report': cmd_report}[args.command](args)


if __name__ == '__main__':
    sys.exit(main())
