"""GUI-01.2: action inventory of the main window, the developer dialog, retained functions.

Every interactive widget of a built window (main window, settings dialog, developer dialog;
Qt's own parts excluded) has exactly one entry in ``core.ui.gui_actions`` and sits where the
entry says; every decision's source evidence is in the active source; merged and removed
controls are gone while the functions they called stay reachable. Runs offscreen with a
temporary learning database and results folder; no profile store is written.
"""
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import trimesh
from PySide6.QtWidgets import QApplication, QMessageBox

from core.machine import machine_profiles as mp
from core.ui import gui_actions as ga
from core.ui import model_jobs
from core.ui.main_window import MainWindow
from core.ui.settings_dialog import TABS

WAIT_S = 240
MOVED = {'calibration_button', 'fast_calibration_button', 'fast_calibration_cancel_button',
         'calibration_step_button', 'start_button', 'pause_button', 'stop_button',
         'headless_panel.buttons[calibration]', 'headless_panel.buttons[generate]',
         'headless_panel.buttons[replay]', 'sphere_fast_button', '_calibration_dialog'}
GONE = {'import_button': ga.MERGE, 'quad_restore_button': ga.MERGE,
        'advanced_toggle': ga.REMOVE}


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


class WindowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = {k: v for k, v in os.environ.items() if k != mp.PROFILE_ENV}
        env['FIVEAXIS_LEARNING_DB'] = str(self.tmp / 'learning.sqlite')
        with mock.patch.dict(os.environ, env, clear=True):
            self.w = MainWindow(machine_profile=mp.CONFIG_V1_2)
        self.w.headless_panel.results_root = self.tmp / 'gui'
        self.addCleanup(self.w.deleteLater)

    def wait(self, done, message='időtúllépés'):
        limit = time.monotonic() + WAIT_S
        while not done():
            self.assertLess(time.monotonic(), limit, message)
            APP.processEvents()
            time.sleep(0.005)


class InventoryTests(WindowTest):
    def test_every_interactive_widget_has_one_entry(self):
        entries = ga.inventory(self.w)
        by_widget = {}
        for entry in entries:
            widget = ga.resolve(self.w, entry.path)
            if widget is not None:
                by_widget.setdefault(id(widget), []).append(entry.path)
        self.assertEqual([p for p in by_widget.values() if len(p) > 1], [])   # no duplicates
        live = ga.interactive_widgets(self.w)
        missing = [(type(x).__name__, x.objectName()) for x in live if id(x) not in by_widget]
        self.assertEqual(missing, [])
        self.assertGreaterEqual(len(live), 100)
        self.assertEqual(len({e.path for e in entries}), len(entries))
        for entry in entries:
            self.assertIn(entry.decision, ga.DECISIONS, entry.path)
            self.assertTrue(entry.place in ga.PLACES or entry.place.startswith('settings:'),
                            entry.path)
            self.assertTrue(entry.was and entry.does and entry.reason, entry.path)

    def test_entries_sit_where_they_say(self):
        tabs = {f'settings:{k}' for k, _ in TABS}
        for entry in ga.inventory(self.w):
            widget = ga.resolve(self.w, entry.path)
            if widget is None:
                self.assertTrue(entry.place == 'gone' or entry.lazy, entry.path)
                continue
            self.assertEqual(ga.place_of(self.w, widget), entry.place, entry.path)
            if entry.place.startswith('settings:') and entry.place not in (
                    'settings:profiles', 'settings:buttons'):
                self.assertIn(entry.place, tabs, entry.path)

    def test_decisions_of_the_changed_controls(self):
        entries = {e.path: e for e in ga.ACTIONS}
        self.assertEqual({p for p, e in entries.items() if e.decision == ga.DEVELOPER}, MOVED)
        for path in MOVED - {'_calibration_dialog'}:
            self.assertEqual(entries[path].place, 'developer', path)
        self.assertTrue(entries['_calibration_dialog'].lazy)
        for path, decision in GONE.items():
            self.assertEqual(entries[path].decision, decision, path)
            self.assertEqual(entries[path].place, 'gone', path)
            self.assertIsNone(ga.resolve(self.w, path), path)
        self.assertFalse(hasattr(self.w, 'advanced_box'))
        for path, entry in entries.items():                     # merged into something real
            if entry.decision == ga.MERGE:
                self.assertIsNotNone(ga.resolve(self.w, entry.merged_into), path)
        self.assertEqual({p for p, e in entries.items() if e.decision == ga.REMOVE}, set(GONE)
                         - {p for p, d in GONE.items() if d == ga.MERGE})
        self.assertIsNotNone(ga.resolve(self.w, 'profile_selector'))
        self.assertEqual(entries['profile_selector'].decision, ga.MERGE)

    def test_the_29_settings_are_all_listed(self):
        keys = set(self.w.settings_dialog.settings)
        self.assertEqual(len(keys), 29)
        listed = set()
        for entry in ga.inventory(self.w):
            widget = ga.resolve(self.w, entry.path)
            for key, setting in self.w.settings_dialog.settings.items():
                if setting.widget is widget:
                    listed.add(key)
        self.assertEqual(listed, keys)

    def test_evidence_is_in_the_active_source(self):
        cache = {}
        for entry in ga.inventory(self.w):
            if entry.decision in (ga.KEEP, ga.MERGE, ga.DEVELOPER, ga.REMOVE, ga.NEW):
                self.assertTrue(entry.evidence, entry.path)
            for name, pattern in entry.evidence:
                if name not in cache:
                    cache[name] = (SOURCE_ROOT / name).read_text(encoding='utf-8')
                self.assertRegex(cache[name], re.compile(pattern), (entry.path, name))
        for name, signals, used_for in ga.INFRASTRUCTURE:
            self.assertTrue(signals and used_for, name)


class DeveloperDialogTests(WindowTest):
    def test_hidden_until_asked_and_holds_the_tools(self):
        d = self.w.developer_dialog
        self.assertTrue(d.isHidden())
        self.assertTrue(self.w.app_bar.isAncestorOf(self.w.developer_button))
        self.assertEqual(set(d.groups), {'cube', 'headless', 'sphere'})
        self.w.developer_button.click()
        self.assertFalse(d.isHidden())
        self.assertFalse(d.isModal())
        d.close_button.click()
        self.assertTrue(d.isHidden())
        self.assertIs(self.w.open_developer_tools(), d)
        d.close()

    def test_moved_controls_still_follow_the_motion_lock(self):
        cube = (self.w.start_button, self.w.calibration_button, self.w.fast_calibration_button)
        self.assertTrue(all(b.isEnabled() for b in cube))
        self.w.profile_error = 'teszt-hiba'
        self.w._apply_motion_lock()
        self.assertFalse(any(b.isEnabled() for b in cube))
        self.assertFalse(any(b.isEnabled() for b in self.w.headless_panel.buttons.values()))
        self.assertFalse(self.w.sphere_fast_button.isEnabled())
        self.w.profile_error = None
        self.w._apply_motion_lock()
        self.assertTrue(all(b.isEnabled() for b in cube))

    def test_cube_settings_open_the_strategy_tab(self):
        self.w.developer_cube_settings_button.click()
        dialog = self.w.settings_dialog
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.tabs.currentIndex(), [k for k, _ in TABS].index('strategy'))
        dialog.close()

    def test_a_run_started_here_shows_the_headless_page(self):
        panel = self.w.headless_panel
        panel.count.setValue(1)
        self.assertEqual(self.w.current_page(), 'main')
        self.w.open_developer_tools()
        panel.buttons['generate'].click()                        # in the developer dialog
        self.assertTrue(panel.busy)
        self.assertEqual(self.w.current_page(), 'headless')       # output, stop, results
        self.wait(lambda: not panel.busy, 'a headless futás nem ért véget időben')
        self.assertIn('Kész', panel.status.text(), panel.output.toPlainText()[-2000:])
        self.assertTrue((panel.last_out / 'fiveaxis_mesh_generated_summary.json').is_file())
        self.w.developer_dialog.close()


class RetainedTests(WindowTest):
    def test_one_stl_button_loads_through_the_window(self):
        box = self.tmp / 'kocka.stl'
        trimesh.creation.box((10, 10, 10)).export(str(box))
        self.assertIs(self.w.stl_button, self.w.reference_plane_preview.load_button)
        with mock.patch('core.ui.main_window.QFileDialog.getOpenFileName',
                        return_value=(str(box), '')), \
                mock.patch.object(QMessageBox, 'critical'):
            self.w.stl_button.click()
            self.assertFalse(self.w.stl_button.isEnabled())       # busy while loading
            self.wait(lambda: self.w._job_thread is None)
        self.wait(lambda: not model_jobs._LIVE)
        self.assertTrue(self.w.stl_button.isEnabled())
        self.assertEqual(len(self.w.mesh.faces), 12)
        self.assertIn('STL betöltve', self.w.path_status.text())

    def test_views_maximise_and_restore_from_their_own_button(self):
        quad = self.w.quad
        for name, pane in quad.panes.items():
            pane.max_button.click()
            self.assertEqual(quad.maximized, name)
            pane.max_button.click()
            self.assertIsNone(quad.maximized)
        quad.panes['slice3d'].max_button.click()
        self.assertIs(self.w.open_reference_plane_preview(), self.w.reference_plane_preview)
        self.assertIsNone(quad.maximized)                         # the former 'Nézetek'

    def test_pages_settings_and_machine_control_stay(self):
        for key in ('main', 'headless', 'results'):
            self.w.page_buttons[key].click()
            self.assertEqual(self.w.current_page(), key)
        self.w.settings_button.click()
        self.assertTrue(self.w.settings_dialog.isVisible())
        self.w.settings_dialog.close()
        self.assertTrue(self.w.sidebar_scroll.isAncestorOf(self.w.axis_table))
        self.assertTrue(self.w.update_button.isEnabled())
        self.assertTrue(self.w.headless_panel.buttons['stl'].isEnabled())


if __name__ == '__main__':
    unittest.main()
