#!/usr/bin/env python3
"""SLICE-TRIAL-01: complete toolpaths of models with level, leaning and regional layers, compared.

    .venv-dev/bin/python -B scripts/slice_trial_01_toolpaths.py STL … [--regions NAME …]
                         [--workers 3] [--step 0.2]

Every model is laid on its best side (``build_orientation``: adhesion first) and cut in three ways:
level layers; layers that lean as far as the machine allows (``adaptive_layers``); and, for the
models named by ``--regions``, regions with their own layers, found by ``region_slicing.search``.
Per model and way, in a new folder of ``headless_results/slice_trial_01``:

    palya.csv.gz       every point of every bead: place, local thickness, filament so far (mm)
    retegek.csv        every layer: plane, motors, material, what hangs, machine, stability
    agak.json          islands joined into branches and what each stands on
    osszefoglalo.json  totals, where support is needed, what is in the way

and per model ``terv.json`` (the plans, also the refused ones), ``retegek.png``, ``nezet.png``.
With ``--collect RUN --knowledge-store FILE`` nothing is cut: the results of an earlier run are added
to that geometry knowledge store. The STL files are only read. No G-code, no machine motion; times assume constant speeds.
"""
import argparse
import csv
import gzip
import json
import math
import multiprocessing
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

os.environ.setdefault('MPLBACKEND', 'Agg')
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
sys.path.insert(0, str(ROOT / 'versions' / f'v{VERSION}' / 'source'))

import numpy as np                                                        # noqa: E402

from core import mesh_identity                                            # noqa: E402
from core.machine import machine_profiles as mp                           # noqa: E402
from core.mesh_io import load_stl                                         # noqa: E402
from core.slicing import adaptive_layers as al                            # noqa: E402
from core.slicing import build_orientation as bo                          # noqa: E402
from core.slicing import geometry_integration as gi                       # noqa: E402
from core.slicing import geometry_knowledge as gk                         # noqa: E402
from core.slicing import geometry_normalization as gn                     # noqa: E402
from core.slicing import geometry_preprocess as gp                        # noqa: E402
from core.slicing import layer_toolpath as lt                             # noqa: E402
from core.slicing import reference_plane_slicing as rps                   # noqa: E402
from core.slicing import region_slicing as rs                             # noqa: E402
from core.slicing import section_service as ss                            # noqa: E402
from core.slicing import strategy_knowledge as sk                         # noqa: E402

INK, INK2, GRID = '#191919', '#666666', '#e7e7e7'
GRAY, BLUE, ORANGE = '#b4b9c1', '#257de0', '#f47230'
WAYS = {'PLANAR': ('vizszintes', 'Vízszintes rétegek', '#6f7682'),
        'ADAPTIVE': ('dontott', 'Döntött rétegek', '#257de0'),
        'REGIONS': ('regios', 'Régiók', '#1a9a6c')}

# ------------------------------------------------------------------ worker
_w = {}


def _start(vertices, faces, tolerance, settings, policy):
    _w.update(vertices=vertices, faces=faces, tolerance=tolerance, settings=settings,
              policy=policy, lookup=None, sections=ss.SectionService(mode=gi.ROBUST, policy=policy))


def _job(task):
    layer, region, start, end, lookup = task
    belongs = None
    if lookup is not None:
        if _w['lookup'] is None or _w['lookup'][0] != lookup:
            with np.load(lookup) as data:
                _w['lookup'] = (lookup, rs.RegionLookup(data['low'], float(data['cell']),
                                                        data['grid']))
        found = _w['lookup'][1]
        belongs = lambda points: found.ids(points, start, end)            # noqa: E731
    return lt.layer_geometry(_w['vertices'], _w['faces'], _w['tolerance'], layer, _w['settings'],
                             lambda: gp.RobustSectionNormalizer(_w['policy']),
                             belongs=belongs, region=region, sections=_w['sections'])


# ------------------------------------------------------------------ one way of one model
def dump(path, data):
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, allow_nan=False,
                               default=lambda x: x.tolist()) + '\n', encoding='utf-8')


def build(model, way, steps, folder, pool, lookup=None):
    """Make, judge and write all layers; ``steps``: [(region, TrialLayer, start, end)] in build
    order. Returns the result for the comparison and the pictures."""
    folder.mkdir(parents=True)
    settings = model['settings']
    stack = lt.Stack(model['low'], model['high'], settings, model['policy'], model['machine'])
    shown, worst = {}, (0.0, None)
    picks = {int(k) for k in np.linspace(0, len(steps) - 1, 5)[[0, 2, 3]]}
    started, e, rows, corrections = time.perf_counter(), 0.0, 0, []
    tasks = ((layer, region, start, end, lookup) for region, layer, start, end in steps)
    with gzip.open(folder / 'palya.csv.gz', 'wt', encoding='ascii', compresslevel=4) as f:
        f.write('step,region,layer,bead,kind,island,x_mm,y_mm,z_mm,thickness_mm,e_mm\n')
        for k, geometry in enumerate(pool.imap(_job, tasks, chunksize=2)):
            region, layer = steps[k][:2]
            corrections += [{'step': k, 'region': region, **c}
                            for c in geometry.get('corrections', ())]
            record, path = stack.add(layer, geometry, region)
            if path is None:
                continue
            total = e + np.cumsum(path.filament)
            e = float(total[-1])
            head = f'{k},{region},{layer.index},'
            tags = [f'{head}{b},{kind[0]},{island},' for b, (kind, island)
                    in enumerate(zip(path.kinds, path.islands))]
            f.write(''.join('%s%.4f,%.4f,%.4f,%.4f,%.5f\n' % (tags[b], x, y, z, h, t)
                            for b, (x, y, z), h, t in zip(path.bead, path.points.tolist(),
                                                          path.thickness.tolist(),
                                                          total.tolist())))
            rows += len(path.points)
            keep = k in picks
            if record['hanging_mm2'] > worst[0]:
                shown.pop(worst[1], None) if worst[1] not in picks else None
                worst, keep = (record['hanging_mm2'], k), True
            if keep:
                shown[k] = (record, layer, geometry, path, stack.seen)
            if k % 100 == 99:
                print(f'      {k + 1}/{len(steps)} réteg, {time.perf_counter() - started:.0f} s',
                      flush=True)
    summary = stack.summary()
    branches = stack.branches()
    places = stack.hanging_regions()
    result = {'way': way, 'summary': summary, 'seconds': round(time.perf_counter() - started, 1),
              'points': rows, 'reasons': rs.verdict(summary, model['volume_mm3'])}
    result['accepted'] = not result['reasons']
    fields = list(dict.fromkeys(k for r in stack.records for k in r if k != 'plane'))
    with (folder / 'retegek.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows({k: json.dumps(v) if isinstance(v, list) else v for k, v in r.items()}
                         for r in stack.records)
    dump(folder / 'agak.json', {'branches': branches})
    if corrections:                                         # ADAPT-01.5, internal evidence
        dump(folder / 'metszetjavitasok.json', corrections)
    bad = [{k: r.get(k) for k in ('step', 'region', 'layer', 'height_mm', 'codes', 'box')}
           for r in stack.records if r['status'] == lt.UNRESOLVED]
    result.update(unresolved=bad, support_places=places,
                  shifted=[{'step': r['step'], 'layer': r['layer'], 'height_mm': r['height_mm'],
                            'share': r['section_share'], 'codes': r['codes']}
                           for r in stack.records if r['status'] == lt.OK
                           and r['section_share'] != settings.shares[0]],
                  floating=[{k: n[k] for k in ('step', 'region', 'layer', 'island', 'area_mm2',
                                               'height_mm')}
                            for n in stack.nodes if not n['parents'] and n['raster_mm2'] > 0])
    result['blockers'] = blockers(model, result)
    result['verification'] = check = verify(model, folder, result) if rows else None
    if check and (check['rows'] != rows or check['problems'] or abs(
            check['filament_end_mm'] - check['filament_expected_mm']) > 0.01 * max(
                1, len(steps) / 100) or (check['largest_distance_from_the_tip_plane_mm'] or 0)
            > 1e-3):
        raise RuntimeError(f'a kiírt pálya nem egyezik a számítottal: {check}')
    dump(folder / 'osszefoglalo.json', {'model': model['name'], **result})
    return {**result, 'shown': shown}


def inside(points, vertices, faces):
    """Are the points in the mesh? Winding along the vertical line up from each of them."""
    t = vertices[faces]
    low, high = t.min(axis=1), t.max(axis=1)
    out = np.zeros(len(points), dtype=bool)
    for k, p in enumerate(points + 1e-7 * np.array([math.sqrt(2), math.sqrt(3), 0.0])):
        c = t[(low[:, 0] <= p[0]) & (high[:, 0] >= p[0]) & (low[:, 1] <= p[1])
              & (high[:, 1] >= p[1]) & (high[:, 2] >= p[2])]
        e1, e2, d = c[:, 1] - c[:, 0], c[:, 2] - c[:, 0], p - c[:, 0]
        twice = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
        with np.errstate(divide='ignore', invalid='ignore'):
            u = (d[:, 0] * e2[:, 1] - d[:, 1] * e2[:, 0]) / twice
            v = (e1[:, 0] * d[:, 1] - e1[:, 1] * d[:, 0]) / twice
            hit = (u >= 0) & (v >= 0) & (u + v <= 1)
            above = hit & (c[:, 0, 2] + u * e1[:, 2] + v * e2[:, 2] > p[2])
        out[k] = np.sign(twice[above]).sum() > 0
    return out


def verify(model, folder, result):
    """Read the written toolpath back and check it without the code that made it."""
    random = np.random.default_rng(1)
    share = min(1.0, 3000 / max(result['points'], 1))
    rows, last, before, problems, picked = 0, (-1, -1), None, 0, []
    e = 0.0
    with gzip.open(folder / 'palya.csv.gz', 'rt', encoding='ascii') as f:
        next(f)
        for line in f:
            step, region, layer, bead, kind, island, x, y, z, h, total = line.split(',')
            step, bead, total = int(step), int(bead), float(total)
            point = (float(x), float(y), float(z), float(h), step)
            rows += 1
            same = (step, bead) == last
            if step < last[0] or (step == last[0] and not same and bead != last[1] + 1):
                problems += 1                               # out of order
            if total < e - 1e-9 or (not same and total > e + 1e-5):
                problems += 1                               # filament on the way between beads
            if same and before is not None and random.random() < share:
                picked.append([(a + b) / 2 for a, b in zip(before, point)])
            last, before, e = (step, bead), point, total
    motors, normals = {}, {}
    with (folder / 'retegek.csv').open(encoding='utf-8') as f:
        for r in csv.DictReader(f):
            if r.get('motors'):
                motors[int(r['step'])] = json.loads(r['motors'])
                normals[int(r['step'])] = json.loads(r['normal'])
    at = np.array(picked)
    normal = np.array([normals.get(int(k), (0, 0, 1)) for k in at[:, 4]])
    within = inside(at[:, :3] - at[:, 3:4] / 2 * normal, model['vertices'], model['faces'])
    bed, height = model['machine'].engine.bed, []
    for p in at[::max(1, len(at) // 200)]:
        if int(p[4]) in motors:
            pose = bed.forward_kinematics(np.array(motors[int(p[4])]))
            height.append(float((pose.reference_point_world + pose.basis @ p[:3])[2]))
    return {'rows': rows, 'rows_expected': result['points'], 'problems': problems,
            'filament_end_mm': e, 'filament_expected_mm': result['summary']['filament_m'] * 1000,
            'beads_checked': len(at), 'beads_inside_the_model': int(within.sum()),
            'poses_checked': len(height),
            'largest_distance_from_the_tip_plane_mm': max(
                (abs(z + model['machine'].clearance) for z in height), default=None)}


def blockers(model, result):
    """What is in the way of printing this, precisely."""
    s, out = result['summary'], []

    def add(code, **values):
        out.append({'code': code, **values})
    if s['layers_unresolved']:
        add('UNRESOLVED_SECTIONS', layers=[b['layer'] for b in result['unresolved']],
            heights_mm=[round(b['height_mm'], 3) for b in result['unresolved']],
            codes=sorted({c for b in result['unresolved'] for c in b['codes']}))
    if s['floating_islands'] or s['hanging_mm2'] > 1.0:
        add('SUPPORT_NEEDED', hanging_mm2=round(s['hanging_mm2'], 1),
            floating_islands=s['floating_islands'], places=len(result['support_places']),
            note='no support structures are generated')
    off = s['infill_mm'] - s['infill_on_beads_mm']
    if off > 0.02 * max(s['infill_mm'], 1.0):
        add('INFILL_NOT_ON_BEADS', length_m=round(off / 1000, 1),
            share=round(off / s['infill_mm'], 3), note='crossed sparse infill bridges')
    off = s['perimeter_mm'] - s['perimeter_on_beads_mm']
    if off > 0.005 * max(s['perimeter_mm'], 1.0):
        add('PERIMETER_NOT_ON_BEADS', length_m=round(off / 1000, 1),
            share=round(off / s['perimeter_mm'], 3))
    add('OPEN_TOP_SURFACES', area_mm2=round(model['top_mm2'], 1),
        note='no solid top layers, one perimeter')
    if s['lost_islands']:
        add('FEATURES_THINNER_THAN_THE_BEAD', islands=s['lost_islands'],
            area_mm2=round(s['lost_mm2'], 2))
    if s['machine_infeasible'] or s['transitions_bad']:
        add('MACHINE', layers=s['machine_infeasible'], transitions=s['transitions_bad'],
            reasons=s['machine_reasons'])
    if s['thickness_out_of_range']:
        add('THICKNESS', layers=s['thickness_out_of_range'])
    add('MACHINE_PARTS_UNCHECKED', parts=model['unchecked'])
    add('NO_TIME_LAW', note='times are estimates with constant speeds')
    add('NOT_IN_THE_PROGRAM', note='headless only: not in the GUI, no five-axis output')
    return out


# ------------------------------------------------------------------ pictures
def _axes(ax):
    ax.tick_params(length=0, labelsize=9, labelcolor=INK2)
    for side in ax.spines.values():
        side.set_visible(False)
    ax.grid(color=GRID, lw=.8)
    ax.set_axisbelow(True)


def number(value, digits=0):
    return f'{value:,.{digits}f}'.replace(',', ' ').replace('.', ',')


def draw_layers(model, results, path):
    """Some layers of every way: perimeter, infill, holes, what hangs."""
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch, PathPatch
    from matplotlib.path import Path as Outline
    rows = [r for r in results if r['shown']]
    columns = max(len(r['shown']) for r in rows)
    fig, axes = plt.subplots(len(rows), columns, squeeze=False, facecolor='white',
                             figsize=(4.4 * columns, 4.6 * len(rows) + 1.3))
    tall = fig.get_figheight()
    fig.subplots_adjust(left=.035, right=.985, top=1 - 1.0 / tall, bottom=.75 / tall, wspace=.12,
                        hspace=.24)
    fig.text(.035, 1 - .5 / tall, f'{model["name"]}: néhány réteg pályája', fontsize=19, color=INK)
    low, high = model['low'][:2], model['high'][:2]
    middle, half = (low + high) / 2, max(high - low) * .54
    for row, result in enumerate(rows):
        for column in range(columns):
            ax = axes[row, column]
            _axes(ax)
            items = sorted(result['shown'].items())
            if column >= len(items):
                ax.set_axis_off()
                continue
            k, (record, layer, geometry, way, seen) = items[column]
            plane = layer.upper
            lift = plane.level * plane.normal
            rings = [(r @ plane.frame[:2] + lift)[:, :2] for r in geometry['rings']]
            ax.add_patch(PathPatch(Outline.make_compound_path(*[
                Outline(np.vstack((r, r[:1])), closed=True) for r in rings]),
                facecolor='#eef0f3', lw=0))
            beads = np.split(way.points[:, :2], np.flatnonzero(np.diff(way.bead)) + 1)
            for kind, colour, width in ((lt.INFILL, GRAY, .7), (lt.PERIMETER, BLUE, 1.1)):
                ax.add_collection(LineCollection([b for b, t in zip(beads, way.kinds)
                                                  if t == kind], colors=colour, linewidths=width))
            hanging, x, y = seen
            if hanging.any():
                r, c = np.nonzero(hanging)
                ax.scatter(x[c], y[r], s=2.2, color=ORANGE, lw=0, zorder=4)
            ax.set(xlim=middle[0] + np.array([-half, half]),
                   ylim=middle[1] + np.array([-half, half]), aspect='equal')
            tilt = '' if plane.tilt_deg < .05 else f', {number(plane.tilt_deg, 1)}°-os dőlés'
            title = f'{record["step"] + 1}. réteg, {number(record["height_mm"], 1)} mm{tilt}'
            if record['hanging_mm2'] >= 1:
                title += f'\nalátámasztás nélkül {number(record["hanging_mm2"])} mm²'
            if column == 0:
                title = WAYS[result['way']][1] + '\n' + title
            ax.set_title(title, loc='left', fontsize=11, color=INK)
    fig.legend(handles=[Line2D([], [], color=BLUE, lw=2, label='körvonal'),
                        Line2D([], [], color=GRAY, lw=2, label='kitöltés'),
                        Patch(color='#eef0f3', label='a modell metszete'),
                        Patch(color=ORANGE, label='nincs alatta semmi')],
               loc='lower left', bbox_to_anchor=(.03, .0), ncol=4, frameon=False, fontsize=11,
               labelcolor=INK2)
    fig.savefig(path, dpi=100)
    plt.close(fig)


def draw_view(name, folder):
    """From the side: where the beads of some layers are; by height: the tilt and what hangs.
    Made from the written files."""
    import matplotlib.pyplot as plt
    found = []
    for way, (title, _, _) in WAYS.items():
        at = folder / title
        if not (at / 'retegek.csv').exists():
            continue
        with (at / 'retegek.csv').open(encoding='utf-8') as f:
            layers = [r for r in csv.DictReader(f) if r['status'] == lt.OK]
        every = max(1, round(len(layers) / 45))
        wanted = {int(r['step']) for r in layers[::every]}
        points = []
        with gzip.open(at / 'palya.csv.gz', 'rt', encoding='ascii') as f:
            next(f)
            for line in f:
                step, region, rest = line.split(',', 2)
                if int(step) in wanted:
                    x, y, z = rest.split(',')[4:7]
                    points.append((int(region), float(x), float(y), float(z)))
        found.append((way, layers, np.array(points)))
    leaning = [json.loads(r['normal']) for _, layers, _ in found for r in layers
               if float(r['tilt_deg']) > 1]
    side = np.array([1.0, 0.0])
    if leaning:
        side = np.mean(leaning, axis=0)[:2]
        side = side / np.linalg.norm(side) if np.linalg.norm(side) > .02 else np.array([1.0, 0.0])
    hangs = any(float(r['hanging_mm2']) > 1 for _, layers, _ in found for r in layers)
    panels = len(found) + bool(leaning) + hangs
    fig, axes = plt.subplots(1, panels, figsize=(4.7 * panels, 5.6), facecolor='white',
                             squeeze=False)
    axes = list(axes[0])
    fig.subplots_adjust(left=.18 / panels, right=1 - .06 / panels, top=.78, bottom=.1,
                        wspace=.24)
    fig.text(.18 / panels, .92, f'{name}: így épülnek a rétegek', fontsize=19, color=INK)
    colours = ['#257de0', '#1a9a6c', '#b8860b', '#8e5bd0', '#c2417c', '#4a5568', '#0f8b9d',
               '#7a8b2f', '#a0522d', '#5a6fd8']
    plan = json.loads((folder / 'terv.json').read_text(encoding='utf-8'))
    refused = plan['regions'] and not plan['regions'].get('chosen')
    for way, layers, points in found:
        ax = axes.pop(0)
        _axes(ax)
        shade = [WAYS[way][2] if way != 'REGIONS' else colours[(int(k) - 1) % len(colours)]
                 for k in points[:, 0]]
        ax.scatter(points[:, 1:3] @ side, points[:, 3], s=1.6, c=shade, lw=0, rasterized=True)
        ax.set(aspect='equal', anchor='NW')
        ax.set_title(WAYS[way][1] + ', oldalról (mm)\n' + (
            f'{len(set(points[:, 0]))} régió, színenként egy' + ' (elvetve)' * bool(refused)
            if way == 'REGIONS'
            else f'{number(len(layers))} réteg'), loc='left', fontsize=12, color=INK)
    if leaning:
        ax = axes.pop(0)
        _axes(ax)
        for way, layers, _ in found:
            ax.scatter([float(r['height_mm']) for r in layers],
                       [float(r['tilt_deg']) for r in layers], s=6, color=WAYS[way][2], lw=0,
                       label=WAYS[way][1])
        limits = plan['adaptive']['tilt_limits']
        if limits:
            ax.fill_between([r['height_mm'] for r in limits],
                            [min(r['limit_deg']) for r in limits],
                            [max(r['limit_deg']) for r in limits], color=GRID, zorder=0,
                            label='a gép határa, iránytól függően')
        ax.set_ylim(-.4, 1.4 * ax.get_ylim()[1])
        ax.set_title('Dőlés (fok)\na magasság (mm) szerint', loc='left', fontsize=12, color=INK)
        ax.legend(frameon=False, fontsize=9.5, labelcolor=INK2, loc='upper left', markerscale=2)
    if hangs:
        ax = axes.pop(0)
        _axes(ax)
        for way, layers, _ in found:
            rows = sorted((float(r['height_mm']), float(r['hanging_mm2'])) for r in layers)
            ax.plot([h for h, _ in rows], np.cumsum([a for _, a in rows]), color=WAYS[way][2],
                    lw=2, label=WAYS[way][1])
        ax.set_ylim(bottom=0)
        ax.yaxis.set_major_formatter(lambda v, _: number(v))
        ax.set_title('Alátámasztás nélkül, összesen (mm²)\na magasság (mm) szerint', loc='left',
                     fontsize=12, color=INK)
        ax.legend(frameon=False, fontsize=9.5, labelcolor=INK2, loc='upper left')
    fig.savefig(folder / 'nezet.png', dpi=100)
    plt.close(fig)


# ------------------------------------------------------------------ one model
def load(path, profile, machine, settings, policy):
    digest = mesh_identity.file_sha256(path)
    mesh = load_stl(path)
    found = bo.find_orientation(mesh, bo.build_volume(profile),
                                bo.OrientationPolicy(layer_height_mm=policy.step_mm))
    lying = found.oriented(mesh)
    prepared = gi.prepare(lying, gi.ROBUST, source={'file_sha256': digest})
    samples = al.Samples(rps.prepare_mesh(prepared.mesh), policy.samples)
    vertices = np.asarray(prepared.mesh.vertices, dtype=float)
    top = (samples.normals[:, 2] > math.cos(math.radians(45.0))).sum() * samples.area
    return {'name': path.name, 'path': path, 'sha256': digest, 'mesh': mesh, 'found': found,
            'prepared': prepared, 'samples': samples, 'vertices': vertices,
            'faces': np.asarray(prepared.mesh.faces), 'low': vertices.min(axis=0),
            'high': vertices.max(axis=0), 'settings': settings, 'policy': policy,
            'machine': machine, 'volume_mm3': (None if found.surface.volume_mm3 is None
                                               else float(found.surface.volume_mm3)),
            'tolerance': gn.contour_tolerance(np.asarray(prepared.mesh.bounds)),
            'unchecked': sorted(x['component'] for x in machine.engine.unchecked),
            'top_mm2': float(top)}


def known(store_path, model):
    """What the geometry knowledge store already knew about this model."""
    if store_path is None or not store_path.exists():
        return None
    store = gk.GeometryKnowledgeStore(store_path)
    try:
        rows = store.find(file_sha256=model['sha256'])
        out = {}
        for r in rows:
            key = f"{r['rule_id']}:{r['outcome']}"
            out[key] = out.get(key, 0) + 1
        return {'observations': len(rows), 'by_rule_and_outcome': dict(sorted(out.items()))}
    finally:
        store.close()


def trial(model, folder, workers, regions, known_before):
    policy, settings, machine = model['policy'], model['settings'], model['machine']
    folder.mkdir(parents=True)
    layers, plan = al.adaptive_planes(model['samples'], machine, policy)
    model['plan'] = plan
    ways = {'PLANAR': [(0, l, None, None) for l in
                       al.planar_layers(model['samples'].height, policy.step_mm)]}
    record = {'model': model['name'], 'model_file_sha256': model['sha256'],
              'original_geometry_sha256': mesh_identity.geometry_sha256(model['mesh']),
              'orientation': {k: model['found'].selected[k] for k in (
                  'rotation_deg', 'matrix', 'contact_mm2', 'size_mm', 'stability')},
              'geometry': {'decision': model['prepared'].decision,
                           **model['prepared'].identity()},
              'known_before': known_before, 'adaptive': plan, 'regions': None}
    if plan['leans']:
        ways['ADAPTIVE'] = [(0, l, None, None) for l in layers]
    found = None
    if regions:
        problem = rs.Problem(model['vertices'], model['faces'], model['samples'], machine, policy,
                             speeds=(settings.extrude_mm_s, settings.travel_mm_s,
                                     settings.plate_mm_s))
        found = rs.search(problem, say=lambda text: print('   ', text, flush=True))
        record['regions'] = {'policy': problem.policy.to_json(),
                             'policy_sha256': problem.policy.sha256(),
                             'cell_mm': problem.volume.cell,
                             'cells_mm3': problem.volume.volume_mm3, 'log': found['log'],
                             'tried': []}
    dump(folder / 'terv.json', record)
    results = []
    with multiprocessing.get_context('spawn').Pool(
            workers, _start, (model['vertices'], model['faces'], model['tolerance'], settings,
                              model['prepared'].policy)) as pool:
        for way, steps in ways.items():
            print(f'    {WAYS[way][1]}: {len(steps)} réteg', flush=True)
            results.append(build(model, way, steps, folder / WAYS[way][0], pool))
        if found is not None:
            split = [p for p in found['ranking'] if len(p.regions) > 1]
            # A plan may still fail when its toolpath is made; then the next one.
            for attempt, p in enumerate(split[:3]):
                lookup = folder / f'regiok_{attempt + 1}.npz'
                at = rs.RegionLookup.of(problem.volume, p)
                np.savez_compressed(lookup, low=at.low, cell=at.cell, grid=at.grid)
                steps = [(k + 1, l, p.regions[k].start, p.regions[k].end)
                         for k, first, stop in p.blocks
                         for l in problem.layers(p.regions[k])[first:stop]]
                name = WAYS['REGIONS'][0] + ('' if attempt == 0 else f'_{attempt + 1}')
                print(f'    Régiók, {attempt + 1}. terv: {len(p.regions)} régió, '
                      f'{len(steps)} réteg', flush=True)
                result = build(model, 'REGIONS', steps, folder / name, pool, str(lookup))
                worse = sorted(set(result['reasons']) - set(results[0]['reasons']))
                record['regions']['tried'].append(
                    {'plan': p.describe(), 'folder': name, 'reasons': result['reasons'],
                     'worse_than_level': worse})
                if not worse:
                    results.append(result)
                    break
                print('      elvetve:', worse, flush=True)
                result['way'] = 'REGIONS'
                model.setdefault('refused', []).append(result)
            record['regions']['chosen'] = (
                record['regions']['tried'][-1]['folder']
                if any(r['way'] == 'REGIONS' for r in results) else None)
    dump(folder / 'terv.json', record)
    if mesh_identity.file_sha256(model['path']) != model['sha256']:
        raise RuntimeError(f'{model["path"]} megváltozott a futás közben')
    draw_layers(model, results, folder / 'retegek.png')
    if len(results) > 1 or model.get('refused'):
        draw_view(model['name'], folder)
    rows = []
    for r in results + model.get('refused', []):
        s = r['summary']
        rows.append({'model': model['name'], 'way': r['way'], 'accepted': r['accepted'],
                     'reasons': ' '.join(r['reasons']),
                     'refused_plan': r in model.get('refused', []),
                     **{k: (round(v, 4) if isinstance(v, float) else
                            json.dumps(v) if isinstance(v, (dict, list)) else v)
                        for k, v in s.items()}, 'seconds': r['seconds'], 'points': r['points']})
    dump(folder / 'sorok.json', rows)


def collect(run_dir, store_path):
    """Add the results of a run to a geometry knowledge store."""
    run = json.loads((run_dir / 'run.json').read_text(encoding='utf-8'))
    shown = run_dir.relative_to(ROOT).as_posix() if ROOT in run_dir.parents else run_dir.name
    store = gk.GeometryKnowledgeStore(store_path)
    try:
        before = store.counts()
        with store.transaction():                           # all the models or none
            for plan_path in sorted(run_dir.glob('*/terv.json')):
                plan = json.loads(plan_path.read_text(encoding='utf-8'))
                results = []
                for path in sorted(plan_path.parent.glob('*/osszefoglalo.json')):
                    result = json.loads(path.read_text(encoding='utf-8'))
                    results.append({**result, 'folder': path.parent.name})
                kept = sk.collect(store, plan, results, run,
                                  source_ref=f'{shown}/{plan_path.parent.name}',
                                  tool='scripts/slice_trial_01_toolpaths.py')
                print(plan['model'], {k: kept[k] for k in ('observations', 'observations_added')})
        print('előtte', before, 'utána', store.counts())
    finally:
        store.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('stl', nargs='*', type=Path)
    ap.add_argument('--collect', type=Path, default=None, help='run folder')
    ap.add_argument('--knowledge-store', type=Path, default=None)
    ap.add_argument('--regions', nargs='*', default=[], help='names of the models to decompose')
    ap.add_argument('--workers', type=int, default=3)
    ap.add_argument('--step', type=float, default=0.2, help='layer step in mm')
    ap.add_argument('--known', type=Path, help='geometry knowledge store, only read',
                    default=ROOT / 'geometry_knowledge' / 'geometry_knowledge.sqlite')
    ap.add_argument('--out-root', type=Path, default=ROOT / 'headless_results' / 'slice_trial_01')
    ap.add_argument('--run', default=None, help='name of the run folder; may exist already')
    args = ap.parse_args()
    if args.collect is not None:
        if args.knowledge_store is None or args.stl:
            ap.error('--collect: --knowledge-store kell hozzá, STL nem')
        collect(args.collect.resolve(), args.knowledge_store)
        return 0
    if not args.stl:
        ap.error('legalább egy STL kell')
    profile = mp.load_active_profile()
    settings, policy = lt.PathSettings(), al.LayerPolicy(step_mm=args.step)
    machine = al.LayerMachine(profile, policy.tip_clearance_mm)
    out = args.out_root.resolve() / (args.run or datetime.now().strftime('toolpaths_%Y%m%d_%H%M%S'))
    out.mkdir(parents=True, exist_ok=args.run is not None)
    errors = []
    for k, path in enumerate(args.stl, 1):
        path = path.resolve()
        print(f'[{k}/{len(args.stl)}] {path.name}', flush=True)
        folder = out / path.stem
        try:
            model = load(path, profile, machine, settings, policy)
            trial(model, folder, args.workers,
                  any(n in (path.name, path.stem) for n in args.regions),
                  known(args.known, model))
        except Exception as exc:
            errors.append({'model': path.name, 'error': f'{type(exc).__name__}: {exc}'})
            traceback.print_exc()
        rows = [r for f in sorted(out.glob('*/sorok.json'))
                for r in json.loads(f.read_text(encoding='utf-8'))]
        fields = list(dict.fromkeys(f for r in rows for f in r))
        with (out / 'osszehasonlitas.csv').open('w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fields)
            writer.writeheader()
            writer.writerows(rows)
        dump(out / 'run.json', {
            'task': bo.TASK, 'profile': profile.name,
            'path_settings': settings.to_json(), 'path_settings_sha256': settings.sha256(),
            'layer_policy': policy.to_json(), 'layer_policy_sha256': policy.sha256(),
            'models': sorted({r['model'] for r in rows}), 'errors': errors,
            'code': {m.__name__: mesh_identity.file_sha256(m.__file__) for m in (al, lt, rs)},
            'physical_status': gk.PHYSICAL_STATUS})
    print(f'Eredmény: {out} | {len(rows)} sor, {len(errors)} hiba', flush=True)
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
