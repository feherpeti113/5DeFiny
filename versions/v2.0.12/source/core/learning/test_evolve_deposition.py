"""EVOLVE-03 – conformance, inheritance and negative tests of the seam optimisation layer.

Fixture: the real repository STL ``demo_two_towers.stl`` (two closed contours on the first
S0 layer, 0.2 mm, modelled build plate, explicit test process parameters)."""

from copy import deepcopy
import json
from pathlib import Path
import re
import unittest

from core.learning import evolve_deposition as ed
from core.learning import evolve_path as ep
from core.machine import motion_5d
from core.slicing import deposition_path as dp

ROOT = Path(__file__).resolve().parents[5]
TOWERS = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models' / 'demo_two_towers.stl'
PROCESS = {'nozzle_diameter_mm': 0.4, 'extrusion_width_mm': 0.42, 'layer_height_mm': 0.2,
           'filament_diameter_mm': 1.75, 'tip_clearance_mm': 0.05}


def reseal(record):
    """A forged record that is internally consistent (checksum recomputed)."""
    body = {k: v for k, v in record.items() if k != 'content_sha256'}
    record['content_sha256'] = ep.sha(body)
    return record


def normalized(record):
    body = {k: v for k, v in record.items() if k not in ('identity', 'content_sha256')}
    return json.loads(re.sub(r'op-[0-9a-f]{16}-', 'op-ID-', json.dumps(body, sort_keys=True)))


@unittest.skipUnless(TOWERS.is_file(), 'reference STL missing')
class EvolveDepositionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = ed.TaskSpec(str(TOWERS), PROCESS)
        cls.problem = ed.SeamProblem(cls.spec)
        cls.record, cls.plan, err = cls.problem.evaluate_full(cls.problem.reference)
        assert err is None, err
        cls.volume = cls.problem.reference_volume()

    def check(self, record, expected_reason, cand=None):
        status, reason, _ = self.problem.validate(cand or self.problem.reference, record,
                                                  self.volume)
        self.assertEqual((status, reason), (ed.REJECTED, expected_reason))

    # GATE-I.1 / I.2: inherited program, identical to the direct PATH-BRIDGE call
    def test_reference_equals_direct_path_bridge_call(self):
        p = self.problem
        direct = dp.build_deposition_path(p.seq, p.placement, p.params, p.engine,
                                          mesh_data=p.md, stl_path=p.stl_path,
                                          layer_indices=p.layers)
        ev = json.loads(json.dumps(dp.evaluate_deposition_path(
            direct, dp.GeometryContext(p.engine, p.supports)).to_json()))
        self.assertEqual(normalized(ev), normalized(self.record))
        self.assertEqual(tuple(c.start_vertex for c in direct.contours), p.reference_seams)
        status, reason, obj = p.validate(p.reference, self.record, self.volume)
        self.assertEqual((status, reason), (ed.FEASIBLE, None))
        self.assertEqual(obj['travel_mm'], 60.0)
        self.assertEqual(self.record['identity']['height_equality_rule'], dp.height_equality_rule())

    # GATE-I.4: topology – contour order, full closed cycles from the seam, start/stop
    def test_topology_and_identity_of_the_task(self):
        p = self.problem
        self.assertEqual(p.contour_ids, tuple(c.ref.contour_id for c in self.plan.contours))
        self.assertEqual(len(p.contour_ids), 2)
        self.assertEqual(p.sizes, (8, 8))
        ops = [o['op'] for o in self.record['operations']]
        self.assertEqual(ops, ['START'] + ['EXTRUDE'] * 8 + ['TRAVEL'] + ['EXTRUDE'] * 8 + ['STOP'])
        for key in ('stl_sha256', 'mesh_sha256', 'machine', 'process', 'height_equality_rule',
                    'deposition_algorithm_sha256', 'objective_version'):
            self.assertIn(key, p.task)
        self.assertEqual(p.task['machine']['profile'], 'config-v1.2')

    # GATE-I.3 negatives: none of these may become feasible (or elite)
    def test_dropped_extrude_is_rejected(self):
        rec = deepcopy(self.record)
        del rec['operations'][3]
        self.check(reseal(rec), 'E_DISCONTINUOUS')

    def test_truncated_closed_contour_is_rejected(self):
        rec = deepcopy(self.record)
        ops = rec['operations']
        last = max(i for i, o in enumerate(ops) if o['op'] == 'EXTRUDE')
        removed = ops.pop(last)
        rec['deposited_volume_mm3'] -= removed['delta_volume_mm3']
        ops[-1]['e_start_filament_mm'] = ops[-1]['e_end_filament_mm'] = \
            removed['e_start_filament_mm']
        self.assertEqual(self.problem.validate(self.problem.reference, reseal(rec), None)[1],
                         'CONTOUR_NOT_CLOSED_FROM_SEAM')
        self.check(rec, 'MATERIAL_CHANGED')

    def test_material_manipulation_is_rejected(self):
        rec = deepcopy(self.record)
        rec['deposited_volume_mm3'] *= 0.5
        self.check(reseal(rec), 'VOLUME_RECORD_MISMATCH')
        rec = deepcopy(self.record)
        op = next(o for o in rec['operations'] if o['op'] == 'TRAVEL')
        op['delta_volume_mm3'] = 0.01
        self.check(reseal(rec), 'TRAVEL_EXTRUDES')

    def test_unresolved_collision_and_kinematic_evidence_are_rejected(self):
        rec = deepcopy(self.record)
        rec['failure'] = {'reason': 'WORKPIECE_COLLISION_UNRESOLVED'}
        rec['status'] = dp.UNRESOLVED
        self.check(reseal(rec), 'UNRESOLVED:WORKPIECE_COLLISION_UNRESOLVED')
        rec = deepcopy(self.record)
        rec['operations'][5]['workpiece_collision']['status'] = 'WORKPIECE_COLLISION'
        self.check(reseal(rec), 'WORKPIECE_EVIDENCE')
        rec = deepcopy(self.record)
        rec['operations'][5]['kinematics']['certificates']['MECHANICS_OK'] = False
        self.check(reseal(rec), 'KINEMATIC_EVIDENCE')

    def test_foreign_stl_profile_process_hash_is_rejected(self):
        for path, value in ((('stl_sha256',), 'x'), (('process', 'filament_diameter_mm'), 2.85),
                            (('machine', 'engine_sha256'), 'x'),
                            (('height_equality_rule', 'version'), 'OLD'),
                            (('deposition_algorithm_sha256', 'deposition_path'), 'x')):
            rec = deepcopy(self.record)
            target = rec['identity']
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            self.check(reseal(rec), 'FOREIGN_TASK_IDENTITY')
        rec = deepcopy(self.record)
        rec['operations'][2]['delta_filament_mm'] *= 2      # not resealed
        self.check(rec, 'RECORD_CHECKSUM')

    def test_invalid_or_missing_references_are_rejected(self):
        p = self.problem
        for seams in ((0,), (0, 0, 0), (8, 0), (-1, 0), (0.0, 1)):
            cand = ed.SeamCandidate(p.task_sha256, seams)
            self.assertEqual(p.evaluate(cand, use_cache=False)['reason'], 'INVALID_CANDIDATE')
        foreign = ed.SeamCandidate('0' * 64, (0, 0))
        self.assertEqual(p.evaluate(foreign, use_cache=False)['reason'], 'INVALID_CANDIDATE')
        self.assertEqual(p.validate(p.reference, None)[1], 'NO_RECORD')

    def test_stale_cache_is_never_reused(self):
        p = self.problem
        first = p.evaluate(p.reference)
        self.assertIs(p.cache_get(p.task_sha256, p.reference.candidate_id), first)
        with self.assertRaisesRegex(ValueError, 'FOREIGN_TASK_HASH'):
            p.cache_get('f' * 64, p.reference.candidate_id)
        other = ed.SeamProblem(ed.TaskSpec(str(TOWERS), {**PROCESS, 'extrusion_width_mm': 0.45}))
        self.assertNotEqual(other.task_sha256, p.task_sha256)
        self.assertIsNone(other.cache_get(other.task_sha256, p.reference.candidate_id))
        mutated = p.candidate((1, 0), 'seam_shift')
        self.assertNotEqual(mutated.candidate_id, p.reference.candidate_id)
        self.assertIsNone(p.cache_get(p.task_sha256, mutated.candidate_id))
        fresh = p.evaluate(mutated)                    # full rebuild, own evidence
        self.assertEqual(fresh['status'], ed.FEASIBLE)
        self.assertNotEqual(fresh['record_sha256'], first['record_sha256'])

    # elite archive: cap, never-worsening best, dominance, duplicates, unfeasible
    def test_archive_rules(self):
        archive = ed.SeamEliteArchive()
        def ev(i, travel, slack, status=ed.FEASIBLE):
            return {'status': status, 'candidate': {'candidate_id': f'sc-{i:04d}', 'seams': [i]},
                    'objectives': {'travel_mm': travel, 'min_certified_slack_mm': slack}}
        self.assertEqual(archive.consider(ev(0, 50.0, 1.0, ed.REJECTED)), (False, 'NOT_FEASIBLE'))
        self.assertEqual(archive.consider(ev(1, 50.0, 1.0)), (True, 'IMPROVED_BEST'))
        self.assertEqual(archive.consider(ev(1, 50.0, 1.0)), (False, 'DUPLICATE'))
        self.assertEqual(archive.consider(ev(2, 60.0, 0.5)), (False, 'DOMINATED'))
        self.assertEqual(archive.consider(ev(3, 40.0, 0.2)), (True, 'IMPROVED_BEST'))
        self.assertEqual(archive.consider(ev(4, 45.0, 0.1)), (False, 'DOMINATED'))
        for i in range(5, 40):
            archive.consider(ev(i, 40.0 + i, 1.0 + i))
            self.assertLessEqual(len(archive.members), ed.ELITE_CAP)
            self.assertEqual(archive.best['F'], 40.0)
        self.assertIn('sc-0003', archive.members)

    def test_operators_are_deterministic(self):
        p = self.problem
        parents = [{'candidate': {'seams': [0, 0]}}, {'candidate': {'seams': [3, 1]}}]
        a = [ed.propose(ed.ops.child_rng(7, g, i), parents, parents[0], p).seams
             for g in range(3) for i in range(5)]
        b = [ed.propose(ed.ops.child_rng(7, g, i), parents, parents[0], p).seams
             for g in range(3) for i in range(5)]
        self.assertEqual(a, b)
        self.assertTrue(all(len(s) == 2 and all(0 <= v < 8 for v in s) for s in a))

    def test_optimum_and_qualification(self):
        self.assertEqual(self.problem.travel_optimum()['travel_mm'], 40.0)
        self.assertEqual(self.record['physical'], motion_5d.QUALIFICATION)
        self.assertEqual(self.record['controller_execution'], motion_5d.CONTROLLER_EXECUTION)


if __name__ == '__main__':
    unittest.main()
