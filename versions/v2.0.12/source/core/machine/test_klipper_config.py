"""CONFIG-SYNC-01: read-only Klipper import and comparison with the machine profiles.

Synthetic configurations are written to a temporary folder; the user's uploaded
``~/Downloads/config/printer.cfg`` is used only when present (and never modified).
"""
import hashlib
import os
from pathlib import Path
import tempfile
import textwrap
import unittest

import numpy as np

try:
    from . import klipper_config as kc
    from . import klipper_profile_sync as ks
    from . import machine_profiles as mp
except ImportError:  # unittest discovery from this directory
    import klipper_config as kc
    import klipper_profile_sync as ks
    import machine_profiles as mp

HERE = Path(__file__).resolve().parent
REAL_CFG = Path(os.environ.get('FIVEAXIS_KLIPPER_CFG',
                               Path.home() / 'Downloads' / 'config' / 'printer.cfg'))
SCAFFOLD_SHA = 'b646f290c9bea84ba73715007e0f0df8d5c2e9b3b58d0bce2b07ac6332525e14'
PROFILE_JSON_SHA = '2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668'

MAIN = """\
[mcu]
serial: /dev/null

[printer]
kinematics: corexy
max_velocity: 300   #comment
max_accel: 3000 ; other comment
max_z_velocity: 15
max_z_accel: 100
square_corner_velocity: 5.0

[include parts/*.cfg]
[include missing_timelapse.cfg]
#[include old_move.cfg]
[include macros.cfg]

[stepper_x]
step_pin: PC15
dir_pin: PC14
rotation_distance: 40
microsteps: 32
full_steps_per_rotation: 200
position_min: {xmin}
position_endstop: 0
position_max: {xmax}

[stepper_y]
step_pin: PA1
dir_pin: !PA0
rotation_distance: 40
microsteps: 16
position_min: {ymin}
position_max: {ymax}

[stepper_z]
step_pin: PA5
dir_pin: !PA4
rotation_distance: 8
microsteps: 128
full_steps_per_rotation: 200
endstop_pin: probe:z_virtual_endstop
position_min: -13
position_max: 280
#position_endstop: 0

[stepper_z1]
step_pin: PC5
dir_pin: PC4
rotation_distance: 8
microsteps: 128

[stepper_z2]
step_pin: PB10
dir_pin: !PB2
rotation_distance: 8
microsteps: 128

[tmc2209 stepper_z]
uart_pin: PA3
run_current: 0.5
interpolate: true

[bltouch]
sensor_pin: ^PB8
control_pin: PB9
x_offset: -6
y_offset: 0
#z_offset: 0.0

[safe_z_home]
home_xy_position: {home}

[z_tilt]
z_positions:
    {zp}
points:
    100,300
\t100,100
retries: 5

[virtual_sdcard]
path: ~/a

#*# <---------------------- SAVE_CONFIG ---------------------->
#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.
#*#
#*# [stepper_z]
#*# position_endstop = -4.640
#*#
#*# [bltouch]
#*# z_offset = 1.530
"""

PART = """\
[extruder]
step_pin: EBB:PD0
dir_pin: EBB:PD1
microsteps: 64
rotation_distance: 41.3
gear_ratio: 8:1
nozzle_diameter:0.400 #1.35
filament_diameter: 1.750
pid_Kp=11.406
max_temp: 320

[virtual_sdcard]
path: ~/from_part
"""

MACROS = """\
[gcode_macro TEST_Z0]
description: stepper_z azonosítása
gcode:
    FORCE_MOVE STEPPER=stepper_z DISTANCE=1 VELOCITY=2
    #G1 comment line
[gcode_macro TEST_Z1]
gcode:
    FORCE_MOVE STEPPER=stepper_z1 DISTANCE=1 VELOCITY=2
[gcode_macro TEST_Z2]
gcode:
    FORCE_MOVE STEPPER=stepper_z2 DISTANCE=1 VELOCITY=2
"""

V12_ZP = '0,0\n    400,0\n    200,360'


def write_cfg(folder, *, xmin=0, xmax=420, ymin=0, ymax=420, home='210,210', zp=V12_ZP,
              main_extra=''):
    folder = Path(folder)
    (folder / 'parts').mkdir(exist_ok=True)
    (folder / 'printer.cfg').write_text(MAIN.format(xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax,
                                                    home=home, zp=zp) + main_extra)
    (folder / 'parts' / 'ebb.cfg').write_text(PART)
    (folder / 'macros.cfg').write_text(MACROS)
    return folder / 'printer.cfg'


def tree_state(folder):
    return {p: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in sorted(Path(folder).rglob('*')) if p.is_file()}


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = write_cfg(self.tmp.name)
        self.cfg = kc.load_klipper_config(self.path)

    # 1 CFG values
    def test_values(self):
        c = self.cfg
        self.assertEqual(c.printer.kinematics, 'corexy')
        self.assertEqual((c.printer.max_velocity, c.printer.max_accel), (300.0, 3000.0))
        x, y, z = c.stepper('stepper_x'), c.stepper('stepper_y'), c.stepper('stepper_z')
        self.assertEqual((x.rotation_distance, x.microsteps, x.full_steps_per_rotation),
                         (40.0, 32, 200))
        self.assertEqual(x.steps_per_mm, 160.0)
        self.assertEqual(y.full_steps_source, 'klipper_default')
        self.assertEqual(y.steps_per_mm, 80.0)
        self.assertEqual((x.position_min, x.position_max), (0.0, 420.0))
        self.assertEqual(z.steps_per_mm, 3200.0)
        self.assertEqual([c.stepper(n).dir_inverted for n in c.z_steppers], [True, False, True])
        self.assertEqual(z.driver.kind, 'tmc2209')
        self.assertTrue(z.driver.interpolate)
        self.assertEqual(c.z_tilt.z_positions, ((0, 0), (400, 0), (200, 360)))
        self.assertEqual(c.z_tilt.points, ((100, 300), (100, 100)))       # tab continuation
        self.assertEqual(c.safe_z_home_xy, (210.0, 210.0))
        e = c.extruder
        self.assertEqual((e.nozzle_diameter, e.filament_diameter), (0.4, 1.75))
        self.assertEqual(e.stepper.gear_ratio, ((8.0, 1.0),))
        self.assertAlmostEqual(e.stepper.steps_per_mm, 200 * 64 * 8 / 41.3)

    def test_option_names_lowercase_and_equals_separator(self):
        raw = kc.read_raw_config(self.path)
        self.assertEqual(raw.get('extruder', 'pid_kp').value, '11.406')
        self.assertIsNone(raw.get('extruder', 'pid_Kp'))

    def test_save_config_overrides_body(self):
        z = self.cfg.stepper('stepper_z')
        self.assertEqual(z.position_endstop, -4.64)
        self.assertEqual(z.position_endstop_origin, kc.ORIGIN_SAVE)
        self.assertEqual(self.cfg.probe.z_offset, 1.53)
        self.assertEqual(self.cfg.save_config['bltouch'], {'z_offset': '1.530'})
        self.assertFalse(self.cfg.save_config_conflicts)
        self.assertTrue(any('z_virtual_endstop' in i.message for i in self.cfg.issues))
        # an autosave option also set in the body is reported as a conflict
        p = write_cfg(self.tmp.name, main_extra='')
        text = p.read_text().replace('#position_endstop: 0', 'position_endstop: 0')
        p.write_text(text)
        cfg = kc.load_klipper_config(p)
        self.assertIn(('stepper_z', 'position_endstop'), cfg.save_config_conflicts)

    # 2 includes
    def test_includes_found_missing_commented_and_merged(self):
        files = {Path(f.path).name: f for f in self.cfg.files}
        self.assertEqual(files['printer.cfg'].status, kc.FOUND)
        self.assertEqual(files['ebb.cfg'].status, kc.FOUND)              # glob include
        self.assertEqual(files['macros.cfg'].status, kc.FOUND)
        self.assertEqual(files['missing_timelapse.cfg'].status, kc.MISSING)
        self.assertEqual(files['old_move.cfg'].status, kc.COMMENTED)
        self.assertEqual(self.cfg.import_status, 'INCOMPLETE')
        self.assertTrue(any('missing_timelapse.cfg' in i.message for i in self.cfg.issues))
        # no invented data: nothing comes from the missing include
        raw = kc.read_raw_config(self.path)
        self.assertNotIn('timelapse', raw.sections)
        # later section wins, the override is recorded with its origin
        self.assertEqual(raw.get('virtual_sdcard', 'path').value, '~/a')
        ov = [o for o in raw.overrides if o.section == 'virtual_sdcard']
        self.assertEqual(Path(ov[0].old.file).name, 'ebb.cfg')
        self.assertEqual(Path(ov[0].new.file).name, 'printer.cfg')

    def test_complete_when_all_includes_exist(self):
        (Path(self.tmp.name) / 'missing_timelapse.cfg').write_text('[respond]\n')
        cfg = kc.load_klipper_config(self.path)
        self.assertEqual(cfg.import_status, 'COMPLETE')

    def test_circular_include_and_missing_main(self):
        d = Path(self.tmp.name) / 'loop'
        d.mkdir()
        (d / 'a.cfg').write_text('[include b.cfg]\n[printer]\nkinematics: corexy\n')
        (d / 'b.cfg').write_text('[include a.cfg]\n')
        raw = kc.read_raw_config(d / 'a.cfg')
        self.assertTrue(any('körkörös' in w for w in raw.warnings))
        with self.assertRaises(kc.KlipperConfigError):
            kc.load_klipper_config(d / 'nope.cfg')

    def test_typed_validation(self):
        d = Path(self.tmp.name) / 'bad'
        d.mkdir()
        (d / 'printer.cfg').write_text(
            '[printer]\nkinematics: corexy\nmax_velocity: fast\n'
            '[stepper_x]\nrotation_distance: 40\nmicrosteps: 16\nposition_min: 10\n'
            'position_max: 5\n')
        cfg = kc.load_klipper_config(d / 'printer.cfg')
        self.assertEqual(cfg.import_status, 'ERROR')
        msgs = ' '.join(i.message for i in cfg.issues)
        self.assertIn('nem szám', msgs)
        self.assertIn('position_min ≥ position_max', msgs)
        with self.assertRaises(Exception):
            cfg.printer.max_velocity = 1                     # frozen
        with self.assertRaises(TypeError):
            kc.PrinterLimits('corexy', '300', None, None, None, None)

    def test_reading_never_writes(self):
        before = tree_state(self.tmp.name)
        cfg = kc.load_klipper_config(self.path)
        ks.compare(cfg, mp.load_active_profile(mp.CONFIG_V1_2))
        self.assertEqual(tree_state(self.tmp.name), before)

    # 3 motor channels
    def test_z_channel_evidence_from_macros(self):
        ev = self.cfg.z_channel_evidence
        self.assertEqual(sorted(ev), ['stepper_z', 'stepper_z1', 'stepper_z2'])
        self.assertIn('TEST_Z0 (stepper_z azonosítása)', ev['stepper_z'])


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.v12 = mp.load_active_profile(mp.CONFIG_V1_2)

    def compare(self, profile=None, **kw):
        sub = Path(tempfile.mkdtemp(dir=self.tmp.name))
        cfg = kc.load_klipper_config(write_cfg(sub, **kw))
        return ks.compare(cfg, profile or self.v12)

    def test_z_mapping_identity_for_matching_layout(self):
        r = self.compare()
        zm = r.z_mapping
        self.assertEqual(zm.assignment, [0, 1, 2])
        self.assertTrue(zm.order_matches and zm.unique)
        self.assertEqual(r.row('z_channels.order').status, ks.MATCH)
        for s in ('stepper_z', 'stepper_z1', 'stepper_z2'):
            self.assertEqual(r.row(f'z_tilt.z_positions[{s}]').status, ks.MATCH)
        self.assertEqual(r.row('z_channels.physical_wiring').status, ks.REQUIRES_MEASUREMENT)
        self.assertEqual(r.row('z_channels.naming').status, ks.DIFFERENT)   # Z0.. vs Z1..

    def test_swapped_channels_are_detected(self):
        r = self.compare(zp='400,0\n    0,0\n    200,360')
        self.assertEqual(r.z_mapping.assignment, [1, 0, 2])
        self.assertEqual(r.row('z_channels.order').status, ks.DIFFERENT)
        self.assertIn('stepper_z → Z2', r.row('z_channels.order').note)

    def test_frame_offset_vs_geometric_difference(self):
        shifted = self.compare(zp='10,20\n    410,20\n    210,380')       # pure translation
        self.assertEqual(shifted.row('z_tilt.z_positions[stepper_z]').status, ks.DIFFERENT)
        self.assertEqual(shifted.row('z_positions.frame_offset').status, ks.MATCH)
        self.assertLess(shifted.z_mapping.rigid_fit_rms_mm, 1e-9)
        real = self.compare(zp='-8,80\n    416,80\n    200,420')
        self.assertEqual(real.row('z_positions.frame_offset').status, ks.REQUIRES_MEASUREMENT)
        self.assertGreater(real.z_mapping.rigid_fit_rms_mm, 10.0)

    # 4 conventions
    def test_sign_zero_and_range_conventions(self):
        r = self.compare()
        self.assertEqual(r.row('z.sign').status, ks.MATCH)
        zero = r.row('z.zero_point')
        self.assertEqual(zero.status, ks.REQUIRES_MEASUREMENT)
        self.assertEqual(zero.profile['hypothesis'], 'q = Z + 20 − 0')
        rng = r.row('stepper_z.position_min/max')
        self.assertEqual(rng.profile, (-13.0, 280.0))              # q 7…300 ↔ Z −13…280
        self.assertEqual(rng.status, ks.MATCH)
        self.assertEqual(r.row('z_steppers.dir_pin').status, ks.REQUIRES_MEASUREMENT)
        self.assertIn('vegyes', r.row('z_steppers.dir_pin').note)
        self.assertEqual(r.row('z_positions.reference_point').status, ks.REQUIRES_MEASUREMENT)

    # 5 profile differences
    def test_profile_differences_are_detected(self):
        same = self.compare()
        self.assertEqual(same.row('stepper_x.position_min/max').status, ks.MATCH)
        self.assertEqual(same.row('safe_z_home.home_xy_position').status, ks.MATCH)
        diff = self.compare(xmin=-10, xmax=396, ymin=-10, ymax=355, home='200,200')
        self.assertEqual(diff.row('stepper_x.position_min/max').status, ks.DIFFERENT)
        self.assertEqual(diff.row('stepper_y.position_min/max').status, ks.DIFFERENT)
        self.assertEqual(diff.row('safe_z_home.home_xy_position').status, ks.DIFFERENT)
        self.assertEqual(diff.row('extruder.nozzle_diameter').status, ks.MATCH)
        self.assertEqual(diff.row('printer.max_velocity').status, ks.MISSING)
        self.assertEqual(diff.row('bed.max_tilt_deg').status, ks.MISSING)
        for r in diff.rows:
            self.assertIn(r.status, ks.STATUSES)

    def test_motion_never_called_safe_on_difference(self):
        diff = self.compare(xmax=396)
        self.assertEqual(diff.motion_safety, ks.NOT_ESTABLISHED)
        self.assertFalse(diff.full_motion_safe_claim_allowed)
        self.assertIn('stepper_x.position_min/max', [r.key for r in diff.safety_blockers()])
        # even a fully matching configuration cannot certify the motion: the profile is
        # NOT_QUALIFIED and the wiring / zero point still need measurements
        same = self.compare()
        self.assertFalse(same.full_motion_safe_claim_allowed)
        self.assertEqual(same.profile_qualification, mp.NOT_QUALIFIED)

    def test_legacy_and_v12_compared_separately(self):
        legacy = mp.load_active_profile(mp.LEGACY)
        zp = '-8,80\n    416,80\n    200,420'
        lr = self.compare(legacy, zp=zp)
        vr = self.compare(zp=zp)
        self.assertEqual((lr.profile, vr.profile), (mp.LEGACY, mp.CONFIG_V1_2))
        self.assertEqual(lr.row('z_tilt.z_positions[stepper_z]').status, ks.MATCH)
        self.assertEqual(vr.row('z_tilt.z_positions[stepper_z]').status, ks.DIFFERENT)

    # rev1 interpretation: the Klipper cfg is intentionally simplified, the profile is primary
    def test_intentional_differences_are_expected_not_sync_errors(self):
        diff = self.compare(xmin=-10, xmax=396, ymin=-10, ymax=355, home='200,200',
                            zp='-8,80\n    416,80\n    200,420')
        for key in ('stepper_x.position_min/max', 'stepper_y.position_min/max',
                    'safe_z_home.home_xy_position', 'z_tilt.z_positions[stepper_z]',
                    'z_positions.frame_offset', 'z_channels.naming'):
            row = diff.row(key)
            self.assertIn(row.status, (ks.DIFFERENT, ks.REQUIRES_MEASUREMENT), key)  # raw kept
            self.assertEqual(row.interpretation, ks.EXPECTED_CONFIG_DIFFERENCE, key)
        self.assertEqual(diff.sync_errors(), [])
        self.assertNotEqual(diff.config_sync_status, ks.SYNC_FAILED)
        # the only reason it is not SYNC_OK: the missing include, reported separately
        self.assertEqual(diff.config_sync_status, ks.SYNC_INCOMPLETE)
        self.assertEqual(diff.row('import.includes').interpretation, ks.IMPORT_ISSUE)
        (Path(diff.klipper_root).parent / 'missing_timelapse.cfg').write_text('[respond]\n')
        full = ks.compare(kc.load_klipper_config(diff.klipper_root), self.v12)
        self.assertEqual(full.config_sync_status, ks.SYNC_OK)
        self.assertGreater(len(full.expected_differences()), 5)
        for r in diff.rows:
            self.assertIn(r.interpretation, ks.INTERPRETATIONS)

    def test_control_disagreement_is_a_sync_error(self):
        sub = Path(tempfile.mkdtemp(dir=self.tmp.name))
        path = write_cfg(sub)
        part = sub / 'parts' / 'ebb.cfg'
        part.write_text(part.read_text().replace('nozzle_diameter:0.400', 'nozzle_diameter:0.6'))
        main = path.read_text().replace('[stepper_z2]\nstep_pin: PB10\ndir_pin: !PB2\n'
                                        'rotation_distance: 8',
                                        '[stepper_z2]\nstep_pin: PB10\ndir_pin: !PB2\n'
                                        'rotation_distance: 4')
        path.write_text(main)
        r = ks.compare(kc.load_klipper_config(path), self.v12)
        self.assertEqual(r.row('extruder.nozzle_diameter').interpretation, ks.SYNC_ERROR)
        self.assertEqual(r.row('z_steppers.rotation_distance/microsteps').interpretation,
                         ks.SYNC_ERROR)
        self.assertEqual(r.config_sync_status, ks.SYNC_FAILED)

    def test_missing_definitions_and_import_issues_reported_separately(self):
        r = self.compare()
        missing = [x.key for x in r.missing_definitions()]
        self.assertIn('bed.max_tilt_deg', missing)
        self.assertIn('bed.size_mm', missing)
        self.assertEqual(r.row('printer.max_velocity').interpretation, ks.CONTROL_ONLY)
        self.assertTrue(any('missing_timelapse.cfg' in i['message'] for i in r.import_issues))
        j = r.to_json()['interpretation']
        self.assertEqual(j['missing_definitions'], missing)
        self.assertEqual(j['config_sync_status'], ks.SYNC_INCOMPLETE)
        self.assertFalse(j['virtual_motion_depends_on_klipper'])
        bad = Path(tempfile.mkdtemp(dir=self.tmp.name)) / 'printer.cfg'
        bad.write_text('[printer]\nkinematics: corexy\nmax_velocity: fast\n')
        rb = ks.compare(kc.load_klipper_config(bad), self.v12)
        self.assertEqual(rb.config_sync_status, ks.SYNC_IMPORT_ERROR)

    def test_raw_comparison_data_preserved(self):
        r = self.compare(xmax=396)
        self.assertEqual(sum(r.counts().values()), len(r.rows))
        self.assertEqual(sum(r.interpreted_counts().values()), len(r.rows))
        rows = r.to_json()['rows']
        self.assertEqual([x['status'] for x in rows], [x.status for x in r.rows])
        self.assertEqual(r.row('stepper_x.position_min/max').status, ks.DIFFERENT)

    def test_expected_difference_does_not_imply_physical_suitability(self):
        diff = self.compare(xmax=396)
        self.assertEqual(diff.row('stepper_x.position_min/max').interpretation,
                         ks.EXPECTED_CONFIG_DIFFERENCE)
        self.assertEqual(diff.physical_execution, ks.NOT_ESTABLISHED)
        self.assertEqual(diff.motion_safety, diff.physical_execution)
        self.assertFalse(diff.full_motion_safe_claim_allowed)
        self.assertIn('z.zero_point', [x.key for x in diff.physical_verifications()])

    def test_profiles_and_scaffold_untouched(self):
        before = mp.profile_identity(self.v12)
        motors = self.v12.machine.bed.motors.copy()
        self.compare(xmax=396)
        self.assertEqual(mp.profile_identity(self.v12), before)
        np.testing.assert_array_equal(self.v12.machine.bed.motors, motors)
        self.assertEqual(before['config_sha256'], PROFILE_JSON_SHA)
        self.assertEqual(hashlib.sha256((HERE / 'klipper.py').read_bytes()).hexdigest(),
                         SCAFFOLD_SHA)


@unittest.skipUnless(REAL_CFG.is_file(), 'a feltöltött printer.cfg nincs meg')
class UploadedConfigTest(unittest.TestCase):
    def test_uploaded_printer_cfg(self):
        before = tree_state(REAL_CFG.parent)
        cfg = kc.load_klipper_config(REAL_CFG)
        self.assertEqual(cfg.printer.kinematics, 'corexy')
        self.assertEqual((cfg.printer.max_velocity, cfg.printer.max_accel), (4000.0, 25000.0))
        self.assertEqual(cfg.z_steppers, ('stepper_z', 'stepper_z1', 'stepper_z2'))
        self.assertEqual(cfg.z_tilt.z_positions, ((-8, 80), (416, 80), (200, 420)))
        self.assertEqual(cfg.stepper('stepper_x').position_max, 396.0)
        self.assertEqual(cfg.stepper('stepper_y').position_max, 355.0)
        self.assertEqual(cfg.stepper('stepper_z').position_endstop, -4.64)
        self.assertEqual(cfg.probe.z_offset, 1.53)
        self.assertEqual(cfg.extruder.nozzle_diameter, 0.4)
        missing = [Path(f.path).name for f in cfg.files if f.status == kc.MISSING]
        self.assertEqual(missing, ['timelapse.cfg'])
        r = ks.compare(cfg, mp.load_active_profile(mp.CONFIG_V1_2))
        self.assertEqual(r.motion_safety, ks.NOT_ESTABLISHED)
        # rev1: the simplified cfg only differs intentionally; the missing include stays
        self.assertEqual(r.sync_errors(), [])
        self.assertEqual(r.config_sync_status, ks.SYNC_INCOMPLETE)
        self.assertEqual(r.row('z_tilt.z_positions[stepper_z]').interpretation,
                         ks.EXPECTED_CONFIG_DIFFERENCE)
        self.assertEqual(tree_state(REAL_CFG.parent), before)


if __name__ == '__main__':
    unittest.main()
