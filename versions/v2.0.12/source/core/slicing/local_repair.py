"""GEOMETRY-REPAIR-03.3 / 03.4 - folds of a contour that are a few micrometres wide.

The last automatic step for a section whose material is ambiguous after ADAPT-01.1 / 01.2 / 01.4.
Typical origin (Eiffel tower): rounded vertices of an STL leave a wall that, seen along the wall,
runs forward, a little back and forward again, its passes less than a micrometre apart. The
passes cross, and the strip between them is covered -1 or 2 times.

LOCAL_CONTOUR_REPAIR_V1
    1. The closed curves of the section are followed over the edges of the mesh, so every cut
       knows its curve and its face. ``geometry_arrangement.analyse`` (unchanged, exact) gives
       the winding number of every region. A region with another number than 0 or 1 is disputed;
       disputed regions that share a point are one defect.
    2. Material. Where the number is positive the surface encloses the region, where it is zero
       or negative it does not. That is the orientation of the mesh, and is used only where
       ``mesh_orientation`` has proven the side of the material of every face involved. No other
       reading may be possible: with disputed regions read the other way, as another fill rule
       would, material has to meet in single points (``_other_reading_possible``).
    3. Cut out. The parts of the curves that separate two regions of the same material are the
       internal edges of the defect; they are taken out, all others are true boundaries and stay
       as they are, bit for bit. What is left must join by itself at the crossing points.
    4. The surface has as many closed curves at the plane as the mesh says, so every curve gives
       exactly one contour of the same sense: none appears or vanishes, and curves that would
       merge (islands, the wall beside a hole), a defect between two bodies, and a defect with a
       contour inside it are refused. A fold can also cut a splinter off its curve; it is no
       contour of its own but belongs to the defect, and its area and its distance count for the
       limits. So a thin bridge or a slit that the defect would cut or seal is refused, unless
       all of what is beyond it is within the limits.
    5. Limits, inclusive: the boundary moves at most ``max_repair_displacement_mm``; the disputed
       area and the changed area of the section are at most ``max_repair_area_mm2`` each, summed
       without signs. Length is no reason by itself.
    6. The new set of cuts passes the unchanged ``contour_graph._attempt``: every region 0 or 1,
       no point contact, the ordinary contour check, the area.

Displacement: every part of the new boundary is a part of the old one (``kept`` direction: 0).
For the other direction each removed piece is compared, as a whole and not at its ends only, with
the new boundary of the same curve that leads away from the places where it was cut out, not
farther than the removed piece is long. The distance to one straight piece is convex, so on a
piece matched with one straight piece its maximum is at the ends; pieces are halved until the
bound is tight. The shifts of the contour tolerance are added.

Changed area: all readings of the disputed regions differ only there, so their area bounds the
change under each of them; the area swept by the shifts of the tolerance is added.

A refused section stays as it was. Physical status: NOT_QUALIFIED.
"""
from __future__ import annotations

import functools
import math
from collections import defaultdict

import numpy as np

from . import contour_graph as cg
from . import geometry_arrangement as ga
from . import geometry_normalization as gn
from . import interrupt
from . import mesh_orientation
from . import section_corrections as sc
from .planar_contours import _node_clusters

LOCAL_REPAIR = sc.LOCAL_CONTOUR_REPAIR
METHOD = 'DIRECTED_HAUSDORFF_UPPER_BOUND_PER_CURVE'
_TIGHT_MM = 1e-6                    # the bound is at most this above a real distance
MAX_LISTED = 200                    # defects in a record
MAX_TOGETHER = 8                    # regions of one defect: all their readings are tried


class _Refused(Exception):
    def __init__(self, reason, **evidence):
        super().__init__(reason)
        self.reason, self.evidence = reason, evidence


# ------------------------------------------------------------------ measures
def _to_segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    square = dx * dx + dy * dy
    t = 0.0 if square == 0.0 else min(1.0, max(0.0, ((p[0] - a[0]) * dx
                                                     + (p[1] - a[1]) * dy) / square))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def distance_bound(removed, kept):
    """Upper bound of the distance of any point of the segments ``removed`` from ``kept``."""
    if not kept:
        return math.inf
    worst = 0.0
    for p, q in removed:
        queue = [(p, q, 0)]
        while queue:
            a, b, depth = queue.pop()
            at_a = [_to_segment(a, *s) for s in kept]
            at_b = [_to_segment(b, *s) for s in kept]
            bound = min(map(max, at_a, at_b))            # convex: one straight piece for all
            if bound <= worst or bound <= max(min(at_a), min(at_b)) + _TIGHT_MM or depth >= 24:
                worst = max(worst, bound)
                continue
            middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            queue += [(a, middle, depth + 1), (middle, b, depth + 1)]
    return worst


def _hull_width(points):
    """Smallest distance of two parallel lines with the points between them."""
    hull, width = _hull(points), math.inf
    for a, b in zip(hull, hull[1:] + hull[:1]):
        length = math.dist(a, b)
        if length > 0.0:
            width = min(width, max(abs((b[0] - a[0]) * (p[1] - a[1])
                                       - (b[1] - a[1]) * (p[0] - a[0])) for p in hull) / length)
    return 0.0 if math.isinf(width) else width


def _hull(points):
    points = sorted(set(points))
    if len(points) < 3:
        return points

    def half(points):
        out = []
        for p in points:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) \
                    <= (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]):
                out.pop()
            out.append(p)
        return out[:-1]
    return half(points) + half(points[::-1])


# ------------------------------------------------------------------ the curves of a section
class _Cuts:
    """The cuts of a plane with their curves: closed ways over the edges of the mesh."""

    def __init__(self, mesh_data, plane, flipped):
        starts, ends, self.start_edge, self.end_edge, self.faces = cg.cut_graph(
            mesh_data, plane, flipped)
        self.cuts = [(tuple(a), tuple(b))
                     for a, b in zip((starts + 0.0).tolist(), (ends + 0.0).tolist())]
        after, twice = {}, set()
        for index, edge in enumerate(map(tuple, self.start_edge.tolist())):
            if edge in after:
                twice.add(edge)
            after[edge] = index
        leads_to = [after.get(edge) if edge not in twice else None
                    for edge in map(tuple, self.end_edge.tolist())]
        self.curve = [None] * len(self.cuts)           # None: not on a simple closed way
        self.order = {}
        seen = set()
        for start in range(len(self.cuts)):
            if start in seen:
                continue
            way, at = [], start
            while at is not None and at not in seen:
                seen.add(at)
                way.append(at)
                at = leads_to[at]
            if at == start:
                self.order[start] = way
                for index in way:
                    self.curve[index] = start


# ------------------------------------------------------------------ one resolution
def _pieces(cuts, tolerance, weld):
    """``(pieces, their cuts, shift, area swept, resolution)``: as in ``contour_graph._attempt``."""
    if not weld:
        kept = [(i, cut) for i, cut in enumerate(cuts) if cut[0] != cut[1]]
        return [c for _, c in kept], [i for i, _ in kept], 0.0, 0.0, tolerance * 1e-6
    points = sorted({p for cut in cuts for p in cut})
    node, ambiguous = _node_clusters(points, tolerance)
    if ambiguous:
        raise _Refused(ga.AMBIGUOUS_VERTEX)
    moved = {p: math.dist(p, node[p]) for p in points}
    swept = math.fsum((moved[a] + moved[b]) / 2 * max(math.dist(a, b), math.dist(node[a], node[b]))
                      for a, b in cuts if moved[a] or moved[b])
    shift = max(moved.values(), default=0.0)
    source = [i for i, (a, b) in enumerate(cuts) if node[a] != node[b]]
    chains = cg._node_chains([(node[cuts[i][0]], node[cuts[i][1]]) for i in source], tolerance)
    pieces, of = [], []
    for index, chain in zip(source, chains):
        if len(chain) > 2:
            off = max(_to_segment(p, chain[0], chain[-1]) for p in chain[1:-1])
            shift = max(shift, max(moved[cuts[index][0]], moved[cuts[index][1]]) + off)
            swept += off * math.dist(chain[0], chain[-1])
        pieces += zip(chain, chain[1:])
        of += [index] * (len(chain) - 1)
    return pieces, of, shift, swept, tolerance


def _defects(disputed, cycles):
    """Disputed regions that share a point, together."""
    at, group = defaultdict(list), {c: c for c in disputed}

    def root(c):
        while group[c] != c:
            c = group[c]
        return c
    for c in disputed:
        for h in cycles[c]:
            at[h[0]].append(c)
    for members in at.values():
        for c in members[1:]:
            a, b = root(members[0]), root(c)
            group[max(a, b)] = min(a, b)
    out = defaultdict(list)
    for c in disputed:
        out[root(c)].append(c)
    return [out[k] for k in sorted(out)]


def _other_reading_possible(cells, winding, material, cycles, cycle_of, around):
    """Could some of these regions be read the other way, alone or together, without material
    meeting at a point? Only the ways the three usual fill rules know: a region covered an odd
    number of times, three or more, is material for all of them."""
    cells = [c for c in cells if winding[c] < 3 or winding[c] % 2 == 0]
    sectors = {x: [cycle_of[x, y] for y in around[x]] for c in cells for x, _ in cycles[c]}
    for some in range(1, 2 ** len(cells)):
        turned = {c for k, c in enumerate(cells) if some >> k & 1}
        for x in {h[0] for c in turned for h in cycles[c]}:
            read = [material[s] != (s in turned) for s in sectors[x]]
            if sum(p != q for p, q in zip(read, read[1:] + read[:1])) > 2:
                break
        else:
            return True
    return False


def _repair(cuts, orientation, corrections, tolerance, weld, to_world):
    pieces, of, shift, swept, resolution = _pieces(cuts.cuts, tolerance, weld)
    regions = {}
    result = ga.analyse(pieces, resolution, regions=regions)
    if result['verdict'] != ga.AMBIGUOUS_MATERIAL:
        raise _Refused(result['verdict'])
    if result['ambiguous_rings']:
        raise _Refused('CONTOUR_INSIDE_DEFECT')
    points, winding = regions['points'], regions['winding']
    cycles, cycle_of, chains = regions['cycles'], regions['cycle_of'], regions['chains']
    disputed = sorted(c for c, w in winding.items() if w not in (0, 1))
    flat = [(float(x), float(y)) for x, y in points]
    material = {c: w >= 1 for c, w in winding.items()}

    # what the curves do at every edge of the arrangement
    runs = defaultdict(list)                       # (u, v), u < v -> [(piece, step, with it?)]
    for index, chain in chains.items():
        for step, (u, v) in enumerate(zip(chain, chain[1:])):
            runs[min(u, v), max(u, v)].append((index, step, u < v))
    changed, removed = {}, defaultdict(set)        # piece -> steps
    for h in {(min(h), max(h)) for c in disputed for h in cycles[c]}:
        left, right = cycle_of[h], cycle_of[h[1], h[0]]
        wanted = int(material[left]) - int(material[right])
        if winding[left] - winding[right] != wanted:
            changed[h] = wanted
    touched = {c: set() for c in disputed}         # region -> curves around it
    faces = {c: set() for c in disputed}
    for c in disputed:
        for h in cycles[c]:
            for index, _, _ in runs[min(h), max(h)]:
                touched[c].add(cuts.curve[of[index]])
                faces[c].add(int(cuts.faces[of[index]]))

    # 2. the side of the material, and whether the reading is the only one
    around, areas, described = defaultdict(list), {}, []
    for u, v in cycle_of:
        around[u].append(v)
    for x, targets in around.items():
        if len(targets) > 2:
            px, py = points[x]
            targets.sort(key=functools.cmp_to_key(lambda s, t: ga._ccw_compare(
                (points[s][0] - px, points[s][1] - py), (points[t][0] - px, points[t][1] - py))))
    defects = _defects(disputed, cycles)
    for number, cells in enumerate(defects):
        corners = [flat[h[0]] for c in cells for h in cycles[c]]
        outline = {c: [points[h[0]] for h in cycles[c]] for c in cells}
        for c in cells:
            areas[c] = sc._signed_area(outline[c])
        area = math.fsum(abs(float(areas[c])) for c in cells)
        half = math.fsum(math.dist(flat[h[0]], flat[h[1]]) for c in cells for h in cycles[c]) / 2
        middle = np.mean(corners, axis=0)
        rows = sorted(set().union(*(faces[c] for c in cells)))
        described.append({
            'defect': number, 'regions': len(cells),
            'winding': sorted(winding[c] for c in cells),
            'center_plane_mm': [float(x) for x in middle], 'center_mm': to_world(middle),
            'area_mm2': area, 'extent_mm': sc._extent(corners),
            'width_mm': {'mean': area / half if half else 0.0, 'method': 'area / half outline',
                         'at_most': _hull_width(corners), 'at_most_method': 'width of the hull'},
            'curves': len(set().union(*(touched[c] for c in cells))),
            'source_faces': len(rows), 'source_face_rows': rows[:12],
            'components': sorted({int(orientation.component[f]) for f in rows})})
    total = math.fsum(d['area_mm2'] for d in described)
    evidence = {'welded': weld, 'disputed_area_mm2': total, 'changed_area_mm2': total + swept,
                'defects': described[:MAX_LISTED], 'defect_count': len(described)}

    def refuse(reason, **more):
        raise _Refused(reason, **evidence, **more)
    if total > corrections.max_repair_area_mm2 \
            or total + swept > corrections.max_repair_area_mm2:
        refuse('AREA_ABOVE_LIMIT')
    if any(a <= 0 for a in areas.values()):
        refuse('CONTOUR_INSIDE_DEFECT')
    if any(None in touched[c] for c in disputed):
        refuse('CURVE_NOT_CLOSED')
    for cells, text in zip(defects, described):
        if len(text['components']) != 1:
            refuse('SEPARATE_BODIES', at=text['defect'])
        proven, why = orientation.material_side(text['components'][0])
        if not proven:
            refuse('MATERIAL_SIDE_NOT_PROVEN', at=text['defect'], side=why)
        if len(cells) > MAX_TOGETHER:
            refuse('DEFECT_TOO_COMPLEX', at=text['defect'])
        if _other_reading_possible(cells, winding, material, cycles, cycle_of, around):
            refuse('SECOND_READING', at=text['defect'])

    # 3. take out the internal edges
    for (u, v), wanted in changed.items():
        stay = []
        if wanted:
            stay = [r for r in runs[u, v] if r[2] == (wanted > 0)]
            if len({cuts.curve[of[index]] for index, _, _ in stay}) != 1:
                refuse('SHARED_BOUNDARY')
            # several passes of one curve at the same place: one boundary, any of them
        for index, step, _ in runs[u, v]:
            if not stay or (index, step) != stay[0][:2]:
                removed[index].add(step)
    by_cut = defaultdict(list)
    for index, source in enumerate(of):
        by_cut[source].append(index)
    altered = sorted({cuts.curve[of[index]] for index in removed})
    curves, gaps = _rejoin(cuts, altered, by_cut, chains, pieces, removed, flat, refuse)

    # 4. one curve from each, of the same sense
    of_origin = defaultdict(list)
    for curve in curves:
        if len(curve.origins) != 1:
            refuse('CURVES_MERGE')
        of_origin[min(curve.origins)].append(curve)
    if sorted(of_origin) != altered:
        refuse('CURVE_VANISHES')
    displacement, splinters, new_curves = 0.0, 0.0, []
    for origin in altered:
        before = [pieces[i] for k in cuts.order[origin] for i in by_cut[k]]
        whole, *rest = sorted(of_origin[origin], key=lambda c: -abs(c.area))
        if len(whole.segments) < 3 or (whole.area > 0) != (_area(before) > 0):
            refuse('CURVE_SENSE_CHANGES')
        splinters += math.fsum(abs(c.area) for c in rest)
        evidence['splinters'] = evidence.get('splinters', 0) + len(rest)
        displacement = max(displacement, _moved(whole, rest, gaps[origin]))
        new_curves.append(whole)
    if splinters:
        evidence['disputed_area_mm2'] = total = total + splinters
        evidence['changed_area_mm2'] = total + swept
        evidence['splinter_area_mm2'] = splinters
        if total + swept > corrections.max_repair_area_mm2:
            refuse('AREA_ABOVE_LIMIT')
    evidence['displacement_mm'] = displacement + shift
    evidence['displacement_method'] = METHOD
    if not displacement + shift <= corrections.max_repair_displacement_mm:
        refuse('DISPLACEMENT_ABOVE_LIMIT')

    # 6. everything again, by the existing checks
    others = [piece for index, piece in enumerate(pieces)
              if cuts.curve[of[index]] not in set(altered)]
    rings, checked = cg._attempt(others + [s for curve in new_curves for s in curve.segments],
                                 tolerance, weld)
    if rings is None:
        refuse('REPAIRED_NOT_VALID', check=checked)
    evidence['displacement_mm'] += checked['deviation_mm']
    if evidence['displacement_mm'] > corrections.max_repair_displacement_mm:
        refuse('DISPLACEMENT_ABOVE_LIMIT')
    evidence.update(contacts=checked['contacts'], area_mm2=checked['area_mm2'],
                    altered_curves=len(altered), curves=len(cuts.order),
                    material_side=[orientation.material_side(c)[1] for c in sorted(
                        {d['components'][0] for d in described})])
    return rings, evidence


def _area(segments):
    return math.fsum(a[0] * b[1] - a[1] * b[0] for a, b in segments) / 2


class _Curve:
    """A closed way that is left: its segments, the curves they come from, and at which segment
    it passes the points where something was cut out."""

    def __init__(self, arcs):
        self.origins, self.segments, self.joints = {a[0] for a in arcs}, [], {}
        for _, begin, _, segments in arcs:
            self.joints[begin] = len(self.segments)
            self.segments += segments
        self.area = _area(self.segments)


def _rejoin(cuts, altered, by_cut, chains, pieces, removed, flat, refuse):
    """``(curves, gaps)``: what is left of the altered curves, joined where exactly one part ends
    and one begins; the gaps of a curve are ``(first point, last point, removed segments)``."""
    arcs, gaps = [], defaultdict(list)             # arc: [origin, first point, last point, segs]
    for origin in altered:
        steps = []                                 # (from, to, segment, stays)
        for index in (i for k in cuts.order[origin] for i in by_cut[k]):
            a, b = pieces[index]
            chain, gone = chains[index], removed.get(index, ())
            if not gone:
                steps.append((chain[0], chain[-1], (a, b), True))
                continue
            at = [a, *(flat[p] for p in chain[1:-1]), b]
            for step, (u, v) in enumerate(zip(chain, chain[1:])):
                steps.append((u, v, (at[step], at[step + 1]), step not in gone))
        first = next((k for k, s in enumerate(steps) if s[3] and not steps[k - 1][3]), None)
        if first is None:
            refuse('CURVE_VANISHES')
        steps = steps[first:] + steps[:first]
        for k, (u, v, segment, stays) in enumerate(steps):
            parts = arcs if stays else gaps[origin]
            if k == 0 or stays != steps[k - 1][3]:
                parts.append([origin, u, v, []])
            parts[-1][2] = v
            parts[-1][3].append(segment)
    begins, ends = defaultdict(list), defaultdict(int)
    for number, arc in enumerate(arcs):
        begins[arc[1]].append(number)
        ends[arc[2]] += 1
    if any(len(b) != 1 or ends[p] != 1 for p, b in begins.items()) or set(ends) != set(begins):
        refuse('JUNCTION_NOT_UNIQUE')
    curves, seen = [], set()
    for start in range(len(arcs)):
        if start in seen:
            continue
        way, at = [], start
        while at not in seen:
            seen.add(at)
            way.append(arcs[at])
            at = begins[arcs[at][2]][0]
        curves.append(_Curve(way))
    return curves, gaps


def _moved(whole, splinters, gaps):
    """Bound of the distance of everything that was taken out of one curve (the gaps and the
    splinters that are not part of its contour any more) from the contour ``whole`` beside it."""
    lots = [({u, v}, list(segments)) for _, u, v, segments in gaps]
    lots += [(set(c.joints), list(c.segments)) for c in splinters]
    joined = []                                    # those that share a point, together
    for points, segments in lots:
        apart = []
        for other in joined:
            if other[0] & points:
                points, segments = points | other[0], segments + other[1]
            else:
                apart.append(other)
        joined = apart + [(points, segments)]
    worst = 0.0
    for points, segments in joined:
        reach = math.fsum(math.dist(a, b) for a, b in segments)
        beside = [s for p in points if p in whole.joints
                  for s in _beside(whole.segments, whole.joints[p], reach)]
        worst = max(worst, distance_bound(segments, beside))
    return worst


def _beside(curve, at, reach):
    """The part of the closed ``curve`` within ``reach`` of the start of its segment ``at``,
    measured along the curve, on both sides."""
    out = []
    for step in (1, -1):
        k, way = at if step > 0 else at - 1, 0.0
        for _ in range(len(curve)):
            a, b = curve[k % len(curve)] if step > 0 else curve[k % len(curve)][::-1]
            length = math.dist(a, b)
            if way + length >= reach:
                share = (reach - way) / length if length else 1.0
                out.append((a, (a[0] + share * (b[0] - a[0]), a[1] + share * (b[1] - a[1]))))
                break
            out.append((a, b))
            way, k = way + length, k + step
    return out


# ------------------------------------------------------------------ the section
def repair_section(mesh_data, result, corrections, *, flipped=None):
    """``(SliceResult or None, record)`` for a section that ``contour_graph`` could not prove."""
    record = {'contract': sc.CONTRACT, 'correction': LOCAL_REPAIR, 'status': sc.REFUSED,
              'reason': None, 'original_status': result.status,
              'original_contour_count': result.contour_count,
              'limits': {'max_repair_displacement_mm': corrections.max_repair_displacement_mm,
                         'max_repair_area_mm2': corrections.max_repair_area_mm2},
              'turned_faces': 0 if flipped is None else int(len(flipped)),
              'physical_status': sc.PHYSICAL_STATUS}
    if result.plane.tilt_deg > result.max_tilt_deg + 1e-9:
        return None, {**record, 'reason': 'TILT_ABOVE_PROFILE_MAX'}
    tolerance = gn.contour_tolerance(mesh_data.bounds)
    record['tolerance_mm'] = tolerance
    cuts, orientation = _Cuts(mesh_data, result.plane, flipped), mesh_orientation.of(mesh_data)
    origin, axes = np.asarray(result.plane.origin), np.stack((result.plane.u, result.plane.v))
    tried = []
    for weld in (True, False):                     # as ``contour_graph``: one question, two grids
        interrupt.check()
        try:
            rings, evidence = _repair(cuts, orientation, corrections, tolerance, weld,
                                      lambda xy: (origin + np.asarray(xy) @ axes).tolist())
        except _Refused as no:
            tried.append({'welded': weld, 'reason': no.reason, **no.evidence})
            if no.reason == ga.BUDGET_EXCEEDED:
                break
            continue
        if tried:
            evidence['welded_reason'] = tried[0]['reason']
        return cg.section_of(result, rings, len(cuts.cuts)), {
            **record, **evidence, 'status': sc.ACCEPTED, 'reason': ga.AMBIGUOUS_MATERIAL,
            'repairs': evidence['defect_count'], 'repaired_contour_count': len(rings)}
    best = max(tried, key=lambda t: len(t))
    return None, {**record, **best, 'reasons': [t['reason'] for t in tried]}
