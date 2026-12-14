"""TASK-MATH-12 – deterministic adaptive numerical integration (ADAPTIVE_SIMPSON_V1).

Standalone, reusable kernel. No production caller is connected: every path the
active slicer emits is a polyline of straight segments with a constant cross-section
per segment, and those keep the exact formulas of ``extrusion_math``
(``V = A · L``, ``ΔE = V / A_filament``) and of ``deposition_process`` (affine
height: ``V = w · mean(h) · L``). This kernel is for integrands that have no closed
form (curved centrelines, cross-sections that vary along a segment).

Scalar rule (global adaptive Simpson with Richardson extrapolation)
-------------------------------------------------------------------
For a leaf interval [a, b] with midpoint m and quarter points q1, q3 (five nodes):

    S1 = (b − a)/6 · (f(a) + 4 f(m) + f(b))                       (Simpson, one panel)
    S2 = (m − a)/6 · (f(a) + 4 f(q1) + f(m)) + (b − m)/6 · (f(m) + 4 f(q3) + f(b))
    value = S2 + (S2 − S1)/15,    error estimate = |S2 − S1| / 15.

The leaf with the largest estimate is split (ties: the older leaf first); each split
reuses the five known samples and evaluates exactly four new ones. Iteration stops
when Σ estimates ≤ max(abs_tol, rel_tol · |Σ values|) (sums by ``math.fsum``). The
value is exact for polynomials of degree ≤ 5 (up to rounding). The estimate is the
classical one for S2; for the extrapolated value it is usually conservative (e.g. a
quintic is integrated exactly while its estimate is still positive). ``rel_tol`` is
relative to |∫ f|, not to ∫ |f|: an integral near zero needs ``abs_tol``.

Error contract
--------------
* The estimate assumes f is smooth (about four continuous derivatives) on every leaf,
  so that S1 and S2 err by roughly 16:1. It is NOT a certified bound. A feature that
  falls between the initial samples (a narrow spike, a step or kink at an unknown
  place) can be missed while the estimate reports convergence. Known breakpoints
  (kinks, piece boundaries) must be passed explicitly; a jump in the integrand value
  needs ``integrate_piecewise`` with one-sided integrands per piece.
* Nothing geometric or physical (collision clearance, safety, support, process
  qualification) may be inferred from a quadrature estimate.
* Never silently unconverged: an exhausted evaluation budget, the depth limit, an
  interval that floating point cannot split further, a non-finite or non-real
  sample, invalid bounds, tolerances or budgets raise ``IntegrationError`` with a
  code and diagnostics (including the unconverged partial value where one exists).
  An exception raised by the integrand itself propagates unchanged.

Scalar policy: finite real bounds; ``a == b`` → 0 without evaluating f
(``ZERO_INTERVAL``); ``a > b`` → oriented integral −∫_b^a (``orientation = −1``);
``abs_tol ≥ 0``, ``0 ≤ rel_tol < 1``, not both zero; at most ``max_evaluations``
samples; leaves deeper than ``max_depth`` halvings are not split.

Path quantities (units: p in mm, A in mm², t in the caller's parameter unit)
--------------------------------------------------------------------------
    length   L = ∫ |p'(t)| dt                        (mm)
    volume   V = ∫ A(t) |p'(t)| dt                   (mm³)
    filament E = V / A_filament,  A_filament = π d²/4 (mm of filament, M06 contract)

Path functions require t0 ≤ t1 (``REVERSED_INTERVAL`` otherwise; a material
quantity is never negative) and A(t) ≥ 0. There is no notion of travel here: a
caller must keep travel at E = 0 and must not call this for it. There are no bead
meshes; the material model is idealised and NOT_QUALIFIED.
"""
from __future__ import annotations

from dataclasses import dataclass
import heapq
import math
from numbers import Integral, Real

from . import extrusion_math

KERNEL_VERSION = 'ADAPTIVE_SIMPSON_V1'
CONVERGED = 'CONVERGED'
ZERO_INTERVAL = 'ZERO_INTERVAL'
DEFAULT_MAX_EVALUATIONS = 20000
DEFAULT_MAX_DEPTH = 50
MAX_DEPTH_LIMIT = 2000
ERROR_SEMANTICS = 'HEURISTIC_ESTIMATE_NOT_A_BOUND'
UNITS = {'parameter': 'caller', 'length': 'mm', 'area': 'mm2', 'volume': 'mm3',
         'extrusion': 'mm_filament'}


class IntegrationError(ValueError):
    """Invalid input or an integral that did not converge within the stated limits."""

    def __init__(self, code, **values):
        self.code = code
        self.diagnostics = {'code': code, 'kernel': KERNEL_VERSION, **values}
        detail = ', '.join(f'{k}={v!r}' for k, v in values.items())
        super().__init__(f'{KERNEL_VERSION}: {code} ({detail})')


@dataclass(frozen=True)
class QuadratureResult:
    value: float
    error_estimate: float
    status: str
    evaluations: int
    intervals: int
    max_depth: int
    pieces: int
    orientation: int
    abs_tol: float
    rel_tol: float

    def to_json(self):
        return {'kernel': KERNEL_VERSION, 'value': self.value,
                'error_estimate': self.error_estimate,
                'error_semantics': ERROR_SEMANTICS, 'status': self.status,
                'evaluations': self.evaluations, 'intervals': self.intervals,
                'max_depth': self.max_depth, 'pieces': self.pieces,
                'orientation': self.orientation, 'abs_tol': self.abs_tol,
                'rel_tol': self.rel_tol}


@dataclass(frozen=True)
class MaterialIntegral:
    """Variable-section bead: V = ∫ A |p'| dt and E = V / A_filament."""

    volume: QuadratureResult
    filament_mm: float
    filament_error_estimate_mm: float
    filament_area_mm2: float

    def to_json(self):
        return {'kernel': KERNEL_VERSION, 'volume_mm3': self.volume.value,
                'volume': self.volume.to_json(), 'filament_mm': self.filament_mm,
                'filament_error_estimate_mm': self.filament_error_estimate_mm,
                'filament_area_mm2': self.filament_area_mm2, 'units': dict(UNITS),
                'physical_status': 'IDEALISED_NOT_QUALIFIED'}


def _real(value):
    return isinstance(value, Real) and not isinstance(value, bool)


def _finite(value):
    return _real(value) and math.isfinite(value)


def _check_settings(abs_tol, rel_tol, max_evaluations, max_depth):
    if (not _finite(abs_tol) or not _finite(rel_tol) or abs_tol < 0.0 or rel_tol < 0.0
            or rel_tol >= 1.0 or (abs_tol == 0.0 and rel_tol == 0.0)):
        raise IntegrationError('INVALID_TOLERANCE', abs_tol=abs_tol, rel_tol=rel_tol)
    if (not isinstance(max_evaluations, Integral) or isinstance(max_evaluations, bool)
            or max_evaluations < 1 or not isinstance(max_depth, Integral)
            or isinstance(max_depth, bool) or not 0 <= max_depth <= MAX_DEPTH_LIMIT):
        raise IntegrationError('INVALID_BUDGET', max_evaluations=max_evaluations,
                               max_depth=max_depth)
    return float(abs_tol), float(rel_tol), int(max_evaluations), int(max_depth)


def _bound(value, name):
    if not _finite(value):
        raise IntegrationError('INVALID_BOUND', **{name: value})
    return float(value)


class _Sampler:
    """Counts samples, enforces the budget before evaluating, validates values."""

    def __init__(self, limit):
        self.limit = limit
        self.count = 0

    def reserve(self, needed, **state):
        if self.count + needed > self.limit:
            raise IntegrationError('EVALUATION_BUDGET_EXHAUSTED', evaluations=self.count,
                                   max_evaluations=self.limit, **state)

    def __call__(self, f, t):
        self.count += 1
        y = f(t)
        if not _real(y):
            raise IntegrationError('INVALID_SAMPLE', t=t, sample=repr(y))
        y = float(y)
        if not math.isfinite(y):
            raise IntegrationError('NONFINITE_SAMPLE', t=t, sample=y)
        return y


def _leaf(f, a, b, fa, f1, fm, f3, fb, depth, piece):
    m = a + 0.5 * (b - a)
    s1 = (b - a) / 6.0 * (fa + 4.0 * fm + fb)
    s2 = (m - a) / 6.0 * (fa + 4.0 * f1 + fm) + (b - m) / 6.0 * (fm + 4.0 * f3 + fb)
    diff = s2 - s1
    if not math.isfinite(diff):
        raise IntegrationError('NONFINITE_SAMPLE', interval=(a, b), note='rule overflow')
    return (abs(diff) / 15.0, s2 + diff / 15.0, f, a, b, fa, f1, fm, f3, fb, depth, piece)


def _stencil(a, b):
    """Five strictly increasing nodes of [a, b], or None when floats cannot split it."""
    m = a + 0.5 * (b - a)
    q1 = a + 0.5 * (m - a)
    q3 = m + 0.5 * (b - m)
    return (a, q1, m, q3, b) if a < q1 < m < q3 < b else None


def _partial(leaves):
    return {'partial_value': math.fsum(leaf[1] for leaf in leaves),
            'partial_error_estimate': math.fsum(leaf[0] for leaf in leaves),
            'intervals': len(leaves)}


def _adaptive(pieces, abs_tol, rel_tol, sample, max_depth):
    """pieces: [(f, a, b, f(a) or None, f(b) or None)] with a < b, contiguous."""
    heap, seq = [], 0
    for index, (f, a, b, fa, fb) in enumerate(pieces):
        nodes = _stencil(a, b)
        if nodes is None:
            raise IntegrationError('SUBDIVISION_STAGNATION', interval=(a, b), piece=index,
                                   evaluations=sample.count)
        sample.reserve(3 + (fa is None) + (fb is None))
        fa = sample(f, a) if fa is None else fa
        f1, fm, f3 = (sample(f, t) for t in nodes[1:4])
        fb = sample(f, b) if fb is None else fb
        leaf = _leaf(f, a, b, fa, f1, fm, f3, fb, 0, index)
        heapq.heappush(heap, (-leaf[0], seq, leaf))
        seq += 1

    err_sum = math.fsum(item[2][0] for item in heap)
    val_sum = math.fsum(item[2][1] for item in heap)
    while True:
        if err_sum <= max(abs_tol, rel_tol * abs(val_sum)):
            leaves = [item[2] for item in heap]          # confirm with exact sums
            err_sum = math.fsum(leaf[0] for leaf in leaves)
            val_sum = math.fsum(leaf[1] for leaf in leaves)
            if err_sum <= max(abs_tol, rel_tol * abs(val_sum)):
                return (val_sum, err_sum, sample.count, len(leaves),
                        max(leaf[10] for leaf in leaves))
        _neg, _seq, leaf = heap[0]
        err, val, f, a, b, fa, f1, fm, f3, fb, depth, piece = leaf
        if depth >= max_depth:
            raise IntegrationError('DEPTH_LIMIT_REACHED', interval=(a, b), depth=depth,
                                   max_depth=max_depth, evaluations=sample.count,
                                   **_partial([item[2] for item in heap]))
        m = a + 0.5 * (b - a)
        left, right = _stencil(a, m), _stencil(m, b)
        if left is None or right is None:
            raise IntegrationError('SUBDIVISION_STAGNATION', interval=(a, b), depth=depth,
                                   evaluations=sample.count,
                                   **_partial([item[2] for item in heap]))
        if sample.count + 4 > sample.limit:
            sample.reserve(4, **_partial([item[2] for item in heap]))
        heapq.heappop(heap)
        children = (
            _leaf(f, a, m, fa, sample(f, left[1]), f1, sample(f, left[3]), fm,
                  depth + 1, piece),
            _leaf(f, m, b, fm, sample(f, right[1]), f3, sample(f, right[3]), fb,
                  depth + 1, piece))
        for child in children:
            heapq.heappush(heap, (-child[0], seq, child))
            seq += 1
        err_sum += children[0][0] + children[1][0] - err
        val_sum += children[0][1] + children[1][1] - val


def _result(raw, pieces, orientation, abs_tol, rel_tol):
    value, error, evaluations, intervals, depth = raw
    return QuadratureResult(orientation * value if value else 0.0, error, CONVERGED,
                            evaluations, intervals, depth, pieces, orientation,
                            abs_tol, rel_tol)


def _zero(orientation, abs_tol, rel_tol):
    return QuadratureResult(0.0, 0.0, ZERO_INTERVAL, 0, 0, 0, 0, orientation,
                            abs_tol, rel_tol)


def integrate(f, a, b, *, abs_tol, rel_tol, breakpoints=(),
              max_evaluations=DEFAULT_MAX_EVALUATIONS, max_depth=DEFAULT_MAX_DEPTH):
    """∫_a^b f(t) dt for f continuous on [a, b]; ``breakpoints`` split known kinks."""
    abs_tol, rel_tol, max_evaluations, max_depth = _check_settings(
        abs_tol, rel_tol, max_evaluations, max_depth)
    a, b = _bound(a, 'a'), _bound(b, 'b')
    lo, hi = (a, b) if a <= b else (b, a)
    orientation = 1 if a <= b else -1
    interior = set()
    for point in breakpoints:
        if not _finite(point) or not lo <= point <= hi:
            raise IntegrationError('INVALID_BREAKPOINT', breakpoint=point, interval=(lo, hi))
        if lo < point < hi:
            interior.add(float(point))
    if lo == hi:
        return _zero(orientation, abs_tol, rel_tol)
    if not math.isfinite(hi - lo):
        raise IntegrationError('INTERVAL_TOO_WIDE', interval=(lo, hi))
    nodes = [lo, *sorted(interior), hi]
    spans = list(zip(nodes, nodes[1:]))
    for index, (x0, x1) in enumerate(spans):
        if _stencil(x0, x1) is None:
            raise IntegrationError('SUBDIVISION_STAGNATION', interval=(x0, x1), piece=index,
                                   evaluations=0)
    sample = _Sampler(max_evaluations)
    if len(spans) > 1:                 # one integrand: every breakpoint is sampled once
        sample.reserve(len(nodes))
        values = [sample(f, x) for x in nodes]
        pieces = [(f, x0, x1, y0, y1) for (x0, x1), y0, y1 in zip(spans, values, values[1:])]
    else:
        pieces = [(f, lo, hi, None, None)]
    raw = _adaptive(pieces, abs_tol, rel_tol, sample, max_depth)
    return _result(raw, len(spans), orientation, abs_tol, rel_tol)


def integrate_piecewise(pieces, *, abs_tol, rel_tol,
                        max_evaluations=DEFAULT_MAX_EVALUATIONS, max_depth=DEFAULT_MAX_DEPTH):
    """Σ ∫_{a_i}^{b_i} f_i for contiguous pieces (f_i, a_i, b_i), a_i ≤ b_i = a_{i+1}.

    Each f_i is evaluated only on its own closed piece, so one-sided values at a
    jump between pieces are respected. Zero-width pieces contribute 0.
    """
    abs_tol, rel_tol, max_evaluations, max_depth = _check_settings(
        abs_tol, rel_tol, max_evaluations, max_depth)
    checked, previous = [], None
    for index, piece in enumerate(pieces):
        try:
            f, a, b = piece
        except (TypeError, ValueError):
            raise IntegrationError('INVALID_PIECES', piece=index) from None
        if not callable(f) or not _finite(a) or not _finite(b) or a > b or (
                previous is not None and a != previous):
            raise IntegrationError('INVALID_PIECES', piece=index, interval=(a, b),
                                   previous_end=previous)
        previous = b
        if a < b:
            if not math.isfinite(float(b) - float(a)):
                raise IntegrationError('INTERVAL_TOO_WIDE', interval=(a, b))
            checked.append((f, float(a), float(b), None, None))
    if previous is None:
        raise IntegrationError('INVALID_PIECES', piece=None, note='no pieces')
    if not checked:
        return _zero(1, abs_tol, rel_tol)
    raw = _adaptive(checked, abs_tol, rel_tol, _Sampler(max_evaluations), max_depth)
    return _result(raw, len(checked), 1, abs_tol, rel_tol)


def _path_interval(t0, t1):
    t0, t1 = _bound(t0, 't0'), _bound(t1, 't1')
    if t0 > t1:
        raise IntegrationError('REVERSED_INTERVAL', t0=t0, t1=t1)
    return t0, t1


def _speed(derivative, t):
    d = derivative(t)
    try:
        components = tuple(d)
    except TypeError:
        raise IntegrationError('INVALID_DERIVATIVE', t=t, derivative=repr(d)) from None
    if not components:
        raise IntegrationError('INVALID_DERIVATIVE', t=t, derivative=repr(d))
    for c in components:
        if not _real(c):
            raise IntegrationError('INVALID_SAMPLE', t=t, derivative=repr(d))
        if not math.isfinite(c):
            raise IntegrationError('NONFINITE_SAMPLE', t=t, derivative=repr(d))
    return math.hypot(*(float(c) for c in components))


def curve_length(derivative, t0, t1, *, abs_tol, rel_tol, breakpoints=(),
                 max_evaluations=DEFAULT_MAX_EVALUATIONS, max_depth=DEFAULT_MAX_DEPTH):
    """L = ∫_{t0}^{t1} |p'(t)| dt in mm; ``derivative(t)`` returns p'(t) (mm per unit t)."""
    t0, t1 = _path_interval(t0, t1)
    return integrate(lambda t: _speed(derivative, t), t0, t1, abs_tol=abs_tol,
                     rel_tol=rel_tol, breakpoints=breakpoints,
                     max_evaluations=max_evaluations, max_depth=max_depth)


def bead_volume(derivative, area, t0, t1, *, abs_tol, rel_tol, breakpoints=(),
                max_evaluations=DEFAULT_MAX_EVALUATIONS, max_depth=DEFAULT_MAX_DEPTH):
    """V = ∫_{t0}^{t1} A(t) |p'(t)| dt in mm³; ``area(t)`` ≥ 0 in mm²."""
    t0, t1 = _path_interval(t0, t1)

    def integrand(t):
        a = area(t)
        if not _real(a):
            raise IntegrationError('INVALID_SAMPLE', t=t, area=repr(a))
        if not math.isfinite(a):
            raise IntegrationError('NONFINITE_SAMPLE', t=t, area=a)
        if a < 0.0:
            raise IntegrationError('NEGATIVE_AREA', t=t, area=a)
        return float(a) * _speed(derivative, t)

    return integrate(integrand, t0, t1, abs_tol=abs_tol, rel_tol=rel_tol,
                     breakpoints=breakpoints, max_evaluations=max_evaluations,
                     max_depth=max_depth)


def bead_material(derivative, area, t0, t1, filament_diameter_mm, *, abs_tol, rel_tol,
                  breakpoints=(), max_evaluations=DEFAULT_MAX_EVALUATIONS,
                  max_depth=DEFAULT_MAX_DEPTH):
    """Variable-section bead: V (mm³) by ``bead_volume``, E = V / A_filament (mm).

    ``abs_tol`` is in mm³. Constant-section straight segments belong to
    ``extrusion_math.CrossSection`` (exact ``A · L``), not here.
    """
    filament_area = extrusion_math.filament_area_mm2(filament_diameter_mm)
    volume = bead_volume(derivative, area, t0, t1, abs_tol=abs_tol, rel_tol=rel_tol,
                         breakpoints=breakpoints, max_evaluations=max_evaluations,
                         max_depth=max_depth)
    return MaterialIntegral(volume, volume.value / filament_area,
                            volume.error_estimate / filament_area, filament_area)
