"""TASK-MATH-07 – Determinisztikus varratpontkeresés: reprodukció, összevetés, mérés.

    python scripts/task_math_07.py fingerprint --root DIR --out FILE   # bármely forrásfán
    python scripts/task_math_07.py compare BASE.json NEW.json         # G0/G2 összevetés
    python scripts/task_math_07.py bench                              # G2/G3 mérés

``--root`` egy repó-gyökér (pl. a HEAD ``git archive`` exportja): a ``core`` csomag az
ottani aktív forrásból töltődik, így ugyanaz a kód méri a régi és az új állapotot.

Ujjlenyomat modellenként és reprezentációs változatonként (eredeti, háromszög-
permutáció, csúcsrotáció a háromszögön belül, csúcsindex-permutáció, ezek
kombinációja): kerületenként a varratpont (x, y), a körüljárás, a csúcsszám, a zárt
hurok hossza és a gyűrű kezdőponttól/iránytól független geometriai hash-e; rétegenként
az anyag (E) összege; a kitöltés vonalainak rendezett geometriai hash-e; a travel
szakaszok E-növekménye. Kimenet: ``headless_results/task_math_07/``. G-kód nincs.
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
OUT = ROOT / 'headless_results' / 'task_math_07'
LINE_WIDTH = 0.4
SEED = 20261128


def _source(root):
    version = (root / 'VERSION').read_text(encoding='utf-8').strip()
    return root / 'versions' / f'v{version}' / 'source'


def _import_core(root):
    sys.path.insert(0, str(_source(root)))
    import trimesh                                                 # noqa: F401
    from core import slicer
    from core.mesh_io import load_stl
    return slicer, load_stl


# --------------------------------------------------------------------------- models
def _prism_union(parts):
    import trimesh
    return trimesh.util.concatenate(parts)


def synthetic_models():
    """Holes, islands, nested islands and equal-distance ties (symmetric layout)."""
    import trimesh
    box = trimesh.creation.box
    outer = box((20, 10, 2))
    side = box((4, 4, 2))
    side.apply_translation((30, 0, 0))
    ring = trimesh.creation.annulus(3, 6, 2, sections=24)
    ring.apply_translation((0, 20, 0))
    inner = trimesh.creation.annulus(1, 2, 2, sections=12)
    inner.apply_translation((0, 20, 0))
    # four equal squares on a circle around the origin: every later seam has exact
    # equal-distance candidates
    sym = [box((2, 2, 2)) for _ in range(4)]
    for part, (x, y) in zip(sym, ((10, 0), (-10, 0), (0, 10), (0, -10))):
        part.apply_translation((x, y, 0))
    return {'synthetic islands + hole + nested island': _prism_union([outer, side, ring, inner]),
            'synthetic symmetric ties': _prism_union(sym)}


def real_models():
    fx = ROOT / 'tests' / 'fixtures'
    return [('test.stl', ROOT / 'test.stl', 0.5),
            ('modell.stl', ROOT / 'modell.stl', 0.5),
            ('definy test.stl', ROOT / 'definy test.stl', 0.5),
            ('modellsphere.stl', ROOT / 'modellsphere.stl', 1.0),
            ('proba_20x20x5.stl', fx / 'proba_20x20x5.stl', 0.25),
            ('demo_torus.stl', ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models'
             / 'demo_torus.stl', 1.0)]


def variants(mesh):
    import trimesh
    rng = np.random.default_rng(SEED)
    faces, vertices = np.asarray(mesh.faces), np.asarray(mesh.vertices)
    yield 'original', mesh
    yield 'face_permutation', trimesh.Trimesh(vertices, faces[rng.permutation(len(faces))],
                                              process=False)
    yield 'vertex_rotation', trimesh.Trimesh(vertices, np.roll(faces, 1, axis=1), process=False)
    perm = rng.permutation(len(vertices))
    inverse = np.argsort(perm)
    yield 'vertex_index_permutation', trimesh.Trimesh(vertices[perm], inverse[faces],
                                                      process=False)
    mixed = np.roll(inverse[faces], 2, axis=1)[rng.permutation(len(faces))]
    yield 'all_combined', trimesh.Trimesh(vertices[perm], mixed, process=False)


# --------------------------------------------------------------------------- fingerprint
def _bits(values):
    return b''.join(struct.pack('<d', float(v) or 0.0) for v in values)


def _ring_hash(xy):
    """Hash of the vertex set (start and direction independent)."""
    return hashlib.sha256(_bits([c for p in sorted(map(tuple, xy)) for c in p])).hexdigest()


def fingerprint_run(slicer, mesh, layer_height):
    start = time.perf_counter()
    segments = slicer.generate_planar_segments(
        mesh, layer_height=layer_height, infill=20.0, line_width=LINE_WIDTH,
        include_travel=True, path_step_mm=1e9, tool_tilt_deg=0.0)
    elapsed = time.perf_counter() - start
    perimeters, infill, layer_e, travel_de = [], [], {}, 0.0
    for seg in segments:
        pts = seg.points
        if not pts:
            continue
        de = pts[-1].e - pts[0].e
        if seg.kind == 'travel':
            travel_de = max(travel_de, abs(de))
        else:
            layer_e[seg.layer_id] = layer_e.get(seg.layer_id, 0.0) + de
        xy = np.array([[p.x, p.y] for p in pts])
        if seg.kind == 'external_perimeter':
            ring = xy[:-1] if np.array_equal(xy[0], xy[-1]) else xy
            area = 0.5 * float(np.sum(ring[:, 0] * np.roll(ring[:, 1], -1)
                                      - np.roll(ring[:, 0], -1) * ring[:, 1]))
            perimeters.append({
                'layer': seg.layer_id, 'island': seg.island_id,
                'seam': [float(xy[0, 0]), float(xy[0, 1])],
                'closed': bool(np.array_equal(xy[0], xy[-1])),
                'winding': 'CCW' if area > 0 else 'CW', 'vertices': len(ring),
                'length_mm': float(np.sum(np.linalg.norm(np.diff(xy, axis=0), axis=1))),
                'ring_sha256': _ring_hash(ring), 'ring': ring.tolist()})
        elif seg.kind == 'infill':
            a, b = sorted((tuple(xy[0]), tuple(xy[-1])))
            infill.append((seg.layer_id, *a, *b))
    infill.sort()
    return {'infill': infill,
            'perimeters': perimeters,
            'seam_sha256': hashlib.sha256(json.dumps(
                [(p['layer'], p['island'], p['seam'], p['winding']) for p in perimeters]
            ).encode()).hexdigest(),
            'ring_set_sha256': hashlib.sha256(json.dumps(sorted(
                (p['layer'], p['ring_sha256']) for p in perimeters)).encode()).hexdigest(),
            'infill_sha256': hashlib.sha256(_bits([v for row in infill for v in row])).hexdigest(),
            'layer_e': {str(k): v for k, v in sorted(layer_e.items())},
            'total_e': float(sum(layer_e.values())),
            'travel_max_abs_de': travel_de,
            'seam_candidates': int(sum(p['vertices'] for p in perimeters)),
            'segments': len(segments), 'seconds': elapsed}


def cmd_fingerprint(args):
    root = Path(args.root).resolve() if args.root else ROOT
    slicer, load_stl = _import_core(root)
    out = {'root': str(root), 'models': {}}
    cases = [(name, load_stl(str(path)), h) for name, path, h in real_models()]
    cases += [(name, mesh, 0.5) for name, mesh in synthetic_models().items()]
    for name, mesh, h in cases:
        out['models'][name] = {'layer_height': h, 'variants': {
            vname: fingerprint_run(slicer, vmesh, h) for vname, vmesh in variants(mesh)}}
        v = out['models'][name]['variants']
        stable = len({r['seam_sha256'] for r in v.values()}) == 1
        print(f'{name:45s} seam-invariant={stable}  perimeters={len(v["original"]["perimeters"])}')
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1), encoding='utf-8')
    print('→', path)


# --------------------------------------------------------------------------- compare
GEOMETRY_TOL_MM = 1e-9      # ulp-level cut-point re-rounding only (canonical interpolation)


def _nearest_shift(a, b):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if a.shape != b.shape:
        return math.inf
    if not len(a):
        return 0.0
    worst = 0.0
    for start in range(0, len(a), 2048):
        d = np.abs(a[start:start + 2048, None, :] - b[None, :, :]).max(axis=2)
        worst = max(worst, float(d.min(axis=1).max()))
    return worst


def _max_vertex_shift(base, new):
    worst = 0.0
    for layer in {p['layer'] for p in base} | {p['layer'] for p in new}:
        a = [v for p in base if p['layer'] == layer for v in p['ring']]
        b = [v for p in new if p['layer'] == layer for v in p['ring']]
        worst = max(worst, _nearest_shift(a, b), _nearest_shift(b, a))
    return worst


def _max_infill_shift(base, new):
    if len(base) != len(new):
        return math.inf
    worst = 0.0
    for layer in {row[0] for row in base}:
        a = [row[1:] for row in base if row[0] == layer]
        b = [row[1:] for row in new if row[0] == layer]
        worst = max(worst, _nearest_shift(a, b), _nearest_shift(b, a))
    return worst


def cmd_compare(args):
    base = json.loads(Path(args.base).read_text(encoding='utf-8'))['models']
    new = json.loads(Path(args.new).read_text(encoding='utf-8'))['models']
    report, ok = {}, True
    for name in base:
        bv, nv = base[name]['variants'], new[name]['variants']
        ref = nv['original']
        row = {
            'baseline_seam_variants': len({r['seam_sha256'] for r in bv.values()}),
            'new_seam_variants': len({r['seam_sha256'] for r in nv.values()}),
            'new_bitwise_repeatable_paths': len({(r['seam_sha256'], r['ring_set_sha256'],
                                                  r['infill_sha256']) for r in nv.values()}) == 1,
            'ring_sets_equal_baseline': ref['ring_set_sha256'] == bv['original']['ring_set_sha256'],
            'infill_equal_baseline': ref['infill_sha256'] == bv['original']['infill_sha256'],
            'perimeter_count_equal': len(ref['perimeters']) == len(bv['original']['perimeters']),
            'all_closed': all(p['closed'] for r in nv.values() for p in r['perimeters']),
            'winding_rule_outer_ccw_hole_cw': None,
            'max_loop_length_delta_mm': 0.0, 'max_total_e_rel_delta': 0.0,
            'max_layer_e_abs_delta': 0.0,
            'travel_e_zero': all(r['travel_max_abs_de'] == 0.0 for r in nv.values()),
            'seam_candidates': ref['seam_candidates'],
            'seconds_baseline': bv['original']['seconds'], 'seconds_new': ref['seconds'],
        }
        loops_b = {(p['layer'], p['ring_sha256']): p['length_mm'] for p in bv['original']['perimeters']}
        for p in ref['perimeters']:
            other = loops_b.get((p['layer'], p['ring_sha256']))
            if other is not None:
                row['max_loop_length_delta_mm'] = max(row['max_loop_length_delta_mm'],
                                                      abs(other - p['length_mm']))
        for r in nv.values():
            row['max_total_e_rel_delta'] = max(row['max_total_e_rel_delta'], abs(
                r['total_e'] - bv['original']['total_e']) / max(bv['original']['total_e'], 1e-300))
            for k, value in bv['original']['layer_e'].items():
                row['max_layer_e_abs_delta'] = max(row['max_layer_e_abs_delta'],
                                                   abs(r['layer_e'][k] - value))
        row['baseline_ring_set_variants'] = len({r['ring_set_sha256'] for r in bv.values()})
        row['max_vertex_shift_mm'] = _max_vertex_shift(bv['original']['perimeters'],
                                                      ref['perimeters'])
        row['max_infill_endpoint_shift_mm'] = _max_infill_shift(bv['original']['infill'],
                                                               ref['infill'])
        row['passed'] = bool(
            row['new_seam_variants'] == 1 and row['new_bitwise_repeatable_paths']
            and row['max_vertex_shift_mm'] <= GEOMETRY_TOL_MM
            and row['max_infill_endpoint_shift_mm'] <= GEOMETRY_TOL_MM
            and row['perimeter_count_equal']
            and row['all_closed'] and row['travel_e_zero']
            and row['max_loop_length_delta_mm'] <= 1e-9 and row['max_total_e_rel_delta'] <= 1e-12)
        ok &= row['passed']
        report[name] = row
        print(f"{name:45s} base={row['baseline_seam_variants']} new={row['new_seam_variants']} "
              f"rings={row['ring_sets_equal_baseline']}/{row['max_vertex_shift_mm']:.1e} "
              f"infill={row['infill_equal_baseline']}/{row['max_infill_endpoint_shift_mm']:.1e} "
              f"baseRingVar={row['baseline_ring_set_variants']} "
              f"dL={row['max_loop_length_delta_mm']:.1e} dE={row['max_total_e_rel_delta']:.1e} "
              f"pass={row['passed']}")
    report['ALL_OK'] = bool(ok)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'compare.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    print('ALL_OK =', ok)
    return 0 if ok else 1


# --------------------------------------------------------------------------- bench
def cmd_bench(args):
    root = Path(args.root).resolve() if args.root else ROOT
    slicer, load_stl = _import_core(root)
    seam = getattr(slicer, '_seam', None)        # absent in the pre-MATH-07 baseline
    rows = {}
    for name, path, h in real_models():
        mesh = load_stl(str(path))
        calls = {'n': 0, 's': 0.0}
        original = seam.select_layer_seams if seam else None

        def timed(*a, **k):
            t = time.perf_counter()
            try:
                return original(*a, **k)
            finally:
                calls['n'] += 1
                calls['s'] += time.perf_counter() - t
        if seam:
            seam.select_layer_seams = timed
        times = []
        for _ in range(args.repeat):
            t = time.perf_counter()
            slicer.generate_planar_segments(mesh, layer_height=h, infill=20.0,
                                            line_width=LINE_WIDTH, include_travel=True)
            times.append(time.perf_counter() - t)
        if seam:
            seam.select_layer_seams = original
        tracemalloc.start()
        slicer.generate_planar_segments(mesh, layer_height=h, infill=20.0,
                                        line_width=LINE_WIDTH, include_travel=True)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        rows[name] = {'layer_height': h, 'median_s': float(np.median(times)),
                      'seam_kernel_s_per_run': calls['s'] / args.repeat,
                      'seam_kernel_calls_per_run': calls['n'] // args.repeat,
                      'peak_mb': peak / 2 ** 20}
        print(name, rows[name])
    meta = {'python': platform.python_version(), 'numpy': np.__version__,
            'platform': platform.platform(), 'repeat': args.repeat, 'root': str(root)}
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'meta': meta, 'models': rows}, indent=1), encoding='utf-8')
    print('→', path)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    f = sub.add_parser('fingerprint')
    f.add_argument('--root')
    f.add_argument('--out', default=str(OUT / 'fingerprint_new.json'))
    c = sub.add_parser('compare')
    c.add_argument('base')
    c.add_argument('new')
    b = sub.add_parser('bench')
    b.add_argument('--root')
    b.add_argument('--repeat', type=int, default=3)
    b.add_argument('--out', default=str(OUT / 'bench_new.json'))
    args = parser.parse_args()
    if args.cmd == 'fingerprint':
        cmd_fingerprint(args)
    elif args.cmd == 'compare':
        raise SystemExit(cmd_compare(args))
    else:
        cmd_bench(args)


if __name__ == '__main__':
    tempfile.tempdir = tempfile.gettempdir()
    main()
