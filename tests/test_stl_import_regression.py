"""Regression tests for binary/ASCII STL import and planar slicing."""
import struct
import tempfile
import unittest
import sys
from pathlib import Path

import numpy as np
import trimesh

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':               # fresh child: active source only
    sys.path.insert(0, str(SOURCE))
    from core.mesh_io import load_stl
    from core.slicer import generate_planar_segments


class StlImportRegression(unittest.TestCase):
    def test_binary_stl_import_and_slice(self):
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / 'test-model.stl'
            mesh = trimesh.creation.box(extents=(12.0, 9.0, 3.0))
            mesh.apply_translation((4.0, -8.0, 19.0))
            filename.write_bytes(mesh.export(file_type='stl'))
            imported = load_stl(filename)
            self.assertAlmostEqual(imported.bounds[0, 2], 0.0)
            self.assertEqual(len(imported.faces), 12)
            segments = generate_planar_segments(imported, layer_height=.5,
                                                infill=20)
            self.assertTrue(any(s.kind == 'external_perimeter' for s in segments))
            self.assertTrue(any(s.kind == 'infill' for s in segments))

    def test_ascii_stl_import_and_slice(self):
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / 'modell.stl'
            mesh = trimesh.creation.box(extents=(4.0, 4.0, 1.0))
            data = mesh.export(file_type='stl_ascii')
            filename.write_text(data.decode('ascii') if isinstance(data, bytes)
                               else data)
            imported = load_stl(filename)
            self.assertGreater(len(imported.faces), 0)
            self.assertTrue(generate_planar_segments(imported, .25))

    def test_multiple_solid_stl_import_is_combined(self):
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / 'multi-part.STL'
            first = trimesh.creation.box(extents=(4.0, 4.0, 1.0))
            second = trimesh.creation.box(extents=(2.0, 2.0, 2.0))
            second.apply_translation([8.0, 0.0, 0.0])
            combined = trimesh.util.concatenate([first, second])
            filename.write_bytes(combined.export(file_type='stl'))

            imported = load_stl(filename)

            self.assertEqual(len(imported.faces), len(combined.faces))
            self.assertGreater(imported.bounds[1, 0] - imported.bounds[0, 0], 8.0)

    def test_multiple_ascii_solids_keep_their_relative_positions(self):
        first = trimesh.creation.box(extents=(4.0, 4.0, 1.0))
        second = first.copy().apply_translation((8.0, -2.0, 3.0))
        data = '\n'.join(mesh.export(file_type='stl_ascii') for mesh in (first, second))
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / 'több test.StL'
            filename.write_bytes(data.replace('\n', '\r\n').encode('utf-8-sig'))
            imported = load_stl(filename)

        self.assertEqual(len(imported.faces), 24)
        np.testing.assert_allclose(imported.bounds, ((-2, -4, 0), (10, 2, 4)))

    def test_partial_ascii_input_is_rejected_even_after_a_valid_solid(self):
        complete = trimesh.creation.box().export(file_type='stl_ascii')
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / 'truncated.stl'
            filename.write_text(complete + '\nsolid broken\nfacet normal 0 0 1\n')
            with self.assertRaisesRegex(ValueError, 'Hiányos háromszög'):
                load_stl(filename)

    def test_nonfinite_binary_coordinates_are_rejected_before_mesh_processing(self):
        data = bytearray(trimesh.creation.box().export(file_type='stl'))
        first_vertex = 84 + 12  # Header, triangle count and first normal.
        struct.pack_into('<f', data, first_vertex, float('nan'))
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / 'nonfinite.stl'
            filename.write_bytes(data)
            with self.assertRaisesRegex(ValueError, 'nem véges'):
                load_stl(filename)

    def test_collinear_triangles_with_nonzero_height_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / 'collinear.stl'
            filename.write_text('''solid collinear
facet normal 0 0 1
outer loop
vertex 0 0 0
vertex 1 1 1
vertex 2 2 2
endloop
endfacet
endsolid collinear
''')
            with self.assertRaisesRegex(ValueError, 'nulla területű'):
                load_stl(filename)

    def test_missing_stl_is_explained(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(FileNotFoundError):
                load_stl(Path(temp) / 'missing.stl')

    def test_wrong_format_is_explained(self):
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / 'model.obj'
            filename.write_text('v 0 0 0\n')
            with self.assertRaisesRegex(ValueError, 'STL'):
                load_stl(filename)

    def test_surface_without_z_height_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / 'flat.stl'
            mesh = trimesh.Trimesh(
                vertices=np.array([[0, 0, 0], [5, 0, 0], [0, 5, 0]], dtype=float),
                faces=[[0, 1, 2]])
            filename.write_bytes(mesh.export(file_type='stl'))
            with self.assertRaisesRegex(ValueError, 'magassága 0 mm'):
                load_stl(filename)

    @staticmethod
    def _box_with(extra_vertices, extra_faces):
        box = trimesh.creation.box(extents=(10.0, 10.0, 10.0))
        vertices = np.vstack([box.vertices, extra_vertices])
        return trimesh.Trimesh(vertices=vertices, faces=np.vstack([box.faces, extra_faces]),
                               process=False), len(box.vertices)

    def test_reversed_duplicate_fin_cancels_and_keeps_the_surface_closed(self):
        # A zero-thickness fin on a box edge: one triangle and its reversed copy (as in
        # "definy test snakes.stl"). Keeping one of them would open the surface.
        corner = trimesh.creation.box(extents=(10.0, 10.0, 10.0)).vertices
        a, b = (int(np.flatnonzero((corner == p).all(axis=1))[0])
                for p in ([5.0, 5.0, -5.0], [5.0, 5.0, 5.0]))
        tip = len(corner)
        mesh, _ = self._box_with([[8.0, 8.0, 0.0]], [[a, b, tip], [b, a, tip]])
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / 'fin.stl'
            filename.write_bytes(mesh.export(file_type='stl'))
            imported = load_stl(filename)
        self.assertEqual(len(imported.faces), 12)
        self.assertEqual(len(imported.vertices), 8)       # the fin tip is gone too
        self.assertTrue(imported.is_watertight)
        self.assertAlmostEqual(imported.volume, 1000.0)

    def test_same_winding_duplicate_keeps_one_face(self):
        box = trimesh.creation.box(extents=(10.0, 10.0, 10.0))
        mesh, _ = self._box_with(np.zeros((0, 3)), box.faces[:1])
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / 'twice.stl'
            filename.write_bytes(mesh.export(file_type='stl'))
            imported = load_stl(filename)
        self.assertEqual(len(imported.faces), 12)
        self.assertTrue(imported.is_watertight)
        self.assertAlmostEqual(imported.volume, 1000.0)


CHILD_CASES = ('StlImportRegression',)


class ActiveStlImportRegressionTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_stl_import_regression(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveStlImportRegressionTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveStlImportRegressionTests, CHILD_CASES)
