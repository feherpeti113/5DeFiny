"""Deterministic, opt-in normalization of STL meshes and planar sections (GEOMETRY-REPAIR-01).

Nothing in this module runs unless a caller asks for it: ``core.mesh_io.load_stl`` is unchanged
and ``core.slicer.generate_planar_segments`` keeps its behaviour with the default
``section_normalization=None``.

Two levels, every rule local, deterministic and recorded:

* Mesh (``normalize_mesh``, on the indexed mesh returned by ``load_stl``)
  - ``EXACT_DUPLICATE_VERTEX_V1``: bitwise equal coordinates (-0.0 == 0.0) share one index.
  - ``NEAR_DUPLICATE_VERTEX_WELD_V1``: vertices closer than the weld tolerance w are joined
    (single linkage on an exact grid, the 3-D form of ``planar_contours._node_clusters``); a
    cluster whose diameter exceeds w is ambiguous and is rejected. The representative is the
    lexicographically smallest member, an existing coordinate, so the displacement is <= w.
  - ``COLLAPSED_FACE_V1``: faces that lose a distinct vertex through the weld (zero-length
    edges) are removed. The weld step is accepted only if it creates no non-manifold edge, no
    same-direction edge use and no duplicate face; otherwise it is rejected as a whole.
  - ``DANGLING_FLAP_FACE_V1``: a face hanging on a 3-use edge whose two other edges are open
    and whose apex no other face uses. It encloses no volume; it is removed only if it is the
    unique such face of the edge, the two remaining faces traverse the edge in opposite
    directions and the apex lies within ``max_flap_height_mm`` of the edge (the Hausdorff
    deviation of the removal). Anything else on a non-manifold edge is rejected.
  - ``NEAR_DEGENERATE_EDGE_V1``: edges in (w, factor * tau] and faces of height <= factor * tau
    are reported only. Collapsing them would move geometry by more than the tolerance.
* Section (``SectionNormalizer``, passed to ``slicer._slice_contours`` or
  ``generate_planar_segments``; validation stays the unchanged ``connect_segments``)
  - ``SUB_TOLERANCE_SECTION_SEGMENT_V1``: a triangle cut of length in (0.1 tau, tau] is offered
    to ``connect_segments`` as a point event, exactly like the existing sub-resolution events
    (<= 0.1 tau). Events are grouped by the weld node of ``connect_segments``; at a node that
    exactly two other segment ends reach (an ordinary ring vertex), a chain of k >= 2 events
    (e.g. both triangles of a sliver quad) is reduced to the one event per node that
    ``connect_segments`` accepts. The section is accepted only if ``connect_segments`` accepts
    it (degree 2, unambiguous cluster, every other check); otherwise it is rejected as before.
  - ``SUB_TOLERANCE_SECTION_ISLAND_V1``: events that weld to a node no other segment reaches
    (a vertex within the tolerance of the plane) form a section of diameter <= tau and are
    dropped. Ambiguous clusters and nodes of any other degree are left to ``connect_segments``
    (pinches stay BRANCHED_GRAPH / ZERO_LENGTH_EDGE).
  - ``SELF_INTERSECTION_V1``: no repair (reject only). Resolving crossing rings requires a
    fill-rule or boolean decision, so the existing SELF_INTERSECTION/INTERSECTING_CONTOURS
    verdicts stand.

Tolerances: tau = max(1e-7 * largest bounding-box extent, 1e-8) mm, the expression of
``generate_planar_segments``; the default weld tolerance is tau; 0.1 tau is the slicer's
existing point-event resolution.

GEOMETRY-REPAIR-02 (input hardening only; the eight rules, their catalogue and the policy
digest are unchanged): ``normalize_mesh`` and ``contour_tolerance`` raise ``ValueError`` for
non-finite coordinates or extents instead of computing with them, and the section rules
leave non-finite or malformed cut points untouched for ``connect_segments`` (which reports
them as INVALID_ENDPOINT) instead of failing inside the weld grid. The shared, validating
entry point is ``core.slicing.geometry_preprocess``.
"""

import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from itertools import combinations, product

import numpy as np

from core import mesh_identity
from .planar_contours import ContourTopologyError, _node_clusters, connect_segments

VERSION = 'GEOMETRY_NORMALIZATION_V1'
RECORD_CONTRACT = 'GEOMETRY_NORMALIZATION_RECORD_V1'
SECTION_CONTRACT = 'SECTION_NORMALIZATION_RECORD_V1'

EXACT_DUPLICATE_VERTEX = 'EXACT_DUPLICATE_VERTEX_V1'
NEAR_DUPLICATE_VERTEX_WELD = 'NEAR_DUPLICATE_VERTEX_WELD_V1'
COLLAPSED_FACE = 'COLLAPSED_FACE_V1'
DANGLING_FLAP_FACE = 'DANGLING_FLAP_FACE_V1'
NEAR_DEGENERATE_EDGE = 'NEAR_DEGENERATE_EDGE_V1'
SUB_TOLERANCE_SECTION_SEGMENT = 'SUB_TOLERANCE_SECTION_SEGMENT_V1'
SUB_TOLERANCE_SECTION_ISLAND = 'SUB_TOLERANCE_SECTION_ISLAND_V1'
SELF_INTERSECTION = 'SELF_INTERSECTION_V1'

MESH_RULES = (EXACT_DUPLICATE_VERTEX, NEAR_DUPLICATE_VERTEX_WELD, DANGLING_FLAP_FACE)
SECTION_RULES = (SUB_TOLERANCE_SECTION_SEGMENT, SUB_TOLERANCE_SECTION_ISLAND)

APPLIED, REJECTED, REPORTED = 'APPLIED', 'REJECTED', 'REPORTED'
ACCEPTED, LAYER_REJECTED = 'ACCEPTED', 'LAYER_REJECTED'

# Structured knowledge records: one per rule, the catalogue every repair record refers to.
RULES = (
    {'rule': EXACT_DUPLICATE_VERTEX, 'level': 'mesh', 'action': 'MERGE',
     'defect': 'two vertex records with bitwise equal coordinates (-0.0 == 0.0)',
     'detection': 'numpy.unique over float64 rows',
     'accept_if': ['always: no coordinate changes'],
     'reject_if': [], 'tolerance': 'exact', 'deviation_bound_mm': '0',
     'topology': 'indices only; may close index-level cracks',
     'note': 'core.mesh_io.load_stl already merges exact duplicates; kept for other callers'},
    {'rule': NEAR_DUPLICATE_VERTEX_WELD, 'level': 'mesh', 'action': 'WELD',
     'defect': 'distinct vertices closer than the weld tolerance (cracks, split corners)',
     'detection': 'single-linkage clusters on an exact grid of cell size w (27 neighbours)',
     'accept_if': ['cluster diameter <= w',
                   'after weld + collapsed-face removal: no new non-manifold edge, no new '
                   'same-direction edge use, no new duplicate face'],
     'reject_if': ['cluster diameter > w (AMBIGUOUS_VERTEX_CLUSTER)',
                   'topology not preserved (TOPOLOGY_NOT_PRESERVED, whole weld step)'],
     'tolerance': 'w = weld_tolerance_mm or tau', 'deviation_bound_mm': 'w',
     'topology': 'representative = lexicographically smallest member (existing coordinate)'},
    {'rule': COLLAPSED_FACE, 'level': 'mesh', 'action': 'REMOVE_FACE',
     'defect': 'face with a zero-length edge after the weld (repeated vertex index)',
     'detection': 'repeated index in a welded face',
     'accept_if': ['accepted together with the weld step'], 'reject_if': ['weld rejected'],
     'tolerance': 'w', 'deviation_bound_mm': 'w',
     'topology': 'a zero-area face; its neighbours meet on the welded edge'},
    {'rule': DANGLING_FLAP_FACE, 'level': 'mesh', 'action': 'REMOVE_FACE',
     'defect': 'zero-volume face attached to a 3-use edge, two open edges, private apex',
     'detection': 'edge use count 3; the unique incident face whose other edges have use 1',
     'accept_if': ['exactly one such face on the edge', 'apex used by no other face',
                   'remaining two faces traverse the edge in opposite directions',
                   'apex distance to the edge <= max_flap_height_mm'],
     'reject_if': ['FLAP_NOT_UNIQUE', 'APEX_SHARED', 'REMAINING_ORIENTATION_CONFLICT',
                   'FLAP_HEIGHT_ABOVE_LIMIT', 'NONMANIFOLD_EDGE_NOT_A_FLAP'],
     'tolerance': 'max_flap_height_mm', 'deviation_bound_mm': 'apex distance to the edge',
     'topology': 'edge use 3 -> 2, two boundary edges and one private vertex disappear'},
    {'rule': NEAR_DEGENERATE_EDGE, 'level': 'mesh', 'action': 'REPORT_ONLY',
     'defect': 'short edges (w, factor * tau] and sliver faces (height <= factor * tau)',
     'detection': 'edge length and face height (2 * area / longest edge)',
     'accept_if': [], 'reject_if': ['never repaired: collapse would exceed the tolerance'],
     'tolerance': 'near_degenerate_factor * tau', 'deviation_bound_mm': '0',
     'topology': 'unchanged; section effects are handled by the section rules'},
    {'rule': SUB_TOLERANCE_SECTION_SEGMENT, 'level': 'section', 'action': 'POINT_EVENT',
     'defect': 'triangle cut of length in (0.1 tau, tau]: welded to one node by '
               'connect_segments, so it was a ZERO_LENGTH_EDGE although shorter (<= 0.1 tau) '
               'and longer (> tau) cuts are accepted',
     'detection': 'span of a non-edge triangle cut (source None) in (0.1 tau, tau]; '
                  'events grouped by the connect_segments weld node',
     'accept_if': ['node reached by exactly two other segment ends (ordinary ring vertex)',
                   'k >= 2 events at the node are reduced to one (chain of sub-tolerance cuts)',
                   'connect_segments accepts the section: degree 2, unambiguous cluster, '
                   'every other topology check'],
     'reject_if': ['any fault of the section (LAYER_REJECTED, original codes)',
                   'node of any other degree (pinch): left unchanged, rejected'],
     'tolerance': 'tau (upper), 0.1 tau (existing lower bound)',
     'deviation_bound_mm': 'weld-cluster diameter (<= tau)',
     'topology': 'ring vertex count decreases; nesting, holes and islands unchanged'},
    {'rule': SUB_TOLERANCE_SECTION_ISLAND, 'level': 'section', 'action': 'DROP_COMPONENT',
     'defect': 'a vertex within tau of the plane: its cut ring welds to one isolated node',
     'detection': 'a non-ambiguous node cluster reached only by point events, all internal',
     'accept_if': ['cluster not ambiguous', 'no other segment reaches the cluster',
                   'connect_segments accepts the remaining section'],
     'reject_if': ['ambiguous cluster or any other fault (LAYER_REJECTED)'],
     'tolerance': 'tau', 'deviation_bound_mm': 'cluster diameter (<= tau)',
     'topology': 'removes a component of diameter <= tau; larger islands are untouched'},
    {'rule': SELF_INTERSECTION, 'level': 'section', 'action': 'REJECT_ONLY',
     'defect': 'crossing or overlapping rings (folded or intersecting mesh surfaces)',
     'detection': 'connect_segments SELF_INTERSECTION / INTERSECTING_CONTOURS / OVERLAPPING_EDGE',
     'accept_if': [], 'reject_if': ['always: needs a fill-rule or boolean decision'],
     'tolerance': '-', 'deviation_bound_mm': '-', 'topology': 'unchanged'},
)
RULE_IDS = tuple(r['rule'] for r in RULES)


def knowledge_records():
    """The rule catalogue as JSON-ready dictionaries (copies)."""
    return [json.loads(json.dumps(r)) for r in RULES]


def contour_tolerance(bounds):
    """tau of ``generate_planar_segments`` for a mesh with these bounds."""
    bounds = np.asarray(bounds, dtype=float)
    with np.errstate(over='ignore', invalid='ignore'):
        extent = float(np.ptp(bounds, axis=0).max())
    if not math.isfinite(extent):
        raise ValueError('contour_tolerance: the bounds must be finite')
    return max(extent * 1e-7, 1e-8)


@dataclass(frozen=True)
class NormalizationPolicy:
    """Rules and tolerances. ``weld_tolerance_mm=None`` means tau of the mesh."""

    weld_tolerance_mm: float = None
    max_flap_height_mm: float = 0.05
    near_degenerate_factor: float = 100.0
    mesh_rules: tuple = MESH_RULES
    section_rules: tuple = SECTION_RULES

    def problems(self):
        out = []
        if self.weld_tolerance_mm is not None and not (
                isinstance(self.weld_tolerance_mm, (int, float))
                and math.isfinite(self.weld_tolerance_mm) and self.weld_tolerance_mm > 0):
            out.append('weld_tolerance_mm must be None or finite and positive')
        if not (isinstance(self.max_flap_height_mm, (int, float))
                and math.isfinite(self.max_flap_height_mm) and self.max_flap_height_mm >= 0):
            out.append('max_flap_height_mm must be finite and non-negative')
        if not (isinstance(self.near_degenerate_factor, (int, float))
                and math.isfinite(self.near_degenerate_factor)
                and self.near_degenerate_factor >= 1):
            out.append('near_degenerate_factor must be finite and >= 1')
        if not isinstance(self.mesh_rules, tuple) or set(self.mesh_rules) - set(MESH_RULES):
            out.append(f'mesh_rules must be a tuple drawn from {MESH_RULES}')
        if not isinstance(self.section_rules, tuple) or set(self.section_rules) - set(
                SECTION_RULES):
            out.append(f'section_rules must be a tuple drawn from {SECTION_RULES}')
        return out

    def validate(self):
        problems = self.problems()
        if problems:
            raise ValueError('Invalid normalization policy: ' + '; '.join(problems))
        return self

    def to_json(self):
        data = asdict(self)
        data['mesh_rules'] = list(self.mesh_rules)
        data['section_rules'] = list(self.section_rules)
        return {'version': VERSION, **data}

    def sha256(self):
        encoded = json.dumps(self.to_json(), sort_keys=True, separators=(',', ':'))
        return hashlib.sha256(encoded.encode('ascii')).hexdigest()


def _xyz(vertices, index):
    return [float(c) for c in vertices[index]]


def topology_summary(vertices, faces):
    """Edge-use and orientation facts of an indexed triangle mesh."""
    vertices = np.asarray(vertices, dtype=float)
    faces = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    use, directed = Counter(), Counter()
    degenerate = 0
    for a, b, c in faces.tolist():
        if a == b or b == c or c == a:
            degenerate += 1
        for first, second in ((a, b), (b, c), (c, a)):
            use[min(first, second), max(first, second)] += 1
            directed[first, second] += 1
    duplicate_faces = sum(n - 1 for n in Counter(
        tuple(sorted(face)) for face in faces.tolist()).values() if n > 1)
    boundary = sum(1 for n in use.values() if n == 1)
    nonmanifold = sum(1 for n in use.values() if n > 2)
    same_direction = sum(1 for n in directed.values() if n > 1)
    closed = (len(faces) > 0 and boundary == 0 and nonmanifold == 0 and same_direction == 0
              and degenerate == 0 and duplicate_faces == 0)
    volume = None
    if closed:
        tri = vertices[faces]
        volume = math.fsum((np.einsum('ij,ij->i', tri[:, 0], np.cross(tri[:, 1], tri[:, 2]))
                            / 6.0).tolist())
    return {'vertices': int(len(vertices)), 'faces': int(len(faces)), 'edges': len(use),
            'boundary_edges': boundary, 'nonmanifold_edges': nonmanifold,
            'same_direction_edge_uses': same_direction, 'degenerate_faces': degenerate,
            'duplicate_faces': duplicate_faces, 'closed_oriented_manifold': closed,
            'signed_volume_mm3': volume}


def _identity(mesh, vertices, faces):
    bounds = np.asarray([vertices.min(axis=0), vertices.max(axis=0)]) if len(vertices) else None
    return {'representation_sha256': mesh_identity.representation_sha256(mesh),
            'geometry_sha256': mesh_identity.geometry_sha256(mesh),
            'bounds': None if bounds is None else bounds.tolist(),
            'topology': topology_summary(vertices, faces)}


def _weld_clusters(points, tolerance):
    """3-D single-linkage clusters with the bounded-diameter rule of ``_node_clusters``."""
    parents = list(range(len(points)))
    sizes = [1] * len(points)
    cells = defaultdict(list)
    tol_numerator, tol_denominator = float(tolerance).as_integer_ratio()

    def cell(value):
        numerator, denominator = float(value).as_integer_ratio()
        return numerator * tol_denominator // (denominator * tol_numerator)

    def root(index):
        while index != parents[index]:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for index, point in enumerate(points):
        key = tuple(map(cell, point))
        for offset in product((-1, 0, 1), repeat=3):
            for other in cells.get((key[0] + offset[0], key[1] + offset[1],
                                    key[2] + offset[2]), ()):
                if math.dist(point, points[other]) > tolerance:
                    continue
                a, b = root(index), root(other)
                if a != b:
                    if sizes[a] < sizes[b]:
                        a, b = b, a
                    parents[b] = a
                    sizes[a] += sizes[b]
        cells[key].append(index)
    groups = defaultdict(list)
    for index in range(len(points)):
        groups[root(index)].append(index)
    return [sorted(group) for group in groups.values() if len(group) > 1]


def _distance_to_segment(point, first, second):
    point, first, second = (np.asarray(x, dtype=float) for x in (point, first, second))
    direction = second - first
    length2 = float(direction @ direction)
    t = 0.0 if length2 == 0.0 else min(1.0, max(0.0, float((point - first) @ direction)
                                                / length2))
    return float(np.linalg.norm(first + t * direction - point))


def _edge_faces(faces):
    incident = defaultdict(list)
    for index, (a, b, c) in enumerate(faces.tolist()):
        for first, second in ((a, b), (b, c), (c, a)):
            incident[min(first, second), max(first, second)].append((index, (first, second)))
    return incident


def _sort_key(vertices, edge):
    return tuple(sorted((tuple(vertices[edge[0]].tolist()), tuple(vertices[edge[1]].tolist()))))


def normalize_mesh(mesh, policy=None):
    """Return ``(mesh, record)``. The input mesh object is returned unchanged when no repair
    is applied; otherwise a new ``trimesh.Trimesh`` (process=False, same frame, no translation).
    The record (JSON-ready) holds the original and normalized identities, tolerances, every
    applied or rejected repair with its evidence and geometric deviation, and reports."""
    import trimesh

    policy = (NormalizationPolicy() if policy is None else policy).validate()
    vertices = np.array(mesh.vertices, dtype=float)
    faces = np.array(mesh.faces, dtype=np.int64).reshape(-1, 3)
    if not len(vertices) or not np.isfinite(vertices).all():
        raise ValueError('normalize_mesh: the mesh needs finite vertex coordinates')
    tau = contour_tolerance(np.asarray(mesh.bounds, dtype=float))
    weld = float(policy.weld_tolerance_mm) if policy.weld_tolerance_mm is not None else tau
    repairs, reports = [], {}
    changed = False

    # EXACT_DUPLICATE_VERTEX_V1
    if EXACT_DUPLICATE_VERTEX in policy.mesh_rules and len(vertices):
        canonical = vertices + 0.0                     # -0.0 -> 0.0
        unique, first, inverse = np.unique(canonical, axis=0, return_index=True,
                                           return_inverse=True)
        if len(unique) < len(vertices):
            merged = Counter(inverse.reshape(-1).tolist())
            for group, count in sorted(merged.items()):
                if count > 1:
                    repairs.append({'rule': EXACT_DUPLICATE_VERTEX, 'status': APPLIED,
                                    'xyz': unique[group].tolist(), 'records': count,
                                    'deviation_mm': 0.0})
            keep_order = np.argsort(first, kind='stable')
            remap = np.empty(len(unique), dtype=np.int64)
            remap[keep_order] = np.arange(len(unique))
            vertices = vertices[np.sort(first)]
            faces = remap[inverse.reshape(-1)][faces]
            changed = True

    # NEAR_DUPLICATE_VERTEX_WELD_V1 + COLLAPSED_FACE_V1
    if NEAR_DUPLICATE_VERTEX_WELD in policy.mesh_rules and len(vertices):
        points = [tuple(map(float, row)) for row in vertices.tolist()]
        clusters = _weld_clusters(points, weld)
        mapping = np.arange(len(vertices))
        accepted, cluster_records = [], []
        for members in sorted(clusters, key=lambda g: min(points[i] for i in g)):
            diameter = max(math.dist(points[a], points[b]) for a, b in combinations(members, 2))
            representative = min(members, key=lambda i: points[i])
            entry = {'rule': NEAR_DUPLICATE_VERTEX_WELD, 'members': len(members),
                     'xyz': [list(points[i]) for i in sorted(members, key=lambda i: points[i])],
                     'diameter_mm': diameter, 'tolerance_mm': weld}
            if diameter > weld:
                repairs.append({**entry, 'status': REJECTED,
                                'reason': 'AMBIGUOUS_VERTEX_CLUSTER', 'deviation_mm': 0.0})
                continue
            entry['deviation_mm'] = max(math.dist(points[i], points[representative])
                                        for i in members)
            entry['representative_xyz'] = list(points[representative])
            cluster_records.append(entry)
            accepted.append((members, representative))
        if accepted:
            for members, representative in accepted:
                mapping[members] = representative
            welded = mapping[faces]
            collapsed = np.flatnonzero((welded[:, 0] == welded[:, 1])
                                       | (welded[:, 1] == welded[:, 2])
                                       | (welded[:, 2] == welded[:, 0]))
            candidate = np.delete(welded, collapsed, axis=0)
            before = topology_summary(vertices, faces)
            after = topology_summary(vertices, candidate)
            worse = [key for key in ('nonmanifold_edges', 'same_direction_edge_uses',
                                     'duplicate_faces') if after[key] > before[key]]
            if worse:
                for entry in cluster_records:
                    repairs.append({**entry, 'status': REJECTED,
                                    'reason': 'TOPOLOGY_NOT_PRESERVED', 'worse': worse,
                                    'deviation_mm': 0.0})
            else:
                for entry in cluster_records:
                    repairs.append({**entry, 'status': APPLIED})
                for index in collapsed.tolist():
                    tri = vertices[faces[index]]
                    repairs.append({'rule': COLLAPSED_FACE, 'status': APPLIED,
                                    'xyz': tri.tolist(),
                                    'deviation_mm': max(
                                        float(np.linalg.norm(vertices[faces[index][k]]
                                                             - vertices[welded[index][k]]))
                                        for k in range(3))})
                faces = candidate
                changed = True

    # DANGLING_FLAP_FACE_V1
    if DANGLING_FLAP_FACE in policy.mesh_rules and len(faces):
        incident = _edge_faces(faces)
        vertex_use = Counter(faces.reshape(-1).tolist())
        remove = []
        for edge in sorted((e for e, inc in incident.items() if len(inc) > 2),
                           key=lambda e: _sort_key(vertices, e)):
            inc = incident[edge]
            base = {'rule': DANGLING_FLAP_FACE, 'edge_xyz': sorted([_xyz(vertices, edge[0]),
                                                                    _xyz(vertices, edge[1])]),
                    'edge_use': len(inc), 'deviation_mm': 0.0}
            flaps = []
            for face_index, _ in inc:
                a, b, c = (int(v) for v in faces[face_index])
                others = [(p, q) for p, q in ((a, b), (b, c), (c, a)) if {p, q} != set(edge)]
                if all(len(incident[min(p, q), max(p, q)]) == 1 for p, q in others):
                    flaps.append(face_index)
            if len(inc) != 3 or not flaps:
                repairs.append({**base, 'status': REJECTED,
                                'reason': 'NONMANIFOLD_EDGE_NOT_A_FLAP'})
                continue
            if len(flaps) != 1:
                repairs.append({**base, 'status': REJECTED, 'reason': 'FLAP_NOT_UNIQUE'})
                continue
            flap = flaps[0]
            apex = int(next(v for v in faces[flap] if int(v) not in edge))
            height = _distance_to_segment(vertices[apex], vertices[edge[0]], vertices[edge[1]])
            remaining = [direction for face_index, direction in inc if face_index != flap]
            entry = {**base, 'apex_xyz': _xyz(vertices, apex), 'flap_height_mm': height,
                     'limit_mm': float(policy.max_flap_height_mm),
                     'flap_xyz': vertices[faces[flap]].tolist()}
            if vertex_use[apex] != 1:
                repairs.append({**entry, 'status': REJECTED, 'reason': 'APEX_SHARED'})
            elif remaining[0] != remaining[1][::-1]:
                repairs.append({**entry, 'status': REJECTED,
                                'reason': 'REMAINING_ORIENTATION_CONFLICT'})
            elif height > policy.max_flap_height_mm:
                repairs.append({**entry, 'status': REJECTED,
                                'reason': 'FLAP_HEIGHT_ABOVE_LIMIT'})
            else:
                repairs.append({**entry, 'status': APPLIED, 'deviation_mm': height})
                remove.append(flap)
        if remove:
            faces = np.delete(faces, sorted(remove), axis=0)
            changed = True

    if changed:                                         # drop unreferenced vertices, stable
        used = np.zeros(len(vertices), dtype=bool)
        used[faces.reshape(-1)] = True
        remap = np.cumsum(used) - 1
        vertices, faces = vertices[used], remap[faces]

    # NEAR_DEGENERATE_EDGE_V1 (report only)
    limit = policy.near_degenerate_factor * tau
    short = []
    for a, b in sorted(_edge_faces(faces)):
        length = float(np.linalg.norm(vertices[a] - vertices[b]))
        if weld < length <= limit:
            short.append((length, *sorted([_xyz(vertices, a), _xyz(vertices, b)])))
    tri = vertices[faces] if len(faces) else np.zeros((0, 3, 3))
    area2 = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    longest = np.max(np.stack([np.linalg.norm(tri[:, i] - tri[:, (i + 1) % 3], axis=1)
                               for i in range(3)], axis=1), axis=1) if len(tri) else area2
    heights = np.divide(area2, longest, out=np.zeros_like(area2), where=longest > 0)
    slivers = np.flatnonzero(heights <= limit)
    reports[NEAR_DEGENERATE_EDGE] = {
        'rule': NEAR_DEGENERATE_EDGE, 'status': REPORTED, 'limit_mm': limit,
        'short_edges': len(short), 'shortest': [
            {'length_mm': s[0], 'xyz': [s[1], s[2]]} for s in sorted(short)[:10]],
        'sliver_faces': int(len(slivers)),
        'min_face_height_mm': float(heights.min()) if len(heights) else None}

    result = mesh if not changed else trimesh.Trimesh(vertices=vertices, faces=faces,
                                                      process=False)
    original = _identity(mesh, np.asarray(mesh.vertices, dtype=float),
                         np.asarray(mesh.faces, dtype=np.int64))
    normalized = original if not changed else _identity(result, vertices, faces)
    counts = defaultdict(Counter)
    for repair in repairs:
        counts[repair['rule']][repair['status']] += 1
    applied = [r['deviation_mm'] for r in repairs if r['status'] == APPLIED]
    record = {
        'contract': RECORD_CONTRACT, 'version': VERSION, 'policy': policy.to_json(),
        'policy_sha256': policy.sha256(),
        'tolerances': {'contour_tolerance_mm': tau, 'weld_tolerance_mm': weld,
                       'point_event_resolution_mm': tau * 0.1,
                       'max_flap_height_mm': float(policy.max_flap_height_mm),
                       'near_degenerate_limit_mm': limit},
        'changed': changed, 'original': original, 'normalized': normalized,
        'normalized_context_sha256': mesh_identity.context_sha256(
            normalized['representation_sha256'], unit='mm', parameters={
                'normalization_policy_sha256': policy.sha256(),
                'original_geometry_sha256': original['geometry_sha256']}),
        'bounds_changed': original['bounds'] != normalized['bounds'],
        'repairs': repairs, 'reports': reports,
        'counts': {rule: dict(sorted(c.items())) for rule, c in sorted(counts.items())},
        'max_deviation_mm': max(applied) if applied else 0.0}
    return result, record


class SectionNormalizer:
    """Section rules for one slicing call; collects every event with its outcome.

    Passed as ``section_normalization`` to ``slicer._slice_contours`` or
    ``generate_planar_segments``. It never accepts a section itself: the unchanged
    ``planar_contours.connect_segments`` validates every normalized section.
    """

    def __init__(self, policy=None):
        self.policy = (NormalizationPolicy() if policy is None else policy).validate()
        self.events = []
        self.layers = Counter()

    def point_event_limit(self, tolerance, xy_epsilon):
        """Upper span of cuts that ``_slice_contours`` offers as point events."""
        if SUB_TOLERANCE_SECTION_SEGMENT in self.policy.section_rules:
            return float(tolerance)
        return xy_epsilon

    def connect(self, segments, point_events, tolerance, xy_epsilon, *, layer=None,
                slice_z=None, preserve_order=False):
        segments, point_events = list(segments), list(point_events)
        pending = []
        if point_events:
            point_events, pending = self._prepare(segments, point_events, tolerance, xy_epsilon)
        self.layers['sections'] += 1
        try:
            result = connect_segments(segments, tolerance, layer=layer, slice_z=slice_z,
                                      point_events=point_events, preserve_order=preserve_order)
        except ContourTopologyError as exc:
            if pending:
                codes = sorted({d['code'] for d in exc.diagnostics})
                self._close(pending, LAYER_REJECTED, layer, slice_z, codes)
            self.layers['rejected_sections'] += 1
            raise
        if pending:
            self._close(pending, ACCEPTED, layer, slice_z, [])
        return result

    def _close(self, pending, status, layer, slice_z, codes):
        self.layers['sections_with_events'] += 1
        for event in pending:
            self.events.append({**event, 'status': status, 'layer': layer,
                                'slice_z_mm': None if slice_z is None else float(slice_z),
                                **({'layer_codes': codes} if codes else {})})

    def _prepare(self, segments, point_events, tolerance, xy_epsilon):
        """Group point events by the weld node of ``connect_segments`` (same clusters, same
        tolerance) and decide per node. A node reached by exactly two other segment ends with
        k >= 2 internal events is a chain of sub-tolerance cuts through an ordinary ring
        vertex: one event is kept (connect_segments accepts one per node), the rest are
        dropped. A node reached by nothing is an island of diameter <= tau and is dropped.
        Every other node is left to connect_segments unchanged (and is then rejected)."""
        rules = self.policy.section_rules
        if not rules:
            return point_events, []

        def key(point):
            return tuple(float(x) or 0.0 for x in point)

        def finite(pair):          # malformed cuts stay with connect_segments (INVALID_ENDPOINT)
            return all(len(p) == 2 and all(map(math.isfinite, p)) for p in pair)

        events = [(key(a), key(b)) for a, b in point_events]
        regular = [pair for pair in ((key(a), key(b)) for a, b in segments) if finite(pair)]
        usable = [index for index, pair in enumerate(events) if finite(pair)]
        points = sorted({p for index in usable for p in events[index]}
                        | {p for pair in regular for p in pair})
        representative, ambiguous = _node_clusters(points, tolerance)
        incidences = Counter()
        for a, b in regular:
            incidences[representative[a]] += 1
            incidences[representative[b]] += 1
        internal = defaultdict(list)
        for index in usable:
            a, b = events[index]
            ra, rb = representative[a], representative[b]
            if ra != rb:
                incidences[ra] += 1
                incidences[rb] += 1
            else:
                internal[ra].append(index)
        members = defaultdict(set)
        for point in points:
            members[representative[point]].add(point)
        drop, pending = set(), []
        for node in sorted(internal):
            indices = sorted(internal[node], key=lambda i: events[i])
            spans = [math.dist(*events[i]) for i in indices]
            group = sorted(members[node])
            diameter = max((math.dist(p, q) for p, q in combinations(group, 2)), default=0.0)
            base = {'xy': list(node), 'events': len(indices), 'spans_mm': spans,
                    'cluster_points': len(group), 'diameter_mm': diameter,
                    'deviation_mm': diameter}
            rule = (SUB_TOLERANCE_SECTION_ISLAND if incidences[node] == 0
                    else SUB_TOLERANCE_SECTION_SEGMENT)
            significant = (len(indices) > 1 or spans[0] > xy_epsilon
                           or rule == SUB_TOLERANCE_SECTION_ISLAND)
            if node in ambiguous or rule not in rules or not significant:
                continue
            if rule == SUB_TOLERANCE_SECTION_ISLAND:
                drop.update(indices)
                pending.append({'rule': rule, **base})
            elif incidences[node] == 2:
                drop.update(indices[1:])
                pending.append({'rule': rule, **base})
            else:                       # pinch or branch: not repaired, recorded
                pending.append({'rule': rule, **base, 'deviation_mm': 0.0,
                                'not_applied': f'NODE_INCIDENCES_{incidences[node]}'})
        kept = [pair for index, pair in enumerate(point_events) if index not in drop]
        return kept, pending

    def to_json(self):
        counts = defaultdict(Counter)
        for event in self.events:
            counts[event['rule']][event['status']] += 1
        accepted = [e['deviation_mm'] for e in self.events if e['status'] == ACCEPTED]
        return {'contract': SECTION_CONTRACT, 'version': VERSION,
                'policy': self.policy.to_json(), 'policy_sha256': self.policy.sha256(),
                'sections': self.layers['sections'],
                'sections_with_events': self.layers['sections_with_events'],
                'rejected_sections': self.layers['rejected_sections'],
                'counts': {rule: dict(sorted(c.items())) for rule, c in sorted(counts.items())},
                'max_accepted_deviation_mm': max(accepted) if accepted else 0.0,
                'events': list(self.events)}
