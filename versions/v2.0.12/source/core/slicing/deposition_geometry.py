"""Incremental plate-local geometry for already deposited model beads.

Each accepted straight rectangular bead is a solid oriented prism. An AABB
indexes candidates. Evidence levels (PATH-BRIDGE-01B, reviewed):

* ``NOZZLE_TIP_INSIDE_PRIOR_BEAD`` – the nozzle tip POINT lies strictly inside a prior
  bead. Every nozzle contains its own tip, so this is a collision for any nozzle shape.
* ``MODEL_SOLID_INTERIORS_INTERSECT`` – a modelled head body (heater block / head cover
  bounding box, or the nozzle body above its tip) shares an interior point with a prior
  bead at one sampled state: a collision of the MODEL solids (approximate geometry).
* ``*_SWEEP_DISJOINT`` – while the plate only translates (fixed motors, or one common
  shift of Z1–Z3) every head body moves affinely in the plate frame, so the AABB of its
  endpoint corners encloses the whole swept body; disjoint from every prior bead AABB
  ⇒ model separation over the WHOLE interval.
* anything else stays ``WORKPIECE_COLLISION_UNRESOLVED`` (sampling never certifies).

Nozzle body: the registry nozzle is the legacy ``CollisionWorld`` 2×2×4 mm box centred
on the tip (status APPROXIMATE), i.e. it reaches 2 mm BELOW the tip. A nozzle cannot
extend below its own tip, so the workpiece check uses that registry box clipped at the
tip plane (``NOZZLE_ABOVE_TIP_CLIP_V1``); the registry, the profile and the 02.7.6B
checker are not changed.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math

import numpy as np

from ..machine.boundary_search import Box, box_from_vertices
from ..machine.collision import Aabb, MaterialCell, MaterialSpatialIndex
from ..machine.motion_5d import JOINT_LINEAR_5D


WORKPIECE_GEOMETRY_VERSION = 'RECTANGULAR_PRIOR_BEADS_V2_NOZZLE_ABOVE_TIP'
NOZZLE_BODY_RULE = 'NOZZLE_ABOVE_TIP_CLIP_V1'
TIP_POINT = 'nozzle_tip'
NO_PRIOR_MATERIAL = 'NO_PRIOR_MATERIAL'
MODEL_WORKPIECE_CLEAR = 'MODEL_WORKPIECE_CLEAR'
WORKPIECE_COLLISION = 'WORKPIECE_COLLISION'
WORKPIECE_COLLISION_UNRESOLVED = 'WORKPIECE_COLLISION_UNRESOLVED'
HEAD_COMPONENTS = ('head_cover', 'heater_block', 'nozzle')
_MARGIN_MM = 1e-7
_SAMPLE_PARAMETERS = (0.0, 0.25, 0.5, 0.75, 1.0)


def _vector(value):
    point = np.asarray(value, dtype=float)
    if point.shape != (3,) or not np.isfinite(point).all():
        raise ValueError('A bead requires finite 3D coordinates')
    return point


@dataclass(frozen=True)
class BeadSegment:
    """Plate-local straight segment along the top centerline, in mm."""

    operation_id: str
    layer_id: str
    p0: tuple
    p1: tuple
    normal: tuple
    width_mm: float
    height_mm: float

    def __post_init__(self):
        if not self.operation_id or not self.layer_id:
            raise ValueError('A bead requires operation and layer identities')
        start, end, normal = (_vector(value) for value in (self.p0, self.p1, self.normal))
        length = np.linalg.norm(end - start)
        normal_length = np.linalg.norm(normal)
        if not math.isfinite(length) or length <= _MARGIN_MM:
            raise ValueError('A bead requires a finite, positive length')
        if not math.isfinite(normal_length) or normal_length <= 0:
            raise ValueError('A bead requires a usable layer normal')
        normal = normal / normal_length
        along = (end - start) / length
        cos = float(along @ normal)
        if abs(cos) > _MARGIN_MM:
            raise ValueError('The bead tangent must lie in its layer plane')
        normal = normal - cos * along
        normal /= np.linalg.norm(normal)
        for key, value in (('width_mm', self.width_mm), ('height_mm', self.height_mm)):
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f'A bead requires finite, positive {key}')
            object.__setattr__(self, key, float(value))
        for key, value in (('p0', start), ('p1', end), ('normal', normal)):
            object.__setattr__(self, key, tuple(float(x) for x in value))

    def box(self):
        start, end, normal = (np.asarray(value) for value in (self.p0, self.p1, self.normal))
        length = np.linalg.norm(end - start)
        along = (end - start) / length
        axes = np.column_stack((along, np.cross(normal, along), normal))
        half = np.array([length, self.width_mm, self.height_mm]) / 2.0
        center = start + (end - start) / 2.0 - half[2] * normal
        return Box(center, axes, half)


@dataclass(frozen=True)
class WorkpieceWitness:
    component: str
    deposited_operation_id: str
    deposited_layer_id: str
    u: float
    point_plate_mm: tuple
    point_model_mm: tuple


@dataclass(frozen=True)
class WorkpieceCheck:
    status: str
    reason: str
    prior_segments: int
    sampled_states: int = 0
    witness: WorkpieceWitness | None = None
    version: str = WORKPIECE_GEOMETRY_VERSION

    def to_json(self):
        return asdict(self)


def _strictly_inside(point, box):
    return bool(np.all(np.abs((point - box.center) @ box.axes) < box.half - _MARGIN_MM))


def _centerline_witness(bead, component):
    """Clip the bead centerline against an inset solid component box."""
    if np.any(component.half <= _MARGIN_MM) or np.any(bead.half <= _MARGIN_MM):
        return None
    if _strictly_inside(component.center, bead):
        return component.center

    # Positions t*half along the bead's center axis, with an interior margin.
    lower, upper = -bead.half[0] + _MARGIN_MM, bead.half[0] - _MARGIN_MM
    origin = (bead.center - component.center) @ component.axes
    direction = bead.axes[:, 0] @ component.axes
    for offset, velocity, half in zip(origin, direction, component.half):
        half -= _MARGIN_MM
        if abs(velocity) <= np.finfo(float).eps:
            if abs(offset) >= half:
                return None
            continue
        first, last = sorted(((-half - offset) / velocity, (half - offset) / velocity))
        lower, upper = max(lower, first), min(upper, last)
        if lower >= upper:
            return None
    point = bead.center + (lower + upper) / 2.0 * bead.axes[:, 0]
    if _strictly_inside(point, component) and _strictly_inside(point, bead):
        return point
    return None


class WorkpieceModel:
    """One bounded spatial index containing only previously accepted beads.

    Call ``check_segment`` before registering any material from that segment
    with ``deposit``. Flat support surfaces and non-head machine components
    are outside the scope of this prior-bead check.
    """

    def __init__(self, cell_size_mm=4.0, max_segments=100_000,
                 max_buckets_per_segment=4096, max_bucket_memberships=500_000,
                 max_query_buckets=300_000):
        if not math.isfinite(cell_size_mm) or cell_size_mm <= 0:
            raise ValueError('Spatial cells require a finite, positive size')
        limits = (max_segments, max_buckets_per_segment, max_bucket_memberships,
                  max_query_buckets)
        if any(type(limit) is not int or limit < 1 for limit in limits):
            raise ValueError('Spatial resource limits must be positive integers')
        self._index = MaterialSpatialIndex((), cell_size_mm)
        (self._max_segments, self._max_buckets_per_segment,
         self._max_bucket_memberships, self._max_query_buckets) = limits
        self._beads = {}
        self._last = None
        self._memberships = 0
        self._extent = None

    def _bucket_count(self, volume):
        # MaterialSpatialIndex applies the same floor and uses platform ints.
        scale = self._index.cell_size
        with np.errstate(over='ignore', invalid='ignore'):
            bounds = np.floor(np.array([volume.minimum, volume.maximum]) / scale)
        if not np.isfinite(bounds).all() or np.abs(bounds).max() >= 2 ** 62:
            return math.inf
        lows, highs = bounds.tolist()
        return math.prod(int(hi) - int(lo) + 1 for lo, hi in zip(lows, highs))

    def deposit(self, bead):
        """Commit an accepted bead. False means its addition would exceed a limit."""
        if not isinstance(bead, BeadSegment):
            raise TypeError('Expected a BeadSegment')
        if bead.operation_id in self._beads:
            raise ValueError('Duplicate bead operation identity')
        volume = Aabb.from_points(bead.box().corners()).expanded(_MARGIN_MM)
        memberships = self._bucket_count(volume)
        if (len(self._beads) >= self._max_segments
                or memberships > self._max_buckets_per_segment
                or self._memberships + memberships > self._max_bucket_memberships):
            return False
        self._index.add(MaterialCell(volume, bead.operation_id))
        self._beads[bead.operation_id] = bead
        self._last = bead
        self._memberships += memberships
        self._extent = volume if self._extent is None else Aabb(
            np.minimum(self._extent.minimum, volume.minimum),
            np.maximum(self._extent.maximum, volume.maximum))
        return True

    def stats(self):
        return {'segments': len(self._beads), 'index_cells': len(self._index.cells),
                'index_buckets': len(self._index._buckets),
                'index_bucket_memberships': self._memberships,
                'cell_size_mm': self._index.cell_size,
                'geometry': WORKPIECE_GEOMETRY_VERSION}

    @staticmethod
    def head_bodies(engine, q):
        """Modelled head bodies at state q (model frame): heater block and head cover from
        the registry, the nozzle box clipped at the tip plane, and the tip point."""
        bodies = engine.bodies_at(q)
        tip_z = engine.profile.nozzle_tip_world_z_mm
        if tip_z is None:
            raise ValueError('nozzle tip height missing from the profile')
        tip = engine.profile.world_to_model(np.array([q[0], q[1], tip_z], dtype=float))
        out = {}
        for part in HEAD_COMPONENTS:
            boxes = np.array(bodies.get(part, ()), dtype=float)
            if part == 'nozzle' and len(boxes):
                boxes = boxes.copy()
                boxes[..., 2] = np.maximum(boxes[..., 2], tip[2])   # clip at the tip plane
            out[part] = boxes
        return out, np.asarray(tip, dtype=float)

    def _local_contact(self, bead, pending, point, nozzle_tip):
        if pending is None or bead is not self._last or bead.layer_id != pending.layer_id:
            return False
        difference = np.asarray(bead.p1) - pending.p0
        if np.linalg.norm(difference) > _MARGIN_MM:
            return False
        radius = math.hypot(bead.width_mm / 2.0, bead.height_mm)
        return max(np.linalg.norm(point - bead.p1), np.linalg.norm(point - nozzle_tip)) <= radius + _MARGIN_MM

    def _candidates(self, volume):
        extent = self._extent
        if extent is None or not volume.overlaps(extent):
            return iter(())
        overlap = Aabb(np.maximum(volume.minimum, extent.minimum),
                       np.minimum(volume.maximum, extent.maximum))
        # query internally expands the search one cell in all directions.
        if self._bucket_count(overlap.expanded(self._index.cell_size)) > self._max_query_buckets:
            return None
        return (cell for cell in self._index.query(overlap) if overlap.overlaps(cell.volume))

    def _translation_sweep_disjoint(self, start, end):
        """start / end = (origin, basis, bodies, q, tip). The plate only translates, so
        every head corner moves affinely in the plate frame and the AABB of the endpoint
        corners (each in its own plate frame) encloses the swept convex body."""
        (o0, b0, s0, _, t0), (o1, b1, s1, _, t1) = start, end
        for part in HEAD_COMPONENTS:
            local = np.concatenate(((s0[part].reshape(-1, 3) - o0) @ b0,
                                    (s1[part].reshape(-1, 3) - o1) @ b1))
            bounds = Aabb.from_points(local).expanded(_MARGIN_MM)
            candidates = self._candidates(bounds)
            if candidates is None or next(candidates, None) is not None:
                return False
        return True

    @staticmethod
    def _plate_translates(motion_segment, start, end):
        """JOINT_LINEAR_5D with one common Z1–Z2–Z3 change (incl. none): the rigid plate
        keeps its orientation (kinematics: a common motor change translates Z only)."""
        if motion_segment.rule != JOINT_LINEAR_5D:
            return False
        d = np.asarray(motion_segment.q1[2:], float) - np.asarray(motion_segment.q0[2:], float)
        return (float(np.ptp(d)) <= 1e-12 and
                float(np.max(np.abs(start[1] - end[1]))) <= 1e-12)

    def check_segment(self, engine, motion_segment, *, kind='TRAVEL', pending_bead=None):
        """Check the modelled head (tip point, clipped nozzle, heater block, head cover)
        against all PRIOR modelled material (never against the pending bead)."""
        if kind not in ('TRAVEL', 'EXTRUDE') or (pending_bead is not None and kind != 'EXTRUDE'):
            raise ValueError('Expected TRAVEL or EXTRUDE with its prospective bead')
        if pending_bead is not None and not isinstance(pending_bead, BeadSegment):
            raise TypeError('Expected a BeadSegment for a prospective deposit')
        prior = len(self._beads)
        if not prior:
            return WorkpieceCheck(NO_PRIOR_MATERIAL, 'INDEX_EMPTY', prior)

        def pose(u):
            q = motion_segment.state_at(u, engine)
            state = engine.bed.forward_kinematics(np.asarray(q[2:]))
            bodies, tip = self.head_bodies(engine, q)
            return state.reference_point_world, state.basis, bodies, q, tip

        sampled = 0
        contact = None
        try:
            start, end = pose(0.0), pose(1.0)
            sampled = 2
            if any(part not in bodies or not len(bodies[part])
                   for _, _, bodies, _, _ in (start, end) for part in HEAD_COMPONENTS):
                return WorkpieceCheck(WORKPIECE_COLLISION_UNRESOLVED,
                                      'HEAD_GEOMETRY_MISSING', prior, sampled)
            translating = self._plate_translates(motion_segment, start, end)
            fixed = motion_segment.q0[2:] == motion_segment.q1[2:]
            if translating and self._translation_sweep_disjoint(start, end):
                return WorkpieceCheck(MODEL_WORKPIECE_CLEAR,
                                      'STATIONARY_PLATE_SWEEP_DISJOINT' if fixed
                                      else 'TRANSLATING_PLATE_SWEEP_DISJOINT', prior, sampled)

            for u in _SAMPLE_PARAMETERS:
                if u == 0.0:
                    origin, basis, parts, q, tip = start
                elif u == 1.0:
                    origin, basis, parts, q, tip = end
                else:
                    origin, basis, parts, q, tip = pose(u)
                    sampled += 1
                # 1) the tip point itself (shape independent)
                tip_local = (tip - origin) @ basis
                tip_box = Aabb.from_points(tip_local[None, :]).expanded(_MARGIN_MM)
                candidates = self._candidates(tip_box)
                if candidates is None:
                    return WorkpieceCheck(WORKPIECE_COLLISION_UNRESOLVED, 'RESOURCE_LIMIT',
                                          prior, sampled)
                for cell in candidates:
                    bead = self._beads[cell.label]
                    if _strictly_inside(tip_local, bead.box()):
                        return WorkpieceCheck(WORKPIECE_COLLISION, 'NOZZLE_TIP_INSIDE_PRIOR_BEAD',
                                              prior, sampled, WorkpieceWitness(
                                                  TIP_POINT, bead.operation_id, bead.layer_id, u,
                                                  tuple(float(x) for x in tip_local),
                                                  tuple(float(x) for x in tip)))
                # 2) modelled head bodies (approximate boxes)
                for component_id in HEAD_COMPONENTS:
                    for corners in parts.get(component_id, ()):
                        local = (corners - origin) @ basis
                        bounds = Aabb.from_points(local).expanded(_MARGIN_MM)
                        candidates = self._candidates(bounds)
                        if candidates is None:
                            return WorkpieceCheck(WORKPIECE_COLLISION_UNRESOLVED,
                                                  'RESOURCE_LIMIT', prior, sampled)
                        component = None
                        for cell in candidates:
                            if component is None:
                                component = box_from_vertices(local)
                            bead = self._beads[cell.label]
                            point = _centerline_witness(bead.box(), component)
                            if point is None:
                                continue
                            witness = WorkpieceWitness(
                                component_id, bead.operation_id, bead.layer_id, u,
                                tuple(float(x) for x in point),
                                tuple(float(x) for x in origin + point @ basis.T))
                            if component_id == 'nozzle' and pending_bead is not None and \
                                    self._local_contact(bead, pending_bead, point, tip_local):
                                contact = contact or witness
                                continue
                            return WorkpieceCheck(WORKPIECE_COLLISION,
                                                  'MODEL_SOLID_INTERIORS_INTERSECT',
                                                  prior, sampled, witness)
        except (ValueError, ArithmeticError):
            return WorkpieceCheck(WORKPIECE_COLLISION_UNRESOLVED, 'POSE_OR_BODY_UNRESOLVED',
                                  prior, sampled)
        reason = 'LOCAL_NOZZLE_CONTACT_UNRESOLVED' if contact else 'CONTINUOUS_SEPARATION_UNPROVEN'
        return WorkpieceCheck(WORKPIECE_COLLISION_UNRESOLVED, reason, prior, sampled, contact)
