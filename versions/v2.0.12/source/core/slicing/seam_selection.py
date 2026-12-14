"""Deterministic seam selection on closed centreline rings (TASK-MATH-07).

One selection kernel for the planar slicer. A seam candidate is a centreline
vertex of a validated closed ring; no bead mesh is involved. Every choice is made
from coordinates only, so the result does not depend on the triangle order, the
vertex order inside a triangle, the ring start or an equivalent reversed traversal
of the same ring.

Rules (``SEAM_RULE_VERSION``):

* contour order of a layer: ascending lexicographic minimum vertex (x, y) of each
  ring. Disjoint validated rings never share a vertex, so the key is unique;
* first seam of the print (no anchor): the lexicographically smallest vertex (x, y);
* every later seam: the vertex nearest to the previous seam (Euclidean, XY);
  equal distances are decided exactly (rational arithmetic on the float inputs),
  then by the lexicographically smallest vertex (x, y).

The ``tie_break='index'`` mode reproduces the EVOLVE-02B ``START_VERTEX_RULE`` and
the EVOLVE-03 ``seam_nearest`` operator bit for bit (``argmin`` of the float norm,
ties to the lowest index). Those modules keep their own expression because their
source hash is part of archived task identities; the equivalence is tested.
"""

import math
from fractions import Fraction

import numpy as np

SEAM_RULE_VERSION = 'PLANAR_SEAM_V1'
SEAM_RULE = ('contours of a layer by lexicographic minimum vertex (x, y); first seam: '
             'lexicographic minimum vertex (x, y); later seams: vertex nearest (XY, '
             'Euclidean) to the previous seam, exact ties → lexicographic minimum (x, y); '
             'outer rings CCW, holes CW; a closed ring ends at its seam')
TIE_BREAKS = ('geometric', 'index')


class SeamSelectionError(ValueError):
    """The ring cannot carry a seam (empty, non-finite or degenerate)."""

    status = 'INVALID_SEAM_RING'


def ring_vertices(path):
    """(N, 2) float vertices of a closed path, without the repeated closing point."""
    points = np.asarray(path, dtype=float)
    if points.ndim != 2 or points.shape[1] < 2:
        raise SeamSelectionError('A varratgyűrű pontjai (N, 2) alakúak legyenek.')
    points = points[:, :2]
    if len(points) > 1 and np.array_equal(points[0], points[-1]):
        points = points[:-1]
    if len(points) < 3:
        raise SeamSelectionError(f'Elfajult varratgyűrű: {len(points)} csúcs.')
    if not np.all(np.isfinite(points)):
        raise SeamSelectionError('Nem véges csúcs a varratgyűrűben.')
    return points


def lexicographic_min(points):
    """Index of the lexicographically smallest (x, y) vertex (unique in a valid ring)."""
    points = np.asarray(points, dtype=float)
    order = np.lexsort((points[:, 1], points[:, 0]))
    return int(order[0])


def _exact_square_distance(point, anchor):
    return sum((Fraction(float(p)) - Fraction(float(a))) ** 2 for p, a in zip(point, anchor))


def nearest_vertex(points, anchor, *, tie_break='geometric'):
    """Index of the vertex nearest to ``anchor``.

    ``tie_break='index'`` is the legacy EVOLVE-02B/03 rule: ``argmin`` of the float
    Euclidean norm over all given dimensions, ties to the lowest index.
    ``tie_break='geometric'`` uses the XY distance, resolves candidates whose float
    distances could be equal by exact rational comparison and breaks exact ties by
    the lexicographically smallest (x, y); it never uses the vertex index.
    """
    if tie_break not in TIE_BREAKS:
        raise ValueError(f'Ismeretlen tie_break: {tie_break!r}')
    points = np.asarray(points, dtype=float)
    anchor = np.asarray(anchor, dtype=float)
    if len(points) == 0:
        raise SeamSelectionError('Üres varratgyűrű.')
    if tie_break == 'index':
        return int(np.argmin(np.linalg.norm(points - anchor, axis=1)))
    xy, ref = points[:, :2], anchor[:2]
    if not (np.all(np.isfinite(xy)) and np.all(np.isfinite(ref))):
        raise SeamSelectionError('Nem véges csúcs vagy horgony.')
    squared = np.sum((xy - ref) ** 2, axis=1)
    best = float(squared.min())
    # Float rounding of a squared distance stays far below this band; every vertex
    # that could be exactly as near as the float minimum is re-checked exactly.
    scale = max(best, float(np.max(np.abs(xy - ref))) ** 2, math.ulp(0.0))
    band = best + 64 * np.finfo(float).eps * scale
    candidates = np.flatnonzero(squared <= band)
    if len(candidates) == 1:
        return int(candidates[0])
    exact = {int(i): _exact_square_distance(xy[i], ref) for i in candidates}
    minimum = min(exact.values())
    tied = [i for i, value in exact.items() if value == minimum]
    return min(tied, key=lambda i: (xy[i, 0], xy[i, 1]))


def rotate_closed(path, index):
    """Closed path (list, last == first) starting and ending at vertex ``index``."""
    ring = list(path[:-1]) if len(path) > 1 and np.array_equal(path[0], path[-1]) else list(path)
    ring = ring[index:] + ring[:index]
    return [*ring, ring[0]]


def contour_order(rings):
    """Canonical order of validated, disjoint rings of one layer."""
    keys = []
    for ring in rings:
        vertices = ring_vertices(ring)
        first = vertices[lexicographic_min(vertices)]
        keys.append((float(first[0]), float(first[1])))
    if len(set(keys)) != len(keys):
        raise SeamSelectionError('Két kontúr közös legkisebb csúccsal: nem diszjunkt gyűrűk.')
    return sorted(range(len(rings)), key=keys.__getitem__)


def select_layer_seams(rings, anchor=None):
    """Order the rings of one layer and start each at its seam.

    Returns ``(paths, seams, last_anchor)``: closed paths in canonical contour order,
    each starting and ending at its seam; ``seams`` lists per output path the
    ``(source_ring_index, vertex_index_in_source_ring, (x, y))`` mapping;
    ``last_anchor`` is the seam of the last ring (the anchor of the next layer).
    Ring orientation is preserved.
    """
    paths, seams = [], []
    for source in contour_order(rings):
        vertices = ring_vertices(rings[source])
        index = (lexicographic_min(vertices) if anchor is None
                 else nearest_vertex(vertices, anchor))
        anchor = (float(vertices[index, 0]), float(vertices[index, 1]))
        paths.append(rotate_closed(list(vertices), index))
        seams.append((source, index, anchor))
    return paths, seams, anchor
