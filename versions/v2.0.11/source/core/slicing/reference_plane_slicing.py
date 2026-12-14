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

from dataclasses import dataclass, field
import math
from typing import List, Optional, Tuple

import numpy as np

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

@dataclass
class MeshData:
    vertices: np.ndarray            # (V, 3), duplicates merged
    faces: np.ndarray               # (F, 3)
    edge_face_count: dict           # sorted vertex pair → number of faces using it
    bounds: np.ndarray              # (2, 3)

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
    v = np.asarray(vertices, dtype=float).reshape(-1, 3)
    f = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    if not len(v) or not len(f):
        raise ValueError('üres háló')
    if not np.isfinite(v).all():
        raise ValueError('a háló nem véges koordinátát tartalmaz')
    v, inverse = np.unique(v, axis=0, return_inverse=True)
    f = inverse.reshape(-1)[f]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    edges = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    keys, counts = np.unique(edges, axis=0, return_counts=True)
    count = {(int(a), int(b)): int(c) for (a, b), c in zip(keys, counts)}
    return MeshData(v, f, count, np.array([v.min(axis=0), v.max(axis=0)]))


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


def slice_mesh(mesh, plane: ReferencePlane, *, max_tilt_deg=DEFAULT_MAX_TILT_DEG) -> SliceResult:
    """Intersect a mesh (MeshData or trimesh-like) with a reference plane."""
    md = mesh if isinstance(mesh, MeshData) else prepare_mesh(mesh)
    V, Fc = md.vertices, md.faces
    tol = _REL_TOL * max(md.diagonal, 1.0)
    d = plane.signed_distance(V)
    pos = d >= 0.0
    warnings = []
    touching = int(np.count_nonzero(np.abs(d) <= tol))
    coplanar = int(np.count_nonzero(np.all(np.abs(d[Fc]) <= tol, axis=1)))
    s = pos[Fc]
    crossing = ~(s.all(axis=1) | (~s).all(axis=1))
    cf = Fc[crossing]
    cs = s[crossing]
    # the two cut edges of each crossing triangle
    seg_keys = []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        cut = cs[:, a] != cs[:, b]
        seg_keys.append(np.where(cut[:, None], np.sort(cf[:, [a, b]], axis=1), -1))
    stacked = np.stack(seg_keys, axis=1)                       # (K, 3, 2)
    segments = []
    for tri in stacked:
        ks = [tuple(int(x) for x in e) for e in tri if e[0] >= 0]
        if len(ks) == 2:
            segments.append((ks[0], ks[1]))
    points = {}

    def cut_point(key):
        p = points.get(key)
        if p is None:
            i, j = key
            di, dj = d[i], d[j]
            t = di / (di - dj)
            p = V[i] + t * (V[j] - V[i])
            points[key] = p
        return p

    adjacency = {}
    for k1, k2 in segments:
        adjacency.setdefault(k1, []).append(k2)
        adjacency.setdefault(k2, []).append(k1)
    nonmanifold = sum(1 for k, n in adjacency.items() if len(n) > 2)
    nonmanifold_edges = sum(1 for k in adjacency if md.edge_face_count.get(k, 0) != 2)
    visited = set()
    chains = []
    # open chains first (start at degree-1 nodes), then the loops
    starts = [k for k, n in adjacency.items() if len(n) == 1] + list(adjacency)
    for start in starts:
        if start in visited:
            continue
        chain = [start]
        visited.add(start)
        prev, cur = None, start
        closed = False
        while True:
            nxt = [k for k in adjacency[cur] if k != prev]
            nxt_unvisited = [k for k in nxt if k not in visited]
            if not nxt_unvisited:
                closed = len(chain) > 2 and start in adjacency[cur] and cur != start
                break
            prev, cur = cur, nxt_unvisited[0]
            chain.append(cur)
            visited.add(cur)
        chains.append((chain, closed))
    contours = []
    fragments = 0
    for chain, closed in chains:
        pts = np.array([cut_point(k) for k in chain])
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
    groups = {}
    for c in contours:
        if c.closed:
            key = frozenset(map(tuple, np.round(c.points / grid).astype(np.int64).tolist()))
            groups.setdefault(key, []).append(c)
    tangent = [c for g in groups.values() if len(g) > 1 for c in g]
    contours = [c for c in contours if not any(c is t for t in tangent)]
    closed_c = [c for c in contours if c.closed]
    for c in closed_c:
        c.nesting_depth = sum(1 for o in closed_c if o is not c and abs(o.area_mm2) >
                              abs(c.area_mm2) and _inside(c.points_2d[0], o.points_2d))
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
                       coplanar, open_chains, nonmanifold_edges, float(max_tilt_deg))


def slice_at(mesh, direction_index, tilt_deg, z_level_mm, *, max_tilt_deg=DEFAULT_MAX_TILT_DEG,
             pivot_xy: Optional[Tuple[float, float]] = None) -> SliceResult:
    md = mesh if isinstance(mesh, MeshData) else prepare_mesh(mesh)
    plane = ReferencePlane.make(direction_index, tilt_deg, z_level_mm,
                                md.pivot_xy if pivot_xy is None else pivot_xy)
    return slice_mesh(md, plane, max_tilt_deg=max_tilt_deg)
