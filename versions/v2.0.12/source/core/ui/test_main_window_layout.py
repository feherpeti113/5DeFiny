"""GUI-LAYOUT-01: 1 + 3 view layout, slice controls in a right sidebar, window fitted to
the screen. Runs headless (``QT_QPA_PLATFORM=offscreen``) in the gui suite."""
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

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core.machine import machine_profiles as mp
from core.ui import main_window as mw
from core.ui import quad_workspace as qw
from core.ui.main_window import MainWindow
from core.ui.reference_plane_preview import ReferencePlanePreview


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


class LayoutTest(unittest.TestCase):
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
        self.q = self.w.quad

    def geo(self, name):
        return self.q.panes[name].geometry()

    def test_default_is_one_large_plus_three_in_a_column(self):
        self.assertEqual(self.q.mode, qw.LAYOUT_FOCUS)
        self.assertEqual(self.w.layout_selector.currentData(), qw.LAYOUT_FOCUS)
        main = self.geo(self.q.main)
        side = [self.geo(n) for n in self.q.side_order()]
        self.assertEqual(len(side), 3)
        self.assertTrue(self.q.all_visible())
        for g in side:
            self.assertGreater(main.width(), 2 * g.width())
            self.assertGreater(main.height(), 2.5 * g.height())
            self.assertGreater(g.x(), main.right())          # column right of the main view
        self.assertEqual(len({g.x() for g in side}), 1)       # one column
        ys = sorted(g.y() for g in side)
        self.assertTrue(all(b > a for a, b in zip(ys, ys[1:])))

    def test_click_on_a_small_view_moves_it_to_the_large_place(self):
        old = self.q.main
        target = self.q.side_order()[1]
        content = self.q.panes[target].content
        QTest.mouseClick(content, Qt.LeftButton, Qt.NoModifier, QPoint(10, 10))
        APP.processEvents()
        self.assertEqual(self.q.main, target)
        self.assertIn(old, self.q.side_order())
        self.assertGreater(self.geo(target).width(), 2 * self.geo(old).width())
        # the views were only moved, never re-parented (OpenGL contexts survive)
        self.assertIs(content.parentWidget(), self.q.panes[target])
        self.assertIs(self.q.panes[target].parentWidget(), self.q)
        # a click into the LARGE view does not swap anything
        QTest.mouseClick(content, Qt.LeftButton, Qt.NoModifier, QPoint(10, 10))
        APP.processEvents()
        self.assertEqual(self.q.main, target)

    def test_every_view_can_become_main(self):
        for name in qw.PANE_ORDER:
            self.q.set_main(name)
            APP.processEvents()
            self.assertEqual(self.q.main, name)
            self.assertFalse(self.q.panes[name].small)
            self.assertTrue(all(self.q.panes[n].small for n in self.q.side_order()))

    def test_two_by_two_still_available(self):
        self.w.layout_selector.setCurrentIndex(self.w.layout_selector.findData(qw.LAYOUT_GRID))
        APP.processEvents()
        self.assertEqual(self.q.mode, qw.LAYOUT_GRID)
        ws = [self.geo(n).width() for n in qw.PANE_ORDER]
        hs = [self.geo(n).height() for n in qw.PANE_ORDER]
        self.assertLessEqual(max(ws) - min(ws), 2)
        self.assertLessEqual(max(hs) - min(hs), 2)
        self.assertFalse(any(p.small for p in self.q.panes.values()))
        self.q.set_layout_mode(qw.LAYOUT_FOCUS)
        APP.processEvents()
        self.assertEqual(self.w.layout_selector.currentData(), qw.LAYOUT_FOCUS)

    def test_maximize_and_restore_keep_the_proportions(self):
        sizes = self.q.rows.sizes()
        self.q.panes['uv'].max_button.click()
        APP.processEvents()
        self.assertEqual(self.q.maximized, 'uv')
        self.assertEqual(self.geo('uv').size(), self.q.size())
        self.assertFalse(self.q.panes['machine'].isVisible())
        self.q.panes['uv'].max_button.click()
        APP.processEvents()
        self.assertTrue(self.q.all_visible())
        self.assertEqual(self.q.rows.sizes(), sizes)

    def test_slice_controls_in_a_right_sidebar(self):
        pv = self.w.reference_plane_preview
        self.assertIs(self.w.slice_sidebar.widget(), pv)
        self.assertIs(pv.panel, pv)
        self.assertTrue(self.w.slice_sidebar.isVisible())
        sizes = self.w.workspace_split.sizes()
        self.assertGreater(sizes[0], sizes[1])
        self.assertGreaterEqual(sizes[1], pv.minimumSizeHint().width())   # never clipped
        self.assertGreater(self.w.slice_sidebar.mapTo(self.w, QPoint(0, 0)).x(),
                           self.q.mapTo(self.w, QPoint(0, 0)).x())
        self.assertLessEqual(pv.minimumSizeHint().width(), 330)
        for key in ('plane', 'play', 'layers', 'layer_view', 'status'):
            self.assertIn(key, pv.panel_groups)
        # GUI-01.1: the display toggles are settings (Beállítások → Megjelenítés)
        self.assertNotIn('display', pv.panel_groups)
        self.assertTrue(self.w.settings_dialog.pages['rendering'].isAncestorOf(pv.show_rose))
        # the same widgets, only re-arranged
        for w in (pv.generate_button, pv.layer_spin, pv.tilt_spin, pv.play_button):
            self.assertTrue(pv.isAncestorOf(w))
        self.w.slice_sidebar_toggle.click()
        APP.processEvents()
        self.assertFalse(self.w.slice_sidebar.isVisible())
        self.assertTrue(self.q.all_visible())
        self.w.slice_sidebar_toggle.click()
        APP.processEvents()
        self.assertTrue(self.w.slice_sidebar.isVisible())

    def test_window_never_forced_wider_than_a_laptop_screen(self):
        self.assertLessEqual(self.w.minimumSizeHint().width(), 900)
        long = 'x' * 400
        self.w.reference_plane_preview.layer_info.setText(long)
        self.w.reference_plane_preview.status_line.setText(long)
        APP.processEvents()
        self.assertLessEqual(self.w.minimumSizeHint().width(), 900)

    def test_fit_to_screen_uses_85_to_90_percent(self):
        avail = self.w.screen().availableGeometry()
        w, h = self.w.fit_to_screen()
        self.assertEqual(mw.SCREEN_FRACTION, 0.88)
        self.assertLessEqual(w, int(avail.width() * 0.90))
        self.assertLessEqual(h, int(avail.height() * 0.90))
        self.assertGreaterEqual(w, min(int(avail.width() * 0.85), avail.width()))
        self.assertTrue(avail.contains(self.w.frameGeometry().center()))

    def test_no_standalone_preview_window_any_more(self):
        pv = ReferencePlanePreview()
        self.addCleanup(pv.deleteLater)
        self.assertEqual(pv.windowTitle(), '')          # never its own titled window
        self.assertFalse(hasattr(pv, 'embedded'))
        self.assertIn('status', pv.panel_groups)
        self.assertEqual(len(self.w.findChildren(ReferencePlanePreview)), 1)


if __name__ == '__main__':
    unittest.main()
