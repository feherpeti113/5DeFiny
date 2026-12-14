"""TASK-MATH-11 – Layer alignment heuristic: reproduction and scoped verification.

Commands (all write to ``headless_results/task_math_11``):

  outputs --source DIR --out FILE  full planar output + alignment metadata of the fixtures
                                   (both perimeter modes, flat and tilted bed) computed with
                                   the core under ``DIR`` (frozen pre-M11 copy or active tree)
  compare BASE NEW                 bitwise comparison of two ``outputs`` files
  oracle                           captured pre-alignment segments: independent exhaustive
                                   candidate-score oracle (pre-M11 algorithm) vs active code,
                                   evaluations, inset audit and measured inset after the shift
  timing --base DIR                interleaved before/after ``_align_second_layer`` timing,
                                   PathPoint copies and peak memory (subprocess per run)
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import time
import tracemalloc

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_11'
ACTIVE = ROOT / 'versions' / (
    'v' + (ROOT / 'VERSION').read_text(encoding='utf-8').strip()) / 'source'

TASK_ID = 'TASK-MATH-11'
TASK_TITLE = 'Rétegeltolási heurisztika'
TASK_STATUS = 'Kész (G0–G3, scoped)'
PREREQUISITES = tuple(f'TASK-MATH-{number:02d}' for number in range(1, 11))
W = 0.4
TILT = {'bed_tilt_deg': 12.0, 'bed_rotation_deg': 40.0}


def _setup(source):
    sys.path.insert(0, str(Path(source).resolve()))
    sys.path.insert(0, str(ROOT / 'tests'))
    sys.path.insert(0, str(ROOT / 'scripts'))


def fixtures(real=True):
    import trimesh
    import test_layer_alignment as T
    yield 'stacked, displacement (1, 0)', T.stacked((1.0, 0.0)), 0.5, {}
    yield 'stacked, no overlap (15, 0)', T.stacked((15.0, 0.0)), 0.5, {}
    yield 'stacked, cap (2.2, 0)', T.stacked((2.2, 0.0)), 0.5, {}
    tilt = math.degrees(math.atan(0.5))
    yield 'stacked, tilted bed rot 0', T.stacked(h=1.0), 1.0, {
        'bed_tilt_deg': tilt, 'bed_rotation_deg': 0.0}
    yield 'stacked, tilted bed rot 90', T.stacked(h=1.0), 1.0, {
        'bed_tilt_deg': tilt, 'bed_rotation_deg': 90.0}
    yield 'frame + hole + island', T.hole_island(), 0.5, {}
    yield 'ring pair 600 (grid, no stop)', T.ring_pair(), 0.5, {}
    yield 'single layer box', trimesh.creation.box((10, 10, 1.0)), 1.0, {}
    if not real:
        return
    import task_math_08 as t8
    wanted = ['box proba_20x20x5.stl', 'demo_torus.stl', 'definy test.stl',
              'definy test snakes.stl (hibás topológia)']
    for name, mesh, h in t8.models():           # lazy: stop before the large meshes
        if name in wanted:
            wanted.remove(name)
            yield name, mesh, h, {}
            yield name + ' | tilted 12°/40°', mesh, h, dict(TILT)
        if not wanted:
            break


def cmd_outputs(args):
    _setup(args.source)
    import hashlib
    from core import slicer
    import test_layer_alignment as T
    result = {'source': str(Path(args.source).resolve()), 'core_file': slicer.__file__,
              'cases': {}}
    for name, mesh, h, kw in fixtures():
        for mode in slicer.PERIMETER_PLACEMENTS:
            key = f'{name} | {mode}'
            try:
                segments, al = slicer.generate_planar_segments(
                    mesh, layer_height=h, infill=20.0, line_width=W, include_travel=True,
                    path_step_mm=5.0, return_alignment=True, perimeter_placement=mode, **kw)
                row = {'status': 'OK', 'sha256': T.digest(segments),
                       'segments': len(segments), 'alignment': repr(al)}
            except ValueError as exc:
                row = {'status': type(exc).__name__, 'message': str(exc),
                       'diagnostics_sha256': hashlib.sha256(json.dumps(
                           getattr(exc, 'diagnostics', None), sort_keys=True,
                           default=repr).encode()).hexdigest()}
            result['cases'][key] = row
            print(f"{key:70s} {row['status']} {row.get('sha256', '')[:12]}", flush=True)
    Path(args.out).write_text(json.dumps(result, indent=1), encoding='utf-8')
    print('→', args.out)


def _strip_audit(text):
    """Alignment repr without the M11 inset audit (the only intended metadata change)."""
    marker = ", 'second_layer_shift': "
    if marker not in text:
        return text, None
    head, tail = text.split(marker, 1)
    depth, end = 0, 0
    for end, char in enumerate(tail):
        depth += char == '{'
        depth -= char == '}'
        if depth == 0:
            break
    return head + tail[end + 1:], tail[:end + 1]


def cmd_compare(args):
    base = json.loads(Path(args.base).read_text(encoding='utf-8'))
    new = json.loads(Path(args.new).read_text(encoding='utf-8'))
    rows, ok = {}, True
    for key, b in base['cases'].items():
        n = new['cases'].get(key, {})
        if b['status'] != 'OK':
            equal = (b['status'] == n.get('status')
                     and b['diagnostics_sha256'] == n.get('diagnostics_sha256'))
            rows[key] = {'status': b['status'], 'equal': equal}
        else:
            stripped, audit = _strip_audit(n.get('alignment', ''))
            path_equal = b['sha256'] == n.get('sha256')
            meta_equal = b['alignment'] == stripped
            inset = key.endswith('HALF_WIDTH_INSET_V1')
            equal = path_equal and meta_equal and (audit is not None) == inset
            rows[key] = {'status': 'OK', 'equal': equal, 'path_sha256_equal': path_equal,
                         'metadata_equal_without_audit': meta_equal,
                         'added_inset_audit': audit}
        ok &= equal
        print(f"{key:70s} {'OK' if rows[key]['equal'] else 'DIFF'}")
    rows['ALL_EQUAL'] = ok
    rows['base_core_file'], rows['new_core_file'] = base['core_file'], new['core_file']
    (OUT / 'compare.json').write_text(json.dumps(rows, indent=1), encoding='utf-8')
    print('ALL_EQUAL =', ok)
    return 0 if ok else 1


def cmd_oracle(_args):
    _setup(ACTIVE)
    from core import slicer
    from core.slicing import point_grid as pg
    import test_layer_alignment as T
    rows, ok = {}, True
    for name, mesh, h, kw in fixtures():
        for mode in slicer.PERIMETER_PLACEMENTS:
            key = f'{name} | {mode}'
            try:
                (segments, a, k), (out, al) = T.capture(
                    slicer, mesh, layer_height=h, perimeter_placement=mode, **kw)
            except ValueError as exc:
                rows[key] = {'status': type(exc).__name__}
                continue
            evaluated = []
            original = slicer._ShiftScorer.score

            def counting(self, shift, _orig=original):
                evaluated.append(1)
                return _orig(self, shift)
            slicer._ShiftScorer.score = counting
            try:
                got, got_al = slicer._align_second_layer(segments, *a, **k)
            finally:
                slicer._ShiftScorer.score = original
            ref, ref_al, scores = T.reference_align(slicer, pg, segments, *a, **k)
            if mode == slicer.PERIMETER_BOUNDARY:      # layer-1 material, pre-alignment
                material = _layer1_rings(segments)
            p0, p1 = slicer._segment_points(segments, 0), slicer._segment_points(segments, 1)
            equal = T.digest(got) == T.digest(ref) and repr(got_al) == repr(ref_al)
            row = {'equal_to_oracle': equal, 'n_support': len(p0), 'n_current': len(p1),
                   'coverage_path': ('exhaustive' if len(p0) * len(p1) < pg.GRID_MIN_PAIRS
                                     else 'grid'),
                   'candidates': len(scores), 'evaluated_new': len(evaluated),
                   'winner_index': scores.index(max(scores)) if scores else None,
                   'shift': ref_al['shift'], 'original_overlap': ref_al['original_overlap'],
                   'best_overlap': ref_al['overlap'],
                   'ties_at_max': scores.count(max(scores)) if scores else 0,
                   'reported_overlap_densified': al['overlap']}
            if 'perimeter' in al:
                audit = al['perimeter']['second_layer_shift']
                row['inset_audit'] = audit
                if audit['status'] != 'INSET_PRESERVED':
                    row['measured_min_inset_mm'] = _measured_inset(material, out)
                    row['bound_holds'] = (row['measured_min_inset_mm']
                                          >= audit['centreline_inset_lower_bound_mm'] - 1e-9)
                    ok &= row['bound_holds']
            ok &= equal
            rows[key] = row
            print(f"{key:70s} eq={equal} n={len(p1)}x{len(p0)} eval={len(evaluated)}/"
                  f"{len(scores)} win={row['winner_index']} shift={row['shift']} "
                  f"best={row['best_overlap']:.4f}", flush=True)
    rows['ALL_OK'] = ok
    (OUT / 'oracle.json').write_text(json.dumps(rows, indent=1), encoding='utf-8')
    print('ALL_OK =', ok)
    return 0 if ok else 1


def _layer1_rings(segments):
    import numpy as np
    return [np.array([(p.x, p.y) for p in s.points]) for s in segments
            if s.kind == 'external_perimeter' and s.layer_id == 1]


def _measured_inset(material, out):
    """Min signed distance (inside > 0) of the aligned layer-1 perimeter to the layer-1
    material boundary (the pre-alignment BOUNDARY_V0 contour of the same layer)."""
    import numpy as np
    import test_perimeter_offset as P
    pts = np.concatenate(_layer1_rings(out))
    sign = np.where(P.inside(pts, material), 1.0, -1.0)
    return float((sign * P.boundary_distance(pts, material)).min())


def cmd_timing(args):
    rows = {}
    names = ['cylinder 2000 (stop at 1st)', 'ring pair 2000 (grid, all 51)',
             'demo_torus.stl (exhaustive, all 51)']
    for rnd in range(args.rounds):
        for name in names:
            for label, source in (('base', args.base), ('new', str(ACTIVE))):
                res = subprocess.run([sys.executable, '-B', __file__, '_time', source, name],
                                     capture_output=True, text=True, timeout=1800)
                if res.returncode:
                    raise SystemExit(res.stdout + res.stderr)
                data = json.loads(res.stdout.strip().splitlines()[-1])
                rows.setdefault(name, {}).setdefault(label, []).append(data)
                print(f'r{rnd} {name:38s} {label:4s} {data["seconds_min"]:.3f}s '
                      f'copies={data["pathpoint_copies"]} peak={data["peak_mb"]:.1f}MB',
                      flush=True)
    summary = {}
    for name, by in rows.items():
        b = [r['seconds_min'] for r in by['base']]
        n = [r['seconds_min'] for r in by['new']]
        summary[name] = {
            'base_median_s': statistics.median(b), 'new_median_s': statistics.median(n),
            'ratio_new_over_base': statistics.median(n) / statistics.median(b),
            'base_pathpoint_copies': by['base'][0]['pathpoint_copies'],
            'new_pathpoint_copies': by['new'][0]['pathpoint_copies'],
            'base_peak_mb': by['base'][0]['peak_mb'], 'new_peak_mb': by['new'][0]['peak_mb'],
            'points': by['new'][0]['points']}
    (OUT / 'timing.json').write_text(json.dumps(
        {'note': f'{args.rounds} interleaved rounds, subprocess per run, min of 3 calls; '
                 'shared machine (load not controlled)', 'rows': rows, 'summary': summary},
        indent=1), encoding='utf-8')
    for name, s in summary.items():
        print(f"{name:38s} base {s['base_median_s']:.3f}s new {s['new_median_s']:.3f}s "
              f"ratio {s['ratio_new_over_base']:.3f} copies {s['base_pathpoint_copies']}→"
              f"{s['new_pathpoint_copies']}")


def _time_one(source, name):
    _setup(source)
    import trimesh
    from core import slicer
    import test_layer_alignment as T
    if name.startswith('cylinder'):
        mesh, h = trimesh.creation.cylinder(radius=10, height=2, sections=2000), 0.5
    elif name.startswith('ring pair'):
        mesh, h = T.ring_pair(sections=2000), 0.5
    else:
        from core.mesh_io import load_stl
        mesh, h = load_stl(str(ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models'
                               / 'demo_torus.stl')), 1.0
    (segments, a, k), _ = T.capture(slicer, mesh, layer_height=h)
    copies = [0]
    real = slicer.replace

    def counting(*args, **kw):
        copies[0] += 1
        return real(*args, **kw)
    times = []
    for _ in range(3):
        start = time.perf_counter()
        slicer._align_second_layer(segments, *a, **k)
        times.append(time.perf_counter() - start)
    slicer.replace = counting
    slicer._align_second_layer(segments, *a, **k)
    slicer.replace = real
    tracemalloc.start()
    slicer._align_second_layer(segments, *a, **k)
    peak = tracemalloc.get_traced_memory()[1] / 2 ** 20
    tracemalloc.stop()
    points = sum(len(s.points) for s in segments if s.points and s.points[0].layer == 1)
    print(json.dumps({'seconds_min': min(times), 'seconds': times,
                      'pathpoint_copies': copies[0], 'peak_mb': peak, 'points': points,
                      'core_file': slicer.__file__}))


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == '_time':
        _time_one(sys.argv[2], sys.argv[3])
        return
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    o = sub.add_parser('outputs')
    o.add_argument('--source', required=True)
    o.add_argument('--out', required=True)
    c = sub.add_parser('compare')
    c.add_argument('base')
    c.add_argument('new')
    sub.add_parser('oracle')
    t = sub.add_parser('timing')
    t.add_argument('--base', required=True)
    t.add_argument('--rounds', type=int, default=3)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    code = {'outputs': cmd_outputs, 'compare': cmd_compare, 'oracle': cmd_oracle,
            'timing': cmd_timing}[args.cmd](args)
    raise SystemExit(code or 0)


if __name__ == '__main__':
    main()
