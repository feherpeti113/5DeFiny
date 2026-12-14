"""Active-source tests through the PATH-BRIDGE-01B build/evaluate APIs."""

from copy import deepcopy
from dataclasses import replace
import json
import math
import unittest

import numpy as np
import trimesh

from core.learning import evolve_layer_travel as travel
from core.machine import motion_5d
from core.slicing import deposition_path as path
from core.slicing import deposition_process as process
from core.slicing import reference_layer_sequence as layers
from core.slicing import reference_plane_slicing as planes


def fixture(*, contents=None, step=0.2, mode=layers.S0_PLANAR_XY, **params):
    mesh = planes.prepare_mesh(contents if contents is not None
                               else trimesh.creation.box((10, 10, 2)))
    sequence = layers.validate_sequence(layers.generate_sequence(
        mesh, 'virtual_test_model', layers.SequenceParams(mode=mode, step_mm=step, **params)), mesh)
    return sequence, mesh


class DepositionPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = motion_5d.engine_for('config-v1.2')
        cls.sequence, cls.mesh = fixture()
        cls.params = process.ProcessParams(0.4, 0.42, 0.2, 1.75, 0.05)
        # GUI placement rule: the box stands on the modelled build plate (plate z 0)
        cls.placement = travel.ModelPlacement.from_mesh(cls.mesh)
        cls.plan = cls.build_static(cls.sequence, cls.mesh, cls.params)
        cls.surface = path.build_plate_support(cls.engine)
        cls.context = path.GeometryContext(cls.engine, ((cls.sequence.layers[0].layer_id,
                                                        cls.surface),))

    @classmethod
    def build_static(cls, seq, md, prm, *, layer_indices=(0,), **kw):
        return path.build_deposition_path(seq, cls.placement, prm, cls.engine,
                                          mesh_data=md, layer_indices=layer_indices, **kw)

    def test_closed_original_edges_and_fresh_fk_at_interior(self):
        self.assertEqual(self.plan.status, path.GEOMETRY_RESOLVED)
        contour, = self.plan.contours
        self.assertEqual(contour.q_start, contour.q_end)
        self.assertEqual(contour.ref.points_sha256, travel.contour_refs(
            self.sequence, self.sequence.layers[0])[0].points_sha256)
        self.assertEqual(contour.curves[-1].vertex_to, contour.start_vertex)
        self.assertEqual(len(contour.curves), 8)
        self.assertAlmostEqual(contour.curves[-1].s1_mm, 40.0)
        for curve, certificate in zip(contour.curves, contour.certificates):
            self.assertEqual(certificate['status'], motion_5d.NO_DETECTED_VIOLATION)
            self.assertTrue(all(certificate['certificates'][k] for k in motion_5d.CERTIFICATES))
            for u in (0.125, 0.375, 0.875):
                q = self.engine.segment(curve.q0, curve.q1).state_at(u)
                state = self.engine.bed.forward_kinematics(q[2:])
                actual = state.basis.T @ (np.array([q[0], q[1], 0])
                                           - state.reference_point_world)
                expected = ((1-u)*np.array(curve.plate_start) + u*np.array(curve.plate_end)
                            + np.array([0, 0, self.params.tip_clearance_mm]))
                self.assertLessEqual(np.linalg.norm(actual-expected), curve.position_bound_mm)

    def test_duplicate_vertex_and_explicit_closing_vertex_are_zero_edges(self):
        sequence, mesh = fixture()
        contour = sequence.layers[0].slice_result.contours[0]
        indices = [0, 0, *range(1, len(contour.points)), 0]
        contour.points = contour.points[indices]
        contour.points_2d = contour.points_2d[indices]
        plan = self.build_static(sequence, mesh, self.params)
        traversal, = plan.contours
        self.assertEqual(len(traversal.degenerate_edges), 2)
        self.assertEqual(len(traversal.curves), 8)
        self.assertAlmostEqual(traversal.curves[-1].s1_mm, 40.0)
        self.assertEqual(traversal.q_start, traversal.q_end)

    def test_segment_budget_fails_closed(self):
        plan = self.build_static(self.sequence, self.mesh, self.params,
                                 limits=path.ContinuityLimits(max_segments=7))
        self.assertEqual(plan.failure['reason'], 'RESOURCE_LIMIT')
        self.assertFalse(plan.contours)

    def test_open_chain_and_rejected_layer_emit_nothing(self):
        seq, mesh = fixture()
        seq.layers[0].slice_result.contours[0].closed = False
        result = self.build_static(seq, mesh, self.params)
        self.assertEqual(result.failure['reason'], 'OPEN_OR_DEGENERATE_CONTOUR')
        seq.layers[0].geometric_status = layers.GEOMETRY_INVALID
        result = self.build_static(seq, mesh, self.params)
        self.assertEqual(result.failure['reason'], 'LAYER_REJECTED_GEOMETRY')
        self.assertFalse(result.contours)

    def test_build_plate_support_comes_from_the_modelled_plate(self):
        self.assertEqual(self.surface.z_mm, 0.0)
        self.assertEqual(self.surface.bounds_xy_mm, (-200.0, -200.0, 200.0, 200.0))
        self.assertIn('build_plate', self.surface.source_id)

    def test_full_first_layer_contour_is_committed_chronologically(self):
        outcome = path.evaluate_deposition_path(self.plan, self.context)
        self.assertEqual(len(outcome.process_estimates), 8)
        self.assertTrue(all(x['status'] == process.ESTIMATED for x in outcome.process_estimates))
        conditional = math.fsum(x['volume_mm3'] for x in outcome.process_estimates)
        self.assertAlmostEqual(conditional, 40 * 0.42 * 0.2)
        self.assertIsNone(outcome.failure)
        self.assertEqual(outcome.status, 'MODEL_EVALUATED')
        self.assertAlmostEqual(outcome.deposited_volume_mm3, conditional, places=12)
        self.assertAlmostEqual(outcome.deposited_filament_mm,
                               outcome.deposited_volume_mm3 / (math.pi * (1.75 / 2)**2))
        self.assertEqual(outcome.workpiece_stats['segments'], 8)
        ops = outcome.operations
        self.assertEqual([op['op'] for op in ops], ['START'] + ['EXTRUDE'] * 8 + ['STOP'])
        # E is monotone, continuous and only grows on EXTRUDE; the first edge sees no
        # prior material, every later edge is checked against all earlier beads
        for a, b in zip(ops, ops[1:]):
            self.assertEqual(a['e_end_filament_mm'], b['e_start_filament_mm'])
        for k, op in enumerate(ops[1:-1]):
            self.assertGreater(op['delta_filament_mm'], 0)
            self.assertEqual(op['workpiece_collision']['prior_segments'], k)
            self.assertIn(op['workpiece_collision']['status'],
                          ('NO_PRIOR_MATERIAL', 'MODEL_WORKPIECE_CLEAR'))
        self.assertEqual(outcome.to_json()['physical'], motion_5d.QUALIFICATION)

    def test_status_axes_are_separate_and_never_printable(self):
        for plan, context in ((self.plan, self.context),
                              (self.plan, path.GeometryContext(self.engine))):
            record = path.evaluate_deposition_path(plan, context).to_json()
            summary = record['status_summary']
            self.assertEqual(set(summary) - {'overall'}, {
                'KINEMATICS', 'CONTOUR_FOLLOW', 'EXTRUSION', 'DEPOSITION',
                'WORKPIECE_COLLISION', 'PHYSICAL'})
            self.assertEqual(summary['PHYSICAL']['status'], motion_5d.QUALIFICATION)
            self.assertEqual(summary['PHYSICAL']['controller_execution'],
                             motion_5d.CONTROLLER_EXECUTION)
            text = json.dumps(record)
            for label in path.FORBIDDEN_LABELS:
                self.assertNotIn('"' + label + '"', text)
        complete = path.evaluate_deposition_path(self.plan, self.context).status_summary()
        self.assertEqual(complete['overall'], 'MODEL_EVALUATED_COMPLETE')
        self.assertEqual(complete['EXTRUSION']['units']['E'], 'mm_filament (feedstock length)')
        blocked = path.evaluate_deposition_path(self.plan, path.GeometryContext(self.engine))
        self.assertTrue(blocked.status_summary()['overall'].startswith('INCOMPLETE_'))

    def test_second_layer_stops_honestly_without_a_bead_support_model(self):
        plan = self.build_static(self.sequence, self.mesh, self.params, layer_indices=(0, 1))
        self.assertEqual(plan.status, path.GEOMETRY_RESOLVED)
        outcome = path.evaluate_deposition_path(plan, self.context)
        ops = [op['op'] for op in outcome.operations]
        self.assertEqual(ops, ['START'] + ['EXTRUDE'] * 8 + ['TRAVEL', 'UNRESOLVED', 'STOP'])
        travel_op = outcome.operations[9]
        self.assertEqual(travel_op['delta_filament_mm'], 0.0)
        self.assertEqual(travel_op['delta_volume_mm3'], 0.0)
        self.assertEqual(travel_op['workpiece_collision']['prior_segments'], 8)
        self.assertEqual(outcome.failure['reason'], process.DEPOSITION_UNRESOLVED)
        self.assertEqual(outcome.failure['deposition']['reason'], 'SUPPORT_SURFACE_REQUIRED')
        self.assertEqual(outcome.workpiece_stats['segments'], 8)

    def test_missing_support_and_feedstock_never_advance_e(self):
        missing_params = replace(self.params, filament_diameter_mm=None)
        missing = self.build_static(self.sequence, self.mesh, missing_params)
        for plan, context, expected in ((missing, self.context, process.BLOCKED_PROCESS_PARAMETERS),
                                         (self.plan, path.GeometryContext(self.engine),
                                          process.DEPOSITION_UNRESOLVED)):
            result = path.evaluate_deposition_path(plan, context)
            self.assertEqual(result.failure['reason'], expected)
            self.assertEqual(result.deposited_filament_mm, 0.0)
            self.assertEqual(result.workpiece_stats['segments'], 0)

    def test_distinct_contours_and_layers_get_e_zero_transfers(self):
        mesh = trimesh.creation.box((8, 8, 2))
        shifted = mesh.copy()
        shifted.apply_translation((22, 0, 0))
        seq, md = fixture(contents=trimesh.util.concatenate([mesh, shifted]))
        plan = self.build_static(seq, md, self.params, layer_indices=(0, 1))
        self.assertEqual(plan.status, path.GEOMETRY_RESOLVED)
        self.assertEqual([c.ref.layer_index for c in plan.contours], [0, 0, 1, 1])
        self.assertEqual([c.ref.contour_index for c in plan.contours], [0, 1, 0, 1])
        transfer = plan.continuity_record()['travel_segments']
        self.assertEqual(len(transfer), 3)
        for row, before, after in zip(transfer, plan.contours, plan.contours[1:]):
            self.assertEqual(row['q0'], before.q_end)
            self.assertEqual(row['q1'], after.q_start)
            self.assertEqual(row['extrusion_filament_mm'], 0.0)
            self.assertEqual(row['extrusion_volume_mm3'], 0.0)

    def test_json_refuses_wrong_identity_and_content(self):
        outcome = path.evaluate_deposition_path(self.plan, self.context)
        rec = json.loads(json.dumps(outcome.to_json()))
        path.validate_deposition_record(rec, outcome.identity)
        for field in ('model_mesh_sha256', 'stl_sha256', 'sequence', 'machine'):
            wrong = {**outcome.identity, field: 'wrong'}
            with self.assertRaisesRegex(ValueError, 'identity'):
                path.validate_deposition_record(rec, wrong)
        for field in ('engine_sha256', 'config_sha256', 'machine_fingerprint'):
            wrong = deepcopy(outcome.identity)
            wrong['machine'][field] = 'wrong'
            with self.assertRaisesRegex(ValueError, 'identity'):
                path.validate_deposition_record(rec, wrong)
        rec['operations'][0]['e_end_filament_mm'] = 2
        with self.assertRaisesRegex(ValueError, 'checksum'):
            path.validate_deposition_record(rec, outcome.identity)

    def test_even_a_resealed_plan_requires_all_four_machine_certificates(self):
        contour, = self.plan.contours
        cert, *others = contour.certificates
        damaged = {**cert, 'certificates': {**cert['certificates'], 'GEOMETRY_OK': False}}
        forged = replace(self.plan, contours=(replace(
            contour, certificates=(damaged, *others)),))
        result = path.evaluate_deposition_path(forged, self.context)
        self.assertEqual(result.failure['reason'], 'MACHINE_CERTIFICATE_INVALID')
        self.assertEqual(result.deposited_volume_mm3, 0.0)
        self.assertEqual(result.workpiece_stats['segments'], 0)

    def test_evaluation_refuses_modified_kinematic_evidence(self):
        plan = self.build_static(self.sequence, self.mesh, self.params)
        plan.contours[0].certificates[0]['status'] = motion_5d.CLEARANCE_VIOLATION
        with self.assertRaisesRegex(ValueError, 'altered'):
            path.evaluate_deposition_path(plan, self.context)


def _level(layer='L0', normal=(0.0, 0.0, 1.0), status=process.ESTIMATED,
           version=process.PROCESS_VERSION, end_layer=None):
    return path.NominalLevelContext(layer, layer if end_layer is None else end_layer, normal,
                                    status, version)


class HeightNumericEqualityTests(unittest.TestCase):
    """PATH-BRIDGE-01C – HEIGHT_NUMERIC_EQ_V1 (input → expected → actual in each message)."""

    TOL = path.HEIGHT_NUMERIC_TOLERANCE_MM

    @classmethod
    def setUpClass(cls):
        cls.engine = motion_5d.engine_for('config-v1.2')
        cls.params = process.ProcessParams(0.4, 0.42, 0.2, 1.75, 0.05)
        cls.plate = path.build_plate_support(cls.engine)

    def compare(self, h0, h1, context=None, expected=None):
        result = path.same_nominal_bead_height(h0, h1, _level() if context is None else context)
        if expected is not None:
            self.assertEqual(result.status, expected,
                             f'input h0={h0!r} h1={h1!r} expected={expected} '
                             f'actual={result.status} reason={result.reason}')
        return result

    def evaluate(self, delta_mm=0.0, vertex=1, mesh=None):
        """Real build/evaluate path; vertex `vertex` of the first contour is raised by delta."""
        sequence, md = fixture(contents=mesh)
        contour = sequence.layers[0].slice_result.contours[0]
        if delta_mm:
            contour.points = contour.points.copy()
            contour.points[vertex, 2] = contour.points[vertex, 2] + delta_mm
        placement = travel.ModelPlacement.from_mesh(md)
        plan = path.build_deposition_path(sequence, placement, self.params, self.engine,
                                          mesh_data=md, layer_indices=(0,))
        context = path.GeometryContext(self.engine, ((sequence.layers[0].layer_id, self.plate),))
        return plan, (path.evaluate_deposition_path(plan, context)
                      if plan.failure is None else None)

    def assert_complete_and_consistent(self, outcome, plan):
        self.assertIsNone(outcome.failure, outcome.failure)
        ops = outcome.operations
        self.assertEqual([o['op'] for o in ops],
                         ['START'] + ['EXTRUDE'] * sum(len(c.curves) for c in plan.contours)
                         + ['STOP'])
        volume = 0.0
        for a, b in zip(ops, ops[1:]):
            self.assertEqual(a['e_end_filament_mm'], b['e_start_filament_mm'])
        for op in ops[1:-1]:
            dep = op['deposition']
            self.assertGreater(op['delta_filament_mm'], 0.0)
            self.assertEqual(op['kinematics']['status'], motion_5d.NO_DETECTED_VIOLATION)
            self.assertTrue(all(op['kinematics']['certificates'][c]
                                for c in motion_5d.CERTIFICATES))
            self.assertIn(op['workpiece_collision']['status'],
                          ('NO_PRIOR_MATERIAL', 'MODEL_WORKPIECE_CLEAR'))
            h0, h1 = dep['planned_height_mm']
            # volume keeps the process model's mean height – no rounding of geometry or E
            self.assertEqual(dep['volume_mm3'],
                             0.42 * (h0 + (h1 - h0) / 2.0) * dep['material_length_mm'])
            volume += dep['volume_mm3']
        self.assertAlmostEqual(outcome.deposited_volume_mm3, volume, delta=1e-12)
        self.assertEqual(outcome.status_summary()['overall'], 'MODEL_EVALUATED_COMPLETE')
        self.assertEqual(outcome.identity['height_equality_rule'], path.height_equality_rule())

    # 1 exact equality: same acceptance as before, no new evidence field
    def test_exact_equality_keeps_previous_behaviour(self):
        result = self.compare(0.2, 0.2, expected=path.HEIGHT_EQUAL_EXACT)
        self.assertEqual((result.abs_diff_mm, result.canonical_height_mm), (0.0, 0.2))
        plan, outcome = self.evaluate()
        self.assert_complete_and_consistent(outcome, plan)
        self.assertFalse(any('height_comparison' in op for op in outcome.operations))
        self.assertAlmostEqual(outcome.deposited_volume_mm3, 40 * 0.42 * 0.2, delta=1e-12)

    # 2 tiny differences accepted on the real path (all other evidence still PASS)
    def test_roundoff_differences_pass_the_full_path(self):
        h = 0.2
        smallest = math.nextafter(h, 1.0)        # 4e-17 is not representable at 0.2: 2.8e-17
        self.compare(h, smallest, expected=path.HEIGHT_EQUAL_NUMERIC)
        for delta in (3e-15, 1e-12, 5e-10):
            plan, outcome = self.evaluate(delta)
            self.assertIsNotNone(outcome, f'delta={delta}: plan {plan.failure}')
            self.assert_complete_and_consistent(outcome, plan)
            acted = [op['height_comparison'] for op in outcome.operations
                     if 'height_comparison' in op]
            self.assertEqual(len(acted), 2, f'delta={delta}: both edges at the raised vertex')
            for record in acted:
                self.assertEqual(record['status'], path.HEIGHT_EQUAL_NUMERIC)
                self.assertTrue(0.0 < record['abs_diff_mm'] <= self.TOL)
                self.assertEqual(record['canonical_height_mm'], max(record['h0_mm'],
                                                                    record['h1_mm']))

    def test_float32_stl_roundtrip_of_the_box_passes(self):
        import os
        import tempfile
        from core.mesh_io import load_stl
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, 'box.stl')
            trimesh.creation.box((10, 10, 2)).export(target)
            mesh = load_stl(target)
        plan, outcome = self.evaluate(mesh=mesh)
        self.assert_complete_and_consistent(outcome, plan)

    # 3 deterministic boundary, both signs; just above it is never accepted
    def test_tolerance_boundary_is_inclusive_and_symmetric(self):
        h0 = 0.2
        h1 = h0 + self.TOL
        while abs(h1 - h0) > self.TOL:
            h1 = math.nextafter(h1, 0.0)
        above = math.nextafter(h1, 1.0)
        self.assertGreater(abs(above - h0), self.TOL)
        for a, b in ((h0, h1), (h1, h0)):
            self.compare(a, b, expected=path.HEIGHT_EQUAL_NUMERIC)
        for a, b in ((h0, above), (above, h0)):
            result = self.compare(a, b, expected=path.HEIGHT_DIFFERENT)
            self.assertIsNone(result.canonical_height_mm)
        self.assertEqual(self.compare(h0, h1).status, self.compare(h0, h1).status)

    # 4 real deviations and different layers stay rejected
    def test_real_deviation_and_different_layers_stay_rejected(self):
        self.compare(0.2, 0.21, expected=path.HEIGHT_DIFFERENT)
        self.compare(0.2, 0.2 + 2e-9, expected=path.HEIGHT_DIFFERENT)
        self.compare(0.2, 0.2, _level(end_layer='L1'), expected=path.NOMINAL_LEVEL_UNPROVEN)
        estimate = process.evaluate_deposition_segment(
            self.params, (0, 0, 0.2), (1, 0, 0.21), (0, 0, 1), self.plate,
            position_bound_mm=1e-9, orientation_bound_deg=1e-9)
        self.assertEqual(estimate.reason, 'INVALID_DEPOSITION_DIRECTION')
        for delta in (0.01, 2e-9):
            plan, outcome = self.evaluate(delta)
            stopped = plan.failure if outcome is None else outcome.failure
            self.assertIsNotNone(stopped, f'delta={delta} must not be accepted')
            if outcome is not None:
                self.assertNotEqual(outcome.status_summary()['overall'],
                                    'MODEL_EVALUATED_COMPLETE')
                bad = outcome.failure
                self.assertIn(bad['reason'], ('INVALID_DEPOSITION_DIRECTION',
                                              'DEPOSITION_UNRESOLVED',
                                              'VARIABLE_HEIGHT_BEAD_UNRESOLVED'))
                self.assertLess(outcome.deposited_volume_mm3, 40 * 0.42 * 0.2)

    # 5 invalid inputs and contexts: never "same"
    def test_invalid_inputs_and_contexts_are_never_equal(self):
        for h0, h1 in ((math.nan, 0.2), (0.2, math.inf), (-math.inf, 0.2), (-0.2, -0.2),
                       (0.0, 0.0), (None, 0.2), ('0.2', 0.2), (True, True)):
            self.assertFalse(self.compare(h0, h1, expected=path.HEIGHT_INPUT_INVALID).same)
        for context in (None, 'L0', _level(layer=''), _level(normal=(0.0, 0.1, 0.995)),
                        _level(normal=(0.0, 0.0, -1.0)), _level(status='DEPOSITION_UNRESOLVED'),
                        _level(version='OTHER_MODEL')):
            result = path.same_nominal_bead_height(0.2, 0.2, context)
            self.assertEqual(result.status, path.NOMINAL_LEVEL_UNPROVEN, repr(context))
            self.assertFalse(result.same)

    # 6/8 a stale plan built under another height rule is refused; certificates re-evaluated
    def test_plan_under_another_height_rule_is_refused(self):
        plan, outcome = self.evaluate(1e-12)
        self.assert_complete_and_consistent(outcome, plan)
        old = replace(plan, identity={k: v for k, v in plan.identity.items()
                                      if k != 'height_equality_rule'})
        context = path.GeometryContext(self.engine, ((plan.contours[0].ref.layer_id,
                                                      self.plate),))
        with self.assertRaisesRegex(ValueError, 'identity'):
            path.evaluate_deposition_path(old, context)
        contour, = plan.contours
        cert, *others = contour.certificates
        damaged = {**cert, 'certificates': {**cert['certificates'], 'MECHANICS_OK': False}}
        forged = replace(plan, contours=(replace(contour, certificates=(damaged, *others)),))
        result = path.evaluate_deposition_path(forged, context)
        self.assertEqual(result.failure['reason'], 'MACHINE_CERTIFICATE_INVALID')

    # 7 scale: large support height (coarser ulp), tilted / curved layers
    def test_large_height_scale_and_non_flat_layers(self):
        support = process.FlatSupport(250.0, (-300.0, -300.0, 300.0, 300.0), 'test:high_support')
        a = (0.0, 0.0, 250.2)
        b_close = (1.0, 0.0, math.nextafter(250.2, 300.0))          # 2.8e-14 mm at this scale
        b_far = (1.0, 0.0, 250.2 + 3e-9)
        close = process.evaluate_deposition_segment(self.params, a, b_close, (0, 0, 1), support,
                                                    position_bound_mm=1e-9,
                                                    orientation_bound_deg=1e-9)
        self.assertEqual(close.status, process.ESTIMATED)
        result = self.compare(*close.planned_height_mm, expected=path.HEIGHT_EQUAL_NUMERIC)
        self.assertLessEqual(result.abs_diff_mm, 1e-13)
        far = process.evaluate_deposition_segment(self.params, a, b_far, (0, 0, 1), support,
                                                  position_bound_mm=1e-9,
                                                  orientation_bound_deg=1e-9)
        self.assertEqual(far.reason, 'INVALID_DEPOSITION_DIRECTION')
        self.compare(0.2, 0.2 + 3e-9, expected=path.HEIGHT_DIFFERENT)
        tilted = process.evaluate_deposition_segment(
            self.params, (0, 0, 0.2), (1, 0, 0.2), (0.0, 0.2, 0.98), self.plate,
            position_bound_mm=1e-9, orientation_bound_deg=1e-9)
        self.assertNotEqual(tilted.status, process.ESTIMATED)
        self.compare(*(tilted.planned_height_mm or (0.2, 0.2)),
                     _level(normal=(0.0, 0.2, 0.98), status=tilted.status),
                     expected=path.NOMINAL_LEVEL_UNPROVEN)
        self.compare(0.15, 0.20, expected=path.HEIGHT_DIFFERENT)       # a curved/ramped bead


if __name__ == '__main__':
    unittest.main()
