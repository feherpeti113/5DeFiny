"""TASK-02.7.3 follow-up: densification of boundary-adjacent uniform cells."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import numpy as np

try:
    from . import boundary_search as bs
    from . import densify as dn
    from . import machine_profiles as mp
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import densify as dn
    import machine_profiles as mp

SETTINGS = bs.SearchSettings(azimuth_range=(0.0, 30.0), tilt_range=(0.0, 6.0),
                             z_range=(-23.0, 37.0))


class DensifyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.source = Path(cls.tmp.name) / 'search'
        search = bs.BoundarySearch(mp.CONFIG_V1_2, cls.source, SETTINGS, log=lambda *_: None)
        assert search.run() == 'complete'
        search.store.close()
        cls.hash = hashlib.sha256((cls.source / 'search.sqlite').read_bytes()).hexdigest()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def job(self, name, **kw):
        return dn.CellDensification(self.source, Path(self.tmp.name) / name, mp.CONFIG_V1_2,
                                    log=lambda *_: None, **kw)

    def test_densifies_exactly_the_missing_nodes(self):
        job = self.job('a')
        planned = job.nodes()
        self.assertTrue(job.cells and planned)
        self.assertTrue(all(not job.coverage.direct[n] for n in planned))
        self.assertEqual(job.run(), 'complete')
        s = job.summary()
        self.assertEqual(s['evaluated'], len(planned))
        self.assertEqual(s['agree'] + s['disagree'], s['evaluated'])
        for ia, it, iz, inferred in job.db.execute('SELECT ia, it, iz, inferred_code FROM samples'):
            self.assertEqual(inferred, job.coverage.filled[ia, it, iz])
        # same evaluator as the search: a few nodes re-evaluated directly
        ev = bs.PoseEvaluator(job.profile, job.settings)
        for a, t, z, code in list(job.db.execute('SELECT azimuth, tilt, z, code FROM samples'))[::50]:
            self.assertEqual(ev.evaluate(a, t, z).code, code)
        self.assertEqual(job.nodes(), [])                    # nothing left
        job.close()
        self.assertEqual(hashlib.sha256((self.source / 'search.sqlite').read_bytes()).hexdigest(),
                         self.hash)

    def test_resume_and_identity_guard(self):
        job = self.job('b', )
        job.settings = job.settings.__class__(**{**job.settings.__dict__, 'batch_size': 20})
        self.assertEqual(job.run(budget=20), 'interrupted')
        first = job.db.execute('SELECT COUNT(*) FROM samples').fetchone()[0]
        job.close()
        again = self.job('b')
        self.assertEqual(again.run(), 'complete')
        reference = self.job('a2')
        reference.run()
        rows = lambda j: list(j.db.execute('SELECT ia, it, iz, code FROM samples ORDER BY 1,2,3'))
        self.assertGreater(len(rows(again)), first)
        self.assertEqual(rows(again), rows(reference))
        again.close()
        reference.close()
        db = sqlite3.connect(str(Path(self.tmp.name) / 'b' / 'densify.sqlite'))
        db.execute("UPDATE meta SET value=? WHERE key='identity'", (json.dumps({'x': 1}),))
        db.commit()
        db.close()
        with self.assertRaises(bs.SearchConfigMismatch):
            self.job('b')

    def test_hidden_feature_is_reported_and_bisected(self):
        job = self.job('c')
        job.run()
        row = job.db.execute('SELECT ia, it, iz, code FROM samples LIMIT 1').fetchone()
        fake = bs.OUT_OF_LIMITS if row[3] != bs.OUT_OF_LIMITS else bs.VALID
        job.db.execute('UPDATE samples SET code=? WHERE ia=? AND it=? AND iz=?', (fake, *row[:3]))
        s = job.summary()
        self.assertGreaterEqual(s['disagree'], 1)
        self.assertGreaterEqual(s['cells_with_hidden_features'], 1)
        items = job.transitions_to_bisect()
        self.assertTrue(any(tuple(i[1:4]) == tuple(row[:3]) or
                            (i[0] == 'tilt' and (i[1], i[2] + 1, i[3]) == tuple(row[:3])) or
                            (i[0] == 'z' and (i[1], i[2], i[3] + 1) == tuple(row[:3]))
                            for i in items))
        job.close()


if __name__ == '__main__':
    unittest.main()
