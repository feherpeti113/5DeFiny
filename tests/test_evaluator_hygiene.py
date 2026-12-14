"""TASK-MATH-16B: evaluator hygiene – explicit material kernel on private world copies,
atomic material-cache invalidation after a failed append, non-finite head rejection."""

import copy
import math
from pathlib import Path
import sys
import unittest

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    import numpy as np
    from core.machine import collision as col
    from core.machine import machine_profiles as mp
    from core.machine import path_point_evaluator as ppe
    from core.machine.kinematics import MachineSimulator

REF, CAND = 'SPATIAL_HASH_V0', 'MATERIAL_CANDIDATE_INDEX_V1'
FINGERPRINTS = {'legacy': '6d8f4e74d4bd442fc3f5', 'config-v1.2': '66edf433018d5d1aa76e'}
UNDER_HEAD = ((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))          # penetrates the heater block
FAR = ((-30.0, 20.0, 0.25), (-29.0, 20.0, 0.25))           # clear of the head


def level_machine():
    machine = MachineSimulator()
    machine.apply_local_target(np.array([0.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
    return machine


def world(kernel):
    w = col.CollisionWorld()
    w.material_index_kernel = kernel
    return w


def rows(report):
    return ([c.kind for c in report.contacts], report.minimum_distance_mm, report.collided)


def cell_count(w):
    index = w._material_cache.get('index')
    if index is None:
        return None
    return len(index.cells) if hasattr(index, 'cells') else len(index)


class PrivateCopyTest(unittest.TestCase):
    def test_private_copy_keeps_explicit_kernel_and_fingerprint(self):
        for name in ('legacy', 'config-v1.2'):
            base = mp.load_active_profile(name).world
            for kernel in (REF, CAND):
                w = copy.copy(base)
                w.material_index_kernel = kernel
                dup = w.private_copy()
                self.assertEqual(dup.material_index_kernel, kernel)
                self.assertIsNot(dup._material_cache, w._material_cache)
                self.assertEqual(ppe.world_fingerprint(dup), FINGERPRINTS[name])
            plain = base.private_copy()                 # nothing explicit: class default
            self.assertNotIn('material_index_kernel', vars(plain))
            self.assertEqual(plain.material_index_kernel, CAND)

    def test_evaluator_private_copy_uses_explicit_kernel(self):
        seen = []
        original = col.CollisionWorld.check_pose

        def spy(self, *args, **kwargs):
            seen.append(self.material_index_kernel)
            return original(self, *args, **kwargs)
        material = ppe.MaterialState([UNDER_HEAD, FAR])
        results = {}
        col.CollisionWorld.check_pose = spy
        try:
            for kernel in (REF, CAND):
                seen.clear()
                evaluator = ppe.PathPointEvaluator(MachineSimulator(), world(kernel),
                                                   declared_absent=ppe.GEOMETRY_COMPONENTS,
                                                   use_cache=False)
                first = evaluator.evaluate(ppe.EvaluationRequest((20.0, 0.0, 0.0),
                                                                 (0.0, 0.0, 1.0)), material)
                state = ppe.MachineState(first.motors, first.head_world)
                second = evaluator.evaluate(ppe.EvaluationRequest(
                    (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), previous_state=state), material)
                self.assertEqual(set(seen), {kernel})       # pose and every motion sample
                results[kernel] = [(r.status, r.minimum_distance_mm, r.collision_kinds)
                                   for r in (first, second)]
        finally:
            col.CollisionWorld.check_pose = original
        self.assertEqual(results[REF], results[CAND])
        self.assertEqual(results[REF][1][0], ppe.COLLISION)


class FailedAppendTest(unittest.TestCase):
    def test_failed_append_discards_cache_and_corrected_retry_rebuilds(self):
        machine = level_machine()
        for kernel in (REF, CAND):
            w = world(kernel)
            segments = [((-5.0 + i, 0.0, 0.25), (-4.0 + i, 0.0, 0.25)) for i in range(4)]
            self.assertFalse(w.check_pose(machine, deposited_segments=segments,
                                          check_future=False).collided)
            self.assertEqual(cell_count(w), 4)
            segments += [UNDER_HEAD, ((0.0, 0.0, 8.0), (math.nan, 0.0, 8.0))]
            with self.assertRaises(ValueError):
                w.check_pose(machine, deposited_segments=segments, check_future=False)
            self.assertEqual(w._material_cache, {})          # nothing partial survives
            with self.assertRaises(ValueError):              # still invalid: still an error
                w.check_pose(machine, deposited_segments=segments, check_future=False)
            segments[-1] = ((3.0, 0.0, 0.25), (4.0, 0.0, 0.25))     # corrected in place
            retry = w.check_pose(machine, deposited_segments=segments, check_future=False)
            fresh = world(kernel).check_pose(machine, deposited_segments=list(segments),
                                             check_future=False)
            self.assertEqual(rows(retry), rows(fresh), kernel)
            self.assertEqual(rows(retry)[0], ['heater_block_deposited_material'])  # once
            self.assertEqual(cell_count(w), len(segments))   # no duplicated prefix

    def test_invalid_segment_shapes_and_documented_reset(self):
        machine = level_machine()
        for kernel in (REF, CAND):
            for bad in ([((0.0, 0.0), (1.0, 0.0))],                       # 2D points
                        [((0.0, 0.0, math.inf), (1.0, 0.0, 0.25))],
                        [((0.0, -math.inf, 0.25), (1.0, 0.0, 0.25))]):
                w = world(kernel)
                with self.assertRaises(ValueError):
                    w.check_pose(machine, deposited_segments=bad, check_future=False)
                self.assertEqual(w._material_cache, {})
            # a non-append edit is outside the cache contract: reset_material_cache()
            w = world(kernel)
            segments = [FAR]
            self.assertFalse(w.check_pose(machine, deposited_segments=segments,
                                          check_future=False).collided)
            segments[0] = UNDER_HEAD
            w.reset_material_cache()
            self.assertTrue(w.check_pose(machine, deposited_segments=segments,
                                         check_future=False).collided)


class NonFiniteHeadTest(unittest.TestCase):
    def test_each_axis_nan_and_infinities_rejected_before_any_decision(self):
        for kernel in (REF, CAND):
            for axis in 'xyz':
                for value in (math.nan, math.inf, -math.inf):
                    for material in ([UNDER_HEAD], [FAR], None):
                        machine = level_machine()
                        setattr(machine.head, axis, value)
                        w = world(kernel)
                        with self.assertRaisesRegex(ValueError, 'Kinematikai pózhiba'):
                            w.check_pose(machine, deposited_segments=material,
                                         check_future=False)
                        self.assertEqual(w._material_cache, {})     # no index was built
                        with self.assertRaisesRegex(ValueError, 'Kinematikai pózhiba'):
                            w._head_geometry(machine)

    def test_finite_reference_cases_unchanged_for_both_kernels(self):
        machine = level_machine()
        out = {}
        for kernel in (REF, CAND):
            w = world(kernel)
            out[kernel] = [rows(w.check_pose(machine, deposited_segments=m, check_future=False))
                           for m in ([FAR], [UNDER_HEAD], None)]
        self.assertEqual(out[REF], out[CAND])
        self.assertFalse(out[REF][0][2])
        self.assertTrue(out[REF][1][2])
        self.assertFalse(out[REF][2][2])

    def test_check_motion_rejects_nonfinite_and_keeps_valid_result(self):
        a, b = level_machine(), level_machine()
        a.apply_local_target(np.array([-40.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
        b.apply_local_target(np.array([40.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
        reports = []
        for kernel in (REF, CAND):
            for head in (np.array([math.nan, 0.0, 0.0]), np.array([0.0, math.inf, 0.0]),
                         np.array([0.0, 0.0, -math.inf])):
                with self.assertRaises(ValueError):
                    world(kernel).check_motion(copy.deepcopy(b), a.bed.motors.copy(),
                                               b.bed.motors.copy(), a.nozzle_position(), head,
                                               deposited_segments=[UNDER_HEAD],
                                               check_future=False)
            report = world(kernel).check_motion(
                copy.deepcopy(b), a.bed.motors.copy(), b.bed.motors.copy(),
                a.nozzle_position(), b.nozzle_position(), deposited_segments=[UNDER_HEAD],
                check_future=False)
            reports.append(rows(report) + (report.sampled_states,))
        self.assertEqual(reports[0], reports[1])
        self.assertTrue(reports[0][2])                       # interior collision kept

    def test_evaluator_never_safe_on_nonfinite_head(self):
        for kernel in (REF, CAND):
            for value in (math.nan, math.inf, -math.inf):
                evaluator = ppe.PathPointEvaluator(MachineSimulator(), world(kernel),
                                                   declared_absent=ppe.GEOMETRY_COMPONENTS,
                                                   use_cache=False)
                solve = evaluator._solve_kinematics

                def poisoned(request, coverage, solve=solve, value=value):
                    base, scratch = solve(request, coverage)
                    if scratch is not None:
                        scratch.head.y = value
                    return base, scratch
                evaluator._solve_kinematics = poisoned
                result = evaluator.evaluate(ppe.EvaluationRequest((0.0, 0.0, 0.0),
                                                                  (0.0, 0.0, 1.0)),
                                            ppe.MaterialState([FAR]))
                self.assertNotIn(result.status, (ppe.SAFE,))
                self.assertNotEqual(result.collision_status, ppe.CLEAR)
                self.assertEqual(result.status, ppe.UNREACHABLE)


CHILD_CASES = ('PrivateCopyTest', 'FailedAppendTest', 'NonFiniteHeadTest')


class ActiveEvaluatorHygieneTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_evaluator_hygiene(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveEvaluatorHygieneTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveEvaluatorHygieneTests, CHILD_CASES)
