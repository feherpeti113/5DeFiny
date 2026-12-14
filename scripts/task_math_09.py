"""TASK-MATH-09 – Páronkénti pontkeresés leváltása: orákulum, összevetés, mérés.

    python scripts/task_math_09.py oracle [--root DIR] --out FILE   # teljes kimenet-hash
    python scripts/task_math_09.py compare BASE.json NEW.json       # bitazonosság
    python scripts/task_math_09.py queries                          # rács ↔ kimerítő keresés
    python scripts/task_math_09.py bench --base DIR [--rounds N]    # váltakozó mérés

A cél a ``slicer._point_coverage_xy`` (rétegtámasz, fix sugarú létezés-lekérdezés).
Az orákulum a planáris szeletelő teljes kimenetét és az igazítási metaadatot
(``return_alignment``: overlap, original_overlap, shift) hash-eli bitre, a kalibrációs
raszterét is; hibánál a kivétel típusát és diagnosztikáját. A ``queries`` a szeletelés
valódi lekérdezéseit rögzíti, és mindegyiket a független kimerítő kereséssel veti
össze. Kimenet: ``headless_results/task_math_09/``. G-kód nincs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import task_math_08 as t8                                          # noqa: E402  (helpers only)

OUT = ROOT / 'headless_results' / 'task_math_09'
PATH_STEP = 5.0


def islands(rows=15, cols=20, pitch=10.0):
    """Sparse first layer: 300 disjoint small cylinders on a 10 mm grid (200 × 150 mm)."""
    import trimesh
    parts = []
    for i in range(rows):
        for j in range(cols):
            c = trimesh.creation.cylinder(radius=1.5, height=2.0, sections=32)
            c.apply_translation((j * pitch - 95.0, i * pitch - 70.0, 1.0))
            parts.append(c)
    return trimesh.util.concatenate(parts)


def models():
    import trimesh
    from core.mesh_io import load_stl
    fx = ROOT / 'tests' / 'fixtures'
    yield 'box proba_20x20x5.stl', load_stl(str(fx / 'proba_20x20x5.stl')), 0.25, {}
    yield 'modellsphere.stl', load_stl(str(ROOT / 'modellsphere.stl')), 1.0, {}
    torus = load_stl(str(ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models'
                         / 'demo_torus.stl'))
    yield 'demo_torus.stl', torus, 1.0, {}
    yield 'demo_torus.stl bed_tilt 10°', torus, 1.0, {'bed_tilt_deg': 10.0,
                                                      'bed_rotation_deg': 30.0}
    yield 'definy test.stl', load_stl(str(ROOT / 'definy test.stl')), 0.5, {}
    yield 'definy test snakes.stl (hibás topológia)', load_stl(
        str(ROOT / 'definy test snakes.stl')), 0.5, {}
    yield 'icosphere s6 (81920 tri)', trimesh.creation.icosphere(6, 20.0), 0.2, {}
    yield 'cylinder 2000 sections (dense layer)', trimesh.creation.cylinder(
        radius=20, height=2, sections=2000), 0.5, {}
    yield 'sparse 300 islands', islands(), 0.5, {}
    far = trimesh.creation.box((20, 10, 2))
    far.apply_translation((1e6, -1e6, 0))
    yield 'box offset (1e6, -1e6)', far, 0.5, {}


def _planar(slicer, mesh, h, kw):
    segments, alignment = slicer.generate_planar_segments(
        mesh, layer_height=h, infill=20.0, line_width=0.4, include_travel=True,
        path_step_mm=PATH_STEP, return_alignment=True, **kw)
    keep = {k: alignment[k] for k in ('overlap', 'original_overlap', 'shift')}
    return segments, keep


def _run(fn):
    start = time.perf_counter()
    try:
        segments, extra = fn()
        return {'status': 'OK', 'sha256': t8._digest(segments), 'segments': len(segments),
                'alignment': repr(extra), 'seconds': time.perf_counter() - start}
    except ValueError as exc:            # domain failures only; bugs must surface
        diag = getattr(exc, 'diagnostics', None)
        return {'status': type(exc).__name__, 'message': str(exc),
                'diagnostics_sha256': hashlib.sha256(json.dumps(
                    diag, sort_keys=True, default=repr).encode()).hexdigest(),
                'seconds': time.perf_counter() - start}


def cmd_oracle(args):
    root = Path(args.root).resolve() if args.root else ROOT
    t8._setup(root)
    from core import slicer
    from core.machine import calibration
    result = {'root': str(root), 'models': {}}
    for name, mesh, h, kw in models():
        row = {'layer_height': h, 'faces': int(len(mesh.faces)), 'kwargs': kw}
        for vname, vmesh in t8.variants(mesh):
            row['planar:' + vname] = _run(lambda: _planar(slicer, vmesh, h, kw))
        if not kw:
            row['calibration:original'] = _run(lambda: (
                calibration.generate_mesh_raster_segments(
                    mesh, layer_height=h, infill=20.0, line_width=0.4,
                    path_step_mm=PATH_STEP), None))
        result['models'][name] = row
        print(name, {k: (v['status'], (v.get('sha256') or v.get('diagnostics_sha256'))[:12])
                     for k, v in row.items() if isinstance(v, dict) and 'status' in v},
              flush=True)
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1), encoding='utf-8')
    print('→', path)


def cmd_compare(args):
    base = json.loads(Path(args.base).read_text(encoding='utf-8'))['models']
    new = json.loads(Path(args.new).read_text(encoding='utf-8'))['models']
    ok, report = True, {}
    for name, row in base.items():
        for key, b in row.items():
            if not (isinstance(b, dict) and 'status' in b):
                continue
            n = new[name][key]
            same = all(b.get(f) == n.get(f) for f in ('status', 'sha256', 'segments',
                                                      'alignment', 'message',
                                                      'diagnostics_sha256'))
            report[f'{name} | {key}'] = {'equal': same, 'status': n['status'],
                                         'seconds_base': b['seconds'],
                                         'seconds_new': n['seconds']}
            ok &= same
            if not same:
                print('DIFF', name, key)
        planar = {(v.get('sha256'), v.get('alignment'), v.get('diagnostics_sha256'))
                  for k, v in new[name].items() if k.startswith('planar:')}
        report[f'{name} | M07 invariance'] = {'equal': len(planar) == 1}
        ok &= len(planar) == 1
    report['ALL_OK'] = bool(ok)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'compare.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    print('ALL_OK =', ok, f'({sum(1 for k in report if k != "ALL_OK")} ellenőrzés)')
    return 0 if ok else 1


def cmd_queries(args):
    """Every real coverage query of the slicer: grid vs independent exhaustive search."""
    t8._setup(ROOT)
    import numpy as np
    from core import slicer
    from core.slicing import point_grid as pg
    rows, ok = {}, True
    for name, mesh, h, kw in models():
        captured = []
        original = slicer._point_coverage_xy

        def spy(current, support, radius):
            captured.append((np.array(current, dtype=float).reshape(-1, 2),
                             np.array(support, dtype=float).reshape(-1, 2), radius))
            return original(current, support, radius)
        slicer._point_coverage_xy = spy
        try:
            _planar(slicer, mesh, h, kw)
        except ValueError:
            pass
        finally:
            slicer._point_coverage_xy = original
        equal, pairs, full, t_grid, t_exh, modes = True, 0, 0, 0.0, 0.0, set()
        for current, support, radius in captured:
            t0 = time.perf_counter()
            grid = pg.SupportGrid(support, radius)
            got = grid.coverage(current)
            t_grid += time.perf_counter() - t0
            equal &= pg.coverage(current, support, radius) == got     # dispatcher
            t0 = time.perf_counter()
            ref = pg.coverage_exhaustive(current, support, radius)
            t_exh += time.perf_counter() - t0
            mask = grid.covered(current)
            if mask is not None and len(current) and len(support):
                d2 = ((current[:, None, :] - support[None, :, :]) ** 2).sum(axis=2) \
                    if len(current) * len(support) <= 4e6 else None
                if d2 is not None:
                    equal &= bool(np.array_equal(mask, (d2 <= radius * radius).any(axis=1)))
            equal &= got == ref
            pairs += grid.pairs_tested
            full += len(current) * len(support)
            modes.add(grid.mode)
        rows[name] = {'queries': len(captured), 'equal_to_exhaustive': bool(equal),
                      'modes': sorted(modes), 'grid_pairs': pairs, 'exhaustive_pairs': full,
                      'grid_s': t_grid, 'exhaustive_s': t_exh,
                      'points_current': int(captured[0][0].shape[0]) if captured else 0,
                      'points_support': int(captured[0][1].shape[0]) if captured else 0}
        ok &= equal
        print(f'{name:42s} q={len(captured)} equal={equal} modes={sorted(modes)} '
              f'pairs {pairs:,}/{full:,} grid {t_grid:.3f}s exh {t_exh:.3f}s', flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'queries.json').write_text(json.dumps(rows, indent=1), encoding='utf-8')
    return 0 if ok else 1


_BENCH_CHILD = r'''
import sys, time, json, tracemalloc
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])
import task_math_09 as t
t.t8._setup(sys.argv[3])
from core import slicer
want = set(json.loads(sys.argv[4]))
out = {}
for name, mesh, h, kw in t.models():
    if name not in want:
        continue
    row = {}
    start = time.perf_counter()
    try:
        t._planar(slicer, mesh, h, kw)
        row['planar'] = time.perf_counter() - start
    except ValueError:
        row['planar'] = None
    if sys.argv[5] == 'tracemalloc':
        tracemalloc.start()
        try:
            t._planar(slicer, mesh, h, kw)
        except ValueError:
            pass
        row['planar_peak_mb'] = tracemalloc.get_traced_memory()[1] / 2 ** 20
        tracemalloc.stop()
    out[name] = row
import resource
rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
for row in out.values():
    row['process_maxrss_mb'] = rss / 2 ** 20 if sys.platform == 'darwin' else rss / 2 ** 10
print(json.dumps(out))
'''


def cmd_bench(args):
    names = args.model or ['box proba_20x20x5.stl', 'demo_torus.stl', 'definy test.stl',
                           'sparse 300 islands', 'cylinder 2000 sections (dense layer)']
    trees = {'baseline': str(Path(args.base).resolve()), 'new': str(ROOT)}
    samples = {k: {} for k in trees}
    for round_ in range(args.rounds):
        for label in (('baseline', 'new') if round_ % 2 == 0 else ('new', 'baseline')):
            res = subprocess.run([sys.executable, '-B', '-c', _BENCH_CHILD,
                                  str(t8._source(trees[label])), str(ROOT / 'scripts'),
                                  trees[label], json.dumps(names), args.memory],
                                 capture_output=True, text=True, check=True)
            for name, row in json.loads(res.stdout.strip().splitlines()[-1]).items():
                for key, value in row.items():
                    samples[label].setdefault(name, {}).setdefault(key, []).append(value)
            print(f'round {round_ + 1} {label} done', flush=True)
    summary = {}
    for name in names:
        summary[name] = {}
        for key in samples['baseline'][name]:
            row = {}
            for label in trees:
                vals = [v for v in samples[label][name][key] if v is not None]
                row[label] = ({'median': statistics.median(vals), 'min': min(vals),
                               'max': max(vals), 'n': len(vals)} if vals else None)
            summary[name][key] = row
            if row['baseline'] and row['new']:
                b, n = row['baseline']['median'], row['new']['median']
                print(f'{name:40s} {key:15s} base {b:9.4f} new {n:9.4f} '
                      f'({(n / b - 1) * 100:+.1f}%)  spread base '
                      f'{row["baseline"]["min"]:.4f}–{row["baseline"]["max"]:.4f} new '
                      f'{row["new"]["min"]:.4f}–{row["new"]["max"]:.4f}')
    meta = {'python': platform.python_version(), 'platform': platform.platform(),
            'rounds': args.rounds, 'path_step_mm': PATH_STEP, 'baseline_root': trees['baseline'],
            'memory': args.memory}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / args.out).write_text(json.dumps({'meta': meta, 'summary': summary,
                                                'samples': samples}, indent=1), encoding='utf-8')
    print('→', OUT / args.out)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    o = sub.add_parser('oracle')
    o.add_argument('--root')
    o.add_argument('--out', default=str(OUT / 'oracle_new.json'))
    c = sub.add_parser('compare')
    c.add_argument('base')
    c.add_argument('new')
    sub.add_parser('queries')
    b = sub.add_parser('bench')
    b.add_argument('--base', required=True)
    b.add_argument('--rounds', type=int, default=6)
    b.add_argument('--model', action='append')
    b.add_argument('--memory', choices=('tracemalloc', 'rss'), default='tracemalloc')
    b.add_argument('--out', default='bench.json')
    args = parser.parse_args()
    if args.cmd == 'oracle':
        cmd_oracle(args)
    elif args.cmd == 'compare':
        raise SystemExit(cmd_compare(args))
    elif args.cmd == 'queries':
        raise SystemExit(cmd_queries(args))
    else:
        cmd_bench(args)


if __name__ == '__main__':
    main()
