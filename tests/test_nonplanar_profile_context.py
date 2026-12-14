"""EXFIX-01: provenance and profile limits across the opt-in M18–M20 chain.

Isolation (CHECKPOINT-04-FIX-R2 F1): pipeline discovery may already hold the historical
v2.0.11 ``core`` package in sys.modules. Imported as a module (discovery, ``-m unittest``)
this file imports no ``core`` code and leaves sys.path alone; its only test runs the
CHILD_CASES in a fresh ``-E -B`` interpreter on the active source through the common
protocol (tests/child_protocol.py, TEST-HARDEN-01) and fails closed on the child's record
against the frozen registry (exact test IDs, outcomes, first-party import paths).
"""

import dataclasses
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':               # fresh child interpreter: active source only
    if str(SOURCE) in sys.path:
        sys.path.remove(str(SOURCE))
    sys.path.insert(0, str(SOURCE))

    import trimesh  # noqa: E402

    from core.machine import machine_profiles as mp  # noqa: E402
    from core.machine import motion_5d as m5  # noqa: E402
    from core.slicing import deposition_process as dp  # noqa: E402
    from core.slicing import nonplanar_deposition as m19  # noqa: E402
    from core.slicing import nonplanar_layers as m18  # noqa: E402
    from core.slicing import nonplanar_motion as m20  # noqa: E402


class NonplanarProfileContextTests(unittest.TestCase):
    def setUp(self):
        self.mesh = trimesh.creation.box([20.0, 20.0, 0.4])
        self.mesh.apply_translation([0.0, 0.0, 0.2])
        self.process = dp.ProcessParams(nozzle_diameter_mm=0.4, extrusion_width_mm=0.4,
                                        layer_height_mm=0.2, filament_diameter_mm=1.75,
                                        tip_clearance_mm=0.05)

    def sequence(self, **kwargs):
        return m18.build_sequence(self.mesh, m18.ProfileField.flat(), spacing_mm=0.2,
                                  **kwargs)

    def deposition(self, sequence):
        path = m19.PathInput('line', 0, ((-5.0, 0.0), (5.0, 0.0)))
        bed = dp.FlatSupport(0.0, (-10.0, -10.0, 10.0, 10.0), 'fixture')
        return m19.evaluate_plan(sequence, self.mesh, self.process, [path], bases=[bed])

    def test_model_results_carry_the_actual_profile(self):
        with patch.dict(os.environ, {}, clear=True):
            config = self.sequence()
        with patch.dict(os.environ, {mp.PROFILE_ENV: 'legacy'}):
            legacy = self.sequence()
            explicit = self.sequence(machine_profile='config-v1.2')

        expected = {'machine_profile': 'config-v1.2',
                    'profile_config_id': 'mcfg-5fd2239aed36b1a4',
                    'config_sha256': m5.EXPECTED_CONFIG_SHA256,
                    'machine_fingerprint': m5.EXPECTED_FINGERPRINT}
        for result in (config.summary(), config.layers[0].to_json(),
                       self.deposition(config).to_json(), explicit.summary()):
            self.assertEqual({key: result['machine_identity'][key] for key in expected},
                             expected)
        self.assertEqual(legacy.machine_identity['machine_profile'], 'legacy')
        self.assertEqual(legacy.machine_identity['profile_config_id'], 'mcfg-84617f3afca13389')
        self.assertIsNone(legacy.machine_identity['config_sha256'])
        self.assertEqual(legacy.max_tilt_deg, 45.0)

    def test_field_tilt_respects_selected_profile_and_invalid_profile_is_rejected(self):
        with self.assertRaises(mp.ProfileError):
            self.sequence(machine_profile='unregistered')
        steep = m18.ProfileField((1.0, 0.0), (-10.0, 10.0), (-8.0, 8.0))
        with self.assertRaises(m18.NonplanarError) as caught:
            m18.build_sequence(self.mesh, steep, offsets=[0.2], machine_profile='config-v1.2',
                               max_tilt_deg=45.0)
        self.assertEqual(caught.exception.code, 'TILT_ABOVE_LIMIT')
        legacy = m18.build_sequence(self.mesh, steep, offsets=[0.2], machine_profile='legacy')
        self.assertEqual(len(legacy.layers), 1)

    def test_motion_rejects_foreign_and_missing_profile_evidence(self):
        engine = m5.engine_for('config-v1.2')
        legacy = self.sequence(machine_profile='legacy')
        selected = self.sequence(machine_profile=engine.profile)
        model = self.deposition(selected)
        for prior, sequence in ((self.deposition(legacy), legacy),
                                (dataclasses.replace(model, machine_identity={}), selected),
                                (dataclasses.replace(model, machine_identity={
                                    **model.machine_identity, 'machine_fingerprint': 'wrong'}),
                                 selected)):
            with self.subTest(identity=prior.machine_identity):
                with self.assertRaises(m20.BridgeError) as caught:
                    m20.bridge_plan(prior, sequence, self.mesh, self.process, engine)
                self.assertEqual(caught.exception.code, 'MODEL_MACHINE_PROFILE_MISMATCH')

        plan = m20.bridge_plan(model, selected, self.mesh, self.process, engine)
        self.assertEqual(plan.identity['machine']['profile_config_id'],
                         model.machine_identity['profile_config_id'])
        self.assertEqual(plan.identity['machine']['config_sha256'],
                         model.machine_identity['config_sha256'])


# --- discovery-safe isolation (CHECKPOINT-04-FIX-R2 F1) -------------------------------------
CHILD_CASES = ('NonplanarProfileContextTests',)


class ActiveSourceIsolationTest(unittest.TestCase):
    """The only test discovery sees: the real suite runs in a fresh interpreter."""

    def test_suite_passes_in_a_fresh_active_source_interpreter(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveSourceIsolationTest, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveSourceIsolationTest, CHILD_CASES)
