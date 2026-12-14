import unittest
import sys
from pathlib import Path

import trimesh

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':               # fresh child: active source only
    sys.path.insert(0, str(SOURCE))
    from core.path import INFILL, PERIMETER, TRAVEL, build_island_records
    from core.slicer import generate_planar_segments


class PathTopologyTests(unittest.TestCase):
    @staticmethod
    def two_island_mesh():
        first = trimesh.creation.box(extents=(4.0, 4.0, 1.0))
        first.apply_translation((-10.0, 0.0, 0.5))
        second = trimesh.creation.box(extents=(4.0, 4.0, 1.0))
        second.apply_translation((10.0, 0.0, 0.5))
        return trimesh.util.concatenate([first, second])

    def test_two_contours_have_distinct_islands_and_no_bridge(self):
        segments = generate_planar_segments(
            self.two_island_mesh(), layer_height=1.0,
            include_infill=False, path_step_mm=1.0)
        perimeters = [segment for segment in segments
                      if segment.motion_type == PERIMETER]

        self.assertEqual(len(perimeters), 2)
        self.assertEqual({segment.island_id for segment in perimeters}, {0, 1})
        self.assertTrue(all(segment.extruding for segment in perimeters))
        self.assertNotEqual(perimeters[0].segment_id, perimeters[1].segment_id)
        self.assertGreater(
            ((perimeters[1].points[0].x - perimeters[0].points[-1].x) ** 2
             + (perimeters[1].points[0].y - perimeters[0].points[-1].y) ** 2)
            ** 0.5,
            19.0 - 1e-6)

    def test_travel_is_explicit_and_non_extruding(self):
        segments = generate_planar_segments(
            self.two_island_mesh(), layer_height=1.0,
            include_infill=False, include_travel=True, path_step_mm=1.0)
        travel = [segment for segment in segments if segment.motion_type == TRAVEL]
        self.assertTrue(travel)
        self.assertTrue(all(not segment.extruding for segment in travel))
        self.assertTrue(all(segment.kind == 'travel' for segment in travel))
        self.assertTrue(all(segment.layer_id == segment.points[0].layer
                            for segment in travel))

    def test_continuous_segment_points_are_extruding(self):
        segments = generate_planar_segments(
            trimesh.creation.box(extents=(8.0, 8.0, 1.0)),
            layer_height=1.0, include_infill=False, path_step_mm=1.0)
        perimeter = next(segment for segment in segments
                         if segment.motion_type == PERIMETER)
        self.assertGreaterEqual(len(perimeter.points), 2)
        self.assertEqual(perimeter.layer_id, 0)
        self.assertTrue(perimeter.extruding)

    def test_infill_keeps_its_motion_category(self):
        segments = generate_planar_segments(
            trimesh.creation.box(extents=(8.0, 8.0, 1.0)),
            layer_height=1.0, include_infill=True, path_step_mm=1.0)
        self.assertTrue(any(segment.motion_type == INFILL
                            and segment.extruding for segment in segments))

    def test_island_records_keep_geometry_orientation_and_remaining_material(self):
        segments = generate_planar_segments(
            self.two_island_mesh(), layer_height=1.0,
            include_infill=False, path_step_mm=1.0)

        records = build_island_records(segments)

        self.assertEqual(len(records), 2)
        self.assertEqual({record.island_id for record in records}, {0, 1})
        self.assertTrue(all(record.region_xy for record in records))
        self.assertTrue(all(record.height_range[1] >= record.height_range[0]
                            for record in records))
        self.assertTrue(all(record.remaining_material_length_mm > 0.0
                            for record in records))
        self.assertTrue(all(abs(record.required_orientation[2] - 1.0) < 1e-9
                            for record in records))


CHILD_CASES = ('PathTopologyTests',)


class ActivePathTopologyTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_path_topology(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActivePathTopologyTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActivePathTopologyTests, CHILD_CASES)
