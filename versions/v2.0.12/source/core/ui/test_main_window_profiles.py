"""GUI-01.2: stored machine and slicing profiles in the main window.

Runs offscreen; every profile store lives in a temporary folder (a window made without
``profile_root`` has only the built-in profiles and writes nothing). Covers first start,
restart persistence, missing / broken selections as visible errors, explicit and environment
overrides, protected defaults, create / duplicate / edit / save, the user's presets, and the
one machine snapshot that MAIN, a GUI-launched HEADLESS run and layer generation share.
"""
import json
import os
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
PROJECT = Path(__file__).resolve().parents[5]

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from core.machine import machine_profiles as mp
from core.machine import profile_store as ps
from core.ui import headless_panel as hp
from core.ui.main_window import MainWindow

PRESETS = ('fiveaxis-01.json', 'fiveaxis-02.json')


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


class ProfileWindowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / 'profiles'

    def window(self, env_profile=None, explicit=None, root=True):
        env = {k: v for k, v in os.environ.items() if k != mp.PROFILE_ENV}
        env['FIVEAXIS_LEARNING_DB'] = str(self.tmp / 'learning.sqlite')
        if env_profile is not None:
            env[mp.PROFILE_ENV] = env_profile
        with mock.patch.dict(os.environ, env, clear=True):
            w = MainWindow(machine_profile=explicit, profile_root=self.root if root else None)
        w.headless_panel.results_root = self.tmp / 'gui'
        self.addCleanup(w.deleteLater)
        return w

    def active_file(self):
        path = self.root / ps.ACTIVE_FILE
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None

    def store(self):
        return ps.ProfileStore(self.root)

    def select(self, machine_id, slicing_id):
        self.store().ensure_layout()
        self.store().write_active(machine_id, slicing_id)


class StartTests(ProfileWindowTest):
    def test_first_start_writes_the_builtins_and_shows_the_defaults(self):
        w = self.window()
        self.assertTrue((self.root / 'machines' / '000.json').is_file())
        self.assertTrue((self.root / 'slicing' / '000.json').is_file())
        self.assertIsNone(self.active_file())                    # nothing selected yet
        self.assertEqual((w.active_machine_record.id, w.active_slicing_record.id), ('000', '000'))
        self.assertEqual(w.profile_source, mp.SELECTED_DEFAULT)
        badge = w.profile_badge.text()
        self.assertIn('Gép: 000 · r1 · config-v1.2 (alapértelmezett)', badge)
        self.assertIn('Szeletelés: 000 · r1 · Alapértelmezett (program-alapértékek)', badge)
        self.assertTrue(w.app_bar.isAncestorOf(w.profile_badge))
        self.assertEqual([w.profile_selector.itemText(i) for i in range(w.profile_selector.count())],
                         ['000 · config-v1.2 (alapértelmezett)', '001 · legacy (régi beépített gép)'])
        self.assertEqual(w.profile_selector.currentData(), 'config-v1.2')   # data = the name
        self.assertIn(str(self.root), w.machine_record_info.text())
        self.assertTrue(w.settings_dialog.pages['machine'].isAncestorOf(w.machine_record_info))
        self.assertIs(w.settings_dialog.header, w.slicing_profile_bar)

    def test_a_window_without_a_store_writes_nothing(self):
        w = self.window(root=False)
        self.assertFalse(self.root.exists())
        self.assertEqual((w.active_machine_record.id, w.active_slicing_record.id), ('000', '000'))
        self.assertFalse(w.slicing_buttons['save_as'].isEnabled())
        self.assertFalse(w.machine_new_button.isEnabled())
        self.assertFalse(w.save_slicing_profile_as('x'))
        self.assertIn('nincs megadva', w.machine_record_info.text())

    def test_selection_survives_a_restart(self):
        w = self.window()
        self.assertTrue(w.set_machine_record('001'))
        w.reference_plane_preview.seq_step_spin.setValue(1.4)
        record = w.save_slicing_profile_as('Lassú')
        self.assertEqual(self.active_file()['machine_id'], '001')
        self.assertEqual(self.active_file()['slicing_id'], record.id)
        w.close()
        again = self.window()
        self.assertEqual(again.machine_profile.name, mp.LEGACY)
        self.assertEqual(again.profile_source, 'store')
        self.assertEqual(again.active_slicing_record.id, record.id)
        self.assertEqual(again.reference_plane_preview.seq_step_spin.value(), 1.4)
        self.assertIn(f'Szeletelés: {record.id} · r1 · Lassú', again.profile_badge.text())
        self.assertFalse(again.slicing_modified())


class ErrorTests(ProfileWindowTest):
    def test_a_missing_selected_machine_is_a_visible_error(self):
        self.select('007', None)
        before = (self.root / ps.ACTIVE_FILE).read_bytes()
        w = self.window()
        self.assertIsNone(w.machine_profile)                    # no other machine instead
        self.assertIn('007', w.profile_error)
        self.assertIn('HIBA', w.profile_badge.text())
        self.assertIn('PROFILHIBA', w.windowTitle())
        self.assertFalse(any(b.isEnabled() for b in w.headless_panel.buttons.values()))
        self.assertEqual(w.profile_selector.currentIndex(), -1)
        self.assertIsNone(w.profile_snapshot())
        self.assertEqual((self.root / ps.ACTIVE_FILE).read_bytes(), before)   # not rewritten
        self.assertTrue(w.set_machine_record('000'))            # the user may pick one
        self.assertEqual(self.active_file()['machine_id'], '000')

    def test_a_missing_selected_slicing_profile_is_a_visible_error(self):
        self.select('000', '009')
        w = self.window()
        self.assertIsNotNone(w.machine_profile)
        self.assertIsNone(w.active_slicing_record)               # not silently 000
        self.assertIn('009', w.slicing_error)
        self.assertIn('Szeletelés: HIBA', w.profile_badge.text())
        self.assertIn('009', w.slicing_info.text())
        self.assertIsNone(w.profile_selection()['slicing'])
        self.assertEqual(self.active_file()['slicing_id'], '009')

    def test_an_unusable_slicing_profile_changes_nothing(self):
        store = self.store()
        store.ensure_layout()
        record = store.create(ps.SLICING, 'Rossz', store.slicing_body(
            {'sequence_step_mm': 1.0, 'calibration_max_tilt_deg': 40.0}, None))   # v1.2: 30°
        store.write_active('000', record.id)
        w = self.window()
        self.assertIsNone(w.active_slicing_record)
        self.assertIn('calibration_max_tilt_deg', w.slicing_error)
        self.assertEqual(w.reference_plane_preview.seq_step_spin.value(), 2.0)   # all or nothing
        self.assertFalse(w.set_slicing_record(record.id))
        self.assertIn('nem változtak', w.path_status.text())

    def test_a_broken_selection_file_is_a_visible_error(self):
        self.store().ensure_layout()
        (self.root / ps.ACTIVE_FILE).write_text('{"contract": ', encoding='utf-8')
        w = self.window()
        self.assertIsNone(w.machine_profile)
        self.assertIn('profilválasztás hibás', w.profile_error)
        self.assertIsNone(w.active_slicing_record)
        self.assertEqual((self.root / ps.ACTIVE_FILE).read_text(), '{"contract": ')
        self.assertTrue(w.set_machine_record('000'))            # an explicit choice replaces it
        self.assertEqual(self.active_file()['machine_id'], '000')
        kept = list(self.root.glob(ps.ACTIVE_FILE + '.invalid-*'))   # …the broken one is kept
        self.assertEqual([p.read_text() for p in kept], ['{"contract": '])
        self.assertIn('megőrizve', w.path_status.text())

    def test_a_broken_record_file_is_shown_not_listed(self):
        self.store().ensure_layout()
        (self.root / 'machines' / '004.json').write_text('nem json', encoding='utf-8')
        w = self.window()
        self.assertEqual(w.profile_selector.count(), 2)
        self.assertIn('004.json', w.machine_record_info.text())
        self.assertIn('HIBA', w.machine_record_info.text())


class OverrideTests(ProfileWindowTest):
    def test_explicit_and_environment_choices_win_and_are_not_saved(self):
        self.select('001', None)
        w = self.window(env_profile=mp.CONFIG_V1_2)              # environment beats the store
        self.assertEqual((w.machine_profile.name, w.profile_source),
                         (mp.CONFIG_V1_2, mp.SELECTED_ENVIRONMENT))
        self.assertEqual(w.active_machine_record.id, '000')
        self.assertIn('felülírva', w.profile_badge.text())
        record = w.save_slicing_profile_as('Env alatt')
        self.assertEqual(self.active_file(), {**self.active_file(), 'machine_id': '001',
                                              'slicing_id': record.id})   # override not saved
        w = self.window(env_profile=mp.CONFIG_V1_2, explicit=mp.LEGACY)   # explicit beats env
        self.assertEqual((w.machine_profile.name, w.profile_source),
                         (mp.LEGACY, mp.SELECTED_EXPLICIT))
        w = self.window()                                       # neither: the stored choice
        self.assertEqual((w.machine_profile.name, w.profile_source), (mp.LEGACY, 'store'))
        self.assertEqual(w.active_machine_record.id, '001')
        w = self.window(env_profile='nincs-ilyen')               # a bad override is an error
        self.assertIsNone(w.machine_profile)

    def test_the_headless_cli_never_reads_the_gui_selection(self):
        self.select('001', None)
        # cwd = the folder whose profiles/active_profiles.json selects 'legacy'
        code = ('import sys; from pathlib import Path; sys.path.insert(0, %r); '
                'import fiveaxis_headless as fh; '
                'b = fh.ProfileBackend(fh.discover_project(Path(%r)), None); '
                'print(b.name, any(m.startswith("PySide6") for m in sys.modules))'
                ) % (str(PROJECT), str(PROJECT))
        env = {k: v for k, v in os.environ.items() if k != mp.PROFILE_ENV}
        done = subprocess.run([sys.executable, '-B', '-c', code], cwd=str(self.tmp), env=env,
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.split()[-2:], [mp.CONFIG_V1_2, 'False'])
        text = (PROJECT / 'fiveaxis_headless.py').read_text(encoding='utf-8')
        self.assertNotIn('active_profiles', text)
        self.assertNotIn('PySide6', text)


class EditTests(ProfileWindowTest):
    def test_defaults_are_protected(self):
        w = self.window()
        files = {p: p.read_bytes() for p in self.root.rglob('*.json')}
        w.reference_plane_preview.seq_step_spin.setValue(0.6)
        self.assertTrue(w.slicing_modified())
        self.assertIn('módosítva', w.profile_badge.text())
        self.assertFalse(w.slicing_buttons['save'].isEnabled())
        self.assertFalse(w.save_slicing_profile())
        self.assertIn('védett', w.path_status.text())
        self.assertFalse(w.machine_edit_button.isEnabled())
        self.assertFalse(w.edit_machine_record('000', name='Átírt'))
        self.assertFalse(w.rename_slicing_profile('Átírt'))
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob('*.json')}, files)
        self.assertTrue(w.set_slicing_record('000'))            # explicitly selectable
        self.assertEqual(w.reference_plane_preview.seq_step_spin.value(), 2.0)
        self.assertFalse(w.slicing_modified())

    def test_machine_records_create_duplicate_edit_select(self):
        w = self.window()
        with mock.patch.object(MainWindow, '_ask_machine_fields', return_value={
                'name': 'Műhely', 'machine_profile': mp.CONFIG_V1_2, 'description': 'A'}):
            w.machine_new_button.click()
        created = self.store().get(ps.MACHINE, '002')
        self.assertEqual((created.name, created.machine_profile, created.revision),
                         ('Műhely', mp.CONFIG_V1_2, 1))
        self.assertEqual(created.data['identity_at_save']['profile_config_id'],
                         mp.profile_identity(w.machine_profile)['profile_config_id'])
        self.assertFalse(w.create_machine_record('műhely ', mp.CONFIG_V1_2))   # unique names
        self.assertFalse(w.create_machine_record('Ismeretlen', 'config-v9'))   # service says no
        self.assertTrue(w.set_machine_record('002'))
        self.assertIn('Gép: 002 · r1 · Műhely', w.profile_badge.text())
        self.assertTrue(w.machine_edit_button.isEnabled())
        with mock.patch.object(MainWindow, '_ask_machine_fields', return_value={
                'name': 'Műhely B', 'machine_profile': mp.LEGACY, 'description': 'B'}):
            w.machine_edit_button.click()
        self.assertEqual(w.machine_profile.name, mp.LEGACY)       # the base changed: switched
        self.assertEqual((w.active_machine_record.name, w.active_machine_record.revision),
                         ('Műhely B', 2))
        with mock.patch.object(MainWindow, '_ask_text', return_value='Műhely C'):
            w.machine_duplicate_button.click()
        self.assertEqual(self.store().get(ps.MACHINE, '003').data['derived_from'],
                         {'id': '002', 'revision': 2})
        self.assertEqual(self.active_file()['machine_id'], '002')

    def test_slicing_profiles_save_as_save_rename_duplicate(self):
        w = self.window()
        pv = w.reference_plane_preview
        pv.seq_step_spin.setValue(0.8)
        with mock.patch.object(MainWindow, '_ask_text', return_value='Finom'):
            w.slicing_buttons['save_as'].click()
        record = w.active_slicing_record
        self.assertEqual((record.id, record.name, record.revision), ('001', 'Finom', 1))
        self.assertEqual(record.values['sequence_step_mm'], 0.8)
        self.assertEqual(record.machine_ref, {'id': '000', 'machine_profile': mp.CONFIG_V1_2})
        self.assertEqual(len(record.values), 28)
        pv.seq_step_spin.setValue(1.2)
        self.assertIn('MÓDOSÍTVA', w.slicing_info.text())
        w.slicing_buttons['save'].click()
        self.assertEqual(w.active_slicing_record.revision, 2)
        self.assertNotIn('MÓDOSÍTVA', w.slicing_info.text())
        with mock.patch.object(MainWindow, '_ask_text', return_value='Finomabb'):
            w.slicing_buttons['rename'].click()
        self.assertEqual((w.active_slicing_record.name, w.active_slicing_record.revision),
                         ('Finomabb', 3))
        with mock.patch.object(MainWindow, '_ask_text', return_value='Finom másolat'):
            w.slicing_buttons['duplicate'].click()
        copy = self.store().get(ps.SLICING, '002')
        self.assertEqual(copy.values, w.active_slicing_record.values)
        self.assertEqual(w.active_slicing_record.id, '001')       # the duplicate is not chosen
        self.assertTrue(w.set_slicing_record('000'))
        self.assertEqual(pv.seq_step_spin.value(), 2.0)
        w.slicing_selector.setCurrentIndex(w.slicing_selector.findData('002'))
        w.slicing_selector.activated.emit(w.slicing_selector.currentIndex())
        self.assertEqual((w.active_slicing_record.id, pv.seq_step_spin.value()), ('002', 1.2))
        self.assertEqual(self.active_file()['slicing_id'], '002')

    def test_the_users_presets_import_and_apply_with_all_values(self):
        w = self.window()
        for i, name in enumerate(PRESETS, 1):
            original = json.loads((PROJECT / name).read_text(encoding='utf-8'))
            with mock.patch('core.ui.main_window.QFileDialog.getOpenFileName',
                            return_value=(str(PROJECT / name), '')), \
                    mock.patch.object(MainWindow, '_ask_text', return_value=Path(name).stem):
                w.slicing_buttons['import'].click()
            self.assertTrue(w.set_slicing_record(f'{i:03d}'))
            values = w.settings_dialog.values()
            self.assertEqual(values, original['values'])          # all 29, machine included
            self.assertFalse(w.slicing_modified())
            self.assertIsNone(w.slicing_notice)
        self.assertEqual(w.reference_plane_preview.seq_mode.currentData(), 'S2_VARIABLE_TILT')
        self.assertTrue(w.geometry_collect.isChecked())
        self.assertTrue(w.set_slicing_record('001'))
        self.assertEqual(w.reference_plane_preview.seq_mode.currentData(), 'S0_PLANAR_XY')
        self.assertEqual(w.reference_plane_preview.seq_step_spin.value(), 0.2)
        self.assertFalse(w.geometry_collect.isChecked())


class SnapshotTests(ProfileWindowTest):
    def wait(self, panel, seconds=240):
        loop = QEventLoop()
        timer = QTimer()
        timer.timeout.connect(lambda: loop.quit() if not panel.busy else None)
        timer.start(50)
        QTimer.singleShot(seconds * 1000, loop.quit)
        loop.exec()
        timer.stop()
        self.assertFalse(panel.busy, 'a headless futás nem ért véget időben')

    def test_main_headless_and_generation_share_one_snapshot(self):
        w = self.window()
        self.assertTrue(w.set_machine_record('000'))
        snapshot = w.profile_snapshot()
        identity = mp.profile_identity(w.machine_profile, w.machine)
        self.assertEqual(snapshot['identity'], identity)
        self.assertEqual(snapshot['machine'], {'id': '000', 'name': 'config-v1.2 (alapértelmezett)',
                                               'revision': 1, 'machine_profile': mp.CONFIG_V1_2,
                                               'source': 'gui'})
        pv = w.reference_plane_preview
        self.assertEqual(pv.profile_identity, identity)                    # generation / export
        state = pv.gui_state()
        self.assertEqual(state['machine_profile_identity'], identity)
        self.assertEqual(state['profile_selection']['machine']['id'], '000')
        self.assertEqual(state['profile_selection']['slicing']['id'], '000')
        panel = w.headless_panel
        panel.count.setValue(3)
        self.assertTrue(panel.start('generate'))
        self.assertIn('--profile', panel.output.toPlainText())
        self.wait(panel)
        out = panel.last_out
        self.assertIn('Kész', panel.status.text(), panel.output.toPlainText()[-2000:])
        selection = json.loads((out / hp.SELECTION_FILE).read_text(encoding='utf-8'))
        self.assertEqual(selection['identity'], identity)
        self.assertEqual(selection['machine']['id'], '000')
        self.assertIn(mp.CONFIG_V1_2, selection['arguments'])
        parity = json.loads((out / hp.PARITY_FILE).read_text(encoding='utf-8'))
        self.assertEqual(parity['verdict'], hp.MATCH, parity)
        summary = json.loads((out / 'fiveaxis_mesh_generated_summary.json').read_text('utf-8'))
        for key in ('profile_config_id', 'machine_fingerprint', 'world_fingerprint'):
            self.assertEqual(summary['machine_profile'][key], identity[key], key)

    def test_a_run_with_another_machine_is_reported_and_kept(self):
        w = self.window()
        real = w.profile_snapshot()
        wrong = {**real, 'identity': {**real['identity'], 'profile_config_id': 'mcfg-másik'}}
        panel = w.headless_panel
        panel.count.setValue(2)
        with mock.patch.object(w, 'profile_snapshot', return_value=wrong):
            self.assertTrue(panel.start('generate'))
        self.wait(panel)
        self.assertIn('eltér', panel.status.text())
        self.assertEqual(panel.parity['verdict'], hp.MISMATCH)
        self.assertEqual(list(panel.parity['differences']), ['profile_config_id'])
        self.assertTrue((panel.last_out / 'fiveaxis_mesh_generated_summary.json').is_file())
        stored = json.loads((panel.last_out / hp.PARITY_FILE).read_text(encoding='utf-8'))
        self.assertEqual(stored['verdict'], hp.MISMATCH)

    def test_parity_reads_every_summary_kind(self):
        identity = {'machine_profile': 'config-v1.2', 'profile_config_id': 'mcfg-1',
                    'config_sha256': 'c', 'profile_machine_fingerprint': 'm',
                    'machine_fingerprint': 'm', 'world_fingerprint': 'w'}
        snapshot = {'identity': identity, 'machine': {'id': '000'}, 'slicing': None}
        out = self.tmp / 'run'
        out.mkdir()
        stl = {**identity, 'world_fingerprint': 'w+stl', 'profile_world_fingerprint': 'w'}
        (out / 'fiveaxis_mesh_generated_summary.json').write_text(json.dumps(
            {'machine_profile': stl}), encoding='utf-8')
        self.assertEqual(hp.profile_parity(snapshot, 'stl', out)['verdict'], hp.MATCH)
        (out / 'fiveaxis_headless_overall.json').write_text(json.dumps(
            {'machine_profile': 'config-v1.2', 'machine_profile_identity': {
                **identity, 'machine_fingerprint': 'x'}}), encoding='utf-8')
        result = hp.profile_parity(snapshot, 'replay', out)
        self.assertEqual((result['verdict'], list(result['differences'])),
                         (hp.MISMATCH, ['machine_fingerprint']))
        result = hp.profile_parity(snapshot, 'calibration', out)        # no summary at all
        self.assertEqual(result['verdict'], hp.MISMATCH)
        self.assertIn('nem olvasható', result['problem'])


if __name__ == '__main__':
    unittest.main()
