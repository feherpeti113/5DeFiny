#!/usr/bin/env python3
"""SLICE-TRIAL-01: lay models on their best side, slice them before and after, and compare.

    .venv-dev/bin/python -B scripts/slice_trial_01.py [STL …] [--step 0.2] [--no-slicing]
                         [--knowledge-store geometry_knowledge/geometry_knowledge.sqlite]

Without STL paths: the models directly in stl/. The STL files are only read. For every model:
``orientation.json`` (all candidates, their contact areas, reasons and transforms) and
``elotte_utana.png``; for the run ``osszehasonlitas.csv`` and ``run.json``, in a new folder of
``headless_results/slice_trial_01``. With ``--knowledge-store`` the candidates are also added to
that geometry knowledge store. No G-code, no machine motion.
"""
import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

os.environ.setdefault('MPLBACKEND', 'Agg')
ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
sys.path.insert(0, str(ROOT / 'versions' / f'v{VERSION}' / 'source'))

import numpy as np                                                        # noqa: E402

from core import mesh_identity                                            # noqa: E402
from core.machine import machine_profiles as mp                           # noqa: E402
from core.mesh_io import load_stl                                         # noqa: E402
from core.model_files import discover_models                              # noqa: E402
from core.slicing import build_orientation as bo                          # noqa: E402
from core.slicing import geometry_knowledge as gk                         # noqa: E402
from core.slicing import reference_layer_sequence as rls                  # noqa: E402
from core.slicing import reference_plane_slicing as rps                   # noqa: E402
from core.slicing import section_corrections as sc                        # noqa: E402

INK, INK2, GRID = '#191919', '#666666', '#e7e7e7'
GRAY, BLUE, ORANGE = '#b4b9c1', '#257de0', '#f47230'      # the rest, on the bed, needs support
OUTCOMES = {bo.OUT_OF_VOLUME: 'nem fér el', bo.SMALL_CONTACT: 'alig ér az asztalhoz',
            bo.OPEN_FIRST_LAYER: 'nyitott első réteg', bo.UNSTABLE: 'felborulna',
            bo.NO_FIRST_LAYER: 'az első réteg nem nyomtatható'}


# ------------------------------------------------------------------ slicing
def slice_model(mesh_data, step):
    started = time.perf_counter()
    sequence = rls.generate_sequence(mesh_data, '', rls.SequenceParams(
        step_mm=step, corrections=sc.AUTOMATIC))          # ADAPT-01.5: as in the window
    counts = sequence.layer_counts()
    return {'layers': len(sequence), 'good': counts[rls.GEOMETRY_OK],
            'faulty': counts[rls.GEOMETRY_INVALID], 'unresolved': counts[rls.UNRESOLVED],
            'status': sequence.status(), 'sequence_id': sequence.sequence_id,
            'seconds': round(time.perf_counter() - started, 1)}


# ------------------------------------------------------------------ picture
def picture(found, candidate, azimuth, elevation, pixels=460, most=6_000_000):
    """The model in this orientation as an image: points of its surface, the nearest in front."""
    surface, matrix = found.surface, np.array(candidate['matrix'])
    rotation, move = matrix[:3, :3], matrix[:3, 3]
    touching, over = surface.roles(rotation, found.policy)
    hexes = np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in (GRAY, BLUE, ORANGE)])
    colour = hexes[np.where(over, 2, 0)].astype(float)
    colour[touching] = hexes[1]
    az, el = np.radians([azimuth, elevation])
    toward = np.array([np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)])
    right = np.array([-np.sin(az), np.cos(az), 0.0])
    up = np.cross(toward, right)
    normal = surface.normal @ rotation.T
    light = toward + 0.4 * np.sign(elevation) * up - 0.3 * right
    shade = 0.55 + 0.45 * np.clip(normal @ (light / np.linalg.norm(light)), 0, 1)
    rgb = np.vstack((np.clip(colour * shade[:, None], 0, 255), [[255.0] * 3]))
    view = (surface.vertices @ rotation.T + move) @ np.column_stack((right, up, toward))
    middle = (view.min(axis=0) + view.max(axis=0)) / 2
    scale = (pixels - 12) / max(np.ptp(view[:, :2], axis=0).max(), 1e-9)
    view = (view - middle) * scale + [pixels / 2, pixels / 2, 0]
    shown = np.flatnonzero(normal @ toward > 0)                     # the faces seen from here
    total = np.cumsum(surface.area[shown] * scale ** 2)
    count = int(min(most, 4 * total[-1])) if len(shown) else 0
    random = np.random.default_rng(0)
    depth, seen = np.full(pixels ** 2, -np.inf), np.full(pixels ** 2, -1)
    for start in range(0, count, 400_000):
        n = min(400_000, count - start)
        at = (start + np.arange(n) + random.random(n)) * (total[-1] / count)
        face = shown[np.searchsorted(total, at).clip(max=len(shown) - 1)]
        u, v = random.random((2, n))
        u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
        a, b, c = (view[surface.faces[face, k]] for k in range(3))
        points = a + u[:, None] * (b - a) + v[:, None] * (c - a)
        order = np.argsort(points[:, 2], kind='stable')             # the nearest last
        points, face = points[order], face[order]
        column, row = points[:, 0].astype(int), pixels - 1 - points[:, 1].astype(int)
        for dx, dy in ((0, 0), (1, 0), (0, -1), (1, -1)):
            cell = (row + dy) * pixels + column + dx
            near, what = np.full(pixels ** 2, -np.inf), np.full(pixels ** 2, -1)
            near[cell], what[cell] = points[:, 2], face
            better = near > depth
            depth[better], seen[better] = near[better], what[better]
    return rgb[seen].reshape(pixels, pixels, 3).astype(np.uint8)


def draw(found, name, rows, path, step):
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch, PathPatch
    from matplotlib.path import Path as Outline
    plt.rcParams['font.family'] = ['Helvetica Neue', 'Arial', 'DejaVu Sans']
    fig, axes = plt.subplots(2, 4, figsize=(17, 9.2), facecolor='white',
                             gridspec_kw={'width_ratios': [1, 1, 1, 0.95]})
    fig.subplots_adjust(left=.03, right=.98, top=.83, bottom=.09, wspace=.16, hspace=.22)
    turn = found.selected['rotation_deg']
    fig.text(.03, .945, name, fontsize=20, color=INK)
    said = (f'{turn:.0f}°-kal elfordítva' if found.changed else
            'nincs alkalmas fekvés, marad az eredeti' if found.record['status'] == bo.NO_ELIGIBLE
            else 'az eredeti helyzet a legjobb')
    fig.text(.03, .905, f'Automatikus tárgyhelyezés: {said}', fontsize=13, color=INK2)
    size = max(max(c['size_mm'][:2]) for c in (found.original, found.selected)) * 0.54
    for row, (label, c) in enumerate((('Előtte', found.original), ('Utána', found.selected))):
        for column, (what, az, el) in enumerate((('felülről', -55, 28), ('alulról', -55, -38))):
            ax = axes[row, column]
            ax.imshow(picture(found, c, az, el))
            ax.set_title(f'{label}, {what}', loc='left', fontsize=13, color=INK)
            ax.set_axis_off()
        ax = axes[row, 2]
        level = found.policy.layer_height_mm / 2
        section = rps.slice_at(found.oriented(found.surface.md, c), 1, 0.0, level,
                               pivot_xy=(0.0, 0.0))
        rings = [k for k in section.contours if k.closed]
        outlines = []
        for k in rings:
            xy = k.points[:, :2]
            left = rps._shoelace(xy) > 0
            xy = xy if left == (k.nesting_depth % 2 == 0) else xy[::-1]
            outlines.append(Outline(np.vstack((xy, xy[:1])), closed=True))
        if outlines:
            ax.add_patch(PathPatch(Outline.make_compound_path(*outlines), facecolor=BLUE, lw=0))
        centre = np.array(c['matrix']) @ [*found.record['centre_of_mass'], 1.0]
        ax.plot(*centre[:2], marker='+', ms=13, mew=2, color=INK)
        ax.set(xlim=(-size, size), ylim=(-size, size), aspect='equal')
        ax.set_title(f'{label}, első réteg (mm)', loc='left', fontsize=13, color=INK)
        ax.tick_params(length=0, labelsize=9.5, labelcolor=INK2)
        ax.grid(color=GRID, lw=.8)
        ax.set_axisbelow(True)
        for side in ax.spines.values():
            side.set_visible(False)
        ax = axes[row, 3]
        ax.set_axis_off()
        data, y = rows[row], 0.97
        for title, value in table(data, step):
            ax.text(0.04, y, title, fontsize=11.5, color=INK2, va='top', transform=ax.transAxes)
            ax.text(1.0, y, value, fontsize=11.5, color=INK, va='top', ha='right',
                    transform=ax.transAxes)
            y -= 0.115
        if data['reasons']:
            ax.text(0.04, y, 'Nem jó, mert: ' + ', '.join(OUTCOMES[r] for r in data['reasons']),
                    fontsize=11.5, color=INK, va='top', transform=ax.transAxes, wrap=True)
    fig.legend(handles=[Patch(color=BLUE, label='az asztalhoz ér'),
                        Patch(color=ORANGE, label='támaszt kér'),
                        Patch(color=GRAY, label='a többi felület'),
                        plt.Line2D([], [], marker='+', ms=11, mew=2, color=INK, ls='',
                                   label='tömegközéppont')],
               loc='lower left', bbox_to_anchor=(.025, .005), ncol=4, frameon=False, fontsize=11.5,
               labelcolor=INK2)
    fig.savefig(path, dpi=90)
    plt.close(fig)


def number(value, digits=0):
    return f'{value:,.{digits}f}'.replace(',', ' ').replace('.', ',')


def table(data, step):
    rows = [('Érintkező felület', number(data['contact_mm2']) + ' mm²'),
            ('Nyomtatható első réteg', number(data['printable_mm2']) + ' mm²'),
            ('Billenési szög', '–' if data['tip_angle_deg'] is None
             else number(data['tip_angle_deg']) + '°'),
            ('Magasság', number(data['height_mm']) + ' mm'),
            ('Támasz (felső becslés)', number(data['support_cm3']) + ' cm³')]
    if data.get('layers') is not None:
        bad = data['faulty'] + data['unresolved']
        rows += [(f'Réteg ({number(step, 1)} mm)', number(data['layers'])),
                 ('Hibás vagy kérdéses', number(bad))]
    return rows


def metrics(candidate, sliced):
    out = {'contact_mm2': candidate['contact_mm2'],
           'section_mm2': candidate['first_layer']['section_mm2'],
           'printable_mm2': candidate['first_layer']['printable_mm2'],
           'usable_contact_mm2': candidate['usable_contact_mm2'],
           'tip_angle_deg': candidate['stability']['tip_angle_deg'],
           'height_mm': candidate['size_mm'][2],
           'support_cm3': candidate['support']['volume_upper_mm3'] / 1000.0,
           'overhang_mm2': candidate['support']['overhang_mm2'],
           'reasons': candidate['reasons']}
    out.update({k: sliced.get(k) for k in ('layers', 'good', 'faulty', 'unresolved', 'seconds')}
               if sliced else {})
    return out


# ------------------------------------------------------------------ run
def trial(path, folder, volume, policy, step, slicing):
    digest = mesh_identity.file_sha256(path)
    mesh = load_stl(path)
    started = time.perf_counter()
    found = bo.find_orientation(mesh, volume, policy)
    seconds = round(time.perf_counter() - started, 1)
    before = after = None
    if slicing:
        before = slice_model(found.oriented(found.surface.md, found.original), step)
        after = (slice_model(found.oriented(found.surface.md), step) if found.changed else before)
    rows = [metrics(found.original, before), metrics(found.selected, after)]
    folder.mkdir()
    draw(found, path.name, rows, folder / 'elotte_utana.png', step)
    if mesh_identity.file_sha256(path) != digest:
        raise RuntimeError(f'{path} megváltozott a futás közben')
    record = {'model': path.name, 'model_file_sha256': digest, **found.record,
              'orientation_seconds': seconds, 'slicing': {'step_mm': step, 'before': before,
                                                          'after': after}}
    (folder / 'orientation.json').write_text(json.dumps(record, indent=1, ensure_ascii=False,
                                                        allow_nan=False) + '\n', encoding='utf-8')
    row = {'model': path.name, 'status': found.record['status'], 'turned': found.changed,
           'rotation_deg': round(found.selected['rotation_deg'], 3),
           'orientation_seconds': seconds}
    for name, data in zip(('before', 'after'), rows):
        row.update({f'{name}_{k}': ' '.join(v) if k == 'reasons' else
                    round(v, 3) if isinstance(v, float) else v for k, v in data.items()})
    return found, mesh, digest, row


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('stl', nargs='*', type=Path)
    ap.add_argument('--step', type=float, default=0.2, help='layer step in mm')
    ap.add_argument('--no-slicing', action='store_true', help='choose the orientation only')
    ap.add_argument('--knowledge-store', type=Path, default=None)
    ap.add_argument('--out-root', type=Path, default=ROOT / 'headless_results' / 'slice_trial_01')
    args = ap.parse_args()
    paths = list(dict.fromkeys(p.resolve() for p in args.stl or discover_models(ROOT)))
    profile = mp.load_active_profile()
    volume, policy = bo.build_volume(profile), bo.OrientationPolicy(layer_height_mm=args.step)
    out = args.out_root.resolve() / datetime.now().strftime('run_%Y%m%d_%H%M%S')
    out.mkdir(parents=True)
    store = gk.GeometryKnowledgeStore(args.knowledge_store) if args.knowledge_store else None
    shown = out.relative_to(ROOT).as_posix() if ROOT in out.parents else out.name
    rows, errors = [], 0
    for number_, path in enumerate(paths, 1):
        folder = out / f'{number_:02d}_{path.stem}'
        print(f'[{number_}/{len(paths)}] {path.name}', flush=True)
        try:
            found, mesh, digest, row = trial(path, folder, volume, policy, args.step,
                                             not args.no_slicing)
            if store is not None:
                kept = bo.collect(store, found, mesh, source_ref=f'{shown}/{folder.name}',
                                  tool='scripts/slice_trial_01.py', model=path.name,
                                  file_sha256=digest,
                                  code={'build_orientation_sha256':
                                        mesh_identity.file_sha256(bo.__file__)})
                row['stored'] = kept['observations_added']
        except Exception as exc:
            errors += 1
            row = {'model': path.name, 'status': 'ERROR', 'error': f'{type(exc).__name__}: {exc}'}
        rows.append(row)
        print('   ', {k: v for k, v in row.items() if k in (
            'status', 'rotation_deg', 'before_contact_mm2', 'after_contact_mm2', 'before_layers',
            'after_layers', 'stored', 'error')}, flush=True)
        fields = list(dict.fromkeys(k for r in rows for k in r))
        with (out / 'osszehasonlitas.csv').open('w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fields)
            writer.writeheader()
            writer.writerows(rows)
    (out / 'run.json').write_text(json.dumps(
        {'task': bo.TASK, 'profile': profile.name, 'build_volume_mm': volume,
         'policy': policy.to_json(), 'policy_sha256': policy.sha256(), 'step_mm': args.step,
         'models': len(rows), 'errors': errors,
         'knowledge_store': store.counts() if store is not None else None,
         'physical_status': gk.PHYSICAL_STATUS}, indent=1, ensure_ascii=False) + '\n',
        encoding='utf-8')
    if store is not None:
        store.close()
    print(f'Eredmény: {out} | {len(rows)} modell, {errors} hiba', flush=True)
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
