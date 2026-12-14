"""TASK-04: shared evaluator for the cube test, the sphere test and STL paths."""
import copy
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import trimesh

from core.path import PathPoint, PathSegment
from core.slicer import generate_planar_segments

try:
    from .calibration import calibration_mesh, generate_calibration_path
    from .calibration_sweep import run_calibration_sweep
    from .collision import Aabb, CollisionWorld
    from .kinematics import MachineSimulator, TriPointBed
    from .meshpoint_limits import MeshPointGrid, MeshPointLimits
    from . import path_point_evaluator as ppe
except ImportError:  # unittest discovery from this directory
    from calibration import calibration_mesh, generate_calibration_path
    from calibration_sweep import run_calibration_sweep
    from collision import Aabb, CollisionWorld
    from kinematics import MachineSimulator, TriPointBed
    from meshpoint_limits import MeshPointGrid, MeshPointLimits
    import path_point_evaluator as ppe


FULL = ('machine_structure', 'gantry')  # declared absent => SAFE possible
UP = (0.0, 0.0, 1.0)


def machine_state(machine):
    return (machine.bed.motors.copy(),
            (machine.gantry.x, machine.gantry.y, machine.gantry.a, machine.gantry.b),
            (machine.head.x, machine.head.y, machine.head.z))


def assert_state_equal(test, before, after):
    np.testing.assert_array_equal(before[0], after[0])
    test.assertEqual(before[1], after[1])
    test.assertEqual(before[2], after[2])


def small_cube_path():
    return generate_calibration_path(calibration_mesh(), layer_height=50.0,
                                     spacing_mm=50.0, tilt_step_deg=15.0,
                                     azimuth_step_deg=90.0)


def small_stl_segments():
    mesh = trimesh.creation.box(extents=(6.0, 6.0, 1.0))
    return generate_planar_segments(mesh, layer_height=0.5, infill=20.0,
                                    include_travel=True, path_step_mm=2.0)


class DeterminismTests(unittest.TestCase):
    def test_same_input_same_result(self):
        requests = [
            ppe.EvaluationRequest((10.0, 0.0, 0.0), UP),
            ppe.EvaluationRequest((40.0, 40.0, 0.0), ppe.normal_from_angles(30.0, 45.0)),
            ppe.EvaluationRequest((0.0, 0.0, 400.0), UP),
            ppe.EvaluationRequest((5.0, 0.0, 0.0), UP,
                                  previous_state=ppe.MachineState((0.0, 0.0, 0.0),
                                                                  (150.0, 150.0, 0.0))),
        ]
        material = ppe.MaterialState([((0.0, 0.0, 0.25), (3.0, 0.0, 0.25))])
        first = [ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(),
                                        declared_absent=FULL).evaluate(r, material)
                 for r in requests]
        second_eval = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(),
                                             declared_absent=FULL)
        second = [second_eval.evaluate(r, material) for r in requests]
        cached = [second_eval.evaluate(r, material) for r in requests]
        for a, b, c in zip(first, second, cached):
            self.assertEqual(a.comparable(), b.comparable())
            self.assertTrue(c.from_cache)
            self.assertEqual(a.comparable(), c.comparable())
        self.assertEqual(second_eval.computed, len(requests))

    def test_cache_disabled_recomputes_identically(self):
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(),
                                           declared_absent=FULL, use_cache=False)
        request = ppe.EvaluationRequest((12.0, -7.0, 3.0), ppe.normal_from_angles(20.0, 200.0))
        a, b = evaluator.evaluate(request), evaluator.evaluate(request)
        self.assertFalse(b.from_cache)
        self.assertEqual(a.comparable(), b.comparable())


class SharedKinematicRuleTests(unittest.TestCase):
    def test_cube_sphere_and_stl_requests_solve_identically(self):
        path = small_cube_path()
        index = next(i for i in range(len(path.targets))
                     if path.targets[i].nx != 0.0)
        target = path.targets[index]
        normal = (target.nx, target.ny, target.nz)
        local = (target.x, target.y, target.z)
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(),
                                           use_cache=False)
        cube = evaluator.evaluate(ppe.calibration_request(target, index))
        sphere = evaluator.evaluate(ppe.surface_sample_request(local, normal))
        point = PathPoint(0, *local, *normal)
        stl = ppe.evaluate_path_segments(
            [PathSegment('external_perimeter', (point,), layer_id=0)], evaluator).results[0]
        for other in (sphere, stl):
            self.assertEqual(cube.status, other.status)
            self.assertEqual(cube.kinematic_status, other.kinematic_status)
            self.assertEqual(cube.motors, other.motors)
            self.assertEqual(cube.head_world, other.head_world)
            self.assertEqual(cube.cache_key, other.cache_key)
        # And identical to the simulator's own solver on a fresh machine.
        reference = MachineSimulator()
        solved = reference.apply_local_target(np.array(local), np.array(normal))
        np.testing.assert_array_equal(np.array(cube.motors), solved['motors'])

    def test_cube_evaluation_matches_batch_calibration_sweep(self):
        path = small_cube_path()
        sweep = run_calibration_sweep(path, MachineSimulator())
        report = ppe.evaluate_calibration_path(
            path, ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld()))
        kin = report.kinematic_counts
        self.assertEqual(sweep['kinematic_ok'], kin.get(ppe.KINEMATIC_OK, 0))
        self.assertEqual(sweep['status_counts'].get('ACTUATOR_LIMIT', 0),
                         kin.get(ppe.ACTUATOR_LIMIT, 0))
        self.assertEqual(sweep['total_points'], len(report.results))

    def test_downward_normal_is_unreachable_for_all_sources(self):
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld())
        sphere = evaluator.evaluate(ppe.surface_sample_request((0, 0, 10), (0, 0.3, -1)))
        manual = evaluator.evaluate(ppe.EvaluationRequest((0, 0, 10), (0, 0.3, -1)))
        self.assertEqual(sphere.status, ppe.UNREACHABLE)
        self.assertEqual(manual.kinematic_status, ppe.SURFACE_INACCESSIBLE)


class ActuatorLimitTests(unittest.TestCase):
    def evaluate(self, z, machine=None):
        evaluator = ppe.PathPointEvaluator(machine or MachineSimulator(),
                                           CollisionWorld(), declared_absent=FULL)
        return evaluator.evaluate(ppe.EvaluationRequest((0.0, 0.0, z), UP))

    def test_z_limits_are_minus_50_to_plus_300(self):
        # With a level bed and nozzle Z=0, Z1=Z2=Z3 equals the local target Z.
        for z in (-50.0, 0.0, 300.0):
            result = self.evaluate(z)
            self.assertTrue(result.kinematic_ok, (z, result.kinematic_error))
            np.testing.assert_allclose(result.motors, (z, z, z), atol=1e-9)
        for z in (-50.001, 300.001):
            result = self.evaluate(z)
            self.assertEqual(result.status, ppe.UNREACHABLE)
            self.assertEqual(result.kinematic_status, ppe.ACTUATOR_LIMIT)
            self.assertIsNone(result.motors)

    def test_wider_configuration_is_still_capped(self):
        machine = MachineSimulator(bed=TriPointBed(actuator_min=-500.0, actuator_max=1000.0))
        self.assertEqual(self.evaluate(300.001, machine).status, ppe.UNREACHABLE)
        self.assertEqual(self.evaluate(-50.001, machine).status, ppe.UNREACHABLE)

    def test_all_reachable_cube_samples_stay_in_range(self):
        report = ppe.evaluate_calibration_path(
            small_cube_path(), ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld()))
        reachable = [r for r in report.results if r.kinematic_ok]
        self.assertTrue(reachable)
        for result in reachable:
            self.assertTrue(all(-50.0 <= m <= 300.0 for m in result.motors))
        self.assertTrue(any(r.kinematic_status == ppe.ACTUATOR_LIMIT for r in report.results))


class MissingGeometryTests(unittest.TestCase):
    def test_default_world_never_reports_safe(self):
        report = ppe.evaluate_calibration_path(
            small_cube_path(), ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld()))
        self.assertNotIn(ppe.SAFE, report.status_counts)
        self.assertGreater(report.missing_geometry_counts['machine_structure'], 0)
        self.assertGreater(report.missing_geometry_counts['gantry'], 0)
        clear = [r for r in report.results if r.collision_status == ppe.CLEAR]
        self.assertTrue(clear)
        self.assertTrue(all(r.status == ppe.UNKNOWN for r in clear))

    def test_no_collision_world_is_unknown(self):
        result = ppe.PathPointEvaluator(MachineSimulator(), None).evaluate(
            ppe.EvaluationRequest((0.0, 0.0, 0.0), UP))
        self.assertTrue(result.kinematic_ok)
        self.assertEqual(result.status, ppe.UNKNOWN)
        self.assertEqual(result.collision_status, ppe.NOT_CHECKED)

    def test_collision_stays_collision_with_missing_geometry(self):
        material = ppe.MaterialState([((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))])
        result = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld()).evaluate(
            ppe.EvaluationRequest((0.0, 0.0, 0.0), UP), material)
        self.assertEqual(result.status, ppe.COLLISION)
        self.assertIn('heater_block', result.collision_component)
        self.assertIn('heater_block_deposited_material', result.collision_kinds)

    def test_measured_structure_and_declared_gantry_allow_safe(self):
        world = CollisionWorld(machine_structure_bounds=(
            Aabb(np.array([500.0, 500.0, -10.0]), np.array([510.0, 510.0, 10.0])),))
        coverage = ppe.geometry_coverage(world, ('gantry',))
        self.assertEqual(coverage['machine_structure'], ppe.MODELED)
        result = ppe.PathPointEvaluator(MachineSimulator(), world,
                                        declared_absent=('gantry',)).evaluate(
            ppe.EvaluationRequest((0.0, 0.0, 0.0), UP))
        self.assertEqual(result.status, ppe.SAFE)

    def test_target_mismatch_is_not_safe(self):
        class Drifting(MachineSimulator):
            def apply_local_target(self, *args, **kwargs):
                result = super().apply_local_target(*args, **kwargs)
                self.set_head_xy(self.head.x + 0.01, self.head.y)
                return result

        result = ppe.PathPointEvaluator(Drifting(), CollisionWorld(),
                                        declared_absent=FULL).evaluate(
            ppe.EvaluationRequest((0.0, 0.0, 0.0), UP))
        self.assertEqual(result.status, ppe.UNKNOWN)
        self.assertEqual(result.kinematic_status, ppe.TARGET_MISMATCH)


class MachineStateIsolationTests(unittest.TestCase):
    def test_evaluations_do_not_change_machine_or_world(self):
        machine = MachineSimulator()
        machine.bed.set_tilt(5.0, 30.0)
        machine.set_head_xy(120.0, 140.0)
        machine.head.z = 3.0
        world = CollisionWorld()
        world_before = copy.deepcopy(world.__dict__)
        before = machine_state(machine)
        evaluator = ppe.PathPointEvaluator(machine, world, declared_absent=FULL)
        material = ppe.MaterialState([((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))])
        evaluator.evaluate(ppe.EvaluationRequest((0.0, 0.0, 0.0), UP))
        evaluator.evaluate(ppe.EvaluationRequest((0.0, 0.0, 400.0), UP))
        evaluator.evaluate(ppe.EvaluationRequest((0.0, 0.0, 0.0), UP), material)
        evaluator.evaluate(ppe.EvaluationRequest(
            (20.0, 0.0, 0.0), ppe.normal_from_angles(10.0, 90.0),
            previous_state=ppe.MachineState.from_machine(machine)))
        ppe.evaluate_calibration_path(small_cube_path(), evaluator, indices=range(40))
        ppe.evaluate_path_segments(small_stl_segments()[:6], evaluator)
        assert_state_equal(self, before, machine_state(machine))
        self.assertEqual(world_before.keys(), world.__dict__.keys())
        self.assertEqual(world._material_cache, {})

    def test_meshpoint_limits_evaluate_point_restores_actuators(self):
        machine = MachineSimulator()
        machine.bed.motors[:] = [10.0, 12.0, 11.0]
        before = machine_state(machine)
        limits = MeshPointLimits(MeshPointGrid(), machine)
        limits.evaluate_point(np.array([0.0, 0.0, 0.0]), tilt_deg=15.0, azimuth_deg=90.0)
        assert_state_equal(self, before, machine_state(machine))


class MaterialAndCacheTests(unittest.TestCase):
    def test_neighbourhood_material_gives_same_report_as_all_material(self):
        machine = MachineSimulator()
        world = CollisionWorld()
        moves = [((x, y, 0.25), (x + 2.0, y, 0.25))
                 for x in np.arange(-60.0, 60.0, 4.0) for y in (-30.0, 0.0, 30.0)]
        material = ppe.MaterialState(moves)
        evaluator = ppe.PathPointEvaluator(machine, world, declared_absent=FULL,
                                           use_cache=False)
        for local, normal in (((0.0, 0.0, 0.0), UP),
                              ((40.0, 0.0, 0.5), ppe.normal_from_angles(8.0, 0.0))):
            result = evaluator.evaluate(ppe.EvaluationRequest(local, normal), material)
            probe = copy.deepcopy(machine)
            probe.apply_local_target(np.array(local), np.array(normal))
            full = CollisionWorld().check_pose(
                probe, deposited_segments=material.as_segments(), check_future=False)
            self.assertEqual(result.minimum_distance_mm, full.minimum_distance_mm)
            self.assertEqual(result.status == ppe.COLLISION, full.collided)
        # Motion check: swept neighbourhood vs all material.
        prev = copy.deepcopy(machine)
        prev.apply_local_target(np.array((-30.0, 0.0, 0.0)), np.array(UP))
        state = ppe.MachineState.from_machine(prev)
        result = evaluator.evaluate(ppe.EvaluationRequest(
            (30.0, 0.0, 0.0), UP, previous_state=state), material)
        end = copy.deepcopy(machine)
        end.apply_local_target(np.array((30.0, 0.0, 0.0)), np.array(UP))
        full = CollisionWorld().check_motion(
            copy.deepcopy(end), state.motors, end.bed.motors.copy(), state.head_world,
            end.nozzle_position(), deposited_segments=material.as_segments(),
            check_future=False)
        self.assertEqual(result.minimum_distance_mm, full.minimum_distance_mm)
        self.assertEqual(result.sampled_states, full.sampled_states)

    def test_material_change_invalidates_only_affected_results(self):
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(),
                                           declared_absent=FULL)
        near = ppe.EvaluationRequest((0.0, 0.0, 0.0), UP)
        far = ppe.EvaluationRequest((80.0, 80.0, 0.0), UP)
        material = ppe.MaterialState()
        first_near = evaluator.evaluate(near, material)
        evaluator.evaluate(far, material)
        self.assertEqual(first_near.status, ppe.SAFE)
        material.add_move((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))  # under the heater block
        again_near = evaluator.evaluate(near, material)
        again_far = evaluator.evaluate(far, material)
        self.assertFalse(again_near.from_cache)
        self.assertNotEqual(first_near.cache_key, again_near.cache_key)
        self.assertEqual(again_near.status, ppe.COLLISION)
        self.assertTrue(again_far.from_cache)

    def test_bridge_invalidation_marks_grid_records(self):
        limits = MeshPointLimits(MeshPointGrid(), MachineSimulator())
        bridge = ppe.MeshpointLimitsBridge(limits)
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(),
                                           bridge=bridge, declared_absent=FULL)
        evaluator.evaluate(ppe.EvaluationRequest((0.0, 0.0, 0.0), UP))
        evaluator.evaluate(ppe.EvaluationRequest((80.0, 80.0, 0.0), UP))
        self.assertEqual(bridge.query_point((0.0, 0.0, 0.0)).status, ppe.SAFE)
        dropped = bridge.invalidate_material_change(
            [((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))], evaluator.material_radius())
        self.assertEqual(dropped, 1)
        record = bridge.query_point((0.0, 0.0, 0.0))
        self.assertFalse(record.valid)
        self.assertEqual(record.status, ppe.UNKNOWN)
        self.assertTrue(bridge.query_point((80.0, 80.0, 0.0)).valid)

    def test_cube_safe_reused_only_under_identical_conditions(self):
        world = CollisionWorld()
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), world, declared_absent=FULL)
        path = small_cube_path()
        index = 0
        target = path.targets[index]
        cube = evaluator.evaluate(ppe.calibration_request(target, index))
        self.assertEqual(cube.status, ppe.SAFE)
        local = (target.x, target.y, target.z)
        normal = (target.nx, target.ny, target.nz)
        static_stl = evaluator.evaluate(ppe.EvaluationRequest(
            local, normal, motion_type='PERIMETER', source='stl'))
        self.assertTrue(static_stl.from_cache)
        self.assertEqual(static_stl.meta['source'], 'stl')
        moving = evaluator.evaluate(ppe.EvaluationRequest(
            local, normal, source='stl',
            previous_state=ppe.MachineState((0.0, 0.0, 0.0), (150.0, 150.0, 0.0))))
        self.assertFalse(moving.from_cache)
        with_material = evaluator.evaluate(ppe.EvaluationRequest(local, normal, source='stl'),
                                           ppe.MaterialState([((local[0], local[1], local[2] + 30.0),
                                                               (local[0] + 1, local[1], local[2] + 30.0))]))
        self.assertFalse(with_material.from_cache)
        changed_world = ppe.PathPointEvaluator(
            MachineSimulator(), CollisionWorld(head_cover_size=(30.0, 30.0, 24.0)),
            bridge=evaluator.bridge, declared_absent=FULL)
        self.assertFalse(changed_world.evaluate(ppe.calibration_request(target, index)).from_cache)
        changed_machine = ppe.PathPointEvaluator(
            MachineSimulator(bed=TriPointBed(actuator_max=200.0)), world,
            bridge=evaluator.bridge, declared_absent=FULL)
        self.assertFalse(changed_machine.evaluate(ppe.calibration_request(target, index)).from_cache)


class StlIntegrationTests(unittest.TestCase):
    def test_slicer_output_is_unchanged_and_metadata_preserved(self):
        segments = small_stl_segments()
        snapshot = copy.deepcopy(segments)
        report = ppe.evaluate_path_segments(
            segments, ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(),
                                             declared_absent=FULL))
        self.assertEqual(segments, snapshot)
        # The generator itself is untouched: a fresh run yields the same path
        # (segment_id comes from a process-wide counter, so it is excluded).
        def shape(items):
            return [(s.kind, s.points, s.island_id, s.layer_id, s.motion_type,
                     s.extruding) for s in items]
        self.assertEqual(shape(segments), shape(small_stl_segments()))
        self.assertEqual(len(report.results), sum(len(s.points) for s in segments))
        position = 0
        for segment in segments:
            for index, point in enumerate(segment.points):
                meta = report.results[position].meta
                self.assertEqual(meta['layer_id'], segment.layer_id)
                self.assertEqual(meta['segment_id'], segment.segment_id)
                self.assertEqual(meta['island_id'], segment.island_id)
                self.assertEqual(meta['motion_type'], segment.motion_type)
                self.assertEqual(meta['extruding'], segment.extruding)
                self.assertEqual(meta['surface_normal'], (point.nx, point.ny, point.nz))
                self.assertEqual(meta['point_index'], index)
                position += 1
        self.assertEqual(report.status_counts, {ppe.SAFE: len(report.results)})
        self.assertEqual(set(report.by_motion_type), {'PERIMETER', 'INFILL', 'TRAVEL'})

    def test_motion_type_filters(self):
        segments = small_stl_segments()
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(),
                                           declared_absent=FULL)
        full = ppe.evaluate_path_segments(segments, evaluator)
        for motion in ('PERIMETER', 'INFILL', 'TRAVEL'):
            expected = sum(len(s.points) for s in segments if s.motion_type == motion)
            only = ppe.evaluate_path_segments(segments, evaluator, motion_types={motion})
            self.assertEqual(len(only.results), expected)
            self.assertTrue(all(r.meta['motion_type'] == motion for r in only.results))
            self.assertEqual(len(full.filter({motion})), expected)
        travel = full.filter({'TRAVEL'})
        self.assertTrue(all(not r.meta['extruding'] for r in travel))

    def test_deposited_material_is_seen_by_later_points(self):
        layer0 = tuple(PathPoint(0, x, 0.0, 8.0) for x in (-2.0, 0.0, 2.0))
        layer1 = (PathPoint(1, 0.0, 0.0, 0.0),)
        segments = [PathSegment('external_perimeter', layer0, layer_id=0),
                    PathSegment('travel', layer1, layer_id=1)]
        report = ppe.evaluate_path_segments(
            segments, ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(),
                                             declared_absent=FULL), check_motion=False)
        self.assertEqual(report.results[0].status, ppe.SAFE)
        self.assertEqual(report.results[-1].status, ppe.COLLISION)


class BridgeTests(unittest.TestCase):
    def test_grid_write_only_for_grid_aligned_points_and_jsonl_roundtrip(self):
        limits = MeshPointLimits(MeshPointGrid(), MachineSimulator())
        bridge = ppe.MeshpointLimitsBridge(limits)
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(),
                                           bridge=bridge)
        evaluator.evaluate(ppe.EvaluationRequest((3.0, 4.0, 0.0), UP))
        evaluator.evaluate(ppe.EvaluationRequest((3.4, 4.0, 0.0), UP))
        record = bridge.query_point((3.0, 4.0, 0.0))
        self.assertEqual(record.status, ppe.UNKNOWN)  # missing frame/gantry
        self.assertEqual(record.motor_z1_mm, 0.0)
        self.assertEqual(len(bridge.results), 2)
        self.assertEqual(limits.grid.point_count(), 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = bridge.save_jsonl(Path(tmp) / 'verified.jsonl')
            restored = ppe.MeshpointLimitsBridge()
            self.assertEqual(restored.load_jsonl(path), 2)
        for key, result in bridge.results.items():
            self.assertEqual(result.comparable(), restored.results[key].comparable())

    def test_config_change_invalidates_grid(self):
        limits = MeshPointLimits(MeshPointGrid(), MachineSimulator())
        bridge = ppe.MeshpointLimitsBridge(limits)
        ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(), bridge=bridge,
                               declared_absent=FULL).evaluate(
            ppe.EvaluationRequest((1.0, 1.0, 0.0), UP))
        self.assertTrue(bridge.query_point((1.0, 1.0, 0.0)).valid)
        other = MachineSimulator(bed=TriPointBed(platform_width=120.0))
        ppe.PathPointEvaluator(other, CollisionWorld(), bridge=bridge,
                               declared_absent=FULL).evaluate(
            ppe.EvaluationRequest((9.0, 9.0, 0.0), UP))
        self.assertFalse(bridge.query_point((1.0, 1.0, 0.0)).valid)


class CalibrationReportTests(unittest.TestCase):
    def test_report_separates_categories(self):
        report = ppe.evaluate_calibration_path(
            small_cube_path(), ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld()))
        summary = report.summary()
        self.assertEqual(sum(summary['kinematic_reachability'].values()), summary['samples'])
        self.assertEqual(sum(summary['collision'].values()), summary['samples'])
        self.assertIn('machine_structure', summary['missing_geometry'])
        self.assertEqual(summary['computation_errors'], 0)
        self.assertLess(summary['max_position_error_mm'], ppe.POSITION_TOLERANCE_MM)
        self.assertLess(summary['max_orientation_error_deg'], ppe.ORIENTATION_TOLERANCE_DEG)
        # Calibration samples stay as generated: non-extruding, segment ids kept.
        self.assertTrue(all(r.meta['source'] == 'cube' and not r.meta['extruding']
                            for r in report.results))
        self.assertTrue(all(str(r.meta['segment_id']).startswith('calibration:')
                            for r in report.results))


if __name__ == '__main__':
    unittest.main()
