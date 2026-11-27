"""Model fingerprint and PATH-BRIDGE regressions for the active release."""

from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import trimesh


ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
BOX_FILE = ROOT / 'tests' / 'fixtures' / 'automatic_follow_cube.stl'
ARCHIVED_TRAVEL = (ROOT / 'headless_results' / 'evolve_02b' / 'c69fab729cff2435e904'
                   / 'ev2b-195ececa6f1c43a3' / 'best_plan.json')
ARCHIVED_DEPOSITION = (
    ROOT / 'headless_results' / 'path_bridge_01b' / 'c69fab729cff2435e904'
    / 'pb01b-eff8fd4283f20d34' / 'DEPOSITION_PATH_IR.json')

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    from core import mesh_identity as identity
    from core.learning import evolve_layer_travel as travel
    from core.machine import motion_5d
    from core.mesh_io import load_stl
    from core.slicing import deposition_path as path
    from core.slicing import deposition_process as process
    from core.slicing import reference_layer_sequence as layers
    from core.slicing import reference_plane_slicing as planes


def box():
    return trimesh.creation.box((10.0, 10.0, 2.0))


def move_corner(mesh, *, tiny=False):
    changed = mesh.copy()
    index = np.flatnonzero(np.all(changed.vertices == [-5.0, -5.0, -1.0], axis=1)).item()
    changed.vertices[index, 0] = np.nextafter(-5.0, 0.0) if tiny else -4.0
    return changed


def hollow_box(offset=0.0):
    cavity = trimesh.creation.box((2.0, 2.0, 0.5))
    cavity.invert()
    cavity.apply_translation((offset, 0.0, 0.0))
    return trimesh.util.concatenate([box(), cavity])


def fingerprints(mesh):
    return identity.representation_sha256(mesh), identity.geometry_sha256(mesh)


class FingerprintTests(unittest.TestCase):
    def assert_different(self, first, second):
        first_representation, first_geometry = fingerprints(first)
        second_representation, second_geometry = fingerprints(second)
        self.assertNotEqual(first_representation, second_representation)
        self.assertNotEqual(first_geometry, second_geometry)

    def test_same_stl_loads_repeatedly_with_the_same_identity(self):
        one = planes.prepare_mesh(load_stl(BOX_FILE))
        two = planes.prepare_mesh(load_stl(BOX_FILE))
        self.assertEqual(fingerprints(one), fingerprints(two))
        self.assertEqual(one.representation_sha256, fingerprints(one)[0])
        for digest in fingerprints(one):
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
        self.assertEqual(identity.file_sha256(BOX_FILE),
                         hashlib.sha256(BOX_FILE.read_bytes()).hexdigest())

    def test_same_extents_with_convex_and_box_geometry(self):
        vertices = ((5, 0, 0), (0, 5, 0), (-5, 0, 0), (0, -5, 0),
                    (0, 0, 1), (0, 0, -1))
        faces = ((0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4),
                 (1, 0, 5), (2, 1, 5), (3, 2, 5), (0, 3, 5))
        before = planes.prepare_mesh(box())
        after = planes.prepare_mesh(vertices=vertices, faces=faces)
        np.testing.assert_array_equal(before.bounds, after.bounds)
        self.assert_different(before, after)

    def test_cavity_and_solid_have_different_identity_at_same_aabb(self):
        solid, cavity = map(planes.prepare_mesh, (box(), hollow_box()))
        np.testing.assert_array_equal(solid.bounds, cavity.bounds)
        self.assert_different(solid, cavity)

    def test_one_ulp_vertex_change_is_not_rounded_away(self):
        before_mesh = box()
        after_mesh = move_corner(before_mesh, tiny=True)
        before, after = map(planes.prepare_mesh, (before_mesh, after_mesh))
        np.testing.assert_array_equal(before.bounds, after.bounds)
        self.assertEqual(np.count_nonzero(before_mesh.vertices != after_mesh.vertices), 1)
        self.assert_different(before, after)

    def test_internal_geometry_moves_without_changing_aabb(self):
        before = planes.prepare_mesh(hollow_box())
        after = planes.prepare_mesh(hollow_box(0.25))
        np.testing.assert_array_equal(before.bounds, after.bounds)
        self.assertEqual(before.faces.shape, after.faces.shape)
        self.assert_different(before, after)

    def test_deleting_one_face_changes_both_fingerprints(self):
        mesh = box()
        before = planes.prepare_mesh(mesh)
        after = planes.prepare_mesh(vertices=mesh.vertices, faces=mesh.faces[:-1])
        self.assert_different(before, after)

    def test_duplicated_face_multiplicity_changes_both_fingerprints(self):
        mesh = box()
        before = planes.prepare_mesh(mesh)
        faces = np.concatenate((mesh.faces, mesh.faces[:1]))
        after = planes.prepare_mesh(vertices=mesh.vertices, faces=faces)
        self.assertEqual(len(after.faces), len(before.faces) + 1)
        self.assert_different(before, after)

    def test_one_face_orientation_changes_both_fingerprints(self):
        mesh = box()
        before = planes.prepare_mesh(mesh)
        faces = mesh.faces.copy()
        faces[0] = faces[0, ::-1]
        after = planes.prepare_mesh(vertices=mesh.vertices, faces=faces)
        self.assert_different(before, after)

    def test_face_order_affects_representation_but_preserves_geometry(self):
        mesh = box()
        before = planes.prepare_mesh(mesh)
        after = planes.prepare_mesh(vertices=mesh.vertices, faces=mesh.faces[::-1])
        rep_before, geometry_before = fingerprints(before)
        rep_after, geometry_after = fingerprints(after)
        self.assertNotEqual(rep_before, rep_after)
        self.assertEqual(geometry_before, geometry_after)

    def test_stl_rename_preserves_bytes_and_model_content(self):
        with tempfile.TemporaryDirectory() as directory:
            renamed = Path(directory) / 'different model name.stl'
            renamed.write_bytes(BOX_FILE.read_bytes())
            original_mesh = planes.prepare_mesh(load_stl(BOX_FILE))
            renamed_mesh = planes.prepare_mesh(load_stl(renamed))
            self.assertEqual(identity.file_sha256(BOX_FILE), identity.file_sha256(renamed))
            self.assertEqual(fingerprints(original_mesh), fingerprints(renamed_mesh))

    def test_ascii_and_binary_files_differ_with_identical_geometry(self):
        mesh = trimesh.creation.box((4.0, 6.0, 2.0))
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'binary.stl'
            ascii_stl = Path(directory) / 'ascii.stl'
            binary.write_bytes(mesh.export(file_type='stl'))
            text = mesh.export(file_type='stl_ascii')
            ascii_stl.write_text(text, encoding='ascii')
            one, two = (planes.prepare_mesh(load_stl(name)) for name in (binary, ascii_stl))
            self.assertNotEqual(identity.file_sha256(binary), identity.file_sha256(ascii_stl))
            self.assertEqual(identity.geometry_sha256(one), identity.geometry_sha256(two))

    def test_translation_changes_a_mesh_in_the_computation_frame(self):
        mesh = box()
        before = planes.prepare_mesh(mesh)
        mesh.apply_translation((1.0, -2.0, 0.5))
        self.assert_different(before, planes.prepare_mesh(mesh))

    def test_rotation_changes_an_asymmetric_mesh(self):
        mesh = trimesh.creation.box((4.0, 6.0, 2.0))
        before = planes.prepare_mesh(mesh)
        rotated = mesh.vertices[:, [1, 0, 2]] * [-1.0, 1.0, 1.0]
        self.assert_different(before, planes.prepare_mesh(vertices=rotated, faces=mesh.faces))

    def test_scaling_changes_mesh_identity(self):
        mesh = box()
        before = planes.prepare_mesh(mesh)
        mesh.apply_scale(2.0)
        self.assert_different(before, planes.prepare_mesh(mesh))

    def test_units_transform_and_parameters_participate_in_context(self):
        digest = identity.representation_sha256(planes.prepare_mesh(box()))
        transform = [[1, 0, 0, 2], [0, 1, 0, 0],
                     [0, 0, 1, 0], [0, 0, 0, 1]]
        contexts = {identity.context_sha256(digest),
                    identity.context_sha256(digest, unit='cm'),
                    identity.context_sha256(digest, transform=transform),
                    identity.context_sha256(digest, parameters={'step_mm': 0.2})}
        self.assertEqual(len(contexts), 4)
        self.assertEqual(identity.context_sha256(digest, parameters={'z': 2, 'x': 1}),
                         identity.context_sha256(digest, parameters={'x': 1, 'z': 2}))
        self.assertEqual(identity.representation_sha256(planes.prepare_mesh(box())), digest)

    def test_nonfinite_coordinates_are_rejected(self):
        mesh = box()
        for value in (float('nan'), float('inf'), -float('inf')):
            with self.subTest(value=value):
                vertices = np.array(mesh.vertices)
                vertices[0, 1] = value
                bad = SimpleNamespace(vertices=vertices, faces=mesh.faces)
                for hasher in (identity.representation_sha256, identity.geometry_sha256):
                    with self.assertRaises(ValueError):
                        hasher(bad)

    def test_fingerprints_are_stable_in_separate_python_processes(self):
        probe = """\
import sys
sys.path.insert(0, sys.argv[1])
from core import mesh_identity as identity
from core.mesh_io import load_stl
from core.slicing.reference_plane_slicing import prepare_mesh
mesh = prepare_mesh(load_stl(sys.argv[2]))
print(identity.representation_sha256(mesh), identity.geometry_sha256(mesh))
"""
        results = [subprocess.check_output(
            [sys.executable, '-B', '-c', probe, str(SOURCE), str(BOX_FILE)],
            env={**os.environ, 'PYTHONHASHSEED': seed}, text=True, timeout=30).strip()
            for seed in ('0', '12345')]
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0].split(), list(fingerprints(
            planes.prepare_mesh(load_stl(BOX_FILE)))))

    def test_native_and_foreign_dtype_byte_order_and_layout(self):
        mesh = box()
        base = SimpleNamespace(vertices=np.array(mesh.vertices, dtype='<f8'),
                               faces=np.array(mesh.faces, dtype='<i8'))
        expected = fingerprints(base)
        for vertex_type, face_type in (('>f8', '>i8'), ('<f4', '<i4'), ('>f4', '>i4')):
            with self.subTest(vertex_type=vertex_type, face_type=face_type):
                foreign = SimpleNamespace(
                    vertices=np.array(mesh.vertices, dtype=vertex_type, order='F'),
                    faces=np.array(mesh.faces, dtype=face_type, order='F'))
                self.assertEqual(fingerprints(foreign), expected)

    def test_prepared_mesh_cannot_reuse_identity_for_mutated_geometry(self):
        mesh = box()
        vertices, faces = np.array(mesh.vertices), np.array(mesh.faces)
        prepared = planes.prepare_mesh(vertices=vertices, faces=faces)
        preserved = prepared.vertices.copy()
        expected_hash = prepared.representation_sha256
        vertices[0, 0] += 0.25
        faces[0] = faces[0, ::-1]
        np.testing.assert_array_equal(prepared.vertices, preserved)
        self.assertEqual(prepared.representation_sha256, expected_hash)
        with self.assertRaises(ValueError):
            prepared.vertices[0, 0] += 0.25
        with self.assertRaises(ValueError):
            prepared.faces.setflags(write=True)


class SequenceIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = motion_5d.engine_for('config-v1.2')
        cls.process_params = process.ProcessParams(0.4, 0.42, 0.2, 1.75, 0.05)
        cls.sequence_params = layers.SequenceParams(
            mode=layers.S0_PLANAR_XY, step_mm=0.2, max_layers=2)

    def sequence(self, mesh, name='shared-label', *, cache=None):
        return layers.generate_sequence(mesh, name, self.sequence_params, cache=cache)

    def plan(self, sequence, mesh, **kwargs):
        return path.build_deposition_path(
            sequence, travel.ModelPlacement.from_mesh(mesh),
            self.process_params, self.engine, mesh_data=mesh, layer_indices=(0,), **kwargs)

    def evaluate(self, plan, sequence):
        surface = path.build_plate_support(self.engine)
        context = path.GeometryContext(self.engine, ((sequence.layers[0].layer_id, surface),))
        return path.evaluate_deposition_path(plan, context)

    def assert_status(self, error, status):
        self.assertIsInstance(error, identity.ModelIdentityError)
        self.assertEqual(error.status, status)
        self.assertTrue(error.diagnostics)

    def test_layer_cache_separates_content_and_ignores_presentation_label(self):
        original = box()
        first, second = map(planes.prepare_mesh, (original, move_corner(original)))
        np.testing.assert_array_equal(first.bounds, second.bounds)
        cache = layers.SliceCache()
        first_seq = self.sequence(first, cache=cache)
        second_seq = self.sequence(second, cache=cache)
        isolated = self.sequence(second, 'fresh-label')
        repeated = self.sequence(second, 'renamed-label', cache=cache)
        self.assertEqual(first_seq.mesh_sha256, identity.representation_sha256(first))
        self.assertEqual(first_seq.mesh_fingerprint_version, identity.REPRESENTATION_VERSION)
        self.assertEqual(first_seq.model_id, 'mdl-' + first_seq.mesh_sha256)
        self.assertRegex(first_seq.sequence_id, r'^seq-[0-9a-f]{64}$')
        self.assertNotEqual(first_seq.sequence_id, second_seq.sequence_id)
        self.assertEqual(second_seq.sequence_id, isolated.sequence_id)
        self.assertEqual(second_seq.sequence_id, repeated.sequence_id)
        self.assertEqual(second_seq.cache_hits, 0)
        self.assertEqual(repeated.cache_hits, len(repeated.layers))
        np.testing.assert_array_equal(
            second_seq.layers[0].slice_result.contours[0].points,
            isolated.layers[0].slice_result.contours[0].points)

    def test_an_immutable_mesh_is_fingerprinted_once_for_multiple_layers(self):
        mesh = planes.prepare_mesh(box())
        params = replace(self.sequence_params, step_mm=0.1, max_layers=10)
        with patch.object(identity, '_mesh_sha256', wraps=identity._mesh_sha256) as hash_mesh:
            sequence = layers.generate_sequence(mesh, 'first label', params)
            repeated = layers.generate_sequence(mesh, 'second label', params)
        self.assertEqual(len(sequence.layers), 10)
        self.assertEqual(sequence.sequence_id, repeated.sequence_id)
        self.assertEqual(hash_mesh.call_count, 1)

    def test_cache_recomputes_a_foreign_slice_under_a_current_key(self):
        original = box()
        first, second = map(planes.prepare_mesh, (original, move_corner(original)))
        current, foreign = self.sequence(first), self.sequence(second)
        expected = current.layers[0]
        cache = layers.SliceCache()
        key = cache.key(current.mesh_sha256, expected.slice_result.plane, current.max_tilt_deg)
        # TASK-MATH-04: a result of another mesh is refused under this exact key.
        self.assertFalse(cache.put(key, foreign.layers[0].slice_result))
        recomputed = self.sequence(first, cache=cache)
        self.assertEqual(recomputed.cache_hits, 0)
        self.assertEqual(recomputed.slice_calls, len(recomputed.layers))
        self.assertEqual(cache.get(key).mesh_sha256, current.mesh_sha256)
        np.testing.assert_array_equal(recomputed.layers[0].slice_result.contours[0].points,
                                      expected.slice_result.contours[0].points)

    def test_missing_sequence_fingerprint_is_unverifiable(self):
        mesh = planes.prepare_mesh(box())
        sequence = replace(self.sequence(mesh), mesh_sha256=None)
        with self.assertRaises(identity.ModelIdentityError) as raised:
            self.plan(sequence, mesh)
        self.assert_status(raised.exception, 'LEGACY_UNVERIFIABLE')

    def test_path_bridge_refuses_different_mesh_at_identical_aabb(self):
        original = box()
        first, second = map(planes.prepare_mesh, (original, move_corner(original)))
        np.testing.assert_array_equal(first.bounds, second.bounds)
        sequence = self.sequence(first)
        with self.assertRaises(identity.ModelIdentityError) as raised:
            self.plan(sequence, second)
        self.assert_status(raised.exception, 'MODEL_FINGERPRINT_MISMATCH')
        self.assertEqual(raised.exception.expected, sequence.mesh_sha256)
        self.assertEqual(raised.exception.actual, identity.representation_sha256(second))

    def test_path_bridge_refuses_forged_sequence_context(self):
        mesh = planes.prepare_mesh(box())
        sequence = self.sequence(mesh)
        wrong_context = replace(sequence, params=replace(sequence.params, step_mm=0.3))
        with self.assertRaises(identity.ModelIdentityError) as raised:
            self.plan(wrong_context, mesh)
        self.assert_status(raised.exception, 'MODEL_CONTEXT_MISMATCH')
        self.assertNotEqual(raised.exception.expected, raised.exception.actual)

    def test_path_bridge_rejects_a_foreign_slice_in_a_matching_sequence(self):
        first, second = map(planes.prepare_mesh, (hollow_box(), hollow_box(0.25)))
        seq_one, seq_two = self.sequence(first), self.sequence(second)
        transplanted = replace(seq_one.layers[0], slice_result=seq_two.layers[0].slice_result)
        mixed = replace(seq_one, layers=[transplanted, *seq_one.layers[1:]])
        with self.assertRaises(identity.ModelIdentityError) as raised:
            self.plan(mixed, first)
        self.assert_status(raised.exception, 'MODEL_FINGERPRINT_MISMATCH')
        self.assertEqual(raised.exception.expected, seq_one.mesh_sha256)
        self.assertEqual(raised.exception.actual, seq_two.mesh_sha256)

    def test_distinct_model_cannot_reuse_evidence_with_unchanged_selected_contour(self):
        first, second = map(planes.prepare_mesh, (hollow_box(), hollow_box(0.25)))
        seq_one, seq_two = self.sequence(first), self.sequence(second)
        np.testing.assert_array_equal(first.bounds, second.bounds)
        np.testing.assert_array_equal(
            seq_one.layers[0].slice_result.contours[0].points,
            seq_two.layers[0].slice_result.contours[0].points)
        first_record = self.evaluate(self.plan(seq_one, first), seq_one).to_json()
        second_record = self.evaluate(self.plan(seq_two, second), seq_two).to_json()
        self.assertTrue(any(op['op'] == 'EXTRUDE' for op in first_record['operations']))
        path.validate_deposition_record(first_record, first_record['identity'])
        with self.assertRaises(identity.ModelIdentityError) as raised:
            path.validate_deposition_record(first_record, second_record['identity'])
        self.assertIn(raised.exception.status,
                      ('MODEL_FINGERPRINT_MISMATCH', 'MODEL_CONTEXT_MISMATCH'))
        self.assertNotEqual(raised.exception.expected, raised.exception.actual)

    def test_archived_travel_record_remains_readable_but_cannot_bind_to_new_model(self):
        archive = json.loads(ARCHIVED_TRAVEL.read_text(encoding='utf-8'))
        prior = archive['plans']['sphere_S0']['path_ir']
        self.assertFalse(travel.check_path_ir(prior))
        mesh = planes.prepare_mesh(box())
        with self.assertRaises(identity.ModelIdentityError) as raised:
            self.plan(self.sequence(mesh), mesh, reference_pathir=prior)
        self.assert_status(raised.exception, 'LEGACY_UNVERIFIABLE')

    def test_archived_deposition_record_requires_explicit_historical_read(self):
        prior = json.loads(ARCHIVED_DEPOSITION.read_text(encoding='utf-8'))
        path.validate_deposition_record(prior, prior['identity'], require_current=False)
        mesh = planes.prepare_mesh(box())
        plan = self.plan(self.sequence(mesh), mesh)
        with self.assertRaises(identity.ModelIdentityError) as raised:
            path.validate_deposition_record(prior, plan.identity)
        self.assert_status(raised.exception, 'LEGACY_UNVERIFIABLE')


class ActiveModelIdentityTests(unittest.TestCase):
    def test_active_model_identity(self):
        # Several pipeline modules import the v2.0.11 core during discovery.
        result = subprocess.run(
            [sys.executable, '-E', '-B', __file__, '-v'],
            cwd=SOURCE, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


def load_tests(loader, _tests, _pattern):
    if __name__ != '__main__':
        return loader.loadTestsFromTestCase(ActiveModelIdentityTests)
    return unittest.TestSuite(loader.loadTestsFromTestCase(case)
                              for case in (FingerprintTests, SequenceIdentityTests))


if __name__ == '__main__':
    unittest.main()
