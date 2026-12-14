"""TASK-MATH-13 – certified chord subdivision of path spans (CERTIFIED_CHORD_SUBDIVISION_V1).

Isolated kernel, no production caller (integration PLANNED). The active slicer has
no curved path representation: every emitted path is a polyline, and
``slicer._densify_segments`` only resamples straight segments with the nominal rule
``steps = max(1, ceil(|p1 − p0| / max_step))``. That count is already the smallest
equal split whose nominal step is ≤ max_step, its points lie on the segment, and its
samples are consumed one by one (path point evaluator, calibration sweep, GUI path
follower), so it is not changed. This module only adds the certified rule a future
curve source needs, and reproduces the straight rule bit for bit.

Geometric contract (positions in mm; the parameter unit belongs to the span)
---------------------------------------------------------------------------
A piece [u, v] of a span p(t) is replaced by the chord through the EMITTED float
vertices q(u), q(v). For the exact chord ℓ(t) = p(u) + (t − u)/(v − u)·(p(v) − p(u))
the classical linear-interpolation remainder gives, for p ∈ C²[u, v],

    ‖p(t) − ℓ(t)‖ ≤ M_uv · (v − u)² / 8,    M_uv ≥ sup_[u,v] ‖p''(t)‖ (Euclidean).

(Proof: e(t) = p(t) − ℓ(t) vanishes at u and v; for any unit vector w the scalar
w·e has, by Rolle twice, w·e(t) = −½ w·p''(ξ)(t − u)(v − t), so
|w·e(t)| ≤ ½ M (t − u)(v − t) ≤ M (v − u)²/8; take w = e(t)/‖e(t)‖.) The emitted
chord ℓ̃ between float vertices differs from ℓ by at most max(δ_u, δ_v), δ the
vertex rounding error, because ℓ̃ − ℓ is a convex combination of the two vertex
errors. A piece is accepted only if

    M_uv · (v − u)² / 8 + max(δ_u, δ_v) ≤ position_tol_mm           (exact rational test)

so every point of the exact span is within position_tol_mm of the emitted polyline
at the same parameter, and vice versa (a two-sided Hausdorff bound). The test is
done with ``fractions.Fraction`` on the floats themselves (squares, no square root),
so the comparison has no rounding. The bound is NOT a quadrature estimate: M12
(``adaptive_integration``) convergence, a Simpson error, a midpoint deviation, a
chord/arc ratio or finite samples never accept a piece.

Supported bounds (``bound_source``)
-----------------------------------
EXACT_LINE        LineSpan, p'' = 0. Interior points use the densify expression
                  p0 + (p1 − p0)·r; per coordinate |error| ≤ 8·2⁻⁵³·max(|p0ᵢ|, |p1ᵢ|)
                  + 4·2⁻¹⁰⁷⁴ (four IEEE operations, worst case). End points are kept
                  as given.
BEZIER_HODOGRAPH  BezierSpan of degree n ≤ 7 on t ∈ [0, 1]: p'' is the Bézier curve
                  with control points n(n−1)Δ²Pᵢ; restricted exactly (de Casteljau in
                  rationals) to [u, v], its control polygon's convex hull contains
                  p''([u, v]), so M_uv² = maxᵢ ‖Rᵢ‖² (exact). Vertices are evaluated
                  exactly and rounded once: δ ≤ Σᵢ ulp(qᵢ)/2.
CIRCULAR_ARC      ArcSpan p(θ) = c + R(cos θ·a + sin θ·b): ‖p''‖² ≤ R²(max(‖a‖², ‖b‖²)
                  + |a·b|) for any a, b (exact for orthonormal a, b: M = R). Vertex
                  error δ ≤ Σᵢ 16·2⁻⁵²·(|cᵢ| + R(|aᵢ| + |bᵢ|)) under the ASSUMPTION
                  that the platform's cos/sin err by at most 2⁻⁵² absolute (1 ulp
                  of 1; IEEE 754 does not require correct rounding).
CALLER_ASSERTED   AssertedCurveSpan: M and the per-vertex evaluation error are the
                  CALLER's claims. The kernel cannot verify them, so the result is
                  CONDITIONAL, never CERTIFIED. M = None → UNRESOLVED.

Status: CERTIFIED (every span has a kernel-derived bound, under the listed
assumptions) or CONDITIONAL (at least one caller-asserted bound). Any failure raises
``SubdivisionError`` (status UNRESOLVED) with a code; no partial point list is
returned or labelled verified.

Subdivision: deterministic, depth first, left to right. A rejected piece is split
into the smallest equal count its (local) bound predicts, and every child is checked
again exactly. A Bézier of degree ≥ 3 whose local count exceeds LOCAL_SPLIT_MAX is
bisected instead, so its local bound adapts to where the curvature is. With a chord
limit an equal split is repeated with a larger count until every emitted child chord
fits (the parent chord under-estimates the arc). Mandatory breakpoints: chain ends,
every span joint (corners), explicit interior ``breakpoints`` of a curve span. A
chain requires bit-identical joints (else SPAN_DISCONTINUITY): a jump is a topology
break (a separate path or a travel move), never bridged here.

Separate limits: position_tol_mm (deviation, mm), max_chord_mm (sampling density;
curve chords are measured on the emitted floats and must be ≤ the limit; straight
lines keep the nominal densify rule), orientation tolerance (NOT supported: tool
orientation interpolation is TASK-MATH-15, so any value raises). There is no
collision logic (TASK-MATH-16). Extrusion: ``chord_filament`` accumulates the M06
ΔE = A·L / A_filament per emitted chord (a straight constant-area path keeps exact
A·L), travel keeps ΔE = 0; M12 may estimate the length of the true curve, but that
estimate is never a bound. Physical status: IDEALISED_NOT_QUALIFIED.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from fractions import Fraction

import numpy as np

KERNEL_VERSION = 'CERTIFIED_CHORD_SUBDIVISION_V1'
CERTIFIED = 'CERTIFIED'
CONDITIONAL = 'CONDITIONAL'
UNRESOLVED = 'UNRESOLVED'
SOURCE_LINE = 'EXACT_LINE'
SOURCE_BEZIER = 'BEZIER_HODOGRAPH'
SOURCE_ARC = 'CIRCULAR_ARC'
SOURCE_CALLER = 'CALLER_ASSERTED'
DEFAULT_MAX_POINTS = 100_000
DEFAULT_MAX_DEPTH = 60
MAX_DEPTH_LIMIT = 1100
MAX_BEZIER_DEGREE = 7
LOCAL_SPLIT_MAX = 8            # Bézier n ≥ 3: bisect until the local count is ≤ this
ARC_TRIG_ASSUMPTION = 'LIBM_COS_SIN_ABS_ERROR_LE_2^-52'
PHYSICAL_STATUS = 'IDEALISED_NOT_QUALIFIED'
UNITS = {'position': 'mm', 'tolerance': 'mm', 'chord': 'mm', 'parameter': 'span'}

_U53 = Fraction(1, 2 ** 53)
_U52 = Fraction(1, 2 ** 52)
_TINY = Fraction(1, 2 ** 1074)


class SubdivisionError(ValueError):
    """Fail-closed refusal; ``status`` is always UNRESOLVED."""

    status = UNRESOLVED

    def __init__(self, code, **values):
        self.code = code
        self.diagnostics = {'code': code, 'status': UNRESOLVED, **values}
        super().__init__(f'{code}: {values}' if values else code)


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value)


def _point(name, value):
    try:
        coords = tuple(value)
    except TypeError:
        raise SubdivisionError('INVALID_POINT', name=name) from None
    if len(coords) != 3 or not all(_finite(c) for c in coords):
        raise SubdivisionError('INVALID_POINT', name=name, value=repr(value))
    return tuple(float(c) for c in coords)


def _param(name, value):
    if not _finite(value):
        raise SubdivisionError('INVALID_PARAMETER', name=name, value=repr(value))
    return float(value)


# --- spans ------------------------------------------------------------------------------------
@dataclass(frozen=True)
class LineSpan:
    """Straight segment p(r) = p0 + (p1 − p0)·r, r ∈ [0, 1]."""
    p0: tuple
    p1: tuple

    def __post_init__(self):
        object.__setattr__(self, 'p0', _point('p0', self.p0))
        object.__setattr__(self, 'p1', _point('p1', self.p1))


@dataclass(frozen=True)
class BezierSpan:
    """Polynomial Bézier curve of degree 1 … 7 on t ∈ [0, 1]."""
    control: tuple

    def __post_init__(self):
        try:
            control = tuple(self.control)
        except TypeError:
            raise SubdivisionError('INVALID_SPAN', reason='control points') from None
        if not 2 <= len(control) <= MAX_BEZIER_DEGREE + 1:
            raise SubdivisionError('INVALID_SPAN', reason='degree', points=len(control))
        object.__setattr__(self, 'control',
                           tuple(_point(f'control[{i}]', p) for i, p in enumerate(control)))


@dataclass(frozen=True)
class ArcSpan:
    """p(θ) = center + radius·(cos θ·axis_a + sin θ·axis_b), θ ∈ [theta0, theta1]."""
    center: tuple
    axis_a: tuple
    axis_b: tuple
    radius: float
    theta0: float
    theta1: float

    def __post_init__(self):
        for name in ('center', 'axis_a', 'axis_b'):
            object.__setattr__(self, name, _point(name, getattr(self, name)))
        object.__setattr__(self, 'radius', _param('radius', self.radius))
        object.__setattr__(self, 'theta0', _param('theta0', self.theta0))
        object.__setattr__(self, 'theta1', _param('theta1', self.theta1))
        if self.radius <= 0.0:
            raise SubdivisionError('INVALID_SPAN', reason='radius', radius=self.radius)
        if not self.theta0 < self.theta1 or not math.isfinite(self.theta1 - self.theta0):
            raise SubdivisionError('INVALID_SPAN', reason='angle interval',
                                   theta0=self.theta0, theta1=self.theta1)


@dataclass(frozen=True)
class AssertedCurveSpan:
    """Any curve with a CALLER-asserted M ≥ sup‖p''‖ (result CONDITIONAL)."""
    function: object
    t0: float
    t1: float
    second_derivative_bound: object = None
    evaluation_error_mm: float = 0.0
    justification: str = ''

    def __post_init__(self):
        if not callable(self.function):
            raise SubdivisionError('INVALID_SPAN', reason='function not callable')
        object.__setattr__(self, 't0', _param('t0', self.t0))
        object.__setattr__(self, 't1', _param('t1', self.t1))
        if not self.t0 < self.t1 or not math.isfinite(self.t1 - self.t0):
            raise SubdivisionError('INVALID_SPAN', reason='parameter interval',
                                   t0=self.t0, t1=self.t1)
        if not _finite(self.evaluation_error_mm) or self.evaluation_error_mm < 0.0:
            raise SubdivisionError('INVALID_SPAN', reason='evaluation_error_mm',
                                   value=repr(self.evaluation_error_mm))
        bound = self.second_derivative_bound
        if bound is not None and (not _finite(bound) or bound < 0.0):
            raise SubdivisionError('INVALID_SPAN', reason='second_derivative_bound',
                                   value=repr(bound))


# --- exact helpers ----------------------------------------------------------------------------
def _fr(point):
    return tuple(Fraction(c) for c in point)


def _split(ctrl, t):
    """Exact de Casteljau split at t: (left polygon on [0, t], right polygon on [t, 1])."""
    left, right, pts = [ctrl[0]], [ctrl[-1]], list(ctrl)
    while len(pts) > 1:
        pts = [tuple(a + (b - a) * t for a, b in zip(p, q)) for p, q in zip(pts, pts[1:])]
        left.append(pts[0])
        right.append(pts[-1])
    return left, right[::-1]


def _restrict(ctrl, u, v):
    """Exact control polygon of the same polynomial on [u, v] ⊂ [0, 1]."""
    if v != 1:
        ctrl = _split(ctrl, v)[0]
    if u != 0:
        ctrl = _split(ctrl, u / v)[1]
    return ctrl


def _sq(vector):
    return sum(c * c for c in vector)


def _float_up(value):
    """Smallest float ≥ the rational ``value`` (for reporting only)."""
    result = float(value)
    if Fraction(result) < value:
        result = math.nextafter(result, math.inf)
    return result


class _Model:
    """Per-span evaluation, vertex error and local second-derivative bound."""

    def __init__(self, span):
        self.span = span
        if isinstance(span, LineSpan):
            self.source, self.t0, self.t1, self.constant = SOURCE_LINE, 0.0, 1.0, True
            self.delta_line = sum(8 * _U53 * Fraction(max(abs(a), abs(b))) + 4 * _TINY
                                  for a, b in zip(span.p0, span.p1))
        elif isinstance(span, BezierSpan):
            ctrl = [_fr(p) for p in span.control]
            n = len(ctrl) - 1
            self.source, self.t0, self.t1, self.constant = SOURCE_BEZIER, 0.0, 1.0, n <= 2
            self.ctrl = ctrl
            self.hodo2 = [tuple(n * (n - 1) * (c - 2 * b + a) for a, b, c in zip(p, q, r))
                          for p, q, r in zip(ctrl, ctrl[1:], ctrl[2:])]
        elif isinstance(span, ArcSpan):
            self.source, self.constant = SOURCE_ARC, True
            self.t0, self.t1 = span.theta0, span.theta1
            a, b, R = _fr(span.axis_a), _fr(span.axis_b), Fraction(span.radius)
            dot = abs(sum(x * y for x, y in zip(a, b)))
            self.m2 = R * R * (max(_sq(a), _sq(b)) + dot)
            self.delta_arc = sum(16 * _U52 * (abs(Fraction(c)) + R * (abs(x) + abs(y))) + 4 * _TINY
                                 for c, x, y in zip(span.center, a, b))
        elif isinstance(span, AssertedCurveSpan):
            if span.second_derivative_bound is None:
                raise SubdivisionError('NO_CERTIFIED_BOUND', span='AssertedCurveSpan')
            self.source, self.t0, self.t1, self.constant = SOURCE_CALLER, span.t0, span.t1, True
            self.m2 = Fraction(span.second_derivative_bound) ** 2
            self.delta_caller = Fraction(span.evaluation_error_mm)
        else:
            raise SubdivisionError('INVALID_SPAN', reason='unsupported span type',
                                   type=type(span).__name__)

    def evaluate(self, t):
        """Emitted float vertex at the float parameter t and its error bound δ."""
        span = self.span
        if self.source == SOURCE_BEZIER:
            ft = Fraction(t)
            pts = list(self.ctrl)
            while len(pts) > 1:
                pts = [tuple(a + (b - a) * ft for a, b in zip(p, q)) for p, q in zip(pts, pts[1:])]
            point = tuple(float(c) for c in pts[0])
            return point, sum(Fraction(math.ulp(c)) / 2 for c in point)
        if self.source == SOURCE_ARC:
            cos_t, sin_t = math.cos(t), math.sin(t)
            point = tuple(c + span.radius * (cos_t * a + sin_t * b)
                          for c, a, b in zip(span.center, span.axis_a, span.axis_b))
            return point, self.delta_arc
        if self.source == SOURCE_CALLER:
            try:
                raw = tuple(span.function(t))
            except TypeError:
                raise SubdivisionError('NONFINITE_SAMPLE', t=t, reason='not a sequence') from None
            if len(raw) != 3 or not all(_finite(c) for c in raw):
                raise SubdivisionError('NONFINITE_SAMPLE', t=t, value=repr(raw))
            return tuple(float(c) for c in raw), self.delta_caller
        raise AssertionError(self.source)

    def bound2(self, u, v):
        """M_uv² (exact rational) with M_uv ≥ sup_[u,v] ‖p''‖."""
        if self.source == SOURCE_BEZIER:
            if not self.hodo2:
                return Fraction(0)
            restricted = _restrict(self.hodo2, Fraction(u), Fraction(v))
            return max(_sq(p) for p in restricted)
        return self.m2


# --- results ----------------------------------------------------------------------------------
@dataclass(frozen=True)
class SubdivisionResult:
    """Accepted polyline. ``chord_span[i]`` / ``chord_params[i]`` own chord
    points[i] → points[i + 1]; ``evaluations`` counts vertex evaluations (curve end
    points and discarded chord-limit retries included, straight interior points as
    one each); ``max_error_bound_mm`` is the largest accepted bound, rounded up."""
    points: tuple
    chord_span: tuple
    chord_params: tuple
    breakpoint_indices: tuple
    status: str
    bound_sources: tuple
    assumptions: tuple
    max_error_bound_mm: float
    max_chord_mm: float
    position_tol_mm: float
    max_chord_limit_mm: object
    evaluations: int
    max_depth: int
    kernel_version: str = KERNEL_VERSION
    units: dict = field(default_factory=lambda: dict(UNITS))

    def to_json(self):
        return {'kernel_version': self.kernel_version, 'status': self.status,
                'points': len(self.points), 'chords': len(self.chord_span),
                'breakpoint_indices': list(self.breakpoint_indices),
                'bound_sources': list(self.bound_sources),
                'assumptions': list(self.assumptions),
                'max_error_bound_mm': self.max_error_bound_mm,
                'max_chord_mm': self.max_chord_mm,
                'position_tol_mm': self.position_tol_mm,
                'max_chord_limit_mm': self.max_chord_limit_mm,
                'evaluations': self.evaluations, 'max_depth': self.max_depth,
                'units': dict(self.units), 'physical_status': PHYSICAL_STATUS}


def _validate(position_tol_mm, max_chord_mm, orientation_tol_deg, max_points, max_depth):
    if orientation_tol_deg is not None:
        raise SubdivisionError('ORIENTATION_TOLERANCE_UNSUPPORTED',
                               reason='tool orientation interpolation is TASK-MATH-15')
    if not _finite(position_tol_mm) or position_tol_mm <= 0.0:
        raise SubdivisionError('INVALID_TOLERANCE', position_tol_mm=repr(position_tol_mm))
    if max_chord_mm is not None and (not _finite(max_chord_mm) or max_chord_mm <= 0.0):
        raise SubdivisionError('INVALID_CHORD_LIMIT', max_chord_mm=repr(max_chord_mm))
    for name, value, low, high in (('max_points', max_points, 2, None),
                                   ('max_depth', max_depth, 0, MAX_DEPTH_LIMIT)):
        if isinstance(value, bool) or not isinstance(value, int) or value < low \
                or (high is not None and value > high):
            raise SubdivisionError('INVALID_BUDGET', name=name, value=repr(value))


def _breakpoints(model, breakpoints, index):
    values = [model.t0]
    for raw in breakpoints:
        t = _param('breakpoint', raw)
        if not values[-1] < t < model.t1:
            raise SubdivisionError('INVALID_BREAKPOINT', span=index, value=t,
                                   reason='must be strictly increasing inside the span')
        values.append(t)
    return values + [model.t1]


class _Run:
    def __init__(self, tol, max_chord, max_points, max_depth):
        self.tol, self.tol_f = Fraction(tol), float(tol)
        self.max_chord, self.max_points, self.max_depth = max_chord, max_points, max_depth
        self.points, self.chord_span, self.chord_params, self.breaks = [], [], [], []
        self.evaluations = self.depth = 0
        self.max_bound = Fraction(0)

    def _reserve(self, count, **where):
        if len(self.points) + count > self.max_points:
            raise SubdivisionError('POINT_BUDGET_EXHAUSTED', max_points=self.max_points,
                                   emitted=len(self.points), requested=count, **where)

    def emit(self, index, u, v, point, bound):
        self.points.append(point)
        self.chord_span.append(index)
        self.chord_params.append((u, v))
        if bound > self.max_bound:
            self.max_bound = bound

    def line(self, index, span):
        """Densify-identical resampling of a straight span (nominal max-step rule)."""
        model = _Model(span)
        if model.delta_line >= self.tol:
            raise SubdivisionError('TOLERANCE_BELOW_ROUNDING', span=index,
                                   rounding_mm=float(model.delta_line), position_tol_mm=self.tol_f)
        start = np.array(span.p0, dtype=float)
        end = np.array(span.p1, dtype=float)
        steps = 1
        if self.max_chord is not None:
            distance = float(np.linalg.norm(end - start))
            steps = max(1, int(math.ceil(distance / self.max_chord)))
        self._reserve(steps, span=index)
        previous = 0.0
        for step in range(1, steps):
            ratio = step / steps
            position = start + (end - start) * ratio
            self.evaluations += 1
            self.emit(index, previous, ratio,
                      (float(position[0]), float(position[1]), float(position[2])),
                      model.delta_line)
            previous = ratio
        self.emit(index, previous, 1.0, span.p1, model.delta_line)
        self.depth = max(self.depth, 1 if steps > 1 else 0)

    def _accept(self, model, u, pu, du, v, pv, dv):
        """(position ok, chord ok, exact bound, budget, m2, chord) for piece [u, v]."""
        delta = max(du, dv)
        budget = self.tol - delta
        if budget <= 0:
            raise SubdivisionError('TOLERANCE_BELOW_ROUNDING', u=u, v=v,
                                   rounding_mm=float(delta), position_tol_mm=self.tol_f)
        h = Fraction(v) - Fraction(u)
        m2 = model.bound2(u, v)
        position_ok = m2 * h ** 4 <= 64 * budget * budget
        chord = math.dist(pu, pv)
        chord_ok = self.max_chord is None or chord <= self.max_chord
        bound = None
        if position_ok:
            # reported value only: sqrt(m2) rounded up, + δ, rounded up
            root = math.nextafter(math.sqrt(_float_up(m2)), math.inf)
            bound = Fraction(root) * h * h / 8 + delta
        return position_ok, chord_ok, bound, budget, m2, chord

    def _uniform(self, model, u, v, m, values):
        """Evaluate the m − 1 interior points of an equal split of [u, v]."""
        if not m <= self.max_points:                     # also catches inf / nan
            raise SubdivisionError('POINT_BUDGET_EXHAUSTED', max_points=self.max_points,
                                   requested=repr(m), u=u, v=v)
        m = max(2, math.ceil(m))
        params = [u + (v - u) * (k / m) for k in range(1, m)] if m > 2 else [u + (v - u) / 2]
        sequence = [u] + params + [v]
        if any(not a < b for a, b in zip(sequence, sequence[1:])):
            raise SubdivisionError('SUBDIVISION_STAGNATION', u=u, v=v, split=m)
        self._reserve(len(params), u=u, v=v)
        for t in params:
            values[t] = model.evaluate(t)
            self.evaluations += 1
        return m, params

    def _split(self, model, u, v, position_ok, budget, m2, chord, values):
        """Deterministic children of a rejected piece; every child is rechecked exactly.

        Smallest equal count the (local) position bound predicts; a Bézier of degree
        ≥ 3 whose local count exceeds LOCAL_SPLIT_MAX is bisected instead, so that its
        local bound can shrink (adaptive). With a chord limit an equal split is
        repeated with a larger count until every child chord fits, because the parent
        chord under-estimates the arc length.
        """
        estimate = 2.0
        if not position_ok and m2 > 0:
            estimate = (v - u) * math.sqrt(
                math.sqrt(float(m2)) / (8.0 * float(budget))) * (1.0 + 1e-12)
        if not position_ok and not model.constant and estimate > LOCAL_SPLIT_MAX:
            return self._uniform(model, u, v, 2, values)[1]
        if self.max_chord is not None and chord > self.max_chord:
            estimate = max(estimate, chord / self.max_chord)
        m, params = self._uniform(model, u, v, max(2.0, estimate), values)
        while self.max_chord is not None:
            sequence = [values[t][0] for t in [u] + params + [v]]
            worst = max(math.dist(p, q) for p, q in zip(sequence, sequence[1:]))
            if worst <= self.max_chord:
                break
            for t in params:
                del values[t]
            m, params = self._uniform(model, u, v, max(m + 1.0, m * worst / self.max_chord),
                                      values)
        return params

    def curve(self, index, span, breakpoints):
        model = _Model(span)
        knots = _breakpoints(model, breakpoints, index)
        # vertices: explicit end points are evaluated once and shared
        self._reserve(len(knots) - 1, span=index)
        values = {}
        for t in knots:
            values[t] = model.evaluate(t)
            self.evaluations += 1
        for a, b in zip(knots, knots[1:]):
            stack = [(a, b, 0)]
            while stack:
                u, v, depth = stack.pop()
                (pu, du), (pv, dv) = values[u], values[v]
                position_ok, chord_ok, bound, budget, m2, chord = self._accept(
                    model, u, pu, du, v, pv, dv)
                if position_ok and chord_ok:
                    self.depth = max(self.depth, depth)
                    self.emit(index, u, v, pv, bound)
                    if v == b and b != model.t1:          # explicit interior breakpoint
                        self.breaks.append(len(self.points) - 1)
                    continue
                if depth >= self.max_depth:
                    raise SubdivisionError('DEPTH_LIMIT_REACHED', max_depth=self.max_depth,
                                           span=index, u=u, v=v)
                params = self._split(model, u, v, position_ok, budget, m2, chord, values)
                sequence = [u] + params + [v]
                for left, right in reversed(list(zip(sequence, sequence[1:]))):
                    stack.append((left, right, depth + 1))
        return values[model.t0][0], values[model.t1][0], model.source


def _span_ends(span):
    model = _Model(span)
    if model.source == SOURCE_LINE:
        return span.p0, span.p1
    return model.evaluate(model.t0)[0], model.evaluate(model.t1)[0]


def subdivide_chain(spans, *, position_tol_mm, max_chord_mm=None, breakpoints=None,
                    orientation_tol_deg=None, max_points=DEFAULT_MAX_POINTS,
                    max_depth=DEFAULT_MAX_DEPTH):
    """Subdivide a contiguous chain of spans into a certified polyline.

    ``breakpoints`` maps a span index to its interior mandatory parameters (curve
    spans only; split a straight span into collinear LineSpans instead). Joints must
    be bit-identical. Returns ``SubdivisionResult`` or raises ``SubdivisionError``.
    """
    _validate(position_tol_mm, max_chord_mm, orientation_tol_deg, max_points, max_depth)
    spans = tuple(spans)
    if not spans:
        raise SubdivisionError('INVALID_SPAN', reason='empty chain')
    breakpoints = dict(breakpoints or {})
    for key in breakpoints:
        if not isinstance(key, int) or isinstance(key, bool) or not 0 <= key < len(spans):
            raise SubdivisionError('INVALID_BREAKPOINT', span=repr(key), reason='unknown span')
    run = _Run(float(position_tol_mm), None if max_chord_mm is None else float(max_chord_mm),
               max_points, max_depth)
    sources, previous_end = [], None
    for index, span in enumerate(spans):
        start, end = _span_ends(span)
        if previous_end is not None:
            if start != previous_end:
                raise SubdivisionError('SPAN_DISCONTINUITY', span=index,
                                       previous_end=list(previous_end), start=list(start))
            run.breaks.append(len(run.points) - 1)
        else:
            run.points.append(start)
            run.breaks.append(0)
        if isinstance(span, LineSpan):
            if breakpoints.get(index):
                raise SubdivisionError('INVALID_BREAKPOINT', span=index,
                                       reason='split a straight span into collinear LineSpans')
            run.line(index, span)
            sources.append(SOURCE_LINE)
        else:
            sources.append(run.curve(index, span, breakpoints.get(index, ()))[2])
        previous_end = run.points[-1]
    run.breaks.append(len(run.points) - 1)
    status = CONDITIONAL if SOURCE_CALLER in sources else CERTIFIED
    assumptions = ['IEEE754_BINARY64_ROUND_TO_NEAREST']
    if SOURCE_ARC in sources:
        assumptions.append(ARC_TRIG_ASSUMPTION)
    if SOURCE_CALLER in sources:
        assumptions.append('CALLER_SECOND_DERIVATIVE_BOUND_AND_EVALUATION_ERROR_ARE_TRUE')
    chords = [math.dist(p, q) for p, q in zip(run.points, run.points[1:])]
    return SubdivisionResult(
        points=tuple(run.points), chord_span=tuple(run.chord_span),
        chord_params=tuple(run.chord_params),
        breakpoint_indices=tuple(sorted(set(run.breaks))), status=status,
        bound_sources=tuple(sources), assumptions=tuple(assumptions),
        max_error_bound_mm=_float_up(run.max_bound),
        max_chord_mm=max(chords) if chords else 0.0,
        position_tol_mm=float(position_tol_mm),
        max_chord_limit_mm=None if max_chord_mm is None else float(max_chord_mm),
        evaluations=run.evaluations, max_depth=run.depth)


def subdivide_span(span, *, position_tol_mm, max_chord_mm=None, breakpoints=(),
                   orientation_tol_deg=None, max_points=DEFAULT_MAX_POINTS,
                   max_depth=DEFAULT_MAX_DEPTH):
    """One span; see ``subdivide_chain``."""
    return subdivide_chain((span,), position_tol_mm=position_tol_mm, max_chord_mm=max_chord_mm,
                           breakpoints={0: breakpoints} if breakpoints else None,
                           orientation_tol_deg=orientation_tol_deg, max_points=max_points,
                           max_depth=max_depth)


def chord_filament(result, filament_mm, *, e_start=0.0, extruding=True):
    """Cumulative E per emitted point: E_k = E_(k−1) + filament_mm(|chord_k|).

    ``filament_mm`` is the M06 per-length rule (e.g. ``CrossSection.filament_mm``,
    ΔE = A·L / A_filament). A non-extruding (travel) path keeps ΔE = 0 exactly.
    """
    if not _finite(e_start):
        raise SubdivisionError('INVALID_PARAMETER', name='e_start', value=repr(e_start))
    values = [float(e_start)]
    for p, q in zip(result.points, result.points[1:]):
        values.append(values[-1] + filament_mm(math.dist(p, q)) if extruding else values[-1])
    return tuple(values)
