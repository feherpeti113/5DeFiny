"""GEOMETRY-REPAIR-03: the line under the layers says what the automatic repairs did, and
nothing else of the window changes. Offscreen; every file is temporary.
"""
import json
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import trimesh
from PySide6.QtWidgets import QApplication, QComboBox

from core.slicing import reference_layer_sequence as rls
from core.slicing import section_corrections as sc
from core.slicing import test_local_repair as tlr
from core.ui import test_main_window_section_jobs as tsj


def setUpModule():
    global APP
    APP = tsj.APP = QApplication.instance() or QApplication([])


class ContourRepairWindowTest(tsj.Window):
    def robust(self):
        combo = self.w.findChild(QComboBox, 'geometry_mode')
        combo.setCurrentIndex(combo.findData('robust'))

    def layers(self, outline):
        """(sequence, log entry) of a prism over the outline, sliced by the window."""
        stl = self.root / 'minta.stl'
        trimesh.Trimesh(*tlr.prism(outline), process=False).export(str(stl))
        self.assertTrue(self.w._start_model_job('load', stl))
        self.wait(lambda: self.w._job_thread is None)
        pv = self.pv
        pv.seq_mode.setCurrentIndex(pv.seq_mode.findData(rls.S0_PLANAR_XY))
        pv.seq_step_spin.setValue(1.0)
        self.events.clear()
        sequence = pv.generate_layers_now()
        APP.processEvents()
        return sequence, dict(self.events)['layers_finished']

    def test_the_summary_counts_repairs_and_what_is_left(self):
        self.robust()
        pv = self.pv
        folds = (2.0, 0.3, 0.001, 0.0005), (6.0, 0.3, 0.001, 0.0005)
        for outline, repairs, left in (
                (tlr.folded(*folds), 2, 0),                          # two places per layer
                (tlr.folded((4.0, 2.0, 0.001, 0.0005)), 0, 1),       # above the area limit
                (tlr.SQUARE, 0, 0)):
            seq, end = self.layers(outline)
            n = len(seq)
            text = f'{n} réteg · {repairs * n} kontúrjavítás · {left * n} ellenőrizetlen réteg'
            self.assertIn(text, pv.layer_info.text())
            pv.set_active_layer(n - 1)                               # the same for every layer
            self.assertIn(text, pv.layer_info.text())
            roles = pv.layer_styles()[2]                             # no colour or mark of its own
            self.assertEqual(set(roles[:-1]), {'unresolved' if left else 'ok'})
            self.assertIn('rétegjelzők: ', pv.warning_line.text())
            self.assertNotIn(sc.LOCAL_CONTOUR_REPAIR, json.dumps(pv.gui_state()))
            counts = end['section_corrections']['counts'] if 'section_corrections' in end else {}
            self.assertEqual(counts.get('contour_repairs', 0), repairs * n)
            json.dumps(end, allow_nan=False)

    def test_the_single_plane_is_repaired_as_the_layers_are(self):
        self.robust()
        seq, _ = self.layers(tlr.folded(tlr.STRIP))
        self.pv.set_state(direction=1, tilt=0.0, z=float(seq.layers[1].z_level_mm))
        self.settle()
        self.assertEqual(self.pv.section_validity['verdict'], 'VALID')
        self.assertEqual([c.points.tobytes() for c in self.pv.result.contours],
                         [c.points.tobytes() for c in seq.layers[1].slice_result.contours])


if __name__ == '__main__':
    unittest.main()
