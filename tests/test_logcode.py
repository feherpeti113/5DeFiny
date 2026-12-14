"""LOG-CODE-01: codebook and lossless coded block storage."""
import importlib.util
import math
import sqlite3
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('log_code_01', ROOT / 'scripts' / 'log_code_01.py')
lc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lc)
bsf, cbk = lc.bsf, lc.cbk
_SAVED = list(sys.path)
sys.path.insert(0, str(lc.SOURCE))
try:
    from core.machine import boundary_search as bs                  # noqa: E402
    from core.machine import head_position_search as hp             # noqa: E402
    from core.machine import motion_transition as mt                # noqa: E402
    from core.machine import motion_bound as mb                     # noqa: E402
finally:
    sys.path[:] = _SAVED
VALIDATION = (ROOT / 'headless_results' / 'task_02_07_05_final' / lc.FP /
              'hpfinal-8a8cfe7f6abe27d7f040' / 'validation.sqlite')

def lc_cert_flags():
    spec = importlib.util.spec_from_file_location('mt_study_cert', ROOT / 'scripts' /
                                                  'task_02_07_06a_transitions.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.CERT_FLAGS


ODD_FLOATS = [-0.0, 0.0, 5e-324, 1.7976931348623157e308, -math.inf, math.inf,
              0.1, 1 / 3, -4.9999999999999964, 1.7763568394002505e-15]
BIG_INTS = [0, -1, 2 ** 63 - 1, -2 ** 63, 2 ** 40, -7]


def same_rows(a, b):
    return len(a) == len(b) and all(len(x) == len(y) and all(lc.same(u, v) for u, v in zip(x, y))
                                    for x, y in zip(a, b))


class CodebookTest(unittest.TestCase):
    def test_global_ids_are_unique(self):
        book = cbk.Codebook()
        self.assertEqual(len(book.global_ids), sum(len(n['codes']) for n in book.ns.values()))
        bad = {'a.x': ('enum', 100, {0: 'A'}, []), 'b.y': ('enum', 100, {0: 'B'}, [])}
        with self.assertRaises(cbk.CodebookError):
            cbk.Codebook(bad)
        with self.assertRaises(cbk.CodebookError):
            cbk.Codebook({'f': ('flags', 100, {3: 'NOT_A_BIT'}, [])})

    def test_meanings_equal_the_engine_constants(self):
        book = cbk.DEFAULT
        self.assertEqual([book.name('t0276a.status', i) for i in range(5)], list(mt.STATUSES))
        self.assertEqual([book.name('t0276a.rule', i) for i in range(2)], list(mt.RULES))
        flags = book.ns['t0276a.flag']['codes']
        self.assertEqual({b: n for n, b in mt.FLAGS.items()},
                         {b: n for b, n in flags.items() if b < 1024})
        self.assertEqual({b: n for n, b in lc_cert_flags().items()},
                         {b: n for b, n in flags.items() if 1024 <= b < 32768})
        # TASK-02.7.6A.1 (codebook v2, appended)
        self.assertEqual({b: n for n, b in mb.FLAGS_V2.items()},
                         {b: n for b, n in flags.items() if b >= 32768})
        self.assertEqual([book.name('t0276a.pair', i) for i in range(4)],
                         [str(p) for p in mt.PAIRS])
        self.assertEqual([book.name('engine.sample_state', i) for i in range(5)],
                         [bs.state_label(i) for i in range(5)])
        self.assertEqual([book.name('hp.class', i) for i in range(7)], list(hp.CLASSES))

    @unittest.skipUnless(lc.SOURCE_DB.is_file() and VALIDATION.is_file(), 'no study DBs')
    def test_source_codes_tables_agree(self):
        for source, path in (('transitions_0276a', lc.SOURCE_DB),
                             ('validation_0275', VALIDATION)):
            db = lc.ro(path)
            rows = db.execute('SELECT kind, code, name FROM codes').fetchall()
            db.close()
            self.assertEqual(cbk.DEFAULT.verify_source_codes(source, rows), [], source)
        # the same kind name has different meanings → separate namespaces
        self.assertNotEqual(cbk.DEFAULT.name('v0275.origin', 0),
                            cbk.DEFAULT.name('t0276a.origin', 0))

    def test_unknown_and_future_codes(self):
        book = cbk.DEFAULT
        self.assertEqual(book.name('t0276a.status', 9), 'UNKNOWN<t0276a.status:9>')
        self.assertEqual(book.name('no.such', 1), 'UNKNOWN<no.such:1>')
        self.assertEqual(book.flag_names('t0276a.flag', 64 | (1 << 20)),
                         ['TIE', 'UNKNOWN_BIT_20'])
        self.assertFalse(book.is_known('t0276a.flag', 1 << 20))
        newer = cbk.Codebook.from_json(book.to_json())
        newer.ns['t0276a.status']['codes'][5] = 'FUTURE_STATUS'
        newer.version = 2
        self.assertTrue(newer.extends(book))
        changed = cbk.Codebook.from_json(book.to_json())
        changed.ns['t0276a.status']['codes'][1] = 'RENAMED'
        self.assertFalse(changed.extends(book))


class BlockStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, tables, **kw):
        path = self.dir / name
        with bsf.BlockWriter(path, {'test': name}, **kw) as w:
            for t, cols, pk, rows, opts in tables:
                w.add_table(t, cols, pk, **opts)
                w.append(t, rows)
        return path

    def test_every_type_round_trips_exactly(self):
        rows = []
        for i in range(500):
            rows.append((i, BIG_INTS[i % len(BIG_INTS)], ODD_FLOATS[i % len(ODD_FLOATS)],
                         None if i % 7 == 0 else f'ű-{i % 3}', f'egyedi {i} ✓',
                         None if i % 5 else bytes([i % 256, 0, 255]),
                         [1, 2.5, 'x', None, b'\x00'][i % 5], None if i % 3 else i * 1.5))
        cols = ['k', 'big', 'f', 'dict_text', 'plain_text', 'blob', 'mixed', 'nullable_real']
        path = self.write('types.fxcb', [('t', cols, ['k'], rows, {})], block_rows=128)
        with bsf.BlockReader(path) as r:
            self.assertTrue(r.status['committed'])
            self.assertTrue(same_rows(list(r.rows('t')), rows))
            self.assertEqual(r.lookup('t', (321,)), rows[321])
            self.assertIsNone(r.lookup('t', (9999,)))
            for row in rows:                     # single-value fast path == full decode
                self.assertTrue(same_rows([r.lookup('t', (row[0],))], [row]), row)
            self.assertEqual(r.verify(), [])

    def test_derived_ids_are_kept_even_when_wrong(self):
        lat = {'na': 72, 'nt': 61, 'nz': 81, 'axis_azimuth': 0, 'axis_tilt': 1, 'axis_z': 2}
        rows = [(ia, it, iz, (ia * 61 + it) * 81 + iz + (7 if ia == 3 and it == 2 else 0))
                for ia in range(5) for it in range(10) for iz in range(0, 81, 9)]
        derive = {'sid': ['state_id', ['ia', 'it', 'iz'], lat]}
        path = self.write('derive.fxcb', [('n', ['ia', 'it', 'iz', 'sid'], ['ia', 'it', 'iz'],
                                           rows, {'derive': derive})])
        with bsf.BlockReader(path) as r:
            self.assertEqual(list(r.rows('n')), rows)
            for row in rows[::11]:
                self.assertEqual(r.lookup('n', row[:3]), row)
            params = r._page(r.entries('n')[0], 0)[2]['sid'][2]
            self.assertTrue(params['residual'])

    def test_partition_select_and_ordered_merge(self):
        rows = [(k, 0 if k % 37 else (1 if k % 2 else 4), k * 0.25) for k in range(5000)]
        path = self.write('part.fxcb', [('g', ['k', 'status', 'v'], ['k'], rows, {
            'partition': {'column': 'status', 'common': [0]},
            'codes': {'status': 't0276a.status'}})], block_rows=1000, detail_block_rows=16)
        with bsf.BlockReader(path) as r:
            self.assertEqual(list(r.rows('g')), rows)
            bad = r.select('g', 'status', [1, 4])
            self.assertEqual(bad, [x for x in rows if x[1]])
            self.assertEqual(r.lookup('g', (37,)), rows[37])
            self.assertEqual(r.row_count('g', ('detail',)), len(bad))
            # zone maps: the frequent-state blocks are skipped by a violation query
            self.assertTrue(all(e.header['zone']['status'] == [0, 0]
                                for e in r.entries('g', ('data',))))

    def test_interrupted_and_damaged_files(self):
        rows = [(k, float(k)) for k in range(20000)]
        path = self.write('big.fxcb', [('t', ['k', 'v'], ['k'], rows, {})], block_rows=1000)
        data = path.read_bytes()
        cut = self.dir / 'cut.fxcb'
        cut.write_bytes(data[:len(data) // 2])
        with bsf.BlockReader(cut) as r:
            self.assertFalse(r.status['committed'])
            self.assertTrue(r.status['recovered'])
            got = list(r.rows('t'))
            self.assertGreater(len(got), 0)
            self.assertEqual(got, rows[:len(got)])                  # intact prefix only
            self.assertEqual(len(got) % 1000, 0)
        # crash before the commit
        w = bsf.BlockWriter(self.dir / 'abort.fxcb', {})
        w.add_table('t', ['k', 'v'], ['k'])
        w.append('t', rows[:2500])
        w.flush_table('t')
        w.abort()
        with bsf.BlockReader(self.dir / 'abort.fxcb') as r:
            self.assertFalse(r.status['committed'])
            self.assertEqual(list(r.rows('t')), rows[:2500])
        # one flipped byte: detected by CRC, the other blocks stay readable
        with bsf.BlockReader(path) as r:
            e = r.entries('t')[7]
            pos = r.page_span(e, 0)[0] + 3
        bad = bytearray(data[:-20])                                    # no trailer: scan
        bad[pos] ^= 0x55
        flip = self.dir / 'flip.fxcb'
        flip.write_bytes(bytes(bad))
        with bsf.BlockReader(flip) as r:
            self.assertEqual(len(r.status['damaged_blocks']), 1)
            got = list(r.rows('t'))
            self.assertEqual(len(got), 19000)
            self.assertEqual(got, rows[:7000] + rows[8000:])

    def test_unknown_codes_are_kept_and_reported(self):
        rows = [(1, 0, 0), (2, 7, (1 << 20) | 64), (3, 4, 16)]
        path = self.write('future.fxcb', [('t', ['k', 'status', 'flags'], ['k'], rows, {
            'codes': {'status': 't0276a.status', 'flags': 't0276a.flag'}})])
        with bsf.BlockReader(path) as r:
            self.assertEqual(list(r.rows('t')), rows)
            self.assertEqual(r.unknown_codes(), {'t.status': [7], 't.flags': [(1 << 20) | 64]})
            self.assertEqual(r.codebook.name('t0276a.status', 7), 'UNKNOWN<t0276a.status:7>')

    def test_newer_format_is_refused(self):
        path = self.write('v.fxcb', [('t', ['k'], ['k'], [(1,)], {})])
        data = bytearray(path.read_bytes())
        struct.pack_into('<I', data, 8, bsf.FORMAT_VERSION + 1)
        path.write_bytes(bytes(data))
        with self.assertRaises(bsf.FormatError):
            bsf.BlockReader(path)


@unittest.skipUnless(lc.SOURCE_DB.is_file(), 'TASK-02.7.6A database not present')
class RealDataTest(unittest.TestCase):
    def test_sample_conversion_is_lossless_and_restorable(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample, fx = Path(tmp) / 's.sqlite', Path(tmp) / 's.fxcb'
            lc.make_sample_sqlite(lc.SOURCE_DB, sample, 3000, limit_all=True)
            lc.convert(sample, fx, log=lambda *_: None)
            res = lc.verify(sample, fx)
            self.assertTrue(res['ok'], res)
            self.assertEqual(res['tables'][lc.MAIN]['rows'], 3000)
            self.assertGreater(res['sliver_cases']['rows'], 0)
            restored = Path(tmp) / 'r.sqlite'
            lc.restore_sqlite(fx, restored)
            a, b = lc.ro(sample), lc.ro(restored)
            for (name,) in a.execute("SELECT name FROM sqlite_master WHERE type='table'"):
                self.assertEqual(a.execute(f'SELECT * FROM "{name}" ORDER BY 1').fetchall(),
                                 b.execute(f'SELECT * FROM "{name}" ORDER BY 1').fetchall(),
                                 name)
            a.close()
            b.close()


if __name__ == '__main__':
    unittest.main()
