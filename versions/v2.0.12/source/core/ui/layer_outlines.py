"""Thinned drawing of a layer sequence with very many points (no Qt).

Only the picture is thinned: fewer points per layer and, if need be, not every layer. The
sections, their checks and the exports always have every point.
"""
import numpy as np

MAX_DRAWN_POINTS = 100_000          # drawing more of them at once takes seconds
MAX_LAYER_POINTS = 800              # of a thinned layer (about)
MIN_CONTOUR_POINTS = 4
_GAP = np.full((1, 3), np.nan)      # ends a line, the next one begins elsewhere


def crowded(sequence):
    """True if the sequence has too many points to draw them all."""
    return sum(len(c.points) for l in sequence.layers
               for c in l.slice_result.contours) > MAX_DRAWN_POINTS


class LayerOutlines:
    def __init__(self, sequence):
        self._layers = sequence.layers
        self._lines = {}
        self._strides = []
        self.points = []            # drawn points of each layer
        for layer in self._layers:
            sizes = [len(c.points) for c in layer.slice_result.contours]
            stride = -(-sum(sizes) // MAX_LAYER_POINTS) or 1
            self._strides.append(stride)
            self.points.append(sum(len(range(0, n, self._stride(n, stride))) + 2 for n in sizes))

    @staticmethod
    def _stride(points, stride):
        return max(1, min(stride, points // MIN_CONTOUR_POINTS))

    def line(self, index):
        """All contours of a layer as one (N, 3) line with NaN rows between them."""
        if index not in self._lines:
            parts = []
            for c in self._layers[index].slice_result.contours:
                parts += [c.points[::self._stride(len(c.points), self._strides[index])],
                          c.points[:1] if c.closed else c.points[-1:], _GAP]
            self._lines[index] = np.concatenate(parts[:-1] or [np.zeros((0, 3))])
        return self._lines[index]

    def choose(self, roles, active):
        """Which of the visible layers (role not None) to draw: the active one and its
        neighbours always, then the faulty ones, and the rest evenly."""
        visible = [i for i, role in enumerate(roles) if role is not None and self.points[i]]
        chosen = {i for i in visible if abs(i - active) <= 1}
        left = MAX_DRAWN_POINTS - sum(self.points[i] for i in chosen)
        faulty = [i for i in visible
                  if i not in chosen and roles[i] in ('invalid', 'unresolved')]
        rest = [i for i in visible if i not in chosen and i not in set(faulty)]
        for group, budget in ((faulty, left / 2 if rest else left), (rest, None)):
            budget = left if budget is None else budget
            every = max(1, int(np.ceil(sum(self.points[i] for i in group) / max(budget, 1))))
            taken = [i for i in group if i % every == 0] if every > 1 else group
            chosen.update(taken)
            left -= sum(self.points[i] for i in taken)
        return sorted(chosen)
