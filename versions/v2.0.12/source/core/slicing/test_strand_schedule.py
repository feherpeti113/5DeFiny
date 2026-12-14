"""STRAND-02: strand scheduling and generational optimisation (core.slicing.strand_schedule).

Expected values come from shapes whose answer is known by construction (offset beads, a
missing layer, a loop that overhangs on two sides, a tower that turns to 2°), from the older
kernels the new code must agree with (sg.conventional_execution, StrandGraph.check_order,
M17 admissible, bead_scheduling.units_of / dependencies / dry_runs / Scheduler, machine_dynamics
trapezoid) or from quantities recomputed here from the strand points; never only from the new
module.
"""
from functools import lru_cache
import math
import unittest

import numpy as np

from core.learning import global_route
from core.machine import machine_dynamics as mdyn
from core.slicing import adaptive_layers as al
from core.slicing import bead_scheduling as bs
from core.slicing import layer_toolpath as lt
from core.slicing import strand_graph as sg
from core.slicing import strand_orientation as so
from core.slicing import strand_schedule as ss
from core.slicing import test_strand_integration as si
from core.slicing.test_layer_regions import solid
from core.slicing.test_strand_integration import (UP, angle, bead, closure, evaluator, graph_of,
                                                  model_of, planar_steps, unit_normal)

STEP = si.GraphTests.STEP               # (module import: its TestCase is not collected here)
LEAN_SLOPE = 0.035                       # the right tower turns from level to atan(0.035)


# ------------------------------------------------------------------ fixtures
def dynamics():
    return mdyn.load_dynamics(evaluator().machine.engine.profile)


def rows_of(found):
    return {k: [c.to_json() for c in v] for k, v in found.items()}


@lru_cache(maxsize=None)
def step_case():
    model = model_of(STEP, planar_steps(1.2))
    sg.build_graph(model)
    return model, rows_of(sg.attach_orientations(model, evaluator()))


@lru_cache(maxsize=None)
def lean_case():
    """Two towers 3 mm high, sliced from the plate: the left one level, the right one turning
    from level (0.6 mm) to 2.0° (1.6 mm) about its own axis – every strand 0.17–0.23 mm thick –
    the steps of both interleaved by height. Two regions, seven qualified orientations."""
    mesh = solid((0, 8, 20, 28), (0, 10), (0, 3.0), lambda i, j, k: i != 1)
    left = al.layers_of([al.Plane(0.2 * k) for k in range(11)])
    family = al.Family((10.0, 0.0), [0.6, 1.6], [(0.0, 0.0), (-LEAN_SLOPE, 0.0)])
    right = al.layers_of(family.planes(0.0, 2.2, 0.2))
    steps = sorted([(1, layer, {'kind': 'LEVEL'}) for layer in left]
                   + [(2, layer, {'kind': 'LEANING'}) for layer in right],
                   key=lambda t: (t[1].index, t[0]))
    model = model_of(mesh, steps, belongs=lambda label: (lambda p: np.where(p[:, 0] > 0, 2, 1)))
    sg.build_graph(model)
    return mesh, model, rows_of(sg.attach_orientations(model, evaluator()))


def context(model, rows, **params):
    cache = ss.StaticCache(model, rows, evaluator(), dynamics(), ss.ScheduleParams(**params))
    plan = ss.UnitPlan(cache)
    roots = {m: ss.schedule_mode(cache, plan, m) for m in ss.MODES}
    return cache, plan, roots


def hand_cache(model, rows=None):
    """A static cache of hand-made strands (no layers): nominal orientations of their normal."""
    ev = evaluator()
    if rows is None:
        rows = {sid: [c.to_json() for c in ev.candidates(sid, s.points, s.normals[0], None)]
                for sid, s in model.strands.items()}
    return ss.StaticCache(model, rows, ev, dynamics())


def offset_beads():
    """Q on the plate; Q' on Q (62.5 %); R floating; C on R and Q' (100 %, 62.5 % on Q'
    alone); D only on R (75 %); E on D; F on C."""
    named = {
        'Q': bead([(-3, 0.3), (3, 0.3)], 0.2, tag='Q'),
        "Q'": bead([(-3, 0.15), (3, 0.15)], 0.4, tag="Q'"),
        'R': bead([(-3, -0.15), (3, -0.15)], 0.4, tag='R'),
        'C': bead([(-2.5, 0.0), (-0.5, 0.0)], 0.6, tag='C'),
        'D': bead([(0.5, -0.25), (2.5, -0.25)], 0.6, tag='D'),
        'E': bead([(0.7, -0.25), (2.3, -0.25)], 0.8, tag='E'),
        'F': bead([(-2.3, 0.0), (-0.7, 0.0)], 0.8, tag='F')}
    model = graph_of(*named.values())
    return model, {n: s.strand_id for n, s in named.items()}


def unit_sequence(cache, order):
    out = []
    for k in order:
        key = cache.unit_keys[cache.unit[k]]
        if not out or out[-1] != key:
            out.append(key)
    return out


def bead_scheduling_order(model, mesh, reach):
    """The unit order of bead_scheduling's own pipeline (its dependencies, its dry runs)."""
    labels = {rid: k for k, rid in enumerate(sorted(model.regions))}
    geoms = [model.geometry.get(sid) or {'status': model.sections[sid].status, 'tried': []}
             for _, _, sid in model.steps]
    units = bs.units_of([(labels[rid], model.trial_layers[lid], g)
                         for (rid, lid, _), g in zip(model.steps, geoms)])
    key = []
    for _, lid, sid in model.steps:                 # units_of: per step, one unit per island
        section = model.sections[sid]
        key += [(lid, iid) for iid in section.island_ids] if section.status == lt.OK else [None]
    v = np.asarray(mesh.vertices)
    policy = al.LayerPolicy(step_mm=model.params.layer_height_mm)
    bs.dependencies(units, v.min(0), v.max(0), model.settings, policy)
    dry, _ = bs.dry_runs(units, model.settings, policy, bs.BeadPolicy(), reach)
    s = bs.Scheduler(units, model.settings, policy, bs.BeadPolicy(), reach, dry[0]['ahead_mm'],
                     None, bs.neighbours(units, reach))
    s.run()
    order = [key[e['unit']] for e in s.order if units[e['unit']].ok]
    edges = {(key[p], key[u.id]) for u in units if u.ok
             for p, (kind, _) in u.parents.items() if kind == bs.SUPPORT and key[p] is not None}
    return order, edges


def plan_edges(cache, plan):
    back = {mine: u for u, mine in plan.of_unit.items()}
    return {(cache.unit_keys[back[p]], cache.unit_keys[back[u.id]])
            for u in plan.units for p in u.parents}


def exit_entry(strand, start, reverse):
    """Entry and exit points of a strand, written out from its points."""
    p = strand.points
    if strand.closed:
        return p[start], p[start]
    return (p[-1], p[0]) if reverse else (p[0], p[-1])


def capsule_share(q, tangent, lower, half=0.2, n=401):
    """Share of the across-line of a sample (half width ``half``) within ``half`` of the
    polyline ``lower`` (plate XY): the bead below written out as a 2-D capsule chain."""
    across = np.array([-tangent[1], tangent[0]])
    pts = q[None, :] + np.linspace(-half, half, n)[:, None] * across[None, :]
    a, b = lower[:-1], lower[1:]
    ab = b - a
    t = np.clip(((pts[:, None, :] - a[None]) * ab[None]).sum(-1) / (ab * ab).sum(-1)[None],
                0.0, 1.0)
    d = np.linalg.norm(pts[:, None, :] - (a[None] + t[..., None] * ab[None]), axis=-1).min(1)
    return float(np.mean(d <= half + 1e-12))


# ------------------------------------------------------------------ buildability
class BuildabilityTests(unittest.TestCase):
    def test_local_transitive_and_execution_levels_are_separate(self):
        model, sid = offset_beads()
        name = {v: k for k, v in sid.items()}
        local = {n: model.graph.verdicts[s] for n, s in sid.items()}
        self.assertEqual(local, {'Q': sg.ACCEPTED, "Q'": sg.ACCEPTED, 'R': sg.REJECTED,
                                 'C': sg.ACCEPTED, 'D': sg.ACCEPTED, 'E': sg.ACCEPTED,
                                 'F': sg.ACCEPTED})
        b = ss.buildability(model)
        self.assertEqual({n: b.status[s] for n, s in sid.items()}, {
            'Q': ss.BUILDABLE, "Q'": ss.BUILDABLE, 'R': ss.NOT_BUILDABLE_REJECTED,
            'C': ss.BUILDABLE_ALTERNATIVE, 'D': ss.BLOCKED_BY_PARENT,
            'E': ss.BLOCKED_BY_PARENT, 'F': ss.BUILDABLE})
        # blocked: by the missing parent, rooted at the strand that started it
        self.assertEqual({name[s]: [name[p] for p in v] for s, v in b.blocked_by.items()},
                         {'D': ['R'], 'E': ['D']})
        self.assertEqual({name[s]: [name[p] for p in v] for s, v in b.roots.items()},
                         {'D': ['R'], 'E': ['R']})
        # the alternative: Q' alone covers (0.4 − 0.15) / 0.4 of C's width
        alt = b.alternative[sid['C']]
        self.assertEqual(alt['without'], [sid['R']])
        self.assertEqual(alt['support'], [sid["Q'"]])
        self.assertAlmostEqual(alt['verdict']['min_ratio'], 0.625, delta=1e-6)
        self.assertEqual(alt['verdict']['class'], sg.MINIMUM)
        # the view without the shadow search gives the same ratios and contacts
        ids = list(model.graph.nodes)
        material = sg._Material([model.strands[s] for s in ids])
        gone = np.array([s == sid['R'] for s in ids])
        k = ids.index(sid['C'])
        for shadows in (True, False):
            ratio, _, contact, _, _ = sg.coverage(
                model.strands[sid['C']], k, ss._View(material, gone).of(k, shadows),
                model.params, model.params.sample_mm)
            self.assertAlmostEqual(float(ratio.min()), 0.625, delta=1e-6)
            self.assertEqual(set(contact), {ids.index(sid["Q'"])})
        # effective edges: nothing from a strand that is not built, the alternative's parent
        built = {s for s, v in b.status.items() if v in ss.BUILT}
        for p, c, _ in b.edges:
            self.assertIn(p, built)
            self.assertIn(c, built)
        self.assertIn((sid["Q'"], sid['C'], sg.SUPPORT), b.edges)
        self.assertNotIn(sid['R'], {p for p, _, _ in b.edges})
        # execution level: Q' cannot be executed – C loses its alternative, F follows
        x = ss.buildability(model, exclude={sid["Q'"]})
        self.assertEqual({n: x.status[s] for n, s in sid.items() if n in ("Q'", 'C', 'F')},
                         {"Q'": ss.EXCLUDED, 'C': ss.BLOCKED_BY_PARENT,
                          'F': ss.BLOCKED_BY_PARENT})
        self.assertEqual(sorted(name[p] for p in x.roots[sid['F']]), ["Q'", 'R'])

    def test_no_support_across_missing_material(self):
        # the layer between 0.2 and 0.6 is missing: the strand above it is not held by the one
        # below (bead_scheduling would link the units across an UNRESOLVED gap)
        low, high, top = (bead([(-2, 0), (2, 0)], z, tag=t)
                          for z, t in ((0.2, 'low'), (0.6, 'high'), (0.8, 'top')))
        model = graph_of(low, high, top)
        self.assertNotIn((low.strand_id, high.strand_id, sg.SUPPORT),
                         {e[:3] for e in model.graph.edges})
        b = ss.buildability(model)
        self.assertEqual((b.status[low.strand_id], b.status[high.strand_id],
                          b.status[top.strand_id]),
                         (ss.BUILDABLE, ss.NOT_BUILDABLE_REJECTED, ss.BLOCKED_BY_PARENT))
        self.assertEqual(b.roots[top.strand_id], [high.strand_id])
        self.assertFalse(b.alternative)
        self.assertEqual(b.edges, [])

    def test_support_cycle_members_are_not_buildable(self):
        model, sid = offset_beads()
        a, c = sid["Q'"], sid['C']
        g = model.graph                     # write in a support edge back from C to Q'
        model.graph = sg.StrandGraph(g.nodes, g.edges + [(c, a, sg.SUPPORT, 1.0)], g.graph_id,
                                     False, sorted({a, c}), g.verdicts)
        edges = [(p, ch) for p, ch, _, _ in model.graph.edges]
        reach = closure(edges)
        self.assertEqual(ss.cycle_members(model.graph.nodes, model.graph.edges),
                         {s for s in model.graph.nodes if s in reach.get(s, set())})
        b = ss.buildability(model)
        self.assertEqual((b.status[a], b.status[c]), (ss.NOT_BUILDABLE_CYCLE,) * 2)
        self.assertEqual(b.status[sid['F']], ss.BLOCKED_BY_PARENT)
        self.assertEqual(b.roots[sid['F']], [c])


# ------------------------------------------------------------------ modes
class ModeTests(unittest.TestCase):
    def test_conventional_is_the_strand_01_execution(self):
        model, rows = step_case()
        cache, plan, roots = context(model, rows)
        ex, record = roots[ss.CONVENTIONAL]
        compat = sg.conventional_execution(model)
        self.assertEqual([cache.ids[k] for k in ex.order], compat['strands'])
        self.assertTrue(record['equals_strand_01_conventional'])
        self.assertEqual(record['strand_01_execution_id'], compat['execution_id'])
        ev = ss.ExecutionEvaluator(cache, plan).evaluate(ex)
        self.assertTrue(ev.executable, ev.reasons())
        # travel, deposition time, extruded length: written out from the strand points
        strands = [model.strands[s] for s in compat['strands']]
        travel = sum(math.dist(exit_entry(a, 0, False)[1][:2], exit_entry(b, 0, False)[0][:2])
                     for a, b in zip(strands, strands[1:]))
        self.assertAlmostEqual(ev.totals['travel_mm'], travel, delta=1e-9 * max(1.0, travel))
        dyn = dynamics()
        deposit = sum(mdyn.trapezoid_time_s(s.length_mm, dyn.xy_nominal_mm_s[0],
                                            min(dyn.x_accel_mm_s2, dyn.y_accel_mm_s2))
                      for s in strands)
        self.assertAlmostEqual(ev.totals['deposition_s'], deposit, delta=1e-9)
        self.assertAlmostEqual(ev.totals['extruded_mm'], sum(s.length_mm for s in strands),
                               delta=1e-9)
        self.assertEqual(ev.totals['orientation_changes'], 0)

    def test_every_mode_is_admissible(self):
        for name, (model, rows) in (('STEP', step_case()), ('LEAN', lean_case()[1:])):
            cache, plan, roots = context(model, rows)
            self.assertEqual(int(cache.schedulable.sum()), len(model.strands), name)
            steps = {lid: k for k, (_, lid, _) in enumerate(model.steps)}
            for mode, (ex, _) in roots.items():
                order = [cache.ids[k] for k in ex.order]
                self.assertEqual(sorted(order), sorted(model.strands), (name, mode))
                self.assertEqual(model.graph.check_order(order)['violations'], [], (name, mode))
                self.assertTrue(ss.validate(cache, plan, ex)['admissible'], (name, mode))
                if mode == ss.CONVENTIONAL:
                    ranks = [steps[model.strands[s].layer_id] for s in order]
                    self.assertEqual(ranks, sorted(ranks))
                if mode == ss.REGIONAL:      # each region (island chain) layer by layer
                    for r in range(len(plan.region_ids)):
                        ranks = [steps[model.strands[s].layer_id] for s in order
                                 if plan.strand_region[cache.index[s]] == r]
                        self.assertEqual(ranks, sorted(ranks), (name, r))
            # both towers stand on the plate: HYBRID keeps the layer front (conventional order)
            self.assertEqual(set(plan.rules), {ss.LAYER_RULE})
            self.assertEqual(roots[ss.HYBRID][0].order, roots[ss.CONVENTIONAL][0].order, name)

    def test_cross_layer_is_bead_scheduling(self):
        cases = (('STEP', STEP) + step_case(), lean_case())
        for case in cases:
            if len(case) == 4:
                _, mesh, model, rows = case
            else:
                mesh, model, rows = case
            cache, plan, roots = context(model, rows)
            ex, record = roots[ss.CROSS_LAYER]
            theirs, their_edges = bead_scheduling_order(model, mesh, cache.reach)
            self.assertEqual(unit_sequence(cache, ex.order), theirs)
            # bead_scheduling's own SUPPORT links are all among the strand-derived ones
            self.assertTrue(their_edges)
            self.assertLessEqual(their_edges, plan_edges(cache, plan))
            self.assertEqual(record['forced'], 0)

    def test_tilted_islands_keep_their_own_orientation(self):
        mesh, model, rows = lean_case()
        cache, plan, roots = context(model, rows)
        self.assertEqual(len(plan.region_ids), 2)
        tilts = set()
        for mode, (ex, _) in roots.items():
            ev = ss.ExecutionEvaluator(cache, plan).evaluate(ex)
            self.assertTrue(ev.executable, (mode, ev.reasons()))
            used = []
            for k in ex.order:
                s = cache.strands[k]
                chosen = cache.qualified[k][0]
                nominal = rows[s.island_id][0]           # its own island's nominal
                self.assertEqual(chosen['orientation_id'], nominal['orientation_id'])
                self.assertEqual(chosen['kind'], so.NOMINAL)
                self.assertLess(angle(chosen['tool_axis'], s.normals[0]), 1e-6)
                side = 'right' if s.points[:, 0].mean() > 0 else 'left'
                expect = 0.0 if side == 'left' else None
                if expect is not None:
                    self.assertAlmostEqual(chosen['tilt_deg'], 0.0, delta=1e-9)
                tilts.add((side, round(chosen['tilt_deg'], 6)))
                used.append(chosen['orientation_id'])
            # changes recounted along the order
            self.assertEqual(ev.totals['orientation_changes'],
                             sum(a != b for a, b in zip(used, used[1:])))
        right = sorted(t for side, t in tilts if side == 'right')
        self.assertEqual(right[0], 0.0)
        self.assertAlmostEqual(right[-1], math.degrees(math.atan(LEAN_SLOPE)), delta=1e-3)
        self.assertEqual(len(cache.orientation_ids), len(right))
        # GRID candidates are kept for research, never selectable
        self.assertTrue(any(c['kind'] == so.GRID for r in cache.orientation_rows for c in r))
        self.assertFalse(any(c['kind'] == so.GRID for q in cache.qualified for c in q))
        # the region-aware modes change orientation less often than the layer front
        changes = {m: ss.ExecutionEvaluator(cache, plan).evaluate(ex).totals
                   ['orientation_changes'] for m, (ex, _) in roots.items()}
        self.assertLess(changes[ss.REGIONAL], changes[ss.CONVENTIONAL])
        self.assertLess(changes[ss.CROSS_LAYER], changes[ss.CONVENTIONAL])

    def test_unvalidated_transition_and_out_of_range_thickness_are_not_executable(self):
        theta = np.radians([-3.0, -1.5, 0.0, 1.5, 3.0])
        points = np.column_stack((20 * np.sin(theta), np.zeros(5), 0.2 + 20 * (np.cos(theta) - 1)
                                  + 0.0))
        middle = (theta[1:] + theta[:-1]) / 2
        normals = np.column_stack((np.sin(middle), np.zeros(4), np.cos(middle)))
        arc = sg.spatial_strand(points + (0, 5, 0), normals, 0.4, 0.2)
        thin = bead([(-2, -5), (2, -5)], 0.04, h=0.04, tag='thin')       # on the plate
        thick = bead([(-2, -8), (2, -8)], 0.31, h=0.31, tag='thick')
        edge_low = bead([(-2, -11), (2, -11)], 0.05, h=0.05, tag='low edge')
        edge_high = bead([(-2, -14), (2, -14)], 0.30, h=0.30, tag='high edge')
        model = graph_of(arc, thin, thick, edge_low, edge_high)
        ev = evaluator()
        profile = so.station_profile(ev, arc.strand_id, arc.points, arc.normals)
        self.assertGreater(len(profile['stations']), 1)
        rows = {arc.strand_id: [profile['stations'][0]['candidates'][0].to_json()]}
        for s in (thin, thick, edge_low, edge_high):
            rows[s.strand_id] = [c.to_json() for c in ev.candidates(s.strand_id, s.points, UP)]
        cache = hand_cache(model, rows)
        reason = {s: cache.reason[cache.index[s.strand_id]]
                  for s in (arc, thin, thick, edge_low, edge_high)}
        self.assertEqual(reason, {arc: ss.BLOCKED_TRANSITION, thin: ss.THICKNESS,
                                  thick: ss.THICKNESS, edge_low: None, edge_high: None})
        for s in (arc, thin, thick):
            self.assertEqual(cache.executable.status[s.strand_id], ss.EXCLUDED)
            self.assertFalse(cache.schedulable[cache.index[s.strand_id]])
        for s in (thin, thick, edge_low, edge_high):      # locally they are all fine
            self.assertEqual(cache.build.status[s.strand_id], ss.BUILDABLE)
        for s in (edge_low, edge_high):
            self.assertTrue(cache.schedulable[cache.index[s.strand_id]])

    def test_parameters_catalogue_and_status(self):
        p = ss.ScheduleParams()
        self.assertEqual((p.thickness_min_mm, p.thickness_max_mm), (0.05, 0.30))
        self.assertEqual((p.min_mutations, p.max_mutations), (1, 3))
        status = p.to_json()['status']
        self.assertTrue(status['thickness'].startswith('PROVISIONAL'))
        self.assertTrue(status['deposition_speed_mm_s'].startswith('PROVISIONAL'))
        for bad in ({'thickness_min_mm': 0.0}, {'thickness_min_mm': 0.4},
                    {'min_mutations': 0}, {'max_mutations': 4}, {'children': 0},
                    {'lift_margin_mm': -1.0}, {'continuity_gap_ratio': math.nan}):
            with self.assertRaises(ss.ScheduleError):
                ss.ScheduleParams(**bad)
        dyn = dynamics()
        self.assertEqual(tuple(dyn.xy_nominal_mm_s), (60.0, 120.0))
        self.assertEqual((dyn.x_accel_mm_s2, dyn.y_accel_mm_s2), (18000.0, 12000.0))
        self.assertEqual(set(dyn.status.values()), {mdyn.PROVISIONAL})
        cat = ss.variable_catalogue()
        self.assertEqual([v['variable'] for v in cat['active']],
                         [f'V{k:02d}' for k in range(1, 11)])
        self.assertEqual([v['name'] for v in cat['active']],
                         ['STRAND_ORDER', 'TRAVERSAL_DIRECTION', 'SEAM', 'ISLAND_ORDER',
                          'SECTION_ORDER', 'REGION_ORDER', 'GROUPING', 'SUPPORT_ALTERNATIVE',
                          'TABLE_TILT', 'TABLE_AZIMUTH'])
        self.assertEqual(cat['inactive'], [f'V{k:02d}' for k in range(11, 33)])


# ------------------------------------------------------------------ generations
class GenerationTests(unittest.TestCase):
    @staticmethod
    def run_step(**params):
        model, rows = step_case()
        cache, plan, roots = context(model, rows, generations=3, children=6, **params)
        return cache, plan, ss.optimise(cache, plan, roots)

    @staticmethod
    def stable(c):
        out = c.to_json()
        for key in ('seconds', 'evaluation_s'):
            out.pop(key)
        return out

    def test_generations_are_deterministic_bounded_and_distinct(self):
        cache, plan, first = self.run_step()
        _, _, second = self.run_step()
        self.assertEqual([self.stable(c) for c in first['candidates']],
                         [self.stable(c) for c in second['candidates']])
        _, _, other = self.run_step(seed=7)
        self.assertNotEqual([c.generation_id for c in first['candidates']],
                            [c.generation_id for c in other['candidates']])
        by_id = {c.generation_id: c for c in first['candidates']}
        self.assertEqual(len(by_id), len(first['candidates']))
        steps = [c.steps_id for c in first['candidates'] if c.generation > 0]
        self.assertEqual(len(steps), len(set(steps)))          # no duplicate child
        self.assertEqual({c.generation for c in first['candidates']}, {0, 1, 2, 3})
        for c in first['candidates']:
            if c.generation == 0:
                self.assertEqual((c.parents, c.mutations), ((), ()))
                continue
            self.assertTrue(1 <= len(c.mutations) <= 3, c.mutations)
            (parent,) = c.parents
            self.assertLess(by_id[parent].generation, c.generation)
            self.assertEqual(c.mode, by_id[parent].mode)
            self.assertEqual(c.inherited['from_parent'], parent)
            self.assertEqual(c.inherited['graph_id'], cache.graph.graph_id)
            self.assertTrue({m['variable'] for m in c.mutations} <= set(ss.ACTIVE))
            if c.status == ss.EXECUTABLE:
                self.assertTrue(ss.validate(cache, plan, c.execution)['admissible'])
                order = [cache.ids[k] for k in c.execution.order]
                kept = [(p, ch) for p, ch, _, _ in cache.graph.edges
                        if (cache.index[p], cache.index[ch]) not in c.execution.released]
                index = {s: k for k, s in enumerate(order)}
                self.assertTrue(global_route.admissible(
                    frozenset((index[p], index[ch]) for p, ch in kept), list(range(len(order)))))
            data = c.to_json()
            self.assertEqual(set(data['variables']), set(ss.ACTIVE) | set(ss.INACTIVE))
            self.assertEqual({v for v, s in data['variables'].items() if s == 'ACTIVE'},
                             set(ss.ACTIVE))
        self.assertGreater(first['stats']['cache_hit_rate'], 0.0)

    def test_incremental_evaluation_equals_full(self):
        mesh, model, rows = lean_case()
        cache, plan, roots = context(model, rows, generations=3, children=8)
        result = ss.optimise(cache, plan, roots)
        children = [c for c in result['candidates'] if c.generation > 0]
        self.assertTrue(children)
        self.assertTrue(any(c.evaluation.reused > 0 for c in children))
        full = ss.ExecutionEvaluator(cache, plan)
        for c in result['candidates']:
            f = full.evaluate(c.execution)
            for name in ('leg_s', 'leg_xy', 'leg_act', 'leg_lift', 'change', 'interrupt',
                         'reach'):
                np.testing.assert_array_equal(getattr(f, name), getattr(c.evaluation, name),
                                              err_msg=f'{c.generation_id} {name}')
            self.assertEqual(f.reasons(), c.evaluation.reasons())
            self.assertEqual(ss.objectives(f.totals), c.objectives)

    def test_front_is_non_dominated_and_complete(self):
        mesh, model, rows = lean_case()
        cache, plan, roots = context(model, rows, generations=3, children=8)
        result = ss.optimise(cache, plan, roots)
        good = [c for c in result['candidates'] if c.status == ss.EXECUTABLE]
        best = result['front']
        self.assertTrue(best)
        ids = {c.generation_id for c in best}
        for c in good:
            beaten = [o for o in good if all(x <= y for x, y in zip(o.objectives, c.objectives))
                      and any(x < y for x, y in zip(o.objectives, c.objectives))]
            self.assertEqual(c.generation_id in ids, not beaten, c.generation_id)
        self.assertEqual([c.objectives for c in best], sorted(c.objectives for c in best))

    def test_starts_and_seams_only_where_supported(self):
        corners = [(-2, -2), (0, -2), (2, -2), (2, 0), (2, 2), (0, 2), (-2, 2), (-2, 0)]
        lower = bead(corners, 0.2, sg.PERIMETER, True, tag='lower')
        upper = bead([(x + 0.3, y) for x, y in corners], 0.4, sg.PERIMETER, True, tag='upper')
        line = bead([(-1.0, -1.0), (1.0, -1.0)], 0.2, tag='line')
        over = bead([(-0.8, -1.0), (1.4, -1.0)], 0.4, tag='over')     # 0.2 mm free at its end
        model = graph_of(lower, upper, line, over)
        self.assertEqual(model.strands[upper.strand_id].support['class'], sg.BRIDGED)
        cache = hand_cache(model)
        k = cache.index[upper.strand_id]
        flags = cache.support_flags(k)
        ring = np.array(corners + corners[:1], dtype=float)
        loop = model.strands[upper.strand_id].points[:-1, :2]
        n = len(loop)
        self.assertEqual(len(flags), n)
        for v in range(n):                # the two samples next to the vertex, written out
            shares = []
            for a, b, t in ((loop[v], loop[(v + 1) % n], 0.05),
                            (loop[v - 1], loop[v], -0.05)):
                tangent = (b - a) / np.linalg.norm(b - a)
                shares.append(capsule_share(loop[v] + t * tangent, tangent, ring))
            self.assertEqual(bool(flags[v]), min(shares) >= 0.5, (v, shares))
        self.assertTrue(flags.any() and not flags.all())
        self.assertEqual(cache.starts(cache.index[over.strand_id]), [0])
        self.assertEqual(cache.starts(cache.index[line.strand_id]), [0, 1])
        order = tuple(cache.index[s.strand_id] for s in (lower, line, upper, over))
        ex = ss.Execution(ss.CROSS_LAYER, order, (), (), (), frozenset(), (('ahead_mm', None),))
        mutator = ss.Mutator(cache, None, ss.ExecutionEvaluator(cache, None))
        seams, flips = set(), set()
        for seed in range(60):
            rng = np.random.default_rng(seed)
            out = mutator.v03(ex, rng)
            if out is not None:
                seams.update(v for s, v in out[0].start if s == k)
            out = mutator.v02(ex, rng)
            if out is not None:
                flips.update(out[0].reverse)
        self.assertTrue(seams)
        self.assertTrue(all(flags[v] for v in seams), seams)
        self.assertNotIn(cache.index[over.strand_id], flips)    # its free end cannot start
        self.assertIn(cache.index[line.strand_id], flips)

    def test_orientation_variables_select_only_qualified_candidates(self):
        line = bead([(-1.0, 0.0), (1.0, 0.0)], 0.2, tag='line')
        model = graph_of(line)
        ev = evaluator()
        sid = line.strand_id
        rows = [c.to_json() for c in ev.candidates(sid, line.points, UP)]
        tilted = [ev.candidates(sid, line.points, unit_normal(1.0, a))[0].to_json()
                  for a in (0.0, 90.0)]
        for t in tilted:
            self.assertTrue(ss.qualified(t))
        self.assertTrue(any(c['kind'] == so.GRID for c in rows))
        cache = hand_cache(model, {sid: rows + tilted})
        self.assertEqual([c['orientation_id'] for c in cache.qualified[0]],
                         [rows[0]['orientation_id']] + [t['orientation_id'] for t in tilted])
        ex = ss.Execution(ss.CROSS_LAYER, (0,), (), (), (), frozenset(), (('ahead_mm', None),))
        mutator = ss.Mutator(cache, None, ss.ExecutionEvaluator(cache, None))
        picked = {'V09': set(), 'V10': set()}
        for seed in range(20):
            for var, op in (('V09', mutator.v09), ('V10', mutator.v10)):
                out = op(ex, np.random.default_rng(seed))
                if out is not None:
                    picked[var].add(out[1]['orientation_id'])
                    self.assertTrue(ss.qualified(cache.qualified[0][dict(out[0].choice)[0]]))
        # V09 changes the tilt (both tilted ones), V10 the azimuth only where it is defined
        self.assertEqual(picked['V09'], {t['orientation_id'] for t in tilted})
        from_tilted = ss.Execution(ss.CROSS_LAYER, (0,), (), (), ((0, 1),), frozenset(),
                                   (('ahead_mm', None),))
        out = mutator.v10(from_tilted, np.random.default_rng(0))
        self.assertEqual(out[1]['orientation_id'], tilted[1]['orientation_id'])
        # the real nominal domain is one candidate: V09 / V10 do not apply there
        single = hand_cache(model, {sid: rows})
        self.assertEqual(len(single.qualified[0]), 1)
        m = ss.Mutator(single, None, ss.ExecutionEvaluator(single, None))
        self.assertIsNone(m.v09(ex, np.random.default_rng(0)))
        self.assertIsNone(m.v10(ex, np.random.default_rng(0)))


if __name__ == '__main__':
    unittest.main()
