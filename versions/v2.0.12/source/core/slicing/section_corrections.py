"""ADAPT-01.1 / ADAPT-01.2 - two corrections of layer sections that cannot be verified.

The GUI applies both, and then ADAPT-01.4 (``contour_graph``) and GEOMETRY-REPAIR-03
(``mesh_orientation``, ``local_repair``) to what is left, to every layer sequence (``AUTOMATIC``) without showing it: a corrected
layer looks like any other layer, a refused one stays UNRESOLVED, and the evidence goes to the
runtime log only. ``SectionCorrections()`` has all off, for the research scripts and their
recorded results; then nothing in this module runs and every result, identifier and record is
what it was. The corrections are independent of each other. The mesh, the
planned layer planes, support handling, machine geometry and kinematics are never touched.

SMALL_OVERLAP_UNION_V1 (``unite_small_overlaps``, robust geometry mode only)
    A section whose only defect is that a contour crosses ITSELF and so covers a tiny area
    twice (winding number 2) is read as the union of its material. Accepted only if

    * every contact of the section is a proper crossing, each within one contour;
    * every region has winding 0, 1 or 2 (no inverted region, nothing covered three times);
    * the doubly covered area of the whole layer is at most ``max_ambiguous_area_mm2``;
    * every doubly covered region is at most ``max_ambiguous_extent_mm`` long and touches the
      boundary of the union (so it is a fold of the contour, not a contour lying inside another);
    * each contour gives exactly one contour of the same sense (material stays material, a hole
      stays a hole): no contour appears, vanishes, merges or is split, a gap sealed by the
      overlap (a new hole) is refused too;
    * the united rings pass the unchanged ``connect_segments`` and the exact arrangement again
      (every region 0/1, same number of rings).

    The boundary moves at most by the extent of the doubly covered region it ran around
    (``deviation_bound_mm``): the dropped pieces bound that region, which touches the union's
    boundary. ``slice_result`` has the united contours, ``planned_slice_result`` the original
    ones. The united boundary is a part of the original one, so what was proven for the original
    contours against the neighbouring layers holds for it.

COPLANAR_RESAMPLING_V1 (``resample_coplanar``, every geometry mode)
    A planned plane that contains mesh faces has no defined section. Only such a layer (faces in
    the plane confirmed, no open chain, no non-manifold edge) is cut again inside its own slab,
    at the shares of ``layer_toolpath.PathSettings.shares`` measured by
    ``adaptive_layers.TrialLayer.section_level`` - the sampling the layer trials already use.
    The first cut is taken that

    * is a regular section by the unchanged ``rps.slice_mesh``;
    * lies strictly between the planned boundaries of the layer;
    * passes the planar section rules of the robust mode (with the union above if that is on);
    * has contours that match those just below the planned plane one to one (nothing appears,
      vanishes, merges or splits on the way, holes included).

    ``Layer.plane_origin`` / ``plane_normal`` / ``z_level_mm`` stay the planned boundary; the cut
    used is ``slice_result.plane``. The whole sequence is validated with the cuts that are used.

A refused correction leaves the layer as it was and records why. Physical status: NOT_QUALIFIED.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace

import numpy as np

from . import geometry_arrangement as ga
from . import geometry_preprocess as gp
from . import reference_plane_slicing as rps
from .planar_contours import ContourTopologyError, connect_segments

CONTRACT = 'SECTION_CORRECTION_RECORD_V1'
SMALL_OVERLAP_UNION = 'SMALL_OVERLAP_UNION_V1'
COPLANAR_RESAMPLING = 'COPLANAR_RESAMPLING_V1'
CONTOUR_GRAPH_REBUILD = 'CONTOUR_GRAPH_REBUILD_V1'          # ADAPT-01.4, see contour_graph
ORIENTATION_RETRY = 'ORIENTATION_RETRY_V1'                  # GEOMETRY-REPAIR-03.2, mesh_orientation
LOCAL_CONTOUR_REPAIR = 'LOCAL_CONTOUR_REPAIR_V1'            # GEOMETRY-REPAIR-03.3, local_repair
ACCEPTED, REFUSED = 'ACCEPTED', 'REFUSED'
PHYSICAL_STATUS = 'NOT_QUALIFIED'
REFERENCE_SHARE = 0.01                  # 'just below' the planned plane, in layer thicknesses


_SWITCHES = ('unite_small_overlaps', 'resample_coplanar', 'rebuild_contour_graph',
             'restore_orientation', 'repair_local_contours')


@dataclass(frozen=True)
class SectionCorrections:
    unite_small_overlaps: bool = False
    resample_coplanar: bool = False
    max_ambiguous_area_mm2: float = 0.001       # cumulative per layer (owner decision)
    max_ambiguous_extent_mm: float = 0.1        # a quarter of a 0.4 mm bead
    rebuild_contour_graph: bool = False         # ADAPT-01.4
    restore_orientation: bool = False           # GEOMETRY-REPAIR-03.2, after a failed rebuild
    repair_local_contours: bool = False         # GEOMETRY-REPAIR-03.3, after all others
    max_repair_displacement_mm: float = 0.05    # inclusive (owner decision, provisional)
    max_repair_area_mm2: float = 0.001          # inclusive, cumulative per section (the same)

    def __post_init__(self):
        for name in _SWITCHES:
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f'{name}: true vagy false kell')
        for name in ('max_ambiguous_area_mm2', 'max_ambiguous_extent_mm',
                     'max_repair_displacement_mm', 'max_repair_area_mm2'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not math.isfinite(value) or value <= 0:
                raise ValueError(f'{name}: pozitív, véges szám kell')

    @property
    def enabled(self) -> bool:
        return any(getattr(self, name) for name in _SWITCHES)

    def canonical(self) -> dict:
        """What defines the result: only what is switched on."""
        out = {}
        if self.unite_small_overlaps:
            out[SMALL_OVERLAP_UNION] = {
                'max_ambiguous_area_mm2': float(self.max_ambiguous_area_mm2),
                'max_ambiguous_extent_mm': float(self.max_ambiguous_extent_mm)}
        if self.resample_coplanar:
            out[COPLANAR_RESAMPLING] = {'shares': [float(s) for s in sampling_shares()]}
        if self.rebuild_contour_graph:
            out[CONTOUR_GRAPH_REBUILD] = {}
        if self.restore_orientation:
            out[ORIENTATION_RETRY] = {}
        if self.repair_local_contours:
            out[LOCAL_CONTOUR_REPAIR] = {
                'max_repair_displacement_mm': float(self.max_repair_displacement_mm),
                'max_repair_area_mm2': float(self.max_repair_area_mm2)}
        return out

    def to_json(self) -> dict:
        return asdict(self)


AUTOMATIC = SectionCorrections(unite_small_overlaps=True, resample_coplanar=True,
                               rebuild_contour_graph=True, restore_orientation=True,
                               repair_local_contours=True)


def sampling_shares():
    """Where a layer is cut, from its top: the existing rule of the layer toolpaths."""
    from .layer_toolpath import PathSettings
    return PathSettings().shares


# ------------------------------------------------------------------ 1. small overlaps
def _signed_area(points):
    return sum(p[0] * q[1] - p[1] * q[0] for p, q in zip(points, points[1:] + points[:1])) / 2


def _extent(points):
    xy = np.array([[float(x), float(y)] for x, y in points])
    if len(xy) > 2000:                                   # an upper bound is enough
        return float(np.linalg.norm(np.ptp(xy, axis=0)))
    return float(np.sqrt(((xy[:, None] - xy[None]) ** 2).sum(axis=2).max()))


def unite_small_overlaps(oriented_segments, tolerance, corrections, *, unoriented=0,
                         max_edges=ga.DEFAULT_MAX_EDGES, max_contacts=ga.DEFAULT_MAX_CONTACTS):
    """The union of a section with small self-overlaps, or why there is none.

    ``oriented_segments``: cuts with the material on the left. Returns a record with ``status``;
    an accepted one has ``rings`` (float, no repeated end point, material on the left)."""
    record = {'contract': CONTRACT, 'correction': SMALL_OVERLAP_UNION, 'status': REFUSED,
              'limits': {'max_ambiguous_area_mm2': corrections.max_ambiguous_area_mm2,
                         'max_ambiguous_extent_mm': corrections.max_ambiguous_extent_mm},
              'physical_status': PHYSICAL_STATUS}

    def refuse(reason, **evidence):
        return {**record, 'reason': reason, **evidence}

    regions = {}
    result = ga.analyse(oriented_segments, tolerance, unoriented=unoriented,
                        max_edges=max_edges, max_contacts=max_contacts, regions=regions)
    if result['verdict'] != ga.AMBIGUOUS_MATERIAL:
        return refuse('NOT_AN_OVERLAP', verdict=result['verdict'])
    contacts = {k: v for k, v in result['contacts'].items() if v}
    record.update(contacts=contacts, winding_histogram=result['winding_histogram'])
    points, winding = regions['points'], regions['winding']
    cycles, cycle_of = regions['cycles'], regions['cycle_of']
    double = [c for c in range(len(cycles)) if winding[c] == 2]
    area = float(sum((_signed_area([points[h[0]] for h in cycles[c]]) for c in double), 0))
    extents = [_extent([points[h[0]] for h in cycles[c]]) for c in double]
    record.update(ambiguous_area_mm2=area, ambiguous_regions=len(double),
                  ambiguous_extent_mm=max(extents, default=0.0),
                  original_contours=result['components'])
    if set(contacts) != {ga.PROPER_CROSSING}:
        return refuse('CONTACT_NOT_A_CROSSING')
    if any(a != b for a, b in regions['crossing_components']):
        return refuse('CROSSES_ANOTHER_CONTOUR')
    if result['ambiguous_rings']:
        return refuse('CONTOUR_INSIDE_OVERLAP')
    if any(w < 0 for w in winding.values()):
        return refuse('INVERTED_REGION')
    if any(w > 2 for w in winding.values()):
        return refuse('COVERED_MORE_THAN_TWICE')
    if area > corrections.max_ambiguous_area_mm2:
        return refuse('AREA_ABOVE_LIMIT')
    if record['ambiguous_extent_mm'] > corrections.max_ambiguous_extent_mm:
        return refuse('EXTENT_ABOVE_LIMIT')

    # boundary of the union: covered on the left, void on the right
    following = {}
    for h, c in cycle_of.items():
        if winding[c] >= 1 and winding[cycle_of[h[1], h[0]]] == 0:
            if h[0] in following:
                return refuse('TOUCHING_AT_POINT')
            following[h[0]] = h[1]
    if any(not any(h[0] in following for h in cycles[c]) for c in double):
        return refuse('OVERLAP_INSIDE_MATERIAL')
    component_of = regions['component_of_point']         # original contour of an arrangement point
    made, rings, seen = defaultdict(list), [], set()
    for start in sorted(following):
        if start in seen:
            continue
        ring, at = [], start
        while at not in seen:
            seen.add(at)
            ring.append(at)
            at = following[at]
        made[component_of[ring[0]]].append(_signed_area([points[p] for p in ring]))
        rings.append([(float(points[p][0]), float(points[p][1])) for p in ring])
    for component, before in regions['component_area'].items():
        after = made.get(component, [])
        if len(after) != 1:
            return refuse('CONTOUR_COUNT_CHANGES', contour_becomes=len(after))
        if (after[0] > 0) != (before > 0):
            return refuse('CONTOUR_SENSE_CHANGES')
    rings += regions['unaffected_rings']

    # the united section must stand on its own
    pieces = [(r[i], r[(i + 1) % len(r)]) for r in rings for i in range(len(r))]
    again = ga.analyse(pieces, tolerance, max_edges=max_edges, max_contacts=max_contacts)
    if again['verdict'] != ga.CONSISTENT or len(again['rings']) != result['components']:
        return refuse('UNION_NOT_VALID', verdict=again['verdict'])
    try:
        closed = connect_segments(pieces, tolerance, preserve_order=False)
    except ContourTopologyError as exc:
        return refuse('UNION_NOT_VALID', codes=sorted({d['code'] for d in exc.diagnostics}))
    if len(closed) != result['components']:
        return refuse('UNION_NOT_VALID', contours=len(closed))
    return {**record, 'status': ACCEPTED, 'reason': 'AMBIGUOUS_MATERIAL',
            'corrected_contours': len(closed), 'deviation_bound_mm': record['ambiguous_extent_mm'],
            'united_area_mm2': result['interpretation_areas_mm2']['positive'],
            'rings': rings}


class OverlapUnitingNormalizer(gp.RobustSectionNormalizer):
    """The robust section rules; a section they reject only as AMBIGUOUS_MATERIAL is united if
    ``unite_small_overlaps`` accepts it. Usable as ``section_normalization`` of the planar
    slicer. ``corrections`` without the option behaves exactly like the parent."""

    def __init__(self, corrections, policy=None):
        super().__init__(policy)
        self.corrections = corrections
        self.unions = []                     # one record per attempt, refused ones too
        self.last_rings = None

    def _arrange(self, exc, oriented, unoriented, tolerance, layer, slice_z, preserve_order,
                 point_event_count):
        try:
            return super()._arrange(exc, oriented, unoriented, tolerance, layer, slice_z,
                                    preserve_order, point_event_count)
        except ContourTopologyError as rejected:
            if not self.corrections.unite_small_overlaps or not any(
                    d['code'] == 'ARRANGEMENT_' + ga.AMBIGUOUS_MATERIAL
                    for d in rejected.diagnostics):
                raise
            union = unite_small_overlaps(
                oriented, tolerance, self.corrections, unoriented=unoriented,
                max_edges=self.robust_policy.max_arrangement_edges,
                max_contacts=self.robust_policy.max_arrangement_contacts)
            rings = union.pop('rings', None)
            self.unions.append({**union, 'layer': layer,
                                'slice_z_mm': None if slice_z is None else float(slice_z),
                                'original_codes': sorted({d['code']
                                                          for d in rejected.diagnostics})})
            if rings is None:
                raise
            self.last_rings = rings
            pieces = [(r[i], r[(i + 1) % len(r)]) for r in rings for i in range(len(r))]
            return connect_segments(pieces, tolerance, layer=layer, slice_z=slice_z,
                                    preserve_order=preserve_order)

    def to_json(self):
        out = super().to_json()
        if self.corrections.unite_small_overlaps:
            bound = max((u['deviation_bound_mm'] for u in self.unions
                         if u['status'] == ACCEPTED), default=0.0)
            out['small_overlap_union'] = {'limits': self.corrections.to_json(),
                                          'records': list(self.unions)}
            out['max_accepted_deviation_mm'] = max(out['max_accepted_deviation_mm'], bound)
        return out


def section_contours(plane, rings):
    """``rps`` contours of closed rings given in plane coordinates."""
    origin, axes = np.asarray(plane.origin), np.stack((plane.u, plane.v))
    contours = []
    for ring in map(np.asarray, rings):
        points = origin + ring @ axes
        length = np.linalg.norm(np.roll(points, -1, axis=0) - points, axis=1).sum()
        contours.append(rps.Contour(points, ring, True, float(length), rps._shoelace(ring)))
    rps._set_nesting_depths(contours)
    return contours


def unite_reference_section(mesh_data, result, corrections, policy=None):
    """``(SliceResult or None, record)`` of one ``rps.SliceResult`` that the robust rules reject:
    the section with its united contours. The record is None if the rejection has another
    cause."""
    from . import geometry_integration as gi
    normalizer = OverlapUnitingNormalizer(corrections, policy)
    verdict = gi.reference_plane_validity(gi.ROBUST, mesh_data, result, normalizer=normalizer)
    if not normalizer.unions:
        return None, None
    record = {**normalizer.unions[-1], 'original_status': result.status,
              'original_area_mm2': None}
    record.pop('layer')
    if record['status'] != ACCEPTED:
        return None, record
    if verdict['verdict'] != gi.VALID:
        return None, {**record, 'status': REFUSED, 'reason': 'REVALIDATION_FAILED',
                      'codes': verdict['codes']}
    closed = [c for c in result.contours if c.closed]
    if len(closed) != record['corrected_contours'] or result.open_chains:
        return None, {**record, 'status': REFUSED, 'reason': 'CONTOUR_COUNT_DIFFERS'}
    contours = section_contours(result.plane, normalizer.last_rings)
    if Counter(c.nesting_depth for c in contours) != Counter(c.nesting_depth for c in closed):
        return None, {**record, 'status': REFUSED, 'reason': 'CONTOUR_NESTING_CHANGES'}
    united = replace(result, contours=contours)
    record.update(original_area_mm2=_net_area(result), corrected_area_mm2=_net_area(united))
    return united, record


# ------------------------------------------------------------------ 2. faces in the plane
def _slab(planned, below, step, pivot):
    """The layer between two planned planes as a ``TrialLayer`` of the layer trials; ``below``
    None: the first layer, ``step`` thick."""
    from . import adaptive_layers as al

    def plane(p):
        n = np.asarray(p.normal) / p.normal[2]
        return al.Plane(p.z_level_mm + float(n[:2] @ pivot), -float(n[0]), -float(n[1]))
    upper = plane(planned)
    lower = plane(below) if below is not None else al.Plane(
        upper.height - step / planned.normal[2], upper.gx, upper.gy)
    return al.TrialLayer(0, lower, upper, tuple(float(x) for x in pivot))


def layer_bounds(planned, below, step):
    """``bounds`` of a layer whose planned plane is its top: see ``resample_layer``."""
    return _slab(planned, below, step, np.asarray(planned.origin[:2])), 0.0


def _same_contours(one, other):
    """Do the closed contours of two sections over each other correspond one to one, with the
    same nesting? Returns the reason if not."""
    from . import reference_layer_sequence as rls
    a, b = ([c for c in r.contours if c.closed] for r in (one, other))
    if Counter(c.nesting_depth for c in a) != Counter(c.nesting_depth for c in b):
        return 'CONTOUR_COUNT_CHANGES'
    boxes = [[(c.points_2d.min(axis=0), c.points_2d.max(axis=0)) for c in cs] for cs in (a, b)]
    taken = Counter()
    for i, c in enumerate(a):
        low, high = boxes[0][i]
        over = [j for j, d in enumerate(b) if d.nesting_depth == c.nesting_depth
                and (low <= boxes[1][j][1]).all() and (boxes[1][j][0] <= high).all()
                and rls._polygons_overlap(c.points_2d, d.points_2d)]
        if len(over) != 1:
            return 'CONTOURS_DO_NOT_MATCH'
        taken[over[0]] += 1
    return None if all(n == 1 for n in taken.values()) else 'CONTOURS_DO_NOT_MATCH'


def _net_area(result):
    return float(sum(abs(c.area_mm2) * (1 if c.nesting_depth % 2 == 0 else -1)
                     for c in result.contours if c.closed))


def resample_layer(mesh_data, result, below, step, corrections, max_tilt_deg, policy=None, *,
                   bounds=None):
    """``(SliceResult or None, record)`` for a degenerate planned section ``result``; ``below``:
    the planned plane under the layer, None for the first one. ``bounds`` instead of both
    (ADAPT-01.5): ``(TrialLayer, share of its thickness at which the planned plane lies)``; the
    cut then only moves down, to the side whose material the planned plane stands for (as in
    ``contour_graph``: the section just below it)."""
    from . import geometry_integration as gi
    planned = result.plane
    record = {'contract': CONTRACT, 'correction': COPLANAR_RESAMPLING, 'status': REFUSED,
              'reason': None, 'original_status': result.status,
              'original_warnings': list(result.warnings),
              'coplanar_faces': result.coplanar_faces, 'original_plane': planned.to_json(),
              'original_contour_count': result.contour_count,
              'original_area_mm2': _net_area(result), 'tried': [],
              'physical_status': PHYSICAL_STATUS}
    if result.open_chains or result.nonmanifold_edges:
        return None, {**record, 'reason': 'MESH_DEFECT_TOO'}
    pivot = np.asarray(planned.origin[:2])
    slab, planned_share = bounds or (_slab(planned, below, step, pivot), 0.0)
    record['layer_thickness_mm'] = slab.nominal_mm
    normal = np.asarray(planned.normal)
    tolerance = rps._REL_TOL * max(mesh_data.diagonal, 1.0)

    def cut(share):
        z = (slab.section_level(share) - float(normal[:2] @ pivot)) / normal[2]
        plane = (planned.moved(z, pivot) if hasattr(planned, 'moved') else
                 rps.ReferencePlane.make(planned.direction_index, planned.tilt_deg, z, pivot))
        return rps.slice_mesh(mesh_data, plane, max_tilt_deg=max_tilt_deg)

    regular = (rps.VISIBLE_SLICE, rps.MULTI_CONTOUR_SLICE)
    reference = cut(planned_share + REFERENCE_SHARE)
    if reference.status not in regular:
        return None, {**record, 'reason': 'NO_REFERENCE_BELOW_PLANE',
                      'reference_status': reference.status}
    for share in sampling_shares():
        if share <= planned_share:         # over the faces is another section
            continue
        candidate = cut(share)
        reason, union = None, None
        if candidate.status not in regular or not candidate.usable:
            reason = candidate.status
        else:
            heights = slab.lower.above(np.vstack([c.points for c in candidate.contours]))
            if float(heights.min()) <= tolerance:
                reason = 'OUTSIDE_LAYER'
            else:
                normalizer = OverlapUnitingNormalizer(corrections, policy)
                verdict = gi.reference_plane_validity(gi.ROBUST, mesh_data, candidate,
                                                      normalizer=normalizer)
                if verdict['verdict'] != gi.VALID:
                    reason = 'SECTION_' + str(verdict['reason'])
                else:
                    reason = _same_contours(reference, candidate)
                    union = normalizer.unions[-1] if normalizer.unions else None
        if reason is not None:
            record['tried'].append({'share': share, 'z_level_mm': candidate.plane.z_level_mm,
                                    'reason': reason})
            continue
        area, at_plane = _net_area(candidate), _net_area(reference)
        return candidate, {
            **record, 'status': ACCEPTED, 'reason': 'COPLANAR_FACES', 'share': share,
            'selected_plane': candidate.plane.to_json(), 'selected_status': candidate.status,
            'selected_contour_count': candidate.contour_count, 'selected_area_mm2': area,
            'plane_offset_mm': (share - planned_share) * slab.nominal_mm,
            'reference_area_mm2': at_plane, 'area_change_mm2': area - at_plane,
            'overlap_united': union is not None}
    return None, {**record, 'reason': 'NO_SHARE_ACCEPTED'}


def proven(layer):
    """Is the section of this layer a corrected one that was proven where it was made, from the
    mesh (ADAPT-01.4, GEOMETRY-REPAIR-03)?"""
    return any(layer.section_corrections.get(kind, {}).get('status') == ACCEPTED
               for kind in (CONTOUR_GRAPH_REBUILD, ORIENTATION_RETRY, LOCAL_CONTOUR_REPAIR))


def repair_counts(sequence) -> dict:
    """What was corrected in a finished sequence; only sections in use count, so a repeated or
    refused attempt or a cached result adds nothing (GEOMETRY-REPAIR-03.5).

    ``contour_repairs``: places of contours, each counted once per planned plane: overlaps that
    were united and defects that were cut out. The other steps say only which section they
    made, not how many places: ``rebuilt_sections`` and ``reoriented_sections`` are counted
    apart. ``neighbour_recoveries``: layers that needed nothing themselves and would be
    unresolved only because the section of a neighbour was degenerate."""
    places, kinds, repaired = set(), Counter(), set()
    for layer in sequence.layers:
        for kind, record in layer.section_corrections.items():
            if record['status'] != ACCEPTED:
                continue
            repaired.add(layer.index)
            kinds[kind] += 1
            plane = (layer.direction_id, layer.tilt_deg, layer.z_level_mm)
            if kind == SMALL_OVERLAP_UNION:
                places |= {(plane, kind, k) for k in range(record['ambiguous_regions'])}
            elif kind == LOCAL_CONTOUR_REPAIR:
                places |= {(plane, kind, d) for d in range(record['repairs'])}
    recovered = 0
    for layer in sequence.layers:
        if layer.index in repaired or layer.geometric_status != 'GEOMETRY_OK':
            continue
        beside = (sequence.layers[k] for k in (layer.index - 1, layer.index + 1)
                  if 0 <= k < len(sequence.layers))
        recovered += any(b.planned_slice_result is not None
                         and b.planned_slice_result.status == rps.DEGENERATE_SLICE
                         for b in beside)
    return {'contour_repairs': len(places), 'repaired_layers': len(repaired),
            'united_overlaps': sum(1 for p in places if p[1] == SMALL_OVERLAP_UNION),
            'local_repairs': sum(1 for p in places if p[1] == LOCAL_CONTOUR_REPAIR),
            'rebuilt_sections': kinds[CONTOUR_GRAPH_REBUILD],
            'reoriented_sections': kinds[ORIENTATION_RETRY],
            'plane_shifts': kinds[COPLANAR_RESAMPLING], 'neighbour_recoveries': recovered,
            'unresolved_layers': sum(1 for l in sequence.layers
                                     if l.geometric_status == 'UNRESOLVED')}


def summary(sequence) -> dict:
    """Counts and largest deviations of one sequence (for the runtime log)."""
    out = {'options': sequence.params.corrections.to_json(), 'counts': repair_counts(sequence)}
    for kind, deviation in ((SMALL_OVERLAP_UNION, 'deviation_bound_mm'),
                            (COPLANAR_RESAMPLING, 'plane_offset_mm'),
                            (CONTOUR_GRAPH_REBUILD, 'deviation_mm'),
                            (ORIENTATION_RETRY, 'deviation_mm'),
                            (LOCAL_CONTOUR_REPAIR, 'displacement_mm')):
        records = [(l.index, l.section_corrections[kind]) for l in sequence.layers
                   if kind in l.section_corrections]
        if not records:
            continue
        good = [(i, r) for i, r in records if r['status'] == ACCEPTED]
        out[kind] = {'accepted': len(good), 'refused': len(records) - len(good),
                     'accepted_layers': [i for i, _ in good],
                     'refusal_reasons': dict(sorted(Counter(
                         r['reason'] for _, r in records if r['status'] != ACCEPTED).items())),
                     'max_' + deviation: max((r[deviation] for _, r in good), default=0.0)}
        if kind == SMALL_OVERLAP_UNION:
            out[kind]['max_ambiguous_area_mm2'] = max(
                (r['ambiguous_area_mm2'] for _, r in good), default=0.0)
        elif kind == LOCAL_CONTOUR_REPAIR:
            out[kind]['repairs'] = sum(r['repairs'] for _, r in good)
            out[kind]['max_changed_area_mm2'] = max(
                (r['changed_area_mm2'] for _, r in good), default=0.0)
    return out


def records(sequence) -> list:
    """Every correction that was tried, refused ones too, with its layer (for the runtime log)."""
    return [{'layer': l.index + 1, 'layer_id': l.layer_id, 'planned_z_mm': l.z_level_mm, **record}
            for l in sequence.layers for record in l.section_corrections.values()]
