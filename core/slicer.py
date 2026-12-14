"""Planar mesh slicing for the CSV-only first architecture."""
import math
from dataclasses import replace
from itertools import combinations

import numpy as np

from core.path import PathPoint, PathSegment, analyze_mesh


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


def normalize_mesh_to_bed(mesh):
    """Return a copy whose lowest point lies on the Z=0 plane."""
    analyze_mesh(mesh)
    normalized = mesh.copy()
    normalized.apply_translation([0.0, 0.0, -float(normalized.bounds[0, 2])])
    return normalized


def _plane_triangle_segment(triangle, z, epsilon):
    if np.min(triangle[:, 2]) > z + epsilon or np.max(triangle[:, 2]) < z - epsilon:
        return None
    points = []
    for first, second in ((triangle[0], triangle[1]),
                          (triangle[1], triangle[2]),
                          (triangle[2], triangle[0])):
        a, b = first[2] - z, second[2] - z
        if abs(a) <= epsilon and abs(b) <= epsilon:
            continue
        if abs(a) <= epsilon:
            points.append(first[:2])
        elif abs(b) <= epsilon:
            points.append(second[:2])
        elif a * b < 0.0:
            points.append((first + a / (a - b) * (second - first))[:2])
    unique = []
    for point in points:
        if not any(np.linalg.norm(point - other) <= epsilon for other in unique):
            unique.append(point)
    if len(unique) < 2:
        return None
    first, second = max(combinations(unique, 2),
                        key=lambda pair: np.linalg.norm(pair[0] - pair[1]))
    if np.linalg.norm(first - second) <= epsilon:
        return None
    return np.asarray(first, dtype=float), np.asarray(second, dtype=float)


def _connect_segments(segments, tolerance):
    nodes, node_ids, edges = [], {}, []

    def node_id(point):
        key = tuple(np.round(point / tolerance).astype(np.int64))
        if key not in node_ids:
            node_ids[key] = len(nodes)
            nodes.append(np.asarray(point, dtype=float))
        return node_ids[key]

    for first, second in segments:
        first_id, second_id = node_id(first), node_id(second)
        if first_id != second_id:
            edges.append((first_id, second_id))
    adjacency = {index: [] for index in range(len(nodes))}
    for edge_id, (first, second) in enumerate(edges):
        adjacency[first].append(edge_id)
        adjacency[second].append(edge_id)
    paths, visited = [], set()
    for start_edge, (first, second) in enumerate(edges):
        if start_edge in visited:
            continue
        visited.add(start_edge)
        path, current = [first, second], second
        while current != first:
            candidates = [edge for edge in adjacency[current] if edge not in visited]
            if not candidates:
                break
            edge_id = candidates[0]
            visited.add(edge_id)
            edge_first, edge_second = edges[edge_id]
            current = edge_second if edge_first == current else edge_first
            path.append(current)
        if len(path) >= 3:
            paths.append([nodes[index] for index in path])
    return paths


def _slice_contours(triangles, z, tolerance):
    segments = [segment for triangle in triangles
                for segment in [_plane_triangle_segment(triangle, z, tolerance * 0.1)]
                if segment is not None]
    return _connect_segments(segments, tolerance)


def _infill_lines(contours, bounds, spacing, tolerance, angle=0.0,
                  boundary_clearance=0.0, return_island_ids=False):
    if not contours:
        return []
    center = (bounds[0, :2] + bounds[1, :2]) / 2.0
    cosine, sine = math.cos(angle), math.sin(angle)
    rotation = np.array([[cosine, -sine], [sine, cosine]])
    rotated = [(contour - center) @ rotation.T + center for contour in contours]
    # Derive the scanline range from the actual contour, not the mesh bounds.
    # Mesh bounds can be larger than the sliced contour and would place the
    # first infill line almost on top of the perimeter.
    contour_points = np.concatenate(rotated)
    low, high = contour_points.min(axis=0), contour_points.max(axis=0)
    low[1] += boundary_clearance
    high[1] -= boundary_clearance
    if high[1] <= low[1]:
        return []
    lines = []
    for y in np.arange(low[1], high[1] + tolerance, spacing):
        for island_id, contour in enumerate(rotated):
            intersections = []
            for first, second in zip(contour, contour[1:]):
                if (first[1] > y) != (second[1] > y):
                    ratio = (y - first[1]) / (second[1] - first[1])
                    intersections.append(float(first[0] + ratio * (second[0] - first[0])))
            intersections.sort()
            for first, second in zip(intersections[::2], intersections[1::2]):
                # Keep the infill endpoints inside the contour.  Without this
                # clearance the infill touches the perimeter and can draw a
                # duplicate line on the first layer.
                first += boundary_clearance
                second -= boundary_clearance
                if second - first > tolerance:
                    line = np.array([[first, y], [second, y]])
                    line = (line - center) @ rotation + center
                    lines.append((line, island_id) if return_island_ids
                                 else line)
    return lines


def _segment_points(segments, layer, kind='external_perimeter'):
    return [point for segment in segments if segment.kind == kind
            for point in segment.points if point.layer == layer]


def _point_coverage_xy(current, support, radius):
    """Return the fraction of XY points supported within ``radius``."""
    current = np.asarray(current, dtype=float).reshape(-1, 2)
    previous = np.asarray(support, dtype=float).reshape(-1, 2)
    if len(current) == 0 or len(previous) == 0:
        return 0.0
    block_size = max(1, 250_000 // max(1, len(previous)))
    total_supported = 0
    squared_radius = radius * radius
    for start in range(0, len(current), block_size):
        difference = (current[start:start + block_size, None, :]
                      - previous[None, :, :])
        closest_squared = np.sum(difference * difference, axis=2).min(axis=1)
        total_supported += int(np.count_nonzero(closest_squared <= squared_radius))
    return total_supported / len(current)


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


def _apply_triangle_tool_axes(
        segments, tool_tilt_deg=FIXED_TOOL_TILT_DEG,
        orientation_layers=DEFAULT_ORIENTATION_LAYERS):
    """Apply geometry-derived axes to explicitly selected layers."""
    orientation_layers = frozenset(int(layer) for layer in orientation_layers)
    result = []
    # Keep the last valid azimuth across segment boundaries as requested.
    last_azimuth = 0.0
    for segment in segments:
        points = list(segment.points)
        if segment.points and segment.points[0].layer in orientation_layers:
            updated = []
            for index, point in enumerate(points):
                normal, last_azimuth = _triangle_tool_axis(
                    points, index, last_azimuth, tool_tilt_deg)
                updated.append(replace(point, nx=float(normal[0]),
                                       ny=float(normal[1]),
                                       nz=float(normal[2])))
            points = updated
        result.append(segment.with_points(points))
    return result


def _align_second_layer(segments, line_width, bed_tilt_deg=0.0,
                        bed_rotation_deg=0.0,
                        tool_tilt_deg=FIXED_TOOL_TILT_DEG,
                        orientation_layers=DEFAULT_ORIENTATION_LAYERS):
    """Align layer two to layer one and annotate the adjusted head angles."""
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
    current_xy = _project_bed_xy(current, bed_tilt_deg, bed_rotation_deg)
    original_overlap = _point_coverage_xy(current_xy, previous_xy,
                                           support_radius)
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
    best_shift = max(
        candidates,
        key=lambda shift: _point_coverage_xy(
            _project_bed_xy(
                [replace(point, x=point.x + shift[0], y=point.y + shift[1])
                 for point in current], bed_tilt_deg, bed_rotation_deg),
            previous_xy, support_radius))
    adjusted_current = [replace(point, x=point.x + best_shift[0],
                                 y=point.y + best_shift[1])
                        for point in current]
    overlap = _point_coverage_xy(
        _project_bed_xy(adjusted_current, bed_tilt_deg, bed_rotation_deg),
        previous_xy, support_radius)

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
                             orientation_layers=DEFAULT_ORIENTATION_LAYERS):
    """Generate extrusion segments using a percentage infill density.

    ``infill`` is a percentage from 0 to 100.  It is converted to a parallel
    line spacing from the configured line width.  ``infill_spacing`` remains
    accepted as a backwards-compatible input for older callers.  When
    ``include_travel`` is enabled, non-extruding moves are inserted between
    otherwise independent printable segments.
    """
    if any(value <= 0 for value in (layer_height, line_width, feed,
                                    filament_diameter, path_step_mm)):
        raise ValueError('Invalid slicer parameters')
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
        if infill_spacing <= 0:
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
    height = float(bounds[1, 2] - bounds[0, 2])
    if not np.isfinite(height) or height <= 0:
        raise ValueError('A modellnek pozitív, véges Z-magassággal kell rendelkeznie.')
    layers = max(1, int(math.ceil(height / layer_height)))
    triangle_z = triangles[:, :, 2]
    triangle_z_min = np.min(triangle_z, axis=1)
    triangle_z_max = np.max(triangle_z, axis=1)
    plane_epsilon = tolerance * 0.1
    z_offset = bed_z - bounds[0, 2] if align_to_bed else 0.0
    filament_area = math.pi * (filament_diameter / 2) ** 2
    segments, e = [], 0.0
    for layer in range(layers):
        raw_z = bounds[0, 2] + (layer + 0.5) * layer_height
        active = ((triangle_z_min <= raw_z + plane_epsilon)
                  & (triangle_z_max >= raw_z - plane_epsilon))
        contours = _slice_contours(triangles[active], raw_z, tolerance)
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
        for kind, path, island_id in paths:
            points = []
            for index, xy in enumerate(path):
                if index:
                    e += float(np.linalg.norm(np.asarray(xy) - np.asarray(path[index - 1]))) * line_width * layer_height / filament_area
                points.append(PathPoint(layer, float(xy[0]), float(xy[1]),
                                        float(raw_z + z_offset), 0.0, 0.0, 1.0,
                                        e, feed))
            if len(points) >= 2:
                segments.append(PathSegment(kind, tuple(points),
                                            island_id=island_id,
                                            layer_id=layer,
                                            extruding=True))
    aligned_segments, alignment = _align_second_layer(
        segments, line_width, bed_tilt_deg=bed_tilt_deg,
        bed_rotation_deg=bed_rotation_deg, tool_tilt_deg=tool_tilt_deg,
        orientation_layers=orientation_layers)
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
    if return_alignment:
        alignment['overlap'] = measure_layer_overlap(
            aligned_segments, line_width=line_width,
            bed_tilt_deg=bed_tilt_deg, bed_rotation_deg=bed_rotation_deg)
    return ((aligned_segments, alignment) if return_alignment
            else aligned_segments)
