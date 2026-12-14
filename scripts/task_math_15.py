"""TASK-MATH-15 – Continuous orientation interpolation: scoped evidence.

Command (writes ``headless_results/task_math_15/evidence.json``):

  evidence   G0 config-v1.2 Z-datum trace (+7 mm joint limit vs −13 mm plate-top datum,
             20 mm joint-to-top offset) with numeric FK checks, orientation-interpolation
             consumers in the active source, analytic cases against independent
             references (trace on the great circle, tilt law, wrap, through-level,
             angular-speed law vs SLERP / nlerp / polar POSE_LINEAR), executed
             JOINT_LINEAR orientation = slope-linear (both profiles), M14 chain-rule
             rate vs central differences, fail-closed codes, determinism and an
             active-caller audit. Active source only; no timing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_15'
ACTIVE = ROOT / 'versions' / (
    'v' + (ROOT / 'VERSION').read_text(encoding='utf-8').strip()) / 'source'

TASK_ID = 'TASK-MATH-15'
TASK_TITLE = 'Folytonos orientációinterpoláció'
TASK_STATUS = 'Kész (G0–G3, scoped; önálló kernel, bekötés PLANNED)'
PREREQUISITES = tuple(f'TASK-MATH-{number:02d}' for number in range(1, 15)) + ('TASK-MATH-11B',)
US = tuple(k / 8 for k in range(9))


def _setup():
    sys.path.insert(0, str(ACTIVE))
    import numpy as np
    from core.machine import machine_profiles as mp
    from core.machine import orientation_interpolation as oi
    return np, mp, oi


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def find(path, pattern):
    """1-based line numbers of a regex in an active source file."""
    lines = (ACTIVE / path).read_text(encoding='utf-8').splitlines()
    return [i + 1 for i, line in enumerate(lines) if re.search(pattern, line)]


def evidence():
    np, mp, oi = _setup()
    data = {'task': TASK_ID, 'kernel': oi.ORIENTATION_VERSION, 'python': sys.version.split()[0],
            'numpy': np.__version__, 'units': oi.UNITS}

    # --- G0: Z datum of config-v1.2 -------------------------------------------------------------
    profile = mp.load_active_profile(mp.CONFIG_V1_2)
    cfg = profile.config.data
    bed = profile.machine.bed
    rows = []
    for z in (7.0, 20.0, 50.0):
        state = bed.forward_kinematics([z, z, z])
        top_model = float(state.reference_point_world[2])
        joints_world = profile.model_to_world(state.slider_joints_world)[:, 2]
        rows.append({'actuator_mm': z, 'plate_top_center_model_z_mm': top_model,
                     'plate_top_center_world_z_mm': float(profile.model_to_world(
                         state.reference_point_world)[2]),
                     'joint_world_z_mm': joints_world.tolist(),
                     'joint_minus_plate_top_world_mm': float(joints_world[0] - profile.model_to_world(
                         state.reference_point_world)[2])})
    tilted = bed.inverse_kinematics(-120.0, 20.0, 30.0)         # reachable: Z within 7..300
    data['g0_z_datum'] = {
        'config_fields': {
            'z_actuators.limits_mm': cfg['z_actuators']['limits_mm'],
            'z_actuators.z_reference': cfg['z_actuators']['z_reference'],
            'z_actuators.limits_mm_source': cfg['z_actuators']['limits_mm_source'],
            'bed.plate_top_above_ball_joint_center_mm': cfg['bed']['plate_top_above_ball_joint_center_mm'],
            'bed.top_face_world_z_mm_at_home': cfg['bed']['top_face_world_z_mm_at_home'],
            'head.nozzle_tip_world_z_mm': cfg['head']['nozzle_tip_world_z_mm'],
            'coordinate_convention': cfg.get('coordinate_convention')},
        'equations': [
            'world (config, +Z down, tip = 0) <-> model (+Z up): w_z = tip_w - m_z '
            '(MachineProfile.model_to_world, machine_config.world_z_to_internal)',
            'carriage joint model z = -Z_i (TriPointBed.carriage_joints) => joint world z = Z_i '
            '(z_reference = ball_joint_center)',
            'plate top = joint plane + 20 mm along the plate normal (TriPointBed._plate_pose, '
            '_level_plate_alignment offset includes plate_top_above_joints_mm)',
            'level plate: top world z = Z - 20; highest level plate top -13 mm (13 mm above tip) '
            '=> Z_min = -13 + 20 = +7 mm'],
        'source_lines': {
            'machine_profiles.py model_to_world': find('core/machine/machine_profiles.py',
                                                       r'def model_to_world'),
            'machine_config.py world_z_to_internal': find('core/machine/machine_config.py',
                                                          r'def world_z_to_internal'),
            'kinematics.py carriage_joints': find('core/machine/kinematics.py', r'def carriage_joints'),
            'kinematics.py _plate_pose': find('core/machine/kinematics.py', r'def _plate_pose'),
            'machine_profiles.py build_machine plate_top': find(
                'core/machine/machine_profiles.py', r'plate_top_above_ball_joint_center_mm')},
        'level_fk_checks': rows,
        'tilted_check_20deg': {
            'plate_top_center_minus_joint_plane_along_normal_mm': float(
                np.dot(tilted.reference_point_world - tilted.platform_joints_world.mean(axis=0),
                       tilted.normal))},
        'status': 'CONSISTENT' if abs(rows[0]['plate_top_center_world_z_mm'] + 13.0) < 1e-9
        and abs(rows[1]['plate_top_center_world_z_mm']) < 1e-9 else 'INCONSISTENT'}

    # --- G0: interpolation consumers -----------------------------------------------------------
    data['g0_consumers'] = {
        'slicer._densify_segments (live default)': {
            'law': 'nlerp of path normals between points (same great-circle trace, own speed law)',
            'lines': find('core/slicer.py', r'normal = first_normal \+')},
        'motion_5d JOINT_LINEAR_5D (executed, primary)': {
            'law': 'Z linear => g = P Z linear => slope-linear orientation (this kernel)',
            'lines': find('core/machine/motion_5d.py', r'affine joint-plane gradient')},
        'motion_5d POSE_LINEAR_5D (comparison)': {
            'law': 'polar: azimuth shorter arc + tilt linear; zero-tilt end takes other azimuth; '
                   '±180° → POSE_AMBIGUOUS', 'lines': find('core/machine/motion_5d.py', r'POSE_AMBIGUOUS')},
        'motion_transition POSE_LINEAR (comparison)': {
            'law': 'polar: da = (a1 - a0 + 180) % 360 - 180, tilt linear',
            'lines': find('core/machine/motion_transition.py', r'da = \(a1 - a0')},
        'toolpath_follower._check_motion (TASK-03)': {
            'law': 'polar linear with azimuth wrap', 'lines': find('core/machine/toolpath_follower.py',
                                                                    r'Handle azimuth wrap')},
        'path_point_evaluator.angles_from_normal': {
            'law': 'canonical reporting: azimuth 0 at tilt <= 1e-9 deg; n_z < 0 → SURFACE_INACCESSIBLE',
            'lines': find('core/machine/path_point_evaluator.py', r'def angles_from_normal')}}

    # --- G2: analytic cases --------------------------------------------------------------------
    def polar_normal(t, a):
        t, a = math.radians(t), math.radians(a)
        return np.array([math.sin(t) * math.cos(a), math.sin(t) * math.sin(a), math.cos(t)])

    def ref_angle(a, b):
        a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
        return math.acos(max(-1.0, min(1.0, float(np.dot(a, b)))))

    def polar_linear(t0, a0, t1, a1, u):                       # motion_transition POSE_LINEAR
        da = (a1 - a0 + 180.0) % 360.0 - 180.0
        return polar_normal(t0 + u * (t1 - t0), (a0 + u * da) % 360.0)

    cases = {'identical': ((17.0, 123.0), (17.0, 123.0)),
             'level_to_tilted_25': ((0.0, 0.0), (25.0, 140.0)),
             'opposing_azimuths_10': ((10.0, 0.0), (10.0, 180.0)),
             'wrap_359_to_1_at_20': ((20.0, 359.0), (20.0, 1.0)),
             'near_zero_1e-12_to_10': ((1e-12, 77.0), (10.0, 300.0)),
             'orthogonal_azimuths_40': ((40.0, 0.0), (40.0, 90.0)),
             'near_coincident': ((30.0, 10.0), (30.0 + 1e-10, 10.0 + 1e-10)),
             'mixed_30_to_12': ((30.0, 10.0), (12.0, 250.0))}
    analytic = {}
    for name, ((t0, a0), (t1, a1)) in cases.items():
        n0, n1 = polar_normal(t0, a0), polar_normal(t1, a1)
        g0, g1 = oi.normal_to_slope(n0), oi.normal_to_slope(n1)
        plane = np.cross(n0, n1)
        omega = ref_angle(n0, n1)
        path = [oi.slope_to_normal(oi.interpolate_slope(g0, g1, u)) for u in US]
        alphas = [oi.angle_from_start(g0, g1, u) for u in US]
        tilts = [oi.slope_to_angles(oi.interpolate_slope(g0, g1, u))[0] for u in US]
        plane_norm = float(np.linalg.norm(plane))
        row = {'endpoints_deg': [[t0, a0], [t1, a1]], 'omega_rad_reference': omega,
               'omega_rad_kernel': oi.angle_from_start(g0, g1, 1.0),
               'endpoint_exact': bool(np.array_equal(oi.interpolate_slope(g0, g1, 0.0), g0)
                                      and np.array_equal(oi.interpolate_slope(g0, g1, 1.0), g1)),
               'max_unit_norm_error': max(abs(float(np.linalg.norm(n)) - 1.0) for n in path),
               'max_off_great_circle': (max(abs(float(np.dot(n, plane))) / plane_norm for n in path)
                                        if plane_norm > 1e-9 else None),   # plane undefined
               'alpha_monotone': alphas == sorted(alphas),
               'max_tilt_deg': max(tilts), 'end_tilt_bound_deg': max(t0, t1),
               'min_tilt_deg': min(tilts)}
        if omega > 1e-6:
            row['speed_law_at_u'] = {
                f'{u:g}': {'slope_linear_rad': oi.angle_from_start(g0, g1, u),
                           'slerp_rad': u * omega,
                           'nlerp_rad': ref_angle(n0, (1 - u) * n0 + u * n1)}
                for u in (0.25, 0.5, 0.75)}
            if plane_norm > 1e-9 and min(t0, t1) > 1e-9:
                row['polar_pose_linear_max_off_great_circle'] = max(
                    abs(float(np.dot(polar_linear(t0, a0, t1, a1, u), plane))) / plane_norm
                    for u in US)
        if name == 'near_coincident':                              # small-angle reference
            row['omega_rad_small_angle_reference'] = math.radians(1e-10) * math.hypot(
                1.0, math.sin(math.radians(30.0)))
        analytic[name] = row
    theta = 10.0
    g0, g1 = oi.angles_to_slope(theta, 0.0), oi.angles_to_slope(theta, 180.0)
    analytic['opposing_azimuths_10']['tilt_law_max_error_deg'] = max(
        abs(oi.slope_to_angles(oi.interpolate_slope(g0, g1, u))[0]
            - math.degrees(math.atan(abs(1 - 2 * u) * math.tan(math.radians(theta))))) for u in US)
    analytic['opposing_azimuths_10']['midpoint_slope_norm'] = float(np.linalg.norm(
        oi.interpolate_slope(g0, g1, 0.5)))
    analytic['opposing_azimuths_10']['exact_tie_midpoint'] = oi.interpolate_slope(g0, -g0, 0.5).tolist()
    analytic['wrap_359_to_1_at_20']['max_azimuth_offset_from_0_deg'] = max(
        min(a, 360.0 - a) for a in (oi.slope_to_angles(oi.interpolate_slope(
            oi.angles_to_slope(20.0, 359.0), oi.angles_to_slope(20.0, 1.0), u))[1] for u in US))
    data['analytic'] = analytic

    # --- G2: machine (both profiles) -----------------------------------------------------------
    machine_rows = []
    for name, h in ((mp.LEGACY, 0.0), (mp.CONFIG_V1_2, -40.0)):
        machine = mp.load_active_profile(name).machine
        bedm = machine.bed
        for (ta, aa), (tb, ab) in (((8.0, 20.0), (8.0, 200.0)), ((3.0, 359.0), (6.0, 1.0)),
                                   ((0.0, 0.0), (10.0, 135.0))):
            z0 = bedm.inverse_kinematics(h, ta, aa).actuators
            z1 = bedm.inverse_kinematics(h, tb, ab).actuators
            g0 = oi.normal_to_slope(bedm.forward_kinematics(z0).normal)
            g1 = oi.normal_to_slope(bedm.forward_kinematics(z1).normal)
            joint_err = max(float(np.max(np.abs(
                oi.normal_to_slope(bedm.forward_kinematics(z0 + u * (z1 - z0)).normal)
                - oi.interpolate_slope(g0, g1, u)))) for u in US)
            p = (10.0, -5.0, 2.0)

            def q(u):
                g = oi.interpolate_slope(g0, g1, u)
                res = machine.apply_local_target(np.asarray(p), np.r_[g, 1.0], nozzle_z=h)
                return np.r_[machine.head.x, machine.head.y, res['motors']]
            rate_rows = {}
            for u in (0.25, 0.5, 0.75):
                rate, jac = oi.machine_orientation_rate(machine, p, g0, g1, u, h)
                rate_rows[f'{u:g}'] = {
                    'rate_mm_per_u': rate.tolist(), 'status_g': jac.status_g,
                    'fd_error_by_step': {f'{s:g}': float(np.max(np.abs(
                        (q(u + s) - q(u - s)) / (2 * s) - rate))) for s in (1e-3, 1e-4, 1e-5, 1e-6, 1e-7)}}
            machine_rows.append({'profile': name, 'nozzle_or_center_z_mm': h,
                                 'ends_deg': [[ta, aa], [tb, ab]],
                                 'joint_linear_vs_slope_linear_max_abs': joint_err,
                                 'rate': rate_rows})
    data['machine'] = {'note': 'JOINT_LINEAR: FK normal of Z0 + u(Z1 - Z0) vs interpolate_slope; '
                               'rate: M14 chain rule dq/du vs central differences of '
                               'apply_local_target along g(u), fixed p and nozzle; mm per unit u',
                       'rows': machine_rows}

    def code(func, *args, **kw):
        try:
            func(*args, **kw)
        except oi.OrientationError as exc:
            return exc.code
        return 'ACCEPTED'
    data['fail_closed'] = {
        'zero_normal': code(oi.normal_to_slope, (0.0, 0.0, 0.0)),
        'horizontal_normal': code(oi.normal_to_slope, (1.0, 0.0, 0.0)),
        'downward_normal': code(oi.normal_to_slope, (0.1, 0.2, -1.0)),
        'antipodal_pair': code(oi.interpolate_normal, (0, 0, 1), (0, 0, -1), 0.5),
        'nan_component': code(oi.normal_to_slope, (math.nan, 0.0, 1.0)),
        'slope_overflow': code(oi.normal_to_slope, (1.0, 0.0, 1e-320)),
        'tilt_over_limit_30': code(oi.normal_to_slope, polar_normal(35.0, 0.0), max_tilt_deg=30.0),
        'u_negative': code(oi.interpolate_slope, (0.1, 0.2), (0.3, 0.4), -0.1),
        'u_over_one': code(oi.interpolate_slope, (0.1, 0.2), (0.3, 0.4), 1.1),
        'u_nan': code(oi.interpolate_slope, (0.1, 0.2), (0.3, 0.4), math.nan),
        'tilt_90': code(oi.angles_to_slope, 90.0, 0.0)}

    runs = [json.dumps([oi.interpolate_slope(oi.angles_to_slope(30.0, 10.0),
                                             oi.angles_to_slope(12.0, 250.0), u).tolist()
                        for u in US]) for _ in range(2)]
    data['determinism'] = {'identical_two_runs': runs[0] == runs[1],
                           'sha256': hashlib.sha256(runs[0].encode()).hexdigest()}
    core = ACTIVE / 'core'
    callers = sorted(str(p.relative_to(ACTIVE)) for p in core.rglob('*.py')
                     if p.name != 'orientation_interpolation.py'
                     and 'orientation_interpolation' in p.read_text(encoding='utf-8'))
    data['active_caller_audit'] = {
        'modules_referencing_kernel': callers,
        'integration_status': 'PLANNED' if not callers else 'CONNECTED',
        'sha256': {n: sha(core / n) for n in (
            'slicer.py', 'machine/kinematics.py', 'machine/kinematic_jacobian.py',
            'machine/motion_5d.py', 'machine/motion_transition.py', 'machine/toolpath_follower.py',
            'machine/path_point_evaluator.py', 'machine/machine_profiles.py',
            'machine/orientation_interpolation.py')}}

    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / 'evidence.json'
    target.write_text(json.dumps(data, indent=1) + '\n', encoding='utf-8')
    print(target)
    print(json.dumps({'z_datum': data['g0_z_datum']['status'],
                      'joint_linear_max': max(r['joint_linear_vs_slope_linear_max_abs']
                                              for r in machine_rows),
                      'determinism': data['determinism']['identical_two_runs'],
                      'callers': callers}, indent=1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('evidence',))
    args = parser.parse_args()
    if args.command == 'evidence':
        evidence()


if __name__ == '__main__':
    main()
