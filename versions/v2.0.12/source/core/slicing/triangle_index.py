"""Batched Z-interval candidate index for planar (horizontal) slices (TASK-MATH-08).

A horizontal slice query ``k`` keeps triangle ``i`` when

    z_lo[i] <= hi[k]  and  z_hi[i] >= lo[k]

with ``z_lo``/``z_hi`` the per-triangle min/max Z and ``hi = z + ε``, ``lo = z - ε``
computed by the caller exactly as before. The full scan evaluates this rule for every
triangle and every query (O(T·L)). When the queries can be ordered so that both
``lo`` and ``hi`` are non-decreasing, the set of queries that keep triangle ``i`` is
the contiguous range ``[a_i, b_i]`` with

    a_i = first k with hi[k] >= z_lo[i]      (searchsorted side='left')
    b_i = last  k with lo[k] <= z_hi[i]      (searchsorted side='right' − 1)

which uses the same IEEE comparisons, so the candidate set of every query is the
full-scan set exactly (not merely a superset). Candidates are returned in ascending
source triangle order, each at most once, like ``np.flatnonzero(mask)``. Build cost
O((T + L) log L + C), memory O(C) for C = total candidates (= narrow-phase tests).

Only horizontal planes are supported: a tilted plane must never be filtered by Z.
Non-finite input, queries that cannot be ordered monotonically, or C above
``max_entries`` fall back to the exact full scan (``mode == 'full_scan'``).
The index lives for one slicing call and is built from that call's arrays, so it
cannot outlive or disagree with the mesh representation it was built from.
"""

import numpy as np

INDEX_VERSION = 'Z_INTERVAL_BATCH_V1'
DEFAULT_MAX_ENTRIES = 1 << 24          # 16.7 M candidate entries (≈ 400 MB transient)


def full_scan(z_lo, z_hi, lo, hi):
    """Reference rule of the original slicers for one query (oracle path)."""
    return np.flatnonzero((z_lo <= hi) & (z_hi >= lo))


class ZIntervalIndex:
    """Exact per-query candidate lists for a known batch of horizontal slices."""

    def __init__(self, z_lo, z_hi, lo, hi, *, max_entries=DEFAULT_MAX_ENTRIES):
        self.z_lo = np.asarray(z_lo, dtype=float)
        self.z_hi = np.asarray(z_hi, dtype=float)
        self.lo = np.asarray(lo, dtype=float)
        self.hi = np.asarray(hi, dtype=float)
        if (self.z_lo.shape != self.z_hi.shape or self.z_lo.ndim != 1
                or self.lo.shape != self.hi.shape or self.lo.ndim != 1):
            raise ValueError('A háromszög- és lekérdezéstömbök alakja eltér.')
        self.triangle_count = len(self.z_lo)
        self.query_count = len(self.lo)
        self.mode, self.reason = 'indexed', None
        self.entries = 0
        self._offsets = self._ids = None
        if not (np.isfinite(self.z_lo).all() and np.isfinite(self.z_hi).all()
                and np.isfinite(self.lo).all() and np.isfinite(self.hi).all()):
            self._fallback('NON_FINITE')
            return
        # order the queries so that hi and lo are both non-decreasing (reversed or
        # shuffled layer orders are accepted); otherwise the ranges are not contiguous
        order = np.lexsort((self.lo, self.hi))
        hi_sorted, lo_sorted = self.hi[order], self.lo[order]
        if np.any(np.diff(lo_sorted) < 0.0):
            self._fallback('NON_MONOTONIC_QUERIES')
            return
        first = np.searchsorted(hi_sorted, self.z_lo, side='left')
        last = np.searchsorted(lo_sorted, self.z_hi, side='right') - 1
        counts = np.maximum(last - first + 1, 0)
        total = int(counts.sum())
        if total > max_entries:
            self._fallback('MEMORY_BOUND')
            return
        ids = np.repeat(np.arange(self.triangle_count, dtype=np.intp), counts)
        starts = np.repeat(first, counts)
        local = np.arange(total, dtype=np.intp) - np.repeat(np.cumsum(counts) - counts, counts)
        sorted_query = starts + local                       # position in the sorted batch
        query = order[sorted_query]                          # original query number
        grouping = np.argsort(query, kind='stable')          # ids stay ascending per query
        self._ids = ids[grouping]
        self._offsets = np.concatenate(([0], np.cumsum(np.bincount(
            query, minlength=self.query_count))))
        self.entries = total

    def _fallback(self, reason):
        self.mode, self.reason = 'full_scan', reason

    def candidates(self, k):
        """Ascending source indices of the triangles kept by query ``k``."""
        if self.mode != 'indexed':
            return full_scan(self.z_lo, self.z_hi, self.lo[k], self.hi[k])
        return self._ids[self._offsets[k]:self._offsets[k + 1]]

    @property
    def nbytes(self):
        if self.mode != 'indexed':
            return 0
        return int(self._ids.nbytes + self._offsets.nbytes)

    def stats(self):
        return {'version': INDEX_VERSION, 'mode': self.mode, 'fallback_reason': self.reason,
                'triangles': self.triangle_count, 'queries': self.query_count,
                'candidates': self.entries if self.mode == 'indexed' else None,
                'full_scan_comparisons': self.triangle_count * self.query_count,
                'index_bytes': self.nbytes}
