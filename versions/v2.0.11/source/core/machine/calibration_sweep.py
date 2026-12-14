"""Batch fixed-Z kinematic checks for a generated calibration path.

FAST-CUBE-01: the kinematic arrays are unchanged; an optional ``sample_sink``
receives every point × orientation result as a :class:`SweepBatch` (passing
and failing samples alike) so a persistence layer can store them.
"""
from collections import Counter
from dataclasses import dataclass
import math
from typing import Optional, Tuple

import numpy as np


_STATUS_NAMES = ('KINEMATIC_OK', 'ACTUATOR_LIMIT', 'WORKSPACE_LIMIT', 'UNREACHABLE')
_OK, _ACTUATOR_LIMIT, _WORKSPACE_LIMIT, _UNREACHABLE = range(len(_STATUS_NAMES))
STATUS_NAMES = _STATUS_NAMES
BLOCK_POINTS = 8192


@dataclass(frozen=True)
class SweepBatch:
    """All samples of one block of points for one orientation slot.

    Row ``i`` is target ``sample_index[i]`` of ``path.targets``. Arrays that
    the sweep did not compute (the orientation itself failed) are ``None``.
    ``head_xyz`` is the fixed nozzle position (snapped XY, Z = 0) that
    ``apply_local_target`` would command; ``actuators`` are the exact Z1/Z2/Z3
    heights used for the limit decision.
    """
    layer: int
    slot: int
    requested_tilt_deg: float
    requested_azimuth_deg: float
    normal: Tuple[float, float, float]
    point_index: np.ndarray        # (n,) index into the path's positions
    sample_index: np.ndarray       # (n,) index into path.targets
    positions: np.ndarray          # (n, 3) local XYZ
    status: np.ndarray             # (n,) uint8 index into STATUS_NAMES
    actuators: Optional[np.ndarray]
    head_xyz: Optional[np.ndarray]
    outside_x: Optional[np.ndarray]
    outside_y: Optional[np.ndarray]
    actual_tilt_deg: Optional[float]
    actual_azimuth_deg: Optional[float]
    orientation_error: Optional[str]
    actuator_limits: Tuple[float, float]
    workspace_x: Tuple[float, float]
    workspace_y: Tuple[float, float]

    def __len__(self):
        return len(self.status)


class SweepCancelled(Exception):
    """Raised inside the sweep when ``should_stop`` asks to stop."""


def _prepare_orientation(bed, target):
    normal = (target.nx, target.ny, target.nz)
    tilt, azimuth = bed._orientation_from_normal(normal)
    return prepare_orientation(bed, tilt, azimuth)


def prepare_orientation(bed, tilt, azimuth):
    """Prepare the fixed-nozzle transform and relative joint heights once."""
    try:
        offsets = bed._tilt_offsets(tilt, azimuth)
        radial_center, radial_basis, _ = bed._solve_radial_pose(offsets)
        center, basis = bed._plate_pose(radial_center, radial_basis)
    except (ValueError, FloatingPointError) as exc:
        return None, str(exc)
    return (offsets, center, basis), None


def _actual_orientation(bed, orientation):
    """Tilt/azimuth of the solved plate normal (what the bed would reach)."""
    if orientation is None:
        return None, None
    _, _, basis = orientation
    normal = np.asarray(basis, dtype=float)[:, 2]
    if not np.isfinite(normal).all():
        return None, None
    tilt, azimuth = bed._orientation_from_normal(normal)
    return float(tilt), float(azimuth)


def _check_positions_xy(machine, positions, orientation):
    """:func:`_check_positions` plus the snapped head XY used for the check."""
    offsets, center, basis = orientation
    lower, upper = machine.bed.actuator_limits
    xmin, xmax = machine.workspace_x
    ymin, ymax = machine.workspace_y
    world = positions @ basis.T + center
    # Shifting all three carriages equally changes only the assembly's Z.
    # This is the same shift used by apply_local_target() for a fixed nozzle.
    actuators = world[:, 2, None] + offsets
    # Use the scalar transform at limit boundaries, where a different order
    # of floating-point operations could change the inclusive comparison.
    tolerance = 1e-9  # mm
    near_limit = (
        (np.abs(actuators - lower) <= tolerance).any(axis=1)
        | (np.abs(actuators - upper) <= tolerance).any(axis=1)
        | (np.abs(world[:, 0] - xmin) <= tolerance)
        | (np.abs(world[:, 0] - xmax) <= tolerance)
        | (np.abs(world[:, 1] - ymin) <= tolerance)
        | (np.abs(world[:, 1] - ymax) <= tolerance)
    )
    for index in np.flatnonzero(near_limit):
        world[index] = center + basis @ positions[index]
        actuators[index] = world[index, 2] + offsets
    return check_travel_and_workspace(machine, world, actuators)


def check_travel_and_workspace(machine, world, actuators):
    """Check fixed-nozzle targets whose transforms have already been solved."""
    bed = machine.bed
    lower, upper = bed.actuator_limits
    xmin, xmax = machine.workspace_x
    ymin, ymax = machine.workspace_y
    actuators = bed._snap_actuator_roundoff(actuators)
    actuator_limit = ((actuators < lower) | (actuators > upper)).any(axis=1)
    xy = machine._snap_workspace_roundoff(world[:, :2])
    outside_x = (xy[:, 0] < xmin) | (xy[:, 0] > xmax)
    outside_y = (xy[:, 1] < ymin) | (xy[:, 1] > ymax)
    statuses = np.full(len(world), _OK, dtype=np.uint8)
    statuses[outside_x | outside_y] = _WORKSPACE_LIMIT
    if bed.require_validated_mechanics:
        statuses[:] = _UNREACHABLE
    statuses[actuator_limit] = _ACTUATOR_LIMIT
    return statuses, actuators, outside_x, outside_y, xy


def _check_positions(machine, positions, orientation):
    """(statuses, actuators, outside_x, outside_y); KIN-02 also calls this."""
    return _check_positions_xy(machine, positions, orientation)[:4]


def run_calibration_sweep(path, machine, *, progress=None, sample_sink=None,
                          should_stop=None):
    """Check all targets from generate_calibration_path without moving machine.

    Reuse the radial solve once per orientation and evaluate the common height
    offset and workspace in arrays. Results cover fixed-nozzle kinematics.

    ``sample_sink(batch)`` (optional) receives every sample exactly once as a
    :class:`SweepBatch`. ``should_stop()`` (optional) is polled before each
    block of points; a stop ends the sweep with ``completed = False``.
    """
    lower, upper = machine.bed.actuator_limits
    if lower > upper:
        raise ValueError('Üres Z-aktuátortartomány a beállított határokkal.')
    total = len(path.targets)
    orientations = [_prepare_orientation(machine.bed, path.targets[index])
                    for index in range(path.samples_per_point)]
    actual = [_actual_orientation(machine.bed, orientation)
              for orientation, _ in orientations] if sample_sink is not None else None
    cancelled = False
    counts = Counter()
    failed_layers = []
    first_failure = None
    processed = 0
    for layer, segment in enumerate(path.segments):
        positions = np.asarray([(point.x, point.y, point.z) for point in segment.points])
        layer_failures = 0
        for start in range(0, len(positions), BLOCK_POINTS):
            if should_stop is not None and should_stop():
                cancelled = True
                break
            batch = positions[start:start + BLOCK_POINTS]
            for slot, (orientation, error) in enumerate(orientations):
                if orientation is None:
                    counts['UNREACHABLE'] += len(batch)
                    failure_count = len(batch)
                    first = 0
                    status = 'UNREACHABLE'
                    if sample_sink is not None:
                        sample_sink(_sweep_batch(
                            path, machine, layer, slot, processed, start, batch,
                            np.full(len(batch), _UNREACHABLE, dtype=np.uint8),
                            None, None, None, None, (None, None), error))
                else:
                    statuses, actuators, outside_x, outside_y, head_xy = _check_positions_xy(
                        machine, batch, orientation)
                    if sample_sink is not None:
                        sample_sink(_sweep_batch(
                            path, machine, layer, slot, processed, start, batch, statuses,
                            actuators, head_xy, outside_x, outside_y, actual[slot], None))
                    frequencies = np.bincount(statuses, minlength=len(_STATUS_NAMES))
                    counts.update({name: int(number) for name, number in
                                   zip(_STATUS_NAMES, frequencies) if number})
                    failure_count = len(batch) - int(frequencies[_OK])
                    if not failure_count:
                        continue
                    first = int(np.flatnonzero(statuses)[0])
                    status = _STATUS_NAMES[statuses[first]]
                layer_failures += failure_count
                index = processed + (start + first) * path.samples_per_point + slot
                if first_failure is not None and index >= first_failure['index']:
                    continue
                if status == 'ACTUATOR_LIMIT':
                    _, messages = machine.bed.validate_actuators(actuators[first])
                    error = '; '.join(messages)
                elif status == 'WORKSPACE_LIMIT':
                    axes = ' és '.join(axis for axis, outside in
                                       (('X', outside_x[first]), ('Y', outside_y[first]))
                                       if outside)
                    error = f'A fúvóka {axes} pozíciója munkatéren kívül van'
                elif error is None:
                    error = 'A fizikai szerelési méretek még nincsenek validálva.'
                tilt, azimuth = path.orientations[slot]
                first_failure = {
                    'index': index, 'layer': layer, 'local_position': batch[first].tolist(),
                    'requested_tilt': tilt, 'requested_azimuth': azimuth,
                    'status': status, 'error': error,
                }
        if cancelled:
            # Count only the blocks that were actually evaluated.
            processed += start * path.samples_per_point
            if layer_failures:
                failed_layers.append({'layer': layer, 'failure_count': layer_failures})
            break
        if layer_failures:
            failed_layers.append({'layer': layer, 'failure_count': layer_failures})
        processed += len(positions) * path.samples_per_point
        if progress is not None:
            progress(processed, total)
    return {
        'total_points': total, 'processed_points': processed,
        'kinematic_ok': counts['KINEMATIC_OK'],
        'failure_count': processed - counts['KINEMATIC_OK'],
        'status_counts': dict(counts), 'first_failure': first_failure,
        'failed_layers': failed_layers,
        'completed': not cancelled and processed == total, 'cancelled': cancelled,
    }


def _sweep_batch(path, machine, layer, slot, layer_base, start, positions, statuses,
                 actuators, head_xy, outside_x, outside_y, actual, error):
    spp = path.samples_per_point
    first_point = layer_base // spp + start
    point_index = np.arange(first_point, first_point + len(positions), dtype=np.int64)
    head = None
    if head_xy is not None:
        # apply_local_target() keeps the nozzle at Z = 0 (fixed head height).
        head = np.column_stack((head_xy, np.zeros(len(head_xy))))
    tilt, azimuth = path.orientations[slot]
    t, a = math.radians(tilt), math.radians(azimuth)
    normal = (math.sin(t) * math.cos(a), math.sin(t) * math.sin(a), math.cos(t))
    return SweepBatch(
        layer=layer, slot=slot, requested_tilt_deg=float(tilt),
        requested_azimuth_deg=float(azimuth), normal=normal,
        point_index=point_index, sample_index=point_index * spp + slot,
        positions=positions, status=statuses, actuators=actuators, head_xyz=head,
        outside_x=outside_x, outside_y=outside_y,
        actual_tilt_deg=actual[0], actual_azimuth_deg=actual[1],
        orientation_error=error,
        actuator_limits=tuple(float(v) for v in machine.bed.actuator_limits),
        workspace_x=tuple(float(v) for v in machine.workspace_x),
        workspace_y=tuple(float(v) for v in machine.workspace_y))
