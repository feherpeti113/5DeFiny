#!/usr/bin/env python3
"""CONFIG-SYNC-01 – Klipper CFG, machine profile and fourth machine view.

Commands
  import   read-only import of the uploaded printer.cfg (+ includes, SAVE_CONFIG) and
           comparison with config-v1.2 and legacy (separately) → KLIPPER_IMPORT.json,
           COMPARISON_config-v1.2.json, COMPARISON_legacy.json, CONFIG_SOURCES.json
  screens  offscreen main window: cfg loaded, poses, part/geometry identity → screenshots/,
           VIEW_CHECK.json
  realgui  real macOS GUI (cocoa, OpenGL viewer) in a subprocess → REAL_GUI_CHECK.json
  verify   protected files unchanged, live Klipper files unchanged, source changes →
           VERIFY.json, SOURCE_CHANGES.json, diffs/
  tests    the five test suites → TEST_RESULTS.json
  interpret  rev1 interpretation (2026-11-25 requirement clarification): the simplified
           Klipper cfg vs the primary FiveAxis profile → COMPARISON_REV1_*.json,
           INTERPRETATION_CHECK.json; the rev0 comparison files stay untouched
  report   CONFIG-SYNC-01_REPORT.md (rev0 copy: rev0_original/)
Read-only towards the printer: nothing is written to the Klipper folder, no G-code.
"""
import argparse
import difflib
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
OUT = ROOT / 'headless_results' / 'config_sync_01'
CFG = Path(os.environ.get('FIVEAXIS_KLIPPER_CFG',
                          Path.home() / 'Downloads' / 'config' / 'printer.cfg'))
PROFILE_SHA = '2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668'
MACHINE_FP = 'c69fab729cff2435e904'
BASE = OUT / 'baseline'
S = 'versions/v2.0.11/source/core'
CHANGED = {f'{S}/ui/viewport.py': BASE / 'core_ui_viewport.py',
           f'{S}/ui/viewport_gl.py': BASE / 'core_ui_viewport_gl.py',
           f'{S}/ui/render_geometry.py': BASE / 'core_ui_render_geometry.py',
           f'{S}/ui/main_window.py': BASE / 'core_ui_main_window.py'}
NEW = (f'{S}/machine/klipper_config.py', f'{S}/machine/klipper_profile_sync.py',
       f'{S}/machine/test_klipper_config.py', f'{S}/ui/test_machine_view_config_sync.py',
       'scripts/config_sync_01.py')
PROTECTED = {
    'gépprofil JSON (config-v1.2)': 'versions/v2.0.11/config/fiveaxis_machine_geometry_v1_2.json',
    'machine_profiles (legacy / v1.2 betöltés)': f'{S}/machine/machine_profiles.py',
    'machine_config': f'{S}/machine/machine_config.py',
    'kinematics (MachineSimulator, TriPointBed, BuildPlateTransform)':
        f'{S}/machine/kinematics.py',
    'radial_geometry': f'{S}/machine/radial_geometry.py',
    'machine_geometry (ütközési nyilvántartás)': f'{S}/machine/machine_geometry.py',
    'collision': f'{S}/machine/collision.py',
    'GEOM_BOUND_V2 (motion_bound)': f'{S}/machine/motion_bound.py',
    'motion_transition': f'{S}/machine/motion_transition.py',
    'klipper.py (scaffold export)': f'{S}/machine/klipper.py',
    'reference_plane_slicing': f'{S}/slicing/reference_plane_slicing.py',
    'reference_layer_sequence': f'{S}/slicing/reference_layer_sequence.py',
    'reference_plane_preview (VIS-03)': f'{S}/ui/reference_plane_preview.py',
    'quad_workspace': f'{S}/ui/quad_workspace.py',
    'root slicer (szeletelési algoritmus)': 'core/slicer.py',
}
if str(SOURCE) not in sys.path:
    sys.path.insert(0, str(SOURCE))


def utc():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _wj(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str))


def _load(name):
    p = OUT / name
    return json.loads(p.read_text()) if p.is_file() else None


def cfg_folder_state():
    return {p.name: sha256(p) for p in sorted(CFG.parent.iterdir()) if p.is_file()}


# ---------------------------------------------------------------------------

def cmd_import(_args):
    from core.machine import klipper_config as kc
    from core.machine import klipper_profile_sync as ks
    from core.machine import machine_profiles as mp
    before = cfg_folder_state()
    cfg = kc.load_klipper_config(CFG)
    _wj(OUT / 'KLIPPER_IMPORT.json', {'created_utc': utc(), 'source': str(CFG),
                                      **cfg.to_json()})
    out = {}
    for name in (mp.CONFIG_V1_2, mp.LEGACY):
        rep = ks.compare(cfg, mp.load_active_profile(name))
        target = OUT / f'COMPARISON_{name}.json'
        if target.exists():          # rev0 data is never overwritten (see `interpret`)
            print('megtartva (nem írom felül):', target.name)
        else:
            _wj(target, {'created_utc': utc(), **rep.to_json()})
        out[name] = rep
        print(name, rep.counts(), rep.motion_safety)
    after = cfg_folder_state()
    _wj(OUT / 'CONFIG_SOURCES.json', {
        'created_utc': utc(), 'folder': str(CFG.parent), 'sha256_before': before,
        'sha256_after': after, 'unchanged': before == after,
        'files': [{'path': f.path, 'status': f.status, 'sha256': f.sha256,
                   'included_from': f.included_from, 'line': f.line, 'pattern': f.pattern}
                  for f in cfg.files]})
    print('import', cfg.import_status, 'cfg folder unchanged', before == after)
    return 0


def cmd_interpret(_args):
    """rev1: interpret the comparison; prove the raw rev0 rows are reproduced unchanged."""
    from core.machine import klipper_config as kc
    from core.machine import klipper_profile_sync as ks
    from core.machine import machine_profiles as mp
    before = cfg_folder_state()
    cfg = kc.load_klipper_config(CFG)
    check = {'created_utc': utc(), 'revision': ks.INTERPRETATION_REVISION, 'profiles': {}}
    for name in (mp.CONFIG_V1_2, mp.LEGACY):
        rep = ks.compare(cfg, mp.load_active_profile(name))
        data = json.loads(json.dumps(rep.to_json(), default=str))
        orig = json.loads((OUT / f'COMPARISON_{name}.json').read_text())
        raw_rows = [{k: v for k, v in r.items() if k != 'interpretation'} for r in data['rows']]
        check['profiles'][name] = {
            'rev0_file': f'COMPARISON_{name}.json',
            'rev0_sha256': sha256(OUT / f'COMPARISON_{name}.json'),
            'raw_rows_identical_to_rev0': raw_rows == orig['rows'],
            'raw_counts_identical_to_rev0': data['counts'] == orig['counts'],
            'z_mapping_identical_to_rev0': data['z_mapping'] == orig['z_mapping'],
            'physical_execution_equals_rev0_motion_safety':
                data['motion_safety'] == orig['motion_safety'],
            **data['interpretation']}
        _wj(OUT / f'COMPARISON_REV1_{name}.json', {'created_utc': utc(), **data})
        print(name, rep.interpreted_counts(), rep.config_sync_status, rep.physical_execution)
    check['klipper_files_unchanged'] = before == cfg_folder_state() == \
        _load('CONFIG_SOURCES.json')['sha256_before']
    check['rev0_archive_intact'] = rev0_archive_intact()
    check['result'] = 'PASS' if all(
        all(v[k] for k in ('raw_rows_identical_to_rev0', 'raw_counts_identical_to_rev0',
                           'z_mapping_identical_to_rev0',
                           'physical_execution_equals_rev0_motion_safety'))
        for v in check['profiles'].values()) and check['klipper_files_unchanged'] and \
        check['rev0_archive_intact'] else 'FAIL'
    _wj(OUT / 'INTERPRETATION_CHECK.json', check)
    print('interpret', check['result'])
    return 0 if check['result'] == 'PASS' else 1


def rev0_archive_intact():
    arch = _load('REV0_ARCHIVE.json')
    if arch is None:
        return False
    d = OUT / arch['directory']
    return all((d / rel).is_file() and sha256(d / rel) == h for rel, h in arch['sha256'].items())


def _window(app):
    from core.machine import machine_profiles as mp
    from core.ui.main_window import MainWindow
    os.environ['FIVEAXIS_LEARNING_DB'] = str(Path(tempfile.mkdtemp()) / 'learning.sqlite')
    w = MainWindow(machine_profile=mp.CONFIG_V1_2)
    w.resize(1600, 1000)
    w.show()
    app.processEvents()
    return w


POSES = [('home', (20.0, 20.0, 20.0), (210.0, 210.0)),
         ('tilt_a', (30.0, 40.0, 50.0), (150.0, 250.0)),
         ('tilt_b', (60.0, 45.0, 30.0), (40.0, 380.0)),
         ('corner', (7.0, 9.0, 12.0), (410.0, 15.0))]


def view_identity(w):
    """Compare what the viewer holds with the simulator and the collision placement."""
    from core.ui import render_geometry as rg
    v, m = w.viewer, w.machine
    reg = w.collision_world.component_geometry
    parts = {}
    for cid, part in v.view_parts.items():
        placed, reason = reg.place(m, cid)
        parts[cid] = {'status': part.status, 'drawn': part.drawn,
                      'equal_to_collision': (placed is None and part.status == rg.UNKNOWN) or
                      (placed is not None and np.allclose(part.triangles, placed.triangles)),
                      'reason': reason}
    prim = v.kinematic_primitives
    state = m.bed.forward_kinematics()
    head = np.vstack([reg.place(m, c)[0].triangles for c in rg.HEAD_PARTS])
    checks = {
        'carriage_joints': bool(np.allclose(prim['carriage_joints'], m.bed.carriage_joints())),
        'plate_joints': bool(np.allclose(prim['plate_joints'], state.platform_joints_world)),
        'plate_corners': bool(np.allclose(prim['plate_corners'], m.bed.platform_corners())),
        'head_xy': bool(np.allclose(prim['head_xy'], [m.head.x, m.head.y])),
        'nozzle': bool(np.allclose(prim['nozzle'], m.nozzle_position())),
        'head_parts': bool(np.allclose(v.head_triangles, head)),
        'beam': bool(np.allclose(v.beam_triangles,
                                 reg.place(m, 'corexy_beam')[0].triangles)),
        'all_parts_equal_collision': all(p['equal_to_collision'] for p in parts.values())}
    return {'checks': checks, 'parts': parts, 'unknown': list(v.unknown_parts),
            'viewer_class': f'{type(v).__module__}.{type(v).__name__}'}


def cmd_screens(_args):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from core.machine import machine_profiles as mp
    shots = OUT / 'screenshots'
    shots.mkdir(parents=True, exist_ok=True)
    w = _window(app)
    tops0 = [t.objectName() or type(t).__name__ for t in app.topLevelWidgets() if t.isVisible()]
    ident0 = mp.profile_identity(w.machine_profile)
    rep = w.load_klipper_config(CFG)
    records = []
    for name, motors, head in POSES:
        w.machine.bed.set_actuators(list(motors))
        w.machine.set_head_xy(*head)
        w.render_scene()
        app.processEvents()
        rec = {'pose': name, 'motors': motors, 'head_xy': head, **view_identity(w)}
        records.append(rec)
        w.quad.maximize('machine')
        app.processEvents()
        w.render_scene()
        app.processEvents()
        w.viewer.grab().save(str(shots / f'machine_view_{name}.png'))
        w.quad.restore()
        app.processEvents()
    w.sidebar_toggle.click()
    app.processEvents()
    w.grab().save(str(shots / 'window_klipper_sidebar.png'))
    w.sidebar_toggle.click()
    w.grab().save(str(shots / 'window_quad.png'))
    w.set_machine_profile(mp.LEGACY)
    w.render_scene()
    app.processEvents()
    legacy = {'profile': w.klipper_sync.profile, 'counts': w.klipper_sync.counts(),
              'interpreted_counts': w.klipper_sync.interpreted_counts(),
              'config_sync_status': w.klipper_sync.config_sync_status,
              'view_parts': len(w.viewer.view_parts),
              'status_label': w.machine_model_status.text()}
    w.viewer.grab().save(str(shots / 'machine_view_legacy.png'))
    w.set_machine_profile(mp.CONFIG_V1_2)
    tops1 = [t.objectName() or type(t).__name__ for t in app.topLevelWidgets() if t.isVisible()]
    out = {'created_utc': utc(), 'qt_platform': os.environ.get('QT_QPA_PLATFORM'),
           'klipper_summary': w.klipper_summary.text(),
           'status_label': w.machine_model_status.text(),
           'status_tooltip': w.machine_model_status.toolTip(),
           'motion_safety': rep.motion_safety,
           'full_motion_safe_claim_allowed': rep.full_motion_safe_claim_allowed,
           'config_sync_status': rep.config_sync_status,
           'interpreted_counts': rep.interpreted_counts(),
           'virtual_motion_depends_on_klipper': rep.virtual_motion_depends_on_klipper,
           'poses': records, 'legacy': legacy,
           'profile_identity_unchanged': mp.profile_identity(w.machine_profile)['config_sha256']
           == ident0['config_sha256'],
           'visible_top_levels_before': tops0, 'visible_top_levels_after': tops1,
           'machine_view_in_quad': w.quad.panes['machine'].content is w.viewer}
    _wj(OUT / 'VIEW_CHECK.json', out)
    w.close()
    ok = all(all(r['checks'].values()) for r in records)
    print('poses', len(records), 'all identity checks', ok, 'tops', tops0, tops1)
    return 0 if ok else 1


REAL_SNIPPET = r'''
import json, os, sys, time, tempfile, traceback
sys.path.insert(0, {source!r}); sys.path.insert(0, {scripts!r})
out = {{'platform_env': os.environ.get('QT_QPA_PLATFORM')}}
try:
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    out['qt_platform'] = app.platformName()
    os.environ['FIVEAXIS_LEARNING_DB'] = os.path.join(tempfile.mkdtemp(), 'l.sqlite')
    import config_sync_01 as cs
    from core.machine import machine_profiles as mp
    from core.ui.main_window import MainWindow
    w = MainWindow(machine_profile=mp.CONFIG_V1_2)
    w.resize(1600, 1000); w.show(); w.raise_(); w.activateWindow()
    def settle(sec):
        end = time.time() + sec
        while time.time() < end:
            app.processEvents(); time.sleep(0.01)
    settle(1.0)
    rep = w.load_klipper_config({cfg!r})
    poses = []
    for name, motors, head in cs.POSES:
        w.machine.bed.set_actuators(list(motors)); w.machine.set_head_xy(*head)
        w.render_scene(); settle(0.4)
        poses.append({{'pose': name, **cs.view_identity(w)}})
    w.quad.maximize('machine'); w.render_scene(); settle(0.8)
    p = os.path.join({shots!r}, 'real_macos_machine_view.png'); w.grab().save(p)
    w.quad.restore(); settle(0.4)
    p2 = os.path.join({shots!r}, 'real_macos_window.png'); w.grab().save(p2)
    out.update({{'viewer_class': type(w.viewer).__module__ + '.' + type(w.viewer).__name__,
                'fallback_used': 'OpenGL fallback' in w.path_status.text(),
                'poses': poses, 'motion_safety': rep.motion_safety,
                'config_sync_status': rep.config_sync_status,
                'klipper_summary': w.klipper_summary.text(),
                'status_label': w.machine_model_status.text(),
                'quad_all_visible': w.quad.all_visible(),
                'visible_top_levels': [t.objectName() or type(t).__name__
                                       for t in app.topLevelWidgets() if t.isVisible()],
                'shots': [p, p2]}})
    w.close(); settle(0.2)
    out['ok'] = True
except Exception:
    out['ok'] = False
    out['error'] = traceback.format_exc()
print('REALGUI_JSON=' + json.dumps(out, ensure_ascii=False, default=str))
'''


def cmd_realgui(_args):
    shots = OUT / 'screenshots'
    shots.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != 'QT_QPA_PLATFORM'}
    code = REAL_SNIPPET.format(source=str(SOURCE), scripts=str(ROOT / 'scripts'),
                               cfg=str(CFG), shots=str(shots))
    t0 = time.time()
    proc = subprocess.run([sys.executable, '-c', code], cwd=str(SOURCE), env=env,
                          capture_output=True, text=True, timeout=300)
    line = [ln for ln in proc.stdout.splitlines() if ln.startswith('REALGUI_JSON=')]
    res = json.loads(line[-1][len('REALGUI_JSON='):]) if line else {'ok': False}
    res.update({'returncode': proc.returncode, 'seconds': round(time.time() - t0, 1),
                'stderr_tail': proc.stderr[-2000:], 'created_utc': utc()})
    if res.get('shots'):
        res['shots'] = [str(Path(p).relative_to(ROOT)) for p in res['shots']]
    res['all_identity_checks'] = bool(res.get('poses')) and all(
        all(p['checks'].values()) for p in res['poses'])
    _wj(OUT / 'REAL_GUI_CHECK.json', res)
    print(json.dumps({k: res.get(k) for k in ('ok', 'qt_platform', 'viewer_class',
                                              'fallback_used', 'all_identity_checks',
                                              'visible_top_levels', 'motion_safety',
                                              'config_sync_status', 'error')},
                     ensure_ascii=False, indent=1))
    return 0 if res.get('ok') and res['all_identity_checks'] else 1


def cmd_verify(_args):
    vis03 = json.loads((ROOT / 'headless_results' / 'task_02_07_06b_vis_03' /
                        'SOURCE_CHANGES.json').read_text())
    b0 = {f['path']: f['sha256'] for f in json.loads(
        (ROOT / 'headless_results' / 'task_02_07_06b_0' / 'SOURCE_HASHES.json').read_text())
        ['files']}
    # chronological: B.0 lock → VIS-01 → VIS-02 → VIS-03 (a later record wins)
    hr = ROOT / 'headless_results'
    vis01 = json.loads((hr / 'task_02_07_06b_vis_01' / 'SLICE_PREVIEW_SUMMARY.json').read_text())
    vis02 = json.loads((hr / 'task_02_07_06b_vis_02' / 'SOURCE_CHANGES.json').read_text())
    known = dict(b0)
    known.update(vis01['new_files'])
    known.update(vis01['changed_files'])
    known.update({k: v['after_sha256'] for k, v in vis02['changed_vs_vis01'].items()})
    known.update({k: v['sha256'] for k, v in vis02['new_files'].items()})
    known.update({k: v['now'] for k, v in vis03['unchanged_since_vis02'].items()})
    known.update({k: v['after_sha256'] for k, v in vis03['changed_vs_vis02'].items()})
    known.update({k: v['sha256'] for k, v in vis03['new_files'].items()})
    prot = {}
    for name, rel in PROTECTED.items():
        now = sha256(ROOT / rel)
        ref = PROFILE_SHA if rel.endswith('.json') else known.get(rel)
        if rel == 'core/slicer.py':
            ref = _load('BASELINE_SLICER.json')['sha256'] if _load('BASELINE_SLICER.json') \
                else None
        prot[name] = {'path': rel, 'reference': ref, 'now': now,
                      'pass': ref is not None and now == ref}
    from core.machine import boundary_search as bs
    from core.machine import machine_profiles as mp
    ident = bs.identity(mp.load_active_profile(mp.CONFIG_V1_2))
    ident_ok = ident['machine_fingerprint'] == MACHINE_FP and ident['config_sha256'] == PROFILE_SHA
    src = _load('CONFIG_SOURCES.json')
    live_ok = src is not None and cfg_folder_state() == src['sha256_before']
    diffs = OUT / 'diffs'
    diffs.mkdir(parents=True, exist_ok=True)
    changes = {}
    for rel, base in CHANGED.items():
        old, new = base.read_text().splitlines(True), (ROOT / rel).read_text().splitlines(True)
        diff = list(difflib.unified_diff(old, new, f'{Path(rel).name} (előtte)',
                                         f'{Path(rel).name} (CONFIG-SYNC-01)'))
        (diffs / f'{Path(rel).name}.diff').write_text(''.join(diff))
        changes[rel] = {'before_sha256': sha256(base), 'known_before': known.get(rel),
                        'after_sha256': sha256(ROOT / rel),
                        'added_lines': sum(1 for ln in diff if ln.startswith('+')
                                           and not ln.startswith('+++')),
                        'removed_lines': sum(1 for ln in diff if ln.startswith('-')
                                             and not ln.startswith('---'))}
    new = {rel: {'sha256': sha256(ROOT / rel),
                 'lines': len((ROOT / rel).read_text().splitlines())} for rel in NEW}
    spec = importlib.util.spec_from_file_location('ex', ROOT / 'scripts' /
                                                  'task_02_07_06a_1_export.py')
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    files = [str(p.relative_to(ROOT)) for p in sorted(
        [*ex.SOURCE.joinpath('core').rglob('*.py'), *ROOT.joinpath('scripts').glob('*.py'),
         *ROOT.joinpath('tests').glob('*.py')])]
    unexpected = sorted(f for f in files if f not in CHANGED and f not in NEW and
                        (f not in known or sha256(ROOT / f) != known[f]))
    _wj(OUT / 'SOURCE_CHANGES.json', {'created_utc': utc(), 'changed': changes, 'new_files': new,
                                      'unexpected_changes': unexpected})
    checks = {'protected_unchanged': all(v['pass'] for v in prot.values()),
              'machine_identity': ident_ok,
              'klipper_files_unchanged': live_ok,
              'baseline_copies_match_previous_state': all(
                  c['known_before'] in (None, c['before_sha256']) for c in changes.values()),
              'no_unexpected_source_change': not unexpected,
              'rev0_original_results_preserved': rev0_archive_intact() and all(
                  sha256(OUT / f'COMPARISON_{n}.json') == _load('REV0_ARCHIVE.json')['sha256']
                  [f'COMPARISON_{n}.json'] for n in ('config-v1.2', 'legacy'))}
    out = {'created_utc': utc(), 'checks': checks, 'protected': prot, 'identity': ident,
           'physical_qualification': 'NOT_QUALIFIED',
           'result': 'PASS' if all(checks.values()) else 'FAIL'}
    _wj(OUT / 'VERIFY.json', out)
    for k, v in checks.items():
        print('OK ' if v else 'BAD', k)
    for k, v in prot.items():
        if not v['pass']:
            print('  protected mismatch:', k, v['path'])
    if unexpected:
        print('unexpected:', unexpected)
    print(out['result'])
    return 0 if out['result'] == 'PASS' else 1


def cmd_tests(_args):
    spec = importlib.util.spec_from_file_location('ex', ROOT / 'scripts' /
                                                  'task_02_07_06a_1_export.py')
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    ex.TEST_DIR = OUT / f'tests_{utc()}'
    rc = ex.cmd_tests(None)
    res = json.loads((ex.TEST_DIR / 'test_exit_codes.json').read_text())
    _wj(OUT / 'TEST_RESULTS.json', {'directory': str(ex.TEST_DIR.relative_to(ROOT)), **res,
                                    'result': 'PASS' if rc == 0 else 'FAIL'})
    return rc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['import', 'interpret', 'screens', 'realgui', 'verify',
                                        'tests', 'report'])
    args = ap.parse_args(argv)
    if args.command == 'report':
        return cmd_report(args)
    return {'import': cmd_import, 'interpret': cmd_interpret, 'screens': cmd_screens,
            'realgui': cmd_realgui,
            'verify': cmd_verify, 'tests': cmd_tests}[args.command](args)


def _ran_ok(tr, suite, name):
    log = (ROOT / tr['directory'] / f'tests_{suite}.log').read_text(errors='replace')
    lines = log.splitlines()
    ran = any(ln.startswith(name + ' (') for ln in lines)
    failed = any(ln.startswith(('FAIL: ' + name + ' ', 'ERROR: ' + name + ' ')) for ln in lines)
    return ran and not failed and tr['suites'][suite]['exit_code'] == 0


CHECKS = [   # (title, [(suite, test)], data check key or None, blocked-when note)
    ('1. CFG értékek helyes beolvasása',
     [('machine', 'test_values'), ('machine', 'test_option_names_lowercase_and_equals_separator'),
      ('machine', 'test_save_config_overrides_body'), ('machine', 'test_uploaded_printer_cfg'),
      ('machine', 'test_typed_validation')]),
    ('2. Include-ok és hiányzó fájlok kezelése',
     [('machine', 'test_includes_found_missing_commented_and_merged'),
      ('machine', 'test_complete_when_all_includes_exist'),
      ('machine', 'test_circular_include_and_missing_main')]),
    ('3. Motorok Z1/Z2/Z3 megfeleltetése',
     [('machine', 'test_z_mapping_identity_for_matching_layout'),
      ('machine', 'test_swapped_channels_are_detected'),
      ('machine', 'test_z_channel_evidence_from_macros')]),
    ('4. Koordináta- és előjelkonvenciók',
     [('machine', 'test_sign_zero_and_range_conventions'),
      ('machine', 'test_frame_offset_vs_geometric_difference')]),
    ('5. Profilkülönbségek felismerése',
     [('machine', 'test_profile_differences_are_detected'),
      ('machine', 'test_motion_never_called_safe_on_difference'),
      ('machine', 'test_legacy_and_v12_compared_separately'),
      ('machine', 'test_intentional_differences_are_expected_not_sync_errors')]),
    ('6. Negyedik nézet és szimulátor azonos pozíciói',
     [('gui', 'test_view_uses_simulator_positions')]),
    ('7. Ütközési geometria és megjelenítés egyezősége',
     [('gui', 'test_drawn_parts_equal_collision_placement'),
      ('gui', 'test_missing_geometry_is_unknown')]),
    ('8. Korábbi GUI- és géptesztek regressziómentessége', [('suites', 'all')]),
]
BLOCKED = {   # software check passes, the physical question stays open
    '3. Motorok Z1/Z2/Z3 megfeleltetése':
        'csak a fizikai végrehajtáshoz: a bekötés (melyik motor melyik oszlopot emeli) a '
        'gépen, a TEST_Z0…TEST_Z2 makrókkal igazolható; a szinkront és a virtuális mozgást '
        'nem blokkolja',
    '4. Koordináta- és előjelkonvenciók':
        'csak a fizikai végrehajtáshoz: a Z-nullpont (position_endstop −4,640 és bltouch '
        'z_offset 1,530 együtt) és a dir_pin-irányok mérést igényelnek; a szinkront és a '
        'virtuális mozgást nem blokkolja',
}
REV1_CHECKS = [   # requirement clarification 2026-11-25 → evidence
    ('R1. A FiveAxis config-v1.2 a virtuális gépmodell és a kinematika elsődleges forrása',
     [('machine', 'test_profiles_and_scaffold_untouched'),
      ('gui', 'test_klipper_load_shows_comparison_without_new_window')]),
    ('R2. Klipper-geometria/-határ nem írja felül a profilt',
     [('machine', 'test_profiles_and_scaffold_untouched'),
      ('gui', 'test_virtual_motion_independent_of_klipper')]),
    ('R3. Szándékos kinematikai eltérés = EXPECTED_CONFIG_DIFFERENCE, nem szinkronhiba',
     [('machine', 'test_intentional_differences_are_expected_not_sync_errors'),
      ('machine', 'test_control_disagreement_is_a_sync_error'),
      ('machine', 'test_uploaded_printer_cfg'), ('gui', 'test_uploaded_config_in_gui')]),
    ('R4. Hiányzó definíciók és importhibák külön jelezve',
     [('machine', 'test_missing_definitions_and_import_issues_reported_separately'),
      ('machine', 'test_includes_found_missing_commented_and_merged')]),
    ('R5. A virtuális gépmozgatás nem függ a Klipperrel való egyezéstől',
     [('gui', 'test_virtual_motion_independent_of_klipper')]),
    ('R6. Fizikai G-code-végrehajtásra nem következik alkalmasság',
     [('machine', 'test_expected_difference_does_not_imply_physical_suitability'),
      ('machine', 'test_motion_never_called_safe_on_difference')]),
]


def cmd_report(_args):
    imp = _load('KLIPPER_IMPORT.json')
    v12, leg = _load('COMPARISON_REV1_config-v1.2.json'), _load('COMPARISON_REV1_legacy.json')
    ich = _load('INTERPRETATION_CHECK.json')
    i12, ileg = v12['interpretation'], leg['interpretation']
    view, real, ver, tr, src = (_load('VIEW_CHECK.json'), _load('REAL_GUI_CHECK.json'),
                                _load('VERIFY.json'), _load('TEST_RESULTS.json'),
                                _load('CONFIG_SOURCES.json'))
    rows = []
    for title, refs in CHECKS:
        if refs == [('suites', 'all')]:
            ok = tr is not None and tr['result'] == 'PASS'
        else:
            ok = tr is not None and all(_ran_ok(tr, s, n) for s, n in refs)
        if title.startswith('6') or title.startswith('7'):
            ok = ok and all(all(p['checks'].values()) for p in view['poses']) and \
                bool(real and real.get('all_identity_checks'))
        status = 'FAIL' if not ok else ('PASS · fizikai rész: BLOCKED' if title in BLOCKED
                                        else 'PASS')
        rows.append((title, refs, status))
    rev1_rows = []
    for title, refs in REV1_CHECKS:
        ok = tr is not None and all(_ran_ok(tr, s_, n) for s_, n in refs)
        if title.startswith('R3'):
            ok = ok and not i12['sync_errors'] and bool(i12['expected_differences'])
        if title.startswith('R6'):
            ok = ok and i12['physical_execution'] == 'NOT_ESTABLISHED'
        rev1_rows.append((title, refs, 'PASS' if ok else 'FAIL'))
    extra = {'verify': ver['result'] == 'PASS',
             'interpretation_check': bool(ich and ich['result'] == 'PASS'),
             'klipper_files_unchanged': bool(src and src['unchanged']) and
             ver['checks']['klipper_files_unchanged'],
             'real_gui': bool(real and real.get('ok') and not real.get('fallback_used') and
                              real.get('visible_top_levels') == ['MainWindow'])}
    impl = 'PASS' if all(not r[2].startswith('FAIL') for r in rows + rev1_rows) and \
        all(extra.values()) else 'FAIL'
    L = []
    a = L.append
    a('# CONFIG-SYNC-01 – Klipper CFG, gépprofil és negyedik virtuális gépnézet\n')
    ic = i12['counts']
    a(f'- **Megvalósítás: {impl}** · **Konfigurációszinkron: {i12["config_sync_status"]}** '
      f'(szinkronhiba: {ic["SYNC_ERROR"]}; egyetlen ok a hiányzó include) · **Virtuális '
      'mozgás:** csak a FiveAxis-profilból, a Klippertől független · **Fizikai végrehajtás: '
      f'{i12["physical_execution"]}** (fizikai mérések: BLOCKED)')
    a(f'- Értelmezés: **{ich["revision"]}** – a 2026-11-25-i követelmény-pontosítás szerint. Az '
      'eredeti (rev0) összehasonlítási adatok változatlanok: `COMPARISON_config-v1.2.json`, '
      '`COMPARISON_legacy.json`, az eredeti jelentés és ellenőrzések byte-azonos másolata '
      '`rev0_original/` (SHA-k: `REV0_ARCHIVE.json`).')
    a(f'- Készült: {utc()} · aktív profil: config-v1.2 (SHA `{PROFILE_SHA[:12]}…`, gép '
      f'`{MACHINE_FP}`) · fizikai minősítés: NOT_QUALIFIED')
    a(f'- Klipper-forrás: `{CFG}` – csak olvasva; a mappa fájljainak SHA-256-ja előtte és '
      f'utána azonos: **{src["unchanged"]}**')
    a('- Nem készült G-code, nem változott a gépprofil, a kinematika, az ütközési modell vagy '
      'a szeletelési algoritmus. Commit nem készült.\n')
    a('## 0. Követelmény-pontosítás (rev1) és értelmezés\n')
    a('A Klipper printer.cfg szándékosan leegyszerűsített gépkonfiguráció; nem kell sem '
      'kinematikailag, sem a mozgáshatárokban egyeznie a FiveAxis config-v1.2 profillal. Az '
      'import célja a vezérlési, motor-, pin-, extruder- és egyéb definíciók beolvasása. A '
      'FiveAxis config-v1.2 marad a virtuális gépmodell és az öttengelyes kinematika '
      'elsődleges forrása; a Klipper-geometria és -határok nem írják felül.\n')
    a('Minden összehasonlító sor megtartja az eredeti **státuszát** (MATCH / DIFFERENT / '
      'UNMAPPED / MISSING / REQUIRES_MEASUREMENT – nyers adat), és kap egy **értelmezést**:\n')
    a('| Értelmezés | Jelentés | Blokkolja a szinkront? | config-v1.2 | legacy |')
    a('|---|---|---|---|---|')
    meaning = {
        'MATCH': ('egyezik', 'nem'),
        'EXPECTED_CONFIG_DIFFERENCE': ('szándékos kinematikai / geometriai / mozgáshatár- / '
                                       'elnevezési eltérés a két rendszer között', 'nem'),
        'CONTROL_ONLY': ('a Klipperből beolvasott vezérlési definíció, profilbeli párja '
                         'nincs (külön típusos struktúrában tárolva)', 'nem'),
        'MISSING_DEFINITION': ('a Klipper-oldalon nincs ilyen definíció – külön jelezve',
                               'nem'),
        'IMPORT_ISSUE': ('hiányzó include / importprobléma – külön jelezve',
                         'hiányos szinkron (SYNC_INCOMPLETE)'),
        'PHYSICAL_VERIFICATION': ('csak a fizikai végrehajtáshoz számít (bekötés, irány, '
                                  'nullpont) – gépen mérendő', 'nem'),
        'SYNC_ERROR': ('valódi ellentmondás a beolvasott vezérlési adatokban (pl. '
                       'fúvókaátmérő, Z-hajtások egymás közt)', '**igen** (SYNC_ERROR)')}
    for k, (txt, blk) in meaning.items():
        a(f"| {k} | {txt} | {blk} | {i12['counts'][k]} | {ileg['counts'][k]} |")
    a('\nSzabály (`klipper_profile_sync.interpret_row`): import-sor → IMPORT_ISSUE; MATCH → '
      'MATCH; MISSING → CONTROL_ONLY (van Klipper-érték, nincs profilpár) vagy '
      'MISSING_DEFINITION (nincs Klipper-érték); Z-csatornasorrend, fizikai bekötés, dir_pin, '
      'Z-nullpont → PHYSICAL_VERIFICATION; kinematika, XY-határ, Z-pozíciók, Z-tartomány, '
      'dőlés, asztal, elnevezési/előjel-konvenció → EXPECTED_CONFIG_DIFFERENCE; minden más '
      'eltérés (vezérlési adat) → SYNC_ERROR.\n')
    a(f"- **Konfigurációszinkron (config-v1.2): {i12['config_sync_status']}** – szinkronhiba: "
      f"{', '.join(i12['sync_errors']) or 'nincs'}; az állapot csak a hiányzó include miatt "
      f"nem SYNC_OK. Legacy: {ileg['config_sync_status']} (külön számolva).")
    a(f"- **Várt konfigurációs eltérések (config-v1.2, {len(i12['expected_differences'])}):** "
      + ', '.join(f'`{k}`' for k in i12['expected_differences']) + '.')
    a(f"- **Hiányzó definíciók (külön):** "
      + ', '.join(f'`{k}`' for k in i12['missing_definitions'])
      + ' – a Klipper nem ír le ilyet; a profilérték marad érvényes.')
    a('- **Importhibák/-figyelmeztetések (külön):** '
      + '; '.join(f"{i['level']}: {i['message']}" for i in i12['import_issues']) + '.')
    a(f"- **Virtuális gépmozgás:** {i12['primary_source']}; "
      f"`virtual_motion_depends_on_klipper = {i12['virtual_motion_depends_on_klipper']}`. A "
      'tengelytábla, a szimuláció és az ütközésvizsgálat nem olvassa a Klipper-összevetést; '
      'teszt: egy minden ponton ellentmondó cfg betöltése után a mozgás, a tengelytartományok '
      'és a fúvókapozíció bitre ugyanaz (a fej a Klipper X-határán túl is mozgatható).')
    a(f"- **Fizikai végrehajtás: {i12['physical_execution']}.** A régi, konzervatív szabály "
      'változatlan (a nyers státuszon): minden nem MATCH biztonságkritikus sor – a várt '
      'eltérés is – nyitva tartja; a profil NOT_QUALIFIED. Ebből a szinkronból fizikai '
      'G-code-végrehajtásra alkalmasság nem következik.')
    keep = ('raw_rows_identical_to_rev0', 'raw_counts_identical_to_rev0',
            'z_mapping_identical_to_rev0')
    a('- Adatmegőrzés (`INTERPRETATION_CHECK.json`): a rev1 nyers sorai, darabszámai és '
      'Z-leképezése azonos a rev0-val – '
      + ', '.join(f'{n}: {all(v[k] for k in keep)}' for n, v in ich['profiles'].items())
      + f"; a rev0-archívum ép: {ich['rev0_archive_intact']}.\n")
    a('| Követelmény | Bizonyíték | Státusz |')
    a('|---|---|---|')
    for title, refs, status in rev1_rows:
        a(f"| {title} | {', '.join(f'`{n}`' for _, n in refs)} | **{status}** |")
    a('')
    a('## 1. Forrásfelmérés\n')
    a('| Elem | Hol | Megállapítás |')
    a('|---|---|---|')
    a('| Profilbetöltés | `machine_profiles.load_active_profile` | legacy = beépített '
      '`MachineSimulator()`, config-v1.2 = `fiveaxis_machine_geometry_v1_2.json`; a kettő '
      'külön kezelve, a GUI profilválasztóval vált |')
    a('| MachineSimulator / TriPointBed / BuildPlateTransform | `kinematics.py` | Z1–Z3 '
      'gömbcsukló-oszlopok (q lefelé pozitív), radiális teleszkópok az asztalközéppont felé, '
      'merev asztal 20 mm-rel a csuklók felett; minden alkatrész-transzformáció innen jön |')
    a('| Negyedik nézet | `viewport.py` (Matplotlib, offscreen) / `viewport_gl.py` (OpenGL, '
      'macOS) | korábban a nyilvántartásból csak a hidat rajzolta, a fej egy általános kúp volt |')
    a('| Ütközési geometria | `machine_geometry.MachineGeometryRegistry` | 6 APPROXIMATE '
      'alkatrész geometriával (fúvóka, fűtőblokk, fejburkolat, asztal, híd, váz), 7 MISSING '
      '(keretoszlopok, 3 Z-kocsi, 3 teleszkóp) |')
    a('| Klipper-exportváz | `klipper.py` | változatlan, review-required sablon; nem olvas cfg-t |')
    files = ', '.join(f"{Path(f['path']).name} ({f['status']})" for f in src['files'])
    a(f'| Feltöltött CFG | `{CFG.parent}` | {files}; mainsail/moonraker/crowsnest/sonar: nem '
      'gépkonfiguráció |\n')
    a('## 2. Csak olvasható Klipper-import\n')
    a('- Modul: `core/machine/klipper_config.py`. Klipper-szemantika: az include beillesztése '
      'a helyén (glob is), a későbbi opció felülír (fájllal és sorszámmal naplózva), behúzott '
      'folytatósor, csak szóköz utáni `#`/`;` megjegyzés, kisbetűs opciónevek, a SAVE_CONFIG '
      'blokk a végén felülír, ütközés esetén figyelmeztet.')
    a('- Típusos, fagyasztott adatstruktúra (`KlipperControlConfig`): `PrinterLimits`, '
      '`StepperConfig` (+ TMC), `ZTiltConfig`, `ExtruderConfig`, `ProbeConfig`. Hibás '
      'típusnál `Issue(ERROR)`, alapértelmezés csak ott, ahol a Klipper is ad '
      '(`full_steps_per_rotation`, „klipper_default” jelöléssel).')
    pr = imp['printer']
    a(f"- Beolvasva: kinematika `{pr['kinematics']}`, max_velocity {pr['max_velocity']:g}, "
      f"max_accel {pr['max_accel']:g}, max_z_velocity {pr['max_z_velocity']:g}, max_z_accel "
      f"{pr['max_z_accel']:g}, square_corner_velocity {pr['square_corner_velocity']:g}.")
    a('\n| Léptető | rotation_distance | microsteps | lépés/mm | min…max | endstop | dir inv. |')
    a('|---|---|---|---|---|---|---|')
    for st in imp['steppers']:
        a(f"| {st['name']} | {st['rotation_distance']:g} | {st['microsteps']} | "
          f"{imp['steps_per_mm'][st['name']]:g} | {st['position_min']}…{st['position_max']} | "
          f"{st['position_endstop']} ({st['position_endstop_origin']}) | "
          f"{imp['dir_inverted'][st['name']]} |")
    e = imp['extruder']
    a(f"\nExtruder: fúvóka {e['nozzle_diameter']} mm, filament {e['filament_diameter']} mm, "
      f"rotation_distance {e['stepper']['rotation_distance']}, áttétel "
      f"{e['stepper']['gear_ratio']}, microsteps {e['stepper']['microsteps']} → "
      f"{imp['steps_per_mm']['extruder']:.2f} lépés/mm (full_steps: "
      f"{e['stepper']['full_steps_source']}). z_tilt.z_positions: "
      f"{imp['z_tilt']['z_positions']}. SAVE_CONFIG: {imp['save_config']}.")
    a(f"\nImport-állapot: **{imp['import_status']}**. Megjegyzések:")
    for i in imp['issues']:
        a(f"- {i['level']}: {i['message']}")
    a(f"- Felülírások: {len(imp['overrides'])} (főleg a mainsail.cfg makrói a printer.cfg-ben, "
      'és a macros.cfg kétszer definiált M600-a) – lista: KLIPPER_IMPORT.json.\n')
    a('## 3. Paraméter-összehasonlítás\n')
    a('Az „Eredeti státusz” oszlop a rev0 nyers adata (változatlan), az „Értelmezés” a rev1 '
      'szerinti besorolás. ⚠ = biztonságkritikus a *fizikai* végrehajtáshoz. A megjegyzések '
      'a rev0 szövegei; ahol mérést említenek a Klipper–profil eltérésre, ott a rev1 szerint '
      'ez nem szinkronfeltétel (a profil az elsődleges).\n')
    for rep_, title in ((v12, 'config-v1.2 (aktív)'), (leg, 'legacy (külön)')):
        it = rep_['interpretation']
        a(f"### {title}: szinkron **{it['config_sync_status']}** · értelmezés: "
          + ', '.join(f'{k} {v}' for k, v in it['counts'].items() if v)
          + ' · eredeti státusz: ' + ', '.join(f'{k} {v}' for k, v in rep_['counts'].items())
          + f" · fizikai végrehajtás **{rep_['motion_safety']}**\n")
        a('| Értelmezés | Eredeti státusz | Paraméter | Klipper | Profil | Megjegyzés (rev0) |')
        a('|---|---|---|---|---|---|')
        for r in rep_['rows']:
            def short(v):
                t = json.dumps(v, ensure_ascii=False, default=str)
                return (t[:90] + '…') if len(t) > 90 else t
            a(f"| {r['interpretation']} | {r['status']}{' ⚠' if r['safety_relevant'] else ''} "
              f"| `{r['key']}` | {short(r['klipper'])} | {short(r['profile'])} | {r['note']} |")
        a('')
    zm = v12['z_mapping']
    a('### Z-csatornák, koordináták, előjel\n')
    a(f"- Sorrend (z_tilt sorrend + elrendezés): "
      + ', '.join(f"{s} → Z{j + 1}" for s, j in zip(zm['klipper_steppers'], zm['assignment']))
      + f" – egyértelmű: {zm['unique']}. Klipper-elnevezés (makrók): stepper_z = „Z0”, "
      'stepper_z1 = „Z1”, stepper_z2 = „Z2” – a profil 1-től számoz (csak név).')
    a(f"- Pozíciók: Klipper {zm['klipper_positions']} ↔ v1.2 {zm['profile_positions']}. "
      f"Merevtest-illesztés után is {zm['rigid_fit_rms_mm']:.2f} mm RMS (forgatás "
      f"{zm['rigid_fit_rotation_deg']:+.2f}°) – NEM koordináta-eltolás. Oldalhosszak: "
      f"Klipper {[round(x, 1) for x in zm['pair_distances_klipper_mm']]}, v1.2 "
      f"{[round(x, 1) for x in zm['pair_distances_profile_mm']]}.")
    lz = leg['z_mapping']
    a(f"- **Lelet:** a legacy profil Z-pontjai bitre a Klipper z_positions értékei "
      f"({lz['profile_positions']}); a v1.2 profil a 2026-11-23-i felhasználói adatból "
      '(0,0)/(400,0)/(200,360)-at használ. **rev1:** ez EXPECTED_CONFIG_DIFFERENCE – a '
      'leegyszerűsített Klipper-cfg-nek nem kell a v1.2 geometriáját tükröznie, a virtuális '
      'gép a v1.2 pontjait használja. (A valós gép csuklóhelyeinek mérése a profil fizikai '
      'minősítésének része, nem a szinkroné.)')
    a('- Előjel: Klipper +Z = az asztal távolodik; profil +q = csukló lefelé (világ +Z le) → '
      'azonos irány (fogalmi MATCH). A dir_pin-ek vegyesek (stepper_z és z2 invertált, z1 '
      'nem): bekötési kérdés, mérendő.')
    a('- Nullpont (HIPOTÉZIS): ha Klipper Z = 0 a vízszintes asztal tetején a fúvókacsúcsnál, '
      'akkor q = Z + 20 mm. Így a profil q ∈ [7, 300] ↔ Z ∈ [−13, 280], míg a Klipper '
      '[−100, 400]-at enged (rev1: várt eltérés; fizikai végrehajtás előtt a profilhatárt '
      'kell érvényesíteni). A SAVE_CONFIG position_endstop (−4,640) és a bltouch z_offset '
      '(1,530) együttes hatása csak a fizikai végrehajtáshoz mérendő.\n')
    a('## 4. Közös gépmodell\n')
    a('- Nincs új kinematika: a szimuláció kiindulópontja továbbra is az aktív profil '
      '(`machine_profiles`, változatlan SHA).')
    a('- A CFG-ből jövő vezérlési adatok külön, típusos struktúrában élnek '
      '(`KlipperControlConfig`). Az összevetés (`klipper_profile_sync.compare`) csak '
      'osztályoz, semmit nem ír vissza; a tesztek ellenőrzik, hogy a profil azonossága, a '
      'motorállás és a cfg-fájlok bájtjai változatlanok.')
    a('- rev1: `SyncReport.config_sync_status` (SYNC_OK / SYNC_INCOMPLETE / SYNC_ERROR / '
      'IMPORT_ERROR) csak az importhibákból és a SYNC_ERROR sorokból áll; a várt '
      'konfigurációs eltérések nem számítanak bele.')
    a('- `SyncReport.physical_execution` (régi neve `motion_safety`, változatlan szabály) = '
      'NOT_ESTABLISHED, ha bármely biztonságkritikus sor nyers státusza nem MATCH vagy az '
      'import hiányos; `full_motion_safe_claim_allowed` csak CONSISTENT + QUALIFIED profil '
      'mellett lehet igaz – jelenleg egyik sem teljesül.')
    a('- `virtual_motion_depends_on_klipper = False`: a GUI-mozgatás, a szimuláció és az '
      'ütközésvizsgálat nem olvassa a Klipper-összevetést.\n')
    a('## 5. Negyedik nézet\n')
    a('- Közös segédfüggvények (`render_geometry`): `machine_view_parts` (= `registry.place`, '
      'ugyanaz, amit az ütközésvizsgálat használ) és `machine_kinematic_primitives` (CoreXY '
      'munkatér és fej-XY, három Z-oszlop, kocsi- és asztalcsuklók, radiális teleszkópok, '
      'merev asztal). Mindkét megjelenítő (Matplotlib és OpenGL) ezekből rajzol.')
    a('- Rajzolva a profilból: fejburkolat + fűtőblokk + fúvóka (eddig általános kúp), '
      'CoreXY-híd, tárgyasztal-test, munkatér-körvonal; a vonalas kinematika változatlan.')
    unk = view['poses'][0]['unknown']
    a(f"- UNKNOWN (nincs geometria): {', '.join(unk)} – a nézetben felirat, a "
      'munkaterület-sávban összegzés, tooltipben teljes lista. A váz (machine_frame) '
      'APPROXIMATE, szándékosan nem rajzolt (a teljes nézetet eltakarná).')
    a(f"- Ellenőrzés 4 pózban (offscreen): minden azonosság igaz: "
      f"{all(all(p['checks'].values()) for p in view['poses'])}; valós macOS "
      f"(`{real.get('viewer_class')}`, fallback {real.get('fallback_used')}): "
      f"{real.get('all_identity_checks')}.")
    a('- OpenGL-kamera: a pyqtgraph látószöge vízszintes, ezért a széles, alacsony panelben '
      'a gép teteje és alja levágódott. Most a befoglaló gömb mindkét irányban belefér '
      '(`fit_camera_distance`), és átméretezéskor újra keretez, amíg a felhasználó nem '
      'mozgatja a kamerát.')
    a(f"- A nézet a négymezős GUI-ban marad (látható ablakok: {view['visible_top_levels_after']}"
      f"; valós GUI: {real.get('visible_top_levels')}).\n")
    a('Képernyőképek: `screenshots/machine_view_*.png`, `window_klipper_sidebar.png`, '
      '`window_quad.png`, `real_macos_*.png`.\n')
    a('## 6. Biztonság és kompatibilitás\n')
    for k, v in ver['checks'].items():
        a(f"- {k}: {'OK' if v else 'HIBA'}")
    a('- A Klipper élő konfigurációja nem módosult (csak olvasás; SHA-összevetés). '
      'Végrehajtható öttengelyes G-code nem készült.')
    a('- Legacy és v1.2: külön összevetés, külön JSON; profilváltáskor a GUI az új profilra '
      'számol újra, nem keveri a kettőt.\n')
    a('## 7. Tesztek és ellenőrzések\n')
    a('| Ellenőrzés | Bizonyíték | Státusz |')
    a('|---|---|---|')
    for title, refs, status in rows:
        ev = ', '.join('TEST_RESULTS.json' if s == 'suites' else f'`{n}`' for s, n in refs)
        if title.startswith(('6', '7')):
            ev += ', VIEW_CHECK.json, REAL_GUI_CHECK.json'
        note = f' – {BLOCKED[title]}' if title in BLOCKED and status.startswith('PASS') else ''
        a(f'| {title} | {ev} | **{status}**{note} |')
    if tr:
        a(f"\nTeljes futás `{tr['directory']}`, forrásfa a futás alatt változatlan: "
          f"{tr.get('source_unchanged_during_tests')}.\n")
        a('| Csomag | Kilépési kód | Futás |')
        a('|---|---|---|')
        for k, v in tr['suites'].items():
            a(f"| {k} | {v['exit_code']} | {v.get('ran', '')} |")
    a('\nÚj tesztek: `core/machine/test_klipper_config.py` (23, gépcsomag; ebből 5 rev1), '
      '`core/ui/test_machine_view_config_sync.py` (10, gui; ebből 1 rev1).\n')
    a('## 8. Nyitott tételek\n')
    a('**Szinkronhoz (külön jelezve, nem kinematikai):**\n')
    a('1. Hiányzó `timelapse.cfg` include – emiatt SYNC_INCOMPLETE (a Klipper nélküle nem '
      'indulna); helyettesítő adat nincs.\n')
    a('**Csak a fizikai végrehajtáshoz (BLOCKED; a szinkront és a virtuális mozgást nem '
      'blokkolja):**\n')
    a('1. Z-csatorna bekötés: TEST_Z0/1/2 egyenként, melyik oszlop mozdul (+1 mm), és '
      'merre (dir_pin vegyes).')
    a('2. Z-nullpont: G28 után a vízszintes asztal felső lapja és a fúvókacsúcs távolsága '
      '(position_endstop −4,640 vs. z_offset 1,530).')
    a('3. A FiveAxis-profil fizikai minősítése (csuklóhelyek, XY-vonatkoztatási pont, '
      'mechanikai ütközők) – ez a profil saját mérése, nem a Klipper-cfg-hez igazítás.')
    a('4. Hiányzó alkatrész-geometriák (3 Z-kocsi, 3 teleszkóp, keretoszlopok) – a nézetben '
      'UNKNOWN.\n')
    a(f"**Megvalósítás: {impl}.** Konfigurációszinkron: {i12['config_sync_status']} "
      f"(szinkronhiba {i12['counts']['SYNC_ERROR']}, várt eltérés "
      f"{i12['counts']['EXPECTED_CONFIG_DIFFERENCE']}); a virtuális mozgás a FiveAxis-"
      f"profilból fut, a Klippertől függetlenül; fizikai végrehajtás: "
      f"{i12['physical_execution']} – fizikai G-code-ra alkalmasság nem következik.")
    (OUT / 'CONFIG-SYNC-01_REPORT.md').write_text('\n'.join(L) + '\n')
    print(impl, [r[2] for r in rows], [r[2] for r in rev1_rows], extra)
    return 0 if impl == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
