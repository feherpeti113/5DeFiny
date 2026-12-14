"""Geometry components and collision checking for mesh point evaluation.

TASK-02: Defines machine geometry components (gantry, head, bed, nozzle)
and provides collision detection logic.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple
import logging

import numpy as np

try:
    from .kinematics import MachineSimulator
    from .build_plate_transform import BuildPlateTransform
except ImportError:
    from kinematics import MachineSimulator
    from build_plate_transform import BuildPlateTransform


logger = logging.getLogger(__name__)


@dataclass
class AABB:
    """Axis-aligned bounding box for fast collision rejection."""
    x_min: float
    x_max: float
    y_min: float
    y_max: float
    z_min: float
    z_max: float

    def intersects(self, other: AABB) -> bool:
        """Check if two AABBs overlap."""
        return (self.x_min <= other.x_max and self.x_max >= other.x_min and
                self.y_min <= other.y_max and self.y_max >= other.y_min and
                self.z_min <= other.z_max and self.z_max >= other.z_min)

    def contains_point(self, point: np.ndarray) -> bool:
        """Check if point is inside this AABB."""
        return (self.x_min <= point[0] <= self.x_max and
                self.y_min <= point[1] <= self.y_max and
                self.z_min <= point[2] <= self.z_max)


class GeometryComponent:
    """Base class for machine geometry components."""

    def __init__(self, name: str):
        self.name = name

    def get_world_aabb(self, machine: MachineSimulator, transform: BuildPlateTransform) -> Optional[AABB]:
        """Get world-space bounding box; None if undefined."""
        raise NotImplementedError

    def distance_to_point(self, local_point: np.ndarray, machine: MachineSimulator,
                         transform: BuildPlateTransform) -> Optional[float]:
        """Compute minimum distance from component to point; None if undefined."""
        raise NotImplementedError


class HeadGeometry(GeometryComponent):
    """Print head (nozzle block, heating block, mounting structure).

    Known dimensions:
    - Nozzle: ~0.4 mm diameter (exception: planned contact is not collision)
    - Heating block: ~20×20×20 mm (estimated if not provided)
    - Total depth: estimated from mounting

    If exact dimensions missing, return None to indicate UNKNOWN.
    """

    def __init__(self):
        super().__init__("print_head")
        # TODO: Load from MachineSimulator if available
        self.nozzle_diameter_mm = 0.4
        self.heater_block_width_mm = None  # Missing: use UNKNOWN
        self.heater_block_depth_mm = None
        self.heater_block_height_mm = None
        self.mounting_offset_z_mm = 0.0

    def get_world_aabb(self, machine: MachineSimulator, transform: BuildPlateTransform) -> Optional[AABB]:
        """Get head AABB in world coordinates.

        Returns None if critical dimensions are missing.
        """
        if self.heater_block_width_mm is None:
            return None  # Incomplete geometry

        # Head is at CoreXY position, offset below the gantry
        try:
            # Get CoreXY state (placeholder; actual state from machine)
            corexy_x = 0.0  # TODO: get from machine.corexy
            corexy_y = 0.0
            corexy_z = 0.0  # Usually gantry top reference

            # Head extends below gantry
            head_z_min = corexy_z - self.heater_block_height_mm
            head_z_max = corexy_z

            half_w = self.heater_block_width_mm / 2.0
            half_d = self.heater_block_depth_mm / 2.0

            return AABB(
                x_min=corexy_x - half_w,
                x_max=corexy_x + half_w,
                y_min=corexy_y - half_d,
                y_max=corexy_y + half_d,
                z_min=head_z_min,
                z_max=head_z_max,
            )
        except Exception as e:
            logger.debug(f"Head AABB calculation failed: {e}")
            return None

    def distance_to_point(self, local_point: np.ndarray, machine: MachineSimulator,
                         transform: BuildPlateTransform) -> Optional[float]:
        """Distance from nozzle tip to point (zero = contact).

        Special case: nozzle contact with bed is NOT collision (tool function).
        Returns distance in mm; negative if inside nozzle volume.
        """
        if self.heater_block_width_mm is None:
            return None  # Cannot compute without geometry

        # For now: simple Z distance from point to nozzle height
        # TODO: Implement 3D distance when head position/rotation available
        try:
            # Nozzle is at build plate Z=0 (reference surface)
            nozzle_z = transform.reference_point[2]
            point_z = local_point[2]

            # Distance = Z difference (negative = point inside heater block volume)
            return point_z - nozzle_z
        except Exception:
            return None


class GantryGeometry(GeometryComponent):
    """CoreXY gantry structure (crossbar, carriages, lead screws).

    Critical dimensions:
    - Gantry width/depth (depends on frame size)
    - Carriage offsets
    - Lead screw positions (Z1, Z2, Z3)

    Many dimensions are missing or implicit in the current design.
    """

    def __init__(self):
        super().__init__("gantry")
        self.gantry_width_mm = None  # Missing
        self.gantry_depth_mm = None  # Missing
        self.gantry_height_mm = None  # Missing

    def get_world_aabb(self, machine: MachineSimulator, transform: BuildPlateTransform) -> Optional[AABB]:
        """Get gantry AABB; None if dimensions missing."""
        if self.gantry_width_mm is None or self.gantry_height_mm is None:
            return None  # Incomplete geometry

        # TODO: implement gantry bounds from MachineSimulator
        return None

    def distance_to_point(self, local_point: np.ndarray, machine: MachineSimulator,
                         transform: BuildPlateTransform) -> Optional[float]:
        return None


class BedGeometry(GeometryComponent):
    """Build plate (heating surface, edges, thickness).

    Dimensions:
    - Width/depth: from TriPointBed platform_width_mm, platform_depth_mm
    - Thickness: typically 3-5 mm (often missing)
    - Offset: from BuildPlateTransform.reference_point
    """

    def __init__(self):
        super().__init__("bed")
        self.platform_width_mm = None  # From TriPointBed
        self.platform_depth_mm = None
        self.thickness_mm = None  # Often missing

    def get_world_aabb(self, machine: MachineSimulator, transform: BuildPlateTransform) -> Optional[AABB]:
        """Get bed surface AABB in world coordinates."""
        try:
            bed = machine.bed
            if bed.platform_width_mm is None or bed.platform_depth_mm is None:
                return None

            # Bed center in local coords
            ref = transform.reference_point
            half_w = bed.platform_width_mm / 2.0
            half_d = bed.platform_depth_mm / 2.0

            # Bed surface Z (reference is at top)
            thickness = self.thickness_mm if self.thickness_mm else 0.0
            z_top = transform.reference_point[2]
            z_bottom = z_top - thickness

            return AABB(
                x_min=ref[0] - half_w,
                x_max=ref[0] + half_w,
                y_min=ref[1] - half_d,
                y_max=ref[1] + half_d,
                z_min=z_bottom,
                z_max=z_top,
            )
        except Exception as e:
            logger.debug(f"Bed AABB calculation failed: {e}")
            return None

    def distance_to_point(self, local_point: np.ndarray, machine: MachineSimulator,
                         transform: BuildPlateTransform) -> Optional[float]:
        """Distance from point to bed surface (negative = inside bed).

        Positive = above bed (safe from head collision perspective).
        Negative = inside bed material (collision).
        Zero = at bed surface (tool contact point).
        """
        try:
            bed = machine.bed
            z_surface = transform.reference_point[2]

            # Distance from point Z to bed surface
            # Positive = above bed, negative = inside bed
            distance = local_point[2] - z_surface

            # Subtract bed thickness (points inside bed material are more negative)
            if self.thickness_mm is not None:
                distance -= self.thickness_mm

            return distance
        except Exception:
            return None


class MaterialGeometry(GeometryComponent):
    """Deposited material from previous layers.

    Sparse voxel-based representation. Deferred to full TASK-02 Phase 3.
    """

    def __init__(self):
        super().__init__("material")
        self.voxels = set()  # (x_mm, y_mm, z_mm) tuples at 1mm grid

    def get_world_aabb(self, machine: MachineSimulator, transform: BuildPlateTransform) -> Optional[AABB]:
        """Get overall material bounds."""
        if not self.voxels:
            return None

        # Find min/max from voxels
        xs = [v[0] for v in self.voxels]
        ys = [v[1] for v in self.voxels]
        zs = [v[2] for v in self.voxels]

        return AABB(
            x_min=min(xs), x_max=max(xs),
            y_min=min(ys), y_max=max(ys),
            z_min=min(zs), z_max=max(zs),
        )

    def distance_to_point(self, local_point: np.ndarray, machine: MachineSimulator,
                         transform: BuildPlateTransform) -> Optional[float]:
        """Distance from point to nearest voxel."""
        if not self.voxels:
            return float('inf')

        # Find closest voxel
        min_dist = float('inf')
        for vx, vy, vz in self.voxels:
            dist = np.sqrt((local_point[0] - vx)**2 +
                          (local_point[1] - vy)**2 +
                          (local_point[2] - vz)**2)
            min_dist = min(min_dist, dist)

        return min_dist if min_dist < float('inf') else None


class GeometryCollider:
    """Collision detection engine combining multiple geometry components."""

    def __init__(self):
        self.head = HeadGeometry()
        self.gantry = GantryGeometry()
        self.bed = BedGeometry()
        self.material = MaterialGeometry()
        self.components = [self.head, self.gantry, self.bed, self.material]

    def check_collision(self, local_point: np.ndarray, machine: MachineSimulator,
                       transform: BuildPlateTransform) -> Tuple[bool, Optional[str], Optional[float]]:
        """Check if point collides with any geometry component.

        Returns:
            (is_colliding, component_name, min_distance_mm)
        """
        min_distance = float('inf')
        colliding_component = None

        for component in self.components:
            try:
                # First: quick AABB rejection
                aabb = component.get_world_aabb(machine, transform)
                if aabb is None:
                    # Incomplete geometry — cannot evaluate this component
                    logger.debug(f"Skipping {component.name}: incomplete geometry")
                    continue

                # Compute point in world coords for AABB check
                world_point = local_point  # TODO: transform if needed

                if not aabb.contains_point(world_point):
                    continue  # No collision possible with this component

                # Second: detailed distance check
                distance = component.distance_to_point(local_point, machine, transform)
                if distance is None:
                    # Cannot compute precise distance
                    continue

                # Collision threshold: typically 0.5 mm
                if distance < 0.5:
                    return (True, component.name, distance)

                min_distance = min(min_distance, distance)

            except Exception as e:
                logger.debug(f"Collision check for {component.name} failed: {e}")
                continue

        # No collision detected
        near_miss = (0.5 <= min_distance < 2.0)  # Warning zone
        return (False, None, min_distance if min_distance < float('inf') else None)

    def has_complete_geometry(self) -> bool:
        """Check if all required geometry components are defined.

        If any component is undefined, return False (will use UNKNOWN status).
        """
        for component in self.components:
            aabb = component.get_world_aabb(None, None)  # Simplified check
            if aabb is None:
                return False
        return True
