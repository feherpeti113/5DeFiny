"""KIN-02: kinematic reference configurations, solver agreement, attribution, storage."""
import importlib.util
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import numpy as np

try:
    from ._machine import kinematics, calibration_sweep
    from . import database, records
    from . import kinematic_reference as kr
except ImportError:  # unittest discovery from this directory
    from _machine import kinematics, calibration_sweep
    import database
    import records
    import kinematic_reference as kr

ROOT = Path(__file__).resolve().parents[5]
SCRIPT = ROOT / 'scripts' / 'kin02_kinematic_reference.py'


def load_script():
    spec = importlib.util.spec_from_file_location('kin02_script', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def grid_targets():
    """Deterministic upward targets: plate-local XYZ × tilt × azimuth."""
    local, normals = [], []
    for x in (-150.0, -40.0, 0.0, 60.0, 150.0):
        for z in (0.0, 40.0, 150.0):
            for tilt in (0.0, 15.0, 35.0, 60.0):
                for azimuth in (0.0, 110.0, 250.0):
                    local.append((x, 0.5 * x, z))
                    normals.append(kr.normals_from_angles([tilt], [azimuth])[0])
    return np.asarray(local), np.asarray(normals)


class ConfigurationTests(unittest.TestCase):
    def test_all_new_factors_equal_the_working_tree_machine(self):
        default = kr.geometry_descriptor(kinematics.MachineSimulator())
        nnn = kr.geometry_descriptor(kr.build_machine(kinematics, kr.factor_spec(
            carriages='new', plate_alignment='new', workspace='new')))
        self.assertEqual(default, nnn)

    def test_old_factors_describe_the_reference_geometry(self):
        old = kr.geometry_descriptor(kr.build_machine(kinematics, kr.factor_spec()))
        self.assertEqual(old['workspace_x_mm'], [0.0, 300.0])
        self.assertIsNone(old['level_plate_center_xy'])
        expected = kinematics.default_motor_points(100.0, (150.0, 150.0)).round(9).tolist()
        self.assertEqual(old['carriage_xy_mm'], expected)
        self.assertFalse(old['mechanics_validated'])

    def test_eight_distinct_factor_specs(self):
        labels = {kr.spec_label(spec) for spec in kr.all_factor_specs()}
        self.assertEqual(len(labels), 8)
        self.assertIn('ooo', labels)
        self.assertIn('NNN', labels)


class SolverAgreementTests(unittest.TestCase):
    def check(self, spec):
        local, normals = grid_targets()
        detailed = kr.evaluate_local_detailed(kr.build_machine(kinematics, spec), local, normals)
        fast = kr.evaluate_local_fast(kr.build_machine(kinematics, spec), calibration_sweep,
                                      local, normals)
        np.testing.assert_array_equal(detailed['status'], fast['status'])
        self.assertTrue(np.any(detailed['status'] == kr.OK))
        self.assertTrue(np.any(kr.is_rejected(detailed['status'])))
        ok = detailed['status'] == kr.OK
        np.testing.assert_allclose(detailed['motors'][ok], fast['actuators'][ok], atol=1e-9)
        return detailed

    def test_fast_equals_detailed_on_new_geometry(self):
        self.check(None)

    def test_fast_equals_detailed_on_old_geometry(self):
        self.check(kr.factor_spec())

    def test_fk_ik_round_trip_and_actuator_limits(self):
        for spec in (None, kr.factor_spec()):
            machine = kr.build_machine(kinematics, spec)
            detailed = self.check(spec)
            summary = kr.roundtrip_summary(detailed)
            self.assertEqual(summary['over_tolerance'], 0, summary)
            self.assertEqual(summary['ik_missing'], 0)
            limits = kr.actuator_limit_check(detailed['status'], detailed['candidate_motors'],
                                             machine.bed.actuator_limits)
            self.assertEqual(set(limits.values()), {0}, limits)

    def test_downward_normal_is_the_documented_divergence(self):
        machine = kr.build_machine(kinematics, None)
        local = np.array([[0.0, 0.0, 10.0]])
        normal = np.array([[0.1, 0.0, -0.99498743710662]])
        detailed = kr.evaluate_local_detailed(machine, local, normal)
        fast = kr.evaluate_local_fast(kr.build_machine(kinematics, None), calibration_sweep,
                                      local, normal)
        self.assertTrue(detailed['normal_flipped'][0])
        self.assertEqual(fast['status'][0], kr.UNREACHABLE)
        self.assertNotEqual(detailed['status'][0], kr.ERROR)

    def test_state_replay_round_trip(self):
        states = np.array([[150.0, 150.0, 20.0, 10.0, 30.0],
                           [10.0, 290.0, -45.0, 30.0, 200.0],
                           [150.0, 150.0, 299.0, 35.0, 90.0],
                           [350.0, 150.0, 20.0, 5.0, 0.0]])
        old = kr.evaluate_states(kr.build_machine(kinematics, kr.factor_spec()), states)
        new = kr.evaluate_states(kr.build_machine(kinematics, None), states)
        self.assertEqual(old['status'][3], kr.WORKSPACE_LIMIT)   # x = 350 > 300
        self.assertEqual(new['status'][3], kr.OK)                # x = 350 <= 400
        for result in (old, new):
            self.assertEqual(kr.roundtrip_summary(result)['over_tolerance'], 0)


class AttributionTests(unittest.TestCase):
    def patterns(self, rejected_when):
        out = {}
        for spec in kr.all_factor_specs():
            label = kr.spec_label(spec)
            out[label] = np.array([kr.ACTUATOR_LIMIT if rule(spec) else kr.OK
                                   for rule in rejected_when], dtype=np.uint8)
        return out

    def test_single_factor_and_interaction(self):
        rules = [lambda s: s['carriages'] == 'new',                      # carriages
                 lambda s: s['workspace'] == 'new' and s['plate_alignment'] == 'new',
                 lambda s: True,                                          # unchanged
                 lambda s: s['plate_alignment'] == 'old']                 # removed by alignment
        causes = kr.factor_causes(self.patterns(rules))
        self.assertEqual(list(causes), ['carriages', 'interaction:plate_alignment+workspace',
                                        'none', 'plate_alignment'])
        p = self.patterns(rules)
        self.assertEqual(list(kr.attribute(p['ooo'], p['NNN'])),
                         ['NEW_ONLY', 'NEW_ONLY', 'BOTH', 'OLD_ONLY'])


@unittest.skipUnless(SCRIPT.exists(), 'KIN-02 szkript hiányzik')
class PipelineStoreTests(unittest.TestCase):
    """extract → run (reference commit + working tree) → analyze → store."""

    @classmethod
    def setUpClass(cls):
        cls.script = load_script()
        if not cls.script.ablation.reference_available():
            raise unittest.SkipTest('a 34d84e5 referencia-commit nem érhető el')
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.db_path = base / 'kin02.sqlite'
        db = database.LearningDatabase(cls.db_path)
        run_id = db.start_run(test_type='stl_path', origin='headless_csv')
        x, y, h, tilt, azimuth = cls.script.mesh_state(3)
        offsets = kinematics.TriPointBed()._tilt_offsets(tilt, azimuth)
        samples = [
            records.SampleRecord('stl_path', 'headless_csv', 0, status='UNKNOWN',
                                 source_status='OUT_OF_LIMITS', kinematic_status='ACTUATOR_LIMIT',
                                 local_x=-120.0, local_y=-100.0, local_z=0.0,
                                 tilt_deg=40.0, azimuth_deg=90.0),
            records.SampleRecord('cube', 'engine:TASK-04/1', 1, status='UNREACHABLE',
                                 source_status='UNREACHABLE', verified=True,
                                 kinematic_status='ACTUATOR_LIMIT', local_x=10.0, local_y=5.0,
                                 local_z=0.0, normal_x=0.0, normal_y=0.0, normal_z=1.0),
            records.SampleRecord('mesh_sweep', 'headless_csv', 2, status='COLLISION',
                                 source_status='COLLISION', machine_x=x, machine_y=y,
                                 z1=offsets[0] + h, z2=offsets[1] + h, z3=offsets[2] + h,
                                 tilt_deg=tilt, azimuth_deg=azimuth, extra={'index': '3'}),
            records.SampleRecord('stl_path', 'gui_log', 3, status='COLLISION',
                                 source_status='COLLISION'),          # no inputs
            records.SampleRecord('stl_path', 'headless_csv', 4, status='UNKNOWN',
                                 source_status='VALID', local_x=0.0, local_y=0.0, local_z=1.0,
                                 tilt_deg=0.0, azimuth_deg=0.0),        # accepted: not analysed
        ]
        db.insert_samples(run_id, samples)
        db.conn.execute("UPDATE samples SET split = 'train'")
        db.conn.commit()
        cls.before = db.conn.execute('SELECT * FROM samples ORDER BY sample_id').fetchall()
        cls.before = [tuple(r) for r in cls.before]
        db.close()
        cls.out = base / 'out'
        cls.extract = cls.script.extract(cls.db_path, cls.out)
        cls.script.run(cls.out, workers=4)
        cls.report = cls.script.analyze(cls.out)
        cls.stored = cls.script.store(cls.db_path, cls.out, backup=False)
        cls.stored_again = cls.script.store(cls.db_path, cls.out, backup=False)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_extract_only_rejected_and_mesh_inputs_reproduce(self):
        self.assertEqual(self.extract['rejected_samples'], 4)
        self.assertEqual(self.extract['kinds'], {'local': 2, 'state': 1, 'none': 1})
        self.assertEqual(self.extract['mesh_input_check'], {'xy_match': 1})
        old_z = self.report['stored_actuator_reproduction_old']['mesh_sweep']
        self.assertLessEqual(old_z['max_abs_diff_mm'], 1e-9)

    def test_reproducible_and_reference_equivalent(self):
        for name in ('KIN-OLD', 'KIN-NEW'):
            self.assertTrue(self.report['reproducibility'][name]['identical'])
        for key, value in self.report['code_equivalence'].items():
            self.assertTrue(all(value['status_identical'].values()), key)

    def test_every_sample_has_a_cause(self):
        causes = self.report['attribution']['by_cause']
        self.assertEqual(sum(causes.values()), 4)
        self.assertEqual(causes.get('NEM_ÉRTÉKELHETŐ'), 1)

    def test_store_registers_versioned_configs_without_safe_or_changes(self):
        conn = sqlite3.connect(self.db_path)
        after = [tuple(r) for r in conn.execute(
            'SELECT * FROM samples WHERE sample_id <= ? ORDER BY sample_id',
            (len(self.before),))]
        self.assertEqual(after, self.before)                  # sources untouched
        ids = {self.stored[n]['config_id'] for n in ('KIN-OLD', 'KIN-NEW')}
        self.assertEqual(len(ids), 2)
        rows = conn.execute("SELECT config_id, rules_version, geometry_complete, description "
                            "FROM geometry_configs WHERE rules_version = 'KIN-02/1'").fetchall()
        self.assertEqual({r[0] for r in rows}, ids)
        self.assertTrue(all(r[2] == 0 for r in rows))
        versions = {json.loads(r[3])['version'].split('@')[0] for r in rows}
        self.assertEqual(versions, {'KIN-OLD', 'KIN-NEW'})
        kin = conn.execute("SELECT status, safety_class, config_id, split, config_current, "
                           "evidence_level FROM samples WHERE generation = 'KIN-02'").fetchall()
        self.assertEqual(len(kin), 2 * 3)
        self.assertTrue(all(r[0] in ('UNKNOWN', 'UNREACHABLE') for r in kin))
        self.assertTrue(all(r[1] is None for r in kin))
        self.assertEqual({r[2] for r in kin}, ids)
        self.assertEqual({r[3] for r in kin}, {'train'})
        self.assertEqual({r[4] for r in kin}, {0})
        self.assertEqual(self.stored['safe_rows'], 0)
        self.assertTrue(self.stored['active_config_unchanged'])
        conn.close()

    def test_store_is_idempotent(self):
        for name in ('KIN-OLD', 'KIN-NEW'):
            self.assertEqual(self.stored_again[name]['inserted'], 0)
        self.assertEqual(self.stored_again['rows_after'], self.stored['rows_after'])


if __name__ == '__main__':
    unittest.main()
