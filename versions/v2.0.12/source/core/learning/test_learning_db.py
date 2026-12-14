"""EVOLVE-01: generational learning database."""
import copy
import json
import math
import sqlite3
import tempfile
import unittest
from pathlib import Path

import numpy as np
import trimesh

from core.slicer import generate_planar_segments

try:
    from ._machine import ppe, kinematics, collision, meshpoint_limits
    from . import adapters, database, importers, preparation, records
except ImportError:  # unittest discovery from this directory
    from _machine import ppe, kinematics, collision, meshpoint_limits
    import adapters
    import database
    import importers
    import preparation
    import records

try:
    from ..machine.calibration import calibration_mesh, generate_calibration_path
except (ImportError, ValueError):
    from calibration import calibration_mesh, generate_calibration_path

MachineSimulator = kinematics.MachineSimulator
CollisionWorld = collision.CollisionWorld
FULL = ('machine_structure', 'gantry')   # declared absent => SAFE possible
UP = (0.0, 0.0, 1.0)
CUBE_INDICES = range(0, 234, 39)


def evaluator(*, complete=True, machine=None, **kwargs):
    return ppe.PathPointEvaluator(machine or MachineSimulator(), CollisionWorld(),
                                  declared_absent=FULL if complete else (), **kwargs)


def small_cube_path():
    return generate_calibration_path(calibration_mesh(), layer_height=50.0, spacing_mm=50.0,
                                     tilt_step_deg=15.0, azimuth_step_deg=90.0)


def small_stl_segments():
    mesh = trimesh.creation.box(extents=(6.0, 6.0, 1.0))
    return generate_planar_segments(mesh, layer_height=0.5, infill=20.0,
                                    include_travel=True, path_step_mm=2.0)


def machine_snapshot(machine):
    return (machine.bed.motors.copy().tolist(),
            (machine.gantry.x, machine.gantry.y, machine.gantry.a, machine.gantry.b),
            (machine.head.x, machine.head.y, machine.head.z))


def segment_snapshot(segments):
    return [(s.kind, [(p.x, p.y, p.z, p.nx, p.ny, p.nz) for p in s.points], s.island_id,
             s.layer_id, s.motion_type, s.extruding) for s in segments]


def stored_status(result):
    """FIX-01.2: an engine SAFE that relies on declared-absent geometry is not
    a physical SAFE and has no SIMULATION_SAFE class -> stored as UNKNOWN."""
    return 'UNKNOWN' if result.status == 'SAFE' else result.status


def context(test_type, **kwargs):
    return adapters.RunContext(test_type=test_type, generation='gen-test',
                               software_version='2.0.11', **kwargs)


class LearningTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / 'learning.sqlite'
        self.db = database.LearningDatabase(self.db_path)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()


# 1. ---------------------------------------------------------------------------
class CubeTests(LearningTestCase):
    def test_cube_result_saved(self):
        engine = evaluator()
        before = machine_snapshot(engine.machine)
        run_id, report = adapters.run_cube_test(self.db, engine, small_cube_path(),
                                                context(records.CUBE), indices=CUBE_INDICES)
        self.assertEqual(machine_snapshot(engine.machine), before)
        rows = self.db.conn.execute('SELECT * FROM samples WHERE run_id=? ORDER BY seq',
                                    (run_id,)).fetchall()
        self.assertEqual(len(rows), len(report.results))
        for row, result in zip(rows, report.results):
            self.assertEqual(row['test_type'], 'cube')
            self.assertEqual(row['status'], stored_status(result))
            self.assertEqual(row['source_status'], result.status)
            self.assertEqual(row['evidence_level'], 'SIMULATION_VERIFIED')
            self.assertIsNone(row['safety_class'])
            self.assertEqual(row['verified'], 1)
            self.assertEqual((row['local_x'], row['local_y'], row['local_z']), result.local_xyz)
            self.assertEqual(row['tilt_deg'], result.requested_tilt_deg)
            self.assertEqual(row['generation'], 'gen-test')
            self.assertIsNotNone(row['config_id'])
            self.assertIsNotNone(row['run_utc'] or self.db.run(run_id)['started_utc'])
            if result.motors is not None:
                self.assertEqual((row['z1'], row['z2'], row['z3']), result.motors)
                head = result.head_world
                self.assertEqual((row['machine_x'], row['machine_y'], row['machine_z']), head)
                self.assertEqual((row['corexy_a'], row['corexy_b']),
                                 (head[0] + head[1], head[0] - head[1]))
            else:
                self.assertIsNone(row['z1'])
        run = self.db.run(run_id)
        self.assertEqual(run['test_type'], 'cube')
        self.assertEqual(run['rules_version'], ppe.RULES_VERSION)


# 2. ---------------------------------------------------------------------------
class SphereTests(LearningTestCase):
    def test_sphere_result_saved(self):
        engine = evaluator()
        points = [(0.0, 0.0, 20.0), (14.142, 0.0, 14.142), (0.0, 0.0, -20.0)]
        normals = [np.asarray(p) / np.linalg.norm(p) for p in points]
        run_id, results = adapters.run_sphere_test(self.db, engine, points, normals,
                                                   context(records.SPHERE, stl_id='sphere.stl',
                                                           model_version='sha256:x'),
                                                   clearance_mm=0.5)
        rows = self.db.conn.execute('SELECT * FROM samples WHERE run_id=? ORDER BY seq',
                                    (run_id,)).fetchall()
        self.assertEqual([r['status'] for r in rows], [stored_status(r) for r in results])
        self.assertEqual([r['source_status'] for r in rows], [r.status for r in results])
        self.assertEqual(rows[2]['status'], 'UNREACHABLE')
        self.assertEqual(rows[2]['kinematic_status'], 'SURFACE_INACCESSIBLE')
        self.assertAlmostEqual(rows[0]['local_z'], 20.5)
        self.assertEqual(json.loads(rows[0]['extra_json'])['clearance_mm'], 0.5)
        self.assertEqual(rows[0]['stl_id'], 'sphere.stl')
        self.assertEqual(rows[0]['motion_type'], 'PROBE')


# 3. ---------------------------------------------------------------------------
class StlPathTests(LearningTestCase):
    def test_stl_path_points_saved_with_metadata_and_states(self):
        segments = small_stl_segments()[:4]
        snapshot = segment_snapshot(segments)
        engine = evaluator()
        before = machine_snapshot(engine.machine)
        run_id, report = adapters.run_stl_path_test(
            self.db, engine, segments,
            context(records.STL_PATH, stl_id='box.stl', model_version='sha256:abc'))
        self.assertEqual(segment_snapshot(segments), snapshot)
        self.assertEqual(machine_snapshot(engine.machine), before)
        rows = self.db.conn.execute('SELECT * FROM samples WHERE run_id=? ORDER BY seq',
                                    (run_id,)).fetchall()
        self.assertEqual(len(rows), len(report.results))
        self.assertTrue(all(r['path_group'] == 'stl:box.stl:sha256:abc' for r in rows))
        for row, result in zip(rows, report.results):
            meta = result.meta
            self.assertEqual(row['motion_type'], meta['motion_type'])
            self.assertEqual(row['layer_id'], meta['layer_id'])
            self.assertEqual(row['segment_id'], str(meta['segment_id']))
            self.assertEqual(row['extruding'], int(meta['extruding']))
            self.assertEqual((row['normal_x'], row['normal_y'], row['normal_z']),
                             meta['surface_normal'])
        # previous / next state chain (only where the engine checked the move)
        motions = 0
        for a, b, result in zip(rows, rows[1:], report.results[1:]):
            if result.check_mode == 'motion':
                motions += 1
                self.assertEqual(json.loads(b['prev_state_json'])['motors'],
                                 [a['z1'], a['z2'], a['z3']])
                self.assertEqual(json.loads(a['next_state_json'])['motors'],
                                 [b['z1'], b['z2'], b['z3']])
            else:
                self.assertIsNone(b['prev_state_json'])
        self.assertGreater(motions, 0)
        self.assertIsNone(rows[0]['prev_state_json'])
        self.assertIsNone(rows[-1]['next_state_json'])
        kinds = {r['motion_type'] for r in rows}
        self.assertTrue(kinds & {'PERIMETER', 'INFILL', 'TRAVEL'})


# 4. ---------------------------------------------------------------------------
class OrientationTests(LearningTestCase):
    def test_same_point_multiple_tilts_are_separate_samples(self):
        engine = evaluator()
        tilts = (0.0, 10.0, 20.0, 30.0)
        results = [engine.evaluate(ppe.EvaluationRequest(
            (20.0, 10.0, 5.0), ppe.normal_from_angles(t, 45.0), source='manual'))
            for t in tilts]
        moved = engine.evaluate(ppe.EvaluationRequest(
            (20.0, 10.0, 5.0), UP, previous_state=ppe.MachineState((0.0, 0.0, 0.0),
                                                                   (150.0, 150.0, 0.0))))
        config = adapters.register_evaluator_config(self.db, engine)
        requests = [ppe.EvaluationRequest((20.0, 10.0, 5.0), UP)] * 4 + [ppe.EvaluationRequest(
            (20.0, 10.0, 5.0), UP, previous_state=ppe.MachineState((0.0, 0.0, 0.0),
                                                                   (150.0, 150.0, 0.0)))]
        adapters.record_results(self.db, results + [moved], context('manual'),
                                config_id=config, requests=requests)
        rows = self.db.samples_at_meshpoint(20, 10, 5)
        self.assertEqual(len(rows), 5)
        self.assertEqual(sorted(round(r['tilt_deg'], 9) for r in rows[:4]), list(tilts))
        self.assertEqual(len({r['sample_hash'] for r in rows}), 5)
        self.assertTrue(all(r['grid_aligned'] == 1 for r in rows))
        self.assertIsNotNone(rows[4]['prev_state_json'])
        self.assertNotEqual(rows[4]['state_key'], rows[0]['state_key'])


# 5. ---------------------------------------------------------------------------
class RoundTripTests(LearningTestCase):
    def test_reload_and_export_are_lossless(self):
        engine = evaluator()
        run_id, report = adapters.run_cube_test(self.db, engine, small_cube_path(),
                                                context(records.CUBE), indices=CUBE_INDICES)
        original = [dict(r) for r in self.db.iter_samples(batch_size=2)]
        self.db.close()
        self.db = database.LearningDatabase(self.db_path)
        reloaded = [dict(r) for r in self.db.iter_samples(batch_size=3)]
        self.assertEqual(original, reloaded)
        out = Path(self.tmp.name) / 'export.jsonl'
        self.assertEqual(preparation.export_samples(self.db, out, include_invalid=True),
                         len(original))
        self.assertEqual(list(preparation.load_export_jsonl(out)), original)
        csv_out = Path(self.tmp.name) / 'export.csv'
        self.assertEqual(preparation.export_samples(self.db, csv_out, fmt='csv'),
                         self.db.count('valid=1'))
        for row, result in zip(reloaded, report.results):
            self.assertEqual(row['position_error_mm'], result.position_error_mm)
            self.assertEqual(row['obstacle_distance_mm'], result.minimum_distance_mm)
        sample = preparation.get_sample(self.db, original[0]['test_id'])
        self.assertEqual(sample, original[0])


# 6. ---------------------------------------------------------------------------
class UnknownGeometryTests(LearningTestCase):
    def test_missing_geometry_never_safe(self):
        engine = evaluator(complete=False)
        run_id, report = adapters.run_cube_test(self.db, engine, small_cube_path(),
                                                context(records.CUBE), indices=CUBE_INDICES)
        self.assertEqual(self.db.count("status='SAFE'"), 0)
        unknown = self.db.conn.execute(
            "SELECT missing_geometry FROM samples WHERE status='UNKNOWN' "
            "AND collision_status='CLEAR'").fetchall()
        self.assertTrue(unknown)
        self.assertTrue(all('gantry' in r[0] and 'machine_structure' in r[0] for r in unknown))
        config = self.db.config(self.db.run(run_id)['config_id'])
        self.assertEqual(config['geometry_complete'], 0)
        self.assertIn('gantry', config['missing_components'])

    def test_no_world_is_unknown(self):
        engine = ppe.PathPointEvaluator(MachineSimulator(), None)
        config = adapters.register_evaluator_config(self.db, engine)
        result = engine.evaluate(ppe.EvaluationRequest((10.0, 0.0, 0.0), UP))
        adapters.record_results(self.db, [result], context('manual'), config_id=config)
        self.assertEqual(self.db.status_counts(), {'UNKNOWN': 1})

    def test_legacy_safe_like_verdicts_become_unknown(self):
        for raw in ('SAFE', 'VALID', 'KINEMATIC_OK', 'NEAR_MISS', 'UNVERIFIED', None, 'xyz'):
            self.assertEqual(records.normalize_status(raw, verified=False), 'UNKNOWN', raw)
        self.assertEqual(records.normalize_status('SAFE', verified=True), 'SAFE')
        self.assertEqual(records.normalize_status('ACTUATOR_LIMIT', verified=False),
                         'UNREACHABLE')
        self.assertEqual(records.normalize_status('COLLISION', verified=False), 'COLLISION')
        record = records.SampleRecord(test_type='manual', origin='test', seq=0, status='SAFE')
        record.finalize()
        self.assertEqual((record.status, record.source_status), ('UNKNOWN', 'SAFE'))

    def test_database_rejects_unverified_safe(self):
        run = self.db.start_run(test_type='manual', origin='test')
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.conn:
                self.db.conn.execute(
                    "INSERT INTO samples(test_id, run_id, seq, test_type, status, verified, "
                    "sample_hash, origin) VALUES ('x', ?, 0, 'manual', 'SAFE', 0, 'h', 't')",
                    (run,))

    def test_invalid_numbers_are_flagged_not_dropped(self):
        run = self.db.start_run(test_type='manual', origin='test')
        bad = records.SampleRecord(test_type='manual', origin='test', seq=0)
        bad.set_number('local_x', 'nan')
        bad.set_number('z1', float('inf'))
        bad.set_number('local_y', 'abc')
        bad.normal_x, bad.normal_y, bad.normal_z = 0.0, 0.0, 2.0
        good = records.SampleRecord(test_type='manual', origin='test', seq=1, local_x=1.0)
        self.db.insert_samples(run, [bad, good])
        rows = self.db.conn.execute('SELECT * FROM samples ORDER BY seq').fetchall()
        self.assertEqual([r['valid'] for r in rows], [0, 1])
        self.assertIsNone(rows[0]['local_x'])
        self.assertIsNone(rows[0]['z1'])
        self.assertIn('normálvektor', rows[0]['invalid_reason'])
        self.assertIsNone(rows[1]['local_y'])          # missing = unknown, still valid
        self.assertEqual(rows[1]['status'], 'UNKNOWN')


# 7. ---------------------------------------------------------------------------
class ConfigChangeTests(LearningTestCase):
    def test_geometry_change_invalidates_reuse(self):
        engine_a = evaluator()
        request = ppe.EvaluationRequest((15.0, 5.0, 2.0), UP)
        result_a = engine_a.evaluate(request)
        cfg_a = adapters.register_evaluator_config(self.db, engine_a)
        adapters.record_results(self.db, [result_a], context('manual'), config_id=cfg_a)
        self.db.activate_config(cfg_a)
        stored = self.db.conn.execute('SELECT * FROM samples').fetchone()
        self.assertIsNotNone(self.db.lookup_verified(stored['sample_hash'], cfg_a))

        changed = MachineSimulator()
        changed.workspace_x = (0.0, 290.0)
        engine_b = evaluator(machine=changed)
        cfg_b = adapters.register_evaluator_config(self.db, engine_b)
        self.assertNotEqual(cfg_a, cfg_b)
        self.db.activate_config(cfg_b)
        old = self.db.conn.execute('SELECT * FROM samples').fetchone()
        self.assertEqual(old['config_current'], 0)
        self.assertEqual(old['version_mismatch'], 'config')
        self.assertIsNone(self.db.lookup_verified(old['sample_hash'], cfg_b))
        self.assertIsNone(self.db.lookup_verified(old['sample_hash'], cfg_a))

        result_b = engine_b.evaluate(request)
        self.assertNotEqual(result_b.cache_key, result_a.cache_key)
        adapters.record_results(self.db, [result_b], context('manual'), config_id=cfg_b)
        self.db.activate_config(cfg_b)
        new = self.db.conn.execute('SELECT * FROM samples WHERE config_id=?',
                                   (cfg_b,)).fetchone()
        self.assertIsNotNone(self.db.lookup_verified(new['sample_hash'], cfg_b))
        self.assertEqual(self.db.count('version_mismatch IS NOT NULL'), 1)

    def test_obstacle_coverage_change_is_new_config(self):
        cfg_full = adapters.register_evaluator_config(self.db, evaluator())
        cfg_missing = adapters.register_evaluator_config(self.db, evaluator(complete=False))
        self.assertNotEqual(cfg_full, cfg_missing)
        self.assertEqual(self.db.config(cfg_full)['geometry_complete'], 1)
        self.assertEqual(adapters.register_evaluator_config(self.db, evaluator()), cfg_full)

    def test_unknown_config_samples_are_flagged(self):
        run = self.db.start_run(test_type='manual', origin='test')
        self.db.insert_samples(run, [records.SampleRecord(test_type='manual', origin='t',
                                                          seq=0)])
        cfg = adapters.register_evaluator_config(self.db, evaluator())
        self.db.activate_config(cfg)
        row = self.db.conn.execute('SELECT * FROM samples').fetchone()
        self.assertEqual(row['version_mismatch'], 'config:ismeretlen,rules:ismeretlen')

    def test_newer_schema_is_refused(self):
        self.db.set_meta('schema_version', database.SCHEMA_VERSION + 1)
        self.db.close()
        with self.assertRaises(database.SchemaVersionError):
            database.LearningDatabase(self.db_path)
        self.db = sqlite3.connect(':memory:')  # tearDown closes it


# 8. ---------------------------------------------------------------------------
class RegressionTests(LearningTestCase):
    def test_adapter_does_not_change_original_results(self):
        path = small_cube_path()
        plain = ppe.evaluate_calibration_path(path, evaluator(), indices=CUBE_INDICES)
        _, adapted = adapters.run_cube_test(self.db, evaluator(), path, context('cube'),
                                            indices=CUBE_INDICES)
        self.assertEqual([r.comparable() for r in plain.results],
                         [r.comparable() for r in adapted.results])
        self.assertEqual(plain.summary(), adapted.summary())

    def test_mechanical_limit_cases(self):
        engine = evaluator()
        before = machine_snapshot(engine.machine)
        run_id, results = adapters.run_mechanical_limit_test(self.db, engine,
                                                             context(records.MECHANICAL_LIMIT))
        self.assertEqual(machine_snapshot(engine.machine), before)
        rows = {json.loads(r['extra_json'])['case']: r for r in self.db.conn.execute(
            'SELECT * FROM samples WHERE run_id=?', (run_id,))}
        self.assertEqual(rows['z_min_outside']['status'], 'UNREACHABLE')
        self.assertEqual(rows['z_max_outside']['status'], 'UNREACHABLE')
        self.assertEqual(rows['z_min_outside']['kinematic_status'], 'ACTUATOR_LIMIT')
        self.assertNotEqual(rows['z_min_inside']['status'], 'UNREACHABLE')
        self.assertNotEqual(rows['z_max_inside']['status'], 'UNREACHABLE')
        self.assertEqual(rows['downward_normal']['kinematic_status'], 'SURFACE_INACCESSIBLE')
        for row in rows.values():
            for z in (row['z1'], row['z2'], row['z3']):
                if z is not None:
                    self.assertTrue(-50.0 - 1e-9 <= z <= 300.0 + 1e-9)


# Importers / meshpointLIMITS -------------------------------------------------
LOG_EVENTS = [
    {'event': 'session_started', 'timestamp_utc': '2026-11-19T00:00:00+00:00'},
    {'event': 'calibration_sample', 'timestamp_utc': 't1', 'index': 0, 'layer': 0,
     'local_position': [-5.0, -5.0, 1.0], 'requested_tilt': 0.0, 'requested_azimuth': 0.0,
     'actual_tilt': 0.0, 'actual_azimuth': 0.0, 'orientation_error_deg': 0.0,
     'position_error_mm': 1e-15, 'error': None},
    {'event': 'calibration_sample', 'timestamp_utc': 't2', 'index': 1, 'layer': 0,
     'local_position': [-50.0, -50.0, 1.0], 'requested_tilt': 20.0,
     'requested_azimuth': 210.0, 'error': 'Z2=-59.915 mm kívül esik a -50.0..300.0 mm határon'},
    {'event': 'calibration_sample', 'timestamp_utc': 't3', 'index': 2, 'layer': 0,
     'local_position': [-50.0, -50.0, 1.0], 'requested_tilt': 0.0, 'requested_azimuth': 0.0,
     'error': None, 'collision': True, 'collision_checked': True,
     'collision_contacts': ['build_plate_machine_structure'], 'minimum_distance_mm': 0.0},
    {'event': 'model_job_started', 'timestamp_utc': 't4', 'operation': 'load',
     'filename': 'test.stl'},
    {'event': 'path_started', 'timestamp_utc': 't5', 'total_targets': 3, 'path_mode': 'full'},
    {'event': 'path_target_solved', 'timestamp_utc': 't6', 'index': 0, 'layer': 0,
     'segment_kind': 'external_perimeter', 'segment_id': 7, 'island_id': 0, 'layer_id': 0,
     'motion_type': 'PERIMETER', 'extruding': True, 'bed_tilt': 0.0, 'bed_rotation': 0.0,
     'surface_normal': [0.0, 0.0, 1.0], 'collision': False,
     'minimum_collision_distance_mm': 11.2, 'x': 150.0, 'y': 155.0,
     'z1': 0.5, 'z2': 0.5, 'z3': 0.5},
    {'event': 'path_target_solved', 'timestamp_utc': 't7', 'index': 1, 'layer': 0,
     'segment_id': 7, 'layer_id': 0, 'motion_type': 'PERIMETER', 'extruding': True,
     'bed_tilt': 0.0, 'bed_rotation': 0.0, 'surface_normal': [0.0, 0.0, 1.0],
     'collision': False, 'x': 151.0, 'y': 155.0, 'z1': 0.5, 'z2': 0.5, 'z3': 0.5},
    'this is not json',
    {'event': 'path_target_failed', 'timestamp_utc': 't8', 'index': 2, 'layer': 0,
     'segment_kind': 'infill', 'error': 'Ütközésvizsgálat: x',
     'collision_contacts': [{'object_a': 'head', 'object_b': 'deposited_material',
                             'distance_mm': 0.0}],
     'surface_normal': [0.0, 0.0, 1.0]},
]


def write_log(path, events):
    with Path(path).open('w', encoding='utf-8') as stream:
        for event in events:
            stream.write((event if isinstance(event, str) else json.dumps(event)) + '\n')


class ImporterTests(LearningTestCase):
    def test_runtime_log_import_is_resumable_and_idempotent(self):
        log = Path(self.tmp.name) / 'slicer_runtime_0001.log'
        write_log(log, LOG_EVENTS)
        first = importers.import_runtime_log(self.db, log, max_records=2, batch_size=1,
                                             stl_versions={'test.stl': 'sha256:t'})
        self.assertEqual((first.inserted, first.status), (2, 'partial'))
        second = importers.import_runtime_log(self.db, log, batch_size=1,
                                              stl_versions={'test.stl': 'sha256:t'})
        self.assertEqual(second.status, 'done')
        self.assertEqual(first.inserted + second.inserted, 6)
        self.assertEqual(second.skipped, 1)
        again = importers.import_runtime_log(self.db, log)
        self.assertEqual((again.status, again.inserted), ('unchanged', 0))

        rows = self.db.conn.execute('SELECT * FROM samples ORDER BY seq').fetchall()
        self.assertEqual([r['status'] for r in rows],
                         ['UNKNOWN', 'UNREACHABLE', 'COLLISION', 'UNKNOWN', 'UNKNOWN',
                          'COLLISION'])
        self.assertEqual(rows[2]['obstacle_id'], 'machine_structure')
        self.assertEqual(rows[5]['obstacle_id'], 'deposited_material')
        self.assertEqual(rows[5]['motion_type'], 'INFILL')
        self.assertTrue(all(r['config_id'] is None and r['verified'] == 0 for r in rows))
        path_rows = rows[3:]
        self.assertEqual({r['stl_id'] for r in path_rows}, {'test.stl'})
        self.assertEqual({r['model_version'] for r in path_rows}, {'sha256:t'})
        self.assertEqual(json.loads(path_rows[1]['prev_state_json'])['motors'],
                         [0.5, 0.5, 0.5])
        self.assertEqual(json.loads(path_rows[0]['next_state_json'])['head'][0], 151.0)
        self.assertIsNone(path_rows[1]['next_state_json'])   # failed target: unknown state
        self.assertEqual(rows[3]['corexy_a'], 305.0)

        # appended lines are picked up on the next call
        with log.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(LOG_EVENTS[1]) + '\n')
        more = importers.import_runtime_log(self.db, log)
        self.assertEqual((more.inserted, more.status), (1, 'done'))

    def test_stop_and_continue_gives_same_result(self):
        log = Path(self.tmp.name) / 'slicer_runtime_0002.log'
        write_log(log, LOG_EVENTS * 3)
        calls = iter([False, True] + [False] * 100)
        partial = importers.import_runtime_log(self.db, log, batch_size=2,
                                               should_stop=lambda: next(calls))
        self.assertEqual(partial.status, 'partial')
        importers.import_runtime_log(self.db, log, batch_size=2)
        resumed = [dict(r) for r in self.db.iter_samples(columns='seq, status, sample_hash')]
        other = database.LearningDatabase(Path(self.tmp.name) / 'oneshot.sqlite')
        try:
            importers.import_runtime_log(other, log, batch_size=1000)
            oneshot = [dict(r) for r in other.iter_samples(columns='seq, status, sample_hash')]
        finally:
            other.close()
        self.assertEqual(resumed, oneshot)

    def test_sphere_csv_import(self):
        header = ('index,x_mm,y_mm,z_mm,tip_x_mm,tip_y_mm,tip_z_mm,surface_nx,surface_ny,'
                  'surface_nz,requested_tilt_deg,requested_azimuth_deg,status,kinematic_ok,'
                  'collision_checked,pose_collision,stl_checked,stl_tip_collision,collision,'
                  'collision_kinds,minimum_distance_mm,position_error_mm,orientation_error_deg,'
                  'z1_mm,z2_mm,z3_mm,stl_tip_local_z_mm,stl_surface_min_z_mm,'
                  'stl_surface_max_z_mm,error,stl_error')
        lines = [
            '0,1.5,-22.9,5.9,1.6,-23.2,5.5,0.0463,-0.4708,-0.8809,28.2,95.6,'
            'SURFACE_INACCESSIBLE,False,False,,False,,,,,,,,,,,,,Alsó félgömb: nem érhető el,',
            '1,31.5,1.26,88.4,31.8,1.29,88.78,0.6331583989387369,0.06236042365754769,'
            '0.7715060721825763,39.5,5.6,VALID,True,True,False,True,False,False,,37.9,4e-14,'
            '3e-15,42.9,126.1,-16.0,88.7,11.8,88.1,,',
            '2,31.5,1.26,88.4,31.8,1.29,88.78,0.6331583989387369,0.06236042365754769,'
            '0.7715060721825763,39.5,5.6,COLLISION,True,True,True,True,False,True,'
            '"build_plate_machine_structure; head_cover_build_plate",0.0,4e-14,3e-15,42.9,126.1,'
            '-16.0,88.7,11.8,88.1,,',
        ]
        csv_path = Path(self.tmp.name) / 'sphere_calibration_points.csv'
        csv_path.write_text('\n'.join([header] + lines) + '\n', encoding='utf-8')
        result = importers.import_points_csv(self.db, csv_path, test_type=records.SPHERE,
                                             stl_id='modellsphere.stl')
        self.assertEqual(result.inserted, 3)
        rows = self.db.conn.execute('SELECT * FROM samples ORDER BY seq').fetchall()
        self.assertEqual([r['status'] for r in rows], ['UNREACHABLE', 'UNKNOWN', 'COLLISION'])
        self.assertEqual(rows[1]['source_status'], 'VALID')
        self.assertEqual(rows[0]['local_x'], 1.6)          # nozzle tip = local target
        self.assertEqual(rows[2]['obstacle_id'], 'build_plate,machine_structure')
        self.assertEqual(rows[2]['collision_kind'],
                         'build_plate_machine_structure,head_cover_build_plate')
        self.assertEqual(rows[1]['z2'], 126.1)

    def test_meshpoint_storage_and_bridge_jsonl_import(self):
        grid = meshpoint_limits.MeshPointGrid()
        base = grid.get_or_create_point(np.array([1.0, 2.0, 0.0]))
        grid.points[(1.0, 2.0, 0.0)] = meshpoint_limits.MeshPointData(
            **{**base.__dict__, 'status': 'SAFE', 'tilt_deg': 10.0, 'azimuth_deg': 0.0,
               'motor_z1_mm': 1.0})
        storage = meshpoint_limits.MeshPointStorage(grid=grid, machine_config_hash='abc')
        mesh_file = storage.save(Path(self.tmp.name) / 'mesh.jsonl')
        imported = importers.import_meshpoint_jsonl(self.db, mesh_file)
        self.assertEqual(imported.inserted, 1)
        row = self.db.conn.execute('SELECT * FROM samples').fetchone()
        self.assertEqual((row['status'], row['source_status']), ('UNKNOWN', 'SAFE'))
        self.assertEqual(json.loads(row['extra_json'])['file_config_hash'], 'abc')

        engine = evaluator()
        engine.evaluate(ppe.EvaluationRequest((3.0, 4.0, 0.0), UP))
        bridge_file = engine.bridge.save_jsonl(Path(self.tmp.name) / 'bridge.jsonl')
        importers.import_bridge_jsonl(self.db, bridge_file)
        row = self.db.conn.execute("SELECT * FROM samples WHERE origin='bridge_jsonl'").fetchone()
        self.assertEqual((row['status'], row['source_status']), ('UNKNOWN', 'SAFE'))
        self.assertIn('deklarált', row['reason'])
        self.assertEqual(row['verified'], 1)
        self.assertIsNone(self.db.lookup_verified(row['sample_hash'], 'any'))
        self.assertEqual(len(self.db.samples_at_meshpoint(3, 4, 0)), 1)

    def test_learning_bridge_streams_engine_results(self):
        engine = evaluator()
        cfg = adapters.register_evaluator_config(self.db, engine)
        bridge = adapters.LearningBridge(self.db, context('manual'), cfg)
        engine.bridge = bridge
        for tilt in (0.0, 15.0):
            engine.evaluate(ppe.EvaluationRequest((5.0, 5.0, 0.0),
                                                  ppe.normal_from_angles(tilt, 0.0)))
        engine.evaluate(ppe.EvaluationRequest((5.0, 5.0, 0.0), UP))   # cache hit, no write
        bridge.flush()
        self.assertEqual(self.db.count('run_id=?', (bridge.run_id,)), 2)
        self.assertEqual(bridge.hits, 1)


class PreparationTests(LearningTestCase):
    def _fill(self):
        run = self.db.start_run(test_type='manual', origin='test')
        rng = np.random.default_rng(0)
        recs = []
        for i in range(400):
            x, y, z = rng.uniform(-60, 60, 3)
            recs.append(records.SampleRecord(test_type='cube', origin='t', seq=i,
                                             local_x=float(x), local_y=float(y),
                                             local_z=float(z), tilt_deg=float(i % 4 * 10),
                                             status='COLLISION' if i % 7 == 0 else 'UNKNOWN'))
        for i in range(400, 410):   # duplicate situations
            recs.append(records.SampleRecord(test_type='cube', origin='t', seq=i,
                                             local_x=recs[0].local_x, local_y=recs[0].local_y,
                                             local_z=recs[0].local_z, tilt_deg=0.0))
        self.db.insert_samples(run, recs)
        path_run = self.db.start_run(test_type='stl_path', origin='t')
        self.db.insert_samples(path_run, [
            records.SampleRecord(test_type='stl_path', origin='t', seq=i, local_x=float(i),
                                 local_y=0.0, local_z=0.2) for i in range(60)],
            path_group='stl:a:v1')
        return run

    def test_duplicates_detected(self):
        self._fill()
        self.assertEqual(preparation.mark_duplicates(self.db), 10)
        report = preparation.duplicate_report(self.db)
        self.assertEqual(report['duplicate_groups'], 1)
        # seq 0 is COLLISION, its repeats UNKNOWN: a conflicting repeat group
        self.assertEqual(report['conflicting_groups'], 1)

    def test_split_has_no_leakage_and_is_deterministic(self):
        self._fill()
        preparation.mark_duplicates(self.db)
        counts = preparation.assign_splits(self.db)
        self.assertTrue(counts.get('train') and counts.get('test'))
        self.assertEqual(counts.get('excluded'), 10)
        self.assertTrue(all(v == 0 for v in preparation.leakage_report(self.db).values()),
                        preparation.leakage_report(self.db))
        self.assertEqual(len({r[0] for r in self.db.conn.execute(
            "SELECT DISTINCT split FROM samples WHERE path_group='stl:a:v1' "
            "AND split IN ('train', 'validation', 'test')")}), 1)
        first = [tuple(r) for r in self.db.conn.execute('SELECT sample_id, split FROM samples')]
        preparation.assign_splits(self.db)
        second = [tuple(r) for r in self.db.conn.execute('SELECT sample_id, split FROM samples')]
        self.assertEqual(first, second)
        with self.assertRaises(ValueError):
            preparation.assign_splits(self.db, seed='other')
        # kept train samples are >= block_mm away from every test sample
        train = np.array([tuple(r) for r in self.db.conn.execute(
            "SELECT local_x, local_y, local_z FROM samples WHERE split='train'")])
        test = np.array([tuple(r) for r in self.db.conn.execute(
            "SELECT local_x, local_y, local_z FROM samples WHERE split='test'")])
        if len(train) and len(test):
            gap = np.min(np.linalg.norm(train[:, None, :] - test[None, :, :], axis=2))
            self.assertGreaterEqual(gap, self.db.block_mm - 1e-9)

    def test_batches_are_resumable(self):
        self._fill()
        seen = []
        stops = iter([True])
        done, finished = preparation.process_in_batches(
            self.db, 'demo', lambda rows: seen.extend(r['sample_id'] for r in rows),
            batch_size=100, should_stop=lambda: next(stops, False))
        self.assertEqual((done, finished), (100, False))
        done, finished = preparation.process_in_batches(
            self.db, 'demo', lambda rows: seen.extend(r['sample_id'] for r in rows),
            batch_size=100)
        self.assertTrue(finished)
        self.assertEqual(seen, sorted(set(seen)))
        self.assertEqual(len(seen), self.db.count())
        processed, finished = preparation.revalidate_numeric(self.db, batch_size=64)
        self.assertTrue(finished)
        self.assertEqual(self.db.count('valid=0'), 0)

    def test_version_mismatch_marked(self):
        self._fill()
        cfg = adapters.register_evaluator_config(self.db, evaluator())
        self.db.activate_config(cfg, software_version='2.0.12')
        self.assertEqual(self.db.count('version_mismatch IS NULL'), 0)
        self.assertEqual(self.db.summary()['version_mismatch'], self.db.count())


if __name__ == '__main__':
    unittest.main()
