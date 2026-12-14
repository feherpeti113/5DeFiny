"""SLICE-TRIAL-01: layers that lean towards the overhangs of a model, as far as the machine can.

Frame: the plate (mm, +Z up, plate top z = 0, its middle x = y = 0); the model already lies there
(``build_orientation``). A boundary plane is z = height + gx·x + gy·y. Layer k is between the
boundaries k and k + 1; boundary 0 is the bed and layer 0 is level. A layer is cut where the model
is half a layer below its upper plane, and the top of its beads is in the upper plane.

Adaptive planes (``Planner``, for a model or a region of it): the plane rises along one vertical axis,
the pivot, and turns as it rises (``Family``). From layer to layer it may only turn so fast that the
layer stays between ``min_gap_ratio`` and 2 − ``min_gap_ratio`` times the step where it has material,
and it may never dip into what is already there; then it passes every point once. The slopes every
``band_mm`` are the cheapest ones (dynamic programming on a grid of slopes) among those that the
machine allows at that height and that do not tip the deposited part over; the cost is the area
that overhangs more than ``support_angle_deg`` against the layer that reaches it, and a little for
leaning and turning. If leaning saves less than ``min_gain`` of the overhang, the layers stay as
they start. The planes are then checked one by one; where one is refused, the limit is lowered and
the plan is made again.

Machine (``LayerMachine``): the normal of a layer is vertical while it is printed, so the plate
stands still and only the head moves in X and Y. The motors are the same for the whole layer, hence
the tilt limit of a layer depends on its height, its direction and where it is on the plate. The
head and the beam are checked at all the positions of the layer at once: a box pushed along a
rectangle is a box. The deposited material is below the tip of the nozzle, so it is not touched.

Nothing here is a machine command; physical status NOT_QUALIFIED.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from types import SimpleNamespace

import numpy as np

from core.learning import evolve_layer_travel as _travel
from core.machine import boundary_search as _bs
from core.machine import motion_5d as _m5
from core.machine import motion_bound as _mb
from core.machine import motion_transition as _mt
from core.slicer import _planar_layers
from . import build_orientation as bo
from . import geometry_knowledge as gk
from . import reference_layer_sequence as rls

VERSION = 'ADAPTIVE_TILT_LAYERS_V1'
PLANAR, ADAPTIVE = 'PLANAR', 'ADAPTIVE_TILT'


@dataclass(frozen=True)
class LayerPolicy:
    step_mm: float = 0.2
    max_tilt_deg: float = 30.0
    tilt_step_deg: float = 2.5
    azimuth_step_deg: float = 30.0
    support_angle_deg: float = 45.0       # flatter undersides than this need support
    support_tolerance_deg: float = 0.25   # … by more than this
    band_mm: float = 4.0
    plan_samples: int = 8_000
    machine_band_mm: float = 8.0
    min_gain: float = 0.05                # share of the overhang that leaning must save
    tilt_cost: float = 0.0005             # shares of the overhang: per degree of lean,
    turn_cost: float = 0.0005             # and per degree turned
    min_gap_ratio: float = 0.5            # thinnest place of a layer / step
    tip_clearance_mm: float = 0.05
    lift_mm: float = 5.0                  # between two layers if the plate turns,
    hop_mm: float = 0.5                   # and if not
    samples: int = 200_000

    @property
    def support_cosine(self):
        """An underside whose normal points down by more than this needs support."""
        return math.cos(math.radians(self.support_angle_deg - self.support_tolerance_deg))

    def to_json(self):
        return {'version': VERSION, **asdict(self)}

    def sha256(self):
        return gk.parameters_sha256(self.to_json())


# ------------------------------------------------------------------ planes
@dataclass(frozen=True)
class Plane:
    height: float                         # above the middle of the plate
    gx: float = 0.0
    gy: float = 0.0

    @property
    def slope(self):
        return np.array([self.gx, self.gy])

    @property
    def normal(self):
        n = np.array([-self.gx, -self.gy, 1.0])
        return n / np.linalg.norm(n)

    @property
    def tilt_deg(self):
        return math.degrees(math.atan(math.hypot(self.gx, self.gy)))

    @property
    def azimuth_deg(self):
        """Where the normal leans, 0 if level."""
        return math.degrees(math.atan2(-self.gy, -self.gx)) % 360.0 if self.tilt_deg else 0.0

    @property
    def frame(self):
        """Rows u, v, n: the plane frame nearest to x, y, z."""
        return bo.rotation_to_bed(-self.normal)

    @property
    def level(self):
        """Distance of the plane from the origin along its normal."""
        return float(self.normal[2] * self.height)

    def z(self, xy):
        return self.height + np.asarray(xy, dtype=float)[..., :2] @ self.slope

    def above(self, points):
        """Signed distance along the normal."""
        return np.asarray(points, dtype=float) @ self.normal - self.level

    def to_json(self):
        return {'height_mm': self.height, 'slope': [self.gx, self.gy],
                'tilt_deg': self.tilt_deg, 'azimuth_deg': self.azimuth_deg}


BED = Plane(0.0)


def slope_of(tilt_deg, azimuth_deg):
    t, a = math.tan(math.radians(tilt_deg)), math.radians(azimuth_deg)
    return np.array([-t * math.cos(a), -t * math.sin(a)])


@dataclass(frozen=True)
class TrialLayer:
    index: int
    lower: Plane
    upper: Plane
    pivot: tuple = (0.0, 0.0)             # where its material is, and its nominal thickness

    @property
    def nominal_mm(self):
        """Thickness along the normal of the upper plane at the pivot."""
        return float(self.thickness(np.array([*self.pivot, float(self.upper.z(self.pivot))])))

    def thickness(self, points):
        """Distance to the lower plane along the normal of the upper plane, for points of the
        upper plane (affine, so exact at the ends of a straight bead is exact along it)."""
        return self.lower.above(points) / float(self.lower.normal @ self.upper.normal)

    def section_level(self, share=0.5):
        """``Plane.level`` of the cut: ``share`` of the nominal thickness below the top."""
        return self.upper.level - share * self.nominal_mm


def planar_layers(height, step):
    """Level layers: the slabs of the planar slicer."""
    layers, lower = [], BED
    for k, (middle, thickness) in enumerate(_planar_layers(0.0, float(height), step)):
        upper = Plane(float(middle + thickness / 2.0))
        layers.append(TrialLayer(k, lower, upper))
        lower = upper
    return layers


# ------------------------------------------------------------------ surface samples
class Samples:
    """Points spread evenly over the surface of a model that lies on the plate."""

    def __init__(self, md, count, seed=0):
        surface = bo._Surface(md)
        random = np.random.default_rng(seed)
        total = np.cumsum(surface.area)
        at = (np.arange(count) + random.random(count)) * (total[-1] / count)
        face = np.searchsorted(total, at).clip(max=len(total) - 1)
        u, v = random.random((2, count))
        u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
        a, b, c = (surface.vertices[surface.faces[face, k]] for k in range(3))
        self.points = a + u[:, None] * (b - a) + v[:, None] * (c - a)
        self.normals = surface.normal[face]
        self.area = float(total[-1]) / count                # of one sample
        xy = surface.vertices[:, :2]
        self.hull = xy[rls._hull_indices(xy)]
        self.vertices = surface.vertices
        self.height = float(surface.vertices[:, 2].max())
        low = surface.vertices[surface.vertices[:, 2] < 0.05][:, :2]
        self.footprint = hull(low)
        # What is below a height: volume and moments by the divergence theorem, with fields
        # that a level lid does not change.
        order = np.argsort(self.points[:, 2], kind='stable')
        x, y, z = self.points[order].T
        nx, ny = self.normals[order, 0] * self.area, self.normals[order, 1] * self.area
        self._z = z
        self._moments = np.cumsum(np.column_stack(
            (x * nx, x * x * nx / 2, y * y * ny / 2, z * x * nx)), axis=0)

    def centre_below(self, height):
        """Centre of mass of the solid model below a height, or None."""
        k = int(np.searchsorted(self._z, height))
        if k == 0:
            return None
        volume, *moment = self._moments[k - 1]
        return np.array(moment) / volume if volume > 1e-6 else None


# ------------------------------------------------------------------ stability
def hull(xy):
    """Convex hull, counter-clockwise; None if it has no area."""
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    if len(xy) < 3:
        return None
    ring = xy[rls._hull_indices(xy)]
    middle = ring.mean(axis=0)
    ring = ring[np.argsort(np.arctan2(*(ring - middle).T[::-1]), kind='stable')]
    nxt = np.roll(ring, -1, axis=0)
    ring = ring[np.linalg.norm(nxt - ring, axis=1) > 1e-9]
    return ring if len(ring) >= 3 else None


def stability(footprint, centre, normal):
    """Margin in mm between the edge of the footprint and the point where the weight acts, when
    ``normal`` (plate frame) is vertical. Negative: it would tip over if it did not stick."""
    if footprint is None or centre is None:
        return None
    foot = np.asarray(centre)[:2] - normal[:2] / normal[2] * centre[2]
    edge = np.roll(footprint, -1, axis=0) - footprint
    to = foot - footprint
    return float(((edge[:, 0] * to[:, 1] - edge[:, 1] * to[:, 0])
                  / np.linalg.norm(edge, axis=1)).min())


# ------------------------------------------------------------------ machine
def _swept(box, x, y):
    """A box (``BoxData``) pushed along x and along y: the box that holds all its positions."""
    low, high = box.amin + [x[0], y[0], 0.0], box.amax + [x[1], y[1], 0.0]
    return _mt.BoxData(_bs.Box((low + high) / 2.0, np.eye(3), (high - low) / 2.0))


class LayerMachine:
    """Can the machine print a whole layer, and go from one layer to the next?"""

    def __init__(self, profile=None, tip_clearance_mm=0.05):
        self.engine = _m5.Motion5DEngine(profile)
        self.mapper = _travel.ContourMapper(self.engine)
        self.clearance = float(tip_clearance_mm)
        # What the profile asks for between the head and the plate, the material too.
        self.head_clearance = max(p.required for p in self.engine.pairs
                                  if 'HEAD' in (self.engine.kind[p.a], self.engine.kind[p.b]))

    def targets(self, plane, points):
        """Nozzle tip positions (plate frame) over points of the plane."""
        return np.atleast_2d(points) + plane.normal * self.clearance

    def _orientation(self, normal):
        if len(self.mapper._orient) > 5000:
            self.mapper._orient.clear()
        return self.mapper.orientation(normal)

    def layer(self, plane, points):
        """``{'status': 'OK' | 'INFEASIBLE', 'reason', 'motors', 'xy', 'slack_mm', …}`` for a
        layer whose bead tops are ``points`` of ``plane``."""
        normal = plane.normal
        orient = self._orientation(normal)
        out = {'status': 'INFEASIBLE', 'reason': None, 'motors': None, 'xy': None,
               'slack_mm': None, 'pair': None}
        if orient['status'] != _travel.MAPPED:
            return {**out, 'reason': 'ORIENTATION:' + str(orient['reason'])}
        targets = self.targets(plane, points)
        # Along the machine axes the extreme points of the layer are the extreme positions.
        tilt, turn = self.engine.bed._orientation_from_normal(np.array(orient['plate_normal']))
        offsets = self.engine.bed._tilt_offsets(tilt, turn)
        centre, basis, _ = self.engine.bed._solve_radial_pose(offsets)
        centre, basis = self.engine.bed._plate_pose(centre, basis)
        world = centre + targets @ basis.T
        states = []
        for i in {int(f(world[:, k])) for f in (np.argmin, np.argmax) for k in (0, 1)}:
            q, info = self.mapper.map_point(targets[i], orient)
            if q is None:
                return {**out, 'reason': info['reason'] or info['status'],
                        'detail': info.get('detail')}
            states.append(q)
        states = np.array(states)
        motors = states[0, 2:]
        if np.abs(states[:, 2:] - motors).max() > 1e-6 or np.ptp(world[:, 2]) > 1e-6:
            return {**out, 'reason': 'LAYER_NOT_LEVEL'}
        xy = np.array([states[:, :2].min(axis=0), states[:, :2].max(axis=0)])
        out.update(motors=motors.tolist(), xy=xy.tolist())
        slack, pair = self.slack(motors, xy)
        out.update(slack_mm=slack, pair=pair)
        if slack < -self.engine.tol:
            return {**out, 'reason': 'CLEARANCE:' + pair}
        if self.engine.unsupported or self.engine.blocked:
            return {**out, 'reason': 'MACHINE_MODEL_BLOCKED'}
        return {**out, 'status': 'OK'}

    def state(self, plane, point):
        """Motor positions (X, Y, Z1, Z2, Z3) of one bead top point, or None."""
        orient = self._orientation(plane.normal)
        return self.mapper.map_point(self.targets(plane, point)[0], orient)[0]

    def slack(self, motors, xy):
        """(smallest clearance left beyond what the profile asks for, pair of parts) with the
        plate at ``motors`` and the head anywhere in the rectangle ``xy``."""
        e = self.engine
        pose = e.bed.forward_kinematics(np.asarray(motors, dtype=float))
        plate = [_mt.BoxData(e.plate_box(pose))]
        x, y = (np.asarray(xy) - e.ref_xy).T
        none = np.zeros(2)

        def boxes(cid, kind, other):
            if kind == _m5.m5b.PLATE:
                return plate
            if kind == 'HEAD':                              # on the beam it only moves along X
                return [_swept(b, x, none if other == 'BEAM' else y) for b in e.ref_boxes[cid]]
            if kind == 'BEAM':
                return [_swept(b, none, none if other == 'HEAD' else y)
                        for b in e.ref_boxes[cid]]
            return e.ref_boxes[cid]
        worst = (math.inf, None)
        for p in e.pairs:
            kinds = e.kind[p.a], e.kind[p.b]
            for a in boxes(p.a, kinds[0], kinds[1]):
                for b in boxes(p.b, kinds[1], kinds[0]):
                    gap = _mt._gap(a.amin, a.amax, b.amin, b.amax)
                    d = gap if gap > p.required + 50.0 else _mt.box_distance_fast(a, b)
                    worst = min(worst, (float(d - p.required), f'{p.a}|{p.b}'))
        return worst

    def head_gap(self, plane, points, material):
        """Distance (mm) of the head and the beam, anywhere on a layer, from points of the
        deposited material that are above the tip of the nozzle."""
        e, answer = self.engine, self.layer(plane, points)
        pose = e.bed.forward_kinematics(np.asarray(answer['motors'], dtype=float))
        world = pose.reference_point_world + np.atleast_2d(material) @ pose.basis.T
        path = pose.reference_point_world + self.targets(plane, points) @ pose.basis.T
        x, y = (np.asarray(answer['xy']) - e.ref_xy).T
        worst = math.inf
        for cid, boxes in e.ref_boxes.items():
            kind = e.kind[cid]
            if kind not in ('HEAD', 'BEAM'):
                continue
            for b in boxes:
                low, high = b.amin.copy(), b.amax.copy()
                low[2] = max(low[2], 0.0)                   # the tip is the lowest point
                if low[2] == 0.0:                           # the nozzle: along the path itself
                    half = float((high - low)[:2].max()) / 2.0
                    for start in range(0, len(path), 4000):
                        part = path[start:start + 4000, None, :2] - world[None, :, :2]
                        worst = min(worst, float(np.abs(part).max(axis=2).min()) - half)
                    continue
                low[:2] += (x[0] if kind == 'HEAD' else 0.0, y[0])
                high[:2] += (x[1] if kind == 'HEAD' else 0.0, y[1])
                off = np.maximum(np.maximum(low - world, world - high), 0.0)
                worst = min(worst, float(np.linalg.norm(off, axis=1).min()))
        return worst

    def tilt_limit(self, height, azimuth_deg, points_at, max_tilt=30.0, precision=0.25):
        """Largest tilt (°) towards an azimuth that the machine allows at this height;
        ``points_at(plane)``: the points of the layer. None if not even level."""
        def good(tilt):
            plane = Plane(height, *slope_of(tilt, azimuth_deg))
            return self.layer(plane, points_at(plane))['status'] == 'OK'
        if not good(0.0):
            return None
        if good(max_tilt):
            return max_tilt
        low, high = 0.0, max_tilt
        while high - low > precision:
            middle = (low + high) / 2.0
            low, high = (middle, high) if good(middle) else (low, middle)
        return low

    # -- from one layer to the next
    def _material_model(self, low, high):
        """``motion_bound.BedModel`` whose corners are those of the deposited material."""
        low, high = np.asarray(low, dtype=float), np.asarray(high, dtype=float)
        box = _bs.Box((low + high) / 2.0, np.eye(3), (high - low) / 2.0)
        return _mb.BedModel.from_checker(SimpleNamespace(bed=self.engine.bed, plate_local=box))

    def transition(self, q0, q1, material, lift):
        """From the end of a layer to the start of the next: plate down by ``lift``, over to the
        new position, up again. ``material``: (low, high) corner of everything deposited.

        Machine parts: the continuous checker (TASK-02.7.6B), all moves. Material: going straight
        down or up leaves it below the tip plane (it is, at both ends). While the plate turns, no
        point of the material moves further than the certified bound of GEOM_BOUND_V2; if that is
        less than the lift, it stays below the tip."""
        e, lift = self.engine, float(lift)
        down0 = (*q0[:2], *(v + lift for v in q0[2:]))
        down1 = (*q1[:2], *(v + lift for v in q1[2:]))
        out = {'status': 'OK', 'reason': None, 'slack_mm': math.inf, 'turn_bound_mm': 0.0}
        for a, b in ((q0, down0), (down0, down1), (down1, q1)):
            if tuple(a) == tuple(b):
                continue
            ev = e.evaluate(e.segment(a, b))
            if ev.status != _m5.NO_DETECTED_VIOLATION or not all(
                    ev.certificates.get(c) is True for c in _m5.CERTIFICATES):
                return {**out, 'status': 'UNRESOLVED' if ev.status == _m5.UNRESOLVED
                        else 'INFEASIBLE', 'reason': f'{ev.status}:{ev.critical_pair}'}
            if ev.certified_slack_lb_mm is not None:
                out['slack_mm'] = min(out['slack_mm'], float(ev.certified_slack_lb_mm))
        turn = np.array(q1[2:]) - np.array(q0[2:])
        if np.ptp(turn) > 1e-9:
            spec = _mb.PathSpec(_mt.JOINT_LINEAR, m0=tuple(down0[2:]), dm=tuple(turn.tolist()))
            try:
                bound = float(_mb.speed_profile(self._material_model(*material), spec).total())
            except _mb.BoundError as exc:
                return {**out, 'status': 'UNRESOLVED', 'reason': f'BOUND_ERROR:{exc}'}
            out['turn_bound_mm'] = bound
            if bound >= lift:
                return {**out, 'status': 'UNRESOLVED', 'reason': 'TURN_BOUND_ABOVE_LIFT'}
        return out


# ------------------------------------------------------------------ adaptive planes
class Family:
    """Planes that rise along a vertical axis: their slope at some heights on the axis, linear
    between them, the first and the last slope beyond."""

    def __init__(self, axis, heights, slopes):
        self.axis = np.array(axis, dtype=float)
        self.heights = np.array(heights, dtype=float)
        self.slopes = np.array(slopes, dtype=float).reshape(-1, 2)

    @classmethod
    def level(cls):
        return cls((0.0, 0.0), [0.0], [(0.0, 0.0)])

    @property
    def leans(self):
        return bool(np.abs(self.slopes).max() > 1e-12)

    def slope(self, height):
        return np.stack([np.interp(height, self.heights, self.slopes[:, k]) for k in (0, 1)], -1)

    def plane(self, height):
        g = self.slope(float(height))
        return Plane(float(height - g @ self.axis), float(g[0]), float(g[1]))

    def coordinate(self, points):
        """Height on the axis of the first plane that passes each point (exact: between two knots
        the height of a plane above a fixed place is linear)."""
        points = np.atleast_2d(points)
        out = np.empty(len(points))
        for start in range(0, len(points), 200_000):
            part = points[start:start + 200_000]
            arm, z = part[:, :2] - self.axis, part[:, 2]
            over = self.heights[:, None] + self.slopes @ arm.T - z      # [knot, point]
            crossed = over >= 0
            k = np.where(crossed.any(axis=0), crossed.argmax(axis=0), len(self.heights))
            last = z - arm @ self.slopes[-1]
            first = z - arm @ self.slopes[0]
            i = k.clip(1, max(1, len(self.heights) - 1))
            if len(self.heights) > 1:
                a, b = over[i - 1, np.arange(len(part))], over[i, np.arange(len(part))]
                t = -a / np.where(b > a, b - a, 1.0)
                middle = self.heights[i - 1] + t * (self.heights[i] - self.heights[i - 1])
            else:
                middle = first
            out[start:start + len(part)] = np.where(
                k == 0, first, np.where(k == len(self.heights), last, middle))
        return out

    def planes(self, low, high, step):
        """Planes from ``low`` to ``high`` on the axis, about ``step`` apart along the normal."""
        fine = np.linspace(low, high, max(2, math.ceil((high - low) / 0.05) + 1))
        g = self.slope(fine)
        rate = 1.0 / np.sqrt(1.0 + (g * g).sum(axis=1))
        way = np.concatenate(([0.0], np.cumsum(np.diff(fine) * (rate[1:] + rate[:-1]) / 2)))
        count = max(1, round(way[-1] / step))
        at = np.interp(way[-1] * np.arange(count + 1) / count, way, fine)
        at[0], at[-1] = low, high
        return [self.plane(h) for h in at]

    def to_json(self):
        return {'axis_xy_mm': self.axis.tolist(), 'heights_mm': self.heights.tolist(),
                'slopes': self.slopes.tolist()}


def layers_of(planes, pivot=(0.0, 0.0)):
    pivot = tuple(float(x) for x in pivot)
    return [TrialLayer(k, a, b, pivot) for k, (a, b) in enumerate(zip(planes, planes[1:]))]


def overhang_mm2(samples, mine, family, policy):
    """Area of the samples ``mine`` that overhangs against the planes of a family."""
    points, normals = samples.points[mine], samples.normals[mine]
    free = ~((points[:, 2] < 0.1) & (normals[:, 2] < -0.5))
    points, normals = points[free], normals[free]
    if not family.leans:
        down = -normals[:, 2]
    else:
        g = family.slope(family.coordinate(points))
        down = (g[:, 0] * normals[:, 0] + g[:, 1] * normals[:, 1] - normals[:, 2]) \
            / np.sqrt(1.0 + (g * g).sum(axis=1))
    return float(np.count_nonzero(down > policy.support_cosine) * samples.area)


class Planner:
    """The planes of a region: from ``start`` (the bed, or where the regions below end) to ``end``
    (None: to its top). ``mine``, ``under``: the samples of the region and of what is below it."""

    def __init__(self, samples, machine, policy, mine=None, under=None, start=BED, end=None):
        self.s, self.machine, self.policy = samples, machine, policy
        self.mine = np.ones(len(samples.points), dtype=bool) if mine is None else mine
        points, normals = samples.points[self.mine], samples.normals[self.mine]
        self.region_points = points
        self.start, self.end = start, end
        self.tilts = np.arange(1, int(policy.max_tilt_deg / policy.tilt_step_deg) + 1
                               ) * policy.tilt_step_deg
        self.turns = np.arange(0.0, 360.0, policy.azimuth_step_deg)
        down = -normals[:, 2]
        bed = (points[:, 2] < 0.1) & (down > 0.5)
        steep = math.cos(math.radians(policy.support_angle_deg + policy.max_tilt_deg))
        free = np.flatnonzero(~bed & (down > steep - 1e-9))
        over = free[down[free] > policy.support_cosine]
        self.axis = (points[over, :2] if len(over) else points[:, :2]).mean(axis=0)
        every = max(1, math.ceil(len(free) / policy.plan_samples))
        self.points, self.normals = points[free[::every]], normals[free[::every]]
        self.area = samples.area * every
        # On the axis. The first layer on the bed is level.
        self.base = policy.step_mm if start == BED else float(start.z(self.axis))
        self.top = max(float(points[:, 2].max()) if end is None else float(end.z(self.axis)),
                       self.base + 1e-6)
        self.bands = max(1, math.ceil((self.top - self.base) / policy.band_mm))
        self.band = (self.top - self.base) / self.bands
        # How far the plane may turn at the rim in one band; a step of the grid of slopes is
        # somewhat less everywhere. grid[n, n] is the slope at the start.
        self.turning = (1.0 - policy.min_gap_ratio) * self.band * 0.95
        outline = hull(points[:, :2])
        outline = points[:, :2] if outline is None else outline
        radius = float(np.linalg.norm(outline - self.axis, axis=1).max())
        self.pitch = float(np.clip(self.turning / (1.2 * radius), 0.004, 0.04))
        most = math.tan(math.radians(policy.max_tilt_deg))
        n = int((most + np.linalg.norm(start.slope)) / self.pitch) + 1
        self.grid = np.stack(np.meshgrid(*[np.arange(-n, n + 1) * self.pitch] * 2,
                                         indexing='ij'), axis=-1) + start.slope
        self.at_start = (n, n)
        self.steps = np.array([(x, y) for x in range(-1, 2) for y in range(-1, 2)])
        below = self.mine if under is None else self.mine | under
        self.below = samples.points[below]
        self._cost = None

    # -- what a plane is like
    def plane(self, height, slope):
        """The plane of this slope at this height on the axis."""
        return Plane(float(height - np.asarray(slope) @ self.axis), *map(float, slope))

    def region(self, plane):
        """Points of the plane that the layer there reaches (from the samples near it)."""
        d = plane.above(self.region_points)
        near = np.abs(d) <= 1.0
        if np.count_nonzero(near) < 3:
            return None
        return self.region_points[near] - d[near, None] * plane.normal

    def refused(self, plane):
        """Why a layer cannot end at this plane; None if it can."""
        points = self.region(plane)
        if points is None:
            return None                                     # nothing there
        if plane.tilt_deg:
            margin = stability(self.s.footprint,
                               self.s.centre_below(float(points[:, 2].mean())), plane.normal)
            if margin is None or margin <= 0:
                return 'UNSTABLE'
        answer = self.machine.layer(plane, points)
        return None if answer['status'] == 'OK' else answer['reason']

    # -- the plan
    def overhang(self):
        """[band, slope x, slope y, step] number of the points that overhang against a slope
        and lie between the plane of the slope less the step, at the bottom of the band, and
        the plane of the slope, at its top."""
        bands, slopes = self.bands, self.grid.reshape(-1, 2)
        out = np.empty((bands, len(slopes), len(self.steps)), dtype=np.int32)
        arm = (self.points[:, :2] - self.axis) / self.band
        z = (self.points[:, 2] - self.base) / self.band
        at = arm @ (self.steps * self.pitch).T
        for start in range(0, len(slopes), 64):
            part = slopes[start:start + 64]
            normal = np.column_stack((-part, np.ones(len(part))))
            normal /= np.linalg.norm(normal, axis=1)[:, None]
            point, which = np.nonzero(-(self.normals @ normal.T) > self.policy.support_cosine)
            height = z[point] - np.einsum('ij,ij->i', arm[point], part[which])

            def below(height):                              # [k, slope]: below plane k + 1
                band = np.floor(height).astype(int).clip(0, bands - 1)
                return np.bincount(band * len(part) + which, minlength=bands * len(part)
                                   ).reshape(bands, len(part)).cumsum(axis=0)
            top = below(height)
            for i in range(len(self.steps)):
                done = below(height + at[point, i])
                out[0, start:start + len(part), i] = top[0]
                out[1:, start:start + len(part), i] = top[1:] - done[:-1]
        return out.reshape(bands, *self.grid.shape[:2], len(self.steps))

    def limits(self):
        """The tilt limits: ``[{'height_mm', 'limit_deg': one per azimuth, 'reason'}]`` every
        ``machine_band_mm``."""
        out = []
        for height in np.arange(self.base, self.top, self.policy.machine_band_mm):
            row, why = [], []
            for azimuth in self.turns:
                low, high, reason = 0, len(self.tilts), None   # tilts[:low] good
                while low < high:
                    middle = (low + high + 1) // 2
                    said = self.refused(self.plane(height, slope_of(self.tilts[middle - 1],
                                                                    azimuth)))
                    if said is None:
                        low = middle
                    else:
                        high, reason = middle - 1, said
                row.append(float(self.tilts[low - 1]) if low else 0.0)
                why.append(reason)
            out.append({'height_mm': float(height), 'limit_deg': row, 'reason': why})
        return out

    def _rims(self):
        """Outline of the region around the top of every band, from the axis."""
        out, z = [], self.region_points[:, 2]
        for b in range(self.bands + 1):
            near = np.abs(z - self.base - b * self.band) <= self.band
            ring = hull(self.region_points[near, :2]) if near.any() else None
            ring = hull(self.region_points[:, :2]) if ring is None else ring
            out.append((self.region_points[:, :2] if ring is None else ring) - self.axis)
        return out

    def _allowed(self, limits, rims):
        """[knot, slope x, slope y]: may the plane be there?"""
        p = self.policy
        tilt = np.degrees(np.arctan(np.linalg.norm(self.grid, axis=-1)))
        # The machine: both neighbouring directions, below and above, must allow the tilt.
        table = np.array([r['limit_deg'] for r in limits])
        row = (np.arange(self.bands + 1) * self.band / p.machine_band_mm).astype(int)
        row = row.clip(max=len(table) - 1)
        limit = np.minimum(table[row], table[(row + 1).clip(max=len(table) - 1)])
        turn = np.degrees(np.arctan2(-self.grid[..., 1], -self.grid[..., 0])) % 360.0
        k = (turn / p.azimuth_step_deg).astype(int) % len(self.turns)
        limit = np.minimum(limit[:, k], limit[:, (k + 1) % len(self.turns)])
        out = tilt <= np.minimum(limit, p.max_tilt_deg) + 1e-9
        # What is surely deposited, in slices, must stay below the plane.
        z = (self.below[:, 2] - self.base) / self.band
        slices = np.floor(z).astype(int).clip(-1, self.bands - 1) + 1
        g = self.grid.reshape(-1, 2)
        reach = np.full((self.bands + 1, len(g)), -np.inf)
        for j in range(self.bands + 1):
            xy = self.below[slices == j]
            if len(xy):
                ring = hull(xy[:, :2])
                ring = xy[:, :2] if ring is None else ring
                reach[j] = xy[:, 2].max() - (g @ (ring - self.axis).T).min(axis=1)
        reach = np.maximum.accumulate(reach, axis=0)
        size = np.linalg.norm(g, axis=1)
        for b in range(self.bands + 1):
            radius = float(np.linalg.norm(rims[b], axis=1).max())
            j = np.floor(b - radius * size / self.band).astype(int)    # slices 0 … j − 1 are done
            worst = np.where(j > 0, reach[(j - 1).clip(0), np.arange(len(g))], -np.inf)
            out[b] &= (worst <= self.base + b * self.band).reshape(out[b].shape)
        out[(slice(None), *self.at_start)] = True
        return out

    def _path(self, limits, total):
        """The cheapest slopes at the knots, or None."""
        p, n = self.policy, len(self.grid)
        if self._cost is None:
            self._cost = self.overhang() * self.area
        rims = self._rims()
        tilt = np.degrees(np.arctan(np.linalg.norm(self.grid, axis=-1)))
        price = np.where(self._allowed(limits, rims), p.tilt_cost * tilt * total / self.bands,
                         np.inf)
        turned = p.turn_cost * total * np.degrees(
            np.arctan(np.linalg.norm(self.steps, axis=1) * self.pitch))
        best = np.full((n, n), np.inf)
        best[self.at_start] = 0.0
        came = np.zeros((self.bands, n, n), dtype=np.int8)
        for b in range(self.bands):
            reach = np.maximum(np.abs(self.steps @ rims[b].T).max(axis=1),
                               np.abs(self.steps @ rims[b + 1].T).max(axis=1)) * self.pitch
            following = np.full((n, n), np.inf)
            for i in np.flatnonzero(reach <= self.turning):
                dx, dy = self.steps[i]
                new = (slice(max(0, dx), n + min(0, dx)), slice(max(0, dy), n + min(0, dy)))
                old = (slice(max(0, -dx), n - max(0, dx)), slice(max(0, -dy), n - max(0, dy)))
                value = best[old] + self._cost[b][(*new, i)] + turned[i]
                better = value < following[new]
                following[new] = np.where(better, value, following[new])
                came[b][new] = np.where(better, i, came[b][new])
            best = following + price[b + 1]
        if self.end is not None:                            # as near as the grid goes
            away = np.linalg.norm(self.grid - self.end.slope, axis=-1)
            best = np.where(away <= away.min() + 1e-9, best, np.inf)
        at = np.unravel_index(int(best.argmin()), best.shape)
        if not np.isfinite(best[at]):
            return None
        path = [np.array(at)]
        for b in range(self.bands - 1, -1, -1):
            path.append(path[-1] - self.steps[came[(b, *path[-1])]])
        path = np.array(path[::-1])
        slopes = self.grid[path[:, 0], path[:, 1]].copy()
        if self.end is not None:
            slopes[-1] = self.end.slope
        return slopes

    def still(self):
        """The family that only does what its ends ask for."""
        if self.end is None or np.allclose(self.end.slope, self.start.slope):
            return Family(self.axis, [self.base], [self.start.slope])
        return Family(self.axis, [self.base, self.top], [self.start.slope, self.end.slope])

    def plan(self):
        """(``Family``, record)."""
        p, still = self.policy, self.still()
        total = overhang_mm2(self.s, self.mine, still, p)
        record = {'overhang_still_mm2': total, 'overhang_planned_mm2': total, 'leans': False,
                  'axis_xy_mm': self.axis.tolist(), 'tilt_limits': [], 'refusals': []}
        hopeless = math.cos(math.radians(max(p.support_angle_deg - p.support_tolerance_deg
                                             - p.max_tilt_deg, 0.0)))
        record['overhang_unavoidable_mm2'] = float(np.count_nonzero(
            -self.normals[:, 2] > hopeless) * self.area)
        if total <= 1.0 or record['overhang_unavoidable_mm2'] > (1.0 - p.min_gain) * total \
                or self.top - self.base < p.band_mm:
            return still, record
        record['tilt_limits'] = limits = self.limits()
        for _ in range(12):
            slopes = self._path(limits, total)
            if slopes is None:
                return still, record
            family = Family(self.axis, self.base + np.arange(self.bands + 1) * self.band, slopes)
            planned = overhang_mm2(self.s, self.mine, family, p)
            if planned > (1.0 - p.min_gain) * total:
                return still, record
            again = False
            for h in np.arange(self.base, float(family.coordinate(self.region_points).max()), 1.0):
                why = self.refused(family.plane(h))
                if why is None:
                    continue
                again = True
                record['refusals'].append({'reason': why, **family.plane(h).to_json()})
                for row in limits:                          # lower there, and plan again
                    if abs(row['height_mm'] - min(h, limits[-1]['height_mm'])) \
                            <= p.machine_band_mm:
                        row['limit_deg'] = [max(0.0, min(t, family.plane(h).tilt_deg)
                                                - p.tilt_step_deg) for t in row['limit_deg']]
            if not again:
                record.update(overhang_planned_mm2=planned, leans=family.leans)
                return family, record
        return still, record


def top_of(family, points):
    """Height on the axis where the last plane over these points is."""
    return float(family.coordinate(points).max())


def adaptive_planes(samples, machine, policy=None):
    """(layers, record): ``TrialLayer`` list from the bed to the top of the model, and the plan."""
    policy = LayerPolicy() if policy is None else policy
    family, record = Planner(samples, machine, policy).plan()
    record = {'policy': policy.to_json(), 'policy_sha256': policy.sha256(), **record,
              'family': family.to_json()}
    if not family.leans:
        return planar_layers(samples.height, policy.step_mm), record
    planes = family.planes(policy.step_mm, top_of(family, samples.vertices), policy.step_mm)
    return layers_of([BED] + planes, family.axis), record
