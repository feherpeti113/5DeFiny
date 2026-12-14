"""TASK-02.5: 5 mm structural clearance of the v1.2 profile.

Pair rule: required gap = max(clearance_a, clearance_b) (not the sum).
Numeric tolerance: a pair violates only if distance < required - 1e-6 mm, so a
gap of exactly 5.0 mm (to within 1e-6 mm) is accepted.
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
    from .meshpoint_limits import MeshPointGrid, MeshPointLimits
except ImportError:  # unittest discovery from this directory
    import machine_config as mc
    import machine_geometry as mg
    import machine_profiles as mp
    import path_point_evaluator as ppe
    from meshpoint_limits import MeshPointGrid, MeshPointLimits

CLEARANCE = 5.0
TOLERANCE = 1e-6
LEGACY_MACHINE_FINGERPRINT = '15270318703e483673b9'
LEGACY_WORLD_FINGERPRINT = '6d8f4e74d4bd442fc3f5'
# kinematics: unchanged by clearance (TASK-02.6.1 added the beam model: was 66d084b0…)
V12_MACHINE_FINGERPRINT = 'c69fab729cff2435e904'   # beam spans X (2026-11-24)
V12_WORLD_FINGERPRINT_BEFORE = 'bc70c85bdb6fafeeea08'  # v1.2 world with 0 mm clearances
HEAD_X = 210.0
HEAD_COVER_MAX_X = HEAD_X + 15.0                       # 30×50×70 head box


def profile_from(data):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'cfg.json'
        path.write_text(json.dumps(data), encoding='utf-8')
        return mp.config_profile(path)


def v12_data():
    return copy.deepcopy(mc.load_machine_config(mc.CONFIG_V1_2_PATH).data)


def probe_registry(profile, gap, clearance=None):
    """Replace the frame with a 10 mm test block ``gap`` mm beside the head box.

    The block (fixed world part) is far from the plate (30 mm) and the bridge
    (≥ 9.9 mm), so only the head parts can come within the clearance.
    """
    registry = profile.registry
    old = registry.get('machine_frame')
    x0 = HEAD_COVER_MAX_X + gap
    block = mg.box_geometry((10.0, 20.0, 10.0), (x0 + 5.0, 210.0, 35.0))
    registry.register(replace(old, geometry=block, mount=np.eye(4), status=mg.APPROXIMATE,
                              clearance_mm=old.clearance_mm if clearance is None else clearance),
                      replace_existing=True)
    return registry


def frame_contacts(profile, gap, clearance=None):
    registry = probe_registry(profile, gap, clearance)
    machine = profile.fresh_machine()                   # home: level plate at the tip
    machine.set_head_xy(HEAD_X, 210.0)
    result = registry.check(machine)
    return [c for c in result.contacts if 'machine_frame' in (c.component_a, c.component_b)]


class ClearanceConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.profile = mp.load_active_profile(mp.CONFIG_V1_2)

    def test_every_v1_2_part_has_5_mm_and_the_rule_is_max(self):
        registry = self.profile.registry
        self.assertEqual({s.component_id: s.clearance_mm for s in registry},
                         {cid: CLEARANCE for cid in registry.ids()})
        self.assertEqual(registry.clearance_tolerance_mm, TOLERANCE)
        self.assertEqual(mg.CLEARANCE_PAIR_RULE, 'max')
        policy = self.profile.config.data['collision_clearance']
        self.assertEqual((policy['structural_clearance_mm'], policy['pair_rule']),
                         (CLEARANCE, 'max'))
        frame = dict(registry.get('machine_frame').reference_data)
        self.assertFalse(frame['derived.clearance_defaulted_to_zero'])
        items = {i.key: i for i in self.profile.items}
        self.assertEqual(items['collision_clearance.structural_clearance_mm'].outcome, mc.APPLIED)

    def test_missing_frame_geometry_is_not_invented(self):
        registry = self.profile.registry
        for cid in ('frame_posts', 'z_carriage_1', 'z_carriage_2', 'z_carriage_3',
                    'telescope_1', 'telescope_2', 'telescope_3'):
            spec = registry.get(cid)
            self.assertEqual((spec.status, spec.geometry), (mg.MISSING, None), cid)
        self.assertEqual(registry.evolve_coverage()['machine_structure'], mg.MISSING)

    def test_safe_stays_unavailable(self):
        evaluator = ppe.PathPointEvaluator(self.profile.fresh_machine(), self.profile.world)
        result = evaluator.evaluate(ppe.EvaluationRequest((0, 0, 1), (0, 0, 1)))
        self.assertEqual(result.status, ppe.UNKNOWN)
        self.assertIn('machine_structure', result.missing_geometry)
        self.assertEqual(mp.collision_safety_qualification(self.profile)['verdict'],
                         mp.NOT_QUALIFIED)

    def test_legacy_profile_is_untouched(self):
        legacy = mp.load_active_profile(mp.LEGACY)
        self.assertIsNone(legacy.world.component_geometry)
        self.assertEqual(ppe.machine_config_fingerprint(legacy.machine),
                         LEGACY_MACHINE_FINGERPRINT)
        self.assertEqual(ppe.world_fingerprint(legacy.world), LEGACY_WORLD_FINGERPRINT)
        self.assertEqual(mg.MachineGeometryRegistry.default(legacy.machine)
                         .clearance_tolerance_mm, 0.0)

    def test_invalid_policies_are_rejected(self):
        for change in ({'pair_rule': 'sum'}, {'structural_clearance_mm': -1.0},
                       {'numeric_tolerance_mm': 5.0}, {'applies_to': 'frame_only'},
                       {'planned_contact_pairs': [['nozzle']]}):
            data = v12_data()
            data['collision_clearance'].update(change)
            with self.assertRaises(ValueError, msg=change):
                mc.config_from_dict(data)
        data = v12_data()
        data['collision_clearance']['planned_contact_pairs'] = [['nozzle', 'nincs']]
        with self.assertRaisesRegex(ValueError, 'ismeretlen'):
            profile_from(data)


class ClearanceBoundaryTests(unittest.TestCase):
    """4.9 / 5.0 / 5.1 mm against the 5 mm requirement (tolerance 1e-6 mm)."""

    def contacts(self, gap, clearance=None):
        return frame_contacts(mp.load_active_profile(mp.CONFIG_V1_2), gap, clearance)

    def test_boundary(self):
        for gap, violated in ((4.9, True), (CLEARANCE - 2 * TOLERANCE, True),
                              (CLEARANCE - 0.5 * TOLERANCE, False), (5.0, False),
                              (5.1, False)):
            contacts = self.contacts(gap)
            self.assertEqual(bool(contacts), violated, gap)
            if violated:
                self.assertEqual({c.kind for c in contacts}, {'component_clearance'})
                self.assertEqual({c.required_clearance_mm for c in contacts}, {CLEARANCE})
                for contact in contacts:
                    self.assertAlmostEqual(contact.distance_mm, gap, places=9)

    def test_pair_requirement_is_the_larger_clearance_not_the_sum(self):
        # One side 0 mm: the pair still needs 5 mm (max rule).
        self.assertTrue(self.contacts(4.9, clearance=0.0))
        # Both 5 mm: a 6 mm gap is enough (a sum rule would require 10 mm).
        self.assertFalse(self.contacts(6.0))
        # Touching is an intersection regardless of the clearance.
        self.assertEqual({c.kind for c in self.contacts(0.0)}, {'component_intersection'})

    def test_collision_world_reports_the_clearance_violation(self):
        profile = mp.load_active_profile(mp.CONFIG_V1_2)
        probe_registry(profile, 4.9)
        machine = profile.fresh_machine()
        machine.set_head_xy(HEAD_X, 210.0)
        report = profile.world.check_pose(machine, check_future=False)
        self.assertTrue(report.collided)
        probe_registry(profile, 5.1)
        self.assertFalse(profile.world.check_pose(machine, check_future=False).collided)


class PlannedContactTests(unittest.TestCase):
    def test_nozzle_plate_deposition_contact_is_exempt(self):
        profile = mp.load_active_profile(mp.CONFIG_V1_2)
        self.assertIn(frozenset(('nozzle', 'build_plate')), profile.registry.allowed_contacts)
        machine = profile.fresh_machine()               # plate top exactly at the tip
        result = profile.registry.check(machine)
        self.assertFalse([c for c in result.contacts
                          if {c.component_a, c.component_b} == {'nozzle', 'build_plate'}])
        self.assertFalse(profile.world.check_pose(machine, check_future=False).collided)
        # Penetration below the tip is still caught by the separate check.
        machine.bed.set_actuators([19.0, 19.0, 19.0])
        kinds = {c.kind for c in profile.world.check_pose(machine).contacts}
        self.assertIn('nozzle_build_plate', kinds)


class FingerprintAndCacheTests(unittest.TestCase):
    def setUp(self):
        self.profile = mp.load_active_profile(mp.CONFIG_V1_2)

    def test_world_and_configuration_ids_change_but_kinematics_do_not(self):
        self.assertEqual(ppe.machine_config_fingerprint(self.profile.machine),
                         V12_MACHINE_FINGERPRINT)
        new_world = ppe.world_fingerprint(self.profile.world)
        self.assertNotEqual(new_world, V12_WORLD_FINGERPRINT_BEFORE)
        data = v12_data()
        del data['collision_clearance']
        old = profile_from(data)   # same file without the clearance section
        self.assertNotEqual(ppe.world_fingerprint(old.world), new_world)
        self.assertNotEqual(old.registry.fingerprint(), self.profile.registry.fingerprint())
        self.assertEqual(ppe.machine_config_fingerprint(old.machine), V12_MACHINE_FINGERPRINT)

    def test_learning_configuration_id_changes(self):
        # Load the learning database module from its file: in top-level test
        # discovery another ``core`` package may already be imported.
        import importlib.util
        import sys
        learning = Path(__file__).resolve().parents[1] / 'learning'
        if str(learning) not in sys.path:
            sys.path.append(str(learning))       # for its ``from records import`` fallback
        spec = importlib.util.spec_from_file_location('_task025_learning_database',
                                                      learning / 'database.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        LearningDatabase = module.LearningDatabase
        data = v12_data()
        del data['collision_clearance']
        old = profile_from(data)
        with tempfile.TemporaryDirectory() as tmp:
            db = LearningDatabase(Path(tmp) / 'db.sqlite')
            ids = [db.register_config(
                machine_fingerprint=ppe.machine_config_fingerprint(p.machine),
                world_fingerprint=ppe.world_fingerprint(p.world)) for p in (old, self.profile)]
            db.conn.close()
        self.assertNotEqual(ids[0], ids[1])

    def test_collision_checked_orientation_maps_carry_the_registry_fingerprint(self):
        machine = self.profile.fresh_machine()
        limits = MeshPointLimits(MeshPointGrid(), machine, collision_world=self.profile.world)
        limits.sampler.tilt_step_deg, limits.sampler.azimuth_step_deg = 15.0, 120.0
        omap = limits.get_orientation_map(np.array([0.0, 0.0, 1.0]))
        self.assertTrue(omap.collision_checked)
        self.assertTrue(omap.config_hash.endswith('+' + self.profile.registry.fingerprint()))
        kinematic = MeshPointLimits(MeshPointGrid(), self.profile.fresh_machine())
        kinematic.sampler.tilt_step_deg, kinematic.sampler.azimuth_step_deg = 15.0, 120.0
        plain = kinematic.get_orientation_map(np.array([0.0, 0.0, 1.0]))
        self.assertNotIn('+', plain.config_hash)        # no world: unchanged format


if __name__ == '__main__':
    unittest.main()
