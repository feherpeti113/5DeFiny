#!/usr/bin/env python3
"""TASK-02.7.6B.0 – baseline and machine profile lock (read-only checks).

Commands
  params     §2: the mandatory unchanged parameters of config-v1.2, checked in
             three places – the raw JSON, the loaded machine model (the values the
             simulator and the collision registry really use) and the GEOM_BOUND_V2
             checker built on it. Writes PROFILE_VERIFICATION.json.
  reference  §3: source tree digest with the original 02.7.6A.1 audit function
             (scripts/task_02_07_06a_1_export.py: source_tree_digest), a
             difference report against the recorded 7028d1d4… / 111 files, the
             profile selection and its Git state. Writes SOURCE_HASHES.json and
             adds the §3 part to PROFILE_VERIFICATION.json. Restores nothing.
  results    §4: reference result counts, the 331 requalified edges, GEOM_BOUND_V2
             hashes, the absence of 1.05, and the integrity of every earlier artefact
             (hashed before and after). Writes RESULTS_VERIFICATION.json.
  depmap     §5: AST-based dependency map of the 8 modules; every finding is a
             (file, symbol, anchor) resolved to a line. Writes DEPENDENCY_MAP.json.
  issues     §6: open mathematical / physical conditions. Writes OPEN_ISSUES.json.
  tests      §7: the five suites (scripts/run_tests.py), source tree before/after.
             Writes TEST_RESULTS.json.
  finalize   BASELINE_LOCK.json (live re-check), TASK-02_07_06B_0_REPORT.md and the
             verified ZIP export (no databases).

Nothing here changes a source file, the profile or an earlier result.
"""
import argparse
import hashlib
import importlib.util
import json
import math
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
PROFILE_JSON = ROOT / 'versions' / 'v2.0.11' / 'config' / 'fiveaxis_machine_geometry_v1_2.json'
OUT = ROOT / 'headless_results' / 'task_02_07_06b_0'

EXPECTED = {
    'profile_sha256': '2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668',
    'machine_fingerprint': 'c69fab729cff2435e904',
    'source_tree_digest': '7028d1d4f70a302614c0e9f7662da42b5b92777d4c21e9e2e5bda57d6747b65f',
    'source_tree_files': 111,
}
REFERENCE_RECORD = ('headless_results/task_02_07_06a_1/closing_audit/tests_20261125T093415Z/'
                    'test_exit_codes.json')
AUDIT_SCRIPT = ROOT / 'scripts' / 'task_02_07_06a_1_export.py'
# Files this task (B.0) creates inside the digested tree; the reference is
# reconstructed without exactly these (an explicit list, not a time filter).
B0_FILES = ('scripts/task_02_07_06b_0_baseline.py', 'tests/test_task_02_07_06b_0.py')
# The z range and head positions of the 02.7.6A / 6A.1 runs.
Z_RANGE = (-22.999999999999996, 137.0)
HEAD_POSITIONS = {'C': (210.0, 210.0), 'SW': (30.0, 30.0), 'SE': (390.0, 30.0),
                  'NW': (30.0, 390.0), 'NE': (390.0, 390.0), 'N': (210.0, 390.0)}
EPS = 1e-9


def utc():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def close(a, b, eps=EPS):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    return a.shape == b.shape and bool(np.all(np.abs(a - b) <= eps))


def jsonable(v):
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, (np.floating, np.integer)):
        return v.item()
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    if isinstance(v, dict):
        return {k: jsonable(x) for k, x in v.items()}
    return v


def _modules():
    sys.path.insert(0, str(SOURCE))
    from core.machine import boundary_search as bs
    from core.machine import head_position_search as hp
    from core.machine import machine_profiles as mp
    from core.machine import motion_bound as mb
    from core.machine import motion_transition as mt
    return bs, hp, mp, mb, mt


def _box_dims(lo, hi):
    return (np.asarray(hi, dtype=float) - np.asarray(lo, dtype=float)).tolist()


def check_parameters():
    """§2 table → list of checks; every value from the file AND the loaded model."""
    bs, hp, mp, mb, mt = _modules()
    raw = json.loads(PROFILE_JSON.read_text())
    prof = bs._load_profile(mp.CONFIG_V1_2)
    machine, bed, reg = prof.machine, prof.machine.bed, prof.registry
    settings = bs.SearchSettings(z_range=Z_RANGE)
    evs = {k: hp.HeadPositionEvaluator(prof, settings, xy) for k, xy in HEAD_POSITIONS.items()}
    cks = {k: mb.CertifiedMotionChecker(ev) for k, ev in evs.items()}
    ck = cks['C']
    spec = {s.component_id: s for s in reg}
    checks = []

    def add(pid, name, required, json_value, effective, ok, where, note=''):
        checks.append({'id': pid, 'parameter': name, 'required': required,
                       'json_value': jsonable(json_value), 'effective_value': jsonable(effective),
                       'effective_source': where, 'pass': bool(ok), 'note': note})

    # P01 plate 400 × 400 × 5
    size = raw['bed']['size_mm']
    pl = ck.plate_local
    plate_dims = sorted((2.0 * pl.half).tolist())
    bp = spec['build_plate'].geometry
    add('P01', 'Asztal mérete', '400 × 400 × 5 mm',
        [size['x'], size['y'], size['thickness']],
        {'TriPointBed.platform': [bed.platform_width, bed.platform_depth],
         'registry.build_plate.box': _box_dims(bp.local_min, bp.local_max),
         'MotionChecker.plate_local (rendezett élek)': plate_dims},
        close([size['x'], size['y'], size['thickness']], [400, 400, 5])
        and close([bed.platform_width, bed.platform_depth], [400, 400])
        and close(_box_dims(bp.local_min, bp.local_max), [400, 400, 5])
        and close(plate_dims, [5, 400, 400]),
        'machine_profiles.build_machine; machine_config (build_plate); motion_transition.MotionChecker')

    # P02 plate centre X210 Y210
    c = raw['bed']['center_world_mm']
    add('P02', 'Asztalközép', 'X210, Y210', [c['x'], c['y']],
        {'TriPointBed.level_plate_center_xy': list(bed.level_plate_center_xy)},
        close([c['x'], c['y']], [210, 210]) and close(bed.level_plate_center_xy, [210, 210]),
        'machine_profiles.build_machine')

    # P03 CoreXY workspace
    cx = raw['corexy']
    add('P03', 'CoreXY munkatér', 'X0–420, Y0–420 mm',
        [cx['x_limits_mm'], cx['y_limits_mm']],
        [list(machine.workspace_x), list(machine.workspace_y)],
        close([cx['x_limits_mm'], cx['y_limits_mm']], [[0, 420], [0, 420]])
        and close([machine.workspace_x, machine.workspace_y], [[0, 420], [0, 420]]),
        'MachineSimulator.workspace_x/y')

    # P04–P06 Z1, Z2, Z3
    pts = raw['z_actuators']['positions_xy_mm']
    model_pts = np.asarray(ck.model.points)
    for i, (name, want) in enumerate((('Z1', (0, 0)), ('Z2', (400, 0)), ('Z3', (200, 360)))):
        add(f'P0{4 + i}', name, f'({want[0]}, {want[1]})', pts[i],
            {'TriPointBed.points': np.asarray(bed.points)[i], 'GEOM_BOUND_V2 BedModel.points':
             model_pts[i]},
            close(pts[i], want) and close(np.asarray(bed.points)[i], want)
            and close(model_pts[i], want),
            'TriPointBed.points; motion_bound.BedModel')

    # P07 actuator range 7–300
    lim = raw['z_actuators']['limits_mm']
    add('P07', 'Aktuátortartomány', '7–300 mm', [lim['min'], lim['max']],
        {'TriPointBed.actuator_min/max': [bed.actuator_min, bed.actuator_max],
         'TriPointBed.actuator_limits (effektív)': list(bed.actuator_limits),
         'MotionChecker.lower/upper': [ck.lower, ck.upper]},
        close([lim['min'], lim['max']], [7, 300])
        and close([bed.actuator_min, bed.actuator_max], [7, 300])
        and close(bed.actuator_limits, [7, 300]) and close([ck.lower, ck.upper], [7, 300]),
        'TriPointBed.actuator_limits; MotionChecker',
        'Az effektív határ = metszet a szimulátor beépített [−50, 300] tartományával; '
        'a profil-ellenőrzés tiltja a csendes szűkítést.')

    # P08 joint centre – plate top, along the plate normal: 20 mm (FK, level and tilted)
    ck_pose = mt.MotionChecker(evs['C'])
    # Plate heights where every pose is reachable within 7–300 mm (z world, +Z down).
    poses = [(0.0, 0.0, 60.0), (0.0, 30.0, 130.0), (135.0, 30.0, 180.0), (250.0, 17.5, 100.0)]
    dists = []
    for pose in poses:
        motors, err = ck_pose.pose_motors(*pose)
        if motors is None:
            dists.append({'pose_az_tilt_z': pose, 'error': err})
            continue
        st = bed.forward_kinematics(np.array(motors))
        r, t = np.asarray(st.basis), np.asarray(st.reference_point_world)
        top = r @ np.zeros(3) + t                    # plate-local top face: z = 0
        n = r[:, 2]
        joints = bed.carriage_joints(motors)
        d = [(top - j) @ n for j in joints]
        dists.append({'pose_az_tilt_z': pose, 'tilt_from_normal_deg':
                      math.degrees(math.acos(min(1.0, abs(float(n[2]))))),
                      'normal_distance_mm': d})
    ok_d = all('normal_distance_mm' in x and close(x['normal_distance_mm'], [20] * 3, 1e-9)
               for x in dists)
    add('P08', 'Gömbcsukló – asztalfelszín normális távolság', '20 mm',
        raw['bed']['plate_top_above_ball_joint_center_mm'],
        {'TriPointBed.plate_top_above_joints_mm': bed.plate_top_above_joints_mm,
         'FK mérés (lemez-normális mentén, 3 csukló)': dists},
        close(raw['bed']['plate_top_above_ball_joint_center_mm'], 20)
        and close(bed.plate_top_above_joints_mm, 20) and ok_d,
        'kinematics.TriPointBed._plate_pose / forward_kinematics')

    # P09 world +Z down
    add('P09', 'Világkoordináta', 'pozitív Z lefelé',
        raw['coordinate_convention']['z_axis_positive_direction'],
        {'MachineConfig.z_down': bool(prof.config.z_down),
         'model_to_world(0,0,10) z': float(prof.model_to_world(np.array([[0, 0, 10.0]]))[0, 2])},
        raw['coordinate_convention']['z_axis_positive_direction'] == 'down'
        and prof.config.z_down
        and close(prof.model_to_world(np.array([[0, 0, 10.0]]))[0, 2], -10.0),
        'machine_config.MachineConfig.z_down; MachineProfile.model_to_world',
        'A belső kinematikai modell +Z felfelé, a fúvókacsúcs síkja Z = 0; '
        'világ Z = −belső Z.')

    # P10 max tilt 30°, enforced
    probe = {}
    for tilt in (30.0, 30.5):
        motors, err = ck_pose.pose_motors(0.0, tilt, 130.0)
        probe[f'{tilt:g}°'] = 'ELFOGADVA' if motors is not None else f'ELUTASÍTVA: {err}'
    add('P10', 'Maximális dőlés', '30°', None,
        {'TriPointBed.max_tilt': bed.max_tilt, 'enforce_max_tilt': bed.enforce_max_tilt,
         'próba (0°, t, z130)': probe},
        close(bed.max_tilt, 30) and bed.enforce_max_tilt
        and probe['30°'] == 'ELFOGADVA' and probe['30.5°'].startswith('ELUTASÍTVA'),
        'machine_profiles.build_machine (max_tilt=30.0, enforce_max_tilt=True)',
        'A JSON nem tartalmaz dőléshatárt; a 30° a profilbetöltő kódjában rögzített érték.')

    # P11–P13 gantry beam
    g = raw['gantry']
    beam_spec = spec['corexy_beam'].geometry
    beam_dims = _box_dims(beam_spec.local_min, beam_spec.local_max)
    beam_boxes = {k: [(b.min(0).tolist(), b.max(0).tolist()) for b, _ in
                      c_.groups['BEAM_TO_BED']['boxes']] for k, c_ in cks.items()}
    add('P11', 'Híd: hossz, átívelés, mozgás', '420 mm, X irányban átível, Y irányban mozog',
        {'span_length_mm': g['span_length_mm'], 'spans_axis': g['spans_axis'],
         'travel_axis': g['travel_axis']},
        {'GantryBeam': {'length_mm': machine.beam.length_mm, 'axis': machine.beam.axis,
                        'travel_axis': machine.beam.travel_axis,
                        'center_mm': machine.beam.center_mm},
         'registry.corexy_beam X': [float(beam_spec.local_min[0]), float(beam_spec.local_max[0])]},
        close(g['span_length_mm'], 420) and g['spans_axis'] == 'x' and g['travel_axis'] == 'y'
        and close(machine.beam.length_mm, 420) and machine.beam.axis == 'x'
        and machine.beam.travel_axis == 'y'
        and close([beam_spec.local_min[0], beam_spec.local_max[0]], [0, 420]),
        'kinematics.GantryBeam; machine_config._place_gantry')
    add('P12', 'Híd keresztmetszete', '20 × 20 mm',
        [g['bounding_box_mm']['y'], g['bounding_box_mm']['z']],
        {'registry.corexy_beam box (x, y, z)': beam_dims},
        close([g['bounding_box_mm']['y'], g['bounding_box_mm']['z']], [20, 20])
        and close(beam_dims, [420, 20, 20]), 'machine_config._place_gantry')
    bottom_world = {k: -max(lo[2] for lo, _ in v) for k, v in beam_boxes.items()}
    add('P13', 'Híd alsó síkja', 'világ Z = −50 mm', g['bottom_world_z_mm'],
        {'belső z (registry)': [float(beam_spec.local_min[2]), float(beam_spec.local_max[2])],
         'alsó sík világ Z a 6 fejpozíción (CertifiedMotionChecker partner)': bottom_world},
        close(g['bottom_world_z_mm'], -50) and close(beam_spec.local_min[2], 50)
        and all(close(v, -50) for v in bottom_world.values()),
        'machine_config._place_gantry; head_position_search partner boxes',
        'Alsó sík = a lemez felőli lap (belső z = 50, világ Z = −50; a felső lap világ −70).')

    # P14 head_y = beam_y − 10
    by = {k: {'head_xy': list(HEAD_POSITIONS[k]), 'beam_y': ev.beam_y(),
              'beam_box_y': [beam_boxes[k][0][0][1], beam_boxes[k][0][1][1]]}
          for k, ev in evs.items()}
    add('P14', 'Fej eltolása', 'head_y = beam_y − 10 mm', g['head_offset_from_beam_mm'],
        {'GantryBeam.head_offset_mm': machine.beam.head_offset_mm, 'pozíciók': by},
        close(g['head_offset_from_beam_mm'], -10) and close(machine.beam.head_offset_mm, -10)
        and all(close(v['head_xy'][1], v['beam_y'] - 10)
                and close(v['beam_box_y'], [v['beam_y'] - 10, v['beam_y'] + 10])
                for v in by.values()),
        'kinematics.GantryBeam.position; HeadPositionEvaluator.beam_y')

    # P15 head box 30 × 50 × 70
    hb = raw['head']['bounding_box_mm']
    head_dims = {p: _box_dims(spec[p].geometry.local_min, spec[p].geometry.local_max)
                 for p in ('head_cover', 'heater_block')}
    add('P15', 'Fej befoglaló mérete', '30 × 50 × 70 mm', [hb['x'], hb['y'], hb['z']],
        head_dims,
        close([hb['x'], hb['y'], hb['z']], [30, 50, 70])
        and all(close(v, [30, 50, 70]) for v in head_dims.values()),
        'machine_config.apply_machine_config (head_cover, heater_block)',
        'A fűtőblokk névlegesen a fejdobozzal azonos (megerősítésre vár).')

    # P16 structural clearance 5 mm
    cc = raw['collision_clearance']
    clear = {s.component_id: s.clearance_mm for s in reg}
    groups = {k: {gname: v['required'] for gname, v in c_.groups.items()} for k, c_ in cks.items()}
    add('P16', 'Strukturális biztonsági hézag', '5 mm',
        {'structural_clearance_mm': cc['structural_clearance_mm'], 'pair_rule': cc['pair_rule']},
        {'registry clearance_mm': clear, 'CertifiedMotionChecker required_mm': groups},
        close(cc['structural_clearance_mm'], 5) and cc['pair_rule'] == 'max'
        and all(close(v, 5) for v in clear.values())
        and all(close(v, 5) for gg in groups.values() for v in gg.values()),
        'machine_config (collision_clearance); MotionChecker groups')

    # P17 numeric tolerance 1e-6
    add('P17', 'Numerikus tűrés', '10⁻⁶ mm', cc['numeric_tolerance_mm'],
        {'registry.clearance_tolerance_mm': reg.clearance_tolerance_mm,
         'MotionChecker.tol': ck.tol},
        close(cc['numeric_tolerance_mm'], 1e-6, 0) and close(reg.clearance_tolerance_mm, 1e-6, 0)
        and close(ck.tol, 1e-6, 0), 'machine_config; HeadPositionEvaluator.tolerance',
        'Sértés csak, ha távolság < 5 − 10⁻⁶ mm.')

    # Forbidden theoretical values (240 mm plate, 400 mm stroke, 50° tilt)
    stroke = float(bed.actuator_limits[1] - bed.actuator_limits[0])
    forbidden = {
        'asztal 240 × 240 mm': not (close(bed.platform_width, 240) or close(bed.platform_depth, 240)
                                    or 240.0 in plate_dims),
        'aktuátorlöket 400 mm': not (close(stroke, 400) or close(bed.actuator_max, 400)),
        'dőléstartomány 50°': not close(bed.max_tilt, 50),
    }
    add('P18', 'Elméleti összehasonlító értékek kizárása',
        '240 × 240 mm asztal, 400 mm löket, 50° nincs beépítve', None,
        {'löket (effektív)': stroke, 'asztal': [bed.platform_width, bed.platform_depth],
         'max_tilt': bed.max_tilt, 'kizárás teljesül': forbidden},
        all(forbidden.values()), 'betöltött modell')

    identity = bs.identity(prof)
    return checks, identity, raw


def scan_forbidden_literals():
    """Look for the theoretical values as literals in the proof path (informative)."""
    import re
    files = ['core/machine/' + f for f in (
        'motion_bound.py', 'motion_transition.py', 'head_position_search.py',
        'boundary_search.py', 'kinematics.py', 'radial_geometry.py', 'machine_config.py',
        'machine_profiles.py')]
    pat = re.compile(r'(?<![\w.])(240(\.0)?|400(\.0)?|50(\.0)?)(?![\w.])')
    hits = []
    for rel in files:
        for no, line in enumerate((SOURCE / rel).read_text().splitlines(), 1):
            code = line.split('#', 1)[0]
            if pat.search(code):
                hits.append({'file': rel, 'line': no, 'text': line.strip()[:160]})
    return hits


# Reviewed literal hits: (file, text fragment) → assessment. An unreviewed hit
# makes the scan "needs review" (it does not by itself fail §2).
LITERAL_REVIEW = {
    ('motion_transition.py', 'max_samples: int = 400'): 'mintaszám-korlát, nem gépparaméter',
    ('boundary_search.py', 'batch_size: int = 400'): 'kötegméret, nem gépparaméter',
    ('boundary_search.py', 'iters=50'): 'ternáris keresés iterációszáma, nem gépparaméter',
    ('kinematics.py', '_Z_MIN_MM = -50.0'): (
        'a szimulátor beépített aktuátor-alsóhatára; a config-v1.2 effektív határa 7 mm (P07), '
        'a profil-ellenőrzés tiltja a csendes szűkítést'),
    ('kinematics.py', '_WORKSPACE_SIZE_MM = 400.0'): (
        'a legacy MachineSimulator() alapértéke (asztal 400, munkatér 0–400); a config-v1.2 '
        'felülírja (munkatér 0–420, P03); nem a 400 mm-es elméleti löket'),
    ('machine_config.py', 'z = −50'): 'hibaüzenet szövege (híd alsó sík −50), nem érték',
    ('machine_profiles.py', '(400,0), (200,360)'): 'docstring, egyezik a profillal',
    ('machine_profiles.py', '400×400×5 mm plate'): 'docstring, egyezik a profillal',
    ('machine_profiles.py', 'spanning Y and moving in X'): (
        'DOKUMENTÁCIÓS ELTÉRÉS: a docstring a 2026-11-24 előtti, hibás hídirányt írja; '
        'a betöltött modell helyes (X-ben átível, Y-ban mozog, P11). Nem javítva (B.0: csak '
        'azonosítás).'),
}


def review_literals(hits):
    for h in hits:
        name = h['file'].rsplit('/', 1)[-1]
        h['assessment'] = next((v for (f, frag), v in LITERAL_REVIEW.items()
                                if f == name and frag in h['text']), 'NINCS ÉRTÉKELVE')
    return hits


def cmd_params(_args):
    OUT.mkdir(parents=True, exist_ok=True)
    profile_sha = sha256(PROFILE_JSON)
    checks, identity, raw = check_parameters()
    literals = review_literals(scan_forbidden_literals())
    id_checks = {
        'profile_sha256': {'expected': EXPECTED['profile_sha256'], 'actual': profile_sha,
                           'pass': profile_sha == EXPECTED['profile_sha256']},
        'loaded_config_sha256': {'expected': EXPECTED['profile_sha256'],
                                 'actual': identity['config_sha256'],
                                 'pass': identity['config_sha256'] == EXPECTED['profile_sha256']},
        'machine_fingerprint': {'expected': EXPECTED['machine_fingerprint'],
                                'actual': identity['machine_fingerprint'],
                                'pass': identity['machine_fingerprint'] ==
                                EXPECTED['machine_fingerprint']},
    }
    passed = all(c['pass'] for c in checks) and all(v['pass'] for v in id_checks.values())
    out = {
        'task': 'TASK-02.7.6B.0', 'section': '2 – kötelezően változatlan paraméterek',
        'created_utc': utc(), 'python': platform.python_version(),
        'profile_file': str(PROFILE_JSON.relative_to(ROOT)),
        'profile_file_bytes': PROFILE_JSON.stat().st_size,
        'identity': identity, 'identity_checks': id_checks,
        'parameters': checks,
        'forbidden_literal_scan': {
            'note': ('Tájékoztató: 240/400/50 literálok a feltérképezendő 8 modulban '
                     '(megjegyzések nélkül). A döntő ellenőrzés a betöltött modell (P18); '
                     'minden találat egyenként értékelve.'),
            'all_reviewed': all(h['assessment'] != 'NINCS ÉRTÉKELVE' for h in literals),
            'hits': literals},
        'result': 'PASS' if passed else 'FAIL',
        'modified_files': [],
    }
    path = OUT / 'PROFILE_VERIFICATION.json'
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    for c in checks:
        print(f"{c['id']} {'OK ' if c['pass'] else 'BAD'} {c['parameter']}: {c['required']}")
    for k, v in id_checks.items():
        print(f"ID  {'OK ' if v['pass'] else 'BAD'} {k}: {v['actual']}")
    print(f'literal hits: {len(literals)}, unreviewed: '
          f"{sum(h['assessment'] == 'NINCS ÉRTÉKELVE' for h in literals)}")
    print(out['result'], path)
    return 0 if passed else 1


def _audit_module():
    spec = importlib.util.spec_from_file_location('task_02_07_06a_1_export', AUDIT_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tree_files(ex):
    """The exact file set of the original source_tree_digest (same globs)."""
    return sorted([*ex.SOURCE.joinpath('core').rglob('*.py'),
                   *ex.ROOT.joinpath('scripts').glob('*.py'),
                   *ex.ROOT.joinpath('tests').glob('*.py')])


def digest_of(ex, files):
    """The original formula over a given file list (for the reconstruction)."""
    h = hashlib.sha256()
    for p in files:
        h.update(f'{p.relative_to(ex.ROOT)}\0{ex.sha256(p)}\n'.encode())
    return h.hexdigest(), len(files)


def _git(*args):
    try:
        return subprocess.run(['git', *args], cwd=ROOT, capture_output=True,
                              check=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        return f'ERROR: {exc}'.encode()


def source_reference(ex=None):
    ex = ex or _audit_module()
    current = ex.source_tree_digest()                 # the original function, unchanged
    files = tree_files(ex)
    if digest_of(ex, files) != tuple(current):
        raise RuntimeError('a fájlkészlet nem egyezik az eredeti függvényével')
    rel = [str(p.relative_to(ROOT)) for p in files]
    added = [r for r in rel if r in B0_FILES]
    recon = digest_of(ex, [p for p, r in zip(files, rel) if r not in B0_FILES])
    ref_record = json.loads((ROOT / REFERENCE_RECORD).read_text())
    ref = (EXPECTED['source_tree_digest'], EXPECTED['source_tree_files'])
    recorded_ok = (tuple(ref_record['source_tree_before']) == ref
                   and tuple(ref_record['source_tree_after']) == ref)
    equal_now = tuple(current) == ref
    reconstructed = tuple(recon) == ref
    per_file = []
    for p, r in zip(files, rel):
        st = p.stat()
        per_file.append({'path': r, 'sha256': ex.sha256(p), 'bytes': st.st_size,
                         'mtime_utc': datetime.fromtimestamp(st.st_mtime, timezone.utc)
                         .isoformat(timespec='seconds'),
                         'in_reference': r not in B0_FILES})
    if equal_now:
        verdict = 'IDENTICAL'
    elif reconstructed:
        verdict = 'ONLY_B0_FILES_ADDED'
    else:
        verdict = 'DIFFERENT'
    return {
        'algorithm': {
            'function': 'scripts/task_02_07_06a_1_export.py: source_tree_digest',
            'function_file_sha256': ex.sha256(AUDIT_SCRIPT),
            'definition': ('SHA-256 over "<relative path>\\0<file sha256>\\n" of the sorted '
                           'files core/**/*.py (versions/v2.0.11/source), scripts/*.py, '
                           'tests/*.py'),
            'called_unchanged': True},
        'reference': {'digest': ref[0], 'files': ref[1], 'record': REFERENCE_RECORD,
                      'record_before_after_match': recorded_ok,
                      'record_started_utc': ref_record.get('started_utc')},
        'current': {'digest': current[0], 'files': current[1], 'equal_to_reference': equal_now},
        'difference_report': {
            'verdict': verdict,
            'b0_files_in_tree': added,
            'reconstruction_without_b0_files': {'digest': recon[0], 'files': recon[1],
                                                'equal_to_reference': reconstructed},
            'meaning': ('A referencia bitre visszaáll a B.0 által létrehozott fájlok '
                        'elhagyásával: a 111 auditált fájl tartalma és útvonala változatlan, '
                        'fájl nem tűnt el és nem módosult.' if reconstructed and not equal_now
                        else ('Nincs eltérés.' if equal_now else
                              'ELTÉRÉS: a referencia nem rekonstruálható; fájlonkénti '
                              'összevetés szükséges. Visszaállítás nem történt.'))},
        'files': per_file,
        'restored_files': [],
    }


def profile_selection():
    sys.path.insert(0, str(SOURCE))
    from core.machine import machine_profiles as mp
    rel = str(PROFILE_JSON.relative_to(ROOT))
    head = _git('show', f'HEAD:{rel}')
    index = _git('show', f':{rel}')
    sha = lambda b: hashlib.sha256(b).hexdigest() if not b.startswith(b'ERROR') else b.decode()
    return {
        'profiles': list(mp.PROFILES), 'config_path': str(mp.mc.CONFIG_V1_2_PATH),
        'config_path_is_checked_file': Path(mp.mc.CONFIG_V1_2_PATH).resolve() ==
        PROFILE_JSON.resolve(),
        'default_selection': {
            'rule': 'explicit argument → $FIVEAXIS_MACHINE_PROFILE → legacy',
            'env_value': os.environ.get(mp.PROFILE_ENV),
            'resolved_without_argument': mp.resolve_profile_name(),
            'note': ('A program alapértelmezése a legacy profil; a 02.7.6A/A.1 és a B.0 '
                     'scriptek a config-v1.2-t kifejezetten adják meg '
                     '(boundary_search._load_profile(CONFIG_V1_2)). A B.1-nek is így kell.')},
        'git': {'head_commit': _git('rev-parse', 'HEAD').decode().strip(),
                'head_sha256': sha(head), 'index_sha256': sha(index),
                'working_sha256': sha256(PROFILE_JSON),
                'index_equals_working': sha(index) == sha256(PROFILE_JSON),
                'note': ('A HEAD-commit régebbi profilváltozatot tartalmaz; a jóváhagyott '
                         'referencia az audit SHA-ja (= munkapéldány = index).')},
    }


def cmd_reference(_args):
    OUT.mkdir(parents=True, exist_ok=True)
    src = source_reference()
    src.update({'task': 'TASK-02.7.6B.0', 'section': '3 – forrásfa-kivonat',
                'created_utc': utc()})
    (OUT / 'SOURCE_HASHES.json').write_text(json.dumps(src, indent=1, ensure_ascii=False))
    sel = profile_selection()
    pv_path = OUT / 'PROFILE_VERIFICATION.json'
    pv = json.loads(pv_path.read_text()) if pv_path.exists() else {}
    profile_sha = sha256(PROFILE_JSON)
    ok3 = (profile_sha == EXPECTED['profile_sha256'] and sel['config_path_is_checked_file']
           and src['difference_report']['verdict'] in ('IDENTICAL', 'ONLY_B0_FILES_ADDED')
           and src['reference']['record_before_after_match'])
    pv['section_3'] = {
        'created_utc': utc(), 'profile_sha256': profile_sha,
        'profile_sha256_expected': EXPECTED['profile_sha256'],
        'machine_fingerprint_checked_in_section_2': pv.get('identity_checks', {})
        .get('machine_fingerprint'),
        'profile_selection': sel,
        'source_tree': {k: src[k] for k in ('reference', 'current')}
        | {'verdict': src['difference_report']['verdict']},
        'result': 'PASS' if ok3 else 'FAIL'}
    pv_path.write_text(json.dumps(pv, indent=1, ensure_ascii=False))
    print('profile sha', profile_sha, profile_sha == EXPECTED['profile_sha256'])
    print('default profile without argument:', sel['default_selection']['resolved_without_argument'])
    print('git index == working:', sel['git']['index_equals_working'])
    print('current', src['current']['digest'], src['current']['files'])
    r = src['difference_report']
    print('reconstruction', r['reconstruction_without_b0_files'], r['b0_files_in_tree'])
    print('verdict', r['verdict'], '→', pv['section_3']['result'])
    return 0 if ok3 else 1


# ===========================================================================
# §4 – earlier results and evidence
# ===========================================================================

A1 = ROOT / 'headless_results' / 'task_02_07_06a_1'
RUN_DIR = A1 / 'c69fab729cff2435e904' / 'mtq-955a72e14e1052aa4f2c'
EXPORT_DIR = A1 / 'final_export' / 'mtq-955a72e14e1052aa4f2c_20261125T091246Z'
BUNDLE = EXPORT_DIR / 'bundle'
CLOSING_DIR = A1 / 'closing_audit' / '20261125T094557Z'
CLOSING_ZIP = CLOSING_DIR / 'TASK-02_07_06A_1_closing_audit.zip'
EXPECTED_RESULTS = {
    'JOINT_LINEAR': {'NO_DETECTED_VIOLATION': 3510920, 'CLEARANCE_VIOLATION': 10,
                     'ACTUATOR_LIMIT': 0, 'UNRESOLVED': 0},
    'POSE_LINEAR': {'NO_DETECTED_VIOLATION': 3510904, 'CLEARANCE_VIOLATION': 13,
                    'ACTUATOR_LIMIT': 13, 'UNRESOLVED': 0},
}
# Recorded in 02.7.6A.1 (audit.json, sidecars, constants/bed_model.json, closing manifest).
RECORDED = {
    'run/requalification.sqlite': 'fdaa70484e6bdf1dac3cf1dc1b9a790140dd58688c40d1a8c3bc7c400e08fad4',
    'run/transitions_v2.fxcb': '56290c123b3d926fce598a8c807a6954a1ce4b3fd9636ff91419ac3f20b207fb',
    'bundle/data/requalification.sqlite (snapshot)':
        'aa61010590a361948528efe72b3475263467c5603b5219db481f8b542069b3cf',
    'export tar.gz': 'bf325b885174a9c094e8f1f5aba5f166f8690f79138de098703673a37308b3b2',
    'chatgpt zip': '5dc77874ef6b0f65ddf96b63e6efa28114db2779ec6678205fad45343eec2f34',
    'closing audit zip': 'f36f4eeb638451d448832133d39fae6890977b077be743256e3aac2f02f40847',
}
GEOM_V2 = {
    'motion_bound.py file sha256':
        'a786321d551154dd24f707b1d0254265ca858ddb37b937e460b8daff94518d39',
    'motion_bound.module_sha256': '4775ab4b1b33a0d3d5d4507092e8e45ac074efea96e7c9d20210c443ae60c23c',
    'motion_transition.module_sha256':
        '98783636ea707ca77de03807f6c23f2033482388b4abce7a5dad661b570707a7',
    'boundary_search.engine_sha256': 'e9fa97af3b152e9a2e5ff0968ecf0c46e50d9085205de20c09ca9b454150433b',
    'head_position_search.module_sha256':
        '352813b72dbaf22740a146d073b2df46554dff2d1556b04446ca2df58ea4f0f2',
    'settings': {'BOUND_VERSION': 'GEOM_BOUND_V2', 'EVAL_MARGIN_MM': 1e-09,
                 'MOTOR_DELTA_MM': 1e-09, 'TRIG_WIDEN': 1e-15, 'PIECES': 256, 'SEP_PIECES': 8,
                 'SEP_TRIGGER': 0.0625},
}
# 02.7.6A pre-study baseline (baseline_sha256.txt): files 6A.1 promised to keep.
KEEP_FROM_6A = ('motion_transition.py', 'task_02_07_06a_transitions.py',
                'head_position_search.py', 'boundary_search.py', 'kinematics.py',
                'radial_geometry.py', 'blockstore.py', 'transitions.sqlite', 'transitions.fxcb')
INTENDED_6A1_CHANGE = {'versions/v2.0.11/source/core/logcode/codebook.py': (
    '678e202c58b405bd3986e809b5ce5349c3332e53ec6bdd1d9bb2458de7431c03',
    'LOG-CODE-01 codebook v2 (append-only bővítés, 02.7.6A.1)')}


def evidence_files():
    """Every earlier artefact §4 must leave untouched: label → path."""
    files = {
        'run/requalification.sqlite': RUN_DIR / 'requalification.sqlite',
        'run/transitions_v2.fxcb': RUN_DIR / 'transitions_v2.fxcb',
        'run/requalification_summary.json': RUN_DIR / 'requalification_summary.json',
        'export tar.gz': EXPORT_DIR / 'TASK-02_07_06A_1_export_mtq-955a72e14e1052aa4f2c.tar.gz',
        'chatgpt zip': EXPORT_DIR / 'TASK-02_07_06A_1_chatgpt.zip',
        'closing audit zip': CLOSING_ZIP,
        'bundle/data/requalification.sqlite (snapshot)': BUNDLE / 'data' / 'requalification.sqlite',
        'bundle/data/transitions_v2.fxcb': BUNDLE / 'data' / 'transitions_v2.fxcb',
    }
    for line in (A1 / 'baseline_sha256.txt').read_text().splitlines():
        digest, rel = line.split(None, 1)
        files[f'6A baseline: {rel}'] = ROOT / rel
    return files


def hash_all(files):
    return {k: (sha256(p) if p.is_file() else None) for k, p in files.items()}


def zip_against_manifest(zpath, prefix, manifest):
    """Hash every zip member in memory and compare with the extracted manifest."""
    import zipfile
    problems, seen = [], set()
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            rel = info.filename[len(prefix):] if info.filename.startswith(prefix) else None
            if rel is None:
                problems.append(f'idegen tag: {info.filename}')
                continue
            if rel == 'manifest.json':
                continue
            seen.add(rel)
            want = manifest['files'].get(rel)
            got = hashlib.sha256(z.read(info)).hexdigest()
            if want is None:
                problems.append(f'nem listázott: {rel}')
            elif want['sha256'] != got:
                problems.append(f'eltér: {rel}')
    problems += [f'hiányzik a zipből: {r}' for r in set(manifest['files']) - seen]
    return problems


def closing_sources_equal_repo():
    """Every source file of the closing audit package against the repository now."""
    man = json.loads((CLOSING_DIR / 'TASK-02_07_06A_1_closing_audit' / 'manifest.json')
                     .read_text())
    out = {}
    for rel, info in man['files'].items():
        if not rel.startswith('source/'):
            continue
        repo = ROOT / rel[len('source/'):]
        out[rel[len('source/'):]] = repo.is_file() and sha256(repo) == info['sha256']
    return out


def literal_105_in_motion_bound():
    """NUMBER tokens equal to 1.05 in motion_bound.py (docstrings/comments are not tokens)."""
    import io
    import tokenize
    text = (SOURCE / 'core' / 'machine' / 'motion_bound.py').read_text()
    hits = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.NUMBER:
            try:
                if float(tok.string) == 1.05:
                    hits.append(tok.start[0])
            except ValueError:
                pass
    return hits


def tie_edges(snapshot):
    import sqlite3
    con = sqlite3.connect(f'file:{snapshot}?mode=ro', uri=True)
    try:
        rows = con.execute('SELECT rule, method, min_slack, proven_lb, numeric_margin '
                           'FROM unresolved_review').fetchall()
    finally:
        con.close()
    tie = [r for r in rows if abs(r[2]) < 1e-9]
    rest = [r for r in rows if abs(r[2]) >= 1e-9]
    return {
        'records': len(rows),
        'start_exactly_at_5mm': len(tie),
        'tie_per_rule': {rl: sum(1 for r in tie if r[0] == rl) for rl in EXPECTED_RESULTS},
        'tie_min_slack_mm': [min(r[2] for r in tie), max(r[2] for r in tie)] if tie else None,
        'tie_proven_lb_mm': [min(r[3] for r in tie), max(r[3] for r in tie)] if tie else None,
        'tolerance_mm': 1e-6,
        'tie_closed_only_by_tolerance': all(-1e-6 <= r[3] < 0 for r in tie),
        'others': [{'rule': r[0], 'method': r[1], 'min_slack_mm': r[2], 'proven_lb_mm': r[3]}
                   for r in rest],
        'methods': sorted({r[1] for r in rows}),
    }


def check_results():
    ex = _audit_module()
    files = evidence_files()
    before = hash_all(files)
    out = {'task': 'TASK-02.7.6B.0', 'section': '4 – korábbi eredmények megőrzése',
           'created_utc': utc()}
    # recorded hashes
    rec = {k: {'expected': v, 'actual': before.get(k), 'pass': before.get(k) == v}
           for k, v in RECORDED.items()}
    rec['run/requalification_summary.json = bundle original copy'] = {
        'actual': before['run/requalification_summary.json'],
        'expected': sha256(BUNDLE / 'data' / 'requalification_summary.original.json'),
    }
    r = rec['run/requalification_summary.json = bundle original copy']
    r['pass'] = r['actual'] == r['expected']
    rec['fxcb run = bundle'] = {'pass': before['run/transitions_v2.fxcb'] ==
                                before['bundle/data/transitions_v2.fxcb']}
    for side, key in ((EXPORT_DIR / 'TASK-02_07_06A_1_export_mtq-955a72e14e1052aa4f2c.tar.gz.sha256',
                       'export tar.gz'),
                      (EXPORT_DIR / 'TASK-02_07_06A_1_chatgpt.zip.sha256', 'chatgpt zip'),
                      (CLOSING_DIR / 'TASK-02_07_06A_1_closing_audit.zip.sha256',
                       'closing audit zip')):
        want = side.read_text().split()[0]
        rec[f'{key} = sidecar'] = {'expected': want, 'actual': before[key],
                                   'pass': want == before[key]}
    base = {}
    for line in (A1 / 'baseline_sha256.txt').read_text().splitlines():
        digest, rel = line.split(None, 1)
        now = before[f'6A baseline: {rel}']
        name = rel.rsplit('/', 1)[-1]
        if rel in INTENDED_6A1_CHANGE:
            want, why = INTENDED_6A1_CHANGE[rel]
            base[rel] = {'6A_baseline': digest, 'now': now, 'expected_now': want,
                         'status': 'SZÁNDÉKOS 6A.1-VÁLTOZÁS: ' + why, 'pass': now == want}
        else:
            base[rel] = {'6A_baseline': digest, 'now': now, 'pass': now == digest,
                         'status': 'változatlan' if now == digest else 'ELTÉR',
                         'must_keep': name in KEEP_FROM_6A}
    out['recorded_hashes'] = rec
    out['baseline_6a'] = base
    # manifests
    out['export_bundle_manifest_problems'] = ex.verify_manifest(BUNDLE)
    cman = json.loads((CLOSING_DIR / 'TASK-02_07_06A_1_closing_audit' / 'manifest.json').read_text())
    out['closing_extracted_manifest_problems'] = ex.verify_manifest(
        CLOSING_DIR / 'TASK-02_07_06A_1_closing_audit')
    out['closing_zip_vs_manifest_problems'] = zip_against_manifest(
        CLOSING_ZIP, 'TASK-02_07_06A_1_closing_audit/', cman)
    eq = closing_sources_equal_repo()
    out['closing_package_sources_equal_repository'] = {
        'files': len(eq), 'all_equal': all(eq.values()),
        'different': [k for k, v in eq.items() if not v]}
    # results (read-only: snapshot via mode=ro, FXCB via BlockReader)
    res = ex.result_checks(BUNDLE / 'data' / 'requalification.sqlite',
                           BUNDLE / 'data' / 'transitions_v2.fxcb')
    counts = {rl: {s: res['fxcb_counts'][rl][s] for s in want}
              for rl, want in EXPECTED_RESULTS.items()}
    out['reference_results'] = {
        'expected': EXPECTED_RESULTS, 'actual': counts,
        'edges_per_rule': {rl: res['fxcb_counts'][rl]['edges'] for rl in EXPECTED_RESULTS},
        'pass': counts == EXPECTED_RESULTS}
    out['requalified_331'] = {**res['requalified_331'], 'review': res['unresolved_review'],
                              'same_edges_CLEARANCE_VIOLATION':
                                  res['same_edges_CLEARANCE_VIOLATION'],
                              'same_edges_ACTUATOR_LIMIT': res['same_edges_ACTUATOR_LIMIT'],
                              'fxcb_status': res['fxcb_status'],
                              'original_result_checks_passed': res['passed']}
    out['tie_edges'] = tie_edges(BUNDLE / 'data' / 'requalification.sqlite')
    # GEOM_BOUND_V2 unchanged
    bs, hp, mp, mb, mt = _modules()
    now = {'motion_bound.py file sha256': sha256(SOURCE / 'core' / 'machine' / 'motion_bound.py'),
           'motion_bound.module_sha256': mb.module_sha256(),
           'motion_transition.module_sha256': mt.module_sha256(),
           'boundary_search.engine_sha256': bs.engine_sha256(),
           'head_position_search.module_sha256': hp.module_sha256(),
           'settings': {k: getattr(mb, k) for k in GEOM_V2['settings']}}
    out['geom_bound_v2'] = {'expected': GEOM_V2, 'actual': now,
                            'pass': all(now[k] == v for k, v in GEOM_V2.items())}
    emp = ex.empirical_factor_check()
    lit = literal_105_in_motion_bound()
    out['empirical_factor_1_05'] = {**emp, 'number_literal_1_05_lines_in_motion_bound': lit,
                                    'pass': emp['passed'] and not lit}
    after = hash_all(files)
    out['evidence_untouched_by_this_check'] = {
        'files': len(files), 'unchanged': before == after,
        'changed': [k for k in files if before[k] != after[k]]}
    out['evidence_sha256'] = {k: {'path': str(p.relative_to(ROOT)), 'sha256': before[k]}
                              for k, p in files.items()}
    checks = {
        'recorded_hashes': all(v['pass'] for v in rec.values()),
        'baseline_6a_kept': all(v['pass'] for v in base.values()),
        'export_bundle_manifest': not out['export_bundle_manifest_problems'],
        'closing_package_manifest': not out['closing_extracted_manifest_problems']
        and not out['closing_zip_vs_manifest_problems'],
        'closing_sources_equal_repository': out['closing_package_sources_equal_repository']
        ['all_equal'],
        'reference_results': out['reference_results']['pass'],
        'requalified_331': res['passed'] and res['requalified_331'] ==
        {'old_unresolved': 331, 'same_keys_as_review': True, 'now_ndv': 331},
        'geom_bound_v2_unchanged': out['geom_bound_v2']['pass'],
        'empirical_factor_absent_from_v2': out['empirical_factor_1_05']['pass'],
        'evidence_untouched': out['evidence_untouched_by_this_check']['unchanged'],
    }
    out['checks'] = checks
    out['result'] = 'PASS' if all(checks.values()) else 'FAIL'
    return out


def cmd_results(_args):
    OUT.mkdir(parents=True, exist_ok=True)
    out = check_results()
    (OUT / 'RESULTS_VERIFICATION.json').write_text(json.dumps(jsonable(out), indent=1,
                                                              ensure_ascii=False))
    for k, v in out['checks'].items():
        print(f"{'OK ' if v else 'BAD'} {k}")
    print('counts', out['reference_results']['actual'])
    print('ties', {k: out['tie_edges'][k] for k in ('start_exactly_at_5mm', 'tie_per_rule',
                                                     'tie_proven_lb_mm')})
    print(out['result'])
    return 0 if out['result'] == 'PASS' else 1


# ===========================================================================
# §5 – source dependency map (identification only; nothing is changed)
# ===========================================================================

MAPPED = ('motion_bound.py', 'motion_transition.py', 'head_position_search.py',
          'boundary_search.py', 'kinematics.py', 'radial_geometry.py', 'machine_config.py',
          'machine_profiles.py')
MACHINE_DIR = SOURCE / 'core' / 'machine'
REQUALIFY = 'scripts/task_02_07_06a_1_requalify.py'
EXTERNAL = 'versions/v2.0.11/source/core/machine/machine_geometry.py'


def _rel_module(name):
    return f'versions/v2.0.11/source/core/machine/{name}'


def ast_index(path):
    """qualname → (first line, last line) of every class / function / method."""
    import ast
    tree = ast.parse(Path(path).read_text())
    index = {'<module>': (1, len(Path(path).read_text().splitlines()))}

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                q = f'{prefix}{child.name}'
                index[q] = (child.lineno, child.end_lineno)
                walk(child, q + '.')
    walk(tree, '')
    return tree, index


def module_structure(name):
    """Imports among the mapped modules, cross references and definitions."""
    import ast
    path = MACHINE_DIR / name
    tree, index = ast_index(path)
    # Package-relative imports are the primary ones; the ``except ImportError``
    # fallbacks repeat them as top-level imports and are not counted twice.
    aliases, modules, direct = {}, set(), {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.ImportFrom) and node.level == 1):
            continue
        if node.module is None:                       # from . import X as Y
            for a in node.names:
                aliases[a.asname or a.name] = a.name
                modules.add(a.name)
        else:                                         # from .M import a, b
            modules.add(node.module)
            direct.setdefault(node.module, set()).update(a.name for a in node.names)
    uses = {m: set(v) for m, v in direct.items()}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and \
                node.value.id in aliases:
            uses.setdefault(aliases[node.value.id], set()).add(node.attr)
    defs = [{'qualname': q, 'lines': list(v)} for q, v in index.items() if q != '<module>']
    return {
        'path': _rel_module(name), 'sha256': sha256(path), 'lines': index['<module>'][1],
        'imports_internal': sorted(modules),
        'uses': {k: sorted(v) for k, v in sorted(uses.items())},
        'definitions': defs,
    }


# (file, qualname, text fragment inside it or None, statement). The script
# resolves each to a line; an unresolvable reference fails the map.
F = {n[:-3]: _rel_module(n) for n in MAPPED}
F['machine_geometry'] = EXTERNAL
F['requalify'] = REQUALIFY

FINDINGS = {
    'head_and_beam_positioning': {
        'question': 'Hol történik a fej és a híd pozicionálása?',
        'refs': [
            (F['kinematics'], 'MachineSimulator.set_head_xy', None,
             'Az egyetlen fej-XY beállító: CoreXY (gantry.set_xy → A/B motorok) és head.x/y.'),
            (F['kinematics'], 'CoreXYGantry.set_xy', None, 'CoreXY XY ↔ A/B motorkoordináta.'),
            (F['kinematics'], 'GantryBeam.position', None,
             'Hídpozíció a mozgástengelyen: beam_y = head_y − offset (offset = −10 ⇒ '
             'head_y = beam_y − 10).'),
            (F['kinematics'], 'MachineSimulator.beam_position', None,
             'Pillanatnyi híd-középvonal a fejből (nincs saját híd-állapot).'),
            (F['kinematics'], 'MachineSimulator.validate_state', 'head_allowed',
             'Fej a hídvégek között (X 0…420) és a CoreXY munkatéren belül.'),
            (F['kinematics'], 'MachineSimulator.apply_local_target', 'self.set_head_xy(',
             'Szeletelő-célpont: a fej XY-t a lemezpóz határozza meg (probe_world[:2]); '
             'öttengelyes pályán a fej XY a lemezpózzal együtt változik.'),
            (F['machine_geometry'], '_beam_frame', 'beam.position(value)',
             '(nem térképezett modul) A híd világtranszformációja a fej Y-ból; Z-ben rögzített.'),
            (F['machine_geometry'], 'group_frames', 'frames[XY_CARRIAGE]',
             '(nem térképezett modul) A fejalkatrészek (XY_CARRIAGE) eltolása = (head.x, '
             'head.y, head.z).'),
            (F['machine_profiles'], 'build_machine', 'machine.set_head_xy(*center)',
             'Kiinduló fejhelyzet: asztalközép (210, 210).'),
            (F['machine_profiles'], 'gantry_beam', None,
             'GantryBeam a profilból (hossz 420, közép 210, offset −10, X-irány).'),
            (F['machine_config'], '_place_gantry', None,
             'A híd geometriája (420 × 20 × 20, belső z 50…70 = világ −50…−70), XY_BEAM.'),
            (F['machine_config'], 'apply_machine_config', "old = registry.get('head_cover')",
             'Fejdoboz a fúvókacsúcshoz rögzítve (XY_CARRIAGE, alja +10 mm).'),
            (F['head_position_search'], 'HeadPositionEvaluator._build_partners',
             'm.set_head_xy(x, y)', 'A 02.7.5/6A kiértékelő a fejet EGY XY-ra teszi, és ott hagyja.'),
            (F['boundary_search'], 'PoseEvaluator._build_partners', 'm.set_head_xy(x, y)',
             '02.7.2: a fejet a munkatér sarkaiba téve söpört (burok) dobozt képez.'),
        ]},
    'partner_fixation': {
        'question': 'Hol kerülnek rögzítésre az ütközési partnerek?',
        'refs': [
            (F['boundary_search'], 'PoseEvaluator.__init__', 'self._build_partners()',
             'A partnerek egyszer, a kiértékelő létrehozásakor épülnek.'),
            (F['boundary_search'], 'PoseEvaluator._build_partners', "partner.mode, partner.boxes = 'swept_head'",
             'swept_head / swept_beam / beam_positions / fixed dobozok – állandó lista.'),
            (F['head_position_search'], 'HeadPositionEvaluator._build_partners',
             "partner.mode, partner.boxes = 'head_at_xy'",
             'head_at_xy / beam_at_xy / fixed: a dobozok egy fej-XY-on rögzülnek.'),
            (F['motion_transition'], 'MotionChecker.__init__', 'self.partners.append',
             'BoxData előszámítás partnerenként (sarkok, tengelyek) – állandó.'),
            (F['motion_bound'], 'CertifiedMotionChecker.__init__', "g['boxes'].append",
             'GEOM_BOUND_V2 csoportok (HEAD_TO_BED, BEAM_TO_BED, OTHER): állandó sarkok/tengelyek.'),
            (F['machine_geometry'], 'MachineGeometryRegistry.place', 'frame = _beam_frame',
             '(nem térképezett modul) Világháromszögek a pillanatnyi gépállapotból.'),
        ]},
    'constant_head_assumptions': {
        'question': 'Hol feltételez a matematikai modell állandó fejpozíciót?',
        'refs': [
            (F['motion_bound'], '<module>', 'every partner',
             'L1: merev lemez, rögzített konvex partnerdobozok (Lipschitz-állítás).'),
            (F['motion_bound'], 'group_lower_bound', 'travel',
             'A „travel” csak a lemezsarkok útja; partnermozgás nincs benne.'),
            (F['motion_bound'], 'SeparationContext.lower_bound', None,
             'Szeparáló sík: n·(y_j − c_k(u)), y_j partnersarok u-tól független állandó.'),
            (F['motion_bound'], 'separation_lower_bound', None,
             'Ugyanez önálló függvényként (partner_corners állandó tömb).'),
            (F['motion_bound'], 'CertifiedMotionChecker.check', 'self._check_head()',
             'A V2 ellenőrzés is megköveteli a mozdulatlan fejet.'),
            (F['motion_transition'], 'MotionChecker', 'fixed at the evaluator',
             'Osztályszintű feltevés: fej/híd a kiértékelő XY-ján rögzített.'),
            (F['motion_transition'], 'MotionChecker._check_head', 'rögzített fej XY',
             'TransitionError, ha a fej elmozdult.'),
            (F['motion_transition'], 'MotionChecker.sample', 'head not moved',
             'Minta: csak a lemez mozog.'),
            (F['motion_transition'], 'transition_config_id', 'head_xy',
             'A futásazonosító egyetlen fej-XY-t tartalmaz.'),
            (F['boundary_search'], 'PoseEvaluator.set_pose', 'Head is not moved',
             'A póz beállítása nem mozgatja a fejet.'),
            (F['head_position_search'], 'verify_pose', 'a fej elmozdult',
             'Ellenőrzés: a fej nem mozdulhat.'),
        ]},
    'to_parameterize_with_moving_xy': {
        'question': 'Mely függvényeket kell később paraméterezni a mozgó XY koordinátákkal?',
        'refs': [
            (F['motion_bound'], 'PathSpec', None,
             'Útleírás: hiányzik a fej x0+u·dx, y0+u·dy (és a hídra y) komponense.'),
            (F['motion_transition'], 'MotionChecker.path', None,
             'Pálya u → (motorok) helyett u → (motorok, fej XY).'),
            (F['motion_transition'], 'MotionChecker.sample', None,
             'Partnerdobozok a minta fej-XY-ján (eltolás) az előszámított helyett.'),
            (F['motion_transition'], 'MotionChecker.__init__', None,
             'Partnerek: állandó doboz → fej-XY-függvény (HEAD: x,y; BEAM: y; FIXED: –).'),
            (F['motion_bound'], 'CertifiedMotionChecker.__init__', None,
             'Csoportonkénti mozgástörvény a sarkok/tengelyek mellé.'),
            (F['motion_bound'], 'speed_bounds', None,
             'Relatív sebesség: max_k |c_k′| + |h′| (fejcsoport) ill. + |ẏ_beam| (híd).'),
            (F['motion_bound'], 'speed_profile', None, 'Relatív útprofil csoportonként.'),
            (F['motion_bound'], 'group_lower_bound', None,
             'travel = lemezsarok-út + partnerút (háromszög-egyenlőtlenség).'),
            (F['motion_bound'], 'CertifiedMotionChecker.interval_bound', None,
             'Csoportonként eltérő travel.'),
            (F['motion_bound'], 'SeparationContext.lower_bound', None,
             'y_j(u) Dv (dual) számként: n·(y_j(u) − c_k(u)).'),
            (F['motion_bound'], 'CertifiedMotionChecker.check', None,
             '_check_head feltevés helyett fejpálya.'),
            (F['boundary_search'], 'PoseEvaluator.evaluate', 'key = ',
             'LRU-kulcs: (azimut, dőlés, z) – a fej XY-nak bele kell kerülnie.'),
            (F['head_position_search'], 'HeadPositionEvaluator._build_partners', None,
             'Egy XY helyett tetszőleges XY-on elhelyezhető partnerek.'),
            (F['motion_transition'], 'transition_config_id', None,
             'head_xy helyett fejpálya az azonosítóban.'),
            (F['kinematics'], 'MachineSimulator.apply_local_target', None,
             'Nem módosítandó: ez adja a csatolt (lemezpóz, fej XY) célpontot – a B-pálya forrása.'),
        ]},
    'reusable_caches_and_invariances': {
        'question': 'Mely gyorsítótárak és invarianciák használhatók tovább?',
        'refs': [
            (F['motion_bound'], 'BedModel.from_checker', None,
             'Lemezkinematika: nincs fej-XY bemenete ⇒ változatlanul érvényes.'),
            (F['motion_bound'], 'radial_pose', None,
             'Intervallum-dual FK: fejfüggetlen.'),
            (F['motion_bound'], 'kinematic_enclosure', None,
             'Aktuátor- és teleszkóp-tanúsítvány: csak lemezmozgás ⇒ érvényes.'),
            (F['motion_bound'], 'speed_profile', None,
             'Lemezsarok-sebességprofil: a relatív korlát lemez-tagjaként érvényes.'),
            (F['motion_bound'], 'CertifiedMotionChecker.profile_for', 'key = spec',
             'Profilgyorsítótár kulcsa a lemezpálya (spec) – fejtől független.'),
            (F['requalify'], '_shape_job', 'head-independent',
             'L8 élalak-profilok (26 208): z- és fejfüggetlen lemezprofilok – a lemez-tagra '
             'továbbra is érvényesek.'),
            (F['motion_bound'], 'Iv', None, 'Intervallum-aritmetika (kifelé kerekítés).'),
            (F['motion_bound'], 'Dv', None, 'Előremenő dual számok.'),
            (F['boundary_search'], 'swept_box', None,
             'Söpört burok: a sarokpozíciók AABB-je tartalmazza a fej/híd dobozát a munkatér '
             'minden XY-ján (eltolások konvex halmaza). A burokkal mint RÖGZÍTETT partnerrel '
             'a V2 korlát változtatás nélkül alkalmazható, és az így igazolt NDV bármely '
             'fejpályára érvényes (konzervatív tartalék; a 02.7.2 adatai csak pózszintűek).'),
            (F['boundary_search'], 'box_distance', None, 'Tiszta geometria.'),
            (F['motion_transition'], 'box_distance_fast', None, 'Tiszta geometria.'),
            (F['machine_geometry'], 'MachineGeometryRegistry.place', 'cached = self.cache.get(key)',
             '(nem térképezett modul) Elhelyezési gyorsítótár kulcsa a teljes transzformáció '
             '⇒ mozgó fejjel is helyes.'),
            (F['machine_profiles'], 'profile_identity', None,
             'Gépazonosító: fejállapotot nem tartalmaz ⇒ c69fab… marad.'),
        ]},
    'invalid_under_simultaneous_5axis': {
        'question': 'Melyek válnak érvénytelenné egyidejű öttengelyes mozgásnál?',
        'refs': [
            (F['motion_transition'], 'MotionChecker._check_head', None,
             'Rögzített-fej feltevés: mozgó fejnél kivételt dob (nem csendes hiba).'),
            (F['motion_transition'], 'MotionChecker.__init__', 'self.partners.append',
             'Egy XY-on előszámított partnerdobozok.'),
            (F['motion_bound'], 'CertifiedMotionChecker.__init__', "g['boxes'].append",
             'Állandó csoportsarkok.'),
            (F['motion_bound'], 'group_lower_bound', None,
             'A csak-lemez travel mozgó partnerre NEM konzervatív.'),
            (F['motion_bound'], 'SeparationContext.lower_bound', None,
             'Állandó y_j-vel a szeparálás nem érvényes.'),
            (F['boundary_search'], 'PoseEvaluator.evaluate', 'key = ',
             'Fej-XY nélküli gyorsítótárkulcs: csak kiértékelőnként (rögzített fej) helyes.'),
            (F['head_position_search'], 'HeadPositionEvaluator.beam_y', None,
             'Egyetlen hídpozíció.'),
            (F['requalify'], 'Requalify.endpoint_v2', None,
             'A rács-végponti tartalékok egy-egy rögzített fejpozícióra vonatkoznak; a fejpozíciók '
             'közötti pályát nem fedik le.'),
            (F['requalify'], '_shape_job', None,
             'Az élalak-invariancia (azonos él minden z-n és fejpozíción) a TELJES átmenetre '
             'nem érvényes, ha a fej is mozog – csak a lemez-tagra.'),
        ]},
}


def resolve_ref(path_rel, qualname, fragment, cache):
    path = ROOT / path_rel
    if path_rel not in cache:
        cache[path_rel] = (ast_index(path)[1], path.read_text().splitlines())
    index, lines = cache[path_rel]
    if qualname not in index:
        return None, f'nincs ilyen definíció: {qualname}'
    a, b = index[qualname]
    if fragment is None:
        return a, None
    for no in range(a, b + 1):
        if fragment in lines[no - 1]:
            return no, None
    return None, f'a részlet nem található: {fragment!r}'


def build_dependency_map():
    cache = {}
    modules = {n: module_structure(n) for n in MAPPED}
    graph = {n: [m for m in modules[n]['imports_internal']] for n in MAPPED}
    findings, errors = {}, []
    for key, block in FINDINGS.items():
        rows = []
        for path_rel, qual, frag, text in block['refs']:
            line, err = resolve_ref(path_rel, qual, frag, cache)
            if err:
                errors.append(f'{path_rel}:{qual}: {err}')
            rows.append({'file': path_rel, 'symbol': qual, 'line': line, 'anchor': frag,
                         'statement': text, 'mapped_module': path_rel.rsplit('/', 1)[-1] in MAPPED})
        findings[key] = {'question': block['question'], 'references': rows}
    return {
        'task': 'TASK-02.7.6B.0', 'section': '5 – forráskódszintű függőségi térkép',
        'created_utc': utc(),
        'scope': 'Csak azonosítás; egyetlen modul működése sem változott.',
        'modules': modules, 'import_graph': graph,
        'external_references': {
            EXTERNAL: 'A fej/híd világbeli elhelyezése (group_frames, _beam_frame, place) itt '
                      'történik; nem a 8 kért modul része, de a B.1-hez szükséges.',
            REQUALIFY: 'Az L8 alakprofilok és a végponti V2 korlát itt használja a modulokat.'},
        'findings': findings, 'resolution_errors': errors,
        'result': 'PASS' if not errors else 'FAIL',
    }


def cmd_depmap(_args):
    OUT.mkdir(parents=True, exist_ok=True)
    dm = build_dependency_map()
    (OUT / 'DEPENDENCY_MAP.json').write_text(json.dumps(dm, indent=1, ensure_ascii=False))
    for k, v in dm['findings'].items():
        print(f"{k}: {len(v['references'])} hivatkozás")
    for n, g in dm['import_graph'].items():
        print(f'{n} → {g}')
    print('errors', dm['resolution_errors'])
    print(dm['result'])
    return 0 if dm['result'] == 'PASS' else 1


# ===========================================================================
# §6 – open mathematical and physical conditions
# ===========================================================================

def build_open_issues():
    bs, hp, mp, mb, mt = _modules()
    prof = bs._load_profile(mp.CONFIG_V1_2)
    q = mp.collision_safety_qualification(prof)
    ties = tie_edges(BUNDLE / 'data' / 'requalification.sqlite')
    pv = json.loads((OUT / 'PROFILE_VERIFICATION.json').read_text())
    missing = [c for c, s, _ in q['unverified'] if s == 'MISSING']
    approx = [c for c, s, _ in q['unverified'] if s != 'MISSING']
    issues = [
        {'id': 'F1', 'kind': 'MATH_ASSUMPTION', 'status': 'OPEN',
         'title': 'Trigonometrikus numerikus hibakorlát',
         'detail': ('A libm cos/sin/tan hibája ≤ 10⁻¹⁵ relatív (TRIG_WIDEN = '
                    f'{mb.TRIG_WIDEN}); feltevés, nem bizonyított. Az intervallum-burkok erre '
                    'épülnek.'),
         'source': 'motion_bound.TRIG_WIDEN, _widen; MATH_PROOF F1'},
        {'id': 'F2', 'kind': 'MATH_ASSUMPTION', 'status': 'OPEN',
         'title': 'Mintavételi numerikus hibaráhagyás',
         'detail': (f'EVAL_MARGIN_MM = {mb.EVAL_MARGIN_MM} mm levonva minden mintavett '
                    'tartalékból; mérnöki ráhagyás (≈ műveletszám × ulp ≈ 10⁻¹¹ mm), nem '
                    'bizonyítás.'),
         'source': 'motion_bound.EVAL_MARGIN_MM; MATH_PROOF F2'},
        {'id': 'T330', 'kind': 'TOLERANCE_DEPENDENT', 'status': 'OPEN',
         'title': 'A pontosan 5 mm-ről induló élek tűrésfüggő megfelelősége',
         'detail': (f"{ties['start_exactly_at_5mm']} él (JOINT {ties['tie_per_rule']['JOINT_LINEAR']}, "
                    f"POSE {ties['tie_per_rule']['POSE_LINEAR']}) tartaléka "
                    f"{ties['tie_min_slack_mm']} mm; bizonyított alsó korlát "
                    f"{ties['tie_proven_lb_mm']} mm, ami csak a 10⁻⁶ mm-es tűrésszabállyal "
                    'megfelelő. Szigorú (tűrés nélküli) szabállyal UNRESOLVED/érintő. '
                    'Javaslat: üzemi ráhagyás a strukturális hézag fölött.'),
         'evidence': ties},
        {'id': 'GEOM_MISSING', 'kind': 'PHYSICAL_DATA', 'status': 'OPEN',
         'title': 'Hiányzó fizikai alkatrészgeometriák',
         'detail': ('MISSING: ' + ', '.join(missing) + '. APPROXIMATE (befoglaló doboz / '
                    'névleges): ' + ', '.join(approx) + '.'),
         'profile_unresolved': prof.unresolved},
        {'id': 'QUAL', 'kind': 'QUALIFICATION', 'status': 'OPEN',
         'title': 'Geometriai és fizikai minősítés különbsége',
         'detail': ('A 02.7.6A.1 eredmény GEOMETRIAI: a modellezett alkatrészekre, a '
                    'konfigurált dobozokkal, rögzített fejjel. Nem fizikai minősítés: a mechanika '
                    'nincs validálva, 13 alkatrész geometriája nem igazolt, a hiányzó alkatrészek '
                    'nincsenek a vizsgálatban. Fizikai minősítés: ' + q['verdict'] + '.'),
         'collision_safety_qualification': q},
        {'id': 'B-HEAD-MOTION', 'kind': 'SCOPE', 'status': 'OPEN',
         'title': 'A 02.7.6A.1 tanúsítványok csak rögzített fejre érvényesek',
         'detail': ('Egyidejű öttengelyes mozgásnál (fej és híd mozog) a travel-korlátot a '
                    'partnersebességgel kell bővíteni, a szeparálásban y_j(u) dual szám lesz, az '
                    'élalak-invariancia a teljes átmenetre nem érvényes (DEPENDENCY_MAP.json '
                    '→ invalid_under_simultaneous_5axis).')},
        {'id': 'B0-DEFAULT-PROFILE', 'kind': 'CONFIGURATION', 'status': 'OPEN',
         'title': 'A program alapértelmezett profilja a legacy',
         'detail': ('resolve_profile_name() argumentum és FIVEAXIS_MACHINE_PROFILE nélkül '
                    f"'{pv['section_3']['profile_selection']['default_selection']['resolved_without_argument']}'"
                    '-t ad; a B.1 scripteknek a config-v1.2-t kifejezetten kell megadniuk.')},
        {'id': 'B0-TILT-IN-CODE', 'kind': 'CONFIGURATION', 'status': 'OPEN',
         'title': 'A 30°-os dőléshatár a kódban, nem a profilfájlban',
         'detail': ('machine_profiles.build_machine: max_tilt=30.0, enforce_max_tilt=True. A '
                    'profil SHA-ja ezt nem védi; a B.0 a betöltött modellen ellenőrzi (P10).')},
        {'id': 'B0-DOCSTRING', 'kind': 'DOCUMENTATION', 'status': 'OPEN',
         'title': 'Elavult hídirány a machine_profiles docstringjében',
         'detail': ('„gantry X20×Y420×Z20 spanning Y and moving in X” – a 2026-11-24-i javítás '
                    'előtti állapot; a modell helyes (P11). Nem javítva (B.0: csak azonosítás).')},
        {'id': 'B0-GIT-HEAD', 'kind': 'CONFIGURATION', 'status': 'OPEN',
         'title': 'A Git HEAD régebbi profilváltozatot tartalmaz',
         'detail': ('HEAD ' + pv['section_3']['profile_selection']['git']['head_sha256'] +
                    ', index = munkapéldány = ' + EXPECTED['profile_sha256'] +
                    '. Commit csak külön jóváhagyással.')},
        {'id': 'B0-HEAD-Z', 'kind': 'MODEL', 'status': 'OPEN',
         'title': 'Fej-Z és híd-Z kapcsolata',
         'detail': ('A fejalkatrészek a head.z-vel együtt mozognak (group_frames XY_CARRIAGE), '
                    'a híd Z-ben rögzített (_beam_frame). A profilban nozzle_tip_world_z = 0; '
                    'ha a B-szakasz fej-Z-t is mozgat (apply_local_target auto_nozzle_z), a '
                    'fej–híd viszonyt ellenőrizni kell.')},
    ]
    return {'task': 'TASK-02.7.6B.0', 'section': '6 – nyitott feltételek', 'created_utc': utc(),
            'physical_qualification': q['verdict'], 'issues': issues}


def cmd_issues(_args):
    oi = build_open_issues()
    (OUT / 'OPEN_ISSUES.json').write_text(json.dumps(jsonable(oi), indent=1, ensure_ascii=False))
    for i in oi['issues']:
        print(i['id'], i['status'], i['title'])
    print('physical qualification', oi['physical_qualification'])
    return 0


# ===========================================================================
# §7 – tests, lock, report, export
# ===========================================================================

def cmd_tests(_args):
    """All five suites (they contain every relevant unit test), one process each."""
    ex = _audit_module()
    ex.TEST_DIR = OUT / f'tests_{utc()}'
    rc = ex.cmd_tests(None)
    res = json.loads((ex.TEST_DIR / 'test_exit_codes.json').read_text())
    relevant = {
        'machine': ['core/machine/test_motion_bound.py', 'core/machine/test_motion_transition.py',
                    'core/machine/test_*kinematics*/radial/profiles/config (suite)'],
        'pipeline': ['tests/test_requalify_study.py', 'tests/test_requalify_export.py',
                     'tests/test_closing_audit.py', 'tests/test_logcode.py',
                     'tests/test_task_02_07_06b_0.py'],
    }
    out = {'task': 'TASK-02.7.6B.0', 'section': '7 – tesztek', 'created_utc': utc(),
           'directory': str(ex.TEST_DIR.relative_to(ROOT)), 'runner': 'scripts/run_tests.py '
           '--suite X (task_02_07_06a_1_export.cmd_tests)', 'relevant_tests': relevant,
           **res, 'result': 'PASS' if rc == 0 else 'FAIL'}
    (OUT / 'TEST_RESULTS.json').write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(out['result'])
    return rc


ZIP_SOURCES = [
    *[_rel_module(n) for n in MAPPED],
    EXTERNAL,
    'versions/v2.0.11/config/fiveaxis_machine_geometry_v1_2.json',
    'scripts/task_02_07_06b_0_baseline.py',
    'tests/test_task_02_07_06b_0.py',
    'scripts/task_02_07_06a_1_export.py',      # the original source_tree_digest / result checks
    REQUALIFY,                                 # referenced by the dependency map (L8, endpoint_v2)
    'scripts/run_tests.py',
]
OUT_JSON = ('BASELINE_LOCK.json', 'PROFILE_VERIFICATION.json', 'SOURCE_HASHES.json',
            'DEPENDENCY_MAP.json', 'OPEN_ISSUES.json', 'TEST_RESULTS.json',
            'RESULTS_VERIFICATION.json')
REPORT = 'TASK-02_07_06B_0_REPORT.md'


def _load(name):
    return json.loads((OUT / name).read_text())


def build_lock():
    pv, sh, rv = _load('PROFILE_VERIFICATION.json'), _load('SOURCE_HASHES.json'), \
        _load('RESULTS_VERIFICATION.json')
    dm, oi, tr = _load('DEPENDENCY_MAP.json'), _load('OPEN_ISSUES.json'), _load('TEST_RESULTS.json')
    # re-check the live state now (lock = what is true at finalisation)
    src_now = source_reference()
    files = evidence_files()
    ev_now = hash_all(files)
    ev_ok = all(ev_now[k] == v['sha256'] for k, v in rv['evidence_sha256'].items())
    key_files = {r: sha256(ROOT / r) for r in ZIP_SOURCES}
    sections = {
        '2_parameters': pv['result'],
        '3_reference_state': pv['section_3']['result'],
        '4_earlier_results': rv['result'],
        '5_dependency_map': dm['result'],
        '6_open_issues': 'RECORDED',
        '7_tests': tr['result'],
    }
    skipped = []
    deviations = [
        'A 02.7.6A.1 audit nem rögzített fájlonkénti listát a 111 fájlról; a különbség '
        'rekonstrukcióval igazolt (B.0 fájlok nélkül a kivonat bitre 7028d1d4…).',
        'A forrásfa-kivonat most 113 fájl: a 111 referencia + a 2 B.0 fájl '
        '(scripts/task_02_07_06b_0_baseline.py, tests/test_task_02_07_06b_0.py).',
        'A tesztek a teljes 5 csoportot futtatták (a releváns egységtesztek ezek részei).',
    ]
    live_ok = (src_now['difference_report']['verdict'] in ('IDENTICAL', 'ONLY_B0_FILES_ADDED')
               and sha256(PROFILE_JSON) == EXPECTED['profile_sha256'] and ev_ok)
    passed = all(v in ('PASS', 'RECORDED') for v in sections.values()) and live_ok
    status = 'PASS' if passed and not skipped else ('PARTIAL' if passed else 'FAIL')
    return {
        'task': 'TASK-02.7.6B.0', 'title': 'BASELINE AND MACHINE PROFILE LOCK',
        'created_utc': utc(), 'status': status,
        'physical_qualification': oi['physical_qualification'],
        'next_task_started': False,
        'profile': {'path': str(PROFILE_JSON.relative_to(ROOT)),
                    'sha256': sha256(PROFILE_JSON), 'expected': EXPECTED['profile_sha256'],
                    'machine_fingerprint': pv['identity']['machine_fingerprint'],
                    'identity': pv['identity'],
                    'parameters_checked': len(pv['parameters']),
                    'parameters_passed': sum(c['pass'] for c in pv['parameters'])},
        'source_tree': {'reference': sh['reference'],
                        'current_at_lock': {'digest': src_now['current']['digest'],
                                            'files': src_now['current']['files']},
                        'reconstruction_without_b0_files':
                            src_now['difference_report']['reconstruction_without_b0_files'],
                        'verdict': src_now['difference_report']['verdict'],
                        'b0_files': src_now['difference_report']['b0_files_in_tree']},
        'geom_bound_v2': rv['geom_bound_v2']['actual'],
        'reference_results': rv['reference_results']['actual'],
        'requalified_331': {k: rv['requalified_331'][k] for k in
                            ('old_unresolved', 'same_keys_as_review', 'now_ndv')},
        'empirical_factor_1_05_absent': rv['empirical_factor_1_05']['pass'],
        'evidence_sha256': {k: v['sha256'] for k, v in rv['evidence_sha256'].items()},
        'evidence_unchanged_at_lock': ev_ok,
        'key_file_sha256': key_files,
        'tests': {s: v['exit_code'] for s, v in tr['suites'].items()},
        'tests_source_unchanged': tr['source_unchanged_during_tests'],
        'open_issue_ids': [i['id'] for i in oi['issues']],
        'sections': sections, 'skipped_checks': skipped, 'deviations': deviations,
        'modified_existing_files': [],
    }


def _fmt_counts(c):
    return ' | '.join(f'{c[s]:,}'.replace(',', ' ') for s in
                      ('NO_DETECTED_VIOLATION', 'CLEARANCE_VIOLATION', 'ACTUATOR_LIMIT',
                       'UNRESOLVED'))


def render_report(lock):
    pv, sh, rv = _load('PROFILE_VERIFICATION.json'), _load('SOURCE_HASHES.json'), \
        _load('RESULTS_VERIFICATION.json')
    dm, oi, tr = _load('DEPENDENCY_MAP.json'), _load('OPEN_ISSUES.json'), _load('TEST_RESULTS.json')
    L = []
    a = L.append
    a('# TASK-02.7.6B.0 – Alapállapot és gépprofil rögzítése\n')
    a(f"- **Végső státusz:** **{lock['status']}**")
    a(f"- **Fizikai minősítés:** {lock['physical_qualification']}")
    a('- **Gépprofil:** config-v1.2 (`versions/v2.0.11/config/fiveaxis_machine_geometry_v1_2.json`)')
    a(f"- **Dátum:** {lock['created_utc']}")
    a('- **Módosított meglévő fájl:** nincs. Új fájlok: a B.0 script, a B.0 tesztfájl és a '
      '`headless_results/task_02_07_06b_0/` tartalma.')
    a('- A TASK-02.7.6B.1 nem indult el.\n')
    a('## 1. Összefoglalás\n')
    a('| Fejezet | Eredmény |\n|---|---|')
    names = {'2_parameters': '2. Kötelezően változatlan paraméterek',
             '3_reference_state': '3. Referenciaállapot (profil, gépazonosító, forrásfa)',
             '4_earlier_results': '4. Korábbi eredmények és bizonyítékok',
             '5_dependency_map': '5. Függőségi térkép', '6_open_issues': '6. Nyitott feltételek',
             '7_tests': '7. Tesztek'}
    for k, v in lock['sections'].items():
        a(f'| {names[k]} | **{v}** |')
    a('')
    a('## 2. Kötelezően változatlan paraméterek\n')
    a('Minden érték három helyen ellenőrizve: a nyers JSON, a betöltött gépmodell (amit a '
      'szimulátor és az ütközési nyilvántartás ténylegesen használ) és a rá épülő '
      'GEOM_BOUND_V2-ellenőrző. Részletek: `PROFILE_VERIFICATION.json`.\n')
    a('| # | Paraméter | Előírt | Eredmény |\n|---|---|---|---|')
    for c in pv['parameters']:
        a(f"| {c['id']} | {c['parameter']} | {c['required']} | {'OK' if c['pass'] else '**HIBA**'} |")
    a('')
    p08 = next(c for c in pv['parameters'] if c['id'] == 'P08')
    meas = p08['effective_value']['FK mérés (lemez-normális mentén, 3 csukló)']
    dev = max(abs(d - 20.0) for m in meas for d in m.get('normal_distance_mm', []))
    a(f'- P08: FK-val mérve 4 pózban (0°–30° dőlés), legnagyobb eltérés {dev:.1e} mm.')
    a('- P10: a 30° elfogadott, a 30,5° a dőléshatár miatt elutasítva. A 30° a '
      '`machine_profiles.build_machine` kódjában rögzített, nem a profilfájlban (B0-TILT-IN-CODE).')
    a('- P18: a 240 × 240 mm-es asztal, a 400 mm-es löket és az 50°-os dőlés nincs a betöltött '
      'modellben. A 8 modulban talált 240/400/50 literálok egyenként értékelve '
      f"({len(pv['forbidden_literal_scan']['hits'])} db, mind gépparaméteren kívüli vagy a "
      'legacy alapértéke). Egy dokumentációs eltérés: B0-DOCSTRING.\n')
    a('## 3. Referenciaállapot\n')
    ic = pv['identity_checks']
    a('| Ellenőrzés | Elvárt | Tényleges | Eredmény |\n|---|---|---|---|')
    for k, v in ic.items():
        a(f"| {k} | `{v['expected']}` | `{v['actual']}` | {'OK' if v['pass'] else 'HIBA'} |")
    a('')
    st = lock['source_tree']
    rec = st['reconstruction_without_b0_files']
    a('Forrásfa-kivonat az eredeti audit függvényével (`scripts/task_02_07_06a_1_export.py: '
      'source_tree_digest`, változtatás nélkül meghívva):\n')
    a('| | Kivonat | Fájl |\n|---|---|---|')
    a(f"| Rögzített referencia (02.7.6A.1) | `{st['reference']['digest']}` | {st['reference']['files']} |")
    a(f"| Jelenlegi (lezáráskor) | `{st['current_at_lock']['digest']}` | {st['current_at_lock']['files']} |")
    a(f"| Rekonstrukció a B.0 fájlok nélkül | `{rec['digest']}` | {rec['files']} |")
    a('')
    a(f"**Különbségjelentés:** {st['verdict']}. Az eltérést kizárólag a B.0 által létrehozott "
      f"fájlok okozzák ({', '.join(st['b0_files'])}); nélkülük a kivonat bitre a referencia, "
      'tehát a 111 auditált fájl változatlan. Fájl visszaállítása nem történt. A fájlonkénti '
      'lista (`SOURCE_HASHES.json`) most készült; a 02.7.6A.1 csak az összesített kivonatot '
      'rögzítette.\n')
    sel = pv['section_3']['profile_selection']
    a(f"- A program alapértelmezett profilja argumentum nélkül "
      f"`{sel['default_selection']['resolved_without_argument']}` (B0-DEFAULT-PROFILE).")
    a(f"- Git: index = munkapéldány = `{sel['git']['index_sha256'][:16]}…`; a HEAD régebbi "
      f"profilt tartalmaz (`{sel['git']['head_sha256'][:16]}…`, B0-GIT-HEAD).\n")
    a('## 4. Korábbi eredmények megőrzése\n')
    a('Forrás: a lezárt pillanatkép és a V2 FXCB (`final_export/…/bundle/data`), csak olvasva. '
      'Részletek: `RESULTS_VERIFICATION.json`.\n')
    a('| Szabály | NDV | CLEARANCE | ACTUATOR_LIMIT | UNRESOLVED |\n|---|---:|---:|---:|---:|')
    for rl, c in rv['reference_results']['actual'].items():
        a(f'| {rl} | {_fmt_counts(c)} |')
    a('')
    q = rv['requalified_331']
    a(f"- A korábbi 331 UNRESOLVED: {q['now_ndv']} most NDV, ugyanazokkal a kulcsokkal, "
      'mind a négy tanúsítvánnyal; a sértő élek kulcshalmaza azonos.')
    a('- GEOM_BOUND_V2 változatlan:')
    for k, v in rv['geom_bound_v2']['actual'].items():
        if k != 'settings':
            a(f'  - {k}: `{v}`')
    a(f"  - beállítások: {rv['geom_bound_v2']['actual']['settings']}")
    emp = rv['empirical_factor_1_05']
    a(f"- Az 1,05: a V2 döntési kódjában nincs hivatkozás (`arc_safety`, `interval_lower_bound`, "
      f"`bound_factor`); 1.05 számliterál a `motion_bound.py`-ban: "
      f"{emp['number_literal_1_05_lines_in_motion_bound'] or 'nincs'}. A V1 történeti "
      'beállításként marad a `TransitionSettings`-ben.')
    a('- Bizonyítékok sértetlenek:')
    for k, v in rv['checks'].items():
        a(f"  - {k}: {'OK' if v else 'HIBA'}")
    a(f"- A 02.7.6A előtti alapállapot (`baseline_sha256.txt`): {len(rv['baseline_6a'])} fájl; "
      'a `codebook.py` a 02.7.6A.1 szándékos (append-only v2) változása, a többi bitre változatlan.')
    a(f"- A régi `transitions.sqlite` / `transitions.fxcb` változatlan. Teljes adatbázist a "
      'ZIP nem tartalmaz.\n')
    a('## 5. Forráskódszintű függőségi térkép\n')
    a('Csak azonosítás; működés nem változott. Minden hivatkozást a script AST alapján sorra '
      'old fel (feloldatlan hivatkozás = hiba; most: ' +
      ('nincs' if not dm['resolution_errors'] else ', '.join(dm['resolution_errors'])) +
      '). Teljes adat: `DEPENDENCY_MAP.json`.\n')
    a('### Importgráf (csomagon belüli)\n')
    for n, g in dm['import_graph'].items():
        a(f"- `{n}` → {', '.join(f'`{x}`' for x in g) or '–'}")
    a('')
    for key, block in dm['findings'].items():
        a(f"### {block['question']}\n")
        for r in block['references']:
            short = r['file'].rsplit('/', 1)[-1]
            # links are relative to headless_results/task_02_07_06b_0/
            a(f"- [{short}:{r['line']}](../../{r['file']}#L{r['line']}) `{r['symbol']}` – "
              f"{r['statement']}")
        a('')
    a('**Lényeg a B.1-hez:**')
    a('- **A fej XY egyetlen beállítója** a `MachineSimulator.set_head_xy`. A hídpozíció ebből '
      'adódik (`GantryBeam.position`), külön híd-állapot nincs.')
    a('- **Csatolt fejpálya:** a szeletelő célpontjánál (`apply_local_target`) a fej XY a lemezpózból '
      'számolódik, így öttengelyes pályán a fej és a lemez együtt mozog.')
    a('- **A 02.7.6A/A.1 lánc mindenhol rögzített fejet feltételez:** a partnerek egyszer, egy '
      'fej-XY-on épülnek, a `_check_head` kivételt dob, ha a fej elmozdul, a „travel” csak a '
      'lemezsarkok útja, a szeparálásban y_j állandó.')
    a('- **Változatlanul használható** a lemezkinematika és minden tanúsítványa (fejfüggetlen), '
      'az intervallum- és dual-aritmetika, az L8 alakprofilok (a lemez-tagra), a söpört burok '
      'mint konzervatív tartalék, valamint a transzformáció-kulcsú elhelyezési gyorsítótár.\n')
    a('## 6. Nyitott feltételek\n')
    a('| Azonosító | Fajta | Leírás |\n|---|---|---|')
    for i in oi['issues']:
        a(f"| {i['id']} | {i['kind']} | **{i['title']}.** {i['detail']} |")
    a('')
    a(f"A fizikai minősítés: **{oi['physical_qualification']}**. A 02.7.6A.1 eredménye "
      'geometriai tanúsítás a modellezett alkatrészekre, rögzített fejjel.\n')
    a('## 7. Tesztek\n')
    a(f"Futtatás: `{tr['runner']}`, könyvtár `{tr['directory']}`.\n")
    a('| Csoport | Teszt | Kilépési kód |\n|---|---|---|')
    for s, v in tr['suites'].items():
        a(f"| {s} | {v['ran']} | **{v['exit_code']}** |")
    a('')
    a(f"Forrásfa a futás előtt és után: `{tr['source_tree_before'][0][:16]}…` "
      f"({tr['source_tree_before'][1]} fájl) → változatlan: **{tr['source_unchanged_during_tests']}**.")
    a('Releváns egységtesztek: `test_motion_bound`, `test_motion_transition` (machine); '
      '`test_requalify_study`, `test_requalify_export`, `test_closing_audit`, `test_logcode`, '
      '`test_task_02_07_06b_0` (pipeline).\n')
    a('## 8. Eltérések és kihagyott ellenőrzések\n')
    a('- Kihagyott ellenőrzés: ' + ('nincs.' if not lock['skipped_checks'] else
                                     '; '.join(lock['skipped_checks'])))
    for d in lock['deviations']:
        a(f'- {d}')
    a('- A 2. fejezet első futásában a P08/P10 próbapózai elérhetetlenek voltak (z = 60 mm-en '
      'a 30°-os dőlés aktuátorhatáron kívül esik); a próbapózok javítva, a gép nem.')
    a('- Kódon és profilon nem módosítottam; a talált eltérések (docstring, alapprofil, '
      'dőléshatár helye, Git HEAD) csak nyilvántartva.\n')
    a('## 9. Kimeneti fájlok\n')
    a('| Fájl | Tartalom |\n|---|---|')
    desc = {'BASELINE_LOCK.json': 'összesített zár: státusz, hash-ek, eredmények, nyitott pontok',
            'PROFILE_VERIFICATION.json': '2–3. fejezet: paraméterek, azonosítók, profilválasztás',
            'SOURCE_HASHES.json': 'forrásfa-kivonat, különbségjelentés, 113 fájl SHA-256',
            'DEPENDENCY_MAP.json': 'modulszerkezet, importgráf, 6 kérdés sorszintű hivatkozásokkal',
            'OPEN_ISSUES.json': 'F1, F2, T330, hiányzó geometriák, minősítés, B0-megfigyelések',
            'TEST_RESULTS.json': 'regresszió kilépési kódjai és naplói',
            'RESULTS_VERIFICATION.json': '4. fejezet részletes ellenőrzése (kiegészítő)'}
    for k, v in desc.items():
        a(f'| `{k}` | {v} |')
    a(f'| `TASK-02_07_06B_0_export.zip` | ZIP: jelentés, JSON-ok, tesztnaplók, releváns források, '
      'manifest (adatbázis nélkül) |')
    a('')
    a(f"**Végső státusz: {lock['status']}.** Megállás a B.0 jelentésnél; a TASK-02.7.6B.1 nem indult.")
    return '\n'.join(L) + '\n'


def build_zip(test_dir):
    import shutil
    import tempfile
    import zipfile
    name = 'TASK-02_07_06B_0_export'
    stage = OUT / f'_{name}_stage'
    if stage.exists():
        shutil.rmtree(stage)
    pkg = stage / name
    (pkg / 'source').mkdir(parents=True)
    for f in OUT_JSON + (REPORT,):
        shutil.copy2(OUT / f, pkg / f)
    for rel in ZIP_SOURCES:
        dst = pkg / 'source' / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst)
    (pkg / 'tests').mkdir()
    for p in sorted((ROOT / test_dir).iterdir()):
        shutil.copy2(p, pkg / 'tests' / p.name)
    (pkg / 'README.md').write_text(
        '# TASK-02.7.6B.0 export\n\n'
        'Read in this order: `TASK-02_07_06B_0_REPORT.md` (Hungarian report), '
        '`BASELINE_LOCK.json` (summary and status), then the section files '
        '(`PROFILE_VERIFICATION.json`, `SOURCE_HASHES.json`, `RESULTS_VERIFICATION.json`, '
        '`DEPENDENCY_MAP.json`, `OPEN_ISSUES.json`, `TEST_RESULTS.json`).\n\n'
        '`source/` holds the relevant files at their repository paths (the 8 mapped modules, '
        'machine_geometry.py, the machine profile JSON, the B.0 script and test, the original '
        'audit/export script, the requalification script, the test runner). `tests/` holds the '
        'regression logs. No databases are included. `manifest.json` lists every file with '
        'its SHA-256. Physical qualification: NOT_QUALIFIED.\n')
    files = {}
    for p in sorted(pkg.rglob('*')):
        if p.is_file():
            files[str(p.relative_to(pkg))] = {'bytes': p.stat().st_size, 'sha256': sha256(p)}
    (pkg / 'manifest.json').write_text(json.dumps(
        {'created_utc': utc(), 'task': 'TASK-02.7.6B.0', 'files': files}, indent=1))
    zpath = OUT / f'{name}.zip'
    with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED) as z:
        for p in sorted(pkg.rglob('*')):
            if p.is_file():
                z.write(p, str(p.relative_to(stage)))
    shutil.rmtree(stage)
    # verify: extract to a fresh temp dir and check every file against the manifest
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(zpath) as z:
            z.extractall(tmp)
        root = Path(tmp) / name
        man = json.loads((root / 'manifest.json').read_text())
        listed = set(man['files'])
        for rel, info in man['files'].items():
            f = root / rel
            if not f.is_file() or sha256(f) != info['sha256']:
                problems.append(f'eltér/hiányzik: {rel}')
        for f in root.rglob('*'):
            if f.is_file() and f.name != 'manifest.json' and str(f.relative_to(root)) not in listed:
                problems.append(f'nem listázott: {f.relative_to(root)}')
        dbs = [r for r in listed if r.endswith(('.sqlite', '.fxcb', '.db'))]
        src_eq = all(sha256(ROOT / rel) == man['files'][f'source/{rel}']['sha256']
                     for rel in ZIP_SOURCES)
    digest = sha256(zpath)
    (OUT / f'{name}.zip.sha256').write_text(f'{digest}  {name}.zip\n')
    ver = {'zip': zpath.name, 'zip_sha256': digest, 'zip_bytes': zpath.stat().st_size,
           'files': len(files) + 1, 'manifest_problems': problems, 'databases_in_zip': dbs,
           'sources_equal_repository': src_eq,
           'passed': not problems and not dbs and src_eq}
    (OUT / 'EXPORT_VERIFICATION.json').write_text(json.dumps(ver, indent=1))
    return ver


def cmd_finalize(_args):
    tr = _load('TEST_RESULTS.json')
    lock = build_lock()
    (OUT / 'BASELINE_LOCK.json').write_text(json.dumps(jsonable(lock), indent=1,
                                                       ensure_ascii=False))
    (OUT / REPORT).write_text(render_report(lock))
    ver = build_zip(tr['directory'])
    print('status', lock['status'], lock['sections'])
    print('zip', ver)
    return 0 if lock['status'] == 'PASS' and ver['passed'] else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('params').set_defaults(func=cmd_params)
    sub.add_parser('reference').set_defaults(func=cmd_reference)
    sub.add_parser('results').set_defaults(func=cmd_results)
    sub.add_parser('depmap').set_defaults(func=cmd_depmap)
    sub.add_parser('issues').set_defaults(func=cmd_issues)
    sub.add_parser('tests').set_defaults(func=cmd_tests)
    sub.add_parser('finalize').set_defaults(func=cmd_finalize)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
