"""EVOLVE-02B – contour-bound E = 0 travel planning (evolve_layer_travel)."""
import copy
import json
import math
import unittest

import numpy as np

try:
    from . import evolve_layer_travel as lt
except ImportError:  # unittest discovery from this directory
    import evolve_layer_travel as lt

ep, rls, rps, m5 = lt.ep, lt.rls, lt.rps, lt.m5
_ENG = {}


def engine():
    if 'e' not in _ENG:
        _ENG['e'] = m5.engine_for()
    return _ENG['e']


def box_mesh(size=(20.0, 20.0, 10.0)):
    import trimesh
    m = trimesh.creation.box(list(size))
    m.apply_translation([0.0, 0.0, size[2] / 2.0])
    return rps.prepare_mesh(m)


def box_sequence(params=None):
    md = box_mesh()
    params = params or rls.SequenceParams(mode=rls.S0_PLANAR_XY, step_mm=2.0)
    seq = rls.generate_sequence(md, 'mdl-test-box', params)
    rls.validate_sequence(seq, md)
    return seq, md


def box_problem(width=3):
    eng = engine()
    seq, md = box_sequence()
    pl = lt.ModelPlacement.from_mesh(md)
    mapper = lt.ContourMapper(eng)
    w = lt.find_window(seq, mapper, pl, width)
    model = {'name': 'box', 'mesh_sha256': lt.mesh_sha256(md), 'model_id': 'mdl-test-box'}
    return lt.build_layer_travel_problem('box_S0', eng, mapper, md, model, seq, w,
                                         placement=pl), seq, md, pl


class PlacementAndOrientation(unittest.TestCase):
    def test_placement_is_bbox_xy_centre_and_lowest_vertex(self):
        md = box_mesh()
        pl = lt.ModelPlacement.from_mesh(md)
        self.assertAlmostEqual(pl.offset[0], 0.0, places=12)
        self.assertAlmostEqual(pl.offset[2], 0.0, places=12)
        p = np.array([[3.0, -4.0, 7.5]])
        np.testing.assert_allclose(pl.plate_to_model(pl.model_to_plate(p)), p, atol=0)
        self.assertEqual(pl.to_json()['kind'], 'TRANSLATION_ONLY')

    def test_level_layer_gives_level_plate(self):
        o = lt.solve_plate_orientation(engine().bed, (0.0, 0.0, 1.0))
        self.assertEqual(o['status'], lt.MAPPED)
        self.assertLessEqual(o['residual_deg'], lt.ORI_TOL_DEG)
        self.assertAlmostEqual(o['tilt_deg'], 0.0, places=12)

    def test_tilted_layer_is_turned_onto_the_tool_axis(self):
        t = math.radians(10.0)
        n = (math.sin(t) * math.cos(math.radians(40)), math.sin(t) * math.sin(math.radians(40)),
             math.cos(t))
        o = lt.solve_plate_orientation(engine().bed, n)
        self.assertEqual(o['status'], lt.MAPPED)
        self.assertLessEqual(o['residual_deg'], lt.ORI_TOL_DEG)
        self.assertAlmostEqual(o['plate_tilt_deg'], 10.0, delta=0.5)
        # the plate tilts the other way: its normal leans opposite to the layer normal
        self.assertLess(o['plate_normal'][0] * n[0] + o['plate_normal'][1] * n[1], 0.0)

    def test_undefined_or_unreachable_orientations(self):
        bed = engine().bed
        self.assertEqual(lt.solve_plate_orientation(bed, (0, 0, -1))['status'],
                         lt.BLOCKED_PATH_MAPPING)
        self.assertEqual(lt.solve_plate_orientation(bed, (np.nan, 0, 1))['status'],
                         lt.BLOCKED_PATH_MAPPING)
        t = math.radians(35.0)
        self.assertEqual(lt.solve_plate_orientation(bed, (math.sin(t), 0, math.cos(t)))['status'],
                         lt.ORIENTATION_UNREACHABLE)


class Mapping(unittest.TestCase):
    def test_point_maps_through_fk_not_stl_xyz(self):
        eng = engine()
        mp = lt.ContourMapper(eng)
        o = mp.orientation((0.0, 0.0, 1.0))
        p = (5.0, -3.0, 4.0)
        q, info = mp.map_point(p, o)
        self.assertEqual(info['status'], lt.MAPPED)
        self.assertLessEqual(info['pos_err_mm'], lt.POS_TOL_MM)
        self.assertNotEqual(tuple(q[:3]), p)            # STL XYZ is never the machine q
        st = eng.bed.forward_kinematics(np.array(q[2:]))
        back = st.basis.T @ (np.array([q[0], q[1], 0.0]) - st.reference_point_world)
        np.testing.assert_allclose(back, p, atol=1e-9)
        self.assertAlmostEqual(q[2], q[3], places=12)    # level plate
        # 1 mm higher on the part ⇒ the plate goes 1 mm down ⇒ actuators +1 mm
        q2, _ = mp.map_point((5.0, -3.0, 5.0), o)
        np.testing.assert_allclose(np.array(q2[2:]) - np.array(q[2:]), 1.0, atol=1e-9)

    def test_unreachable_vertex_is_reported_not_invented(self):
        eng = engine()
        mp = lt.ContourMapper(eng)
        t = math.radians(20.0)
        o = mp.orientation((math.sin(t), 0.0, math.cos(t)))
        q, info = mp.map_point((-20.0, 0.0, 1.0), o)
        self.assertIsNone(q)
        self.assertEqual(info['status'], lt.CONTOUR_UNREACHABLE)
        self.assertEqual(info['reason'], 'ACTUATOR_LIMIT')

    def test_contour_mapped_only_if_every_vertex_maps(self):
        eng = engine()
        mp = lt.ContourMapper(eng)
        o = mp.orientation((0.0, 0.0, 1.0))
        res, states = mp.map_contour(np.array([[0, 0, 1.0], [1, 0, 1.0], [0, 1, 1.0]]), o,
                                     keep_states=True)
        self.assertEqual(res['status'], lt.MAPPED)
        self.assertEqual(len(states), 3)
        bad, _ = mp.map_contour(np.array([[0, 0, 1.0], [0, 0, -400.0]]), o)
        self.assertEqual(bad['status'], lt.CONTOUR_UNREACHABLE)
        self.assertEqual(bad['mapped'], 1)


class ProblemConstruction(unittest.TestCase):
    def test_problem_is_deterministic_and_protects_order(self):
        P1, seq, _, _ = box_problem()
        P2, _, _, _ = box_problem()
        self.assertEqual(P1.problem_sha256, P2.problem_sha256)
        self.assertEqual([c.contour_id for c in P1.contours], [c.contour_id for c in P2.contours])
        order = [a.contour_id for a in P1.anchors]
        self.assertTrue(lt.precedence_ok(order, P1.precedence))
        self.assertFalse(lt.precedence_ok(order[::-1], P1.precedence))
        for t, a, b in zip(P1.travels, P1.anchors, P1.anchors[1:]):
            self.assertEqual(ep.qhex(t.problem.start_q), ep.qhex(a.q))
            self.assertEqual(ep.qhex(t.problem.goal_q), ep.qhex(b.q))
            self.assertEqual(t.problem.context.kind, ep.TRAVEL)
            self.assertEqual(t.problem.context.extrusion_mm, 0.0)
            self.assertEqual(t.problem.context.rule, m5.JOINT_LINEAR_5D)
        self.assertTrue(P1.mapping['all_mapped'])
        self.assertLessEqual(P1.mapping['max_pos_err_mm'], lt.POS_TOL_MM)

    def test_lazy_window_equals_full_table(self):
        eng = engine()
        seq, md = box_sequence()
        pl = lt.ModelPlacement.from_mesh(md)
        mp = lt.ContourMapper(eng)
        rows = lt.map_sequence(mp, seq, pl)
        self.assertEqual(lt.select_window(seq, rows, 3), lt.find_window(seq, mp, pl, 3))

    def test_contour_refs_reference_not_duplicate(self):
        P, seq, _, _ = box_problem()
        js = json.dumps(P.to_json())
        c = seq.layers[P.window['layers'][0]].slice_result.contours[0]
        self.assertEqual(P.contours[0].points_sha256, lt.array_sha256(c.points))
        self.assertLess(js.count('plate_xyz'), len(c.points))   # one anchor point per contour

    def test_negative_inputs(self):
        eng = engine()
        seq, md = box_sequence()
        mp = lt.ContourMapper(eng)
        pl = lt.ModelPlacement.from_mesh(md)
        with self.assertRaises(lt.LayerTravelError) as cm:
            lt.build_layer_travel_problem('x', eng, mp, md, {}, seq, {'layers': [0, 1]},
                                          placement=None)
        self.assertTrue(str(cm.exception).startswith(lt.BLOCKED_PATH_MAPPING))
        with self.assertRaises(lt.LayerTravelError) as cm:
            lt.build_layer_travel_problem('x', eng, mp, md, {}, seq, None, placement=pl)
        self.assertEqual(str(cm.exception), lt.NO_MAPPABLE_WINDOW)
        bad = copy.copy(seq)
        bad.layers = list(seq.layers)
        L = copy.copy(seq.layers[1])
        L.geometric_status = rls.GEOMETRY_INVALID
        bad.layers[1] = L
        with self.assertRaises(lt.LayerTravelError) as cm:
            lt.build_layer_travel_problem('x', eng, mp, md, {}, bad, {'layers': [0, 1]},
                                          placement=pl)
        self.assertTrue(str(cm.exception).startswith(lt.LAYER_REJECTED_GEOMETRY))


class StatusesAndPathIR(unittest.TestCase):
    def test_plan_never_print_travel_validated(self):
        for cert in (None, object(), {'status': m5.NO_DETECTED_VIOLATION}):
            q = lt.qualify_plan([lt.MODEL_MACHINE_VALIDATED], True, True, cert)
            self.assertEqual(q['plan_status'], lt.MODEL_MACHINE_VALIDATED)
            self.assertEqual(q['workpiece_collision'], lt.NOT_EVALUATED)
            self.assertNotIn(q['plan_status'], lt.NEVER_ASSIGNED)
            self.assertEqual(q['deposition'], lt.DEPOSITION_NOT_QUALIFIED)
            self.assertFalse(q['physical_motion_permit'])
        q = lt.qualify_plan([lt.MODEL_MACHINE_VALIDATED, lt.MODEL_MACHINE_NOT_VALIDATED], True,
                            True)
        self.assertEqual(q['plan_status'], lt.MODEL_MACHINE_NOT_VALIDATED)

    def test_travel_status_needs_feasible_and_fresh_check(self):
        ok = {'status': ep.FEASIBLE_MODEL, 'segments': [
            {'status': m5.NO_DETECTED_VIOLATION,
             'certificates': {c: True for c in ep.REQUIRED_CERTIFICATES}}]}
        self.assertEqual(lt.travel_status(ok, True), lt.MODEL_MACHINE_VALIDATED)
        self.assertEqual(lt.travel_status(ok, False), lt.MODEL_MACHINE_NOT_VALIDATED)
        bad = copy.deepcopy(ok)
        bad['segments'][0]['certificates']['MECHANICS_OK'] = False
        self.assertEqual(lt.travel_status(bad, True), lt.MODEL_MACHINE_NOT_VALIDATED)

    def _pir(self):
        eng = engine()
        P, seq, _, _ = box_problem()
        results = []
        for t in P.travels:
            cfg = ep.default_run_config(t.problem.name)
            opt = ep.Optimizer(eng, t.problem, cfg)
            recs, feas = opt.baseline()
            self.assertTrue(feas)
            c0, ev0, nrm = ep.baseline_normalisation(feas, t.problem.max_waypoints)
            results.append({'candidate': c0.to_json(), 'segments': ev0['segments'],
                            'status': lt.travel_status(ev0, True), 'objectives':
                            ev0['objectives'], 'F': None, 'baseline_F': None,
                            'normalisation': nrm})
        st = lt.qualify_plan([r['status'] for r in results], True, True)
        return lt.path_ir(P, results, st), seq

    def test_path_ir_round_trip_and_tamper_detection(self):
        pir, seq = self._pir()
        d = json.loads(json.dumps(pir, sort_keys=True, ensure_ascii=False))
        refs = {r.contour_id: r.points_sha256 for L in seq.layers for r in lt.contour_refs(seq, L)}
        self.assertEqual(lt.check_path_ir(d, lambda c: refs.get(c['contour_id'])), [])
        t = copy.deepcopy(d)
        t['operations'][1]['waypoints'] = [[0, 0, 0, 0, 0]]
        self.assertIn('CONTENT_HASH', lt.check_path_ir(t))
        f = copy.deepcopy(d)
        f['statuses']['plan_status'] = lt.PRINT_TRAVEL_VALIDATED
        self.assertIn('FORBIDDEN_STATUS', lt.check_path_ir(f))
        e = copy.deepcopy(d)
        e['operations'][1]['extrusion_mm'] = 0.1
        self.assertIn('NOT_E0_TRAVEL', lt.check_path_ir(e))
        self.assertTrue(d['not_gcode'])
        self.assertFalse(any('G1 ' in json.dumps(o) for o in d['operations']))

    def test_optimizer_reused_unchanged_on_a_contour_travel(self):
        eng = engine()
        P, _, _, _ = box_problem()
        t = P.travels[0]
        cfg = ep.default_run_config(t.problem.name, candidate_budget=8)
        cfg['search_box_mm'] = {'X': [0.0, 420.0], 'Y': [0.0, 420.0], 'Z1': [7.0, 300.0],
                                'Z2': [7.0, 300.0], 'Z3': [7.0, 300.0]}
        opt = ep.Optimizer(eng, t.problem, cfg)
        recs, feas = opt.baseline()
        self.assertTrue(any(r['candidate']['origin'] == 'direct' for r in recs))
        cfg['objective']['normalisation'] = ep.baseline_normalisation(
            feas, t.problem.max_waypoints)[2]
        opt.start(feas)
        while opt.stop_check(0.0, False) is None:
            if not opt.step():
                break
        self.assertEqual(opt.archive.best['evaluation']['status'], ep.FEASIBLE_MODEL)
        self.assertLessEqual(len(opt.archive.members), 16)


if __name__ == '__main__':
    unittest.main()
