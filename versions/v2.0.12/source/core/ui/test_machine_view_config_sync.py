"""CONFIG-SYNC-01: the fourth view draws the machine from the active profile.

Offscreen (Matplotlib viewer); the OpenGL viewer uses the same render_geometry helpers
and is checked in the real macOS run of the CONFIG-SYNC-01 script.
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
from PySide6.QtWidgets import QApplication, QSizePolicy

from core.machine import machine_geometry as mg
from core.machine import machine_profiles as mp
from core.ui import render_geometry as rg
from core.ui.main_window import MainWindow

REAL_CFG = Path(os.environ.get('FIVEAXIS_KLIPPER_CFG',
                               Path.home() / 'Downloads' / 'config' / 'printer.cfg'))
POSES = [((20.0, 20.0, 20.0), (210.0, 210.0)), ((30.0, 40.0, 50.0), (150.0, 250.0)),
         ((60.0, 45.0, 30.0), (40.0, 380.0)), ((7.0, 9.0, 12.0), (410.0, 15.0))]


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


def write_min_cfg(folder):
    p = Path(folder) / 'printer.cfg'
    p.write_text('[printer]\nkinematics: corexy\nmax_velocity: 300\nmax_accel: 3000\n'
                 '[stepper_x]\nrotation_distance: 40\nmicrosteps: 16\nposition_min: 0\n'
                 'position_max: 396\n'
                 '[stepper_y]\nrotation_distance: 40\nmicrosteps: 16\nposition_min: 0\n'
                 'position_max: 420\n'
                 '[stepper_z]\nrotation_distance: 8\nmicrosteps: 16\nposition_min: -13\n'
                 'position_max: 280\n[stepper_z1]\nrotation_distance: 8\nmicrosteps: 16\n'
                 '[stepper_z2]\nrotation_distance: 8\nmicrosteps: 16\n'
                 '[z_tilt]\nz_positions:\n    0,0\n    400,0\n    200,360\n'
                 '[include timelapse.cfg]\n')
    return p


class CameraFitTest(unittest.TestCase):
    """The OpenGL view frames the whole machine in wide, short quad panes too."""

    def test_sphere_fits_both_fields_of_view(self):
        import math
        limits = ((-33.6, 453.6), (-33.6, 453.6), (-324.0, 24.0))
        radius = 0.5 * math.dist([l for l, _ in limits], [h for _, h in limits])
        for w, h in ((880, 281), (1800, 650), (600, 600), (300, 900)):
            d = rg.fit_camera_distance(limits, 60, w, h)
            half_h = math.radians(30)
            half_v = math.atan(math.tan(half_h) * h / w)
            self.assertGreaterEqual(d * math.sin(half_h) + 1e-9, radius)
            self.assertGreaterEqual(d * math.sin(half_v) + 1e-9, radius)
            self.assertAlmostEqual(d * math.sin(min(half_h, half_v)), radius, places=9)
        # a wide, short pane needs more distance than a square one
        self.assertGreater(rg.fit_camera_distance(limits, 60, 880, 281),
                           rg.fit_camera_distance(limits, 60, 600, 600))
        self.assertAlmostEqual(rg.fit_camera_distance(limits, 60, 600, 600, 0.5),
                               0.5 * rg.fit_camera_distance(limits, 60, 600, 600))


class FourthViewTest(unittest.TestCase):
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
        self.reg = self.w.collision_world.component_geometry

    def pose(self, motors, head):
        self.w.machine.bed.set_actuators(list(motors))
        self.w.machine.set_head_xy(*head)
        self.w.render_scene()
        APP.processEvents()

    # 6 same positions as the simulator
    def test_view_uses_simulator_positions(self):
        v = self.w.viewer
        for motors, head in POSES:
            self.pose(motors, head)
            m = self.w.machine
            prim = v.kinematic_primitives
            np.testing.assert_allclose(prim['carriage_joints'], m.bed.carriage_joints())
            np.testing.assert_allclose(prim['plate_corners'], m.bed.platform_corners())
            np.testing.assert_allclose(prim['head_xy'], head)
            np.testing.assert_allclose(prim['nozzle'], m.nozzle_position())
            np.testing.assert_allclose(prim['actuator_columns'], rg.fixed_z_axis_segments(m.bed))
            state = m.bed.forward_kinematics()
            np.testing.assert_allclose(prim['plate_joints'], state.platform_joints_world)
            np.testing.assert_allclose(prim['telescopes'][:, 0], state.slider_joints_world)
            # what Matplotlib actually holds
            segs = np.asarray(v.legs_artist._segments3d)
            np.testing.assert_allclose(segs, m.bed.leg_segments())
            self.assertAlmostEqual(prim['workspace_outline'][2, 0], m.workspace_x[1])

    # 7 collision geometry == displayed geometry
    def test_drawn_parts_equal_collision_placement(self):
        v = self.w.viewer
        for motors, head in POSES:
            self.pose(motors, head)
            m = self.w.machine
            for cid, part in v.view_parts.items():
                placed, _ = self.reg.place(m, cid)
                if placed is None:
                    self.assertEqual(part.status, rg.UNKNOWN, cid)
                    self.assertFalse(part.drawn)
                    continue
                np.testing.assert_allclose(part.triangles, placed.triangles, err_msg=cid)
            np.testing.assert_allclose(v.beam_triangles, self.reg.place(m, 'corexy_beam')[0]
                                       .triangles)
            head_tris = np.vstack([self.reg.place(m, c)[0].triangles for c in rg.HEAD_PARTS])
            np.testing.assert_allclose(v.head_triangles, head_tris)
            plate = self.reg.place(m, 'build_plate')[0].triangles
            drawn_plate = np.asarray(v.plate_part_artist._vec[:3].T).reshape(-1, 3, 3)
            np.testing.assert_allclose(drawn_plate, plate)
            # the plate top face of the collision box is the kinematic plate
            top = plate.reshape(-1, 3)
            self.assertAlmostEqual(top[:, 2].max(), m.bed.platform_corners()[:, 2].max(),
                                   places=9)

    def test_missing_geometry_is_unknown(self):
        self.pose(*POSES[1])
        v = self.w.viewer
        missing = sorted(s.component_id for s in self.reg if s.status == mg.MISSING)
        self.assertEqual(sorted(v.unknown_parts), missing)
        self.assertEqual(len(missing), 7)
        text = v.part_status_label.get_text()
        self.assertIn('UNKNOWN', text)
        self.assertIn('z_carriage_1–3', text)
        self.assertIn('telescope_1–3', text)
        self.assertFalse(v.view_parts['machine_frame'].drawn)
        self.assertIn('7 UNKNOWN', self.w.machine_model_status.text())

    def test_legacy_profile_keeps_old_drawing(self):
        self.assertTrue(self.w.set_machine_profile(mp.LEGACY))
        self.w.render_scene()
        v = self.w.viewer
        self.assertEqual(v.view_parts, {})
        self.assertEqual(v.beam_triangles.shape[0], 0)
        self.assertEqual(v.head_triangles.shape[0], 0)        # no registry: generic cone
        self.assertEqual(len(v.head_artist._segslices), 8)    # the 8 cone triangles
        self.assertIn('legacy', self.w.machine_model_status.text())

    # Klipper import in the GUI (read-only)
    def test_klipper_load_shows_comparison_without_new_window(self):
        before = [t for t in APP.topLevelWidgets() if t.isVisible()]
        ident = mp.profile_identity(self.w.machine_profile)
        motors = self.w.machine.bed.motors.copy()
        cfg = write_min_cfg(self.tmp.name)
        text = cfg.read_text()
        rep = self.w.load_klipper_config(cfg)
        APP.processEvents()
        self.assertEqual(cfg.read_text(), text)                    # nothing written
        self.assertEqual([t for t in APP.topLevelWidgets() if t.isVisible()], before)
        self.assertEqual(rep.import_status, 'INCOMPLETE')
        self.assertIn('timelapse.cfg', self.w.klipper_summary.text())
        self.assertIn('fizikai végrehajtás: NOT_ESTABLISHED', self.w.klipper_summary.text())
        self.assertIn('szinkron: SYNC_INCOMPLETE', self.w.klipper_summary.text())
        self.assertIn('Klippertől független', self.w.klipper_summary.text())
        self.assertIn('fizikai végrehajtásra NEM igazolt', self.w.machine_model_status.text())
        details = self.w.klipper_details.toPlainText()
        self.assertIn('EXPECTED_CONFIG_DIFFERENCE', details)
        self.assertIn('(DIFFERENT)', details)                       # raw status kept
        self.assertEqual(mp.profile_identity(self.w.machine_profile), ident)
        np.testing.assert_array_equal(self.w.machine.bed.motors, motors)
        self.assertIs(self.w.quad.panes['machine'].content, self.w.viewer)
        self.assertTrue(self.w.quad.all_visible())
        # per profile, never merged
        self.assertTrue(self.w.set_machine_profile(mp.LEGACY))
        self.assertEqual(self.w.klipper_sync.profile, mp.LEGACY)
        self.assertTrue(self.w.set_machine_profile(mp.CONFIG_V1_2))
        self.assertEqual(self.w.klipper_sync.profile, mp.CONFIG_V1_2)

    # rev1 requirement 5: the virtual motion never depends on the Klipper kinematics
    def test_virtual_motion_independent_of_klipper(self):
        w = self.w
        ranges = {n: (sp.minimum(), sp.maximum()) for n, sp in w.axis_spins.items()}
        seq = [('X', 150.0), ('Y', 250.0), ('Z1', 30.0), ('Z2', 40.0), ('Z3', 50.0)]

        def run():
            for name, value in seq:
                w.axis_spins[name].setValue(value)
            APP.processEvents()
            return (w.machine.bed.motors.copy(), (w.machine.head.x, w.machine.head.y),
                    w.machine.nozzle_position().copy(), w._motion_allowed())
        base = run()
        # a cfg that contradicts the profile everywhere (XY, Z range, z_positions)
        cfg = Path(self.tmp.name) / 'contra'
        cfg.mkdir()
        (cfg / 'printer.cfg').write_text(
            write_min_cfg(cfg).read_text().replace('position_max: 396', 'position_max: 100')
            .replace('position_min: -13', 'position_min: 0').replace('position_max: 280',
                                                                     'position_max: 5')
            .replace('    0,0\n    400,0', '    -50,-50\n    600,10'))
        rep = w.load_klipper_config(cfg / 'printer.cfg')
        self.assertFalse(rep.virtual_motion_depends_on_klipper)
        self.assertEqual(rep.row('stepper_x.position_min/max').interpretation,
                         'EXPECTED_CONFIG_DIFFERENCE')
        w.axis_spins['X'].setValue(20.0)
        w.axis_spins['Z1'].setValue(12.0)
        after = run()
        np.testing.assert_allclose(after[0], base[0])
        np.testing.assert_allclose(after[1], base[1])
        np.testing.assert_allclose(after[2], base[2])
        self.assertTrue(after[3])
        self.assertEqual({n: (sp.minimum(), sp.maximum()) for n, sp in w.axis_spins.items()},
                         ranges)
        self.assertGreater(w.machine.head.x, 100.0)               # beyond the Klipper X max

    def test_status_label_never_widens_the_window(self):
        self.assertEqual(self.w.machine_model_status.sizePolicy().horizontalPolicy(),
                         QSizePolicy.Ignored)
        self.w.load_klipper_config(write_min_cfg(self.tmp.name))
        self.assertIn('UNKNOWN', self.w.machine_model_status.toolTip())
        self.assertIn('telescope_3', self.w.machine_model_status.toolTip())

    def test_bad_file_is_reported(self):
        self.assertIsNone(self.w.load_klipper_config(Path(self.tmp.name) / 'nincs.cfg'))
        self.assertIn('Nem olvasható', self.w.klipper_summary.text())
        self.assertIsNone(self.w.klipper_sync)

    @unittest.skipUnless(REAL_CFG.is_file(), 'a feltöltött printer.cfg nincs meg')
    def test_uploaded_config_in_gui(self):
        rep = self.w.load_klipper_config(REAL_CFG)
        self.assertEqual(rep.motion_safety, 'NOT_ESTABLISHED')
        self.assertEqual(rep.row('stepper_y.position_min/max').status, 'DIFFERENT')
        self.assertEqual(rep.row('stepper_y.position_min/max').interpretation,
                         'EXPECTED_CONFIG_DIFFERENCE')
        self.assertEqual(rep.config_sync_status, 'SYNC_INCOMPLETE')


if __name__ == '__main__':
    unittest.main()
