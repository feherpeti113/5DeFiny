"""GEOMETRY-REPAIR-02: parameterized robustness fixtures.

Crossing contours, overlapping regions, holes, touching components and thin features are
ring sets in the plane (material on the left of every oriented ring). Each fixture runs
* through the exact arrangement (``geometry_arrangement.analyse``) under exactness-preserving
  transforms (translation, 90-degree rotation, mirror with reversed rings, scaling with the
  tolerance), with expected verdict, winding histogram and material area under the even-odd,
  non-zero and positive rules;
* as prism walls through the planar slicer section path (``slicer._slice_contours``) with
  ``geometry_preprocess.RobustSectionNormalizer``, with the expected rings or error codes.
Mesh gates (coordinate validation, topology certificate, deviation audit), the shared
preprocessing API for planar, reference-plane and nonplanar slicing, the knowledge store and
the preservation of the GEOMETRY-REPAIR-01 rules are tested on small synthetic meshes.
No ``numpy.testing`` (it spawns ``lscpu`` on import, numpy gh-22982).
"""

import hashlib
import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import trimesh

from core import mesh_identity as mi
from core import slicer
from core.slicing import geometry_arrangement as ga
from core.slicing import geometry_knowledge as gk
from core.slicing import geometry_normalization as gn
from core.slicing import geometry_preprocess as gp
from core.slicing import nonplanar_layers as npl
from core.slicing import reference_plane_slicing as rps
from core.slicing.planar_contours import ContourTopologyError, connect_segments

TAU = 1e-6
GR01_POLICY_SHA256 = '5919927b65b2846fe8125915de6cd49bd5223f0fb4a0a5f4f927154471dbc5e7'
GR01_CATALOGUE_SHA256 = '3d32c5ae1f6fd5b0e25f4bee2aa11745d66a1ad2306e352f9b5b5c985d64a324'
BOX_FACES = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
             [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]]


# ----------------------------------------------------------------------------- ring fixtures
def sq(x0, y0, side=1.0):
    return [(x0, y0), (x0 + side, y0), (x0 + side, y0 + side), (x0, y0 + side)]


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def rev(ring):
    return ring[::-1]


T3 = 3 * TAU
NECK = [(0.0, 0.0), (1.0, 0.0), (1.0, 0.5), (2.0, 0.5), (2.0, 0.0), (3.0, 0.0), (3.0, 1.0),
        (2.0, 1.0), (2.0, 0.5 + T3), (1.0, 0.5 + T3), (1.0, 1.0), (0.0, 1.0)]
CURL_IN = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (2.0, 4.0), (2.0, 1.0), (3.0, 1.0), (3.0, 2.0),
           (1.0, 2.0), (1.0, 4.0), (0.0, 4.0)]
TWIST_OUT = [(0.0, 0.0), (4.0, 0.0), (4.0, 2.0), (6.0, 4.0), (6.0, 2.0), (4.0, 4.0),
             (0.0, 4.0)]

# name: (category, rings, analyse verdict, winding histogram, areas (even-odd, non-zero,
#        positive) or None, rings after (accepting verdicts), pipeline expectation)
#   pipeline expectation: ('rings', n) or ('error', {codes that must be present})
FIXTURES = {
    # crossing contours
    'cross_two_squares': ('crossing', [sq(0, 0, 2), sq(0.75, 0.5, 2)], ga.AMBIGUOUS_MATERIAL,
                          {'0': 1, '1': 2, '2': 1}, (4.25, 6.125, 6.125), None,
                          ('error', {'INTERSECTING_CONTOURS', 'ARRANGEMENT_AMBIGUOUS_MATERIAL'})),
    'cross_bowtie': ('crossing', [[(0.0, 0.0), (2.0, 2.0), (2.0, 0.0), (0.0, 2.0)]],
                     ga.AMBIGUOUS_MATERIAL, {'-1': 1, '0': 1, '1': 1}, (2.0, 2.0, 1.0), None,
                     ('error', {'ARRANGEMENT_AMBIGUOUS_MATERIAL'})),
    'cross_plus': ('crossing', [rect(0, 1, 3, 2), rect(1, 0, 2, 3)], ga.AMBIGUOUS_MATERIAL,
                   {'0': 1, '1': 4, '2': 1}, (4.0, 5.0, 5.0), None,
                   ('error', {'ARRANGEMENT_AMBIGUOUS_MATERIAL'})),
    'cross_curl_inward': ('crossing', [CURL_IN], ga.AMBIGUOUS_MATERIAL, None, (13.0, 14.0, 14.0),
                          None, ('error', {'SELF_INTERSECTION',
                                           'ARRANGEMENT_AMBIGUOUS_MATERIAL'})),
    'cross_twist_outward': ('crossing', [TWIST_OUT], ga.AMBIGUOUS_MATERIAL, None,
                            (18.0, 18.0, 17.0), None,
                            ('error', {'ARRANGEMENT_AMBIGUOUS_MATERIAL'})),
    # overlapping regions
    'overlap_nested_same_orientation': ('overlap', [sq(0, 0, 4), sq(1, 1, 1)],
                                        ga.AMBIGUOUS_MATERIAL, {'1': 1, '2': 1},
                                        (15.0, 16.0, 16.0), None,
                                        ('error', {'WINDING_CONSENSUS'})),
    'overlap_duplicate_ring': ('overlap', [sq(0, 0), sq(0, 0)], ga.AMBIGUOUS_MATERIAL,
                               {'0': 1, '2': 1}, (0.0, 1.0, 1.0), None,
                               ('error', {'DUPLICATE_EDGE', 'ARRANGEMENT_AMBIGUOUS_MATERIAL'})),
    'overlap_shared_side_same_direction': ('overlap', [sq(0, 0, 2), rect(0, 0, 2, 1)],
                                           ga.AMBIGUOUS_MATERIAL, None, (2.0, 4.0, 4.0), None,
                                           ('error', {'ARRANGEMENT_AMBIGUOUS_MATERIAL'})),
    'overlap_shifted': ('overlap', [sq(0, 0, 2), sq(1, 0, 2)], ga.AMBIGUOUS_MATERIAL, None,
                        (4.0, 6.0, 6.0), None, ('error', {'ARRANGEMENT_AMBIGUOUS_MATERIAL'})),
    # holes
    'hole_simple': ('hole', [sq(0, 0, 4), rev(sq(1, 1, 2))], ga.CONSISTENT, {'0': 1, '1': 1},
                    (12.0, 12.0, 12.0), 2, ('rings', 2)),
    'hole_island_in_hole': ('hole', [sq(0, 0, 6), rev(sq(1, 1, 4)), sq(2, 2, 2)],
                            ga.CONSISTENT, None, (24.0, 24.0, 24.0), 3, ('rings', 3)),
    'hole_reversed_nesting': ('hole', [rev(sq(0, 0, 4)), sq(1, 1, 2)], ga.AMBIGUOUS_MATERIAL,
                              None, (12.0, 12.0, 0.0), None, ('error', {'WINDING_CONSENSUS'})),
    'hole_crossing_outer': ('hole', [sq(0, 0, 4), rev(rect(3, 1, 5, 2))],
                            ga.AMBIGUOUS_MATERIAL, None, (16.0, 16.0, 15.0), None,
                            ('error', {'ARRANGEMENT_AMBIGUOUS_MATERIAL'})),
    'hole_touching_edge': ('hole', [sq(0, 0, 4), rev(rect(1, 0, 2, 1))], ga.RECONSTRUCTED,
                           {'0': 1, '1': 1}, (15.0, 15.0, 15.0), 1, ('rings', 1)),
    'hole_touching_point': ('hole', [sq(0, 0, 4), rev([(1.5, 0.0), (2.0, 1.0), (1.0, 1.0)])],
                            ga.TOUCHING_AT_POINT, None, (15.5, 15.5, 15.5), None,
                            ('error', {'ARRANGEMENT_TOUCHING_AT_POINT'})),
    # touching components
    'touch_shared_edge': ('touching', [sq(0, 0), sq(1, 0)], ga.RECONSTRUCTED, {'0': 1, '1': 1},
                          (2.0, 2.0, 2.0), 1, ('rings', 1)),
    'touch_partial_edge': ('touching', [sq(0, 0, 2), sq(2, 1, 2)], ga.RECONSTRUCTED,
                           {'0': 1, '1': 1}, (8.0, 8.0, 8.0), 1, ('rings', 1)),
    'touch_corner': ('touching', [sq(0, 0), sq(1, 1)], ga.TOUCHING_AT_POINT, None,
                     (2.0, 2.0, 2.0), None, ('error', {'ARRANGEMENT_TOUCHING_AT_POINT'})),
    'touch_vertex_on_edge': ('touching', [sq(0, 0, 2), [(2.0, 1.0), (3.0, 0.0), (3.0, 2.0)]],
                             ga.TOUCHING_AT_POINT, None, (5.0, 5.0, 5.0), None,
                             ('error', {'ARRANGEMENT_TOUCHING_AT_POINT'})),
    'touch_reversed_neighbour': ('touching', [sq(0, 0), rev(sq(1, 0))], ga.AMBIGUOUS_MATERIAL,
                                 None, (2.0, 2.0, 1.0), None,
                                 ('error', {'ARRANGEMENT_AMBIGUOUS_MATERIAL'})),
    # thin features (relative to the tolerance)
    'thin_slot_3tau': ('thin', [sq(0, 0, 4), rev(rect(1, 1, 3, 1 + T3))], ga.CONSISTENT, None,
                       (16 - 2 * T3, 16 - 2 * T3, 16 - 2 * T3), 2, ('rings', 2)),
    'thin_wall_3tau': ('thin', [sq(0, 0, 4), rev(rect(1, 1, 2, 3)), rev(rect(2 + T3, 1, 3, 3))],
                       ga.CONSISTENT, None, None, 3, ('rings', 3)),
    'thin_neck_3tau': ('thin', [NECK], ga.CONSISTENT, {'1': 1}, None, 1, ('rings', 1)),
    'thin_gap_3tau': ('thin', [sq(0, 0), sq(1 + T3, 0)], ga.CONSISTENT, None, (2.0, 2.0, 2.0),
                      2, ('rings', 2)),
    'thin_gap_half_tau': ('thin', [sq(0, 0), sq(1 + 0.5 * TAU, 0)], ga.RECONSTRUCTED, None,
                          None, 1, ('rings', 1)),
    'thin_sliver_half_tau': ('thin', [rect(0, 0, 1, 0.5 * TAU)], ga.ZERO_LENGTH_SEGMENT, None,
                             None, None, ('error', {'ZERO_LENGTH_EDGE'})),
}
CATEGORIES = ('crossing', 'overlap', 'hole', 'touching', 'thin')


def oriented(rings):
    return [(r[i], r[(i + 1) % len(r)]) for r in rings for i in range(len(r))]


def transform(rings, name):
    """(rings, tolerance factor, area factor) under an exactness-preserving transform."""
    if name == 'identity':
        return rings, 1.0, 1.0
    if name == 'translate':
        return [[(x + 1024.5, y - 64.25) for x, y in r] for r in rings], 1.0, 1.0
    if name == 'rotate90':
        return [[(-y, x) for x, y in r] for r in rings], 1.0, 1.0
    if name == 'mirror_reversed':
        return [rev([(-x, y) for x, y in r]) for r in rings], 1.0, 1.0
    if name == 'scale8':
        return [[(8 * x, 8 * y) for x, y in r] for r in rings], 8.0, 64.0
    raise ValueError(name)


TRANSFORMS = ('identity', 'translate', 'rotate90', 'mirror_reversed', 'scale8')


def walls(rings, z0=0.0, z1=2.0):
    """Wall triangles of prisms over the oriented rings (outward for CCW rings)."""
    tris = []
    for ring in rings:
        n = len(ring)
        for i in range(n):
            (ax, ay), (bx, by) = ring[i], ring[(i + 1) % n]
            a0, b0, a1, b1 = (ax, ay, z0), (bx, by, z0), (ax, ay, z1), (bx, by, z1)
            tris += [[a0, b0, b1], [a0, b1, a1]]
    return np.array(tris, dtype=float)


def ring_area(path):
    p = np.asarray(path[:-1] if len(path) > 1 and np.array_equal(path[0], path[-1]) else path,
                   dtype=float)
    return 0.5 * float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - p[:, 1] * np.roll(p[:, 0], -1)))


def as_mesh(vertices, faces):
    return trimesh.Trimesh(vertices=np.asarray(vertices, dtype=float),
                           faces=np.asarray(faces, dtype=np.int64), process=False)


def box(lo=(0.0, 0.0, 0.0), hi=(10.0, 10.0, 10.0)):
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    vertices = [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]]
    return np.array(vertices, dtype=float), np.array(BOX_FACES, dtype=np.int64)


def two_boxes(offset):
    """Box [0, 10]^3 and a box whose lowest corner is (10, 10, 10) + offset (all axes)."""
    va, fa = box()
    vb, fb = box((10.0 + offset,) * 3, (20.0,) * 3)
    return np.vstack([va, vb]), np.vstack([fa, fb + len(va)])


def flap_box(height):
    vertices, faces = box()
    apex = len(vertices)
    vertices = np.vstack([vertices, [5.0, height, 0.0]])
    return vertices, np.vstack([faces, [[0, 1, apex]]])


def crack_box(offset):
    vertices, faces = box()
    copy = len(vertices)
    vertices = np.vstack([vertices, vertices[6] + [offset, 0.0, 0.0]])
    faces = faces.copy()
    faces[2:4][faces[2:4] == 6] = copy
    return vertices, faces


def duplicate_face_box():
    """Box + a copy of face 0 on exact duplicate vertex records (an index-level duplicate)."""
    vertices, faces = box()
    copy = len(vertices)
    vertices = np.vstack([vertices, vertices[[0, 2, 1]]])
    return vertices, np.vstack([faces, [[copy, copy + 1, copy + 2]]])


# ============================================================================= arrangement
class ArrangementFixtureTests(unittest.TestCase):
    def test_categories_are_covered(self):
        counts = {c: sum(1 for f in FIXTURES.values() if f[0] == c) for c in CATEGORIES}
        self.assertEqual(set(f[0] for f in FIXTURES.values()), set(CATEGORIES))
        self.assertTrue(all(n >= 3 for n in counts.values()), counts)

    def test_fixtures_under_transforms(self):
        for name, (category, rings, verdict, histogram, areas, after, _) in FIXTURES.items():
            for how in TRANSFORMS:
                with self.subTest(fixture=name, transform=how):
                    moved, tol_factor, area_factor = transform(rings, how)
                    result = ga.analyse(oriented(moved), TAU * tol_factor)
                    self.assertEqual(result['verdict'], verdict)
                    if histogram is not None:
                        self.assertEqual(result['winding_histogram'], histogram)
                    if areas is not None:
                        got = result['interpretation_areas_mm2']
                        for rule, expected in zip(('even_odd', 'nonzero', 'positive'), areas):
                            self.assertAlmostEqual(got[rule], expected * area_factor,
                                                   delta=1e-9 * area_factor * 64)
                    if verdict in ga.ACCEPTING:
                        self.assertEqual(len(result['rings']), after)
                        self.assertLessEqual(result['weld_deviation_mm'], TAU * tol_factor)
                        self.assertEqual(result['rounding_deviation_mm'], 0.0)

    def test_disagreement_areas_match_the_rules(self):
        for name, (_, rings, _, _, areas, _, _) in FIXTURES.items():
            if areas is None:
                continue
            with self.subTest(fixture=name):
                got = ga.analyse(oriented(rings), TAU)['interpretation_areas_mm2']
                eo, nz, pos = areas
                if got['even_odd_ne_nonzero'] == 0.0:
                    self.assertAlmostEqual(eo, nz, delta=1e-9)
                if got['ambiguous'] == 0.0:
                    self.assertAlmostEqual(eo, pos, delta=1e-9)
                    self.assertAlmostEqual(nz, pos, delta=1e-9)
                self.assertGreaterEqual(got['even_odd_ne_nonzero'], abs(nz - eo) - 1e-9)

    def test_reversing_an_accepted_section_is_never_accepted(self):
        # reversing every cut negates the winding: w in {0, 1} becomes {0, -1} (inverted)
        for name, (_, rings, verdict, _, _, _, _) in FIXTURES.items():
            if verdict not in ga.ACCEPTING:
                continue
            with self.subTest(fixture=name):
                result = ga.analyse(oriented([rev(r) for r in rings]), TAU)
                self.assertNotIn(result['verdict'], ga.ACCEPTING)

    def test_proper_crossings_are_never_accepted_at_any_angle(self):
        for name, (category, rings, *_rest) in FIXTURES.items():
            if category != 'crossing':
                continue
            for degrees in (0, 17, 30, 45, 71):
                c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
                moved = [[(c * x - s * y + 3.1, s * x + c * y - 7.7) for x, y in r]
                         for r in rings]
                with self.subTest(fixture=name, degrees=degrees):
                    result = ga.analyse(oriented(moved), TAU)
                    self.assertEqual(result['verdict'], ga.AMBIGUOUS_MATERIAL)
                    self.assertGreater(result['contacts'][ga.PROPER_CROSSING]
                                       + result['contacts'][ga.BRANCH_NODE], 0)

    def test_reconstruction_preserves_the_consensus_region(self):
        for name, (_, rings, verdict, _, areas, _, _) in FIXTURES.items():
            if verdict != ga.RECONSTRUCTED:
                continue
            with self.subTest(fixture=name):
                result = ga.analyse(oriented(rings), TAU)
                total = sum(ring_area(r) for r in result['rings'])
                expected = areas[0] if areas else result['interpretation_areas_mm2']['positive']
                self.assertAlmostEqual(total, expected, delta=1e-5)
                again = ga.analyse(oriented(result['rings']), TAU)
                self.assertEqual(again['verdict'], ga.CONSISTENT)
                rings_out = connect_segments(oriented(result['rings']), TAU)
                self.assertEqual(len(rings_out), len(result['rings']))

    def test_audit_agrees_with_arrangement_on_disjoint_rings(self):
        for name, (_, rings, verdict, *_rest) in FIXTURES.items():
            segments = oriented(rings)
            try:
                valid = connect_segments(segments, TAU)
            except ContourTopologyError:
                continue
            with self.subTest(fixture=name):
                audit = ga.ring_orientation_audit(valid, segments, TAU)
                self.assertEqual(audit['consistent'], verdict == ga.CONSISTENT)
                self.assertEqual(audit['unmatched'], 0)

    def test_invalid_and_degenerate_inputs_fail_closed(self):
        cases = {
            ga.INVALID_INPUT: [((0.0, 0.0), (math.nan, 1.0)), ((math.nan, 1.0), (0.0, 0.0))],
            ga.OPEN_ORIENTED_CHAIN: oriented([sq(0, 0)])[:3],
            ga.UNORIENTED_SEGMENT: oriented([sq(0, 0)]),
        }
        for verdict, segments in cases.items():
            with self.subTest(verdict=verdict):
                unoriented = 1 if verdict == ga.UNORIENTED_SEGMENT else 0
                self.assertEqual(ga.analyse(segments, TAU, unoriented=unoriented)['verdict'],
                                 verdict)
        # an antiparallel spike encloses no area: it cancels, the material region is unchanged
        spike = oriented([sq(0, 0)]) + [((1.0, 1.0), (1.5, 1.5)), ((1.5, 1.5), (1.0, 1.0))]
        cancelled = ga.analyse(spike, TAU)
        self.assertEqual((cancelled['verdict'], len(cancelled['rings'])), (ga.RECONSTRUCTED, 1))
        self.assertAlmostEqual(cancelled['arrangement']['cancelled_length_mm'],
                               math.sqrt(0.5), delta=1e-12)   # per undirected sub-edge
        self.assertAlmostEqual(ring_area(cancelled['rings'][0]), 1.0, delta=1e-12)
        triple = [(p, q) for p, q in oriented([sq(0, 0)])] + [
            ((0.0, 0.0), (0.0, 0.5 * TAU)), ((0.0, 0.5 * TAU), (0.0, TAU * 1.2))]
        self.assertEqual(ga.analyse(triple, TAU)['verdict'], ga.AMBIGUOUS_VERTEX)
        budget = ga.analyse(oriented([sq(0, 0)]), TAU, max_edges=3)
        self.assertEqual((budget['verdict'], budget['limit']), (ga.BUDGET_EXCEEDED, 'max_edges'))
        with self.assertRaises(ValueError):
            ga.analyse(oriented([sq(0, 0)]), 0.0)

    def test_unaffected_ring_cast_skips_its_own_first_edge(self):
        # regression (found by mirror_reversed): the ring walk starts at its smallest node,
        # which is not the first input segment here; the cast must skip the walked edge
        ring = [(0.0, 4.0), (-4.0, 4.0), (-4.0, 0.0), (0.0, 0.0)]
        for rings in ([ring], [ring, rev(sq(-3.0, 1.0, 2.0))]):
            with self.subTest(rings=len(rings)):
                result = ga.analyse(oriented(rings), TAU)
                self.assertEqual(result['verdict'], ga.CONSISTENT)
                self.assertEqual(result['winding_histogram'],
                                 {'1': 1} if len(rings) == 1 else {'0': 1, '1': 1})

    def test_record_is_deterministic_and_json_ready(self):
        segments = oriented(FIXTURES['cross_plus'][1])
        first = json.dumps(ga.analyse(segments, TAU), sort_keys=True, allow_nan=False)
        self.assertEqual(first, json.dumps(ga.analyse(list(segments), TAU), sort_keys=True))
        self.assertEqual(ga.interpretations(-1), {'even_odd': True, 'nonzero': True,
                                                  'positive': False})
        self.assertEqual([ga.region_class(w) for w in (0, 1, 2, -1)],
                         [ga.VOID, ga.MATERIAL, ga.MULTIPLY_COVERED, ga.INVERTED])


# ============================================================================= section path
class SectionPipelineTests(unittest.TestCase):
    def run_case(self, rings, normalizer):
        return slicer._slice_contours(walls(rings), 1.0, TAU, preserve_order=False,
                                      section_normalization=normalizer)

    def test_fixtures_through_the_slicer(self):
        for name, (_, rings, verdict, _, _, _, (kind, expected)) in FIXTURES.items():
            with self.subTest(fixture=name):
                normalizer = gp.RobustSectionNormalizer()
                if kind == 'rings':
                    rings_out = self.run_case(rings, normalizer)
                    self.assertEqual(len(rings_out), expected)
                else:
                    with self.assertRaises(ContourTopologyError) as ctx:
                        self.run_case(rings, normalizer)
                    codes = {d['code'] for d in ctx.exception.diagnostics}
                    self.assertTrue(expected <= codes, codes)
                record = normalizer.to_json()
                json.dumps(record, allow_nan=False)
                if verdict == ga.RECONSTRUCTED:
                    self.assertEqual(record['arrangement']['counts'].get(ga.RECONSTRUCTED), 1)

    def test_valid_sections_are_identical_to_default_and_gr01(self):
        for name, (_, rings, verdict, *_rest) in FIXTURES.items():
            if verdict != ga.CONSISTENT:
                continue
            with self.subTest(fixture=name):
                default = self.run_case(rings, None)
                gr01 = self.run_case(rings, gn.SectionNormalizer())
                robust = self.run_case(rings, gp.RobustSectionNormalizer())
                for a, b, c in zip(default, gr01, robust):
                    self.assertTrue(np.array_equal(np.asarray(a), np.asarray(b)))
                    self.assertTrue(np.array_equal(np.asarray(a), np.asarray(c)))

    def test_gr01_rejects_what_the_arrangement_classifies(self):
        for name in ('touch_shared_edge', 'cross_two_squares', 'hole_touching_edge'):
            with self.subTest(fixture=name):
                with self.assertRaises(ContourTopologyError):
                    self.run_case(FIXTURES[name][1], gn.SectionNormalizer())

    def test_options_switch_the_gates_off(self):
        off = gp.RobustnessPolicy(orientation_audit=False, arrangement=False)
        normalizer = gp.RobustSectionNormalizer(off)
        self.assertFalse(normalizer.wants_segment_faces)
        self.assertEqual(len(self.run_case(FIXTURES['overlap_nested_same_orientation'][1],
                                           normalizer)), 2)
        with self.assertRaises(ContourTopologyError) as ctx:
            self.run_case(FIXTURES['touch_shared_edge'][1], normalizer)
        self.assertNotIn('ARRANGEMENT_RECONSTRUCTED',
                         {d['code'] for d in ctx.exception.diagnostics})

    def test_ineligible_codes_are_left_unchanged(self):
        normalizer = gp.RobustSectionNormalizer()
        with self.assertRaises(ContourTopologyError) as ctx:
            self.run_case([rect(0, 0, 1, 0.5 * TAU)], normalizer)
        self.assertIn('ZERO_LENGTH_EDGE', {d['code'] for d in ctx.exception.diagnostics})
        self.assertEqual(normalizer.to_json()['arrangement']['counts'].get('not_eligible'), 1)

    def test_nonfinite_cut_is_reported_not_crashed(self):
        normalizer = gn.SectionNormalizer()
        segments = oriented([sq(0, 0)])
        with self.assertRaises(ContourTopologyError) as ctx:
            normalizer.connect(segments, [((math.nan, 0.0), (0.0, 0.0))], TAU, 0.1 * TAU)
        self.assertIn('INVALID_ENDPOINT', {d['code'] for d in ctx.exception.diagnostics})


# ============================================================================= mesh gates
class MeshGateTests(unittest.TestCase):
    def test_coordinate_validation_codes(self):
        v, f = box()
        bad_nan = v.copy()
        bad_nan[3, 1] = math.nan
        bad_inf = v.copy()
        bad_inf[5, 2] = math.inf
        far = v + [1e12, 0.0, 0.0]
        huge = v.copy()
        huge[0] = [-1e308, 0.0, 0.0]
        huge[6] = [1e308, 10.0, 10.0]
        cases = {'NONFINITE_COORDINATE': (bad_nan, f), 'NONFINITE_EXTENT': (huge, f),
                 'COORDINATE_PRECISION_INSUFFICIENT': (far, f),
                 'INVALID_FACE_INDEX': (v, np.vstack([f, [[0, 1, 99]]])),
                 'EMPTY_MESH': (v, np.zeros((0, 3), dtype=np.int64)),
                 'DEGENERATE_EXTENT': (np.zeros((3, 3)), np.array([[0, 1, 2]])),
                 'INVALID_ARRAY': (v[:, :2], f)}
        for code, (vertices, faces) in cases.items():
            with self.subTest(code=code):
                record = gp.validate_coordinates(vertices, faces)
                self.assertEqual(record['status'], gp.INVALID)
                self.assertIn(code, record['codes'])
        self.assertIn('NONFINITE_COORDINATE', gp.validate_coordinates(bad_inf, f)['codes'])
        ok = gp.validate_coordinates(v, f)
        self.assertEqual((ok['status'], ok['codes']), (gp.VALID, []))
        self.assertGreater(ok['ulps_per_resolution'], 1e6)

    def test_prepare_rejects_invalid_input_and_gr01_hardening(self):
        v, f = box()
        v[3, 1] = math.nan
        with self.assertRaises(gp.GeometryPreprocessError) as ctx:
            gp.prepare_geometry(as_mesh(v, f))
        self.assertEqual(ctx.exception.record['status'], gp.REJECTED)
        self.assertIn('NONFINITE_COORDINATE', [d['code'] for d in ctx.exception.diagnostics])
        with self.assertRaises(ValueError):
            gn.normalize_mesh(as_mesh(v, f))
        with self.assertRaises(ValueError):
            gn.contour_tolerance([[0.0, 0.0, 0.0], [math.inf, 1.0, 1.0]])

    def test_valid_box_is_unchanged_and_certified(self):
        mesh = as_mesh(*box())
        prepared = gp.prepare_geometry(mesh)
        self.assertIs(prepared.mesh, mesh)
        self.assertEqual((prepared.record['decision'], prepared.record['violations']),
                         (gp.UNCHANGED, []))
        cert = prepared.record['certificate_before']
        self.assertEqual((cert['closed_components'], cert['genus_sum'],
                          cert['euler_characteristic'], cert['nonmanifold_vertices']),
                         (1, 0, 2, 0))
        self.assertAlmostEqual(cert['closed_volume_mm3'], 1000.0, delta=1e-9)

    def test_accepted_repairs_pass_certificate_and_audit(self):
        tau = gn.contour_tolerance([[0.0, 0.0, 0.0], [10.0, 10.0, 10.0]])
        for name, (vertices, faces), deviation in (
                ('crack', crack_box(0.5 * tau), 0.5 * tau),
                ('flap', flap_box(0.01), 0.01)):
            with self.subTest(case=name):
                prepared = gp.prepare_geometry(as_mesh(vertices, faces))
                record = prepared.record
                self.assertEqual(record['decision'], gp.ACCEPTED, record['violations'])
                self.assertIsNot(prepared.mesh, None)
                self.assertTrue(record['certificate_after']['closed_oriented_manifold'])
                self.assertEqual(record['certificate_after']['genus_sum'], 0)
                self.assertAlmostEqual(record['deviation_audit']['hausdorff_bound_mm'],
                                       deviation, delta=1e-15)
                self.assertTrue(record['deviation_audit']['record_within_bound'])
        flap = gp.prepare_geometry(as_mesh(*flap_box(0.01))).record
        self.assertEqual(flap['expected_deltas'], {
            'faces': -1, 'referenced_vertices': -1, 'edges': -2, 'boundary_edges': -2,
            'nonmanifold_edges': -1, 'euler_characteristic': 0})

    def test_certificate_rejects_what_gr01_applies(self):
        for name, mesh, violation in (
                ('corner_pinch', as_mesh(*two_boxes(6e-7)), 'NONMANIFOLD_VERTICES_INCREASED'),
                ('duplicate_face', as_mesh(*duplicate_face_box()),
                 'DUPLICATE_FACES_INCREASED')):
            with self.subTest(case=name):
                _, gr01 = gn.normalize_mesh(mesh)
                self.assertTrue(gr01['changed'])
                prepared = gp.prepare_geometry(mesh)
                self.assertEqual(prepared.record['decision'], gp.REJECTED)
                self.assertIn(violation, prepared.record['violations'])
                self.assertIs(prepared.mesh, mesh)
                self.assertEqual(prepared.record['max_mesh_deviation_mm'], 0.0)

    def test_deviation_limit_rejects_the_whole_normalization(self):
        mesh = as_mesh(*flap_box(0.04))
        _, gr01 = gn.normalize_mesh(mesh)
        self.assertEqual(gr01['counts'][gn.DANGLING_FLAP_FACE], {'APPLIED': 1})
        strict = gp.prepare_geometry(mesh, gp.RobustnessPolicy(max_mesh_deviation_mm=0.02))
        self.assertEqual(strict.record['decision'], gp.REJECTED)
        self.assertIn('DEVIATION_ABOVE_LIMIT', strict.record['violations'])
        self.assertIs(strict.mesh, mesh)
        self.assertEqual(gp.prepare_geometry(mesh).record['decision'], gp.ACCEPTED)

    def test_deviation_audit_detects_forged_results(self):
        v, f = box()
        w = gn.contour_tolerance(v)
        moved = v.copy()
        moved[6] += [1e-3, 0.0, 0.0]
        audit = gp.deviation_audit(v, f, moved, f, weld_tolerance_mm=w, limit_mm=0.05)
        self.assertIn('NEW_COORDINATE', audit['violations'])
        extra = gp.deviation_audit(v, f, v, np.vstack([f, [[0, 6, 1]]]), weld_tolerance_mm=w,
                                   limit_mm=0.05)
        self.assertIn('NEW_FACE', extra['violations'])
        dropped = gp.deviation_audit(v, f, v, f[1:], weld_tolerance_mm=w, limit_mm=0.05)
        self.assertIn('DEVIATION_ABOVE_LIMIT', dropped['violations'])
        self.assertAlmostEqual(dropped['hausdorff_bound_mm'], 10.0 / math.sqrt(2), delta=1e-12)
        island_v = np.vstack([v, [[20.0, 0.0, 0.0], [21.0, 0.0, 0.0], [20.0, 1.0, 0.0]]])
        island_f = np.vstack([f, [[8, 9, 10]]])
        gone = gp.deviation_audit(island_v, island_f, v, f, weld_tolerance_mm=w, limit_mm=0.05)
        self.assertIn('UNBOUNDED_REMOVAL', gone['violations'])
        same = gp.deviation_audit(v, f, v, f, weld_tolerance_mm=w, limit_mm=0.05)
        self.assertEqual((same['violations'], same['hausdorff_bound_mm']), ([], 0.0))

    def test_policy_validation(self):
        for bad in (dict(max_mesh_deviation_mm=-1.0), dict(max_mesh_deviation_mm=math.nan),
                    dict(arrangement=1), dict(min_ulps_per_resolution=0),
                    dict(normalization=gn.NormalizationPolicy(max_flap_height_mm=-1.0))):
            with self.subTest(policy=bad):
                with self.assertRaises(ValueError):
                    gp.RobustnessPolicy(**bad).validate()
        default = gp.RobustnessPolicy()
        self.assertEqual(default.sha256(), gp.RobustnessPolicy().sha256())
        self.assertNotEqual(default.sha256(),
                            gp.RobustnessPolicy(arrangement=False).sha256())
        self.assertEqual(default.to_json()['normalization']['version'], gn.VERSION)


# ============================================================================= shared API
class SharedPreprocessTests(unittest.TestCase):
    def test_one_preparation_feeds_all_three_slicers(self):
        mesh = as_mesh(*box())
        prepared = gp.prepare_geometry(mesh)
        tau = gn.contour_tolerance(mesh.bounds)
        planar = slicer._slice_contours(np.asarray(mesh.triangles), 5.0, tau,
                                        preserve_order=False,
                                        section_normalization=prepared.section_normalizer())
        self.assertEqual(len(planar), 1)
        self.assertAlmostEqual(ring_area(planar[0]), 100.0, delta=1e-9)
        md = prepared.mesh_data()
        self.assertIs(md, prepared.mesh_data())
        self.assertTrue(prepared.record['mesh_data']['geometry_equal_prepared'])
        reference = rps.slice_at(md, 1, 0.0, 5.0)
        self.assertEqual(reference.status, rps.VISIBLE_SLICE)
        self.assertAlmostEqual(abs(reference.contours[0].area_mm2), 100.0, delta=1e-9)
        layer = npl.section_at(md, npl.ProfileField.flat(), 5.0)
        self.assertEqual(layer.status, npl.VALID)
        self.assertAlmostEqual(sum(c.param_area_mm2 for c in layer.contours), 100.0,
                               delta=1e-9)
        self.assertEqual(mi.geometry_sha256(md), prepared.record['prepared']['geometry_sha256'])

    def test_repaired_mesh_is_what_every_slicer_receives(self):
        mesh = as_mesh(*flap_box(0.01))
        prepared = gp.prepare_geometry(mesh)
        self.assertEqual(prepared.record['decision'], gp.ACCEPTED)
        md = prepared.mesh_data()
        self.assertEqual(len(md.faces), 12)
        self.assertEqual(set(md.edge_face_count.values()), {2})
        self.assertNotEqual(prepared.record['prepared']['geometry_sha256'],
                            prepared.record['original']['geometry_sha256'])
        self.assertEqual(len(rps.slice_at(md, 1, 0.0, 5.0).contours), 1)

    def test_planar_slicing_of_a_valid_mesh_is_bit_identical(self):
        mesh = as_mesh(*box(hi=(10.0, 8.0, 3.0)))
        prepared = gp.prepare_geometry(mesh)
        kwargs = dict(layer_height=0.5, infill=20.0, line_width=0.4, include_travel=True)
        default = slicer.generate_planar_segments(mesh, **kwargs)
        robust = slicer.generate_planar_segments(prepared.mesh, **kwargs,
                                                 **prepared.planar_kwargs())

        def digest(segments):
            h = hashlib.sha256()
            for s in segments:
                h.update(json.dumps([s.kind, s.motion_type, s.layer_id, s.extruding]).encode())
                for p in s.points:
                    h.update(np.array([p.x, p.y, p.z, p.nx, p.ny, p.nz, p.e, p.f]).tobytes())
            return h.hexdigest()
        self.assertEqual(digest(default), digest(robust))

    def test_prepare_stl_records_the_file_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'box.stl'
            as_mesh(*box()).export(path)
            prepared = gp.prepare_stl(path)
        self.assertEqual(prepared.record['source']['file'], 'box.stl')
        self.assertTrue(mi.is_sha256(prepared.record['source']['file_sha256']))
        self.assertEqual(prepared.status, gp.PREPARED)


# ============================================================================= knowledge
class KnowledgeStoreTests(unittest.TestCase):
    def test_rules_observations_and_idempotent_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'knowledge.sqlite'
            with gk.GeometryKnowledgeStore(path) as store:
                first = store.register_rules(gp.knowledge_records(), 'GEOMETRY-REPAIR-02')
                self.assertEqual(first, {'inserted': 13, 'unchanged': 0})
                self.assertEqual(store.register_rules(gn.knowledge_records(), 'x'),
                                 {'inserted': 0, 'unchanged': 8})
                prepared = gp.prepare_geometry(as_mesh(*flap_box(0.01)))
                normalizer = prepared.section_normalizer()
                observations = gk.observations_from_preprocess(
                    prepared.record, normalizer.to_json(), model='flap_box', status='TEST')
                added = [store.add_observation(task='T', source_ref='unit', **o)
                         for o in observations]
                self.assertTrue(all(added))
                again = [store.add_observation(task='T', source_ref='unit', **o)
                         for o in observations]
                self.assertFalse(any(again))
                export = store.export()
            with gk.GeometryKnowledgeStore(path) as store:
                self.assertEqual(store.export(), export)
                rules = {r['rule'] for r in store.rules()}
                self.assertEqual(rules, set(gn.RULE_IDS) | set(gp.RULE_IDS))
                flap = store.observations(gn.DANGLING_FLAP_FACE)
                self.assertEqual([o['outcome'] for o in flap], ['APPLIED'])
                self.assertEqual(flap[0]['physical_status'], gk.PHYSICAL_STATUS)

    def test_immutable_rules_and_constraints(self):
        with tempfile.TemporaryDirectory() as tmp:
            with gk.GeometryKnowledgeStore(Path(tmp) / 'k.sqlite') as store:
                store.register_rules(gn.knowledge_records(), 'GEOMETRY-REPAIR-01')
                changed = gn.knowledge_records()[0]
                changed['tolerance'] = 'loose'
                with self.assertRaises(gk.KnowledgeStoreError):
                    store.register_rules([changed], 'x')
                with self.assertRaises(gk.KnowledgeStoreError):
                    store.add_observation(outcome='X', task='T', source_ref='s', evidence={},
                                          deviation_mm=math.inf)
                with self.assertRaises(gk.KnowledgeStoreError):
                    store.add_observation(outcome='X', task='T', source_ref='s', evidence={},
                                          rule_id='NO_SUCH_RULE_V1')
                with self.assertRaises(Exception):
                    store.connection.execute(
                        "INSERT INTO observations(observation_id, outcome, task, source_ref, "
                        "evidence_level, physical_status, evidence_json) VALUES "
                        "('x', 'SAFE', 't', 's', 'PHYSICALLY_VALIDATED', 'QUALIFIED', '{}')")


# ============================================================================= preservation
class PreservationTests(unittest.TestCase):
    def test_gr01_rules_policy_and_catalogue_are_unchanged(self):
        self.assertEqual(gn.NormalizationPolicy().sha256(), GR01_POLICY_SHA256)
        digest = hashlib.sha256(json.dumps(gn.knowledge_records(), sort_keys=True)
                                .encode()).hexdigest()
        self.assertEqual(digest, GR01_CATALOGUE_SHA256)
        self.assertEqual(len(gn.RULE_IDS), 8)
        combined = gp.knowledge_records()
        self.assertEqual(combined[:8], gn.knowledge_records())
        self.assertEqual([r['rule'] for r in combined[8:]], list(gp.RULE_IDS))
        self.assertFalse(set(gp.RULE_IDS) & set(gn.RULE_IDS))
        self.assertEqual(gp.RobustnessPolicy().normalization.sha256(), GR01_POLICY_SHA256)

    def test_robust_normalizer_keeps_gr01_section_events(self):
        tau = TAU
        ring = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (10.0 - 0.5 * tau, 10.0), (0.0, 10.0)]
        tris = walls([ring])
        gr01, robust = gn.SectionNormalizer(), gp.RobustSectionNormalizer()
        a = slicer._slice_contours(tris, 1.0, tau, preserve_order=False,
                                   section_normalization=gr01)
        b = slicer._slice_contours(tris, 1.0, tau, preserve_order=False,
                                   section_normalization=robust)
        self.assertEqual(len(a), len(b))
        for p, q in zip(a, b):
            self.assertTrue(np.array_equal(np.asarray(p), np.asarray(q)))
        self.assertEqual(gr01.to_json()['events'],
                         robust.to_json()['section_normalization']['events'])


if __name__ == '__main__':
    unittest.main()
