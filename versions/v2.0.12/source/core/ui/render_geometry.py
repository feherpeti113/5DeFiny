"""Fast preview-only geometry preparation; no Qt/OpenGL dependencies."""
import numpy as np

# TASK-02.6.1: registry parts the 3D view draws from the collision geometry.
VIEW_PARTS = ('corexy_beam',)


def machine_part_triangles(registry, machine, component_id='corexy_beam'):
    """World triangles of one registry part, exactly as the collision check
    places them ((0, 3, 3) without a registry, geometry or pose)."""
    if registry is None or component_id not in registry.ids():
        return np.empty((0, 3, 3))
    placed, _ = registry.place(machine, component_id)
    return np.empty((0, 3, 3)) if placed is None else np.asarray(placed.triangles)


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


def fixed_z_axis_segments(bed):
    """Return each fixed Z guide over the simulated actuator travel."""
    minimum, maximum = bed.actuator_limits
    points = np.asarray(bed.points, dtype=float)
    lower = np.column_stack((points, np.full(len(points), -maximum)))
    upper = np.column_stack((points, np.full(len(points), -minimum)))
    return np.stack((lower, upper), axis=1)


def machine_view_limits(machine, mesh=None, segments=None, mesh_scale=1.0):
    """Frame the physical workspace, fixed guides, bed and displayed model."""
    xmin, xmax = machine.workspace_x
    ymin, ymax = machine.workspace_y
    bed = machine.bed
    points = [np.array([[xmin, ymin, 0.0], [xmax, ymax, 0.0]]),
              fixed_z_axis_segments(bed).reshape(-1, 3),
              bed.platform_corners(), machine.nozzle_position()]
    bounds = scene_local_bounds(mesh, segments, mesh_scale)
    if bounds is not None and np.isfinite(bounds).all():
        lower, upper = bounds
        corners = np.array([[x, y, z]
                            for x in (lower[0], upper[0])
                            for y in (lower[1], upper[1])
                            for z in (lower[2], upper[2])], dtype=float)
        points.append(bed.local_to_world(corners))
    world = np.vstack(points)
    lower, upper = world.min(axis=0), world.max(axis=0)
    margin = np.maximum((upper - lower) * 0.08, 5.0)
    return tuple((float(lo), float(hi))
                 for lo, hi in zip(lower - margin, upper + margin))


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


# ---------------------------------------------------------------------------
# CONFIG-SYNC-01: the fourth view draws the machine from the active profile
# ---------------------------------------------------------------------------

UNKNOWN = 'UNKNOWN'
HEAD_PARTS = ('head_cover', 'heater_block', 'nozzle')
# The frame (586 mm cube, world Z −470…56) is a collision part but is not drawn: it
# would hide the workspace. Its status is still listed.
NOT_DRAWN_PARTS = ('machine_frame',)


class ViewPart:
    """One registry part as the fourth view sees it (identical to the collision
    placement: ``registry.place``)."""

    __slots__ = ('component_id', 'status', 'credibility', 'motion_group', 'triangles',
                 'reason', 'drawn')

    def __init__(self, component_id, status, credibility, motion_group, triangles, reason,
                 drawn):
        self.component_id = component_id
        self.status = status
        self.credibility = credibility
        self.motion_group = motion_group
        self.triangles = triangles
        self.reason = reason
        self.drawn = drawn

    def to_json(self):
        return {'component_id': self.component_id, 'status': self.status,
                'credibility': self.credibility, 'motion_group': self.motion_group,
                'triangles': int(len(self.triangles)), 'reason': self.reason,
                'drawn': self.drawn}


def machine_view_parts(registry, machine):
    """{component_id: ViewPart}; parts without geometry or pose are UNKNOWN."""
    parts = {}
    if registry is None:
        return parts
    for spec in registry:
        placed, reason = registry.place(machine, spec.component_id)
        if placed is None:
            parts[spec.component_id] = ViewPart(
                spec.component_id, UNKNOWN, str(spec.credibility), str(spec.motion_group),
                np.empty((0, 3, 3)), reason, False)
        else:
            parts[spec.component_id] = ViewPart(
                spec.component_id, str(spec.status), str(spec.credibility),
                str(spec.motion_group), np.asarray(placed.triangles), None,
                spec.component_id not in NOT_DRAWN_PARTS)
    return parts


def head_part_triangles(parts):
    tris = [parts[c].triangles for c in HEAD_PARTS if c in parts and parts[c].drawn]
    return np.vstack(tris) if tris else np.empty((0, 3, 3))


def machine_kinematic_primitives(machine):
    """Everything the fourth view draws from the kinematic model itself (same
    transforms as the simulator): CoreXY envelope and head XY, three Z actuator
    columns, carriage and plate ball joints, radial telescopes, rigid plate."""
    bed = machine.bed
    legs = np.asarray(bed.leg_segments(), dtype=float)
    n = len(bed.points)
    xmin, xmax = (float(v) for v in machine.workspace_x)
    ymin, ymax = (float(v) for v in machine.workspace_y)
    nozzle = np.asarray(machine.nozzle_position(), dtype=float)
    return {
        'workspace_outline': np.array([[xmin, ymin, 0.0], [xmax, ymin, 0.0],
                                       [xmax, ymax, 0.0], [xmin, ymax, 0.0],
                                       [xmin, ymin, 0.0]]),
        'head_xy': np.array([float(machine.head.x), float(machine.head.y)]),
        'nozzle': nozzle,
        'actuator_columns': fixed_z_axis_segments(bed),
        'actuator_stubs': legs[:n],
        'carriage_joints': legs[:n, 1].copy(),
        'telescopes': legs[n:],
        'plate_joints': legs[n:, 1].copy(),
        'plate_corners': np.asarray(bed.platform_corners(), dtype=float),
    }


def part_status_text(parts):
    """Short status line of the registry parts (UNKNOWN = no geometry / pose)."""
    if not parts:
        return 'alkatrész-nyilvántartás nincs (legacy): csak kinematikai vonalak'
    drawn = [c for c, p in parts.items() if p.drawn]
    unknown = [c for c, p in parts.items() if p.status == UNKNOWN]
    other = [c for c, p in parts.items() if not p.drawn and p.status != UNKNOWN]
    text = f'rajzolt alkatrész: {len(drawn)} (' + ', '.join(
        sorted({parts[c].status for c in drawn})) + ')'
    if unknown:
        text += '\nUNKNOWN (nincs geometria): ' + ', '.join(unknown)
    if other:
        text += '\nnem rajzolt: ' + ', '.join(other)
    return text


def compact_part_names(names):
    """['z_carriage_1', 'z_carriage_2', 'z_carriage_3'] → ['z_carriage_1–3']."""
    groups, order = {}, []
    for n in names:
        base, _, idx = n.rpartition('_')
        key = base if idx.isdigit() and base else n
        if key not in groups:
            order.append(key)
            groups[key] = []
        if key != n:
            groups[key].append(int(idx))
    out = []
    for key in order:
        idx = sorted(groups[key])
        if not idx:
            out.append(key)
        elif len(idx) > 1 and idx == list(range(idx[0], idx[-1] + 1)):
            out.append(f'{key}_{idx[0]}–{idx[-1]}')
        else:
            out.extend(f'{key}_{i}' for i in idx)
    return out


def part_status_short(parts):
    """One-line overlay text for the fourth view."""
    if not parts:
        return 'legacy: nincs alkatrész-nyilvántartás'
    drawn = [c for c, p in parts.items() if p.drawn]
    unknown = [c for c, p in parts.items() if p.status == UNKNOWN]
    text = f'{len(drawn)} alkatrész a gépprofilból (' + ', '.join(
        sorted({parts[c].status for c in drawn})) + ')'
    if unknown:
        text += ' · UNKNOWN: ' + ', '.join(compact_part_names(unknown))
    return text


def fit_camera_distance(limits, fov_deg, width, height, margin=1.0):
    """Camera distance at which the bounding sphere of ``limits`` fits in BOTH the
    horizontal field of view ``fov_deg`` (pyqtgraph convention) and the vertical one
    that follows from the widget aspect ratio – wide, short panes need more distance."""
    import math
    lo = np.array([float(a) for a, _ in limits])
    hi = np.array([float(b) for _, b in limits])
    radius = 0.5 * float(np.linalg.norm(hi - lo))
    half_h = math.radians(float(fov_deg)) / 2.0
    aspect = max(float(height), 1.0) / max(float(width), 1.0)
    half_v = math.atan(math.tan(half_h) * aspect)
    return float(margin) * radius / math.sin(min(half_h, half_v))
