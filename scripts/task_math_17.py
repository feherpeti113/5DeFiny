"""TASK-MATH-17 – Globális pályaoptimalizálás: scoped evidence.

Commands (write into ``headless_results/task_math_17/``):

  models   generate the small representative STL ``models/demo_four_towers.stl``
           (four 20 × 20 × 1 mm boxes at (±30, ±30); deterministic, trimesh)
  audit    G0: hashes of the reused EVOLVE / PATH-BRIDGE / PATH-POST modules against
           HEAD (must be unchanged), live importers of the new kernel and of M12–M15,
           the degrees of freedom of the live consumer, config-v1.2 hash -> audit.json
  real     live runs (config-v1.2) of GLOBAL_ROUTE_V1 with the EVOLVE-03 / PATH-BRIDGE
           validator on demo_two_towers.stl, demo_torus.stl (repository STLs) and the
           generated demo_four_towers.stl: baseline / seam-only / global objective,
           statuses, candidate counts, runtime, peak RSS -> real.json
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import resource
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_17'
ACTIVE = ROOT / 'versions' / (
    'v' + (ROOT / 'VERSION').read_text(encoding='utf-8').strip()) / 'source'
CONFIG = ACTIVE.parent / 'config' / 'fiveaxis_machine_geometry_v1_2.json'
MODELS = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models'
FOUR = OUT / 'models' / 'demo_four_towers.stl'
PROCESS = {'nozzle_diameter_mm': 0.4, 'extrusion_width_mm': 0.42, 'layer_height_mm': 0.2,
           'filament_diameter_mm': 1.75, 'tip_clearance_mm': 0.05}      # EVOLVE-03 tests

TASK_ID = 'TASK-MATH-17'
TASK_TITLE = 'Globális pályaoptimalizálás'
TASK_STATUS = ('Kész (G0–G3; GLOBAL_ROUTE_V1 opt-in kernel + élő EVOLVE-03/PATH-BRIDGE '
               'validáló, alapértelmezett bekötés PLANNED)')
PREREQUISITES = tuple(f'TASK-MATH-{number:02d}' for number in range(1, 17)) + (
    'TASK-MATH-11B', 'TASK-MATH-16B')

REUSED = ('core/learning/evolve_deposition.py', 'core/learning/evolve_layer_travel.py',
          'core/learning/evolve_path.py', 'core/learning/evolve_operators.py',
          'core/slicing/deposition_path.py', 'core/slicing/deposition_process.py',
          'core/slicing/deposition_geometry.py', 'core/slicing/path_post.py',
          'core/slicing/seam_selection.py', 'core/machine/motion_5d.py',
          'core/machine/motion_5d_bound.py', 'core/machine/motion_bound.py')
KERNELS = {'M12': 'adaptive_integration', 'M13': 'path_subdivision',
           'M14': 'kinematic_jacobian', 'M15': 'orientation_interpolation',
           'M17': 'global_route'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def head_sha(rel):
    blob = subprocess.run(['git', 'show', f'HEAD:{rel}'], cwd=ROOT, capture_output=True,
                          check=True).stdout
    return hashlib.sha256(blob).hexdigest()


def write(name, data):
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / name
    target.write_text(json.dumps(data, indent=1, default=str) + '\n', encoding='utf-8')
    print(target)
    return target


def models():
    import trimesh
    boxes = []
    for x, y in ((-30, -30), (30, 30), (-30, 30), (30, -30)):
        box = trimesh.creation.box([20, 20, 1])
        box.apply_translation([x, y, 0.5])
        boxes.append(box)
    FOUR.parent.mkdir(parents=True, exist_ok=True)
    trimesh.util.concatenate(boxes).export(FOUR)
    print(FOUR, sha(FOUR))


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


def archive_identity():
    """EVOLVE-03 archived task identity versus the current files (legacy evidence check)."""
    run = next((ROOT / 'headless_results' / 'evolve_03').glob('*/ev3-81380b430bad92a9'), None)
    if run is None:
        return {'status': 'ARCHIVE_MISSING'}
    tasks = json.loads((run / 'TASK_IDENTITY.json').read_text(encoding='utf-8'))['tasks']
    task = next(iter(tasks.values()))['task']
    sys.path.insert(0, str(ACTIVE))
    from core.machine import motion_5d as m5
    now = {'evolve_deposition': sha(ACTIVE / 'core/learning/evolve_deposition.py'),
           **{k: sha(ACTIVE / f'core/slicing/{k}.py') for k in task['deposition_algorithm_sha256']},
           'engine': m5.engine_sha256()}
    archived = {'evolve_deposition': task['evolve_deposition_sha256'],
                **task['deposition_algorithm_sha256'],
                'engine': task['machine']['engine_sha256']}
    rows = {k: {'archived': archived[k], 'now': now[k], 'equal': archived[k] == now[k]}
            for k in archived}
    return {'run': str(run.relative_to(ROOT)), 'files': rows,
            'status': 'MATCH' if all(r['equal'] for r in rows.values())
            else 'LEGACY_IDENTITY_MISMATCH (pre-existing at HEAD; PATH-REVALIDATE-01 PLANNED)'}


def audit():
    rel = {f: f'versions/v2.0.12/source/{f}' for f in REUSED}
    reused = {f: {'head': head_sha(r), 'now': sha(ROOT / r)} for f, r in rel.items()}
    for row in reused.values():
        row['unchanged'] = row['head'] == row['now']
    data = {
        'reused_modules': reused,
        'all_reused_unchanged': all(r['unchanged'] for r in reused.values()),
        'config_v1_2_sha256': sha(CONFIG),
        'live_importers': {k: importers(m) for k, m in KERNELS.items()},
        'degrees_of_freedom': {
            'seam (start = end vertex) of each closed contour': 'LEGAL; PATH-BRIDGE via 02B '
            'PathIR anchors (EVOLVE-03 SeamProblem)',
            'order of independent same-layer islands': 'LEGAL in GLOBAL_ROUTE_V1 by '
            're-sequencing the PATH-BRIDGE plan (fresh travel certificates, chronological '
            're-evaluation); NOT expressible in build_deposition_path itself (original '
            'contour order is part of its input contract)',
            'order inside an island (outer / holes)': 'FIXED (original relative order kept)',
            'layer order': 'FIXED',
            'contour direction / winding': 'FIXED (nesting depth: outer CCW, hole CW)',
            'travel interpolation': 'FIXED (direct JOINT_LINEAR_5D, 02.7.6B certificate)',
            'travel between fixed endpoints (lifts / waypoints)': 'NOT VARIED (EVOLVE-02B: '
            'direct contour-to-contour travel already optimal, NOT_IMPROVED)',
            'multi-layer windows': 'kernel only; live validator rejects Z-changing travel '
            '(TRAVEL_METRIC_UNSUPPORTED), no bead-on-bead support model',
            'planar slicer (core/slicer.py, M07 PLANAR_SEAM_V1)': 'NOT wired: no certified '
            'travel model; default path unchanged',
        },
        'objective': {'version': 'M17_E0_TRAVEL_XY_V1', 'units': 'mm',
                      'definition': 'sum of plate-frame XY lengths of the E=0 travel legs '
                                    'between consecutive contour seams (LOD-0 vertices)',
                      'not': ['machine time', 'safety margin', 'certified continuity']},
    }
    data['evolve_03_archive_identity'] = archive_identity()
    write('audit.json', data)
    print(json.dumps({k: v for k, v in data.items() if k != 'reused_modules'}, indent=1))
    print('all reused unchanged:', data['all_reused_unchanged'])


def real(profile_name=None):
    sys.path.insert(0, str(ACTIVE))
    from core.learning import evolve_deposition as ed
    from core.learning import global_route as gr
    from core.machine import motion_5d as m5
    engine = m5.engine_for(profile_name)
    cases = [('demo_two_towers.stl (repository)', MODELS / 'demo_two_towers.stl'),
             ('demo_torus.stl (repository)', MODELS / 'demo_torus.stl'),
             ('demo_four_towers.stl (generated, task_math_17 models)', FOUR)]
    rows = []
    for name, path in cases:
        t0 = time.perf_counter()
        sp = ed.SeamProblem(ed.TaskSpec(str(path), PROCESS), engine=engine)
        rp = gr.RouteProblem(sp)
        setup = time.perf_counter() - t0
        seam_only = sp.travel_optimum()
        out = rp.optimize()
        result = out['result']
        rows.append({
            'model': name, 'stl_sha256': sha(path), 'task_sha256': sp.task_sha256,
            'contours': [len(p) for p in sp.points], 'islands': rp.islands,
            'precedence': sorted(list(p) for p in rp.instance.precedence),
            'status': out['status'], 'method': out['method'], 'optimality': out['optimality'],
            'admissible_orders': out['admissible_orders'],
            'orders_evaluated': out.get('orders_evaluated'),
            'improving_candidates': out.get('improving_candidates'),
            'validations': [{'order': v['order'], 'seams': v['seams'],
                             'geometric_mm': v['geometric_mm'],
                             'status': v['validation']['status'],
                             'reason': v['validation']['reason'],
                             'objective_mm': v['validation']['objective_mm'],
                             'seconds': v['validation'].get('seconds')}
                            for v in out.get('validations', [])],
            'baseline': {'order': out['baseline']['order'], 'seams': out['baseline']['seams'],
                         'geometric_mm': out['baseline']['geometric_mm'],
                         'validated': {k: out['baseline']['validation'].get(k) for k in (
                             'status', 'reason', 'objective_mm', 'min_certified_slack_mm',
                             'record_sha256', 'volume_mm3', 'filament_mm')}},
            'seam_only_evolve03_dp_mm': seam_only['travel_mm'],
            'result': {'order': result['order'], 'seams': result['seams'],
                       'geometric_mm': result['geometric_mm'], 'origin': result['origin'],
                       'validated': {k: (result.get('validation') or {}).get(k) for k in (
                           'status', 'reason', 'objective_mm', 'min_certified_slack_mm',
                           'record_sha256', 'volume_mm3', 'filament_mm', 'route_transform',
                           'travel_workpiece')}},
            'setup_seconds': round(setup, 2), 'optimize_seconds': out['seconds'],
        })
        print(name, out['status'], out['baseline']['geometric_mm'], '→',
              result['geometric_mm'], f"(seam-only {seam_only['travel_mm']})")
    data = {'version': gr.VERSION, 'objective_version': gr.OBJECTIVE_VERSION,
            'profile': engine.profile.name, 'config_sha256': engine.identity['config_sha256'],
            'machine_identity': dict(engine.identity), 'process': PROCESS,
            'global_route_py_sha256': sha(ACTIVE / 'core/learning/global_route.py'),
            'cases': rows,
            'peak_rss_mb': round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 1)}
    write('real.json', data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('models', 'audit', 'real'))
    parser.add_argument('--profile', help='Gépprofil a real futáshoz. Alap: FIVEAXIS_MACHINE_PROFILE vagy config-v1.2.')
    args = parser.parse_args()
    if args.command == 'real':
        real(args.profile)
    elif args.profile is not None:
        parser.error('--profile a real futáshoz adható meg.')
    else:
        {'models': models, 'audit': audit}[args.command]()


if __name__ == '__main__':
    main()
