"""SLICE-TRIAL-01: the side a model is laid on (core.slicing.build_orientation).

Shapes whose best side is known by construction. Files and knowledge stores are temporary.
"""
import hashlib
import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import trimesh

from core import mesh_identity
from core.machine import machine_profiles as mp
from core.mesh_io import load_stl
from core.slicing import build_orientation as bo
from core.slicing import geometry_knowledge as gk
from core.slicing import perimeter_offset
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps

VOLUME = (400.0, 400.0, 280.0)


def box(size, at=(0, 0, 0)):
    """A box whose lowest corner is ``at``."""
    mesh = trimesh.creation.box(size)
    mesh.apply_translation(np.asarray(at, float) + np.asarray(size, float) / 2)
    return mesh


def join(*parts):
    return trimesh.util.concatenate(list(parts))


def table():
    """Four thin legs and a top: it stands on its legs, but lies better on its top."""
    legs = [box((4, 4, 20), (x, y, 0)) for x in (0, 46) for y in (0, 26)]
    return join(box((50, 30, 5), (0, 0, 20)), *legs)


def lever():
    """A long arm on top of a foot: its centre of mass is beside the foot."""
    return join(box((12, 12, 30)), box((90, 12, 8), (0, 0, 30)))


def any_rotation(seed):
    q = np.random.default_rng(seed).normal(size=4)
    w, x, y, z = q / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def turned(mesh, rotation):
    return trimesh.Trimesh(mesh.vertices @ np.asarray(rotation).T, mesh.faces, process=False)


class ChoiceTests(unittest.TestCase):
    def find(self, mesh, volume=VOLUME, **policy):
        return bo.find_orientation(mesh, volume, bo.OrientationPolicy(**policy))

    def reasons(self, found):
        return {r for c in found.record['candidates'] for r in c['reasons']}

    def test_largest_side_goes_down(self):
        found = self.find(box((10, 20, 40)))
        self.assertAlmostEqual(found.original['contact_mm2'], 200.0, places=6)
        self.assertAlmostEqual(found.selected['contact_mm2'], 800.0, places=6)
        self.assertAlmostEqual(found.selected['size_mm'][2], 10.0, places=9)
        self.assertEqual((found.changed, found.selected['source']), (True, bo.FLAT))
        self.assertAlmostEqual(found.selected['first_layer']['section_mm2'], 800.0, places=6)

    def test_good_model_stays_as_it_is(self):
        mesh = box((40, 20, 10))
        found = self.find(mesh)
        self.assertEqual((found.changed, found.selected), (False, found.original))
        after = found.oriented(mesh)
        np.testing.assert_array_equal(np.array(found.matrix)[:3, :3], np.eye(3))
        np.testing.assert_array_equal(after.bounds, [[-20, -10, 0], [20, 10, 10]])
        # Equal sides: nothing is turned for nothing.
        self.assertFalse(self.find(box((20, 20, 20))).changed)

    def test_rotation_is_not_limited_by_the_tilt_of_the_machine(self):
        found = self.find(table())
        self.assertAlmostEqual(found.original['contact_mm2'], 64.0, places=6)
        self.assertAlmostEqual(found.selected['contact_mm2'], 1500.0, places=6)
        self.assertAlmostEqual(found.selected['rotation_deg'], 180.0, places=6)
        profile = mp.load_active_profile(mp.CONFIG_V1_2)
        before = bo.build_volume(profile)
        profile.machine.bed.max_tilt = 3.0
        self.assertEqual(bo.build_volume(profile), before)
        # The sections of the turned model need no tilt either.
        md = rps.prepare_mesh(found.oriented(table()))
        sequence = rls.generate_sequence(md, '', rls.SequenceParams(step_mm=0.7))
        self.assertEqual(sequence.status(), rls.GEOMETRY_OK)
        self.assertEqual({layer.tilt_deg for layer in sequence.layers}, {0.0})

    def test_model_in_any_position_lies_on_the_same_side(self):
        for seed in range(6):
            with self.subTest(seed=seed):
                found = self.find(turned(table(), any_rotation(seed)))
                self.assertAlmostEqual(found.selected['contact_mm2'], 1500.0, places=4)
                self.assertAlmostEqual(found.selected['size_mm'][2], 25.0, places=4)
                self.assertTrue(found.changed)

    def test_holes_do_not_count(self):
        ring = trimesh.creation.annulus(5.0, 10.0, 4.0, sections=64)
        found = self.find(ring)
        area = 64 / 2 * math.sin(2 * math.pi / 64) * (10.0 ** 2 - 5.0 ** 2)
        self.assertAlmostEqual(found.selected['contact_mm2'], area, places=6)
        first = found.selected['first_layer']
        self.assertAlmostEqual(first['section_mm2'], area, places=6)
        self.assertEqual((first['islands'], first['holes']), (1, 1))

    def test_parts_above_the_bed_do_not_count(self):
        # The arm is flat and large, but 1 mm above the foot.
        found = self.find(join(box((10, 10, 30)), box((60, 10, 4), (10, 0, 1))))
        self.assertAlmostEqual(found.original['contact_mm2'], 100.0, places=6)
        region = [r for r in found.record['planar_regions'] if not r['outermost']]
        self.assertTrue(any(abs(r['area_mm2'] - 600) < 1e-6 and abs(r['protrusion_mm'] - 1) < 1e-6
                            for r in region), region)

    def test_unstable_side_is_refused(self):
        found = self.find(lever())
        self.assertEqual(found.original['reasons'], [bo.UNSTABLE])
        self.assertLess(found.original['stability']['margin_mm'], 0)
        self.assertEqual(found.record['status'], bo.SELECTED)
        self.assertGreater(found.selected['stability']['margin_mm'], 0)

    def test_centre_of_mass(self):
        found = self.find(box((10, 20, 40), (100, 0, 0)))
        np.testing.assert_allclose(found.record['centre_of_mass'], [105, 10, 20], atol=1e-9)
        self.assertEqual(found.record['centre_of_mass_source'], 'VOLUME')
        self.assertAlmostEqual(found.record['volume_mm3'], 8000.0, places=6)
        stability = found.original['stability']
        self.assertAlmostEqual(stability['margin_mm'], 5.0, places=6)
        self.assertAlmostEqual(stability['tip_angle_deg'], math.degrees(math.atan2(5, 20)))
        # Inside out, and without a lid.
        mesh = box((10, 20, 40))
        mesh.invert()
        self.assertAlmostEqual(self.find(mesh).selected['contact_mm2'], 800.0, places=6)
        top = box((10, 20, 40))
        top.update_faces(top.triangles_center[:, 2] < 39.9)
        self.assertEqual(self.find(top).record['centre_of_mass_source'], 'SURFACE')

    def test_build_volume(self):
        panel = box((300, 8, 100))
        found = self.find(panel, volume=(400, 400, 90))
        self.assertEqual(found.original['reasons'], [bo.OUT_OF_VOLUME])
        self.assertAlmostEqual(found.selected['size_mm'][2], 8.0, places=6)
        # Too long for the side of the bed, but not for its diagonal.
        bar = self.find(box((500, 20, 20)))
        self.assertEqual(bar.record['status'], bo.SELECTED)
        self.assertLessEqual(max(bar.selected['size_mm'][:2]), 400.0)
        self.assertNotEqual(bar.selected['yaw_deg'], 0)
        long = self.find(box((700, 20, 20)))
        self.assertEqual((long.record['status'], long.changed), (bo.NO_ELIGIBLE, False))
        self.assertEqual(self.reasons(long), {bo.OUT_OF_VOLUME})

    def test_smaller_side_is_tried_if_the_largest_ones_do_not_fit(self):
        lying, policy = box((300, 100, 80)), bo.OrientationPolicy(max_candidates=1)
        found = bo.find_orientation(lying, (120, 120, 350), policy)
        self.assertEqual(found.record['status'], bo.SELECTED)
        np.testing.assert_allclose(found.selected['size_mm'][2], 300, atol=1e-6)
        self.assertEqual([c['reasons'] for c in found.record['candidates']],
                         [[bo.OUT_OF_VOLUME], [bo.OUT_OF_VOLUME], []])
        self.assertEqual(bo.find_orientation(lying, (120, 120, 250), policy).record['status'],
                         bo.NO_ELIGIBLE)

    def test_volume_of_the_machine(self):
        self.assertEqual(bo.build_volume(mp.load_active_profile(mp.CONFIG_V1_2)),
                         (400.0, 400.0, 280.0))
        for volume in ((1, 2), (1, 2, 0), (1, 2, math.nan)):
            with self.assertRaises(ValueError):
                bo.find_orientation(box((1, 1, 1)), volume)

    def test_side_that_cannot_be_printed_is_not_chosen(self):
        # 60 fins of 0.2 mm: a large area, but no line of 0.4 mm fits on them.
        fins = [box((0.2, 40, 10), (k, 0, 0)) for k in range(60)]
        comb = join(box((59.2, 40, 6), (0, 0, 10)), *fins)
        found = self.find(comb)
        self.assertAlmostEqual(found.original['contact_mm2'], 60 * 8.0, places=6)
        self.assertEqual(found.original['first_layer']['coverage'], 0.0)
        self.assertEqual(found.original['reasons'], [bo.NO_FIRST_LAYER])
        self.assertAlmostEqual(found.selected['contact_mm2'], 59.2 * 40, places=4)

    def test_less_support_decides_between_equal_sides(self):
        # Two equal ends; the shelf is near the top end.
        found = self.find(join(box((20, 20, 60)), box((20, 20, 5), (20, 0, 50)),
                               box((20, 20, 5), (-20, 0, 50))), max_candidates=12,
                          equal_ratio=0.95, min_contact_mm2=10.0)
        ends = [c for c in found.record['candidates'] if abs(abs(c['down'][2]) - 1) < 1e-9]
        up, over = (next(c for c in ends if c['down'][2] * s > 0) for s in (-1, 1))
        self.assertAlmostEqual(up['contact_mm2'], over['contact_mm2'], places=6)
        self.assertAlmostEqual(up['support']['volume_upper_mm3'], 2 * 400 * 50, places=4)
        self.assertAlmostEqual(over['support']['volume_upper_mm3'], 2 * 400 * 5, places=4)
        self.assertIs(bo._choose([up, over], bo.OrientationPolicy()), over)

    def test_huge_support_only_if_there_is_no_other_way(self):
        # A large thin plate on a small foot, upside down: the plate is the larger side.
        roof = join(box((100, 100, 2), (0, 0, 98)), box((30, 100, 2)),
                    box((2, 100, 96), (0, 0, 2)))
        found = self.find(roof)
        heavy = [c for c in found.record['candidates'] if not c['reasons']
                 and c['support']['share_of_box'] > 0.5]
        self.assertTrue(heavy)
        self.assertLessEqual(found.selected['support']['share_of_box'], 0.5)
        self.assertIs(bo._choose(heavy, bo.OrientationPolicy()), max(
            heavy, key=lambda c: c['usable_contact_mm2']))

    def test_model_without_a_flat_side(self):
        ball = trimesh.creation.icosphere(subdivisions=4, radius=10.0)
        found = self.find(ball)
        self.assertEqual((found.record['status'], found.changed), (bo.NO_ELIGIBLE, False))
        self.assertIn(bo.SMALL_CONTACT, self.reasons(found))
        np.testing.assert_array_equal(np.array(found.matrix)[:3, :3], np.eye(3))

    def test_the_same_twice(self):
        mesh = turned(table(), any_rotation(1))
        first, second = self.find(mesh), self.find(mesh)
        self.assertEqual(json.dumps(first.record), json.dumps(second.record))

    def test_settings(self):
        for bad in (dict(layer_height_mm=0), dict(line_width_mm=math.nan),
                    dict(support_angle_deg=90), dict(equal_ratio=0), dict(max_candidates=0)):
            with self.assertRaises(ValueError):
                bo.OrientationPolicy(**bad)
        self.assertNotEqual(bo.OrientationPolicy().sha256(),
                            bo.OrientationPolicy(line_width_mm=0.6).sha256())


class TransformTests(unittest.TestCase):
    def test_rotation_puts_the_direction_down(self):
        for d in ([0, 0, -1], [0, 0, 1], [1, 0, 0], [0, -1, 0], [1, 2, 3], [1e-9, 0, -1],
                  [1e-9, 0, 1]):
            r = bo.rotation_to_bed(d)
            np.testing.assert_allclose(r @ (np.array(d) / np.linalg.norm(d)), [0, 0, -1],
                                       atol=2e-7)
            np.testing.assert_allclose(r @ r.T, np.eye(3), atol=1e-12)
            self.assertAlmostEqual(np.linalg.det(r), 1.0, places=12)
        np.testing.assert_array_equal(bo.rotation_to_bed([0, 0, -2]), np.eye(3))

    def test_turned_model_is_centred_on_the_bed_and_the_same_size(self):
        mesh = turned(table(), any_rotation(3))
        found = bo.find_orientation(mesh, VOLUME)
        before = mesh.vertices.copy(), mesh.faces.copy()
        for source in (mesh, rps.prepare_mesh(mesh)):
            after = found.oriented(source)
            low, high = np.asarray(after.bounds)
            np.testing.assert_allclose((low + high)[:2], 0, atol=1e-9)
            self.assertEqual(low[2], 0.0)
            np.testing.assert_allclose(high - low, found.selected['size_mm'], atol=1e-9)
        self.assertAlmostEqual(found.oriented(mesh).volume, mesh.volume, places=6)
        np.testing.assert_array_equal(mesh.vertices, before[0])
        np.testing.assert_array_equal(mesh.faces, before[1])
        contact = bo.find_orientation(found.oriented(mesh), VOLUME)
        self.assertAlmostEqual(contact.original['contact_mm2'], 1500.0, places=4)

    def test_file_is_not_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'asztal.stl'
            table().export(str(path))
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            mesh = load_stl(path)
            found = bo.find_orientation(mesh, VOLUME)
            found.oriented(mesh)
            self.assertTrue(found.changed)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
            self.assertEqual([p.name for p in Path(folder).iterdir()], ['asztal.stl'])


class FirstLayerTests(unittest.TestCase):
    def test_width_of_a_line(self):
        def strip(width, length=30.0):
            return np.array([[0, 0], [length, 0], [length, width], [0, width]], float)
        for width, share in ((0.2, 0.0), (0.3, 0.0), (0.5, 1.0), (3.0, 1.0)):
            for ring in (strip(width), strip(width)[:, ::-1]):
                self.assertAlmostEqual(bo._printable_share([ring], 0.4), share, delta=0.02)
        # A thin tail on a square is lost, the square is not.
        tail = np.array([[0, 0], [10, 0], [10, 4.9], [60, 4.9], [60, 5.1], [10, 5.1],
                         [10, 10], [0, 10]], float)
        self.assertAlmostEqual(bo._printable_share([tail], 0.4), 100 / 110, delta=0.01)

    def test_agrees_with_the_perimeter_kernel(self):
        """The lines of perimeter_offset and half a line around them cover the same area."""
        t = np.linspace(0, 2 * np.pi, 48, endpoint=False)
        ring = np.column_stack((np.cos(t), np.sin(t))) * (12 + 3 * np.cos(5 * t))[:, None]
        hole = np.column_stack((np.cos(t), np.sin(t))) * 4
        area = abs(rps._shoelace(ring)) - abs(rps._shoelace(hole))
        lines = perimeter_offset.offset_rings([ring, hole], 0.2, 1e-5)
        inner = sum(rps._shoelace(r[:-1]) for r in lines)
        length = sum(np.linalg.norm(np.diff(r, axis=0), axis=1).sum() for r in lines)
        self.assertAlmostEqual(bo._printable_share([ring, hole], 0.4),
                               (inner + 0.2 * length) / area, delta=0.01)

    def test_open_contours_are_no_first_layer(self):
        mesh = box((10, 20, 40))
        mesh.update_faces(np.abs(mesh.face_normals[:, 0]) < 0.5)
        found = bo.find_orientation(mesh, VOLUME)
        self.assertEqual(found.original['reasons'], [bo.OPEN_FIRST_LAYER])


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = gk.GeometryKnowledgeStore(Path(folder.name) / 'k.sqlite')
        self.addCleanup(self.store.close)
        self.mesh = lever()
        self.found = bo.find_orientation(self.mesh, VOLUME)

    def collect(self, found=None, mesh=None, ref='próba'):
        return bo.collect(self.store, found or self.found, mesh or self.mesh, source_ref=ref,
                          model='kar.stl', file_sha256='0' * 64)

    def test_candidates_reasons_and_transforms_are_stored(self):
        self.collect()
        rows = self.store.observations(bo.VERSION)
        record = self.found.record
        self.assertEqual(len(rows), len(record['candidates']))
        by_id = {r['evidence']['id']: r for r in rows}
        for c in record['candidates']:
            row = by_id[c['id']]
            self.assertEqual(row['outcome'], c['outcome'])
            for key in ('matrix', 'contact_mm2', 'reasons', 'first_layer', 'stability', 'support'):
                self.assertEqual(row['evidence'][key], c[key])
            self.assertEqual(row['original_geometry_sha256'],
                             mesh_identity.geometry_sha256(self.mesh))
        chosen = by_id[record['selected']]
        self.assertEqual(chosen['outcome'], bo.SELECTED)
        self.assertEqual(chosen['prepared_geometry_sha256'],
                         mesh_identity.geometry_sha256(self.found.oriented(self.mesh)))
        self.assertTrue(any(r['evidence']['reasons'] for r in rows))
        self.assertEqual(self.store.parameter_sets()[0]['parameters'], record['policy'])
        self.assertEqual(self.store.rules()[0]['catalogue'], bo.RULE)

    def test_the_same_is_stored_once(self):
        first = self.collect()
        again = self.collect()
        other = self.collect(ref='másik próba')
        self.assertEqual(first['observations_added'], first['observations'])
        self.assertEqual((again['observations_added'], other['observations_added']), (0, 0))
        self.assertEqual(self.store.counts()['collections'], 2)

    def test_refused_side_is_not_a_failure_of_the_model(self):
        self.collect()
        self.assertEqual({(s['stage'], s['result']) for s in self.store.stage_summary()},
                         {(gk.MODEL, gk.COMPUTED)})

    def test_model_that_nothing_fits(self):
        mesh = box((700, 20, 20))
        found = bo.find_orientation(mesh, VOLUME)
        self.collect(found, mesh)
        outcomes = {r['outcome'] for r in self.store.observations(bo.VERSION)}
        self.assertEqual(outcomes, {bo.NOT_ELIGIBLE, bo.NO_ELIGIBLE})

    def test_all_or_nothing(self):
        items = bo.observations(self.found, self.mesh)
        real, calls = self.store.add_observation, []

        def failing(**kwargs):
            calls.append(1)
            if len(calls) == len(items):
                raise OSError('megtelt')
            return real(**kwargs)
        self.store.add_observation = failing
        with self.assertRaises(OSError):
            self.collect()
        self.assertEqual(set(self.store.counts().values()), {0})


if __name__ == '__main__':
    unittest.main()
