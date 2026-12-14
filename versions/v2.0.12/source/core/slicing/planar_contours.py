"""Validate planar section graphs before turning them into printable rings."""

import math
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import combinations, product

import numpy as np

from . import interrupt
from .reference_plane_slicing import _inside, _shoelace


class ContourTopologyError(ValueError):
    """The section contains geometry that cannot be emitted as a closed ring."""

    status = 'INVALID_CONTOUR_TOPOLOGY'

    def __init__(self, diagnostics):
        self.diagnostics = list(diagnostics)
        first = self.diagnostics[0]
        layer = first.get('layer')
        location = f'{first["component"]}. komponens'
        if layer is not None:
            location = f'{layer}. réteg, {location}'
        super().__init__(f'Hibás metszeti kontúr ({location}) · {first["code"]}')


def _node_clusters(points, tolerance):
    """Find candidate welds, then accept only groups with bounded diameter."""
    parents = list(range(len(points)))
    sizes = [1] * len(points)
    cells = defaultdict(list)
    tol_numerator, tol_denominator = tolerance.as_integer_ratio()

    def cell(value):
        # Exact cell index, including when XY/tolerance exceeds int64 or
        # binary64 can no longer represent adjacent integer indices.
        numerator, denominator = value.as_integer_ratio()
        return numerator * tol_denominator // (denominator * tol_numerator)

    def root(index):
        while index != parents[index]:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for index, point in enumerate(points):
        interrupt.check()
        x, y = map(cell, point)
        for offset_x, offset_y in product((-1, 0, 1), repeat=2):
            for other in cells.get((x + offset_x, y + offset_y), ()):
                if math.dist(point, points[other]) > tolerance:
                    continue
                a, b = root(index), root(other)
                if a != b:
                    if sizes[a] < sizes[b]:
                        a, b = b, a
                    parents[b] = a
                    sizes[a] += sizes[b]
        cells[x, y].append(index)

    groups = defaultdict(list)
    for index, point in enumerate(points):
        groups[root(index)].append(point)
    representatives = {}
    ambiguous = set()
    for group in groups.values():
        if any(math.dist(a, b) > tolerance for a, b in combinations(group, 2)):
            ambiguous.update(group)
            representatives.update((point, point) for point in group)
        else:
            representatives.update((point, group[0]) for point in group)
    return representatives, ambiguous


def _components(adjacency):
    components, owner = [], [-1] * len(adjacency)
    for start in range(len(adjacency)):
        if owner[start] >= 0:
            continue
        index = len(components)
        nodes, pending = [], [start]
        owner[start] = index
        while pending:
            node = pending.pop()
            nodes.append(node)
            for neighbor in adjacency[node]:
                if owner[neighbor] < 0:
                    owner[neighbor] = index
                    pending.append(neighbor)
        components.append(sorted(nodes))
    return components, owner


def _turn(a, b, c):
    left = (b[0] - a[0]) * (c[1] - a[1])
    right = (b[1] - a[1]) * (c[0] - a[0])
    determinant = left - right
    if abs(determinant) <= 4 * math.ulp(abs(left) + abs(right)) or not math.isfinite(determinant):
        # Near zero, evaluate on the represented input coordinates exactly.
        if (a[0] == b[0] or a[1] == c[1]) and (a[1] == b[1] or a[0] == c[0]):
            return 0                        # both products are exactly zero
        # Doubles are integers over powers of two: integers over the largest one have the same
        # sign, without the greatest common divisors of fractions (ADAPT-01.6).
        parts = [v.as_integer_ratio() for v in (*a, *b, *c)]
        scale = max(d for _, d in parts)
        x, y, bx, by, cx, cy = (n * (scale // d) for n, d in parts)
        determinant = (bx - x) * (cy - y) - (by - y) * (cx - x)
    return (determinant > 0) - (determinant < 0)


def _edge_contact(nodes, first, second):
    """Classify contact between two distinct edges whose bounds intersect."""
    a, b = (nodes[index] for index in first)
    c, d = (nodes[index] for index in second)
    shared = first[0] in second or first[1] in second
    left, right = _turn(a, b, c), _turn(a, b, d)
    if left == right == 0:
        axis = 0 if a[0] != b[0] else 1
        lower = max(min(a[axis], b[axis]), min(c[axis], d[axis]))
        upper = min(max(a[axis], b[axis]), max(c[axis], d[axis]))
        if lower < upper:
            return 'OVERLAPPING_EDGE'
        return 'CONTACT' if lower == upper and not shared else None
    if not shared and left * right <= 0 and _turn(c, d, a) * _turn(c, d, b) <= 0:
        return 'CONTACT'
    return None


def _geometric_faults(nodes, edges, owner):
    bounds = []
    for edge in edges:
        (x1, y1), (x2, y2) = (nodes[index] for index in edge)
        bounds.append((x1, x2, min(y1, y2), max(y1, y2), edge))
    active = []
    for item in sorted(bounds):
        min_x, _, min_y, max_y, edge = item
        interrupt.check()
        active = [other for other in active if other[1] >= min_x]
        for _, _, other_min_y, other_max_y, other_edge in active:
            if other_min_y > max_y or other_max_y < min_y:
                continue
            contact = _edge_contact(nodes, edge, other_edge)
            if contact:
                first, second = owner[edge[0]], owner[other_edge[0]]
                if contact == 'CONTACT':
                    contact = 'SELF_INTERSECTION' if first == second else 'INTERSECTING_CONTOURS'
                witness = [[nodes[index] for index in pair] for pair in (other_edge, edge)]
                yield first, contact, witness, second
                if first != second:
                    yield second, contact, witness, first
        active.append(item)


def _trace_cycle(adjacency, component):
    start = component[0]
    order, visited = [start], {start}
    previous, current = start, min(adjacency[start])
    while current not in visited:
        order.append(current)
        visited.add(current)
        first, second = adjacency[current]
        previous, current = current, second if first == previous else first
    if current == start and len(order) == len(component):
        return order
    return None


def _signed_area(points, threshold):
    with np.errstate(over='ignore', invalid='ignore', under='ignore'):
        local = points - points[0]
        area = _shoelace(local)
    scale = float(np.abs(local).max())
    margin = 8 * len(points) * math.ulp(scale * scale)
    if math.isfinite(area) and abs(abs(area) - threshold) > margin:
        return area
    x, y = map(Fraction, points[0].tolist())
    exact = [(Fraction(float(px)) - x, Fraction(float(py)) - y) for px, py in points]
    return sum(a * d - b * c for (a, b), (c, d) in zip(exact, exact[1:] + exact[:1])) / 2


def nesting(rings, areas):
    """Nesting depth and innermost enclosing ring of validated, disjoint rings.

    ``rings`` are (N, 2) vertex arrays without the repeated closing point and
    ``areas`` their signed areas. Ring j encloses ring i when |A_j| > |A_i|, the
    bounding box of j contains that of i and the first vertex of i lies inside j
    (even-odd). Depth 0 is an outer material boundary, 1 a hole, 2 an island in a
    hole and so on; the parent is the enclosing ring of smallest |A| (or None).
    """
    bounds = [(ring.min(axis=0), ring.max(axis=0)) for ring in rings]
    lows, highs = (np.array([b[k] for b in bounds]).reshape(-1, 2) for k in (0, 1))
    depths, parents = [], []
    for index, (ring, area) in enumerate(zip(rings, areas)):
        interrupt.check()
        low, high = bounds[index]
        depth, parent = 0, None
        around = ((lows <= low) & (high <= highs)).all(axis=1)
        for other_index in np.flatnonzero(around).tolist():
            other, other_area = rings[other_index], areas[other_index]
            if (abs(other_area) > abs(area)
                    and _inside(ring[0] - other[0], other - other[0])):
                depth += 1
                if parent is None or abs(other_area) < abs(areas[parent]):
                    parent = other_index
        depths.append(depth)
        parents.append(parent)
    return depths, parents


def _orient_rings(rings):
    """Keep outer rings counterclockwise and odd-depth boundaries clockwise."""
    depths, _ = nesting([ring for ring, _ in rings], [area for _, area in rings])
    paths = []
    for (ring, area), depth in zip(rings, depths):
        if (area > 0) != (depth % 2 == 0):
            ring = np.concatenate((ring[:1], ring[:0:-1]))
        paths.append([*ring, ring[0]])
    return paths


def _source_ordered_ring(nodes, order, first, second):
    start = order.index(first)
    order = order[start:] + order[:start]
    if order[1] != second:
        order = order[:1] + order[:0:-1]
    ring = np.array([nodes[node] for node in order], dtype=float)
    return [*ring, ring[0]]


def connect_segments(segments, tolerance, *, diagnostics=None, layer=None,
                     slice_z=None, point_events=(), preserve_order=False):
    """Return proven rings, or raise with structured evidence on any fault.

    A diagnostics collector permits inspecting valid independent components of
    a faulty section. Positive mesh spans below the extraction resolution may
    serve as welded point events at an ordinary vertex of a valid ring.
    Mesh callers can retain the source seam and traversal direction after
    validation without affecting node identity or component diagnostics.
    """
    tolerance = float(tolerance)
    if not math.isfinite(tolerance) or tolerance <= 0.0:
        raise ValueError('A kontúrtolerancia legyen véges és pozitív.')
    raw, invalid = [], 0
    for source, point_event in ((segments, False), (point_events, True)):
        for a, b in source:
            a, b = tuple(float(x) or 0.0 for x in a), tuple(float(x) or 0.0 for x in b)
            if len(a) != 2 or len(b) != 2 or not all(map(math.isfinite, a + b)):
                invalid += 1
                continue
            raw.append((a, b, point_event and a != b))

    points = sorted({point for a, b, _ in raw for point in (a, b)})
    representative, ambiguous = _node_clusters(points, tolerance)
    nodes = sorted(set(representative.values()))
    ids = {point: index for index, point in enumerate(nodes)}
    edges, collapsed, resolution_events = Counter(), Counter(), Counter()
    for a, b, point_event in raw:
        first, second = sorted((ids[representative[a]], ids[representative[b]]))
        if first == second:
            (resolution_events if point_event else collapsed)[first] += 1
        else:
            edges[first, second] += 1

    adjacency = [[] for _ in nodes]
    for first, second in sorted(edges):
        adjacency[first].append(second)
        adjacency[second].append(first)
    components, owner = _components(adjacency)
    faults = [{} for _ in components]
    source_starts = {}
    if preserve_order:
        for index, (a, b, _) in enumerate(raw):
            first, second = ids[representative[a]], ids[representative[b]]
            if first != second:
                source_starts.setdefault(owner[first], (index, first, second))

    def record(component, code, **evidence):
        faults[component].setdefault(code, evidence)

    for point in sorted(ambiguous):
        record(owner[ids[point]], 'AMBIGUOUS_VERTEX', xy=point)
    for node in sorted(collapsed.keys() | resolution_events.keys()):
        if collapsed[node] or len(adjacency[node]) != 2 or resolution_events[node] > 1:
            record(owner[node], 'ZERO_LENGTH_EDGE', xy=nodes[node],
                   occurrences=collapsed[node] + resolution_events[node])
    for first, second in sorted(edges):
        count = edges[first, second]
        if count > 1:
            record(owner[first], 'DUPLICATE_EDGE',
                   edge_xy=(nodes[first], nodes[second]), occurrences=count)
    for component, code, witness, other in _geometric_faults(nodes, edges, owner):
        record(component, code, edges_xy=witness, other_component=other)

    rings, source_paths = [], []
    for index, component in enumerate(components):
        degrees = [len(adjacency[node]) for node in component]
        edge_count = sum(degrees) // 2
        if max(degrees) > 2:
            record(index, 'BRANCHED_GRAPH', degrees=degrees)
        elif 1 in degrees:
            record(index, 'OPEN_CHAIN', degrees=degrees)
        elif min(degrees) == max(degrees) == 2:
            order = _trace_cycle(adjacency, component)
            if order is None or len(component) < 3 or edge_count != len(component):
                record(index, 'DEGENERATE_CONTOUR')
            else:
                ring = np.array([nodes[node] for node in order], dtype=float)
                threshold = tolerance * tolerance
                area = _signed_area(ring, threshold)
                if abs(area) <= threshold:
                    record(index, 'DEGENERATE_CONTOUR', area_mm2=float(area))
                if not faults[index] and preserve_order:
                    sequence, first, second = source_starts[index]
                    source_paths.append((sequence, _source_ordered_ring(nodes, order, first, second)))
                elif not faults[index]:
                    rings.append((ring, area))

    issues = [{'component': index, 'code': code, 'layer': layer, 'slice_z_mm': slice_z,
               'vertex_count': len(component),
               'edge_count': sum(len(adjacency[node]) for node in component) // 2,
               **evidence}
              for index, component in enumerate(components)
              for code, evidence in sorted(faults[index].items())]
    issues.extend({'component': len(components) + index, 'code': 'INVALID_ENDPOINT',
                   'layer': layer, 'slice_z_mm': slice_z, 'vertex_count': 0, 'edge_count': 0}
                  for index in range(invalid))
    if issues:
        if diagnostics is None:
            raise ContourTopologyError(issues)
        diagnostics.extend(issues)
    if preserve_order:
        return [path for _, path in sorted(source_paths)]
    return _orient_rings(rings)
