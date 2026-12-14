import unittest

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


if __name__ == '__main__':
    unittest.main()
