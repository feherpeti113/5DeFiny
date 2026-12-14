"""TASK-MATH-17: bounded global route optimisation (contour order + seams + E = 0 travel)."""

import json
import math
from pathlib import Path
import random
import sys
from types import SimpleNamespace
import unittest

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
TOWERS = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models' / 'demo_two_towers.stl'
PROCESS = {'nozzle_diameter_mm': 0.4, 'extrusion_width_mm': 0.42, 'layer_height_mm': 0.2,
           'filament_diameter_mm': 1.75, 'tip_clearance_mm': 0.05}

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    import numpy as np
    from core.learning import evolve_deposition as ed
    from core.learning import global_route as gr


def single(*xy):
    return tuple(np.array([[x, y]], dtype=float) for x, y in xy)


def square(cx, cy, half, start=0):
    pts = [(cx - half, cy - half), (cx + half, cy - half), (cx + half, cy + half),
           (cx - half, cy + half)]
    return np.array(pts[start:] + pts[:start], dtype=float)


def geometric_validator(instance, blocked=lambda order, seams: False, status='REJECTED'):
    calls = []

    def validate(order, seams):
        calls.append((tuple(order), tuple(seams)))
        if blocked(order, seams):
            return {'status': status, 'reason': 'BLOCKED', 'objective_mm': None}
        return {'status': gr.FEASIBLE, 'reason': None,
                'objective_mm': gr.route_cost(instance, order, seams)}
    validate.calls = calls
    return validate


class KernelTest(unittest.TestCase):
    def test_known_minimum_and_bitwise_brute_force_oracle(self):
        inst = gr.RouteInstance(single((0, 0), (10, 10), (0, 10), (10, 0)), frozenset(),
                                (0, 1, 2, 3), (0, 0, 0, 0))
        out = gr.optimize(inst, geometric_validator(inst))
        diag = math.sqrt(200.0)                                     # legs: diag, 10, diag
        self.assertEqual(out['baseline']['geometric_mm'], (diag + 10.0) + diag)
        self.assertEqual(out['status'], gr.IMPROVED)
        self.assertEqual(out['method'], gr.EXACT)
        self.assertEqual(out['optimality'], gr.OPTIMAL_IN_SPACE)
        self.assertEqual(out['accepted']['geometric_mm'], 30.0)
        self.assertEqual(out['accepted']['order'], [0, 2, 1, 3])   # first optimum enumerated
        rng = random.Random(17)
        for _ in range(40):
            n = rng.randint(2, 4)
            pts = tuple(np.array([[rng.uniform(-20, 20), rng.uniform(-20, 20)]
                                  for _ in range(rng.randint(1, 4))]) for _ in range(n))
            inst = gr.RouteInstance(pts, frozenset(), tuple(range(n)), (0,) * n)
            out = gr.optimize(inst)
            best, routes = gr.brute_force(inst)
            self.assertGreaterEqual(routes, 1)
            found = out['best_geometric']['geometric_mm']
            if out['best_geometric'].get('origin') == 'baseline':
                self.assertLessEqual(found - best, gr.EPS_MM)
            else:
                self.assertEqual(found, best)                      # bit-exact minimum
            order, seams = out['best_geometric']['order'], out['best_geometric']['seams']
            self.assertEqual(gr.route_cost(inst, order, seams), found)

    def test_seam_dp_matches_evolve03_dp_for_the_fixed_order(self):
        rng = random.Random(3)
        for _ in range(20):
            pts = tuple(np.array([[rng.uniform(-30, 30), rng.uniform(-30, 30), 0.2]
                                  for _ in range(rng.randint(3, 9))]) for _ in range(3))
            inst = gr.RouteInstance(pts, frozenset(), (0, 1, 2), (0, 0, 0))
            cost, seams = gr.seam_dp(inst, (0, 1, 2))
            ev3 = ed.SeamProblem.travel_optimum(SimpleNamespace(points=list(pts),
                                                                reference_seams=(0, 0, 0)))
            self.assertLessEqual(abs(cost - ev3['travel_mm']), 1e-9)
            self.assertEqual(cost, gr.route_cost(inst, (0, 1, 2), seams))

    def test_deterministic_ties_keep_baseline_and_repeat(self):
        inst = gr.RouteInstance(single((0, 0), (10, 0), (10, 10), (0, 10)), frozenset(),
                                (0, 1, 2, 3), (0, 0, 0, 0))     # baseline already optimal
        runs = [gr.optimize(inst, geometric_validator(inst)) for _ in range(2)]
        for out in runs:
            self.assertEqual(out['status'], gr.NOT_IMPROVED)
            self.assertIsNone(out['accepted'])
            self.assertEqual(out['result']['order'], [0, 1, 2, 3])
            self.assertEqual(out['best_geometric']['origin'], 'baseline')
            self.assertEqual(out['validations'], [])           # nothing strictly better
        strip = [{k: v for k, v in r.items() if k != 'seconds'} for r in runs]
        self.assertEqual(json.dumps(strip[0], sort_keys=True, default=str),
                         json.dumps(strip[1], sort_keys=True, default=str))

    def test_blocked_shorter_route_and_unresolved_never_accepted(self):
        inst = gr.RouteInstance(single((0, 0), (10, 10), (0, 10), (10, 0)), frozenset(),
                                (0, 1, 2, 3), (0, 0, 0, 0))
        best = (0, 2, 1, 3)
        for status in (gr.REJECTED, gr.UNRESOLVED):
            val = geometric_validator(inst, lambda o, s: tuple(o) == best, status)
            out = gr.optimize(inst, val)
            self.assertEqual(out['status'], gr.IMPROVED)
            self.assertNotEqual(tuple(out['accepted']['order']), best)
            self.assertEqual(out['validations'][0]['validation']['status'], status)
            self.assertEqual(out['accepted']['geometric_mm'], 30.0)   # an equal-cost route
            everything = geometric_validator(inst, lambda o, s: tuple(o) != (0, 1, 2, 3),
                                             status)
            out = gr.optimize(inst, everything, validation_budget=50)
            self.assertEqual(out['status'], gr.NOT_IMPROVED)
            self.assertIsNone(out['accepted'])
            self.assertEqual(out['result']['order'], [0, 1, 2, 3])
            self.assertTrue(all(v['validation']['status'] == status for v in out['validations']))

    def test_infeasible_baseline_is_kept_with_its_status(self):
        inst = gr.RouteInstance(single((0, 0), (10, 10), (0, 10), (10, 0)), frozenset(),
                                (0, 1, 2, 3), (0, 0, 0, 0))
        val = geometric_validator(inst, lambda o, s: tuple(o) == (0, 1, 2, 3), gr.UNRESOLVED)
        out = gr.optimize(inst, val)
        self.assertEqual(out['status'], gr.BASELINE_UNRESOLVED)
        self.assertIsNone(out['accepted'])
        self.assertEqual(out['result']['order'], [0, 1, 2, 3])
        self.assertEqual(out['baseline']['validation']['status'], gr.UNRESOLVED)

    def test_precedence_islands_and_holes(self):
        # island A: outer + hole, island B: outer + hole, island C: one contour
        pts = (square(0, 0, 10), square(0, 0, 3), square(40, 0, 10), square(40, 0, 3),
               square(20, 30, 4))
        baseline = (1, 0, 2, 3, 4)            # A: hole BEFORE outer (as in the torus)
        prec, islands = gr.island_precedence(pts, [0] * 5, baseline)
        self.assertEqual(islands, [[0, 1], [2, 3], [4]])
        self.assertEqual(prec, frozenset({(1, 0), (2, 3)}))
        inst = gr.RouteInstance(pts, prec, baseline, (0,) * 5)
        orders = list(gr.admissible_orders(inst))
        self.assertEqual(len(orders), 30)                    # 5! / (2 · 2)
        self.assertTrue(all(o.index(1) < o.index(0) and o.index(2) < o.index(3)
                            for o in orders))
        out = gr.optimize(inst, geometric_validator(inst))
        order = out['result']['order']
        self.assertLess(order.index(1), order.index(0))
        self.assertLess(order.index(2), order.index(3))
        self.assertLessEqual(out['result']['geometric_mm'], out['baseline']['geometric_mm'])
        with self.assertRaises(gr.RouteError):               # baseline violating precedence
            gr.RouteInstance(pts, prec, (0, 1, 2, 3, 4), (0,) * 5)
        # different layers keep the layer order; a vertex on a boundary → same island
        prec2, _ = gr.island_precedence(single((0, 0), (5, 5)), [0, 1], (0, 1))
        self.assertEqual(prec2, frozenset({(0, 1)}))
        touching = (square(0, 0, 10), np.array([[10.0, 0.0], [20.0, 0.0], [20.0, 5.0]]))
        _, isl = gr.island_precedence(touching, [0, 0], (0, 1))
        self.assertEqual(isl, [[0, 1]])

    def test_no_dof_invalid_instances_and_heuristic_bounds(self):
        one = gr.RouteInstance((square(0, 0, 5),), frozenset(), (0,), (0,))
        self.assertEqual(gr.optimize(one)['status'], gr.NO_DOF)
        for bad in (lambda: gr.RouteInstance(single((0, math.nan), (1, 1)), frozenset(),
                                             (0, 1), (0, 0)),
                    lambda: gr.RouteInstance(single((0, 0), (1, 1)), frozenset({(0, 1), (1, 0)}),
                                             (0, 1), (0, 0)),
                    lambda: gr.RouteInstance(single((0, 0), (1, 1)), frozenset(), (0, 0), (0, 0)),
                    lambda: gr.RouteInstance(single((0, 0), (1, 1)), frozenset(), (0, 1), (0, 1)),
                    lambda: gr.RouteInstance(single((0, 0), (1, 1)), frozenset({(0, 2)}),
                                             (0, 1), (0, 0))):
            with self.assertRaises(gr.RouteError):
                bad()
        rng = random.Random(5)
        big = tuple(np.array([[rng.uniform(-50, 50), rng.uniform(-50, 50)]]) for _ in range(9))
        inst = gr.RouteInstance(big, frozenset(), tuple(range(9)), (0,) * 9)
        runs = [gr.optimize(inst, exact_order_limit=5040, local_budget=400) for _ in range(2)]
        self.assertEqual(runs[0]['method'], gr.HEURISTIC)
        self.assertEqual(runs[0]['optimality'], gr.NOT_PROVEN)
        self.assertLessEqual(runs[0]['orders_evaluated'], 400)
        self.assertLessEqual(runs[0]['best_geometric']['geometric_mm'],
                             runs[0]['baseline']['geometric_mm'])
        self.assertEqual(runs[0]['best_geometric'], runs[1]['best_geometric'])
        small = gr.RouteInstance(big[:7], frozenset(), tuple(range(7)), (0,) * 7)
        exact = gr.optimize(small)
        local = gr.optimize(small, exact_order_limit=10)
        self.assertEqual(exact['method'], gr.EXACT)
        self.assertEqual(local['method'], gr.HEURISTIC)
        self.assertGreaterEqual(local['best_geometric']['geometric_mm'],
                                exact['best_geometric']['geometric_mm'])


@unittest.skipUnless(TOWERS.is_file(), 'reference STL missing')
class LiveTwoTowersTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sp = ed.SeamProblem(ed.TaskSpec(str(TOWERS), PROCESS))
        cls.rp = gr.RouteProblem(cls.sp)
        cls.reference, _, err = cls.sp.evaluate_full(cls.sp.reference)
        assert err is None, err

    def test_baseline_equals_evolve03_and_reordered_is_revalidated(self):
        seams = self.sp.reference_seams
        base = self.rp.validate((0, 1), seams)
        self.assertEqual(base['status'], gr.FEASIBLE)
        self.assertEqual(base['record_sha256'], self.reference['content_sha256'])
        self.assertFalse(base['route_transform'])
        swapped = self.rp.validate((1, 0), seams)
        self.assertEqual(swapped['status'], gr.FEASIBLE)
        self.assertTrue(swapped['route_transform'])
        self.assertNotEqual(swapped['record_sha256'], base['record_sha256'])
        self.assertEqual(swapped['first_extrude_contour'], self.sp.contour_ids[1])
        # the travel now runs over the OTHER tower's fresh material: checked again
        self.assertEqual(swapped['travel_workpiece'], ['MODEL_WORKPIECE_CLEAR'])
        self.assertLessEqual(abs(swapped['volume_mm3'] - base['volume_mm3']), 1e-9)
        self.assertLessEqual(abs(swapped['filament_mm'] - base['filament_mm']),
                             gr.FILAMENT_TOLERANCE_MM)
        self.assertEqual(swapped['objective_mm'], base['objective_mm'])   # one symmetric leg
        for order in ((0, 0), (0,), (0, 1, 2)):
            row = self.rp.validate(order, seams)
            self.assertEqual((row['status'], row['reason']), (gr.REJECTED, 'ORDER_NOT_ADMISSIBLE'))

    def test_optimum_equals_evolve03_and_unresolved_travel_is_rejected(self):
        out = self.rp.optimize()
        self.assertEqual(out['status'], gr.IMPROVED)
        self.assertEqual(out['method'], gr.EXACT)
        self.assertEqual(out['accepted']['validation']['objective_mm'], 40.0)
        self.assertEqual(out['accepted']['geometric_mm'],
                         self.sp.travel_optimum()['travel_mm'])
        self.assertEqual(out['accepted']['order'], [0, 1])               # tie → baseline order
        dp = self.rp.dp
        original = dp._travel_segments
        plan, err = self.rp._plan((3, 1))
        self.assertIsNone(err)
        forbidden = plan.contours[1].q_end          # only the re-sequenced travel 1 → 0

        def refuse(engine, start_q, end_q, legacy, remaining):
            if start_q == forbidden:
                raise dp.ContourUnresolved('MACHINE_SEGMENT_REJECTED')
            return original(engine, start_q, end_q, legacy, remaining)
        dp._travel_segments = refuse
        try:
            row = self.rp.validate((1, 0), (3, 1))
        finally:
            dp._travel_segments = original
        self.assertEqual(row['status'], gr.UNRESOLVED)
        self.assertEqual(row['reason'], 'TRAVEL_MACHINE_SEGMENT_REJECTED')
        self.assertIsNone(row['objective_mm'])
        with self.assertRaises(gr.RouteError):
            gr.RouteProblem(SimpleNamespace(layers=(0, 1)))


CHILD_CASES = ('KernelTest', 'LiveTwoTowersTest')


class ActiveGlobalRouteTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_global_route(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveGlobalRouteTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveGlobalRouteTests, CHILD_CASES)
