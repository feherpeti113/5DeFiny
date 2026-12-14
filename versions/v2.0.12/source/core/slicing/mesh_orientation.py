"""GEOMETRY-REPAIR-03.2 - which side of a mesh face is material, where that can be proven.

``of(mesh_data)`` gives the ``SurfaceOrientation`` of a mesh, made when first asked for and kept
as long as the mesh. It reads the mesh only: the STL, the faces and their stored order stay as
they are, and no section that was accepted without it ever asks for it.

Two faces that share an edge of a closed surface run along it in opposite directions. A component
(faces connected over edges with exactly two faces) is divided into patches whose faces agree;
patches that meet at an edge run in the same direction must be read the opposite way. If that is
possible without contradiction, the component has two readings, one the reverse of the other.

Which of them is right is NOT taken from a winding number of a section, a stored normal or the
majority of the faces alone. ``material_side`` needs independent evidence from the position of
the component: it lies in no other closed surface (or in an even number of them), then it is the
outside of a body and its faces look away from the enclosed volume; or it lies in an odd number,
then it is the wall of a cavity and its faces look into the enclosed volume. Nothing is
decided for a surface that is open, has edges of more than two faces, contradicts itself, lies
partly inside another one, or is a body inside a body.

``flipped``: the faces to read in the opposite order. Only patches of a component in which the
faces disagree, where the reading supported by the position is also that of the greater part of
the area. A component whose faces all agree is never turned around, whatever its sign.
"""
from __future__ import annotations

import threading
import weakref

import numpy as np

VERSION = 'MESH_ORIENTATION_V1'
CONSISTENT, RESTORED = 'CONSISTENT', 'RESTORED'
NOT_CLOSED, NON_MANIFOLD = 'NOT_CLOSED', 'NON_MANIFOLD'
CONTRADICTORY, SIDE_NOT_PROVEN = 'CONTRADICTORY', 'SIDE_NOT_PROVEN'
MAX_WORK = 50_000_000               # vertices x faces of one test whether a surface is inside another
_INTEGER_ERROR = 1e-3               # of a winding number computed with doubles

_known, _lock = weakref.WeakKeyDictionary(), threading.Lock()


def of(mesh_data) -> 'SurfaceOrientation':
    with _lock:
        found = _known.get(mesh_data)
    if found is None:
        found = SurfaceOrientation(mesh_data)
        with _lock:
            found = _known.setdefault(mesh_data, found)
    return found


def _connected(count, a, b):
    """For each of ``count`` items the smallest one it is connected with by the pairs a, b."""
    root = np.arange(count)
    while True:
        x, y = root[a], root[b]
        apart = x != y
        if not apart.any():
            return root
        np.minimum.at(root, np.maximum(x, y)[apart], np.minimum(x, y)[apart])
        while True:
            further = root[root]
            if np.array_equal(further, root):
                break
            root = further


def winding_numbers(points, triangles):
    """How many times the closed surface goes around each point (solid angle, doubles)."""
    out = np.empty(len(points))
    for k, p in enumerate(points):
        q = triangles - p
        length = np.linalg.norm(q, axis=2)
        volume = np.einsum('ij,ij->i', q[:, 0], np.cross(q[:, 1], q[:, 2]))
        rest = length.prod(axis=1) + sum(
            np.einsum('ij,ij->i', q[:, i], q[:, j]) * length[:, m]
            for i, j, m in ((0, 1, 2), (1, 2, 0), (2, 0, 1)))
        out[k] = np.arctan2(volume, rest).sum() / (2 * np.pi)
    return out


class SurfaceOrientation:
    def __init__(self, mesh_data):
        vertices, faces = mesh_data.vertices, mesh_data.faces
        self._triangles = vertices[faces]
        self._faces, self._vertices = faces, vertices
        ends = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
        owner = np.tile(np.arange(len(faces)), 3)
        forward = ends[:, 0] < ends[:, 1]
        key = ends.min(axis=1) * len(vertices) + ends.max(axis=1)
        order = np.argsort(key, kind='stable')
        start = np.flatnonzero(np.r_[True, np.diff(key[order]) != 0])
        count = np.diff(np.r_[start, len(order)])
        two = start[count == 2]
        one, other = order[two], order[two + 1]
        a, b, same = owner[one], owner[other], forward[one] == forward[other]
        self.component = _connected(len(faces), a, b)
        self._patch = _connected(len(faces), a[~same], b[~same])
        self._disagree = np.stack([a[same], b[same]], axis=1)       # pairs of faces
        single = np.zeros(len(faces), dtype=bool)
        single[owner[order[start[count == 1]]]] = True
        many = np.zeros(len(faces), dtype=bool)
        many[owner[order[np.repeat(count > 2, count)]]] = True
        self._open = set(np.unique(self.component[single]).tolist())
        self._many = set(np.unique(self.component[many]).tolist())
        self._readings, self._sides = {}, {}

    # -- one component
    def _reading(self, component):
        """``(status, rows of the component, turned)``: ``turned`` are the faces to read in the
        opposite order so that all agree; None if there is no such reading."""
        if component not in self._readings:
            rows = np.flatnonzero(self.component == component)
            if component in self._many:
                answer = NON_MANIFOLD, rows, None
            elif component in self._open:
                answer = NOT_CLOSED, rows, None
            else:
                answer = self._agree(component, rows)
            self._readings[component] = answer
        return self._readings[component]

    def _agree(self, component, rows):
        here = self._disagree[self.component[self._disagree[:, 0]] == component] \
            if len(self._disagree) else self._disagree
        if not len(here):
            return CONSISTENT, rows, rows[:0]
        beside = {}
        for x, y in self._patch[here].tolist():
            beside.setdefault(x, set()).add(y)
            beside.setdefault(y, set()).add(x)
        first = min(beside)
        turned, queue = {first: False}, [first]
        while queue:
            x = queue.pop()
            for y in sorted(beside[x]):
                if y not in turned:
                    turned[y] = not turned[x]
                    queue.append(y)
                elif turned[y] == turned[x]:
                    return CONTRADICTORY, rows, None
        against = np.isin(self._patch[rows], [p for p, t in turned.items() if t])
        t = self._triangles[rows]
        area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
        if area[against].sum() > area[~against].sum():            # keep the greater part
            against = ~against
        return RESTORED, rows, rows[against]

    def _oriented(self, rows, turned):
        triangles = self._triangles[rows]
        if len(turned):
            at = np.isin(rows, turned)
            triangles[at] = triangles[at][:, ::-1]
        return triangles

    def material_side(self, component):
        """``(proven, evidence)``: do the faces of the component, read with ``flipped``, have
        the material behind them?"""
        if component not in self._sides:
            self._sides[component] = self._side(component)
        return self._sides[component]

    def _side(self, component):
        status, rows, turned = self._reading(component)
        evidence = {'version': VERSION, 'component': int(component), 'faces': int(len(rows)),
                    'reading': status}
        if turned is None:
            return False, {**evidence, 'reason': status}
        evidence['turned_faces'] = int(len(turned))
        triangles = self._oriented(rows, turned)
        low, high = triangles.min(axis=(0, 1)), triangles.max(axis=(0, 1))
        local = triangles - low
        volume = float(np.einsum('ij,ij->i', local[:, 0],
                                 np.cross(local[:, 1], local[:, 2])).sum()) / 6.0
        scale = float(np.linalg.norm(high - low)) ** 3
        evidence['signed_volume_mm3'] = volume
        if not abs(volume) > 1e-12 * scale:
            return False, {**evidence, 'reason': SIDE_NOT_PROVEN, 'why': 'NO_VOLUME'}
        inside = 0
        points = self._vertices[np.unique(self._faces[rows])]
        for other in np.unique(self.component).tolist():
            if other == component:
                continue
            found, others, reverse = self._reading(other)
            surface = self._triangles[others]
            if (surface.min(axis=(0, 1)) > high).any() or (surface.max(axis=(0, 1)) < low).any():
                continue
            if reverse is None:
                return False, {**evidence, 'reason': SIDE_NOT_PROVEN, 'why': 'BESIDE_' + found}
            if len(points) * len(others) > MAX_WORK:
                return False, {**evidence, 'reason': SIDE_NOT_PROVEN, 'why': 'TOO_LARGE'}
            around = winding_numbers(points, self._oriented(others, reverse))
            times = np.rint(around)
            if not (np.abs(around - times) <= _INTEGER_ERROR).all() \
                    or not (times == times[0]).all():
                return False, {**evidence, 'reason': SIDE_NOT_PROVEN, 'why': 'SURFACES_MEET'}
            inside += int(abs(times[0]))
        evidence['inside_surfaces'] = inside
        if (volume > 0) != (inside % 2 == 0):
            return False, {**evidence, 'reason': SIDE_NOT_PROVEN,
                           'why': 'BODY_IN_BODY' if inside else 'INSIDE_OUT'}
        return True, {**evidence, 'role': 'CAVITY' if inside % 2 else 'BODY'}

    def flipped(self, faces):
        """``(rows to turn, evidence)`` for the components these cut faces belong to."""
        turned, evidence = [], []
        if len(self._disagree):
            for component in np.unique(self.component[np.asarray(faces)]).tolist():
                if self._reading(component)[0] == CONSISTENT:
                    continue
                proven, why = self.material_side(component)
                evidence.append({**why, 'proven': proven})
                if proven:
                    turned.append(self._reading(component)[2])
        rows = np.concatenate(turned) if turned else np.zeros(0, dtype=np.int64)
        return rows, evidence
