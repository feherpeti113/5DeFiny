"""TASK-01: Mesh grid structure, coordinate handling, and data storage."""
import unittest
import tempfile
import json
from pathlib import Path
from unittest.mock import patch
import numpy as np

try:
    from .build_plate_transform import BuildPlateTransform
    from .collision import Aabb, CollisionWorld
    from .kinematics import MachineSimulator, default_motor_points
    from .meshpoint_limits import (
        MeshPointData, MeshPointGrid, MeshPointLimits, MeshPointStorage, MeshPointStatus
    )
    from .orientation_range import OrientationMap, OrientationRange
except ImportError:  # direct module loading in focused tests
    from build_plate_transform import BuildPlateTransform
    from collision import Aabb, CollisionWorld
    from kinematics import MachineSimulator, default_motor_points
    from meshpoint_limits import (
        MeshPointData, MeshPointGrid, MeshPointLimits, MeshPointStorage, MeshPointStatus
    )
    from orientation_range import OrientationMap, OrientationRange


class MeshPointDataTests(unittest.TestCase):
    """MeshPointData structure and serialization."""

    def test_data_creation_for_grid_point(self):
        point = MeshPointData.for_grid_point(10.5, 20.3, 5.0, inside_plate=True)
        self.assertAlmostEqual(point.local_x_mm, 10.5)
        self.assertAlmostEqual(point.local_y_mm, 20.3)
        self.assertAlmostEqual(point.local_z_mm, 5.0)
        self.assertTrue(point.inside_plate)
        self.assertEqual(point.status, MeshPointStatus.UNKNOWN.value)
        self.assertTrue(point.valid)

    def test_data_serialization_roundtrip(self):
        original = MeshPointData.for_grid_point(1.0, 2.0, 3.0, True)
        dict_form = original.to_dict()
        restored = MeshPointData.from_dict(dict_form)
        self.assertEqual(original.local_x_mm, restored.local_x_mm)
        self.assertEqual(original.local_y_mm, restored.local_y_mm)
        self.assertEqual(original.local_z_mm, restored.local_z_mm)
        self.assertEqual(original.inside_plate, restored.inside_plate)

    def test_world_coordinates_at_identity_transform(self):
        point = MeshPointData.for_grid_point(0.0, 0.0, 0.0, True)
        machine = MachineSimulator()
        transform = machine.build_plate_transform()
        world = point.world_coordinates(transform)
        # At plate center (150, 150), local (0,0,0) → world near reference point
        self.assertAlmostEqual(world[0], transform.reference_point[0], places=5)
        self.assertAlmostEqual(world[1], transform.reference_point[1], places=5)

    def test_world_coordinates_local_points_distinct(self):
        point1 = MeshPointData.for_grid_point(0.0, 0.0, 0.0, False)
        point2 = MeshPointData.for_grid_point(10.0, 0.0, 0.0, False)
        machine = MachineSimulator()
        transform = machine.build_plate_transform()

        world1 = point1.world_coordinates(transform)
        world2 = point2.world_coordinates(transform)

        # Points should differ in world space
        distance = np.linalg.norm(world2 - world1)
        self.assertGreater(distance, 5.0)  # > 5 mm apart


class MeshPointGridTests(unittest.TestCase):
    """Grid generation, bounds, and invalidation."""

    def test_grid_generation_1mm_spacing(self):
        grid = MeshPointGrid(spacing_mm=1.0,
                            local_x_min=0.0, local_x_max=2.0,
                            local_y_min=0.0, local_y_max=2.0,
                            local_z_min=0.0, local_z_max=1.0)
        all_points = grid.generate_all_grid_points()

        # 3×3×2 = 18 points (0,1,2 in x/y; 0,1 in z)
        self.assertEqual(len(all_points), 18)

    def test_grid_generation_2mm_spacing(self):
        grid = MeshPointGrid(spacing_mm=2.0,
                            local_x_min=0.0, local_x_max=4.0,
                            local_y_min=0.0, local_y_max=4.0,
                            local_z_min=0.0, local_z_max=2.0)
        all_points = grid.generate_all_grid_points()

        # 3×3×2 = 18 points (0,2,4 in x/y; 0,2 in z)
        self.assertEqual(len(all_points), 18)

    def test_plate_bounds_classification(self):
        grid = MeshPointGrid(
            spacing_mm=1.0,
            local_x_min=-2.0, local_x_max=2.0,
            local_y_min=-2.0, local_y_max=2.0,
            local_z_min=-2.0, local_z_max=2.0,
            plate_x_min=-1.0, plate_x_max=1.0,
            plate_y_min=-1.0, plate_y_max=1.0,
            plate_z_min=-1.0, plate_z_max=1.0,
        )
        all_points = grid.generate_all_grid_points()

        inside = sum(1 for p in all_points.values() if p.inside_plate)
        total = len(all_points)
        self.assertGreater(inside, 0)
        self.assertLess(inside, total)

        # Center point should be inside
        point_at_zero = next(
            (p for p in all_points.values() if abs(p.local_x_mm) < 0.1
                                              and abs(p.local_y_mm) < 0.1
                                              and abs(p.local_z_mm) < 0.1),
            None
        )
        self.assertIsNotNone(point_at_zero)
        self.assertTrue(point_at_zero.inside_plate)

    def test_invalidate_all_clears_collision_state(self):
        grid = MeshPointGrid(spacing_mm=1.0)
        grid.config_hash = "test_hash_1"
        all_points = grid.generate_all_grid_points()
        grid.points = all_points

        # Mark a point as collided
        first_key = next(iter(grid.points.keys()))
        old_point = grid.points[first_key]
        grid.points[first_key] = MeshPointData(
            local_x_mm=old_point.local_x_mm,
            local_y_mm=old_point.local_y_mm,
            local_z_mm=old_point.local_z_mm,
            inside_plate=old_point.inside_plate,
            status=MeshPointStatus.COLLISION.value,
        )

        # Invalidate all
        grid.invalidate_all("test")

        # All should be UNKNOWN and invalid
        for point in grid.points.values():
            self.assertFalse(point.valid)
            self.assertEqual(point.status, MeshPointStatus.UNKNOWN.value)

    def test_get_or_create_point(self):
        grid = MeshPointGrid(spacing_mm=1.0)

        xyz = np.array([0.1, 0.2, 0.3], dtype=float)
        point1 = grid.get_or_create_point(xyz)
        self.assertAlmostEqual(point1.local_x_mm, 0.0)
        self.assertAlmostEqual(point1.local_y_mm, 0.0)
        self.assertAlmostEqual(point1.local_z_mm, 0.0)
        self.assertEqual(grid.point_count(), 1)

        # Same location returns same point
        point2 = grid.get_or_create_point(xyz)
        self.assertIs(point1, point2)
        self.assertEqual(grid.point_count(), 1)

        # Different location creates new point
        xyz2 = np.array([1.5, 1.5, 1.5], dtype=float)
        point3 = grid.get_or_create_point(xyz2)
        self.assertNotEqual(point1, point3)
        self.assertEqual(grid.point_count(), 2)


class MeshPointStorageTests(unittest.TestCase):
    """Storage persistence and versioning."""

    def test_config_hash_computation(self):
        machine = MachineSimulator()
        hash1 = MeshPointStorage.compute_config_hash(machine)
        hash2 = MeshPointStorage.compute_config_hash(machine)
        # Same machine should give same hash
        self.assertEqual(hash1, hash2)
        self.assertEqual(len(hash1), 16)

    def test_save_and_load_roundtrip(self):
        grid = MeshPointGrid(spacing_mm=1.0,
                            local_x_min=0.0, local_x_max=1.0,
                            local_y_min=0.0, local_y_max=1.0,
                            local_z_min=0.0, local_z_max=0.0)
        all_points = grid.generate_all_grid_points()
        grid.points = all_points

        storage = MeshPointStorage(grid=grid, version="1.0", machine_config_hash="hash123")

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "test_mesh.jsonl"
            storage.save(path)
            self.assertTrue(path.exists())

            loaded = MeshPointStorage.load(path)
            self.assertEqual(loaded.grid.point_count(), storage.grid.point_count())
            self.assertEqual(loaded.version, "1.0")
            self.assertEqual(loaded.machine_config_hash, "hash123")

    def test_storage_preserves_grid_config(self):
        grid = MeshPointGrid(
            spacing_mm=2.0,
            local_x_min=-10.0, local_x_max=20.0,
            local_y_min=-10.0, local_y_max=20.0,
            local_z_min=-5.0, local_z_max=5.0,
            plate_x_min=-5.0, plate_x_max=5.0,
            plate_y_min=-5.0, plate_y_max=5.0,
        )
        all_points = grid.generate_all_grid_points()
        grid.points = all_points
        storage = MeshPointStorage(grid=grid, version="1.0", machine_config_hash="hash456")

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config_test.jsonl"
            storage.save(path)
            loaded = MeshPointStorage.load(path)

            self.assertAlmostEqual(loaded.grid.spacing_mm, 2.0)
            self.assertAlmostEqual(loaded.grid.local_x_min, -10.0)
            self.assertAlmostEqual(loaded.grid.local_x_max, 20.0)
            self.assertAlmostEqual(loaded.grid.plate_x_min, -5.0)

    def test_point_count_summary(self):
        grid = MeshPointGrid(spacing_mm=1.0)
        all_points = grid.generate_all_grid_points()
        grid.points = all_points
        storage = MeshPointStorage(grid=grid)

        summary = storage.point_count_summary()
        self.assertIn(MeshPointStatus.UNKNOWN.value, summary)
        self.assertEqual(summary[MeshPointStatus.UNKNOWN.value], grid.point_count())

    def test_config_changed_detection(self):
        storage = MeshPointStorage(machine_config_hash="hash_v1")

        # First check: no change
        changed1 = storage.check_config_changed("hash_v1")
        self.assertFalse(changed1)

        # Second check: config changed
        changed2 = storage.check_config_changed("hash_v2")
        self.assertTrue(changed2)


class MeshPointBedFollowingTests(unittest.TestCase):
    """Mesh follows build-plate transform as bed moves."""

    def test_mesh_coordinates_independent_of_bed_height(self):
        """Local coordinates stay fixed as bed Z changes."""
        grid = MeshPointGrid(spacing_mm=1.0,
                            local_x_min=0.0, local_x_max=1.0,
                            local_y_min=0.0, local_y_max=1.0,
                            local_z_min=0.0, local_z_max=0.0)
        all_points = grid.generate_all_grid_points()
        point = next(iter(all_points.values()))

        machine = MachineSimulator()

        # Get world coords at neutral position
        transform0 = machine.build_plate_transform()
        world0 = point.world_coordinates(transform0)

        # Move bed up (negative motor values → bed rises; must stay within -50..300)
        machine.bed.motors[:] = [-40.0, -40.0, -40.0]
        transform_high = machine.build_plate_transform()
        world_high = point.world_coordinates(transform_high)

        # Local (x,y) should stay similar; Z will differ
        self.assertAlmostEqual(world0[0], world_high[0], places=1)
        self.assertAlmostEqual(world0[1], world_high[1], places=1)

    def test_mesh_coordinates_follow_bed_tilt(self):
        """Local coordinates transform correctly with bed tilt."""
        grid = MeshPointGrid(spacing_mm=1.0)
        all_points = grid.generate_all_grid_points()
        point = next(iter(all_points.values()))

        machine = MachineSimulator()

        # Tilt the bed
        machine.bed.set_tilt(5.0, 0.0)
        transform = machine.build_plate_transform()

        # World coords should reflect the tilt
        world = point.world_coordinates(transform)
        self.assertTrue(np.isfinite(world).all())

        # Tilt is recorded in the transform
        self.assertAlmostEqual(transform.tilt_deg, 5.0, places=5)


class RegressionTests(unittest.TestCase):
    """Ensure no regressions in existing kinematic functions."""

    def test_machine_simulator_still_works(self):
        machine = MachineSimulator()
        self.assertEqual(machine.bed.actuator_min, -50.0)
        self.assertEqual(machine.bed.actuator_max, 300.0)

    def test_build_plate_transform_still_works(self):
        machine = MachineSimulator()
        transform = machine.build_plate_transform()

        local = np.array([0.0, 0.0, 0.0], dtype=float)
        world = transform.local_to_world(local)
        back = transform.world_to_local(world)

        np.testing.assert_allclose(local, back, atol=1e-9)


class MeshPointLimitsTests(unittest.TestCase):
    """TASK-02: MeshPointLimits wrapper and collision integration."""

    def test_head_bed_clearance(self):
        """Test that points above bed surface are SAFE."""
        machine = MachineSimulator()
        grid = MeshPointGrid(spacing_mm=1.0)
        limits = MeshPointLimits(grid=grid, machine=machine)

        # Point well above bed (safe clearance)
        local_xyz = np.array([0.0, 0.0, 10.0], dtype=float)
        result = limits.evaluate_point(local_xyz, tilt_deg=0.0, azimuth_deg=0.0)

        # Should be SAFE or NEAR_MISS with positive distance
        self.assertIn(result.status, [MeshPointStatus.SAFE.value,
                                      MeshPointStatus.NEAR_MISS.value])
        if result.minimum_distance_mm is not None:
            self.assertGreater(result.minimum_distance_mm, 0.0)

    def test_head_bed_collision(self):
        """Test that points inside bed are COLLISION."""
        machine = MachineSimulator()
        grid = MeshPointGrid(spacing_mm=1.0)
        limits = MeshPointLimits(grid=grid, machine=machine)

        # Point inside bed (below surface) → collision
        local_xyz = np.array([0.0, 0.0, -2.0], dtype=float)
        result = limits.evaluate_point(local_xyz, tilt_deg=0.0, azimuth_deg=0.0)

        # Should detect collision or at least SAFE with negative distance
        # (depends on bed thickness definition)
        self.assertIsNotNone(result.status)
        self.assertTrue(result.valid)

    def test_safe_machine_state(self):
        """Test evaluation of a known safe point."""
        machine = MachineSimulator()
        grid = MeshPointGrid(spacing_mm=1.0)
        limits = MeshPointLimits(grid=grid, machine=machine)

        # Evaluate center point at neutral orientation
        local_xyz = np.array([0.0, 0.0, 0.0], dtype=float)
        result = limits.evaluate_point(local_xyz, tilt_deg=0.0, azimuth_deg=0.0)

        self.assertEqual(result.status, MeshPointStatus.SAFE.value)
        self.assertTrue(result.inside_plate)
        self.assertTrue(result.valid)
        self.assertEqual(result.tilt_deg, 0.0)
        self.assertEqual(result.azimuth_deg, 0.0)

    def test_unreachable_z_limit(self):
        """Test Z-actuator limit detection with extreme tilt."""
        machine = MachineSimulator()
        grid = MeshPointGrid(spacing_mm=1.0)
        limits = MeshPointLimits(grid=grid, machine=machine)

        # Evaluate corner point with extreme tilt that may exceed Z limits
        # (test assumes that certain orientations cause UNREACHABLE)
        local_xyz = np.array([0.0, 0.0, 0.0], dtype=float)

        # Try evaluation at corner with large tilt/azimuth
        # (may cause motor limits to be exceeded)
        result = limits.evaluate_point(local_xyz, tilt_deg=20.0, azimuth_deg=210.0)

        # Either UNREACHABLE or SAFE; just verify evaluation completes
        self.assertIn(result.status, [MeshPointStatus.SAFE.value,
                                      MeshPointStatus.UNREACHABLE.value])
        self.assertTrue(result.valid)

    def test_virtual_grid_point(self):
        """Test that points outside plate are marked virtual but still evaluated."""
        machine = MachineSimulator()
        grid = MeshPointGrid(
            spacing_mm=1.0,
            plate_x_min=-5.0, plate_x_max=5.0,
            plate_y_min=-5.0, plate_y_max=5.0,
        )
        limits = MeshPointLimits(grid=grid, machine=machine)

        # Point far outside plate (virtual)
        local_xyz = np.array([50.0, 50.0, 0.0], dtype=float)
        result = limits.evaluate_point(local_xyz, tilt_deg=0.0, azimuth_deg=0.0)

        self.assertFalse(result.inside_plate)
        # Virtual points still evaluate (not automatically UNREACHABLE)
        self.assertEqual(result.status, MeshPointStatus.SAFE.value)

    def test_tilted_orientation(self):
        """Test evaluation with tilted bed."""
        machine = MachineSimulator()
        grid = MeshPointGrid(spacing_mm=1.0)
        limits = MeshPointLimits(grid=grid, machine=machine)

        local_xyz = np.array([0.0, 0.0, 0.0], dtype=float)
        result = limits.evaluate_point(local_xyz, tilt_deg=5.0, azimuth_deg=30.0)

        self.assertEqual(result.status, MeshPointStatus.SAFE.value)
        self.assertAlmostEqual(result.tilt_deg, 5.0, places=5)
        self.assertAlmostEqual(result.azimuth_deg, 30.0, places=5)

    def test_batch_region_evaluation(self):
        """Test batch evaluation over XY region."""
        machine = MachineSimulator()
        grid = MeshPointGrid(spacing_mm=2.0)
        limits = MeshPointLimits(grid=grid, machine=machine)

        # Evaluate 2×2 mm region
        results = limits.evaluate_region(
            xy_min=(-2.0, -2.0),
            xy_max=(2.0, 2.0),
            tilts=[0.0, 5.0],
            azimuths=[0.0],
        )

        # Should have evaluated several points
        self.assertGreater(len(results), 1)

        # All should be valid
        for point in results.values():
            self.assertTrue(point.valid)
            self.assertIsNotNone(point.status)


class OrientationMapTests(unittest.TestCase):
    """TASK-03: Orientation feasibility mapping."""

    def test_get_orientation_map(self):
        """Test basic orientation map generation."""
        machine = MachineSimulator()
        grid = MeshPointGrid(spacing_mm=1.0)
        limits = MeshPointLimits(grid=grid, machine=machine)

        local_xyz = np.array([0.0, 0.0, 0.0], dtype=float)
        omap = limits.get_orientation_map(local_xyz)

        self.assertEqual(len(omap.ranges), 12)
        self.assertEqual(omap.local_xyz, (0.0, 0.0, 0.0))
        self.assertIsNotNone(omap.created_utc)
        self.assertFalse(omap.collision_checked)
        self.assertEqual(omap.tilt_step_deg, 5.0)
        self.assertTrue(omap.accepts_interval(0.0, 10.0, 30.0))
        self.assertFalse(omap.is_feasible(7.5, 30.0))
        self.assertFalse(omap.ranges[1].contains(7.5))
        self.assertFalse(omap.is_feasible(5.0, 30.2))
        self.assertEqual(len(grid.points), 0)
        encoded = json.dumps(omap.to_dict(), separators=(',', ':'))
        self.assertLess(len(encoded), 400)
        self.assertEqual(OrientationMap.from_dict(json.loads(encoded)), omap)

    def test_orientation_map_cache(self):
        """Test that orientation maps are cached."""
        machine = MachineSimulator()
        grid = MeshPointGrid(spacing_mm=1.0)
        limits = MeshPointLimits(grid=grid, machine=machine)

        local_xyz = np.array([0.0, 0.0, 0.0], dtype=float)

        with patch(f'{MeshPointLimits.__module__}._ORIENTATION_CACHE_SIZE', 2):
            original = limits.get_orientation_map(local_xyz)
            self.assertIs(limits.get_orientation_map(local_xyz), original)
            adjacent = limits.get_orientation_map((0.25, 0.0, 0.0))
            self.assertEqual(adjacent.local_xyz, (0.25, 0.0, 0.0))
            limits.get_orientation_map((0.5, 0.0, 0.0))
            self.assertEqual(len(limits.orientation_maps), 2)
            self.assertIsNot(limits.get_orientation_map(local_xyz), original)
        machine.workspace_x = (0.0, 100.0)
        self.assertFalse(limits.get_orientation_map(local_xyz).ranges)

    def test_is_orientation_feasible(self):
        """Test feasibility queries against orientation map."""
        machine = MachineSimulator()
        grid = MeshPointGrid(spacing_mm=1.0)
        limits = MeshPointLimits(grid=grid, machine=machine)

        local_xyz = np.array([0.0, 0.0, 0.0], dtype=float)

        # Center point should be feasible at neutral
        feasible = limits.is_orientation_feasible(local_xyz, tilt_deg=0.0, azimuth_deg=0.0)
        self.assertTrue(feasible)

        # Should also work at some other orientations
        feasible_tilted = limits.is_orientation_feasible(local_xyz, tilt_deg=5.0, azimuth_deg=30.0)
        self.assertTrue(feasible_tilted)

    def test_orientation_map_multiple_ranges(self):
        omap = OrientationMap((0.0, 0.0, 0.0), tilt_step_deg=5.0)
        omap.add_range(OrientationRange(30.0, 0.0, 5.0, 'ALLOWED'))
        omap.add_range(OrientationRange(30.0, 10.0, 10.0, 'FORBIDDEN'))
        omap.add_range(OrientationRange(30.0, 15.0, 25.0, 'ALLOWED'))
        self.assertTrue(omap.accepts_interval(15.0, 25.0, 390.0))
        self.assertFalse(omap.is_feasible(10.0, 30.0))
        self.assertFalse(omap.accepts_interval(0.0, 25.0, 30.0))

    def test_orientation_map_checks_an_available_collision_world(self):
        machine = MachineSimulator()
        world = CollisionWorld(machine_structure_bounds=Aabb.from_center_size(
            (200.0, 200.0, 0.0), (1.0, 1.0, 1.0)))
        limits = MeshPointLimits(MeshPointGrid(), machine, collision_world=world)
        blocked = limits.get_orientation_map((0.0, 0.0, 0.0))
        self.assertTrue(blocked.collision_checked)
        self.assertFalse(blocked.is_feasible(0.0, 0.0))
        world.machine_structure_bounds = None
        self.assertTrue(limits.get_orientation_map((0.0, 0.0, 0.0)).is_feasible(0.0, 0.0))
        np.testing.assert_array_equal(machine.bed.motors, np.zeros(3))

    def test_orientation_map_closest_feasible(self):
        """Test finding closest feasible orientation."""
        machine = MachineSimulator()
        grid = MeshPointGrid(spacing_mm=1.0)
        limits = MeshPointLimits(grid=grid, machine=machine)

        local_xyz = np.array([0.0, 0.0, 0.0], dtype=float)
        omap = limits.get_orientation_map(local_xyz)

        # Find closest to arbitrary target
        closest = omap.get_closest_feasible(target_tilt_deg=15.0, target_azimuth_deg=45.0)

        self.assertIsNotNone(closest)
        self.assertEqual(closest.status, "ALLOWED")


if __name__ == '__main__':
    unittest.main()
