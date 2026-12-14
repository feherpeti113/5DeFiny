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
        # Wider than the 300 mm head workspace, so every candidate is rejected.
        dialog = OptimizationDialog(
            trimesh.creation.box(extents=(400, 2, 4)), 4.0, 20, 0)
        dialog.population.setValue(4)
        dialog.elites.setValue(1)
        dialog.generations.setValue(1)
        for name, value in {
                'layer_height': 4.0,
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
        tooltip = dialog.table.item(0, 10).toolTip()
        self.assertTrue('Z' in tooltip or 'fúvóka' in tooltip)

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
            window.mesh, layer_height=1.0, infill=20.0,
            tool_tilt_deg=20.0)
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
            window.mesh, layer_height=1.0, infill=20.0,
            tool_tilt_deg=20.0)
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

    def test_collision_stops_target_and_preserves_machine_state(self):
        from core.machine.path_follower import FollowTarget
        from core.ui.main_window import MainWindow

        window = MainWindow()
        window.render_timer.stop()
        window.mesh = trimesh.creation.box(extents=(4, 4, 12))
        window.deposited_local_points = [[0.0, 0.0, 8.0]]
        self.addCleanup(window.deleteLater)
        old_motors = window.machine.bed.motors.copy()
        target = FollowTarget(0.0, 0.0, 0.0, 0.0, 0.0, 1.0)

        self.assertFalse(window.apply_follow_target(target))
        self.assertTrue(window.collision_report.collided)
        self.assertTrue(np.allclose(window.machine.bed.motors, old_motors))
        self.assertIn('Ütközésvizsgálat', window.path_status.text())
        contact = window.collision_report.contacts[0]
        self.assertEqual(contact.object_a, 'heater_block')
        self.assertEqual(contact.object_b, 'deposited_material')
        self.assertEqual(len(contact.nearest_point_a), 3)
        self.assertGreaterEqual(contact.penetration_depth_mm, 0.0)
        self.assertLessEqual(float(np.ptp(contact.volume.maximum
                                          - contact.volume.minimum)), 12.0)

    def test_separate_contours_do_not_create_deposited_bridge(self):
        from types import SimpleNamespace
        from core.path import PathPoint, PathSegment, build_island_records
        from core.ui.main_window import MainWindow

        window = MainWindow()
        window.render_timer.stop()
        window.update_scene = lambda: None
        window.mesh = trimesh.creation.box(extents=(40, 40, 2))
        # Keep this regression focused on topology.  Collision behavior is
        # covered independently by CollisionWorld tests.
        window.collision_world.check_motion = (
            lambda *args, **kwargs: SimpleNamespace(
                collided=False, future_contacts=(), minimum_distance_mm=0.0))
        segments = [
            PathSegment('external_perimeter', (
                PathPoint(0, 0.0, -5.0, 0.5),
                PathPoint(0, 0.0, -4.0, 0.5)), island_id=0),
            PathSegment('external_perimeter', (
                PathPoint(0, 0.0, 15.0, 0.5),
                PathPoint(0, 0.0, 16.0, 0.5)), island_id=1),
        ]
        window.islands = build_island_records(segments)
        window.follower.load_segments(segments)
        self.addCleanup(window.deleteLater)

        window.follower.start()
        self.assertTrue(window.apply_follow_target(window.follower.current))
        while window.follower.running:
            target = window.follower.advance()
            self.assertTrue(window.apply_follow_target(target))

        lengths = [float(np.linalg.norm(end - start))
                   for start, end in window.deposited_local_segments]
        self.assertEqual(len(lengths), 2)
        self.assertTrue(all(length <= 1.0 + 1e-6 for length in lengths))
        self.assertNotIn(19.0, lengths)
        self.assertTrue(all(island.completed_material_length_mm > 0.0
                            and island.remaining_material_length_mm == 0.0
                            for island in window.islands))

    def test_full_playback_uses_explicit_perimeter_travel_infill_order(self):
        from core.path import PathPoint, PathSegment
        from core.ui.main_window import MainWindow

        window = MainWindow()
        window.render_timer.stop()
        window.segments = [
            PathSegment('external_perimeter', (
                PathPoint(0, -5.0, -5.0, 0.5),
                PathPoint(0, -4.0, -5.0, 0.5)),
                segment_id='p', island_id=0, layer_id=0,
                motion_type='PERIMETER', extruding=True),
            PathSegment('travel', (
                PathPoint(0, -4.0, -5.0, 0.5),
                PathPoint(0, 5.0, -5.0, 0.5)),
                segment_id='t', layer_id=0,
                motion_type='TRAVEL', extruding=False),
            PathSegment('infill', (
                PathPoint(0, 5.0, -5.0, 0.5),
                PathPoint(0, 6.0, -5.0, 0.5)),
                segment_id='i', island_id=0, layer_id=0,
                motion_type='INFILL', extruding=True),
        ]
        window.path_mode_selector.setCurrentIndex(1)
        self.addCleanup(window.deleteLater)

        self.assertEqual(
            [(target.segment_kind, target.motion_type, target.extruding)
             for target in window.follower.targets[::2]],
            [('external_perimeter', 'PERIMETER', True),
             ('travel', 'TRAVEL', False),
             ('infill', 'INFILL', True)])

    def test_full_playback_does_not_deposit_during_travel(self):
        from types import SimpleNamespace
        from core.path import PathPoint, PathSegment
        from core.ui.main_window import MainWindow

        window = MainWindow()
        class MemoryLog:
            def __init__(self):
                self.events = []

            def event(self, name, **fields):
                self.events.append((name, fields))

        window.render_timer.stop()
        window.update_scene = lambda: None
        window.runtime_log = MemoryLog()
        window.mesh = trimesh.creation.box(extents=(40, 40, 2))
        window.collision_world.check_motion = (
            lambda *args, **kwargs: SimpleNamespace(
                collided=False, future_contacts=(), minimum_distance_mm=0.0))
        window.segments = [
            PathSegment('external_perimeter', (
                PathPoint(0, -5.0, -5.0, 0.5),
                PathPoint(0, -4.0, -5.0, 0.5)), segment_id='p',
                island_id=0, layer_id=0, motion_type='PERIMETER', extruding=True),
            PathSegment('travel', (
                PathPoint(0, -4.0, -5.0, 0.5),
                PathPoint(0, 5.0, -5.0, 0.5)), segment_id='t',
                layer_id=0, motion_type='TRAVEL', extruding=False),
            PathSegment('infill', (
                PathPoint(0, 5.0, -5.0, 0.5),
                PathPoint(0, 6.0, -5.0, 0.5)), segment_id='i',
                island_id=0, layer_id=0, motion_type='INFILL', extruding=True),
        ]
        window.path_mode_selector.setCurrentIndex(1)
        self.addCleanup(window.deleteLater)

        window.start_path()
        while window.follower.running:
            window.advance_path()

        self.assertEqual(len(window.deposited_local_segments), 2)
        self.assertEqual(len(window.deposited_local_points), 4)
        self.assertTrue(any(name == 'path_completed'
                            for name, _ in window.runtime_log.events))

    def test_test_stl_index_75_reports_actuator_and_filters_false_material_collision(self):
        from core.mesh_io import load_stl
        from core.slicer import generate_planar_segments
        from core.ui.main_window import MainWindow

        window = MainWindow()
        window.render_timer.stop()
        window.update_scene = lambda: None
        window.mesh = load_stl(Path(__file__).resolve().parents[5] / 'test.stl')
        window.segments = generate_planar_segments(
            window.mesh, layer_height=.25, infill=20.0,
            tool_tilt_deg=20.0, path_step_mm=1.0,
            max_preview_points=500000)
        window.follower.load_segments(window.segments)
        self.addCleanup(window.deleteLater)

        window.start_path()
        while window.follower.running and window.follower.index < 75:
            window.advance_path()

        target = window.failed_follow_target
        self.assertFalse(window.follower.running)
        self.assertEqual(window.follower.index, 75)
        self.assertEqual(target.layer, 1)
        self.assertAlmostEqual(target.nx, 0.3420201433, places=8)
        self.assertAlmostEqual(target.ny, 0.0, places=8)
        self.assertAlmostEqual(target.nz, 0.9396926208, places=8)
        self.assertFalse(window.collision_report_hypothetical)
        self.assertFalse(window.collision_report.contacts)
        self.assertTrue(window.collision_report.future_contacts)
        self.assertIn('Z3=', window.path_status.text())
        self.assertNotIn('heater_block_deposited_material', window.path_status.text())


class CalibrationCubeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from core.ui.main_window import MainWindow

        self.window = MainWindow()
        self.window.render_timer.stop()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close)
        self.addCleanup(self.window.path_timer.stop)

    def test_manual_tilt_preserves_simulated_pose_after_redraw(self):
        window = self.window
        window.rotation_angle.setValue(31.17)
        window.tilt_angle.setValue(17.25)
        window.update_scene()

        tilt, azimuth = window.machine.bed.orientation()
        self.assertAlmostEqual(tilt, 17.25, places=8)
        self.assertAlmostEqual(azimuth, 31.17, places=8)
        np.testing.assert_allclose(
            [spin.value() for spin in window.bed_spins],
            window.machine.bed.motors, atol=.005)

    def test_default_cube_reslices_and_plays_each_orientation(self):
        window = self.window
        np.testing.assert_array_equal(window.mesh.extents, (100, 100, 100))
        self.assertEqual(window.mesh.bounds[0, 2], 0)
        path = window._calibration_path
        self.assertEqual([len(layer.points) for layer in path.segments], [441] * 50)
        self.assertEqual([layer.points[0].z for layer in path.segments][:5], [1, 3, 5, 7, 9])
        self.assertEqual(len(path.targets), 441 * 50 * (1 + 4 * 12))

        window.calibration_spacing.setCurrentIndex(1)  # 2 mm grid
        window.calibration_max_tilt.setValue(10)
        window.calibration_tilt_step.setValue(10)
        window.calibration_azimuth_step.setValue(90)
        window.slice_button.click()
        path = window._calibration_path
        self.assertEqual([len(layer.points) for layer in path.segments], [2601] * 50)
        self.assertEqual(path.orientations, ((0, 0), (10, 0), (10, 90), (10, 180), (10, 270)))
        self.assertEqual([(p.x, p.y, p.z) for p in path.targets[:6]],
                         [(-50, -50, 1)] * 5 + [(-48, -50, 1)])

        # The 100 mm cube extends beyond the 0-40 mm head workspace: samples
        # there must be reported as failures while playback keeps running.
        window.start_button.click()
        self.assertTrue(window.path_timer.isActive())
        self.assertEqual(window.desired_orientation, (0, 0))
        window.advance_path()
        self.assertEqual(window.desired_orientation, (10, 0))
        # The 100 mm cube is reachable around the (150, 150) bed centre.
        self.assertEqual(window._calibration_failures, 0)
        window.pause_button.click()
        self.assertFalse(window.path_timer.isActive())
        window.calibration_step_button.click()
        self.assertEqual(window.desired_orientation, (10, 90))
        # Out-of-workspace samples keep the last valid bed pose.
        self.assertIsNotNone(window.actual_local_position)
        self.assertFalse(window.path_timer.isActive())
        self.assertFalse(window.deposited_local_points)

        window.stop_button.click()
        self.assertIsNone(window.desired_local_position)
        window.start_button.click()
        self.assertEqual(window.desired_orientation, (0, 0))

    def test_unreachable_calibration_sample_reports_failure_and_continues(self):
        window = self.window
        window.calibration_max_tilt.setValue(10)
        window.calibration_tilt_step.setValue(10)
        window.calibration_azimuth_step.setValue(90)
        window.machine.bed.actuator_min = -2.0
        window.machine.bed.actuator_max = 2.0

        window.start_button.click()
        previous_motors = window.machine.bed.motors.copy()
        window.advance_path()
        self.assertFalse(window.tracking_valid)
        np.testing.assert_array_equal(window.machine.bed.motors, previous_motors)
        self.assertTrue(window.path_timer.isActive())
        self.assertIn('Hibás minták:', window.path_status.text())
        window.advance_path()
        self.assertEqual(window.desired_orientation, (10, 90))
        self.assertIn('Hibás minták:', window.path_status.text())


if __name__ == '__main__':
    unittest.main()
