"""TASK-MATH-13 – Adaptive path subdivision: scoped evidence.

Command (writes ``headless_results/task_math_13/evidence.json``):

  evidence   G0 consumer audit of the live straight-line densification (point counts,
             measured chord / max_step), bitwise reproduction of the live densified
             output on two real slicer meshes, analytic references (line, circular arc
             against the exact sagitta, parabola with its tight bound, cubic Bézier
             adaptive vs global-uniform vs uniform max-step counts), the adversarial
             sine (midpoint-only acceptance vs the certified rule), the M12 length
             estimate as a non-bound, fail-closed cases, determinism and an
             active-caller import audit. Uses the active source tree only; no timing
             (the live densification is not changed).
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_13'
ACTIVE = ROOT / 'versions' / (
    'v' + (ROOT / 'VERSION').read_text(encoding='utf-8').strip()) / 'source'

TASK_ID = 'TASK-MATH-13'
TASK_TITLE = 'Adaptív pályafelbontás'
TASK_STATUS = 'Kész (G0–G3, scoped; önálló kernel, bekötés PLANNED)'
PREREQUISITES = tuple(f'TASK-MATH-{number:02d}' for number in range(1, 13)) + ('TASK-MATH-11B',)

ORIGIN, X, Y = (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
S_CURVE = [(0.0, 0.0, 0.0), (5.0, 10.0, 0.0), (15.0, -10.0, 0.0), (20.0, 0.0, 0.0)]
MILD_CURVE = [(0.0, 0.0, 0.0), (40.0, 0.0, 0.0), (40.0, 0.0, 0.0), (40.0, 2.0, 0.0)]
PARABOLA = [(-2.0, 2.0, 0.0), (0.0, -2.0, 0.0), (2.0, 2.0, 0.0)]
STEP = 0.25                                    # live PATH_FOLLOW_STEP_MM


def _setup():
    sys.path.insert(0, str(ACTIVE))
    from core import slicer
    from core.slicing import adaptive_integration as ai
    from core.slicing import path_subdivision as ps
    return slicer, ai, ps


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def bezier_exact(ctrl, t):
    pts = [tuple(Fraction(c) for c in p) for p in ctrl]
    while len(pts) > 1:
        pts = [tuple(a + (b - a) * t for a, b in zip(p, q)) for p, q in zip(pts, pts[1:])]
    return pts[0]


def bezier_actual(ctrl, result, samples=32):
    """Exact max over sample parameters of the parametric deviation (sqrt at the end)."""
    worst = Fraction(0)
    for (u, v), q0, q1 in zip(result.chord_params, result.points, result.points[1:]):
        fu, fv = Fraction(u), Fraction(v)
        for j in range(1, samples):
            s = Fraction(j, samples)
            exact = bezier_exact(ctrl, fu + (fv - fu) * s)
            chord = tuple(Fraction(a) + (Fraction(b) - Fraction(a)) * s for a, b in zip(q0, q1))
            worst = max(worst, sum((x - y) ** 2 for x, y in zip(exact, chord)))
    return math.sqrt(worst)


def float_actual(func, result, samples=256):
    worst = 0.0
    for (u, v), q0, q1 in zip(result.chord_params, result.points, result.points[1:]):
        for j in range(1, samples):
            s = j / samples
            worst = max(worst, math.dist(func(u + (v - u) * s),
                                         tuple(a + (b - a) * s for a, b in zip(q0, q1))))
    return worst


def summary(result):
    return {'status': result.status, 'chords': len(result.points) - 1,
            'evaluations': result.evaluations, 'max_depth': result.max_depth,
            'certified_bound_mm': result.max_error_bound_mm, 'max_chord_mm': result.max_chord_mm}


def fail_code(ps, func, *args, **kw):
    try:
        func(*args, **kw)
    except ps.SubdivisionError as exc:
        return {'code': exc.code, 'status': exc.diagnostics['status']}
    return {'code': None, 'status': 'ACCEPTED'}


def resample_like_densify(ps, segments):
    """Kernel resampling of each segment's polyline (LineSpan chain, max_chord = STEP)."""
    out = []
    for segment in segments:
        pts = [(p.x, p.y, p.z) for p in segment.points]
        if len(pts) < 2:
            out.append(tuple(pts))
            continue
        chain = [ps.LineSpan(p, q) for p, q in zip(pts, pts[1:])]
        out.append(ps.subdivide_chain(chain, position_tol_mm=1e-6, max_chord_mm=STEP).points)
    return out


def live_cases(slicer, ps):
    import trimesh
    meshes = {
        'small_box_10x10x2_lh1.0': (trimesh.creation.box(extents=(10.0, 10.0, 2.0)),
                                    dict(layer_height=1.0, infill=20.0, include_travel=True)),
        'dense_cylinder_r10_h2_64sec_lh0.5': (
            trimesh.creation.cylinder(radius=10.0, height=2.0, sections=64),
            dict(layer_height=0.5, infill=20.0, include_travel=True)),
    }
    out = {}
    for name, (mesh, kw) in meshes.items():
        live = slicer.generate_planar_segments(mesh, path_step_mm=STEP, **kw)
        raw = slicer.generate_planar_segments(mesh, path_step_mm=1e9, **kw)  # steps = 1
        kernel = resample_like_densify(ps, raw)
        live_xyz = [tuple((p.x, p.y, p.z) for p in s.points) for s in live]
        chords = [math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))
                  for s in live for a, b in zip(s.points, s.points[1:])]
        out[name] = {
            'segments': len(live), 'travel_segments': sum(s.kind == 'travel' for s in live),
            'polyline_vertices_before_densify': sum(len(s.points) for s in raw),
            'live_densified_points': sum(len(s) for s in live_xyz),
            'kernel_points': sum(len(s) for s in kernel),
            'kernel_positions_bitwise_equal_live': kernel == live_xyz,
            'max_measured_chord_over_step': max(chords) / STEP,
            'chords_above_step': sum(c > STEP for c in chords),
            'max_excess_over_step_mm': max(0.0, max(chords) - STEP)}
    return out


def evidence():
    slicer, ai, ps = _setup()
    data = {'task': TASK_ID, 'kernel': ps.KERNEL_VERSION, 'python': sys.version.split()[0],
            'live_step_mm': STEP}

    # --- G0: live densification contract and its reproduction --------------------------------
    data['live_densify'] = {
        'rule': 'steps = max(1, ceil(|p1 - p0| / max_step)); r = k/steps; p0 + (p1 - p0) r; '
                'end points kept; normals nlerp; e, f linear (slicer._densify_segments)',
        'minimality': 'ceil(d/s) is the smallest equal count with nominal step d/n <= s',
        'cases': live_cases(slicer, ps)}

    # --- G2: analytic references ------------------------------------------------------------
    analytic = {}
    p0, p1 = (0.1, 0.2, 0.3), (123.456, -78.9, 4.25)
    line = ps.subdivide_span(ps.LineSpan(p0, p1), position_tol_mm=1e-9, max_chord_mm=0.37)
    analytic['line'] = {**summary(line), 'note': 'deviation = rounding only (exact line)'}

    radius = 10.0
    circle = lambda t: (radius * math.cos(t), radius * math.sin(t), 0.0)   # noqa: E731
    arc_rows = []
    for tol, chord in ((1e-2, None), (1e-3, None), (1e-4, None), (1e-2, STEP), (1e-3, STEP)):
        r = ps.subdivide_span(ps.ArcSpan(ORIGIN, X, Y, radius, 0.0, math.pi / 2),
                              position_tol_mm=tol, max_chord_mm=chord)
        arc_rows.append({
            'position_tol_mm': tol, 'max_chord_limit_mm': chord, **summary(r),
            'minimal_uniform_chords_for_bound': math.ceil((math.pi / 2) / math.sqrt(8 * tol / radius)),
            'max_exact_sagitta_mm': max(radius * (1 - math.cos((v - u) / 2))
                                        for u, v in r.chord_params),
            'max_sampled_param_deviation_mm': float_actual(circle, r),
            'uniform_step_0.25_chords': math.ceil(radius * math.pi / 2 / STEP)})
    analytic['circular_arc_R10_90deg'] = arc_rows

    parabola_rows = []
    for tol in (1e-2, 1e-3, 1e-5):
        r = ps.subdivide_span(ps.BezierSpan(PARABOLA), position_tol_mm=tol)
        parabola_rows.append({'position_tol_mm': tol, **summary(r),
                              'minimal_uniform_chords': math.ceil(math.sqrt(16 / (8 * tol))),
                              'max_exact_param_deviation_mm': bezier_actual(PARABOLA, r, 2)})
    analytic['parabola_y_eq_x2_over_2'] = parabola_rows

    cubic_rows = []
    for name, ctrl in (('s_curve', S_CURVE), ('mild_end_bend', MILD_CURVE)):
        model = ps._Model(ps.BezierSpan(ctrl))
        global_m = math.sqrt(float(model.bound2(0.0, 1.0)))
        speed = lambda t, c=ctrl: tuple(float(x) for x in _bezier_derivative(c, t))  # noqa: E731
        length = ai.curve_length(speed, 0.0, 1.0, abs_tol=0.0, rel_tol=1e-10)
        for tol in (1e-2, 1e-3):
            r = ps.subdivide_span(ps.BezierSpan(ctrl), position_tol_mm=tol)
            cubic_rows.append({
                'curve': name, 'position_tol_mm': tol, **summary(r),
                'global_uniform_chords': math.ceil(math.sqrt(global_m / (8 * tol))),
                'max_sampled_exact_deviation_mm': bezier_actual(ctrl, r, 16),
                'm12_length_estimate_mm': length.value,
                'uniform_step_0.25_chords': math.ceil(length.value / STEP),
                'with_max_chord_0.25_chords': len(ps.subdivide_span(
                    ps.BezierSpan(ctrl), position_tol_mm=tol, max_chord_mm=STEP).points) - 1})
    analytic['cubic_bezier'] = cubic_rows
    data['analytic'] = analytic

    # --- adversarial sine -------------------------------------------------------------------
    a, tol = 0.5, 1e-3
    sine = lambda t: (t, a * math.sin(2 * math.pi * t), 0.0)   # noqa: E731
    mid_gap = math.dist(sine(0.5), tuple((x + y) / 2 for x, y in zip(sine(0.0), sine(1.0))))
    bound = 4 * math.pi ** 2 * a * (1 + 1e-12)
    certified = ps.subdivide_span(ps.AssertedCurveSpan(sine, 0.0, 1.0, bound, 1e-14, 'analytic'),
                                  position_tol_mm=tol)
    false_claim = ps.subdivide_span(ps.AssertedCurveSpan(sine, 0.0, 1.0, 0.0), position_tol_mm=tol)
    m12 = ai.curve_length(lambda t: (1.0, a * 2 * math.pi * math.cos(2 * math.pi * t)),
                          0.0, 1.0, abs_tol=0.0, rel_tol=1e-10)
    polyline = sum(math.dist(p, q) for p, q in zip(certified.points, certified.points[1:]))
    data['adversarial_sine'] = {
        'curve': '(t, 0.5 sin(2 pi t)), t in [0, 1]', 'position_tol_mm': tol,
        'second_derivative_bound': bound, 'bound_justification': '|p\'\'| = 4 pi^2 a |sin 2 pi t|',
        'midpoint_only': {'midpoint_gap_mm': mid_gap, 'accepts_single_chord': mid_gap <= tol,
                          'actual_max_deviation_mm': a},
        'certified_rule': {**summary(certified), 'max_sampled_deviation_mm':
                           float_actual(sine, certified)},
        'no_bound': fail_code(ps, ps.subdivide_span, ps.AssertedCurveSpan(sine, 0.0, 1.0),
                              position_tol_mm=tol),
        'false_caller_claim_M0': {**summary(false_claim),
                                  'max_sampled_deviation_mm': float_actual(sine, false_claim)},
        'm12_length': {'value_mm': m12.value, 'error_estimate': m12.error_estimate,
                       'status': m12.status, 'evaluations': m12.evaluations,
                       'certified_polyline_length_mm': polyline,
                       'note': 'quadrature estimate of length, not a deviation bound'}}

    # --- fail-closed ------------------------------------------------------------------------
    arc = ps.ArcSpan(ORIGIN, X, Y, 10.0, 0.0, math.pi)
    near = math.nextafter(1.0, 2.0)
    data['fail_closed'] = {
        'point_budget_50_arc_tol_1e-6': fail_code(ps, ps.subdivide_span, arc,
                                                  position_tol_mm=1e-6, max_points=50),
        'depth_0_arc': fail_code(ps, ps.subdivide_span, arc, position_tol_mm=1e-3, max_depth=0),
        'depth_2_cubic_tol_1e-4': fail_code(ps, ps.subdivide_span, ps.BezierSpan(S_CURVE),
                                            position_tol_mm=1e-4, max_depth=2),
        'tol_below_rounding_line_1e6': fail_code(
            ps, ps.subdivide_span, ps.LineSpan((1e6, 0.0, 0.0), (1e6, 1.0, 0.0)),
            position_tol_mm=1e-12),
        'tol_below_rounding_arc': fail_code(ps, ps.subdivide_span, arc, position_tol_mm=1e-16),
        'stagnation_one_ulp_interval': fail_code(
            ps, ps.subdivide_span, ps.AssertedCurveSpan(lambda t: (t, 0.0, 0.0), 1.0, near, 1.5e30),
            position_tol_mm=1e-3),
        'nonfinite_sample': fail_code(
            ps, ps.subdivide_span,
            ps.AssertedCurveSpan(lambda t: (t, math.nan if t > 0.3 else 0.0, 0.0), 0.0, 1.0, 1.0),
            position_tol_mm=1e-3),
        'orientation_tolerance': fail_code(ps, ps.subdivide_span, arc, position_tol_mm=1e-3,
                                           orientation_tol_deg=1.0),
        'discontinuous_chain': fail_code(ps, ps.subdivide_chain,
                                         [ps.LineSpan(ORIGIN, X), ps.LineSpan((1.0, 0.0, 1e-12), Y)],
                                         position_tol_mm=1e-3),
        'invalid_tolerance_nan': fail_code(ps, ps.subdivide_span, arc, position_tol_mm=math.nan),
        'invalid_point_inf': fail_code(ps, ps.LineSpan, ORIGIN, (math.inf, 0.0, 0.0)),
        'invalid_bezier_degree_8': fail_code(ps, ps.BezierSpan, [ORIGIN] * 9)}

    def run():
        chain = [ps.BezierSpan(S_CURVE), ps.LineSpan(S_CURVE[-1], (30.0, 0.0, 0.0))]
        r = ps.subdivide_chain(chain, position_tol_mm=1e-3, max_chord_mm=0.5)
        return json.dumps({'points': r.points, 'params': r.chord_params, 'meta': r.to_json()},
                          sort_keys=True)
    runs = [run(), run()]
    data['determinism'] = {'identical_two_runs': runs[0] == runs[1],
                           'sha256': hashlib.sha256(runs[0].encode()).hexdigest()}

    core = ACTIVE / 'core'
    callers = sorted(str(p.relative_to(ACTIVE)) for p in core.rglob('*.py')
                     if p.name != 'path_subdivision.py'
                     and 'path_subdivision' in p.read_text(encoding='utf-8'))
    data['active_caller_audit'] = {
        'modules_referencing_kernel': callers,
        'integration_status': 'PLANNED' if not callers else 'CONNECTED',
        'sha256': {name: sha(core / name) for name in (
            'slicer.py', 'path.py', 'machine/calibration.py', 'slicing/extrusion_math.py',
            'slicing/adaptive_integration.py', 'slicing/path_subdivision.py')}}

    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / 'evidence.json'
    target.write_text(json.dumps(data, indent=1, allow_nan=False) + '\n', encoding='utf-8')
    print(target)
    print(json.dumps({'live': {k: (v['kernel_positions_bitwise_equal_live'],
                                   v['live_densified_points'])
                               for k, v in data['live_densify']['cases'].items()},
                      'determinism': data['determinism']['identical_two_runs'],
                      'callers': callers}, indent=1))


def _bezier_derivative(ctrl, t):
    n = len(ctrl) - 1
    pts = [tuple(n * (b - a) for a, b in zip(p, q)) for p, q in zip(ctrl, ctrl[1:])]
    while len(pts) > 1:
        pts = [tuple(a + (b - a) * t for a, b in zip(p, q)) for p, q in zip(pts, pts[1:])]
    return pts[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('evidence',))
    args = parser.parse_args()
    if args.command == 'evidence':
        evidence()


if __name__ == '__main__':
    main()
