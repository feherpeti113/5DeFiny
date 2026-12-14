"""GUI headless launcher: simplified sidebar and one button per headless run.

Runs offscreen. The real runs are tiny and write into a temporary folder.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))
PROJECT = Path(__file__).resolve().parents[5]

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QMessageBox, QPushButton

from core.machine import machine_profiles as mp
from core.ui import headless_panel as hp
from core.ui.main_window import MainWindow

FIXTURE_LOG = PROJECT / 'tests' / 'fixtures' / 'calibration_samples_0032_excerpt.log'
SPHERE = PROJECT / 'tests' / 'fixtures' / 'modellsphere.stl'


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


def headless_parser():
    sys.path.insert(0, str(PROJECT))
    try:
        import fiveaxis_headless
    finally:
        sys.path.remove(str(PROJECT))
    return fiveaxis_headless.parser()


CUBE = {'spacing_mm': 5.0, 'layer_height': 10.0, 'min_tilt_deg': 0.0,
        'max_tilt_deg': 10.0, 'tilt_step_deg': 5.0, 'azimuth_step_deg': 120.0}


class ArgumentTests(unittest.TestCase):
    """Each button maps to exactly one valid fiveaxis_headless.py run."""

    def parse(self, mode, **kw):
        argv = hp.headless_arguments(mode, project=PROJECT, profile='config-v1.2',
                                     out=Path('/x/out'), **kw)
        self.assertEqual(Path(argv[0]), PROJECT / 'fiveaxis_headless.py')
        return headless_parser().parse_args(argv[1:])

    def test_every_mode_passes_profile_project_and_own_folder(self):
        cases = {'calibration': {'calibration': CUBE}, 'generate': {'count': 7},
                 'replay': {'logs': [FIXTURE_LOG]}, 'stl': {'stl': SPHERE, 'count': 3}}
        self.assertEqual(set(cases), set(hp.MODES))
        for mode, kw in cases.items():
            args = self.parse(mode, **kw)
            self.assertEqual(args.profile, 'config-v1.2', mode)
            self.assertEqual(args.project, PROJECT, mode)
            self.assertEqual(args.out, Path('/x/out'), mode)
            # fiveaxis_headless.main accepts exactly one run kind
            self.assertEqual(sum((bool(args.logs), args.generate > 0, args.calibration)), 1, mode)

    def test_mode_specific_values(self):
        args = self.parse('calibration', calibration=CUBE)
        self.assertTrue(args.calibration)
        self.assertEqual((args.calibration_spacing, args.calibration_layer_height,
                          args.calibration_max_tilt, args.calibration_azimuth_step),
                         (5.0, 10.0, 10.0, 120.0))
        self.assertIsNone(args.collision)        # main() forces kinematics only
        args = self.parse('generate', count=7, collision='none')
        self.assertEqual((args.generate, args.collision, args.stl), (7, 'none', None))
        args = self.parse('stl', stl=SPHERE, count=3, clearance=1.5)
        self.assertEqual((args.generate, args.stl, args.stl_clearance), (3, SPHERE, 1.5))
        args = self.parse('replay', logs=[FIXTURE_LOG])
        self.assertEqual((args.logs, args.generate), ([FIXTURE_LOG], 0))

    def test_missing_input_is_refused(self):
        with self.assertRaises(ValueError):
            hp.headless_arguments('stl', project=PROJECT, profile='legacy', out=Path('o'))
        with self.assertRaises(ValueError):
            hp.headless_arguments('replay', project=PROJECT, profile='legacy', out=Path('o'))
        with self.assertRaises(ValueError):
            hp.headless_arguments('bogus', project=PROJECT, profile='legacy', out=Path('o'))

    def test_run_folders_never_target_the_historic_results(self):
        out = hp.run_folder(PROJECT / 'headless_results' / 'gui', 'legacy', 'generate')
        self.assertEqual(out.parent, PROJECT / 'headless_results' / 'gui' / 'legacy')
        self.assertTrue(out.name.endswith('_generate'))


class PanelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def window(self, profile=mp.CONFIG_V1_2):
        env = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
        env['FIVEAXIS_LEARNING_DB'] = str(Path(self.tmp.name) / 'learning.sqlite')
        with mock.patch.dict(os.environ, env, clear=True):
            window = MainWindow(machine_profile=profile)
        window.headless_panel.results_root = Path(self.tmp.name) / 'gui'
        self.addCleanup(window.deleteLater)
        return window

    def wait(self, panel, seconds=240):
        self.wait_until(lambda: not panel.busy, 'a headless futás nem ért véget időben',
                        seconds)

    def wait_until(self, done, message, seconds=240):
        loop = QEventLoop()
        timer = QTimer()
        timer.timeout.connect(lambda: loop.quit() if done() else None)
        timer.start(50)
        QTimer.singleShot(seconds * 1000, loop.quit)
        loop.exec()
        timer.stop()
        self.assertTrue(done(), message)


class LayoutTests(PanelTest):
    def test_simplified_sidebar(self):
        w = self.window()
        panel = w.headless_panel
        # GUI-01.2: the STL check stays on the HEADLESS page; the calibration / generation /
        # replay runs and the sphere calibration are developer tools (same widgets, signals)
        self.assertIs(panel.buttons['stl'].parentWidget(), panel)
        tools = w.developer_dialog.groups
        for mode in ('calibration', 'generate', 'replay'):
            self.assertIs(panel.buttons[mode].parentWidget(), tools['headless'], mode)
        self.assertIs(w.sphere_fast_button.parentWidget(), tools['sphere'])
        self.assertTrue(panel.isAncestorOf(panel.findChild(QLabel, 'headless_developer_note')))
        # GUI-01.1: the cube settings are in Beállítások → Stratégia, the panel is the
        # HEADLESS page, the STL scale is in the top bar next to the STL selection
        self.assertTrue(w.settings_dialog.pages['strategy'].isAncestorOf(w.calibration_controls))
        self.assertTrue(w.side_pages['headless'].isAncestorOf(panel))
        self.assertTrue(w.app_bar.isAncestorOf(w.mesh_scale))
        # v2.0.12: the old planar slicing and path following are removed; GUI-01.2: the
        # collapsed 'Haladó' box and its second STL button are gone (STL: top bar), the
        # in-GUI cube tests are developer tools and hidden until 'Fejlesztő…' is pressed
        for name in ('slice_button', 'slicer_controls', 'path_mode_selector', 'path_speed',
                     'classic_mode_toggle', 'reference_plane_button',
                     'advanced_box', 'advanced_toggle', 'import_button'):
            self.assertFalse(hasattr(w, name), name)
        self.assertTrue(w.app_bar.isAncestorOf(w.stl_button))
        self.assertTrue(w.developer_dialog.isHidden())
        for widget in (w.start_button, w.pause_button,
                       w.stop_button, w.calibration_button, w.fast_calibration_button,
                       w.calibration_step_button):
            self.assertTrue(tools['cube'].isAncestorOf(widget), widget)
        w.developer_button.click()
        self.assertFalse(w.developer_dialog.isHidden())
        w.developer_dialog.close()
        # Manual axes stay in the main window (left bar), never in the developer dialog.
        self.assertTrue(w.sidebar_scroll.isAncestorOf(w.axis_table))
        self.assertFalse(w.developer_dialog.isAncestorOf(w.axis_table))

    def test_buttons_follow_the_profile_state(self):
        w = self.window()
        self.assertTrue(all(b.isEnabled() for b in w.headless_panel.buttons.values()))
        self.assertIn('config-v1.2', w.headless_panel.buttons['generate'].toolTip())
        w.profile_error = 'teszt-hiba'
        w._apply_motion_lock()
        self.assertFalse(any(b.isEnabled() for b in w.headless_panel.buttons.values()))
        self.assertFalse(w.headless_panel.start('generate'))
        self.assertIsNone(w.headless_panel.process)


class RunTests(PanelTest):
    def run_mode(self, w, mode, **chosen):
        panel = w.headless_panel
        self.assertTrue(panel.start(mode, **chosen))
        self.assertTrue(panel.busy)
        self.assertFalse(panel.buttons['generate'].isEnabled())     # one run at a time
        other = mp.LEGACY if w.machine_profile.name != mp.LEGACY else mp.CONFIG_V1_2
        self.assertFalse(w.set_machine_profile(other))               # no switch while running
        event = QCloseEvent()
        w.closeEvent(event)
        self.assertFalse(event.isAccepted())                        # no close while running
        self.wait(panel)
        self.assertIn('Kész', panel.status.text(), panel.output.toPlainText()[-2000:])
        self.assertEqual(panel.last_out.parent, panel.results_root / w.machine_profile.name)
        self.assertTrue(panel.open_button.isEnabled())
        return panel.last_out

    def test_calibration_cube_run(self):
        w = self.window()
        w.calibration_layer_height.setValue(10.0)
        w.calibration_max_tilt.setValue(10.0)
        w.calibration_azimuth_step.setValue(120.0)
        out = self.run_mode(w, 'calibration')
        summary = json.loads((out / 'calibration_headless_summary.json').read_text('utf-8'))
        self.assertEqual(summary['machine_profile']['machine_profile'], 'config-v1.2')

    def test_generate_and_stl_runs_use_the_active_profile(self):
        w = self.window()
        panel = w.headless_panel
        panel.count.setValue(3)
        out = self.run_mode(w, 'generate')
        summary = json.loads((out / 'fiveaxis_mesh_generated_summary.json').read_text('utf-8'))
        self.assertEqual(summary['machine_profile']['machine_profile'], 'config-v1.2')
        self.assertEqual(summary['sampled_points'], 3)
        out = self.run_mode(w, 'stl', stl=SPHERE)
        summary = json.loads((out / 'fiveaxis_mesh_generated_summary.json').read_text('utf-8'))
        self.assertIn('modellsphere.stl', json.dumps(summary))

        preview = w.reference_plane_preview
        button = preview.panel_groups['plane'].findChild(QPushButton, 'slice_headless')
        self.assertIsNotNone(button)
        self.assertFalse(button.isEnabled())
        model = Path(self.tmp.name) / 'saját gömb.stl'
        shutil.copyfile(SPHERE, model)
        with mock.patch.object(QFileDialog, 'getOpenFileName', return_value=(str(model), '')):
            preview.load_button.click()
            self.assertFalse(button.isEnabled())
            self.wait_until(lambda: w._job_thread is None, 'az STL import nem ért véget')
        self.assertTrue(button.isEnabled())

        missing = model.with_name('hiányzó.stl')
        with mock.patch.object(QFileDialog, 'getOpenFileName', return_value=(str(missing), '')):
            with mock.patch.object(QMessageBox, 'critical') as error:
                preview.load_button.click()
                self.assertFalse(button.isEnabled())
                self.wait_until(lambda: w._job_thread is None, 'az STL import nem ért véget')
                error.assert_called_once()
        self.assertEqual(preview.model_name, model.name)
        self.assertTrue(button.isEnabled())

        with mock.patch.object(QFileDialog, 'getOpenFileName') as choose:
            button.click()
            choose.assert_not_called()
        self.assertTrue(panel.busy)
        self.assertFalse(button.isEnabled())
        self.assertEqual(w.current_page(), 'headless')          # GUI-01.1: HEADLESS page
        self.assertTrue(w.page_buttons['headless'].isChecked())
        self.wait(panel)
        self.assertIn('Kész', panel.status.text(), panel.output.toPlainText())
        self.assertTrue(panel.open_button.isEnabled())
        self.assertTrue(button.isEnabled())
        out = panel.last_out
        summary = json.loads((out / 'fiveaxis_mesh_generated_summary.json').read_text('utf-8'))
        self.assertTrue((out / summary['stl']).samefile(model))
        self.assertEqual(summary['stl_faces'], 960)
        self.assertEqual(summary['sampled_points'], 3)
        self.assertEqual(summary['machine_profile']['machine_profile'], 'config-v1.2')
        self.assertTrue((out / 'fiveaxis_mesh_generated.csv').is_file())
        w._replace_model(None)
        self.assertFalse(button.isEnabled())

    def test_log_replay_run(self):
        w = self.window(mp.LEGACY)
        out = self.run_mode(w, 'replay', logs=[FIXTURE_LOG])
        overall = json.loads((out / 'fiveaxis_headless_overall.json').read_text('utf-8'))
        self.assertEqual(overall['machine_profile'], 'legacy')
        self.assertGreater(overall['total_points'], 0)

    def test_failure_and_stop_are_reported(self):
        w = self.window()
        missing = Path(self.tmp.name) / 'nincs.log'
        self.assertTrue(w.headless_panel.start('replay', logs=[missing]))
        self.wait(w.headless_panel)
        self.assertIn('Hiba', w.headless_panel.status.text())
        self.assertIn('Nem található a napló', w.headless_panel.output.toPlainText())
        w.headless_panel.count.setValue(1_000_000)
        self.assertTrue(w.headless_panel.start('generate'))
        w.headless_panel.stop()
        self.wait(w.headless_panel)
        self.assertIn('Leállítva', w.headless_panel.status.text())
        self.assertTrue(all(b.isEnabled() for b in w.headless_panel.buttons.values()))


if __name__ == '__main__':
    unittest.main()
