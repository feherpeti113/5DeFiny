"""ADAPT-01.4: the contour graph of a section built again from the mesh.

Boxes with welded common edges are closed solids that the normal slicing cannot chain. What is
open, overlaps, is inverted or touches at a point only must stay UNRESOLVED with the reason.
"""
import json
import math
import unittest

import numpy as np
import trimesh

from core.slicing import contour_graph as cg
from core.slicing import geometry_arrangement as ga
from core.slicing import geometry_integration as gi
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps
from core.slicing import section_corrections as sc

REBUILD = sc.SectionCorrections(rebuild_contour_graph=True)
_FACES = np.array([(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
                   (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)])


def box(x0, y0, x1, y1, height=4.0, inverted=False):
    corners = [(x, y, z) for z in (0.0, height)
               for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    return np.array(corners, dtype=float), _FACES[:, ::-1] if inverted else _FACES


def solid(*parts):
    """The boxes in one mesh; corners at the same place are one vertex."""
    soup = np.vstack([v[f].reshape(-1, 3) for v, f in parts])
    vertices, index = np.unique(soup, axis=0, return_inverse=True)
    return trimesh.Trimesh(vertices=vertices, faces=index.reshape(-1, 3), process=False)


def sequence(mesh, corrections=REBUILD, geometry=gi.LEGACY, **params):
    prep = gi.prepare(mesh, geometry)
    md, validator = prep.mesh_data(), prep.reference_plane_validator()
    seq = rls.LayerSequenceBuilder(md, 'x', rls.SequenceParams(**{
        'mode': rls.S0_PLANAR_XY, 'step_mm': 0.75, **params}, corrections=corrections)).finish()
    records = gi.apply_to_layer_sequence(seq, validator, md) if validator else None
    return seq, records


def areas(layer):
    return sorted(round(abs(c.area_mm2) * (-1) ** c.nesting_depth, 6)
                  for c in layer.slice_result.contours)


WALL = (box(0, 0, 10, 10), box(10, 0, 15, 10))                  # one whole wall in common


class RebuildTests(unittest.TestCase):
    def test_solids_with_a_common_wall_are_verified(self):
        for mode in (gi.LEGACY, gi.ROBUST):
            before, rejected = sequence(solid(*WALL), sc.SectionCorrections(), mode)
            self.assertEqual(before.layer_counts()[rls.GEOMETRY_OK], 0)
            self.assertEqual(before.layers[1].slice_status, rps.DEGENERATE_SLICE)
            after, records = sequence(solid(*WALL), REBUILD, mode)
            self.assertEqual(after.status(), rls.GEOMETRY_OK)
            self.assertEqual(records, rejected)                  # the diagnosis stays
            for a, b in zip(before.layers, after.layers):
                self.assertEqual((a.plane_origin, a.z_level_mm), (b.plane_origin, b.z_level_mm))
                self.assertEqual((areas(b), b.warning_flags), ([150.0], []))
                self.assertEqual(b.planned_slice_result.status, rps.DEGENERATE_SLICE)
                record = b.section_corrections[sc.CONTOUR_GRAPH_REBUILD]
                self.assertEqual((record['status'], record['reason'], record['winding_histogram']),
                                 (sc.ACCEPTED, 'DEGENERATE_SECTION', {'0': 1, '1': 1}))
                self.assertAlmostEqual(record['cancelled_wall_mm'], 10.0, delta=1e-9)
                self.assertLess(record['deviation_mm'], 1e-4)
            log = sc.summary(after)[sc.CONTOUR_GRAPH_REBUILD]
            self.assertEqual((log['accepted'], log['refused']), (len(after), 0))
            json.dumps(sc.records(after), allow_nan=False)
            self.assertNotIn(sc.ACCEPTED, json.dumps(after.to_json()))        # only in the log

    def test_holes_and_islands_are_kept(self):
        mesh = solid(*WALL, box(2, 2, 5, 5, inverted=True), box(3, 3, 4, 4), box(20, 0, 21, 1))
        seq, _ = sequence(mesh)
        self.assertEqual(seq.status(), rls.GEOMETRY_OK)
        for layer in seq.layers:
            self.assertEqual(areas(layer), [-9.0, 1.0, 1.0, 150.0])

    def test_a_thin_gap_stays_open(self):
        mesh = solid(*WALL, box(15.001, 0, 20, 10))
        seq, _ = sequence(mesh, geometry=gi.ROBUST)
        self.assertEqual((seq.status(), areas(seq.layers[0])),
                         (rls.GEOMETRY_OK, [49.99, 150.0]))

    def test_tilted_layers(self):
        mesh = solid(*WALL)
        seq, _ = sequence(mesh, mode=rls.S1_FIXED_TILT, tilt_deg=5.0, direction_index=7)
        whole = [l for l in seq.layers if 1.0 < l.points()[:, 2].min()
                 and l.points()[:, 2].max() < 3.5]
        self.assertTrue(whole)
        for layer in whole:
            self.assertEqual(layer.slice_result.contour_count, 1)
            self.assertAlmostEqual(layer.contour_area_mm2, 150.0 / math.cos(math.radians(5.0)),
                                   delta=1e-6)
            self.assertEqual(layer.planned_slice_result.status, rps.DEGENERATE_SLICE)

    def test_a_hole_that_starts_just_below_the_plane(self):
        """Faces in the plane and no other cut that shows the hole: refused by ADAPT-01.2."""
        profile = ((0, 0), (5, 0), (5, 2), (3, 2), (3, 4), (2, 4), (2, 1.95), (0, 1.95))
        mesh = trimesh.creation.revolve(np.array(profile, dtype=float), sections=48)
        seq, _ = sequence(mesh, sc.AUTOMATIC, step_mm=0.5)
        layer = seq.layers[3]
        self.assertEqual(layer.section_corrections[sc.COPLANAR_RESAMPLING]['status'], sc.REFUSED)
        self.assertEqual(seq.status(), rls.GEOMETRY_OK)
        self.assertEqual(layer.slice_result.plane.z_level_mm, 2.0)
        self.assertEqual(sorted((c.nesting_depth, round(float(
            np.linalg.norm(c.points_2d, axis=1).max()), 6)) for c in layer.slice_result.contours),
            [(0, 5.0), (1, 2.0)])                                # the material below the plane


class RefusalTests(unittest.TestCase):
    def refused(self, mesh, reason, mode=gi.ROBUST):
        seq, _ = sequence(mesh, sc.AUTOMATIC, mode)
        before, _ = sequence(mesh, sc.SectionCorrections(), mode)
        for a, b in zip(before.layers, seq.layers):
            self.assertEqual(b.geometric_status, rls.UNRESOLVED)
            self.assertEqual(b.warning_flags, a.warning_flags)
            self.assertIsNone(b.planned_slice_result)
            self.assertEqual(areas(a), areas(b))
            record = b.section_corrections[sc.CONTOUR_GRAPH_REBUILD]
            self.assertEqual((record['status'], record['reason']), (sc.REFUSED, reason))

    def test_overlapping_solids(self):
        self.refused(solid(box(0, 0, 10, 10), box(9, 5, 15, 15)), ga.AMBIGUOUS_MATERIAL)

    def test_a_solid_inside_another(self):
        self.refused(solid(box(0, 0, 10, 10), box(2, 2, 5, 5)), ga.AMBIGUOUS_MATERIAL)

    def test_inverted_solid(self):
        self.refused(solid(box(0, 0, 10, 10), box(20, 0, 25, 5, inverted=True)),
                     ga.AMBIGUOUS_MATERIAL)

    def test_open_mesh(self):
        mesh = solid(box(0, 0, 10, 10))
        mesh.update_faces(np.flatnonzero(abs(mesh.triangles_center[:, 0]) > 1e-9))
        self.refused(mesh, ga.OPEN_ORIENTED_CHAIN, gi.LEGACY)

    def test_solids_that_touch_at_an_edge_only(self):
        self.refused(solid(box(0, 0, 10, 10), box(10, 10, 15, 15)), ga.TOUCHING_AT_POINT,
                     gi.LEGACY)


class CutTests(unittest.TestCase):
    def test_the_material_is_on_the_left_whatever_the_order_of_the_vertices(self):
        v, f = box(0, 0, 10, 10)
        for shift in range(3):
            md = rps.prepare_mesh(vertices=v, faces=np.roll(f, shift, axis=1))
            for z in (1.0, 4.0):                                 # 4.0: the top face
                start, end = cg.oriented_cuts(md, rps.ReferencePlane.make(1, 0.0, z, (5.0, 5.0)))
                area = float((start[:, 0] * end[:, 1] - start[:, 1] * end[:, 0]).sum() / 2)
                self.assertAlmostEqual(area, 100.0, delta=1e-9)

    def test_without_a_cut_nothing_is_made_up(self):
        md = rps.prepare_mesh(vertices=box(0, 0, 1, 1)[0], faces=_FACES)
        section, record = cg.rebuild_section(md, rps.slice_at(md, 1, 0.0, 0.0))
        self.assertIsNone(section)
        self.assertEqual(record['reason'], 'NO_CUTS')


if __name__ == '__main__':
    unittest.main()
