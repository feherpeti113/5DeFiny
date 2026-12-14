"""TASK-02.4: headless replay/generation/calibration and the sphere script run on
the selected machine profile, and the legacy results stay bit-identical.

The scripts run in subprocesses (they import the active ``core`` package from
the release source, which must not mix with this test process).
"""
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
HEADLESS = ROOT / 'fiveaxis_headless.py'
SPHERE = ROOT / 'sphere_fast_calibration.py'
LOG = ROOT / 'tests' / 'fixtures' / 'calibration_samples_0032_excerpt.log'
SPHERE_STL = ROOT / 'tests' / 'fixtures' / 'modellsphere.stl'   # bytes of the former root model
V12 = 'config-v1.2'
LEGACY_MACHINE_FINGERPRINT = '15270318703e483673b9'
LEGACY_WORLD_FINGERPRINT = '6d8f4e74d4bd442fc3f5'
# Outputs of the unmodified (pre-TASK-02.4) scripts with the legacy machine.
LEGACY_SPHERE_300_CSV_SHA256 = '1573cc59818d6763c353b7137ac38a7c5c4b2dd96a31f449ba10e4713f7e7adb'
LEGACY_GENERATE_400_CSV_SHA256 = '9cba66608d54cae1d3098838b1a9b54cc6732ed9e178aa7705838afb14c75850'
LEGACY_REPLAY_CSV_SHA256 = '2302afe14cbb6e01b3cee848d23e075783228a42afda32553c2195985ffe01ac'
CALIBRATION = ['--calibration', '--calibration-spacing', '25', '--calibration-layer-height',
               '25', '--calibration-tilt-step', '10', '--calibration-azimuth-step', '60']


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class HeadlessProfileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def run_script(self, script, *arguments, env=None, cwd=None, ok=True):
        environment = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
        environment.update(env or {})
        result = subprocess.run(       # -E: no PYTHON* import redirection; -B: no bytecode
            [sys.executable, '-E', '-B', str(script), *map(str, arguments), '--progress', '0'],
            cwd=cwd or ROOT, env=environment, capture_output=True, text=True, timeout=600)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout[-2000:])
        return result

    def headless(self, *arguments, **kwargs):
        return self.run_script(HEADLESS, '--project', ROOT, *arguments, **kwargs)

    def summary(self, path):
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        return data, data['machine_profile']

    def assert_limits_respected(self, csv_path, low, high):
        rows = [row for row in csv.DictReader(Path(csv_path).open(encoding='utf-8'))
                if row['kinematic_ok'] == 'True']
        self.assertTrue(rows, csv_path)
        for row in rows:
            for column in ('z1_mm', 'z2_mm', 'z3_mm'):
                self.assertTrue(low - 1e-9 <= float(row[column]) <= high + 1e-9,
                                (column, row[column]))
        return rows


class LegacyUnchangedTests(HeadlessProfileTest):
    def test_explicit_legacy_outputs_are_bit_identical(self):
        out = self.dir / 'gen'
        self.headless('--generate', 400, '--profile', 'legacy', '--out', out,
                      env={'FIVEAXIS_MACHINE_PROFILE': V12})
        self.assertEqual(sha256(out / 'fiveaxis_mesh_generated.csv'),
                         LEGACY_GENERATE_400_CSV_SHA256)
        data, profile = self.summary(out / 'fiveaxis_mesh_generated_summary.json')
        self.assertEqual(data['status_counts'], {'COLLISION': 15, 'OUT_OF_LIMITS': 147,
                                                 'VALID': 238})
        self.assertEqual(profile['machine_profile'], 'legacy')
        self.assertEqual(profile['actuator_limits_mm'], [-50.0, 300.0])
        self.assertEqual(profile['plate_top_above_joints_mm'], 0.0)
        self.assertEqual(profile['machine_fingerprint'], LEGACY_MACHINE_FINGERPRINT)
        self.assertEqual(profile['world_fingerprint'], LEGACY_WORLD_FINGERPRINT)

    def test_legacy_replay_and_calibration_are_unchanged(self):
        out = self.dir / 'replay'
        self.headless(LOG, '--profile', 'legacy', '--out', out)
        self.assertEqual(sha256(out / f'{LOG.stem}_headless.csv'), LEGACY_REPLAY_CSV_SHA256)
        data, profile = self.summary(out / f'{LOG.stem}_summary.json')
        self.assertEqual(data['status_counts'], {'OUT_OF_LIMITS': 16, 'VALID': 44})
        self.assertEqual(data['project_config']['z_min_mm'], -50.0)
        cal = self.dir / 'cal'
        self.headless(*CALIBRATION, '--profile', 'legacy', '--out', cal)
        data, profile = self.summary(cal / 'calibration_headless_summary.json')
        self.assertEqual(data['status_counts'], {'KINEMATIC_OK': 1147, 'ACTUATOR_LIMIT': 153})
        self.assertEqual(profile['machine_fingerprint'], LEGACY_MACHINE_FINGERPRINT)

    def test_legacy_sphere_is_bit_identical(self):
        out = self.dir / 'sphere'
        self.run_script(SPHERE, '--stl', SPHERE_STL, '--points', 300, '--profile', 'legacy',
                        '--out', out)
        self.assertEqual(sha256(out / 'sphere_calibration_points.csv'),
                         LEGACY_SPHERE_300_CSV_SHA256)
        data, profile = self.summary(out / 'sphere_calibration_summary.json')
        self.assertEqual(profile['machine_profile'], 'legacy')
        self.assertEqual(data['counts']['VALID'], 31)


class ConfigProfileTests(HeadlessProfileTest):
    def test_every_mode_defaults_to_the_same_v1_2_profile(self):
        fingerprints, worlds = set(), set()
        cases = (
            (HEADLESS, ('--generate', 60), 'gen', 'fiveaxis_mesh_generated_summary.json',
             'fiveaxis_mesh_generated.csv'),
            (HEADLESS, (LOG,), 'replay', f'{LOG.stem}_summary.json', f'{LOG.stem}_headless.csv'),
            (HEADLESS, tuple(CALIBRATION), 'cal', 'calibration_headless_summary.json', None),
            (SPHERE, ('--stl', SPHERE_STL, '--points', 150), 'sphere',
             'sphere_calibration_summary.json', 'sphere_calibration_points.csv'),
        )
        for script, arguments, name, summary, rows in cases:
            out = self.dir / name
            extra = ('--project', ROOT) if script is HEADLESS else ()
            self.run_script(script, *extra, *arguments, '--out', out)
            data, profile = self.summary(out / summary)
            self.assertEqual(data.get('backend_version', data.get('version')), VERSION)
            self.assertEqual(profile['machine_profile'], V12, name)
            self.assertEqual(profile['actuator_limits_mm'], [7.0, 300.0], name)
            self.assertEqual(profile['plate_top_above_joints_mm'], 20.0, name)
            self.assertEqual((profile['max_tilt_deg'], profile['max_tilt_enforced']),
                             (30.0, True), name)
            self.assertIn('fiveaxis_machine_geometry_v1_2.json', profile['profile_source'])
            self.assertEqual(profile['profile_config_id'], 'mcfg-5fd2239aed36b1a4')
            self.assertEqual(profile['config_sha256'],
                             '2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668')
            self.assertIn('machine_frame', profile['collision_parts'])
            # TASK-02.5: 5 mm structural clearance on every v1.2 part (pair rule: max).
            self.assertEqual({part['clearance_mm']
                              for part in profile['collision_parts'].values()}, {5.0})
            worlds.add(profile['world_fingerprint'])
            self.assertEqual(profile['collision_geometry_coverage']['machine_structure'],
                             'MISSING')
            self.assertNotEqual(profile['world_fingerprint'], LEGACY_WORLD_FINGERPRINT)
            fingerprints.add(profile['machine_fingerprint'])
            if rows:
                self.assert_limits_respected(out / rows, 7.0, 300.0)
            if name == 'replay':
                overall = json.loads((out / 'fiveaxis_headless_overall.json').read_text())
                self.assertEqual(overall['machine_profile_identity'], profile)
        self.assertEqual(len(fingerprints), 1)
        self.assertNotIn(LEGACY_MACHINE_FINGERPRINT, fingerprints)
        # The scripts' fingerprint is the one the GUI computes for the profile.
        source = ROOT / 'versions' / f'v{VERSION}' / 'source'
        init = str((source / 'core' / '__init__.py').resolve())
        gui = subprocess.run(
            [sys.executable, '-E', '-B', '-c',
             'import os, core;'
             f'assert os.path.realpath(core.__file__) == {init!r}, core.__file__;'
             'from core.machine import machine_profiles as mp, path_point_evaluator as ppe;'
             f'assert os.path.realpath(mp.__file__).startswith({str(source.resolve())!r});'
             f'assert os.path.realpath(ppe.__file__).startswith({str(source.resolve())!r});'
             f'p = mp.load_active_profile("{V12}");'
             'print(ppe.machine_config_fingerprint(p.machine), ppe.world_fingerprint(p.world))'],
            cwd=source, env={k: v for k, v in os.environ.items()
                             if k != 'FIVEAXIS_MACHINE_PROFILE'},
            capture_output=True, text=True, check=True, timeout=600)
        machine_fp, world_fp = gui.stdout.split()
        self.assertEqual(fingerprints, {machine_fp})
        self.assertEqual(worlds, {world_fp})          # same clearances as the GUI

    def test_environment_variable_selects_the_profile(self):
        out = self.dir / 'gen'
        self.headless('--generate', 1, '--out', out,
                      env={'FIVEAXIS_MACHINE_PROFILE': 'legacy'})
        _, profile = self.summary(out / 'fiveaxis_mesh_generated_summary.json')
        self.assertEqual(profile['machine_profile'], 'legacy')

    def test_non_legacy_default_output_never_touches_the_legacy_folder(self):
        self.headless(*CALIBRATION, cwd=self.dir)
        self.assertTrue((self.dir / 'headless_results' / V12 /
                         'calibration_headless_summary.json').is_file())
        self.assertFalse((self.dir / 'headless_results' /
                          'calibration_headless_summary.json').exists())

    def test_z_limits_can_only_be_narrowed(self):
        out = self.dir / 'narrow'
        self.headless(*CALIBRATION, '--profile', V12, '--z-min', 10, '--out', out)
        _, profile = self.summary(out / 'calibration_headless_summary.json')
        self.assertEqual(profile['actuator_limits_mm'], [10.0, 300.0])
        for profile_name, value in ((V12, 0.0), ('legacy', -60.0)):
            result = self.headless(*CALIBRATION, '--profile', profile_name, '--z-min', value,
                                   '--out', self.dir / 'bad', ok=False)
            self.assertIn('nem bővíthető', result.stderr)


class BrokenProfileTests(HeadlessProfileTest):
    def test_unknown_profile_fails_without_writing_results(self):
        out = self.dir / 'none'
        for script, extra in ((HEADLESS, ('--project', ROOT, *CALIBRATION)),
                              (SPHERE, ('--stl', SPHERE_STL, '--points', 10))):
            result = self.run_script(script, *extra, '--profile', 'nincs-ilyen', '--out', out,
                                     ok=False)
            self.assertIn('nincs-ilyen', result.stderr)
            self.assertFalse(any(out.glob('*.json')) if out.exists() else False)


if __name__ == '__main__':
    unittest.main()
