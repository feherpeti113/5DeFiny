"""EVOLVE-01 / FIX-01.4: training eligibility check (no learning here).

Every sample is checked per *task*; the verdict goes to the separate
``training_eligibility`` table, the sample row itself is never changed.
Old-configuration collision data stays in the database, it is only marked
ineligible as ground truth for the current machine.

Tasks and labels
----------------
``collision_classification``
    ``SAFE``      – ``safety_class`` PHYSICAL_SAFE or SIMULATION_SAFE
    ``COLLISION`` – engine-verified collision (``collision_status=COLLISION``)
    UNKNOWN / UNREACHABLE are not collision labels.
``reachability``
    ``REACHABLE``   – engine-verified ``KINEMATIC_OK``
    ``UNREACHABLE`` – engine-verified kinematic limit

Checks (reason codes, ``;``-joined)
-----------------------------------
config:ismeretlen / config:elavult / config:nincs_aktiválva, nem_ellenőrzött,
érvénytelen, duplikátum, hiányzó:<mező>, ellentmondó_státusz, split:<név>,
hash_több_halmazban, címke_nem_alkalmas:<státusz>.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, Optional, Tuple

try:
    from .database import LearningDatabase, utc_now
    from .preparation import process_in_batches, TRAIN, VALIDATION, TEST
    from .records import UNVERIFIED, PHYSICAL_SAFE, SIMULATION_SAFE
except ImportError:  # direct module loading in focused tests
    from database import LearningDatabase, utc_now
    from preparation import process_in_batches, TRAIN, VALIDATION, TEST
    from records import UNVERIFIED, PHYSICAL_SAFE, SIMULATION_SAFE

ELIGIBILITY_RULES = 'FIX-01/1'
COLLISION_TASK, REACHABILITY_TASK = 'collision_classification', 'reachability'
TASKS = (COLLISION_TASK, REACHABILITY_TASK)
LABELS = {COLLISION_TASK: ('SAFE', 'COLLISION'), REACHABILITY_TASK: ('REACHABLE', 'UNREACHABLE')}
KINEMATIC_LIMITS = ('ACTUATOR_LIMIT', 'WORKSPACE_LIMIT', 'UNREACHABLE', 'SURFACE_INACCESSIBLE')
SPLITS = (TRAIN, VALIDATION, TEST)
# READY_FOR_EVOLVE_02 needs, for the collision task, every label in every split.
MIN_PER_LABEL_PER_SPLIT = 30


def _label(task: str, row) -> Optional[str]:
    if task == COLLISION_TASK:
        if row['safety_class'] in (PHYSICAL_SAFE, SIMULATION_SAFE):
            return 'SAFE'
        if row['status'] == 'COLLISION' and row['collision_status'] == 'COLLISION':
            return 'COLLISION'
        return None
    if row['kinematic_status'] == 'KINEMATIC_OK':
        return 'REACHABLE'
    if row['status'] == 'UNREACHABLE' and row['kinematic_status'] in KINEMATIC_LIMITS:
        return 'UNREACHABLE'
    return None


def check_row(task: str, row, *, conflict_hashes: set, cross_split_hashes: set,
              active_config: Optional[str]) -> Tuple[bool, Optional[str], list]:
    """(eligible, label, reasons) for one sample row."""
    reasons = []
    if row['config_id'] is None:
        reasons.append('config:ismeretlen')
    elif active_config is None:
        reasons.append('config:nincs_aktiválva')
    elif row['config_id'] != active_config or row['config_current'] != 1:
        reasons.append('config:elavult')
    if row['evidence_level'] in (None, UNVERIFIED) or not row['verified']:
        reasons.append('nem_ellenőrzött')
    if not row['valid']:
        reasons.append('érvénytelen')
    if row['duplicate_of'] is not None:
        reasons.append('duplikátum')
    if None in (row['local_x'], row['local_y'], row['local_z']):
        reasons.append('hiányzó:local_xyz')
    if (None in (row['normal_x'], row['normal_y'], row['normal_z'])
            and None in (row['tilt_deg'], row['azimuth_deg'])):
        reasons.append('hiányzó:orientáció')
    label = _label(task, row)
    if label in ('SAFE', 'COLLISION', 'REACHABLE') and None in (row['z1'], row['z2'], row['z3']):
        reasons.append('hiányzó:z1_z3')
    if row['sample_hash'] in conflict_hashes:
        reasons.append('ellentmondó_státusz')
    if row['split'] not in SPLITS:
        reasons.append(f'split:{row["split"] or "nincs"}')
    if row['sample_hash'] in cross_split_hashes:
        reasons.append('hash_több_halmazban')
    if label is None:
        reasons.append(f'címke_nem_alkalmas:{row["status"]}')
    return not reasons, label, reasons


def _hash_sets(db: LearningDatabase) -> Tuple[set, set]:
    conflicts = {r[0] for r in db.conn.execute(
        'SELECT sample_hash FROM samples GROUP BY sample_hash HAVING COUNT(DISTINCT status) > 1')}
    cross = {r[0] for r in db.conn.execute(
        "SELECT sample_hash FROM samples WHERE split IN ('train','validation','test') "
        'GROUP BY sample_hash HAVING COUNT(DISTINCT split) > 1')}
    return conflicts, cross


def evaluate_eligibility(db: LearningDatabase, tasks=TASKS, *, batch_size: int = 5000,
                         should_stop=None, restart: bool = True) -> Dict[str, Any]:
    """Fill ``training_eligibility`` for every sample (batched, resumable)."""
    conflicts, cross = _hash_sets(db)
    active = db.get_meta('active_config')
    now = utc_now()

    def handle(rows):
        values = []
        for row in rows:
            for task in tasks:
                ok, label, reasons = check_row(task, row, conflict_hashes=conflicts,
                                               cross_split_hashes=cross, active_config=active)
                values.append((row['sample_id'], task, int(ok), label,
                               ';'.join(reasons) or None, ELIGIBILITY_RULES, now))
        db.conn.executemany('INSERT OR REPLACE INTO training_eligibility VALUES (?,?,?,?,?,?,?)',
                            values)

    processed, finished = process_in_batches(db, 'eligibility', handle, batch_size=batch_size,
                                             should_stop=should_stop, restart=restart)
    return {'processed': processed, 'finished': finished, 'active_config': active,
            'conflicting_hashes': len(conflicts), 'cross_split_hashes': len(cross)}


def eligibility_summary(db: LearningDatabase) -> Dict[str, Any]:
    out = {}
    for task in TASKS:
        rows = db.conn.execute(
            'SELECT e.eligible, e.label, s.split, COUNT(*) n FROM training_eligibility e '
            'JOIN samples s ON s.sample_id = e.sample_id WHERE e.task = ? '
            'GROUP BY 1, 2, 3', (task,)).fetchall()
        eligible = Counter()
        by_split = {}
        candidates = Counter()
        for r in rows:
            if r['label'] is not None:
                candidates[r['label']] += r['n']
            if r['eligible']:
                eligible[r['label']] += r['n']
                by_split.setdefault(r['split'], Counter())[r['label']] += r['n']
        reasons = Counter()
        for (text, n) in db.conn.execute(
                'SELECT reasons, COUNT(*) FROM training_eligibility WHERE task = ? '
                'AND eligible = 0 GROUP BY reasons', (task,)):
            for reason in (text or '').split(';'):
                if reason:
                    reasons[reason] += n
        out[task] = {
            'eligible_total': sum(eligible.values()),
            'eligible_by_label': dict(eligible),
            'eligible_by_split': {k: dict(v) for k, v in by_split.items()},
            'label_candidates_any_quality': dict(candidates),
            'ineligible_reasons': dict(reasons.most_common()),
        }
    return out


def eligible_leakage(db: LearningDatabase, task: str) -> Dict[str, int]:
    """Leakage between splits restricted to eligible samples (must be all 0)."""
    db.conn.execute('DROP TABLE IF EXISTS temp.evolve_eligible')
    db.conn.execute('CREATE TEMP TABLE evolve_eligible AS SELECT s.sample_id, s.split, '
                    's.sample_hash, s.path_group, s.block_x, s.block_y, s.block_z '
                    'FROM samples s JOIN training_eligibility e ON e.sample_id = s.sample_id '
                    'WHERE e.task = ? AND e.eligible = 1', (task,))
    db.conn.execute('CREATE INDEX temp.ix_ee_block ON evolve_eligible(split, block_x, block_y, block_z)')
    q = db.conn.execute
    report = {}
    for a, b in ((TRAIN, TEST), (VALIDATION, TEST), (TRAIN, VALIDATION)):
        report[f'hash_{a}_{b}'] = q(
            'SELECT COUNT(*) FROM evolve_eligible x WHERE x.split = ? AND x.sample_hash IN '
            '(SELECT sample_hash FROM evolve_eligible WHERE split = ?)', (a, b)).fetchone()[0]
        report[f'path_{a}_{b}'] = q(
            'SELECT COUNT(DISTINCT x.path_group) FROM evolve_eligible x WHERE x.split = ? AND '
            'x.path_group IN (SELECT path_group FROM evolve_eligible WHERE split = ? AND '
            'path_group IS NOT NULL)', (a, b)).fetchone()[0]
        report[f'near_{a}_{b}'] = q(
            'SELECT COUNT(*) FROM evolve_eligible x WHERE x.split = ? AND EXISTS ('
            'SELECT 1 FROM evolve_eligible y WHERE y.split = ? '
            'AND y.block_x BETWEEN x.block_x - 1 AND x.block_x + 1 '
            'AND y.block_y BETWEEN x.block_y - 1 AND x.block_y + 1 '
            'AND y.block_z BETWEEN x.block_z - 1 AND x.block_z + 1)', (a, b)).fetchone()[0]
    db.conn.execute('DROP TABLE evolve_eligible')
    return report


def readiness(summary: Dict[str, Any], leakage: Dict[str, int],
              minimum: int = MIN_PER_LABEL_PER_SPLIT) -> Tuple[bool, list]:
    """READY_FOR_EVOLVE_02: verified current-config SAFE and COLLISION samples
    in every split (>= ``minimum`` each) and leakage-free eligible data."""
    blockers = []
    collision = summary[COLLISION_TASK]
    for split in SPLITS:
        counts = collision['eligible_by_split'].get(split, {})
        for label in LABELS[COLLISION_TASK]:
            if counts.get(label, 0) < minimum:
                blockers.append(f'{split}/{label}: {counts.get(label, 0)} < {minimum}')
    leaks = {k: v for k, v in leakage.items() if v}
    if leaks:
        blockers.append(f'szivárgás: {leaks}')
    return not blockers, blockers
