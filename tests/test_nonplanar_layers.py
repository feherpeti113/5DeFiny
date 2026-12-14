"""TASK-MATH-18: nonplanar reference layers (NONPLANAR_HEIGHT_FIELD_V1) of the unchanged STL."""

import math
from pathlib import Path
import sys
import unittest

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
TORUS = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models' / 'demo_torus.stl'

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    import numpy as np
    import trimesh
    from core import mesh_identity
    from core.mesh_io import load_stl
    from core import slicer
    from core.slicing import adaptive_integration as m12
    from core.slicing import nonplanar_layers as nl
    from core.slicing import reference_layer_sequence as rls
    from core.slicing import reference_plane_slicing as rps
    from core.slicing import seam_selection as m07

TOL = 1e-9


def box(size, centre):
    mesh = trimesh.creation.box(size)
    mesh.apply_translation(centre)
    return rps.prepare_mesh(mesh)


def ridge(top=0.0, slope=0.5, half=10.0, centre=0.0):
    """Tent (ridge, slope < 0 outward) or valley (top > sides) along x."""
    side = top - slope * half
    return nl.ProfileField((1.0, 0.0), (centre - half, centre, centre + half), (side, top, side))


def segment_distance(points, a, b):
    """Distance of each point to the segment [a, b] (3D)."""
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    e = b - a
    length2 = float(e @ e)
    if length2 == 0.0:
        return np.linalg.norm(points - a, axis=1)
    t = np.clip((points - a) @ e / length2, 0.0, 1.0)
    return np.linalg.norm(points - (a + t[:, None] * e), axis=1)


def polyline_distance(points, segments):
    best = np.full(len(points), np.inf)
    for a, b in segments:
        best = np.minimum(best, segment_distance(points, a, b))
    return best


def contour_segments(layer):
    out = []
    for c in layer.contours:
        loop = np.vstack([c.xyz, c.xyz[:1]])
        out.extend(zip(loop[:-1], loop[1:]))
    return out


def triangle_distance(p, a, b, c):
    """Distance from p to the closed triangle abc (projection + edge fallback)."""
    n = np.cross(b - a, c - a)
    nn = float(n @ n)
    if nn > 0.0:
        q = p - ((p - a) @ n) / nn * n
        w0 = np.cross(b - a, q - a) @ n
        w1 = np.cross(c - b, q - b) @ n
        w2 = np.cross(a - c, q - c) @ n
        if (w0 >= 0 and w1 >= 0 and w2 >= 0) or (w0 <= 0 and w1 <= 0 and w2 <= 0):
            return float(np.linalg.norm(p - q))
    return float(min(segment_distance(p, x, y)[0] for x, y in ((a, b), (b, c), (c, a))))


def oracle(md, field, offset):
    """Independent section: every original triangle × every patch plane, clipped to the strip.

    No refinement, no chaining, no topology: just the plane–triangle segment of each
    patch's full plane, restricted to the patch's strip u ∈ [u_j, u_(j+1)]. Inputs must be
    generic (no vertex on a plane).
    """
    V, F = md.vertices, md.faces
    d = np.array(field.direction)
    out = []
    m = field.patch_count
    for j in range(m):
        lo = -np.inf if j == 0 else field.knots[j]
        hi = np.inf if j == m - 1 else field.knots[j + 1]
        uj, zj, mj = field.knots[j], field.values[j], field.slopes[j]
        g = V[:, 2] - zj - mj * (V[:, :2] @ d - uj) - offset
        for tri in F:
            gv = g[tri]
            if (gv > 0).all() or (gv < 0).all():
                continue
            assert np.all(gv != 0.0), 'oracle needs generic offsets'
            pts = []
            for a, b in ((0, 1), (1, 2), (2, 0)):
                if (gv[a] > 0) != (gv[b] > 0):
                    t = gv[a] / (gv[a] - gv[b])
                    pts.append(V[tri[a]] + t * (V[tri[b]] - V[tri[a]]))
            p, q = pts
            up, uq = p[:2] @ d, q[:2] @ d
            t0, t1 = 0.0, 1.0
            if up != uq:
                ta, tb = (lo - up) / (uq - up), (hi - up) / (uq - up)
                t0, t1 = max(t0, min(ta, tb)), min(t1, max(ta, tb))
            elif not lo <= up <= hi:
                continue
            if t1 - t0 <= 1e-12:
                continue
            out.append((p + t0 * (q - p), p + t1 * (q - p)))
    return out


class FieldContractTest(unittest.TestCase):
    def test_invalid_fields_and_patch_geometry(self):
        for args, reason in ((((1.0, 1.0), (0.0, 1.0), (0.0, 0.0)), 'unit'),
                             (((1.0, 0.0), (0.0, 0.0), (0.0, 1.0)), 'increasing'),
                             (((1.0, 0.0), (0.0, 1.0), (0.0, float('nan'))), 'finite'),
                             (((1.0, 0.0), (0.0,), (0.0,)), 'knots'),
                             (((1.0, 0.0), tuple(range(70)), (0.0,) * 70), 'knots')):
            with self.assertRaises(nl.NonplanarError) as ctx:
                nl.ProfileField(*args)
            self.assertEqual(ctx.exception.code, 'INVALID_FIELD')
            self.assertIn(reason, ctx.exception.diagnostics['reason'])
        f = ridge()
        self.assertEqual(f.patch_count, 2)
        self.assertEqual(f.slopes, (0.5, -0.5))
        np.testing.assert_allclose(f.normal(0), np.array([-0.5, 0.0, 1.0]) / math.sqrt(1.25),
                                   atol=1e-15)
        np.testing.assert_array_equal(f.slope_g(1), [0.5, -0.0])        # M15 g = −∇φ
        self.assertAlmostEqual(f.tilt_deg(0), math.degrees(math.atan(0.5)), places=12)
        self.assertEqual(f.continuity_defect(), 0.0)
        np.testing.assert_array_equal(f.evaluate([[-10, 3], [0, 7], [10, -2], [20, 0]]),
                                      [-5.0, 0.0, -5.0, -10.0])         # affine extension

    def test_reference_plane_reduction_is_exact_plane(self):
        for direction, tilt in ((1, 0.0), (10, 20.0), (55, 30.0)):
            plane = rps.ReferencePlane.make(direction, tilt, 7.25, (3.0, -2.0))
            f, offset = nl.ProfileField.from_reference_plane(plane)
            rng = np.random.default_rng(direction)
            uv = rng.uniform(-30, 30, (50, 2))
            pts = (np.asarray(plane.origin) + uv[:, :1] * np.asarray(plane.u)
                   + uv[:, 1:] * np.asarray(plane.v))
            np.testing.assert_allclose(f.evaluate(pts[:, :2]) + offset, pts[:, 2], atol=1e-12)
            self.assertLessEqual(f.max_tilt_deg, tilt + 1e-9)

    def test_identity_separate_from_slice_cache_and_exact(self):
        md = box([20, 20, 10], [0, 0, 5])
        tol = nl.tolerances_for(md)
        key, payload = nl.layer_key(md.representation_sha256, ridge(), 2.5, tol)
        self.assertTrue(payload.startswith(nl.KEY_SCHEMA.encode('ascii')))
        self.assertNotEqual(nl.KEY_SCHEMA, rls.SLICE_CACHE_SCHEMA)
        variants = [nl.layer_key(md.representation_sha256, ridge(), math.nextafter(2.5, 3), tol),
                    nl.layer_key(md.representation_sha256, ridge(top=1e-300), 2.5, tol),
                    nl.layer_key(md.representation_sha256, ridge(), 2.5,
                                 {**tol, 'weld_mm': tol['weld_mm'] * 2}),
                    nl.layer_key('0' * 64, ridge(), 2.5, tol)]
        self.assertEqual(len({key} | {k for k, _ in variants}), 5)
        self.assertEqual(key, nl.layer_key(md.representation_sha256, ridge(), 2.5, tol)[0])
        a = nl.build_sequence(md, ridge(), spacing_mm=1.0)
        b = nl.build_sequence(md, ridge(), spacing_mm=1.0)
        c = nl.build_sequence(md, ridge(top=0.25), spacing_mm=1.0)
        self.assertEqual(a.sequence_id, b.sequence_id)
        self.assertNotEqual(a.sequence_id, c.sequence_id)
        self.assertEqual([l.content_sha256 for l in a.layers],
                         [l.content_sha256 for l in b.layers])


class RidgeBoxTest(unittest.TestCase):
    """Box [−10, 10]² × [0, 10], tent φ = −0.5|x|: every quantity has a closed form."""

    @classmethod
    def setUpClass(cls):
        cls.md = box([20, 20, 10], [0, 0, 5])
        cls.field = ridge()
        cls.seq = nl.build_sequence(cls.md, cls.field, spacing_mm=1.0)

    def test_schedule_is_m01_mid_slab(self):
        seq = self.seq
        self.assertEqual(seq.schedule, nl.SCHEDULE_M01)
        self.assertEqual(seq.refinement['h_range'], [0.0, 15.0])
        levels = list(slicer._planar_layers(0.0, 15.0, 1.0))
        self.assertEqual([l.offset_mm for l in seq.layers], [0.0 + m for m, _ in levels])
        self.assertEqual([l.slab_thickness_mm for l in seq.layers], [t for _, t in levels])
        self.assertEqual(seq.status(), nl.VALID)
        self.assertEqual(seq.summary()['nonplanar_layers'], 10)

    def test_analytic_areas_lengths_corners_and_normals(self):
        sq = math.sqrt(1.25)
        for layer in self.seq.layers:
            s = layer.offset_mm
            width = min(10.0, 2 * s) - max(0.0, 2 * s - 20.0)
            sides = 4 if s > 10 else 2
            self.assertEqual(layer.status, nl.VALID)
            self.assertEqual(len(layer.contours), 2 if s > 10 else 1)
            st = layer.stats
            self.assertAlmostEqual(st['param_area_mm2'], 40.0 * width, delta=1e-9)
            self.assertAlmostEqual(st['param_area_patch_sum_mm2'], 40.0 * width, delta=1e-9)
            self.assertAlmostEqual(st['surface_area_mm2'], 40.0 * width * sq, delta=1e-9)
            self.assertAlmostEqual(st['length_mm'], 2 * sq * 2 * width + 20.0 * sides, delta=1e-9)
            self.assertLessEqual(st['surface_residual_mm'], 1e-12)
            pts = np.vstack([c.xyz for c in layer.contours])
            expected = []
            if s < 10:                                           # mandatory ridge corners
                expected += [(0.0, y, s) for y in (-10.0, 10.0)]
            if 5 <= s:
                expected += [(x, y, s - 5) for x in (-10.0, 10.0) for y in (-10.0, 10.0)]
            if s < 5:
                expected += [(x, y, 0.0) for x in (-2 * s, 2 * s) for y in (-10.0, 10.0)]
            if s > 10:
                expected += [(x, y, 10.0) for x in (-2 * (s - 10), 2 * (s - 10))
                             for y in (-10.0, 10.0)]
            for q in expected:
                self.assertLessEqual(np.linalg.norm(pts - q, axis=1).min(), 1e-12, (s, q))
            if s < 10:
                self.assertTrue(layer.nonplanar)
                c = layer.contours[0]
                self.assertEqual(int(np.count_nonzero(c.vertex_knot == 1)), 2)
                self.assertGreater(st['rms_plane_residual_mm'], 0.1)       # not coplanar
                self.assertEqual(st['knot_crossings'], 2)
                self.assertAlmostEqual(st['normal_jump_deg']['max'],
                                       2 * math.degrees(math.atan(0.5)), places=9)
                self.assertEqual(st['patches'], [0, 1])
            else:
                self.assertFalse(layer.nonplanar)
                self.assertEqual(sorted(c.segment_patch[0] for c in layer.contours), [0, 1])

    def test_spacing_is_not_normal_thickness(self):
        cos_t = 1 / math.sqrt(1.25)
        for pair in self.seq.pairs:
            self.assertEqual(pair['status'], nl.VALID)
            self.assertEqual(pair['vertical_gap_mm'], 1.0)
            self.assertTrue(pair['within_bounds'])
            self.assertAlmostEqual(pair['normal_thickness_mm']['min'], cos_t, places=12)
            self.assertAlmostEqual(pair['normal_thickness_mm']['max'], cos_t, places=12)
        valley = nl.build_sequence(self.md, ridge(top=-5.0, slope=-0.5), spacing_mm=1.0)
        tn = valley.summary()['normal_thickness_mm']
        self.assertAlmostEqual(tn['min'], cos_t, places=12)      # inside a patch
        self.assertAlmostEqual(tn['max'], 1.0, places=12)        # at the valley knot
        for pair in valley.pairs:
            self.assertTrue(pair['within_bounds'])


class IndependentOracleTest(unittest.TestCase):
    def check(self, md, field, offsets):
        seq = nl.build_sequence(md, field, offsets=offsets)
        V, F = md.vertices, md.faces
        for layer in seq.layers:
            self.assertEqual(layer.status, nl.VALID)
            ours = contour_segments(layer)
            ref = oracle(md, field, layer.offset_mm)
            ours_len = sum(float(np.linalg.norm(b - a)) for a, b in ours)
            ref_len = sum(float(np.linalg.norm(b - a)) for a, b in ref)
            self.assertAlmostEqual(ours_len, ref_len, delta=1e-9 * max(1.0, ref_len))
            ref_pts = np.vstack([np.vstack([a, b, (a + b) / 2]) for a, b in ref])
            our_mid = np.vstack([(a + b) / 2 for a, b in ours])
            self.assertLessEqual(polyline_distance(ref_pts, ours).max(), TOL)
            self.assertLessEqual(polyline_distance(our_mid, ref).max(), TOL)
            for c in layer.contours:                              # on the original mesh
                for i, face in enumerate(c.segment_face.tolist()):
                    a, b, cc = V[F[face]]
                    for p in (c.xyz[i], c.xyz[(i + 1) % len(c.xyz)]):
                        self.assertLessEqual(triangle_distance(p, a, b, cc), TOL)
        return seq

    def test_ridge_box_and_real_torus(self):
        self.check(box([20, 20, 10], [0, 0, 5]), ridge(), [0.7, 3.3, 6.1, 9.9, 12.4])
        md = rps.prepare_mesh(load_stl(TORUS))
        seq = self.check(md, ridge(top=0.0, slope=0.4, half=10.0), [1.3, 7.7, 16.1, 21.9, 33.3])
        self.assertTrue(any(l.nonplanar for l in seq.layers))
        self.assertTrue(any(c.depth == 1 for l in seq.layers for c in l.contours))
        three = nl.ProfileField((1.0, 0.0), (-30.0, -10.0, 15.0, 40.0), (-6.0, 0.0, -2.5, -15.0))
        self.assertEqual(three.slopes, (0.3, -0.1, -0.5))
        seq = self.check(md, three, [2.1, 9.3, 17.7, 26.9])
        self.assertTrue(any(len(set(c.segment_patch.tolist())) == 3
                            for l in seq.layers for c in l.contours))


class TopologyTest(unittest.TestCase):
    def test_hole_islands_and_knot_plane_faces(self):
        ring = trimesh.creation.annulus(r_min=4, r_max=9, height=10, sections=24)
        ring.apply_translation([0, 0, 5])
        seq = nl.build_sequence(rps.prepare_mesh(ring), ridge(), spacing_mm=1.0)
        self.assertEqual(seq.status(), nl.VALID)
        kinds = set()
        for layer in seq.layers:
            s = layer.offset_mm
            # region = ring ∩ {|x| ≤ 2s} ∩ {|x| ≥ 2(s − 10)}: the hole is inside for
            # 4.5 ≤ s ≤ 10 (|x| ≤ 9 kept), the strip splits the ring into two for 2s < 4
            if 4.5 <= s <= 10:
                outer, hole = layer.contours
                self.assertEqual((outer.depth, outer.parent, outer.island), (0, None, 0))
                self.assertEqual((hole.depth, hole.parent, hole.island), (1, 0, 0))
                self.assertGreater(outer.param_area_mm2, 0)
                self.assertLess(hole.param_area_mm2, 0)
                self.assertTrue(outer.crosses_knot and hole.crosses_knot)
                kinds.add('hole')
            elif s < 2:
                self.assertEqual([(c.depth, c.island) for c in layer.contours], [(0, 0), (0, 1)])
                kinds.add('split')
        self.assertEqual(kinds, {'hole', 'split'})
        boxes = []
        for x in (-8.0, 8.0):
            b = trimesh.creation.box([6, 6, 4])
            b.apply_translation([x, 0, 2])
            boxes.append(b)
        two = trimesh.util.concatenate(boxes)
        # z = 6 − 0.5|x| on |x| ∈ [5, 11] stays inside both boxes (z ∈ (0, 4)); s = 1.5 would
        # put the surface exactly on their bottom edges (tangent → UNRESOLVED)
        self.assertEqual(nl.section_at(rps.prepare_mesh(two), ridge(top=1.0), 1.5).status,
                         nl.UNRESOLVED)
        layer = nl.section_at(rps.prepare_mesh(two), ridge(top=1.0), 5.0)
        self.assertEqual(layer.status, nl.VALID)
        self.assertEqual([(c.depth, c.island) for c in layer.contours], [(0, 0), (0, 1)])
        half = box([20, 20, 10], [10, 0, 5])                  # face x = 0 lies in the knot plane
        seq = nl.build_sequence(half, ridge(), spacing_mm=2.0)
        self.assertEqual(seq.refinement['vertical_faces_in_knot_planes'], 2)
        self.assertEqual(seq.status(), nl.VALID)
        for layer in seq.layers:
            self.assertEqual(len(layer.contours), 1)
            s = layer.offset_mm
            width = min(20.0, 2 * s) - max(0.0, 2 * s - 20.0)   # x ∈ [0, 20], φ = −0.5x
            self.assertAlmostEqual(layer.stats['param_area_mm2'], 20.0 * width, delta=1e-9)

    def test_degeneracies_are_explicit(self):
        md = box([20, 20, 10], [0, 0, 5])
        for field, offset, code in ((nl.ProfileField.flat(), 10.0, 'COINCIDENT_FACE'),
                                    (nl.ProfileField.flat(), 0.0, 'COINCIDENT_FACE'),
                                    (ridge(), 10.0, 'TANGENT_EDGE')):
            layer = nl.section_at(md, field, offset)
            self.assertEqual(layer.status, nl.UNRESOLVED)
            self.assertIn(code, layer.flags)
            self.assertEqual(layer.contours, [])
            self.assertIsNone(layer.content_sha256)
        pyramid = rps.prepare_mesh(vertices=[[-5, -5, 0], [5, -5, 0], [5, 5, 0], [-5, 5, 0],
                                             [0, 0, 5]],
                                   faces=[[0, 2, 1], [0, 3, 2], [0, 1, 4], [1, 2, 4], [2, 3, 4],
                                          [3, 0, 4]])
        apex = nl.section_at(pyramid, nl.ProfileField.flat(), 5.0)
        self.assertEqual((apex.status, apex.flags), (nl.UNRESOLVED, ['TANGENT_POINT']))
        self.assertEqual(nl.section_at(pyramid, nl.ProfileField.flat(), 2.0).status, nl.VALID)
        along = nl.section_at(md, ridge(), 5.0)                # section runs along bottom edges
        self.assertEqual(along.status, nl.VALID)
        self.assertIn('EDGE_ON_SURFACE', along.flags)
        torus = rps.prepare_mesh(load_stl(TORUS))
        equator = nl.section_at(torus, nl.ProfileField.flat(), 12.0)  # 64 vertices on the plane
        self.assertEqual(equator.status, nl.VALID)
        self.assertIn('VERTEX_ON_SURFACE', equator.flags)
        self.assertEqual([len(c.xyz) for c in equator.contours], [32, 32])
        self.assertGreater(equator.stats['exact_duplicates_removed'], 0)
        self.assertLessEqual(equator.stats['max_merge_distance_mm'],
                             nl.tolerances_for(torus)['weld_mm'])

    def test_refusals_and_budgets(self):
        md = box([20, 20, 10], [0, 0, 5])
        open_mesh = rps.prepare_mesh(vertices=md.vertices, faces=md.faces[:-1])
        cases = [(lambda: nl.build_sequence(open_mesh, ridge(), spacing_mm=1.0),
                  'UNSUPPORTED_MESH'),
                 (lambda: nl.build_sequence(md, ridge(slope=1.0), spacing_mm=1.0),
                  'TILT_ABOVE_LIMIT'),
                 (lambda: nl.build_sequence(md, ridge(), spacing_mm=1.0, max_nodes=10),
                  'BUDGET_EXHAUSTED'),
                 (lambda: nl.build_sequence(md, ridge(), spacing_mm=0.01, max_layers=100),
                  'BUDGET_EXHAUSTED'),
                 (lambda: nl.build_sequence(md, ridge(), spacing_mm=1.0, max_layer_segments=3),
                  'BUDGET_EXHAUSTED'),
                 (lambda: nl.build_sequence(md, ridge(), spacing_mm=1.0, offsets=[1.0]),
                  'INVALID_PARAMETER'),
                 (lambda: nl.build_sequence(md, ridge(), offsets=[2.0, 1.0]), 'INVALID_PARAMETER'),
                 (lambda: nl.build_sequence(md, ridge(), spacing_mm=-1.0), 'INVALID_PARAMETER'),
                 (lambda: nl.ProfileField.from_bezier_profile([(0, 0), (-1, 1), (2, 0)], 0.01),
                  'INVALID_FIELD'),
                 (lambda: nl.ProfileField.from_bezier_profile([(0, 0), (1, 1), (2, 0)], 1e-300),
                  'APPROXIMATION_UNRESOLVED')]
        for call, code in cases:
            with self.assertRaises(nl.NonplanarError) as ctx:
                call()
            self.assertEqual(ctx.exception.code, code)
            self.assertEqual(ctx.exception.status, nl.UNRESOLVED)
        outside = nl.build_sequence(md, ridge(), offsets=[-3.0, 20.0])
        self.assertEqual([l.status for l in outside.layers], [nl.EMPTY, nl.EMPTY])


class DeterminismTest(unittest.TestCase):
    def test_triangle_permutation_winding_rotation_and_vertex_order(self):
        mesh = load_stl(TORUS)
        V, F = np.asarray(mesh.vertices), np.asarray(mesh.faces)
        field = ridge(slope=0.4)
        base = nl.build_sequence(rps.prepare_mesh(vertices=V, faces=F), field, spacing_mm=3.0)
        digests = [l.content_sha256 for l in base.layers]
        self.assertTrue(all(digests))
        rng = np.random.default_rng(18)
        perm = rng.permutation(len(F))
        rot = np.array([np.roll(f, int(k)) for f, k in zip(F, rng.integers(0, 3, len(F)))])
        vperm = rng.permutation(len(V))
        inverse = np.empty_like(vperm)
        inverse[vperm] = np.arange(len(V))
        for v, f in ((V, F[perm]), (V, F[:, ::-1]), (V, rot), (V[vperm], inverse[F])):
            md = rps.prepare_mesh(vertices=v, faces=f)
            seq = nl.build_sequence(md, field, spacing_mm=3.0)
            self.assertEqual([l.content_sha256 for l in seq.layers], digests)
        permuted = rps.prepare_mesh(vertices=V, faces=F[perm])
        self.assertEqual(mesh_identity.geometry_sha256(permuted), base.mesh_geometry_sha256)


class ReductionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.md = rps.prepare_mesh(load_stl(TORUS))

    def test_flat_field_equals_vis03_s0_and_planar_slicer_sections(self):
        seq = rls.generate_sequence(self.md, 'torus', rls.SequenceParams(step_mm=2.0))
        for layer in seq.layers:
            f, offset = nl.ProfileField.from_reference_plane(layer.slice_result.plane)
            ours = nl.section_at(self.md, f, offset)
            self.assertEqual(ours.status, nl.VALID)
            self.assertEqual(len(ours.contours), layer.contour_count)
            theirs = [np.vstack([c.points, c.points[:1]]) for c in layer.slice_result.contours]
            ref = [s for loop in theirs for s in zip(loop[:-1], loop[1:])]
            pts = np.vstack([c.xyz for c in ours.contours])
            self.assertLessEqual(polyline_distance(pts, ref).max(), 1e-12)
            ref_pts = np.vstack([c.points for c in layer.slice_result.contours])
            self.assertLessEqual(polyline_distance(ref_pts, contour_segments(ours)).max(),
                                 nl.tolerances_for(self.md)['weld_mm'])
        # M01 schedule of a flat field = the planar slicer's slab mid-planes and M02 rings
        flat = nl.build_sequence(self.md, nl.ProfileField.flat(), spacing_mm=2.0)
        tri = self.md.vertices[self.md.faces]
        z_min, z_max = float(self.md.bounds[0, 2]), float(self.md.bounds[1, 2])
        tolerance = max(float(np.ptp(self.md.bounds, axis=0).max()) * 1e-7, 1e-8)
        levels = list(slicer._planar_layers(z_min, z_max, 2.0))
        self.assertEqual([l.offset_mm for l in flat.layers], [z_min + m for m, _ in levels])
        for layer, (mid, thickness) in zip(flat.layers, levels):
            shifted = tri.copy()
            shifted[:, :, 2] -= z_min
            rings = slicer._slice_contours(shifted, mid, tolerance,
                                           plane_epsilon=min(tolerance * 0.1, thickness * 0.25),
                                           preserve_order=False)
            paths, _, _ = m07.select_layer_seams(rings, None)
            self.assertEqual(len(paths), len(layer.contours))
            for path, contour in zip(paths, layer.contours):
                ring = np.array(path[:-1])
                self.assertEqual(ring.shape, contour.xy.shape)
                self.assertLessEqual(np.abs(ring - contour.xy).max(), 1e-9)

    def test_tilted_plane_equals_vis03_s1_with_normal_spacing(self):
        params = rls.SequenceParams(mode=rls.S1_FIXED_TILT, step_mm=2.0, direction_index=10,
                                    tilt_deg=20.0)
        seq = rls.generate_sequence(self.md, 'torus', params)
        f0, _ = nl.ProfileField.from_reference_plane(seq.layers[0].slice_result.plane)
        offsets = [nl.ProfileField.from_reference_plane(l.slice_result.plane)[1]
                   for l in seq.layers]
        ours = nl.build_sequence(self.md, f0, offsets=offsets)
        for layer, mine in zip(seq.layers, ours.layers):
            f, _ = nl.ProfileField.from_reference_plane(layer.slice_result.plane)
            self.assertEqual((f.direction, f.knots, f.values), (f0.direction, f0.knots, f0.values))
            self.assertEqual(mine.status, nl.VALID)
            self.assertEqual(len(mine.contours), layer.contour_count)
            ref = [s for c in layer.slice_result.contours
                   for s in zip(np.vstack([c.points, c.points[:1]])[:-1],
                                np.vstack([c.points, c.points[:1]])[1:])]
            pts = np.vstack([c.xyz for c in mine.contours])
            self.assertLessEqual(polyline_distance(pts, ref).max(), 1e-9)
            self.assertFalse(mine.nonplanar)
        for pair in ours.pairs:                         # vertical gap step/cos t, normal = step
            self.assertAlmostEqual(pair['vertical_gap_mm'], 2.0 / math.cos(math.radians(20)),
                                   places=9)
            self.assertAlmostEqual(pair['normal_thickness_mm']['min'], 2.0, places=9)
            self.assertAlmostEqual(pair['normal_thickness_mm']['max'], 2.0, places=9)


class SmoothApproximationTest(unittest.TestCase):
    """φ = κu² (κ = 0.025) as a quadratic Bézier, certified by M13; analytic checks."""

    K = 0.025

    @classmethod
    def setUpClass(cls):
        cls.field = nl.ProfileField.from_bezier_profile([(-10, 2.5), (0, -2.5), (10, 2.5)], 0.01)
        cls.md = box([20, 20, 20], [0, 0, 10])

    def test_certificate_and_analytic_reference(self):
        a = self.field.approximation
        self.assertEqual(a['m13_status'], 'CERTIFIED')
        h = max(b - a_ for a_, b in zip(self.field.knots, self.field.knots[1:]))
        analytic = self.K * h * h / 4                   # exact max chord deviation of κu²
        self.assertLessEqual(analytic, a['parametric_bound_mm'])
        self.assertLessEqual(a['parametric_bound_mm'], a['vertical_bound_mm'])
        self.assertLessEqual(a['vertical_bound_mm'], 0.0109)
        u = np.linspace(-10, 10, 20001)
        sampled = np.abs(self.field.value(u) - self.K * u * u).max()   # sampled, not a proof
        self.assertLessEqual(sampled, analytic + 1e-12)
        self.assertGreater(sampled, 0.99 * analytic)

    def test_sections_on_vertical_walls_are_proven_and_checked(self):
        seq = nl.build_sequence(self.md, self.field, offsets=[5.0, 10.0, 15.0])
        for layer in seq.layers:
            self.assertEqual(layer.status, nl.VALID)
            self.assertTrue(layer.nonplanar)
            ap = layer.stats['approximation']
            self.assertEqual(ap['section_bound_status'], 'PROVEN_PER_VERTICAL_FACE_PLANE')
            bound = ap['section_bound_mm']
            s = layer.offset_mm
            for c in layer.contours:
                loop = np.vstack([c.xyz, c.xyz[:1]])
                for p, q in zip(loop[:-1], loop[1:]):
                    t = np.linspace(0, 1, 33)[:, None]
                    xs = p + t * (q - p)
                    on_y = np.abs(np.abs(xs[:, 1]) - 10) < 1e-12
                    dev = np.abs(xs[on_y, 2] - (self.K * xs[on_y, 0] ** 2 + s))
                    if len(dev):
                        self.assertLessEqual(dev.max(), bound)
            # M12 diagnostic: true smooth length on the two y-walls + two x-walls (estimate)
            res = m12.curve_length(lambda x: (1.0, 0.0, 2 * self.K * x), -10.0, 10.0,
                                   abs_tol=1e-12, rel_tol=1e-12)
            closed = 2 * (5 * math.sqrt(1.25) + math.asinh(0.5) / (4 * self.K))
            self.assertAlmostEqual(res.value, closed, delta=1e-9)
            true_total = 2 * closed + 40.0
            self.assertLess(layer.stats['length_mm'], true_total)
            self.assertLess(true_total - layer.stats['length_mm'], 0.01)

    def test_other_faces_conditional_and_domain(self):
        torus = rps.prepare_mesh(load_stl(TORUS))
        wide = nl.ProfileField.from_bezier_profile([(-60, 3.0), (0, -3.0), (60, 3.0)], 0.05)
        layer = nl.build_sequence(torus, wide, offsets=[10.0]).layers[0]
        self.assertEqual(layer.status, nl.VALID)
        ap = layer.stats['approximation']
        self.assertEqual(ap['section_bound_status'], 'CONDITIONAL_TRANSVERSALITY_ESTIMATE')
        self.assertIsNone(ap['section_bound_mm'])
        self.assertGreater(ap['section_displacement_estimate_mm'], 0)
        narrow = nl.ProfileField.from_bezier_profile([(-20, 0.5), (0, -0.5), (20, 0.5)], 0.05)
        layer = nl.build_sequence(torus, narrow, offsets=[10.0]).layers[0]
        self.assertEqual(layer.stats['approximation']['section_bound_status'],
                         'NOT_APPLICABLE_OUTSIDE_APPROXIMATION_DOMAIN')


CHILD_CASES = ('FieldContractTest', 'RidgeBoxTest', 'IndependentOracleTest', 'TopologyTest',
               'DeterminismTest', 'ReductionTest', 'SmoothApproximationTest')


class ActiveNonplanarLayerTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_nonplanar_layers(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveNonplanarLayerTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveNonplanarLayerTests, CHILD_CASES)
