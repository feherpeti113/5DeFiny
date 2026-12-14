"""ADAPT-01.6: the single reference plane is computed beside the window, and only the newest
request is ever shown.

Deterministic: ``GatedWorker`` takes the place of the worker process and answers when the test
says so, also to requests nobody wants any more. ``ProcessTest`` uses the real process.
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from PySide6.QtWidgets import QApplication

from core.machine import machine_profiles as mp
from core.slicing import geometry_integration as gi
from core.slicing import interrupt
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps
from core.slicing import section_service as ss
from core.slicing import section_worker as sw
from core.ui import model_jobs
from core.ui import reference_plane_preview as rpp
from core.ui.main_window import MainWindow
from core.ui.test_main_window_geometry_mode import overlap_mesh
from core.ui.test_main_window_reference_plane_preview import box, two_towers


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


class GatedWorker:
    """Computes in the job's thread, each request only after its gate was opened."""
    pid = None

    def __init__(self, obedient=True):
        self.obedient = obedient            # stops when told to; else it answers all the same
        self.asked, self.gates, self.fail = [], [], {}
        self.running = self.most = 0
        self.killed = threading.Event()
        self._lock = threading.Lock()

    def compute(self, request, dropped):
        with self._lock:
            number, gate = len(self.asked), threading.Event()
            self.asked.append(request)
            self.gates.append(gate)
            self.running += 1
            self.most = max(self.most, self.running)
        try:
            while not gate.wait(0.002):
                if self.killed.is_set() or (self.obedient and dropped.is_set()):
                    raise interrupt.Interrupted
            if number in self.fail:
                raise self.fail[number]
            return request.compute()
        finally:
            with self._lock:
                self.running -= 1

    def kill(self):
        self.killed.set()


class Window(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
        env['FIVEAXIS_LEARNING_DB'] = str(self.root / 'learning.sqlite')
        with mock.patch.dict(os.environ, env, clear=True):
            self.w = MainWindow(machine_profile=mp.CONFIG_V1_2)
        self.addCleanup(self.w.deleteLater)
        self.w.geometry_knowledge_path = self.root / 'knowledge.sqlite'
        self.w.resize(1200, 800)
        self.w.show()
        APP.processEvents()
        self.pv, self.events = self.w.reference_plane_preview, []
        self.pv.log_handler = lambda name, **f: self.events.append((name, f))
        self.addCleanup(self.end)

    def end(self):
        self.pv.shutdown()
        self.assertTrue(model_jobs.shutdown())

    def load(self, mesh=None):
        self.w._loading_model_name = 'próba'
        self.w._replace_model(two_towers() if mesh is None else mesh)

    def wait(self, done, seconds=30):
        end = time.monotonic() + seconds
        while not done():
            self.assertLess(time.monotonic(), end, 'nem készült el időben')
            APP.processEvents()
            time.sleep(0.001)

    def settle(self):
        self.wait(lambda: not self.pv.section_pending)

    def pump(self, seconds=0.1):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.001)


class GatedWindow(Window):
    obedient = True

    def setUp(self):
        super().setUp()
        self.worker = self.pv.section_worker = GatedWorker(self.obedient)
        self.load()
        self.open(0)
        self.settle()
        self.first = len(self.worker.asked)

    def open(self, number):
        """Let request ``number`` finish, once the worker has it."""
        self.wait(lambda: len(self.worker.asked) > number)
        self.worker.gates[number].set()

    def asked(self):
        return [r.plane.z_level_mm for r in self.worker.asked[self.first:]]

    def shown(self):
        """The plane on display, everywhere the same."""
        pv = self.pv
        self.assertFalse(pv.section_pending)
        self.assertEqual(set(pv.drawn.values()), {(pv.state_id, id(pv.result))})
        self.assertEqual(pv.state_id, pv._compute_state_id())
        self.assertEqual(pv.result.mesh_sha256, pv.mesh_data.representation_sha256)
        self.assertIn(f'Z {pv.result.plane.z_level_mm:g} mm', pv.ax3d.get_title())
        return pv.result.plane.z_level_mm


class NewestRequestTest(GatedWindow):
    def test_the_window_lives_and_shows_no_old_geometry_meanwhile(self):
        pv = self.pv
        pv.set_state(z=20)
        self.assertTrue(pv.section_pending)
        self.assertIsNone(pv.result)
        self.assertIsNone(pv.state_id)
        self.assertEqual(pv.status_line.text(), rpp.PENDING_TEXT)
        self.assertEqual(pv.status_text()['contours'], '–')
        self.wait(lambda: 'Z 20 mm' in pv.ax3d.get_title())        # the views without a section
        self.assertEqual(set(pv.drawn.values()), {(None, None)})
        self.assertFalse(pv.ax2d.get_lines())
        pv.show_rose.setChecked(False)                             # drawing needs no section
        pv.reset_view()
        self.open(self.first)
        self.settle()
        self.assertEqual((self.shown(), pv.result.contour_count), (20.0, 2))

    def test_a_b_a_shows_the_last_a(self):
        for z in (20, 40, 20):
            self.pv.set_state(z=z)
            self.wait(lambda: len(self.worker.asked) > self.first)
        self.wait(lambda: len(self.worker.asked) == self.first + 2)
        self.assertEqual(self.asked(), [20.0, 20.0])               # 40 was replaced while waiting
        self.open(self.first + 1)
        self.settle()
        self.assertEqual((self.shown(), self.worker.most), (20.0, 1))

    def test_only_the_newest_of_many_is_computed(self):
        for z in range(2, 62, 2):
            self.pv.z_spin.setValue(z)
        self.wait(lambda: len(self.worker.asked) == self.first + 2)
        self.assertEqual(self.asked(), [2.0, 60.0])
        self.open(self.first + 1)
        self.settle()
        self.assertEqual((self.shown(), self.worker.most), (60.0, 1))
        self.pump()
        self.assertEqual(self.asked(), [2.0, 60.0])

    def test_the_same_plane_again_is_not_computed_twice(self):
        self.pv.set_state(z=20)
        self.wait(lambda: len(self.worker.asked) > self.first)
        self.pv.update_view()
        self.open(self.first)
        self.settle()
        self.assertEqual((self.shown(), self.asked()), (20.0, [20.0]))

    def test_playback_waits_for_the_plane(self):
        pv = self.pv
        pv.step_mode.setCurrentIndex(pv.step_mode.findData('z'))
        pv.set_state(z=20)
        for _ in range(3):
            pv._play_step()
        self.assertEqual(pv.state()['z_level_mm'], 20.0)
        self.open(self.first)
        self.settle()
        pv._play_step()
        self.assertEqual(pv.state()['z_level_mm'], 22.0)

    def test_no_export_while_the_section_is_computed(self):
        pv, folder = self.pv, self.root / 'export'
        self.assertTrue(pv.export_button.isEnabled())
        pv.set_state(z=20)
        self.assertFalse(pv.export_button.isEnabled())
        self.assertIsNone(pv.export_current(folder, 'x', window_png=False))
        self.assertIsNone(pv._logged_export('slice_exported', pv.export_current))
        self.assertFalse(folder.exists())
        self.assertIsNone(pv.gui_state()['status'])
        self.open(self.first)
        self.settle()
        self.assertTrue(pv.export_button.isEnabled())
        out = json.loads(pv.export_current(folder, 'x', window_png=False)['json'].read_text())
        self.assertEqual((out['z_level_mm'], out['gui_state']['z_level_mm']), (20.0, 20.0))

    def test_a_failure_is_shown_and_can_be_repeated(self):
        pv, kept = self.pv, len(self.pv.plane_cache)
        self.worker.fail[self.first] = ZeroDivisionError('próba')
        pv.set_state(z=20)
        self.open(self.first)
        self.settle()
        self.assertIsNone(pv.result)
        self.assertIn('hibával leállt: ZeroDivisionError: próba', pv.status_line.text())
        self.assertIsNone(pv.export_current(self.root / 'x', window_png=False))
        [(_, event)] = [e for e in self.events if e[0] == 'plane_section_failed']
        self.assertIn('ZeroDivisionError: próba', event['traceback'][-1])
        json.dumps(event, allow_nan=False)
        self.assertEqual(len(pv.plane_cache), kept)                # an error is no refusal
        pv.update_view()
        self.open(self.first + 1)
        self.settle()
        self.assertEqual(self.shown(), 20.0)

    def test_new_model_or_size_or_rules(self):
        pv = self.pv
        for change in (lambda: self.load(box()), lambda: self.w.mesh_scale.setValue(0.5),
                       lambda: (setattr(pv, 'max_tilt_deg', 5.0), pv.update_view())):
            pv.set_state(z=20, tilt=10)
            n = len(self.worker.asked)
            self.wait(lambda: len(self.worker.asked) >= n)
            change()
            self.wait(lambda: self.worker.asked and not self.worker.asked[-1].key
                      != pv._section_request().key)
            self.open(len(self.worker.asked) - 1)
            self.settle()
            self.shown()
        self.assertFalse(pv.result.usable)                         # 10 degrees, 5 allowed
        pv.set_state(z=10)
        self.w._replace_model(None)
        self.assertFalse(pv.section_pending)
        self.pump()
        self.assertEqual((pv.result, pv.status_line.text()), (None, 'Nincs modell'))

    def test_rules_changed_without_a_request(self):
        """The outcome does not fit the panel any more: it is asked for again."""
        self.pv.set_state(z=20)
        self.wait(lambda: len(self.worker.asked) > self.first)
        self.pv.section_validator = gi.SectionValidator(gi.ROBUST)
        self.open(self.first)
        self.open(self.first + 1)
        self.settle()
        self.assertEqual([r.mode for r in self.worker.asked[self.first:]], ['legacy', 'robust'])
        self.assertEqual(self.pv.section_validity['mode'], 'robust')

    def test_layers_take_the_views(self):
        pv = self.pv
        pv.seq_mode.setCurrentIndex(pv.seq_mode.findData(rls.S0_PLANAR_XY))
        pv.seq_step_spin.setValue(10.0)
        seq = pv.generate_layers_now()
        pv.set_state(z=20)
        self.assertTrue(pv.section_pending)
        files = pv.export_layer_sequence(self.root / 'layers', window_png=False)
        self.assertNotIn('json', files)                            # no section, no active plane
        self.assertIn('layer_sequence', files)
        pv.set_active_layer(2)
        self.assertFalse(pv.section_pending)
        self.pump()
        self.assertIs(pv.result, seq.layers[2].slice_result)
        self.assertEqual(pv.view_mode, 'layers')
        self.assertTrue(pv.export_button.isEnabled())

    def test_the_window_closes_during_a_section(self):
        pv = self.pv
        pv.set_state(z=20)
        self.wait(lambda: len(self.worker.asked) > self.first)
        self.assertTrue(self.w.close())
        before = (pv.status_line.text(), dict(pv.drawn), len(self.events))
        with mock.patch.object(pv, 'redraw') as redraw:
            self.assertTrue(model_jobs.shutdown())
            self.pump()
            redraw.assert_not_called()
        self.assertEqual((pv.status_line.text(), dict(pv.drawn), len(self.events)), before)
        self.assertEqual((self.worker.running, model_jobs._LIVE), (0, set()))
        self.assertFalse(pv.section_pending or pv._pending_timer.isActive())


class LateAnswerTest(GatedWindow):
    """The worker does not stop: what it answers for an old request must not be shown."""
    obedient = False

    def test_a_late_answer_is_dropped(self):
        self.pv.set_state(z=20)
        self.wait(lambda: len(self.worker.asked) > self.first)
        self.pv.set_state(z=40)
        self.pump()
        self.assertEqual(self.asked(), [20.0])                     # never two at a time
        self.open(self.first)
        self.wait(lambda: len(self.worker.asked) == self.first + 2)
        self.assertTrue(self.pv.section_pending)
        self.assertIsNone(self.pv.result)
        self.open(self.first + 1)
        self.settle()
        self.assertEqual((self.shown(), self.worker.most), (40.0, 1))

    def test_a_late_error_is_dropped(self):
        self.worker.fail[self.first] = ValueError('régi')
        self.pv.set_state(z=20)
        self.wait(lambda: len(self.worker.asked) > self.first)
        self.pv.set_state(z=40)
        self.open(self.first)
        self.open(self.first + 1)
        self.settle()
        self.assertEqual(self.shown(), 40.0)
        self.assertIsNone(self.pv.section_error)
        self.assertNotIn('plane_section_failed', [name for name, _ in self.events])

    def test_a_cached_plane_during_a_slow_one(self):
        self.worker.obedient = True
        self.load(overlap_mesh())
        self.pv.section_validator = gi.SectionValidator(gi.ROBUST)
        self.pv.set_state(z=4, tilt=0)
        self.wait(lambda: self.worker.asked[-1].key == self.pv._section_request().key)
        self.open(len(self.worker.asked) - 1)
        self.settle()
        self.worker.obedient, kept = False, len(self.pv.plane_cache)
        first, n = self.pv.state_id, len(self.worker.asked)
        self.pv.set_state(z=6)
        self.wait(lambda: len(self.worker.asked) > n)
        self.pv.set_state(z=4)                                     # shown at once
        self.assertEqual((self.shown(), self.pv.state_id), (4.0, first))
        self.assertFalse(self.pv.result.usable)
        self.open(n)
        self.wait(lambda: self.pv._section_job is None)
        self.pump()
        self.assertEqual((self.shown(), self.pv.state_id), (4.0, first))
        self.assertEqual(len(self.pv.plane_cache), kept + 1)       # kept under its own key


class ProcessTest(Window):
    """The real worker process."""

    def test_same_section_one_process_and_no_process_left(self):
        pv = self.pv
        self.load(overlap_mesh())
        self.settle()
        for mode in (gi.LEGACY, gi.ROBUST):
            pv.section_validator = None if mode == gi.LEGACY else gi.SectionValidator(mode)
            for z, tilt in ((4, 0.0), (6, 10.0), (40, 0.0), (10, 0.0)):
                pv.set_state(direction=3, z=z, tilt=tilt)
                self.settle()
                direct = pv._section_request().compute()
                self.assertEqual([c.points.tobytes() for c in pv.result.contours],
                                 [c.points.tobytes() for c in direct.section.contours])
                self.assertEqual(pv.result.status, direct.section.status)
                self.assertEqual(json.dumps(pv.section_validity, sort_keys=True),
                                 'null' if mode == gi.LEGACY
                                 else json.dumps(direct.validity, sort_keys=True))
        self.assertEqual(pv.section_worker.started, 1)
        process = pv.section_worker._process
        self.assertTrue(self.w.close())
        self.assertIsNotNone(process.poll())

    def test_a_process_that_dies_is_reported_and_replaced(self):
        pv = self.pv
        self.load()
        self.settle()
        pv.section_worker.kill()                                   # between two requests: unseen
        pv.set_state(z=20)
        self.settle()
        self.assertEqual((pv.result.contour_count, pv.section_worker.started), (2, 2))
        with mock.patch.object(sw.SectionWorker, '_ensure', side_effect=OSError('nem indul')):
            pv.set_state(z=40)
            self.settle()
        self.assertIsNone(pv.result)
        self.assertIn('folyamat leállt', pv.status_line.text())
        pv.update_view()
        self.settle()
        self.assertEqual(pv.result.contour_count, 2)

    def test_a_standalone_preview_stays_synchronous(self):
        w = rpp.ReferencePlanePreview(box(), 'box')
        self.addCleanup(w.deleteLater)
        w.set_state(direction=1, tilt=0, z=30)
        self.assertEqual(w.result.status, rps.VISIBLE_SLICE)
        self.assertIsNone(w.section_worker.pid)
        self.assertIsInstance(w.plane_cache, ss.SectionCache)


if __name__ == '__main__':
    unittest.main()
