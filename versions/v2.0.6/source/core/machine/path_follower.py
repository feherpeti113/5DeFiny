"""Geometry-only automatic path follower for the mechanical simulator."""
from dataclasses import dataclass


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
