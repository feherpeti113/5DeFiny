"""Exercise real Qt workers, cancellation and application of winning settings."""
import os
import sys
import time
import unittest
from pathlib import Path

import numpy as np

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
            trimesh.creation.box(extents=(4, 2, .2)), .3, 20, 0)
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
        self.assertEqual(dialog.table.columnCount(), 15)
        self.assertEqual(dialog.table.item(0, 3).text(), '4')
        self.assertEqual(dialog.table.item(0, 4).text(), '0')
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

    def test_all_invalid_candidates_have_no_applicable_result(self):
        dialog = OptimizationDialog(
            trimesh.creation.box(extents=(10, 10, 4)), 1.0, 20, 0)
        dialog.population.setValue(4)
        dialog.elites.setValue(1)
        dialog.generations.setValue(1)
        for name, value in {
                'layer_height': 1.0,
                'infill': 20.0,
                'infill_angle_deg': 0.0,
                'bed_tilt_deg': 0.0}.items():
            minimum, maximum = dialog.ranges[name]
            minimum.setValue(value)
            maximum.setValue(value)
        self.addCleanup(dialog.deleteLater)
        dialog.start_search()
        self.wait_for(lambda: dialog._thread is None)
        self.assertIsNone(dialog.result.best)
        self.assertIn('Nincs alkalmazható eredmény', dialog.status.text())
        self.assertEqual(dialog.table.item(0, 3).text(), '0')
        self.assertEqual(dialog.table.item(0, 4).text(), '4')
        self.assertIn('Z', dialog.table.item(0, 10).toolTip())

    def test_main_window_applies_winner_then_slices(self):
        from core.ui.main_window import MainWindow
        window = MainWindow()
        window.render_timer.stop()
        window.mesh = trimesh.creation.box(extents=(4, 2, .2))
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

    def test_physical_path_stops_on_unreachable_oriented_target(self):
        from core.slicer import generate_planar_segments
        from core.ui.main_window import MainWindow

        window = MainWindow()
        window.render_timer.stop()
        window.update_scene = lambda: None
        window.mesh = trimesh.creation.box(extents=(10, 10, 4))
        segments = generate_planar_segments(
            window.mesh, layer_height=1.0, infill=20.0)
        window.segments = segments
        window.follower.load_segments(segments)
        self.addCleanup(window.deleteLater)

        visited_layers = []
        apply_target = window.apply_follow_target

        def record_target(target):
            visited_layers.append(target.layer)
            return apply_target(target)

        window.apply_follow_target = record_target
        window.start_path()
        while window.follower.running:
            window.advance_path()
        window.path_timer.stop()

        self.assertIn(0, visited_layers)
        self.assertIn(1, visited_layers)
        self.assertEqual(window.failed_follow_target.layer, 1)
        self.assertFalse(window.follower.running)
        self.assertIn('Pályakövetés megállt', window.path_status.text())
        self.assertEqual(window.follow_nozzle_z, 0.0)
        self.assertAlmostEqual(window.machine.bed.orientation()[0], 0.0, places=6)
        self.assertTrue(window.visual_preview_active)
        last_machine_state = window.machine.bed.motors.copy()
        failed_index = window.visual_preview_index
        window.advance_visual_preview()
        self.assertGreater(window.visual_preview_index, failed_index)
        self.assertTrue(np.allclose(window.machine.bed.motors, last_machine_state))
        self.assertIn('Vizualizációs előnézet', window.path_status.text())
        while window.visual_preview_active:
            window.advance_visual_preview()
        self.assertIn('Teljes szeletelt pálya megjelenítve', window.path_status.text())

    def test_demo_mode_can_follow_oriented_layers_with_virtual_z(self):
        from core.slicer import generate_planar_segments
        from core.ui.main_window import MainWindow

        window = MainWindow()
        window.render_timer.stop()
        window.update_scene = lambda: None
        window.virtual_z_toggle.setChecked(True)
        window.mesh = trimesh.creation.box(extents=(10, 10, 4))
        segments = generate_planar_segments(
            window.mesh, layer_height=1.0, infill=20.0)
        window.segments = segments
        window.follower.load_segments(segments)
        self.addCleanup(window.deleteLater)

        tilts = []
        apply_target = window.apply_follow_target

        def record_target(target):
            result = apply_target(target)
            if result:
                tilts.append(window.desired_orientation[0])
            return result

        window.apply_follow_target = record_target
        window.start_path()
        while window.follower.running:
            window.advance_path()
        window.path_timer.stop()

        self.assertFalse(window.follower.running)
        self.assertTrue(tilts)
        self.assertEqual(len(tilts), window.follower.total)
        self.assertTrue(any(abs(tilt - 20.0) <= 1e-5 for tilt in tilts))
        self.assertIsNone(window.failed_follow_target)

    def test_missing_path_orientation_uses_and_marks_explicit_default(self):
        from core.machine.path_follower import FollowTarget
        from core.ui.main_window import MainWindow

        window = MainWindow()
        window.render_timer.stop()
        window.update_scene = lambda: None
        window.mesh = trimesh.creation.box(extents=(4, 4, 2))
        self.addCleanup(window.deleteLater)

        target = FollowTarget(0.0, 0.0, 0.5, float('nan'),
                              float('nan'), float('nan'), layer=0)

        self.assertTrue(window.apply_follow_target(target))
        self.assertTrue(window.path_orientation_defaulted)
        self.assertIn('Pályaorientáció hiányzott', window.path_status.text())


if __name__ == '__main__':
    unittest.main()
