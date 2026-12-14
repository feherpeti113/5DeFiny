"""FAST-CUBE-01: every fast cube sample is stored (DB + JSONL) without loss."""
import json
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

import numpy as np

try:
    from ._machine import kinematics, calibration_sweep
    from . import adapters, database, records
except ImportError:  # unittest discovery from this directory
    from _machine import kinematics, calibration_sweep
    import adapters
    import database
    import records

try:
    from ..machine.calibration import calibration_mesh, generate_calibration_path
except (ImportError, ValueError):
    from calibration import calibration_mesh, generate_calibration_path

MachineSimulator = kinematics.MachineSimulator
run_calibration_sweep = calibration_sweep.run_calibration_sweep
SOURCE = Path(__file__).resolve().parents[2]


def small_path(**overrides):
    settings = dict(layer_height=50.0, spacing_mm=50.0, min_tilt_deg=0.0, max_tilt_deg=20.0,
                    tilt_step_deg=10.0, azimuth_step_deg=90.0)
    settings.update(overrides)
    return generate_calibration_path(calibration_mesh(), **settings), settings


def limited_machine():
    """Actuator and workspace limits that both trigger on the small cube."""
    machine = MachineSimulator()
    center_x, center_y = machine.build_plate_transform().reference_point[:2]
    # Head X spans ~127…273 mm and Z1–Z3 ~−76…170 mm on the small cube.
    machine.workspace_x = (center_x - 60.0, center_x + 100.0)
    machine.workspace_y = (center_y - 200.0, center_y + 200.0)
    machine.bed.actuator_min, machine.bed.actuator_max = -50.0, 120.0
    return machine


def machine_snapshot(machine):
    return (machine.bed.motors.copy().tolist(),
            (machine.gantry.x, machine.gantry.y, machine.gantry.a, machine.gantry.b),
            (machine.head.x, machine.head.y, machine.head.z))


def collect(path, machine, **kwargs):
    batches = []
    result = run_calibration_sweep(path, machine, sample_sink=batches.append, **kwargs)
    return result, batches


def log_items(path):
    with open(path, encoding='utf-8') as stream:
        return [json.loads(line) for line in stream]


class SweepSinkTests(unittest.TestCase):
    def test_sink_receives_every_sample_once_and_results_are_unchanged(self):
        path, _ = small_path()
        machine = limited_machine()
        plain = run_calibration_sweep(path, machine)
        result, batches = collect(path, machine)
        self.assertEqual(plain, result)
        self.assertTrue(result['completed'])
        indices = np.concatenate([b.sample_index for b in batches])
        self.assertEqual(sorted(indices.tolist()), list(range(len(path.targets))))
        statuses = np.concatenate([b.status for b in batches])
        counts = {name: int((statuses == code).sum())
                  for code, name in enumerate(calibration_sweep.STATUS_NAMES)}
        self.assertEqual({k: v for k, v in counts.items() if v}, result['status_counts'])
        self.assertGreater(counts['ACTUATOR_LIMIT'], 0)
        self.assertGreater(counts['WORKSPACE_LIMIT'], 0)
        self.assertGreater(counts['KINEMATIC_OK'], 0)

    def test_each_sample_matches_the_scalar_solver(self):
        """Status, exact Z1/Z2/Z3 and head XYZ against apply_local_target()."""
        path, _ = small_path()
        machine = limited_machine()
        _, batches = collect(path, machine)
        lower, upper = machine.bed.actuator_limits
        for batch in batches:
            for row in range(len(batch)):
                target = path.targets[int(batch.sample_index[row])]
                np.testing.assert_array_equal(batch.positions[row],
                                              (target.x, target.y, target.z))
                np.testing.assert_allclose(batch.normal, (target.nx, target.ny, target.nz),
                                           atol=0, rtol=0)
                reference = MachineSimulator()
                reference.workspace_x, reference.workspace_y = (machine.workspace_x,
                                                                machine.workspace_y)
                reference.bed.actuator_min, reference.bed.actuator_max = lower, upper
                name = calibration_sweep.STATUS_NAMES[batch.status[row]]
                try:
                    reference.apply_local_target((target.x, target.y, target.z),
                                                 (target.nx, target.ny, target.nz))
                except ValueError as exc:
                    expected = 'ACTUATOR_LIMIT' if 'határon' in str(exc) else 'WORKSPACE_LIMIT'
                    self.assertEqual(name, expected)
                else:
                    self.assertEqual(name, 'KINEMATIC_OK')
                    np.testing.assert_allclose(batch.actuators[row], reference.bed.motors,
                                               atol=1e-9)
                    np.testing.assert_allclose(batch.head_xyz[row],
                                               reference.nozzle_position(), atol=1e-9)
                    tilt, azimuth = reference.bed.orientation()
                    self.assertAlmostEqual(batch.actual_tilt_deg, tilt, places=9)
                    if tilt > 1e-6:    # 0° and 360° are the same azimuth
                        gap = (batch.actual_azimuth_deg - azimuth + 180.0) % 360.0 - 180.0
                        self.assertAlmostEqual(gap, 0.0, places=6)

    def test_stop_request_ends_with_an_incomplete_result(self):
        path, _ = small_path(layer_height=25.0)
        calls = []
        result = run_calibration_sweep(path, MachineSimulator(),
                                       should_stop=lambda: calls.append(1) or len(calls) > 2)
        self.assertFalse(result['completed'])
        self.assertTrue(result['cancelled'])
        self.assertEqual(result['processed_points'], 2 * 9 * path.samples_per_point)


class FastRowTests(unittest.TestCase):
    def setUp(self):
        self.db = database.LearningDatabase(':memory:')

    def tearDown(self):
        self.db.close()

    def assert_rows_match_reference(self, batches, path):
        ctx = adapters.FastCubeContext.for_path(path, run_id='run-1', config_id='cfg-x',
                                                software_version='2.0.11')
        compared = 0
        for batch in batches:
            rows, lines = adapters.fast_cube_rows(self.db, batch, ctx)
            self.assertEqual(len(rows), len(batch))
            self.assertEqual(len(lines), len(batch))
            for row in range(len(batch)):
                record = adapters.fast_cube_record(batch, row, ctx)
                expected = self.db._row_values('run-1', record, None)
                self.assertEqual(rows[row], expected)
                item = json.loads(lines[row])
                self.assertEqual(item['seq'], int(batch.sample_index[row]))
                self.assertEqual(item['status'], record.status)
                self.assertEqual(item['z_mm'], [record.z1, record.z2, record.z3])
                compared += 1
        return compared

    def test_fast_rows_equal_the_sample_record_rows(self):
        path, _ = small_path()
        _, batches = collect(path, limited_machine())
        self.assertEqual(self.assert_rows_match_reference(batches, path), len(path.targets))

    def test_failed_orientation_and_unvalidated_mechanics(self):
        path, _ = small_path()
        machine = MachineSimulator()
        machine.bed.require_validated_mechanics = True
        _, batches = collect(path, machine)
        self.assert_rows_match_reference(batches, path)
        failed = calibration_sweep._sweep_batch(
            path, machine, 0, 1, 0, 0, batches[0].positions,
            np.full(len(batches[0]), 3, dtype=np.uint8), None, None, None, None,
            (None, None), 'Szándékos tájolási hiba')
        rows, _ = adapters.fast_cube_rows(self.db, failed, adapters.FastCubeContext.for_path(
            path, run_id='run-1', config_id='cfg-x', software_version='2.0.11'))
        self.assert_rows_match_reference([failed], path)
        row = dict(zip(database.SAMPLE_COLUMNS, rows[0]))
        self.assertEqual(row['reason'], 'Szándékos tájolási hiba')
        self.assertIsNone(row['z1'])

    def test_implausible_numbers_use_the_reference_invalid_reason(self):
        path, _ = small_path()
        _, batches = collect(path, MachineSimulator())
        batch = batches[0]
        actuators = batch.actuators.copy()
        actuators[0, 1] = float('nan')
        actuators[1, 2] = 50_000.0
        broken = calibration_sweep.SweepBatch(**dict(batch.__dict__, actuators=actuators))
        self.assert_rows_match_reference([broken], path)
        ctx = adapters.FastCubeContext.for_path(path, run_id='run-1', config_id='cfg-x',
                                                software_version='2.0.11')
        rows, lines = adapters.fast_cube_rows(self.db, broken, ctx)
        self.assertEqual(rows[0][database.SAMPLE_COLUMNS.index('valid')], 0)
        self.assertEqual(rows[1][database.SAMPLE_COLUMNS.index('valid')], 0)
        self.assertIsNone(json.loads(lines[0])['z_mm'][1])

    def test_fast_hash_equals_sample_record_hash(self):
        record = records.SampleRecord(
            test_type='cube', origin='x', seq=1, config_id='cfg-1', local_x=-1.25,
            local_y=0.1 + 0.2, local_z=3.0, z1=1e-7, z2=-0.0, z3=299.9999995,
            machine_x=150.0, machine_y=None, normal_x=0.0, normal_y=math.sin(0.3),
            normal_z=math.cos(0.3), motion_type='INFILL').finalize()
        self.assertEqual(records.local_sample_hash(
            config_id='cfg-1', test_type='cube', local=(-1.25, 0.1 + 0.2, 3.0),
            machine=(1e-7, -0.0, 299.9999995, 150.0, None),
            normal=(0.0, math.sin(0.3), math.cos(0.3)), motion_type='INFILL'),
            record.sample_hash())


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db_path = self.dir / 'learning.sqlite'

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, path, machine, *, settings=None, should_stop=None, **kwargs):
        recorder = adapters.FastCubeRecorder(
            self.db_path, self.dir / 'logs', machine=machine, path=path, settings=settings,
            software_version='2.0.11', **kwargs).open()
        try:
            result = run_calibration_sweep(path, machine, sample_sink=recorder,
                                           should_stop=should_stop)
        except Exception as exc:
            recorder.fail(exc)
            raise
        return result, recorder.finish(result)

    def test_complete_run_stores_planned_samples_in_db_and_log(self):
        path, settings = small_path()
        machine = limited_machine()
        before = machine_snapshot(machine)
        result, summary = self.record(path, machine, settings=settings, commit_rows=50)
        self.assertEqual(machine_snapshot(machine), before)
        planned = len(path.targets)
        self.assertEqual(summary['state'], 'COMPLETED', summary)
        self.assertEqual(summary['persisted_samples'], planned)
        self.assertEqual(summary['logged_samples'], planned)
        items = log_items(summary['detail_log'])
        self.assertEqual(items[0]['type'], 'run_header')
        self.assertEqual(items[-1]['type'], 'run_footer')
        self.assertEqual(items[-1]['state'], 'COMPLETED')
        samples = [item for item in items if item['type'] == 'sample']
        self.assertEqual(len(samples), planned)
        self.assertEqual(sorted(item['seq'] for item in samples), list(range(planned)))
        with database.LearningDatabase(self.db_path) as db:
            self.assertEqual(db.count('run_id=?', (summary['run_id'],)), planned)
            state = db.run_state(summary['run_id'])
            self.assertEqual((state['state'], state['planned_samples'],
                              state['persisted_samples'], state['detail_log_lines']),
                             ('COMPLETED', planned, planned, planned))
            run = db.run(summary['run_id'])
            self.assertIsNotNone(run['finished_utc'])
            self.assertEqual(run['software_version'], '2.0.11')
            self.assertEqual(run['origin'], adapters.FAST_CUBE_ORIGIN)
            self.assertEqual(json.loads(run['parameters_json'])['settings'], settings)
            config = db.config(summary['config_id'])
            self.assertEqual(config['geometry_complete'], 0)
            counts = db.status_counts('run_id=?', (summary['run_id'],))
        self.assertEqual(counts, {'UNKNOWN': result['kinematic_ok'],
                                  'UNREACHABLE': result['failure_count']})

    def test_successful_points_are_stored_as_unknown_never_safe(self):
        path, _ = small_path()
        result, summary = self.record(path, limited_machine())
        with database.LearningDatabase(self.db_path) as db:
            ok = db.conn.execute(
                "SELECT status, verified, evidence_level, safety_class, collision_status, "
                "z1, machine_x FROM samples WHERE source_status='KINEMATIC_OK'").fetchall()
            self.assertEqual(len(ok), result['kinematic_ok'])
            self.assertGreater(len(ok), 0)
            for row in ok:
                self.assertEqual(tuple(row)[:5], ('UNKNOWN', 0, 'UNVERIFIED', None,
                                                  'NOT_CHECKED'))
                self.assertIsNotNone(row['z1'])
                self.assertIsNotNone(row['machine_x'])
            self.assertEqual(db.count("status='SAFE'"), 0)
        samples = [i for i in log_items(summary['detail_log']) if i['type'] == 'sample']
        self.assertEqual(sum(i['kinematic_status'] == 'KINEMATIC_OK' for i in samples),
                         result['kinematic_ok'])
        self.assertTrue(all(i['safety'] == 'UNKNOWN' for i in samples))

    def test_same_xyz_with_different_tilts_are_separate_records(self):
        path, _ = small_path()
        _, summary = self.record(path, MachineSimulator())
        first = path.targets[0]
        with database.LearningDatabase(self.db_path) as db:
            rows = db.conn.execute(
                'SELECT tilt_deg, azimuth_deg, test_id FROM samples WHERE local_x=? AND '
                'local_y=? AND local_z=? AND run_id=?',
                (first.x, first.y, first.z, summary['run_id'])).fetchall()
        self.assertEqual(len(rows), path.samples_per_point)
        self.assertEqual(sorted((r['tilt_deg'], r['azimuth_deg']) for r in rows),
                         sorted(path.orientations))
        self.assertEqual(len({r['test_id'] for r in rows}), path.samples_per_point)
        self.assertGreater(len({r['tilt_deg'] for r in rows}), 1)

    def test_actuator_limit_keeps_exact_motor_heights(self):
        path, _ = small_path()
        machine = limited_machine()
        _, summary = self.record(path, machine)
        lower, upper = machine.bed.actuator_limits
        with database.LearningDatabase(self.db_path) as db:
            rows = db.conn.execute(
                "SELECT seq, z1, z2, z3, reason, extra_json FROM samples "
                "WHERE source_status='ACTUATOR_LIMIT'").fetchall()
        self.assertGreater(len(rows), 0)
        for row in rows:
            target = path.targets[row['seq']]
            normal = np.array((target.nx, target.ny, target.nz))
            tilt, rotation = machine.bed._orientation_from_normal(normal)
            offsets = machine.bed._tilt_offsets(tilt, rotation)
            center, basis = machine.bed._plate_pose(
                *machine.bed._solve_radial_pose(offsets)[:2])
            exact = machine.bed._snap_actuator_roundoff(
                offsets + (center + basis @ (target.x, target.y, target.z))[2])
            np.testing.assert_allclose((row['z1'], row['z2'], row['z3']), exact,
                                       atol=1e-9, rtol=0)
            violations = json.loads(row['extra_json'])['violations']
            motors = (row['z1'], row['z2'], row['z3'])
            outside = [f'Z{i}' for i, v in enumerate(motors, 1) if v < lower or v > upper]
            self.assertEqual([v['axis'] for v in violations if v['axis'][0] == 'Z'], outside)
            for item in violations:
                if item['axis'][0] == 'Z':
                    self.assertEqual(item['value_mm'], motors[int(item['axis'][1]) - 1])
                    self.assertIn(repr(item['value_mm']), row['reason'])

    def test_database_reads_back_after_close_and_reopen(self):
        path, _ = small_path()
        _, summary = self.record(path, limited_machine())
        samples = [i for i in log_items(summary['detail_log']) if i['type'] == 'sample']
        by_seq = {item['seq']: item for item in samples}
        with database.LearningDatabase(self.db_path) as db:
            rows = list(db.iter_samples('run_id=?', (summary['run_id'],), batch_size=17))
            self.assertEqual(db.schema_version, database.SCHEMA_VERSION)
        self.assertEqual(len(rows), len(path.targets))
        for row in rows:
            item = by_seq[row['seq']]
            self.assertEqual([row['local_x'], row['local_y'], row['local_z']], item['local'])
            self.assertEqual([row['z1'], row['z2'], row['z3']], item['z_mm'])
            self.assertEqual([row['machine_x'], row['machine_y'], row['machine_z']],
                             item['head_xyz'])
            self.assertEqual((row['tilt_deg'], row['azimuth_deg']),
                             (item['tilt_deg'], item['azimuth_deg']))
            self.assertEqual(row['source_status'], item['kinematic_status'])
            self.assertEqual(row['layer_id'], item['layer'])
            self.assertEqual(json.loads(row['extra_json'])['grid_index'], item['grid_index'])
            self.assertEqual(row['config_id'], summary['config_id'])

    def test_cancelled_run_keeps_stored_samples_and_is_not_finished(self):
        path, _ = small_path(layer_height=25.0)
        calls = []
        result, summary = self.record(path, MachineSimulator(), commit_rows=1,
                                      should_stop=lambda: calls.append(1) or len(calls) > 2)
        self.assertFalse(result['completed'])
        self.assertEqual(summary['state'], 'CANCELLED')
        self.assertEqual(summary['persisted_samples'], result['processed_points'])
        self.assertGreater(summary['persisted_samples'], 0)
        self.assertLess(summary['persisted_samples'], len(path.targets))
        with database.LearningDatabase(self.db_path) as db:
            self.assertIsNone(db.run(summary['run_id'])['finished_utc'])
            self.assertEqual(db.run_state(summary['run_id'])['state'], 'CANCELLED')
            self.assertEqual(db.count('run_id=?', (summary['run_id'],)),
                             result['processed_points'])

    def test_database_error_keeps_committed_samples_and_marks_failed(self):
        path, _ = small_path(layer_height=25.0)
        original = database.LearningDatabase.insert_rows
        calls = []

        def failing(db, rows, **kwargs):
            calls.append(len(rows))
            if len(calls) == 3:
                raise sqlite3.OperationalError('disk I/O error (szimulált)')
            return original(db, rows, **kwargs)

        with mock.patch.object(database.LearningDatabase, 'insert_rows', failing):
            try:
                _, summary = self.record(path, MachineSimulator(), commit_rows=1,
                                         queue_items=1)
            except adapters.FastCubePersistenceError:
                pass        # the sweep noticed the writer failure while running
            else:           # the sweep finished first: finish() must not complete
                self.assertEqual(summary['state'], 'FAILED')
        committed = sum(calls[:2])
        with database.LearningDatabase(self.db_path) as db:
            run_id = db.conn.execute('SELECT run_id FROM runs').fetchone()[0]
            state = db.run_state(run_id)
            self.assertEqual(state['state'], 'FAILED')
            self.assertIn('szimulált', state['error'])
            self.assertEqual(db.count('run_id=?', (run_id,)), committed)
            self.assertEqual(state['persisted_samples'], committed)
            self.assertIsNone(db.run(run_id)['finished_utc'])
        log = next((self.dir / 'logs').glob('*.jsonl'))
        footer = log_items(log)[-1]
        self.assertEqual((footer['type'], footer['state'], footer['persisted_samples']),
                         ('run_footer', 'FAILED', committed))

    def test_detail_logs_are_numbered_without_a_date(self):
        path, _ = small_path()
        (self.dir / 'logs').mkdir()
        (self.dir / 'logs' / 'fastcube-20261121T123929Z-2faf29a2.jsonl').write_text('')
        (self.dir / 'logs' / 'fastcube_0007.jsonl').write_text('')    # earlier run
        names = []
        for _ in range(2):
            _, summary = self.record(path, MachineSimulator())
            names.append((Path(summary['detail_log']).name, summary['run_id']))
        self.assertEqual([n for n, _ in names], ['fastcube_0008.jsonl', 'fastcube_0009.jsonl'])
        for name, run_id in names:
            self.assertRegex(run_id, r'^fastcube-\d{4}-[0-9a-f]{8}$')
            self.assertTrue(run_id.startswith(name[:-6].replace('_', '-')))
            self.assertNotRegex(name + run_id, r'20\d{6}')

    def test_failed_start_releases_the_reserved_log_number(self):
        path, _ = small_path()
        self.record(path, MachineSimulator(), run_id='same-run')
        with self.assertRaises(adapters.FastCubePersistenceError):
            self.record(path, MachineSimulator(), run_id='same-run')
        self.assertEqual(sorted(p.name for p in (self.dir / 'logs').glob('*.jsonl')),
                         ['fastcube_0001.jsonl'])

    def test_unwritable_database_fails_before_any_sample(self):
        (self.dir / 'blocked').mkdir()
        recorder = adapters.FastCubeRecorder(
            self.dir / 'blocked', self.dir / 'logs', machine=MachineSimulator(),
            path=small_path()[0])
        with self.assertRaises(adapters.FastCubePersistenceError):
            recorder.open()


_JOB_SCRIPT = textwrap.dedent('''
    import json, sys, copy
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    out = Path(sys.argv[2])
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PySide6.QtCore import QEventLoop, QTimer
    app = QApplication([])
    QMessageBox.warning = QMessageBox.critical = staticmethod(lambda *a, **k: None)
    from core.ui.main_window import MainWindow
    from core.ui.model_jobs import ModelJob

    def snapshot(w):
        m = w.machine
        return json.dumps([m.bed.motors.tolist(), [m.gantry.x, m.gantry.y],
                           [m.head.x, m.head.y, m.head.z], len(w.segments),
                           id(w.mesh), w.view_selector.currentText(),
                           w._calibration_index], default=str)

    def run(w, db_path):
        w.learning_db_path = db_path
        w.detail_log_dir = out / 'logs'
        w.calibration_spacing.setCurrentIndex(0)
        w.calibration_layer_height.setValue(10.0)
        w.calibration_max_tilt.setValue(10.0)
        w.calibration_tilt_step.setValue(5.0)
        w.calibration_azimuth_step.setValue(120.0)
        before = snapshot(w)
        events = []
        w._log_event = lambda name, **f: events.append([name, f])
        w.run_fast_calibration_test()
        loop = QEventLoop()
        outcome = ('calibration_fast_finished', 'calibration_fast_incomplete',
                   'model_job_failed')
        def poll():
            # Wait for the job's own outcome event, not only for the thread
            # bookkeeping (one run saw them arrive in the other order).
            if w._job_thread is None and any(e[0] in outcome for e in events):
                loop.quit()
        timer = QTimer(); timer.timeout.connect(poll); timer.start(50)
        QTimer.singleShot(240000, loop.quit)
        loop.exec()
        return {'before': before, 'after': snapshot(w), 'status': w.path_status.text(),
                'events': [e[0] for e in events],
                'result': w.last_fast_calibration, 'finished_event': next(
                    (e[1] for e in events if e[0].startswith('calibration_fast')), None)}

    w = MainWindow()
    report = {'ok': run(w, out / 'db.sqlite')}
    w.last_fast_calibration = None
    (out / 'blocked').mkdir()
    report['db_error'] = run(w, out / 'blocked')
    out.joinpath('report.json').write_text(json.dumps(report, default=str))
''')


def _qt_available():
    try:
        import PySide6  # noqa: F401
    except ImportError:
        return False
    return True


@unittest.skipUnless(_qt_available(), 'PySide6 nincs telepítve')
class GuiFastCalibrationTests(unittest.TestCase):
    """The real MainWindow + ModelJob in a separate process (active source)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        out = Path(cls.tmp.name)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        env.pop('FIVEAXIS_LEARNING_DB', None)
        process = subprocess.run([sys.executable, '-c', _JOB_SCRIPT, str(SOURCE), str(out)],
                                 env=env, capture_output=True, text=True, timeout=600)
        if process.returncode:
            raise AssertionError(process.stdout + process.stderr)
        cls.report = json.loads((out / 'report.json').read_text())
        cls.out = out

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_gui_shows_processed_and_persisted_counts_and_log_path(self):
        ok = self.report['ok']
        persistence = ok['result']['persistence']
        self.assertEqual(persistence['state'], 'COMPLETED')
        self.assertEqual(persistence['persisted_samples'], ok['result']['total_points'])
        self.assertIn('Gyors kinematikai mérés kész', ok['status'])
        self.assertIn(f'Tartósan mentve: {persistence["persisted_samples"]:,}', ok['status'])
        self.assertIn(persistence['detail_log'], ok['status'])
        self.assertIn('calibration_fast_finished', ok['events'])
        self.assertEqual(ok['finished_event']['persistence']['detail_log'],
                         persistence['detail_log'])
        with database.LearningDatabase(self.out / 'db.sqlite') as db:
            self.assertEqual(db.count('run_id=?', (persistence['run_id'],)),
                             ok['result']['total_points'])

    def test_machine_and_view_state_do_not_change(self):
        for case in ('ok', 'db_error'):
            self.assertEqual(self.report[case]['before'], self.report[case]['after'], case)

    def test_storage_failure_is_not_shown_as_success(self):
        failed = self.report['db_error']
        self.assertIsNone(failed['result'])
        self.assertNotIn('kész', failed['status'])
        self.assertIn('hiba', failed['status'].lower())
        self.assertIn('model_job_failed', failed['events'])
        self.assertNotIn('calibration_fast_finished', failed['events'])


if __name__ == '__main__':
    unittest.main()
