"""TASK-02.4.5: separate regression tests for the profile-driven sphere and
headless runs.

Results are checked for correctness, not only counted: every CSV row is
recomputed by ``profile_result_verifier.py`` from the active release source
(limits, reached target and normal, 20 mm joint offset along the normal,
collision status). Legacy outputs are pinned to the outputs of commit db0228f
(the last commit before TASK-02.3…02.5; verified bit-identical on 2026-11-23).
"""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / ('v' + (ROOT / 'VERSION').read_text().strip()) / 'source'
HEADLESS = ROOT / 'fiveaxis_headless.py'
SPHERE = ROOT / 'sphere_fast_calibration.py'
SPHERE_STL = ROOT / 'tests' / 'fixtures' / 'modellsphere.stl'   # bytes of the former root model
VERIFIER = ROOT / 'tests' / 'profile_result_verifier.py'
LOG = ROOT / 'tests' / 'fixtures' / 'calibration_samples_0032_excerpt.log'
V12, LEGACY = 'config-v1.2', 'legacy'
CALIBRATION = ['--calibration', '--calibration-spacing', '25', '--calibration-layer-height',
               '25', '--calibration-tilt-step', '10', '--calibration-azimuth-step', '60']
# Outputs of commit db0228f with the legacy machine (reproducibility pins).
PINS = {
    'sphere_300': '1573cc59818d6763c353b7137ac38a7c5c4b2dd96a31f449ba10e4713f7e7adb',
    'sphere_2000': '74b42c0fe55378d0650e205262b670508e3efa91d817c1a6da2ce843a135aacd',
    'generate_400': '9cba66608d54cae1d3098838b1a9b54cc6732ed9e178aa7705838afb14c75850',
    'replay_fixture': '2302afe14cbb6e01b3cee848d23e075783228a42afda32553c2195985ffe01ac',
}
LEGACY_CALIBRATION_COUNTS = {'KINEMATIC_OK': 1147, 'ACTUATOR_LIMIT': 153}
LEGACY_MACHINE_FINGERPRINT = '15270318703e483673b9'
LEGACY_WORLD_FINGERPRINT = '6d8f4e74d4bd442fc3f5'


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k != 'FIVEAXIS_MACHINE_PROFILE'}
    env.update(extra)
    return env


def run(script, *arguments, env=None, ok=True, cwd=ROOT):
    # -E: PYTHON* variables cannot redirect imports; -B: no bytecode in the repository
    command = [sys.executable, '-E', '-B', str(script), *map(str, arguments)]
    if script in (HEADLESS, SPHERE):
        command.extend(['--progress', '0'])
    if script == SPHERE:
        command.extend(['--stl', str(SPHERE_STL)])
    result = subprocess.run(command, cwd=cwd, env=env or clean_env(), capture_output=True,
                            text=True, timeout=900)
    if ok and result.returncode != 0:
        raise AssertionError(f'{script.name} {arguments}: {result.stderr[-2000:]}')
    if not ok and result.returncode == 0:
        raise AssertionError(f'{script.name} {arguments} should have failed')
    return result


def origin_guarded(code):
    """``code`` wrapped so the child fails unless ``core`` and every ``core.*`` module it
    loaded come from the active release source (SOURCE-VALIDATION hardening)."""
    init = str((SOURCE / 'core' / '__init__.py').resolve())
    root = str(SOURCE.resolve()) + os.sep
    prefix = ('import os as _o, sys as _s\n'
              'import core as _core\n'
              f'assert _o.path.realpath(_core.__file__) == {init!r}, _core.__file__\n')
    suffix = ('\n_bad = {n: m.__file__ for n, m in list(_s.modules.items())\n'
              '        if (n == "core" or n.startswith("core.")) and getattr(m, "__file__", None)\n'
              f'        and not _o.path.realpath(m.__file__).startswith({root!r})}}\n'
              'assert not _bad, _bad\n')
    return prefix + code + suffix


def python_in_source(code):
    """Run a snippet with the active release source on the path (GUI view)."""
    result = subprocess.run([sys.executable, '-E', '-B', '-c', origin_guarded(code)],
                            cwd=SOURCE, env=clean_env(),
                            capture_output=True, text=True, timeout=600)
    if result.returncode != 0:
        raise AssertionError(result.stderr[-2000:])
    return json.loads(result.stdout.strip().splitlines()[-1])


def summary(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return data, data['machine_profile']


class Workspace(unittest.TestCase):
    """One temporary output folder per test class; runs are shared."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='fiveaxis-profile-'))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def verify(self, mode, csv_path, profile, *extra):
        result = subprocess.run([sys.executable, '-E', '-B', str(VERIFIER), mode, str(csv_path),
                                 profile, *map(str, extra)], capture_output=True, text=True,
                                env=clean_env(), timeout=900)
        report = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(report['error_count'], 0, report['errors'])
        self.assertEqual(result.returncode, 0)
        return report


# 1 ----------------------------------------------------------------------------
class LegacySphereCalibrationTests(Workspace):
    def test_legacy_sphere_rows_are_correct_and_unchanged(self):
        out = self.tmp / 'sphere'
        run(SPHERE, '--profile', LEGACY, '--points', 2000, '--out', out)
        self.assertEqual(sha256(out / 'sphere_calibration_points.csv'), PINS['sphere_2000'])
        data, profile = summary(out / 'sphere_calibration_summary.json')
        self.assertEqual(data['counts']['VALID'], 148)
        self.assertEqual((profile['machine_profile'], profile['actuator_limits_mm']),
                         (LEGACY, [-50.0, 300.0]))
        report = self.verify('sphere', out / 'sphere_calibration_points.csv', LEGACY)
        self.assertEqual(report['counts']['reached'], 148)
        self.assertEqual(report['offset_mm'], 0.0)


# 2 ----------------------------------------------------------------------------
class V12SphereCalibrationTests(Workspace):
    def test_v1_2_sphere_rows_are_correct(self):
        out = self.tmp / 'sphere'
        run(SPHERE, '--profile', V12, '--points', 2000, '--out', out)
        data, profile = summary(out / 'sphere_calibration_summary.json')
        self.assertEqual(profile['machine_profile'], V12)
        self.assertTrue(profile['profile_config_id'].startswith('mcfg-'))
        self.assertEqual(len(profile['config_sha256']), 64)
        self.assertEqual(profile['actuator_limits_mm'], [7.0, 300.0])
        self.assertEqual(profile['plate_top_above_joints_mm'], 20.0)
        report = self.verify('sphere', out / 'sphere_calibration_points.csv', V12)
        self.assertEqual(report['counts']['reached'], data['counts']['KINEMATIC_OK_TOTAL'])
        self.assertGreater(report['counts']['reached'], 0)
        self.assertEqual(report['counts']['tilt'], data['counts']['TILT_OUT_OF_LIMITS'])

    def test_virtual_z_shifts_are_marked_not_silent(self):
        out = self.tmp / 'sphere_vz'
        run(SPHERE, '--profile', V12, '--points', 600, '--virtual-z', '--out', out)
        rows = list(csv.DictReader((out / 'sphere_calibration_points.csv').open()))
        shifted = [r for r in rows if 'eltolva' in r['error']]
        self.assertTrue(shifted)
        for row in shifted:
            self.assertIn(row['status'], ('VALID_NOZZLE_Z_SHIFTED',
                                          'STL_TIP_INTERFERENCE_APPROX', 'COLLISION'))
        self.assertFalse([r for r in rows if r['status'] == 'VALID' and 'eltolva' in r['error']])
        report = self.verify('sphere', out / 'sphere_calibration_points.csv', V12)
        self.assertEqual(report['counts']['shifted'], len(shifted))

    def test_api_accepts_a_profile_object_and_a_machine_object(self):
        out = self.tmp / 'api'
        result = python_in_source(f'''
import json, sys
sys.path.append({str(ROOT)!r})
from core.machine import machine_profiles as mp
import sphere_fast_calibration as sfc
p = mp.load_active_profile({V12!r}); before = p.machine.bed.motors.tolist()
a = sfc.run_sphere_calibration({str(SPHERE_STL)!r}, profile=p, out={str(out / 'a')!r},
                               points=300, progress=0, verbose=False)
b = sfc.run_sphere_calibration({str(SPHERE_STL)!r}, machine=p.machine, profile={V12!r},
                               out={str(out / 'b')!r},
                               points=300, progress=0, verbose=False)
p.machine.bed.actuator_min = 10.0
c = sfc.run_sphere_calibration({str(SPHERE_STL)!r}, machine=p.machine, profile={V12!r},
                               out={str(out / 'c')!r},
                               points=300, progress=0, verbose=False)
print(json.dumps({{'a': a['machine_profile'], 'b': b['machine_profile'],
                  'c': c['machine_profile'], 'counts': [a['counts'], b['counts']],
                  'untouched': p.machine.bed.motors.tolist() == before}}))''')
        self.assertTrue(result['untouched'])
        self.assertEqual(result['counts'][0], result['counts'][1])
        self.assertEqual(sha256(out / 'a' / 'sphere_calibration_points.csv'),
                         sha256(out / 'b' / 'sphere_calibration_points.csv'))
        self.assertEqual(result['a']['profile_config_id'], result['b']['profile_config_id'])
        self.assertTrue(result['b']['matches_profile'])
        self.assertFalse(result['c']['matches_profile'])          # narrowed machine is flagged
        self.assertEqual(result['c']['actuator_limits_mm'], [10.0, 300.0])


# 3 ----------------------------------------------------------------------------
class LegacyHeadlessTests(Workspace):
    def test_legacy_headless_modes_are_correct_and_unchanged(self):
        run(HEADLESS, '--project', ROOT, '--profile', LEGACY, '--generate', 400,
            '--out', self.tmp / 'gen')
        csv_gen = self.tmp / 'gen' / 'fiveaxis_mesh_generated.csv'
        self.assertEqual(sha256(csv_gen), PINS['generate_400'])
        self.verify('generate', csv_gen, LEGACY)
        run(HEADLESS, '--project', ROOT, '--profile', LEGACY, LOG, '--out', self.tmp / 'rep')
        csv_rep = self.tmp / 'rep' / f'{LOG.stem}_headless.csv'
        self.assertEqual(sha256(csv_rep), PINS['replay_fixture'])
        self.verify('replay', csv_rep, LEGACY)
        run(HEADLESS, '--project', ROOT, '--profile', LEGACY, *CALIBRATION,
            '--out', self.tmp / 'cal')
        data, profile = summary(self.tmp / 'cal' / 'calibration_headless_summary.json')
        self.assertEqual(data['status_counts'], LEGACY_CALIBRATION_COUNTS)
        self.assertEqual(profile['machine_fingerprint'], LEGACY_MACHINE_FINGERPRINT)


# 4 ----------------------------------------------------------------------------
class V12HeadlessTests(Workspace):
    def test_v1_2_generated_and_replayed_rows_are_correct(self):
        run(HEADLESS, '--project', ROOT, '--profile', V12, '--generate', 400,
            '--out', self.tmp / 'gen')
        self.verify('generate', self.tmp / 'gen' / 'fiveaxis_mesh_generated.csv', V12)
        run(HEADLESS, '--project', ROOT, '--profile', V12, LOG, '--out', self.tmp / 'rep')
        self.verify('replay', self.tmp / 'rep' / f'{LOG.stem}_headless.csv', V12)

    def test_v1_2_calibration_matches_the_in_process_sweep(self):
        run(HEADLESS, '--project', ROOT, '--profile', V12, *CALIBRATION,
            '--out', self.tmp / 'cal')
        data, profile = summary(self.tmp / 'cal' / 'calibration_headless_summary.json')
        reference = python_in_source(f'''
import json
from core.machine import machine_profiles as mp
from core.machine.calibration import calibration_mesh, generate_calibration_path
from core.machine.calibration_sweep import run_calibration_sweep
path = generate_calibration_path(calibration_mesh(), layer_height=25.0, spacing_mm=25.0,
    min_tilt_deg=0.0, max_tilt_deg=20.0, tilt_step_deg=10.0, azimuth_step_deg=60.0)
r = run_calibration_sweep(path, mp.load_active_profile({V12!r}).fresh_machine())
print(json.dumps({{'counts': r['status_counts'], 'first': r.get('first_failure')}}))''')
        self.assertEqual(data['status_counts'], reference['counts'])
        self.assertEqual(data.get('first_failure'), reference['first'])
        self.assertEqual(profile['actuator_limits_mm'], [7.0, 300.0])


# 5 ----------------------------------------------------------------------------
class BrokenProfileTests(Workspace):
    def test_unknown_profile_by_argument_or_environment_never_falls_back(self):
        for script, extra in ((HEADLESS, ('--project', ROOT, *CALIBRATION)),
                              (SPHERE, ('--points', 10))):
            out = self.tmp / f'arg_{script.stem}'
            result = run(script, *extra, '--profile', 'nincs-ilyen', '--out', out, ok=False)
            self.assertIn('nincs-ilyen', result.stderr)
            self.assertFalse(out.exists() and any(out.iterdir()))
            out = self.tmp / f'env_{script.stem}'
            result = run(script, *extra, '--out', out, ok=False,
                         env=clean_env(FIVEAXIS_MACHINE_PROFILE='nincs-ilyen'))
            self.assertIn('nincs-ilyen', result.stderr)
            self.assertFalse(out.exists() and any(out.iterdir()))

    def test_invalid_profile_object_is_rejected_by_the_api(self):
        result = python_in_source(f'''
import json, sys
sys.path.append({str(ROOT)!r})
from core.machine import machine_profiles as mp
import sphere_fast_calibration as sfc
p = mp.load_active_profile({V12!r}); p.machine.bed.actuator_min = -13.0
try:
    sfc.run_sphere_calibration({str(SPHERE_STL)!r}, profile=p, out={str(self.tmp / 'bad')!r},
                               points=10, progress=0, verbose=False)
    print(json.dumps({{'raised': None}}))
except mp.ProfileError as exc:
    print(json.dumps({{'raised': str(exc)}}))''')
        self.assertIn('konfiguráció', result['raised'])
        self.assertFalse((self.tmp / 'bad').exists())


# 6 ----------------------------------------------------------------------------
class ActuatorLimitTests(Workspace):
    def test_narrowed_limits_are_enforced_on_every_row(self):
        run(HEADLESS, '--project', ROOT, '--profile', V12, '--z-min', 30, '--generate', 300,
            '--out', self.tmp / 'gen')
        report = self.verify('generate', self.tmp / 'gen' / 'fiveaxis_mesh_generated.csv',
                             V12, '--z-min', 30)
        self.assertGreater(report['counts']['reached'], 0)
        self.assertGreater(report['counts']['out_of_limits'], 0)
        run(SPHERE, '--profile', V12, '--points', 600, '--out', self.tmp / 'sph')
        rows = list(csv.DictReader((self.tmp / 'sph' / 'sphere_calibration_points.csv').open()))
        rejected = [r for r in rows if r['status'] == 'OUT_OF_LIMITS']
        self.assertTrue(rejected)
        for row in rejected:
            self.assertIn('7.0..300.0', row['error'])
            self.assertEqual(row['z1_mm'], '')                 # no pose recorded

    def test_widening_a_profile_limit_is_refused(self):
        for profile, value in ((V12, 0.0), (LEGACY, -60.0)):
            result = run(HEADLESS, '--project', ROOT, '--profile', profile, *CALIBRATION,
                         '--z-min', value, '--out', self.tmp / 'x', ok=False)
            self.assertIn('nem bővíthető', result.stderr)

    def test_verifier_detects_a_wrong_row(self):
        """Negative control: the correctness checker must reject a tampered CSV."""
        run(HEADLESS, '--project', ROOT, '--profile', V12, '--generate', 120,
            '--out', self.tmp / 'tamper')
        path = self.tmp / 'tamper' / 'fiveaxis_mesh_generated.csv'
        rows = list(csv.DictReader(path.open()))
        target = next(r for r in rows if r['status'] == 'VALID')
        target['z1_mm'] = '5.0'                                 # below +7
        with path.open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        result = subprocess.run([sys.executable, '-E', '-B', str(VERIFIER), 'generate', str(path),
                                 V12], capture_output=True, text=True, env=clean_env(),
                                timeout=900)
        self.assertNotEqual(result.returncode, 0)
        self.assertGreater(json.loads(result.stdout.splitlines()[-1])['error_count'], 0)


# 7 ----------------------------------------------------------------------------
class NormalOffsetTests(Workspace):
    def test_20_mm_offset_is_along_the_plate_normal(self):
        run(SPHERE, '--profile', V12, '--points', 2000, '--out', self.tmp / 'sph')
        sphere = self.verify('sphere', self.tmp / 'sph' / 'sphere_calibration_points.csv', V12)
        run(HEADLESS, '--project', ROOT, '--profile', V12, '--generate', 400,
            '--out', self.tmp / 'gen')
        generated = self.verify('generate', self.tmp / 'gen' / 'fiveaxis_mesh_generated.csv',
                                V12)
        # The verifier asserts 20 mm along the normal on every row; tilted rows
        # show that the world-Z gap differs from 20 mm (not a constant Z shift).
        for report in (sphere, generated):
            self.assertEqual(report['offset_mm'], 20.0)
            self.assertGreater(report['counts']['max_world_dz_deviation_mm'], 0.1)

    def test_offset_changes_the_actuator_values(self):
        result = python_in_source(f'''
import json
from core.machine import machine_profiles as mp
p = mp.load_active_profile({V12!r}); m = p.fresh_machine()
m.apply_local_target((0.0, 0.0, 0.5), (0.0, 0.0, 1.0))
print(json.dumps(m.bed.motors.tolist()))''')
        for value in result:                            # joints 20 mm below the plate top
            self.assertAlmostEqual(value, 20.5, places=9)


# 8 ----------------------------------------------------------------------------
class CollisionRejectionTests(Workspace):
    def test_colliding_poses_are_rejected_and_rechecked(self):
        run(HEADLESS, '--project', ROOT, '--profile', V12, '--generate', 600,
            '--out', self.tmp / 'gen')
        path = self.tmp / 'gen' / 'fiveaxis_mesh_generated.csv'
        report = self.verify('generate', path, V12)        # recheck agrees on every row
        rows = list(csv.DictReader(path.open()))
        collisions = [r for r in rows if r['status'] == 'COLLISION']
        self.assertTrue(collisions)
        self.assertEqual(report['counts']['collision'], len(collisions))
        for row in collisions:
            self.assertEqual((row['collision'], row['pose_collision']), ('True', 'True'))
            self.assertTrue(row['collision_kinds'])
        self.assertFalse([r for r in rows if r['status'] == 'VALID' and r['collision'] == 'True'])


# 9 ----------------------------------------------------------------------------
class FingerprintTests(Workspace):
    def test_gui_headless_and_sphere_share_one_configuration(self):
        gui = python_in_source(f'''
import copy, json
from core.machine import machine_profiles as mp
p = mp.load_active_profile({V12!r})
ids = [mp.profile_identity(p), mp.profile_identity(p, p.fresh_machine()),
       mp.profile_identity(p, copy.deepcopy(p.machine)),
       mp.profile_identity(mp.load_active_profile(mp.resolve_profile_name({V12!r})))]
print(json.dumps(ids))''')
        self.assertEqual(len({json.dumps(i, sort_keys=True) for i in gui}), 1)
        reference = gui[0]
        self.assertTrue(reference['matches_profile'])
        run(HEADLESS, '--project', ROOT, '--profile', V12, *CALIBRATION, '--out', self.tmp / 'c')
        run(SPHERE, '--profile', V12, '--points', 50, '--out', self.tmp / 's')
        run(HEADLESS, '--project', ROOT, *CALIBRATION, '--out', self.tmp / 'e',
            env=clean_env(FIVEAXIS_MACHINE_PROFILE=V12))
        for path in (self.tmp / 'c' / 'calibration_headless_summary.json',
                     self.tmp / 's' / 'sphere_calibration_summary.json',
                     self.tmp / 'e' / 'calibration_headless_summary.json'):
            _, profile = summary(path)
            for key in ('profile_config_id', 'config_sha256', 'machine_fingerprint',
                        'world_fingerprint', 'machine_profile'):
                self.assertEqual(profile[key], reference[key], (path, key))

    def test_scripts_use_the_shared_selection_rule(self):
        result = python_in_source(f'''
import json, os, sys
sys.path.append({str(ROOT)!r})
from core.machine import machine_profiles as mp
import fiveaxis_headless as fh
os.environ.pop(mp.PROFILE_ENV, None)
b = fh.ProfileBackend(fh.discover_project({str(ROOT)!r}))
os.environ[mp.PROFILE_ENV] = {LEGACY!r}
e = fh.ProfileBackend(fh.discover_project({str(ROOT)!r}))
a = fh.ProfileBackend(fh.discover_project({str(ROOT)!r}), {V12!r})
print(json.dumps([fh.PROFILE_ENV == mp.PROFILE_ENV, b.name, e.name, a.name]))''')
        self.assertEqual(result, [True, V12, LEGACY, V12])

    def test_legacy_identity_is_unchanged(self):
        run(HEADLESS, '--project', ROOT, '--profile', LEGACY, *CALIBRATION,
            '--out', self.tmp / 'l')
        _, profile = summary(self.tmp / 'l' / 'calibration_headless_summary.json')
        self.assertEqual((profile['machine_fingerprint'], profile['world_fingerprint']),
                         (LEGACY_MACHINE_FINGERPRINT, LEGACY_WORLD_FINGERPRINT))
        self.assertIsNone(profile['config_sha256'])


# 10 ---------------------------------------------------------------------------
class ReproducibilityTests(Workspace):
    def test_legacy_results_reproduce_commit_db0228f(self):
        run(SPHERE, '--profile', LEGACY, '--points', 300, '--out', self.tmp / 's300')
        self.assertEqual(sha256(self.tmp / 's300' / 'sphere_calibration_points.csv'),
                         PINS['sphere_300'])
        # Same run twice: deterministic.
        run(SPHERE, '--profile', LEGACY, '--points', 300, '--out', self.tmp / 's300b')
        self.assertEqual(sha256(self.tmp / 's300b' / 'sphere_calibration_points.csv'),
                         PINS['sphere_300'])

    def test_v1_2_results_are_deterministic(self):
        for name in ('a', 'b'):
            run(HEADLESS, '--project', ROOT, '--profile', V12, '--generate', 200,
                '--out', self.tmp / name)
        self.assertEqual(sha256(self.tmp / 'a' / 'fiveaxis_mesh_generated.csv'),
                         sha256(self.tmp / 'b' / 'fiveaxis_mesh_generated.csv'))


if __name__ == '__main__':
    unittest.main()
