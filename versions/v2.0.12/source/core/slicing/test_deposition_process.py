"""GATE-II analytical process checks."""
from dataclasses import replace
import json
import math
import unittest

from core.slicing import deposition_process as process


class DepositionProcessTests(unittest.TestCase):
    def setUp(self):
        # Explicit fixture values, with a horizontal virtual support at z=10 mm.
        self.params = process.ProcessParams(0.4, 0.42, 0.2, 1.75, 0.05)
        self.support = process.FlatSupport(10.0, (-2, -2, 6, 6), 'preexisting-fixture')
        self.start = (0.0, 0.0, 10.2)
        self.end = (3.0, 4.0, 10.2)
        self.up = (0.0, 0.0, 1.0)

    def evaluate(self, params=None, **overrides):
        return process.evaluate_deposition_segment(
            self.params if params is None else params,
            overrides.get('start', self.start), overrides.get('end', self.end),
            overrides.get('normal', self.up), overrides.get('support', self.support),
            position_bound_mm=overrides.get('position_bound', 1e-6),
            orientation_bound_deg=overrides.get('orientation_bound', 1e-4),
        )

    def test_rectangular_volume_and_filament_are_independent_of_machine_axes(self):
        result = self.evaluate()
        self.assertEqual(result.status, process.ESTIMATED)
        self.assertEqual(result.material_length_mm, 5.0)
        expected_mm3 = 0.42 * 0.2 * 5.0
        self.assertAlmostEqual(result.volume_mm3, expected_mm3)
        self.assertAlmostEqual(result.filament_mm, expected_mm3 / (math.pi * (1.75 / 2.0)**2))
        self.assertLess(result.height_interval_mm[0], 0.2)
        self.assertGreater(result.height_interval_mm[1], 0.2)
        self.assertEqual(result.support_status, 'FULL_FOOTPRINT')
        self.assertEqual(result.tip_contact_status, 'LOCAL_CLEARANCE_BOUNDED')
        record = result.to_json()
        self.assertEqual(record['volume_unit'], 'mm3')
        self.assertEqual(record['extrusion_unit'], 'mm_filament')
        self.assertEqual(record['process_calibration'], 'NOT_QUALIFIED')
        json.dumps(record, allow_nan=False)

    def test_missing_or_negative_filament_blocks_amounts(self):
        for diameter in (None, 0, -1.75, float('nan')):
            with self.subTest(diameter=diameter):
                params = replace(self.params, filament_diameter_mm=diameter)
                result = self.evaluate(params)
                self.assertEqual(result.status, process.BLOCKED_PROCESS_PARAMETERS)
                self.assertIn('filament_diameter_mm', result.invalid_parameters)
                self.assertIsNone(result.volume_mm3)
                self.assertIsNone(result.filament_mm)
                json.dumps(params.to_json(), allow_nan=False)

    def test_an_affine_geometry_interval_does_not_replace_support(self):
        result = self.evaluate(support=None)
        self.assertEqual(result.status, process.DEPOSITION_UNRESOLVED)
        self.assertEqual(result.reason, 'SUPPORT_SURFACE_REQUIRED')
        self.assertIsNone(result.height_interval_mm)
        self.assertIsNone(result.volume_mm3)

    def test_two_millimetres_is_not_a_point_two_millimetre_bead(self):
        result = self.evaluate(start=(0, 0, 12), end=(3, 4, 12))
        self.assertEqual(result.status, process.DEPOSITION_UNRESOLVED)
        self.assertEqual(result.reason, 'HEIGHT_OUTSIDE_PROCESS_WINDOW')
        self.assertEqual(result.planned_height_mm, (2.0, 2.0))
        self.assertIsNone(result.filament_mm)

    def test_tilt_reports_oriented_height_but_cannot_accept_the_support(self):
        end = (1, 0, 10.15)
        result = self.evaluate(end=end, normal=(0.05, 0.0, 1.0))
        sec = math.sqrt(1 + 0.05**2)
        self.assertEqual(result.status, process.DEPOSITION_UNRESOLVED)
        self.assertEqual(result.reason, 'DIRECTIONAL_SUPPORT_UNPROVEN')
        self.assertAlmostEqual(result.planned_height_mm[0], 0.15 * sec)
        self.assertAlmostEqual(result.planned_height_mm[1], 0.20 * sec)
        self.assertIsNone(result.volume_mm3)

    def test_bead_and_local_tip_footprint_must_be_inside_support(self):
        narrow = replace(self.support, bounds_xy_mm=(-0.2, -2.0, 5.0, 5.0))
        result = self.evaluate(support=narrow)
        self.assertEqual(result.status, process.DEPOSITION_UNRESOLVED)
        self.assertEqual(result.reason, 'FULL_SUPPORT_FOOTPRINT_UNPROVEN')
        self.assertGreater(result.footprint_padding_mm, 0.21)
        self.assertIsNone(result.volume_mm3)

    def test_local_tip_gap_includes_position_and_angular_uncertainty(self):
        params = replace(self.params, layer_height_tolerance_mm=0.03,
                         tip_clearance_mm=0.001)
        result = self.evaluate(params, position_bound=0.002)
        self.assertEqual(result.status, process.DEPOSITION_UNRESOLVED)
        self.assertEqual(result.reason, 'TIP_CONTACT_CLEARANCE_UNPROVEN')
        self.assertLess(result.tip_clearance_interval_mm[0], 0)
        self.assertIsNone(result.filament_mm)
        tilted = self.evaluate(replace(self.params, max_orientation_error_deg=15),
                               position_bound=0.0, orientation_bound=12.0)
        self.assertEqual(tilted.status, process.ESTIMATED)
        self.assertGreater(tilted.tip_gap_from_support_mm[1], 0.25 / math.cos(math.radians(12)))

    def test_missing_continuous_bound_cannot_emit_material(self):
        result = self.evaluate(position_bound=None)
        self.assertEqual(result.status, process.DEPOSITION_UNRESOLVED)
        self.assertEqual(result.reason, 'CONTINUOUS_TIP_BOUND_REQUIRED')
        self.assertIsNone(result.filament_mm)

    def test_zero_length_and_closed_edge_integrals(self):
        triangle = (self.start, (3, 0, 10.2), self.end, self.start)
        total = 0.0
        for start, end in zip(triangle, triangle[1:]):
            result = self.evaluate(start=start, end=end)
            self.assertEqual(result.status, process.ESTIMATED)
            total += result.volume_mm3
        self.assertAlmostEqual(total, 0.42 * 0.2 * (3.0 + 4.0 + 5.0))
        zero = self.evaluate(start=self.start, end=self.start)
        self.assertEqual(zero.status, process.ZERO_LENGTH)
        self.assertEqual(zero.volume_mm3, 0.0)
        self.assertEqual(zero.filament_mm, 0.0)

    def test_unrecognized_interp_and_nonfinite_geometry_fail_closed(self):
        result = self.evaluate(replace(self.params, interpolation='POSE_LINEAR_5D'))
        self.assertEqual(result.status, process.BLOCKED_PROCESS_PARAMETERS)
        self.assertEqual(result.invalid_parameters, ('interpolation',))
        result = self.evaluate(start=(float('inf'), 0, 10.2))
        self.assertEqual(result.status, process.DEPOSITION_UNRESOLVED)
        self.assertEqual(result.reason, 'INVALID_PLATE_FRAME_GEOMETRY')
        json.dumps(result.to_json(), allow_nan=False)


if __name__ == '__main__':
    unittest.main()
