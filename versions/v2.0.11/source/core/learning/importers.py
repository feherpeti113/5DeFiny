"""EVOLVE-01: separately runnable, resumable importers for existing results.

Supported sources
-----------------
* GUI runtime logs (``logs/slicer_runtime_*.log``, JSON lines):
  ``calibration_sample`` (cube), ``path_target_solved`` / ``path_target_failed``
  (STL path).
* Point CSVs written by the headless tools: sphere test
  (``sphere_calibration_points.csv``), log replays (``*_headless.csv``) and the
  machine mesh sweep (``fiveaxis_mesh_generated.csv``).
* TASK-04 bridge JSONL (``MeshpointLimitsBridge.save_jsonl``).
* meshpointLIMITS grid JSONL (``MeshPointStorage.save``).

Every importer streams the file line by line, commits one batch together with
its byte offset, honours ``max_records`` / ``should_stop`` and resumes from the
stored offset on the next call. Legacy verdicts are never upgraded to SAFE and
the geometry configuration of legacy files is unknown (``config_id`` NULL).
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

try:
    from ._machine import ppe, meshpoint_limits
    from .database import LearningDatabase
    from .adapters import RunContext, sample_from_result, meshpoint_sample
    from .records import (SampleRecord, classify_error_text, normalize_status, to_bool,
                          join_names, CUBE, SPHERE, STL_PATH, MESH_SWEEP, MESHPOINT,
                          COLLISION, UNREACHABLE, UNKNOWN)
except ImportError:  # direct module loading in focused tests
    from _machine import ppe, meshpoint_limits
    from database import LearningDatabase
    from adapters import RunContext, sample_from_result, meshpoint_sample
    from records import (SampleRecord, classify_error_text, normalize_status, to_bool,
                         join_names, CUBE, SPHERE, STL_PATH, MESH_SWEEP, MESHPOINT,
                         COLLISION, UNREACHABLE, UNKNOWN)

KNOWN_OBJECTS = ('deposited_material', 'machine_structure', 'build_plate', 'heater_block',
                 'head_cover', 'nozzle', 'gantry', 'head', 'stl_surface')


@dataclass
class ImportResult:
    source_key: str
    run_id: str
    inserted: int
    skipped: int
    position: int
    status: str            # 'done' | 'partial' | 'unchanged'

    @property
    def finished(self) -> bool:
        return self.status in ('done', 'unchanged')


def obstacle_from_kind(kind: Optional[str]) -> Optional[str]:
    """``build_plate_machine_structure`` → ``machine_structure`` (object B)."""
    if not kind:
        return None
    for name in sorted(KNOWN_OBJECTS, key=len, reverse=True):
        if kind.endswith('_' + name) or kind == name:
            return name
    return None


def link_sequence_states(db: LearningDatabase, run_id: str) -> int:
    """Fill unknown previous/next machine states from neighbouring samples of
    the same path (``path_group``) in ``seq`` order. Unknown stays unknown."""
    own = ("CASE WHEN n.z1 IS NULL THEN NULL ELSE json_object("
           "'motors', json_array(n.z1, n.z2, n.z3), 'head', "
           "CASE WHEN n.machine_x IS NULL THEN NULL ELSE "
           "json_array(n.machine_x, n.machine_y, n.machine_z) END) END")
    with db.conn:
        cur = db.conn.execute(
            f"UPDATE samples SET "
            f"prev_state_json = COALESCE(prev_state_json, (SELECT {own} FROM samples n "
            f"  WHERE n.run_id = samples.run_id AND n.path_group = samples.path_group "
            f"  AND n.seq < samples.seq ORDER BY n.seq DESC LIMIT 1)), "
            f"next_state_json = COALESCE(next_state_json, (SELECT {own} FROM samples n "
            f"  WHERE n.run_id = samples.run_id AND n.path_group = samples.path_group "
            f"  AND n.seq > samples.seq ORDER BY n.seq LIMIT 1)) "
            f"WHERE run_id = ? AND path_group IS NOT NULL", (run_id,))
    return cur.rowcount


# --------------------------------------------------------------------------
# Generic resumable line importer
# --------------------------------------------------------------------------

def import_lines(db: LearningDatabase, path, *, source_key: str, run_kwargs: Dict[str, Any],
                 parse: Callable[[str, Dict[str, Any]], List[SampleRecord]],
                 header: Optional[Callable[[str, Dict[str, Any]], None]] = None,
                 batch_size: int = 2000, max_records: Optional[int] = None,
                 should_stop: Optional[Callable[[], bool]] = None) -> ImportResult:
    """Stream ``path`` from the stored offset; commit rows + offset atomically.

    ``parse(line, state)`` returns the samples of one line; ``state`` is a JSON
    dict persisted with the offset (``state['line']`` is the 1-based line no.).
    """
    path = Path(path)
    stat = os.stat(path)
    progress = db.progress(source_key)
    position, records, skipped = 0, 0, 0
    state: Dict[str, Any] = {'line': 0}
    run_id = run_kwargs.get('run_id') or f'import:{source_key}'
    if progress is not None:
        if (progress['status'] == 'done' and progress['source_size'] == stat.st_size
                and progress['source_mtime'] == stat.st_mtime):
            return ImportResult(source_key, progress['run_id'], 0, 0,
                                progress['position'], 'unchanged')
        if stat.st_size >= progress['position']:      # unchanged or appended: resume
            position, records = progress['position'], progress['records']
            skipped, run_id = progress['skipped'], progress['run_id']
            state = json.loads(progress['state_json'] or '{"line": 0}')
        else:                                          # rewritten: new run
            run_id = f'{run_id}@{int(stat.st_mtime)}'
    db.start_run(run_id=run_id, **{k: v for k, v in run_kwargs.items() if k != 'run_id'})

    inserted = 0
    status = 'partial'
    with path.open('rb') as stream:
        stream.seek(position)
        if position == 0 and header is not None:
            first = stream.readline()
            state['line'] = 1
            header(first.decode('utf-8', errors='replace'), state)
            position = stream.tell()
        while True:
            batch: List[SampleRecord] = []
            eof = False
            while len(batch) < batch_size:
                if max_records is not None and inserted + len(batch) >= max_records:
                    break
                raw = stream.readline()
                if not raw:
                    eof = True
                    break
                if not raw.endswith(b'\n') and stream.tell() == stat.st_size \
                        and os.stat(path).st_size > stat.st_size:
                    stream.seek(position)  # line still being written; stop before it
                    eof = True
                    break
                state['line'] += 1
                line = raw.decode('utf-8', errors='replace')
                if line.strip():
                    try:
                        parsed = parse(line, state)
                    except (ValueError, TypeError, KeyError) as exc:
                        parsed = []
                        skipped += 1
                        state.setdefault('errors', [])
                        if len(state['errors']) < 20:
                            state['errors'].append(f'{state["line"]}: {type(exc).__name__}: {exc}')
                    batch.extend(parsed)
                position = stream.tell()
            done = eof
            with db.conn:
                n = db.insert_samples(run_id, batch, commit=False)
                inserted += n
                records += n
                db.save_progress(source_key, source_path=path, size=stat.st_size,
                                 mtime=stat.st_mtime, position=position, records=records,
                                 skipped=skipped, status='done' if done else 'partial',
                                 run_id=run_id, state=state, commit=False)
            if done:
                status = 'done'
                break
            if max_records is not None and inserted >= max_records:
                break
            if should_stop is not None and should_stop():
                break
    if status == 'done':
        link_sequence_states(db, run_id)
        db.finish_run(run_id)
    return ImportResult(source_key, run_id, inserted, skipped, position, status)


def _key(path, kind):
    return f'{kind}:{Path(path).resolve()}'


# --------------------------------------------------------------------------
# GUI runtime log
# --------------------------------------------------------------------------

def _contacts(event):
    contacts = event.get('collision_contacts') or []
    kinds, obstacles, distances = [], [], []
    for contact in contacts:
        if isinstance(contact, dict):
            kinds.append(f"{contact.get('object_a')}_{contact.get('object_b')}")
            obstacles.append(contact.get('object_b'))
            if contact.get('distance_mm') is not None:
                distances.append(float(contact['distance_mm']))
        else:
            kinds.append(str(contact))
            obstacles.append(obstacle_from_kind(str(contact)))
    return kinds, obstacles, distances


def _log_parser(source_name, context: RunContext, stl_versions: Dict[str, str]):
    def parse(line: str, state: Dict[str, Any]) -> List[SampleRecord]:
        event = json.loads(line)
        kind = event.get('event')
        ref = f'{source_name}:{state["line"]}'
        if kind == 'model_job_started' and event.get('operation') == 'load':
            state['stl'] = event.get('filename')
            return []
        if kind == 'path_started':
            state['path_no'] = state.get('path_no', 0) + 1
            state['path_mode'] = event.get('path_mode')
            return []
        if kind == 'calibration_sample':
            return [_calibration_record(event, state, ref, context)]
        if kind in ('path_target_solved', 'path_target_failed'):
            return [_path_record(event, state, ref, context, stl_versions)]
        return []
    return parse


def _base(context, test_type, state, ref, event):
    return SampleRecord(test_type=test_type, origin=context.origin, seq=state['line'],
                        generation=context.generation, software_version=context.software_version,
                        run_utc=event.get('timestamp_utc'), source_ref=ref)


def _calibration_record(event, state, ref, context):
    record = _base(context, CUBE, state, ref, event)
    local = event.get('local_position') or (None, None, None)
    for name, value in zip(('local_x', 'local_y', 'local_z'), local):
        record.set_number(name, value)
    for name, key in (('tilt_deg', 'requested_tilt'), ('azimuth_deg', 'requested_azimuth'),
                      ('actual_tilt_deg', 'actual_tilt'), ('actual_azimuth_deg', 'actual_azimuth'),
                      ('position_error_mm', 'position_error_mm'),
                      ('orientation_error_deg', 'orientation_error_deg'),
                      ('obstacle_distance_mm', 'minimum_distance_mm')):
        record.set_number(name, event.get(key))
    record.layer_id = event.get('layer')
    record.motion_type = 'PROBE'
    kinds, obstacles, _ = _contacts(event)
    error = event.get('error')
    collision = to_bool(event.get('collision'))
    if error:
        source = classify_error_text(error) or 'ERROR'
        record.kinematic_status = source
    elif collision:
        source = 'COLLISION'
    elif collision is False:
        source = 'NO_COLLISION_LEGACY'   # legacy check without full geometry
    else:
        source = 'KINEMATIC_OK_UNCHECKED'
    record.source_status = source
    record.status = normalize_status(source, verified=False)
    record.collision_status = ('COLLISION' if collision else 'CLEAR' if collision is False
                               else 'NOT_CHECKED')
    record.collision_kind = join_names(kinds)
    record.obstacle_id = join_names(o for o in obstacles if o)
    record.reason = error or ('Napló: ütközés' if collision else
                              'Napló: nincs ellenőrzött geometriai konfiguráció')
    record.extra = {'index': event.get('index'), 'collision_checked': event.get('collision_checked')}
    return record


def _path_record(event, state, ref, context, stl_versions):
    record = _base(context, STL_PATH, state, ref, event)
    stl = state.get('stl')
    record.stl_id = stl
    record.model_version = stl_versions.get(stl) if stl else None
    record.path_group = f'{ref.split(":")[0]}:path{state.get("path_no", 0)}'
    normal = event.get('surface_normal') or (event.get('nx'), event.get('ny'), event.get('nz'))
    for name, value in zip(('normal_x', 'normal_y', 'normal_z'), normal):
        record.set_number(name, value)
    for name, key in (('tilt_deg', 'bed_tilt'), ('azimuth_deg', 'bed_rotation'),
                      ('actual_tilt_deg', 'actual_bed_tilt'),
                      ('actual_azimuth_deg', 'actual_bed_rotation'),
                      ('position_error_mm', 'position_error_mm'),
                      ('orientation_error_deg', 'orientation_error_deg'),
                      ('machine_x', 'x'), ('machine_y', 'y'),
                      ('z1', 'z1'), ('z2', 'z2'), ('z3', 'z3'),
                      ('obstacle_distance_mm', 'minimum_collision_distance_mm')):
        record.set_number(name, event.get(key))
    record.layer_id = event.get('layer_id', event.get('layer'))
    record.segment_id = event.get('segment_id')
    record.island_id = event.get('island_id')
    record.motion_type = event.get('motion_type') or _motion_from_kind(event.get('segment_kind'))
    record.extruding = to_bool(event.get('extruding'))
    kinds, obstacles, distances = _contacts(event)
    if distances and record.obstacle_distance_mm is None:
        record.obstacle_distance_mm = min(distances)
    collision = to_bool(event.get('collision'))
    error = event.get('error')
    if kinds or collision:
        source = 'COLLISION'
    elif error:
        source = classify_error_text(error) or 'ERROR'
        record.kinematic_status = source
    elif event['event'] == 'path_target_solved':
        source = 'SOLVED_LEGACY'         # reached in the GUI, geometry unverified
    else:
        source = 'FAILED'
    record.source_status = source
    record.status = normalize_status(source, verified=False)
    record.collision_status = 'COLLISION' if source == 'COLLISION' else (
        'CLEAR' if collision is False else 'NOT_CHECKED')
    record.collision_kind = join_names(kinds)
    record.obstacle_id = join_names(o for o in obstacles if o)
    record.reason = error or ('Napló: ütközés' if source == 'COLLISION' else
                              'Napló: nincs ellenőrzött geometriai konfiguráció')
    record.extra = {k: event.get(k) for k in ('index', 'segment_kind', 'kinematic_mode',
                                               'future_collision', 'hypothetical_collision',
                                               'orientation_defaulted', 'nozzle_z')
                    if k in event}
    record.extra['path_mode'] = state.get('path_mode')
    return record


def _motion_from_kind(kind):
    if not kind:
        return None
    kind = str(kind).lower()
    if 'perimeter' in kind:
        return 'PERIMETER'
    if 'infill' in kind:
        return 'INFILL'
    if 'travel' in kind:
        return 'TRAVEL'
    return kind.upper()


def import_runtime_log(db: LearningDatabase, path, *, generation=None, software_version=None,
                       stl_versions: Optional[Dict[str, str]] = None, **options) -> ImportResult:
    path = Path(path)
    context = RunContext(test_type='runtime_log', generation=generation, origin='gui_log',
                         software_version=software_version, source_path=str(path))
    return import_lines(
        db, path, source_key=_key(path, 'runtime_log'),
        run_kwargs=dict(run_id=f'log:{path.name}', test_type='runtime_log', origin='gui_log',
                        generation=generation, source_path=str(path),
                        software_version=software_version,
                        notes='Geometriai konfiguráció a naplóban nincs rögzítve'),
        parse=_log_parser(path.name, context, stl_versions or {}), **options)


# --------------------------------------------------------------------------
# Point CSVs (sphere test, log replay, mesh sweep)
# --------------------------------------------------------------------------

def _first(row, *names):
    for name in names:
        if name in row and row[name] not in (None, ''):
            return row[name]
    return None


def _csv_parser(source_name, test_type, context, frame, stl_id, model_version):
    def parse(line: str, state: Dict[str, Any]) -> List[SampleRecord]:
        values = next(csv.reader([line]))
        row = dict(zip(state['columns'], values))
        record = SampleRecord(test_type=test_type, origin=context.origin, seq=state['line'],
                              generation=context.generation, stl_id=stl_id,
                              model_version=model_version,
                              software_version=context.software_version,
                              source_ref=f'{source_name}:{state["line"]}')
        local = (_first(row, 'tip_x_mm', 'local_x_mm'), _first(row, 'tip_y_mm', 'local_y_mm'),
                 _first(row, 'tip_z_mm', 'local_z_mm'))
        plain = (_first(row, 'x_mm'), _first(row, 'y_mm'), _first(row, 'z_mm'))
        if frame == 'machine':
            record.set_number('machine_x', plain[0])
            record.set_number('machine_y', plain[1])
        elif all(v is None for v in local):
            local = plain
        for name, value in zip(('local_x', 'local_y', 'local_z'), local):
            record.set_number(name, value)
        for name, keys in (('normal_x', ('surface_nx',)), ('normal_y', ('surface_ny',)),
                           ('normal_z', ('surface_nz',)),
                           ('machine_x', ('head_x_mm',)), ('machine_y', ('head_y_mm',)),
                           ('machine_z', ('head_z_mm',)),
                           ('z1', ('z1_mm',)), ('z2', ('z2_mm',)), ('z3', ('z3_mm',)),
                           ('tilt_deg', ('requested_tilt_deg', 'tilt_deg')),
                           ('azimuth_deg', ('requested_azimuth_deg', 'azimuth_deg')),
                           ('actual_tilt_deg', ('actual_tilt_deg',)),
                           ('actual_azimuth_deg', ('actual_azimuth_deg',)),
                           ('position_error_mm', ('position_error_mm',)),
                           ('orientation_error_deg', ('orientation_error_deg',)),
                           ('obstacle_distance_mm', ('minimum_distance_mm',))):
            value = _first(row, *keys)
            if value is not None:
                record.set_number(name, value)
        layer = _first(row, 'layer')
        record.layer_id = int(float(layer)) if layer is not None else None
        kinds = [k.strip() for k in (_first(row, 'collision_kinds') or '').replace(';', ',')
                 .split(',') if k.strip()]
        collision = to_bool(_first(row, 'collision'))
        source = _first(row, 'status') or ('COLLISION' if collision else None)
        if collision and source not in ('COLLISION',):
            source = 'COLLISION'
        record.source_status = source
        record.status = normalize_status(source, verified=False)
        record.kinematic_status = (classify_error_text(_first(row, 'error'))
                                   or ('KINEMATIC_OK' if to_bool(_first(row, 'kinematic_ok'))
                                       else None))
        record.collision_status = ('COLLISION' if collision else 'CLEAR' if collision is False
                                   else 'NOT_CHECKED')
        record.collision_kind = join_names(kinds)
        record.obstacle_id = join_names(obstacle_from_kind(k) for k in kinds)
        record.reason = _first(row, 'error', 'logged_error') or (
            'CSV: nincs ellenőrzött geometriai konfiguráció' if record.status == UNKNOWN else None)
        record.extra = {k: row[k] for k in ('index', 'source_log', 'source_line', 'stl_checked',
                                            'stl_tip_collision', 'stl_error')
                        if row.get(k) not in (None, '')}
        if _first(row, 'source_log'):
            record.path_group = f"replay:{row['source_log']}"
        return [record]
    return parse


def import_points_csv(db: LearningDatabase, path, *, test_type: str, frame: str = 'local',
                      generation=None, software_version=None, stl_id=None, model_version=None,
                      **options) -> ImportResult:
    """``frame='machine'`` when ``x_mm``/``y_mm`` are head (machine) coordinates."""
    path = Path(path)
    context = RunContext(test_type=test_type, generation=generation, origin='headless_csv',
                         software_version=software_version)

    def header(line, state):
        state['columns'] = next(csv.reader([line]))

    return import_lines(
        db, path, source_key=_key(path, 'csv'),
        run_kwargs=dict(run_id=f'csv:{path.parent.name}/{path.name}', test_type=test_type,
                        origin='headless_csv', generation=generation, source_path=str(path),
                        stl_id=stl_id, model_version=model_version,
                        software_version=software_version,
                        notes='Geometriai konfiguráció a CSV-ben nincs rögzítve'),
        parse=_csv_parser(path.name, test_type, context, frame, stl_id, model_version),
        header=header, **options)


# --------------------------------------------------------------------------
# TASK-04 bridge JSONL and meshpointLIMITS JSONL
# --------------------------------------------------------------------------

def import_bridge_jsonl(db: LearningDatabase, path, *, test_type=MESHPOINT, config_id=None,
                        generation=None, software_version=None, **options) -> ImportResult:
    """Engine results saved by ``MeshpointLimitsBridge.save_jsonl``.

    Results of the current rules version keep their engine verdict; results of
    another rules version are stored unverified (SAFE → UNKNOWN). Without a
    ``config_id`` they are never reusable by :meth:`lookup_verified`.
    """
    path = Path(path)
    context = RunContext(test_type=test_type, generation=generation,
                         origin='bridge_jsonl', software_version=software_version)

    def header(line, state):
        state['rules_version'] = json.loads(line or '{}').get('rules_version')

    def parse(line, state):
        result = ppe.EvaluationResult.from_dict(json.loads(line))
        record = sample_from_result(result, seq=state['line'], context=context,
                                    config_id=config_id)
        if state.get('rules_version') != ppe.RULES_VERSION:
            record.verified = False
            record.rules_version = state.get('rules_version')
            record.source_status = result.status
            record.status = normalize_status(result.status, verified=False)
        record.source_ref = f'{path.name}:{state["line"]}'
        return [record]

    return import_lines(
        db, path, source_key=_key(path, 'bridge'),
        run_kwargs=dict(run_id=f'bridge:{path.name}', test_type=test_type,
                        origin='bridge_jsonl', generation=generation, source_path=str(path),
                        config_id=config_id, software_version=software_version),
        parse=parse, header=header, **options)


def import_meshpoint_jsonl(db: LearningDatabase, path, *, generation=None,
                           software_version=None, **options) -> ImportResult:
    """meshpointLIMITS ``MeshPointStorage`` file; legacy verdicts, never SAFE."""
    path = Path(path)
    context = RunContext(test_type=MESHPOINT, generation=generation,
                         origin='meshpoint_jsonl', software_version=software_version)

    def header(line, state):
        meta = json.loads(line or '{}')
        state['legacy_config_hash'] = meta.get('config_hash')

    def parse(line, state):
        point = meshpoint_limits.MeshPointData.from_dict(json.loads(line))
        record = meshpoint_sample(point, seq=state['line'], context=context)
        record.extra['file_config_hash'] = state.get('legacy_config_hash')
        record.source_ref = f'{path.name}:{state["line"]}'
        return [record]

    return import_lines(
        db, path, source_key=_key(path, 'meshpoint'),
        run_kwargs=dict(run_id=f'meshpoint:{path.name}', test_type=MESHPOINT,
                        origin='meshpoint_jsonl', generation=generation, source_path=str(path),
                        software_version=software_version),
        parse=parse, header=header, **options)
