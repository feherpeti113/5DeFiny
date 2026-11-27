"""TASK-02.7.1: tests of the beam ↔ build plate collision range study.

The study is a fast path (closed-form box distance, beam-plate pair only);
these tests tie it to the authoritative library: ``mg.triangle_distances`` and
``registry.check``. Small grids only, so the suite stays quick.
"""
import csv
import hashlib
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.append(str(ROOT / 'scripts'))           # last: never shadows other modules
import task_02_07_01_beam_plate_study as st          # noqa: E402

mc, mg, mp, ppe = st.mc, st.mg, st.mp, st.ppe        # the active-source modules

# Rows of the 200 000-state generate run (config-v1.2, machine c69fab72…).
KNOWN_BEAM_ROWS = [
    # index, head x, head y, z1, z2, z3, kind, distance
    (130, 316.640625, 364.6913580246913, 31.21031569038032, 181.85381729745708,
     20.302267012162623, 'component_intersection', 0.0),
    (2965, 173.5986328125, 363.2190214906264, 194.5729501738109, 119.3906410052167,
     14.756728820972455, 'component_clearance', 1.537),
]
EXPECTED_MACHINE_FINGERPRINT = 'c69fab729cff2435e904'


def beam_plate_contacts(ctx):
    return [c for c in ctx.registry.check(ctx.machine).contacts
            if {c.component_a, c.component_b} == {st.BEAM, st.PLATE}]


class StudyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = st.Context()

    def random_poses(self, count, seed):
        rng = np.random.default_rng(seed)
        found = 0
        while found < count:
            pose = (float(rng.uniform(0, 360)), float(rng.uniform(-13, 120)),
                    float(rng.uniform(0, 30)), float(rng.uniform(0, 420)))
            state, placed = self.ctx.set_pose(*pose[:3])
            if state == 'PLACED':
                found += 1
                self.ctx.machine.set_head_xy(st.HEAD_X, pose[3])
                yield pose, placed


class DistanceTests(StudyTest):
    def test_1_box_distance_equals_library_triangle_distance(self):
        worst = 0.0
        for _, plate in self.random_poses(150, 1):
            beam, _ = self.ctx.registry.place(self.ctx.machine, st.BEAM)
            exact = float(mg.triangle_distances(
                np.repeat(beam.triangles, 12, axis=0), np.tile(plate.triangles, (12, 1, 1))).min())
            b, p = st.box_from_triangles(beam.triangles), st.box_from_triangles(plate.triangles)
            worst = max(worst, abs(exact - st.box_distance(b, p)),
                        abs(exact - st.box_distances_translated([b[0]], b[1], b[2], p)[0]))
        self.assertLessEqual(worst, 1e-6)

    def test_2_fast_classification_equals_registry_check(self):
        for pose, _ in self.random_poses(150, 2):
            states, _, _ = self.ctx.evaluate(*pose[:3], [pose[3]])
            self.assertEqual(states[0] == 'COLLISION', bool(beam_plate_contacts(self.ctx)), pose)

    def test_3_5mm_clearance_edge(self):
        # Bisect the tilt to distances 4.9 / 5.0 / 5.1 mm on a known collision cell.
        az, plate_z, y = 323.5, 30.8, 360.0

        def distance(tilt):
            _, d, _ = self.ctx.evaluate(az, plate_z, tilt, [y])
            return d[0]

        for target, collided in ((4.9, True), (5.1, False)):
            lo, hi = 10.0, 25.0                     # distance falls with the tilt here
            self.assertGreater(distance(lo), target)
            self.assertLess(distance(hi), target)
            for _ in range(50):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if distance(mid) > target else (lo, mid)
            states, d, _ = self.ctx.evaluate(az, plate_z, hi, [y])
            self.assertAlmostEqual(d[0], target, places=5)
            self.assertEqual(states[0] == 'COLLISION', collided)
            self.assertEqual(bool(beam_plate_contacts(self.ctx)), collided)


class GeneratedRowTests(StudyTest):
    def test_4_known_generated_collisions_are_reproduced(self):
        m = self.ctx.machine
        for index, x, y, z1, z2, z3, kind, distance in KNOWN_BEAM_ROWS:
            m.set_head_xy(x, y)
            m.bed.set_actuators([z1, z2, z3])
            contacts = beam_plate_contacts(self.ctx)
            self.assertEqual([c.kind for c in contacts], [kind], index)
            self.assertAlmostEqual(contacts[0].distance_mm, distance, places=3)
            centre, _, tilt, az = self.ctx.plate_geometry()
            states, d, _ = self.ctx.evaluate(az, centre[2], tilt, [y])
            self.assertEqual(states, ['COLLISION'])
            np.testing.assert_allclose(m.bed.motors, [z1, z2, z3], atol=1e-6)
            self.assertAlmostEqual(d[0], distance, places=3)

    def test_5_fingerprint_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fiveaxis_mesh_generated.csv'
            path.write_text('index,status\n0,VALID\n', encoding='utf-8')
            (Path(tmp) / 'fiveaxis_mesh_generated_summary.json').write_text(json.dumps(
                {'machine_profile': {'machine_fingerprint': 'masik-gep'}}), encoding='utf-8')
            with self.assertRaises(SystemExit):
                st.analyse_generated(self.ctx, path)


class GridTests(StudyTest):
    GRID = {'azimuth_deg': [320.0, 330.0], 'plate_z_world_mm': [30.0],
            'tilt_deg': [float(t) for t in np.arange(0, 30.01, 0.5)],
            'head_y_mm': [float(y) for y in range(300, 421, 10)]}

    def test_6_states_cover_all_four_categories(self):
        ys = [210.0, 500.0]                           # 500: beyond the beam ends
        level, _, _ = self.ctx.evaluate(0.0, 20.0, 0.0, ys)
        self.assertEqual(level, ['VALID', 'UNKNOWN'])
        out, _, _ = self.ctx.evaluate(0.0, -13.0, 10.0, ys)
        self.assertEqual(out, ['OUT_OF_LIMITS', 'OUT_OF_LIMITS'])
        hit, _, _ = self.ctx.evaluate(323.5, 30.8, 25.14, [360.0])
        self.assertEqual(hit, ['COLLISION'])

    def test_7_refined_boundary_brackets_and_is_repeatable(self):
        first = st.run_grid(None, self.GRID, True, 1)
        second = st.run_grid(None, self.GRID, True, 1)
        self.assertEqual(st.canonical_hash(first), st.canonical_hash(second))
        cells, worst, counts = first
        self.assertEqual(sum(counts.values()), 2 * 1 * 61 * 13)
        refined = [w for w in worst if w['lower_state'] == 'VALID']
        self.assertTrue(refined)
        for w in refined:
            lo, hi = w['bracket_deg']
            self.assertLess(hi - lo, 0.5 / 2 ** (st.BISECT_STEPS - 1))
            s_lo, _, _ = self.ctx.evaluate(w['azimuth_deg'], w['plate_z_world_mm'], lo,
                                           self.GRID['head_y_mm'])
            s_hi, d_hi, _ = self.ctx.evaluate(w['azimuth_deg'], w['plate_z_world_mm'], hi,
                                              self.GRID['head_y_mm'])
            self.assertNotIn('COLLISION', s_lo)
            self.assertIn('COLLISION', s_hi)
            self.assertAlmostEqual(min(d for d in d_hi if math.isfinite(d)), 5.0, delta=0.05)

    def test_8_lower_beam_collides_earlier(self):
        cell = {'azimuth_deg': [323.0], 'plate_z_world_mm': [30.0],
                'tilt_deg': [float(t) for t in np.arange(0, 30.01, 0.5)],
                'head_y_mm': [float(y) for y in range(330, 401, 10)]}
        tilts = []
        with tempfile.TemporaryDirectory() as tmp:
            for bottom in (-45.0, -50.0, -55.0):
                path = st.variant_config(tmp, bottom)
                _, worst, _ = st.run_grid(str(path), cell, True, 1)
                tilts.append(worst[0]['collision_tilt_deg'])
        self.assertTrue(all(t is not None for t in tilts), tilts)
        self.assertLess(tilts[0], tilts[1])            # −45 is 5 mm nearer the plate
        self.assertLess(tilts[1], tilts[2])


class SideEffectTests(unittest.TestCase):
    def test_9_no_side_effects_and_never_safe(self):
        config = hashlib.sha256(Path(mc.CONFIG_V1_2_PATH).read_bytes()).hexdigest()
        db = ROOT / 'learning_db' / 'fiveaxis_learning.sqlite'
        db_state = db.stat().st_mtime_ns if db.exists() else None
        ctx = st.Context()
        ctx.evaluate(323.5, 30.8, 25.14, [360.0])
        with tempfile.TemporaryDirectory() as tmp:
            st.variant_config(tmp, -40.0)
        self.assertEqual(hashlib.sha256(Path(mc.CONFIG_V1_2_PATH).read_bytes()).hexdigest(),
                         config)
        self.assertEqual(db.stat().st_mtime_ns if db.exists() else None, db_state)
        legacy = mp.load_active_profile(mp.LEGACY)
        self.assertEqual(ppe.machine_config_fingerprint(legacy.machine), '15270318703e483673b9')
        self.assertEqual(ppe.world_fingerprint(legacy.world), '6d8f4e74d4bd442fc3f5')
        self.assertEqual(st.QUALIFICATION, 'NOT_QUALIFIED')
        self.assertNotIn('SAFE', st.STATES)

    def test_10_results_are_bound_to_the_profile_fingerprint(self):
        ident = st.identity(st.load_profile())
        self.assertEqual(ident['machine_fingerprint'], EXPECTED_MACHINE_FINGERPRINT)
        self.assertEqual(ident['machine_profile'], 'config-v1.2')
        for key in ('world_fingerprint', 'registry_fingerprint', 'profile_config_id',
                    'config_sha256'):
            self.assertTrue(ident[key], key)
        summary = (ROOT / 'headless_results' / 'task_02_07_01' / EXPECTED_MACHINE_FINGERPRINT
                   / 'study_summary.json')
        if summary.exists():                          # produced by the full study run
            data = json.loads(summary.read_text(encoding='utf-8'))
            self.assertEqual(data['identity']['machine_fingerprint'],
                             EXPECTED_MACHINE_FINGERPRINT)
            self.assertEqual(data['qualification'], 'NOT_QUALIFIED')
            body = {k: v for k, v in data.items() if k != 'result_sha256'}
            self.assertEqual(st.canonical_hash(body), data['result_sha256'])


if __name__ == '__main__':
    unittest.main()
