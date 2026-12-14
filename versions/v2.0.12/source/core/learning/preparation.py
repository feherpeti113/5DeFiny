"""EVOLVE-01: data preparation for later learning (no learning here).

* duplicate detection (identical situation hash) and conflict reporting;
* numeric re-validation in resumable batches;
* version-mismatch flags (see ``LearningDatabase.mark_version_mismatch``);
* deterministic train / validation / final-test split with leakage guard;
* streaming export (JSONL / CSV) and retrieval by ``test_id``.

Split rule
----------
The split unit is the *path* (``path_group``: one STL model version or one
logged path run) when a sample belongs to a path, otherwise the spatial block
(``block_mm`` cube of the plate-local position). Units are hashed with a fixed
seed, so the assignment is reproducible and stable when data is added.

Leakage guard: every train/validation sample lying in a block that contains
a test sample *or in one of its 26 neighbouring blocks* is moved to
``quarantine``; the same is done for train samples around validation. Hence
any kept train/validation sample is at least ``block_mm`` away from every
test sample (and train from validation), identical situations
(``sample_hash``) never span two splits, and a path is never split.
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Optional, Tuple

try:
    from .database import LearningDatabase
    from .records import SampleRecord
except ImportError:  # direct module loading in focused tests
    from database import LearningDatabase
    from records import SampleRecord

TRAIN, VALIDATION, TEST = 'train', 'validation', 'test'
QUARANTINE, EXCLUDED = 'quarantine', 'excluded'
DEFAULT_SEED = 'evolve-01'


# --------------------------------------------------------------------------
# Duplicates
# --------------------------------------------------------------------------

def mark_duplicates(db: LearningDatabase) -> int:
    """``duplicate_of`` = first sample with the same situation hash."""
    with db.conn:
        db.conn.execute(
            'UPDATE samples SET duplicate_of = (SELECT MIN(s2.sample_id) FROM samples s2 '
            'WHERE s2.sample_hash = samples.sample_hash)')
        db.conn.execute('UPDATE samples SET duplicate_of = NULL WHERE duplicate_of = sample_id')
    return db.count('duplicate_of IS NOT NULL')


def duplicate_report(db: LearningDatabase, limit: int = 20) -> Dict[str, Any]:
    q = db.conn.execute
    groups = q('SELECT COUNT(*) FROM (SELECT sample_hash FROM samples GROUP BY sample_hash '
               'HAVING COUNT(*) > 1)').fetchone()[0]
    conflicts = q('SELECT sample_hash, COUNT(*) n, GROUP_CONCAT(DISTINCT status) statuses '
                  'FROM samples GROUP BY sample_hash HAVING COUNT(DISTINCT status) > 1 '
                  'ORDER BY n DESC LIMIT ?', (limit,)).fetchall()
    conflict_total = q('SELECT COUNT(*) FROM (SELECT sample_hash FROM samples GROUP BY '
                       'sample_hash HAVING COUNT(DISTINCT status) > 1)').fetchone()[0]
    return {'duplicate_groups': groups,
            'duplicate_samples': db.count('duplicate_of IS NOT NULL'),
            'conflicting_groups': conflict_total,
            'conflict_examples': [dict(r) for r in conflicts]}


# --------------------------------------------------------------------------
# Resumable batch processing
# --------------------------------------------------------------------------

def process_in_batches(db: LearningDatabase, checkpoint: str,
                       handle: Callable[[list], None], *, where: str = '1',
                       params: Iterable[Any] = (), batch_size: int = 1000,
                       should_stop: Optional[Callable[[], bool]] = None,
                       restart: bool = False) -> Tuple[int, bool]:
    """Call ``handle(rows)`` per batch; checkpoint (last sample_id) is
    committed with the batch, so a stopped job continues where it stopped.
    Returns (rows processed in this call, finished)."""
    meta_key = f'checkpoint:{checkpoint}'
    last = 0 if restart else int(db.get_meta(meta_key, 0))
    processed = 0
    params = tuple(params)
    while True:
        rows = db.conn.execute(
            f'SELECT * FROM samples WHERE sample_id > ? AND ({where}) '
            f'ORDER BY sample_id LIMIT ?', (last, *params, batch_size)).fetchall()
        if not rows:
            db.set_meta(meta_key, 0)
            db.set_meta(meta_key + ':done', 1)
            return processed, True
        with db.conn:
            handle(rows)
            last = rows[-1]['sample_id']
            db.conn.execute('INSERT OR REPLACE INTO schema_meta VALUES (?, ?)',
                            (meta_key, str(last)))
        processed += len(rows)
        if should_stop is not None and should_stop():
            return processed, False


def revalidate_numeric(db: LearningDatabase, **options) -> Tuple[int, bool]:
    """Re-run the numeric validation of :class:`SampleRecord` on stored rows."""
    names = SampleRecord.NUMERIC

    def handle(rows):
        updates = []
        for row in rows:
            record = SampleRecord(test_type=row['test_type'], origin=row['origin'],
                                  seq=row['seq'], status=row['status'],
                                  verified=bool(row['verified']))
            for name in names:
                record.set_number(name, row[name])
            record.finalize()
            reasons = '; '.join(record.invalid_reasons) or None
            if reasons and reasons != row['invalid_reason']:
                updates.append((reasons, row['sample_id']))
        db.conn.executemany('UPDATE samples SET valid = 0, invalid_reason = ? '
                            'WHERE sample_id = ?', updates)

    return process_in_batches(db, 'revalidate_numeric', handle, **options)


def invalid_summary(db: LearningDatabase, limit=10) -> Dict[str, Any]:
    rows = db.conn.execute('SELECT invalid_reason, COUNT(*) n FROM samples WHERE valid = 0 '
                           'GROUP BY invalid_reason ORDER BY n DESC LIMIT ?', (limit,)).fetchall()
    return {'invalid': db.count('valid = 0'), 'reasons': [dict(r) for r in rows]}


# --------------------------------------------------------------------------
# Splits
# --------------------------------------------------------------------------

def _bucket_function(seed: str, ratios: Tuple[float, float, float]):
    total = float(sum(ratios))
    train_edge = ratios[0] / total
    validation_edge = (ratios[0] + ratios[1]) / total

    def bucket(unit):
        h = hashlib.sha256(f'{seed}|{unit}'.encode('utf-8')).digest()
        x = int.from_bytes(h[:8], 'big') / 2.0 ** 64
        return TRAIN if x < train_edge else VALIDATION if x < validation_edge else TEST
    return bucket


_UNIT_SQL = ("COALESCE('path:' || path_group, CASE WHEN block_x IS NULL "
             "THEN 'run:' || run_id ELSE 'block:' || block_x || ':' || block_y || ':' "
             "|| block_z END)")


def assign_splits(db: LearningDatabase, *, ratios=(0.7, 0.15, 0.15), seed: str = DEFAULT_SEED,
                  include_invalid=False, include_duplicates=False,
                  only_current_config=False, force_new_seed=False) -> Dict[str, int]:
    """Deterministic grouped split with the leakage guard (see module doc).

    The seed is stored at first use; a different seed is refused unless
    ``force_new_seed`` – reshuffling would leak the final test set.
    """
    stored = db.get_meta('split_seed')
    if stored is not None and stored != seed and not force_new_seed:
        raise ValueError(f'A végső teszthalmaz már a(z) {stored!r} seeddel készült.')
    db.set_meta('split_seed', seed)
    db.set_meta('split_ratios', json.dumps(list(ratios)))
    db.conn.create_function('evolve_bucket', 1, _bucket_function(seed, tuple(ratios)),
                            deterministic=True)
    excluded = []
    if not include_invalid:
        excluded.append('valid = 0')
    if not include_duplicates:
        excluded.append('duplicate_of IS NOT NULL')
    if only_current_config:
        excluded.append('COALESCE(config_current, 0) = 0')
    with db.conn:
        db.conn.execute('UPDATE samples SET split = NULL')
        if excluded:
            db.conn.execute(f"UPDATE samples SET split = '{EXCLUDED}' WHERE "
                            + ' OR '.join(excluded))
        db.conn.execute(f'UPDATE samples SET split = evolve_bucket({_UNIT_SQL}) '
                        'WHERE split IS NULL')
        _guard(db, TEST, (TRAIN, VALIDATION))
        _guard(db, VALIDATION, (TRAIN,))
    return {str(k): v for k, v in db.conn.execute(
        'SELECT split, COUNT(*) FROM samples GROUP BY split')}


def _guard(db: LearningDatabase, protected: str, others: Tuple[str, ...]):
    placeholders = ','.join('?' * len(others))
    db.conn.execute('DROP TABLE IF EXISTS temp.evolve_guard')
    db.conn.execute('CREATE TEMP TABLE evolve_guard(bx INTEGER, by INTEGER, bz INTEGER, '
                    'PRIMARY KEY (bx, by, bz)) WITHOUT ROWID')
    db.conn.execute(
        'WITH o(d) AS (VALUES (-1), (0), (1)) '
        'INSERT OR IGNORE INTO evolve_guard '
        'SELECT DISTINCT s.block_x + ox.d, s.block_y + oy.d, s.block_z + oz.d '
        'FROM samples s, o ox, o oy, o oz WHERE s.split = ? AND s.block_x IS NOT NULL',
        (protected,))
    db.conn.execute(
        f"UPDATE samples SET split = '{QUARANTINE}' WHERE split IN ({placeholders}) AND "
        '(EXISTS (SELECT 1 FROM evolve_guard g WHERE g.bx = samples.block_x AND '
        'g.by = samples.block_y AND g.bz = samples.block_z) OR sample_hash IN '
        '(SELECT sample_hash FROM samples WHERE split = ?))', (*others, protected))
    db.conn.execute('DROP TABLE evolve_guard')


def leakage_report(db: LearningDatabase) -> Dict[str, int]:
    """Counts that must all be 0 after :func:`assign_splits`."""
    q = db.conn.execute
    report = {}
    for a, b in ((TRAIN, TEST), (VALIDATION, TEST), (TRAIN, VALIDATION)):
        report[f'hash_{a}_{b}'] = q(
            'SELECT COUNT(*) FROM samples x WHERE x.split = ? AND x.sample_hash IN '
            '(SELECT sample_hash FROM samples WHERE split = ?)', (a, b)).fetchone()[0]
        report[f'path_{a}_{b}'] = q(
            'SELECT COUNT(DISTINCT x.path_group) FROM samples x WHERE x.split = ? AND '
            'x.path_group IN (SELECT path_group FROM samples WHERE split = ? AND '
            'path_group IS NOT NULL)', (a, b)).fetchone()[0]
        report[f'near_{a}_{b}'] = q(
            'SELECT COUNT(*) FROM samples x WHERE x.split = ? AND x.block_x IS NOT NULL '
            'AND EXISTS (SELECT 1 FROM samples y WHERE y.split = ? '
            'AND y.block_x BETWEEN x.block_x - 1 AND x.block_x + 1 '
            'AND y.block_y BETWEEN x.block_y - 1 AND x.block_y + 1 '
            'AND y.block_z BETWEEN x.block_z - 1 AND x.block_z + 1)', (a, b)).fetchone()[0]
    return report


# --------------------------------------------------------------------------
# Retrieval and export
# --------------------------------------------------------------------------

def get_sample(db: LearningDatabase, test_id: str) -> Optional[Dict[str, Any]]:
    row = db.conn.execute('SELECT * FROM samples WHERE test_id = ?', (test_id,)).fetchone()
    return None if row is None else dict(row)


def export_samples(db: LearningDatabase, path, *, fmt: str = 'jsonl', split: Optional[str] = None,
                   where: str = '1', params: Iterable[Any] = (), include_invalid=False,
                   batch_size: int = 2000) -> int:
    """Stream matching samples to JSONL or CSV (all columns, NULL = unknown)."""
    clauses, values = [f'({where})'], list(params)
    if split is not None:
        clauses.append('split = ?')
        values.append(split)
    if not include_invalid:
        clauses.append('valid = 1')
    condition = ' AND '.join(clauses)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = None
        for row in db.iter_samples(condition, values, batch_size=batch_size):
            data = dict(row)
            if fmt == 'jsonl':
                stream.write(json.dumps(data, ensure_ascii=False) + '\n')
            elif fmt == 'csv':
                if writer is None:
                    writer = csv.DictWriter(stream, fieldnames=list(data))
                    writer.writeheader()
                writer.writerow(data)
            else:
                raise ValueError(f'Ismeretlen formátum: {fmt}')
            count += 1
    return count


def load_export_jsonl(path):
    """Read an export back (generator) – used to prove loss-free round trips."""
    with Path(path).open('r', encoding='utf-8') as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)
