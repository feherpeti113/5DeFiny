"""Exact planar arrangement of oriented section segments (GEOMETRY-REPAIR-02, opt-in).

Nothing here runs unless a caller asks for it. The kernel classifies a planar section whose
segments carry the orientation of the mesh faces they were cut from (material on the LEFT,
the convention of an outward-oriented closed mesh: outer rings counterclockwise, holes
clockwise) and decides whether the material region is unambiguous.

Winding number and the three fill interpretations
-------------------------------------------------
For a point p not on the section, w(p) is the winding number of the oriented 1-cycle formed
by the segments. Three classical rules turn w into material:

* even-odd   material iff w is odd,
* non-zero   material iff w != 0,
* positive   material iff w > 0 (the orientation of the mesh faces).

They agree everywhere iff w(p) is 0 or 1 for every region (``CONSENSUS``). A region with
w >= 2 (multiply covered: overlapping shells, a curl into the material) or w <= -1 (inverted:
a hole crossing the outer boundary, a reversed shell) is AMBIGUOUS: at least two of the
rules assign different material. Comparing even-odd with non-zero alone is not enough: for
w = -1 both call the region material, but the mesh orientation says it is void.

Consequence (recorded in the report): around a transversal crossing of two oriented curves
the four sectors carry w, w + a, w + b, w + a + b with a, b = +-1; they always contain an
even non-zero value or a negative one. A section with a proper crossing is therefore never
accepted; it is classified and rejected. What the arrangement can reconstruct is contact
without crossing: oppositely oriented, collinear shared boundary pieces (touching shells,
a hole touching the outer wall along a segment) cancel; the remaining boundary is accepted if
every region is 0/1 and no boundary vertex is a pinch (two material regions meeting in one
point: TOUCHING_AT_POINT, ambiguous, rejected).

Exactness
---------
Node identity is the single-linkage tolerance weld of ``planar_contours`` (same clusters as
``connect_segments``). Every predicate on the welded nodes is exact: float coordinates are
converted to ``Fraction``; intersection points are exact rationals; winding numbers are
exact ray-crossing counts (half-open rule); face cycles come from an exact angular order.
Output coordinates are rounded to float64 once; the rounding distance is recorded.

The final rings are never trusted on their own: callers validate them with the unchanged
``planar_contours.connect_segments``.
"""

import copy
import functools
import math
import threading
from collections import Counter, defaultdict
from fractions import Fraction

import numpy as np

from . import interrupt
from .planar_contours import _node_clusters, _turn

VERSION = 'SECTION_ARRANGEMENT_V1'
CONTRACT = 'SECTION_ARRANGEMENT_RECORD_V1'
AUDIT_CONTRACT = 'WINDING_CONSENSUS_AUDIT_RECORD_V1'

PROPER_CROSSING = 'PROPER_CROSSING'
T_CONTACT = 'T_CONTACT'
COLLINEAR_OVERLAP = 'COLLINEAR_OVERLAP'
DUPLICATE_SAME_DIRECTION = 'DUPLICATE_SAME_DIRECTION'
DUPLICATE_OPPOSITE_DIRECTION = 'DUPLICATE_OPPOSITE_DIRECTION'
BRANCH_NODE = 'BRANCH_NODE'
CONTACT_CLASSES = (PROPER_CROSSING, T_CONTACT, COLLINEAR_OVERLAP, DUPLICATE_SAME_DIRECTION,
                   DUPLICATE_OPPOSITE_DIRECTION, BRANCH_NODE)

VOID, MATERIAL = 'CONSISTENT_VOID', 'CONSISTENT_MATERIAL'
MULTIPLY_COVERED, INVERTED = 'MULTIPLY_COVERED', 'INVERTED'

CONSISTENT = 'CONSISTENT'                  # no contact; every region 0/1
RECONSTRUCTED = 'RECONSTRUCTED'            # contacts resolved; every region 0/1; no pinch
AMBIGUOUS_MATERIAL = 'AMBIGUOUS_MATERIAL'
TOUCHING_AT_POINT = 'TOUCHING_AT_POINT'
OPEN_ORIENTED_CHAIN = 'OPEN_ORIENTED_CHAIN'
AMBIGUOUS_VERTEX = 'AMBIGUOUS_VERTEX'
UNORIENTED_SEGMENT = 'UNORIENTED_SEGMENT'
ZERO_LENGTH_SEGMENT = 'ZERO_LENGTH_SEGMENT'
INVALID_INPUT = 'INVALID_INPUT'
BUDGET_EXCEEDED = 'BUDGET_EXCEEDED'
ARRANGEMENT_INCONSISTENT = 'ARRANGEMENT_INCONSISTENT'
ACCEPTING = (CONSISTENT, RECONSTRUCTED)
VERDICTS = (CONSISTENT, RECONSTRUCTED, AMBIGUOUS_MATERIAL, TOUCHING_AT_POINT,
            OPEN_ORIENTED_CHAIN, AMBIGUOUS_VERTEX, UNORIENTED_SEGMENT, ZERO_LENGTH_SEGMENT,
            INVALID_INPUT, BUDGET_EXCEEDED, ARRANGEMENT_INCONSISTENT)

DEFAULT_MAX_EDGES = 50_000
DEFAULT_MAX_CONTACTS = 10_000
_WITNESSES = 8

INDICATORS = {
    'even_odd': lambda w: w % 2 == 1,
    'nonzero': lambda w: w != 0,
    'positive': lambda w: w > 0,
    'even_odd_ne_nonzero': lambda w: (w % 2 == 1) != (w != 0),
    'nonzero_ne_positive': lambda w: (w != 0) != (w > 0),
    'ambiguous': lambda w: w not in (0, 1),
}


def region_class(w):
    if w == 0:
        return VOID
    if w == 1:
        return MATERIAL
    return MULTIPLY_COVERED if w > 1 else INVERTED


def interpretations(w):
    """Material under the three rules for a region of winding number w."""
    return {'even_odd': w % 2 == 1, 'nonzero': w != 0, 'positive': w > 0}


def _key(point):
    return tuple(float(c) or 0.0 for c in point)


def _finite(point):
    return len(point) == 2 and all(math.isfinite(c) for c in point)


# ------------------------------------------------------------------ orientation of a section
def orient_section_segments(triangles, segment_faces, segments):
    """Orient every cut so that the material of its (outward-oriented) face lies on the left.

    A cut of triangle t lies in t's plane, so its direction d is parallel to z x n (n the face
    normal of the vertex order); the sign of d . (-n_y, n_x) decides. The float value decides
    when it is clearly non-zero; otherwise the sign is computed exactly from the triangle and
    cut coordinates. Returns ``(oriented, unoriented_count)``; an exactly zero sign (no
    horizontal face normal component) leaves the cut unoriented (counted, kept as given).
    """
    if not len(segments):
        return [], 0
    tri = np.asarray(triangles, dtype=float)[np.asarray(segment_faces, dtype=np.int64)]
    seg = np.asarray(segments, dtype=float).reshape(-1, 2, 2)
    with np.errstate(over='ignore', invalid='ignore'):
        normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        direction = seg[:, 1] - seg[:, 0]
        sign_value = -direction[:, 0] * normal[:, 1] + direction[:, 1] * normal[:, 0]
        scale = (np.abs(direction).sum(axis=1) * np.abs(normal[:, :2]).sum(axis=1))
    oriented, unoriented = [], 0
    for index, ((a, b), value) in enumerate(zip(segments, sign_value.tolist())):
        if not (math.isfinite(value) and abs(value) > 1e-9 * float(scale[index])):
            t = [[Fraction(float(c)) for c in vertex] for vertex in tri[index].tolist()]
            e1 = [t[1][k] - t[0][k] for k in range(3)]
            e2 = [t[2][k] - t[0][k] for k in range(3)]
            nx = e1[1] * e2[2] - e1[2] * e2[1]
            ny = e1[2] * e2[0] - e1[0] * e2[2]
            dx = Fraction(float(b[0])) - Fraction(float(a[0]))
            dy = Fraction(float(b[1])) - Fraction(float(a[1]))
            exact = -dx * ny + dy * nx
            value = (exact > 0) - (exact < 0)
        if value > 0:
            oriented.append((tuple(a), tuple(b)))
        elif value < 0:
            oriented.append((tuple(b), tuple(a)))
        else:
            unoriented += 1
            oriented.append((tuple(a), tuple(b)))
    return oriented, unoriented


# ------------------------------------------------------------------ winding audit of valid rings
def ring_orientation_audit(rings, oriented_segments, tolerance):
    """Winding consensus of a VALID section (disjoint rings from ``connect_segments`` with
    ``preserve_order=False``: outer rings CCW, holes CW, i.e. the even-odd convention).

    Every oriented segment is mapped to the ring vertices within ``tolerance`` of its ends
    (the weld node is unique: distinct weld nodes are farther apart than the tolerance) and
    must run ALONG its ring. For disjoint nested rings this is exactly the condition that
    every region has winding 0 or 1 (even-odd = non-zero = positive): a ring traversed
    against its even-odd orientation adds +-2 to the region inside it.
    """
    tolerance = float(tolerance)
    clean = []
    for ring in rings:
        pts = [_key(p) for p in ring]
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        clean.append(pts)
    where, cells = {}, defaultdict(list)
    tn, td = tolerance.as_integer_ratio()

    def cell(value):
        n, d = float(value).as_integer_ratio()
        return n * td // (d * tn)

    for r, pts in enumerate(clean):
        for i, p in enumerate(pts):
            where[p] = (r, i)
            cells[cell(p[0]), cell(p[1])].append(p)

    def lookup(point):
        point = _key(point)
        if point in where:
            return where[point]
        if not _finite(point):
            return None
        cx, cy = cell(point[0]), cell(point[1])
        best = None
        for ox in (-1, 0, 1):
            for oy in (-1, 0, 1):
                for q in cells.get((cx + ox, cy + oy), ()):
                    if math.dist(point, q) <= tolerance and (best is None or q < best):
                        best = q
        return None if best is None else where[best]

    along, against = Counter(), Counter()
    unmatched, collapsed = 0, 0
    for a, b in oriented_segments:
        first, second = lookup(a), lookup(b)
        if first is None or second is None or first[0] != second[0]:
            unmatched += 1
            continue
        if first == second:
            collapsed += 1
            continue
        ring, n = first[0], len(clean[first[0]])
        if second[1] == (first[1] + 1) % n:
            along[ring] += 1
        elif first[1] == (second[1] + 1) % n:
            against[ring] += 1
        else:
            unmatched += 1
    inverted = [r for r in range(len(clean)) if against[r] and not along[r]]
    mixed = [r for r in range(len(clean)) if against[r] and along[r]]
    uncovered = [r for r in range(len(clean)) if not against[r] and not along[r]]
    areas = []
    for pts in clean:
        a = np.asarray(pts, dtype=float)
        areas.append(0.5 * math.fsum((a[:, 0] * np.roll(a[:, 1], -1)
                                      - a[:, 1] * np.roll(a[:, 0], -1)).tolist()))
    return {'contract': AUDIT_CONTRACT, 'version': VERSION, 'rings': len(clean),
            'segments': len(oriented_segments), 'along': sum(along.values()),
            'against': sum(against.values()), 'collapsed': collapsed, 'unmatched': unmatched,
            'inverted_rings': [{'ring': r, 'segments': against[r],
                                'even_odd_signed_area_mm2': areas[r]} for r in inverted],
            'mixed_rings': [{'ring': r, 'along': along[r], 'against': against[r]}
                            for r in mixed],
            'uncovered_rings': uncovered,
            'consistent': not (inverted or mixed or uncovered or unmatched)}


# ------------------------------------------------------------------ exact helpers
def _on_segment(p, a, b):
    return (min(a[0], b[0]) <= p[0] <= max(a[0], b[0])
            and min(a[1], b[1]) <= p[1] <= max(a[1], b[1]))


def _cross(u, v):
    return u[0] * v[1] - u[1] * v[0]


def _frac(p):
    return (Fraction(p[0]), Fraction(p[1]))


def _intersection(a, b, c, d):
    """Exact intersection point of two properly crossing segments (Fraction pairs)."""
    r = (b[0] - a[0], b[1] - a[1])
    s = (d[0] - c[0], d[1] - c[1])
    t = _cross((c[0] - a[0], c[1] - a[1]), s) / _cross(r, s)
    return (a[0] + t * r[0], a[1] + t * r[1])


def _classify_pair(nodes, e1, e2):
    (u1, v1), (u2, v2) = e1, e2
    shared = {u1, v1} & {u2, v2}
    if len(shared) == 2:
        return DUPLICATE_SAME_DIRECTION if (u1, v1) == (u2, v2) else DUPLICATE_OPPOSITE_DIRECTION
    a, b, c, d = nodes[u1], nodes[v1], nodes[u2], nodes[v2]
    o1, o2 = _turn(a, b, c), _turn(a, b, d)
    if o1 == 0 and o2 == 0:
        axis = 0 if a[0] != b[0] else 1
        lower = max(min(a[axis], b[axis]), min(c[axis], d[axis]))
        upper = min(max(a[axis], b[axis]), max(c[axis], d[axis]))
        return COLLINEAR_OVERLAP if lower < upper else None
    if shared:
        return None
    o3, o4 = _turn(c, d, a), _turn(c, d, b)
    if o1 * o2 < 0 and o3 * o4 < 0:
        return PROPER_CROSSING
    if (o1 == 0 and _on_segment(c, a, b)) or (o2 == 0 and _on_segment(d, a, b)) or \
            (o3 == 0 and _on_segment(a, c, d)) or (o4 == 0 and _on_segment(b, c, d)):
        return T_CONTACT
    return None


def _contacts(nodes, edges):
    """All contacting edge pairs (exact float bounding boxes, exact predicates)."""
    boxes = []
    for index, (u, v) in enumerate(edges):
        (x1, y1), (x2, y2) = nodes[u], nodes[v]
        boxes.append((min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2), index))
    boxes.sort()
    active, found = [], []
    for min_x, max_x, min_y, max_y, index in boxes:
        interrupt.check()
        active = [item for item in active if item[1] >= min_x]
        for _, _, other_min_y, other_max_y, other in active:
            if other_min_y > max_y or other_max_y < min_y:
                continue
            kind = _classify_pair(nodes, edges[other], edges[index])
            if kind is not None:
                found.append((min(other, index), max(other, index), kind))
        active.append((min_x, max_x, min_y, max_y, index))
    return sorted(found)


class _UnionFind:
    def __init__(self, n):
        self.parent = list(range(n))

    def find(self, i):
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


def _angle_key(vector):
    dx, dy = vector
    return 0 if (dy > 0 or (dy == 0 and dx > 0)) else 1


def _ccw_compare(u, v):
    hu, hv = _angle_key(u), _angle_key(v)
    if hu != hv:
        return hu - hv
    c = _cross(u, v)
    return -1 if c > 0 else (1 if c < 0 else 0)


# ------------------------------------------------------------------ ray casting
_EPS = 2.0 ** -53


def _outward(values):
    """Doubles certainly below and above the exact numbers that were rounded to ``values``."""
    return np.nextafter(values, -np.inf), np.nextafter(values, np.inf)


class _RayCaster:
    """Exact winding contributions of oriented edges for a horizontal +x ray (half-open).

    ADAPT-01.6: an edge is decided in double precision only where that is proven to give the sign
    of the exact value; all others are decided with fractions, as every edge was before. So the
    result is the exact integer either way."""

    def __init__(self, exact_edges, float_edges):
        # exact_edges: [((ax, ay), (bx, by), m)] Fractions; float_edges: (N, 2, 2) array, m = 1
        self.exact = exact_edges
        self.float = np.asarray(float_edges, dtype=float).reshape(-1, 2, 2)
        rounded = np.array([[(float(a[0]), float(a[1])), (float(b[0]), float(b[1]))]
                            for a, b, _ in exact_edges], dtype=float).reshape(-1, 2, 2)
        self._all = np.concatenate([rounded, self.float])        # exact ones first
        self._times = np.array([m for _, _, m in exact_edges] + [1] * len(self.float),
                               dtype=np.int64)
        self._frames = {}

    @staticmethod
    def _contribution(a, b, m, mx, my):
        if (a[1] > my) == (b[1] > my):
            return 0
        dy = b[1] - a[1]
        num = (a[0] - mx) * dy + (my - a[1]) * (b[0] - a[0])
        if num * dy > 0:
            return m if dy > 0 else -m
        return 0

    def _frame(self, rotate):
        """Coordinates and outward bounds of all edges, for the ray or the turned ray."""
        if rotate not in self._frames:
            p = self._all
            if rotate:
                p = np.stack([p[:, :, 1], -p[:, :, 0]], axis=2)
            (ax, ay), (bx, by) = p[:, 0].T, p[:, 1].T
            self._frames[rotate] = (ax, ay, bx, by, _outward(np.minimum(ay, by))[0],
                                    _outward(np.maximum(ay, by))[1],
                                    _outward(np.maximum(ax, bx))[1])
        return self._frames[rotate]

    def winding(self, mx, my, rotate, skip_exact=None, skip_float=None):
        ax, ay, bx, by, bottom, top, right = self._frame(rotate)
        x, y = float(mx), float(my)
        (left, _), (low, high) = _outward(x), _outward(y)
        near = (bottom <= high) & (top >= low) & (right >= left)        # others contribute 0
        if skip_exact is not None:
            near[skip_exact] = False
        if skip_float is not None:
            near[len(self.exact) + skip_float] = False
        near = np.flatnonzero(near)
        ax, ay, bx, by = ax[near], ay[near], bx[near], by[near]
        dx, dy = bx - ax, by - ay
        value = (ax - x) * dy + (y - ay) * dx
        # every operand is within one rounding of the exact one, then at most five roundings
        # follow: 32 units of the sum of the absolute terms are more than all of them
        error = 32 * _EPS * ((np.abs(ax) + abs(x)) * (np.abs(ay) + np.abs(by))
                             + (abs(y) + np.abs(ay)) * (np.abs(ax) + np.abs(bx))) + 1e-290
        ends = [np.where(_outward(v)[0] > high, 1, np.where(_outward(v)[1] < low, -1, 0))
                for v in (ay, by)]                                      # above / below / unknown
        known = (ends[0] != 0) & (ends[1] != 0)
        crosses = known & (ends[0] != ends[1])
        sure = crosses & (np.abs(value) > error)
        up = ends[1] > 0                                                # the sign of dy
        hit = sure & ((value > 0) == up)
        total = int((self._times[near] * hit * np.where(up, 1, -1)).sum())
        for index in near[~known | (crosses & ~sure)].tolist():
            if index < len(self.exact):
                a, b, m = self.exact[index]
            else:
                a, b = self.float[index - len(self.exact)].tolist()
                a, b, m = _frac(a), _frac(b), 1
            if rotate:
                a, b = (a[1], -a[0]), (b[1], -b[0])
            total += self._contribution(a, b, m, mx, my)
        return total


def _left_winding(caster, a, b, m, skip_exact=None, skip_float=None):
    """Winding number just left of the oriented edge a -> b (multiplicity m)."""
    rotate = a[1] == b[1]
    if rotate:
        a, b = (a[1], -a[0]), (b[1], -b[0])
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    rest = caster.winding(mx, my, rotate, skip_exact, skip_float)
    return rest + m if b[1] > a[1] else rest


def _shoelace_exact(points):
    return sum(_cross(p, q) for p, q in zip(points, points[1:] + points[:1])) / 2


# ------------------------------------------------------------------ analysis
_last = threading.local()


def analyse(oriented_segments, tolerance, *, max_edges=DEFAULT_MAX_EDGES,
            max_contacts=DEFAULT_MAX_CONTACTS, unoriented=0, regions=None):
    """``_analyse``, see there. The check of a section, the union and its check ask for the same
    ambiguous section three times in a row (ADAPT-01.6), so each thread keeps its last ambiguous
    result, one only; it is used again only for equal input. An interrupted or failed analysis
    is never kept."""
    given = ([(tuple(a), tuple(b)) for a, b in oriented_segments], float(tolerance),
             max_edges, max_contacts, int(unoriented))
    kept = getattr(_last, 'ambiguous', None)
    if kept is None or kept[0] != given:
        record, fill = _analyse(*given)
        if record['verdict'] != AMBIGUOUS_MATERIAL:
            return record
        _last.ambiguous = kept = given, record, fill
    _, record, fill = kept
    if regions is not None:
        fill(regions)
    return copy.deepcopy(record)


def _analyse(oriented_segments, tolerance, max_edges, max_contacts, unoriented):
    """Classify a section and, when unambiguous, reconstruct its material boundary.

    Returns a JSON-ready record with ``verdict`` (one of ``VERDICTS``) and, for an accepting
    verdict, ``rings``: closed float rings (no repeated end point), material on the left.
    ``regions`` (ADAPT-01.1): a dict that receives the exact arrangement of an
    AMBIGUOUS_MATERIAL section; it changes nothing in the result. Here: ``(record, fill)``,
    where ``fill(regions)`` does that (None for the other verdicts).
    """
    tolerance = float(tolerance)
    record = {'contract': CONTRACT, 'version': VERSION, 'tolerance_mm': tolerance,
              'segments': len(oriented_segments), 'unoriented_segments': int(unoriented)}
    if not math.isfinite(tolerance) or tolerance <= 0.0:
        raise ValueError('tolerance must be finite and positive')
    raw = []
    invalid = 0
    for a, b in oriented_segments:
        a, b = _key(a), _key(b)
        if not (_finite(a) and _finite(b)):
            invalid += 1
            continue
        raw.append((a, b))
    if invalid:
        return {**record, 'verdict': INVALID_INPUT, 'invalid_segments': invalid}, None
    if unoriented:
        return {**record, 'verdict': UNORIENTED_SEGMENT}, None
    points = sorted({p for pair in raw for p in pair})
    representative, ambiguous = _node_clusters(points, tolerance)
    if ambiguous:
        return {**record, 'verdict': AMBIGUOUS_VERTEX, 'ambiguous_points': len(ambiguous),
                'witness_xy': [list(p) for p in sorted(ambiguous)[:_WITNESSES]]}, None
    nodes = sorted(set(representative.values()))
    ids = {p: i for i, p in enumerate(nodes)}
    record['weld_deviation_mm'] = max((math.dist(p, representative[p]) for p in points),
                                      default=0.0)
    directed, collapsed = [], 0
    for a, b in raw:
        u, v = ids[representative[a]], ids[representative[b]]
        if u == v:
            collapsed += 1
        else:
            directed.append((u, v))
    record.update({'nodes': len(nodes), 'edges': len(directed), 'collapsed_segments': collapsed})
    if collapsed:                    # as connect_segments: a welded-away cut is ZERO_LENGTH_EDGE
        return {**record, 'verdict': ZERO_LENGTH_SEGMENT}, None
    if len(directed) > max_edges:
        return {**record, 'verdict': BUDGET_EXCEEDED, 'limit': 'max_edges',
                'max_edges': max_edges}, None
    flow = Counter()
    for u, v in directed:
        flow[u] += 1
        flow[v] -= 1
    unbalanced = sorted(n for n, f in flow.items() if f)
    if unbalanced:
        return {**record, 'verdict': OPEN_ORIENTED_CHAIN, 'unbalanced_nodes': len(unbalanced),
                'witness_xy': [list(nodes[n]) for n in unbalanced[:_WITNESSES]]}, None

    # components and contacts on the welded graph
    uf = _UnionFind(len(nodes))
    degree = Counter()
    for u, v in directed:
        uf.union(u, v)
        degree[u] += 1
        degree[v] += 1
    contacts = _contacts(nodes, directed)
    if len(contacts) > max_contacts:
        return {**record, 'verdict': BUDGET_EXCEEDED, 'limit': 'max_contacts',
                'max_contacts': max_contacts, 'contacts': len(contacts)}, None
    affected = set()
    by_class = defaultdict(list)
    for i, j, kind in contacts:
        affected.add(uf.find(directed[i][0]))
        affected.add(uf.find(directed[j][0]))
        by_class[kind].append((i, j))
    branch = sorted(n for n, d in degree.items() if d != 2)
    for n in branch:
        affected.add(uf.find(n))
        by_class[BRANCH_NODE].append((n,))
    record['contacts'] = {kind: len(by_class.get(kind, ())) for kind in CONTACT_CLASSES}
    record['contact_witnesses'] = {
        kind: [[list(nodes[n]) for n in directed[i]] + [list(nodes[n]) for n in directed[j]]
               for i, j in by_class[kind][:_WITNESSES]]
        for kind in CONTACT_CLASSES if kind != BRANCH_NODE and by_class.get(kind)}
    if branch:
        record['contact_witnesses'][BRANCH_NODE] = [
            {'xy': list(nodes[n]), 'degree': degree[n]} for n in branch[:_WITNESSES]]
    components = sorted({uf.find(n) for n in degree})
    record['components'] = len(components)
    record['affected_components'] = len(affected)

    # unaffected components: simple, consistently oriented rings (balanced, degree 2)
    ring_edges = defaultdict(list)
    k_edges = []
    for index, (u, v) in enumerate(directed):
        (k_edges if uf.find(u) in affected else ring_edges[uf.find(u)]).append(index)
    rings_in = []
    for root in sorted(ring_edges):
        succ = {directed[i][0]: directed[i][1] for i in ring_edges[root]}
        start = min(succ)
        order, node = [start], succ[start]
        while node != start:
            order.append(node)
            node = succ[node]
        rings_in.append(order)

    # exact arrangement of the affected components
    fnodes = [_frac(p) for p in nodes]
    splits = defaultdict(set)
    for i, j, kind in contacts:
        interrupt.check()
        (a, b), (c, d) = ([fnodes[n] for n in directed[k]] for k in (i, j))
        if kind == PROPER_CROSSING:
            p = _intersection(a, b, c, d)
            splits[i].add(p)
            splits[j].add(p)
        elif kind in (T_CONTACT, COLLINEAR_OVERLAP):
            for p, (k, s, e) in ((c, (i, a, b)), (d, (i, a, b)), (a, (j, c, d)),
                                 (b, (j, c, d))):
                if p != s and p != e and _turn(tuple(map(float, s)), tuple(map(float, e)),
                                               tuple(map(float, p))) == 0 and \
                        _on_segment(p, s, e):
                    splits[k].add(p)
    vid, vpts = {}, []

    def vertex(p):
        if p not in vid:
            vid[p] = len(vpts)
            vpts.append(p)
        return vid[p]

    for n in sorted({n for i in k_edges for n in directed[i]}):
        vertex(fnodes[n])
    mult, length, chains = Counter(), {}, {}
    for i in k_edges:
        interrupt.check()
        a, b = (fnodes[n] for n in directed[i])
        direction = (b[0] - a[0], b[1] - a[1])
        chain = [a] + sorted(splits.get(i, ()), key=lambda p: (p[0] - a[0]) * direction[0]
                             + (p[1] - a[1]) * direction[1]) + [b]
        chains[i] = [vertex(p) for p in chain]
        for p, q in zip(chain, chain[1:]):
            u, v = vertex(p), vertex(q)
            key = (min(u, v), max(u, v))
            mult[key] += 1 if u < v else -1
            length[key] = math.dist(tuple(map(float, p)), tuple(map(float, q)))
    cancelled = sorted(k for k, m in mult.items() if m == 0)
    live = sorted(k for k, m in mult.items() if m != 0)
    record['arrangement'] = {
        'vertices': len(vpts), 'new_vertices': len(vpts) - len(
            {n for i in k_edges for n in directed[i]}),
        'sub_edges': len(mult), 'cancelled_sub_edges': len(cancelled),
        'cancelled_length_mm': math.fsum(length[k] for k in cancelled),
        'max_multiplicity': max((abs(m) for m in mult.values()), default=0)}

    # half-edge structure and face cycles (face on the left)
    outgoing = defaultdict(list)
    for u, v in live:
        outgoing[u].append(v)
        outgoing[v].append(u)
    order_at = {}
    for x, targets in outgoing.items():
        interrupt.check()
        px = vpts[x]
        targets.sort(key=functools.cmp_to_key(
            lambda s, t: _ccw_compare((vpts[s][0] - px[0], vpts[s][1] - px[1]),
                                      (vpts[t][0] - px[0], vpts[t][1] - px[1]))))
        order_at[x] = {t: k for k, t in enumerate(targets)}
    cycle_of, cycles = {}, []
    for u, v in live:
        for start in ((u, v), (v, u)):
            if start in cycle_of:
                continue
            h, cyc = start, []
            while h not in cycle_of:
                cycle_of[h] = len(cycles)
                cyc.append(h)
                x, y = h
                around = outgoing[y]
                h = (y, around[(order_at[y][x] - 1) % len(around)])
            cycles.append(cyc)

    def hmult(h):
        u, v = h
        m = mult[(min(u, v), max(u, v))]
        return m if u < v else -m

    # float edges in ring traversal order: edge (order[0], order[1]) of ring r sits at the
    # offset of r (the unaffected-ring cast below skips exactly that edge)
    caster = _RayCaster(
        [(vpts[u], vpts[v], mult[(u, v)]) for u, v in live],
        [[nodes[order[i]], nodes[order[(i + 1) % len(order)]]]
         for order in rings_in for i in range(len(order))])
    live_index = {k: i for i, k in enumerate(live)}

    def cast(h):
        u, v = h
        k = (min(u, v), max(u, v))
        return _left_winding(caster, vpts[u], vpts[v], hmult(h), skip_exact=live_index[k])

    winding = {}
    neighbours = defaultdict(list)
    for u, v in live:
        h, t = (u, v), (v, u)
        neighbours[cycle_of[h]].append((cycle_of[t], hmult(h)))   # w(h) = w(t) + m(h)
        neighbours[cycle_of[t]].append((cycle_of[h], -hmult(h)))
    seeds, checks = 0, 0
    for c in range(len(cycles)):
        interrupt.check()
        if c in winding:
            continue
        winding[c] = cast(cycles[c][0])
        seeds += 1
        members, queue = [c], [c]
        while queue:
            cur = queue.pop()
            for other, delta in neighbours[cur]:
                value = winding[cur] - delta
                if other not in winding:
                    winding[other] = value
                    members.append(other)
                    queue.append(other)
                elif winding[other] != value:
                    return {**record, 'verdict': ARRANGEMENT_INCONSISTENT,
                            'reason': 'propagation'}, None
        last = max(members)
        if cast(cycles[last][-1]) != winding[last]:
            return {**record, 'verdict': ARRANGEMENT_INCONSISTENT,
                    'reason': 'verification cast'}, None
        checks += 1

    # unaffected rings: winding just left / right of their first edge
    ring_info = []
    float_offset = 0
    for order in rings_in:
        interrupt.check()
        a, b = fnodes[order[0]], fnodes[order[1]]
        w_left = _left_winding(caster, a, b, 1, skip_float=float_offset)
        float_offset += len(order)
        pts = [nodes[n] for n in order]
        arr = np.asarray(pts, dtype=float)
        area = 0.5 * math.fsum((arr[:, 0] * np.roll(arr[:, 1], -1)
                                - arr[:, 1] * np.roll(arr[:, 0], -1)).tolist())
        w_in, w_out = (w_left, w_left - 1) if area > 0 else (w_left - 1, w_left)
        ring_info.append({'vertices': len(order), 'signed_area_mm2': area, 'w_inside': w_in,
                          'w_outside': w_out})
    cycle_info = []
    for c, cyc in enumerate(cycles):
        interrupt.check()
        pts = [vpts[h[0]] for h in cyc]
        area = _shoelace_exact(pts)
        xs = [float(p[0]) for p in pts]
        ys = [float(p[1]) for p in pts]
        cycle_info.append({'cycle': c, 'half_edges': len(cyc), 'winding': winding[c],
                           'class': region_class(winding[c]),
                           'signed_area_mm2': float(area),
                           'bbox': [min(xs), min(ys), max(xs), max(ys)]})
    areas = {}
    for name, indicator in INDICATORS.items():
        total = math.fsum(c['signed_area_mm2'] * indicator(c['winding']) for c in cycle_info)
        total += math.fsum(abs(r['signed_area_mm2']) * (int(indicator(r['w_inside']))
                                                        - int(indicator(r['w_outside'])))
                           for r in ring_info)
        areas[name] = total
    histogram = Counter(c['winding'] for c in cycle_info)
    for r in ring_info:
        histogram[r['w_inside']] += 1
    record.update({
        'cycles': len(cycles), 'winding_seeds': seeds, 'verification_casts': checks,
        'unaffected_rings': len(ring_info), 'winding_histogram': {
            str(k): v for k, v in sorted(histogram.items())},
        'interpretation_areas_mm2': areas,
        'ambiguous_cycles': sorted(
            (c for c in cycle_info if c['winding'] not in (0, 1)),
            key=lambda c: (-abs(c['signed_area_mm2']), c['cycle']))[:_WITNESSES],
        'ambiguous_rings': [dict(r, ring=i) for i, r in enumerate(ring_info)
                            if r['w_inside'] not in (0, 1) or r['w_outside'] not in (0, 1)]
                           [:_WITNESSES]})
    ambiguous = (any(c['winding'] not in (0, 1) for c in cycle_info)
                 or any(r['w_inside'] not in (0, 1) or r['w_outside'] not in (0, 1)
                        for r in ring_info))
    if ambiguous:
        def fill(regions):
            component_area = defaultdict(int)
            for i in k_edges:
                u, v = directed[i]
                component_area[uf.find(u)] += _cross(fnodes[u], fnodes[v]) / 2
            component_of_point = {}
            for i in k_edges:
                for p in (*(fnodes[n] for n in directed[i]), *splits.get(i, ())):
                    component_of_point[vid[p]] = uf.find(directed[i][0])
            regions.update(
                points=vpts, winding=winding, cycles=cycles, cycle_of=cycle_of,
                chains=chains,              # segment -> the points it goes through
                crossing_components=[(uf.find(directed[i][0]), uf.find(directed[j][0]))
                                     for i, j, _ in contacts],
                component_of_point=component_of_point, component_area=dict(component_area),
                unaffected_rings=[[nodes[n] for n in order] for order in rings_in])
        return {**record, 'verdict': AMBIGUOUS_MATERIAL}, fill

    # reconstruction: boundary half-edges with material (w = 1) on the left
    succ, pinch = {}, []
    for u, v in live:
        for h in ((u, v), (v, u)):
            if winding[cycle_of[h]] == 1:
                if h[0] in succ:
                    pinch.append(h[0])
                succ.setdefault(h[0], h[1])
    if pinch:
        return {**record, 'verdict': TOUCHING_AT_POINT, 'pinch_vertices': len(set(pinch)),
                'witness_xy': [[float(c) for c in vpts[x]] for x in sorted(set(pinch))
                               [:_WITNESSES]]}, None
    rings_out, seen, rounding = [], set(), 0.0
    for start in sorted(succ):
        if start in seen:
            continue
        ring, x = [], start
        while x not in seen:
            seen.add(x)
            p = vpts[x]
            q = (float(p[0]), float(p[1]))
            rounding = max(rounding, float(math.hypot(float(Fraction(q[0]) - p[0]),
                                                      float(Fraction(q[1]) - p[1]))))
            ring.append(q)
            x = succ[x]
        rings_out.append(ring)
    for order in rings_in:
        rings_out.append([nodes[n] for n in order])
    verdict = RECONSTRUCTED if affected else CONSISTENT
    return {**record, 'verdict': verdict, 'rings': rings_out,
            'rings_before': len(components), 'rings_after': len(rings_out),
            'rounding_deviation_mm': rounding}, None
