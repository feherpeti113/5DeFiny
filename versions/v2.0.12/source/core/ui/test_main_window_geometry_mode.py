"""GEOMETRY-INTEGRATION-01: geometry mode of the main window (small GUI smoke test).

Runs offscreen. The STL fixtures, the knowledge store, the learning database and the
headless results folder are all temporary; no headless process is started.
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

import numpy as np
import trimesh
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox

from core.machine import machine_profiles as mp
from core.slicing import geometry_integration as gi
from core.slicing import geometry_knowledge as gk
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps
from core.slicing import section_corrections as sc
from core.ui import headless_panel as hp
from core.ui import test_main_window_reference_plane_preview as rpt
from core.ui.main_window import MainWindow
from core.ui.settings_dialog import RETIRED_KEYS


def setUpModule():
    global APP
    APP = rpt.APP = QApplication.instance() or QApplication([])


_FACES = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
          (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]


def _box(lo, hi):
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    v = [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
         [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]]
    return np.array(v, dtype=float), np.array(_FACES, dtype=np.int64)


def overlap_mesh():
    """Two closed boxes overlapping in [5, 10]^2 x [0, 10] (no union): ambiguous material."""
    va, fa = _box((0, 0, 0), (10, 10, 10))
    vb, fb = _box((5, 5, 0), (15, 15, 10))
    return trimesh.Trimesh(vertices=np.vstack([va, vb]), faces=np.vstack([fa, fb + 8]),
                           process=False)


class GeometryModeWindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
        env['FIVEAXIS_LEARNING_DB'] = str(self.root / 'learning.sqlite')
        with mock.patch.dict(os.environ, env, clear=True):
            self.w = MainWindow(machine_profile=mp.CONFIG_V1_2)
        self.addCleanup(self.w.deleteLater)
        self.w.geometry_knowledge_path = self.root / 'knowledge' / 'geometry_knowledge.sqlite'
        self.w.headless_panel.results_root = self.root / 'gui'
        self.w.resize(1400, 900)
        self.w.show()
        APP.processEvents()
        self.pv = self.w.reference_plane_preview
        self.combo = self.w.findChild(QComboBox, 'geometry_mode')
        self.stl = self.root / 'atfedes.stl'
        overlap_mesh().export(str(self.stl))

    def wait_until(self, done, message, seconds=120):
        loop = QEventLoop()
        timer = QTimer()
        timer.timeout.connect(lambda: loop.quit() if done() else None)
        timer.start(20)
        QTimer.singleShot(seconds * 1000, loop.quit)
        loop.exec()
        timer.stop()
        self.assertTrue(done(), message)

    def load(self):
        with mock.patch.object(QMessageBox, 'critical') as error:
            self.assertTrue(self.w._start_model_job('load', self.stl))
            self.assertFalse(self.combo.isEnabled())          # no mode change mid-load
            self.wait_until(lambda: self.w._job_thread is None, 'az STL import nem ért véget')
            error.assert_not_called()
        self.assertTrue(self.combo.isEnabled())

    def select(self, mode):
        self.combo.setCurrentIndex(self.combo.findData(mode))
        APP.processEvents()

    def seed_knowledge(self):
        """One earlier robust observation set of the same file (a different task)."""
        prep = gi.prepare_file(self.stl, 'robust')
        path = self.w.geometry_knowledge_path
        path.parent.mkdir(parents=True)
        with gk.GeometryKnowledgeStore(path) as store:
            out = gi.collect(store, prep, task='GUI_SMOKE_SEED', source_ref='test',
                             tool='test_main_window_geometry_mode')
        return out['observations']

    # 1
    def test_selector_defaults_to_legacy_in_the_plane_group(self):
        self.assertIsNotNone(self.combo)
        # GUI-01.1: the selector moved from the plane group to Beállítások → Stratégia
        self.assertTrue(self.w.settings_dialog.pages['strategy'].isAncestorOf(self.combo))
        self.assertFalse(self.pv.panel_groups['plane'].isAncestorOf(self.combo))
        self.assertEqual([self.combo.itemData(i) for i in range(self.combo.count())],
                         list(gi.MODES))
        self.assertEqual((self.combo.currentData(), self.w.geometry_mode), ('legacy', 'legacy'))
        self.select('robust')                       # nothing loaded: only the next load
        self.assertEqual(self.w.geometry_mode, 'robust')
        self.assertIsNone(self.w._job_thread)
        self.assertIn('következő STL-betöltésre', self.w.path_status.text())
        self.select('legacy')
        self.load()                                 # legacy: the bare mesh, no validator
        self.assertIsNone(self.w.geometry_preparation)
        self.assertIsNone(self.pv.section_validator)
        self.pv.set_state(direction=1, tilt=0.0, z=5)
        rpt.settle(self.pv)
        self.assertTrue(self.pv.result.usable)      # the documented legacy gap, unchanged
        self.assertIsNone(self.pv.gui_state()['section_validity'])
        self.assertFalse(self.w.geometry_knowledge_path.exists())    # lookup never creates

    # 2
    def test_robust_mode_rejects_ambiguous_material_everywhere(self):
        seeded = self.seed_knowledge()
        self.select('robust')
        self.load()
        prep = self.w.geometry_preparation
        self.assertEqual(prep.mode, 'robust')
        self.assertIs(prep.mesh, self.w.mesh)
        self.assertIsNotNone(self.pv.section_validator)
        status = self.w.path_status.text()
        self.assertIn('Geometria: Robusztus', status)
        self.assertIn(f'Tudástár: {seeded} korábbi megfigyelés (GUI_SMOKE_SEED)', status)

        # the slice view: the native status is kept, the verdict is REJECTED
        self.pv.set_state(direction=1, tilt=0.0, z=5)
        rpt.settle(self.pv)
        validity = self.pv.gui_state()['section_validity']
        self.assertEqual((validity['mode'], validity['verdict'], validity['reason']),
                         ('robust', 'REJECTED', 'AMBIGUOUS_MATERIAL'))
        self.assertFalse(self.pv.result.usable)
        self.assertIn('robust: REJECTED (AMBIGUOUS_MATERIAL)', self.pv.status_line.text())

        # the layer sequence carries the unified flag
        self.pv.seq_mode.setCurrentIndex(self.pv.seq_mode.findData(rls.S0_PLANAR_XY))
        self.pv.seq_step_spin.setValue(2.0)
        seq = self.pv.generate_layers_now()
        APP.processEvents()
        flagged = [l for l in seq.layers if 'SECTION_AMBIGUOUS_MATERIAL' in l.warning_flags]
        self.assertTrue(flagged)
        self.assertNotEqual(seq.status(), rls.GEOMETRY_OK)
        self.assertEqual(len(self.pv.layer_section_validity), len(seq.layers))

        # a headless STL run started from the GUI carries the mode
        with mock.patch.object(hp, 'headless_arguments',
                               side_effect=ValueError('teszt: nem indul')) as arguments:
            self.assertFalse(self.w.headless_panel.start('stl', stl=self.stl))
        self.assertEqual(arguments.call_args.kwargs['geometry_mode'], 'robust')
        self.assertFalse((self.root / 'gui').exists())
        self.assertEqual(hp.headless_arguments(
            'stl', project=Path('/p'), profile='config-v1.2', out=Path('/o'), stl=self.stl,
            geometry_mode='robust')[-2:], ['--geometry-mode', 'robust'])

        # switching the mode reloads the loaded STL: legacy shows the native verdict
        self.select('legacy')
        self.assertIsNotNone(self.w._job_thread)
        self.assertFalse(self.combo.isEnabled())
        self.wait_until(lambda: self.w._job_thread is None, 'az újratöltés nem ért véget')
        self.assertIsNone(self.w.geometry_preparation)
        self.assertIsNone(self.pv.section_validator)
        self.pv.set_state(direction=1, tilt=0.0, z=5)
        rpt.settle(self.pv)
        self.assertTrue(self.pv.result.usable)

        # any other model (the calibration cube) gets no preparation
        self.select('robust')
        self.wait_until(lambda: self.w._job_thread is None, 'az újratöltés nem ért véget')
        self.assertIsNotNone(self.pv.section_validator)
        self.w.load_calibration_cube()
        APP.processEvents()
        self.assertIsNone(self.w.geometry_preparation)
        self.assertIsNone(self.pv.section_validator)

    def test_section_corrections_are_automatic_and_only_in_the_log(self):
        """ADAPT-01: no control, no mark on the layer, no evidence in the view or the export."""
        stl = self.root / 'stepped.stl'
        trimesh.creation.revolve(np.array([(0, 0), (5, 0), (5, 2), (3, 2), (3, 4), (0, 4)],
                                          dtype=float), sections=24).export(stl)
        self.stl = stl
        self.load()
        pv, dialog = self.pv, self.w.settings_dialog
        self.assertEqual(pv.sequence_params().corrections, sc.AUTOMATIC)
        self.assertFalse(set(dialog.settings) & set(RETIRED_KEYS))
        pv.seq_mode.setCurrentIndex(pv.seq_mode.findData(rls.S0_PLANAR_XY))
        pv.seq_step_spin.setValue(1.0)
        events = []
        with mock.patch.object(pv, 'log_handler', lambda name, **f: events.append((name, f))):
            seq = pv.generate_layers_now()
        APP.processEvents()
        self.assertEqual(seq.status(), rls.GEOMETRY_OK)
        self.assertEqual(seq.layers[1].slice_result.plane.z_level_mm, 1.5)     # planned: 2.0
        pv.set_active_layer(2)
        self.assertEqual(pv.layer_styles()[2][1], 'ok')
        pv.set_active_layer(1)
        self.assertIn('rétegjelzők: – ·', pv.warning_line.text())
        files = pv.export_layer_sequence(self.root / 'export', window_png=False)
        for name in ('layer_sequence', 'layer_validation', 'layer_metrics'):
            text = files[name].read_text(encoding='utf-8')
            for word in ('ACCEPTED', 'selected_plane', 'RESAMPLED', 'planned_contours'):
                self.assertNotIn(word, text)
        [end] = [f for name, f in events if name == 'layers_finished']
        [record] = end['section_corrections']['records']
        self.assertEqual((record['layer'], record['status'], record['reason'],
                          record['original_plane']['z_level_mm'],
                          record['selected_plane']['z_level_mm']),
                         (2, 'ACCEPTED', 'COPLANAR_FACES', 2.0, 1.5))
        json.dumps(end, allow_nan=False)

    def test_the_single_plane_is_corrected_at_the_requested_plane_only(self):
        """ADAPT-01.5: as the layers are; a plane through faces has no section without a layer."""
        lower, faces = _box((0, 0, 0), (10, 10, 4))
        upper, _ = _box((10, 0, 0), (15, 10, 4))              # one wall in common
        trimesh.Trimesh(np.vstack([lower, upper]), np.vstack([faces, faces + 8]),
                        process=False).export(str(self.stl))
        pv, events = self.pv, []
        self.load()
        for mode in ('legacy', 'robust'):
            self.select(mode)
            self.wait_until(lambda: self.w._job_thread is None, 'a mód váltása nem ért véget')
            with mock.patch.object(pv, 'log_handler',
                                   lambda name, **f: events.append((name, f))):
                pv.set_state(direction=1, tilt=0.0, z=2.0)
                rpt.settle(pv)
                pv.update_view()
                rpt.settle(pv)
                self.assertTrue(pv.result.usable)
                self.assertEqual((pv.result.plane.z_level_mm, pv.result.contour_count,
                                  round(pv.result.contours[0].area_mm2, 6)), (2.0, 1, 150.0))
                self.assertEqual(pv.section_validity and pv.section_validity['verdict'],
                                 None if mode == 'legacy' else 'VALID')
                self.assertNotIn('CONTOUR_GRAPH', json.dumps(pv.gui_state()))
                self.assertEqual({f['records'][0]['status'] for _, f in events}, {'ACCEPTED'})
                events.clear()
                pv.set_state(direction=1, tilt=0.0, z=4.0)               # the top faces
                rpt.settle(pv)
                pv.update_view()
                rpt.settle(pv)
            self.assertFalse(pv.result.usable)
            self.assertEqual((pv.result.status, pv.result.plane.z_level_mm),
                             (rps.DEGENERATE_SLICE, 4.0))
            self.assertEqual({f['records'][0]['reason'] for _, f in events}, {'NO_LAYER_BOUNDS'})
            json.dumps(events, allow_nan=False)
            events.clear()

    def test_files_saved_with_the_former_correction_settings_still_load(self):
        dialog = self.w.settings_dialog
        path = self.root / 'saved.json'
        path.write_text(json.dumps({'contract': 'FIVEAXIS_GUI_SETTINGS_V1', 'values': {
            **dialog.values(), 'sequence_step_mm': 1.3, **dict.fromkeys(RETIRED_KEYS, False)}}))
        self.assertEqual(dialog.load(path)['changed'], ['sequence_step_mm'])
        self.assertEqual(self.pv.sequence_params().corrections, sc.AUTOMATIC)
        self.assertFalse(set(dialog.values()) & set(RETIRED_KEYS))
        record = mock.Mock(values={**dialog.slicing_values(), **dict.fromkeys(RETIRED_KEYS, True)})
        with mock.patch.object(self.w, 'active_slicing_record', record):
            self.assertFalse(self.w.slicing_modified())


if __name__ == '__main__':
    unittest.main()
