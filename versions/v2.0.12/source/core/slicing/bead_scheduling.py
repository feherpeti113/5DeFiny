"""SLICE-TRIAL-02 extension: the islands of every layer as bead groups, deposited when they are ready.

Hierarchy. A plan of ``region_slicing`` (or the whole model as one region) has regions, every one
with its own layers. Here a region may get its own local height (``local_layers``): every layer
as thick as the worst staircase of the uniform layers of that region allows (at least
``staircase_floor_mm``), between
``min_gap_ratio`` and 2 − ``min_gap_ratio`` times the step, with a boundary on every flat face. A
layer of a region falls into islands; one island of one layer is a *unit*, deposited in one
visit. Its bead groups: the perimeter group (all its loops, seams by MATH-07) and the infill
group. The infill group chooses its direction and lateral offset (``Scheduler._infill``): the
direction and offset of the infill under it, the same direction half a line beside, or the
crossing direction; the one whose beads lie most on the beads under them is taken, and the
direction changes at least every ``same_direction_max`` layers of a chain. Lines lie on one grid
of the whole model (MATH-05 ``ScanRegion``), so beads can stand on beads.

Dependencies (``dependencies``): backwards, from every unit to the material under it, in an order
in which everything lower comes first: SUPPORT where it touches the unit, SHADOW where there is a
gap (the head could not reach below it later), ORDER around layers whose section is UNRESOLVED or
EMPTY, LEARNED when a backtrack found that a unit must come first.

Schedule (``Scheduler``): forwards. A unit is ready when its parents are there. A unit may stand
higher than an unfinished neighbour by ``ahead`` mm at most (bounded local advance), next to the
nozzle not at all, under the head at most what the head leaves free (``Reach``, from the machine
model). Among the allowed units the cheapest is taken: travel, lift and turn of the plate. Before
it is kept the machine is asked (``BeadStack.check``): the layer, the head against everything
deposited, the way to it. If the head meets material that was deposited too early, the schedule
goes back to before that material (BACKTRACK), learns that the unit comes first, and goes on; at
most ``backtracks`` times. The bound ``ahead`` is chosen by a dry run of every value of
``BeadPolicy.ahead_mm`` (estimated seconds).

Recorded for every unit: KEEP (next unit of the same chain), MERGE (next island of the same layer,
in the same visit), SWITCH (elsewhere, with travel and lift), ADVANCE (at least its own thickness
above the lowest unit not yet deposited; ``advance_mm`` how far, ``over_neighbour_mm`` how far
above the tip plane of an unfinished unit under the head); for the schedule the SPLIT points whose
branches went on separately, the merges, and the BACKTRACKs.

The judge (``BeadStack``) is ``layer_toolpath.Stack`` for units (what hangs, branches, mass,
machine) and measures every stretch of a bead that is not on beads below: a bridge between two
supports, or a free end.

Nothing here is a machine command; times assume constant speeds; physical status NOT_QUALIFIED.
"""
from __future__ import annotations

import heapq
import math
from collections import Counter, deque
from dataclasses import asdict, dataclass, field

import numpy as np

from . import adaptive_layers as al
from . import geometry_knowledge as gk
from . import layer_toolpath as lt
from . import planar_infill
from . import reference_layer_sequence as rls
from . import seam_selection

VERSION = 'BEAD_GROUP_SCHEDULING_V1'
SUPPORT, SHADOW, ORDER, LEARNED = 'SUPPORT', 'SHADOW', 'ORDER', 'LEARNED'
KEEP, MERGE, SWITCH, ADVANCE, SPLIT, BACKTRACK, FORCED = (
    'KEEP', 'MERGE', 'SWITCH', 'ADVANCE', 'SPLIT', 'BACKTRACK', 'FORCED')
PLAIN, HOP, LIFT = 'PLAIN', 'HOP', 'LIFT'
NOZZLE, HEAD, FAR = 2, 1, 0


@dataclass(frozen=True)
class BeadPolicy:
    local_height: bool = True
    staircase_floor_mm: float = 0.01      # assumed: a staircase below this is not counted
    flat_deg: float = 3.0                 # flatter faces are boundaries of layers
    min_flat_mm2: float = 1.0
    grid_mm: float = 0.01
    same_direction_max: int = 4           # layers of a chain with infill in one direction
    max_bridge_mm: float = 5.0            # assumed: longest stretch of a bead over nothing
    ahead_mm: tuple = (0.0, 2.0, 4.0, 40.0)
    margin_mm: float = 1.0                # beyond what the profile asks between head and material
    backtracks: int = 3
    snapshot_every: int = 20
    snapshots: int = 8
    lift_retry: float = 2.0

    def to_json(self):
        return {'version': VERSION, **asdict(self)}

    def sha256(self):
        return gk.parameters_sha256(self.to_json())


# ------------------------------------------------------------------ local height
def _surface(problem, region, policy):
    """(axis coordinate, |cos| between surface and layer normal, flat?) of the samples of a region
    that are not on the bed."""
    mask = problem.sample_mask(region)
    points, normals = problem.samples.points[mask], problem.samples.normals[mask]
    keep = ~((points[:, 2] < 0.1) & (normals[:, 2] < -0.5))
    points, normals = points[keep], normals[keep]
    family = region.family
    s = family.coordinate(points) if len(points) else np.zeros(0)
    g = np.asarray(family.slope(s)).reshape(-1, 2)
    up = np.column_stack((-g, np.ones(len(g)))) / np.sqrt(1.0 + (g * g).sum(axis=1))[:, None]
    c = np.abs((normals * up).sum(axis=1))
    return s, c, c >= math.cos(math.radians(policy.flat_deg))


def _segment(a, b, grid, way, count, t_lo, t_hi):
    """Boundaries from ``a`` to ``b``: about one layer per unit of ``count``, every layer between
    ``t_lo`` and ``t_hi`` along the normal (``way``)."""
    (wa, wb), (ca, cb) = np.interp([a, b], grid, way), np.interp([a, b], grid, count)
    length = wb - wa
    n_min = max(1, math.ceil(length / t_hi - 1e-9))
    n_max = max(n_min, math.floor(length / t_lo + 1e-9))
    n = min(max(math.ceil(cb - ca - 1e-9), n_min), n_max)
    k = np.arange(n + 1) / n
    dense = np.interp(ca + (cb - ca) * k, count, grid)
    even = np.interp(wa + length * k, way, grid)
    for blend in (0.0, 0.25, 0.5, 0.75, 1.0):
        at = (1.0 - blend) * dense + blend * even
        at[0], at[-1] = a, b
        t = np.diff(np.interp(at, grid, way))
        if t.min() >= t_lo - 1e-9 and t.max() <= t_hi + 1e-9:
            return at.tolist()
    at = even.copy()
    at[0], at[-1] = a, b
    return at.tolist()


def local_layers(problem, region, settings, policy=None):
    """(``TrialLayer`` list, record) of a region with layers of their own height.

    Target staircase: the worst one the uniform layers of the region have, step × the largest
    |cos| of a side face against the layer, but at least ``staircase_floor_mm`` (walls that are
    vertical up to the noise of the mesh would else make that noise the target). Where the side
    faces are steeper a layer may be thicker, up to (2 − ``min_gap_ratio``) × step and the bead
    width; never thinner than ``min_gap_ratio`` × step. Flat faces (within ``flat_deg``) are
    boundaries of layers."""
    policy = BeadPolicy() if policy is None else policy
    lp = problem.layer_policy
    family, step = region.family, lp.step_mm
    t_lo = lp.min_gap_ratio * step
    t_hi = min((2.0 - lp.min_gap_ratio) * step, settings.width_mm)
    bed = region.start == al.BED
    low = step if bed else float(region.start.z(family.axis))
    high = float(region.end.z(family.axis)) if region.end is not None else \
        al.top_of(family, problem.region_points(region))
    s, c, flat = _surface(problem, region, policy)
    side = ~flat
    target = step * float(c[side].max()) if side.any() else step
    target = max(target, policy.staircase_floor_mm)
    record = {'target_staircase_mm': target, 'thickness_range_mm': [t_lo, t_hi],
              'low_mm': low, 'high_mm': high}
    if high - low < t_lo or not policy.local_height:
        layers = problem.layers(region)
        record.update(uniform=True, layers=len(layers))
        return layers, record
    n = int(math.ceil((high - low) / policy.grid_mm)) + 1
    grid = np.linspace(low, high, max(n, 2))
    d = float(grid[1] - grid[0])
    worst = np.zeros(len(grid))
    pick = side & (s > low - t_hi) & (s < high + t_hi)
    np.maximum.at(worst, np.clip(np.rint((s[pick] - low) / d).astype(int), 0, len(grid) - 1),
                  c[pick])
    window = worst.copy()
    for k in range(1, int(math.ceil(t_hi / d)) + 1):          # every face a layer can reach
        window[k:] = np.maximum(window[k:], worst[:-k])
        window[:-k] = np.maximum(window[:-k], worst[k:])
    allowed = np.clip(np.where(window > 1e-9, target / np.maximum(window, 1e-9), t_hi), t_lo,
                      t_hi)                         # no slanted face within reach: no staircase
    g = np.asarray(family.slope(grid)).reshape(-1, 2)
    rate = 1.0 / np.sqrt(1.0 + (g * g).sum(axis=1))
    way = np.concatenate(([0.0], np.cumsum(np.diff(grid) * (rate[1:] + rate[:-1]) / 2)))
    dens = rate / allowed
    count = np.concatenate(([0.0], np.cumsum(np.diff(grid) * (dens[1:] + dens[:-1]) / 2)))
    keys = []
    fs = np.sort(s[flat & (s > low) & (s < high)])
    if len(fs):
        for part in np.split(fs, np.flatnonzero(np.diff(fs) > 2 * d) + 1):
            if len(part) * problem.samples.area >= policy.min_flat_mm2:
                keys.append(float(np.median(part)))
    bounds, end = [low], float(way[-1])
    for k in keys:
        here = float(np.interp(k, grid, way))
        if here - float(np.interp(bounds[-1], grid, way)) >= t_lo and end - here >= t_lo:
            bounds.append(k)
    bounds.append(high)
    at = [low]
    for a, b in zip(bounds, bounds[1:]):
        at += _segment(a, b, grid, way, count, t_lo, t_hi)[1:]
    planes = [family.plane(h) for h in at]
    if not bed:
        planes[0] = region.start
    if region.end is not None:
        planes[-1] = region.end
    if bed:
        planes = [al.BED] + planes
    layers = al.layers_of(planes, family.axis)
    t = np.array([l.nominal_mm for l in layers])
    record.update(uniform=False, layers=len(layers), flat_faces_mm=bounds[1:-1],
                  flat_faces_found=len(keys), thickness_min_mm=float(t.min()),
                  thickness_max_mm=float(t.max()), thickness_mean_mm=float(t.mean()))
    return layers, record


def staircase(problem, region, layers, policy=None):
    """Staircase of layers on the side faces of a region: thickness × |cos| (mm), largest and
    mean over the area."""
    s, c, flat = _surface(problem, region, BeadPolicy() if policy is None else policy)
    s, c = s[~flat], c[~flat]
    if not len(s) or not layers:
        return {'max_mm': 0.0, 'mean_mm': 0.0}
    tops = np.array([float(l.upper.z(region.family.axis)) for l in layers])
    k = np.searchsorted(tops, s - 1e-9).clip(max=len(layers) - 1)
    cusp = np.array([l.nominal_mm for l in layers])[k] * c
    return {'max_mm': float(cusp.max()), 'mean_mm': float(cusp.mean())}


# ------------------------------------------------------------------ units
@dataclass(eq=False)
class Unit:
    id: int
    region: int
    layer: object
    island: int                           # −1: a layer without islands
    geometry: dict
    across: float = 0.0                   # thickness of UNRESOLVED layers right under it
    hull: object = None                   # plate frame, on the upper plane
    rings: list = field(default_factory=list)       # plate xy
    low: object = None
    high: object = None
    top: float = 0.0
    centre: object = None
    parents: dict = field(default_factory=dict)     # id -> [kind, mm²]
    children: list = field(default_factory=list)

    @property
    def ok(self):
        return self.geometry['status'] == lt.OK

    @property
    def first(self):
        return self.layer.lower == al.BED

    def to_json(self):
        return {'unit': self.id, 'region': self.region, 'layer': self.layer.index,
                'island': self.island, 'status': self.geometry['status'], 'top_mm': self.top,
                'area_mm2': self.geometry['islands'][0]['area_mm2'] if self.ok else 0.0,
                'parents': [[p, k, round(a, 3)] for p, (k, a) in sorted(self.parents.items())]}


def _island(geometry, i):
    rings = [r for r, o in zip(geometry['rings'], geometry['owner']) if o == i]
    inner = [r for r, o in zip(geometry['inner'], geometry['inner_owner']) if o == i]
    return {'status': lt.OK, 'share': geometry['share'], 'tried': geometry['tried'],
            'rings': rings, 'owner': [0] * len(rings), 'islands': [dict(geometry['islands'][i])],
            'inner': inner, 'inner_owner': [0] * len(inner), 'lines': np.zeros((0, 2, 2)),
            'line_owner': []}


def _link(child, parent, kind, area=0.0):
    old = child.parents.get(parent.id)
    if old is None:
        child.parents[parent.id] = [kind, float(area)]
        parent.children.append(child.id)
    elif kind == SUPPORT:
        old[0], old[1] = SUPPORT, old[1] + float(area)


def units_of(steps):
    """Units of ``[(region, TrialLayer, geometry)]``, the layers of every region in order."""
    units, across, before = [], {}, {}
    for region, layer, geometry in steps:
        gap = across.get(region, 0.0)
        if geometry['status'] != lt.OK:
            u = Unit(len(units), region, layer, -1, geometry, gap,
                     top=float(layer.upper.z(layer.pivot)))
            units.append(u)
            for p in before.get(region, []):
                _link(u, units[p], ORDER)
            if geometry['status'] == lt.UNRESOLVED:
                across[region] = gap + layer.nominal_mm
            before[region] = [u.id]
            continue
        plane = layer.upper
        lift = plane.level * plane.normal
        ids = []
        for i in range(len(geometry['islands'])):
            sub = _island(geometry, i)
            points = [np.asarray(r, dtype=float) @ plane.frame[:2] + lift for r in sub['rings']]
            every = np.concatenate(points)
            u = Unit(len(units), region, layer, i, sub, gap,
                     hull=every[rls._hull_indices(every[:, :2])],
                     rings=[p[:, :2] for p in points], low=every[:, :2].min(axis=0),
                     high=every[:, :2].max(axis=0), top=float(every[:, 2].max()),
                     centre=every[:, :2].mean(axis=0))
            units.append(u)
            ids.append(u.id)
            for p in before.get(region, []):
                if not units[p].ok:
                    _link(u, units[p], ORDER)
        before[region] = ids
        across.pop(region, None)
    return units


# ------------------------------------------------------------------ dependencies
def dependencies(units, low, high, settings, layer_policy):
    """Fill in the parents of every unit: the material under it, backwards from it. Returns the
    order in which the material was laid down for that (lowest first)."""
    raster = lt.Raster(low, high, settings.cell_mm)
    top = np.zeros(raster.shape, dtype=np.float32)
    owner = np.zeros(raster.shape, dtype=np.int32)
    order = sorted((u for u in units if u.ok),
                   key=lambda u: (float(u.layer.upper.z(u.centre)), u.region, u.layer.index,
                                  u.island))
    for u in order:
        plane, lower_plane = u.layer.upper, u.layer.lower
        window = raster.window(np.concatenate(u.rings))
        inside = raster.labels(u.rings, np.ones(len(u.rings), dtype=int), window) > 0
        x, y = raster.centres(window)
        upper = plane.height + plane.gx * x[None] + plane.gy * y[:, None]
        lower = lower_plane.height + lower_plane.gx * x[None] + lower_plane.gy * y[:, None]
        tolerance = 0.25 * layer_policy.step_mm + u.across * 1.1
        t, o = top[window], owner[window]
        below, under = t >= lower - tolerance, o
        shift = plane.normal[:2] * u.layer.nominal_mm / settings.cell_mm
        if np.rint(shift).any():
            below, under = (lt._shift(a, int(np.rint(shift[1])), int(np.rint(shift[0])))
                            for a in (below, under))
        cell = settings.cell_mm ** 2 / float(plane.normal[2])
        for kind, mask in ((SUPPORT, inside & below & (under > 0)),
                           (SHADOW, inside & ~below & (under > 0))):
            ids, counts = np.unique(under[mask], return_counts=True)
            for p, n in zip(ids.tolist(), counts.tolist()):
                _link(u, units[p - 1], kind, n * cell)
        u.bed_mm2 = float(np.count_nonzero(inside & below & (under == 0)) * cell)
        t[inside] = upper[inside]
        o[inside] = u.id + 1
    return order


def graph_summary(units):
    """Edges by kind, starts, splits, merges and the longest chain of the dependency graph."""
    kinds = Counter(k for u in units for k, _ in u.parents.values())
    ok = [u for u in units if u.ok]
    support_children = Counter(p for u in ok for p, (k, _) in u.parents.items() if k == SUPPORT)
    depth = {}
    for u in sorted(units, key=lambda u: (u.top, u.id)):
        depth[u.id] = 1 + max((depth.get(p, 0) for p in u.parents), default=0)
    return {'units': len(units), 'units_ok': len(ok), 'edges': dict(sorted(kinds.items())),
            'on_bed': sum(1 for u in ok if not u.parents),
            'floating': sum(1 for u in ok if not u.parents and not u.first),
            'splits': sum(1 for n in support_children.values() if n > 1),
            'merges': sum(1 for u in ok
                          if sum(k == SUPPORT for k, _ in u.parents.values()) > 1),
            'longest_chain': max(depth.values(), default=0)}


# ------------------------------------------------------------------ reach of the head
@dataclass(frozen=True)
class Reach:
    nozzle_mm: float                      # material above the tip must stay this far (xy)
    head_mm: tuple                        # half size of the head with the clearance (x, y)
    head_free_mm: float                   # how high material may stand under the head
    beam_free_mm: float

    @classmethod
    def of(cls, machine, margin=1.0):
        e, c = machine.engine, machine.head_clearance
        ref = np.array([*e.ref_xy, 0.0])
        nozzle, head, bottom, beam = 0.0, np.zeros(2), math.inf, math.inf
        for cid, boxes in e.ref_boxes.items():
            kind = e.kind[cid]
            for b in boxes:
                lo, hi = np.asarray(b.amin) - ref, np.asarray(b.amax) - ref
                half = np.maximum(np.abs(lo[:2]), np.abs(hi[:2]))
                if kind == 'HEAD' and lo[2] <= 0:
                    nozzle = max(nozzle, float(half.max()))
                elif kind == 'HEAD':
                    head, bottom = np.maximum(head, half), min(bottom, float(lo[2]))
                elif kind == 'BEAM':
                    beam = min(beam, float(lo[2]))
        return cls(nozzle + c + margin, tuple(float(v) for v in head + c + margin),
                   bottom - c - margin, beam - c - margin)

    def bound(self, ahead, near):
        """How far material may stand above the tip plane of a later unit."""
        return np.where(near == NOZZLE, 1e-6,
                        np.where(near == HEAD, min(ahead, self.head_free_mm),
                                 min(ahead, self.beam_free_mm)))

    def to_json(self):
        return asdict(self)


def neighbours(units, reach):
    """For every unit with material: the others under the head when it is printed, and which of
    them are next to the nozzle."""
    ok = [u for u in units if u.ok]
    out = {}
    if not ok:
        return out
    ids = np.array([u.id for u in ok])
    low, high = np.array([u.low for u in ok]), np.array([u.high for u in ok])
    for start in range(0, len(ok), 300):
        a = slice(start, start + 300)
        dx = np.maximum(0.0, np.maximum(low[a, None, 0] - high[None, :, 0],
                                        low[None, :, 0] - high[a, None, 0]))
        dy = np.maximum(0.0, np.maximum(low[a, None, 1] - high[None, :, 1],
                                        low[None, :, 1] - high[a, None, 1]))
        head = (dx < reach.head_mm[0]) & (dy < reach.head_mm[1])
        nozzle = np.maximum(dx, dy) < reach.nozzle_mm
        for k in range(head.shape[0]):
            j = np.flatnonzero(head[k])
            j = j[j != start + k]
            out[int(ids[start + k])] = (ids[j].astype(np.int32),
                                        np.where(nozzle[k, j], NOZZLE, HEAD).astype(np.int8))
    return out


# ------------------------------------------------------------------ infill on one grid
def phase_lines(rings, spacing, angle_deg, phase, clearance, tolerance):
    """Infill lines of rings (layer frame) on the grid y' = phase + k·spacing of the frame turned
    by ``angle_deg`` about its origin; the pieces of MATH-05 ``ScanRegion.intervals``."""
    if not rings:
        return np.zeros((0, 2, 2))
    a = math.radians(angle_deg)
    turn = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    rotated = [np.asarray(r, dtype=float) @ turn.T for r in rings]
    region = planar_infill.ScanRegion(rotated, tolerance)
    y = np.concatenate(rotated)[:, 1]
    lo, hi = float(y.min()) + clearance, float(y.max()) - clearance
    out = []
    if hi > lo:
        first = math.ceil((lo - phase) / spacing - 1e-9)
        last = math.floor((hi + tolerance - phase) / spacing + 1e-9)
        for k in range(first, last + 1):
            row = phase + k * spacing
            for x0, x1, _ in region.intervals(float(row), clearance):
                out.append(np.array([[x0, row], [x1, row]]) @ turn)
    return np.array(out).reshape(-1, 2, 2)


def dense(points, step):
    """Points every ``step`` along segments ``(n, 2, 3)``: (points, length each, segment)."""
    length = np.linalg.norm(points[:, 1] - points[:, 0], axis=1)
    pieces = np.maximum(1, np.ceil(length / step).astype(int))
    segment = np.repeat(np.arange(len(points)), pieces)
    t = (np.arange(len(segment)) - np.repeat(np.cumsum(pieces) - pieces, pieces) + 0.5) \
        / np.repeat(pieces, pieces)
    at = points[segment, 0] + t[:, None] * (points[segment, 1] - points[segment, 0])
    return at, (length / pieces)[segment], segment


# ------------------------------------------------------------------ the judge
def spans(held, weight, bead, closed):
    """Stretches of beads that are not on beads below, as lengths (mm): (bridges, loops in the
    air). ``held``, ``weight``, ``bead``: per dense point in path order; ``closed[b]``: bead b is
    a loop. Every stretch is a bridge: along a loop it hangs between two held places, and an
    infill line ends where it meets the perimeter of its own layer (MATH-05 clearance), so it is
    held there too. Only a loop held nowhere is in the air."""
    free = np.flatnonzero(~held)
    if not len(free):
        return np.zeros(0), np.zeros(0)
    starts = np.r_[True, bead[1:] != bead[:-1]]
    ends = np.r_[bead[1:] != bead[:-1], True]
    new = np.r_[True, (np.diff(free) != 1) | (bead[free[1:]] != bead[free[:-1]])]
    group = np.cumsum(new) - 1
    length = np.bincount(group, weights=weight[free])
    first, last = free[new], free[np.r_[new[1:], True]]
    owner = bead[first]
    whole = starts[first] & ends[last] & closed[owner]
    seam = closed[owner] & ~whole & (starts[first] | ends[last])
    bridges = list(length[~whole & ~seam])
    for b in np.unique(owner[seam]):                           # across the seam of a loop
        bridges.append(float(length[seam & (owner == b)].sum()))
    return np.array(bridges), length[whole]


class BeadStack(lt.Stack):
    """``layer_toolpath.Stack`` that takes units (one island of one layer) and their paths."""

    def __init__(self, low, high, settings, layer_policy, machine=None, policy=None, reach=None):
        super().__init__(low, high, settings, layer_policy, machine)
        self.bp = BeadPolicy() if policy is None else policy
        self.reach = reach
        self.hull_owner = np.zeros(0, dtype=np.int64)
        self.position = self.plane = None
        self.bridges, self.loops = [], []

    # -- the way from the last unit
    def way(self, entry, plane):
        """(PLAIN | HOP | LIFT, lift mm, turn °) from where the nozzle is to ``entry``."""
        return way_between(self.position, self.plane, entry, plane, self.hulls,
                           self.reach, self.policy, 0.0 if self.machine is None
                           else self.machine.clearance)

    def check(self, unit, path):
        """What the machine says about printing ``unit`` now; changes nothing."""
        plane = unit.layer.upper
        kind, lift, turn = self.way(path.entry, plane)
        out = {'way': kind, 'lift_mm': lift, 'turn_deg': turn, 'offenders': []}
        out['transition_xy_mm'] = 0.0 if self.position is None else \
            float(np.linalg.norm(path.entry[:2] - self.position[:2]))
        m = self.machine
        if m is None:
            out['machine'] = 'OK'
            return out
        answer = m.layer(plane, path.points)
        out.update(machine=answer['status'], machine_reason=answer['reason'],
                   slack_mm=answer['slack_mm'], slack_pair=answer['pair'],
                   motors=answer['motors'], xy=answer['xy'])
        above = plane.above(self.hulls) if len(self.hulls) else np.zeros(0)
        highest = float(above.max()) if len(above) else -math.inf
        out['deposited_above_tip_mm'] = max(0.0, highest - m.clearance)
        if answer['status'] == 'OK' and highest > 1e-6:
            mine = above > 0
            gap = m.head_gap(plane, path.points, self.hulls[mine])
            out['head_gap_mm'] = gap
            if gap < m.head_clearance:
                out.update(machine='INFEASIBLE', machine_reason='DEPOSITED_MATERIAL')
                owners, points = self.hull_owner[mine], self.hulls[mine]
                out['offenders'] = [int(o) for o in np.unique(owners)
                                    if m.head_gap(plane, path.points, points[owners == o])
                                    < m.head_clearance]
        if out['machine'] != 'OK':
            return out
        start, end = m.state(plane, path.entry), m.state(plane, path.exit)
        out['end_state'] = end
        if self.state is None or start is None:
            return out
        if self.position is not None and self.machine is not None:
            out['transition_xy_mm'] = float(math.dist(start[:2], self.state[:2]))
        out['transition_z_mm'] = float(np.abs(np.subtract(start[2:], self.state[2:])).max())
        if kind == PLAIN:
            return out
        low, high = self.hulls.min(axis=0), self.hulls.max(axis=0)
        low[2] = min(low[2], 0.0)
        move = m.transition(self.state, start, (low, high), lift)
        if move['reason'] == 'TURN_BOUND_ABOVE_LIFT':
            lift = max(lift * self.bp.lift_retry, move['turn_bound_mm'] + self.policy.hop_mm)
            move = m.transition(self.state, start, (low, high), lift)
        out.update(transition=move['status'], transition_reason=move['reason'], lift_mm=lift,
                   turn_bound_mm=move['turn_bound_mm'])
        return out

    # -- one unit
    def add_unit(self, unit, path, check=None):
        """Lay down a unit (``path`` None: nothing to lay down) and judge it like
        ``Stack.add``; ``check``: the answer of ``check`` for it."""
        s, layer, geometry, region = self.settings, unit.layer, unit.geometry, unit.region
        n = layer.upper.normal
        record = {'step': len(self.records), 'layer': layer.index, 'region': region,
                  'unit': unit.id, 'island': unit.island, 'status': geometry['status'],
                  'height_mm': layer.upper.height, 'tilt_deg': layer.upper.tilt_deg,
                  'azimuth_deg': layer.upper.azimuth_deg, 'normal': n.tolist(),
                  'plane': layer.upper.to_json(), 'nominal_mm': layer.nominal_mm}
        self.records.append(record)
        if geometry['status'] != lt.OK:
            record.update(codes=[t['code'] for t in geometry['tried']], box=geometry.get('box'))
            return record
        record.update(section_share=geometry['share'],
                      codes=[t['code'] for t in geometry['tried']], islands=1,
                      holes=geometry['islands'][0]['holes'],
                      area_mm2=geometry['islands'][0]['area_mm2'],
                      lost_islands=int(geometry['islands'][0]['lost']),
                      lost_mm2=geometry['islands'][0]['area_mm2']
                      if geometry['islands'][0]['lost'] else 0.0)
        self.gap = {region: unit.across}
        self._ground(layer, geometry, region, record)
        if path is None:
            record['status'] = lt.EMPTY
            return record
        low, high = float(path.thickness.min()), float(path.thickness.max())
        record.update(thickness_min_mm=low, thickness_max_mm=high)
        limits = self.policy.min_gap_ratio * self.policy.step_mm
        if low < limits - 1e-6 or high > 2 * self.policy.step_mm - limits + 1e-6 \
                or high > s.width_mm:
            record['thickness'] = 'TOO_THIN' if low < limits - 1e-6 else 'TOO_THICK'
        self._beads(layer, path, region, record)
        self._mass(layer, path, record)
        check = {} if check is None else check
        record.update({k: v for k, v in check.items()
                       if k not in ('end_state', 'offenders', 'turn_deg')})
        if self.machine is not None:
            self.state = check.get('end_state') if check.get('machine') == 'OK' else None
        points = path.points[rls._hull_indices(path.points @ layer.upper.frame[:2].T)]
        self.hulls = np.vstack((self.hulls, points))
        self.hull_owner = np.concatenate((self.hull_owner, np.full(len(points), unit.id)))
        self.above_last = float(layer.upper.above(self.hulls).max())
        self.position, self.plane = path.exit.copy(), layer.upper
        self.last_region, self.last_normal = region, record['normal']
        return record

    def _beads(self, layer, path, region, record):
        """``Stack._beads`` and the stretches of beads that are not on beads."""
        s, raster = self.settings, self.raster
        long = np.flatnonzero(path.length > 0)
        pieces = np.ceil(path.length[long] / s.cell_mm).astype(int)
        segment = np.repeat(long, pieces)
        t = (np.arange(len(segment)) - np.repeat(np.cumsum(pieces) - pieces, pieces) + 0.5) \
            / np.repeat(pieces, pieces)
        points = path.points[segment - 1] + t[:, None] * (path.points[segment]
                                                          - path.points[segment - 1])
        weight = path.length[segment] / np.repeat(pieces, pieces)
        under = points - layer.thickness(points)[:, None] * layer.upper.normal
        held = self.bead[raster.cells(under)] >= under[:, 2] - 0.25 * self.policy.step_mm
        infill = path.is_infill[segment]
        length = {lt.PERIMETER: float(weight[~infill].sum()), lt.INFILL: float(weight[infill].sum())}
        on = {lt.PERIMETER: float(weight[~infill & held].sum()),
              lt.INFILL: float(weight[infill & held].sum())}
        closed = np.array([k == lt.PERIMETER for k in path.kinds])
        bridges, loops = spans(held, weight, path.bead[segment], closed)
        self.bridges.append(bridges)
        self.loops.append(loops)
        window = raster.window(points)
        mask = np.zeros((window[0].stop - window[0].start, window[1].stop - window[1].start),
                        dtype=bool)
        rows, columns = raster.cells(points)
        mask[rows - window[0].start, columns - window[1].start] = True
        mask = lt.dilate(mask, s.width_mm / 2 / s.cell_mm + 0.5)
        x, y = raster.centres(window)
        z = layer.upper.height + layer.upper.gx * x[None] + layer.upper.gy * y[:, None]
        self.bead[window][mask] = z[mask]
        filament = float(path.filament.sum())
        record.update(beads=len(path.kinds), points=len(path.points),
                      perimeter_mm=length[lt.PERIMETER], infill_mm=length[lt.INFILL],
                      perimeter_on_beads_mm=on[lt.PERIMETER], infill_on_beads_mm=on[lt.INFILL],
                      travel_mm=path.travel_mm, filament_mm=filament,
                      volume_mm3=float(path.volume.sum()),
                      free_mm=float(weight[~held].sum()), bridges=len(bridges),
                      bridge_max_mm=float(bridges.max()) if len(bridges) else 0.0,
                      bridges_too_long=int((bridges > self.bp.max_bridge_mm).sum()),
                      loops_in_the_air=len(loops))
        self.filament_mm += filament

    def supported(self, layer, lines):
        """Share of the length of lines (layer frame) that would lie on beads."""
        if not len(lines):
            return 1.0
        plane = layer.upper
        at = lines @ plane.frame[:2] + plane.level * plane.normal
        points, weight, _ = dense(at, self.settings.cell_mm)
        under = points - layer.thickness(points)[:, None] * plane.normal
        held = self.bead[self.raster.cells(under)] >= under[:, 2] - 0.25 * self.policy.step_mm
        return float(weight[held].sum() / weight.sum())

    # -- going back
    def snapshot(self):
        return {'arrays': (self.top.copy(), self.bead.copy(), self.node.copy()),
                'lengths': (len(self.records), len(self.nodes), len(self.foot),
                            len(self.bridges), len(self.hulls)),
                'regions': dict(self.regions), 'support': self.support.copy(),
                'moment': self.moment.copy(),
                'scalars': (self.filament_mm, self.volume_mm3, self.state, self.above_last,
                            self.last_region, self.last_normal, self.anchor, self.plane,
                            None if self.position is None else self.position.copy())}

    def restore(self, snap):
        self.top, self.bead, self.node = (a.copy() for a in snap['arrays'])
        records, nodes, foot, bridges, hulls = snap['lengths']
        del self.records[records:], self.nodes[nodes:], self.foot[foot:]
        del self.bridges[bridges:], self.loops[bridges:]
        self.hulls, self.hull_owner = self.hulls[:hulls], self.hull_owner[:hulls]
        self.regions, self.support = dict(snap['regions']), snap['support'].copy()
        self.moment = snap['moment'].copy()
        (self.filament_mm, self.volume_mm3, self.state, self.above_last, self.last_region,
         self.last_normal, self.anchor, self.plane, position) = snap['scalars']
        self.position = None if position is None else position.copy()

    def summary(self):
        out = super().summary()
        r = self.records
        layers = {}
        for k in r:
            layers.setdefault((k['region'], k['layer']), set()).add(k['status'])
        bridges = np.concatenate(self.bridges) if self.bridges else np.zeros(0)
        loops = np.concatenate(self.loops) if self.loops else np.zeros(0)
        good = [k for k in r if k['status'] == lt.OK]
        out.update(units=len(r), layers=len(layers),
                   layers_ok=sum(lt.OK in v for v in layers.values()),
                   layers_empty=sum(v == {lt.EMPTY} for v in layers.values()),
                   layers_unresolved=sum(lt.UNRESOLVED in v for v in layers.values()),
                   layers_shifted=len({(k['region'], k['layer']) for k in good
                                       if k['section_share'] != self.settings.shares[0]}),
                   free_bead_mm=float(sum(k.get('free_mm', 0.0) for k in good)),
                   bridges=len(bridges),
                   bridge_max_mm=float(bridges.max()) if len(bridges) else 0.0,
                   bridge_mean_mm=float(bridges.mean()) if len(bridges) else 0.0,
                   bridges_too_long=int((bridges > self.bp.max_bridge_mm).sum()),
                   loops_in_the_air=len(loops),
                   # of them right over a layer whose section is UNRESOLVED (nothing laid there)
                   bridges_too_long_above_unresolved=sum(
                       k.get('bridges_too_long', 0) for k in good if k.get('across_unresolved')),
                   loops_in_the_air_above_unresolved=sum(
                       k.get('loops_in_the_air', 0) for k in good if k.get('across_unresolved')),
                   ways=dict(Counter(k.get('way') for k in good if k.get('way'))))
        return out


def way_between(p0, plane0, p1, plane1, material, reach, policy, clearance=0.0):
    """(PLAIN | HOP | LIFT, lift mm, turn °) from ``p0`` on ``plane0`` to ``p1`` on ``plane1``.

    PLAIN: same plane and no material above the tip in the corridor of the head (as between the
    islands of a layer); HOP: the next plane, nothing in the way; LIFT: the plate turns or
    material stands above the tip in the corridor: ``lift_mm`` and how far it stands above."""
    if p0 is None:
        return PLAIN, 0.0, 0.0
    turn = math.degrees(math.acos(float(np.clip(plane0.normal @ plane1.normal, -1.0, 1.0))))
    over = (0.0, 0.0)
    if len(material):
        reach_xy = np.array(reach.head_mm) if reach is not None else np.zeros(2)
        low = np.minimum(p0[:2], p1[:2]) - reach_xy
        high = np.maximum(p0[:2], p1[:2]) + reach_xy
        corners = np.array([[x, y] for x in (low[0], high[0]) for y in (low[1], high[1])])
        floor = min(float(p.z(corners).min()) for p in (plane0, plane1))
        near = material[material[:, 2] > floor - 1e-9]
        near = near[((near[:, :2] >= low) & (near[:, :2] <= high)).all(axis=1)]
        if len(near):
            over = tuple(max(0.0, float(p.above(near).max()) - clearance)
                         for p in (plane0, plane1))
    if turn > 1e-9:
        return LIFT, policy.lift_mm + over[0] + over[1], turn
    if max(over) > 1e-9:                    # over the material by a hop, the plate does not turn
        return LIFT, policy.hop_mm + max(over), 0.0
    if plane0 == plane1:
        return PLAIN, 0.0, 0.0
    return HOP, policy.hop_mm, 0.0


# ------------------------------------------------------------------ the schedule
class Scheduler:
    """Forward schedule of units. ``stack``: a ``BeadStack`` (None: a dry run that only adds up
    the estimated seconds between units)."""

    def __init__(self, units, settings, layer_policy, policy, reach, ahead, stack=None,
                 neighbour_lists=None, say=None):
        self.units, self.settings, self.lp, self.bp = units, settings, layer_policy, policy
        self.reach, self.ahead, self.stack, self.say = reach, float(ahead), stack, say
        n = len(units)
        self.done = np.zeros(n, dtype=bool)
        self.indeg = np.array([len(u.parents) for u in units], dtype=int)
        self.ready = {u.id for u in units if not u.parents}
        self.top = np.array([u.top for u in units])
        self.normal = np.array([u.layer.upper.normal for u in units])
        self.level = np.array([u.layer.upper.level for u in units])
        self.neigh = neighbours(units, reach) if neighbour_lists is None else neighbour_lists
        self.low_heap = [(u.top, u.id) for u in units if u.ok]
        heapq.heapify(self.low_heap)
        self.learned, self.log = [], []
        self.order, self.snapshots = [], deque(maxlen=policy.snapshots)
        self.position = self.plane = None
        self.choice = {}
        self.buffer = np.zeros((sum(len(u.hull) for u in units if u.ok), 3))
        self.material, self.filled = self.buffer[:0], 0
        self.seconds = 0.0
        self.forced = 0

    # -- what may come next
    def lowest_open(self):
        while self.low_heap and self.done[self.low_heap[0][1]]:
            heapq.heappop(self.low_heap)
        return self.low_heap[0][0] if self.low_heap else math.inf

    def advance(self, g):
        """((how far ``g`` would stand above the lowest unit not yet deposited, how far above the
        tip plane of an unfinished neighbour under the head) mm ≥ 0, whether that is allowed)."""
        u = self.units[g]
        far = max(0.0, u.top - self.lowest_open())
        ok = far <= min(self.ahead, self.reach.beam_free_mm) + 1e-9
        nb, near = self.neigh.get(g, (np.zeros(0, dtype=np.int32), np.zeros(0, dtype=np.int8)))
        open_ = ~self.done[nb]
        nb, near = nb[open_], near[open_]
        lower = self.top[nb] < u.top - 1e-9
        nb, near = nb[lower], near[lower]
        most = 0.0
        if len(nb):
            above = (u.hull @ self.normal[nb].T).max(axis=0) - self.level[nb]
            most = float(max(0.0, above.max()))
            ok &= bool((above <= self.reach.bound(self.ahead, near) + 1e-9).all())
        return (far, most), ok

    def cost(self, g):
        """Estimated seconds from where the nozzle is to unit ``g``."""
        u, s = self.units[g], self.settings
        if self.position is None:
            return 0.0
        d = np.linalg.norm(u.hull[:, :2] - self.position[:2], axis=1)
        k = int(d.argmin())
        material = self.material if self.stack is None else self.stack.hulls
        kind, lift, turn = way_between(self.position, self.plane, u.hull[k], u.layer.upper,
                                       material, self.reach, self.lp)
        return float(d[k]) / s.travel_mm_s + 2.0 * lift / s.plate_mm_s \
            + math.tan(math.radians(min(turn, 80.0))) * 200.0 / s.plate_mm_s

    def pick(self):
        waiting = sorted(g for g in self.ready if not self.units[g].ok)
        if waiting:
            return waiting[0], None, (0.0, 0.0)
        best = None
        for g in self.ready:
            ahead, ok = self.advance(g)
            if not ok:
                continue
            key = (self.cost(g) + 1e-4 * self.top[g], g)
            if best is None or key < best[0]:
                best = (key, g, ahead)
        if best is None:                    # should not happen: take the lowest ready unit
            g = min(self.ready, key=lambda g: (self.top[g], g))
            ahead, _ = self.advance(g)
            self.forced += 1
            return g, FORCED, ahead
        return best[1], None, best[2]

    # -- one unit
    def _infill(self, u, beads):
        """(choice, lines): direction, offset and run of the infill of a unit."""
        s, bp = self.settings, self.bp
        percent = s.first_infill_percent if u.first else s.infill_percent
        if percent <= 0 or not u.geometry['inner']:
            return None, np.zeros((0, 2, 2))
        spacing = s.width_mm * 100.0 / percent
        tolerance = self.tolerance
        parent = None
        for p, (kind, area) in sorted(u.parents.items(), key=lambda x: -x[1][1]):
            c = self.choice.get(p)
            if kind == SUPPORT and c is not None and abs(c['spacing'] - spacing) < 1e-9:
                parent = c
                break
        default = 90.0 if u.layer.index % 2 else 0.0
        if u.first or parent is None:
            options = [(default, 0.0, 1)]
        else:
            a, phase, run = parent['angle'], parent['phase'], parent['run']
            options = []
            if run < bp.same_direction_max:
                options += [(a, phase, run + 1), (a, (phase + spacing / 2) % spacing, run + 1)]
            b = (a + 90.0) % 180.0
            options += [(b, 0.0, 1), (b, spacing / 2, 1)]
        best = None
        for rank, (angle, phase, run) in enumerate(options):
            lines = phase_lines(u.geometry['inner'], spacing, angle, phase, s.width_mm, tolerance)
            score = self.stack.supported(u.layer, lines) if len(options) > 1 else 1.0
            key = (round(-score, 6), rank)
            if best is None or key < best[0]:
                best = (key, {'angle': angle, 'phase': phase, 'run': run, 'spacing': spacing,
                              'supported': score, 'options': len(options)}, lines)
        return best[1], best[2]

    def path(self, u):
        """(``LayerPath`` or None, infill choice) of a unit, its seams near the nozzle."""
        inner = u.geometry['inner']
        if not inner:
            return None, None
        frame = u.layer.upper.frame
        anchor = None if self.position is None else tuple((self.position @ frame.T)[:2])
        paths, _, _ = seam_selection.select_layer_seams(inner, anchor)
        beads = [(lt.PERIMETER, u.island, np.asarray(p, dtype=float)) for p in paths]
        choice, lines = self._infill(u, beads)
        for k, back in lt.order_lines(lines, beads[-1][2][-1]):
            beads.append((lt.INFILL, u.island, lines[k][::-1] if back else lines[k]))
        return lt.LayerPath(u.layer, beads, self.settings), choice

    def commit(self, g, path=None, choice=None, check=None, op=None, ahead=(0.0, 0.0)):
        """Lay down unit ``g``; ``ahead``: (advance_mm, over_neighbour_mm) from ``advance``."""
        u = self.units[g]
        far, over = ahead
        previous = self.order[-1] if self.order else None
        labels = []
        if not u.ok:
            labels.append(u.geometry['status'])
        elif previous is not None:
            p = self.units[previous['unit']]
            if p.ok and p.id in u.parents and p.region == u.region:
                labels.append(KEEP)
            elif p.ok and p.layer.upper == u.layer.upper:
                labels.append(MERGE)
            else:
                labels.append(SWITCH)
        if u.ok and far > u.layer.nominal_mm - 1e-6:     # a whole layer of its own ahead
            labels.append(ADVANCE)
        if op:
            labels.append(op)
        entry = {'unit': g, 'labels': labels, 'advance_mm': far, 'over_neighbour_mm': over,
                 'choice': choice}
        if self.stack is not None:
            entry['record'] = self.stack.add_unit(u, path, check)
            entry['path'] = path
            if path is not None:
                self.position, self.plane = path.exit.copy(), u.layer.upper
        elif u.ok:
            k = 0 if self.position is None else int(np.linalg.norm(
                u.hull[:, :2] - self.position[:2], axis=1).argmin())
            self.seconds += self.cost(g)
            self.position, self.plane = u.hull[k], u.layer.upper
            self.buffer[self.filled:self.filled + len(u.hull)] = u.hull
            self.filled += len(u.hull)
            self.material = self.buffer[:self.filled]
        if choice is not None:
            self.choice[g] = choice
        self.order.append(entry)
        self.done[g] = True
        self.ready.discard(g)
        for c in u.children:
            self.indeg[c] -= 1
            if self.indeg[c] == 0 and not self.done[c]:
                self.ready.add(c)

    # -- going back
    def snapshot(self):
        self.snapshots.append({
            'at': len(self.order), 'learned': len(self.learned), 'done': self.done.copy(),
            'indeg': self.indeg.copy(), 'ready': set(self.ready), 'heap': list(self.low_heap),
            'position': None if self.position is None else self.position.copy(),
            'plane': self.plane, 'choice': dict(self.choice), 'filled': self.filled,
            'stack': self.stack.snapshot() if self.stack is not None else None})

    def ancestors(self, g):
        seen, todo = set(), [g]
        while todo:
            k = todo.pop()
            for p in self.units[k].parents:
                if p not in seen:
                    seen.add(p)
                    todo.append(p)
        return seen

    def backtrack(self, g, offenders):
        """Go back to before the first offender and keep ``g`` before all of them."""
        placed = {e['unit']: k for k, e in enumerate(self.order)}
        at = min(placed[o] for o in offenders if o in placed)
        snaps = [s for s in self.snapshots if s['at'] <= at]
        if not snaps:
            return False
        older = self.ancestors(g)
        edges = [(g, o) for o in offenders if o not in older and g not in self.units[o].parents]
        if not edges:
            return False
        snap = snaps[-1]
        while self.snapshots and self.snapshots[-1] is not snap:
            self.snapshots.pop()
        self.done, self.indeg = snap['done'].copy(), snap['indeg'].copy()
        self.ready, self.low_heap = set(snap['ready']), list(snap['heap'])
        self.position = None if snap['position'] is None else snap['position'].copy()
        self.plane, self.choice = snap['plane'], dict(snap['choice'])
        if self.stack is not None:
            self.stack.restore(snap['stack'])
        del self.order[snap['at']:]
        for before, after in edges:
            _link(self.units[after], self.units[before], LEARNED)
        self.learned += edges
        for before, after in self.learned[snap['learned']:]:   # not yet in the snapshot
            if not self.done[before] and not self.done[after]:
                self.indeg[after] += 1
                self.ready.discard(after)
        self.log.append({'op': BACKTRACK, 'unit': g, 'offenders': sorted(offenders),
                         'back_to': snap['at'], 'undone': at - snap['at']})
        return True

    # -- all of it
    def run(self, tolerance=1e-4):
        self.tolerance = tolerance
        n, started = len(self.units), 0
        while not self.done.all():
            if self.stack is not None and len(self.order) % self.bp.snapshot_every == 0 \
                    and (not self.snapshots or self.snapshots[-1]['at'] != len(self.order)):
                self.snapshot()
            if not self.ready:
                raise RuntimeError('no unit is ready: the dependencies have a cycle')
            g, op, ahead = self.pick()
            u = self.units[g]
            if not u.ok or self.stack is None:
                self.commit(g, op=op, ahead=ahead)
                continue
            path, choice = self.path(u)
            check = self.stack.check(u, path) if path is not None else None
            if check is not None and check['offenders'] and \
                    sum(e['op'] == BACKTRACK for e in self.log) < self.bp.backtracks and \
                    self.backtrack(g, check['offenders']):
                if self.say is not None:
                    self.say(f'vissza: {g}. egység, előbb kell, mint {check["offenders"]}')
                continue
            self.commit(g, path, choice, check, op, ahead)
            if self.say is not None and len(self.order) - started >= 500:
                started = len(self.order)
                self.say(f'{len(self.order)}/{n} egység')
        return self.result()

    def result(self):
        labels = Counter(l for e in self.order for l in e['labels'])
        position = {e['unit']: k for k, e in enumerate(self.order)}
        splits = 0
        for u in self.units:
            kids = sorted(position[c] for c in u.children if self.units[c].ok
                          and self.units[c].parents.get(u.id, [None])[0] == SUPPORT)
            if len(kids) > 1:               # something else came between the branches
                splits += kids[-1] - kids[0] + 1 > len(kids)
        return {'ahead_mm': self.ahead, 'units': len(self.order), 'labels': dict(labels),
                'advance_max_mm': max((e['advance_mm'] for e in self.order), default=0.0),
                'over_neighbour_max_mm': max((e['over_neighbour_mm'] for e in self.order),
                                             default=0.0),
                'splits_apart': int(splits), 'backtracks': self.log,
                'learned_edges': [list(e) for e in self.learned], 'forced': self.forced,
                'estimated_between_s': self.seconds if self.stack is None else None}


def dry_runs(units, settings, layer_policy, policy, reach, say=None):
    """Estimated seconds between units for every bound of ``policy.ahead_mm``; the best first."""
    lists = neighbours(units, reach)
    out = []
    for ahead in policy.ahead_mm:
        s = Scheduler(units, settings, layer_policy, policy, reach, ahead, None, lists)
        r = s.run()
        out.append({'ahead_mm': ahead, 'estimated_between_s': r['estimated_between_s'],
                    'labels': r['labels'], 'forced': r['forced']})
        if say is not None:
            say(f'előrehaladás {ahead:g} mm: becsült {r["estimated_between_s"]:.0f} s a '
                f'csoportok között, {r["labels"]}')
    return sorted(out, key=lambda r: (r['estimated_between_s'], r['ahead_mm'])), lists


def verdict(summary, volume_mm3, regions=None, policy=None, coverage=0.98, region_coverage=0.95):
    """``region_slicing.verdict`` and what the beads add: spans too long, a region whose own
    volume is not covered (its volume counts cells of ``region_slicing.Volume``, hence the wider
    ``region_coverage``)."""
    from . import region_slicing as rs
    out = rs.verdict(summary, volume_mm3, coverage=coverage)
    if summary.get('bridges_too_long') or summary.get('loops_in_the_air'):
        out.append('BEAD_SPANS')
    for r in regions or []:
        if r['volume_mm3'] >= 500.0 and \
                not region_coverage <= r['ratio'] <= 1 / region_coverage:
            out.append(rs.COVERAGE + '_REGION')
            break
    return out


def schedule(units, low, high, settings, layer_policy, policy, machine=None, tolerance=1e-4,
             say=None):
    """Dependencies, the dry runs, then the schedule that the machine was asked about.
    ``{'stack', 'result', 'dry', 'graph', 'reach'}``."""
    reach = Reach.of(machine, policy.margin_mm) if machine is not None else \
        Reach(1.0 + 5.0 + policy.margin_mm, (21.0, 31.0), 4.0, 44.0)
    dependencies(units, low, high, settings, layer_policy)
    graph = graph_summary(units)
    dry, lists = dry_runs(units, settings, layer_policy, policy, reach, say)
    stack = BeadStack(low, high, settings, layer_policy, machine, policy, reach)
    s = Scheduler(units, settings, layer_policy, policy, reach, dry[0]['ahead_mm'], stack, lists,
                  say)
    result = s.run(tolerance)
    result['entries'] = s.order
    return {'stack': stack, 'result': result, 'dry': dry, 'graph': graph, 'reach': reach}
