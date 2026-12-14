"""TASK-02.1: EVOLVE-01 safety rules hold with the machine part registry."""
import unittest

import numpy as np

try:
    from ._machine import ppe, kinematics, collision
    from . import adapters, database, eligibility, records
    from ..machine import machine_geometry as mg
except ImportError:  # unittest discovery from this directory
    from _machine import ppe, kinematics, collision
    import adapters
    import database
    import eligibility
    import records
    import machine_geometry as mg   # _machine put core/machine on sys.path

MachineSimulator = kinematics.MachineSimulator
CollisionWorld = collision.CollisionWorld
REQUEST = ppe.EvaluationRequest((0.0, 0.0, 1.0), (0.0, 0.0, 1.0), point_index=0)


def far_box(component_id, group, **kwargs):
    """Test-only placeholder far from everything (not machine data)."""
    return mg.ComponentSpec(
        component_id, component_id, group, status=mg.APPROXIMATE,
        credibility=mg.CRED_ESTIMATED,
        source=mg.GeometrySource(kind=mg.SRC_LEGACY, note='teszt helyőrző'),
        geometry=mg.box_geometry((5, 5, 5)), clearance_mm=0.0,
        mount=mg.translation((4000.0, -4000.0, 2000.0)),
        **kwargs)


def complete_registry(machine):
    registry = mg.MachineGeometryRegistry.default(machine)
    for spec in list(registry):
        if spec.status == mg.MISSING:
            registry.register(far_box(spec.component_id, spec.motion_group,
                                      beam_axis='x' if spec.motion_group == mg.XY_BEAM
                                      else None), replace_existing=True)
    return registry


def stored(result, config_id):
    db = database.LearningDatabase(':memory:')
    run = db.start_run(test_type='mechanical_limit', origin='test')
    record = adapters.sample_from_result(
        result, seq=0, context=adapters.RunContext(test_type='mechanical_limit'),
        config_id=config_id)
    db.insert_samples(run, [record])
    return db, db.conn.execute('SELECT * FROM samples').fetchone()


class RegistrySafetyRuleTests(unittest.TestCase):
    def test_missing_parts_give_unknown_and_no_safety_class(self):
        world = CollisionWorld(component_geometry=mg.MachineGeometryRegistry.default(
            MachineSimulator()))
        result = ppe.PathPointEvaluator(MachineSimulator(), world).evaluate(REQUEST)
        self.assertEqual(result.status, ppe.UNKNOWN)
        db, row = stored(result, 'cfg-x')
        self.assertEqual(row['status'], 'UNKNOWN')
        self.assertIsNone(row['safety_class'])
        db.close()

    def test_complete_approximate_geometry_is_simulation_safe_never_safe(self):
        world = CollisionWorld(component_geometry=complete_registry(MachineSimulator()))
        self.assertTrue(all(v != mg.MISSING for v in ppe.geometry_coverage(world).values()))
        result = ppe.PathPointEvaluator(MachineSimulator(), world).evaluate(REQUEST)
        self.assertEqual(result.status, ppe.SAFE)            # engine verdict only
        db, row = stored(result, 'cfg-x')
        self.assertEqual((row['status'], row['evidence_level'], row['safety_class']),
                         ('UNKNOWN', 'SIMULATION_VERIFIED', 'SIMULATION_SAFE'))
        self.assertEqual(db.count("status='SAFE'"), 0)
        db.close()

    def test_aabb_overlap_only_is_not_a_collision_label(self):
        machine = MachineSimulator()
        scratch = MachineSimulator()
        scratch.apply_local_target(REQUEST.local_xyz, REQUEST.normal)
        corners = scratch.bed.platform_corners()
        corner = corners[np.argmax(corners[:, 0] + corners[:, 1])]
        # A sheet just outside the plate corner: its AABB contains the corner,
        # its triangle only reaches the corner 5 mm below the plate.
        sheet = mg.ComponentGeometry(
            [corner + (-10, 10, -5), corner + (10, -10, -5), corner + (10, 10, 5)],
            [[0, 1, 2]])
        registry = complete_registry(machine)
        registry.register(mg.ComponentSpec(
            'frame_posts', 'teszt lap', mg.FIXED, status=mg.APPROXIMATE,
            credibility=mg.CRED_ESTIMATED, source=mg.GeometrySource(kind=mg.SRC_LEGACY),
            geometry=sheet, clearance_mm=0.0), replace_existing=True)
        world = CollisionWorld(component_geometry=registry)
        report = world.check_pose(scratch)
        self.assertIn(('build_plate', 'frame_posts'),
                      {tuple(sorted(item[:2])) for item in report.aabb_only_candidates})
        result = ppe.PathPointEvaluator(machine, world).evaluate(REQUEST)
        self.assertNotEqual(result.status, ppe.COLLISION)
        self.assertNotEqual(result.collision_status, ppe.COLLIDED)

    def test_old_collision_labels_do_not_become_ground_truth(self):
        db = database.LearningDatabase(':memory:')
        # 1) legacy, unverified COLLISION (e.g. from an old log)
        legacy_run = db.start_run(test_type='sphere', origin='log:old')
        db.insert_samples(legacy_run, [records.SampleRecord(
            test_type='sphere', origin='log:old', seq=0, status='COLLISION',
            source_status='COLLISION', verified=False, local_x=1.0, local_y=2.0, local_z=3.0,
            tilt_deg=0.0, azimuth_deg=0.0, z1=1.0, z2=1.0, z3=1.0)])
        # 2) engine COLLISION measured with the old (registry-less) world
        old_world = CollisionWorld(machine_structure_bounds=(collision.Aabb.from_center_size(
            (200.0, 200.0, 0.0), (1000.0, 1000.0, 2.0)),))
        old_eval = ppe.PathPointEvaluator(MachineSimulator(), old_world)
        old_result = old_eval.evaluate(REQUEST)
        self.assertEqual(old_result.status, ppe.COLLISION)
        old_config = adapters.register_evaluator_config(db, old_eval)
        old_run = db.start_run(test_type='mechanical_limit', origin='engine')
        db.insert_samples(old_run, [adapters.sample_from_result(
            old_result, seq=0, context=adapters.RunContext(test_type='mechanical_limit'),
            config_id=old_config)])
        # The registry world is a different geometry configuration.
        new_eval = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(
            component_geometry=mg.MachineGeometryRegistry.default(MachineSimulator())))
        new_config = adapters.register_evaluator_config(db, new_eval)
        self.assertNotEqual(new_config, old_config)
        before = [tuple(r) for r in db.conn.execute('SELECT * FROM samples ORDER BY sample_id')]
        db.activate_config(new_config)
        eligibility.evaluate_eligibility(db)
        rows = db.conn.execute(
            "SELECT s.origin, e.eligible, e.reasons FROM training_eligibility e "
            "JOIN samples s USING(sample_id) WHERE e.task='collision_classification'").fetchall()
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(row['eligible'], 0)
        reasons = {row['origin'].split(':')[0]: row['reasons'] for row in rows}
        self.assertIn('nem_ellenőrzött', reasons['log'])
        self.assertIn('config:elavult', reasons['engine'])
        # Stored labels themselves are never rewritten.
        after = db.conn.execute('SELECT status, source_status FROM samples ORDER BY sample_id')
        self.assertEqual([tuple(r) for r in after], [(b[_col(db, 'status')],
                                                      b[_col(db, 'source_status')])
                                                     for b in before])
        db.close()


def _col(db, name):
    return [r[1] for r in db.conn.execute('PRAGMA table_info(samples)')].index(name)


if __name__ == '__main__':
    unittest.main()
