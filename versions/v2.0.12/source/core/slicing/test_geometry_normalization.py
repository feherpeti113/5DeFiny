"""GEOMETRY-REPAIR-01: parameterized repair fixtures and tests for
core.slicing.geometry_normalization and the opt-in section hook of core.slicer.

The fixture factories and the case tables MESH_CASES / SECTION_CASES are also used by the
run probe that reports the synthetic results; every case states its expected outcome.
"""
import json
import math
import random
import unittest

import numpy as np
import trimesh

from core import mesh_identity as mi
from core import slicer
from core.slicing import geometry_normalization as gn
from core.slicing.planar_contours import ContourTopologyError

# ----------------------------------------------------------------------------- fixtures

BOX_FACES = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
             [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]]
TAU_10 = gn.contour_tolerance([[0.0, 0.0, 0.0], [10.0, 10.0, 10.0]])   # tau of a 10 mm box


def as_mesh(vertices, faces):
    return trimesh.Trimesh(vertices=np.asarray(vertices, dtype=float),
                           faces=np.asarray(faces, dtype=np.int64), process=False)


def box(lo=(0.0, 0.0, 0.0), hi=(10.0, 10.0, 10.0)):
    """Closed, outward-oriented box (8 vertices, 12 faces)."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    vertices = [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]]
    return np.array(vertices, dtype=float), np.array(BOX_FACES, dtype=np.int64)


def edge_split_box(d):
    """Closed box; the bottom-front edge 0->1 carries an extra vertex m at distance d from 0.
    Edge (0, m) is a zero-length edge for d <= w; four faces replace two."""
    vertices, faces = box()
    m = len(vertices)
    vertices = np.vstack([vertices, vertices[0] + [d, 0.0, 0.0]])
    faces = [f for f in faces.tolist() if f not in ([0, 2, 1], [0, 1, 5])]
    faces += [[2, 1, m], [2, m, 0], [5, 0, m], [5, m, 1]]
    return vertices, np.array(faces, dtype=np.int64)


def crack_box(offset):
    """The two top faces use a copy of corner 6 shifted by +offset in X: a crack (4 open
    edges) for any offset > 0, closed by the weld when offset <= w."""
    vertices, faces = box()
    copy = len(vertices)
    vertices = np.vstack([vertices, vertices[6] + [offset, 0.0, 0.0]])
    faces = faces.copy()
    faces[2:4][faces[2:4] == 6] = copy
    return vertices, faces


def ambiguous_box(spacing):
    """Corner 6 split three ways along +X at 0, s, 2s (top faces use s, one back face 2s):
    single-linkage chains them, but the cluster diameter 2s exceeds w when s <= w < 2s."""
    vertices, faces = crack_box(spacing)
    second = len(vertices)
    vertices = np.vstack([vertices, vertices[6] + [2 * spacing, 0.0, 0.0]])
    faces = faces.copy()
    faces[9][faces[9] == 6] = second
    return vertices, faces


def flap_box(height, *, direction='plane', reverse=False, conflict=False, shared_apex=False,
             double=False):
    """Box + a flap face on the bottom-front edge (0, 1); apex at the edge midpoint offset by
    ``height`` (direction: 'plane' = in the bottom face plane, 'inside' / 'outside' = a fin
    at 45 degrees into / out of the solid). Variants make the rule reject."""
    vertices, faces = box()
    unit = {'plane': (0.0, 1.0, 0.0), 'inside': (0.0, math.sqrt(0.5), math.sqrt(0.5)),
            'outside': (0.0, -math.sqrt(0.5), -math.sqrt(0.5))}[direction]
    apex = np.array([5.0, 0.0, 0.0]) + height * np.array(unit)
    a = len(vertices)
    vertices = np.vstack([vertices, apex])
    faces = faces.tolist()
    if conflict:
        faces[0] = [0, 1, 2]                    # bottom face now traverses 0->1 like front
    faces.append([1, 0, a] if reverse else [0, 1, a])
    if double:
        b = len(vertices)
        vertices = np.vstack([vertices, np.array([5.0, 0.0, 0.0]) + 0.5 * height *
                              np.array(unit)])
        faces.append([0, 1, b])
    if shared_apex:
        q = len(vertices)
        vertices = np.vstack([vertices, [[6.0, 5.0, 0.0], [4.0, 5.0, 0.0]]])
        faces.append([a, q, q + 1])
    return vertices, np.array(faces, dtype=np.int64)


def prism(polygon, z0=0.0, z1=2.0, *, caps=True):
    """Closed prism over a convex CCW polygon (fan caps); ``caps=False``: walls only."""
    n = len(polygon)
    vertices = [[x, y, z0] for x, y in polygon] + [[x, y, z1] for x, y in polygon]
    faces = []
    for i in range(n):
        j = (i + 1) % n
        faces += [[i, j, n + j], [i, n + j, n + i]]
    if caps:
        faces += [[0, i + 1, i] for i in range(1, n - 1)]
        faces += [[n, n + i, n + i + 1] for i in range(1, n - 1)]
    return np.array(vertices, dtype=float), np.array(faces, dtype=np.int64)


def chain_square(w):
    """10 mm square whose top edge carries a collinear vertex at distance w from the corner
    (10, 10): the sliver wall quad cuts into two chained pieces of 0.25 w and 0.75 w."""
    return [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (10.0 - w, 10.0), (0.0, 10.0)]


def pyramid_walls(center, side, apex_z, base_z):
    cx, cy = center
    h = side / 2.0
    base = [(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h)]
    apex = (cx, cy, apex_z)
    return [np.array([[*base[i], base_z], [*base[(i + 1) % 4], base_z], apex])
            for i in range(4)]


def polyline_distance(point, ring):
    """Distance from a 2-D point to a closed polyline (vertex array without repeat)."""
    point = np.asarray(point, dtype=float)
    best = math.inf
    for a, b in zip(ring, np.roll(ring, -1, axis=0)):
        d = b - a
        t = 0.0 if not d.any() else min(1.0, max(0.0, float((point - a) @ d) / float(d @ d)))
        best = min(best, float(np.linalg.norm(a + t * d - point)))
    return best


def triangles_of(vertices, faces):
    return np.asarray(vertices, dtype=float)[np.asarray(faces)]


def section_triangles(case):
    """Triangles, plane z, tolerance and plane epsilon of a SECTION_CASES entry."""
    kind, p = case['kind'], case['param']
    if kind == 'chain':
        tris = list(triangles_of(*prism(chain_square(p), 0.0, 2.0, caps=False)))
        return tris, 0.5, 1e-6, 1e-7
    if kind == 'island':
        side, dz = p
        tris = list(triangles_of(*prism(chain_square(1.0), 0.0, 2.0, caps=False)))
        tris += pyramid_walls((15.0, 5.0), side, 1.0 + dz, 0.0)
        return tris, 1.0, 1e-6, 1e-7
    if kind == 'pinch':
        tris = list(triangles_of(*prism(chain_square(1e-6), 0.0, 2.0, caps=False)))
        g = p
        other = [(10.0 + g, 10.0 + g), (20.0, 10.0 + g), (20.0, 20.0), (10.0 + g, 20.0)]
        tris += list(triangles_of(*prism(other, 0.0, 2.0, caps=False)))
        return tris, 0.5, 2e-6, 2e-7
    if kind == 'bowtie':
        poly = [(0.0, 0.0), (10.0, 6.0), (10.0, 0.0), (0.0, 10.0)]   # crossing, area 20
        return list(triangles_of(*prism(poly, 0.0, 2.0, caps=False))), 0.5, 1e-6, 1e-7
    raise ValueError(kind)


MESH_CASES = [
    # (id, factory, kwargs, expectation)
    {'id': 'box_valid', 'build': lambda: box(), 'expect': {'changed': False, 'closed': True}},
    {'id': 'edge_split_0.5tau', 'build': lambda: edge_split_box(0.5 * TAU_10),
     'expect': {'changed': True, 'closed': True, 'equals_box_geometry': True,
                'applied': {gn.NEAR_DUPLICATE_VERTEX_WELD: 1, gn.COLLAPSED_FACE: 2}}},
    {'id': 'edge_split_1.0tau', 'build': lambda: edge_split_box(TAU_10),
     'expect': {'changed': True, 'closed': True, 'equals_box_geometry': True,
                'applied': {gn.NEAR_DUPLICATE_VERTEX_WELD: 1, gn.COLLAPSED_FACE: 2}}},
    {'id': 'edge_split_2tau', 'build': lambda: edge_split_box(2 * TAU_10),
     'expect': {'changed': False, 'closed': True, 'short_edges': 1}},
    {'id': 'crack_0.5tau', 'build': lambda: crack_box(0.5 * TAU_10),
     'expect': {'changed': True, 'closed': True, 'equals_box_geometry': True,
                'bounds_changed': True,          # the copy lies 0.5 tau outside the box
                'applied': {gn.NEAR_DUPLICATE_VERTEX_WELD: 1}}},
    {'id': 'crack_3tau', 'build': lambda: crack_box(3 * TAU_10),
     'expect': {'changed': False, 'closed': False}},
    {'id': 'ambiguous_cluster_0.75tau', 'build': lambda: ambiguous_box(0.75 * TAU_10),
     'expect': {'changed': False, 'closed': False,
                'rejected': {gn.NEAR_DUPLICATE_VERTEX_WELD: 'AMBIGUOUS_VERTEX_CLUSTER'}}},
    {'id': 'flap_plane_0.01', 'build': lambda: flap_box(0.01),
     'expect': {'changed': True, 'closed': True, 'equals_box_representation': True,
                'applied': {gn.DANGLING_FLAP_FACE: 1}}},
    {'id': 'flap_plane_0.0314', 'build': lambda: flap_box(0.0314),
     'expect': {'changed': True, 'closed': True, 'equals_box_representation': True,
                'applied': {gn.DANGLING_FLAP_FACE: 1}}},
    {'id': 'flap_plane_0.05_limit', 'build': lambda: flap_box(0.05),
     'expect': {'changed': True, 'closed': True, 'equals_box_representation': True,
                'applied': {gn.DANGLING_FLAP_FACE: 1}}},
    {'id': 'flap_plane_0.06', 'build': lambda: flap_box(0.06),
     'expect': {'changed': False, 'closed': False,
                'rejected': {gn.DANGLING_FLAP_FACE: 'FLAP_HEIGHT_ABOVE_LIMIT'}}},
    {'id': 'flap_inside_0.02', 'build': lambda: flap_box(0.02, direction='inside'),
     'expect': {'changed': True, 'closed': True, 'equals_box_representation': True,
                'applied': {gn.DANGLING_FLAP_FACE: 1}}},
    {'id': 'flap_outside_0.02', 'build': lambda: flap_box(0.02, direction='outside'),
     'expect': {'changed': True, 'closed': True, 'equals_box_representation': True,
                'bounds_changed': True, 'applied': {gn.DANGLING_FLAP_FACE: 1}}},
    {'id': 'flap_reversed_0.02', 'build': lambda: flap_box(0.02, reverse=True),
     'expect': {'changed': True, 'closed': True, 'equals_box_representation': True,
                'applied': {gn.DANGLING_FLAP_FACE: 1}}},
    {'id': 'flap_orientation_conflict', 'build': lambda: flap_box(0.02, conflict=True),
     'expect': {'changed': False, 'closed': False,
                'rejected': {gn.DANGLING_FLAP_FACE: 'REMAINING_ORIENTATION_CONFLICT'}}},
    {'id': 'flap_shared_apex', 'build': lambda: flap_box(0.02, shared_apex=True),
     'expect': {'changed': False, 'closed': False,
                'rejected': {gn.DANGLING_FLAP_FACE: 'APEX_SHARED'}}},
    {'id': 'flap_double_use4', 'build': lambda: flap_box(0.02, double=True),
     'expect': {'changed': False, 'closed': False,
                'rejected': {gn.DANGLING_FLAP_FACE: 'NONMANIFOLD_EDGE_NOT_A_FLAP'}}},
]

SECTION_CASES = [
    # chain: sliver wall quad, cuts of 0.25 w and 0.75 w at z = 0.5 (tau 1e-6, 0.1 tau 1e-7)
    {'id': 'chain_w0.3tau', 'kind': 'chain', 'param': 3e-7,
     'expect': {'default': 'ZERO_LENGTH_EDGE', 'normalized': 'ACCEPTED',
                'events': {gn.SUB_TOLERANCE_SECTION_SEGMENT: 1}}},
    {'id': 'chain_w0.8tau', 'kind': 'chain', 'param': 8e-7,
     'expect': {'default': 'ZERO_LENGTH_EDGE', 'normalized': 'ACCEPTED',
                'events': {gn.SUB_TOLERANCE_SECTION_SEGMENT: 1}}},
    {'id': 'chain_w0.99tau', 'kind': 'chain', 'param': 9.9e-7,
     'expect': {'default': 'ZERO_LENGTH_EDGE', 'normalized': 'ACCEPTED',
                'events': {gn.SUB_TOLERANCE_SECTION_SEGMENT: 1}}},
    {'id': 'chain_w3tau_partial', 'kind': 'chain', 'param': 3e-6,
     'expect': {'default': 'ZERO_LENGTH_EDGE', 'normalized': 'ACCEPTED',
                'events': {gn.SUB_TOLERANCE_SECTION_SEGMENT: 1}}},
    {'id': 'chain_w20tau_resolved', 'kind': 'chain', 'param': 2e-5,
     'expect': {'default': 'ACCEPTED', 'normalized': 'ACCEPTED', 'events': {},
                'equal_rings': True}},
    # apex of a pyramid dz above the plane: a section of side ~ side * dz
    {'id': 'island_legacy_events', 'kind': 'island', 'param': (0.2, 3e-7),
     'expect': {'default': 'ZERO_LENGTH_EDGE', 'normalized': 'ACCEPTED',
                'events': {gn.SUB_TOLERANCE_SECTION_ISLAND: 1}, 'rings': 1}},
    {'id': 'island_sub_tau', 'kind': 'island', 'param': (1.0, 5e-7),
     'expect': {'default': 'ZERO_LENGTH_EDGE', 'normalized': 'ACCEPTED',
                'events': {gn.SUB_TOLERANCE_SECTION_ISLAND: 1}, 'rings': 1}},
    {'id': 'island_ambiguous', 'kind': 'island', 'param': (1.0, 8e-7),
     'expect': {'default': 'AMBIGUOUS_VERTEX', 'normalized': 'AMBIGUOUS_VERTEX', 'events': {}}},
    {'id': 'island_resolved_kept', 'kind': 'island', 'param': (1.0, 3e-6),
     'expect': {'default': 'ACCEPTED', 'normalized': 'ACCEPTED', 'events': {}, 'rings': 2,
                'equal_rings': True}},
    # two rings meeting within tau at a sub-tolerance chain: a pinch stays rejected
    {'id': 'pinch_chain', 'kind': 'pinch', 'param': 5e-7,
     'expect': {'default': 'REJECTED', 'normalized': 'REJECTED', 'events_rejected': True}},
    {'id': 'bowtie_self_intersection', 'kind': 'bowtie', 'param': None,
     'expect': {'default': 'SELF_INTERSECTION', 'normalized': 'SELF_INTERSECTION',
                'events': {}}},
]


def run_section_case(case, normalizer=None):
    """('ACCEPTED', rings) or (first fault code, diagnostics codes)."""
    tris, z, tol, eps = section_triangles(case)
    kwargs = {} if normalizer is None else {'section_normalization': normalizer}
    try:
        rings = slicer._slice_contours(np.array(tris), z, tol, plane_epsilon=eps,
                                       preserve_order=False, **kwargs)
    except ContourTopologyError as exc:
        return exc.diagnostics[0]['code'], sorted({d['code'] for d in exc.diagnostics})
    return 'ACCEPTED', rings


def mesh_case_result(case, policy=None):
    vertices, faces = case['build']()
    mesh = as_mesh(vertices, faces)
    normalized, record = gn.normalize_mesh(mesh, policy)
    return mesh, normalized, record


def applied_counts(record):
    return {rule: c.get(gn.APPLIED, 0) for rule, c in record['counts'].items()
            if c.get(gn.APPLIED, 0)}


# ----------------------------------------------------------------------------- tests

class MeshRuleCaseTests(unittest.TestCase):
    def test_parameterized_mesh_cases(self):
        clean = as_mesh(*box())
        for case in MESH_CASES:
            with self.subTest(case=case['id']):
                mesh, normalized, record = mesh_case_result(case)
                expect = case['expect']
                self.assertEqual(record['changed'], expect['changed'])
                self.assertIs(normalized is mesh, not expect['changed'])
                self.assertEqual(record['normalized']['topology']['closed_oriented_manifold'],
                                 expect['closed'])
                self.assertEqual(applied_counts(record), expect.get('applied', {}))
                for rule, reason in expect.get('rejected', {}).items():
                    self.assertIn(reason, [r.get('reason') for r in record['repairs']
                                           if r['rule'] == rule and r['status'] == gn.REJECTED])
                if expect.get('equals_box_geometry'):
                    self.assertEqual(mi.geometry_sha256(normalized), mi.geometry_sha256(clean))
                if expect.get('equals_box_representation'):
                    self.assertEqual(mi.representation_sha256(normalized),
                                     mi.representation_sha256(clean))
                if 'short_edges' in expect:
                    self.assertEqual(record['reports'][gn.NEAR_DEGENERATE_EDGE]['short_edges'],
                                     expect['short_edges'])
                self.assertEqual(record['bounds_changed'], expect.get('bounds_changed', False))
                if expect['closed'] and record['changed']:
                    self.assertAlmostEqual(
                        record['normalized']['topology']['signed_volume_mm3'], 1000.0, places=9)

    def test_deviation_is_bounded_and_recorded(self):
        for case in MESH_CASES:
            with self.subTest(case=case['id']):
                _, _, record = mesh_case_result(case)
                tol = record['tolerances']
                for repair in record['repairs']:
                    self.assertIn(repair['rule'], gn.RULE_IDS)
                    if repair['status'] == gn.APPLIED:
                        bound = (tol['max_flap_height_mm'] if repair['rule'] ==
                                 gn.DANGLING_FLAP_FACE else tol['weld_tolerance_mm'])
                        self.assertLessEqual(repair['deviation_mm'], bound)
                    else:
                        self.assertEqual(repair['deviation_mm'], 0.0)
                applied = [r['deviation_mm'] for r in record['repairs']
                           if r['status'] == gn.APPLIED]
                self.assertEqual(record['max_deviation_mm'], max(applied, default=0.0))

    def test_flap_height_is_the_hausdorff_deviation(self):
        _, _, record = mesh_case_result(MESH_CASES[8])           # flap_plane_0.0314
        (repair,) = [r for r in record['repairs'] if r['rule'] == gn.DANGLING_FLAP_FACE]
        self.assertEqual(repair['flap_height_mm'], repair['deviation_mm'])
        self.assertAlmostEqual(repair['deviation_mm'], 0.0314, places=15)

    def test_identities_bind_original_normalized_and_policy(self):
        mesh, normalized, record = mesh_case_result(MESH_CASES[7])     # flap_plane_0.01
        self.assertEqual(record['original']['representation_sha256'],
                         mi.representation_sha256(mesh))
        self.assertEqual(record['original']['geometry_sha256'], mi.geometry_sha256(mesh))
        self.assertEqual(record['normalized']['representation_sha256'],
                         mi.representation_sha256(normalized))
        self.assertNotEqual(record['original']['geometry_sha256'],
                            record['normalized']['geometry_sha256'])
        other = gn.NormalizationPolicy(max_flap_height_mm=0.04)
        _, _, record2 = mesh_case_result(MESH_CASES[7], other)
        self.assertEqual(record['normalized']['representation_sha256'],
                         record2['normalized']['representation_sha256'])
        self.assertNotEqual(record['normalized_context_sha256'],
                            record2['normalized_context_sha256'])
        self.assertNotEqual(record['policy_sha256'], record2['policy_sha256'])
        json.dumps(record, allow_nan=False)

    def test_deterministic_under_vertex_and_face_permutation(self):
        for case in (MESH_CASES[1], MESH_CASES[4], MESH_CASES[11], MESH_CASES[15]):
            with self.subTest(case=case['id']):
                vertices, faces = case['build']()
                reference, record = gn.normalize_mesh(as_mesh(vertices, faces))
                rng = random.Random(20261205)
                for _ in range(4):
                    vperm = list(range(len(vertices)))
                    rng.shuffle(vperm)
                    inverse = np.argsort(vperm)
                    fperm = list(range(len(faces)))
                    rng.shuffle(fperm)
                    shuffled = as_mesh(vertices[vperm], inverse[faces[fperm]])
                    normalized, again = gn.normalize_mesh(shuffled)
                    self.assertEqual(mi.geometry_sha256(normalized),
                                     mi.geometry_sha256(reference))
                    strip = lambda rec: sorted(json.dumps(r, sort_keys=True)
                                               for r in rec['repairs'])
                    self.assertEqual(strip(again), strip(record))
                    self.assertEqual(again['counts'], record['counts'])

    def test_idempotent(self):
        for case in MESH_CASES:
            with self.subTest(case=case['id']):
                _, normalized, _ = mesh_case_result(case)
                again, record = gn.normalize_mesh(normalized)
                self.assertIs(again, normalized)
                self.assertFalse(record['changed'])

    def test_rules_can_be_disabled(self):
        policy = gn.NormalizationPolicy(mesh_rules=(gn.EXACT_DUPLICATE_VERTEX,))
        for case in (MESH_CASES[1], MESH_CASES[7]):
            with self.subTest(case=case['id']):
                mesh, normalized, record = mesh_case_result(case, policy)
                self.assertIs(normalized, mesh)
                self.assertFalse(record['changed'])

    def test_exact_duplicate_vertices_are_merged_without_moving(self):
        vertices, faces = box()
        vertices = np.vstack([vertices, vertices[3] * -0.0 + vertices[3]])   # copy of 3
        faces = faces.copy()
        faces[1][faces[1] == 3] = 8                                         # face (0, 8, 2)
        mesh = as_mesh(vertices, faces)
        normalized, record = gn.normalize_mesh(mesh)
        self.assertEqual(applied_counts(record), {gn.EXACT_DUPLICATE_VERTEX: 1})
        self.assertEqual(mi.representation_sha256(normalized),
                         mi.representation_sha256(as_mesh(*box())))
        self.assertEqual(record['max_deviation_mm'], 0.0)

    def test_policy_validation(self):
        for bad in ({'weld_tolerance_mm': 0.0}, {'weld_tolerance_mm': float('nan')},
                    {'max_flap_height_mm': -1.0}, {'near_degenerate_factor': 0.5},
                    {'mesh_rules': ('UNKNOWN',)}, {'section_rules': [gn.SECTION_RULES[0]]}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    gn.normalize_mesh(as_mesh(*box()), gn.NormalizationPolicy(**bad))
        self.assertEqual(gn.NormalizationPolicy().sha256(), gn.NormalizationPolicy().sha256())

    def test_knowledge_records_cover_every_rule(self):
        records = gn.knowledge_records()
        self.assertEqual([r['rule'] for r in records], list(gn.RULE_IDS))
        for record in records:
            for key in ('level', 'action', 'defect', 'detection', 'accept_if', 'reject_if',
                        'tolerance', 'deviation_bound_mm', 'topology'):
                self.assertIn(key, record)
        self.assertTrue(set(gn.MESH_RULES + gn.SECTION_RULES) <= set(gn.RULE_IDS))
        json.dumps(records, allow_nan=False)


class SectionRuleCaseTests(unittest.TestCase):
    def test_parameterized_section_cases(self):
        for case in SECTION_CASES:
            with self.subTest(case=case['id']):
                expect = case['expect']
                default, default_out = run_section_case(case)
                normalizer = gn.SectionNormalizer()
                normalized, normalized_out = run_section_case(case, normalizer)
                if expect['default'] == 'REJECTED':
                    self.assertNotEqual(default, 'ACCEPTED')
                else:
                    self.assertEqual(default, expect['default'])
                if expect['normalized'] == 'REJECTED':
                    self.assertNotEqual(normalized, 'ACCEPTED')
                else:
                    self.assertEqual(normalized, expect['normalized'])
                report = normalizer.to_json()
                accepted = {rule: c.get(gn.ACCEPTED, 0) for rule, c in report['counts'].items()
                            if c.get(gn.ACCEPTED, 0)}
                if 'events' in expect:
                    self.assertEqual(accepted, expect['events'])
                if expect.get('events_rejected'):
                    self.assertTrue(report['events'])
                    self.assertTrue(all(e['status'] == gn.LAYER_REJECTED
                                        for e in report['events']))
                if 'rings' in expect:
                    self.assertEqual(len(normalized_out), expect['rings'])
                if expect.get('equal_rings'):
                    self.assertEqual(len(default_out), len(normalized_out))
                    for a, b in zip(default_out, normalized_out):
                        self.assertTrue(np.array_equal(np.asarray(a), np.asarray(b)))
                for event in report['events']:
                    self.assertLessEqual(event['deviation_mm'], section_triangles(case)[2])

    def test_chain_deviation_is_the_weld_cluster_diameter(self):
        for w in (3e-7, 8e-7, 9.9e-7):
            with self.subTest(w=w):
                case = {'kind': 'chain', 'param': w}
                normalizer = gn.SectionNormalizer()
                status, rings = run_section_case(case, normalizer)
                self.assertEqual(status, 'ACCEPTED')
                (event,) = normalizer.to_json()['events']
                self.assertEqual(event['events'], 2)
                self.assertAlmostEqual(event['deviation_mm'], w, delta=1e-14)
                original = np.array(chain_square(w))
                ring = np.asarray(rings[0])[:-1]
                # two-sided (Hausdorff) distance between the ring and the original polygon:
                # ring vertices lie on the original boundary, original vertices within w
                self.assertLessEqual(max(polyline_distance(p, original) for p in ring), 1e-14)
                self.assertLessEqual(max(polyline_distance(p, ring) for p in original),
                                     w + 1e-14)
                self.assertEqual(len(ring), len(np.unique(ring, axis=0)))

    def test_segment_rule_disabled_restores_default_behaviour(self):
        policy = gn.NormalizationPolicy(section_rules=(gn.SUB_TOLERANCE_SECTION_ISLAND,))
        case = SECTION_CASES[1]
        default, _ = run_section_case(case)
        status, _ = run_section_case(case, gn.SectionNormalizer(policy))
        self.assertEqual(status, default)
        policy = gn.NormalizationPolicy(section_rules=())
        for case in SECTION_CASES:
            with self.subTest(case=case['id']):
                self.assertEqual(run_section_case(case, gn.SectionNormalizer(policy))[0],
                                 run_section_case(case)[0])

    def test_default_contract_unchanged_without_normalizer(self):
        status, codes = run_section_case(SECTION_CASES[1])
        self.assertEqual(status, 'ZERO_LENGTH_EDGE')
        self.assertEqual(codes, ['ZERO_LENGTH_EDGE'])

    def test_generate_planar_segments_end_to_end(self):
        def strip(segments):
            return [(s.kind, s.layer_id, s.island_id, s.motion_type, s.extruding,
                     s.extrusion_model, s.points) for s in segments]

        valid = as_mesh(*prism(chain_square(2e-5)))
        normalizer = gn.SectionNormalizer()
        self.assertEqual(strip(slicer.generate_planar_segments(valid, layer_height=1.0)),
                         strip(slicer.generate_planar_segments(
                             valid, layer_height=1.0, section_normalization=normalizer)))
        self.assertEqual(normalizer.to_json()['events'], [])
        self.assertEqual(normalizer.to_json()['sections'], 2)
        faulty = as_mesh(*prism(chain_square(8e-7)))
        with self.assertRaises(ContourTopologyError) as caught:
            slicer.generate_planar_segments(faulty, layer_height=1.0)
        self.assertEqual(caught.exception.diagnostics[0]['code'], 'ZERO_LENGTH_EDGE')
        normalizer = gn.SectionNormalizer()
        segments = slicer.generate_planar_segments(faulty, layer_height=1.0,
                                                   section_normalization=normalizer)
        report = normalizer.to_json()
        self.assertEqual(report['counts'], {gn.SUB_TOLERANCE_SECTION_SEGMENT: {gn.ACCEPTED: 2}})
        self.assertEqual(sorted(e['layer'] for e in report['events']), [0, 1])
        perimeter = [s for s in segments if s.kind == 'external_perimeter']
        self.assertEqual(len(perimeter), 2)
        json.dumps(report, allow_nan=False)


if __name__ == '__main__':
    unittest.main()
