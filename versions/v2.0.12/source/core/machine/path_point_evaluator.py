"""Shared path-point evaluator for the cube test, the sphere test and STL paths.

TASK-04: every caller (calibration cube, sphere surface samples, sliced STL
segments) asks the same question - "can the machine reach this plate-local
point with this surface normal, and is the resulting pose or motion free of
collisions?" - through one engine:

* kinematics:  ``MachineSimulator.apply_local_target`` (the solver used by the
  GUI follower and the headless sphere script),
* collisions:  ``CollisionWorld.check_pose`` / ``check_motion``.

Evaluation never touches the caller's simulator: every request is solved on a
deep copy of the machine and checked with a private ``CollisionWorld`` copy.

Status policy (no false SAFE):

* ``UNREACHABLE`` - the kinematic solver rejected the target (Z1/Z2/Z3 outside
  -50..+300 mm, XY workspace, impossible orientation, downward surface normal)
  or an interpolated motion sample is kinematically invalid.
* ``COLLISION``   - a modeled component collides. This is definitive even when
  other geometry is missing.
* ``UNKNOWN``     - invalid input, numerical/computation error, target mismatch,
  no collision geometry, or no collision found while a required component's
  geometry is missing (e.g. unmeasured machine frame, gantry).
* ``SAFE``        - reachable, no collision, and every required component is
  modeled.
"""
from __future__ import annotations

from collections import Counter
import copy
from dataclasses import dataclass, field, fields, replace
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

try:
    from .meshpoint_limits import MeshPointData, MeshPointStatus, MeshPointStorage
except ImportError:  # direct module loading in focused tests
    from meshpoint_limits import MeshPointData, MeshPointStatus, MeshPointStorage


RULES_VERSION = 'TASK-04/1'

SAFE = 'SAFE'
COLLISION = 'COLLISION'
UNREACHABLE = 'UNREACHABLE'
UNKNOWN = 'UNKNOWN'
STATUSES = (SAFE, COLLISION, UNREACHABLE, UNKNOWN)

# Same acceptance thresholds as the GUI STL follower (main_window.solve()).
POSITION_TOLERANCE_MM = 1e-6
ORIENTATION_TOLERANCE_DEG = 1e-5

# Kinematic classification (names shared with calibration_sweep.py).
KINEMATIC_OK = 'KINEMATIC_OK'
ACTUATOR_LIMIT = 'ACTUATOR_LIMIT'
WORKSPACE_LIMIT = 'WORKSPACE_LIMIT'
KINEMATIC_UNREACHABLE = 'UNREACHABLE'
SURFACE_INACCESSIBLE = 'SURFACE_INACCESSIBLE'
TARGET_MISMATCH = 'TARGET_MISMATCH'
INVALID_INPUT = 'INVALID_INPUT'
COMPUTATION_ERROR = 'COMPUTATION_ERROR'

# Collision classification.
CLEAR = 'CLEAR'
COLLIDED = 'COLLISION'
NOT_CHECKED = 'NOT_CHECKED'
CHECK_ERROR = 'ERROR'

# Geometry coverage.
MODELED = 'MODELED'
APPROXIMATE = 'APPROXIMATE'
DECLARED_ABSENT = 'DECLARED_ABSENT'
MISSING = 'MISSING'
GEOMETRY_COMPONENTS = ('head', 'build_plate', 'deposited_material',
                       'machine_structure', 'gantry')

_KEY_DECIMALS = 6

# TASK-SOURCE-FIX-01 (EVAL-CACHE-01): the authoritative cache key is built from the exact
# float64 bits of every numeric request field that affects the result (``float.hex``, so
# -0.0 and 0.0 stay distinct), the exact ordered material moves the check actually sees,
# and the complete context (rules, geometry, coverage, required components, machine).
# Keys of the former 1e-6 mm quantised namespace (TASK-04/1, 20 hex) are a different
# namespace: they are never produced, never matched and their bridge files are not loaded.
CACHE_KEY_VERSION = 'EVAL_CACHE_KEY_EXACT_F64_V2'


def _rounded(values, decimals=_KEY_DECIMALS):
    """Legacy 1e-6 quantiser (TASK-04/1 keys). Not used for cache identity any more."""
    return tuple(float(round(float(value), decimals)) + 0.0 for value in values)


def _f64(values) -> Tuple[str, ...]:
    """Exact, process-independent float64 identity (same conversion as the evaluation)."""
    return tuple(float(value).hex() for value in values)


def _finite(values, size) -> bool:
    try:
        array = np.asarray(values, dtype=float)
    except (TypeError, ValueError):
        return False
    return array.shape == (size,) and bool(np.isfinite(array).all())


def _digest(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True,
                                     default=str).encode()).hexdigest()[:20]


def normal_from_angles(tilt_deg: float, azimuth_deg: float) -> Tuple[float, float, float]:
    tilt, azimuth = math.radians(tilt_deg), math.radians(azimuth_deg)
    return (math.sin(tilt) * math.cos(azimuth),
            math.sin(tilt) * math.sin(azimuth), math.cos(tilt))


def angles_from_normal(normal) -> Tuple[float, float]:
    """Tilt/azimuth of a unit normal (same convention as TriPointBed)."""
    n = np.asarray(normal, dtype=float)
    n = n / np.linalg.norm(n)
    tilt = math.degrees(math.atan2(math.hypot(n[0], n[1]), n[2]))
    azimuth = 0.0 if tilt <= 1e-9 else math.degrees(math.atan2(n[1], n[0])) % 360.0
    return tilt, azimuth


# --------------------------------------------------------------------------
# Input data
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class MachineState:
    """Actuator values and head position of one machine pose."""
    motors: Tuple[float, float, float]
    head_world: Tuple[float, float, float]

    @classmethod
    def from_machine(cls, machine) -> 'MachineState':
        return cls(tuple(float(v) for v in machine.bed.motors),
                   tuple(float(v) for v in machine.nozzle_position()))


@dataclass(frozen=True)
class EvaluationRequest:
    """One path point to evaluate. Coordinates are build-plate local."""
    local_xyz: Tuple[float, float, float]
    normal: Tuple[float, float, float]
    previous_state: Optional[MachineState] = None
    motion_type: str = 'UNKNOWN'
    layer_id: Optional[int] = None
    segment_id: Any = None
    island_id: Any = None
    extruding: bool = False
    source: str = 'manual'
    nozzle_z: float = 0.0
    point_index: Optional[int] = None

    def metadata(self) -> Dict[str, Any]:
        return {
            'source': self.source, 'layer_id': self.layer_id,
            'segment_id': self.segment_id, 'island_id': self.island_id,
            'motion_type': self.motion_type, 'extruding': bool(self.extruding),
            'point_index': self.point_index,
            'surface_normal': tuple(float(v) for v in self.normal),
        }


class MaterialState:
    """Already deposited material as finite plate-local moves.

    Moves are stored as (start, end) pairs, exactly the cells that
    ``CollisionWorld`` indexes for deposited segments.
    """

    def __init__(self, moves: Iterable = ()):
        self._moves: List[np.ndarray] = []
        self._array: Optional[np.ndarray] = None
        for move in moves:
            self.add_move(*move)

    def __len__(self):
        return len(self._moves)

    def copy(self) -> 'MaterialState':
        clone = MaterialState()
        clone._moves = list(self._moves)
        return clone

    def add_move(self, start, end) -> None:
        move = np.array([start, end], dtype=float).reshape(2, 3)
        if not np.isfinite(move).all():
            raise ValueError('A lerakott anyag koordinátái legyenek végesek.')
        self._moves.append(move)
        self._array = None

    def add_segment(self, segment) -> None:
        """Add every finite move of an extruding PathSegment."""
        if not bool(getattr(segment, 'extruding', True)):
            return
        points = tuple(getattr(segment, 'points', segment))
        for first, second in zip(points, points[1:]):
            self.add_move(_xyz(first), _xyz(second))

    @property
    def array(self) -> np.ndarray:
        if self._array is None:
            self._array = (np.stack(self._moves) if self._moves
                           else np.zeros((0, 2, 3), dtype=float))
        return self._array

    def indices_near(self, local_point, radius: float) -> np.ndarray:
        """Indices of moves whose segment lies within ``radius`` of a point."""
        moves = self.array
        if not len(moves):
            return np.zeros(0, dtype=int)
        p = np.asarray(local_point, dtype=float)
        a, b = moves[:, 0], moves[:, 1]
        ab = b - a
        denom = np.einsum('ij,ij->i', ab, ab)
        t = np.where(denom > 0, np.einsum('ij,ij->i', p - a, ab) / np.where(denom > 0, denom, 1.0), 0.0)
        closest = a + np.clip(t, 0.0, 1.0)[:, None] * ab
        distance = np.linalg.norm(closest - p, axis=1)
        return np.flatnonzero(distance <= radius)

    def digest(self, indices: Optional[np.ndarray] = None) -> str:
        """Legacy quantised, order-free digest (TASK-04/1). Not used for cache identity."""
        moves = self.array if indices is None else self.array[indices]
        if not len(moves):
            return 'none'
        rounded = np.round(moves, _KEY_DECIMALS) + 0.0
        rows = sorted(row.tobytes() for row in rounded.reshape(len(rounded), 6))
        return hashlib.sha256(b''.join(rows)).hexdigest()[:20]

    def exact_digest(self, indices: Optional[np.ndarray] = None) -> str:
        """TASK-SOURCE-FIX-01: exact float64 bytes of the selected moves, in the order they
        are passed to the collision check (count-prefixed; sign of zero preserved)."""
        moves = self.array if indices is None else self.array[indices]
        if not len(moves):
            return 'none'
        data = np.ascontiguousarray(moves, dtype='<f8')
        return hashlib.sha256(len(data).to_bytes(8, 'little') + data.tobytes()).hexdigest()

    def as_segments(self, indices: Optional[np.ndarray] = None) -> list:
        moves = self.array if indices is None else self.array[indices]
        return [(move[0], move[1]) for move in moves]


def _xyz(point):
    if hasattr(point, 'x'):
        return (float(point.x), float(point.y), float(point.z))
    return tuple(float(v) for v in point)


# --------------------------------------------------------------------------
# Geometry coverage and fingerprints
# --------------------------------------------------------------------------

def geometry_coverage(world, declared_absent: Iterable[str] = ()) -> Dict[str, str]:
    """Which obstacle components the collision model actually contains.

    ``declared_absent`` lets a caller state, from measurement, that a
    component does not exist in the workspace. Anything not modeled and not
    declared absent is ``MISSING`` and blocks a SAFE verdict.
    """
    declared = set(declared_absent)
    coverage = {name: MISSING for name in GEOMETRY_COMPONENTS}
    if world is not None:
        coverage['head'] = APPROXIMATE          # AABB heater/cover/nozzle
        coverage['build_plate'] = APPROXIMATE   # AABB of the plate corners
        coverage['deposited_material'] = MODELED
        bounds = getattr(world, 'machine_structure_bounds', None)
        if bounds is not None:
            has_boxes = not (isinstance(bounds, (tuple, list)) and len(bounds) == 0)
            coverage['machine_structure'] = MODELED if has_boxes else DECLARED_ABSENT
        # CollisionWorld has no gantry body at all.
        # TASK-02.1: a component registry reports what it really models
        # (worst part per name). Explicit structure boxes are kept when the
        # registry has no structure geometry.
        provider = getattr(world, 'component_geometry', None)
        if provider is not None:
            for name, status in provider.evolve_coverage().items():
                if name not in coverage:
                    continue
                if name == 'machine_structure' and status == MISSING and bounds is not None:
                    continue
                coverage[name] = status
    for name in declared:
        if name in coverage and coverage[name] == MISSING:
            coverage[name] = DECLARED_ABSENT
    return coverage


def machine_config_fingerprint(machine) -> str:
    """Hash every machine parameter that influences kinematics or limits."""
    bed = machine.bed
    geometry = bed.mechanical_geometry
    payload = {
        'legacy_hash': MeshPointStorage.compute_config_hash(machine),
        'points': np.round(np.asarray(bed.points, dtype=float), 9).tolist(),
        'actuator_limits': list(bed.actuator_limits),
        'platform': [bed.platform_width, bed.platform_depth, bed.motor_radius],
        'require_validated': bool(bed.require_validated_mechanics),
        'rail_angles': list(geometry.rail_angles_deg),
        'attachment_radii': list(geometry.platform_attachment_radii_mm),
        'validated': bool(geometry.validated),
        'workspace': [list(machine.workspace_x), list(machine.workspace_y)],
    }
    plate_offset = float(getattr(bed, 'plate_top_above_joints_mm', 0.0))
    if plate_offset:  # TASK-02.3; absent when 0 to keep existing fingerprints
        payload['plate_top_above_joints_mm'] = plate_offset
    beam = getattr(machine, 'beam', None)
    if beam is not None:  # TASK-02.6.1; absent without a beam model
        payload['beam'] = [beam.axis, float(beam.length_mm), float(beam.center_mm),
                           float(beam.head_offset_mm)]
    return _digest(payload)


def world_fingerprint(world) -> str:
    if world is None:
        return 'no-world'
    payload = {}
    for item in fields(world):
        if item.name.startswith('_'):
            continue
        value = getattr(world, item.name)
        if item.name == 'check_nozzle_plate_penetration' and not value:
            continue  # Preserve fingerprints for the existing policy.
        if item.name == 'component_geometry':
            # TASK-02.1: absent provider keeps the pre-registry fingerprint.
            if value is not None:
                payload[item.name] = value.fingerprint()
            continue
        if hasattr(value, 'minimum'):
            value = [value.minimum.tolist(), value.maximum.tolist()]
        elif isinstance(value, (tuple, list)):
            value = [[v.minimum.tolist(), v.maximum.tolist()] if hasattr(v, 'minimum')
                     else (np.asarray(v).tolist() if not isinstance(v, (int, float)) else v)
                     for v in value]
        payload[item.name] = value
    return _digest(payload)


def material_influence_radius(world) -> float:
    """Upper bound of the plate-local distance at which deposited material
    can affect ``check_pose`` for a head placed on the target point.

    Covers the head boxes, the material cell padding and the spatial-hash
    query slack, so a pose checked with only the material inside this radius
    produces exactly the same report as with all material.
    """
    if world is None:
        return 0.0
    reach = 0.0
    for offset, size in ((world.heater_block_offset_z, world.heater_block_size),
                         (world.head_cover_offset_z, world.head_cover_size),
                         (world.nozzle_offset_z, world.nozzle_size)):
        corner = np.array([0.0, 0.0, abs(float(offset))]) + np.asarray(size, float) / 2.0
        reach = max(reach, float(np.linalg.norm(corner)))
    pad = float(np.linalg.norm([world.deposited_radius_mm, world.deposited_radius_mm,
                                world.deposited_height_mm / 2.0]))
    slack = 2.0 * math.sqrt(3.0) * float(world.spatial_cell_mm)
    return reach + pad + slack + 1.0


# --------------------------------------------------------------------------
# Result
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class EvaluationResult:
    status: str
    reason: str
    kinematic_ok: bool
    kinematic_status: str
    kinematic_error: Optional[str]
    motors: Optional[Tuple[float, float, float]]
    head_world: Optional[Tuple[float, float, float]]
    requested_tilt_deg: Optional[float]
    requested_azimuth_deg: Optional[float]
    actual_tilt_deg: Optional[float]
    actual_azimuth_deg: Optional[float]
    position_error_mm: Optional[float]
    orientation_error_deg: Optional[float]
    collision_status: str
    collision_kinds: Tuple[str, ...]
    collision_component: Optional[str]
    minimum_distance_mm: Optional[float]
    missing_geometry: Tuple[str, ...]
    geometry_coverage: Tuple[Tuple[str, str], ...]
    mechanical_profile_validated: bool
    check_mode: str
    sampled_states: int
    cache_key: str
    config_fingerprint: str
    local_xyz: Tuple[float, float, float]
    metadata: Tuple[Tuple[str, Any], ...] = ()
    from_cache: bool = False

    @property
    def meta(self) -> Dict[str, Any]:
        return dict(self.metadata)

    def comparable(self) -> Dict[str, Any]:
        """Every field except cache provenance, for determinism checks."""
        data = self.to_dict()
        data.pop('from_cache')
        return data

    def to_dict(self) -> Dict[str, Any]:
        data = {item.name: getattr(self, item.name) for item in fields(self)}
        data['metadata'] = dict(self.metadata)
        data['geometry_coverage'] = dict(self.geometry_coverage)
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'EvaluationResult':
        values = dict(data)
        for name in ('motors', 'head_world', 'local_xyz'):
            if values.get(name) is not None:
                values[name] = tuple(values[name])
        values['collision_kinds'] = tuple(values.get('collision_kinds') or ())
        values['missing_geometry'] = tuple(values.get('missing_geometry') or ())
        values['geometry_coverage'] = tuple(sorted(dict(values.get('geometry_coverage') or {}).items()))
        meta = dict(values.get('metadata') or {})
        if meta.get('surface_normal') is not None:
            meta['surface_normal'] = tuple(meta['surface_normal'])
        values['metadata'] = tuple(sorted(meta.items()))
        return cls(**values)


# --------------------------------------------------------------------------
# meshpointLIMITS connection
# --------------------------------------------------------------------------

class MeshpointLimitsBridge:
    """Query and verified write of shared-engine results.

    * The verified store is keyed by the full evaluation key (location,
      orientation, relevant machine state, obstacle geometry, configuration).
      Only results produced by :class:`PathPointEvaluator` are stored.
    * When a ``MeshPointLimits`` instance is attached, grid-aligned results are
      also written to its 1 mm grid as ``MeshPointData`` records. Legacy grid
      records (``MeshPointLimits.evaluate_point``) are never reused as SAFE:
      they lack orientation, material and motion context.
    """

    GRID_ALIGNMENT_MM = 1e-6

    def __init__(self, limits=None):
        self.limits = limits
        self.results: Dict[str, EvaluationResult] = {}
        self.hits = 0
        self.writes = 0

    def lookup(self, key: str) -> Optional[EvaluationResult]:
        result = self.results.get(key)
        if result is not None:
            self.hits += 1
            return replace(result, from_cache=True)
        return None

    def record(self, result: EvaluationResult, machine=None) -> None:
        self.results[result.cache_key] = replace(result, from_cache=False)
        self.writes += 1
        if self.limits is None:
            return
        grid = self.limits.grid
        storage = self.limits.storage
        if machine is not None:
            storage.check_config_changed(MeshPointStorage.compute_config_hash(machine))
        x, y, z = result.local_xyz
        key = grid._grid_key(x, y, z)
        if max(abs(a - b) for a, b in zip(key, (x, y, z))) > self.GRID_ALIGNMENT_MM:
            return  # off-grid points stay in the verified store only
        base = grid.get_or_create_point(np.array(key))
        motors = result.motors or (None, None, None)
        grid.points[key] = replace(
            base, status=MeshPointStatus(result.status).value,
            reason=result.reason, minimum_distance_mm=result.minimum_distance_mm,
            tilt_deg=result.requested_tilt_deg, azimuth_deg=result.requested_azimuth_deg,
            motor_z1_mm=motors[0], motor_z2_mm=motors[1], motor_z3_mm=motors[2],
            config_hash=storage.machine_config_hash, valid=True)

    def query_point(self, local_xyz) -> Optional[MeshPointData]:
        """Return the grid record (if any) for a local point."""
        if self.limits is None:
            return None
        key = self.limits.grid._grid_key(*np.asarray(local_xyz, dtype=float)[:3])
        return self.limits.grid.points.get(key)

    def results_at(self, local_xyz, tolerance_mm: float = 1e-6) -> List[EvaluationResult]:
        p = np.asarray(local_xyz, dtype=float)
        return [r for r in self.results.values()
                if np.linalg.norm(np.asarray(r.local_xyz) - p) <= tolerance_mm]

    def invalidate_material_change(self, moves, radius_mm: float) -> int:
        """Drop results affected by new/removed material moves.

        A result is affected when its point lies within ``radius_mm`` of a
        changed move, or when it is a motion check (which used all material).
        Affected grid records become ``UNKNOWN`` / ``valid=False``.
        """
        changed = MaterialState(moves)
        dropped = 0
        for key, result in list(self.results.items()):
            if (result.check_mode == 'motion'
                    or len(changed.indices_near(result.local_xyz, radius_mm))):
                del self.results[key]
                dropped += 1
        if self.limits is not None:
            grid = self.limits.grid
            for key, point in list(grid.points.items()):
                if len(changed.indices_near(key, radius_mm)):
                    grid.points[key] = replace(
                        point, status=MeshPointStatus.UNKNOWN.value,
                        reason='lerakott anyag megváltozott', valid=False)
        return dropped

    def save_jsonl(self, path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('w', encoding='utf-8') as stream:
            stream.write(json.dumps({'rules_version': RULES_VERSION,
                                     'cache_key_version': CACHE_KEY_VERSION,
                                     'count': len(self.results)}) + '\n')
            for result in self.results.values():
                stream.write(json.dumps(result.to_dict(), ensure_ascii=False,
                                        default=str) + '\n')
        return path

    def load_jsonl(self, path) -> int:
        with Path(path).open('r', encoding='utf-8') as stream:
            header = json.loads(stream.readline() or '{}')
            if header.get('rules_version') != RULES_VERSION:
                return 0  # different rules: nothing is reusable
            if header.get('cache_key_version') != CACHE_KEY_VERSION:
                # TASK-SOURCE-FIX-01: files of the quantised TASK-04/1 key namespace (no
                # cache_key_version) are never reused for authoritative lookups.
                return 0
            loaded = 0
            for line in stream:
                if line.strip():
                    result = EvaluationResult.from_dict(json.loads(line))
                    self.results[result.cache_key] = result
                    loaded += 1
        return loaded


# --------------------------------------------------------------------------
# Evaluator
# --------------------------------------------------------------------------

def _request_is_finite(request: EvaluationRequest) -> bool:
    """Every numeric field that enters the evaluation is a finite float64 of the right
    shape (TASK-SOURCE-FIX-01); the normal must also be nonzero."""
    if not (_finite(request.local_xyz, 3) and _finite(request.normal, 3)
            and np.any(np.asarray(request.normal, dtype=float))
            and _finite((request.nozzle_z,), 1)):
        return False
    prev = request.previous_state
    return prev is None or (_finite(prev.motors, 3) and _finite(prev.head_world, 3))


def _cached_matches(cached: EvaluationResult, key: str, request: EvaluationRequest) -> bool:
    """Defensive identity check of a stored result (hash collision or edited store):
    same key, same exact local point bits and same check mode as the request."""
    mode = 'motion' if request.previous_state is not None else 'pose'
    return (cached.cache_key == key and cached.check_mode == mode
            and _f64(cached.local_xyz) == _f64(request.local_xyz))


def _classify_kinematic_error(message: str) -> str:
    if 'Z1' in message or 'Z2' in message or 'Z3' in message or 'aktuátor' in message:
        return ACTUATOR_LIMIT
    if 'munkatéren' in message:
        return WORKSPACE_LIMIT
    return KINEMATIC_UNREACHABLE


class PathPointEvaluator:
    """Stateless (w.r.t. the machine) evaluation of path points."""

    def __init__(self, machine, world, *, bridge: Optional[MeshpointLimitsBridge] = None,
                 required_components: Sequence[str] = GEOMETRY_COMPONENTS,
                 declared_absent: Iterable[str] = (),
                 use_cache: bool = True):
        self.machine = machine
        self.world = world
        self.bridge = bridge if bridge is not None else MeshpointLimitsBridge()
        self.required_components = tuple(required_components)
        self.declared_absent = tuple(sorted(set(declared_absent)))
        self.use_cache = use_cache
        self.computed = 0

    # -- key -----------------------------------------------------------------
    def _coverage(self) -> Dict[str, str]:
        return geometry_coverage(self.world, self.declared_absent)

    def material_radius(self) -> float:
        return material_influence_radius(self.world)

    def _motion_material_indices(self, scratch, previous: MachineState,
                                 material: MaterialState) -> Optional[np.ndarray]:
        """Material that ``check_motion`` can see for this move.

        Replays the motion sampling of ``CollisionWorld.check_motion`` (same
        step formula) and collects material within the influence radius of
        every sampled head position in plate-local coordinates, plus the
        largest gap between samples as margin. Any superset of the queried
        cells yields an identical report. Returns ``None`` (= use all
        material) when a sample cannot be solved.
        """
        if not len(material):
            return np.zeros(0, dtype=int)
        bed = scratch.bed
        start_m = np.asarray(previous.motors, dtype=float)
        end_m = bed.motors.copy()
        start_h = np.asarray(previous.head_world, dtype=float)
        end_h = scratch.nozzle_position()
        try:
            start_state = bed.forward_kinematics(start_m)
            end_state = bed.forward_kinematics(end_m)
            rotation = abs((end_state.rotation_deg - start_state.rotation_deg + 180.0) % 360.0 - 180.0)
            yaw = abs((end_state.yaw_deg - start_state.yaw_deg + 180.0) % 360.0 - 180.0)
            distance_step, angle_step = 2.0, 1.0  # check_motion defaults
            steps = max(1,
                        int(math.ceil(np.linalg.norm(end_m - start_m) / distance_step)),
                        int(math.ceil(abs(end_state.tilt_deg - start_state.tilt_deg) / angle_step)),
                        int(math.ceil(max(rotation, yaw) / angle_step)),
                        int(math.ceil(np.linalg.norm(end_h - start_h) / distance_step)))
            samples = []
            for index in range(steps + 1):
                ratio = index / steps
                motors = bed._snap_actuator_roundoff((1 - ratio) * start_m + ratio * end_m)
                head = start_h + (end_h - start_h) * ratio
                samples.append(bed.build_plate_transform(motors=motors).world_to_local(head))
        except (ValueError, FloatingPointError):
            return None
        samples = np.asarray(samples)
        gap = float(np.max(np.linalg.norm(np.diff(samples, axis=0), axis=1))) if len(samples) > 1 else 0.0
        radius = self.material_radius() + gap
        selected = set()
        for point in samples:
            selected.update(material.indices_near(point, radius).tolist())
        return np.array(sorted(selected), dtype=int)

    def cache_key(self, request: EvaluationRequest,
                  material: Optional[MaterialState] = None,
                  motion_indices: Optional[np.ndarray] = None) -> Tuple[str, Dict[str, Any]]:
        """Authoritative cache identity (``CACHE_KEY_VERSION``, TASK-SOURCE-FIX-01).

        Exact float64 bits (``float.hex``) of the local point, of the unit normal computed
        exactly as the evaluation computes it (``n / ‖n‖``: the result depends on the normal
        only through it; raw-normal metadata is refreshed on a hit), of ``nozzle_z`` and of
        the previous motors / head position; the exact ordered material moves that the
        check receives; rules, world geometry, coverage, required components and machine
        configuration. Full SHA-256 of canonical JSON (no process-dependent hashing).
        Non-finite or malformed requests have no key (``ValueError``).
        """
        material = material if material is not None else MaterialState()
        if not _request_is_finite(request):
            raise ValueError('Nem véges vagy hibás alakú kérés: nincs gyorsítótár-kulcs.')
        motion = request.previous_state is not None
        if motion:
            material_digest = ('all:' + material.exact_digest() if motion_indices is None
                               else 'swept:' + material.exact_digest(motion_indices))
        else:
            near = material.indices_near(request.local_xyz, self.material_radius())
            material_digest = 'near:' + material.exact_digest(near)
        normal = np.asarray(request.normal, dtype=float)
        unit = normal / np.linalg.norm(normal)
        prev = request.previous_state
        parts = {
            'key_version': CACHE_KEY_VERSION,
            'rules': RULES_VERSION,
            'location': _f64(request.local_xyz),
            'orientation': _f64(unit),
            'nozzle_z': _f64((request.nozzle_z,)),
            'previous_state': None if prev is None else
                (_f64(prev.motors), _f64(prev.head_world)),
            'material': material_digest,
            'geometry': world_fingerprint(self.world),
            'coverage': sorted(self._coverage().items()),
            'required': list(self.required_components),
            'config': machine_config_fingerprint(self.machine),
        }
        canonical = json.dumps(parts, sort_keys=True, separators=(',', ':'),
                               ensure_ascii=True, allow_nan=False)
        return hashlib.sha256(canonical.encode('ascii')).hexdigest(), parts

    # -- evaluation ------------------------------------------------------------
    def evaluate(self, request: EvaluationRequest,
                 material: Optional[MaterialState] = None) -> EvaluationResult:
        material = material if material is not None else MaterialState()
        coverage = self._coverage()
        base, scratch = self._solve_kinematics(request, coverage)
        if scratch is None and base['kinematic_status'] == INVALID_INPUT:
            # TASK-SOURCE-FIX-01: invalid input builds no key and never reads or writes the
            # cache (it used to be cached under a key built from NaN/Inf values).
            base.update(config_fingerprint=machine_config_fingerprint(self.machine))
            self.computed += 1
            return EvaluationResult(**base)
        motion_indices = None
        if (scratch is not None and request.previous_state is not None
                and self.world is not None):
            motion_indices = self._motion_material_indices(
                scratch, request.previous_state, material)
        key, parts = self.cache_key(request, material, motion_indices)
        if self.use_cache:
            cached = self.bridge.lookup(key)
            if cached is not None and _cached_matches(cached, key, request):
                return replace(cached, metadata=tuple(sorted(request.metadata().items())))
        base.update(cache_key=key, config_fingerprint=parts['config'])
        if scratch is None:
            result = EvaluationResult(**base)
        else:
            result = self._check_collisions(base, scratch, request, material,
                                            motion_indices, coverage)
        self.computed += 1
        self.bridge.record(result, self.machine)
        return result

    def _solve_kinematics(self, request, coverage):
        """Kinematic stage on a private machine copy.

        Returns ``(fields, scratch)``; ``scratch`` is ``None`` when the
        result is already final (invalid input, unreachable, mismatch).
        """
        key = config = ''
        base = dict(
            status=UNKNOWN, reason='', kinematic_ok=False,
            kinematic_status=COMPUTATION_ERROR, kinematic_error=None,
            motors=None, head_world=None, requested_tilt_deg=None,
            requested_azimuth_deg=None, actual_tilt_deg=None,
            actual_azimuth_deg=None, position_error_mm=None,
            orientation_error_deg=None, collision_status=NOT_CHECKED,
            collision_kinds=(), collision_component=None,
            minimum_distance_mm=None, missing_geometry=(),
            geometry_coverage=tuple(sorted(coverage.items())),
            mechanical_profile_validated=bool(
                self.machine.bed.mechanical_geometry.validated),
            check_mode='motion' if request.previous_state is not None else 'pose',
            sampled_states=0, cache_key=key, config_fingerprint=config,
            local_xyz=tuple(float(v) for v in request.local_xyz),
            metadata=tuple(sorted(request.metadata().items())))

        local = np.asarray(request.local_xyz, dtype=float)
        normal = np.asarray(request.normal, dtype=float)
        if (local.shape != (3,) or normal.shape != (3,)
                or not np.isfinite(local).all() or not np.isfinite(normal).all()
                or not np.any(normal) or not math.isfinite(float(request.nozzle_z))):
            base.update(kinematic_status=INVALID_INPUT,
                        kinematic_error='Véges 3D célpont és nemzérus normálvektor szükséges.',
                        reason='Érvénytelen bemenet')
            return base, None
        prev = request.previous_state
        if prev is not None and not (_finite(prev.motors, 3) and _finite(prev.head_world, 3)):
            # TASK-SOURCE-FIX-01: a NaN/Inf previous state is invalid input (UNKNOWN), not a
            # kinematic verdict (it used to come out UNREACHABLE or KINEMATIC_OK).
            base.update(kinematic_status=INVALID_INPUT,
                        kinematic_error='Véges előző gépállapot (3 motor, 3D fejpozíció) szükséges.',
                        reason='Érvénytelen bemenet')
            return base, None
        normal = normal / np.linalg.norm(normal)
        if normal[2] < 0.0:
            # A top-down tool cannot reach a surface that faces downward;
            # apply_local_target would silently flip it.
            tilt, azimuth = angles_from_normal(-normal)
            base.update(status=UNREACHABLE, kinematic_status=SURFACE_INACCESSIBLE,
                        requested_tilt_deg=tilt, requested_azimuth_deg=azimuth,
                        kinematic_error='Lefelé néző felületnormál: felülről nem érhető el.',
                        reason='SURFACE_INACCESSIBLE')
            return base, None
        tilt, azimuth = angles_from_normal(normal)
        base.update(requested_tilt_deg=tilt, requested_azimuth_deg=azimuth)

        scratch = copy.deepcopy(self.machine)  # never touch the caller's machine
        try:
            scratch.apply_local_target(local, normal, nozzle_z=float(request.nozzle_z),
                                       auto_nozzle_z=False)
        except (ValueError, FloatingPointError) as exc:
            message = str(exc)
            kind = _classify_kinematic_error(message)
            base.update(status=UNREACHABLE, kinematic_status=kind,
                        kinematic_error=message, reason=kind)
            return base, None
        except Exception as exc:  # pragma: no cover - defensive
            base.update(kinematic_error=f'{type(exc).__name__}: {exc}',
                        reason=COMPUTATION_ERROR)
            return base, None

        try:
            head = scratch.nozzle_position()
            transform = scratch.build_plate_transform()
            actual_local = transform.world_to_local(head)
            actual_normal = transform.z_axis
            position_error = float(np.linalg.norm(actual_local - local))
            orientation_error = math.degrees(math.atan2(
                float(np.linalg.norm(np.cross(actual_normal, normal))),
                float(np.dot(actual_normal, normal))))
            valid, errors = scratch.validate_state()
        except (ValueError, FloatingPointError) as exc:
            base.update(kinematic_error=str(exc), reason=COMPUTATION_ERROR)
            return base, None
        base.update(
            motors=tuple(float(v) for v in scratch.bed.motors),
            head_world=tuple(float(v) for v in head),
            actual_tilt_deg=float(transform.tilt_deg),
            actual_azimuth_deg=float(transform.rotation_deg),
            position_error_mm=position_error,
            orientation_error_deg=orientation_error)
        if not valid:
            message = '; '.join(errors)
            kind = _classify_kinematic_error(message)
            base.update(status=UNREACHABLE, kinematic_status=kind,
                        kinematic_error=message, reason=kind)
            return base, None
        if (position_error > POSITION_TOLERANCE_MM
                or orientation_error > ORIENTATION_TOLERANCE_DEG):
            base.update(kinematic_status=TARGET_MISMATCH,
                        kinematic_error=(f'Pozícióhiba {position_error:.3g} mm, '
                                         f'orientációhiba {orientation_error:.3g}°'),
                        reason=TARGET_MISMATCH)
            return base, None
        base.update(kinematic_ok=True, kinematic_status=KINEMATIC_OK)
        return base, scratch

    def _check_collisions(self, base, scratch, request, material,
                          motion_indices, coverage) -> EvaluationResult:
        """Collision stage on the solved private machine copy."""
        local = np.asarray(request.local_xyz, dtype=float)
        head = scratch.nozzle_position()
        if self.world is None:
            base.update(collision_status=NOT_CHECKED,
                        missing_geometry=tuple(c for c in self.required_components
                                               if coverage.get(c) == MISSING),
                        reason='Nincs ütközési geometria')
            return EvaluationResult(**base)
        # private copy: fresh material cache; TASK-MATH-16B keeps an explicitly
        # selected material_index_kernel (replace() alone drops it)
        world = self.world.private_copy()
        try:
            if request.previous_state is not None:
                prev = request.previous_state
                report = world.check_motion(
                    scratch, prev.motors, scratch.bed.motors.copy(),
                    prev.head_world, head,
                    deposited_segments=material.as_segments(motion_indices),
                    check_future=False)
            else:
                near = material.indices_near(local, self.material_radius())
                report = world.check_pose(
                    scratch, deposited_segments=material.as_segments(near),
                    check_future=False)
        except ValueError as exc:
            message = str(exc)
            if 'végponthiba' in message:
                base.update(collision_status=CHECK_ERROR, kinematic_error=message,
                            reason='Érvénytelen előző gépállapot')
            else:
                base.update(status=UNREACHABLE, kinematic_ok=False,
                            kinematic_status=KINEMATIC_UNREACHABLE,
                            collision_status=CHECK_ERROR, kinematic_error=message,
                            reason='A mozgás közbenső állapota kinematikailag érvénytelen')
            return EvaluationResult(**base)
        except Exception as exc:  # pragma: no cover - defensive
            base.update(collision_status=CHECK_ERROR,
                        reason=f'Ütközésvizsgálati hiba: {type(exc).__name__}: {exc}')
            return EvaluationResult(**base)

        blocking = [c for c in report.contacts if not c.allowed]
        base.update(minimum_distance_mm=report.minimum_distance_mm,
                    sampled_states=int(report.sampled_states))
        if blocking:
            first = blocking[0]
            base.update(status=COLLISION, collision_status=COLLIDED,
                        collision_kinds=tuple(sorted({c.kind for c in blocking})),
                        collision_component=f'{first.object_a}/{first.object_b}',
                        reason=f'Ütközés: {first.kind}')
            return EvaluationResult(**base)
        missing = tuple(c for c in self.required_components if coverage.get(c) == MISSING)
        base.update(collision_status=CLEAR, missing_geometry=missing)
        if missing:
            base.update(status=UNKNOWN,
                        reason='Hiányzó geometria: ' + ', '.join(missing))
        else:
            base.update(status=SAFE, reason='Elérhető, ütközésmentes')
        return EvaluationResult(**base)


# --------------------------------------------------------------------------
# Cube test (calibration path)
# --------------------------------------------------------------------------

@dataclass
class CalibrationEvaluationReport:
    results: List[EvaluationResult]
    status_counts: Dict[str, int]
    kinematic_counts: Dict[str, int]
    collision_counts: Dict[str, int]
    missing_geometry_counts: Dict[str, int]
    computation_errors: List[Dict[str, Any]]
    max_position_error_mm: float
    max_orientation_error_deg: float

    def summary(self) -> Dict[str, Any]:
        return {
            'samples': len(self.results),
            'status': self.status_counts,
            'kinematic_reachability': self.kinematic_counts,
            'collision': self.collision_counts,
            'missing_geometry': self.missing_geometry_counts,
            'computation_errors': len(self.computation_errors),
            'max_position_error_mm': self.max_position_error_mm,
            'max_orientation_error_deg': self.max_orientation_error_deg,
        }


def calibration_request(target, index=None) -> EvaluationRequest:
    return EvaluationRequest(
        local_xyz=(float(target.x), float(target.y), float(target.z)),
        normal=(float(target.nx), float(target.ny), float(target.nz)),
        motion_type=str(target.motion_type), layer_id=target.layer_id,
        segment_id=target.segment_id, island_id=target.island_id,
        extruding=bool(target.extruding), source='cube', point_index=index)


def evaluate_calibration_path(path, evaluator: PathPointEvaluator, *,
                              indices: Optional[Iterable[int]] = None,
                              progress=None) -> CalibrationEvaluationReport:
    """Evaluate cube-test samples (kept as generated) with the shared engine.

    Calibration samples are independent orientation probes, so each one is a
    static pose check without deposited material (the cube path never
    extrudes), exactly like the GUI calibration step.
    """
    targets = path.targets
    selected = range(len(targets)) if indices is None else list(indices)
    results = []
    status, kinematic, collision, missing = Counter(), Counter(), Counter(), Counter()
    errors = []
    max_position = max_orientation = 0.0
    total = len(selected)
    for done, index in enumerate(selected, 1):
        result = evaluator.evaluate(calibration_request(targets[index], index))
        results.append(result)
        status[result.status] += 1
        kinematic[result.kinematic_status] += 1
        collision[result.collision_status] += 1
        for name in result.missing_geometry:
            missing[name] += 1
        if result.kinematic_status in (TARGET_MISMATCH, COMPUTATION_ERROR, INVALID_INPUT) \
                or result.collision_status == CHECK_ERROR:
            errors.append({'index': index, 'kind': result.kinematic_status,
                           'collision': result.collision_status,
                           'error': result.kinematic_error or result.reason})
        if result.position_error_mm is not None:
            max_position = max(max_position, result.position_error_mm)
        if result.orientation_error_deg is not None:
            max_orientation = max(max_orientation, result.orientation_error_deg)
        if progress is not None:
            progress(done, total)
    return CalibrationEvaluationReport(results, dict(status), dict(kinematic),
                                       dict(collision), dict(missing), errors,
                                       max_position, max_orientation)


# --------------------------------------------------------------------------
# Sphere test (surface samples)
# --------------------------------------------------------------------------

def surface_sample_request(surface_point, surface_normal, *, clearance_mm=0.0,
                           index=None) -> EvaluationRequest:
    """Sphere-test sample: the nozzle tip sits ``clearance_mm`` off the surface."""
    normal = np.asarray(surface_normal, dtype=float)
    normal = normal / np.linalg.norm(normal)
    tip = np.asarray(surface_point, dtype=float) + float(clearance_mm) * normal
    return EvaluationRequest(local_xyz=tuple(float(v) for v in tip),
                             normal=tuple(float(v) for v in normal),
                             motion_type='PROBE', source='sphere', point_index=index)


# --------------------------------------------------------------------------
# STL paths (PathSegment / PathPoint from the slicer, unmodified)
# --------------------------------------------------------------------------

@dataclass
class PathEvaluationReport:
    results: List[EvaluationResult]
    status_counts: Dict[str, int]
    by_motion_type: Dict[str, Dict[str, int]]

    def filter(self, motion_types: Optional[Iterable[str]] = None,
               status: Optional[str] = None) -> List[EvaluationResult]:
        wanted = None if motion_types is None else {str(m).upper() for m in motion_types}
        return [r for r in self.results
                if (wanted is None or str(r.meta.get('motion_type')).upper() in wanted)
                and (status is None or r.status == status)]


def iter_segment_points(segments):
    """Yield (segment, point_index, point) in path order without copying."""
    for segment in segments:
        for index, point in enumerate(getattr(segment, 'points', ())):
            yield segment, index, point


def evaluate_path_segments(segments, evaluator: PathPointEvaluator, *,
                           motion_types: Optional[Iterable[str]] = None,
                           material: Optional[MaterialState] = None,
                           check_motion: bool = True,
                           progress=None) -> PathEvaluationReport:
    """Evaluate slicer output point by point with the shared engine.

    * Segment metadata (layer_id, segment_id, island_id, motion_type,
      extruding) and each point's surface normal are preserved in the result.
    * ``motion_types`` restricts which points are evaluated (e.g.
      ``{'PERIMETER'}``, ``{'INFILL'}``, ``{'TRAVEL'}``). Material from every
      extruding segment is still deposited in path order.
    * With ``check_motion`` the move from the previous evaluated, reachable
      point is checked with ``check_motion``; otherwise each point is a pose.
    The segments themselves are never modified.
    """
    wanted = None if motion_types is None else {str(m).upper() for m in motion_types}
    material = material.copy() if material is not None else MaterialState()
    results = []
    status = Counter()
    by_type: Dict[str, Counter] = {}
    previous_state = None
    total = sum(len(getattr(s, 'points', ())) for s in segments)
    done = 0
    for segment, index, point in iter_segment_points(segments):
        done += 1
        motion_type = str(getattr(segment, 'motion_type', None) or 'UNKNOWN').upper()
        extruding = bool(getattr(segment, 'extruding', motion_type != 'TRAVEL'))
        if wanted is None or motion_type in wanted:
            request = EvaluationRequest(
                local_xyz=_xyz(point),
                normal=(float(point.nx), float(point.ny), float(point.nz)),
                previous_state=previous_state if check_motion else None,
                motion_type=motion_type,
                layer_id=getattr(segment, 'layer_id', getattr(point, 'layer', None)),
                segment_id=getattr(segment, 'segment_id', None),
                island_id=getattr(segment, 'island_id', None),
                extruding=extruding, source='stl', point_index=index)
            result = evaluator.evaluate(request, material)
            results.append(result)
            status[result.status] += 1
            by_type.setdefault(motion_type, Counter())[result.status] += 1
            previous_state = (MachineState(result.motors, result.head_world)
                              if result.kinematic_ok and result.motors is not None
                              and result.status != UNREACHABLE else None)
        else:
            previous_state = None
        # The move that ends on this point is deposited after the head
        # reaches it (same order as the GUI follower).
        if extruding and index > 0:
            material.add_move(_xyz(segment.points[index - 1]), _xyz(point))
        if progress is not None:
            progress(done, total)
    return PathEvaluationReport(results, dict(status),
                                {k: dict(v) for k, v in by_type.items()})
