"""TASK-02.7.4 – simplified motion-space map: HEAD_TO_BED / BEAM_TO_BED / MIXED.

Built from the finished TASK-02.7.2 search ('all') and the TASK-02.7.3
densification, read-only. No new boundary search is run:

* the per-pair split (head vs beam) is not stored by the search (it keeps only
  the most severe pair), so the pair distances are evaluated with the same
  02.7.2 pose evaluator ON THE EXISTING LATTICE NODES, only where the beam can
  matter at all (see the bound below);
* above the beam bound the beam is excluded analytically: the plate-top
  surface cannot rise more than r·sin(t_max) above its centre (r = half
  diagonal of the top face), so for plate_z > beam_bottom + clearance +
  r·sin(t_max) the beam clearance cannot be violated anywhere in X/Y.

User decision (2026-11-24): the Z carriages and telescopes cannot touch the
examined structure; they are reported as USER_EXCLUDED_FROM_ACTIVE_COLLISION_MAP
(design exclusion, not a geometric proof). Nothing becomes SAFE: the map stays
NOT_SAFE / NOT_FULLY_VALIDATED.

Classes: FREE, HEAD_TO_BED, BEAM_TO_BED, MIXED, OUT_OF_LIMITS, UNKNOWN,
OTHER_PAIR (a violation by a third known part, e.g. the frame).
"""
from __future__ import annotations

import json
import math
import sqlite3
import time
from pathlib import Path

import numpy as np

try:
    from . import boundary_search as bs
    from . import coverage_map as cm
    from . import densify as dn
    from . import machine_profiles as mp
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import coverage_map as cm
    import densify as dn
    import machine_profiles as mp

HEAD_PARTS = ('heater_block', 'head_cover', 'nozzle')
BEAM = 'corexy_beam'
USER_EXCLUDED = ('z_carriage_1', 'z_carriage_2', 'z_carriage_3',
                 'telescope_1', 'telescope_2', 'telescope_3')
USER_EXCLUSION_LABEL = 'USER_EXCLUDED_FROM_ACTIVE_COLLISION_MAP'
NOTES = ('NOT_SAFE', 'NOT_FULLY_VALIDATED')
CLASSES = ('FREE', 'HEAD_TO_BED', 'BEAM_TO_BED', 'MIXED', 'OUT_OF_LIMITS', 'UNKNOWN',
           'OTHER_PAIR')

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pairs (
    ia INTEGER, it INTEGER, iz INTEGER, code INTEGER NOT NULL,
    d_head REAL, d_beam REAL, d_other REAL, other TEXT, PRIMARY KEY (ia, it, iz));
CREATE TABLE IF NOT EXISTS progress (step TEXT PRIMARY KEY, value TEXT);
"""

_WORKER = {}


def _pair_job(job):
    lattice, nodes = job
    ev = bs._WORKER['evaluator']
    out = []
    for ia, it, iz in nodes:
        a, t, z = lattice.value(ia, it, iz)
        r = ev.evaluate(a, t, z)
        d = r.distances
        head = [d[k] for k in d if k in HEAD_PARTS]
        others = {k: v for k, v in d.items() if k not in HEAD_PARTS and k != BEAM}
        other = min(others, key=others.get) if others else None
        out.append((ia, it, iz, r.code, min(head) if head else None, d.get(BEAM),
                    others.get(other) if other else None, other))
    return out


def beam_bound(profile, evaluator):
    """Plate-centre Z above which the beam clearance cannot be violated."""
    beam = next((p for p in evaluator.partners if p.component_id == BEAM), None)
    if beam is None or not beam.boxes:
        return None
    lo, hi = beam.boxes[0].aabb()
    corners = profile.model_to_world(np.array([lo, hi]))
    beam_bottom = float(corners[:, 2].max())                 # world +Z down: bottom = max Z
    plate = profile.registry.get('build_plate').geometry
    size = np.asarray(plate.local_max) - np.asarray(plate.local_min)
    half_diag = 0.5 * math.hypot(*sorted(size)[-2:])
    t_max = math.radians(float(evaluator.machine.bed.max_tilt))
    return {'beam_bottom_world_z_mm': beam_bottom, 'clearance_mm': beam.required,
            'plate_half_diagonal_mm': half_diag, 'max_tilt_deg': math.degrees(t_max),
            'plate_z_bound_mm': beam_bottom + beam.required + half_diag * math.sin(t_max)}


class SimplifiedMap:
    def __init__(self, source_dir, densify_db, out_dir, profile_source=mp.CONFIG_V1_2,
                 processes=1, log=print):
        self.profile_source = profile_source
        self.profile = bs._load_profile(profile_source)
        self.cov = cm.SearchCoverage(source_dir, self.profile)
        meta = {k: json.loads(v) for k, v in self.cov.db.execute('SELECT key, value FROM meta')}
        self.settings = dn.settings_from_meta(meta['settings'])
        recomputed = bs.search_config_id(bs.identity(self.profile), self.settings,
                                         self.cov.lattice.to_json())
        if recomputed != self.cov.search_config_id:
            raise cm.CoverageError('A forráskeresés más motorral/beállítással készült.')
        self.lattice = self.cov.lattice
        self.evaluator = bs.PoseEvaluator(self.profile, self.settings)
        self.bound = beam_bound(self.profile, self.evaluator)
        self.processes, self.log = max(1, int(processes)), log
        # direct flags: search samples + densified samples
        self.direct = self.cov.direct.copy()
        self.densified = 0
        if densify_db and Path(densify_db).is_file():
            dd = sqlite3.connect(f'file:{densify_db}?mode=ro', uri=True)
            ident = json.loads(dd.execute("SELECT value FROM meta WHERE key='identity'")
                               .fetchone()[0])
            if ident.get('source_search_config_id') != self.cov.search_config_id:
                raise cm.CoverageError('A sűrítés más kereséshez tartozik.')
            for ia, it, iz, code in dd.execute('SELECT ia, it, iz, code FROM samples'):
                if code != self.cov.filled[ia, it, iz]:
                    raise cm.CoverageError('A sűrítés eltér a következtetéstől; előbb azt kell '
                                           'feldolgozni.')
                self.direct[ia, it, iz] = True
                self.densified += 1
            dd.close()
        self.path = Path(out_dir) / 'pairs.sqlite'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.executescript(SCHEMA)
        self.identity = {'source_search_config_id': self.cov.search_config_id,
                         'engine_sha256': bs.engine_sha256(), **bs.identity(self.profile)}
        stored = self.db.execute("SELECT value FROM meta WHERE key='identity'").fetchone()
        if stored is None:
            self.db.execute('INSERT INTO meta VALUES (?,?)', ('identity', json.dumps(self.identity)))
            self.db.commit()
        elif json.loads(stored[0]) != self.identity:
            raise bs.SearchConfigMismatch('A mentett párfelbontás más forráshoz tartozik.')

    def close(self):
        self.db.commit()
        self.db.close()
        self.cov.close()

    # -- pair pass ---------------------------------------------------------------
    def pass_limit_index(self):
        """Last z index evaluated per pair: one G0 step beyond the beam bound."""
        lat = self.lattice
        z_lim = self.bound['plate_z_bound_mm'] + 5.0 * lat.dz if self.bound else lat.z0
        return min(lat.nz - 1, int(math.floor((z_lim - lat.z0) / lat.dz)))

    def run(self, budget=None):
        lat = self.lattice
        izmax = self.pass_limit_index()
        done = {(a, t, z) for a, t, z in self.db.execute('SELECT ia, it, iz FROM pairs')}
        nodes = [(ia, it, iz) for ia in range(lat.na) for it in range(lat.nt)
                 for iz in range(izmax + 1) if (ia, it, iz) not in done]
        self.log(f'Párfelbontás: {len(nodes)} rácspont (Z ≤ {lat.z0 + izmax * lat.dz:.0f} mm)')
        size = self.settings.batch_size
        jobs = [(lat, nodes[i:i + size]) for i in range(0, len(nodes), size)]
        t0, count = time.time(), 0
        if self.processes == 1:
            bs._WORKER['evaluator'] = self.evaluator
            results = map(_pair_job, jobs)
            pool = None
        else:
            from multiprocessing import Pool
            pool = Pool(self.processes, initializer=bs._worker_init,
                        initargs=(self.profile_source, self.settings))
            results = pool.imap(_pair_job, jobs)
        try:
            for rows in results:
                self.db.executemany('INSERT OR IGNORE INTO pairs VALUES (?,?,?,?,?,?,?,?)', rows)
                self.db.commit()
                count += len(rows)
                if budget is not None and count >= budget:
                    return 'interrupted'
        except KeyboardInterrupt:
            return 'interrupted'
        finally:
            if pool is not None:
                pool.terminate()
            prev = self.db.execute("SELECT value FROM meta WHERE key='pair_seconds'").fetchone()
            total = (json.loads(prev[0]) if prev else 0.0) + time.time() - t0
            self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',
                            ('pair_seconds', json.dumps(total)))
            self.db.commit()
        return 'complete'

    # -- classification ----------------------------------------------------------
    def _pair_state(self, d):
        if d is None or not math.isfinite(d):
            return bs.VALID
        if d <= self.evaluator.touch:
            return bs.INTERSECTION
        if d < self.bound['clearance_mm'] - self.evaluator.tolerance:
            return bs.CLEARANCE
        return bs.VALID

    def classify(self, code, d_head, d_beam, d_other):
        """(class, primary pair, primary state code, primary distance)."""
        if code == bs.OUT_OF_LIMITS:
            return 'OUT_OF_LIMITS', None, code, None
        if code == bs.UNKNOWN:
            return 'UNKNOWN', None, code, None
        req = self.bound['clearance_mm']
        h, b, o = self._pair_state(d_head), self._pair_state(d_beam), self._pair_state(d_other)
        cand = [(s, -(d - req), name, d) for s, d, name in
                ((h, d_head, 'HEAD_TO_BED'), (b, d_beam, 'BEAM_TO_BED')) if d is not None]
        if not h and not b:
            if o:
                return 'OTHER_PAIR', 'OTHER', o, d_other
            near = min(cand, key=lambda c: -c[1]) if cand else (0, 0, None, None)
            return 'FREE', near[2], bs.VALID, near[3]
        primary = max(c for c in cand if c[0])                   # most severe, then tightest
        cls = 'MIXED' if (h and b) else primary[2]
        return cls, primary[2], primary[0], primary[3]

    def nodes(self):
        """Yield one simplified record per lattice node."""
        lat, cov = self.lattice, self.cov
        izmax = self.pass_limit_index()
        pairs = {}
        for ia, it, iz, code, dh, db, do, other in self.db.execute('SELECT * FROM pairs'):
            pairs[(ia, it, iz)] = (code, dh, db, do)
        req = self.bound['clearance_mm']
        fp = self.identity['machine_fingerprint']
        for ia in range(lat.na):
            for it in range(lat.nt):
                for iz in range(lat.nz):
                    a, t, z = lat.value(ia, it, iz)
                    key = (ia, it, iz)
                    search_code = int(cov.filled[key])
                    direct = bool(self.direct[key])
                    if key in pairs:
                        code, dh, db, do = pairs[key]
                        source = 'pair_eval'
                    else:
                        code, dh, db, do = search_code, None, None, None
                        if direct and code not in (bs.OUT_OF_LIMITS, bs.UNKNOWN):
                            margin = cov.margin[key]
                            cause = cov.causes[cov.cause_id[key]] if cov.cause_id[key] >= 0 \
                                else None
                            if cause in HEAD_PARTS and not math.isnan(margin):
                                dh = float(margin) + req
                        source = 'search+beam_bound'
                        if code in (bs.CLEARANCE, bs.INTERSECTION) and dh is None:
                            dh = 0.0 if code == bs.INTERSECTION else None
                    if key not in pairs and code in (bs.CLEARANCE, bs.INTERSECTION):
                        src = key if cov.direct[key] else tuple(int(v) for v in cov.cell_of[key])
                        cid = cov.cause_id[src] if src[0] >= 0 else -1
                        cause = cov.causes[cid] if cid >= 0 else None
                        cls = 'HEAD_TO_BED' if cause in HEAD_PARTS else 'OTHER_PAIR'
                        pair, pcode, dist = cls, code, dh
                    else:
                        cls, pair, pcode, dist = self.classify(code, dh, db, do)
                    yield {
                        'azimuth_deg': round(a, 3), 'tilt_deg': round(t, 3),
                        'plate_z_mm': round(z, 3), 'state': cls,
                        'state_detail': None if cls in ('FREE', 'OUT_OF_LIMITS', 'UNKNOWN')
                        else bs.STATE_NAMES[pcode][1],
                        'critical_pair': pair,
                        'min_distance_mm': None if dist is None else round(dist, 4),
                        'head_distance_mm': None if dh is None else round(dh, 4),
                        'beam_distance_mm': None if db is None else round(db, 4),
                        'beam_excluded_by_bound': key not in pairs and iz > izmax,
                        'inspection': 'direct' if (direct or key in pairs) else 'inferred',
                        'search_inspection': 'direct' if direct else 'inferred',
                        'pair_source': source,
                        'search_state': bs.state_label(search_code) if search_code >= 0 else None,
                        'machine_fingerprint': fp}

    def consistency(self):
        """Pair pass vs the search: identical state wherever the search is direct."""
        bad, checked = [], 0
        for ia, it, iz, code, *_ in self.db.execute('SELECT * FROM pairs'):
            if self.direct[ia, it, iz]:
                checked += 1
                if code != self.cov.filled[ia, it, iz]:
                    bad.append((ia, it, iz, code, int(self.cov.filled[ia, it, iz])))
        beam_above = self.db.execute(
            'SELECT COUNT(*) FROM pairs WHERE d_beam IS NOT NULL AND d_beam < ?',
            (self.bound['clearance_mm'],)).fetchone()[0]
        above = 0
        lat = self.lattice
        zb = self.bound['plate_z_bound_mm']
        for (iz,) in self.db.execute('SELECT iz FROM pairs WHERE d_beam < ?',
                                     (self.bound['clearance_mm'],)):
            if lat.z0 + iz * lat.dz > zb:
                above += 1
        inferred_disagree = 0
        for ia, it, iz, code, *_ in self.db.execute('SELECT * FROM pairs'):
            if not self.direct[ia, it, iz] and code != self.cov.filled[ia, it, iz]:
                inferred_disagree += 1
        return {'direct_nodes_checked': checked, 'direct_mismatches': len(bad),
                'mismatch_examples': bad[:10], 'beam_violations': beam_above,
                'beam_violations_above_bound': above,
                'inferred_nodes_disagreeing_with_pair_eval': inferred_disagree}
