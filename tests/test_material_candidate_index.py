"""TASK-MATH-16: MATERIAL_CANDIDATE_INDEX_V1 returns exactly the reference spatial-hash result."""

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
# world fingerprints recorded before the change (headless_results/task_math_16/state_pre.txt)
FINGERPRINTS = {'legacy': '6d8f4e74d4bd442fc3f5', 'config-v1.2': '66edf433018d5d1aa76e'}


def world_with(kernel, base=None):
    world = copy.copy(base) if base is not None else col.CollisionWorld()
    world.material_index_kernel = kernel
    world._material_cache = {}
    return world


def cell_rows(cells):
    return [(c.label, c.volume.minimum.tobytes(), c.volume.maximum.tobytes()) for c in cells]


def report_rows(report):
    return (tuple((c.kind, c.object_a, c.object_b, c.volume.minimum.tobytes(),
                   c.volume.maximum.tobytes()) for c in report.contacts),
            report.minimum_distance_mm, report.sampled_states, report.collided)


def moves(rng, count, spread, z=0.25, scale=1.0):
    start = rng.uniform(-spread, spread, size=(count, 3)) * scale
    start[:, 2] = z
    end = start + rng.uniform(-3.0, 3.0, size=(count, 3))
    end[:, 2] = z
    return [(a, b) for a, b in zip(start, end)]


class IndexEquivalenceTest(unittest.TestCase):
    def test_query_identical_on_random_and_adversarial_sets(self):
        rng = np.random.default_rng(16)
        profiles = [mp.load_active_profile(n).machine for n in ('legacy', 'config-v1.2')]
        checked = returned = 0
        for machine in profiles:
            bed = machine.bed
            for tilt, az in ((0.0, 0.0), (7.0, 33.0), (19.0, 250.0)):
                z = bed.inverse_kinematics(-120.0, tilt, az).actuators
                transform = bed.build_plate_transform(motors=z)
                pad = np.array([0.25, 0.25, 0.125])
                for cs in (4.0, 1.0):
                    grid = np.arange(-6.0, 6.0 + cs, 2 * cs)          # bucket-aligned coordinates
                    sets = [[(m[0], m[1]) for m in moves(rng, 120, 40.0)],
                            [((x, y, 0.0), (x + cs, y, 0.0)) for x in grid for y in grid],
                            [((1e5 + x, -1e5, 3.0), (1e5 + x, -1e5 + cs, 3.0)) for x in grid],
                            [((x, x, 0.5), (x, x, 0.5)) for x in grid]]          # zero length
                    for material in sets:
                        ref = col.MaterialSpatialIndex((), cs)
                        cand = col.MaterialCandidateIndex(transform, pad, cs)
                        for a, b in material:
                            local = np.asarray([a, b], dtype=float)
                            world = transform.local_to_world(local)
                            volume = col.Aabb.from_points(world)
                            ref.add(col.MaterialCell(col.Aabb(volume.minimum - pad,
                                                              volume.maximum + pad), 'm'))
                            cand.add_local(local, 'm')
                        points = transform.local_to_world(np.asarray([m[0] for m in material]))
                        for center in points[::5]:
                            for size in ((cs, cs, cs), (3 * cs, 2 * cs, 4 * cs), (0.0, 0.0, 0.0)):
                                box = col.Aabb.from_center_size(center, size)
                                a = cell_rows(ref.query(box))
                                b = cell_rows(cand.query(box))
                                self.assertEqual(a, b)
                                checked += 1
                                returned += len(a)
        self.assertGreater(checked, 400)
        self.assertGreater(returned, 0)

    def test_single_points_support_and_irregular(self):
        machine = MachineSimulator()
        transform = machine.bed.build_plate_transform()
        for kernel in (REF, CAND):
            world = world_with(kernel)
            index = world._material_index(
                transform, deposited_points=[(0.0, 0.0, 0.5), (4.0, 4.0, 0.5)],
                support_points=[(1.0, 1.0, 0.1)])
            rows = cell_rows(index.query(col.Aabb.from_center_size(
                transform.local_to_world(np.array([0.0, 0.0, 0.5])), (10, 10, 10))))
            if kernel == REF:
                reference = rows
        self.assertEqual(rows, reference)
        self.assertEqual({r[0] for r in rows}, {'deposited_material', 'support_material'})


class WorldEquivalenceTest(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(7)

    def test_check_pose_contacts_touching_and_clearance(self):
        machine = MachineSimulator()
        machine.apply_local_target(np.array([0.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
        base = col.CollisionWorld()
        heater = base._head_geometry(machine)['heater_block']
        top = float(machine.bed.build_plate_transform().world_to_local(
            np.array([0.0, 0.0, heater.minimum[2]]))[2]) - base.deposited_height_mm / 2
        cases = {
            'clear': [((-5.0, 0.0, 0.25), (5.0, 0.0, 0.25))],
            'touching': [((-1.0, 0.0, top), (1.0, 0.0, top))],             # face contact
            'just_below': [((-1.0, 0.0, top - 1e-9), (1.0, 0.0, top - 1e-9))],
            'penetrating': [((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))],
            'parallel_near': [((-30.0, y, 2.0), (30.0, y, 2.0)) for y in (5.99, 6.0, 6.01)],
            'random': moves(self.rng, 400, 40.0, z=1.0),
        }
        statuses = {}
        for name, material in cases.items():
            reports = [world_with(k).check_pose(machine, deposited_segments=material,
                                                 check_future=False) for k in (REF, CAND)]
            self.assertEqual(report_rows(reports[0]), report_rows(reports[1]), name)
            statuses[name] = reports[0].collided
        self.assertTrue(statuses['penetrating'])
        self.assertTrue(statuses['touching'])
        self.assertFalse(statuses['clear'])

    def test_check_motion_interior_collision_and_reverse(self):
        machine = MachineSimulator()
        material = [((-1.0, 0.0, 8.0), (1.0, 0.0, 8.0))]       # under the head mid-way
        a, b = copy.deepcopy(machine), copy.deepcopy(machine)
        a.apply_local_target(np.array([-40.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
        b.apply_local_target(np.array([40.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
        for start, end in ((a, b), (b, a)):
            reports = []
            for kernel in (REF, CAND):
                probe = copy.deepcopy(end)
                reports.append(world_with(kernel).check_motion(
                    probe, start.bed.motors.copy(), end.bed.motors.copy(),
                    start.nozzle_position(), end.nozzle_position(),
                    deposited_segments=material, check_future=False))
            self.assertEqual(report_rows(reports[0]), report_rows(reports[1]))
            self.assertTrue(reports[0].collided)                    # interior, ends clear
            for end_state in (start, end):
                self.assertFalse(world_with(CAND).check_pose(
                    copy.deepcopy(end_state), deposited_segments=material,
                    check_future=False).collided)

    def test_incremental_cache_and_profiles(self):
        for name in ('legacy', 'config-v1.2'):
            profile = mp.load_active_profile(name)
            self.assertEqual(ppe.world_fingerprint(profile.world), FINGERPRINTS[name])
            machine = profile.machine
            machine.apply_local_target(np.array([5.0, 5.0, 0.0]),
                                       np.array(ppe.normal_from_angles(6.0, 40.0)),
                                       nozzle_z=0.0 if name == 'legacy' else -40.0)
            growing = {REF: [], CAND: []}
            worlds = {k: world_with(k, profile.world) for k in (REF, CAND)}
            for kernel in (REF, CAND):
                self.assertEqual(ppe.world_fingerprint(worlds[kernel]), FINGERPRINTS[name])
            for step in range(6):
                new = moves(self.rng, 50, 30.0, z=0.25 + step)
                rows = []
                for kernel in (REF, CAND):
                    growing[kernel].extend(new)
                    rows.append(report_rows(worlds[kernel].check_pose(
                        machine, deposited_segments=growing[kernel], check_future=False)))
                self.assertEqual(rows[0], rows[1], (name, step))

    def test_nonfinite_and_unknown_kernel(self):
        machine = MachineSimulator()
        bad = [((0.0, 0.0, 0.25), (math.nan, 0.0, 0.25))]
        messages = []
        for kernel in (REF, CAND):
            with self.assertRaises(ValueError) as ctx:
                world_with(kernel).check_pose(machine, deposited_segments=bad, check_future=False)
            messages.append(str(ctx.exception))
        self.assertEqual(messages[0], messages[1])
        with self.assertRaises(ValueError):
            world_with('NOPE').check_pose(machine, deposited_segments=bad, check_future=False)

    def test_evaluator_path_identical(self):
        material = ppe.MaterialState(
            [((x, y, 0.25), (x + 2.0, y, 0.25)) for x in np.arange(-40.0, 40.0, 4.0)
             for y in (-20.0, 0.0, 20.0)])
        up = (0.0, 0.0, 1.0)
        requests = [ppe.EvaluationRequest((0.0, 0.0, 0.0), up),
                    ppe.EvaluationRequest((30.0, 10.0, 0.5), ppe.normal_from_angles(8.0, 120.0))]
        for name in ('legacy', 'config-v1.2'):
            profile = mp.load_active_profile(name)
            rows = []
            for kernel in (REF, CAND):
                col.CollisionWorld.material_index_kernel = kernel
                try:
                    evaluator = ppe.PathPointEvaluator(profile.fresh_machine(), profile.world,
                                                       declared_absent=ppe.GEOMETRY_COMPONENTS,
                                                       use_cache=False)
                    first = evaluator.evaluate(requests[0], material)
                    state = ppe.MachineState(first.motors, first.head_world)
                    second = evaluator.evaluate(ppe.EvaluationRequest(
                        requests[1].local_xyz, requests[1].normal, previous_state=state), material)
                    rows.append([(r.status, r.minimum_distance_mm, r.sampled_states,
                                  r.collision_kinds, r.cache_key) for r in (first, second)])
                finally:
                    col.CollisionWorld.material_index_kernel = CAND
            self.assertEqual(rows[0], rows[1], name)


CHILD_CASES = ('IndexEquivalenceTest', 'WorldEquivalenceTest')


class ActiveMaterialCandidateIndexTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_material_candidate_index(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveMaterialCandidateIndexTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveMaterialCandidateIndexTests, CHILD_CASES)
