"""GUI-PROFILE-01 regression: the GUI runs on the active machine profile.

Runs headless (``QT_QPA_PLATFORM=offscreen``). Checks profile switching, that
GUI, kinematics, path checks and collisions share one profile, that limits are
enforced and that a broken profile never falls back silently to defaults.
"""
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import numpy as np
from PySide6.QtCore import QProcess
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.machine import machine_config as mc
from core.machine import machine_profiles as mp
from core.machine import path_point_evaluator as ppe
from core.ui.main_window import MainWindow

LEGACY_WORLD_FINGERPRINT = '6d8f4e74d4bd442fc3f5'
LEGACY_MACHINE_FINGERPRINT = '15270318703e483673b9'
PROJECT_ROOT = SOURCE_ROOT.parents[2]
SPHERE_SHA256 = '55f5407fe5db1e15a2590f1c280588f5ad6496b3911f9d6908a23db3ad7cd882'
IDENTITY_KEYS = ('machine_profile', 'profile_config_id', 'config_sha256',
                 'machine_fingerprint', 'world_fingerprint')


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


class ProfileWindowTest(unittest.TestCase):
    def make_window(self, profile=None, env=None):
        environment = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
        environment.update(env or {})
        environment['FIVEAXIS_LEARNING_DB'] = str(Path(self.tmp.name) / 'learning.sqlite')
        with mock.patch.dict(os.environ, environment, clear=True):
            window = MainWindow(machine_profile=profile)
        self.addCleanup(window.deleteLater)
        return window

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # GEOMETRY-CLOSEOUT-02: the sphere run of the real project script with the pinned
        # fixture model; the user's stl/ library may change at any time.
        project = Path(self.tmp.name) / 'sphere_project'
        (project / 'stl').mkdir(parents=True)
        shutil.copy(PROJECT_ROOT / 'sphere_fast_calibration.py', project)
        sphere = (PROJECT_ROOT / 'tests' / 'fixtures' / 'modellsphere.stl').read_bytes()
        self.assertEqual(hashlib.sha256(sphere).hexdigest(), SPHERE_SHA256)
        (project / 'stl' / 'modellsphere.stl').write_bytes(sphere)
        patch = mock.patch.object(MainWindow, 'sphere_fast_project', project)
        patch.start()
        self.addCleanup(patch.stop)

    def assert_controls_match(self, window):
        """Every control range equals the active profile's limits."""
        limits = mp.motion_limits(window.machine_profile)
        for axis in ('Z1', 'Z2', 'Z3', 'Z ALL'):
            spin, slider = window.axis_spins[axis], window.axis_sliders[axis]
            self.assertEqual((spin.minimum(), spin.maximum()), limits['actuator_mm'], axis)
            self.assertEqual((slider.minimum(), slider.maximum()),
                             tuple(round(v * 100) for v in limits['actuator_mm']), axis)
        self.assertEqual((window.x.minimum(), window.x.maximum()), limits['workspace_x_mm'])
        self.assertEqual((window.y.minimum(), window.y.maximum()), limits['workspace_y_mm'])
        for spin in (window.tilt_angle, window.calibration_max_tilt,
                     window.calibration_min_tilt, window.calibration_tilt_step):
            self.assertEqual(spin.maximum(), limits['max_tilt_deg'])
        for index in range(3):
            self.assertAlmostEqual(window.axis_spins[f'Z{index + 1}'].value(),
                                   float(window.machine.bed.motors[index]), places=6)
        text = window.profile_label.text()
        self.assertIn(limits['profile'], text)
        self.assertIn(f'{limits["actuator_mm"][0]:+.2f}', text)
        self.assertIn(f'{limits["actuator_mm"][1]:.2f}', text)
        self.assertIn(limits['profile'], window.windowTitle())
        self.assertEqual(window.profile_selector.currentData(), limits['profile'])

    def assert_single_profile(self, window):
        """GUI, kinematics, collisions and the viewer use the same objects."""
        profile = window.machine_profile
        self.assertIs(window.machine, profile.machine)
        self.assertIs(window.collision_world, profile.world)
        self.assertIs(window.viewer._view_machine, window.machine)


class RenderSchedulingTests(ProfileWindowTest):
    def test_axis_changes_share_one_frame_and_the_timer_returns_to_idle(self):
        window = self.make_window()
        timeouts = QSignalSpy(window.render_timer.timeout)
        frames = []
        connection = window.viewer.mpl_connect('draw_event', frames.append)
        self.addCleanup(window.viewer.mpl_disconnect, connection)
        self.assertFalse(window.render_timer.isActive())

        window.x.setValue(window.x.value() + 1)
        window.y.setValue(window.y.value() + 1)
        self.assertTrue(timeouts.wait(2000))
        self.assertEqual(timeouts.count(), 1)
        self.assertEqual(len(frames), 1)
        self.assertFalse(window.render_timer.isActive())
        self.assertEqual(window.machine.head.x, window.x.value())
        self.assertEqual(window.machine.head.y, window.y.value())

    def test_request_during_render_schedules_a_follow_up_frame(self):
        window = self.make_window()
        timeouts = QSignalSpy(window.render_timer.timeout)
        frames = []

        def request_follow_up(event):
            frames.append(event)
            if len(frames) == 1:
                window.request_render()

        connection = window.viewer.mpl_connect('draw_event', request_follow_up)
        self.addCleanup(window.viewer.mpl_disconnect, connection)
        window.request_render()
        self.assertTrue(timeouts.wait(2000))
        self.assertTrue(timeouts.wait(2000))
        self.assertEqual(len(frames), 2)
        self.assertFalse(window.render_timer.isActive())


class StartupTests(ProfileWindowTest):
    def test_default_start_is_config_v1_2_like_the_headless_cli(self):
        # EXFIX-01: GUI and headless share the default (config-v1.2), checked against the
        # real CLI in a clean environment.
        window = self.make_window()
        self.assertEqual(window.machine_profile.name, mp.CONFIG_V1_2)
        self.assertIsNone(window.profile_error)
        self.assert_controls_match(window)
        self.assert_single_profile(window)
        self.assertEqual(window.axis_spins['Z1'].minimum(), 7.0)
        out = Path(self.tmp.name) / 'headless'
        env = {k: v for k, v in os.environ.items() if k != mp.PROFILE_ENV}
        subprocess.run([sys.executable, '-B', str(PROJECT_ROOT / 'fiveaxis_headless.py'),
                        '--generate', '1', '--out', str(out)], cwd=self.tmp.name, env=env,
                       check=True, capture_output=True, timeout=300)
        cli = json.loads((out / 'fiveaxis_mesh_generated_summary.json').read_text(
            encoding='utf-8'))['machine_profile']
        gui = window.profile_report()
        self.assertEqual({k: cli[k] for k in IDENTITY_KEYS}, {k: gui[k] for k in IDENTITY_KEYS})
        self.assertEqual(cli['coordinate_frames'], gui['coordinate_frames'])
        preview = window.reference_plane_preview
        self.assertEqual(preview.profile_identity, mp.profile_identity(window.machine_profile,
                                                                       window.machine))
        self.assertEqual(preview.gui_state()['machine_profile_identity']['profile_config_id'],
                         gui['profile_config_id'])

    def test_explicit_legacy_start_is_unchanged(self):
        window = self.make_window(mp.LEGACY, env={'FIVEAXIS_MACHINE_PROFILE': mp.CONFIG_V1_2})
        self.assertEqual(window.machine_profile.name, mp.LEGACY)
        self.assertIsNone(window.profile_error)
        self.assert_controls_match(window)
        self.assert_single_profile(window)
        self.assertEqual(ppe.machine_config_fingerprint(window.machine),
                         LEGACY_MACHINE_FINGERPRINT)
        self.assertEqual(ppe.world_fingerprint(window.collision_world), LEGACY_WORLD_FINGERPRINT)
        self.assertEqual(window.axis_spins['Z1'].minimum(), -50.0)

    def test_environment_selects_the_profile_before_the_default(self):
        window = self.make_window(env={'FIVEAXIS_MACHINE_PROFILE': mp.LEGACY})
        self.assertEqual(window.machine_profile.name, mp.LEGACY)
        self.assert_controls_match(window)
        window = self.make_window(env={'FIVEAXIS_MACHINE_PROFILE': mp.CONFIG_V1_2})
        self.assertEqual(window.machine_profile.name, mp.CONFIG_V1_2)
        self.assert_controls_match(window)
        self.assert_single_profile(window)
        self.assertEqual(window.axis_spins['Z1'].minimum(), 7.0)
        self.assertIn('20 mm', window.profile_label.text())

    def test_invalid_environment_profile_starts_without_any_profile(self):
        # No silent legacy fallback: no profile, no collision world, motion locked.
        window = self.make_window(env={'FIVEAXIS_MACHINE_PROFILE': 'nincs-ilyen'})
        self.assertIsNone(window.machine_profile)
        self.assertIsNone(window.collision_world)
        self.assertIn('nincs-ilyen', window.profile_error)
        self.assertIn('PROFILHIBA', window.windowTitle())
        self.assertEqual(window.profile_selector.currentIndex(), -1)
        self.assertIsNone(window.profile_report())
        self.assertEqual(window.reference_plane_preview.profile_identity, {})
        for widget in (window.start_button, window.calibration_button,
                       window.fast_calibration_button, window.axis_table,
                       window.sphere_fast_button):
            self.assertFalse(widget.isEnabled())
        for button in window.headless_panel.buttons.values():
            self.assertFalse(button.isEnabled())
        window.load_calibration_cube()
        self.assertIsNone(window.mesh)
        self.assertTrue(window.set_machine_profile(mp.CONFIG_V1_2))
        self.assertIsNone(window.profile_error)
        self.assert_controls_match(window)
        self.assert_single_profile(window)

    def test_broken_profile_locks_motion_and_says_so(self):
        broken = copy.deepcopy(mc.load_machine_config(mc.CONFIG_V1_2_PATH).data)
        del broken['z_actuators']['limits_mm']
        path = Path(self.tmp.name) / 'broken.json'
        path.write_text(json.dumps(broken), encoding='utf-8')
        original = mp.config_profile
        with mock.patch.object(mp, 'config_profile',
                               lambda *a, **k: original(path, **k)):
            window = self.make_window(mp.CONFIG_V1_2)
        self.assertIsNotNone(window.profile_error)
        self.assertIn('limits_mm', window.profile_error)
        self.assertIn('HIBA', window.profile_label.text())
        self.assertIn('PROFILHIBA', window.windowTitle())
        for widget in (window.start_button, window.calibration_button,
                       window.fast_calibration_button, window.axis_table,
                       window.sphere_fast_button):
            self.assertFalse(widget.isEnabled())
        motors = window.machine.bed.motors.copy()
        window.axis_spins['Z1'].setValue(10.0)          # programmatic edit is refused
        np.testing.assert_array_equal(window.machine.bed.motors, motors)
        window.start_path()
        self.assertFalse(window.path_timer.isActive())
        with mock.patch.object(window, '_start_model_job') as job:
            window.run_fast_calibration_test()
        job.assert_not_called()
        self.assertIn('Mozgás tiltva', window.path_status.text())
        self.assertIsNone(window.machine_profile)          # EXFIX-01: no legacy stand-in
        self.assertIsNone(window.collision_world)
        # Selecting a valid profile explicitly unlocks motion.
        self.assertTrue(window.set_machine_profile(mp.LEGACY))
        self.assertIsNone(window.profile_error)
        self.assertTrue(window.start_button.isEnabled())
        self.assertTrue(window.axis_table.isEnabled())


class SwitchingTests(ProfileWindowTest):
    # EXFIX-01: the legacy start of these switch tests is now selected explicitly.
    def test_switching_updates_every_subsystem_and_back(self):
        window = self.make_window(mp.LEGACY)
        legacy_machine = window.machine
        self.assertTrue(window.set_machine_profile(mp.CONFIG_V1_2))
        self.assertIsNot(window.machine, legacy_machine)
        self.assert_controls_match(window)
        self.assert_single_profile(window)
        reference = mp.load_active_profile(mp.CONFIG_V1_2)
        self.assertEqual(ppe.machine_config_fingerprint(window.machine),
                         ppe.machine_config_fingerprint(reference.machine))
        self.assertEqual(ppe.world_fingerprint(window.collision_world),
                         ppe.world_fingerprint(reference.world))
        np.testing.assert_allclose(window.machine.bed.motors, (20.0, 20.0, 20.0))
        # TASK-02.5: the GUI's collision world carries the profile's 5 mm clearances.
        registry = window.collision_world.component_geometry
        self.assertEqual({spec.clearance_mm for spec in registry}, {5.0})
        self.assertEqual(registry.clearance_tolerance_mm, 1e-6)
        self.assertTrue(window.sphere_fast_button.isEnabled())    # TASK-02.4: any profile
        self.assertIn(mp.CONFIG_V1_2, window.sphere_fast_button.toolTip())

        self.assertTrue(window.set_machine_profile(mp.LEGACY))
        self.assert_controls_match(window)
        self.assert_single_profile(window)
        self.assertEqual(ppe.machine_config_fingerprint(window.machine),
                         LEGACY_MACHINE_FINGERPRINT)
        self.assertEqual(ppe.world_fingerprint(window.collision_world), LEGACY_WORLD_FINGERPRINT)
        self.assertTrue(window.sphere_fast_button.isEnabled())

    def test_failed_switch_keeps_the_active_profile(self):
        window = self.make_window(mp.CONFIG_V1_2)
        machine, world = window.machine, window.collision_world
        self.assertFalse(window.set_machine_profile('nincs-ilyen'))
        self.assertEqual(window.machine_profile.name, mp.CONFIG_V1_2)
        self.assertIs(window.machine, machine)
        self.assertIs(window.collision_world, world)
        self.assertIsNone(window.profile_error)
        self.assertEqual(window.profile_selector.currentData(), mp.CONFIG_V1_2)
        self.assertIn('sikertelen', window.path_status.text())
        self.assert_controls_match(window)

    def test_switch_is_refused_while_a_background_job_runs(self):
        window = self.make_window(mp.LEGACY)
        window._job_thread = object()
        try:
            self.assertFalse(window.set_machine_profile(mp.CONFIG_V1_2))
            self.assertEqual(window.machine_profile.name, mp.LEGACY)
            self.assertEqual(window.profile_selector.currentData(), mp.LEGACY)
        finally:
            window._job_thread = None

    def test_switch_stops_playback_and_clears_old_state(self):
        window = self.make_window(mp.LEGACY)
        window.path_timer.start()
        window.desired_local_position = (1.0, 2.0, 3.0)
        self.assertTrue(window.set_machine_profile(mp.CONFIG_V1_2))
        self.assertFalse(window.path_timer.isActive())
        self.assertIsNone(window.desired_local_position)
        self.assertIsNone(window._calibration_settings)


class LimitEnforcementTests(ProfileWindowTest):
    def setUp(self):
        super().setUp()
        self.window = self.make_window(mp.CONFIG_V1_2)

    def test_axis_controls_cannot_leave_the_profile_limits(self):
        window = self.window
        window.axis_spins['Z1'].setValue(5.0)        # below +7: clamped by the profile range
        self.assertEqual(window.axis_spins['Z1'].value(), 7.0)
        self.assertGreaterEqual(window.machine.bed.motors[0], 7.0)
        window.axis_spins['Z ALL'].setValue(-50.0)
        self.assertTrue(np.all(window.machine.bed.motors >= 7.0))
        window.axis_spins['X'].setValue(1000.0)
        self.assertEqual(window.machine.head.x, 420.0)
        window.tilt_angle.setValue(45.0)
        self.assertLessEqual(window.tilt_angle.value(), 30.0)

    def test_view_and_collision_use_the_same_beam_position(self):
        # TASK-02.6.1 (8): the 3D view draws the beam from the collision registry.
        window = self.window
        registry = window.collision_world.component_geometry
        self.assertIs(window.viewer.machine_parts, registry)
        for x, y in ((100.0, 30.0), (400.0, 420.0), (0.0, 0.0)):
            window.axis_spins['X'].setValue(x)
            window.axis_spins['Y'].setValue(y)
            window.render_scene()
            placed, _ = registry.place(window.machine, 'corexy_beam')
            np.testing.assert_allclose(window.viewer.beam_triangles, placed.triangles)
            low = window.viewer.beam_triangles.reshape(-1, 3).min(axis=0)
            self.assertAlmostEqual(low[1], window.machine.head.y, places=9)   # beam = head + 10 ± 10
            self.assertEqual((low[0], low[2]), (0.0, 50.0))
        window.axis_spins['X'].setValue(500.0)                 # beyond the beam end
        self.assertEqual(window.machine.head.x, 420.0)
        window.set_machine_profile(mp.LEGACY)
        window.render_scene()
        self.assertEqual(window.viewer.beam_triangles.shape[0], 0)   # legacy: no beam model

    def test_fast_calibration_checks_paths_with_the_active_profile(self):
        window = self.window
        with mock.patch.object(window, '_start_model_job') as job:
            window.run_fast_calibration_test()
        operation, payload = job.call_args.args
        self.assertEqual(operation, 'calibration')
        machine = payload[1]
        self.assertIsNot(machine, window.machine)                # worker copy
        self.assertEqual(ppe.machine_config_fingerprint(machine),
                         ppe.machine_config_fingerprint(window.machine))
        self.assertEqual(machine.bed.actuator_limits, (7.0, 300.0))
        self.assertEqual(machine.bed.plate_top_above_joints_mm, 20.0)

    def test_sphere_script_runs_with_the_active_profile_in_its_own_folder(self):
        window = self.window
        with mock.patch('core.ui.main_window.QProcess') as process:
            window.start_sphere_fast_calibration()
        arguments = process.return_value.start.call_args.args[1]
        self.assertEqual(arguments[arguments.index('--profile') + 1], mp.CONFIG_V1_2)
        out = Path(arguments[arguments.index('--out') + 1])
        self.assertEqual(out.name, f'sphere_fast_{mp.CONFIG_V1_2}')   # legacy folder untouched
        self.assertEqual(window._sphere_fast_report.parent, out)

    def test_sphere_button_requires_the_actual_capabilities(self):
        window = self.window
        project = Path(self.tmp.name) / 'project'
        project.mkdir()
        window.sphere_fast_project = project               # instance override for the test

        def state():
            window._apply_motion_lock()
            return window.sphere_fast_button.isEnabled(), window.sphere_fast_button.toolTip()

        enabled, tip = state()
        self.assertFalse(enabled)
        self.assertIn('sphere_fast_calibration.py', tip)
        (project / 'sphere_fast_calibration.py').write_text('# régi, legacy-only szkript\n')
        (project / 'modellsphere.stl').write_text('solid x\nendsolid x\n')
        enabled, tip = state()
        self.assertFalse(enabled)
        self.assertIn('--profile', tip)
        (project / 'modellsphere.stl').unlink()
        (project / 'sphere_fast_calibration.py').write_text(
            "SPHERE_CAPABILITIES = ('machine_profile', 'machine_object')\n")
        enabled, tip = state()
        self.assertFalse(enabled)
        self.assertIn('modellsphere.stl', tip)
        (project / 'modellsphere.stl').write_text('solid x\nendsolid x\n')
        self.assertTrue(state()[0])
        with mock.patch('core.ui.main_window.QProcess') as process:
            del window.sphere_fast_project                 # back to the complete project
            window._apply_motion_lock()
            self.assertTrue(window.sphere_fast_button.isEnabled())
            window.sphere_fast_project = project
            (project / 'modellsphere.stl').unlink()
            window.start_sphere_fast_calibration()       # refused even if clicked
        process.assert_not_called()
        self.assertIn('modellsphere.stl', window.sphere_fast_status.text())

    def test_sphere_report_of_another_profile_is_rejected(self):
        window = self.window
        report = Path(self.tmp.name) / 'sphere_calibration_summary.json'
        report.write_text(json.dumps({
            'points': 10, 'counts': {'KINEMATIC_OK_TOTAL': 5},
            'machine_profile': {'machine_profile': mp.LEGACY,
                                'machine_fingerprint': LEGACY_MACHINE_FINGERPRINT}}),
            encoding='utf-8')
        window._sphere_fast_report = report
        identity = mp.profile_identity(window.machine_profile, window.machine)
        window._sphere_fast_profile = (mp.CONFIG_V1_2, identity['machine_fingerprint'],
                                       identity['profile_config_id'])
        window._sphere_fast_process = mock.MagicMock()
        window._sphere_fast_finished(0, QProcess.ExitStatus.NormalExit)
        self.assertIn('sikertelen', window.sphere_fast_status.text())
        self.assertIn('nem az indításkori', window.sphere_fast_status.text())
        self.assertIsNone(window._sphere_fast_process)


if __name__ == '__main__':
    unittest.main()
