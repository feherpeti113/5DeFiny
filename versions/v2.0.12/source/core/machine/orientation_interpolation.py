"""TASK-MATH-15 – continuous interpolation of the two-DOF plate orientation.

Kernel ``SLOPE_LINEAR_ORIENTATION_V1``. Standalone: no live code is changed and no
caller is connected (integration PLANNED).

Representation (existing conventions, ``kinematics.TriPointBed`` / M14)
----------------------------------------------------------------------
The orientation is the UPWARD plate normal n (n_z > 0; the tool is vertical, so the
whole orientation lives in the bed). It has two degrees of freedom; plate yaw is not
a free variable of this model and is not interpolated or claimed. Equivalent forms:

    slope    g = (n_x, n_y) / n_z = tan θ · (cos φ, sin φ)       (dimensionless, regular)
    normal   n = (g_x, g_y, 1) / √(1 + |g|²)
    angles   θ = atan2(|n_xy|, n_z), φ = atan2(n_y, n_x) mod 360 (deg); φ := 0 for
             θ ≤ 1e-9° (the canonical reporting rule of ``_orientation_from_normal``).

g is the negated gradient of the joint plane: ``_tilt_offsets`` = D g, and every
actuator vector is Z = D g + s·1 (M14), so g = P Z with a constant P.

Interpolation law
-----------------
    g(u) = (1 − u)·g0 + u·g1,   u ∈ [0, 1]     (endpoints exact; g0 = g1 → g0)

* It is EXACTLY the orientation the executed machine rule JOINT_LINEAR(_5D) produces:
  Z(u) = Z0 + u(Z1 − Z0) gives g(u) = P Z(u) = g0 + u(g1 − g0).
* No azimuth arithmetic: no wrap (359° → 1° takes the short way by construction), no
  dependence on φ at θ = 0, opposite azimuths pass through the level pose
  deterministically (the polar POSE_LINEAR rules call that POSE_AMBIGUOUS).
* Trace: the central (gnomonic) projection maps the segment [g0, g1] onto the MINOR
  great-circle arc between n0 and n1 (it stays in the upper hemisphere). SLERP and
  the slicer's nlerp trace the same arc; only the speed law differs:
      SLERP          α(u) = u·Ω (constant angular speed, Ω = ∠(n0, n1));
      slope-linear   n(u) ∝ v(u) = (g(u), 1), dα/du = |v × v'| / |v|², v' = (g1 − g0, 0);
      nlerp          n(u) ∝ (1 − u)·n0 + u·n1 (slicer._densify_segments).
  The angle from the start α(u) is strictly increasing for slope-linear; tilt is not
  monotone in general, but |g(u)| ≤ max(|g0|, |g1|) (convex norm), so
  θ(u) ≤ max(θ0, θ1).
* The polar POSE_LINEAR law (φ, θ linear) traces a different curve and is not this one.

Contract
--------
Inputs must be finite; a normal must be non-zero with n_z > 0 (n_z ≤ 0:
UNSUPPORTED_HEMISPHERE — includes horizontal normals and the antipode of any valid
normal); u ∈ [0, 1] (no extrapolation); an optional ``max_tilt_deg`` is a geometric
domain check (OUT_OF_DOMAIN), never a clamp. Machine reachability (actuators,
workspace, collision) is a separate question: a reachable pair of end orientations does
not make the path reachable. ``machine_orientation_rate`` gives dq/du by the M14 chain
rule (a local rate diagnostic, not a reachability or safety statement). No angular
subdivision, feed or acceleration logic is provided here.
"""
from __future__ import annotations

import math

import numpy as np

from .kinematics import TriPointBed

ORIENTATION_VERSION = 'SLOPE_LINEAR_ORIENTATION_V1'
POLAR_TILT_EPS_DEG = 1e-9
UNITS = {'slope': 'dimensionless (tan tilt)', 'angles': 'deg',
         'angular_distance': 'rad', 'angular_speed': 'rad per unit u'}


class OrientationError(ValueError):
    """Explicit refusal; nothing is clamped or flipped."""

    def __init__(self, code, **values):
        self.code = code
        self.diagnostics = {'code': code, **values}
        super().__init__(f'{code}: {values}' if values else code)


def _array(name, value, size):
    if isinstance(value, bool):
        raise OrientationError('INVALID_INPUT', name=name, value=repr(value))
    try:
        array = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        raise OrientationError('INVALID_INPUT', name=name, value=repr(value)) from None
    if array.shape != (size,) or not np.isfinite(array).all():
        raise OrientationError('INVALID_INPUT', name=name, value=repr(value))
    return array


def _scalar(name, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise OrientationError('INVALID_INPUT', name=name, value=repr(value))
    return float(value)


def _check_tilt(g, max_tilt_deg):
    if max_tilt_deg is None:
        return
    limit = _scalar('max_tilt_deg', max_tilt_deg)
    tilt = math.degrees(math.atan(math.hypot(g[0], g[1])))
    if tilt > limit:
        raise OrientationError('OUT_OF_DOMAIN', tilt_deg=tilt, max_tilt_deg=limit)


def normal_to_slope(normal, *, max_tilt_deg=None):
    """g = n_xy / n_z for a non-zero upward normal (any length)."""
    n = _array('normal', normal, 3)
    if not np.any(n):
        raise OrientationError('ZERO_NORMAL')
    if not n[2] > 0.0:
        raise OrientationError('UNSUPPORTED_HEMISPHERE', normal=n.tolist(),
                               reason='the vertical tool reaches upward normals only')
    with np.errstate(over='ignore'):
        g = n[:2] / n[2]
    if not np.isfinite(g).all():
        raise OrientationError('INVALID_INPUT', name='normal', value=n.tolist(),
                               reason='slope overflow (normal too close to horizontal)')
    _check_tilt(g, max_tilt_deg)
    return g


def slope_to_normal(slope):
    """Unit upward normal (g_x, g_y, 1) / √(1 + |g|²)."""
    g = _array('slope', slope, 2)
    v = np.array([g[0], g[1], 1.0])
    return v / np.linalg.norm(v)


def angles_to_slope(tilt_deg, rotation_deg):
    """g = tan θ · (cos φ, sin φ): the direction expression of ``TriPointBed._tilt_offsets``."""
    tilt, rotation = _scalar('tilt_deg', tilt_deg), _scalar('rotation_deg', rotation_deg)
    if not 0.0 <= tilt < 90.0:
        raise OrientationError('OUT_OF_DOMAIN', tilt_deg=tilt, reason='0 <= tilt < 90')
    rotation = math.radians(rotation % 360.0)
    return math.tan(math.radians(tilt)) * np.array([math.cos(rotation), math.sin(rotation)])


def slope_to_angles(slope):
    """(θ, φ) in degrees with the canonical φ = 0 at θ ≤ 1e-9° (reporting only)."""
    return TriPointBed._orientation_from_normal(slope_to_normal(slope))


def interpolate_slope(g0, g1, u):
    """g(u) = (1 − u) g0 + u g1, u ∈ [0, 1]; endpoints and constant paths exact."""
    a, b = _array('g0', g0, 2), _array('g1', g1, 2)
    u = _scalar('u', u)
    if not 0.0 <= u <= 1.0:
        raise OrientationError('OUT_OF_DOMAIN', u=u, reason='u in [0, 1], no extrapolation')
    if np.array_equal(a, b):
        return a.copy()
    return (1.0 - u) * a + u * b


def interpolate_normal(n0, n1, u, *, max_tilt_deg=None):
    """Unit normal at u on the slope-linear path between two upward normals."""
    g0 = normal_to_slope(n0, max_tilt_deg=max_tilt_deg)
    g1 = normal_to_slope(n1, max_tilt_deg=max_tilt_deg)
    return slope_to_normal(interpolate_slope(g0, g1, u))


def angular_distance(n0, n1):
    """∠(n0, n1) in radians (atan2 form, accurate for nearly equal normals)."""
    a, b = _array('n0', n0, 3), _array('n1', n1, 3)
    if not np.any(a) or not np.any(b):
        raise OrientationError('ZERO_NORMAL')
    return math.atan2(float(np.linalg.norm(np.cross(a, b))), float(np.dot(a, b)))


def angle_from_start(g0, g1, u):
    """α(u) = ∠(n(0), n(u)) in radians along the slope-linear path."""
    g = interpolate_slope(g0, g1, u)
    return angular_distance(np.r_[_array('g0', g0, 2), 1.0], np.r_[g, 1.0])


def angular_speed(g0, g1, u):
    """dα/du = |v × v'| / |v|² (rad per unit u), v = (g(u), 1), v' = (g1 − g0, 0)."""
    g = interpolate_slope(g0, g1, u)
    v = np.r_[g, 1.0]
    dv = np.r_[_array('g1', g1, 2) - _array('g0', g0, 2), 0.0]
    return float(np.linalg.norm(np.cross(v, dv)) / np.dot(v, v))


def machine_orientation_rate(machine, local_point, g0, g1, u, nozzle_z=0.0):
    """dq/du (mm per unit u) of ``apply_local_target`` at fixed p, h along g(u).

    Chain rule with the M14 g-form Jacobian: dq/du = J_g[:, g] · (g1 − g0). The M14
    kernel raises for unreachable states; nothing here infers reachability of the
    path from its end points.
    """
    from . import kinematic_jacobian as kj

    g = interpolate_slope(g0, g1, u)
    tilt, rotation = slope_to_angles(g)
    jac = kj.machine_jacobian(machine, local_point, tilt, rotation, nozzle_z)
    delta = _array('g1', g1, 2) - _array('g0', g0, 2)
    return jac.jacobian_g[:, 3:] @ delta, jac
