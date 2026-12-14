"""Generate layered serpentine toolpaths for the calibration cube and STL meshes."""
from collections.abc import Sequence
from dataclasses import dataclass
import math

import numpy as np

from core.path import INFILL, PathPoint, PathSegment
from core.slicing import extrusion_math, triangle_index
from core.slicing.planar_infill import ScanRegion
from core.slicer import (
    MAX_BED_TILT_DEG, _densify_segments, _insert_travel_segments,
    _slice_contours, normalize_mesh_to_bed,
)

try:
    from .path_follower import FollowTarget
except ImportError:  # unittest discovery from this directory
    from path_follower import FollowTarget


CUBE_SIZE_MM = 100.0
_MAX_PLAN_SAMPLES = 500_000


def calibration_mesh():
    """Return a 10 mm cube centered in XY with its bottom on Z=0."""
    from trimesh.creation import box

    return normalize_mesh_to_bed(box(extents=(CUBE_SIZE_MM,) * 3))


def _step_count(span, step):
    if step < span / _MAX_PLAN_SAMPLES:
        raise ValueError('Túl sűrű a pálya mintavétele. Növeld a lépésközt.')
    return max(1, math.ceil(span / step)) if span > 0.0 else 0


def _inclusive_samples(start, stop, step, count):
    return tuple(start + index * step for index in range(count)) + (stop,)


def _layer_midplanes(bottom, top, height):
    for layer in range(_step_count(top - bottom, height)):
        lower_z = bottom + layer * height
        thickness = min(top, bottom + (layer + 1) * height) - lower_z
        yield layer, lower_z + thickness / 2.0, thickness


def _serpentine_row(row, points):
    return points[::-1] if row % 2 else points


class _CalibrationTargets(Sequence):
    """Index the Cartesian product without materializing repeated positions."""

    def __init__(self, positions, orientations):
        self._positions = positions
        normals = []
        for tilt_deg, azimuth_deg in orientations:
            tilt = math.radians(tilt_deg)
            azimuth = math.radians(azimuth_deg)
            normals.append((math.sin(tilt) * math.cos(azimuth),
                            math.sin(tilt) * math.sin(azimuth), math.cos(tilt)))
        self._normals = tuple(normals)

    def __len__(self):
        return len(self._positions) * len(self._normals)

    def __getitem__(self, index):
        indexes = range(len(self))
        if isinstance(index, slice):
            return tuple(self[sample] for sample in indexes[index])
        position_index, orientation_index = divmod(indexes[index], len(self._normals))
        point = self._positions[position_index]
        return FollowTarget(
            point.x, point.y, point.z, *self._normals[orientation_index],
            segment_kind='calibration', layer=point.layer,
            segment_id=f'calibration:{point.layer}', motion_type=INFILL,
            extruding=False)


@dataclass(frozen=True)
class CalibrationPath:
    segments: tuple[PathSegment, ...]
    targets: Sequence[FollowTarget]
    orientations: tuple[tuple[float, float], ...]

    @property
    def samples_per_point(self):
        return len(self.orientations)


def generate_calibration_path(mesh, *, layer_height=2.0, spacing_mm=2.0,
                              min_tilt_deg=0.0, max_tilt_deg=MAX_BED_TILT_DEG,
                              tilt_step_deg=15.0, azimuth_step_deg=45.0):
    """Slice the cube into planar rasters and sweep the full cone at each point.

    The tilt endpoints are sampled exactly. Each nonzero tilt is sampled at
    evenly spaced azimuths with a gap no larger than the requested azimuth step.
    Layer planes lie at the middle of each layer, including a shorter top layer.
    """
    steps = (layer_height, spacing_mm, tilt_step_deg, azimuth_step_deg)
    if any(not math.isfinite(step) or step <= 0.0 for step in steps):
        raise ValueError('A rétegmagasság és a lépésközök legyenek pozitívak.')
    if not 0.0 <= min_tilt_deg <= max_tilt_deg <= MAX_BED_TILT_DEG:
        raise ValueError(f'A teszttartomány 0–{MAX_BED_TILT_DEG:g}° közé essen.')
    if azimuth_step_deg > 120.0:
        raise ValueError('Az irányszög lépésköze legfeljebb 120° lehet.')

    (xmin, ymin, zmin), (xmax, ymax, zmax) = mesh.bounds
    widths = (xmax - xmin, ymax - ymin, zmax - zmin)
    if any(not math.isfinite(width) or width <= 0.0 for width in widths):
        raise ValueError('A tesztkockának véges, pozitív méretűnek kell lennie.')
    x_count = _step_count(widths[0], spacing_mm)
    y_count = _step_count(widths[1], spacing_mm)
    layer_count = _step_count(widths[2], layer_height)
    tilt_count = _step_count(max_tilt_deg - min_tilt_deg, tilt_step_deg) + 1
    azimuth_count = _step_count(360.0, azimuth_step_deg) if max_tilt_deg else 1
    zero_tilt_count = int(min_tilt_deg == 0.0)
    orientation_count = (tilt_count - zero_tilt_count) * azimuth_count + zero_tilt_count
    position_count = (x_count + 1) * (y_count + 1) * layer_count
    if max(position_count, orientation_count) > _MAX_PLAN_SAMPLES:
        raise ValueError('Túl sűrű a tesztkocka mintavétele. Növeld a lépésközt.')

    xs = _inclusive_samples(xmin, xmax, spacing_mm, x_count)
    ys = _inclusive_samples(ymin, ymax, spacing_mm, y_count)
    tilts = _inclusive_samples(min_tilt_deg, max_tilt_deg, tilt_step_deg, tilt_count - 1)
    azimuths = tuple(360.0 * index / azimuth_count for index in range(azimuth_count))
    orientations = tuple((tilt, azimuth) for tilt in tilts
                         for azimuth in ((0.0,) if tilt == 0.0 else azimuths))
    raster = tuple((x, y) for row, y in enumerate(ys)
                   for x in _serpentine_row(row, xs))

    positions = []
    segments = []
    for layer, z, _ in _layer_midplanes(zmin, zmax, layer_height):
        coordinates = _serpentine_row(layer, raster)
        points = tuple(PathPoint(layer, x, y, z) for x, y in coordinates)
        segments.append(PathSegment(
            'calibration', points, segment_id=f'calibration:{layer}',
            motion_type=INFILL, extruding=False))
        positions.extend(points)
    return CalibrationPath(tuple(segments),
                           _CalibrationTargets(tuple(positions), orientations),
                           orientations)


def _crossings(starts, ends, y):
    crosses = (starts[:, 1] > y) != (ends[:, 1] > y)
    first, second = starts[crosses], ends[crosses]
    return first[:, 0] + ((y - first[:, 1]) / (second[:, 1] - first[:, 1])
                          * (second[:, 0] - first[:, 0]))


def _section_islands(contours, tolerance):
    """Associate nested rings with the enclosing solid region."""
    rings = []
    for contour in contours:
        ring = np.asarray(contour, dtype=float)
        if np.linalg.norm(ring[0] - ring[-1]) > tolerance:
            raise ValueError('Nyitott STL-keresztmetszet. Javítsd a modell felületét.')
        local = ring - ring[0]
        area = np.sum(local[:-1, 0] * local[1:, 1] - local[:-1, 1] * local[1:, 0])
        if abs(area) > tolerance ** 2:
            rings.append((abs(area), ring.min(axis=0), ring.max(axis=0), ring))

    # Larger rings precede contained rings. The innermost enclosing ring
    # determines whether this boundary is a hole or starts a new island.
    islands, classified = [], []
    for _, lower, upper, ring in sorted(rings, key=lambda entry: -entry[0]):
        x, y = ring[0]
        depth, island = 0, None
        for parent, parent_low, parent_high, parent_depth, parent_island in reversed(classified):
            if (np.all(parent_low <= lower) and np.all(upper <= parent_high)
                    and np.count_nonzero(_crossings(parent[:-1], parent[1:], y) > x) % 2):
                depth, island = parent_depth + 1, parent_island
                break
        if depth % 2 == 0:
            island = []
            islands.append(island)
        island.append(ring)
        classified.append((ring, lower, upper, depth, island))
    return islands


def _raster_spans(rings, spacing, clearance, rotation, tolerance):
    """Clip horizontal scanlines to the shell and all of its holes."""
    center = rings[0][0]
    local = [(ring - center) @ rotation for ring in rings]
    points = np.concatenate(local)
    low, high = points[:, 1].min() + clearance, points[:, 1].max() - clearance
    if high - low <= tolerance:
        return []

    # TASK-MATH-05: even-odd region of the shell and its holes with an exact
    # Euclidean clearance (shared with the planar slicer); the previous shift of
    # each crossing along the row allowed c·|sin θ| at slanted edges and rows on
    # hole edges.
    region = ScanRegion(local, tolerance)
    rows = _step_count(high - low, spacing)
    start_y = (low + high) / 2.0
    if rows == 1:
        spacing = 0.0
    start_y -= (rows - 1) * spacing / 2.0
    spans = []
    for index in range(rows):
        y = start_y + index * spacing
        line = [np.array([[first, y], [second, y]])
                for first, second, _ in region.intervals(y, clearance)]
        for span in _serpentine_row(index, line):
            spans.append(_serpentine_row(index, span) @ rotation.T + center)
    return spans


def generate_mesh_raster_segments(mesh, *, layer_height=0.25, infill=20.0,
                                  infill_angle=0.0, path_step_mm=1.0,
                                  max_preview_points=_MAX_PLAN_SAMPLES,
                                  bed_tilt_deg=0.0, bed_rotation_deg=0.0,
                                  line_width=0.4, feed=1200.0,
                                  filament_diameter=1.75,
                                  cross_section_model=extrusion_math.DEFAULT_MODEL):
    """Slice closed mesh sections into perimeters and serpentine infill.

    ``infill_angle`` is in radians. The bed tilt and its down-slope azimuth
    are in degrees and become the constant upward target normal.
    """
    positive = (layer_height, path_step_mm, line_width, feed, filament_diameter)
    if any(not math.isfinite(value) or value <= 0 for value in positive):
        raise ValueError('A rétegmagasság és a pályaparaméterek legyenek pozitívak.')
    if (not 0 <= infill <= 100 or not 0 <= bed_tilt_deg < 90
            or not math.isfinite(infill_angle) or not math.isfinite(bed_rotation_deg)):
        raise ValueError('Érvénytelen kitöltési sűrűség vagy pályaszög.')
    if mesh is None or len(mesh.faces) == 0:
        raise ValueError('Az STL nem tartalmaz szeletelhető geometriát.')
    bounds = np.asarray(mesh.bounds, dtype=float)
    triangles = np.asarray(mesh.triangles, dtype=float)
    if (bounds.shape != (2, 3) or not np.isfinite(bounds).all()
            or not np.isfinite(triangles).all() or np.any(bounds[1] <= bounds[0])):
        raise ValueError('Az STL méretei legyenek végesek és pozitívak.')

    tolerance = max(float((bounds[1] - bounds[0]).max()) * 1e-7, 1e-8)
    plane_epsilon = tolerance * 0.1
    lower_z = triangles[:, :, 2].min(axis=1)
    upper_z = triangles[:, :, 2].max(axis=1)
    cosine, sine = math.cos(infill_angle), math.sin(infill_angle)
    rotation = np.array([[cosine, -sine], [sine, cosine]])
    tilt, azimuth = math.radians(bed_tilt_deg), math.radians(bed_rotation_deg)
    normal = (math.sin(tilt) * math.cos(azimuth), math.sin(tilt) * math.sin(azimuth),
              math.cos(tilt))
    # TASK-MATH-06: same technological quantity as the planar slicer (actual layer
    # thickness × width × path length / filament area), so the same kernel.
    sections = extrusion_math.CrossSectionCache(
        cross_section_model, line_width, filament_diameter,
        extrusion_math.z_rounding_allowance(bounds[0, 2], bounds[1, 2]))
    spacing = line_width * 100.0 / infill if infill else None
    extrusion, segments = 0.0, []
    point_count = 0
    layers = list(_layer_midplanes(bounds[0, 2], bounds[1, 2], layer_height))
    # TASK-MATH-08: exact batched Z-interval candidates (same comparisons, source order).
    candidates = triangle_index.ZIntervalIndex(
        lower_z, upper_z, [z - plane_epsilon for _, z, _ in layers],
        [z + plane_epsilon for _, z, _ in layers])
    for query, (layer, z, thickness) in enumerate(layers):
        contours = _slice_contours(triangles[candidates.candidates(query)], z, tolerance)
        perimeters, infill_paths = [], []
        for island, rings in enumerate(_section_islands(contours, tolerance)):
            perimeters.extend(('external_perimeter', island, ring) for ring in rings)
            if spacing is not None:
                spans = _raster_spans(rings, spacing, line_width, rotation, tolerance)
                infill_paths.extend(('infill', island, _serpentine_row(layer, span))
                                    for span in _serpentine_row(layer, spans))
        if perimeters or infill_paths:
            try:
                section = sections.section(thickness)
            except extrusion_math.ExtrusionModelError as exc:
                exc.diagnostics.update(layer=layer, slice_z_mm=z)
                raise
        for kind, island, coordinates in perimeters + infill_paths:
            points = []
            for index, (x, y) in enumerate(coordinates):
                if index:
                    distance = math.dist(coordinates[index - 1], (x, y))
                    sections.filament_calls += 1
                    extrusion += section.filament_mm(distance)
                    point_count += max(1, math.ceil(distance / path_step_mm))
                points.append(PathPoint(layer, float(x), float(y), float(z),
                                        *normal, extrusion, feed))
            if segments:
                previous, first = segments[-1].points[-1], points[0]
                gap = math.dist((previous.x, previous.y, previous.z), (first.x, first.y, first.z))
                if gap > 1e-9:
                    point_count += 1 + math.ceil(gap / path_step_mm)
            point_count += 1
            if max_preview_points is not None and point_count > max_preview_points:
                raise ValueError('A pálya túl nagy. Növeld a rétegmagasságot vagy csökkentsd a kitöltést.')
            segments.append(PathSegment(kind, points, island_id=island, layer_id=layer,
                                        extrusion_model=cross_section_model))
    if not segments:
        raise ValueError('Az STL adott rétegmagassággal nem ad zárt kontúrt.')
    return _densify_segments(_insert_travel_segments(segments), max_step=path_step_mm)
