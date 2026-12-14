"""SLICE-TRIAL-01: leaning layers, their toolpaths and regions (core.slicing.adaptive_layers,
layer_toolpath, region_slicing).

Shapes whose answer is known by construction; the numbers are checked against the older kernels
(planar slicer, M06, M12) or the machine engine.
"""
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import trimesh

from core import slicer
from core.machine import machine_profiles as mp
from core.machine import motion_5d
from core.slicing import adaptive_integration as m12
from core.slicing import adaptive_layers as al
from core.slicing import extrusion_math as em
from core.slicing import geometry_knowledge as gk
from core.slicing import geometry_normalization as gn
from core.slicing import geometry_preprocess as gp
from core.slicing import layer_toolpath as lt
from core.slicing import reference_plane_slicing as rps
from core.slicing import region_slicing as rs
from core.slicing import strategy_knowledge as sk

SETTINGS, POLICY = lt.PathSettings(), al.LayerPolicy(samples=20_000, plan_samples=3000)
COARSE = rs.RegionPolicy(grid_cells=60_000)
_machine = []


def machine():
    if not _machine:
        _machine.append(al.LayerMachine(mp.load_active_profile()))
    return _machine[0]


def solid(xs, ys, zs, filled):
    """Closed mesh of the filled cells of a grid, its middle over the middle of the plate."""
    xs, ys, zs = (np.asarray(a, dtype=float) for a in (xs, ys, zs))
    n = len(xs) - 1, len(ys) - 1, len(zs) - 1
    full = np.zeros([k + 2 for k in n], dtype=bool)
    for i in np.ndindex(n):
        full[tuple(k + 1 for k in i)] = filled(*i)
    quads = []
    for i in np.argwhere(full):
        for axis in range(3):
            for side in (0, 1):
                step = np.zeros(3, dtype=int)
                step[axis] = 1 if side else -1
                if full[tuple(i + step)]:
                    continue
                u, v = [k for k in range(3) if k != axis]
                corner = []
                for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    c = i - 1
                    c[axis] += side
                    c[u] += a
                    c[v] += b
                    corner.append((xs[c[0]], ys[c[1]], zs[c[2]]))
                outwards = (axis != 1) == bool(side)
                quads.append(corner if outwards else corner[::-1])
    mesh = trimesh.Trimesh(np.array(quads).reshape(-1, 3),
                           np.array([(k, k + 1, k + 2) for k in range(0, 4 * len(quads), 4)]
                                    + [(k, k + 2, k + 3) for k in range(0, 4 * len(quads), 4)]),
                           process=False)
    mesh.merge_vertices()
    mesh.apply_translation((-(xs[0] + xs[-1]) / 2, -(ys[0] + ys[-1]) / 2, 0))
    return mesh


def bridge(span=18.0, legs=10.0):
    """Two legs and a beam over them."""
    return solid((0, 6, 6 + span, 12 + span), (0, 10), (0, legs, legs + 4),
                 lambda i, j, k: k == 1 or i != 1)


def plate_with_hole():
    return solid((0, 8, 20, 30), (0, 8, 18, 26), (0, 2), lambda i, j, k: (i, j) != (1, 1))


def ramp():
    """One side hangs over by 52° from the vertical; it stands firmly."""
    mesh = trimesh.creation.box((40, 30, 30))
    v = np.array(mesh.vertices) + (20, 15, 15)
    v[(v[:, 0] > 30) & (v[:, 2] > 20), 0] = 78.0
    return trimesh.Trimesh(v - (30, 15, 0), mesh.faces, process=False)


def geometry(mesh, layer, **more):
    return lt.layer_geometry(np.asarray(mesh.vertices, dtype=float), np.asarray(mesh.faces),
                             gn.contour_tolerance(np.asarray(mesh.bounds)), layer, SETTINGS,
                             lambda: gp.RobustSectionNormalizer(gp.RobustnessPolicy()), **more)


def stack_of(mesh, layers, with_machine=False):
    low, high = np.asarray(mesh.bounds)
    stack = lt.Stack(low, high, SETTINGS, POLICY, machine() if with_machine else None)
    return stack, [stack.add(l, geometry(mesh, l)) for l in layers]


def problem(mesh, policy=COARSE):
    samples = al.Samples(rps.prepare_mesh(mesh), POLICY.samples)
    return rs.Problem(np.asarray(mesh.vertices, dtype=float), np.asarray(mesh.faces), samples,
                      machine(), POLICY, policy)


class PlaneTests(unittest.TestCase):
    def test_frame_and_thickness(self):
        random = np.random.default_rng(3)
        for _ in range(20):
            lower = al.Plane(10.0, *random.uniform(-.3, .3, 2))
            upper = al.Plane(10.4, *(lower.slope + random.uniform(-.002, .002, 2)))
            f = upper.frame
            np.testing.assert_allclose(f @ f.T, np.eye(3), atol=1e-12)
            np.testing.assert_allclose(f[2], upper.normal, atol=1e-12)
            xy = random.uniform(-50, 50, (30, 2))
            points = np.column_stack((xy, upper.z(xy)))
            np.testing.assert_allclose(upper.above(points), 0, atol=1e-12)
            h = al.TrialLayer(0, lower, upper).thickness(points)
            np.testing.assert_allclose(lower.above(points - h[:, None] * upper.normal), 0,
                                       atol=1e-10)

    def test_planar_layers_are_those_of_the_slicer(self):
        layers = al.planar_layers(2.5, 0.2)
        for layer, (middle, thickness) in zip(layers, slicer._planar_layers(0.0, 2.5, 0.2)):
            self.assertAlmostEqual(layer.section_level(), middle, 12)
            self.assertAlmostEqual(layer.nominal_mm, thickness, 12)
        self.assertAlmostEqual(layers[-1].upper.height, 2.5, 12)

    def test_azimuth_is_where_the_normal_leans(self):
        plane = al.Plane(5.0, *al.slope_of(12.0, 70.0))
        self.assertAlmostEqual(plane.tilt_deg, 12.0, 9)
        self.assertAlmostEqual(plane.azimuth_deg, 70.0, 9)
        self.assertAlmostEqual(math.degrees(math.atan2(*plane.normal[1::-1])), 70.0, 9)

    def test_family_passes_every_point_once(self):
        family = al.Family((3.0, -2.0), [1, 5, 9, 13], [(0, 0), (.05, 0), (.05, .06), (.02, .1)])
        points = np.random.default_rng(1).uniform((-15, -15, 0), (15, 15, 25), (200, 3))
        for p, s in zip(points, family.coordinate(points)):
            self.assertAlmostEqual(float(family.plane(s).above(p)), 0.0, 9)
        planes = family.planes(1.0, 13.0, 0.2)
        for layer in al.layers_of(planes):
            on_axis = np.array([3.0, -2.0, layer.upper.z(np.array([3.0, -2.0]))])
            self.assertAlmostEqual(float(layer.thickness(on_axis)), 0.2, 2)
        self.assertEqual(planes[0], family.plane(1.0))
        self.assertEqual(planes[-1], family.plane(13.0))

    def test_layer_is_cut_where_its_material_is(self):
        # Far from the middle of the plate a plane that turns is at quite another height there.
        family = al.Family((80.0, 0.0), [10, 14], [(0.0, 0.0), (0.2, 0.0)])
        for layer in al.layers_of(family.planes(10.0, 14.0, 0.2), family.axis):
            self.assertAlmostEqual(layer.nominal_mm, 0.2, 2)
            here = np.array([80.0, 0.0, float(layer.upper.z((80.0, 0.0)))])
            at_cut = here - layer.nominal_mm / 2 * layer.upper.normal
            self.assertAlmostEqual(float(at_cut @ layer.upper.normal), layer.section_level(), 9)
            self.assertTrue(layer.upper.above(at_cut) < 0 < layer.lower.above(at_cut))

    def test_stability_margin(self):
        square = np.array([(-10, -10), (10, -10), (10, 10), (-10, 10)], dtype=float)
        centre = np.array([2.0, 0.0, 20.0])
        self.assertAlmostEqual(al.stability(square, centre, np.array([0, 0, 1.0])), 8.0, 9)
        toward = al.Plane(0.0, *al.slope_of(10.0, 180.0)).normal     # its weight moves to +x
        self.assertAlmostEqual(al.stability(square, centre, toward),
                               8.0 - 20 * math.tan(math.radians(10)), 9)
        self.assertLess(al.stability(square, centre, al.Plane(
            0.0, *al.slope_of(30.0, 180.0)).normal), 0)


class PathTests(unittest.TestCase):
    def test_bead_area_is_m06(self):
        for h in (0.05, 0.1, 0.17, 0.2, 0.3, 0.4):
            self.assertAlmostEqual(float(SETTINGS.area(h)),
                                   em.bead_area_mm2(SETTINGS.model, 0.4, h), 14)

    def test_filament_of_a_wedge_is_m12(self):
        layer = al.TrialLayer(4, al.Plane(5.0), al.Plane(5.2, 0.004, 0.002))
        bead = np.array([(-20.0, 3.0), (18.0, -9.0)])
        path = lt.LayerPath(layer, [(lt.INFILL, 0, bead)], SETTINGS)
        a, b = path.points
        e = m12.bead_material(lambda t: b - a,
                              lambda t: em.bead_area_mm2(SETTINGS.model, 0.4, float(
                                  layer.thickness(a + t * (b - a)))), 0.0, 1.0,
                              SETTINGS.filament_mm, abs_tol=1e-12, rel_tol=0.0)
        self.assertNotAlmostEqual(*path.thickness, 2)
        self.assertAlmostEqual(path.filament[1], e.filament_mm, 10)

    def test_level_path_is_that_of_the_planar_slicer(self):
        mesh = plate_with_hole()
        segments = slicer.generate_planar_segments(
            mesh, layer_height=0.2, infill=20.0, cross_section_model=em.ROUNDED_RECTANGULAR_V1,
            perimeter_placement=slicer.PERIMETER_HALF_WIDTH_INSET)
        stack, _ = stack_of(mesh, al.planar_layers(2.0, 0.2))
        self.assertEqual(len(stack.records), 10)
        self.assertAlmostEqual(stack.filament_mm, segments[-1].points[-1].e, 6)

    def test_infill_keeps_out_of_the_hole(self):
        mesh = plate_with_hole()
        tilted = al.TrialLayer(5, al.Plane(0.9, 0.02, 0.01), al.Plane(1.1, 0.02, 0.01))
        for layer in (al.planar_layers(2.0, 0.2)[4], tilted):
            g = geometry(mesh, layer)
            self.assertEqual((len(g['islands']), g['islands'][0]['holes']), (1, 1))
            path, _ = lt.layer_path(layer, g, None, SETTINGS)
            self.assertIn(lt.INFILL, path.kinds)
            t = np.linspace(0, 1, 50)[:, None]
            xy = np.concatenate([path.points[k - 1] + t * (path.points[k] - path.points[k - 1])
                                 for k in np.flatnonzero(path.length)])[:, :2]
            hole = (np.abs(xy[:, 0] + 1) < 5.99) & (np.abs(xy[:, 1]) < 4.99)
            self.assertFalse(hole.any())
            np.testing.assert_allclose(layer.upper.above(path.points), 0, atol=1e-9)
            np.testing.assert_allclose(path.thickness, 0.2 * layer.upper.normal[2], atol=1e-9)

    def test_lines_by_the_nearest_end(self):
        lines = np.array([[(0, 0), (10, 0)], [(0, 1), (10, 1)], [(0, 2), (10, 2)]], dtype=float)
        self.assertEqual(lt.order_lines(lines, (10.0, 2.5)), [(2, True), (1, False), (0, True)])

    def test_bad_section_is_unresolved_and_nothing_is_made_up(self):
        a = trimesh.creation.box((10, 10, 10))
        b = a.copy()
        b.apply_translation((5, 5, 0))
        mesh = trimesh.util.concatenate([a, b])
        mesh.apply_translation((0, 0, 5))
        layer = al.planar_layers(10.0, 0.2)[10]
        g = lt.layer_geometry(np.asarray(mesh.vertices), np.asarray(mesh.faces), 1e-6, layer,
                              SETTINGS)
        self.assertEqual(g['status'], lt.UNRESOLVED)
        self.assertEqual(len(g['tried']), len(SETTINGS.shares))
        self.assertTrue(all(t['code'] for t in g['tried']))
        stack = lt.Stack(mesh.bounds[0], mesh.bounds[1], SETTINGS, POLICY)
        record, path = stack.add(layer, g)
        self.assertIsNone(path)
        self.assertEqual((record['status'], stack.filament_mm), (lt.UNRESOLVED, 0.0))
        self.assertEqual(stack.summary()['layers_unresolved'], 1)

    def test_region_filter(self):
        layer = al.planar_layers(2.0, 0.2)[4]
        towers = solid((0, 8, 20, 28), (0, 10), (0, 2), lambda i, j, k: i != 1)
        right = lambda p: np.where(p[:, 0] > 0, 2, 1)                     # noqa: E731
        g = geometry(towers, layer, belongs=right, region=2)
        self.assertEqual(len(g['rings']), 1)
        self.assertTrue((g['rings'][0][:, 0] > 0).all())
        nothing = geometry(towers, layer, belongs=lambda p: np.zeros(len(p), dtype=int), region=1)
        self.assertEqual((nothing['status'], nothing['tried'][0]['code']),
                         (lt.UNRESOLVED, 'REGION_UNCLAIMED'))
        torn = geometry(plate_with_hole(), layer, belongs=right, region=1)
        self.assertEqual(torn['tried'][0]['code'], 'REGION_AMBIGUOUS')


class StackTests(unittest.TestCase):
    def test_raster(self):
        raster = lt.Raster((-20, -20), (20, 20), 0.1)
        outer = np.array([(-10, -10), (10, -10), (10, 10), (-10, 10)], dtype=float)
        hole = np.array([(-5, -5), (-5, 5), (5, 5), (5, -5)], dtype=float)
        inner = np.array([(-2, -2), (2, -2), (2, 2), (-2, 2)], dtype=float)
        window = raster.window(outer)
        image = raster.labels([outer, hole, inner], [1, 1, 2], window)
        self.assertEqual(set(np.unique(image)), {0, 1, 2})
        self.assertAlmostEqual((image == 1).sum() * 0.01, 300.0, delta=1.0)
        self.assertAlmostEqual((image == 2).sum() * 0.01, 16.0, delta=0.5)

    def test_dilate_is_a_disc(self):
        mask = np.zeros((31, 31), dtype=bool)
        mask[15, 15] = True
        y, x = np.mgrid[-15:16, -15:16]
        for radius in (1.5, 2.5, 4.5):
            np.testing.assert_array_equal(lt.dilate(mask, radius), x * x + y * y <= radius ** 2)

    def test_bridge_branches_and_what_hangs(self):
        stack, made = stack_of(bridge(), al.planar_layers(14.0, 0.2))
        branches = stack.branches()
        self.assertEqual([b['start'] for b in branches], [lt.BED_START, lt.BED_START, lt.MERGE])
        self.assertEqual(branches[2]['parents'], [0, 1])
        hanging = [r for r, _ in made if r['hanging_mm2'] > 0.5]
        self.assertEqual([r['layer'] for r in hanging], [50])           # the first of the beam
        self.assertAlmostEqual(hanging[0]['hanging_mm2'], (18 - 2 * 0.25) * 10, delta=4)
        places = stack.hanging_regions()
        self.assertEqual(len(places), 1)
        self.assertEqual(places[0]['low_mm'][2], 10)
        # the column under it reaches down to the bed
        self.assertAlmostEqual(stack.summary()['support_columns_cm3'], 17.5 * 10 * 10 / 1000,
                               delta=0.05)
        self.assertEqual(stack.summary()['support_on_model_cm3'], 0.0)

    def test_floating_island(self):
        mesh = solid((0, 8, 12, 20), (0, 10), (0, 4, 6),
                     lambda i, j, k: (i, k) in ((0, 0), (0, 1), (2, 1)))
        stack, _ = stack_of(mesh, al.planar_layers(6.0, 0.2))
        self.assertEqual(stack.summary()['floating_islands'], 1)
        self.assertEqual([b['start'] for b in stack.branches()], [lt.BED_START, lt.FLOATING])

    def test_leaning_post_is_one_branch(self):
        """Over the part that was not there below, the column of the raster holds older material."""
        mesh = solid((-4, 4), (-4, 4), (0, 16), lambda i, j, k: True)
        v = np.array(mesh.vertices)
        v[:, 0] += 0.375 * v[:, 2]
        mesh = trimesh.Trimesh(v, mesh.faces, process=False)
        planes = [al.BED] + [al.Plane(0.2 * k, -0.025 * k, 0.0) for k in range(1, 16)]
        rise = 0.2 * math.hypot(1.0, 0.375)
        planes += [al.Plane(3.0 + rise * k, -0.375, 0.0) for k in range(1, 21)]
        stack, made = stack_of(mesh, [al.TrialLayer(k, a, b) for k, (a, b)
                                      in enumerate(zip(planes, planes[1:]))])
        self.assertTrue(all(r['status'] == lt.OK for r, _ in made))
        self.assertEqual([(b['start'], b['islands']) for b in stack.branches()],
                         [(lt.BED_START, 35)])
        self.assertTrue(all(0 not in n['parents'] for n in stack.nodes[1:]))

    def test_support_angle(self):
        hang = {}
        for angle in (40, 55):
            mesh = trimesh.creation.box((20, 20, 10))
            v = np.array(mesh.vertices) + (0, 0, 5)
            v[:, 0] += v[:, 2] * math.tan(math.radians(angle))
            mesh = trimesh.Trimesh(v, mesh.faces, process=False)
            stack, _ = stack_of(mesh, al.planar_layers(10.0, 0.2))
            hang[angle] = stack.summary()['hanging_mm2']
        self.assertEqual(hang[40], 0.0)
        self.assertGreater(hang[55], 20.0)

    def test_thickness_out_of_range_is_told(self):
        layers = [al.TrialLayer(0, al.BED, al.Plane(0.2)),
                  al.TrialLayer(1, al.Plane(0.2), al.Plane(0.4, 0.02, 0.0))]
        stack, made = stack_of(plate_with_hole(), layers)
        self.assertNotIn('thickness', made[0][0])
        self.assertEqual(made[1][0]['thickness'], 'TOO_THIN')
        self.assertEqual(rs.verdict({**stack.summary(), 'stability_min_mm': 1.0}, 1.0)[-1],
                         'THICKNESS')

    def test_mass_and_stability(self):
        stack, made = stack_of(solid((0, 20), (0, 20), (0, 4), lambda i, j, k: True),
                               al.planar_layers(4.0, 0.2))
        centre = made[-1][0]['centre_of_mass']
        np.testing.assert_allclose(centre[:2], (0, 0), atol=0.2)
        self.assertAlmostEqual(stack.filament_mm * em.filament_area_mm2(1.75), stack.volume_mm3, 6)
        self.assertAlmostEqual(made[-1][0]['stability_mm'], 10.0, delta=0.3)


class MachineTests(unittest.TestCase):
    CORNERS = np.array([(-20.0, -15.0), (25.0, -15.0), (25.0, 18.0), (-20.0, 18.0)])

    def on(self, plane):
        return np.column_stack((self.CORNERS, plane.z(self.CORNERS)))

    def test_layer_agrees_with_the_engine(self):
        m = machine()
        for plane in (al.Plane(0.2), al.Plane(100.0, *al.slope_of(15.0, 200.0))):
            points = self.on(plane)
            answer = m.layer(plane, points)
            self.assertEqual(answer['status'], 'OK')
            self.assertGreater(answer['slack_mm'], 0.0)
            if not plane.tilt_deg:          # head cover 10 mm above the tip, 5 mm asked for
                self.assertAlmostEqual(answer['slack_mm'], 10 + 0.2 + m.clearance - 5, 9)
            states = [m.state(plane, p) for p in points]
            np.testing.assert_allclose([q[2:] for q in states], [answer['motors']] * 4, atol=1e-6)
            for a, b in zip(states, states[1:]):
                ev = m.engine.evaluate(m.engine.segment(a, b))
                self.assertEqual(ev.status, motion_5d.NO_DETECTED_VIOLATION)

    def test_tilt_limit_depends_on_the_height(self):
        m = machine()
        low, high = (m.layer(p, self.on(p))['status'] for p in (
            al.Plane(1.0, *al.slope_of(20.0, 90.0)), al.Plane(120.0, *al.slope_of(20.0, 90.0))))
        self.assertEqual((low, high), ('INFEASIBLE', 'OK'))

    def test_deposited_material_beside_the_head(self):
        m, plane = machine(), al.Plane(20.0)
        points = self.on(plane)
        far = m.head_gap(plane, points, np.array([(35.0, 0.0, 23.0)]))
        near = m.head_gap(plane, points, np.array([(27.0, 18.0, 21.0)]))
        tall = m.head_gap(plane, points, np.array([(35.0, 0.0, 35.0)]))
        self.assertAlmostEqual(far, 10.0 - 3.0 + m.clearance, delta=0.3)    # below the cover
        self.assertAlmostEqual(near, 1.0, delta=1e-6)                       # beside the nozzle
        self.assertEqual(tall, 0.0)                                         # inside the cover

    def test_between_layers(self):
        m = machine()
        a, b = al.Plane(40.0), al.Plane(40.2, *al.slope_of(0.2, 30.0))
        q0, q1 = m.state(a, self.on(a)[0]), m.state(b, self.on(b)[2])
        material = (np.array([-20.0, -15.0, 0.0]), np.array([25.0, 18.0, 40.0]))
        good = m.transition(q0, q1, material, 5.0)
        self.assertEqual(good['status'], 'OK')
        self.assertLess(good['turn_bound_mm'], 5.0)
        tight = m.transition(q0, q1, material, 0.05)
        self.assertEqual((tight['status'], tight['reason']),
                         ('UNRESOLVED', 'TURN_BOUND_ABOVE_LIFT'))

    def test_planner_leans_only_where_it_helps(self):
        mesh = ramp()
        samples = al.Samples(rps.prepare_mesh(mesh), POLICY.samples)
        layers, record = al.adaptive_planes(samples, machine(), POLICY)
        self.assertTrue(record['leans'])
        self.assertLess(record['overhang_planned_mm2'], 0.95 * record['overhang_still_mm2'])
        self.assertEqual((layers[0].lower, layers[0].upper), (al.BED, al.Plane(POLICY.step_mm)))
        self.assertGreater(max(l.upper.tilt_deg for l in layers), 3.0)
        leaning = max(layers, key=lambda l: l.upper.tilt_deg).upper
        self.assertGreater(leaning.normal[0], 0.0)              # towards the overhang
        for k, layer in enumerate(layers):
            d = layer.upper.above(samples.points)
            near = samples.points[np.abs(d) < 0.3]
            if len(near):
                h = layer.thickness(near - layer.upper.above(near)[:, None]
                                    * layer.upper.normal)
                self.assertGreater(h.min(), 0.1 - 1e-6)
                self.assertLess(h.max(), 0.3 + 1e-6)
        box = al.Samples(rps.prepare_mesh(trimesh.creation.box(
            (20, 20, 20), trimesh.transformations.translation_matrix((0, 0, 10)))), 5000)
        layers, record = al.adaptive_planes(box, machine(), POLICY)
        self.assertFalse(record['leans'])
        self.assertEqual(len(layers), 100)


class RegionTests(unittest.TestCase):
    def test_cells(self):
        mesh = plate_with_hole()
        volume = rs.Volume(np.asarray(mesh.vertices, dtype=float), np.asarray(mesh.faces), 0.5)
        self.assertAlmostEqual(volume.volume_mm3, mesh.volume, delta=0.02 * mesh.volume)
        self.assertEqual(len(np.unique(volume.components(np.zeros(len(volume), dtype=int)))), 1)
        twin = trimesh.util.concatenate([mesh, mesh])           # inside twice is inside
        again = rs.Volume(np.asarray(twin.vertices, dtype=float), np.asarray(twin.faces), 0.5)
        self.assertEqual(len(again), len(volume))

    def test_connected(self):
        label = rs.connected(np.array([0, 5, 2, 7]), np.array([1, 6, 1, 6]), 9)
        self.assertEqual(label.tolist(), [0, 0, 0, 3, 4, 5, 5, 5, 8])

    def test_split_at_the_merge(self):
        p = problem(bridge())
        root = p.root(rs.LEVEL)
        heights = p.events(root)
        self.assertEqual(len(heights), 1)
        self.assertTrue(8.0 < heights[0] < 10.0)
        parts = p.split(root, heights[0])
        self.assertEqual(len(parts), 3)
        self.assertEqual(sum(len(r.cells) for r in parts), len(p.volume))
        below, contact = p.stands_on(parts)
        top = next(k for k, r in enumerate(parts) if r.start != al.BED)
        self.assertEqual(sorted(below[top]), [k for k in range(3) if k != top])
        self.assertGreater(contact[:, top].sum(), 100.0)
        self.assertEqual(len(p.split(root, 12.0)), 2)
        self.assertEqual(p.split(root, 20.0), rs.NO_SEPARATION)

    def test_every_region_has_its_own_layers_between_its_boundaries(self):
        p = problem(bridge())
        root = p.root(rs.LEVEL)
        parts = p.split(root, 9.0)
        for r in parts:
            layers = p.layers(r)
            self.assertEqual(layers[0].lower, r.start)
            if r.end is not None:
                self.assertEqual(layers[-1].upper, r.end)
            for a, b in zip(layers, layers[1:]):
                self.assertEqual(a.upper, b.lower)
        self.assertNotEqual(len(p.layers(parts[0])), len(p.layers(parts[2])))

    def test_infeasible_plans_are_refused_with_the_reason(self):
        p = problem(bridge())
        whole = p.evaluate(rs.Plan([p.root(rs.LEVEL)], []))
        self.assertTrue(whole.feasible)
        missing = p.root(rs.LEVEL)
        missing.cells = missing.cells[:-5]
        plan = p.evaluate(rs.Plan([missing], []))
        self.assertEqual((plan.feasible, plan.reasons), (False, [rs.COVERAGE]))
        parts = p.split(p.root(rs.LEVEL), 9.0)
        doubled = p.evaluate(rs.Plan(parts + [parts[0]], []))
        self.assertIn(rs.COVERAGE, doubled.reasons)
        top = next(r for r in parts if r.start != al.BED)
        loose = rs.Region(top.cells, al.Plane(9.5), top.end, top.family, top.kind)
        plan = p.evaluate(rs.Plan([r for r in parts if r is not top] + [loose], []))
        self.assertIn(rs.INTERFACE, plan.reasons)
        thick = p.root(rs.LEVEL)
        thick.cache.update(layers=al.layers_of([al.BED] + [al.Plane(h) for h in
                                                           np.arange(1, 15) * 1.0]),
                           family=thick.family)
        self.assertIn(rs.THICKNESS, p.evaluate(rs.Plan([thick], [])).reasons)

    def test_a_finished_tower_is_in_the_way_of_the_head(self):
        mesh = solid((0, 8, 14, 22), (0, 10), (0, 30), lambda i, j, k: i != 1)
        p = problem(mesh)
        root = p.root(rs.LEVEL)
        key = np.zeros(len(p.volume), dtype=int)
        label = p.volume.components(key)
        towers = [rs.Region(np.flatnonzero(label == k), al.BED, None, root.family, rs.LEVEL)
                  for k in np.unique(label)]
        plan = rs.Plan(towers, [])
        p.evaluate(plan)
        by_ahead = {o['ahead_mm']: o['reason'] for o in plan.orders}
        self.assertIsNone(by_ahead[0.0])
        self.assertEqual(by_ahead[rs.SEQUENTIAL], rs.DEPOSITED)
        self.assertTrue(plan.feasible)
        self.assertIsNotNone(plan.metrics['ahead_mm'])

    def test_leaning_boundary_is_not_in_the_way(self):
        p = problem(solid((0, 30), (0, 20), (0, 30), lambda i, j, k: True))
        leaning = al.Family((0.0, 0.0), [1, 30], [(0.0, 0.0), (0.1, 0.05)])
        root = p.root(rs.LEVEL)
        root.family = leaning
        whole = p.evaluate(rs.Plan([root], []))
        self.assertTrue(whole.feasible, whole.reasons)
        for height in (12.3, 17.77):
            halves = p.evaluate(rs.Plan(p.split(root, height), []))
            self.assertEqual(len(halves.regions), 2)
            self.assertTrue(halves.feasible, halves.reasons)

    def test_leaning_toolpath_covers_the_model(self):
        mesh = solid((0, 30), (0, 20), (0, 12), lambda i, j, k: True)
        family = al.Family((0.0, 0.0), [0.2, 8.0], [(0.0, 0.0), (0.04, 0.02)])
        top = al.top_of(family, np.asarray(mesh.vertices))
        layers = al.layers_of([al.BED] + family.planes(0.2, top, 0.2), family.axis)
        stack, made = stack_of(mesh, layers)
        self.assertEqual({r['status'] for r, _ in made} - {lt.OK, lt.EMPTY}, set())
        s = stack.summary()
        self.assertAlmostEqual(s['section_volume_cm3'] * 1000, mesh.volume,
                               delta=0.02 * mesh.volume)
        self.assertEqual((s['hanging_mm2'], s['floating_islands']), (0.0, 0))
        self.assertEqual(s['thickness_out_of_range'], 0)

    def test_search_keeps_the_best_and_the_refused(self):
        mesh = solid((0, 8, 22, 30), (0, 10), (0, 3, 30), lambda i, j, k: k == 0 or i != 1)
        p = problem(mesh)
        found = rs.search(p)
        best = found['best']
        self.assertTrue(best.feasible)
        self.assertGreater(len(best.regions), 1)                # less travel than layer by layer
        self.assertLess(best.metrics['travel_mm'], found['planar'].metrics['travel_mm'])
        self.assertEqual(best.price, min(c.price for c in found['ranking']))
        ops = {e['op'] for e in found['log']}
        self.assertLessEqual({rs.KEEP, rs.SPLIT}, ops)
        refused = [o for e in found['log'] for o in e.get('orders', []) if o['reason']]
        self.assertTrue(refused)                                # a whole tower first
        built = {}
        for k, first, stop in best.blocks:
            self.assertEqual(built.get(k, 0), first)            # nothing left out, in order
            for j in best.below[k]:
                self.assertEqual(built.get(j), len(p.layers(best.regions[j])))
            built[k] = stop
        self.assertEqual(built, {k: len(p.layers(r)) for k, r in enumerate(best.regions)})

    def test_regional_toolpath_covers_the_model(self):
        mesh = solid((0, 8, 38, 46), (0, 10), (0, 3, 12), lambda i, j, k: k == 0 or i != 1)
        p = problem(mesh)
        parts = p.split(p.root(rs.LEVEL), p.events(p.root(rs.LEVEL))[0])
        plan = p.evaluate(rs.Plan(parts, []))
        self.assertTrue(plan.feasible)
        lookup = rs.RegionLookup.of(p.volume, plan)
        stack = lt.Stack(*np.asarray(mesh.bounds), SETTINGS, POLICY)
        for k, first, stop in plan.blocks:
            r = plan.regions[k]
            for layer in p.layers(r)[first:stop]:
                g = geometry(mesh, layer, region=k + 1,
                             belongs=lambda x, r=r: lookup.ids(x, r.start, r.end))
                record, _ = stack.add(layer, g, k + 1)
                self.assertEqual(record['status'], lt.OK)
        s = stack.summary()
        self.assertAlmostEqual(s['section_volume_cm3'] * 1000, mesh.volume,
                               delta=0.005 * mesh.volume)
        self.assertEqual(s['floating_islands'], 0)
        self.assertEqual(s['region_transitions'], len(plan.blocks) - 1)
        self.assertEqual(rs.verdict({**s, 'machine_infeasible': 0}, mesh.volume), [])

    def test_lookup_near_a_boundary(self):
        p = problem(bridge())
        parts = p.split(p.root(rs.LEVEL), 9.0)
        lookup = rs.RegionLookup.of(p.volume, rs.Plan(parts, []))
        for k, r in enumerate(parts):
            z = 9.05 if r.start != al.BED else 8.95
            x = p.volume.points[r.cells].mean(axis=0)[0] if r.start == al.BED else -12.0
            got = lookup.ids(np.array([[x, 0.0, z]]), r.start, r.end)
            self.assertEqual(int(got[0]), k + 1)

    def test_verdict(self):
        good = {'layers_unresolved': 0, 'section_volume_cm3': 1.0, 'lost_islands': 0,
                'thickness_out_of_range': 0, 'floating_islands': 0, 'hanging_mm2': 0.0,
                'machine_infeasible': 0, 'transitions_bad': 0, 'stability_min_mm': 3.0}
        self.assertEqual(rs.verdict(good, 1000.0), [])
        for key, value, reason in (('layers_unresolved', 1, 'UNRESOLVED_SECTIONS'),
                                   ('section_volume_cm3', 0.9, rs.COVERAGE),
                                   ('section_volume_cm3', 1.1, rs.COVERAGE),
                                   ('hanging_mm2', 50.0, 'SUPPORT_NEEDED'),
                                   ('floating_islands', 1, 'SUPPORT_NEEDED'),
                                   ('machine_infeasible', 2, 'MACHINE'),
                                   ('transitions_bad', 1, 'TRANSITION'),
                                   ('stability_min_mm', -1.0, 'UNSTABLE')):
            self.assertEqual(rs.verdict({**good, key: value}, 1000.0), [reason])
        # A surface that does not close has no volume: unknown, not a coverage failure.
        self.assertEqual(rs.verdict(good, None), [rs.VOLUME_UNKNOWN])


class StrategyKnowledgeTests(unittest.TestCase):
    RUN = {'profile': 'config-v1.2', 'code': {}, 'layer_policy': POLICY.to_json(),
           'layer_policy_sha256': POLICY.sha256(), 'path_settings': SETTINGS.to_json(),
           'path_settings_sha256': SETTINGS.sha256()}
    PLAN = {'model': 'm.stl', 'model_file_sha256': 'a' * 64, 'original_geometry_sha256': 'b' * 64,
            'geometry': {'mode': 'robust', 'prepared_geometry_sha256': 'c' * 64},
            'orientation': {'matrix': np.eye(4).tolist()},
            'adaptive': {'leans': False, 'refusals': [], 'overhang_still_mm2': 12.0},
            'regions': {'policy': COARSE.to_json(), 'policy_sha256': COARSE.sha256(),
                        'cell_mm': 0.5, 'tried': [], 'log': [
                            {'level': 0, 'op': rs.KEEP, 'feasible': True, 'reasons': []},
                            {'level': 1, 'op': rs.SPLIT, 'feasible': False,
                             'reasons': [rs.DEPOSITED]},
                            {'level': 1, 'op': rs.KEEP, 'feasible': True, 'reasons': []}]}}
    RESULT = {'way': 'PLANAR', 'folder': 'vizszintes', 'accepted': False,
              'reasons': ['UNRESOLVED_SECTIONS'], 'summary': {'layers': 3}, 'support_places': [],
              'unresolved': [{'layer': 2, 'height_mm': 0.6, 'codes': ['SELF_INTERSECTION'],
                              'box': None, 'region': 0}],
              'verification': {'rows': 9, 'rows_expected': 9, 'problems': 0, 'beads_checked': 5,
                               'filament_end_mm': 5.0, 'filament_expected_mm': 5.0,
                               'poses_checked': 5, 'beads_inside_the_model': 5,
                               'largest_distance_from_the_tip_plane_mm': 1e-9}}

    def test_refused_strategies_are_kept_with_their_conditions(self):
        items = sk.observations(self.PLAN, [self.RESULT], self.RUN)
        self.assertEqual([i['outcome'] for i in items],
                         [sk.LEVEL, sk.FEASIBLE, sk.REJECTED, sk.REJECTED, sk.UNRESOLVED])
        split = items[2]
        self.assertEqual(split['evidence']['reasons'], [rs.DEPOSITED])
        self.assertEqual(split['evidence']['conditions']['profile'], 'config-v1.2')
        self.assertEqual(split['policy_sha256'], COARSE.sha256())
        self.assertEqual((items[4]['layer'], items[4]['slice_z_mm']), (2, 0.6))

    def test_only_toolpaths_that_were_read_back_are_stored(self):
        for change in ({'problems': 1}, {'rows': 8}, {'filament_end_mm': 5.1},
                       {'poses_checked': 0}, {'largest_distance_from_the_tip_plane_mm': 0.1}):
            bad = {**self.RESULT, 'verification': {**self.RESULT['verification'], **change}}
            self.assertFalse(sk.verified(bad))
            kinds = [i['evidence']['kind'] for i in sk.observations(self.PLAN, [bad], self.RUN)]
            self.assertNotIn('toolpath', kinds)
        self.assertFalse(sk.verified({'verification': None}))

    def test_collect_once(self):
        with tempfile.TemporaryDirectory() as folder:
            store = gk.GeometryKnowledgeStore(Path(folder) / 'k.sqlite')
            try:
                first, again = (sk.collect(store, self.PLAN, [self.RESULT], self.RUN,
                                           source_ref=name) for name in ('one', 'two'))
                self.assertEqual((first['observations_added'], again['observations_added']),
                                 (5, 0))
                self.assertEqual(store.counts()['rules'], 3)
                self.assertEqual(store.counts()['parameter_sets'], 3)
                kept = store.find(rule_id=rs.VERSION, outcome=sk.REJECTED)
                self.assertEqual(len(kept), 1)
            finally:
                store.close()


if __name__ == '__main__':
    unittest.main()
