"""GEOMETRY-CLOSEOUT-02: life of the background STL load of the main window.

Ownership (everything stays a GUI thread object), queued results, bounded cancel, close and
shutdown, error categories, and a repeated load / cancel / close run in a child process. A
watchdog ends a frozen process; every wait is bounded. Runs offscreen; the STL files, the
knowledge store, the learning database and the results folder are temporary.
"""
import contextlib
import faulthandler
import gc
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
SOURCE_ROOT = Path(__file__).resolve().parents[2]
PROJECT = SOURCE_ROOT.parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import shiboken6
import trimesh
from PySide6.QtCore import QCoreApplication, QEvent, QThread, qInstallMessageHandler
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from core import mesh_io, model_errors
from core.machine import machine_profiles as mp
from core.slicing import geometry_knowledge as gk
from core.ui import main_window as mw
from core.ui import model_jobs

WAIT_S, WATCHDOG_S = 60, 240
FLAT_STL = ('solid t\nfacet normal 0 0 0\nouter loop\nvertex 0 0 0\nvertex 1 0 0\n'
            'vertex 0 1 0\nendloop\nendfacet\nendsolid t\n')


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


class Gate:
    """A load that waits until the test lets it go on."""

    def __init__(self):
        self.real, self.entered, self.release = mesh_io.load_stl, threading.Event(), threading.Event()
        self.threads = []

    def __call__(self, path):
        self.threads.append(threading.get_ident())
        self.entered.set()
        self.release.wait(WAIT_S)
        return self.real(path)


class ModelJobLifeTests(unittest.TestCase):
    def setUp(self):
        faulthandler.dump_traceback_later(WATCHDOG_S, exit=True)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
        env['FIVEAXIS_LEARNING_DB'] = str(self.root / 'learning.sqlite')
        with mock.patch.dict(os.environ, env, clear=True):
            self.w = mw.MainWindow(machine_profile=mp.CONFIG_V1_2)
        self.addCleanup(self.w.deleteLater)
        self.w.headless_panel.results_root = self.root / 'gui'
        self.store = self.w.geometry_knowledge_path = self.root / 'k' / 'k.sqlite'
        self.events = []
        self.w._log_event = lambda name, **fields: self.events.append((name, fields))
        patch = mock.patch.object(QMessageBox, 'critical')
        self.dialog = patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.wait, lambda: not model_jobs._LIVE, reap=True)
        self.box, self.other = self.root / 'kocka.stl', self.root / 'masik.stl'
        trimesh.creation.box((10, 10, 10)).export(str(self.box))
        trimesh.creation.icosahedron().export(str(self.other))
        self.button = self.w.findChild(QPushButton, 'model_cancel_button')

    def wait(self, done, reap=False):
        limit = time.monotonic() + WAIT_S
        while not done():
            self.assertLess(time.monotonic(), limit, 'időtúllépés')
            APP.processEvents()
            if reap:
                model_jobs.reap()
            time.sleep(0.002)

    def idle(self):
        self.wait(lambda: self.w._job_thread is None)

    def load(self, path):
        self.assertTrue(self.w._start_model_job('load', path))
        self.idle()

    def gate(self):
        gate = Gate()
        patch = mock.patch.object(mesh_io, 'load_stl', gate)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(gate.release.set)
        return gate

    def start_blocked(self, path):
        gate = self.gate()
        self.assertTrue(self.w._start_model_job('load', path))
        self.assertTrue(gate.entered.wait(WAIT_S))
        return gate

    def names(self):
        return [name for name, _ in self.events]

    # 1
    def test_job_and_thread_never_leave_the_gui_thread(self):
        gate = self.start_blocked(self.box)
        job, thread = self.w._job_worker, self.w._job_thread
        self.assertEqual(len(gate.threads), 1)
        self.assertNotEqual(gate.threads[0], threading.get_ident())       # only run() does
        for qt_object in (job, thread):
            self.assertIs(qt_object.thread(), QThread.currentThread())
            self.assertIsNone(qt_object.parent())
        self.assertTrue(model_jobs.is_live(thread))
        destroyed = []
        for qt_object in (job, thread):
            qt_object.destroyed.connect(lambda *_: destroyed.append(threading.get_ident()))
        gate.release.set()
        self.idle()
        self.assertFalse(model_jobs.is_live(thread))                      # joined
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete.value)
        self.assertEqual([shiboken6.isValid(o) for o in (job, thread)], [False, False])
        self.assertEqual(destroyed, [threading.get_ident()] * 2)
        self.assertEqual(len(self.w.mesh.faces), 12)

    # 2
    def test_running_thread_outlives_every_other_reference(self):
        gate = self.start_blocked(self.box)
        self.w._job_thread = self.w._job_worker = None
        gc.collect()
        [thread] = model_jobs._LIVE
        self.assertTrue(thread.isRunning())
        self.assertFalse(thread.job.cancel_requested)
        self.assertFalse(model_jobs.shutdown(0.05))
        self.assertTrue(thread.job.cancel_requested)                      # it was asked to stop
        gate.release.set()
        self.wait(lambda: not model_jobs.is_live(thread))
        self.assertIsNone(self.w.mesh)                                    # nobody's result

    # 3
    def test_cancelled_load_keeps_the_model(self):
        self.assertFalse(self.w.cancel_model_load())                      # nothing to cancel
        self.load(self.other)
        before = self.w.mesh
        self.w.geometry_collect.setChecked(True)
        self.w.geometry_mode = 'robust'
        self.assertTrue(self.button.isHidden())
        gate = self.start_blocked(self.box)
        self.assertFalse(self.button.isHidden())
        self.button.click()
        self.assertFalse(self.button.isEnabled())
        self.assertTrue(self.w._job_worker.cancel_requested)
        gate.release.set()
        self.idle()
        self.assertIs(self.w.mesh, before)
        self.assertEqual(self.w._model_stl_path, self.other)
        self.assertIn('megszakítva', self.w.path_status.text())
        self.assertIn('model_job_cancelled', self.names())
        self.assertTrue(self.button.isHidden())
        self.assertFalse(self.w._job_cancel_timer.isActive())
        self.assertFalse(self.store.exists())
        self.dialog.assert_not_called()
        self.load(self.box)                                               # and it goes on
        self.assertEqual(len(self.w.mesh.faces), 12)

    def test_cancelled_job_stops_at_the_next_step(self):
        steps = ('start', 'load', 'prepare')
        for cancel_in in steps + (None,):
            with self.subTest(cancel_in=cancel_in):
                done, emitted = [], []
                job = model_jobs.ModelJob('load', self.box, 'robust')
                for signal in (job.succeeded, job.failed):
                    signal.connect(lambda *a: emitted.append(a[1]))

                def step(name, value):
                    done.append(name)
                    if name == cancel_in:
                        job.request_cancel()
                    return value
                step('start', None)
                with mock.patch.object(mesh_io, 'load_stl', lambda _: step('load', 1)), \
                        mock.patch('core.slicing.geometry_integration.prepare',
                                   lambda *_, **__: step('prepare', 2)):
                    job.run()
                self.assertEqual(tuple(done), steps if cancel_in is None
                                 else steps[:steps.index(cancel_in) + 1])
                self.assertEqual(emitted, [2] if cancel_in is None else [])

    # 4
    def test_result_or_error_after_the_cancel_is_dropped(self):
        self.load(self.other)
        before = self.w.mesh
        for outcome in ('succeeded', 'failed'):
            with self.subTest(outcome):
                gate = self.start_blocked(self.box)
                job = self.w._job_worker
                job.request_cancel()
                if outcome == 'succeeded':
                    self.w._job_succeeded(job, trimesh.creation.box())
                else:
                    self.w._job_failed(job, 'ValueError: x')
                self.assertFalse(self.w._job_done)
                gate.release.set()
                self.idle()
                self.assertIs(self.w.mesh, before)
        self.assertIn('model_job_failed_after_cancel', self.names())
        self.dialog.assert_not_called()

    # 5
    def test_cancel_after_the_result_does_not_claim_a_cancel(self):
        with mock.patch.object(self.w, '_job_thread_finished'):           # the end comes later
            self.assertTrue(self.w._start_model_job('load', self.box))
            self.wait(lambda: self.w._job_done)
            self.assertTrue(self.w.cancel_model_load())
            self.assertFalse(self.w._job_worker.cancel_requested)
            self.wait(lambda: self.w._job_thread.isFinished())
        self.w._job_thread_finished()
        self.assertIsNone(self.w._job_thread)
        self.assertIn('STL betöltve', self.w.path_status.text())
        self.assertEqual(len(self.w.mesh.faces), 12)

    # 6
    def test_cancel_of_a_stuck_load_is_bounded(self):
        self.w._job_cancel_timer.setInterval(50)
        gate = self.start_blocked(self.other)
        stuck = self.w._job_thread
        self.w.cancel_model_load()
        start = time.monotonic()
        self.idle()
        self.assertLess(time.monotonic() - start, 10)
        self.assertTrue(stuck.isRunning())                                # never terminated
        self.assertIn('model_job_abandoned', self.names())
        self.assertTrue(self.w.stl_button.isEnabled())                    # GUI-01.2: one STL button
        mesh_io.load_stl = gate.real
        self.load(self.box)                                               # the window is free
        loaded = self.w.mesh
        gate.release.set()
        self.wait(lambda: not model_jobs._LIVE)                           # its own queued end
        self.assertIs(self.w.mesh, loaded)
        self.assertIn('STL betöltve', self.w.path_status.text())

    # 7
    def test_close_cancels_the_load_and_then_closes(self):
        self.w.show()
        gate = self.start_blocked(self.box)
        self.assertFalse(self.w.close())
        self.assertTrue(self.w.isVisible())
        self.assertIn('utána az ablak bezárul', self.w.path_status.text())
        self.assertFalse(self.w.close())                                  # asking twice is fine
        gate.release.set()
        self.wait(lambda: not self.w.isVisible())
        self.assertIsNone(self.w.mesh)
        self.assertEqual(self.names().count('window_closed'), 1)

    # 8
    def test_close_during_a_stuck_load_is_bounded(self):
        self.w.show()
        self.w._job_cancel_timer.setInterval(50)
        gate = self.start_blocked(self.box)
        self.assertFalse(self.w.close())
        self.wait(lambda: not self.w.isVisible())
        self.assertTrue(model_jobs._LIVE)
        start = time.monotonic()
        self.assertFalse(model_jobs.shutdown(0.2))                        # bounded as well
        self.assertLess(time.monotonic() - start, 5)
        warnings = []                                                     # no time left: no wait
        previous = qInstallMessageHandler(lambda kind, context, text: warnings.append(text))
        try:
            self.assertFalse(model_jobs.shutdown(0))
        finally:
            qInstallMessageHandler(previous)
        self.assertEqual(warnings, [])
        gate.release.set()
        self.assertTrue(model_jobs.shutdown(WAIT_S))
        self.assertTrue(model_jobs.shutdown(0))

    # 9
    def test_close_still_waits_for_a_calibration(self):
        self.w._job_thread, self.w._job_kind = object(), 'calibration'
        try:
            self.assertFalse(self.w.close())
            self.assertFalse(self.w.cancel_model_load())
            self.assertIn('Várd meg', self.w.path_status.text())
            self.assertFalse(self.w._close_after_job)
        finally:
            self.w._job_thread = self.w._job_kind = None
        self.assertTrue(self.w.close())

    # 10
    def test_failed_load_names_its_category_and_only_geometry_is_collected(self):
        flat, broken = self.root / 'lapos.stl', self.root / 'hibas.stl'
        flat.write_text(FLAT_STL, encoding='utf-8')
        broken.write_text('solid x\nfacet', encoding='utf-8')
        self.w.geometry_collect.setChecked(True)
        self.w.geometry_mode = 'robust'

        def category(path):
            self.load(path)
            [(_, fields)] = [e for e in self.events if e[0] == 'model_job_failed']
            self.events.clear()
            self.assertIn(mw.LOAD_ERROR_NOTES[fields['category']], self.dialog.call_args.args[2])
            return fields['category']
        self.assertEqual(category(self.root / 'nincs.stl'), 'IO')
        self.assertEqual(category(broken), 'INPUT')
        for error in (ValueError('x'), KeyError('x'), model_errors.ModelGeometryError('NEW', 'x')):
            with mock.patch('core.slicing.geometry_integration.prepare', side_effect=error):
                self.assertEqual(category(self.box), 'PROGRAM')
        with mock.patch.object(self.w, '_replace_model', side_effect=ValueError('x')):
            self.assertEqual(category(self.box), 'PROGRAM')               # in the GUI thread
        self.assertFalse(self.store.exists())
        self.assertEqual(category(flat), 'GEOMETRY')
        with gk.GeometryKnowledgeStore.open_readonly(self.store) as store:
            [observation] = store.observations()
        self.assertEqual((observation['model'], observation['evidence']['codes']),
                         ('lapos.stl', ['ZERO_HEIGHT']))

    # 11
    def test_error_in_the_classification_is_still_reported(self):
        with mock.patch.object(model_errors, 'category', side_effect=RuntimeError('y')), \
                contextlib.redirect_stderr(io.StringIO()):
            self.load(self.root / 'nincs.stl')
        self.assertIn('STL import hiba: FileNotFoundError', self.w.path_status.text())
        self.dialog.assert_called_once()
        with mock.patch.object(mesh_io, 'load_stl', side_effect=SystemExit(3)):
            self.load(self.box)                             # must not end the application
        self.assertIn('STL import hiba: SystemExit', self.w.path_status.text())

    # 12
    def test_application_end_waits_and_never_hangs(self):
        spec = importlib.util.spec_from_file_location('_gc02_main', PROJECT / 'main.py')
        path = list(sys.path)
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        finally:
            sys.path[:] = path
        for ended, forced in ((True, []), (False, [mock.call(7)])):
            with self.subTest(ended=ended), \
                    mock.patch.object(module, 'QApplication') as application, \
                    mock.patch.object(module, 'MainWindow'), \
                    mock.patch.object(module, 'RuntimeLog') as log, \
                    mock.patch.object(model_jobs, 'shutdown', return_value=ended) as shutdown, \
                    mock.patch.object(module.os, '_exit') as leave:
                application.return_value.exec.return_value = 7
                finished = []                               # the log is closed before the exit
                leave.side_effect = lambda _: finished.append(log.return_value.finish.called)
                self.assertEqual(module.run(), 7)
                shutdown.assert_called_once_with()
                self.assertEqual(leave.call_args_list, forced)
                self.assertEqual(finished, [True] * len(forced))
                log.return_value.finish.assert_called()

    # 13
    def test_repeated_load_cancel_close_in_a_child_process(self):
        """The reported freeze: GUI thread connections while a load ends. The former
        lifecycle froze within 20-220 of these jobs (GEOMETRY-CLOSEOUT-02 report)."""
        out = subprocess.run(
            [sys.executable, '-B', '-c', _STRESS, str(SOURCE_ROOT), str(self.root)],
            env=dict(os.environ, QT_QPA_PLATFORM='offscreen',
                     FIVEAXIS_LEARNING_DB=str(self.root / 'stress.sqlite')),
            capture_output=True, text=True, timeout=WATCHDOG_S - 20)
        self.assertEqual(out.returncode, 0, out.stdout[-2000:] + out.stderr[-4000:])
        self.assertIn('OK jobs=500 loads=6 cancels=6 closed=True left=0', out.stdout)


_STRESS = textwrap.dedent('''
    import faulthandler, os, sys
    sys.path.insert(0, sys.argv[1])
    from pathlib import Path
    import trimesh
    from PySide6.QtCore import QObject, QTimer, Qt
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    QMessageBox.critical = staticmethod(lambda *a, **k: None)
    from core.machine import machine_profiles as mp
    from core.ui import model_jobs
    from core.ui.main_window import MainWindow
    root = Path(sys.argv[2])
    stl = root / 'stressz.stl'
    trimesh.creation.box((10, 10, 10)).export(str(stl))

    def alive():                      # a frozen process ends with the stack of every thread
        faulthandler.dump_traceback_later(45, exit=True)

    def nothing():
        pass

    class Driver(QObject):
        """Runs in the real event loop and connects timers all the time."""
        jobs = loads = cancels = 0
        window = None

        def __init__(self):
            super().__init__()
            self.busy = False
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.step)
            self.timer.start(0)

        def step(self):
            for _ in range(400):
                QTimer.singleShot(5, nothing)
            if self.jobs < 500:
                if not self.busy:
                    self.start_job()
            elif self.window is None:
                self.window = MainWindow(machine_profile=mp.CONFIG_V1_2)
                self.window.headless_panel.results_root = root / 'gui'
                self.window.show()
            elif self.window._job_thread is None:
                if self.loads + self.cancels == 12:
                    self.timer.stop()
                    self.window._start_model_job('load', stl)
                    assert not self.window.close()       # closes by itself
                    self.end = QTimer(self)
                    self.end.timeout.connect(
                        lambda: None if self.window.isVisible() else app.quit())
                    self.end.start(5)
                    return
                alive()
                assert self.window._start_model_job('load', stl)
                if (self.loads + self.cancels) % 2:
                    self.cancels += self.window.cancel_model_load()
                else:
                    self.loads += 1

        def start_job(self):
            alive()
            self.busy = True
            thread = model_jobs.ModelJobThread(model_jobs.ModelJob('load', stl))
            thread.job.succeeded.connect(self.done, Qt.QueuedConnection)
            thread.finished.connect(self.ended, Qt.QueuedConnection)
            thread.launch()

        def done(self, job, mesh):
            self.jobs += len(mesh.faces) == 12

        def ended(self):
            model_jobs.reap()
            self.busy = bool(model_jobs._LIVE)

    driver = Driver()
    app.exec()
    closed = not driver.window.isVisible()
    model_jobs.shutdown()
    print(f'OK jobs={driver.jobs} loads={driver.loads} cancels={driver.cancels} '
          f'closed={closed} left={len(model_jobs._LIVE)}', flush=True)
    os._exit(0)
''')


if __name__ == '__main__':
    unittest.main()
