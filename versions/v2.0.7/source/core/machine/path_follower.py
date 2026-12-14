"""Geometry-only automatic path follower for the mechanical simulator."""
from dataclasses import dataclass
import math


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

    def load_segments(self, segments, kind='external_perimeter'):
        self.targets = tuple(
            FollowTarget(point.x, point.y, point.z, point.nx, point.ny,
                         point.nz, segment.kind, point.layer)
            for segment in segments if segment.kind == kind
            for point in segment.points)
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
