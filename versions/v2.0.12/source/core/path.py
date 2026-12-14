"""Small, machine-independent data model and CSV export helpers."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from itertools import count
import math
from pathlib import Path


PERIMETER = 'PERIMETER'
INFILL = 'INFILL'
SUPPORT = 'SUPPORT'
TRAVEL = 'TRAVEL'

_SEGMENT_IDS = count()


def motion_type_for_kind(kind):
    """Return the stable motion category for a legacy segment kind."""
    normalized = str(kind or '').strip().lower()
    return {
        'external_perimeter': PERIMETER,
        'perimeter': PERIMETER,
        'infill': INFILL,
        'support': SUPPORT,
        'support_material': SUPPORT,
        'travel': TRAVEL,
    }.get(normalized, str(kind or '').strip().upper() or TRAVEL)


def _default_extruding(motion_type):
    return motion_type != TRAVEL


@dataclass(frozen=True)
class PathPoint:
    """One sampled point written to the CSV output."""
    layer: int
    x: float
    y: float
    z: float
    nx: float = 0.0
    ny: float = 0.0
    nz: float = 1.0
    e: float = 0.0
    f: float = 1200.0


@dataclass(frozen=True)
class PathSegment:
    """A continuous printable or travel path with topology metadata."""
    kind: str
    points: tuple[PathPoint, ...]
    segment_id: int | str | None = None
    island_id: int | str | None = None
    layer_id: int | None = None
    motion_type: str | None = None
    extruding: bool | None = None
    # TASK-MATH-06: cross-section model of the E values (extrusion_math); None when
    # the generator did not state one (e.g. travel or externally built segments).
    extrusion_model: str | None = None

    def __post_init__(self):
        # Existing callers still construct PathSegment(kind, points).  The
        # metadata defaults are filled in here so old files remain valid while
        # every new segment has a stable identity and motion classification.
        points = tuple(self.points)
        object.__setattr__(self, 'points', points)
        if self.segment_id is None:
            object.__setattr__(self, 'segment_id', next(_SEGMENT_IDS))
        if self.layer_id is None and points:
            object.__setattr__(self, 'layer_id', int(points[0].layer))
        motion_type = self.motion_type or motion_type_for_kind(self.kind)
        object.__setattr__(self, 'motion_type', motion_type)
        if motion_type == TRAVEL:
            object.__setattr__(self, 'extruding', False)
        elif self.extruding is None:
            object.__setattr__(self, 'extruding', _default_extruding(motion_type))

    def with_points(self, points):
        """Return this segment with points replaced, preserving topology."""
        from dataclasses import replace
        return replace(self, points=tuple(points))


@dataclass(frozen=True)
class PrintIsland:
    """Layer-local island bookkeeping used before print-order optimization."""
    island_id: int | str
    layer_id: int
    region_xy: tuple[tuple[float, float], ...]
    height_range: tuple[float, float]
    required_orientation: tuple[float, float, float]
    connected_segment_ids: tuple[int | str, ...]
    completed_material_length_mm: float = 0.0
    remaining_material_length_mm: float = 0.0
    prerequisite_island_ids: tuple[int | str, ...] = ()


def build_island_records(segments):
    """Summarize generated islands without changing segment ordering."""
    grouped = {}
    for segment in segments:
        if not segment.points or not bool(getattr(segment, 'extruding', True)):
            continue
        island_id = getattr(segment, 'island_id', None)
        if island_id is None:
            continue
        layer_id = getattr(segment, 'layer_id', segment.points[0].layer)
        key = (island_id, int(layer_id))
        record = grouped.setdefault(key, {
            'points': [], 'normals': [], 'segment_ids': [], 'length': 0.0,
        })
        record['points'].extend(segment.points)
        record['normals'].extend(
            (point.nx, point.ny, point.nz) for point in segment.points)
        record['segment_ids'].append(segment.segment_id)
        record['length'] += sum(
            math.dist((first.x, first.y, first.z),
                      (second.x, second.y, second.z))
            for first, second in zip(segment.points, segment.points[1:]))

    records = []
    for (island_id, layer_id), value in sorted(
            grouped.items(), key=lambda item: (item[0][1], str(item[0][0]))):
        points = value['points']
        normals = value['normals']
        normal = tuple(sum(vector[index] for vector in normals)
                       for index in range(3))
        length = math.sqrt(sum(component * component for component in normal))
        orientation = tuple(component / length for component in normal) \
            if length > 1e-12 else (0.0, 0.0, 1.0)
        region = tuple((float(point.x), float(point.y)) for point in points)
        z_values = [float(point.z) for point in points]
        prerequisites = () if layer_id == 0 else (island_id,)
        records.append(PrintIsland(
            island_id=island_id,
            layer_id=layer_id,
            region_xy=region,
            height_range=(min(z_values), max(z_values)),
            required_orientation=orientation,
            connected_segment_ids=tuple(value['segment_ids']),
            completed_material_length_mm=0.0,
            remaining_material_length_mm=float(value['length']),
            prerequisite_island_ids=prerequisites,
        ))
    return tuple(records)


def require_triangles(mesh):
    """Refuse a missing or empty mesh."""
    if mesh is None or len(mesh.faces) == 0:
        raise ValueError('A triangle mesh is required')


def analyze_mesh(mesh):
    """Return basic geometry facts used before generating CSV data."""
    require_triangles(mesh)
    parents = list(range(len(mesh.faces)))

    def find(face):
        while parents[face] != face:
            parents[face] = parents[parents[face]]
            face = parents[face]
        return face

    for first, second in mesh.face_adjacency:
        first_root, second_root = find(int(first)), find(int(second))
        if first_root != second_root:
            parents[second_root] = first_root
    bounds = mesh.bounds
    return {
        'vertices': len(mesh.vertices),
        'faces': len(mesh.faces),
        'components': len({find(face) for face in range(len(mesh.faces))}),
        'watertight': bool(mesh.is_watertight),
        'size': tuple(map(float, bounds[1] - bounds[0])),
    }


def export_csv(segments, filename):
    """Write generated extrusion segments to a CSV file."""
    header = ['segment_type', 'layer', 'x_mm', 'y_mm', 'z_mm',
              'nx', 'ny', 'nz', 'e_est_mm', 'f_mm_min', 'segment_id',
              'island_id', 'layer_id', 'motion_type', 'extruding', 'extrusion_model']
    with Path(filename).open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        for segment in segments:
            for point in segment.points:
                writer.writerow([segment.kind, point.layer, point.x, point.y,
                                 point.z, point.nx, point.ny, point.nz,
                                 point.e, point.f, segment.segment_id,
                                 segment.island_id, segment.layer_id,
                                 segment.motion_type, segment.extruding,
                                 segment.extrusion_model])
