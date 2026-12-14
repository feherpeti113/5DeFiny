"""TASK-02.7.6B.VIS-01: reference plane slicing (numpy only, loaded by file path)."""
import importlib.util
import math
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
_PATH = ROOT / 'versions' / 'v2.0.11' / 'source' / 'core' / 'slicing' / 'reference_plane_slicing.py'
_spec = importlib.util.spec_from_file_location('reference_plane_slicing_under_test', _PATH)
rps = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = rps            # dataclasses resolve annotations via sys.modules
_spec.loader.exec_module(rps)


def box(sx, sy, sz, center):
    """Closed box mesh (12 triangles, outward winding)."""
    c = np.asarray(center, dtype=float)
    h = np.array([sx, sy, sz]) / 2.0
    v = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]) * h + c
    f = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
         (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    return v, np.array(f)


def mesh_of(*parts):
    vs, fs, off = [], [], 0
    for v, f in parts:
        vs.append(v)
        fs.append(f + off)
        off += len(v)
    return rps.prepare_mesh(vertices=np.vstack(vs), faces=np.vstack(fs))


class PlaneSystemTest(unittest.TestCase):
    def test_counts_and_mapping(self):
        self.assertEqual([rps.direction_azimuth(j) for j in (1, 2, 37, 72)], [0, 5, 180, 355])
        self.assertEqual([rps.plane_azimuth(i) for i in (1, 36)], [0, 175])
        for j in range(1, 37):
            self.assertEqual(rps.plane_of_direction(j), rps.plane_of_direction(j + 36))
        self.assertEqual(rps.directions_of_plane(5), (5, 41))
        self.assertEqual(rps.direction_for_plane(7, keep_side_of=50), 43)
        t = rps.plane_table()
        self.assertEqual((len(t['planes']), len(t['directions'])), (36, 72))
        with self.assertRaises(ValueError):
            rps.direction_azimuth(73)
        with self.assertRaises(ValueError):
            rps.ReferencePlane.make(1, 95, 0)

    def test_plane_basis(self):
        for j, t in ((1, 0), (10, 30), (64, 12.5)):
            p = rps.ReferencePlane.make(j, t, 40, (1.0, 2.0))
            n, u, v = (np.asarray(x) for x in (p.normal, p.u, p.v))
            self.assertAlmostEqual(float(np.linalg.norm(n)), 1.0, places=12)
            self.assertAlmostEqual(float(n[2]), math.cos(math.radians(t)), places=12)
            self.assertAlmostEqual(float(u @ n), 0.0, places=12)
            self.assertAlmostEqual(float(v @ n), 0.0, places=12)
            self.assertEqual(p.origin, (1.0, 2.0, 40.0))


class SliceTest(unittest.TestCase):
    def setUp(self):
        self.box = mesh_of(box(40, 30, 60, (0, 0, 30)))

    def test_horizontal_and_tilted_box_perimeter_exact(self):
        r = rps.slice_at(self.box, 1, 0, 30)
        self.assertEqual((r.status, r.contour_count), (rps.VISIBLE_SLICE, 1))
        self.assertAlmostEqual(r.total_length_mm, 140.0, places=9)
        r = rps.slice_at(self.box, 1, 30, 30)
        self.assertAlmostEqual(r.total_length_mm, 2 * (40 / math.cos(math.radians(30)) + 30),
                               places=9)
        self.assertTrue(r.usable)

    def test_empty_and_degenerate(self):
        self.assertEqual(rps.slice_at(self.box, 1, 0, 70).status, rps.EMPTY_SLICE)
        r = rps.slice_at(self.box, 1, 0, 0)               # bottom face lies in the plane
        self.assertEqual(r.status, rps.DEGENERATE_SLICE)
        self.assertGreater(r.coplanar_faces, 0)
        self.assertFalse(r.usable)

    def test_multi_contour_two_towers(self):
        md = mesh_of(box(20, 20, 80, (-30, 0, 40)), box(20, 20, 80, (30, 0, 40)))
        r = rps.slice_at(md, 1, 0, 40)
        self.assertEqual((r.status, r.contour_count), (rps.MULTI_CONTOUR_SLICE, 2))
        self.assertAlmostEqual(r.total_length_mm, 160.0, places=9)

    def test_hole_nesting(self):
        # a box inside a larger box (as two shells): inner contour is a hole
        md = mesh_of(box(60, 60, 40, (0, 0, 20)), box(20, 20, 40, (0, 0, 20)))
        r = rps.slice_at(md, 1, 0, 20)
        self.assertEqual(sorted(c.nesting_depth for c in r.contours), [0, 1])

    def test_open_mesh_is_degenerate(self):
        v, f = box(40, 30, 60, (0, 0, 30))
        md = rps.prepare_mesh(vertices=v, faces=np.delete(f, [4, 5], axis=0))  # -Y side gone
        r = rps.slice_at(md, 1, 0, 30)
        self.assertEqual(r.status, rps.DEGENERATE_SLICE)
        self.assertGreater(r.open_chains, 0)

    def test_tilt_above_profile_limit_not_usable(self):
        r = rps.slice_at(self.box, 1, 30, 30, max_tilt_deg=20)
        self.assertEqual(r.status, rps.VISIBLE_SLICE)
        self.assertFalse(r.usable)

    def test_contour_points_lie_on_plane_and_json(self):
        r = rps.slice_at(self.box, 46, 25, 35)
        for c in r.contours:
            self.assertLess(float(np.max(np.abs(r.plane.signed_distance(c.points)))), 1e-9)
        j = r.to_json()
        self.assertEqual(j['status'], r.status)
        self.assertEqual(len(j['contours']), len(r.contours))


if __name__ == '__main__':
    unittest.main()
