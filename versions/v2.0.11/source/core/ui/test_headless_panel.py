"""GUI headless launcher: simplified sidebar and one button per headless run.

Runs offscreen. The real runs are tiny and write into a temporary folder.
"""
import json
import os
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
from PySide6.QtWidgets import QApplication

from core.machine import machine_profiles as mp
from core.ui import headless_panel as hp
from core.ui.main_window import MainWindow

FIXTURE_LOG = PROJECT / 'tests' / 'fixtures' / 'calibration_samples_0032_excerpt.log'
SPHERE = PROJECT / 'modellsphere.stl'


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
        loop = QEventLoop()
        timer = QTimer()
        timer.timeout.connect(lambda: None if panel.busy else loop.quit())
        timer.start(50)
        QTimer.singleShot(seconds * 1000, loop.quit)
        loop.exec()
        timer.stop()
        self.assertFalse(panel.busy, 'a headless futás nem ért véget időben')


class LayoutTests(PanelTest):
    def test_simplified_sidebar(self):
        w = self.window()
        panel = w.headless_panel
        for button in (*panel.buttons.values(), w.sphere_fast_button):
            self.assertIs(button.parentWidget(), panel)
        self.assertIs(w.calibration_controls.parentWidget(), panel)
        # Slicing, playback and the in-GUI cube tests are collapsed by default.
        self.assertTrue(w.advanced_box.isHidden())
        for widget in (w.import_button, w.slice_button, w.start_button, w.pause_button,
                       w.stop_button, w.calibration_button, w.fast_calibration_button,
                       w.slicer_controls, w.calibration_step_button):
            self.assertTrue(w.advanced_box.isAncestorOf(widget), widget)
        w.advanced_toggle.setChecked(True)
        self.assertFalse(w.advanced_box.isHidden())
        # Manual axes stay outside the collapsed section.
        self.assertFalse(w.advanced_box.isAncestorOf(w.axis_table))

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
        w.headless_panel.count.setValue(3)
        out = self.run_mode(w, 'generate')
        summary = json.loads((out / 'fiveaxis_mesh_generated_summary.json').read_text('utf-8'))
        self.assertEqual(summary['machine_profile']['machine_profile'], 'config-v1.2')
        self.assertEqual(summary['sampled_points'], 3)
        out = self.run_mode(w, 'stl', stl=SPHERE)
        summary = json.loads((out / 'fiveaxis_mesh_generated_summary.json').read_text('utf-8'))
        self.assertIn('modellsphere.stl', json.dumps(summary))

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
