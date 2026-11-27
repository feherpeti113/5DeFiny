"""TASK-02.7.5 final validation: pure helpers of scripts/task_02_07_05_validate.py."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('hp_validate',
                                               ROOT / 'scripts' / 'task_02_07_05_validate.py')
hv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hv)
VALID, CLEARANCE, OOL = hv.bs.VALID, hv.bs.CLEARANCE, hv.bs.OUT_OF_LIMITS
TILTS = [0.0, 0.5, 1.0, 1.5, 2.0]


class FinalClassTest(unittest.TestCase):
    def test_five_classes_only(self):
        for cls in hv.hp.CLASSES:
            for primary in ('HEAD_TO_BED', 'BEAM_TO_BED'):
                self.assertIn(hv.final_class(cls, primary)[0], hv.F5)

    def test_mixed_keeps_secondary(self):
        self.assertEqual(hv.final_class('MIXED', 'BEAM_TO_BED'),
                         ('BEAM_TO_BED', 'BEAM_TO_BED', 'HEAD_TO_BED'))
        self.assertEqual(hv.final_class('MIXED', 'HEAD_TO_BED'),
                         ('HEAD_TO_BED', 'HEAD_TO_BED', 'BEAM_TO_BED'))

    def test_other_pair_is_unknown(self):
        self.assertEqual(hv.final_class('OTHER_PAIR', None)[0], 'UNKNOWN')
        self.assertEqual(hv.final_class('OUT_OF_LIMITS', None), ('OUT_OF_LIMITS', None, None))


class AnalyseLineTest(unittest.TestCase):
    def line(self, states, tr=None, heads=None, beams=None):
        z = [0] * len(states)
        return hv.analyse_line(states, TILTS, heads or z, beams or z, tr or {}, 0.5, 0.05)

    def test_resolved(self):
        r = self.line(['FREE', 'FREE', 'HEAD_TO_BED', 'HEAD_TO_BED', 'OUT_OF_LIMITS'],
                      {1: [(0.70, 0.73125, VALID, CLEARANCE, True)]}, heads=[0, 0, 1, 1, 0])
        self.assertEqual(r['exact_status'], 'RESOLVED')
        self.assertAlmostEqual(r['free_tilt_exact_deg'], 0.715625)
        self.assertEqual((r['limited_by'], r['head_first_violation_deg'],
                          r['actuator_limit_first_deg']), ('HEAD_TO_BED', 1.0, 2.0))
        self.assertEqual(r['reentrant'], 0)
        self.assertEqual((r['exact_hi_deg'], r['exact_code_hi']), (0.73125, CLEARANCE))

    def test_unresolved_cases(self):
        states = ['FREE', 'BEAM_TO_BED', 'BEAM_TO_BED', 'FREE', 'FREE']
        self.assertEqual(self.line(states)['exact_status'], 'UNRESOLVED_NO_RECORD')
        wide = self.line(states, {0: [(0.1, 0.3, VALID, CLEARANCE, True)]})
        self.assertEqual(wide['exact_status'], 'UNRESOLVED_TOLERANCE')
        unver = self.line(states, {0: [(0.1, 0.12, VALID, CLEARANCE, False)]})
        self.assertEqual(unver['exact_status'], 'UNRESOLVED_UNVERIFIED')
        self.assertEqual((unver['reentrant'], unver['max_free_tilt_any_deg']), (1, 2.0))

    def test_first_record_of_nonmonotonic_cell(self):
        r = self.line(['FREE', 'FREE', 'HEAD_TO_BED', 'HEAD_TO_BED', 'HEAD_TO_BED'],
                      {1: [(0.9, 0.93, CLEARANCE, VALID, True), (0.6, 0.62, VALID, CLEARANCE, True),
                           (0.95, 0.97, VALID, CLEARANCE, True)]})
        self.assertAlmostEqual(r['free_tilt_exact_deg'], 0.61)

    def test_closed_and_open(self):
        self.assertEqual(self.line(['OUT_OF_LIMITS'] * 5)['exact_status'], 'CLOSED_AT_ZERO_TILT')
        r = self.line(['FREE'] * 5)
        self.assertEqual((r['exact_status'], r['free_tilt_exact_deg']), ('FREE_TO_TILT_MAX', 2.0))


class CompareRowsTest(unittest.TestCase):
    def test_counts(self):
        a = [(1, 2, 'x', 1.0), (2, 2, 'y', 2.0), (3, 0, 'z', 0.0)]
        b = [(1, 2, 'x', 1.0), (2, 2, 'y', 2.5), (4, 0, 'z', 0.0)]
        c, mx = hv.compare_rows(a, b, 1, numeric_cols=(3,))
        self.assertEqual((c['common'], c['only_first'], c['only_second'], c['col3']), (2, 1, 1, 1))
        self.assertAlmostEqual(mx[3], 0.5)
        self.assertEqual(c['col2'], 0)


if __name__ == '__main__':
    unittest.main()
