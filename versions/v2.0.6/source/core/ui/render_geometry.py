"""Fast preview-only geometry preparation; no Qt/OpenGL dependencies."""
import numpy as np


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
