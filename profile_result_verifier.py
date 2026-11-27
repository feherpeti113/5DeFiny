#!/usr/bin/env python3
"""Recompute and verify every row of a headless / sphere result CSV (TASK-02.4.5).

The active release source (``versions/v<VERSION>/source``) is put on the path:

    python /path/to/tests/profile_result_verifier.py MODE CSV PROFILE [--z-min Z]

MODE: ``sphere``, ``generate`` or ``replay``. Prints a JSON report and exits
non-zero if any row is wrong. Checks results, not counts:

* reached rows: Z1–Z3 inside the profile limits; forward kinematics from the
  recorded Z1–Z3 puts the requested plate-local target under the nozzle with
  the requested normal; plate top − joints along the plate normal equals the
  profile's joint offset; a fresh collision check agrees with the status;
* OUT_OF_LIMITS rows: the reported actuator value really is outside the
  profile limits (or, for generated states, the recorded state is invalid);
* TILT_OUT_OF_LIMITS rows: the requested tilt exceeds the profile maximum.
"""
import argparse
import csv
import json
import math
import re
import sys

from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
_SOURCE = _ROOT / 'versions' / ('v' + (_ROOT / 'VERSION').read_text().strip()) / 'source'
sys.path.insert(0, str(_SOURCE))   # the active release, not the root ``core``

from core.machine import machine_profiles as mp
from core.machine.path_point_evaluator import normal_from_angles

TOL_MM = 1e-6
TOL_DEG = 1e-6
LIMIT_RE = re.compile(r'Z(\d)=(-?\d+(?:\.\d+)?) mm kívül esik a (-?\d+(?:\.\d+)?)\.\.'
                      r'(-?\d+(?:\.\d+)?) mm határon')
REACHED = ('VALID', 'COLLISION', 'KINEMATIC_OK', 'STL_TIP_CLEAR_APPROX',
           'STL_TIP_INTERFERENCE_APPROX', 'VALID_NOZZLE_Z_SHIFTED',
           'KINEMATIC_OK_NOZZLE_Z_SHIFTED')


def as_bool(value):
    return str(value) == 'True'


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=('sphere', 'generate', 'replay'))
    parser.add_argument('csv')
    parser.add_argument('profile')
    parser.add_argument('--z-min', type=float, default=None)
    args = parser.parse_args(argv)
    profile = mp.load_active_profile(args.profile)
    low, high = profile.machine.bed.actuator_limits
    if args.z_min is not None:
        low = args.z_min
    offset = float(profile.machine.bed.plate_top_above_joints_mm)
    max_tilt = float(profile.machine.bed.max_tilt)
    errors, counts = [], {'reached': 0, 'out_of_limits': 0, 'tilt': 0, 'collision': 0,
                          'shifted': 0, 'other': 0, 'max_world_dz_deviation_mm': 0.0}

    def fail(row, message):
        errors.append(f"{row.get('index') or row.get('source_line')}: {message}")

    def check_row(row):
        status = row['status']
        if status in REACHED and as_bool(row['kinematic_ok']):
            counts['reached'] += 1
            motors = np.array([float(row[k]) for k in ('z1_mm', 'z2_mm', 'z3_mm')])
            if np.any(motors < low - 1e-9) or np.any(motors > high + 1e-9):
                fail(row, f'Z {motors} a {low}..{high} határon kívül')
            machine = profile.fresh_machine()
            machine.bed.actuator_min = low
            machine.bed.set_actuators(motors)
            if args.mode == 'generate':
                machine.set_head_xy(float(row['x_mm']), float(row['y_mm']))
                machine.head.z = 0.0
            else:
                machine.set_head_xy(float(row['head_x_mm']) if 'head_x_mm' in row
                                    else machine.head.x,
                                    float(row['head_y_mm']) if 'head_y_mm' in row
                                    else machine.head.y)
            state = machine.bed.forward_kinematics()
            # Joint offset along the normal (not a world-Z shift).
            heights = (state.reference_point_world - state.slider_joints_world) @ state.normal
            if not np.allclose(heights, offset, atol=1e-9):
                fail(row, f'csukló→asztalfelület a normális mentén {heights}, nem {offset}')
            joint_plane = state.reference_point_world - offset * state.normal
            counts['max_world_dz_deviation_mm'] = max(
                counts['max_world_dz_deviation_mm'],
                abs(float(state.reference_point_world[2] - joint_plane[2]) - offset))
            if args.mode in ('sphere', 'replay'):
                prefix = 'tip' if args.mode == 'sphere' else 'local'
                target = np.array([float(row[f'{prefix}_{a}_mm']) for a in 'xyz'])
                tilt = float(row['requested_tilt_deg'])
                azimuth = float(row['requested_azimuth_deg'])
                shift = float(row['head_z_mm']) if row.get('head_z_mm') else None
                if args.mode == 'sphere':
                    # The sphere CSV has no head columns: re-solve the target.
                    check = profile.fresh_machine()
                    check.bed.actuator_min = low
                    check.apply_local_target(target, normal_from_angles(tilt, azimuth),
                                             auto_nozzle_z='eltolva' in row['error'])
                    if not np.allclose(check.bed.motors, motors, atol=TOL_MM):
                        fail(row, f'IK {check.bed.motors} ≠ CSV {motors}')
                    machine = check
                    shift = float(check.head.z)
                else:
                    machine.head.z = shift or 0.0
                transform = machine.build_plate_transform()
                local = transform.world_to_local(machine.nozzle_position())
                if np.linalg.norm(local - target) > TOL_MM:
                    fail(row, f'a csúcs lokálisan {local}, a cél {target}')
                requested = normal_from_angles(tilt, azimuth)
                angle = math.degrees(math.acos(min(1.0, float(transform.z_axis @ requested))))
                if angle > 1e-4:
                    fail(row, f'normáliseltérés {angle}°')
                shifted = shift is not None and abs(shift) > 1e-12
                if shifted != status.endswith('_NOZZLE_Z_SHIFTED') and status in (
                        'VALID', 'KINEMATIC_OK', 'VALID_NOZZLE_Z_SHIFTED',
                        'KINEMATIC_OK_NOZZLE_Z_SHIFTED'):
                    fail(row, f'Z-eltolás {shift} jelölése hibás ({status})')
                counts['shifted'] += int(shifted)
            if as_bool(row.get('collision_checked')):
                report = profile.world.check_pose(machine, check_future=False)
                if report.collided != (status == 'COLLISION'):
                    fail(row, f'ütközés újraszámolva {report.collided}, állapot {status}')
                counts['collision'] += int(report.collided)
        elif status == 'OUT_OF_LIMITS':
            counts['out_of_limits'] += 1
            found = LIMIT_RE.findall(row['error'])
            if found:
                for axis, value, lo, hi in found:
                    value, lo, hi = float(value), float(lo), float(hi)
                    if (lo, hi) != (low, high):
                        fail(row, f'a hiba határa {lo}..{hi}, a profilé {low}..{high}')
                    # The message is rounded to 3 decimals; judge the full-precision
                    # actuator column when the CSV has it (e.g. -50.00109 → outside).
                    column = row.get(f'z{axis}_mm') if str(axis).isdigit() else None
                    exact = float(column) if column not in (None, '') else value
                    if lo <= exact <= hi if column not in (None, '') else \
                            lo - 1e-3 <= value <= hi + 1e-3:
                        fail(row, f'Z={exact} a határon belül van, mégis elutasítva')
            elif args.mode == 'generate':
                machine = profile.fresh_machine()
                machine.bed.actuator_min = low
                motors = [float(row[k]) for k in ('z1_mm', 'z2_mm', 'z3_mm')]
                valid, _ = machine.bed.validate_actuators(motors)
                if valid:
                    try:
                        machine.bed.set_actuators(motors)
                        machine.set_head_xy(float(row['x_mm']), float(row['y_mm']))
                        ok, _ = machine.validate_state()
                        if ok and machine.bed.orientation()[0] <= max_tilt + 1e-7:
                            fail(row, 'érvényes állapot OUT_OF_LIMITS jelöléssel')
                    except ValueError:
                        pass
            else:
                fail(row, f'OUT_OF_LIMITS ok nélkül: {row["error"][:80]}')
        elif status == 'TILT_OUT_OF_LIMITS':
            counts['tilt'] += 1
            if not float(row['requested_tilt_deg']) > max_tilt:
                fail(row, f'dőlés {row["requested_tilt_deg"]} ≤ {max_tilt}')
        else:
            counts['other'] += 1

    for row in csv.DictReader(open(args.csv, encoding='utf-8')):
        try:
            check_row(row)
        except Exception as exc:          # a row that cannot even be replayed is wrong
            fail(row, f'{type(exc).__name__}: {exc}')
    report = {'profile': args.profile, 'limits': [low, high], 'offset_mm': offset,
              'counts': counts, 'errors': errors[:20], 'error_count': len(errors)}
    print(json.dumps(report, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
