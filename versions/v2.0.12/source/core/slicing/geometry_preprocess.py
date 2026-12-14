"""Shared, opt-in geometry preprocessing for planar, reference-plane and nonplanar slicing
(GEOMETRY-REPAIR-02).

Nothing here runs unless a caller asks for it. ``core.mesh_io.load_stl``, the planar slicer
default (``section_normalization=None``), ``reference_plane_slicing.prepare_mesh`` and
``nonplanar_layers.build_sequence`` are unchanged.

One entry point, one record::

    prepared = prepare_geometry(mesh)          # or prepare_stl(path)
    slicer.generate_planar_segments(prepared.mesh, ..., **prepared.planar_kwargs())
    reference_plane_slicing.slice_mesh(prepared.mesh_data(), plane)
    nonplanar_layers.build_sequence(prepared.mesh_data(), profile, ...)

Mesh stage (shared by all three slicers), in this order, every step recorded:

1. ``FINITE_COORDINATE_VALIDATION_V1``: non-empty arrays, integer in-range face indices,
   finite coordinates and extents, a non-degenerate extent and enough float64 resolution:
   at the largest coordinate the spacing of representable values (ulp) must be at most
   1/16 of the point-event resolution 0.1 tau of the planar slicer. Failing input raises
   ``GeometryPreprocessError`` (fail closed; nothing is sliced).
2. The eight GEOMETRY-REPAIR-01 rules, unchanged (``geometry_normalization.normalize_mesh``
   with the GEOMETRY-REPAIR-01 policy, policy sha256 unchanged).
3. ``TOPOLOGY_CERTIFICATE_V1``: invariants before/after (edge use, orientation, pinch
   vertices, components, closed shells, Euler characteristic, genus); the repaired mesh is
   accepted only if no invariant gets worse and the face/vertex/edge changes are exactly
   those the repair record claims.
4. ``REPAIR_DEVIATION_AUDIT_V1``: an independent bound of the two-sided Hausdorff distance
   between the original and the repaired surface, computed from the two meshes only (not
   from the record): every repaired vertex must be an original coordinate, every repaired
   face the image of an original face, every removed face must hang within the bound on a
   surviving edge. The bound must not exceed ``max_mesh_deviation_mm``.
   A failed certificate or audit rejects the WHOLE mesh normalization: the original mesh is
   sliced as it is (and may fail; never forced).

Section stage (planar slicer only; reference-plane and nonplanar slicing keep their own,
unchanged section validators): ``RobustSectionNormalizer`` = the GEOMETRY-REPAIR-01 section
rules plus

5. ``WINDING_CONSENSUS_AUDIT_V1``: every accepted section is checked against the mesh face
   orientation; it is accepted only if even-odd, non-zero and positive winding agree
   (``geometry_arrangement.ring_orientation_audit``).
6. ``SECTION_ARRANGEMENT_V1``: a section rejected for crossing, overlapping, duplicate or
   branched contours is classified by the exact planar arrangement of its oriented segments
   (``geometry_arrangement.analyse``) and reconstructed only if every region is unambiguous
   and no boundary vertex is a pinch; the reconstruction must pass the unchanged
   ``connect_segments``. Otherwise the original error stands, with the classification
   attached.
"""

import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from core import mesh_identity
from core.model_errors import ModelGeometryError
from . import geometry_arrangement as ga
from . import geometry_normalization as gn
from .planar_contours import ContourTopologyError, connect_segments

VERSION = 'GEOMETRY_PREPROCESS_V1'
POLICY_VERSION = 'GEOMETRY_ROBUSTNESS_POLICY_V1'
RECORD_CONTRACT = 'GEOMETRY_PREPROCESS_RECORD_V1'
SECTION_CONTRACT = 'ROBUST_SECTION_RECORD_V1'

FINITE_COORDINATE_VALIDATION = 'FINITE_COORDINATE_VALIDATION_V1'
TOPOLOGY_CERTIFICATE = 'TOPOLOGY_CERTIFICATE_V1'
REPAIR_DEVIATION_AUDIT = 'REPAIR_DEVIATION_AUDIT_V1'
WINDING_CONSENSUS_AUDIT = 'WINDING_CONSENSUS_AUDIT_V1'
SECTION_ARRANGEMENT = 'SECTION_ARRANGEMENT_V1'

VALID, INVALID = 'VALID', 'INVALID'
UNCHANGED, ACCEPTED, REJECTED = 'UNCHANGED', 'ACCEPTED', 'REJECTED'
PREPARED = 'PREPARED'
# connect_segments codes a planar arrangement can classify; every other code is left as is
ARRANGEMENT_CODES = frozenset({'SELF_INTERSECTION', 'INTERSECTING_CONTOURS', 'OVERLAPPING_EDGE',
                               'DUPLICATE_EDGE', 'BRANCHED_GRAPH'})
_SECTION_WITNESSES = 50

RULES = (
    {'rule': FINITE_COORDINATE_VALIDATION, 'level': 'mesh', 'action': 'VALIDATE',
     'defect': 'non-finite coordinates or extents, invalid face indices, empty or flat input, '
               'coordinates too large for the slicing tolerance',
     'detection': 'numpy.isfinite, index range, ptp, ulp(max |coordinate|) vs 0.1 tau',
     'accept_if': ['every coordinate and extent finite', 'face indices integer and in range',
                   'max extent > 0', 'ulp(max |coordinate|) <= 0.1 tau / min_ulps_per_resolution'],
     'reject_if': ['NONFINITE_COORDINATE', 'NONFINITE_EXTENT', 'INVALID_FACE_INDEX',
                   'EMPTY_MESH', 'INVALID_ARRAY', 'DEGENERATE_EXTENT',
                   'COORDINATE_PRECISION_INSUFFICIENT'],
     'tolerance': 'min_ulps_per_resolution (default 16)', 'deviation_bound_mm': '0',
     'topology': 'unchanged (validation only)'},
    {'rule': TOPOLOGY_CERTIFICATE, 'level': 'mesh', 'action': 'GATE',
     'defect': 'a repair that changes the topology it should preserve',
     'detection': 'edge use, directed edge use, vertex fans, face components, closed shells, '
                  'Euler characteristic, genus, before and after the repair',
     'accept_if': ['non-manifold edges, pinch vertices, same-direction uses, duplicate and '
                   'degenerate faces, boundary edges not increased',
                   'closed components not decreased; components not increased; a closed '
                   'oriented manifold stays closed; genus unchanged when both are manifold',
                   'face (and for flap-only repairs vertex, edge, boundary and non-manifold '
                   'edge) counts change exactly as the repair record claims'],
     'reject_if': ['any violated invariant: the whole mesh normalization is rejected'],
     'tolerance': 'exact (combinatorial)', 'deviation_bound_mm': '-',
     'topology': 'the gate itself never changes geometry'},
    {'rule': REPAIR_DEVIATION_AUDIT, 'level': 'mesh', 'action': 'GATE',
     'defect': 'a repair whose geometric deviation is not bounded or exceeds the limit',
     'detection': 'independent of the repair record: repaired vertices must be original '
                  'coordinates; each original face maps affinely onto a repaired face, onto '
                  'a repaired edge (collapsed) or hangs on a surviving edge (removed)',
     'accept_if': ['two-sided Hausdorff bound <= max_mesh_deviation_mm',
                   'no new coordinate, no face that is not the image of an original face'],
     'reject_if': ['NEW_COORDINATE', 'NEW_FACE', 'UNBOUNDED_REMOVAL', 'DEVIATION_ABOVE_LIMIT'],
     'tolerance': 'max_mesh_deviation_mm (default 0.05)',
     'deviation_bound_mm': 'max over faces: vertex displacement or apex distance to the '
                           'surviving edge', 'topology': 'unchanged (audit only)'},
    {'rule': WINDING_CONSENSUS_AUDIT, 'level': 'section', 'action': 'GATE',
     'defect': 'a valid-looking section whose mesh orientation contradicts its nesting '
               '(inverted shell, hole with the orientation of material, reversed ring)',
     'detection': 'each cut, oriented by its face normal, must run along its ring as returned '
                  'by connect_segments (outer CCW, holes CW)',
     'accept_if': ['every ring traversed along (winding 0/1 everywhere: even-odd = non-zero '
                   '= positive)'],
     'reject_if': ['INVERTED_RING', 'MIXED_ORIENTATION', 'UNMATCHED_SEGMENT',
                   'UNORIENTED_SEGMENT (layer rejected, code WINDING_CONSENSUS)'],
     'tolerance': 'tau (vertex lookup)', 'deviation_bound_mm': '0',
     'topology': 'unchanged (audit only)'},
    {'rule': SECTION_ARRANGEMENT, 'level': 'section', 'action': 'CLASSIFY_OR_RECONSTRUCT',
     'defect': 'crossing, overlapping, duplicate, touching or branched contours',
     'detection': 'exact planar arrangement of the oriented cuts: contact classes, face '
                  'cycles, exact winding numbers, material area under even-odd, non-zero '
                  'and positive rules',
     'accept_if': ['every region has winding 0 or 1 (all three rules agree)',
                   'no pinch vertex on the material boundary',
                   'the reconstructed rings pass the unchanged connect_segments'],
     'reject_if': ['AMBIGUOUS_MATERIAL (any region with winding not in {0, 1}; every proper '
                   'crossing is such a case)', 'TOUCHING_AT_POINT', 'OPEN_ORIENTED_CHAIN',
                   'AMBIGUOUS_VERTEX', 'UNORIENTED_SEGMENT', 'BUDGET_EXCEEDED',
                   'ARRANGEMENT_INCONSISTENT', 'NOT_VALIDATED'],
     'tolerance': 'tau (weld); predicates exact',
     'deviation_bound_mm': 'float64 rounding of new vertices; dropped point events <= tau',
     'topology': 'material region unchanged; oppositely oriented shared boundary pieces '
                 '(zero-width walls) cancel, so touching rings may merge'},
)
RULE_IDS = tuple(r['rule'] for r in RULES)


def knowledge_records():
    """GEOMETRY-REPAIR-01 catalogue (unchanged) followed by the GEOMETRY-REPAIR-02 rules."""
    return gn.knowledge_records() + [json.loads(json.dumps(r)) for r in RULES]


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'))
                          .encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class RobustnessPolicy:
    """GEOMETRY-REPAIR-02 options around the unchanged GEOMETRY-REPAIR-01 policy."""

    normalization: gn.NormalizationPolicy = field(default_factory=gn.NormalizationPolicy)
    validate_coordinates: bool = True
    min_ulps_per_resolution: int = 16
    topology_certificate: bool = True
    deviation_audit: bool = True
    max_mesh_deviation_mm: float = 0.05
    orientation_audit: bool = True
    arrangement: bool = True
    max_arrangement_edges: int = ga.DEFAULT_MAX_EDGES
    max_arrangement_contacts: int = ga.DEFAULT_MAX_CONTACTS

    def problems(self):
        out = []
        if not isinstance(self.normalization, gn.NormalizationPolicy):
            out.append('normalization must be a NormalizationPolicy')
        else:
            out.extend(self.normalization.problems())
        for name in ('validate_coordinates', 'topology_certificate', 'deviation_audit',
                     'orientation_audit', 'arrangement'):
            if not isinstance(getattr(self, name), bool):
                out.append(f'{name} must be a bool')
        for name in ('min_ulps_per_resolution', 'max_arrangement_edges',
                     'max_arrangement_contacts'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                out.append(f'{name} must be a positive int')
        if not (isinstance(self.max_mesh_deviation_mm, (int, float))
                and not isinstance(self.max_mesh_deviation_mm, bool)
                and math.isfinite(self.max_mesh_deviation_mm)
                and self.max_mesh_deviation_mm >= 0):
            out.append('max_mesh_deviation_mm must be finite and non-negative')
        return out

    def validate(self):
        problems = self.problems()
        if problems:
            raise ValueError('Invalid robustness policy: ' + '; '.join(problems))
        return self

    def to_json(self):
        data = asdict(self)
        data['normalization'] = self.normalization.to_json()
        return {'version': POLICY_VERSION, **data}

    def sha256(self):
        return _digest(self.to_json())


class GeometryPreprocessError(ModelGeometryError):
    """The input cannot be preprocessed; ``record`` holds the structured evidence. A verdict on
    the model only if every code is in ``core.model_errors.GEOMETRY_CODES``."""

    def __init__(self, record):
        self.record = record
        codes = record.get('validation', {}).get('codes', [])
        self.diagnostics = [{'code': code} for code in codes]
        super().__init__(codes, 'Geometry preprocessing rejected the input: ' + ', '.join(codes))


# ------------------------------------------------------------------ 1. validation
def validate_coordinates(vertices, faces, *, min_ulps_per_resolution=16):
    """``FINITE_COORDINATE_VALIDATION_V1`` record for raw mesh arrays (never raises)."""
    codes, out = [], {'rule': FINITE_COORDINATE_VALIDATION,
                      'min_ulps_per_resolution': int(min_ulps_per_resolution)}
    try:
        v = np.asarray(vertices)
        f = np.asarray(faces)
    except Exception as exc:                                   # noqa: BLE001 – recorded
        return {**out, 'status': INVALID, 'codes': ['INVALID_ARRAY'], 'error': repr(exc)}
    if v.ndim != 2 or v.shape[1:] != (3,) or f.ndim != 2 or f.shape[1:] != (3,) or \
            v.dtype.kind not in 'fiu' or f.dtype.kind not in 'iu':
        return {**out, 'status': INVALID, 'codes': ['INVALID_ARRAY'],
                'shapes': [list(v.shape), list(f.shape)], 'dtypes': [str(v.dtype), str(f.dtype)]}
    out.update({'vertices': int(len(v)), 'faces': int(len(f))})
    if not len(v) or not len(f):
        return {**out, 'status': INVALID, 'codes': ['EMPTY_MESH']}
    v = v.astype(float)
    finite_rows = np.isfinite(v).all(axis=1)
    out['nonfinite_vertices'] = int((~finite_rows).sum())
    if out['nonfinite_vertices']:
        codes.append('NONFINITE_COORDINATE')
        out['first_nonfinite_vertex'] = int(np.flatnonzero(~finite_rows)[0])
    if int(f.min()) < 0 or int(f.max()) >= len(v):
        codes.append('INVALID_FACE_INDEX')
    else:
        used = np.zeros(len(v), dtype=bool)
        used[f.reshape(-1)] = True
        out['unreferenced_vertices'] = int((~used).sum())
        out['repeated_index_faces'] = int(((f[:, 0] == f[:, 1]) | (f[:, 1] == f[:, 2])
                                           | (f[:, 2] == f[:, 0])).sum())
    if not codes:
        with np.errstate(over='ignore', invalid='ignore'):
            extent = np.ptp(v, axis=0)
        if not np.isfinite(extent).all():
            codes.append('NONFINITE_EXTENT')
        elif float(extent.max()) <= 0.0:
            codes.append('DEGENERATE_EXTENT')
        else:
            tau = gn.contour_tolerance(np.array([v.min(axis=0), v.max(axis=0)]))
            largest = float(np.abs(v).max())
            ulp = math.ulp(largest)
            resolution = 0.1 * tau
            out.update({'extent_mm': extent.tolist(), 'contour_tolerance_mm': tau,
                        'point_event_resolution_mm': resolution,
                        'max_abs_coordinate_mm': largest, 'ulp_at_max_mm': ulp,
                        'ulps_per_resolution': resolution / ulp})
            if resolution / ulp < min_ulps_per_resolution:
                codes.append('COORDINATE_PRECISION_INSUFFICIENT')
    return {**out, 'status': VALID if not codes else INVALID, 'codes': codes}


# ------------------------------------------------------------------ 2. topology certificate
class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, i):
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[max(a, b)] = min(a, b)


def topology_certificate(vertices, faces):
    """Topological invariants of an indexed triangle mesh (JSON-ready)."""
    V = np.asarray(vertices, dtype=float)
    F = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    base = gn.topology_summary(V, F)
    rows = F.tolist()
    incident = defaultdict(list)
    for fi, (a, b, c) in enumerate(rows):
        for p, q in ((a, b), (b, c), (c, a)):
            incident[min(p, q), max(p, q)].append(fi)
    # vertex fans: corners (face, vertex) joined across the edges at that vertex
    corner = {}
    for fi, face in enumerate(rows):
        for v in face:
            corner.setdefault((fi, v), len(corner))
    uf = _UF(len(corner))
    for (p, q), fs in incident.items():
        for v in (p, q):
            ids = [corner[(fi, v)] for fi in fs if (fi, v) in corner]
            for other in ids[1:]:
                uf.union(ids[0], other)
    fans = defaultdict(set)
    for (fi, v), cid in corner.items():
        fans[v].add(uf.find(cid))
    pinch = sorted(v for v, roots in fans.items() if len(roots) > 1)
    # face components (shared edges), per component counts
    fu = _UF(len(rows))
    for fs in incident.values():
        for other in fs[1:]:
            fu.union(fs[0], other)
    comp_faces = defaultdict(list)
    for fi in range(len(rows)):
        comp_faces[fu.find(fi)].append(fi)
    components = []
    for root in sorted(comp_faces):
        fl = comp_faces[root]
        sub = F[fl]
        verts = np.unique(sub)
        info = gn.topology_summary(V, sub)
        chi = int(len(verts)) - info['edges'] + info['faces']
        components.append({'faces': info['faces'], 'vertices': int(len(verts)),
                           'edges': info['edges'], 'euler_characteristic': chi,
                           'boundary_edges': info['boundary_edges'],
                           'closed_oriented_manifold': info['closed_oriented_manifold'],
                           'signed_volume_mm3': info['signed_volume_mm3']})
    # boundary loops (components of the boundary-edge graph)
    boundary = [e for e, fs in incident.items() if len(fs) == 1]
    bu = _UF(len(V))
    bverts = set()
    for p, q in boundary:
        bu.union(p, q)
        bverts.update((p, q))
    loops = len({bu.find(v) for v in bverts})
    used = np.unique(F) if len(F) else np.zeros(0, dtype=np.int64)
    chi_total = int(len(used)) - base['edges'] + base['faces']
    manifold = base['nonmanifold_edges'] == 0 and not pinch
    genus_sum = (2 * len(components) - chi_total - loops) if manifold else None
    closed = [c for c in components if c['closed_oriented_manifold']]
    return {**base, 'referenced_vertices': int(len(used)), 'nonmanifold_vertices': len(pinch),
            'pinch_vertices_xyz': [V[v].tolist() for v in pinch[:10]],
            'components': len(components), 'closed_components': len(closed),
            'boundary_loops': loops, 'euler_characteristic': chi_total,
            'manifold': manifold,
            'genus_sum': None if genus_sum is None else (genus_sum // 2 if genus_sum % 2 == 0
                                                         else genus_sum / 2),
            'closed_volume_mm3': math.fsum(c['signed_volume_mm3'] for c in closed)
            if closed else None,
            'component_table': components[:50]}


_NOT_WORSE = ('nonmanifold_edges', 'nonmanifold_vertices', 'same_direction_edge_uses',
              'duplicate_faces', 'degenerate_faces', 'boundary_edges')


def expected_deltas(normalization_record):
    """Exact count changes the GEOMETRY-REPAIR-01 record claims (applied repairs only)."""
    counts = Counter()
    for repair in normalization_record['repairs']:
        if repair['status'] == gn.APPLIED:
            counts[repair['rule']] += 1
    deltas = {'faces': -(counts[gn.COLLAPSED_FACE] + counts[gn.DANGLING_FLAP_FACE])}
    only_flaps = (counts[gn.DANGLING_FLAP_FACE] and not counts[gn.EXACT_DUPLICATE_VERTEX]
                  and not counts[gn.NEAR_DUPLICATE_VERTEX_WELD])
    if only_flaps:
        n = counts[gn.DANGLING_FLAP_FACE]
        deltas.update({'referenced_vertices': -n, 'edges': -2 * n, 'boundary_edges': -2 * n,
                       'nonmanifold_edges': -n, 'euler_characteristic': 0})
    return deltas


def certificate_gate(before, after, expected=None):
    """Violated invariants (empty list: the repair preserved the topology)."""
    out = [f'{key.upper()}_INCREASED' for key in _NOT_WORSE if after[key] > before[key]]
    if after['closed_components'] < before['closed_components']:
        out.append('CLOSED_COMPONENTS_DECREASED')
    if after['components'] > before['components']:
        out.append('COMPONENTS_INCREASED')
    if before['closed_oriented_manifold'] and not after['closed_oriented_manifold']:
        out.append('CLOSURE_LOST')
    if before['genus_sum'] is not None and after['genus_sum'] is not None and \
            before['genus_sum'] != after['genus_sum']:
        out.append('GENUS_CHANGED')
    for key, delta in sorted((expected or {}).items()):
        if after[key] - before[key] != delta:
            out.append(f'UNEXPECTED_DELTA_{key.upper()}')
    return out


# ------------------------------------------------------------------ 3. deviation audit
def _canonical(face):
    k = face.index(min(face))
    return tuple(face[k:] + face[:k])


def deviation_audit(original_vertices, original_faces, vertices, faces, *, weld_tolerance_mm,
                    limit_mm):
    """``REPAIR_DEVIATION_AUDIT_V1``: two-sided Hausdorff bound between two meshes."""
    ov = np.asarray(original_vertices, dtype=float) + 0.0
    of = np.asarray(original_faces, dtype=np.int64).reshape(-1, 3).tolist()
    nv = np.asarray(vertices, dtype=float) + 0.0
    nf = np.asarray(faces, dtype=np.int64).reshape(-1, 3).tolist()
    w = float(weld_tolerance_mm)
    original_set = {tuple(row) for row in ov.tolist()}
    new_coordinates = sum(1 for row in nv.tolist() if tuple(row) not in original_set)
    index = {tuple(row): i for i, row in enumerate(nv.tolist())}
    wn, wd = w.as_integer_ratio()

    def cell(value):                                   # exact grid of cell size w
        n, d = float(value).as_integer_ratio()
        return n * wd // (d * wn)

    cells = defaultdict(list)
    for i, row in enumerate(nv.tolist()):
        cells[tuple(map(cell, row))].append(i)
    image, displacement = [], []
    for row in ov.tolist():
        key = tuple(row)
        if key in index:
            image.append(index[key])
            displacement.append(0.0)
            continue
        base = tuple(map(cell, row))
        best = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for i in cells.get((base[0] + dx, base[1] + dy, base[2] + dz), ()):
                        d = math.dist(row, nv[i].tolist())
                        if d <= w and (best is None or (d, i) < best):
                            best = (d, i)
        image.append(None if best is None else best[1])
        displacement.append(0.0 if best is None else best[0])
    edges = set()
    for a, b, c in nf:
        edges.update(((min(a, b), max(a, b)), (min(b, c), max(b, c)), (min(c, a), max(c, a))))
    normalized_faces = Counter(_canonical(list(face)) for face in nf)
    used = Counter()
    bounds, removed, collapsed, unbounded = [], 0, 0, []
    for face in of:
        img = [image[v] for v in face]
        disp = max(displacement[v] for v in face)
        if None not in img and len(set(img)) == 3 and normalized_faces[_canonical(img)] > \
                used[_canonical(img)]:
            used[_canonical(img)] += 1
            bounds.append(disp)
            continue
        if None not in img and len(set(img)) < 3:
            distinct = sorted(set(img))
            if len(distinct) == 1 or (distinct[0], distinct[1]) in edges:
                collapsed += 1
                bounds.append(disp)
                continue
        best = None
        for k in range(3):
            p, q, r = face[k], face[(k + 1) % 3], face[(k + 2) % 3]
            if image[p] is None or image[q] is None or image[p] == image[q]:
                continue
            if (min(image[p], image[q]), max(image[p], image[q])) not in edges:
                continue
            bound = max(displacement[p], displacement[q],
                        gn._distance_to_segment(ov[r], nv[image[p]], nv[image[q]]))
            best = bound if best is None else min(best, bound)
        if best is None:
            unbounded.append([ov[v].tolist() for v in face])
        else:
            removed += 1
            bounds.append(best)
    new_faces = sum(n - used[k] for k, n in normalized_faces.items() if n > used[k])
    hausdorff = max(bounds) if bounds else 0.0
    violations = []
    if new_coordinates:
        violations.append('NEW_COORDINATE')
    if new_faces:
        violations.append('NEW_FACE')
    if unbounded:
        violations.append('UNBOUNDED_REMOVAL')
    if hausdorff > limit_mm:
        violations.append('DEVIATION_ABOVE_LIMIT')
    return {'rule': REPAIR_DEVIATION_AUDIT, 'hausdorff_bound_mm': hausdorff,
            'limit_mm': float(limit_mm), 'max_vertex_displacement_mm': max(displacement,
                                                                           default=0.0),
            'kept_or_moved_faces': len(of) - removed - collapsed - len(unbounded),
            'collapsed_faces': collapsed, 'removed_faces': removed,
            'unbounded_faces': unbounded[:10], 'new_coordinates': new_coordinates,
            'new_faces': new_faces, 'violations': violations,
            'status': ACCEPTED if not violations else REJECTED}


# ------------------------------------------------------------------ 4. robust sections
def _diagnostic(code, layer, slice_z, **evidence):
    return {'component': None, 'code': code, 'layer': layer,
            'slice_z_mm': None if slice_z is None else float(slice_z), 'vertex_count': 0,
            'edge_count': 0, **evidence}


def _arrangement_summary(result):
    keep = ('verdict', 'segments', 'nodes', 'edges', 'weld_deviation_mm', 'components',
            'affected_components',
            'contacts', 'contact_witnesses', 'arrangement', 'cycles', 'winding_histogram',
            'interpretation_areas_mm2', 'ambiguous_cycles', 'ambiguous_rings',
            'unaffected_rings', 'rings_before', 'rings_after', 'rounding_deviation_mm',
            'pinch_vertices', 'unbalanced_nodes', 'witness_xy', 'reason', 'limit',
            'unoriented_segments', 'collapsed_segments')
    return {k: result[k] for k in keep if k in result}


class RobustSectionNormalizer(gn.SectionNormalizer):
    """GEOMETRY-REPAIR-01 section rules + winding consensus audit + planar arrangement.

    Passed as ``section_normalization`` to ``slicer._slice_contours`` or
    ``generate_planar_segments``; it asks the slicer for the face of every cut
    (``wants_segment_faces``) to orient the cuts by the mesh.
    """

    def __init__(self, policy=None):
        self.robust_policy = (RobustnessPolicy() if policy is None else policy).validate()
        super().__init__(self.robust_policy.normalization)
        self.wants_segment_faces = (self.robust_policy.orientation_audit
                                    or self.robust_policy.arrangement)
        self.audit = Counter()
        self.audit_failures = []
        self.arrangement_counts = Counter()
        self.arrangement_records = []
        self.max_arrangement_deviation_mm = 0.0

    def connect(self, segments, point_events, tolerance, xy_epsilon, *, layer=None,
                slice_z=None, preserve_order=False, triangles=None, segment_faces=None):
        segments = list(segments)
        oriented, unoriented = None, 0
        if self.wants_segment_faces and triangles is not None and segment_faces is not None:
            oriented, unoriented = ga.orient_section_segments(triangles, segment_faces, segments)
        try:
            rings = super().connect(segments, point_events, tolerance, xy_epsilon, layer=layer,
                                    slice_z=slice_z, preserve_order=preserve_order)
        except ContourTopologyError as exc:
            if not self.robust_policy.arrangement or oriented is None:
                raise
            return self._arrange(exc, oriented, unoriented, tolerance, layer, slice_z,
                                 preserve_order, len(point_events))
        if self.robust_policy.orientation_audit:
            self._audit(rings, oriented, unoriented, tolerance, layer, slice_z, preserve_order)
        return rings

    def _audit(self, rings, oriented, unoriented, tolerance, layer, slice_z, preserve_order):
        if oriented is None or preserve_order:
            self.audit['skipped'] += 1
            return
        self.audit['sections'] += 1
        result = ga.ring_orientation_audit(rings, oriented, tolerance)
        if unoriented:
            result['unoriented_segments'] = unoriented
            result['consistent'] = False
        if result['consistent']:
            self.audit['consistent'] += 1
            return
        self.audit['failed'] += 1
        reason = ('UNORIENTED_SEGMENT' if unoriented else 'UNMATCHED_SEGMENT'
                  if result['unmatched'] else 'INVERTED_RING' if result['inverted_rings']
                  else 'MIXED_ORIENTATION' if result['mixed_rings'] else 'UNCOVERED_RING')
        entry = {'layer': layer, 'slice_z_mm': None if slice_z is None else float(slice_z),
                 'reason': reason, **{k: result[k] for k in (
                     'rings', 'along', 'against', 'unmatched', 'inverted_rings',
                     'mixed_rings', 'uncovered_rings')}}
        if len(self.audit_failures) < _SECTION_WITNESSES:
            self.audit_failures.append(entry)
        first = sorted([r['ring'] for r in result['inverted_rings']]
                       + [r['ring'] for r in result['mixed_rings']]
                       + list(result['uncovered_rings'])) or [0]
        raise ContourTopologyError([{**_diagnostic('WINDING_CONSENSUS', layer, slice_z,
                                                   reason=reason, rings=result['rings'],
                                                   against=result['against']),
                                     'component': first[0]}])

    def _arrange(self, exc, oriented, unoriented, tolerance, layer, slice_z, preserve_order,
                 point_event_count):
        codes = sorted({d['code'] for d in exc.diagnostics})
        self.arrangement_counts['failed_sections'] += 1
        if not set(codes) <= ARRANGEMENT_CODES:
            self.arrangement_counts['not_eligible'] += 1
            raise exc
        self.arrangement_counts['attempted'] += 1
        result = ga.analyse(oriented, tolerance, unoriented=unoriented,
                            max_edges=self.robust_policy.max_arrangement_edges,
                            max_contacts=self.robust_policy.max_arrangement_contacts)
        entry = {'layer': layer, 'slice_z_mm': None if slice_z is None else float(slice_z),
                 'codes': codes, **_arrangement_summary(result)}
        verdict = result['verdict']
        rings = None
        if verdict in ga.ACCEPTING:
            pieces = [(ring[i], ring[(i + 1) % len(ring)]) for ring in result['rings']
                      for i in range(len(ring))]
            try:
                rings = connect_segments(pieces, tolerance, layer=layer, slice_z=slice_z,
                                         preserve_order=preserve_order)
            except ContourTopologyError as again:
                verdict = 'NOT_VALIDATED'
                entry['validation_codes'] = sorted({d['code'] for d in again.diagnostics})
        deviation = max(result.get('rounding_deviation_mm', 0.0),
                        result.get('weld_deviation_mm', 0.0),
                        float(tolerance) if point_event_count else 0.0)
        entry['verdict'] = verdict
        entry['dropped_point_events'] = point_event_count if rings is not None else 0
        entry['deviation_mm'] = deviation if rings is not None else 0.0
        self.arrangement_counts[verdict] += 1
        if len(self.arrangement_records) < _SECTION_WITNESSES:
            self.arrangement_records.append(entry)
        if rings is None:
            raise ContourTopologyError(list(exc.diagnostics) + [_diagnostic(
                'ARRANGEMENT_' + verdict, layer, slice_z,
                contacts={k: v for k, v in result.get('contacts', {}).items() if v},
                winding_histogram=result.get('winding_histogram'),
                interpretation_areas_mm2=result.get('interpretation_areas_mm2'))]) from exc
        self.max_arrangement_deviation_mm = max(self.max_arrangement_deviation_mm, deviation)
        return rings

    def to_json(self):
        base = super().to_json()
        return {'contract': SECTION_CONTRACT, 'version': VERSION,
                'policy': self.robust_policy.to_json(),
                'policy_sha256': self.robust_policy.sha256(),
                'section_normalization': base,
                'winding_consensus_audit': {**{k: self.audit[k] for k in (
                    'sections', 'consistent', 'failed', 'skipped')},
                    'failures': list(self.audit_failures)},
                'arrangement': {'counts': dict(sorted(self.arrangement_counts.items())),
                                'records': list(self.arrangement_records)},
                'max_accepted_deviation_mm': max(base['max_accepted_deviation_mm'],
                                                 self.max_arrangement_deviation_mm)}


# ------------------------------------------------------------------ 5. shared API
@dataclass
class PreparedGeometry:
    """Prepared input for the three slicers; ``mesh`` is the original object when nothing
    was repaired or the repair was rejected."""

    mesh: object
    record: dict
    policy: RobustnessPolicy
    _mesh_data: object = field(default=None, repr=False)

    @property
    def status(self):
        return self.record['status']

    def mesh_data(self):
        """``reference_plane_slicing.MeshData`` of ``mesh`` (reference-plane and nonplanar
        slicing); its order-free geometry identity must equal that of ``mesh``."""
        if self._mesh_data is None:
            from . import reference_plane_slicing as rps
            md = rps.prepare_mesh(self.mesh)
            equal = mesh_identity.geometry_sha256(md) == self.record['prepared'][
                'geometry_sha256']
            self.record['mesh_data'] = {'representation_sha256': md.representation_sha256,
                                        'geometry_sha256': mesh_identity.geometry_sha256(md),
                                        'geometry_equal_prepared': equal,
                                        'vertices': int(len(md.vertices)),
                                        'faces': int(len(md.faces))}
            if not equal:
                raise GeometryPreprocessError({**self.record, 'validation': {
                    'codes': ['MESH_DATA_GEOMETRY_MISMATCH']}})
            self._mesh_data = md
        return self._mesh_data

    def section_normalizer(self):
        return RobustSectionNormalizer(self.policy)

    def planar_kwargs(self):
        return {'section_normalization': self.section_normalizer()}


def _identity(mesh):
    return {'representation_sha256': mesh_identity.representation_sha256(mesh),
            'geometry_sha256': mesh_identity.geometry_sha256(mesh)}


def prepare_geometry(mesh, policy=None, *, source=None):
    """Validate, normalize, certify and audit ``mesh`` (trimesh-like); never modifies it."""
    policy = (RobustnessPolicy() if policy is None else policy).validate()
    vertices = np.asarray(mesh.vertices)
    faces = np.asarray(mesh.faces)
    record = {'contract': RECORD_CONTRACT, 'version': VERSION, 'policy': policy.to_json(),
              'policy_sha256': policy.sha256(),
              'normalization_policy_sha256': policy.normalization.sha256(),
              'source': source, 'rules': list(RULE_IDS)}
    validation = (validate_coordinates(vertices, faces,
                                       min_ulps_per_resolution=policy.min_ulps_per_resolution)
                  if policy.validate_coordinates else {'status': 'SKIPPED', 'codes': []})
    record['validation'] = validation
    if validation['status'] == INVALID:
        record['status'] = REJECTED
        raise GeometryPreprocessError(record)
    V, F = np.asarray(vertices, dtype=float), np.asarray(faces, dtype=np.int64)
    record['original'] = _identity(mesh)
    before = topology_certificate(V, F) if policy.topology_certificate else None
    normalized, normalization = gn.normalize_mesh(mesh, policy.normalization)
    record['mesh_normalization'] = normalization
    record['certificate_before'] = before
    decision, violations, chosen = UNCHANGED, [], mesh
    if normalization['changed']:
        nV = np.asarray(normalized.vertices, dtype=float)
        nF = np.asarray(normalized.faces, dtype=np.int64)
        if policy.topology_certificate:
            after = topology_certificate(nV, nF)
            record['certificate_after'] = after
            record['expected_deltas'] = expected_deltas(normalization)
            record['certificate_violations'] = certificate_gate(before, after,
                                                                record['expected_deltas'])
            violations += record['certificate_violations']
        if policy.deviation_audit:
            audit = deviation_audit(V, F, nV, nF,
                                    weld_tolerance_mm=normalization['tolerances'][
                                        'weld_tolerance_mm'],
                                    limit_mm=policy.max_mesh_deviation_mm)
            audit['record_max_deviation_mm'] = normalization['max_deviation_mm']
            audit['record_within_bound'] = (normalization['max_deviation_mm']
                                            <= audit['hausdorff_bound_mm'] * (1 + 1e-12))
            if not audit['record_within_bound']:
                audit['violations'].append('RECORD_EXCEEDS_AUDIT_BOUND')
            record['deviation_audit'] = audit
            violations += audit['violations']
        post = validate_coordinates(nV, nF,
                                    min_ulps_per_resolution=policy.min_ulps_per_resolution)
        record['validation_after'] = post
        violations += [f'POST_{code}' for code in post['codes']]
        decision = REJECTED if violations else ACCEPTED
        chosen = mesh if violations else normalized
    record['decision'] = decision
    record['violations'] = violations
    record['prepared'] = _identity(chosen)
    record['prepared']['is_original_object'] = chosen is mesh
    record['prepared_context_sha256'] = mesh_identity.context_sha256(
        record['prepared']['representation_sha256'], unit='mm', parameters={
            'robustness_policy_sha256': policy.sha256(),
            'original_geometry_sha256': record['original']['geometry_sha256']})
    record['max_mesh_deviation_mm'] = (record.get('deviation_audit', {}).get(
        'hausdorff_bound_mm', 0.0) if decision == ACCEPTED else 0.0)
    record['status'] = PREPARED
    record['consumers'] = {
        'planar': 'mesh + planar_kwargs() (mesh rules + RobustSectionNormalizer)',
        'reference_plane': 'mesh_data() (mesh rules; slice_mesh section validator unchanged)',
        'nonplanar': 'mesh_data() (mesh rules; build_sequence section validator unchanged)'}
    return PreparedGeometry(chosen, record, policy)


def prepare_stl(path, policy=None):
    """``core.mesh_io.load_stl`` + file identity + ``prepare_geometry``."""
    from core.mesh_io import load_stl
    path = Path(path)
    mesh = load_stl(path)
    return prepare_geometry(mesh, policy, source={
        'file': path.name, 'file_sha256': mesh_identity.file_sha256(path)})
