"""ADAPT-01.4 - the contour graph of a layer section, built again from the mesh.

For a section that the normal slicing cannot close (DEGENERATE_SLICE) or that its checks reject,
after ADAPT-01.1 and ADAPT-01.2 could not correct it. Nothing is guessed: no gap is bridged, no
material is added, and no fill rule is chosen.

CONTOUR_GRAPH_REBUILD_V1
    1. Graph. Every triangle cut by the plane gives one cut between two of its edges, directed so
       that the material of the face is on the left. The direction comes from the order of the
       triangle's vertices and the sides they are on, not from a computed length or angle. A
       vertex on the plane counts as above it, so a face in the plane gives no cut and the section
       is the one just below the plane: the material of the layer. At an edge with more than two
       faces all cuts meet; which of them continues which is never decided here.
    2. Material. ``geometry_arrangement.analyse`` (unchanged, exact) gives the winding number of
       every region. Coincident walls in opposite directions cancel.
    3. Proof. Accepted only if every region is covered 0 times or once. Then the three usual fill
       rules (even-odd, non-zero, positive) agree everywhere, so there is one possible reading.
       An open chain, an overlap, an inverted region or contours that touch at a point are refused.
    4. The rings pass the unchanged ``connect_segments`` and the arrangement again, and their net
       area equals the signed area of the cuts.

    End points closer than the contour tolerance are one node, as everywhere in the planar
    slicer, and a cut that passes a node within the tolerance goes through it: two walls at the
    same place, divided into different triangles, differ by rounding only. If that fails, the
    cuts are tried with their exact coordinates. Vertices of a ring closer than the tolerance to
    the one before are left out (``deviation_mm`` covers all of it).

A refused layer stays as it was and the record says why. Physical status: NOT_QUALIFIED.
"""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from . import geometry_arrangement as ga
from . import geometry_normalization as gn
from . import interrupt
from . import reference_plane_slicing as rps
from . import section_corrections as sc
from .planar_contours import ContourTopologyError, _node_clusters, connect_segments

CONTOUR_GRAPH_REBUILD = sc.CONTOUR_GRAPH_REBUILD


def oriented_cuts(mesh_data, plane):
    """``(starts, ends)``: the cuts in plane coordinates, material on the left."""
    return cut_graph(mesh_data, plane)[:2]


def cut_graph(mesh_data, plane, flipped=None):
    """``(starts, ends, start edges, end edges, faces)`` of ``oriented_cuts`` (GEOMETRY-REPAIR-03):
    the mesh edge every end lies on, as a sorted vertex pair, and the row of the cut face. Cuts
    that share an edge of a closed surface follow each other. ``flipped``: rows of faces read in
    the opposite vertex order."""
    tolerance = rps._REL_TOL * max(mesh_data.diagonal, 1.0)
    d = plane.signed_distance(mesh_data.vertices)
    d = np.where(np.abs(d) <= tolerance, 0.0, d)
    above, faces = d >= 0.0, mesh_data.faces
    count = above[faces].sum(axis=1)
    source = np.flatnonzero((count == 1) | (count == 2))
    faces = faces[source]
    if not len(faces):
        none = np.zeros((0, 2), dtype=np.int64)
        return np.zeros((0, 2)), np.zeros((0, 2)), none, none, source
    if flipped is not None and len(flipped):
        turned = np.isin(source, flipped)
        faces[turned] = faces[turned][:, ::-1]
    side, rows = above[faces], np.arange(len(faces))
    # the vertex alone on its side, then the other two in the order of the face
    alone = np.where(side.sum(axis=1) == 1, side.argmax(axis=1), side.argmin(axis=1))
    a, b, c = (faces[rows, (alone + k) % 3] for k in range(3))
    uv = plane.to_plane_coords(mesh_data.vertices)

    def point(p, q):
        low, high = np.minimum(p, q), np.maximum(p, q)         # the same for every face
        share = d[low] / (d[low] - d[high])
        cut = uv[low] + share[:, None] * (uv[high] - uv[low])
        return np.where((d[high] == 0.0)[:, None], uv[high], cut)
    one, two = point(a, b), point(a, c)
    first = above[a][:, None]
    to_b, to_c = (np.stack([np.minimum(a, q), np.maximum(a, q)], axis=1) for q in (b, c))
    return (np.where(first, one, two), np.where(first, two, one),
            np.where(first, to_b, to_c), np.where(first, to_c, to_b), source)


def _thin(ring, tolerance):
    """The ring without vertices within ``tolerance`` of the kept one before."""
    kept = [ring[0]]
    for p in ring[1:]:
        if math.dist(p, kept[-1]) > tolerance:
            kept.append(p)
    while len(kept) > 1 and math.dist(kept[0], kept[-1]) <= tolerance:
        kept.pop()
    return kept


def _through_nodes(cuts, tolerance):
    """The cuts, divided at every node within ``tolerance`` of them."""
    return [piece for chain in _node_chains(cuts, tolerance) for piece in zip(chain, chain[1:])]


def _node_chains(cuts, tolerance):
    """For every cut the nodes it goes through, its ends included."""
    nodes = np.array(sorted({p for cut in cuts for p in cut}))         # by x
    out = []
    for a, b in cuts:
        interrupt.check()
        first = np.searchsorted(nodes[:, 0], min(a[0], b[0]) - tolerance, 'left')
        last = np.searchsorted(nodes[:, 0], max(a[0], b[0]) + tolerance, 'right')
        near = nodes[first:last]
        near = near[(near[:, 1] >= min(a[1], b[1]) - tolerance)
                    & (near[:, 1] <= max(a[1], b[1]) + tolerance)]
        if len(near) > 2:
            along = np.subtract(b, a)
            length = float(np.hypot(*along))
            at = (near - a) @ along / length
            off = np.abs((near[:, 0] - a[0]) * along[1] - (near[:, 1] - a[1]) * along[0]) / length
            inner = (off <= tolerance) & (at > tolerance) & (at < length - tolerance)
            if inner.any():
                out.append([a, *map(tuple, near[inner][np.argsort(at[inner])].tolist()), b])
                continue
        out.append([a, b])
    return out


def _pieces(rings):
    return [(r[i], r[(i + 1) % len(r)]) for r in rings for i in range(len(r))]


def _attempt(cuts, tolerance, weld):
    """``(rings or None, evidence)`` with the end points welded or as they are."""
    deviation, resolution = 0.0, tolerance
    if weld:
        points = sorted({p for cut in cuts for p in cut})
        node, ambiguous = _node_clusters(points, tolerance)
        if ambiguous:
            return None, {'welded': True, 'reason': ga.AMBIGUOUS_VERTEX}
        deviation = max((math.dist(p, node[p]) for p in points), default=0.0)
        cuts = [(node[a], node[b]) for a, b in cuts if node[a] != node[b]]
        joined = _through_nodes(cuts, tolerance)
        if len(joined) > len(cuts):
            deviation, cuts = deviation + tolerance, joined
    else:
        resolution = tolerance * 1e-6
        cuts = [(a, b) for a, b in cuts if a != b]
    result = ga.analyse(cuts, resolution)
    verdict = result['verdict']
    evidence = {'welded': weld, 'reason': verdict,
                'contacts': {k: v for k, v in result.get('contacts', {}).items() if v}}
    for key in ('winding_histogram', 'interpretation_areas_mm2', 'unbalanced_nodes'):
        if key in result:
            evidence[key] = result[key]
    if verdict not in ga.ACCEPTING:
        return None, evidence
    evidence['cancelled_wall_mm'] = result['arrangement']['cancelled_length_mm']
    rings = [_thin(r, tolerance) for r in result['rings']]
    if not rings:
        return None, {**evidence, 'reason': 'NO_MATERIAL'}
    # the rings must stand on their own, at the tolerance of every other section
    if any(len(r) < 3 for r in rings):
        return None, {**evidence, 'reason': 'CONTOUR_BELOW_TOLERANCE'}
    try:
        closed = connect_segments(_pieces(rings), tolerance, preserve_order=False)
    except ContourTopologyError as exc:
        return None, {**evidence, 'reason': 'REBUILT_NOT_VALID',
                      'codes': sorted({f['code'] for f in exc.diagnostics})}
    again = ga.analyse(_pieces(rings), tolerance)
    if again['verdict'] != ga.CONSISTENT or len(closed) != len(rings):
        return None, {**evidence, 'reason': 'REBUILT_NOT_VALID', 'verdict': again['verdict']}
    wanted = math.fsum(a[0] * b[1] - a[1] * b[0] for a, b in cuts) / 2
    area = math.fsum(sc._signed_area(r) for r in rings)
    length = math.fsum(math.dist(a, b) for a, b in cuts)
    if abs(area - wanted) > 3 * tolerance * length + 1e-9:
        return None, {**evidence, 'reason': 'AREA_DIFFERS', 'area_mm2': area,
                      'cut_area_mm2': wanted}
    return rings, {**evidence, 'area_mm2': area, 'area_error_mm2': area - wanted,
                   'deviation_mm': deviation + tolerance}


def section_of(result, rings, segments):
    """The regular section with these proven rings on the plane of ``result``."""
    contours = sc.section_contours(result.plane, rings)
    return replace(
        result, contours=contours, usable=True, warnings=[], coplanar_faces=0, open_chains=0,
        nonmanifold_edges=0, segment_count=segments,
        status=rps.MULTI_CONTOUR_SLICE if len(contours) > 1 else rps.VISIBLE_SLICE)


def rebuild_section(mesh_data, result, flipped=None):
    """``(SliceResult or None, record)``: the section of ``result.plane`` from a new graph."""
    record = {'contract': sc.CONTRACT, 'correction': CONTOUR_GRAPH_REBUILD, 'status': sc.REFUSED,
              'reason': None, 'original_status': result.status,
              'original_warnings': list(result.warnings),
              'original_contour_count': result.contour_count,
              'physical_status': sc.PHYSICAL_STATUS}
    if result.plane.tilt_deg > result.max_tilt_deg + 1e-9:
        return None, {**record, 'reason': 'TILT_ABOVE_PROFILE_MAX'}
    tolerance = gn.contour_tolerance(mesh_data.bounds)
    starts, ends = cut_graph(mesh_data, result.plane, flipped)[:2]
    cuts = [(tuple(a), tuple(b)) for a, b in zip((starts + 0.0).tolist(), (ends + 0.0).tolist())]
    record.update(cuts=len(cuts), tolerance_mm=tolerance)
    if not cuts:
        return None, {**record, 'reason': 'NO_CUTS'}
    rings, evidence = _attempt(cuts, tolerance, True)
    if rings is None and evidence['reason'] != ga.BUDGET_EXCEEDED:
        rings, exact = _attempt(cuts, tolerance, False)
        if rings is not None:
            evidence = {**exact, 'welded_reason': evidence['reason']}
    record.update(evidence)
    if rings is None:
        return None, record
    section = section_of(result, rings, len(cuts))
    return section, {**record, 'status': sc.ACCEPTED, 'rebuilt_contour_count': len(rings),
                     'reason': 'DEGENERATE_SECTION' if result.status == rps.DEGENERATE_SLICE
                     else 'REJECTED_SECTION'}
