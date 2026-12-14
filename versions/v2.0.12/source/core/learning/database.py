"""EVOLVE-01: versioned SQLite learning database.

The database never needs to fit in memory:

* writes go through :class:`SampleWriter` (``executemany`` batches);
* reads use keyset pagination (``sample_id > ?``) via :meth:`iter_samples`;
* bulk preparation steps are single SQL statements over indexed columns.

Each sample row is one test case (one point × one orientation × one previous
machine state × one geometry configuration). The same meshpoint therefore
holds many independent samples.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import uuid
from typing import Any, Dict, Iterable, Iterator, List, Optional

try:
    from .records import SampleRecord, digest
except ImportError:  # direct module loading in focused tests
    from records import SampleRecord, digest

SCHEMA_VERSION = 2
# v2 (EVOLVE-01/FIX-01): evidence_level + safety_class, physical-SAFE trigger,
# training_eligibility table. v1 files are migrated in place, additively.
EVIDENCE_LEVELS = ('PHYSICALLY_VALIDATED', 'SIMULATION_VERIFIED', 'UNVERIFIED')
SAFETY_CLASSES = ('PHYSICAL_SAFE', 'SIMULATION_SAFE')
DEFAULT_BLOCK_MM = 10.0

_SAMPLE_COLUMNS = (
    'test_id', 'run_id', 'seq', 'generation', 'test_type', 'stl_id', 'model_version',
    'local_x', 'local_y', 'local_z', 'normal_x', 'normal_y', 'normal_z',
    'machine_x', 'machine_y', 'machine_z', 'corexy_a', 'corexy_b', 'z1', 'z2', 'z3',
    'tilt_deg', 'azimuth_deg', 'actual_tilt_deg', 'actual_azimuth_deg',
    'position_error_mm', 'orientation_error_deg', 'prev_state_json', 'next_state_json',
    'motion_type', 'layer_id', 'segment_id', 'island_id', 'extruding',
    'status', 'source_status', 'verified', 'kinematic_status', 'collision_status',
    'collision_kind', 'obstacle_id', 'obstacle_distance_mm', 'missing_geometry', 'reason',
    'config_id', 'rules_version', 'software_version',
    'grid_x', 'grid_y', 'grid_z', 'grid_aligned', 'state_key', 'sample_hash',
    'path_group', 'block_x', 'block_y', 'block_z',
    'run_utc', 'origin', 'source_ref', 'valid', 'invalid_reason', 'extra_json',
    'evidence_level', 'safety_class',
)

_DDL = f"""
CREATE TABLE IF NOT EXISTS schema_meta(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS geometry_configs(
    config_id TEXT PRIMARY KEY,
    machine_fingerprint TEXT,
    world_fingerprint TEXT,
    legacy_config_hash TEXT,
    rules_version TEXT,
    coverage_json TEXT,
    missing_components TEXT,
    geometry_complete INTEGER NOT NULL,
    description TEXT,
    created_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs(
    run_id TEXT PRIMARY KEY,
    generation TEXT,
    test_type TEXT NOT NULL,
    origin TEXT NOT NULL,
    source_path TEXT,
    stl_id TEXT,
    model_version TEXT,
    config_id TEXT,
    software_version TEXT,
    rules_version TEXT,
    schema_version INTEGER NOT NULL,
    started_utc TEXT NOT NULL,
    finished_utc TEXT,
    parameters_json TEXT,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS samples(
    sample_id INTEGER PRIMARY KEY,
    test_id TEXT NOT NULL UNIQUE,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    seq INTEGER NOT NULL,
    generation TEXT,
    test_type TEXT NOT NULL,
    stl_id TEXT, model_version TEXT,
    local_x REAL, local_y REAL, local_z REAL,
    normal_x REAL, normal_y REAL, normal_z REAL,
    machine_x REAL, machine_y REAL, machine_z REAL,
    corexy_a REAL, corexy_b REAL,
    z1 REAL, z2 REAL, z3 REAL,
    tilt_deg REAL, azimuth_deg REAL, actual_tilt_deg REAL, actual_azimuth_deg REAL,
    position_error_mm REAL, orientation_error_deg REAL,
    prev_state_json TEXT, next_state_json TEXT,
    motion_type TEXT, layer_id INTEGER, segment_id TEXT, island_id TEXT, extruding INTEGER,
    status TEXT NOT NULL CHECK (status IN ('SAFE','COLLISION','UNREACHABLE','UNKNOWN')),
    source_status TEXT,
    verified INTEGER NOT NULL,
    kinematic_status TEXT, collision_status TEXT,
    collision_kind TEXT, obstacle_id TEXT, obstacle_distance_mm REAL,
    missing_geometry TEXT, reason TEXT,
    config_id TEXT, rules_version TEXT, software_version TEXT,
    grid_x REAL, grid_y REAL, grid_z REAL, grid_aligned INTEGER,
    state_key TEXT, sample_hash TEXT NOT NULL,
    path_group TEXT, block_x INTEGER, block_y INTEGER, block_z INTEGER,
    run_utc TEXT, origin TEXT NOT NULL, source_ref TEXT,
    valid INTEGER NOT NULL DEFAULT 1, invalid_reason TEXT,
    duplicate_of INTEGER,
    version_mismatch TEXT,
    config_current INTEGER,
    split TEXT,
    extra_json TEXT,
    CHECK (status <> 'SAFE' OR verified = 1)
);
CREATE INDEX IF NOT EXISTS ix_samples_run ON samples(run_id, seq);
CREATE INDEX IF NOT EXISTS ix_samples_hash ON samples(sample_hash);
CREATE INDEX IF NOT EXISTS ix_samples_grid ON samples(grid_x, grid_y, grid_z);
CREATE INDEX IF NOT EXISTS ix_samples_config ON samples(config_id);
CREATE INDEX IF NOT EXISTS ix_samples_status ON samples(status);
CREATE INDEX IF NOT EXISTS ix_samples_split ON samples(split);
CREATE INDEX IF NOT EXISTS ix_samples_block ON samples(block_x, block_y, block_z);
CREATE INDEX IF NOT EXISTS ix_samples_type ON samples(test_type);
CREATE TABLE IF NOT EXISTS import_progress(
    source_key TEXT PRIMARY KEY,
    source_path TEXT NOT NULL,
    source_size INTEGER,
    source_mtime REAL,
    position INTEGER NOT NULL DEFAULT 0,
    records INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    run_id TEXT,
    state_json TEXT,
    updated_utc TEXT NOT NULL
);
"""

_V2_COLUMNS = (('evidence_level', 'TEXT'), ('safety_class', 'TEXT'))

_V2_DDL = """
CREATE TABLE IF NOT EXISTS training_eligibility(
    sample_id INTEGER NOT NULL REFERENCES samples(sample_id),
    task TEXT NOT NULL,
    eligible INTEGER NOT NULL,
    label TEXT,
    reasons TEXT,
    rules_version TEXT NOT NULL,
    evaluated_utc TEXT NOT NULL,
    PRIMARY KEY (sample_id, task)
);
CREATE INDEX IF NOT EXISTS ix_eligibility_task ON training_eligibility(task, eligible, label);
CREATE TRIGGER IF NOT EXISTS tr_samples_safe_insert BEFORE INSERT ON samples
WHEN (NEW.status = 'SAFE' AND COALESCE(NEW.evidence_level, '') <> 'PHYSICALLY_VALIDATED')
  OR (NEW.safety_class = 'PHYSICAL_SAFE' AND (NEW.status <> 'SAFE'
      OR COALESCE(NEW.evidence_level, '') <> 'PHYSICALLY_VALIDATED'))
  OR (NEW.safety_class = 'SIMULATION_SAFE' AND COALESCE(NEW.evidence_level, 'UNVERIFIED') = 'UNVERIFIED')
  OR (NEW.safety_class IS NOT NULL AND NEW.safety_class NOT IN ('PHYSICAL_SAFE', 'SIMULATION_SAFE'))
BEGIN SELECT RAISE(ABORT, 'SAFE csak fizikailag validált bizonyítékkal; SIMULATION_SAFE csak ellenőrzött szimulációból'); END;
CREATE TRIGGER IF NOT EXISTS tr_samples_safe_update BEFORE UPDATE OF status, evidence_level, safety_class ON samples
WHEN (NEW.status = 'SAFE' AND COALESCE(NEW.evidence_level, '') <> 'PHYSICALLY_VALIDATED')
  OR (NEW.safety_class = 'PHYSICAL_SAFE' AND (NEW.status <> 'SAFE'
      OR COALESCE(NEW.evidence_level, '') <> 'PHYSICALLY_VALIDATED'))
  OR (NEW.safety_class = 'SIMULATION_SAFE' AND COALESCE(NEW.evidence_level, 'UNVERIFIED') = 'UNVERIFIED')
  OR (NEW.safety_class IS NOT NULL AND NEW.safety_class NOT IN ('PHYSICAL_SAFE', 'SIMULATION_SAFE'))
BEGIN SELECT RAISE(ABORT, 'SAFE csak fizikailag validált bizonyítékkal; SIMULATION_SAFE csak ellenőrzött szimulációból'); END;
"""


# FAST-CUBE-01: additive run bookkeeping (no schema version change; older
# code ignores the table). ``runs.finished_utc`` is set only for COMPLETED.
RUN_RUNNING, RUN_COMPLETED, RUN_CANCELLED, RUN_FAILED = (
    'RUNNING', 'COMPLETED', 'CANCELLED', 'FAILED')
RUN_STATES = (RUN_RUNNING, RUN_COMPLETED, RUN_CANCELLED, RUN_FAILED)

_RUN_STATE_DDL = """
CREATE TABLE IF NOT EXISTS run_state(
    run_id TEXT PRIMARY KEY REFERENCES runs(run_id),
    state TEXT NOT NULL CHECK (state IN ('RUNNING','COMPLETED','CANCELLED','FAILED')),
    planned_samples INTEGER,
    processed_samples INTEGER NOT NULL DEFAULT 0,
    persisted_samples INTEGER NOT NULL DEFAULT 0,
    detail_log_path TEXT,
    detail_log_lines INTEGER,
    error TEXT,
    updated_utc TEXT NOT NULL
);
"""

SAMPLE_COLUMNS = _SAMPLE_COLUMNS
INSERT_SAMPLE_SQL = (f'INSERT OR IGNORE INTO samples({", ".join(_SAMPLE_COLUMNS)}) '
                     f'VALUES ({", ".join("?" * len(_SAMPLE_COLUMNS))})')


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class SchemaVersionError(RuntimeError):
    pass


class LearningDatabase:
    """Persistent, versioned store of learning samples."""

    def __init__(self, path, *, block_mm: float = DEFAULT_BLOCK_MM):
        self.path = Path(path) if str(path) != ':memory:' else path
        if isinstance(self.path, Path):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('PRAGMA foreign_keys = ON')
        if isinstance(self.path, Path):
            self.conn.execute('PRAGMA journal_mode = WAL')
            self.conn.execute('PRAGMA synchronous = NORMAL')
        self._init_schema(block_mm)

    # ------------------------------------------------------------------
    def _init_schema(self, block_mm):
        existing = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_meta'"
        ).fetchone()
        if existing:
            row = self.conn.execute(
                "SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
            version = int(row['value']) if row else 0
            if version > SCHEMA_VERSION:
                raise SchemaVersionError(
                    f'Az adatbázis sémája ({version}) újabb, mint a kód ({SCHEMA_VERSION}).')
        else:
            version = None
        with self.conn:
            self.conn.executescript(_DDL)
            self._meta_default('schema_version', str(SCHEMA_VERSION if version is None else version))
            self._meta_default('block_mm', repr(float(block_mm)))
            self._meta_default('created_utc', utc_now())
        self._migrate_to_v2()
        self.conn.executescript(_RUN_STATE_DDL)
        self.block_mm = float(self.get_meta('block_mm'))

    def _migrate_to_v2(self):
        """Additive v1 → v2 migration: no row is deleted or relabelled as SAFE.

        Existing evidence is classified from the v1 ``verified`` flag: engine
        results are SIMULATION_VERIFIED (mechanics are not physically
        validated), everything else UNVERIFIED. ``safety_class`` stays NULL.
        """
        present = {r[1] for r in self.conn.execute('PRAGMA table_info(samples)')}
        from_version = int(self.get_meta('schema_version', SCHEMA_VERSION))
        with self.conn:
            for name, kind in _V2_COLUMNS:
                if name not in present:
                    self.conn.execute(f'ALTER TABLE samples ADD COLUMN {name} {kind}')
            if from_version < 2:
                self.conn.execute(
                    "UPDATE samples SET evidence_level = CASE WHEN verified = 1 "
                    "THEN 'SIMULATION_VERIFIED' ELSE 'UNVERIFIED' END "
                    "WHERE evidence_level IS NULL")
        self.conn.executescript(_V2_DDL)
        if from_version < 2:
            with self.conn:
                self.conn.execute("INSERT OR REPLACE INTO schema_meta VALUES ('schema_version', '2')")
                self.conn.execute("INSERT OR REPLACE INTO schema_meta VALUES "
                                  "('migrated_v1_to_v2_utc', ?)", (utc_now(),))

    def _meta_default(self, key, value):
        self.conn.execute('INSERT OR IGNORE INTO schema_meta(key, value) VALUES (?, ?)',
                          (key, value))

    def get_meta(self, key, default=None):
        row = self.conn.execute('SELECT value FROM schema_meta WHERE key=?', (key,)).fetchone()
        return row['value'] if row else default

    def set_meta(self, key, value):
        with self.conn:
            self.conn.execute('INSERT OR REPLACE INTO schema_meta(key, value) VALUES (?, ?)',
                              (key, str(value)))

    @property
    def schema_version(self) -> int:
        return int(self.get_meta('schema_version'))

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @contextmanager
    def transaction(self):
        with self.conn:
            yield self.conn

    # ------------------------------------------------------------------
    # Geometry configurations
    # ------------------------------------------------------------------
    def register_config(self, *, machine_fingerprint=None, world_fingerprint=None,
                        legacy_config_hash=None, rules_version=None,
                        coverage: Optional[Dict[str, str]] = None,
                        required: Iterable[str] = (), description=None) -> str:
        """Register (idempotently) a geometry configuration and return its id.

        ``geometry_complete`` is true only when no required component is
        ``MISSING``. Unknown coverage counts as incomplete.
        """
        coverage = dict(coverage or {})
        required = tuple(required) or tuple(coverage)
        missing = sorted(name for name in required
                         if coverage.get(name, 'MISSING') == 'MISSING')
        complete = bool(coverage) and not missing
        config_id = 'cfg-' + digest({
            'machine': machine_fingerprint, 'world': world_fingerprint,
            'legacy': legacy_config_hash, 'rules': rules_version,
            'coverage': sorted(coverage.items()), 'required': sorted(required)})[:16]
        with self.conn:
            self.conn.execute(
                'INSERT OR IGNORE INTO geometry_configs VALUES (?,?,?,?,?,?,?,?,?,?)',
                (config_id, machine_fingerprint, world_fingerprint, legacy_config_hash,
                 rules_version, json.dumps(coverage, sort_keys=True),
                 ','.join(missing) or None, int(complete), description, utc_now()))
        return config_id

    def config(self, config_id) -> Optional[sqlite3.Row]:
        return self.conn.execute('SELECT * FROM geometry_configs WHERE config_id=?',
                                 (config_id,)).fetchone()

    def activate_config(self, config_id: str, *, software_version=None) -> Dict[str, int]:
        """Declare the machine's current geometry configuration.

        Every stored sample is re-flagged: ``config_current`` = 1 only for
        samples measured with exactly this configuration; others get a
        ``version_mismatch`` note and are excluded from :meth:`lookup_verified`.
        Unknown-configuration samples are never current.
        """
        if self.config(config_id) is None:
            raise KeyError(f'Ismeretlen konfiguráció: {config_id}')
        previous = self.get_meta('active_config')
        rules = self.config(config_id)['rules_version']
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO schema_meta VALUES ('active_config', ?)",
                              (config_id,))
            if software_version is not None:
                self.conn.execute(
                    "INSERT OR REPLACE INTO schema_meta VALUES ('active_software', ?)",
                    (str(software_version),))
        mismatched = self.mark_version_mismatch(config_id, rules_version=rules,
                                                software_version=software_version)
        return {'previous': previous, 'mismatched': mismatched}

    def mark_version_mismatch(self, config_id, *, rules_version=None,
                              software_version=None) -> int:
        """Flag samples whose config / rules / software differ from the given ones.

        ``None`` for ``rules_version`` / ``software_version`` skips that check.
        A sample with an unknown value is flagged ``<name>:ismeretlen``.
        """
        def mismatch(cfg, rules, software):
            notes = []
            for name, value, wanted in (('config', cfg, config_id),
                                        ('rules', rules, rules_version),
                                        ('software', software, software_version)):
                if wanted is None:
                    continue
                if value is None:
                    notes.append(f'{name}:ismeretlen')
                elif value != wanted:
                    notes.append(name)
            return ','.join(notes) or None

        self.conn.create_function('evolve_mismatch', 3, mismatch, deterministic=True)
        with self.conn:
            self.conn.execute(
                'UPDATE samples SET version_mismatch = '
                'evolve_mismatch(config_id, rules_version, software_version), '
                'config_current = CASE WHEN config_id = ? THEN 1 ELSE 0 END', (config_id,))
        return self.conn.execute(
            'SELECT COUNT(*) FROM samples WHERE version_mismatch IS NOT NULL').fetchone()[0]

    # ------------------------------------------------------------------
    # Runs and samples
    # ------------------------------------------------------------------
    def start_run(self, *, test_type, origin, run_id=None, generation=None,
                  source_path=None, stl_id=None, model_version=None, config_id=None,
                  software_version=None, rules_version=None, parameters=None,
                  notes=None) -> str:
        run_id = run_id or f'{test_type}-{utc_now()}-{uuid.uuid4().hex[:12]}'
        with self.conn:
            self.conn.execute(
                'INSERT OR IGNORE INTO runs(run_id, generation, test_type, origin, '
                'source_path, stl_id, model_version, config_id, software_version, '
                'rules_version, schema_version, started_utc, parameters_json, notes) '
                'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (run_id, generation, test_type, origin,
                 None if source_path is None else str(source_path), stl_id, model_version,
                 config_id, software_version, rules_version, SCHEMA_VERSION, utc_now(),
                 json.dumps(parameters, sort_keys=True, default=str)
                 if parameters is not None else None, notes))
        return run_id

    def finish_run(self, run_id):
        with self.conn:
            self.conn.execute('UPDATE runs SET finished_utc=? WHERE run_id=?',
                              (utc_now(), run_id))

    def set_run_state(self, run_id, state, *, planned=None, processed=None, persisted=None,
                      detail_log_path=None, detail_log_lines=None, error=None,
                      commit=True):
        """Upsert the FAST-CUBE-01 run bookkeeping row (``None`` keeps a value).

        Only ``COMPLETED`` sets ``runs.finished_utc``; every other state leaves
        the run unfinished so a partial run is never reported as complete.
        """
        if state not in RUN_STATES:
            raise ValueError(f'Ismeretlen futásállapot: {state}')
        sql = ('INSERT INTO run_state(run_id, state, planned_samples, processed_samples, '
               'persisted_samples, detail_log_path, detail_log_lines, error, updated_utc) '
               'VALUES (?,?,?,COALESCE(?,0),COALESCE(?,0),?,?,?,?) '
               'ON CONFLICT(run_id) DO UPDATE SET state=excluded.state, '
               'planned_samples=COALESCE(?, planned_samples), '
               'processed_samples=COALESCE(?, processed_samples), '
               'persisted_samples=COALESCE(?, persisted_samples), '
               'detail_log_path=COALESCE(?, detail_log_path), '
               'detail_log_lines=COALESCE(?, detail_log_lines), '
               'error=COALESCE(?, error), updated_utc=excluded.updated_utc')
        log_path = None if detail_log_path is None else str(detail_log_path)
        values = (run_id, state, planned, processed, persisted, log_path, detail_log_lines,
                  error, utc_now(), planned, processed, persisted, log_path,
                  detail_log_lines, error)
        if commit:
            with self.conn:
                self.conn.execute(sql, values)
                if state == RUN_COMPLETED:
                    self.conn.execute('UPDATE runs SET finished_utc=? WHERE run_id=?',
                                      (utc_now(), run_id))
        else:
            self.conn.execute(sql, values)

    def run_state(self, run_id) -> Optional[sqlite3.Row]:
        return self.conn.execute('SELECT * FROM run_state WHERE run_id=?',
                                 (run_id,)).fetchone()

    def insert_rows(self, rows, *, progress=None) -> int:
        """Insert prebuilt ``SAMPLE_COLUMNS`` tuples in one transaction.

        ``progress`` = (run_id, processed, persisted_before, state) also updates
        the run bookkeeping inside the *same* transaction, so the stored count
        and the stored samples can never disagree after a crash.
        """
        before = self.conn.total_changes
        with self.conn:
            self.conn.executemany(INSERT_SAMPLE_SQL, rows)
            inserted = self.conn.total_changes - before
            if progress is not None:
                run_id, processed, persisted_before, state = progress
                self.set_run_state(run_id, state, processed=processed,
                                   persisted=persisted_before + inserted, commit=False)
        return inserted

    def run(self, run_id) -> Optional[sqlite3.Row]:
        return self.conn.execute('SELECT * FROM runs WHERE run_id=?', (run_id,)).fetchone()

    def _row_values(self, run_id, record: SampleRecord, path_group):
        row = record.finalize().as_row()
        row['run_id'] = run_id
        row['test_id'] = f'{run_id}:{record.seq}'
        row['path_group'] = path_group if path_group is not None else record.path_group
        if record.local_x is not None and record.local_y is not None \
                and record.local_z is not None:
            b = self.block_mm
            row['block_x'] = int(record.local_x // b)
            row['block_y'] = int(record.local_y // b)
            row['block_z'] = int(record.local_z // b)
        else:
            row['block_x'] = row['block_y'] = row['block_z'] = None
        return tuple(row.get(name) for name in _SAMPLE_COLUMNS)

    def insert_samples(self, run_id, records: Iterable[SampleRecord], *,
                       path_group: Optional[str] = None, commit=True) -> int:
        """Insert samples; re-inserting an existing ``run_id:seq`` is a no-op."""
        values = [self._row_values(run_id, r, path_group) for r in records]
        sql = (f'INSERT OR IGNORE INTO samples({", ".join(_SAMPLE_COLUMNS)}) '
               f'VALUES ({", ".join("?" * len(_SAMPLE_COLUMNS))})')
        before = self.conn.total_changes
        if commit:
            with self.conn:
                self.conn.executemany(sql, values)
        else:
            self.conn.executemany(sql, values)
        return self.conn.total_changes - before

    def writer(self, run_id, *, batch_size=1000, path_group=None) -> 'SampleWriter':
        return SampleWriter(self, run_id, batch_size=batch_size, path_group=path_group)

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def count(self, where: str = '1', params: Iterable[Any] = ()) -> int:
        return self.conn.execute(f'SELECT COUNT(*) FROM samples WHERE {where}',
                                 tuple(params)).fetchone()[0]

    def iter_samples(self, where: str = '1', params: Iterable[Any] = (), *,
                     batch_size: int = 1000, columns: str = '*') -> Iterator[sqlite3.Row]:
        """Stream rows in ``sample_id`` order without loading the table."""
        last = 0
        params = tuple(params)
        if columns != '*' and 'sample_id' not in columns:
            columns = 'sample_id, ' + columns
        while True:
            rows = self.conn.execute(
                f'SELECT {columns} FROM samples WHERE sample_id > ? AND ({where}) '
                f'ORDER BY sample_id LIMIT ?', (last, *params, batch_size)).fetchall()
            if not rows:
                return
            yield from rows
            last = rows[-1]['sample_id']

    def samples_at_meshpoint(self, x, y, z) -> List[sqlite3.Row]:
        """All samples (orientations / machine states / configs) of one grid point."""
        key = tuple(round(float(v)) for v in (x, y, z))
        return self.conn.execute(
            'SELECT * FROM samples WHERE grid_x=? AND grid_y=? AND grid_z=? '
            'ORDER BY sample_id', key).fetchall()

    def lookup_verified(self, sample_hash: str, config_id: str) -> Optional[sqlite3.Row]:
        """Reusable verified result: same situation hash AND same configuration.

        Results of any other (or unknown) configuration are never returned,
        so a geometry change always forces re-evaluation.
        """
        return self.conn.execute(
            'SELECT * FROM samples WHERE sample_hash=? AND config_id=? AND verified=1 '
            'AND valid=1 AND COALESCE(config_current, 1)=1 AND '
            "(version_mismatch IS NULL) ORDER BY sample_id DESC LIMIT 1",
            (sample_hash, config_id)).fetchone()

    def status_counts(self, where='1', params=()) -> Dict[str, int]:
        return {row[0]: row[1] for row in self.conn.execute(
            f'SELECT status, COUNT(*) FROM samples WHERE {where} GROUP BY status',
            tuple(params))}

    def summary(self) -> Dict[str, Any]:
        q = self.conn.execute
        return {
            'schema_version': self.schema_version,
            'samples': self.count(),
            'runs': q('SELECT COUNT(*) FROM runs').fetchone()[0],
            'configs': q('SELECT COUNT(*) FROM geometry_configs').fetchone()[0],
            'by_status': self.status_counts(),
            'by_test_type': {r[0]: r[1] for r in q(
                'SELECT test_type, COUNT(*) FROM samples GROUP BY test_type')},
            'verified': self.count('verified=1'),
            'invalid': self.count('valid=0'),
            'duplicates': self.count('duplicate_of IS NOT NULL'),
            'version_mismatch': self.count('version_mismatch IS NOT NULL'),
            'by_split': {str(r[0]): r[1] for r in q(
                'SELECT split, COUNT(*) FROM samples GROUP BY split')},
        }

    # ------------------------------------------------------------------
    # Resumable import bookkeeping
    # ------------------------------------------------------------------
    def progress(self, source_key) -> Optional[sqlite3.Row]:
        return self.conn.execute('SELECT * FROM import_progress WHERE source_key=?',
                                 (source_key,)).fetchone()

    def save_progress(self, source_key, *, source_path, size, mtime, position, records,
                      skipped, status, run_id, state=None, commit=True):
        sql = ('INSERT OR REPLACE INTO import_progress VALUES (?,?,?,?,?,?,?,?,?,?,?)')
        values = (source_key, str(source_path), size, mtime, position, records, skipped,
                  status, run_id, json.dumps(state) if state is not None else None, utc_now())
        if commit:
            with self.conn:
                self.conn.execute(sql, values)
        else:
            self.conn.execute(sql, values)


class SampleWriter:
    """Buffered writer: one transaction per ``batch_size`` samples."""

    def __init__(self, db: LearningDatabase, run_id, *, batch_size=1000, path_group=None):
        self.db, self.run_id, self.batch_size = db, run_id, int(batch_size)
        self.path_group = path_group
        self.buffer: List[SampleRecord] = []
        self.written = 0

    def add(self, record: SampleRecord):
        self.buffer.append(record)
        if len(self.buffer) >= self.batch_size:
            self.flush()

    def flush(self):
        if self.buffer:
            self.written += self.db.insert_samples(self.run_id, self.buffer,
                                                   path_group=self.path_group)
            self.buffer = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.flush()
