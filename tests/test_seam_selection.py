"""TASK-MATH-07: deterministic, geometry-order-invariant planar seam selection."""

from pathlib import Path
import re
import sys
import unittest

import numpy as np
import trimesh

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    from core import slicer
    from core.slicing import seam_selection as seam
    from core.slicing.planar_contours import connect_segments

SQUARE = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]


def closed(points):
    return [np.array(p, dtype=float) for p in (*points, points[0])]


def area(xy):
    xy = np.asarray(xy, dtype=float)
    return 0.5 * float(np.sum(xy[:, 0] * np.roll(xy[:, 1], -1) - np.roll(xy[:, 0], -1) * xy[:, 1]))


def synthetic_mesh():
    box = trimesh.creation.box
    outer = box((20, 10, 2))
    side = box((4, 4, 2))
    side.apply_translation((30, 0, 0))
    ring = trimesh.creation.annulus(3, 6, 2, sections=24)
    ring.apply_translation((0, 20, 0))
    inner = trimesh.creation.annulus(1, 2, 2, sections=12)
    inner.apply_translation((0, 20, 0))
    return trimesh.util.concatenate([outer, side, ring, inner])


def mesh_variants(mesh, seed=3):
    rng = np.random.default_rng(seed)
    v, f = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    perm = rng.permutation(len(v))
    inv = np.argsort(perm)
    return {
        'original': mesh,
        'faces': trimesh.Trimesh(v, f[rng.permutation(len(f))], process=False),
        'rotation1': trimesh.Trimesh(v, np.roll(f, 1, axis=1), process=False),
        'rotation2': trimesh.Trimesh(v, np.roll(f, 2, axis=1), process=False),
        'vertices': trimesh.Trimesh(v[perm], inv[f], process=False),
        'combined': trimesh.Trimesh(v[perm], np.roll(inv[f], 1, axis=1)[
            rng.permutation(len(f))], process=False),
    }


def perimeters(mesh, **kw):
    segments = slicer.generate_planar_segments(
        mesh, layer_height=0.5, include_infill=kw.pop('include_infill', False),
        path_step_mm=1e9, tool_tilt_deg=0.0, **kw)
    return segments, [s for s in segments if s.kind == 'external_perimeter']


def signature(segments):
    return [(s.kind, s.layer_id, s.island_id,
             tuple((p.x, p.y, p.z, p.e) for p in s.points)) for s in segments]


class KernelTest(unittest.TestCase):
    def test_lexicographic_first_seam_is_rotation_and_reversal_invariant(self):
        ring = [(3.0, 1.0), (5.0, 2.0), (4.0, 6.0), (1.0, 5.0), (1.0, 2.0)]
        expected = (1.0, 2.0)
        for k in range(len(ring)):
            for candidate in (ring[k:] + ring[:k], (ring[k:] + ring[:k])[::-1]):
                paths, seams, last = seam.select_layer_seams([closed(candidate)])
                self.assertEqual(tuple(paths[0][0]), expected)
                self.assertEqual(tuple(paths[0][-1]), expected)
                self.assertEqual(last, expected)

    def test_nearest_vertex_exact_tie_uses_coordinates_not_index(self):
        ring = np.array([(1.0, 0.0), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0)])
        for k in range(4):
            rotated = np.roll(ring, k, axis=0)
            index = seam.nearest_vertex(rotated, (0.0, 0.0))
            self.assertEqual(tuple(rotated[index]), (-1.0, 0.0))

    def test_float_rounded_mirror_tie_is_resolved_exactly(self):
        # 0.1 and 0.7 mirror around 0.4 in exact real arithmetic but not in binary floats;
        # the exact rational distances decide, never the vertex order.
        pts = np.array([(0.1, 0.0), (0.7, 0.0)])
        anchor = (0.4, 0.0)
        first = seam.nearest_vertex(pts, anchor)
        second = seam.nearest_vertex(pts[::-1], anchor)
        self.assertEqual(tuple(pts[first]), tuple(pts[::-1][second]))

    def test_nearest_geometric_ignores_z(self):
        pts = np.array([(0.0, 0.0, 100.0), (2.0, 0.0, 0.0)])
        self.assertEqual(seam.nearest_vertex(pts, (0.1, 0.0, 0.0)), 0)

    def test_index_mode_is_the_legacy_02b_and_03_rule(self):
        rng = np.random.default_rng(1)
        for _ in range(200):
            pts = rng.integers(-3, 4, size=(9, 3)).astype(float)    # many exact ties
            ref = rng.integers(-3, 4, size=3).astype(float)
            legacy_02b = int(np.argmin(np.linalg.norm(pts - ref, axis=1)))
            self.assertEqual(seam.nearest_vertex(pts, ref, tie_break='index'), legacy_02b)
            legacy_03 = int(np.argmin(np.linalg.norm(pts[:, :2] - ref[:2], axis=1)))
            self.assertEqual(seam.nearest_vertex(pts[:, :2], ref[:2], tie_break='index'),
                             legacy_03)

    def test_legacy_expressions_are_unchanged_in_02b_and_03(self):
        learning = SOURCE / 'core' / 'learning'
        text_02b = (learning / 'evolve_layer_travel.py').read_text(encoding='utf-8')
        text_03 = (learning / 'evolve_deposition.py').read_text(encoding='utf-8')
        self.assertIn('d = np.linalg.norm(pts - prev_anchor_plate, axis=1)', text_02b)
        self.assertIn('vi = int(np.argmin(d))', text_02b)
        self.assertTrue(re.search(r'np\.argmin\(np\.linalg\.norm\(problem\.points\[k\]\[:, :2\] '
                                  r'- ref\[:2\], axis=1\)\)', text_03))

    def test_contour_order_is_input_order_invariant(self):
        rings = [closed([(x, y) for x, y in np.add(SQUARE, offset)])
                 for offset in ((10, 0), (-10, 0), (0, 10), (0, -10))]
        reference = seam.select_layer_seams(rings, (0.0, 0.0))[0]
        for order in ((3, 2, 1, 0), (1, 3, 0, 2), (2, 0, 3, 1)):
            paths = seam.select_layer_seams([rings[i] for i in order], (0.0, 0.0))[0]
            self.assertEqual([[tuple(p) for p in path] for path in paths],
                             [[tuple(p) for p in path] for path in reference])

    def test_mapping_points_back_to_source_index(self):
        rings = [closed(SQUARE[2:] + SQUARE[:2])]
        paths, seams, _ = seam.select_layer_seams(rings, (3.9, 3.9))
        source, index, xy = seams[0]
        self.assertEqual(source, 0)
        self.assertEqual(tuple(rings[0][index]), xy)
        self.assertEqual(xy, (4.0, 4.0))
        self.assertEqual(tuple(paths[0][0]), (4.0, 4.0))

    def test_invalid_rings_are_rejected_explicitly(self):
        for bad in ([], [(0, 0)], [(0, 0), (1, 0), (0, 0)], [(0, 0), (1, float('nan')), (0, 1)]):
            with self.assertRaises(seam.SeamSelectionError):
                seam.select_layer_seams([bad])
        with self.assertRaises(seam.SeamSelectionError):
            seam.nearest_vertex(np.empty((0, 2)), (0, 0))
        with self.assertRaises(seam.SeamSelectionError):
            seam.contour_order([closed(SQUARE), closed(SQUARE)])
        with self.assertRaises(ValueError):
            seam.nearest_vertex(np.zeros((3, 2)), (0, 0), tie_break='first')

    def test_connect_segments_rings_are_traversal_invariant(self):
        square = closed(SQUARE)
        forward = list(zip(square, square[1:]))
        backward = [(b, a) for a, b in reversed(forward)]
        rotated = forward[2:] + forward[:2]
        rings = [connect_segments(s, 1e-6) for s in (forward, backward, rotated)]
        chosen = [seam.select_layer_seams(r)[0] for r in rings]
        for other in chosen[1:]:
            self.assertEqual([[tuple(p) for p in q] for q in other],
                             [[tuple(p) for p in q] for q in chosen[0]])
        self.assertGreater(area(chosen[0][0][:-1]), 0.0)          # outer ring CCW


class PlanarSlicerSeamTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mesh = synthetic_mesh()

    def test_triangle_vertex_and_index_permutations_give_identical_paths(self):
        reference = None
        for name, mesh in mesh_variants(self.mesh).items():
            segments, _ = perimeters(mesh, include_infill=True, include_travel=True)
            sig = signature(segments)
            if reference is None:
                reference = sig
            else:
                self.assertEqual(sig, reference, name)

    def test_winding_holes_and_islands(self):
        _, perims = perimeters(self.mesh)
        layer0 = [s for s in perims if s.layer_id == 0]
        self.assertEqual(len(layer0), 6)       # outer, side, annulus outer+hole, inner+hole
        windings = sorted('CCW' if area([(p.x, p.y) for p in s.points[:-1]]) > 0 else 'CW'
                          for s in layer0)
        self.assertEqual(windings, ['CCW'] * 4 + ['CW'] * 2)
        for s in layer0:
            self.assertEqual((s.points[0].x, s.points[0].y), (s.points[-1].x, s.points[-1].y))
        self.assertEqual([s.island_id for s in layer0], list(range(6)))

    def test_first_and_subsequent_anchor_rules(self):
        _, perims = perimeters(self.mesh)
        first = perims[0]
        layer0 = [(p.x, p.y) for s in perims if s.layer_id == 0 for p in s.points]
        self.assertEqual((first.points[0].x, first.points[0].y), min(layer0))
        for previous, current in zip(perims, perims[1:]):
            anchor = np.array([previous.points[0].x, previous.points[0].y])
            ring = np.array([(p.x, p.y) for p in current.points[:-1]])
            d = np.linalg.norm(ring - anchor, axis=1)
            seam_d = float(np.linalg.norm(ring[0] - anchor))
            self.assertLessEqual(seam_d, float(d.min()) + 1e-12)

    def test_travel_has_zero_extrusion_and_material_is_invariant(self):
        totals = set()
        for name, mesh in mesh_variants(self.mesh).items():
            segments, perims = perimeters(mesh, include_travel=True)
            for s in segments:
                if s.kind == 'travel':
                    self.assertFalse(s.extruding)
                    self.assertEqual(s.points[0].e, s.points[-1].e)
            totals.add(segments[-1].points[-1].e)
        self.assertEqual(len(totals), 1)


CHILD_CASES = ('KernelTest', 'PlanarSlicerSeamTest')


class ActiveSeamSelectionTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_seam_selection(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveSeamSelectionTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveSeamSelectionTests, CHILD_CASES)
