"""Spatial mesh of grid points fixed in build-plate local coordinates.

TASK-01: Structure and data storage for a 1 mm spatial grid covering the
build plate and surrounding workspace. Each point stores collision and
kinematic state for sampled tilt and azimuth angles.

Storage uses versioned JSONL format with sparse updates: only evaluated points
are persisted. Configuration changes invalidate entire datasets via config_hash.
"""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
import hashlib
import json
from pathlib import Path
from typing import Optional, Dict, Any, Tuple
import logging

import numpy as np

try:
    from .build_plate_transform import BuildPlateTransform
    from .calibration_sweep import _OK, check_travel_and_workspace, prepare_orientation
    from .kinematics import KinematicState, MachineSimulator
    from .geometry_collider import GeometryCollider
    from .orientation_range import OrientationRange, OrientationMap, AdaptiveOrientationSampler
except ImportError:  # direct module loading in focused tests
    from build_plate_transform import BuildPlateTransform
    from calibration_sweep import _OK, check_travel_and_workspace, prepare_orientation
    from kinematics import KinematicState, MachineSimulator
    from geometry_collider import GeometryCollider
    from orientation_range import OrientationRange, OrientationMap, AdaptiveOrientationSampler


logger = logging.getLogger(__name__)
_ORIENTATION_CACHE_SIZE = 128


class MeshPointStatus(Enum):
    """Status classification for a sampled mesh point."""
    UNKNOWN = "UNKNOWN"
    SAFE = "SAFE"
    COLLISION = "COLLISION"
    UNREACHABLE = "UNREACHABLE"
    NEAR_MISS = "NEAR_MISS"


@dataclass(frozen=True)
class MeshPointData:
    """Single sampled grid point in build-plate local coordinates."""
    # Spatial location (local to build plate)
    local_x_mm: float
    local_y_mm: float
    local_z_mm: float

    # Plate-relative classification
    inside_plate: bool

    # Machine Z-actuator state at this point (Optional, sparse)
    motor_z1_mm: Optional[float] = None
    motor_z2_mm: Optional[float] = None
    motor_z3_mm: Optional[float] = None

    # Requested orientation (Optional)
    tilt_deg: Optional[float] = None
    azimuth_deg: Optional[float] = None

    # Collision and reachability status
    status: str = MeshPointStatus.UNKNOWN.value
    reason: Optional[str] = None  # e.g., "heater_block", "z1_limit", etc.
    minimum_distance_mm: Optional[float] = None

    # Configuration versioning (config_hash of machine at eval time)
    config_hash: Optional[str] = None

    # Validity and metadata
    valid: bool = True
    created_utc: str = ""  # ISO format timestamp

    @classmethod
    def for_grid_point(cls, local_x: float, local_y: float, local_z: float,
                       inside_plate: bool) -> MeshPointData:
        """Create a data record for a fresh grid point."""
        return cls(
            local_x_mm=float(local_x),
            local_y_mm=float(local_y),
            local_z_mm=float(local_z),
            inside_plate=bool(inside_plate),
            created_utc=datetime.utcnow().isoformat() + "Z",
        )

    def world_coordinates(self, transform: BuildPlateTransform) -> np.ndarray:
        """Get world XYZ using the current plate transform."""
        local = np.array([self.local_x_mm, self.local_y_mm, self.local_z_mm],
                        dtype=float)
        return transform.local_to_world(local)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary for JSONL storage."""
        return {
            'x': self.local_x_mm,
            'y': self.local_y_mm,
            'z': self.local_z_mm,
            'inside': self.inside_plate,
            'z1': self.motor_z1_mm,
            'z2': self.motor_z2_mm,
            'z3': self.motor_z3_mm,
            'tilt': self.tilt_deg,
            'azimuth': self.azimuth_deg,
            'status': self.status,
            'reason': self.reason,
            'distance': self.minimum_distance_mm,
            'config_hash': self.config_hash,
            'valid': self.valid,
            'ts': self.created_utc,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> MeshPointData:
        """Deserialize from JSONL record."""
        return cls(
            local_x_mm=float(data.get('x', 0.0)),
            local_y_mm=float(data.get('y', 0.0)),
            local_z_mm=float(data.get('z', 0.0)),
            inside_plate=bool(data.get('inside', False)),
            motor_z1_mm=data.get('z1'),
            motor_z2_mm=data.get('z2'),
            motor_z3_mm=data.get('z3'),
            tilt_deg=data.get('tilt'),
            azimuth_deg=data.get('azimuth'),
            status=str(data.get('status', MeshPointStatus.UNKNOWN.value)),
            reason=data.get('reason'),
            minimum_distance_mm=data.get('distance'),
            config_hash=data.get('config_hash'),
            valid=bool(data.get('valid', True)),
            created_utc=str(data.get('ts', '')),
        )


@dataclass
class MeshPointGrid:
    """1 mm grid of points fixed in build-plate local coordinates (sparse)."""

    spacing_mm: float = 1.0

    # Grid bounds in local coordinates (can extend beyond physical plate)
    local_x_min: float = -50.0
    local_x_max: float = 150.0
    local_y_min: float = -50.0
    local_y_max: float = 150.0
    local_z_min: float = -50.0
    local_z_max: float = 50.0

    # Physical plate bounds for classification
    plate_x_min: float = -50.0
    plate_x_max: float = 50.0
    plate_y_min: float = -50.0
    plate_y_max: float = 50.0
    plate_z_min: float = -1.0
    plate_z_max: float = 1.0

    # Storage for point data (sparse: only evaluated/stored points)
    points: Dict[Tuple[float, float, float], MeshPointData] = None
    config_hash: Optional[str] = None

    def __post_init__(self):
        if self.points is None:
            self.points = {}

    def _grid_key(self, x: float, y: float, z: float) -> Tuple[float, float, float]:
        """Snap coordinates to grid and return as key."""
        return (round(x / self.spacing_mm) * self.spacing_mm,
                round(y / self.spacing_mm) * self.spacing_mm,
                round(z / self.spacing_mm) * self.spacing_mm)

    def generate_all_grid_points(self) -> Dict[Tuple[float, float, float], MeshPointData]:
        """Generate all grid points within bounds (not sparse).

        Used for iteration only; actual storage remains sparse.
        """
        all_points = {}
        x_steps = np.arange(self.local_x_min,
                           self.local_x_max + self.spacing_mm / 2,
                           self.spacing_mm)
        y_steps = np.arange(self.local_y_min,
                           self.local_y_max + self.spacing_mm / 2,
                           self.spacing_mm)
        z_steps = np.arange(self.local_z_min,
                           self.local_z_max + self.spacing_mm / 2,
                           self.spacing_mm)

        for x in x_steps:
            for y in y_steps:
                for z in z_steps:
                    inside = (self.plate_x_min <= x <= self.plate_x_max and
                             self.plate_y_min <= y <= self.plate_y_max and
                             self.plate_z_min <= z <= self.plate_z_max)
                    point = MeshPointData.for_grid_point(x, y, z, inside)
                    key = self._grid_key(x, y, z)
                    all_points[key] = point

        return all_points

    def point_count(self) -> int:
        """Current sparse storage size."""
        return len(self.points)

    def inside_plate_count(self) -> int:
        """Count of stored points within physical plate."""
        return sum(1 for p in self.points.values() if p.inside_plate)

    def invalidate_all(self, reason: Optional[str] = None):
        """Mark all stored points as invalid due to config change."""
        logger.info(f"Invalidating all mesh points: {reason or 'configuration changed'}")
        for key in list(self.points.keys()):
            old = self.points[key]
            self.points[key] = MeshPointData(
                local_x_mm=old.local_x_mm,
                local_y_mm=old.local_y_mm,
                local_z_mm=old.local_z_mm,
                inside_plate=old.inside_plate,
                valid=False,
                status=MeshPointStatus.UNKNOWN.value,
                config_hash=self.config_hash,
            )

    def get_or_create_point(self, local_xyz: np.ndarray) -> MeshPointData:
        """Get or create a point at grid location."""
        x, y, z = local_xyz[:3]
        key = self._grid_key(x, y, z)

        if key not in self.points:
            inside = (self.plate_x_min <= key[0] <= self.plate_x_max and
                     self.plate_y_min <= key[1] <= self.plate_y_max and
                     self.plate_z_min <= key[2] <= self.plate_z_max)
            self.points[key] = MeshPointData.for_grid_point(key[0], key[1], key[2],
                                                           inside)

        return self.points[key]


@dataclass
class MeshPointStorage:
    """Versioned, sparse storage for grid point results via JSONL."""

    grid: MeshPointGrid = None
    storage_path: Optional[Path] = None
    version: str = "1.0"
    machine_config_hash: Optional[str] = None

    def __post_init__(self):
        if self.grid is None:
            self.grid = MeshPointGrid()

    @staticmethod
    def compute_config_hash(machine: MachineSimulator) -> str:
        """Hash machine geometry to detect config changes."""
        hasher = hashlib.sha256()
        # Include key machine parameters
        hasher.update(str(machine.bed.motor_radius).encode())
        hasher.update(str(machine.bed.platform_width).encode())
        hasher.update(str(machine.bed.platform_depth).encode())
        hasher.update(str(machine.bed.actuator_min).encode())
        hasher.update(str(machine.bed.actuator_max).encode())
        hasher.update(repr((machine.bed.points.tolist(),
                            machine.bed.level_plate_center_xy,
                            machine.bed.mechanical_geometry.rail_angles_deg,
                            machine.bed.mechanical_geometry.platform_attachment_radii_mm,
                            machine.workspace_x, machine.workspace_y)).encode())
        if machine.bed.enforce_max_tilt:
            hasher.update(f'max_tilt_deg={float(machine.bed.max_tilt)}'.encode())
        plate_offset = float(getattr(machine.bed, 'plate_top_above_joints_mm', 0.0))
        if plate_offset:
            hasher.update(f'plate_top_above_joints_mm={plate_offset}'.encode())
        return hasher.hexdigest()[:16]

    def save(self, path: Optional[Path] = None) -> Path:
        """Persist current grid state to JSONL.

        Format:
        - Line 1: metadata header with config_hash, timestamp
        - Lines 2+: each stored point as one JSON object
        """
        path = path or self.storage_path
        if path is None:
            raise ValueError("No storage path configured.")

        path = Path(path).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)

        with path.open('w', encoding='utf-8') as f:
            # Write metadata header
            metadata = {
                'version': self.version,
                'config_hash': self.machine_config_hash,
                'timestamp': datetime.utcnow().isoformat() + "Z",
                'grid_config': {
                    'spacing_mm': self.grid.spacing_mm,
                    'local_bounds': {
                        'x': [self.grid.local_x_min, self.grid.local_x_max],
                        'y': [self.grid.local_y_min, self.grid.local_y_max],
                        'z': [self.grid.local_z_min, self.grid.local_z_max],
                    },
                    'plate_bounds': {
                        'x': [self.grid.plate_x_min, self.grid.plate_x_max],
                        'y': [self.grid.plate_y_min, self.grid.plate_y_max],
                        'z': [self.grid.plate_z_min, self.grid.plate_z_max],
                    },
                },
                'point_count': len(self.grid.points),
            }
            f.write(json.dumps(metadata, ensure_ascii=False) + '\n')

            # Write point records
            for point in self.grid.points.values():
                f.write(json.dumps(point.to_dict(), ensure_ascii=False) + '\n')

        logger.info(f"Mesh saved: {path} ({len(self.grid.points)} points)")
        return path

    @classmethod
    def load(cls, path: Path) -> MeshPointStorage:
        """Load grid state from JSONL."""
        path = Path(path).resolve()

        grid = MeshPointGrid()
        storage = cls(grid=grid, storage_path=path)

        with path.open('r', encoding='utf-8') as f:
            # Parse metadata header
            first_line = f.readline()
            if not first_line:
                logger.warning(f"Empty JSONL file: {path}")
                return storage

            metadata = json.loads(first_line)
            storage.version = metadata.get('version', '1.0')
            storage.machine_config_hash = metadata.get('config_hash')

            grid_config = metadata.get('grid_config', {})
            grid.spacing_mm = grid_config.get('spacing_mm', 1.0)

            bounds = grid_config.get('local_bounds', {})
            grid.local_x_min, grid.local_x_max = bounds.get('x', [-50, 150])
            grid.local_y_min, grid.local_y_max = bounds.get('y', [-50, 150])
            grid.local_z_min, grid.local_z_max = bounds.get('z', [-50, 50])

            pbounds = grid_config.get('plate_bounds', {})
            grid.plate_x_min, grid.plate_x_max = pbounds.get('x', [-50, 50])
            grid.plate_y_min, grid.plate_y_max = pbounds.get('y', [-50, 50])
            grid.plate_z_min, grid.plate_z_max = pbounds.get('z', [-1, 1])

            # Parse point records
            for line in f:
                if not line.strip():
                    continue
                point_data = json.loads(line)
                point = MeshPointData.from_dict(point_data)
                key = grid._grid_key(point.local_x_mm, point.local_y_mm, point.local_z_mm)
                grid.points[key] = point

        logger.info(f"Mesh loaded: {path} ({len(grid.points)} points)")
        return storage

    def point_count_summary(self) -> Dict[str, int]:
        """Summary of point distributions by status."""
        by_status = {}
        for point in self.grid.points.values():
            status = point.status
            by_status[status] = by_status.get(status, 0) + 1
        return by_status

    def check_config_changed(self, new_hash: str) -> bool:
        """Detect if config changed; if so, invalidate all points."""
        if self.machine_config_hash is None:
            self.machine_config_hash = new_hash
            return False

        if self.machine_config_hash != new_hash:
            logger.warning(f"Config hash mismatch: {self.machine_config_hash} != {new_hash}")
            self.grid.invalidate_all("config changed")
            self.machine_config_hash = new_hash
            return True

        return False


@dataclass(frozen=True)
class _OrientationTable:
    azimuths: list
    tilts: list
    indices: np.ndarray
    available: np.ndarray
    offsets: np.ndarray
    centers: np.ndarray
    bases: np.ndarray


class MeshPointLimits:
    """High-level API for mesh-based collision and reachability evaluation.

    TASK-02: Integrates MeshPointGrid with geometry collision checking.
    Evaluates grid points for reachability, collision status, and clearance.
    """

    def __init__(self, grid: MeshPointGrid, machine: MachineSimulator, *, collision_world=None):
        """Initialize with spatial grid and machine simulator.

        Args:
            grid: MeshPointGrid instance for caching evaluated points
            machine: MachineSimulator with kinematics and geometry
            collision_world: Optional pose collision model for interval checks.
        """
        self.grid = grid
        self.machine = machine
        self.storage = MeshPointStorage(grid=grid, machine_config_hash=None)
        self.collider = GeometryCollider()
        self.transform = machine.build_plate_transform()
        self.sampler = AdaptiveOrientationSampler(tolerance_deg=0.5)
        self.collision_world = collision_world
        self.orientation_maps = OrderedDict()
        self._orientation_configuration = None
        self._orientation_table = None

    def evaluate_point(self, local_xyz: np.ndarray, tilt_deg: float = 0.0,
                      azimuth_deg: float = 0.0) -> MeshPointData:
        """Evaluate collision and reachability at a grid point.

        Args:
            local_xyz: Local coordinates [x, y, z] relative to build plate
            tilt_deg: Requested bed tilt angle (degrees)
            azimuth_deg: Requested bed azimuth (degrees)

        Returns:
            MeshPointData with evaluated status (SAFE/COLLISION/UNREACHABLE/NEAR_MISS/UNKNOWN)
        """
        # Get or create grid point
        point = self.grid.get_or_create_point(local_xyz)

        # TASK-04: evaluation must not leave the simulator in the probed pose.
        # The record is built before ``finally`` restores the actuators.
        saved_motors = np.array(self.machine.bed.motors, dtype=float).copy()
        try:
            return self._evaluate_point_unrestored(point, local_xyz, tilt_deg, azimuth_deg)
        finally:
            if self.machine.bed.motors.flags.writeable:
                self.machine.bed.motors[:] = saved_motors
            try:
                self.transform = self.machine.build_plate_transform()
            except ValueError:
                pass  # original pose was already invalid; keep last transform

    def _evaluate_point_unrestored(self, point, local_xyz, tilt_deg, azimuth_deg):
        # Check Z-actuator feasibility and collisions
        try:
            # Set requested orientation on machine
            self.machine.bed.set_tilt(tilt_deg, azimuth_deg)

            # Check if Z-actuators can reach this height
            status, reason, distance = self._check_reachability(local_xyz)
            if status != MeshPointStatus.SAFE:
                return self._make_evaluated_point(point, status, reason, distance,
                                                 tilt_deg, azimuth_deg)

            # Check collisions (head, gantry, material)
            status, reason, distance = self._check_collisions(local_xyz, tilt_deg, azimuth_deg)
            return self._make_evaluated_point(point, status, reason, distance,
                                            tilt_deg, azimuth_deg)

        except Exception as e:
            logger.debug(f"Point evaluation error at {local_xyz}: {e}")
            return self._make_evaluated_point(point, MeshPointStatus.UNKNOWN, str(e), None,
                                            tilt_deg, azimuth_deg)

    def evaluate_region(self, xy_min: Tuple[float, float],
                       xy_max: Tuple[float, float],
                       tilts: list = None,
                       azimuths: list = None,
                       progress_callback = None) -> Dict[str, MeshPointData]:
        """Batch evaluate a rectangular XY region.

        Args:
            xy_min: (x_min, y_min) in local coordinates
            xy_max: (x_max, y_max) in local coordinates
            tilts: List of tilt angles to evaluate (default [0.0])
            azimuths: List of azimuth angles to evaluate (default [0.0])
            progress_callback: Optional function(current, total) for progress

        Returns:
            Dict of evaluated points
        """
        if tilts is None:
            tilts = [0.0]
        if azimuths is None:
            azimuths = [0.0]

        results = {}
        total = 0
        current = 0

        # Count total for progress
        x_coords = np.arange(xy_min[0], xy_max[0] + self.grid.spacing_mm,
                            self.grid.spacing_mm)
        y_coords = np.arange(xy_min[1], xy_max[1] + self.grid.spacing_mm,
                            self.grid.spacing_mm)
        total = len(x_coords) * len(y_coords) * len(tilts) * len(azimuths)

        # Evaluate all combinations
        for x in x_coords:
            for y in y_coords:
                for tilt in tilts:
                    for azimuth in azimuths:
                        current += 1
                        if progress_callback:
                            progress_callback(current, total)

                        local_z = self.grid.local_z_min  # Fixed Z for XY sweep
                        local_xyz = np.array([x, y, local_z], dtype=float)
                        key = self.grid._grid_key(x, y, local_z)

                        point = self.evaluate_point(local_xyz, tilt, azimuth)
                        results[key] = point

        logger.info(f"Region evaluation: {len(results)} points")
        return results

    def _check_reachability(self, local_xyz: np.ndarray) -> Tuple[MeshPointStatus, Optional[str], Optional[float]]:
        """Check if Z-actuators can reach this height.

        Returns:
            (status, reason, min_distance_mm)
        """
        # Get current motor positions after set_tilt() was called
        try:
            motors = np.array(self.machine.bed.motors, dtype=float)
            actuator_min = self.machine.bed.actuator_min
            actuator_max = self.machine.bed.actuator_max

            # Check each motor is within bounds
            for i, m in enumerate(motors):
                if m < actuator_min or m > actuator_max:
                    return (MeshPointStatus.UNREACHABLE,
                           f"Z{i+1}={m:.1f} mm out of bounds [{actuator_min}..{actuator_max}]",
                           None)
        except Exception as e:
            logger.debug(f"Z-actuator check failed: {e}")
            return (MeshPointStatus.UNKNOWN, str(e), None)

        return (MeshPointStatus.SAFE, None, None)

    def _check_collisions(self, local_xyz: np.ndarray, tilt_deg: float,
                         azimuth_deg: float) -> Tuple[MeshPointStatus, Optional[str], Optional[float]]:
        """Check for collisions between head, gantry, and bed.

        Returns:
            (status, component_name, min_distance_mm)
        """
        # Refresh transform after set_tilt()
        self.transform = self.machine.build_plate_transform()

        # Check if point is inside plate (virtual vs. physical)
        point = self.grid.get_or_create_point(local_xyz)

        # Virtual points (outside plate) don't collide with bed surface
        # but may collide with other structures
        if not point.inside_plate:
            # For virtual points, only check for unreachable structures
            # (e.g., gantry hitting ground); skip bed collision
            return (MeshPointStatus.SAFE, None, None)

        # For physical plate points: check collision with geometry components
        try:
            is_colliding, component_name, distance = self.collider.check_collision(
                local_xyz, self.machine, self.transform
            )

            if is_colliding:
                return (MeshPointStatus.COLLISION, component_name, distance)

            # Check for near-miss (warning distance)
            if distance is not None and 0.5 <= distance < 2.0:
                return (MeshPointStatus.NEAR_MISS, component_name, distance)

            # Safe with clearance
            return (MeshPointStatus.SAFE, None, distance)

        except Exception as e:
            logger.debug(f"Collision check failed for {local_xyz}: {e}")
            return (MeshPointStatus.UNKNOWN, str(e), None)

    def _make_evaluated_point(self, base_point: MeshPointData,
                            status: MeshPointStatus,
                            reason: Optional[str],
                            distance_mm: Optional[float],
                            tilt_deg: float,
                            azimuth_deg: float) -> MeshPointData:
        """Create new MeshPointData with evaluation results."""
        from dataclasses import replace

        return replace(
            base_point,
            status=status.value,
            reason=reason,
            minimum_distance_mm=distance_mm,
            tilt_deg=tilt_deg,
            azimuth_deg=azimuth_deg,
            motor_z1_mm=self.machine.bed.motors[0] if len(self.machine.bed.motors) > 0 else None,
            motor_z2_mm=self.machine.bed.motors[1] if len(self.machine.bed.motors) > 1 else None,
            motor_z3_mm=self.machine.bed.motors[2] if len(self.machine.bed.motors) > 2 else None,
            config_hash=self.storage.machine_config_hash,
            valid=True,
        )

    def get_orientation_map(self, local_xyz: np.ndarray,
                           progress_callback=None) -> OrientationMap:
        """Return accepted angular-grid intervals at one exact local XYZ."""
        position = np.asarray(local_xyz, dtype=float)
        if position.shape != (3,) or not np.isfinite(position).all():
            raise ValueError('Orientation maps require one finite XYZ location.')
        key = tuple(map(float, position))
        machine_hash = self._prepare_orientation_table()
        if self.collision_world is None and key in self.orientation_maps:
            self.orientation_maps.move_to_end(key)
            return self.orientation_maps[key]

        scratch = None if self.collision_world is None else deepcopy(self.machine)
        # TASK-02.5: a collision-checked map also depends on the part registry
        # (geometry and clearances); without a registry the hash is unchanged.
        registry = getattr(self.collision_world, 'component_geometry', None)
        map_hash = machine_hash if scratch is None or registry is None \
            else f'{machine_hash}+{registry.fingerprint()}'
        omap = OrientationMap(
            local_xyz=key,
            config_hash=map_hash,
            created_utc=datetime.utcnow().isoformat() + "Z",
            tilt_step_deg=self.sampler.tilt_step_deg,
            collision_checked=scratch is not None,
        )
        table = self._orientation_table
        world = table.bases @ position + table.centers
        actuators = table.offsets + world[:, 2, None]
        status, actuators, _, _, head_xy = check_travel_and_workspace(self.machine, world, actuators)
        accepted = table.available & (status == _OK)
        if scratch is not None:
            for index in np.flatnonzero(accepted):
                accepted[index] = self._pose_is_clear(scratch, actuators[index], head_xy[index])

        for row, (azimuth, allowed) in enumerate(zip(table.azimuths, accepted[table.indices]), 1):
            # Changes in the checked mask delimit runs on the angular grid.
            boundaries = np.flatnonzero(np.diff([False, *allowed, False]))
            for first, stop in zip(boundaries[::2], boundaries[1::2]):
                omap.ranges.append(OrientationRange(azimuth, table.tilts[first],
                                                    table.tilts[stop - 1], 'ALLOWED',
                                                    tilt_step_deg=omap.tilt_step_deg))
            if progress_callback:
                progress_callback(row * len(table.tilts), table.indices.size)

        # A caller-supplied collision world can change independently of the machine.
        if scratch is None:
            self.orientation_maps[key] = omap
            if len(self.orientation_maps) > _ORIENTATION_CACHE_SIZE:
                self.orientation_maps.popitem(last=False)
        return omap

    def _prepare_orientation_table(self):
        bed = self.machine.bed
        machine_hash = MeshPointStorage.compute_config_hash(self.machine)
        configuration = (machine_hash, self.storage.machine_config_hash, bed.max_tilt,
                         self.sampler.tilt_step_deg, self.sampler.azimuth_step_deg,
                         bed.require_validated_mechanics)
        if configuration != self._orientation_configuration:
            azimuths, tilts = self.sampler.angle_grid(bed.max_tilt)
            level, _ = prepare_orientation(bed, 0.0, 0.0)
            poses = [level]
            indices = []
            for azimuth in azimuths:
                start = len(poses)
                poses.extend(prepare_orientation(bed, tilt, azimuth)[0] for tilt in tilts[1:])
                indices.append([0, *range(start, len(poses))])

            # Empty poses are rejected by the mask regardless of their placeholder inputs.
            available = np.array([pose is not None for pose in poses])
            placeholder = (np.zeros(3), np.zeros(3), np.zeros((3, 3)))
            offsets, centers, bases = map(np.stack, zip(*(pose or placeholder for pose in poses)))
            self._orientation_table = _OrientationTable(azimuths, tilts, np.array(indices),
                                                        available, offsets, centers, bases)
            self._orientation_configuration = configuration
            self.orientation_maps.clear()
        return machine_hash

    def _pose_is_clear(self, scratch, actuators, head_xy):
        scratch.bed.motors[:] = actuators
        scratch.set_head_xy(*head_xy)
        scratch.head.z = 0.0  # Same fixed nozzle height as the sweep.
        try:
            return not self.collision_world.check_pose(scratch, check_future=False).collided
        except ValueError:
            return False  # The collision model could not check this pose.

    def is_orientation_feasible(self, local_xyz: np.ndarray, tilt_deg: float,
                               azimuth_deg: float) -> bool:
        """Quick feasibility check for orientation at a point.

        Returns:
            True if feasible, False otherwise
        """
        try:
            omap = self.get_orientation_map(local_xyz)
            return omap.is_feasible(tilt_deg, azimuth_deg)
        except Exception as e:
            logger.warning(f"Feasibility check failed: {e}")
            return False
