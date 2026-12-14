"""KIN-02: kinematic reference states and regression checks (no learning).

The functions here never import the machine package themselves: the caller
passes the ``kinematics`` and ``calibration_sweep`` *modules* of the code
version under test. The same evaluation code therefore runs unchanged on the
reference commit's kinematics and on the working tree's kinematics, each in a
fresh interpreter (see ``scripts/kin02_kinematic_reference.py``).

Two kinds of sample are evaluated, both with nozzle Z = 0 and no virtual Z:

``local``  – a workpiece-local XYZ point + surface normal (cube, sphere, STL,
             mechanical-limit samples). Solved twice: by the batch solver
             ``calibration_sweep._check_positions`` ("fast") and by
             ``MachineSimulator.apply_local_target`` ("detailed").
``state``  – a generated machine state (X, Y, mean actuator height H, tilt,
             azimuth) of the legacy mesh sweep, replayed with the procedure of
             ``fiveaxis_headless.simulate_generated``.

Status codes are kinematic only. ``OK`` never means SAFE: collisions are not
checked here.
"""
from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any, Dict, Optional

import numpy as np

KIN02_RULES = 'KIN-02/1'
STATUS_NAMES = ('OK', 'ACTUATOR_LIMIT', 'WORKSPACE_LIMIT', 'UNREACHABLE', 'TILT_LIMIT',
                'ERROR')
OK, ACTUATOR_LIMIT, WORKSPACE_LIMIT, UNREACHABLE, TILT_LIMIT, ERROR = range(len(STATUS_NAMES))
REJECTED = (ACTUATOR_LIMIT, WORKSPACE_LIMIT, UNREACHABLE, TILT_LIMIT)
# Same tolerances as the code under test.
ACTUATOR_ROUNDOFF_MM = 32 * np.finfo(float).eps * 300.0
ROUNDTRIP_POSITION_TOL_MM = 1e-6
ROUNDTRIP_ANGLE_TOL_DEG = 1e-6
ROUNDTRIP_ACTUATOR_TOL_MM = 1e-6

# Geometry factors that differ between the reference commit and the working
# tree (kinematics.py diff). Values are the constructor parameters.
FACTORS = ('carriages', 'plate_alignment', 'workspace')
FACTOR_VALUES = {
    'carriages': {'old': None,  # default_motor_points(100, (150, 150))
                  'new': ((-8.0, 80.0), (416.0, 80.0), (200.0, 420.0))},
    'plate_alignment': {'old': None, 'new': (200.0, 200.0)},
    'workspace': {'old': 300.0, 'new': 400.0},
}


def factor_spec(**choices) -> Dict[str, str]:
    """``{'carriages': 'old'|'new', ...}``; unspecified factors are 'old'."""
    spec = {name: 'old' for name in FACTORS}
    for name, value in choices.items():
        if name not in FACTORS or value not in ('old', 'new'):
            raise ValueError(f'Ismeretlen tényező: {name}={value}')
        spec[name] = value
    return spec


def all_factor_specs():
    for bits in range(2 ** len(FACTORS)):
        yield factor_spec(**{name: ('new' if bits >> i & 1 else 'old')
                             for i, name in enumerate(FACTORS)})


def spec_label(spec: Optional[Dict[str, str]]) -> str:
    if spec is None:
        return 'default'
    return ''.join('N' if spec[name] == 'new' else 'o' for name in FACTORS)


def build_machine(kinematics, spec: Optional[Dict[str, str]] = None):
    """Default machine of the module, or a parametrized one (new code only)."""
    if spec is None:
        return kinematics.MachineSimulator()
    carriages = FACTOR_VALUES['carriages'][spec['carriages']]
    alignment = FACTOR_VALUES['plate_alignment'][spec['plate_alignment']]
    size = FACTOR_VALUES['workspace'][spec['workspace']]
    kwargs = dict(points=carriages, platform_width=size, platform_depth=size)
    if alignment is not None:
        kwargs['level_plate_center_xy'] = alignment
    bed = kinematics.TriPointBed(**kwargs)
    return kinematics.MachineSimulator(bed=bed, workspace_x=(0.0, size),
                                       workspace_y=(0.0, size))


def geometry_descriptor(machine) -> Dict[str, Any]:
    """Everything kinematic that defines a configuration (JSON-safe)."""
    bed = machine.bed
    geometry = bed.mechanical_geometry
    return {
        'carriage_xy_mm': np.asarray(bed.points, dtype=float).round(9).tolist(),
        'level_plate_center_xy': (None if getattr(bed, 'level_plate_center_xy', None) is None
                                  else [float(v) for v in bed.level_plate_center_xy]),
        'workspace_x_mm': [float(v) for v in machine.workspace_x],
        'workspace_y_mm': [float(v) for v in machine.workspace_y],
        'actuator_limits_mm': [float(v) for v in bed.actuator_limits],
        'max_tilt_deg': float(bed.max_tilt),
        'platform_mm': [float(bed.platform_width), float(bed.platform_depth)],
        'rail_angles_deg': [float(v) for v in geometry.rail_angles_deg],
        'attachment_radii_mm': [float(v) for v in geometry.platform_attachment_radii_mm],
        'mechanics_validated': bool(geometry.validated),
        'require_validated_mechanics': bool(bed.require_validated_mechanics),
        **({'plate_top_above_joints_mm': float(bed.plate_top_above_joints_mm)}
           if getattr(bed, 'plate_top_above_joints_mm', 0.0) else {}),
    }


def classify_message(message: str) -> int:
    if 'kívül esik' in message or 'aktuátorok tartományában' in message:
        return ACTUATOR_LIMIT
    if 'munkatéren kívül' in message:
        return WORKSPACE_LIMIT
    return UNREACHABLE


def normals_from_angles(tilt_deg, azimuth_deg) -> np.ndarray:
    """Same convention as ``TriPointBed._orientation_from_normal``."""
    t, a = np.radians(np.asarray(tilt_deg, float)), np.radians(np.asarray(azimuth_deg, float))
    return np.column_stack((np.sin(t) * np.cos(a), np.sin(t) * np.sin(a), np.cos(t)))


def _plate_pose(bed, offsets):
    radial_center, radial_basis, _ = bed._solve_radial_pose(offsets)
    plate = getattr(bed, '_plate_pose', None)
    if plate is None:  # reference commit: the plate is the radial frame
        return radial_center, radial_basis
    return plate(radial_center, radial_basis)


def _angle_deg(a, b) -> float:
    return math.degrees(math.atan2(np.linalg.norm(np.cross(a, b)), float(np.dot(a, b))))


def _roundtrip(machine, motors):
    """FK(motors) → IK(center_z, tilt, rotation) → actuators; max |Δ|."""
    bed = machine.bed
    state = bed.forward_kinematics(motors)
    back = bed.inverse_kinematics(state.center_z, state.tilt_deg, state.rotation_deg)
    return float(np.max(np.abs(np.asarray(back.actuators) - motors)))


def _empty(n):
    nan3 = np.full((n, 3), np.nan)
    return {
        'status': np.full(n, ERROR, dtype=np.uint8),
        'candidate_motors': nan3.copy(),   # actuators the target needs (even if rejected)
        'motors': nan3.copy(),             # actuators actually applied (OK only)
        'head': nan3.copy(),
        'position_error_mm': np.full(n, np.nan),
        'orientation_error_deg': np.full(n, np.nan),
        'ik_roundtrip_mm': np.full(n, np.nan),
        'actual_tilt_deg': np.full(n, np.nan),
        'actual_azimuth_deg': np.full(n, np.nan),
        'normal_flipped': np.zeros(n, dtype=bool),
        'message': np.array([''] * n, dtype=object),
    }


def evaluate_local_detailed(machine, local, normals) -> Dict[str, np.ndarray]:
    """``apply_local_target`` per sample + FK/IK round trip of every OK state."""
    local = np.asarray(local, float)
    normals = np.asarray(normals, float)
    out = _empty(len(local))
    bed = machine.bed
    for i, (point, normal) in enumerate(zip(local, normals)):
        flipped = normal[2] < 0.0
        out['normal_flipped'][i] = flipped
        upward = -normal if flipped else normal
        try:  # what the target would need, independent of the verdict
            tilt, rotation = bed._orientation_from_normal(upward)
            offsets = bed._tilt_offsets(tilt, rotation)
            center, basis = _plate_pose(bed, offsets)
            out['candidate_motors'][i] = offsets + (center + basis @ point)[2]
        except (ValueError, FloatingPointError):
            pass
        try:
            result = machine.apply_local_target(point, normal, nozzle_z=0.0)
        except (ValueError, FloatingPointError) as exc:
            out['status'][i] = classify_message(str(exc))
            out['message'][i] = str(exc)[:300]
            continue
        except Exception as exc:  # recorded, never hidden
            out['message'][i] = f'{type(exc).__name__}: {exc}'[:300]
            continue
        motors = np.asarray(result['motors'], float)
        head = machine.nozzle_position()
        transform = machine.build_plate_transform()
        out['status'][i] = OK
        out['motors'][i] = motors
        out['head'][i] = head
        out['position_error_mm'][i] = float(np.linalg.norm(transform.world_to_local(head) - point))
        out['orientation_error_deg'][i] = _angle_deg(np.asarray(transform.z_axis, float), upward)
        out['actual_tilt_deg'][i] = float(transform.tilt_deg)
        out['actual_azimuth_deg'][i] = float(transform.rotation_deg)
        try:
            out['ik_roundtrip_mm'][i] = _roundtrip(machine, motors)
        except ValueError as exc:
            out['message'][i] = 'IK: ' + str(exc)[:290]
    return out


def evaluate_local_fast(machine, sweep, local, normals) -> Dict[str, np.ndarray]:
    """Batch solver of the calibration sweep, grouped by identical normal."""
    local = np.asarray(local, float)
    normals = np.asarray(normals, float)
    n = len(local)
    status = np.full(n, ERROR, dtype=np.uint8)
    actuators = np.full((n, 3), np.nan)
    groups: Dict[bytes, list] = {}
    for i, normal in enumerate(normals):
        groups.setdefault(normal.tobytes(), []).append(i)
    # calibration_sweep status order: OK, ACTUATOR, WORKSPACE, UNREACHABLE
    remap = np.array([OK, ACTUATOR_LIMIT, WORKSPACE_LIMIT, UNREACHABLE], dtype=np.uint8)
    for key, members in groups.items():
        idx = np.asarray(members)
        nx, ny, nz = np.frombuffer(key, dtype=float)
        orientation, _error = sweep._prepare_orientation(
            machine.bed, SimpleNamespace(nx=nx, ny=ny, nz=nz))
        if orientation is None:
            status[idx] = UNREACHABLE
            continue
        statuses, values, _x, _y = sweep._check_positions(machine, local[idx], orientation)
        status[idx] = remap[statuses]
        actuators[idx] = values
    return {'status': status, 'actuators': actuators}


def evaluate_states(machine, states) -> Dict[str, np.ndarray]:
    """Replay mesh-sweep states (x, y, h, tilt, azimuth) like ``simulate_generated``."""
    states = np.asarray(states, float)
    out = _empty(len(states))
    bed = machine.bed
    max_tilt = float(bed.max_tilt)
    for i, (x, y, h, tilt, azimuth) in enumerate(states):
        try:
            motors = np.asarray(bed._tilt_offsets(tilt, azimuth), float) + h
        except ValueError as exc:
            out['status'][i] = UNREACHABLE
            out['message'][i] = str(exc)[:300]
            continue
        out['candidate_motors'][i] = motors
        valid, reasons = bed.validate_actuators(motors)
        if not valid:
            out['status'][i] = ACTUATOR_LIMIT
            out['message'][i] = '; '.join(reasons)[:300]
            continue
        old_motors = bed.motors.copy()
        old_xy, old_z = (machine.gantry.x, machine.gantry.y), machine.head.z
        try:
            bed.set_actuators(motors)
            machine.set_head_xy(x, y)
            machine.head.z = 0.0
            ok, reasons = machine.validate_state()
            actual_tilt, actual_azimuth = bed.orientation()
            out['actual_tilt_deg'][i] = actual_tilt
            out['actual_azimuth_deg'][i] = actual_azimuth
            out['motors'][i] = bed.motors
            out['head'][i] = machine.nozzle_position()
            requested = normals_from_angles([tilt], [azimuth])[0]
            out['orientation_error_deg'][i] = _angle_deg(bed.normal(), requested)
            try:
                out['ik_roundtrip_mm'][i] = _roundtrip(machine, np.asarray(bed.motors, float))
            except ValueError as exc:
                out['message'][i] = 'IK: ' + str(exc)[:290]
            if not ok:
                out['status'][i] = classify_message('; '.join(reasons))
                out['message'][i] = '; '.join(reasons)[:300]
            elif actual_tilt > max_tilt + 1e-7:
                out['status'][i] = TILT_LIMIT
                out['message'][i] = 'Asztaldőlés meghaladja a maximumot'
            else:
                out['status'][i] = OK
        except (ValueError, FloatingPointError) as exc:
            out['status'][i] = classify_message(str(exc))
            out['message'][i] = str(exc)[:300]
        finally:
            if bed.motors.flags.writeable:
                bed.motors[:] = old_motors
            machine.set_head_xy(*old_xy)
            machine.head.z = old_z
    return out


def actuator_limit_check(status, candidate, limits) -> Dict[str, int]:
    """Every ACTUATOR_LIMIT needs an actuator outside the limits; every OK none."""
    lower, upper = limits
    finite = np.isfinite(candidate).all(axis=1)
    outside = finite & ((candidate < lower - ACTUATOR_ROUNDOFF_MM)
                        | (candidate > upper + ACTUATOR_ROUNDOFF_MM)).any(axis=1)
    return {
        'ok_with_actuator_outside': int(np.sum((status == OK) & outside)),
        'actuator_limit_without_violation': int(np.sum((status == ACTUATOR_LIMIT) & finite
                                                       & ~outside)),
        'actuator_limit_unknown_candidate': int(np.sum((status == ACTUATOR_LIMIT) & ~finite)),
        'outside_but_not_actuator_limit': int(np.sum(outside & (status != ACTUATOR_LIMIT)
                                                     & (status != ERROR))),
    }


def roundtrip_summary(result) -> Dict[str, Any]:
    ok = result['status'] == OK

    def stats(values):
        values = values[ok & np.isfinite(values)]
        return {'n': int(values.size),
                'max': None if not values.size else float(values.max()),
                'p99': None if not values.size else float(np.percentile(values, 99))}
    pos = result['position_error_mm']
    ori = result['orientation_error_deg']
    ik = result['ik_roundtrip_mm']
    return {
        'ok': int(ok.sum()),
        'position_error_mm': stats(pos),
        'orientation_error_deg': stats(ori),
        'ik_roundtrip_mm': stats(ik),
        'ik_missing': int(np.sum(ok & ~np.isfinite(ik))),
        'over_tolerance': int(np.sum(ok & ((np.nan_to_num(pos) > ROUNDTRIP_POSITION_TOL_MM)
                                           | (np.nan_to_num(ori) > ROUNDTRIP_ANGLE_TOL_DEG)
                                           | (np.nan_to_num(ik) > ROUNDTRIP_ACTUATOR_TOL_MM)))),
    }


# --------------------------------------------------------------------------
# Attribution
# --------------------------------------------------------------------------

def is_rejected(status) -> np.ndarray:
    return np.isin(status, REJECTED)


def attribute(old_status, new_status) -> np.ndarray:
    """Per sample: BOTH / NEW_ONLY / OLD_ONLY / NEITHER / ERROR (object array)."""
    old_r, new_r = is_rejected(old_status), is_rejected(new_status)
    error = (np.asarray(old_status) == ERROR) | (np.asarray(new_status) == ERROR)
    out = np.where(old_r & new_r, 'BOTH',
                   np.where(new_r, 'NEW_ONLY', np.where(old_r, 'OLD_ONLY', 'NEITHER')))
    return np.where(error, 'ERROR', out).astype(object)


def factor_causes(pattern_status: Dict[str, np.ndarray]) -> np.ndarray:
    """Which geometry factor flips the kinematic verdict, per sample.

    ``pattern_status`` maps a spec label ('ooo' … 'NNN', factor order
    :data:`FACTORS`) to statuses. A single factor is *the* cause when changing
    only that factor from the old geometry already reproduces the new verdict,
    and changing only that factor back in the new geometry already reproduces
    the old one. Otherwise the cause is an interaction (``+``-joined set of
    factors whose single change flips the verdict) or ``none``.
    """
    old = is_rejected(pattern_status['ooo'])
    new = is_rejected(pattern_status['NNN'])
    causes = np.full(old.shape, 'none', dtype=object)
    changed = old != new
    singles = {}
    for i, name in enumerate(FACTORS):
        forward = ''.join('N' if j == i else 'o' for j in range(len(FACTORS)))
        backward = ''.join('o' if j == i else 'N' for j in range(len(FACTORS)))
        singles[name] = ((is_rejected(pattern_status[forward]) == new)
                         & (is_rejected(pattern_status[backward]) == old))
    labels = {}
    for bits in range(1, 2 ** len(FACTORS)):
        label = ''.join('N' if bits >> j & 1 else 'o' for j in range(len(FACTORS)))
        labels[label] = [name for j, name in enumerate(FACTORS) if bits >> j & 1]
    for k in np.flatnonzero(changed):
        hits = [name for name in FACTORS if singles[name][k]]
        if len(hits) == 1:
            causes[k] = hits[0]
            continue
        # Smallest factor sets that, added to the old geometry, already give
        # the new verdict.
        sufficient = [names for label, names in labels.items()
                      if is_rejected(pattern_status[label])[k] == new[k]]
        size = min(len(names) for names in sufficient)
        causes[k] = 'interaction:' + '|'.join('+'.join(names) for names in sufficient
                                              if len(names) == size)
    return causes
