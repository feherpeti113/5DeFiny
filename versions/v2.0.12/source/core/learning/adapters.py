"""EVOLVE-01: unified adapters from the existing tests to learning samples.

The adapters only *read* the outputs of the existing test logic:

* cube test   – :func:`ppe.evaluate_calibration_path` (TASK-04 engine)
* sphere test – :func:`ppe.surface_sample_request` + engine
* STL path    – :func:`ppe.evaluate_path_segments` on unmodified slicer output
* mechanical limit cases – synthetic requests at the actuator / workspace /
  surface limits, evaluated by the same engine.

The ``run_*`` helpers call the existing functions unchanged and then store
their results; nothing in the original test logic is modified. Nothing here
starts a large test series by itself: every helper evaluates exactly the
input it is given.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from pathlib import Path
import queue
import threading
from time import perf_counter
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

try:
    from ._machine import ppe, meshpoint_limits
    from .database import LearningDatabase
    from .records import (SampleRecord, join_names, state_json, normalize_status,
                          CUBE, SPHERE, STL_PATH, MECHANICAL_LIMIT, MESHPOINT,
                          PHYSICALLY_VALIDATED, SIMULATION_VERIFIED, PHYSICAL_SAFE,
                          SIMULATION_SAFE, UNVERIFIED as UNVERIFIED_LEVEL)
except ImportError:  # direct module loading in focused tests
    from _machine import ppe, meshpoint_limits
    from database import LearningDatabase
    from records import (SampleRecord, join_names, state_json, normalize_status,
                         CUBE, SPHERE, STL_PATH, MECHANICAL_LIMIT, MESHPOINT,
                         PHYSICALLY_VALIDATED, SIMULATION_VERIFIED, PHYSICAL_SAFE,
                         SIMULATION_SAFE, UNVERIFIED as UNVERIFIED_LEVEL)

ENGINE_ORIGIN = 'engine:' + ppe.RULES_VERSION


@dataclass
class RunContext:
    """What a test run is: stored once in ``runs`` and copied onto samples."""
    test_type: str
    generation: Optional[str] = None
    origin: str = ENGINE_ORIGIN
    stl_id: Optional[str] = None
    model_version: Optional[str] = None
    software_version: Optional[str] = None
    source_path: Optional[str] = None
    parameters: Dict[str, Any] = field(default_factory=dict)
    run_id: Optional[str] = None
    notes: Optional[str] = None


def model_identity(path) -> Tuple[str, str]:
    """(stl_id, model_version) of an STL file: file name + content hash."""
    path = Path(path)
    hasher = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            hasher.update(chunk)
    return path.name, 'sha256:' + hasher.hexdigest()[:16]


def register_evaluator_config(db: LearningDatabase, evaluator, description=None) -> str:
    """Geometry configuration id of a TASK-04 evaluator (machine + obstacles + rules)."""
    machine = evaluator.machine
    return db.register_config(
        machine_fingerprint=ppe.machine_config_fingerprint(machine),
        world_fingerprint=ppe.world_fingerprint(evaluator.world),
        legacy_config_hash=meshpoint_limits.MeshPointStorage.compute_config_hash(machine),
        rules_version=ppe.RULES_VERSION,
        coverage=evaluator._coverage(),
        required=evaluator.required_components,
        description=description)


def _state_of(result) -> Optional[str]:
    if result is None or not result.kinematic_ok or result.motors is None:
        return None
    return state_json(result.motors, result.head_world)


def classify_engine_evidence(record: SampleRecord, result) -> SampleRecord:
    """FIX-01.2: three evidence levels for an engine verdict.

    * physically validated mechanics AND every obstacle component MODELED
      → evidence PHYSICALLY_VALIDATED; an engine SAFE stays SAFE (PHYSICAL_SAFE);
    * otherwise SIMULATION_VERIFIED; an engine SAFE becomes ``status=UNKNOWN``
      and, only if every component is MODELED/APPROXIMATE (none merely
      declared absent, none missing), ``safety_class=SIMULATION_SAFE``;
    * a SAFE that relied on ``declared_absent`` components gets no safety
      class – the declaration is an assumption, not a model.
    """
    coverage = dict(result.geometry_coverage)
    states = set(coverage.values())
    physical = bool(result.mechanical_profile_validated) and states == {ppe.MODELED}
    record.evidence_level = PHYSICALLY_VALIDATED if physical else SIMULATION_VERIFIED
    if result.status == ppe.SAFE:
        if physical:
            record.safety_class = PHYSICAL_SAFE
        elif coverage and states <= {ppe.MODELED, ppe.APPROXIMATE}:
            record.safety_class = SIMULATION_SAFE
            record.reason = 'Szimulációban ütközésmentes (fizikailag nem validált)'
        else:
            declared = sorted(k for k, v in coverage.items() if v == ppe.DECLARED_ABSENT)
            record.reason = ('Szimuláció ütközésmentes, de csak deklarált hiánnyal: '
                             + ', '.join(declared))
    return record


def sample_from_result(result, *, seq: int, context: RunContext, config_id: Optional[str],
                       prev_state: Optional[str] = None,
                       next_state: Optional[str] = None) -> SampleRecord:
    """Learning sample of one TASK-04 :class:`EvaluationResult`."""
    meta = result.meta
    normal = meta.get('surface_normal') or (None, None, None)
    motors = result.motors or (None, None, None)
    head = result.head_world or (None, None, None)
    component = result.collision_component
    obstacle = component.split('/', 1)[1] if component and '/' in component else component
    record = SampleRecord(
        test_type=context.test_type, origin=context.origin, seq=seq,
        status=result.status, source_status=result.status, verified=True,
        generation=context.generation, stl_id=context.stl_id,
        model_version=context.model_version,
        local_x=result.local_xyz[0], local_y=result.local_xyz[1], local_z=result.local_xyz[2],
        normal_x=normal[0], normal_y=normal[1], normal_z=normal[2],
        machine_x=head[0], machine_y=head[1], machine_z=head[2],
        z1=motors[0], z2=motors[1], z3=motors[2],
        tilt_deg=result.requested_tilt_deg, azimuth_deg=result.requested_azimuth_deg,
        actual_tilt_deg=result.actual_tilt_deg, actual_azimuth_deg=result.actual_azimuth_deg,
        position_error_mm=result.position_error_mm,
        orientation_error_deg=result.orientation_error_deg,
        prev_state_json=prev_state, next_state_json=next_state,
        motion_type=meta.get('motion_type'), layer_id=meta.get('layer_id'),
        segment_id=meta.get('segment_id'), island_id=meta.get('island_id'),
        extruding=meta.get('extruding'),
        kinematic_status=result.kinematic_status, collision_status=result.collision_status,
        collision_kind=join_names(result.collision_kinds), obstacle_id=obstacle,
        obstacle_distance_mm=result.minimum_distance_mm,
        missing_geometry=join_names(result.missing_geometry), reason=result.reason,
        config_id=config_id, rules_version=ppe.RULES_VERSION,
        software_version=context.software_version,
        source_ref=f'engine:{result.check_mode}:{meta.get("point_index")}',
        engine_key=result.cache_key,
        extra={'check_mode': result.check_mode, 'sampled_states': result.sampled_states,
               'mechanical_profile_validated': result.mechanical_profile_validated,
               'kinematic_error': result.kinematic_error,
               'from_cache': result.from_cache})
    classify_engine_evidence(record, result)
    return record


def record_results(db: LearningDatabase, results: Sequence, context: RunContext, *,
                   config_id: str, sequential: bool = False, path_group=None,
                   requests: Optional[Sequence] = None,
                   extras: Optional[Sequence[Dict[str, Any]]] = None,
                   batch_size: int = 1000) -> str:
    """Store engine results as one run. Returns the run id.

    Previous/next machine states are stored only where they are known:

    * ``requests`` given: the request's ``previous_state`` (what the engine used);
    * ``sequential`` (one path in order): a result checked as a *motion* came
      from the preceding result's state, and that preceding result's next state
      is this one. Pose-checked results (path start, after a filtered or
      unreachable point) keep an unknown previous state.
    """
    run_id = db.start_run(
        run_id=context.run_id, test_type=context.test_type, origin=context.origin,
        generation=context.generation, source_path=context.source_path,
        stl_id=context.stl_id, model_version=context.model_version, config_id=config_id,
        software_version=context.software_version, rules_version=ppe.RULES_VERSION,
        parameters=context.parameters, notes=context.notes)
    with db.writer(run_id, batch_size=batch_size, path_group=path_group) as writer:
        for seq, result in enumerate(results):
            prev_state = next_state = None
            if requests is not None and requests[seq].previous_state is not None:
                prev = requests[seq].previous_state
                prev_state = state_json(prev.motors, prev.head_world)
            if sequential:
                if seq > 0 and result.check_mode == 'motion':
                    prev_state = prev_state or _state_of(results[seq - 1])
                if seq + 1 < len(results) and results[seq + 1].check_mode == 'motion':
                    next_state = _state_of(results[seq + 1])
            record = sample_from_result(result, seq=seq, context=context,
                                        config_id=config_id, prev_state=prev_state)
            record.next_state_json = next_state
            if extras is not None and extras[seq]:
                record.extra.update(extras[seq])
            writer.add(record)
    db.finish_run(run_id)
    return run_id


# --------------------------------------------------------------------------
# Test adapters (existing logic called unchanged, results stored)
# --------------------------------------------------------------------------

def run_cube_test(db: LearningDatabase, evaluator, path, context: RunContext, *,
                  indices: Optional[Iterable[int]] = None, progress=None):
    """Cube test: ``evaluate_calibration_path`` unchanged, then stored."""
    report = ppe.evaluate_calibration_path(path, evaluator, indices=indices,
                                           progress=progress)
    config_id = register_evaluator_config(db, evaluator)
    run_id = record_results(db, report.results, context, config_id=config_id)
    return run_id, report


def run_sphere_test(db: LearningDatabase, evaluator, surface_points, surface_normals,
                    context: RunContext, *, clearance_mm: float = 0.0):
    """Sphere test samples (surface point + outward normal) through the engine."""
    results = [evaluator.evaluate(ppe.surface_sample_request(p, n, clearance_mm=clearance_mm,
                                                             index=i))
               for i, (p, n) in enumerate(zip(surface_points, surface_normals))]
    config_id = register_evaluator_config(db, evaluator)
    extras = [{'surface_point': [float(v) for v in p], 'clearance_mm': clearance_mm}
              for p in surface_points]
    run_id = record_results(db, results, context, config_id=config_id, extras=extras)
    return run_id, results


def run_stl_path_test(db: LearningDatabase, evaluator, segments, context: RunContext, *,
                      motion_types=None, check_motion=True, progress=None):
    """STL path test on unmodified slicer segments; path-ordered states."""
    report = ppe.evaluate_path_segments(segments, evaluator, motion_types=motion_types,
                                        check_motion=check_motion, progress=progress)
    config_id = register_evaluator_config(db, evaluator)
    group = f'stl:{context.stl_id}:{context.model_version}'
    run_id = record_results(db, report.results, context, config_id=config_id,
                            sequential=True, path_group=group)
    return run_id, report


def mechanical_limit_requests(machine=None) -> List[Tuple[str, Any]]:
    """Deterministic synthetic edge cases (no large series).

    Actuator range is −50…+300 mm; the cases straddle both ends, the XY
    workspace edge, steep tilts and a downward (inaccessible) normal.
    """
    up = (0.0, 0.0, 1.0)
    cases = [
        ('z_min_inside', (0.0, 0.0, -49.5), up),
        ('z_min_outside', (0.0, 0.0, -50.5), up),
        ('z_max_inside', (0.0, 0.0, 299.5), up),
        ('z_max_outside', (0.0, 0.0, 300.5), up),
        ('steep_tilt_edge', (40.0, 40.0, 0.0), ppe.normal_from_angles(45.0, 45.0)),
        ('tilt_actuator_limit', (-50.0, -50.0, 1.0), ppe.normal_from_angles(20.0, 210.0)),
        ('workspace_far', (400.0, 0.0, 0.0), up),
        ('downward_normal', (0.0, 0.0, 10.0), (0.0, 0.0, -1.0)),
    ]
    return [(name, ppe.EvaluationRequest(local, normal, motion_type='PROBE',
                                         source='mechanical_limit', point_index=i))
            for i, (name, local, normal) in enumerate(cases)]


def run_mechanical_limit_test(db: LearningDatabase, evaluator, context: RunContext,
                              cases=None):
    cases = cases if cases is not None else mechanical_limit_requests(evaluator.machine)
    results = [evaluator.evaluate(request) for _, request in cases]
    config_id = register_evaluator_config(db, evaluator)
    extras = [{'case': name} for name, _ in cases]
    run_id = record_results(db, results, context, config_id=config_id, extras=extras)
    return run_id, results


# --------------------------------------------------------------------------
# meshpointLIMITS
# --------------------------------------------------------------------------

class LearningBridge(ppe.MeshpointLimitsBridge):
    """MeshpointLimitsBridge that also streams each *new* verified result
    into the learning database. Lookups/writes of the bridge are unchanged.
    """

    def __init__(self, db: LearningDatabase, context: RunContext, config_id: str,
                 limits=None, batch_size: int = 500):
        super().__init__(limits)
        self.db, self.context, self.config_id = db, context, config_id
        self.run_id = db.start_run(
            run_id=context.run_id, test_type=context.test_type, origin=context.origin,
            generation=context.generation, stl_id=context.stl_id,
            model_version=context.model_version, config_id=config_id,
            software_version=context.software_version, rules_version=ppe.RULES_VERSION,
            parameters=context.parameters)
        self._writer = db.writer(self.run_id, batch_size=batch_size)
        self._seq = db.count('run_id=?', (self.run_id,))

    def record(self, result, machine=None) -> None:
        super().record(result, machine)
        self._writer.add(sample_from_result(
            result, seq=self._seq, context=self.context, config_id=self.config_id))
        self._seq += 1

    def flush(self):
        self._writer.flush()


def meshpoint_sample(point, *, seq: int, context: RunContext,
                     config_id: Optional[str] = None) -> SampleRecord:
    """Legacy ``MeshPointData`` grid record → sample (never verified)."""
    status = normalize_status(point.status, verified=False)
    reason = point.reason
    record = SampleRecord(
        test_type=MESHPOINT, origin=context.origin, seq=seq, status=status,
        source_status=point.status, verified=False, generation=context.generation,
        local_x=point.local_x_mm, local_y=point.local_y_mm, local_z=point.local_z_mm,
        z1=point.motor_z1_mm, z2=point.motor_z2_mm, z3=point.motor_z3_mm,
        tilt_deg=point.tilt_deg, azimuth_deg=point.azimuth_deg,
        obstacle_distance_mm=point.minimum_distance_mm,
        obstacle_id=reason if status == 'COLLISION' else None,
        reason=reason, config_id=config_id, run_utc=point.created_utc or None,
        software_version=context.software_version,
        extra={'legacy_config_hash': point.config_hash, 'inside_plate': point.inside_plate,
               'legacy_valid': point.valid})
    if not point.valid:
        record.invalid_reasons.append('meshpointLIMITS: érvénytelenített rekord')
    return record


def record_meshpoint_grid(db: LearningDatabase, grid, context: RunContext,
                          config_id: Optional[str] = None, batch_size=1000) -> str:
    """Store every record of a ``MeshPointGrid`` (TASK-01/02 legacy store)."""
    run_id = db.start_run(run_id=context.run_id, test_type=MESHPOINT, origin=context.origin,
                          generation=context.generation, source_path=context.source_path,
                          config_id=config_id, software_version=context.software_version)
    with db.writer(run_id, batch_size=batch_size) as writer:
        for seq, point in enumerate(grid.points.values()):
            writer.add(meshpoint_sample(point, seq=seq, context=context, config_id=config_id))
    db.finish_run(run_id)
    return run_id


# --------------------------------------------------------------------------
# FAST-CUBE-01: every sample of the fast NumPy cube sweep
# --------------------------------------------------------------------------

FAST_CUBE_RULES = 'FAST-CUBE-01/1'
FAST_CUBE_ORIGIN = 'fast_cube_sweep:' + FAST_CUBE_RULES
COLLISION_NOT_CHECKED = 'NOT_CHECKED'
FAST_CUBE_OK_REASON = ('Kinematikailag elérhető; ütközésvizsgálat nem történt '
                       '(biztonsági besorolás: UNKNOWN)')
_UNVALIDATED_REASON = 'A fizikai szerelési méretek még nincsenek validálva.'


class FastCubePersistenceError(RuntimeError):
    """The detailed sample store could not keep every sample."""


def fast_cube_config(db: LearningDatabase, machine, description=None) -> str:
    """Geometry configuration of a fast sweep: machine only, no collision world.

    The coverage is empty on purpose: the fast sweep checks no obstacle, so
    the configuration is never ``geometry_complete``.
    """
    return db.register_config(
        machine_fingerprint=ppe.machine_config_fingerprint(machine),
        world_fingerprint='collision-not-checked',
        legacy_config_hash=meshpoint_limits.MeshPointStorage.compute_config_hash(machine),
        rules_version=FAST_CUBE_RULES, coverage={}, required=(),
        description=description or 'Gyors kockakalibráció: csak kinematika, ütközés nélkül')


@dataclass
class FastCubeContext:
    """Run-level values copied onto every fast-cube sample."""
    run_id: str
    config_id: str
    software_version: Optional[str]
    origin: str = FAST_CUBE_ORIGIN
    generation: Optional[str] = None
    stl_id: Optional[str] = None
    model_version: Optional[str] = None
    grid_xs: Any = None     # sorted raster X values of the cube path
    grid_ys: Any = None

    @classmethod
    def for_path(cls, path, **values):
        first = path.segments[0].points if path.segments else ()
        xs = np.unique(np.asarray([p.x for p in first], dtype=float))
        ys = np.unique(np.asarray([p.y for p in first], dtype=float))
        return cls(grid_xs=xs, grid_ys=ys, **values)

    def grid_index(self, positions):
        """(ix, iy) raster indices of local positions (exact path values)."""
        if self.grid_xs is None or not len(self.grid_xs):
            return [None] * len(positions), [None] * len(positions)
        return (np.searchsorted(self.grid_xs, positions[:, 0]).tolist(),
                np.searchsorted(self.grid_ys, positions[:, 1]).tolist())


def _limit_violations(batch, row: int) -> List[Dict[str, Any]]:
    """Every exceeded limit of one sample with the exact computed value."""
    found = []
    lower, upper = batch.actuator_limits
    if batch.actuators is not None:
        for axis, value in enumerate(batch.actuators[row].tolist(), 1):
            if value < lower:
                found.append({'axis': f'Z{axis}', 'value_mm': value, 'limit': 'min',
                              'limit_mm': lower, 'excess_mm': lower - value})
            elif value > upper:
                found.append({'axis': f'Z{axis}', 'value_mm': value, 'limit': 'max',
                              'limit_mm': upper, 'excess_mm': value - upper})
    if batch.head_xyz is not None:
        head = batch.head_xyz[row].tolist()
        for axis, value, (low, high), outside in (
                ('X', head[0], batch.workspace_x, batch.outside_x[row]),
                ('Y', head[1], batch.workspace_y, batch.outside_y[row])):
            if outside:
                below = value < low
                found.append({'axis': axis, 'value_mm': value,
                              'limit': 'min' if below else 'max',
                              'limit_mm': low if below else high,
                              'excess_mm': (low - value) if below else (value - high)})
    return found


def _failure_reason(batch, name: str, violations) -> str:
    if name == 'KINEMATIC_OK':
        return FAST_CUBE_OK_REASON
    if name == 'ACTUATOR_LIMIT':
        lower, upper = batch.actuator_limits
        return '; '.join(f'{v["axis"]}={v["value_mm"]!r} mm kívül esik a '
                         f'{lower}..{upper} mm határon'
                         for v in violations if v['axis'].startswith('Z'))
    if name == 'WORKSPACE_LIMIT':
        return '; '.join(f'A fúvóka {v["axis"]}={v["value_mm"]!r} mm pozíciója '
                         f'munkatéren kívül van ({v["limit"]} {v["limit_mm"]} mm)'
                         for v in violations if v['axis'] in ('X', 'Y'))
    return batch.orientation_error or _UNVALIDATED_REASON


def fast_cube_record(batch, row: int, ctx: FastCubeContext,
                     grid=None) -> SampleRecord:
    """Reference conversion of one sweep sample to a :class:`SampleRecord`.

    The fast sweep checks no collision geometry, so a reachable sample keeps
    ``source_status = KINEMATIC_OK`` and is stored as ``status = UNKNOWN``
    (never SAFE); a limit hit is UNREACHABLE. Nothing is verified.
    """
    name = _STATUS_NAMES[int(batch.status[row])]
    local = batch.positions[row].tolist()
    motors = batch.actuators[row].tolist() if batch.actuators is not None else (None,) * 3
    head = batch.head_xyz[row].tolist() if batch.head_xyz is not None else (None,) * 3
    if grid is None:
        ix, iy = ctx.grid_index(batch.positions[row:row + 1])
        grid = (ix[0], iy[0])
    violations = _limit_violations(batch, row)
    extra = {'point_index': int(batch.point_index[row]), 'orientation_slot': batch.slot,
             'grid_index': [grid[0], grid[1], batch.layer]}
    if violations:
        extra['violations'] = violations
    return SampleRecord(
        test_type=CUBE, origin=ctx.origin, seq=int(batch.sample_index[row]),
        status=normalize_status(name, verified=False), source_status=name,
        verified=False, generation=ctx.generation, stl_id=ctx.stl_id,
        model_version=ctx.model_version,
        local_x=local[0], local_y=local[1], local_z=local[2],
        normal_x=batch.normal[0], normal_y=batch.normal[1], normal_z=batch.normal[2],
        machine_x=head[0], machine_y=head[1], machine_z=head[2],
        z1=motors[0], z2=motors[1], z3=motors[2],
        tilt_deg=batch.requested_tilt_deg, azimuth_deg=batch.requested_azimuth_deg,
        actual_tilt_deg=batch.actual_tilt_deg, actual_azimuth_deg=batch.actual_azimuth_deg,
        motion_type='INFILL', layer_id=batch.layer, segment_id=f'calibration:{batch.layer}',
        extruding=False, kinematic_status=name, collision_status=COLLISION_NOT_CHECKED,
        reason=_failure_reason(batch, name, violations), config_id=ctx.config_id,
        rules_version=FAST_CUBE_RULES, software_version=ctx.software_version,
        source_ref=f'fast_cube:{batch.layer}:{int(batch.point_index[row])}:{batch.slot}',
        extra=extra)


try:
    from ._machine import calibration_sweep as _sweep
except ImportError:  # direct module loading in focused tests
    from _machine import calibration_sweep as _sweep
_STATUS_NAMES = _sweep.STATUS_NAMES

try:
    from .database import SAMPLE_COLUMNS
    from .records import LocalSampleHasher, GRID_SPACING_MM, GRID_ALIGNMENT_MM, \
        PLAUSIBLE_ABS_MM
except ImportError:
    from database import SAMPLE_COLUMNS
    from records import LocalSampleHasher, GRID_SPACING_MM, GRID_ALIGNMENT_MM, \
        PLAUSIBLE_ABS_MM

_COL = {name: index for index, name in enumerate(SAMPLE_COLUMNS)}


def _json_number(value):
    return value if value is None or math.isfinite(value) else None


def _detail_line(ctx, seq, batch, row, name, status, grid, local, motors, head, mesh_grid,
                 violations, reason) -> str:
    """One JSONL line per sample (self-contained; run header holds the rest)."""
    return json.dumps({
        'type': 'sample', 'run_id': ctx.run_id, 'seq': seq, 'layer': batch.layer,
        'point_index': int(batch.point_index[row]), 'orientation_slot': batch.slot,
        'grid_index': [grid[0], grid[1], batch.layer], 'mesh_grid_mm': mesh_grid,
        'local': [_json_number(v) for v in local],
        'tilt_deg': batch.requested_tilt_deg, 'azimuth_deg': batch.requested_azimuth_deg,
        'normal': list(batch.normal),
        'z_mm': [None if v is None else _json_number(v) for v in motors],
        'head_xyz': [None if v is None else _json_number(v) for v in head],
        'actual_tilt_deg': batch.actual_tilt_deg,
        'actual_azimuth_deg': batch.actual_azimuth_deg,
        'kinematic_status': name, 'violations': violations,
        'collision_status': COLLISION_NOT_CHECKED, 'status': status,
        'safety': 'UNKNOWN', 'reason': reason, 'config_id': ctx.config_id,
    }, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _j(value) -> str:
    """JSON text of None / int / finite float / str (template helper)."""
    if value is None:
        return 'null'
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return repr(value)


def fast_cube_rows(db: LearningDatabase, batch, ctx: FastCubeContext):
    """(sample rows, JSONL lines) of one :class:`SweepBatch`.

    Rows are ``SAMPLE_COLUMNS`` tuples equal to
    ``db._row_values(run_id, fast_cube_record(...), None)`` and lines equal
    :func:`_detail_line` (both unit-tested); the common, all-finite case is
    built from per-batch text templates instead of per-row dataclasses and
    ``json.dumps`` calls. Any row with a non-finite or implausible number
    takes the reference path so its ``valid = 0`` reason is the standard one.
    """
    n = len(batch)
    positions = batch.positions
    numbers = [positions]
    if batch.actuators is not None:
        numbers += [batch.actuators, batch.head_xyz]
    plausible = np.ones(n, dtype=bool)
    for array in numbers:
        plausible &= (np.isfinite(array) & (np.abs(array) <= PLAUSIBLE_ABS_MM)).all(axis=1)
    plausible = plausible.tolist()
    ix, iy = ctx.grid_index(positions)
    local_rows = positions.tolist()
    motor_rows = batch.actuators.tolist() if batch.actuators is not None else None
    head_rows = batch.head_xyz.tolist() if batch.head_xyz is not None else None
    statuses = batch.status.tolist()
    seqs = batch.sample_index.tolist()
    points = batch.point_index.tolist()
    block = db.block_mm
    normal = tuple(float(v) for v in batch.normal)
    layer, slot = batch.layer, batch.slot
    hasher = LocalSampleHasher(config_id=ctx.config_id, test_type=CUBE, normal=normal,
                               motion_type='INFILL')

    template = [None] * len(SAMPLE_COLUMNS)
    for column, value in (
            ('run_id', ctx.run_id), ('generation', ctx.generation), ('test_type', CUBE),
            ('stl_id', ctx.stl_id), ('model_version', ctx.model_version),
            ('normal_x', normal[0]), ('normal_y', normal[1]), ('normal_z', normal[2]),
            ('tilt_deg', float(batch.requested_tilt_deg)),
            ('azimuth_deg', float(batch.requested_azimuth_deg)),
            ('actual_tilt_deg', batch.actual_tilt_deg),
            ('actual_azimuth_deg', batch.actual_azimuth_deg),
            ('motion_type', 'INFILL'), ('layer_id', layer),
            ('segment_id', f'calibration:{layer}'), ('extruding', 0),
            ('verified', 0), ('collision_status', COLLISION_NOT_CHECKED),
            ('config_id', ctx.config_id), ('rules_version', FAST_CUBE_RULES),
            ('software_version', ctx.software_version), ('origin', ctx.origin),
            ('valid', 1), ('evidence_level', UNVERIFIED_LEVEL)):
        template[_COL[column]] = value
    c = _COL
    (i_test, i_seq, i_lx, i_ly, i_lz, i_mx, i_my, i_mz, i_ca, i_cb, i_z1, i_z2, i_z3,
     i_status, i_source, i_kin, i_reason, i_gx, i_gy, i_gz, i_al, i_hash, i_bx, i_by,
     i_bz, i_ref, i_extra) = (c[k] for k in (
        'test_id', 'seq', 'local_x', 'local_y', 'local_z', 'machine_x', 'machine_y',
        'machine_z', 'corexy_a', 'corexy_b', 'z1', 'z2', 'z3', 'status', 'source_status',
        'kinematic_status', 'reason', 'grid_x', 'grid_y', 'grid_z', 'grid_aligned',
        'sample_hash', 'block_x', 'block_y', 'block_z', 'source_ref', 'extra_json'))
    run_prefix = f'{ctx.run_id}:'
    ref_prefix = f'fast_cube:{layer}:'
    line_head = '{"type":"sample","run_id":%s,"seq":' % _j(ctx.run_id)
    line_orient = (',"tilt_deg":%s,"azimuth_deg":%s,"normal":[%s]' % (
        _j(float(batch.requested_tilt_deg)), _j(float(batch.requested_azimuth_deg)),
        ','.join(repr(v) for v in normal)))
    line_actual = ',"actual_tilt_deg":%s,"actual_azimuth_deg":%s,"kinematic_status":' % (
        _j(batch.actual_tilt_deg), _j(batch.actual_azimuth_deg))
    line_tail = ',"safety":"UNKNOWN","reason":%%s,"config_id":%s}' % _j(ctx.config_id)
    ok_reason_json = _j(FAST_CUBE_OK_REASON)
    no_motor = 'null,null,null'
    rows, lines = [], []
    for row in range(n):
        seq = seqs[row]
        name = _STATUS_NAMES[statuses[row]]
        grid = (ix[row], iy[row])
        if not plausible[row]:
            record = fast_cube_record(batch, row, ctx, grid)
            values = db._row_values(ctx.run_id, record, None)
            rows.append(values)
            lines.append(_detail_line(
                ctx, seq, batch, row, name, record.status, grid, local_rows[row],
                (record.z1, record.z2, record.z3),
                (record.machine_x, record.machine_y, record.machine_z),
                [values[i_gx], values[i_gy], values[i_gz]],
                record.extra.get('violations', []), record.reason))
            continue
        local = local_rows[row]
        x, y, z = local
        if motor_rows is not None:
            z1, z2, z3 = motor_rows[row]
            mx, my, mz = head_rows[row]
            corexy_a, corexy_b = mx + my, mx - my
            motor_text = f'{z1!r},{z2!r},{z3!r}'
            head_text = f'{mx!r},{my!r},{mz!r}'
        else:
            z1 = z2 = z3 = mx = my = mz = corexy_a = corexy_b = None
            motor_text = head_text = no_motor
        point = points[row]
        if name == 'KINEMATIC_OK':
            status, violations, reason, reason_json = 'UNKNOWN', None, FAST_CUBE_OK_REASON, \
                ok_reason_json
        else:
            status = 'UNREACHABLE'
            violations = _limit_violations(batch, row)
            reason = _failure_reason(batch, name, violations)
            reason_json = _j(reason)
        gx, gy, gz = key = [round(v / GRID_SPACING_MM) * GRID_SPACING_MM for v in local]
        aligned = int(max(abs(gx - x), abs(gy - y), abs(gz - z)) <= GRID_ALIGNMENT_MM)
        grid_text = f'[{_j(grid[0])}, {_j(grid[1])}, {layer}]'
        extra = f'{{"point_index": {point}, "orientation_slot": {slot}, "grid_index": {grid_text}'
        if violations:
            extra += ', "violations": ' + json.dumps(violations, ensure_ascii=False) + '}'
            violations_json = json.dumps(violations, ensure_ascii=False,
                                         separators=(',', ':'), allow_nan=False)
        else:
            extra += '}'
            violations_json = '[]'
        values = template.copy()
        values[i_test] = run_prefix + str(seq)
        values[i_seq] = seq
        values[i_lx], values[i_ly], values[i_lz] = x, y, z
        values[i_mx], values[i_my], values[i_mz] = mx, my, mz
        values[i_ca], values[i_cb] = corexy_a, corexy_b
        values[i_z1], values[i_z2], values[i_z3] = z1, z2, z3
        values[i_status] = status
        values[i_source] = values[i_kin] = name
        values[i_reason] = reason
        values[i_gx], values[i_gy], values[i_gz] = key
        values[i_al] = aligned
        values[i_hash] = hasher(local, (z1, z2, z3, mx, my))
        values[i_bx], values[i_by], values[i_bz] = int(x // block), int(y // block), \
            int(z // block)
        values[i_ref] = f'{ref_prefix}{point}:{slot}'
        values[i_extra] = extra
        rows.append(tuple(values))
        lines.append(''.join((
            line_head, str(seq), f',"layer":{layer},"point_index":{point},'
            f'"orientation_slot":{slot},"grid_index":{grid_text.replace(" ", "")},'
            f'"mesh_grid_mm":[{gx!r},{gy!r},{gz!r}],"local":[{x!r},{y!r},{z!r}]',
            line_orient, f',"z_mm":[{motor_text}],"head_xyz":[{head_text}]', line_actual,
            f'"{name}","violations":{violations_json},"collision_status":"NOT_CHECKED",'
            f'"status":"{status}"', line_tail % reason_json)))
    return rows, lines


class _DatabaseThread(threading.Thread):
    """Owns the recorder's SQLite connection; all DB work runs here.

    Items: ``('rows', rows, processed)`` (buffered, committed every
    ``commit_rows`` samples together with the run bookkeeping) and
    ``('call', fn, box, done)`` (flushes the buffer, then runs ``fn(db)``).
    """

    def __init__(self, recorder, db_path, *, queue_items, commit_rows):
        super().__init__(name='fast-cube-db-writer', daemon=True)
        self.recorder, self.db_path, self.commit_rows = recorder, db_path, int(commit_rows)
        self.queue = queue.Queue(maxsize=int(queue_items))
        self.error = None
        self.ready = threading.Event()
        self.db = None
        self._buffer, self._buffer_processed = [], 0

    def run(self):
        try:
            self.db = LearningDatabase(self.db_path)
            # Bounded page cache (64 MiB) for the large sequential inserts.
            self.db.conn.execute('PRAGMA cache_size = -65536')
        except Exception as exc:  # noqa: BLE001
            self.error = exc
            self.ready.set()
            return
        self.ready.set()
        try:
            while True:
                item = self.queue.get()
                if item is None:
                    self._flush()
                    return
                if item[0] == 'rows':
                    if self.error is not None:
                        continue          # drain after a failure, store nothing more
                    _, rows, processed = item
                    self._buffer.extend(rows)
                    self._buffer_processed = processed
                    if len(self._buffer) >= self.commit_rows:
                        self._flush()
                else:
                    _, fn, box, done = item
                    try:
                        if self.error is None:
                            self._flush()
                        box['value'] = fn(self.db)
                    except Exception as exc:  # noqa: BLE001
                        box['error'] = exc
                    finally:
                        done.set()
        finally:
            try:
                self.db.close()
            except Exception:  # noqa: BLE001
                pass

    def _flush(self):
        if not self._buffer or self.error is not None:
            return
        rec = self.recorder
        rows, self._buffer = self._buffer, []
        started = perf_counter()
        try:
            with rec.lock:
                before = rec.persisted
            inserted = self.db.insert_rows(
                rows, progress=(rec.run_id, self._buffer_processed, before, 'RUNNING'))
            with rec.lock:
                rec.persisted += inserted
                rec.insert_seconds += perf_counter() - started
            if inserted != len(rows):
                raise FastCubePersistenceError(
                    f'{len(rows) - inserted} minta nem került az adatbázisba '
                    '(ütköző mintaazonosító).')
        except Exception as exc:  # noqa: BLE001
            self.error = exc


class FastCubeRecorder:
    """Store every fast-sweep sample in the learning DB and a per-run JSONL log.

    Use it from one thread (the calibration worker). It builds the rows and
    JSONL lines there and hands the rows to a dedicated writer thread with
    its *own* SQLite connection, so building and SQLite work overlap. Memory
    stays bounded: at most ``queue_items`` sweep blocks (≤ 8192 rows each)
    wait in the queue and at most ``commit_rows`` rows wait for a commit.
    Each commit also stores the run's persisted count in the same
    transaction. A run is marked ``COMPLETED`` only if
    planned = processed = stored = logged.
    """

    def __init__(self, db_path, log_dir, *, machine, path, settings=None,
                 software_version=None, generation=None, run_id=None,
                 stl_id='calibration_cube', model_version=None, origin=FAST_CUBE_ORIGIN,
                 commit_rows=16384, queue_items=4):
        self.db_path, self.log_dir = Path(db_path), Path(log_dir)
        self.machine, self.path, self.settings = machine, path, dict(settings or {})
        self.software_version, self.generation = software_version, generation
        self.requested_run_id, self.stl_id = run_id, stl_id
        self.model_version, self.origin = model_version, origin
        self.commit_rows, self.queue_items = commit_rows, queue_items
        self.planned = len(path.targets)
        self.processed = self.persisted = self.logged = 0
        self.lock = threading.Lock()
        self.stream = self.ctx = self._thread = None
        self.run_id = self.config_id = self.log_path = None
        self.block_mm = None
        self.state = None
        self.error = None
        self.build_seconds = self.insert_seconds = 0.0
        self.heartbeat = None   # called while waiting for the writer thread

    def _beat(self):
        if self.heartbeat is not None:
            self.heartbeat()

    # ------------------------------------------------------------------
    def _call(self, fn):
        """Run ``fn(db)`` on the writer thread (after all queued rows)."""
        box, done = {}, threading.Event()
        self._put(('call', fn, box, done))
        while not done.wait(0.2):
            self._beat()
            if not self._thread.is_alive():
                raise FastCubePersistenceError('Az adatbázis-író szál leállt.') \
                    from self._thread.error
        if 'error' in box:
            raise box['error']
        return box.get('value')

    def _put(self, item):
        while True:
            if self._thread.error is not None and item[0] == 'rows':
                raise FastCubePersistenceError(
                    f'Adatbázis-mentési hiba: {self._thread.error}') from self._thread.error
            if not self._thread.is_alive():
                raise FastCubePersistenceError('Az adatbázis-író szál leállt.') \
                    from self._thread.error
            try:
                self.queue.put(item, timeout=0.2)
                return
            except queue.Full:
                self._beat()
                continue

    @property
    def queue(self):
        return self._thread.queue

    def open(self):
        import uuid
        self._thread = _DatabaseThread(self, self.db_path, queue_items=self.queue_items,
                                       commit_rows=self.commit_rows)
        self._thread.start()
        self._thread.ready.wait()
        if self._thread.error is not None:
            raise FastCubePersistenceError(
                f'A tanulási adatbázis nem nyitható meg: {self._thread.error}') \
                from self._thread.error
        # The detail log is numbered like slicer_runtime_NNNN.log (no date);
        # the number is reserved by creating the file exclusively.
        self.log_dir.mkdir(parents=True, exist_ok=True)
        number, stream, log_path = _reserve_numbered_log(self.log_dir)
        run_id = self.requested_run_id or f'fastcube-{number:04d}-{uuid.uuid4().hex[:8]}'
        parameters = {
            'settings': self.settings, 'planned_samples': self.planned,
            'samples_per_point': self.path.samples_per_point,
            'orientations': [list(o) for o in self.path.orientations],
            'actuator_limits': list(self.machine.bed.actuator_limits),
            'workspace_x': list(self.machine.workspace_x),
            'workspace_y': list(self.machine.workspace_y),
            'require_validated_mechanics': bool(self.machine.bed.require_validated_mechanics),
            'sweep_source_sha256': _file_digest(Path(_sweep.__file__)),
            'collision_check': 'NOT_PERFORMED',
        }
        machine, origin = self.machine, self.origin

        def start(db):
            if db.run(run_id) is not None:
                raise FastCubePersistenceError(f'A futásazonosító már létezik: {run_id}')
            config_id = fast_cube_config(db, machine)
            db.start_run(
                run_id=run_id, test_type=CUBE, origin=origin, generation=self.generation,
                stl_id=self.stl_id, model_version=self.model_version, config_id=config_id,
                software_version=self.software_version, rules_version=FAST_CUBE_RULES,
                parameters=parameters,
                notes='Gyors kockakalibráció; ütközésvizsgálat nélkül, SAFE nem adható')
            db.set_run_state(run_id, 'RUNNING', planned=self.planned,
                             detail_log_path=log_path, detail_log_lines=0)
            return config_id, db.config(config_id)['machine_fingerprint'], db.block_mm

        try:
            self.config_id, fingerprint, self.block_mm = self._call(start)
        except Exception:
            stream.close()
            log_path.unlink(missing_ok=True)      # release the reserved number
            self._stop_thread()
            raise
        self.run_id, self.log_path = run_id, log_path
        self.stream = stream
        try:
            self._write_line(json.dumps({
                'type': 'run_header', 'run_id': run_id, 'origin': origin,
                'software_version': self.software_version, 'rules_version': FAST_CUBE_RULES,
                'config_id': self.config_id, 'machine_fingerprint': fingerprint,
                'database': str(self.db_path), 'parameters': parameters,
            }, ensure_ascii=False, default=str))
        except Exception as exc:
            self.fail(exc)       # run stays unfinished, marked FAILED
            raise
        self.ctx = FastCubeContext.for_path(
            self.path, run_id=run_id, config_id=self.config_id,
            software_version=self.software_version, origin=origin,
            generation=self.generation, stl_id=self.stl_id, model_version=self.model_version)
        self.state = 'RUNNING'
        return self

    def _write_line(self, text):
        self.stream.write(text + '\n')
        self.stream.flush()

    # ------------------------------------------------------------------
    def __call__(self, batch):
        """``sample_sink`` of :func:`run_calibration_sweep`."""
        started = perf_counter()
        rows, lines = fast_cube_rows(_RowFactory(self.block_mm), batch, self.ctx)
        self.stream.write('\n'.join(lines) + '\n')
        self.stream.flush()
        self.logged += len(lines)
        self.processed += len(rows)
        self.build_seconds += perf_counter() - started
        self._put(('rows', rows, self.processed))

    # ------------------------------------------------------------------
    def finish(self, result) -> Dict[str, Any]:
        """Close the run; COMPLETED only after the counts are re-checked."""
        try:
            stored = self._call(lambda db: db.count('run_id=?', (self.run_id,)))
            if self._thread.error is not None:
                raise FastCubePersistenceError(
                    f'Adatbázis-mentési hiba: {self._thread.error}') from self._thread.error
        except Exception as exc:  # noqa: BLE001
            return self.fail(exc)
        problems = []
        if not result.get('completed'):
            problems.append('a mérés nem futott végig')
        if result.get('processed_points') != self.processed:
            problems.append(f'feldolgozott {result.get("processed_points")} ≠ '
                            f'mentésre átadott {self.processed}')
        for label, value in (('adatbázis', stored), ('napló', self.logged)):
            if value != self.planned:
                problems.append(f'tervezett {self.planned} ≠ {label} {value}')
        if not problems:
            state = 'COMPLETED'
        elif result.get('cancelled'):
            state = 'CANCELLED'
        else:
            state = 'FAILED'
        self.error = '; '.join(problems) or None
        self._close(state, stored)
        return self.summary()

    def fail(self, exc) -> Dict[str, Any]:
        """Record a failed run; never raises (the DB itself may be broken)."""
        self.error = f'{type(exc).__name__}: {exc}'
        stored = None
        if self._thread is not None and self._thread.is_alive() and self.run_id is not None:
            try:
                stored = self._call(lambda db: db.count('run_id=?', (self.run_id,)))
            except Exception as count_exc:  # noqa: BLE001
                self.error += f' | darabszám nem olvasható: {count_exc}'
        self._close('FAILED', stored)
        return self.summary()

    def _close(self, state, stored):
        self.state = state
        if stored is not None:
            self.persisted = stored
        if self.stream is not None:
            try:
                self._write_line(json.dumps({
                    'type': 'run_footer', 'run_id': self.run_id, 'state': state,
                    'planned_samples': self.planned, 'processed_samples': self.processed,
                    'persisted_samples': self.persisted, 'logged_samples': self.logged,
                    'error': self.error}, ensure_ascii=False))
            except OSError as exc:
                self.error = (self.error or '') + f' | napló: {exc}'
            finally:
                self.stream.close()
                self.stream = None
        if self._thread is not None and self._thread.is_alive() and self.run_id is not None:
            values = dict(processed=self.processed, persisted=self.persisted,
                          detail_log_lines=self.logged, error=self.error)
            try:
                self._call(lambda db: db.set_run_state(self.run_id, state, **values))
            except Exception as exc:  # noqa: BLE001
                self.error = (self.error or '') + f' | futásállapot: {exc}'
        self._stop_thread()

    def _stop_thread(self):
        if self._thread is None:
            return
        while self._thread.is_alive():
            try:
                self._thread.queue.put(None, timeout=0.2)
                break
            except queue.Full:
                continue
        self._thread.join()

    def summary(self) -> Dict[str, Any]:
        return {
            'run_id': self.run_id, 'state': self.state, 'config_id': self.config_id,
            'planned_samples': self.planned, 'processed_samples': self.processed,
            'persisted_samples': self.persisted, 'logged_samples': self.logged,
            'detail_log': None if self.log_path is None else str(self.log_path),
            'database': str(self.db_path), 'error': self.error,
            'build_seconds': round(self.build_seconds, 3),
            'insert_seconds': round(self.insert_seconds, 3),
        }


class _RowFactory:
    """The parts of :class:`LearningDatabase` that row building needs, without
    touching its connection (which belongs to the writer thread)."""

    def __init__(self, block_mm):
        self.block_mm = float(block_mm)

    _row_values = LearningDatabase._row_values


LOG_PREFIX = 'fastcube'


def _reserve_numbered_log(directory: Path):
    """(number, open stream, path) of the next ``fastcube_NNNN.jsonl``."""
    numbers = []
    for candidate in directory.glob(f'{LOG_PREFIX}_*.jsonl'):
        suffix = candidate.stem[len(LOG_PREFIX) + 1:]
        if suffix.isdigit():
            numbers.append(int(suffix))
    number = max(numbers, default=0) + 1
    while True:
        path = directory / f'{LOG_PREFIX}_{number:04d}.jsonl'
        try:
            return number, path.open('x', encoding='utf-8'), path
        except FileExistsError:
            number += 1


def _file_digest(path: Path) -> Optional[str]:
    try:
        return 'sha256:' + hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def read_fast_cube_log(path) -> Iterable[Dict[str, Any]]:
    """Stream the sample lines of a FAST-CUBE-01 JSONL log."""
    with Path(path).open(encoding='utf-8') as stream:
        for line in stream:
            item = json.loads(line)
            if item.get('type') == 'sample':
                yield item
