"""Persistent geometry knowledge store (GEOMETRY-REPAIR-02 schema 1; GEOMETRY-INTEGRATION-01
schema 2). Opt-in: nothing in the slicers writes here unless a caller asks for it.

A small, append-only SQLite file with the repair/validity rule catalogue, the parameter sets
(policies) and content-addressed observations with their provenance. It is deliberately
SEPARATE from the EVOLVE-01 learning database (``core.learning.database.LearningDatabase``,
``learning_db/fiveaxis_learning.sqlite``): that store holds one row per machine test case
(point x orientation x machine state x geometry configuration) whose ``status`` is restricted
to SAFE / COLLISION / UNREACHABLE / UNKNOWN, with a trigger that admits SAFE only with physical
validation. A repair rule or a geometry observation is neither a machine sample nor a safety
verdict; storing it there would misuse those columns and change a verified schema. Nothing
here opens the learning database, and a store path inside ``learning_db/`` or named like the
learning database is refused. An import there remains a separate, explicit decision.

Schema 2 (GEOMETRY-INTEGRATION-01)
----------------------------------
* ``rules``: immutable catalogue entries; a rule id is registered once; the same id with
  different content is refused (a changed rule needs a new id, e.g. ``_V2``).
* ``parameter_sets``: the policy JSON of every parameter set, keyed by the same sha256 the
  policies use themselves (``NormalizationPolicy.sha256``, ``RobustnessPolicy.sha256``), so an
  observation's ``policy_sha256`` leads to its parameters and observations can be retrieved by
  parameter values.
* ``observations``: identified by the sha256 of their canonical CONTENT (rule, outcome, mode,
  geometry identities, policy, layer, level, deviation, evidence) - not of their source, so the
  same evidence collected twice, from the same or from another run, is stored once
  (no duplicate evidence). Every observation is ``COMPUTED_GEOMETRY`` evidence with physical
  status ``NOT_QUALIFIED`` (CHECK constraints): a geometric repair or classification never
  qualifies a print.
* ``collections`` + ``observation_provenance``: who collected what, from where (task,
  source_ref, tool, code identity, first UTC time); a repeated observation from a new source
  only adds a provenance link.
* Every table is append-only (UPDATE and DELETE abort in triggers).

A schema-1 file (GEOMETRY-REPAIR-02) is never modified: ``GeometryKnowledgeStore`` refuses to
open it, ``import_v1_store`` reads it read-only and imports its rules and observations with
their original task/source as provenance. ``GeometryKnowledgeStore.open_readonly`` opens a
schema-2 store without any write (retrieval only; a missing file is not created).

GEOMETRY-CLOSEOUT-01 (same schema): ``transaction`` makes several writes one atomic unit,
``merge_store`` adds the content of another schema-2 store under the same content identities,
and ``classify`` / ``stage_summary`` derive from a stored observation in which stage (mesh,
section, offset) a failure happened. Nothing stored is rewritten by a classification, and no
class says that a part can be manufactured.
"""

import hashlib
import json
import math
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 2
CONTRACT = 'GEOMETRY_KNOWLEDGE_STORE_V2'
EXPORT_CONTRACT = 'GEOMETRY_KNOWLEDGE_EXPORT_V2'
V1_SCHEMA_VERSION = 1
V1_CONTRACT = 'GEOMETRY_REPAIR_KNOWLEDGE_V1'
EVIDENCE_LEVEL = 'COMPUTED_GEOMETRY'
PHYSICAL_STATUS = 'NOT_QUALIFIED'
DEFAULT_RELATIVE_PATH = Path('geometry_knowledge') / 'geometry_knowledge.sqlite'
_APPEND_ONLY = ('knowledge_meta', 'rules', 'parameter_sets', 'observations', 'collections',
                'observation_provenance')

_DDL = """
CREATE TABLE IF NOT EXISTS knowledge_meta(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rules(
    rule_id TEXT PRIMARY KEY,
    level TEXT NOT NULL,
    action TEXT NOT NULL,
    catalogue_json TEXT NOT NULL,
    catalogue_sha256 TEXT NOT NULL,
    introduced_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS parameter_sets(
    parameters_sha256 TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    parameters_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS observations(
    observation_id TEXT PRIMARY KEY,
    rule_id TEXT REFERENCES rules(rule_id),
    outcome TEXT NOT NULL,
    mode TEXT,
    model TEXT,
    model_file_sha256 TEXT,
    original_geometry_sha256 TEXT,
    prepared_geometry_sha256 TEXT,
    policy_sha256 TEXT,
    layer INTEGER,
    slice_z_mm REAL,
    deviation_mm REAL,
    evidence_level TEXT NOT NULL CHECK (evidence_level = 'COMPUTED_GEOMETRY'),
    physical_status TEXT NOT NULL CHECK (physical_status = 'NOT_QUALIFIED'),
    evidence_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS collections(
    collection_id TEXT PRIMARY KEY,
    task TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    tool TEXT,
    code_json TEXT NOT NULL,
    collected_at_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS observation_provenance(
    observation_id TEXT NOT NULL REFERENCES observations(observation_id),
    collection_id TEXT NOT NULL REFERENCES collections(collection_id),
    PRIMARY KEY (observation_id, collection_id)
);
CREATE INDEX IF NOT EXISTS ix_observations_rule ON observations(rule_id, outcome);
CREATE INDEX IF NOT EXISTS ix_observations_original ON observations(original_geometry_sha256);
CREATE INDEX IF NOT EXISTS ix_observations_prepared ON observations(prepared_geometry_sha256);
CREATE INDEX IF NOT EXISTS ix_observations_file ON observations(model_file_sha256);
CREATE INDEX IF NOT EXISTS ix_observations_policy ON observations(policy_sha256);
CREATE INDEX IF NOT EXISTS ix_provenance_collection ON observation_provenance(collection_id);
""" + ''.join(f"""
CREATE TRIGGER IF NOT EXISTS append_only_update_{t} BEFORE UPDATE ON {t}
BEGIN SELECT RAISE(ABORT, 'geometry knowledge store is append-only'); END;
CREATE TRIGGER IF NOT EXISTS append_only_delete_{t} BEFORE DELETE ON {t}
BEGIN SELECT RAISE(ABORT, 'geometry knowledge store is append-only'); END;
""" for t in _APPEND_ONLY)

_CONTENT_FIELDS = ('rule_id', 'outcome', 'mode', 'model', 'model_file_sha256',
                   'original_geometry_sha256', 'prepared_geometry_sha256', 'policy_sha256',
                   'layer', 'slice_z_mm', 'deviation_mm', 'evidence_level', 'physical_status',
                   'evidence_json')
_OBSERVATION_FIELDS = _CONTENT_FIELDS          # schema-2 columns after observation_id
_V1_FIELDS = ('rule_id', 'outcome', 'task', 'source_ref', 'model', 'model_file_sha256',
              'original_geometry_sha256', 'prepared_geometry_sha256', 'policy_sha256',
              'layer', 'slice_z_mm', 'deviation_mm', 'evidence_level', 'physical_status',
              'evidence_json')


class KnowledgeStoreError(ValueError):
    """Refused write or open (immutable rule changed, invalid observation, wrong schema,
    forbidden path)."""


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False)


def _sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def parameters_sha256(parameters):
    """The digest the policies use themselves (``json.dumps(sort_keys, compact)``)."""
    return hashlib.sha256(json.dumps(parameters, sort_keys=True, separators=(',', ':'))
                          .encode('utf-8')).hexdigest()


def default_store_path(project_root):
    """Persistent store of a project: ``<project_root>/geometry_knowledge/geometry_knowledge.sqlite``."""
    return Path(project_root) / DEFAULT_RELATIVE_PATH


def _refuse_learning_db(path):
    resolved = Path(path).expanduser().resolve()
    if 'learning_db' in resolved.parts or resolved.name.startswith('fiveaxis_learning'):
        raise KnowledgeStoreError(f'refused: {resolved} belongs to the learning database')
    return resolved


def _flatten(value, prefix=''):
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            out.update(_flatten(item, f'{prefix}{key}.'))
        return out
    return {prefix[:-1]: value}


def _schema_version(connection):
    table = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'knowledge_meta'"
    ).fetchone()
    if table is None:
        return None
    row = connection.execute(
        "SELECT value FROM knowledge_meta WHERE key = 'schema_version'").fetchone()
    return None if row is None else int(row[0])


class GeometryKnowledgeStore:
    """Append-only rule catalogue, parameter sets, observations and provenance (schema 2)."""

    def __init__(self, path, *, _readonly=False):
        self.path = _refuse_learning_db(path)
        self.readonly = bool(_readonly)
        self._depth = 0                                # nesting of transaction()
        if self.readonly:
            if not self.path.is_file():
                raise KnowledgeStoreError(f'no knowledge store at {self.path}')
            self.connection = sqlite3.connect(f'file:{self.path}?mode=ro', uri=True)
        else:
            self.connection = sqlite3.connect(str(self.path))
        try:
            self.connection.execute('PRAGMA foreign_keys = ON')
            version = _schema_version(self.connection)
            if version is not None and version != SCHEMA_VERSION:
                raise KnowledgeStoreError(
                    f'knowledge store schema {version} at {self.path}: this module reads and '
                    f'writes schema {SCHEMA_VERSION} only (a schema-1 store is imported '
                    f'read-only with import_v1_store; it is never modified)')
            if self.readonly:
                if version is None:
                    raise KnowledgeStoreError(f'{self.path} is not a knowledge store')
                return
            with self.connection:
                self.connection.executescript(_DDL)
                if version is None:
                    self.connection.executemany(
                        'INSERT INTO knowledge_meta(key, value) VALUES (?, ?)',
                        [('schema_version', str(SCHEMA_VERSION)), ('contract', CONTRACT)])
        except BaseException:
            self.connection.close()
            raise

    @classmethod
    def open_readonly(cls, path):
        """Retrieval only: SQLite read-only mode; a missing file raises (never created)."""
        return cls(path, _readonly=True)

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @contextmanager
    def transaction(self):
        """All writes inside are stored together or, if anything raises, not at all. Every
        write method runs in its own transaction or joins the surrounding one."""
        if not self._depth and not self.connection.in_transaction:
            self.connection.execute('BEGIN IMMEDIATE')
        self._depth += 1
        try:
            yield self
        except BaseException:
            self._depth -= 1
            if not self._depth:
                self.connection.rollback()
            raise
        self._depth -= 1
        if not self._depth:
            try:
                self.connection.commit()
            except BaseException:          # e.g. a full disk: not left open for the next one
                self.connection.rollback()
                raise

    # -------------------------------------------------------------- rules and parameters
    def register_rules(self, catalogue, introduced_by):
        """Register catalogue entries; returns ``{'inserted': n, 'unchanged': n}``."""
        inserted = unchanged = 0
        with self.transaction():
            for entry in catalogue:
                text = _canonical(entry)
                digest = _sha(text)
                row = self.connection.execute(
                    'SELECT catalogue_sha256 FROM rules WHERE rule_id = ?',
                    (entry['rule'],)).fetchone()
                if row is not None:
                    if row[0] != digest:
                        raise KnowledgeStoreError(f'rule {entry["rule"]} is immutable; its '
                                                  f'catalogue entry differs')
                    unchanged += 1
                    continue
                self.connection.execute(
                    'INSERT INTO rules VALUES (?, ?, ?, ?, ?, ?)',
                    (entry['rule'], entry['level'], entry['action'], text, digest,
                     introduced_by))
                inserted += 1
        return {'inserted': inserted, 'unchanged': unchanged}

    def register_parameters(self, kind, parameters, *, expected_sha256=None):
        """Store one parameter set (policy JSON); returns its sha256. ``expected_sha256`` (the
        policy's own digest) must match, so observations link to it."""
        digest = parameters_sha256(parameters)
        if expected_sha256 is not None and digest != expected_sha256:
            raise KnowledgeStoreError(f'parameter set digest {digest} differs from the '
                                      f'policy digest {expected_sha256}')
        with self.transaction():
            self.connection.execute(
                'INSERT OR IGNORE INTO parameter_sets VALUES (?, ?, ?)',
                (digest, str(kind), _canonical(parameters)))
        return digest

    # -------------------------------------------------------------- provenance
    def collection(self, *, task, source_ref, tool=None, code=None):
        """Content-addressed provenance record; the first collection time is kept."""
        if not task or not source_ref:
            raise KnowledgeStoreError('task and source_ref are required')
        code = {} if code is None else code
        identity = {'task': str(task), 'source_ref': str(source_ref),
                    'tool': None if tool is None else str(tool), 'code': code}
        collection_id = _sha(_canonical(identity))
        with self.transaction():
            self.connection.execute(
                'INSERT OR IGNORE INTO collections VALUES (?, ?, ?, ?, ?, ?)',
                (collection_id, identity['task'], identity['source_ref'], identity['tool'],
                 _canonical(code), time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())))
        return collection_id

    # -------------------------------------------------------------- observations
    def add_observation(self, *, outcome, task, source_ref, evidence, rule_id=None, model=None,
                        model_file_sha256=None, original_geometry_sha256=None,
                        prepared_geometry_sha256=None, policy_sha256=None, layer=None,
                        slice_z_mm=None, deviation_mm=None, mode=None, tool=None, code=None,
                        collection_id=None):
        """Insert one observation and its provenance link. Returns True if the evidence is
        new, False if the same content was already stored (then only a new provenance link may
        be added)."""
        for name, value in (('deviation_mm', deviation_mm), ('slice_z_mm', slice_z_mm)):
            if value is not None and not (isinstance(value, (int, float))
                                          and not isinstance(value, bool)
                                          and math.isfinite(value)):
                raise KnowledgeStoreError(f'{name} must be finite or None')
        if not outcome:
            raise KnowledgeStoreError('outcome is required')
        if collection_id is None:
            collection_id = self.collection(task=task, source_ref=source_ref, tool=tool,
                                            code=code)
        try:
            evidence_json = _canonical(evidence)
        except ValueError as exc:
            raise KnowledgeStoreError(f'evidence is not canonical JSON: {exc}') from None
        values = {'rule_id': rule_id, 'outcome': str(outcome), 'mode': mode, 'model': model,
                  'model_file_sha256': model_file_sha256,
                  'original_geometry_sha256': original_geometry_sha256,
                  'prepared_geometry_sha256': prepared_geometry_sha256,
                  'policy_sha256': policy_sha256,
                  'layer': None if layer is None else int(layer),
                  'slice_z_mm': None if slice_z_mm is None else float(slice_z_mm),
                  'deviation_mm': None if deviation_mm is None else float(deviation_mm),
                  'evidence_level': EVIDENCE_LEVEL, 'physical_status': PHYSICAL_STATUS,
                  'evidence_json': evidence_json}
        observation_id = _sha(_canonical(values))
        try:
            with self.transaction():
                cursor = self.connection.execute(
                    f'INSERT OR IGNORE INTO observations(observation_id, '
                    f'{", ".join(_CONTENT_FIELDS)}) VALUES '
                    f'({", ".join("?" * (1 + len(_CONTENT_FIELDS)))})',
                    (observation_id, *(values[k] for k in _CONTENT_FIELDS)))
                new = cursor.rowcount == 1
                self.connection.execute(
                    'INSERT OR IGNORE INTO observation_provenance VALUES (?, ?)',
                    (observation_id, collection_id))
        except sqlite3.IntegrityError as exc:
            raise KnowledgeStoreError(f'observation refused: {exc}') from None
        return new

    # -------------------------------------------------------------- reading
    def rules(self):
        rows = self.connection.execute(
            'SELECT rule_id, introduced_by, catalogue_sha256, catalogue_json FROM rules '
            'ORDER BY rule_id').fetchall()
        return [{'rule': r, 'introduced_by': t, 'catalogue_sha256': d,
                 'catalogue': json.loads(j)} for r, t, d, j in rows]

    def parameter_sets(self):
        rows = self.connection.execute(
            'SELECT parameters_sha256, kind, parameters_json FROM parameter_sets '
            'ORDER BY parameters_sha256').fetchall()
        return [{'parameters_sha256': d, 'kind': k, 'parameters': json.loads(j)}
                for d, k, j in rows]

    def collections(self):
        rows = self.connection.execute(
            'SELECT collection_id, task, source_ref, tool, code_json, collected_at_utc '
            'FROM collections ORDER BY collection_id').fetchall()
        return [{'collection_id': c, 'task': t, 'source_ref': s, 'tool': tool,
                 'code': json.loads(code), 'collected_at_utc': at}
                for c, t, s, tool, code, at in rows]

    def provenance(self, observation_id):
        rows = self.connection.execute(
            'SELECT c.collection_id, c.task, c.source_ref, c.tool, c.collected_at_utc '
            'FROM observation_provenance p JOIN collections c USING (collection_id) '
            'WHERE p.observation_id = ? ORDER BY c.collected_at_utc, c.collection_id',
            (observation_id,)).fetchall()
        return [{'collection_id': c, 'task': t, 'source_ref': s, 'tool': tool,
                 'collected_at_utc': at} for c, t, s, tool, at in rows]

    def _rows(self, where='', args=()):
        rows = self.connection.execute(
            f'SELECT observation_id, {", ".join(_CONTENT_FIELDS)} FROM observations {where} '
            f'ORDER BY observation_id', args).fetchall()
        out = []
        for row in rows:
            item = dict(zip(('observation_id',) + _CONTENT_FIELDS, row))
            item['evidence'] = json.loads(item.pop('evidence_json'))
            item['provenance'] = [p['collection_id'] for p in self.provenance(
                item['observation_id'])]
            out.append(item)
        return out

    def observations(self, rule_id=None):
        if rule_id is None:
            return self._rows()
        return self._rows('WHERE rule_id = ?', (rule_id,))

    def parameter_matches(self, parameters):
        """sha256 of every stored parameter set whose (flattened) values contain all of
        ``parameters`` (flattened, dotted keys; exact JSON equality)."""
        wanted = _flatten(parameters)
        return sorted(p['parameters_sha256'] for p in self.parameter_sets()
                      if all(_flatten(p['parameters']).get(k, _MISSING) == v
                             for k, v in wanted.items()))

    def find(self, *, geometry_sha256=None, file_sha256=None, rule_id=None, outcome=None,
             mode=None, policy_sha256=None, parameters=None, task=None, limit=None):
        """Retrieval by geometry identity (original or prepared), file, rule, outcome, mode,
        parameters (policy digest or parameter values) and collecting task. Each result has
        its provenance (collection ids)."""
        clauses, args = [], []
        if geometry_sha256 is not None:
            clauses.append('(original_geometry_sha256 = ? OR prepared_geometry_sha256 = ?)')
            args += [geometry_sha256, geometry_sha256]
        for column, value in (('model_file_sha256', file_sha256), ('rule_id', rule_id),
                              ('outcome', outcome), ('mode', mode),
                              ('policy_sha256', policy_sha256)):
            if value is not None:
                clauses.append(f'{column} = ?')
                args.append(value)
        if parameters is not None:
            digests = self.parameter_matches(parameters)
            if not digests:
                return []
            clauses.append(f'policy_sha256 IN ({", ".join("?" * len(digests))})')
            args += digests
        if task is not None:
            clauses.append('observation_id IN (SELECT observation_id FROM observation_provenance'
                           ' JOIN collections USING (collection_id) WHERE task = ?)')
            args.append(task)
        rows = self._rows(('WHERE ' + ' AND '.join(clauses)) if clauses else '', tuple(args))
        return rows if limit is None else rows[:int(limit)]

    def geometry_summary(self, *, geometry_sha256=None, file_sha256=None):
        """Outcome counts (mode, rule, outcome) and collecting tasks of one geometry."""
        rows = self.find(geometry_sha256=geometry_sha256, file_sha256=file_sha256)
        counts = {}
        tasks = set()
        for o in rows:
            key = (o['mode'] or '-', o['rule_id'] or '-', o['outcome'])
            counts[key] = counts.get(key, 0) + 1
            tasks.update(p['task'] for p in self.provenance(o['observation_id']))
        return {'observations': len(rows), 'tasks': sorted(tasks),
                'counts': [{'mode': m, 'rule': r, 'outcome': o, 'observations': n}
                           for (m, r, o), n in sorted(counts.items())]}

    def summary(self):
        rows = self.connection.execute(
            'SELECT COALESCE(rule_id, "-"), outcome, COUNT(*), MAX(deviation_mm) '
            'FROM observations GROUP BY rule_id, outcome ORDER BY 1, 2').fetchall()
        return [{'rule': r, 'outcome': o, 'observations': n, 'max_deviation_mm': d}
                for r, o, n, d in rows]

    def stage_summary(self, **where):
        """``classify`` counts of the observations ``find(**where)`` returns."""
        levels = dict(self.connection.execute('SELECT rule_id, level FROM rules'))
        counts = {}
        for o in self.find(**where):
            key = classify(o, levels.get(o['rule_id']))
            counts[key] = counts.get(key, 0) + 1
        return [{'stage': s, 'result': r, 'observations': n}
                for (s, r), n in sorted(counts.items())]

    def counts(self):
        return {t: self.connection.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
                for t in ('rules', 'parameter_sets', 'observations', 'collections',
                          'observation_provenance')}

    def export(self):
        """Deterministic content (sorted) with its digest."""
        links = self.connection.execute(
            'SELECT observation_id, collection_id FROM observation_provenance '
            'ORDER BY observation_id, collection_id').fetchall()
        observations = self.observations()
        for o in observations:
            o.pop('provenance')
        body = {'contract': EXPORT_CONTRACT, 'schema_version': SCHEMA_VERSION,
                'rules': self.rules(), 'parameter_sets': self.parameter_sets(),
                'observations': observations, 'collections': self.collections(),
                'observation_provenance': [list(r) for r in links]}
        return {**body, 'digest': _sha(_canonical(body))}


_MISSING = object()


# ------------------------------------------------------------------ failure stages
MESH, SECTION, OFFSET, MODEL = 'mesh', 'section', 'offset', 'model'
FAILURE, REPAIR_REJECTED, REPORTED, COMPUTED = ('FAILURE', 'REPAIR_REJECTED', 'REPORTED',
                                                'COMPUTED')
# every code perimeter_offset / perimeter_normalization adds to a ContourTopologyError
_OFFSET_PREFIXES = ('INVALID_OFFSET_RING', 'PERIMETER_NORMALIZATION_')
_OFFSET_CODES = frozenset({'DEGENERATE_VERTEX', 'TOUCHING_BOUNDARY', 'OPEN_BOUNDARY',
                           'ORIENTATION_MISMATCH', 'OWNERSHIP'})
_FAILED = ('REJECTED', 'ERROR', 'FAILED', 'INVALID', 'LAYER_REJECTED', 'MATH10_REJECTED',
           'EXPECTATION_NOT_MET')
_ARRANGEMENT_OK = ('CONSISTENT', 'RECONSTRUCTED')


def classify(observation, level=None):
    """``(stage, result)`` of one observation; ``level`` is the level of its rule.

    stage   ``mesh`` / ``section`` / ``offset``: where it belongs; a section record whose
            codes come from the perimeter inset is ``offset`` (the contour itself was valid).
            ``model``: a whole-model outcome that names no fault.
    result  ``FAILURE``: the model or section was refused; ``REPAIR_REJECTED``: a mesh repair
            was refused and the original geometry kept; ``REPORTED``: a topology change of the
            inset, e.g. a thin feature that vanished - neither a failure nor a success;
            ``COMPUTED``: accepted or classified geometry. Never a manufacturing verdict."""
    rule, outcome, evidence = (observation['rule_id'], observation['outcome'],
                               observation['evidence'])
    kind, fault = evidence.get('kind'), evidence.get('first_fault') or {}
    codes = [str(c) for c in (*(evidence.get('codes') or ()), *(fault.get('codes') or ()),
                              fault.get('code')) if c]
    failed = outcome.startswith(_FAILED) or (rule == 'SECTION_ARRANGEMENT_V1'
                                             and outcome not in _ARRANGEMENT_OK)
    if level == OFFSET or kind == 'offset_failure' or any(
            c.startswith(_OFFSET_PREFIXES) or c in _OFFSET_CODES for c in codes):
        stage = OFFSET
    elif level is not None:
        stage = level
    elif fault:
        stage = SECTION
    else:
        stage = MESH if failed and kind != 'fixture' else MODEL
    if outcome == REPORTED:
        return stage, REPORTED
    if failed and level == MESH and outcome == 'REJECTED':
        return stage, REPAIR_REJECTED
    return stage, FAILURE if failed else COMPUTED


# ------------------------------------------------------------------ schema-2 merge
def merge_store(store, path):
    """Add the content of the schema-2 store at ``path`` (opened read-only, never changed) to
    ``store`` in one transaction: rules, parameter sets, collections (with their original
    time), observations and provenance links. Every content identity is recomputed; a row
    whose identity does not match, or a rule or parameter set that differs from the stored one,
    refuses the whole merge. Returns ``{table: {'source', 'added', 'known'}}``; a repeated
    merge adds nothing."""
    path = Path(path)
    if path.resolve() == store.path:
        raise KnowledgeStoreError('a store cannot be merged into itself')
    tables = ('rules', 'parameter_sets', 'collections', 'observations',
              'observation_provenance')
    with GeometryKnowledgeStore.open_readonly(path) as source:
        check = source.connection.execute('PRAGMA integrity_check').fetchall()
        if check != [('ok',)] or source.connection.execute('PRAGMA foreign_key_check').fetchone():
            raise KnowledgeStoreError(f'{path}: damaged store, not merged')
        columns = {t: [c[1] for c in source.connection.execute(f'PRAGMA table_info({t})')]
                   for t in tables}
        rows = {t: [dict(zip(columns[t], row)) for row in source.connection.execute(
            f'SELECT {", ".join(columns[t])} FROM {t} ORDER BY 1, 2')] for t in tables}

    def verify(name, value, expected):
        if value != expected:
            raise KnowledgeStoreError(f'{path}: {name} {value} does not match its content')

    for r in rows['rules']:
        verify('rule', r['catalogue_sha256'], _sha(r['catalogue_json']))
    for r in rows['parameter_sets']:
        verify('parameter set', r['parameters_sha256'],
               parameters_sha256(json.loads(r['parameters_json'])))
    for r in rows['collections']:
        verify('collection', r['collection_id'], _sha(_canonical(
            {'task': r['task'], 'source_ref': r['source_ref'], 'tool': r['tool'],
             'code': json.loads(r['code_json'])})))
    for r in rows['observations']:
        verify('observation', r['observation_id'],
               _sha(_canonical({k: r[k] for k in _CONTENT_FIELDS})))
        verify('evidence of observation ' + r['observation_id'],
               (r['evidence_level'], r['physical_status']), (EVIDENCE_LEVEL, PHYSICAL_STATUS))
    immutable = {'rules': ('rule_id', ('catalogue_sha256', 'level', 'action')),
                 'parameter_sets': ('parameters_sha256', ('kind', 'parameters_json'))}
    out = {}
    try:
        with store.transaction():
            for table in tables:
                added = 0
                for r in rows[table]:
                    key, fields = immutable.get(table, (None, ()))
                    if key is not None:
                        known = store.connection.execute(
                            f'SELECT {", ".join(fields)} FROM {table} WHERE {key} = ?',
                            (r[key],)).fetchone()
                        if known is not None and known != tuple(r[f] for f in fields):
                            raise KnowledgeStoreError(f'{table} {r[key]} is immutable; the '
                                                      f'entry of {path.name} differs')
                    added += store.connection.execute(
                        f'INSERT OR IGNORE INTO {table}({", ".join(columns[table])}) VALUES '
                        f'({", ".join("?" * len(columns[table]))})',
                        tuple(r[c] for c in columns[table])).rowcount
                out[table] = {'source': len(rows[table]), 'added': added,
                              'known': len(rows[table]) - added}
    except sqlite3.IntegrityError as exc:
        raise KnowledgeStoreError(f'{path}: merge refused: {exc}') from None
    return out


# ------------------------------------------------------------------ schema-1 import
def import_v1_store(store, path, *, source_ref, introduced_by=None):
    """Read a GEOMETRY-REPAIR-02 schema-1 store READ-ONLY and import its rules (same
    catalogue -> unchanged) and observations, each with its original task and source as
    provenance (tool ``GEOMETRY_REPAIR_KNOWLEDGE_V1 import``, code = the v1 file sha256)."""
    path = Path(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    old = sqlite3.connect(f'file:{path.resolve()}?mode=ro', uri=True)
    try:
        if _schema_version(old) != V1_SCHEMA_VERSION:
            raise KnowledgeStoreError(f'{path} is not a schema-1 knowledge store')
        rules = old.execute('SELECT catalogue_json, introduced_by FROM rules '
                            'ORDER BY rule_id').fetchall()
        rows = old.execute(f'SELECT observation_id, {", ".join(_V1_FIELDS)} FROM observations '
                           f'ORDER BY observation_id').fetchall()
    finally:
        old.close()
    registered = {'inserted': 0, 'unchanged': 0}
    for text, by in rules:
        result = store.register_rules([json.loads(text)], introduced_by or by)
        registered = {k: registered[k] + result[k] for k in registered}
    added = known = 0
    for row in rows:
        item = dict(zip(('observation_id',) + _V1_FIELDS, row))
        new = store.add_observation(
            outcome=item['outcome'], task=item['task'],
            source_ref=item['source_ref'], tool='GEOMETRY_REPAIR_KNOWLEDGE_V1 import',
            code={'v1_store_sha256': digest, 'v1_source_ref': source_ref},
            evidence=json.loads(item['evidence_json']), rule_id=item['rule_id'],
            model=item['model'], model_file_sha256=item['model_file_sha256'],
            original_geometry_sha256=item['original_geometry_sha256'],
            prepared_geometry_sha256=item['prepared_geometry_sha256'],
            policy_sha256=item['policy_sha256'], layer=item['layer'],
            slice_z_mm=item['slice_z_mm'], deviation_mm=item['deviation_mm'])
        added += new
        known += not new
    return {**registered, 'v1_observations': len(rows), 'observations_added': added,
            'observations_already_known': known, 'v1_store_sha256': digest}


# ------------------------------------------------------------------ importers
def import_gr01_knowledge(store, path, *, source_ref):
    """GEOMETRY-REPAIR-01 ``knowledge_records.json`` (rules + per-model/per-case records)."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    counts = store.register_rules(data['rules'], 'GEOMETRY-REPAIR-01')
    added = 0
    for item in data['observations']:
        if 'rules' in item:
            base = dict(task='GEOMETRY-REPAIR-01', source_ref=source_ref, model=item['model'],
                        model_file_sha256=item.get('stl_sha256'),
                        original_geometry_sha256=item.get('original_geometry_sha256'),
                        prepared_geometry_sha256=item.get('normalized_geometry_sha256'),
                        policy_sha256=item.get('policy_sha256'))
            added += store.add_observation(outcome=item['status'], evidence={
                'kind': 'model', 'first_fault': item.get('first_fault'),
                'evidence': item.get('evidence')}, **base)
            for rule, outcome_counts in sorted(item['rules'].items()):
                for outcome in ('APPLIED', 'REJECTED', 'ACCEPTED', 'LAYER_REJECTED'):
                    if outcome_counts.get(outcome):
                        added += store.add_observation(
                            rule_id=rule, outcome=outcome,
                            deviation_mm=outcome_counts.get('max_deviation_mm'),
                            evidence={'kind': 'rule_count', 'count': outcome_counts[outcome],
                                      **{k: v for k, v in outcome_counts.items()
                                         if k not in ('APPLIED', 'REJECTED', 'ACCEPTED',
                                                      'LAYER_REJECTED')}}, **base)
        else:
            added += store.add_observation(
                outcome='EXPECTATION_MET' if item.get('expectation_met') else
                'EXPECTATION_NOT_MET', task='GEOMETRY-REPAIR-01', source_ref=source_ref,
                model=item['model'], evidence={'kind': 'fixture', 'level': item.get('level'),
                                               'evidence': item.get('evidence')})
    return {**counts, 'observations_added': added}


def observations_from_preprocess(record, section=None, *, model=None, status=None,
                                 first_fault=None):
    """Observation dictionaries (``add_observation`` keyword sets) from one
    ``geometry_preprocess.prepare_geometry`` record and its ``RobustSectionNormalizer``
    record."""
    base = {'model': model,
            'model_file_sha256': (record.get('source') or {}).get('file_sha256'),
            'original_geometry_sha256': record.get('original', {}).get('geometry_sha256'),
            'prepared_geometry_sha256': record.get('prepared', {}).get('geometry_sha256'),
            'policy_sha256': record.get('policy_sha256')}
    out = [dict(base, rule_id=None, outcome=status or record.get('status'),
                evidence={'kind': 'model', 'decision': record.get('decision'),
                          'violations': record.get('violations'),
                          'first_fault': first_fault})]
    validation = record.get('validation', {})
    out.append(dict(base, rule_id='FINITE_COORDINATE_VALIDATION_V1',
                    outcome=validation.get('status', 'SKIPPED'),
                    evidence={k: validation.get(k) for k in (
                        'codes', 'ulps_per_resolution', 'contour_tolerance_mm',
                        'max_abs_coordinate_mm')}))
    for repair in record.get('mesh_normalization', {}).get('repairs', []):
        out.append(dict(base, rule_id=repair['rule'], outcome=repair['status'],
                        deviation_mm=repair.get('deviation_mm'),
                        evidence={'kind': 'mesh_repair', 'decision': record.get('decision'),
                                  **{k: v for k, v in repair.items()
                                     if k in ('reason', 'members', 'diameter_mm',
                                              'flap_height_mm', 'limit_mm', 'edge_use',
                                              'edge_xyz', 'apex_xyz')}}))
    if 'certificate_after' in record:
        out.append(dict(base, rule_id='TOPOLOGY_CERTIFICATE_V1',
                        outcome='REJECTED' if record['certificate_violations'] else 'ACCEPTED',
                        evidence={'violations': record['certificate_violations'],
                                  'expected_deltas': record.get('expected_deltas'),
                                  'before': {k: record['certificate_before'].get(k) for k in (
                                      'faces', 'boundary_edges', 'nonmanifold_edges',
                                      'nonmanifold_vertices', 'components',
                                      'closed_components', 'genus_sum')},
                                  'after': {k: record['certificate_after'].get(k) for k in (
                                      'faces', 'boundary_edges', 'nonmanifold_edges',
                                      'nonmanifold_vertices', 'components',
                                      'closed_components', 'genus_sum')}}))
    if 'deviation_audit' in record:
        audit = record['deviation_audit']
        out.append(dict(base, rule_id='REPAIR_DEVIATION_AUDIT_V1', outcome=audit['status'],
                        deviation_mm=audit['hausdorff_bound_mm'],
                        evidence={k: audit[k] for k in (
                            'limit_mm', 'violations', 'removed_faces', 'collapsed_faces',
                            'record_max_deviation_mm')}))
    if section is not None:
        for event in section['section_normalization']['events']:
            out.append(dict(base, rule_id=event['rule'], outcome=event['status'],
                            layer=event.get('layer'), slice_z_mm=event.get('slice_z_mm'),
                            deviation_mm=event.get('deviation_mm'),
                            evidence={k: event[k] for k in ('events', 'spans_mm',
                                                            'diameter_mm', 'layer_codes',
                                                            'not_applied') if k in event}))
        audit = section['winding_consensus_audit']
        out.append(dict(base, rule_id='WINDING_CONSENSUS_AUDIT_V1',
                        outcome='FAILED' if audit['failed'] else 'CONSISTENT',
                        evidence={k: audit[k] for k in ('sections', 'consistent', 'failed',
                                                        'skipped')}))
        for failure in audit['failures']:
            out.append(dict(base, rule_id='WINDING_CONSENSUS_AUDIT_V1',
                            outcome='FAILED_' + failure['reason'], layer=failure['layer'],
                            slice_z_mm=failure['slice_z_mm'], evidence=failure))
        for entry in section['arrangement']['records']:
            out.append(dict(base, rule_id='SECTION_ARRANGEMENT_V1', outcome=entry['verdict'],
                            layer=entry['layer'], slice_z_mm=entry['slice_z_mm'],
                            deviation_mm=entry.get('deviation_mm'),
                            evidence={k: entry[k] for k in (
                                'codes', 'contacts', 'winding_histogram',
                                'interpretation_areas_mm2', 'rings_before', 'rings_after')
                                if k in entry}))
    return out


def observations_from_normalization(mesh_record, section=None, *, model=None, status=None,
                                    first_fault=None, file_sha256=None):
    """Observation dictionaries (``add_observation`` keyword sets) from one
    GEOMETRY-REPAIR-01 ``normalize_mesh`` record and its ``SectionNormalizer`` record
    (the ``normalized`` geometry mode)."""
    base = {'model': model, 'model_file_sha256': file_sha256,
            'original_geometry_sha256': mesh_record.get('original', {}).get('geometry_sha256'),
            'prepared_geometry_sha256': mesh_record.get('normalized', {}).get('geometry_sha256'),
            'policy_sha256': mesh_record.get('policy_sha256')}
    out = [dict(base, rule_id=None, outcome=status or 'NORMALIZED',
                evidence={'kind': 'model', 'changed': mesh_record.get('changed'),
                          'max_deviation_mm': mesh_record.get('max_deviation_mm'),
                          'first_fault': first_fault})]
    for repair in mesh_record.get('repairs', []):
        out.append(dict(base, rule_id=repair['rule'], outcome=repair['status'],
                        deviation_mm=repair.get('deviation_mm'),
                        evidence={'kind': 'mesh_repair', **{k: v for k, v in repair.items()
                                                            if k in ('reason', 'members',
                                                                     'diameter_mm',
                                                                     'flap_height_mm',
                                                                     'limit_mm', 'edge_use',
                                                                     'edge_xyz', 'apex_xyz')}}))
    if section is not None:
        for event in section.get('events', []):
            out.append(dict(base, rule_id=event['rule'], outcome=event['status'],
                            layer=event.get('layer'), slice_z_mm=event.get('slice_z_mm'),
                            deviation_mm=event.get('deviation_mm'),
                            evidence={k: event[k] for k in ('events', 'spans_mm',
                                                            'diameter_mm', 'layer_codes',
                                                            'not_applied') if k in event}))
    return out
