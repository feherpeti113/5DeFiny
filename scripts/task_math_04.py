"""TASK-MATH-04 – exact geometric SliceCache identity: reproduction and measurements.

    python scripts/task_math_04.py gate0 --label baseline   # before the change
    python scripts/task_math_04.py gate0 --label fixed      # after the change
    python scripts/task_math_04.py bench                    # GATE-3 measurements

``gate0`` evaluates the pre-TASK-MATH-04 key rule (copied verbatim below as
``legacy_key``) on pairs of different planes and runs the live
``LayerSequenceBuilder`` with one shared ``SliceCache``. Every returned section is
compared with a fresh ``slice_mesh`` call of the requested plane. Results are written
to ``headless_results/task_math_04/``. Nothing here produces machine G-code.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import platform
import statistics
import sys
import time
import tracemalloc

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
OUT = ROOT / 'headless_results' / 'task_math_04'
sys.path.insert(0, str(SOURCE))

from core.mesh_io import load_stl                                  # noqa: E402
from core.slicing import reference_layer_sequence as rls           # noqa: E402
from core.slicing import reference_plane_slicing as rps            # noqa: E402


def legacy_key(model_id, direction, tilt, z, max_tilt):
    """The SliceCache.key rule before TASK-MATH-04 (verbatim)."""
    return (model_id, int(direction), round(float(tilt), 9), round(float(z), 9),
            round(float(max_tilt), 9))


def l_prism(step_z=5.0, *, offset=(0.0, 0.0, 0.0)):
    """Closed L-shaped prism: x 0…10 below ``step_z``, x 0…5 above it, y 0…10, z 0…10."""
    poly = np.array([(0.0, 0.0), (10.0, 0.0), (10.0, step_z), (5.0, step_z), (5.0, 10.0),
                     (0.0, 10.0)])
    n = len(poly)
    front = [(x, 0.0, z) for x, z in poly]
    back = [(x, 10.0, z) for x, z in poly]
    vertices = np.array(front + back, dtype=float) + np.asarray(offset, dtype=float)
    faces = []
    for i in range(1, n - 1):                         # fan from vertex 0 (valid for this L)
        faces.append((0, i + 1, i))
        faces.append((n, n + i, n + i + 1))
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, n + j))
        faces.append((i, n + j, n + i))
    return rps.prepare_mesh(vertices=vertices, faces=np.array(faces))


def box_mesh(size=10.0, offset=(0.0, 0.0, 0.0)):
    import trimesh
    m = trimesh.creation.box((size, size, size))
    m.apply_translation(np.asarray(offset, dtype=float) + size / 2.0)
    return rps.prepare_mesh(m)


def section(result):
    """Exact comparable content of a SliceResult."""
    areas = [c.area_mm2 for c in result.contours]
    net = None if result.open_chains else float(sum(
        abs(c.area_mm2) * (1 if c.nesting_depth % 2 == 0 else -1)
        for c in result.contours if c.closed))
    return {
        'plane_z_hex': float(result.plane.z_level_mm).hex(),
        'plane_tilt_hex': float(result.plane.tilt_deg).hex(),
        'status': result.status, 'usable': result.usable,
        'contour_count': result.contour_count, 'open_chains': result.open_chains,
        'nesting': [c.nesting_depth for c in result.contours],
        'points': [len(c.points) for c in result.contours],
        'length_mm': result.total_length_mm, 'net_area_mm2': net, 'areas_mm2': areas,
        'warnings': list(result.warnings), 'segments': result.segment_count,
        'touching_vertices': result.touching_vertices, 'coplanar_faces': result.coplanar_faces,
        'max_contour_point_difference_mm': None}


def same_section(a, b):
    if len(a.contours) != len(b.contours):
        return False
    if section(a) != section(b) or a.plane != b.plane:
        return False
    return all(np.array_equal(x.points, y.points) and np.array_equal(x.points_2d, y.points_2d)
               and x.closed == y.closed and x.nesting_depth == y.nesting_depth
               and x.length_mm == y.length_mm and x.area_mm2 == y.area_mm2
               for x, y in zip(a.contours, b.contours))


def _ordinal(x):
    """Monotone integer index of a finite float64 (adjacent floats differ by one)."""
    bits = int(np.array(x, dtype='<f8').view('<i8'))
    return bits if bits >= 0 else -(bits & 0x7FFFFFFFFFFFFFFF)


def floats_in_bucket(value):
    """Exact number of float64 values x with round(x, 9) == round(value, 9)."""
    target = round(value, 9)

    def edge(direction):
        lo, hi = value, value + direction * 1e-9          # hi is outside the bucket
        while abs(_ordinal(hi) - _ordinal(lo)) > 1:
            mid = (lo + hi) / 2.0
            if round(mid, 9) == target:
                lo = mid
            else:
                hi = mid
        return lo
    return abs(_ordinal(edge(1.0)) - _ordinal(edge(-1.0))) + 1


def sequence_case(name, mesh, params_a, params_b, *, max_tilt=rps.DEFAULT_MAX_TILT_DEG):
    """Two sequences through one shared cache, B compared with a fresh B."""
    cache = rls.SliceCache()
    seq_a = rls.generate_sequence(mesh, 'a', params_a, max_tilt_deg=max_tilt, cache=cache)
    seq_b = rls.generate_sequence(mesh, 'b', params_b, max_tilt_deg=max_tilt, cache=cache)
    fresh_b = rls.generate_sequence(mesh, 'b', params_b, max_tilt_deg=max_tilt)
    la, lb, lf = seq_a.layers[0], seq_b.layers[0], fresh_b.layers[0]
    model_id = 'mdl-' + mesh.representation_sha256
    ka = legacy_key(model_id, la.direction_id, la.tilt_deg, la.z_level_mm, max_tilt)
    # The z requested for B by the builder is the fresh sequence's plane z.
    kb = legacy_key(model_id, lf.direction_id, lf.tilt_deg, lf.z_level_mm, max_tilt)
    diff = None
    if len(lb.slice_result.contours) == len(lf.slice_result.contours) and all(
            x.points.shape == y.points.shape
            for x, y in zip(lb.slice_result.contours, lf.slice_result.contours)):
        diff = max((float(np.max(np.abs(x.points - y.points)))
                    for x, y in zip(lb.slice_result.contours, lf.slice_result.contours)),
                   default=0.0)
    return {
        'case': name,
        'requested_a': {'z_hex': float(la.z_level_mm).hex(), 'z': repr(la.z_level_mm),
                        'tilt': repr(la.tilt_deg)},
        'requested_b': {'z_hex': float(lf.z_level_mm).hex(), 'z': repr(lf.z_level_mm),
                        'tilt': repr(lf.tilt_deg)},
        'legacy_keys_equal': ka == kb,
        'legacy_key': repr(ka),
        'b_cache_hits': seq_b.cache_hits, 'b_slice_calls': seq_b.slice_calls,
        'b_returned_plane_z': repr(lb.z_level_mm),
        'b_returned_equals_fresh': same_section(lb.slice_result, lf.slice_result),
        'b_returned': section(lb.slice_result), 'b_fresh': section(lf.slice_result),
        'b_max_point_difference_mm': diff,
        'cache_stats': cache.stats()}


def gate0(label):
    h = 5.0
    lp = l_prism(h)
    s0 = rls.S0_PLANAR_XY
    cases = [sequence_case(
        'L-prism step face: z = 5 − 3e-10 then z = 5 + 1e-10', lp,
        rls.SequenceParams(mode=s0, step_mm=h - 3e-10, max_layers=1),
        rls.SequenceParams(mode=s0, step_mm=h + 1e-10, max_layers=1))]
    box = box_mesh()
    cases.append(sequence_case(
        'box: one-ULP plane shift z = 5 and nextafter(5)', box,
        rls.SequenceParams(mode=s0, step_mm=5.0, max_layers=1),
        rls.SequenceParams(mode=s0, step_mm=float(np.nextafter(5.0, 6.0)), max_layers=1)))
    cases.append(sequence_case(
        'box: S1 tilt 15° and nextafter(15°)', box,
        rls.SequenceParams(mode=rls.S1_FIXED_TILT, direction_index=3, tilt_deg=15.0,
                           step_mm=3.0, max_layers=1),
        rls.SequenceParams(mode=rls.S1_FIXED_TILT, direction_index=3,
                           tilt_deg=float(np.nextafter(15.0, 16.0)), step_mm=3.0,
                           max_layers=1)))
    big = l_prism(h, offset=(0.0, 0.0, 0.0))
    far = rps.MeshData(big.vertices + np.array([1e6, -1e6, 0.0]), big.faces)
    cases.append(sequence_case(
        'L-prism at |x|,|y| = 1e6: z = 5 − 3e-10 then 5 + 1e-10', far,
        rls.SequenceParams(mode=s0, step_mm=h - 3e-10, max_layers=1),
        rls.SequenceParams(mode=s0, step_mm=h + 1e-10, max_layers=1)))
    # max tilt rounding: 30 and 30 + 4e-10 share the legacy key but differ in `usable`
    # for a plane tilted to exactly 30 + 1e-9 + 2e-10 (the usable slack is 1e-9).
    tilt = 30.0 + 1e-9 + 2e-10
    plane = rps.ReferencePlane.make(1, tilt, 3.0, box.pivot_xy)
    r_low = rps.slice_mesh(box, plane, max_tilt_deg=30.0)
    r_high = rps.slice_mesh(box, plane, max_tilt_deg=30.0 + 4e-10)
    max_tilt_case = {
        'case': 'max tilt 30 vs 30 + 4e-10 at tilt 30 + 1.2e-9',
        'legacy_keys_equal': legacy_key('m', 1, tilt, 3.0, 30.0) ==
        legacy_key('m', 1, tilt, 3.0, 30.0 + 4e-10),
        'usable': [r_low.usable, r_high.usable],
        'warnings': [list(r_low.warnings), list(r_high.warnings)]}
    buckets = {repr(v): floats_in_bucket(v) for v in (5.0, 1e3, 1e5)}
    out = {'label': label, 'python': platform.python_version(), 'numpy': np.__version__,
           'cases': cases, 'max_tilt_case': max_tilt_case,
           'float64_values_per_legacy_bucket': buckets}
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f'gate0_{label}.json'
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    for c in cases:
        print(f"{c['case']}: legacy equal={c['legacy_keys_equal']} hits={c['b_cache_hits']} "
              f"returned==fresh={c['b_returned_equals_fresh']} "
              f"returned area={c['b_returned']['net_area_mm2']} "
              f"fresh area={c['b_fresh']['net_area_mm2']} "
              f"dmax={c['b_max_point_difference_mm']}")
    print('max tilt:', max_tilt_case)
    print('buckets:', buckets)
    print('written', path.relative_to(ROOT))
    return out

def _median_us(fn, items, repeat):
    times = []
    for _ in range(repeat):
        for item in items:
            t0 = time.perf_counter()
            fn(item)
            times.append(time.perf_counter() - t0)
    return statistics.median(times) * 1e6


def _ico_stl(path, subdivisions=6):
    import trimesh
    m = trimesh.creation.icosphere(subdivisions=subdivisions, radius=40.0)
    m.apply_translation((0.0, 0.0, 40.0))
    m.export(path)
    return path


def _flow(mesh, params_list, max_tilts):
    """Run sequences through one cache; verify every hit against a fresh slice."""
    from unittest.mock import patch
    from core import mesh_identity
    cache = rls.SliceCache()
    lookups = hits = false_hits = 0
    legacy, legacy_hits, legacy_false = {}, 0, 0
    seen_exact, exact_repeats = set(), 0
    hash_calls = 0
    real = mesh_identity._mesh_sha256

    def counting(*a, **k):
        nonlocal hash_calls
        hash_calls += 1
        return real(*a, **k)
    md = rps.MeshData(mesh.vertices, mesh.faces)      # fresh object: hash not yet cached
    with patch.object(mesh_identity, '_mesh_sha256', counting):
        for params, max_tilt in zip(params_list, max_tilts):
            seq = rls.generate_sequence(md, 'bench', params, max_tilt_deg=max_tilt,
                                        cache=cache)
            for layer in seq.layers:
                lookups += 1
                plane = layer.slice_result.plane
                lk = legacy_key(seq.model_id, plane.direction_index, plane.tilt_deg,
                                plane.z_level_mm, max_tilt)
                if lk in legacy:
                    legacy_hits += 1
                    if legacy[lk] != (plane, max_tilt):
                        legacy_false += 1
                else:
                    legacy[lk] = (plane, max_tilt)
                exact = (rls._plane_bits(plane), float(max_tilt).hex())
                exact_repeats += exact in seen_exact
                seen_exact.add(exact)
                if layer.cache_hit:
                    hits += 1
                    fresh = rps.slice_mesh(md, plane, max_tilt_deg=max_tilt)
                    if not same_section(layer.slice_result, fresh):
                        false_hits += 1
    return {'lookups': lookups, 'hits': hits, 'hit_rate': hits / lookups if lookups else 0.0,
            'exact_repeats': exact_repeats, 'missed_exact_repeats': exact_repeats - hits,
            'false_hits': false_hits, 'false_hit_rate': false_hits / max(hits, 1),
            'legacy_hits': legacy_hits, 'legacy_false_hits': legacy_false,
            'legacy_false_hit_rate': legacy_false / max(legacy_hits, 1),
            'mesh_hash_computations': hash_calls, 'cache': cache.stats()}


def bench():
    import tempfile
    tmp = tempfile.TemporaryDirectory(prefix='task-math-04-')
    models = [('automatic_follow_cube.stl', ROOT / 'tests' / 'fixtures' /
               'automatic_follow_cube.stl'),
              ('modellsphere.stl', ROOT / 'modellsphere.stl'),
              ('definy test snakes.stl', ROOT / 'definy test snakes.stl'),
              ('icosphere_s6 (generated binary STL)', _ico_stl(Path(tmp.name) / 'ico6.stl'))]
    rows = []
    for name, path in models:
        mesh = rps.prepare_mesh(load_stl(path))
        height = float(mesh.bounds[1][2] - mesh.bounds[0][2])
        step = height / 40.0
        base = rls.SequenceParams(mode=rls.S1_FIXED_TILT, direction_index=3, tilt_deg=15.0,
                                  step_mm=step)
        seq = rls.generate_sequence(mesh, 'bench', base)
        layer_planes = [l.slice_result.plane for l in seq.layers]
        sha = mesh.representation_sha256
        repeat = 5 if len(mesh.faces) > 10000 else 20
        key_us = _median_us(lambda pl: rls.SliceCache.key(sha, pl, 30.0), layer_planes, repeat)
        legacy_us = _median_us(lambda pl: legacy_key('mdl-' + sha, pl.direction_index,
                                                     pl.tilt_deg, pl.z_level_mm, 30.0),
                               layer_planes, repeat)
        slice_us = _median_us(lambda pl: rps.slice_mesh(mesh, pl, max_tilt_deg=30.0),
                              layer_planes, max(1, repeat // 4))
        cache = rls.SliceCache()
        keys = [rls.SliceCache.key(sha, pl, 30.0) for pl in layer_planes]
        results = [rps.slice_mesh(mesh, pl, max_tilt_deg=30.0) for pl in layer_planes]
        put_us = _median_us(lambda kr: cache.put(*kr), list(zip(keys, results)), 1)
        hit_us = _median_us(cache.get, keys, repeat)
        key_and_hit_us = _median_us(lambda pl: cache.get(rls.SliceCache.key(sha, pl, 30.0)),
                                    layer_planes, repeat)
        # memory of a filled cache (snapshot copies) measured with tracemalloc
        tracemalloc.start()
        before = tracemalloc.take_snapshot()
        mem_cache = rls.SliceCache()
        for k, r in zip(keys, results):
            mem_cache.put(k, r)
        after = tracemalloc.take_snapshot()
        tracemalloc.stop()
        traced = sum(st.size_diff for st in after.compare_to(before, 'filename'))
        result_array_bytes = sum(c.points.nbytes + c.points_2d.nbytes
                                 for r in results for c in r.contours)
        # sequences: cold, repeat, finer step (half the planes shared), other max tilt,
        # and an adversarial 1e-10 mm step perturbation (legacy keys collide)
        flow = _flow(mesh, [base, base, rls.SequenceParams(
            mode=rls.S1_FIXED_TILT, direction_index=3, tilt_deg=15.0, step_mm=step / 2.0),
            base], [30.0, 30.0, 30.0, 20.0])
        adversarial = _flow(mesh, [base, rls.SequenceParams(
            mode=rls.S1_FIXED_TILT, direction_index=3, tilt_deg=15.0, step_mm=step + 1e-10)],
            [30.0, 30.0])
        t0 = time.perf_counter()
        rls.generate_sequence(mesh, 'b', base)
        uncached_seq_ms = (time.perf_counter() - t0) * 1e3
        warm = rls.SliceCache()
        rls.generate_sequence(mesh, 'b', base, cache=warm)
        t0 = time.perf_counter()
        rls.generate_sequence(mesh, 'b', base, cache=warm)
        cached_seq_ms = (time.perf_counter() - t0) * 1e3
        rows.append({
            'model': name, 'vertices': len(mesh.vertices), 'faces': len(mesh.faces),
            'layers': len(layer_planes), 'step_mm': step,
            'contour_points_per_layer': sum(len(c.points) for r in results
                                            for c in r.contours) / max(len(results), 1),
            'key_us': key_us, 'legacy_key_us': legacy_us, 'cache_put_us': put_us,
            'cache_hit_us': hit_us, 'key_plus_hit_us': key_and_hit_us,
            'uncached_slice_us': slice_us, 'speedup_key_plus_hit': slice_us / key_and_hit_us,
            'sequence_uncached_ms': uncached_seq_ms, 'sequence_all_hits_ms': cached_seq_ms,
            'cache_array_bytes': mem_cache.approx_bytes(), 'cache_traced_bytes': traced,
            'result_array_bytes': result_array_bytes,
            'traced_bytes_per_entry': traced / max(len(keys), 1),
            'flow': flow, 'adversarial_flow': adversarial})
        r = rows[-1]
        print(f"{name}: F={r['faces']} layers={r['layers']} key={key_us:.1f}us "
              f"legacy={legacy_us:.2f}us hit={hit_us:.1f}us key+hit={key_and_hit_us:.1f}us "
              f"slice={slice_us:.1f}us seq {uncached_seq_ms:.1f}→{cached_seq_ms:.1f}ms "
              f"mem={traced}B arrays={mem_cache.approx_bytes()}B "
              f"flow hit={flow['hits']}/{flow['lookups']} exact={flow['exact_repeats']} "
              f"false={flow['false_hits']} legacy hits={flow['legacy_hits']} "
              f"legacy false={flow['legacy_false_hits']} | adv hits={adversarial['hits']} "
              f"legacy false={adversarial['legacy_false_hits']}/{adversarial['legacy_hits']} "
              f"hash calls={flow['mesh_hash_computations']}")
    out = {'python': platform.python_version(), 'numpy': np.__version__,
           'platform': platform.platform(), 'rows': rows}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'bench.json').write_text(json.dumps(out, indent=2, ensure_ascii=False) + '\n',
                                    encoding='utf-8')
    tmp.cleanup()
    print('written', (OUT / 'bench.json').relative_to(ROOT))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    g = sub.add_parser('gate0')
    g.add_argument('--label', required=True)
    sub.add_parser('bench')
    args = parser.parse_args()
    if args.cmd == 'gate0':
        gate0(args.label)
    else:
        bench()


if __name__ == '__main__':
    main()
