"""TASK-MATH-10 – Perimeter offset: reproduction and scoped verification.

Commands (all write to ``headless_results/task_math_10``):

  default --root DIR --out FILE  digests of the DEFAULT planar output (BOUNDARY_V0) on small
                                 models, computed with the core of ``DIR`` (pre-M10 snapshot
                                 or the active tree)
  compare BASE NEW               bitwise comparison of two ``default`` files
  geometry                       G0 reproduction, analytic expected vs actual, real-STL
                                 inset oracle (distance, containment, infill clearance, E)
  smoke                          one timing + tracemalloc run per placement (small models)
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import time
import tracemalloc

import task_math_08 as t8

TASK_ID = 'TASK-MATH-10'
TASK_TITLE = 'Perimeter offset'
TASK_STATUS = 'Kész (G0–G3, scoped)'
PREREQUISITES = tuple(f'TASK-MATH-{number:02d}' for number in range(1, 10))

ROOT = t8.ROOT
OUT = ROOT / 'headless_results' / 'task_math_10'
W = 0.4
PATH_STEP = 5.0


def fixtures():
    import numpy as np  # noqa: F401  (trimesh needs it loaded first)
    import trimesh
    sys.path.insert(0, str(ROOT / 'tests'))
    from test_perimeter_offset import frame_mesh
    island = trimesh.creation.box((2, 2, 1.0))
    island.apply_translation((10, 10, 0.5))
    return trimesh.util.concatenate([frame_mesh(), island])


def models():
    wanted = ['box proba_20x20x5.stl', 'demo_torus.stl', 'definy test.stl',
              'definy test snakes.stl (hibás topológia)']
    for name, mesh, h in t8.models():          # lazy: stop before the large meshes
        if name in wanted:
            wanted.remove(name)
            yield name, mesh, h
        if not wanted:
            break
    yield 'frame 20x20 + hole 4x4 + island 2x2 (fixture)', fixtures(), 0.5


def cmd_default(args):
    root = Path(args.root).resolve() if args.root else ROOT
    t8._setup(root)
    from core import slicer
    result = {'root': str(root), 'core_file': slicer.__file__, 'models': {}}
    for name, mesh, h in models():
        result['models'][name] = t8._run(lambda: slicer.generate_planar_segments(
            mesh, layer_height=h, infill=20.0, line_width=W, include_travel=True,
            path_step_mm=PATH_STEP))
        print(name, result['models'][name]['status'],
              result['models'][name].get('sha256', '')[:12], flush=True)
    Path(args.out).write_text(json.dumps(result, indent=1), encoding='utf-8')
    print('→', args.out)


def cmd_compare(args):
    base = json.loads(Path(args.base).read_text(encoding='utf-8'))['models']
    new = json.loads(Path(args.new).read_text(encoding='utf-8'))['models']
    rows, ok = {}, True
    for name in base:
        b, n = base[name], new.get(name, {})
        key = 'sha256' if b['status'] == 'OK' else 'diagnostics_sha256'
        equal = b['status'] == n.get('status') and b.get(key) == n.get(key)
        ok &= equal
        rows[name] = {'equal': equal, 'status': b['status'], key: b.get(key)}
        print(f"{name:48s} {'OK' if equal else 'DIFF'}")
    rows['ALL_EQUAL'] = ok
    (OUT / 'compare_default.json').write_text(json.dumps(rows, indent=1), encoding='utf-8')
    print('ALL_EQUAL =', ok)
    return 0 if ok else 1


def _rings_by_island(segments, layer):
    import numpy as np
    rings = {}
    for s in segments:
        if s.kind == 'external_perimeter' and s.layer_id == layer:
            rings.setdefault(s.island_id, []).extend((p.x, p.y) for p in s.points)
    return [np.asarray(r) for r in rings.values()]


def cmd_geometry(_args):
    import numpy as np
    t8._setup(ROOT)
    sys.path.insert(0, str(ROOT / 'tests'))
    from test_perimeter_offset import boundary_distance, inside, length, square
    from core import slicer
    from core.slicing import perimeter_offset as po
    result = {'analytic': {}, 'models': {}}
    # analytic expected vs actual
    cases = {
        'rectangle 20x20, d=0.2': ([square(0, 0, 20, 20)], 0.2,
                                   [square(0.2, 0.2, 19.8, 19.8)], [78.4]),
        'rectangle + square hole 8..12, d=0.2': (
            [square(0, 0, 20, 20), square(8, 8, 12, 12, True)], 0.2,
            [square(0.2, 0.2, 19.8, 19.8),
             [(7.8, 7.8), (7.8, 12.2), (12.2, 12.2), (12.2, 7.8), (7.8, 7.8)]], [78.4, 17.6]),
        'L shape, reflex miter, d=0.5': (
            [[(0, 0), (10, 0), (10, 4), (4, 4), (4, 10), (0, 10), (0, 0)]], 0.5,
            [[(0.5, 0.5), (9.5, 0.5), (9.5, 3.5), (3.5, 3.5), (3.5, 9.5), (0.5, 9.5),
              (0.5, 0.5)]], [36.0]),
    }
    for name, (rings, d, want, lengths) in cases.items():
        stats = {}
        got = po.offset_rings(rings, d, 1e-6, stats=stats)
        err = max(float(np.abs(np.asarray(g) - np.asarray(w)).max()) for g, w in zip(got, want))
        result['analytic'][name] = {
            'expected': want, 'actual': [g.tolist() for g in got],
            'max_abs_error_mm': err, 'expected_length_mm': lengths,
            'actual_length_mm': [length(g) for g in got],
            'ok': len(got) == len(want) and err <= 1e-12
            and all(abs(length(g) - L) <= 1e-12 for g, L in zip(got, lengths)),
            'stats': {k: stats[k] for k in ('crossings', 'detours', 'miter_joins',
                                             'square_joins', 'source_island')}}
        print(name, result['analytic'][name]['ok'], err)
    area_f = math.pi * (1.75 / 2) ** 2
    for name, mesh, h in models():
        row = {}
        try:
            base, base_al = slicer.generate_planar_segments(
                mesh, layer_height=h, line_width=W, path_step_mm=PATH_STEP,
                return_alignment=True)
            new, new_al = slicer.generate_planar_segments(
                mesh, layer_height=h, line_width=W, path_step_mm=PATH_STEP,
                return_alignment=True, perimeter_placement=slicer.PERIMETER_HALF_WIDTH_INSET)
        except ValueError as exc:
            result['models'][name] = {'status': type(exc).__name__, 'message': str(exc)}
            print(name, type(exc).__name__)
            continue
        bounds = np.asarray(mesh.bounds, float)
        tau = max(float(np.ptp(bounds, axis=0).max()) * 1e-7, 1e-8)
        layers = sorted({s.layer_id for s in base})
        thickness = [t for _, t in slicer._planar_layers(float(bounds[0, 2]),
                                                          float(bounds[1, 2]), h)]
        checked = 0
        min_dist, min_infill, e_err, base_len, new_len = math.inf, math.inf, 0.0, 0.0, 0.0
        for layer in layers:
            if layer == 1 and base_al['shift'] != new_al['shift']:
                continue                      # second layer shifted differently: skip
            outer, inset = _rings_by_island(base, layer), _rings_by_island(new, layer)
            base_len += sum(length(r) for r in outer)
            new_len += sum(length(r) for r in inset)
            if not inset:
                continue
            pts = np.concatenate(inset)
            dist = boundary_distance(pts, outer)
            assert np.all(inside(pts, outer)), (name, layer)
            min_dist = min(min_dist, float(dist.min()))
            infill = [np.array([(p.x, p.y) for p in s.points]) for s in new
                      if s.kind == 'infill' and s.layer_id == layer]
            if infill:
                ipts = np.concatenate(infill)
                assert np.all(inside(ipts, inset)), (name, layer)
                min_infill = min(min_infill, float(boundary_distance(ipts, inset).min()))
            checked += 1
        for s in new:
            if not s.extruding:
                continue
            xy = np.array([(p.x, p.y) for p in s.points])
            want = W * thickness[s.layer_id] * float(
                np.sum(np.linalg.norm(np.diff(xy, axis=0), axis=1))) / area_f
            e_err = max(e_err, abs((s.points[-1].e - s.points[0].e) - want))
        row = {'status': 'OK', 'layers': len(layers), 'layers_checked': checked,
               'tau_mm': tau, 'min_perimeter_distance_to_boundary_mm': min_dist,
               'required_min_mm': W / 2, 'min_infill_distance_to_perimeter_mm': min_infill,
               'required_infill_min_mm': W - tau, 'max_abs_E_error_mm': e_err,
               'perimeter_length_boundary_mm': base_len, 'perimeter_length_inset_mm': new_len,
               'rings_in_out': [(x['input_rings'], x['output_rings'])
                                for x in new_al['perimeter']['layers']],
               'collapsed_islands': sum(len(x['collapsed_islands'])
                                        for x in new_al['perimeter']['layers']),
               'square_joins': sum(x['square_joins'] for x in new_al['perimeter']['layers']),
               'max_join_extension': max(x['max_join_extension']
                                         for x in new_al['perimeter']['layers'])}
        row['ok'] = (min_dist >= W / 2 - 1e-9 and min_infill >= W - tau - 1e-9
                     and e_err <= 1e-9)
        result['models'][name] = row
        print(name, {k: row[k] for k in ('ok', 'layers_checked', 'min_perimeter_distance_to_'
                                         'boundary_mm', 'min_infill_distance_to_perimeter_mm',
                                         'max_abs_E_error_mm')})
    result['ALL_OK'] = (all(r['ok'] for r in result['analytic'].values())
                        and all(r.get('ok', r.get('status') != 'OK')
                                for r in result['models'].values()))
    (OUT / 'geometry.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
    print('ALL_OK =', result['ALL_OK'])
    return 0 if result['ALL_OK'] else 1


def cmd_smoke(_args):
    t8._setup(ROOT)
    from core import slicer
    rows = {}
    for name, mesh, h in models():
        if name not in ('demo_torus.stl', 'definy test.stl',
                        'frame 20x20 + hole 4x4 + island 2x2 (fixture)'):
            continue
        for placement in slicer.PERIMETER_PLACEMENTS:
            run = lambda: slicer.generate_planar_segments(  # noqa: E731
                mesh, layer_height=h, line_width=W, path_step_mm=PATH_STEP,
                perimeter_placement=placement)
            start = time.perf_counter()
            run()
            seconds = time.perf_counter() - start
            tracemalloc.start()
            run()
            peak = tracemalloc.get_traced_memory()[1] / 2 ** 20
            tracemalloc.stop()
            rows[f'{name} | {placement}'] = {'seconds': seconds, 'peak_mb': peak}
            print(f'{name:48s} {placement:20s} {seconds:7.3f} s  {peak:7.2f} MB', flush=True)
    (OUT / 'smoke.json').write_text(json.dumps(
        {'note': 'single run per placement (smoke, not a benchmark)', 'rows': rows},
        indent=1), encoding='utf-8')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('default')
    d.add_argument('--root')
    d.add_argument('--out', required=True)
    c = sub.add_parser('compare')
    c.add_argument('base')
    c.add_argument('new')
    sub.add_parser('geometry')
    sub.add_parser('smoke')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    code = {'default': cmd_default, 'compare': cmd_compare, 'geometry': cmd_geometry,
            'smoke': cmd_smoke}[args.cmd](args)
    raise SystemExit(code or 0)


if __name__ == '__main__':
    main()
