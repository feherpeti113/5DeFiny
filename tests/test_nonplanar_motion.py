"""TASK-MATH-20: M19 deposition records through the five-axis machine / workpiece chain.

Independent references: the level-plate datum (X = 210 + x, Y = 210 + y, Z = 20 + z on
config-v1.2), the PATH-BRIDGE flat-support process model, slab algebra, the M15 slope law
and FK traces; the known 02.7.6B hidden interior violation.
"""

import hashlib
import json
import math
from pathlib import Path
import sys
import unittest

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
TORUS = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models' / 'demo_torus.stl'
M19_EVIDENCE = ROOT / 'headless_results' / 'task_math_19' / 'evidence.json'

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    import dataclasses
    import numpy as np
    import trimesh
    from core.mesh_io import load_stl
    from core.machine import motion_5d as m5
    from core.learning import evolve_layer_travel as tr
    from core.slicing import deposition_geometry as dg
    from core.slicing import deposition_path as dpath
    from core.slicing import deposition_process as dp
    from core.slicing import nonplanar_deposition as npd
    from core.slicing import nonplanar_layers as m18
    from core.slicing import nonplanar_motion as nmb
    from core.slicing import reference_plane_slicing as rps

W, FIL = 0.4, 1.75
A_FIL = math.pi * (FIL / 2.0) ** 2
ENGINE = None


def engine():
    global ENGINE
    if ENGINE is None:
        ENGINE = m5.engine_for()
    return ENGINE


def box(size, centre):
    mesh = trimesh.creation.box(size)
    mesh.apply_translation(centre)
    return rps.prepare_mesh(mesh)


def params(height, clearance=0.05):
    return dp.ProcessParams(nozzle_diameter_mm=0.4, extrusion_width_mm=W,
                            layer_height_mm=height, filament_diameter_mm=FIL,
                            tip_clearance_mm=clearance)


def plate_bed(md):
    """The profile's build-plate top face (PATH-BRIDGE) expressed in the model frame."""
    plate = dpath.build_plate_support(engine())
    off = tr.ModelPlacement.from_mesh(md).offset
    lo = np.array(plate.bounds_xy_mm) + np.array([off[0], off[1], off[0], off[1]])
    return dp.FlatSupport(plate.z_mm + off[2], tuple(lo), plate.source_id)


def shift(seq, k, patch):
    s0, s1 = seq.layers[k].offset_mm, seq.layers[k + 1].offset_mm
    sec = math.sqrt(1 + seq.profile.slopes[patch] ** 2)
    return (s1 - s0) / sec * np.asarray(seq.profile.normal(patch))[:2]


def ops(plan, kind):
    return [op for op in plan.operations if op['op'] == kind]


class HorizontalStackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.md = box([40, 40, 2.0], [0, 0, 1.0])
        cls.seq = m18.build_sequence(cls.md, m18.ProfileField.flat(), spacing_mm=0.2)
        cls.bed = plate_bed(cls.md)
        paths = [npd.PathInput('a0', 0, ((-5, 0), (5, 0))),
                 npd.PathInput('b0', 0, ((5, 0.4), (-5, 0.4))),
                 npd.PathInput('a1', 1, ((-5, 0), (5, 0))),
                 npd.PathInput('b1', 1, ((5, 0.4), (-5, 0.4)))]
        cls.model = npd.evaluate_plan(cls.seq, cls.md, params(0.2), paths, bases=[cls.bed])
        cls.plan = nmb.bridge_plan(cls.model, cls.seq, cls.md, params(0.2), engine())

    def test_complete_two_layer_plan_from_bed(self):
        self.assertEqual(self.model.summary['plan_status'], 'MODEL_ACCEPTED')
        self.assertEqual(self.plan.summary['plan_status'], 'MODEL_AND_MACHINE_ACCEPTED')
        spans, travels = ops(self.plan, 'SPAN'), ops(self.plan, 'TRAVEL')
        self.assertEqual([s['status'] for s in spans], [nmb.ACCEPTED] * 4)
        self.assertEqual([t['status'] for t in travels], [nmb.ACCEPTED] * 3)
        self.assertEqual({t['delta_e_mm'] for t in travels}, {0.0})
        self.assertEqual({op['status'] for op in ops(self.plan, 'M19_TRAVEL')}, {nmb.SUPERSEDED})
        per = W * 0.2 * 10.0 / A_FIL
        self.assertAlmostEqual(self.plan.summary['committed_e_mm'], 4 * per, delta=1e-12)
        self.assertEqual(self.plan.summary['committed_e_mm'], self.model.summary['committed_e_mm'])
        self.assertEqual(nmb.verify_bridge_plan(self.plan, engine()), 7)
        self.assertEqual(self.plan.summary['declared_prior_used'], False)

    def test_level_plate_matches_analytic_datum_and_fk(self):
        eng = engine()
        for span in ops(self.plan, 'SPAN'):
            m = span['mapping']
            for q, tcp in ((m['q0'], m['tcp_plate_start']), (m['q1'], m['tcp_plate_end'])):
                expected = [210 + tcp[0], 210 + tcp[1]] + [20 + tcp[2]] * 3
                self.assertTrue(np.allclose(q, expected, atol=1e-9), (q, expected))
                st = eng.bed.forward_kinematics(np.asarray(q[2:]))
                back = st.basis.T @ (np.array([q[0], q[1], 0.0]) - st.reference_point_world)
                self.assertLessEqual(np.linalg.norm(back - tcp), m['position_bound_mm'])
            self.assertTrue(m['fixed_motors'])
            self.assertLess(m['position_bound_mm'], 1e-10)
        layers = {}
        for span in ops(self.plan, 'SPAN'):
            layers.setdefault(span['layer_index'], set()).add(tuple(span['mapping']['q0'][2:]))
        self.assertEqual({k: len(v) for k, v in layers.items()}, {0: 1, 1: 1})  # one level each

    def test_path_bridge_planar_reference(self):
        pp = params(0.2)
        plate = dpath.build_plate_support(engine())
        placement = tr.ModelPlacement.from_mesh(self.md)
        m19 = {op['operation_id']: op for op in self.model.operations if op['op'] == 'EXTRUDE'}
        for span in ops(self.plan, 'SPAN'):
            if span['layer_index'] != 0:
                continue
            g = m19[span['m19_operation_id']]['geometry']
            top = placement.model_to_plate(np.array([g['top_start'], g['top_end']]))
            ref = dp.evaluate_deposition_segment(
                pp, top[0], top[1], (0.0, 0.0, 1.0), plate,
                position_bound_mm=span['mapping']['position_bound_mm'],
                orientation_bound_deg=span['mapping']['orientation_error_deg'])
            self.assertEqual(ref.status, dp.ESTIMATED)
            self.assertAlmostEqual(span['volume_mm3'], ref.volume_mm3, delta=1e-12)
            self.assertAlmostEqual(span['delta_e_mm'], ref.filament_mm, delta=1e-12)

    def test_certificate_scopes_are_reported(self):
        span = ops(self.plan, 'SPAN')[0]
        pairs = [tuple(sorted(p['pair'])) + (p['reason'],)
                 for p in span['machine']['excluded_pairs']]
        self.assertIn(('build_plate', 'nozzle', 'PLANNED_CONTACT'), pairs)
        self.assertTrue(span['machine']['unchecked_components'])
        self.assertTrue(span['machine']['certificate_matches_segment'])
        self.assertEqual(span['interpolation'], m5.JOINT_LINEAR_5D)
        self.assertEqual(span['time_law'], nmb.TIME_LAW)
        later = ops(self.plan, 'SPAN')[1]['workpiece']
        self.assertEqual(later['tip_plane_prior']['status'], 'SEPARATED')
        self.assertIn('machine_frame', later['tip_plane_prior']['excluded_components'])
        self.assertEqual(sorted(later['tip_plane_prior']['covered_components']),
                         ['corexy_beam', 'head_cover', 'heater_block', 'nozzle'])
        caps = self.plan.summary['capabilities']
        self.assertTrue(caps['SIMULTANEOUS_DEPOSITION'].startswith('UNRESOLVED'))
        self.assertEqual(caps['SIMULTANEOUS_TRAVEL']['moves'], 0)


class SlopedPatchTest(unittest.TestCase):
    def test_conditional_sloped_span_on_reachable_pose(self):
        md = box([60, 60, 80.0], [0, 0, 40.0])
        seq = m18.build_sequence(md, m18.ProfileField((1.0, 0.0), (0.0, 1.0), (0.0, 0.2)),
                                 spacing_mm=0.4)
        k = 150
        prior = [npd.PathInput('prior', k, ((0.0, -5.0), (0.0, 5.0)))]
        dx = shift(seq, k, 0)[0]
        model = npd.evaluate_plan(seq, md, params(0.4), [
            npd.PathInput('span', k + 1, ((dx, -5.0), (dx, 5.0)))], prior_paths=prior)
        plan = nmb.bridge_plan(model, seq, md, params(0.4), engine())
        self.assertEqual(plan.summary['plan_status'], 'CONDITIONAL_ON_DECLARED_PRIOR')
        self.assertEqual(plan.committed[0]['kind'], 'DECLARED_PRIOR')
        span = ops(plan, 'SPAN')[0]
        self.assertEqual(span['status'], nmb.ACCEPTED, span.get('reasons'))
        g = [op for op in model.operations if op['op'] == 'EXTRUDE'][0]['geometry']
        sec = math.sqrt(1.04)
        self.assertAlmostEqual(g['bead_height_normal_mm'], 0.4 / sec, delta=1e-12)
        self.assertAlmostEqual(span['volume_mm3'], W * 0.4 / sec * 10.0, delta=1e-12)
        self.assertTrue(np.allclose(g['normal'], [-0.2 / sec, 0.0, 1 / sec], atol=1e-15))
        m = span['mapping']
        self.assertTrue(m['fixed_motors'])
        st = engine().bed.forward_kinematics(np.asarray(m['q0'][2:]))
        self.assertAlmostEqual(st.tilt_deg, math.degrees(math.atan(0.2)), delta=1e-8)
        for q, tcp in ((m['q0'], m['tcp_plate_start']), (m['q1'], m['tcp_plate_end'])):
            back = st.basis.T @ (np.array([q[0], q[1], 0.0]) - st.reference_point_world)
            self.assertLessEqual(np.linalg.norm(back - tcp), m['position_bound_mm'])
        self.assertLessEqual(min(m['q0'][2:]), 300.0)
        self.assertGreaterEqual(min(m['q0'][2:]), 7.0)


class SimultaneousMotionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.md = box([60, 60, 80.0], [0, 0, 40.0])
        cls.seq = m18.build_sequence(cls.md, m18.ProfileField(
            (1.0, 0.0), (-30.0, 0.0, 30.0), (-6.0, 0.0, -6.0)), spacing_mm=0.4)
        k = 150
        prior = [npd.PathInput('p-left', k, ((-10, -5), (-10, 5))),
                 npd.PathInput('p-right', k, ((10, -5), (10, 5)))]
        dl, dr = shift(cls.seq, k, 0)[0], shift(cls.seq, k, 1)[0]
        plan = [npd.PathInput('left', k + 1, ((-10 + dl, -5), (-10 + dl, 5))),
                npd.PathInput('right', k + 1, ((10 + dr, -5), (10 + dr, 5))),
                npd.PathInput('cross', k + 1, ((-3, 8), (3, 8)))]
        cls.model = npd.evaluate_plan(cls.seq, cls.md, params(0.4), plan, prior_paths=prior)
        cls.plan = nmb.bridge_plan(cls.model, cls.seq, cls.md, params(0.4), engine())

    def test_simultaneous_travel_without_material(self):
        travel = ops(self.plan, 'TRAVEL')[0]
        eng = engine()
        seg, motion, ok = nmb.machine_check(eng, tuple(travel['q0']), tuple(travel['q1']))
        self.assertTrue(ok)
        self.assertEqual(motion['status'], m5.NO_DETECTED_VIOLATION)
        work = nmb.workpiece_check(eng, dg.WorkpieceModel(), [], seg)
        self.assertEqual((work['status'], work['reason']), (nmb.ACCEPTED, 'NO_PRIOR_MATERIAL'))
        rep = nmb.simultaneous_motion_report(eng, travel['q0'], travel['q1'])
        self.assertTrue(rep['all_axes_move'])
        self.assertTrue(rep['interior_strictly_between_ends'])
        self.assertLessEqual(rep['slope_law_max_deviation'], 1e-15)        # = M15 law
        self.assertGreater(rep['tcp_chord_max_deviation_mm'], 1.0)          # not linear
        self.assertGreater(rep['tilt_range_deg'][1] - rep['tilt_range_deg'][0], 10.0)
        mid = rep['m14_differential_diagnostic']['0.5']
        self.assertLess(mid['max_abs_difference'], 1e-5)

    def test_rotation_with_material_is_unresolved_and_blocks(self):
        travel = ops(self.plan, 'TRAVEL')[0]
        self.assertTrue(travel['simultaneous_five_axis'])
        self.assertTrue(travel['machine']['certificate_matches_segment'])
        self.assertEqual((travel['status'], travel['workpiece']['reason']),
                         (nmb.UNRESOLVED, 'ROTATING_PLATE_NO_CONTINUOUS_BOUND'))
        spans = {op['path_id']: op['status'] for op in ops(self.plan, 'SPAN')}
        self.assertEqual((spans['left'], spans['right'], spans['cross']),
                         (nmb.ACCEPTED, nmb.BLOCKED_BY_TRAVEL, nmb.BLOCKED_BY_MODEL))
        self.assertEqual([op['status'] for op in ops(self.plan, 'KNOT_TRANSITION')],
                         [nmb.BLOCKED_TRANSITION])
        caps = self.plan.summary['capabilities']['SIMULTANEOUS_TRAVEL']
        self.assertEqual(caps, {'moves': 1, 'machine_certified': 1, 'workpiece_accepted': 0})
        self.assertEqual(self.plan.summary['plan_status'], 'PARTIAL')


class NegativeCaseTest(unittest.TestCase):
    def test_interior_violation_between_feasible_endpoints(self):
        eng = engine()
        a, b = (30.0, 200.0, 20.0, 8.0, 14.0), (390.0, 200.0, 8.0, 20.0, 14.0)
        for q in (a, b):
            self.assertTrue(nmb.machine_check(eng, q, q)[2])
        _, motion, ok = nmb.machine_check(eng, a, b)
        self.assertFalse(ok)
        self.assertEqual(motion['status'], m5.CLEARANCE_VIOLATION)
        self.assertTrue(0.0 < motion['critical_u'] < 1.0)

    def test_nonfinite_state_is_rejected(self):
        _, motion, ok = nmb.machine_check(engine(), (1.0, 2.0, 20.0, 20.0, 20.0),
                                          (math.nan, 2.0, 20.0, 20.0, 20.0))
        self.assertFalse(ok)
        self.assertEqual(motion['status'], m5.INVALID_SEGMENT)

    def test_unreachable_target_blocks_dependent_bead(self):
        md = box([30, 30, 4.0], [0, 0, 2.0])
        seq = m18.build_sequence(md, m18.ProfileField((1.0, 0.0), (0.0, 1.0), (0.0, 0.2)),
                                 spacing_mm=0.2)
        k = 12
        prior = [npd.PathInput('prior', k, ((10.0, -4.0), (10.0, 4.0)))]   # z ~ 1.5 mm
        d1 = 10.0 + shift(seq, k, 0)[0]
        d2 = d1 + shift(seq, k + 1, 0)[0]
        model = npd.evaluate_plan(seq, md, params(0.2), [
            npd.PathInput('low', k + 1, ((d1, -4.0), (d1, 4.0))),
            npd.PathInput('above', k + 2, ((d2, -4.0), (d2, 4.0)))], prior_paths=prior)
        self.assertEqual(model.summary['plan_status'], 'MODEL_ACCEPTED')
        plan = nmb.bridge_plan(model, seq, md, params(0.2), engine())
        low, above = ops(plan, 'SPAN')
        self.assertEqual((low['status'], low['reasons']),
                         (nmb.REJECTED, ['mapping:CONTOUR_UNREACHABLE']))
        self.assertEqual(above['status'], nmb.BLOCKED_BY_PREDECESSOR)
        self.assertEqual(above['missing_support'], [low['m19_operation_id']])
        self.assertEqual(plan.summary['committed_e_mm'], 0.0)

    def test_contact_is_not_certified_and_head_collision_is_proven(self):
        md = box([40, 40, 30.0], [0, 0, 15.0])
        seq = m18.build_sequence(md, m18.ProfileField.flat(), spacing_mm=0.2)
        bed = plate_bed(md)
        line = ((-5.0, 0.0), (5.0, 0.0))
        contact = npd.evaluate_plan(seq, md, params(0.2, clearance=0.0),
                                    [npd.PathInput('c', 0, line)], bases=[bed])
        span = ops(nmb.bridge_plan(contact, seq, md, params(0.2, 0.0), engine()), 'SPAN')[0]
        self.assertEqual(span['status'], nmb.UNRESOLVED)
        self.assertEqual(span['reasons'], ['clearance', 'workpiece'])
        self.assertEqual(span['workpiece']['reason'], 'PENDING_BEAD_SEPARATION_UNPROVEN')
        model = npd.evaluate_plan(seq, md, params(0.2), [
            npd.PathInput('under', 0, line), npd.PathInput('on', 1, line)], bases=[bed],
            prior_paths=[npd.PathInput('overhang', 75, line)])       # 15 mm above
        self.assertEqual(model.summary['by_status']['ACCEPTED'], 2)  # M19 accepts both
        plan = nmb.bridge_plan(model, seq, md, params(0.2), engine())
        under, on = ops(plan, 'SPAN')
        self.assertEqual((under['status'], under['workpiece']['reason']),
                         (nmb.REJECTED, 'MODEL_SOLID_INTERIORS_INTERSECT'))
        self.assertEqual(on['status'], nmb.BLOCKED_BY_PREDECESSOR)

    def test_stale_identity_and_certificate_mismatch(self):
        md = box([40, 40, 2.0], [0, 0, 1.0])
        seq = m18.build_sequence(md, m18.ProfileField.flat(), spacing_mm=0.2)
        paths = [npd.PathInput('a0', 0, ((-5, 0), (5, 0)))]
        model = npd.evaluate_plan(seq, md, params(0.2), paths, bases=[plate_bed(md)])
        eng = engine()

        def code(*args, **kw):
            with self.assertRaises(nmb.BridgeError) as ctx:
                nmb.bridge_plan(*args, **kw)
            return ctx.exception.code
        tampered = dataclasses.replace(model, operations=json.loads(json.dumps(model.operations)))
        tampered.operations[0]['delta_e_mm'] *= 2
        self.assertEqual(code(tampered, seq, md, params(0.2), eng), 'STALE_M19_MODEL')
        self.assertEqual(code(model, seq, md, params(0.2, 0.1), eng), 'STALE_M19_MODEL')
        rounded = npd.evaluate_plan(seq, md, params(0.2), paths, bases=[plate_bed(md)],
                                    policy=npd.DepositionPolicy(
                                        cross_section_model='ROUNDED_RECTANGULAR_V1'))
        self.assertEqual(code(rounded, seq, md, params(0.2), eng), 'UNSUPPORTED_CROSS_SECTION')
        self.assertEqual(code(model, seq, md, params(0.2), eng,
                              tr.ModelPlacement((0.0, 0.0, 0.0), 2.0)), 'INVALID_INPUT')
        self.assertEqual(code(model, seq, md, params(0.2), eng,
                              policy=nmb.BridgePolicy(max_operations=0)), 'INVALID_PARAMETER')
        two = npd.evaluate_plan(seq, md, params(0.2), paths + [
            npd.PathInput('b0', 0, ((-5, 3), (5, 3)))], bases=[plate_bed(md)])
        self.assertEqual(code(two, seq, md, params(0.2), eng,
                              policy=nmb.BridgePolicy(max_operations=2)), 'BUDGET_EXHAUSTED')
        plan = nmb.bridge_plan(model, seq, md, params(0.2), eng)
        span = ops(plan, 'SPAN')[0]
        span['machine']['certificate']['rule'] = m5.POSE_LINEAR_5D
        plan.content_sha256 = nmb._sha({'identity': plan.identity,
                                        'operations': plan.operations})
        with self.assertRaises(nmb.BridgeError) as ctx:
            nmb.verify_bridge_plan(plan, eng)
        self.assertEqual(ctx.exception.code, 'CERTIFICATE_MISMATCH')
        plan.identity['machine'] = {**plan.identity['machine'], 'engine_sha256': '0' * 64}
        plan.content_sha256 = nmb._sha({'identity': plan.identity,
                                        'operations': plan.operations})
        with self.assertRaises(nmb.BridgeError) as ctx:
            nmb.verify_bridge_plan(plan, eng)
        self.assertEqual(ctx.exception.code, 'STALE_BRIDGE_PLAN')
        with self.assertRaises(nmb.BridgeError) as ctx:
            nmb.bridge_plan(two, seq, md, params(0.2), eng, policy=nmb.BridgePolicy(
                limits=dpath.ContinuityLimits(max_segments=2)))
        self.assertEqual(ctx.exception.code, 'BUDGET_EXHAUSTED')


class TorusReplayTest(unittest.TestCase):
    def test_partial_window_every_operation_accounted(self):
        before = hashlib.sha256(TORUS.read_bytes()).hexdigest()
        md = rps.prepare_mesh(load_stl(TORUS))
        dome = m18.ProfileField((1.0, 0.0), (-40.0, -4.0, 4.0, 40.0), (-10.8, 0.0, 0.0, -10.8))
        seq = m18.build_sequence(md, dome, spacing_mm=0.4)
        paths, _ = npd.section_inset_paths(seq, [0, 1, 2, 3], W)
        bed = dp.FlatSupport(float(md.bounds[0, 2]), (-100.0, -100.0, 100.0, 100.0),
                             'model-bed (z_min plane)')
        model = npd.evaluate_plan(seq, md, params(0.4), paths, bases=[bed])
        baseline = json.loads(M19_EVIDENCE.read_text(encoding='utf-8'))['real_stl_torus']
        self.assertEqual(model.content_sha256, baseline['content_sha256'])   # M19 baseline
        plan = nmb.bridge_plan(model, seq, md, params(0.4), engine())
        counts = plan.summary['operations']
        self.assertEqual(counts['SPAN:BLOCKED_BY_MODEL'], 206)
        self.assertEqual(counts['SPAN:ACCEPTED'], 12)
        self.assertEqual(counts['KNOT_TRANSITION:BLOCKED_TRANSITION'], 32)
        self.assertEqual(counts['M19_TRAVEL:SUPERSEDED'], 7)
        self.assertEqual(sum(v for k, v in counts.items() if k.startswith('SPAN:')), 218)
        self.assertEqual(plan.summary['plan_status'], 'PARTIAL')
        self.assertEqual(plan.summary['committed_e_mm'], model.summary['committed_e_mm'])
        for op in ops(plan, 'SPAN'):
            if op['status'] == nmb.BLOCKED_BY_MODEL:
                self.assertTrue(op['reasons'])
        for op in ops(plan, 'TRAVEL'):
            self.assertEqual((op['status'], op['delta_e_mm'], op['plate_rotates']),
                             (nmb.ACCEPTED, 0.0, False))
        self.assertEqual(hashlib.sha256(TORUS.read_bytes()).hexdigest(), before)


CHILD_CASES = ('HorizontalStackTest', 'SlopedPatchTest', 'SimultaneousMotionTest',
               'NegativeCaseTest', 'TorusReplayTest')


class ActiveNonplanarMotionTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_nonplanar_motion(self):
        cp.verify_child(self, __file__, timeout=1200)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveNonplanarMotionTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveNonplanarMotionTests, CHILD_CASES)
