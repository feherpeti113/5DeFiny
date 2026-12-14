"""SLICE-TRIAL-01: the toolpath of layers that may lean (``adaptive_layers``), and what it builds.

``layer_geometry`` cuts the model in the frame of one layer and makes the centrelines with the
existing kernels: validated section, half-width inset (MATH-10), hole-aware infill (MATH-05). If a
section cannot be used, the cuts of ``PathSettings.shares`` are tried and the one used is recorded;
if none can, the layer is UNRESOLVED and nothing is made up for it.

``layer_path`` lifts the centrelines to the top of the layer: seams by MATH-07, infill by the
nearest end. The thickness is exact at every point (the distance of two planes), and so is the
filament of a straight bead: the M06 area is quadratic in the thickness, hence Simpson's rule.

``Stack`` takes the layers in the order they are built. On a raster of the plate it keeps the top
of what is already there, so it can tell which part of a layer has nothing under it within
``support_angle_deg``, what each island stands on, and how much of the path lies on beads. It also
keeps the mass for the stability and asks the machine (``LayerMachine``) about every layer, about
the way to it, and about everything deposited before.

Times are only for comparison: constant speeds, no acceleration. No machine commands; physical
status NOT_QUALIFIED.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np

from core import slicer as _slicer
from . import adaptive_layers as al
from . import extrusion_math as em
from . import geometry_knowledge as gk
from . import perimeter_normalization as pn
from . import perimeter_offset as po
from . import planar_infill
from . import reference_layer_sequence as rls
from . import seam_selection
from .planar_contours import ContourTopologyError, nesting
from .section_corrections import COPLANAR_RESAMPLING

VERSION = 'LAYER_TOOLPATH_V1'
OK, EMPTY, UNRESOLVED = 'OK', 'EMPTY', 'UNRESOLVED'
PERIMETER, INFILL = 'PERIMETER', 'INFILL'
BED_START, SPLIT, MERGE, FLOATING = 'BED', 'SPLIT', 'MERGE', 'FLOATING'


@dataclass(frozen=True)
class PathSettings:
    width_mm: float = 0.4
    filament_mm: float = 1.75
    infill_percent: float = 20.0
    first_infill_percent: float = _slicer.FIRST_LAYER_INFILL_PERCENT
    model: str = em.ROUNDED_RECTANGULAR_V1
    shares: tuple = (0.5, 0.4, 0.6, 0.3, 0.7)     # where a layer is cut, from its top
    cell_mm: float = 0.1                          # raster
    support_angle_deg: float = 45.0
    density_g_cm3: float = 1.24                   # assumed (PLA)
    extrude_mm_s: float = 20.0                    # assumed speeds
    travel_mm_s: float = 100.0
    plate_mm_s: float = 10.0

    def to_json(self):
        return {'version': VERSION, **asdict(self)}

    def sha256(self):
        return gk.parameters_sha256(self.to_json())

    def area(self, thickness):
        """Cross-section of a bead (mm²), vectorised: the quadratic through the M06 values."""
        w = self.width_mm
        a, b = (em.bead_area_mm2(self.model, w, h) for h in (w / 2, w))
        second = (b - 2 * a) / (w * w / 2)
        first = b / w - second * w
        return thickness * (first + second * thickness)


class RegionError(ValueError):
    """An island that is in no region, or in more than one."""

    def __init__(self, code):
        super().__init__(code)
        self.diagnostics = [{'code': code}]


# ------------------------------------------------------------------ one layer, in its own frame
def _shoelace(ring):
    x, y = (ring - ring[0]).T
    return 0.5 * float(np.sum(x * np.roll(y, -1) - y * np.roll(x, -1)))


def islands_of(rings):
    """(island of every ring, [{'area_mm2', 'holes'}]); ``rings`` without a closing point."""
    areas = [_shoelace(r) for r in rings]
    depths, parents = nesting(rings, areas)
    outer = {k: i for i, k in enumerate(k for k, d in enumerate(depths) if d % 2 == 0)}
    owner = [outer[k] if d % 2 == 0 else outer[parents[k]] for k, d in enumerate(depths)]
    out = [{'area_mm2': 0.0, 'holes': 0} for _ in outer]
    for k, d in enumerate(depths):
        out[owner[k]]['area_mm2'] += abs(areas[k]) * (1 if d % 2 == 0 else -1)
        out[owner[k]]['holes'] += d % 2
    return owner, out


def layer_geometry(vertices, faces, tolerance, layer, settings, normalizer=None, *,
                   first=None, belongs=None, region=0, sections=None):
    """Section, inset and infill of a layer in the frame of its upper plane.

    ``normalizer()``: a fresh section normalizer. ``belongs(points)``: the region numbers of points
    of the plate frame (0: none). Islands of other regions are left to them; an island of no
    region, or of this and another one, makes the layer UNRESOLVED.

    ``sections`` (ADAPT-01.5): a ``section_service.SectionService`` of the same mode as
    ``normalizer``, or None (as before). It is asked when a section is rejected, with the layer as
    the bounds; it moves the cut only off faces in the plane. If it refuses, the layer is
    UNRESOLVED: no other share is tried then. ``corrections`` is its evidence."""
    frame = layer.upper.frame
    local = vertices @ frame.T
    height = local[:, 2][faces]
    low, high = height.min(axis=1), height.max(axis=1)
    bounds = np.array([local.min(axis=0), local.max(axis=0)])
    first = layer.lower == al.BED if first is None else first
    percent = settings.first_infill_percent if first else settings.infill_percent
    tried, evidence = [], []
    for share in settings.shares:
        level, refused = layer.section_level(share), False
        near = np.flatnonzero((low <= level + tolerance) & (high >= level - tolerance))
        try:
            epsilon = min(tolerance * 0.1, layer.nominal_mm * 0.25)
            try:
                if sections is not None:
                    sections.check_cut(local[faces[near]], level, epsilon, layer=layer.index)
                rings = [] if not len(near) else _slicer._slice_contours(
                    local[faces[near]], level, tolerance, plane_epsilon=epsilon,
                    layer=layer.index, preserve_order=False,
                    section_normalization=normalizer() if normalizer is not None else None)
            except ContourTopologyError as exc:
                if sections is None:
                    raise
                refused = True
                rings, share, level = _corrected(sections, exc, vertices, faces, layer, share,
                                                 evidence)
                refused = False
            rings = [seam_selection.ring_vertices(r) for r in rings]
            owner, islands = islands_of(rings)
            if belongs is not None and rings:
                which = [belongs(np.column_stack((r, np.full(len(r), level))) @ frame)
                         for r in rings]
                which = [which[owner.index(i)] for i in range(len(islands))]
                inside = np.array([np.mean(w == region) for w in which])
                if any(np.mean(w == 0) > 0.5 for w in which):
                    raise RegionError('REGION_UNCLAIMED')
                if ((inside > 0.3) & (inside < 0.7)).any():
                    raise RegionError('REGION_AMBIGUOUS')
                keep = np.flatnonzero(inside >= 0.7)
                rings = [r for r, o in zip(rings, owner) if o in keep]
                owner, islands = islands_of(rings)
            if not rings:
                return {'status': EMPTY, 'tried': tried}
            stats = {}
            inner = po.offset_rings(rings, settings.width_mm / 2.0, tolerance, stats=stats,
                                    normalizer=pn.PerimeterNormalizer().at(layer.index, level))
        except (ContourTopologyError, ArithmeticError, ValueError) as exc:
            codes = [d.get('code') for d in getattr(exc, 'diagnostics', [])
                     if isinstance(d, dict)]
            tried.append({'share': share, 'code': codes[0] if codes else type(exc).__name__})
            if refused:
                break
            continue
        lines = [] if not inner or percent <= 0 else planar_infill.infill_lines(
            inner, bounds, settings.width_mm * 100.0 / percent, tolerance,
            math.pi / 2 if layer.index % 2 else 0.0, settings.width_mm, True, validate=False)
        of_inner = [owner[k] for k in stats.get('source_island') or []]
        lost = [owner[k] for k in stats.get('collapsed_islands') or []]
        for i, island in enumerate(islands):
            island['lost'] = i in lost
        return {'status': OK, 'share': share, 'tried': tried, 'rings': rings, 'owner': owner,
                'islands': islands, 'inner': inner, 'inner_owner': of_inner,
                'lines': np.array([l for l, _ in lines]).reshape(-1, 2, 2),
                'line_owner': [of_inner[k] for _, k in lines],
                **({'corrections': evidence} if evidence else {})}
    box = None
    if len(near):
        hit = vertices[np.unique(faces[near])]
        box = [hit.min(axis=0).tolist(), hit.max(axis=0).tolist()]
    return {'status': UNRESOLVED, 'tried': tried, 'box': box,
            **({'corrections': evidence} if evidence else {})}


def _corrected(sections, failure, vertices, faces, layer, share, evidence):
    """(rings, share of the cut used, its level), or ``failure`` again."""
    from .section_service import FramePlane
    plane = FramePlane.at(layer.upper.frame, layer.section_level(share))
    service = sections.bind(vertices, faces)
    try:
        rings, outcome = service.rings(failure, plane, bounds=(layer, share), layer=layer.index)
    finally:
        evidence.append(service.log[-1])
    if outcome.sampled != outcome.planned:
        share = outcome.records[COPLANAR_RESAMPLING]['share']
    return rings, share, layer.section_level(share)


def order_lines(lines, start):
    """Nearest-end order of straight lines ``(n, 2, 2)``; returns [(line, reversed)]."""
    at = np.zeros(2) if start is None else np.asarray(start, dtype=float)
    left = np.ones(len(lines), dtype=bool)
    out = []
    for _ in range(len(lines)):
        d = np.hypot(lines[..., 0] - at[0], lines[..., 1] - at[1])
        d[~left] = np.inf
        k, end = np.unravel_index(int(d.argmin()), d.shape)
        left[k] = False
        out.append((int(k), bool(end)))
        at = lines[k, 1 - end]
    return out


class LayerPath:
    """The beads of one layer: one row per point.

    ``points`` (plate frame, top of the bead), ``thickness``, ``bead`` (number in the layer),
    ``filament`` (mm from the previous point of the same bead; 0 at its first point). Per bead:
    ``kinds``, ``islands``. ``entry``, ``exit``: first and last point."""

    def __init__(self, layer, beads, settings):
        self.layer = layer
        self.kinds = [k for k, _, _ in beads]
        self.islands = [i for _, i, _ in beads]
        counts = [len(p) for _, _, p in beads]
        self.bead = np.repeat(np.arange(len(beads)), counts)
        uv = np.concatenate([p for _, _, p in beads])
        self.points = uv @ layer.upper.frame[:2] + layer.upper.level * layer.upper.normal
        self.thickness = layer.thickness(self.points)
        step = np.linalg.norm(np.diff(self.points, axis=0), axis=1)
        same = self.bead[1:] == self.bead[:-1]
        self.length = np.concatenate(([0.0], np.where(same, step, 0.0)))
        self.travel_mm = float(step[~same].sum())
        h0, h1 = self.thickness[:-1], self.thickness[1:]
        area = (settings.area(h0) + 4 * settings.area((h0 + h1) / 2) + settings.area(h1)) / 6
        self.volume = np.concatenate(([0.0], area)) * self.length
        self.filament = self.volume / em.filament_area_mm2(settings.filament_mm)
        self.is_infill = np.array([k == INFILL for k in self.kinds])[self.bead]
        self.entry, self.exit = self.points[0], self.points[-1]


def layer_path(layer, geometry, anchor, settings):
    """(``LayerPath`` or None, seam anchor for the next layer)."""
    inner = geometry['inner']
    if not inner:
        return None, anchor
    paths, seams, anchor = seam_selection.select_layer_seams(inner, anchor)
    beads = [(PERIMETER, geometry['inner_owner'][source], np.asarray(path, dtype=float))
             for path, (source, _, _) in zip(paths, seams)]
    lines = geometry['lines']
    for k, backwards in order_lines(lines, beads[-1][2][-1]):
        beads.append((INFILL, geometry['line_owner'][k],
                      lines[k][::-1] if backwards else lines[k]))
    return LayerPath(layer, beads, settings), anchor


# ------------------------------------------------------------------ raster
class Raster:
    """Square cells of the plate; row = y, column = x."""

    def __init__(self, low, high, cell):
        self.cell = float(cell)
        self.low = np.floor(np.asarray(low, dtype=float)[:2] / cell - 10) * cell
        self.shape = tuple(int(n) for n in
                           np.ceil((np.asarray(high, dtype=float)[:2] - self.low) / cell + 10)[::-1])

    def cells(self, xy):
        """(row, column) of points."""
        at = np.floor((xy[:, :2] - self.low) / self.cell).astype(int)
        return at[:, 1].clip(0, self.shape[0] - 1), at[:, 0].clip(0, self.shape[1] - 1)

    def window(self, xy, margin=8):
        """Slices around points."""
        r, c = self.cells(xy)
        return (slice(max(0, r.min() - margin), min(self.shape[0], r.max() + margin + 1)),
                slice(max(0, c.min() - margin), min(self.shape[1], c.max() + margin + 1)))

    def centres(self, window):
        """(x of the columns, y of the rows)."""
        rows, columns = window
        return (self.low[0] + (np.arange(columns.start, columns.stop) + 0.5) * self.cell,
                self.low[1] + (np.arange(rows.start, rows.stop) + 0.5) * self.cell)

    def labels(self, rings, values, window):
        """int32 image of the window: at the cells inside, the value of the island. Outer rings
        run counter-clockwise, holes clockwise."""
        rows, columns = window
        height, width = rows.stop - rows.start, columns.stop - columns.start
        a = np.concatenate(rings)
        b = np.concatenate([np.roll(r, -1, axis=0) for r in rings])
        value = np.repeat(values, [len(r) for r in rings])
        at = np.array([columns.start, rows.start]) + 0.5
        a, b = (a - self.low) / self.cell - at, (b - self.low) / self.cell - at
        lower, upper = np.ceil(np.minimum(a[:, 1], b[:, 1])), np.ceil(np.maximum(a[:, 1], b[:, 1]))
        count = (upper - lower).astype(int)                 # rows whose middle the edge crosses
        edge = np.repeat(np.arange(len(a)), count)
        row = np.arange(len(edge)) - np.repeat(np.cumsum(count) - count, count) \
            + lower[edge].astype(int)
        a, b, value = a[edge], b[edge], value[edge]
        x = a[:, 0] + (row - a[:, 1]) / (b[:, 1] - a[:, 1]) * (b[:, 0] - a[:, 0])
        column = np.ceil(x).astype(int).clip(0, width)
        good = (row >= 0) & (row < height)
        sign = np.where(b[:, 1] < a[:, 1], value, -value)
        image = np.bincount((row * (width + 1) + column)[good], weights=sign[good],
                            minlength=height * (width + 1)).reshape(height, width + 1)
        return np.rint(np.cumsum(image, axis=1)[:, :width]).astype(np.int32)


def _shift(mask, rows, columns):
    """The array moved; what comes from outside is 0 (False)."""
    out = np.zeros_like(mask)
    h, w = mask.shape
    out[max(0, rows):h + min(0, rows), max(0, columns):w + min(0, columns)] = \
        mask[max(0, -rows):h - max(0, rows), max(0, -columns):w - max(0, columns)]
    return out


def dilate(mask, radius):
    """Grown by a disc of ``radius`` cells."""
    out = mask.copy()
    r = int(radius)
    wide, at = mask.copy(), 0
    for dy in range(r, -1, -1):                             # the widest rows last
        reach = int(math.sqrt(radius * radius - dy * dy))
        while at < reach:
            wide[:, 1:] |= wide[:, :-1].copy()
            wide[:, :-1] |= wide[:, 1:].copy()
            at += 1
        for s in {dy, -dy}:
            out |= _shift(wide, s, 0)
    return out


# ------------------------------------------------------------------ what the layers build
class Stack:
    """Takes the layers in the order they are built (``add``) and judges them."""

    def __init__(self, low, high, settings, policy, machine=None):
        self.settings, self.policy, self.machine = settings, policy, machine
        self.raster = Raster(low, high, settings.cell_mm)
        self.top = np.zeros(self.raster.shape, dtype=np.float32)    # of the material; 0: bed
        self.bead = np.zeros(self.raster.shape, dtype=np.float32)   # of the beads
        self.node = np.zeros(self.raster.shape, dtype=np.int32)     # island there; 0: bed
        self.nodes = []               # every island of every layer
        self.records, self.regions = [], {}
        self.anchor = None
        self.filament_mm = self.volume_mm3 = 0.0
        self.moment = np.zeros(3)
        self.foot = []                # where it stands on the bed
        self.support = np.zeros(2)    # column volume on the bed / on the model, mm³
        self.hulls, self.hull_region = np.zeros((0, 3)), np.zeros(0, dtype=int)
        self.state = None             # motors at the end of the layer before
        self.gap = {}                 # region -> thickness of unresolved layers just below
        self.last_region = self.last_normal = None
        self.above_last = 0.0

    # -- one layer
    def add(self, layer, geometry, region=0):
        s = self.settings
        n = layer.upper.normal
        record = {'step': len(self.records), 'layer': layer.index, 'region': region,
                  'status': geometry['status'], 'height_mm': layer.upper.height,
                  'tilt_deg': layer.upper.tilt_deg, 'azimuth_deg': layer.upper.azimuth_deg,
                  'normal': n.tolist(), 'plane': layer.upper.to_json(),
                  'nominal_mm': layer.nominal_mm}
        self.records.append(record)
        if geometry['status'] != OK:
            record.update(codes=[t['code'] for t in geometry['tried']], box=geometry.get('box'))
            if geometry['status'] == UNRESOLVED:
                self.gap[region] = self.gap.get(region, 0.0) + layer.nominal_mm
            return record, None
        record.update(section_share=geometry['share'], codes=[t['code'] for t in geometry['tried']],
                      islands=len(geometry['islands']),
                      holes=sum(i['holes'] for i in geometry['islands']),
                      area_mm2=sum(i['area_mm2'] for i in geometry['islands']),
                      lost_islands=sum(i['lost'] for i in geometry['islands']),
                      lost_mm2=sum(i['area_mm2'] for i in geometry['islands'] if i['lost']))
        path, self.anchor = layer_path(layer, geometry, self.anchor, s)
        self._ground(layer, geometry, region, record)
        if path is None:
            record['status'] = EMPTY
            return record, None
        low, high = float(path.thickness.min()), float(path.thickness.max())
        record.update(thickness_min_mm=low, thickness_max_mm=high)
        limits = self.policy.min_gap_ratio * self.policy.step_mm
        if low < limits - 1e-6 or high > 2 * self.policy.step_mm - limits + 1e-6 \
                or high > s.width_mm:
            # the last layer of a planar stack may be thinner; a bead cannot be nothing
            record['thickness'] = 'TOO_THIN' if low < limits - 1e-6 else 'TOO_THICK'
        self._beads(layer, path, region, record)
        self._mass(layer, path, record)
        if self.machine is not None:
            self._machine(layer, path, region, record)
        self.last_region, self.last_normal = region, record['normal']
        self.gap.pop(region, None)
        return record, path

    def _ground(self, layer, geometry, region, record):
        """What the islands of the layer stand on."""
        s, raster, plane = self.settings, self.raster, layer.upper
        lift = plane.level * plane.normal
        rings = [(r @ plane.frame[:2] + lift)[:, :2] for r in geometry['rings']]
        window = raster.window(np.concatenate(rings))
        label = raster.labels(rings, np.array(geometry['owner']) + 1, window)
        x, y = raster.centres(window)
        upper = plane.height + plane.gx * x[None] + plane.gy * y[:, None]
        lower = layer.lower.height + layer.lower.gx * x[None] + layer.lower.gy * y[:, None]
        inside = label > 0
        across = self.gap.get(region, 0.0)
        tolerance = 0.25 * self.policy.step_mm + across * 1.1
        top = self.top[window]
        below, under = top >= lower - tolerance, self.node[window]
        shift = plane.normal[:2] * layer.nominal_mm / s.cell_mm
        if np.rint(shift).any():                    # what is below along the normal
            below, under = (_shift(a, int(np.rint(shift[1])), int(np.rint(shift[0])))
                            for a in (below, under))
        # Reach of the support angle, by the local thickness in whole cells.
        tan = math.tan(math.radians(s.support_angle_deg))
        cosine = float(plane.normal @ layer.lower.normal) / float(layer.lower.normal[2])
        local = (upper - lower) / cosine + across
        reach = np.rint(local * tan / s.cell_mm).clip(1, 400)
        grown = np.zeros_like(inside)
        for r in np.unique(reach[inside]):
            grown |= dilate(below, r + 0.5) & (reach == r)
        hanging = inside & ~grown
        cell = s.cell_mm ** 2 / float(plane.normal[2])
        touching = inside & below
        base = len(self.nodes)
        count = len(geometry['islands'])
        area = np.bincount(label[inside], minlength=count + 1)[1:] * cell
        contact = np.bincount(label[touching], minlength=count + 1)[1:] * cell
        over = np.bincount(label[hanging], minlength=count + 1)[1:] * cell
        size = base + 1
        pairs, pair_cells = np.unique(label[touching].astype(np.int64) * size + under[touching],
                                      return_counts=True)
        for i, island in enumerate(geometry['islands']):
            mine = pairs // size == i + 1
            parents = {int(p): float(c * cell) for p, c in zip(pairs[mine] % size,
                                                               pair_cells[mine])}
            self.nodes.append({'id': base + i + 1, 'step': record['step'], 'region': region,
                               'layer': layer.index, 'island': i, 'area_mm2': island['area_mm2'],
                               'raster_mm2': float(area[i]), 'contact_mm2': float(contact[i]),
                               'hanging_mm2': float(over[i]), 'parents': parents,
                               'height_mm': float(upper[label == i + 1].mean())
                               if area[i] else None, 'lost': island['lost']})
        floating = [i for i in range(count) if contact[i] <= 0 and area[i] > 0]
        # Volume of the slab: the rise over the plate, exactly, on the raster.
        rise = float((upper - lower)[inside].mean()) if inside.any() else 0.0
        record.update(slab_mm3=sum(i['area_mm2'] for i in geometry['islands'])
                      * float(plane.normal[2]) * rise,
                      hanging_mm2=float(over.sum()), floating_islands=len(floating),
                      across_unresolved=across > 0)
        if hanging.any():
            gap = np.maximum(lower - top, 0.0)[hanging]
            on_bed = top[hanging] <= 0.0
            self.support += [gap[on_bed].sum() * s.cell_mm ** 2,
                             gap[~on_bed].sum() * s.cell_mm ** 2]
            rows, columns = np.nonzero(hanging)
            bins = np.column_stack((x[columns] // 2, y[rows] // 2, upper[rows, columns] // 2))
            for key, cells in zip(*np.unique(bins.astype(int), axis=0, return_counts=True)):
                key = tuple(key.tolist())
                self.regions[key] = self.regions.get(key, 0.0) + float(cells * cell)
        self.seen = (hanging, x, y)       # for pictures
        if layer.lower == al.BED:
            self.foot.append(np.concatenate(rings))
        top[inside] = upper[inside]
        self.node[window][inside] = base + label[inside]

    def _beads(self, layer, path, region, record):
        """How much of the path lies on beads; material and travel."""
        s, raster = self.settings, self.raster
        long = np.flatnonzero(path.length > 0)
        pieces = np.ceil(path.length[long] / s.cell_mm).astype(int)
        segment = np.repeat(long, pieces)
        t = (np.arange(len(segment)) - np.repeat(np.cumsum(pieces) - pieces, pieces) + 0.5) \
            / np.repeat(pieces, pieces)
        dense = path.points[segment - 1] + t[:, None] * (path.points[segment]
                                                         - path.points[segment - 1])
        weight = path.length[segment] / np.repeat(pieces, pieces)
        under = dense - layer.thickness(dense)[:, None] * layer.upper.normal
        held = self.bead[raster.cells(under)] >= under[:, 2] - 0.25 * self.policy.step_mm
        infill = path.is_infill[segment]
        length = {PERIMETER: float(weight[~infill].sum()), INFILL: float(weight[infill].sum())}
        on = {PERIMETER: float(weight[~infill & held].sum()),
              INFILL: float(weight[infill & held].sum())}
        window = raster.window(dense)
        mask = np.zeros((window[0].stop - window[0].start, window[1].stop - window[1].start),
                        dtype=bool)
        rows, columns = raster.cells(dense)
        mask[rows - window[0].start, columns - window[1].start] = True
        mask = dilate(mask, s.width_mm / 2 / s.cell_mm + 0.5)
        x, y = raster.centres(window)
        z = layer.upper.height + layer.upper.gx * x[None] + layer.upper.gy * y[:, None]
        self.bead[window][mask] = z[mask]
        filament = float(path.filament.sum())
        record.update(beads=len(path.kinds), points=len(path.points),
                      perimeter_mm=length[PERIMETER], infill_mm=length[INFILL],
                      perimeter_on_beads_mm=on[PERIMETER], infill_on_beads_mm=on[INFILL],
                      travel_mm=path.travel_mm, filament_mm=filament,
                      volume_mm3=float(path.volume.sum()))
        self.filament_mm += filament

    def _mass(self, layer, path, record):
        middle = path.points.copy()
        middle[1:] = (path.points[1:] + path.points[:-1]) / 2
        middle -= path.thickness[:, None] / 2 * layer.upper.normal
        self.volume_mm3 += float(path.volume.sum())
        self.moment += path.volume @ middle
        centre = self.moment / self.volume_mm3
        margin = al.stability(al.hull(np.concatenate(self.foot)) if self.foot else None, centre,
                              layer.upper.normal)
        record.update(centre_of_mass=centre.tolist(), stability_mm=margin)

    def _machine(self, layer, path, region, record):
        m = self.machine
        answer = m.layer(layer.upper, path.points)
        record.update(machine=answer['status'], machine_reason=answer['reason'],
                      slack_mm=answer['slack_mm'], slack_pair=answer['pair'],
                      motors=answer['motors'], xy=answer['xy'])
        # Everything deposited before, against the tip and the head.
        above = float(layer.upper.above(self.hulls).max()) if len(self.hulls) else -math.inf
        record['deposited_above_tip_mm'] = max(0.0, above - m.clearance)
        if answer['status'] == 'OK' and above > 1e-6:
            gap = m.head_gap(layer.upper, path.points,
                             self.hulls[layer.upper.above(self.hulls) > 0])
            record['head_gap_mm'] = gap
            if gap < m.head_clearance:
                record.update(machine='INFEASIBLE', machine_reason='DEPOSITED_MATERIAL')
        if record['machine'] == 'OK':
            start, end = (m.state(layer.upper, p) for p in (path.entry, path.exit))
            if self.state is not None and start is not None:
                low, high = self.hulls.min(axis=0), self.hulls.max(axis=0)
                low[2] = min(low[2], 0.0)
                turns = record['normal'] != self.last_normal
                lift = self.policy.lift_mm if turns or region != self.last_region \
                    else self.policy.hop_mm
                if region != self.last_region:          # over everything that is there
                    lift += record['deposited_above_tip_mm'] + max(0.0, self.above_last)
                move = m.transition(self.state, start, (low, high), lift)
                record.update(transition=move['status'], transition_reason=move['reason'],
                              lift_mm=lift, turn_bound_mm=move['turn_bound_mm'],
                              transition_xy_mm=float(math.dist(start[:2], self.state[:2])),
                              transition_z_mm=float(np.abs(np.subtract(
                                  start[2:], self.state[2:])).max()))
            self.state = end
        else:
            self.state = None                               # the next layer has no way to it
        points = path.points[rls._hull_indices(path.points @ layer.upper.frame[:2].T)]
        self.hulls = np.vstack((self.hulls, points))
        # How far the material stands above the tip plane of this layer.
        self.above_last = float(layer.upper.above(self.hulls).max())

    # -- all of them
    def branches(self):
        """The islands joined into branches: ``[{'id', 'start', 'parents', 'children', …}]``.
        An island smaller than a cell of the raster touches nothing there, so it starts FLOATING
        too; those that really float are counted by ``summary()['floating_islands']``."""
        children = {}
        for node in self.nodes:
            for p in node['parents']:
                children.setdefault(p, []).append(node['id'])
        of, out = {}, []
        for node in self.nodes:
            parents = [p for p in node['parents'] if p]
            if len(parents) == 1 and len(children[parents[0]]) == 1 and 0 not in node['parents']:
                branch = out[of[parents[0]]]
            else:
                start = BED_START if 0 in node['parents'] and not parents else \
                    FLOATING if not node['parents'] else MERGE if len(parents) > 1 else SPLIT
                branch = {'id': len(out), 'start': start, 'first_step': node['step'],
                          'first_height_mm': node['height_mm'], 'islands': 0, 'area_mm2': 0.0,
                          'hanging_mm2': 0.0, 'parents': sorted({of[p] for p in parents}),
                          'children': []}
                for p in branch['parents']:
                    out[p]['children'].append(branch['id'])
                out.append(branch)
            of[node['id']] = branch['id']
            branch['islands'] += 1
            branch['area_mm2'] = max(branch['area_mm2'], node['area_mm2'])
            branch['hanging_mm2'] += node['hanging_mm2']
            branch['last_step'], branch['last_height_mm'] = node['step'], node['height_mm']
        return out

    def hanging_regions(self, least_mm2=1.0):
        """Where support is needed: connected 2 mm cells, the largest first."""
        left, out = dict(self.regions), []
        while left:
            key, total = next(iter(left.items()))
            todo, group = [key], []
            del left[key]
            while todo:
                k = todo.pop()
                group.append(k)
                for d in np.ndindex(3, 3, 3):
                    near = (k[0] + d[0] - 1, k[1] + d[1] - 1, k[2] + d[2] - 1)
                    if near in left:
                        del left[near]
                        todo.append(near)
            total = sum(self.regions[k] for k in group)
            if total >= least_mm2:
                low = np.min(group, axis=0) * 2
                high = np.max(group, axis=0) * 2 + 2
                out.append({'area_mm2': round(total, 2), 'low_mm': low.tolist(),
                            'high_mm': high.tolist()})
        return sorted(out, key=lambda r: -r['area_mm2'])

    def summary(self):
        s, r = self.settings, self.records
        good = [k for k in r if k['status'] == OK]
        total = lambda key, rows=good: float(sum(k.get(key) or 0.0 for k in rows))
        worst = lambda key, f: f((k[key] for k in good if k.get(key) is not None), default=None)
        turns = sum(float(np.degrees(np.arccos(np.clip(np.dot(a['normal'], b['normal']), -1, 1))))
                    for a, b in zip(good, good[1:]))
        changes = sum(1 for a, b in zip(good, good[1:]) if a['normal'] != b['normal'])
        switches = sum(1 for a, b in zip(good, good[1:]) if a['region'] != b['region'])
        extruded = total('perimeter_mm') + total('infill_mm')
        between = total('transition_xy_mm')
        plate = total('transition_z_mm') + 2 * total('lift_mm')
        seconds = extruded / s.extrude_mm_s + (total('travel_mm') + between) / s.travel_mm_s \
            + plate / s.plate_mm_s
        branches = self.branches()
        return {
            'layers': len(r), 'layers_ok': len(good),
            'layers_empty': sum(k['status'] == EMPTY for k in r),
            'layers_unresolved': sum(k['status'] == UNRESOLVED for k in r),
            'layers_shifted': sum(k['section_share'] != s.shares[0] for k in good),
            'thickness_min_mm': worst('thickness_min_mm', min),
            'thickness_max_mm': worst('thickness_max_mm', max),
            'thickness_out_of_range': sum('thickness' in k for k in good),
            'max_tilt_deg': worst('tilt_deg', max), 'orientation_changes': changes,
            'turned_deg': turns, 'region_transitions': switches,
            'perimeter_mm': total('perimeter_mm'), 'infill_mm': total('infill_mm'),
            'travel_mm': total('travel_mm') + between,
            'perimeter_on_beads_mm': total('perimeter_on_beads_mm'),
            'infill_on_beads_mm': total('infill_on_beads_mm'),
            'filament_m': self.filament_mm / 1000.0, 'volume_cm3': self.volume_mm3 / 1000.0,
            'mass_g': self.volume_mm3 / 1000.0 * s.density_g_cm3,
            'section_volume_cm3': sum(k.get('slab_mm3', 0.0) for k in r) / 1000.0,
            'hanging_mm2': total('hanging_mm2'), 'floating_islands': int(total('floating_islands')),
            'support_columns_cm3': float(self.support.sum()) / 1000.0,
            'support_on_bed_cm3': float(self.support[0]) / 1000.0,
            'support_on_model_cm3': float(self.support[1]) / 1000.0,
            'lost_islands': int(total('lost_islands')), 'lost_mm2': total('lost_mm2'),
            'islands_max': worst('islands', max),
            'branches': len(branches),
            'branch_starts': {k: sum(b['start'] == k for b in branches)
                              for k in (BED_START, SPLIT, MERGE, FLOATING)},
            'stability_min_mm': worst('stability_mm', min),
            'machine_ok': sum(k.get('machine') == 'OK' for k in good),
            'machine_infeasible': sum(k.get('machine') == 'INFEASIBLE' for k in good),
            'machine_reasons': sorted({str(k['machine_reason']) for k in good
                                       if k.get('machine_reason')}),
            'machine_slack_min_mm': worst('slack_mm', min),
            'transitions_ok': sum(k.get('transition') == 'OK' for k in good),
            'transitions_bad': sum(k.get('transition') not in (None, 'OK') for k in good),
            'time_estimate_h': seconds / 3600.0}
