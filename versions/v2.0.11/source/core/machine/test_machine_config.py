"""TASK-02.1 / CFG: the user's machine geometry configuration is applied safely."""
import copy
import hashlib
import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

try:
    from .collision import CollisionWorld
    from .kinematics import MachineSimulator
    from . import machine_config as mc
    from . import machine_geometry as mg
    from . import path_point_evaluator as ppe
except ImportError:  # unittest discovery from this directory
    from collision import CollisionWorld
    from kinematics import MachineSimulator
    import machine_config as mc
    import machine_geometry as mg
    import path_point_evaluator as ppe


def outcomes(items):
    return {item.key: item.outcome for item in items}


def tilted_machine(tilt_deg, azimuth_deg):
    machine = MachineSimulator()
    t, a = math.radians(tilt_deg), math.radians(azimuth_deg)
    machine.apply_local_target((0.0, 0.0, 1.0),
                               (math.sin(t) * math.cos(a), math.sin(t) * math.sin(a), math.cos(t)))
    return machine


class ConfigFileTests(unittest.TestCase):
    def test_repository_config_loads_and_is_marked_truncated(self):
        config = mc.load_machine_config()
        self.assertEqual(config.schema_version, '1.1')
        self.assertTrue(config.truncated)
        self.assertEqual(config.sha256,
                         hashlib.sha256(Path(config.path).read_bytes()).hexdigest())

    def test_invalid_configs_are_rejected(self):
        base = mc.load_machine_config().data
        broken = []
        for path, value in ((('schema_version',), '2.0'), (('units',), 'cm'),
                            (('head', 'bounding_box_mm', 'x'), -30.0),
                            (('head', 'bounding_box_mm', 'z'), float('nan')),
                            (('gantry', 'bounding_box_mm', 'y'), 'wide'),
                            (('bed', 'size_mm', 'thickness'), 0.0),
                            (('frame', 'minimum_clearance_mm'), -1.0),
                            (('z_actuators', 'positions_xy_mm'), [[0, 0], [1, 1]])):
            data = copy.deepcopy(base)
            target = data
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            broken.append((path, data))
        for path, data in broken:
            with self.subTest(path=path), self.assertRaises(ValueError):
                mc.config_from_dict(data)
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / 'bad.json'
            bad.write_text('{"schema_version": "1.1", "units": "mm",')
            with self.assertRaises(ValueError):
                mc.load_machine_config(bad)
            with self.assertRaises(ValueError):
                mc.load_machine_config(Path(tmp) / 'missing.json')


class ApplyConfigTests(unittest.TestCase):
    def setUp(self):
        self.machine = MachineSimulator()
        self.before = (self.machine.bed.points.copy(), self.machine.workspace_x,
                       self.machine.workspace_y, self.machine.bed.actuator_limits,
                       self.machine.bed.motors.copy(), self.machine.bed.level_plate_center_xy)
        self.registry, self.items, self.config = mc.registry_from_config(self.machine)

    def test_each_item_gets_the_expected_outcome(self):
        result = outcomes(self.items)
        self.assertEqual(result['head.bounding_box_mm'], mc.APPLIED)
        self.assertEqual(result['bed.size_mm.thickness'], mc.APPLIED)
        self.assertEqual(result['frame.minimum_clearance_mm'], mc.APPLIED)
        for key in ('z_actuators.positions_xy_mm', 'bed.center_world_mm',
                    'corexy.x_limits_mm', 'corexy.y_limits_mm'):
            self.assertEqual(result[key], mc.CONFLICT, key)
        for key in ('z_actuators.limits_mm', 'bed.size_mm', 'z_actuators.telescopes'):
            self.assertEqual(result[key], mc.MATCHES, key)
        for key in ('gantry.bounding_box_mm', 'head.heater_block',
                    'z_actuators.ball_joint_center_z_offset', 'corexy.head_clearance_mm'):
            self.assertEqual(result[key], mc.STORED, key)
        self.assertEqual(result['integration_notes'], mc.NOT_PROVIDED)

    def test_kinematic_profile_is_never_changed(self):
        points, wx, wy, limits, motors, level = self.before
        np.testing.assert_array_equal(self.machine.bed.points, points)
        self.assertEqual((self.machine.workspace_x, self.machine.workspace_y), (wx, wy))
        self.assertEqual(self.machine.bed.actuator_limits, limits)
        np.testing.assert_array_equal(self.machine.bed.motors, motors)
        self.assertEqual(self.machine.bed.level_plate_center_xy, level)
        self.assertEqual(ppe.world_fingerprint(CollisionWorld()), '6d8f4e74d4bd442fc3f5')

    def test_applied_geometry_is_placed_in_the_part_frames(self):
        head = self.registry.get('head_cover')
        np.testing.assert_allclose(head.geometry.local_min, (-15, -25, 10))
        np.testing.assert_allclose(head.geometry.local_max, (15, 25, 80))
        self.assertEqual((head.source.kind, head.source.sha256),
                         (mg.SRC_CONFIG, self.config.sha256))
        self.assertEqual(head.status, mg.APPROXIMATE)
        plate = self.registry.get('build_plate')
        np.testing.assert_allclose(plate.geometry.local_min, (-200, -200, -5))
        np.testing.assert_allclose(plate.geometry.local_max, (200, 200, 0))
        self.assertTrue(all(self.registry.get(cid).clearance_mm == 5.0
                            for cid in ('machine_frame', 'frame_posts')))

    def test_unusable_values_stay_missing_and_are_recorded(self):
        beam = self.registry.get('corexy_beam')
        self.assertEqual(beam.status, mg.MISSING)
        self.assertIsNone(beam.geometry)
        self.assertIn(('config.gantry.bottom_world_z_mm', -50.0), beam.reference_data)
        carriage = dict(self.registry.get('z_carriage_1').reference_data)
        self.assertEqual(carriage['config.ball_joint_z_offset_mm'], 20.0)
        self.assertIsNone(carriage['config.ball_joint_offset_sign'])
        self.assertEqual(self.registry.evolve_coverage(), {
            'head': mg.APPROXIMATE, 'build_plate': mg.APPROXIMATE,
            'gantry': mg.MISSING, 'machine_structure': mg.MISSING})
        unchecked = dict(self.registry.check(self.machine).unchecked)
        self.assertIn('corexy_beam', unchecked)
        self.assertNotEqual(self.registry.fingerprint(),
                            mg.MachineGeometryRegistry.default(self.machine).fingerprint())

    def test_head_box_hits_the_plate_only_at_steep_tilt_across_its_long_side(self):
        world = CollisionWorld(component_geometry=self.registry)
        legacy = CollisionWorld()

        def hit(machine):
            return any({c.object_a, c.object_b} == {'head_cover', 'build_plate'}
                       and c.kind == 'component_intersection'
                       for c in world.check_pose(machine).contacts)

        # Target 1 mm above the plate surface. Across Y the head is 50 mm wide:
        # at its edge the plate rises tan(t)·25 mm from 1 mm below the tip, the
        # head bottom is 10 mm above the tip → contact beyond atan(11/25) ≈ 23.7°.
        self.assertFalse(hit(tilted_machine(20.0, 90.0)))
        steep = tilted_machine(25.0, 90.0)
        self.assertTrue(hit(steep))
        self.assertFalse(legacy.check_pose(steep).collided)   # old 24 mm box missed it
        # (Tilts across X are not reachable at this point with the active Z limits.)
        result = ppe.PathPointEvaluator(MachineSimulator(), world).evaluate(
            ppe.EvaluationRequest((0.0, 0.0, 1.0), (0.0, math.sin(math.radians(25)),
                                                    math.cos(math.radians(25)))))
        self.assertEqual(result.status, ppe.COLLISION)


if __name__ == '__main__':
    unittest.main()
