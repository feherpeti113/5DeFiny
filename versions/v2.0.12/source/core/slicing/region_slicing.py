"""SLICE-TRIAL-01: a model cut into regions that have their own layers, direction, pivot and turn.

Material (``Volume``): the model as cells of the plate. A region is a set of cells between two
reference boundaries, which are planes: the bed or the end of the regions below, and the start of
the regions above or nothing. Every region has its own ``adaptive_layers.Family``, hence its own
pivot, directions and number of layers, but it starts and ends exactly in its boundaries.

Search (``search``): a bounded beam search over plans. It starts from the whole model, level and
adaptive, and applies
  SPLIT      cut a region with one of its own planes, where its islands split or merge, and take
             every connected piece as a region (too small and floating pieces join a neighbour),
  MERGE      let two neighbours of the same boundaries share their layers again,
  REORIENT   plan the directions of the regions on their own,
  REORDER    how far one region may be built ahead of the others,
  KEEP       carry a plan on unchanged,
  BACKTRACK  when nothing better was found, go on from the best plan that was not followed yet.
The price of a plan is in seconds: estimated time, and what the policy asks for every mm² that
needs support, every degree the plate turns and every change of region.

Feasible (``Problem.evaluate``): all cells are in exactly one region and between its boundaries;
every region stands on the bed or on the regions below it; the layers are between
``min_gap_ratio`` and 2 − ``min_gap_ratio`` times the step; and there is an order in which the tip
and the head stay clear of everything deposited before. Every plan that was looked at is kept
with the reason why it was refused. The search works on samples; a plan may only be accepted after
its whole toolpath has been made and checked (``layer_toolpath.Stack`` and ``verdict``).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np

from . import adaptive_layers as al
from . import geometry_knowledge as gk

VERSION = 'REGION_SLICING_V1'
KEEP, SPLIT, MERGE, REORIENT, REORDER, BACKTRACK = (
    'KEEP', 'SPLIT', 'MERGE', 'REORIENT', 'REORDER', 'BACKTRACK')
LEVEL, ADAPTIVE, INHERITED, OWN = 'LEVEL', 'ADAPTIVE', 'INHERITED', 'OWN'
COVERAGE, INTERFACE, THICKNESS, DEPOSITED, OWN_MATERIAL, ORDER, NO_SEPARATION = (
    'COVERAGE', 'INTERFACE', 'THICKNESS', 'DEPOSITED_MATERIAL', 'OWN_MATERIAL', 'NO_ORDER',
    'NO_SEPARATION')
VOLUME_UNKNOWN = 'MODEL_VOLUME_UNKNOWN'
SEQUENTIAL = None


@dataclass(frozen=True)
class RegionPolicy:
    grid_cells: int = 3_000_000
    min_cell_mm: float = 0.5
    beam: int = 3
    levels: int = 3
    splits: int = 2                       # tried per plan
    regions_per_split: int = 8            # on each side of the cut
    backtracks: int = 2
    min_region_mm3: float = 100.0
    min_region_height_mm: float = 2.0
    min_contact_mm2: float = 1.0
    ahead_mm: tuple = (0.0, 2.0, 4.0, SEQUENTIAL)
    order_checks: int = 600
    support_s_per_mm2: float = 2.0        # the price of a plan
    turn_s_per_deg: float = 1.0
    region_change_s: float = 2.0

    def to_json(self):
        return {'version': VERSION, **asdict(self)}

    def sha256(self):
        return gk.parameters_sha256(self.to_json())


# ------------------------------------------------------------------ material
def connected(a, b, count):
    """Component number of ``count`` things joined by the pairs (a, b), by smallest member."""
    label = np.arange(count)
    while len(a):
        la, lb = label[a], label[b]
        apart = la != lb
        a, b, la, lb = a[apart], b[apart], la[apart], lb[apart]
        if not len(a):
            break
        label[np.maximum(la, lb)] = np.minimum(la, lb)
        while True:
            further = label[label]
            if np.array_equal(further, label):
                break
            label = further
    return label


class Volume:
    """The cells whose middle is inside a closed mesh (positive winding along +z)."""

    NEIGHBOURS = ((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (1, -1, 0),
                  (1, 0, 1), (1, 0, -1), (0, 1, 1), (0, 1, -1))

    def __init__(self, vertices, faces, cell):
        self.cell = cell = float(cell)
        self.low = vertices.min(axis=0) - cell
        self.shape = tuple(int(n) for n in
                           np.ceil((vertices.max(axis=0) - self.low) / cell) + 1)
        nx, ny, nz = self.shape
        # Where the vertical line through the middle of a column crosses the faces; a little
        # beside the middle, where no edge of a drawn model runs.
        beside = cell * np.array([1.234e-4 * math.sqrt(2), 0.987e-4 * math.sqrt(3)])
        t = vertices[faces]
        xy = (t[:, :, :2] - self.low[:2] - beside) / cell - 0.5
        first = np.ceil(xy.min(axis=1)).astype(int).clip(0)
        last = np.floor(xy.max(axis=1)).astype(int).clip(max=[nx - 1, ny - 1])
        size = (last - first + 1).clip(0)
        e1, e2 = xy[:, 1] - xy[:, 0], xy[:, 2] - xy[:, 0]
        twice = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
        todo = np.flatnonzero((size.prod(axis=1) > 0) & (twice != 0))
        crossing = np.zeros(nx * ny * (nz + 1))
        counts = size[todo].prod(axis=1)
        split = np.searchsorted(np.cumsum(counts), np.arange(3e6, counts.sum() + 3e6, 3e6))
        for part in np.split(np.arange(len(todo)), np.unique(split.clip(max=len(todo)))):
            if not len(part):
                continue
            face = np.repeat(todo[part], counts[part])
            k = np.arange(len(face)) - np.repeat(np.cumsum(counts[part]) - counts[part],
                                                 counts[part])
            i = first[face, 0] + k % size[face, 0]
            j = first[face, 1] + k // size[face, 0]
            px, py = i - xy[face, 0, 0], j - xy[face, 0, 1]
            u = (px * e2[face, 1] - py * e2[face, 0]) / twice[face]
            v = (e1[face, 0] * py - e1[face, 1] * px) / twice[face]
            hit = (u >= 0) & (v >= 0) & (u + v <= 1)
            face, i, j, u, v = face[hit], i[hit], j[hit], u[hit], v[hit]
            z = t[face, 0, 2] + u * (t[face, 1, 2] - t[face, 0, 2]) \
                + v * (t[face, 2, 2] - t[face, 0, 2])
            k = np.ceil((z - self.low[2]) / cell - 0.5).astype(int).clip(0, nz)
            crossing += np.bincount((i * ny + j) * (nz + 1) + k,
                                    weights=np.where(twice[face] > 0, -1.0, 1.0),
                                    minlength=len(crossing))
        winding = np.rint(np.cumsum(crossing.reshape(nx, ny, nz + 1), axis=2)[:, :, :nz])
        solid = winding > 0
        self.index = np.argwhere(solid)
        self.points = self.low + (self.index + 0.5) * cell
        self.where = np.full(self.shape, -1, dtype=np.int32)
        self.where[solid] = np.arange(len(self.index))
        self.volume_mm3 = len(self.index) * cell ** 3
        pairs = []
        for d in self.NEIGHBOURS:
            here = tuple(slice(max(0, -s), n - max(0, s)) for s, n in zip(d, self.shape))
            there = tuple(slice(max(0, s), n - max(0, -s)) for s, n in zip(d, self.shape))
            a, b = self.where[here].ravel(), self.where[there].ravel()
            both = (a >= 0) & (b >= 0)
            pairs.append(np.column_stack((a[both], b[both])))
        self.pairs = np.concatenate(pairs)

    def __len__(self):
        return len(self.index)

    def components(self, key):
        """Component of every cell; only cells of the same ``key`` >= 0 are joined."""
        a, b = self.pairs.T
        same = (key[a] == key[b]) & (key[a] >= 0)
        return connected(a[same], b[same], len(self))

    def cells_at(self, points):
        """Cell of each point, or a neighbour of it that is material, or −1."""
        at = np.floor((points - self.low) / self.cell).astype(int)
        out = np.full(len(points), -1)
        for d in sorted(np.ndindex(3, 3, 3), key=lambda d: sum(abs(k - 1) for k in d)):
            left = np.flatnonzero(out < 0)
            if not len(left):
                break
            i = (at[left] + np.array(d) - 1).clip(0, np.array(self.shape) - 1)
            out[left] = self.where[tuple(i.T)]
        return out


# ------------------------------------------------------------------ regions and plans
@dataclass(eq=False)
class Region:
    cells: np.ndarray                     # numbers of cells, sorted
    start: al.Plane
    end: object                           # Plane or None
    family: al.Family
    kind: str
    record: dict = field(default_factory=dict)
    pieces: int = 1                       # connected pieces that share the layers
    cache: dict = field(default_factory=dict)

    @property
    def key(self):
        c = self.cells
        return (len(c), int(c[0]), int(c[-1]), int(c.sum()), self.start, self.end)


@dataclass(eq=False)
class Plan:
    regions: list
    history: list
    feasible: bool = False
    reasons: list = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    blocks: list = field(default_factory=list)    # [(region, first layer, last layer + 1)]
    below: list = field(default_factory=list)     # regions that each region stands on
    orders: list = field(default_factory=list)
    followed: bool = False

    @property
    def price(self):
        return self.metrics.get('price_s', math.inf)

    def describe(self):
        return {'operations': self.history, 'feasible': self.feasible, 'reasons': self.reasons,
                'regions': len(self.regions), 'orders': self.orders, **self.metrics}


class RegionLookup:
    """Which region (number + 1; 0: none) a place of the model belongs to."""

    def __init__(self, low, cell, grid):
        self.low, self.cell, self.grid = low, cell, grid

    @classmethod
    def of(cls, volume, plan):
        grid = np.zeros(volume.shape, dtype=np.int16)
        for k, r in enumerate(plan.regions):
            grid[tuple(volume.index[r.cells].T)] = k + 1
        for _ in range(2):                                  # thin walls and the surface
            grown = grid.copy()
            for axis in range(3):
                for side in (1, -1):
                    grown = np.where(grown == 0, np.roll(grid, side, axis=axis), grown)
            grid = grown
        return cls(volume.low, volume.cell, grid)

    def ids(self, points, start, end):
        """Near a boundary one cell of the grid is in two regions: look a cell further inside."""
        points = points.copy()
        if start != al.BED:
            points[:, 2] += np.maximum(self.cell - start.above(points), 0.0)
        if end is not None:
            over = np.maximum(self.cell + end.above(points), 0.0)
            if start != al.BED:
                over = np.minimum(over, np.maximum(start.above(points), 0.0) / 2)
            points[:, 2] -= over
        at = np.floor((points - self.low) / self.cell).astype(int)
        return self.grid[tuple(at.clip(0, np.array(self.grid.shape) - 1).T)]


class Problem:
    """One model on the plate."""

    def __init__(self, vertices, faces, samples, machine, layers=None, policy=None, speeds=None):
        self.layer_policy = al.LayerPolicy() if layers is None else layers
        self.policy = RegionPolicy() if policy is None else policy
        self.samples, self.machine = samples, machine
        box = np.ptp(vertices, axis=0).prod()
        cell = max(self.policy.min_cell_mm, (box / self.policy.grid_cells) ** (1 / 3))
        self.volume = Volume(vertices, faces, cell)
        inside = samples.points - 0.7 * cell * samples.normals
        self.sample_cell = self.volume.cells_at(inside)
        self.vertices = vertices
        self.extrude, self.travel, self.plate = speeds or (20.0, 100.0, 10.0)
        self._plans = {}

    # -- regions
    def sample_mask(self, region):
        if 'samples' not in region.cache:
            member = np.zeros(len(self.volume) + 1, dtype=bool)
            member[region.cells] = True
            region.cache['samples'] = member[self.sample_cell]    # −1: the last, False
        return region.cache['samples']

    def root(self, kind):
        everything = np.arange(len(self.volume))
        region = Region(everything, al.BED, None, al.Family.level(), kind, {'leans': False})
        if kind == ADAPTIVE:
            region.cache['samples'] = np.ones(len(self.samples.points), dtype=bool)
            self.own(region, [], [])
            region.kind = ADAPTIVE
        return region

    def own(self, region, regions, below):
        """Plan the directions of a region for itself."""
        if region.key not in self._plans:
            under = np.zeros(len(self.samples.points), dtype=bool)
            todo = list(below)
            seen = set()
            while todo:                                     # everything it stands on
                k = todo.pop()
                if k not in seen:
                    seen.add(k)
                    under |= self.sample_mask(regions[k])
                    todo += regions[k].cache.get('below', [])
            mine = self.sample_mask(region)
            if np.count_nonzero(mine) < 50:
                planner = None
            else:
                planner = al.Planner(self.samples, self.machine, self.layer_policy, mine, under,
                                     region.start, region.end)
            self._plans[region.key] = (region.family, {'leans': region.family.leans}) \
                if planner is None else planner.plan()
        region.family, region.record = self._plans[region.key]
        region.kind = OWN

    def layers(self, region):
        """The layers of a region (``TrialLayer``)."""
        if 'layers' not in region.cache or region.cache['family'] is not region.family:
            family, step = region.family, self.layer_policy.step_mm
            bed = region.start == al.BED
            low = step if bed else float(region.start.z(family.axis))
            if region.end is not None:
                high = float(region.end.z(family.axis))
            else:
                high = al.top_of(family, self.region_points(region))
            planes = family.planes(low, max(high, low + 1e-6), step)
            if not bed:
                planes[0] = region.start
            if region.end is not None:
                planes[-1] = region.end
            if bed:
                planes = [al.BED] + planes
                if high <= low + 1e-6:
                    planes = planes[:2]
            region.cache.update(layers=al.layers_of(planes, family.axis), family=family)
            for name in ('sample_layer', 'slabs', 'heights'):
                region.cache.pop(name, None)
        return region.cache['layers']

    def region_points(self, region):
        mask = self.sample_mask(region)
        points = [self.samples.points[mask]]
        if len(region.cells) == len(self.volume):
            points.append(self.vertices)
        if not len(points[0]):
            points.append(self.volume.points[region.cells])
        return np.concatenate(points)

    def sample_layer(self, region):
        """(points, layer of each) of the samples of a region."""
        layers = self.layers(region)
        if 'sample_layer' not in region.cache:
            points = self.samples.points[self.sample_mask(region)]
            if not len(points):
                points = self.volume.points[region.cells]
            s = region.family.coordinate(points)
            tops = np.array([float(l.upper.z(region.family.axis)) for l in layers])
            region.cache['sample_layer'] = (points, np.searchsorted(tops, s - 1e-9).clip(
                max=len(layers) - 1))
        return region.cache['sample_layer']

    def slabs(self, region):
        """The islands of a region by height: ``{'low', 'step', 'centres': [(n, 3) array]}``."""
        self.layers(region)
        if 'slabs' not in region.cache:
            v = self.volume
            points = v.points[region.cells]
            s = region.family.coordinate(points)
            low, step = float(s.min()) - 1e-9, v.cell
            number = np.floor((s - low) / step).astype(int)
            key = np.full(len(v), -1)
            key[region.cells] = number
            label = v.components(key)[region.cells]
            _, inverse, count = np.unique(label, return_inverse=True, return_counts=True)
            centre = np.column_stack([np.bincount(inverse, weights=points[:, k]) / count
                                      for k in range(3)])
            slab = np.zeros(len(count), dtype=int)
            slab[inverse] = number
            big = count >= 4
            region.cache['slabs'] = found = {
                'low': low, 'step': step,
                'centres': [centre[big & (slab == j)] for j in range(number.max() + 1)]}
            # How far apart the islands are, where there is more than one.
            found['apart'] = []
            at = np.argsort(inverse, kind='stable')
            first = np.cumsum(count) - count
            for j in range(number.max() + 1):
                names = np.flatnonzero(big & (slab == j))
                parts = [points[at[first[c]:first[c] + count[c]]][::max(1, count[c] // 300), :2]
                         for c in names[:20]]
                gaps = [float(np.linalg.norm(a[:, None] - b[None], axis=2).min())
                        for i, a in enumerate(parts) for b in parts[:i]]
                found['apart'].append(min(gaps, default=0.0) - v.cell)
        return region.cache['slabs']

    def events(self, region):
        """Heights on the axis where the islands of a region split or merge, best first; after
        each the nearest height at which the head has room between the separate islands."""
        slabs = self.slabs(region)
        counts = np.array([len(c) for c in slabs['centres']])
        apart, room = np.array(slabs['apart']), self.machine.head_clearance + 2.0
        out = []
        need = max(2, math.ceil(self.policy.min_region_height_mm / slabs['step']))
        for j in range(need, len(counts) - need):
            before, after = np.median(counts[max(0, j - 3):j]), np.median(counts[j:j + 3])
            if before == after or counts[j] == counts[j - 1]:
                continue
            # A slab away from the event, towards the side of the separate pieces.
            at = j + 1 if after > before else j - 1
            run = min(j, len(counts) - j) * slabs['step']
            free = [i for i in range(need, len(counts) - need) if apart[i] >= room
                    and counts[i] >= 2 and (i >= at if after > before else i <= at)]
            wide = (min(free) if after > before else max(free) + 1) if free else at
            out.append((abs(after - before) * math.sqrt(run), at, wide))
        out.sort(reverse=True)
        chosen = []
        for _, at, wide in out:
            for j in (at, wide):
                h = float(slabs['low'] + j * slabs['step'])
                if all(abs(h - k) > 3.0 for k in chosen):
                    chosen.append(h)
        return chosen

    def split(self, region, height):
        """The regions that a region falls into at one of its planes, or a reason."""
        v, p = self.volume, self.policy
        plane = region.family.plane(height)
        side = (plane.above(v.points[region.cells]) >= 0).astype(int)
        if side.min() == side.max():
            return NO_SEPARATION
        key = np.full(len(v), -1)
        key[region.cells] = side
        label = v.components(key)
        # What a cell stands on counts for a piece, at the cut or on the bed and below.
        a, b = v.pairs.T
        upwards = v.index[b, 2] != v.index[a, 2]
        a, b = a[upwards], b[upwards]
        low, high = np.where(v.index[a, 2] < v.index[b, 2], (a, b), (b, a))
        out = []
        for part in (0, 1):
            cells = region.cells[side == part]
            names, inverse, count = np.unique(label[cells], return_inverse=True,
                                              return_counts=True)
            number = np.full(len(v), -1)
            number[cells] = inverse
            if part:
                rests = number[high[(number[high] >= 0) & (key[low] == 0)]]
                held = np.bincount(rests, minlength=len(names)) > 0
            elif region.start == al.BED:
                held = np.zeros(len(names), dtype=bool)
                held[np.unique(inverse[v.points[cells, 2] < v.cell])] = True
            else:
                under = number[high[(number[high] >= 0) & (number[low] < 0)
                                    & (key[low] < 0)]]
                held = np.bincount(under, minlength=len(names)) > 0
            middle = np.column_stack([np.bincount(inverse, weights=v.points[cells, k]) / count
                                      for k in (0, 1)])
            big = held & (count * v.cell ** 3 >= p.min_region_mm3)
            if not big.any():
                big = count == count.max()
            keep = np.flatnonzero(big)
            keep = keep[np.argsort(-count[keep], kind='stable')][:p.regions_per_split]
            near = keep[np.linalg.norm(middle[:, None] - middle[None, keep], axis=2)
                        .argmin(axis=1)]
            near[keep] = keep
            for k in keep:
                mine = near == k
                out.append(Region(cells[mine[inverse]], plane if part else region.start,
                                  region.end if part else plane, region.family, INHERITED,
                                  dict(region.record), int(mine.sum())))
        return out

    # -- plans
    def stands_on(self, regions):
        """(for every region the regions it stands on, contact area by pair)."""
        v = self.volume
        of = np.full(len(v), -1)
        for k, r in enumerate(regions):
            of[r.cells] = k
        a, b = v.pairs.T
        straight = (np.abs(v.index[a] - v.index[b]).sum(axis=1) == 1) & \
            (v.index[a, 2] != v.index[b, 2])
        low, high = of[a[straight]], of[b[straight]]        # (0, 0, 1): b is above
        n = len(regions)
        count = np.bincount(low * n + high, minlength=n * n).reshape(n, n) * v.cell ** 2
        below = [[j for j in range(n) if j != k and count[j, k] > count[k, j]
                  and regions[j].end is not None and regions[j].end == regions[k].start]
                 for k in range(n)]
        for k, r in enumerate(regions):
            r.cache['below'] = below[k]
        return below, count

    def evaluate(self, plan):
        """Fill in whether a plan is feasible, why not, and its price."""
        v, p, lp = self.volume, self.policy, self.layer_policy
        regions, reasons = plan.regions, []
        hits = np.bincount(np.concatenate([r.cells for r in regions]), minlength=len(v))
        if hits.min() != 1 or hits.max() != 1:
            plan.feasible, plan.reasons = False, [COVERAGE]
            return plan
        below, contact = self.stands_on(regions)
        plan.below = below
        for k, r in enumerate(regions):
            points = v.points[r.cells]
            out = (r.start.above(points) < -2 * v.cell).any() if r.start != al.BED else False
            out |= (r.end.above(points) > 2 * v.cell).any() if r.end is not None else False
            if out:
                reasons.append(COVERAGE)
            if r.start == al.BED:
                continue
            if sum(contact[j, k] for j in below[k]) < p.min_contact_mm2:
                reasons.append(INTERFACE)
        over = travel = 0.0
        thin, thick = math.inf, 0.0
        for r in regions:
            over += al.overhang_mm2(self.samples, self.sample_mask(r), r.family, lp)
            points, number = self.sample_layer(r)
            layers = self.layers(r)
            upper = np.array([(l.upper.height, l.upper.gx, l.upper.gy) for l in layers])[number]
            lower = np.array([(l.lower.height, l.lower.gx, l.lower.gy) for l in layers])[number]
            cosine = np.array([l.lower.normal @ l.upper.normal for l in layers])[number]
            rise = upper[:, 0] - lower[:, 0] + ((upper[:, 1:] - lower[:, 1:])
                                                * points[:, :2]).sum(axis=1)
            gap = rise / np.sqrt(1.0 + (lower[:, 1:] ** 2).sum(axis=1)) / cosine
            thin, thick = min(thin, float(gap.min())), max(thick, float(gap.max()))
            travel += self._travel_mm(r)
        if thin < lp.min_gap_ratio * lp.step_mm - 1e-6 or \
                thick > (2 - lp.min_gap_ratio) * lp.step_mm + 1e-6:
            reasons.append(THICKNESS)
        plan.metrics = {'overhang_mm2': over, 'thickness_mm': [thin, thick],
                        'layers': sum(len(self.layers(r)) for r in regions),
                        'region_list': [self.describe(r, below[k], contact, k)
                                        for k, r in enumerate(regions)]}
        plan.reasons = sorted(set(reasons))
        plan.feasible = False
        if reasons:
            return plan
        best = None
        for ahead in p.ahead_mm if len(regions) > 1 else (0.0,):
            order = self.order(plan, ahead)
            if order['reason'] is None:
                seconds = (travel + order['between_mm']) / self.travel + order['plate_s']
                order['extra_time_s'] = seconds
                order['price_s'] = seconds + p.support_s_per_mm2 * over \
                    + p.turn_s_per_deg * order['turned_deg'] \
                    + p.region_change_s * order['region_changes']
                if best is None or order['price_s'] < best['price_s']:
                    best = order
            plan.orders.append({k: x for k, x in order.items() if k != 'blocks'})
        if best is None:
            plan.reasons = sorted({o['reason'] for o in plan.orders})
            return plan
        plan.blocks, plan.feasible = best['blocks'], True
        plan.metrics.update({k: x for k, x in best.items() if k not in ('blocks', 'reason')},
                            travel_mm=travel + best['between_mm'])
        return plan

    def describe(self, r, below, contact, k):
        f = r.family
        tilts = np.degrees(np.arctan(np.linalg.norm(f.slopes, axis=1)))
        return {'kind': r.kind, 'pieces': r.pieces, 'cells_mm3': len(r.cells) * self.volume.cell ** 3,
                'start': r.start.to_json(), 'end': None if r.end is None else r.end.to_json(),
                'pivot_xy_mm': f.axis.tolist(), 'layers': len(self.layers(r)),
                'max_tilt_deg': float(tilts.max()), 'stands_on': list(below),
                'contact_mm2': float(sum(contact[j, k] for j in below)),
                'overhang_mm2': al.overhang_mm2(self.samples, self.sample_mask(r), f,
                                                self.layer_policy)}

    def _travel_mm(self, region):
        """Between the islands of its layers: once for the perimeters and once for the infill."""
        slabs = self.slabs(region)
        tours = []
        for c in slabs['centres']:
            length, left = 0.0, list(range(len(c)))
            at = left.pop(0) if left else None
            while left:
                d = np.linalg.norm(c[left] - c[at], axis=1)
                k = int(d.argmin())
                length += float(d[k])
                at = left.pop(k)
            tours.append(length)
        top = np.array([float(l.upper.z(region.family.axis)) for l in self.layers(region)])
        slab = np.floor((top - slabs['low']) / slabs['step']).astype(int).clip(0, len(tours) - 1)
        return 2.0 * float(np.array(tours)[slab].sum())

    def order(self, plan, ahead):
        """Build order in which a region may be ``ahead`` mm higher than the others (None: until
        it is finished), and whether the machine can follow it."""
        regions, n = plan.regions, len(plan.regions)
        layers = [self.layers(r) for r in regions]
        middle = [self.volume.points[r.cells].mean(axis=0) for r in regions]
        height = [np.array([float(l.upper.z(m)) for l in ls]) for ls, m in zip(layers, middle)]
        done, at, blocks = [0] * n, None, []
        out = {'ahead_mm': ahead, 'reason': None, 'blocks': blocks}
        while any(done[k] < len(layers[k]) for k in range(n)):
            ready = [k for k in range(n) if done[k] < len(layers[k])
                     and all(done[j] == len(layers[j]) for j in plan.below[k])]
            if not ready:
                return {**out, 'reason': ORDER}
            low = min(height[k][done[k]] for k in ready)
            k = min((k for k in ready if height[k][done[k]] <= low + 1e-6),
                    key=lambda k: 0.0 if at is None else float(np.linalg.norm(middle[k]
                                                                              - middle[at])))
            others = [height[j][done[j]] for j in ready if j != k]
            first = done[k]
            if ahead is None or not others:
                done[k] = len(layers[k])
            else:
                done[k] = max(first + 1, int(np.searchsorted(height[k], min(others) + ahead,
                                                             side='right')))
            blocks.append((k, first, done[k]))
            at = k
        # The way between them, then the clearance at the ends of blocks.
        between = plate = turned = 0.0
        changes, last = 0, None
        for k, first, stop in blocks:
            normals = [l.upper.normal for l in layers[k][first:stop]]
            chain = ([last[1]] if last else []) + normals
            angle = [float(np.degrees(np.arccos(np.clip(a @ b, -1, 1))))
                     for a, b in zip(chain, chain[1:])]
            turned += sum(angle)
            lift = [self.layer_policy.lift_mm if a > 1e-9 else self.layer_policy.hop_mm
                    for a in angle]
            if last and last[0] != k:
                changes += 1
                between += float(np.linalg.norm((middle[k] - middle[last[0]])[:2]))
                lift[0] = self.layer_policy.lift_mm
                lift[0] += abs(height[k][first] - last[2]) / 2
            plate += sum(2 * x for x in lift) / self.plate
            plate += sum(math.tan(math.radians(a)) * 200.0 for a in angle) / self.plate
            last = (k, normals[-1], height[k][stop - 1])
        out.update(between_mm=between, plate_s=plate, turned_deg=turned, region_changes=changes,
                   blocks_count=len(blocks))
        state = [0] * n
        looks = []
        for k, first, stop in blocks:
            looks += [(k, at, tuple(state)) for at in range(first, stop, 10)]
            looks.append((k, stop - 1, tuple(state)))
            state[k] = stop
        pick = np.unique(np.linspace(0, len(looks) - 1,
                                     min(len(looks), self.policy.order_checks)).astype(int))
        for i in pick:
            k, layer, progress = looks[i]
            reason = self.clear(regions, k, layer, progress)
            if reason is not None:
                return {**out, 'reason': reason, 'at': {'region': k, 'layer': layer}}
        return out

    def clear(self, regions, k, layer, progress):
        """Why a layer of region ``k`` cannot be printed when so many layers of each region are
        there; None if it can."""
        plane = self.layers(regions[k])[layer].upper
        for j, region in enumerate(regions):
            points, number = self.sample_layer(region)
            count = layer if j == k else progress[j]
            if not count:
                continue
            # Cells at a leaning boundary reach a little over it; the layers do not.
            there = points[number < count]
            there = there[self.layers(region)[count - 1].upper.above(there) <= 1e-6]
            if not len(there):
                continue
            above = there[plane.above(there) > 0.02]
            if not len(above):
                continue
            own, at = self.sample_layer(regions[k])
            near = own[np.abs(at - layer) <= 3]
            if not len(near):
                continue
            near = near - plane.above(near)[:, None] * plane.normal
            if self.machine.layer(plane, near)['status'] != 'OK':
                return 'MACHINE'
            if self.machine.head_gap(plane, near, above[::max(1, len(above) // 500)]) \
                    < self.machine.head_clearance:
                return OWN_MATERIAL if j == k else DEPOSITED
        return None

    # -- operations
    def children(self, plan):
        """(operation, plan or the reason why there is none)."""
        cuts = []
        for k, r in enumerate(plan.regions):
            for rank, h in enumerate(self.events(r)[:self.policy.splits]):
                cuts.append((rank, -len(r.cells), k, h))
        for _, _, k, h in sorted(cuts)[:self.policy.splits]:
            r = plan.regions[k]
            op = {'op': SPLIT, 'region': k, 'plane': r.family.plane(h).to_json()}
            parts = self.split(r, h)
            if isinstance(parts, str):
                yield op, parts
                continue
            rest = plan.regions[:k] + plan.regions[k + 1:]
            op['into'] = len(parts)
            yield op, Plan(rest + parts, plan.history + [op])
            own = [Region(x.cells, x.start, x.end, x.family, x.kind, dict(x.record), x.pieces)
                   for x in parts]
            regions = rest + own
            below, _ = self.stands_on(regions)
            for x in own:
                self.own(x, regions, below[regions.index(x)])
            if any(x.record.get('leans') for x in own):
                again = {'op': REORIENT, 'regions': [regions.index(x) for x in own]}
                yield again, Plan(regions, plan.history + [op, again])
        order = sorted(range(len(plan.regions)),
                       key=lambda k: -al.overhang_mm2(
                           self.samples, self.sample_mask(plan.regions[k]),
                           plan.regions[k].family, self.layer_policy))
        for k in order[:2]:
            r = plan.regions[k]
            if len(plan.regions) == 1 or r.kind == OWN:
                continue
            new = Region(r.cells, r.start, r.end, r.family, r.kind, dict(r.record), r.pieces)
            regions = plan.regions[:k] + [new] + plan.regions[k + 1:]
            below, _ = self.stands_on(regions)
            self.own(new, regions, below[k])
            op = {'op': REORIENT, 'regions': [k]}
            if np.array_equal(new.family.slopes, r.family.slopes) or \
                    not (new.family.leans or r.family.leans):
                continue                                    # nothing changed
            yield op, Plan(regions, plan.history + [op])
        pairs = [(float(np.linalg.norm(self.volume.points[a.cells].mean(axis=0)
                                       - self.volume.points[b.cells].mean(axis=0))), i, j)
                 for i, a in enumerate(plan.regions) for j, b in enumerate(plan.regions)
                 if i < j and a.start == b.start and a.end == b.end]
        for _, i, j in sorted(pairs)[:1]:
            a, b = plan.regions[i], plan.regions[j]
            one = Region(np.sort(np.concatenate((a.cells, b.cells))), a.start, a.end, a.family,
                         INHERITED, {}, a.pieces + b.pieces)
            regions = [r for k, r in enumerate(plan.regions) if k not in (i, j)] + [one]
            below, _ = self.stands_on(regions)
            self.own(one, regions, below[-1])
            op = {'op': MERGE, 'regions': [i, j]}
            yield op, Plan(regions, plan.history + [op])


def search(problem, say=None):
    """The beam search. ``{'best', 'planar', 'adaptive', 'log', 'ranking'}``; ``log`` has every
    plan that was looked at, with the reason why it was refused."""
    p = problem.policy
    log, known = [], []

    def look(op, plan, level):
        if isinstance(plan, str):
            log.append({'level': level, **op, 'feasible': False, 'reasons': [plan]})
            return None
        problem.evaluate(plan)
        log.append({'level': level, **op, **plan.describe()})
        if say is not None:
            say(f'{level}. szint, {op["op"]}: {len(plan.regions)} régió, '
                + (f'ár {plan.price:.0f}, támasz nélkül {plan.metrics["overhang_mm2"]:.0f} mm², '
                   f'üresjárat {plan.metrics["travel_mm"] / 1000:.0f} m, '
                   f'fordulás {plan.metrics["turned_deg"]:.0f}°, '
                   f'váltás {plan.metrics["region_changes"]}'
                   if plan.feasible else '/'.join(plan.reasons)))
        if plan.feasible:
            known.append(plan)
        return plan

    planar = look({'op': KEEP}, Plan([problem.root(LEVEL)], [{'op': KEEP, 'root': LEVEL}]), 0)
    adaptive = Plan([problem.root(ADAPTIVE)], [{'op': KEEP, 'root': ADAPTIVE}])
    if adaptive.regions[0].family.leans:
        look({'op': KEEP}, adaptive, 0)
    else:
        adaptive = planar
    beam = sorted(known, key=lambda c: c.price)[:p.beam]
    back = level = 0
    while beam and level < p.levels + back:
        level += 1
        born = []
        for plan in beam:
            plan.followed = True
            log.append({'level': level, 'op': KEEP, 'operations': plan.history,
                        'price_s': plan.price, 'feasible': True, 'reasons': []})
            for op, child in problem.children(plan):
                child = look(op, child, level)
                if child is not None and child.feasible:
                    born.append(child)
        beam = sorted(born, key=lambda c: c.price)[:p.beam]
        left = [c for c in sorted(known, key=lambda c: c.price) if not c.followed]
        worse = not born or born and min(c.price for c in born) >= min(c.price for c in known
                                                                       if c not in born)
        if worse and left and back < p.backtracks and (not beam or level >= p.levels):
            back += 1
            log.append({'level': level, 'op': BACKTRACK, 'operations': left[0].history,
                        'price_s': left[0].price, 'feasible': True, 'reasons': []})
            beam = left[:1]
    ranking = sorted(known, key=lambda c: c.price)
    return {'best': ranking[0] if ranking else None, 'planar': planar, 'adaptive': adaptive,
            'ranking': ranking, 'log': log}


def verdict(summary, volume_mm3, *, hanging_limit_mm2=1.0, coverage=0.98):
    """Reasons why a plan whose toolpath was made and checked cannot be accepted; [] if it can.
    ``summary``: of ``layer_toolpath.Stack``; ``volume_mm3``: of the model, None if its surface
    does not close (then ``VOLUME_UNKNOWN`` instead of a coverage judgement)."""
    out = []
    if summary['layers_unresolved']:
        out.append('UNRESOLVED_SECTIONS')
    if volume_mm3 is None:
        # A surface that does not close has no volume to compare the sections with: the
        # coverage is unknown, which is not the same as a coverage proven wrong.
        out.append(VOLUME_UNKNOWN)
    elif summary['section_volume_cm3'] * 1000.0 < coverage * volume_mm3 or \
            summary['section_volume_cm3'] * 1000.0 > volume_mm3 / coverage:
        out.append(COVERAGE)
    if summary['lost_islands']:
        out.append('FEATURES_THINNER_THAN_THE_BEAD')
    if summary['thickness_out_of_range']:
        out.append(THICKNESS)
    if summary['floating_islands'] or summary['hanging_mm2'] > hanging_limit_mm2:
        out.append('SUPPORT_NEEDED')
    if summary['machine_infeasible']:
        out.append('MACHINE')
    if summary['transitions_bad']:
        out.append('TRANSITION')
    if summary['stability_min_mm'] is None or summary['stability_min_mm'] <= 0:
        out.append('UNSTABLE')
    return out
