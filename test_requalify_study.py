"""TASK-02.7.6A.1: re-qualification script (status combination, codes, endpoint bound)."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'task_02_07_06a_1_requalify.py'


def _load():
    spec = importlib.util.spec_from_file_location('task_02_07_06a_1_requalify', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rq = _load()
mt, mb, cbk = rq.mt, rq.mb, rq.cbk


class CombineTest(unittest.TestCase):
    def test_ndv_needs_all_four_certificates(self):
        ndv = mt.NO_DETECTED_VIOLATION
        self.assertEqual(rq.combine(ndv, True, True, True, True), ndv)
        for args in ((False, True, True, True), (True, None, True, True),
                     (True, True, None, True), (True, True, True, None)):
            self.assertEqual(rq.combine(ndv, *args), mt.UNRESOLVED, args)
        self.assertEqual(rq.combine(ndv, True, False, True, True), mt.ACTUATOR_LIMIT)
        self.assertEqual(rq.combine(mt.CLEARANCE_VIOLATION, False, False, True, True),
                         mt.ACTUATOR_LIMIT)
        self.assertEqual(rq.combine(mt.INTERSECTION, False, True, True, True), mt.INTERSECTION)
        self.assertEqual(rq.combine(mt.UNRESOLVED, False, True, True, True), mt.UNRESOLVED)

    def test_certificate_bits(self):
        c = rq.CERT
        self.assertEqual(rq.cert_flags(True, True, True, True),
                         c['GEOMETRY_OK'] | c['ACTUATOR_OK'] | c['MECHANICS_OK'] |
                         c['INTERPOLATION_CHECKED'])
        f = rq.cert_flags(True, None, True, True)
        self.assertTrue(f & c['KINEMATIC_UNCHECKED'])
        self.assertFalse(f & c['ACTUATOR_OK'])
        self.assertTrue(rq.cert_flags(False, False, True, True) & mt.F_ACTUATOR)

    def test_reason_and_method(self):
        base = {'status': mt.UNRESOLVED, 'flags': mt.F_UNBOUNDED | mt.F_TIE}
        self.assertEqual(rq.geo_reason(base), 'BOUND_NOT_CLOSED_AT_MIN_DU')
        self.assertEqual(rq.geo_reason({**base, 'flags': mt.F_BUDGET}), 'SAMPLE_BUDGET')
        self.assertEqual(rq.geo_reason({'status': mt.CLEARANCE_VIOLATION, 'flags': 1}),
                         'VIOLATION')
        self.assertEqual(rq.geo_method({'status': mt.NO_DETECTED_VIOLATION,
                                        'flags': mb.F_SEPARATION}), 'ADAPTIVE_SEPARATION_V2')
        self.assertEqual(rq.geo_method({'status': mt.NO_DETECTED_VIOLATION, 'flags': 0}),
                         'ADAPTIVE_SPEED_V2')


class CodebookV2Test(unittest.TestCase):
    def test_v2_is_an_append_only_extension(self):
        book = cbk.DEFAULT
        self.assertEqual(book.version, 2)
        v1 = cbk.Codebook.from_json(book.to_json())
        v1.version = 1
        for ns in ('t02761.geo_method', 't02761.reason', 't02761.stratum'):
            del v1.ns[ns]
        for bit in (32768, 65536):
            del v1.ns['t0276a.flag']['codes'][bit]
        self.assertTrue(book.extends(v1))
        self.assertEqual(book.name('t0276a.flag', 32768 | 64), 'TIE|SEPARATION_CERTIFICATE')
        self.assertEqual(book.name('t02761.geo_method', 1), 'ENDPOINT_SPEED_V2')
        for name, code in rq.GEO_METHODS.items():
            self.assertEqual(book.name('t02761.geo_method', code), name)
        for name, code in rq.REASONS.items():
            self.assertEqual(book.name('t02761.reason', code), name)
        self.assertEqual(rq.mb.F_SEPARATION, 32768)
        self.assertEqual(rq.mb.F_GEOM_V1_ONLY, 65536)


class EndpointBoundTest(unittest.TestCase):
    def fake(self):
        q = rq.Requalify.__new__(rq.Requalify)
        q.tol = 1e-6
        q.ck = types.SimpleNamespace(groups={g: {'required': 5.0} for g in mb.GROUPS})
        return q

    def test_vectorised_bound_matches_the_formula(self):
        q = self.fake()
        na, nt, nz = 3, 2, 3
        rng = np.random.default_rng(1)
        D = rng.uniform(5.0, 9.0, (na, nt, nz, 3))
        M = rng.uniform(50, 60, (na, nt, nz, 3))
        OK = np.ones((na, nt, nz), bool)
        travel = rng.uniform(0.5, 6.0, (na, nt))
        SH = {'z': {'travel': travel, 'ok': np.ones((na, nt), bool),
                    'F0': np.zeros((na, nt, 3)), 'dm': np.zeros((na, nt, 3))}}
        lb, closed, res_ok, both, _ = q.endpoint_v2(mt.POSE_LINEAR, 'C', 'z', SH, (M, D, OK))
        for ia in range(na):
            for it in range(nt):
                for iz in range(nz - 1):
                    a = D[ia, it, iz] - 5.0 - mb.EVAL_MARGIN_MM
                    b = D[ia, it, iz + 1] - 5.0 - mb.EVAL_MARGIN_MM
                    want = min(min(0.5 * (x + y - travel[ia, it]), x, y) for x, y in zip(a, b))
                    self.assertAlmostEqual(lb[ia, it, iz], want, places=12)
                    self.assertEqual(bool(closed[ia, it, iz]), want >= -1e-6)
        # JOINT: an end motor residual beyond the profile's inflation keeps the edge open
        M2 = np.zeros((na, nt, nz, 3))
        M2[..., :] = -np.arange(nz)[None, None, :, None] * 2.0
        SH['z']['dm'] = np.full((na, nt, 3), -2.0)
        _, closed, res_ok, _, _ = q.endpoint_v2(mt.JOINT_LINEAR, 'C', 'z', SH, (M2, D * 0 + 50, OK))
        self.assertTrue(res_ok.all() and closed.all())
        M2[0, 0, 1, 0] += 1e-6
        _, closed, res_ok, _, _ = q.endpoint_v2(mt.JOINT_LINEAR, 'C', 'z', SH, (M2, D * 0 + 50, OK))
        self.assertFalse(res_ok[0, 0, 0] or res_ok[0, 0, 1])
        self.assertFalse(closed[0, 0, 0] or closed[0, 0, 1])
        self.assertTrue(closed[1, 1, 0])

    def test_old_results_are_opened_read_only(self):
        conn = rq.ro(rq.OLD_DB) if rq.OLD_DB.is_file() else None
        if conn is None:
            self.skipTest('a TASK-02.7.6A adatbázis nincs meg')
        with self.assertRaises(Exception):
            conn.execute('CREATE TABLE should_fail (x INTEGER)')
        conn.close()


if __name__ == '__main__':
    unittest.main()
