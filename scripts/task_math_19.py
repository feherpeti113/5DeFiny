"""TASK-MATH-19 – Többrétegű anyaglerakás (nemsík rétegeken): scoped evidence.

Commands (write into ``headless_results/task_math_19/``):

  state      G0: HEAD / tags / VERSION, active-source import paths, the 52 CHECKPOINT-03
             exclusions and the instruction files (hash), the hash binding of the separate
             M16B / M17 / M18 worktree evidence, the M18 regression record (635 top-level
             tests) and the staged paths -> state_pre.txt
  manifest   sha256 of every scripts/*.py, tests/*.py, active source *.py and config *.json
             (the TASK-MATH-16/18 manifest scope) and the diff against the frozen M18
             final manifest -> manifest_<label>.txt
  audit      G0: actual consumers / contracts of the deposition stack, frames, layer
             slabs, centreline / top / TCP, units, E, travel, material history, profile
             identity, live importers, reused modules vs HEAD (or their M18 hash binding)
             -> audit.json
  evidence   G2: analytic slab / bead fixtures, two-layer history scenarios, near-knot
             distance counterexample, two-patch knot fixture, refusals and budgets,
             determinism, one real STL (demo_torus) through the opt-in adapter
             -> evidence.json
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_19'
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
ACTIVE = ROOT / 'versions' / f'v{VERSION}' / 'source'
CONFIG = ACTIVE.parent / 'config' / 'fiveaxis_machine_geometry_v1_2.json'
MODELS = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models'

TASK_ID = 'TASK-MATH-19'
TASK_TITLE = 'Többrétegű anyaglerakás'
TASK_STATUS = ('Kész (G0–G3; NONPLANAR_DEPOSITION_V1 opt-in modellszintű lerakás, '
               'élő bekötés / mozgás PLANNED)')
PREREQUISITES = tuple(f'TASK-MATH-{number:02d}' for number in range(1, 19)) + (
    'TASK-MATH-11B', 'TASK-MATH-16B')

BASE = 'a964bdf53374491d0c3baadadefc3285d404700e'
TAG = 'math-01-16'
TAG_OBJECT = '2eb9d1e467a532062b9fd967bcd29e7b4a0af68b'
EXCLUSIONS = ROOT / 'headless_results' / 'task_checkpoint_03' / 'exclusions_manifest.txt'
M18_FINAL_MANIFEST = ROOT / 'headless_results' / 'task_math_18' / 'manifest_final.txt'
# Separate, uncommitted M16B / M17 / M18 worktree evidence (hashes from their reports).
BOUND_EVIDENCE = {
    'versions/v2.0.12/source/core/machine/collision.py':
        'e5415b8d095730db26a2c19cb38325cdfbe83084f6a3f43a3ac0bcfcc196e479',
    'versions/v2.0.12/source/core/machine/path_point_evaluator.py':
        '48c4cbcea3fd212ecaefcf8879fdd80540dd9bc53682d5c7066566b67f3f5455',
    'tests/test_evaluator_hygiene.py':
        '18a68e5864638adc7eb761a014d7a4f000c14e0c67dc8835a5ceec36557e81d6',
    'scripts/task_math_16b.py':
        '44ea1c2a597da16708ebe3d7f6dcb430282c4505a273a1151ab7bfb9a5567683',
    'headless_results/task_math_16b/tests.log':
        '62d95be9ab458bc5cc7304983b897bb2315e386b4d3acb289d8d62d66194c7ba',
    'versions/v2.0.12/source/core/learning/global_route.py':
        'cad5aa56385688de6c3146422e039351baed97ed8210b8187a6fc207d2d912da',
    'tests/test_global_route.py':
        '2687a1d1df8ceaf05374227f96bf2a6dcbe97c28dc68cedb4cad970e52762d84',
    'scripts/task_math_17.py':
        'c2197554e4e2fce9b494286fb326878b0e027ece5f026e250183f727b4f1d86f',
    'headless_results/task_math_17/tests.log':
        '3b0bec77e914911e193d5199e128322b936480a75d4119fffea99a6176eec19d',
    'versions/v2.0.12/source/core/slicing/nonplanar_layers.py':
        '4da6471709ded39c522a67cc6b60d38c2a8acc96acd0f48b2102d756957f08c7',
    'tests/test_nonplanar_layers.py':
        '3cd779e7344d63d6d284057f45d5621244e1d97522ffcf8274529fb0a5cbcdde',
    'scripts/task_math_18.py':
        '960b2253f1b75eee82a7647a1cc5f3660ca9843abe5d404b11ae7f108fc9b739',
    'headless_results/task_math_18/tests.log':
        '8f02cb71464d300f4daed789950e147e433d5a5937f1f51dea8dd9348fa6f217',
    'headless_results/task_math_18/evidence.json':
        '424ae2ded32063ef12ecb8642056f430186e6103fcf4486bdb5d4d98cbe2a25b',
    'headless_results/task_math_18/regression.log':
        '5d0cac54fd58ac9f06d1eb0a1a0f82682ee0a65ffe2e0f3f9008540dfa9d4e63',
    'headless_results/task_math_18/regression_summary.json':
        '24fadc167569c6a6320f2c28644d958aa0502257d24c1bc53ecec59af8be7a09',
    'headless_results/task_math_18/manifest_final.txt':
        '4a816c2c9e9dd864eb2441ed4bac9f5f7319921e7892127b4a1c7ff11ac18f37',
}
NEW_FILES = ('versions/v2.0.12/source/core/slicing/nonplanar_deposition.py',
             'tests/test_nonplanar_deposition.py', 'scripts/task_math_19.py')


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
    m6 = git('rev-parse', 'math-01-06^{commit}')
    lines.append(f'math-01-06 -> {m6} (VERSIONED M01–06, unchanged)')
    sys.path.insert(0, str(ACTIVE))
    import importlib
    for module in ('core.slicer', 'core.mesh_identity', 'core.machine.collision',
                   'core.slicing.deposition_process', 'core.slicing.deposition_geometry',
                   'core.slicing.deposition_path', 'core.slicing.extrusion_math',
                   'core.slicing.nonplanar_layers', 'core.slicing.perimeter_offset',
                   'core.machine.orientation_interpolation', 'core.slicing.nonplanar_deposition'):
        path = Path(importlib.import_module(module).__file__).resolve()
        lines.append(f'import {module} -> {path.relative_to(ROOT)}')
    lines.append('--- M16B / M17 / M18 hash-bound worktree evidence (separate, uncommitted)')
    for rel, expected in BOUND_EVIDENCE.items():
        actual = sha(ROOT / rel)
        lines.append(f'{"OK " if actual == expected else "DIFF"} {actual}  {rel}')
    summary = json.loads((ROOT / 'headless_results/task_math_18/regression_summary.json')
                         .read_text(encoding='utf-8'))
    suites = {k: v for k, v in summary['suites'].items() if 'ran' in v}
    lines.append('M18 major regression (reused for unchanged dependencies only): '
                 + ', '.join(f'{k} {v["ran"]} {v["result"]}' for k, v in suites.items())
                 + f'; total {sum(v["ran"] for v in suites.values())}; skipped '
                 f'{summary["skipped"]}; failures {len(summary["failures"])}')
    bad = []
    rows = EXCLUSIONS.read_text(encoding='utf-8').splitlines()
    for row in rows:
        digest, rel = row.split('  ', 1)
        if not (ROOT / rel).is_file() or sha(ROOT / rel) != digest:
            bad.append(rel)
    lines.append(f'exclusions {len(rows) - len(bad)}/{len(rows)} hash OK')
    extra = ['TASK-MATH-17_Codex.md', 'TASK-MATH-18_Codex.md', 'TASK-MATH-19_Codex.md']
    lines.append('instruction files outside the CHECKPOINT-03 manifest (exclude, never stage): '
                 + ', '.join(f'{name} {sha(ROOT / name)[:16]}…' if (ROOT / name).is_file()
                             else f'{name} absent' for name in extra))
    for rel in ('docs/reports/TASK-MATH-19_REPORT.md', 'scripts/task_math_19.py'):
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
                M18_FINAL_MANIFEST.read_text(encoding='utf-8').splitlines())
    added = sorted(set(rows) - set(base))
    removed = sorted(set(base) - set(rows))
    changed = sorted(k for k in set(rows) & set(base) if rows[k] != base[k])
    text = ''.join(f'{digest}  {rel}\n' for rel, digest in rows.items())
    text += (f'# vs M18 manifest_final ({sha(M18_FINAL_MANIFEST)[:16]}…): '
             f'added {added} removed {removed} changed {changed}\n')
    write_text(f'manifest_{label}.txt', text)
    print(len(paths), 'files; added', added, 'removed', removed, 'changed', changed)


# --- G0 audit ---------------------------------------------------------------------------------
REUSED = ('core/slicer.py', 'core/mesh_identity.py', 'core/machine/collision.py',
          'core/machine/boundary_search.py', 'core/slicing/deposition_process.py',
          'core/slicing/deposition_geometry.py', 'core/slicing/deposition_path.py',
          'core/slicing/extrusion_math.py', 'core/slicing/reference_plane_slicing.py',
          'core/slicing/perimeter_offset.py', 'core/slicing/planar_infill.py',
          'core/slicing/planar_contours.py', 'core/slicing/adaptive_integration.py',
          'core/slicing/path_subdivision.py', 'core/machine/orientation_interpolation.py',
          'core/machine/kinematic_jacobian.py', 'core/machine/motion_5d.py',
          'core/machine/motion_5d_bound.py', 'core/slicing/path_post.py')
KERNELS = {'M12': 'adaptive_integration', 'M13': 'path_subdivision',
           'M14': 'kinematic_jacobian', 'M15': 'orientation_interpolation',
           'M17': 'global_route', 'M18': 'nonplanar_layers', 'M19': 'nonplanar_deposition'}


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


def audit():
    rel = {f: f'versions/v{VERSION}/source/{f}' for f in REUSED}
    reused = {}
    for f, r in rel.items():
        now = sha(ROOT / r)
        bound = BOUND_EVIDENCE.get(r)
        reused[f] = {'head': head_sha(r), 'now': now,
                     'state': ('UNCHANGED_VS_HEAD' if head_sha(r) == now else
                               'M16B_HASH_BOUND' if bound == now else 'CHANGED')}
    m18_rel = 'versions/v2.0.12/source/core/slicing/nonplanar_layers.py'
    sys.path.insert(0, str(ACTIVE))
    from core.machine import machine_profiles
    new = ACTIVE / 'core' / 'slicing' / 'nonplanar_deposition.py'
    tree = ast.parse(new.read_text(encoding='utf-8'))
    uses = sorted({(node.module or '') + ':' + ','.join(a.name for a in node.names)
                   for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)})
    profile = machine_profiles.__name__
    data = {
        'reused_modules': reused,
        'all_reused_unchanged_or_bound': all(r['state'] != 'CHANGED' for r in reused.values()),
        'm18_module_bound': sha(ROOT / m18_rel) == BOUND_EVIDENCE[m18_rel],
        'config_v1_2_sha256': sha(CONFIG),
        'machine_profile': f'NOT CONSUMED by M19 (no engine, no motion); profile module '
                           f'{profile} and config-v1.2 unchanged',
        'live_importers': {k: importers(m) for k, m in KERNELS.items()},
        'nonplanar_deposition_imports': uses,
        'consumers_and_contracts': {
            'deposition_path.build_deposition_path (PATH-BRIDGE)': 'consumes a complete VIS-03 '
                'LayerSequence + Motion5DEngine + ModelPlacement; ONE layer.plane_normal per '
                'layer; contour points = bead TOP in the plate frame; TCP = top + '
                'tip_clearance_mm * normal; travel JOINT_LINEAR_5D, E = 0. Planar-only: an '
                'M18 layer has one normal PER PATCH, so it is NOT fed to this API.',
            'deposition_process.evaluate_deposition_segment': 'FlatSupport (horizontal '
                'rectangle) only; any normal != (0, 0, 1) -> DIRECTIONAL_SUPPORT_UNPROVEN; '
                'V = w * mean_height * L (RECTANGULAR_BEAD_V1), E = V / A_filament (mm '
                'feedstock). Reused: ProcessParams validation, FlatSupport, NUMERIC_MARGIN_MM; '
                'flat-layer reference for the planar reduction.',
            'deposition_geometry': 'BeadSegment = straight rectangular prism below the top '
                'centreline along any unit normal (box()); WorkpieceModel = prior-bead index + '
                'machine head bodies (needs the engine). Reused: BeadSegment / Box; the head '
                'check is machine scope (M20).',
            'collision.MaterialSpatialIndex (M16 reference)': 'append-only AABB hash, query '
                'expands one cell (no miss); M16B contract: append-only lists are valid, '
                'any other edit needs reset_material_cache (CollisionWorld only). M19 only '
                'appends to its own index; no CollisionWorld cache is used.',
            'extrusion_math (M06)': 'CrossSection(model, w, h, d): A, V = A * L, '
                'dE = V / A_filament; RECTANGULAR_V1 default, ROUNDED opt-in (0 < h <= w).',
            'nonplanar_layers (M18)': 'SECTION_BOUNDARY = boundary of the section region on '
                'the mid-slab reference surface, NOT a printable perimeter; per-segment patch '
                'normal; M01 vertical slab schedule; TCP / top / width NOT DEFINED.',
            'perimeter_offset (M10)': 'XY inset of planar rings (Fraction kernel); on a sloped '
                'surface an XY inset is not a surface-distance inset; used only as a '
                'conservative path generator (XY projection is 1-Lipschitz).',
            'M11B': 'GEOMETRY_PRESERVING_V1: no layer / model translation to improve support; '
                    'M19 never moves layers or paths.',
            'M12 / M13 / M14 / M15': 'M12 not needed (constant integrand on every piece); '
                'M13 not used (paths are polylines, smooth fields come from M18); M14 not '
                'used (point Jacobian is no interval bound); M15 angular_distance only as the '
                'knot-jump diagnostic.',
            'M17': 'opt-in route; not used or changed (no clearance choice for travel).'},
        'frames_units': {'model': 'mesh mm, +Z up (M18, STL unchanged)',
                         'plate': 'PATH-BRIDGE ModelPlacement = translation only (normals '
                                  'unchanged); not applied by M19',
                         'world / q': 'profile world +Z down, actuators (M20 / machine)',
                         'units': 'mm, mm2, mm3, E = mm filament (feedstock length)'},
        'quantities': {
            'slab thickness h_k': 'vertical, in s = z - phi: b_(k+1) - b_k (M01)',
            'centre spacing': 's_(k+1) - s_k = (h_k + h_(k+1)) / 2 (differs at a partial slab)',
            'plane-normal thickness': 'h_k / sqrt(1 + m_j^2) inside one patch only',
            'nearest-surface distance': 'M18 distance_to_surface (exact); differs near knots',
            'material support': 'separate chronological coverage test (FULL_BOTTOM_FACE_COVER_V1)'},
        'deferred': ['surface-metric perimeter / infill', 'narrow islands', 'general (non-'
                     'profile) curved fields', 'smooth-surface approximation claims for beads',
                     'continuous knot transitions', 'machine motion / reachability / head '
                     'collision (M20)', 'live wiring, EXTRUSION-SYNC-01, PATH-REVALIDATE-01'],
    }
    write_json('audit.json', data)
    print(json.dumps({k: data[k] for k in ('all_reused_unchanged_or_bound', 'm18_module_bound',
                                          'live_importers', 'nonplanar_deposition_imports')},
                     indent=1))


# --- G2 evidence ------------------------------------------------------------------------------
def evidence(profile_name=None):
    from functools import partial
    import math
    import resource
    sys.path.insert(0, str(ACTIVE))
    import numpy as np
    import trimesh
    from core.mesh_io import load_stl
    from core.machine import machine_profiles as mp
    from core.slicing import deposition_process as dp
    from core.slicing import nonplanar_deposition as npd
    from core.slicing import nonplanar_layers as m18
    from core.slicing import reference_plane_slicing as rps

    machine_profile = mp.load_active_profile(profile_name)
    build_sequence = partial(m18.build_sequence, machine_profile=machine_profile)

    W, FIL = 0.4, 1.75
    a_fil = math.pi * (FIL / 2.0) ** 2

    def box(size, centre):
        mesh = trimesh.creation.box(size)
        mesh.apply_translation(centre)
        return rps.prepare_mesh(mesh)

    def params(height, clearance=0.0):
        return dp.ProcessParams(nozzle_diameter_mm=0.4, extrusion_width_mm=W,
                                layer_height_mm=height, filament_diameter_mm=FIL,
                                tip_clearance_mm=clearance)

    def shift(seq, k, patch):
        s0, s1 = seq.layers[k].offset_mm, seq.layers[k + 1].offset_mm
        sec = math.sqrt(1 + seq.profile.slopes[patch] ** 2)
        return (s1 - s0) / sec * np.asarray(seq.profile.normal(patch))[:2]

    def ext(model):
        return [op for op in model.operations if op['op'] == 'EXTRUDE']

    def brief(op):
        return {'path': op['path_id'], 'layer': op['layer_index'], 'patch': op['patch'],
                'status': op['status'], 'reasons': op.get('reasons'),
                'support': {k: op['checks']['support'].get(k) for k in
                            ('status', 'reason', 'covered_fraction')} if 'checks' in op else None,
                'tip': op['checks']['tip']['reason'] if 'checks' in op else None,
                'volume_mm3': op.get('volume_mm3'), 'delta_e_mm': op.get('delta_e_mm'),
                'e_end_mm': op.get('e_end_mm')}

    data = {'machine_identity': m18.machine_context(machine_profile)[1],
            'kernel': npd.KERNEL_VERSION, 'contract': npd.contract(),
            'module_sha256': sha(ACTIVE / 'core/slicing/nonplanar_deposition.py')}

    # 1. slab vs centre spacing vs normal thickness (partial final slab)
    flat_md = box([20, 20, 1.0], [0, 0, 0.5])
    seq = build_sequence(flat_md, m18.ProfileField.flat(), spacing_mm=0.3)
    rows = npd.thickness_table(seq)
    data['slabs_partial'] = {
        'fixture': 'box 20x20x1, flat field, ds = 0.3 (M01: 4 slabs, last 0.1)',
        'expected': {'h_k': [0.3, 0.3, 0.3, 0.1], 'centres': [0.15, 0.45, 0.75, 0.95],
                     'centre_spacing': [0.3, 0.3, 0.2]},
        'rows': rows,
        'shared_boundaries_bitwise': all(a['upper_s_mm'] == b['lower_s_mm']
                                         for a, b in zip(rows, rows[1:]))}
    tilt_md = box([30, 30, 4.0], [0, 0, 2.0])
    tilt = m18.ProfileField((1.0, 0.0), (0.0, 1.0), (0.0, 0.5))
    tseq = build_sequence(tilt_md, tilt, spacing_mm=0.2)
    k = 42
    row = npd.thickness_table(tseq)[k]
    data['slab_tilted'] = {'fixture': 'box 30x30x4, single patch slope 0.5, ds = 0.2, layer 42',
                           'h_k': row['slab_thickness_mm'],
                           'h_n_kernel': row['normal_thickness_by_patch_mm']['0'],
                           'h_n_analytic (0.2/sqrt(1.25))': 0.2 / math.sqrt(1.25)}

    # 2. task example (h_k = 0.2, slope 0.5, w = 0.4, L = 10)
    prior = [npd.PathInput('below', k - 1, ((0.0, -5.0), (0.0, 5.0)))]
    dx = shift(tseq, k - 1, 0)[0]
    model = npd.evaluate_plan(tseq, tilt_md, params(0.2, 0.1),
                              [npd.PathInput('p', k, ((dx, -5.0), (dx, 5.0))),
                               npd.PathInput('up', k, ((-2.0, 2.0), (2.0, 2.0)))],
                              prior_paths=prior)
    op, up = ext(model)
    g = op['geometry']
    data['task_example'] = {
        'kernel': {'length_mm': g['length_mm'], 'h_n_mm': g['bead_height_normal_mm'],
                   'area_mm2': op['area_mm2'], 'volume_mm3': op['volume_mm3'],
                   'delta_e_mm': op['delta_e_mm'], 'status': op['status'],
                   'centre_start': g['centre_start'], 'top_start': g['top_start'],
                   'tcp_start': g['tcp_start'], 'normal': g['normal']},
        'analytic': {'h_n_mm': 0.1788854382, 'volume_mm3': 0.7155417528,
                     'delta_e_mm': 0.7155417528 / a_fil,
                     'normal': [-0.5 / math.sqrt(1.25), 0.0, 1 / math.sqrt(1.25)]},
        'abs_error': {'volume_mm3': abs(op['volume_mm3'] - 0.7155417528),
                      'h_n_mm': abs(g['bead_height_normal_mm'] - 0.1788854382)},
        'up_slope_piece': {'param_length_mm': up['geometry']['param_length_mm'],
                           'length_mm': up['geometry']['length_mm'],
                           'analytic_3d_length': 4 * math.sqrt(1.25),
                           'volume_mm3': up['volume_mm3'],
                           'analytic_volume': W * 0.2 * 4.0}}

    # 3. planar reduction vs PATH-BRIDGE process model (same representation, flat layer)
    fseq = build_sequence(flat_md, m18.ProfileField.flat(), spacing_mm=0.2)
    bed = dp.FlatSupport(0.0, (-50.0, -50.0, 50.0, 50.0), 'bed')
    pp = params(0.2, 0.05)
    red = ext(npd.evaluate_plan(fseq, flat_md, pp, [npd.PathInput('a', 0, ((-5, 1), (5, 1)))],
                                bases=[bed]))[0]
    ref = dp.evaluate_deposition_segment(pp, red['geometry']['top_start'],
                                         red['geometry']['top_end'], (0.0, 0.0, 1.0), bed,
                                         position_bound_mm=0.0, orientation_bound_deg=0.0)
    data['planar_reduction'] = {
        'm19': {'volume_mm3': red['volume_mm3'], 'delta_e_mm': red['delta_e_mm'],
                'tcp_gap_mm': red['geometry']['tcp_start'][2] - bed.z_mm},
        'path_bridge': {'status': ref.status, 'volume_mm3': ref.volume_mm3,
                        'filament_mm': ref.filament_mm,
                        'planned_height_mm': ref.planned_height_mm,
                        'tip_gap_from_support_mm': ref.tip_gap_from_support_mm},
        'closed_form': {'volume_mm3': W * 0.2 * 10.0, 'delta_e_mm': W * 0.2 * 10.0 / a_fil},
        'relative_difference': {
            'volume': abs(red['volume_mm3'] - ref.volume_mm3) / ref.volume_mm3,
            'e': abs(red['delta_e_mm'] - ref.filament_mm) / ref.filament_mm},
        'note': 'same quantities, different evaluation order (M06 L*w*h/A_f vs PATH-BRIDGE '
                'w*mean_height*L); PATH-BRIDGE tip gap interval includes its 1e-9 margin; '
                'no bitwise equivalence claimed'}

    # 4. two-layer history scenarios (flat, explicit bed)
    def run(paths, clearance=0.0, prior=(), bases=(bed,), md=flat_md, sq=fseq, **kw):
        return npd.evaluate_plan(sq, md, params(0.2, clearance), paths, bases=bases,
                                 prior_paths=prior, **kw)

    def line(name, layer, y=0.0, x0=-5.0, x1=5.0):
        return npd.PathInput(name, layer, ((x0, y), (x1, y)))

    scenarios = {}
    m = run([line('l0', 0), line('l1', 1), line('l2', 2)])
    scenarios['aligned_stack_flat'] = {'ops': [brief(o) for o in ext(m)], 'summary': m.summary}
    m = run([line('l0', 0), line('half', 1, y=0.25), line('gap', 1, y=3.0)])
    scenarios['overhang_and_gap'] = {'ops': [brief(o) for o in ext(m)],
                                     'analytic_covered_fraction_half': (W - 0.25) / W}
    m = run([line('upper', 1), line('lower', 0)])
    scenarios['wrong_order'] = {'ops': [brief(o) | {'order_flag': o.get('order_flag')}
                                        for o in ext(m)], 'plan_status': m.summary['plan_status'],
                                'committed': m.committed}
    m = run([line('under', 0)], clearance=0.05, prior=[line('above', 1)])
    scenarios['penetration_under_declared_prior'] = {'ops': [brief(o) for o in ext(m)],
                                                     'tip': ext(m)[0]['checks']['tip']}
    m = run([line('l0', 0)], clearance=0.0)
    scenarios['intentional_contact_c0'] = ext(m)[0]['checks']['tip']
    m = run([line('a', 0), line('again', 0, x0=-2.0, x1=2.0)])
    scenarios['material_conflict'] = [brief(o) for o in ext(m)]
    m = run([npd.PathInput('L', 0, ((-5.0, -5.0), (0.0, -5.0), (0.0, 0.0)))])
    scenarios['joint_exemption'] = [o['checks']['material'] for o in ext(m)]
    low = dp.FlatSupport(-1.0, (-50.0, -50.0, 50.0, 50.0), 'low-bed')
    first = [npd.PathInput('slope0', 0, ((14.0, -3.0), (14.0, 3.0)))]
    scenarios['nonplanar_first_layer'] = {
        'bed_below_gap': ext(npd.evaluate_plan(tseq, tilt_md, params(0.2), first,
                                               bases=[low]))[0]['checks']['support'],
        'bed_at_z0': ext(npd.evaluate_plan(tseq, tilt_md, params(0.2), first,
                                           bases=[bed]))[0]['checks']['support']}
    scenarios['no_declared_bed'] = ext(run([line('l0', 0)], bases=()))[0]['checks']['support']
    # tilted: normal stacking vs vertical stacking (same XY) on a declared prior bead
    k2 = 42
    prior = [npd.PathInput('prior', k2, ((-1.0, -4.0), (-1.0, 4.0)))]
    d = shift(tseq, k2, 0)[0]
    m = npd.evaluate_plan(tseq, tilt_md, params(0.2), [
        npd.PathInput('normal-stacked', k2 + 1, ((-1.0 + d, -4.0), (-1.0 + d, 4.0)))],
        prior_paths=prior)
    v = npd.evaluate_plan(tseq, tilt_md, params(0.2), [
        npd.PathInput('vertical', k2 + 1, ((-1.0, -4.0), (-1.0, 4.0)))], prior_paths=prior)
    c_k = tseq.layers[k2 + 1].offset_mm - tseq.layers[k2].offset_mm
    scenarios['tilted_stacking'] = {
        'normal_stacked': brief(ext(m)[0]), 'vertical_same_xy': brief(ext(v)[0]),
        'xy_shift_mm': d,
        'analytic_uncovered_fraction': c_k * math.sin(math.atan(0.5)) / W,
        'kernel_uncovered_fraction': 1 - ext(v)[0]['checks']['support']['covered_fraction']}
    data['history'] = scenarios

    # 5. near-knot distance counterexample (valley)
    valley = m18.ProfileField((1.0, 0.0), (-10.0, 0.0, 10.0), (5.0, 0.0, 5.0))
    slope, ds = 0.5, 0.4
    cos, sin = 1 / math.sqrt(1 + slope ** 2), slope / math.sqrt(1 + slope ** 2)
    table = []
    for dlt in (0.0, 0.04, 0.12, 0.16, 0.5, 2.0):
        p = np.array([[dlt, 0.0, slope * dlt]])
        exact = float(m18.distance_to_surface(valley, p, ds)[0])
        analytic = (math.hypot(dlt, ds - slope * dlt) if dlt < ds * sin * cos else ds * cos)
        table.append({'delta_u': dlt, 'm18_exact': exact, 'analytic': analytic,
                      'local_plane_formula': ds * cos, 'formula_valid': dlt >= ds * sin * cos})
    data['near_knot_distance'] = {'profile': 'valley slopes -0.5 / +0.5, knot u = 0, ds = 0.4',
                                  'threshold_u': ds * sin * cos, 'rows': table}

    # 6. two-patch knot fixture
    rseq = build_sequence(tilt_md, m18.ProfileField((1.0, 0.0), (-15.0, 0.0, 15.0),
                                                        (-7.5, 0.0, -7.5)), spacing_mm=0.2)
    kk = 20
    prior, plan = [], []
    for name, x, patch in (('left', -5.0, 0), ('right', 5.0, 1)):
        prior.append(npd.PathInput('p-' + name, kk, ((x, -4.0), (x, 4.0))))
        dx = shift(rseq, kk, patch)[0]
        plan.append(npd.PathInput(name, kk + 1, ((x + dx, -4.0), (x + dx, 4.0))))
    plan.append(npd.PathInput('cross', kk + 1, ((-3.0, 8.0), (3.0, 8.0))))
    m = npd.evaluate_plan(rseq, tilt_md, params(0.2), plan, prior_paths=prior)
    data['knot_fixture'] = {
        'field': 'ridge slopes +0.5 / -0.5, knot x = 0, box 30x30x4, ds = 0.2, layer 21',
        'ops': [brief(o) | {'normal': o.get('geometry', {}).get('normal'),
                            'centre_start': o.get('geometry', {}).get('centre_start'),
                            'centre_end': o.get('geometry', {}).get('centre_end'),
                            'slab': o.get('checks', {}).get('slab', {}).get('reason')}
                for o in ext(m)],
        'transitions': [o for o in m.operations if o['op'] == 'KNOT_TRANSITION'],
        'analytic_jump_deg': math.degrees(2 * math.atan(0.5)),
        'summary': m.summary}

    # 7. refusals and budgets
    codes = {}
    good = [npd.PathInput('a', 0, ((0, 0), (1, 0)))]
    cases = {
        'nan_point': ([npd.PathInput('n', 0, ((0, 0), (math.nan, 0)))], {}, params(0.2)),
        'zero_segment': ([npd.PathInput('z', 0, ((0, 0), (0, 0)))], {}, params(0.2)),
        'missing_process_values': (good, {}, dp.ProcessParams(layer_height_mm=0.2)),
        'infinite_clearance': (good, {}, params(0.2, math.inf)),
        'spacing_mismatch': (good, {}, params(0.25)),
        'nan_margin_policy': (good, {'policy': npd.DepositionPolicy(numeric_margin_mm=math.nan)},
                              params(0.2)),
        'max_operations_1': ([npd.PathInput('b', 0, ((-5, 0), (0, 0), (5, 0)))],
                             {'policy': npd.DepositionPolicy(max_operations=1)}, params(0.2))}
    for name, (paths, kw, prm) in cases.items():
        try:
            npd.evaluate_plan(fseq, flat_md, prm, paths, **kw)
            codes[name] = 'NO_REFUSAL'
        except npd.DepositionError as exc:
            codes[name] = exc.code
    try:
        npd.slab_table(build_sequence(flat_md, m18.ProfileField.flat(), offsets=[0.5]))
    except npd.DepositionError as exc:
        codes['explicit_offsets'] = exc.code
    try:
        npd.evaluate_plan(fseq, box([20, 20, 1.0], [0, 0, 0.6]), params(0.2), good)
    except npd.DepositionError as exc:
        codes['other_mesh'] = exc.code
    m = run([line('l0', 0), npd.PathInput('l1', 1, ((-3, 0.25), (7, 0.25)))],
            policy=npd.DepositionPolicy(max_support_pieces=1))
    codes['support_pieces_budget_op'] = ext(m)[1]['checks']['support']
    data['refusals_and_budgets'] = codes

    # 8. determinism and unchanged input geometry
    mesh = trimesh.creation.box([20, 20, 1.0])
    mesh.apply_translation([0, 0, 0.5])
    v0, f0 = mesh.vertices.copy(), mesh.faces.copy()
    paths = [line('l0', 0, y=0.3), line('l1', 1, y=0.3)]
    a = run(paths)
    b = run(paths)
    md2 = rps.prepare_mesh(trimesh.Trimesh(v0, f0[::-1], process=False))
    seq2 = build_sequence(md2, m18.ProfileField.flat(), spacing_mm=0.2)
    c = run(paths, md=md2, sq=seq2)
    keep = ('op', 'status', 'reasons', 'geometry', 'delta_e_mm', 'e_end_mm', 'volume_mm3')
    data['determinism'] = {
        'repeat_identical': [a.plan_id, a.content_sha256] == [b.plan_id, b.content_sha256],
        'plan_id': a.plan_id, 'content_sha256': a.content_sha256,
        'face_permutation_same_operations': [{k: o.get(k) for k in keep} for o in a.operations]
        == [{k: o.get(k) for k in keep} for o in c.operations],
        'face_permutation_plan_id_differs (representation hash)': a.plan_id != c.plan_id,
        'mesh_arrays_unchanged': bool(np.array_equal(mesh.vertices, v0)
                                      and np.array_equal(mesh.faces, f0))}

    # 9. real STL: demo_torus through the opt-in adapter
    torus_path = MODELS / 'demo_torus.stl'
    before = sha(torus_path)
    t0 = time.perf_counter()
    md = rps.prepare_mesh(load_stl(torus_path))
    rep_before = md.representation_sha256
    z_min = float(md.bounds[0, 2])
    dome = m18.ProfileField((1.0, 0.0), (-40.0, -4.0, 4.0, 40.0), (-10.8, 0.0, 0.0, -10.8))
    rs = build_sequence(md, dome, spacing_mm=0.4)
    t1 = time.perf_counter()
    window = [0, 1, 2, 3]
    paths, report = npd.section_inset_paths(rs, window, W)
    t2 = time.perf_counter()
    bed = dp.FlatSupport(z_min, (-100.0, -100.0, 100.0, 100.0), 'model-bed (z_min plane)')
    model = npd.evaluate_plan(rs, md, params(0.4, 0.05), paths, bases=[bed])
    t3 = time.perf_counter()
    again = npd.evaluate_plan(rs, md, params(0.4, 0.05), paths, bases=[bed])
    per_layer = {}
    for o in ext(model):
        row = per_layer.setdefault(str(o['layer_index']), {})
        key = o['status'] + ':' + ','.join(o.get('reasons') or [])
        row[key] = row.get(key, 0) + 1
    accepted = [o for o in ext(model) if o['status'] == npd.ACCEPTED]
    data['real_stl_torus'] = {
        'stl': str(torus_path.relative_to(ROOT)), 'stl_sha256_before': before,
        'stl_sha256_after': sha(torus_path),
        'mesh_representation_unchanged': rep_before == md.representation_sha256,
        'field': dome.to_json(), 'sequence_id': rs.sequence_id, 'layers': len(rs.layers),
        'layer_status': rs.summary()['layer_status'], 'window': window,
        'inset_report': report, 'paths': len(paths), 'bed': bed.to_json(),
        'summary': model.summary, 'per_layer': per_layer,
        'accepted_portions': [{'layer': o['layer_index'], 'patch': o['patch'],
                               'path': o['path_id'], 'length_mm': o['geometry']['length_mm'],
                               'support': o['checks']['support']['candidates']}
                              for o in accepted],
        'accepted_volume_check': max((abs(o['volume_mm3'] - W * 0.4 * o['geometry']['length_mm'])
                                      for o in accepted), default=None),
        'plan_id': model.plan_id, 'content_sha256': model.content_sha256,
        'repeat_identical': model.content_sha256 == again.content_sha256,
        'timing_s': {'load_and_m18_sequence': round(t1 - t0, 3),
                     'm10_inset_paths': round(t2 - t1, 3), 'evaluate': round(t3 - t2, 3)},
        'max_rss_mb': round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2 ** 20, 1)}
    write_json('evidence.json', data)
    brief_out = {
        'task_example': data['task_example']['abs_error'],
        'planar_reduction': data['planar_reduction']['relative_difference'],
        'tilted_stacking': {k: data['history']['tilted_stacking'][k] for k in
                            ('analytic_uncovered_fraction', 'kernel_uncovered_fraction')},
        'determinism': data['determinism'],
        'torus': {k: data['real_stl_torus'][k] for k in ('per_layer', 'timing_s', 'max_rss_mb',
                                                          'repeat_identical')},
        'torus_summary': {k: data['real_stl_torus']['summary'][k] for k in
                          ('plan_status', 'by_status', 'knot_transitions_blocked',
                           'committed_beads', 'committed_e_mm')},
        'refusals': {k: v for k, v in codes.items() if isinstance(v, str)}}
    print(json.dumps(brief_out, indent=1, default=str))


def main():
    parser = argparse.ArgumentParser(description=f'{TASK_ID} – {TASK_TITLE}')
    parser.add_argument('command', choices=('state', 'manifest', 'audit', 'evidence'))
    parser.add_argument('--label', default='post')
    parser.add_argument('--profile', help='Profile for the machine-dependent command; default: FIVEAXIS_MACHINE_PROFILE or config-v1.2.')
    args = parser.parse_args()
    if args.profile is not None and args.command != 'evidence':
        parser.error('--profile requires the evidence command.')
    if args.command == 'state':
        state()
    elif args.command == 'manifest':
        manifest(args.label)
    elif args.command == 'audit':
        audit()
    else:
        evidence(args.profile)


if __name__ == '__main__':
    main()
