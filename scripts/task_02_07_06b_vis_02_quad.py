#!/usr/bin/env python3
"""TASK-02.7.6B.VIS-02 – single window quad view: screenshots, checks, report.

Commands
  screens   offscreen Qt: the main window (config-v1.2) with the 2 × 2 workspace in the
            required states (0°/30 mm, 15°/50 mm, 30°/70 mm, other azimuths, empty
            slice, maximise → restore) on modellsphere.stl, a cube and a multi-contour
            model; per state: window PNG, fixed-camera PNGs of the three slice views,
            slice JSON (+ contour CSV in examples/); GUI_STATE.json
  realgui   the real macOS GUI (no offscreen platform, OpenGL machine view) in a
            separate process: open, load, set states, grab, close → REAL_GUI_CHECK.json
  verify    protected algorithms / data unchanged, source changes vs VIS-01 →
            VERIFY.json, SOURCE_CHANGES.json, diffs/
  tests     the five test suites (scripts/run_tests.py) → TEST_RESULTS.json
  report    VIS_02_REPORT.md
GUI integration only: no machine motion, no profile change, no new algorithm.
"""
import argparse
import csv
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
OUT = ROOT / 'headless_results' / 'task_02_07_06b_vis_02'
PROFILE_JSON = ROOT / 'versions' / 'v2.0.11' / 'config' / 'fiveaxis_machine_geometry_v1_2.json'
PROFILE_SHA = '2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668'
MACHINE_FP = 'c69fab729cff2435e904'
B0_HASHES = ROOT / 'headless_results' / 'task_02_07_06b_0' / 'SOURCE_HASHES.json'
B0_RESULTS = ROOT / 'headless_results' / 'task_02_07_06b_0' / 'RESULTS_VERIFICATION.json'
VIS01_SUMMARY = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'SLICE_PREVIEW_SUMMARY.json'
BASELINE = OUT / 'baseline_vis01'
UI = 'versions/v2.0.11/source/core/ui'
CHANGED = {f'{UI}/main_window.py': BASELINE / 'main_window.py',
           f'{UI}/reference_plane_preview.py': BASELINE / 'reference_plane_preview.py',
           f'{UI}/test_main_window_reference_plane_preview.py':
               BASELINE / 'test_main_window_reference_plane_preview.py'}
NEW = (f'{UI}/quad_workspace.py', 'scripts/task_02_07_06b_vis_02_quad.py')
PROTECTED = {   # must be bit-identical to the B.0 lock (or VIS-01 record for rps)
    'machine profile JSON': 'versions/v2.0.11/config/fiveaxis_machine_geometry_v1_2.json',
    'kinematics': 'versions/v2.0.11/source/core/machine/kinematics.py',
    'radial_geometry': 'versions/v2.0.11/source/core/machine/radial_geometry.py',
    'GEOM_BOUND_V2 (motion_bound)': 'versions/v2.0.11/source/core/machine/motion_bound.py',
    'motion_transition': 'versions/v2.0.11/source/core/machine/motion_transition.py',
    'boundary_search': 'versions/v2.0.11/source/core/machine/boundary_search.py',
    'head_position_search': 'versions/v2.0.11/source/core/machine/head_position_search.py',
    'machine_config': 'versions/v2.0.11/source/core/machine/machine_config.py',
    'machine_profiles': 'versions/v2.0.11/source/core/machine/machine_profiles.py',
    'collision (algoritmus)': 'versions/v2.0.11/source/core/machine/collision.py',
    'machine_geometry (ütközési nyilvántartás)':
        'versions/v2.0.11/source/core/machine/machine_geometry.py',
    'reference_plane_slicing (VIS-01 algoritmus)':
        'versions/v2.0.11/source/core/slicing/reference_plane_slicing.py',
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
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))


def _load(name):
    p = OUT / name
    return json.loads(p.read_text()) if p.is_file() else None


def models():
    import trimesh
    from core.mesh_io import load_stl
    cube = trimesh.creation.box([60, 60, 60])
    cube.apply_translation([0, 0, 30])
    tor = trimesh.creation.torus(major_radius=40, minor_radius=12)
    tor.apply_translation([0, 0, -tor.bounds[0, 2]])
    a = trimesh.creation.box([20, 20, 80])
    a.apply_translation([-30, 0, 40])
    b = trimesh.creation.box([20, 20, 80])
    b.apply_translation([30, 0, 40])
    towers = trimesh.util.concatenate([a, b])
    return {'sphere': (load_stl(ROOT / 'modellsphere.stl'), 'modellsphere.stl'),
            'cube': (cube, 'kocka 60 mm'),
            'two_towers': (towers, 'két torony (többkontúros)'),
            'torus': (tor, 'tórusz (külső + lyuk)')}


# (model, direction, tilt, z, label)
STATES = [
    ('sphere', 1, 0, 30, '0° dőlés, Z 30 mm'),
    ('sphere', 10, 15, 50, '15° dőlés, Z 50 mm, azimut 45°'),
    ('sphere', 37, 30, 70, '30° dőlés, Z 70 mm, azimut 180°'),
    ('sphere', 55, 15, 50, 'azimut 270°'),
    ('sphere', 1, 0, 120, 'üres metszet (Z 120 mm a gömb felett)'),
    ('cube', 1, 0, 30, 'kocka 0° / Z 30'),
    ('cube', 19, 30, 30, 'kocka 30° / azimut 90°'),
    ('two_towers', 1, 30, 40, 'két torony 30° / Z 40 – több kontúr'),
    ('torus', 28, 15, 12, 'tórusz 15° / azimut 135°'),
    ('torus', 1, 0, 12, 'tórusz 0° – külső + lyuk'),
]


def _window(app, mp):
    from core.ui.main_window import MainWindow
    os.environ['FIVEAXIS_LEARNING_DB'] = str(Path(tempfile.mkdtemp()) / 'learning.sqlite')
    w = MainWindow(machine_profile=mp.CONFIG_V1_2)
    w.reference_plane_preview.background_sections = False   # ADAPT-01.6: exports next
    w.resize(1600, 1000)
    w.show()
    app.processEvents()
    return w


def _settle(app, n=5):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.02)


def cmd_screens(_args):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from core.machine import boundary_search as bs
    from core.machine import machine_profiles as mp
    shots, ex = OUT / 'screenshots', OUT / 'examples'
    shots.mkdir(parents=True, exist_ok=True)
    ex.mkdir(parents=True, exist_ok=True)
    w = _window(app, mp)
    pv = w.reference_plane_preview
    ident = bs.identity(w.machine_profile)
    w.grab().save(str(shots / '00_start_empty.png'))
    records, current = [], None
    for i, (model, d, t, z, label) in enumerate(STATES, 1):
        if model != current:
            mesh, name = models()[model]
            w._loading_model_name = name
            w._replace_model(mesh)
            current = model
        pv.set_state(direction=d, tilt=t, z=z)
        _settle(app)
        stem = f'{i:02d}_{model}_d{d:02d}_t{t:02d}_z{z:03d}'
        files = pv.export_current(shots, stem)                 # window + fixed-camera views
        data = json.loads(files['json'].read_text())
        _wj(ex / f'{stem}.json', data)
        with open(ex / f'{stem}_contours.csv', 'w', newline='') as f:
            wr = csv.writer(f)
            wr.writerow(['contour', 'point', 'x', 'y', 'z', 'u', 'v', 'closed', 'role'])
            for ci, c in enumerate(pv.result.contours, 1):
                role = c.to_json()['role']
                for pi, (p3, p2) in enumerate(zip(c.points, c.points_2d)):
                    wr.writerow([ci, pi, *np.round(p3, 6), *np.round(p2, 6), c.closed, role])
        records.append({'n': i, 'label': label, 'model': model,
                        'gui_state': pv.gui_state(), 'displayed': pv.status_text(),
                        'slice_calls_total': pv.slice_calls,
                        'views_state_ids': {k: v[0] for k, v in pv.drawn.items()},
                        'all_views_same_result': len(set(pv.drawn.values())) == 1,
                        'files': {k: str(v.relative_to(ROOT)) for k, v in files.items()}})
    # maximise → restore
    w.quad.maximize('uv')
    _settle(app)
    w.grab().save(str(shots / '20_maximized_uv.png'))
    w.quad.restore()
    _settle(app)
    w.grab().save(str(shots / '21_restored_quad.png'))
    max_rec = {'maximized_png': 'screenshots/20_maximized_uv.png',
               'restored_png': 'screenshots/21_restored_quad.png',
               'all_visible_after_restore': w.quad.all_visible()}
    # sidebar shown (old functions still there)
    w.sidebar_toggle.click()
    _settle(app)
    w.grab().save(str(shots / '22_sidebar_open.png'))
    w.sidebar_toggle.click()
    # classic machine view
    w.classic_mode_toggle.click()
    _settle(app)
    w.grab().save(str(shots / '23_classic_machine_view.png'))
    w.reference_plane_button.click()
    _settle(app)
    state = {'created_utc': utc(), 'qt_platform': os.environ.get('QT_QPA_PLATFORM'),
             'profile': w.machine_profile.name, 'machine_fingerprint':
             ident['machine_fingerprint'], 'config_sha256': ident['config_sha256'],
             'viewer_class': f'{type(w.viewer).__module__}.{type(w.viewer).__name__}',
             'final': pv.gui_state(), 'states': records, 'maximize_restore': max_rec,
             'reproducible_export': {'camera_elev_azim_deg': [22.0, -60.0],
                                     'figure_inches': [6, 5], 'dpi': 110,
                                     'limits': 'modell befoglaló kocka × 1,15'}}
    _wj(OUT / 'GUI_STATE.json', state)
    w.close()
    print('states', len(records), 'all views same result:',
          all(r['all_views_same_result'] for r in records))
    return 0


REAL_SNIPPET = r'''
import json, os, sys, time, tempfile, traceback
sys.path.insert(0, {source!r})
out = {{'platform_env': os.environ.get('QT_QPA_PLATFORM')}}
try:
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    out['qt_platform'] = app.platformName()
    os.environ['FIVEAXIS_LEARNING_DB'] = os.path.join(tempfile.mkdtemp(), 'l.sqlite')
    from core.machine import machine_profiles as mp
    from core.mesh_io import load_stl
    from core.ui.main_window import MainWindow
    w = MainWindow(machine_profile=mp.CONFIG_V1_2)
    w.reference_plane_preview.background_sections = False   # ADAPT-01.6: exports next
    w.resize(1600, 1000); w.show(); w.raise_(); w.activateWindow()
    def settle(sec):
        end = time.time() + sec
        while time.time() < end:
            app.processEvents(); time.sleep(0.02)
    settle(1.5)
    out['viewer_class'] = type(w.viewer).__module__ + '.' + type(w.viewer).__name__
    w._loading_model_name = 'modellsphere.stl'
    w._replace_model(load_stl({sphere!r}))
    pv = w.reference_plane_preview
    shots = []
    for d, t, z in ((10, 15, 50), (37, 30, 70), (1, 0, 120)):
        pv.set_state(direction=d, tilt=t, z=z); settle(0.8)
        p = os.path.join({shots!r}, 'real_macos_d%02d_t%02d_z%03d.png' % (d, t, z))
        w.grab().save(p); shots.append(p)
    w.quad.maximize('machine'); settle(0.6)
    p = os.path.join({shots!r}, 'real_macos_machine_maximized.png'); w.grab().save(p)
    shots.append(p)
    w.quad.restore(); settle(0.6)
    screen = app.primaryScreen().grabWindow(int(w.winId()))
    p = os.path.join({shots!r}, 'real_macos_screen_grab.png'); screen.save(p); shots.append(p)
    out.update({{
        'viewer_class_after': type(w.viewer).__module__ + '.' + type(w.viewer).__name__,
        'fallback_used': 'OpenGL fallback' in w.path_status.text(),
        'path_status': w.path_status.text(),
        'quad_all_visible': w.quad.all_visible(),
        'visible_top_levels': [t.objectName() or type(t).__name__
                               for t in app.topLevelWidgets() if t.isVisible()],
        'preview_is_window': pv.isWindow(),
        'state': pv.gui_state(), 'displayed': pv.status_text(),
        'views_same_result': len(set(pv.drawn.values())) == 1,
        'shots': shots}})
    pv.play_button.click(); settle(0.5)
    w.close(); settle(0.3)
    out['timer_active_after_close'] = pv.timer.isActive()
    out['ok'] = True
except Exception as exc:
    out['ok'] = False
    out['error'] = traceback.format_exc()
print('REALGUI_JSON=' + json.dumps(out, ensure_ascii=False))
'''


def cmd_realgui(_args):
    shots = OUT / 'screenshots'
    shots.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != 'QT_QPA_PLATFORM'}
    code = REAL_SNIPPET.format(source=str(SOURCE), sphere=str(ROOT / 'modellsphere.stl'),
                               shots=str(shots))
    t0 = time.time()
    proc = subprocess.run([sys.executable, '-c', code], cwd=str(SOURCE), env=env,
                          capture_output=True, text=True, timeout=300)
    line = [ln for ln in proc.stdout.splitlines() if ln.startswith('REALGUI_JSON=')]
    res = json.loads(line[-1][len('REALGUI_JSON='):]) if line else {'ok': False}
    res.update({'returncode': proc.returncode, 'seconds': round(time.time() - t0, 1),
                'stderr_tail': proc.stderr[-3000:], 'created_utc': utc()})
    if res.get('shots'):
        res['shots'] = [str(Path(p).relative_to(ROOT)) for p in res['shots']]
    _wj(OUT / 'REAL_GUI_CHECK.json', res)
    print(json.dumps({k: res.get(k) for k in ('ok', 'qt_platform', 'viewer_class',
                                              'viewer_class_after', 'fallback_used',
                                              'quad_all_visible', 'visible_top_levels',
                                              'timer_active_after_close')}, ensure_ascii=False))
    return 0 if res.get('ok') else 1


def cmd_verify(_args):
    lock = {f['path']: f['sha256'] for f in json.loads(B0_HASHES.read_text())['files']}
    vis01 = json.loads(VIS01_SUMMARY.read_text())
    vis01_files = {**vis01['new_files'], **vis01['changed_files']}
    prot = {}
    for name, rel in PROTECTED.items():
        now = sha256(ROOT / rel)
        ref = lock.get(rel) or vis01_files.get(rel) or (PROFILE_SHA if rel.endswith('.json')
                                                        else None)
        prot[name] = {'path': rel, 'reference': ref, 'now': now, 'pass': now == ref,
                      'reference_from': 'B.0 SOURCE_HASHES' if rel in lock else
                      ('VIS-01 SUMMARY' if rel in vis01_files else 'profil SHA')}
    from core.machine import boundary_search as bs
    from core.machine import machine_profiles as mp
    ident = bs.identity(mp.load_active_profile(mp.CONFIG_V1_2))
    ident_ok = ident['machine_fingerprint'] == MACHINE_FP and ident['config_sha256'] == PROFILE_SHA
    ev = json.loads(B0_RESULTS.read_text())['evidence_sha256']
    data = {k: {'path': v['path'], 'pass': (ROOT / v['path']).is_file() and
                sha256(ROOT / v['path']) == v['sha256']}
            for k, v in ev.items() if v['path'].endswith(('.sqlite', '.fxcb'))}
    diffs = OUT / 'diffs'
    diffs.mkdir(parents=True, exist_ok=True)
    changes = {}
    for rel, base in CHANGED.items():
        old, new = base.read_text().splitlines(True), (ROOT / rel).read_text().splitlines(True)
        diff = list(difflib.unified_diff(old, new, f'{Path(rel).name} (VIS-01)',
                                         f'{Path(rel).name} (VIS-02)'))
        (diffs / f'{Path(rel).name}.diff').write_text(''.join(diff))
        changes[rel] = {'before_sha256_vis01': sha256(base),
                        'vis01_recorded_sha256': vis01_files.get(rel),
                        'after_sha256': sha256(ROOT / rel),
                        'added_lines': sum(1 for ln in diff if ln.startswith('+')
                                           and not ln.startswith('+++')),
                        'removed_lines': sum(1 for ln in diff if ln.startswith('-')
                                             and not ln.startswith('---')),
                        'diff': f'diffs/{Path(rel).name}.diff'}
    new = {rel: {'sha256': sha256(ROOT / rel), 'lines': len((ROOT / rel).read_text()
                                                           .splitlines())} for rel in NEW}
    # everything else in the digested tree unchanged since VIS-01 / B.0?
    spec = importlib.util.spec_from_file_location('ex', ROOT / 'scripts' /
                                                  'task_02_07_06a_1_export.py')
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    files = [str(p.relative_to(ROOT)) for p in sorted(
        [*ex.SOURCE.joinpath('core').rglob('*.py'), *ROOT.joinpath('scripts').glob('*.py'),
         *ROOT.joinpath('tests').glob('*.py')])]
    known = {**lock, **vis01_files}
    unexpected = sorted(f for f in files if f not in CHANGED and f not in NEW and
                        (f not in known or sha256(ROOT / f) != known[f]))
    source_changes = {'created_utc': utc(), 'changed_vs_vis01': changes, 'new_files': new,
                      'unexpected_changes': unexpected, 'baseline_copies': 'baseline_vis01/'}
    _wj(OUT / 'SOURCE_CHANGES.json', source_changes)
    checks = {'protected_unchanged': all(v['pass'] for v in prot.values()),
              'machine_identity': ident_ok,
              'earlier_databases_unchanged': all(v['pass'] for v in data.values()),
              'no_unexpected_source_change': not unexpected,
              'vis01_baseline_copies_match_record': all(
                  c['before_sha256_vis01'] == c['vis01_recorded_sha256']
                  for c in changes.values())}
    out = {'created_utc': utc(), 'checks': checks, 'protected': prot, 'identity': ident,
           'databases': data, 'physical_qualification': 'NOT_QUALIFIED',
           'result': 'PASS' if all(checks.values()) else 'FAIL'}
    _wj(OUT / 'VERIFY.json', out)
    for k, v in checks.items():
        print('OK ' if v else 'BAD', k)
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


CHECKS_13 = [
    ('A főablakból nem nyílik új szimulációs ablak', 'test_no_separate_window'),
    ('Mind a négy nézet egyszerre látható', 'test_four_views_visible_at_once'),
    ('A három geometriai nézet közös SliceResult objektumot használ',
     'test_one_slice_per_state_change_shared_by_three_views'),
    ('Állapotváltozásonként egy metszetszámítás',
     'test_one_slice_per_state_change_shared_by_three_views'),
    ('Az U–V kontúr mérethelyes', 'test_uv_contour_true_size'),
    ('XY = a 3D kontúr első két koordinátája',
     'test_xy_points_are_first_two_coordinates_of_3d_contour'),
    ('A negyedik nézetben nincs STL vagy nyomtatási pálya',
     'test_machine_view_has_no_stl_or_path'),
    ('Modellváltáskor és méretezéskor minden nézet frissül',
     'test_model_change_and_scale_update_every_view'),
    ('Üres metszetnél nem marad régi kontúr',
     'test_empty_slice_and_model_removal_leave_no_old_contour'),
    ('Sík-, irány- és azimutindex szinkronban', 'test_plane_direction_azimuth_stay_in_sync'),
    ('A CPU fallback beágyazva működik', 'test_cpu_fallback_stays_embedded'),
    ('Bezáráskor az időzítő nem marad aktív', 'test_timer_not_left_running_on_close'),
    ('A korábbi gépprofil- és renderelési tesztek működnek',
     'gui suite (test_machine_profile_gui, test_headless_panel) + render suite'),
]


def _test_status(tr, test_name):
    if tr is None:
        return None
    log = (ROOT / tr['directory'] / 'tests_gui.log').read_text(errors='replace')
    if test_name.startswith('gui suite'):
        return tr['suites']['gui']['exit_code'] == 0 and tr['suites']['render']['exit_code'] == 0
    # Qt warnings may sit between "test_x (...) ..." and "ok": a test passed when it ran,
    # has no FAIL/ERROR block and the gui suite exited with 0.
    ran = any(ln.startswith(test_name + ' (') for ln in log.splitlines())
    failed = any(ln.startswith(('FAIL: ' + test_name + ' ', 'ERROR: ' + test_name + ' '))
                 for ln in log.splitlines())
    return ran and not failed and tr['suites']['gui']['exit_code'] == 0


def cmd_report(_args):
    gs, ver, sc, tr, real = (_load('GUI_STATE.json'), _load('VERIFY.json'),
                             _load('SOURCE_CHANGES.json'), _load('TEST_RESULTS.json'),
                             _load('REAL_GUI_CHECK.json'))
    checks13 = [(t, n, _test_status(tr, n)) for t, n in CHECKS_13]
    real_ok = bool(real and real.get('ok') and real.get('quad_all_visible')
                   and real.get('visible_top_levels') == ['MainWindow']
                   and not real.get('timer_active_after_close'))
    passed = (tr and tr['all_exit_zero'] and tr['source_unchanged_during_tests']
              and ver['result'] == 'PASS' and all(s for _, _, s in checks13)
              and all(r['all_views_same_result'] for r in gs['states'])
              and gs['maximize_restore']['all_visible_after_restore'])
    status = 'PASS' if passed else 'FAIL'
    L = []
    a = L.append
    a('# TASK-02.7.6B.VIS-02 – Egyablakos, négymezős nézet\n')
    a(f'- **Státusz:** **{status}**')
    a(f"- **Gépprofil:** {gs['profile']} (SHA `{gs['config_sha256'][:16]}…`, gépazonosító "
      f"`{gs['machine_fingerprint']}`)")
    a('- **Hatókör:** csak GUI-integráció. A gép nem mozdul a szeletelési nézetektől, a '
      'profil, a kinematika, a GEOM_BOUND_V2, az ütközésvizsgálat és a referenciasíkos '
      'szeletelés algoritmusa változatlan.')
    a('- **Fizikai minősítés:** NOT_QUALIFIED.\n')
    a('## 1. Mi változott\n')
    a('- **Egyetlen főablak, 2 × 2 munkaterület** (`core/ui/quad_workspace.py`, QSplitter): '
      'bal felső a referenciasíkos 3D szeletelés, jobb felső az U–V metszet, bal alsó az XY '
      'vetület, jobb alsó a meglévő virtuális gépnézet (`self.viewer`). Minden mezőnek saját '
      'címe és ⤢ maximalizáló gombja van (a cím dupla kattintására is); a „Négymezős '
      'elrendezés” gomb visszaállítja a korábbi elosztást.')
    a('- **A `ReferencePlanePreview` beágyazva fut** (`embedded=True`): nincs Qt.Window '
      'flag, a MainWindow a szülője, egyetlen példány; a gomb (`open_reference_plane_preview`) '
      'már nem nyit ablakot, hanem a négymezős munkaterületet aktiválja. Önálló diagnosztikai '
      'ablakként (VIS-01 script) továbbra is indítható.')
    a('- **Közös kompakt kezelőpanel** a négy nézet alatt: STL-import (a főablak importja), '
      'sík (1–36), irány (1–72), azimut (0–355°, 5°), dőlés (0–30°), Z (0–300 mm, 2 mm), '
      'Előző / Lejátszás / Szünet / Következő, léptetési mód, sebesség (lépés/s), '
      'metszetexport, nézet visszaállítása; megjelenítési kapcsolók és állapotsor.')
    a('- **Az oldalsáv (410 px) összecsukható** („▶ Gépvezérlés / Haladó”), alapból rejtett. '
      'A profilválasztó, a kézi tengelyvezérlés, a headless futtatások és a Haladó rész '
      'változatlanul benne van; elrejtése háttérmunkát nem állít le.')
    a('- **Klasszikus gépnézet munkamód** (kapcsoló): a gépnézet kitölti a munkaterületet, és '
      'a régi módon kapja az STL-t, a szeletelt pályát és az ütközési jelöléseket. '
      'Négymezős módban a `render_frame` a gépállapotot kapja, mesh/segments/path_index/'
      'deposited/support/active pont és collision_report nélkül.')
    a('- **CPU fallback:** az OpenGL → Matplotlib csere a jobb alsó mezőben történik '
      '(`ViewPane.set_content`), és megkapja a gépalkatrész-regisztert is (ez korábban '
      'hiányzott a fallbackből). A 33 ms-os igényvezérelt renderidőzítő változatlan.')
    a('- **Egy metszetszámítás:** geometriai állapotváltozásonként (modell, irány, dőlés, Z) '
      'pontosan egy `rps.slice_at`; a három nézet ugyanabból a `SliceResult`-ból rajzol, '
      'közös `slc-…` állapotazonosítóval. Kapcsolók, kamera, átméretezés, maximalizálás nem '
      'számol újra.')
    a('- **Modellforrás a főablak:** `_replace_model` (import, kocka, törlés), '
      '`_mesh_scale_changed` (a méretezett modell; a háló-előkészítés újrahasznosul) és '
      'profilváltás frissíti a nézeteket; `None` modellnél mindhárom kiürül.')
    a('- **3D nézet:** a VIS-01 rajzolása marad (modell, sík, normál, szomszéd síkok, '
      'kontúrok, színek), új a 72 irányos korong (a kiválasztott irány zöld, a teljes sík '
      'másik fele szaggatott); egérgörgő zoom, húzás forgat; a kamera állapotváltáskor '
      'megmarad, „Nézet visszaállítása” alaphelyzetbe teszi.')
    a('- **XY nézet (új):** `contour.points[:, :2]`, zárt kontúr visszazárva, nyitott nem; '
      'azonos színek és #azonosítók; modellkoordináták, a cím kiírja: nem gépi fejpálya. '
      'Nincs új vízszintes szeletelés.\n')
    a('## 2. Kötelező ellenőrzések\n')
    a('| # | Ellenőrzés | Teszt | Eredmény |\n|---|---|---|---|')
    for i, (t, n, s) in enumerate(checks13, 1):
        a(f"| {i} | {t} | `{n}` | {'OK' if s else '**NEM**'} |")
    a('')
    a('## 3. Tesztek\n')
    if tr:
        a(f"Futtatás: `scripts/run_tests.py --suite X`, könyvtár `{tr['directory']}`.\n")
        a('| Csoport | Teszt | Kilépési kód |\n|---|---|---|')
        for k, v in tr['suites'].items():
            a(f"| {k} | {v['ran']} | **{v['exit_code']}** |")
        a(f"\nForrásfa a futás alatt változatlan: **{tr['source_unchanged_during_tests']}**.")
        earlier = sorted(p.name for p in OUT.glob('tests_*') if p.is_dir()
                         and p.name != Path(tr['directory']).name)
        for name in earlier:
            res = json.loads((OUT / name / 'test_exit_codes.json').read_text())
            a(f"\nKorábbi teljes futás `{name}`: kilépési kódok "
              f"{ {k: v['exit_code'] for k, v in res['suites'].items()} }. Utána csak a "
              'jelentésgenerátor naplóértelmezése változott (a Qt-figyelmeztetések a teszt neve '
              'és az „ok” közé kerülhetnek), ezért a futás a végleges forráson megismételve.')
    a('A `test_main_window_reference_plane_preview.py` 20 tesztet tartalmaz (6 VIS-01 + 14 '
      'VIS-02). A VIS-01 tesztek az új tartományokhoz igazodtak (Z 0–300 mm / 2 mm, külön '
      'Lejátszás/Szünet gomb, három exportkép); a geometriai állítások (140 mm-es kerület, '
      'EMPTY/DEGENERATE, szinkron, léptetés) változatlanok, és új mérethelyességi állítások '
      'kerültek be (U–V kiterjedés 40 × 30 mm, ill. 40/cos 30° × 30 mm).\n')
    a('## 4. Védett algoritmusok és adatok (`VERIFY.json`)\n')
    a('| Elem | Eredmény |\n|---|---|')
    for k, v in ver['protected'].items():
        a(f"| {k} | {'változatlan' if v['pass'] else '**ELTÉR**'} ({v['reference_from']}) |")
    a(f"| gépazonosító / profil-SHA | {'OK' if ver['checks']['machine_identity'] else 'HIBA'} |")
    a(f"| korábbi adatbázisok (.sqlite / .fxcb) | "
      f"{'változatlan' if ver['checks']['earlier_databases_unchanged'] else 'ELTÉR'} |")
    a(f"| nem várt forrásváltozás | {'nincs' if not sc['unexpected_changes'] else sc['unexpected_changes']} |")
    a('')
    a('## 5. Forrásváltozások (`SOURCE_CHANGES.json`, `diffs/`)\n')
    a('| Fájl | VIS-01 → VIS-02 | Sorok |\n|---|---|---|')
    for rel, c in sc['changed_vs_vis01'].items():
        a(f"| `{Path(rel).name}` | `{c['before_sha256_vis01'][:12]}…` → "
          f"`{c['after_sha256'][:12]}…` | +{c['added_lines']} / −{c['removed_lines']} |")
    for rel, c in sc['new_files'].items():
        a(f"| `{Path(rel).name}` (új) | `{c['sha256'][:12]}…` | {c['lines']} sor |")
    a('\nA VIS-01 kiinduló változatok másolata: `baseline_vis01/` (SHA-juk egyezik a VIS-01 '
      'összesítőjében rögzítettel). A VIS-01 script `verify` parancsának `main_window` '
      'additivitás-ellenőrzése a VIS-01 állapotra vonatkozik; a VIS-02 után már nem teljesül, '
      'mert a főablak szándékosan átalakult.\n')
    a('## 6. Képernyőképek és példák\n')
    a('Offscreen Qt (`screenshots/`), minden állapothoz: ablakkép (`*_window.png`), a három '
      'szeletnézet rögzített kamerával (`*_view3d.png`, `*_uv.png`, `*_xy.png`; elev 22°, '
      'azim −60°, 6 × 5 hüvelyk, 110 dpi, a modell befoglaló kockája × 1,15) és a metszet '
      'JSON-ja; az `examples/` mappában a JSON és a kontúrpontok CSV-je.\n')
    a('| # | Beállítás | Modell | Sík / irány / azimut | Dőlés | Z | Státusz | Kontúr | Hossz |'
      '\n|---|---|---|---|---|---|---|---|---|')
    for r in gs['states']:
        g, d = r['gui_state'], r['displayed']
        a(f"| {r['n']} | {r['label']} | {r['model']} | {g['plane_index']} / "
          f"{g['direction_index']} / {g['azimuth_deg']:g}° | {g['tilt_deg']:g}° | "
          f"{g['z_level_mm']:g} mm | {d['status']} | {d['contours']} | {d['length']} |")
    a('')
    a('- Maximalizálás és visszatérés: `20_maximized_uv.png` → `21_restored_quad.png` '
      f"(visszaállítás után mind a négy látható: {gs['maximize_restore']['all_visible_after_restore']}).")
    a('- `00_start_empty.png` (indulás modell nélkül), `22_sidebar_open.png` (oldalsáv), '
      '`23_classic_machine_view.png` (klasszikus munkamód).')
    a(f"- Az offscreen gépnézet: `{gs['viewer_class']}` (offscreen módban a GL-nézet "
      'szándékosan nem töltődik be).\n')
    a('## 7. Valódi macOS GUI\n')
    if real is None:
        a('Nem futott.')
    else:
        a(f"- Futás: külön folyamat, Qt platform `{real.get('qt_platform')}`, visszatérési kód "
          f"{real.get('returncode')}, {real.get('seconds')} s.")
        a(f"- Gépnézet: `{real.get('viewer_class')}` → `{real.get('viewer_class_after')}`; "
          f"fallback: {real.get('fallback_used')} ({real.get('path_status') or '–'}).")
        a(f"- Négy mező látható: {real.get('quad_all_visible')}; látható felső szintű ablakok: "
          f"{real.get('visible_top_levels')}; az előnézet önálló ablak: "
          f"{real.get('preview_is_window')}; a nézetek azonos SliceResultot használnak: "
          f"{real.get('views_same_result')}; időzítő bezárás után: "
          f"{real.get('timer_active_after_close')}.")
        a('- Képek: ' + ', '.join(f'`{Path(p).name}`' for p in real.get('shots', [])))
        if not real.get('ok'):
            a(f"- **Hiba:** ```{real.get('error', '')[-1500:]}```")
        a(f"- Összesítés: **{'OK' if real_ok else 'NEM TELJES'}**. A kattintásos (egér) "
          'kezelést nem automatizáltam; a widgeteket programból vezéreltem a valódi '
          'platformon.')
    a('')
    a('## 8. Korlátok\n')
    a('- Az XY nézet modellkoordinátákban van; nem a gép világkoordinátás fejpályája. A '
      'referenciasík és a gép (asztaldőlés, Z-aktuátorok) közti megfeleltetés külön feladat; '
      'a szeletnézetek nem mozgatják a gépet.')
    a('- Négymezős módban a gépnézet szándékosan modell- és pályamentes; a régi STL/pálya-'
      'megjelenítés a „Klasszikus gépnézet” munkamódban érhető el.')
    a('- A `rps.Z_LEVELS_MM` (VIS-01 referenciarács, 0–100 mm / 10 mm) nem változott; a GUI '
      'Z-tartománya (0–300 mm / 2 mm) a vezérlőben van.')
    a(f'\n**Státusz: {status}.** A feladat itt véget ér; a TASK-02.7.6B.1 és más '
      'geometriai, kinematikai vagy generációs fejlesztés nem indult el.')
    (OUT / 'VIS_02_REPORT.md').write_text('\n'.join(L) + '\n')
    print(status, [s for _, _, s in checks13], 'real', real_ok)
    return 0 if status == 'PASS' else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name, f in (('screens', cmd_screens), ('realgui', cmd_realgui), ('verify', cmd_verify),
                    ('tests', cmd_tests), ('report', cmd_report)):
        sub.add_parser(name).set_defaults(func=f)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
