"""TASK-02.7.5 – head-position dependent boundary search.

The TASK-02.7.2 generational search (G0 → G1 → G2 → G3) is reused unchanged;
only the pose evaluator differs: instead of the swept "head anywhere" box the
head parts and the gantry beam are placed at ONE given head XY (the beam
follows the head: head_y = beam_y − 10, from the active profile kinematics).

Because the head/beam box at one XY lies inside the swept box, every partner
distance is ≥ the swept one: a pose that was VALID or OUT_OF_LIMITS in the
"head anywhere" search keeps its state, only collision states can become
free. ``check_monotonic`` verifies this on every sample.

Nothing here is SAFE: missing structure geometry (frame posts) stays
NOT_FULLY_VALIDATED, the Z carriages / telescopes stay
USER_EXCLUDED_FROM_ACTIVE_COLLISION_MAP (design decision, not a proof).
"""
from __future__ import annotations

import hashlib
import inspect
import json
import math
import sqlite3
from pathlib import Path

try:
    from . import boundary_search as bs
    from . import machine_geometry as mg
    from . import simplified_map as sm
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import machine_geometry as mg
    import simplified_map as sm

HP_VERSION = '1'
HEAD_PARTS = sm.HEAD_PARTS
BEAM = sm.BEAM
CLEARANCE_MM = 5.0
CLASSES = ('FREE', 'HEAD_TO_BED', 'BEAM_TO_BED', 'MIXED', 'OUT_OF_LIMITS', 'UNKNOWN',
           'OTHER_PAIR')
CLASS_CODE = {name: i for i, name in enumerate(CLASSES)}
NOT_IN_REFERENCE = -1

PAIR_SCHEMA = """
CREATE TABLE IF NOT EXISTS pair_samples (
    ia INTEGER, it INTEGER, iz INTEGER, code INTEGER NOT NULL,
    d_head REAL, d_beam REAL, d_other REAL, other TEXT, PRIMARY KEY (ia, it, iz));
"""

RESULT_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS positions (
    name TEXT PRIMARY KEY, head_x REAL, head_y REAL, beam_y REAL,
    search_config_id TEXT, status TEXT, search_seconds REAL, direct_seconds REAL,
    samples INTEGER, transitions INTEGER, direct_nodes INTEGER, summary TEXT);
CREATE TABLE IF NOT EXISTS node_states (
    position TEXT, ia INTEGER, it INTEGER, iz INTEGER,
    reference_state TEXT, state TEXT, primary_pair TEXT, state_detail TEXT,
    d_head REAL, d_beam REAL, d_other REAL, search_state TEXT,
    PRIMARY KEY (position, ia, it, iz));
CREATE TABLE IF NOT EXISTS limits (
    position TEXT, azimuth_deg REAL, plate_z_mm REAL,
    reference_free_tilt_deg REAL, free_tilt_deg REAL, gain_deg REAL,
    reference_free_tilt_exact_deg REAL, free_tilt_exact_deg REAL, gain_exact_deg REAL,
    reference_limited_by TEXT, limited_by TEXT,
    head_first_violation_deg REAL, beam_first_violation_deg REAL,
    actuator_limit_first_deg REAL,
    PRIMARY KEY (position, azimuth_deg, plate_z_mm));
"""


class HeadPositionError(ValueError):
    pass


def module_sha256():
    """Hash of the code that decides sample states (evaluator, workers, search).

    Reporting / verification helpers are left out on purpose: changing them
    must not invalidate finished searches.
    """
    parts = [HP_VERSION] + [inspect.getsource(obj) for obj in (
        HeadPositionEvaluator, _hp_worker_init, _hp_eval_nodes, head_position_config_id,
        HeadPositionSearch, _direct_job, pair_state, classify)]
    return hashlib.sha256('\n'.join(parts).encode('utf-8')).hexdigest()


# ---------------------------------------------------------------------------
# Evaluator: head and beam at one XY
# ---------------------------------------------------------------------------

class HeadPositionEvaluator(bs.PoseEvaluator):
    """PoseEvaluator with the head parts and the beam at one fixed head XY."""

    def __init__(self, profile, settings, head_xy):
        self.head_xy = (float(head_xy[0]), float(head_xy[1]))
        super().__init__(profile, settings)

    def head_range(self):
        corners = self._head_corners()
        return ((min(c[0] for c in corners), max(c[0] for c in corners)),
                (min(c[1] for c in corners), max(c[1] for c in corners)))

    def _build_partners(self):
        (x0, x1), (y0, y1) = self.head_range()
        x, y = self.head_xy
        if not (x0 - 1e-9 <= x <= x1 + 1e-9 and y0 - 1e-9 <= y <= y1 + 1e-9):
            raise HeadPositionError(f'A fejpozíció ({x}, {y}) kívül esik a fej mozgástartományán '
                                    f'(X {x0}…{x1}, Y {y0}…{y1}).')
        m = self.machine
        m.set_head_xy(x, y)                     # stays there: registry.check sees the same
        plate_group = self.registry.get(bs.PLATE).motion_group
        scope = set(self.settings.scope)
        for spec in self.registry:
            cid = spec.component_id
            if cid == bs.PLATE or spec.motion_group == plate_group:
                continue
            if frozenset((bs.PLATE, cid)) in self.registry.allowed_contacts:
                self.allowed.append(cid)
                continue
            if scope and cid not in scope:
                continue
            required = max(self.plate_clearance, float(spec.clearance_mm))
            if spec.geometry is None:
                self.unchecked.append({'component': cid, 'status': spec.status,
                                       'motion_group': spec.motion_group,
                                       'group': mg.EVOLVE_GROUP_OF.get(cid)})
                continue
            partner = bs.Partner(cid, spec.motion_group, 'unsupported', required=required)
            try:
                if spec.motion_group == mg.XY_CARRIAGE:
                    partner.mode, partner.boxes = 'head_at_xy', self._place_boxes(cid)
                elif spec.motion_group == mg.XY_BEAM:
                    partner.mode, partner.boxes = 'beam_at_xy', self._place_boxes(cid)
                elif spec.motion_group == mg.FIXED:
                    partner.mode, partner.boxes = 'fixed', self._place_boxes(cid)
                else:
                    partner.reason = f'nem támogatott mozgáscsoport: {spec.motion_group}'
            except ValueError as exc:
                partner.mode, partner.boxes = 'unsupported', []
                partner.reason = str(exc)
            self.partners.append(partner)

    def beam_y(self):
        beam = next((p for p in self.partners if p.component_id == BEAM and p.boxes), None)
        return None if beam is None else float(beam.boxes[0].center[1])

    def pair_distances(self, result):
        d = result.distances
        head = [d[k] for k in d if k in HEAD_PARTS]
        others = {k: v for k, v in d.items() if k not in HEAD_PARTS and k != BEAM}
        other = min(others, key=others.get) if others else None
        return (min(head) if head else None, d.get(BEAM),
                others.get(other) if other else None, other)


def verify_pose(evaluator, azimuth, tilt, plate_z):
    """registry.check at the evaluator's head XY must give the same pair distances."""
    r = evaluator.evaluate(azimuth, tilt, plate_z)
    if r.code in (bs.OUT_OF_LIMITS, bs.UNKNOWN):
        code, _ = evaluator.set_pose(azimuth, tilt, plate_z)
        return {'ok': code == r.code, 'state': bs.state_label(r.code), 'checks': []}
    evaluator.set_pose(azimuth, tilt, plate_z)
    m = evaluator.machine
    if abs(m.head.x - evaluator.head_xy[0]) > 1e-9 or abs(m.head.y - evaluator.head_xy[1]) > 1e-9:
        return {'ok': False, 'reason': 'a fej elmozdult', 'checks': []}
    check = evaluator.registry.check(m)
    out = {'ok': True, 'state': bs.state_label(r.code), 'checks': []}
    for partner in evaluator.partners:
        if partner.mode == 'unsupported':
            continue
        pair = {bs.PLATE, partner.component_id}
        listed = [d for a, b, d in check.distances if {a, b} == pair]
        contact = bool([c for c in check.contacts if {c.component_a, c.component_b} == pair])
        reg_d = min(listed) if listed else math.inf
        search_d = r.distances.get(partner.component_id, math.inf)
        violates = search_d < partner.required - evaluator.tolerance or search_d <= evaluator.touch
        # registry.check is exact only up to the clearance margin; farther pairs
        # give an upper bound (subset of triangle pairs) or inf
        if search_d <= partner.required:
            same_d = math.isfinite(reg_d) and abs(reg_d - search_d) <= 1e-6
        else:
            same_d = reg_d >= search_d - 1e-6
        ok = same_d and contact == violates
        out['checks'].append({'partner': partner.component_id, 'search_distance_mm': search_d,
                              'registry_distance_mm': reg_d, 'ok': ok})
        out['ok'] &= ok
    return out


# ---------------------------------------------------------------------------
# Search: the 02.7.2 generations with the head-position evaluator
# ---------------------------------------------------------------------------

def _hp_worker_init(profile_source, settings, head_xy):
    bs._WORKER['evaluator'] = HeadPositionEvaluator(bs._load_profile(profile_source),
                                                    settings, head_xy)


def _hp_eval_nodes(job):
    lattice, nodes = job
    ev = bs._WORKER['evaluator']
    rows, pairs = [], []
    for ia, it, iz in nodes:
        a, t, z = lattice.value(ia, it, iz)
        r = ev.evaluate(a, t, z)
        rows.append((ia, it, iz, a, t, z, r.code, r.cause, r.min_margin,
                     *(r.actuators or (None, None, None)), r.reason[:300]))
        pairs.append((ia, it, iz, r.code, *ev.pair_distances(r)))
    return rows, pairs


def head_position_config_id(ident, settings, domain, head_xy):
    relevant = {k: v for k, v in settings.to_json().items()
                if k not in bs.RUNTIME_ONLY_SETTINGS}
    payload = json.dumps({'version': HP_VERSION, 'search_version': bs.SEARCH_VERSION,
                          'engine_sha256': bs.engine_sha256(), 'module_sha256': module_sha256(),
                          'identity': ident, 'settings': relevant, 'domain': domain,
                          'head_xy': [round(v, 9) for v in head_xy]}, sort_keys=True)
    return 'hpsrch-' + hashlib.sha256(payload.encode('utf-8')).hexdigest()[:20]


class HeadPositionSearch(bs.BoundarySearch):
    """BoundarySearch (G0–G3, resumable) at one head XY, with per-pair distances."""

    def __init__(self, profile_source, out_dir, head_xy, settings=bs.SearchSettings(),
                 processes=1, log=print):
        self.profile_source = profile_source
        self.profile = bs._load_profile(profile_source)
        self.settings = settings
        self.processes = max(1, int(processes))
        self.log = log
        self.head_xy = (float(head_xy[0]), float(head_xy[1]))
        self.evaluator = HeadPositionEvaluator(self.profile, settings, self.head_xy)
        self.lattice = bs.build_lattice(self.evaluator.machine, self.profile, settings)
        self.identity = bs.identity(self.profile)
        self.config_id = head_position_config_id(self.identity, settings,
                                                 self.lattice.to_json(), self.head_xy)
        self.store = bs.SearchStore(Path(out_dir) / 'search.sqlite')
        self.store.db.executescript(PAIR_SCHEMA)
        self.stats = {}
        self._check_or_init_meta()
        if self.store.meta('head_position') is None:
            self.store.set_meta('head_position', {'head_xy_mm': list(self.head_xy),
                                                  'beam_y_mm': self.evaluator.beam_y(),
                                                  'module_sha256': module_sha256()})
            self.store.db.commit()
        self.evaluations = 0

    def _pool(self, initializer_args):
        if self.processes == 1:
            return None
        from multiprocessing import Pool
        return Pool(self.processes, initializer=_hp_worker_init,
                    initargs=(self.profile_source, self.settings, self.head_xy))

    def _evaluate_nodes(self, nodes, generation, budget):
        lat, size = self.lattice, self.settings.batch_size
        batches = [nodes[i:i + size] for i in range(0, len(nodes), size)]
        if not batches:
            return True
        pool = self._pool(None)
        try:
            for rows, pairs in self._map(pool, _hp_eval_nodes, [(lat, b) for b in batches]):
                self.store.db.executemany(
                    'INSERT OR IGNORE INTO samples (ia,it,iz,azimuth,tilt,z,code,cause,'
                    'min_margin,z1,z2,z3,reason,generation) VALUES '
                    '(?,?,?,?,?,?,?,?,?,?,?,?,?,' + str(generation) + ')', rows)
                self.store.db.executemany(
                    'INSERT OR IGNORE INTO pair_samples VALUES (?,?,?,?,?,?,?,?)', pairs)
                self.store.db.commit()
                self.evaluations += len(rows)
                if budget is not None and self.evaluations >= budget:
                    return False
        finally:
            if pool is not None:
                pool.terminate()
        return True


def _direct_job(job):
    lattice, nodes = job
    ev = bs._WORKER['evaluator']
    out = []
    for ia, it, iz in nodes:
        r = ev.evaluate(*lattice.value(ia, it, iz))
        out.append((ia, it, iz, r.code, *ev.pair_distances(r)))
    return out


def evaluate_direct(search, nodes):
    """Pair distances at given lattice nodes (head-position evaluator)."""
    size = search.settings.batch_size
    jobs = [(search.lattice, nodes[i:i + size]) for i in range(0, len(nodes), size)]
    pool = search._pool(None)
    out = []
    try:
        for rows in search._map(pool, _direct_job, jobs):
            out += rows
    finally:
        if pool is not None:
            pool.terminate()
    return out


# ---------------------------------------------------------------------------
# Classification (same rules as TASK-02.7.4)
# ---------------------------------------------------------------------------

def pair_state(d, touch, tolerance, clearance=CLEARANCE_MM):
    if d is None or not math.isfinite(d):
        return bs.VALID
    if d <= touch:
        return bs.INTERSECTION
    if d < clearance - tolerance:
        return bs.CLEARANCE
    return bs.VALID


def classify(code, d_head, d_beam, d_other, touch, tolerance, clearance=CLEARANCE_MM):
    """(class, primary pair, primary state code): the tightest constraint is primary."""
    if code == bs.OUT_OF_LIMITS:
        return 'OUT_OF_LIMITS', None, code
    if code == bs.UNKNOWN:
        return 'UNKNOWN', None, code
    h = pair_state(d_head, touch, tolerance, clearance)
    b = pair_state(d_beam, touch, tolerance, clearance)
    o = pair_state(d_other, touch, tolerance, clearance)
    if not h and not b:
        return ('OTHER_PAIR', 'OTHER', o) if o else ('FREE', None, bs.VALID)
    cand = [(s, -(d - clearance), name) for s, d, name in
            ((h, d_head, 'HEAD_TO_BED'), (b, d_beam, 'BEAM_TO_BED')) if s]
    primary = max(cand)
    return ('MIXED' if (h and b) else primary[2]), primary[2], primary[0]


def line_limits(states, heads, beams, tilts):
    """Continuous free tilt from 0° and the first violation per constraint type.

    ``states``: class names along tilt; ``heads``/``beams``: pair state codes
    (None = not violated / not evaluated).
    """
    free = None
    limited = None
    for t, s in zip(tilts, states):
        if s != 'FREE':
            limited = s
            break
        free = t
    head_first = next((t for t, h in zip(tilts, heads) if h), None)
    beam_first = next((t for t, b in zip(tilts, beams) if b), None)
    act_first = next((t for t, s in zip(tilts, states) if s == 'OUT_OF_LIMITS'), None)
    return free, limited, head_first, beam_first, act_first


class ResultStore:
    """Study-level SQLite (separate from every earlier result), fingerprinted."""

    def __init__(self, path, identity):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.executescript(RESULT_SCHEMA)
        stored = self.db.execute("SELECT value FROM meta WHERE key='identity'").fetchone()
        if stored is None:
            self.db.execute('INSERT INTO meta VALUES (?,?)', ('identity', json.dumps(identity)))
            self.db.commit()
        elif json.loads(stored[0]) != identity:
            raise bs.SearchConfigMismatch('A mentett fejpozíció-tanulmány más géphez/motorhoz/'
                                          'referenciához tartozik; nem folytatható.')

    def set_meta(self, key, value):
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, json.dumps(value)))
        self.db.commit()

    def close(self):
        self.db.commit()
        self.db.close()

