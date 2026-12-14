"""RUNTIME-LOG-01: what the runtime log tells about models, slicing, headless runs, freezes and
errors of the main window.

Runs offscreen with a real ``RuntimeLog``; the log, the STL files, the exports, the knowledge
store and the learning database are temporary. No headless process is started.
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import numpy as np
import trimesh
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from core.machine import machine_profiles as mp
from core.runtime_log import RuntimeLog
from core.slicing import reference_layer_sequence as rls
from core.ui import headless_log, layer_log, model_log
from core.ui import main_window as mw
from core.ui.freeze_watch import FreezeWatch

FLAT_STL = ('solid t\nfacet normal 0 0 0\nouter loop\nvertex 0 0 0\nvertex 1 0 0\n'
            'vertex 0 1 0\nendloop\nendfacet\nendsolid t\n')


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


def sequence(mode=rls.S0_PLANAR_XY, **params):
    mesh = rls.rps.prepare_mesh(trimesh.creation.box((10, 10, 10)))
    return rls.generate_sequence(mesh, 'm', rls.SequenceParams(mode=mode, **params))


class RangeTests(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(layer_log.ranges([]), '')
        self.assertEqual(layer_log.ranges([7, 1, 3, 2]), '1–3, 7')
        self.assertTrue(layer_log.ranges(range(1, 200, 2)).endswith('29, …'))


class ResultTests(unittest.TestCase):
    def test_clean_sequence(self):
        seq = sequence()
        fields = layer_log.result_fields(seq, 1.25)
        self.assertEqual(fields['status'], rls.GEOMETRY_OK)
        self.assertEqual((fields['layers'], fields['layers_ok']), (len(seq), len(seq)))
        self.assertEqual((fields['problems'], fields['problem_layers_not_listed']), ([], 0))
        self.assertEqual(fields['message'],
                         f'Szeletelés kész: {len(seq)} réteg, 1.2 s; nincs hibás réteg')

    def test_rejected_sections_share_one_entry(self):
        seq = sequence(step_mm=1.0)
        for i in (2, 3, 6):
            seq.layers[i].geometric_status = rls.UNRESOLVED
            seq.layers[i].warning_flags = ['SECTION_AMBIGUOUS_MATERIAL']
        fields = layer_log.result_fields(seq, 1.0)
        self.assertIn('3 nem ellenőrizhető (3–4, 7)', fields['message'])
        self.assertEqual(fields['problems'], [{
            'layers': '3–4, 7', 'status': rls.UNRESOLVED,
            'z_mm': [round(seq.layers[i].z_level_mm, 3) for i in (2, 6)],
            'reasons': ['elutasított metszet: nem egyértelmű, hol van anyag '
                        '(AMBIGUOUS_MATERIAL)']}])

    def test_crossing_layers_name_the_layers_they_cross(self):
        seq = sequence(rls.S2_VARIABLE_TILT, step_mm=0.5, tilt_deg=30.0, s2_preset='crossing')
        fields = layer_log.result_fields(seq, 1.0)
        bad = [l.index + 1 for l in seq.layers if l.geometric_status == rls.GEOMETRY_INVALID]
        self.assertTrue(bad)
        self.assertEqual(fields['status'], rls.GEOMETRY_INVALID)
        self.assertIn(f'{len(bad)} hibás ({layer_log.ranges(bad)})', fields['message'])
        pair = next(p for p in seq.pairs if p.status == rls.GEOMETRY_INVALID)
        text = '; '.join(layer_log.reasons(seq, seq.layers[pair.lower_index]))
        self.assertIn(f'a szomszédos réteggel ({pair.upper_index + 1}.)', text)
        self.assertIn(f'{pair.min_distance_mm:.3f} mm', text)

    def test_every_problem_layer_has_a_reason_and_the_list_is_bounded(self):
        seq = sequence(rls.S2_VARIABLE_TILT, step_mm=0.1, tilt_deg=30.0, s2_preset='crossing')
        fields = layer_log.result_fields(seq, 1.0)
        self.assertEqual(len(fields['problems']), layer_log.MAX_LISTED)
        self.assertGreater(fields['problem_layers_not_listed'], 0)
        for layer in seq.layers:
            self.assertEqual(bool(layer_log.reasons(seq, layer)),
                             layer.geometric_status != rls.GEOMETRY_OK)
        json.dumps(fields)


def write_stl(path, triangles, ascii_file=False):
    """Exactly these triangles (a trimesh export would be free to clean them)."""
    triangles = np.asarray(triangles, dtype='<f4')
    if ascii_file:
        path.write_text('solid t\n' + ''.join(
            'facet normal 0 0 0\nouter loop\n'
            + ''.join('vertex {:.9g} {:.9g} {:.9g}\n'.format(*v) for v in t)
            + 'endloop\nendfacet\n' for t in triangles) + 'endsolid t\n', encoding='utf-8')
    else:
        rows = np.zeros(len(triangles), dtype=[('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')])
        rows['v'] = triangles
        path.write_bytes(bytes(80) + len(triangles).to_bytes(4, 'little') + rows.tobytes())
    return path


def box_with_flap(height):
    """A 10 mm box and one more triangle of this height on its edge at x = y = 0."""
    box = trimesh.creation.box((10, 10, 10), transform=trimesh.transformations.
                               translation_matrix((5, 5, 5))).triangles
    return [*box, [(0, 0, 0), (0, 0, 10), (-height, -height, 5)]]


class ModelLogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_file_facts(self):
        box = trimesh.creation.box((10, 10, 10)).triangles
        for ascii_file in (False, True):
            path = write_stl(self.root / f'{ascii_file}.stl', box, ascii_file)
            self.assertEqual(model_log.file_facts(path), {
                'file_bytes': path.stat().st_size, 'file_triangles': 12})
        self.assertEqual(model_log.file_facts(self.root / 'nincs.stl'), {})
        (self.root / 'rövid.stl').write_bytes(b'x')
        self.assertEqual(model_log.file_facts(self.root / 'rövid.stl')['file_triangles'], 0)

    def test_discarded_repair_is_not_called_a_repair(self):
        mesh = trimesh.creation.box((10, 10, 10))
        preparation = SimpleNamespace(
            mode='robust', original=mesh, decision='REJECTED', record={'preprocess': {
                'violations': ['EULER_CHANGED'], 'mesh_normalization': {'repairs': [
                    {'rule': 'DANGLING_FLAP_FACE_V1', 'status': 'APPLIED'}]}}})
        fields = model_log.loaded_fields('k.stl', mesh, preparation, {})
        self.assertEqual(fields['repairs'], {'discarded': ['1 kilógó háromszög törölve']})
        self.assertIn('javítás elvetve, az eredeti háló maradt: EULER_CHANGED',
                      fields['message'])
        self.assertNotIn('javítva:', fields['message'])


class HeadlessLogTests(unittest.TestCase):
    def test_every_point_is_in_one_group_and_the_unknown_is_never_good(self):
        counts = headless_log.point_counts({
            'VALID': 5, 'OUT_OF_LIMITS': 3, 'UNREACHABLE': 1, 'COLLISION': 2,
            'STL_TIP_INTERFERENCE_APPROX': 1, 'ERROR': 1, 'VALID_NOZZLE_Z_SHIFTED': 1})
        self.assertEqual(counts, {'points': 14, 'good': 5, 'unreachable': 4, 'colliding': 3,
                                  'undecided': 2})
        self.assertEqual(headless_log.counts_text(counts, True),
                         '14 pont: 5 jó, 4 elérhetetlen, 3 ütközik, 2 nem dönthető el')
        text = headless_log.counts_text(headless_log.point_counts({'KINEMATIC_OK': 2}), False)
        self.assertEqual(text, '2 pont: 2 elérhető, 0 elérhetetlen '
                               '(a gép ütközését nem vizsgálta)')

    def test_summary_of_every_kind_of_run(self):
        cases = {
            'stl': ({'collision_mode': 'pose', 'stl': '../m/kocka.stl', 'stl_clearance_mm': 0.5,
                     'geometry_preparation': {'geometry_mode': 'robust'},
                     'status_counts': {'VALID': 2, 'COLLISION': 1}}, (3, 2, 0, 1), True),
            'generate': ({'collision_mode': 'none', 'stl': None,
                          'status_counts': {'KINEMATIC_OK': 4}}, (4, 4, 0, 0), False),
            'calibration': ({'collision_mode': 'none', 'mode': 'calibration_cube',
                             'status_counts': {'KINEMATIC_OK': 4, 'ACTUATOR_LIMIT': 6}},
                            (10, 4, 6, 0), False),
            'replay': ({'mode': 'pose', 'runs': [{'status_counts': {'VALID': 1}}, {
                'status_counts': {'VALID': 2, 'UNREACHABLE': 1}}]}, (4, 3, 1, 0), True)}
        self.assertEqual(set(cases), set(headless_log.SUMMARIES))
        with tempfile.TemporaryDirectory() as out:
            for mode, (summary, expected, checked) in cases.items():
                with self.subTest(mode):
                    (Path(out) / headless_log.SUMMARIES[mode]).write_text(json.dumps(summary))
                    fields = headless_log.result_fields(mode, 'Próba', out)
                    self.assertEqual(tuple(fields[k] for k in (
                        'points', 'good', 'unreachable', 'colliding')), expected)
                    self.assertEqual(fields['collision_checked'], checked)
                    if mode == 'stl':
                        self.assertEqual((fields['model'], fields['geometry_mode'],
                                          fields['clearance_mm']), ('kocka.stl', 'robust', 0.5))
                        self.assertEqual(fields['message'], 'Próba kész: kocka.stl, 3 pont: 2 jó, '
                                                            '0 elérhetetlen, 1 ütközik')


class FreezeTests(unittest.TestCase):
    LIMIT_S = 0.4

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = RuntimeLog(Path(tmp.name))
        self.addCleanup(self.log.finish)
        self.watch = FreezeWatch(self.log, limit_s=self.LIMIT_S, interval_s=0.02)
        self.watch.start()
        self.addCleanup(self.watch.stop)

    def turn(self, seconds):
        """A living event loop, without the work of the other tests' windows."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            QCoreApplication.sendPostedEvents(self.watch)
            time.sleep(0.002)

    def events(self):
        rows = [json.loads(line) for line in
                self.log.path.read_text(encoding='utf-8').splitlines()]
        return [r for r in rows if r['event'].startswith('window_')]

    def freeze(self):
        """Keep the GUI thread from its event loop."""
        time.sleep(1.2)

    def hold_the_interpreter(self):
        """What a long numpy call in a loading thread does to all other threads."""
        interval = sys.getswitchinterval()
        sys.setswitchinterval(30)
        end = time.monotonic() + 1.2
        while time.monotonic() < end:
            pass
        sys.setswitchinterval(interval)
        time.sleep(0.3)

    def check_frozen(self, place):
        for _ in range(100):
            self.turn(0.05)
            if len(self.events()) >= 2:
                break
        frozen, recovered = self.events()
        self.assertEqual((frozen['event'], recovered['event']),
                         ('window_frozen', 'window_recovered'))
        self.assertIn(place, frozen['message'])
        self.assertIn(place, recovered['message'])
        self.assertEqual(frozen['recent_actions'], self.log.recent_actions())
        self.assertTrue(0.9 <= recovered['seconds'] < 3.0, recovered)
        return frozen

    def test_living_window_is_silent_and_the_watch_ends_at_once(self):
        self.turn(1.0)
        started = time.monotonic()
        self.watch.stop()
        self.assertLess(time.monotonic() - started, 0.9)
        self.assertFalse(self.watch._thread.is_alive())
        time.sleep(2 * self.LIMIT_S)                    # no event loop any more: no freeze
        self.assertEqual(self.events(), [])

    def test_freeze_is_logged_while_it_lasts_and_when_it_ends(self):
        self.turn(0.2)
        self.log.action('gomb')
        self.freeze()
        self.assertEqual([e['event'] for e in self.events()], ['window_frozen'])    # already
        frozen = self.check_frozen('freeze')
        self.assertTrue(any(line.endswith(' freeze') for line in frozen['stack']))
        self.assertTrue(frozen['recent_actions'][-1].endswith('gomb'))

    def test_freeze_that_stops_the_watch_as_well_is_still_found(self):
        self.turn(0.2)
        self.addCleanup(sys.setswitchinterval, sys.getswitchinterval())
        thread = threading.Thread(target=self.hold_the_interpreter)
        thread.start()
        self.addCleanup(thread.join)
        frozen = self.check_frozen('háttérben')
        self.assertTrue(frozen['background'][0].endswith(' hold_the_interpreter'))


class WindowLogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
        env['FIVEAXIS_LEARNING_DB'] = str(self.root / 'learning.sqlite')
        self.log = RuntimeLog(self.root / 'logs')
        self.addCleanup(self.log.finish)
        with mock.patch.dict(os.environ, env, clear=True):
            self.w = mw.MainWindow(runtime_log=self.log, machine_profile=mp.CONFIG_V1_2)
        self.addCleanup(self.w.deleteLater)
        self.w.headless_panel.results_root = self.root / 'gui'
        self.w.geometry_knowledge_path = self.root / 'k' / 'k.sqlite'
        self.pv = self.w.reference_plane_preview
        self.pv.export_root, self.pv.layer_export_root = self.root / 'a', self.root / 'b'
        patch = mock.patch.object(QMessageBox, 'critical')
        patch.start()
        self.addCleanup(patch.stop)
        self.box = self.root / 'kocka.stl'
        trimesh.creation.box((10, 10, 10)).export(str(self.box))

    def wait(self, done):
        limit = time.monotonic() + 60
        while not done():
            self.assertLess(time.monotonic(), limit, 'időtúllépés')
            APP.processEvents()
            time.sleep(0.002)

    def load(self, path):
        self.assertTrue(self.w._start_model_job('load', path))
        self.wait(lambda: self.w._job_thread is None)

    def events(self, *names):
        rows = [json.loads(line) for line in
                self.log.path.read_text(encoding='utf-8').splitlines()]
        return [r for r in rows if r['event'].startswith(names)]

    def capture(self):
        """The hooks of the application, with a silent terminal; undone after the test."""
        for owner in (sys, threading):
            patch = mock.patch.object(owner, 'excepthook', lambda *a: None)
            patch.start()
            self.addCleanup(patch.stop)
        self.log.capture_errors()

    # -- model
    def test_loaded_model_is_described(self):
        box = list(trimesh.creation.box((10, 20, 30)).triangles)
        path = write_stl(self.root / 'doboz.stl', [*box, box[0], [box[0][0]] * 3])
        self.load(path)
        [e] = self.events('stl_loaded')
        self.assertEqual((e['model'], e['size_mm'], e['scale'], e['triangles'], e['vertices']),
                         ('doboz.stl', [10.0, 20.0, 30.0], 1.0, 12, 8))
        self.assertEqual((e['file_triangles'], e['file_bytes'], e['geometry_mode']),
                         (14, path.stat().st_size, 'legacy'))
        self.assertEqual(e['repairs'],
                         {'done': ['2 nulla területű vagy ismétlődő háromszög törölve']})
        self.assertGreaterEqual(e['seconds'] + 0.1, e['read_seconds'] + e['display_seconds'])
        self.assertTrue(e['message'].startswith(
            'STL betöltve: doboz.stl, 10.0 × 20.0 × 30.0 mm, 12 háromszög; javítva: 2 nulla'))

    def test_repairs_of_the_geometry_modes_are_named(self):
        small = write_stl(self.root / 'kis.stl', box_with_flap(0.02))
        large = write_stl(self.root / 'nagy.stl', box_with_flap(1.0))
        for self.w.geometry_mode in ('normalized', 'robust'):
            for path in (small, large, self.box):
                self.load(path)
        for mode, rows in zip(('normalized', 'robust'), (self.events('stl_loaded')[:3],
                                                         self.events('stl_loaded')[3:])):
            with self.subTest(mode):
                self.assertEqual([r['geometry_mode'] for r in rows], [mode] * 3)
                self.assertEqual([r['repairs'] for r in rows], [
                    {'done': ['1 kilógó háromszög törölve']},
                    {'not_repaired': ['1 él kettőnél több háromszöggel '
                                      '(FLAP_HEIGHT_ABOVE_LIMIT)']}, {}])
                self.assertGreater(rows[0]['max_deviation_mm'], 0.0)
                self.assertIn('javítva: 1 kilógó háromszög törölve (eltérés ≤',
                              rows[0]['message'])
                self.assertIn('nem javítható: 1 él', rows[1]['message'])
                self.assertIn('nem kellett javítani', rows[2]['message'])
                self.assertIn('prepare_seconds', rows[0])

    def test_scale_is_logged_when_it_stops_changing(self):
        self.load(self.box)
        self.w._scale_log_timer.setInterval(50)
        for scale in (1.5, 2.0, 3.0):
            self.w.mesh_scale.setValue(scale)
        self.wait(lambda: self.events('model_scaled'))
        self.w.mesh_scale.setValue(2.0)
        self.w.mesh_scale.setValue(3.0)                     # nothing changed in the end
        self.wait(lambda: not self.w._scale_log_timer.isActive())
        [e] = self.events('model_scaled')
        self.assertEqual((e['model'], e['scale'], e['size_mm']),
                         ('kocka.stl', 3.0, [30.0, 30.0, 30.0]))
        self.load(self.box)                                 # back to 1, as a new model
        self.assertFalse(self.w._scale_log_timer.isActive())
        self.w.mesh_scale.setValue(3.0)
        self.assertTrue(self.w.close())                     # before the timer
        self.assertEqual([e['event'] for e in self.events('model_scaled', 'window_closed')],
                         ['model_scaled', 'model_scaled', 'window_closed'])

    def test_failed_and_cancelled_loads_name_the_file_and_the_time(self):
        self.load(self.root / 'nincs.stl')
        self.assertTrue(self.w._start_model_job('load', self.box))
        self.assertTrue(self.w.cancel_model_load())
        self.wait(lambda: self.w._job_thread is None)
        failed, cancelled = self.events('model_job_failed', 'model_job_cancelled')
        self.assertEqual((failed['filename'], cancelled['filename']), ('nincs.stl', 'kocka.stl'))
        self.assertGreaterEqual(failed['seconds'], 0.0)
        self.assertIn('megszakítva: kocka.stl', cancelled['message'])
        self.assertEqual(self.events('stl_loaded'), [])

    def test_logging_never_stops_the_load(self):
        with mock.patch.object(model_log, 'loaded_fields', side_effect=KeyError('x')):
            self.load(self.box)
        self.assertEqual(self.w._model_stl_path, self.box)
        self.assertEqual(self.events('model_job_failed'), [])
        [e] = self.events('stl_loaded')
        self.assertEqual(e['triangles'], 12)
        self.assertIn('nem sikerült', e['message'])

    # -- slicing
    def test_generation_is_logged_from_start_to_export(self):
        self.load(self.box)
        self.pv.seq_step_spin.setValue(2.0)
        self.pv.generate_button.click()
        self.wait(lambda: self.pv.builder is None)
        self.pv.export_layers_button.click()
        self.pv.export_button.click()
        start, end, layers, plane = self.events('layers_', 'slice_')
        self.assertEqual([e['event'] for e in (start, end, layers, plane)],
                         ['layers_started', 'layers_finished', 'layers_exported',
                          'slice_exported'])
        for e in (start, end, layers, plane):
            self.assertEqual((e['model'], e['geometry_mode'], e['scale']),
                             ('kocka.stl', 'legacy', 1.0))
        self.assertEqual((start['settings']['mode'], start['settings']['step_mm']),
                         (rls.S0_PLANAR_XY, 2.0))
        self.assertEqual(start['sequence_id'], end['sequence_id'])
        self.assertEqual(end['layers'], len(self.pv.sequence))
        self.assertTrue(end['complete'])
        self.assertTrue(list(Path(layers['directory']).glob('LAYER_SEQUENCE.json')))

    def test_cancelled_and_dropped_generations_are_told_apart(self):
        self.assertFalse(self.pv.start_layer_generation())              # no model
        self.load(self.box)
        self.assertTrue(self.pv.start_layer_generation())
        self.pv.builder.step(2)
        self.pv.cancel_button.click()
        self.assertTrue(self.pv.start_layer_generation())
        self.pv.builder.step(1)
        self.w.mesh_scale.setValue(2.0)
        self.assertTrue(self.pv.start_layer_generation())
        self.assertTrue(self.w.close())
        rows = self.events('layers_', 'window_closed')
        self.assertEqual([r['event'] for r in rows], [
            'layers_rejected', 'layers_started', 'layers_cancelled', 'layers_started',
            'layers_dropped', 'layers_started', 'layers_dropped', 'window_closed'])
        self.assertIn('nincs modell', rows[0]['message'])
        self.assertEqual((rows[2]['layers'], rows[2]['complete']), (2, False))
        self.assertIn('megszakítva', rows[2]['message'])
        self.assertIn('megváltozott', rows[4]['message'])
        self.assertIn('ablak', rows[6]['message'])

    def test_logging_never_stops_the_slicing(self):
        self.load(self.box)
        with mock.patch.object(layer_log, 'result_fields', side_effect=KeyError('x')):
            self.assertTrue(self.pv.generate_layers_now().complete)
        [end] = self.events('layers_finished')
        self.assertIn('nem sikerült', end['message'])

    # -- errors
    def test_error_in_a_slot_tells_what_happened_before(self):
        self.capture()
        self.load(self.box)
        self.pv.generate_layers_now()
        with mock.patch.object(self.pv, 'export_layer_sequence',
                               side_effect=PermissionError('tele a lemez')):
            self.pv.reset_button.click()
            for _ in range(12):
                self.pv.export_layers_button.click()
        first, repeated = self.events('application_error')
        self.assertEqual((first['error_type'], first['error']),
                         ('PermissionError', 'tele a lemez'))
        self.assertTrue(first['recent_actions'][-1].endswith('Rétegsorozat exportja'))
        self.assertTrue(first['recent_actions'][-2].endswith('Nézet visszaállítása'))
        self.assertEqual(first['state']['model'], 'kocka.stl')
        self.assertIsNone(first['state']['generating_layer'])
        self.assertIn('_logged_export', '\n'.join(first['traceback']))
        self.assertEqual((repeated['event'], repeated['count']),
                         ('application_error_repeated', 10))

    def test_only_a_program_error_of_a_load_has_a_traceback(self):
        flat = self.root / 'lapos.stl'
        flat.write_text(FLAT_STL, encoding='utf-8')
        self.w.geometry_mode = 'robust'
        self.load(flat)
        with mock.patch('core.slicing.geometry_integration.prepare', side_effect=KeyError('w')):
            self.load(self.box)                                         # in the worker
        with mock.patch.object(self.w, '_replace_model', side_effect=KeyError('g')):
            self.load(self.box)                                         # in the GUI thread
        refused, worker, gui = self.events('model_job_failed')
        self.assertEqual([e['category'] for e in (refused, worker, gui)],
                         ['GEOMETRY', 'PROGRAM', 'PROGRAM'])
        self.assertEqual((refused['filename'], refused['geometry_mode']),
                         ('lapos.stl', 'robust'))
        self.assertNotIn('traceback', refused)
        self.assertIn('_load', '\n'.join(worker['traceback']))
        self.assertIn('_model_job_succeeded', '\n'.join(gui['traceback']))

    # -- headless
    def test_finished_headless_run_tells_the_points(self):
        panel = self.w.headless_panel
        panel.mode, panel.out, panel.started = 'stl', self.root / 'ki', time.perf_counter()
        panel._done('Kész · ki', ok=True)                   # no summary: said, not hidden
        panel.out.mkdir()
        (panel.out / headless_log.SUMMARIES['stl']).write_text(json.dumps({
            'collision_mode': 'pose', 'stl': 'kocka.stl', 'stl_clearance_mm': 0.0,
            'status_counts': {'VALID': 250, 'OUT_OF_LIMITS': 143, 'COLLISION': 7}}))
        panel._done('Kész · ki', ok=True)
        unreadable, e = self.events('headless_finished')
        self.assertIn('az eredmény nem olvasható', unreadable['message'])
        self.assertNotIn('points', unreadable)
        self.assertEqual(e['message'], 'STL ellenőrzése kész: kocka.stl, 400 pont: 250 jó, '
                                       '143 elérhetetlen, 7 ütközik')
        self.assertEqual((e['points'], e['good'], e['unreachable'], e['colliding']),
                         (400, 250, 143, 7))
        self.assertEqual((e['model'], e['geometry_mode'], e['out']),
                         ('kocka.stl', 'legacy', str(panel.out)))
        self.assertGreaterEqual(e['seconds'], 0.0)
        self.assertIn('Kész · ki', panel.status.text())

    def test_failed_headless_run_keeps_the_end_of_its_output(self):
        panel = self.w.headless_panel
        panel.mode, panel.out = 'stl', self.root / 'ki'
        panel.output.setPlainText('\n'.join(f'sor {i}' for i in range(50)))
        panel._done('Hiba (kilépési kód 1)')
        panel._done('Kész', ok=True)
        failed, finished = self.events('headless_')
        self.assertEqual((failed['event'], failed['output_tail'][0], len(failed['output_tail'])),
                         ('headless_failed', 'sor 30', 20))
        self.assertNotIn('output_tail', finished)


if __name__ == '__main__':
    unittest.main()
