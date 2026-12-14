"""Slicing and model preparation in the background, the faster slicing core, thinned drawing and
the tilt ramp fitted to the model.

The faster parts of the core are compared with short, slow versions of the same rules. The window
runs offscreen; STL files, log, exports and the learning database are temporary.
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
from PySide6.QtWidgets import QApplication, QMessageBox

from core.machine import machine_profiles as mp
from core.mesh_io import load_stl
from core.runtime_log import RuntimeLog
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps
from core.ui import layer_jobs, layer_log, layer_outlines, model_jobs
from core.ui import main_window as mw
from core.ui import reference_plane_preview as rpp
from core.ui import test_main_window_reference_plane_preview as rpt
from core.unique_rows import first_rows, unique_rows

MAIN = threading.get_ident()


def setUpModule():
    global APP
    APP = rpt.APP = QApplication.instance() or QApplication([])


def box(size, at=(0, 0, 0), hollow=False):
    mesh = trimesh.creation.box(size)
    mesh.apply_translation(np.asarray(at) + (0, 0, size[2] / 2))
    if hollow:
        mesh.invert()
    return mesh


def prepared(*parts):
    return rps.prepare_mesh(trimesh.util.concatenate(list(parts)))


def tubes(count):
    """``count``² separate square tubes, and a block inside every second one."""
    parts = []
    for k in range(count * count):
        at = (20 * (k % count), 20 * (k // count), 0)
        parts += [box((16, 16, 10), at), box((12, 12, 10), at, hollow=True)]
        if k % 2:
            parts.append(box((6, 6, 10), at))
    return parts


class CoreTests(unittest.TestCase):
    def assert_same(self, got, expected):
        for a, b in zip(got, expected):
            self.assertEqual((a.dtype, a.shape, a.tobytes()), (b.dtype, b.shape, b.tobytes()))

    def test_unique_rows_are_those_of_numpy(self):
        rng = np.random.default_rng(5)
        with mock.patch.object(np, 'unique', side_effect=AssertionError('slow way')):
            fast = [unique_rows(rng.integers(0, 4, (500, 3)) * 0.5 + 1)]
        rng = np.random.default_rng(5)
        self.assert_same(fast[0], np.unique(rng.integers(0, 4, (500, 3)) * 0.5 + 1, axis=0,
                                            return_inverse=True))
        for rows in (rng.choice([-1.0, -0.0, 0.0, 2.5], (400, 3)), rng.normal(size=(50, 3)),
                     np.zeros((0, 3)), np.ones((1, 3)), rng.integers(0, 3, (60, 3))):
            self.assert_same(unique_rows(rows), np.unique(rows, axis=0, return_inverse=True))
        rows = rng.integers(0, 5, (300, 3))
        self.assert_same([first_rows(rows)], [np.unique(rows, axis=0, return_index=True)[1]])

    def test_edge_counts(self):
        md = prepared(box((10, 10, 10)), box((10, 10, 10), (10, 0, 0)))
        expected = {}
        for a, b, c in md.faces.tolist():
            for pair in ((a, b), (b, c), (c, a)):
                key = tuple(sorted(pair))
                expected[key] = expected.get(key, 0) + 1
        counts = md.edge_face_count
        self.assertEqual(dict(counts.items()), expected)
        self.assertEqual((counts, len(counts), list(counts)),
                         (expected, len(expected), sorted(expected)))
        self.assertIn(4, set(counts.values()))                  # the edges both boxes share
        pair = next(iter(expected))
        self.assertEqual((counts[pair], counts.get((0, 10 ** 6), 0)), (expected[pair], 0))
        self.assertNotIn((-1, 10 ** 6), counts)
        with self.assertRaises(TypeError):
            counts[pair] = 3
        with self.assertRaises(ValueError):
            rps.MeshData(md.vertices, md.faces, {**expected, pair: 7})

    def test_scaled_mesh_is_the_mesh_of_the_scaled_points(self):
        md = prepared(box((10, 12, 14), (3, 4, 5)))
        scaled, fresh = md.scaled(1.7), rps.MeshData(md.vertices * 1.7, md.faces)
        self.assertEqual(scaled.representation_sha256, fresh.representation_sha256)
        self.assert_same([scaled.bounds], [fresh.bounds])
        self.assertEqual(scaled.edge_face_count, fresh.edge_face_count)
        with self.assertRaises(ValueError):
            md.scaled(float('inf'))

    def test_nesting_of_many_contours(self):
        result = rps.slice_at(prepared(*tubes(4)), 10, 3.0, 5.0)
        loops = result.contours
        self.assertEqual(len(loops), 16 * 2 + 8)
        self.assertEqual([c.nesting_depth for c in loops], [
            sum(abs(o.area_mm2) > abs(c.area_mm2) and rps._inside(c.points_2d[0], o.points_2d)
                for o in loops) for c in loops])
        self.assertEqual({c.nesting_depth for c in loops}, {0, 1, 2})

    def test_hull_and_events_of_a_layer(self):
        rng = np.random.default_rng(2)
        points = np.round(rng.normal(size=(400, 2)), 1)         # with equal and collinear ones
        hull = points[rls._hull_indices(points)]
        for direction in rng.normal(size=(50, 2)):
            self.assertEqual((hull @ direction).max(), (points @ direction).max())
        self.assertLess(len(hull), 60)
        seq = rls.generate_sequence(prepared(
            box((30, 10, 10)), box((10, 10, 10), (-10, 0, 10)), box((10, 10, 10), (10, 0, 10)),
            box((4, 4, 10), (50, 0, 10))), 'x', rls.SequenceParams(step_mm=3.9))
        [pair] = [p for p in seq.pairs if (p.lower_index, p.upper_index) == (1, 2)]
        self.assertEqual((pair.splits, pair.merges, pair.appeared, pair.vanished), (1, 0, 1, 0))

    def test_check_of_the_layers_can_be_watched_and_stopped(self):
        params, md, calls = rls.SequenceParams(step_mm=1.0), prepared(box((9, 9, 9))), []
        rls.LayerSequenceBuilder(md, 'x', params).finish(lambda *call: calls.append(call))
        self.assertTrue(all(0 <= done <= total for done, total in calls))
        self.assertEqual(calls, sorted(calls))

        def stop(done, total):
            raise model_jobs.JobCancelled
        with self.assertRaises(model_jobs.JobCancelled):
            rls.LayerSequenceBuilder(md, 'x', params).finish(stop)


class ModelRampTests(unittest.TestCase):
    STEP = 0.2

    def sequence(self, md, tilt, preset='model', **params):
        return rls.generate_sequence(md, 'x', rls.SequenceParams(
            rls.S2_VARIABLE_TILT, self.STEP, tilt_deg=tilt, s2_preset=preset, **params))

    def test_layers_of_a_wide_model_never_cross(self):
        md = prepared(box((120, 50, 40), (7, -3, 0)))
        old = self.sequence(md, 10.0, 'ramp').layer_counts()
        self.assertGreater(old[rls.GEOMETRY_INVALID], 150)      # what it is for
        for tilt, direction in ((10.0, 1), (10.0, 8), (30.0, 1), (4.0, 50)):
            seq = self.sequence(md, tilt, direction_index=direction)
            self.assertEqual(seq.layer_counts()[rls.GEOMETRY_INVALID], 0)
            self.assertEqual(seq.nonadjacent_violations, [])
            self.assertGreaterEqual(min(p.min_distance_mm for p in seq.pairs), 0.499 * self.STEP)
            self.assertLessEqual(max(p.max_distance_mm for p in seq.pairs), 1.501 * self.STEP)
            tilts = [l.tilt_deg for l in seq.layers]
            self.assertEqual((tilts[0], tilts), (0.0, sorted(tilts)))

    def test_limit_follows_the_model_and_the_step(self):
        def rate(width, step, ratio=0.5, direction=1):
            return rls.ModelRamp(rls.SequenceParams(
                rls.S2_VARIABLE_TILT, step, direction_index=direction, tilt_deg=30.0,
                s2_preset='model', s2_min_gap_ratio=ratio),
                prepared(box((width, 20, 20)))).tilt_rate_deg
        self.assertAlmostEqual(rate(120, 0.2), np.degrees(np.arctan(0.1 / 60)), places=5)
        self.assertAlmostEqual(rate(60, 0.2), 2 * rate(120, 0.2), places=4)
        self.assertAlmostEqual(rate(120, 0.4), 2 * rate(120, 0.2), places=4)
        self.assertAlmostEqual(rate(120, 0.2, 0.75), rate(120, 0.2) / 2, places=4)
        self.assertGreater(rate(120, 0.2, direction=19), 5 * rate(120, 0.2))    # narrow in Y
        self.assertEqual(rate(0.1, 2.0), 30.0)                  # never above the target

    def test_direction_turns_only_if_five_degrees_fit_in(self):
        md = prepared(box((30, 30, 30)))
        self.assertGreater(len({l.direction_id for l in self.sequence(md, 2.0).layers}), 3)
        still = self.sequence(md, 8.0)
        self.assertEqual({l.direction_id for l in still.layers}, {1})
        for seq in (self.sequence(md, 2.0), still):
            self.assertEqual(seq.layer_counts()[rls.GEOMETRY_INVALID], 0)

    def test_log_tells_how_far_the_tilt_got(self):
        md = prepared(box((60, 60, 10)))
        seq = self.sequence(md, 3.0)
        first = [l.tilt_deg for l in seq.layers].index(3.0) + 1
        self.assertIn(f'a dőlés a(z) {first}. rétegtől 3°', layer_log.result_fields(seq, 1)['message'])
        short = self.sequence(md, 30.0)
        self.assertRegex(layer_log.tilt_text(short), r'^a dőlés \d+\.\d\d°-ig jutott \(cél: 30°\)$')
        for other in (self.sequence(md, 3.0, 'ramp'),
                      rls.generate_sequence(md, 'x', rls.SequenceParams())):
            self.assertEqual(layer_log.tilt_text(other), '')
        self.assertIn('rétegenként legfeljebb 0.19°', layer_log.start_fields(seq.params, 0.19)['message'])

    def test_settings(self):
        md = prepared(box((20, 20, 20)))
        one, other = (rls.SequenceParams(rls.S2_VARIABLE_TILT, s2_preset='model', tilt_deg=5.0,
                                         s2_min_gap_ratio=r) for r in (0.5, 0.6))
        ids = {rls.LayerSequenceBuilder(md, 'x', p).sequence.sequence_id for p in (one, one, other)}
        self.assertEqual(len(ids), 2)
        self.assertEqual(one.to_json()['s2_min_gap_ratio'], 0.5)
        self.assertNotIn('s2_min_gap_ratio', rls.SequenceParams(rls.S2_VARIABLE_TILT).to_json())
        with self.assertRaises(ValueError):
            rls.orientation_for_layer(one, 1)
        for bad in (0.0, 1.0, float('nan')):
            with self.assertRaises(ValueError):
                rls.SequenceParams(s2_min_gap_ratio=bad)


class OutlineTests(unittest.TestCase):
    def sequence(self, layers, points, contours=1):
        angles = np.linspace(0, 6, points)
        ring = np.column_stack([np.cos(angles), np.sin(angles), angles * 0])
        result = SimpleNamespace(contours=[SimpleNamespace(points=ring + k, closed=k % 2 == 0)
                                           for k in range(contours)])
        return SimpleNamespace(layers=[SimpleNamespace(slice_result=result)] * layers)

    def test_budget_is_kept_and_the_important_layers_are_drawn(self):
        seq = self.sequence(1000, 2000)
        self.assertTrue(layer_outlines.crowded(seq))
        self.assertFalse(layer_outlines.crowded(self.sequence(40, 2000)))
        outlines = layer_outlines.LayerOutlines(seq)
        roles = ['ok'] * 700 + ['active', 'next'] + [None] * 298
        roles[333] = 'invalid'
        chosen = outlines.choose(roles, 700)
        self.assertTrue({333, 699, 700, 701} <= set(chosen))
        self.assertEqual(chosen, sorted(chosen))
        self.assertLess(max(chosen), 702)
        self.assertGreater(len(chosen), 60)
        drawn = sum(len(outlines.line(i)) for i in chosen)
        self.assertTrue(0.4 < drawn / layer_outlines.MAX_DRAWN_POINTS < 1.1, drawn)
        wrong = outlines.choose(['invalid'] * 1000, 0)
        self.assertLess(sum(len(outlines.line(i)) for i in wrong), 1.1 * layer_outlines.MAX_DRAWN_POINTS)
        self.assertEqual(outlines.choose([None] * 1000, 5), [])

    def test_line_of_a_layer(self):
        outlines = layer_outlines.LayerOutlines(self.sequence(1, 600, contours=3))
        line = outlines.line(0)
        self.assertLessEqual(len(line), outlines.points[0] + 2)
        gaps = np.flatnonzero(np.isnan(line[:, 0]))
        self.assertEqual(len(gaps), 2)
        one, two, _ = np.split(line, gaps)
        np.testing.assert_array_equal(one[0], one[-1])                  # closed
        self.assertFalse(np.array_equal(two[1], two[-1]))               # open
        empty = layer_outlines.LayerOutlines(self.sequence(1, 600, contours=0))
        self.assertEqual((empty.line(0).shape, empty.choose(['active'], 0)), ((0, 3), []))


class ThreadTests(unittest.TestCase):
    def test_stack_is_large_enough_for_numpy(self):
        """One numpy.linalg.solve takes 543 KB of the stack (OpenBLAS), and crashes without."""
        found = []
        thread = model_jobs.ModelJobThread(SimpleNamespace(
            run=lambda: found.append(np.linalg.solve(np.diag([1.0, 2.0, 4.0]), np.ones(3)))))
        self.assertGreaterEqual(thread.stackSize(), 1024 * 1024)        # before it runs!
        thread.start()
        self.assertTrue(thread.wait(10_000))
        np.testing.assert_array_equal(found, [[1.0, 0.5, 0.25]])


class WindowTests(unittest.TestCase):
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
        self.addCleanup(model_jobs.shutdown)
        self.w.geometry_knowledge_path = self.root / 'k.sqlite'
        self.w.headless_panel.results_root = self.root / 'gui'
        self.pv = self.w.reference_plane_preview
        patch = mock.patch.object(QMessageBox, 'critical')
        patch.start()
        self.addCleanup(patch.stop)
        self.stl = self.root / 'kocka.stl'
        box((10, 10, 10)).export(str(self.stl))
        self.gate, self.reached = threading.Event(), threading.Event()
        self.addCleanup(self.gate.set)

    def wait(self, done):
        limit = time.monotonic() + 60
        while not done():
            self.assertLess(time.monotonic(), limit, 'időtúllépés')
            APP.processEvents()
            time.sleep(0.002)

    def load(self, mode='legacy'):
        self.w.geometry_mode = mode
        self.assertTrue(self.w._start_model_job('load', self.stl))
        self.wait(lambda: self.w._job_thread is None)
        self.pv.seq_step_spin.setValue(1.0)

    def events(self, *names):
        rows = [json.loads(line) for line in
                self.log.path.read_text(encoding='utf-8').splitlines()]
        return [r for r in rows if r['event'].startswith(names)]

    def patch_slices(self, before):
        """Call ``before(number of the slice)`` before every slice; the threads are noted."""
        real, threads = rps.slice_mesh, []

        def slow(*args, **kwargs):
            threads.append(threading.get_ident())
            before(len(threads))
            return real(*args, **kwargs)
        self.slices = mock.patch.object(rps, 'slice_mesh', slow)
        self.slices.start()
        self.addCleanup(self.slices.stop)
        self.pv.layer_cache.clear()
        return threads

    def hold(self, number):
        """``before`` of patch_slices: the third slice waits for the gate."""
        if number == 3:
            self.reached.set()
            self.gate.wait(30)

    # -- slicing
    def test_window_lives_while_a_layer_takes_long(self):
        self.load()
        threads = self.patch_slices(self.hold)
        self.pv.generate_button.click()
        self.wait(self.reached.is_set)                  # in this thread it would wait for itself
        self.assertFalse(self.gate.is_set())
        self.wait(lambda: self.pv.layer_info.text() == 'Generálás… 2 réteg kész')
        self.assertEqual(self.w._error_state()['generating_layer'], 3)
        self.assertTrue(self.pv.cancel_button.isEnabled())
        self.gate.set()
        self.wait(lambda: self.pv.builder is None)
        self.assertNotIn(MAIN, threads)
        seq = self.pv.sequence
        self.assertTrue(seq.complete)
        self.assertEqual(len(threads), len(seq.layers))
        self.assertEqual([p.status for p in seq.pairs], [rls.PAIR_VALID] * (len(seq) - 1))
        self.assertEqual((self.pv.view_mode, self.pv.layer_spin.maximum()), ('layers', len(seq)))
        self.assertTrue(self.pv.generate_button.isEnabled())

    def test_background_and_direct_generation_agree(self):
        self.load('robust')
        self.assertIsNotNone(self.pv.section_validator)
        direct, records = self.pv.generate_layers_now(), self.pv.layer_section_validity
        self.pv.layer_cache.clear()
        self.pv.generate_button.click()
        self.wait(lambda: self.pv.builder is None)
        self.assertIsNot(self.pv.sequence, direct)
        self.assertEqual(self.pv.layer_section_validity, records)
        self.assertEqual(len(records), len(direct))
        for a, b in zip(direct.layers, self.pv.sequence.layers):
            self.assertEqual((a.layer_id, a.geometric_status, a.warning_flags, a.z_level_mm),
                             (b.layer_id, b.geometric_status, b.warning_flags, b.z_level_mm))
            np.testing.assert_array_equal(a.points(), b.points())

    def test_cancel_keeps_the_layers_there_are(self):
        self.load()
        self.patch_slices(self.hold)
        self.pv.generate_button.click()
        self.wait(self.reached.is_set)
        self.pv.cancel_button.click()
        self.assertFalse(self.pv.cancel_button.isEnabled())
        self.assertIsNotNone(self.pv.builder)           # the third layer is still being made
        self.gate.set()
        self.wait(lambda: self.pv.builder is None)
        seq = self.pv.sequence
        self.assertEqual((len(seq), seq.cancelled, seq.complete), (3, True, False))
        self.assertIn('MEGSZAKÍTVA', self.pv.layer_info.text())
        self.assertEqual([e['layers'] for e in self.events('layers_cancelled')], [3])

    def test_dropped_generation_leaves_the_next_one_alone(self):
        self.load()
        self.patch_slices(self.hold)
        self.pv.generate_button.click()
        self.wait(self.reached.is_set)
        cache = self.pv.layer_cache
        self.w.mesh_scale.setValue(2.0)
        self.assertIsNone(self.pv.builder)
        self.assertIsNot(self.pv.layer_cache, cache)    # the old job may still write into it
        self.pv.generate_button.click()
        self.wait(lambda: self.pv.builder is None)
        self.assertEqual((len(self.pv.sequence), self.pv.sequence.complete), (19, True))
        new = self.pv.sequence
        self.gate.set()
        self.wait(lambda: model_jobs.reap() or not model_jobs._LIVE)
        self.assertIs(self.pv.sequence, new)
        self.assertEqual([e['event'] for e in self.events('layers_')], [
            'layers_started', 'layers_dropped', 'layers_started', 'layers_finished'])

    def test_error_ends_the_generation(self):
        def fail(number):
            if number == 3:
                raise ZeroDivisionError('próba')
        self.load()
        for background in (True, False):
            threads = self.patch_slices(fail)
            if background:
                self.pv.generate_button.click()
                self.wait(lambda: self.pv.builder is None)
            else:
                with self.assertRaises(ZeroDivisionError):
                    self.pv.generate_layers_now()
            for _ in range(20):
                APP.processEvents()
            self.assertEqual(len(threads), 3)           # not tried again and again
            self.assertIn('hibával leállt a(z) 3. rétegnél: ZeroDivisionError: próba',
                          self.pv.layer_info.text())
            self.assertEqual((self.pv.generate_button.isEnabled(), self.pv.sequence,
                              self.pv.gen_timer.isActive()), (True, None, False))
            self.slices.stop()
        failed = self.events('layers_failed')
        self.assertEqual([e['layers'] for e in failed], [2, 2])
        self.assertIn('ZeroDivisionError: próba', failed[0]['traceback'][-1])
        self.assertTrue(self.pv.generate_layers_now().complete)

    def test_error_in_the_check_ends_the_generation(self):
        self.load()
        with mock.patch.object(rls, 'validate_sequence', side_effect=KeyError('próba')):
            self.pv.generate_button.click()
            self.wait(lambda: self.pv.builder is None)
            self.assertIn('hibával leállt az ellenőrzésben', self.pv.layer_info.text())
            with self.assertRaises(KeyError):
                self.pv.generate_layers_now()
        self.assertTrue(self.pv.generate_button.isEnabled())
        self.assertEqual(len(self.events('layers_failed')), 2)

    def test_window_closes_during_a_generation(self):
        self.load()
        threads = self.patch_slices(self.hold)
        self.pv.generate_button.click()
        self.wait(self.reached.is_set)
        self.assertTrue(self.w.close())
        self.gate.set()
        self.assertTrue(model_jobs.shutdown())
        self.assertEqual(len(threads), 3)               # it did not go on
        self.assertIsNone(self.pv.sequence)

    def test_check_is_shown_and_stopped_by_a_drop(self):
        builder = rls.LayerSequenceBuilder(prepared(box((9, 9, 9))), 'x',
                                           rls.SequenceParams(step_mm=1.0))
        job = layer_jobs.LayerJob(builder)
        shown = []
        with mock.patch.object(rls, '_analyse_pair', side_effect=lambda *a: (
                shown.append(job.checked), job.request_cancel())):
            job.run()
        self.assertEqual((shown, job.ended, job.error, job.validity), ([0.0], True, None, None))

    # -- model
    def test_loading_thread_prepares_the_model(self):
        real, threads = rps.prepare_mesh, []

        def prepare(*args, **kwargs):
            threads.append(threading.get_ident())
            return real(*args, **kwargs)
        with mock.patch.object(rps, 'prepare_mesh', prepare):
            for mode in ('legacy', 'robust'):
                self.load(mode)
                self.w.mesh_scale.setValue(1.5)
                self.assertEqual(self.pv.mesh_data.representation_sha256,
                                 real(load_stl(self.stl)).scaled(1.5).representation_sha256)
        self.assertEqual(len(threads), 2)
        self.assertNotIn(MAIN, threads)
        with mock.patch.object(model_jobs.ModelJob, '_prepare_slicing'):     # failed there
            self.load()
        self.assertEqual(len(self.pv.mesh_data.faces), 12)

    # -- drawing
    def test_crowded_sequence_is_drawn_thinned(self):
        self.load()
        art = lambda: self.pv._layer_art
        self.pv.generate_layers_now()
        self.assertIsNone(self.pv._outlines)
        self.assertNotIn('ritkított', self.pv.ax_xy.get_title())
        with mock.patch.object(layer_outlines, 'MAX_DRAWN_POINTS', 40):
            seq = self.pv.generate_layers_now()
            self.pv.layer_display.setCurrentIndex(self.pv.layer_display.findData('all'))
            for active in (0, 4, 8):
                self.pv.set_active_layer(active)
                for owner, lines in (('owner3d', art()['lines3d']), ('owner_xy', art()['lines_xy'])):
                    drawn = art()[owner].tolist()
                    self.assertIn(active, drawn)
                    self.assertLess(len(drawn), len(seq))
                    self.assertEqual(len(lines.get_color()), len(drawn))
                self.assertIn(f'ritkított rajz: {len(drawn)}/{len(seq)} réteg',
                              self.pv.ax_xy.get_title())
                for canvas in self.pv.views.values():
                    canvas.draw()
            self.assertEqual({len(l.points()) for l in seq.layers}, {8})     # all of them

    def test_many_contours_are_drawn_together(self):
        self.w._loading_model_name = 'csövek'
        self.w._replace_model(trimesh.util.concatenate(tubes(5)))
        self.pv.set_state(direction=1, tilt=0.0, z=4)
        rpt.settle(self.pv)
        total = 25 * 2 + 12
        more = f'további {total - rpp.MAX_CONTOUR_LINES} kontúr'
        for ax in (self.pv.ax2d, self.pv.ax_xy):
            [rest] = [c for c in ax.collections if c.get_label() == more]
            self.assertEqual(len(rest.get_segments()), total - rpp.MAX_CONTOUR_LINES)
            self.assertIn(more, [t.get_text() for t in ax.get_legend().get_texts()])
            (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()
            self.assertGreater(min(x1 - x0, y1 - y0), 95)       # all of them are in the picture
        self.pv.generate_layers_now()
        self.pv.set_active_layer(2)
        self.assertEqual(sum(len(c.get_segments()) for c in self.pv.ax2d.collections
                             if hasattr(c, 'get_segments')), 2 * (total - rpp.MAX_CONTOUR_LINES))


if __name__ == '__main__':
    unittest.main()
