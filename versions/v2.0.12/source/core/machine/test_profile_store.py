"""GUI-01.2: stored machine / slicing profiles (Qt-free).

IDs that never change, unique names, revisions with write-once history, protected built-ins,
atomic writes, missing or broken files as errors, the last selection, and the import of the
user's FIVEAXIS_GUI_SETTINGS_V1 presets (read only, nothing dropped). Machine records only
name profiles of the shared ``machine_profiles`` service, which resolves them.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    from . import machine_profiles as mp
    from . import profile_store as ps
except ImportError:  # unittest discovery from this directory
    import machine_profiles as mp
    import profile_store as ps

SOURCE = Path(__file__).resolve().parents[2]
PROJECT = Path(__file__).resolve().parents[5]
PRESETS = {'fiveaxis-01.json': {'sequence_mode': 'S0_PLANAR_XY', 'sequence_step_mm': 0.2,
                                'geometry_collect': False},
           'fiveaxis-02.json': {'sequence_mode': 'S2_VARIABLE_TILT', 'sequence_step_mm': 1.0,
                                'geometry_collect': True}}


def identity_of(name):
    return mp.profile_identity(mp.load_active_profile(name))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def settings_file(path, values, contract=ps.SETTINGS_CONTRACT):
    path.write_text(json.dumps({'contract': contract, 'software_version': '2.0.12',
                                'saved_utc': '2026-12-09T11:00:00Z', 'values': values}),
                    encoding='utf-8')
    return path


class StoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'profiles'
        self.store = ps.ProfileStore(self.root)
        self.created = self.store.ensure_layout(identity_of=identity_of)

    def files(self):
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob('*')
                      if p.is_file())

    def slicing(self, name, **values):
        return self.store.create(ps.SLICING, name, self.store.slicing_body(
            {'sequence_step_mm': 0.4, **values}, {'id': '000', 'machine_profile': 'config-v1.2'}))


class LayoutTests(StoreTest):
    def test_builtins_are_written_once_and_never_overwritten(self):
        self.assertEqual(self.files(), [
            'machines/000.json', 'machines/001.json', 'machines/history/000/r0001.json',
            'machines/history/001/r0001.json', 'slicing/000.json',
            'slicing/history/000/r0001.json'])
        before = {p: sha(self.root / p) for p in self.files()}
        self.assertEqual(self.store.ensure_layout(identity_of=identity_of), [])
        self.assertEqual({p: sha(self.root / p) for p in self.files()}, before)
        self.assertFalse((self.root / ps.ACTIVE_FILE).exists())     # nothing selected yet
        m0, m1 = self.store.get(ps.MACHINE, '000'), self.store.get(ps.MACHINE, '001')
        self.assertEqual((m0.machine_profile, m1.machine_profile), (mp.DEFAULT_PROFILE, mp.LEGACY))
        s0 = self.store.get(ps.SLICING, '000')
        self.assertIsNone(s0.values)                  # the program defaults, never stored
        for record in (m0, m1, s0):
            self.assertTrue(record.builtin and record.protected, record.id)
            self.assertEqual(record.revision, 1)

    def test_machine_records_only_name_the_shared_service(self):
        for rid in ('000', '001'):
            record = self.store.get(ps.MACHINE, rid)
            self.assertIn(record.machine_profile, mp.PROFILES)
            identity = identity_of(record.machine_profile)
            self.assertEqual(record.data['identity_at_save'], identity)   # config ID, prints
            self.assertNotIn('limits', record.data)
            self.assertNotIn('geometry', record.data)
        self.assertEqual(self.store.machine_record_for('legacy').id, '001')   # alias kept
        self.assertIsNone(self.store.machine_record_for('config-v9'))
        self.assertEqual(len(ps.SETTINGS_V1_KEYS), 29)
        self.assertEqual(len(set(ps.SETTINGS_V1_KEYS)), 29)

    def test_memory_store_has_only_the_builtins_and_writes_nothing(self):
        store = ps.ProfileStore(None)
        self.assertFalse(store.writable)
        self.assertEqual([r.id for r in store.records(ps.MACHINE)], ['000', '001'])
        self.assertEqual([r.id for r in store.records(ps.SLICING)], ['000'])
        self.assertIsNone(store.read_active())
        for call in (lambda: store.create(ps.SLICING, 'x', store.slicing_body({}, None)),
                     lambda: store.write_active('000', '000'), store.ensure_layout):
            with self.assertRaises(ps.ProfileStoreError):
                call()

    def test_the_module_needs_neither_qt_nor_numpy(self):
        # core.machine/__init__ imports the machine package itself; load the file alone
        code = ('import importlib.util, sys; spec = importlib.util.spec_from_file_location('
                '"profile_store", %r); m = importlib.util.module_from_spec(spec); '
                'sys.modules["profile_store"] = m; spec.loader.exec_module(m); bad = [k for k in sys.modules if '
                'k.split(".")[0] in ("PySide6", "numpy")]; print(bad); '
                'sys.exit(1 if bad else 0)') % str(SOURCE / 'core' / 'machine' /
                                                     'profile_store.py')
        done = subprocess.run([sys.executable, '-I', '-c', code], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class RecordTests(StoreTest):
    def test_ids_are_given_once_and_never_change(self):
        a = self.slicing('A')
        b = self.slicing('B')
        self.assertEqual((a.id, b.id), ('001', '002'))
        renamed = self.store.save(ps.SLICING, a.id, 1, name='A2')
        self.assertEqual((renamed.id, renamed.name, renamed.revision), ('001', 'A2', 2))
        (self.root / 'slicing' / '002.json').unlink()          # even a lost file keeps its ID
        self.assertEqual(self.slicing('C').id, '003')
        m = self.store.create(ps.MACHINE, 'Műhely', {'machine_profile': 'config-v1.2'})
        self.assertEqual(m.id, '002')                          # machines count on their own

    def test_names_are_unique_per_kind(self):
        self.slicing('Gyors')
        for name in ('gyors', '  Gyors ', 'GYORS'):
            with self.assertRaises(ps.ProfileStoreError):
                self.slicing(name)
        with self.assertRaises(ps.ProfileStoreError):
            self.slicing('   ')
        with self.assertRaises(ps.ProfileStoreError):          # a built-in's name
            self.store.create(ps.MACHINE, 'LEGACY (régi beépített gép)',
                              {'machine_profile': 'legacy'})
        self.store.create(ps.MACHINE, 'Gyors', {'machine_profile': 'legacy'})  # other kind

    def test_every_save_is_a_new_revision_with_write_once_history(self):
        a = self.slicing('A')
        b = self.store.save(ps.SLICING, a.id, 1, changes={'values': {'sequence_step_mm': 1.0}})
        self.assertEqual(b.revision, 2)
        history = self.root / 'slicing' / 'history' / a.id
        self.assertEqual(sorted(p.name for p in history.iterdir()), ['r0001.json', 'r0002.json'])
        self.assertEqual(json.loads((history / 'r0001.json').read_text())['values'],
                         {'sequence_step_mm': 0.4})
        self.assertEqual(self.store.get(ps.SLICING, a.id).values, {'sequence_step_mm': 1.0})
        with self.assertRaises(ps.ProfileStoreError):          # stale edit: changed meanwhile
            self.store.save(ps.SLICING, a.id, 1, changes={'values': {}})
        with self.assertRaises(ps.ProfileStoreError):
            self.store.save(ps.SLICING, a.id, 2, changes={'id': '009'})
        self.assertNotEqual(a.data['content_sha256'], b.data['content_sha256'])

    def test_builtins_are_protected(self):
        files = {p: sha(self.root / p) for p in self.files()}
        for kind, rid in ((ps.MACHINE, '000'), (ps.MACHINE, '001'), (ps.SLICING, '000')):
            with self.assertRaises(ps.ProfileStoreError):
                self.store.save(kind, rid, 1, name='felülírva')
        with self.assertRaises(ps.ProfileStoreError):          # 000 has no stored values
            self.store.duplicate(ps.SLICING, '000', 'másolat')
        self.assertEqual({p: sha(self.root / p) for p in files}, files)
        copy = self.store.duplicate(ps.MACHINE, '000', 'Saját v1.2')
        self.assertEqual((copy.id, copy.machine_profile, copy.protected), ('002', 'config-v1.2',
                                                                           False))
        self.assertEqual(copy.data['derived_from'], {'id': '000', 'revision': 1})

    def test_missing_unreadable_and_invalid_files_are_errors(self):
        with self.assertRaises(ps.ProfileStoreError):
            self.store.get(ps.MACHINE, '007')
        with self.assertRaises(ps.ProfileStoreError):
            self.store.get(ps.MACHINE, '7')
        (self.root / 'machines' / '005.json').write_text('{nem json', encoding='utf-8')
        bad = json.loads((self.root / 'machines' / '001.json').read_text(encoding='utf-8'))
        (self.root / 'machines' / '006.json').write_text(json.dumps(bad), encoding='utf-8')
        (self.root / 'machines' / '007.json').write_text(json.dumps(
            {**bad, 'id': '007', 'contract': 'MÁS'}), encoding='utf-8')
        ids = [r.id for r in self.store.records(ps.MACHINE)]
        self.assertEqual(ids, ['000', '001'])
        self.assertEqual(len(self.store.problems), 3, self.store.problems)
        for rid in ('005', '006', '007'):
            with self.assertRaises(ps.ProfileStoreError):
                self.store.get(ps.MACHINE, rid)
        self.assertEqual(self.slicing('A').id, '001')


class AtomicTests(StoreTest):
    def test_a_failed_replace_leaves_the_old_file(self):
        a = self.slicing('A')
        path = self.root / 'slicing' / '001.json'
        before = path.read_bytes()
        with mock.patch.object(ps.os, 'replace', side_effect=OSError('lemez megtelt')):
            with self.assertRaises(OSError):
                self.store.save(ps.SLICING, a.id, 1, changes={'values': {'x': 1}})
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual([p.name for p in path.parent.iterdir() if p.name.endswith('.tmp')], [])
        with mock.patch.object(ps.os, 'replace', side_effect=OSError('lemez megtelt')):
            with self.assertRaises(OSError):
                self.store.write_active('000', '001')
        self.assertFalse((self.root / ps.ACTIVE_FILE).exists())

    def test_create_never_overwrites(self):
        target = self.root / 'x.json'
        ps.atomic_create(target, {'a': 1})
        with self.assertRaises(FileExistsError):
            ps.atomic_create(target, {'a': 2})
        self.assertEqual(json.loads(target.read_text()), {'a': 1})
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.endswith('.tmp')], [])
        real = ps.atomic_create                       # a concurrent writer took ID 001 first

        def racing(path, data, _done=[]):
            if not _done and path.name == '001.json':
                _done.append(1)
                real(path, {**data, 'name': 'másik példány'})
            return real(path, data)
        with mock.patch.object(ps, 'atomic_create', side_effect=racing):
            mine = self.slicing('Enyém')
        self.assertEqual(mine.id, '002')
        self.assertEqual(self.store.get(ps.SLICING, '001').name, 'másik példány')


class SelectionTests(StoreTest):
    def test_round_trip_and_errors(self):
        self.assertIsNone(self.store.read_active())
        self.store.write_active('001', '000')
        self.assertEqual(self.store.read_active(), {'machine_id': '001', 'slicing_id': '000'})
        data = json.loads((self.root / ps.ACTIVE_FILE).read_text(encoding='utf-8'))
        self.assertEqual(data['contract'], ps.ACTIVE_CONTRACT)
        for text in ('{', json.dumps({'contract': 'X'}),
                     json.dumps({'contract': ps.ACTIVE_CONTRACT, 'machine_id': 7}),
                     json.dumps({'contract': ps.ACTIVE_CONTRACT, 'machine_id': '../x'})):
            (self.root / ps.ACTIVE_FILE).write_text(text, encoding='utf-8')
            with self.assertRaises(ps.ProfileStoreError):
                self.store.read_active()
        with self.assertRaises(ps.ProfileStoreError):
            self.store.write_active('1', '000')
        # the last broken text is still there; a new selection keeps it under a second name
        self.assertEqual(list(self.root.glob(ps.ACTIVE_FILE + '.invalid-*')), [])
        self.store.write_active('000', None)
        kept = self.store.kept_invalid_selection
        self.assertEqual(kept.read_text(encoding='utf-8'), text)
        self.assertTrue(kept.name.startswith(ps.ACTIVE_FILE + '.invalid-'))
        self.store.write_active('000', '000')                   # a valid file is not kept
        self.assertIsNone(self.store.kept_invalid_selection)
        self.assertEqual(len(list(self.root.glob(ps.ACTIVE_FILE + '.invalid-*'))), 1)


class ImportTests(StoreTest):
    def test_the_users_presets_round_trip_without_loss(self):
        before = {name: (sha(PROJECT / name), (PROJECT / name).stat().st_mtime_ns)
                  for name in PRESETS}
        for i, (name, expect) in enumerate(PRESETS.items(), 1):
            path = PROJECT / name
            original = json.loads(path.read_text(encoding='utf-8'))
            record = self.store.import_settings_file(path)
            self.assertEqual((record.id, record.name, record.revision),
                             (f'{i:03d}', path.stem, 1))
            self.assertEqual(record.machine_ref, {'id': '000', 'machine_profile': 'config-v1.2'})
            values = record.values
            self.assertEqual(len(values), 28)
            self.assertNotIn('machine_profile', values)
            for key, value in expect.items():
                self.assertEqual(values[key], value, (name, key))
            source = record.data['source']
            self.assertEqual(source['document'], original)       # the whole file, kept
            self.assertEqual(source['sha256'], before[name][0])
            self.assertEqual((source['missing_keys'], source['unknown_keys']), ([], []))
            document = ps.ProfileStore.settings_document(record)
            self.assertEqual(document, original)                  # exact round trip
            for key, value in original['values'].items():         # types too (30 ≠ 30.0)
                self.assertIs(type(document['values'][key]), type(value), key)
            self.assertEqual(list(document['values']), list(original['values']))
            again = self.store.import_settings_file(path)          # once only
            self.assertEqual(again.id, record.id)
        self.assertEqual({name: (sha(PROJECT / name), (PROJECT / name).stat().st_mtime_ns)
                          for name in PRESETS}, before)            # old files untouched
        self.assertEqual(len(self.store.records(ps.SLICING)), 3)

    def test_unknown_and_missing_keys_are_kept_and_listed(self):
        tmp = self.root.parent
        path = settings_file(tmp / 'régi.json', {'machine_profile': 'legacy',
                                                  'sequence_step_mm': 0.6, 'jövőbeli_kulcs': 3})
        record = self.store.import_settings_file(path, 'Régi')
        self.assertEqual(record.values, {'sequence_step_mm': 0.6, 'jövőbeli_kulcs': 3})
        self.assertEqual(record.machine_ref, {'id': '001', 'machine_profile': 'legacy'})
        self.assertEqual(record.data['source']['unknown_keys'], ['jövőbeli_kulcs'])
        self.assertEqual(len(record.data['source']['missing_keys']), 27)
        other = settings_file(tmp / 'más.json', {'machine_profile': 'config-v9'})
        self.assertEqual(self.store.import_settings_file(other).machine_ref,
                         {'id': None, 'machine_profile': 'config-v9'})   # kept, not replaced

    def test_other_files_are_rejected(self):
        tmp = self.root.parent
        cases = [settings_file(tmp / 'a.json', {}, contract='MÁS'), tmp / 'b.json',
                 tmp / 'nincs.json']
        (tmp / 'b.json').write_text('[1, 2]', encoding='utf-8')
        for path in cases:
            with self.assertRaises(ps.ProfileStoreError):
                self.store.import_settings_file(path)
        self.assertEqual([r.id for r in self.store.records(ps.SLICING)], ['000'])


if __name__ == '__main__':
    unittest.main()
