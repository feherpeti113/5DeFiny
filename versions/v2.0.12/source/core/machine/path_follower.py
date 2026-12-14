"""Geometry-only automatic path follower for the mechanical simulator."""
from __future__ import annotations

from dataclasses import dataclass
import math
from itertools import count

try:
    from core.path import motion_type_for_kind, TRAVEL
except ImportError:  # direct module loading in focused tests
    TRAVEL = 'TRAVEL'

    def motion_type_for_kind(kind):
        return {'external_perimeter': 'PERIMETER',
                'infill': 'INFILL', 'support': 'SUPPORT',
                'travel': TRAVEL}.get(str(kind).lower(),
                                      str(kind).upper())


_TARGET_IDS = count()


@dataclass(frozen=True)
class FollowTarget:
    """A geometric target point copied from a slicer path."""
    x: float
    y: float
    z: float
    nx: float
    ny: float
    nz: float
    segment_kind: str = 'external_perimeter'
    layer: int = 0
    segment_id: int | str | None = None
    island_id: int | str | None = None
    layer_id: int | None = None
    motion_type: str | None = None
    extruding: bool | None = None

    def __post_init__(self):
        if self.segment_id is None:
            object.__setattr__(self, 'segment_id', next(_TARGET_IDS))
        if self.layer_id is None:
            object.__setattr__(self, 'layer_id', int(self.layer))
        motion_type = self.motion_type or motion_type_for_kind(self.segment_kind)
        object.__setattr__(self, 'motion_type', motion_type)
        if motion_type == TRAVEL:
            object.__setattr__(self, 'extruding', False)
        elif self.extruding is None:
            object.__setattr__(self, 'extruding', motion_type != TRAVEL)


def build_orientation_test_path(samples_per_stage=8):
    """Build a short, extrusion-free four-stage orientation probe path.

    Stages use 0°/0°, 10°/45°, 20°/135° and 0°/0°.  The XY points are
    continuous between stages and the local Z value is high enough for the
    fixed-head physical profile to test actuator feasibility independently of
    a real STL.
    """
    samples_per_stage = int(samples_per_stage)
    if samples_per_stage < 2:
        raise ValueError('At least two samples per orientation stage are required')
    stages = ((0.0, 0.0), (10.0, 45.0), (20.0, 135.0), (0.0, 0.0))
    targets = []
    start_x, start_y = -5.0, -5.0
    for stage, (tilt_deg, rotation_deg) in enumerate(stages):
        end_x, end_y = start_x + 3.0, start_y + 1.0
        tilt = math.radians(tilt_deg)
        rotation = math.radians(rotation_deg)
        normal = (math.sin(tilt) * math.cos(rotation),
                  math.sin(tilt) * math.sin(rotation), math.cos(tilt))
        for sample in range(samples_per_stage):
            ratio = sample / (samples_per_stage - 1)
            targets.append(FollowTarget(
                start_x + (end_x - start_x) * ratio,
                start_y + (end_y - start_y) * ratio,
                50.0, normal[0], normal[1], normal[2],
                segment_kind='orientation_test', layer=stage))
        start_x, start_y = end_x, end_y
    return tuple(targets)


class ToolpathFollower:
    """Step through generated perimeter points without assuming machine IK."""

    def __init__(self):
        self.targets = ()
        self.index = 0
        self.running = False

    def load_segments(self, segments, kind='external_perimeter',
                      include_travel=False):
        """Load targets without erasing contour and layer boundaries.

        The default keeps the historical perimeter-only follower.  Callers
        that need a complete machine motion stream can pass ``kind=None`` and
        ``include_travel=True``.  Travel targets are explicit and never carry
        extrusion, so they cannot become deposited material.
        """
        selected = []
        for source_index, segment in enumerate(segments):
            segment_kind = getattr(segment, 'kind', '')
            segment_motion = getattr(segment, 'motion_type', None)
            if kind is not None and segment_kind != kind \
                    and segment_motion != kind:
                continue
            points = tuple(getattr(segment, 'points', ()))
            if not points:
                continue
            segment_id = getattr(segment, 'segment_id', None)
            if segment_id is None:
                segment_id = source_index
            selected.append((
                segment,
                segment_id,
                points,
                segment_kind,
                segment_motion,
                getattr(segment, 'island_id', None),
                getattr(segment, 'layer_id', points[0].layer),
                getattr(segment, 'extruding', None),
            ))

        targets = []
        previous = None
        for (segment, segment_id, points, segment_kind, segment_motion,
             island_id, layer_id, extruding) in selected:
            first = points[0]
            previous_extruding = False
            if previous:
                previous_motion = previous[4] or motion_type_for_kind(previous[3])
                previous_extruding = bool(
                    previous[7] if previous[7] is not None
                    else previous_motion != TRAVEL)
            current_motion = segment_motion or motion_type_for_kind(segment_kind)
            current_extruding = bool(
                extruding if extruding is not None
                else current_motion != TRAVEL)
            if include_travel and previous is not None \
                    and previous_extruding and current_extruding:
                last = previous[2][-1]
                distance = math.dist((last.x, last.y, last.z),
                                     (first.x, first.y, first.z))
                if distance > 1e-9:
                    targets.append(FollowTarget(
                        first.x, first.y, first.z, first.nx, first.ny,
                        first.nz, 'travel', first.layer,
                        segment_id=f'travel:{previous[1]}:{segment_id}',
                        island_id=None, layer_id=first.layer,
                        motion_type=TRAVEL, extruding=False))
            for point in points:
                targets.append(FollowTarget(
                    point.x, point.y, point.z, point.nx, point.ny,
                    point.nz, segment_kind, point.layer,
                    segment_id=segment_id,
                    island_id=island_id,
                    layer_id=layer_id,
                    motion_type=segment_motion,
                    extruding=extruding))
            previous = (segment, segment_id, points, segment_kind,
                        segment_motion, island_id, layer_id, extruding)
        self.targets = tuple(targets)
        self.index = 0
        self.running = False

    @property
    def total(self):
        return len(self.targets)

    @property
    def current(self):
        if not self.targets or self.index >= len(self.targets):
            return None
        return self.targets[self.index]

    def start(self):
        if self.total:
            if self.index >= self.total:
                self.index = 0
            self.running = True

    def pause(self):
        self.running = False

    def stop(self):
        self.running = False
        self.index = 0

    def advance(self, steps=1):
        if not self.running or not self.targets:
            return self.current
        self.index = min(self.index + max(1, int(steps)), self.total - 1)
        if self.index >= self.total - 1:
            self.running = False
        return self.current
