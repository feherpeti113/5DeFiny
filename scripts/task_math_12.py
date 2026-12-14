"""TASK-MATH-12 – Adaptive numerical integration: scoped evidence.

Command (writes ``headless_results/task_math_12/evidence.json``):

  evidence   analytic references, tolerance sweep (estimated vs actual error and
             evaluations), uniform comparison at comparable actual accuracy (plain
             composite Simpson and the same extrapolated rule on equal leaves), fail-closed cases, missed-feature demonstration, constant-area
             straight-segment compatibility with ``extrusion_math``, determinism and an
             active-caller import audit. Uses the active source tree only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_12'
ACTIVE = ROOT / 'versions' / (
    'v' + (ROOT / 'VERSION').read_text(encoding='utf-8').strip()) / 'source'

TASK_ID = 'TASK-MATH-12'
TASK_TITLE = 'Adaptív numerikus integrálás'
TASK_STATUS = 'Kész (G0–G3, scoped; önálló kernel, bekötés PLANNED)'
PREREQUISITES = tuple(f'TASK-MATH-{number:02d}' for number in range(1, 12)) + ('TASK-MATH-11B',)

PARABOLA_L = math.sqrt(17.0) + math.asinh(4.0) / 4.0
RAMP = dict(a0=0.08, da=0.04, k=200.0, tc=0.6)


def _setup():
    sys.path.insert(0, str(ACTIVE))
    from core.slicing import adaptive_integration as ai
    from core.slicing import extrusion_math as em
    return ai, em


def ramp_area(t, a0=RAMP['a0'], da=RAMP['da'], k=RAMP['k'], tc=RAMP['tc']):
    return a0 + da * (1.0 + math.tanh(k * (t - tc))) / 2.0


def ramp_exact(t0, t1, a0=RAMP['a0'], da=RAMP['da'], k=RAMP['k'], tc=RAMP['tc']):
    def primitive(t):
        x = k * (t - tc)
        logcosh = abs(x) + math.log1p(math.exp(-2.0 * abs(x))) - math.log(2.0)
        return a0 * t + da / 2.0 * (t + logcosh / k)
    return primitive(t1) - primitive(t0)


def cases(ai):
    """name → (integrand f(t), a, b, exact, unit, how the result is produced)."""
    speed = lambda d: (lambda t: math.hypot(*d(t)))                # noqa: E731
    parabola = lambda t: (1.0, 2.0 * t)                             # noqa: E731
    cycloid = lambda t: (2 * (1 - math.cos(t)), 2 * math.sin(t))    # noqa: E731
    return {
        'constant_3_on_0_2': (lambda t: 3.0, 0.0, 2.0, 6.0, '-'),
        'quintic_on_-1_2': (lambda t: t ** 5 - 2 * t ** 4 + t, -1.0, 2.0,
                            (2 ** 6 - 1) / 6 - 2 * (2 ** 5 + 1) / 5 + 1.5, '-'),
        'sin_on_0_pi': (math.sin, 0.0, math.pi, 2.0, '-'),
        'circle_r5_270deg_length': (speed(lambda t: (-5 * math.sin(t), 5 * math.cos(t))),
                                    0.0, 1.5 * math.pi, 7.5 * math.pi, 'mm'),
        'parabola_length_0_2': (speed(parabola), 0.0, 2.0, PARABOLA_L, 'mm'),
        'cycloid_r2_arch_length': (speed(cycloid), 0.0, 2 * math.pi, 16.0, 'mm'),
        'parabola_linear_area_volume': (
            lambda t: (0.08 + 0.02 * t) * math.hypot(*parabola(t)), 0.0, 2.0,
            0.08 * PARABOLA_L + 0.02 * (17.0 ** 1.5 - 1.0) / 12.0, 'mm3'),
        'straight_5mm_tanh_ramp_volume': (lambda t: 5.0 * ramp_area(t), 0.0, 1.0,
                                          5.0 * ramp_exact(0.0, 1.0), 'mm3'),
    }


def uniform_simpson(f, a, b, n):
    """Composite Simpson with n panels: 2n + 1 evaluations."""
    h = (b - a) / (2 * n)
    ys = [f(a + j * h) if j < 2 * n else f(b) for j in range(2 * n + 1)]
    terms = [ys[0], ys[-1]] + [4.0 * y for y in ys[1:-1:2]] + [2.0 * y for y in ys[2:-1:2]]
    return h / 3.0 * math.fsum(terms)


def uniform_same_rule(f, a, b, n):
    """The adaptive leaf rule S2 + (S2 − S1)/15 on n equal leaves: 4n + 1 evaluations."""
    xs = [a + (b - a) * j / (4 * n) if j < 4 * n else b for j in range(4 * n + 1)]
    ys = [f(x) for x in xs]
    values = []
    for i in range(n):
        y = ys[4 * i:4 * i + 5]
        h = xs[4 * i + 4] - xs[4 * i]
        s1 = h / 6.0 * (y[0] + 4.0 * y[2] + y[4])
        s2 = h / 12.0 * (y[0] + 4.0 * y[1] + 2.0 * y[2] + 4.0 * y[3] + y[4])
        values.append(s2 + (s2 - s1) / 15.0)
    return math.fsum(values)


def uniform_to_target(f, a, b, exact, target, rule=uniform_simpson, per_panel=2,
                      cap=1 << 18):
    """An n (doubling, then bisection) with |uniform − exact| ≤ target.

    The error of a uniform rule need not be monotone in n, so n is a found value
    meeting the target, not a proven minimum.
    """
    err = lambda n: abs(rule(f, a, b, n) - exact)                   # noqa: E731
    n = 1
    while err(n) > target:
        n *= 2
        if n > cap:
            return {'reached': False, 'panels_cap': cap}
    lo, hi = n // 2, n
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if err(mid) <= target else (mid, hi)
    return {'reached': True, 'panels': hi, 'evaluations': per_panel * hi + 1,
            'actual_error': err(hi),
            'search': 'doubling+bisection; found n, not a proven minimum'}


def record(result, exact):
    out = result.to_json()
    out['exact'] = exact
    out['actual_error'] = abs(result.value - exact)
    out['actual_relative_error'] = out['actual_error'] / abs(exact) if exact else None
    out['estimate_covers_actual'] = result.error_estimate >= out['actual_error']
    return out


def fail_code(ai, func, *args, **kw):
    try:
        func(*args, **kw)
    except ai.IntegrationError as exc:
        keep = ('evaluations', 'max_evaluations', 'depth', 'max_depth', 'interval', 't',
                'partial_value', 'partial_error_estimate', 'intervals')
        return {'code': exc.code, **{k: exc.diagnostics[k] for k in keep
                                      if k in exc.diagnostics}}
    return {'code': None}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def evidence():
    ai, em = _setup()
    table = cases(ai)
    data = {'task': TASK_ID, 'kernel': ai.KERNEL_VERSION, 'python': sys.version.split()[0],
            'error_semantics': ai.ERROR_SEMANTICS}

    analytic = {}
    for name, (f, a, b, exact, unit) in table.items():
        rel = 1e-12 if name.startswith('constant') else 1e-10
        analytic[name] = {'unit': unit, 'abs_tol': 0.0, 'rel_tol': rel,
                          **record(ai.integrate(f, a, b, abs_tol=0.0, rel_tol=rel), exact)}
    c = 1.0 / math.e
    kink = lambda t: abs(t - c)                                     # noqa: E731
    kink_exact = (c * c + (1.0 - c) ** 2) / 2.0
    analytic['kink_at_1_over_e_with_breakpoint'] = record(
        ai.integrate(kink, 0.0, 1.0, abs_tol=1e-12, rel_tol=0.0, breakpoints=[c]), kink_exact)
    analytic['kink_at_1_over_e_without_breakpoint'] = record(
        ai.integrate(kink, 0.0, 1.0, abs_tol=1e-12, rel_tol=0.0), kink_exact)
    analytic['jump_1_to_3_at_1_over_e_piecewise'] = record(ai.integrate_piecewise(
        [(lambda t: 1.0, 0.0, c), (lambda t: 3.0, c, 1.0)], abs_tol=1e-12, rel_tol=0.0),
        c + 3.0 * (1.0 - c))
    analytic['jump_1_to_3_at_1_over_e_single_function'] = record(ai.integrate(
        lambda t: 1.0 if t < c else 3.0, 0.0, 1.0, abs_tol=1e-12, rel_tol=0.0),
        c + 3.0 * (1.0 - c))
    data['analytic'] = analytic

    sweep = {}
    for name in ('parabola_length_0_2', 'straight_5mm_tanh_ramp_volume', 'sin_on_0_pi'):
        f, a, b, exact, unit = table[name]
        rows = []
        for rel in (1e-3, 1e-5, 1e-7, 1e-9, 1e-11, 1e-13):
            r = record(ai.integrate(f, a, b, abs_tol=0.0, rel_tol=rel), exact)
            rows.append({k: r[k] for k in ('rel_tol', 'value', 'error_estimate', 'actual_error',
                                           'actual_relative_error', 'estimate_covers_actual',
                                           'evaluations', 'intervals', 'max_depth')})
        sweep[name] = {'unit': unit, 'exact': exact, 'rows': rows}
    data['tolerance_sweep'] = sweep

    compare = {}
    for name in ('sin_on_0_pi', 'parabola_length_0_2', 'cycloid_r2_arch_length',
                 'straight_5mm_tanh_ramp_volume'):
        f, a, b, exact, unit = table[name]
        for rel in (1e-6, 1e-10):
            adaptive = ai.integrate(f, a, b, abs_tol=0.0, rel_tol=rel)
            actual = abs(adaptive.value - exact)
            target = max(actual, 2.0 * math.ulp(exact))
            compare[f'{name}@rel{rel:g}'] = {
                'adaptive_evaluations': adaptive.evaluations, 'adaptive_actual_error': actual,
                'target_actual_error': target,
                'uniform': uniform_to_target(f, a, b, exact, target),
                'uniform_same_rule': uniform_to_target(f, a, b, exact, target,
                                                       uniform_same_rule, 4)}
    f, a, b, exact, _unit = table['straight_5mm_tanh_ramp_volume']
    key = 'straight_5mm_tanh_ramp_volume@rel1e-10'
    panels = compare[key]['uniform'].get('panels')
    timing = {}
    if panels:
        for label, run in (('adaptive', lambda: ai.integrate(f, a, b, abs_tol=0.0, rel_tol=1e-10)),
                           ('uniform', lambda: uniform_simpson(f, a, b, panels))):
            best = math.inf
            for _ in range(3):
                start = time.perf_counter()
                run()
                best = min(best, time.perf_counter() - start)
            timing[label + '_seconds_min_of_3'] = best
    data['uniform_comparison'] = compare
    data['timing_brief'] = {'case': key, **timing}

    bump_c, bump_s = 0.37, 1e-3
    bump = lambda t: math.exp(-((t - bump_c) / bump_s) ** 2)        # noqa: E731
    bump_exact = bump_s * math.sqrt(math.pi)
    data['missed_feature'] = {
        'integrand': 'exp(-((t-0.37)/1e-3)^2) on [0, 1]', 'exact': bump_exact,
        'without_breakpoint': record(ai.integrate(bump, 0.0, 1.0, abs_tol=1e-12, rel_tol=1e-9),
                                     bump_exact),
        'with_breakpoint_at_feature': record(ai.integrate(
            bump, 0.0, 1.0, abs_tol=1e-12, rel_tol=1e-9, breakpoints=[bump_c]), bump_exact)}

    step = lambda t: 0.0 if t < 1.0 / 3.0 else 1.0                  # noqa: E731
    ok = dict(abs_tol=1e-9, rel_tol=1e-9)
    tiny = math.nextafter(math.nextafter(1.0, 2.0), 2.0)
    data['fail_closed'] = {
        'zero_interval': ai.integrate(math.sin, 1.5, 1.5, **ok).to_json(),
        'reversed_scalar_is_oriented': ai.integrate(math.exp, 1.0, 0.0, abs_tol=0.0,
                                                    rel_tol=1e-10).to_json(),
        'reversed_path': fail_code(ai, ai.curve_length, lambda t: (1.0, 0.0), 1.0, 0.0, **ok),
        'nan_bound': fail_code(ai, ai.integrate, math.sin, math.nan, 1.0, **ok),
        'invalid_tolerance': fail_code(ai, ai.integrate, math.sin, 0.0, 1.0,
                                       abs_tol=0.0, rel_tol=0.0),
        'nonfinite_sample': fail_code(ai, ai.integrate, lambda t: math.inf if t == 0.5 else t,
                                      0.0, 1.0, **ok),
        'negative_area': fail_code(ai, ai.bead_volume, lambda t: (1.0, 0.0),
                                   lambda t: 0.5 - t, 0.0, 1.0, **ok),
        'budget_exhausted': fail_code(ai, ai.integrate, math.sin, 0.0, 3.0, abs_tol=0.0,
                                      rel_tol=1e-15, max_evaluations=50),
        'depth_limit': fail_code(ai, ai.integrate, step, 0.0, 1.0, abs_tol=1e-12,
                                 rel_tol=0.0, max_depth=5),
        'stagnation_step_function': fail_code(ai, ai.integrate, step, 0.0, 1.0,
                                              abs_tol=1e-300, rel_tol=0.0, max_depth=2000,
                                              max_evaluations=10 ** 6),
        'stagnation_two_ulp_interval': fail_code(ai, ai.integrate, math.sin, 1.0, tiny, **ok),
    }

    section = em.CrossSection.make(em.RECTANGULAR_V1, 0.4, 0.2, 1.75)
    compat = []
    for a, b in (((0.0, 0.0), (10.0, 0.0)), ((1.25, -3.5), (7.0, 2.125)),
                 ((0.0, 0.0), (0.3, 0.4))):
        delta = (b[0] - a[0], b[1] - a[1])
        length = math.dist(a, b)
        m = ai.bead_material(lambda t: delta, lambda t: section.bead_area_mm2, 0.0, 1.0, 1.75,
                             abs_tol=1e-15, rel_tol=1e-12)
        exact_v, exact_e = section.volume_mm3(length), section.filament_mm(length)
        compat.append({'start': a, 'end': b, 'length_mm': length,
                       'exact_volume_mm3': exact_v, 'adaptive_volume_mm3': m.volume.value,
                       'volume_diff_ulps': abs(m.volume.value - exact_v) / math.ulp(exact_v),
                       'exact_filament_mm': exact_e, 'adaptive_filament_mm': m.filament_mm,
                       'filament_diff_ulps': abs(m.filament_mm - exact_e) / math.ulp(exact_e),
                       'evaluations': m.volume.evaluations})
    data['constant_area_straight_compatibility'] = {
        'note': 'exact kernel stays the production path; adaptive result only cross-checked',
        'cross_section': section.to_json(), 'segments': compat}

    runs = [json.dumps({n: ai.integrate(f, a, b, abs_tol=0.0, rel_tol=1e-10).to_json()
                        for n, (f, a, b, _e, _u) in table.items()}, sort_keys=True)
            for _ in range(2)]
    data['determinism'] = {'identical_json_two_runs': runs[0] == runs[1],
                           'sha256': hashlib.sha256(runs[0].encode()).hexdigest()}

    core = ACTIVE / 'core'
    callers = sorted(str(p.relative_to(ACTIVE)) for p in core.rglob('*.py')
                     if p.name != 'adaptive_integration.py'
                     and 'adaptive_integration' in p.read_text(encoding='utf-8'))
    data['active_caller_audit'] = {
        'modules_referencing_kernel': callers,
        'integration_status': 'PLANNED' if not callers else 'CONNECTED',
        'sha256': {name: sha(core / name) for name in (
            'slicer.py', 'slicing/extrusion_math.py', 'slicing/deposition_process.py',
            'machine/calibration.py', 'slicing/adaptive_integration.py')}}

    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / 'evidence.json'
    target.write_text(json.dumps(data, indent=1, allow_nan=False) + '\n', encoding='utf-8')
    print(target)
    print(json.dumps({'analytic_max_rel_error': max(
        v['actual_relative_error'] or 0.0 for v in analytic.values()),
        'determinism': data['determinism']['identical_json_two_runs'],
        'callers': callers}, indent=1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('evidence',))
    args = parser.parse_args()
    if args.command == 'evidence':
        evidence()


if __name__ == '__main__':
    main()
