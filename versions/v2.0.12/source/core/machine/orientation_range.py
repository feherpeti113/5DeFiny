"""Sparse acceptance intervals for build-plate orientations."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import List, Optional, Tuple, Dict, Any
import math

import numpy as np

_ANGLE_ROUNDOFF_DEG = 1e-9


def _on_tilt_grid(tilt: float, step: float) -> bool:
    return (0.0 <= tilt < 90.0
            and abs(tilt - round(tilt / step) * step) <= _ANGLE_ROUNDOFF_DEG)


@dataclass
class OrientationRange:
    """Single feasibility interval at a fixed azimuth angle.

    Represents: at azimuth_deg, tilts in [tilt_min_deg, tilt_max_deg] are ALLOWED.
    """
    azimuth_deg: float
    tilt_min_deg: float
    tilt_max_deg: float

    # Status of this range
    status: str  # ALLOWED, FORBIDDEN, UNREACHABLE, UNKNOWN

    # Diagnostic info
    reason: Optional[str] = None  # e.g., "head_collision", "z3_limit", etc.
    min_distance_mm: Optional[float] = None  # Minimum clearance in this range
    tilt_step_deg: Optional[float] = None

    def contains(self, tilt_deg: float) -> bool:
        """Check if tilt angle is in this allowed range."""
        return (self.status == 'ALLOWED'
                and self.tilt_min_deg - _ANGLE_ROUNDOFF_DEG <= tilt_deg
                <= self.tilt_max_deg + _ANGLE_ROUNDOFF_DEG
                and (self.tilt_step_deg is None or _on_tilt_grid(tilt_deg, self.tilt_step_deg)))

    def distance_to_tilt(self, tilt_deg: float) -> float:
        """Distance from tilt to the closest represented angle (degrees)."""
        nearest = max(self.tilt_min_deg, min(tilt_deg, self.tilt_max_deg))
        if self.tilt_step_deg is not None:
            step = self.tilt_step_deg
            nearest = round(nearest / step) * step
        return abs(tilt_deg - nearest)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for storage."""
        data = {
            'azimuth': self.azimuth_deg,
            'tilt_min': self.tilt_min_deg,
            'tilt_max': self.tilt_max_deg,
            'status': self.status,
            'reason': self.reason,
            'distance': self.min_distance_mm,
        }
        if self.tilt_step_deg is not None:
            data['tilt_step_deg'] = self.tilt_step_deg
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> OrientationRange:
        """Deserialize from dict."""
        return cls(
            azimuth_deg=data['azimuth'],
            tilt_min_deg=data['tilt_min'],
            tilt_max_deg=data['tilt_max'],
            status=data['status'],
            reason=data.get('reason'),
            min_distance_mm=data.get('distance'),
            tilt_step_deg=data.get('tilt_step_deg'),
        )


@dataclass
class OrientationMap:
    """Full orientation feasibility map for one mesh point.

    Sparse representation: list of ranges at different azimuths.
    May have gaps (forbidden orientations) or multiple allowed ranges per azimuth.
    """
    local_xyz: Tuple[float, float, float]
    ranges: List[OrientationRange] = field(default_factory=list)

    # Metadata
    config_hash: Optional[str] = None
    created_utc: str = ""
    tilt_step_deg: Optional[float] = None
    collision_checked: bool = False

    def __post_init__(self):
        step = self.tilt_step_deg
        if step is not None and (not math.isfinite(step) or step <= 0.0):
            raise ValueError('Orientation map tilt step must be finite and positive.')

    def add_range(self, range_: OrientationRange) -> None:
        """Add a feasibility range; keep sorted by azimuth."""
        if self.tilt_step_deg is not None and range_.tilt_step_deg != self.tilt_step_deg:
            range_ = replace(range_, tilt_step_deg=self.tilt_step_deg)
        self.ranges.append(range_)
        self.ranges.sort(key=lambda r: r.azimuth_deg)

    def is_feasible(self, tilt_deg: float, azimuth_deg: float, tolerance_deg: float = 0.5) -> bool:
        """Check one orientation against the accepted intervals."""
        return self.accepts_interval(tilt_deg, tilt_deg, azimuth_deg, tolerance_deg)

    def accepts_interval(self, tilt_min_deg: float, tilt_max_deg: float,
                         azimuth_deg: float, tolerance_deg: float = 0.5) -> bool:
        """Check a complete interval at one azimuth.

        Sampled maps cover multiples of ``tilt_step_deg`` only. Both endpoints
        must be on that grid, and the azimuth must have been tested.
        """
        if not all(math.isfinite(angle) for angle in (tilt_min_deg, tilt_max_deg, azimuth_deg)):
            return False
        if tilt_min_deg > tilt_max_deg:
            return False
        azimuth_tolerance = tolerance_deg
        if self.tilt_step_deg is not None:
            step = self.tilt_step_deg
            if not (_on_tilt_grid(tilt_min_deg, step) and _on_tilt_grid(tilt_max_deg, step)):
                return False
            azimuth_tolerance = _ANGLE_ROUNDOFF_DEG
        return any(
            interval.contains(tilt_min_deg) and interval.contains(tilt_max_deg)
            and (tilt_min_deg == tilt_max_deg == 0.0
                 or self._azimuth_distance(interval.azimuth_deg, azimuth_deg) <= azimuth_tolerance)
            for interval in self.ranges
        )

    @staticmethod
    def _azimuth_distance(first: float, second: float) -> float:
        return abs((first - second + 180.0) % 360.0 - 180.0)

    def get_closest_feasible(self, target_tilt_deg: float,
                           target_azimuth_deg: float) -> Optional[OrientationRange]:
        """Find closest feasible orientation to target.

        Returns:
            Nearest allowed range, or None if no feasible orientation exists
        """
        if not self.ranges:
            return None

        best_range = None
        best_distance = float('inf')

        for range_ in self.ranges:
            if range_.status != "ALLOWED":
                continue

            # Azimuth distance
            az_diff = self._azimuth_distance(range_.azimuth_deg, target_azimuth_deg)

            tilt_diff = range_.distance_to_tilt(target_tilt_deg)

            # Combined distance (weighted: tilt 2× more important)
            distance = tilt_diff * 2.0 + az_diff

            if distance < best_distance:
                best_distance = distance
                best_range = range_

        return best_range

    def get_allowed_range_at_azimuth(self, azimuth_deg: float,
                                     tolerance_deg: float = 0.5) -> Optional[Tuple[float, float]]:
        """Get allowed tilt range [min, max] at this azimuth.

        Returns:
            (tilt_min, tilt_max) or None if none found
        """
        if self.tilt_step_deg is not None:
            tolerance_deg = _ANGLE_ROUNDOFF_DEG
        for range_ in self.ranges:
            if range_.status != "ALLOWED":
                continue

            az_diff = self._azimuth_distance(range_.azimuth_deg, azimuth_deg)

            if az_diff <= tolerance_deg:
                return (range_.tilt_min_deg, range_.tilt_max_deg)

        return None

    def point_count_summary(self) -> Dict[str, int]:
        """Count ranges by status."""
        summary = {}
        for range_ in self.ranges:
            status = range_.status
            summary[status] = summary.get(status, 0) + 1
        return summary

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for storage."""
        data = {
            'xyz': list(self.local_xyz),
            'config_hash': self.config_hash,
            'timestamp': self.created_utc,
        }
        if self.tilt_step_deg is not None:
            data['tilt_step_deg'] = self.tilt_step_deg
            data['collision_checked'] = self.collision_checked
            if all(r.status == 'ALLOWED' and r.reason is None and r.min_distance_mm is None
                   for r in self.ranges):
                data['accepted'] = [[r.azimuth_deg, r.tilt_min_deg, r.tilt_max_deg]
                                    for r in self.ranges]
                return data
        data['ranges'] = [r.to_dict() for r in self.ranges]
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> OrientationMap:
        """Deserialize from dict."""
        xyz = tuple(data['xyz'])
        omap = cls(
            local_xyz=xyz,
            config_hash=data.get('config_hash'),
            created_utc=data.get('timestamp', ''),
            tilt_step_deg=data.get('tilt_step_deg'),
            collision_checked=data.get('collision_checked', False),
        )

        for item in data.get('ranges', ()):
            omap.add_range(OrientationRange.from_dict(item))
        for az, low, high in data.get('accepted', ()):
            omap.add_range(OrientationRange(az, low, high, 'ALLOWED'))

        return omap


class AdaptiveOrientationSampler:
    """Angular grid used for acceptance interval maps."""

    tilt_step_deg = 5.0
    azimuth_step_deg = 30.0

    def __init__(self, tolerance_deg: float = 0.5):
        """Initialize sampler.

        Args:
            tolerance_deg: Convergence threshold for refinement
        """
        self.tolerance_deg = tolerance_deg

    def angle_grid(self, max_tilt_deg):
        """Return the sampled azimuths and tilts at or below the profile cap."""
        if not 0.0 <= max_tilt_deg < 90.0:
            raise ValueError('Orientation map maximum tilt must be in [0, 90) degrees.')
        azimuths = np.arange(0.0, 360.0, self.azimuth_step_deg).tolist()
        count = math.floor(max_tilt_deg / self.tilt_step_deg)
        tilts = [index * self.tilt_step_deg for index in range(count + 1)]
        return azimuths, tilts

    def sample_coarse(self) -> List[Tuple[float, float]]:
        """Return the historical coarse-angle grid."""
        azimuths, tilts = self.angle_grid(25.0)
        return [(azimuth, tilt) for azimuth in azimuths for tilt in tilts]

    def refine_at_boundary(self, az: float, tilt_min: float, tilt_max: float,
                          evaluator) -> List[Tuple[float, float, bool]]:
        """Bisect tilt range to find precise boundary.

        Args:
            az: Azimuth angle
            tilt_min: Lower tilt bound
            tilt_max: Upper tilt bound
            evaluator: Function(az, tilt) -> bool (feasible?)

        Returns:
            List of (tilt, is_feasible) samples with refined boundaries
        """
        samples = []

        # Bisect to find boundary
        for _ in range(5):  # 5 bisections ≈ ±0.1° precision
            mid = (tilt_min + tilt_max) / 2.0
            mid_feasible = evaluator(az, mid)
            samples.append((mid, mid_feasible))

            # Adjust bounds based on feasibility
            if mid_feasible:
                tilt_min = mid  # Feasible; search higher
            else:
                tilt_max = mid  # Infeasible; search lower

        return samples

    def sample_adaptive(self, local_xyz: np.ndarray, mesh_limits,
                       progress_callback=None) -> OrientationMap:
        """Return an acceptance interval map through the mesh-limits API."""
        return mesh_limits.get_orientation_map(local_xyz, progress_callback)
