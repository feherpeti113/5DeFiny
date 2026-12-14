"""EVOLVE-02A – bounded evolutionary 5D travel-path optimizer (evolve_path / evolve_operators)."""
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from . import evolve_path as ep
    from . import evolve_operators as ops
except ImportError:  # unittest discovery from this directory
    import evolve_path as ep
    import evolve_operators as ops

m5 = ep.m5
ENG = None


def engine():
    global ENG
    if ENG is None:
        ENG = m5.engine_for()
    return ENG


def p1():
    return ep.synthetic_problems()['P1_hidden_interior']


def optimizer(problem=None, budget=16, eng=None, **over):
    problem = problem or p1()
    cfg = ep.default_run_config(problem.name, candidate_budget=budget)
    cfg.update(over)
    return ep.Optimizer(eng or engine(), problem, cfg), cfg


def started(budget=16, **over):
    opt, cfg = optimizer(budget=budget, **over)
    _, feas = opt.baseline()
    cfg['objective']['normalisation'] = ep.baseline_normalisation(
        feas, opt.problem.max_waypoints)[2]
    opt.start(feas)
    return opt, cfg


def fake_eval(obj, cid='x'):
    return {'candidate_id': cid, 'status': ep.FEASIBLE_MODEL, 'reason': None,
            'objectives': obj, 'segments': []}


def obj(L=100.0, T=1.0, turn=0.0, n=1, s=0.5, a=1.0):
    return {'rel_path_len_mm': L, 'axis_travel_norm': T, 'turn_deg': turn, 'waypoints': n,
            'slack_capped_mm': s, 'act_margin_capped_mm': a}


def ocfg():
    c = ep.default_objective_config()
    c['normalisation'] = {'rel_path_len_mm': 100.0, 'axis_travel_norm': 1.0,
                          'max_waypoints': 12}
    return c


class ApiAndPassThrough(unittest.TestCase):
    def test_api_check_ok_and_labels(self):
        r = ep.api_check(engine())
        self.assertEqual(r['status'], ep.OK, r)
        self.assertEqual(ep.QUALIFICATION, 'NOT_QUALIFIED')
        self.assertEqual(ep.CONTROLLER_EXECUTION, 'NOT_ESTABLISHED')
        self.assertFalse(ep.PHYSICAL_MOTION_PERMIT)

    def test_api_check_blocks_foreign_identity(self):
        class Fake:
            pass
        f = Fake()
        f.segment = f.evaluate = lambda *a: None
        f.identity = {'machine_fingerprint': '0' * 20, 'config_sha256': 'x'}
        f.baseline = {'passed': True}
        f.blocked = False
        self.assertEqual(ep.api_check(f)['status'], ep.BLOCKED)

    def test_adapter_returns_unchanged_result(self):
        eng = engine()
        for q0, q1 in (((100, 100, 60, 60, 60), (300, 250, 80, 70, 90)),
                       ((30, 200, 20, 8, 14), (390, 200, 8, 20, 14)),
                       ((200, 200, 60, 60, 60), (425, 200, 60, 60, 60))):
            ev = m5.evaluate_motion_5d(eng.segment(q0, q1), engine=eng)
            rec = ep.evaluate_segment(eng, q0, q1, ep.PathContext(), with_metric=False)
            for k in ('status', 'certificates', 'flag_bits', 'segment_id',
                      'certified_slack_lb_mm', 'observed_min_slack_mm'):
                self.assertEqual(rec[k], getattr(ev, k), k)
            self.assertEqual(ep.segment_feasible(rec),
                             ev.status == m5.NO_DETECTED_VIOLATION)


class Feasibility(unittest.TestCase):
    def test_hidden_interior_direct_and_embedded_rejected(self):
        opt, _ = optimizer()
        P = opt.problem
        (_, ev), = opt.evaluate_many([P.candidate((), opt.identity_sha256)])
        self.assertEqual((ev['status'], ev['reason']), (ep.REJECTED, m5.CLEARANCE_VIOLATION))
        Pe = ep.PathProblem('emb', (30.0, 200.0, 30.0, 18.0, 24.0),
                            (390.0, 200.0, 18.0, 30.0, 24.0))
        opt_e, _ = optimizer(Pe)
        (_, ev2), = opt_e.evaluate_many([Pe.candidate((P.start_q, P.goal_q),
                                                      opt_e.identity_sha256)])
        self.assertEqual(ev2['reason'], m5.CLEARANCE_VIOLATION)
        self.assertEqual([s['status'] for s in ev2['segments']][1], m5.CLEARANCE_VIOLATION)
        self.assertEqual(opt.archive.consider(P.candidate((), opt.identity_sha256), ev),
                         (False, 'NOT_FEASIBLE'))

    def test_seeds_validated_not_assumed(self):
        opt, _ = optimizer()
        recs, feas = opt.baseline()
        origins = {r['candidate']['origin']: r['evaluation']['status'] for r in recs}
        self.assertEqual(origins['direct'], ep.REJECTED)
        self.assertTrue(all(ev['status'] == ep.FEASIBLE_MODEL for _, ev in feas))
        self.assertEqual(len(feas), 2)

    def test_no_feasible_seed_raises(self):
        opt, _ = optimizer()
        with self.assertRaises(ep.EvolveError):
            opt.start([])

    def test_unresolved_and_missing_certificate_never_feasible(self):
        P = p1()
        cand = P.candidate((), 'id')
        base = {'segment_id': 's', 'status': m5.NO_DETECTED_VIOLATION,
                'certificates': {c: True for c in m5.CERTIFICATES}, 'flag_bits': 0,
                'certified_slack_lb_mm': 1.0, 'actuator_margin_min_mm': 1.0,
                'qualification': 'NOT_QUALIFIED', 'controller_execution': 'NOT_ESTABLISHED',
                'metric': {'rel_len_mm': 1.0, 't0': None, 't1': None}}
        cov = ep.model_coverage(engine())
        cases = {
            'UNRESOLVED': dict(base, status=m5.UNRESOLVED),
            'CERTIFICATE_MISSING': dict(base, certificates={**base['certificates'],
                                                             'MECHANICS_OK': None}),
            'LABEL_CHANGED': dict(base, qualification='SAFE'),
            'METRIC_UNAVAILABLE': dict(base, metric=None),
        }
        for status in ep.REJECT_STATUSES:
            cases[status] = dict(base, status=status)
        for want, rec in cases.items():
            ev = ep.evaluate_candidate(cand, P, 'id', [rec], ocfg(), cov)
            self.assertEqual(ev['status'], ep.REJECTED, want)
            self.assertEqual(ev['reason'], want)
        ok = ep.evaluate_candidate(cand, P, 'id', [base], ocfg(), cov)
        self.assertEqual(ok['status'], ep.FEASIBLE_MODEL)
        self.assertEqual(ok['model_coverage']['missing_geometry'],
                         sorted(c['component'] for c in engine().unchecked))
        self.assertEqual(len(ok['model_coverage']['missing_geometry']), 7)

    def test_real_unresolved_pose_ambiguous_and_strict_missing_geometry(self):
        Pp = ep.PathProblem('amb', (210, 210, 30, 40, 50), (150, 250, 60, 45, 30),
                            ep.PathContext(rule=m5.POSE_LINEAR_5D))
        opt, _ = optimizer(Pp)
        (c, ev), = opt.evaluate_many([Pp.candidate((), opt.identity_sha256)])
        self.assertEqual(ev['reason'], m5.UNRESOLVED)
        strict = m5.Motion5DEngine(settings=m5.Motion5DSettings(strict_missing_geometry=True))
        Pz = ep.PathProblem('z', (100, 100, 60, 60, 60), (120, 110, 61, 60, 60))
        opt_s, _ = optimizer(Pz, eng=strict)
        (_, ev_s), = opt_s.evaluate_many([Pz.candidate((), opt_s.identity_sha256)])
        self.assertEqual(ev_s['reason'], m5.UNRESOLVED)
        self.assertNotEqual(opt_s.identity_sha256, optimizer(Pz)[0].identity_sha256)

    def test_structure_fixed_ends_e0_identity_continuity(self):
        P = p1()
        good = P.candidate(P.seeds[0], 'I')
        self.assertEqual(ep.structure_errors(good, P, 'I'), [])
        moved = ep.PathCandidate((30.0, 200.0, 20.0, 8.0, 14.0 + 1e-12), P.goal_q, (),
                                 P.context, 'I')
        self.assertIn('ENDPOINT_CHANGED', ep.structure_errors(moved, P, 'I'))
        e = ep.PathCandidate(P.start_q, P.goal_q, (), ep.PathContext(extrusion_mm=0.01), 'I')
        self.assertIn('NOT_E0_TRAVEL', ep.structure_errors(e, P, 'I'))
        pr = ep.PathCandidate(P.start_q, P.goal_q, (), ep.PathContext(kind='PRINT'), 'I')
        self.assertIn('NOT_E0_TRAVEL', ep.structure_errors(pr, P, 'I'))
        rule = ep.PathCandidate(P.start_q, P.goal_q, (),
                                ep.PathContext(rule=m5.POSE_LINEAR_5D), 'I')
        self.assertIn('CONTEXT_CHANGED', ep.structure_errors(rule, P, 'I'))
        many = P.candidate(tuple((float(i), 1.0, 9.0, 9.0, 9.0) for i in range(13)), 'I')
        self.assertIn('TOO_MANY_WAYPOINTS', ep.structure_errors(many, P, 'I'))
        self.assertIn('IDENTITY_MISMATCH', ep.structure_errors(good, P, 'J'))
        nan = P.candidate(((1.0, 2.0, math.nan, 9.0, 9.0),), 'I')
        self.assertIn('NONFINITE_OR_NOT_5D', ep.structure_errors(nan, P, 'I'))

    def test_candidate_id_lossless_and_roundtrip(self):
        P = p1()
        a = P.candidate(((0.1 + 0.2, 1.0, 9.0, 9.0, 9.0),), 'I')
        b = P.candidate(((0.3, 1.0, 9.0, 9.0, 9.0),), 'I')
        self.assertNotEqual(a.candidate_id, b.candidate_id)
        r = ep.PathCandidate.from_json(json.loads(json.dumps(a.to_json())))
        self.assertEqual(r, a)
        self.assertEqual(r.candidate_id, a.candidate_id)
        self.assertNotEqual(P.candidate(a.waypoints, 'J').candidate_id, a.candidate_id)


class ArchiveAndCaches(unittest.TestCase):
    def test_elite_rules_and_cap(self):
        arc = ep.EliteArchive(ocfg(), cap=16)
        P = p1()
        c0 = P.candidate(((1.0, 1.0, 9.0, 9.0, 9.0),), 'I')
        self.assertEqual(arc.consider(c0, fake_eval(obj())), (True, 'IMPROVED_BEST'))
        self.assertEqual(arc.consider(c0, fake_eval(obj())), (False, 'DUPLICATE'))
        c1 = P.candidate(((2.0, 1.0, 9.0, 9.0, 9.0),), 'I')
        self.assertEqual(arc.consider(c1, fake_eval(obj(L=100.01))), (False, 'DOMINATED'))
        self.assertEqual(arc.consider(c1, fake_eval(obj(L=200.0, T=0.5))), (False, 'DEGRADED'))
        bests = [arc.best['F']]
        import random
        rnd = random.Random(3)
        for i in range(400):
            c = P.candidate(((3.0 + i, 1.0, 9.0, 9.0, 9.0),), 'I')
            o = obj(L=rnd.uniform(60, 110), T=rnd.uniform(0.5, 1.2), turn=rnd.uniform(0, 90),
                    n=rnd.randint(0, 12), s=rnd.uniform(0, 1), a=rnd.uniform(0, 5))
            arc.consider(c, fake_eval(o))
            self.assertLessEqual(len(arc.members), 16)
            self.assertLessEqual(arc.best['F'], bests[-1])
            bests.append(arc.best['F'])
        self.assertIn(arc.best['candidate'].candidate_id,
                      {m['candidate'].candidate_id for m in arc.members.values()} |
                      {arc.best['candidate'].candidate_id})
        self.assertEqual(arc.consider(c0, {'status': ep.REJECTED}), (False, 'NOT_FEASIBLE'))

    def test_segment_cache_lru_and_identity(self):
        ctx = ep.PathContext()
        c = ep.SegmentCache('A', maxsize=3)
        keys = [c.key((i, 0, 9, 9, 9), (i + 1, 0, 9, 9, 9), ctx) for i in range(5)]
        for k in keys:
            c.put(k, {'k': k})
        self.assertEqual(len(c), 3)
        self.assertIsNone(c.get(keys[0]))
        self.assertIsNotNone(c.get(keys[4]))
        k_rev = c.key((1, 0, 9, 9, 9), (0, 0, 9, 9, 9), ctx)
        self.assertNotEqual(k_rev, keys[0])
        self.assertNotEqual(c.key((0, 0, 9, 9, 9), (1, 0, 9, 9, 9),
                                  ep.PathContext(rule=m5.POSE_LINEAR_5D)), keys[0])
        self.assertNotEqual(c.key((0, 0, 9, 9, 9), (1, 0, 9, 9, 9),
                                  ep.PathContext(clearance_mm=6.0)), keys[0])
        self.assertNotEqual(ep.segment_key((0, 0, 9, 9, 9), (1, 0, 9, 9, 9), ctx, 'B'), keys[0])
        c.rebind('B')
        self.assertEqual(len(c), 0)
        with self.assertRaises(ep.EvolveError):
            ep.SegmentCache('A', maxsize=4097)

    def test_identity_changes_with_engine_settings_objective_rule(self):
        eng = engine()
        oc = ep.default_objective_config()
        a = ep.run_identity(eng, oc, m5.JOINT_LINEAR_5D, 0.0)['identity_sha256']
        oc2 = ep.default_objective_config()
        oc2['weights']['turn_deg'] = 0.2
        self.assertNotEqual(a, ep.run_identity(eng, oc2, m5.JOINT_LINEAR_5D, 0.0)
                            ['identity_sha256'])
        self.assertNotEqual(a, ep.run_identity(eng, oc, m5.POSE_LINEAR_5D, 0.0)
                            ['identity_sha256'])
        oc3 = ep.default_objective_config()
        oc3['normalisation'] = {'x': 1}
        self.assertEqual(a, ep.run_identity(eng, oc3, m5.JOINT_LINEAR_5D, 0.0)
                         ['identity_sha256'])

    def test_reject_cache_bounded_expiring(self):
        r = ep.RejectCache('A', maxsize=4, ttl_generations=2)
        for i in range(6):
            r.add(f'c{i}', 'X', generation=1)
        self.assertEqual(len(r), 4)
        self.assertIsNone(r.get('c0', 1))
        self.assertEqual(r.get('c5', 3), 'X')
        self.assertIsNone(r.get('c5', 4))
        d = r.to_json()
        r2 = ep.RejectCache('B')
        r2.load(d)
        self.assertEqual(len(r2), 0)                    # other identity → not loaded
        with self.assertRaises(ep.EvolveError):
            ep.RejectCache('A', maxsize=1025)


class AtomicFiles(unittest.TestCase):
    def test_atomic_write_and_failed_replace_keeps_old(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'x.json'
            ep.atomic_write_json(p, {'a': 1})
            self.assertEqual(ep.read_json(p), {'a': 1})
            with mock.patch.object(ep.os, 'replace', side_effect=OSError('crash')):
                with self.assertRaises(OSError):
                    ep.atomic_write_json(p, {'a': 2})
            self.assertEqual(ep.read_json(p), {'a': 1})      # old content intact
            self.assertEqual(sorted(os.listdir(d))[0], 'x.json')


class Operators(unittest.TestCase):
    def test_deterministic_and_bounded(self):
        P = p1()
        cfg = ep.default_run_config(P.name)
        parents = [P.candidate(w, 'I') for w in P.seeds]
        seen = set()
        for gen in range(1, 6):
            for idx in range(8):
                a = ops.propose(ops.child_rng(1, gen, idx), parents, parents[0], P, cfg)
                b = ops.propose(ops.child_rng(1, gen, idx), parents, parents[0], P, cfg)
                self.assertEqual(a[:3], b[:3])
                seen.add(a[0])
                wps = a[1]
                self.assertLessEqual(len(wps), P.max_waypoints)
                for w in wps:
                    for ax, v in zip(('X', 'Y', 'Z1', 'Z2', 'Z3'), w):
                        lo, hi = cfg['search_box_mm'][ax]
                        self.assertTrue(lo <= v <= hi)
                child = P.candidate(wps, 'I')
                self.assertEqual(child.start_q, P.start_q)
                self.assertEqual(child.goal_q, P.goal_q)
                self.assertEqual(ep.structure_errors(child, P, 'I'), [])
        self.assertGreaterEqual(len(seen), 5)
        self.assertNotEqual(ops.propose(ops.child_rng(1, 1, 0), parents, parents[0], P, cfg)[1],
                            ops.propose(ops.child_rng(2, 1, 0), parents, parents[0], P, cfg)[1])

    def test_repair_halves_the_step(self):
        P = p1()
        cfg = ep.default_run_config(P.name)
        meta = {'repairable': True, 'kind': 'move', 'index': 0, 'delta': [4, 0, 2, 0, 0],
                'parent_wp': [(100.0, 100.0, 40.0, 40.0, 40.0)]}
        self.assertEqual(ops.repair(None, meta, P, cfg), ((102.0, 100.0, 41.0, 40.0, 40.0),))


class SmallRun(unittest.TestCase):
    def test_monotone_best_bounded_elite_checkpoint(self):
        opt, cfg = started(budget=24)
        F = [opt.archive.best['F']]
        while opt.stop_check(0.0, False) is None:
            self.assertTrue(opt.step())
            F.append(opt.archive.best['F'])
            self.assertLessEqual(len(opt.archive.members), 16)
        self.assertEqual(opt.stop_check(0.0, False), ep.STOP_BUDGET)
        self.assertTrue(all(b <= a for a, b in zip(F, F[1:])))
        for m in opt.archive.members.values():
            self.assertEqual(m['evaluation']['status'], ep.FEASIBLE_MODEL)
            for s in m['evaluation']['segments']:
                self.assertEqual(s['status'], m5.NO_DETECTED_VIOLATION)
                self.assertTrue(all(s['certificates'].values()))
        st = json.loads(json.dumps(opt.state()))
        opt2, _ = optimizer(budget=24)
        opt2.cfg['objective']['normalisation'] = cfg['objective']['normalisation']
        self.assertEqual(opt2.compatible(st), [])
        opt2.load_state(st)
        self.assertEqual(opt2.archive.best['candidate'], opt.archive.best['candidate'])
        bad = json.loads(json.dumps(st))
        bad['identity']['identity_sha256'] = 'x'
        self.assertTrue(opt2.compatible(bad))
        with self.assertRaises(ep.EvolveError):
            opt2.load_state(bad)
        self.assertEqual(opt.stop_check(0.0, True), ep.STOP_INTERRUPTED)

    def test_serial_equals_pool(self):
        opt_s, _ = started(budget=16)
        while opt_s.stop_check(0.0, False) is None:
            opt_s.step()
        opt_p, cfg = optimizer(budget=16)
        opt_p.evaluator = ep.PoolEvaluator(engine(), 2)
        try:
            _, feas = opt_p.baseline()
            cfg['objective']['normalisation'] = ep.baseline_normalisation(
                feas, opt_p.problem.max_waypoints)[2]
            opt_p.start(feas)
            while opt_p.stop_check(0.0, False) is None:
                opt_p.step()
        finally:
            opt_p.evaluator.close()
        key = lambda o: [(m['candidate'].candidate_id, m['F'])  # noqa: E731
                         for m in o.archive.sorted_members()]
        self.assertEqual(key(opt_s), key(opt_p))
        self.assertEqual(opt_s.history, opt_p.history)

    def test_relative_metric_is_plate_frame_not_axis_euclid(self):
        eng = engine()
        # pure Z move of a level plate: nozzle moves straight down in the plate frame by
        # exactly the Z change (plate model z = 20 − Z at the reference point)
        seg = eng.segment((210, 210, 20, 20, 20), (210, 210, 30, 30, 30))
        m = ep.segment_metrics(eng, seg)
        self.assertAlmostEqual(m['rel_len_mm'], 10.0, places=6)
        self.assertAlmostEqual(m['p0'][2], 0.0, places=6)
        # level X move: relative length = X distance; 5-axis euclid would be the same here,
        # but a tilt change at a fixed head is a non-zero relative path with zero X/Y travel
        seg2 = eng.segment((210, 210, 20, 20, 20), (210, 210, 30, 40, 50))
        m2 = ep.segment_metrics(eng, seg2)
        self.assertGreater(m2['rel_len_mm'], 0.0)
        eu = math.dist((210, 210, 20, 20, 20), (210, 210, 30, 40, 50))
        self.assertNotAlmostEqual(m2['rel_len_mm'], eu, places=3)


if __name__ == '__main__':
    unittest.main()
