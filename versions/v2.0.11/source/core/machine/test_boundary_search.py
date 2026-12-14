"""TASK-02.7.2: generational boundary search of the tilting bed (config-v1.2).

Small domains only; every fast path is tied to the library (registry.check,
triangle_distances) or to analytically known values.
"""
import copy
from dataclasses import replace
import hashlib
import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

try:
    from . import boundary_search as bs
    from . import machine_config as mc
    from . import machine_geometry as mg
    from . import machine_profiles as mp
    from . import path_point_evaluator as ppe
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs
    import machine_config as mc
    import machine_geometry as mg
    import machine_profiles as mp
    import path_point_evaluator as ppe

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[4]
V12_MACHINE_FINGERPRINT = 'c69fab729cff2435e904'
LEGACY_MACHINE_FINGERPRINT = '15270318703e483673b9'
LEGACY_WORLD_FINGERPRINT = '6d8f4e74d4bd442fc3f5'
# TASK-02.7.1 worst-case boundaries (beam–plate only, beam head Y 0…420 / 10 mm)
REFERENCE_02_7_1 = [(210.0, 0.0, 9.4765625), (330.0, 5.0, 10.5390625), (200.0, 15.0, 13.52734375)]
BEAM_GRID = tuple(float(y) for y in range(0, 421, 10))


def variant_profile(tmp, change):
    data = copy.deepcopy(mc.load_machine_config(mc.CONFIG_V1_2_PATH).data)
    change(data)
    path = Path(tmp) / 'variant.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return str(path)


def fresh_profile():
    return mp.validate_profile(mp.config_profile(mc.CONFIG_V1_2_PATH))


class BoundarySearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = mp.load_active_profile(mp.CONFIG_V1_2)
        cls.ev = bs.PoseEvaluator(cls.profile)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)


class ProfileTests(BoundarySearchTest):
    def test_01_active_profile_values_are_used(self):
        m = self.ev.machine
        lat = bs.build_lattice(m, self.profile, bs.SearchSettings())
        self.assertEqual(m.bed.actuator_limits, mp.motion_limits(self.profile)['actuator_mm'])
        np.testing.assert_allclose(m.bed.points, mc.load_machine_config(
            mc.CONFIG_V1_2_PATH).data['z_actuators']['positions_xy_mm'])
        self.assertEqual(lat.t0 + (lat.nt - 1) * lat.dt, m.bed.max_tilt)      # 0 … 30°
        self.assertAlmostEqual(lat.z0, -13.0 - 10.0)    # highest level plate − one G0 step
        self.assertEqual(bs.identity(self.profile)['machine_fingerprint'], V12_MACHINE_FINGERPRINT)
        # a changed profile changes the domain: nothing is hard-coded in the search
        path = variant_profile(self.tmp.name,
                               lambda d: d['z_actuators']['limits_mm'].update(min=17.0))
        other = mp.validate_profile(mp.config_profile(Path(path)))
        lat2 = bs.build_lattice(other.fresh_machine(), other, bs.SearchSettings())
        self.assertAlmostEqual(lat2.z0, -3.0 - 10.0)
        self.assertEqual({p.component_id for p in self.ev.partners},
                         {'heater_block', 'head_cover', 'corexy_beam', 'machine_frame'})
        self.assertIn('nozzle', self.ev.allowed)                 # planned deposition contact

    def test_02_existing_kinematics_unchanged(self):
        files = [HERE / n for n in ('kinematics.py', 'machine_profiles.py', 'machine_config.py',
                                    'machine_geometry.py')] + [Path(mc.CONFIG_V1_2_PATH)]
        before = [hashlib.sha256(f.read_bytes()).hexdigest() for f in files]
        search = bs.BoundarySearch(mp.CONFIG_V1_2, self.tmp.name, bs.SearchSettings(
            azimuth_range=(200.0, 215.0), tilt_range=(0.0, 4.0), z_range=(-3.0, 37.0)))
        self.assertEqual(search.run(), 'complete')
        search.store.close()
        self.assertEqual(before, [hashlib.sha256(f.read_bytes()).hexdigest() for f in files])
        self.assertEqual(ppe.machine_config_fingerprint(self.profile.fresh_machine()),
                         V12_MACHINE_FINGERPRINT)
        # the evaluator pose is the profile kinematics' own pose
        machine = self.profile.fresh_machine()
        machine.bed.set_pose(self.ev.model_z(30.0), 12.0, 210.0)
        result = self.ev.evaluate(210.0, 12.0, 30.0)
        np.testing.assert_allclose(result.actuators, machine.bed.motors, atol=1e-12)


class DomainTests(BoundarySearchTest):
    def test_03_azimuth_0_to_360(self):
        a = self.ev.evaluate(0.0, 10.0, 60.0)
        b = self.ev.evaluate(360.0, 10.0, 60.0)
        c = self.ev.evaluate(-360.0, 10.0, 60.0)
        self.assertEqual((a.code, a.actuators), (b.code, b.actuators))
        self.assertEqual((a.code, a.actuators), (c.code, c.actuators))
        lat = bs.build_lattice(self.ev.machine, self.profile, bs.SearchSettings())
        self.assertTrue(lat.cyclic)
        self.assertEqual(lat.na, 72)                              # 0 … 355, no 360 duplicate
        self.assertEqual(lat.value(71, 0, 0)[0], 355.0)
        search = bs.BoundarySearch(mp.CONFIG_V1_2, self.tmp.name, bs.SearchSettings())
        known = np.full((lat.na, lat.nt, lat.nz), bs.VALID, dtype=np.int8)
        known[0, 0, 0] = bs.OUT_OF_LIMITS                         # only node 0° …
        cells = search.mixed_cells(known)
        self.assertIn((69, 0, 0), cells)                          # … seen from 345° (wraps)
        search.store.close()

    def test_04_tilt_and_z_limits(self):
        lo, hi = self.ev.machine.bed.actuator_limits
        self.assertEqual(self.ev.evaluate(0.0, 30.5, 120.0).code, bs.OUT_OF_LIMITS)
        self.assertEqual(self.ev.evaluate(0.0, 0.0, lo - 20.0 - 0.5).code, bs.OUT_OF_LIMITS)
        self.assertEqual(self.ev.evaluate(0.0, 0.0, hi - 20.0 + 0.5).code, bs.OUT_OF_LIMITS)
        with self.assertRaises(ValueError):
            bs.build_lattice(self.ev.machine, self.profile,
                             bs.SearchSettings(tilt_range=(0.0, 31.0)))
        search = bs.BoundarySearch(mp.CONFIG_V1_2, self.tmp.name, bs.SearchSettings(
            azimuth_range=(300.0, 330.0), tilt_range=(0.0, 30.0), z_range=(-23.0, 77.0)))
        self.assertEqual(search.run(), 'complete')
        rows = search.store.db.execute('SELECT tilt, z1, z2, z3 FROM samples WHERE code < 3')
        for tilt, *motors in rows:
            self.assertLessEqual(tilt, 30.0)
            self.assertTrue(all(lo - 1e-9 <= v <= hi + 1e-9 for v in motors), motors)
        search.store.close()


class TransitionTests(BoundarySearchTest):
    def test_05_level_plate_transitions_are_found(self):
        # Level plate: highest level −13 (actuator min), head parts bottom −10 (touch),
        # 5 mm clearance at −5, lowest level 280 (actuator max).
        search = bs.BoundarySearch(mp.CONFIG_V1_2, self.tmp.name, bs.SearchSettings(
            azimuth_range=(0.0, 15.0), tilt_range=(0.0, 2.0)))
        self.assertEqual(search.run(), 'complete')
        found = {}
        for r in search.boundary_records():
            if r['axis'] == 'z' and r['tilt_deg'] == 0.0 and r['azimuth_deg'] == 0.0:
                found[(r['from_state'], r['to_state'])] = r
        expected = {('COLLISION:INTERSECTION', 'OUT_OF_LIMITS'): -13.0,
                    ('COLLISION:CLEARANCE', 'COLLISION:INTERSECTION'): -10.0,
                    ('VALID', 'COLLISION:CLEARANCE'): -5.0, ('VALID', 'OUT_OF_LIMITS'): 280.0}
        self.assertEqual(set(found), set(expected))
        for key, z in expected.items():
            lo, hi = sorted((found[key]['inner'][2], found[key]['outer'][2]))
            self.assertLessEqual(hi - lo, search.settings.z_tol)
            self.assertTrue(lo - 1e-9 <= z <= hi + 1e-9, (key, lo, hi))
        self.assertEqual(found[('VALID', 'COLLISION:CLEARANCE')]['cause'] in
                         ('heater_block', 'head_cover'), True)
        self.assertEqual(found[('VALID', 'OUT_OF_LIMITS')]['cause'], 'Z1+Z2+Z3')
        search.store.close()

    def test_06_several_valid_intervals(self):
        params = [0, 1, 2, 3, 4, 5, 6, 7]
        codes = [3, 0, 0, 1, 1, 0, 4, 0]
        trans = {(0, 1): 0.7, (2, 3): 2.4, (4, 5): 4.6, (5, 6): 5.2, (6, 7): 6.9}
        self.assertEqual(bs.valid_intervals(params, codes, trans),
                         [(0.7, 2.4, True), (4.6, 5.2, True), (6.9, 7, True)])
        # missing refinement → midpoint, flagged inexact; UNKNOWN never valid
        self.assertEqual(bs.valid_intervals([0, 1, 2], [0, 4, 0], {}),
                         [(0, 0.5, False), (1.5, 2, False)])
        self.assertEqual(bs.valid_intervals([0, 1], [4, -1], {}), [])

    def test_07_bisection(self):
        def step(points):
            def code(x):
                return sum(x >= p for p, _ in points) and points[sum(x >= p for p, _ in points) - 1][1]
            return code
        # monotonic 0 → 1 at 0.337
        out = bs.bisect_transitions(step([(0.337, 1)]), 0.0, 0.5, 0, 1, 0.01)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0][0] <= 0.337 <= out[0][1] and out[0][1] - out[0][0] <= 0.01)
        # a third state in between: 0 → 3 at 0.21, 3 → 1 at 0.33 (both kept)
        out = bs.bisect_transitions(step([(0.21, 3), (0.33, 1)]), 0.0, 0.5, 0, 1, 0.005)
        self.assertEqual([(c0, c1) for _, _, c0, c1 in out], [(0, 3), (3, 1)])
        for (lo, hi, _, _), p in zip(out, (0.21, 0.33)):
            self.assertTrue(lo <= p <= hi and hi - lo <= 0.005)


class GeometryTests(BoundarySearchTest):
    def test_08_contour_points_transform(self):
        ev = self.ev
        for a, t, z in ((0.0, 0.0, 20.0), (210.0, 12.0, 30.0), (95.0, 20.0, 110.0)):
            self.assertIsNone(ev.set_pose(a, t, z)[0])
            plate = ev.plate_box()
            labels, points = bs.plate_contour(plate, ev.machine.bed.normal(), per_edge=3)
            corners = points[:4]
            vertices = ev.registry.world_vertices(ev.machine, bs.PLATE)
            for c in corners:                         # every corner is a plate vertex
                self.assertLess(np.min(np.linalg.norm(vertices - c, axis=1)), 1e-6)
            world = self.profile.model_to_world(corners)
            top = self.profile.model_to_world(ev.machine.bed.reference_point_world[None])[0]
            self.assertAlmostEqual(np.mean(world[:, 2]), top[2], places=6)   # top face
            sides = np.linalg.norm(np.roll(corners, -1, axis=0) - corners, axis=1)
            np.testing.assert_allclose(sides, 400.0, atol=1e-6)
            self.assertTrue(all(lbl.startswith('sarok') for lbl in labels[:4]))
            self.assertLess(abs(bs.plate_yaw_deg(plate, ev.machine.bed.normal())), 5.0)
        ev.set_pose(0.0, 0.0, 20.0)
        self.assertAlmostEqual(bs.plate_yaw_deg(ev.plate_box(), ev.machine.bed.normal()), 0.0,
                               places=9)

    def test_09_full_collision_check_agrees(self):
        ev, rng = self.ev, np.random.default_rng(9)
        checked = 0
        while checked < 25:
            a, t, z = rng.uniform(0, 360), rng.uniform(0, 30), rng.uniform(-15, 120)
            r = ev.evaluate(a, t, z)
            if r.code in (bs.OUT_OF_LIMITS, bs.UNKNOWN):
                continue
            record = {'inner': (a, t, z), 'outer': (a, t, z), 'cause': r.cause}
            v = bs.verify_record(ev, record)
            self.assertTrue(v['ok'], v)
            checked += 1
        # "head anywhere": a VALID pose has no head/beam contact at sampled positions
        ev.set_pose(0.0, 0.0, 20.0)
        self.assertEqual(ev.evaluate(0.0, 0.0, 20.0).code, bs.VALID)
        m = ev.machine
        for x, y in ((0, 0), (420, 420), (210, 210), (17, 399)):
            m.set_head_xy(x, y)
            self.assertFalse([c for c in ev.registry.check(m).contacts
                              if bs.PLATE in (c.component_a, c.component_b)])
        m.set_head_xy(210, 210)
        # box distance = library triangle distance (plate vs every partner box)
        placed, _ = ev.registry.place(m, bs.PLATE)
        plate = ev.plate_box()
        for cid in ('machine_frame', 'corexy_beam', 'head_cover'):
            other, _ = ev.registry.place(m, cid)
            exact = float(mg.triangle_distances(
                np.repeat(other.triangles, len(placed.triangles), axis=0),
                np.tile(placed.triangles, (len(other.triangles), 1, 1))).min())
            fast = min(bs.box_distance(b, plate) for b in bs.boxes_from_triangles(other.triangles))
            self.assertAlmostEqual(fast, exact, places=6)

    def test_10_missing_geometry_stays_unknown(self):
        profile = fresh_profile()
        spec = profile.registry.get(bs.PLATE)
        profile.registry.register(replace(spec, geometry=None, status=mg.MISSING),
                                  replace_existing=True)
        ev = bs.PoseEvaluator(profile)
        self.assertEqual(ev.evaluate(0.0, 0.0, 20.0).code, bs.UNKNOWN)
        self.assertEqual(ev.evaluate(210.0, 10.0, 40.0).code, bs.UNKNOWN)
        # a partner that cannot be checked makes an otherwise free pose UNKNOWN
        ev = bs.PoseEvaluator(fresh_profile())
        ev.partners[0] = replace(ev.partners[0], mode='unsupported', boxes=[])
        r = ev.evaluate(0.0, 0.0, 20.0)
        self.assertEqual(r.code, bs.UNKNOWN)
        self.assertIn('nem ellenőrizhető', r.reason)
        # machine_structure parts without geometry are reported, never silently dropped
        self.assertEqual({u['component'] for u in self.ev.unchecked},
                         {'frame_posts', 'z_carriage_1', 'z_carriage_2', 'z_carriage_3'})
        self.assertTrue(all(u['status'] == mg.MISSING for u in self.ev.unchecked))


class StorageTests(BoundarySearchTest):
    SETTINGS = bs.SearchSettings(azimuth_range=(195.0, 210.0), tilt_range=(0.0, 12.0),
                                 z_range=(-3.0, 57.0))

    def test_11_interrupted_search_resumes_identically(self):
        full = bs.BoundarySearch(mp.CONFIG_V1_2, Path(self.tmp.name) / 'full', self.SETTINGS,
                                 log=lambda *_: None)
        self.assertEqual(full.run(), 'complete')
        reference = bs.result_hash(full.store)
        full.store.close()
        out = Path(self.tmp.name) / 'parts'
        statuses = []
        for budget in (300, 900, None):
            search = bs.BoundarySearch(mp.CONFIG_V1_2, out, self.SETTINGS, log=lambda *_: None)
            statuses.append(search.run(budget=budget))
            if statuses[-1] == 'complete':
                self.assertEqual(bs.result_hash(search.store), reference)
            search.store.close()
        self.assertEqual(statuses[0], 'interrupted')
        self.assertEqual(statuses[-1], 'complete')

    def test_12_changed_configuration_is_refused(self):
        out = Path(self.tmp.name) / 's'
        search = bs.BoundarySearch(mp.CONFIG_V1_2, out, self.SETTINGS, log=lambda *_: None)
        search.run(budget=50)
        search.store.close()
        path = variant_profile(self.tmp.name,
                               lambda d: d['gantry'].update(bottom_world_z_mm=-45.0))
        with self.assertRaises(bs.SearchConfigMismatch):
            bs.BoundarySearch(path, out, self.SETTINGS)
        with self.assertRaises(bs.SearchConfigMismatch):
            bs.BoundarySearch(mp.CONFIG_V1_2, out, replace(self.SETTINGS, z_step2=1.0))
        # runtime-only knobs do not change the search identity
        again = bs.BoundarySearch(mp.CONFIG_V1_2, out, replace(self.SETTINGS, verify_limit=3,
                                                               batch_size=17))
        again.store.close()


class ReferenceTests(BoundarySearchTest):
    def first_collision_tilt(self, ev, azimuth, plate_z, tilts=None):
        tilts = np.arange(0.0, 30.0 + 1e-9, 0.5) if tilts is None else tilts
        codes = [ev.evaluate(azimuth, t, plate_z).code for t in tilts]
        k = next(i for i, c in enumerate(codes) if c in (bs.CLEARANCE, bs.INTERSECTION))
        self.assertEqual(codes[k - 1], bs.VALID)
        out = bs.bisect_transitions(lambda t: ev.evaluate(azimuth, t, plate_z).code,
                                    tilts[k - 1], tilts[k], codes[k - 1], codes[k], 0.005)
        return out[0][1]

    def test_13_task_02_7_1_boundaries_are_reproduced(self):
        grid = bs.PoseEvaluator(self.profile, bs.SearchSettings(scope=('corexy_beam',),
                                                                beam_head_y=BEAM_GRID))
        swept = bs.PoseEvaluator(self.profile, bs.SearchSettings(scope=('corexy_beam',)))
        self.assertEqual([p.mode for p in grid.partners], ['beam_positions'])
        self.assertEqual([p.mode for p in swept.partners], ['swept_beam'])
        for azimuth, plate_z, reference in REFERENCE_02_7_1:
            same = self.first_collision_tilt(grid, azimuth, plate_z)
            self.assertAlmostEqual(same, reference, delta=0.01)     # 02.7.1 bracket < 0.004°
            continuous = self.first_collision_tilt(swept, azimuth, plate_z)
            self.assertLessEqual(continuous, same + 1e-9)          # sampled beam ≥ exact sweep
        # 02.7.1 global minimum (beam Y step 5 mm): 9.0522° at 210°, z −2. It lies just
        # before the reach edge (9.5° is OUT_OF_LIMITS there), so scan finely.
        fine = np.arange(8.5, 9.5, 0.05)
        self.assertLessEqual(self.first_collision_tilt(swept, 210.0, -2.0, fine), 9.0522 + 0.01)

    def test_14_legacy_and_learning_untouched(self):
        db = PROJECT / 'learning_db' / 'fiveaxis_learning.sqlite'
        before = (db.stat().st_mtime_ns, db.stat().st_size) if db.exists() else None
        search = bs.BoundarySearch(mp.CONFIG_V1_2, self.tmp.name, bs.SearchSettings(
            azimuth_range=(0.0, 15.0), tilt_range=(0.0, 2.0), z_range=(-3.0, 17.0)))
        search.run()
        self.assertEqual(search.store.path.parent, Path(self.tmp.name))
        self.assertNotEqual(search.store.path.resolve(), db.resolve())
        search.store.close()
        self.assertEqual((db.stat().st_mtime_ns, db.stat().st_size) if db.exists() else None,
                         before)
        legacy = mp.load_active_profile(mp.LEGACY)
        self.assertEqual(ppe.machine_config_fingerprint(legacy.machine), LEGACY_MACHINE_FINGERPRINT)
        self.assertEqual(ppe.world_fingerprint(legacy.world), LEGACY_WORLD_FINGERPRINT)
        with self.assertRaises(mp.ProfileError):
            bs.identity(legacy)                      # no geometry → no search on legacy
        self.assertEqual(bs.QUALIFICATION, 'NOT_QUALIFIED')


if __name__ == '__main__':
    unittest.main()
