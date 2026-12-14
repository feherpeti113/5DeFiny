"""ADAPT-01.1 / ADAPT-01.2: small self-overlaps united, coplanar layers cut elsewhere.

Every fixture is analytic. The negative tests matter most: above a limit, a gap sealed by the
overlap, contours that touch another contour, holes inside the layer and defective meshes must
stay unverified, with the reason recorded and the section unchanged.
"""
import json
import math
import unittest

import numpy as np
import trimesh

from core.slicing import geometry_arrangement as ga
from core.slicing import geometry_integration as gi
from core.slicing import geometry_preprocess as gp
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps
from core.slicing import section_corrections as sc
from core.slicing.planar_contours import ContourTopologyError

TAU = 1e-5
UNITE = sc.SectionCorrections(unite_small_overlaps=True)
RESAMPLE = sc.SectionCorrections(resample_coplanar=True)
BOTH = sc.SectionCorrections(unite_small_overlaps=True, resample_coplanar=True)


def fold(at, length, height, drop=0.01):
    """Points of a path along +x (material above) that covers length x height twice."""
    return [(at + length, 0.0), (at + length, height), (at, height), (at, -drop)]


def folded_square(*folds, side=10.0):
    """CCW square whose bottom edge has the folds ``(x, length, height)``, left to right."""
    ring, base = [(0.0, 0.0)], 0.0
    for x, length, height in folds:
        ring += [(px, base + py) for px, py in fold(x, length, height)]
        base = ring[-1][1]
    return ring + [(side, base), (side, side), (0.0, side)]


def segments(*rings):
    return [(r[i], r[(i + 1) % len(r)]) for r in rings for i in range(len(r))]


def area(ring):
    return 0.5 * math.fsum(p[0] * q[1] - p[1] * q[0] for p, q in zip(ring, ring[1:] + ring[:1]))


def unite(*rings, corrections=UNITE):
    return sc.unite_small_overlaps(segments(*rings), TAU, corrections)


HOLE = [(3.0, 3.0), (3.0, 7.0), (7.0, 7.0), (7.0, 3.0)]               # clockwise


class SmallOverlapTests(unittest.TestCase):
    def refused(self, reason, *rings, corrections=UNITE):
        out = unite(*rings, corrections=corrections)
        self.assertEqual((out['status'], out['reason']), (sc.REFUSED, reason))
        self.assertNotIn('rings', out)
        return out

    def test_a_small_fold_becomes_the_union(self):
        ring = folded_square((5.0, 0.02, 0.02))
        self.assertEqual(ga.analyse(segments(ring), TAU)['verdict'], ga.AMBIGUOUS_MATERIAL)
        out = unite(ring)
        self.assertEqual(out['status'], sc.ACCEPTED)
        self.assertAlmostEqual(out['ambiguous_area_mm2'], 4e-4, delta=1e-12)
        self.assertAlmostEqual(out['deviation_bound_mm'], math.hypot(0.02, 0.02), delta=1e-12)
        (united,) = out['rings']
        # the shoelace area counts the fold twice, the union once
        self.assertAlmostEqual(area(united), area(ring) - 4e-4, delta=1e-9)
        self.assertAlmostEqual(area(united), 100.0 + 5.0 * 0.01, delta=1e-9)
        self.assertEqual(set(united), {(0.0, 0.0), (5.0, 0.0), (5.0, -0.01), (10.0, -0.01),
                                       (10.0, 10.0), (0.0, 10.0)})

    def test_limits_are_enforced_and_the_area_is_cumulative(self):
        self.refused('AREA_ABOVE_LIMIT', folded_square((5.0, 0.04, 0.04)))         # 0.0016 mm²
        self.refused('EXTENT_ABOVE_LIMIT', folded_square((5.0, 0.3, 0.002)))       # 0.0006 mm²
        two = folded_square((3.0, 0.02, 0.02), (6.0, 0.02, 0.02))
        self.assertEqual(unite(two)['status'], sc.ACCEPTED)
        three = folded_square((2.0, 0.02, 0.02), (4.0, 0.02, 0.02), (6.0, 0.02, 0.02))
        out = self.refused('AREA_ABOVE_LIMIT', three)
        self.assertAlmostEqual(out['ambiguous_area_mm2'], 12e-4, delta=1e-9)
        self.assertEqual(out['ambiguous_regions'], 3)
        wider = sc.SectionCorrections(unite_small_overlaps=True, max_ambiguous_area_mm2=0.002)
        self.assertEqual(unite(three, corrections=wider)['status'], sc.ACCEPTED)

    def test_an_inverted_fold_is_refused(self):
        ring = [(0.0, 0.0), (5.02, 0.0), (5.02, -0.02), (5.0, -0.02), (5.0, 0.01),
                (10.0, 0.01), (10.0, 10.0), (0.0, 10.0)]
        self.refused('INVERTED_REGION', ring)

    def test_contours_are_never_merged(self):
        corner = [(9.99, 9.99), (20.0, 9.99), (20.0, 20.0), (9.99, 20.0)]
        square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        out = self.refused('CROSSES_ANOTHER_CONTOUR', square, corner)
        self.assertLess(out['ambiguous_area_mm2'], UNITE.max_ambiguous_area_mm2)
        tip = [(3.0, 3.0), (3.0, 7.0), (7.0, 7.0), (5.0, -0.001)]     # a hole through the wall
        self.refused('CROSSES_ANOTHER_CONTOUR', square, tip)
        speck = [(5.0, 5.0), (5.02, 5.0), (5.02, 5.02), (5.0, 5.02)]  # covered twice, no contact
        self.assertEqual(unite(folded_square((5.0, 0.02, 0.02)), speck)['reason'],
                         'CONTOUR_INSIDE_OVERLAP')

    def test_thin_gaps_stay_open_and_a_sealed_gap_is_refused(self):
        slot = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (5.01, 10.0), (5.01, 5.0), (5.0, 5.0),
                (5.0, 10.0), (0.0, 10.0)]                             # 0.01 mm wide, 5 mm deep
        self.assertEqual(unite(slot)['reason'], 'NOT_AN_OVERLAP')
        folded = folded_square((2.0, 0.02, 0.02))[:-2] + slot[2:]
        out = unite(folded)
        self.assertEqual(out['status'], sc.ACCEPTED)
        self.assertLessEqual({(5.01, 10.0), (5.01, 5.0), (5.0, 5.0), (5.0, 10.0)},
                             set(out['rings'][0]))
        sealed = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.003), (4.99, 10.003), (4.99, 9.993),
                  (5.01, 9.993), (5.01, 5.0), (4.98, 5.0), (4.98, 9.99), (5.0, 9.99),
                  (5.0, 10.0), (0.0, 10.0)]
        out = self.refused('CONTOUR_COUNT_CHANGES', sealed)
        self.assertEqual(out['contour_becomes'], 2)
        self.assertLess(out['ambiguous_area_mm2'], 1e-4)

    def test_holes_are_kept(self):
        out = unite(folded_square((5.0, 0.02, 0.02)), HOLE)
        self.assertEqual((out['status'], out['original_contours'], out['corrected_contours']),
                         (sc.ACCEPTED, 2, 2))
        self.assertIn(sorted(HOLE), [sorted(r) for r in out['rings']])
        # a fold of the hole's own wall: the hole stays a hole
        wall = [(3.0 - y, 3.0 + x) for x, y in fold(2.0, 0.02, 0.02)]
        hole = [(3.0, 3.0), *wall, (3.01, 7.0), (7.0, 7.0), (7.0, 3.0)]
        out = unite([(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)], hole)
        self.assertEqual((out['status'], out['corrected_contours']), (sc.ACCEPTED, 2))
        self.assertEqual(sorted(np.sign(area(r)) for r in out['rings']), [-1.0, 1.0])

    def test_the_normalizer_without_the_option_is_the_robust_one(self):
        ring = folded_square((5.0, 0.02, 0.02))
        records = []
        for normalizer in (gp.RobustSectionNormalizer(),
                           sc.OverlapUnitingNormalizer(sc.SectionCorrections())):
            with self.assertRaises(ContourTopologyError) as caught:
                slice_walls(ring, normalizer)
            records.append((caught.exception.diagnostics, normalizer.to_json()))
        self.assertEqual(records[0], records[1])
        normalizer = sc.OverlapUnitingNormalizer(UNITE)
        (found,) = slice_walls(ring, normalizer)
        self.assertAlmostEqual(abs(area([tuple(p) for p in found])), 100.05, delta=1e-6)
        self.assertEqual(normalizer.to_json()['small_overlap_union']['records'][0]['status'],
                         sc.ACCEPTED)


def walls(*rings, height=10.0):
    """Vertical walls over the rings (no lids): a section at any height is the rings."""
    vertices, faces = [], []
    for ring in rings:
        n, base = len(ring), len(vertices)
        vertices += [(x, y, 0.0) for x, y in ring] + [(x, y, height) for x, y in ring]
        for i in range(n):
            a, b = base + i, base + (i + 1) % n
            faces += [(a, b, b + n), (a, b + n, a + n)]
    return trimesh.Trimesh(vertices=np.array(vertices), faces=np.array(faces), process=False)


def slice_walls(ring, normalizer):
    from core import slicer
    mesh = walls(ring)
    return slicer._slice_contours(np.asarray(mesh.vertices)[mesh.faces], 5.0, TAU,
                                  preserve_order=False, section_normalization=normalizer)


def sequence(mesh, corrections=None, geometry=gi.ROBUST, **params):
    """As the GUI does it."""
    prep = gi.prepare(mesh, geometry)
    md, validator = prep.mesh_data(), prep.reference_plane_validator()
    extra = {} if corrections is None else {'corrections': corrections}
    settings = rls.SequenceParams(**{'mode': rls.S0_PLANAR_XY, 'step_mm': 2.0, **params}, **extra)
    seq = rls.LayerSequenceBuilder(md, 'x', settings).finish()
    records = gi.apply_to_layer_sequence(seq, validator, md) if validator else None
    return seq, records


def timeless(seq):
    data = seq.to_json()
    for key in ('generation_s', 'validation_s'):
        data.pop(key)
    return data


class UnitedSequenceTests(unittest.TestCase):
    def setUp(self):
        self.mesh = walls(folded_square((5.0, 0.02, 0.02)), HOLE)

    def test_layers_are_verified_and_the_original_section_is_kept(self):
        before, rejected = sequence(self.mesh)
        after, records = sequence(self.mesh, UNITE)
        n = len(before.layers)
        self.assertEqual(before.layer_counts()[rls.UNRESOLVED], n)
        self.assertEqual((after.layer_counts()[rls.GEOMETRY_OK], after.status()),
                         (n, rls.GEOMETRY_OK))
        self.assertEqual(records, rejected)                      # the diagnosis stays
        self.assertEqual(len(after.section_validity['united_layers']), n)
        for a, b in zip(before.layers, after.layers):
            for c, d in zip(a.slice_result.contours, b.planned_slice_result.contours):
                np.testing.assert_array_equal(c.points, d.points)
            self.assertEqual(b.warning_flags, [])
            self.assertEqual(sorted(c.nesting_depth for c in b.slice_result.contours), [0, 1])
            self.assertEqual(b.slice_result.status, a.slice_result.status)
            record = b.section_corrections[sc.SMALL_OVERLAP_UNION]
            self.assertEqual((record['status'], record['corrected_contours']), (sc.ACCEPTED, 2))
            self.assertAlmostEqual(b.contour_area_mm2, record['corrected_area_mm2'], delta=1e-12)
            # the original counts the doubly covered area twice, the union once
            self.assertAlmostEqual(record['original_area_mm2'] - record['ambiguous_area_mm2'],
                                   b.contour_area_mm2, delta=1e-9)
            self.assertTrue(np.allclose(b.points()[:, 2], b.z_level_mm, atol=1e-9))
            original = {tuple(p) for p in np.round(b.planned_slice_result.contours[0].points, 6)} \
                | {tuple(p) for p in np.round(b.planned_slice_result.contours[1].points, 6)}
            added = {tuple(p) for p in np.round(b.points(), 6)} - original
            self.assertLessEqual(len(added), 2)                  # only the crossings are new
        summary = sc.summary(after)[sc.SMALL_OVERLAP_UNION]
        self.assertEqual((summary['accepted'], summary['refused']), (n, 0))
        self.assertEqual([r['layer'] for r in sc.records(after)], list(range(1, n + 1)))
        json.dumps(sc.records(after), allow_nan=False)
        # the contours in use are consistent material on their own; no evidence is exported
        rings = [c.points_2d.tolist() for c in after.layers[0].slice_result.contours]
        self.assertEqual(ga.analyse(segments(*rings), TAU)['verdict'], ga.CONSISTENT)
        self.assertNotIn(sc.ACCEPTED, json.dumps([after.to_json(), rls.validation_record(after)]))
        json.dumps(after.to_json(), allow_nan=False)
        json.dumps(rls.validation_record(after), allow_nan=False)

    def test_above_the_limit_the_layer_stays_unresolved_with_the_reason(self):
        seq, _ = sequence(walls(folded_square((5.0, 0.04, 0.03))), UNITE)        # 0.0012 mm²
        self.assertEqual(seq.layer_counts()[rls.GEOMETRY_OK], 0)
        for layer in seq.layers:
            self.assertEqual(layer.warning_flags, ['SECTION_AMBIGUOUS_MATERIAL'])
            self.assertEqual(layer.section_corrections[sc.SMALL_OVERLAP_UNION]['reason'],
                             'AREA_ABOVE_LIMIT')

    def test_only_the_robust_mode_unites(self):
        seq, _ = sequence(self.mesh, UNITE, gi.NORMALIZED)
        self.assertEqual(seq.layer_counts()[rls.GEOMETRY_OK], 0)
        self.assertFalse(any(l.section_corrections for l in seq.layers))


def turned(*profile):
    """Closed solid of revolution (48 sides) of a (radius, z) profile from axis to axis."""
    return trimesh.creation.revolve(np.array(profile, dtype=float), sections=48)


STEP = ((0, 0), (5, 0), (5, 2), (3, 2), (3, 4), (0, 4))        # horizontal ring at z = 2


def radii(result):
    return sorted(round(float(np.linalg.norm(c.points_2d, axis=1).max()), 6)
                  for c in result.contours)


class CoplanarTests(unittest.TestCase):
    def layers(self, profile, corrections=RESAMPLE, mode=gi.LEGACY, **params):
        return sequence(turned(*profile), corrections, mode, **{'step_mm': 0.5, **params})[0]

    def test_the_layer_is_cut_inside_its_planned_boundaries(self):
        before = self.layers(STEP, None)
        self.assertEqual([l.index for l in before.layers
                          if l.geometric_status != rls.GEOMETRY_OK], [2, 3, 4])
        after = self.layers(STEP)
        self.assertEqual(after.status(), rls.GEOMETRY_OK)
        self.assertEqual([(l.plane_origin, l.plane_normal, l.z_level_mm) for l in after.layers],
                         [(l.plane_origin, l.plane_normal, l.z_level_mm) for l in before.layers])
        layer = after.layers[3]
        record = layer.section_corrections[sc.COPLANAR_RESAMPLING]
        self.assertEqual((record['status'], record['share'], record['tried']),
                         (sc.ACCEPTED, 0.5, []))
        self.assertEqual((record['original_plane']['z_level_mm'],
                          record['selected_plane']['z_level_mm']), (2.0, 1.75))
        self.assertEqual(layer.slice_result.plane.z_level_mm, 1.75)
        self.assertEqual(radii(layer.slice_result), [5.0])       # the material of the layer
        self.assertEqual(layer.warning_flags, [])
        self.assertEqual(layer.planned_slice_result.status, rps.DEGENERATE_SLICE)
        self.assertNotIn(sc.ACCEPTED, json.dumps(after.to_json()))        # only in the log
        self.assertEqual([l.index for l in after.layers if l.section_corrections], [3])
        json.dumps(after.to_json(), allow_nan=False)

    def test_the_next_share_is_used_when_the_first_hits_a_face_too(self):
        seq = self.layers(((0, 0), (5, 0), (5, 1.75), (4, 1.75), (4, 2), (3, 2), (3, 4), (0, 4)))
        record = seq.layers[3].section_corrections[sc.COPLANAR_RESAMPLING]
        self.assertEqual(record['tried'], [{'share': 0.5, 'z_level_mm': 1.75,
                                            'reason': rps.DEGENERATE_SLICE}])
        self.assertEqual((record['status'], record['share']), (sc.ACCEPTED, 0.4))
        self.assertEqual(radii(seq.layers[3].slice_result), [4.0])

    def test_a_hole_that_starts_inside_the_layer_is_not_lost(self):
        pit = lambda z: ((0, 0), (5, 0), (5, 2), (3, 2), (3, 4), (2, 4), (2, z), (0, z))
        seq = self.layers(pit(1.8))
        record = seq.layers[3].section_corrections[sc.COPLANAR_RESAMPLING]
        self.assertEqual([(t['share'], t['reason']) for t in record['tried']],
                         [(0.5, 'CONTOUR_COUNT_CHANGES'), (0.4, rps.DEGENERATE_SLICE),
                          (0.6, 'CONTOUR_COUNT_CHANGES')])
        self.assertEqual((record['share'], radii(seq.layers[3].slice_result)), (0.3, [2.0, 5.0]))
        seq = self.layers(pit(1.95))                  # no share is above the bottom of the hole
        layer = seq.layers[3]
        self.assertEqual(layer.section_corrections[sc.COPLANAR_RESAMPLING]['reason'],
                         'NO_SHARE_ACCEPTED')
        self.assertEqual((layer.slice_result.status, layer.slice_result.plane.z_level_mm),
                         (rps.DEGENERATE_SLICE, 2.0))
        self.assertIsNone(layer.planned_slice_result)
        self.assertEqual([l.index for l in seq.layers
                          if l.geometric_status != rls.GEOMETRY_OK], [2, 3, 4])

    def test_tilted_layers(self):
        mesh = turned(*STEP)
        t = math.radians(20.0)
        mesh.apply_transform(trimesh.transformations.rotation_matrix(t, [0, 1, 0]))
        params = {'mode': rls.S1_FIXED_TILT, 'tilt_deg': 20.0, 'step_mm': 0.5}
        before, _ = sequence(mesh, None, gi.LEGACY, **params)
        self.assertEqual(before.layers[3].slice_status, rps.DEGENERATE_SLICE)
        after, _ = sequence(mesh, RESAMPLE, gi.LEGACY, **params)
        self.assertEqual(after.status(), rls.GEOMETRY_OK)
        layer = after.layers[3]
        record = layer.section_corrections[sc.COPLANAR_RESAMPLING]
        self.assertAlmostEqual(record['layer_thickness_mm'], 0.5, delta=1e-9)
        self.assertAlmostEqual(record['plane_offset_mm'], 0.25, delta=1e-9)
        offset = (np.array(layer.plane_origin) - layer.slice_result.plane.origin) \
            @ np.array(layer.plane_normal)
        self.assertAlmostEqual(offset, 0.25, delta=1e-9)
        self.assertEqual(layer.plane_origin, before.layers[3].plane_origin)

    def test_other_defects_are_not_resampled(self):
        mesh = turned(*STEP)
        centre = mesh.triangles_center
        wall = np.flatnonzero((abs(centre[:, 2] - 1.5) < 1.0)
                              & (np.hypot(centre[:, 0], centre[:, 1]) > 4.5))[:1]
        mesh.update_faces(np.setdiff1d(np.arange(len(mesh.faces)), wall))
        seq, _ = sequence(mesh, RESAMPLE, gi.LEGACY, step_mm=0.5)
        self.assertEqual(seq.layers[0].slice_status, rps.DEGENERATE_SLICE)      # open, no face
        self.assertEqual(seq.layers[0].section_corrections, {})
        md = gi.prepare(mesh, gi.LEGACY).mesh_data()
        planned = rps.slice_at(md, 1, 0.0, 2.0)
        for defect in ({'open_chains': 1}, {'nonmanifold_edges': 2}):
            broken = rps.SliceResult(planned.plane, planned.contours, planned.status, False,
                                     coplanar_faces=planned.coplanar_faces, **defect)
            chosen, record = sc.resample_layer(md, broken, None, 0.5, RESAMPLE, 30.0)
            self.assertIsNone(chosen)
            self.assertEqual(record['reason'], 'MESH_DEFECT_TOO')

    def test_a_resampled_section_that_is_invalid_is_refused(self):
        lower = walls(folded_square((5.0, 0.04, 0.04)), height=4.0)
        lid = trimesh.Trimesh(vertices=[(20, 0, 2), (21, 0, 2), (20, 1, 2)], faces=[(0, 1, 2)],
                              process=False)                          # only a face in the plane
        mesh = trimesh.util.concatenate([lower, lid])
        md = gi.prepare(mesh, gi.LEGACY).mesh_data()
        planned = rps.slice_at(md, 1, 0.0, 2.0)
        self.assertEqual(planned.coplanar_faces, 1)
        chosen, record = sc.resample_layer(md, planned, None, 0.5, BOTH, 30.0)
        self.assertIsNone(chosen)
        self.assertEqual({t['reason'] for t in record['tried']}, {'SECTION_AMBIGUOUS_MATERIAL'})
        self.assertEqual(len(record['tried']), len(sc.sampling_shares()))


class OptionTests(unittest.TestCase):
    def test_off_by_default_and_then_nothing_changes(self):
        self.assertFalse(sc.SectionCorrections().enabled)
        self.assertEqual(rls.SequenceParams().corrections, sc.SectionCorrections())
        for mesh, step in ((turned(*STEP), 0.5), (walls(folded_square((5.0, 0.02, 0.02))), 2.0)):
            plain, records = sequence(mesh, None, step_mm=step)
            limits = sc.SectionCorrections(max_ambiguous_area_mm2=0.5)
            off, same = sequence(mesh, limits, step_mm=step)
            self.assertEqual((timeless(plain), records), (timeless(off), same))
            self.assertEqual(plain.sequence_id, off.sequence_id)
            self.assertNotIn('section_corrections', plain.params.canonical())
            self.assertNotIn('section_corrections', json.dumps(plain.to_json()))
            self.assertNotIn('united_layers', plain.section_validity)

    def test_the_options_are_independent_and_identify_the_sequence(self):
        fold_mesh, step_mesh = walls(folded_square((5.0, 0.02, 0.02))), turned(*STEP)
        ids = set()
        for corrections, folds, steps in ((None, False, False), (UNITE, True, False),
                                          (RESAMPLE, False, True), (BOTH, True, True)):
            seq, _ = sequence(fold_mesh, corrections)
            ids.add(seq.sequence_id)
            self.assertEqual(seq.status() == rls.GEOMETRY_OK, folds, corrections)
            seq, _ = sequence(step_mesh, corrections, step_mm=0.5)
            self.assertEqual(seq.status() == rls.GEOMETRY_OK, steps, corrections)
        self.assertEqual(len(ids), 4)
        self.assertEqual(sc.sampling_shares(), (0.5, 0.4, 0.6, 0.3, 0.7))

    def test_invalid_settings(self):
        for wrong in ({'max_ambiguous_area_mm2': 0.0}, {'max_ambiguous_extent_mm': math.nan},
                      {'max_ambiguous_area_mm2': True}, {'unite_small_overlaps': 1}):
            with self.assertRaises(ValueError):
                sc.SectionCorrections(**wrong)
        with self.assertRaises(ValueError):
            rls.SequenceParams(corrections={'unite_small_overlaps': True})


if __name__ == '__main__':
    unittest.main()
