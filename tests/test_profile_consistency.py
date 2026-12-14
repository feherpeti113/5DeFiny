"""EXFIX-01: one machine-profile selection rule and one coordinate contract.

Selection: explicit argument → $FIVEAXIS_MACHINE_PROFILE → config-v1.2; legacy only when
named; invalid names are rejected (no fallback). Frames: actuator q (down-positive joint Z),
machine frame (+Z up, nozzle plane 0), configuration world (+Z down), plate-local frame,
joint → plate offset along the plate normal. The GUI half of "GUI = headless default" is
in core/ui/test_machine_profile_gui.py; M18–M20 provenance in test_nonplanar_profile_context.

Isolation (CHECKPOINT-04-FIX-R2 F1): pipeline discovery may already hold the historical
v2.0.11 ``core`` package in sys.modules. Imported as a module (discovery, ``-m unittest``)
this file imports no ``core`` code and leaves sys.path alone; its only test runs the
CHILD_CASES in a fresh ``-E -B`` interpreter on the active source through the common
protocol (tests/child_protocol.py, TEST-HARDEN-01) and fails closed on the child's record
against the frozen registry (exact test IDs, outcomes, first-party import paths).
"""

import copy
import dataclasses
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
HEADLESS = ROOT / 'fiveaxis_headless.py'
CONFIG_SHA256 = '2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668'

if __name__ == '__main__':               # fresh child interpreter: active source only
    for entry in (str(ROOT), str(SOURCE)):
        if entry in sys.path:
            sys.path.remove(entry)
    sys.path.insert(0, str(SOURCE))      # active core first, then the root scripts
    sys.path.insert(1, str(ROOT))

    import numpy as np  # noqa: E402

    from core.machine import machine_config as mc  # noqa: E402
    from core.machine import machine_profiles as mp  # noqa: E402
    from core.machine import motion_5d as m5  # noqa: E402
    from core.machine import path_point_evaluator as ppe  # noqa: E402
    from core.slicing import nonplanar_layers as m18  # noqa: E402
    import fiveaxis_headless as fh  # noqa: E402

    V12, LEGACY = mp.CONFIG_V1_2, mp.LEGACY
    PINNED = {   # identities before EXFIX-01 (HEAD a964bdf / EXMATH-00 probe)
        V12: {'profile_config_id': 'mcfg-5fd2239aed36b1a4', 'config_sha256': CONFIG_SHA256,
              'machine_fingerprint': 'c69fab729cff2435e904',
              'world_fingerprint': '66edf433018d5d1aa76e'},
        LEGACY: {'profile_config_id': 'mcfg-84617f3afca13389', 'config_sha256': None,
                 'machine_fingerprint': '15270318703e483673b9',
                 'world_fingerprint': '6d8f4e74d4bd442fc3f5'},
    }
INVALID_NAMES = ('', ' ', 'config-v1.2 ', 'CONFIG-V1.2', 'v1.2', 'nincs-ilyen')
TOL = 1e-9


def clean_environment(**values):
    """os.environ without the profile variable (plus ``values``) for one block."""
    env = {k: v for k, v in os.environ.items() if k != mp.PROFILE_ENV}
    env.update(values)
    return mock.patch.dict(os.environ, env, clear=True)


def pinned(identity):
    return {key: identity[key] for key in PINNED[V12]}


def backend(name=None):
    return fh.ProfileBackend(fh.discover_project(ROOT), name)


class SelectionRuleTests(unittest.TestCase):
    def test_default_is_config_v1_2_in_every_active_entry_point(self):
        with clean_environment():
            self.assertEqual(mp.resolve_profile_selection(), (V12, mp.SELECTED_DEFAULT))
            library = mp.load_active_profile()
            headless = backend()
            limit, m18_identity = m18.machine_context()
            engine = m5.engine_for()
        self.assertEqual(mp.DEFAULT_PROFILE, V12)
        for name, identity in (
                ('library', mp.profile_identity(library)),
                ('headless', headless.metadata(headless.new_machine())),
                ('m18', m18_identity),
                ('motion5d', {**engine.identity,
                              'world_fingerprint': ppe.world_fingerprint(engine.profile.world)})):
            self.assertEqual(identity['machine_profile'], V12, name)
            self.assertEqual(pinned(identity), PINNED[V12], name)
        self.assertEqual(headless.name, V12)
        self.assertEqual(limit, 30.0)

    def test_explicit_selection_wins_over_the_environment(self):
        with clean_environment(**{mp.PROFILE_ENV: V12}):
            self.assertEqual(mp.resolve_profile_selection(LEGACY),
                             (LEGACY, mp.SELECTED_EXPLICIT))
            self.assertEqual(mp.load_active_profile(LEGACY).name, LEGACY)
            self.assertEqual(backend(LEGACY).name, LEGACY)
            self.assertEqual(m18.machine_context(LEGACY)[1]['machine_profile'], LEGACY)
        with clean_environment(**{mp.PROFILE_ENV: LEGACY}):
            self.assertEqual(mp.load_active_profile(V12).name, V12)
            self.assertEqual(backend(V12).name, V12)
            self.assertEqual(m5.engine_for(V12).profile.name, V12)

    def test_explicit_legacy_keeps_its_historical_identity(self):
        profile = mp.load_active_profile(LEGACY)
        self.assertEqual(pinned(mp.profile_identity(profile)), PINNED[LEGACY])
        self.assertEqual(mp.motion_limits(profile)['actuator_mm'], (-50.0, 300.0))
        self.assertEqual(m18.machine_context(LEGACY)[0], 45.0)

    def test_environment_variable_overrides_the_default(self):
        with clean_environment(**{mp.PROFILE_ENV: LEGACY}):
            self.assertEqual(mp.resolve_profile_selection(), (LEGACY, mp.SELECTED_ENVIRONMENT))
            self.assertEqual(mp.load_active_profile().name, LEGACY)
            self.assertEqual(backend().name, LEGACY)
            self.assertEqual(m18.machine_context()[1]['machine_profile'], LEGACY)
            # The 5D checker follows the same rule and refuses legacy (no part registry):
            # an explicit error, never a silent switch back to config-v1.2.
            with self.assertRaises(mp.ProfileError):
                m5.engine_for()

    def test_invalid_profiles_are_rejected_without_fallback(self):
        for name in INVALID_NAMES:
            with self.subTest(name=name):
                with self.assertRaises(mp.ProfileError):
                    mp.load_active_profile(name)
                with self.assertRaises(mp.ProfileError):
                    backend(name)
                with self.assertRaises(mp.ProfileError):
                    m18.machine_context(name)
                with clean_environment(**{mp.PROFILE_ENV: name}):
                    self.assertEqual(mp.resolve_profile_selection(),
                                     (name, mp.SELECTED_ENVIRONMENT))
                    with self.assertRaises(mp.ProfileError):
                        mp.load_active_profile()
                    with self.assertRaises(mp.ProfileError):
                        backend()
        with self.assertRaises(mp.ProfileError):
            mp.select_profile(42)

    def test_headless_cli_rejects_an_invalid_profile_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'out'
            env = {k: v for k, v in os.environ.items() if k != mp.PROFILE_ENV}
            result = subprocess.run(
                [sys.executable, '-B', str(HEADLESS), '--generate', '1', '--profile',
                 'nincs-ilyen', '--out', str(out)],
                cwd=tmp, env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn('Ismeretlen gépprofil', result.stderr)
            self.assertFalse(out.exists())
            self.assertFalse((Path(tmp) / 'headless_results').exists())


class ConfigValuesTests(unittest.TestCase):
    def test_config_v1_2_values_are_verified_and_unchanged(self):
        self.assertEqual(hashlib.sha256(mc.CONFIG_V1_2_PATH.read_bytes()).hexdigest(),
                         CONFIG_SHA256)
        profile = mp.load_active_profile(V12)
        data, machine = profile.config.data, profile.machine
        bed = machine.bed
        self.assertEqual((data['corexy']['x_limits_mm'], data['corexy']['y_limits_mm']),
                         ([0.0, 420.0], [0.0, 420.0]))
        self.assertEqual((machine.workspace_x, machine.workspace_y), ((0.0, 420.0), (0.0, 420.0)))
        self.assertEqual((data['bed']['size_mm']['x'], data['bed']['size_mm']['y']),
                         (400.0, 400.0))
        self.assertEqual((bed.platform_width, bed.platform_depth), (400.0, 400.0))
        self.assertEqual(bed.actuator_limits, (7.0, 300.0))
        self.assertEqual(mp.home_actuator_mm(data), 20.0)
        np.testing.assert_array_equal(profile.fresh_machine().bed.motors, (20.0, 20.0, 20.0))
        self.assertEqual(bed.plate_top_above_joints_mm, 20.0)
        self.assertEqual((bed.max_tilt, bed.enforce_max_tilt), (30.0, True))
        self.assertTrue(profile.config.z_down)
        gantry = data['gantry']
        self.assertEqual((gantry['spans_axis'], gantry['travel_axis'], gantry['span_length_mm'],
                          gantry['beam_center_world_mm'], gantry['head_offset_from_beam_mm']),
                         ('x', 'y', 420.0, 210.0, -10.0))
        self.assertEqual((machine.beam.axis, machine.beam.travel_axis,
                          float(machine.beam.length_mm), float(machine.beam.center_mm),
                          float(machine.beam.head_offset_mm),
                          tuple(float(v) for v in machine.beam.head_limits)),
                         ('x', 'y', 420.0, 210.0, -10.0, (0.0, 420.0)))


class CoordinateContractTests(unittest.TestCase):
    def setUp(self):
        self.v12 = mp.load_active_profile(V12)
        self.legacy = mp.load_active_profile(LEGACY)

    def test_home_z_and_plate_surface_transform(self):
        frames = mp.coordinate_frames(self.v12)
        self.assertEqual(frames['contract'], mp.FRAME_CONTRACT)
        self.assertEqual(frames['actuator_q']['limits_mm'], [7.0, 300.0])
        self.assertEqual(frames['actuator_q']['home_mm'], [20.0, 20.0, 20.0])
        self.assertEqual(frames['nozzle_reference']['world_z_mm'], 0.0)
        self.assertEqual(frames['nozzle_reference']['machine_z_mm'], 0.0)
        self.assertEqual(frames['joint_to_plate_offset']['distance_mm'], 20.0)
        home = frames['home']
        np.testing.assert_allclose(home['joint_machine_z_mm'], [-20.0] * 3, atol=TOL)
        np.testing.assert_allclose(home['joint_world_z_mm'], [20.0] * 3, atol=TOL)
        np.testing.assert_allclose(home['plate_top_center_machine_mm'], [210.0, 210.0, 0.0],
                                   atol=TOL)
        self.assertAlmostEqual(home['plate_top_center_world_z_mm'], 0.0, delta=TOL)  # = tip
        np.testing.assert_allclose(home['plate_normal_machine'], [0.0, 0.0, 1.0], atol=TOL)
        np.testing.assert_allclose(home['joint_to_plate_distance_along_normal_mm'], [20.0] * 3,
                                   atol=TOL)
        # The level plate top: world Z = q − 20 (tip 0): q 7 → 13 mm above the tip.
        for q, top in ((7.0, -13.0), (20.0, 0.0), (150.0, 130.0), (300.0, 280.0)):
            frame = mp.plate_frame(self.v12, [q] * 3)
            self.assertAlmostEqual(frame['plate_top_center_world_z_mm'], top, delta=TOL)
            np.testing.assert_allclose(frame['joint_world_z_mm'], [q] * 3, atol=TOL)
            self.assertAlmostEqual(frame['plate_top_center_machine_mm'][2], -top, delta=TOL)
        with self.assertRaises(ValueError):
            mp.plate_frame(self.v12, [0.0] * 3)               # below the +7 mm limit
        legacy = mp.coordinate_frames(self.legacy)
        self.assertIsNone(legacy['config_world_frame'])
        self.assertEqual(legacy['actuator_q']['home_mm'], [0.0, 0.0, 0.0])
        self.assertEqual(legacy['home']['joint_to_plate_offset_mm'], 0.0)
        np.testing.assert_allclose(legacy['home']['plate_top_center_machine_mm'],
                                   [200.0, 200.0, 0.0], atol=TOL)
        self.assertNotIn('plate_top_center_world_z_mm', legacy['home'])

    def tilted(self, tilt, azimuth, profile=None):
        profile = profile or self.v12
        machine = profile.fresh_machine()
        machine.bed.set_tilt(tilt, azimuth)
        return machine, mp.plate_frame(profile, machine.bed.motors)

    def test_positive_and_negative_table_tilt(self):
        side = np.array([[0.0, 0.0, 0.0], [80.0, 0.0, 0.0]])        # plate-local, +X side
        drop = {}
        for azimuth in (0.0, 180.0):
            machine, frame = self.tilted(10.0, azimuth)
            self.assertAlmostEqual(frame['tilt_deg'], 10.0, delta=1e-9)
            np.testing.assert_allclose(frame['joint_to_plate_distance_along_normal_mm'],
                                       [20.0] * 3, atol=1e-9)
            self.assertAlmostEqual(frame['joint_to_plate_offset_machine_z_mm'],
                                   20.0 * math.cos(math.radians(10.0)), delta=1e-9)
            points = machine.bed.local_to_world(side)
            world = self.v12.model_to_world(points)
            drop[azimuth] = (points[1, 2] - points[0, 2], world[1, 2] - world[0, 2],
                             frame['plate_normal_machine'][0])
        machine_dz, world_dz, nx = drop[0.0]
        self.assertLess(machine_dz, -1.0)         # azimuth 0: +X side lower (down-slope +X)
        self.assertGreater(world_dz, 1.0)         # … i.e. larger world Z (+Z down)
        self.assertGreater(nx, 0.0)
        machine_dz2, world_dz2, nx2 = drop[180.0]
        self.assertAlmostEqual(machine_dz2, -machine_dz, delta=1e-6)   # mirrored tilt
        self.assertAlmostEqual(world_dz2, -world_dz, delta=1e-6)
        self.assertAlmostEqual(nx2, -nx, delta=1e-9)
        with self.assertRaises(ValueError):
            self.tilted(31.0, 0.0)                # config-v1.2 enforces 30°

    def test_model_machine_model_round_trip(self):
        local = np.array([[0.0, 0.0, 0.0], [50.0, -30.0, 12.5], [-120.0, 80.0, 3.0],
                          [199.0, 199.0, 0.0], [-199.0, 10.0, 40.0]])
        poses = [(None, None), (10.0, 0.0), (10.0, 180.0), (25.0, 135.0), (29.0, 300.0)]
        for profile in (self.v12, self.legacy):
            for tilt, azimuth in poses:
                with self.subTest(profile=profile.name, tilt=tilt, azimuth=azimuth):
                    machine = profile.fresh_machine()
                    if tilt is not None:
                        machine.bed.set_tilt(tilt, azimuth)
                    bed = machine.bed
                    in_machine = bed.local_to_world(local)
                    in_world = profile.model_to_world(in_machine)
                    back = bed.world_to_local(profile.world_to_model(in_world))
                    np.testing.assert_allclose(back, local, atol=1e-9)
                    # plate-local Z = 0 lies on the plate surface of the machine frame
                    for point in in_machine[local[:, 2] == 0.0]:
                        self.assertAlmostEqual(point[2], bed.z_at(point[0], point[1]),
                                               delta=1e-9)
                    if profile.name == LEGACY:
                        np.testing.assert_array_equal(in_world, in_machine)
                    else:
                        np.testing.assert_allclose(in_world[:, 2], -in_machine[:, 2], atol=0)
                        np.testing.assert_array_equal(in_world[:, :2], in_machine[:, :2])


class IdentityTests(unittest.TestCase):
    def test_profile_fingerprints_are_unchanged_and_not_moved_by_the_new_services(self):
        for name in (V12, LEGACY):
            with self.subTest(profile=name):
                profile = mp.load_active_profile(name)
                before = mp.profile_identity(profile)
                motors = profile.machine.bed.motors.copy()
                self.assertEqual(pinned(before), PINNED[name])
                mp.coordinate_frames(profile)
                mp.plate_frame(profile, None)
                report = mp.profile_report(profile)
                m18.machine_context(profile)
                self.assertEqual(mp.profile_identity(profile), before)
                np.testing.assert_array_equal(profile.machine.bed.motors, motors)
                self.assertEqual(report['coordinate_frames']['contract'], mp.FRAME_CONTRACT)
                self.assertEqual(pinned(report), PINNED[name])
                json.dumps(report)                                   # JSON-safe


class ReuseExclusionTests(unittest.TestCase):
    """Stored results of the other profile are never reused under the new default."""

    def test_archived_checkpoint_from_the_previous_engine_is_rejected(self):
        from core.learning import evolve_path as ep

        archive = (ROOT / 'headless_results' / 'evolve_02a' / 'c69fab729cff2435e904'
                   / 'ev2a-205c57b5fdcb4850afac')
        saved = json.loads((archive / 'checkpoint.json').read_text(encoding='utf-8'))
        state = saved['state']
        config = json.loads((archive / 'run_config.json').read_text(encoding='utf-8'))['run_config']
        self.assertEqual(ep.sha(state), saved['state_sha256'])
        self.assertEqual(state['identity']['payload']['config_sha256'], CONFIG_SHA256)
        problem = ep.synthetic_problems()[state['problem']['name']]
        optimizer = ep.Optimizer(m5.engine_for(V12), problem, config)
        self.assertEqual(problem.to_json(), state['problem'])
        self.assertEqual(ep.sha(config), state['run_config_sha256'])
        self.assertTrue(any('engine_sha256' in reason for reason in optimizer.compatible(state)))
        with self.assertRaisesRegex(ep.EvolveError, 'engine_sha256'):
            optimizer.load_state(state)
        self.assertEqual(optimizer.generation, 0)

    def test_evaluator_results_of_another_profile_are_never_hit(self):
        legacy, v12 = mp.load_active_profile(LEGACY), mp.load_active_profile(V12)
        request = ppe.EvaluationRequest((12.0, -7.0, 3.0), ppe.normal_from_angles(8.0, 200.0))
        shared = ppe.MeshpointLimitsBridge()
        old = ppe.PathPointEvaluator(legacy.fresh_machine(), legacy.world,
                                     bridge=shared).evaluate(request)
        evaluator = ppe.PathPointEvaluator(v12.fresh_machine(), v12.world, bridge=shared)
        result = evaluator.evaluate(request)
        fresh = ppe.PathPointEvaluator(v12.fresh_machine(), v12.world,
                                       use_cache=False).evaluate(request)
        self.assertNotEqual(old.cache_key, result.cache_key)
        self.assertEqual((shared.hits, evaluator.computed), (0, 1))
        self.assertFalse(result.from_cache)
        self.assertEqual(result.config_fingerprint, PINNED[V12]['machine_fingerprint'])
        self.assertEqual(result.to_dict(), fresh.to_dict())
        with tempfile.TemporaryDirectory() as tmp:
            path = ppe.MeshpointLimitsBridge()
            ppe.PathPointEvaluator(legacy.fresh_machine(), legacy.world,
                                   bridge=path).evaluate(request)
            stored = path.save_jsonl(Path(tmp) / 'legacy_cache.jsonl')
            reloaded = ppe.MeshpointLimitsBridge()
            self.assertEqual(reloaded.load_jsonl(stored), 1)
            again = ppe.PathPointEvaluator(v12.fresh_machine(), v12.world, bridge=reloaded)
            self.assertEqual(again.evaluate(request).to_dict(), fresh.to_dict())
            self.assertEqual((reloaded.hits, again.computed), (0, 1))

    def test_motion_segment_of_another_profile_is_rejected(self):
        engine = m5.engine_for(V12)
        segment = engine.segment((100, 100, 60, 60, 60), (120, 110, 61, 60, 59))
        self.assertEqual(engine.evaluate(segment).status, m5.NO_DETECTED_VIOLATION)
        foreign = dataclasses.replace(segment, profile=LEGACY,
                                      machine_fingerprint=PINNED[LEGACY]['machine_fingerprint'],
                                      config_sha256='')
        result = engine.evaluate(foreign)
        self.assertNotEqual(result.status, m5.NO_DETECTED_VIOLATION)
        self.assertIn('PROFILE_MISMATCH', result.flags)


class Motion5DGateTests(unittest.TestCase):
    def test_existing_geometry_baseline_gate_passes_on_the_default(self):
        with clean_environment():
            engine = m5.engine_for()
        self.assertTrue(engine.baseline['passed'])
        self.assertFalse(engine.blocked)
        self.assertTrue(all(engine.baseline['checks'].values()), engine.baseline['checks'])
        self.assertEqual(engine.identity['config_sha256'], m5.EXPECTED_CONFIG_SHA256)
        self.assertEqual(engine.identity['machine_fingerprint'], m5.EXPECTED_FINGERPRINT)

    def test_gate_still_blocks_a_changed_geometry(self):
        data = copy.deepcopy(mc.load_machine_config(mc.CONFIG_V1_2_PATH).data)
        data['bed']['size_mm']['x'] = 390.0                 # hypothetical, not applied
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'changed.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            changed = mp.validate_profile(mp.config_profile(path))
            engine = m5.Motion5DEngine(changed)
        self.assertTrue(engine.blocked)
        self.assertFalse(engine.baseline['checks']['config_sha256'])
        self.assertFalse(engine.baseline['checks']['machine_fingerprint'])
        with self.assertRaises(mp.ProfileError):
            m5.geometry_baseline(mp.load_active_profile(LEGACY))


# --- discovery-safe isolation (CHECKPOINT-04-FIX-R2 F1) -------------------------------------
CHILD_CASES = ('SelectionRuleTests', 'ConfigValuesTests', 'CoordinateContractTests',
               'IdentityTests', 'ReuseExclusionTests', 'Motion5DGateTests')


class ActiveSourceIsolationTest(unittest.TestCase):
    """The only test discovery sees: the real suite runs in a fresh interpreter."""

    def test_suite_passes_in_a_fresh_active_source_interpreter(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveSourceIsolationTest, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveSourceIsolationTest, CHILD_CASES)
