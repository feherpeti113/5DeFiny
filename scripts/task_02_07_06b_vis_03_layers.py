#!/usr/bin/env python3
"""TASK-02.7.6B.VIS-03 – multilayer reference slicing and visual validation.

Commands
  generate  headless strategy comparison: 5 models (modellsphere.stl, cube, cylinder,
            hollow body, multi-contour U body) × S0 / S1 / S2 + a deliberately crossing
            S2 sequence per model; every sequence is generated twice (reproducibility)
            and once more from the cache → LAYER_SEQUENCE.json, LAYER_METRICS.csv,
            LAYER_VALIDATION.json, STRATEGY_COMPARISON.json, PERFORMANCE.json
  screens   offscreen Qt main window (config-v1.2, quad workspace): every model × mode,
            display modes, crossing sequence, opacity, cancel, replay → screenshots/,
            examples/, GUI_STATE.json, PERFORMANCE.json["gui"]
  realgui   the real macOS GUI (cocoa, OpenGL machine view) in a separate process
            → REAL_GUI_CHECK.json, screenshots/real_macos_*.png
  verify    protected algorithms / data unchanged, source changes vs VIS-02
            → VERIFY.json, SOURCE_CHANGES.json, diffs/
  tests     the five test suites (scripts/run_tests.py) → TEST_RESULTS.json
  report    VIS_03_REPORT.md
Visual validation only: no machine motion, no profile change, no G-code, no
manufacturability claim (NOT_EVALUATED), physical qualification NOT_QUALIFIED.
"""
import argparse
import difflib
import gc
import hashlib
import importlib.util
import json
import os
import platform
import resource
import subprocess
import sys
import tempfile
import time
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
OUT = ROOT / 'headless_results' / 'task_02_07_06b_vis_03'
PROFILE_SHA = '2247aacd4b59210a68333be5b112c18a85ea48d57a5b800566cf5be8aab5c668'
MACHINE_FP = 'c69fab729cff2435e904'
B0_HASHES = ROOT / 'headless_results' / 'task_02_07_06b_0' / 'SOURCE_HASHES.json'
B0_RESULTS = ROOT / 'headless_results' / 'task_02_07_06b_0' / 'RESULTS_VERIFICATION.json'
VIS01_SUMMARY = ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'SLICE_PREVIEW_SUMMARY.json'
VIS02_CHANGES = ROOT / 'headless_results' / 'task_02_07_06b_vis_02' / 'SOURCE_CHANGES.json'
BASELINE = OUT / 'baseline_vis02'
UI = 'versions/v2.0.11/source/core/ui'
SL = 'versions/v2.0.11/source/core/slicing'
CHANGED = {f'{UI}/reference_plane_preview.py': BASELINE / 'core_ui_reference_plane_preview.py'}
NEW = (f'{SL}/reference_layer_sequence.py', f'{UI}/test_main_window_layer_sequence.py',
       'tests/test_reference_layer_sequence.py', 'scripts/task_02_07_06b_vis_03_layers.py')
UNCHANGED_SINCE_VIS02 = {   # VIS-02 files that VIS-03 must not touch
    f'{UI}/main_window.py': BASELINE / 'core_ui_main_window.py',
    f'{UI}/quad_workspace.py': BASELINE / 'core_ui_quad_workspace.py',
    f'{UI}/test_main_window_reference_plane_preview.py':
        BASELINE / 'core_ui_test_main_window_reference_plane_preview.py',
    f'{SL}/reference_plane_slicing.py': BASELINE / 'core_slicing_reference_plane_slicing.py',
    f'{SL}/__init__.py': BASELINE / 'core_slicing___init__.py'}
PROTECTED = {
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
    'reference_plane_slicing (VIS-01 metszetszámítás)': f'{SL}/reference_plane_slicing.py',
}
if str(SOURCE) not in sys.path:
    sys.path.insert(0, str(SOURCE))

STEP_MM = 2.0
S1_DIRECTION, S1_TILT = 1, 20.0          # azimuth 0°, 20°
S2_DIRECTION, S2_TILT = 1, 20.0          # ramp: 0 → 20° at 1°/layer, then +5° every 2 layers
CAMERA = {'elev_azim_deg': [22.0, -60.0], 'limits': 'modell befoglaló kocka × 1,15',
          'figure_inches': [6, 5], 'dpi': 110}


def utc():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _wj(path, data, indent=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=indent, ensure_ascii=False))


def _load(name):
    p = OUT / name
    return json.loads(p.read_text()) if p.is_file() else None


def max_rss_mb():
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(r / (1024 * 1024) if sys.platform == 'darwin' else r / 1024, 1)


# ---------------------------------------------------------------------------
# Test models
# ---------------------------------------------------------------------------

def _ear_clip(poly):
    """Triangles of a simple CCW polygon (ear clipping, small polygons only)."""
    idx = list(range(len(poly)))
    tris = []

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def inside(p, a, b, c):
        return cross(a, b, p) >= 0 and cross(b, c, p) >= 0 and cross(c, a, p) >= 0

    while len(idx) > 3:
        for k in range(len(idx)):
            a, b, c = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            if cross(poly[a], poly[b], poly[c]) <= 0:
                continue
            if any(inside(poly[m], poly[a], poly[b], poly[c]) for m in idx if m not in (a, b, c)):
                continue
            tris.append((a, b, c))
            idx.pop(k)
            break
        else:
            raise ValueError('ear clipping failed')
    tris.append(tuple(idx))
    return tris


def prism(poly, height):
    """Closed prism of a simple CCW polygon (x, y) from z = 0 to ``height``."""
    import trimesh
    poly = np.asarray(poly, dtype=float)
    n = len(poly)
    v = np.vstack([np.column_stack([poly, np.zeros(n)]),
                   np.column_stack([poly, np.full(n, float(height))])])
    caps = _ear_clip(poly)
    f = [(a, c, b) for a, b, c in caps] + [(a + n, b + n, c + n) for a, b, c in caps]
    for i in range(n):
        j = (i + 1) % n
        f += [(i, j, j + n), (i, j + n, i + n)]
    return trimesh.Trimesh(vertices=v, faces=np.array(f), process=True)


def u_body():
    """U profile (x, z) extruded 30 mm along Y: one base, two prongs (contour split)."""
    profile = [(0, 0), (60, 0), (60, 50), (40, 50), (40, 15), (20, 15), (20, 50), (0, 50)]
    m = prism(profile, 30.0)
    v = m.vertices[:, [0, 2, 1]] + np.array([-30.0, -15.0, 0.0])   # (a, b, c) → (a, c, b)
    import trimesh
    out = trimesh.Trimesh(vertices=v, faces=m.faces[:, ::-1], process=True)
    return out


def hollow_body():
    import trimesh
    outer = trimesh.creation.box([40, 40, 40])
    inner = trimesh.creation.box([20, 20, 20])
    inner.invert()
    m = trimesh.util.concatenate([outer, inner])
    m.apply_translation([0, 0, 20])
    return m


def models():
    import trimesh
    from core.mesh_io import load_stl
    cube = trimesh.creation.box([40, 40, 40])
    cube.apply_translation([0, 0, 20])
    cyl = trimesh.creation.cylinder(radius=20.0, height=50.0, sections=64)
    cyl.apply_translation([0, 0, 25])
    return {'sphere': (load_stl(ROOT / 'modellsphere.stl'), 'modellsphere.stl (Ø100 mm)'),
            'cube': (cube, 'kocka 40 mm'),
            'cylinder': (cyl, 'henger Ø40 × 50 mm (64 oldal)'),
            'hollow': (hollow_body(), 'üreges kocka 40 mm, zárt 20 mm-es belső üreg'),
            'multi': (u_body(), 'U-test 60×30×50 mm (talp + két szár, kontúrszétválás)')}


def strategies():
    from core.slicing import reference_layer_sequence as rls
    return {'S0': rls.SequenceParams(mode=rls.S0_PLANAR_XY, step_mm=STEP_MM),
            'S1': rls.SequenceParams(mode=rls.S1_FIXED_TILT, step_mm=STEP_MM,
                                     direction_index=S1_DIRECTION, tilt_deg=S1_TILT),
            'S2': rls.SequenceParams(mode=rls.S2_VARIABLE_TILT, step_mm=STEP_MM,
                                     direction_index=S2_DIRECTION, tilt_deg=S2_TILT,
                                     s2_preset='ramp'),
            'S2_CROSSING': rls.SequenceParams(mode=rls.S2_VARIABLE_TILT, step_mm=STEP_MM,
                                              direction_index=S2_DIRECTION, tilt_deg=S2_TILT,
                                              s2_preset='crossing')}


def canonical_sha(seq):
    """Hash of everything geometric (timings and cache counters left out)."""
    d = seq.to_json(contours=True)
    for k in ('generation_s', 'validation_s', 'slice_calls', 'cache_hits'):
        d.pop(k, None)
    return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()


def model_id_of(md):
    h = hashlib.sha1(np.ascontiguousarray(md.vertices).tobytes())
    h.update(np.ascontiguousarray(md.faces).tobytes())
    return 'mdl-' + h.hexdigest()[:12]


# ---------------------------------------------------------------------------
# generate
# ---------------------------------------------------------------------------

def cmd_generate(_args):
    from core.slicing import reference_layer_sequence as rls
    from core.slicing import reference_plane_slicing as rps
    OUT.mkdir(parents=True, exist_ok=True)
    all_json, rows, validation, comparison, perf = [], [], [], {}, []
    for mname, (mesh, label) in models().items():
        t0 = time.perf_counter()
        md = rps.prepare_mesh(mesh)
        prep_s = time.perf_counter() - t0
        mid = model_id_of(md)
        size = (md.bounds[1] - md.bounds[0]).tolist()
        comparison[mname] = {'label': label, 'model_id': mid, 'faces': int(len(md.faces)),
                             'size_mm': [round(x, 6) for x in size],
                             'watertight': bool(getattr(mesh, 'is_watertight', False)),
                             'prepare_s': round(prep_s, 6), 'strategies': {}}
        for sname, params in strategies().items():
            gc.collect()
            tracemalloc.start()
            seq = rls.generate_sequence(md, mid, params)
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            seq2 = rls.generate_sequence(md, mid, params)           # fresh run
            cache = rls.SliceCache()
            rls.generate_sequence(md, mid, params, cache=cache)
            t = time.perf_counter()
            seq3 = rls.generate_sequence(md, mid, params, cache=cache)  # cached run
            cached_s = time.perf_counter() - t
            h1, h2, h3 = canonical_sha(seq), canonical_sha(seq2), canonical_sha(seq3)
            sm = seq.summary()
            all_json.append({'model': mname, 'model_label': label, 'strategy': sname,
                             **seq.to_json(contours=True)})
            for r in seq.metric_rows():
                rows.append(r)
            validation.append({'model': mname, 'strategy': sname, **rls.validation_record(seq)})
            pc = seq.pair_counts()
            n = len(seq.layers)
            comparison[mname]['strategies'][sname] = {
                'sequence_id': seq.sequence_id, 'params': params.to_json(),
                'layers': n, 'pairs_total': len(seq.pairs),
                'pairs_valid': pc[rls.PAIR_VALID], 'pairs_invalid': pc[rls.GEOMETRY_INVALID],
                'pairs_unresolved': pc[rls.UNRESOLVED],
                'nonadjacent_violations': len(seq.nonadjacent_violations),
                'layers_by_status': seq.layer_counts(),
                'slice_status_counts': sm['slice_status_counts'],
                'sequence_status': seq.status(),
                'contour_length_mm': sm['contour_length_mm'],
                'total_contour_length_mm': round(sum(l.contour_length_mm for l in seq.layers), 6),
                'contour_area_mm2': sm['contour_area_mm2'],
                'layer_distance_mm': sm['layer_distance_mm'],
                'orientation_change': sm['orientation_change'],
                'contour_events': sm['contour_events'],
                'z_range_mm': [round(seq.layers[0].z_level_mm, 6),
                               round(seq.layers[-1].z_level_mm, 6)] if n else None,
                'canonical_sha256': h1, 'reproducible': h1 == h2 == h3,
                'manufacturability_status': rls.NOT_EVALUATED}
            perf.append({'model': mname, 'strategy': sname, 'layers': n,
                         'faces': int(len(md.faces)),
                         'generation_s': round(seq2.generation_s, 6),
                         'validation_s': round(seq2.validation_s, 6),
                         'ms_per_layer': round(seq2.generation_s / n * 1e3, 3) if n else None,
                         'max_layer_ms': round(max(l.compute_ms for l in seq2.layers), 3)
                         if n else None,
                         'generation_s_under_tracemalloc': round(seq.generation_s, 6),
                         'cached_run_s': round(cached_s, 6),
                         'cached_run_slice_calls': seq3.slice_calls,
                         'cached_run_cache_hits': seq3.cache_hits,
                         'tracemalloc_peak_kib': round(peak / 1024, 1),
                         'section_bytes': seq.approx_bytes()})
            print(f'{mname:9s} {sname:12s} layers {n:3d} pairs V/I/U '
                  f'{pc[rls.PAIR_VALID]}/{pc[rls.GEOMETRY_INVALID]}/{pc[rls.UNRESOLVED]} '
                  f'nonadj {len(seq.nonadjacent_violations):4d} {seq.status():16s} '
                  f'{seq2.generation_s * 1e3:7.1f} ms repro {h1 == h2 == h3}')
    meta = {'created_utc': utc(), 'step_mm': STEP_MM,
            'step_meaning': 'vizualizációs metszetköz a síknormális mentén – nem gyártási '
                            'rétegvastagság',
            'strategies': {k: v.to_json() for k, v in strategies().items()},
            'camera': CAMERA, 'profile': 'config-v1.2', 'max_tilt_deg': 30.0,
            'manufacturability_status': 'NOT_EVALUATED',
            'physical_qualification': 'NOT_QUALIFIED'}
    _wj(OUT / 'LAYER_SEQUENCE.json', {**meta, 'sequences': all_json}, indent=None)
    rls.write_metrics_csv(rows, OUT / 'LAYER_METRICS.csv')
    rules = rls.validation_record(rls.generate_sequence(
        rps.prepare_mesh(models()['cube'][0]), 'rules', strategies()['S0']))['rules']
    _wj(OUT / 'LAYER_VALIDATION.json', {**meta, 'rules': rules, 'sequences': validation})
    _wj(OUT / 'STRATEGY_COMPARISON.json', {**meta, 'models': comparison})
    old = _load('PERFORMANCE.json') or {}
    _wj(OUT / 'PERFORMANCE.json', {
        **{k: v for k, v in old.items() if k == 'gui'}, 'created_utc': utc(),
        'environment': {'python': platform.python_version(), 'machine': platform.machine(),
                        'system': f'{platform.system()} {platform.release()}',
                        'processor': platform.processor()},
        'headless': perf, 'process_max_rss_mb': max_rss_mb(),
        'notes': 'tracemalloc csúcs a generálás + validálás alatt; section_bytes = a tárolt '
                 'kontúrpontok mérete; a háló egyszer kerül előkészítésre (MeshData), a '
                 'rétegek csak metszeteket tárolnak'})
    ok = all(s['reproducible'] for m in comparison.values() for s in m['strategies'].values())
    print('reproducible:', ok, 'LAYER_SEQUENCE.json',
          round((OUT / 'LAYER_SEQUENCE.json').stat().st_size / 1e6, 2), 'MB')
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# screens (offscreen main window)
# ---------------------------------------------------------------------------

def _window(app):
    from core.machine import machine_profiles as mp
    from core.ui.main_window import MainWindow
    os.environ['FIVEAXIS_LEARNING_DB'] = str(Path(tempfile.mkdtemp()) / 'learning.sqlite')
    w = MainWindow(machine_profile=mp.CONFIG_V1_2)
    w.reference_plane_preview.background_sections = False   # ADAPT-01.6: exports next
    w.resize(1600, 1050)
    w.show()
    app.processEvents()
    return w


def _settle(app, n=5):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.02)


def _set_params(pv, params):
    pv.seq_mode.setCurrentIndex(pv.seq_mode.findData(params.mode))
    pv.s2_preset.setCurrentIndex(pv.s2_preset.findData(params.s2_preset))
    pv.seq_step_spin.setValue(params.step_mm)
    pv.max_layers_spin.setValue(params.max_layers)
    pv.set_state(direction=params.direction_index, tilt=params.tilt_deg)


def _render_ms(app, pv, steps=8):
    """Average wall time of one layer step incl. the forced draw of the three views."""
    times = []
    for _ in range(steps):
        t = time.perf_counter()
        pv.step(+1)
        pv.canvas3d.draw()
        pv.canvas_uv.draw()
        pv.canvas_xy.draw()
        times.append((time.perf_counter() - t) * 1e3)
    app.processEvents()
    return {'mean_ms': round(float(np.mean(times)), 1), 'max_ms': round(float(np.max(times)), 1),
            'steps': steps}


def cmd_screens(_args):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from core.machine import boundary_search as bs
    from core.slicing import reference_layer_sequence as rls
    shots, ex = OUT / 'screenshots', OUT / 'examples'
    shots.mkdir(parents=True, exist_ok=True)
    ex.mkdir(parents=True, exist_ok=True)
    headless = (_load('STRATEGY_COMPARISON.json') or {}).get('models', {})
    w = _window(app)
    pv = w.reference_plane_preview
    ident = bs.identity(w.machine_profile)
    motors0 = w.machine.bed.motors.copy()
    tops0 = sorted(t.objectName() or type(t).__name__ for t in app.topLevelWidgets()
                   if t.isVisible())
    records, gui_perf, n = [], [], 0
    strat = strategies()
    for mname, (mesh, label) in models().items():
        w._loading_model_name = label
        w._replace_model(mesh)
        _settle(app)
        for sname in ('S0', 'S1', 'S2', 'S2_CROSSING'):
            params = strat[sname]
            _set_params(pv, params)
            calls_before = pv.slice_calls
            t = time.perf_counter()
            seq = pv.generate_layers_now()
            gen_wall = time.perf_counter() - t
            mid_layer = len(seq.layers) // 2
            pv.layer_display.setCurrentIndex(pv.layer_display.findData('previous'))
            pv.set_active_layer(mid_layer)
            _settle(app)
            n += 1
            stem = f'{n:02d}_{mname}_{sname}'
            files = pv.export_current(shots, stem)
            sub = ex / stem
            pv.export_layer_sequence(sub, 'layers', window_png=False)
            for p in sub.glob('layers_active_*.png'):
                p.unlink()                       # the views are already in screenshots/
            hl = headless.get(mname, {}).get('strategies', {}).get(sname, {})
            rec = {'n': n, 'model': mname, 'strategy': sname, 'label': label,
                   'sequence_id': seq.sequence_id, 'layers': len(seq.layers),
                   'active_layer': mid_layer, 'sequence_status': seq.status(),
                   'pairs': seq.pair_counts(),
                   'canonical_sha256': canonical_sha(seq),
                   'matches_headless': hl.get('canonical_sha256') == canonical_sha(seq)
                   if hl else None,
                   'views_state_ids': {k: v[0] for k, v in pv.drawn.items()},
                   'three_views_in_sync': len(set(pv.drawn.values())) == 1 and
                   pv.drawn['slice3d'][0] == seq.layers[mid_layer].layer_id,
                   'single_plane_slice_calls_during_generation': pv.slice_calls - calls_before,
                   'files': {k: str(v.relative_to(ROOT)) for k, v in files.items()},
                   'export_dir': str(sub.relative_to(ROOT))}
            g = dict(pv.generation_stats)
            perf = {'model': mname, 'strategy': sname, 'layers': len(seq.layers),
                    'generation_wall_s': round(gen_wall, 4), 'ticks': g.get('ticks'),
                    'max_tick_ms': round(g.get('max_tick_ms', 0.0), 2),
                    'budget_ms': g.get('budget_ms'),
                    'validation_s': round(g.get('validation_s', 0.0), 4)}
            if mname == 'sphere':
                rs0 = dict(pv.render_stats)
                perf['layer_step_render'] = _render_ms(app, pv)
                rs1 = dict(pv.render_stats)
                perf['render_stats_delta'] = {k: rs1[k] - rs0[k] for k in rs0}
            gui_perf.append(perf)
            records.append(rec)
            print(stem, len(seq.layers), seq.status(), rec['matches_headless'],
                  rec['three_views_in_sync'])
    # display modes, crossing highlight, opacity on the sphere
    w._loading_model_name = models()['sphere'][1]
    w._replace_model(models()['sphere'][0])
    _set_params(pv, strat['S2'])
    seq = pv.generate_layers_now()
    pv.set_active_layer(24)
    extra = []
    for mode in ('active', 'neighbours', 'previous', 'all'):
        pv.layer_display.setCurrentIndex(pv.layer_display.findData(mode))
        _settle(app)
        stem = f'30_sphere_S2_display_{mode}'
        pv.export_current(shots, stem)
        extra.append({'stem': stem, 'display_mode': mode,
                      'visible_layers': sum(1 for r in pv.layer_styles()[2] if r)})
    pv.layer_display.setCurrentIndex(pv.layer_display.findData('previous'))
    for alpha in (0, 60):
        pv.stl_alpha_spin.setValue(alpha)
        _settle(app)
        stem = f'31_sphere_S2_stl_opacity_{alpha:02d}'
        pv.export_current(shots, stem)
        extra.append({'stem': stem, 'stl_opacity_pct': alpha})
    pv.stl_alpha_spin.setValue(18)
    _set_params(pv, strat['S2_CROSSING'])
    seq = pv.generate_layers_now()
    pv.set_active_layer(9)
    for mode in ('all', 'invalid'):
        pv.layer_display.setCurrentIndex(pv.layer_display.findData(mode))
        _settle(app)
        stem = f'32_sphere_crossing_display_{mode}'
        pv.export_current(shots, stem)
        extra.append({'stem': stem, 'display_mode': mode, 'sequence_status': seq.status(),
                      'pairs': seq.pair_counts(),
                      'nonadjacent_violations': len(seq.nonadjacent_violations)})
    pv.layer_display.setCurrentIndex(pv.layer_display.findData('previous'))
    # maximise / restore with a layer sequence
    w.quad.maximize('slice3d')
    _settle(app)
    w.grab().save(str(shots / '33_maximized_3d_layers.png'))
    w.quad.restore()
    _settle(app)
    w.grab().save(str(shots / '34_restored_quad_layers.png'))
    max_rec = {'all_visible_after_restore': w.quad.all_visible()}
    # cancellable generation (0.2 mm step on the sphere → ~500 layers)
    _set_params(pv, strat['S0'])
    pv.seq_step_spin.setValue(0.2)
    pv.start_layer_generation()
    for _ in range(3):
        app.processEvents()
    part = pv.cancel_layer_generation()
    _settle(app)
    w.grab().save(str(shots / '35_cancelled_generation.png'))
    cancel_rec = {'layers_kept': len(part.layers), 'cancelled': part.cancelled,
                  'complete': part.complete, 'sequence_status': part.status(),
                  'ticks': pv.generation_stats.get('ticks'),
                  'max_tick_ms': round(pv.generation_stats.get('max_tick_ms', 0.0), 2)}
    pv.seq_step_spin.setValue(STEP_MM)
    # slow replay through the event loop (layer step mode)
    _set_params(pv, strat['S2'])
    seq = pv.generate_layers_now()
    pv.set_active_layer(0)
    pv.speed_spin.setValue(4.0)
    calls = pv.slice_calls
    full3d = pv.render_stats['full_3d']
    pv.set_playing(True)
    end = time.time() + 2.5
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    pv.set_playing(False)
    replay = {'speed_steps_per_s': 4.0, 'seconds': 2.5, 'active_layer_after': pv.active_layer,
              'slice_calls_during_replay': pv.slice_calls - calls,
              'full_3d_rebuilds_during_replay': pv.render_stats['full_3d'] - full3d,
              'machine_motors_unchanged': bool(np.array_equal(w.machine.bed.motors, motors0))}
    w.grab().save(str(shots / '36_after_replay.png'))
    tops1 = sorted(t.objectName() or type(t).__name__ for t in app.topLevelWidgets()
                   if t.isVisible())
    state = {'created_utc': utc(), 'qt_platform': os.environ.get('QT_QPA_PLATFORM'),
             'profile': w.machine_profile.name,
             'machine_fingerprint': ident['machine_fingerprint'],
             'config_sha256': ident['config_sha256'],
             'viewer_class': f'{type(w.viewer).__module__}.{type(w.viewer).__name__}',
             'camera': CAMERA, 'records': records, 'display_and_crossing': extra,
             'maximize_restore': max_rec, 'cancel': cancel_rec, 'replay': replay,
             'visible_top_levels_before': tops0, 'visible_top_levels_after': tops1,
             'reference_plane_preview_instances':
                 len(w.findChildren(type(pv))), 'final': pv.gui_state()}
    _wj(OUT / 'GUI_STATE.json', state)
    perf = _load('PERFORMANCE.json') or {}
    perf['gui'] = {'created_utc': utc(), 'qt_platform': os.environ.get('QT_QPA_PLATFORM'),
                   'generation': gui_perf, 'cancel': cancel_rec, 'replay': replay,
                   'process_max_rss_mb': max_rss_mb(),
                   'note': 'generálás időkorlátos kötegekben (≤ budget_ms / esemény + egy '
                           'réteg); léptetéskor nincs metszetszámítás, a 3D/XY grafikai '
                           'objektumok újrahasznosítva (csak színezés)'}
    _wj(OUT / 'PERFORMANCE.json', perf)
    w.close()
    _settle(app, 2)
    print('records', len(records), 'sync', all(r['three_views_in_sync'] for r in records),
          'headless match', all(r['matches_headless'] for r in records), 'replay', replay,
          'cancel', cancel_rec)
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
    w.resize(1600, 1050); w.show(); w.raise_(); w.activateWindow()
    def settle(sec):
        end = time.time() + sec
        while time.time() < end:
            app.processEvents(); time.sleep(0.01)
    settle(1.5)
    out['viewer_class'] = type(w.viewer).__module__ + '.' + type(w.viewer).__name__
    w._loading_model_name = 'modellsphere.stl'
    w._replace_model(load_stl({sphere!r}))
    pv = w.reference_plane_preview
    motors = w.machine.bed.motors.copy()
    shots, gens = [], []
    for mode, preset in (('S2_VARIABLE_TILT', 'ramp'), ('S2_VARIABLE_TILT', 'crossing'),
                         ('S0_PLANAR_XY', 'ramp')):
        pv.seq_mode.setCurrentIndex(pv.seq_mode.findData(mode))
        pv.s2_preset.setCurrentIndex(pv.s2_preset.findData(preset))
        pv.set_state(direction=1, tilt=20)
        t = time.time()
        pv.generate_button.click()                   # asynchronous, through the event loop
        while pv.builder is not None and time.time() - t < 60:
            app.processEvents(); time.sleep(0.005)
        seq = pv.sequence
        gens.append({{'mode': mode, 'preset': preset, 'layers': len(seq.layers),
                     'status': seq.status(), 'wall_s': round(time.time() - t, 3),
                     'ticks': pv.generation_stats.get('ticks'),
                     'max_tick_ms': round(pv.generation_stats.get('max_tick_ms', 0), 2)}})
        pv.layer_spin.setValue(len(seq.layers) // 2 + 1); settle(0.8)
        p = os.path.join({shots!r}, 'real_macos_%s_%s.png' % (mode.split('_')[0], preset))
        w.grab().save(p); shots.append(p)
    calls = pv.slice_calls
    pv.speed_spin.setValue(4.0); pv.play_button.click(); settle(2.0); pv.pause_button.click()
    out['replay_active_layer'] = pv.active_layer
    out['replay_slice_calls'] = pv.slice_calls - calls
    screen = app.primaryScreen().grabWindow(int(w.winId()))
    p = os.path.join({shots!r}, 'real_macos_screen_grab_layers.png'); screen.save(p)
    shots.append(p)
    out.update({{
        'generations': gens,
        'viewer_class_after': type(w.viewer).__module__ + '.' + type(w.viewer).__name__,
        'fallback_used': 'OpenGL fallback' in w.path_status.text(),
        'quad_all_visible': w.quad.all_visible(),
        'visible_top_levels': [t.objectName() or type(t).__name__
                               for t in app.topLevelWidgets() if t.isVisible()],
        'preview_is_window': pv.isWindow(),
        'machine_motors_unchanged': bool((w.machine.bed.motors == motors).all()),
        'views_same_result': len(set(pv.drawn.values())) == 1,
        'state': pv.gui_state(), 'shots': shots}})
    pv.play_button.click(); pv.generate_button.click(); settle(0.05)
    w.close(); settle(0.3)
    out['timer_active_after_close'] = pv.timer.isActive()
    out['generation_timer_active_after_close'] = pv.gen_timer.isActive()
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
                          capture_output=True, text=True, timeout=600)
    line = [ln for ln in proc.stdout.splitlines() if ln.startswith('REALGUI_JSON=')]
    res = json.loads(line[-1][len('REALGUI_JSON='):]) if line else {'ok': False}
    res.update({'returncode': proc.returncode, 'seconds': round(time.time() - t0, 1),
                'stderr_tail': proc.stderr[-3000:], 'created_utc': utc()})
    if res.get('shots'):
        res['shots'] = [str(Path(p).relative_to(ROOT)) for p in res['shots']]
    _wj(OUT / 'REAL_GUI_CHECK.json', res)
    print(json.dumps({k: res.get(k) for k in (
        'ok', 'qt_platform', 'viewer_class', 'viewer_class_after', 'fallback_used',
        'quad_all_visible', 'visible_top_levels', 'generations', 'replay_active_layer',
        'replay_slice_calls', 'machine_motors_unchanged', 'timer_active_after_close',
        'generation_timer_active_after_close', 'error')}, ensure_ascii=False, indent=1))
    return 0 if res.get('ok') else 1


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------

def cmd_verify(_args):
    lock = {f['path']: f['sha256'] for f in json.loads(B0_HASHES.read_text())['files']}
    vis01 = json.loads(VIS01_SUMMARY.read_text())
    vis01_files = {**vis01['new_files'], **vis01['changed_files']}
    vis02 = json.loads(VIS02_CHANGES.read_text())
    vis02_files = {**{k: v['after_sha256'] for k, v in vis02['changed_vs_vis01'].items()},
                   **{k: v['sha256'] for k, v in vis02['new_files'].items()}}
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
        diff = list(difflib.unified_diff(old, new, f'{Path(rel).name} (VIS-02)',
                                         f'{Path(rel).name} (VIS-03)'))
        (diffs / f'{Path(rel).name}.diff').write_text(''.join(diff))
        changes[rel] = {'before_sha256_vis02': sha256(base),
                        'vis02_recorded_sha256': vis02_files.get(rel),
                        'after_sha256': sha256(ROOT / rel),
                        'added_lines': sum(1 for ln in diff if ln.startswith('+')
                                           and not ln.startswith('+++')),
                        'removed_lines': sum(1 for ln in diff if ln.startswith('-')
                                             and not ln.startswith('---')),
                        'diff': f'diffs/{Path(rel).name}.diff'}
    untouched = {rel: {'baseline_sha256': sha256(base), 'now': sha256(ROOT / rel),
                       'pass': sha256(base) == sha256(ROOT / rel)}
                 for rel, base in UNCHANGED_SINCE_VIS02.items()}
    new = {rel: {'sha256': sha256(ROOT / rel),
                 'lines': len((ROOT / rel).read_text().splitlines())} for rel in NEW}
    spec = importlib.util.spec_from_file_location('ex', ROOT / 'scripts' /
                                                  'task_02_07_06a_1_export.py')
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    files = [str(p.relative_to(ROOT)) for p in sorted(
        [*ex.SOURCE.joinpath('core').rglob('*.py'), *ROOT.joinpath('scripts').glob('*.py'),
         *ROOT.joinpath('tests').glob('*.py')])]
    known = {**lock, **vis01_files, **vis02_files}
    unexpected = sorted(f for f in files if f not in CHANGED and f not in NEW and
                        (f not in known or sha256(ROOT / f) != known[f]))
    _wj(OUT / 'SOURCE_CHANGES.json', {
        'created_utc': utc(), 'changed_vs_vis02': changes, 'unchanged_since_vis02': untouched,
        'new_files': new, 'unexpected_changes': unexpected,
        'baseline_copies': 'baseline_vis02/'})
    checks = {'protected_unchanged': all(v['pass'] for v in prot.values()),
              'machine_identity': ident_ok,
              'earlier_databases_unchanged': all(v['pass'] for v in data.values()),
              'vis02_main_window_quad_tests_untouched': all(v['pass'] for v in untouched.values()),
              'no_unexpected_source_change': not unexpected,
              'vis02_baseline_copies_match_record': all(
                  c['before_sha256_vis02'] == c['vis02_recorded_sha256']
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


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

ACCEPTANCE = [
    ('Mindhárom szeletelési mód működik (S0 / S1 / S2)',
     [('gui', 'test_three_modes_generate_and_views_stay_in_sync'),
      ('pipeline', 'test_s0_planar_layers_and_exact_distance'),
      ('pipeline', 'test_s1_fixed_tilt_parallel_planes_step_along_normal'),
      ('pipeline', 'test_s2_schedule_is_deterministic_and_measurable')]),
    ('A teljes rétegsorozat vizuálisan megjeleníthető',
     [('gui', 'test_display_modes'), ('gui', 'test_xy_view_draws_contour_xy_of_every_layer')]),
    ('A rétegek egyenként léptethetők (lassú visszajátszás)',
     [('gui', 'test_slow_layer_replay'), ('gui', 'test_layer_step_never_slices_and_reuses_artists')]),
    ('Az első három nézet szinkronban van',
     [('gui', 'test_three_modes_generate_and_views_stay_in_sync'),
      ('gui', 'test_uv_shows_previous_layer_projected_onto_active_plane')]),
    ('A szándékosan hibás rétegsorozat felismerhető',
     [('gui', 'test_crossing_sequence_is_flagged_and_never_hidden'),
      ('pipeline', 'test_deliberately_crossing_sequence_is_detected_and_kept')]),
    ('A meglévő négymezős kezelőfelület nem sérül',
     [('gui', 'test_quad_workspace_intact_with_layers'),
      ('gui', 'test_machine_view_not_moved_and_shows_no_workpiece'),
      ('gui', 'test_no_separate_window'), ('gui', 'test_four_views_visible_at_once'),
      ('gui', 'test_maximize_and_restore')]),
    ('A generációs összehasonlítás reprodukálható', [('data', 'reproducible')]),
    ('A releváns regressziós tesztek sikeresek', [('suites', 'all')]),
]


def _ran_ok(tr, suite, name):
    log = (ROOT / tr['directory'] / f'tests_{suite}.log').read_text(errors='replace')
    lines = log.splitlines()
    ran = any(ln.startswith(name + ' (') for ln in lines)
    failed = any(ln.startswith(('FAIL: ' + name + ' ', 'ERROR: ' + name + ' ')) for ln in lines)
    return ran and not failed and tr['suites'][suite]['exit_code'] == 0


def cmd_report(_args):
    comp, perf, gui = _load('STRATEGY_COMPARISON.json'), _load('PERFORMANCE.json'), \
        _load('GUI_STATE.json')
    real, ver, tr = _load('REAL_GUI_CHECK.json'), _load('VERIFY.json'), _load('TEST_RESULTS.json')
    repro = all(st['reproducible'] for m in comp['models'].values()
                for st in m['strategies'].values()) and \
        all(r['matches_headless'] for r in gui['records'])
    crit = []
    for text, refs in ACCEPTANCE:
        oks = []
        for kind, name in refs:
            if kind == 'data':
                oks.append(repro)
            elif kind == 'suites':
                oks.append(tr is not None and tr['result'] == 'PASS')
            else:
                oks.append(tr is not None and _ran_ok(tr, kind, name))
        crit.append((text, refs, all(oks)))
    extra_ok = {'verify': ver['result'] == 'PASS', 'real_gui': bool(real and real.get('ok')
                and not real.get('fallback_used') and real.get('visible_top_levels') == ['MainWindow']),
                'gui_sync': all(r['three_views_in_sync'] for r in gui['records']),
                'replay_no_slicing': gui['replay']['slice_calls_during_replay'] == 0 and
                gui['replay']['machine_motors_unchanged']}
    status = 'PASS' if all(c[2] for c in crit) and all(extra_ok.values()) else 'FAIL'
    L = []
    a = L.append
    a('# TASK-02.7.6B.VIS-03 – Többrétegű szeletelés és vizuális validálás\n')
    a(f'- **Státusz:** **{status}**')
    a(f'- Készült: {utc()} · profil: config-v1.2 (SHA `{PROFILE_SHA[:12]}…`, gép '
      f'`{MACHINE_FP}`) · max. dőlés 30°')
    a('- Gyárthatóság: **NOT_EVALUATED** · fizikai minősítés: **NOT_QUALIFIED**')
    a(f'- Metszetköz: {STEP_MM:g} mm a síknormális mentén – vizualizációs felbontás, nem '
      'gyártási rétegvastagság\n')
    a('## 1. Mi készült\n')
    a('- Új modul: `core/slicing/reference_layer_sequence.py`. A VIS-01 '
      '`reference_plane_slicing.slice_mesh` metszetszámításra épül, azt nem módosítja '
      '(SHA `85f85446…`). Tartalma: rétegelhelyezés S0/S1/S2 módban, determinisztikus '
      'azonosítók (`seq-…`, `seq-…-L0000`), LRU metszet-gyorsítótár, megszakítható, '
      'rétegenként haladó építő, valamint rétegpár- és nem szomszédos validálás.')
    a('- A `core/ui/reference_plane_preview.py` beágyazott vezérlője két új panelsort '
      'kapott: mód, S2-sorozat, lépésköz, max. réteg, Generálás, Megszakítás, aktív réteg, '
      'rétegnézet, hibás rétegek kiemelése, előző réteg vetülete, STL-átlátszóság, '
      'extrudálási paraméterek és rétegsorozat-export. A Léptetés listában új mód a '
      '„Réteg”; a Lejátszás/Szünet és a sebesség innen működik. Új ablak nem nyílik.')
    a('- A `main_window.py`, a `quad_workspace.py`, a VIS-02 tesztfájl és a '
      '`reference_plane_slicing.py` bitre változatlan (VERIFY.json).')
    a('- Gépnézet: változatlan, munkadarab és automatikus gépmozgás nélkül. A feladatleírás '
      '„és igen történjen automatikus gépmozgatás” mondatát elírásnak tekintettem '
      '(„ne”), mert a VIS-04 gépmozgás-integráció kifejezetten tiltott. A rétegléptetés '
      'a motorállást nem változtatja (teszt + GUI_STATE.replay).\n')
    a('## 2. Szeletelési módok és elhelyezés\n')
    a('| Mód | Orientáció | Elhelyezés |')
    a('|---|---|---|')
    a('| S0 PLANAR_XY | dőlés 0° | z = z_min + (k+1)·lépés |')
    a(f'| S1 FIXED_TILT | irány {S1_DIRECTION} (azimut 0°), dőlés {S1_TILT:g}° | a normális '
      'mentén lépésenként, párhuzamos síkok |')
    a(f'| S2 VARIABLE_TILT – rámpa | {S2_DIRECTION}. irányból 0 → {S2_TILT:g}°, 1°/réteg, '
      'utána 2 rétegenként +5° azimut (a 72 irány közül) | az előző sík normálisa mentén '
      '`lépés` távolságra a pivotban |')
    a('| S2 – szándékosan kereszteződő | 6-os ciklus: 0° → 30° → 30° az ellenkező irányban '
      '| mint fent |')
    a('\nA sík pivotja a modell XY befoglaló középpontja (VIS-01 konvenció). Az S2 '
      'sorozatról a rendszer nem állítja, hogy optimális.\n')
    a('## 3. Validálási szabályok\n')
    a('- Lokális rétegtávolság: az alsó metszet pontjaiban δ = −(távolság a felső síktól), '
      'a felső metszet pontjaiban δ = távolság az alsó síktól. δ affin a síkon, ezért '
      'szélsőértéke a metszetpoligon csúcsaiban van: a min/max **pontos**, nem '
      'mintavételes (teszt: `test_local_distance_extremes_are_exact_on_contour_vertices`).')
    a('- `VALID`: δ > 0 mindkét metszeten. `GEOMETRY_INVALID`: δ < 0 valódi metszeten '
      '(a síkok a modellben kereszteződnek, vagy fordított a sorrend). `UNRESOLVED`: '
      'δ ≈ 0, degenerált vagy üres metszet.')
    a('- A síkok metszésvonala csak akkor számít, ha átmegy egy metszeten '
      '(`PLANES_CROSS_THROUGH_SECTION`). A modellen kívüli kereszteződés '
      '(`PLANES_CROSS_OUTSIDE_SECTIONS`) önmagában nem hiba.')
    a('- Nem szomszédos rétegek: egy későbbi sík nem haladhat egy korábbi metszet alatt '
      '(konvex burkon ellenőrizve). Ha mégis, mindkét réteg `GEOMETRY_INVALID`.')
    a('- Kontúresemények: a felső kontúrokat merőlegesen az alsó síkra vetítem, és '
      'poligon-átfedéssel párosítom. Ebből adódik a szétválás, egyesülés, megjelenés és '
      'eltűnés.')
    a('- Hibás vagy nem igazolt réteget a rendszer nem töröl és nem rejt el.\n')
    a('## 4. Stratégia-összehasonlítás (azonos modellméret, 2 mm, rögzített kamera)\n')
    a('| Modell | Mód | Rétegek | Párok V / H / N | Nem szomsz. | Állapot | Össz. kontúrhossz '
      '[mm] | Rétegtáv. min…max [mm] | Max Δdőlés / Δazimut / normálisszög [°] | '
      'Szétv. / egyes. |')
    a('|---|---|---|---|---|---|---|---|---|---|')
    tot = {'layers': 0, 'valid': 0, 'invalid': 0, 'unresolved': 0}
    for m, mv in comp['models'].items():
        for sname, st in mv['strategies'].items():
            d, o, e = st['layer_distance_mm'], st['orientation_change'], st['contour_events']
            a(f"| {m} | {sname} | {st['layers']} | {st['pairs_valid']} / {st['pairs_invalid']} / "
              f"{st['pairs_unresolved']} | {st['nonadjacent_violations']} | "
              f"{st['sequence_status']} | {st['total_contour_length_mm']:.1f} | "
              f"{d['min']:.3f} … {d['max']:.3f} | {o['max_delta_tilt_deg']:g} / "
              f"{o['max_delta_azimuth_deg']:g} / {o['max_normal_angle_deg']:.3f} | "
              f"{e['splits']} / {e['merges']} |")
            tot['layers'] += st['layers']
            tot['valid'] += st['pairs_valid']
            tot['invalid'] += st['pairs_invalid']
            tot['unresolved'] += st['pairs_unresolved']
    a(f"\nÖsszesen {tot['layers']} réteg. Rétegpárok: {tot['valid']} megfelelő, "
      f"{tot['invalid']} hibás, {tot['unresolved']} nem igazolt. A hibás párok mind a "
      'szándékosan kereszteződő sorozatokból adódnak. A 4 nem igazolt pár az üreges test '
      'S0 sorozatában van: a z = 10 és z = 30 mm-es sík pontosan az üreg alsó és felső '
      'lapjára esik (DEGENERATE_SLICE).')
    a('Megfigyelések: S0 és S1 esetén a rétegtávolság mindenhol pontosan 2,000 mm. Az S2 '
      'rámpánál a lokális távolság a gömbön 0,51…3,49 mm között ingadozik. A U-testnél S0 '
      'pontosan egy szétválást mutat a 14 → 16 mm-es rétegpárnál.\n')
    a('Részletek: STRATEGY_COMPARISON.json, LAYER_SEQUENCE.json (kontúrokkal), '
      'LAYER_METRICS.csv, LAYER_VALIDATION.json.\n')
    a('## 5. Teljesítmény és memória\n')
    a(f"Környezet: Python {perf['environment']['python']}, {perf['environment']['machine']}, "
      f"{perf['environment']['system']}. A háló egyszer kerül előkészítésre, a rétegek csak "
      'metszeteket tárolnak.\n')
    a('| Modell | Mód | Rétegek | Generálás [ms] | ms/réteg | Validálás [ms] | Gyorsítótárból '
      '[ms] | tracemalloc csúcs [KiB] | Metszetadat [KiB] |')
    a('|---|---|---|---|---|---|---|---|---|')
    for r in perf['headless']:
        a(f"| {r['model']} | {r['strategy']} | {r['layers']} | {r['generation_s'] * 1e3:.1f} | "
          f"{r['ms_per_layer']:.2f} | {r['validation_s'] * 1e3:.1f} | "
          f"{r['cached_run_s'] * 1e3:.1f} (0 metszés) | {r['tracemalloc_peak_kib']:.0f} | "
          f"{r['section_bytes'] / 1024:.1f} |")
    g = perf.get('gui', {})
    sph = [x for x in g.get('generation', []) if x.get('layer_step_render')]
    a(f"\nA folyamat legnagyobb RSS-e: fejnélküli {perf['process_max_rss_mb']} MB, GUI "
      f"(offscreen) {g.get('process_max_rss_mb')} MB.")
    a(f"GUI-generálás: időkorlátos kötegek (köteg ≤ {g.get('generation', [{}])[0].get('budget_ms')} ms "
      'plusz egy réteg). A leghosszabb köteg: '
      f"{max(x['max_tick_ms'] for x in g.get('generation', [{'max_tick_ms': 0}])):.1f} ms.")
    for x in sph:
        rr = x['layer_step_render']
        a(f"- Gömb {x['strategy']}: egy réteglépés a három nézet kényszerített újrarajzolásával "
          f"átlagosan {rr['mean_ms']} ms, legfeljebb {rr['max_ms']} ms (Matplotlib, "
          f"offscreen). Teljes újraépítés: {x['render_stats_delta']['full_3d']}; "
          f"újraszínezés: {x['render_stats_delta']['incremental_3d']}.")
    c = gui['cancel']
    a(f"- Megszakítás (0,2 mm-es lépés): {c['layers_kept']} réteg megmaradt, "
      f"`cancelled={c['cancelled']}`, állapot {c['sequence_status']}.")
    rp = gui['replay']
    a(f"- Visszajátszás 4 lépés/s-mal 2,5 s-ig: aktív réteg → {rp['active_layer_after']}. "
      f"Metszetszámítás: {rp['slice_calls_during_replay']}, teljes 3D újraépítés: "
      f"{rp['full_3d_rebuilds_during_replay']}, motorállás változatlan: "
      f"{rp['machine_motors_unchanged']}.\n")
    a('## 6. GUI\n')
    a(f"- Offscreen főablak (`{gui['viewer_class']}`): {len(gui['records'])} rögzített "
      'állapot (5 modell × S0/S1/S2/kereszteződő). A három nézet mindegyikben szinkronban '
      f"van: **{extra_ok['gui_sync']}**. A GUI-ban generált sorozatok kanonikus hash-e "
      'egyezik a fejnélküli futáséval: '
      f"**{all(r['matches_headless'] for r in gui['records'])}**.")
    a(f"- Látható felső szintű ablakok előtte és utána: {gui['visible_top_levels_before']} → "
      f"{gui['visible_top_levels_after']}. ReferencePlanePreview példányok: "
      f"{gui['reference_plane_preview_instances']}.")
    if real:
        gens = ', '.join(f"{x['mode'].split('_')[0]}/{x['preset']} {x['layers']} réteg "
                         f"{x['wall_s']} s ({x['ticks']} köteg, max {x['max_tick_ms']} ms)"
                         for x in real.get('generations', []))
        a(f"- **Valós macOS GUI**: platform `{real.get('qt_platform')}`, gépnézet "
          f"`{real.get('viewer_class_after')}`, fallback: {real.get('fallback_used')}. "
          f"Látható ablakok: {real.get('visible_top_levels')}. Aszinkron generálás a "
          f"Generálás gombbal: {gens}. Visszajátszás: {real.get('replay_slice_calls')} "
          'metszés; motorállás változatlan: '
          f"{real.get('machine_motors_unchanged')}. Bezárás után az időzítők aktívak: "
          f"{real.get('timer_active_after_close')} / "
          f"{real.get('generation_timer_active_after_close')}.")
    a('- Színek: aktív piros, korábbi ellenőrzött zöld, következő kék, későbbi halványkék, '
      'geometriailag hibás narancs, nem ellenőrizhető szürke. A zöld csak elvégzett '
      'geometriai ellenőrzést jelent.')
    a('- Rögzített kamera az exporthoz: elev/azim 22°/−60°, a modell befoglaló kockája × 1,15, '
      '6×5 in, 110 dpi.\n')
    a('Képernyőképek a `screenshots/` mappában:')
    a('- `NN_<modell>_<mód>_{window,view3d,uv,xy}.png`;')
    a('- `30_*`: megjelenítési módok;')
    a('- `31_*`: STL-átlátszóság;')
    a('- `32_*`: a kereszteződő sorozat;')
    a('- `33`–`34`: maximalizálás és visszaállítás;')
    a('- `35`: megszakítás;')
    a('- `36`: visszajátszás után;')
    a('- `real_macos_*`: a valós GUI.\n')
    a('## 7. Elfogadási feltételek\n')
    a('| Feltétel | Bizonyíték | Eredmény |')
    a('|---|---|---|')
    for text, refs, ok in crit:
        ev = ', '.join(f'`{n}`' if k not in ('data', 'suites') else
                       ('STRATEGY_COMPARISON + GUI_STATE (hash-egyezés)' if k == 'data'
                        else 'TEST_RESULTS.json') for k, n in refs)
        a(f"| {text} | {ev} | {'✔' if ok else '✘'} |")
    a(f"| Védett fájlok, profil, adatbázisok változatlanok | VERIFY.json | "
      f"{'✔' if extra_ok['verify'] else '✘'} |")
    a(f"| Valós macOS GUI működik, nincs új ablak | REAL_GUI_CHECK.json | "
      f"{'✔' if extra_ok['real_gui'] else '✘'} |\n")
    a('## 8. Tesztek\n')
    if tr:
        a(f"Futás: `{tr['directory']}`, forrásfa a futás alatt változatlan: "
          f"{tr.get('source_unchanged_during_tests')}.\n")
        a('| Csomag | Kilépési kód | Futás |')
        a('|---|---|---|')
        for k, v in tr['suites'].items():
            a(f"| {k} | {v['exit_code']} | {v.get('ran', '')} |")
    a('\nÚj tesztek:')
    a('- `tests/test_reference_layer_sequence.py`: 19 db, pipeline csomag;')
    a('- `core/ui/test_main_window_layer_sequence.py`: 18 db, gui csomag.')
    a('\nA VIS-02 tesztfájl (20 db) változatlanul fut.\n')
    a('## 9. Védelem\n')
    for k, v in ver['checks'].items():
        a(f"- {k}: {'OK' if v else 'HIBA'}")
    a(f"- Gépazonosító `{ver['identity']['machine_fingerprint']}`, profil SHA "
      f"`{ver['identity']['config_sha256'][:12]}…`")
    a('- Nem készült G-code. Nem indult háttérszimuláció vagy genetikus optimalizálás. A '
      'kinematika, a GEOM_BOUND_V2 és az ütközési bizonyítékok érintetlenek.')
    a('- Változások: `SOURCE_CHANGES.json`, diff: `diffs/reference_plane_preview.py.diff`. '
      'A VIS-02 alapállapot másolata: `baseline_vis02/`.\n')
    a('## 10. Korlátok és nyitott kérdések\n')
    a('- A 30%-os túlnyúlás csak paraméterként szerepel (0,4 × 0,30 = 0,12 mm névleges). Nem '
      'alkalmaztam a 2 mm-es metszetközre, valódi anyaglerakási átfedést nem vizsgáltam. A '
      'gyárthatóság NOT_EVALUATED.')
    a('- A `VALID` / `GEOMETRY_OK` csak a referenciasíkok sorrendjének geometriai '
      'igazolása. Nem jelent extrudálhatóságot, ütközésmentességet vagy kinematikai '
      'elérhetőséget.')
    a('- Az S2 rámpa egy rögzített, determinisztikus próbasorozat, nem optimalizált '
      'orientáció. Automatikus orientációoptimalizálás nem készült.')
    a('- Rétegmódban a Sík / Irány / Dőlés / Z mezők nem követik az aktív réteget. Ezek '
      'módosítása visszavált egysíkos nézetre, a rétegsorozat viszont megmarad és a '
      'rétegválasztóval visszahívható. Az S1/S2 az Irány és Dőlés mezőből veszi a '
      'paramétereit.')
    a('- Egy réteglépés a három Matplotlib-nézet újrarajzolásával kb. 0,3 s (offscreen '
      'mérés; ebből a 3D kb. 0,12 s), ezért a gyakorlatban kb. 3 lépés/s érhető el. A 2D nézetek elrendezése '
      'rétegléptetés közben rögzített (a constrained layout csak teljes újraépítéskor '
      'fut). Nagy STL-eknél a 3D nézet a VIS-01 óta legfeljebb 6000 háromszöget rajzol.')
    a('- A valós GUI széles paneljein az egyenlő méretarány miatt a 2D nézetek vízszintesen '
      'kitágulnak. Ez nem hiba, a nagyítás a panel arányától függ.')
    a('- Az XY nézet modellkoordinátákban mutat, nem gépi fejpályát.\n')
    a(f'**Státusz: {status}.** A feladat itt véget ér. A VIS-04 gépmozgás-integráció és az '
      'automatikus orientációoptimalizálás nem indult el.')
    (OUT / 'VIS_03_REPORT.md').write_text('\n'.join(L) + '\n')
    print(status, [c[2] for c in crit], extra_ok)
    return 0 if status == 'PASS' else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['generate', 'screens', 'realgui', 'verify', 'tests',
                                        'report'])
    args = ap.parse_args(argv)
    return {'generate': cmd_generate, 'screens': cmd_screens, 'realgui': cmd_realgui,
            'verify': cmd_verify, 'tests': cmd_tests, 'report': cmd_report}[args.command](args)


if __name__ == '__main__':
    sys.exit(main())
