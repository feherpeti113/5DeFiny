"""Spiral sweep of the printable space that maps reachability and collisions.

For every local XY point (1 mm grid, spiral order from the centre outward)
the bed is swept over tilt and azimuth. Each sample is solved with the same
``apply_local_target`` path the simulator uses, then checked for collisions.
"""
import math
from dataclasses import dataclass

import numpy as np

from core.machine import CollisionWorld, MachineSimulator


@dataclass(frozen=True)
class MapConfig:
    half_extent_mm: float = 5.0      # local footprint is -5..+5 mm, as in the manual runs
    xy_step_mm: float = 1.0
    local_z_mm: float = 1.0
    tilt_step_deg: float = 1.0
    max_tilt_deg: float = 45.0
    azimuth_step_deg: float = 22.5


def spiral_points(half_extent, step):
    """XY grid points ordered as rings from the centre outward."""
    count = int(round(2 * half_extent / step)) + 1
    values = np.linspace(-half_extent, half_extent, count)
    points = [(float(x), float(y)) for x in values for y in values]
    points.sort(key=lambda p: (max(abs(p[0]), abs(p[1])),
                               math.atan2(p[1], p[0]) % (2 * math.pi)))
    return points


def sweep(config=MapConfig(), progress=None, world=None):
    """Yield one result dict per sample, in spiral order."""
    machine = MachineSimulator()
    world = world if world is not None else CollisionWorld()
    tilts = np.arange(0.0, config.max_tilt_deg + 1e-9, config.tilt_step_deg)
    azimuths = np.arange(0.0, 360.0, config.azimuth_step_deg)
    points = spiral_points(config.half_extent_mm, config.xy_step_mm)
    total = len(points) * len(tilts) * len(azimuths)
    done = 0
    for x, y in points:
        for tilt in tilts:
            for azimuth in azimuths:
                # Zero tilt has no azimuth; sample it once.
                if tilt == 0.0 and azimuth != 0.0:
                    continue
                normal = np.array([math.sin(math.radians(tilt)) * math.cos(math.radians(azimuth)),
                                   math.sin(math.radians(tilt)) * math.sin(math.radians(azimuth)),
                                   math.cos(math.radians(tilt))])
                row = {'x': x, 'y': y, 'tilt': float(tilt), 'azimuth': float(azimuth),
                       'status': 'ok', 'error': '', 'min_distance_mm': '',
                       'z1': '', 'z2': '', 'z3': ''}
                try:
                    machine.apply_local_target(np.array([x, y, config.local_z_mm]),
                                               normal, nozzle_z=0.0, auto_nozzle_z=False)
                    report = world.check_pose(machine)
                    row['z1'], row['z2'], row['z3'] = [float(v) for v in machine.bed.motors]
                    if report.collided:
                        row['status'] = 'collision'
                        row['error'] = ', '.join(c.kind for c in report.contacts)
                    if report.minimum_distance_mm is not None:
                        row['min_distance_mm'] = float(report.minimum_distance_mm)
                except ValueError as exc:
                    text = str(exc)
                    row['status'] = 'actuator' if 'Z' in text and 'határon' in text else 'unreachable'
                    row['error'] = text
                done += 1
                if progress and done % 2000 == 0:
                    progress(done, total)
                yield row
