"""EVOLVE-01 / FIX-01: read-only audit of the learning database.

* :func:`backup` – consistent online copy (``sqlite3`` backup API), never
  touches the source rows.
* :func:`inventory` – sample counts by test type, origin, evidence level,
  configuration state, status, duplicate / split state and missing inputs.
  Pure SQL aggregates: the table is never loaded into memory.
* :func:`safe_blockers` – why an evaluator cannot produce SAFE: per obstacle
  component and validation rule.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any, Dict, Optional

try:
    from ._machine import ppe
    from .database import LearningDatabase
except ImportError:  # direct module loading in focused tests
    from _machine import ppe
    from database import LearningDatabase

ENGINE_ORIGIN_PREFIX = 'engine:'
MAIN_TEST_TYPES = ('cube', 'sphere', 'stl_path', 'mechanical_limit')


def backup(db_path, target: Optional[Path] = None) -> Path:
    """Copy the database (including WAL content) to ``target`` read-only-safely."""
    db_path = Path(db_path)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target = Path(target) if target else db_path.with_name(f'{db_path.stem}.backup-{stamp}.sqlite')
    if target.exists():
        raise FileExistsError(target)
    source = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    destination = sqlite3.connect(str(target))
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    return target


def _rows(db: LearningDatabase, sql: str, params=()):
    return [dict(r) for r in db.conn.execute(sql, params)]


def _columns(db: LearningDatabase) -> set:
    return {r[1] for r in db.conn.execute('PRAGMA table_info(samples)')}


def inventory(db: LearningDatabase) -> Dict[str, Any]:
    """Counts only; ``source_kind`` = fresh engine simulation vs legacy import."""
    columns = _columns(db)
    source_kind = (f"CASE WHEN origin LIKE '{ENGINE_ORIGIN_PREFIX}%' "
                   "THEN 'engine_simulation' ELSE 'legacy_import' END")
    evidence = 'evidence_level' if 'evidence_level' in columns else (
        "CASE WHEN verified = 1 THEN 'verified(v1)' ELSE 'unverified(v1)' END")
    config_state = ("CASE WHEN config_id IS NULL THEN 'unknown_config' "
                    "WHEN config_current = 1 THEN 'active_config' "
                    "WHEN config_current = 0 THEN 'stale_config' ELSE 'not_evaluated' END")
    total = db.count()
    missing = {}
    for label, condition in (
            ('local_xyz', 'local_x IS NULL OR local_y IS NULL OR local_z IS NULL'),
            ('machine_xyz', 'machine_x IS NULL OR machine_y IS NULL OR machine_z IS NULL'),
            ('z1_z2_z3', 'z1 IS NULL OR z2 IS NULL OR z3 IS NULL'),
            ('orientation', '(normal_x IS NULL OR normal_y IS NULL OR normal_z IS NULL) '
                            'AND (tilt_deg IS NULL OR azimuth_deg IS NULL)'),
            ('config_id', 'config_id IS NULL'),
            ('missing_geometry_reported', 'missing_geometry IS NOT NULL'),
            ('prev_state', 'prev_state_json IS NULL'),
            ('stl_model_version', "test_type = 'stl_path' AND model_version IS NULL")):
        missing[label] = db.count(condition)
    result = {
        'schema_version': db.schema_version,
        'total': total,
        'by_test_type': {r['k']: r['n'] for r in _rows(
            db, 'SELECT test_type k, COUNT(*) n FROM samples GROUP BY 1 ORDER BY 1')},
        'by_source_kind': {r['k']: r['n'] for r in _rows(
            db, f'SELECT {source_kind} k, COUNT(*) n FROM samples GROUP BY 1')},
        'by_evidence': {r['k']: r['n'] for r in _rows(
            db, f'SELECT {evidence} k, COUNT(*) n FROM samples GROUP BY 1')},
        'by_config_state': {r['k']: r['n'] for r in _rows(
            db, f'SELECT {config_state} k, COUNT(*) n FROM samples GROUP BY 1')},
        'by_status': {r['k']: r['n'] for r in _rows(
            db, 'SELECT status k, COUNT(*) n FROM samples GROUP BY 1')},
        'duplicates': db.count('duplicate_of IS NOT NULL'),
        'by_split': {str(r['k']): r['n'] for r in _rows(
            db, 'SELECT split k, COUNT(*) n FROM samples GROUP BY 1')},
        'invalid': db.count('valid = 0'),
        'missing': missing,
        'matrix': _rows(db, f'SELECT test_type, {source_kind} source, {evidence} evidence, '
                            f'{config_state} config, status, COUNT(*) n FROM samples '
                            'GROUP BY 1,2,3,4,5 ORDER BY 1,2,3,4,5'),
        'configs': _rows(db, 'SELECT config_id, geometry_complete, missing_components, '
                             'rules_version, created_utc FROM geometry_configs'),
        'active_config': db.get_meta('active_config'),
    }
    if 'safety_class' in columns:
        result['by_safety_class'] = {str(r['k']): r['n'] for r in _rows(
            db, 'SELECT safety_class k, COUNT(*) n FROM samples GROUP BY 1')}
    return result


# --------------------------------------------------------------------------
# SAFE blockers
# --------------------------------------------------------------------------

_COMPONENT_NOTES = {
    'gantry': 'CoreXY kereszthíd: a CollisionWorld-ben nincs test (nincs méret, nincs helyzet).',
    'head': 'Nyomtatófej + fűtőblokk + fúvóka: 3 tengelyhez igazított doboz, nem mért méretek.',
    'build_plate': 'Tárgyasztal: a lemez sarkaiból háromszögekkel, vastagság nélkül.',
    'machine_structure': 'Keretoszlopok: a régi oszlopok SPHERE-FIX-01 óta kikapcsolva '
                         '(rossz elrendezéshez mérték), valós geometria nem ismert.',
    'deposited_material': 'Lerakott anyag: cellás közelítés a pályából (modellezett).',
}


def safe_blockers(evaluator) -> Dict[str, Any]:
    """What keeps ``evaluator`` from returning SAFE, component by component."""
    coverage = evaluator._coverage()
    required = tuple(evaluator.required_components)
    machine = evaluator.machine
    geometry = machine.bed.mechanical_geometry
    world = evaluator.world
    components = {}
    for name in ppe.GEOMETRY_COMPONENTS:
        state = coverage.get(name, ppe.MISSING)
        components[name] = {
            'coverage': state,
            'required': name in required,
            'blocks_safe': name in required and state == ppe.MISSING,
            'declared_absent_only': state == ppe.DECLARED_ABSENT,
            'note': _COMPONENT_NOTES.get(name),
        }
    head = {}
    if world is not None:
        head = {name: {'size': list(getattr(world, f'{name}_size')),
                       'offset_z': getattr(world, f'{name}_offset_z')}
                for name in ('heater_block', 'head_cover', 'nozzle')}
    blocking = [n for n, c in components.items() if c['blocks_safe']]
    return {
        'components': components,
        'head_boxes': head,
        'machine_structure_bounds': None if world is None else (
            None if world.machine_structure_bounds is None else str(world.machine_structure_bounds)),
        'mechanics_validated': bool(geometry.validated),
        'require_validated_mechanics': bool(machine.bed.require_validated_mechanics),
        'rules': {
            'engine_safe_requires': 'kinematika OK + nincs ütközés + egyik kötelező komponens sem MISSING',
            'physical_safe_requires': 'fenti + mechanika fizikailag validált + minden komponens MODELED',
            'simulation_safe_requires': 'fenti szimulációs feltételek + minden komponens MODELED/APPROXIMATE '
                                        '(csak deklarált hiány nem elég)',
        },
        'blocking_components': blocking,
        'physical_safe_possible': bool(geometry.validated) and all(
            c['coverage'] == ppe.MODELED for c in components.values()),
        'simulation_safe_possible': all(
            c['coverage'] in (ppe.MODELED, ppe.APPROXIMATE) for c in components.values()),
    }
