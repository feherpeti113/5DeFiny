"""Exercise real Qt workers, cancellation and application of winning settings."""
import os
import sys
import time
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import trimesh
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog

from core.ui.optimization_dialog import OptimizationDialog


class OptimizationDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, predicate):
        deadline = time.monotonic() + 15
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.001)
        self.assertTrue(predicate(), 'Qt worker did not complete in time')

    def dialog(self):
        dialog = OptimizationDialog(
            trimesh.creation.box(extents=(4, 2, .6)), .3, 20, 0)
        dialog.population.setValue(4)
        dialog.elites.setValue(1)
        dialog.generations.setValue(2)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_completed_search_can_apply_exact_winner(self):
        dialog = self.dialog()
        dialog.start_search()
        self.assertFalse(dialog.apply_button.isEnabled())
        self.wait_for(lambda: dialog._thread is None)
        self.assertEqual(dialog.table.rowCount(), 2)
        self.assertTrue(dialog.export_button.isEnabled())
        self.assertTrue(dialog.apply_button.isEnabled())
        dialog.apply_best()
        self.assertEqual(dialog.best_parameters, dialog.result.best.parameters)
        self.assertEqual(QDialog.result(dialog), QDialog.Accepted)

    def test_cancel_keeps_partial_results_and_allows_restart(self):
        dialog = self.dialog()
        dialog.generations.setValue(100)
        dialog.start_search()
        dialog._worker.generation.connect(dialog.cancel_search)
        self.wait_for(lambda: dialog._thread is None)
        self.assertTrue(dialog.result.cancelled)
        self.assertIsNotNone(dialog.result.best)
        self.assertTrue(dialog.apply_button.isEnabled())
        dialog.generations.setValue(1)
        dialog.start_search()
        self.wait_for(lambda: dialog._thread is None)
        self.assertFalse(dialog.result.cancelled)
        self.assertEqual(dialog.table.rowCount(), 1)

    def test_close_during_work_waits_for_thread_cleanup(self):
        dialog = self.dialog()
        dialog.start_search()
        dialog.reject()
        self.assertTrue(dialog._cancel.is_set())
        self.assertIsNotNone(dialog._thread)
        self.wait_for(lambda: dialog._thread is None)
        self.assertTrue(dialog.result.cancelled)
        self.assertIsNone(dialog.best_parameters)
        self.assertEqual(QDialog.result(dialog), QDialog.Rejected)

    def test_invalid_bounds_start_no_worker(self):
        dialog = self.dialog()
        dialog.ranges['layer_height'][0].setValue(.5)
        dialog.start_search()
        self.assertIsNone(dialog._thread)
        self.assertIn('minimum', dialog.status.text())

    def test_main_window_applies_winner_then_slices(self):
        from core.ui.main_window import MainWindow
        window = MainWindow()
        window.render_timer.stop()
        window.mesh = trimesh.creation.box(extents=(4, 2, .8))
        self.addCleanup(window.deleteLater)
        chosen = {'layer_height': .333333, 'infill': 23.123456,
                  'infill_angle_deg': 14.234567, 'bed_tilt_deg': 12.345678}
        state = {'dialog': None, 'timed_out': False}
        deadline = time.monotonic() + 15
        timer = QTimer()

        def drive_dialog():
            dialog = window.findChild(OptimizationDialog)
            if dialog is None:
                return
            if state['dialog'] is None:
                state['dialog'] = dialog
                dialog.population.setValue(4)
                dialog.elites.setValue(1)
                dialog.generations.setValue(2)
                for name, value in chosen.items():
                    for spin in dialog.ranges[name]:
                        spin.setValue(value)
                dialog.start_search()
            if time.monotonic() > deadline:
                state['timed_out'] = True
                dialog.reject()
            elif dialog._thread is None and dialog.result is not None:
                timer.stop()
                dialog.apply_best()

        timer.timeout.connect(drive_dialog)
        timer.start(5)
        window.optimize_toolpath()
        timer.stop()
        self.assertFalse(state['timed_out'])
        self.assertFalse(window.optimize_button.isEnabled())
        self.wait_for(lambda: window._job_thread is None)
        self.assertEqual(window.layer_height.value(), chosen['layer_height'])
        self.assertEqual(window.infill.value(), chosen['infill'])
        self.assertEqual(window.infill_angle.value(), chosen['infill_angle_deg'])
        self.assertEqual(window.tilt_angle.value(), chosen['bed_tilt_deg'])
        self.assertTrue(window.segments)
        self.assertGreater(window.follower.total, 0)
        self.assertTrue(window.optimize_button.isEnabled())
        window.close()

    def test_start_path_uses_selected_bed_tilt_on_every_layer(self):
        from core.slicer import generate_planar_segments
        from core.ui.main_window import MainWindow

        window = MainWindow()
        window.render_timer.stop()
        window.update_scene = lambda: None
        window.mesh = trimesh.creation.box(extents=(10, 10, 4))
        window.follow_bed_tilt_deg = 5.0
        segments = generate_planar_segments(
            window.mesh, layer_height=1.0, infill=20.0)
        window.segments = segments
        window.follower.load_segments(segments)
        self.addCleanup(window.deleteLater)

        visited_layers = []
        effective_tilts = []
        apply_target = window.apply_follow_target

        def record_target(target):
            visited_layers.append(target.layer)
            result = apply_target(target)
            if result:
                effective_tilts.append(window.desired_orientation[0])
            return result

        window.apply_follow_target = record_target
        window.start_path()
        while window.follower.running:
            window.advance_path()
        window.path_timer.stop()

        self.assertEqual(set(visited_layers), {0, 1, 2, 3})
        self.assertTrue(effective_tilts)
        self.assertAlmostEqual(max(effective_tilts), 5.0, places=6)


if __name__ == '__main__':
    unittest.main()
