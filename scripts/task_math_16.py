"""TASK-MATH-16 – Geometric and collision kernels: scoped evidence.

Commands (write into ``headless_results/task_math_16/``):

  evidence   G0 kernel inventory (source lines), config-v1.2 hash and Z datum, the
             selected improvement (MATERIAL_CANDIDATE_INDEX_V1) against the reference
             spatial hash: identical evaluator results and a short timing on one small
             fixed path per profile (cells built vs indexed), world fingerprints,
             unchanged certified motion-bound sources (hash vs pre-change manifest)
             and the actual consumer status of the M12–M15 kernels. Active source only.
  coverage   parse the single major-regression log (regression.log): per-suite counts,
             results, skips, failures, and the MATH-01–16 test files behind each
             discovery wrapper (static AST test-method counts, no re-run).
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_16'
ACTIVE = ROOT / 'versions' / (
    'v' + (ROOT / 'VERSION').read_text(encoding='utf-8').strip()) / 'source'
CONFIG = ACTIVE.parent / 'config' / 'fiveaxis_machine_geometry_v1_2.json'

TASK_ID = 'TASK-MATH-16'
TASK_TITLE = 'Geometriai és ütközési kernelek'
TASK_STATUS = 'Kész (G0–G3; MATERIAL_CANDIDATE_INDEX_V1 élő alapértelmezés, referencia elérhető)'
PREREQUISITES = tuple(f'TASK-MATH-{number:02d}' for number in range(1, 16)) + ('TASK-MATH-11B',)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def find(path, pattern):
    lines = (ACTIVE / path).read_text(encoding='utf-8').splitlines()
    return [i + 1 for i, line in enumerate(lines) if re.search(pattern, line)]


def pre_manifest():
    rows = {}
    for line in (OUT / 'manifest_pre.txt').read_text(encoding='utf-8').splitlines():
        digest, path = line.split(None, 1)
        rows[path.strip()] = digest
    return rows


def evidence():
    sys.path.insert(0, str(ACTIVE))
    import numpy as np
    import trimesh
    from core import slicer
    from core.machine import collision as col
    from core.machine import machine_profiles as mp
    from core.machine import path_point_evaluator as ppe

    data = {'task': TASK_ID, 'kernel': col.MATERIAL_INDEX_CANDIDATE,
            'reference_kernel': col.MATERIAL_INDEX_REFERENCE,
            'default_kernel': col.CollisionWorld.material_index_kernel,
            'python': sys.version.split()[0], 'numpy': np.__version__}

    data['g0_kernel_inventory'] = {
        'collision.Aabb (distance_to, overlaps)': find('core/machine/collision.py', r'^class Aabb'),
        'collision.MaterialSpatialIndex (reference broad phase)':
            find('core/machine/collision.py', r'^class MaterialSpatialIndex'),
        'collision.CollisionWorld._material_index (rebuilt per pose/sample)':
            find('core/machine/collision.py', r'def _material_index'),
        'collision._triangle_intersects_aabb (SAT, ±1e-9)':
            find('core/machine/collision.py', r'def _triangle_intersects_aabb'),
        'collision._mesh_contact_volume (all faces, GUI future STL only)':
            find('core/machine/collision.py', r'def _mesh_contact_volume'),
        'collision.check_motion (SAMPLED, not certified)':
            find('core/machine/collision.py', r'def check_motion'),
        'machine_geometry.triangles_intersect / triangle_distances (exact)':
            find('core/machine/machine_geometry.py', r'def triangle(s_intersect|_distances)'),
        'machine_geometry._pair_distance (triangle-AABB broad phase + exact)':
            find('core/machine/machine_geometry.py', r'def _pair_distance'),
        'boundary_search.box_distance (exact OBB)': find('core/machine/boundary_search.py',
                                                         r'^def box_distance'),
        'motion_transition.box_distance_fast / _overlap_fast (duplicate fast OBB)':
            find('core/machine/motion_transition.py', r'^def (box_distance_fast|_overlap_fast)'),
        'motion_bound GEOM_BOUND_V2 (certified, interval)':
            find('core/machine/motion_bound.py', r"^BOUND_VERSION"),
        'motion_5d_bound GEOM_BOUND_5D (certified)': find('core/machine/motion_5d_bound.py',
                                                         r'GEOM_BOUND_5D'),
        'deposition_geometry (uses MaterialSpatialIndex, unchanged)':
            find('core/slicing/deposition_geometry.py', r'MaterialSpatialIndex'),
        'path_point_evaluator.material_influence_radius':
            find('core/machine/path_point_evaluator.py', r'def material_influence_radius')}

    # --- Z datum (config-v1.2) ----------------------------------------------------------------
    profile = mp.load_active_profile(mp.CONFIG_V1_2)
    bed = profile.machine.bed
    level = []
    for z in (7.0, 20.0):
        state = bed.forward_kinematics([z, z, z])
        level.append({'actuator_mm': z, 'plate_top_world_z_mm': float(
            profile.model_to_world(state.reference_point_world)[2])})
    tilted = bed.inverse_kinematics(-120.0, 20.0, 30.0)
    data['z_datum'] = {
        'config_sha256': sha(CONFIG),
        'limits_mm': profile.config.data['z_actuators']['limits_mm'],
        'plate_top_above_ball_joint_center_mm':
            profile.config.data['bed']['plate_top_above_ball_joint_center_mm'],
        'level_fk': level,
        'normal_offset_at_20deg_mm': float(np.dot(
            tilted.reference_point_world - tilted.platform_joints_world.mean(axis=0),
            tilted.normal)),
        'status': 'NUMERICALLY_CONSISTENT (not a physical datum validation)',
        'world_frame': profile.config.data['coordinate_convention']['world_frame']}

    # --- improvement: identical results, short timing ----------------------------------------
    mesh = trimesh.creation.box(extents=(60.0, 60.0, 2.0))
    segments = slicer.generate_planar_segments(mesh, layer_height=1.0, infill=20.0,
                                               path_step_mm=2.0, include_travel=True)[:15]
    counts = {'indexed': 0, 'built': 0, 'queries': 0}
    original_query = col.MaterialCandidateIndex.query

    def counting_query(self, volume):
        counts['queries'] += 1
        return original_query(self, volume)
    rows = []
    for name in (mp.LEGACY, mp.CONFIG_V1_2):
        outcome = {}
        for kernel in (col.MATERIAL_INDEX_REFERENCE, col.MATERIAL_INDEX_CANDIDATE):
            col.CollisionWorld.material_index_kernel = kernel
            col.MaterialCandidateIndex.query = counting_query
            counts.update(indexed=0, built=0, queries=0)
            created = []
            original_init = col.MaterialCandidateIndex.__init__

            def tracking_init(self, *a, **k):
                original_init(self, *a, **k)
                created.append(self)
            col.MaterialCandidateIndex.__init__ = tracking_init
            try:
                prof = mp.load_active_profile(name)
                evaluator = ppe.PathPointEvaluator(prof.machine, prof.world,
                                                   declared_absent=ppe.GEOMETRY_COMPONENTS,
                                                   use_cache=False)
                start = time.perf_counter()
                report = ppe.evaluate_path_segments(segments, evaluator, check_motion=True)
                elapsed = time.perf_counter() - start
            finally:
                col.MaterialCandidateIndex.__init__ = original_init
                col.MaterialCandidateIndex.query = original_query
                col.CollisionWorld.material_index_kernel = col.MATERIAL_INDEX_CANDIDATE
            outcome[kernel] = {
                'seconds': elapsed,
                'results': [dataclasses.astuple(r) for r in report.results],
                'status': dict(report.status_counts) if hasattr(report, 'status_counts')
                else dict(getattr(report, 'counts', {})),
                'indexed_cells': sum(len(i) for i in created),
                'exact_cells_built': sum(i.built for i in created),
                'indexes': len(created), 'queries': counts['queries']}
        ref, cand = outcome[col.MATERIAL_INDEX_REFERENCE], outcome[col.MATERIAL_INDEX_CANDIDATE]
        rows.append({'profile': name, 'points': len(ref['results']),
                     'identical_results': ref['results'] == cand['results'],
                     'reference_seconds': ref['seconds'], 'candidate_seconds': cand['seconds'],
                     'speedup': ref['seconds'] / cand['seconds'],
                     'candidate_indexes': cand['indexes'], 'candidate_queries': cand['queries'],
                     'candidate_indexed_cells': cand['indexed_cells'],
                     'candidate_exact_cells_built': cand['exact_cells_built']})
    data['improvement'] = {
        'fixture': '60 x 60 x 2 mm box, layer 1.0 mm, infill 20 %, path step 2 mm, travel, '
                   'first 15 segments, check_motion=True, use_cache=False',
        'note': 'single short run per kernel; wall-clock is indicative only',
        'rows': rows}

    data['fingerprints'] = {}
    for name in (mp.LEGACY, mp.CONFIG_V1_2):
        world = mp.load_active_profile(name).world
        data['fingerprints'][name] = ppe.world_fingerprint(world)

    pre = pre_manifest()
    unchanged = {}
    for rel in ('machine/motion_bound.py', 'machine/motion_5d_bound.py', 'machine/motion_5d.py',
                'machine/motion_transition.py', 'machine/machine_geometry.py',
                'machine/boundary_search.py', 'machine/kinematics.py',
                'machine/path_point_evaluator.py', 'slicing/deposition_geometry.py'):
        path = f'versions/v2.0.12/source/core/{rel}'
        unchanged[rel] = {'pre': pre.get(path), 'now': sha(ROOT / path),
                          'unchanged': pre.get(path) == sha(ROOT / path)}
    data['certified_and_related_sources'] = unchanged
    data['collision_py'] = {'pre': pre.get('versions/v2.0.12/source/core/machine/collision.py'),
                            'now': sha(ACTIVE / 'core/machine/collision.py')}

    core = ACTIVE / 'core'
    sources = {str(p.relative_to(ACTIVE)): p.read_text(encoding='utf-8')
               for p in core.rglob('*.py') if '/test_' not in str(p) and '__pycache__' not in str(p)}
    consumers = {}
    for module in ('adaptive_integration', 'path_subdivision', 'kinematic_jacobian',
                   'orientation_interpolation'):
        pattern = re.compile(rf'^\s*(from\s+\S+\s+import\s+.*\b{module}\b|import\s+\S*{module}\b)',
                             re.M)
        consumers[module] = sorted(path for path, text in sources.items()
                                   if pattern.search(text) and not path.endswith(f'{module}.py'))
    data['m12_m15_consumers'] = {
        'importers': consumers,
        'note': 'orientation_interpolation imports kinematic_jacobian (M15 → M14 diagnostic, '
                'kernel-internal); no live engine module imports any M12–M15 kernel'}

    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / 'evidence.json'
    target.write_text(json.dumps(data, indent=1) + '\n', encoding='utf-8')
    print(target)
    print(json.dumps({'improvement': [{k: r[k] for k in ('profile', 'points', 'identical_results',
                                                       'reference_seconds', 'candidate_seconds',
                                                       'candidate_indexed_cells',
                                                       'candidate_exact_cells_built')}
                                      for r in rows],
                      'fingerprints': data['fingerprints'],
                      'certified_unchanged': all(v['unchanged'] for v in unchanged.values()),
                      'consumers': consumers}, indent=1))


MATH_TEST_FILES = {
    'M01': 'test_planar_layer_height.py', 'M02': 'test_planar_contour_topology.py',
    'M03': 'test_model_identity.py', 'M04': 'test_slice_cache_identity.py',
    'M05': 'test_planar_infill.py', 'M06': 'test_extrusion_math.py',
    'M07': 'test_seam_selection.py', 'M08': 'test_triangle_index.py',
    'M09': 'test_point_grid.py', 'M10': 'test_perimeter_offset.py',
    'M11': 'test_layer_alignment.py', 'M11B': 'test_geometry_preserving_alignment.py',
    'M12': 'test_adaptive_integration.py', 'M13': 'test_path_subdivision.py',
    'M14': 'test_kinematic_jacobian.py', 'M15': 'test_orientation_interpolation.py',
    'M16': 'test_material_candidate_index.py'}


def _test_methods(path):
    import ast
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
    """Parse the single regression log; static test counts behind the wrappers."""
    log = (OUT / 'regression.log').read_text(encoding='utf-8', errors='replace')
    suites = {}
    current = None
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
    summary = [line for line in log.splitlines() if re.match(r'^(pipeline|machine|learning): ', line)]
    skipped = len(re.findall(r' \.\.\. skipped', log))
    failures = re.findall(r'^(FAIL|ERROR): (\S+) \((\S+)\)', log, re.M)
    wrappers = {}
    for task, name in MATH_TEST_FILES.items():
        path = ROOT / 'tests' / name
        classes = _test_methods(path)
        wrapper = [c for c in classes if c.startswith('Active')]
        direct = {c: n for c, n in classes.items() if not c.startswith('Active')}
        test_id = None
        if wrapper:
            method = [m for m in re.findall(r'^(test_active_\w+) \(' + re.escape(name[:-3]) + r'\.'
                                            + wrapper[0] + r'\) \.\.\. (\w+)', log, re.M)]
            test_id = method[0] if method else None
        else:
            hits = re.findall(r'^\w+ \(' + re.escape(name[:-3]) + r'\.\w+\) \.\.\. (\w+)', log, re.M)
            test_id = ('direct', len(hits), sorted(set(hits)))
        wrappers[task] = {'file': f'tests/{name}', 'wrapper_class': wrapper[0] if wrapper else None,
                          'tests_behind_wrapper_or_direct': sum(direct.values()),
                          'per_class': direct, 'log_entry': test_id}
    data = {'suites': suites, 'runner_summary': summary, 'skipped': skipped,
            'failures': [list(f) for f in failures], 'math_coverage': wrappers}
    target = OUT / 'regression_summary.json'
    target.write_text(json.dumps(data, indent=1) + '\n', encoding='utf-8')
    print(target)
    print(json.dumps({k: v for k, v in data.items() if k != 'math_coverage'}, indent=1))
    for task, row in wrappers.items():
        print(task, row['file'], row['tests_behind_wrapper_or_direct'], row['log_entry'])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('evidence', 'coverage'))
    args = parser.parse_args()
    if args.command == 'evidence':
        evidence()
    else:
        coverage()


if __name__ == '__main__':
    main()
