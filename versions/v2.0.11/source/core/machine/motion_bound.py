"""TASK-02.7.6A.1 – certified geometric bound for continuous bed moves (GEOM_BOUND_V2).

The TASK-02.7.6A checker (``motion_transition``, bound version 1) closes an
interval [ui, uj] with

    slack(u) ≥ (slack_i + slack_j − L) / 2,   L = 1.05 · max_corner |c_j − c_i|.

Two separate claims are hidden in that formula:

(a) Lipschitz property (PROVEN). The plate is one rigid box P, every partner
    part is a fixed convex box. For a rigid motion T the map x ↦ |T x − x| is
    the norm of an affine map, hence convex, so its maximum over the box is
    reached at a corner. ``d(T P, O) ≥ d(P, O) − max_k |T c_k − c_k|``, and every
    slack ``d_p − required_p`` (and their minimum) is 1-Lipschitz in the largest
    corner displacement. With A(u) / B(u) the largest corner displacement from
    the left / right end, slack(u) ≥ max(slack_i − A(u), slack_j − B(u)) ≥
    (slack_i + slack_j − (A + B)) / 2. This holds for any path, monotonic or not.

(b) ``A(u) + B(u) ≤ 1.05 · chord`` (NOT PROVEN). A(u) + B(u) is bounded by the
    integral of the largest corner SPEED over [ui, uj], not by the end-point
    chord. The factor 1.05 was measured on a control sample (max 1.0051, with
    32-segment polylines, which under-estimate arc length). Nothing guarantees
    it for every interval of every edge.

GEOM_BOUND_V2 replaces (b) by a proven bound:

    A(u) + B(u) ≤ ∫_{ui}^{uj} max_k |c_k'(s)| ds ≤ Σ_p V_p · |p ∩ [ui, uj]|,

where V_p ≥ sup_{u∈p} max_k |c_k'(u)| is computed on pieces p of the edge by
interval arithmetic with outward rounding, in forward-mode differentiation of
the profile's own kinematics (``radial_geometry.solve_radial_pose`` and
``TriPointBed._plate_pose`` / ``inverse_kinematics``). Each interval operation
rounds its end points one ulp outwards, so the enclosure holds for the exact
real-number path of the model.

For intervals where the Lipschitz bound cannot close (a move that starts on the
clearance boundary, a near-tangential minimum) a SEPARATING-PLANE certificate
is tried: for any unit vector n and convex P, O,

    d(P, O) ≥ min_{j,k} n · (y_j − c_k)          (y_j partner corners, c_k plate corners).

n is either the plate normal n(u) (moving) or one of the partner box axes
(fixed). Each n · (y_j − c_k(u)) is enclosed on a piece with the mean-value form
f(u) ∈ f(u0) + f'([u])·([u] − u0), u0 = either end of the piece; f(u0) and f'
are interval enclosures. No monotonicity is assumed: a negative derivative
enclosure simply lowers the bound.

Numerical margin: sample slacks come from floating-point FK and box distance;
``EVAL_MARGIN_MM`` (1e-9 mm) is subtracted from every sampled slack. It is a
documented engineering margin (operation count × ulp ≈ 1e-11 mm; measured FK
deviation from the interval enclosure in ``fk_point_error``), not a proof.

An interval that neither bound closes stays open; the move stays UNRESOLVED.
"""
from __future__ import annotations

import hashlib
import inspect
import math
from dataclasses import asdict, dataclass

import numpy as np

try:
    from . import boundary_search as bs
    from . import motion_transition as mt
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import motion_transition as mt

BOUND_VERSION = 'GEOM_BOUND_V2'
EVAL_MARGIN_MM = 1e-9          # subtracted from every sampled slack (float FK + box distance)
MOTOR_DELTA_MM = 1e-9          # motor residual covered by a shape profile (see shape_spec)
TRIG_WIDEN = 1e-15             # absolute widening of libm sin / cos / tan results (|err| ≤ 1 ulp)
PIECES = 256                   # speed-profile pieces per edge (power of two: exact end points)
SEP_PIECES = 8                 # separating-plane sub-pieces per interval
SEP_TRIGGER = 1.0 / 16.0       # try separation when an end slack < travel / 16 (cost only)

# methods that closed an interval / an edge
M_LIPSCHITZ = 'LIPSCHITZ_SPEED'
M_SEPARATION = 'SEPARATING_PLANE'


class BoundError(ValueError):
    """The enclosure cannot be computed (e.g. a divisor interval contains zero)."""


# ---------------------------------------------------------------------------
# Interval arithmetic with outward rounding (vectorized over numpy arrays)
# ---------------------------------------------------------------------------

_DN = -np.inf
_UPV = np.inf


def _dn(x):
    return np.nextafter(x, _DN)


def _up(x):
    return np.nextafter(x, _UPV)


class Iv:
    """Closed interval [lo, hi] (arrays). Every operation rounds outward by one ulp.

    For a correctly rounded IEEE operation the exact result lies between the
    neighbours of the rounded value, so the enclosure is sound.
    """

    __slots__ = ('lo', 'hi')

    def __init__(self, lo, hi=None):
        self.lo = np.asarray(lo, dtype=float)
        self.hi = self.lo if hi is None else np.asarray(hi, dtype=float)

    @staticmethod
    def _of(x):
        return x if isinstance(x, Iv) else Iv(x)

    def __add__(self, o):
        o = Iv._of(o)
        return Iv(_dn(self.lo + o.lo), _up(self.hi + o.hi))

    __radd__ = __add__

    def __neg__(self):
        return Iv(-self.hi, -self.lo)

    def __sub__(self, o):
        o = Iv._of(o)
        return Iv(_dn(self.lo - o.hi), _up(self.hi - o.lo))

    def __rsub__(self, o):
        return Iv._of(o) - self

    def __mul__(self, o):
        if not isinstance(o, Iv):
            o = np.asarray(o, dtype=float)
            a, b = self.lo * o, self.hi * o
            return Iv(_dn(np.minimum(a, b)), _up(np.maximum(a, b)))
        p1, p2 = self.lo * o.lo, self.lo * o.hi
        p3, p4 = self.hi * o.lo, self.hi * o.hi
        return Iv(_dn(np.minimum(np.minimum(p1, p2), np.minimum(p3, p4))),
                  _up(np.maximum(np.maximum(p1, p2), np.maximum(p3, p4))))

    __rmul__ = __mul__

    def recip(self):
        if not np.all((self.lo > 0) | (self.hi < 0)):
            raise BoundError('az osztó intervalluma tartalmazza a nullát')
        return Iv(_dn(1.0 / self.hi), _up(1.0 / self.lo))

    def __truediv__(self, o):
        return self * Iv._of(o).recip()

    def sq(self):
        a, b = self.lo * self.lo, self.hi * self.hi
        straddle = (self.lo <= 0) & (self.hi >= 0)
        lo = np.where(straddle, 0.0, np.maximum(_dn(np.minimum(a, b)), 0.0))
        return Iv(lo, _up(np.maximum(a, b)))

    def sqrt(self):
        if np.any(self.hi < 0):
            raise BoundError('negatív gyök')
        return Iv(np.maximum(_dn(np.sqrt(np.maximum(self.lo, 0.0))), 0.0), _up(np.sqrt(self.hi)))

    def mag(self):
        return np.maximum(np.abs(self.lo), np.abs(self.hi))

    def __repr__(self):
        return f'Iv({self.lo!r}, {self.hi!r})'


def _widen(lo, hi, eps=TRIG_WIDEN):
    return Iv(_dn(lo - eps), _up(hi + eps))


# π/180 enclosure: np.pi is within ½ ulp of π, the division is correctly rounded
_DEG = Iv(_dn(_dn(np.pi / 180.0)), _up(_up(np.pi / 180.0)))
_PI = Iv(_dn(np.pi), _up(np.pi))


def _contains_point(x, offset, period):
    """True where some offset + k·period may lie in [x.lo, x.hi] (conservative)."""
    k_lo = np.ceil((x.lo - offset) / period - 1e-9)
    k_hi = np.floor((x.hi - offset) / period + 1e-9)
    return k_lo <= k_hi


def iv_cos(x):
    a, b = np.cos(x.lo), np.cos(x.hi)
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    two_pi = 2.0 * np.pi
    hi = np.where(_contains_point(x, 0.0, two_pi), 1.0, hi)
    lo = np.where(_contains_point(x, np.pi, two_pi), -1.0, lo)
    return _widen(lo, hi)


def iv_sin(x):
    a, b = np.sin(x.lo), np.sin(x.hi)
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    two_pi = 2.0 * np.pi
    hi = np.where(_contains_point(x, 0.5 * np.pi, two_pi), 1.0, hi)
    lo = np.where(_contains_point(x, 1.5 * np.pi, two_pi), -1.0, lo)
    return _widen(lo, hi)


def iv_tan(x):
    """tan on (−π/2, π/2), where it is increasing."""
    if np.any(x.lo <= -0.5 * np.pi + 1e-6) or np.any(x.hi >= 0.5 * np.pi - 1e-6):
        raise BoundError('tan intervallum a pólus közelében')
    return _widen(np.tan(x.lo), np.tan(x.hi))


class Dv:
    """Interval forward-mode dual number: value enclosure v and derivative enclosure d (d/du)."""

    __slots__ = ('v', 'd')

    def __init__(self, v, d):
        self.v, self.d = v, d

    @staticmethod
    def const(x):
        x = x if isinstance(x, Iv) else Iv(x)
        return Dv(x, Iv(np.zeros_like(x.lo)))

    def __add__(self, o):
        if isinstance(o, Dv):
            return Dv(self.v + o.v, self.d + o.d)
        return Dv(self.v + o, self.d)

    __radd__ = __add__

    def __neg__(self):
        return Dv(-self.v, -self.d)

    def __sub__(self, o):
        if isinstance(o, Dv):
            return Dv(self.v - o.v, self.d - o.d)
        return Dv(self.v - o, self.d)

    def __rsub__(self, o):
        return (-self) + o

    def __mul__(self, o):
        if isinstance(o, Dv):
            return Dv(self.v * o.v, self.d * o.v + self.v * o.d)
        return Dv(self.v * o, self.d * o)

    __rmul__ = __mul__

    def __truediv__(self, o):
        if isinstance(o, Dv):
            q = self.v / o.v
            return Dv(q, (self.d - q * o.d) / o.v)
        o = Iv._of(o)
        return Dv(self.v / o, self.d / o)

    def sqrt(self):
        r = self.v.sqrt()
        return Dv(r, self.d / (r * 2.0))


def d_cos(x):
    return Dv(iv_cos(x.v), -(iv_sin(x.v) * x.d))


def d_sin(x):
    return Dv(iv_sin(x.v), iv_cos(x.v) * x.d)


def d_tan(x):
    t = iv_tan(x.v)
    return Dv(t, (t.sq() + 1.0) * x.d)


def _dot(a, b):
    out = a[0] * b[0]
    for x, y in zip(a[1:], b[1:]):
        out = out + x * y
    return out


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


# ---------------------------------------------------------------------------
# The bed model (constants taken from the profile, the same floats as the FK)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BedModel:
    points: tuple          # carriage joint XY (3 × 2)
    rays: tuple            # body-fixed unit rays (3 × 2)
    cot0: float            # solve_radial_pose cotangents (same float expressions)
    cot1: float
    centered: tuple        # points − mean(points) (TriPointBed._tilt_offsets)
    offset: tuple          # radial frame → plate reference point (level alignment / top)
    rotation: tuple        # radial basis → plate basis
    q: tuple               # plate box corners in the radial frame (8 × 3)

    @classmethod
    def from_checker(cls, checker):
        bed = checker.bed
        points = np.asarray(bed.points, dtype=float)
        rays = np.asarray(bed.rail_directions(), dtype=float)
        crosses = np.array([rays[0, 0] * rays[1, 1] - rays[0, 1] * rays[1, 0],
                            rays[1, 0] * rays[2, 1] - rays[1, 1] * rays[2, 0],
                            rays[2, 0] * rays[0, 1] - rays[2, 1] * rays[0, 0]])
        cot0 = float(np.dot(rays[0], rays[1]) / crosses[0])
        cot1 = float(-np.dot(rays[0], rays[2]) / crosses[2])
        if bed._level_plate_alignment is None:
            offset = np.array([0.0, 0.0, bed.plate_top_above_joints_mm])
            rotation = np.eye(3)
        else:
            offset, rotation = bed._level_plate_alignment
        box = checker.plate_local
        local = box.center + (mt._SIGNS * box.half) @ box.axes.T
        q = local @ np.asarray(rotation).T + np.asarray(offset)
        if not np.all(crosses > 0):
            raise BoundError('a modell pozitív körüljárású sugarakat feltételez')
        return cls(tuple(map(tuple, points)), tuple(map(tuple, rays)), cot0, cot1,
                   tuple(map(tuple, points - points.mean(axis=0))),
                   tuple(float(v) for v in offset), tuple(map(tuple, np.asarray(rotation))),
                   tuple(map(tuple, q)))


def radial_pose(model, joint_z, want_radii=False):
    """Interval-dual version of ``solve_radial_pose`` → (center[3], basis[3][3]).

    ``joint_z``: three Dv, the carriage joint heights (+Z up, = −motor). The
    construction is the same as the FK: body Z = plane normal, the origin is the
    point of the joint plane that sees the joints along the body-fixed rays, the
    body rotation puts joint 0 on ray 0. Planar coordinates of the two edge
    vectors f = J1 − J0 and s = J2 − J0 are written with the identities
    (f·x, f·y) = (|f|, 0) and (s·x, s·y) = (f·s / |f|, |f × s| / |f|), which hold
    for x = f / |f|, y = n × x, n = f × s / |f × s| (the FK's normalisation by
    the longest edge cancels: every quantity is homogeneous of degree 0 or 1).
    """
    (x0, y0), (x1, y1), (x2, y2) = model.points
    f = [Dv.const(Iv(x1) - x0), Dv.const(Iv(y1) - y0), joint_z[1] - joint_z[0]]
    s = [Dv.const(Iv(x2) - x0), Dv.const(Iv(y2) - y0), joint_z[2] - joint_z[0]]
    nraw = _cross(f, s)
    if not np.all(nraw[2].v.lo > 0):
        raise BoundError('a csuklósík normálisa nem felfelé néz')
    nlen = _dot(nraw, nraw).sqrt()
    flen = _dot(f, f).sqrt()
    n = [c / nlen for c in nraw]
    xa = [c / flen for c in f]
    ya = _cross(n, xa)
    p1 = (flen, None)                                   # (|f|, 0)
    p2 = (_dot(f, s) / flen, nlen / flen)
    c0, c1 = model.cot0, model.cot1
    # twice the circle centres: edge + cot · perp(edge), perp(v) = (−v1, v0)
    tc0 = (p1[0], p1[0] * c0)
    tc1 = (p2[0] - p2[1] * c1, p2[1] + p2[0] * c1)
    ia = (-(tc1[1] - tc0[1]), tc1[0] - tc0[0])
    il = (ia[0] * ia[0] + ia[1] * ia[1]).sqrt()
    ia = (ia[0] / il, ia[1] / il)
    proj = tc0[0] * ia[0] + tc0[1] * ia[1]
    pc = (proj * ia[0], proj * ia[1])
    r0 = (pc[0] * pc[0] + pc[1] * pc[1]).sqrt()
    fd = (-pc[0] / r0, -pc[1] / r0)                     # direction of joint 0 from the origin
    (ra, rb), _, _ = model.rays
    cosine = fd[0] * ra + fd[1] * rb
    sine = fd[1] * ra - fd[0] * rb
    center = [Dv.const(x0) + xa[0] * pc[0] + ya[0] * pc[1],
              Dv.const(y0) + xa[1] * pc[0] + ya[1] * pc[1],
              joint_z[0] + xa[2] * pc[0] + ya[2] * pc[1]]
    col0 = [xa[i] * cosine + ya[i] * sine for i in range(3)]
    col1 = [ya[i] * cosine - xa[i] * sine for i in range(3)]
    basis = [[col0[i], col1[i], n[i]] for i in range(3)]
    if want_radii:
        d1 = (p1[0] - pc[0], -pc[1])
        d2 = (p2[0] - pc[0], p2[1] - pc[1])
        radii = [r0, (d1[0] * d1[0] + d1[1] * d1[1]).sqrt(),
                 (d2[0] * d2[0] + d2[1] * d2[1]).sqrt()]
        return center, basis, radii
    return center, basis


def _apply(basis, vec):
    return [basis[i][0] * vec[0] + basis[i][1] * vec[1] + basis[i][2] * vec[2]
            for i in range(3)]


# ---------------------------------------------------------------------------
# Path specifications (exactly the two interpolation rules of motion_transition)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PathSpec:
    """One move. JOINT_LINEAR: motors m0 + u·dm. POSE_LINEAR: azimuth a0 + u·da (deg),
    tilt t0 + u·dt (deg), model plate-reference Z z0 + u·dz, IK at every u.
    ``delta``: half-width added to m0 and dm (covers residuals of a shape profile)."""
    rule: str
    m0: tuple = (0.0, 0.0, 0.0)
    dm: tuple = (0.0, 0.0, 0.0)
    a0: float = 0.0
    da: float = 0.0
    t0: float = 0.0
    dt: float = 0.0
    z0: float = 0.0
    dz: float = 0.0
    delta: float = 0.0

    def to_json(self):
        return asdict(self)


def plate_frame(model, spec, u):
    """Plate reference frame along the path: (Rc[3], Rb[3][3]) as Dv, u a Dv."""
    if spec.rule == mt.JOINT_LINEAR:
        dl = Iv(-spec.delta, spec.delta)
        jz = []
        for k in range(3):
            m0 = Iv(spec.m0[k]) + dl
            dm = Iv(spec.dm[k]) + dl
            m = Dv(m0 + u.v * dm, u.d * dm)
            jz.append(-m)
        return radial_pose(model, jz)
    if spec.rule != mt.POSE_LINEAR:
        raise BoundError(f'ismeretlen szabály: {spec.rule}')
    a = (Dv.const(spec.a0) + u * spec.da) * _DEG
    t = (Dv.const(spec.t0) + u * spec.dt) * _DEG
    tn, ca, sa = d_tan(t), d_cos(a), d_sin(a)
    # TriPointBed._tilt_offsets: tan(t) · ((points − mean) · (cos a, sin a)); joints z = −offsets
    jz = [-(tn * (ca * cx + sa * cy)) for cx, cy in model.centered]
    rc, rb = radial_pose(model, jz)
    # inverse_kinematics: a common shift puts the plate reference point at the target Z
    off_z = rb[2][0] * model.offset[0] + rb[2][1] * model.offset[1] + rb[2][2] * model.offset[2]
    z = Dv.const(spec.z0) + u * spec.dz
    return [rc[0], rc[1], z - off_z], rb


def path_state(model, spec, u):
    """Actuator values (down-positive, 3 Dv) and telescope radii (3 Dv) along the path."""
    if spec.rule == mt.JOINT_LINEAR:
        dl = Iv(-spec.delta, spec.delta)
        motors = []
        for k in range(3):
            m0 = Iv(spec.m0[k]) + dl
            dm = Iv(spec.dm[k]) + dl
            motors.append(Dv(m0 + u.v * dm, u.d * dm))
        _, _, radii = radial_pose(model, [-m for m in motors], want_radii=True)
        return motors, radii
    a = (Dv.const(spec.a0) + u * spec.da) * _DEG
    t = (Dv.const(spec.t0) + u * spec.dt) * _DEG
    tn, ca, sa = d_tan(t), d_cos(a), d_sin(a)
    offsets = [tn * (ca * cx + sa * cy) for cx, cy in model.centered]
    rc, rb, radii = radial_pose(model, [-o for o in offsets], want_radii=True)
    off_z = rb[2][0] * model.offset[0] + rb[2][1] * model.offset[1] + rb[2][2] * model.offset[2]
    z = Dv.const(spec.z0) + u * spec.dz
    shift = rc[2] + off_z - z                 # inverse_kinematics: plate centre to the target Z
    return [o + shift for o in offsets], radii


def kinematic_enclosure(model, spec, pieces=PIECES):
    """Per piece: lower / upper enclosure of each actuator value and lower bound of each
    telescope radius (mean-value form about both piece ends) → dict of arrays."""
    e = np.arange(pieces + 1, dtype=float) / pieces
    lo, hi = e[:-1], e[1:]
    h = _up(hi - lo)
    mi, ri = path_state(model, spec, _u_dual(lo, hi, 0))
    ml, rl = path_state(model, spec, _u_dual(lo, lo, 0))
    mr, rr = path_state(model, spec, _u_dual(hi, hi, 0))
    m_lo = np.stack([_mv_lower(ml[k].v, mr[k].v, mi[k].d, h) for k in range(3)], axis=1)
    m_hi = np.stack([_mv_upper(ml[k].v, mr[k].v, mi[k].d, h) for k in range(3)], axis=1)
    r_lo = np.stack([_mv_lower(rl[k].v, rr[k].v, ri[k].d, h) for k in range(3)], axis=1)
    return {'motor_lo': m_lo, 'motor_hi': m_hi, 'radius_lo': r_lo}


def corners(model, rc, rb, axis=-1):
    """Plate box corners c_k = Rc + Rb q_k as 3 Dv whose arrays carry the 8 corners
    along a new trailing axis (Rc / Rb arrays must have a trailing length-1 axis)."""
    q = np.asarray(model.q, dtype=float)
    return [rc[i] + (rb[i][0] * q[:, 0] + rb[i][1] * q[:, 1] + rb[i][2] * q[:, 2])
            for i in range(3)]


def _u_dual(lo, hi, extra_dims=1):
    lo = np.asarray(lo, float).reshape(np.shape(lo) + (1,) * extra_dims)
    hi = np.asarray(hi, float).reshape(np.shape(hi) + (1,) * extra_dims)
    return Dv(Iv(lo, hi), Iv(np.ones_like(lo)))


def speed_bounds(model, spec, u_lo, u_hi):
    """V ≥ sup_{u∈[u_lo,u_hi]} max_k |c_k'(u)| for each piece (arrays) – rounded up."""
    rc, rb = plate_frame(model, spec, _u_dual(u_lo, u_hi))
    acc = None
    for comp in corners(model, rc, rb):
        m = comp.d.mag()
        sq = _up(m * m)
        acc = sq if acc is None else _up(acc + sq)
    return _up(np.sqrt(acc)).max(axis=-1)


@dataclass
class SpeedProfile:
    """Piecewise speed bound of one move: V[p] on [p/P, (p+1)/P]."""
    spec: PathSpec
    V: np.ndarray

    @property
    def pieces(self):
        return len(self.V)

    def total(self):
        return travel_bound(self.V, 0.0, 1.0)

    def between(self, u0, u1):
        return travel_bound(self.V, u0, u1)


def travel_bound(V, u0, u1):
    """Upper bound of ∫_{u0}^{u1} max_k |c_k'| from piecewise speed bounds V (rounded up)."""
    P = len(V)
    if u1 <= u0:
        return 0.0
    a, b = u0 * P, u1 * P
    i0, i1 = int(math.floor(a)), min(int(math.ceil(b)), P)
    i0 = max(0, min(i0, P - 1))
    total = 0.0
    for i in range(i0, i1):
        w = min(b, i + 1) - max(a, i)
        if w > 0:
            total += float(V[i]) * w
    return float(_up(total / P * (1.0 + 1e-12)))


def speed_profile(model, spec, pieces=PIECES):
    edges = np.arange(pieces + 1, dtype=float) / pieces
    V = speed_bounds(model, spec, edges[:-1], edges[1:])
    if not np.all(np.isfinite(V)):
        raise BoundError('nem véges sebességkorlát')
    return SpeedProfile(spec, V)


# ---------------------------------------------------------------------------
# Separating-plane certificate
# ---------------------------------------------------------------------------

def _mv_lower(f_left, f_right, fd, h):
    """Lower bound on a piece [ul, ul + h] from the mean-value form about both ends."""
    left = _dn(f_left.lo + np.minimum(0.0, _dn(fd.lo * h)))      # f(ul) + f'·[0, h]
    right = _dn(f_right.lo - np.maximum(0.0, _up(fd.hi * h)))    # f(ur) − f'·[0, h]
    return np.maximum(left, right)


def _mv_upper(f_left, f_right, fd, h):
    left = _up(f_left.hi + np.maximum(0.0, _up(fd.hi * h)))
    right = _up(f_right.hi - np.minimum(0.0, _dn(fd.lo * h)))
    return np.minimum(left, right)


def _bcast_dv(x, shape):
    return Dv(Iv(np.broadcast_to(x.v.lo, shape), np.broadcast_to(x.v.hi, shape)),
              Iv(np.broadcast_to(x.d.lo, shape), np.broadcast_to(x.d.hi, shape)))


def _concat_dv(items, axis):
    shape = np.broadcast_shapes(*[np.shape(it.v.lo) for it in items])
    items = [_bcast_dv(it, shape) for it in items]
    cat = np.concatenate
    return Dv(Iv(cat([it.v.lo for it in items], axis), cat([it.v.hi for it in items], axis)),
              Iv(cat([it.d.lo for it in items], axis), cat([it.d.hi for it in items], axis)))


class SeparationContext:
    """Plate frames of one interval [u0, u1] on ``pieces`` sub-pieces (interval, left, right).

    ``lower_bound(Y, axes)`` encloses, for every sub-piece and every candidate
    unit vector n, min_{j,k} n·(y_j − c_k(u)) ≤ d(plate(u), box) and returns the
    minimum over sub-pieces of the best candidate. Candidates: the 15 axes of the
    separating-axis test (3 plate axes = columns of the radial basis, 3 partner
    axes, their 9 normalised cross products) with both signs. Any unit vector
    gives a valid bound; the axes only make it tight (vertex–face, edge–edge).
    """

    def __init__(self, model, spec, u0, u1, pieces=SEP_PIECES):
        e = u0 + (u1 - u0) * np.arange(pieces + 1, dtype=float) / pieces
        e[0], e[-1] = u0, u1
        lo, hi = e[:-1], e[1:]
        self.h = _up(hi - lo).reshape(-1, 1, 1, 1)
        self.frames = [plate_frame(model, spec, _u_dual(a, b, 3))
                       for a, b in ((lo, hi), (lo, lo), (hi, hi))]
        self.cks = [corners(model, rc, rb) for rc, rb in self.frames]   # (P,1,1,8)

    def lower_bound(self, Y, axes):
        Y = np.asarray(Y, dtype=float)
        axes = np.asarray(axes, dtype=float)
        fs = []
        for (rc, rb), ck in zip(self.frames, self.cks):
            plate_axes = [[rb[i][c] for i in range(3)] for c in range(3)]
            dirs = list(plate_axes)
            dirs += [[Dv.const(axes[i, l]) for i in range(3)] for l in range(3)]
            for pa in plate_axes:
                for l in range(3):
                    e = [Dv.const(axes[i, l]) for i in range(3)]
                    dirs.append(_cross(pa, e))
            fs.append(dirs)
        # drop cross products that may vanish (parallel axes) on any of the three frames
        keep = []
        for d in range(len(fs[0])):
            ok = True
            for dirs in fs:
                n2 = _dot(dirs[d], dirs[d]).v
                if np.any(n2.lo <= 1e-12):
                    ok = False
            if ok:
                keep.append(d)
        vals = []
        for dirs, ck in zip(fs, self.cks):
            comps = []
            for c in range(3):
                items = []
                for d in keep:
                    n = dirs[d]
                    if d >= 6:                                      # normalise cross products
                        n = [x / _dot(dirs[d], dirs[d]).sqrt() for x in dirs[d]]
                    items.append(n[c])
                comps.append(_concat_dv(items, axis=1))           # (P, ndir, 1, 1)
            diff = [(-ck[c]) + Y[:, c].reshape(1, 1, -1, 1) for c in range(3)]
            vals.append(_dot(comps, diff))                        # (P, ndir, 8, 8)
        f_i, f_l, f_r = vals
        plus = _mv_lower(f_l.v, f_r.v, f_i.d, self.h).min(axis=(2, 3))
        minus = -_mv_upper(f_l.v, f_r.v, f_i.d, self.h).max(axis=(2, 3))
        best = np.maximum(plus, minus).max(axis=1)                # best direction per piece
        out = float(np.min(best))
        # fixed partner axes are unit only to float precision: shrink a positive bound
        return out * (1.0 - 1e-14) if out > 0 else out


def separation_lower_bound(model, spec, u0, u1, partner_corners, partner_axes,
                           pieces=SEP_PIECES):
    """Lower bound of d(plate(u), partner box) for u ∈ [u0, u1] (mm), or −inf."""
    try:
        return SeparationContext(model, spec, u0, u1, pieces).lower_bound(
            partner_corners, partner_axes)
    except BoundError:
        return -math.inf


# ---------------------------------------------------------------------------
# Certified checker: same paths / samples as motion_transition, V2 bound
# ---------------------------------------------------------------------------

F_SEPARATION = 32768        # some interval closed by the separating-plane certificate
F_GEOM_V1_ONLY = 65536      # GEOMETRY_OK of bound v1 not confirmed by bound v2
FLAGS_V2 = {'SEPARATION_CERTIFICATE': F_SEPARATION, 'GEOM_V1_ONLY': F_GEOM_V1_ONLY}
GROUPS = ('HEAD_TO_BED', 'BEAM_TO_BED', 'OTHER')
_GROUP_ATTR = {'HEAD_TO_BED': 'd_head', 'BEAM_TO_BED': 'd_beam', 'OTHER': 'd_other'}


def path_spec(checker, start_pose, end_pose, rule, info=None):
    """PathSpec of the move that ``MotionChecker.path`` samples."""
    if rule == mt.JOINT_LINEAR:
        if info is None:
            _, info = checker.path(start_pose, end_pose, rule)
        if not (isinstance(info, tuple) and len(info) == 2 and isinstance(info[0], (tuple, list))):
            raise BoundError(f'a mozgás végpontja nem érhető el: {info}')
        m0, m1 = np.asarray(info[0], float), np.asarray(info[1], float)
        return PathSpec(rule, m0=tuple(float(v) for v in m0),
                        dm=tuple(float(v) for v in m1 - m0))
    a0, t0, z0 = (float(v) for v in start_pose)
    a1, t1, z1 = (float(v) for v in end_pose)
    da = (a1 - a0 + 180.0) % 360.0 - 180.0
    zm0, zm1 = checker.ev.model_z(z0), checker.ev.model_z(z1)
    return PathSpec(rule, a0=a0, da=da, t0=t0, dt=t1 - t0, z0=zm0, dz=zm1 - zm0)


def group_lower_bound(si_d, sj_d, required, travel, tol):
    """Lipschitz bound of one partner group on an interval (mm of slack), capped."""
    if si_d is None or sj_d is None:
        return None
    a = si_d - required - EVAL_MARGIN_MM
    b = sj_d - required - EVAL_MARGIN_MM
    return min(0.5 * (a + b - travel), a, b)


class CertifiedMotionChecker(mt.MotionChecker):
    """``MotionChecker`` with the proven GEOM_BOUND_V2 interval bound.

    Paths, samples, statuses and the refinement rule are those of the base
    class; only the interval lower bound changes: per partner group the
    Lipschitz bound with the certified corner travel, and, where that does not
    close, the separating-plane certificate.
    """

    def __init__(self, evaluator, settings=mt.TransitionSettings(), pieces=PIECES,
                 separation=True, cache_size=4096):
        super().__init__(evaluator, settings)
        self.model = BedModel.from_checker(self)
        self.pieces = pieces
        self.separation = separation
        self._profiles = {}
        self._cache_size = cache_size
        self._sep_cache, self._sep_ctx, self.sep_calls = {}, {}, 0
        self.groups = {}
        for partner, group, boxes in self.partners:
            g = self.groups.setdefault(group, {'required': 0.0, 'boxes': []})
            g['required'] = max(g['required'], float(partner.required))
            for b in boxes:
                g['boxes'].append((b.corners, b.box.axes))

    def profile_for(self, spec):
        key = spec
        prof = self._profiles.get(key)
        if prof is None:
            prof = speed_profile(self.model, spec, self.pieces)
            if len(self._profiles) >= self._cache_size:
                self._profiles.pop(next(iter(self._profiles)))
            self._profiles[key] = prof
        return prof

    def separation_bound(self, spec, group, u0, u1):
        """Lower bound of the group's slack on [u0, u1] from separating planes (cached)."""
        key = (spec, group, u0, u1)
        if key in self._sep_cache:
            return self._sep_cache[key]
        g = self.groups[group]
        best = math.inf
        try:
            ctx = self._sep_ctx.get((spec, u0, u1))
            if ctx is None:
                ctx = SeparationContext(self.model, spec, u0, u1)
                self._sep_ctx = {(spec, u0, u1): ctx}
            for corners_, axes in g['boxes']:
                best = min(best, ctx.lower_bound(corners_, axes))
        except BoundError:
            best = -math.inf
        out = best - g['required'] - EVAL_MARGIN_MM
        self._sep_cache[key] = out
        self.sep_calls += 1
        return out

    def interval_bound(self, si, sj, travel, spec, try_separation):
        """(lower bound of the slack on [si.u, sj.u], method, per-group detail)."""
        lb, method, detail = math.inf, M_LIPSCHITZ, {}
        for group, g in self.groups.items():
            attr = _GROUP_ATTR[group]
            lip = group_lower_bound(getattr(si, attr), getattr(sj, attr), g['required'],
                                    travel, self.tol)
            if lip is None:
                lip = -math.inf                          # group distance unknown at an end
            val, how = lip, M_LIPSCHITZ
            ai = getattr(si, attr)
            aj = getattr(sj, attr)
            hopeless = (ai is not None and aj is not None and
                        min(ai, aj) - g['required'] < SEP_TRIGGER * travel)
            if lip < -self.tol and try_separation and spec is not None and hopeless:
                sep = self.separation_bound(spec, group, si.u, sj.u)
                if sep > val:
                    val, how = sep, M_SEPARATION
            detail[group] = (val, how)
            if val < lb:
                lb = val
            if how == M_SEPARATION:
                method = M_SEPARATION
        return lb, method, detail

    def check(self, start_pose, end_pose, rule=None, keep_samples=False):
        st = self.settings
        rule = rule or st.rule
        self._check_head()
        at, info = self.path(start_pose, end_pose, rule)
        if at is None:
            code, reason = info
            s = mt.Sample(0.0, code, None, reason=reason or '')
            out = mt.classify_transition({0.0: s}, [], self, rule, keep_samples,
                                         endpoint_undefined=True)
            out.update(bound_version=BOUND_VERSION, travel_mm=None, bound_error='',
                       separation_intervals=0)
            return out
        bound_error = ''
        self._sep_cache, self._sep_ctx = {}, {}
        try:
            spec = path_spec(self, start_pose, end_pose, rule, info)
            profile = self.profile_for(spec)
        except BoundError as exc:
            spec, profile, bound_error = None, None, str(exc)
        samples = {}
        for k in range(st.initial_intervals + 1):
            u = k / st.initial_intervals
            samples[u] = at(u)
        intervals = []
        budget_hit = False
        while True:
            ordered = mt._sample_order(samples)
            geo = [s for s in ordered if s.geometric]
            violation = any(s.code in (bs.CLEARANCE, bs.INTERSECTION) for s in ordered)
            best = min((s.slack for s in geo if s.slack is not None), default=math.inf)
            todo, intervals = [], []
            for si, sj in zip(ordered, ordered[1:]):
                rec = {'u0': si.u, 'u1': sj.u, 'lb': None, 'state': 'open', 'method': None}
                intervals.append(rec)
                if not (si.geometric and sj.geometric) or si.slack is None or sj.slack is None:
                    rec['state'] = 'nongeometric'
                    continue
                if profile is None:
                    rec['state'] = 'unbounded'
                    continue
                travel = profile.between(si.u, sj.u)
                ends_ok = si.slack >= -self.tol and sj.slack >= -self.tol
                lb, method, _ = self.interval_bound(
                    si, sj, travel, spec, self.separation and ends_ok and not violation)
                rec['lb'], rec['chord'], rec['method'] = lb, travel, method
                if lb >= -self.tol:
                    rec['state'] = 'bounded'
                    continue
                if violation and lb >= best - st.worst_precision_mm:
                    rec['state'] = 'located'
                    continue
                if sj.u - si.u <= st.min_du * (1 + 1e-9):
                    rec['state'] = 'unbounded'
                    continue
                todo.append(0.5 * (si.u + sj.u))
            if not todo:
                break
            if len(samples) + len(todo) > st.max_samples:
                budget_hit = True
                for rec in intervals:
                    if rec['state'] == 'open':
                        rec['state'] = 'unbounded'
                break
            for u in todo:
                samples[u] = at(u)
        out = mt.classify_transition(samples, intervals, self, rule, keep_samples,
                                     budget_hit=budget_hit)
        nsep = sum(1 for r in intervals if r['state'] == 'bounded'
                   and r['method'] == M_SEPARATION)
        if nsep:
            out['flags'] |= F_SEPARATION
        out.update(bound_version=BOUND_VERSION,
                   travel_mm=profile.total() if profile is not None else None,
                   bound_error=bound_error, separation_intervals=nsep)
        return out


def fk_point_error(checker, motors, model=None):
    """(distance of the float FK corners outside the interval enclosure, enclosure width), mm."""
    sample = checker.sample(0.0, motors)
    if sample.corners is None:
        return None
    model = model or BedModel.from_checker(checker)
    spec = PathSpec(mt.JOINT_LINEAR, m0=tuple(float(v) for v in motors))
    rc, rb = plate_frame(model, spec, _u_dual([0.0], [0.0]))
    cs = corners(model, rc, rb)
    lo = np.stack([c.v.lo[0] for c in cs], axis=1)
    hi = np.stack([c.v.hi[0] for c in cs], axis=1)
    outside = float(np.max(np.maximum(lo - sample.corners, sample.corners - hi)))
    return max(outside, 0.0), float(np.max(hi - lo))


def module_sha256():
    parts = [BOUND_VERSION, repr((EVAL_MARGIN_MM, MOTOR_DELTA_MM, TRIG_WIDEN, PIECES,
                                  SEP_PIECES, SEP_TRIGGER))] + [inspect.getsource(obj) for obj in (
        Iv, _widen, _contains_point, iv_cos, iv_sin, iv_tan, Dv, d_cos, d_sin, d_tan, _dot,
        _cross, BedModel, radial_pose, PathSpec, plate_frame, path_state, kinematic_enclosure,
        corners, _u_dual, speed_bounds,
        travel_bound, speed_profile, _mv_lower, _mv_upper, _bcast_dv, _concat_dv, SeparationContext,
        separation_lower_bound, path_spec,
        group_lower_bound, CertifiedMotionChecker)]
    return hashlib.sha256('\n'.join(parts).encode('utf-8')).hexdigest()
