"""TASK-MATH-04: the preview's shared SliceCache inside the main window (offscreen Qt).

The window's layer cache must give exactly the sections of an uncached computation,
reuse them only for identical slice inputs and never across model states.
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

import numpy as np
from PySide6.QtWidgets import QApplication

from core.machine import machine_profiles as mp
from core.slicing import reference_layer_sequence as rls
from core.ui.main_window import MainWindow


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


_BOX_FACES = np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
                       (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)])


def box(size=(40.0, 40.0, 40.0)):
    import trimesh
    h = np.asarray(size, dtype=float) / 2.0
    v = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]) * h
    v[:, 2] += h[2]
    return trimesh.Trimesh(vertices=v, faces=_BOX_FACES, process=False)


class SliceCacheWindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
        env['FIVEAXIS_LEARNING_DB'] = str(Path(self.tmp.name) / 'learning.sqlite')
        with mock.patch.dict(os.environ, env, clear=True):
            self.w = MainWindow(machine_profile=mp.CONFIG_V1_2)
        self.addCleanup(self.w.deleteLater)
        self.w.resize(1500, 1000)
        self.w.show()
        APP.processEvents()
        self.pv = self.w.reference_plane_preview
        self.w._loading_model_name = 'kocka'
        self.w._replace_model(box())
        APP.processEvents()

    def generate(self, mode=rls.S1_FIXED_TILT, direction=4, tilt=10.0, step=4.0):
        pv = self.pv
        pv.seq_mode.setCurrentIndex(pv.seq_mode.findData(mode))
        pv.seq_step_spin.setValue(step)
        pv.set_state(direction=direction, tilt=tilt)
        seq = pv.generate_layers_now()
        APP.processEvents()
        return seq

    def assert_matches_uncached(self, seq):
        fresh = rls.generate_sequence(self.pv.mesh_data, 'x', seq.params,
                                      max_tilt_deg=self.pv.max_tilt_deg)
        self.assertEqual(len(seq.layers), len(fresh.layers))
        for a, b in zip(seq.layers, fresh.layers):
            self.assertEqual((a.layer_id, a.z_level_mm, a.plane_origin, a.plane_normal),
                             (b.layer_id, b.z_level_mm, b.plane_origin, b.plane_normal))
            self.assertEqual((a.slice_status, a.contour_count, a.contour_area_mm2),
                             (b.slice_status, b.contour_count, b.contour_area_mm2))
            self.assertEqual(a.slice_result.warnings, b.slice_result.warnings)
            for c, d in zip(a.slice_result.contours, b.slice_result.contours):
                self.assertEqual(c.points.tobytes(), d.points.tobytes())
                self.assertEqual(c.points_2d.tobytes(), d.points_2d.tobytes())

    def test_repeat_hits_and_display_changes_do_not_invalidate(self):
        first = self.generate()
        self.assertEqual(first.cache_hits, 0)
        entries = len(self.pv.layer_cache)
        self.assertEqual(entries, len(first.layers))
        self.pv.set_state(z=12.0)                    # single-plane preview: not cached
        APP.processEvents()
        again = self.generate()
        self.assertEqual(again.cache_hits, len(again.layers))
        self.assertEqual(again.slice_calls, 0)
        self.assertEqual(len(self.pv.layer_cache), entries)
        self.assert_matches_uncached(again)

    def test_scale_and_step_change_never_reuse_foreign_sections(self):
        self.generate(step=4.0)
        self.w.mesh_scale.setValue(0.5)              # another mesh representation
        APP.processEvents()
        scaled = self.generate(step=4.0)
        self.assertEqual(scaled.cache_hits, 0)
        self.assert_matches_uncached(scaled)
        finer = self.generate(step=2.0)              # shares every second plane exactly
        self.assertGreater(finer.cache_hits, 0)
        self.assertLess(finer.cache_hits, len(finer.layers))
        self.assert_matches_uncached(finer)
        self.assertEqual(self.pv.layer_cache.stats()['rejected'], 0)


if __name__ == '__main__':
    unittest.main()
