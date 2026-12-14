"""Compare the fixed-Z calibration sweep with logged and scalar results."""
from collections import Counter
import unittest

import numpy as np
from trimesh.creation import box

try:
    from .calibration import calibration_mesh, generate_calibration_path
    from .calibration_sweep import run_calibration_sweep
    from .kinematics import MachineSimulator, MechanicalGeometry, TriPointBed
except ImportError:  # unittest discovery from this directory
    from calibration import calibration_mesh, generate_calibration_path
    from calibration_sweep import run_calibration_sweep
    from kinematics import MachineSimulator, MechanicalGeometry, TriPointBed


class CalibrationSweepTests(unittest.TestCase):
    def test_historical_geometry_reproduces_calibration_run_0034(self):
        rail_angles = (-90., 30., 150.)
        radians = np.radians(rail_angles)
        points = 150. + 100. * np.column_stack((np.cos(radians), np.sin(radians)))
        bed = TriPointBed(points=points, platform_width=100., platform_depth=100.,
                          actuator_min=-50., actuator_max=300.,
                          mechanical_geometry=MechanicalGeometry(rail_angles_deg=rail_angles))
        machine = MachineSimulator(bed=bed, workspace_x=(0., 300.), workspace_y=(0., 300.))
        path = generate_calibration_path(
            calibration_mesh(), layer_height=2, spacing_mm=5, min_tilt_deg=0,
            max_tilt_deg=20, tilt_step_deg=5, azimuth_step_deg=30)
        result = run_calibration_sweep(path, machine)

        self.assertEqual(result['processed_points'], 1_080_450)
        self.assertEqual(result['status_counts'], {
            'KINEMATIC_OK': 1_080_043, 'ACTUATOR_LIMIT': 407,
        })
        self.assertEqual(result['first_failure']['index'], 44)
        self.assertEqual(result['first_failure']['local_position'], [-50., -50., 1.])
        self.assertEqual(result['failed_layers'], [
            {'layer': layer, 'failure_count': count}
            for layer, count in enumerate((199, 124, 48, 24, 10, 2))
        ])

    def test_custom_limits_match_the_scalar_solver_without_moving_machine(self):
        mesh = box(extents=(12.0, 12.0, 4.0))
        mesh.apply_translation((0., 0., 2.))
        path = generate_calibration_path(
            mesh, layer_height=2, spacing_mm=6, min_tilt_deg=0,
            max_tilt_deg=7, tilt_step_deg=7, azimuth_step_deg=120)
        neutral_plate = MachineSimulator().build_plate_transform()
        center_x, center_y = neutral_plate.reference_point[:2]
        settings = {'workspace_x': (center_x - 2., center_x + 3.),
                    'workspace_y': (center_y - 6., center_y + 6.)}
        actuator_limits = (-11., 13.)
        reference = MachineSimulator(**settings)
        reference.bed.actuator_min, reference.bed.actuator_max = actuator_limits
        expected = Counter()
        first_index = None
        for index, target in enumerate(path.targets):
            try:
                reference.apply_local_target((target.x, target.y, target.z),
                                             (target.nx, target.ny, target.nz))
            except ValueError as exc:
                expected['ACTUATOR_LIMIT' if 'határon' in str(exc) else 'WORKSPACE_LIMIT'] += 1
                if first_index is None:
                    first_index = index
            else:
                expected['KINEMATIC_OK'] += 1
        self.assertEqual(set(expected), {'ACTUATOR_LIMIT', 'WORKSPACE_LIMIT', 'KINEMATIC_OK'})

        machine = MachineSimulator(**settings)
        machine.bed.actuator_min, machine.bed.actuator_max = actuator_limits
        machine.set_head_xy(center_x, center_y)
        machine.bed.set_actuators([1., 2., 3.])
        progress = []
        result = run_calibration_sweep(path, machine,
                                       progress=lambda done, total: progress.append((done, total)))

        self.assertEqual(result['status_counts'], expected)
        self.assertEqual(result['first_failure']['index'], first_index)
        self.assertEqual(progress, [(36, 72), (72, 72)])
        np.testing.assert_array_equal(machine.nozzle_position(), (center_x, center_y, 0.))
        np.testing.assert_array_equal(machine.bed.motors, (1., 2., 3.))
