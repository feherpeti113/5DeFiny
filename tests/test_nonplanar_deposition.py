"""TASK-MATH-19: chronological multilayer deposition model on M18 nonplanar layers.

Expected values are closed-form (slab algebra, plane geometry, M06 formulas written out)
or come from independent reference code (PATH-BRIDGE flat-support process model, the M18
exact distance, an independent point-in-polygon test); never only from the new kernel.
"""

import hashlib
import math
from pathlib import Path
import sys
import unittest

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
TORUS = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models' / 'demo_torus.stl'

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    import numpy as np
    import trimesh
    from core.mesh_io import load_stl
    from core.slicing import deposition_process as dp
    from core.slicing import nonplanar_deposition as npd
    from core.slicing import nonplanar_layers as m18
    from core.slicing import reference_plane_slicing as rps

W, FIL = 0.4, 1.75
A_FIL = math.pi * (FIL / 2.0) ** 2
REL = 1e-12


def box(size, centre):
    mesh = trimesh.creation.box(size)
    mesh.apply_translation(centre)
    return rps.prepare_mesh(mesh)


def params(height, clearance=0.0, width=W):
    return dp.ProcessParams(nozzle_diameter_mm=0.4, extrusion_width_mm=width,
                            layer_height_mm=height, filament_diameter_mm=FIL,
                            tip_clearance_mm=clearance)


def tilted(slope):
    return m18.ProfileField((1.0, 0.0), (0.0, 1.0), (0.0, slope))


def ridge(slope=0.5, half=15.0):
    return m18.ProfileField((1.0, 0.0), (-half, 0.0, half), (-slope * half, 0.0, -slope * half))


def extrudes(model):
    return [op for op in model.operations if op['op'] == 'EXTRUDE']


def stack_shift(seq, k, patch):
    """XY shift of a path on layer k + 1 whose bottom face equals the top face of the
    same path on layer k (normal stacking): (b_(k+1) − s_k)/sec − (b_(k+1) − s_(k+1))/sec
    along n_xy – written out from the slab definition."""
    profile = seq.profile
    s0, s1 = seq.layers[k].offset_mm, seq.layers[k + 1].offset_mm
    sec = math.sqrt(1 + profile.slopes[patch] ** 2)
    return (s1 - s0) / sec * np.asarray(profile.normal(patch))[:2]


def point_in_rings(point, rings):
    """Independent even-odd test (half-open crossing rule, plain Python)."""
    x, y = point
    inside = False
    for ring in rings:
        n = len(ring)
        for i in range(n):
            (x0, y0), (x1, y1) = ring[i], ring[(i + 1) % n]
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                inside = not inside
    return inside


class SlabThicknessTest(unittest.TestCase):
    def test_partial_slab_and_unequal_centre_spacing(self):
        seq = m18.build_sequence(box([20, 20, 1.0], [0, 0, 0.5]), m18.ProfileField.flat(),
                                 spacing_mm=0.3)
        rows = npd.thickness_table(seq)
        self.assertEqual(len(rows), 4)                       # ceil(1.0 / 0.3)
        for row, h, centre in zip(rows, (0.3, 0.3, 0.3, 0.1), (0.15, 0.45, 0.75, 0.95)):
            self.assertAlmostEqual(row['slab_thickness_mm'], h, delta=1e-12)
            self.assertAlmostEqual(row['centre_s_mm'], centre, delta=1e-12)
        for a, b in zip(rows, rows[1:]):
            self.assertEqual(a['upper_s_mm'], b['lower_s_mm'])     # one shared float boundary
        spacing = [r['centre_spacing_to_next_mm'] for r in rows[:-1]]
        self.assertAlmostEqual(spacing[2], 0.2, delta=1e-12)       # (h_2 + h_3) / 2
        self.assertNotAlmostEqual(spacing[2], rows[3]['slab_thickness_mm'], delta=1e-6)
        self.assertNotAlmostEqual(spacing[2], rows[2]['slab_thickness_mm'], delta=1e-6)
        self.assertTrue(rows[3]['m01_partial_branch'])
        self.assertAlmostEqual(rows[3]['thickness_ratio_to_nominal'], 1 / 3, delta=1e-12)

    def test_normal_thickness_is_patch_local(self):
        seq = m18.build_sequence(box([10, 10, 2.0], [0, 0, 1.0]), tilted(0.5), spacing_mm=0.2)
        row = npd.thickness_table(seq)[10]
        self.assertAlmostEqual(row['normal_thickness_by_patch_mm']['0'],
                               row['slab_thickness_mm'] / math.sqrt(1.25), delta=1e-15)
        self.assertAlmostEqual(0.2 / math.sqrt(1.25), 0.1788854382, delta=1e-10)

    def test_near_valley_knot_distance_counterexample(self):
        m, delta_s = 0.5, 0.4
        valley = m18.ProfileField((1.0, 0.0), (-10.0, 0.0, 10.0), (5.0, 0.0, 5.0))
        ridge_field = m18.ProfileField((1.0, 0.0), (-10.0, 0.0, 10.0), (-5.0, 0.0, -5.0))
        cos, sin = 1 / math.sqrt(1 + m * m), m / math.sqrt(1 + m * m)
        local = delta_s * cos
        limit = delta_s * sin * cos                     # foot leaves the patch below this
        for d in (0.0, 0.25 * limit, 0.75 * limit):
            p = np.array([[d, 0.0, m * d]])             # on S_k (s_k = 0) of the valley
            exact = math.hypot(d, delta_s - m * d)      # nearest point = knot vertex of S_k+1
            got = float(m18.distance_to_surface(valley, p, delta_s)[0])
            self.assertAlmostEqual(got, exact, delta=1e-12)
            self.assertGreater(got, local + 1e-6)       # local plane formula fails here
        far = np.array([[2.0, 0.0, 2.0 * m]])
        self.assertAlmostEqual(float(m18.distance_to_surface(valley, far, delta_s)[0]), local,
                               delta=1e-12)
        near_ridge = np.array([[-0.05, 0.0, -0.05 * m]])
        self.assertAlmostEqual(float(m18.distance_to_surface(ridge_field, near_ridge,
                                                             delta_s)[0]), local, delta=1e-12)

    def test_explicit_offsets_have_no_slab(self):
        seq = m18.build_sequence(box([10, 10, 2.0], [0, 0, 1.0]), m18.ProfileField.flat(),
                                 offsets=[0.5, 1.0])
        with self.assertRaises(npd.DepositionError) as ctx:
            npd.slab_table(seq)
        self.assertEqual(ctx.exception.code, 'SLAB_UNDEFINED')


class AnalyticBeadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.md = box([30, 30, 4.0], [0, 0, 2.0])
        cls.seq = m18.build_sequence(cls.md, tilted(0.5), spacing_mm=0.2)
        cls.k = 42                                      # centre s = -7.5 + 42.5 * 0.2 = 1.0

    def evaluate(self, paths, clearance=0.1, prior=()):
        return npd.evaluate_plan(self.seq, self.md, params(0.2, clearance), paths,
                                 prior_paths=prior)

    def test_task_example_volume_e_and_frame(self):
        k = self.k
        prior = [npd.PathInput('below', k - 1, ((0.0, -5.0), (0.0, 5.0)))]
        shift = stack_shift(self.seq, k - 1, 0)
        path = npd.PathInput('p', k, ((shift[0], -5.0), (shift[0], 5.0)))
        op = extrudes(self.evaluate([path], prior=prior))[0]
        g = op['geometry']
        self.assertEqual(op['status'], npd.ACCEPTED, op.get('reasons'))
        self.assertAlmostEqual(g['length_mm'], 10.0, delta=1e-12)     # horizontal in-plane
        self.assertAlmostEqual(g['bead_height_normal_mm'], 0.1788854382, delta=1e-10)
        self.assertAlmostEqual(op['volume_mm3'], 0.7155417528, delta=1e-9)
        self.assertAlmostEqual(op['delta_e_mm'], 0.7155417528 / A_FIL, delta=1e-9)
        sec = math.sqrt(1.25)
        n = np.array([-0.5, 0.0, 1.0]) / sec
        self.assertTrue(np.allclose(g['normal'], n, atol=1e-15))
        t, b = np.array(g['tangent']), np.array(g['across'])
        self.assertTrue(np.allclose([t @ n, b @ n, t @ b], 0.0, atol=1e-15))
        s_k = self.seq.layers[k].offset_mm
        c0 = np.array(g['centre_start'])
        self.assertEqual(c0[0], shift[0])                              # input XY kept
        self.assertAlmostEqual(c0[2], 0.5 * shift[0] + s_k, delta=1e-15)
        top, tcp = np.array(g['top_start']), np.array(g['tcp_start'])
        upper = s_k + 0.1                                              # b_(k+1) nominal
        self.assertAlmostEqual(top[2] - 0.5 * top[0], upper, delta=1e-12)   # top on σ = b_(k+1)
        self.assertTrue(np.allclose(tcp - top, 0.1 * n, atol=1e-15))         # clearance along n
        self.assertTrue(np.allclose(top - c0, 0.5 * g['bead_height_normal_mm'] * n,
                                    atol=1e-12))

    def test_three_d_length_not_parameter_length(self):
        k = self.k
        path = npd.PathInput('up', k, ((-2.0, 0.0), (2.0, 0.0)))     # up the slope
        op = extrudes(self.evaluate([path]))[0]
        g = op['geometry']
        self.assertAlmostEqual(g['param_length_mm'], 4.0, delta=1e-15)
        self.assertAlmostEqual(g['length_mm'], 4.0 * math.sqrt(1.25), delta=1e-12)
        self.assertAlmostEqual(op['volume_mm3'], W * 0.2 / math.sqrt(1.25)
                               * 4.0 * math.sqrt(1.25), delta=1e-12)

    def test_planar_reduction_matches_path_bridge_process_model(self):
        md = box([20, 20, 1.0], [0, 0, 0.5])
        seq = m18.build_sequence(md, m18.ProfileField.flat(), spacing_mm=0.2)
        bed = dp.FlatSupport(0.0, (-50.0, -50.0, 50.0, 50.0), 'bed')
        pp = params(0.2, clearance=0.05)
        model = npd.evaluate_plan(seq, md, pp, [npd.PathInput('a', 0, ((-5, 1), (5, 1)))],
                                  bases=[bed])
        op = extrudes(model)[0]
        g = op['geometry']
        self.assertEqual(op['status'], npd.ACCEPTED)
        reference = dp.evaluate_deposition_segment(pp, g['top_start'], g['top_end'],
                                                   (0.0, 0.0, 1.0), bed, position_bound_mm=0.0,
                                                   orientation_bound_deg=0.0)
        self.assertEqual(reference.status, dp.ESTIMATED)
        self.assertAlmostEqual(op['volume_mm3'], reference.volume_mm3,
                               delta=REL * reference.volume_mm3)
        self.assertAlmostEqual(op['delta_e_mm'], reference.filament_mm,
                               delta=REL * reference.filament_mm)
        self.assertAlmostEqual(op['volume_mm3'], W * 0.2 * 10.0, delta=1e-12)
        gap = g['tcp_start'][2] - bed.z_mm                    # nominal height + clearance
        self.assertAlmostEqual(gap, reference.planned_height_mm[0] + pp.tip_clearance_mm,
                               delta=1e-12)
        self.assertLessEqual(reference.tip_gap_from_support_mm[0], gap)
        self.assertEqual(g['normal'], [0.0, 0.0, 1.0])
        self.assertEqual(g['bead_height_normal_mm'], g['slab_thickness_mm'])

    def test_travel_and_transition_carry_no_material(self):
        k = self.k
        model = self.evaluate([npd.PathInput('a', k, ((0, -5), (0, -1))),
                               npd.PathInput('b', k, ((0, 1), (0, 5)))])
        travel = [op for op in model.operations if op['op'] == 'TRAVEL']
        self.assertEqual(len(travel), 1)
        self.assertEqual((travel[0]['delta_e_mm'], travel[0]['volume_mm3']), (0.0, 0.0))
        self.assertEqual(travel[0]['e_start_mm'], travel[0]['e_end_mm'])
        self.assertEqual(travel[0]['status'], npd.NOT_EVALUATED)


class HistoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.md = box([20, 20, 1.0], [0, 0, 0.5])
        cls.seq = m18.build_sequence(cls.md, m18.ProfileField.flat(), spacing_mm=0.2)
        cls.bed = dp.FlatSupport(0.0, (-50.0, -50.0, 50.0, 50.0), 'bed')

    def run_plan(self, paths, clearance=0.0, prior=(), bases=None, **kw):
        return npd.evaluate_plan(self.seq, self.md, params(0.2, clearance), paths,
                                 bases=(self.bed,) if bases is None else bases,
                                 prior_paths=prior, **kw)

    @staticmethod
    def line(name, k, y=0.0, x0=-5.0, x1=5.0):
        return npd.PathInput(name, k, ((x0, y), (x1, y)))

    def test_supported_stack_without_reset_across_layers(self):
        model = self.run_plan([self.line('l0', 0), self.line('l1', 1), self.line('l2', 2)])
        ops = extrudes(model)
        self.assertEqual([op['status'] for op in ops], [npd.ACCEPTED] * 3)
        self.assertEqual([op['checks']['support']['candidates'][0][0] for op in ops],
                         ['BASE', 'BEAD', 'BEAD'])
        per = W * 0.2 * 10.0 / A_FIL
        self.assertAlmostEqual(model.summary['committed_e_mm'], 3 * per, delta=1e-12)
        self.assertEqual([op['e_end_mm'] > op['e_start_mm'] for op in ops], [True] * 3)
        self.assertEqual(model.summary['committed_beads'], 3)
        self.assertEqual(model.summary['plan_status'], 'MODEL_ACCEPTED')

    def test_overhang_and_gap_are_unsupported(self):
        model = self.run_plan([self.line('l0', 0), self.line('half', 1, y=0.25),
                               self.line('gap', 1, y=3.0)])
        ops = extrudes(model)
        half, gap = ops[1]['checks']['support'], ops[2]['checks']['support']
        self.assertEqual((half['status'], half['reason']), (npd.REJECTED, 'PARTIAL_SUPPORT'))
        self.assertAlmostEqual(half['covered_fraction'], (W - 0.25) / W, delta=1e-12)
        self.assertEqual((gap['status'], gap['reason']),
                         (npd.REJECTED, 'NO_PRIOR_MATERIAL_BELOW'))
        self.assertEqual(model.summary['committed_beads'], 1)
        self.assertEqual(model.summary['plan_status'], 'PARTIAL')

    def test_wrong_order_and_no_future_support(self):
        model = self.run_plan([self.line('upper', 1), self.line('lower', 0)])
        upper, lower = extrudes(model)
        self.assertEqual(upper['checks']['support']['reason'], 'NO_PRIOR_MATERIAL_BELOW')
        self.assertEqual(upper['status'], npd.REJECTED)
        self.assertEqual(lower['status'], npd.ACCEPTED)
        self.assertEqual(lower['order_flag'], 'LAYER_ORDER_DECREASES')
        self.assertEqual(model.summary['committed_beads'], 1)
        self.assertNotEqual(model.summary['plan_status'], 'MODEL_ACCEPTED')

    def test_nozzle_contact_is_not_penetration(self):
        contact = extrudes(self.run_plan([self.line('l0', 0)], clearance=0.0))[0]['checks']['tip']
        self.assertEqual((contact['status'], contact['reason'], contact['own_bead_top']),
                         (npd.ACCEPTED, 'DEPOSITION_CONTACT', True))
        side = extrudes(self.run_plan([self.line('l0', 0), self.line('n', 0, y=W)]))[1]
        self.assertEqual(side['status'], npd.ACCEPTED)
        self.assertEqual(side['checks']['material']['touching'], 1)
        self.assertEqual(side['checks']['tip']['prior_contact'], [])   # TCP is w/2 away
        prior = [self.line('above', 1)]               # declared material already ABOVE
        op = extrudes(self.run_plan([self.line('under', 0)], clearance=0.05, prior=prior))[0]
        self.assertEqual((op['checks']['tip']['status'], op['checks']['tip']['reason']),
                         (npd.REJECTED, 'TIP_PENETRATION'))
        self.assertEqual(op['checks']['material']['reason'], 'NO_INTERIOR_OVERLAP')
        self.assertEqual(op['status'], npd.REJECTED)

    def test_material_conflict_and_joint_exemption(self):
        model = self.run_plan([self.line('a', 0), self.line('again', 0, x0=-2.0, x1=2.0)])
        again = extrudes(model)[1]
        self.assertEqual(again['checks']['material']['reason'], 'MATERIAL_CONFLICT')
        corner = npd.PathInput('L', 0, ((-5.0, -5.0), (0.0, -5.0), (0.0, 0.0)))
        first, second = extrudes(self.run_plan([corner]))
        self.assertEqual((first['status'], second['status']), (npd.ACCEPTED, npd.ACCEPTED))
        self.assertEqual(second['checks']['material']['joint_overlap_exempt'],
                         [first['operation_id']])
        self.assertEqual(second['checks']['tip']['prior_contact'], [first['operation_id']])

    def test_first_layer_rules(self):
        md = box([30, 30, 4.0], [0, 0, 2.0])
        seq = m18.build_sequence(md, tilted(0.5), spacing_mm=0.2)
        first = [npd.PathInput('slope0', 0, ((14.0, -3.0), (14.0, 3.0)))]
        low = dp.FlatSupport(-1.0, (-50.0, -50.0, 50.0, 50.0), 'low-bed')
        op = extrudes(npd.evaluate_plan(seq, md, params(0.2), first, bases=[low]))[0]
        self.assertEqual((op['checks']['support']['status'], op['checks']['support']['reason']),
                         (npd.UNRESOLVED, 'NONPLANAR_FIRST_LAYER'))
        self.assertGreater(min(op['checks']['support']['min_gap_to_bases_mm']), 0.0)
        # the sloped slab-0 bottom z = 0.5 x - 7.5 dips below a bed at z = 0
        op = extrudes(npd.evaluate_plan(seq, md, params(0.2), first, bases=[self.bed]))[0]
        self.assertEqual(op['checks']['support']['reason'], 'BASE_PENETRATION')
        flat = extrudes(self.run_plan([self.line('l0', 0)], bases=()))[0]
        self.assertEqual(flat['checks']['support']['reason'], 'NO_DECLARED_BED')
        high = dp.FlatSupport(0.1, (-50.0, -50.0, 50.0, 50.0), 'raised-bed')
        pen = extrudes(self.run_plan([self.line('l0', 0)], bases=(high,)))[0]
        self.assertEqual(pen['checks']['support']['reason'], 'BASE_PENETRATION')


class KnotFixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.md = box([30, 30, 4.0], [0, 0, 2.0])
        cls.seq = m18.build_sequence(cls.md, ridge(), spacing_mm=0.2)
        cls.k = 20

    def test_per_patch_interior_deposition_and_blocked_transition(self):
        k = self.k
        prior, plan = [], []
        for name, x, patch in (('left', -5.0, 0), ('right', 5.0, 1)):
            prior.append(npd.PathInput('p-' + name, k, ((x, -4.0), (x, 4.0))))
            dx = stack_shift(self.seq, k, patch)[0]
            plan.append(npd.PathInput(name, k + 1, ((x + dx, -4.0), (x + dx, 4.0))))
        plan.append(npd.PathInput('cross', k + 1, ((-3.0, 8.0), (3.0, 8.0))))
        model = npd.evaluate_plan(self.seq, self.md, params(0.2), plan, prior_paths=prior)
        ops = extrudes(model)
        left, right = ops[0], ops[1]
        self.assertEqual((left['status'], right['status']), (npd.ACCEPTED, npd.ACCEPTED))
        self.assertEqual((left['patch'], right['patch']), (0, 1))
        sec = math.sqrt(1.25)
        self.assertTrue(np.allclose(left['geometry']['normal'], [-0.5 / sec, 0, 1 / sec]))
        self.assertTrue(np.allclose(right['geometry']['normal'], [0.5 / sec, 0, 1 / sec]))
        cross = [op for op in ops if op['path_id'] == 'cross']
        self.assertEqual(len(cross), 2)                               # split at the knot
        self.assertEqual(cross[0]['geometry']['centre_end'][0], 0.0)  # mandatory knot point
        self.assertEqual(cross[1]['geometry']['centre_start'][0], 0.0)
        self.assertEqual({op['checks']['slab']['reason'] for op in cross},
                         {'KNOT_CROSSING_UNRESOLVED'})
        transition = [op for op in model.operations if op['op'] == 'KNOT_TRANSITION']
        self.assertEqual(len(transition), 1)
        self.assertEqual((transition[0]['status'], transition[0]['reason']),
                         (npd.UNRESOLVED, 'TRANSITION_UNVALIDATED'))
        self.assertAlmostEqual(transition[0]['normal_jump_deg'],
                               math.degrees(2 * math.atan(0.5)), delta=1e-9)
        self.assertEqual(transition[0]['delta_e_mm'], 0.0)
        self.assertEqual(model.summary['plan_status'], 'PARTIAL')
        self.assertEqual(model.summary['knot_transitions_blocked'], 1)

    def test_closed_ring_records_every_knot_crossing(self):
        ring = npd.PathInput('ring', self.k, ((0.0, -2.0), (2.0, -2.0), (2.0, 2.0), (0.0, 2.0),
                                              (-2.0, 2.0), (-2.0, -2.0)), closed=True)
        model = npd.evaluate_plan(self.seq, self.md, params(0.2), [ring])
        transitions = [op for op in model.operations if op['op'] == 'KNOT_TRANSITION']
        self.assertEqual([(t['from_patch'], t['to_patch']) for t in transitions],
                         [(1, 0), (0, 1)])                       # (0, 2) and the closure
        self.assertEqual(transitions[1]['at_xy'], [0.0, -2.0])
        self.assertEqual([op['patch'] for op in extrudes(model)], [1, 1, 1, 0, 0, 0])
        self.assertNotEqual(model.summary['plan_status'], 'MODEL_ACCEPTED')

    def test_path_along_knot_line_is_unresolved(self):
        model = npd.evaluate_plan(self.seq, self.md, params(0.2), [
            npd.PathInput('on', self.k, ((0.0, -3.0), (0.0, 3.0)))])
        op = extrudes(model)[0]
        self.assertEqual((op['status'], op['reasons']), (npd.UNRESOLVED, ['PATH_ON_KNOT_LINE']))


class InputBudgetDeterminismTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.md = box([20, 20, 1.0], [0, 0, 0.5])
        cls.seq = m18.build_sequence(cls.md, m18.ProfileField.flat(), spacing_mm=0.2)
        cls.bed = dp.FlatSupport(0.0, (-50.0, -50.0, 50.0, 50.0), 'bed')

    def code(self, *args, **kw):
        with self.assertRaises(npd.DepositionError) as ctx:
            npd.evaluate_plan(*args, **kw)
        return ctx.exception.code

    def test_invalid_and_nonfinite_inputs_are_refused(self):
        good = [npd.PathInput('a', 0, ((0, 0), (1, 0)))]
        seq, md, pp = self.seq, self.md, params(0.2)
        self.assertEqual(self.code(seq, md, pp, [npd.PathInput('n', 0, ((0, 0), (math.nan, 0)))]),
                         'INVALID_INPUT')
        self.assertEqual(self.code(seq, md, pp, [npd.PathInput('z', 0, ((0, 0), (0, 0)))]),
                         'INVALID_INPUT')
        self.assertEqual(self.code(seq, md, pp, [npd.PathInput('k', 9, ((0, 0), (1, 0)))]),
                         'INVALID_INPUT')
        self.assertEqual(self.code(seq, md, pp, good + good), 'INVALID_INPUT')
        self.assertEqual(self.code(seq, md, dp.ProcessParams(layer_height_mm=0.2), good),
                         'INVALID_PROCESS')
        self.assertEqual(self.code(seq, md, params(0.2, clearance=math.inf), good),
                         'INVALID_PROCESS')
        self.assertEqual(self.code(seq, md, params(0.25), good), 'PROCESS_SPACING_MISMATCH')
        self.assertEqual(self.code(seq, box([20, 20, 1.0], [0, 0, 0.6]), pp, good),
                         'MODEL_IDENTITY_MISMATCH')
        self.assertEqual(self.code(seq, md, pp, good, policy=npd.DepositionPolicy(
            numeric_margin_mm=math.nan)), 'INVALID_PARAMETER')
        self.assertEqual(self.code(seq, md, pp, good, bases=[(0.0, 0.0)]), 'INVALID_INPUT')

    def test_budget_exhaustion(self):
        paths = [npd.PathInput('a', 0, ((-5, 0), (0, 0), (5, 0)))]
        self.assertEqual(self.code(self.seq, self.md, params(0.2), paths,
                                   policy=npd.DepositionPolicy(max_operations=1)),
                         'BUDGET_EXHAUSTED')
        diagonal = [npd.PathInput('l0', 0, ((-5, 0), (5, 0))),
                    npd.PathInput('l1', 1, ((-3, 0.25), (7, 0.25)))]     # L-shaped residual
        model = npd.evaluate_plan(self.seq, self.md, params(0.2), diagonal, bases=[self.bed],
                                  policy=npd.DepositionPolicy(max_support_pieces=1))
        support = extrudes(model)[1]['checks']['support']
        self.assertEqual((support['status'], support['reason']),
                         (npd.UNRESOLVED, 'BUDGET_EXHAUSTED'))

    def test_determinism_and_unchanged_geometry(self):
        mesh = trimesh.creation.box([20, 20, 1.0])
        mesh.apply_translation([0, 0, 0.5])
        vertices, faces = mesh.vertices.copy(), mesh.faces.copy()
        paths = [npd.PathInput('l0', 0, ((-5.0, 0.3), (5.0, 0.3))),
                 npd.PathInput('l1', 1, ((-5.0, 0.3), (5.0, 0.3)))]
        a = npd.evaluate_plan(self.seq, self.md, params(0.2), paths, bases=[self.bed])
        b = npd.evaluate_plan(self.seq, self.md, params(0.2), paths, bases=[self.bed])
        self.assertEqual((a.plan_id, a.content_sha256), (b.plan_id, b.content_sha256))
        permuted = trimesh.Trimesh(vertices, faces[::-1], process=False)
        md2 = rps.prepare_mesh(permuted)
        seq2 = m18.build_sequence(md2, m18.ProfileField.flat(), spacing_mm=0.2)
        c = npd.evaluate_plan(seq2, md2, params(0.2), paths, bases=[self.bed])
        self.assertNotEqual(a.plan_id, c.plan_id)                     # mesh representation
        keep = ('op', 'status', 'reasons', 'geometry', 'delta_e_mm', 'e_end_mm', 'volume_mm3')
        self.assertEqual([{k: op.get(k) for k in keep} for op in a.operations],
                         [{k: op.get(k) for k in keep} for op in c.operations])
        self.assertTrue(np.array_equal(mesh.vertices, vertices))
        self.assertTrue(np.array_equal(mesh.faces, faces))
        for op in extrudes(a):
            self.assertEqual(op['geometry']['centre_start'][:2], [-5.0, 0.3])
            self.assertEqual(op['geometry']['centre_end'][:2], [5.0, 0.3])


class RealStlTest(unittest.TestCase):
    """demo_torus through the opt-in adapter: supported and unresolved portions."""

    def test_torus_supported_and_unresolved_portions(self):
        before = hashlib.sha256(TORUS.read_bytes()).hexdigest()
        md = rps.prepare_mesh(load_stl(TORUS))
        z_min = float(md.bounds[0, 2])
        dome = m18.ProfileField((1.0, 0.0), (-40.0, -4.0, 4.0, 40.0), (-10.8, 0.0, 0.0, -10.8))
        seq = m18.build_sequence(md, dome, spacing_mm=0.4)
        paths, report = npd.section_inset_paths(seq, [0, 1, 2], W)
        self.assertEqual({r['status'] for r in report}, {'PATHS'})
        bed = dp.FlatSupport(z_min, (-100.0, -100.0, 100.0, 100.0), 'model-bed')
        model = npd.evaluate_plan(seq, md, params(0.4, clearance=0.05), paths, bases=[bed])
        ops = extrudes(model)
        accepted = [op for op in ops if op['status'] == npd.ACCEPTED]
        self.assertTrue(accepted)
        self.assertNotEqual(model.summary['plan_status'], 'MODEL_ACCEPTED')
        self.assertGreater(model.summary['knot_transitions_blocked'], 0)
        rings = {k: [c.xy.tolist() for c in seq.layers[k].contours] for k in (0, 1, 2)}
        total_e = 0.0
        for op in accepted:
            g = op['geometry']
            self.assertEqual((op['layer_index'], op['patch']), (0, 1))     # flat band on bed
            self.assertEqual(op['checks']['support']['candidates'], [['BASE', 'model-bed']])
            c0, c1 = np.array(g['centre_start']), np.array(g['centre_end'])
            length = float(np.linalg.norm(c1 - c0))
            self.assertAlmostEqual(op['volume_mm3'], W * 0.4 * length, delta=1e-12)
            total_e += op['delta_e_mm']
            # independent containment sample of the prism footprint in the section region
            t, b = np.array(g['tangent']), np.array(g['across'])
            for lam in np.linspace(0.0, 1.0, 5):
                for beta in (-0.5 * W, 0.0, 0.5 * W):
                    p = c0 + lam * (c1 - c0) + beta * b * (1 - 1e-9)
                    self.assertTrue(point_in_rings(p[:2], rings[0]))
        self.assertAlmostEqual(model.summary['committed_e_mm'], total_e, delta=1e-12)
        reasons = {r for op in ops for r in op.get('reasons', [])}
        self.assertLessEqual(reasons, {'slab:KNOT_CROSSING_UNRESOLVED', 'support:BASE_PENETRATION',
                                       'support:NO_PRIOR_MATERIAL_BELOW',
                                       'support:PARTIAL_SUPPORT'})
        self.assertEqual(model.summary['layer_order_violations'], [])
        self.assertEqual(model.summary['travel_e_mm'], 0.0)
        self.assertEqual(hashlib.sha256(TORUS.read_bytes()).hexdigest(), before)


CHILD_CASES = ('SlabThicknessTest', 'AnalyticBeadTest', 'HistoryTest', 'KnotFixtureTest',
               'InputBudgetDeterminismTest', 'RealStlTest')


class ActiveNonplanarDepositionTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_nonplanar_deposition(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveNonplanarDepositionTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveNonplanarDepositionTests, CHILD_CASES)
