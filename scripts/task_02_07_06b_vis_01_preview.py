#!/usr/bin/env python3
"""TASK-02.7.6B.VIS-01 – Reference Plane Slicing Preview: exports, checks, report.

Commands
  gui [--stl F]   open the preview window interactively (config-v1.2 limits)
  planes          REFERENCE_PLANES.json (36 planes / 72 directions / Z levels / tilt)
  examples        demo models × (8 directions × 3 tilts × 11 Z levels); full contour
                  export of selected cases (JSON + CSV + PNG); examples_summary.json
  screenshots     offscreen GUI screenshots: the preview window in several states and
                  the main window with the new button (opened through the button)
  verify          analytic checks (box perimeter exact, sphere / torus circumference),
                  plane system consistency, profile + GEOM_BOUND_V2 unchanged, the
                  main_window change is additive
  tests           the five test suites (scripts/run_tests.py), source tree before/after
  report          SLICE_PREVIEW_SUMMARY.json + SLICE_PREVIEW_REPORT.md
  all             planes, examples, screenshots, verify (not tests, not report)

Visual demonstration only: no toolpaths, no G-code, no machine motion; the machine
profile and the certification logic are not touched.
"""
import argparse
import csv
import hashlib
import importlib.util
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
OUT = ROOT / 'headless_results' / 'task_02_07_06b_vis_01'
PROFILE_JSON = ROOT / 'versions' / 'v2.0.11' / 'config' / 'fiveaxis_machine_geometry_v1_2.json'
PROFILE_SHA = '2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668'
MOTION_BOUND_SHA = 'a786321d551154dd24f707b1d0254265ca858ddb37b937e460b8daff94518d39'
NEW_FILES = ('versions/v2.0.11/source/core/slicing/__init__.py',
             'versions/v2.0.11/source/core/slicing/reference_plane_slicing.py',
             'versions/v2.0.11/source/core/ui/reference_plane_preview.py',
             'versions/v2.0.11/source/core/ui/test_main_window_reference_plane_preview.py',
             'tests/test_reference_plane_slicing.py',
             'scripts/task_02_07_06b_vis_01_preview.py')
CHANGED_FILES = ('versions/v2.0.11/source/core/ui/main_window.py',
                 # B.0 test relaxed: it required the whole tree to stay at the B.0 lock
                 'tests/test_task_02_07_06b_0.py')
GRID_DIRECTIONS = (1, 10, 19, 28, 37, 46, 55, 64)          # every 45°
GRID_TILTS = (0.0, 15.0, 30.0)
SELECTED = {   # model → (direction, tilt, z) cases exported with full contours
    'sphere': [(1, 0, 50), (10, 20, 50), (37, 30, 90), (1, 0, 0), (1, 0, 100), (55, 30, 10)],
    'torus': [(1, 0, 10), (19, 30, 10), (1, 0, 20), (28, 15, 0)],
    'two_towers': [(1, 0, 40), (1, 30, 40), (19, 30, 40), (1, 0, 80), (1, 0, 90)],
    'modell': [(1, 0, 0), (10, 15, 10), (46, 30, 10), (1, 0, 20)],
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


def rps():
    from core.slicing import reference_plane_slicing as m
    return m


def _wj(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))


# ---------------------------------------------------------------------------
# Demo models (all normalised so the lowest point is Z = 0)
# ---------------------------------------------------------------------------

def demo_models():
    import trimesh
    from core.mesh_io import load_stl
    models = {}
    models['sphere'] = (load_stl(ROOT / 'modellsphere.stl'), 'modellsphere.stl (Ø100 mm)')
    tor = trimesh.creation.torus(major_radius=40, minor_radius=12)
    tor.apply_translation([0, 0, -tor.bounds[0, 2]])
    models['torus'] = (tor, 'generált tórusz R40 / r12 mm')
    a = trimesh.creation.box([20, 20, 80])
    a.apply_translation([-30, 0, 40])
    b = trimesh.creation.box([20, 20, 80])
    b.apply_translation([30, 0, 40])
    models['two_towers'] = (trimesh.util.concatenate([a, b]),
                            'generált két torony 2 × (20 × 20 × 80 mm), X ±30')
    models['modell'] = (load_stl(ROOT / 'modell.stl'), 'modell.stl (17,5 × 14,4 × 14,4 mm)')
    return models


def save_demo_stls():
    out = OUT / 'models'
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, (mesh, desc) in demo_models().items():
        if name in ('torus', 'two_towers'):
            p = out / f'demo_{name}.stl'
            mesh.export(p)
            files[name] = {'path': str(p.relative_to(ROOT)), 'sha256': sha256(p),
                           'description': desc}
    return files


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_planes(_args):
    m = rps()
    table = m.plane_table()
    table.update({'task': 'TASK-02.7.6B.VIS-01', 'created_utc': utc(),
                  'note': 'Referenciasíkok, nem végleges nyomtatási rétegek.',
                  'status_codes': list(m.STATUSES),
                  'usable_rule': 'status ∈ {VISIBLE_SLICE, MULTI_CONTOUR_SLICE} és '
                                 'dőlés ≤ a profil max. dőlése (config-v1.2: 30°)'})
    _wj(OUT / 'REFERENCE_PLANES.json', table)
    print('planes', len(table['planes']), 'directions', len(table['directions']))
    return 0


def _plot_slice(result, mesh_desc, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(5, 5))
    for i, c in enumerate(result.contours):
        p = np.vstack([c.points_2d, c.points_2d[:1]]) if c.closed else c.points_2d
        ax.plot(p[:, 0], p[:, 1], lw=1.6, label=f'#{i + 1} {c.length_mm:.1f} mm')
        if c.closed:
            ax.fill(p[:, 0], p[:, 1], alpha=0.08)
    ax.set_aspect('equal', adjustable='datalim')
    if result.contours:
        ax.legend(fontsize=7)
    else:
        ax.text(0.5, 0.5, result.status, transform=ax.transAxes, ha='center')
    pl = result.plane
    ax.set_title(f'{mesh_desc}\nirány {pl.direction_index} ({pl.azimuth_deg:g}°), dőlés '
                 f'{pl.tilt_deg:g}°, Z {pl.z_level_mm:g} mm → {result.status}', fontsize=8)
    ax.set_xlabel('u [mm]')
    ax.set_ylabel('v [mm]')
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)


def cmd_examples(_args):
    m = rps()
    models = demo_models()
    stl_files = save_demo_stls()
    rows, per_model, selected = [], {}, []
    ex_dir = OUT / 'examples'
    ex_dir.mkdir(parents=True, exist_ok=True)
    for name, (mesh, desc) in models.items():
        md = m.prepare_mesh(mesh)
        counts = {s: 0 for s in m.STATUSES}
        for j in GRID_DIRECTIONS:
            for t in GRID_TILTS:
                for z in m.Z_LEVELS_MM:
                    r = m.slice_at(md, j, t, z)
                    counts[r.status] += 1
                    s = r.summary()
                    rows.append([name, s['plane_index'], j, s['direction_azimuth_deg'], t, z,
                                 s['status'], s['usable'], s['contour_count'], s['open_chains'],
                                 s['total_contour_length_mm'], s['slice_empty'],
                                 '; '.join(s['warnings'])])
        per_model[name] = {'description': desc, 'faces': int(len(md.faces)),
                           'bounds_mm': md.bounds.round(4).tolist(),
                           'pivot_xy_mm': [round(v, 6) for v in md.pivot_xy],
                           'cases': sum(counts.values()), 'status_counts': counts}
        for j, t, z in SELECTED[name]:
            r = m.slice_at(md, j, t, z)
            stem = f'{name}_d{j:02d}_t{int(t):02d}_z{int(z):03d}'
            _wj(ex_dir / f'{stem}.json', {'model': name, 'model_description': desc,
                                          **r.to_json()})
            with open(ex_dir / f'{stem}_contours.csv', 'w', newline='') as f:
                w = csv.writer(f)
                w.writerow(['contour', 'point', 'x', 'y', 'z', 'u', 'v', 'closed', 'role'])
                for ci, c in enumerate(r.contours, 1):
                    role = c.to_json()['role']
                    for pi, (p3, p2) in enumerate(zip(c.points, c.points_2d)):
                        w.writerow([ci, pi, *np.round(p3, 6), *np.round(p2, 6), c.closed, role])
            _plot_slice(r, desc, ex_dir / f'{stem}.png')
            selected.append({'model': name, 'stem': stem, **r.summary()})
    with open(OUT / 'slice_grid.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['model', 'plane_index', 'direction_index', 'azimuth_deg', 'tilt_deg',
                    'z_level_mm', 'status', 'usable', 'contour_count', 'open_chains',
                    'total_contour_length_mm', 'slice_empty', 'warnings'])
        w.writerows(rows)
    _wj(OUT / 'examples_summary.json', {
        'created_utc': utc(), 'grid': {'directions': GRID_DIRECTIONS, 'tilts_deg': GRID_TILTS,
                                       'z_levels_mm': list(m.Z_LEVELS_MM)},
        'models': per_model, 'demo_stl_files': stl_files, 'selected_examples': selected,
        'grid_csv': 'slice_grid.csv'})
    for k, v in per_model.items():
        print(k, v['status_counts'])
    print('selected', len(selected))
    return 0


def cmd_screenshots(_args):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from core.machine import machine_profiles as mp
    from core.ui.reference_plane_preview import ReferencePlanePreview
    prof = mp.load_active_profile(mp.CONFIG_V1_2)
    shots = OUT / 'screenshots'
    shots.mkdir(parents=True, exist_ok=True)
    models = demo_models()
    plan = {
        'sphere': [dict(direction=1, tilt=0, z=50), dict(direction=10, tilt=20, z=50),
                   dict(direction=37, tilt=30, z=90), dict(direction=1, tilt=0, z=100)],
        'torus': [dict(direction=1, tilt=0, z=10), dict(direction=19, tilt=30, z=10)],
        'two_towers': [dict(direction=1, tilt=30, z=40), dict(direction=1, tilt=0, z=90)],
    }
    records = []
    for name, states in plan.items():
        mesh, desc = models[name]
        w = ReferencePlanePreview(mesh, desc, profile_name=prof.name,
                                  max_tilt_deg=float(prof.machine.bed.max_tilt))
        w.resize(1280, 760)
        w.show()
        app.processEvents()
        for st in states:
            w.set_state(**st)
            app.processEvents()
            stem = f"gui_{name}_d{st['direction']:02d}_t{int(st['tilt']):02d}_z{int(st['z']):03d}"
            files = w.export_current(shots, stem)
            records.append({'model': name, 'state': st, 'displayed': w.status_text(),
                            'files': {k: str(v.relative_to(ROOT)) for k, v in files.items()}})
        # stepping demonstration: 4 steps through planes, one shot per step
        w.set_state(direction=1, tilt=20, z=50)
        w.step_mode.setCurrentIndex(w.step_mode.findData('plane'))
        if name == 'sphere':
            for k in range(4):
                w.step(+1)
                app.processEvents()
                stem = f'gui_{name}_step{k + 1}_plane{w.state()["plane_index"]:02d}'
                files = w.export_current(shots, stem, window_png=False)
                records.append({'model': name, 'step': k + 1, 'state': w.state(),
                                'displayed': w.status_text(),
                                'files': {kk: str(v.relative_to(ROOT)) for kk, v in files.items()}})
        w.close()
    # main window: the new button opens the preview with the loaded model
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['FIVEAXIS_LEARNING_DB'] = str(Path(tmp) / 'learning.sqlite')
        from core.mesh_io import load_stl
        from core.ui.main_window import MainWindow
        mw = MainWindow(machine_profile=mp.CONFIG_V1_2)
        mw.reference_plane_preview.background_sections = False   # ADAPT-01.6: exports next
        mw.resize(1280, 800)
        mw.show()
        app.processEvents()
        mw.mesh = load_stl(ROOT / 'modellsphere.stl')
        from PySide6.QtWidgets import QScrollArea
        parent = mw.reference_plane_button.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent is not None:
            parent.ensureWidgetVisible(mw.reference_plane_button)
        mw.reference_plane_button.setFocus()
        app.processEvents()
        mw.grab().save(str(shots / 'main_window_with_button.png'))
        mw.reference_plane_button.click()
        app.processEvents()
        pv = mw.reference_plane_preview
        pv.set_state(direction=46, tilt=25, z=60)
        app.processEvents()
        files = pv.export_current(shots, 'main_window_opened_preview')
        records.append({'model': 'main window → sphere', 'state': pv.state(),
                        'displayed': pv.status_text(),
                        'main_window_profile': mw.machine_profile.name,
                        'files': {k: str(v.relative_to(ROOT)) for k, v in files.items()}
                        | {'main_window_png': str((shots / 'main_window_with_button.png')
                                                  .relative_to(ROOT))}})
        pv.close()
        mw.close()
    _wj(OUT / 'screenshots_index.json', {'created_utc': utc(),
                                         'qt_platform': os.environ.get('QT_QPA_PLATFORM'),
                                         'shots': records})
    print('screenshots', len(records))
    return 0


def cmd_gui(args):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from core.machine import machine_profiles as mp
    from core.mesh_io import load_stl
    from core.ui.reference_plane_preview import ReferencePlanePreview
    prof = mp.load_active_profile(mp.CONFIG_V1_2)
    mesh = load_stl(args.stl) if args.stl else None
    w = ReferencePlanePreview(mesh, Path(args.stl).name if args.stl else '',
                              profile_name=prof.name, max_tilt_deg=float(prof.machine.bed.max_tilt),
                              export_root=OUT)
    w.show()
    return app.exec()


def main_window_additivity(b0_sha):
    """Remove exactly the two VIS-01 blocks; the rest must be the B.0-locked file bit for bit.

    The Git index cannot serve as the baseline (main_window.py already had unstaged
    changes before this task), so the B.0 SOURCE_HASHES.json value is the reference.
    """
    import difflib
    path = ROOT / CHANGED_FILES[0]
    now = path.read_text()
    blocks = []
    a = now.index('        # TASK-02.7.6B.VIS-01: visual reference plane slicing preview')
    b = now.index('        self.reference_plane_preview = None\n', a) + \
        len('        self.reference_plane_preview = None\n')
    blocks.append((a, b))
    c = now.index('    def open_reference_plane_preview(self):')
    d = now.index('    def _toggle_advanced(self, shown):', c)
    blocks.append((c, d))
    before = now
    for x, y in sorted(blocks, reverse=True):
        before = before[:x] + before[y:]
    sha_before = hashlib.sha256(before.encode()).hexdigest()
    diff = ''.join(difflib.unified_diff(before.splitlines(True), now.splitlines(True),
                                        'main_window.py (B.0 zár, rekonstruált)',
                                        'main_window.py (VIS-01)'))
    (OUT / 'main_window_diff.txt').write_text(diff)
    removed = [ln for ln in diff.splitlines() if ln.startswith('-') and not ln.startswith('---')]
    added = [ln for ln in diff.splitlines() if ln.startswith('+') and not ln.startswith('+++')]
    return {'pass': sha_before == b0_sha and not removed,
            'b0_lock_sha256': b0_sha, 'reconstructed_sha256': sha_before,
            'now_sha256': sha256(path), 'added_lines': len(added), 'removed_lines': len(removed),
            'blocks': ['__init__: reference_plane_button + reference_plane_preview = None',
                       'open_reference_plane_preview()'],
            'method': 'a két VIS-01 blokk kivétele után a fájl bitre a B.0-zárolt változat'}


def cmd_verify(_args):
    m = rps()
    import trimesh
    checks = {}
    # plane system
    t = m.plane_table()
    dirs = [d['azimuth_deg'] for d in t['directions']]
    checks['plane_system'] = {
        'pass': (len(t['planes']) == 36 and len(dirs) == 72 and dirs == [5.0 * k for k in range(72)]
                 and all(m.plane_of_direction(j) == m.plane_of_direction(j + 36) for j in range(1, 37))
                 and all(p['direction_azimuths_deg'][1] - p['direction_azimuths_deg'][0] == 180.0
                         for p in t['planes'])),
        'detail': '72 irány 0…355° 5°-onként; 36 teljes sík, mindegyikhez j és j+36'}
    # normal geometry
    ok_n = True
    for j in (1, 10, 37, 64):
        for tilt in (0.0, 12.5, 30.0):
            p = m.ReferencePlane.make(j, tilt, 20.0, (3.0, -4.0))
            n, u, v = (np.asarray(x) for x in (p.normal, p.u, p.v))
            ok_n &= abs(np.linalg.norm(n) - 1) < 1e-12 and abs(n[2] - math.cos(math.radians(tilt))) < 1e-12
            ok_n &= abs(u @ n) < 1e-12 and abs(v @ n) < 1e-12 and abs(u @ v) < 1e-12
            ok_n &= abs(p.signed_distance([p.origin])[0]) < 1e-12
    checks['plane_geometry'] = {'pass': bool(ok_n), 'detail': '|n| = 1, n_z = cos t, (u, v, n) '
                                                               'ortonormált, a pivot a síkon'}
    # box: exact perimeter of the polyhedral section
    box = trimesh.creation.box([40, 30, 60])
    box.apply_translation([0, 0, 30])
    md = m.prepare_mesh(box)
    exact = []
    for j, tilt, want in ((1, 0, 140.0), (1, 30, 2 * (40 / math.cos(math.radians(30)) + 30)),
                          (19, 30, 2 * (30 / math.cos(math.radians(30)) + 40))):
        r = m.slice_at(md, j, tilt, 30)
        exact.append({'direction': j, 'tilt': tilt, 'expected_mm': want,
                      'actual_mm': r.total_length_mm, 'status': r.status})
    checks['box_exact_perimeter'] = {
        'pass': all(abs(e['actual_mm'] - e['expected_mm']) < 1e-9 and
                    e['status'] == m.VISIBLE_SLICE for e in exact), 'cases': exact}
    # sphere / torus: polyhedral circumference vs the analytic circle
    sph = demo_models()['sphere'][0]
    mds = m.prepare_mesh(sph)
    sc = []
    for j, tilt, z in ((1, 0, 50), (10, 20, 50), (37, 30, 70), (64, 10, 20)):
        r = m.slice_at(mds, j, tilt, z)
        n = np.asarray(r.plane.normal)
        dist = abs((np.array([0, 0, 50.0]) - np.asarray(r.plane.origin)) @ n)
        circ = 2 * math.pi * math.sqrt(50 ** 2 - dist ** 2)
        sc.append({'direction': j, 'tilt': tilt, 'z': z, 'analytic_mm': circ,
                   'actual_mm': r.total_length_mm, 'ratio': r.total_length_mm / circ})
    checks['sphere_circumference'] = {'pass': all(0.95 <= c['ratio'] <= 1.0 + 1e-9 for c in sc),
                                      'cases': sc,
                                      'rule': 'poliéder-metszet ⊂ gömb ⇒ hossz ≤ kör; ≥ 0,95'}
    tor = demo_models()['torus'][0]
    r = m.slice_at(m.prepare_mesh(tor), 1, 0, 12)
    lens = sorted(c.length_mm for c in r.contours)
    want = [2 * math.pi * 28, 2 * math.pi * 52]
    checks['torus_two_circles'] = {
        'pass': r.status == m.MULTI_CONTOUR_SLICE and len(lens) == 2 and
        all(0.97 <= a / b <= 1.0 + 1e-9 for a, b in zip(lens, want)) and
        sorted(c.nesting_depth for c in r.contours) == [0, 1],
        'lengths_mm': lens, 'analytic_mm': want, 'status': r.status}
    # statuses on purpose-built cases
    status_cases = {
        'gömb tetőpontjának érintése (z=100)': (m.slice_at(mds, 1, 0, 100).status,
                                                m.DEGENERATE_SLICE),
        'box alsó lap a síkban (z=0)': (m.slice_at(md, 1, 0, 0).status, m.DEGENERATE_SLICE),
        'box felett (z=70)': (m.slice_at(md, 1, 0, 70).status, m.EMPTY_SLICE),
        'tórusz felső érintő gyűrű (z=24)': (m.slice_at(m.prepare_mesh(tor), 1, 0, 24).status,
                                             m.DEGENERATE_SLICE),
    }
    open_mesh = trimesh.Trimesh(sph.vertices, sph.faces[:-20], process=False)
    status_cases['nyitott háló'] = (m.slice_at(open_mesh, 1, 0, 95).status, m.DEGENERATE_SLICE)
    checks['status_cases'] = {'pass': all(a == b for a, b in status_cases.values()),
                              'cases': {k: {'actual': a, 'expected': b}
                                        for k, (a, b) in status_cases.items()}}
    # profile and certification logic untouched
    checks['profile_unchanged'] = {'pass': sha256(PROFILE_JSON) == PROFILE_SHA,
                                   'sha256': sha256(PROFILE_JSON)}
    mb_sha = sha256(SOURCE / 'core' / 'machine' / 'motion_bound.py')
    checks['geom_bound_v2_unchanged'] = {'pass': mb_sha == MOTION_BOUND_SHA, 'sha256': mb_sha}
    machine_diff = subprocess.run(['git', 'status', '--porcelain', '--',
                                   'versions/v2.0.11/source/core/machine',
                                   'versions/v2.0.11/config'], cwd=ROOT, capture_output=True,
                                  text=True).stdout
    b0 = json.loads((ROOT / 'headless_results' / 'task_02_07_06b_0' / 'SOURCE_HASHES.json')
                    .read_text())
    b0_files = {f['path']: f['sha256'] for f in b0['files']}
    changed_since_b0 = sorted(p for p, h in b0_files.items()
                              if (ROOT / p).is_file() and sha256(ROOT / p) != h)
    missing_since_b0 = sorted(p for p in b0_files if not (ROOT / p).is_file())
    checks['backend_unchanged_since_b0'] = {
        'pass': set(changed_since_b0) <= set(CHANGED_FILES) and not missing_since_b0,
        'changed_since_b0_lock': changed_since_b0, 'missing': missing_since_b0,
        'allowed_changes': list(CHANGED_FILES),
        'git_status_machine_and_config': machine_diff.splitlines()}
    checks['main_window_change_additive'] = main_window_additivity(b0_files.get(CHANGED_FILES[0]))
    result = 'PASS' if all(c['pass'] for c in checks.values()) else 'FAIL'
    _wj(OUT / 'VERIFY.json', {'created_utc': utc(), 'checks': checks, 'result': result})
    for k, v in checks.items():
        print('OK ' if v['pass'] else 'BAD', k)
    print(result)
    return 0 if result == 'PASS' else 1


def cmd_tests(_args):
    spec = importlib.util.spec_from_file_location('task_02_07_06a_1_export',
                                                  ROOT / 'scripts' / 'task_02_07_06a_1_export.py')
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    ex.TEST_DIR = OUT / f'tests_{utc()}'
    rc = ex.cmd_tests(None)
    res = json.loads((ex.TEST_DIR / 'test_exit_codes.json').read_text())
    _wj(OUT / 'TEST_RESULTS.json', {'directory': str(ex.TEST_DIR.relative_to(ROOT)), **res,
                                    'result': 'PASS' if rc == 0 else 'FAIL'})
    return rc


def _load(name):
    p = OUT / name
    return json.loads(p.read_text()) if p.is_file() else None


def cmd_report(_args):
    ver, ex, shots, tr = (_load('VERIFY.json'), _load('examples_summary.json'),
                          _load('screenshots_index.json'), _load('TEST_RESULTS.json'))
    m = rps()
    shot_states = [s for s in shots['shots'] if 'state' in s]
    statuses_seen = sorted({s['displayed']['status'] for s in shot_states})
    tilts_seen = sorted({float(s['displayed']['tilt'].rstrip('°')) for s in shot_states})
    dirs_seen = sorted({s['displayed']['direction'].split(' ')[0] for s in shot_states}, key=int)
    criteria = {
        'plane_selectable_and_visible': any('window_png' in s['files'] for s in shot_states),
        'section_displayed': any(s['displayed']['contours'] not in ('0', '–')
                                 for s in shot_states),
        'stepping_between_planes': any('step' in s for s in shots['shots']),
        'several_planes_and_tilts': len(dirs_seen) >= 3 and len(tilts_seen) >= 3,
        'main_window_button_opens_preview': any(s['model'].startswith('main window')
                                                for s in shots['shots']),
        'profile_and_backend_unchanged': all(ver['checks'][k]['pass'] for k in (
            'profile_unchanged', 'geom_bound_v2_unchanged', 'backend_unchanged_since_b0',
            'main_window_change_additive')),
        'analytic_checks': all(ver['checks'][k]['pass'] for k in (
            'plane_system', 'plane_geometry', 'box_exact_perimeter', 'sphere_circumference',
            'torus_two_circles', 'status_cases')),
        'tests_all_exit_zero': bool(tr and tr.get('all_exit_zero')
                                    and tr.get('source_unchanged_during_tests')),
    }
    status = 'PASS' if all(criteria.values()) else ('PARTIAL' if criteria['section_displayed']
                                                     else 'FAIL')
    summary = {
        'task': 'TASK-02.7.6B.VIS-01', 'title': 'Reference Plane Slicing Preview',
        'created_utc': utc(), 'status': status, 'criteria': criteria,
        'machine_profile': 'config-v1.2', 'profile_sha256': sha256(PROFILE_JSON),
        'physical_qualification': 'NOT_QUALIFIED',
        'scope': 'csak vizuális demonstráció; nincs szerszámpálya, G-code, gépmozgás',
        'plane_system': {'planes': m.PLANE_COUNT, 'directions': m.DIRECTION_COUNT,
                         'angle_step_deg': m.ANGLE_STEP_DEG, 'z_levels_mm': list(m.Z_LEVELS_MM),
                         'tilt_range_deg': list(m.TILT_RANGE_DEG)},
        'status_codes': list(m.STATUSES),
        'gui': {'window': 'core/ui/reference_plane_preview.py: ReferencePlanePreview',
                'main_window_button': 'reference_plane_preview_button → '
                                      'MainWindow.open_reference_plane_preview',
                'standalone': 'python3 scripts/task_02_07_06b_vis_01_preview.py gui --stl F',
                'screenshots': len([s for s in shots['shots']]),
                'statuses_in_screenshots': statuses_seen, 'tilts_in_screenshots': tilts_seen,
                'directions_in_screenshots': dirs_seen},
        'examples': {k: {'status_counts': v['status_counts'], 'cases': v['cases'],
                         'faces': v['faces']} for k, v in ex['models'].items()},
        'selected_examples': len(ex['selected_examples']),
        'verify': {k: v['pass'] for k, v in ver['checks'].items()},
        'tests': ({s: v['exit_code'] for s, v in tr['suites'].items()} if tr else None),
        'new_files': {p: sha256(ROOT / p) for p in NEW_FILES},
        'changed_files': {p: sha256(ROOT / p) for p in CHANGED_FILES},
        'main_window_change': ver['checks']['main_window_change_additive'],
    }
    _wj(OUT / 'SLICE_PREVIEW_SUMMARY.json', summary)
    (OUT / 'SLICE_PREVIEW_REPORT.md').write_text(render_report(summary, ver, ex, shots, tr))
    print(status, criteria)
    return 0 if status == 'PASS' else 1


def render_report(s, ver, ex, shots, tr):
    L = []
    a = L.append
    a('# TASK-02.7.6B.VIS-01 – Referenciasík alapú vizuális szeletelés a GUI-ban\n')
    a(f"- **Státusz:** **{s['status']}**")
    a('- **Gépprofil:** config-v1.2 (változatlan, SHA `' + s['profile_sha256'][:16] + '…`)')
    a('- **Hatókör:** vizuális demonstráció és ellenőrzés. Nincs szerszámpálya, nincs G-code, '
      'a gép nem mozdul, a tanúsítási logika (GEOM_BOUND_V2, kinematika) érintetlen.')
    a('- **Fizikai minősítés:** NOT_QUALIFIED. A szelet-státusz csak vizuális minősítés.\n')
    a('## 1. Elfogadási kritériumok\n')
    names = {'plane_selectable_and_visible': 'A referenciasík kiválasztható és látható',
             'section_displayed': 'A modell metszete megjelenik',
             'stepping_between_planes': 'A síkok között lehet lépkedni',
             'several_planes_and_tilts': 'Több síknál és dőlésnél működik',
             'main_window_button_opens_preview': 'A főablak gombja megnyitja az előnézetet',
             'profile_and_backend_unchanged': 'A profil és a háttérlogika nem sérült',
             'analytic_checks': 'Analitikus ellenőrzések',
             'tests_all_exit_zero': 'Minden tesztcsoport 0-s kóddal'}
    a('| Kritérium | Eredmény |\n|---|---|')
    for k, v in s['criteria'].items():
        a(f"| {names[k]} | {'OK' if v else '**NEM**'} |")
    a('')
    a('## 2. Síkrendszer\n')
    a('- **72 irányított dőlésirány:** j = 1…72, φ_j = (j − 1)·5° (0…355°, +X-től +Y felé).')
    a('- **36 teljes sík:** i = 1…36, θ_i = (i − 1)·5° (0…175°). Az i. teljes sík az a '
      'függőleges sík, amely a θ_i és θ_i + 180° irányt tartalmazza (j = i és j = i + 36). '
      'Az irány síkja: ((j − 1) mod 36) + 1.')
    a('- **Elhelyezés:** a sík átmegy a (x_c, y_c, Z) ponton, ahol x_c, y_c a modell XY-befoglaló '
      'dobozának közepe, Z a Z-szint (0–100 mm, 10 mm-enként, a modell legalsó pontjától).')
    a('- **Normálvektor:** n = (sin t·cos φ, sin t·sin φ, cos t); t = 0 a vízszintes sík. '
      'Síkbeli bázis: v = (−sin φ, cos φ, 0) vízszintes, u = v × n a dőlésirány mentén.')
    a('- A síkok referenciasíkok, nem nyomtatási rétegek. Teljes táblázat: '
      '`REFERENCE_PLANES.json`.\n')
    a('## 3. GUI\n')
    a('- **Új ablak:** „Reference Plane Slicing Preview” '
      '(`versions/v2.0.11/source/core/ui/reference_plane_preview.py`).')
    a('- **Megnyitás:** a főablak oldalsávján, a Gépprofil csoport alatt: '
      '„Referenciasík-szeletelés előnézet” gomb. Átveszi a betöltött STL-t (a kijelzési '
      'mérettel), a profil nevét és max. dőlését. Önállóan: '
      '`python3 scripts/task_02_07_06b_vis_01_preview.py gui --stl modellsphere.stl`.')
    a('- **Megjelenítés:** bal oldalon 3D – a modell, az aktuális sík (sárga), a normálvektor '
      '(zöld), a metszetkontúr(ok) színesen, a szomszédos síkok halványan, szaggatottan. Jobb '
      'oldalon a metszet a sík saját (u, v) koordinátáiban, külső és lyuk kontúrokkal.')
    a('- **Vezérlők:**')
    a('  - Sík (Plane index, 1–36) és Irány (Direction index, 1–72), szinkronban: az irány '
      'kiválasztja a síkot; a sík váltásakor az irány félsíkja (1–36 / 37–72) megmarad.')
    a('  - Z-szint (0–100 mm, 10 mm-es lépés, kerekítve) és Dőlés (0–30°).')
    a('  - Kontúr / Sík / Normálvektor / Szomszédos síkok kapcsolók.')
    a('  - Léptetés módja: irány, sík, Z vagy dőlés; Előző / Következő / Lejátszás–Szünet '
      '(0,7 s).')
    a('  - Nézet alaphelyzetbe (Reset view) és Metszet exportja (PNG + JSON).')
    a('- **Állapotkijelzés:** síkindex, irány és azimut, dőlés, Z-szint, kontúrok száma, teljes '
      'kontúrhossz, üres-e, használható-e, státusz (színezve), figyelmeztetés, gépprofil.\n')
    a('## 4. Szeletelési logika (első verzió)\n')
    a('- **Modul:** `versions/v2.0.11/source/core/slicing/reference_plane_slicing.py`. Csak '
      'numpy-t használ; a gépkinematikától és a `motion_bound`-tól független.')
    a('- **Metszés:** minden csúcs előjeles távolsága d = (p − o)·n. Egy háromszöget pontosan '
      'két élén vág a sík. A vágópontot a háló éle azonosítja (rendezett csúcspár), ezért a '
      'két szomszédos háromszög ugyanazt a pontot kapja, és a kontúrok topológiailag, '
      'távolságalapú összevonás nélkül záródnak.')
    a('- **Több kontúr:** mind kirajzolódik. A beágyazási mélység (külső / lyuk) síkbeli '
      'pont-a-sokszögben teszttel készül.')
    a('- **Státuszok** (csak vizuális minősítés):')
    a('  - `DEGENERATE_SLICE`: a sík háromszöget tartalmaz, nyitott vagy nem-manifold lánc '
      'van, a sík csak érint (pont, él, gyűrű), vagy csak nulla méretű töredék keletkezett;')
    a('  - `EMPTY_SLICE`: nincs metszet (a GUI „NINCS METSZET” felirattal jelzi);')
    a('  - `MULTI_CONTOUR_SLICE`: egynél több zárt kontúr;')
    a('  - `VISIBLE_SLICE`: pontosan egy zárt kontúr.')
    a('- **Használható sík:** VISIBLE vagy MULTI_CONTOUR státusz, és a dőlés legfeljebb a '
      'profil max. dőlése (config-v1.2: 30°).\n')
    a('## 5. Ellenőrzések (`VERIFY.json`)\n')
    a('| Ellenőrzés | Eredmény |\n|---|---|')
    for k, v in ver['checks'].items():
        a(f"| {k} | {'OK' if v['pass'] else '**HIBA**'} |")
    a('')
    box = ver['checks']['box_exact_perimeter']['cases']
    a('- **Doboz (40 × 30 × 60 mm), pontos kerület:** ' + '; '.join(
        f"irány {c['direction']}, {c['tilt']:g}° → {c['actual_mm']:.9f} mm "
        f"(elvárt {c['expected_mm']:.9f})" for c in box))
    sc = ver['checks']['sphere_circumference']['cases']
    a('- **Gömb (Ø100, 960 háromszög), poliéder-kerület a körhöz képest:** ' + ', '.join(
        f"{c['ratio']:.4f}" for c in sc) + ' (a poliédermetszet a gömbön belül van, ezért ≤ 1).')
    tc = ver['checks']['torus_two_circles']
    a(f"- **Tórusz z = 12 mm:** két kör, {tc['lengths_mm'][0]:.2f} és "
      f"{tc['lengths_mm'][1]:.2f} mm (analitikusan {tc['analytic_mm'][0]:.2f} és "
      f"{tc['analytic_mm'][1]:.2f}); a belső lyuk.")
    a('- **Státuszesetek:** ' + '; '.join(f"{k}: {v['actual']}"
                                         for k, v in ver['checks']['status_cases']['cases'].items()))
    mwc = ver['checks']['main_window_change_additive']
    a(f"- **`main_window.py`:** {mwc['added_lines']} sor hozzáadva, {mwc['removed_lines']} "
      'törölve. A két VIS-01 blokk kivétele után a fájl bitre a B.0-ban zárolt változat '
      f"(`{mwc['b0_lock_sha256'][:16]}…`). A Git-index nem lehetett viszonyítási alap, mert a "
      'fájlban már a feladat előtt is voltak nem indexelt módosítások. Diff: '
      '`main_window_diff.txt`.')
    bu = ver['checks']['backend_unchanged_since_b0']
    a(f"- **A B.0-zár óta módosult forrás:** {', '.join(bu['changed_since_b0_lock']) or 'nincs'}"
      ' – mindkettő a megengedett, indokolt változások között (a gomb, ill. a B.0-teszt '
      'lazítása, 8. fejezet). A gépmodulok, a profil és a GEOM_BOUND_V2 változatlan.\n')
    a('## 6. Példák\n')
    a('8 irány (45°-onként) × 3 dőlés (0°, 15°, 30°) × 11 Z-szint modellenként '
      '(`slice_grid.csv`):\n')
    a('| Modell | Háromszög | VISIBLE | MULTI_CONTOUR | EMPTY | DEGENERATE |\n|---|---:|---:|---:|---:|---:|')
    for k, v in ex['models'].items():
        c = v['status_counts']
        a(f"| {v['description']} | {v['faces']} | {c['VISIBLE_SLICE']} | "
          f"{c['MULTI_CONTOUR_SLICE']} | {c['EMPTY_SLICE']} | {c['DEGENERATE_SLICE']} |")
    a('')
    a('- A DEGENERATE esetek a modell alsó síkján (z = 0, a sík a fenéklapon fekszik vagy a '
      'pólust érinti) és a gömb tetőpontján (z = 100) adódnak; ez az elvárt viselkedés.')
    a(f"- Kiválasztott esetek teljes kontúrral ({len(ex['selected_examples'])} db): "
      '`examples/*.json`, `*_contours.csv` (x, y, z, u, v pontok), `*.png`.')
    a('- A generált demómodellek (tórusz, két torony) STL-ként: `models/`.\n')
    a('## 7. Képernyőképek (`screenshots/`, offscreen Qt)\n')
    for sh in shots['shots']:
        d = sh['displayed']
        f = sh['files'].get('window_png') or sh['files'].get('figure_png')
        a(f"- `{Path(f).name}` – {sh['model']}: irány {d['direction']}, dőlés {d['tilt']}, "
          f"Z {d['z']} → **{d['status']}**, {d['contours']} kontúr, {d['length']}")
    a('- `main_window_with_button.png` – a főablak (config-v1.2) az új gombbal.\n')
    a('## 8. Tesztek\n')
    if tr:
        a(f"Futtatás: `scripts/run_tests.py --suite X`, könyvtár `{tr['directory']}`.\n")
        a('| Csoport | Teszt | Kilépési kód |\n|---|---|---|')
        for k, v in tr['suites'].items():
            a(f"| {k} | {v['ran']} | **{v['exit_code']}** |")
        a('')
        a(f"A forrásfa a futás alatt változatlan: **{tr['source_unchanged_during_tests']}**.")
    first = _load('TEST_RESULTS_first_run_FAILED.json')
    if first:
        a('')
        a(f"**Első futás (`{first['directory']}`):** pipeline kilépési kód "
          f"{first['suites']['pipeline']['exit_code']}, a többi 0. Az egyetlen hiba a B.0 saját "
          'tesztje volt (`test_reference_digest_reconstructs`): azt követelte, hogy a teljes '
          'forrásfa a B.0-zárolt állapotban maradjon, ami minden későbbi fejlesztéssel '
          'elbukik (itt az új VIS-01 fájlok és a `main_window.py` gombja miatt). A teszt két '
          'tartós ellenőrzésre változott: a B.0 fájlonkénti rekordja reprodukálja a '
          '`7028d1d4…` / 111 kivonatot, és a 8 feltérképezett modul bitre egyezik a B.0-zárral. '
          'A B.0 ZIP a régi változatot tartalmazza (történeti állapot). A fenti táblázat a '
          'javítás utáni, teljes újrafuttatás.')
    a('Új tesztek: `tests/test_reference_plane_slicing.py` (9 teszt, pipeline csoport) és '
      '`core/ui/test_main_window_reference_plane_preview.py` (7 teszt, gui csoport; a '
      'főablak gombját is ellenőrzi).\n')
    a('## 9. Fájlok\n')
    a('| Fájl | Szerep |\n|---|---|')
    a('| `core/slicing/reference_plane_slicing.py` | síkrendszer + metszés + státusz (új) |')
    a('| `core/ui/reference_plane_preview.py` | előnézeti ablak (új) |')
    a('| `core/ui/main_window.py` | +1 gomb és +1 metódus (additív) |')
    a('| `scripts/task_02_07_06b_vis_01_preview.py` | exportok, ellenőrzés, jelentés (új) |')
    a('| `headless_results/task_02_07_06b_vis_01/` | REFERENCE_PLANES.json, '
      'SLICE_PREVIEW_SUMMARY.json, VERIFY.json, examples/, screenshots/, models/, '
      'slice_grid.csv, TEST_RESULTS.json |')
    a('')
    a('## 10. Korlátok és következő lépés (nem indult el)\n')
    a('- A modell a saját koordinátáiban jelenik meg (alja Z = 0), nem a gép asztalán. A '
      'síkpózok nincsenek a gép kinematikájára és ütközéseire leképezve; ez a későbbi '
      'gyártási szeletelő feladata.')
    a('- A „használható” jelzés csak a metszet minőségét és a dőléshatárt nézi; nem '
      'gépészeti vagy gyártási minősítés.')
    a('- 6000 háromszög felett a 3D nézet ritkított hálót rajzol, a metszet viszont mindig a '
      'teljes hálón készül.')
    a(f"\n**Státusz: {s['status']}.** A feladat itt véget ér; végleges gyártási szeletelő "
      'nem készült.')
    return '\n'.join(L) + '\n'


def cmd_all(args):
    for f in (cmd_planes, cmd_examples, cmd_screenshots, cmd_verify):
        rc = f(args)
        if rc:
            return rc
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    g = sub.add_parser('gui')
    g.add_argument('--stl')
    g.set_defaults(func=cmd_gui)
    for name, f in (('planes', cmd_planes), ('examples', cmd_examples),
                    ('screenshots', cmd_screenshots), ('verify', cmd_verify),
                    ('tests', cmd_tests), ('report', cmd_report), ('all', cmd_all)):
        sub.add_parser(name).set_defaults(func=f)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
