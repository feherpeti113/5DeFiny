"""STRAND-01: identities, tilted sections, island orientations, tilt-map reuse, strand support and
dependencies (core.slicing.strand_graph, core.slicing.strand_orientation).

Expected values come from shapes whose answer is known by construction (capsule chords, offset
beads, gaps written out), from the older kernels the new code must agree with (layer_toolpath,
reference_layer_sequence, LayerMachine.layer, ContourMapper.map_point, bead_scheduling, M17
admissible, M19 evaluate_plan) or from the raw tilt-map CSV read here; never only from the new
modules.
"""
import csv
from collections import defaultdict
from functools import lru_cache
import json
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np
import trimesh

from core.learning import evolve_layer_travel as tr
from core.learning import global_route
from core.machine import boundary_search as bsearch
from core.machine import machine_dynamics as mdyn
from core.machine import machine_profiles as mp
from core.machine import profile_store as ps
from core.slicing import adaptive_layers as al
from core.slicing import bead_scheduling as bs
from core.slicing import deposition_process as dp
from core.slicing import extrusion_math as em
from core.slicing import geometry_normalization as gn
from core.slicing import layer_toolpath as lt
from core.slicing import nonplanar_deposition as npd
from core.slicing import nonplanar_layers as m18
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps
from core.slicing import strand_graph as sg
from core.slicing import strand_orientation as so
from core.slicing.test_layer_regions import machine, solid

CS = em.ROUNDED_RECTANGULAR_V1
P = sg.DepositionParams()
UP = (0.0, 0.0, 1.0)


# ------------------------------------------------------------------ helpers
def unit_normal(tilt, azimuth):
    t, a = math.radians(tilt), math.radians(azimuth)
    return np.array([math.sin(t) * math.cos(a), math.sin(t) * math.sin(a), math.cos(t)])


def angle(a, b):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    return math.degrees(math.atan2(np.linalg.norm(np.cross(a, b)), a @ b))


def box(size, centre):
    mesh = trimesh.creation.box(size)
    mesh.apply_translation(centre)
    return mesh


def mesh_sha(mesh):
    return sg.array_sha256(np.asarray(mesh.vertices)) + sg.array_sha256(np.asarray(mesh.faces))


def model_of(mesh, steps, **kw):
    v, f = np.asarray(mesh.vertices, dtype=float), np.asarray(mesh.faces)
    return sg.build(v, f, gn.contour_tolerance(np.asarray(mesh.bounds)), steps,
                    mesh_sha256=mesh_sha(mesh), **kw)


def planar_steps(height, step=0.2, label=0):
    return [(label, layer, {'kind': 'PLANAR'}) for layer in al.planar_layers(height, step)]


@lru_cache(maxsize=None)
def rls_case(mode, tilt=0.0, step=0.4):
    md = rps.prepare_mesh(box((12.0, 12.0, 3.0), (0.0, 0.0, 1.5)))
    seq = rls.generate_sequence(md, 'strand-01', rls.SequenceParams(
        mode=mode, step_mm=step, tilt_deg=tilt, direction_index=1))
    place = tr.ModelPlacement.from_mesh(md)
    layers = sg.layers_from_sequence(seq, place)
    v = place.model_to_plate(md.vertices)
    model = sg.build(v, md.faces, gn.contour_tolerance(np.array([v.min(0), v.max(0)])),
                     [(0, layer, src) for layer, src in layers],
                     mesh_sha256=md.representation_sha256)
    return seq, place, layers, model


@lru_cache(maxsize=None)
def towers_case():
    """Two towers 62 mm high; only their tops are sliced: the left one level, the right one
    leaning to 0.1 (5.71°) – one region each, so the two islands tilt independently."""
    mesh = solid((0, 8, 20, 28), (0, 10), (0, 62.0), lambda i, j, k: i != 1)
    left = al.layers_of([al.Plane(60.0 + 0.2 * k) for k in range(9)])
    right = al.layers_of(al.Family((10.0, 0.0), [60.0, 60.4], [(0.0, 0.0), (-0.1, 0.0)])
                         .planes(60.0, 61.6, 0.2))
    steps = [(1, layer, {'kind': 'LEVEL'}) for layer in left] + \
            [(2, layer, {'kind': 'LEANING'}) for layer in right]
    return mesh, model_of(mesh, steps,
                          belongs=lambda label: (lambda p: np.where(p[:, 0] > 0, 2, 1)))


@lru_cache(maxsize=None)
def evaluator(max_candidates=4, max_deviation=5.0, tilt_map=True):
    lm = machine()
    return so.PoseEvaluator(
        lm, so.TiltMap(profile=lm.engine.profile) if tilt_map else None,
        so.OrientationPolicy(max_deviation_deg=max_deviation, max_candidates=max_candidates),
        mdyn.load_dynamics(lm.engine.profile))


def bead(xy, top, kind=sg.INFILL, closed=False, h=0.2, w=0.4, tag=''):
    points = np.array([(x, y, top) for x, y in xy], dtype=float)
    return sg.make_strand(kind, closed, points, h, UP, w, CS, source={'test': tag})


def graph_of(*strands, params=P):
    model = sg.StrandModel('test', params, lt.PathSettings(width_mm=params.width_mm,
                                                           model=params.cross_section))
    for s in strands:
        model.add_strand(s)
    sg.build_graph(model)
    return model


def square(side, top, tag=''):
    a = side / 2.0
    return bead([(-a, -a), (a, -a), (a, a), (-a, a)], top, sg.PERIMETER, True, tag=tag)


def closure(edges):
    children = defaultdict(set)
    for a, b in edges:
        children[a].add(b)
    out = {}
    for start in list(children):
        seen, stack = set(), [start]
        while stack:
            for nxt in children[stack.pop()]:
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        out[start] = seen
    return out


# ------------------------------------------------------------------ identities
class IdentityTests(unittest.TestCase):
    RING = np.array([(0.0, 0.0, 1.0), (4.0, 0.0, 1.0), (4.0, 3.0, 1.2), (0.0, 3.0, 1.1),
                     (-1.0, 1.5, 1.05)])

    def test_loop_identity_ignores_seam_and_direction(self):
        ring = self.RING
        ref = sg.strand_id(sg.PERIMETER, True, ring, 0.2, UP, 0.4, CS)
        for k in range(len(ring)):
            rolled = np.roll(ring, -k, axis=0)
            self.assertEqual(sg.strand_id(sg.PERIMETER, True, rolled, 0.2, UP, 0.4, CS), ref)
            self.assertEqual(sg.strand_id(sg.PERIMETER, True, rolled[::-1], 0.2, UP, 0.4, CS),
                             ref)
        # make_strand: the closing point is not part of the identity
        closed = sg.make_strand(sg.PERIMETER, True, np.vstack([ring, ring[:1]]), 0.2, UP, 0.4,
                                CS)
        self.assertEqual(closed.strand_id, ref)
        self.assertTrue(np.array_equal(closed.points[0], closed.points[-1]))
        line = ring[:3]
        self.assertEqual(sg.strand_id(sg.INFILL, False, line, 0.2, UP, 0.4, CS),
                         sg.strand_id(sg.INFILL, False, line[::-1], 0.2, UP, 0.4, CS))
        others = {sg.strand_id(sg.PERIMETER, True, ring + (0, 0, 0.2), 0.2, UP, 0.4, CS),
                  sg.strand_id(sg.PERIMETER, True, ring, 0.25, UP, 0.4, CS),
                  sg.strand_id(sg.PERIMETER, True, ring, 0.2, UP, 0.45, CS),
                  sg.strand_id(sg.PERIMETER, True, ring, 0.2, UP, 0.4, em.RECTANGULAR_V1),
                  sg.strand_id(sg.INFILL, True, ring, 0.2, UP, 0.4, CS),
                  sg.strand_id(sg.PERIMETER, False, ring, 0.2, UP, 0.4, CS),
                  sg.strand_id(sg.PERIMETER, True, ring, 0.2, unit_normal(5, 0), 0.4, CS)}
        self.assertEqual(len(others), 7)
        self.assertNotIn(ref, others)

    def test_loop_normals_and_thickness_follow_their_segments(self):
        ring, n = self.RING, len(self.RING)
        rng = np.random.default_rng(11)
        normals = rng.normal(size=(n, 3)) + (0, 0, 4)
        normals /= np.linalg.norm(normals, axis=1)[:, None]
        thick = rng.uniform(0.1, 0.3, n)
        ref = sg.strand_id(sg.SPATIAL, True, ring, thick, normals, 0.4, CS)
        i = np.arange(n)
        for k in range(n):
            # rolled: vertex i is k + i, segment i joins k + i and k + i + 1
            r, nr, tk = (np.roll(a, -k, axis=0) for a in (ring, normals, thick))
            self.assertEqual(sg.strand_id(sg.SPATIAL, True, r, tk, nr, 0.4, CS), ref)
            # reversed: vertex i is r[-i]; segment i joins r[-i] and r[-i-1], segment -i-1 of r
            self.assertEqual(sg.strand_id(sg.SPATIAL, True, r[-i % n], tk[-i % n],
                                          nr[(-i - 1) % n], 0.4, CS), ref)
        self.assertNotEqual(sg.strand_id(sg.SPATIAL, True, ring, thick,
                                         np.roll(normals, 1, axis=0), 0.4, CS), ref)
        line = ring[:4]
        self.assertEqual(sg.strand_id(sg.SPATIAL, False, line, thick[:4], normals[:3], 0.4, CS),
                         sg.strand_id(sg.SPATIAL, False, line[::-1], thick[:4][::-1],
                                      normals[:3][::-1], 0.4, CS))

    def test_ids_do_not_depend_on_the_step_order(self):
        mesh = solid((0, 6, 12), (0, 6), (0, 0.6, 1.2), lambda i, j, k: k == 0 or i == 0)
        steps = planar_steps(1.2)
        a, b = model_of(mesh, steps), model_of(mesh, steps[::-1])
        for name in ('strands', 'layers', 'sections', 'islands', 'regions'):
            self.assertEqual(sorted(getattr(a, name)), sorted(getattr(b, name)), name)
        self.assertNotEqual(a.order, b.order)
        self.assertEqual(sg.build_graph(a).graph_id, sg.build_graph(b).graph_id)
        self.assertNotEqual(sg.conventional_execution(a)['execution_id'],
                            sg.conventional_execution(b)['execution_id'])
        # the generated position stays an attribute only: the same bead from elsewhere
        s = a.strands[a.order[0]]
        self.assertEqual(s.source['layer_index'], 0)
        twin = sg.make_strand(s.kind, s.closed, s.points, s.thickness, s.normals, s.width_mm,
                              s.cross_section, layer='lay-other', section='sec-other',
                              island='isl-other', source={'layer_index': 99, 'bead': 7})
        self.assertEqual(twin.strand_id, s.strand_id)

    def test_orientation_and_pose_identity(self):
        oid = so.orientation_id
        self.assertEqual(oid(0.0, 123.0), oid(0.0, 0.0))                 # level: no azimuth
        self.assertEqual(oid(5.0, 360.0), oid(5.0, 0.0))
        self.assertEqual(oid(5.0, -30.0), oid(5.0, 330.0))
        self.assertEqual(oid(5.0, 10.0 + 1e-12), oid(5.0, 10.0))           # 1e-9° quantum
        self.assertNotEqual(oid(5.0, 10.0), oid(5.0, 10.000001))
        self.assertNotEqual(oid(5.0, 10.0), oid(5.000001, 10.0))
        for bad in ((-1.0, 0.0), (math.nan, 0.0)):
            with self.assertRaises(so.OrientationError):
                oid(*bad)
        o = oid(10.0, 30.0)
        p = so.pose_id('fp', o, (10.0, 20.0, 30.0))
        self.assertEqual(p, so.pose_id('fp', o, (10.0 + 1e-13, 20.0, 30.0)))
        self.assertEqual(len({p, so.pose_id('other', o, (10.0, 20.0, 30.0)),
                              so.pose_id('fp', oid(10.0, 31.0), (10.0, 20.0, 30.0)),
                              so.pose_id('fp', o, (10.0, 20.0, 30.2))}), 4)

    def test_execution_region_and_layer_ids(self):
        steps = [('str-a', 0, False), ('str-b', 3, True)]
        self.assertNotEqual(sg.execution_id('P', steps), sg.execution_id('P', steps[::-1]))
        self.assertNotEqual(sg.execution_id('P', steps), sg.execution_id('Q', steps))
        self.assertEqual(sg.execution_id('P', steps), sg.execution_id('P', list(steps)))
        regions = {sg.region_id('m', {'kind': 'WHOLE_MODEL'}),
                   sg.region_id('m', {'kind': 'REGION', 'label': 2}),
                   sg.region_id('n', {'kind': 'WHOLE_MODEL'})}
        self.assertEqual(len(regions), 3)
        r1, r2 = sorted(regions)[:2]
        top = al.Plane(0.2)
        self.assertNotEqual(sg.layer_id('m', r1, al.BED, top), sg.layer_id('m', r2, al.BED, top))
        self.assertNotEqual(sg.layer_id('m', r1, al.BED, top),
                            sg.layer_id('m', r1, al.BED, al.Plane(0.2, 0.01, 0.0)))
        self.assertTrue(all(x.startswith(('reg-', 'lay-')) for x in
                            regions | {sg.layer_id('m', r1, al.BED, top)}))


# ------------------------------------------------------------------ sections and layers
class SectionTests(unittest.TestCase):
    def test_s0_s1_s2_planes_are_kept(self):
        for mode, tilt in ((rls.S0_PLANAR_XY, 0.0), (rls.S1_FIXED_TILT, 10.0),
                           (rls.S2_VARIABLE_TILT, 6.0)):
            seq, place, layers, model = rls_case(mode, tilt)
            self.assertEqual(len(layers), len(seq.layers), mode)
            lower = al.BED
            for (layer, src), ref in zip(layers, seq.layers):
                np.testing.assert_allclose(layer.upper.normal, ref.plane_normal, atol=1e-12)
                origin = place.model_to_plate(np.asarray(ref.plane_origin, dtype=float))
                self.assertLess(abs(float(layer.upper.above(origin))), 1e-9)
                self.assertEqual(layer.lower, lower)
                self.assertEqual(src['source_layer_id'], ref.layer_id)
                self.assertAlmostEqual(layer.upper.tilt_deg, ref.tilt_deg, delta=1e-7)
                lower = layer.upper
            tilts = sorted({round(r.tilt_deg, 6) for r in model.layers.values()})
            if mode == rls.S0_PLANAR_XY:
                self.assertEqual(tilts, [0.0])
            elif mode == rls.S1_FIXED_TILT:
                self.assertEqual(tilts, [10.0])
                self.assertEqual(len({round(r.azimuth_deg, 6) for r in model.layers.values()}),
                                 1)
            else:
                self.assertGreater(len(tilts), 2)                       # tilt per layer
            self.assertEqual(len(model.layers), len(layers))

    def test_strands_lie_on_their_tilted_planes(self):
        for mode, tilt in ((rls.S1_FIXED_TILT, 10.0), (rls.S2_VARIABLE_TILT, 6.0)):
            _, _, _, model = rls_case(mode, tilt)
            self.assertTrue(model.strands)
            for s in model.strands.values():
                upper = model.trial_layers[s.layer_id].upper
                self.assertLess(float(np.abs(upper.above(s.points)).max()), 1e-9)
                np.testing.assert_allclose(s.normals, np.broadcast_to(upper.normal,
                                                                      s.normals.shape),
                                           atol=1e-15)
                section = model.sections[s.section_id]
                self.assertEqual(section.layer_id, s.layer_id)
                self.assertIn(s.island_id, section.island_ids)
                self.assertEqual(model.islands[s.island_id].section_id, s.section_id)

    def test_strands_are_the_generated_beads_bit_for_bit(self):
        _, _, _, model = rls_case(rls.S1_FIXED_TILT, 10.0)
        anchor, beads = None, 0
        for _, lid, sid in model.steps:
            g = model.geometry.get(sid)
            if g is None:
                continue
            path, anchor = lt.layer_path(model.trial_layers[lid], g, anchor, model.settings)
            got = [model.strands[s] for s in model.order if model.strands[s].layer_id == lid]
            self.assertEqual(len(got), 0 if path is None else len(path.kinds))
            for b, s in enumerate(got):
                rows = np.flatnonzero(path.bead == b)
                self.assertTrue(np.array_equal(s.points, path.points[rows]))
                self.assertTrue(np.array_equal(s.thickness, path.thickness[rows]))
                self.assertEqual(s.volume_mm3, float(path.volume[rows].sum()))
                self.assertEqual((s.kind, s.closed), (path.kinds[b],
                                                      path.kinds[b] == lt.PERIMETER))
                beads += 1
        self.assertEqual(beads, len(model.strands))

    def test_independently_tilted_islands(self):
        _, model = towers_case()
        self.assertEqual(len(model.regions), 2)
        self.assertEqual({s.status for s in model.sections.values()}, {lt.OK})
        tilt = {1: set(), 2: set()}
        heights = {1: [], 2: []}
        for rid, lid, sid in model.steps:
            label = model.regions[rid].label
            layer = model.layers[lid]
            self.assertEqual(len(model.sections[sid].island_ids), 1)    # one tower each
            tilt[label].add(round(layer.tilt_deg, 6))
            heights[label].append(layer.reference_height_mm)
        self.assertEqual(tilt[1], {0.0})
        self.assertIn(round(math.degrees(math.atan(0.1)), 6), tilt[2])
        # the same heights are passed by both towers: islands of both at the same time
        self.assertLess(max(min(heights[1]), min(heights[2])),
                        min(max(heights[1]), max(heights[2])))
        for s in model.strands.values():
            label = model.regions[s.region_id].label
            self.assertTrue((s.points[:, 0] > 0).all() if label == 2
                            else (s.points[:, 0] < 0).all())

    def test_unclaimed_section_is_recorded_not_dropped(self):
        mesh = box((6.0, 6.0, 0.4), (0.0, 0.0, 0.2))
        model = model_of(mesh, planar_steps(0.4, label=1),
                         belongs=lambda label: (lambda p: np.zeros(len(p), dtype=int)))
        self.assertEqual(len(model.sections), 2)
        self.assertEqual({s.status for s in model.sections.values()}, {lt.UNRESOLVED})
        self.assertFalse(model.strands)
        self.assertTrue(all(s.tried for s in model.sections.values()))
        again = model_of(mesh, planar_steps(0.4, label=1),
                         belongs=lambda label: (lambda p: np.zeros(len(p), dtype=int)))
        self.assertEqual(sorted(model.sections), sorted(again.sections))


# ------------------------------------------------------------------ orientations
class OrientationTests(unittest.TestCase):
    def test_nominal_tool_axis_is_the_surface_normal(self):
        ev = evaluator()
        for tilt, az in ((0.0, 0.0), (10.0, 30.0), (20.0, 200.0), (7.5, 95.0)):
            n = unit_normal(tilt, az)
            o = ev.space.nominal(n)
            self.assertTrue(o.reachable, (tilt, az))
            self.assertEqual(o.kind, so.NOMINAL)
            # the bed pose of that orientation, from the bed itself, holds n vertical
            _, _, basis, _, _ = ev.space._frame(o.tilt_deg, o.azimuth_deg)
            self.assertLess(angle(basis.T @ np.array(UP), n), 1e-7)
            self.assertAlmostEqual(o.tilt_deg, tilt, delta=1e-7)
            self.assertEqual(o.orientation_id, so.orientation_id(o.tilt_deg, o.azimuth_deg))
        steep = ev.candidates('x', np.zeros((1, 3)) + (0, 0, 60.0), unit_normal(40.0, 0.0))
        self.assertFalse(steep[0].orientation.reachable)
        self.assertEqual(steep[0].status, so.NOT_FEASIBLE)
        self.assertTrue(steep[0].reasons[0].startswith('ORIENTATION:'))

    def test_nominal_pose_is_that_of_the_layer_machine(self):
        ev = evaluator()
        plane = al.Plane(60.0, *al.slope_of(10.0, 30.0))
        xy = np.array([(x, y) for x in (-15.0, 0.0, 15.0) for y in (-10.0, 10.0)])
        points = np.column_stack((xy, plane.z(xy)))
        ref = machine().layer(plane, points)
        self.assertEqual(ref['status'], 'OK', ref)
        c = ev.candidates('sec', points, plane.normal, plane.height)[0]
        self.assertEqual((c.orientation.kind, c.status, c.clearance_scope),
                         (so.NOMINAL, so.FEASIBLE, so.STATIC_WHOLE_ENTITY))
        self.assertEqual(len(c.poses), 1)
        np.testing.assert_allclose(c.poses[0].z_mm, ref['motors'], atol=1e-6)
        np.testing.assert_allclose(c.xy_range_mm, ref['xy'], atol=1e-6)
        self.assertAlmostEqual(c.clearance_mm, ref['slack_mm'], delta=1e-6)
        self.assertEqual(c.clearance_pair, ref['pair'])
        self.assertLess(c.max_round_trip_mm, 1e-6)

    def test_candidates_carry_every_required_quantity(self):
        ev = evaluator(max_candidates=13)
        plane = al.Plane(60.0, *al.slope_of(10.0, 30.0))
        xy = np.array([(x, y) for x in (-15.0, 15.0) for y in (-10.0, 10.0)])
        points = np.column_stack((xy, plane.z(xy)))
        cands = ev.candidates('sec', points, plane.normal, 60.0)
        self.assertGreater(len(cands), 1)
        self.assertLessEqual(len(cands), 13)
        self.assertEqual(len({c.orientation.orientation_id for c in cands}), len(cands))
        self.assertEqual(cands[0].orientation.kind, so.NOMINAL)
        lo, hi = machine().engine.bed.actuator_limits
        for c in cands:
            self.assertTrue(math.isfinite(c.orientation.tilt_deg))
            self.assertTrue(math.isfinite(c.orientation.azimuth_deg))
            np.testing.assert_allclose(c.surface_normal, plane.normal, atol=1e-15)
            self.assertEqual(c.reference_height_mm, 60.0)
            self.assertLessEqual(c.deviation_deg, 5.0 + 1e-9)
            self.assertLess(abs(c.deviation_deg - angle(c.orientation.tool_axis, plane.normal)),
                            1e-6)
            self.assertIn(c.tilt_map['status'], (so.TILT_MAP_VALID, so.TILT_MAP_NOT_VALID,
                                                 so.TILT_MAP_UNKNOWN, so.TILT_MAP_OUT_OF_RANGE,
                                                 'NOT_EVALUATED'))
            json.dumps(c.to_json(), allow_nan=False)
            if c.status != so.FEASIBLE:
                continue
            self.assertEqual(len(c.z_range_mm), 3)                      # Z1, Z2, Z3
            for a, b in c.z_range_mm:
                self.assertTrue(lo - 1e-9 <= a <= b <= hi + 1e-9)
            self.assertTrue(all(math.isfinite(v) for v in c.plate_z_world_mm))
            self.assertTrue(math.isfinite(c.clearance_mm))
            if c.orientation.kind == so.GRID:
                self.assertEqual(c.deposition, so.NOT_QUALIFIED_DEVIATED)
        deviated = [c for c in cands if c.feasible and c.deviation_deg > 0.5]
        self.assertTrue(deviated)
        self.assertTrue(all(c.clearance_scope == so.EXTREME_POSES and len(c.poses) > 1
                            for c in deviated))                         # the plate moves
        # no deviation allowed: the nominal alone (7.3°/47° is no grid node)
        only = evaluator(max_candidates=13, max_deviation=0.0).candidates(
            'x', points, unit_normal(7.3, 47.0))
        self.assertEqual([c.orientation.kind for c in only], [so.NOMINAL])

    def test_orientation_identity_is_free_of_position_layer_and_order(self):
        ev = evaluator()
        n = unit_normal(10.0, 30.0)
        g = -n[:2] / n[2]
        one = [(x, y, 60.0 + g @ (x, y)) for x in (-5.0, 5.0) for y in (-5.0, 5.0)]
        two = [(x + 30.0, y - 20.0, 90.0 + g @ (x + 30.0, y - 20.0)) for x, y, _ in one]
        a = ev.candidates('a', np.array(one), n)[0]
        b = ev.candidates('b', np.array(two), n)[0]
        self.assertEqual(a.orientation.orientation_id, b.orientation.orientation_id)
        self.assertNotEqual(a.poses[0].pose_id, b.poses[0].pose_id)
        # every level layer of a model shares one orientation, its poses differ
        _, model = towers_case()
        found = sg.attach_orientations(model, ev, strands=False)
        level = [found[sid][0] for rid, lid, sid in model.steps
                 if model.regions[rid].label == 1]
        self.assertEqual(len({c.orientation.orientation_id for c in level}), 1)
        self.assertEqual(len({c.poses[0].pose_id for c in level}), len(level))

    def test_islands_have_their_own_orientations(self):
        ev = evaluator(max_candidates=3)
        _, model = towers_case()
        found = sg.attach_orientations(model, ev)
        by_label = {1: set(), 2: set()}
        for rid, lid, sid in model.steps:
            label = model.regions[rid].label
            layer = model.layers[lid]
            iid = model.sections[sid].island_ids[0]
            nominal = found[iid][0]
            self.assertAlmostEqual(nominal.orientation.tilt_deg, layer.tilt_deg, delta=1e-7)
            self.assertLess(angle(nominal.orientation.tool_axis, layer.normal), 1e-7)
            self.assertEqual(nominal.status, so.FEASIBLE, nominal.reasons)
            by_label[label].add(nominal.orientation.orientation_id)
        self.assertEqual(len(by_label[1]), 1)
        self.assertGreater(len(by_label[2]), 1)                        # level, ramp, leaning
        self.assertTrue(by_label[2] - by_label[1])                     # tilts of its own
        # planar strands inherit the candidates of their island, with their own poses
        for sid in model.order[:6]:
            s = model.strands[sid]
            mine, island = found[sid], found[s.island_id]
            self.assertEqual([c.orientation.orientation_id for c in mine],
                             [c.orientation.orientation_id for c in island])
            self.assertTrue(all(c.entity_id == sid for c in mine))
            self.assertEqual({c.clearance_scope for c in mine if c.feasible},
                             {so.INHERITED_BOUND})

    def test_island_feasibility_follows_its_section(self):
        ev = evaluator(max_candidates=1)
        mesh = solid((0, 8, 20, 28), (0, 10), (0, 62.0), lambda i, j, k: i != 1)
        layer = al.TrialLayer(0, al.Plane(60.0), al.Plane(60.2))
        model = model_of(mesh, [(0, layer, {'kind': 'LEVEL'})])
        found = sg.attach_orientations(model, ev, strands=False)
        (_, _, sid), = model.steps
        islands = model.sections[sid].island_ids
        self.assertEqual(len(islands), 2)
        section = found[sid][0]
        self.assertTrue(section.feasible)
        for iid in islands:
            c = found[iid][0]
            self.assertTrue(c.feasible)
            self.assertEqual(c.orientation.orientation_id, section.orientation.orientation_id)
            self.assertGreaterEqual(c.clearance_mm, section.clearance_mm - 1e-9)
            self.assertEqual(c.poses[0].z_mm, section.poses[0].z_mm)    # the plate stands

    def test_inherited_poses_are_those_of_the_mapper(self):
        ev = evaluator(max_candidates=3)
        plane = al.Plane(60.0, *al.slope_of(8.0, 120.0))
        xy = np.array([(x, y) for x in (-12.0, 12.0) for y in (-8.0, 8.0)])
        container = ev.candidates('sec', np.column_stack((xy, plane.z(xy))), plane.normal)
        line = np.array([(-6.0, 1.0), (-2.0, 1.5), (5.0, 2.0)])
        points = np.column_stack((line, plane.z(line)))
        checked = 0
        for c in ev.inherited('str', container, points):
            if not c.feasible:
                continue
            o = c.orientation
            orient = {'status': tr.MAPPED, 'plate_normal': list(o.plate_normal),
                      'layer_normal': list(o.tool_axis)}
            motors = np.array([ev.machine.mapper.map_point(
                p + ev.policy.tip_clearance_mm * np.asarray(o.tool_axis), orient)[0][2:]
                for p in points])
            for k in range(3):
                self.assertAlmostEqual(c.z_range_mm[k][0], motors[:, k].min(), delta=1e-6)
                self.assertAlmostEqual(c.z_range_mm[k][1], motors[:, k].max(), delta=1e-6)
            checked += 1
        self.assertGreaterEqual(checked, 2)

    def test_tilt_map_is_reused_only_for_its_own_machine(self):
        profile = machine().engine.profile
        tm, why = so.load_tilt_map(profile)
        self.assertIsNone(why)
        identity = bsearch.identity(profile)
        self.assertEqual(tm.identity['config_sha256'], identity['config_sha256'])
        self.assertEqual(tm.path.parent.name, identity['machine_fingerprint'])
        for key in ('machine_fingerprint', 'world_fingerprint', 'registry_fingerprint',
                    'config_sha256'):
            with self.assertRaises(so.TiltMapError) as cm:
                so.TiltMap(tm.path, identity={**identity, key: 'changed'})
            self.assertEqual(cm.exception.code, 'TILT_MAP_IDENTITY_MISMATCH')
            self.assertEqual(list(cm.exception.detail['differences']), [key])
        # the legacy machine has no part registry: no map identity, refused with the reason
        tm_legacy, why = so.load_tilt_map(mp.load_active_profile('legacy'))
        self.assertIsNone(tm_legacy)
        self.assertEqual(why['code'], 'TILT_MAP_NO_IDENTITY')
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(so.TiltMapError) as cm:
                so.TiltMap(tmp, identity=identity)
            self.assertEqual(cm.exception.code, 'TILT_MAP_MISSING')
            summary = json.loads((tm.path / 'summary.json').read_text(encoding='utf-8'))
            (Path(tmp) / 'summary.json').write_text(json.dumps({**summary, 'status': 'running'}),
                                                    encoding='utf-8')
            (Path(tmp) / 'tilt_map.csv').write_text('', encoding='utf-8')
            with self.assertRaises(so.TiltMapError) as cm:
                so.TiltMap(tmp, identity=identity)
            self.assertEqual(cm.exception.code, 'TILT_MAP_INCOMPLETE')

    def test_tilt_map_reads_the_raw_nodes(self):
        tm = so.TiltMap(profile=machine().engine.profile)
        with open(tm.path / 'tilt_map.csv', newline='', encoding='utf-8') as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), tm.na * tm.nz)
        top = max(float(r['plate_z_mm']) for r in rows)
        # every interval of the map starts level (free tilt from 0°)
        wide = next(r for r in rows if r['exact'] == 'True' and r['unknown_samples'] == '0'
                    and float(r['plate_z_mm']) < top and any(
                        hi > 4.0 for _, hi in json.loads(r['valid_intervals_deg'])))
        lo, hi = json.loads(wide['valid_intervals_deg'])[0]
        self.assertEqual(lo, 0.0)
        az, z = float(wide['azimuth_deg']), float(wide['plate_z_mm'])
        inside = tm.status(hi / 2.0, az, z)
        self.assertEqual((inside['status'], inside['nodes']), (so.TILT_MAP_VALID, 1))
        self.assertAlmostEqual(inside['margin_deg'], hi / 2.0, delta=1e-6)
        self.assertEqual(tm.status(hi + 0.5, az, z)['status'], so.TILT_MAP_NOT_VALID)
        self.assertEqual(tm.status(hi, az, z)['status'], so.TILT_MAP_UNKNOWN)   # CSV rounding
        closed = next(r for r in rows if r['valid_intervals_deg'] == '[]'
                      and r['unknown_samples'] == '0')
        self.assertEqual(tm.status(5.0, float(closed['azimuth_deg']),
                                   float(closed['plate_z_mm']))['status'],
                         so.TILT_MAP_NOT_VALID)
        between = tm.status(hi / 2.0, az + tm.da / 2.0, z + tm.dz / 2.0)
        self.assertEqual(between['nodes'], 4)                         # bracketing nodes
        self.assertEqual(tm.status(5.0, az, tm.z0 - 10.0)['status'], so.TILT_MAP_OUT_OF_RANGE)
        self.assertEqual(tm.status(31.0, az, z)['status'], so.TILT_MAP_OUT_OF_RANGE)

    def test_tilt_map_valid_never_contradicts_the_clearance(self):
        ev = evaluator(max_candidates=4)
        valid = 0
        for tilt, az in ((0.0, 0.0), (10.0, 90.0), (15.0, 200.0)):
            n = unit_normal(tilt, az)
            g = -n[:2] / n[2]
            for h in (40.0, 150.0):
                pts = np.array([(x, y, h + g @ (x, y)) for x in (-20.0, 20.0)
                                for y in (-15.0, 15.0)])
                for c in ev.candidates('e', pts, n):
                    if c.tilt_map['status'] == so.TILT_MAP_VALID:
                        valid += 1
                        self.assertGreaterEqual(c.clearance_mm, -1e-9)
        self.assertGreater(valid, 5)


# ------------------------------------------------------------------ support
class SupportTests(unittest.TestCase):
    def test_capsule_chord_is_exact(self):
        rng = np.random.default_rng(7)
        s = np.linspace(-4.0, 4.0, 80001)
        for _ in range(150):
            q = rng.uniform(-1.5, 2.5, 2)
            line = rng.normal(size=2)
            line /= np.linalg.norm(line)
            length, r = rng.uniform(0.0, 2.0), rng.uniform(0.05, 0.5)
            lo, hi = sg._capsule_interval(q[None], line[None], np.array([length]),
                                          np.array([r]))
            pts = q + s[:, None] * line
            t = np.clip(pts[:, 0], 0.0, length)
            inside = np.hypot(pts[:, 0] - t, pts[:, 1]) <= r
            if inside.any():
                self.assertAlmostEqual(float(lo[0]), s[inside].min(), delta=2e-4)
                self.assertAlmostEqual(float(hi[0]), s[inside].max(), delta=2e-4)
            else:
                self.assertTrue(lo[0] > hi[0] or hi[0] - lo[0] < 2e-4)

    def test_support_index_misses_nothing(self):
        """The XY/Z index of the support search against every segment at once, on leaning
        layers of changing tilt (S2): overlap, contact area and nearest material below."""
        _, _, _, model = rls_case(rls.S2_VARIABLE_TILT, 6.0)
        ids = sorted(model.strands)
        strands = [model.strands[s] for s in ids]
        material = sg._Material(strands)
        tol = P.contact_tolerance_mm
        for k, s in enumerate(strands):
            ratio, each, contact, shadow, _ = sg.coverage(s, k, material, P, P.sample_mm)
            top, tangent, normal, h, _, _ = sg._samples(s, P.sample_mm)
            q = top - h[:, None] * normal
            across = np.cross(normal, tangent)
            across /= np.linalg.norm(across, axis=1)[:, None]
            half = s.width_mm / 2.0
            every = np.flatnonzero(material.owner != k)
            gap, lo, hi, hit = sg._hits(q, across, normal, every, material, half)
            touching = hit & (np.abs(gap) <= tol)
            with np.errstate(divide='ignore', invalid='ignore'):
                lz = across[:, 2]
                edge = (tol - q[:, 2]) / lz
                on = q[:, 2] <= tol
                blo = np.where(np.abs(lz) > 1e-15, np.where(lz > 0, -np.inf, edge),
                               np.where(on, -np.inf, np.inf))
                bhi = np.where(np.abs(lz) > 1e-15, np.where(lz > 0, edge, np.inf),
                               np.where(on, np.inf, -np.inf))
            cover = sg._union_length(
                np.concatenate([np.where(touching, lo, np.inf), blo[:, None]], 1),
                np.concatenate([np.where(touching, hi, -np.inf), bhi[:, None]], 1), half)
            np.testing.assert_array_equal(ratio, cover / (2 * half))
            owners = material.owner[every]
            area = defaultdict(float)
            for c in np.flatnonzero(touching.any(axis=0)):
                area[int(owners[c])] += float((np.where(touching[:, c], hi[:, c] - lo[:, c], 0.0)
                                               * each).sum())
            self.assertEqual(set(contact), set(area))
            for o in area:
                self.assertAlmostEqual(contact[o], area[o], delta=1e-9)
            under = np.where(hit & (gap > tol), gap, np.inf)[ratio < 1.0 - 1e-9]
            nearest = under.argmin(axis=1)
            found = np.isfinite(under[np.arange(len(under)), nearest])
            expected = defaultdict(int)
            for o in owners[nearest[found]]:
                expected[int(o)] += 1
            self.assertEqual(shadow, dict(expected), ids[k])

    def test_overlap_ratio_of_offset_beads(self):
        lower = bead([(-3.0, 0.0), (3.0, 0.0)], 0.2, tag='lower')
        for d, ratio, cls in ((0.0, 1.0, sg.PREFERRED), (0.09, 0.775, sg.PREFERRED),
                              (0.15, 0.625, sg.MINIMUM), (0.19, 0.525, sg.MINIMUM)):
            upper = bead([(-2.0, d), (2.0, d)], 0.4, tag='upper')
            model = graph_of(lower, upper)
            s = model.strands[upper.strand_id]
            self.assertAlmostEqual(s.support['min_ratio'], ratio, delta=1e-6)
            self.assertEqual((s.support['class'], s.support['verdict']), (cls, sg.ACCEPTED))
            (edge,) = [e for e in model.graph.edges if e[1] == upper.strand_id]
            self.assertEqual(edge[:3], (lower.strand_id, upper.strand_id, sg.SUPPORT))
            self.assertAlmostEqual(edge[3], (0.4 - d) * 4.0, delta=1e-6)   # covered area
            self.assertEqual(model.strands[lower.strand_id].support['class'], sg.ON_BED)
        loose = bead([(-2.0, 0.25), (2.0, 0.25)], 0.4, tag='upper')
        s = graph_of(lower, loose).strands[loose.strand_id]
        self.assertAlmostEqual(s.support['min_ratio'], 0.375, delta=1e-6)
        self.assertEqual(s.support['verdict'], sg.REJECTED)
        self.assertIn('UNSUPPORTED_INITIATION', s.support['reasons'])

    # unsupported where the end cap of the bead below covers less than half the width:
    # chord 2·√(r² − dx²) < r  ⇔  dx > r·√3/2 (r = 0.2 mm, both beads 0.4 mm wide)
    CAP = 0.2 * math.sqrt(3) / 2

    def bridge(self, gap):
        legs = (bead([(-6.0, 0.0), (-gap / 2, 0.0)], 0.2, tag='a'),
                bead([(gap / 2, 0.0), (6.0, 0.0)], 0.2, tag='b'))
        span = bead([(-5.0, 0.0), (5.0, 0.0)], 0.4, tag='span')
        return graph_of(*legs, span).strands[span.strand_id].support

    def arm(self, reach):
        lower = bead([(-3.0, 0.0), (0.0, 0.0)], 0.2, tag='lower')
        arm = bead([(-2.0, 0.0), (reach, 0.0)], 0.4, tag='arm')
        return graph_of(lower, arm).strands[arm.strand_id].support

    def assert_sound(self, out, free, limit, kind):
        """A sampled run is within one sample of the true one: ACCEPTED only if the true run
        fits, REJECTED only if it does not, UNRESOLVED only near the limit and refined."""
        if out['verdict'] == sg.ACCEPTED:
            self.assertLessEqual(free, limit + 1e-9)
        elif out['verdict'] == sg.REJECTED:
            self.assertGreater(free, limit)
            self.assertEqual(out['reasons'], [f'{kind}_TOO_LONG'])
        else:
            self.assertEqual(out['reasons'], [f'{kind}_NEAR_LIMIT'])
            self.assertTrue(out['refined'])
            self.assertEqual(out['sample_mm'], P.sample_mm / 4.0)
            self.assertLessEqual(abs(free - limit), 2 * P.sample_mm / 4.0 + 1e-9)

    def test_bridge_limit(self):
        ok = self.bridge(4.0)
        self.assertEqual((ok['verdict'], ok['class']), (sg.ACCEPTED, sg.BRIDGED))
        self.assertEqual(len(ok['bridges_mm']), 1)
        self.assertAlmostEqual(ok['bridges_mm'][0], 4.0 - 2 * self.CAP, delta=0.1)
        self.assertEqual(ok['admissible_starts'], ['FIRST', 'LAST'])
        long = self.bridge(6.0)
        self.assertEqual((long['verdict'], long['reasons']), (sg.REJECTED, ['BRIDGE_TOO_LONG']))
        seen = set()
        for free in np.arange(4.9, 5.1001, 0.01):
            out = self.bridge(free + 2 * self.CAP)
            self.assert_sound(out, free, 5.0, 'BRIDGE')
            seen.add(out['verdict'])
        self.assertEqual(seen, {sg.ACCEPTED, sg.UNRESOLVED, sg.REJECTED})

    def test_cantilever_limit_and_initiation(self):
        ok = self.arm(0.5)                                              # 0.33 mm free
        self.assertEqual(ok['verdict'], sg.ACCEPTED)
        self.assertAlmostEqual(ok['cantilevers_mm'][0], 0.5 - self.CAP, delta=0.1)
        self.assertEqual(ok['admissible_starts'], ['FIRST'])
        long = self.arm(1.0)
        self.assertEqual((long['verdict'], long['reasons']),
                         (sg.REJECTED, ['CANTILEVER_TOO_LONG']))
        seen = set()
        for free in np.arange(0.4, 0.6001, 0.01):
            out = self.arm(free + self.CAP)
            self.assert_sound(out, free, 0.5, 'CANTILEVER')
            seen.add(out['verdict'])
        self.assertEqual(seen, {sg.ACCEPTED, sg.UNRESOLVED, sg.REJECTED})
        short = bead([(-1.0, 0.0), (1.0, 0.0)], 0.2, tag='short')
        both = bead([(-1.3, 0.0), (1.3, 0.0)], 0.4, tag='both')
        s = graph_of(short, both).strands[both.strand_id].support
        self.assertEqual((s['verdict'], s['admissible_starts']), (sg.REJECTED, []))
        self.assertEqual(s['reasons'], ['UNSUPPORTED_INITIATION'])        # ends short, unheld
        floating = graph_of(square(4.0, 0.6, 'float')).strands
        (f,) = floating.values()
        self.assertEqual((f.support['verdict'], f.support['reasons']),
                         (sg.REJECTED, ['FLOATING_LOOP']))

    def anchored(self, side, params=P):
        a = side / 2.0
        first, second = square(side, 0.2, 'first'), square(side, 0.4, 'second')
        line = bead([(-a + 0.4, 0.0), (a - 0.4, 0.0)], 0.4, tag='line')
        model = graph_of(first, second, line, params=params)
        return model, second, line

    def test_line_ends_held_by_the_loop_of_their_surface(self):
        model, loop, line = self.anchored(4.0)
        s = model.strands[line.strand_id].support
        self.assertEqual((s['verdict'], s['class']), (sg.ACCEPTED, sg.BRIDGED))
        self.assertEqual(s['anchored_ends'], [True, True])
        self.assertEqual(s['admissible_starts'], ['FIRST_ANCHORED', 'LAST_ANCHORED'])
        self.assertAlmostEqual(s['bridges_mm'][0], 4.0 - 0.8, delta=0.1)
        self.assertIn((loop.strand_id, line.strand_id, sg.ANCHOR, 0), model.graph.edges)
        model, _, line = self.anchored(8.0)
        s = model.strands[line.strand_id].support
        self.assertEqual((s['verdict'], s['reasons']), (sg.REJECTED, ['BRIDGE_TOO_LONG']))
        off = sg.DepositionParams(anchor_on_loops=False)
        model, _, line = self.anchored(4.0, off)
        s = model.strands[line.strand_id].support
        self.assertEqual(s['verdict'], sg.REJECTED)
        self.assertIn('UNSUPPORTED_INITIATION', s['reasons'])
        self.assertFalse([e for e in model.graph.edges if e[2] == sg.ANCHOR])

    def test_plate_support_and_penetration(self):
        on = graph_of(bead([(-1.0, 0.0), (1.0, 0.0)], 0.2, tag='on')).strands
        (s,) = on.values()
        self.assertEqual((s.support['class'], s.support['min_ratio']), (sg.ON_BED, 1.0))
        sunk = graph_of(bead([(-1.0, 0.0), (1.0, 0.0)], 0.1, tag='sunk')).strands
        (s,) = sunk.values()
        self.assertEqual(s.support['verdict'], sg.ACCEPTED)
        self.assertAlmostEqual(s.support['plate_penetration_mm'], 0.1, delta=1e-9)
        high = graph_of(bead([(-1.0, 0.0), (1.0, 0.0)], 0.5, tag='high')).strands
        (s,) = high.values()
        self.assertEqual(s.support['verdict'], sg.REJECTED)

    def test_parameters_are_validated_and_taken_from_the_profile(self):
        record = P.to_json()
        for key, value in (('nozzle_mm', 0.4), ('preferred_overlap', 0.75),
                           ('min_overlap', 0.5), ('cantilever_mm', 0.5), ('bridge_mm', 5.0),
                           ('unsupported_initiation', 'PROHIBITED'), ('cross_section', CS)):
            self.assertEqual(record[key], value)
        self.assertIn('PROVISIONAL', record['status'])
        for bad in ({'min_overlap': 0.8}, {'bridge_mm': 0.0}, {'sample_mm': -1.0},
                    {'unsupported_initiation': 'ALLOWED'}, {'width_mm': math.nan},
                    {'cross_section': 'ELLIPSE'}):
            with self.assertRaises(ValueError):
                sg.DepositionParams(**bad)
        with tempfile.TemporaryDirectory() as tmp:
            store = ps.ProfileStore(Path(tmp) / 'profiles')
            store.ensure_layout(identity_of=lambda name: mp.profile_identity(
                mp.load_active_profile(name)))
            default = sg.DepositionParams.from_slicing_profile(store.root)
            self.assertEqual((default.width_mm, default.layer_height_mm), (0.4, 0.2))
            self.assertIn('program default', dict(default.source)['width_mm'])
            made = store.create(ps.SLICING, 'strand', store.slicing_body(
                {'extrusion_width_mm': 0.45, 'layer_height_mm': 0.25}, None))
            mine = sg.DepositionParams.from_slicing_profile(store.root, made.id)
            self.assertEqual((mine.width_mm, mine.layer_height_mm), (0.45, 0.25))
            self.assertIn(made.id, dict(mine.source)['layer_height_mm'])
            self.assertAlmostEqual(mine.contact_tolerance_mm, 0.0625, delta=1e-15)


# ------------------------------------------------------------------ dependency graph
class GraphTests(unittest.TestCase):
    STEP = solid((0, 6, 12), (0, 6), (0, 0.6, 1.2), lambda i, j, k: k == 0 or i == 0)

    def test_graph_is_acyclic_and_does_not_depend_on_the_order(self):
        a = model_of(self.STEP, planar_steps(1.2))
        b = model_of(self.STEP, planar_steps(1.2)[::-1])
        ga, gb = sg.build_graph(a), sg.build_graph(b)
        self.assertTrue(ga.acyclic)
        self.assertEqual(ga.cycle_nodes, [])
        self.assertEqual(ga.graph_id, gb.graph_id)
        self.assertEqual(sorted(ga.edges), sorted(gb.edges))
        self.assertEqual(set(ga.verdicts.values()), {sg.ACCEPTED})
        first = {lid for _, lid, _ in a.steps[:1]}
        for s in a.strands.values():
            self.assertEqual(s.support['class'] == sg.ON_BED, s.layer_id in first)
        self.assertEqual(sg._acyclic(['a', 'b'], [('a', 'b', 'X', 0), ('b', 'a', 'X', 0)]),
                         (False, ['a', 'b']))

    def test_conventional_order_is_admissible(self):
        model = model_of(self.STEP, planar_steps(1.2))
        graph = sg.build_graph(model)
        conventional = sg.conventional_execution(model)['strands']
        self.assertEqual(graph.check_order(conventional),
                         {'admissible': True, 'missing': [], 'violations': []})
        backwards = graph.check_order(conventional[::-1])
        self.assertFalse(backwards['admissible'])
        self.assertTrue(backwards['violations'])
        self.assertEqual(graph.check_order(conventional[1:])['missing'], [conventional[0]])
        # M17 admissible and the violated edges agree on any order
        rng = np.random.default_rng(5)
        index = {s: k for k, s in enumerate(graph.nodes)}
        pairs = frozenset((index[p], index[c]) for p, c in graph.precedence())
        for _ in range(6):
            order = list(rng.permutation(conventional))
            check = graph.check_order(order)
            self.assertEqual(check['admissible'], not check['violations'])
            self.assertEqual(check['admissible'],
                             global_route.admissible(pairs, [index[s] for s in order]))

    def test_unit_edges_agree_with_bead_scheduling(self):
        w, gap = 5.0, 4.0
        mesh = trimesh.util.concatenate([
            box((w, w, 2.0), (-(gap / 2 + w / 2), 0.0, 1.0)),
            box((w, w, 2.0), (gap / 2 + w / 2, 0.0, 1.0)),
            box((2 * w + gap, w, 0.6), (0.0, 0.0, 2.3)),
            box((4.0, 4.0, 1.0), (0.0, 8.0, 0.5))])
        layers = al.planar_layers(2.6, 0.2)
        model = model_of(mesh, [(0, layer, {'kind': 'PLANAR'}) for layer in layers])
        graph = sg.build_graph(model)
        self.assertEqual(set(graph.verdicts.values()), {sg.ACCEPTED})
        geoms = [model.geometry.get(sid) or {'status': model.sections[sid].status, 'tried': []}
                 for _, _, sid in model.steps]
        units = bs.units_of([(0, layer, g) for layer, g in zip(layers, geoms)])
        v = np.asarray(mesh.vertices)
        bs.dependencies(units, v.min(0), v.max(0), model.settings, al.LayerPolicy(step_mm=0.2))
        key = {u.id: (model.steps[u.layer.index][1],
                      model.sections[model.steps[u.layer.index][2]].island_ids[u.island])
               for u in units if u.ok}
        theirs = {kind: {(key[p], key[u.id]) for u in units if u.ok
                         for p, (k, _) in u.parents.items() if k == kind and p in key}
                  for kind in (bs.SUPPORT, bs.SHADOW)}
        self.assertTrue(theirs[bs.SUPPORT])
        self.assertEqual(sg.unit_edges(model), theirs[bs.SUPPORT])
        # finer SHADOW edges (gaps between beads) add no order bead_scheduling lacks
        reach = closure(theirs[bs.SUPPORT] | theirs[bs.SHADOW])
        for a, b in sg.unit_edges(model, (sg.SHADOW,)):
            self.assertIn(b, reach.get(a, set()))
        own = closure({(p, c) for p, c, k, _ in graph.edges if k != sg.SHADOW})
        for p, c, k, _ in graph.edges:
            if k == sg.SHADOW:
                self.assertIn(c, own.get(p, set()))

    def test_bridges_of_a_beam(self):
        def beam(gap, w=5.0):
            mesh = trimesh.util.concatenate([
                box((w, w, 2.0), (-(gap / 2 + w / 2), 0.0, 1.0)),
                box((w, w, 2.0), (gap / 2 + w / 2, 0.0, 1.0)),
                box((2 * w + gap, w, 0.6), (0.0, 0.0, 2.3))])
            model = model_of(mesh, planar_steps(2.6))
            sg.build_graph(model)
            return model
        short = beam(4.0)
        self.assertEqual(set(short.graph.verdicts.values()), {sg.ACCEPTED})
        spans = [b for s in short.strands.values() for b in s.support['bridges_mm']]
        self.assertTrue(spans and max(spans) <= 5.0)
        wide = beam(8.0)
        rejected = [s for s in wide.strands.values() if s.support['verdict'] == sg.REJECTED]
        self.assertTrue(rejected)
        self.assertTrue(all('BRIDGE_TOO_LONG' in s.support['reasons'] for s in rejected))
        self.assertTrue(all(min(s.thickness) > 0 and s.points[:, 2].min() > 2.0
                            for s in rejected))                            # only the beam


# ------------------------------------------------------------------ spatial strands
class SpatialTests(unittest.TestCase):
    @staticmethod
    def arc(degrees, centre_z=40.0, radius=20.0):
        theta = np.radians(np.asarray(degrees, dtype=float))
        points = np.column_stack((radius * np.sin(theta), np.zeros_like(theta),
                                  centre_z + radius * np.cos(theta)))
        middle = (theta[1:] + theta[:-1]) / 2
        normals = np.column_stack((np.sin(middle), np.zeros_like(middle), np.cos(middle)))
        return points, normals

    def test_spatial_strand_identity_and_stations(self):
        points, normals = self.arc(np.arange(-6.0, 6.5, 1.0))
        s = sg.spatial_strand(points, normals, 0.4, 0.2)
        self.assertFalse(s.planar)
        back = sg.spatial_strand(points[::-1], normals[::-1], 0.4, 0.2)
        self.assertEqual(s.strand_id, back.strand_id)
        self.assertEqual(len(so.stations(normals, 0.5)), 12)
        self.assertEqual([(a, b) for a, b, _ in so.stations(normals, 2.5)],
                         [(0, 2), (3, 5), (6, 8), (9, 11)])

    def test_orientation_varies_along_a_curved_strand(self):
        ev = evaluator(max_candidates=4)
        points, normals = self.arc([-3.0, -1.5, 0.0, 1.5, 3.0], centre_z=40.0)
        profile = so.station_profile(ev, 'arc', points, normals)
        self.assertTrue(profile['variable_orientation'])
        self.assertEqual(len(profile['stations']), 4)
        for st, n in zip(profile['stations'], normals):
            nominal = st['candidates'][0]
            self.assertEqual(nominal.status, so.FEASIBLE, nominal.reasons)
            self.assertLess(angle(nominal.orientation.tool_axis, n), 1e-7)
        self.assertEqual(len(profile['junctions']), 3)
        for j in profile['junctions']:
            self.assertEqual((j['kind'], j['extruding_transition']),
                             ('WITHIN_STRAND', 'BLOCKED_TRANSITION'))
            self.assertAlmostEqual(j['normal_change_deg'], 1.5, delta=1e-9)
            self.assertTrue(j['shared_feasible_orientations'])           # the level node
            turn = j['stop_and_turn']
            self.assertTrue(0.0 < turn['time_s'] < 10.0)
            self.assertEqual((turn['status'], turn['provisional']), (mdyn.ESTIMATE, True))

    def test_m19_paths_become_chains_cut_at_the_knots(self):
        md = rps.prepare_mesh(box((30.0, 30.0, 70.0), (0.0, 0.0, 35.0)))
        slope = 0.1
        seq = m18.build_sequence(md, m18.ProfileField((1.0, 0.0), (-15.0, 0.0, 15.0),
                                                      (-15 * slope, 0.0, -15 * slope)),
                                 spacing_mm=0.2)
        k = min(range(len(seq.layers)), key=lambda i: abs(seq.layers[i].offset_mm - 60.0))
        pp = dp.ProcessParams(nozzle_diameter_mm=0.4, extrusion_width_mm=0.4,
                              layer_height_mm=0.2, filament_diameter_mm=1.75,
                              tip_clearance_mm=0.05)
        plan = npd.evaluate_plan(seq, md, pp, [npd.PathInput(
            'cross', k, ((-3.0, 8.0), (-1.0, 8.0), (3.0, 8.0)))])
        ops = [op for op in plan.operations if op['op'] == 'EXTRUDE']
        strands, chains = sg.strands_from_m19(plan)
        self.assertEqual(len(strands), 2)
        self.assertEqual(chains['cross']['strands'], [s.strand_id for s in strands])
        (link,) = chains['cross']['transitions']
        self.assertEqual((link['status'], link['reason'], link['delta_e_mm']),
                         (npd.UNRESOLVED, 'TRANSITION_UNVALIDATED', 0.0))
        jump = math.degrees(2 * math.atan(slope))
        self.assertAlmostEqual(link['normal_jump_deg'], jump, delta=1e-9)
        first, second = strands
        self.assertEqual(first.source['m19_statuses'], [o['status'] for o in ops[:2]])
        self.assertEqual(second.source['m19_statuses'], [o['status'] for o in ops[2:]])
        self.assertTrue(np.array_equal(first.points[0], ops[0]['geometry']['top_start']))
        self.assertTrue(np.array_equal(first.normals[0], ops[0]['geometry']['normal']))
        self.assertTrue(np.array_equal(second.normals[0], ops[2]['geometry']['normal']))
        self.assertTrue(first.planar and second.planar)
        gap = np.linalg.norm(first.points[-1] - second.points[0])
        self.assertTrue(0.0 < gap < ops[0]['geometry']['bead_height_normal_mm'])
        profiles = sg.spatial_orientations(strands, evaluator(max_candidates=4), chains)
        chain = profiles['chain:cross']
        self.assertTrue(chain['variable_orientation'])
        self.assertEqual([st['piece'] for st in chain['stations']],
                         [s.strand_id for s in strands])
        (j,) = chain['junctions']
        self.assertEqual((j['kind'], j['extruding_transition'], j['link']['status']),
                         ('CHAIN_LINK', 'BLOCKED_TRANSITION', npd.UNRESOLVED))
        self.assertAlmostEqual(j['normal_change_deg'], jump, delta=1e-9)
        self.assertEqual(j['shared_feasible_orientations'], [])          # 11.4° > 2 × 5°
        self.assertTrue(all(st['candidates'][0].feasible for st in chain['stations']))
        self.assertGreater(j['stop_and_turn']['time_s'], 0.0)

    def test_m19_support_agrees_with_the_strand_graph(self):
        md = rps.prepare_mesh(box((30.0, 30.0, 4.0), (0.0, 0.0, 2.0)))
        seq = m18.build_sequence(md, m18.ProfileField((1.0, 0.0), (0.0, 1.0), (0.0, 0.5)),
                                 spacing_mm=0.2)
        k = 42
        profile = seq.profile
        sec = math.sqrt(1 + profile.slopes[0] ** 2)
        shift = (seq.layers[k].offset_mm - seq.layers[k - 1].offset_mm) / sec \
            * np.asarray(profile.normal(0))[:2]
        pp = dp.ProcessParams(nozzle_diameter_mm=0.4, extrusion_width_mm=0.4,
                              layer_height_mm=0.2, filament_diameter_mm=1.75,
                              tip_clearance_mm=0.1)
        below = npd.PathInput('below', k - 1, ((0.0, -5.0), (0.0, 5.0)))
        upper = npd.PathInput('p', k, ((shift[0], -5.0), (shift[0], 5.0)))
        lower_plan = npd.evaluate_plan(seq, md, pp, [below])
        upper_plan = npd.evaluate_plan(seq, md, pp, [upper], prior_paths=[below])
        (u_op,) = [op for op in upper_plan.operations if op['op'] == 'EXTRUDE']
        self.assertEqual(u_op['status'], npd.ACCEPTED)
        (lo,), _ = sg.strands_from_m19(lower_plan)
        (up,), _ = sg.strands_from_m19(upper_plan)
        model = graph_of(lo, up)
        s = model.strands[up.strand_id].support
        self.assertEqual((s['verdict'], s['class']), (sg.ACCEPTED, sg.PREFERRED))
        self.assertGreaterEqual(s['min_ratio'], 0.75)
        self.assertIn(lo.strand_id, model.graph.parents(up.strand_id, (sg.SUPPORT,)))
        self.assertEqual(up.source['m19_statuses'], [npd.ACCEPTED])      # kept apart


if __name__ == '__main__':
    unittest.main()
