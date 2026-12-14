"""TASK-MATH-16B – bounded evaluator hygiene (CHECKPOINT-03 findings F2–F4).

Command (writes ``headless_results/task_math_16b/<label>.json``):

  repro --label before|after   reproduce the three findings on the ACTIVE source
      F2  an explicitly selected ``material_index_kernel`` on a CollisionWorld instance
          versus the evaluator's private world copy (``dataclasses.replace``);
      F3  the incremental material cache after a failed append (non-finite segment) and
          a retry with the same list object after correcting it in place, for both kernels;
      F4  a non-finite head position (NaN, +Inf, -Inf in X, Y, Z) at ``check_pose`` and
          the evaluator's private copy path, plus a finite reference pose.

The script only observes; it never edits source. ``--root`` may point at a ``git archive``
export to observe another tree.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_16b'

TASK_ID = 'TASK-MATH-16B'
TASK_TITLE = 'Kiértékelő-higiénia (F2–F4)'
TASK_STATUS = 'Kész (javítás + célzott tesztek)'
PREREQUISITES = ('TASK-MATH-16', 'TASK-CHECKPOINT-03')

REF, CAND = 'SPATIAL_HASH_V0', 'MATERIAL_CANDIDATE_INDEX_V1'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def cells(index):
    """Number of material cells held by either index kind (None when nothing is cached)."""
    if index is None:
        return None
    return len(index.cells) if hasattr(index, 'cells') else len(index)


def outcome(fn):
    """Call fn(); return ('OK', value) or ('ValueError', message)."""
    try:
        return 'OK', fn()
    except ValueError as exc:
        return 'ValueError', str(exc)


def pose_row(report):
    return {'collided': bool(report.collided), 'contacts': [c.kind for c in report.contacts],
            'minimum_distance_mm': report.minimum_distance_mm}


def repro(root, label):
    source = root / 'versions' / ('v' + (root / 'VERSION').read_text().strip()) / 'source'
    sys.path.insert(0, str(source))
    import numpy as np
    from core.machine import collision as col
    from core.machine import path_point_evaluator as ppe
    from core.machine.kinematics import MachineSimulator

    data = {'label': label, 'source': str(source.relative_to(root)),
            'collision_py_sha256': sha(source / 'core/machine/collision.py'),
            'path_point_evaluator_py_sha256': sha(source / 'core/machine/path_point_evaluator.py')}

    # ---- F2: explicit kernel on an instance vs the evaluator's private copy ----------
    world = col.CollisionWorld()
    world.material_index_kernel = REF
    seen = []
    original = col.CollisionWorld.check_pose

    def spy(self, *args, **kwargs):
        seen.append(self.material_index_kernel)
        return original(self, *args, **kwargs)
    col.CollisionWorld.check_pose = spy
    try:
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), world,
                                           declared_absent=ppe.GEOMETRY_COMPONENTS,
                                           use_cache=False)
        material = ppe.MaterialState([((-1.0, 0.0, 0.25), (1.0, 0.0, 0.25))])
        result = evaluator.evaluate(ppe.EvaluationRequest((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
                                    material)
    finally:
        col.CollisionWorld.check_pose = original
    data['F2'] = {
        'instance_kernel': world.material_index_kernel,
        'replace_copy_kernel': dataclasses.replace(world).material_index_kernel,
        'evaluator_private_copy_kernels': sorted(set(seen)),
        'evaluator_status': result.status,
        'class_default': col.CollisionWorld.material_index_kernel,
        'world_fingerprint': ppe.world_fingerprint(world),
    }

    # ---- F3: failed append + in-place correction, same list object -------------------
    machine = MachineSimulator()
    machine.apply_local_target(np.array([0.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
    f3 = {}
    for kernel in (REF, CAND):
        w = col.CollisionWorld()
        w.material_index_kernel = kernel
        good = [((-5.0 + i, 0.0, 0.25), (-4.0 + i, 0.0, 0.25)) for i in range(4)]
        segments = list(good)
        first = outcome(lambda: pose_row(w.check_pose(machine, deposited_segments=segments,
                                                      check_future=False)))
        # one batch of two new segments: a valid one under the head, then a non-finite one
        segments.append(((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0)))
        segments.append(((0.0, 0.0, 8.0), (math.nan, 0.0, 8.0)))
        failed = outcome(lambda: pose_row(w.check_pose(machine, deposited_segments=segments,
                                                       check_future=False)))
        cache = w._material_cache
        after_fail = {'cached': 'index' in cache, 'segment_count': cache.get('segment_count'),
                      'indexed_cells': cells(cache.get('index'))}
        segments[-1] = ((3.0, 0.0, 0.25), (4.0, 0.0, 0.25))           # corrected in place
        retry = outcome(lambda: pose_row(w.check_pose(machine, deposited_segments=segments,
                                                      check_future=False)))
        cache = w._material_cache
        after_retry = {'segment_count': cache.get('segment_count'),
                       'indexed_cells': cells(cache.get('index'))}
        fresh = col.CollisionWorld()
        fresh.material_index_kernel = kernel
        reference = pose_row(fresh.check_pose(machine, deposited_segments=list(segments),
                                              check_future=False))
        f3[kernel] = {'first': first, 'failed_append': failed, 'cache_after_failure': after_fail,
                      'retry_after_in_place_fix': retry, 'cache_after_retry': after_retry,
                      'fresh_world_on_corrected_list': reference,
                      'retry_equals_fresh': retry[0] == 'OK' and retry[1] == reference,
                      'expected_cells': len(segments)}
    data['F3'] = f3

    # ---- F4: non-finite head position ---------------------------------------------------
    f4 = {}
    for kernel in (REF, CAND):
        rows = {}
        for axis in 'xyz':
            for value in (math.nan, math.inf, -math.inf):
                m = MachineSimulator()
                m.apply_local_target(np.array([0.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
                setattr(m.head, axis, value)
                w = col.CollisionWorld()
                w.material_index_kernel = kernel
                rows[f'{axis}={value}'] = outcome(lambda: pose_row(w.check_pose(
                    m, deposited_segments=[((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))],
                    check_future=False)))
        f4[kernel] = rows
    m = MachineSimulator()
    m.apply_local_target(np.array([0.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
    f4['finite_reference'] = {k: outcome(lambda k=k: pose_row(
        (lambda w: (setattr(w, 'material_index_kernel', k), w)[1])(col.CollisionWorld())
        .check_pose(m, deposited_segments=[((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))],
                    check_future=False))) for k in (REF, CAND)}
    # evaluator: the solved private machine copy gets a non-finite head before collisions
    for kernel in (REF, CAND):
        w = col.CollisionWorld()
        w.material_index_kernel = kernel
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), w,
                                           declared_absent=ppe.GEOMETRY_COMPONENTS,
                                           use_cache=False)
        solve = evaluator._solve_kinematics

        def poisoned(request, coverage, solve=solve):
            base, scratch = solve(request, coverage)
            if scratch is not None:
                scratch.head.x = math.nan
            return base, scratch
        evaluator._solve_kinematics = poisoned
        res = evaluator.evaluate(ppe.EvaluationRequest((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
                                 ppe.MaterialState([((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))]))
        f4[f'evaluator_nan_head_{kernel}'] = {'status': res.status,
                                              'collision_status': res.collision_status,
                                              'reason': res.reason}
    data['F4'] = f4
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('repro',))
    parser.add_argument('--label', required=True)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    data = repro(args.root.resolve(), args.label)
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / f'repro_{args.label}.json'
    target.write_text(json.dumps(data, indent=1, default=str) + '\n', encoding='utf-8')
    print(target)
    print(json.dumps(data, indent=1, default=str))


if __name__ == '__main__':
    main()
