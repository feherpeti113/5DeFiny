"""Planar mesh slicing for the CSV-only first architecture."""
import math
from dataclasses import replace
from fractions import Fraction
from functools import lru_cache
from itertools import combinations

import numpy as np

from core.path import PathPoint, PathSegment, analyze_mesh, require_triangles
from core.slicing import extrusion_math
from core.slicing import planar_infill as _planar_infill
from core.slicing.planar_contours import ContourTopologyError, connect_segments as _connect_segments
from core.slicing import seam_selection as _seam
from core.slicing import triangle_index as _triangle_index
from core.slicing import point_grid as _point_grid
from core.slicing import perimeter_offset as _perimeter_offset


# The first layer is intentionally dense and is not controlled by the UI
# infill parameter.  97.5% is the midpoint of the requested 95-100% range.
FIRST_LAYER_INFILL_PERCENT = 97.5
MIN_LAYER_OVERLAP = 0.60
MAX_LAYER_SHIFT = 2.0
PATH_FOLLOW_STEP_MM = 0.25
MAX_TOOL_TILT_DEG = 45.0
MAX_BED_TILT_DEG = 45.0
LOCAL_PLANE_POINT_COUNT = 6
# Default second-layer test tilt. A 20° case is requested explicitly.
FIXED_TOOL_TILT_DEG = 5.0
# The current technology trial intentionally tilts only the second layer.
# Callers can opt in to additional layers once their geometry is validated.
DEFAULT_ORIENTATION_LAYERS = (1,)
# TASK-MATH-10 perimeter placement. BOUNDARY_V0 (default, legacy): the perimeter
# centreline is the material boundary. HALF_WIDTH_INSET_V1 (opt-in): centreline inset
# by line_width/2 into material (perimeter_offset.offset_rings); infill keeps its
# line_width clearance from that centreline, so the bead footprints only touch.
PERIMETER_BOUNDARY = 'BOUNDARY_V0'
PERIMETER_HALF_WIDTH_INSET = 'HALF_WIDTH_INSET_V1'
PERIMETER_PLACEMENTS = (PERIMETER_BOUNDARY, PERIMETER_HALF_WIDTH_INSET)
# TASK-MATH-11B second-layer alignment policy (model frame = sliced mesh coordinates;
# bed frame = their rigid-tilt projection, used only for diagnostics).
# GEOMETRY_PRESERVING_V1 (default): no layer is translated in the model frame; tool axes
# as before; support is measured and reported, never repaired. LEGACY_VERTEX_SHIFT_V0
# (explicit opt-in): the pre-11B heuristic (51 shifts, vertex coverage, first maximum,
# |s| <= 2 mm). It translates layer 1, can break the HALF_WIDTH_INSET_V1 inset and is
# not geometry-certified.
ALIGNMENT_GEOMETRY_PRESERVING = 'GEOMETRY_PRESERVING_V1'
ALIGNMENT_LEGACY_VERTEX_SHIFT = 'LEGACY_VERTEX_SHIFT_V0'
ALIGNMENT_POLICIES = (ALIGNMENT_GEOMETRY_PRESERVING, ALIGNMENT_LEGACY_VERTEX_SHIFT)
SUPPORT_METRIC_VERSION = 'ARC_LENGTH_SEGMENT_COVERAGE_V1'


def normalize_mesh_to_bed(mesh):
    """Return a copy whose lowest point lies on the Z=0 plane."""
    require_triangles(mesh)
    normalized = mesh.copy()
    normalized.apply_translation([0.0, 0.0, -float(normalized.bounds[0, 2])])
    return normalized


def _plane_triangle_segment(triangle, z, plane_epsilon):
    """Return the cut and its source edge when two triangle vertices touch the plane."""
    distances = triangle[:, 2] - z
    touching = np.abs(distances) <= plane_epsilon
    points = []
    used_vertices = set()
    for i, j in ((0, 1), (1, 2), (2, 0)):
        a, b = distances[i], distances[j]
        if touching[i] and touching[j]:
            continue
        if touching[i] or touching[j]:
            vertex = i if touching[i] else j
            if vertex not in used_vertices:
                points.append(triangle[vertex, :2])
                used_vertices.add(vertex)
        elif (a < 0.0 < b) or (b < 0.0 < a):
            first, second = triangle[i], triangle[j]
            points.append((first + a / (a - b) * (second - first))[:2])
    if len(points) != 2:
        return None
    source = None
    if np.count_nonzero(touching) == 2:
        edge = tuple(sorted(tuple(vertex) for vertex in triangle[touching]))
        opposite = int(np.flatnonzero(~touching)[0])
        source = edge, tuple(triangle[opposite]), distances[opposite] > 0.0
    return tuple(points), source


def _slice_contours(triangles, z, tolerance, *, plane_epsilon=None, layer=None,
                    diagnostic_z=None, preserve_order=True, section_normalization=None):
    """Validated rings of one section.

    ``preserve_order=True`` (legacy, used by the calibration raster) keeps the source
    seam and traversal direction of the mesh. ``False`` returns the geometric form of
    ``connect_segments``: outer rings CCW, holes CW; the planar slicer then selects
    seams with ``core.slicing.seam_selection`` (TASK-MATH-07).

    ``section_normalization`` (GEOMETRY-REPAIR-01, opt-in; None = unchanged): a
    ``core.slicing.geometry_normalization.SectionNormalizer``. It may only reclassify
    sub-tolerance cuts as point events before the unchanged ``connect_segments``
    validation, and records every such event with its deviation. A normalizer with
    ``wants_segment_faces`` (GEOMETRY-REPAIR-02 ``RobustSectionNormalizer``) also receives
    ``triangles`` and the triangle index of every kept cut, to orient the cuts by the mesh.
    """
    xy_epsilon = tolerance * 0.1
    if plane_epsilon is None:
        plane_epsilon = xy_epsilon
    event_limit = (xy_epsilon if section_normalization is None
                   else section_normalization.point_event_limit(tolerance, xy_epsilon))
    segment_faces = [] if getattr(section_normalization, 'wants_segment_faces', False) else None
    segments, point_events, source_edges = [], [], {}
    for face_index, triangle in enumerate(triangles):
        section = _plane_triangle_segment(triangle, z, plane_epsilon)
        if section is None:
            continue
        segment, source = section
        span = math.dist(*segment)
        if source is None and 0.0 < span <= event_limit:
            point_events.append(segment)
            continue
        if source is not None and span > 0.0:
            edge, opposite, positive_side = source
            source_edges.setdefault(edge, []).append((len(segments), opposite, positive_side))
        segments.append(segment)
        if segment_faces is not None:
            segment_faces.append(face_index)

    # Two distinct faces on opposite sides contribute one common cut. Faces
    # on the same side touch the plane along the edge without crossing it.
    # Repeated faces and non-manifold incidences remain visible to the graph.
    repeated_cuts = set()
    for incident in source_edges.values():
        if len(incident) == 2:
            (first, v0, side0), (second, v1, side1) = incident
            if v0 != v1:
                repeated_cuts.add(second)
                if side0 == side1:
                    repeated_cuts.add(first)
    if section_normalization is not None:
        extra = {} if segment_faces is None else {
            'triangles': triangles,
            'segment_faces': [face for index, face in enumerate(segment_faces)
                              if index not in repeated_cuts]}
        return section_normalization.connect(
            [segment for index, segment in enumerate(segments) if index not in repeated_cuts],
            point_events, tolerance, xy_epsilon, layer=layer,
            slice_z=z if diagnostic_z is None else diagnostic_z, preserve_order=preserve_order,
            **extra)
    return _connect_segments(
        (segment for index, segment in enumerate(segments) if index not in repeated_cuts),
        tolerance, layer=layer, slice_z=z if diagnostic_z is None else diagnostic_z,
        point_events=point_events, preserve_order=preserve_order)


def _infill_lines(contours, bounds, spacing, tolerance, angle=0.0,
                  boundary_clearance=0.0, return_island_ids=False, *, validate=False,
                  stats=None):
    """Infill lines of one layer, clipped to the even-odd region of all contours.

    TASK-MATH-05: holes, cavities and nested islands are subtracted and the margin
    is an exact Euclidean inset (see ``core.slicing.planar_infill``). The previous
    version filled every contour on its own, so the fill of an outer contour ran
    through its holes and every hole was filled again. The contours given by
    ``_slice_contours`` were already validated by ``connect_segments`` with the same
    tolerance, hence ``validate=False`` here.
    """
    return _planar_infill.infill_lines(
        contours, bounds, spacing, tolerance, angle, boundary_clearance,
        return_island_ids, validate=validate, stats=stats)


def _segment_points(segments, layer, kind='external_perimeter'):
    return [point for segment in segments if segment.kind == kind
            for point in segment.points if point.layer == layer]


def _point_coverage_xy(current, support, radius):
    """Return the fraction of XY points supported within ``radius``.

    TASK-MATH-09: uniform-grid candidate search with the original exact predicate
    ``fl(dx² + dy²) <= fl(r²)``; bitwise equal to the former all-pairs block search
    (kept as ``point_grid.coverage_exhaustive``, used below ``GRID_MIN_PAIRS`` and as
    the fallback).
    """
    return _point_grid.coverage(current, support, radius)


def _project_bed_xy(points, tilt_deg=0.0, rotation_deg=0.0):
    """Project local points onto XY after a rigid table tilt.

    The table rotation is kept at zero by the current optimizer.  Supporting
    it here keeps the overlap metric consistent with the TriPointBed model and
    makes the helper useful to callers that already have a bed rotation.
    """
    if len(points) == 0:
        return np.empty((0, 2), dtype=float)
    xy = np.asarray([[point.x, point.y] for point in points], dtype=float)
    z = np.asarray([point.z for point in points], dtype=float)
    return _project_bed_xy_arrays(xy, z, tilt_deg, rotation_deg)


def _project_bed_xy_arrays(xy, z, tilt_deg=0.0, rotation_deg=0.0):
    """Array form of ``_project_bed_xy``: (N, 2) float64 XY and (N,) Z, same operations."""
    tilt = math.radians(float(tilt_deg))
    rotation = math.radians(float(rotation_deg))
    direction = np.array([math.cos(rotation), math.sin(rotation)], dtype=float)
    along = xy @ direction
    across = xy - along[:, None] * direction
    projected_along = along * math.cos(tilt) + z * math.sin(tilt)
    return across + projected_along[:, None] * direction


def measure_layer_overlap(segments, line_width=0.4, bed_tilt_deg=0.0,
                          bed_rotation_deg=0.0):
    """Measure layer-one contour support after a rigid table tilt.

    The result is a fraction from 0 to 1.  It compares generated external
    perimeter points from layers zero and one in their projected bed frame.
    """
    if line_width <= 0:
        raise ValueError('Invalid line width')
    previous = _segment_points(segments, 0)
    current = _segment_points(segments, 1)
    if not previous or not current:
        return 0.0
    return _point_coverage_xy(
        _project_bed_xy(current, bed_tilt_deg, bed_rotation_deg),
        _project_bed_xy(previous, bed_tilt_deg, bed_rotation_deg),
        max(float(line_width), 1e-6))


def _densify_segments(segments, max_step=PATH_FOLLOW_STEP_MM):
    """Split long moves into small, visually inspectable path steps."""
    dense_segments = []
    for segment in segments:
        if not segment.points:
            dense_segments.append(segment)
            continue
        dense_points = [segment.points[0]]
        for first, second in zip(segment.points, segment.points[1:]):
            start = np.array([first.x, first.y, first.z], dtype=float)
            end = np.array([second.x, second.y, second.z], dtype=float)
            distance = float(np.linalg.norm(end - start))
            steps = max(1, int(math.ceil(distance / max_step)))
            first_normal = np.array([first.nx, first.ny, first.nz], dtype=float)
            second_normal = np.array([second.nx, second.ny, second.nz], dtype=float)
            for step in range(1, steps):
                ratio = step / steps
                position = start + (end - start) * ratio
                normal = first_normal + (second_normal - first_normal) * ratio
                normal /= max(float(np.linalg.norm(normal)), 1e-12)
                dense_points.append(PathPoint(
                    first.layer, float(position[0]), float(position[1]),
                    float(position[2]), float(normal[0]), float(normal[1]),
                    float(normal[2]),
                    float(first.e + (second.e - first.e) * ratio),
                    float(first.f + (second.f - first.f) * ratio)))
            dense_points.append(second)
        dense_segments.append(segment.with_points(dense_points))
    return dense_segments


def _local_triangle(points, index, max_points=LOCAL_PLANE_POINT_COUNT):
    """Find the largest non-collinear triangle containing the current point."""
    half_before = max_points // 3
    start = max(0, index - half_before)
    end = min(len(points), start + max_points)
    start = max(0, end - max_points)
    window = list(range(start, end))
    if index not in window:
        return None
    candidates = [combo for combo in combinations(window, 3)
                  if index in combo]
    straddling = [combo for combo in candidates
                  if any(value < index for value in combo)
                  and any(value > index for value in combo)]
    if straddling:
        candidates = straddling
    best, best_area = None, 0.0
    for first, second, third in candidates:
        a = np.array([points[first].x, points[first].y, points[first].z],
                     dtype=float)
        b = np.array([points[second].x, points[second].y, points[second].z],
                     dtype=float)
        c = np.array([points[third].x, points[third].y, points[third].z],
                     dtype=float)
        area = float(np.linalg.norm(np.cross(b - a, c - a)))
        if area > best_area:
            best, best_area = (first, second, third), area
    return best


def _triangle_tool_axis(points, index, last_azimuth=0.0,
                        tool_tilt_deg=FIXED_TOOL_TILT_DEG):
    """Aim a fixed-tilt head from the edge point to the triangle centroid."""
    triangle = _local_triangle(points, index)
    azimuth = last_azimuth
    if triangle is not None:
        first, second, third = triangle
        triangle_points = np.array([
            [points[first].x, points[first].y],
            [points[second].x, points[second].y],
            [points[third].x, points[third].y],
        ], dtype=float)
        centroid = triangle_points.mean(axis=0)
        current = np.array([points[index].x, points[index].y], dtype=float)
        to_centroid = centroid - current
        if float(np.linalg.norm(to_centroid)) > 1e-9:
            azimuth = math.atan2(to_centroid[1], to_centroid[0])

    tilt = math.radians(tool_tilt_deg)
    normal = np.array([math.sin(tilt) * math.cos(azimuth),
                       math.sin(tilt) * math.sin(azimuth),
                       math.cos(tilt)], dtype=float)
    return normal, azimuth


@lru_cache(maxsize=None)
def _triangle_pattern(offset, size):
    """``_local_triangle`` candidates for window ``range(size)`` and index ``offset``."""
    candidates = [combo for combo in combinations(range(size), 3) if offset in combo]
    straddling = [combo for combo in candidates
                  if any(value < offset for value in combo)
                  and any(value > offset for value in combo)]
    return tuple(straddling or candidates)


_AXIS_CHUNK_POINTS = 2048           # bounds the vectorised triangle arrays (memory only)


def _segment_tool_axes(points, last_azimuth, tool_tilt_deg,
                       max_points=LOCAL_PLANE_POINT_COUNT):
    """``_triangle_tool_axis`` for every point of one segment (TASK-MATH-11).

    Same triangles in the same order (``_triangle_pattern`` = ``_local_triangle``), same
    operations: the edge vectors ``b - a``, ``c - a`` and ``np.cross`` are element-wise
    IEEE operations, so one vectorised pass gives every row bitwise; each area is
    ``np.linalg.norm`` of its row and the strict ``>`` scan from 0.0 keeps the first
    largest triangle. The centroid/azimuth/normal of the chosen triangle use the
    reference expressions unchanged. Returns the ``(nx, ny, nz)`` floats and the last
    azimuth.
    """
    count = len(points)
    half_before = max_points // 3
    coords = np.array([[point.x, point.y, point.z] for point in points], dtype=float)
    tilt = math.radians(tool_tilt_deg)
    normals = []
    azimuth = last_azimuth
    for chunk in range(0, count, _AXIS_CHUNK_POINTS):
        stop = min(count, chunk + _AXIS_CHUNK_POINTS)
        first, second, third, spans = [], [], [], []
        for index in range(chunk, stop):
            start = max(0, index - half_before)
            end = min(count, start + max_points)
            start = max(0, end - max_points)
            begin = len(first)
            if start <= index < end:
                for a, b, c in _triangle_pattern(index - start, end - start):
                    first.append(start + a)
                    second.append(start + b)
                    third.append(start + c)
            spans.append((begin, len(first)))
        if first:
            base = coords[first]
            cross = np.cross(coords[second] - base, coords[third] - base)
            areas = [float(np.linalg.norm(row)) for row in cross]
        for index, (begin, end) in zip(range(chunk, stop), spans):
            best, best_area = None, 0.0
            for k in range(begin, end):
                if areas[k] > best_area:
                    best, best_area = k, areas[k]
            if best is not None:
                triangle_points = np.array([
                    [points[first[best]].x, points[first[best]].y],
                    [points[second[best]].x, points[second[best]].y],
                    [points[third[best]].x, points[third[best]].y],
                ], dtype=float)
                centroid = triangle_points.mean(axis=0)
                current = np.array([points[index].x, points[index].y], dtype=float)
                to_centroid = centroid - current
                if float(np.linalg.norm(to_centroid)) > 1e-9:
                    azimuth = math.atan2(to_centroid[1], to_centroid[0])
            normals.append((math.sin(tilt) * math.cos(azimuth),
                            math.sin(tilt) * math.sin(azimuth),
                            math.cos(tilt)))
    return normals, azimuth


def _apply_triangle_tool_axes(
        segments, tool_tilt_deg=FIXED_TOOL_TILT_DEG,
        orientation_layers=DEFAULT_ORIENTATION_LAYERS):
    """Apply geometry-derived axes to explicitly selected layers.

    TASK-MATH-11: per segment through ``_segment_tool_axes`` (bitwise the per-point
    ``_triangle_tool_axis`` chain, which stays as the reference).
    """
    orientation_layers = frozenset(int(layer) for layer in orientation_layers)
    result = []
    # Keep the last valid azimuth across segment boundaries as requested.
    last_azimuth = 0.0
    for segment in segments:
        points = list(segment.points)
        if segment.points and segment.points[0].layer in orientation_layers:
            normals, last_azimuth = _segment_tool_axes(points, last_azimuth, tool_tilt_deg)
            points = [replace(point, nx=nx, ny=ny, nz=nz)
                      for point, (nx, ny, nz) in zip(points, normals)]
        result.append(segment.with_points(points))
    return result


def _second_layer_shift_candidates(previous, current):
    """Ordered shift candidates; the order is the tie rule (first maximum wins)."""
    previous_center = np.mean([[point.x, point.y] for point in previous], axis=0)
    current_center = np.mean([[point.x, point.y] for point in current], axis=0)
    center_shift = previous_center - current_center
    shift_length = float(np.linalg.norm(center_shift))
    if shift_length > MAX_LAYER_SHIFT:
        center_shift *= MAX_LAYER_SHIFT / shift_length

    candidates = [np.array([0.0, 0.0]), center_shift]
    for x in np.linspace(-MAX_LAYER_SHIFT, MAX_LAYER_SHIFT, 9):
        for y in np.linspace(-MAX_LAYER_SHIFT, MAX_LAYER_SHIFT, 9):
            candidate = np.array([x, y], dtype=float)
            if np.linalg.norm(candidate) <= MAX_LAYER_SHIFT + 1e-9:
                candidates.append(candidate)
    return candidates


class _ShiftScorer:
    """Support of shifted layer-two points on one fixed support set (TASK-MATH-11).

    The support (layer one projected in the bed frame), the radius and the frame are the
    same for every candidate of one ``_align_second_layer`` call, so one
    ``point_grid.SupportGrid`` (private copy of the support) serves all of them; it lives
    only for that call. Dispatch as ``point_grid.coverage``: exhaustive below
    ``GRID_MIN_PAIRS``, grid otherwise (bitwise equal, TASK-MATH-09). A candidate is
    scored on arrays: ``xy + shift`` is the same IEEE addition as the former
    ``replace(point, x=point.x + shift[0], …)``, followed by the same projection.
    """

    def __init__(self, current, support_xy, radius, tilt_deg, rotation_deg):
        self.xy = np.asarray([[point.x, point.y] for point in current], dtype=float)
        self.z = np.asarray([point.z for point in current], dtype=float)
        self.support, self.radius = support_xy, radius
        self.tilt_deg, self.rotation_deg = tilt_deg, rotation_deg
        self.exhaustive = len(self.xy) * len(support_xy) < _point_grid.GRID_MIN_PAIRS
        self.index = None
        self.evaluated = 0

    def coverage(self, projected):
        self.evaluated += 1
        if self.exhaustive:
            return _point_grid.coverage_exhaustive(projected, self.support, self.radius)
        if self.index is None:
            self.index = _point_grid.SupportGrid(self.support, self.radius)
        return self.index.coverage(projected)

    def score(self, shift):
        return self.coverage(_project_bed_xy_arrays(
            self.xy + shift, self.z, self.tilt_deg, self.rotation_deg))


def _best_shift(candidates, scorer):
    """``max(candidates, key=score)`` with an exact stop at the bound 1.0.

    Ties keep the first maximum (as ``max``). A score is ``supported / len(current)``,
    never above 1.0, so after the first 1.0 no later candidate can be strictly greater
    and the winner cannot change: the remaining evaluations are skipped, not ranked
    approximately. Returns ``(index, score)``.
    """
    best_index, best_score = 0, None
    for index, shift in enumerate(candidates):
        score = scorer.score(shift)
        if best_score is None or score > best_score:
            best_index, best_score = index, score
            if score >= 1.0:
                break
    return best_index, best_score


def _inset_shift_audit(shift, offset_mm):
    """What the second-layer shift does to the ``HALF_WIDTH_INSET_V1`` contract (M11).

    The shift translates all of layer 1 after the inset: distances inside the layer
    (perimeter–infill clearance, lengths, E) are kept, the distance to the layer's own
    material boundary is not. A centreline point ≥ d inside is only guaranteed to be
    ≥ d − |s| inside (negative: it may lie outside). Reported, never repaired.
    """
    norm = math.hypot(shift[0], shift[1])
    return {'shift_mm': (float(shift[0]), float(shift[1])), 'shift_norm_mm': norm,
            'centreline_inset_lower_bound_mm': float(offset_mm) - norm,
            'status': 'INSET_PRESERVED' if norm == 0.0 else 'INSET_NOT_GUARANTEED'}


def _align_second_layer(segments, line_width, bed_tilt_deg=0.0,
                        bed_rotation_deg=0.0,
                        tool_tilt_deg=FIXED_TOOL_TILT_DEG,
                        orientation_layers=DEFAULT_ORIENTATION_LAYERS):
    """Align layer two to layer one and annotate the adjusted head angles.

    TASK-MATH-11: unchanged candidates, objective and tie rule; candidates are scored on
    arrays with one support index (``_ShiftScorer``, ``_best_shift``), and PathPoints and
    tool axes are materialised once, for the winner only.
    """
    if orientation_layers is None:
        orientation_layers = DEFAULT_ORIENTATION_LAYERS
    orientation_layers = tuple(sorted({int(layer) for layer in orientation_layers}))
    previous = _segment_points(segments, 0)
    current = _segment_points(segments, 1)
    if not previous or not current:
        return segments, {
            'overlap': 0.0, 'original_overlap': 0.0,
            'shift': (0.0, 0.0), 'minimum': MIN_LAYER_OVERLAP,
            'bed_tilt_deg': float(bed_tilt_deg),
            'bed_rotation_deg': float(bed_rotation_deg),
            'tool_tilt_deg': float(tool_tilt_deg),
            'orientation_layers': orientation_layers,
        }

    support_radius = max(line_width, 1e-6)
    previous_xy = _project_bed_xy(previous, bed_tilt_deg, bed_rotation_deg)
    scorer = _ShiftScorer(current, previous_xy, support_radius,
                          bed_tilt_deg, bed_rotation_deg)
    original_overlap = scorer.coverage(_project_bed_xy_arrays(
        scorer.xy, scorer.z, bed_tilt_deg, bed_rotation_deg))
    candidates = _second_layer_shift_candidates(previous, current)
    best_index, overlap = _best_shift(candidates, scorer)   # overlap: the winner's score
    best_shift = candidates[best_index]

    result = []
    for segment in segments:
        points = []
        for point in segment.points:
            updated = point
            if point.layer == 1:
                updated = replace(point, x=point.x + best_shift[0],
                                  y=point.y + best_shift[1])
            points.append(updated if updated is not None else point)
        result.append(segment.with_points(points))
    result = _apply_triangle_tool_axes(
        result, tool_tilt_deg, orientation_layers=orientation_layers)
    return result, {
        'overlap': overlap, 'original_overlap': original_overlap,
        'shift': (float(best_shift[0]), float(best_shift[1])),
        'minimum': MIN_LAYER_OVERLAP,
        'bed_tilt_deg': float(bed_tilt_deg),
        'bed_rotation_deg': float(bed_rotation_deg),
        'tool_tilt_deg': float(tool_tilt_deg),
        'orientation_layers': orientation_layers,
    }


def _preserve_second_layer(segments, line_width, bed_tilt_deg=0.0,
                           bed_rotation_deg=0.0,
                           tool_tilt_deg=FIXED_TOOL_TILT_DEG,
                           orientation_layers=DEFAULT_ORIENTATION_LAYERS):
    """``GEOMETRY_PRESERVING_V1`` (TASK-MATH-11B): no model-frame translation.

    Point coordinates, E and F are returned untouched; only the tool axes of the
    orientation layers are set, by the same ``_apply_triangle_tool_axes`` and under the
    same condition as the legacy policy (layers 0 and 1 both have a perimeter). No shift
    candidates are searched. The metadata keeps the legacy keys: ``shift`` is the applied
    shift (always zero), ``original_overlap``/``overlap`` the legacy vertex coverage at
    that shift.
    """
    if orientation_layers is None:
        orientation_layers = DEFAULT_ORIENTATION_LAYERS
    orientation_layers = tuple(sorted({int(layer) for layer in orientation_layers}))
    metadata = {'overlap': 0.0, 'original_overlap': 0.0, 'shift': (0.0, 0.0),
                'minimum': MIN_LAYER_OVERLAP, 'bed_tilt_deg': float(bed_tilt_deg),
                'bed_rotation_deg': float(bed_rotation_deg),
                'tool_tilt_deg': float(tool_tilt_deg),
                'orientation_layers': orientation_layers}
    previous = _segment_points(segments, 0)
    current = _segment_points(segments, 1)
    if not previous or not current:
        return segments, metadata
    overlap = _point_coverage_xy(_project_bed_xy(current, bed_tilt_deg, bed_rotation_deg),
                                 _project_bed_xy(previous, bed_tilt_deg, bed_rotation_deg),
                                 max(line_width, 1e-6))
    metadata.update(overlap=overlap, original_overlap=overlap)
    return _apply_triangle_tool_axes(segments, tool_tilt_deg,
                                     orientation_layers=orientation_layers), metadata


class _SupportEdges(_planar_infill.ScanRegion):
    """Only the edge arrays read by ``ScanRegion.forbidden`` (TASK-MATH-05 capsule ∩
    line kernel); no rings, no nesting, no material parity."""

    def __init__(self, a, b):                    # noqa: super().__init__ not wanted
        low_y, high_y = np.minimum(a[:, 1], b[:, 1]), np.maximum(a[:, 1], b[:, 1])
        order = np.argsort(low_y, kind='stable')
        self.a, self.b = a[order], b[order]
        self.low_y, self.high_y = low_y[order], high_y[order]
        self.max_span = float((self.high_y - self.low_y).max()) if len(order) else 0.0
        self.stats = {'capsule_tests': 0}


def _polylines(segments, layer, tilt_deg, rotation_deg):
    """Projected external-perimeter polylines of one layer, one per path segment."""
    return [_project_bed_xy(segment.points, tilt_deg, rotation_deg) for segment in segments
            if segment.kind == 'external_perimeter' and segment.points
            and segment.points[0].layer == layer]


def _covered_length(start, end, edges_a, edges_b, radius):
    """Length of the part of [start, end] within ``radius`` of the edge union (closed)."""
    vector = end - start
    length = math.hypot(float(vector[0]), float(vector[1]))
    if length == 0.0 or not len(edges_a):
        return length, 0.0
    reach = 2.0 * radius                                   # conservative bbox prefilter
    low, high = np.minimum(start, end) - reach, np.maximum(start, end) + reach
    near = ((np.maximum(edges_a, edges_b) >= low).all(axis=1)
            & (np.minimum(edges_a, edges_b) <= high).all(axis=1))
    if not near.any():
        return length, 0.0
    u = vector / length
    frame = np.array([[u[0], -u[1]], [u[1], u[0]]])        # columns: along, normal
    a = (edges_a[near] - start) @ frame
    b = (edges_b[near] - start) @ frame
    # closed predicate d <= r as the kernel's open d < r' with r' = next float above r
    spans = _SupportEdges(a, b).forbidden(0.0, float(np.nextafter(radius, np.inf)))
    return length, math.fsum(max(0.0, min(s1, length) - max(s0, 0.0)) for s0, s1 in spans)


def layer_support(segments, line_width, bed_tilt_deg=0.0, bed_rotation_deg=0.0,
                  current_layer=1):
    """``ARC_LENGTH_SEGMENT_COVERAGE_V1`` support diagnostic (TASK-MATH-11B).

    In the projected bed frame (``_project_bed_xy``; flat bed = model XY): the share of
    the arc length of the ``current_layer`` external-perimeter centrelines that lies
    within ``r = line_width`` (closed) of the union of the previous layer's
    external-perimeter centreline segments. Each path segment is its own polyline (no
    connectors between rings); per pair of current/previous segments the covered set is
    one interval (the distance to a segment is convex), computed analytically by the
    TASK-MATH-05 capsule ∩ line kernel and merged. Exact in real arithmetic, independent
    of extra collinear vertices and traversal direction up to rounding. A geometric
    centreline-distance proxy, not area, volume or physical support.
    """
    radius = max(float(line_width), 1e-6)
    current = _polylines(segments, current_layer, bed_tilt_deg, bed_rotation_deg)
    previous = _polylines(segments, current_layer - 1, bed_tilt_deg, bed_rotation_deg)
    pairs = [(line[:-1], line[1:]) for line in previous if len(line) >= 2]
    singles = [line for line in previous if len(line) == 1]
    edges_a = np.concatenate([p[0] for p in pairs] + singles) if pairs or singles \
        else np.empty((0, 2))
    edges_b = np.concatenate([p[1] for p in pairs] + singles) if pairs or singles \
        else np.empty((0, 2))
    rings = []
    for index, line in enumerate(current):
        parts = [_covered_length(line[k], line[k + 1], edges_a, edges_b, radius)
                 for k in range(len(line) - 1)]
        total = math.fsum(part[0] for part in parts)
        covered = math.fsum(part[1] for part in parts)
        rings.append({'ring': index, 'length_mm': total, 'covered_mm': covered,
                      'score': covered / total if total > 0.0 else None})
    total = math.fsum(ring['length_mm'] for ring in rings)
    covered = math.fsum(ring['covered_mm'] for ring in rings)
    if total == 0.0:
        status, score = 'NO_CURRENT_PERIMETER', None
    elif not len(edges_a):
        status, score = 'NO_PREVIOUS_PERIMETER', 0.0
    else:
        status, score = 'OK', covered / total
    return {'version': SUPPORT_METRIC_VERSION, 'status': status, 'score': score,
            'covered_mm': covered, 'length_mm': total, 'unsupported_mm': total - covered,
            'radius_mm': radius, 'layers': (current_layer - 1, current_layer),
            'frame': {'type': 'BED_PROJECTED_XY', 'bed_tilt_deg': float(bed_tilt_deg),
                      'bed_rotation_deg': float(bed_rotation_deg)},
            'rings': rings,
            'semantics': 'approximate geometric support proxy (centreline distance <= r); '
                         'not area, volume or physical support'}


def _insert_travel_segments(segments):
    """Insert explicit non-extruding moves between printable segments."""
    ordered = []
    previous = None
    for segment in segments:
        if not segment.points:
            ordered.append(segment)
            continue
        first = segment.points[0]
        if previous is not None:
            last = previous.points[-1]
            start = np.array([last.x, last.y, last.z], dtype=float)
            end = np.array([first.x, first.y, first.z], dtype=float)
            if float(np.linalg.norm(end - start)) > 1e-9:
                travel_points = (
                    replace(last, layer=first.layer, e=0.0),
                    replace(first, layer=first.layer, e=0.0),
                )
                ordered.append(PathSegment(
                    'travel', travel_points, island_id=None,
                    layer_id=first.layer, motion_type='TRAVEL',
                    extruding=False))
        ordered.append(segment)
        previous = segment
    return ordered


def _planar_layers(z_min, z_max, layer_height):
    """Yield slab midpoints relative to z_min and effective thicknesses."""
    height = z_max - z_min
    if not math.isfinite(height) or height <= 0.0:
        raise ValueError('A modellnek pozitív, véges Z-magassággal kell rendelkeznie.')
    ratio = height / layer_height
    if not math.isfinite(ratio):
        raise ValueError('A rétegek száma nem ábrázolható.')
    layers = max(1, math.ceil(ratio))
    if layers > 1:
        last_index = layers - 1
        last_lower = last_index * layer_height
        remainder = height - last_lower
        # An integral quotient can round up. Subtracting translated decimal
        # bounds can introduce more error, so also test the nominal grid in
        # exact arithmetic on the decimal representations of the inputs.
        # The relative cap keeps resolved slabs when global Z spacing is coarse.
        if (remainder <= layer_height * math.sqrt(math.ulp(1.0))
                and (remainder <= 2 * math.ulp(height)
                     or Fraction(str(z_max)) - Fraction(str(z_min))
                     == last_index * Fraction(str(layer_height)))):
            layers -= 1

    for layer in range(layers):
        lower = layer * layer_height
        thickness = min(layer_height, height - lower)
        if thickness <= 0.0:
            break
        # The nominal midpoint expression preserves full-layer rounding.
        midpoint = ((layer + 0.5) * layer_height if thickness == layer_height
                    else lower + thickness * 0.5)
        yield midpoint, thickness


def _corrected_layer(service, failure, mesh, bounds, layer, z, thickness):
    """ADAPT-01.5: rings of a horizontal layer cut at its middle ``z``, or ``failure`` again."""
    from core.slicing import adaptive_layers as al
    from core.slicing.section_service import horizontal_plane
    middle = tuple(float(c) for c in (bounds[0, :2] + bounds[1, :2]) / 2.0)
    slab = al.TrialLayer(layer, al.Plane(float(z - thickness / 2.0)),
                         al.Plane(float(z + thickness / 2.0)), middle)
    return service.bind(mesh.vertices, mesh.faces).rings(
        failure, horizontal_plane(float(z)), bounds=(slab, 0.5), layer=layer)[0]


def generate_planar_segments(mesh, layer_height=0.25, infill=20.0,
                             line_width=0.4, feed=1200.0,
                             filament_diameter=1.75, include_infill=True,
                             cross_layer_infill=True, infill_angle=0.0,
                             bed_z=0.0, align_to_bed=True,
                             infill_spacing=None, return_alignment=False,
                             path_step_mm=PATH_FOLLOW_STEP_MM,
                             max_preview_points=None, bed_tilt_deg=0.0,
                             bed_rotation_deg=0.0,
                             tool_tilt_deg=FIXED_TOOL_TILT_DEG,
                             include_travel=False,
                             orientation_layers=DEFAULT_ORIENTATION_LAYERS,
                             cross_section_model=extrusion_math.DEFAULT_MODEL,
                             perimeter_placement=PERIMETER_BOUNDARY,
                             alignment_policy=ALIGNMENT_GEOMETRY_PRESERVING,
                             section_normalization=None, perimeter_normalization=None,
                             section_service=None):
    """Generate extrusion segments using a percentage infill density.

    ``infill`` is a percentage from 0 to 100.  It is converted to a parallel
    line spacing from the configured line width.  ``infill_spacing`` remains
    accepted as a backwards-compatible input for older callers.  When
    ``include_travel`` is enabled, non-extruding moves are inserted between
    otherwise independent printable segments.
    Invalid contour topology raises ``ContourTopologyError`` with layer and
    component diagnostics.

    Material (TASK-MATH-06): every perimeter and infill increment is
    ``ΔE = A(model, line_width, h_actual) · L / A_filament`` from
    ``core.slicing.extrusion_math``; ``cross_section_model`` selects
    ``RECTANGULAR_V1`` (default, the historical w·h model, bit-identical) or
    ``ROUNDED_RECTANGULAR_V1`` (requires h_actual ≤ line_width, otherwise
    ``ExtrusionModelError``). Extruding segments carry the model as
    ``extrusion_model``; ``return_alignment`` adds the kernel metadata under
    ``'extrusion'``. Path geometry does not depend on the model.

    Perimeter (TASK-MATH-10): ``perimeter_placement`` is ``BOUNDARY_V0`` (default,
    unchanged: centreline on the material boundary) or ``HALF_WIDTH_INSET_V1``
    (centreline inset by ``line_width / 2``; infill clipped to the inset rings with the
    same ``line_width`` clearance). The inset mode adds ``'perimeter'`` metadata to
    ``return_alignment`` and raises ``PerimeterOffsetError`` (a
    ``ContourTopologyError``) with layer diagnostics when an inset cannot be emitted.

    Alignment (TASK-MATH-11B): ``alignment_policy`` is ``GEOMETRY_PRESERVING_V1``
    (default: no layer is moved in the model frame; tool axes unchanged) or
    ``LEGACY_VERTEX_SHIFT_V0`` (explicit: the former second-layer shift heuristic; it can
    break the inset and is not geometry-certified). ``bed_tilt_deg``/``bed_rotation_deg``
    only define the projected frame of the diagnostics; they never move coordinates
    except through the legacy shift. ``return_alignment`` adds ``policy`` and the
    ``support`` diagnostic (``layer_support``) of the emitted layers 0/1.

    Section normalization (GEOMETRY-REPAIR-01): ``section_normalization`` is None (default,
    unchanged) or a ``core.slicing.geometry_normalization.SectionNormalizer`` passed to every
    ``_slice_contours`` call; it collects its events. Mesh rules are applied by the caller
    (``geometry_normalization.normalize_mesh``) before slicing. GEOMETRY-REPAIR-02: the
    shared, opt-in ``core.slicing.geometry_preprocess.prepare_geometry`` supplies both
    (``prepared.mesh``, ``prepared.planar_kwargs()``).

    Perimeter normalization (PERIMETER-ROBUSTNESS-01): ``perimeter_normalization`` is None
    (default, unchanged) or a ``core.slicing.perimeter_normalization.PerimeterNormalizer``
    (``HALF_WIDTH_INSET_V1`` only, otherwise ``ValueError``). Insets that MATH-10 accepts are
    unchanged; an inset rejected only for edges below the contour tolerance may be normalized
    under a certificate. It collects its events and the topology changes of every layer.

    Section service (ADAPT-01.5): ``section_service`` is None (default, unchanged) or a
    ``core.slicing.section_service.SectionService`` of the same geometry mode as
    ``section_normalization``. It is asked only for a layer whose section was rejected, with the
    real boundaries of the layer; the layer is printed at its planned height. A section that it
    cannot correct raises the original ``ContourTopologyError``.
    """
    if any(not math.isfinite(value) or value <= 0.0
           for value in (layer_height, line_width, feed, filament_diameter, path_step_mm)):
        raise ValueError('Invalid slicer parameters')
    if perimeter_placement not in PERIMETER_PLACEMENTS:
        raise ValueError(f'Unknown perimeter placement: {perimeter_placement!r}')
    if alignment_policy not in ALIGNMENT_POLICIES:
        raise ValueError(f'Unknown alignment policy: {alignment_policy!r}')
    inset = perimeter_placement == PERIMETER_HALF_WIDTH_INSET
    perimeter_info = {'placement': perimeter_placement,
                      'version': _perimeter_offset.OFFSET_VERSION,
                      'offset_mm': float(line_width) / 2.0,
                      'miter_limit': _perimeter_offset.DEFAULT_MITER_LIMIT,
                      'layers': []} if inset else None
    if perimeter_normalization is not None and not inset:
        raise ValueError(f'perimeter_normalization requires {PERIMETER_HALF_WIDTH_INSET}')
    if not math.isfinite(infill_angle) or (align_to_bed and not math.isfinite(bed_z)):
        raise ValueError('Invalid slicer coordinates')
    bed_tilt_deg = float(bed_tilt_deg)
    bed_rotation_deg = float(bed_rotation_deg)
    tool_tilt_deg = float(tool_tilt_deg)
    if orientation_layers is None:
        orientation_layers = DEFAULT_ORIENTATION_LAYERS
    orientation_layers = tuple(
        sorted({int(layer) for layer in orientation_layers}))
    if not math.isfinite(bed_tilt_deg) or not 0.0 <= bed_tilt_deg <= MAX_BED_TILT_DEG:
        raise ValueError(
            f'Bed tilt must be between 0 and {MAX_BED_TILT_DEG} degrees')
    if not math.isfinite(bed_rotation_deg):
        raise ValueError('Bed rotation must be finite')
    if not math.isfinite(tool_tilt_deg) or not 0.0 <= tool_tilt_deg <= MAX_TOOL_TILT_DEG:
        raise ValueError(
            f'Tool tilt must be between 0 and {MAX_TOOL_TILT_DEG} degrees')
    if infill_spacing is not None:
        if not math.isfinite(infill_spacing) or infill_spacing <= 0.0:
            raise ValueError('Invalid infill spacing')
        # A legacy spacing smaller than the line width means maximum density;
        # do not reject it or create overlapping infill rows.
        infill = min(100.0, 100.0 * line_width / infill_spacing)
    if not 0.0 <= infill <= 100.0:
        raise ValueError('Infill density must be between 0 and 100 percent')
    density = infill / 100.0
    infill_spacing = line_width / density if density > 0.0 else None
    analyze_mesh(mesh)
    triangles = np.asarray(mesh.triangles, dtype=float)
    bounds = np.asarray(mesh.bounds, dtype=float)
    tolerance = max(float(np.ptp(bounds, axis=0).max()) * 1e-7, 1e-8)
    z_min, z_max = map(float, bounds[:, 2])
    triangle_z = triangles[:, :, 2]
    triangle_z_min = np.min(triangle_z, axis=1) - z_min
    triangle_z_max = np.max(triangle_z, axis=1) - z_min
    path_z_origin = bed_z if align_to_bed else z_min
    sections = extrusion_math.CrossSectionCache(
        cross_section_model, line_width, filament_diameter,
        extrusion_math.z_rounding_allowance(z_min, z_max, z_max - z_min))
    segments, e = [], 0.0
    seam_anchor = None
    layers = list(_planar_layers(z_min, z_max, layer_height))
    # A thin slab's midpoint must remain distinct from both of its faces.
    epsilons = [min(tolerance * 0.1, thickness * 0.25) for _, thickness in layers]
    # TASK-MATH-08: exact batched Z-interval candidates (same comparisons as the full
    # scan ``z_min <= z + ε and z_max >= z - ε``; ascending source order).
    candidates = _triangle_index.ZIntervalIndex(
        triangle_z_min, triangle_z_max,
        [slice_z - eps for (slice_z, _), eps in zip(layers, epsilons)],
        [slice_z + eps for (slice_z, _), eps in zip(layers, epsilons)])
    for layer, (slice_z, thickness) in enumerate(layers):
        plane_epsilon = epsilons[layer]
        slice_triangles = triangles[candidates.candidates(layer)]
        slice_triangles[:, :, 2] -= z_min
        try:
            if section_service is not None:
                section_service.check_cut(slice_triangles, slice_z, plane_epsilon, layer=layer)
            contours = _slice_contours(slice_triangles, slice_z, tolerance,
                                       plane_epsilon=plane_epsilon, layer=layer,
                                       diagnostic_z=z_min + slice_z, preserve_order=False,
                                       section_normalization=section_normalization)
        except ContourTopologyError as exc:
            if section_service is None:
                raise
            contours = _corrected_layer(section_service, exc, mesh, bounds, layer,
                                        z_min + slice_z, thickness)
        if inset:                      # TASK-MATH-10: perimeter centrelines in material
            layer_stats = {}
            extra = {} if perimeter_normalization is None else {
                'normalizer': perimeter_normalization.at(layer, z_min + slice_z)}
            try:
                contours = _perimeter_offset.offset_rings(
                    contours, perimeter_info['offset_mm'], tolerance, stats=layer_stats, **extra)
            except ContourTopologyError as exc:
                raise _perimeter_offset.PerimeterOffsetError(
                    [{**item, 'layer': layer, 'slice_z_mm': z_min + slice_z}
                     for item in exc.diagnostics]) from exc
            perimeter_info['layers'].append({key: layer_stats[key] for key in (
                'input_rings', 'output_rings', 'crossings', 'dropped_rings',
                'collapsed_islands', 'square_joins', 'max_join_extension')})
        # TASK-MATH-07: canonical contour order and geometric seams (seam_selection).
        contours, _, seam_anchor = _seam.select_layer_seams(contours, seam_anchor)
        path_z = float(path_z_origin + slice_z)
        perimeter_paths = [('external_perimeter', contour, island_id)
                           for island_id, contour in enumerate(contours)]
        angle = infill_angle + (
            math.pi / 2 if cross_layer_infill and layer % 2 else 0)
        infill_paths = []
        layer_infill = (FIRST_LAYER_INFILL_PERCENT if layer == 0 else infill)
        layer_density = layer_infill / 100.0
        layer_spacing = line_width / layer_density if layer_density > 0 else None
        # The first layer always receives its fixed dense fill.  The public
        # include/infill controls only affect layers above the first one.
        if (layer == 0 or include_infill) and layer_spacing is not None:
            infill_paths = [('infill', line, island_id) for line, island_id in _infill_lines(
                contours, bounds, layer_spacing, tolerance, angle,
                boundary_clearance=line_width, return_island_ids=True)]

        # The first layer is deliberately ordered: perimeter first, then
        # first-layer infill.  This gives the print head a closed boundary
        # before it fills the inside of the layer.
        paths = perimeter_paths + infill_paths
        if paths:
            try:                       # one validated cross-section per layer thickness
                section = sections.section(thickness)
            except extrusion_math.ExtrusionModelError as exc:
                exc.diagnostics.update(layer=layer, slice_z_mm=z_min + slice_z)
                raise
        for kind, path, island_id in paths:
            points = []
            for index, xy in enumerate(path):
                if index:
                    distance = float(np.linalg.norm(np.asarray(xy) - np.asarray(path[index - 1])))
                    sections.filament_calls += 1
                    e += section.filament_mm(distance)
                points.append(PathPoint(layer, float(xy[0]), float(xy[1]),
                                        path_z, 0.0, 0.0, 1.0,
                                        e, feed))
            if len(points) >= 2:
                segments.append(PathSegment(kind, tuple(points),
                                            island_id=island_id,
                                            layer_id=layer,
                                            extruding=True,
                                            extrusion_model=cross_section_model))
    align = (_align_second_layer if alignment_policy == ALIGNMENT_LEGACY_VERTEX_SHIFT
             else _preserve_second_layer)                        # TASK-MATH-11B
    aligned_segments, alignment = align(
        segments, line_width, bed_tilt_deg=bed_tilt_deg,
        bed_rotation_deg=bed_rotation_deg, tool_tilt_deg=tool_tilt_deg,
        orientation_layers=orientation_layers)
    alignment['policy'] = alignment_policy
    alignment['policy_preserves_geometry'] = alignment_policy == ALIGNMENT_GEOMETRY_PRESERVING
    if return_alignment:              # support of the emitted (pre-densification) layers
        alignment['support'] = layer_support(aligned_segments, line_width,
                                             bed_tilt_deg, bed_rotation_deg)
    if include_travel:
        aligned_segments = _insert_travel_segments(aligned_segments)
    if max_preview_points is not None:
        estimated_points = sum(
            1 + sum(max(1, int(math.ceil(math.dist(
                (first.x, first.y, first.z),
                (second.x, second.y, second.z)) / path_step_mm)))
                for first, second in zip(segment.points, segment.points[1:]))
            for segment in aligned_segments if segment.points)
        if estimated_points > max_preview_points:
            raise ValueError(
                f'A pálya túl nagy az előnézethez ({estimated_points:,} pont). '
                'Növeld a rétegmagasságot, vagy használj kisebb modellt.')
    aligned_segments = _densify_segments(aligned_segments, max_step=path_step_mm)
    # Densification and second-layer alignment must not change the contract
    # that the second layer uses the configured fixed tool tilt.  Preserve the
    # local azimuth while restoring the exact tilt on the final path points.
    corrected_segments = []
    fixed_tilt = math.radians(tool_tilt_deg)
    for segment in aligned_segments:
        points = []
        for point in segment.points:
            if (segment.kind == 'external_perimeter'
                    and point.layer in orientation_layers):
                azimuth = math.atan2(point.ny, point.nx)
                point = replace(
                    point,
                    nx=float(math.sin(fixed_tilt) * math.cos(azimuth)),
                    ny=float(math.sin(fixed_tilt) * math.sin(azimuth)),
                    nz=float(math.cos(fixed_tilt)),
                )
            points.append(point)
        corrected_segments.append(segment.with_points(points))
    aligned_segments = corrected_segments
    # Report coverage on the actual path that the UI follows, after densifying
    # the points used by the automatic visual path follower.
    alignment['extrusion'] = {**sections.stats(), 'units': dict(extrusion_math.UNITS),
                              'line_width_mm': float(line_width),
                              'filament_diameter_mm': float(filament_diameter),
                              'height_source': 'TASK-MATH-01 h_actual per layer',
                              'physical_status': 'IDEALISED_NOT_QUALIFIED'}
    if inset:
        perimeter_info['second_layer_shift'] = _inset_shift_audit(       # TASK-MATH-11
            alignment['shift'], perimeter_info['offset_mm'])
        alignment['perimeter'] = perimeter_info
    if return_alignment:
        alignment['overlap'] = measure_layer_overlap(
            aligned_segments, line_width=line_width,
            bed_tilt_deg=bed_tilt_deg, bed_rotation_deg=bed_rotation_deg)
    return ((aligned_segments, alignment) if return_alignment
            else aligned_segments)
