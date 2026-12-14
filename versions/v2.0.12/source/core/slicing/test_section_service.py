"""ADAPT-01.5: one section service behind the layer sequences, the single plane, the planar slicer
and the strand paths.

The same cut must give the same contours everywhere, a refused one must never become a path, and
what was clean must stay bit for bit what it was.
"""
import json
import math
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import numpy as np
import trimesh

from core import slicer
from core.slicing import adaptive_layers as al
from core.slicing import contour_graph as cg
from core.slicing import geometry_integration as gi
from core.slicing import geometry_normalization as gn
from core.slicing import layer_toolpath as lt
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps
from core.slicing import section_corrections as sc
from core.slicing import section_service as ss
from core.slicing import strand_graph as sg
from core.slicing import test_contour_graph as tg
from core.slicing import test_section_corrections as tc
from core.slicing.planar_contours import ContourTopologyError

KINDS = (sc.COPLANAR_RESAMPLING, sc.SMALL_OVERLAP_UNION, sc.CONTOUR_GRAPH_REBUILD)
REPAIR = sc.LOCAL_CONTOUR_REPAIR                 # GEOMETRY-REPAIR-03: the last attempt
FOLDED = tc.walls(tc.folded_square((5.0, 0.02, 0.02)), tc.HOLE, height=4.0)
TOO_MUCH = tc.walls(tc.folded_square((5.0, 0.04, 0.03)), height=4.0)
WALL = tg.solid(*tg.WALL, tg.box(2, 2, 5, 5, inverted=True), tg.box(3, 3, 4, 4))
OVERLAP = tg.solid(tg.box(0, 0, 10, 10), tg.box(5, 5, 15, 15))
STEP = tc.turned(*tc.STEP)                                   # a face in the plane z = 2
CLEAN = tg.solid(tg.box(0, 0, 10, 10), tg.box(2, 2, 5, 5, inverted=True))


def service(mesh, mode=gi.ROBUST, **options):
    prep = gi.prepare(mesh, mode)
    out = prep.section_service(**options)
    out.mesh_data = prep.mesh_data()
    return out


def level_layer(z, thickness=1.0, index=0):
    """A level layer whose middle is at ``z``."""
    return al.TrialLayer(index, al.Plane(z - thickness / 2), al.Plane(z + thickness / 2))


def strand_section(mesh, layer, mode=gi.ROBUST, sections='service'):
    prep = gi.prepare(mesh, mode)
    return lt.layer_geometry(
        np.asarray(prep.mesh.vertices, dtype=float), np.asarray(prep.mesh.faces),
        gn.contour_tolerance(prep.mesh.bounds), layer, lt.PathSettings(),
        prep.section_normalizer, sections=prep.section_service() if sections else None)


def planar(mesh, mode=gi.LEGACY, height=1.0, correct=True, **options):
    """Perimeters of the planar slicer per layer, and the service."""
    prep = gi.prepare(mesh, mode)
    sections = prep.section_service() if correct else None
    segments = slicer.generate_planar_segments(
        prep.mesh, layer_height=height, line_width=0.4, path_step_mm=50.0, **prep.planar_kwargs(),
        section_service=sections, **options)
    return segments, sections


def perimeters(segments):
    out = {}
    for s in segments:
        if s.kind == 'external_perimeter':
            out.setdefault(s.layer_id, []).append(np.array([(p.x, p.y) for p in s.points]))
    return out


def canonical(rings):
    """Rings without points on straight edges and repeated ones, from the lowest point, in order."""
    out = []
    for ring in rings:
        ring = np.asarray(ring, dtype=float)[:, :2]
        if np.array_equal(ring[0], ring[-1]):
            ring = ring[:-1]
        before, after = np.roll(ring, 1, axis=0), np.roll(ring, -1, axis=0)
        a, b = ring - before, after - ring
        bend = np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])
        ring = ring[bend > 1e-7 * np.maximum(np.linalg.norm(after - before, axis=1), 1e-12)]
        if rps._shoelace(ring) < 0:
            ring = ring[::-1]
        ring = np.roll(ring, -int(np.lexsort(np.round(ring, 6).T[::-1])[0]), axis=0)
        out.append(ring)
    return sorted(out, key=lambda r: (round(abs(rps._shoelace(r)), 6), *np.round(r[0], 6)))


class OrderTests(unittest.TestCase):
    def test_every_branch(self):
        """(mesh, mode, bounds) -> status, corrections tried and their outcome."""
        top = (level_layer(1.5), 0.0)                        # planned at the top, z = 2
        for name, mesh, mode, z, bounds, status, tried in (
                ('clean', CLEAN, gi.ROBUST, 1.3, None, ss.VALID, {}),
                ('folded', FOLDED, gi.ROBUST, 1.3, None, ss.VALID, {KINDS[1]: sc.ACCEPTED}),
                ('folded too much', TOO_MUCH, gi.ROBUST, 1.3, None, ss.UNRESOLVED,
                 {KINDS[1]: sc.REFUSED, KINDS[2]: sc.REFUSED, REPAIR: sc.REFUSED}),
                ('only robust unites', FOLDED, gi.NORMALIZED, 1.3, None, ss.UNRESOLVED,
                 {KINDS[2]: sc.REFUSED, REPAIR: sc.REFUSED}),
                ('common wall', WALL, gi.LEGACY, 1.3, None, ss.VALID, {KINDS[2]: sc.ACCEPTED}),
                ('common wall', WALL, gi.ROBUST, 1.3, None, ss.VALID, {KINDS[2]: sc.ACCEPTED}),
                ('overlap', OVERLAP, gi.ROBUST, 1.3, None, ss.UNRESOLVED,
                 {KINDS[1]: sc.REFUSED, KINDS[2]: sc.REFUSED, REPAIR: sc.REFUSED}),
                ('face', STEP, gi.LEGACY, 2.0, top, ss.VALID, {KINDS[0]: sc.ACCEPTED}),
                ('face', STEP, gi.ROBUST, 2.0, top, ss.VALID, {KINDS[0]: sc.ACCEPTED}),
                ('face, no layer', STEP, gi.ROBUST, 2.0, None, ss.UNRESOLVED,
                 {KINDS[0]: sc.REFUSED}),
                ('above the model', STEP, gi.ROBUST, 9.0, None, ss.EMPTY, {})):
            with self.subTest(name, mode=mode):
                s = service(mesh, mode)
                plane = rps.ReferencePlane.make(1, 0.0, z, s.mesh_data.pivot_xy)
                before = s.mesh_data.representation_sha256
                out = s.section(plane, bounds=bounds)
                self.assertEqual((out.status, {k: r['status'] for k, r in out.records.items()}),
                                 (status, tried))
                self.assertEqual(out.planned, plane)
                self.assertEqual(out.corrected, sc.ACCEPTED in tried.values())
                self.assertEqual(s.mesh_data.representation_sha256, before)
                if bounds is None:                           # never another plane
                    self.assertEqual(out.sampled, plane)
                if not out.corrected:
                    self.assertIs(out.section, out.original)
                self.assertEqual(out.reason is None, status != ss.UNRESOLVED)
                json.dumps(out.evidence(), allow_nan=False)

    def test_without_layer_bounds_there_is_no_other_cut(self):
        s = service(STEP, gi.LEGACY)
        out = s.section(rps.ReferencePlane.make(1, 0.0, 2.0, s.mesh_data.pivot_xy))
        self.assertEqual(out.records[sc.COPLANAR_RESAMPLING]['reason'], ss.NO_LAYER_BOUNDS)
        self.assertEqual((out.reason, out.section.status),
                         (gi.DEGENERATE, rps.DEGENERATE_SLICE))

    def test_a_correction_runs_once_per_cut(self):
        s = service(OVERLAP)
        plane = rps.ReferencePlane.make(1, 0.0, 1.3, s.mesh_data.pivot_xy)
        result = rps.slice_mesh(s.mesh_data, plane)
        with mock.patch.object(cg, 'rebuild_section', wraps=cg.rebuild_section) as rebuild, \
                mock.patch.object(sc, 'unite_reference_section',
                                  wraps=sc.unite_reference_section) as unite:
            records = {}
            for _ in range(2):
                self.assertIsNone(ss.correct_rejected(
                    s.mesh_data, result, gi.AMBIGUOUS_MATERIAL, sc.AUTOMATIC, records,
                    robust=True))
            self.assertEqual((rebuild.call_count, unite.call_count), (1, 1))

    def test_judging_a_sequence_again_changes_nothing(self):
        for mesh, kind in ((FOLDED, 'union'), (WALL, 'graph'), (OVERLAP, 'refused')):
            with self.subTest(kind):
                prep = gi.prepare(mesh, gi.ROBUST)
                seq, records = tc.sequence(mesh, sc.AUTOMATIC, step_mm=0.75)
                before, validity = tc.timeless(seq), dict(seq.section_validity)
                again = gi.apply_to_layer_sequence(seq, prep.reference_plane_validator(),
                                                   prep.mesh_data())
                self.assertEqual((again, tc.timeless(seq), seq.section_validity),
                                 (records, before, validity))


class PlanarTests(unittest.TestCase):
    def test_clean_layers_are_unchanged(self):
        for mode in gi.MODES:
            plain, _ = planar(CLEAN, mode, correct=False)
            corrected, sections = planar(CLEAN, mode)
            ids = [[replace(s, segment_id=0) for s in run] for run in (plain, corrected)]
            self.assertEqual(*ids)
            self.assertEqual((sections.log, sections.mesh_data), ([], None))     # never asked

    def test_corrected_layers_reach_the_paths(self):
        for mesh, mode, kind, areas in (
                (FOLDED, gi.ROBUST, KINDS[1], (16.0, 100.05)),
                (WALL, gi.LEGACY, KINDS[2], (1.0, 9.0, 150.0))):
            with self.subTest(kind, mode=mode):
                with self.assertRaises(ContourTopologyError):
                    planar(mesh, mode, correct=False)
                segments, sections = planar(mesh, mode)
                made = perimeters(segments)
                self.assertEqual(sorted(made), [0, 1, 2, 3])
                for rings in made.values():
                    self.assertEqual([round(abs(rps._shoelace(r)), 4) for r in canonical(rings)],
                                     list(areas))
                self.assertEqual([r['status'] for r in sections.log], [ss.VALID] * 4)
                self.assertEqual([list(x['correction'] for x in r['records'])
                                  for r in sections.log], [[kind]] * 4)
                # the infill leaves the holes empty
                low, high = (3.1, 6.9) if mesh is FOLDED else (2.1, 2.9)
                for s in segments:
                    if s.kind == 'infill':
                        x, y = np.mean([(p.x, p.y) for p in s.points], axis=0)
                        self.assertFalse(low < x < high and 3.1 < y < 4.9)

    def test_a_face_in_the_plane_makes_no_hole(self):
        """Layers of 0.8 mm: the middle of the third is the face at z = 2."""
        radii = lambda segments: {k: [round(float(np.hypot(*r.T).max()), 6) for r in canonical(v)]
                                  for k, v in perimeters(segments).items()}
        for mode in gi.MODES:
            with self.subTest(mode):
                if mode == gi.ROBUST:
                    with self.assertRaises(ContourTopologyError):
                        planar(STEP, mode, 0.8, correct=False)
                else:                              # the defect: a hole of 3 mm that is not there
                    self.assertEqual(radii(planar(STEP, mode, 0.8, correct=False)[0])[2],
                                     [3.0, 5.0])
                segments, sections = planar(STEP, mode, 0.8)
                self.assertEqual(radii(segments), {0: [5.0], 1: [5.0], 2: [5.0], 3: [3.0],
                                                   4: [3.0]})
                [entry] = sections.log
                [record] = entry['records']
                self.assertEqual((record['share'], record['tried']), (0.6, []))  # not over it
                self.assertAlmostEqual(record['plane_offset_mm'], 0.08, delta=1e-12)
                self.assertAlmostEqual(entry['sampled_plane']['z_level_mm'], 1.92, delta=1e-12)
                # printed at the height of its layer, not of the cut
                z = {p.z for s in segments if s.layer_id == 2 for p in s.points}
                self.assertEqual({round(v, 9) for v in z}, {2.0})

    def test_a_refused_section_raises_the_original_error(self):
        for mesh, mode in ((OVERLAP, gi.LEGACY), (OVERLAP, gi.ROBUST), (TOO_MUCH, gi.ROBUST),
                           (FOLDED, gi.LEGACY), (FOLDED, gi.NORMALIZED)):
            with self.subTest(mode=mode):
                errors = []
                for correct in (False, True):
                    with self.assertRaises(ContourTopologyError) as caught:
                        planar(mesh, mode, correct=correct)
                    errors.append((str(caught.exception), caught.exception.diagnostics))
                self.assertEqual(*errors)


class StrandTests(unittest.TestCase):
    def test_corrected_layers_have_islands_and_strands(self):
        for mesh, mode, kind, islands in ((FOLDED, gi.ROBUST, KINDS[1], [1]),
                                          (WALL, gi.LEGACY, KINDS[2], [1, 0])):
            g = strand_section(mesh, level_layer(1.3), mode)
            self.assertEqual((g['status'], g['share']), (lt.OK, 0.5))
            self.assertEqual([i['holes'] for i in g['islands']], islands)
            [entry] = g['corrections']
            self.assertEqual([r['correction'] for r in entry['records']], [kind])
            self.assertTrue(len(g['lines']))
            before = strand_section(mesh, level_layer(1.3), mode, sections=None)
            self.assertEqual(before['status'], lt.UNRESOLVED)
            self.assertNotIn('corrections', before)

    def test_the_cut_moves_off_a_face_inside_the_layer_only(self):
        for turn in (None, (-0.1, 0.05)):
            mesh, layer = STEP.copy(), level_layer(2.0, 0.8)
            if turn:                               # the same layer and model, leaning
                lower, upper = (al.Plane(z, *turn) for z in (2.0 - 0.4, 2.0 + 0.4))
                frame = upper.frame
                mesh.apply_transform(np.block([
                    [frame.T, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]))
                mesh.apply_translation([0, 0, 2.0 - 2.0 / upper.normal[2]])
                layer = al.TrialLayer(0, lower, upper)
            g = strand_section(mesh, layer)
            self.assertEqual((g['status'], g['share'], g['tried']), (lt.OK, 0.6, []))
            [ring] = g['rings']
            self.assertAlmostEqual(abs(rps._shoelace(ring)),
                                   24 * 25 * math.sin(math.radians(7.5)), delta=1e-5)

    def test_an_unresolved_layer_has_no_strands_and_supports_nothing(self):
        g = strand_section(OVERLAP, level_layer(1.3))
        self.assertEqual((g['status'], len(g['tried'])), (lt.UNRESOLVED, 1))     # no other share
        self.assertNotIn('rings', g)
        # a solid block whose layers 1-3 cannot be decided, because another one is inside it
        mesh = tg.solid(tg.box(0, 0, 10, 10, 2.0), (tg.box(2, 2, 5, 5, 0.6)[0] + (0, 0, 0.2),
                                                    tg.box(2, 2, 5, 5, 0.6)[1]))
        prep = gi.prepare(mesh, gi.ROBUST)
        settings = lt.PathSettings()
        model = sg.build(np.asarray(prep.mesh.vertices), np.asarray(prep.mesh.faces),
                         gn.contour_tolerance(prep.mesh.bounds),
                         [(0, l, {'kind': 'PLANAR'}) for l in al.planar_layers(2.0, 0.2)],
                         mesh_sha256=prep.mesh_data().representation_sha256, settings=settings,
                         normalizer=prep.section_normalizer, sections=prep.section_service())
        status = [model.sections[sid].status for _, _, sid in model.steps]
        self.assertEqual(status, [lt.OK] + [lt.UNRESOLVED] * 3 + [lt.OK] * 6)
        layers = [lid for _, lid, _ in model.steps]
        self.assertFalse([s for s in model.strands.values() if s.layer_id in layers[1:4]])
        self.assertEqual(set(model.section_corrections), {model.steps[k][2] for k in (1, 2, 3)})
        sg.build_graph(model)
        above = [s.support['verdict'] for s in model.strands.values() if s.layer_id == layers[4]]
        self.assertTrue(above)
        self.assertNotIn(sg.ACCEPTED, above)


class ParityTests(unittest.TestCase):
    """The same plane, mesh, mode and limits: one contour set at every entry."""

    def assert_same(self, one, other, tolerance, label):
        one, other = canonical(one), canonical(other)
        self.assertEqual([len(r) for r in one], [len(r) for r in other], label)
        for a, b in zip(one, other):
            self.assertLessEqual(float(np.abs(a - b).max()), tolerance, label)

    def test_one_cut_at_every_entry(self):
        for name, mesh, mode in (('clean', CLEAN, gi.LEGACY), ('clean', CLEAN, gi.ROBUST),
                                 ('folded', FOLDED, gi.ROBUST), ('wall', WALL, gi.LEGACY),
                                 ('wall', WALL, gi.ROBUST)):
            with self.subTest(name, mode=mode):
                s = service(mesh, mode)
                tolerance = gn.contour_tolerance(s.mesh_data.bounds)
                z = 1.5                                      # middle of the layer 1...2
                pivot = np.array(s.mesh_data.pivot_xy)
                view = s.section(rps.ReferencePlane.make(1, 0.0, z, pivot))
                single = [c.points for c in view.section.contours]
                # the same plane as the top of a layer of the sequence
                seq, _ = tc.sequence(mesh, sc.AUTOMATIC, mode, step_mm=0.75)
                [layer] = [l for l in seq.layers if l.z_level_mm == z]
                self.assertEqual(layer.geometric_status, rls.GEOMETRY_OK)
                for a, b in zip(layer.slice_result.contours, view.section.contours):
                    np.testing.assert_array_equal(a.points, b.points)        # bit for bit
                self.assert_same(single, perimeters(planar(mesh, mode)[0])[1], tolerance, 'batch')
                g = strand_section(mesh, level_layer(z), mode)
                self.assert_same(single, g['rings'], tolerance, 'strands')

    def test_a_resampled_cut_is_the_same_cut(self):
        """Batch and strands move the same planned cut to the same plane."""
        segments, sections = planar(STEP, gi.ROBUST, 0.8)
        g = strand_section(STEP, level_layer(2.0, 0.8))
        self.assert_same(perimeters(segments)[2], g['rings'], 1e-6, 'resampled')
        self.assertAlmostEqual(sections.log[0]['sampled_plane']['z_level_mm'],
                               g['corrections'][0]['sampled_plane']['z_level_mm'], delta=1e-12)

    def test_frame_planes(self):
        frame = al.Plane(3.0, -0.2, 0.1).frame
        plane = ss.FramePlane.at(frame, 2.5)
        points = np.random.default_rng(1).uniform(-5, 5, (20, 3))
        np.testing.assert_allclose(plane.signed_distance(points), points @ frame[2] - 2.5,
                                   atol=1e-12)
        for p in (plane, plane.moved(4.0, (1.0, 2.0))):
            np.testing.assert_allclose(p.to_plane_coords(points), points @ frame[:2].T, atol=1e-12)
        self.assertAlmostEqual(float(plane.moved(4.0, (1.0, 2.0)).signed_distance((1, 2, 4))), 0.0,
                               delta=1e-12)
        self.assertAlmostEqual(plane.tilt_deg, al.Plane(3.0, -0.2, 0.1).tilt_deg, delta=1e-9)
        json.dumps(plane.to_json(), allow_nan=False)


class CacheTests(unittest.TestCase):
    def test_the_key_has_everything_that_can_change_the_section(self):
        md = service(WALL).mesh_data
        plane = rps.ReferencePlane.make(1, 0.0, 1.3, md.pivot_xy)
        policy = gi.prepare(WALL, gi.ROBUST).policy
        base = dict(mode=gi.ROBUST, policy=policy, corrections=sc.AUTOMATIC, max_tilt_deg=30.0)
        key = lambda sha=md.representation_sha256, plane=plane, bounds=None, **other: \
            ss.section_key(sha, plane, bounds, **{**base, **other})
        up = np.nextafter(1.3, 2.0)
        keys = [key(), key(service(CLEAN).mesh_data.representation_sha256),
                key(plane=rps.ReferencePlane.make(1, 0.0, up, md.pivot_xy)),
                key(plane=rps.ReferencePlane.make(2, 0.0, 1.3, md.pivot_xy)),
                key(bounds=(level_layer(1.3), 0.5)), key(bounds=(level_layer(1.3), 0.0)),
                key(bounds=(level_layer(1.3, 0.9), 0.5)), key(mode=gi.LEGACY), key(policy=None),
                key(max_tilt_deg=20.0), key(corrections=sc.SectionCorrections()),
                key(corrections=sc.SectionCorrections(True, True, 0.002, 0.1, True))]
        for module, name in ((rps, 'SLICE_ALGORITHM_VERSION'), (ss, 'VERSION'), (gi, 'VERSION')):
            with mock.patch.object(module, name, 'NEXT'):
                keys.append(key())
        with mock.patch.object(sc, 'sampling_shares', lambda: (0.5, 0.25)):
            keys.append(key())
        self.assertEqual(len(set(keys)), len(keys))
        self.assertEqual(key(), keys[0])

    def test_with_and_without_the_plane_cache(self):
        data = lambda out: (out.status, out.reason, out.section.to_json(), out.evidence())
        for mesh in (WALL, FOLDED, OVERLAP, CLEAN):
            cache = ss.SectionCache()
            plain, cached = service(mesh), service(mesh, cache=cache)
            plane = rps.ReferencePlane.make(3, 7.0, 1.6, plain.mesh_data.pivot_xy)
            expected = data(plain.section(plane))
            first = cached.section(plane)
            self.assertEqual(data(first), expected)
            for c in first.section.contours:                 # a caller cannot spoil the cache
                c.points[:] = 0.0
            first.records.clear()
            self.assertEqual(data(cached.section(plane)), expected)
            self.assertEqual((len(cache), cache.hits), (0, 0) if mesh is CLEAN else (1, 1))

    def test_with_and_without_the_slice_cache(self):
        """It holds the raw sections only: a corrected one is made again, and is the same."""
        for mesh, params in ((WALL, {}), (FOLDED, {}), (STEP, {'step_mm': 0.5}),
                             (WALL, {'mode': rls.S1_FIXED_TILT, 'tilt_deg': 5.0})):
            prep = gi.prepare(mesh, gi.ROBUST)
            cache, runs = rls.SliceCache(), []
            for used in (None, cache, cache):
                seq = rls.LayerSequenceBuilder(prep.mesh_data(), 'x', rls.SequenceParams(**{
                    'step_mm': 0.75, **params}, corrections=sc.AUTOMATIC), cache=used).finish()
                gi.apply_to_layer_sequence(seq, prep.reference_plane_validator(),
                                           prep.mesh_data())
                run = tc.timeless(seq)
                hits = run.pop('cache_hits')
                run.pop('slice_calls')
                runs.append((run, sc.records(seq)))
            self.assertEqual(hits, len(seq))
            self.assertEqual(runs[0], runs[1])
            self.assertEqual(runs[0], runs[2])
            self.assertTrue(any(l.section_corrections for l in seq.layers))


class ImportTests(unittest.TestCase):
    def test_the_core_needs_no_window_and_no_drawing(self):
        code = ('import sys; sys.path.insert(0, sys.argv[1])\n'
                'from core import slicer\n'
                'from core.slicing import section_service, strand_graph, layer_toolpath\n'
                'print([m for m in sys.modules if m.split(".")[0] in ("PySide6", "matplotlib")])')
        root = Path(ss.__file__).resolve().parents[2]
        out = subprocess.run([sys.executable, '-B', '-c', code, str(root)], capture_output=True,
                             text=True, timeout=120)
        self.assertEqual((out.returncode, out.stdout.strip()), (0, '[]'), out.stderr)


if __name__ == '__main__':
    unittest.main()
