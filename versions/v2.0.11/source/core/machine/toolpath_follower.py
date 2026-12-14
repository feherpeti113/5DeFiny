"""Safe toolpath traversal with orientation feasibility validation.

TASK-03 Phase 3: Check that complete toolpaths (not just endpoints)
are feasible according to orientation maps.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple
import logging

import numpy as np

try:
    from .meshpoint_limits import MeshPointLimits
except ImportError:
    from meshpoint_limits import MeshPointLimits


logger = logging.getLogger(__name__)


@dataclass
class Waypoint:
    """Single point in a toolpath."""
    xy_mm: Tuple[float, float]  # (x, y) in local coords
    z_mm: float  # Z height
    tilt_deg: float  # Requested bed tilt
    azimuth_deg: float  # Requested bed azimuth


@dataclass
class TraversalResult:
    """Result of path traversal check."""
    waypoint_index: int
    xy_mm: Tuple[float, float]
    z_mm: float
    tilt_deg: float
    azimuth_deg: float
    feasible: bool
    reason: Optional[str] = None  # e.g., "unreachable", "collision", "gap"
    min_distance_mm: Optional[float] = None


class ToolpathFollower:
    """Validates that a toolpath is feasible using mesh orientation maps.

    Checks:
    - Each waypoint orientation is feasible at that XY location
    - Motion between consecutive waypoints is smooth (no orientation gaps)
    - Intermediate points along motion are also feasible
    """

    def __init__(self, mesh_limits: MeshPointLimits):
        """Initialize with mesh limits (provides orientation maps).

        Args:
            mesh_limits: MeshPointLimits instance with evaluate_point() and
                        get_orientation_map()
        """
        self.mesh_limits = mesh_limits

    def check_waypoint(self, waypoint: Waypoint) -> TraversalResult:
        """Check if single waypoint is feasible.

        Args:
            waypoint: Waypoint to check

        Returns:
            TraversalResult with feasibility status
        """
        try:
            local_xyz = np.array([waypoint.xy_mm[0], waypoint.xy_mm[1], waypoint.z_mm],
                                dtype=float)

            # Check if this orientation is feasible at this point
            feasible = self.mesh_limits.is_orientation_feasible(
                local_xyz,
                tilt_deg=waypoint.tilt_deg,
                azimuth_deg=waypoint.azimuth_deg
            )

            result = TraversalResult(
                waypoint_index=0,
                xy_mm=waypoint.xy_mm,
                z_mm=waypoint.z_mm,
                tilt_deg=waypoint.tilt_deg,
                azimuth_deg=waypoint.azimuth_deg,
                feasible=feasible,
                reason=None if feasible else "orientation not feasible",
            )

            return result

        except Exception as e:
            logger.warning(f"Waypoint check failed: {e}")
            return TraversalResult(
                waypoint_index=0,
                xy_mm=waypoint.xy_mm,
                z_mm=waypoint.z_mm,
                tilt_deg=waypoint.tilt_deg,
                azimuth_deg=waypoint.azimuth_deg,
                feasible=False,
                reason=f"error: {str(e)}",
            )

    def check_path(self, waypoints: List[Waypoint],
                  intermediate_points: int = 5) -> List[TraversalResult]:
        """Check complete toolpath feasibility.

        Validates:
        1. Each waypoint is feasible
        2. Motion between consecutive waypoints is feasible
        3. Intermediate points along motion are checked

        Args:
            waypoints: List of waypoints to traverse
            intermediate_points: Number of interpolated points between waypoints

        Returns:
            List of TraversalResult for each waypoint + intermediate points
        """
        results = []

        for i, wp in enumerate(waypoints):
            # Check waypoint itself
            result = self.check_waypoint(wp)
            result.waypoint_index = i
            results.append(result)

            if not result.feasible:
                logger.warning(f"Waypoint {i} is infeasible: {result.reason}")
                # Continue checking rest of path, but flag this one

            # Check motion to next waypoint
            if i < len(waypoints) - 1:
                next_wp = waypoints[i + 1]
                motion_results = self._check_motion(
                    wp, next_wp, i, intermediate_points
                )
                results.extend(motion_results)

        return results

    def _check_motion(self, wp1: Waypoint, wp2: Waypoint, waypoint_index: int,
                     num_intermediate: int) -> List[TraversalResult]:
        """Check motion between two consecutive waypoints.

        Interpolates intermediate points and validates each.

        Args:
            wp1: Starting waypoint
            wp2: Ending waypoint
            waypoint_index: Index of wp1 in path
            num_intermediate: Number of points to interpolate

        Returns:
            List of TraversalResult for intermediate points
        """
        results = []

        # Linear interpolation in orientation space
        for frac in np.linspace(0.0, 1.0, num_intermediate + 2)[1:-1]:
            # Interpolate position
            interp_x = wp1.xy_mm[0] * (1 - frac) + wp2.xy_mm[0] * frac
            interp_y = wp1.xy_mm[1] * (1 - frac) + wp2.xy_mm[1] * frac
            interp_z = wp1.z_mm * (1 - frac) + wp2.z_mm * frac

            # Interpolate orientation (wrap azimuth around 360°)
            interp_tilt = wp1.tilt_deg * (1 - frac) + wp2.tilt_deg * frac
            az1 = wp1.azimuth_deg % 360.0
            az2 = wp2.azimuth_deg % 360.0

            # Handle azimuth wrap-around
            az_diff = az2 - az1
            if az_diff > 180:
                az_diff -= 360
            elif az_diff < -180:
                az_diff += 360

            interp_az = (az1 + az_diff * frac) % 360.0

            # Create interpolated waypoint
            interp_wp = Waypoint(
                xy_mm=(interp_x, interp_y),
                z_mm=interp_z,
                tilt_deg=interp_tilt,
                azimuth_deg=interp_az,
            )

            # Check this intermediate point
            result = self.check_waypoint(interp_wp)
            result.waypoint_index = waypoint_index + frac
            results.append(result)

            if not result.feasible:
                logger.warning(
                    f"Motion from {waypoint_index} to {waypoint_index + 1}: "
                    f"infeasible at {frac:.1%} - {result.reason}"
                )

        return results

    def get_path_summary(self, results: List[TraversalResult]) -> dict:
        """Summarize path check results.

        Returns:
            Dict with counts: total, feasible, infeasible, feasibility_pct
        """
        total = len(results)
        feasible_count = sum(1 for r in results if r.feasible)
        infeasible_count = total - feasible_count

        pct = (feasible_count / total * 100.0) if total > 0 else 0.0

        return {
            'total_points': total,
            'feasible': feasible_count,
            'infeasible': infeasible_count,
            'feasibility_pct': pct,
        }

    def report_path_check(self, results: List[TraversalResult]) -> str:
        """Generate human-readable path check report.

        Args:
            results: List of TraversalResult from check_path()

        Returns:
            Formatted report string
        """
        summary = self.get_path_summary(results)

        lines = [
            "=== Toolpath Feasibility Report ===",
            f"Total points: {summary['total_points']}",
            f"Feasible: {summary['feasible']}",
            f"Infeasible: {summary['infeasible']}",
            f"Feasibility: {summary['feasibility_pct']:.1f}%",
            "",
        ]

        # List infeasible points
        infeasible = [r for r in results if not r.feasible]
        if infeasible:
            lines.append("Infeasible points:")
            for r in infeasible[:10]:  # Show first 10
                lines.append(
                    f"  [{r.waypoint_index:.1f}] xy=({r.xy_mm[0]:.1f}, {r.xy_mm[1]:.1f}) "
                    f"z={r.z_mm:.1f} tilt={r.tilt_deg:.1f}° az={r.azimuth_deg:.1f}° → {r.reason}"
                )
            if len(infeasible) > 10:
                lines.append(f"  ... and {len(infeasible) - 10} more")
        else:
            lines.append("✓ All points are feasible!")

        return "\n".join(lines)
