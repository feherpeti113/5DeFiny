"""TASK-MATH-06 – common extrusion cross-section kernel: baseline, comparison, bench.

    python scripts/task_math_06.py baseline        # before the change: fingerprints
    python scripts/task_math_06.py compare         # after: rectangular vs baseline, rounded vs rect
    python scripts/task_math_06.py bench           # GATE-3 measurements

A run fingerprint separates the GEOMETRY of the path (kind, motion type, extruding
flag, layer and island ids, point layer, x, y, z, nx, ny, nz, feed; segment order)
from the MATERIAL (point E values). Segment ids come from a process-global counter
and are excluded. Output: ``headless_results/task_math_06/``. No G-code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import struct
import sys
import tempfile
import time
import tracemalloc

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import task_math_05 as t5                                            # noqa: E402  (sets path)

from core import slicer                                             # noqa: E402
from core.machine import calibration                                # noqa: E402
from core.mesh_io import load_stl                                   # noqa: E402

OUT = ROOT / 'headless_results' / 'task_math_06'
LINE_WIDTH = 0.4
FILAMENT_DIAMETER = 1.75
FILAMENT_AREA = math.pi * (FILAMENT_DIAMETER / 2.0) ** 2


def models(tmp):
    a = t5.rectilinear_prism(t5.CASES['A_square_with_hole'])
    a_path = Path(tmp) / 'holed.stl'
    a.export(a_path)
    nested = t5.rectilinear_prism([(0, 0, 30, 30), (3, 3, 27, 27), (6, 6, 24, 24),
                                   (9, 9, 21, 21), (12, 12, 18, 18)])
    n_path = Path(tmp) / 'nested.stl'
    nested.export(n_path)
    partial = t5.rectilinear_prism([(0, 0, 10, 10)], height=2.1)
    p_path = Path(tmp) / 'partial.stl'
    partial.export(p_path)
    fx = ROOT / 'tests' / 'fixtures'
    return [('automatic_follow_cube.stl', fx / 'automatic_follow_cube.stl', 0.25),
            ('proba_20x20x5.stl', fx / 'proba_20x20x5.stl', 0.25),
            ('modellsphere.stl', ROOT / 'modellsphere.stl', 1.0),
            ('demo_torus.stl', ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models'
             / 'demo_torus.stl', 0.5),
            ('MATH-05 holed prism (A)', a_path, 0.25),
            ('MATH-05 nested islands depth 0-4', n_path, 0.25),
            ('prism 10x10x2.1, partial last layer', p_path, 0.5)]


def run(generator, mesh, layer_height, **kw):
    if generator == 'planar':
        return slicer.generate_planar_segments(mesh, layer_height=layer_height, infill=20.0,
                                               line_width=LINE_WIDTH, include_travel=True,
                                               filament_diameter=FILAMENT_DIAMETER, **kw)
    return calibration.generate_mesh_raster_segments(
        mesh, layer_height=layer_height, infill=20.0, line_width=LINE_WIDTH,
        filament_diameter=FILAMENT_DIAMETER, path_step_mm=0.5, max_preview_points=None, **kw)


def fingerprint(segments):
    geo, mat = hashlib.sha256(), hashlib.sha256()
    for s in segments:
        geo.update(repr((s.kind, s.motion_type, bool(s.extruding), s.layer_id, s.island_id,
                         len(s.points))).encode())
        for p in s.points:
            geo.update(struct.pack('<q8d', p.layer, p.x, p.y, p.z, p.nx, p.ny, p.nz, p.f, 0.0))
            mat.update(struct.pack('<d', p.e))
    return geo.hexdigest(), mat.hexdigest()


def _length(points):
    xyz = np.array([(p.x, p.y, p.z) for p in points], dtype=float)
    return float(np.sum(np.linalg.norm(np.diff(xyz, axis=0), axis=1))) if len(xyz) > 1 else 0.0


def material_summary(segments, filament_area=FILAMENT_AREA):
    out = {k: 0.0 for k in ('perimeter_length_mm', 'infill_length_mm', 'travel_length_mm',
                            'perimeter_filament_mm', 'infill_filament_mm',
                            'travel_filament_mm')}
    for s in segments:
        if not s.points:
            continue
        key = {'PERIMETER': 'perimeter', 'INFILL': 'infill', 'TRAVEL': 'travel'}.get(
            s.motion_type)
        if key is None:
            continue
        out[f'{key}_length_mm'] += _length(s.points)
        if s.extruding:
            out[f'{key}_filament_mm'] += s.points[-1].e - s.points[0].e
    out['perimeter_volume_mm3'] = out['perimeter_filament_mm'] * filament_area
    out['infill_volume_mm3'] = out['infill_filament_mm'] * filament_area
    out['total_filament_mm'] = out['perimeter_filament_mm'] + out['infill_filament_mm']
    out['segments'] = len(segments)
    return out


def baseline():
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name, path, lh in models(tmp):
            mesh = load_stl(path)
            for gen in ('planar', 'raster'):
                segs = run(gen, mesh, lh)
                geo, mat = fingerprint(segs)
                out[f'{name} | {gen}'] = {'geometry_sha256': geo, 'material_sha256': mat,
                                          'summary': material_summary(segs)}
                print(name, gen, geo[:12], mat[:12], {k: round(v, 4) for k, v in
                                                       material_summary(segs).items()})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'baseline.json').write_text(json.dumps(out, indent=2) + '\n', encoding='utf-8')
    print('written', (OUT / 'baseline.json').relative_to(ROOT))


def _layer_filament(segments):
    out = {}
    for s in segments:
        if s.extruding and s.points:
            out[s.layer_id] = out.get(s.layer_id, 0.0) + s.points[-1].e - s.points[0].e
    return out


def _thicknesses(generator, mesh, layer_height):
    z0, z1 = map(float, np.asarray(mesh.bounds)[:, 2])
    if generator == 'planar':
        return [h for _, h in slicer._planar_layers(z0, z1, layer_height)]
    return [h for _, _, h in calibration._layer_midplanes(z0, z1, layer_height)]


def compare():
    """Rectangular default vs baseline (bitwise) and rounded vs rectangular."""
    base = json.loads((OUT / 'baseline.json').read_text(encoding='utf-8'))
    out = {}
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        for name, path, lh in models(tmp):
            mesh = load_stl(path)
            for gen in ('planar', 'raster'):
                key = f'{name} | {gen}'
                default = run(gen, mesh, lh)
                g_def, m_def = fingerprint(default)
                rejection = None
                cmp_lh = lh
                if lh > LINE_WIDTH:          # outside the rounded domain at this height
                    try:
                        run(gen, mesh, lh, cross_section_model='ROUNDED_RECTANGULAR_V1')
                        rejection = 'NOT_REJECTED'
                    except Exception as exc:             # noqa: BLE001 – recorded
                        rejection = getattr(exc, 'diagnostics', repr(exc))
                    cmp_lh = LINE_WIDTH
                explicit = run(gen, mesh, cmp_lh, cross_section_model='RECTANGULAR_V1')
                rounded = run(gen, mesh, cmp_lh, cross_section_model='ROUNDED_RECTANGULAR_V1')
                g_exp, m_exp = fingerprint(explicit)
                g_rnd, m_rnd = fingerprint(rounded)
                if cmp_lh == lh:
                    g_ref, m_ref = g_def, m_def
                else:
                    g_ref, m_ref = g_exp, m_exp
                rect_layers = _layer_filament(explicit)
                rnd_layers = _layer_filament(rounded)
                hs = _thicknesses(gen, mesh, cmp_lh)
                # independent analytic ratio A_rounded / A_rect = 1 − (1 − π/4)·h/w
                expected = {k: v * (1.0 - (1.0 - math.pi / 4.0) * hs[k] / LINE_WIDTH)
                            for k, v in rect_layers.items()}
                # Per-layer E is a difference of cumulative E values, so its rounding
                # is ~ulp(E_cumulative): normalise the error by the cumulative total.
                e_max = max(abs(p.e) for x in rounded for p in x.points)
                abs_err = max(abs(rnd_layers[k] - expected[k]) for k in expected)
                rel = abs_err / e_max
                models_ok = ({x.extrusion_model for x in rounded if x.extruding}
                             == {'ROUNDED_RECTANGULAR_V1'}
                             and {x.extrusion_model for x in default if x.extruding}
                             == {'RECTANGULAR_V1'}
                             and all(x.extrusion_model is None for x in rounded
                                     if x.motion_type == 'TRAVEL'))
                rec = {
                    'default_geometry_equals_baseline': g_def == base[key]['geometry_sha256'],
                    'default_material_equals_baseline': m_def == base[key]['material_sha256'],
                    'explicit_rect_equals_default': cmp_lh != lh or (g_exp, m_exp) == (g_def, m_def),
                    'comparison_layer_height_mm': cmp_lh,
                    'rounded_rejected_at_baseline_height': rejection,
                    'rounded_geometry_equals_rectangular': g_rnd == g_ref,
                    'rounded_material_differs': m_rnd != m_ref,
                    'rounded_vs_analytic_max_abs_error_mm': abs_err,
                    'rounded_vs_analytic_error_over_cumulative_e': rel,
                    'metadata_ok': models_ok,
                    'rectangular': material_summary(explicit),
                    'rounded': material_summary(rounded),
                    'layer_thickness_mm': sorted(set(hs))}
                rr, rc = rec['rounded'], rec['rectangular']
                rec['total_filament_ratio'] = rr['total_filament_mm'] / rc['total_filament_mm']
                good = (rec['default_geometry_equals_baseline'] and rec['default_material_equals_baseline']
                        and rec['explicit_rect_equals_default'] and rec['rounded_geometry_equals_rectangular']
                        and rejection in (None,) + (() if rejection is None else (rejection,))
                        and (rejection is None or (isinstance(rejection, dict)
                             and rejection.get('code') == 'ROUNDED_HEIGHT_EXCEEDS_WIDTH'))
                        and rec['rounded_material_differs'] and rel < 1e-13 and models_ok
                        and rr['travel_filament_mm'] == 0.0)
                ok &= good
                out[key] = rec
                print(f"{key:52s} base geo/mat {rec['default_geometry_equals_baseline']}/"
                      f"{rec['default_material_equals_baseline']} h={cmp_lh} rounded geo==rect {rec['rounded_geometry_equals_rectangular']} "
                      f"ratio {rec['total_filament_ratio']:.6f} abs err {abs_err:.1e} / E {rel:.1e} meta {models_ok} -> {'OK' if good else 'FAIL'}")
    out['ALL_OK'] = ok
    (OUT / 'compare.json').write_text(
        json.dumps(out, indent=2, default=lambda o: o.item() if hasattr(o, 'item') else str(o))
        + '\n', encoding='utf-8')
    print('ALL_OK', ok, 'written', (OUT / 'compare.json').relative_to(ROOT))


def _segment_lengths(segments):
    out = []
    for s in segments:
        if s.extruding:
            for a, b in zip(s.points, s.points[1:]):
                out.append(math.dist((a.x, a.y, a.z), (b.x, b.y, b.z)))
    return out


def bench():
    """Extrusion cost old (inline w·h) vs kernel, slicing time, memory, calls, material."""
    from core.slicing import extrusion_math as em
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        ico = t5.trimesh.creation.icosphere(subdivisions=5, radius=30.0)
        ico.apply_translation((0, 0, 30.0))
        ico_path = Path(tmp) / 'ico5.stl'
        ico.export(ico_path)
        chosen = {name: (path, lh) for name, path, lh in models(tmp)}
        cases = [('automatic_follow_cube.stl', *chosen['automatic_follow_cube.stl']),
                 ('MATH-05 nested islands depth 0-4', *chosen['MATH-05 nested islands depth 0-4']),
                 ('demo_torus.stl', chosen['demo_torus.stl'][0], 0.4),
                 ('icosphere s5 (generated, 20480 faces)', ico_path, 0.4)]
        for name, path, lh in cases:
            mesh = load_stl(path)
            row = {'model': name, 'faces': int(len(mesh.faces)), 'layer_height_mm': lh}
            for model in em.MODELS:
                t0 = time.perf_counter()
                segs, meta = slicer.generate_planar_segments(
                    mesh, layer_height=lh, infill=20.0, line_width=LINE_WIDTH,
                    include_travel=True, cross_section_model=model, return_alignment=True)
                total = time.perf_counter() - t0
                tracemalloc.start()
                slicer.generate_planar_segments(mesh, layer_height=lh, infill=20.0,
                                                line_width=LINE_WIDTH, include_travel=True,
                                                cross_section_model=model)
                _, peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                row[model] = {'total_slicing_s': total, 'peak_traced_bytes': peak,
                              'kernel': meta['extrusion'], 'summary': material_summary(segs)}
            # extrusion arithmetic alone, on this run's real segment lengths
            lengths = _segment_lengths(segs)
            h = lh
            area = math.pi * (FILAMENT_DIAMETER / 2) ** 2
            reps = max(1, 200_000 // max(len(lengths), 1))
            t0 = time.perf_counter()
            for _ in range(reps):
                acc = 0.0
                for d in lengths:
                    acc += d * LINE_WIDTH * h / area
            inline_ns = (time.perf_counter() - t0) / (reps * len(lengths)) * 1e9
            per_model = {}
            for model in em.MODELS:
                cache = em.CrossSectionCache(model, LINE_WIDTH, FILAMENT_DIAMETER)
                section = cache.section(h)
                t0 = time.perf_counter()
                for _ in range(reps):
                    acc = 0.0
                    for d in lengths:
                        acc += section.filament_mm(d)
                per_model[model] = (time.perf_counter() - t0) / (reps * len(lengths)) * 1e9
            t0 = time.perf_counter()
            for _ in range(2000):
                em.CrossSection.make(em.ROUNDED_RECTANGULAR_V1, LINE_WIDTH, h, FILAMENT_DIAMETER)
            make_us = (time.perf_counter() - t0) / 2000 * 1e6
            import sys as _sys
            row['arithmetic'] = {'segment_lengths': len(lengths), 'inline_ns_per_call': inline_ns,
                                 'kernel_ns_per_call': per_model,
                                 'cross_section_make_us': make_us,
                                 'cache_object_bytes': _sys.getsizeof(section) + _sys.getsizeof(section.__dict__)
                                 if hasattr(section, '__dict__') else _sys.getsizeof(section)}
            r, n = row['RECTANGULAR_V1'], row['ROUNDED_RECTANGULAR_V1']
            row['filament_ratio_rounded_over_rect'] = (n['summary']['total_filament_mm']
                                                       / r['summary']['total_filament_mm'])
            print(f"{name:40s} F={row['faces']:6d} h={lh} | total rect {r['total_slicing_s']:.2f}s rounded {n['total_slicing_s']:.2f}s "
                  f"| peak {r['peak_traced_bytes']/1e6:.1f}/{n['peak_traced_bytes']/1e6:.1f} MB "
                  f"| calls {n['kernel']['filament_calls']} sections {n['kernel']['distinct_cross_sections']} "
                  f"| ns/call inline {inline_ns:.0f} rect {per_model['RECTANGULAR_V1']:.0f} rounded {per_model['ROUNDED_RECTANGULAR_V1']:.0f} "
                  f"| E rect {r['summary']['total_filament_mm']:.3f} rounded {n['summary']['total_filament_mm']:.3f} ratio {row['filament_ratio_rounded_over_rect']:.6f}")
            rows.append(row)
    out = {'python': platform.python_version(), 'numpy': np.__version__,
           'platform': platform.platform(), 'rows': rows}
    (OUT / 'bench.json').write_text(json.dumps(out, indent=2, default=str) + '\n', encoding='utf-8')
    print('written', (OUT / 'bench.json').relative_to(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cmd', choices=('baseline', 'compare', 'bench'))
    args = parser.parse_args()
    {'baseline': baseline, 'compare': lambda: compare(), 'bench': lambda: bench()}[args.cmd]()


if __name__ == '__main__':
    main()
