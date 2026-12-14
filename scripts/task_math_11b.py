"""TASK-MATH-11B – Geometry-preserving layer alignment: reproduction and scoped checks.

Commands (all write to ``headless_results/task_math_11b``):

  reproduce --source DIR         G0: the M11 legacy behaviour on the frozen pre-11B core
                                 (inset violation, triangulation dependence, marginal gain)
  legacy --source DIR --out F    small representative cases; on the pre-11B core the
                                 default, on the active core LEGACY_VERTEX_SHIFT_V0 explicit
  compare BASE NEW               legacy path vs frozen M11: path bitwise, metadata contract
  geometry                       default policy: XY unchanged vs pre-alignment (every
                                 layer/path kind), inset per layer, support metric, impact
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'headless_results' / 'task_math_11b'
ACTIVE = ROOT / 'versions' / (
    'v' + (ROOT / 'VERSION').read_text(encoding='utf-8').strip()) / 'source'
TASK_ID = 'TASK-MATH-11B'
W = 0.4
TILT = {'bed_tilt_deg': 12.0, 'bed_rotation_deg': 40.0}
M11_KEYS = ('overlap', 'original_overlap', 'shift', 'minimum', 'bed_tilt_deg',
            'bed_rotation_deg', 'tool_tilt_deg', 'orientation_layers')


def _setup(source):
    sys.path.insert(0, str(Path(source).resolve()))
    sys.path.insert(0, str(ROOT / 'tests'))
    sys.path.insert(0, str(ROOT / 'scripts'))


def geometry_digest(segments):
    h = hashlib.sha256()
    for s in segments:
        h.update(repr((s.kind, s.island_id, s.layer_id, s.motion_type, s.extruding,
                       s.extrusion_model)).encode())
        for p in s.points:
            values = (p.x, p.y, p.z, p.nx, p.ny, p.nz, p.e, p.f)
            h.update(struct.pack('<q8d', p.layer, *values))
            h.update(','.join(type(v).__name__ for v in values).encode())
    return h.hexdigest()


def _torus():
    from core.mesh_io import load_stl
    return load_stl(str(ROOT / 'headless_results' / 'task_02_07_06b_vis_01' / 'models'
                        / 'demo_torus.stl'))


def cases():
    import trimesh
    import test_layer_alignment as T
    import test_geometry_preserving_alignment as G
    from core.mesh_io import load_stl
    tilt = math.degrees(math.atan(0.5))
    yield 'stacked identical', T.stacked(), 0.5, {}
    yield 'stacked displaced 1 mm', T.stacked((1.0, 0.0)), 0.5, {}
    yield 'stacked displaced 2 mm', T.stacked((2.0, 0.0)), 0.5, {}
    yield 'stacked, tilted bed atan(0.5)', T.stacked(h=1.0), 1.0, {
        'bed_tilt_deg': tilt, 'bed_rotation_deg': 0.0}
    yield 'frame + hole + island', T.hole_island(), 0.5, {}
    yield 'disjoint islands, layer 1 displaced', G.islands((1.0, 0.5)), 0.5, {}
    yield 'box 6x6x1 (machine/learning test fixture)', trimesh.creation.box((6, 6, 1)), 0.5, {}
    yield 'box proba_20x20x5.stl', load_stl(str(ROOT / 'tests' / 'fixtures'
                                                / 'proba_20x20x5.stl')), 0.25, {}
    yield 'demo_torus.stl, tilted 12/40', _torus(), 1.0, dict(TILT)


def _material(slicer, mesh, h, kw):
    """Pre-alignment BOUNDARY_V0 contours per layer = material boundary of that layer."""
    import numpy as np
    import test_layer_alignment as T
    (segments, _, _), _ = T.capture(slicer, mesh, layer_height=h, **kw)
    rings = {}
    for s in segments:
        if s.kind == 'external_perimeter':
            rings.setdefault(s.layer_id, []).append(np.array([(p.x, p.y) for p in s.points]))
    return rings


def _signed_inset(material, out):
    import numpy as np
    from test_perimeter_offset import boundary_distance, inside
    by_layer = {}
    for s in out:
        if s.kind == 'external_perimeter':
            by_layer.setdefault(s.layer_id, []).extend((p.x, p.y) for p in s.points)
    result = {}
    for layer, pts in sorted(by_layer.items()):
        pts = np.array(pts)
        rings = material[layer]
        signed = np.where(inside(pts, rings), 1.0, -1.0) * boundary_distance(pts, rings)
        result[layer] = float(signed.min())
    return result


def cmd_reproduce(args):
    _setup(args.source)
    import trimesh
    from core import slicer
    from core.slicing import point_grid as pg
    import test_layer_alignment as T
    rows = {'source': str(Path(args.source).resolve()), 'core_file': slicer.__file__}
    inset = {}
    for dx in (1.0, 2.2):
        mesh = T.stacked((dx, 0.0))
        material = _material(slicer, mesh, 0.5, {})
        out, al = slicer.generate_planar_segments(
            mesh, layer_height=0.5, line_width=W, path_step_mm=5.0, return_alignment=True,
            perimeter_placement=slicer.PERIMETER_HALF_WIDTH_INSET)
        inset[f'displacement {dx} mm'] = {
            'shift': al['shift'], 'shift_norm_mm': math.hypot(*al['shift']),
            'signed_min_inset_mm_by_layer': _signed_inset(material, out),
            'audit': al['perimeter']['second_layer_shift']}
    rows['inset_violation'] = inset
    tri = {}
    box = trimesh.creation.box((10, 10, 2))
    for name, mesh in (('box 10x10x2', box), ('same box, subdivided', box.subdivide()),
                       ('frame + hole + island', T.hole_island())):
        h = 1.0 if 'box' in name else 0.5
        (segments, a, k), (out, al) = T.capture(slicer, mesh, layer_height=h)
        _, ref_al, scores = T.reference_align(slicer, pg, segments, *a, **k)
        tri[name] = {'n_vertices_layer1': len(slicer._segment_points(segments, 1)),
                     'zero_shift_score': scores[0], 'best_score': max(scores),
                     'winner_index': scores.index(max(scores)), 'shift': ref_al['shift']}
    rows['triangulation_dependence'] = tri
    (segments, a, k), (out, al) = T.capture(slicer, _torus(), layer_height=1.0, **TILT)
    _, ref_al, scores = T.reference_align(slicer, pg, segments, *a, **k)
    rows['marginal_gain'] = {'case': 'demo_torus.stl, tilted 12/40',
                             'zero_shift_score': scores[0], 'best_score': max(scores),
                             'shift': ref_al['shift'],
                             'shift_norm_mm': math.hypot(*ref_al['shift'])}
    (OUT / 'g0_reproduce.json').write_text(json.dumps(rows, indent=1, default=str),
                                           encoding='utf-8')
    print(json.dumps(rows, indent=1, default=str))


def cmd_legacy(args):
    _setup(args.source)
    from core import slicer
    import test_layer_alignment as T
    legacy = getattr(slicer, 'ALIGNMENT_LEGACY_VERTEX_SHIFT', None)
    result = {'source': str(Path(args.source).resolve()), 'core_file': slicer.__file__,
              'policy_argument': legacy, 'cases': {}}
    for name, mesh, h, kw in cases():
        for mode in slicer.PERIMETER_PLACEMENTS:
            extra = {'alignment_policy': legacy} if legacy else {}
            out, al = slicer.generate_planar_segments(
                mesh, layer_height=h, infill=20.0, line_width=W, include_travel=True,
                path_step_mm=5.0, return_alignment=True, perimeter_placement=mode,
                **kw, **extra)
            result['cases'][f'{name} | {mode}'] = {
                'sha256_with_ids': T.digest(out), 'geometry_sha256': geometry_digest(out),
                'alignment': {k: repr(v) for k, v in al.items()}}
            print(f'{name:45s} {mode:20s} shift={al["shift"]}', flush=True)
    Path(args.out).write_text(json.dumps(result, indent=1), encoding='utf-8')


def cmd_compare(args):
    base = json.loads(Path(args.base).read_text(encoding='utf-8'))
    new = json.loads(Path(args.new).read_text(encoding='utf-8'))
    rows, ok = {}, True
    for key, b in base['cases'].items():
        n = new['cases'][key]
        added = sorted(set(n['alignment']) - set(b['alignment']))
        path = (b['sha256_with_ids'] == n['sha256_with_ids']
                and b['geometry_sha256'] == n['geometry_sha256'])
        meta = all(b['alignment'][k] == n['alignment'][k] for k in b['alignment'])
        contract = added == sorted(['policy', 'policy_preserves_geometry', 'support'])
        flags = (n['alignment']['policy'] == repr('LEGACY_VERTEX_SHIFT_V0')
                 and n['alignment']['policy_preserves_geometry'] == 'False')
        equal = path and meta and contract and flags
        ok &= equal
        rows[key] = {'equal': equal, 'path_bitwise': path, 'm11_metadata_equal': meta,
                     'added_keys': added, 'legacy_flags': flags,
                     'shift': b['alignment']['shift']}
        print(f"{key:68s} {'OK' if equal else 'DIFF'} shift={b['alignment']['shift']}")
    rows['ALL_EQUAL'] = ok
    rows['base_core_file'], rows['new_core_file'] = base['core_file'], new['core_file']
    (OUT / 'legacy_compare.json').write_text(json.dumps(rows, indent=1), encoding='utf-8')
    print('ALL_EQUAL =', ok)
    return 0 if ok else 1


def cmd_geometry(_args):
    _setup(ACTIVE)
    from core import slicer
    import test_geometry_preserving_alignment as G
    import test_layer_alignment as T
    rows, ok = {}, True
    for name, mesh, h, kw in cases():
        material = _material(slicer, mesh, h, kw)
        for mode in slicer.PERIMETER_PLACEMENTS:
            box = {}
            original = slicer._preserve_second_layer

            def spy(segments, *a, _orig=original, **k):
                box['pre'], box['args'] = segments, (a, k)
                box['post'] = _orig(segments, *a, **k)
                return box['post']
            slicer._preserve_second_layer = spy
            try:
                out, al = slicer.generate_planar_segments(
                    mesh, layer_height=h, line_width=W, include_travel=True,
                    path_step_mm=5.0, return_alignment=True, perimeter_placement=mode, **kw)
            finally:
                slicer._preserve_second_layer = original
            pre, (post, _) = box['pre'], box['post']
            compared = unchanged = 0
            kinds = set()
            for s0, s1 in zip(pre, post):
                kinds.add((s0.kind, s0.layer_id))
                for p, q in zip(s0.points, s1.points):
                    compared += 1
                    unchanged += (struct.pack('<5d', p.x, p.y, p.z, p.e, p.f)
                                  == struct.pack('<5d', q.x, q.y, q.z, q.e, q.f))
            legacy_out, legacy_al = slicer.generate_planar_segments(
                mesh, layer_height=h, line_width=W, include_travel=True, path_step_mm=5.0,
                return_alignment=True, perimeter_placement=mode,
                alignment_policy=slicer.ALIGNMENT_LEGACY_VERTEX_SHIFT, **kw)
            # pre-densification: the legacy translation can change the densified point
            # count (an edge of exactly k·step gets one more point after rounding)
            a, k = box['args']
            legacy_aligned, _ = slicer._align_second_layer(pre, *a, **k)
            dxy = max((math.hypot(p.x - q.x, p.y - q.y)
                       for s0, s1 in zip(post, legacy_aligned)
                       for p, q in zip(s0.points, s1.points)), default=0.0)
            densified_counts_equal = [len(s.points) for s in out] == \
                [len(s.points) for s in legacy_out]
            row = {'points_compared': compared, 'points_unchanged': unchanged,
                   'layer_kind_pairs': len(kinds),
                   'support': {k: al['support'][k] for k in
                               ('status', 'score', 'covered_mm', 'length_mm')},
                   'legacy_shift': legacy_al['shift'],
                   'legacy_support_score': legacy_al['support']['score'],
                   'max_xy_difference_vs_legacy_mm': dxy,
                   'densified_point_counts_equal_to_legacy': densified_counts_equal,
                   'legacy_vertex_overlap_densified': legacy_al['overlap'],
                   'default_vertex_overlap_densified': al['overlap']}
            row_ok = unchanged == compared and al['shift'] == (0.0, 0.0)
            if mode == slicer.PERIMETER_HALF_WIDTH_INSET:
                row['signed_min_inset_mm_by_layer'] = _signed_inset(material, out)
                row['legacy_signed_min_inset_mm_by_layer'] = _signed_inset(material,
                                                                           legacy_out)
                row['inset_audit'] = al['perimeter']['second_layer_shift']['status']
                row_ok &= all(v >= W / 2 - 1e-9
                              for v in row['signed_min_inset_mm_by_layer'].values())
            row['ok'] = row_ok
            ok &= row_ok
            rows[f'{name} | {mode}'] = row
            print(f"{name:45s} {mode:20s} unchanged {unchanged}/{compared} support "
                  f"{al['support']['score']!s:.6} legacy shift {legacy_al['shift']} "
                  f"dXY {dxy:.4f} ok={row_ok}", flush=True)
    del G, T
    rows['ALL_OK'] = ok
    (OUT / 'geometry.json').write_text(json.dumps(rows, indent=1), encoding='utf-8')
    print('ALL_OK =', ok)
    return 0 if ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('reproduce')
    r.add_argument('--source', required=True)
    lg = sub.add_parser('legacy')
    lg.add_argument('--source', required=True)
    lg.add_argument('--out', required=True)
    c = sub.add_parser('compare')
    c.add_argument('base')
    c.add_argument('new')
    sub.add_parser('geometry')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    code = {'reproduce': cmd_reproduce, 'legacy': cmd_legacy, 'compare': cmd_compare,
            'geometry': cmd_geometry}[args.cmd](args)
    raise SystemExit(code or 0)


if __name__ == '__main__':
    main()
