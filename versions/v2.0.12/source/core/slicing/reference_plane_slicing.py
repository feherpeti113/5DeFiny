"""TASK-02.7.6B.VIS-01 – reference plane slicing (visual preview only).

Reference plane system
----------------------
* 72 directed tilt directions: direction index j = 1…72, azimuth φ_j = (j − 1)·5°
  (0…355°, measured from +X toward +Y).
* 36 full planes: plane index i = 1…36, azimuth θ_i = (i − 1)·5° (0…175°). Full
  plane i is the vertical plane that contains the tilt directions θ_i and
  θ_i + 180°, i.e. direction indices i and i + 36. A direction belongs to plane
  ((j − 1) mod 36) + 1.
* A reference plane is placed by (direction j, tilt t, Z level z): it passes through
  the pivot (x_c, y_c, z) – x_c, y_c = model XY bounding box centre – and its normal is

      n = (sin t·cos φ_j, sin t·sin φ_j, cos t),

  so t = 0 is the horizontal plane Z = z and the plane rises toward −φ_j. In-plane
  basis: v = (−sin φ, cos φ, 0) (horizontal), u = v × n (along the tilt direction).

These are REFERENCE planes for a visual check, not final print layers. Nothing here
uses the machine kinematics, collision checks or GEOM_BOUND_V2.

Slicing
-------
Each vertex gets a signed distance d = (p − o)·n and a side (d ≥ 0). A triangle with
vertices on both sides is cut on exactly two of its edges; the cut point of an edge
is computed once per mesh edge (identified by its sorted vertex pair), so the two
triangles sharing an edge produce the same point and contours are chained exactly
by edge identity (no distance-based merging). On a closed 2-manifold mesh every cut
edge has two cut triangles, so every chain closes.

Status (visual classification only)
-----------------------------------
DEGENERATE_SLICE  the plane contains mesh faces, or a chain is open / non-manifold,
                  or only zero-size fragments were found;
EMPTY_SLICE       no intersection;
MULTI_CONTOUR_SLICE more than one closed contour;
VISIBLE_SLICE     exactly one closed contour.
"usable" = VISIBLE or MULTI_CONTOUR and tilt ≤ the machine profile's max tilt.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property
import math
from typing import List, Optional, Tuple

import numpy as np

from core.mesh_identity import mesh_arrays, representation_sha256
from core.slicing import interrupt
from core.unique_rows import unique_rows

PLANE_COUNT = 36
DIRECTION_COUNT = 72
ANGLE_STEP_DEG = 5.0
Z_LEVELS_MM = tuple(float(z) for z in range(0, 101, 10))
TILT_RANGE_DEG = (0.0, 30.0)
DEFAULT_MAX_TILT_DEG = 30.0           # config-v1.2 (machine_profiles.build_machine)

VISIBLE_SLICE = 'VISIBLE_SLICE'
EMPTY_SLICE = 'EMPTY_SLICE'
DEGENERATE_SLICE = 'DEGENERATE_SLICE'
MULTI_CONTOUR_SLICE = 'MULTI_CONTOUR_SLICE'
STATUSES = (VISIBLE_SLICE, EMPTY_SLICE, DEGENERATE_SLICE, MULTI_CONTOUR_SLICE)

_REL_TOL = 1e-9          # distance tolerance relative to the model diagonal

# Identity of the ``slice_mesh`` output contract, part of every SliceCache key
# (TASK-MATH-04). It covers the fixed constants inside ``slice_mesh`` (fragment
# length factor 10, tangent-loop grid 1e3·tol, usable-tilt slack 1e-9 °); ``_REL_TOL``
# is keyed separately. Change it whenever ``slice_mesh`` can return a different result
# for the same mesh, plane and max tilt.
SLICE_ALGORITHM_VERSION = 'FIVEAXIS_REFERENCE_PLANE_SLICE_V1'


# ---------------------------------------------------------------------------
# Plane system
# ---------------------------------------------------------------------------

def _check_index(value, count, name):
    if int(value) != value or not 1 <= int(value) <= count:
        raise ValueError(f'{name}: 1…{count} közötti egész kell, kaptam: {value}')
    return int(value)


def direction_azimuth(direction_index: int) -> float:
    return (_check_index(direction_index, DIRECTION_COUNT, 'irányindex') - 1) * ANGLE_STEP_DEG


def plane_azimuth(plane_index: int) -> float:
    return (_check_index(plane_index, PLANE_COUNT, 'síkindex') - 1) * ANGLE_STEP_DEG


def plane_of_direction(direction_index: int) -> int:
    return (_check_index(direction_index, DIRECTION_COUNT, 'irányindex') - 1) % PLANE_COUNT + 1


def directions_of_plane(plane_index: int) -> Tuple[int, int]:
    i = _check_index(plane_index, PLANE_COUNT, 'síkindex')
    return i, i + PLANE_COUNT


def direction_for_plane(plane_index: int, keep_side_of: int) -> int:
    """The direction of ``plane_index`` on the same side (first/second half) as a direction."""
    first, second = directions_of_plane(plane_index)
    return second if _check_index(keep_side_of, DIRECTION_COUNT, 'irányindex') > PLANE_COUNT \
        else first


def plane_table() -> dict:
    """Parameters of the whole reference plane system (JSON-safe)."""
    return {
        'plane_count': PLANE_COUNT, 'direction_count': DIRECTION_COUNT,
        'angle_step_deg': ANGLE_STEP_DEG, 'z_levels_mm': list(Z_LEVELS_MM),
        'tilt_range_deg': list(TILT_RANGE_DEG),
        'normal': 'n = (sin t·cos φ, sin t·sin φ, cos t); pivot = (model XY bbox centre, z)',
        'in_plane_basis': 'v = (−sin φ, cos φ, 0); u = v × n',
        'planes': [{'plane_index': i, 'azimuth_deg': plane_azimuth(i),
                    'directions': list(directions_of_plane(i)),
                    'direction_azimuths_deg': [direction_azimuth(j)
                                               for j in directions_of_plane(i)]}
                   for i in range(1, PLANE_COUNT + 1)],
        'directions': [{'direction_index': j, 'azimuth_deg': direction_azimuth(j),
                        'plane_index': plane_of_direction(j),
                        'unit_vector_xy': [round(math.cos(math.radians(direction_azimuth(j))), 12),
                                           round(math.sin(math.radians(direction_azimuth(j))), 12)]}
                       for j in range(1, DIRECTION_COUNT + 1)],
    }


@dataclass(frozen=True)
class ReferencePlane:
    direction_index: int
    tilt_deg: float
    z_level_mm: float
    origin: Tuple[float, float, float]
    normal: Tuple[float, float, float]
    u: Tuple[float, float, float]
    v: Tuple[float, float, float]

    @classmethod
    def make(cls, direction_index, tilt_deg, z_level_mm, pivot_xy=(0.0, 0.0)):
        j = _check_index(direction_index, DIRECTION_COUNT, 'irányindex')
        t = float(tilt_deg)
        if not math.isfinite(t) or not 0.0 <= t < 90.0:
            raise ValueError(f'dőlés: 0 ≤ t < 90° kell, kaptam: {tilt_deg}')
        z = float(z_level_mm)
        if not math.isfinite(z):
            raise ValueError('a Z-szint legyen véges')
        phi, tr = math.radians(direction_azimuth(j)), math.radians(t)
        n = np.array([math.sin(tr) * math.cos(phi), math.sin(tr) * math.sin(phi), math.cos(tr)])
        v = np.array([-math.sin(phi), math.cos(phi), 0.0])
        u = np.cross(v, n)
        o = (float(pivot_xy[0]), float(pivot_xy[1]), z)
        return cls(j, t, z, o, tuple(n), tuple(u), tuple(v))

    @property
    def plane_index(self) -> int:
        return plane_of_direction(self.direction_index)

    @property
    def azimuth_deg(self) -> float:
        return direction_azimuth(self.direction_index)

    def signed_distance(self, points) -> np.ndarray:
        return (np.asarray(points, dtype=float) - np.asarray(self.origin)) @ np.asarray(self.normal)

    def to_plane_coords(self, points) -> np.ndarray:
        rel = np.asarray(points, dtype=float).reshape(-1, 3) - np.asarray(self.origin)
        return np.column_stack((rel @ np.asarray(self.u), rel @ np.asarray(self.v)))

    def quad(self, half_size) -> np.ndarray:
        """Four corners of a square patch of the plane (for drawing)."""
        o, u, v = (np.asarray(a) for a in (self.origin, self.u, self.v))
        h = float(half_size)
        return np.array([o - h * u - h * v, o + h * u - h * v, o + h * u + h * v,
                         o - h * u + h * v])

    def to_json(self) -> dict:
        return {'plane_index': self.plane_index, 'direction_index': self.direction_index,
                'direction_azimuth_deg': self.azimuth_deg, 'tilt_deg': self.tilt_deg,
                'z_level_mm': self.z_level_mm, 'origin': list(self.origin),
                'normal': list(self.normal), 'u': list(self.u), 'v': list(self.v)}


# ---------------------------------------------------------------------------
# Mesh preparation
# ---------------------------------------------------------------------------

class EdgeFaceCount(Mapping):
    """Sorted vertex pair → number of triangles on that edge (immutable, sorted).

    Two sorted arrays: filling a dict took seconds on a model of a million triangles."""

    def __init__(self, vertex_count, faces):
        self._n = max(int(vertex_count), 1)
        edges = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]),
                        axis=1)
        self._keys, self._counts = np.unique(self._packed(edges), return_counts=True)

    def _packed(self, pairs):
        return pairs[:, 0] * self._n + pairs[:, 1]

    def of(self, pairs):
        """Counts of many sorted vertex pairs, an (N, 2) array; 0 for a pair without triangle."""
        keys = self._packed(pairs)
        at = np.minimum(np.searchsorted(self._keys, keys), max(len(self._keys) - 1, 0))
        if not len(self._keys):
            return np.zeros(len(keys), dtype=np.intp)
        return np.where(self._keys[at] == keys, self._counts[at], 0)

    def __getitem__(self, pair):
        a, b = pair
        if 0 <= a < self._n and 0 <= b < self._n:
            count = int(self.of(np.array([[a, b]], dtype=np.int64))[0])
            if count:
                return count
        raise KeyError(pair)

    def __iter__(self):
        return (divmod(key, self._n) for key in self._keys.tolist())

    def __len__(self):
        return len(self._keys)

    def items(self):
        return dict(zip(self, self._counts.tolist())).items()

    def values(self):
        return dict(self.items()).values()


@dataclass(frozen=True, init=False, eq=False)
class MeshData:
    """Immutable prepared mesh; array properties expose fresh read-only views."""

    _vertices_bytes: bytes = field(repr=False)
    _faces_bytes: bytes = field(repr=False)
    _bounds_bytes: bytes = field(repr=False)
    edge_face_count: EdgeFaceCount = field(repr=False)

    def __init__(self, vertices, faces, edge_face_count=None, bounds=None):
        v, f = mesh_arrays(vertices, faces)
        object.__setattr__(self, '_vertices_bytes', v.tobytes())
        object.__setattr__(self, '_faces_bytes', f.tobytes())
        v, f = self.vertices, self.faces
        edge_counts = EdgeFaceCount(len(v), f)
        mesh_bounds = np.array([v.min(axis=0), v.max(axis=0)], dtype='<f8')
        if edge_face_count is not None and edge_face_count != edge_counts:
            raise ValueError('A háló élszámai eltérnek a háromszögindexekből számított értékektől.')
        if bounds is not None and not np.array_equal(bounds, mesh_bounds):
            raise ValueError('A háló határai eltérnek a csúcspontokból számított értékektől.')
        object.__setattr__(self, 'edge_face_count', edge_counts)
        object.__setattr__(self, '_bounds_bytes', mesh_bounds.tobytes())

    def scaled(self, factor) -> 'MeshData':
        """``MeshData(vertices * factor, faces)`` without counting the same edges again."""
        v, _ = mesh_arrays(self.vertices * float(factor), self.faces)
        other = object.__new__(MeshData)
        bounds = np.array([v.min(axis=0), v.max(axis=0)], dtype='<f8')
        for name, value in (('_vertices_bytes', v.tobytes()), ('_faces_bytes', self._faces_bytes),
                            ('_bounds_bytes', bounds.tobytes()),
                            ('edge_face_count', self.edge_face_count)):
            object.__setattr__(other, name, value)
        return other

    @property
    def vertices(self) -> np.ndarray:
        return np.frombuffer(self._vertices_bytes, dtype='<f8').reshape(-1, 3)

    @property
    def faces(self) -> np.ndarray:
        return np.frombuffer(self._faces_bytes, dtype='<i8').reshape(-1, 3)

    @property
    def bounds(self) -> np.ndarray:
        return np.frombuffer(self._bounds_bytes, dtype='<f8').reshape(2, 3)

    @cached_property
    def representation_sha256(self) -> str:
        return representation_sha256(self)

    @property
    def diagonal(self) -> float:
        return float(np.linalg.norm(self.bounds[1] - self.bounds[0]))

    @property
    def pivot_xy(self) -> Tuple[float, float]:
        c = (self.bounds[0] + self.bounds[1]) / 2.0
        return float(c[0]), float(c[1])


def prepare_mesh(mesh=None, *, vertices=None, faces=None) -> MeshData:
    """Accept a trimesh-like object or arrays; merge exactly coincident vertices."""
    if mesh is not None:
        vertices, faces = mesh.vertices, mesh.faces
    v, f = mesh_arrays(np.asarray(vertices).reshape(-1, 3),
                       np.asarray(faces).reshape(-1, 3))
    if not len(f):
        raise ValueError('üres háló')
    v, inverse = unique_rows(v)
    f = inverse.reshape(-1)[f]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    return MeshData(v, f)


# ---------------------------------------------------------------------------
# Slicing
# ---------------------------------------------------------------------------

@dataclass
class Contour:
    points: np.ndarray              # (N, 3) world points in chain order
    points_2d: np.ndarray           # (N, 2) in the plane basis (u, v)
    closed: bool
    length_mm: float
    area_mm2: float                 # signed area in (u, v); 0 for open chains
    nesting_depth: int = 0          # 0 = outer, 1 = hole, 2 = island in a hole …

    def to_json(self, decimals=6) -> dict:
        return {'closed': self.closed, 'points': int(len(self.points)),
                'length_mm': round(self.length_mm, decimals),
                'area_mm2': round(self.area_mm2, decimals),
                'nesting_depth': self.nesting_depth,
                'role': ('outer' if self.nesting_depth % 2 == 0 else 'hole') if self.closed
                else 'open',
                'xyz': np.round(self.points, decimals).tolist(),
                'uv': np.round(self.points_2d, decimals).tolist()}


@dataclass
class SliceResult:
    plane: ReferencePlane
    contours: List[Contour]
    status: str
    usable: bool
    warnings: List[str] = field(default_factory=list)
    segment_count: int = 0
    touching_vertices: int = 0
    coplanar_faces: int = 0
    open_chains: int = 0
    nonmanifold_edges: int = 0
    max_tilt_deg: float = DEFAULT_MAX_TILT_DEG
    mesh_sha256: Optional[str] = None

    @property
    def contour_count(self) -> int:
        return sum(1 for c in self.contours if c.closed)

    @property
    def total_length_mm(self) -> float:
        return float(sum(c.length_mm for c in self.contours))

    @property
    def empty(self) -> bool:
        return not self.contours

    def summary(self) -> dict:
        return {'plane_index': self.plane.plane_index,
                'direction_index': self.plane.direction_index,
                'direction_azimuth_deg': self.plane.azimuth_deg,
                'tilt_deg': self.plane.tilt_deg, 'z_level_mm': self.plane.z_level_mm,
                'status': self.status, 'usable': self.usable,
                'contour_count': self.contour_count,
                'open_chains': self.open_chains,
                'total_contour_length_mm': round(self.total_length_mm, 6),
                'slice_empty': self.empty, 'segments': self.segment_count,
                'touching_vertices': self.touching_vertices,
                'coplanar_faces': self.coplanar_faces,
                'nonmanifold_edges': self.nonmanifold_edges,
                'max_tilt_deg': self.max_tilt_deg, 'warnings': list(self.warnings)}

    def to_json(self) -> dict:
        out = self.summary()
        out['plane'] = self.plane.to_json()
        out['contours'] = [c.to_json() for c in self.contours]
        return out


def _shoelace(p2):
    x, y = p2[:, 0], p2[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _inside(point, poly):
    """Even-odd point in polygon (2D)."""
    x, y = point
    xs, ys = poly[:, 0], poly[:, 1]
    xj, yj = np.roll(xs, 1), np.roll(ys, 1)
    cross = (ys > y) != (yj > y)
    with np.errstate(divide='ignore', invalid='ignore'):
        xt = (xj - xs) * (y - ys) / (yj - ys) + xs
    return bool(np.count_nonzero(cross & (x < xt)) % 2)


def _cut_edges(faces, side, vertex_count):
    """The mesh edges cut by the plane (sorted vertex pairs, in the order of the triangles)
    and, for every cut triangle, the rows of its two cut edges."""
    s0, s1, s2 = side[faces[:, 0]], side[faces[:, 1]], side[faces[:, 2]]
    cut = np.flatnonzero((s0 != s1) | (s1 != s2))
    tri, s0, s1, s2 = faces[cut], s0[cut], s1[cut], s2[cut]
    e01, e12, e20 = (np.sort(tri[:, pair], axis=1) for pair in ([0, 1], [1, 2], [2, 0]))
    first = np.where((s0 != s1)[:, None], e01, e12)
    second = np.where(((s0 != s1) & (s1 != s2))[:, None], e12, e20)
    pairs = np.stack([first, second], axis=1).reshape(-1, 2)
    _, at, inverse = np.unique(pairs[:, 0] * max(vertex_count, 1) + pairs[:, 1],
                               return_index=True, return_inverse=True)
    order = np.argsort(at)
    row = np.empty(len(order), dtype=np.intp)
    row[order] = np.arange(len(order))
    return pairs[at[order]], row[inverse].reshape(-1, 2)


def _chains(adjacency):
    """(rows in order, closed) of every chain: first the open ones, from the nodes with one
    neighbour, then the loops."""
    visited = bytearray(len(adjacency))
    chains = []
    starts = [k for k, n in enumerate(adjacency) if len(n) == 1] + list(range(len(adjacency)))
    for start in starts:
        if visited[start]:
            continue
        chain, cur = [], start
        while cur is not None:
            chain.append(cur)
            visited[cur] = 1
            last, cur = cur, next((k for k in adjacency[cur] if not visited[k]), None)
        chains.append((chain, len(chain) > 2 and start in adjacency[last]))
    return chains


def _identical_loops(loops, grid):
    """The loops whose points, rounded to ``grid``, are the points of another loop, too."""
    boxes, groups = {}, {}
    for c in loops:
        rounded = np.round(c.points / grid).astype(np.int64)
        box = (*rounded.min(axis=0).tolist(), *rounded.max(axis=0).tolist())
        boxes.setdefault(box, []).append((c, rounded))
    for box, members in boxes.items():
        if len(members) > 1:                     # equal point sets have equal boxes
            for c, rounded in members:
                groups.setdefault(frozenset(map(tuple, rounded.tolist())), []).append(c)
    return [c for g in groups.values() if len(g) > 1 for c in g]


def _set_nesting_depths(loops):
    """Nesting depth of a loop = the number of loops with a larger area around its first
    point. Only loops whose bounding box contains the point are looked at: outside the box
    ``_inside`` is always False (the margin covers its rounding)."""
    if not loops:
        return
    area = np.array([abs(c.area_mm2) for c in loops])
    low = np.array([c.points_2d.min(axis=0) for c in loops])
    high = np.array([c.points_2d.max(axis=0) for c in loops])
    margin = 1e-9 * float(max(np.abs(low).max(), np.abs(high).max()))
    low, high = low - margin, high + margin
    for c, size in zip(loops, area):
        interrupt.check()
        point = c.points_2d[0]
        around = (area > size) & ((low <= point) & (point <= high)).all(axis=1)
        c.nesting_depth = sum(_inside(point, loops[k].points_2d)
                              for k in np.flatnonzero(around))


def slice_mesh(mesh, plane: ReferencePlane, *, max_tilt_deg=DEFAULT_MAX_TILT_DEG) -> SliceResult:
    """Intersect a mesh (MeshData or trimesh-like) with a reference plane."""
    md = mesh if isinstance(mesh, MeshData) else prepare_mesh(mesh)
    V, Fc = md.vertices, md.faces
    tol = _REL_TOL * max(md.diagonal, 1.0)
    d = plane.signed_distance(V)
    warnings = []
    near = np.abs(d) <= tol
    touching = int(np.count_nonzero(near))
    coplanar = int(np.count_nonzero(near[Fc].all(axis=1))) if touching else 0
    ends, segments = _cut_edges(Fc, d >= 0.0, len(V))
    di, dj = d[ends[:, 0]], d[ends[:, 1]]
    start = V[ends[:, 0]]
    cut_points = start + (di / (di - dj))[:, None] * (V[ends[:, 1]] - start)
    adjacency = [[] for _ in range(len(ends))]
    for one, other in segments.tolist():
        adjacency[one].append(other)
        adjacency[other].append(one)
    nonmanifold = sum(1 for n in adjacency if len(n) > 2)
    nonmanifold_edges = int(np.count_nonzero(md.edge_face_count.of(ends) != 2))
    chains = _chains(adjacency)
    contours = []
    fragments = 0
    for chain, closed in chains:
        interrupt.check()
        pts = cut_points[chain]
        p2 = plane.to_plane_coords(pts)
        loop = np.vstack([pts, pts[:1]]) if closed else pts
        length = float(np.linalg.norm(np.diff(loop, axis=0), axis=1).sum())
        area = _shoelace(p2) if closed else 0.0
        if closed and (length <= 10 * tol or abs(area) <= tol * max(length, tol)):
            fragments += 1
            continue
        contours.append(Contour(pts, p2, closed, length, area))
    # Tangency along a line of on-plane vertices (e.g. the top ring of a torus) gives two
    # geometrically identical loops from the faces on either side: drop such pairs.
    grid = max(tol * 1e3, 1e-12)
    tangent = _identical_loops([c for c in contours if c.closed], grid)
    contours = [c for c in contours if not any(c is t for t in tangent)]
    closed_c = [c for c in contours if c.closed]
    _set_nesting_depths(closed_c)
    open_chains = sum(1 for c in contours if not c.closed)
    if touching:
        warnings.append(f'{touching} csúcs a síkon (|d| ≤ {tol:.1e} mm)')
    if coplanar:
        warnings.append(f'{coplanar} háromszög a síkban fekszik')
    if open_chains:
        warnings.append(f'{open_chains} nyitott lánc (nem zárt háló vagy lyuk)')
    if nonmanifold or nonmanifold_edges:
        warnings.append(f'{max(nonmanifold, nonmanifold_edges)} nem-manifold él a metszetben')
    if fragments:
        warnings.append(f'{fragments} nulla méretű kontúrtöredék elhagyva')
    if tangent:
        warnings.append(f'{len(tangent)} egybeeső (érintő) hurok elhagyva')
    touch_only = touching and not closed_c
    if touch_only:
        warnings.append('a sík csak érinti a modellt (pont/él/lap), nincs zárt kontúr')
    if coplanar or open_chains or nonmanifold or nonmanifold_edges or tangent or \
            (fragments and not closed_c) or touch_only:
        status = DEGENERATE_SLICE
    elif not contours:
        status = EMPTY_SLICE
    elif len(closed_c) > 1:
        status = MULTI_CONTOUR_SLICE
    else:
        status = VISIBLE_SLICE
    usable = status in (VISIBLE_SLICE, MULTI_CONTOUR_SLICE) and \
        plane.tilt_deg <= float(max_tilt_deg) + 1e-9
    if plane.tilt_deg > float(max_tilt_deg) + 1e-9:
        warnings.append(f'a dőlés ({plane.tilt_deg:g}°) meghaladja a profil '
                        f'{float(max_tilt_deg):g}°-os határát')
    return SliceResult(plane, contours, status, usable, warnings, len(segments), touching,
                       coplanar, open_chains, nonmanifold_edges, float(max_tilt_deg),
                       mesh_sha256=md.representation_sha256)


def slice_at(mesh, direction_index, tilt_deg, z_level_mm, *, max_tilt_deg=DEFAULT_MAX_TILT_DEG,
             pivot_xy: Optional[Tuple[float, float]] = None) -> SliceResult:
    md = mesh if isinstance(mesh, MeshData) else prepare_mesh(mesh)
    plane = ReferencePlane.make(direction_index, tilt_deg, z_level_mm,
                                md.pivot_xy if pivot_xy is None else pivot_xy)
    return slice_mesh(md, plane, max_tilt_deg=max_tilt_deg)
