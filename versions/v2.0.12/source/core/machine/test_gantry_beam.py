"""TASK-02.6.1: CoreXY beam geometry, head offset and travel (config-v1.2).

Corrected 2026-11-24 (legacy motion is the right one): beam 420 (X) × 20 (Y) ×
20 (Z) mm, long axis X (Z1–Z2 direction), fixed in X, travels in Y with the
head, symmetric about the machine middle X line (world X 210);
head_y = beam_y − 10; head X on the beam −210 … +210 mm (world 0 … 420).
"""
import copy
from dataclasses import replace
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

try:
    from . import machine_config as mc
    from . import machine_geometry as mg
    from . import machine_profiles as mp
    from . import path_point_evaluator as ppe
    from .kinematics import MachineSimulator
except ImportError:  # unittest discovery from this directory
    import machine_config as mc
    import machine_geometry as mg
    import machine_profiles as mp
    import path_point_evaluator as ppe
    from kinematics import MachineSimulator

LEGACY_MACHINE_FINGERPRINT = '15270318703e483673b9'
LEGACY_WORLD_FINGERPRINT = '6d8f4e74d4bd442fc3f5'


def profile_from(data):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'cfg.json'
        path.write_text(json.dumps(data), encoding='utf-8')
        return mp.validate_profile(mp.config_profile(path))


def v12_data():
    return copy.deepcopy(mc.load_machine_config(mc.CONFIG_V1_2_PATH).data)


class BeamTest(unittest.TestCase):
    def setUp(self):
        self.profile = mp.load_active_profile(mp.CONFIG_V1_2)
        self.registry = self.profile.registry
        self.machine = self.profile.fresh_machine()

    def beam_box(self, head_x=210.0, head_y=210.0):
        self.machine.set_head_xy(head_x, head_y)
        vertices = self.registry.world_vertices(self.machine, 'corexy_beam')
        return vertices.min(axis=0), vertices.max(axis=0)


class GeometryTests(BeamTest):
    def test_1_beam_is_exactly_20_x_420_x_20(self):
        geometry = self.registry.get('corexy_beam').geometry
        np.testing.assert_allclose(geometry.local_max - geometry.local_min, (420, 20, 20))
        low, high = self.beam_box()
        np.testing.assert_allclose(high - low, (420.0, 20.0, 20.0), atol=1e-9)
        self.assertEqual(self.registry.get('corexy_beam').status, mg.APPROXIMATE)

    def test_2_long_axis_is_x_and_the_beam_never_rotates(self):
        self.assertEqual(self.registry.get('corexy_beam').beam_axis, 'x')
        self.assertEqual(self.machine.beam.axis, 'x')
        self.assertEqual(self.machine.beam.travel_axis, 'y')
        reference = None
        for x, y in ((0.0, 0.0), (420.0, 420.0), (123.4, 321.0)):
            self.machine.set_head_xy(x, y)
            vertices = self.registry.world_vertices(self.machine, 'corexy_beam')
            local = vertices - vertices.min(axis=0)
            if reference is None:
                reference = local
            np.testing.assert_allclose(local, reference, atol=1e-9)   # pure translation
            self.assertEqual(int(np.argmax(vertices.max(axis=0) - vertices.min(axis=0))), 0)

    def test_z_placement_bottom_world_minus_50(self):
        low, high = self.beam_box()
        world = self.profile.model_to_world(np.array([low, high]))
        self.assertEqual(sorted(world[:, 2].tolist()), [-70.0, -50.0])   # +Z down


class MotionTests(BeamTest):
    def test_3_head_y_is_10_mm_less_than_beam_y(self):
        for y in (0.0, 57.5, 210.0, 420.0):
            low, high = self.beam_box(head_y=y)
            beam_y = (low[1] + high[1]) / 2.0
            self.assertAlmostEqual(beam_y - y, 10.0, places=9)
            self.assertAlmostEqual(self.machine.beam_position(), beam_y, places=9)

    def test_4_beam_moves_with_the_head_in_y(self):
        low0, _ = self.beam_box(head_y=100.0)
        low1, _ = self.beam_box(head_y=300.0)
        np.testing.assert_allclose(low1 - low0, (0.0, 200.0, 0.0), atol=1e-9)

    def test_5_head_x_does_not_move_the_beam(self):
        boxes = [self.beam_box(head_x=x, head_y=150.0) for x in (0.0, 105.0, 420.0)]
        for low, high in boxes[1:]:
            np.testing.assert_allclose(low, boxes[0][0], atol=1e-12)
            np.testing.assert_allclose(high, boxes[0][1], atol=1e-12)
        np.testing.assert_allclose((boxes[0][0][0], boxes[0][1][0]), (0.0, 420.0))

    def test_6_head_reaches_both_beam_ends(self):
        beam = self.machine.beam
        self.assertEqual(beam.head_limits, (0.0, 420.0))
        for world_x, local_x in ((0.0, -210.0), (420.0, 210.0)):
            self.machine.set_head_xy(world_x, 210.0)
            self.assertEqual(beam.head_local(self.machine.head.x), local_x)
            self.assertTrue(self.machine.validate_state()[0])
        # A real target at the end: plate-local x = 210 → world x = 420.
        machine = self.profile.fresh_machine()
        machine.apply_local_target((210.0, 0.0, 0.5), (0.0, 0.0, 1.0))
        self.assertAlmostEqual(machine.head.x, 420.0, places=9)

    def test_7_beyond_the_beam_ends_is_rejected(self):
        for world_x in (-0.5, 420.5):
            self.machine.set_head_xy(world_x, 210.0)
            valid, errors = self.machine.validate_state()
            self.assertFalse(valid)
            self.assertTrue(any('kereszthíd végein túl' in e for e in errors), errors)
        machine = self.profile.fresh_machine()
        before = (machine.head.x, machine.head.y, machine.bed.motors.copy())
        with self.assertRaisesRegex(ValueError, 'kereszthíd'):
            machine.apply_local_target((211.0, 0.0, 0.5), (0.0, 0.0, 1.0))
        self.assertEqual((machine.head.x, machine.head.y), before[:2])   # rolled back
        np.testing.assert_array_equal(machine.bed.motors, before[2])

    def test_inconsistent_beam_data_is_a_profile_error(self):
        for change in ({'head_local_limits_mm': [-200.0, 200.0]},
                       {'beam_center_world_mm': 200.0},
                       {'spans_axis': 'x', 'travel_axis': 'x'}):
            data = v12_data()
            data['gantry'].update(change)
            with self.assertRaises((mp.ProfileError, ValueError), msg=change):
                profile_from(data)
        data = v12_data()
        data['corexy']['x_limits_mm'] = [0.0, 400.0]      # X travel ≠ beam ends
        with self.assertRaisesRegex(mp.ProfileError, 'X-tartománya'):
            profile_from(data)


class CollisionTests(BeamTest):
    def probe(self, gap, x_side=True):
        """10 mm block beside the beam (+Y face), far from head, plate and frame."""
        old = self.registry.get('machine_frame')
        self.machine.set_head_xy(210.0, 210.0)              # beam Y 210 … 230
        y0 = 230.0 + gap
        block = mg.box_geometry((20.0, 10.0, 10.0), (110.0, y0 + 5.0, 60.0))
        self.registry.register(replace(old, geometry=block, mount=np.eye(4),
                                       status=mg.APPROXIMATE), replace_existing=True)
        result = self.registry.check(self.machine)
        return [c for c in result.contacts
                if {c.component_a, c.component_b} == {'machine_frame', 'corexy_beam'}]

    def test_9_beam_keeps_the_5_mm_clearance(self):
        self.assertEqual(self.registry.get('corexy_beam').clearance_mm, 5.0)
        for gap, violated in ((4.9, True), (5.0, False), (5.1, False)):
            contacts = self.probe(gap)
            self.assertEqual(bool(contacts), violated, gap)
            if contacts:
                self.assertEqual(contacts[0].kind, 'component_clearance')
                self.assertAlmostEqual(contacts[0].distance_mm, gap, places=9)

    def test_head_connection_is_a_zone_not_a_blanket_exception(self):
        for part in ('head_cover', 'heater_block', 'nozzle'):
            self.assertNotIn(frozenset(('corexy_beam', part)), self.registry.allowed_contacts)
        result = self.registry.check(self.machine)
        self.assertFalse([c for c in result.contacts if 'corexy_beam' in
                          (c.component_a, c.component_b)])
        self.assertEqual({tuple(sorted(z[:2])) for z in result.zone_contacts},
                         {('corexy_beam', 'head_cover'), ('corexy_beam', 'heater_block')})
        zone = self.registry.connection_zones[frozenset(('corexy_beam', 'head_cover'))]
        self.assertEqual((zone.local_min, zone.local_max),
                         ((-15.0, 0.0, 50.0), (15.0, 20.0, 70.0)))
        # The nozzle is checked normally (48 mm below the beam, no exception).
        self.assertNotIn(frozenset(('corexy_beam', 'nozzle')), self.registry.connection_zones)

    def test_a_wrong_offset_is_a_real_collision(self):
        # Head on the other side (+10): the overlap leaves the connection zone.
        machine = self.profile.fresh_machine()
        machine.beam = replace(machine.beam, head_offset_mm=+10.0)
        kinds = {c.kind for c in self.registry.check(machine).contacts}
        self.assertIn('connection_zone_violation', kinds)
        self.assertTrue(self.profile.world.check_pose(machine).collided)

    def test_swept_beam_envelope_clears_the_frame(self):
        frame = self.profile.registry.get('machine_frame')
        machine = self.profile.fresh_machine()
        for y in (0.0, 420.0):
            machine.set_head_xy(210.0, y)
            result = self.profile.registry.check(machine)
            self.assertFalse([c for c in result.contacts
                              if 'machine_frame' in (c.component_a, c.component_b)], y)
        self.assertEqual(frame.status, mg.APPROXIMATE)


class LegacyTests(unittest.TestCase):
    def test_10_legacy_profile_and_fingerprints_are_unchanged(self):
        legacy = mp.load_active_profile(mp.LEGACY)
        self.assertIsNone(legacy.machine.beam)
        self.assertIsNone(MachineSimulator().beam)
        self.assertIsNone(legacy.machine.beam_position())
        self.assertEqual(ppe.machine_config_fingerprint(legacy.machine),
                         LEGACY_MACHINE_FINGERPRINT)
        self.assertEqual(ppe.world_fingerprint(legacy.world), LEGACY_WORLD_FINGERPRINT)
        default = mg.MachineGeometryRegistry.default(legacy.machine)
        self.assertEqual(default.connection_zones, {})
        self.assertIn(frozenset(('corexy_beam', 'head_cover')), default.allowed_contacts)


if __name__ == '__main__':
    unittest.main()
