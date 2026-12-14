"""GEOMETRY-CLOSEOUT-01: optional geometry knowledge collection of the main window.

Runs offscreen. The STL fixtures, the knowledge store, the learning database and the
headless results folder are all temporary; no headless process is started.
"""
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

import trimesh
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog, QMessageBox

from core.machine import machine_profiles as mp
from core.model_files import model_directory
from core.slicing import geometry_integration as gi
from core.slicing import geometry_knowledge as gk
from core.slicing import reference_layer_sequence as rls
from core.ui import headless_panel as hp
from core.ui import main_window as mw

FLAT_STL = ('solid t\nfacet normal 0 0 0\nouter loop\nvertex 0 0 0\nvertex 1 0 0\n'
            'vertex 0 1 0\nendloop\nendfacet\nendsolid t\n')


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


class GeometryCollectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
        env['FIVEAXIS_LEARNING_DB'] = str(self.root / 'learning.sqlite')
        with mock.patch.dict(os.environ, env, clear=True):
            self.w = mw.MainWindow(machine_profile=mp.CONFIG_V1_2)
        self.addCleanup(self.w.deleteLater)
        self.store = self.w.geometry_knowledge_path = self.root / 'k' / 'knowledge.sqlite'
        self.w.headless_panel.results_root = self.root / 'gui'
        self.pv = self.w.reference_plane_preview
        self.check = self.w.findChild(QCheckBox, 'geometry_collect')
        self.box = self.root / 'kocka.stl'
        trimesh.creation.box((10, 10, 10)).export(str(self.box))
        self.flat = self.root / 'lapos.stl'
        self.flat.write_text(FLAT_STL, encoding='utf-8')

    def load(self, path, mode=None):
        """Load ``path``; returns the number of error boxes."""
        if mode is not None:
            combo = self.w.geometry_mode_combo
            with mock.patch.object(self.w, '_start_model_job'):      # no reload on the change
                combo.setCurrentIndex(combo.findData(mode))
        loop, timer = QEventLoop(), QTimer()
        timer.timeout.connect(lambda: loop.quit() if self.w._job_thread is None else None)
        timer.start(20)
        QTimer.singleShot(120000, loop.quit)
        with mock.patch.object(QMessageBox, 'critical') as error:
            self.assertTrue(self.w._start_model_job('load', path))
            loop.exec()
        timer.stop()
        self.assertIsNone(self.w._job_thread)
        return error.call_count

    def layers(self):
        self.pv.seq_mode.setCurrentIndex(self.pv.seq_mode.findData(rls.S0_PLANAR_XY))
        self.pv.seq_step_spin.setValue(2.0)
        return self.pv.generate_layers_now()

    def counts(self):
        with gk.GeometryKnowledgeStore.open_readonly(self.store) as store:
            return store.counts()

    # 1
    def test_off_by_default_and_then_only_read(self):
        self.assertFalse(self.check.isChecked())
        # GUI-01.1: Beállítások → Tudás (was the plane group)
        self.assertTrue(self.w.settings_dialog.pages['knowledge'].isAncestorOf(self.check))
        self.assertEqual(self.load(self.box, 'robust'), 0)
        self.assertTrue(self.layers().complete)
        self.assertEqual(self.load(self.flat), 1)
        self.assertFalse(self.store.parent.exists())
        self.store.parent.mkdir()
        with gk.GeometryKnowledgeStore(self.store) as store:
            gi.collect(store, gi.prepare_file(self.box, 'robust'), task='SEED', source_ref='s',
                       tool='t')
        before = self.store.read_bytes()
        self.assertEqual(self.load(self.box), 0)
        self.layers()
        self.assertIn('korábbi megfigyelés (SEED)', self.w.path_status.text())
        self.assertEqual(self.store.read_bytes(), before)

    # 2
    def test_completed_evaluations_are_stored_once(self):
        self.check.setChecked(True)
        self.load(self.box, 'legacy')                       # legacy evaluates nothing
        self.layers()
        self.assertFalse(self.store.exists())
        self.load(self.box, 'robust')
        self.assertIn('új megfigyelés mentve', self.w.path_status.text())
        loaded = self.counts()
        self.assertGreater(loaded['observations'], 0)
        self.assertEqual(loaded['collections'], 1)
        self.load(self.box)                                 # the same evidence
        self.assertEqual(self.counts(), loaded)
        self.assertIn('0 új megfigyelés mentve', self.w.path_status.text())

        self.assertTrue(self.pv.start_layer_generation())   # a cancelled sequence
        self.assertTrue(self.pv.builder.step(2))
        self.pv.cancel_layer_generation()
        self.assertEqual((self.pv.sequence.cancelled, len(self.pv.layer_section_validity)),
                         (True, 2))
        self.w.mesh_scale.setValue(2.0)                     # not the prepared geometry
        self.assertTrue(self.layers().complete)
        self.w.mesh_scale.setValue(1.0)
        self.pv.set_state(direction=1, tilt=0.0, z=5)       # a plane preview
        self.assertEqual(self.counts(), loaded)

        seq = self.layers()
        full = self.counts()
        self.assertEqual(full['collections'], 2)
        self.assertGreater(full['observations'], loaded['observations'])
        self.layers()
        self.assertEqual(self.counts(), full)
        with gk.GeometryKnowledgeStore.open_readonly(self.store) as store:
            found = store.find(rule_id=gi.SECTION_VALIDITY)
            self.assertEqual(len(found), len(seq.layers))
            self.assertEqual({(o['outcome'], o['mode'], o['model'], o['physical_status'])
                              for o in found},
                             {('VALID', 'robust', 'kocka.stl', 'NOT_QUALIFIED')})
            self.assertEqual({c['task'] for c in store.collections()}, {'fiveaxis_gui'})

    # 3
    def test_rejected_model_is_stored_once(self):
        self.check.setChecked(True)
        for _ in range(2):
            self.assertEqual(self.load(self.flat, 'robust'), 1)
            self.assertIn('STL import hiba', self.w.path_status.text())
            self.assertIn('megfigyelés mentve', self.w.path_status.text())
            self.assertEqual(self.counts()['observations'], 1)
        self.assertEqual(self.load(self.root / 'nincs.stl'), 1)       # no verdict on geometry
        self.assertEqual(self.counts()['observations'], 1)
        with gk.GeometryKnowledgeStore.open_readonly(self.store) as store:
            self.assertEqual(store.stage_summary(),
                             [{'stage': 'mesh', 'result': gk.FAILURE, 'observations': 1}])

    # 4
    def test_storage_fault_never_stops_the_load(self):
        self.check.setChecked(True)
        self.store.parent.mkdir()
        self.store.write_bytes(b'not a database' * 100)
        before = self.store.read_bytes()
        self.assertEqual(self.load(self.box, 'robust'), 0)
        self.assertIn('a mentés nem sikerült', self.w.path_status.text())
        self.assertIsNotNone(self.w.geometry_preparation)
        self.assertEqual(self.store.read_bytes(), before)
        learning = self.w.geometry_knowledge_path = self.root / 'learning_db' / 'x.sqlite'
        self.assertEqual(self.load(self.box), 0)
        self.assertIn('a mentés nem sikerült', self.w.path_status.text())
        self.assertFalse(learning.exists())

    # 5
    def test_dialogs_start_in_the_model_folder_and_no_perimeter_option(self):
        project = mw._PROJECT_ROOT
        with mock.patch.object(QFileDialog, 'getOpenFileName', return_value=('', '')) as choose:
            self.w.import_stl()
            self.assertIsNone(self.w.headless_panel._choose('stl'))
        self.assertEqual([c.args[2] for c in choose.call_args_list],
                         [str(model_directory(project))] * 2)
        for mode in gi.MODES:
            arguments = hp.headless_arguments(
                'stl', project=project, profile='config-v1.2', out=self.root / 'o',
                stl=self.box, geometry_mode=mode)
            self.assertFalse([a for a in arguments if 'perimeter' in str(a)])


if __name__ == '__main__':
    unittest.main()
