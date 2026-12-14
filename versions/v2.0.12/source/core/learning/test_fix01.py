"""EVOLVE-01 / FIX-01: evidence levels, migration, eligibility, cube divergence."""
import copy
from dataclasses import replace
import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path

try:
    from ._machine import ppe, kinematics, collision
    from . import adapters, audit, database, eligibility, preparation, records
except ImportError:  # unittest discovery from this directory
    from _machine import ppe, kinematics, collision
    import adapters
    import audit
    import database
    import eligibility
    import preparation
    import records

try:
    from ..machine.calibration import calibration_mesh, generate_calibration_path
except (ImportError, ValueError):
    from calibration import calibration_mesh, generate_calibration_path

MachineSimulator = kinematics.MachineSimulator
CollisionWorld = collision.CollisionWorld
UP = (0.0, 0.0, 1.0)
ROOT = Path(__file__).resolve().parents[5]
ABLATION_SCRIPT = ROOT / 'scripts' / 'evolve01_fix01_cube_ablation.py'


def load_ablation():
    spec = importlib.util.spec_from_file_location('fix01_ablation', ABLATION_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def context(test_type='manual'):
    return adapters.RunContext(test_type=test_type, generation='gen-test',
                               software_version='2.0.11')


class Fix01Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'learning.sqlite'
        self.db = database.LearningDatabase(self.path)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()


# FIX-01.2 ---------------------------------------------------------------------
class EvidenceLevelTests(Fix01Case):
    def safe_result(self):
        engine = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld(),
                                        declared_absent=('machine_structure', 'gantry'))
        result = engine.evaluate(ppe.EvaluationRequest((5.0, 5.0, 1.0), UP))
        self.assertEqual(result.status, 'SAFE')
        return result

    def store(self, result):
        run = self.db.start_run(test_type='manual', origin='test')
        record = adapters.sample_from_result(result, seq=self.db.count(), context=context(),
                                             config_id='cfg')
        self.db.insert_samples(run, [record])
        return self.db.conn.execute('SELECT * FROM samples ORDER BY sample_id DESC').fetchone()

    def test_missing_geometry_blocks_safe(self):
        blockers = audit.safe_blockers(ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld()))
        self.assertEqual(sorted(blockers['blocking_components']), ['gantry', 'machine_structure'])
        self.assertFalse(blockers['simulation_safe_possible'])
        self.assertFalse(blockers['physical_safe_possible'])
        self.assertFalse(blockers['mechanics_validated'])
        engine = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld())
        result = engine.evaluate(ppe.EvaluationRequest((5.0, 5.0, 1.0), UP))
        self.assertEqual((result.status, result.collision_status), ('UNKNOWN', 'CLEAR'))
        # the same pose is SAFE for the engine once only the two components are declared absent
        self.assertEqual(self.safe_result().status, 'SAFE')

    def test_declared_absent_safe_is_neither_physical_nor_simulation_safe(self):
        row = self.store(self.safe_result())
        self.assertEqual((row['status'], row['source_status']), ('UNKNOWN', 'SAFE'))
        self.assertEqual(row['evidence_level'], 'SIMULATION_VERIFIED')
        self.assertIsNone(row['safety_class'])
        self.assertIn('deklarált', row['reason'])

    def test_fully_modelled_virtual_machine_gives_simulation_safe_only(self):
        modelled = replace(self.safe_result(), geometry_coverage=tuple(
            (name, ppe.APPROXIMATE) for name in ppe.GEOMETRY_COMPONENTS))
        row = self.store(modelled)
        self.assertEqual(row['status'], 'UNKNOWN')            # never a physical SAFE
        self.assertEqual(row['safety_class'], 'SIMULATION_SAFE')
        self.assertEqual(row['evidence_level'], 'SIMULATION_VERIFIED')

    def test_physical_safe_needs_validated_mechanics_and_modelled_geometry(self):
        physical = replace(self.safe_result(), mechanical_profile_validated=True,
                           geometry_coverage=tuple((n, ppe.MODELED)
                                                   for n in ppe.GEOMETRY_COMPONENTS))
        row = self.store(physical)
        self.assertEqual((row['status'], row['safety_class'], row['evidence_level']),
                         ('SAFE', 'PHYSICAL_SAFE', 'PHYSICALLY_VALIDATED'))

    def test_trigger_rejects_unvalidated_safe(self):
        run = self.db.start_run(test_type='manual', origin='test')
        for status, evidence, cls in (('SAFE', 'SIMULATION_VERIFIED', None),
                                      ('UNKNOWN', 'UNVERIFIED', 'SIMULATION_SAFE'),
                                      ('UNKNOWN', 'SIMULATION_VERIFIED', 'PHYSICAL_SAFE')):
            with self.assertRaises(sqlite3.IntegrityError):
                with self.db.conn:
                    self.db.conn.execute(
                        'INSERT INTO samples(test_id, run_id, seq, test_type, status, verified, '
                        'sample_hash, origin, evidence_level, safety_class) '
                        "VALUES (?, ?, 0, 'manual', ?, 1, 'h', 't', ?, ?)",
                        (f'x-{status}-{cls}', run, status, evidence, cls))
        self.assertEqual(self.db.count(), 0)


# Schema migration -------------------------------------------------------------
class MigrationTests(unittest.TestCase):
    def test_v1_database_is_migrated_additively(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'v1.sqlite'
            conn = sqlite3.connect(path)
            conn.executescript(database._DDL)
            conn.execute("INSERT INTO schema_meta VALUES ('schema_version', '1')")
            conn.execute("INSERT INTO schema_meta VALUES ('block_mm', '10.0')")
            conn.execute("INSERT INTO runs(run_id, test_type, origin, schema_version, started_utc)"
                         " VALUES ('r', 'cube', 't', 1, 'now')")
            for i, verified in enumerate((1, 0, 0)):
                conn.execute('INSERT INTO samples(test_id, run_id, seq, test_type, status, '
                             'verified, sample_hash, origin) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                             (f'r:{i}', 'r', i, 'cube', 'COLLISION', verified, f'h{i}', 't'))
            conn.commit()
            conn.close()
            db = database.LearningDatabase(path)
            try:
                self.assertEqual(db.schema_version, 2)
                self.assertIsNotNone(db.get_meta('migrated_v1_to_v2_utc'))
                self.assertEqual(db.count(), 3)
                self.assertEqual([r[0] for r in db.conn.execute(
                    'SELECT evidence_level FROM samples ORDER BY seq')],
                    ['SIMULATION_VERIFIED', 'UNVERIFIED', 'UNVERIFIED'])
                self.assertEqual(db.count("status = 'COLLISION'"), 3)
                self.assertEqual(db.count('safety_class IS NOT NULL'), 0)
            finally:
                db.close()


# FIX-01.4 ---------------------------------------------------------------------
class EligibilityTests(Fix01Case):
    def fill(self):
        engine = ppe.PathPointEvaluator(MachineSimulator(), CollisionWorld())
        material = ppe.MaterialState([((-40.0, 0.0, 2.0), (40.0, 0.0, 2.0))])
        requests = [ppe.EvaluationRequest((float(x), 0.0, -5.0), UP)
                    for x in range(-35, 36, 10)]                       # heater in material
        requests += [ppe.EvaluationRequest((float(x), 40.0, 1.0), UP)
                     for x in range(-35, 36, 10)]                      # clear, frame missing
        requests += [ppe.EvaluationRequest((0.0, 0.0, -50.5), UP)]     # actuator limit
        results = [engine.evaluate(r, material) for r in requests]
        cfg = adapters.register_evaluator_config(self.db, engine)
        adapters.record_results(self.db, results, context(), config_id=cfg)
        self.db.activate_config(cfg)
        stale = self.db.start_run(test_type='legacy', origin='old')
        self.db.insert_samples(stale, [records.SampleRecord(
            test_type='cube', origin='old', seq=0, status='COLLISION', local_x=1.0,
            local_y=1.0, local_z=1.0, tilt_deg=0.0, azimuth_deg=0.0)])
        preparation.mark_duplicates(self.db)
        preparation.assign_splits(self.db, ratios=(1, 0, 0))
        return results

    def test_reasons_and_labels(self):
        results = self.fill()
        stats = eligibility.evaluate_eligibility(self.db)
        self.assertTrue(stats['finished'])
        rows = {r['sample_id']: r for r in self.db.conn.execute(
            "SELECT s.*, e.eligible, e.label, e.reasons FROM samples s JOIN "
            "training_eligibility e ON e.sample_id = s.sample_id "
            "WHERE e.task = 'collision_classification'")}
        legacy = [r for r in rows.values() if r['origin'] == 'old'][0]
        self.assertEqual(legacy['eligible'], 0)
        self.assertIn('config:ismeretlen', legacy['reasons'])
        self.assertIn('nem_ellenőrzött', legacy['reasons'])
        collisions = [r for r in rows.values() if r['label'] == 'COLLISION']
        self.assertEqual(len(collisions), sum(r.status == 'COLLISION' for r in results))
        self.assertTrue(collisions)
        self.assertTrue(all(r['eligible'] == 1 for r in collisions))
        unknown = [r for r in rows.values() if r['status'] == 'UNKNOWN']
        self.assertTrue(all('címke_nem_alkalmas:UNKNOWN' in r['reasons'] for r in unknown))
        summary = eligibility.eligibility_summary(self.db)
        self.assertEqual(summary['collision_classification']['eligible_by_label'].get('SAFE', 0), 0)
        self.assertGreater(summary['reachability']['eligible_by_label']['REACHABLE'], 0)
        self.assertEqual(summary['reachability']['eligible_by_label']['UNREACHABLE'], 1)
        ready, blockers = eligibility.readiness(
            summary, eligibility.eligible_leakage(self.db, eligibility.COLLISION_TASK))
        self.assertFalse(ready)
        self.assertTrue(any('SAFE' in b for b in blockers))
        self.assertEqual(self.db.count(), len(results) + 1)        # nothing deleted

    def test_stale_config_collisions_kept_but_ineligible(self):
        self.fill()
        other = MachineSimulator()
        other.workspace_x = (0.0, 390.0)
        cfg_new = adapters.register_evaluator_config(
            self.db, ppe.PathPointEvaluator(other, CollisionWorld()))
        self.db.activate_config(cfg_new)
        eligibility.evaluate_eligibility(self.db)
        stale = self.db.conn.execute(
            "SELECT e.reasons FROM training_eligibility e JOIN samples s USING (sample_id) "
            "WHERE e.task = 'collision_classification' AND s.status = 'COLLISION' "
            "AND s.verified = 1").fetchall()
        self.assertTrue(stale)
        self.assertTrue(all('config:elavult' in r[0] for r in stale))
        self.assertGreater(self.db.count("status = 'COLLISION' AND verified = 1"), 0)

    def test_inventory_is_read_only_counts(self):
        self.fill()
        before = self.db.count()
        inv = audit.inventory(self.db)
        self.assertEqual(inv['total'], before)
        self.assertEqual(sum(inv['by_status'].values()), before)
        self.assertEqual(sum(inv['by_source_kind'].values()), before)
        self.assertIn('engine_simulation', inv['by_source_kind'])
        self.assertEqual(self.db.count(), before)
        backup = audit.backup(self.path, Path(self.tmp.name) / 'copy.sqlite')
        copy_db = database.LearningDatabase(backup)
        try:
            self.assertEqual(copy_db.count(), before)
        finally:
            copy_db.close()


# FIX-01.3 ---------------------------------------------------------------------
# Index -> status pattern for variants A,B,C,D, taken from the full 2500-sample run.
ABLATION_EXPECTED = {
    0: ('UNKNOWN', 'UNKNOWN', 'UNKNOWN', 'UNKNOWN'),
    1: ('UNKNOWN', 'COLLISION', 'UNKNOWN', 'UNKNOWN'),
    4: ('UNKNOWN', 'UNREACHABLE', 'UNKNOWN', 'UNREACHABLE'),
    5: ('COLLISION', 'UNREACHABLE', 'UNKNOWN', 'UNREACHABLE'),
    6: ('COLLISION', 'COLLISION', 'UNKNOWN', 'UNKNOWN'),
    13: ('UNREACHABLE', 'UNREACHABLE', 'UNREACHABLE', 'UNREACHABLE'),
    19: ('UNREACHABLE', 'COLLISION', 'UNREACHABLE', 'UNKNOWN'),
}


class CubeDivergenceTests(unittest.TestCase):
    def test_ablation_attributes_each_change(self):
        ablation = load_ablation()
        if not ablation.reference_available():
            self.skipTest('a 34d84e5 referencia-commit nem érhető el')
        with tempfile.TemporaryDirectory() as tmp:
            report = ablation.run_ablation(Path(tmp), indices=sorted(ABLATION_EXPECTED))
        self.assertTrue(report['same_input'])
        self.assertTrue(report['same_rules'])
        self.assertTrue(report['same_evaluator'])
        raw = report['raw']
        for position, index in enumerate(sorted(ABLATION_EXPECTED)):
            got = tuple(raw[v]['samples'][position][0] for v in 'ABCD')
            self.assertEqual(got, ABLATION_EXPECTED[index], index)
        # only the collision module changes the collision verdicts (A vs C) …
        self.assertEqual([s[1] for s in raw['A']['samples']], [s[1] for s in raw['C']['samples']])
        # … and only the kinematics group changes reachability (A vs B, C vs D)
        self.assertEqual([s[1] for s in raw['B']['samples']], [s[1] for s in raw['D']['samples']])
        a_kinds = {k for s in raw['A']['samples'] for k in s[3]}
        self.assertEqual(a_kinds, {'head_cover_build_plate'})
        self.assertNotEqual(report['variants']['A']['machine_fingerprint'],
                            report['variants']['D']['machine_fingerprint'])
        self.assertEqual(report['variants']['A']['world_fingerprint'],
                         report['variants']['D']['world_fingerprint'])

    def test_old_plate_aabb_overlap_is_not_a_triangle_contact(self):
        """Cube target 6: the head cover box overlaps the tilted plate's
        world AABB (old criterion) but not the plate itself (new criterion)."""
        path = generate_calibration_path(calibration_mesh(), layer_height=25.0, spacing_mm=25.0,
                                         tilt_step_deg=15.0, azimuth_step_deg=45.0)
        target = path.targets[6]
        machine = copy.deepcopy(MachineSimulator())
        machine.apply_local_target((target.x, target.y, target.z),
                                   (target.nx, target.ny, target.nz))
        world = CollisionWorld()
        plate_aabb = collision.Aabb.from_points(machine.bed.platform_corners())
        head_cover = world._head_geometry(machine)['head_cover']
        self.assertTrue(head_cover.overlaps(plate_aabb))
        report = world.check_pose(machine, check_future=False)
        self.assertNotIn('head_cover_build_plate', {c.kind for c in report.contacts})


if __name__ == '__main__':
    unittest.main()
