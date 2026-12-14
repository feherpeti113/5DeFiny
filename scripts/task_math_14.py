"""TASK-MATH-14 – Analytic kinematic Jacobian: scoped evidence.

Command (writes ``headless_results/task_math_14/evidence.json``):

  evidence   G0 conventions of both machine profiles (carriage XY, ray angles, limits,
             max tilt, plate offset), live kinematic callers and derivative code,
             analytic simple cases (flat pose, vertical translation, actuator-difference
             identity, tilt sign), central-difference step sweeps of the live maps
             (``apply_local_target`` in g form, ``inverse_kinematics`` in pose form,
             ``forward_kinematics``), directional-derivative remainder, polar
             degeneracy / conditioning, explicit-inverse composition, fail-closed codes,
             determinism and an active-caller audit. Active source only; no timing
             (no live derivative is replaced).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_14'
ACTIVE = ROOT / 'versions' / (
    'v' + (ROOT / 'VERSION').read_text(encoding='utf-8').strip()) / 'source'

TASK_ID = 'TASK-MATH-14'
TASK_TITLE = 'Analitikus Jacobi-mátrix'
TASK_STATUS = 'Kész (G0–G3, scoped; önálló kernel, bekötés PLANNED)'
PREREQUISITES = tuple(f'TASK-MATH-{number:02d}' for number in range(1, 14)) + ('TASK-MATH-11B',)

POSES = (((0.0, 0.0, 0.0), 0.5, 0.0), ((0.0, 0.0, 0.0), 0.5, 180.0),
         ((10.0, -5.0, 2.0), 5.0, 30.0), ((-20.0, 15.0, 0.0), 12.0, 200.0),
         ((5.0, 5.0, 1.0), 3.0, 270.0))
NOZZLE = {'legacy': 0.0, 'config-v1.2': -40.0}
CENTER_Z = {'legacy': 1.0, 'config-v1.2': -40.0}
STEPS = (1e-2, 1e-3, 1e-4, 1e-5, 1e-6, 1e-7, 1e-8)


def _setup():
    sys.path.insert(0, str(ACTIVE))
    import numpy as np
    from core.machine import kinematic_jacobian as kj
    from core.machine import kinematics
    from core.machine import machine_profiles as mp
    return np, kj, kinematics, mp


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def evidence():
    np, kj, kinematics, mp = _setup()

    def live_q(machine, p, g, nozzle):
        result = machine.apply_local_target(np.asarray(p, float), np.array([g[0], g[1], 1.0]),
                                            nozzle_z=nozzle)
        return np.r_[machine.head.x, machine.head.y, result['motors']]

    def central(func, u, step):
        u = np.asarray(u, float)
        cols = []
        for j in range(len(u)):
            e = np.zeros(len(u))
            e[j] = step
            cols.append((func(u + e) - func(u - e)) / (2 * step))
        return np.column_stack(cols)

    def code(func, *args, **kw):
        try:
            func(*args, **kw)
        except kj.JacobianError as exc:
            return exc.code
        return 'ACCEPTED'

    profiles = {name: mp.load_active_profile(name) for name in (mp.LEGACY, mp.CONFIG_V1_2)}
    data = {'task': TASK_ID, 'kernel': kj.JACOBIAN_VERSION, 'python': sys.version.split()[0],
            'numpy': np.__version__, 'units': kj.UNITS}

    # --- G0: conventions from source ----------------------------------------------------------
    conventions = {}
    for name, profile in profiles.items():
        bed, machine = profile.machine.bed, profile.machine
        conventions[name] = {
            'carriage_xy_mm': bed.points.tolist(),
            'ray_angles_deg': list(bed.mechanical_geometry.rail_angles_deg),
            'actuator_limits_mm': list(bed.actuator_limits),
            'max_tilt_deg': bed.max_tilt, 'enforce_max_tilt': bed.enforce_max_tilt,
            'plate_top_above_joints_mm': bed.plate_top_above_joints_mm,
            'level_plate_center_xy': list(bed.level_plate_center_xy),
            'workspace_x': list(machine.workspace_x), 'workspace_y': list(machine.workspace_y),
            'beam': None if machine.beam is None else machine.beam.axis,
            'home_actuators_mm': bed.motors.tolist()}
    data['conventions'] = {
        'actuators': 'Z1..Z3 down-positive (T1..T3); carriage joint = (x_i, y_i, -Z_i), +Z up',
        'angles': 'tilt = atan|g|, rotation = down-slope azimuth atan2(g_y, g_x), degrees; '
                  'rotation reduced mod 360; tilt 0 → rotation reported 0',
        'head': 'X, Y Cartesian (CoreXY belts A = X + Y, B = X - Y), tool vertical, nozzle Z fixed',
        'profiles': conventions,
        'selection': 'explicit → $FIVEAXIS_MACHINE_PROFILE → legacy (resolve_profile_name)'}

    core = ACTIVE / 'core'
    sources = {p: p.read_text(encoding='utf-8') for p in core.rglob('*.py')}
    rel = lambda p: str(p.relative_to(ACTIVE))   # noqa: E731
    data['g0_consumers'] = {
        'apply_local_target_callers': sorted(rel(p) for p, t in sources.items()
                                             if 'apply_local_target(' in t and '/test_' not in rel(p)
                                             and p.name != 'kinematics.py'),
        'inverse_kinematics_callers': sorted(rel(p) for p, t in sources.items()
                                             if '.inverse_kinematics(' in t and '/test_' not in rel(p)
                                             and p.name not in ('kinematics.py',
                                                                'kinematic_jacobian.py')),
        'derivative_code': ['core/machine/motion_bound.py (Dv interval forward mode, '
                            'GEOM_BOUND_V2, certified, reused unchanged)',
                            'core/machine/motion_5d_bound.py (reuses motion_bound duals)'],
        'kernel_callers': sorted(rel(p) for p, t in sources.items()
                                 if 'kinematic_jacobian' in t and p.name != 'kinematic_jacobian.py'),
    }

    # --- G2: analytic simple cases --------------------------------------------------------------
    simple = {}
    for name, profile in profiles.items():
        machine = profile.machine
        flat = kj.machine_jacobian(machine, (0.0, 0.0, 0.0), 0.0, 0.0, NOZZLE[name])
        bed = kj.bed_jacobian(machine.bed, CENTER_Z[name], 0.0, 0.0)
        xy = machine.bed.points
        diff_err = 0.0
        for p, tilt, rot in POSES:
            J = kj.machine_jacobian(machine, p, tilt, rot, NOZZLE[name])
            for i, j in ((0, 1), (1, 2), (2, 0)):
                diff_err = max(diff_err, float(np.max(np.abs(
                    J.jacobian_g[2 + i, 3:] - J.jacobian_g[2 + j, 3:] - (xy[i] - xy[j])))))
        simple[name] = {
            'flat_dq_dp': flat.jacobian_g[:, :3].tolist(),
            'flat_dq_dg': flat.jacobian_g[:, 3:].tolist(),
            'dq_dnozzle': flat.dq_dnozzle.tolist(),
            'bed_dZ_dcenter_z': bed.jacobian_g[:, 0].tolist(),
            'actuator_difference_identity_max_abs_error_mm': diff_err,
            'tilt_toward_plus_x_dZ2_minus_dZ1_mm_per_deg': float(
                flat.jacobian_pose[3, 3] - flat.jacobian_pose[2, 3]),
            'expected_mm_per_deg': float((xy[1, 0] - xy[0, 0]) * math.pi / 180)}
    data['analytic_simple'] = simple

    # --- G2: central-difference sweeps ------------------------------------------------------
    sweeps = []
    for name, profile in profiles.items():
        machine, bedm = profile.machine, profile.machine.bed
        for p, tilt, rot in POSES:
            J = kj.machine_jacobian(machine, p, tilt, rot, NOZZLE[name])
            B = kj.bed_jacobian(bedm, CENTER_Z[name], tilt, rot)
            u = np.r_[p, J.gradient]
            f = lambda v: live_q(machine, v[:3], v[3:], NOZZLE[name])  # noqa: E731
            g = lambda v: bedm.inverse_kinematics(*v).actuators         # noqa: E731

            def fk(z):
                st = bedm.forward_kinematics(z)
                return np.r_[st.reference_point_world, st.normal[:2] / st.normal[2]]
            row = {'profile': name, 'local_point_mm': list(p), 'tilt_deg': tilt,
                   'rotation_deg': rot, 'q_mm': J.q.tolist(),
                   'max_abs_J_g': float(np.max(np.abs(J.jacobian_g))),
                   'machine_g_form': {}, 'bed_pose_form': {}, 'bed_forward': {}}
            for s in STEPS:
                row['machine_g_form'][f'{s:g}'] = float(np.max(np.abs(central(f, u, s)
                                                                      - J.jacobian_g)))
                if tilt - s > 0.0:
                    row['bed_pose_form'][f'{s:g}'] = float(np.max(np.abs(
                        central(g, (CENTER_Z[name], tilt, rot), s) - B.jacobian_pose)))
                row['bed_forward'][f'{s:g}'] = float(np.max(np.abs(central(fk, B.actuators, s)
                                                                   - B.forward)))
            row['best'] = {k: min(row[k].values()) for k in ('machine_g_form', 'bed_pose_form',
                                                            'bed_forward')}
            row['composition_residual_g'] = float(np.max(np.abs(
                J.inverse_g @ J.jacobian_g - np.eye(5))))
            row['composition_residual_pose'] = float(np.max(np.abs(
                J.inverse_pose @ J.jacobian_pose - np.eye(5))))
            row['bed_composition_residual'] = float(np.max(np.abs(
                B.inverse_pose @ B.jacobian_pose - np.eye(3))))
            row['enclosure_width'] = J.enclosure_width
            row['model_mismatch_mm'] = J.model_mismatch_mm
            row['cond_g'], row['cond_pose'] = J.cond_g, J.cond_pose
            sweeps.append(row)
    data['central_difference_sweeps'] = {
        'note': 'max abs error over all J entries; units mm per unit input (mm/mm, mm per unit '
                'g, mm/deg); one interior pose set per profile; tilt - step > 0 for pose form',
        'steps': list(STEPS), 'rows': sweeps}

    machine = profiles['config-v1.2'].machine
    J = kj.machine_jacobian(machine, (10.0, -5.0, 2.0), 5.0, 30.0, -40.0)
    u = np.r_[(10.0, -5.0, 2.0), J.gradient]
    v = np.array([0.3, -0.7, 0.2, 0.004, -0.003])
    q0 = live_q(machine, u[:3], u[3:], -40.0)
    lin = []
    for eps in (1.0, 0.1, 0.01, 0.001):
        w = u + eps * v
        rest = live_q(machine, w[:3], w[3:], -40.0) - q0 - eps * (J.jacobian_g @ v)
        lin.append({'eps': eps, 'remainder_mm': float(np.max(np.abs(rest))),
                    'remainder_over_eps2': float(np.max(np.abs(rest)) / eps ** 2)})
    data['directional_derivative'] = {'profile': 'config-v1.2', 'direction': v.tolist(),
                                      'rows': lin}

    legacy = profiles['legacy'].machine
    polar = []
    for tilt in (10.0, 1.0, 1e-1, 1e-3, 1e-5, 1e-7, 1e-9, 0.0):
        M = kj.machine_jacobian(legacy, (0.0, 0.0, 0.0), tilt, 0.0, 0.0)
        polar.append({'tilt_deg': tilt, 'cond_pose': M.cond_pose, 'cond_g': M.cond_g,
                      'status_pose': M.status_pose, 'status_g': M.status_g,
                      'smallest_singular_value_pose': float(M.singular_values_pose[-1])})
    data['polar_degeneracy'] = {'profile': 'legacy', 'cond_limit': kj.DEFAULT_COND_LIMIT,
                                'rows': polar}

    config = profiles['config-v1.2'].machine
    bed = config.bed
    z = kj.bed_jacobian(bed, -40.0, 4.0, 10.0).actuators
    edge = kj.bed_jacobian(bed, -40.0 + float(min(z) - bed.actuator_limits[0]), 4.0, 10.0)
    data['fail_closed'] = {
        'nan_local_point': code(kj.machine_jacobian, legacy, (0, 0, math.nan), 1.0, 0.0),
        'tilt_90': code(kj.machine_jacobian, legacy, (0, 0, 0), 90.0, 0.0),
        'tilt_negative': code(kj.machine_jacobian, legacy, (0, 0, 0), -1.0, 0.0),
        'rotation_inf': code(kj.machine_jacobian, legacy, (0, 0, 0), 1.0, math.inf),
        'config_tilt_31_over_30': code(kj.machine_jacobian, config, (0, 0, 0), 31.0, 0.0, -40.0),
        'config_Z_below_7': code(kj.machine_jacobian, config, (0, 0, 0), 0.0, 0.0, 15.0),
        'legacy_Z_above_300': code(kj.machine_jacobian, legacy, (0, 0, 0), 0.0, 0.0, -400.0),
        'legacy_X_outside_workspace': code(kj.machine_jacobian, legacy, (300, 0, 0), 0.0, 0.0),
        'reversed_ray_order': code(kj.bed_jacobian, kinematics.TriPointBed(
            mechanical_geometry=kinematics.MechanicalGeometry(
                rail_angles_deg=(150.0, 30.0, -90.0))), 0.0, 1.0, 0.0),
        'config_min_Z_on_lower_limit_domain': edge.domain}

    runs = [json.dumps(kj.machine_jacobian(config, (10.0, -5.0, 2.0), 5.0, 30.0, -40.0).to_json(),
                       sort_keys=True) for _ in range(2)]
    data['determinism'] = {'identical_two_runs': runs[0] == runs[1],
                           'sha256': hashlib.sha256(runs[0].encode()).hexdigest()}
    data['active_caller_audit'] = {
        'integration_status': 'PLANNED' if not data['g0_consumers']['kernel_callers'] else 'CONNECTED',
        'sha256': {n: sha(core / n) for n in (
            'machine/kinematics.py', 'machine/radial_geometry.py', 'machine/motion_bound.py',
            'machine/machine_profiles.py', 'machine/kinematic_jacobian.py')}}

    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / 'evidence.json'
    target.write_text(json.dumps(data, indent=1, allow_nan=True) + '\n', encoding='utf-8')
    print(target)
    print(json.dumps({'best_machine_g': max(r['best']['machine_g_form'] for r in sweeps),
                      'best_bed_pose': max(r['best']['bed_pose_form'] for r in sweeps),
                      'best_bed_forward': max(r['best']['bed_forward'] for r in sweeps),
                      'determinism': data['determinism']['identical_two_runs'],
                      'kernel_callers': data['g0_consumers']['kernel_callers']}, indent=1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('evidence',))
    args = parser.parse_args()
    if args.command == 'evidence':
        evidence()


if __name__ == '__main__':
    main()
