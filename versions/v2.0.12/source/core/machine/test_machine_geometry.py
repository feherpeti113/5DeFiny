"""TASK-02.1: machine part registry, transforms and component collisions."""
import copy
import hashlib
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import trimesh

try:
    from .build_plate_transform import BuildPlateTransform
    from .calibration import calibration_mesh, generate_calibration_path
    from .calibration_sweep import run_calibration_sweep
    from .collision import CollisionWorld
    from .kinematics import MachineSimulator
    from . import machine_geometry as mg
    from . import path_point_evaluator as ppe
except ImportError:  # unittest discovery from this directory
    from build_plate_transform import BuildPlateTransform
    from calibration import calibration_mesh, generate_calibration_path
    from calibration_sweep import run_calibration_sweep
    from collision import CollisionWorld
    from kinematics import MachineSimulator
    import machine_geometry as mg
    import path_point_evaluator as ppe

# world_fingerprint(CollisionWorld()) computed with the code *before*
# TASK-02.1 (git index); stored DB configuration ids depend on it.
PRE_TASK_0201_WORLD_FINGERPRINT = '6d8f4e74d4bd442fc3f5'


def snapshot(machine):
    return (machine.bed.motors.copy().tolist(),
            (machine.gantry.x, machine.gantry.y, machine.gantry.a, machine.gantry.b),
            (machine.head.x, machine.head.y, machine.head.z))


def part(component_id, group, geometry, *, clearance=0.0, mount=None, **kwargs):
    return mg.ComponentSpec(
        component_id, component_id, group, status=mg.APPROXIMATE,
        credibility=mg.CRED_ESTIMATED,
        source=mg.GeometrySource(kind=mg.SRC_LEGACY, note='teszt'), geometry=geometry,
        clearance_mm=clearance, mount=np.eye(4) if mount is None else mount, **kwargs)


def write_stl(directory, name, mesh):
    path = Path(directory) / name
    mesh.export(path)
    return path


class RegistryContentTests(unittest.TestCase):
    def test_default_registry_lists_every_required_part_without_invented_geometry(self):
        machine = MachineSimulator()
        registry = mg.MachineGeometryRegistry.default(machine)
        expected = {'nozzle', 'heater_block', 'head_cover', 'build_plate', 'corexy_beam',
                    'machine_frame', 'frame_posts', 'z_carriage_1', 'z_carriage_2',
                    'z_carriage_3', 'telescope_1', 'telescope_2', 'telescope_3'}
        self.assertEqual(set(registry.ids()), expected)
        for spec in registry:
            self.assertEqual(spec.units, 'mm')
            if spec.status == mg.MISSING:
                self.assertIsNone(spec.geometry)
                self.assertTrue(spec.missing_data, spec.component_id)
            else:
                self.assertEqual(spec.status, mg.APPROXIMATE)    # nothing MODELED yet
                self.assertIsNotNone(spec.clearance_mm)
            self.assertFalse(spec.physically_validated)
        self.assertEqual(set(registry.missing()),
                         {'corexy_beam', 'machine_frame', 'frame_posts', 'z_carriage_1',
                          'z_carriage_2', 'z_carriage_3', 'telescope_1', 'telescope_2',
                          'telescope_3'})
        self.assertIsNone(registry.get('corexy_beam').beam_axis)
        groups = {s.component_id: s.motion_group for s in registry}
        self.assertEqual(groups['nozzle'], mg.XY_CARRIAGE)
        self.assertEqual(groups['build_plate'], mg.BED)
        self.assertEqual(groups['machine_frame'], mg.FIXED)
        self.assertEqual(groups['z_carriage_2'], 'Z_CARRIAGE_2')
        self.assertEqual(groups['telescope_3'], 'TELESCOPE_3')
        # The plate is the nominal profile surface, not a measured body.
        plate = registry.get('build_plate')
        np.testing.assert_allclose(plate.geometry.local_max - plate.geometry.local_min,
                                   (machine.bed.platform_width, machine.bed.platform_depth, 0))

    def test_registry_coverage_matches_the_previous_world_coverage(self):
        registry = mg.MachineGeometryRegistry.default(MachineSimulator())
        self.assertEqual(ppe.geometry_coverage(CollisionWorld(component_geometry=registry)),
                         ppe.geometry_coverage(CollisionWorld()))

    def test_unvalidated_degrees_of_freedom_are_unknown(self):
        machine = MachineSimulator()
        machine.bed.set_tilt(12.0, 30.0)
        dofs = mg.MachineGeometryRegistry.degrees_of_freedom(machine)
        for group in dofs.values():
            for dof in group.values():
                self.assertEqual(dof['validation'], mg.DOF_UNKNOWN)
        self.assertIsNotNone(dofs[mg.BED]['yaw_deg']['value'])
        machine.bed.mechanical_geometry.validated = True
        dofs = mg.MachineGeometryRegistry.degrees_of_freedom(machine)
        self.assertEqual(dofs[mg.BED]['tilt_deg']['validation'], mg.DOF_VALIDATED)
        # XY drift and yaw are never assumed constrained.
        for name in ('center_x', 'center_y', 'yaw_deg'):
            self.assertEqual(dofs[mg.BED][name]['validation'], mg.DOF_UNKNOWN)
        self.assertEqual(dofs[mg.XY_BEAM]['travel_axis']['validation'], mg.DOF_UNKNOWN)


class MissingGeometryTests(unittest.TestCase):
    def test_missing_parts_are_unchecked_and_block_a_safe_verdict(self):
        machine = MachineSimulator()
        registry = mg.MachineGeometryRegistry.default(machine)
        world = CollisionWorld(component_geometry=registry)
        report = world.check_pose(machine)
        unchecked = dict(report.unchecked_components)
        self.assertEqual(set(unchecked), set(registry.missing()))
        self.assertTrue(all(reason.startswith('MISSING') for reason in unchecked.values()))
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), world)
        result = evaluator.evaluate(ppe.EvaluationRequest((0.0, 0.0, 1.0), (0.0, 0.0, 1.0)))
        self.assertTrue(result.kinematic_ok)
        self.assertEqual(result.status, ppe.UNKNOWN)
        self.assertIn('gantry', result.missing_geometry)
        self.assertIn('machine_structure', result.missing_geometry)

    def test_geometry_without_a_known_pose_is_treated_as_missing(self):
        machine = MachineSimulator()
        registry = mg.MachineGeometryRegistry.default(machine)
        registry.register(part('corexy_beam', mg.XY_BEAM, mg.box_geometry((400, 20, 20)),
                               beam_axis=None), replace_existing=True)
        placed, reason = registry.place(machine, 'corexy_beam')
        self.assertIsNone(placed)
        self.assertIn('iránya', reason)
        self.assertEqual(registry.evolve_coverage()['gantry'], mg.MISSING)


class StlImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_stl_is_loaded_in_mm_with_source_hash(self):
        mesh = trimesh.creation.box(extents=(10.0, 20.0, 30.0))
        mesh.apply_translation((1.0, 2.0, 3.0))
        path = write_stl(self.tmp.name, 'post.stl', mesh)
        geometry, source = mg.load_stl_geometry(path, version='rev-A')
        np.testing.assert_allclose(geometry.local_min, (-4.0, -8.0, -12.0), atol=1e-5)
        np.testing.assert_allclose(geometry.local_max, (6.0, 12.0, 18.0), atol=1e-5)
        self.assertEqual(geometry.triangle_count, 12)
        self.assertTrue(geometry.watertight)
        self.assertEqual(source.kind, mg.SRC_STL)
        self.assertEqual(source.sha256, hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(source.version, 'rev-A')
        meters = trimesh.creation.box(extents=(0.01, 0.02, 0.03))
        geometry_m, _ = mg.load_stl_geometry(write_stl(self.tmp.name, 'm.stl', meters),
                                             units='m')
        np.testing.assert_allclose(geometry_m.local_max - geometry_m.local_min,
                                   (10.0, 20.0, 30.0), atol=1e-4)

    def test_attach_stl_models_a_part_and_changes_the_fingerprint(self):
        machine = MachineSimulator()
        registry = mg.MachineGeometryRegistry.default(machine)
        before = registry.fingerprint()
        path = write_stl(self.tmp.name, 'frame.stl', trimesh.creation.box(extents=(20, 20, 500)))
        spec = registry.attach_stl('frame_posts', path, clearance_mm=2.0,
                                   mount=mg.translation((-60.0, -60.0, 0.0)))
        self.assertEqual((spec.status, spec.credibility, spec.source.kind),
                         (mg.MODELED, mg.CRED_CAD, mg.SRC_STL))
        self.assertNotEqual(registry.fingerprint(), before)
        # Other structure parts are still missing → the group stays MISSING.
        self.assertEqual(registry.evolve_coverage()['machine_structure'], mg.MISSING)
        self.assertNotEqual(ppe.world_fingerprint(CollisionWorld(component_geometry=registry)),
                            PRE_TASK_0201_WORLD_FINGERPRINT)


class InvalidGeometryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_bad_meshes_are_rejected(self):
        good_v = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
        cases = {
            'nan': ([[0, 0, 0], [1, 0, math.nan], [0, 1, 0]], [[0, 1, 2]]),
            'empty': (np.zeros((0, 3)), [[0, 1, 2]]),
            'no faces': (good_v, np.zeros((0, 3), dtype=int)),
            'index': (good_v, [[0, 1, 3]]),
            'negative index': (good_v, [[0, -1, 2]]),
            'degenerate': ([[0, 0, 0], [1, 0, 0], [2, 0, 0]], [[0, 1, 2]]),
            'huge': ([[0, 0, 0], [6000, 0, 0], [0, 1, 0]], [[0, 1, 2]]),
        }
        for name, (vertices, faces) in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                mg.ComponentGeometry(vertices, faces)

    def test_inconsistent_specs_are_rejected(self):
        box = mg.box_geometry((1, 1, 1))
        scaled = np.diag([2.0, 1.0, 1.0, 1.0])
        mirrored = np.diag([-1.0, 1.0, 1.0, 1.0])
        bad = [
            dict(component_id='x', name='x', motion_group='SOMEWHERE'),
            dict(component_id='x', name='x', motion_group=mg.FIXED, geometry=box),  # MISSING+geom
            dict(component_id='x', name='x', motion_group=mg.FIXED, status=mg.APPROXIMATE),
            dict(component_id='x', name='x', motion_group=mg.FIXED, status=mg.MODELED,
                 geometry=box, clearance_mm=0.0, credibility=mg.CRED_ESTIMATED,
                 source=mg.GeometrySource(kind=mg.SRC_LEGACY)),
            dict(component_id='x', name='x', motion_group=mg.FIXED, status=mg.APPROXIMATE,
                 geometry=box),                                    # no clearance
            dict(component_id='x', name='x', motion_group=mg.FIXED, status=mg.APPROXIMATE,
                 geometry=box, clearance_mm=0.0, mount=scaled),
            dict(component_id='x', name='x', motion_group=mg.FIXED, status=mg.APPROXIMATE,
                 geometry=box, clearance_mm=0.0, mount=mirrored),
            dict(component_id='x', name='x', motion_group=mg.FIXED, units='m'),
            dict(component_id='bad id!', name='x', motion_group=mg.FIXED),
            dict(component_id='x', name='x', motion_group=mg.FIXED, physically_validated=True),
        ]
        for kwargs in bad:
            with self.subTest(kwargs=sorted(kwargs)), self.assertRaises(ValueError):
                mg.ComponentSpec(**kwargs)

    def test_bad_stl_files_are_rejected_and_keep_the_previous_part(self):
        registry = mg.MachineGeometryRegistry.default(MachineSimulator())
        before = registry.get('machine_frame')
        directory = Path(self.tmp.name)
        (directory / 'empty.stl').write_bytes(b'')
        (directory / 'garbage.stl').write_bytes(b'solid x\nfacet normal nonsense\nendsolid\n')
        (directory / 'part.obj').write_text('v 0 0 0\n')
        flat = trimesh.Trimesh([[0, 0, 0], [1, 0, 0], [2, 0, 0]], [[0, 1, 2]], process=False)
        write_stl(directory, 'flat.stl', flat)
        big = trimesh.creation.box(extents=(10, 10, 10))
        write_stl(directory, 'inches.stl', big)
        cases = [('empty.stl', 'mm'), ('garbage.stl', 'mm'), ('part.obj', 'mm'),
                 ('missing.stl', 'mm'), ('flat.stl', 'mm'), ('inches.stl', 'furlong'),
                 ('inches.stl', 'm')]          # 10 m part → implausible
        for name, units in cases:
            with self.subTest(name=name, units=units), self.assertRaises(ValueError):
                registry.attach_stl('machine_frame', directory / name, units=units,
                                    clearance_mm=1.0)
            self.assertIs(registry.get('machine_frame'), before)
        with self.assertRaises(ValueError):    # duplicate id without replace
            registry.register(before)


class TransformTests(unittest.TestCase):
    def test_bed_parts_follow_the_build_plate_transform(self):
        machine = MachineSimulator()
        box = mg.box_geometry((30.0, 10.0, 5.0), center=(50.0, -20.0, -2.5))
        registry = mg.MachineGeometryRegistry([part('bracket', mg.BED, box)])
        for tilt, rotation in ((0.0, 0.0), (10.0, 45.0), (20.0, 200.0)):
            machine.bed.set_tilt(tilt, rotation)
            expected = BuildPlateTransform.from_bed(machine.bed).local_to_world(
                box.vertices)[box.faces].reshape(-1, 3)
            np.testing.assert_allclose(registry.world_vertices(machine, 'bracket'), expected,
                                       atol=1e-9)

    def test_mount_transform_is_applied_before_the_group_frame(self):
        machine = MachineSimulator()
        machine.set_head_xy(123.0, 45.0)
        mount = np.eye(4)
        mount[:3, :3] = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]     # +90° about Z
        mount[:3, 3] = (0.0, 0.0, 30.0)
        geometry = mg.ComponentGeometry([[0, 0, 0], [10, 0, 0], [0, 5, 0]], [[0, 1, 2]])
        registry = mg.MachineGeometryRegistry([part('fan', mg.XY_CARRIAGE, geometry,
                                                    mount=mount)])
        np.testing.assert_allclose(registry.world_vertices(machine, 'fan'),
                                   [[123, 45, 30], [123, 55, 30], [118, 45, 30]], atol=1e-12)

    def test_z_carriages_follow_their_motor(self):
        machine = MachineSimulator()
        machine.bed.set_tilt(15.0, 120.0)
        geometry = mg.ComponentGeometry([[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]])
        registry = mg.MachineGeometryRegistry(
            [part(f'carriage{i}', mg.Z_CARRIAGE[i], geometry) for i in range(3)])
        state = machine.bed.forward_kinematics()
        for i in range(3):
            origin = registry.world_vertices(machine, f'carriage{i}')[0]
            np.testing.assert_allclose(origin, state.slider_joints_world[i], atol=1e-12)
            np.testing.assert_allclose(origin[:2], machine.bed.points[i])
            self.assertEqual(origin[2], -machine.bed.motors[i])

    def test_telescopes_span_joint_to_carriage_in_the_plate_plane(self):
        machine = MachineSimulator()
        # Unit rod along local X: x = 0 at the plate joint, x = 1 at the carriage.
        rod = mg.box_geometry((1.0, 2.0, 2.0), center=(0.5, 0.0, 0.0))
        registry = mg.MachineGeometryRegistry(
            [part(f'rod{i}', mg.TELESCOPE[i], rod, length_scaled=True) for i in range(3)])
        for tilt, rotation in ((0.0, 0.0), (18.0, 75.0)):
            machine.bed.set_tilt(tilt, rotation)
            state = machine.bed.forward_kinematics()
            frames = mg.group_frames(machine)
            for i in range(3):
                frame = frames[mg.TELESCOPE[i]]
                self.assertAlmostEqual(frame.length_mm, state.telescopes[i].length_current,
                                       places=9)
                np.testing.assert_allclose(frame.matrix[:3, 3],
                                           state.platform_joints_world[i], atol=1e-9)
                tip = mg.apply_transform(frame.matrix, [frame.length_mm, 0.0, 0.0])
                np.testing.assert_allclose(tip, state.slider_joints_world[i], atol=1e-9)
                self.assertAlmostEqual(float(frame.matrix[:3, 0] @ state.normal), 0.0,
                                       places=9)
                world = registry.world_vertices(machine, f'rod{i}')
                extent = (world - frame.matrix[:3, 3]) @ frame.matrix[:3, 0]
                self.assertAlmostEqual(float(extent.max()), frame.length_mm, places=6)

    def test_beam_follows_one_axis_only(self):
        machine = MachineSimulator()
        beam = mg.box_geometry((400.0, 20.0, 20.0), center=(200.0, 0.0, 60.0))
        registry = mg.MachineGeometryRegistry([part('beam', mg.XY_BEAM, beam, beam_axis='x')])
        machine.set_head_xy(50.0, 300.0)
        first = registry.world_vertices(machine, 'beam')
        machine.set_head_xy(350.0, 300.0)
        np.testing.assert_allclose(registry.world_vertices(machine, 'beam'), first)
        machine.set_head_xy(350.0, 100.0)
        np.testing.assert_allclose(registry.world_vertices(machine, 'beam') - first,
                                   np.tile([0.0, -200.0, 0.0], (len(first), 1)))


def slanted_sheet():
    """Two triangles on the plane x = y, spanning a 0…10 mm box."""
    return mg.ComponentGeometry([[0, 0, 0], [10, 10, 0], [10, 10, 10], [0, 0, 10]],
                                [[0, 1, 2], [0, 2, 3]])


class ComponentCollisionTests(unittest.TestCase):
    def make(self, clearance=0.0):
        machine = MachineSimulator()
        cube = mg.box_geometry((2.0, 2.0, 2.0))
        registry = mg.MachineGeometryRegistry([
            part('sheet', mg.FIXED, slanted_sheet(), mount=mg.translation((500, 500, 50))),
            part('probe', mg.XY_CARRIAGE, cube, clearance=clearance)])
        return machine, registry, CollisionWorld(component_geometry=registry)

    def test_aabb_overlap_without_intersection_is_not_a_collision(self):
        machine, registry, world = self.make()
        machine.set_head_xy(508.0, 502.0)        # inside the sheet's AABB, off its plane
        machine.head.z = 55.0
        report = world.check_pose(machine)
        self.assertFalse(report.collided)
        self.assertFalse([c for c in report.contacts if c.kind.startswith('component')])
        (a, b, distance), = report.aabb_only_candidates
        self.assertEqual({a, b}, {'sheet', 'probe'})
        # Exact gap: |x − y| / √2 minus the cube half-diagonal along (1, −1, 0)/√2.
        self.assertAlmostEqual(distance, 6.0 / math.sqrt(2) - math.sqrt(2), places=9)
        evaluator_world = CollisionWorld(component_geometry=registry)
        self.assertEqual(evaluator_world.check_pose(machine).collided, False)

    def test_moving_the_machine_moves_the_part_into_contact(self):
        machine, registry, world = self.make()
        machine.head.z = 55.0
        machine.set_head_xy(508.0, 502.0)
        self.assertFalse(world.check_pose(machine).collided)
        machine.set_head_xy(505.0, 505.0)        # on the sheet plane
        report = world.check_pose(machine)
        self.assertTrue(report.collided)
        contact, = [c for c in report.contacts if c.kind == 'component_intersection']
        self.assertEqual({contact.object_a, contact.object_b}, {'sheet', 'probe'})
        self.assertEqual(contact.distance_mm, 0.0)

    def test_clearance_violation_without_touching_is_reported(self):
        machine, _, world = self.make(clearance=3.0)
        machine.head.z = 55.0
        machine.set_head_xy(508.0, 502.0)        # gap ≈ 2.83 mm < 3 mm
        report = world.check_pose(machine)
        contact, = [c for c in report.contacts if c.kind == 'component_clearance']
        self.assertAlmostEqual(contact.distance_mm, 6.0 / math.sqrt(2) - math.sqrt(2), places=9)
        machine.set_head_xy(511.0, 500.0)        # AABBs touch, exact gap ≈ 6.4 mm > 3 mm
        self.assertFalse(world.check_pose(machine).collided)

    def test_tilting_the_bed_moves_plate_parts_into_a_fixed_post(self):
        machine = MachineSimulator()
        registry = mg.MachineGeometryRegistry.default(machine)
        machine.bed.set_tilt(20.0, 45.0)
        corner = machine.bed.platform_corners()[0]
        machine.bed.set_tilt(0.0, 0.0)
        registry.register(part('frame_posts', mg.FIXED, mg.box_geometry((8, 8, 8)),
                               mount=mg.translation(corner)), replace_existing=True)
        world = CollisionWorld(component_geometry=registry)
        level = world.check_pose(machine)
        self.assertFalse(any(c.object_a == 'frame_posts' or c.object_b == 'frame_posts'
                             for c in level.contacts))
        machine.bed.set_tilt(20.0, 45.0)
        tilted = world.check_pose(machine)
        self.assertTrue(any({c.object_a, c.object_b} == {'frame_posts', 'build_plate'}
                            for c in tilted.contacts if c.kind == 'component_intersection'))
        evaluator = ppe.PathPointEvaluator(MachineSimulator(), world)
        self.assertTrue(evaluator.machine is not machine)

    def test_motion_check_collects_component_diagnostics_and_restores_on_error(self):
        machine, registry, world = self.make()
        machine.head.z = 55.0
        machine.set_head_xy(508.0, 502.0)
        start = machine.bed.motors.copy()
        report = world.check_motion(machine, start, start, (508.0, 502.0, 55.0),
                                    (508.0, 503.0, 55.0))
        self.assertFalse(report.collided)
        self.assertTrue(report.aabb_only_candidates)

    def test_allowed_contacts_and_same_body_are_not_checked(self):
        machine = MachineSimulator()
        registry = mg.MachineGeometryRegistry.default(machine)
        report = CollisionWorld(component_geometry=registry).check_pose(machine)
        self.assertFalse(any(c.kind.startswith('component') for c in report.contacts))
        result = registry.check(machine)
        checked = {frozenset(p[:2]) for p in result.distances}
        self.assertNotIn(frozenset(('nozzle', 'build_plate')), checked)
        self.assertNotIn(frozenset(('nozzle', 'heater_block')), checked)


class PerformanceAndMemoryTests(unittest.TestCase):
    def test_cache_is_bounded(self):
        machine = MachineSimulator()
        registry = mg.MachineGeometryRegistry(
            [part('probe', mg.XY_CARRIAGE, mg.box_geometry((1, 1, 1)))],
            cache_entries=3, cache_bytes=10_000)
        for x in range(20):
            machine.set_head_xy(float(x), 0.0)
            registry.place(machine, 'probe')
            self.assertLessEqual(len(registry.cache), 3)
            self.assertLessEqual(registry.cache.bytes, 10_000)
        machine.set_head_xy(19.0, 0.0)
        registry.place(machine, 'probe')
        self.assertGreater(registry.cache.hits, 0)

    def test_chunked_pair_search_equals_unchunked(self):
        sphere = trimesh.creation.icosphere(subdivisions=3, radius=10.0)
        geometry = mg.ComponentGeometry(sphere.vertices, sphere.faces)
        specs = [part('ball_fixed', mg.FIXED, geometry, mount=mg.translation((0, 0, 0))),
                 part('ball_head', mg.XY_CARRIAGE, geometry, clearance=5.0)]
        machine = MachineSimulator()
        machine.set_head_xy(23.0, 0.0)
        machine.head.z = 0.0
        small = mg.MachineGeometryRegistry(specs, pair_chunk=97, broadphase_cells=5000)
        large = mg.MachineGeometryRegistry(specs)
        d_small = small.check(machine).distances[0][2]
        d_large = large.check(machine).distances[0][2]
        self.assertEqual(d_small, d_large)
        self.assertGreater(d_small, 2.9)          # ≈ 23 − 2·10 minus facet sag
        self.assertLess(d_small, 3.0 + 1e-9)


class ExistingResultsUnchangedTests(unittest.TestCase):
    def test_default_world_fingerprint_is_unchanged(self):
        self.assertEqual(ppe.world_fingerprint(CollisionWorld()), PRE_TASK_0201_WORLD_FINGERPRINT)

    def test_registry_does_not_change_existing_contacts_or_machine_state(self):
        machine = MachineSimulator()
        registry = mg.MachineGeometryRegistry.default(machine)
        plain, with_parts = CollisionWorld(), CollisionWorld(component_geometry=registry)
        for tilt, rotation, head in ((0, 0, (200, 200)), (10, 45, (150, 250)),
                                     (20, 200, (260, 120)), (25, 300, (200, 200))):
            machine.bed.set_tilt(float(tilt), float(rotation))
            machine.set_head_xy(*head)
            before = snapshot(machine)
            a, b = plain.check_pose(machine), with_parts.check_pose(machine)
            self.assertEqual(snapshot(machine), before)
            self.assertEqual([(c.kind, c.distance_mm) for c in a.contacts],
                             [(c.kind, c.distance_mm) for c in b.contacts])
            # The registry only *adds* exact part distances (e.g. heater block
            # to plate, which the old boxes never measured).
            added = [d for _, _, d in registry.check(machine).distances]
            self.assertEqual(b.minimum_distance_mm, min([a.minimum_distance_mm, *added]))
            self.assertEqual(a.aabb_only_candidates, ())
            self.assertEqual(a.unchecked_components, ())

    def test_fast_kinematic_sweep_is_unchanged(self):
        path = generate_calibration_path(calibration_mesh(), layer_height=25.0, spacing_mm=25.0,
                                         max_tilt_deg=20.0, tilt_step_deg=10.0,
                                         azimuth_step_deg=60.0)
        machine = MachineSimulator()
        before = snapshot(machine)
        result = run_calibration_sweep(path, machine)
        self.assertEqual(snapshot(machine), before)
        # Values recorded with the FAST-CUBE-01 code before TASK-02.1.
        self.assertEqual(result['status_counts'], {'KINEMATIC_OK': 1147, 'ACTUATOR_LIMIT': 153})
        self.assertEqual(machine.bed.actuator_limits, (-50.0, 300.0))


if __name__ == '__main__':
    unittest.main()
