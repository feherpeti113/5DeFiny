"""TASK-02.7.6B.VIS-03: layer sequences in the four-pane main window.

Runs headless (``QT_QPA_PLATFORM=offscreen``) in the gui suite. The VIS-02 tests of the
quad workspace stay in ``test_main_window_reference_plane_preview.py`` (unchanged).
"""
import csv
import json
import os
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

import numpy as np
from matplotlib.colors import to_rgba
from PySide6.QtWidgets import QApplication

from core.machine import machine_profiles as mp
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps
from core.ui import reference_plane_preview as rpp
from core.ui import test_main_window_reference_plane_preview as rpt
from core.ui.main_window import MainWindow
from core.ui.reference_plane_preview import LAYER_COLORS, ReferencePlanePreview


def setUpModule():
    global APP
    APP = rpt.APP = QApplication.instance() or QApplication([])


_BOX_FACES = np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
                       (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)])


def box(size=(40.0, 40.0, 40.0)):
    import trimesh
    h = np.asarray(size, dtype=float) / 2.0
    v = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]) * h
    v[:, 2] += h[2]
    return trimesh.Trimesh(vertices=v, faces=_BOX_FACES, process=False)


class LayerSequenceWindowTest(unittest.TestCase):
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
        self.load(box())

    def load(self, mesh, name='kocka'):
        self.w._loading_model_name = name
        self.w._replace_model(mesh)
        APP.processEvents()

    def generate(self, mode=rls.S0_PLANAR_XY, preset='ramp', direction=1, tilt=20.0, step=2.0):
        pv = self.pv
        pv.seq_mode.setCurrentIndex(pv.seq_mode.findData(mode))
        pv.s2_preset.setCurrentIndex(pv.s2_preset.findData(preset))
        pv.seq_step_spin.setValue(step)
        pv.set_state(direction=direction, tilt=tilt)
        seq = pv.generate_layers_now()
        APP.processEvents()
        return seq

    def visible_top_levels(self):
        return [t for t in APP.topLevelWidgets() if t.isVisible()]

    def assert_in_sync(self):
        seq, i = self.pv.sequence, self.pv.active_layer
        layer = seq.layers[i]
        self.assertEqual(set(self.pv.drawn.values()), {(layer.layer_id, id(layer.slice_result))})
        self.assertEqual(set(self.pv.drawn), {'slice3d', 'uv', 'xy'})
        self.assertIs(self.pv.result, layer.slice_result)

    # -- generation and modes -----------------------------------------------------
    def test_async_generation_inside_main_window(self):
        before = self.visible_top_levels()
        self.pv.seq_step_spin.setValue(0.4)
        self.pv.generate_button.click()
        self.assertTrue(self.pv.gen_timer.isActive())
        self.assertFalse(self.pv.generate_button.isEnabled())
        limit = time.monotonic() + 60
        while self.pv.builder is not None and time.monotonic() < limit:
            APP.processEvents()
            time.sleep(0.002)
        self.assertIsNone(self.pv.builder)
        seq = self.pv.sequence
        self.assertEqual(len(seq.layers), 99)                 # 0.4 … 39.6 mm
        self.assertGreaterEqual(self.pv.generation_stats['ticks'], 1)
        self.assertEqual(self.visible_top_levels(), before)
        self.assertFalse(self.pv.isWindow())
        self.assertEqual(len(self.w.findChildren(ReferencePlanePreview)), 1)
        self.assertEqual(self.pv.view_mode, 'layers')
        self.assertEqual(self.pv.step_mode.currentData(), 'layer')
        self.assertTrue(self.w.quad.all_visible())

    def test_three_modes_generate_and_views_stay_in_sync(self):
        expected = {rls.S0_PLANAR_XY: (0.0, 1), rls.S1_FIXED_TILT: (20.0, 10),
                    rls.S2_VARIABLE_TILT: (None, None)}
        for mode, (tilt, direction) in expected.items():
            seq = self.generate(mode, direction=10, tilt=20.0)
            self.assertGreater(len(seq.layers), 10, mode)
            self.assertEqual(seq.params.mode, mode)
            if tilt is not None:
                self.assertTrue(all(l.tilt_deg == tilt and l.direction_id == direction
                                    for l in seq.layers), mode)
            else:
                self.assertGreater(len({l.tilt_deg for l in seq.layers}), 1)
            self.assertEqual(seq.status(), rls.GEOMETRY_OK, mode)
            self.assert_in_sync()
            for k in (1, 1, -1, 5):
                self.pv.step(k)
                self.assert_in_sync()
            self.pv.layer_spin.setValue(3)
            self.assertEqual(self.pv.active_layer, 2)
            self.assert_in_sync()

    def test_layer_step_never_slices_and_reuses_artists(self):
        self.generate(rls.S2_VARIABLE_TILT)
        stats = dict(self.pv.render_stats)
        lines = self.pv._layer_art['lines3d']
        lc_xy = self.pv._layer_art['lines_xy']
        calls = []
        with mock.patch.object(rpp.rps, 'slice_at', side_effect=lambda *a, **k: calls.append(a)), \
                mock.patch.object(rls.rps, 'slice_mesh',
                                  side_effect=lambda *a, **k: calls.append(a)):
            for i in (1, 2, 3, 10, 0):
                self.pv.set_active_layer(i)
            self.pv.step(+1)
            for mode in rpp.LAYER_DISPLAY_MODES:
                self.pv.layer_display.setCurrentIndex(self.pv.layer_display.findData(mode))
            self.pv.show_invalid.setChecked(False)
            self.pv.show_prev_projection.setChecked(False)
            self.pv.stl_alpha_spin.setValue(50)
        self.assertEqual(calls, [])
        self.assertEqual(self.pv.render_stats['full_3d'], stats['full_3d'])
        self.assertEqual(self.pv.render_stats['full_xy'], stats['full_xy'])
        self.assertGreater(self.pv.render_stats['incremental_3d'], stats['incremental_3d'] + 5)
        self.assertIs(self.pv._layer_art['lines3d'], lines)
        self.assertIs(self.pv._layer_art['lines_xy'], lc_xy)

    # -- colours and display modes ------------------------------------------------
    def test_colour_scheme(self):
        seq = self.generate(rls.S2_VARIABLE_TILT, preset='crossing')
        a = 8
        self.pv.set_active_layer(a)
        self.pv.show_invalid.setChecked(False)
        self.pv.layer_display.setCurrentIndex(self.pv.layer_display.findData('all'))
        rgba, lw, roles = self.pv.layer_styles()
        self.assertEqual(roles[a], 'active')
        self.assertEqual(roles[a + 1], 'next')
        np.testing.assert_allclose(rgba[a], to_rgba(LAYER_COLORS['active']))
        np.testing.assert_allclose(rgba[a + 1], to_rgba(LAYER_COLORS['next']))
        for i in range(a):
            st = seq.layers[i].geometric_status
            want = {rls.GEOMETRY_OK: 'ok', rls.GEOMETRY_INVALID: 'invalid'}.get(st, 'unresolved')
            self.assertEqual(roles[i], want)
        self.assertEqual(roles[a], 'active')
        self.assertTrue(all(r == 'later' for r in roles[a + 2:]))
        # the 3D collection carries exactly these colours per contour segment
        art = self.pv._layer_art
        colors = art['lines3d'].get_color()
        for seg_owner, col in zip(art['owner3d'], colors):
            np.testing.assert_allclose(col, rgba[seg_owner])
        # a valid sequence: earlier layers green
        self.generate(rls.S0_PLANAR_XY)
        self.pv.set_active_layer(6)
        _, _, roles = self.pv.layer_styles()
        self.assertEqual(set(roles[:6]), {'ok'})
        np.testing.assert_allclose(self.pv.layer_styles()[0][0], to_rgba(LAYER_COLORS['ok']))

    def test_display_modes(self):
        seq = self.generate(rls.S0_PLANAR_XY)
        a = 10
        self.pv.set_active_layer(a)
        n = len(seq.layers)
        want = {'active': {a}, 'neighbours': {a - 1, a, a + 1}, 'previous': set(range(a + 1)),
                'all': set(range(n)), 'invalid': {a}}
        for mode, visible in want.items():
            self.pv.layer_display.setCurrentIndex(self.pv.layer_display.findData(mode))
            roles = self.pv.layer_styles()[2]
            self.assertEqual({i for i, r in enumerate(roles) if r}, visible, mode)
            self.assert_in_sync()

    def test_crossing_sequence_is_flagged_and_never_hidden(self):
        seq = self.generate(rls.S2_VARIABLE_TILT, preset='crossing')
        self.assertEqual(seq.status(), rls.GEOMETRY_INVALID)
        bad = [l.index for l in seq.layers if l.geometric_status == rls.GEOMETRY_INVALID]
        self.assertTrue(bad)
        self.pv.set_active_layer(bad[0])
        self.assertIn(rls.GEOMETRY_INVALID, self.pv.status_line.text())
        self.assertIn(rls.GEOMETRY_INVALID, self.pv.layer_info.text())
        self.pv.layer_display.setCurrentIndex(self.pv.layer_display.findData('active'))
        self.pv.show_invalid.setChecked(True)
        roles = self.pv.layer_styles()[2]
        self.assertTrue(all(roles[i] in ('invalid', 'active') for i in bad))
        self.assertTrue(self.pv._layer_art['cross3d'].get_visible())
        self.assertGreater(len(self.pv._layer_art['cross3d'].get_segments()), 0)
        self.pv.layer_display.setCurrentIndex(self.pv.layer_display.findData('invalid'))
        roles = self.pv.layer_styles()[2]
        self.assertEqual({i for i, r in enumerate(roles) if r} - {self.pv.active_layer},
                         {l.index for l in seq.layers if l.geometric_status != rls.GEOMETRY_OK}
                         - {self.pv.active_layer})

    # -- views ----------------------------------------------------------------------
    def test_uv_shows_previous_layer_projected_onto_active_plane(self):
        seq = self.generate(rls.S2_VARIABLE_TILT)
        i = 22
        self.pv.set_active_layer(i)
        prev, act = seq.layers[i - 1], seq.layers[i]
        lines = [ln for ln in self.pv.ax2d.get_lines() if ln.get_label().startswith(f'L{i} (előző)')]
        self.assertEqual(len(lines), 1)
        c = prev.slice_result.contours[0]
        p2 = act.slice_result.plane.to_plane_coords(c.points)
        p2 = np.vstack([p2, p2[:1]])
        np.testing.assert_allclose(np.column_stack(lines[0].get_data()), p2, atol=1e-9)
        own = [ln for ln in self.pv.ax2d.get_lines() if ln.get_label().startswith(f'L{i + 1} #')]
        np.testing.assert_allclose(np.column_stack(own[0].get_data())[:-1],
                                   act.slice_result.contours[0].points_2d, atol=1e-12)
        self.pv.show_prev_projection.setChecked(False)
        self.assertFalse([ln for ln in self.pv.ax2d.get_lines()
                          if 'előző' in ln.get_label()])

    def test_xy_view_draws_contour_xy_of_every_layer(self):
        seq = self.generate(rls.S1_FIXED_TILT, direction=19, tilt=25.0)
        segs = self.pv._layer_art['lines_xy'].get_segments()
        owner = self.pv._layer_art['owner_xy']
        k = 0
        for l in seq.layers:
            for c in l.slice_result.contours:
                np.testing.assert_allclose(segs[k][:-1], c.points[:, :2], atol=1e-12)
                self.assertEqual(owner[k], l.index)
                k += 1
        self.assertEqual(k, len(segs))

    def test_stl_opacity_restyles_without_rebuild(self):
        self.generate(rls.S0_PLANAR_XY)
        full = self.pv.render_stats['full_3d']
        self.pv.stl_alpha_spin.setValue(70)
        self.assertAlmostEqual(self.pv._layer_art['mesh3d'].get_alpha(), 0.70)
        self.pv.stl_alpha_spin.setValue(0)
        self.assertAlmostEqual(self.pv._layer_art['mesh3d'].get_alpha(), 0.0)
        self.assertEqual(self.pv.render_stats['full_3d'], full)

    # -- control flow -----------------------------------------------------------
    def test_cancel_generation_keeps_partial_layers(self):
        self.pv.seq_step_spin.setValue(0.2)
        with mock.patch.object(rpp, 'GENERATION_BUDGET_MS', 0.0):   # one layer per tick
            self.assertTrue(self.pv.start_layer_generation())
            for _ in range(4):
                self.pv._generation_tick()
        seq = self.pv.cancel_layer_generation()
        self.assertEqual(len(seq.layers), 4)
        self.assertTrue(seq.cancelled)
        self.assertFalse(seq.complete)
        self.assertEqual(seq.status(), rls.UNRESOLVED)
        self.assertFalse(self.pv.gen_timer.isActive())
        self.assertIn('MEGSZAKÍTVA', self.pv.layer_info.text())
        self.assertTrue(self.pv.generate_button.isEnabled())
        self.assertFalse(self.pv.cancel_button.isEnabled())

    def test_slow_layer_replay(self):
        seq = self.generate(rls.S0_PLANAR_XY)
        self.pv.set_active_layer(0)
        self.pv.speed_spin.setValue(0.5)
        self.assertEqual(self.pv.timer.interval(), 2000)
        self.pv.play_button.click()
        self.assertTrue(self.pv.timer.isActive())
        for _ in range(3):
            self.pv.timer.timeout.emit()
        self.assertEqual(self.pv.active_layer, 3)
        self.assert_in_sync()
        self.pv.pause_button.click()
        self.assertFalse(self.pv.timer.isActive())
        self.pv.set_active_layer(len(seq.layers) - 1)
        self.pv.next_button.click()                       # wraps to the first layer
        self.assertEqual(self.pv.active_layer, 0)
        self.pv.prev_button.click()
        self.assertEqual(self.pv.active_layer, len(seq.layers) - 1)

    def test_model_change_and_scale_clear_the_sequence(self):
        self.generate(rls.S0_PLANAR_XY)
        self.w.mesh_scale.setValue(0.5)
        APP.processEvents()
        self.assertIsNone(self.pv.sequence)
        self.assertEqual(self.pv.view_mode, 'plane')
        self.assertFalse(self.pv.layer_spin.isEnabled())
        self.generate(rls.S0_PLANAR_XY)
        self.load(box((20.0, 20.0, 10.0)), 'kis doboz')
        self.assertIsNone(self.pv.sequence)
        rpt.settle(self.pv)
        self.assertEqual(self.pv.drawn['slice3d'][0], self.pv.state_id)

    def test_single_plane_change_leaves_layer_view(self):
        self.generate(rls.S0_PLANAR_XY)
        self.pv.set_state(z=10)
        self.assertEqual(self.pv.view_mode, 'plane')
        rpt.settle(self.pv)
        self.assertTrue(self.pv.drawn['slice3d'][0].startswith('slc-'))
        self.assertIsNotNone(self.pv.sequence)               # kept, reachable again
        self.pv.layer_spin.setValue(4)
        self.assertEqual(self.pv.view_mode, 'layers')
        self.assert_in_sync()

    def test_machine_view_not_moved_and_shows_no_workpiece(self):
        motors = self.w.machine.bed.motors.copy()
        self.generate(rls.S2_VARIABLE_TILT)
        for i in range(0, len(self.pv.sequence.layers), 3):
            self.pv.set_active_layer(i)
        np.testing.assert_array_equal(self.w.machine.bed.motors, motors)
        seen = []
        with mock.patch.object(self.w.viewer, 'render_frame',
                               side_effect=lambda *a, **k: seen.append((a, k))):
            self.w.render_scene()
        (args, kwargs), = seen
        self.assertEqual(args[1:], (None, 1.0, None, None))
        self.assertIsNone(kwargs['deposited_points'])

    def test_export_layer_sequence(self):
        seq = self.generate(rls.S2_VARIABLE_TILT, preset='crossing')
        self.pv.set_active_layer(5)
        files = self.pv.export_layer_sequence(Path(self.tmp.name) / 'exp', window_png=False)
        for key in ('layer_sequence', 'layer_metrics', 'layer_validation', 'view3d_png',
                    'uv_png', 'xy_png'):
            self.assertTrue(Path(files[key]).is_file(), key)
        data = json.loads(Path(files['layer_sequence']).read_text())
        self.assertEqual(data['sequence_id'], seq.sequence_id)
        self.assertEqual(len(data['layer_records']), len(seq.layers))
        self.assertEqual(data['gui_state']['layer_sequence']['active_layer_index'], 5)
        identity = mp.profile_identity(self.w.machine_profile)
        self.assertEqual(data['gui_state']['machine_profile_identity'], identity)
        with open(files['layer_metrics'], encoding='utf-8') as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), len(seq.layers))
        for row in rows:
            self.assertEqual(row['profile_config_id'], identity['profile_config_id'])
            self.assertEqual(row['machine_fingerprint'], identity['machine_fingerprint'])
        val = json.loads(Path(files['layer_validation']).read_text())
        self.assertEqual(val['summary']['sequence_status'], rls.GEOMETRY_INVALID)
        self.assertEqual(val['machine_profile_identity'], identity)

    def test_extrusion_parameters_shown_not_evaluated(self):
        self.assertIn('0.120 mm', self.pv.overhang_label.text())
        self.assertIn(rls.NOT_EVALUATED, self.pv.overhang_label.text())
        p = self.pv.sequence_params()
        self.assertEqual((p.extrusion.extrusion_width_mm, p.extrusion.layer_height_mm,
                          p.extrusion.max_overhang_ratio), (0.4, 0.2, 0.3))
        self.assertEqual(p.step_mm, 2.0)
        self.pv.overhang_spin.setValue(50)
        self.assertIn('0.200 mm', self.pv.overhang_label.text())
        seq = self.generate(rls.S0_PLANAR_XY)
        self.assertTrue(all(l.manufacturability_status == rls.NOT_EVALUATED
                            for l in seq.layers))

    def test_quad_workspace_intact_with_layers(self):
        self.generate(rls.S0_PLANAR_XY)
        sizes = self.w.quad.rows.sizes()
        self.w.quad.panes['slice3d'].max_button.click()
        self.assertEqual(self.w.quad.maximized, 'slice3d')
        self.w.quad.panes['slice3d'].max_button.click()
        self.assertTrue(self.w.quad.all_visible())
        self.assertEqual(self.w.quad.rows.sizes(), sizes)
        self.assert_in_sync()

    def test_close_stops_generation_and_playback(self):
        self.pv.seq_step_spin.setValue(0.2)
        self.pv.start_layer_generation()
        self.assertTrue(self.pv.gen_timer.isActive())
        self.w.close()
        self.assertFalse(self.pv.gen_timer.isActive())
        self.assertFalse(self.pv.timer.isActive())
        self.assertIsNone(self.pv.builder)


if __name__ == '__main__':
    unittest.main()
