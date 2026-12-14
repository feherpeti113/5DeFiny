"""TASK-MATH-18 – Görbült (nemsík) rétegek: scoped evidence.

Commands (write into ``headless_results/task_math_18/``):

  state      G0: HEAD / tag / branch / VERSION, active-source import paths, git status,
             the 52 CHECKPOINT-03 exclusions (hash), the hash binding of the separate
             M16B / M17 worktree evidence (8 + 67 M16B checks, 9 M17 checks) and the
             math-01-06 tag content -> state_pre.txt
  manifest   sha256 of every scripts/*.py, tests/*.py, active source *.py and config
             *.json (the TASK-MATH-16 manifest scope) -> manifest_<label>.txt
  audit      G0: actual layer/path/mesh contracts of the active source (planar slicer,
             VIS-01/VIS-03 S0/S1/S2, PATH-BRIDGE frame), live importers of M12–M18,
             hashes of the reused kernels against HEAD -> audit.json
  evidence   G2: fixtures and one small real STL through NONPLANAR_HEIGHT_FIELD_V1
             (expected vs actual geometry, normals, thickness, topology, oracle,
             permutation / winding determinism, flat → S0 / tilted → S1 reduction,
             smooth parabola bound vs analytic reference, M12 / M15 diagnostics,
             failure modes, timing / RSS smoke) -> evidence.json
  coverage   G3: parse the single major-regression log (regression.log): per-suite
             counts, results, skips, failures, the MATH test files behind each pipeline
             discovery wrapper (static AST counts, no re-run) -> regression_summary.json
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
OUT = ROOT / 'headless_results' / 'task_math_18'
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
ACTIVE = ROOT / 'versions' / f'v{VERSION}' / 'source'
CONFIG = ACTIVE.parent / 'config' / 'fiveaxis_machine_geometry_v1_2.json'
MODELS = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models'

TASK_ID = 'TASK-MATH-18'
TASK_TITLE = 'Görbült rétegek'
TASK_STATUS = ('Kész (G0–G3; NONPLANAR_HEIGHT_FIELD_V1 opt-in referencia-rétegsorozat, '
               'élő/alapértelmezett bekötés PLANNED)')
PREREQUISITES = tuple(f'TASK-MATH-{number:02d}' for number in range(1, 18)) + (
    'TASK-MATH-11B', 'TASK-MATH-16B')

BASE = 'a964bdf53374491d0c3baadadefc3285d404700e'
TAG = 'math-01-16'
TAG_OBJECT = '2eb9d1e467a532062b9fd967bcd29e7b4a0af68b'
EXCLUSIONS = ROOT / 'headless_results' / 'task_checkpoint_03' / 'exclusions_manifest.txt'
# Separate, uncommitted M16B / M17 worktree evidence (hashes recorded in their reports).
BOUND_EVIDENCE = {
    'versions/v2.0.12/source/core/machine/collision.py':
        'e5415b8d095730db26a2c19cb38325cdfbe83084f6a3f43a3ac0bcfcc196e479',
    'versions/v2.0.12/source/core/machine/path_point_evaluator.py':
        '48c4cbcea3fd212ecaefcf8879fdd80540dd9bc53682d5c7066566b67f3f5455',
    'tests/test_evaluator_hygiene.py':
        '18a68e5864638adc7eb761a014d7a4f000c14e0c67dc8835a5ceec36557e81d6',
    'scripts/task_math_16b.py':
        '44ea1c2a597da16708ebe3d7f6dcb430282c4505a273a1151ab7bfb9a5567683',
    'headless_results/task_math_16b/repro_before.json':
        'de2d9ea71762502a633261b7669c59e2614f2e38281dd96f8c86556a79b79b03',
    'headless_results/task_math_16b/repro_after.json':
        '82f3e9687264bd4643e859458a64232dd9db359ba56ca57232f1d41c7ce0e2d9',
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
    'headless_results/task_math_17/real.json':
        '65af5747c27e3a6ce639084b28cabd0b11f44a6d6a300b3fa32ca5b83544ffb8',
}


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
def _log_counts(log):
    """(ran, OK lines) per '=== name' block of a unittest log."""
    blocks, current = {}, None
    for line in log.splitlines():
        head = re.match(r'^=== (.+)$', line)
        if head:
            current = head.group(1).strip()
            continue
        ran = re.match(r'^Ran (\d+) tests? in', line)
        if ran and current:
            blocks[current] = [int(ran.group(1)), None]
        if line.startswith(('OK', 'FAILED')) and current in blocks:
            blocks[current][1] = line.strip()
    return blocks


def state():
    lines = [f'{TASK_ID} G0 {time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}',
             f'VERSION {VERSION}', f'HEAD {git("rev-parse", "HEAD")}',
             f'branch {git("rev-parse", "--abbrev-ref", "HEAD")}']
    tag_type = git('cat-file', '-t', TAG)
    tag_obj = git('rev-parse', TAG)
    tag_target = git('rev-parse', f'{TAG}^{{commit}}')
    lines.append(f'{TAG} type={tag_type} object={tag_obj} target={tag_target}')
    lines.append('CHECK HEAD == BASE == tag target: '
                 + ('OK' if git('rev-parse', 'HEAD') == BASE == tag_target
                    and tag_obj == TAG_OBJECT else 'MISMATCH'))
    m6_obj, m6_target = git('rev-parse', 'math-01-06'), git('rev-parse', 'math-01-06^{commit}')
    ancestor = subprocess.run(['git', 'merge-base', '--is-ancestor', m6_target, 'HEAD'],
                              cwd=ROOT).returncode == 0
    m6_files = git('show', '--name-only', '--format=', m6_target).splitlines()
    reports = [f for f in m6_files if re.match(r'docs/reports/TASK-MATH-0[1-6]_REPORT\.md$', f)]
    lines.append(f'math-01-06 type={git("cat-file", "-t", "math-01-06")} object={m6_obj} '
                 f'target={m6_target} ancestor_of_HEAD={ancestor} M01-06 reports in commit='
                 f'{len(reports)}/6')
    sys.path.insert(0, str(ACTIVE))
    import importlib
    for module in ('core.slicer', 'core.slicing.reference_plane_slicing',
                   'core.slicing.reference_layer_sequence', 'core.slicing.planar_contours',
                   'core.slicing.seam_selection', 'core.slicing.path_subdivision',
                   'core.slicing.adaptive_integration', 'core.machine.orientation_interpolation',
                   'core.mesh_identity', 'core.machine.collision', 'core.learning.global_route'):
        path = Path(importlib.import_module(module).__file__).resolve()
        lines.append(f'import {module} -> {path.relative_to(ROOT)}')
    lines.append('--- M16B / M17 hash-bound worktree evidence (separate, uncommitted)')
    for rel, expected in BOUND_EVIDENCE.items():
        actual = sha(ROOT / rel)
        lines.append(f'{"OK " if actual == expected else "DIFF"} {actual}  {rel}')
    blocks = _log_counts((ROOT / 'headless_results/task_math_16b/tests.log').read_text())
    m16b = {k: v for k, v in blocks.items()}
    total = sum(v[0] for v in m16b.values())
    lines.append(f'M16B tests.log blocks: {json.dumps(m16b)}; total ran {total} '
                 f'(8 new + {total - 8} affected); all OK: '
                 f'{all((v[1] or "").startswith("OK") for v in m16b.values())}')
    m17 = _log_counts((ROOT / 'headless_results/task_math_17/tests.log').read_text())
    lines.append(f'M17 tests.log blocks: {json.dumps(m17)}')
    bad = []
    rows = EXCLUSIONS.read_text(encoding='utf-8').splitlines()
    for row in rows:
        digest, rel = row.split('  ', 1)
        if not (ROOT / rel).is_file() or sha(ROOT / rel) != digest:
            bad.append(rel)
    tracked = git('ls-files', '--', *[row.split('  ', 1)[1] for row in rows]).splitlines()
    lines.append(f'exclusions {len(rows) - len(bad)}/{len(rows)} hash OK; tracked: {len(tracked)}')
    extra = ['TASK-MATH-17_Codex.md', 'TASK-MATH-18_Codex.md']
    lines.append('instruction files outside the CHECKPOINT-03 manifest (exclude, never stage): '
                 + ', '.join(f'{name} {sha(ROOT / name)[:16]}…' if (ROOT / name).is_file()
                             else f'{name} absent' for name in extra))
    lines.append(f'staged paths: {len(git("diff", "--cached", "--name-only").splitlines())}')
    lines.append('--- git status --short')
    lines.append(git('status', '--short'))
    write_text('state_pre.txt', '\n'.join(lines) + '\n')


def manifest(label):
    paths = sorted([*ROOT.glob('scripts/*.py'), *ROOT.glob('tests/*.py'),
                    *[p for p in ACTIVE.rglob('*.py') if '__pycache__' not in p.parts],
                    *(ACTIVE.parent / 'config').glob('*.json')])
    text = ''.join(f'{sha(p)}  {p.relative_to(ROOT)}\n' for p in paths)
    write_text(f'manifest_{label}.txt', text)
    print(len(paths), 'files')


# --- G0 audit ---------------------------------------------------------------------------------
REUSED = ('core/slicer.py', 'core/mesh_identity.py', 'core/slicing/reference_plane_slicing.py',
          'core/slicing/reference_layer_sequence.py', 'core/slicing/planar_contours.py',
          'core/slicing/planar_infill.py', 'core/slicing/seam_selection.py',
          'core/slicing/perimeter_offset.py', 'core/slicing/extrusion_math.py',
          'core/slicing/adaptive_integration.py', 'core/slicing/path_subdivision.py',
          'core/machine/orientation_interpolation.py', 'core/machine/kinematic_jacobian.py',
          'core/slicing/deposition_path.py', 'core/slicing/deposition_process.py',
          'core/slicing/deposition_geometry.py', 'core/machine/motion_5d.py',
          'core/machine/motion_5d_bound.py', 'core/machine/motion_bound.py',
          'core/machine/kinematics.py', 'core/machine/machine_profiles.py')
KERNELS = {'M12': 'adaptive_integration', 'M13': 'path_subdivision',
           'M14': 'kinematic_jacobian', 'M15': 'orientation_interpolation',
           'M17': 'global_route', 'M18': 'nonplanar_layers'}


def importers(module):
    """Active-source modules (non-test) that import ``module``."""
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
    reused = {f: {'head': head_sha(r), 'now': sha(ROOT / r)} for f, r in rel.items()}
    for row in reused.values():
        row['unchanged'] = row['head'] == row['now']
    sys.path.insert(0, str(ACTIVE))
    from core.slicing import reference_plane_slicing as rps
    from core.slicing import reference_layer_sequence as rls
    new = ACTIVE / 'core' / 'slicing' / 'nonplanar_layers.py'
    tree = ast.parse(new.read_text(encoding='utf-8'))
    uses = sorted({(node.module or '') + ':' + ','.join(a.name for a in node.names)
                   for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)})
    data = {
        'reused_modules_vs_HEAD': reused,
        'all_reused_unchanged': all(r['unchanged'] for r in reused.values()),
        'm16b_worktree_changes_vs_HEAD (hash-bound, expected)': {
            f: {'head': head_sha(f'versions/v{VERSION}/source/{f}'),
                'now': sha(ACTIVE / f)} for f in ('core/machine/collision.py',
                                                 'core/machine/path_point_evaluator.py')},
        'config_v1_2_sha256': sha(CONFIG),
        'profile_max_tilt_deg (VIS-01 / config-v1.2)': rps.DEFAULT_MAX_TILT_DEG,
        'live_importers': {k: importers(m) for k, m in KERNELS.items()},
        'nonplanar_layers_imports': uses,
        'existing_contracts': {
            'planar slicer (core/slicer.py)': 'horizontal planes z = z_min + slab midpoint '
                '(M01 _planar_layers); triangle-plane cut, M02 connect_segments, M07 seams, '
                'M05 infill, optional M10 inset, M11B no shift; path z = bed_z + midpoint '
                '(layer MID-PLANE); tool axis (0, 0, 1) except the fixed-tilt second layer',
            'VIS-01 reference plane (rps.slice_mesh)': 'one plane: n = (sin t cos phi, '
                'sin t sin phi, cos t) through (bbox centre, z); edge-identity chaining; '
                f'max tilt {rps.DEFAULT_MAX_TILT_DEG} deg',
            'VIS-03 S0 / S1 / S2 (reference_layer_sequence)': 'S0 parallel horizontal, '
                'S1 parallel tilted (normal spacing = step, vertical = step / cos t), S2 '
                'per-layer tilt schedule; EVERY layer is ONE plane with ONE normal (tilted '
                'planar layers, not nonplanar); exact delta order check on contour vertices',
            'PATH-BRIDGE (deposition_path)': 'consumes a VIS-03 LayerSequence; one '
                'layer.plane_normal per layer; points = bead TOP, nozzle TCP = top + '
                'tip_clearance along the normal; model -> plate translation (no rotation)',
            'EVOLVE-03 / M17': 'S0 (planar) only; M17 opt-in, default wiring PLANNED',
            'M11B': 'GEOMETRY_PRESERVING_V1 default: no layer moved in the model frame',
            'mesh identity (M03)': 'representation hash (ordered arrays), geometry hash '
                '(canonical, winding kept), context hash (exact parameter binding)',
            'slice cache (M04)': f'schema {rls.SLICE_CACHE_SCHEMA}, keyed by ReferencePlane '
                'bits only (cannot represent a nonplanar surface)'},
        'distinction': {
            'nonplanar layer': 'surface normal varies WITHIN one layer (section crosses a '
                               'patch boundary of a non-affine height field)',
            'tilted planar layer': 'one plane per layer, possibly tilted (VIS-03 S1 / S2)',
            'curved path': 'a curve inside a layer surface (M13 spans); says nothing about '
                           'the layer surface'},
    }
    write_json('audit.json', data)
    print(json.dumps({k: v for k, v in data.items() if k != 'reused_modules_vs_HEAD'},
                     indent=1)[:3000])
    print('all reused unchanged:', data['all_reused_unchanged'])


# --- G2 evidence ------------------------------------------------------------------------------
def _seg_dist(points, a, b):
    import numpy as np
    e = b - a
    l2 = float(e @ e)
    if l2 == 0.0:
        return np.linalg.norm(points - a, axis=1)
    t = np.clip((points - a) @ e / l2, 0.0, 1.0)
    return np.linalg.norm(points - (a + t[:, None] * e), axis=1)


def _poly_dist(points, segments):
    import numpy as np
    best = np.full(len(points), np.inf)
    for a, b in segments:
        best = np.minimum(best, _seg_dist(points, a, b))
    return best


def _segments(layer):
    import numpy as np
    out = []
    for c in layer.contours:
        loop = np.vstack([c.xyz, c.xyz[:1]])
        out.extend(zip(loop[:-1], loop[1:]))
    return out


def _oracle(md, field, offset):
    """Independent: each original triangle × each full patch plane, clipped to its strip."""
    import numpy as np
    V, F = md.vertices, md.faces
    d = np.array(field.direction)
    out = []
    m = field.patch_count
    for j in range(m):
        lo = -np.inf if j == 0 else field.knots[j]
        hi = np.inf if j == m - 1 else field.knots[j + 1]
        g = V[:, 2] - field.values[j] - field.slopes[j] * (V[:, :2] @ d - field.knots[j]) - offset
        for tri in F:
            gv = g[tri]
            if (gv > 0).all() or (gv < 0).all():
                continue
            pts = [V[tri[a]] + gv[a] / (gv[a] - gv[b]) * (V[tri[b]] - V[tri[a]])
                   for a, b in ((0, 1), (1, 2), (2, 0)) if (gv[a] > 0) != (gv[b] > 0)]
            p, q = pts
            up, uq = p[:2] @ d, q[:2] @ d
            t0, t1 = 0.0, 1.0
            if up != uq:
                ta, tb = (lo - up) / (uq - up), (hi - up) / (uq - up)
                t0, t1 = max(t0, min(ta, tb)), min(t1, max(ta, tb))
            elif not lo <= up <= hi:
                continue
            if t1 - t0 > 1e-12:
                out.append((p + t0 * (q - p), p + t1 * (q - p)))
    return out


def _tri_dist(p, a, b, c):
    import numpy as np
    n = np.cross(b - a, c - a)
    nn = float(n @ n)
    if nn > 0.0:
        q = p - ((p - a) @ n) / nn * n
        w = [np.cross(y - x, q - x) @ n for x, y in ((a, b), (b, c), (c, a))]
        if all(v >= 0 for v in w) or all(v <= 0 for v in w):
            return float(np.linalg.norm(p - q))
    return float(min(_seg_dist(p[None], x, y)[0] for x, y in ((a, b), (b, c), (c, a))))


def evidence(profile_name=None):
    from functools import partial
    import math
    import resource
    sys.path.insert(0, str(ACTIVE))
    import numpy as np
    import trimesh
    from core import mesh_identity
    from core import slicer
    from core.mesh_io import load_stl
    from core.machine import machine_profiles as mp
    from core.machine import orientation_interpolation as m15
    from core.slicing import adaptive_integration as m12
    from core.slicing import nonplanar_layers as nl
    from core.slicing import reference_layer_sequence as rls
    from core.slicing import reference_plane_slicing as rps
    from core.slicing import seam_selection as m07

    machine_profile = mp.load_active_profile(profile_name)
    build_sequence = partial(nl.build_sequence, machine_profile=machine_profile)
    section_at = partial(nl.section_at, machine_profile=machine_profile)

    torus_path = MODELS / 'demo_torus.stl'
    stl_before = sha(torus_path)
    data = {'machine_identity': nl.machine_context(machine_profile)[1],
            'version': nl.ALGORITHM_VERSION, 'contract': nl.contract(),
            'module_sha256': sha(ACTIVE / 'core/slicing/nonplanar_layers.py')}

    def box(size, centre):
        mesh = trimesh.creation.box(size)
        mesh.apply_translation(centre)
        return rps.prepare_mesh(mesh)

    def ridge(top=0.0, slope=0.5, half=10.0):
        side = top - slope * half
        return nl.ProfileField((1.0, 0.0), (-half, 0.0, half), (side, top, side))

    # 1. ridge box: expected vs actual per layer
    md = box([20, 20, 10], [0, 0, 5])
    seq = build_sequence(md, ridge(), spacing_mm=1.0)
    sq = math.sqrt(1.25)
    rows = []
    for layer, pair in zip(seq.layers, seq.pairs + [None]):
        s = layer.offset_mm
        width = min(10.0, 2 * s) - max(0.0, 2 * s - 20.0)
        st = layer.stats
        rows.append({'s': s, 'status': layer.status, 'contours': len(layer.contours),
                     'nonplanar': layer.nonplanar,
                     'area_expected': 40.0 * width, 'area': st['param_area_mm2'],
                     'surface_area_expected': 40.0 * width * sq,
                     'surface_area': st['surface_area_mm2'],
                     'length_expected': 4 * sq * width + 20.0 * (4 if s > 10 else 2),
                     'length': st['length_mm'], 'knot_points': sum(
                         int(np.count_nonzero(c.vertex_knot >= 0)) for c in layer.contours),
                     'normal_jump_deg': st['normal_jump_deg'],
                     'surface_residual_mm': st['surface_residual_mm'],
                     'rms_plane_residual_mm': st['rms_plane_residual_mm'],
                     'normal_thickness_to_next': None if pair is None
                     else pair['normal_thickness_mm']})
    data['ridge_box'] = {
        'fixture': 'box [-10,10]^2 x [0,10]; phi = -0.5|x| (knots -10/0/10, values -5/0/-5); '
                   'spacing 1 (M01 mid-slab)',
        'field': seq.profile.to_json(), 'refinement': seq.refinement,
        'max_abs_area_error': max(abs(r['area'] - r['area_expected']) for r in rows),
        'max_abs_surface_area_error': max(abs(r['surface_area'] - r['surface_area_expected'])
                                          for r in rows),
        'max_abs_length_error': max(abs(r['length'] - r['length_expected']) for r in rows),
        'pairs': {'gap_mm': sorted({p['vertical_gap_mm'] for p in seq.pairs}),
                  'normal_thickness_bounds_mm': seq.pairs[0]['normal_thickness_bounds_mm'],
                  'all_within_bounds': all(p['within_bounds'] for p in seq.pairs)},
        'summary': seq.summary() | {'field': None}, 'layers': rows,
        'example_nonplanar_layer': seq.layers[6].to_json()}
    valley = build_sequence(md, ridge(top=-5.0, slope=-0.5), spacing_mm=1.0)
    data['valley_box_thickness'] = {
        'normal_thickness_mm': valley.summary()['normal_thickness_mm'],
        'bounds_mm': valley.pairs[0]['normal_thickness_bounds_mm'],
        'note': 'inside a patch Δ·cosθ = 0.894; at the valley knot the next surface is '
                'vertically above: Δ = 1'}

    # 2. M15 orientation diagnostics at the ridge (kink kept, no interpolation in geometry)
    f = ridge()
    n0, n1 = f.normal(0), f.normal(1)
    g0, g1 = m15.normal_to_slope(n0, max_tilt_deg=30.0), m15.normal_to_slope(n1, max_tilt_deg=30.0)
    data['m15_diagnostics'] = {
        'patch_slope_g': [g0.tolist(), g1.tolist()],
        'patch_tilt_azimuth_deg': [list(m15.slope_to_angles(g0)), list(m15.slope_to_angles(g1))],
        'normal_jump_deg': math.degrees(m15.angular_distance(n0, n1)),
        'slope_linear_midpoint_normal': m15.interpolate_normal(n0, n1, 0.5).tolist(),
        'max_tilt_along_slope_linear_deg': max(
            m15.slope_to_angles(m15.interpolate_slope(g0, g1, u))[0]
            for u in np.linspace(0, 1, 101)),
        'law': 'geometry keeps the kink (normal DISCONTINUOUS at the knot); IF a motion '
               'blended the two orientations, M15 SLOPE_LINEAR (= executed JOINT_LINEAR) '
               'would pass through the vertical normal; a point normal / interpolation is '
               'not an interval motion-feasibility result (M14 not used: no kinematic '
               'consumer)'}

    # 3. topology fixtures
    ring = trimesh.creation.annulus(r_min=4, r_max=9, height=10, sections=24)
    ring.apply_translation([0, 0, 5])
    aseq = build_sequence(rps.prepare_mesh(ring), ridge(), spacing_mm=1.0)
    half = box([20, 20, 10], [10, 0, 5])
    hseq = build_sequence(half, ridge(), spacing_mm=2.0)
    data['topology'] = {
        'annulus': {'status': aseq.status(), 'layers': [
            {'s': l.offset_mm, 'contours': [(c.depth, c.parent, c.island, c.crosses_knot)
                                            for c in l.contours]} for l in aseq.layers]},
        'face_in_knot_plane': {'refinement': hseq.refinement, 'status': hseq.status(),
                               'contours_per_layer': [len(l.contours) for l in hseq.layers]}}

    # 4. degeneracies and refusals
    pyramid = rps.prepare_mesh(vertices=[[-5, -5, 0], [5, -5, 0], [5, 5, 0], [-5, 5, 0],
                                         [0, 0, 5]],
                               faces=[[0, 2, 1], [0, 3, 2], [0, 1, 4], [1, 2, 4], [2, 3, 4],
                                      [3, 0, 4]])
    torus = rps.prepare_mesh(load_stl(torus_path))
    degenerate = {}
    for name, mesh, field, offset in (
            ('flat field on box top face', md, nl.ProfileField.flat(), 10.0),
            ('ridge touching box top along the ridge line', md, ridge(), 10.0),
            ('pyramid apex', pyramid, nl.ProfileField.flat(), 5.0),
            ('ridge through box bottom edges (crossing along edges)', md, ridge(), 5.0),
            ('torus equator: 64 vertices on the plane', torus, nl.ProfileField.flat(), 12.0)):
        layer = section_at(mesh, field, offset)
        degenerate[name] = {'status': layer.status, 'flags': layer.flags,
                            'codes': sorted({d.get('code') for d in layer.diagnostics}),
                            'contours': [len(c.xyz) for c in layer.contours],
                            'merged': {k: layer.stats.get(k) for k in (
                                'exact_duplicates_removed', 'near_points_merged',
                                'max_merge_distance_mm')}}
    data['degeneracies'] = degenerate
    refusals = {}
    open_mesh = rps.prepare_mesh(vertices=md.vertices, faces=md.faces[:-1])
    for name, call in (
            ('open mesh', lambda: build_sequence(open_mesh, ridge(), spacing_mm=1.0)),
            ('field above profile tilt limit', lambda: build_sequence(
                md, ridge(slope=math.tan(math.radians(machine_profile.machine.bed.max_tilt + 5.0))),
                spacing_mm=1.0)),
            ('node budget', lambda: build_sequence(md, ridge(), spacing_mm=1.0, max_nodes=10)),
            ('layer budget', lambda: build_sequence(md, ridge(), spacing_mm=0.01,
                                                       max_layers=100)),
            ('segment budget', lambda: build_sequence(md, ridge(), spacing_mm=1.0,
                                                         max_layer_segments=3)),
            ('non-graph Bezier profile', lambda: nl.ProfileField.from_bezier_profile(
                [(0, 0), (-1, 1), (2, 0)], 0.01)),
            ('M13 tolerance below rounding', lambda: nl.ProfileField.from_bezier_profile(
                [(0, 0), (1, 1), (2, 0)], 1e-300))):
        try:
            call()
            refusals[name] = 'NO ERROR'
        except nl.NonplanarError as exc:
            refusals[name] = {k: v for k, v in exc.diagnostics.items() if k != 'm13'}
    data['refusals'] = refusals

    # 5. independent oracle + on-mesh check (ridge box, real torus)
    def oracle_check(mesh, field, offsets):
        s = build_sequence(mesh, field, offsets=offsets)
        out = []
        V, F = mesh.vertices, mesh.faces
        for layer in s.layers:
            ours = _segments(layer)
            ref = _oracle(mesh, field, layer.offset_mm)
            ref_pts = np.vstack([np.vstack([a, b, (a + b) / 2]) for a, b in ref])
            mids = np.vstack([(a + b) / 2 for a, b in ours])
            on_mesh = max(_tri_dist(p, *V[F[face]]) for c in layer.contours
                          for i, face in enumerate(c.segment_face.tolist())
                          for p in (c.xyz[i], c.xyz[(i + 1) % len(c.xyz)]))
            out.append({'s': layer.offset_mm, 'status': layer.status,
                        'contours': len(layer.contours), 'nonplanar': layer.nonplanar,
                        'length': sum(float(np.linalg.norm(b - a)) for a, b in ours),
                        'oracle_length': sum(float(np.linalg.norm(b - a)) for a, b in ref),
                        'oracle_to_ours_max_mm': float(_poly_dist(ref_pts, ours).max()),
                        'ours_to_oracle_max_mm': float(_poly_dist(mids, ref).max()),
                        'max_distance_to_source_face_mm': on_mesh,
                        'oracle_segments': len(ref), 'our_segments': len(ours)})
        return out
    data['oracle'] = {
        'method': 'per original triangle and per patch: full patch plane cut, clipped to the '
                  'strip; no refinement / chaining / topology (independent code path)',
        'ridge_box': oracle_check(md, ridge(), [0.7, 3.3, 6.1, 9.9, 12.4]),
        'torus': oracle_check(torus, ridge(slope=0.4), [1.3, 7.7, 16.1, 21.9, 33.3]),
        'torus_three_patches': oracle_check(torus, nl.ProfileField(
            (1.0, 0.0), (-30.0, -10.0, 15.0, 40.0), (-6.0, 0.0, -2.5, -15.0)),
            [2.1, 9.3, 17.7, 26.9])}

    # 6. determinism (torus): permutation / winding / rotation / vertex order
    mesh = load_stl(torus_path)
    V, F = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    fld = ridge(slope=0.4)
    base = build_sequence(rps.prepare_mesh(vertices=V, faces=F), fld, spacing_mm=3.0)
    rng = np.random.default_rng(18)
    perm = rng.permutation(len(F))
    rot = np.array([np.roll(face, int(k)) for face, k in zip(F, rng.integers(0, 3, len(F)))])
    vperm = rng.permutation(len(V))
    inverse = np.empty_like(vperm)
    inverse[vperm] = np.arange(len(V))
    det = {}
    for name, (v, f_) in {'faces permuted': (V, F[perm]), 'winding flipped': (V, F[:, ::-1]),
                          'cyclic rotation in faces': (V, rot),
                          'vertices permuted': (V[vperm], inverse[F])}.items():
        m = rps.prepare_mesh(vertices=v, faces=f_)
        s = build_sequence(m, fld, spacing_mm=3.0)
        det[name] = {'content_digests_equal': [l.content_sha256 for l in s.layers]
                     == [l.content_sha256 for l in base.layers],
                     'representation_sha_equal': s.mesh_sha256 == base.mesh_sha256,
                     'geometry_sha_equal': s.mesh_geometry_sha256 == base.mesh_geometry_sha256,
                     'sequence_id_equal': s.sequence_id == base.sequence_id}
    data['determinism'] = {'layers': len(base.layers), 'cases': det,
                           'note': 'content digest = emitted geometry only; sequence_id binds '
                                   'the ordered M03 representation hash by design'}

    # 7. reductions: flat -> VIS-03 S0 and planar slicer (M01/M02/M07); tilted -> S1
    s0 = rls.generate_sequence(torus, 'torus', rls.SequenceParams(step_mm=2.0))
    weld = nl.tolerances_for(torus)['weld_mm']
    s0_rows = []
    for layer in s0.layers:
        f0, off = nl.ProfileField.from_reference_plane(layer.slice_result.plane)
        ours = section_at(torus, f0, off)
        ref = [s for c in layer.slice_result.contours
               for s in zip(np.vstack([c.points, c.points[:1]])[:-1],
                            np.vstack([c.points, c.points[:1]])[1:])]
        ref_pts = np.vstack([c.points for c in layer.slice_result.contours])
        ours_set = {tuple(p) for c in ours.contours for p in c.xyz}
        ref_set = {tuple(p) for c in layer.slice_result.contours for p in c.points}
        s0_rows.append({'z': off, 'status': ours.status,
                        'contours': [len(ours.contours), layer.contour_count],
                        'ours_to_vis_max_mm': float(_poly_dist(
                            np.vstack([c.xyz for c in ours.contours]), ref).max()),
                        'vis_to_ours_max_mm': float(_poly_dist(ref_pts, _segments(ours)).max()),
                        'vertex_sets_bitwise_equal': ours_set == ref_set,
                        'ours_subset_of_vis_vertices': ours_set <= ref_set,
                        'merged': [ours.stats.get('exact_duplicates_removed'),
                                   ours.stats.get('near_points_merged')]})
    flat = build_sequence(torus, nl.ProfileField.flat(), spacing_mm=2.0)
    tri = torus.vertices[torus.faces]
    z_min, z_max = float(torus.bounds[0, 2]), float(torus.bounds[1, 2])
    tolerance = max(float(np.ptp(torus.bounds, axis=0).max()) * 1e-7, 1e-8)
    levels = list(slicer._planar_layers(z_min, z_max, 2.0))
    planar_rows = []
    for layer, (mid, thickness) in zip(flat.layers, levels):
        shifted = tri.copy()
        shifted[:, :, 2] -= z_min
        rings = slicer._slice_contours(shifted, mid, tolerance,
                                       plane_epsilon=min(tolerance * 0.1, thickness * 0.25),
                                       preserve_order=False)
        paths, _, _ = m07.select_layer_seams(rings, None)
        diffs = [float(np.abs(np.array(p[:-1]) - c.xy).max())
                 for p, c in zip(paths, layer.contours) if np.array(p[:-1]).shape == c.xy.shape]
        planar_rows.append({'z': layer.offset_mm, 'planar_z': z_min + mid,
                            'rings': [len(paths), len(layer.contours)],
                            'shapes_equal': len(diffs) == len(paths) == len(layer.contours),
                            'max_xy_diff_mm': max(diffs) if diffs else None,
                            'bitwise': all(d == 0.0 for d in diffs) and len(diffs) == len(paths)})
    s1 = rls.generate_sequence(torus, 'torus', rls.SequenceParams(
        mode=rls.S1_FIXED_TILT, step_mm=2.0, direction_index=10, tilt_deg=20.0))
    f1, _ = nl.ProfileField.from_reference_plane(s1.layers[0].slice_result.plane)
    offs = [nl.ProfileField.from_reference_plane(l.slice_result.plane)[1] for l in s1.layers]
    mine = build_sequence(torus, f1, offsets=offs)
    s1_rows = []
    for layer, ours in zip(s1.layers, mine.layers):
        ref = [s for c in layer.slice_result.contours
               for s in zip(np.vstack([c.points, c.points[:1]])[:-1],
                            np.vstack([c.points, c.points[:1]])[1:])]
        s1_rows.append({'z': ours.offset_mm, 'status': ours.status,
                        'contours': [len(ours.contours), layer.contour_count],
                        'ours_to_vis_max_mm': float(_poly_dist(
                            np.vstack([c.xyz for c in ours.contours]), ref).max()),
                        'nonplanar': ours.nonplanar})
    data['reductions'] = {
        'S0_vs_VIS03': {'layers': len(s0_rows), 'rows': s0_rows,
                        'max_mm': max(max(r['ours_to_vis_max_mm'], r['vis_to_ours_max_mm'])
                                      for r in s0_rows),
                        'bitwise_vertex_set_layers': sum(r['vertex_sets_bitwise_equal']
                                                         for r in s0_rows),
                        'weld_mm': weld},
        'flat_M01_schedule_vs_planar_slicer': {
            'offsets_equal_bitwise': [l.offset_mm for l in flat.layers]
            == [z_min + m for m, _ in levels], 'rows': planar_rows,
            'max_xy_diff_mm': max(r['max_xy_diff_mm'] for r in planar_rows),
            'bitwise_layers': sum(r['bitwise'] for r in planar_rows)},
        'S1_vs_VIS03': {'tilt_deg': 20.0, 'step_mm': 2.0, 'layers': len(s1_rows),
                        'max_mm': max(r['ours_to_vis_max_mm'] for r in s1_rows),
                        'vertical_gap_mm': sorted({round(p['vertical_gap_mm'], 12)
                                                   for p in mine.pairs}),
                        'normal_thickness_mm': mine.summary()['normal_thickness_mm'],
                        'rows': s1_rows}}

    # 8. smooth profile (M13 certificate) vs analytic parabola; M12 length diagnostic
    k = 0.025
    smooth = nl.ProfileField.from_bezier_profile([(-10, 2.5), (0, -2.5), (10, 2.5)], 0.01)
    h = max(b - a for a, b in zip(smooth.knots, smooth.knots[1:]))
    u = np.linspace(-10, 10, 200001)
    tall = box([20, 20, 20], [0, 0, 10])
    sseq = build_sequence(tall, smooth, offsets=[5.0, 10.0, 15.0])
    srows = []
    for layer in sseq.layers:
        vert, dense = 0.0, 0.0
        for c in layer.contours:
            on = np.abs(np.abs(c.xyz[:, 1]) - 10) < 1e-12
            vert = max(vert, float(np.abs(c.xyz[on, 2] - (k * c.xyz[on, 0] ** 2
                                                         + layer.offset_mm)).max()))
            loop = np.vstack([c.xyz, c.xyz[:1]])
            for p, q in zip(loop[:-1], loop[1:]):
                xs = p + np.linspace(0, 1, 65)[:, None] * (q - p)
                sel = np.abs(np.abs(xs[:, 1]) - 10) < 1e-12
                if sel.any():
                    dense = max(dense, float(np.abs(xs[sel, 2] - (k * xs[sel, 0] ** 2
                                                                  + layer.offset_mm)).max()))
        srows.append({'s': layer.offset_mm, 'status': layer.status,
                      'nonplanar': layer.nonplanar, 'approximation': layer.stats['approximation'],
                      'vertex_deviation_mm (sampled)': vert,
                      'dense_segment_deviation_mm (sampled)': dense,
                      'length_mm': layer.stats['length_mm']})
    res = m12.curve_length(lambda x: (1.0, 0.0, 2 * k * x), -10.0, 10.0,
                           abs_tol=1e-12, rel_tol=1e-12)
    closed = 2 * (5 * math.sqrt(1.25) + math.asinh(0.5) / (4 * k))
    wide = nl.ProfileField.from_bezier_profile([(-60, 3.0), (0, -3.0), (60, 3.0)], 0.05)
    narrow = nl.ProfileField.from_bezier_profile([(-20, 0.5), (0, -0.5), (20, 0.5)], 0.05)
    data['smooth_parabola'] = {
        'profile': 'phi = 0.025 u^2 on [-10, 10] as quadratic Bezier (-10,2.5),(0,-2.5),(10,2.5)',
        'certificate': smooth.approximation, 'knots': len(smooth.knots), 'h_mm': h,
        'analytic_max_chord_deviation_mm (k h^2 / 4)': k * h * h / 4,
        'sampled_profile_deviation_mm (200001 samples, estimate)': float(
            np.abs(smooth.value(u) - k * u * u).max()),
        'layers': srows,
        'm12_true_wall_length_mm (estimate)': res.to_json(),
        'closed_form_wall_length_mm': closed,
        'true_total_length_mm': 2 * closed + 40.0,
        'faceted_total_length_mm': srows[0]['length_mm'],
        'torus_wide_field_status': build_sequence(torus, wide, offsets=[10.0]).layers[0]
        .stats['approximation'],
        'torus_narrow_field_status': build_sequence(torus, narrow, offsets=[10.0]).layers[0]
        .stats['approximation']['section_bound_status']}

    # 9. real STL sequence + immutability + timing / RAM smoke
    t0 = time.perf_counter()
    md_before = torus.representation_sha256
    real = build_sequence(torus, ridge(slope=0.4), spacing_mm=1.0)
    seconds = time.perf_counter() - t0
    summary = real.summary()
    data['real_stl_torus'] = {
        'stl': str(torus_path.relative_to(ROOT)), 'stl_sha256_before': stl_before,
        'stl_sha256_after': sha(torus_path), 'mesh_sha256': real.mesh_sha256,
        'mesh_representation_unchanged': md_before == torus.representation_sha256,
        'field': real.profile.to_json(), 'refinement': real.refinement,
        'layers': len(real.layers), 'layer_status': summary['layer_status'],
        'nonplanar_layers': summary['nonplanar_layers'],
        'layers_with_holes': sum(1 for l in real.layers
                                 if any(c.depth % 2 for c in l.contours)),
        'max_surface_residual_mm': max(l.stats['surface_residual_mm'] for l in real.layers),
        'max_rms_plane_residual_mm': max(l.stats['rms_plane_residual_mm'] for l in real.layers),
        'normal_thickness_mm': summary['normal_thickness_mm'],
        'vertical_gaps_mm': sorted({p['vertical_gap_mm'] for p in real.pairs}),
        'thickness_bounds_mm (full slabs / last partial slab)': [
            real.pairs[0]['normal_thickness_bounds_mm'],
            real.pairs[-1]['normal_thickness_bounds_mm']],
        'all_pairs_within_bounds': all(p['within_bounds'] for p in real.pairs),
        'touching / merged': [sum(l.stats.get('touching_nodes', 0) for l in real.layers),
                              sum(l.stats.get('near_points_merged', 0) for l in real.layers)],
        'max_merge_distance_mm': max(l.stats.get('max_merge_distance_mm', 0.0)
                                     for l in real.layers),
        'merge_cause': 'torus vertices at |x| ~ 3e-15 from the knot line x = 0 give split '
                       'nodes ~1e-15 from the vertex (sliver pieces); runs collapse to the '
                       'mandatory knot point',
        'sequence_status': summary['sequence_status'], 'seconds': round(seconds, 3),
        'per_layer_ms': [round(l.compute_ms, 1) for l in real.layers],
        'sample_layer': real.layers[16].to_json(points=False)}
    data['peak_rss_mb'] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 1)
    write_json('evidence.json', data)
    brief = {k: data[k] for k in ('determinism', 'degeneracies', 'refusals')}
    brief['ridge_box'] = {k: data['ridge_box'][k] for k in (
        'max_abs_area_error', 'max_abs_surface_area_error', 'max_abs_length_error', 'pairs')}
    brief['oracle'] = {k: [(r['s'], r['length'] - r['oracle_length'],
                            r['oracle_to_ours_max_mm'], r['ours_to_oracle_max_mm'],
                            r['max_distance_to_source_face_mm']) for r in v]
                       for k, v in data['oracle'].items() if k != 'method'}
    brief['reductions'] = {k: {kk: vv for kk, vv in v.items() if kk != 'rows'}
                           for k, v in data['reductions'].items()}
    brief['smooth'] = {k: v for k, v in data['smooth_parabola'].items()
                       if k not in ('certificate', 'layers')}
    brief['real'] = {k: v for k, v in data['real_stl_torus'].items()
                     if k not in ('field', 'per_layer_ms', 'sample_layer')}
    brief['peak_rss_mb'] = data['peak_rss_mb']
    print(json.dumps(brief, indent=1, default=str))


# --- G3 coverage ------------------------------------------------------------------------------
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
    'M17': 'test_global_route.py', 'M18': 'test_nonplanar_layers.py'}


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
    data = {'suites': suites, 'runner_summary': summary, 'skipped': skipped,
            'failures': [list(f) for f in failures], 'math_coverage': wrappers}
    write_json('regression_summary.json', data)
    print(json.dumps({k: v for k, v in data.items() if k != 'math_coverage'}, indent=1))
    for task, row in wrappers.items():
        print(task, row['file'], row['tests_behind_wrapper_or_direct'], row['log_entry'])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('state', 'manifest', 'audit', 'evidence',
                                            'coverage'))
    parser.add_argument('--label', default='pre')
    parser.add_argument('--profile', help='Profile for the machine-dependent command; default: FIVEAXIS_MACHINE_PROFILE or config-v1.2.')
    args = parser.parse_args()
    if args.command in ('evidence',):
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
