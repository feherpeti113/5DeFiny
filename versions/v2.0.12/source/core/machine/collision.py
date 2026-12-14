"""Conservative, transform-consistent collision checks for the simulator.

The checker uses the same :class:`BuildPlateTransform` as the renderer. The
head and structure boxes are approximations until the real geometry is
validated. Triangle tests distinguish plate and mesh contacts from overlaps
of enclosing world-space boxes.
"""
from __future__ import annotations
from dataclasses import dataclass, field, replace
import importlib.util
import math
from pathlib import Path
import sys

import numpy as np

try:
    from .build_plate_transform import BuildPlateTransform
except ImportError:  # unittest discovery loads this file as a top-level module
    _transform_path = Path(__file__).with_name('build_plate_transform.py')
    _transform_spec = importlib.util.spec_from_file_location(
        '_fiveaxis_collision_build_plate_transform', _transform_path)
    if _transform_spec is None or _transform_spec.loader is None:
        raise ImportError(f'Nem tölthető be a tárgyasztal-transzformáció: {_transform_path}')
    _transform_module = importlib.util.module_from_spec(_transform_spec)
    sys.modules[_transform_spec.name] = _transform_module
    _transform_spec.loader.exec_module(_transform_module)
    BuildPlateTransform = _transform_module.BuildPlateTransform


# SPHERE-FIX-01: legacy, unvalidated frame posts (original 40 mm layout, UNKNOWN
# status). Not used by default. Re-enable only with measured geometry.
LEGACY_FRAME_POST_BOUNDS_UNVALIDATED = (
    ((-20.0, -20.0, -100.0), (-2.0, 60.0, 100.0)),
    ((42.0, -20.0, -100.0), (60.0, 60.0, 100.0)),
)
FRAME_GEOMETRY_STATUS = 'UNKNOWN'


@dataclass(frozen=True)
class Aabb:
    minimum: np.ndarray
    maximum: np.ndarray

    @classmethod
    def from_points(cls, points):
        points = np.asarray(points, dtype=float).reshape(-1, 3)
        if not len(points) or not np.isfinite(points).all():
            raise ValueError('Az ütközési geometria véges 3D pontokat igényel.')
        return cls(points.min(axis=0), points.max(axis=0))

    @classmethod
    def from_center_size(cls, center, size):
        center = np.asarray(center, dtype=float)
        size = np.asarray(size, dtype=float)
        if center.shape != (3,) or size.shape != (3,) or np.any(size < 0):
            raise ValueError('Érvénytelen AABB középpont vagy méret.')
        half = size / 2.0
        return cls(center - half, center + half)

    @property
    def corners(self):
        return np.array([
            [x, y, z]
            for x in (self.minimum[0], self.maximum[0])
            for y in (self.minimum[1], self.maximum[1])
            for z in (self.minimum[2], self.maximum[2])
        ], dtype=float)

    def distance_to(self, other):
        gap = np.maximum(
            np.maximum(self.minimum - other.maximum,
                       other.minimum - self.maximum), 0.0)
        return float(math.sqrt(float(np.dot(gap, gap))))

    def overlaps(self, other):
        return bool(np.all(self.minimum <= other.maximum)
                    and np.all(other.minimum <= self.maximum))

    def expanded(self, padding):
        padding = float(padding)
        return Aabb(self.minimum - padding, self.maximum + padding)


@dataclass(frozen=True)
class CollisionContact:
    kind: str
    distance_mm: float
    volume: Aabb
    allowed: bool = False
    object_a: str = ''
    object_b: str = ''
    nearest_point_a: tuple | None = None
    nearest_point_b: tuple | None = None
    penetration_depth_mm: float = 0.0


@dataclass(frozen=True)
class CollisionReport:
    contacts: tuple = ()
    future_contacts: tuple = ()
    sampled_states: int = 1
    minimum_distance_checked: float | None = None
    future_minimum_distance_checked: float | None = None
    # TASK-02.1 component provider diagnostics (empty without a provider):
    # part pairs whose world AABBs overlap but whose exact geometry does not
    # touch (never a collision), and parts that could not be checked.
    aabb_only_candidates: tuple = ()
    unchecked_components: tuple = ()

    @property
    def collided(self):
        return any(not contact.allowed for contact in self.contacts)

    @property
    def minimum_distance_mm(self):
        if self.minimum_distance_checked is not None:
            return self.minimum_distance_checked
        distances = [contact.distance_mm for contact in self.contacts]
        return min(distances) if distances else None

    @property
    def future_minimum_distance_mm(self):
        if self.future_minimum_distance_checked is not None:
            return self.future_minimum_distance_checked
        distances = [contact.distance_mm for contact in self.future_contacts]
        return min(distances) if distances else None

    @property
    def collision_boxes(self):
        """Actual forbidden volumes to draw red."""
        return tuple(contact.volume for contact in self.contacts
                     if not contact.allowed)

    @property
    def future_collision_boxes(self):
        """Future-STL diagnostic volumes to draw orange."""
        return tuple(contact.volume for contact in self.future_contacts
                     if not contact.allowed)


@dataclass(frozen=True)
class MaterialCell:
    volume: Aabb
    label: str


class MaterialSpatialIndex:
    """Uniform spatial hash for finite deposited-material volumes."""

    def __init__(self, cells, cell_size):
        self.cell_size = float(cell_size)
        self.cells = []
        self._buckets = {}
        for cell in cells:
            self.add(cell)

    def add(self, cell):
        """Add one finite material cell without rebuilding existing buckets."""
        index = len(self.cells)
        self.cells.append(cell)
        lower = np.floor(cell.volume.minimum / self.cell_size).astype(int)
        upper = np.floor(cell.volume.maximum / self.cell_size).astype(int)
        for ix in range(lower[0], upper[0] + 1):
            for iy in range(lower[1], upper[1] + 1):
                for iz in range(lower[2], upper[2] + 1):
                    self._buckets.setdefault((ix, iy, iz), []).append(index)

    def query(self, volume):
        volume = volume.expanded(self.cell_size)
        lower = np.floor(volume.minimum / self.cell_size).astype(int)
        upper = np.floor(volume.maximum / self.cell_size).astype(int)
        indexes = set()
        for ix in range(lower[0], upper[0] + 1):
            for iy in range(lower[1], upper[1] + 1):
                for iz in range(lower[2], upper[2] + 1):
                    indexes.update(self._buckets.get((ix, iy, iz), ()))
        return (self.cells[index] for index in sorted(indexes))


MATERIAL_INDEX_REFERENCE = 'SPATIAL_HASH_V0'
MATERIAL_INDEX_CANDIDATE = 'MATERIAL_CANDIDATE_INDEX_V1'
MATERIAL_INDEX_KERNELS = (MATERIAL_INDEX_REFERENCE, MATERIAL_INDEX_CANDIDATE)
# Relative bound of |stacked − per-cell| world coordinates (see MaterialCandidateIndex).
_WORLD_DISCREPANCY_REL = 2.0 ** -46
_WORLD_DISCREPANCY_ABS = 2.0 ** -1000


class MaterialCandidateIndex:
    """TASK-MATH-16: same ``query`` result as a ``MaterialSpatialIndex`` built by
    ``CollisionWorld._material_index`` (MATERIAL_CANDIDATE_INDEX_V1).

    The reference index computes every cell's world AABB in Python
    (``transform.local_to_world`` per move, ``Aabb.from_points``, padding) and
    hashes it into ``spatial_cell_mm`` buckets; ``query`` returns, in index order,
    every cell that shares a bucket with the query volume expanded by one cell.
    A cell with bucket ranges [lo_c, hi_c] shares a bucket with the query ranges
    [lo_q, hi_q] iff lo_c ≤ hi_q and hi_c ≥ lo_q on every axis (integer intervals).

    Here the moves are kept in plate-local coordinates. A query first selects
    CANDIDATES with all cells transformed at once (one stacked matmul) and every
    bound widened by δ = 2⁻⁴⁶·(|r| + |l|·|B|ᵀ) + 2⁻¹⁰⁰⁰ per coordinate. Both the
    stacked and the per-cell evaluation of r + l·Bᵀ (3 products, 3 sums, any
    order or FMA) are within 2γ₄·(|r| + |l|·|B|ᵀ) of the exact value, γ₄ ≈ 4·2⁻⁵³,
    so they differ by less than δ; with monotone IEEE rounding of −, /, floor the
    widened candidate bucket range contains the exact cell's range, hence every
    cell the reference returns is a candidate. Each candidate is then built by the
    UNCHANGED reference expressions and kept by the exact reference bucket test.
    The result (cells, values, order) is identical; only cells that cannot be
    returned are never built. Nonfinite geometry raises the reference ValueError.
    """

    version = MATERIAL_INDEX_CANDIDATE

    def __init__(self, transform, padding, cell_size):
        self.transform = transform
        self.padding = np.asarray(padding, dtype=float)
        self.cell_size = float(cell_size)
        self._local = []            # plate-local (k, 3) float arrays, k = 1 or 2
        self._labels = []
        self._exact = {}            # index → MaterialCell (reference computation)
        self._bounds = None         # (candidate lower, candidate upper) bucket floors
        self.built = 0              # exact cells computed (diagnostics)

    def __len__(self):
        return len(self._local)

    def add_local(self, local_points, label):
        local = np.asarray(local_points, dtype=float)
        self._local.append(local)
        self._labels.append(label)
        self._bounds = None
        if local.ndim != 2 or local.shape[1:] != (3,) or len(local) not in (1, 2):
            self._cell(len(self._local) - 1)      # irregular: exact now (reference errors)

    def _cell(self, index):
        cell = self._exact.get(index)
        if cell is None:           # the reference add_cell expressions, unchanged
            world = self.transform.local_to_world(self._local[index])
            volume = Aabb.from_points(world)
            cell = MaterialCell(Aabb(volume.minimum - self.padding,
                                     volume.maximum + self.padding), self._labels[index])
            self._exact[index] = cell
            self.built += 1
        return cell

    def _candidate_bounds(self):
        if self._bounds is not None:
            return self._bounds
        regular = [item.ndim == 2 and item.shape[1:] == (3,) and len(item) in (1, 2)
                   for item in self._local]
        local = np.stack([(item if len(item) == 2 else np.repeat(item, 2, axis=0))
                          if ok else np.zeros((2, 3))
                          for item, ok in zip(self._local, regular)])     # (N, 2, 3)
        transform = self.transform
        basis = np.column_stack((transform.x_axis, transform.y_axis, transform.z_axis))
        world = transform.reference_point + local @ basis.T
        if not np.isfinite(world).all():
            bad = int(np.flatnonzero(~np.isfinite(world).reshape(len(local), -1).all(axis=1))[0])
            self._cell(bad)                                   # raises the reference error
            raise ValueError('Az ütközési geometria véges 3D pontokat igényel.')
        scale = np.abs(transform.reference_point) + np.abs(local) @ np.abs(basis).T
        delta = (_WORLD_DISCREPANCY_REL * scale + _WORLD_DISCREPANCY_ABS).max(axis=1)
        lower = np.floor(((world.min(axis=1) - delta) - self.padding) / self.cell_size)
        upper = np.floor(((world.max(axis=1) + delta) + self.padding) / self.cell_size)
        for index in np.flatnonzero(~np.asarray(regular)):          # exact bounds
            cell = self._exact[int(index)]
            lower[index] = np.floor(cell.volume.minimum / self.cell_size)
            upper[index] = np.floor(cell.volume.maximum / self.cell_size)
        self._bounds = (lower, upper)
        return self._bounds

    def query(self, volume):
        """Cells sharing a bucket with ``volume`` expanded by one cell, in index order."""
        volume = volume.expanded(self.cell_size)
        lower = np.floor(volume.minimum / self.cell_size).astype(int)
        upper = np.floor(volume.maximum / self.cell_size).astype(int)
        if not self._local:
            return iter(())
        cand_lower, cand_upper = self._candidate_bounds()
        mask = np.all((cand_lower <= upper) & (cand_upper >= lower), axis=1)
        cells = []
        for index in np.flatnonzero(mask):
            cell = self._cell(int(index))
            cell_lower = np.floor(cell.volume.minimum / self.cell_size).astype(int)
            cell_upper = np.floor(cell.volume.maximum / self.cell_size).astype(int)
            if np.all(cell_lower <= upper) and np.all(cell_upper >= lower):
                cells.append(cell)
        return iter(cells)


@dataclass
class CollisionWorld:
    """Collision policy and conservative head/table geometry."""

    # TASK-MATH-16: material broad-phase kernel. A plain class attribute (not a
    # dataclass field), so world fingerprints and evaluator cache keys are unchanged;
    # both kernels return identical query results. Set it on an instance (or the
    # class) to MATERIAL_INDEX_REFERENCE to run the reference spatial hash.
    material_index_kernel = MATERIAL_INDEX_CANDIDATE

    heater_block_size: tuple = (12.0, 12.0, 8.0)
    heater_block_offset_z: float = 9.0
    head_cover_size: tuple = (24.0, 24.0, 24.0)
    head_cover_offset_z: float = 23.0
    nozzle_size: tuple = (2.0, 2.0, 4.0)
    nozzle_offset_z: float = 0.0
    deposited_radius_mm: float = 0.25
    deposited_height_mm: float = 0.25
    spatial_cell_mm: float = 4.0
    machine_structure_bounds: Aabb | tuple | None = None
    # TASK-02.1: optional machine part provider (MachineGeometryRegistry).
    # None keeps the previous behaviour exactly.
    component_geometry: object | None = None
    check_nozzle_plate_penetration: bool = False
    _material_cache: dict = field(default_factory=dict, init=False,
                                  repr=False)

    # TASK-MATH-16B: incremental material-cache contract. The cache is keyed by the
    # identity of the ``deposited_segments`` list, its transform, bead size, cell size,
    # support list and kernel. It supports APPENDING to the same list object only. Any
    # other change to already indexed entries requires a new list object or an explicit
    # ``reset_material_cache()``. A check that fails while indexing or querying material
    # discards the whole cache (no partial prefix survives), so the next call rebuilds.

    def reset_material_cache(self):
        """Drop the incremental material index (documented reset for non-append edits)."""
        self._material_cache.clear()

    def private_copy(self):
        """``dataclasses.replace`` copy with a fresh material cache that keeps an explicitly
        selected ``material_index_kernel`` (a class attribute, not a dataclass field, so
        ``replace`` alone would silently fall back to the class default)."""
        duplicate = replace(self)
        if 'material_index_kernel' in vars(self):
            duplicate.material_index_kernel = self.material_index_kernel
        return duplicate

    @staticmethod
    def _require_finite_head(machine):
        """TASK-MATH-16B: a non-finite head position is an invalid pose, never clear."""
        head = (machine.head.x, machine.head.y, machine.head.z)
        try:
            finite = all(math.isfinite(float(value)) for value in head)
        except (TypeError, ValueError):
            finite = False
        if not finite:
            raise ValueError('Kinematikai pózhiba: a fejpozíció nem véges 3D pont.')

    def _head_geometry(self, machine):
        self._require_finite_head(machine)
        center = np.array([machine.head.x, machine.head.y, machine.head.z])
        return {
            'heater_block': Aabb.from_center_size(
                center + [0.0, 0.0, self.heater_block_offset_z],
                self.heater_block_size),
            'head_cover': Aabb.from_center_size(
                center + [0.0, 0.0, self.head_cover_offset_z],
                self.head_cover_size),
            'nozzle': Aabb.from_center_size(
                center + [0.0, 0.0, self.nozzle_offset_z], self.nozzle_size),
        }

    @staticmethod
    def _mesh_aabb(transform, mesh, mesh_scale=1.0):
        if mesh is None:
            return None
        bounds = np.asarray(mesh.bounds, dtype=float)
        center = np.array([
            (bounds[0, 0] + bounds[1, 0]) / 2.0,
            (bounds[0, 1] + bounds[1, 1]) / 2.0,
            bounds[0, 2],
        ])
        local = (np.asarray(mesh.vertices, dtype=float) - center)
        local *= float(mesh_scale)
        return Aabb.from_points(transform.local_to_world(local))

    def _material_index(self, transform, deposited_points=None,
                        deposited_segments=None, support_points=None):
        """Build finite material cells and incrementally update the index."""
        radius = float(self.deposited_radius_mm)
        half_height = float(self.deposited_height_mm) / 2.0
        padding = np.array([radius, radius, half_height])

        def point_array(point):
            if hasattr(point, 'x'):
                return [float(point.x), float(point.y), float(point.z)]
            return point

        kernel = self.material_index_kernel
        if kernel not in MATERIAL_INDEX_KERNELS:
            raise ValueError(f'Ismeretlen anyagindex-kernel: {kernel!r}')

        def new_index():
            if kernel == MATERIAL_INDEX_CANDIDATE:
                return MaterialCandidateIndex(transform, padding, self.spatial_cell_mm)
            return MaterialSpatialIndex((), self.spatial_cell_mm)

        def add_cell(index, points, label):
            local_points = np.asarray([point_array(point) for point in points],
                                      dtype=float)
            if isinstance(index, MaterialCandidateIndex):
                index.add_local(local_points, label)
                return
            world = transform.local_to_world(local_points)
            volume = Aabb.from_points(world)
            index.add(MaterialCell(
                Aabb(volume.minimum - padding, volume.maximum + padding), label))

        def add_segment_cells(index, segment):
            if hasattr(segment, 'points'):
                if not bool(getattr(segment, 'extruding', True)):
                    return
                points = tuple(segment.points)
            else:
                points = tuple(segment)
            # Index each finite deposited move separately.  A whole contour
            # must never become a solid AABB that fills the space between its
            # first and last point.
            for first, second in zip(points, points[1:]):
                add_cell(index, (first, second), 'deposited_material')

        if (deposited_segments is not None
                and (len(deposited_segments) > 0 or not deposited_points)):
            transform_key = np.asarray(transform.matrix, dtype=float).tobytes()
            cache_key = (
                id(deposited_segments), transform_key,
                float(self.deposited_radius_mm),
                float(self.deposited_height_mm),
                float(self.spatial_cell_mm), id(support_points),
                len(support_points or ()), kernel,
            )
            cache = self._material_cache
            if (cache.get('key') != cache_key
                    or cache.get('segment_count', 0) > len(deposited_segments)):
                index = new_index()
                cache.clear()
                cache.update(key=cache_key, index=index, segment_count=0)
            else:
                index = cache['index']
            start = int(cache['segment_count'])
            for segment_index in range(start, len(deposited_segments)):
                add_segment_cells(index, deposited_segments[segment_index])
            cache['segment_count'] = len(deposited_segments)
            for point in support_points or ():
                if cache.get('support_count', 0) >= len(support_points or ()):
                    break
                add_cell(index, [point], 'support_material')
                cache['support_count'] = cache.get('support_count', 0) + 1
            return index

        index = new_index()
        for point in deposited_points or ():
            add_cell(index, [point], 'deposited_material')
        for point in support_points or ():
            add_cell(index, [point], 'support_material')
        return index

    @staticmethod
    def _triangle_intersects_aabb(triangle, box):
        """Exact triangle/AABB overlap test using the separating-axis theorem."""
        center = (box.minimum + box.maximum) / 2.0
        half = (box.maximum - box.minimum) / 2.0
        vertices = np.asarray(triangle, dtype=float) - center
        edges = (vertices[1] - vertices[0], vertices[2] - vertices[1],
                 vertices[0] - vertices[2])
        basis = np.eye(3)

        def overlaps(axis):
            length = float(np.dot(axis, axis))
            if length <= 1e-18:
                return True
            projection = vertices @ axis
            radius = float(np.abs(axis) @ half)
            return float(projection.min()) <= radius + 1e-9 and \
                float(projection.max()) >= -radius - 1e-9

        for axis in basis:
            if not overlaps(axis):
                return False
        for edge in edges:
            for axis_basis in basis:
                if not overlaps(np.cross(edge, axis_basis)):
                    return False
        normal = np.cross(edges[0], edges[1])
        if abs(float(np.dot(normal, vertices[0]))) > \
                float(np.abs(normal) @ half) + 1e-9:
            return False
        return True

    def _check_plate_box(self, transform, bounds, triangles, box):
        """Return a conservative clearance and actual plate/box overlap."""
        bounds_gap = bounds.distance_to(box)
        if bounds_gap > 0.0:
            return bounds_gap, False
        box_center = (box.minimum + box.maximum) / 2.0
        box_half = (box.maximum - box.minimum) / 2.0
        normal = transform.z_axis
        plane_gap = (abs(float((box_center - transform.reference_point) @ normal))
                     - float(box_half @ np.abs(normal)))
        if plane_gap > 1e-9:
            return plane_gap, False
        contact = any(self._triangle_intersects_aabb(triangle, box)
                      for triangle in triangles)
        return (0.0, True) if contact else (max(0.0, plane_gap), False)

    @staticmethod
    def _nozzle_plate_penetration(machine, transform, head_bottom_z):
        """Check the exposed nozzle axis for penetration past the bed surface."""
        tip = machine.nozzle_position()
        tip_local = transform.world_to_local(tip)
        depth = -float(tip_local[2]) / float(transform.z_axis[2])
        if depth <= 1e-9 or depth > head_bottom_z - tip[2] + 1e-9:
            return None
        crossing = tip + [0.0, 0.0, depth]
        x, y = transform.world_to_local(crossing)[:2]
        if abs(x) > machine.bed.platform_width / 2 or abs(y) > machine.bed.platform_depth / 2:
            return None
        return CollisionContact('nozzle_build_plate', 0.0, Aabb.from_points((tip, crossing)),
                                object_a='nozzle', object_b='build_plate',
                                nearest_point_a=tuple(tip), nearest_point_b=tuple(crossing),
                                penetration_depth_mm=depth)

    def _mesh_contact_volume(self, transform, mesh, box, mesh_scale=1.0):
        if mesh is None or not len(mesh.faces):
            return None
        bounds = np.asarray(mesh.bounds, dtype=float)
        center = np.array([
            (bounds[0, 0] + bounds[1, 0]) / 2.0,
            (bounds[0, 1] + bounds[1, 1]) / 2.0,
            bounds[0, 2],
        ])
        local_vertices = (np.asarray(mesh.vertices, dtype=float) - center)
        local_vertices *= float(mesh_scale)
        world_vertices = transform.local_to_world(local_vertices)
        for face in np.asarray(mesh.faces, dtype=int):
            triangle = world_vertices[face]
            if self._triangle_intersects_aabb(triangle, box):
                triangle_volume = Aabb.from_points(triangle)
                return Aabb(
                    np.maximum(triangle_volume.minimum, box.minimum),
                    np.minimum(triangle_volume.maximum, box.maximum))
        return None

    def _machine_structures(self, machine):
        """Return explicit machine boxes; the legacy frame posts are disabled.

        SPHERE-FIX-01: the legacy posts were measured for the old 40 mm layout
        and overlap the 100 mm platform, which produced false collisions. Their
        real geometry is UNKNOWN until measured. See SPHERE-FIX-01_REPORT.md.
        """
        if self.machine_structure_bounds is not None:
            if isinstance(self.machine_structure_bounds, Aabb):
                return (self.machine_structure_bounds,)
            return tuple(self.machine_structure_bounds)
        return ()

    @staticmethod
    def _contact(kind, first, second, object_a, object_b,
                 volume_override=None):
        nearest_a = []
        nearest_b = []
        overlap_depths = []
        for axis in range(3):
            if first.maximum[axis] < second.minimum[axis]:
                nearest_a.append(float(first.maximum[axis]))
                nearest_b.append(float(second.minimum[axis]))
            elif second.maximum[axis] < first.minimum[axis]:
                nearest_a.append(float(first.minimum[axis]))
                nearest_b.append(float(second.maximum[axis]))
            else:
                lower = max(first.minimum[axis], second.minimum[axis])
                upper = min(first.maximum[axis], second.maximum[axis])
                midpoint = (lower + upper) / 2.0
                nearest_a.append(float(midpoint))
                nearest_b.append(float(midpoint))
                overlap_depths.append(float(upper - lower))
        penetration = min(overlap_depths) if len(overlap_depths) == 3 else 0.0
        volume = volume_override or Aabb(
            np.maximum(first.minimum, second.minimum),
            np.minimum(first.maximum, second.maximum)) \
            if first.overlaps(second) else Aabb(
                np.minimum(first.minimum, second.minimum),
                np.maximum(first.maximum, second.maximum))
        return CollisionContact(
            kind, first.distance_to(second), volume,
            False, object_a, object_b, tuple(nearest_a), tuple(nearest_b),
            penetration)

    def check_pose(self, machine, future_workpiece=None,
                   deposited_points=None, support_points=None,
                   deposited_segments=None,
                   check_future=True, mesh_scale=1.0):
        """Check one actuator pose in world coordinates.

        ``future_workpiece`` is diagnostic geometry. It is returned in
        ``future_contacts`` and never blocks the actual deposited-material
        check. ``deposited_points`` are plate-local material samples and are
        the only workpiece geometry used for printing-time head collisions.
        """
        self._require_finite_head(machine)          # TASK-MATH-16B: before any decision
        try:
            transform = BuildPlateTransform.from_bed(machine.bed)
        except ValueError as exc:
            raise ValueError(f'Kinematikai pózhiba: {exc}') from exc
        head = self._head_geometry(machine)
        plate_corners = machine.bed.platform_corners()
        plate_bounds = Aabb.from_points(plate_corners)
        plate_triangles = plate_corners[[[0, 1, 2], [0, 2, 3]]]
        structures = self._machine_structures(machine)
        contacts = []
        future_contacts = []
        distances = []
        future_distances = []

        try:
            material_index = self._material_index(
                transform, deposited_points, deposited_segments, support_points)
            for name in ('heater_block', 'head_cover'):
                for material in material_index.query(head[name]):
                    distances.append(head[name].distance_to(material.volume))
                    if head[name].overlaps(material.volume):
                        contacts.append(self._contact(
                            f'{name}_{material.label}', head[name], material.volume,
                            name, material.label))
        except BaseException:
            # TASK-MATH-16B: a failed append (reference: at insertion; candidate: at the
            # deferred query) discards the cache atomically – no duplicated prefix and no
            # stale index survive; the next call rebuilds from the list as it is then.
            self._material_cache.clear()
            raise

        distance, contact = self._check_plate_box(
            transform, plate_bounds, plate_triangles, head['head_cover'])
        distances.append(distance)
        if contact:
            contacts.append(self._contact(
                'head_cover_build_plate', head['head_cover'], plate_bounds,
                'head_cover', 'build_plate'))
        if self.check_nozzle_plate_penetration:
            nozzle_contact = self._nozzle_plate_penetration(
                machine, transform, head['head_cover'].minimum[2])
            if nozzle_contact is not None:
                contacts.append(nozzle_contact)
                distances.append(0.0)
        for structure in structures:
            distance, contact = self._check_plate_box(
                transform, plate_bounds, plate_triangles, structure)
            distances.append(distance)
            if contact:
                contacts.append(self._contact(
                    'build_plate_machine_structure', plate_bounds, structure,
                    'build_plate', 'machine_structure'))

        aabb_only, unchecked = (), ()
        if self.component_geometry is not None:
            parts = self.component_geometry.check(machine)
            for item in parts.contacts:
                contacts.append(CollisionContact(
                    item.kind, float(item.distance_mm),
                    Aabb(np.asarray(item.aabb_min), np.asarray(item.aabb_max)),
                    False, item.component_a, item.component_b))
            distances.extend(distance for _, _, distance in parts.distances
                             if math.isfinite(distance))
            aabb_only, unchecked = parts.aabb_only, parts.unchecked

        if check_future and future_workpiece is not None:
            future = self._mesh_aabb(transform, future_workpiece, mesh_scale)
            for name in ('heater_block', 'head_cover'):
                future_distances.append(head[name].distance_to(future))
                contact_volume = self._mesh_contact_volume(
                    transform, future_workpiece, head[name], mesh_scale)
                if contact_volume is not None:
                    future_contacts.append(self._contact(
                        f'{name}_future_stl', head[name], future,
                        name, 'future_stl', contact_volume))

        return CollisionReport(
            tuple(contacts), tuple(future_contacts), 1,
            min(distances) if distances else None,
            min(future_distances) if future_distances else None,
            tuple(aabb_only), tuple(unchecked))

    def check_motion(self, machine, start_motors, end_motors,
                     start_head, end_head, future_workpiece=None,
                     deposited_points=None, support_points=None,
                     deposited_segments=None,
                     sample_distance_mm=2.0,
                     sample_angle_deg=1.0, check_future=True, mesh_scale=1.0):
        """Check an interpolated motion and raise for kinematically invalid samples."""
        start_motors = np.array(start_motors, dtype=float)
        end_motors = np.array(end_motors, dtype=float)
        start_head = np.asarray(start_head, dtype=float)
        end_head = np.asarray(end_head, dtype=float)
        try:
            start_state = machine.bed.forward_kinematics(start_motors)
            end_state = machine.bed.forward_kinematics(end_motors)
        except ValueError as exc:
            raise ValueError(f'Kinematikai végponthiba: {exc}') from exc

        if (start_head.shape != (3,) or end_head.shape != (3,)
                or not np.isfinite(start_head).all() or not np.isfinite(end_head).all()):
            raise ValueError('A mozgás mindkét végpontjához véges 3D fejpozíció szükséges.')
        rotation_delta = abs((end_state.rotation_deg - start_state.rotation_deg + 180.0)
                             % 360.0 - 180.0)
        yaw_delta = abs((end_state.yaw_deg - start_state.yaw_deg + 180.0)
                        % 360.0 - 180.0)
        steps = max(
            1,
            int(math.ceil(np.linalg.norm(end_motors - start_motors)
                          / max(float(sample_distance_mm), 1e-6))),
            int(math.ceil(abs(end_state.tilt_deg - start_state.tilt_deg)
                          / max(float(sample_angle_deg), 1e-6))),
            int(math.ceil(max(rotation_delta, yaw_delta)
                          / max(float(sample_angle_deg), 1e-6))),
            int(math.ceil(np.linalg.norm(end_head - start_head)
                          / max(float(sample_distance_mm), 1e-6))),
        )
        old_motors = machine.bed.motors.copy()
        old_head = (machine.head.x, machine.head.y, machine.head.z)
        old_gantry = (machine.gantry.x, machine.gantry.y,
                      machine.gantry.a, machine.gantry.b)
        try:
            contacts = []
            future_contacts = []
            distances = []
            future_distances = []
            aabb_only = {}
            unchecked = {}
            for index in range(steps + 1):
                ratio = index / steps
                motors = machine.bed._snap_actuator_roundoff(
                    (1.0 - ratio) * start_motors + ratio * end_motors)
                head = start_head + (end_head - start_head) * ratio
                try:
                    machine.bed.set_actuators(motors)
                except ValueError as exc:
                    raise ValueError(
                        f'Kinematikai hiba a mozgás {index + 1}. mintáján: {exc}') from exc
                machine.set_head_xy(head[0], head[1])
                machine.head.z = float(head[2])
                report = self.check_pose(
                    machine, future_workpiece=future_workpiece,
                    deposited_points=deposited_points,
                    support_points=support_points,
                    deposited_segments=deposited_segments,
                    check_future=check_future, mesh_scale=mesh_scale)
                contacts.extend(report.contacts)
                future_contacts.extend(report.future_contacts)
                for item in report.aabb_only_candidates:
                    aabb_only[item[:2]] = item
                for item in report.unchecked_components:
                    unchecked[item[0]] = item
                if report.minimum_distance_mm is not None:
                    distances.append(report.minimum_distance_mm)
                if report.future_minimum_distance_mm is not None:
                    future_distances.append(report.future_minimum_distance_mm)
                if report.collided:
                    break

            def unique(items):
                result = {}
                for contact in items:
                    key = (contact.kind,
                           tuple(np.round(contact.volume.minimum, 4)),
                           tuple(np.round(contact.volume.maximum, 4)))
                    result[key] = contact
                return tuple(result.values())

            machine.bed.set_actuators(end_motors)
            machine.set_head_xy(end_head[0], end_head[1])
            machine.head.z = float(end_head[2])
            return CollisionReport(unique(contacts), unique(future_contacts),
                                   index + 1,
                                   min(distances) if distances else None,
                                   min(future_distances)
                                   if future_distances else None,
                                   tuple(aabb_only.values()), tuple(unchecked.values()))
        except Exception:
            if machine.bed.motors.flags.writeable:
                machine.bed.motors[:] = old_motors
            machine.head.x, machine.head.y, machine.head.z = old_head
            machine.gantry.x, machine.gantry.y, machine.gantry.a, machine.gantry.b = old_gantry
            raise
