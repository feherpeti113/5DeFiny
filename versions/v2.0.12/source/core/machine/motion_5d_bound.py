"""TASK-02.7.6B – GEOM_BOUND_5D: continuous clearance bound for two MOVING bodies.

GEOM_BOUND_V2 (``motion_bound``) proves a lower bound of the plate–partner
distance while the plate moves and every partner is fixed. In a simultaneous
5-axis move the head parts and the CoreXY beam move as well. This module
extends the two V2 certificates to a pair of moving rigid bodies A(u), B(u),
u ∈ [0, 1]; it reuses the V2 interval arithmetic (``Iv`` / ``Dv``), the plate
kinematics enclosure (``plate_frame``) and the plate corner speed profile
unchanged.

Bodies (config-v1.2, geometry decision (a), see ``motion_5d``)
---------------------------------------------------------------
PLATE        rigid box placed by the forward kinematics of Z1, Z2, Z3
             (JOINT_LINEAR_5D) or by the inverse kinematics of the
             interpolated pose (POSE_LINEAR_5D).
TRANSLATING  a box set that only translates: c(u) = c(0) + u·w. The head parts
             move with the head, w = (ΔX, ΔY, 0); the beam spans X and travels
             with the head in Y, w = (0, ΔY, 0) (beam_y = head_y + 10 mm).
FIXED        frame members, w = 0.

L1 (relative Lipschitz bound, PROVEN). For rigid motions T, S and convex A, B,
    d(T A, S B) ≥ d(A, B) − max_k |T a_k − a_k| − max_j |S b_j − b_j|,
because the displacement field of a rigid motion is affine, its norm is
convex and its maximum over a box is reached at a corner. With D_A(a, u) the
largest corner path length of A between a and u (and D_B likewise),
    s(u) ≥ max(s(a) − D_A(a,u) − D_B(a,u), s(b) − D_A(u,b) − D_B(u,b))
         ≥ (s(a) + s(b) − L_ab) / 2,   L_ab = ∫_a^b (V_A(u) + V_B(u)) du,
for any path, monotonic or not, where V ≥ sup max_k |c_k'|. For the plate V is
the V2 interval speed profile; for a translating body V = |w| (rounded up);
for two translating bodies only the relative translation matters and
V = |w_A − w_B| (d(A + a, B + b) = d(A + a − b, B)).

L2 (separating-plane certificate for two moving bodies, PROVEN). For any unit
vector n(u) and convex A(u), B(u): d(A(u), B(u)) ≥ min_{j,k} n(u)·(b_j(u) − a_k(u)).
f(u) = n(u)·(b_j(u) − a_k(u)) is enclosed on a piece with the mean-value form
f(u) ∈ f(u0) + f'([u])·([u] − u0) about both piece ends; b_j(u) of a
translating body is a dual number with derivative w, the plate corners and
plate axes are the V2 duals, so the varying normal and the motion of BOTH
bodies enter f'. Candidate normals: the 3 + 3 box axes and their 9 cross
products (a cross product whose enclosure may vanish is dropped – no zero
divisor passes), both signs. Each candidate is a valid bound; the axes only
make it tight.

Numerics: every interval operation rounds outwards (V2). Sampled distances use
float FK and float box distances; ``EVAL_MARGIN_MM`` (1e-9 mm) is subtracted
(assumption F2, engineering margin, not a proof). libm sin/cos/tan results are
widened by 1e-15 (assumption F1). An interval that neither L1 nor L2 closes is
refined; one that cannot be refined keeps the move UNRESOLVED.
"""
from __future__ import annotations

import hashlib
import inspect
import math

import numpy as np

try:
    from . import motion_bound as mb
except ImportError:  # unittest discovery from this directory
    import motion_bound as mb

BOUND_5D_VERSION = 'GEOM_BOUND_5D_V1'
EVAL_MARGIN_MM = mb.EVAL_MARGIN_MM
SEP_PIECES = mb.SEP_PIECES

Iv, Dv, BoundError = mb.Iv, mb.Dv, mb.BoundError
_up, _dn = mb._up, mb._dn

PLATE, TRANSLATING, FIXED = 'PLATE', 'TRANSLATING', 'FIXED'


# ---------------------------------------------------------------------------
# Speeds and travel (L1)
# ---------------------------------------------------------------------------

def speed_upper(w):
    """|w| rounded up (outward-rounded sum of squares and square root)."""
    acc = 0.0
    for c in np.asarray(w, dtype=float):
        acc = float(_up(acc + float(_up(c * c))))
    return float(_up(math.sqrt(acc))) if acc > 0 else 0.0


def pair_speed_const(kind_a, w_a, kind_b, w_b):
    """Constant (u-independent) part of V_A + V_B for one body pair.

    Two translating / fixed bodies: |w_A − w_B| (only the relative translation
    changes their distance). A plate and a translating body: |w| (the plate part
    comes from the plate speed profile)."""
    if kind_a == PLATE and kind_b == PLATE:
        raise BoundError('két asztaltest nem fordulhat elő')
    if PLATE in (kind_a, kind_b):
        other = w_b if kind_a == PLATE else w_a
        return speed_upper(other)
    return speed_upper(np.asarray(w_a, float) - np.asarray(w_b, float))


def pair_travel(plate_profile, uses_plate, const_speed, u0, u1):
    """Upper bound of ∫_{u0}^{u1} (V_A + V_B) du (rounded up)."""
    if u1 <= u0:
        return 0.0
    total = 0.0
    if uses_plate and plate_profile is not None:
        total = plate_profile.between(u0, u1)
    if const_speed:
        total = float(_up(total + float(_up(const_speed * float(_up(u1 - u0))))))
    return float(_up(total * (1.0 + 1e-12))) if total > 0 else 0.0


def lipschitz_lower(s_a, s_b, travel):
    """L1 on one interval: (s_a + s_b − L) / 2, capped by both ends (EVAL margin applied)."""
    if s_a is None or s_b is None:
        return -math.inf
    a, b = s_a - EVAL_MARGIN_MM, s_b - EVAL_MARGIN_MM
    return min(0.5 * (a + b - travel), a, b)


# ---------------------------------------------------------------------------
# Separating-plane certificate for two moving bodies (L2)
# ---------------------------------------------------------------------------

def piece_duals(u0, u1, pieces=SEP_PIECES):
    """(h, [interval, left, right] u duals) on ``pieces`` sub-pieces of [u0, u1]."""
    e = u0 + (u1 - u0) * np.arange(pieces + 1, dtype=float) / pieces
    e[0], e[-1] = u0, u1
    lo, hi = e[:-1], e[1:]
    h = _up(hi - lo).reshape(-1, 1, 1, 1)
    return h, [mb._u_dual(lo, hi, 3), mb._u_dual(lo, lo, 3), mb._u_dual(hi, hi, 3)]


def _const_axes(axes):
    ax = np.asarray(axes, dtype=float)
    return [[Dv.const(float(ax[i, l])) for i in range(3)] for l in range(3)]


def plate_frames(model, spec, duals):
    """Plate corners (slot A: trailing axis of 8) and axes for the three duals."""
    out = []
    for u in duals:
        rc, rb = mb.plate_frame(model, spec, u)
        ck = mb.corners(model, rc, rb)                          # (P,1,1,8)
        axes = [[rb[i][c] for i in range(3)] for c in range(3)]
        out.append((ck, axes))
    return out


def translating_frames(corners0, axes, w, duals, slot):
    """Corners c0 + u·w of a translating box (slot 'A': (P,1,1,n), 'B': (P,1,n,1))."""
    c0 = np.asarray(corners0, dtype=float)
    shape = (1, 1, 1, -1) if slot == 'A' else (1, 1, -1, 1)
    w = np.asarray(w, dtype=float)
    ax = _const_axes(axes)
    out = []
    for u in duals:
        comps = []
        for c in range(3):
            base = Iv(c0[:, c].reshape(shape))
            wc = float(w[c])
            if wc == 0.0:
                comps.append(Dv.const(base))
            else:
                comps.append(Dv(base + u.v * wc, u.d * wc))
        out.append((comps, ax))
    return out


def _concat_to(items, shape):
    full = (shape[0], 1, 1, 1)
    items = [mb._bcast_dv(it, full) for it in items]
    cat = np.concatenate
    return Dv(Iv(cat([it.v.lo for it in items], 1), cat([it.v.hi for it in items], 1)),
              Iv(cat([it.d.lo for it in items], 1), cat([it.d.hi for it in items], 1)))


def separation_lower_bound(frames_a, frames_b, h):
    """min over sub-pieces of max over candidate normals of min_{j,k} n·(b_j − a_k)."""
    P = h.shape[0]
    fs = []
    for (_, axa), (_, axb) in zip(frames_a, frames_b):
        dirs = list(axa) + list(axb) + [mb._cross(a, b) for a in axa for b in axb]
        fs.append(dirs)
    keep = []
    for d in range(len(fs[0])):
        ok = True
        for dirs in fs:
            n2 = mb._dot(dirs[d], dirs[d]).v
            if np.any(np.asarray(n2.lo) <= 1e-12):
                ok = False
        if ok:
            keep.append(d)
    if not keep:
        raise BoundError('nincs használható szeparáló irány')
    vals = []
    for (ca, _), (cb, _), dirs in zip(frames_a, frames_b, fs):
        comps = []
        for c in range(3):
            items = []
            for d in keep:
                n = dirs[d]
                if d >= 6:                                     # normalise cross products
                    nn = mb._dot(dirs[d], dirs[d]).sqrt()
                    n = [x / nn for x in dirs[d]]
                items.append(n[c])
            comps.append(_concat_to(items, (P,)))              # (P, ndir, 1, 1)
        diff = [cb[c] - ca[c] for c in range(3)]               # (P, 1, nB, nA)
        vals.append(mb._dot(comps, diff))                      # (P, ndir, nB, nA)
    f_i, f_l, f_r = vals
    shape = np.broadcast_shapes(np.shape(f_i.v.lo), np.shape(f_l.v.lo), np.shape(f_r.v.lo))
    f_i = mb._bcast_dv(f_i, shape)
    f_l = mb._bcast_dv(f_l, shape)
    f_r = mb._bcast_dv(f_r, shape)
    plus = mb._mv_lower(f_l.v, f_r.v, f_i.d, h).min(axis=(2, 3))
    minus = -mb._mv_upper(f_l.v, f_r.v, f_i.d, h).max(axis=(2, 3))
    best = np.maximum(plus, minus).max(axis=1)                 # best normal per piece
    out = float(np.min(best))
    # constant (box) axes are unit only to float precision: shrink a positive bound
    return out * (1.0 - 1e-14) if out > 0 else out


def module_sha256():
    parts = [BOUND_5D_VERSION, repr((EVAL_MARGIN_MM, SEP_PIECES)), mb.module_sha256()] + [
        inspect.getsource(obj) for obj in (
            speed_upper, pair_speed_const, pair_travel, lipschitz_lower, piece_duals,
            _const_axes, plate_frames, translating_frames, _concat_to,
            separation_lower_bound)]
    return hashlib.sha256('\n'.join(parts).encode('utf-8')).hexdigest()
