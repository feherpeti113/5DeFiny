import unittest

from core.path import PathPoint, PathSegment

try:
    from .path_follower import ToolpathFollower
except ImportError:  # unittest discovery from this directory
    from path_follower import ToolpathFollower


class _Point:
    def __init__(self, x, y, z, layer=0):
        self.x, self.y, self.z = x, y, z
        self.nx, self.ny, self.nz = 0.0, 0.0, 1.0
        self.layer = layer


class _Segment:
    def __init__(self, kind, points):
        self.kind, self.points = kind, tuple(points)


class ToolpathFollowerTests(unittest.TestCase):
    def test_follows_only_perimeter_points(self):
        follower = ToolpathFollower()
        follower.load_segments([
            _Segment('external_perimeter', [_Point(1, 2, 0), _Point(2, 2, 0)]),
            _Segment('infill', [_Point(3, 3, 0)]),
        ])
        self.assertEqual(follower.total, 2)
        follower.start()
        self.assertEqual(follower.current.x, 1)
        follower.advance()
        self.assertEqual(follower.current.x, 2)
        self.assertFalse(follower.running)

    def test_segment_boundaries_are_retained(self):
        follower = ToolpathFollower()
        first = _Segment('external_perimeter', [
            _Point(0, 0, 0), _Point(1, 0, 0)])
        second = _Segment('external_perimeter', [
            _Point(20, 0, 0), _Point(21, 0, 0)])

        follower.load_segments([first, second])

        self.assertEqual(follower.total, 4)
        self.assertEqual(follower.targets[0].segment_id,
                         follower.targets[1].segment_id)
        self.assertNotEqual(follower.targets[1].segment_id,
                            follower.targets[2].segment_id)
        self.assertTrue(all(target.extruding for target in follower.targets))

    def test_explicit_travel_target_is_non_extruding(self):
        follower = ToolpathFollower()
        first = _Segment('external_perimeter', [
            _Point(0, 0, 0), _Point(1, 0, 0)])
        second = _Segment('external_perimeter', [
            _Point(20, 0, 0), _Point(21, 0, 0)])

        follower.load_segments([first, second], include_travel=True)

        travel = [target for target in follower.targets
                  if target.motion_type == 'TRAVEL']
        self.assertEqual(len(travel), 1)
        self.assertFalse(travel[0].extruding)
        self.assertNotEqual(follower.targets[1].segment_id,
                            follower.targets[2].segment_id)

    def test_perimeter_travel_infill_keep_source_types(self):
        follower = ToolpathFollower()
        segments = [
            PathSegment('external_perimeter', (
                PathPoint(0, 0.0, 0.0, 0.0),
                PathPoint(0, 1.0, 0.0, 0.0)),
                segment_id='perimeter-1', island_id=4, layer_id=0,
                motion_type='PERIMETER', extruding=True),
            PathSegment('travel', (
                PathPoint(0, 1.0, 0.0, 0.0),
                PathPoint(0, 3.0, 0.0, 0.0)),
                segment_id='travel-1', island_id=None, layer_id=0,
                motion_type='TRAVEL', extruding=False),
            PathSegment('infill', (
                PathPoint(0, 3.0, 0.0, 0.0),
                PathPoint(0, 4.0, 0.0, 0.0)),
                segment_id='infill-1', island_id=9, layer_id=0,
                motion_type='INFILL', extruding=True),
        ]

        follower.load_segments(segments, kind=None, include_travel=True)

        self.assertEqual(
            [(target.segment_id, target.segment_kind, target.motion_type,
              target.island_id, target.layer_id, target.extruding)
             for target in follower.targets],
            [
                ('perimeter-1', 'external_perimeter', 'PERIMETER', 4, 0, True),
                ('perimeter-1', 'external_perimeter', 'PERIMETER', 4, 0, True),
                ('travel-1', 'travel', 'TRAVEL', None, 0, False),
                ('travel-1', 'travel', 'TRAVEL', None, 0, False),
                ('infill-1', 'infill', 'INFILL', 9, 0, True),
                ('infill-1', 'infill', 'INFILL', 9, 0, True),
            ])
        self.assertEqual(
            sum(target.motion_type == 'TRAVEL' for target in follower.targets),
            2)


if __name__ == '__main__':
    unittest.main()
