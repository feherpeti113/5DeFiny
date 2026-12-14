"""SLICE-TRIAL-02 extension: bead groups deposited when they are ready
(core.slicing.bead_scheduling).

Shapes whose answer is known by construction: towers far apart and beside each other, a beam on
two legs, a slab over a gap, a stepped block; the infill grid against the MATH-05 kernel.
"""
import math
import unittest

import numpy as np
import trimesh

from core.slicing import adaptive_layers as al
from core.slicing import bead_scheduling as bs
from core.slicing import geometry_normalization as gn
from core.slicing import layer_toolpath as lt
from core.slicing import planar_infill
from core.slicing import region_slicing as rs
from core.slicing.test_layer_regions import (POLICY, SETTINGS, bridge, geometry, machine,
                                             plate_with_hole, problem, solid)

REACH = bs.Reach(1.0 + 5.0 + 1.0, (21.0, 31.0), 4.0, 44.0)


def towers(gap, height=3.0, base=1.0):
    """A plate and two towers 8 × 10 on it, ``gap`` mm apart."""
    return solid((0, 8, 8 + gap, 16 + gap), (0, 10), (0, base, height),
                 lambda i, j, k: k == 0 or i != 1)


def units_for(mesh, height, swap=None):
    layers = al.planar_layers(height, 0.2)
    made = [geometry(mesh, l) for l in layers]
    if swap:
        for k, g in swap.items():
            made[k] = g
    return bs.units_of([(1, l, g) for l, g in zip(layers, made)]), layers


def scheduled(mesh, height, ahead=40.0, with_machine=False, policy=None, stack_type=None,
              swap=None):
    policy = bs.BeadPolicy() if policy is None else policy
    units, layers = units_for(mesh, height, swap)
    low, high = np.asarray(mesh.bounds)
    bs.dependencies(units, low, high, SETTINGS, POLICY)
    reach = bs.Reach.of(machine(), policy.margin_mm) if with_machine else REACH
    stack = (stack_type or bs.BeadStack)(low, high, SETTINGS, POLICY,
                                         machine() if with_machine else None, policy, reach)
    s = bs.Scheduler(units, SETTINGS, POLICY, policy, reach, ahead, stack)
    result = s.run(gn.contour_tolerance(np.asarray(mesh.bounds)))
    return units, stack, s, result, layers


def positions(scheduler):
    return {e['unit']: k for k, e in enumerate(scheduler.order)}


class LocalHeightTests(unittest.TestCase):
    def test_flat_face_is_a_boundary_and_walls_get_thick_layers(self):
        mesh = solid((0, 10, 20), (0, 10), (0, 3.07, 9), lambda i, j, k: k == 0 or i == 0)
        p = problem(mesh)
        root = p.root(rs.LEVEL)
        layers, record = bs.local_layers(p, root, SETTINGS)
        tops = [l.upper.height for l in layers]
        self.assertTrue(any(abs(h - 3.07) < 1e-9 for h in tops), tops)
        t = np.array([l.nominal_mm for l in layers])
        self.assertGreaterEqual(t.min(), 0.1 - 1e-9)
        self.assertLessEqual(t.max(), 0.3 + 1e-9)
        self.assertAlmostEqual(tops[-1], 9.0, places=6)
        self.assertLess(len(layers), len(al.planar_layers(9.0, 0.2)))
        self.assertEqual(record['flat_faces_mm'], [3.07])

    def test_slanted_faces_keep_the_staircase_of_the_uniform_layers(self):
        cone = trimesh.creation.cone(radius=10, height=12, sections=64)
        p = problem(cone)
        root = p.root(rs.LEVEL)
        layers, _ = bs.local_layers(p, root, SETTINGS)
        mine = bs.staircase(p, root, layers)
        uniform = bs.staircase(p, root, al.planar_layers(12.0, 0.2))
        self.assertLessEqual(mine['max_mm'], uniform['max_mm'] + 1e-9)
        self.assertGreater(uniform['max_mm'], 0.1)

    def test_vertical_walls_alone_take_the_thickest_layers(self):
        cylinder = trimesh.creation.cylinder(radius=8, height=10, sections=64)
        cylinder.apply_translation((0, 0, 5))
        p = problem(cylinder)
        layers, record = bs.local_layers(p, p.root(rs.LEVEL), SETTINGS)
        t = np.array([l.nominal_mm for l in layers[1:]])
        self.assertGreater(t.min(), 0.28)
        self.assertEqual(record['target_staircase_mm'], bs.BeadPolicy().staircase_floor_mm)

    def test_walls_off_vertical_by_noise_take_the_thickest_layers(self):
        # walls 0.05° off vertical: their staircase is noise (0.3 mm × sin 0.05° < 0.001 mm);
        # without the floor the target would be that noise and every layer one step thin
        cylinder = trimesh.creation.cylinder(radius=8, height=10, sections=64)
        cylinder.apply_transform(trimesh.transformations.rotation_matrix(
            math.radians(0.05), (1, 0, 0)))
        cylinder.apply_translation((0, 0, -cylinder.bounds[0][2]))
        p = problem(cylinder)
        root = p.root(rs.LEVEL)
        layers, record = bs.local_layers(p, root, SETTINGS)
        t = np.array([l.nominal_mm for l in layers[1:]])
        self.assertGreater(t.min(), 0.28)
        self.assertLess(len(layers), len(al.planar_layers(10.0, 0.2)) * 0.75)
        mine = bs.staircase(p, root, layers)
        self.assertLessEqual(mine['max_mm'], bs.BeadPolicy().staircase_floor_mm + 1e-9)
        self.assertGreater(mine['max_mm'], 0.0)

    def test_regions_keep_their_boundaries(self):
        mesh = towers(20.0, height=8.0, base=2.0)
        p = problem(mesh)
        root = p.root(rs.LEVEL)
        parts = p.split(root, p.events(root)[0])
        upper = [r for r in parts if r.start != al.BED]
        self.assertTrue(upper)
        for r in parts:
            layers, _ = bs.local_layers(p, r, SETTINGS)
            if r.start != al.BED:
                self.assertEqual(layers[0].lower, r.start)
            if r.end is not None:
                self.assertEqual(layers[-1].upper, r.end)
            t = np.array([l.nominal_mm for l in layers])
            self.assertGreaterEqual(t.min(), 0.1 - 1e-9)
            self.assertLessEqual(t.max(), 0.3 + 1e-9)


class InfillTests(unittest.TestCase):
    def test_grid_lines_are_those_of_the_kernel(self):
        mesh = plate_with_hole()
        mesh.apply_translation(-np.asarray(mesh.bounds).mean(axis=0) * (1, 1, 0))
        g = geometry(mesh, al.planar_layers(2.0, 0.2)[3])
        tolerance = gn.contour_tolerance(np.asarray(mesh.bounds))
        bounds = np.array([[-40.0, -40.0, 0.0], [40.0, 40.0, 2.0]])     # turned about (0, 0)
        for angle in (0.0, 90.0):
            a = math.radians(angle)
            turn = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
            low = min(float((np.asarray(r) @ turn.T)[:, 1].min()) for r in g['inner'])
            kernel = np.array(planar_infill.infill_lines(
                g['inner'], bounds, 2.0, tolerance, a, 0.4, False, validate=False))
            mine = bs.phase_lines(g['inner'], 2.0, angle, (low + 0.4) % 2.0, 0.4, tolerance)
            self.assertEqual(mine.shape, kernel.shape)
            np.testing.assert_allclose(mine, kernel, atol=1e-9)

    def test_stacked_infill_lies_on_beads(self):
        mesh = solid((0, 20), (0, 20), (0, 2), lambda i, j, k: True)
        units, stack, s, _, layers = scheduled(mesh, 2.0)
        choices = [s.choice[u.id] for u in units if u.id in s.choice]
        self.assertTrue(all(c['run'] <= bs.BeadPolicy().same_direction_max for c in choices))
        for a, b in zip(choices[1:], choices[2:]):
            if b['run'] > 1:
                self.assertEqual((a['angle'], a['phase']), (b['angle'], b['phase']))
                self.assertGreater(b['supported'], 0.9)
            else:
                self.assertNotEqual(a['angle'], b['angle'])
        mine = stack.summary()
        level = lt.Stack(*np.asarray(mesh.bounds), SETTINGS, POLICY)
        for l in layers:
            level.add(l, geometry(mesh, l))
        other = level.summary()
        share = mine['infill_on_beads_mm'] / mine['infill_mm']
        self.assertGreater(share, 0.7)
        self.assertGreater(share, other['infill_on_beads_mm'] / other['infill_mm'] + 0.2)
        self.assertEqual(mine['bridges_too_long'], 0)


class GraphTests(unittest.TestCase):
    def test_beam_stands_on_both_legs(self):
        mesh = bridge(span=8.0, legs=2.0)
        units, _ = units_for(mesh, 6.0)
        bs.dependencies(units, *np.asarray(mesh.bounds), SETTINGS, POLICY)
        first_beam = [u for u in units if u.ok and abs(u.layer.lower.height - 2.0) < 1e-9]
        self.assertEqual(len(first_beam), 1)
        parents = first_beam[0].parents
        self.assertEqual(sorted(k for k, _ in parents.values()), [bs.SUPPORT, bs.SUPPORT])
        self.assertEqual({units[p].layer.upper.height for p in parents}, {2.0})
        summary = bs.graph_summary(units)
        self.assertEqual((summary['merges'], summary['on_bed'], summary['floating']), (1, 2, 0))
        for u in units:
            for p in u.parents:
                self.assertLess(units[p].top, u.top)

    def test_slab_over_a_gap_waits_for_what_is_under_it(self):
        mesh = solid((0, 10), (0, 10), (0, 2, 4, 6), lambda i, j, k: k != 1)
        units, _ = units_for(mesh, 6.0)
        bs.dependencies(units, *np.asarray(mesh.bounds), SETTINGS, POLICY)
        first = min((u for u in units if u.ok and u.layer.lower.height >= 4.0 - 1e-9),
                    key=lambda u: u.top)
        placeholders = [p for p, (kind, _) in first.parents.items() if kind == bs.ORDER]
        self.assertEqual(len(placeholders), 1)          # the empty layer just below it
        self.assertFalse(units[placeholders[0]].ok)
        (p, (kind, area)), = [(p, v) for p, v in first.parents.items() if v[0] != bs.ORDER]
        self.assertEqual(kind, bs.SHADOW)
        self.assertAlmostEqual(units[p].layer.upper.height, 2.0)
        self.assertGreater(area, 50.0)

    def test_unresolved_layer_keeps_its_place(self):
        bad = {'status': lt.UNRESOLVED, 'tried': [{'share': 0.5, 'code': 'SELF_INTERSECTION'}],
               'box': None}
        mesh = solid((0, 10), (0, 10), (0, 2), lambda i, j, k: True)
        units, stack, s, _, _ = scheduled(mesh, 2.0, swap={4: bad})
        hole = next(u for u in units if not u.ok)
        self.assertEqual([k for k, _ in hole.parents.values()], [bs.ORDER])
        after = [u for u in units if hole.id in u.parents]
        self.assertEqual(len(after), 1)
        self.assertGreater(after[0].across, 0.19)
        at = positions(s)
        self.assertLess(at[next(iter(hole.parents))], at[hole.id])
        self.assertLess(at[hole.id], at[after[0].id])
        summary = stack.summary()
        self.assertEqual(summary['layers_unresolved'], 1)
        self.assertIn('UNRESOLVED_SECTIONS', bs.verdict(summary, mesh.volume))


class ScheduleTests(unittest.TestCase):
    def test_far_towers_go_up_one_after_the_other(self):
        mesh = towers(40.0)
        units, stack, s, result, _ = scheduled(mesh, 3.0, ahead=40.0)
        at = positions(s)
        self.assertEqual(sorted(at), [u.id for u in units])             # each unit once
        for u in units:
            for p in u.parents:
                self.assertLess(at[p], at[u.id])
        self.assertLessEqual(result['labels'].get(bs.SWITCH, 0), 2)
        # the first tower goes up 2 mm above the foot of the other: 9 whole layers ahead,
        # not under the head of the other tower, so never over a neighbour
        self.assertEqual(result['labels'].get(bs.ADVANCE, 0), 9)
        self.assertAlmostEqual(result['advance_max_mm'], 1.8)
        self.assertEqual(result['over_neighbour_max_mm'], 0.0)
        self.assertEqual(result['splits_apart'], 1)
        _, level, _, layered, _ = scheduled(mesh, 3.0, ahead=0.0)
        self.assertGreater(layered['labels'].get(bs.MERGE, 0), 5)
        # between units: one crossing of the 40 mm gap against one in every tower layer (MERGE)
        between = [sum(k.get('transition_xy_mm', 0.0) for k in st.records)
                   for st in (stack, level)]
        self.assertGreaterEqual(between[1], layered['labels'][bs.MERGE] * 40.0)
        self.assertLess(between[0], between[1] / 4)
        self.assertLess(stack.summary()['travel_mm'], level.summary()['travel_mm'] - 8 * 40.0)

    def test_towers_beside_the_nozzle_stay_level(self):
        _, _, s, result, _ = scheduled(towers(4.0), 3.0, ahead=40.0)
        self.assertNotIn(bs.ADVANCE, result['labels'])
        self.assertLessEqual(max(e['advance_mm'] for e in s.order), 1e-6)
        self.assertLessEqual(max(e['over_neighbour_mm'] for e in s.order), 1e-6)
        self.assertEqual(result['forced'], 0)

    def test_dry_runs_choose_the_cheapest(self):
        mesh = towers(40.0)
        units, _ = units_for(mesh, 3.0)
        bs.dependencies(units, *np.asarray(mesh.bounds), SETTINGS, POLICY)
        dry, _ = bs.dry_runs(units, SETTINGS, POLICY, bs.BeadPolicy(), REACH)
        seconds = [d['estimated_between_s'] for d in dry]
        self.assertEqual(seconds, sorted(seconds))
        self.assertEqual({d['ahead_mm'] for d in dry}, set(bs.BeadPolicy().ahead_mm))
        self.assertGreater(seconds[-1], seconds[0])

    def test_backtrack_learns_the_order(self):
        mesh = towers(40.0)
        units, _, plain, _, _ = scheduled(mesh, 3.0, ahead=40.0)
        at = positions(plain)
        on_tower = [u for u in units if u.ok and abs(u.centre[0]) > 10]
        side = np.sign(min(on_tower, key=lambda u: at[u.id]).centre[0])   # tower built first
        # the second tower's layer 5 is found to need going before the first tower's layer 7
        late = next(u.id for u in on_tower if np.sign(u.centre[0]) != side and u.layer.index == 5)
        early = next(u.id for u in on_tower if np.sign(u.centre[0]) == side and u.layer.index == 7)
        self.assertLess(at[early], at[late])

        class Stack(bs.BeadStack):
            fired = False

            def check(self, unit, path):
                out = super().check(unit, path)
                if unit.id == late and not self.fired and early in self.hull_owner:
                    Stack.fired = True
                    out.update(machine='INFEASIBLE', machine_reason='DEPOSITED_MATERIAL',
                               offenders=[early])
                return out
        policy = bs.BeadPolicy(snapshot_every=2, snapshots=40)
        units, stack, s, result, _ = scheduled(mesh, 3.0, ahead=40.0, policy=policy,
                                               stack_type=Stack)
        self.assertTrue(Stack.fired)
        self.assertEqual(len(result['backtracks']), 1)
        self.assertEqual(result['learned_edges'], [[late, early]])
        at = positions(s)
        self.assertLess(at[late], at[early])
        self.assertEqual(sorted(at), [u.id for u in units])
        self.assertEqual(stack.summary()['machine_infeasible'], 0)
        self.assertEqual(len(stack.records), len(units))

    def test_machine_is_asked_about_every_unit(self):
        mesh = towers(40.0, height=2.0, base=1.0)
        units, stack, s, result, _ = scheduled(mesh, 2.0, ahead=40.0, with_machine=True)
        summary = stack.summary()
        self.assertEqual(summary['machine_ok'], sum(u.ok for u in units))
        self.assertEqual(summary['transitions_bad'], 0)
        self.assertGreaterEqual(summary['ways'].get(bs.LIFT, 0), 1)      # back over a tower
        self.assertGreater(summary['ways'].get(bs.HOP, 0), 5)
        self.assertEqual(bs.verdict(summary, mesh.volume), [])


class JudgeTests(unittest.TestCase):
    def test_spans(self):
        held = np.array([1, 0, 0, 1, 1, 0, 1, 0, 0, 0, 0, 0, 1], dtype=bool)
        bead = np.array([0, 0, 0, 0, 1, 1, 1, 2, 2, 2, 3, 3, 3])
        weight = np.full(len(held), 0.5)
        bridges, loops = bs.spans(held, weight, bead, np.array([False, True, True, False]))
        # open bead 0: one inner stretch; loop 1 across its seam? no: one inner stretch;
        # loop 2 held nowhere; open bead 3: a stretch from its start, held at its other end
        self.assertEqual(sorted(bridges.tolist()), [0.5, 1.0, 1.0])
        self.assertEqual(loops.tolist(), [1.5])
        held = np.array([0, 1, 1, 0], dtype=bool)
        bridges, loops = bs.spans(held, np.full(4, 1.0), np.zeros(4, dtype=int), np.array([True]))
        self.assertEqual((bridges.tolist(), loops.tolist()), ([2.0], []))  # across the seam

    def test_beam_over_the_gap_is_too_long(self):
        mesh = bridge(span=8.0, legs=2.0)
        _, stack, _, _, _ = scheduled(mesh, 6.0)
        summary = stack.summary()
        self.assertGreater(summary['bridges_too_long'], 0)
        self.assertGreater(summary['bridge_max_mm'], 7.0)
        reasons = bs.verdict(summary, mesh.volume)
        self.assertIn('BEAD_SPANS', reasons)
        self.assertIn('SUPPORT_NEEDED', reasons)

    def test_going_back_restores_the_stack(self):
        mesh = towers(40.0)
        units, _ = units_for(mesh, 3.0)
        low, high = np.asarray(mesh.bounds)
        bs.dependencies(units, low, high, SETTINGS, POLICY)
        policy = bs.BeadPolicy()
        stack = bs.BeadStack(low, high, SETTINGS, POLICY, None, policy, REACH)
        s = bs.Scheduler(units, SETTINGS, POLICY, policy, REACH, 40.0, stack)
        s.tolerance = gn.contour_tolerance(np.asarray(mesh.bounds))

        def step():
            g, op, most = s.pick()
            u = units[g]
            path, choice = s.path(u) if u.ok else (None, None)
            s.commit(g, path, choice, stack.check(u, path) if path is not None else None, op,
                     most)
        for _ in range(12):
            step()
        snap, before = stack.snapshot(), stack.summary()
        top = stack.top.copy()
        for _ in range(9):
            step()
        self.assertNotEqual(stack.summary()['units'], before['units'])
        stack.restore(snap)
        self.assertEqual(stack.summary(), before)
        np.testing.assert_array_equal(stack.top, top)


if __name__ == '__main__':
    unittest.main()
