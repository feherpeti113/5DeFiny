"""GEOMETRY-REPAIR-03: reversed faces and folds of a contour a few micrometres wide.

Every fixture is a prism over a known outline, so the expected section is known without the code
under test. The negative tests matter most: what the section cannot prove, or what would cost a
bridge, a slit, a contour, a contact or a body, stays as it was, with the reason.
"""
import json
import math
import pickle
import unittest
from unittest import mock

import numpy as np

from core.slicing import contour_graph as cg
from core.slicing import geometry_arrangement as ga
from core.slicing import geometry_integration as gi
from core.slicing import local_repair as lr
from core.slicing import mesh_orientation as mo
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps
from core.slicing import section_corrections as sc
from core.slicing import section_service as ss
from core.slicing import section_worker as sw
from core.slicing import test_contour_graph as tg

SQUARE = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
OFF = sc.SectionCorrections()


def prism(*outlines, low=0.0, high=4.0):
    """Closed surface over every outline, its material on the left; an outline may cross itself.
    ``(outline, low, high)`` has its own height."""
    vertices, faces = [], []
    for outline in outlines:
        outline, z0, z1 = outline if isinstance(outline, tuple) else (outline, low, high)
        v, f = loft((outline, z0), (outline, z1))
        faces += (f + len(vertices)).tolist()
        vertices += v.tolist()
    return np.array(vertices, dtype=float), np.array(faces)


def loft(*levels, caps=None):
    """Closed surface through outlines of equally many points, ``(outline, z)`` from below;
    ``caps``: the triangles of the ends, from the first point if not given."""
    n, top = len(levels[0][0]), len(levels) - 1
    faces = []
    for at in range(0, n * top, n):
        for k in range(n):
            a, b = at + k, at + (k + 1) % n
            faces += [(a, b, b + n), (a, b + n, a + n)]
    for a, b, c in caps or [(0, k, k + 1) for k in range(1, n - 1)]:
        faces += [(a, c, b), (n * top + a, n * top + b, n * top + c)]
    return np.array([(x, y, z) for outline, z in levels for x, y in outline], float), np.array(faces)


def mesh(*outlines, **heights):
    vertices, faces = prism(*outlines, **heights)
    return rps.prepare_mesh(vertices=vertices, faces=faces)


def folded(*folds, side=10.0, sign=1.0):
    """The square with folds ``(x, length, height, drop)`` in its lower wall, left to right: the
    wall runs past x, comes back ``height`` away and goes on ``drop`` beside where it was.
    ``sign`` 1: the strip is covered twice; -1: it is inside out."""
    ring, base = [(0.0, 0.0)], 0.0
    for x, length, height, drop in folds:
        ring += [(x + length, base), (x + length, base + sign * height),
                 (x, base + sign * height), (x, base - sign * drop)]
        base -= sign * drop
    return ring + [(side, base), (side, side), (0.0, side)]


def expected(*folds, sign=1.0):
    """``folded`` without the folds."""
    ring, base = [(0.0, 0.0)], 0.0
    for x, _, _, drop in folds:
        ring += [(x, base), (x, base - sign * drop)]
        base -= sign * drop
    return ring + [(10.0, base), (10.0, 10.0), (0.0, 10.0)]


def area(ring):
    return math.fsum(p[0] * q[1] - p[1] * q[0] for p, q in zip(ring, ring[1:] + ring[:1])) / 2


def cut(md, z=2.0, tilt=0.0, direction=1):
    return rps.slice_mesh(md, rps.ReferencePlane.make(direction, tilt, z, (0.0, 0.0)))


def repair(md, corrections=sc.AUTOMATIC, **plane):
    return lr.repair_section(md, cut(md, **plane), corrections)


def outlines(section):
    """Contours in XY (pivot 0, 0), as ``rounded``."""
    return sorted(rounded([tuple(p[:2]) for p in c.points.tolist()]) for c in section.contours)


def rounded(ring):
    """The corners, from the smallest one: without points inside a straight wall (a wall of two
    triangles is cut in two)."""
    n = len(ring)
    ring = [tuple(round(v, 9) + 0.0 for v in ring[k]) for k in range(n)
            if lr._to_segment(ring[k], ring[k - 1], ring[(k + 1) % n]) > 1e-10]
    k = ring.index(min(ring))
    return ring[k:] + ring[:k]


STRIP = (4.0, 0.3, 0.001, 0.0005)                  # 0.3 mm long, 1 um wide
HOLE = [(3.0, 3.0), (3.0, 7.0), (7.0, 7.0), (7.0, 3.0)]                        # clockwise


class RepairTests(unittest.TestCase):
    def accepted(self, md, ring, *others, **plane):
        section, record = repair(md, **plane)
        self.assertIsNotNone(section, record.get('reasons'))
        self.assertEqual(outlines(section), sorted(rounded(r) for r in (ring, *others)))
        self.assertEqual(record['status'], sc.ACCEPTED)
        self.assertTrue(section.usable)
        json.dumps(record, allow_nan=False)
        return record

    def test_a_long_microscopic_fold_is_cut_out(self):
        for sign, winding in ((1.0, 2), (-1.0, -1)):
            md = mesh(folded(STRIP, sign=sign))
            self.assertEqual(cg.rebuild_section(md, cut(md))[1]['reason'], ga.AMBIGUOUS_MATERIAL)
            record = self.accepted(md, expected(STRIP, sign=sign))
            (defect,) = record['defects']
            self.assertEqual(defect['winding'], [winding])
            self.assertAlmostEqual(defect['area_mm2'], 0.0003, delta=1e-12)
            self.assertAlmostEqual(defect['extent_mm'], math.hypot(0.3, 0.001), delta=1e-9)
            width = defect['width_mm']
            self.assertLess(width['mean'], 0.001 + 1e-9)
            self.assertAlmostEqual(width['at_most'], 0.001, delta=1e-9)
            # the far corner is height + drop beside the wall that stays
            self.assertAlmostEqual(record['displacement_mm'], 0.0015, delta=4e-5)
            self.assertGreaterEqual(record['displacement_mm'], 0.0015)
            self.assertAlmostEqual(record['changed_area_mm2'], 0.0003, delta=1e-12)

    def test_several_folds(self):
        folds = (1.0, 0.1, 0.001, 0.001), (3.0, 0.2, 0.001, 0.001), (6.0, 0.3, 0.001, 0.001)
        record = self.accepted(mesh(folded(*folds)), expected(*folds))
        self.assertEqual(record['repairs'], 3)
        self.assertAlmostEqual(record['disputed_area_mm2'], 0.0006, delta=1e-12)

    def test_a_region_covered_more_often(self):
        """The wall goes twice around a small square. Inside the body (3) there is one
        reading; outside (-2) the rules disagree about the strip between the two rounds."""
        for s, winding in ((1.0, 3), (-1.0, -2)):
            ring = [(0.0, 0.0), (5.02, 0.0), (5.02, s * .02), (5.0, s * .02), (5.0, -s * .001),
                    (5.021, -s * .001), (5.021, s * .021), (4.999, s * .021), (4.999, -s * .002),
                    (10.0, -s * .002), (10.0, 10.0), (0.0, 10.0)]
            if s > 0:
                record = self.accepted(mesh(ring), [(0.0, 0.0), (4.999, 0.0), (4.999, -.002),
                                                    *ring[9:]])
            else:
                section, record = repair(mesh(ring))
                self.assertEqual((section, record['reason']), (None, 'SECOND_READING'))
            self.assertIn(winding, record['defects'][0]['winding'])

    def test_both_limits_are_inclusive_and_cumulative(self):
        one = mesh(folded((4.0, 0.2, 0.001, 0.02)))
        _, record = repair(one)
        for name, value in (('max_repair_displacement_mm', record['displacement_mm']),
                            ('max_repair_area_mm2', record['changed_area_mm2'])):
            reason = {'max_repair_displacement_mm': 'DISPLACEMENT_ABOVE_LIMIT',
                      'max_repair_area_mm2': 'AREA_ABOVE_LIMIT'}[name]
            for limit, ok in ((np.nextafter(value, 1.0), True), (value, True),
                              (np.nextafter(value, 0.0), False)):
                section, again = repair(one, sc.SectionCorrections(
                    repair_local_contours=True, **{name: float(limit)}))
                self.assertEqual(section is not None, ok)
                if not ok:
                    self.assertEqual(again['reason'], reason)
        # the limits of the owner: the shape decides, with a margin of the contour tolerance
        for drop, ok in ((0.0489, True), (0.0491, False)):
            self.assertEqual(repair(mesh(folded((4.0, 0.2, 0.001, drop))))[0] is not None, ok)
        for length, ok in ((0.99, True), (1.01, False)):                       # x 0.001 mm
            self.assertEqual(repair(mesh(folded((4.0, length, 0.001, 0.0001))))[0] is not None, ok)
        small = [(x, 0.4, 0.001, 0.0005) for x in (1.0, 3.0, 5.0)]             # 0.0004 mm² each
        self.assertIsNotNone(repair(mesh(folded(*small[:2])))[0])
        section, record = repair(mesh(folded(*small)))
        self.assertEqual((section, record['reason']), (None, 'AREA_ABOVE_LIMIT'))
        self.assertAlmostEqual(record['disputed_area_mm2'], 0.0012, delta=1e-9)

    def test_the_inside_of_a_segment_counts(self):
        roof = [((0.0, 0.0), (5.0, 3.0)), ((5.0, 3.0), (10.0, 0.0))]
        flat = [((0.0, 0.0), (10.0, 0.0))]
        self.assertEqual([lr._to_segment(p, *flat[0]) for p in ((0.0, 0.0), (10.0, 0.0))], [0, 0])
        true = 5.0 * 3.0 / math.hypot(5.0, 3.0)                    # both ends at distance 0
        bound = lr.distance_bound(flat, roof)
        self.assertGreaterEqual(bound, true - 1e-12)
        self.assertLess(bound, true + 1e-5)
        self.assertAlmostEqual(lr.distance_bound(roof, flat), 3.0, delta=1e-5)
        self.assertEqual(lr.distance_bound(flat, []), math.inf)
        # never below a dense sample of points
        rng = np.random.default_rng(3)
        for _ in range(40):
            a, b = (list(zip(map(tuple, p[:-1]), map(tuple, p[1:])))
                    for p in rng.uniform(-1, 1, (2, 5, 2)))
            sample = max(min(lr._to_segment(tuple(np.add(p, t * np.subtract(q, p))), *s)
                             for s in b) for p, q in a for t in np.linspace(0, 1, 60))
            self.assertGreaterEqual(lr.distance_bound(a, b), sample - 1e-9)

    def test_everything_else_stays_bit_for_bit(self):
        comb = [(0.0, 0.0), (20.0, 0.0), (20.0, 5.0)]               # ribs 0.4 mm, 0.8 mm apart
        for k in range(15, -1, -1):
            x = 1.2 * k + 0.5
            comb += [(x + 0.4, 5.0), (x + 0.4, 9.0), (x, 9.0), (x, 5.0)]
        comb += [(0.0, 5.0)]
        slit = [(30.0, 0.0), (40.0, 0.0), (40.0, 10.0), (35.0015, 10.0), (35.0015, 9.7),
                (35.0, 9.7), (35.0, 10.0), (30.0, 10.0)]                       # 0.0015 x 0.3 mm
        wall = [(50.0, 0.0), (50.4, 0.0), (50.4, 30.0), (50.0, 30.0)]          # one line wide
        fold = [(x, y - 20.0) for x, y in folded(STRIP)]
        plain = [(x, y - 20.0) for x, y in expected(STRIP)]
        record = self.accepted(mesh(fold, comb, slit, wall), plain, comb, slit, wall)
        self.assertEqual((record['altered_curves'], record['curves']), (1, 4))

    def test_a_fold_in_a_thin_wall_keeps_the_wall(self):
        wall = [(0.0, 0.0), (30.0, 0.0), (30.0, 0.4), (4.0, 0.4005), (4.0, 0.3995), (4.3, 0.3995),
                (4.3, 0.4), (0.0, 0.4)]
        ring = [(0.0, 0.0), (30.0, 0.0), (30.0, 0.4), (4.0, 0.4005), (4.0, 0.4), (0.0, 0.4)]
        self.accepted(mesh(wall), ring)

    def test_holes_cavities_and_islands_stay(self):
        cavity, island = (HOLE, 1.0, 3.0), ([(4.0, 4.0), (6.0, 4.0), (6.0, 6.0), (4.0, 6.0)], 1.5, 2.5)
        record = self.accepted(mesh((folded(STRIP), 0.0, 4.0), cavity, island),
                               expected(STRIP), HOLE, island[0])
        side, = record['material_side']
        self.assertEqual((side['role'], side['inside_surfaces']), ('BODY', 0))
        # a fold in the wall of the cavity itself
        hole = [(3.0 - y, 3.0 + x) for x, y in ((0.0, 0.0), (2.3, 0.0), (2.3, 0.001), (2.0, 0.001),
                                                (2.0, -0.0005))] + [(3.0005, 7.0), (7.0, 7.0), (7.0, 3.0)]
        ring = [(3.0, 3.0), (3.0, 5.0), (3.0005, 5.0), (3.0005, 7.0), (7.0, 7.0), (7.0, 3.0)]
        record = self.accepted(mesh((SQUARE, 0.0, 4.0), (hole, 1.0, 3.0)), SQUARE, ring)
        self.assertEqual(record['material_side'][0]['role'], 'CAVITY')

    def test_tilted_planes(self):
        md = mesh(folded(STRIP))
        for tilt, direction in ((10.0, 1), (10.0, 18), (25.0, 40)):
            section, record = repair(md, z=2.0, tilt=tilt, direction=direction)
            whole = cut(mesh(expected(STRIP)), z=2.0, tilt=tilt, direction=direction)
            if any(c.points[:, 2].min() <= 0 or c.points[:, 2].max() >= 4 for c in whole.contours):
                section, record = repair(mesh(folded(STRIP), high=40.0), z=20.0, tilt=tilt,
                                         direction=direction)
                whole = cut(mesh(expected(STRIP), high=40.0), z=20.0, tilt=tilt,
                            direction=direction)
            self.assertIsNotNone(section, record.get('reasons'))
            self.assertEqual(section.contour_count, 1)
            self.assertAlmostEqual(abs(section.contours[0].area_mm2),
                                   abs(whole.contours[0].area_mm2), delta=1e-9)

    def test_the_order_of_the_triangles_does_not_matter(self):
        vertices, faces = prism(folded(STRIP), (HOLE, 1.0, 3.0))
        md = rps.prepare_mesh(vertices=vertices, faces=faces)
        first, record = repair(md)
        rng = np.random.default_rng(5)
        for _ in range(4):
            order, turn = rng.permutation(len(faces)), rng.integers(0, 3)
            names = rng.permutation(len(vertices))
            v = np.empty_like(vertices)
            v[names] = vertices
            again, other = repair(rps.prepare_mesh(
                vertices=v, faces=np.roll(names[faces[order]], turn, axis=1)))
            self.assertEqual(outlines(again), outlines(first))
            for key in ('displacement_mm', 'changed_area_mm2'):
                self.assertAlmostEqual(other[key], record[key], delta=1e-12)

    def test_again_changes_nothing(self):
        section, _ = repair(mesh(folded(STRIP)))
        ring = [tuple(p[:2]) for p in section.contours[0].points.tolist()]
        md = mesh(ring)
        service = ss.SectionService(md, mode=gi.ROBUST)
        outcome = service.section(rps.ReferencePlane.make(1, 0.0, 2.0, (0.0, 0.0)))
        self.assertEqual((outcome.status, outcome.corrected, outcome.records),
                         (ss.VALID, False, {}))
        again, record = repair(md)
        self.assertEqual((again, record['reason']), (None, ga.CONSISTENT))


class RefusalTests(unittest.TestCase):
    def refused(self, md, *reasons):
        section, record = repair(md)
        self.assertIsNone(section)
        self.assertEqual(record['status'], sc.REFUSED)
        self.assertIn(record['reason'], reasons)
        json.dumps(record, allow_nan=False)
        return record

    def test_a_thin_bridge_is_not_cut(self):
        ring = [(0.0, 0.0), (3.9, 0.0), (4.0, 5.0001), (6.0, 5.0001), (6.1, 0.0), (10.0, 0.0),
                (10.0, 10.0), (6.1, 10.0), (6.0, 4.9999), (4.0, 4.9999), (3.9, 10.0), (0.0, 10.0)]
        record = self.refused(mesh(ring), 'AREA_ABOVE_LIMIT')
        self.assertGreater(record['splinter_area_mm2'], 30.0)

    def test_a_slit_is_not_sealed(self):
        # its walls cross for 0.2 mm, behind them it is open
        ring = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (5.01, 10.0), (4.9999, 9.6), (4.9999, 9.4),
                (5.01, 9.0), (5.01, 5.0), (4.99, 5.0), (4.99, 9.0), (5.0001, 9.4), (5.0001, 9.6),
                (4.99, 10.0), (0.0, 10.0)]
        self.refused(mesh(ring), 'AREA_ABOVE_LIMIT', 'DISPLACEMENT_ABOVE_LIMIT')

    def test_a_tip_longer_than_the_limit_stays(self):
        for length, ok in ((0.04, True), (0.06, False)):
            x = 10.0 + length
            ring = [(0.0, 0.0), (10.0, 4.99999), (x, 5.001), (x, 4.999), (10.0, 5.00001), (0.0, 10.0)]
            self.assertEqual(repair(mesh(ring))[0] is not None, ok)

    def test_contours_are_never_merged(self):
        close = [(x + 9.9999, y) for x, y in SQUARE]
        hole = [(3.0, 3.0), (3.0, 10.0001), (4.0, 10.0001), (4.0, 3.0)]
        self.refused(mesh(SQUARE, close), 'SEPARATE_BODIES')
        self.refused(mesh(SQUARE, (hole, 1.0, 3.0)), 'SEPARATE_BODIES')
        # one body on two legs whose sides overlap by 0.00005 mm: still two contours
        legs = [(0.0, 0.0), (4.00005, 0.0), (4.00005, 3.0), (4.0, 3.0), (4.0, 0.0), (8.0, 0.0),
                (8.0, 4.0), (0.0, 4.0)]
        caps = [(0, 1, 2), (0, 2, 7), (2, 3, 7), (3, 6, 7), (3, 4, 5), (3, 5, 6)]
        vertices, faces = loft((legs, 0.0), (legs, 4.0), caps=caps)
        md = rps.prepare_mesh(vertices=vertices[:, [0, 2, 1]], faces=faces[:, ::-1])
        self.assertEqual(cut(md).contour_count, 2)
        self.assertEqual(len(np.unique(mo.of(md).component)), 1)
        self.refused(md, 'SECOND_READING')                          # a gap would do as well
        # the side of one leg is bent and crosses that of the other twice
        bent = [[(x if (x, y) != (4.0, 0.0) and (x, y) != (4.0, 3.0) else side, y)
                 for x, y in legs] for side in (4.0002, 3.9999, 4.0002)]
        vertices, faces = loft(*zip(bent, (0.0, 2.0, 4.0)), caps=caps)
        md = rps.prepare_mesh(vertices=vertices[:, [0, 2, 1]], faces=faces[:, ::-1])
        self.assertEqual(cut(md).contour_count, 2)
        record = self.refused(md, 'CURVES_MERGE')
        self.assertLess(record['disputed_area_mm2'], 0.0003)

    def test_a_contour_inside_the_defect(self):
        speck = [(4.1, 0.0003), (4.2, 0.0003), (4.2, 0.0007), (4.1, 0.0007)]
        self.refused(mesh(folded(STRIP), speck), 'CONTOUR_INSIDE_DEFECT')

    def test_a_contact_at_a_point_stays_unresolved(self):
        corner = [(10.0, 10.0), (12.0, 10.0), (12.0, 12.0), (10.0, 12.0)]
        md = mesh(folded(STRIP), corner)
        self.refused(md, 'CURVE_NOT_CLOSED', 'MATERIAL_SIDE_NOT_PROVEN', 'REPAIRED_NOT_VALID')

    def test_open_and_non_manifold_meshes(self):
        vertices, faces = prism(folded(STRIP))
        self.refused(rps.prepare_mesh(vertices=vertices, faces=faces[2:]), ga.OPEN_ORIENTED_CHAIN)
        lidless = rps.prepare_mesh(vertices=vertices, faces=faces[:-1])         # open elsewhere
        record = self.refused(lidless, 'MATERIAL_SIDE_NOT_PROVEN')
        self.assertEqual(record['side']['reason'], mo.NOT_CLOSED)
        fin = np.vstack([vertices, [(0.0, 10.0, 9.0)]])
        edge = len(vertices) - 1, len(vertices) - 2
        record = self.refused(rps.prepare_mesh(
            vertices=fin, faces=np.vstack([faces, [(*edge, len(vertices))]])), 'MATERIAL_SIDE_NOT_PROVEN')
        self.assertEqual(record['side']['reason'], mo.NON_MANIFOLD)

    def test_a_body_inside_a_body_or_inside_out(self):
        inner = [(x / 10.0 * 4.0 + 3.0, y / 10.0 * 4.0 + 3.0) for x, y in folded((4.0, .5, .002, .001))]
        self.refused(mesh(SQUARE, (inner, 1.0, 3.0)), 'CONTOUR_INSIDE_DEFECT',
                     'AREA_ABOVE_LIMIT')
        vertices, faces = prism(folded(STRIP))
        self.refused(rps.prepare_mesh(vertices=vertices, faces=faces[:, ::-1]), 'AREA_ABOVE_LIMIT',
                     'CONTOUR_INSIDE_DEFECT')

    def test_a_second_reading_is_refused(self):
        # four sectors around the point: turning the region around leaves no contact at a point
        cycles, cycle_of = [[(0, 1)]], {(0, 1): 0, (0, 2): 1, (0, 3): 2, (0, 4): 1}
        around = {0: [1, 2, 3, 4]}
        self.assertFalse(lr._other_reading_possible(
            [0], {0: -1}, {0: False, 1: False, 2: True}, cycles, cycle_of, around))
        self.assertTrue(lr._other_reading_possible(
            [0], {0: 2}, {0: True, 1: True, 2: True}, cycles, cycle_of, around))
        self.assertFalse(lr._other_reading_possible(                # no rule calls this a void
            [0], {0: 3}, {0: True, 1: True, 2: True}, cycles, cycle_of, around))


class OrientationTests(unittest.TestCase):
    def test_a_reversed_patch_is_read_the_right_way(self):
        vertices, faces = prism((SQUARE, 0.0, 4.0), (HOLE, 1.0, 3.0))
        for patch in ([2], [0, 1, 2], [13, 14]):
            stored = faces.copy()
            stored[patch] = stored[patch][:, ::-1]
            md = rps.prepare_mesh(vertices=vertices, faces=stored)
            before = md.faces.tobytes()
            service = ss.SectionService(md, mode=gi.ROBUST)
            outcome = service.section(rps.ReferencePlane.make(1, 0.0, 2.0, (0.0, 0.0)))
            self.assertEqual((outcome.status, outcome.corrected), (ss.VALID, True))
            record = outcome.records[sc.ORIENTATION_RETRY]
            self.assertEqual((record['status'], record['turned_faces']), (sc.ACCEPTED, len(patch)))
            self.assertEqual(outlines(outcome.section), [rounded(SQUARE), rounded(HOLE)])
            self.assertEqual([c.nesting_depth for c in sorted(
                outcome.section.contours, key=lambda c: c.area_mm2)], [1, 0])
            self.assertEqual(md.faces.tobytes(), before)
            json.dumps(outcome.evidence(), allow_nan=False)

    def test_a_reversed_patch_and_a_fold(self):
        vertices, faces = prism(folded(STRIP))
        faces[0] = faces[0][::-1]
        md = rps.prepare_mesh(vertices=vertices, faces=faces)
        service = ss.SectionService(md, mode=gi.ROBUST)
        outcome = service.section(rps.ReferencePlane.make(1, 0.0, 2.0, (0.0, 0.0)))
        self.assertEqual(outcome.status, ss.VALID)
        self.assertEqual(outcome.records[sc.LOCAL_CONTOUR_REPAIR]['turned_faces'], 1)
        self.assertEqual(outlines(outcome.section), [rounded(expected(STRIP))])

    def test_a_surface_whose_faces_agree_is_never_turned(self):
        vertices, faces = prism((SQUARE, 0.0, 4.0), (HOLE, 1.0, 3.0))
        for stored, sides in ((faces, [(True, 'BODY'), (True, 'CAVITY')]),
                              (faces[:, ::-1], [(False, 'INSIDE_OUT'), (False, 'BODY_IN_BODY')])):
            found = mo.of(rps.prepare_mesh(vertices=vertices, faces=stored))
            turned, evidence = found.flipped(np.arange(len(faces)))
            self.assertEqual((len(turned), evidence), (0, []))
            self.assertEqual([(proven, e.get('role') or e.get('why')) for proven, e in (
                found.material_side(c) for c in np.unique(found.component).tolist())], sides)

    def test_what_cannot_be_proven(self):
        vertices, faces = prism(SQUARE)
        faces[2] = faces[2][::-1]
        cases = [(np.vstack([vertices]), faces[1:], mo.NOT_CLOSED)]
        around = prism([(-5.0, -5.0), (5.0, -5.0), (5.0, 15.0), (-5.0, 15.0)], low=-1, high=5)
        cases.append((np.vstack([vertices, around[0]]), np.vstack([faces, around[1] + len(vertices)]),
                      mo.SIDE_NOT_PROVEN))                          # the surfaces cross
        plane = np.array([(1, 2, 4), (2, 3, 5), (3, 4, 1), (4, 5, 2), (5, 1, 3), (1, 2, 6),
                          (2, 3, 6), (3, 4, 6), (4, 5, 6), (5, 1, 6)]) - 1
        cases.append((np.random.default_rng(1).uniform(0, 1, (6, 3)), plane, mo.CONTRADICTORY))
        for v, f, reason in cases:
            md = rps.prepare_mesh(vertices=v, faces=f)
            turned, evidence = mo.of(md).flipped(np.arange(len(md.faces)))
            self.assertEqual(len(turned), 0)
            self.assertIn(reason, [e.get('reason') for e in evidence])

    def test_it_is_made_once_per_mesh_and_only_when_needed(self):
        md = mesh(SQUARE)
        plane = rps.ReferencePlane.make(1, 0.0, 2.0, (0.0, 0.0))
        with mock.patch.object(mo, 'SurfaceOrientation', side_effect=mo.SurfaceOrientation) as made:
            ss.SectionService(md, mode=gi.ROBUST).section(plane)
            self.assertEqual(made.call_count, 0)
            bad = mesh(folded(STRIP))
            for _ in range(3):
                ss.SectionService(bad, mode=gi.ROBUST).section(plane)
            self.assertEqual(made.call_count, 1)


class ServiceTests(unittest.TestCase):
    PLANE = rps.ReferencePlane.make(1, 0.0, 2.0, (0.0, 0.0))

    def test_order_and_the_one_attempt(self):
        md = mesh(folded(STRIP))
        outcome = ss.SectionService(md, mode=gi.ROBUST).section(self.PLANE)
        self.assertEqual(list(outcome.records), [
            sc.SMALL_OVERLAP_UNION, sc.CONTOUR_GRAPH_REBUILD, sc.LOCAL_CONTOUR_REPAIR])
        self.assertEqual((outcome.status, outcome.planned), (ss.VALID, outcome.sampled))
        with mock.patch.object(lr, 'repair_section') as never:
            for records in (dict(outcome.records), {sc.CONTOUR_GRAPH_REBUILD: {
                    'reason': ga.OPEN_ORIENTED_CHAIN}}):
                self.assertIsNone(ss.correct_rejected(
                    md, outcome.original, gi.AMBIGUOUS_MATERIAL, sc.SectionCorrections(
                        rebuild_contour_graph=True, repair_local_contours=True), records,
                    robust=True))
            never.assert_not_called()
        # an overlap within the older limits is still the older correction's
        small = mesh(folded((4.0, 0.02, 0.02, 0.001)))
        outcome = ss.SectionService(small, mode=gi.ROBUST).section(self.PLANE)
        self.assertEqual(list(outcome.records), [sc.SMALL_OVERLAP_UNION])

    def test_cold_warm_and_worker_agree(self):
        prep = gi.prepare(tg.trimesh.Trimesh(*prism(folded(STRIP)), process=False), gi.ROBUST)
        request = sw.SectionRequest(prep.mesh_data(), self.PLANE, gi.ROBUST, prep.policy,
                                    sc.AUTOMATIC, 30.0)
        cache, worker = ss.SectionCache(), sw.SectionWorker()
        self.addCleanup(worker.kill)
        outs = [request.compute(), request.compute(cache), request.compute(cache),
                worker.compute(request, sw.threading.Event())]
        self.assertEqual(cache.hits, 1)
        data = [(o.status, json.dumps(o.evidence(), sort_keys=True),
                 [c.points.tobytes() for c in o.section.contours]) for o in outs]
        self.assertEqual((outs[0].status, outs[0].corrected), (ss.VALID, True))
        self.assertTrue(all(d == data[0] for d in data))
        pickle.dumps(outs[0])

    def test_the_key_knows_the_rules(self):
        md = mesh(SQUARE)
        key = lambda c=sc.AUTOMATIC: ss.section_key(
            md.representation_sha256, self.PLANE, None, mode=gi.ROBUST, policy=None,
            corrections=c, max_tilt_deg=30.0)
        base = {f: getattr(sc.AUTOMATIC, f) for f in sc.AUTOMATIC.to_json()}
        keys = [key()] + [key(sc.SectionCorrections(**{**base, **change})) for change in (
            {'repair_local_contours': False}, {'restore_orientation': False},
            {'max_repair_area_mm2': 0.0005}, {'max_repair_displacement_mm': 0.04})]
        for module in (mo, ss):
            with mock.patch.object(module, 'VERSION', 'NEXT'):
                keys.append(key())
        self.assertEqual(len(set(keys)), len(keys))
        with self.assertRaises(ValueError):
            sc.SectionCorrections(max_repair_area_mm2=0.0)

    def sequence(self, outline=None, corrections=sc.AUTOMATIC, geometry=gi.ROBUST, **params):
        solid = tg.trimesh.Trimesh(*prism(outline or folded(STRIP)), process=False)
        return tg.sequence(solid, corrections, geometry, **params)[0]

    def test_layers_and_their_counts(self):
        before, after = self.sequence(corrections=OFF), self.sequence()
        self.assertEqual(before.layer_counts()[rls.UNRESOLVED], len(before))
        self.assertEqual(after.layer_counts()[rls.GEOMETRY_OK], len(after))
        for a, b in zip(before.layers, after.layers):
            self.assertEqual((a.plane_origin, a.plane_normal), (b.plane_origin, b.plane_normal))
            self.assertIs(type(b.planned_slice_result), rps.SliceResult)
        counts = sc.repair_counts(after)
        self.assertEqual(counts, {
            'contour_repairs': len(after), 'repaired_layers': len(after), 'united_overlaps': 0,
            'local_repairs': len(after), 'rebuilt_sections': 0, 'reoriented_sections': 0,
            'plane_shifts': 0, 'neighbour_recoveries': 0, 'unresolved_layers': 0})
        summary = sc.summary(after)
        self.assertEqual(summary['counts'], counts)
        self.assertLess(summary[sc.LOCAL_CONTOUR_REPAIR]['max_displacement_mm'], 0.0016)
        json.dumps(sc.records(after), allow_nan=False)
        self.assertNotIn(sc.ACCEPTED, json.dumps(after.to_json()))             # only in the log
        # a refused attempt is no repair
        refused = self.sequence(folded((4.0, 2.0, 0.001, 0.0005)))
        self.assertEqual((sc.repair_counts(refused)['contour_repairs'],
                          sc.repair_counts(refused)['unresolved_layers']), (0, len(refused)))
        # two places and an older correction in one sequence
        two = self.sequence(folded((2.0, 0.02, 0.02, 0.001), (6.0, 0.02, 0.02, 0.001)))
        self.assertEqual((sc.repair_counts(two)['united_overlaps'],
                          sc.repair_counts(two)['contour_repairs']), (2 * len(two), 2 * len(two)))

    def test_valid_sections_are_not_touched(self):
        a, b = (self.sequence(SQUARE, c) for c in (OFF, sc.AUTOMATIC))
        self.assertTrue(all(not l.section_corrections for l in b.layers))
        self.assertEqual([c.points.tobytes() for l in a.layers for c in l.slice_result.contours],
                         [c.points.tobytes() for l in b.layers for c in l.slice_result.contours])

    def test_a_pair_that_no_longer_holds_takes_the_repair_back(self):
        with mock.patch.object(rls, 'pairs_hold', return_value=False):
            seq = self.sequence()
        for layer in seq.layers:
            self.assertEqual(layer.geometric_status, rls.UNRESOLVED)
            self.assertIsNone(layer.planned_slice_result)
            record = layer.section_corrections[sc.LOCAL_CONTOUR_REPAIR]
            self.assertEqual((record['status'], record['reason']),
                             (sc.REFUSED, 'LAYER_PAIR_NOT_VALID'))
        self.assertEqual(sc.repair_counts(seq)['contour_repairs'], 0)

    def test_a_layer_freed_by_its_neighbour(self):
        seq, _ = tg.sequence(tg.solid(*tg.WALL), sc.AUTOMATIC, gi.ROBUST)
        counts = sc.repair_counts(seq)
        self.assertEqual((counts['rebuilt_sections'], counts['contour_repairs'],
                          counts['neighbour_recoveries']), (len(seq), 0, 0))
        del seq.layers[1].section_corrections[sc.CONTOUR_GRAPH_REBUILD]        # as if it was whole
        self.assertEqual(sc.repair_counts(seq)['neighbour_recoveries'], 1)

    def test_legacy_sections_keep_their_rules(self):
        """The legacy rules accept a crossing; the repair does not look at what is accepted."""
        a = self.sequence(corrections=OFF, geometry=gi.LEGACY)
        b = self.sequence(geometry=gi.LEGACY)
        self.assertEqual([c.points.tobytes() for l in a.layers for c in l.slice_result.contours],
                         [c.points.tobytes() for l in b.layers for c in l.slice_result.contours])
        self.assertTrue(all(not l.section_corrections for l in b.layers))


if __name__ == '__main__':
    unittest.main()
