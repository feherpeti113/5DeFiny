"""TASK-MATH-12: adaptive Simpson kernel against analytic references and its fail-closed contract."""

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
    from core.slicing import adaptive_integration as ai
    from core.slicing import extrusion_math as em

PARABOLA_L = math.sqrt(17.0) + math.asinh(4.0) / 4.0     # (t, t²), t ∈ [0, 2]


def parabola(t):
    return (1.0, 2.0 * t)


def ramp_area(t, a0=0.08, da=0.04, k=200.0, tc=0.6):
    return a0 + da * (1.0 + math.tanh(k * (t - tc))) / 2.0


def ramp_exact(t0, t1, a0=0.08, da=0.04, k=200.0, tc=0.6):
    def primitive(t):
        x = k * (t - tc)
        logcosh = abs(x) + math.log1p(math.exp(-2.0 * abs(x))) - math.log(2.0)
        return a0 * t + da / 2.0 * (t + logcosh / k)
    return primitive(t1) - primitive(t0)


def fail(test, code, func, *args, **kw):
    with test.assertRaises(ai.IntegrationError) as ctx:
        func(*args, **kw)
    test.assertEqual(ctx.exception.code, code)
    return ctx.exception.diagnostics


class ScalarTest(unittest.TestCase):
    def test_constant_and_polynomials(self):
        r = ai.integrate(lambda t: 3.0, 0.0, 2.0, abs_tol=0.0, rel_tol=1e-12)
        self.assertEqual((r.value, r.error_estimate, r.evaluations, r.status),
                         (6.0, 0.0, 5, ai.CONVERGED))
        cubic = ai.integrate(lambda t: t ** 3 - t, -1.0, 2.0, abs_tol=1e-12, rel_tol=1e-12)
        self.assertEqual(cubic.evaluations, 5)
        self.assertAlmostEqual(cubic.value, 2.25, delta=1e-15)
        exact = (2 ** 6 - 1) / 6 - 2 * (2 ** 5 + 1) / 5 + 1.5     # t⁵ − 2t⁴ + t on [−1, 2]
        quintic = ai.integrate(lambda t: t ** 5 - 2 * t ** 4 + t, -1.0, 2.0,
                               abs_tol=0.0, rel_tol=1e-6)
        self.assertLess(abs(quintic.value - exact), 1e-14)
        self.assertGreater(quintic.error_estimate, 0.0)   # S2 estimate: conservative here

    def test_sin_tightening_tolerance(self):
        previous = None
        for rel in (1e-4, 1e-7, 1e-10, 1e-13):
            r = ai.integrate(math.sin, 0.0, math.pi, abs_tol=0.0, rel_tol=rel)
            actual = abs(r.value - 2.0)
            self.assertLessEqual(r.error_estimate, rel * abs(r.value))
            self.assertLessEqual(actual, rel * 2.0)
            if previous is not None:
                self.assertGreaterEqual(r.evaluations, previous.evaluations)
            previous = r

    def test_zero_and_reversed_interval(self):
        calls = []
        r = ai.integrate(lambda t: calls.append(t) or 1.0, 1.5, 1.5, abs_tol=1e-9, rel_tol=0.0)
        self.assertEqual((r.value, r.status, r.evaluations, calls), (0.0, ai.ZERO_INTERVAL, 0, []))
        forward = ai.integrate(math.exp, 0.0, 1.0, abs_tol=0.0, rel_tol=1e-10)
        backward = ai.integrate(math.exp, 1.0, 0.0, abs_tol=0.0, rel_tol=1e-10)
        self.assertEqual(backward.value, -forward.value)
        self.assertEqual((backward.orientation, backward.evaluations), (-1, forward.evaluations))

    def test_kink_breakpoint_and_piecewise_jump(self):
        c = 1.0 / math.e
        exact = (c * c + (1.0 - c) ** 2) / 2.0
        kink = lambda t: abs(t - c)                              # noqa: E731
        split = ai.integrate(kink, 0.0, 1.0, abs_tol=1e-12, rel_tol=0.0, breakpoints=[c, 0.0])
        self.assertEqual((split.evaluations, split.pieces), (9, 2))
        self.assertLess(abs(split.value - exact), 1e-15)
        blind = ai.integrate(kink, 0.0, 1.0, abs_tol=1e-12, rel_tol=0.0)
        self.assertGreater(blind.evaluations, split.evaluations)
        jump = ai.integrate_piecewise([(lambda t: 1.0, 0.0, c), (lambda t: 3.0, c, c),
                                       (lambda t: 3.0, c, 1.0)], abs_tol=1e-12, rel_tol=0.0)
        self.assertEqual((jump.evaluations, jump.pieces), (10, 2))
        self.assertLess(abs(jump.value - (c + 3.0 * (1.0 - c))), 1e-15)

    def test_invalid_inputs(self):
        ok = dict(abs_tol=1e-9, rel_tol=1e-9)
        for a, b in ((math.nan, 1.0), (0.0, math.inf), (True, 1.0), ('0', 1.0)):
            fail(self, 'INVALID_BOUND', ai.integrate, math.sin, a, b, **ok)
        fail(self, 'INTERVAL_TOO_WIDE', ai.integrate, math.sin, -1e308, 1e308, **ok)
        for tol in (dict(abs_tol=0.0, rel_tol=0.0), dict(abs_tol=-1.0, rel_tol=0.0),
                    dict(abs_tol=math.nan, rel_tol=1e-6), dict(abs_tol=0.0, rel_tol=1.0)):
            fail(self, 'INVALID_TOLERANCE', ai.integrate, math.sin, 0.0, 1.0, **tol)
        for budget in (dict(max_evaluations=0), dict(max_depth=-1), dict(max_evaluations=2.5)):
            fail(self, 'INVALID_BUDGET', ai.integrate, math.sin, 0.0, 1.0, **ok, **budget)
        for points in ([1.5], [math.nan]):
            fail(self, 'INVALID_BREAKPOINT', ai.integrate, math.sin, 0.0, 1.0,
                 breakpoints=points, **ok)
        d = fail(self, 'NONFINITE_SAMPLE', ai.integrate,
                 lambda t: math.inf if t == 0.5 else t, 0.0, 1.0, **ok)
        self.assertEqual(d['t'], 0.5)
        fail(self, 'INVALID_SAMPLE', ai.integrate, lambda t: None, 0.0, 1.0, **ok)
        fail(self, 'INVALID_SAMPLE', ai.integrate, lambda t: 1j, 0.0, 1.0, **ok)
        fail(self, 'INVALID_PIECES', ai.integrate_piecewise,
             [(math.sin, 0.0, 1.0), (math.sin, 1.5, 2.0)], **ok)
        fail(self, 'INVALID_PIECES', ai.integrate_piecewise, [], **ok)

    def test_unconverged_never_accepted(self):
        step = lambda t: 0.0 if t < 1.0 / 3.0 else 1.0           # noqa: E731
        d = fail(self, 'SUBDIVISION_STAGNATION', ai.integrate, step, 0.0, 1.0,
                 abs_tol=1e-300, rel_tol=0.0, max_depth=2000, max_evaluations=10 ** 6)
        self.assertGreater(d['partial_error_estimate'], 1e-300)
        d = fail(self, 'DEPTH_LIMIT_REACHED', ai.integrate, step, 0.0, 1.0,
                 abs_tol=1e-12, rel_tol=0.0, max_depth=5)
        self.assertEqual(d['depth'], 5)
        d = fail(self, 'EVALUATION_BUDGET_EXHAUSTED', ai.integrate, math.sin, 0.0, 3.0,
                 abs_tol=0.0, rel_tol=1e-15, max_evaluations=50)
        self.assertLessEqual(d['evaluations'], 50)
        self.assertIn('partial_value', d)
        tiny = math.nextafter(math.nextafter(1.0, 2.0), 2.0)       # 2 ulps: no 5-node stencil
        fail(self, 'SUBDIVISION_STAGNATION', ai.integrate, math.sin, 1.0, tiny,
             abs_tol=1e-9, rel_tol=0.0)
        fail(self, 'EVALUATION_BUDGET_EXHAUSTED', ai.integrate, math.sin, 0.0, 1.0,
             abs_tol=1e-9, rel_tol=0.0, max_evaluations=4)

    def test_missed_feature_risk(self):
        c, s = 0.37, 1e-3
        bump = lambda t: math.exp(-((t - c) / s) ** 2)           # noqa: E731
        exact = s * math.sqrt(math.pi)
        blind = ai.integrate(bump, 0.0, 1.0, abs_tol=1e-12, rel_tol=1e-9)
        self.assertEqual(blind.status, ai.CONVERGED)              # reported converged ...
        self.assertGreater(abs(blind.value - exact), 0.9 * exact)  # ... but the bump is missed
        known = ai.integrate(bump, 0.0, 1.0, abs_tol=1e-12, rel_tol=1e-9, breakpoints=[c])
        self.assertLess(abs(known.value - exact), 1e-8 * exact)

    def test_deterministic(self):
        run = lambda: ai.integrate(lambda t: math.exp(-t) * math.cos(7 * t), 0.0, 3.0,  # noqa
                                   abs_tol=0.0, rel_tol=1e-11, breakpoints=[1.0]).to_json()
        self.assertEqual(repr(run()), repr(run()))


class PathTest(unittest.TestCase):
    def test_curve_lengths(self):
        cases = (
            (lambda t: (-5 * math.sin(t), 5 * math.cos(t)), 0.0, 1.5 * math.pi, 7.5 * math.pi),
            (lambda t: (-2 * math.sin(t), 2 * math.cos(t), 0.5), 0.0, 4 * math.pi,
             4 * math.pi * math.sqrt(4.25)),
            (parabola, 0.0, 2.0, PARABOLA_L),
            (lambda t: (2 * (1 - math.cos(t)), 2 * math.sin(t)), 0.0, 2 * math.pi, 16.0),
        )
        for derivative, t0, t1, exact in cases:
            r = ai.curve_length(derivative, t0, t1, abs_tol=0.0, rel_tol=1e-10)
            self.assertLessEqual(abs(r.value - exact), 1e-10 * exact, exact)

    def test_variable_area_volume_and_filament(self):
        a0, a1, d = 0.08, 0.02, 1.75
        exact = a0 * PARABOLA_L + a1 * (17.0 ** 1.5 - 1.0) / 12.0
        m = ai.bead_material(parabola, lambda t: a0 + a1 * t, 0.0, 2.0, d,
                             abs_tol=0.0, rel_tol=1e-10)
        self.assertLessEqual(abs(m.volume.value - exact), 1e-10 * exact)
        self.assertEqual(m.filament_area_mm2, em.filament_area_mm2(d))
        self.assertEqual(m.filament_mm, m.volume.value / em.filament_area_mm2(d))
        self.assertEqual(m.to_json()['physical_status'], 'IDEALISED_NOT_QUALIFIED')
        ramp = ai.bead_volume(lambda t: (3.0, 4.0), ramp_area, 0.0, 1.0,
                              abs_tol=0.0, rel_tol=1e-9)
        self.assertLessEqual(abs(ramp.value - 5.0 * ramp_exact(0.0, 1.0)),
                             1e-9 * ramp.value)

    def test_constant_area_straight_matches_exact_kernel(self):
        section = em.CrossSection.make(em.RECTANGULAR_V1, 0.4, 0.2, 1.75)
        for a, b in (((0.0, 0.0), (10.0, 0.0)), ((1.25, -3.5), (7.0, 2.125)),
                     ((0.0, 0.0), (0.3, 0.4))):
            delta = (b[0] - a[0], b[1] - a[1])
            length = math.dist(a, b)
            m = ai.bead_material(lambda t: delta, lambda t: section.bead_area_mm2, 0.0, 1.0,
                                 1.75, abs_tol=1e-15, rel_tol=1e-12)
            self.assertEqual(m.volume.evaluations, 5)
            self.assertLessEqual(abs(m.volume.value - section.volume_mm3(length)),
                                 4 * math.ulp(section.volume_mm3(length)))
            self.assertLessEqual(abs(m.filament_mm - section.filament_mm(length)),
                                 4 * math.ulp(section.filament_mm(length)))

    def test_path_contract(self):
        ok = dict(abs_tol=1e-9, rel_tol=1e-9)
        fail(self, 'REVERSED_INTERVAL', ai.curve_length, parabola, 2.0, 0.0, **ok)
        fail(self, 'REVERSED_INTERVAL', ai.bead_volume, parabola, lambda t: 1.0, 1.0, 0.0, **ok)
        zero = ai.bead_material(parabola, lambda t: 1.0, 1.0, 1.0, 1.75, **ok)
        self.assertEqual((zero.volume.value, zero.filament_mm, zero.volume.evaluations),
                         (0.0, 0.0, 0))
        fail(self, 'NEGATIVE_AREA', ai.bead_volume, parabola, lambda t: 0.5 - t, 0.0, 1.0, **ok)
        fail(self, 'NONFINITE_SAMPLE', ai.bead_volume, parabola, lambda t: math.nan,
             0.0, 1.0, **ok)
        fail(self, 'NONFINITE_SAMPLE', ai.curve_length, lambda t: (1.0, math.inf),
             0.0, 1.0, **ok)
        fail(self, 'INVALID_DERIVATIVE', ai.curve_length, lambda t: 1.0, 0.0, 1.0, **ok)
        fail(self, 'INVALID_DERIVATIVE', ai.curve_length, lambda t: (), 0.0, 1.0, **ok)
        fail(self, 'INVALID_SAMPLE', ai.curve_length, lambda t: ('1', 0.0), 0.0, 1.0, **ok)
        with self.assertRaises(em.ExtrusionModelError):
            ai.bead_material(parabola, lambda t: 1.0, 0.0, 1.0, 0.0, **ok)


CHILD_CASES = ('ScalarTest', 'PathTest')


class ActiveAdaptiveIntegrationTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_adaptive_integration(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveAdaptiveIntegrationTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveAdaptiveIntegrationTests, CHILD_CASES)
