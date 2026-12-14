"""Fast preview-only geometry preparation; no Qt/OpenGL dependencies."""
import numpy as np


def scene_local_bounds(mesh, segments=None, mesh_scale=1.0):
    """Return local bounds covering the mesh and every sliced path point."""
    if mesh is None and not segments:
        return None
    if mesh is not None:
        bounds = np.asarray(mesh.bounds, dtype=float)
        center = np.array([
            (bounds[0, 0] + bounds[1, 0]) / 2.0,
            (bounds[0, 1] + bounds[1, 1]) / 2.0,
            bounds[0, 2],
        ])
        corners = np.array([
            [x, y, z]
            for x in (bounds[0, 0], bounds[1, 0])
            for y in (bounds[0, 1], bounds[1, 1])
            for z in (bounds[0, 2], bounds[1, 2])
        ], dtype=float)
        corners -= center
        lower = (corners * float(mesh_scale)).min(axis=0)
        upper = (corners * float(mesh_scale)).max(axis=0)
    else:
        center = np.zeros(3, dtype=float)
        lower = np.full(3, np.inf, dtype=float)
        upper = np.full(3, -np.inf, dtype=float)
    for segment in segments or ():
        if not segment.points:
            continue
        points = np.array([[point.x, point.y, point.z]
                           for point in segment.points], dtype=float)
        points -= center
        points *= float(mesh_scale)
        lower = np.minimum(lower, points.min(axis=0))
        upper = np.maximum(upper, points.max(axis=0))
    return lower, upper


def transform_triangles(bed, triangles):
    """Transform all triangle vertices in one bed-pose evaluation."""
    triangles = np.asarray(triangles, dtype=float).reshape((-1, 3, 3))
    if not len(triangles):
        return triangles.copy()
    return bed.local_to_world(triangles.reshape(-1, 3)).reshape(-1, 3, 3)


def transform_path_pairs(bed, polylines):
    """Create world-space line pairs without bridging distinct polylines."""
    pairs = [np.column_stack((line[:-1], line[1:])).reshape(-1, 3)
             for line in polylines if len(line) > 1]
    if not pairs:
        return np.empty((0, 3), dtype=float)
    return bed.local_to_world(np.vstack(pairs))


def aabb_line_segments(minimum, maximum):
    """Return the twelve world-space line segments of an axis-aligned box."""
    minimum = np.asarray(minimum, dtype=float)
    maximum = np.asarray(maximum, dtype=float)
    corners = np.array([
        [x, y, z]
        for x in (minimum[0], maximum[0])
        for y in (minimum[1], maximum[1])
        for z in (minimum[2], maximum[2])
    ], dtype=float)
    edges = (
        (0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3),
        (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7),
    )
    return np.asarray([segment for first, second in edges
                       for segment in (corners[first], corners[second])],
                      dtype=float)
