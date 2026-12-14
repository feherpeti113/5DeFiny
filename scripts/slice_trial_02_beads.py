#!/usr/bin/env python3
"""SLICE-TRIAL-02 extension: bead groups deposited when they are ready, compared with the level,
leaning and regional toolpaths.

    .venv-dev/bin/python -B scripts/slice_trial_02_beads.py STL … [--regions NAME …]
                         [--workers 3] [--step 0.2] [--run NAME]

Every model is laid on its best side and cut as in SLICE-TRIAL-01/02
(``scripts/slice_trial_01_toolpaths.py``, whose code is used unchanged): level layers, leaning
layers if they lean, and for the models named by ``--regions`` the regional plan. Then twice with
bead groups (``core.slicing.bead_scheduling``) on the regions of the kept plan (or the whole
model): ``csoportos_egyenletes`` on the uniform layers of those regions, ``csoportos`` with the
local height of every region. Per way, in a new folder of ``headless_results/slice_trial_02``:

    palya.csv.gz, retegek.csv, agak.json, osszefoglalo.json   as in SLICE-TRIAL-01
    utemezes.json      bead ways: dependency graph, dry runs, operations, backtracks, per unit
    szalak.json        the written toolpath read back without the code that made it: beads on
                       beads, stretches over nothing (each one over the limit with its step,
                       height, kind and whether it lies right over an UNRESOLVED layer),
                       extrusion, local coverage of the model's interior

and per model ``terv.json``, ``retegek.png``, ``nezet.png``, ``csoportok.png``; per run
``osszehasonlitas.csv`` and ``run.json``. The STL files are only read. No G-code, no machine
motion, nothing is written to a knowledge store; times assume constant speeds.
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
from collections import Counter
from datetime import datetime
from pathlib import Path

os.environ.setdefault('MPLBACKEND', 'Agg')
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import slice_trial_01_toolpaths as base                                   # noqa: E402

import numpy as np                                                        # noqa: E402

from core import mesh_identity                                            # noqa: E402
from core.machine import machine_profiles as mp                           # noqa: E402
from core.slicing import adaptive_layers as al                            # noqa: E402
from core.slicing import bead_scheduling as bs                            # noqa: E402
from core.slicing import extrusion_math as em                             # noqa: E402
from core.slicing import geometry_knowledge as gk                         # noqa: E402
from core.slicing import layer_toolpath as lt                             # noqa: E402
from core.slicing import region_slicing as rs                             # noqa: E402

TASK = 'SLICE-TRIAL-02 bead groups'
INK, INK2, GRID = base.INK, base.INK2, base.GRID
# categorical slots in fixed order (validated: light surface, all checks pass, contrast WARN →
# values are labelled and the comparison table is written)
base.WAYS.clear()
base.WAYS.update({
    'PLANAR': ('vizszintes', 'Vízszintes rétegek', '#257de0'),
    'ADAPTIVE': ('dontott', 'Döntött rétegek', '#f47230'),
    'REGIONS': ('regios', 'Régiók', '#00b894'),
    'BEADS_UNIFORM': ('csoportos_egyenletes', 'Csoportok, egyenletes rétegek', '#f2a600'),
    'BEADS': ('csoportos', 'Csoportok, saját rétegvastagság', '#ee7fac')})
WAYS = base.WAYS


def say(text):
    print('   ', text, flush=True)


# ------------------------------------------------------------------ a bead way
def geometries(steps, pool, lookup):
    tasks = ((layer, region, start, end, lookup) for region, layer, start, end in steps)
    return list(pool.imap(base._job, tasks, chunksize=2))


def region_volumes(problem, regions, records):
    """Section volume of every region against its cells."""
    made = {}
    for r in records:
        made[r['region']] = made.get(r['region'], 0.0) + r.get('slab_mm3', 0.0)
    out = []
    for k, region in enumerate(regions):
        cells = len(region.cells) * problem.volume.cell ** 3
        out.append({'region': k + 1, 'volume_mm3': cells, 'section_mm3': made.get(k + 1, 0.0),
                    'ratio': made.get(k + 1, 0.0) / cells if cells else None})
    return out


def build_beads(model, way, problem, regions, layer_lists, folder, pool, lookup, policy):
    """Units of the regions, their dependencies, the dry runs, the schedule; then write and
    check everything as ``base.build`` does."""
    folder.mkdir(parents=True)
    settings, started = model['settings'], time.perf_counter()
    steps = [(k + 1, layer, regions[k].start, regions[k].end)
             for k, layers in enumerate(layer_lists) for layer in layers]
    print(f'    {WAYS[way][1]}: {len(steps)} réteg', flush=True)
    made = geometries(steps, pool, lookup)
    corrections = [{'step': k, 'region': steps[k][0], **c} for k, g in enumerate(made)
                   for c in g.get('corrections', ())]
    if corrections:                                         # ADAPT-01.5, internal evidence
        base.dump(folder / 'metszetjavitasok.json', corrections)
    units = bs.units_of([(region, layer, g) for (region, layer, _, _), g in zip(steps, made)])
    print(f'      {len(units)} egység, {time.perf_counter() - started:.0f} s', flush=True)
    out = bs.schedule(units, model['low'], model['high'], settings, model['policy'], policy,
                      model['machine'], model['tolerance'], say)
    stack, result = out['stack'], out['result']
    e, rows = 0.0, 0
    with gzip.open(folder / 'palya.csv.gz', 'wt', encoding='ascii', compresslevel=4) as f:
        f.write('step,region,layer,bead,kind,island,x_mm,y_mm,z_mm,thickness_mm,e_mm\n')
        for entry in result['entries']:
            path, record = entry['path'], entry['record']
            if path is None:
                continue
            total = e + np.cumsum(path.filament)
            e = float(total[-1])
            head = f'{record["step"]},{record["region"]},{record["layer"]},'
            tags = [f'{head}{b},{kind[0]},{record["island"]},' for b, kind in enumerate(path.kinds)]
            f.write(''.join('%s%.4f,%.4f,%.4f,%.4f,%.5f\n' % (tags[b], x, y, z, h, t)
                            for b, (x, y, z), h, t in zip(path.bead, path.points.tolist(),
                                                          path.thickness.tolist(),
                                                          total.tolist())))
            rows += len(path.points)
    summary = stack.summary()
    volumes = region_volumes(problem, regions, stack.records)
    reasons = bs.verdict(summary, model['volume_mm3'], volumes, policy)
    shown = {}
    result_out = {'way': way, 'summary': summary,
                  'seconds': round(time.perf_counter() - started, 1), 'points': rows,
                  'reasons': reasons, 'accepted': not reasons, 'region_volumes': volumes}
    fields = list(dict.fromkeys(k for r in stack.records for k in r if k != 'plane'))
    with (folder / 'retegek.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows({k: json.dumps(v) if isinstance(v, list) else v for k, v in r.items()}
                         for r in stack.records)
    base.dump(folder / 'agak.json', {'branches': stack.branches()})
    bad = [{k: r.get(k) for k in ('step', 'region', 'layer', 'unit', 'height_mm', 'codes', 'box')}
           for r in stack.records if r['status'] == lt.UNRESOLVED]
    result_out.update(unresolved=bad, support_places=stack.hanging_regions(),
                      shifted=[], floating=[{k: n[k] for k in ('step', 'region', 'layer',
                                                               'island', 'area_mm2',
                                                               'height_mm')}
                                            for n in stack.nodes
                                            if not n['parents'] and n['raster_mm2'] > 0])
    result_out['blockers'] = base.blockers(model, result_out)
    if summary['bridges_too_long'] or summary['loops_in_the_air']:
        result_out['blockers'].insert(0, {
            'code': 'BEAD_SPANS', 'bridges_too_long': summary['bridges_too_long'],
            'bridge_max_mm': round(summary['bridge_max_mm'], 2),
            'loops_in_the_air': summary['loops_in_the_air'],
            'of_them_above_unresolved': [summary['bridges_too_long_above_unresolved'],
                                         summary['loops_in_the_air_above_unresolved']],
            'too_long_elsewhere': [
                {k: (round(r[k], 3) if isinstance(r[k], float) else r[k])
                 for k in ('step', 'region', 'layer', 'unit', 'height_mm', 'bridges_too_long',
                           'bridge_max_mm', 'loops_in_the_air')}
                for r in stack.records if r['status'] == lt.OK and not r['across_unresolved']
                and (r['bridges_too_long'] or r['loops_in_the_air'])]})
    result_out['verification'] = check = base.verify(model, folder, result_out) if rows else None
    if check and (check['rows'] != rows or check['problems'] or abs(
            check['filament_end_mm'] - check['filament_expected_mm']) > 0.01 * max(
                1, len(units) / 100) or (check['largest_distance_from_the_tip_plane_mm'] or 0)
            > 1e-3):
        raise RuntimeError(f'a kiírt pálya nem egyezik a számítottal: {check}')
    placed = [e['unit'] for e in result['entries']]
    if sorted(placed) != list(range(len(units))):
        raise RuntimeError('nem minden egység került a sorrendbe pontosan egyszer')
    position = {u: k for k, u in enumerate(placed)}
    late = [(u.id, p) for u in units for p in u.parents if position[p] > position[u.id]]
    if late:
        raise RuntimeError(f'egység a szülője előtt: {late[:5]}')
    result_out['schedule'] = {
        'ahead_mm': result['ahead_mm'], 'labels': result['labels'],
        'advance_max_mm': result['advance_max_mm'],
        'over_neighbour_max_mm': result['over_neighbour_max_mm'],
        'splits_apart': result['splits_apart'], 'backtracks': len(result['backtracks']),
        'learned_edges': len(result['learned_edges']), 'forced': result['forced'],
        'graph': out['graph'], 'units_in_order_once': True, 'parents_first': True}
    base.dump(folder / 'utemezes.json', {
        'policy': policy.to_json(), 'policy_sha256': policy.sha256(),
        'reach': out['reach'].to_json(), 'graph': out['graph'], 'dry_runs': out['dry'],
        'chosen_ahead_mm': result['ahead_mm'], 'labels': result['labels'],
        'splits_apart': result['splits_apart'], 'backtracks': result['backtracks'],
        'learned_edges': result['learned_edges'], 'forced': result['forced'],
        'units': [{**units[en['unit']].to_json(), 'step': en['record']['step'],
                   'labels': en['labels'], 'advance_mm': round(en['advance_mm'], 4),
                   'over_neighbour_mm': round(en['over_neighbour_mm'], 4),
                   'infill': None if en['choice'] is None else
                   {k: (round(v, 4) if isinstance(v, float) else v)
                    for k, v in en['choice'].items()}}
                  for en in result['entries']]})
    base.dump(folder / 'osszefoglalo.json', {'model': model['name'], **result_out})
    return {**result_out, 'shown': shown}


# ------------------------------------------------------------------ the toolpath read back
def _runs(free, owner, weight, loop):
    """Lengths of the stretches of ``free`` points bead by bead; a loop goes on across its seam.
    Returns (lengths, beads that are free everywhere, first point of every stretch)."""
    if not free.any():
        return np.zeros(0), 0, np.zeros(0, dtype=int)
    same = np.r_[False, owner[1:] == owner[:-1]]
    begins = free & ~(np.r_[False, free[:-1]] & same)
    run = np.cumsum(begins) - 1
    lengths = np.bincount(run[free], weights=weight[free])
    first = np.flatnonzero(np.r_[True, owner[1:] != owner[:-1]])
    last = np.r_[first[1:] - 1, len(owner) - 1]
    whole = 0
    for a, b in zip(first, last):
        if not (free[a] and free[b]):
            continue
        if free[a:b + 1].all():
            whole += 1
        elif loop[a] and run[a] != run[b]:
            lengths[run[a]] += lengths[run[b]]
            lengths[run[b]] = 0.0
    return lengths, whole, np.flatnonzero(begins)


def _inside_loops(points, loops, margin):
    """Points (xy) inside the loops by the even-odd rule, or within ``margin`` of one."""
    inside = np.zeros(len(points), dtype=bool)
    near = np.zeros(len(points), dtype=bool)
    for ring in loops:
        a, b = ring[:-1], ring[1:]
        ay, by = a[:, 1][None], b[:, 1][None]
        px, py = points[:, 0][:, None], points[:, 1][:, None]
        cross = (ay > py) != (by > py)
        with np.errstate(divide='ignore', invalid='ignore'):
            x = a[:, 0][None] + (py - ay) / (by - ay) * (b[:, 0] - a[:, 0])[None]
        inside ^= (cross & (px < x)).sum(axis=1) % 2 == 1
        d = b - a
        t = np.clip(((px - a[:, 0]) * d[:, 0] + (py - a[:, 1]) * d[:, 1])
                    / np.maximum((d * d).sum(axis=1), 1e-12), 0.0, 1.0)
        gap = np.hypot(px - (a[:, 0] + t * d[:, 0]), py - (a[:, 1] + t * d[:, 1]))
        near |= (gap <= margin).any(axis=1)
    return inside | near


def read_back(model, folder, interior):
    """From ``palya.csv.gz`` and ``retegek.csv`` only: beads on beads, stretches over nothing,
    extrusion, and which of the ``interior`` points of the model lie in a deposited slab."""
    s, policy = model['settings'], model['policy']
    layers = {}
    with (folder / 'retegek.csv').open(encoding='utf-8') as f:
        for r in csv.DictReader(f):
            layers[int(r['step'])] = (np.array(json.loads(r['normal'])), float(r['height_mm']),
                                      float(r['nominal_mm']),
                                      r.get('across_unresolved') in ('True', 'true', '1'))
    steps = {}
    with gzip.open(folder / 'palya.csv.gz', 'rt', encoding='ascii') as f:
        next(f)
        for line in f:
            step, region, layer, bead, kind, island, x, y, z, h, e = line.split(',')
            steps.setdefault(int(step), []).append((int(bead), kind == 'I', float(x), float(y),
                                                    float(z), float(h), float(e)))
    low, high = model['low'] - 2.0, model['high'] + 2.0
    cell = 0.1
    shape = tuple(int(v) for v in np.ceil((high[:2] - low[:2]) / cell)[::-1] + 1)
    top = np.full(shape, -1.0)
    radius = s.width_mm / 2.0 / cell
    reach = int(math.ceil(radius))
    offsets = [(dy, dx) for dy in range(-reach, reach + 1) for dx in range(-reach, reach + 1)
               if dx * dx + dy * dy <= radius ** 2]
    filament = math.pi * (s.filament_mm / 2.0) ** 2
    limit = bs.BeadPolicy().max_bridge_mm
    totals = {'perimeter_mm': 0.0, 'perimeter_on_beads_mm': 0.0, 'infill_mm': 0.0,
              'infill_on_beads_mm': 0.0, 'over_nothing_mm': 0.0}
    longest, over, whole, worst_e, e_last = 0.0, 0, 0, 0.0, 0.0
    stretches, whole_above = [], 0                  # over the limit; beads free right over a gap
    covered = np.zeros(len(interior), dtype=bool)
    for step in sorted(steps):
        a = np.array(steps[step])
        bead, infill, xyz, h, e = a[:, 0].astype(int), a[:, 1] > 0, a[:, 2:5], a[:, 5], a[:, 6]
        same = np.r_[False, bead[1:] == bead[:-1]]
        k = np.flatnonzero(same)
        p0, p1 = xyz[k - 1], xyz[k]
        length = np.linalg.norm(p1 - p0, axis=1)
        h0, h1 = h[k - 1], h[k]
        area = [np.array([em.bead_area_mm2(s.model, s.width_mm, float(t)) for t in v])
                for v in (h0, (h0 + h1) / 2, h1)]
        expected = (area[0] + 4 * area[1] + area[2]) / 6 * length / filament
        if len(k):
            worst_e = max(worst_e, float(np.abs(e[k] - e[k - 1] - expected).max()))
        jumps = e[~same] - np.r_[e_last, e[:-1]][~same]
        if len(jumps) and np.abs(jumps).max() > 1e-4:
            raise RuntimeError(f'{folder.name}: anyag az utazásban, {step}. lépés')
        e_last = float(e[-1])
        n, height, nominal, gap_below = layers[step]
        pieces = np.maximum(1, np.ceil(length / cell).astype(int))
        seg = np.repeat(np.arange(len(k)), pieces)
        t = (np.arange(len(seg)) - np.repeat(np.cumsum(pieces) - pieces, pieces) + 0.5) \
            / np.repeat(pieces, pieces)
        at = p0[seg] + t[:, None] * (p1 - p0)[seg]
        thick = h0[seg] + t * (h1 - h0)[seg]
        w = (length / pieces)[seg]
        under = at - thick[:, None] * n
        r = np.clip(np.floor((under[:, 1] - low[1]) / cell).astype(int), 0, shape[0] - 1)
        c = np.clip(np.floor((under[:, 0] - low[0]) / cell).astype(int), 0, shape[1] - 1)
        held = (under[:, 2] <= 0.25 * policy.step_mm) | \
            (top[r, c] >= under[:, 2] - 0.25 * policy.step_mm)
        kind = infill[k][seg]
        totals['infill_mm'] += float(w[kind].sum())
        totals['infill_on_beads_mm'] += float(w[kind & held].sum())
        totals['perimeter_mm'] += float(w[~kind].sum())
        totals['perimeter_on_beads_mm'] += float(w[~kind & held].sum())
        totals['over_nothing_mm'] += float(w[~held].sum())
        runs, free, begin = _runs(~held, bead[k][seg], w, ~kind)
        if len(runs):
            longest = max(longest, float(runs.max()))
            over += int((runs > limit).sum())
            for j in np.flatnonzero(runs > limit):
                stretches.append({'step': step, 'height_mm': round(height, 3),
                                  'kind': 'INFILL' if kind[begin[j]] else 'PERIMETER',
                                  'length_mm': round(float(runs[j]), 3),
                                  'above_unresolved': bool(gap_below)})
        whole += free
        whole_above += free if gap_below else 0
        rr, cc = np.floor((at[:, 1] - low[1]) / cell).astype(int), \
            np.floor((at[:, 0] - low[0]) / cell).astype(int)
        for dy, dx in offsets:                          # what this step lays down
            r2, c2 = np.clip(rr + dy, 0, shape[0] - 1), np.clip(cc + dx, 0, shape[1] - 1)
            top[r2, c2] = np.maximum(top[r2, c2], at[:, 2])
        # the slab of this step: inside its perimeter loops, between its planes
        g = -n[:2] / n[2]
        upper = height + interior[:, :2] @ g
        mine = np.flatnonzero(~covered & (interior[:, 2] <= upper + 1e-6)
                              & (interior[:, 2] >= upper - nominal / n[2] - 1e-6))
        if len(mine):
            loops = [xyz[bead == b][:, :2] for b in np.unique(bead[~infill])]
            loops = [l for l in loops if len(l) > 2]
            if loops:
                covered[mine] = _inside_loops(interior[mine, :2], loops, s.width_mm / 2 + 0.05)
    miss = interior[~covered]
    away = np.zeros(0)
    if len(miss):
        surface = model['samples'].points
        away = np.array([float(np.sqrt(((surface - p) ** 2).sum(axis=1)).min()) for p in miss])
    deep = s.width_mm / 2 + 2 * policy.step_mm
    return {**totals,
            'infill_on_beads_share': totals['infill_on_beads_mm'] / max(totals['infill_mm'], 1e-9),
            'perimeter_on_beads_share': totals['perimeter_on_beads_mm']
            / max(totals['perimeter_mm'], 1e-9),
            'longest_stretch_over_nothing_mm': longest, 'stretches_over_limit': int(over),
            'beads_wholly_over_nothing': int(whole), 'largest_extrusion_error_mm': worst_e,
            # where they are: right over a layer whose section is UNRESOLVED, or elsewhere
            'stretches_over_limit_above_unresolved': sum(x['above_unresolved'] for x in stretches),
            'beads_wholly_over_nothing_above_unresolved': int(whole_above),
            'longest_stretch_elsewhere_mm': max((x['length_mm'] for x in stretches
                                                 if not x['above_unresolved']), default=0.0),
            'over_limit_elsewhere_kinds': dict(Counter(x['kind'] for x in stretches
                                                       if not x['above_unresolved'])),
            'over_limit_elsewhere_heights_mm': sorted({round(x['height_mm'], 1) for x in stretches
                                                       if not x['above_unresolved']})[:40],
            'over_limit_stretches': stretches,
            'steps': len(steps), 'interior_points': len(interior),
            'interior_covered_share': float(covered.mean()) if len(interior) else None,
            'interior_missing': int(len(miss)),
            'interior_missing_deeper_than_mm': deep,
            'interior_missing_deep': int((away > deep).sum()),
            'missing_deep_heights_mm': sorted({round(float(z), 1)
                                               for z in miss[away > deep][:, 2]})[:40]}


# ------------------------------------------------------------------ one model
def decomposition(model, problem, results, chosen):
    """Regions for the bead ways: the kept regional plan, else the whole model, leaning if the
    leaning layers were kept as better than the level ones."""
    if chosen is not None:
        return chosen.regions, 'REGIONS'
    planar = next(r for r in results if r['way'] == 'PLANAR')
    leaning = next((r for r in results if r['way'] == 'ADAPTIVE'), None)
    if leaning is not None and set(leaning['reasons']) <= set(planar['reasons']) and \
            leaning['summary']['hanging_mm2'] < planar['summary']['hanging_mm2']:
        return [problem.root(rs.ADAPTIVE)], 'ADAPTIVE'
    return [problem.root(rs.LEVEL)], 'PLANAR'


def staircases(problem, regions, layer_lists):
    """Staircase of the layers on the side faces, the regions together (mean by area)."""
    out, weight = {'max_mm': 0.0, 'mean_mm': 0.0}, 0
    for r, layers in zip(regions, layer_lists):
        found = bs.staircase(problem, r, layers)
        n = int(np.count_nonzero(problem.sample_mask(r)))
        out['max_mm'] = max(out['max_mm'], found['max_mm'])
        out['mean_mm'] += found['mean_mm'] * n
        weight += n
    out['mean_mm'] /= max(weight, 1)
    return out


def trial(model, folder, workers, regions_wanted, known_before, policy):
    lp, settings, machine = model['policy'], model['settings'], model['machine']
    folder.mkdir(parents=True)
    layers, plan = al.adaptive_planes(model['samples'], machine, lp)
    planar_layers = al.planar_layers(model['samples'].height, lp.step_mm)
    ways = {'PLANAR': [(0, l, None, None) for l in planar_layers]}
    record = {'model': model['name'], 'model_file_sha256': model['sha256'],
              'original_geometry_sha256': mesh_identity.geometry_sha256(model['mesh']),
              'orientation': {k: model['found'].selected[k] for k in (
                  'rotation_deg', 'matrix', 'contact_mm2', 'size_mm', 'stability')},
              'geometry': {'decision': model['prepared'].decision,
                           **model['prepared'].identity()},
              'known_before': known_before, 'adaptive': plan, 'regions': None, 'beads': None}
    if plan['leans']:
        ways['ADAPTIVE'] = [(0, l, None, None) for l in layers]
    problem = rs.Problem(model['vertices'], model['faces'], model['samples'], machine, lp,
                         speeds=(settings.extrude_mm_s, settings.travel_mm_s, settings.plate_mm_s))
    found = None
    if regions_wanted:
        found = rs.search(problem, say=say)
        record['regions'] = {'policy': problem.policy.to_json(),
                             'policy_sha256': problem.policy.sha256(),
                             'cell_mm': problem.volume.cell,
                             'cells_mm3': problem.volume.volume_mm3, 'log': found['log'],
                             'tried': []}
    base.dump(folder / 'terv.json', record)
    results, chosen, lookup = [], None, None
    with multiprocessing.get_context('spawn').Pool(
            workers, base._start, (model['vertices'], model['faces'], model['tolerance'],
                                   settings, model['prepared'].policy)) as pool:
        for way, steps in ways.items():
            print(f'    {WAYS[way][1]}: {len(steps)} réteg', flush=True)
            results.append(base.build(model, way, steps, folder / WAYS[way][0], pool))
        if found is not None:                      # as SLICE-TRIAL-01/02 does
            split = [p for p in found['ranking'] if len(p.regions) > 1]
            for attempt, p in enumerate(split[:3]):
                path = folder / f'regiok_{attempt + 1}.npz'
                at = rs.RegionLookup.of(problem.volume, p)
                np.savez_compressed(path, low=at.low, cell=at.cell, grid=at.grid)
                steps = [(k + 1, l, p.regions[k].start, p.regions[k].end)
                         for k, first, stop in p.blocks
                         for l in problem.layers(p.regions[k])[first:stop]]
                name = WAYS['REGIONS'][0] + ('' if attempt == 0 else f'_{attempt + 1}')
                print(f'    Régiók, {attempt + 1}. terv: {len(p.regions)} régió, '
                      f'{len(steps)} réteg', flush=True)
                result = base.build(model, 'REGIONS', steps, folder / name, pool, str(path))
                worse = sorted(set(result['reasons']) - set(results[0]['reasons']))
                record['regions']['tried'].append(
                    {'plan': p.describe(), 'folder': name, 'reasons': result['reasons'],
                     'worse_than_level': worse})
                if not worse:
                    results.append(result)
                    chosen, lookup = p, str(path)
                    break
                print('      elvetve:', worse, flush=True)
                result['way'] = 'REGIONS'
                model.setdefault('refused', []).append(result)
            record['regions']['chosen'] = (
                record['regions']['tried'][-1]['folder'] if chosen is not None else None)
        regions, under = decomposition(model, problem, results, chosen)
        uniform = [planar_layers] if under == 'PLANAR' else \
            [problem.layers(r) for r in regions]
        local, local_records = [], []
        for r in regions:
            layers_r, rec = bs.local_layers(problem, r, settings, policy)
            local.append(layers_r)
            local_records.append(rec)
        record['beads'] = {'version': bs.VERSION, 'policy': policy.to_json(),
                           'policy_sha256': policy.sha256(), 'decomposition': under,
                           'regions': len(regions), 'local_layers': local_records,
                           'staircase': {}}
        for way, lists in (('BEADS_UNIFORM', uniform), ('BEADS', local)):
            result = build_beads(model, way, problem, regions, lists, folder / WAYS[way][0], pool,
                                 lookup if len(regions) > 1 else None, policy)
            result['staircase'] = staircases(problem, regions, lists)
            results.append(result)
    # the staircase of the baselines, on the same faces
    root = problem.root(rs.LEVEL)
    found_stairs = {'PLANAR': staircases(problem, [root], [planar_layers])}
    if 'ADAPTIVE' in ways:
        found_stairs['ADAPTIVE'] = staircases(problem, [problem.root(rs.ADAPTIVE)], [layers])
    if chosen is not None:
        found_stairs['REGIONS'] = staircases(problem, chosen.regions,
                                             [problem.layers(r) for r in chosen.regions])
    for r in results:
        r.setdefault('staircase', found_stairs.get(r['way']))
        record['beads']['staircase'][r['way']] = r['staircase']
    base.dump(folder / 'terv.json', record)
    if mesh_identity.file_sha256(model['path']) != model['sha256']:
        raise RuntimeError(f'{model["path"]} megváltozott a futás közben')
    checks = {}
    random = np.random.default_rng(7)
    cells = problem.volume.points
    interior = cells[random.choice(len(cells), min(len(cells), 4000), replace=False)]
    for r in results:
        checks[r['way']] = read_back(model, folder / WAYS[r['way']][0], interior)
        base.dump(folder / WAYS[r['way']][0] / 'szalak.json', checks[r['way']])
        print(f'    visszaolvasva: {WAYS[r["way"]][1]}', flush=True)
    base.draw_layers(model, [r for r in results if r['shown']], folder / 'retegek.png')
    base.draw_view(model['name'], folder)
    draw_beads(model, folder, results, checks)
    rows = []
    for r in results + model.get('refused', []):
        s = r['summary']
        extrude = (s['perimeter_mm'] + s['infill_mm']) / settings.extrude_mm_s
        travel = s['travel_mm'] / settings.travel_mm_s
        row = {'model': model['name'], 'way': r['way'], 'accepted': r['accepted'],
               'reasons': ' '.join(r['reasons']),
               'refused_plan': r in model.get('refused', []),
               'extrusion_h': extrude / 3600, 'travel_h': travel / 3600,
               'plate_h': s['time_estimate_h'] - (extrude + travel) / 3600,
               **{k: (round(v, 4) if isinstance(v, float) else
                      json.dumps(v) if isinstance(v, (dict, list)) else v)
                  for k, v in s.items()}, 'seconds': r['seconds'], 'points': r['points']}
        if r['way'] in checks and r not in model.get('refused', []):
            row.update({f'read_{k}': round(v, 4) if isinstance(v, float) else v
                        for k, v in checks[r['way']].items() if k != 'over_limit_stretches'})
        if r.get('staircase'):
            row.update(staircase_max_mm=round(r['staircase']['max_mm'], 4),
                       staircase_mean_mm=round(r['staircase']['mean_mm'], 4))
        if r.get('schedule'):
            sch = r['schedule']
            row.update(ahead_mm=sch['ahead_mm'], advance_max_mm=round(sch['advance_max_mm'], 3),
                       over_neighbour_max_mm=round(sch['over_neighbour_max_mm'], 3),
                       backtracks=sch['backtracks'],
                       splits_apart=sch['splits_apart'], forced=sch['forced'],
                       labels=json.dumps(sch['labels']))
        rows.append(row)
    base.dump(folder / 'sorok.json', rows)


# ------------------------------------------------------------------ picture
def draw_beads(model, folder, results, checks):
    """How the bead ways deposit: order and height, local thickness, beads on beads, time."""
    import matplotlib.pyplot as plt
    ways = [r['way'] for r in results]
    fig, axes = plt.subplots(2, 2, figsize=(16, 11), facecolor='white')
    fig.subplots_adjust(left=.05, right=.98, top=.87, bottom=.05, wspace=.16, hspace=.42)
    fig.text(.05, .95, f'{model["name"]}: csoportos lerakás', fontsize=19, color=INK)
    rows = {}
    for way in ways:
        with (folder / WAYS[way][0] / 'retegek.csv').open(encoding='utf-8') as f:
            rows[way] = [r for r in csv.DictReader(f) if r['status'] == lt.OK]
    ahead = {r['way']: r['schedule']['ahead_mm'] for r in results if r.get('schedule')}
    ax = axes[0, 0]
    base._axes(ax)
    for way in ('BEADS_UNIFORM', 'BEADS'):
        if way in rows:
            ax.scatter([int(r['step']) for r in rows[way]],
                       [float(r['height_mm']) for r in rows[way]], s=3, lw=0,
                       color=WAYS[way][2], rasterized=True,
                       label=f'{WAYS[way][1]} (előrehaladás legfeljebb '
                             f'{base.number(ahead.get(way, 0))} mm)')
    ax.set_title('Lerakási sorrend: a lerakott egység magassága (mm)\naz egységek sorszáma '
                 'szerint (egység: egy sziget egy rétegben)', loc='left', fontsize=12, color=INK)
    ax.legend(frameon=False, fontsize=9.5, labelcolor=INK2, loc='lower right', markerscale=3)
    ax = axes[0, 1]
    base._axes(ax)
    for way in ('PLANAR', 'BEADS'):
        pairs = sorted({(float(r['height_mm']), float(r['nominal_mm'])) for r in rows[way]})
        ax.scatter([h for h, _ in pairs], [t for _, t in pairs], s=6, lw=0,
                   color=WAYS[way][2], label=WAYS[way][1])
    ax.set_ylim(0, 0.34)
    ax.set_title('Rétegvastagság (mm)\na magasság (mm) szerint', loc='left', fontsize=12,
                 color=INK)
    ax.legend(frameon=False, fontsize=9.5, labelcolor=INK2, loc='lower right', markerscale=2)

    def bars(ax, values, text, limit):
        base._axes(ax)
        ax.grid(axis='y', visible=False)
        for k, (way, v) in enumerate(zip(ways, values)):
            ax.barh(k, v, color=WAYS[way][2], height=.42)
            ax.text(0, k - .36, WAYS[way][1], fontsize=10, color=INK2, va='bottom')
            ax.text(v + limit * .01, k, text(k, v), va='center', fontsize=10, color=INK)
        ax.set_yticks([])
        ax.set_ylim(len(ways) - .5, -.9)
        ax.set_xlim(0, limit)
    ax = axes[1, 0]
    bars(ax, [100 * checks[w]['infill_on_beads_share'] for w in ways],
         lambda k, v: f'{base.number(v)} %, leghosszabb szakasz a levegőben '
                      f'{base.number(checks[ways[k]]["longest_stretch_over_nothing_mm"], 1)} mm',
         150)
    ax.set_xticks(range(0, 101, 20))
    ax.set_title('A kitöltés hány %-a fekszik szálon\n(a kiírt pályából visszaolvasva)',
                 loc='left', fontsize=12, color=INK)
    ax = axes[1, 1]
    s = model['settings']
    hours = [r['summary']['time_estimate_h'] for r in results]
    bars(ax, hours, lambda k, v: f'{base.number(v, 2)} óra, üresjárat '
                                 f'{base.number(results[k]["summary"]["travel_mm"] / 1000)} m',
         max(hours) * 1.6)
    ax.set_title(f'Becsült idő (óra)\nállandó sebességek: {base.number(s.extrude_mm_s)} és '
                 f'{base.number(s.travel_mm_s)} mm/s', loc='left', fontsize=12, color=INK)
    fig.savefig(folder / 'csoportok.png', dpi=100)
    plt.close(fig)


# ------------------------------------------------------------------ run
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('stl', nargs='+', type=Path)
    ap.add_argument('--regions', nargs='*', default=[], help='names of the models to decompose')
    ap.add_argument('--workers', type=int, default=3)
    ap.add_argument('--step', type=float, default=0.2, help='layer step in mm')
    ap.add_argument('--known', type=Path, help='geometry knowledge store, only read',
                    default=ROOT / 'geometry_knowledge' / 'geometry_knowledge.sqlite')
    ap.add_argument('--out-root', type=Path, default=ROOT / 'headless_results' / 'slice_trial_02')
    ap.add_argument('--run', default=None, help='name of the run folder; may exist already')
    args = ap.parse_args()
    profile = mp.load_active_profile()
    settings, lp = lt.PathSettings(), al.LayerPolicy(step_mm=args.step)
    policy = bs.BeadPolicy()
    machine = al.LayerMachine(profile, lp.tip_clearance_mm)
    out = args.out_root.resolve() / (args.run or datetime.now().strftime('beads_%Y%m%d_%H%M%S'))
    out.mkdir(parents=True, exist_ok=args.run is not None)
    errors = []
    for k, path in enumerate(args.stl, 1):
        path = path.resolve()
        print(f'[{k}/{len(args.stl)}] {path.name}', flush=True)
        try:
            model = base.load(path, profile, machine, settings, lp)
            trial(model, out / path.stem, args.workers,
                  any(n in (path.name, path.stem) for n in args.regions),
                  base.known(args.known, model), policy)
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
        base.dump(out / 'run.json', {
            'task': TASK, 'profile': profile.name,
            'path_settings': settings.to_json(), 'path_settings_sha256': settings.sha256(),
            'layer_policy': lp.to_json(), 'layer_policy_sha256': lp.sha256(),
            'bead_policy': policy.to_json(), 'bead_policy_sha256': policy.sha256(),
            'models': sorted({r['model'] for r in rows}), 'errors': errors,
            'code': {m.__name__: mesh_identity.file_sha256(m.__file__)
                     for m in (al, lt, rs, bs, base)},
            'physical_status': gk.PHYSICAL_STATUS})
    print(f'Eredmény: {out} | {len(rows)} sor, {len(errors)} hiba', flush=True)
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
