"""Cut the drawn toolpath to the part the machine has already traversed.

Pairs are consecutive points of one segment, in model-local coordinates.
``endidx`` is the flat index of a pair's end point, so a pair counts as
traversed once the follower index reaches it.
"""
import numpy as np

KIND_PERIMETER, KIND_INFILL, KIND_TRAVEL, KIND_SUPPORT = 0, 1, 2, 3
_KIND_BY_MOTION = {'PERIMETER': KIND_PERIMETER, 'INFILL': KIND_INFILL,
                   'TRAVEL': KIND_TRAVEL, 'SUPPORT': KIND_SUPPORT}
_KIND_BY_SEGMENT = {'external_perimeter': KIND_PERIMETER, 'infill': KIND_INFILL,
                    'travel': KIND_TRAVEL, 'support': KIND_SUPPORT}


def build_pair_data(segments, to_local):
    """Return all consecutive point pairs of ``segments`` in local coordinates."""
    starts, ends, kinds, endidx = [], [], [], []
    offset = 0
    for segment in segments:
        count = len(segment.points)
        if count == 0:
            continue
        kind = _KIND_BY_MOTION.get(str(getattr(segment, 'motion_type', '')).upper())
        if kind is None:
            kind = _KIND_BY_SEGMENT.get(segment.kind)
        if kind is not None and count > 1:
            points = np.asarray(to_local(np.array(
                [[p.x, p.y, p.z] for p in segment.points], dtype=float)),
                dtype=float)
            starts.append(points[:-1])
            ends.append(points[1:])
            kinds.append(np.full(count - 1, kind, dtype=int))
            endidx.append(np.arange(offset + 1, offset + count))
        offset += count
    if not starts:
        return {'start': np.empty((0, 3)), 'end': np.empty((0, 3)),
                'kind': np.empty(0, dtype=int), 'endidx': np.empty(0, dtype=int)}
    return {'start': np.vstack(starts), 'end': np.vstack(ends),
            'kind': np.concatenate(kinds), 'endidx': np.concatenate(endidx)}


def printed_pairs(data, path_index, bed):
    """Return {kind: (n, 2, 3) world pairs}; path_index None shows every pair."""
    limit = np.inf if path_index is None else int(path_index)
    done = data['endidx'] <= limit
    result = {}
    for kind in (KIND_PERIMETER, KIND_INFILL, KIND_TRAVEL, KIND_SUPPORT):
        mask = done & (data['kind'] == kind)
        if not mask.any():
            result[kind] = np.empty((0, 2, 3))
            continue
        pairs = np.stack((data['start'][mask], data['end'][mask]), axis=1)
        result[kind] = np.asarray(
            bed.local_to_world(pairs.reshape(-1, 3)), dtype=float).reshape(-1, 2, 3)
    return result
