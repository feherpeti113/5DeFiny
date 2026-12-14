"""TASK-02.7.6B.VIS-03 on the ACTIVE source (TEST-MIGRATE-01, TEST-MIGRATE-01-FIX-01).

Migrated from tests/test_reference_layer_sequence.py (kept unchanged on v2.0.11 for
HIST-ISOLATE-01). Every helper and test method is a byte-identical copy except one assertion
(see below); only the by-file-path v2.0.11 loader is replaced by an import of the active
package in the child block (the active modules import ``core.mesh_identity``, so they run in
a fresh interpreter through tests/child_protocol.py).

Not copied: test_reference_plane_slicing_module_unchanged – HISTORICAL: pins the SHA-256 of
the v2.0.11 reference_plane_slicing.py (VIS-01 closure guard); stays in the original file on
v2.0.11.

Adapted (TEST-MIGRATE-01-FIX-01, user decision: option A): in
test_identifiers_are_deterministic the obsolete label-dependent assertion
``len({a.sequence_id, c.sequence_id, d.sequence_id}) == 3`` is replaced by the MATH-03
contract of test_model_identity.SequenceIdentityTests: the sequence_id ignores the model
label (a == d, only the label differs) and still separates different slice settings
(a != c, step_mm 4.0). Every other assertion is verbatim; the original keeps the old
expectation on v2.0.11.
"""
import json
import math
import sys
import unittest
from pathlib import Path

import numpy as np

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':               # fresh child: active source only
    sys.path.insert(0, str(SOURCE))
    from core.slicing import reference_plane_slicing as rps
    from core.slicing import reference_layer_sequence as rls

_BOX_FACES = np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
                       (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)])


def box_parts(size, center, invert=False):
    h = np.asarray(size, dtype=float) / 2.0
    v = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]) * h + center
    return v, (_BOX_FACES[:, ::-1] if invert else _BOX_FACES)


def mesh_of(*parts):
    vs, fs, off = [], [], 0
    for v, f in parts:
        vs.append(v)
        fs.append(f + off)
        off += len(v)
    return rps.prepare_mesh(vertices=np.vstack(vs), faces=np.vstack(fs))


def cube(size=40.0):
    return mesh_of(box_parts((size, size, size), (0, 0, size / 2)))


def hollow():
    return mesh_of(box_parts((40, 40, 40), (0, 0, 20)),
                   box_parts((20, 20, 20), (0, 0, 20), invert=True))


def _prism(poly, depth):
    """Closed prism (x, y) × [0, depth] of a simple CCW polygon, fan-free ear clipping."""
    poly = np.asarray(poly, dtype=float)
    n = len(poly)
    idx, caps = list(range(n)), []

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    while len(idx) > 3:
        for k in range(len(idx)):
            a, b, c = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            if cross(poly[a], poly[b], poly[c]) <= 0:
                continue
            if any(cross(poly[a], poly[b], poly[m]) >= 0 and cross(poly[b], poly[c], poly[m]) >= 0
                   and cross(poly[c], poly[a], poly[m]) >= 0 for m in idx if m not in (a, b, c)):
                continue
            caps.append((a, b, c))
            idx.pop(k)
            break
    caps.append(tuple(idx))
    v = np.vstack([np.column_stack([poly, np.zeros(n)]),
                   np.column_stack([poly, np.full(n, float(depth))])])
    f = [(a, c, b) for a, b, c in caps] + [(a + n, b + n, c + n) for a, b, c in caps]
    for i in range(n):
        j = (i + 1) % n
        f += [(i, j, j + n), (i, j + n, i + n)]
    return v, np.array(f)


def u_body(flip=False):
    """U profile in (x, z) extruded along Y; flip=True gives the ∩ shape (merge)."""
    v, f = _prism([(0, 0), (60, 0), (60, 50), (40, 50), (40, 15), (20, 15), (20, 50), (0, 50)],
                  30.0)
    v = v[:, [0, 2, 1]] + np.array([-30.0, -15.0, 0.0])
    if flip:
        v[:, 2] = 50.0 - v[:, 2]
    return rps.prepare_mesh(vertices=v, faces=f)


def S(mode, **kw):
    return rls.SequenceParams(mode=mode, **kw)


class PlacementTest(unittest.TestCase):
    def test_s0_planar_layers_and_exact_distance(self):
        seq = rls.generate_sequence(cube(), 'cube', S(rls.S0_PLANAR_XY))
        self.assertEqual(len(seq.layers), 19)                     # 2, 4, …, 38 mm
        np.testing.assert_allclose([l.z_level_mm for l in seq.layers], np.arange(2, 40, 2))
        self.assertTrue(all(l.tilt_deg == 0.0 for l in seq.layers))
        self.assertEqual(seq.pair_counts(), {'VALID': 18, 'GEOMETRY_INVALID': 0,
                                             'UNRESOLVED': 0})
        for p in seq.pairs:
            self.assertAlmostEqual(p.min_distance_mm, 2.0, places=9)
            self.assertAlmostEqual(p.max_distance_mm, 2.0, places=9)
            self.assertTrue(p.parallel)
        self.assertEqual(seq.status(), rls.GEOMETRY_OK)

    def test_s1_fixed_tilt_parallel_planes_step_along_normal(self):
        seq = rls.generate_sequence(cube(), 'cube', S(rls.S1_FIXED_TILT, direction_index=10,
                                                      tilt_deg=20.0))
        n = np.array(seq.layers[0].plane_normal)
        phi, t = math.radians(45.0), math.radians(20.0)
        np.testing.assert_allclose(n, [math.sin(t) * math.cos(phi), math.sin(t) * math.sin(phi),
                                       math.cos(t)], atol=1e-12)
        for a, b in zip(seq.layers, seq.layers[1:]):
            gap = (np.array(b.plane_origin) - np.array(a.plane_origin)) @ n
            self.assertAlmostEqual(gap, 2.0, places=9)
        self.assertTrue(all(l.plane_id == rps.plane_of_direction(10) for l in seq.layers))
        self.assertTrue(all(abs(p.min_distance_mm - 2.0) < 1e-9 for p in seq.pairs))
        # the first plane is one step above the lowest vertex along n
        s_min = float(np.min((cube().vertices - [0, 0, 0]) @ n))
        o0 = np.array(seq.layers[0].plane_origin)
        self.assertAlmostEqual(o0 @ n - s_min, 2.0, places=9)

    def test_s2_schedule_is_deterministic_and_measurable(self):
        p = S(rls.S2_VARIABLE_TILT, direction_index=5, tilt_deg=6.0, s2_tilt_rate_deg=1.5,
              s2_azimuth_hold_layers=2)
        sched = [rls.orientation_for_layer(p, k) for k in range(10)]
        self.assertEqual(sched, [(5, 0.0), (5, 1.5), (5, 3.0), (5, 4.5), (5, 6.0), (5, 6.0),
                                 (6, 6.0), (6, 6.0), (7, 6.0), (7, 6.0)])
        seq = rls.generate_sequence(cube(), 'cube', p)
        for pr in seq.pairs:
            self.assertLessEqual(abs(pr.delta_tilt_deg), 1.5 + 1e-9)
            self.assertIn(round(abs(pr.delta_azimuth_deg), 9), (0.0, 5.0))
            self.assertGreaterEqual(pr.normal_angle_deg, 0.0)
        self.assertGreater(sum(pr.normal_angle_deg for pr in seq.pairs), 0.0)
        self.assertEqual(seq.status(), rls.GEOMETRY_OK)

    def test_identifiers_are_deterministic(self):
        a = rls.generate_sequence(cube(), 'm1', S(rls.S0_PLANAR_XY))
        b = rls.generate_sequence(cube(), 'm1', S(rls.S0_PLANAR_XY))
        c = rls.generate_sequence(cube(), 'm1', S(rls.S0_PLANAR_XY, step_mm=4.0))
        d = rls.generate_sequence(cube(), 'm2', S(rls.S0_PLANAR_XY))
        self.assertEqual([l.layer_id for l in a.layers], [l.layer_id for l in b.layers])
        self.assertEqual(a.layers[3].layer_id, f'{a.sequence_id}-L0003')
        self.assertEqual(a.sequence_id, d.sequence_id)      # MATH-03: label-independent
        self.assertNotEqual(a.sequence_id, c.sequence_id)   # different slice settings
        self.assertEqual(a.sequence_id, b.sequence_id)
        self.assertEqual(a.layers[1].previous_layer_id, a.layers[0].layer_id)
        self.assertIsNone(a.layers[0].previous_layer_id)

    def test_layer_record_has_required_fields(self):
        seq = rls.generate_sequence(cube(), 'cube', S(rls.S0_PLANAR_XY))
        rec = seq.layers[5].to_json()
        for key in ('layer_id', 'sequence_id', 'plane_id', 'direction_id', 'azimuth_deg',
                    'tilt_deg', 'plane_origin', 'plane_normal', 'contour_count',
                    'contour_length_mm', 'contour_area_mm2', 'previous_layer_id',
                    'geometric_status', 'warning_flags'):
            self.assertIn(key, rec)
        self.assertIs(seq.layers[5].slice_result.plane.__class__, rps.ReferencePlane)
        self.assertAlmostEqual(rec['contour_area_mm2'], 1600.0, places=6)
        self.assertAlmostEqual(rec['contour_length_mm'], 160.0, places=6)

    def test_mesh_is_not_copied_per_layer(self):
        md = cube()
        builder = rls.LayerSequenceBuilder(md, 'cube', S(rls.S0_PLANAR_XY))
        seq = builder.finish()
        self.assertIs(builder.md, md)
        self.assertFalse(any(hasattr(l, 'vertices') or hasattr(l, 'mesh') for l in seq.layers))
        self.assertEqual(seq.approx_bytes(), sum(l.approx_bytes() for l in seq.layers))

    def test_max_layers(self):
        seq = rls.generate_sequence(cube(), 'cube', S(rls.S0_PLANAR_XY, max_layers=5))
        self.assertEqual(len(seq.layers), 5)
        self.assertTrue(seq.complete)


class ValidationTest(unittest.TestCase):
    def test_deliberately_crossing_sequence_is_detected_and_kept(self):
        seq = rls.generate_sequence(cube(), 'cube', S(rls.S2_VARIABLE_TILT, tilt_deg=20.0,
                                                      s2_preset='crossing'))
        self.assertEqual(seq.status(), rls.GEOMETRY_INVALID)
        bad = [p for p in seq.pairs if p.status == rls.GEOMETRY_INVALID]
        self.assertTrue(bad)
        self.assertTrue(all(p.min_distance_mm < 0 for p in bad))
        self.assertTrue(any('PLANES_CROSS_THROUGH_SECTION' in p.flags for p in bad))
        self.assertTrue(seq.nonadjacent_violations)
        # invalid layers are kept in order, nothing deleted or hidden
        self.assertEqual([l.index for l in seq.layers], list(range(len(seq.layers))))
        self.assertTrue(any(l.geometric_status == rls.GEOMETRY_INVALID for l in seq.layers))

    def test_local_distance_extremes_are_exact_on_contour_vertices(self):
        seq = rls.generate_sequence(cube(), 'cube', S(rls.S2_VARIABLE_TILT, tilt_deg=20.0,
                                                      s2_preset='crossing'))
        for p in seq.pairs[:8]:
            lo, up = seq.layers[p.lower_index], seq.layers[p.upper_index]
            no, nn = np.array(up.plane_origin), np.array(up.plane_normal)
            lo_o, lo_n = np.array(lo.plane_origin), np.array(lo.plane_normal)
            d = np.concatenate([-(lo.points() - no) @ nn, (up.points() - lo_o) @ lo_n])
            self.assertAlmostEqual(p.min_distance_mm, d.min(), places=9)
            self.assertAlmostEqual(p.max_distance_mm, d.max(), places=9)
            # a dense sample of the lower section region never goes below the vertex minimum
            pts2 = lo.slice_result.contours[0].points_2d
            w = np.random.default_rng(0).dirichlet(np.ones(len(pts2)), 400)
            inner = w @ lo.slice_result.contours[0].points
            self.assertGreaterEqual((-(inner - no) @ nn).min(), d.min() - 1e-9)

    def test_crossing_outside_the_model_is_not_an_error(self):
        seq = rls.generate_sequence(cube(), 'cube', S(rls.S2_VARIABLE_TILT, tilt_deg=10.0))
        outside = [p for p in seq.pairs if 'PLANES_CROSS_OUTSIDE_SECTIONS' in p.flags]
        self.assertTrue(outside)
        self.assertTrue(all(p.status == rls.PAIR_VALID for p in outside))
        self.assertTrue(all(not p.parallel and p.line_direction is not None for p in outside))

    def test_contour_split_and_merge(self):
        up = rls.generate_sequence(u_body(), 'u', S(rls.S0_PLANAR_XY))
        sp = [p for p in up.pairs if p.splits]
        self.assertEqual(len(sp), 1)
        self.assertEqual((up.layers[sp[0].lower_index].z_level_mm,
                          up.layers[sp[0].upper_index].z_level_mm), (14.0, 16.0))
        self.assertIn('CONTOUR_SPLIT', sp[0].flags)
        self.assertEqual(sp[0].contour_count_change, 1)
        down = rls.generate_sequence(u_body(flip=True), 'n', S(rls.S0_PLANAR_XY))
        mg = [p for p in down.pairs if p.merges]
        self.assertEqual(len(mg), 1)
        self.assertIn('CONTOUR_MERGE', mg[0].flags)
        self.assertEqual(mg[0].contour_count_change, -1)

    def test_degenerate_layers_are_unresolved_not_removed(self):
        seq = rls.generate_sequence(hollow(), 'hollow', S(rls.S0_PLANAR_XY))
        self.assertEqual(len(seq.layers), 19)
        deg = [l for l in seq.layers if l.slice_status == rps.DEGENERATE_SLICE]
        self.assertEqual([l.z_level_mm for l in deg], [10.0, 30.0])
        self.assertTrue(all(l.geometric_status == rls.UNRESOLVED for l in deg))
        self.assertEqual(seq.pair_counts()[rls.UNRESOLVED], 4)
        mid = [l for l in seq.layers if l.z_level_mm == 20.0][0]
        self.assertAlmostEqual(mid.contour_area_mm2, 1600.0 - 400.0, places=6)
        self.assertEqual(seq.status(), rls.UNRESOLVED)

    def test_both_empty_pair_is_unresolved(self):
        a = rls.generate_sequence(cube(), 'cube', S(rls.S0_PLANAR_XY, max_layers=2))
        empty = rls.Layer('x-L0', 'x', 0, 1, 1, 0.0, 0.0, 99.0, (0, 0, 99.0), (0, 0, 1.0),
                          rps.slice_at(cube(), 1, 0.0, 99.0), None)
        empty2 = rls.Layer('x-L1', 'x', 1, 1, 1, 0.0, 0.0, 101.0, (0, 0, 101.0), (0, 0, 1.0),
                           rps.slice_at(cube(), 1, 0.0, 101.0), 'x-L0')
        a.layers = [empty, empty2]
        rls.validate_sequence(a)
        self.assertEqual(a.pairs[0].status, rls.UNRESOLVED)
        self.assertIn('BOTH_EMPTY', a.pairs[0].flags)


class CacheCancelExtrusionTest(unittest.TestCase):
    def test_cache_reuses_sections_and_gives_identical_result(self):
        cache = rls.SliceCache()
        p = S(rls.S1_FIXED_TILT, direction_index=3, tilt_deg=15.0)
        a = rls.generate_sequence(cube(), 'cube', p, cache=cache)
        b = rls.generate_sequence(cube(), 'cube', p, cache=cache)
        self.assertEqual(a.slice_calls, len(a.layers))
        self.assertEqual(b.slice_calls, 0)
        self.assertEqual(b.cache_hits, len(b.layers))
        strip = lambda s: {k: v for k, v in s.to_json().items()
                           if k not in ('generation_s', 'validation_s', 'slice_calls',
                                        'cache_hits')}
        self.assertEqual(json.dumps(strip(a), sort_keys=True), json.dumps(strip(b), sort_keys=True))

    def test_cancel_keeps_partial_sequence(self):
        b = rls.LayerSequenceBuilder(cube(), 'cube', S(rls.S0_PLANAR_XY, step_mm=0.5))
        b.step(3)
        b.cancel()
        self.assertFalse(b.step(5))
        seq = b.finish()
        self.assertEqual(len(seq.layers), 3)
        self.assertTrue(seq.cancelled)
        self.assertFalse(seq.complete)
        self.assertEqual(seq.status(), rls.UNRESOLVED)

    def test_extrusion_parameters_prepared_not_applied(self):
        e = rls.ExtrusionParams()
        self.assertAlmostEqual(e.nominal_overhang_mm, 0.12, places=12)
        self.assertEqual((e.extrusion_width_mm, e.layer_height_mm, e.max_overhang_ratio),
                         (0.4, 0.2, 0.30))
        a = rls.generate_sequence(cube(), 'c', S(rls.S0_PLANAR_XY))
        b = rls.generate_sequence(cube(), 'c', S(rls.S0_PLANAR_XY, extrusion=rls.ExtrusionParams(
            0.6, 0.3, 0.5)))
        self.assertEqual(a.sequence_id, b.sequence_id)       # not part of the geometry
        self.assertEqual([l.z_level_mm for l in a.layers], [l.z_level_mm for l in b.layers])
        self.assertTrue(all(l.manufacturability_status == rls.NOT_EVALUATED for l in a.layers))
        self.assertEqual(a.summary()['manufacturability_status'], rls.NOT_EVALUATED)

    def test_parameter_validation(self):
        for kw in ({'mode': 'X'}, {'step_mm': 0}, {'tilt_deg': 31.0}, {'direction_index': 73},
                   {'s2_preset': 'best'}, {'max_layers': -1}):
            with self.assertRaises(ValueError):
                rls.SequenceParams(**kw)

    def test_outputs(self):
        import csv
        import tempfile
        seq = rls.generate_sequence(u_body(), 'u', S(rls.S0_PLANAR_XY))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'm.csv'
            rls.write_metrics_csv(seq.metric_rows(), path)
            with open(path, encoding='utf-8') as fh:
                rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), len(seq.layers))
        self.assertEqual(list(rows[0].keys()), list(rls.LayerSequence.METRIC_COLUMNS))
        rec = rls.validation_record(seq)
        self.assertEqual(len(rec['pairs']), len(seq.layers) - 1)
        json.dumps(rec)


CHILD_CASES = ('PlacementTest', 'ValidationTest', 'CacheCancelExtrusionTest')


class ActiveReferenceLayerSequenceTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_reference_layer_sequence(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveReferenceLayerSequenceTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveReferenceLayerSequenceTests, CHILD_CASES)
