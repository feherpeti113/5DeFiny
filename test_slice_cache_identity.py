"""TASK-MATH-04 – exact geometric SliceCache identity and cache integrity.

Every case compares the returned sections themselves (contours, areas, topology and
diagnostics) with a fresh ``slice_mesh`` computation, not only the keys.
"""

from dataclasses import FrozenInstanceError, replace
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

import numpy as np
import trimesh


ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
BOX_FILE = ROOT / 'tests' / 'fixtures' / 'automatic_follow_cube.stl'

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    from core import mesh_identity as identity
    from core.mesh_io import load_stl
    from core.slicing import reference_layer_sequence as layers
    from core.slicing import reference_plane_slicing as planes


def legacy_key(model_id, direction, tilt, z, max_tilt):
    """The SliceCache.key rule before TASK-MATH-04 (verbatim)."""
    return (model_id, int(direction), round(float(tilt), 9), round(float(z), 9),
            round(float(max_tilt), 9))


def l_prism(step_z=5.0, offset=(0.0, 0.0, 0.0)):
    """Closed L-prism: x 0…10 below ``step_z``, x 0…5 above, y 0…10, z 0…10."""
    poly = [(0.0, 0.0), (10.0, 0.0), (10.0, step_z), (5.0, step_z), (5.0, 10.0), (0.0, 10.0)]
    n = len(poly)
    vertices = np.array([(x, 0.0, z) for x, z in poly] + [(x, 10.0, z) for x, z in poly])
    faces = []
    for i in range(1, n - 1):
        faces += [(0, i + 1, i), (n, n + i, n + i + 1)]
    for i in range(n):
        j = (i + 1) % n
        faces += [(i, j, n + j), (i, n + j, n + i)]
    return planes.prepare_mesh(vertices=vertices + np.asarray(offset), faces=np.array(faces))


def box_mesh(size=10.0):
    mesh = trimesh.creation.box((size, size, size))
    mesh.apply_translation((size / 2.0, size / 2.0, size / 2.0))
    return planes.prepare_mesh(mesh)


def torus_mesh():
    return planes.prepare_mesh(trimesh.creation.torus(10.0, 3.0, major_sections=24,
                                                      minor_sections=12))


def plane_hex(plane):
    return (plane.direction_index, float(plane.tilt_deg).hex(), float(plane.z_level_mm).hex(),
            *(float(x).hex() for name in ('origin', 'normal', 'u', 'v')
              for x in getattr(plane, name)))


def net_area(result):
    if result.open_chains:
        return None
    return float(sum(abs(c.area_mm2) * (1 if c.nesting_depth % 2 == 0 else -1)
                     for c in result.contours if c.closed))


class Assertions:
    def assert_same_result(self, actual, expected):
        """Bitwise equality of plane, contours, areas, topology and diagnostics."""
        self.assertEqual(plane_hex(actual.plane), plane_hex(expected.plane))
        for name in ('status', 'usable', 'segment_count', 'touching_vertices',
                     'coplanar_faces', 'open_chains', 'nonmanifold_edges', 'mesh_sha256'):
            self.assertEqual(getattr(actual, name), getattr(expected, name), name)
        self.assertEqual(float(actual.max_tilt_deg).hex(), float(expected.max_tilt_deg).hex())
        self.assertEqual(list(actual.warnings), list(expected.warnings))
        self.assertEqual(actual.contour_count, expected.contour_count)
        self.assertEqual(actual.total_length_mm, expected.total_length_mm)
        self.assertEqual(net_area(actual), net_area(expected))
        self.assertEqual(len(actual.contours), len(expected.contours))
        for a, e in zip(actual.contours, expected.contours):
            self.assertEqual((a.closed, a.nesting_depth), (e.closed, e.nesting_depth))
            self.assertEqual(float(a.length_mm).hex(), float(e.length_mm).hex())
            self.assertEqual(float(a.area_mm2).hex(), float(e.area_mm2).hex())
            for x, y in ((a.points, e.points), (a.points_2d, e.points_2d)):
                self.assertEqual((x.dtype, x.shape), (y.dtype, y.shape))
                self.assertEqual(x.tobytes(), y.tobytes())
                self.assertTrue(x.flags.writeable)

    def assert_cache_roundtrip(self, mesh, plane, max_tilt=30.0, cache=None):
        """put → get of this plane returns exactly the fresh computation."""
        cache = cache if cache is not None else layers.SliceCache()
        fresh = planes.slice_mesh(mesh, plane, max_tilt_deg=max_tilt)
        key = cache.key(mesh.representation_sha256, plane, max_tilt)
        hit = cache.get(key)
        if hit is None:
            self.assertTrue(cache.put(key, planes.slice_mesh(mesh, plane, max_tilt_deg=max_tilt)))
            hit = cache.get(key)
        self.assert_same_result(hit, fresh)
        return key, fresh

    def assert_sequences_equal(self, actual, expected):
        self.assertEqual(len(actual.layers), len(expected.layers))
        for a, e in zip(actual.layers, expected.layers):
            self.assertEqual((a.layer_id, a.z_level_mm, a.plane_origin, a.plane_normal),
                             (e.layer_id, e.z_level_mm, e.plane_origin, e.plane_normal))
            self.assertEqual(a.contour_area_mm2, e.contour_area_mm2)
            self.assertEqual(a.geometric_status, e.geometric_status)
            self.assertEqual(a.warning_flags, e.warning_flags)
            self.assert_same_result(a.slice_result, e.slice_result)
        self.assertEqual([p.to_json() for p in actual.pairs], [p.to_json() for p in expected.pairs])
        self.assertEqual(actual.nonadjacent_violations, expected.nonadjacent_violations)
        self.assertEqual(actual.status(), expected.status())


class KeyIdentityTests(Assertions, unittest.TestCase):
    def setUp(self):
        self.box = box_mesh()
        self.lp = l_prism()
        self.sha = self.box.representation_sha256

    def plane(self, direction=1, tilt=0.0, z=5.0, mesh=None, pivot=None):
        mesh = mesh or self.box
        return planes.ReferencePlane.make(direction, tilt, z,
                                          mesh.pivot_xy if pivot is None else pivot)

    def sequence(self, mesh, cache=None, max_tilt=30.0, **kwargs):
        params = layers.SequenceParams(**{'max_layers': 1, **kwargs})
        return layers.generate_sequence(mesh, 'label', params, max_tilt_deg=max_tilt,
                                        cache=cache)

    # 1
    def test_identical_input_gives_the_same_key_and_an_exact_hit(self):
        plane = self.plane(3, 15.0, 4.0)
        first = layers.SliceCache.key(self.sha, plane, 30.0)
        again = layers.SliceCache.key(self.sha, self.plane(3, 15.0, 4.0), 30.0)
        self.assertEqual(first, again)
        self.assertRegex(first.digest, r'^slk-[0-9a-f]{64}$')
        self.assertEqual(first.schema, layers.SLICE_CACHE_SCHEMA)
        cache = layers.SliceCache()
        params = dict(mode=layers.S1_FIXED_TILT, direction_index=3, tilt_deg=15.0,
                      step_mm=1.0, max_layers=0)
        miss = self.sequence(self.box, cache, **params)
        hit = self.sequence(self.box, cache, **params)
        self.assertEqual((miss.cache_hits, hit.slice_calls), (0, 0))
        self.assertEqual(hit.cache_hits, len(hit.layers))
        self.assertGreater(len(hit.layers), 5)
        self.assert_sequences_equal(hit, self.sequence(self.box, None, **params))

    # 2
    def test_one_ulp_plane_shift_gets_its_own_section(self):
        z0, z1 = 5.0, float(np.nextafter(5.0, 6.0))
        p0, p1 = self.plane(z=z0), self.plane(z=z1)
        self.assertEqual(legacy_key('m', 1, 0.0, z0, 30.0), legacy_key('m', 1, 0.0, z1, 30.0))
        k0, fresh0 = self.assert_cache_roundtrip(self.box, p0)
        k1, fresh1 = self.assert_cache_roundtrip(self.box, p1)
        self.assertNotEqual(k0, k1)
        self.assertNotEqual(k0.digest, k1.digest)
        self.assertNotEqual(fresh0.contours[0].points.tobytes(),
                            fresh1.contours[0].points.tobytes())
        cache = layers.SliceCache()
        self.sequence(self.box, cache, step_mm=z0)
        shifted = self.sequence(self.box, cache, step_mm=z1)
        self.assertEqual(shifted.cache_hits, 0)
        self.assertEqual(shifted.layers[0].z_level_mm, z1)
        self.assert_sequences_equal(shifted, self.sequence(self.box, step_mm=z1))

    # 3
    def test_planes_equal_to_nine_decimals_keep_their_topology(self):
        below, above = 5.0 - 3e-10, 5.0 + 1e-10
        sha = self.lp.representation_sha256
        self.assertEqual(legacy_key(sha, 1, 0.0, below, 30.0),
                         legacy_key(sha, 1, 0.0, above, 30.0))
        k_below, r_below = self.assert_cache_roundtrip(self.lp, self.plane(z=below, mesh=self.lp))
        k_above, r_above = self.assert_cache_roundtrip(self.lp, self.plane(z=above, mesh=self.lp))
        self.assertNotEqual(k_below, k_above)
        self.assertEqual((net_area(r_below), net_area(r_above)), (100.0, 50.0))
        cache = layers.SliceCache()
        self.sequence(self.lp, cache, step_mm=below)
        upper = self.sequence(self.lp, cache, step_mm=above)
        self.assertEqual(upper.cache_hits, 0)
        self.assertEqual(upper.layers[0].contour_area_mm2, 50.0)
        self.assert_sequences_equal(upper, self.sequence(self.lp, step_mm=above))

    # 4
    def test_minimal_normal_change(self):
        tilt = float(np.nextafter(15.0, 16.0))
        base, tilted = self.plane(3, 15.0, 4.0), self.plane(3, tilt, 4.0)
        self.assertNotEqual(base.normal, tilted.normal)
        self.assertEqual(legacy_key('m', 3, 15.0, 4.0, 30.0), legacy_key('m', 3, tilt, 4.0, 30.0))
        n = base.normal
        nudged = replace(base, normal=(n[0], n[1], float(np.nextafter(n[2], 2.0))))
        keys = [self.assert_cache_roundtrip(self.box, p)[0] for p in (base, tilted, nudged)]
        self.assertEqual(len({k.digest for k in keys}), 3)
        cache = layers.SliceCache()
        cache.put(keys[0], planes.slice_mesh(self.box, base))
        self.assertIsNone(cache.get(keys[2]))

    # 5
    def test_opposite_normal_is_a_different_section(self):
        base = self.plane(5, 20.0, 4.0)
        flipped = replace(base, normal=tuple(-x for x in base.normal))
        k0, r0 = self.assert_cache_roundtrip(self.box, base)
        k1, r1 = self.assert_cache_roundtrip(self.box, flipped)
        self.assertNotEqual(k0, k1)
        self.assertEqual(net_area(r0), net_area(r1))          # same point set …
        self.assertNotEqual(plane_hex(r0.plane), plane_hex(r1.plane))   # … other result
        cache = layers.SliceCache()
        cache.put(k0, r0)
        self.assertIsNone(cache.get(k1))

    # 6
    def test_same_plane_with_another_local_basis_or_origin(self):
        east, west = self.plane(1, 0.0, 4.0), self.plane(37, 0.0, 4.0)
        np.testing.assert_array_equal(east.normal, west.normal)   # same point set z = 4
        k_e, r_e = self.assert_cache_roundtrip(self.box, east)
        k_w, r_w = self.assert_cache_roundtrip(self.box, west)
        self.assertNotEqual(k_e, k_w)
        self.assertNotEqual(r_e.contours[0].points_2d.tobytes(),
                            r_w.contours[0].points_2d.tobytes())
        np.testing.assert_allclose(r_w.contours[0].points_2d, -r_e.contours[0].points_2d,
                                   atol=1e-12)                # u and v both reversed
        # Same direction, tilt and Z: the legacy key was identical for these planes.
        rotated = replace(east, u=tuple(-x for x in east.u), v=tuple(-x for x in east.v))
        moved = self.plane(1, 0.0, 4.0, pivot=(0.0, 0.0))
        for other in (rotated, moved):
            k_o, r_o = self.assert_cache_roundtrip(self.box, other)
            self.assertNotEqual(k_o, k_e)
            self.assertNotEqual(r_o.contours[0].points_2d.tobytes(),
                                r_e.contours[0].points_2d.tobytes())

    # 7
    def test_slicing_tolerance_is_part_of_the_key(self):
        sha = self.lp.representation_sha256
        plane = self.plane(z=5.0 + 1e-7, mesh=self.lp)
        default_key = layers.SliceCache.key(sha, plane, 30.0)
        default = planes.slice_mesh(self.lp, plane)
        cache = layers.SliceCache()
        cache.put(default_key, default)
        with patch.object(planes, '_REL_TOL', 1e-6):
            loose_key = layers.SliceCache.key(sha, plane, 30.0)
            self.assertNotEqual(default_key, loose_key)
            self.assertIsNone(cache.get(loose_key))
            loose = planes.slice_mesh(self.lp, plane)
            self.assertNotEqual(default.touching_vertices, loose.touching_vertices)
            self.assertNotEqual(list(default.warnings), list(loose.warnings))
            self.assertTrue(cache.put(loose_key, loose))
            self.assert_same_result(cache.get(loose_key), planes.slice_mesh(self.lp, plane))
        self.assert_same_result(cache.get(default_key), default)

    # 8
    def test_model_identity_is_content_not_label(self):
        # Same vertices and triangles in another order: equal shape, other representation.
        other = planes.MeshData(self.box.vertices, self.box.faces[::-1])
        plane = self.plane(z=4.0)
        self.assertNotEqual(other.representation_sha256, self.sha)
        k_box, _ = self.assert_cache_roundtrip(self.box, plane)
        k_other, _ = self.assert_cache_roundtrip(other, plane)
        self.assertNotEqual(k_box, k_other)
        cache = layers.SliceCache()
        params = dict(step_mm=2.0, max_layers=0)
        first = layers.generate_sequence(self.box, 'name-a', layers.SequenceParams(**params),
                                         cache=cache)
        renamed = layers.generate_sequence(self.box, 'name-b', layers.SequenceParams(**params),
                                           cache=cache)
        foreign = layers.generate_sequence(other, 'name-a', layers.SequenceParams(**params),
                                           cache=cache)
        self.assertEqual(renamed.cache_hits, len(renamed.layers))
        self.assertEqual(foreign.cache_hits, 0)
        self.assert_sequences_equal(renamed, first)
        self.assert_sequences_equal(
            foreign, layers.generate_sequence(other, 'x', layers.SequenceParams(**params)))

    # 9
    def test_same_model_other_calculation_context(self):
        plane = self.plane(2, 25.0, 4.0)
        k30, r30 = self.assert_cache_roundtrip(self.box, plane, 30.0)
        k20, r20 = self.assert_cache_roundtrip(self.box, plane, 20.0)
        self.assertNotEqual(k30, k20)
        self.assertEqual((r30.usable, r20.usable), (True, False))
        cache = layers.SliceCache()
        params = dict(mode=layers.S1_FIXED_TILT, direction_index=2, tilt_deg=25.0,
                      step_mm=2.0, max_layers=0)
        wide = self.sequence(self.box, cache, 30.0, **params)
        narrow = self.sequence(self.box, cache, 20.0, **params)
        self.assertEqual(narrow.cache_hits, 0)
        self.assertTrue(all(l.slice_result.usable for l in wide.layers))
        self.assertFalse(any(l.slice_result.usable for l in narrow.layers))
        self.assert_sequences_equal(narrow, self.sequence(self.box, None, 20.0, **params))
        # A different step that reaches the same planes is the same calculation.
        fine = self.sequence(self.box, cache, 30.0, **{**params, 'step_mm': 1.0})
        self.assertGreater(fine.cache_hits, 0)
        self.assert_sequences_equal(fine, self.sequence(self.box, None, 30.0,
                                                        **{**params, 'step_mm': 1.0}))

    # 10
    def test_nan_and_infinite_inputs_have_no_cache_identity(self):
        plane = self.plane(z=4.0)
        bad = [(self.sha, plane, math.nan), (self.sha, plane, math.inf),
               (self.sha, replace(plane, z_level_mm=math.nan), 30.0),
               (self.sha, replace(plane, origin=(math.inf, 0.0, 4.0)), 30.0),
               (self.sha, replace(plane, normal=(0.0, math.nan, 1.0)), 30.0),
               (self.sha, replace(plane, tilt_deg=-math.inf), 30.0),
               (self.sha, replace(plane, direction_index=True), 30.0),
               (self.sha, replace(plane, z_level_mm=np.longdouble(4) + np.longdouble(2) ** -60),
                30.0),
               ('mdl-' + self.sha, plane, 30.0), (self.sha, ('not', 'a plane'), 30.0)]
        for args in bad:
            with self.subTest(args=repr(args)[:60]):
                with self.assertRaises(layers.UncacheableSliceInput):
                    layers.SliceCache.key(*args)
        cache = layers.SliceCache()
        with self.assertRaises(TypeError):
            cache.put(('legacy', 1, 0.0, 4.0, 30.0), planes.slice_mesh(self.box, plane))
        # A direct NaN max tilt is still computable without a cache (unchanged) …
        self.assertFalse(planes.slice_mesh(self.box, plane, max_tilt_deg=math.nan).usable)
        # … and a sequence refuses it with or without a cache (TASK-MATH-03 id),
        # before anything is stored.
        for use in (None, cache):
            with self.assertRaises(ValueError):
                self.sequence(self.box, use, math.nan, step_mm=2.0)
            with self.assertRaises(ValueError):
                self.sequence(self.box, use, math.inf, step_mm=2.0)
        self.assertEqual((len(cache), cache.hits), (0, 0))

    def test_signed_zero_is_kept_because_it_is_returned(self):
        positive, negative = self.plane(z=0.0), self.plane(z=-0.0)
        k_pos, r_pos = self.assert_cache_roundtrip(self.box, positive)
        k_neg, r_neg = self.assert_cache_roundtrip(self.box, negative)
        self.assertNotEqual(k_pos, k_neg)
        self.assertEqual(math.copysign(1.0, r_neg.plane.z_level_mm), -1.0)
        self.assertEqual(math.copysign(1.0, r_pos.plane.z_level_mm), 1.0)
        self.assertEqual(net_area(r_pos), net_area(r_neg))

    # 11
    def test_large_absolute_coordinates(self):
        offset = np.array([1e6, -1e6, 1e6])
        far = l_prism(offset=offset)
        below, above = 1e6 + 5.0 - 3e-10, 1e6 + 5.0 + 1e-10
        self.assertNotEqual(below, above)
        self.assertEqual(round(below, 9), round(above, 9))
        pivot = far.pivot_xy
        r = {}
        for z in (below, above, float(np.nextafter(above, 2e6))):
            key, r[z] = self.assert_cache_roundtrip(far, self.plane(z=z, mesh=far, pivot=pivot))
        self.assertEqual((net_area(r[below]), net_area(r[above])), (100.0, 50.0))
        cache = layers.SliceCache()
        for z in (below, above):
            cache.put(cache.key(far.representation_sha256, self.plane(z=z, mesh=far), 30.0),
                      r[z])
        self.assertEqual(len(cache), 2)

    # 12
    def test_close_planes_touching_vertices_and_edges(self):
        cases = [(self.lp, 1, 0.0, z) for z in (
            float(np.nextafter(5.0, 0.0)), 5.0, float(np.nextafter(5.0, 6.0)), 5.0 - 3e-10,
            5.0 + 1e-10, 10.0, float(np.nextafter(10.0, 0.0)))]
        # Planes through the box edge (x = 10, z = 10) with a 45° wedge of tilts.
        cases += [(self.box, 1, t, 10.0) for t in (0.0, 45.0, float(np.nextafter(45.0, 0.0)))]
        cache = layers.SliceCache()
        fresh = {}
        for mesh, d, t, z in cases:
            plane = self.plane(d, t, z, mesh=mesh)
            key = cache.key(mesh.representation_sha256, plane, 30.0)
            self.assertNotIn(key.digest, fresh)
            fresh[key.digest] = (key, planes.slice_mesh(mesh, plane))
            cache.put(key, planes.slice_mesh(mesh, plane))
        self.assertEqual(len(cache), len(cases))
        statuses = set()
        for key, expected in fresh.values():
            self.assert_same_result(cache.get(key), expected)
            statuses.add((expected.status, expected.contour_count, net_area(expected)))
        self.assertGreaterEqual(len(statuses), 3)       # the near planes really differ
        at, after = (fresh[cache.key(self.lp.representation_sha256,
                                     self.plane(z=z, mesh=self.lp), 30.0).digest][1]
                     for z in (5.0, float(np.nextafter(5.0, 6.0))))
        self.assertEqual((net_area(at), net_area(after)), (100.0, 50.0))   # one ULP apart

    # 13
    def test_legacy_and_incompatible_entries_never_hit(self):
        plane = self.plane(z=4.0)
        key = layers.SliceCache.key(self.sha, plane, 30.0)
        good = planes.slice_mesh(self.box, plane)
        stale = planes.slice_mesh(self.box, self.plane(z=4.5))
        cache = layers.SliceCache()
        legacy = legacy_key('mdl-' + self.sha, 1, 0.0, 4.0, 30.0)
        cache._data[legacy] = stale                        # schema V1 tuple entry
        self.assertIsNone(cache.get(legacy))
        cache._data[key.digest] = stale                    # raw V1 value under a V2 digest
        self.assertIsNone(cache.get(key))
        self.assertNotIn(key.digest, cache._data)
        self.assertTrue(cache.put(key, good))
        entry = cache._data[key.digest]
        for broken in (replace(entry, schema='FIVEAXIS_SLICE_CACHE_V1'),
                       replace(entry, key=replace(key, schema='FIVEAXIS_SLICE_CACHE_V1')),
                       replace(entry, key=replace(key, algorithm='OLD')),
                       replace(entry, contours=())):
            cache._data[key.digest] = broken
            self.assertIsNone(cache.get(key))
        self.assertIsNone(cache.get(replace(key, schema='FIVEAXIS_SLICE_CACHE_V1')))
        self.assertEqual(cache.rejected, 5)
        with patch.object(planes, 'SLICE_ALGORITHM_VERSION', 'FIVEAXIS_REFERENCE_PLANE_SLICE_V0'):
            self.assertNotEqual(layers.SliceCache.key(self.sha, plane, 30.0), key)
        # The builder recomputes over such entries.
        cache = layers.SliceCache()
        seq = self.sequence(self.box, step_mm=4.0)
        cache._data[layers.SliceCache.key(self.sha, seq.layers[0].slice_result.plane,
                                          30.0).digest] = stale
        again = self.sequence(self.box, cache, step_mm=4.0)
        self.assertEqual((again.cache_hits, again.slice_calls), (0, 1))
        self.assert_sequences_equal(again, seq)

    # 14
    def test_stored_result_cannot_be_modified_by_a_caller(self):
        plane = self.plane(2, 10.0, 4.0)
        key = layers.SliceCache.key(self.sha, plane, 30.0)
        expected = planes.slice_mesh(self.box, plane)
        cache = layers.SliceCache()
        given = planes.slice_mesh(self.box, plane)
        cache.put(key, given)
        given.contours[0].points[:] = 99.0                 # the caller's own object
        given.contours.append(given.contours[0])
        given.warnings.append('x')
        first = cache.get(key)
        self.assert_same_result(first, expected)
        first.contours[0].points[0, 0] = -1.0
        first.contours[0].points_2d[:] = 0.0
        first.contours[0].nesting_depth = 7
        first.contours.clear()
        first.warnings.append('changed')
        first.status = 'CHANGED'
        self.assert_same_result(cache.get(key), expected)
        self.assertIsNot(cache.get(key), cache.get(key))
        entry = cache._data[key.digest]
        with self.assertRaises(FrozenInstanceError):
            entry.status = 'x'
        self.assertIsInstance(entry.contours, tuple)
        self.assertIsInstance(entry.contours[0][0][2], bytes)
        object.__setattr__(entry, 'warnings', ('tampered',))   # bypassing frozen
        self.assertIsNone(cache.get(key))
        self.assertEqual(cache.rejected, 1)
        # a result that does not belong to the key is refused
        other = planes.slice_mesh(self.box, self.plane(2, 10.0, 4.5))
        self.assertFalse(cache.put(key, other))
        self.assertFalse(cache.put(key, planes.slice_mesh(self.box, plane, max_tilt_deg=20.0)))
        self.assertEqual(cache.refused_puts, 2)

    # 15
    def test_key_is_deterministic_in_separate_processes(self):
        probe = (
            'import sys; sys.path.insert(0, sys.argv[1]);'
            'from core.mesh_io import load_stl;'
            'from core.slicing import reference_plane_slicing as p, '
            'reference_layer_sequence as l;'
            'm = p.prepare_mesh(load_stl(sys.argv[2]));'
            'print(l.SliceCache.key(m.representation_sha256, '
            'p.ReferencePlane.make(7, 12.5, 3.25, m.pivot_xy), 30.0).digest)')
        results = [subprocess.check_output(
            [sys.executable, '-B', '-c', probe, str(SOURCE), str(BOX_FILE)],
            env={**os.environ, 'PYTHONHASHSEED': seed}, text=True, timeout=60).strip()
            for seed in ('0', '4242')]
        mesh = planes.prepare_mesh(load_stl(BOX_FILE))
        local = layers.SliceCache.key(mesh.representation_sha256,
                                      planes.ReferencePlane.make(7, 12.5, 3.25, mesh.pivot_xy),
                                      30.0).digest
        self.assertEqual(results, [local, local])
        self.assertTrue(re.fullmatch(r'slk-[0-9a-f]{64}', local))

    # 16
    def test_cached_and_uncached_sequences_are_identical(self):
        cases = [
            (self.box, dict(mode=layers.S0_PLANAR_XY, step_mm=0.75)),
            (self.lp, dict(mode=layers.S1_FIXED_TILT, direction_index=10, tilt_deg=20.0,
                           step_mm=0.5)),
            (torus_mesh(), dict(mode=layers.S2_VARIABLE_TILT, direction_index=4, tilt_deg=12.0,
                                step_mm=0.5, s2_preset='ramp')),
            (torus_mesh(), dict(mode=layers.S2_VARIABLE_TILT, direction_index=1,
                                step_mm=0.7, s2_preset='crossing')),
        ]
        cache = layers.SliceCache()
        for mesh, params in cases:
            with self.subTest(mode=params['mode']):
                p = layers.SequenceParams(**params)
                plain = layers.generate_sequence(mesh, 'x', p)
                miss = layers.generate_sequence(mesh, 'x', p, cache=cache)
                hit = layers.generate_sequence(mesh, 'x', p, cache=cache)
                self.assertEqual(hit.cache_hits, len(hit.layers))
                self.assertEqual(hit.slice_calls, 0)
                self.assert_sequences_equal(miss, plain)
                self.assert_sequences_equal(hit, plain)
                strip = ('generation_s', 'validation_s', 'slice_calls', 'cache_hits')
                self.assertEqual({k: v for k, v in hit.to_json().items() if k not in strip},
                                 {k: v for k, v in plain.to_json().items() if k not in strip})
        self.assertEqual(cache.rejected + cache.refused_puts + cache.uncacheable, 0)

    def test_lru_bound_and_eviction_are_kept(self):
        cache = layers.SliceCache(max_entries=3)
        keys = []
        for z in (1.0, 2.0, 3.0, 4.0):
            plane = self.plane(z=z)
            keys.append(cache.key(self.sha, plane, 30.0))
            cache.put(keys[-1], planes.slice_mesh(self.box, plane))
            if z == 3.0:
                self.assertIsNotNone(cache.get(keys[0]))      # 1.0 becomes most recent
        self.assertEqual(len(cache), 3)
        self.assertIsNone(cache.get(keys[1]))                 # 2.0 was least recent
        self.assertIsNotNone(cache.get(keys[0]))
        self.assertGreater(cache.approx_bytes(), 0)
        cache.clear()
        self.assertEqual((len(cache), cache.approx_bytes()), (0, 0))


class ActiveSliceCacheIdentityTests(unittest.TestCase):
    def test_active_slice_cache_identity(self):
        # Several pipeline modules import another core during discovery.
        result = subprocess.run(
            [sys.executable, '-E', '-B', __file__, '-v'],
            cwd=SOURCE, capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


def load_tests(loader, _tests, _pattern):
    if __name__ != '__main__':
        return loader.loadTestsFromTestCase(ActiveSliceCacheIdentityTests)
    return loader.loadTestsFromTestCase(KeyIdentityTests)


if __name__ == '__main__':
    unittest.main()
