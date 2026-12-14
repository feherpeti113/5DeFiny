"""TASK-02.7.6B.VIS-01 / VIS-02: reference plane slicing views.

VIS-01 (standalone preview) and VIS-02 (the single-window 2 × 2 workspace of the main
window). Runs headless (``QT_QPA_PLATFORM=offscreen``) in the gui suite, where the
machine view is the Matplotlib (CPU) viewer.
"""
import math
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
from PySide6.QtWidgets import QApplication

from core.machine import machine_profiles as mp
from core.slicing import reference_plane_slicing as rps
from core.ui import reference_plane_preview as rpp
from core.ui.main_window import MainWindow
from core.ui.reference_plane_preview import ReferencePlanePreview

PROJECT_ROOT = SOURCE_ROOT.parents[2]
SPHERE = PROJECT_ROOT / 'tests' / 'fixtures' / 'modellsphere.stl'


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


_BOX_FACES = np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
                       (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)])


def _box_parts(size, center):
    h = np.asarray(size, dtype=float) / 2.0
    v = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]) * h + center
    return v, _BOX_FACES


def _trimesh(v, f):
    import trimesh                     # the main window's own checks need a real mesh
    return trimesh.Trimesh(vertices=v, faces=f, process=False)


def box(size=(40.0, 30.0, 60.0)):
    v, f = _box_parts(size, [0, 0, size[2] / 2.0])
    return _trimesh(v, f)


def two_towers():
    a, fa = _box_parts((20, 20, 80), [-30, 0, 40])
    b, fb = _box_parts((20, 20, 80), [30, 0, 40])
    return _trimesh(np.vstack([a, b]), np.vstack([fa, fb + 8]))


def settle(pv, seconds=60):
    """ADAPT-01.6: the main window computes the section beside the event loop."""
    end = time.monotonic() + seconds
    while pv.section_pending:
        if time.monotonic() > end:
            raise AssertionError('a metszet nem készült el')
        APP.processEvents()
        time.sleep(0.001)


class HereWorker:
    """The section in this process (in the job's thread), where a test can watch it."""
    pid = None

    def compute(self, request, dropped):
        return request.compute()

    def kill(self):
        pass


def contour_lines(ax):
    """Plotted contour lines (labelled; helper lines start with '_')."""
    return [ln for ln in ax.get_lines() if not ln.get_label().startswith('_')]


# ---------------------------------------------------------------------------
# VIS-01: standalone preview (kept compatible; ranges follow VIS-02)
# ---------------------------------------------------------------------------

class PreviewWindowTest(unittest.TestCase):
    def make(self, mesh=None):
        w = ReferencePlanePreview(box() if mesh is None else mesh, 'box')
        self.addCleanup(w.deleteLater)
        return w

    def test_controls_and_ranges(self):
        w = self.make()
        self.assertTrue(w.isWindow())                     # standalone diagnostic window
        self.assertEqual((w.plane_spin.minimum(), w.plane_spin.maximum()), (1, 36))
        self.assertEqual((w.direction_spin.minimum(), w.direction_spin.maximum()), (1, 72))
        self.assertEqual((w.azimuth_spin.minimum(), w.azimuth_spin.maximum(),
                          w.azimuth_spin.singleStep()), (0, 355, 5))
        self.assertEqual((w.z_spin.minimum(), w.z_spin.maximum(), w.z_spin.singleStep()),
                         (0, 300, 2))
        self.assertEqual((w.tilt_spin.minimum(), w.tilt_spin.maximum()), (0.0, 30.0))
        for cb in (w.show_contour, w.show_plane, w.show_normal):
            self.assertTrue(cb.isChecked())

    def test_slice_is_shown_with_status(self):
        w = self.make()
        w.set_state(direction=1, tilt=0, z=30)
        st = w.status_text()
        self.assertEqual(st['status'], rps.VISIBLE_SLICE)
        self.assertEqual(st['contours'], '1')
        self.assertEqual(st['length'], '140.00 mm')
        self.assertEqual(st['empty'], 'nem')
        self.assertEqual(st['usable'], 'igen')
        self.assertTrue(w.ax3d.collections)               # model, plane, contour artists
        self.assertEqual(len(contour_lines(w.ax2d)), 1)    # U–V contour

    def test_empty_and_degenerate_are_reported(self):
        w = self.make()
        w.set_state(z=70)
        self.assertEqual(w.status_text()['status'], rps.EMPTY_SLICE)
        self.assertTrue(w.status_text()['empty'].startswith('igen'))
        w.set_state(z=0)
        self.assertEqual(w.status_text()['status'], rps.DEGENERATE_SLICE)
        self.assertNotEqual(w.status_text()['warning'], '–')

    def test_plane_direction_azimuth_stay_in_sync(self):          # VIS-02 check 10
        w = self.make()
        w.direction_spin.setValue(50)
        self.assertEqual((w.plane_spin.value(), w.azimuth_spin.value()), (14, 245))
        w.plane_spin.setValue(3)
        self.assertEqual(w.direction_spin.value(), 39)    # same (second) half kept
        self.assertEqual(w.azimuth_spin.value(), 190)
        w.azimuth_spin.setValue(90)
        self.assertEqual((w.direction_spin.value(), w.plane_spin.value()), (19, 19))
        w.z_spin.setValue(47)
        self.assertEqual(w.z_spin.value(), 48)            # 2 mm steps

    def test_stepping_and_play_pause(self):
        w = self.make()
        w.set_state(direction=72, tilt=10, z=30)
        w.step_mode.setCurrentIndex(w.step_mode.findData('direction'))
        w.step(+1)
        self.assertEqual(w.state()['direction_index'], 1)            # wraps around
        w.step_mode.setCurrentIndex(w.step_mode.findData('plane'))
        w.step(-1)
        self.assertEqual(w.state()['plane_index'], 36)
        w.step_mode.setCurrentIndex(w.step_mode.findData('z'))
        w.step(+1)
        self.assertEqual(w.state()['z_level_mm'], 32.0)
        w.play_button.click()
        self.assertTrue(w.timer.isActive())
        w.speed_spin.setValue(5.0)
        self.assertEqual(w.timer.interval(), 200)
        w.pause_button.click()
        self.assertFalse(w.timer.isActive())
        w.reset_view()
        self.assertEqual((w.ax3d.elev, w.ax3d.azim), rpp.DEFAULT_CAMERA)

    def test_export_writes_views_and_json(self):
        w = self.make()
        with tempfile.TemporaryDirectory() as tmp:
            files = w.export_current(tmp, 'x')
            self.assertEqual(set(files), {'window_png', 'view3d_png', 'uv_png', 'xy_png',
                                          'json'})
            for p in files.values():
                self.assertTrue(Path(p).is_file() and Path(p).stat().st_size > 0, p)


# ---------------------------------------------------------------------------
# VIS-02: single window, 2 × 2 workspace
# ---------------------------------------------------------------------------

class QuadWindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
        env['FIVEAXIS_LEARNING_DB'] = str(Path(self.tmp.name) / 'learning.sqlite')
        with mock.patch.dict(os.environ, env, clear=True):
            self.w = MainWindow(machine_profile=mp.CONFIG_V1_2)
        self.addCleanup(self.w.deleteLater)
        self.w.resize(1400, 900)
        self.w.show()
        APP.processEvents()
        self.pv = self.w.reference_plane_preview

    def load(self, mesh, name='test'):
        self.w._loading_model_name = name
        self.w._replace_model(mesh)
        APP.processEvents()

    def visible_top_levels(self):
        return [t for t in APP.topLevelWidgets() if t.isVisible()]

    # 1
    def test_no_separate_window(self):
        before = self.visible_top_levels()
        timer = self.pv.timer
        for _ in range(2):
            self.assertIs(self.w.open_reference_plane_preview(), self.pv)
            # GUI-01.2: the pane's own ⤢ replaces the former 'Nézetek' restore button
            self.w.quad.panes['slice3d'].max_button.click()
            APP.processEvents()
            self.assertEqual(self.w.quad.maximized, 'slice3d')
            self.w.quad.panes['slice3d'].max_button.click()
            APP.processEvents()
            self.assertIsNone(self.w.quad.maximized)
        self.assertEqual(self.visible_top_levels(), before)
        self.assertFalse(self.pv.isWindow())
        self.assertIs(self.pv.window(), self.w)
        self.assertIs(self.pv.timer, timer)
        self.assertEqual(len(self.w.findChildren(ReferencePlanePreview)), 1)

    # 2
    def test_four_views_visible_at_once(self):
        self.assertTrue(self.w.quad.all_visible())
        panes = self.w.quad.panes
        self.assertIs(panes['slice3d'].content, self.pv.canvas3d)
        self.assertIs(panes['uv'].content, self.pv.canvas_uv)
        self.assertIs(panes['xy'].content, self.pv.canvas_xy)
        self.assertIs(panes['machine'].content, self.w.viewer)
        for name, pane in panes.items():
            self.assertTrue(pane.content.isVisible(), name)
            self.assertTrue(pane.title.text(), name)
        # the sidebar is collapsed by default and can be shown again
        self.assertFalse(self.w.sidebar_scroll.isVisible())
        self.w.sidebar_toggle.click()
        self.assertTrue(self.w.sidebar_scroll.isVisible())
        self.assertTrue(self.w.quad.all_visible())

    # 3 and 4
    def test_one_slice_per_state_change_shared_by_three_views(self):
        self.load(box())
        settle(self.pv)
        self.pv.section_worker = HereWorker()
        calls = []
        real = rps.slice_mesh            # the view cuts through the section service (ADAPT-01.5)

        def counting(*a, **k):
            calls.append(a[1])
            return real(*a, **k)

        with mock.patch.object(rpp.rps, 'slice_mesh', side_effect=counting):
            for change in (lambda: self.pv.set_state(direction=10, tilt=15, z=30),
                           lambda: self.pv.plane_spin.setValue(20),
                           lambda: self.pv.direction_spin.setValue(5),
                           lambda: self.pv.azimuth_spin.setValue(90),
                           lambda: self.pv.tilt_spin.setValue(20.0),
                           lambda: self.pv.z_spin.setValue(40),
                           lambda: self.pv.step(+1)):
                n = len(calls)
                change()
                settle(self.pv)
                self.assertEqual(len(calls), n + 1)
                ids = set(self.pv.drawn.values())
                self.assertEqual(ids, {(self.pv.state_id, id(self.pv.result))})
                self.assertEqual(set(self.pv.drawn), {'slice3d', 'uv', 'xy'})
            n = len(calls)
            for display_only in (lambda: self.pv.show_plane.setChecked(False),
                                 lambda: self.pv.show_contour.setChecked(False),
                                 lambda: self.pv.show_rose.setChecked(False),
                                 self.pv.reset_view,
                                 lambda: self.w.resize(1200, 800),
                                 lambda: self.w.quad.maximize('uv'),
                                 self.w.quad.restore,
                                 lambda: self.pv.step_mode.setCurrentIndex(2)):
                display_only()
                APP.processEvents()
            self.assertEqual(len(calls), n)

    # 5
    def test_uv_contour_true_size(self):
        self.load(box())
        self.pv.set_state(direction=1, tilt=0, z=30)
        settle(self.pv)
        uv = self.pv.result.contours[0].points_2d
        np.testing.assert_allclose(np.ptp(uv, axis=0), [40.0, 30.0], atol=1e-9)
        self.pv.set_state(direction=1, tilt=30, z=30)
        settle(self.pv)
        uv = self.pv.result.contours[0].points_2d
        np.testing.assert_allclose(np.ptp(uv, axis=0),
                                   [40.0 / math.cos(math.radians(30)), 30.0], atol=1e-9)
        line = contour_lines(self.pv.ax2d)[0]
        np.testing.assert_allclose(line.get_xydata()[:-1], uv)           # drawn = data
        np.testing.assert_allclose(line.get_xydata()[-1], uv[0])         # closed
        self.assertEqual(self.pv.ax2d.get_aspect(), 1.0)                 # equal u/v scale
        self.assertIn('kontúr', self.pv.ax2d.get_title())

    # 6
    def test_xy_points_are_first_two_coordinates_of_3d_contour(self):
        self.load(two_towers())
        self.pv.set_state(direction=19, tilt=30, z=40)
        settle(self.pv)
        r = self.pv.result
        self.assertEqual(r.status, rps.MULTI_CONTOUR_SLICE)
        lines = contour_lines(self.pv.ax_xy)
        self.assertEqual(len(lines), len(r.contours))
        for i, (line, c) in enumerate(zip(lines, r.contours)):
            np.testing.assert_array_equal(line.get_xydata()[:-1], c.points[:, :2])
            np.testing.assert_array_equal(line.get_xydata()[-1], c.points[0, :2])
            self.assertEqual(line.get_color(), rpp.CONTOUR_COLORS[i])
            self.assertEqual(contour_lines(self.pv.ax2d)[i].get_color(), rpp.CONTOUR_COLORS[i])
            self.assertTrue(line.get_label().startswith(f'#{i + 1} '))
        self.assertEqual(self.pv.ax_xy.get_aspect(), 1.0)

    def test_open_contour_is_not_closed_in_xy_and_uv(self):
        v, f = _box_parts((40, 30, 60), [0, 0, 30])
        self.load(_trimesh(v, np.delete(f, [4, 5], axis=0)))   # one side missing
        self.pv.set_state(direction=1, tilt=0, z=30)
        settle(self.pv)
        c = self.pv.result.contours[0]
        self.assertFalse(c.closed)
        np.testing.assert_array_equal(contour_lines(self.pv.ax_xy)[0].get_xydata(),
                                      c.points[:, :2])
        self.assertEqual(contour_lines(self.pv.ax2d)[0].get_linestyle(), '--')

    # 7
    def test_machine_view_has_no_stl_or_path(self):
        from core.mesh_io import load_stl
        self.load(load_stl(SPHERE), 'modellsphere.stl')
        seen = []
        real = self.w.viewer.render_frame

        def capture(*a, **k):
            seen.append((a, k))
            return real(*a, **k)

        with mock.patch.object(self.w.viewer, 'render_frame', side_effect=capture):
            self.w.render_scene()
        (args, kwargs), = seen
        self.assertIs(args[0], self.w.machine)
        self.assertEqual(args[1:], (None, 1.0, None, None))
        self.assertEqual(kwargs, dict(collision_report=None, deposited_points=None,
                                      support_points=None, active_local_point=None))
        v = self.w.viewer
        self.assertEqual(len(v.mesh_artist.get_paths()), 0)
        for artist in (v.perimeter_artist, v.infill_artist, v.travel_artist,
                       v.support_path_artist, v.collision_artist, v.future_collision_artist):
            self.assertEqual(len(artist.get_segments()), 0)
        # the machine geometry itself is drawn (beam of config-v1.2)
        self.assertGreater(len(v.beam_triangles), 0)
        # the machine state is not changed by the slice views
        motors = self.w.machine.bed.motors.copy()
        self.pv.set_state(direction=40, tilt=30, z=70)
        settle(self.pv)
        np.testing.assert_array_equal(self.w.machine.bed.motors, motors)

    def test_machine_view_shows_the_cube_only_during_the_cube_test(self):
        # v2.0.12: no classic view – an STL is never drawn on the machine; the GUI cube
        # test draws its cube and sample path into the machine view.
        self.assertFalse(hasattr(self.w, 'classic_mode_toggle'))
        self.load(box())
        seen = []
        with mock.patch.object(self.w.viewer, 'render_frame',
                               side_effect=lambda *a, **k: seen.append(a)):
            self.w.render_scene()
            self.assertIsNone(seen[-1][1])
            self.w.load_calibration_cube()
            self.w.render_scene()
        self.assertIs(seen[-1][1], self.w.mesh)
        self.assertIs(seen[-1][3], self.w.segments)
        self.assertTrue(self.w.segments)

    # 8
    def test_model_change_and_scale_update_every_view(self):
        self.load(box(), 'box')
        self.pv.set_state(direction=1, tilt=0, z=30)
        settle(self.pv)
        first = (self.pv.model_id, self.pv.state_id)
        self.assertAlmostEqual(self.pv.result.total_length_mm, 140.0, places=9)
        self.w.mesh_scale.setValue(0.5)
        settle(self.pv)
        np.testing.assert_allclose(np.ptp(self.pv.mesh_data.bounds, axis=0), [20, 15, 30])
        # z = 30 is now the top face of the scaled box: plane on a face → DEGENERATE
        self.assertEqual(self.pv.result.status, rps.DEGENERATE_SLICE)
        self.pv.set_state(z=10)
        settle(self.pv)
        self.assertAlmostEqual(self.pv.result.total_length_mm, 70.0, places=9)
        self.assertNotEqual(self.pv.model_id, first[0])
        self.assertEqual(set(self.pv.drawn.values()), {(self.pv.state_id, id(self.pv.result))})
        self.load(two_towers(), 'towers')
        self.pv.set_state(z=40)
        settle(self.pv)
        self.assertEqual(self.pv.result.status, rps.MULTI_CONTOUR_SLICE)
        self.assertEqual(len(contour_lines(self.pv.ax_xy)), 2)
        self.assertIn('towers', self.pv.model_label.text())

    # 9
    def test_empty_slice_and_model_removal_leave_no_old_contour(self):
        self.load(box())
        self.pv.set_state(direction=1, tilt=0, z=30)
        settle(self.pv)
        self.assertEqual(len(contour_lines(self.pv.ax2d)), 1)
        self.pv.set_state(z=300)
        settle(self.pv)
        self.assertEqual(self.pv.result.status, rps.EMPTY_SLICE)
        for ax in (self.pv.ax2d, self.pv.ax_xy):
            self.assertEqual(contour_lines(ax), [])
            self.assertIsNone(ax.get_legend())
        self.assertEqual([c for c in self.pv.ax3d.collections
                          if getattr(c, '_linewidths', [0])[0] == 2.4], [])
        self.load(None)
        self.assertIsNone(self.pv.result)
        self.assertIsNone(self.pv.mesh_data)
        for ax in (self.pv.ax3d, self.pv.ax2d, self.pv.ax_xy):
            self.assertEqual(contour_lines(ax), [])
            self.assertEqual(len(ax.collections), 0)
        self.assertEqual(self.pv.status_text()['status'], '–')

    # 11
    def test_cpu_fallback_stays_embedded(self):
        before = self.visible_top_levels()
        registry = self.w.viewer.machine_parts
        old = self.w.viewer
        self.w._switch_to_cpu_viewer(RuntimeError('GL nem elérhető (teszt)'))
        APP.processEvents()
        new = self.w.viewer
        self.assertIsNot(new, old)
        self.assertIs(self.w.quad.panes['machine'].content, new)
        self.assertIs(new.parentWidget(), self.w.quad.panes['machine'])
        self.assertIs(new.machine_parts, registry)
        self.assertTrue(new.isVisible())
        self.assertEqual(self.visible_top_levels(), before)
        self.w.render_scene()                                   # renders in the pane
        self.w.change_view('Teljes gép')                        # camera control works
        self.assertEqual(new.view_name, 'Teljes gép')

    def test_maximize_and_restore(self):
        sizes = self.w.quad.rows.sizes()
        self.w.quad.panes['xy'].max_button.click()
        self.assertEqual(self.w.quad.maximized, 'xy')
        self.assertTrue(self.w.quad.panes['xy'].isVisible())
        self.assertFalse(self.w.quad.panes['machine'].isVisible())
        self.w.quad.panes['xy'].max_button.click()
        self.assertIsNone(self.w.quad.maximized)
        self.assertTrue(self.w.quad.all_visible())
        self.assertEqual(self.w.quad.rows.sizes(), sizes)

    # 12
    def test_timer_not_left_running_on_close(self):
        self.load(box())
        self.pv.play_button.click()
        self.assertTrue(self.pv.timer.isActive())
        self.w.close()
        self.assertFalse(self.pv.timer.isActive())

    def test_profile_untouched(self):
        before = mp.profile_identity(self.w.machine_profile)
        self.load(box())
        for d in (1, 19, 37, 55):
            self.pv.set_state(direction=d, tilt=30, z=30)
            settle(self.pv)
        self.assertEqual(mp.profile_identity(self.w.machine_profile), before)
        self.assertEqual(before['machine_profile'], mp.CONFIG_V1_2)


if __name__ == '__main__':
    unittest.main()
