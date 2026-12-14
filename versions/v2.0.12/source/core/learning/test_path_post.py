"""PATH-POST-01 – unit, serialisation, rejection and equivalence tests of core.slicing.path_post.

The module lives in core/slicing; this test file lives in core/learning so that the learning
suite discovers it automatically (the pipeline suite runs the slicing tests from the fixed
PATH-BRIDGE-01B list in tests/test_path_bridge_01b.py, which is not modified here).

Fixture: the real repository STL ``demo_two_towers.stl`` through the unchanged EVOLVE-03
problem (first S0 layer, 0.2 mm, modelled build plate, explicit test process parameters):
the reference program [0, 0] and the EVOLVE-03 elite programs [3, 1] and [4, 0]."""

from copy import deepcopy
from fractions import Fraction
import json
import math
from pathlib import Path
import tempfile
import unittest

from core.learning import evolve_deposition as ed
from core.learning import evolve_path as ep
from core.slicing import deposition_path as dp
from core.slicing import path_post as pp

ROOT = Path(__file__).resolve().parents[5]
TOWERS = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models' / 'demo_two_towers.stl'
PROCESS = {'nozzle_diameter_mm': 0.4, 'extrusion_width_mm': 0.42, 'layer_height_mm': 0.2,
           'filament_diameter_mm': 1.75, 'tip_clearance_mm': 0.05}


def reseal(record):
    body = {k: v for k, v in record.items() if k != 'content_sha256'}
    record['content_sha256'] = ep.sha(body)
    return record


def provenance(objectives=None):
    objectives = objectives or {}
    return {'producer': 'EVOLVE-03', 'producer_version': ed.VERSION,
            'objective_version': ed.OBJECTIVE_VERSION, 'objectives': objectives,
            'objective_sense': {k: ('min' if ed.MINIMISE[k] else 'max') for k in objectives},
            'candidate': None, 'run': None}


@unittest.skipUnless(TOWERS.is_file(), 'reference STL missing')
class PathPostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.problem = ed.SeamProblem(ed.TaskSpec(str(TOWERS), PROCESS))
        cls.records, cls.plans = {}, {}
        for seams in ((0, 0), (3, 1), (4, 0)):
            record, plan, err = cls.problem.evaluate_full(cls.problem.candidate(seams))
            assert err is None, err
            cls.records[seams], cls.plans[seams] = record, plan
        cls.record, cls.plan = cls.records[(3, 1)], cls.plans[(3, 1)]
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def write(self, name, record=None, compress=False, plates=True):
        record = record or self.record
        plate = pp.plate_points_from_plan(self.plan, record) if plates else None
        return pp.write_ir(self.dir / name, pp.encode_record(record, provenance(),
                                                             plate_points=plate),
                           compress=compress)

    def lines(self, name):
        return (self.dir / name).read_text(encoding='utf-8').splitlines(True)

    def expect(self, code, fn):
        with self.assertRaises(pp.PostIRError) as ctx:
            fn()
        self.assertEqual(ctx.exception.code, code)

    # --- 01.2: representation, determinism, lossless reload ---------------------------
    def test_lossless_reload_plain_and_gzip(self):
        plain = self.write('a.postir')
        packed = self.write('a.postir.gz', compress=True)
        self.assertEqual(plain['content_sha256'], packed['content_sha256'])
        self.assertLess(packed['file_bytes'], plain['file_bytes'])
        for name in ('a.postir', 'a.postir.gz'):
            header, record, trailer, plates = pp.load_record(self.dir / name)
            self.assertEqual(record, self.record)
            self.assertEqual(record['content_sha256'], self.record['content_sha256'])
            self.assertEqual(len(plates), sum(o['op'] == 'EXTRUDE' for o in record['operations']))
            # IR → record → IR is byte-identical
            again = pp.write_ir(self.dir / 'again.postir', pp.encode_record(
                record, header['provenance'], plate_points=plates))
            self.assertEqual(again['content_sha256'], plain['content_sha256'])

    def test_deterministic_bytes(self):
        a = self.write('d1.postir.gz', compress=True)
        b = self.write('d2.postir.gz', compress=True)
        self.assertEqual((self.dir / 'd1.postir.gz').read_bytes(),
                         (self.dir / 'd2.postir.gz').read_bytes())
        self.assertEqual(a['content_sha256'], b['content_sha256'])

    def test_header_identity_units_and_labels(self):
        self.write('h.postir')
        header = json.loads(self.lines('h.postir')[0])
        ident = header['identity_summary']
        machine = self.record['identity']['machine']
        self.assertEqual(ident['machine_profile'], 'config-v1.2')
        self.assertEqual(ident['machine_fingerprint'], machine['machine_fingerprint'])
        self.assertEqual(ident['config_sha256'], machine['config_sha256'])
        self.assertEqual(ident['engine_sha256'], machine['engine_sha256'])
        self.assertEqual(ident['stl_sha256'], ed.file_sha256(TOWERS))
        self.assertEqual(header['units']['length'], 'mm')
        self.assertIn('q', header['frames'])
        self.assertIn('p', header['frames'])
        self.assertEqual(header['verification']['evidence_id'], self.record['content_sha256'])
        self.assertEqual(header['verification']['physical'], 'NOT_QUALIFIED / NOT_VALIDATED')
        self.assertEqual(header['verification']['controller_execution'], 'NOT_ESTABLISHED')
        self.assertTrue(header['not_gcode'])
        text = (self.dir / 'h.postir').read_text(encoding='utf-8')
        for label in ('GCODE_READY', 'PRINTABLE', 'READY_FOR_GCODE', '"SAFE"'):
            self.assertNotIn(label, text)
        # traceability: every operation id and contour of the source is reproduced
        ops = [item[1] for item in pp.iter_ir(self.dir / 'h.postir') if item[0] == 'S']
        self.assertEqual([o['operation_id'] for o in ops],
                         [o['operation_id'] for o in self.record['operations']])

    def test_point_segment_relation(self):
        # point k = end state of operation k; start state = previous end state
        self.write('p.postir')
        rows = [json.loads(ln) for ln in self.lines('p.postir')]
        seg = [r for r in rows if r['t'] == 'S']
        self.assertTrue(all('q' in r for r in seg))
        self.assertTrue(all(r.get('d') == 1 for r in seg if r['op'] in pp.EMITTED))
        present = sorted({f for o in self.record['operations'] for f in pp.FAMILIES if f in o})
        self.assertEqual(sorted(r['f'] for r in rows if r['t'] == 'D'), present)
        self.assertTrue(all(len(r['p']) == 2 for r in seg if r['op'] == 'EXTRUDE'))

    # --- invalid inputs are rejected ---------------------------------------------------
    def test_rejects_bad_source_and_provenance(self):
        bad = deepcopy(self.record)
        bad['pathir_version'] = 'OTHER'
        self.expect('SOURCE_VERSION', lambda: list(pp.encode_record(bad, provenance())))
        bad = deepcopy(self.record)
        bad['operations'][3]['delta_volume_mm3'] += 1.0                  # not resealed
        self.expect('SOURCE_CHECKSUM', lambda: list(pp.encode_record(bad, provenance())))
        bad = deepcopy(self.record)
        bad['operations'][3]['curve']['q1'][0] = math.nan
        reseal(bad)
        self.expect('NON_SERIALISABLE_OR_NON_FINITE',
                    lambda: list(pp.encode_record(bad, provenance())))
        p = provenance({'travel_mm': math.inf})
        self.expect('PROVENANCE_INVALID', lambda: list(pp.encode_record(self.record, p)))
        p = provenance({'travel_mm': 40.0})
        p['objective_sense'] = {}
        self.expect('PROVENANCE_INVALID', lambda: list(pp.encode_record(self.record, p)))
        p = provenance()
        p['producer'] = ''
        self.expect('PROVENANCE_INVALID', lambda: list(pp.encode_record(self.record, p)))

    def test_rejects_corrupt_streams(self):
        self.write('ok.postir')
        good = self.lines('ok.postir')

        def check(code, lines, name):
            (self.dir / name).write_text(''.join(lines), encoding='utf-8')
            self.expect(code, lambda: pp.load_record(self.dir / name))

        i = next(k for k, ln in enumerate(good) if '"op":"EXTRUDE"' in ln)
        row = json.loads(good[i])
        row['e'] += 1.0
        changed = pp.canonical(row) + '\n'
        check('STREAM_HASH_MISMATCH', good[:i] + [changed] + good[i + 1:], 'c1.postir')
        check('MISSING_TRAILER', good[:-1], 'c2.postir')
        check('TRUNCATED_LINE', good[:-1] + [good[-1].rstrip('\n')], 'c3.postir')
        check('OPERATION_INDEX', good[:i] + [good[i + 1], good[i]] + good[i + 2:], 'c4.postir')
        check('UNKNOWN_LINE_TYPE', good[:2] + ['{"t":"Z"}\n'] + good[2:], 'c5.postir')
        check('DATA_AFTER_TRAILER', good + [good[-1]], 'c6.postir')
        check('NON_CANONICAL_LINE', good[:1] + [good[1].replace(':', ': ', 1)] + good[2:],
              'c7.postir')
        header = json.loads(good[0])
        header['version'] = 'PATH_POST_00'
        check('HEADER', [pp.canonical(header) + '\n'] + good[1:], 'c8.postir')
        check('MALFORMED_LINE', good[:1] + ['{"t":"S",NaN}\n'] + good[1:], 'c9.postir')
        # a forged stream whose hashes were recomputed still fails the record evidence id
        header = json.loads(good[0])
        header['record_head']['identity']['stl_sha256'] = '0' * 64
        forged = [pp.canonical(header) + '\n'] + good[1:-1]
        import hashlib
        trailer = json.loads(good[-1])
        trailer['stream_sha256'] = hashlib.sha256(''.join(forged).encode('utf-8')).hexdigest()
        check('RECORD_HASH_MISMATCH', forged + [pp.canonical(trailer) + '\n'], 'c10.postir')

    # --- 01.3: consistency -------------------------------------------------------------
    def test_consistency_of_real_records(self):
        for seams, record in self.records.items():
            report = pp.check_record(record)
            self.assertEqual(report['status'], 'CONSISTENT', (seams, report['findings']))
            self.assertEqual(report['metrics']['deposited_volume_sum_mm3'],
                             record['deposited_volume_mm3'])

    def test_consistency_fault_injection(self):
        ops = self.record['operations']
        ex = [k for k, o in enumerate(ops) if o['op'] == 'EXTRUDE']
        tr = next(k for k, o in enumerate(ops) if o['op'] == 'TRAVEL')

        def fault(code, mutate):
            bad = deepcopy(self.record)
            mutate(bad)
            report = pp.check_record(bad)
            self.assertIn(code, report['finding_counts'], (code, report['finding_counts']))
            self.assertEqual(report['status'], 'INCONSISTENT')

        def shift_q(b):
            b['operations'][ex[2]]['curve']['q0'] = [v + 1e-6 for v in
                                                     b['operations'][ex[2]]['curve']['q0']]
        fault('DISCONTINUITY', shift_q)
        fault('CONTOUR_NOT_CLOSED', lambda b: b['operations'].pop(ex[-1]))
        fault('E_DISCONTINUOUS', lambda b: b['operations'].pop(ex[3]))

        def zero(b):
            c = b['operations'][ex[1]]['curve']
            c['q1'] = list(c['q0'])
        fault('ZERO_LENGTH_SEGMENT', zero)

        def nan(b):
            b['operations'][ex[1]]['kinematics']['certified_slack_lb_mm'] = math.nan
        fault('NON_FINITE_VALUE', nan)

        def travel_e(b):
            b['operations'][tr]['delta_volume_mm3'] = 0.5
        fault('TRAVEL_EXTRUDES', travel_e)

        def delta(b):
            b['operations'][ex[1]]['delta_filament_mm'] += 1e-12
        fault('E_DELTA_MISMATCH', delta)

        def estimate(b):
            b['operations'][ex[1]]['deposition']['volume_mm3'] *= 2
        fault('E_ESTIMATE_MISMATCH', estimate)

        def kin(b):
            b['operations'][ex[0]]['kinematics']['certificates']['GEOMETRY_OK'] = False
        fault('KINEMATIC_EVIDENCE', kin)

        def wp(b):
            b['operations'][ex[4]]['workpiece_collision']['status'] = 'WORKPIECE_COLLISION'
        fault('WORKPIECE_EVIDENCE', wp)

        def bound(b):
            b['operations'][ex[0]]['curve']['position_bound_mm'] = 1.0
        fault('FOLLOW_BOUND_EXCEEDED', bound)

        def order(b):
            b['contours'] = list(reversed(b['contours']))
        fault('CONTOUR_ORDER', order)

        def dup(b):
            b['operations'][ex[2]]['curve']['vertex_from'] = \
                b['operations'][ex[0]]['curve']['vertex_from']
        fault('DUPLICATE_POINT', dup)

        def total(b):
            b['deposited_volume_mm3'] += 1e-6
        fault('VOLUME_TOTAL_MISMATCH', total)

        def no_travel(b):
            t = b['operations'].pop(tr)
            nxt = b['operations'][tr]
            nxt['curve']['q0'] = t['q0']
        fault('MISSING_CONNECTION', no_travel)

    # --- 01.3: lossless simplification -------------------------------------------------
    def test_exact_collinearity_is_rational(self):
        a, c = (0.0, 0.0, 1.0), (3.0, 0.3, 1.0)
        b = (1.0, 0.1, 1.0)
        t = pp._param(a, b, c)
        # 0.1 and 0.3 are not exact multiples in binary: only an exact rational t counts
        self.assertEqual(t is not None, Fraction(0.1) * 3 == Fraction(0.3))
        self.assertEqual(pp._param((0.0, 0.0), (1.0, 2.0), (3.0, 6.0)), Fraction(1, 3))
        self.assertIsNone(pp._param((0.0, 0.0), (1.0, 2.0 + 2 ** -50), (3.0, 6.0)))
        curves = self.plan.contours[0].curves
        runs = [k for k in range(len(curves) - 1) if pp.exact_collinear_run(curves[k:k + 2])]
        self.assertTrue(runs)
        self.assertFalse(pp.exact_collinear_run(tuple(reversed(curves[runs[0]:runs[0] + 2]))))

    def test_simplification_is_proven_and_reverified(self):
        for seams in self.records:
            source, plan = self.records[seams], self.plans[seams]
            new_plan, groups, rejection = pp.simplify_plan(plan, self.problem.engine)
            self.assertIsNone(rejection)
            self.assertTrue(groups)
            ev = dp.evaluate_deposition_path(new_plan, dp.GeometryContext(
                self.problem.engine, self.problem.supports))
            simplified = json.loads(json.dumps(ev.to_json()))
            proof = pp.prove_simplification(source, simplified, groups)
            self.assertEqual(proof['status'], 'LOSSLESS_PROVEN', proof['checks'])
            self.assertLess(proof['deltas']['operations'][1]['EXTRUDE'],
                            proof['deltas']['operations'][0]['EXTRUDE'])
            self.assertEqual(proof['deltas']['travel_mm'][0], proof['deltas']['travel_mm'][1])
            # the simplified record never passes as the source record
            with self.assertRaises(ValueError):
                dp.validate_deposition_record(simplified, source['identity'])
            self.assertIn('post_transform', simplified['identity'])
            # tampering with the merged material is refused
            bad = deepcopy(simplified)
            k = next(i for i, o in enumerate(bad['operations']) if o['op'] == 'EXTRUDE'
                     and o['curve']['vertex_from'] == groups[0]['vertices'][0]
                     and o['contour_id'] == groups[0]['contour_id'])
            bad['operations'][k]['delta_volume_mm3'] += 1e-6
            self.assertEqual(pp.prove_simplification(source, bad, groups)['status'], 'REJECTED')
            bad = deepcopy(simplified)
            t = next(i for i, o in enumerate(bad['operations']) if o['op'] == 'TRAVEL')
            bad['operations'][t]['q1'] = [v + 1e-9 for v in bad['operations'][t]['q1']]
            self.assertEqual(pp.prove_simplification(source, bad, groups)['status'], 'REJECTED')

    # --- fresh-engine verification, resumable -------------------------------------------
    def test_stream_verification_and_resume(self):
        self.write('v.postir.gz', compress=True)
        path = self.dir / 'v.postir.gz'
        full = pp.verify_stream(path, self.problem.engine)
        self.assertEqual(full['status'], 'VERIFIED', full)
        self.assertEqual(full['segments_verified'], sum(
            o['op'] in pp.EMITTED for o in self.record['operations']))
        cp = self.dir / 'v.checkpoint.json'
        part = pp.verify_stream(path, self.problem.engine, checkpoint=cp, every=2, stop_after=5)
        self.assertEqual(part['status'], 'INTERRUPTED')
        self.assertTrue(cp.is_file())
        resumed = pp.verify_stream(path, self.problem.engine, checkpoint=cp, every=2)
        self.assertEqual(resumed['resumed_from_index'], part['next_index'])
        self.assertFalse(cp.is_file())
        strip = lambda r: {k: v for k, v in r.items() if k != 'resumed_from_index'}
        self.assertEqual(strip(resumed), strip(full))
        # a checkpoint of another IR is refused
        self.write('w.postir', record=self.records[(4, 0)], plates=False)
        pp.verify_stream(path, self.problem.engine, checkpoint=cp, every=1, stop_after=1)
        other = self.dir / 'w.postir'
        self.expect('CHECKPOINT_FOREIGN',
                    lambda: pp.verify_stream(other, self.problem.engine, checkpoint=cp))

    # --- 01.4: multi-objective view ----------------------------------------------------
    def test_pareto_flags_keep_both_trade_offs(self):
        sols = []
        for seams, record in self.records.items():
            m = pp.check_record(record)['metrics']
            sols.append({'id': str(seams), 'objectives': {
                'travel_mm': m['travel_mm'], 'min_certified_slack_mm': m['min_certified_slack_mm']}})
        flags = pp.pareto_flags(sols, {'travel_mm': 'min', 'min_certified_slack_mm': 'max'})
        self.assertTrue(flags[str((3, 1))]['pareto_front'])
        self.assertTrue(flags[str((4, 0))]['pareto_front'])
        self.assertFalse(flags[str((0, 0))]['pareto_front'])
        self.assertEqual(flags[str((0, 0))]['dominated_by'], [str((4, 0))])


if __name__ == '__main__':
    unittest.main()
