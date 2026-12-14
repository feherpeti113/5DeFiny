"""TASK-MATH-20 – Szimultán öttengelyes trajektória (korlátos modellintegráció): evidence.

Commands (write into ``headless_results/task_math_20/``):

  state      G0: HEAD / tags, active imports, the 52 CHECKPOINT-03 exclusions and the
             instruction files, the hash binding of the M16B / M17 / M18 / M19 worktree
             evidence (incl. the M19 manifest_final), the M18 regression record, staged
             paths -> state_pre.txt
  manifest   sha256 of scripts/*.py, tests/*.py, active source *.py, config *.json and
             the diff against the M19 manifest_final -> manifest_<label>.txt
  audit      G0: real APIs and certificate scopes (machine pairs, excluded pairs,
             unchecked components, workpiece scope), frames / datums of config-v1.2,
             body z ranges, time-law inputs, the M19 torus baseline and its blockers,
             M19 interface findings, reused modules vs HEAD -> audit.json
  evidence   G2: horizontal multilayer fixture from the bed vs the planar references,
             supported sloped patch (declared prior), simultaneous travel, ridge plan,
             negative cases, M19 torus replay, capability matrix -> evidence.json
  coverage   G3: parse the single final regression log -> regression_summary.json
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_20'
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
ACTIVE = ROOT / 'versions' / f'v{VERSION}' / 'source'
CONFIG = ACTIVE.parent / 'config' / 'fiveaxis_machine_geometry_v1_2.json'
MODELS = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models'

TASK_ID = 'TASK-MATH-20'
TASK_TITLE = 'Szimultán öttengelyes trajektória'
TASK_STATUS = ('Kész (G0–G3; NONPLANAR_MOTION_BRIDGE_V1 opt-in, korlátos integráció; '
               'szimultán lerakás / időtörvény / élő bekötés PLANNED / UNRESOLVED)')
PREREQUISITES = tuple(f'TASK-MATH-{number:02d}' for number in range(1, 20)) + (
    'TASK-MATH-11B', 'TASK-MATH-16B')

BASE = 'a964bdf53374491d0c3baadadefc3285d404700e'
TAG = 'math-01-16'
TAG_OBJECT = '2eb9d1e467a532062b9fd967bcd29e7b4a0af68b'
EXCLUSIONS = ROOT / 'headless_results' / 'task_checkpoint_03' / 'exclusions_manifest.txt'
M19_FINAL_MANIFEST = ROOT / 'headless_results' / 'task_math_19' / 'manifest_final.txt'
BOUND_EVIDENCE = {
    'versions/v2.0.12/source/core/machine/collision.py':
        'e5415b8d095730db26a2c19cb38325cdfbe83084f6a3f43a3ac0bcfcc196e479',
    'versions/v2.0.12/source/core/machine/path_point_evaluator.py':
        '48c4cbcea3fd212ecaefcf8879fdd80540dd9bc53682d5c7066566b67f3f5455',
    'tests/test_evaluator_hygiene.py':
        '18a68e5864638adc7eb761a014d7a4f000c14e0c67dc8835a5ceec36557e81d6',
    'scripts/task_math_16b.py':
        '44ea1c2a597da16708ebe3d7f6dcb430282c4505a273a1151ab7bfb9a5567683',
    'versions/v2.0.12/source/core/learning/global_route.py':
        'cad5aa56385688de6c3146422e039351baed97ed8210b8187a6fc207d2d912da',
    'tests/test_global_route.py':
        '2687a1d1df8ceaf05374227f96bf2a6dcbe97c28dc68cedb4cad970e52762d84',
    'scripts/task_math_17.py':
        'c2197554e4e2fce9b494286fb326878b0e027ece5f026e250183f727b4f1d86f',
    'versions/v2.0.12/source/core/slicing/nonplanar_layers.py':
        '4da6471709ded39c522a67cc6b60d38c2a8acc96acd0f48b2102d756957f08c7',
    'tests/test_nonplanar_layers.py':
        '3cd779e7344d63d6d284057f45d5621244e1d97522ffcf8274529fb0a5cbcdde',
    'scripts/task_math_18.py':
        '960b2253f1b75eee82a7647a1cc5f3660ca9843abe5d404b11ae7f108fc9b739',
    'headless_results/task_math_18/regression_summary.json':
        '24fadc167569c6a6320f2c28644d958aa0502257d24c1bc53ecec59af8be7a09',
    'versions/v2.0.12/source/core/slicing/nonplanar_deposition.py':
        'a7d41eeeb253c9b29d20fbe1e0515705c491eb536f1e23894ca7d2e0034efa4c',
    'tests/test_nonplanar_deposition.py':
        'b4e17510eb08bcf3c2fef9b9d6028bb29688dcdb29aa931175bda132354d76e9',
    'scripts/task_math_19.py':
        'fcbc4ed6b006e77be305416ebf31f762b98309fcb25878674938004ed7f965d5',
    'headless_results/task_math_19/evidence.json':
        'f71647f0bad94cb79dbddc995b31eee394575ce3a0d0bd88172b5b623833d71d',
    'headless_results/task_math_19/tests.log':
        'c661b58b7dbf2dd8aaae3923bc92ac2ddb5dfc2f6a935d902fb97b89b9a5059e',
    'headless_results/task_math_19/manifest_final.txt':
        'e056f5085a8fab3dc764cc097a2f2b6e4f95a1ddcb428e4187d3e78f20a239e0',
}
MATH_TEST_FILES = {
    'M01': 'test_planar_layer_height.py', 'M02': 'test_planar_contour_topology.py',
    'M03': 'test_model_identity.py', 'M04': 'test_slice_cache_identity.py',
    'M05': 'test_planar_infill.py', 'M06': 'test_extrusion_math.py',
    'M07': 'test_seam_selection.py', 'M08': 'test_triangle_index.py',
    'M09': 'test_point_grid.py', 'M10': 'test_perimeter_offset.py',
    'M11': 'test_layer_alignment.py', 'M11B': 'test_geometry_preserving_alignment.py',
    'M12': 'test_adaptive_integration.py', 'M13': 'test_path_subdivision.py',
    'M14': 'test_kinematic_jacobian.py', 'M15': 'test_orientation_interpolation.py',
    'M16': 'test_material_candidate_index.py', 'M16B': 'test_evaluator_hygiene.py',
    'M17': 'test_global_route.py', 'M18': 'test_nonplanar_layers.py',
    'M19': 'test_nonplanar_deposition.py', 'M20': 'test_nonplanar_motion.py'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout.rstrip('\n')


def head_sha(rel):
    blob = subprocess.run(['git', 'show', f'HEAD:{rel}'], cwd=ROOT, capture_output=True,
                          check=True).stdout
    return hashlib.sha256(blob).hexdigest()


def write_text(name, text):
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / name
    target.write_text(text, encoding='utf-8')
    print(target)
    return target


def write_json(name, data):
    return write_text(name, json.dumps(data, indent=1, default=str) + '\n')


# --- G0 ----------------------------------------------------------------------------------------
def state():
    lines = [f'{TASK_ID} G0 {time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}',
             f'VERSION {VERSION}', f'HEAD {git("rev-parse", "HEAD")}',
             f'branch {git("rev-parse", "--abbrev-ref", "HEAD")}']
    tag_obj, tag_target = git('rev-parse', TAG), git('rev-parse', f'{TAG}^{{commit}}')
    lines.append(f'{TAG} type={git("cat-file", "-t", TAG)} object={tag_obj} target={tag_target}')
    lines.append('CHECK HEAD == BASE == tag target: '
                 + ('OK' if git('rev-parse', 'HEAD') == BASE == tag_target
                    and tag_obj == TAG_OBJECT else 'MISMATCH'))
    lines.append(f'math-01-06 -> {git("rev-parse", "math-01-06^{commit}")}; math-01-08 -> '
                 f'{git("rev-parse", "math-01-08^{commit}")}')
    sys.path.insert(0, str(ACTIVE))
    import importlib
    for module in ('core.machine.motion_5d', 'core.machine.motion_5d_bound',
                   'core.machine.motion_bound', 'core.machine.kinematics',
                   'core.machine.machine_profiles', 'core.machine.collision',
                   'core.machine.path_point_evaluator', 'core.machine.kinematic_jacobian',
                   'core.machine.orientation_interpolation', 'core.learning.evolve_path',
                   'core.learning.evolve_layer_travel', 'core.slicing.deposition_path',
                   'core.slicing.deposition_process', 'core.slicing.deposition_geometry',
                   'core.slicing.nonplanar_layers', 'core.slicing.nonplanar_deposition',
                   'core.slicing.nonplanar_motion'):
        path = Path(importlib.import_module(module).__file__).resolve()
        lines.append(f'import {module} -> {path.relative_to(ROOT)}')
    lines.append('--- M16B / M17 / M18 / M19 hash-bound worktree evidence (uncommitted)')
    for rel, expected in BOUND_EVIDENCE.items():
        actual = sha(ROOT / rel)
        lines.append(f'{"OK " if actual == expected else "DIFF"} {actual}  {rel}')
    summary = json.loads((ROOT / 'headless_results/task_math_18/regression_summary.json')
                         .read_text(encoding='utf-8'))
    suites = {k: v for k, v in summary['suites'].items() if 'ran' in v}
    lines.append('M18 major regression (historical; M20 runs its own final one): '
                 + ', '.join(f'{k} {v["ran"]} {v["result"]}' for k, v in suites.items()))
    bad = []
    rows = EXCLUSIONS.read_text(encoding='utf-8').splitlines()
    for row in rows:
        digest, rel = row.split('  ', 1)
        if not (ROOT / rel).is_file() or sha(ROOT / rel) != digest:
            bad.append(rel)
    lines.append(f'exclusions {len(rows) - len(bad)}/{len(rows)} hash OK')
    extra = [f'TASK-MATH-{n}_Codex.md' for n in (17, 18, 19, 20)]
    lines.append('instruction files outside the CHECKPOINT-03 manifest (exclude, never stage): '
                 + ', '.join(f'{name} {sha(ROOT / name)[:16]}…' if (ROOT / name).is_file()
                             else f'{name} absent' for name in extra))
    for rel in ('docs/reports/TASK-MATH-20_REPORT.md', 'scripts/task_math_20.py'):
        lines.append(f'scaffold {rel}: HEAD {head_sha(rel)[:16]}…')
    lines.append(f'staged paths: {len(git("diff", "--cached", "--name-only").splitlines())}')
    lines.append('--- git status --short')
    lines.append(git('status', '--short'))
    write_text('state_pre.txt', '\n'.join(lines) + '\n')


def manifest(label):
    paths = sorted([*ROOT.glob('scripts/*.py'), *ROOT.glob('tests/*.py'),
                    *[p for p in ACTIVE.rglob('*.py') if '__pycache__' not in p.parts],
                    *(ACTIVE.parent / 'config').glob('*.json')])
    rows = {str(p.relative_to(ROOT)): sha(p) for p in paths}
    base = dict(reversed(line.split('  ', 1)) for line in
                M19_FINAL_MANIFEST.read_text(encoding='utf-8').splitlines()
                if not line.startswith('#'))
    added = sorted(set(rows) - set(base))
    removed = sorted(set(base) - set(rows))
    changed = sorted(k for k in set(rows) & set(base) if rows[k] != base[k])
    text = ''.join(f'{digest}  {rel}\n' for rel, digest in rows.items())
    text += (f'# vs M19 manifest_final ({sha(M19_FINAL_MANIFEST)[:16]}…): '
             f'added {added} removed {removed} changed {changed}\n')
    write_text(f'manifest_{label}.txt', text)
    print(len(paths), 'files; added', added, 'removed', removed, 'changed', changed)


REUSED = ('core/machine/motion_5d.py', 'core/machine/motion_5d_bound.py',
          'core/machine/motion_bound.py', 'core/machine/motion_transition.py',
          'core/machine/kinematics.py', 'core/machine/machine_profiles.py',
          'core/machine/machine_geometry.py', 'core/machine/boundary_search.py',
          'core/machine/collision.py', 'core/machine/path_point_evaluator.py',
          'core/machine/kinematic_jacobian.py', 'core/machine/orientation_interpolation.py',
          'core/learning/evolve_path.py', 'core/learning/evolve_layer_travel.py',
          'core/slicing/deposition_path.py', 'core/slicing/deposition_process.py',
          'core/slicing/deposition_geometry.py', 'core/slicing/extrusion_math.py',
          'core/slicing/nonplanar_layers.py', 'core/slicing/nonplanar_deposition.py',
          'core/mesh_identity.py', 'core/slicer.py')


def importers(module):
    found = []
    for path in sorted((ACTIVE / 'core').rglob('*.py')):
        if path.name.startswith('test_') or path.stem == module:
            continue
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ''] + [a.name for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            if any(n == module or n.endswith('.' + module) for n in names):
                found.append(str(path.relative_to(ACTIVE)))
                break
    return found


def audit(profile_name=None):
    from collections import Counter
    rel = {f: f'versions/v{VERSION}/source/{f}' for f in REUSED}
    reused = {}
    for f, r in rel.items():
        now = sha(ROOT / r)
        tracked = subprocess.run(['git', 'cat-file', '-e', f'HEAD:{r}'], cwd=ROOT,
                                 capture_output=True).returncode == 0
        head = head_sha(r) if tracked else None
        reused[f] = {'head': head, 'now': now,
                     'state': ('UNCHANGED_VS_HEAD' if head == now else
                               'HASH_BOUND' if BOUND_EVIDENCE.get(r) == now else 'CHANGED')}
    sys.path.insert(0, str(ACTIVE))
    import numpy as np
    from core.machine import motion_5d as m5
    from core.learning import evolve_path as ep
    from core.slicing import deposition_geometry as dg
    eng = m5.engine_for(profile_name)
    level = (210.0, 210.0, 20.0, 20.0, 20.0)
    ev = eng.evaluate(eng.segment(level, (220.0, 215.0, 20.0, 20.0, 20.0)))
    bodies = eng.bodies_at(level)
    cfg = json.loads(CONFIG.read_text(encoding='utf-8'))
    speed_keys = sorted({k for k in json.dumps(cfg).replace('"', ' ').split()
                         if re.search(r'veloc|accel|jerk|feed|speed', k, re.I)})
    st = eng.bed.forward_kinematics(np.array([20.0, 20.0, 20.0]))
    m19 = json.loads((ROOT / 'headless_results/task_math_19/evidence.json')
                     .read_text(encoding='utf-8'))['real_stl_torus']
    blockers = Counter()
    for layer, row in m19['per_layer'].items():
        for key, n in row.items():
            for reason in (key.split(':', 1)[1].split(',') if ':' in key else []):
                if reason:
                    blockers[reason.split(':', 1)[-1] if reason.count(':') else reason] += n
    data = {
        'reused_modules': reused,
        'all_reused_unchanged_or_bound': all(r['state'] != 'CHANGED' for r in reused.values()),
        'config_v1_2_sha256': sha(CONFIG), 'engine_api_check': ep.api_check(eng)['status'],
        'machine_identity': {'profile': eng.profile.name, **eng.identity},
        'live_importers': {'M20 nonplanar_motion': importers('nonplanar_motion'),
                           'M19 nonplanar_deposition': importers('nonplanar_deposition')},
        'frames_and_datums': {
            'actuator_limits_mm': [eng.lower, eng.upper], 'workspace_x': list(eng.ws_x),
            'workspace_y': list(eng.ws_y), 'max_tilt_deg': float(eng.bed.max_tilt),
            'nozzle_tip_model_z_mm': ep.nozzle_tip_model_z(eng),
            'level_plate_reference_point_at_Z20': [float(v) for v in st.reference_point_world],
            'level_datum': 'Z = 20 puts the level plate top at the tip; +7 = -13 + 20',
            'placement': 'plate = model - (bbox XY centre, z_min): translation only',
            'q': 'X, Y, Z1, Z2, Z3 mm; Z down-positive'},
        'body_z_ranges_model_frame_at_level': {
            cid: [float(c[..., 2].min()), float(c[..., 2].max()), eng.kind.get(cid)]
            for cid, c in sorted(bodies.items())},
        'machine_certificate_scope': {
            'groups': list(m5.GROUPS), 'certificates': list(m5.CERTIFICATES),
            'excluded_pairs_sample': ev.excluded_pairs,
            'unchecked_components_sample': ev.unchecked_components,
            'rules': list(m5.RULES), 'method': ev.method['method'],
            'note': 'machine bodies only; no deposited material in Motion5DEngine'},
        'workpiece_certificate_scope': {
            'WorkpieceModel': dg.WORKPIECE_GEOMETRY_VERSION + ': head components vs PRIOR '
                'beads; sweep AABB proof only for stationary / translating plates; '
                'sampling never certifies; the pending bead is never checked',
            'TIP_PLANE_SEPARATION_V1': 'new in M20: stationary / translating plate, material '
                'strictly below the tip plane, head components + beam above it',
            'not_covered': 'rotating plate with material; material vs frame / carriages / '
                           'telescopes / plate',
            'contact_whitelist': 'none for workpiece pairs; the machine registry excludes the '
                                 'planned nozzle-plate contact only'},
        'interpolation': {'used': m5.JOINT_LINEAR_5D, 'pose_linear': 'not used (comparison '
                          'rule of 02.7.6B); a certificate for one rule never covers another'},
        'time_law_inputs': {'speed_keys_in_config': speed_keys,
                            'status': 'TIME_LAW_UNRESOLVED (no velocity / acceleration / jerk '
                                      '/ feed limits in the profile; none invented)'},
        'm19_torus_baseline': {'by_status': m19['summary']['by_status'],
                               'knot_transitions_blocked':
                                   m19['summary']['knot_transitions_blocked'],
                               'plan_status': m19['summary']['plan_status'],
                               'content_sha256': m19['content_sha256'],
                               'blocker_reason_counts': dict(blockers)},
        'm19_findings': {
            'F1': 'declared prior geometry is not in the M19 records (ids only); M20 rebuilds '
                  'it from the M19 identity with M19 functions (exact hex floats) - no change',
            'F2': 'the M19 prism is rectangular for support / collision while ROUNDED changes '
                  'the volume only; M20 accepts RECTANGULAR_V1 models only',
            'F3': 'the M19 joint-overlap exemption is a material-model approximation, never a '
                  'head-contact permission; M20 uses no workpiece contact whitelist',
            'F4': 'M19 TRAVEL placeholders join consecutive path TCPs regardless of acceptance; '
                  'M20 supersedes them with validated E = 0 travels between executed states',
            'F5': 'two numeric margins: 1e-9 mm (M19 / PATH-BRIDGE process) and 1e-7 mm '
                  '(workpiece geometry); neither is a technological tolerance',
            'F6': 'the M19 region is 2.5D (section x slab), not STL-solid containment',
            'F7': 'the M19 tip check is the TCP point only; head bodies are checked in M20 '
                  '(an M19-accepted bead can be rejected here)',
            'blocking_defects': 'none - no M19 / PATH-BRIDGE source change'},
    }
    write_json('audit.json', data)
    print(json.dumps({k: data[k] for k in ('all_reused_unchanged_or_bound', 'engine_api_check',
                                          'live_importers', 'time_law_inputs',
                                          'm19_torus_baseline')}, indent=1))


# --- G2 evidence ------------------------------------------------------------------------------
def evidence(profile_name=None):
    from functools import partial
    import math
    import resource
    from collections import Counter
    sys.path.insert(0, str(ACTIVE))
    import numpy as np
    import trimesh
    from core.mesh_io import load_stl
    from core.machine import motion_5d as m5
    from core.learning import evolve_layer_travel as tr
    from core.slicing import deposition_geometry as dg
    from core.slicing import deposition_path as dpath
    from core.slicing import deposition_process as dp
    from core.slicing import nonplanar_deposition as npd
    from core.slicing import nonplanar_layers as m18
    from core.slicing import nonplanar_motion as nmb
    from core.slicing import reference_plane_slicing as rps

    W = 0.4
    a_fil = math.pi * (1.75 / 2.0) ** 2
    eng = m5.engine_for(profile_name)
    machine_profile = eng.profile
    build_sequence = partial(m18.build_sequence, machine_profile=machine_profile)

    def box(size, centre):
        mesh = trimesh.creation.box(size)
        mesh.apply_translation(centre)
        return rps.prepare_mesh(mesh)

    def params(h, c=0.05):
        return dp.ProcessParams(nozzle_diameter_mm=0.4, extrusion_width_mm=W,
                                layer_height_mm=h, filament_diameter_mm=1.75,
                                tip_clearance_mm=c)

    def plate_bed(md):
        plate = dpath.build_plate_support(eng)
        off = tr.ModelPlacement.from_mesh(md).offset
        b = np.array(plate.bounds_xy_mm) + np.array([off[0], off[1], off[0], off[1]])
        return dp.FlatSupport(plate.z_mm + off[2], tuple(b), plate.source_id)

    def shift(seq, k, patch):
        s0, s1 = seq.layers[k].offset_mm, seq.layers[k + 1].offset_mm
        sec = math.sqrt(1 + seq.profile.slopes[patch] ** 2)
        return (s1 - s0) / sec * np.asarray(seq.profile.normal(patch))[:2]

    def brief(op):
        out = {k: op.get(k) for k in ('op', 'path_id', 'layer_index', 'patch', 'status',
                                      'reasons', 'delta_e_mm')}
        if 'mapping' in op and 'q0' in op['mapping']:
            out['q0'], out['q1'] = op['mapping']['q0'], op['mapping']['q1']
            out['position_bound_mm'] = op['mapping']['position_bound_mm']
        if 'q0' in op:
            out['q0'], out['q1'] = op['q0'], op['q1']
        if 'machine' in op:
            out['machine'] = {k: op['machine'][k] for k in ('status', 'certificates',
                                                           'certificate_matches_segment',
                                                           'certified_slack_lb_mm')}
        if 'workpiece' in op:
            out['workpiece'] = {'status': op['workpiece']['status'],
                                'reason': op['workpiece']['reason'],
                                'workpiece_model': op['workpiece']['workpiece_model']['reason'],
                                'tip_plane_prior': op['workpiece']['tip_plane_prior']['status']}
        return out

    data = {'kernel': nmb.KERNEL_VERSION, 'contract': nmb.contract(),
            'module_sha256': sha(ACTIVE / 'core/slicing/nonplanar_motion.py'),
            'engine': {'profile': eng.profile.name, **eng.identity,
                       'engine_sha256': eng.engine_sha256}}

    # 1. horizontal multilayer fixture from the bed
    md = box([40, 40, 2.0], [0, 0, 1.0])
    seq = build_sequence(md, m18.ProfileField.flat(), spacing_mm=0.2)
    bed = plate_bed(md)
    paths = [npd.PathInput('a0', 0, ((-5, 0), (5, 0))),
             npd.PathInput('b0', 0, ((5, 0.4), (-5, 0.4))),
             npd.PathInput('a1', 1, ((-5, 0), (5, 0))),
             npd.PathInput('b1', 1, ((5, 0.4), (-5, 0.4)))]
    model = npd.evaluate_plan(seq, md, params(0.2), paths, bases=[bed])
    t0 = time.perf_counter()
    plan = nmb.bridge_plan(model, seq, md, params(0.2), eng)
    elapsed = time.perf_counter() - t0
    placement = tr.ModelPlacement.from_mesh(md)
    plate = dpath.build_plate_support(eng)
    m19ops = {op['operation_id']: op for op in model.operations if op['op'] == 'EXTRUDE'}
    analytic, refs = [], []
    for op in plan.operations:
        if op['op'] != 'SPAN':
            continue
        m = op['mapping']
        for q, tcp in ((m['q0'], m['tcp_plate_start']), (m['q1'], m['tcp_plate_end'])):
            exp = [210 + tcp[0], 210 + tcp[1]] + [20 + tcp[2]] * 3
            analytic.append(float(np.max(np.abs(np.array(q) - exp))))
        if op['layer_index'] == 0:
            g = m19ops[op['m19_operation_id']]['geometry']
            top = placement.model_to_plate(np.array([g['top_start'], g['top_end']]))
            ref = dp.evaluate_deposition_segment(
                params(0.2), top[0], top[1], (0.0, 0.0, 1.0), plate,
                position_bound_mm=m['position_bound_mm'],
                orientation_bound_deg=m['orientation_error_deg'])
            refs.append({'path': op['path_id'], 'status': ref.status,
                         'volume_ref': ref.volume_mm3, 'volume_m20': op['volume_mm3'],
                         'e_ref': ref.filament_mm, 'e_m20': op['delta_e_mm']})
    data['horizontal_stack'] = {
        'fixture': 'box 40x40x2, flat field, ds 0.2, 2 layers x 2 adjacent lines, bed = '
                   'profile build-plate top face, clearance 0.05',
        'm19_status': model.summary['plan_status'], 'summary': plan.summary,
        'operations': [brief(op) for op in plan.operations],
        'analytic_level_datum_max_abs_mm': max(analytic),
        'analytic_rule': 'X = 210 + x, Y = 210 + y, Z1 = Z2 = Z3 = 20 + z (TCP, plate frame)',
        'path_bridge_reference': refs,
        'analytic_e_total': 4 * W * 0.2 * 10.0 / a_fil,
        'certificates_rechecked': nmb.verify_bridge_plan(plan, eng),
        'bridge_seconds': round(elapsed, 3)}

    # 2. supported sloped patch (declared prior)
    md2 = box([60, 60, 80.0], [0, 0, 40.0])
    seq2 = build_sequence(md2, m18.ProfileField((1.0, 0.0), (0.0, 1.0), (0.0, 0.2)),
                              spacing_mm=0.4)
    k = 150
    dx = shift(seq2, k, 0)[0]
    model2 = npd.evaluate_plan(seq2, md2, params(0.4), [
        npd.PathInput('span', k + 1, ((dx, -5.0), (dx, 5.0)))],
        prior_paths=[npd.PathInput('prior', k, ((0.0, -5.0), (0.0, 5.0)))])
    plan2 = nmb.bridge_plan(model2, seq2, md2, params(0.4), eng)
    span = [op for op in plan2.operations if op['op'] == 'SPAN'][0]
    g = [op for op in model2.operations if op['op'] == 'EXTRUDE'][0]['geometry']
    st = eng.bed.forward_kinematics(np.asarray(span['mapping']['q0'][2:]))
    sec = math.sqrt(1.04)
    data['sloped_patch'] = {
        'fixture': 'box 60x60x80, single patch slope 0.2 (11.31 deg), ds 0.4, layer 151 '
                   '(s ~ 60.6 mm) on a declared prior bead of layer 150',
        'plan_status': plan2.summary['plan_status'], 'committed': plan2.committed,
        'span': brief(span),
        'h_n': {'kernel': g['bead_height_normal_mm'], 'analytic': 0.4 / sec},
        'volume': {'kernel': span['volume_mm3'], 'analytic': W * 0.4 / sec * 10.0},
        'normal': {'kernel': g['normal'], 'analytic': [-0.2 / sec, 0.0, 1 / sec]},
        'fk_tilt_deg': float(st.tilt_deg), 'analytic_tilt_deg': math.degrees(math.atan(0.2)),
        'reachability_note': 'the same tilt is unreachable near the plate (actuator limit): '
                             'the pose is reachable here because the target is ~60 mm high'}

    # 3. simultaneous travel + ridge plan
    seq3 = build_sequence(md2, m18.ProfileField((1.0, 0.0), (-30.0, 0.0, 30.0),
                                                    (-6.0, 0.0, -6.0)), spacing_mm=0.4)
    dl, dr = shift(seq3, k, 0)[0], shift(seq3, k, 1)[0]
    model3 = npd.evaluate_plan(seq3, md2, params(0.4), [
        npd.PathInput('left', k + 1, ((-10 + dl, -5), (-10 + dl, 5))),
        npd.PathInput('right', k + 1, ((10 + dr, -5), (10 + dr, 5))),
        npd.PathInput('cross', k + 1, ((-3, 8), (3, 8)))],
        prior_paths=[npd.PathInput('p-left', k, ((-10, -5), (-10, 5))),
                     npd.PathInput('p-right', k, ((10, -5), (10, 5)))])
    plan3 = nmb.bridge_plan(model3, seq3, md2, params(0.4), eng)
    travel = [op for op in plan3.operations if op['op'] == 'TRAVEL'][0]
    seg, motion, ok = nmb.machine_check(eng, tuple(travel['q0']), tuple(travel['q1']))
    empty = nmb.workpiece_check(eng, dg.WorkpieceModel(), [], seg)
    data['simultaneous_travel'] = {
        'move': {'q0': travel['q0'], 'q1': travel['q1']},
        'machine': {k2: motion[k2] for k2 in ('status', 'certificates', 'flags', 'samples',
                                              'certified_slack_lb_mm', 'excluded_pairs',
                                              'unchecked_components',
                                              'certificate_matches_segment')},
        'workpiece_without_material': {'status': empty['status'], 'reason': empty['reason']},
        'workpiece_with_material (ridge plan)': {'status': travel['workpiece']['status'],
                                                 'reason': travel['workpiece']['reason']},
        'report': nmb.simultaneous_motion_report(eng, travel['q0'], travel['q1'])}
    data['ridge_plan'] = {'summary': plan3.summary,
                          'operations': [brief(op) for op in plan3.operations]}

    # 4. negative cases
    neg = {}
    a, b = (30.0, 200.0, 20.0, 8.0, 14.0), (390.0, 200.0, 8.0, 20.0, 14.0)
    neg['interior_violation'] = {
        'endpoints_feasible': [nmb.machine_check(eng, q, q)[2] for q in (a, b)],
        'move': {k2: nmb.machine_check(eng, a, b)[1][k2] for k2 in
                 ('status', 'reason', 'critical_u', 'critical_pair')}}
    neg['nonfinite_state'] = nmb.machine_check(eng, (1.0, 2.0, 20.0, 20.0, 20.0),
                                               (math.nan, 2.0, 20.0, 20.0, 20.0))[1]['status']
    lowmd = box([30, 30, 4.0], [0, 0, 2.0])
    lowseq = build_sequence(lowmd, m18.ProfileField((1.0, 0.0), (0.0, 1.0), (0.0, 0.2)),
                                spacing_mm=0.2)
    d1 = 10.0 + shift(lowseq, 12, 0)[0]
    d2 = d1 + shift(lowseq, 13, 0)[0]
    lowmodel = npd.evaluate_plan(lowseq, lowmd, params(0.2), [
        npd.PathInput('low', 13, ((d1, -4.0), (d1, 4.0))),
        npd.PathInput('above', 14, ((d2, -4.0), (d2, 4.0)))],
        prior_paths=[npd.PathInput('prior', 12, ((10.0, -4.0), (10.0, 4.0)))])
    lowplan = nmb.bridge_plan(lowmodel, lowseq, lowmd, params(0.2), eng)
    neg['unreachable_and_failed_predecessor'] = {
        'm19': lowmodel.summary['plan_status'],
        'spans': [brief(op) | {'missing_support': op.get('missing_support'),
                               'mapping_failure': op.get('mapping', {}).get('first_failure')}
                  for op in lowplan.operations if op['op'] == 'SPAN']}
    tall = box([40, 40, 30.0], [0, 0, 15.0])
    tseq = build_sequence(tall, m18.ProfileField.flat(), spacing_mm=0.2)
    line = ((-5.0, 0.0), (5.0, 0.0))
    cm = npd.evaluate_plan(tseq, tall, params(0.2, 0.0), [npd.PathInput('c', 0, line)],
                           bases=[plate_bed(tall)])
    neg['zero_clearance_contact'] = brief([op for op in nmb.bridge_plan(
        cm, tseq, tall, params(0.2, 0.0), eng).operations if op['op'] == 'SPAN'][0])
    hm = npd.evaluate_plan(tseq, tall, params(0.2), [npd.PathInput('under', 0, line),
                                                    npd.PathInput('on', 1, line)],
                           bases=[plate_bed(tall)],
                           prior_paths=[npd.PathInput('overhang', 75, line)])
    hplan = nmb.bridge_plan(hm, tseq, tall, params(0.2), eng)
    neg['head_collision_under_declared_overhang'] = {
        'm19_by_status': hm.summary['by_status'],
        'spans': [brief(op) | {'witness': op.get('workpiece', {}).get('workpiece_model', {})
                               .get('witness')}
                  for op in hplan.operations if op['op'] == 'SPAN']}
    codes = {}
    small = npd.evaluate_plan(seq, md, params(0.2), paths[:1], bases=[bed])
    import dataclasses
    tampered = dataclasses.replace(small, operations=json.loads(json.dumps(small.operations)))
    tampered.operations[0]['delta_e_mm'] *= 2
    rounded = npd.evaluate_plan(seq, md, params(0.2), paths[:1], bases=[bed],
                                policy=npd.DepositionPolicy(
                                    cross_section_model='ROUNDED_RECTANGULAR_V1'))
    for name, call in (
            ('stale_m19_operation', lambda: nmb.bridge_plan(tampered, seq, md, params(0.2), eng)),
            ('process_mismatch', lambda: nmb.bridge_plan(small, seq, md, params(0.2, 0.1), eng)),
            ('rounded_cross_section', lambda: nmb.bridge_plan(rounded, seq, md, params(0.2),
                                                              eng)),
            ('scaled_placement', lambda: nmb.bridge_plan(
                small, seq, md, params(0.2), eng, tr.ModelPlacement((0.0, 0.0, 0.0), 2.0))),
            ('operation_budget', lambda: nmb.bridge_plan(
                model, seq, md, params(0.2), eng, policy=nmb.BridgePolicy(max_operations=2))),
            ('segment_budget', lambda: nmb.bridge_plan(
                model, seq, md, params(0.2), eng, policy=nmb.BridgePolicy(
                    limits=dpath.ContinuityLimits(max_segments=2))))):
        try:
            call()
            codes[name] = 'NO_REFUSAL'
        except nmb.BridgeError as exc:
            codes[name] = exc.code
    good = nmb.bridge_plan(small, seq, md, params(0.2), eng)
    first = [op for op in good.operations if op['op'] == 'SPAN'][0]
    first['machine']['certificate']['rule'] = m5.POSE_LINEAR_5D
    good.content_sha256 = nmb._sha({'identity': good.identity, 'operations': good.operations})
    try:
        nmb.verify_bridge_plan(good, eng)
        codes['interpolation_law_mismatch'] = 'NO_REFUSAL'
    except nmb.BridgeError as exc:
        codes['interpolation_law_mismatch'] = exc.code
    neg['refusals'] = codes
    neg['knot_transition'] = [brief(op) for op in plan3.operations
                              if op['op'] == 'KNOT_TRANSITION']
    data['negative_cases'] = neg

    # 5. M19 torus replay
    torus_path = MODELS / 'demo_torus.stl'
    before = sha(torus_path)
    t0 = time.perf_counter()
    tmd = rps.prepare_mesh(load_stl(torus_path))
    dome = m18.ProfileField((1.0, 0.0), (-40.0, -4.0, 4.0, 40.0), (-10.8, 0.0, 0.0, -10.8))
    tseq2 = build_sequence(tmd, dome, spacing_mm=0.4)
    tpaths, _ = npd.section_inset_paths(tseq2, [0, 1, 2, 3], W)
    tbed = dp.FlatSupport(float(tmd.bounds[0, 2]), (-100.0, -100.0, 100.0, 100.0),
                          'model-bed (z_min plane)')
    tmodel = npd.evaluate_plan(tseq2, tmd, params(0.4), tpaths, bases=[tbed])
    t1 = time.perf_counter()
    tplan = nmb.bridge_plan(tmodel, tseq2, tmd, params(0.4), eng)
    t2 = time.perf_counter()
    m19_base = json.loads((ROOT / 'headless_results/task_math_19/evidence.json')
                          .read_text(encoding='utf-8'))['real_stl_torus']
    blocked = Counter()
    diag = Counter()
    for op in tplan.operations:
        if op['op'] == 'SPAN' and op['status'] == nmb.BLOCKED_BY_MODEL:
            blocked[','.join(op['reasons'])] += 1
            d = op['kinematic_diagnostic']
            diag[f"{d['orientation']} tilt {round(d['tilt_deg'] or 0.0, 2)} ends "
                 f"{'/'.join(sorted(set(d['ends'] or [])))}"] += 1
    data['torus_replay'] = {
        'stl_sha256_before': before, 'stl_sha256_after': sha(torus_path),
        'm19_baseline_content_match': tmodel.content_sha256 == m19_base['content_sha256'],
        'm19_summary': {k2: tmodel.summary[k2] for k2 in ('plan_status', 'by_status',
                                                         'knot_transitions_blocked')},
        'summary': tplan.summary, 'blocked_by_model_reasons': dict(blocked),
        'kinematic_diagnostic_of_blocked': dict(diag),
        'accepted_spans': [brief(op) for op in tplan.operations
                           if op['op'] == 'SPAN' and op['status'] == nmb.ACCEPTED],
        'travels': [brief(op) for op in tplan.operations if op['op'] == 'TRAVEL'],
        'certificates_rechecked': nmb.verify_bridge_plan(tplan, eng),
        'timing_s': {'m18_m19_rebuild': round(t1 - t0, 3), 'bridge': round(t2 - t1, 3)},
        'max_rss_mb': round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2 ** 20, 1)}

    # 6. capability matrix (what each piece of evidence supports, nothing more)
    data['capability_matrix'] = {
        'standalone_kernels_M01_M19': 'scoped VERIFIED earlier (unchanged; M20 regression '
                                      'below)',
        'opt_in_adapter_M20': 'VERIFIED (this evidence + 13 tests)',
        'full_multilayer_plan': 'MODEL_AND_MACHINE_ACCEPTED for the horizontal 2-layer '
                                'fixture from the profile bed only; torus PARTIAL',
        'fixed_orientation_deposition': 'ACCEPTED spans (level and 11.31 deg, the latter '
                                        'CONDITIONAL_ON_DECLARED_PRIOR)',
        'simultaneous_travel': 'machine-certified (02.7.6B, 4 certificates); workpiece '
                               'certified only without material, UNRESOLVED with material',
        'simultaneous_deposition': 'UNRESOLVED / PLANNED (no varying-normal extruding span)',
        'continuous_machine_validation': 'VERIFIED per move (machine pairs, excluded pairs '
                                         'and unchecked components listed)',
        'continuous_workpiece_validation': 'stationary / translating plate only',
        'time_law': 'TIME_LAW_UNRESOLVED', 'live_slicer': 'PLANNED (opt-in only)',
        'physical_qualification': 'NOT_QUALIFIED', 'controller': 'NOT_ESTABLISHED'}
    write_json('evidence.json', data)
    print(json.dumps({
        'horizontal': [data['horizontal_stack']['summary']['plan_status'],
                       data['horizontal_stack']['analytic_level_datum_max_abs_mm']],
        'sloped': data['sloped_patch']['plan_status'],
        'simultaneous': {k2: data['simultaneous_travel']['report'][k2] for k2 in
                         ('all_axes_move', 'slope_law_max_deviation',
                          'tcp_chord_max_deviation_mm')},
        'negatives': {k2: v for k2, v in neg['refusals'].items()},
        'torus': {k2: data['torus_replay'][k2] for k2 in
                  ('m19_baseline_content_match', 'blocked_by_model_reasons',
                   'kinematic_diagnostic_of_blocked', 'timing_s')},
        'torus_status': data['torus_replay']['summary']['plan_status']}, indent=1, default=str))


# --- G3 coverage ------------------------------------------------------------------------------
def _test_methods(path):
    tree = ast.parse(Path(path).read_text(encoding='utf-8'))
    out = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            names = [f.name for f in node.body if isinstance(f, ast.FunctionDef)
                     and f.name.startswith('test')]
            if names:
                out[node.name] = len(names)
    return out


def coverage():
    log = (OUT / 'regression.log').read_text(encoding='utf-8', errors='replace')
    suites, current = {}, None
    for line in log.splitlines():
        head = re.match(r'^=== (\w+) ===$', line)
        if head:
            current = head.group(1)
            suites.setdefault(current, {})
            continue
        if current is None:
            continue
        ran = re.match(r'^Ran (\d+) tests? in ([\d.]+)s$', line)
        if ran:
            suites[current].update(ran=int(ran.group(1)), seconds=float(ran.group(2)))
        result = re.match(r'^(OK|FAILED)(.*)$', line)
        if result and 'ran' in suites[current]:
            suites[current]['result'] = (result.group(1) + result.group(2)).strip()
    summary = [line for line in log.splitlines()
               if re.match(r'^(pipeline|machine|learning): ', line)]
    skipped = len(re.findall(r' \.\.\. skipped', log))
    failures = re.findall(r'^(FAIL|ERROR): (\S+) \((\S+)\)', log, re.M)
    wrappers = {}
    for task, name in MATH_TEST_FILES.items():
        classes = _test_methods(ROOT / 'tests' / name)
        wrapper = [c for c in classes if c.startswith('Active')]
        direct = {c: n for c, n in classes.items() if not c.startswith('Active')}
        if wrapper:
            hits = re.findall(r'^(test_active_\w+) \(' + re.escape(name[:-3]) + r'\.'
                              + wrapper[0] + r'\) \.\.\. (\w+)', log, re.M)
            entry = hits[0] if hits else None
        else:
            hits = re.findall(r'^\w+ \(' + re.escape(name[:-3]) + r'\.\w+\) \.\.\. (\w+)',
                              log, re.M)
            entry = ('direct', len(hits), sorted(set(hits)))
        wrappers[task] = {'file': f'tests/{name}',
                          'wrapper_class': wrapper[0] if wrapper else None,
                          'tests_behind_wrapper_or_direct': sum(direct.values()),
                          'per_class': direct, 'log_entry': entry}
    missing = [t for t, row in wrappers.items() if not row['log_entry']
               or row['tests_behind_wrapper_or_direct'] == 0]
    data = {'suites': suites, 'runner_summary': summary, 'skipped': skipped,
            'failures': [list(f) for f in failures], 'math_coverage': wrappers,
            'missing_math_coverage': missing}
    write_json('regression_summary.json', data)
    print(json.dumps({k: v for k, v in data.items() if k != 'math_coverage'}, indent=1))
    for task, row in wrappers.items():
        print(task, row['file'], row['tests_behind_wrapper_or_direct'], row['log_entry'])


def main():
    parser = argparse.ArgumentParser(description=f'{TASK_ID} – {TASK_TITLE}')
    parser.add_argument('command', choices=('state', 'manifest', 'audit', 'evidence',
                                            'coverage'))
    parser.add_argument('--label', default='post')
    parser.add_argument('--profile', help='Profile for the machine-dependent command; default: FIVEAXIS_MACHINE_PROFILE or config-v1.2.')
    args = parser.parse_args()
    if args.command in ('audit', 'evidence'):
        globals()[args.command](args.profile)
        return
    if args.profile is not None:
        parser.error('--profile requires a machine-dependent command.')
    if args.command == 'manifest':
        manifest(args.label)
    else:
        globals()[args.command]()


if __name__ == '__main__':
    main()
