"""TASK-02.7.6A.1 closing audit: SHA mismatch rebuild, snapshot, manifest verification."""
import hashlib
import importlib.util
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('task_02_07_06a_1_export',
                                              ROOT / 'scripts' / 'task_02_07_06a_1_export.py')
ex = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ex)


def make_db(path):
    con = sqlite3.connect(path)
    con.execute('CREATE TABLE progress (step TEXT PRIMARY KEY, value TEXT)')
    con.execute('CREATE TABLE data (k INTEGER PRIMARY KEY, v REAL)')
    con.executemany('INSERT INTO data VALUES (?,?)', [(i, i * 0.5) for i in range(5000)])
    con.executemany('INSERT INTO progress VALUES (?,?)', [(f's{i}', '{"passed": true}')
                                                          for i in range(30)])
    con.commit()
    con.close()


class ExportAuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_rebuild_reproduces_the_hash_before_a_late_commit(self):
        db = self.dir / 'a.sqlite'
        make_db(db)
        before = ex.sha256(db)
        counter = ex.db_state(db)['change_counter']
        con = sqlite3.connect(db)                     # the late 'report' commit
        con.execute("INSERT INTO progress VALUES ('report', '{\"passed\": true}')")
        con.commit()
        con.close()
        self.assertNotEqual(ex.sha256(db), before)
        rebuilt, pages = ex.rebuild_without_row(db, 'progress', 'step', 'report', counter,
                                                self.dir)
        self.assertEqual(rebuilt, before)
        self.assertTrue(pages)

    def test_snapshot_is_closed_and_row_equal(self):
        db = self.dir / 'a.sqlite'
        make_db(db)
        snap = self.dir / 'snap.sqlite'
        ex.snapshot(db, snap)
        self.assertEqual(ex.table_digests(db), ex.table_digests(snap))
        st = ex.db_state(snap)
        self.assertTrue(st['closed'])
        self.assertEqual(st['journal_mode'], 'delete')
        (self.dir / 'snap.sqlite-journal').write_bytes(b'x')
        self.assertFalse(ex.db_state(snap)['closed'])

    def test_manifest_detects_changes(self):
        bundle = self.dir / 'bundle'
        (bundle / 'sub').mkdir(parents=True)
        (bundle / 'a.txt').write_text('a')
        (bundle / 'sub' / 'b.bin').write_bytes(b'\x00\x01')
        m = ex.write_manifest(bundle)
        self.assertEqual(m['files']['a.txt']['sha256'], hashlib.sha256(b'a').hexdigest())
        self.assertEqual(ex.verify_manifest(bundle), [])
        (bundle / 'a.txt').write_text('A')
        (bundle / 'extra.txt').write_text('x')
        problems = ex.verify_manifest(bundle)
        self.assertIn('eltér: a.txt', problems)
        self.assertIn('nem listázott: extra.txt', problems)
        (bundle / 'sub' / 'b.bin').unlink()
        self.assertIn('hiányzik: sub/b.bin', ex.verify_manifest(bundle))
        json.loads((bundle / 'manifest.json').read_text())

    def test_v2_decision_code_does_not_use_the_empirical_factor(self):
        r = ex.empirical_factor_check()
        self.assertTrue(r['passed'], r['hits'])
        self.assertEqual(r['historical_setting']['TransitionSettings.arc_safety'], 1.05)

    def test_source_digest_survives_a_json_round_trip(self):
        d = ex.source_tree_digest()
        self.assertEqual(list(json.loads(json.dumps(d))), list(d))
        self.assertGreater(d[1], 0)

    def test_llm_pose_decoding(self):
        lat = {'a0': 0.0, 't0': 0.0, 'z0': -22.999999999999996, 'da': 5.0, 'dt': 0.5,
               'dz': 2.0, 'na': 72}
        self.assertEqual(ex._pose(lat, 54, 23, 29), (270.0, 11.5, 35.0))
        self.assertEqual(ex._end(lat, 'azimuth', 71, 0, 9), (0.0, 0.0, -5.0))
        self.assertEqual(ex._end(lat, 'tilt', 35, 0, 9), (175.0, 0.5, -5.0))
        self.assertEqual(ex._end(lat, 'z', 0, 0, 0), (0.0, 0.0, -21.0))


if __name__ == '__main__':
    unittest.main()
