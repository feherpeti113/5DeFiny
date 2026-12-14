"""TASK-MATH-13: certified chord subdivision against analytic references and its fail-closed contract."""

from fractions import Fraction
import math
from pathlib import Path
import sys
import unittest

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    from core import slicer
    from core.path import PathPoint, PathSegment
    from core.slicing import extrusion_math as em
    from core.slicing import path_subdivision as ps

ORIGIN = (0.0, 0.0, 0.0)
X, Y = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
S_CURVE = [(0.0, 0.0, 0.0), (5.0, 10.0, 0.0), (15.0, -10.0, 0.0), (20.0, 0.0, 0.0)]


def fail(test, code, func, *args, **kw):
    with test.assertRaises(ps.SubdivisionError) as ctx:
        func(*args, **kw)
    test.assertEqual(ctx.exception.code, code)
    test.assertEqual(ctx.exception.diagnostics['status'], ps.UNRESOLVED)
    return ctx.exception


def bezier_exact(ctrl, t):
    pts = [tuple(Fraction(c) for c in p) for p in ctrl]
    t = Fraction(t)
    while len(pts) > 1:
        pts = [tuple(a + (b - a) * t for a, b in zip(p, q)) for p, q in zip(pts, pts[1:])]
    return pts[0]


def max_bezier_deviation2(ctrl, result, samples=16):
    """Exact max over sample parameters of ‖p(t) − chord(t)‖² (independent of the kernel)."""
    worst = Fraction(0)
    for (u, v), q0, q1 in zip(result.chord_params, result.points, result.points[1:]):
        fu, fv = Fraction(u), Fraction(v)
        for j in range(1, samples):
            t = fu + (fv - fu) * Fraction(j, samples)
            s = (t - fu) / (fv - fu)
            exact = bezier_exact(ctrl, t)
            chord = tuple(Fraction(a) + (Fraction(b) - Fraction(a)) * s for a, b in zip(q0, q1))
            worst = max(worst, sum((x - y) ** 2 for x, y in zip(exact, chord)))
    return worst


def max_param_deviation(func, result, samples=64):
    """Float max over sample parameters of ‖p(t) − chord(t)‖ for a closed-form curve."""
    worst = 0.0
    for (u, v), q0, q1 in zip(result.chord_params, result.points, result.points[1:]):
        for j in range(1, samples):
            s = j / samples
            p = func(u + (v - u) * s)
            worst = max(worst, math.dist(p, tuple(a + (b - a) * s for a, b in zip(q0, q1))))
    return worst


def line_chain(points):
    return [ps.LineSpan(p, q) for p, q in zip(points, points[1:])]


class StraightTest(unittest.TestCase):
    POLY = [(0.1, 0.2, 0.3), (7.3, 0.2, 0.3), (7.3, 5.05, 0.3), (0.1, 0.2, 0.3), (0.1, 0.2, 1.3)]

    def test_matches_densify_bitwise(self):
        points = tuple(PathPoint(3, *p, 0.0, 0.0, 1.0, 0.7 * i, 1500.0 + i)
                       for i, p in enumerate(self.POLY))
        for kind in ('external_perimeter', 'travel'):
            for step in (0.25, 0.3, 1.0, 100.0):
                dense = slicer._densify_segments([PathSegment(kind, points)], max_step=step)[0]
                result = ps.subdivide_chain(line_chain(self.POLY), position_tol_mm=1e-9,
                                            max_chord_mm=step)
                self.assertEqual(result.status, ps.CERTIFIED)
                self.assertEqual(len(result.points), len(dense.points))
                self.assertEqual(result.points, tuple((p.x, p.y, p.z) for p in dense.points))
                self.assertEqual(result.breakpoint_indices[0], 0)
                self.assertEqual(result.breakpoint_indices[-1], len(result.points) - 1)
                for index in result.breakpoint_indices:        # corners kept exactly
                    self.assertIn(result.points[index], self.POLY)
                self.assertEqual(list(result.chord_span), sorted(result.chord_span))
        single = ps.subdivide_chain(line_chain(self.POLY), position_tol_mm=1e-9)
        self.assertEqual(single.points, tuple(self.POLY))          # no limit: no new point

    def test_interior_points_on_exact_line(self):
        p0, p1 = (0.1, 0.2, 0.3), (123.456, -78.9, 4.25)
        result = ps.subdivide_span(ps.LineSpan(p0, p1), position_tol_mm=1e-9, max_chord_mm=0.37)
        a = [Fraction(c) for c in p0]
        d = [Fraction(b) - Fraction(c) for b, c in zip(p1, p0)]
        dd = sum(c * c for c in d)
        bound2 = Fraction(result.max_error_bound_mm) ** 2
        for q in result.points:
            w = [Fraction(c) - x for c, x in zip(q, a)]
            cross = (w[1] * d[2] - w[2] * d[1], w[2] * d[0] - w[0] * d[2],
                     w[0] * d[1] - w[1] * d[0])
            self.assertLessEqual(sum(c * c for c in cross) / dd, bound2)
        self.assertLess(result.max_error_bound_mm, 1e-12)
        self.assertEqual((result.points[0], result.points[-1]), (p0, p1))

    def test_sharp_corner_and_ownership(self):
        corner = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 0.5, 0.0)]   # ~177° turn
        result = ps.subdivide_chain(line_chain(corner), position_tol_mm=0.01, max_chord_mm=1.0)
        self.assertEqual(result.breakpoint_indices, (0, 10, 21))
        self.assertEqual(result.points[10], corner[1])
        self.assertEqual(result.chord_span, (0,) * 10 + (1,) * 11)
        self.assertEqual(result.max_depth, 1)


class CurveTest(unittest.TestCase):
    def test_circular_arc_against_sagitta(self):
        radius, tol = 10.0, 0.01
        arc = ps.ArcSpan(ORIGIN, X, Y, radius, 0.0, math.pi / 2)
        result = ps.subdivide_span(arc, position_tol_mm=tol)
        self.assertEqual(result.status, ps.CERTIFIED)
        self.assertIn(ps.ARC_TRIG_ASSUMPTION, result.assumptions)
        minimal = math.ceil((math.pi / 2) / math.sqrt(8 * tol / radius))
        self.assertEqual(len(result.points) - 1, minimal)
        for u, v in result.chord_params:            # analytic sagitta, independent reference
            self.assertLessEqual(radius * (1 - math.cos((v - u) / 2)), tol)
        circle = lambda t: (radius * math.cos(t), radius * math.sin(t), 0.0)  # noqa: E731
        self.assertLessEqual(max_param_deviation(circle, result), result.max_error_bound_mm)
        self.assertLessEqual(result.max_error_bound_mm, tol)
        self.assertEqual(result.points[0], (10.0, 0.0, 0.0))
        tilted = ps.ArcSpan((5.0, -2.0, 1.0), X, (0.0, 0.6, 0.8), 3.0, -1.0, 2.5)
        capped = ps.subdivide_span(tilted, position_tol_mm=1e-3, max_chord_mm=0.1)
        self.assertLessEqual(capped.max_chord_mm, 0.1)
        self.assertLessEqual(capped.max_error_bound_mm, 1e-3)

    def test_parabola_tight_bound(self):
        ctrl = [(-2.0, 2.0, 0.0), (0.0, -2.0, 0.0), (2.0, 2.0, 0.0)]   # y = x²/2, p'' = (0, 16)
        for tol in (1e-2, 1e-3, 1e-5):
            result = ps.subdivide_span(ps.BezierSpan(ctrl), position_tol_mm=tol)
            self.assertEqual(len(result.points) - 1, math.ceil(math.sqrt(16 / (8 * tol))))
            for (u, v), q0, q1 in zip(result.chord_params, result.points, result.points[1:]):
                mid = (Fraction(u) + Fraction(v)) / 2
                exact = bezier_exact(ctrl, mid)
                chord = tuple((Fraction(a) + Fraction(b)) / 2 for a, b in zip(q0, q1))
                deviation2 = sum((x - y) ** 2 for x, y in zip(exact, chord))
                h = Fraction(v) - Fraction(u)
                self.assertLessEqual(deviation2, Fraction(tol) ** 2)
                # parametric deviation of a quadratic is exactly M h²/8 at the midpoint
                self.assertLess(abs(math.sqrt(deviation2) - 2 * float(h * h)), 1e-12)
                x, y = (float(c) for c in exact[:2])
                self.assertAlmostEqual(y, x * x / 2, places=12)     # analytic parabola

    def test_cubic_adaptive_not_worse_than_global_uniform(self):
        model = ps._Model(ps.BezierSpan(S_CURVE))
        global_m = math.sqrt(float(model.bound2(0.0, 1.0)))
        for tol in (1e-2, 1e-3):
            result = ps.subdivide_span(ps.BezierSpan(S_CURVE), position_tol_mm=tol)
            self.assertLessEqual(max_bezier_deviation2(S_CURVE, result), Fraction(tol) ** 2)
            self.assertLess(len(result.points) - 1, math.ceil(math.sqrt(global_m / (8 * tol))))
            self.assertGreater(result.max_depth, 1)

    def test_adversarial_sine_and_midpoint_heuristic(self):
        a, tol = 0.5, 1e-3
        curve = lambda t: (t, a * math.sin(2 * math.pi * t), 0.0)  # noqa: E731
        p0, pm, p1 = curve(0.0), curve(0.5), curve(1.0)
        midpoint_gap = math.dist(pm, tuple((x + y) / 2 for x, y in zip(p0, p1)))
        self.assertLess(midpoint_gap, tol)                         # midpoint test would accept
        self.assertAlmostEqual(curve(0.25)[1], a)                  # true deviation is a
        bound = 4 * math.pi ** 2 * a * (1 + 1e-12)                 # |p''| = 4π²a|sin 2πt|
        span = ps.AssertedCurveSpan(curve, 0.0, 1.0, bound, 1e-14, 'analytic')
        result = ps.subdivide_span(span, position_tol_mm=tol)
        self.assertEqual(result.status, ps.CONDITIONAL)
        self.assertLessEqual(max_param_deviation(curve, result), tol)
        fail(self, 'NO_CERTIFIED_BOUND', ps.subdivide_span,
             ps.AssertedCurveSpan(curve, 0.0, 1.0), position_tol_mm=tol)
        wrong = ps.subdivide_span(ps.AssertedCurveSpan(curve, 0.0, 1.0, 0.0),
                                  position_tol_mm=tol)
        self.assertEqual((wrong.status, len(wrong.points)), (ps.CONDITIONAL, 2))
        self.assertGreater(max_param_deviation(curve, wrong), 0.49)   # false claim → not certified

    def test_chain_breakpoints_and_discontinuity(self):
        arc = ps.ArcSpan((10.0, 5.0, 0.0), (0.0, -1.0, 0.0), X, 5.0, 0.0, math.pi)
        start, end = ps._span_ends(arc)
        chain = [ps.LineSpan((0.0, 0.0, 0.0), start), arc, ps.LineSpan(end, (0.0, 10.0, 0.0))]
        result = ps.subdivide_chain(chain, position_tol_mm=0.01, max_chord_mm=2.0,
                                    breakpoints={1: (1.0, 2.0)})
        indices = result.breakpoint_indices
        self.assertEqual(len(indices), 6)
        self.assertEqual(result.points[indices[1]], start)
        self.assertEqual(result.points[indices[4]], end)
        self.assertIn((1, 1.0), [(s, v) for s, (_u, v) in zip(result.chord_span, result.chord_params)])
        self.assertEqual(list(result.chord_span), sorted(result.chord_span))
        fail(self, 'SPAN_DISCONTINUITY', ps.subdivide_chain,
             [ps.LineSpan(ORIGIN, X), ps.LineSpan((1.0, 0.0, 1e-12), Y)], position_tol_mm=0.01)
        fail(self, 'INVALID_BREAKPOINT', ps.subdivide_chain, [ps.LineSpan(ORIGIN, X)],
             position_tol_mm=0.01, breakpoints={0: (0.5,)})
        fail(self, 'INVALID_BREAKPOINT', ps.subdivide_span, arc, position_tol_mm=0.01,
             breakpoints=(2.0, 1.0))
        fail(self, 'INVALID_BREAKPOINT', ps.subdivide_span, arc, position_tol_mm=0.01,
             breakpoints=(math.pi,))


class ContractTest(unittest.TestCase):
    def test_fail_closed(self):
        arc = ps.ArcSpan(ORIGIN, X, Y, 10.0, 0.0, math.pi)
        fail(self, 'POINT_BUDGET_EXHAUSTED', ps.subdivide_span, arc, position_tol_mm=1e-6,
             max_points=50)
        fail(self, 'POINT_BUDGET_EXHAUSTED', ps.subdivide_span, ps.LineSpan(ORIGIN, (100.0, 0, 0)),
             position_tol_mm=1e-3, max_chord_mm=1.0, max_points=50)
        fail(self, 'DEPTH_LIMIT_REACHED', ps.subdivide_span, arc, position_tol_mm=1e-3,
             max_depth=0)
        fail(self, 'DEPTH_LIMIT_REACHED', ps.subdivide_span, ps.BezierSpan(S_CURVE),
             position_tol_mm=1e-4, max_depth=2)
        fail(self, 'TOLERANCE_BELOW_ROUNDING', ps.subdivide_span,
             ps.LineSpan((1e6, 0.0, 0.0), (1e6, 1.0, 0.0)), position_tol_mm=1e-12)
        fail(self, 'TOLERANCE_BELOW_ROUNDING', ps.subdivide_span, arc, position_tol_mm=1e-16)
        u = 1.0
        tiny = ps.AssertedCurveSpan(lambda t: (t, 0.0, 0.0), u, math.nextafter(u, 2.0), 1.5e30)
        fail(self, 'SUBDIVISION_STAGNATION', ps.subdivide_span, tiny, position_tol_mm=1e-3)
        fail(self, 'NONFINITE_SAMPLE', ps.subdivide_span,
             ps.AssertedCurveSpan(lambda t: (t, math.nan if t > 0.3 else 0.0, 0.0), 0.0, 1.0, 1.0),
             position_tol_mm=1e-3)
        fail(self, 'NONFINITE_SAMPLE', ps.subdivide_span,
             ps.AssertedCurveSpan(lambda t: (t, 0.0), 0.0, 1.0, 1.0), position_tol_mm=1e-3)
        fail(self, 'ORIENTATION_TOLERANCE_UNSUPPORTED', ps.subdivide_span, arc,
             position_tol_mm=1e-3, orientation_tol_deg=1.0)

    def test_invalid_and_degenerate_inputs(self):
        line = ps.LineSpan(ORIGIN, X)
        for tol in (0.0, -1.0, math.nan, math.inf, '1', True):
            fail(self, 'INVALID_TOLERANCE', ps.subdivide_span, line, position_tol_mm=tol)
        for limit in (0.0, -1.0, math.inf, math.nan):
            fail(self, 'INVALID_CHORD_LIMIT', ps.subdivide_span, line, position_tol_mm=1e-3,
                 max_chord_mm=limit)
        for kw in ({'max_points': 1}, {'max_points': 2.5}, {'max_depth': -1},
                   {'max_depth': ps.MAX_DEPTH_LIMIT + 1}, {'max_depth': True}):
            fail(self, 'INVALID_BUDGET', ps.subdivide_span, line, position_tol_mm=1e-3, **kw)
        fail(self, 'INVALID_POINT', ps.LineSpan, ORIGIN, (math.inf, 0.0, 0.0))
        fail(self, 'INVALID_POINT', ps.LineSpan, ORIGIN, (0.0, 0.0))
        fail(self, 'INVALID_SPAN', ps.BezierSpan, [ORIGIN])
        fail(self, 'INVALID_SPAN', ps.BezierSpan, [ORIGIN] * 9)
        fail(self, 'INVALID_SPAN', ps.ArcSpan, ORIGIN, X, Y, 0.0, 0.0, 1.0)
        fail(self, 'INVALID_SPAN', ps.ArcSpan, ORIGIN, X, Y, 1.0, 1.0, 1.0)
        fail(self, 'INVALID_PARAMETER', ps.ArcSpan, ORIGIN, X, Y, 1.0, 0.0, math.nan)
        fail(self, 'INVALID_SPAN', ps.AssertedCurveSpan, 'f', 0.0, 1.0, 1.0)
        fail(self, 'INVALID_SPAN', ps.AssertedCurveSpan, abs, 0.0, 1.0, -1.0)
        fail(self, 'INVALID_SPAN', ps.AssertedCurveSpan, abs, 0.0, 1.0, 1.0, math.nan)
        fail(self, 'INVALID_SPAN', ps.subdivide_chain, [], position_tol_mm=1e-3)
        fail(self, 'INVALID_SPAN', ps.subdivide_span, object(), position_tol_mm=1e-3)
        zero = ps.subdivide_span(ps.LineSpan(X, X), position_tol_mm=1e-3, max_chord_mm=0.1)
        self.assertEqual((zero.points, zero.max_chord_mm), ((X, X), 0.0))
        point = ps.subdivide_span(ps.BezierSpan([X] * 4), position_tol_mm=1e-3)
        self.assertEqual(point.points, (X, X))

    def test_extrusion_and_travel(self):
        section = em.CrossSection.make(em.RECTANGULAR_V1, 0.4, 0.2, 1.75)
        p0, p1 = (0.1, 0.2, 0.3), (40.7, 13.1, 0.3)
        line = ps.subdivide_span(ps.LineSpan(p0, p1), position_tol_mm=1e-6, max_chord_mm=0.25)
        e = ps.chord_filament(line, section.filament_mm, e_start=2.0)
        exact = 2.0 + section.filament_mm(math.dist(p0, p1))          # M06 A·L
        self.assertLess(abs(e[-1] - exact), 64 * math.ulp(exact))
        self.assertEqual(len(e), len(line.points))
        self.assertEqual(ps.chord_filament(line, section.filament_mm, e_start=2.0, extruding=False),
                         (2.0,) * len(line.points))                      # travel ΔE = 0
        arc = ps.subdivide_span(ps.ArcSpan(ORIGIN, X, Y, 10.0, 0.0, math.pi / 2),
                                position_tol_mm=1e-3)
        e_arc = ps.chord_filament(arc, section.filament_mm)
        polyline = sum(math.dist(p, q) for p, q in zip(arc.points, arc.points[1:]))
        self.assertAlmostEqual(e_arc[-1], section.filament_mm(polyline), places=12)
        self.assertLess(polyline, 5 * math.pi)                       # chords are shorter than the arc
        fail(self, 'INVALID_PARAMETER', ps.chord_filament, arc, section.filament_mm,
             e_start=math.nan)

    def test_deterministic(self):
        def run():
            chain = [ps.BezierSpan(S_CURVE), ps.LineSpan(S_CURVE[-1], (30.0, 0.0, 0.0))]
            result = ps.subdivide_chain(chain, position_tol_mm=1e-3, max_chord_mm=0.5)
            return result.points, result.chord_params, result.to_json()
        self.assertEqual(run(), run())


CHILD_CASES = ('StraightTest', 'CurveTest', 'ContractTest')


class ActivePathSubdivisionTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_path_subdivision(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActivePathSubdivisionTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActivePathSubdivisionTests, CHILD_CASES)
