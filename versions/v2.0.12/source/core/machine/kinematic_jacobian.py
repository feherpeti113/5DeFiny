"""TASK-MATH-14 – analytic differential kinematics of the active FiveAxis model.

Kernel ``TRIPOINT_5AXIS_JACOBIAN_V1``. Standalone: no live code differentiates the
kinematics numerically, so nothing is replaced (integration PLANNED). The only live
derivative code is the CERTIFIED interval forward mode of ``motion_bound``
(GEOM_BOUND_V2); it is reused here, unchanged, and never replaced by these pointwise
Jacobians.

Model (source: ``kinematics.TriPointBed`` / ``MachineSimulator``, both profiles)
------------------------------------------------------------------------------
Machine coordinates q = (X, Y, Z1, Z2, Z3), mm. X, Y: Cartesian head position (the
CoreXY belts A = X + Y, B = X − Y are a fixed linear map, not part of q). Z1..Z3:
DOWN-positive actuator readings in T1..T3 order; carriage joint i is at world
(xᵢ, yᵢ, −Zᵢ) (+Z up in the model frame). The head is vertical; the nozzle height h
(``nozzle_z``) is a fixed parameter.

Plate orientation: the joint plane has gradient −g, i.e. the upward plate normal is
n ∝ (g_x, g_y, 1). Public pose angles (degrees): tilt θ = atan|g|, rotation φ =
down-slope azimuth = atan2(g_y, g_x), so g = tan θ·(cos φ, sin φ). This is the
existing parameterisation of ``TriPointBed._tilt_offsets`` (offsets = D g with
D = carriage XY − their mean, 3 × 2).

Because Σ Dᵢ = 0, every actuator vector splits uniquely as  Z = D g + s·1,  s = mean Z
(a common shift translates the plate vertically, the rays keep their basis). Let
c(g), B(g) be the plate reference point and plate basis (``_plate_pose``) at the
mean-zero actuators D g. ``MachineSimulator.apply_local_target`` (local plate point
p, normal, nozzle h; no snapping, no auto nozzle) is then

    (X, Y) = (c + B p)_xy,      Z = D g + ((c + B p)_z − h)·1,

and ``TriPointBed.inverse_kinematics(center_z, θ, φ)`` is the same map with p = 0,
h = center_z (rows Z only).

Jacobians (all analytic; only ∂c/∂g and ∂B/∂g need the radial-linkage solution)
------------------------------------------------------------------------------
J_g = ∂q/∂(p, g)  (5 × 5; columns p_x, p_y, p_z in mm/mm, g_x, g_y in mm per unit g):

    ∂(X, Y)/∂p = B_xy,         ∂(X, Y)/∂g_j = (∂c/∂g_j + ∂B/∂g_j p)_xy
    ∂Z/∂p = 1 ⊗ B_z,           ∂Z/∂g_j = D_j + 1·(∂c/∂g_j + ∂B/∂g_j p)_z
    ∂q/∂h = (0, 0, −1, −1, −1).

∂c/∂g, ∂B/∂g come from ``motion_bound.radial_pose`` (interval forward-mode duals of
the same construction as ``radial_geometry.solve_radial_pose``) seeded with
∂(joint z)/∂g = −D, then the fixed plate offset / rotation of ``_plate_pose``
(profile constants). Only +, −, ×, ÷ and √ occur, every one rounded outward, so the
enclosure holds for the exact real-number model at the float input; the reported
matrix is the enclosure midpoint and ``enclosure_width`` its largest width.

J_g is never singular: the inverse map is explicit, (p, g) = W(q),

    g = P Z_vec,  P = (DᵀD)⁻¹Dᵀ (constant),  s = mean Z,
    p = Bᵀ((X, Y, h + s) − c(g)),

so J_W = ∂(p, g)/∂q is written down directly (no matrix inversion) and J_W·J_g = I.
The pose form J_pose = J_g·C, C = ∂(p, g)/∂(p, θ, φ) with
∂g/∂θ = sec²θ (cos φ, sin φ)·π/180 and ∂g/∂φ = tan θ (−sin φ, cos φ)·π/180
(per degree). det C ∝ tan θ: at θ = 0 the rotation column vanishes (polar
degeneracy, rank 4), J_pose is POLAR_DEGENERATE and no pose-form inverse is given;
for θ > 0 the inverse uses the closed form ∂θ/∂g = cos²θ (cos φ, sin φ)·180/π,
∂φ/∂g = (−sin φ, cos φ)/tan θ·180/π. A condition number above ``cond_limit`` gives
ILL_CONDITIONED and no inverse. Nothing is inverted numerically.

Domain: finite inputs, 0 ≤ θ < 90°, θ ≤ max tilt when the profile enforces it,
actuators within the profile limits, head XY inside the workspace and on the beam.
Outside → ``JacobianError('UNREACHABLE')``; within the live round-off snap of a limit
→ domain ON_LIMIT_BOUNDARY (the smooth formula is returned, only one-sided motion is
feasible). The radial-linkage pose must exist (else RADIAL_POSE_INVALID) and the
interval value must match the live float FK within 1e-9 mm (else MODEL_MISMATCH).
Finite differences are a diagnostic reference only (tests/evidence), never a fallback.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from types import SimpleNamespace

import numpy as np

from . import motion_bound as _mb
from .kinematics import _ACTUATOR_ROUNDOFF_MM, _WORKSPACE_ROUNDOFF_MM

JACOBIAN_VERSION = 'TRIPOINT_5AXIS_JACOBIAN_V1'
OK = 'OK'
POLAR_DEGENERATE = 'POLAR_DEGENERATE'
ILL_CONDITIONED = 'ILL_CONDITIONED'
INTERIOR = 'INTERIOR'
ON_LIMIT_BOUNDARY = 'ON_LIMIT_BOUNDARY'
POLAR_TILT_EPS_DEG = 1e-9          # same threshold as TriPointBed._orientation_from_normal
DEFAULT_COND_LIMIT = 1e12
MODEL_MATCH_TOL_MM = 1e-9          # = motion_bound.EVAL_MARGIN_MM
DEG = math.pi / 180.0
INPUTS_G = ('p_x', 'p_y', 'p_z', 'g_x', 'g_y')
INPUTS_POSE = ('p_x', 'p_y', 'p_z', 'tilt_deg', 'rotation_deg')
OUTPUTS = ('X', 'Y', 'Z1', 'Z2', 'Z3')
UNITS = {'q': 'mm (X, Y, Z1, Z2, Z3; Z down-positive)', 'p': 'mm (plate frame)',
         'g': 'dimensionless (tan tilt)', 'angles': 'deg',
         'J_g': 'mm/mm (p), mm per unit g (g)', 'J_pose': 'mm/mm (p), mm/deg (angles)'}
PHYSICAL_STATUS = 'NOT_QUALIFIED'
_NO_BOX = SimpleNamespace(center=np.zeros(3), half=np.zeros(3), axes=np.eye(3))


class JacobianError(ValueError):
    """Explicit refusal (invalid input, unsupported model, unreachable state)."""

    def __init__(self, code, **values):
        self.code = code
        self.diagnostics = {'code': code, **values}
        super().__init__(f'{code}: {values}' if values else code)


def _scalar(name, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise JacobianError('INVALID_INPUT', name=name, value=repr(value))
    return float(value)


def _vector(name, value, size):
    try:
        array = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        raise JacobianError('INVALID_INPUT', name=name, value=repr(value)) from None
    if array.shape != (size,) or not np.isfinite(array).all():
        raise JacobianError('INVALID_INPUT', name=name, value=repr(value))
    return array


def _pose_inputs(tilt_deg, rotation_deg):
    tilt, rotation = _scalar('tilt_deg', tilt_deg), _scalar('rotation_deg', rotation_deg)
    if not 0.0 <= tilt < 90.0:
        raise JacobianError('INVALID_INPUT', name='tilt_deg', value=tilt,
                            reason='upward plate needs 0 <= tilt < 90')
    return tilt, rotation


def _mid(iv):
    return (np.asarray(iv.lo) + np.asarray(iv.hi)) / 2.0


def _width(iv):
    return float(np.max(np.asarray(iv.hi) - np.asarray(iv.lo)))


@dataclass(frozen=True)
class PlateFrameDerivative:
    """Plate reference point c, basis B at mean-zero actuators D g, and ∂c/∂g, ∂B/∂g."""
    offsets: np.ndarray            # D g (live float, mm)
    center: np.ndarray             # live float FK (3,)
    basis: np.ndarray              # live float FK (3, 3)
    d_center: np.ndarray           # (3, 2) mm per unit g
    d_basis: np.ndarray            # (3, 3, 2) per unit g
    centered: np.ndarray           # D (3, 2) mm
    pinv: np.ndarray               # P = (DᵀD)⁻¹Dᵀ (2, 3) 1/mm
    enclosure_width: float
    model_mismatch_mm: float


def plate_frame_derivative(bed, tilt_deg, rotation_deg):
    """Plate frame and its g-derivative at the live tilt offsets (see module doc)."""
    tilt, rotation = _pose_inputs(tilt_deg, rotation_deg)
    if getattr(bed, 'require_validated_mechanics', False):
        raise JacobianError('UNSUPPORTED_MODEL', reason='validated mechanics required')
    if bed.enforce_max_tilt and tilt > bed.max_tilt + 1e-9:
        raise JacobianError('UNREACHABLE', reason='tilt limit', tilt_deg=tilt,
                            max_tilt_deg=float(bed.max_tilt))
    try:
        model = _mb.BedModel.from_checker(SimpleNamespace(bed=bed, plate_local=_NO_BOX))
    except _mb.BoundError as exc:
        raise JacobianError('UNSUPPORTED_MODEL', reason=str(exc)) from None
    D = np.asarray(model.centered, dtype=float)
    gram = D.T @ D
    if not np.isfinite(gram).all() or np.linalg.cond(gram) > 1e12:
        raise JacobianError('UNSUPPORTED_MODEL', reason='carriage points (nearly) collinear')
    pinv = np.linalg.solve(gram, D.T)
    offsets = bed._tilt_offsets(tilt, rotation)               # live: tan θ · D (cos φ, sin φ)
    try:
        radial_center, radial_basis, _ = bed._solve_radial_pose(offsets)
    except ValueError as exc:
        raise JacobianError('RADIAL_POSE_INVALID', reason=str(exc)) from None
    center, basis = bed._plate_pose(radial_center, radial_basis)
    Iv, Dv = _mb.Iv, _mb.Dv
    joint_z = [Dv(Iv(np.full(2, -offsets[k])), Iv(-D[k])) for k in range(3)]
    try:
        rc, rb = _mb.radial_pose(model, joint_z)
    except (_mb.BoundError, FloatingPointError, ZeroDivisionError) as exc:
        raise JacobianError('RADIAL_POSE_INVALID', reason=f'dual: {exc}') from None
    off, rot = model.offset, model.rotation
    c = [rc[i] + (rb[i][0] * off[0] + rb[i][1] * off[1] + rb[i][2] * off[2]) for i in range(3)]
    b = [[rb[i][0] * rot[0][j] + rb[i][1] * rot[1][j] + rb[i][2] * rot[2][j]
          for j in range(3)] for i in range(3)]
    values = np.array([_mid(x.v)[0] for x in c] + [_mid(b[i][j].v)[0]
                                                   for i in range(3) for j in range(3)])
    live = np.concatenate((center, basis.ravel()))
    mismatch = float(np.max(np.abs(values - live)))
    if not mismatch <= MODEL_MATCH_TOL_MM:
        raise JacobianError('MODEL_MISMATCH', max_difference=mismatch)
    width = max([_width(x.v) for x in c] + [_width(x.d) for x in c]
                + [_width(b[i][j].d) for i in range(3) for j in range(3)])
    return PlateFrameDerivative(
        offsets=np.asarray(offsets, dtype=float), center=center, basis=basis,
        d_center=np.array([_mid(x.d) for x in c]),
        d_basis=np.array([[_mid(b[i][j].d) for j in range(3)] for i in range(3)]),
        centered=D, pinv=pinv, enclosure_width=width, model_mismatch_mm=mismatch)


def _pose_chain(tilt, rotation):
    """C (2 × 2) = ∂g/∂(θ, φ) per degree, and its inverse (None at θ ≤ eps)."""
    t, f = tilt * DEG, rotation * DEG
    tan_t, cos_f, sin_f = math.tan(t), math.cos(f), math.sin(f)
    sec2 = 1.0 + tan_t * tan_t
    chain = np.array([[sec2 * cos_f, -tan_t * sin_f],
                      [sec2 * sin_f, tan_t * cos_f]]) * DEG
    inverse = None
    if tilt > POLAR_TILT_EPS_DEG:
        cos2 = 1.0 / sec2
        inverse = np.array([[cos2 * cos_f, cos2 * sin_f],
                            [-sin_f / tan_t, cos_f / tan_t]]) / DEG
    return chain, inverse


def _conditioning(matrix):
    values = np.linalg.svd(matrix, compute_uv=False)
    cond = math.inf if values[-1] == 0.0 else float(values[0] / values[-1])
    return values, cond


def _limit(value, lower, upper, roundoff):
    if lower + roundoff < value < upper - roundoff:
        return INTERIOR
    if lower - roundoff <= value <= upper + roundoff:
        return ON_LIMIT_BOUNDARY
    return 'OUTSIDE'


def _domain(bed, machine, q, tilt):
    lower, upper = bed.actuator_limits
    boundary = []
    for name, value in zip(OUTPUTS[2:], q[2:]):
        state = _limit(value, lower, upper, _ACTUATOR_ROUNDOFF_MM)
        if state == 'OUTSIDE':
            raise JacobianError('UNREACHABLE', axis=name, value=float(value),
                                limits=[lower, upper])
        if state == ON_LIMIT_BOUNDARY:
            boundary.append(name)
    if bed.enforce_max_tilt and tilt >= bed.max_tilt - 1e-9:
        boundary.append('tilt')
    if machine is not None:
        for name, value, (low, high) in (('X', q[0], machine.workspace_x),
                                         ('Y', q[1], machine.workspace_y)):
            state = _limit(value, low, high, _WORKSPACE_ROUNDOFF_MM)
            if state == 'OUTSIDE':
                raise JacobianError('UNREACHABLE', axis=name, value=float(value),
                                    limits=[low, high])
            if state == ON_LIMIT_BOUNDARY:
                boundary.append(name)
        beam = machine.beam
        if beam is not None:
            along = q[0] if beam.axis == 'x' else q[1]
            if not beam.head_allowed(along):
                raise JacobianError('UNREACHABLE', axis='beam', value=float(along),
                                    limits=list(beam.head_limits))
    return (ON_LIMIT_BOUNDARY if boundary else INTERIOR), tuple(boundary)


def _tolist(value):
    return None if value is None else np.asarray(value).tolist()


@dataclass(frozen=True)
class MachineJacobian:
    """5-axis Jacobians of ``apply_local_target`` (fixed nozzle h); see module doc."""
    q: np.ndarray
    gradient: np.ndarray
    tilt_deg: float
    rotation_deg: float
    jacobian_g: np.ndarray
    jacobian_pose: np.ndarray
    dq_dnozzle: np.ndarray
    inverse_g: np.ndarray
    inverse_pose: object
    singular_values_g: np.ndarray
    singular_values_pose: np.ndarray
    cond_g: float
    cond_pose: float
    status_g: str
    status_pose: str
    domain: str
    boundary: tuple
    enclosure_width: float
    model_mismatch_mm: float
    version: str = JACOBIAN_VERSION
    units: dict = field(default_factory=lambda: dict(UNITS))

    def to_json(self):
        return {'version': self.version, 'q': _tolist(self.q), 'gradient': _tolist(self.gradient),
                'tilt_deg': self.tilt_deg, 'rotation_deg': self.rotation_deg,
                'inputs_g': list(INPUTS_G), 'inputs_pose': list(INPUTS_POSE),
                'outputs': list(OUTPUTS), 'jacobian_g': _tolist(self.jacobian_g),
                'jacobian_pose': _tolist(self.jacobian_pose),
                'dq_dnozzle': _tolist(self.dq_dnozzle), 'inverse_g': _tolist(self.inverse_g),
                'inverse_pose': _tolist(self.inverse_pose),
                'singular_values_g': _tolist(self.singular_values_g),
                'singular_values_pose': _tolist(self.singular_values_pose),
                'cond_g': self.cond_g, 'cond_pose': self.cond_pose,
                'status_g': self.status_g, 'status_pose': self.status_pose,
                'domain': self.domain, 'boundary': list(self.boundary),
                'enclosure_width': self.enclosure_width,
                'model_mismatch_mm': self.model_mismatch_mm, 'units': dict(self.units),
                'physical_status': PHYSICAL_STATUS}


def _status(cond, cond_limit):
    return OK if cond <= cond_limit else ILL_CONDITIONED


def machine_jacobian(machine, local_point, tilt_deg, rotation_deg, nozzle_z=0.0, *,
                     cond_limit=DEFAULT_COND_LIMIT):
    """Jacobians of q = (X, Y, Z1, Z2, Z3) w.r.t. (p, g) and (p, θ, φ) at one target."""
    p = _vector('local_point', local_point, 3)
    h = _scalar('nozzle_z', nozzle_z)
    cond_limit = _scalar('cond_limit', cond_limit)
    tilt, rotation = _pose_inputs(tilt_deg, rotation_deg)
    frame = plate_frame_derivative(machine.bed, tilt, rotation)
    probe = frame.center + frame.basis @ p
    z = frame.offsets + probe[2] - h                       # apply_local_target order
    q = np.concatenate((probe[:2], z))
    domain, boundary = _domain(machine.bed, machine, q, tilt)
    B, D, P = frame.basis, frame.centered, frame.pinv
    move = frame.d_center + np.einsum('ikj,k->ij', frame.d_basis, p)   # ∂(c + B p)/∂g
    jg = np.zeros((5, 5))
    jg[0, :3], jg[1, :3] = B[0], B[1]
    jg[2:, :3] = B[2]
    jg[0, 3:], jg[1, 3:] = move[0], move[1]
    jg[2:, 3:] = D + move[2]
    # explicit inverse W: g = P Z, s = mean Z, p = Bᵀ((X, Y, h + s) − c(g))
    rel = B @ p                                           # = (X, Y, h + s) − c at the state
    dp_dg = np.stack([frame.d_basis[:, :, j].T @ rel - B.T @ frame.d_center[:, j]
                      for j in range(2)], axis=1)         # (3, 2)
    inv = np.zeros((5, 5))
    inv[:3, 0], inv[:3, 1] = B[0], B[1]
    inv[:3, 2:] = np.outer(B[2], np.full(3, 1.0 / 3.0)) + dp_dg @ P
    inv[3:, 2:] = P
    chain, chain_inverse = _pose_chain(tilt, rotation)
    jp = jg.copy()
    jp[:, 3:] = jg[:, 3:] @ chain
    sv_g, cond_g = _conditioning(jg)
    sv_p, cond_p = _conditioning(jp)
    status_pose = POLAR_DEGENERATE if chain_inverse is None else _status(cond_p, cond_limit)
    inv_pose = None
    if status_pose == OK:
        inv_pose = inv.copy()
        inv_pose[3:] = chain_inverse @ inv[3:]
    return MachineJacobian(
        q=q, gradient=math.tan(tilt * DEG) * np.array([math.cos(rotation * DEG),
                                                       math.sin(rotation * DEG)]),
        tilt_deg=tilt, rotation_deg=rotation, jacobian_g=jg, jacobian_pose=jp,
        dq_dnozzle=np.array([0.0, 0.0, -1.0, -1.0, -1.0]),
        inverse_g=inv if _status(cond_g, cond_limit) == OK else None,
        inverse_pose=inv_pose, singular_values_g=sv_g, singular_values_pose=sv_p,
        cond_g=cond_g, cond_pose=cond_p, status_g=_status(cond_g, cond_limit),
        status_pose=status_pose, domain=domain, boundary=boundary,
        enclosure_width=frame.enclosure_width, model_mismatch_mm=frame.model_mismatch_mm)


@dataclass(frozen=True)
class BedJacobian:
    """3-actuator Jacobians of ``TriPointBed.inverse_kinematics`` (p = 0, h = center_z).

    ``jacobian_g`` = ∂Z/∂(center_z, g_x, g_y); ``jacobian_pose`` = ∂Z/∂(center_z, θ, φ);
    ``forward`` = ∂(ref_x, ref_y, center_z, g_x, g_y)/∂Z (explicit, 5 × 3);
    ``inverse_pose`` = ∂(center_z, θ, φ)/∂Z (None when POLAR_DEGENERATE / ILL_CONDITIONED).
    """
    actuators: np.ndarray
    jacobian_g: np.ndarray
    jacobian_pose: np.ndarray
    forward: np.ndarray
    inverse_pose: object
    cond_g: float
    cond_pose: float
    status_pose: str
    domain: str
    boundary: tuple
    enclosure_width: float
    version: str = JACOBIAN_VERSION

    def to_json(self):
        return {'version': self.version, 'actuators': _tolist(self.actuators),
                'jacobian_g': _tolist(self.jacobian_g),
                'jacobian_pose': _tolist(self.jacobian_pose), 'forward': _tolist(self.forward),
                'inverse_pose': _tolist(self.inverse_pose), 'cond_g': self.cond_g,
                'cond_pose': self.cond_pose, 'status_pose': self.status_pose,
                'domain': self.domain, 'boundary': list(self.boundary),
                'enclosure_width': self.enclosure_width, 'physical_status': PHYSICAL_STATUS}


def bed_jacobian(bed, center_z, tilt_deg, rotation_deg, *, cond_limit=DEFAULT_COND_LIMIT):
    """Jacobians of the bed IK (center_z [mm], θ, φ [deg]) → (Z1, Z2, Z3) [mm]."""
    h = _scalar('center_z', center_z)
    cond_limit = _scalar('cond_limit', cond_limit)
    tilt, rotation = _pose_inputs(tilt_deg, rotation_deg)
    frame = plate_frame_derivative(bed, tilt, rotation)
    z = frame.offsets + (frame.center[2] - h)               # inverse_kinematics: offsets + shift
    domain, boundary = _domain(bed, None, np.r_[np.nan, np.nan, z], tilt)
    D, P = frame.centered, frame.pinv
    jg = np.column_stack((-np.ones(3), D + frame.d_center[2]))
    chain, chain_inverse = _pose_chain(tilt, rotation)
    jp = jg.copy()
    jp[:, 1:] = jg[:, 1:] @ chain
    forward = np.vstack((frame.d_center[:2] @ P,
                         frame.d_center[2] @ P - 1.0 / 3.0,
                         P))
    _, cond_g = _conditioning(jg)
    _, cond_p = _conditioning(jp)
    status_pose = POLAR_DEGENERATE if chain_inverse is None else _status(cond_p, cond_limit)
    inverse_pose = None
    if status_pose == OK:
        inverse_pose = np.vstack((forward[2], chain_inverse @ forward[3:]))
    return BedJacobian(actuators=z, jacobian_g=jg, jacobian_pose=jp, forward=forward,
                       inverse_pose=inverse_pose, cond_g=cond_g, cond_pose=cond_p,
                       status_pose=status_pose, domain=domain, boundary=boundary,
                       enclosure_width=frame.enclosure_width)
