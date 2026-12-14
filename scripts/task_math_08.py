"""TASK-MATH-08 – Háromszögek indexelése: orákulum, összevetés, mérés.

    python scripts/task_math_08.py oracle [--root DIR] --out FILE   # teljes kimenet-hash
    python scripts/task_math_08.py compare BASE.json NEW.json       # bitazonosság
    python scripts/task_math_08.py bench --base DIR [--rounds N]    # váltakozó mérés
    python scripts/task_math_08.py candidates                       # index ↔ teljes szkennelés

``--root`` egy repó-gyökér (pl. a MATH-07 pillanatkép exportja); a ``core`` csomag az
ottani aktív forrásból töltődik. Az orákulum a planáris szeletelő és a kalibrációs
raszter teljes kimenetét hash-eli (szegmensfajta, réteg, sziget, minden pont x, y, z,
nx, ny, nz, e, feed bitre), hibás hálónál a kivétel típusát és diagnosztikáját.
Kimenet: ``headless_results/task_math_08/``. G-kód nincs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import statistics
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_08'
SEED = 20261128
PATH_STEP = 5.0


def _source(root):
    version = (Path(root) / 'VERSION').read_text(encoding='utf-8').strip()
    return Path(root) / 'versions' / f'v{version}' / 'source'


def _setup(root):
    sys.path.insert(0, str(_source(root)))


def sparse_tower(count=200, pitch=2.0):
    """Large-extent sparse mesh: small boxes on a tall helix (few triangles per layer)."""
    import numpy as np
    import trimesh
    parts = []
    for k in range(count):
        box = trimesh.creation.box((2.0, 2.0, 1.0))
        angle = k * 0.4
        box.apply_translation((20 * np.cos(angle), 20 * np.sin(angle), k * pitch))
        parts.append(box)
    return trimesh.util.concatenate(parts)


def models():
    import trimesh
    from core.mesh_io import load_stl
    fx = ROOT / 'tests' / 'fixtures'
    yield 'box proba_20x20x5.stl', load_stl(str(fx / 'proba_20x20x5.stl')), 0.25
    yield 'modellsphere.stl', load_stl(str(ROOT / 'modellsphere.stl')), 1.0
    yield 'demo_torus.stl', load_stl(str(ROOT / 'headless_results' / 'task_02_07_06b_vis_01'
                                         / 'models' / 'demo_torus.stl')), 1.0
    yield 'definy test.stl', load_stl(str(ROOT / 'definy test.stl')), 0.5
    yield 'definy test snakes.stl (hibás topológia)', load_stl(
        str(ROOT / 'definy test snakes.stl')), 0.5
    yield 'synthetic sparse helix tower (2400 tri)', sparse_tower(), 0.5
    yield 'icosphere s6 (81920 tri, dense)', trimesh.creation.icosphere(6, 20.0), 0.2
    yield 'icosphere s7 (327680 tri, hibás topológia)', trimesh.creation.icosphere(7, 20.0), 0.2


def variants(mesh):
    import numpy as np
    import trimesh
    rng = np.random.default_rng(SEED)
    v, f = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    yield 'original', mesh
    yield 'face_permutation', trimesh.Trimesh(v, f[rng.permutation(len(f))], process=False)
    yield 'vertex_rotation', trimesh.Trimesh(v, np.roll(f, 1, axis=1), process=False)


def _digest(segments):
    h = hashlib.sha256()
    for s in segments:
        h.update(repr((s.kind, s.layer_id, s.island_id, bool(s.extruding))).encode())
        h.update(b''.join(struct.pack('<9d', p.layer, p.x, p.y, p.z, p.nx, p.ny, p.nz, p.e,
                                      p.f) for p in s.points))
    return h.hexdigest()


def _run(fn):
    start = time.perf_counter()
    try:
        segments = fn()
        return {'status': 'OK', 'sha256': _digest(segments), 'segments': len(segments),
                'seconds': time.perf_counter() - start}
    except ValueError as exc:            # domain failures (ContourTopologyError, …) only
        diag = getattr(exc, 'diagnostics', None)
        return {'status': type(exc).__name__, 'message': str(exc),
                'diagnostics_sha256': hashlib.sha256(json.dumps(
                    diag, sort_keys=True, default=repr).encode()).hexdigest(),
                'seconds': time.perf_counter() - start}


def cmd_oracle(args):
    root = Path(args.root).resolve() if args.root else ROOT
    _setup(root)
    from core import slicer
    from core.machine import calibration
    result = {'root': str(root), 'models': {}}
    for name, mesh, h in models():
        row = {'layer_height': h, 'faces': int(len(mesh.faces))}
        for vname, vmesh in variants(mesh):
            row['planar:' + vname] = _run(lambda: slicer.generate_planar_segments(
                vmesh, layer_height=h, infill=20.0, line_width=0.4, include_travel=True,
                path_step_mm=PATH_STEP))
        row['calibration:original'] = _run(lambda: calibration.generate_mesh_raster_segments(
            mesh, layer_height=h, infill=20.0, line_width=0.4, path_step_mm=PATH_STEP))
        result['models'][name] = row
        print(name, {k: (v['status'], v.get('sha256', v.get('diagnostics_sha256'))[:12])
                     for k, v in row.items() if isinstance(v, dict)}, flush=True)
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
            if not isinstance(b, dict):
                continue
            n = new[name][key]
            same = all(b.get(f) == n.get(f) for f in
                       ('status', 'sha256', 'segments', 'message', 'diagnostics_sha256'))
            report[f'{name} | {key}'] = {'equal': same, 'status': n['status'],
                                         'seconds_base': b['seconds'], 'seconds_new': n['seconds']}
            ok &= same
            if not same:
                print('DIFF', name, key)
        planar = {row[k].get('sha256', row[k].get('diagnostics_sha256'))
                  for k in new[name] if k.startswith('planar:')}
        report[f'{name} | M07 invariance'] = {'equal': len(planar) == 1}
        ok &= len(planar) == 1
    report['ALL_OK'] = bool(ok)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'compare.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    print('ALL_OK =', ok, f'({sum(1 for k in report if k != "ALL_OK")} ellenőrzés)')
    return 0 if ok else 1


# --------------------------------------------------------------------------- bench
_BENCH_CHILD = r'''
import sys, time, json, tracemalloc
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])
import task_math_08 as t
t._setup(sys.argv[3])
from core import slicer
from core.machine import calibration
want = set(json.loads(sys.argv[4]))
out = {}
for name, mesh, h in t.models():
    if name not in want:
        continue
    row = {}
    for label, fn in (('planar', lambda: slicer.generate_planar_segments(
            mesh, layer_height=h, infill=20.0, line_width=0.4, include_travel=True,
            path_step_mm=t.PATH_STEP)),
            ('calibration', lambda: calibration.generate_mesh_raster_segments(
            mesh, layer_height=h, infill=20.0, line_width=0.4, path_step_mm=t.PATH_STEP))):
        try:
            start = time.perf_counter(); fn(); row[label] = time.perf_counter() - start
        except Exception as exc:
            row[label] = None
    tracemalloc.start()
    try:
        slicer.generate_planar_segments(mesh, layer_height=h, infill=20.0, line_width=0.4,
                                        include_travel=True, path_step_mm=t.PATH_STEP)
    except Exception:
        pass
    row['planar_peak_mb'] = tracemalloc.get_traced_memory()[1] / 2 ** 20
    tracemalloc.stop()
    out[name] = row
print(json.dumps(out))
'''


def cmd_bench(args):
    names = args.model or ['box proba_20x20x5.stl', 'demo_torus.stl', 'definy test.stl',
                           'synthetic sparse helix tower (2400 tri)',
                           'icosphere s6 (81920 tri, dense)']
    trees = {'baseline': str(Path(args.base).resolve()), 'new': str(ROOT)}
    samples = {k: {} for k in trees}
    for round_ in range(args.rounds):
        for label in (('baseline', 'new') if round_ % 2 == 0 else ('new', 'baseline')):
            res = subprocess.run([sys.executable, '-B', '-c', _BENCH_CHILD,
                                  str(_source(trees[label])), str(ROOT / 'scripts'),
                                  trees[label], json.dumps(names)],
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
                print(f'{name:42s} {key:16s} base {b:9.4f} new {n:9.4f} '
                      f'({(n / b - 1) * 100:+.1f}%)  spread base '
                      f'{row["baseline"]["min"]:.4f}–{row["baseline"]["max"]:.4f} new '
                      f'{row["new"]["min"]:.4f}–{row["new"]["max"]:.4f}')
    meta = {'python': platform.python_version(), 'platform': platform.platform(),
            'rounds': args.rounds, 'path_step_mm': PATH_STEP, 'baseline_root': trees['baseline']}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'bench.json').write_text(json.dumps({'meta': meta, 'summary': summary,
                                                'samples': samples}, indent=1), encoding='utf-8')
    print('→', OUT / 'bench.json')


def cmd_candidates(args):
    """Index vs independent exhaustive scan on the real slicer queries; build/query cost."""
    _setup(ROOT)
    import numpy as np
    from core import slicer
    from core.slicing import triangle_index as ti
    rows = {}
    for name, mesh, h in models():
        tri = np.asarray(mesh.triangles, dtype=float)
        bounds = np.asarray(mesh.bounds, dtype=float)
        tol = max(float(np.ptp(bounds, axis=0).max()) * 1e-7, 1e-8)
        z_min, z_max = map(float, bounds[:, 2])
        z_lo = np.min(tri[:, :, 2], axis=1) - z_min
        z_hi = np.max(tri[:, :, 2], axis=1) - z_min
        layers = list(slicer._planar_layers(z_min, z_max, h))
        eps = [min(tol * 0.1, th * 0.25) for _, th in layers]
        lo = [z - e for (z, _), e in zip(layers, eps)]
        hi = [z + e for (z, _), e in zip(layers, eps)]
        t0 = time.perf_counter()
        index = ti.ZIntervalIndex(z_lo, z_hi, lo, hi)
        build = time.perf_counter() - t0
        t0 = time.perf_counter()
        got = [index.candidates(k) for k in range(len(layers))]
        query = time.perf_counter() - t0
        t0 = time.perf_counter()
        ref = [np.flatnonzero([(a <= q1) and (b >= q0) for a, b in zip(z_lo, z_hi)])
               for q0, q1 in zip(lo, hi)] if len(tri) * len(layers) <= 3e6 else \
            [ti.full_scan(z_lo, z_hi, q0, q1) for q0, q1 in zip(lo, hi)]
        scan = time.perf_counter() - t0
        equal = all(np.array_equal(a, b) for a, b in zip(got, ref))
        rows[name] = {**index.stats(), 'equal_to_exhaustive': bool(equal),
                      'oracle': 'python per-triangle' if len(tri) * len(layers) <= 3e6
                      else 'numpy full_scan',
                      'build_s': build, 'query_all_s': query, 'full_scan_s': scan,
                      'reduction_vs_full_scan': 1 - index.entries / max(1, len(tri) * len(layers))}
        print(f'{name:45s} equal={equal} mode={index.mode} C={index.entries} '
              f'T·L={len(tri) * len(layers)} build={build * 1e3:.2f}ms '
              f'query={query * 1e3:.2f}ms bytes={index.nbytes}')
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'candidates.json').write_text(json.dumps(rows, indent=1), encoding='utf-8')
    return 0 if all(r['equal_to_exhaustive'] for r in rows.values()) else 1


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
    b = sub.add_parser('bench')
    b.add_argument('--base', required=True)
    b.add_argument('--rounds', type=int, default=6)
    b.add_argument('--model', action='append')
    sub.add_parser('candidates')
    args = parser.parse_args()
    if args.cmd == 'oracle':
        cmd_oracle(args)
    elif args.cmd == 'compare':
        raise SystemExit(cmd_compare(args))
    elif args.cmd == 'bench':
        cmd_bench(args)
    else:
        raise SystemExit(cmd_candidates(args))


if __name__ == '__main__':
    main()
