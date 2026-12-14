"""TASK-02.7.3 follow-up – densify the boundary-adjacent uniform cells of a
finished TASK-02.7.2 search and test its inference.

The 02.7.2 search assumes that a G0 cell whose 8 evaluated corners share one
state has that state everywhere inside ("inferred"). Here every G2 node inside
the uniform cells that touch a boundary (mixed) cell is evaluated with the
same pose evaluator and settings, and compared with the inferred state.
Disagreements are stored as hidden features and their state changes are
bisected to the 02.7.2 G3 resolution.

Read-only for the source search; own SQLite store (resumable, bound to the
machine identity AND to the source search id recomputed with the current
engine, so a changed engine or setting is refused). Nothing is written to the
learning database, the kinematics, limits or profiles.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import numpy as np

try:
    from . import boundary_search as bs
    from . import coverage_map as cm
    from . import machine_profiles as mp
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import coverage_map as cm
    import machine_profiles as mp

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS samples (
    ia INTEGER, it INTEGER, iz INTEGER, azimuth REAL, tilt REAL, z REAL,
    code INTEGER NOT NULL, cause TEXT, min_margin REAL, z1 REAL, z2 REAL, z3 REAL,
    reason TEXT, inferred_code INTEGER NOT NULL, PRIMARY KEY (ia, it, iz));
CREATE TABLE IF NOT EXISTS transitions (
    axis TEXT, ia INTEGER, it INTEGER, iz INTEGER, lo REAL, hi REAL,
    code_lo INTEGER, code_hi INTEGER, PRIMARY KEY (axis, ia, it, iz, lo));
CREATE TABLE IF NOT EXISTS progress (step TEXT PRIMARY KEY, value TEXT);
"""


def settings_from_meta(data):
    values = dict(data)
    for key in ('scope', 'azimuth_range', 'tilt_range', 'z_range', 'beam_head_y'):
        if values.get(key) is not None:
            values[key] = tuple(values[key])
    return bs.SearchSettings(**values)


class CellDensification:
    def __init__(self, source_dir, out_dir, profile_source=mp.CONFIG_V1_2, processes=1,
                 log=print):
        self.profile_source = profile_source
        self.profile = bs._load_profile(profile_source)
        self.coverage = cm.SearchCoverage(source_dir, self.profile)     # read-only + identity
        meta = {k: json.loads(v) for k, v in self.coverage.db.execute(
            'SELECT key, value FROM meta')}
        self.settings = settings_from_meta(meta['settings'])
        self.lattice = self.coverage.lattice
        recomputed = bs.search_config_id(bs.identity(self.profile), self.settings,
                                         self.lattice.to_json())
        if recomputed != self.coverage.search_config_id:
            raise cm.CoverageError(
                'A forráskeresés más motorral vagy beállítással készült '
                f'({self.coverage.search_config_id} ≠ {recomputed}); nem sűríthető.')
        self.processes = max(1, int(processes))
        self.log = log
        self.path = Path(out_dir) / 'densify.sqlite'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.executescript(SCHEMA)
        self.identity = {'source_search_config_id': self.coverage.search_config_id,
                         'engine_sha256': bs.engine_sha256(),
                         **bs.identity(self.profile)}
        stored = self._meta('identity')
        if stored is None:
            self._set_meta('identity', self.identity)
            self.db.commit()
        elif stored != self.identity:
            raise bs.SearchConfigMismatch('A mentett sűrítés más forráshoz vagy géphez tartozik; '
                                          'nem folytatható.')
        self.cells = self.coverage.boundary_adjacent_cells()
        self.evaluations = 0

    def _meta(self, key):
        row = self.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        return None if row is None else json.loads(row[0])

    def _set_meta(self, key, value):
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, json.dumps(value)))

    def _done(self, step):
        return self.db.execute('SELECT 1 FROM progress WHERE step=?', (step,)).fetchone() \
            is not None

    def _mark(self, step, value=True):
        self.db.execute('INSERT OR REPLACE INTO progress VALUES (?,?)', (step, json.dumps(value)))
        self.db.commit()

    def close(self):
        self.db.commit()
        self.db.close()
        self.coverage.close()

    # -------------------------------------------------------------------------
    def nodes(self):
        """Every not-yet-evaluated G2 node inside the selected uniform cells."""
        lat, cov = self.lattice, self.coverage
        ra, rt, rz = lat.ratio
        done = {(a, t, z) for a, t, z in self.db.execute('SELECT ia, it, iz FROM samples')}
        out = set()
        for ia, it, iz in self.cells:
            for da in range(ra + 1):
                ja = (ia + da) % lat.na if lat.cyclic else ia + da
                for dt in range(rt + 1):
                    for dz in range(rz + 1):
                        node = (ja, it + dt, iz + dz)
                        if not cov.direct[node] and node not in done:
                            out.add(node)
        return sorted(out)

    def _pool(self):
        if self.processes == 1:
            bs._WORKER['evaluator'] = bs.PoseEvaluator(self.profile, self.settings)
            return None
        from multiprocessing import Pool
        return Pool(self.processes, initializer=bs._worker_init,
                    initargs=(self.profile_source, self.settings))

    def _map(self, pool, func, jobs):
        if pool is None:
            for job in jobs:
                yield func(job)
        else:
            yield from pool.imap(func, jobs)

    def run(self, budget=None):
        started = time.time()
        timings = self._meta('timings') or {}
        pool = self._pool()
        try:
            if not self._done('evaluate'):
                t0 = time.time()
                nodes = self.nodes()
                self.log(f'Sűrítés: {len(self.cells)} határ melletti cella, {len(nodes)} új minta')
                size = self.settings.batch_size
                jobs = [(self.lattice, nodes[i:i + size]) for i in range(0, len(nodes), size)]
                filled = self.coverage.filled
                for rows in self._map(pool, bs._eval_nodes, jobs):
                    self.db.executemany(
                        'INSERT OR IGNORE INTO samples VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        [(*r, int(filled[r[0], r[1], r[2]])) for r in rows])
                    self.db.commit()
                    self.evaluations += len(rows)
                    if budget is not None and self.evaluations >= budget:
                        return 'interrupted'
                timings['evaluate'] = timings.get('evaluate', 0) + time.time() - t0
                self._mark('evaluate')
            if not self._done('bisect'):
                t0 = time.time()
                items = self.transitions_to_bisect()
                self.log(f'Rejtett átmenetek felezése: {len(items)}')
                size = max(1, self.settings.batch_size // 8)
                jobs = [(self.lattice, self.settings, items[i:i + size])
                        for i in range(0, len(items), size)]
                for rows in self._map(pool, bs._bisect_job, jobs):
                    self.db.executemany('INSERT OR IGNORE INTO transitions VALUES (?,?,?,?,?,?,?,?)',
                                        rows)
                    self.db.commit()
                timings['bisect'] = timings.get('bisect', 0) + time.time() - t0
                self._mark('bisect')
            return 'complete'
        except KeyboardInterrupt:
            return 'interrupted'
        finally:
            if pool is not None:
                pool.terminate()
            timings['total'] = timings.get('total', 0) + time.time() - started
            self._set_meta('timings', timings)
            self.db.commit()

    def merged_codes(self):
        """Source direct codes + densified codes (else -1) on the lattice."""
        merged = np.where(self.coverage.direct, self.coverage.code, bs.NOT_EVALUATED)
        merged = merged.astype(np.int8)
        for ia, it, iz, code in self.db.execute('SELECT ia, it, iz, code FROM samples'):
            merged[ia, it, iz] = code
        return merged

    def transitions_to_bisect(self):
        """Neighbouring evaluated nodes (tilt / z) with different states where at
        least one node is new (inside the densified cells)."""
        merged = self.merged_codes()
        new = np.zeros(merged.shape, dtype=bool)
        for ia, it, iz in self.db.execute('SELECT ia, it, iz FROM samples'):
            new[ia, it, iz] = True
        items = []
        for axis, k in (('tilt', 1), ('z', 2)):
            sl_lo = (slice(None), slice(None, -1), slice(None)) if k == 1 else \
                (slice(None), slice(None), slice(None, -1))
            sl_hi = (slice(None), slice(1, None), slice(None)) if k == 1 else \
                (slice(None), slice(None), slice(1, None))
            lo, hi = merged[sl_lo], merged[sl_hi]
            mask = (lo >= 0) & (hi >= 0) & (lo != hi) & (new[sl_lo] | new[sl_hi])
            for ia, it, iz in zip(*np.nonzero(mask)):
                items.append((axis, int(ia), int(it), int(iz), int(lo[ia, it, iz]),
                              int(hi[ia, it, iz])))
        return sorted(items)

    def summary(self):
        rows = list(self.db.execute('SELECT code, inferred_code, COUNT(*) FROM samples '
                                    'GROUP BY code, inferred_code'))
        total = sum(n for *_, n in rows)
        agree = sum(n for c, i, n in rows if c == i)
        confusion = {f'{bs.state_label(i)} -> {bs.state_label(c)}': n for c, i, n in rows}
        hidden = list(self.db.execute(
            'SELECT ia, it, iz, azimuth, tilt, z, code, inferred_code, cause, min_margin '
            'FROM samples WHERE code != inferred_code ORDER BY ia, it, iz'))
        cells = set()
        ra, rt, rz = self.lattice.ratio
        cell_of = self.coverage.cell_of
        for ia, it, iz, *_ in hidden:
            cells.add(tuple(int(v) for v in cell_of[ia, it, iz]))
        n_trans = self.db.execute('SELECT COUNT(*) FROM transitions').fetchone()[0]
        return {'cells': len(self.cells), 'evaluated': total, 'agree': agree,
                'disagree': total - agree, 'confusion': confusion,
                'cells_with_hidden_features': len(cells),
                'hidden_examples': [{'azimuth_deg': h[3], 'tilt_deg': h[4], 'plate_z_mm': h[5],
                                     'state': bs.state_label(h[6]),
                                     'inferred': bs.state_label(h[7]), 'cause': h[8],
                                     'min_margin_mm': h[9]} for h in hidden[:40]],
                'bisected_transitions': n_trans, 'identity': self.identity,
                'timings_s': self._meta('timings')}
