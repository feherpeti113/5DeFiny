"""TASK-02.3: measured machine_frame (12 × 30×30 mm profiles, 586×586×526 mm)."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

try:
    from . import machine_config as mc
    from . import machine_geometry as mg
    from . import machine_profiles as mp
except ImportError:  # unittest discovery from this directory
    import machine_config as mc
    import machine_geometry as mg
    import machine_profiles as mp

OUTER = (586.0, 586.0, 526.0)


class ProfileFrameGeometryTests(unittest.TestCase):
    def setUp(self):
        self.geometry, self.profiles = mg.profile_frame_geometry(OUTER, 30.0)

    def test_twelve_profiles_on_the_outer_box(self):
        self.assertEqual(len(self.profiles), 12)
        self.assertEqual(self.geometry.triangle_count, 12 * 12)
        np.testing.assert_allclose(self.geometry.local_min, (-293, -293, -263))
        np.testing.assert_allclose(self.geometry.local_max, (293, 293, 263))
        axes = [p['axis'] for p in self.profiles]
        self.assertEqual((axes.count('X'), axes.count('Y'), axes.count('Z')), (4, 4, 4))
        for profile in self.profiles:
            self.assertEqual(sorted(profile['size_mm'])[:2], [30.0, 30.0])

    def test_profiles_do_not_overlap_and_frame_is_hollow(self):
        boxes = []
        for p in self.profiles:
            c, s = np.array(p['center_mm']), np.array(p['size_mm']) / 2
            boxes.append((c - s, c + s))
        for i, (lo1, hi1) in enumerate(boxes):
            for lo2, hi2 in boxes[i + 1:]:
                overlap = np.minimum(hi1, hi2) - np.maximum(lo1, lo2)
                self.assertFalse(np.all(overlap > 1e-9))
        # Not a solid block: the centre and the inner 526 mm clear span are empty.
        for lo, hi in boxes:
            self.assertFalse(np.all((lo < 0) & (hi > 0)))
            # every profile lies outside the inner clear box (±263 × ±263 × ±233)
            inner = np.array([263.0, 263.0, 233.0])
            self.assertTrue(np.any((hi <= -inner + 1e-9) | (lo >= inner - 1e-9)))
        volume = sum(np.prod(hi - lo) for lo, hi in boxes)
        self.assertLess(volume, 0.05 * np.prod(OUTER))

    def test_invalid_sizes_are_rejected(self):
        for outer, profile in (((586, 586, 50), 30.0), ((586, 586, 526), 0.0),
                               ((586, float('nan'), 526), 30.0)):
            with self.assertRaises(ValueError):
                mg.profile_frame_geometry(outer, profile)


def config_with(placement=None, **frame_changes):
    data = copy.deepcopy(mc.load_machine_config(mc.CONFIG_V1_2_PATH).data)
    if placement is not None:
        data['frame']['world_placement'].update(
            {'center_xy_world_mm': None, 'top_face_world_z_mm': None,
             'bottom_face_world_z_mm': None})
        data['frame']['world_placement'].update(placement)
    for key, value in frame_changes.items():
        data['frame'][key] = value
    return data


class RepositoryFrameTests(unittest.TestCase):
    def setUp(self):
        self.profile = mp.config_profile()
        self.frame = self.profile.registry.get('machine_frame')

    def test_user_given_placement_puts_the_frame_in_the_world(self):
        # XY centre (210, 210); top face 43 mm above the highest bed position and
        # 43 + 13 = 56 mm above the nozzle tip → world Z [-56, 470] (+Z down).
        frame = self.frame
        self.assertEqual((frame.status, frame.credibility), (mg.APPROXIMATE, mg.CRED_MEASURED))
        self.assertFalse(frame.physically_validated)
        ref = dict(frame.reference_data)
        self.assertEqual(ref['config.frame.outer_bounding_box_mm'], list(OUTER))
        self.assertEqual(ref['config.frame.dimension_credibility'], 'MEASURED')
        self.assertEqual(ref['config.frame.local_xy_limits_mm'],
                         {'x': [-293.0, 293.0], 'y': [-293.0, 293.0]})
        self.assertEqual(frame.missing_data, ('az egyes profilok pontos helye',))
        machine = self.profile.machine
        internal = self.profile.registry.world_vertices(machine, 'machine_frame')
        np.testing.assert_allclose(internal.min(axis=0), (-83, -83, -470), atol=1e-9)
        np.testing.assert_allclose(internal.max(axis=0), (503, 503, 56), atol=1e-9)
        world_z = self.profile.model_to_world(internal)[:, 2]
        self.assertAlmostEqual(world_z.min(), -56.0)
        self.assertAlmostEqual(world_z.max(), 470.0)
        items = {i.key: i for i in self.profile.items}
        self.assertEqual(items['frame.outer_bounding_box_mm'].outcome, mc.APPLIED)

    def test_frame_is_checked_and_clear_at_home_and_at_the_highest_bed(self):
        machine = self.profile.fresh_machine()
        for xy in ((0.0, 0.0), (420.0, 420.0), (210.0, 210.0)):
            for q in (20.0, 7.0):
                machine.set_head_xy(*xy)
                machine.bed.set_actuators([q, q, q])
                check = self.profile.registry.check(machine)
                self.assertNotIn('machine_frame', dict(check.unchecked))
                hits = [c for c in check.contacts
                        if 'machine_frame' in (c.component_a, c.component_b)]
                self.assertEqual(hits, [], (xy, q))
                self.assertTrue(any('machine_frame' in pair[:2] for pair in check.distances))

    def test_measured_highest_bed_needs_joint_z_plus_7(self):
        # Measured: highest level plate top 43 mm below the frame top (world -13).
        # With the joints 20 mm below the plate top this is joint Z = +7, the
        # configured actuator minimum; anything higher is rejected.
        machine = self.profile.fresh_machine()
        self.assertEqual(machine.bed.actuator_limits[0], 7.0)
        machine.bed.set_actuators([7.0, 7.0, 7.0])
        top = machine.build_plate_transform().local_to_world((0.0, 0.0, 0.0))
        self.assertAlmostEqual(float(self.profile.model_to_world(top)[2]) + 56.0, 43.0)
        with self.assertRaises(ValueError):
            machine.bed.set_actuators([-13.0, -13.0, -13.0])

    def test_profile_stays_not_qualified(self):
        self.assertEqual(mp.collision_safety_qualification(self.profile)['verdict'],
                         mp.NOT_QUALIFIED)


class PlacedFrameTests(unittest.TestCase):
    """Placement values here are test inputs only, not machine data."""

    def apply(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'cfg.json'
            path.write_text(json.dumps(data))
            return mp.config_profile(path)

    def test_full_placement_makes_frame_approximate_measured(self):
        profile = self.apply(config_with({'center_xy_world_mm': {'x': 210.0, 'y': 210.0},
                                          'top_face_world_z_mm': -400.0}))
        frame = profile.registry.get('machine_frame')
        self.assertEqual((frame.status, frame.credibility), (mg.APPROXIMATE, mg.CRED_MEASURED))
        self.assertFalse(frame.physically_validated)
        world = profile.registry.world_vertices(profile.machine, 'machine_frame')
        # internal z = tip(0) − world z; world top −400 → internal 400, bottom 126 → −126
        np.testing.assert_allclose(world.min(axis=0), (-83, -83, -126), atol=1e-9)
        np.testing.assert_allclose(world.max(axis=0), (503, 503, 400), atol=1e-9)
        self.assertEqual(mp.collision_safety_qualification(profile)['verdict'],
                         mp.NOT_QUALIFIED)

    def test_partial_placement_stays_missing(self):
        for placement in ({'center_xy_world_mm': {'x': 210.0, 'y': 210.0}},
                          {'top_face_world_z_mm': -400.0}):
            frame = self.apply(config_with(placement)).registry.get('machine_frame')
            self.assertEqual(frame.status, mg.MISSING, placement)

    def test_inconsistent_inputs_are_rejected(self):
        for data in (config_with({'top_face_world_z_mm': -400.0,
                                  'bottom_face_world_z_mm': 0.0}),
                     config_with(local_xy_limits_mm={'x': [0.0, 586.0]}),
                     config_with(local_xy_limits_mm={'x': [-290.0, 290.0]}),
                     config_with(profile_count=4),
                     config_with(profile_cross_section_mm={'a': 30.0, 'b': 40.0})):
            with self.assertRaises(ValueError):
                mc.config_from_dict(data)


if __name__ == '__main__':
    unittest.main()
