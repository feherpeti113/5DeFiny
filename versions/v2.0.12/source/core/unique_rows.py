"""``numpy.unique(axis=0)`` for big models: the same result, several times faster.

NumPy sorts the rows as one structured value and keeps the interpreter all the while, so the
window stands still even if a background thread does it. ``lexsort`` lets go of it.
"""
import numpy as np


def _sorted_groups(rows):
    """(stable lexicographic order, the sorted rows, True where a new row value begins)."""
    order = np.lexsort(rows.T[::-1])
    ordered = rows[order]
    begins = np.ones(len(rows), dtype=bool)
    begins[1:] = (ordered[1:] != ordered[:-1]).any(axis=1)
    return order, ordered, begins


def unique_rows(rows):
    """``np.unique(rows, axis=0, return_inverse=True)`` of finite numbers, bit for bit."""
    rows = np.asarray(rows)
    if not len(rows):
        return np.unique(rows, axis=0, return_inverse=True)
    order, ordered, begins = _sorted_groups(rows)
    if rows.dtype.kind == 'f':
        # Rows that differ only in the sign of a zero: which one stays is up to NumPy's
        # unstable sort, and the identity of a model depends on it.
        mixed = (np.signbit(ordered[1:]) != np.signbit(ordered[:-1])).any(axis=1)
        if (mixed & ~begins[1:]).any():
            return np.unique(rows, axis=0, return_inverse=True)
    inverse = np.empty(len(rows), dtype=np.intp)
    inverse[order] = np.cumsum(begins) - 1
    return ordered[begins], inverse


def first_rows(rows):
    """``np.unique(rows, axis=0, return_index=True)[1]``: where each row value comes first."""
    rows = np.asarray(rows)
    if not len(rows):
        return np.zeros(0, dtype=np.intp)
    order, _, begins = _sorted_groups(rows)
    return order[begins]
