"""GUI-01.1: simplified main window (STL selection, model preview, MAIN / HEADLESS /
Eredmények pages, Beállítások) and the seven-tab settings dialog with save and load.
Runs headless (``QT_QPA_PLATFORM=offscreen``) in the gui suite."""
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

from PySide6.QtWidgets import QApplication, QLabel

from core.machine import machine_profiles as mp
from core.ui import quad_workspace as qw
from core.ui import settings_dialog as sd
from core.ui.main_window import MainWindow

# key -> tab: every saved parameter of GUI-01.1 and the tab it belongs to
EXPECTED = {
    'machine_profile': 'machine',
    'extrusion_width_mm': 'extrusion', 'layer_height_mm': 'extrusion',
    'max_overhang_pct': 'extrusion',
    'sequence_mode': 'layers', 's2_preset': 'layers', 'sequence_step_mm': 'layers',
    'max_layers': 'layers',
    'geometry_mode': 'strategy', 'calibration_spacing_mm': 'strategy',
    'calibration_layer_height_mm': 'strategy', 'calibration_min_tilt_deg': 'strategy',
    'calibration_max_tilt_deg': 'strategy', 'calibration_tilt_step_deg': 'strategy',
    'calibration_azimuth_step_deg': 'strategy', 'headless_collision': 'strategy',
    'headless_stl_clearance_mm': 'strategy',
    'view_layout': 'rendering', 'machine_view': 'rendering', 'show_contour': 'rendering',
    'show_plane': 'rendering', 'show_normal': 'rendering', 'show_neighbours': 'rendering',
    'show_rose': 'rendering', 'layer_display': 'rendering', 'show_invalid_layers': 'rendering',
    'show_prev_projection': 'rendering', 'stl_opacity_pct': 'rendering',
    'geometry_collect': 'knowledge',
}


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
        env['FIVEAXIS_LEARNING_DB'] = str(self.root / 'learning.sqlite')
        with mock.patch.dict(os.environ, env, clear=True):
            self.w = MainWindow(machine_profile=mp.CONFIG_V1_2)
        self.addCleanup(self.w.deleteLater)
        self.w.headless_panel.results_root = self.root / 'gui'
        self.w.resize(1400, 900)
        self.w.show()
        APP.processEvents()
        self.d = self.w.settings_dialog
        self.pv = self.w.reference_plane_preview
        self.addCleanup(self.d.close)


class StructureTests(WindowTest):
    def test_top_bar_has_stl_pages_and_settings(self):
        bar = self.w.app_bar
        self.assertIs(self.w.stl_button, self.pv.load_button)       # the same import path
        for widget in (self.w.stl_button, self.w.model_title, self.w.mesh_scale,
                       self.w.model_cancel_button, self.w.settings_button,
                       *self.w.page_buttons.values()):
            self.assertTrue(bar.isAncestorOf(widget), widget)
        self.assertEqual([b.text() for b in self.w.page_buttons.values()],
                         ['MAIN', 'HEADLESS', 'Eredmények'])
        self.assertTrue(bar.isVisible())
        self.assertTrue(self.w.quad.all_visible())                  # model preview
        self.assertEqual(self.w.model_title.text(), 'Nincs modell')
        self.assertLessEqual(self.w.minimumSizeHint().width(), 900)

    def test_pages_switch_and_keep_their_widgets(self):
        self.assertEqual(self.w.current_page(), 'main')
        self.assertTrue(self.w.page_buttons['main'].isChecked())
        self.assertTrue(self.w.side_pages['main'].isAncestorOf(self.pv.generate_button))
        self.assertTrue(self.w.side_pages['headless'].isAncestorOf(self.w.headless_panel))
        for widget in (self.w.target_status, self.w.status, self.w.results_list):
            self.assertTrue(self.w.side_pages['results'].isAncestorOf(widget), widget)
        self.pv.tilt_spin.setValue(12.0)
        self.w.page_buttons['headless'].click()
        APP.processEvents()
        self.assertEqual(self.w.current_page(), 'headless')
        self.assertTrue(self.w.headless_panel.isVisible())
        self.assertFalse(self.pv.isVisible())
        self.assertFalse(self.w.page_buttons['main'].isChecked())   # exclusive
        self.w.page_buttons['results'].click()
        APP.processEvents()
        self.assertTrue(self.w.results_list.isVisible())
        self.w.slice_sidebar_toggle.click()                         # hide the right bar
        self.assertTrue(self.w.side_stack.isHidden())
        self.w.page_buttons['main'].click()                         # a page shows it again
        APP.processEvents()
        self.assertFalse(self.w.side_stack.isHidden())
        self.assertTrue(self.pv.isVisible())
        self.assertEqual(self.pv.tilt_spin.value(), 12.0)

    def test_left_bar_is_manual_machine_control_only(self):
        side = self.w.sidebar_scroll
        for widget in (self.w.axis_table, self.w.update_button):
            self.assertTrue(side.isAncestorOf(widget), widget)
        # GUI-01.2: the cube tests moved from the collapsed box here to the developer dialog
        self.assertFalse(hasattr(self.w, 'advanced_box'))
        for widget in (self.w.profile_group, self.w.klipper_group, self.w.headless_panel,
                       self.w.calibration_controls, self.w.view_selector, self.w.path_status,
                       self.w.start_button, self.w.calibration_button):
            self.assertFalse(side.isAncestorOf(widget), widget)
        self.assertTrue(self.w.status_strip.isAncestorOf(self.w.path_status))
        self.assertTrue(self.w.status_strip.isAncestorOf(self.w.model_progress))

    def test_results_page_lists_result_folders_read_only(self):
        self.pv.export_root = self.root / 'none'                    # missing roots are skipped
        self.pv.layer_export_root = self.root / 'none'
        self.assertEqual(self.w.refresh_results(), 0)
        self.assertEqual(self.w.results_list.count(), 1)            # 'Még nincs eredmény.'
        self.assertFalse(self.w.results_open_button.isEnabled())
        older = self.w.headless_panel.results_root / 'config-v1.2' / '20260101-000000-000_stl'
        newer = self.w.headless_panel.results_root / 'legacy' / '20260102-000000-000_generate'
        for i, folder in enumerate((older, newer)):
            folder.mkdir(parents=True)
            os.utime(folder, (1_700_000_000 + i, 1_700_000_000 + i))
        self.assertEqual(self.w.refresh_results(), 2)
        first = self.w.results_list.item(0)
        self.assertIn('generate', first.text())                     # newest first
        self.assertEqual(Path(first.data(0x0100)), newer)           # Qt.UserRole
        self.assertTrue(self.w.results_open_button.isEnabled())
        self.assertEqual(sorted(p.name for p in older.parent.parent.iterdir()),
                         ['config-v1.2', 'legacy'])                 # nothing written


class DialogTests(WindowTest):
    def test_seven_tabs_hidden_until_asked(self):
        self.assertEqual([self.d.tabs.tabText(i) for i in range(self.d.tabs.count())],
                         ['Gép', 'Extrudálás', 'Rétegek', 'Stratégia', 'Megjelenítés',
                          'Tudás', 'Hálózat'])
        self.assertEqual([k for k, _ in sd.TABS], list(self.d.pages))
        self.assertFalse(self.d.isVisible())
        self.assertFalse(self.d.isModal())
        self.assertIs(self.d.parent(), self.w)
        self.w.settings_button.click()
        APP.processEvents()
        self.assertTrue(self.d.isVisible())
        self.assertIs(self.w.open_settings('network'), self.d)
        self.assertEqual(self.d.tabs.tabText(self.d.tabs.currentIndex()), 'Hálózat')

    def test_every_parameter_once_in_its_tab(self):
        mapping = self.d.mapping()
        self.assertEqual({r['key']: r['tab'] for r in mapping}, EXPECTED)
        self.assertEqual(len(mapping), len(EXPECTED))
        for row in mapping:
            setting = self.d.settings[row['key']]
            self.assertTrue(self.d.pages[row['tab']].isAncestorOf(setting.widget), row['key'])
            self.assertTrue(row['source'] and row['used_by'], row['key'])
        # the network tab has no parameter yet, only the note
        self.assertNotIn('network', {r['tab'] for r in mapping})
        self.assertIn('Hálózati funkció', self.d.notes['network'])
        # whole existing groups moved, not rebuilt
        self.assertTrue(self.d.pages['machine'].isAncestorOf(self.w.profile_group))
        self.assertTrue(self.d.pages['machine'].isAncestorOf(self.w.klipper_group))
        self.assertTrue(self.d.pages['machine'].isAncestorOf(self.w.klipper_load_button))
        # the run size stays on the HEADLESS page; the moved rows leave no label behind
        self.assertTrue(self.w.headless_panel.isAncestorOf(self.w.headless_panel.count))
        left = [lab.text() for lab in self.w.headless_panel.findChildren(QLabel)]
        self.assertNotIn('Ütközésvizsgálat', left)
        self.assertNotIn('STL ráhagyás', left)

    def test_dialog_widgets_act_as_before(self):
        self.d.settings['sequence_mode'].widget.setCurrentIndex(
            self.pv.seq_mode.findData(self.pv.seq_mode.itemData(1)))
        self.pv.seq_step_spin.setValue(3.0)
        self.pv.extrusion_width_spin.setValue(0.5)
        params = self.pv.sequence_params()
        self.assertEqual(params.mode, self.pv.seq_mode.itemData(1))
        self.assertEqual(params.step_mm, 3.0)
        self.assertEqual(params.extrusion.extrusion_width_mm, 0.5)
        self.assertIn('3.0 mm', self.pv.layer_settings_label.text())     # MAIN summary
        self.w.layout_selector.setCurrentIndex(self.w.layout_selector.findData(qw.LAYOUT_GRID))
        self.assertEqual(self.w.quad.mode, qw.LAYOUT_GRID)
        combo = self.w.geometry_mode_combo
        combo.setCurrentIndex(combo.findData('robust'))
        self.assertEqual(self.w.geometry_mode, 'robust')
        self.assertIn('következő STL-betöltésre', self.w.path_status.text())

    def test_save_and_load_round_trip(self):
        start = self.d.values()
        self.assertEqual(start['machine_profile'], mp.CONFIG_V1_2)
        self.pv.seq_step_spin.setValue(4.0)
        self.pv.show_rose.setChecked(False)
        self.w.headless_panel.clearance.setValue(1.5)
        self.w.calibration_spacing.setCurrentIndex(self.w.calibration_spacing.findData(2.0))
        self.w.view_selector.setCurrentText('Teljes gép')
        saved = self.d.values()
        path = self.d.save(self.root / 'beallitasok.json')
        doc = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(doc['contract'], sd.SETTINGS_CONTRACT)
        self.assertEqual(doc['values'], saved)
        self.assertEqual(set(doc['values']), set(EXPECTED))
        report = self.d.restore_defaults()
        self.assertEqual(self.d.values(), start)
        self.assertEqual(len(report['changed']), 5)
        report = self.d.load(path)
        self.assertEqual(self.d.values(), saved)
        self.assertEqual(sorted(report['changed']),
                         sorted(['sequence_step_mm', 'show_rose', 'headless_stl_clearance_mm',
                                 'calibration_spacing_mm', 'machine_view']))
        self.assertEqual(report['missing'], [])
        self.assertFalse(self.pv.show_rose.isChecked())
        self.assertEqual(self.w.headless_panel.clearance.value(), 1.5)
        self.assertIn('Betöltve', self.d.status.text())

    def test_bad_files_change_nothing(self):
        before = self.d.values()
        good = {**before, 'show_contour': False}        # a valid change next to each fault
        cases = {
            'unknown key': {**good, 'nincs_ilyen': 1},
            'wrong type': {**good, 'sequence_step_mm': '2.0'},
            'bool as number': {**good, 'max_layers': True},
            'out of range': {**good, 'stl_opacity_pct': 101},
            'not in the list': {**good, 'geometry_mode': 'magic'},
            'unknown profile': {**good, 'machine_profile': 'nincs-profil'},
            'not finite': {**good, 'layer_height_mm': float('nan')},
        }
        for name, values in cases.items():
            path = self.root / f'{name}.json'
            path.write_text(json.dumps({'contract': sd.SETTINGS_CONTRACT, 'values': values}),
                            encoding='utf-8')
            with self.assertRaises(sd.SettingsError, msg=name):
                self.d.load(path)
            self.assertEqual(self.d.values(), before, name)
        for name, text in (('wrong contract', json.dumps({'contract': 'X', 'values': {}})),
                           ('not json', '{'), ('no values', json.dumps(
                               {'contract': sd.SETTINGS_CONTRACT, 'values': [1]}))):
            path = self.root / f'{name}.json'
            path.write_text(text, encoding='utf-8')
            with self.assertRaises(sd.SettingsError, msg=name):
                self.d.load(path)
            self.assertEqual(self.d.values(), before, name)

    def test_profile_is_applied_first_and_undone_on_error(self):
        # 40° is outside config-v1.2 (30°) but inside legacy (45°): valid only after the switch
        values = {'machine_profile': mp.LEGACY, 'calibration_max_tilt_deg': 40.0}
        report = self.d.apply_values(values)
        self.assertEqual(self.w.machine_profile.name, mp.LEGACY)
        self.assertEqual(self.w.calibration_max_tilt.value(), 40.0)
        self.assertEqual(report['changed'], ['machine_profile', 'calibration_max_tilt_deg'])
        self.assertTrue(self.d.apply_values({'machine_profile': mp.CONFIG_V1_2}))
        # 50° is outside both: the switch is undone and nothing else changes
        before = self.d.values()
        with self.assertRaises(sd.SettingsError):
            self.d.apply_values({'machine_profile': mp.LEGACY, 'calibration_max_tilt_deg': 50.0,
                                 'show_rose': False})
        self.assertEqual(self.w.machine_profile.name, mp.CONFIG_V1_2)
        self.assertEqual(self.d.values(), before)

    def test_missing_keys_keep_their_values(self):
        before = self.d.values()
        report = self.d.apply_values({'show_plane': False})
        self.assertEqual(report['changed'], ['show_plane'])
        self.assertEqual(len(report['missing']), len(EXPECTED) - 1)
        self.assertEqual({**before, 'show_plane': False}, self.d.values())


if __name__ == '__main__':
    unittest.main()
