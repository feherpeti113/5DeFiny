"""Fixed-radius XY support search on a uniform grid (TASK-MATH-09).

Contract of the planar layer-support query (``slicer._point_coverage_xy``): a current
point is *supported* when at least one support point satisfies

    fl(fl(dx)·fl(dx) + fl(dy)·fl(dy)) <= fl(r·r),   dx = cx − px, dy = cy − py

(IEEE binary64, the exact expression of the original block search). The result is
``supported_count / len(current)``. Order, ties and duplicates do not matter: it is an
existence query, so only the per-pair predicate has to be reproduced.

The grid uses cells of size ``h = 1.25·r`` and the 3×3 neighbourhood. A pair accepted
by the float predicate has a true distance ≤ r·(1 + 4ε), so |Δx|/h ≤ 0.8 + 4ε; each
cell coordinate ``fl(x/h)`` (and ``h`` itself) is off by at most a few |x/h|·ε ≤
2^49·2^-53 = 1/16 under the guard below, so |fl(cx/h) − fl(px/h)| < 0.8 + 2/16 < 1
and the two floor indices differ by at most 1: every accepted pair is enumerated. The final test is the original predicate on every enumerated pair, so the
result is bitwise the result of the exhaustive search.

The relative-error bound needs ``fl(r·r)`` to be a *normal* number. For a subnormal
``fl(r·r)`` the rounding error is absolute, so far pairs can pass the predicate (e.g.
r = 0.72·a, Δx = 1.2·a, a = √(2^-1074): fl(Δx²) = fl(r²) = 2^-1074, cells 2 apart).
With ``fl(r·r) ≥ float64.tiny`` an accepted pair has, per axis, either a normal
``fl(Δx²)`` (relative bound above) or ``Δx² < tiny ≤ fl(r²)``; both give |Δx| ≤ r·(1 + 4ε)
(a subnormal difference ``fl(cx − px)`` is exact).

Fallback to the exhaustive search (``mode == 'exhaustive'``): non-finite coordinates
or radius, ``r <= 0``, ``r·r`` not a finite number ≥ ``float64.tiny`` (zero or subnormal
squared radius), |coordinate|/h ≥ 2^49,
or a cell-key range that does not fit into int64 (``KEY_RANGE``). Work is chunked so the expanded
candidate pairs never exceed ``max_pairs`` at once (memory bound; dense cells degrade
to the exhaustive cost, never to a wrong answer).
"""

import numpy as np

GRID_VERSION = 'FIXED_RADIUS_GRID_V1'
DEFAULT_MAX_PAIRS = 1 << 21
# Below this many all-pairs comparisons the exhaustive search is faster than building
# the grid (measured crossover ≈ 35 000 pairs; both paths are bitwise identical).
GRID_MIN_PAIRS = 1 << 15
_COORD_LIMIT = float(2 ** 49)
_TINY = float(np.finfo(np.float64).tiny)          # smallest normal float64 (2^-1022)
_OFFSETS = tuple((dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1))


def coverage_exhaustive(current, support, radius):
    """Reference: the original block search of ``slicer._point_coverage_xy``."""
    current = np.asarray(current, dtype=float).reshape(-1, 2)
    previous = np.asarray(support, dtype=float).reshape(-1, 2)
    if len(current) == 0 or len(previous) == 0:
        return 0.0
    block_size = max(1, 250_000 // max(1, len(previous)))
    total_supported = 0
    squared_radius = radius * radius
    for start in range(0, len(current), block_size):
        difference = (current[start:start + block_size, None, :]
                      - previous[None, :, :])
        closest_squared = np.sum(difference * difference, axis=2).min(axis=1)
        total_supported += int(np.count_nonzero(closest_squared <= squared_radius))
    return total_supported / len(current)


class SupportGrid:
    """Support points bucketed by ``floor(p / 1.25r)``; exact predicate per candidate."""

    def __init__(self, support, radius, *, max_pairs=DEFAULT_MAX_PAIRS):
        # private copy: later changes by the caller can never make the index stale
        self.support = np.array(support, dtype=float, copy=True).reshape(-1, 2)
        self.radius = radius
        self.max_pairs = max(1, int(max_pairs))
        self.mode, self.reason = 'grid', None
        self.pairs_tested = 0
        r = float(radius)
        squared = r * r
        h = 1.25 * r
        # squared radius must be a normal number: a subnormal r² breaks the cell bound
        if not (np.isfinite(r) and r > 0.0 and np.isfinite(squared) and squared >= _TINY
                and np.isfinite(h)):
            self._fallback('RADIUS')
            return
        self.h = h
        if not np.all(np.isfinite(self.support)):
            self._fallback('NON_FINITE')
            return
        if len(self.support) and float(np.abs(self.support).max()) / h >= _COORD_LIMIT:
            self._fallback('COORDINATE_RANGE')
            return
        cells = np.floor(self.support / h).astype(np.int64)
        if len(cells):
            self._min = cells.min(axis=0) - 1            # room for the ±1 neighbours
            span = cells.max(axis=0) + 1 - self._min + 1
            if float(span[0]) * float(span[1]) >= 2.0 ** 62:
                self._fallback('KEY_RANGE')
                return
            self._span = span
            keys = self._key(cells)
        else:
            keys = np.empty(0, dtype=np.int64)
        order = np.argsort(keys, kind='stable')
        self._sorted = self.support[order]
        sorted_keys = keys[order]
        starts = np.flatnonzero(np.concatenate(([True], sorted_keys[1:] != sorted_keys[:-1]))) \
            if len(sorted_keys) else np.empty(0, dtype=np.int64)
        self._keys = sorted_keys[starts]
        self._starts = starts
        self._ends = np.concatenate((starts[1:], [len(sorted_keys)])).astype(np.int64)

    def _key(self, cells):
        local = cells - self._min
        return local[:, 0] * self._span[1] + local[:, 1]

    def _fallback(self, reason):
        self.mode, self.reason = 'exhaustive', reason

    def _lookup(self, cells):
        """Index of each query cell in the sorted unique cells, or -1 (vectorised)."""
        local = cells - self._min
        inside = np.all((local >= 0) & (local < self._span), axis=1)
        hit = np.full(len(cells), -1, dtype=np.int64)
        if np.any(inside) and len(self._keys):
            keys = local[inside, 0] * self._span[1] + local[inside, 1]
            pos = np.searchsorted(self._keys, keys)
            pos_clip = np.minimum(pos, len(self._keys) - 1)
            found = self._keys[pos_clip] == keys
            hit[np.flatnonzero(inside)[found]] = pos_clip[found]
        return hit

    def covered(self, current):
        """Boolean mask: current point supported (exact original predicate)."""
        current = np.asarray(current, dtype=float).reshape(-1, 2)
        if len(current) == 0 or len(self.support) == 0:
            return np.zeros(len(current), dtype=bool)
        if self.mode != 'grid':
            return None
        if (not np.all(np.isfinite(current))
                or float(np.abs(current).max()) / self.h >= _COORD_LIMIT):
            return None
        if not len(self._keys):
            return np.zeros(len(current), dtype=bool)
        squared_radius = self.radius * self.radius
        cells = np.floor(current / self.h).astype(np.int64)
        hit = np.zeros(len(current), dtype=bool)
        ids_all, ranges = [], []
        for ox, oy in _OFFSETS:
            cell = self._lookup(cells + np.array([ox, oy], dtype=np.int64))
            found = np.flatnonzero(cell >= 0)
            ids_all.append(found)
            ranges.append((self._starts[cell[found]], self._ends[cell[found]]))
        ids = np.concatenate(ids_all)
        starts = np.concatenate([r[0] for r in ranges])
        ends = np.concatenate([r[1] for r in ranges])
        counts = ends - starts
        # chunk the expansion so at most max_pairs candidate pairs live at once
        bounds = np.concatenate(([0], np.cumsum(counts)))
        begin = 0
        while begin < len(ids):
            stop = int(np.searchsorted(bounds, bounds[begin] + self.max_pairs, side='right')) - 1
            stop = max(stop, begin + 1)
            c = counts[begin:stop]
            total = int(c.sum())
            if total:
                rep = np.repeat(ids[begin:stop], c)
                offs = np.arange(total) - np.repeat(np.cumsum(c) - c, c)
                sup = self._sorted[np.repeat(starts[begin:stop], c) + offs]
                difference = current[rep] - sup
                squared = np.sum(difference * difference, axis=1)
                hit[rep[squared <= squared_radius]] = True
                self.pairs_tested += total
            begin = stop
        return hit

    def coverage(self, current):
        """Fraction of supported current points; bitwise equal to the exhaustive one."""
        current = np.asarray(current, dtype=float).reshape(-1, 2)
        if len(current) == 0 or len(self.support) == 0:
            return 0.0
        mask = self.covered(current)
        if mask is None:
            return coverage_exhaustive(current, self.support, self.radius)
        return int(np.count_nonzero(mask)) / len(current)


def coverage(current, support, radius, *, min_pairs=GRID_MIN_PAIRS):
    """Supported fraction; exhaustive for small inputs, grid otherwise (same result)."""
    current = np.asarray(current, dtype=float).reshape(-1, 2)
    support = np.asarray(support, dtype=float).reshape(-1, 2)
    if len(current) * len(support) < min_pairs:
        return coverage_exhaustive(current, support, radius)
    return SupportGrid(support, radius).coverage(current)
