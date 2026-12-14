#!/usr/bin/env python3
"""TASK-02.7.4 – simplified motion-space map (head ↔ bed, beam ↔ bed).

  .venv-dev/bin/python scripts/task_02_07_04_simplified_map.py --processes 4

Inputs (read-only): headless_results/task_02_07_02/<fp>/all (search),
headless_results/task_02_07_03/<fp>/densify/densify.sqlite (densification),
headless_results/task_02_07_02/<fp>/beam_swept (beam boundary records, for the
critical beam points). Output: headless_results/task_02_07_04/<fp>/
  simplified_nodes.csv, simplified_limits.csv, simplified_summary.json,
  simplified_polar_map.png, simplified_topview.png, simplified_sideview.png,
  pairs.sqlite (pair distances on the existing lattice nodes, resumable)
"""
import argparse
import csv
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
_SAVED = list(sys.path)
sys.path.insert(0, str(SOURCE))
try:
    import core                                                     # noqa: E402
    from core.machine import boundary_search as bs                  # noqa: E402
    from core.machine import coverage_map as cm                     # noqa: E402
    from core.machine import machine_profiles as mp                 # noqa: E402
    from core.machine import simplified_map as sm                   # noqa: E402
finally:
    sys.path[:] = _SAVED
if SOURCE not in Path(core.__file__).resolve().parents:
    raise ImportError(f'A core csomag nem az aktív forrásból jött: {core.__file__}')

import matplotlib                                                   # noqa: E402
matplotlib.use('Agg')
import matplotlib.pyplot as plt                                     # noqa: E402
from matplotlib.colors import ListedColormap                        # noqa: E402
from matplotlib.lines import Line2D                                # noqa: E402
from matplotlib.patches import Patch, Polygon, Rectangle            # noqa: E402

VIEW = ['FREE_DIRECT', 'FREE_INFERRED', 'HEAD_CLEARANCE', 'HEAD_CONTACT', 'BEAM_CLEARANCE',
        'BEAM_CONTACT', 'MIXED', 'OUT_OF_LIMITS', 'UNKNOWN', 'OTHER_PAIR']
COLORS = ['#2e7d32', '#a5d6a7', '#ffb74d', '#e65100', '#64b5f6', '#0d47a1', '#8e24aa',
          '#616161', '#212121', '#000000']
LABELS = {'FREE_DIRECT': 'szabad – közvetlenül számolt',
          'FREE_INFERRED': 'szabad – következtetett',
          'HEAD_CLEARANCE': 'HEAD_TO_BED – 5 mm-es hézagsértés',
          'HEAD_CONTACT': 'HEAD_TO_BED – tényleges érintkezés',
          'BEAM_CLEARANCE': 'BEAM_TO_BED – 5 mm-es hézagsértés',
          'BEAM_CONTACT': 'BEAM_TO_BED – tényleges érintkezés',
          'MIXED': 'MIXED – a fej és a híd is sérti (szín = elsődleges a tábl.-ban)',
          'OUT_OF_LIMITS': 'OUT_OF_LIMITS – aktuátor-/dőléshatár',
          'UNKNOWN': 'UNKNOWN', 'OTHER_PAIR': 'más pár (pl. váz)'}
CMAP = ListedColormap(COLORS)
BANNER = ('NOT_SAFE · NOT_FULLY_VALIDATED · Z-kocsik és teleszkópok: '
          'USER_EXCLUDED_FROM_ACTIVE_COLLISION_MAP (tervezői kizárás, nem geometriai bizonyítás)')


def view_class(row):
    s, d = row['state'], row['state_detail']
    if s == 'FREE':
        return 'FREE_DIRECT' if row['inspection'] == 'direct' else 'FREE_INFERRED'
    if s == 'HEAD_TO_BED':
        return 'HEAD_CONTACT' if d == 'INTERSECTION' else 'HEAD_CLEARANCE'
    if s == 'BEAM_TO_BED':
        return 'BEAM_CONTACT' if d == 'INTERSECTION' else 'BEAM_CLEARANCE'
    return s if s in VIEW else 'UNKNOWN'


def legend(extra=()):
    h = [Patch(color=c, label=LABELS[v]) for v, c in zip(VIEW[:8], COLORS[:8])]
    h.append(Line2D([], [], marker='.', ls='', color='#0d47a1',
                    label='a híd–asztal 5 mm-es határa (a fej mögötti tartományban is)'))
    return h + list(extra)


def build_grid(nodes, lat):
    idx = np.zeros((lat.na, lat.nt, lat.nz), dtype=float)
    direct = np.zeros(idx.shape, dtype=bool)
    beam = np.zeros(idx.shape, dtype=np.int8)          # 1 clearance, 2 contact
    k = {v: i for i, v in enumerate(VIEW)}
    for n, row in enumerate(nodes):
        ia, rem = divmod(n, lat.nt * lat.nz)
        it, iz = divmod(rem, lat.nz)
        idx[ia, it, iz] = k[view_class(row)]
        direct[ia, it, iz] = row['inspection'] == 'direct'
        d = row['beam_distance_mm']
        if d is not None:
            beam[ia, it, iz] = 2 if d <= 1e-6 else (1 if d < 5.0 - 1e-6 else 0)
    return idx, direct, beam


def beam_edges(beam, lat, axis):
    """Lattice points where the beam pair state starts to be violated."""
    if axis == 'tilt':
        lo, hi = beam[:, :-1, :], beam[:, 1:, :]
    else:
        lo, hi = beam[:, :, :-1], beam[:, :, 1:]
    return np.nonzero((lo == 0) & (hi > 0))


def draw_polar(lat, idx, direct, beam, path, fp):
    slices = [-5.0, 5.0, 21.0, 41.0, 61.0, 81.0, 121.0, 201.0]
    az = lat.a0 + np.arange(lat.na) * lat.da
    th = np.radians(np.append(az - lat.da / 2, az[-1] + lat.da / 2))
    r = lat.t0 + np.arange(lat.nt) * lat.dt
    r_edges = np.clip(np.append(r - lat.dt / 2, r[-1] + lat.dt / 2), 0, None)
    T, R = np.meshgrid(th, r_edges, indexing='ij')
    ia_e, it_e, iz_e = beam_edges(beam, lat, 'tilt')
    fig, axes = plt.subplots(2, 4, subplot_kw={'projection': 'polar'}, figsize=(20, 11.5))
    for ax, zv in zip(axes.flat, slices):
        k = int(round((zv - lat.z0) / lat.dz))
        data, dr = idx[:, :, k], direct[:, :, k]
        faded = np.ma.masked_where(dr | (data <= 1), data)
        shown = np.ma.masked_where(~dr & (data > 1), data)
        for layer, alpha in ((faded, 0.45), (shown, 1.0)):
            ax.pcolormesh(T, R, layer, cmap=CMAP, vmin=-0.5, vmax=len(VIEW) - 0.5, alpha=alpha,
                          shading='flat', edgecolors='none', antialiased=False, rasterized=True)
        sel = iz_e == k
        if sel.any():
            ax.scatter(np.radians(lat.a0 + ia_e[sel] * lat.da), r[it_e[sel] + 1], s=6,
                       c='#0d47a1', lw=0, zorder=5)
        ax.set_title(f'asztalközép Z = {lat.z0 + k * lat.dz:.0f} mm', fontsize=11, pad=18)
        ax.set_theta_zero_location('E')
        ax.tick_params(labelsize=7)
    fig.legend(handles=legend(), loc='lower center', ncol=3, fontsize=9, frameon=False)
    fig.suptitle('Egyszerűsített mozgástér: fej ↔ asztal és híd ↔ asztal · szög = dőlésirány '
                 '(lejtés, 0° = +X), sugár = dőlés [°]\n' + BANNER + f' · gép {fp}', fontsize=11)
    fig.tight_layout(rect=(0, 0.08, 1, 0.93))
    fig.savefig(path, dpi=110)
    plt.close(fig)


def read_boundary_points(path):
    out = []
    if not path.is_file():
        return out
    with path.open(encoding='utf-8') as handle:
        for row in csv.DictReader(handle):
            if row['critical_contour_world_mm'] and row['to_state'].startswith('COLLISION'):
                out.append((json.loads(row['critical_contour_world_mm']), row['to_state'],
                            row['cause'], float(row['azimuth_deg'])))
    return out


def draw_topview(scene, ev, head_pts, beam_pts, poses, path, fp):
    fig, ax = plt.subplots(figsize=(12, 12.5))
    for lo, hi in scene['partners'].get('machine_frame', {}).get('boxes', []):
        ax.add_patch(Rectangle((lo[0], lo[1]), hi[0] - lo[0], hi[1] - lo[1], fc='#f2f2f2',
                               ec='#bdbdbd', lw=0.5))
    for cid, color, label in (('heater_block', '#e65100', 'fej söpört burka'),
                              ('corexy_beam', '#0d47a1', 'híd söpört burka')):
        for lo, hi in scene['partners'].get(cid, {}).get('boxes', []):
            ax.add_patch(Rectangle((lo[0], lo[1]), hi[0] - lo[0], hi[1] - lo[1], fill=False,
                                   ec=color, lw=2.2, ls='--', label=label))
    for (a, t, z), color, label in poses:
        outline = cm.plate_outline(ev, a, t, z)
        if outline is not None:
            ax.add_patch(Polygon(outline[:, :2], closed=True, fill=False, ec=color, lw=2,
                                 label=label))
    for pts, color, label in ((head_pts, '#e65100', 'kritikus sarok – fej ↔ asztal'),
                              (beam_pts, '#0d47a1', 'kritikus sarok – híd ↔ asztal')):
        contact = np.array([p[0][:2] for p in pts if p[1].endswith('INTERSECTION')])
        clear = np.array([p[0][:2] for p in pts if p[1].endswith('CLEARANCE')])
        if len(clear):
            ax.scatter(clear[:, 0], clear[:, 1], s=4, c=color, alpha=0.25, lw=0,
                       label=label + ' (első hézagsértés)')
        if len(contact):
            ax.scatter(contact[:, 0], contact[:, 1], s=9, c=color, alpha=0.8, lw=0.8, marker='x',
                       label=label + ' (első érintkezés)')
    for i, (x, y) in enumerate(scene['joints_xy'], 1):
        ax.add_patch(Rectangle((x - 12, y - 12), 24, 24, fill=False, ec='#9e9e9e', lw=1, ls=':'))
        ax.plot([x, scene['bed_center_xy'][0]], [y, scene['bed_center_xy'][1]], color='#bdbdbd',
                ls=':', lw=1)
        ax.annotate(f'Z{i}', (x, y), xytext=(x + 14, y + 14), fontsize=8, color='#757575')
    ax.plot([], [], color='#9e9e9e', ls=':', label='Z-kocsik és teleszkópok: '
            + sm.USER_EXCLUSION_LABEL)
    ax.text(-90, 490, BANNER, fontsize=7.5, color='#b71c1c', wrap=True)
    ax.text(-90, 476, 'Vázoszlopok: geometria nincs – NOT_FULLY_VALIDATED (nem felhasználói '
            'kizárás). Fúvóka–asztal: tervezett érintkezés.', fontsize=8, color='#424242')
    handles, labels = ax.get_legend_handles_labels()
    uniq = dict(zip(labels, handles))
    ax.legend(uniq.values(), uniq.keys(), loc='lower left', fontsize=8, markerscale=3)
    ax.set_xlim(-95, 515)
    ax.set_ylim(-95, 515)
    ax.set_aspect('equal')
    ax.grid(alpha=0.3)
    ax.set_xlabel('világ X [mm]')
    ax.set_ylabel('világ Y [mm]')
    ax.set_title(f'Egyszerűsített felülnézet (fej ↔ asztal, híd ↔ asztal) · gép {fp}')
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def first_on_line(nodes_line, key):
    """First tilt index on a (az, z) line where predicate(key) is true."""
    for i, row in enumerate(nodes_line):
        if key(row):
            return i
    return None


def draw_sideview(lat, idx, direct, beam, scene, ev, nodes, path, fp):
    head = scene['partners']['heater_block']['boxes'][0]
    beam_box = scene['partners']['corexy_beam']['boxes'][0]
    head_bottom = max(head[0][2], head[1][2])
    beam_bottom, beam_top = max(beam_box[0][2], beam_box[1][2]), min(beam_box[0][2], beam_box[1][2])
    fig, axes = plt.subplots(2, 2, figsize=(18, 13.5))
    tilts = lat.t0 + np.arange(lat.nt) * lat.dt
    for col, azimuth in enumerate((210.0, 0.0)):
        ia = int(round(((azimuth - lat.a0) % 360.0) / lat.da))
        ax = axes[0, col]
        ax.axhline(0, color='k', lw=1.2, label='fúvókacsúcs Z = 0')
        ax.axhline(head_bottom, color='#e65100', lw=1.4, label=f'fej alja Z = {head_bottom:g}')
        ax.axhline(head_bottom + 5, color='#e65100', lw=0.8, ls=':', label='5 mm a fej alatt')
        ax.axhspan(beam_top, beam_bottom, color='#0d47a1', alpha=0.15,
                   label=f'híd {beam_top:g}…{beam_bottom:g} (alsó sík NEM mért)')
        ax.axhline(beam_bottom + 5, color='#0d47a1', lw=0.8, ls=':', label='5 mm a híd alatt')
        curves = [((azimuth, 0.0, -5.0), '#2e7d32', 'legmagasabb szabad vízszintes (Z −5)')]

        def line(iz):
            base = (ia * lat.nt) * lat.nz + iz
            return [nodes[base + it * lat.nz] for it in range(lat.nt)]
        z41 = int(round((41.0 - lat.z0) / lat.dz))
        L = line(z41)
        for label, color, pred in (
                ('fej: első hézagsértés', '#ffb74d',
                 lambda r: r['head_distance_mm'] is not None and r['head_distance_mm'] < 5),
                ('fej: első érintkezés', '#e65100',
                 lambda r: r['head_distance_mm'] is not None and r['head_distance_mm'] <= 1e-6)):
            i = first_on_line(L, pred)
            if i is not None:
                curves.append(((azimuth, tilts[i], lat.z0 + z41 * lat.dz), color,
                               f'{label} (Z {lat.z0 + z41 * lat.dz:.0f}, ≈{tilts[i]:.1f}°)'))
        best = None                                         # beam: smallest tilt over z
        for iz in range(lat.nz):
            i = first_on_line(line(iz), lambda r: r['beam_distance_mm'] is not None
                              and r['beam_distance_mm'] < 5)
            if i is not None and (best is None or i < best[0]):
                best = (i, iz)
        if best:
            i, iz = best
            zb = lat.z0 + iz * lat.dz
            curves.append(((azimuth, tilts[i], zb), '#64b5f6',
                           f'híd: első hézagsértés (Z {zb:.0f}, ≈{tilts[i]:.1f}°)'))
            j = first_on_line(line(iz), lambda r: r['beam_distance_mm'] is not None
                              and r['beam_distance_mm'] <= 1e-6)
            if j is not None:
                curves.append(((azimuth, tilts[j], zb), '#0d47a1',
                               f'híd: első érintkezés (Z {zb:.0f}, ≈{tilts[j]:.1f}°)'))
        for (a, t, z), color, label in curves:
            sec = cm.plate_section(ev, a, t, z)
            if sec is not None:
                ax.plot(sec[0], sec[1], color=color, lw=2, label=label)
        ax.set_ylim(140, -90)
        ax.set_xlim(-320, 320)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8, loc='lower left')
        ax.set_xlabel(f'vízszintes távolság az asztalközéptől a {azimuth:g}°-os lejtésirányban [mm]')
        ax.set_ylabel('világ Z [mm] (+Z lefelé)')
        ax.set_title(f'Metszet a {azimuth:g}°-os irányban – asztal felső síkja (középvonal)')
        ax = axes[1, col]
        te = np.append(tilts - lat.dt / 2, tilts[-1] + lat.dt / 2)
        zs = lat.z0 + np.arange(lat.nz) * lat.dz
        ze = np.append(zs - lat.dz / 2, zs[-1] + lat.dz / 2)
        data, dr = idx[ia], direct[ia]
        faded = np.ma.masked_where(dr | (data <= 1), data)
        shown = np.ma.masked_where(~dr & (data > 1), data)
        for layer, alpha in ((faded, 0.45), (shown, 1.0)):
            ax.pcolormesh(te, ze, layer.T, cmap=CMAP, vmin=-0.5, vmax=len(VIEW) - 0.5,
                          alpha=alpha, edgecolors='none', antialiased=False, rasterized=True)
        b = beam[ia]
        it_e, iz_e = np.nonzero((b[:-1, :] == 0) & (b[1:, :] > 0))
        ax.scatter(tilts[it_e + 1], zs[iz_e], s=8, c='#0d47a1', lw=0, zorder=5)
        ax.set_ylim(zs[-1], zs[0])
        ax.set_xlabel('dőlés [°]')
        ax.set_ylabel('asztalközép világ-Z [mm]')
        ax.set_title(f'Állapot a {azimuth:g}°-os irányban (dőlés × Z)')
        if col == 1:
            ax.legend(handles=legend(), fontsize=7, loc='lower right')
    fig.suptitle('Egyszerűsített oldalnézet / metszet · ' + BANNER + f' · gép {fp}', fontsize=10)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(path, dpi=110)
    plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description='TASK-02.7.4 egyszerűsített mozgástér-térkép')
    parser.add_argument('--processes', type=int, default=1)
    parser.add_argument('--budget', type=int, default=None)
    args = parser.parse_args(argv)
    started = time.time()
    profile = mp.load_active_profile(mp.CONFIG_V1_2)
    fp = bs.identity(profile)['machine_fingerprint']
    base = ROOT / 'headless_results'
    out = base / 'task_02_07_04' / fp
    smap = sm.SimplifiedMap(base / 'task_02_07_02' / fp / 'all',
                            base / 'task_02_07_03' / fp / 'densify' / 'densify.sqlite', out,
                            mp.CONFIG_V1_2, processes=args.processes)
    status = smap.run(budget=args.budget)
    if status != 'complete':
        print('MEGSZAKÍTVA – ugyanezzel a paranccsal folytatható.')
        smap.close()
        return 2
    lat = smap.lattice
    nodes = list(smap.nodes())
    keys = list(nodes[0])
    with (out / 'simplified_nodes.csv').open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=keys)
        writer.writeheader()
        writer.writerows(nodes)
    # per (direction, plate z): free tilt from 0 and what limits it
    limits = []
    tilts = lat.t0 + np.arange(lat.nt) * lat.dt
    for ia in range(lat.na):
        for iz in range(lat.nz):
            line = [nodes[(ia * lat.nt + it) * lat.nz + iz] for it in range(lat.nt)]
            first = next((i for i, r in enumerate(line) if r['state'] != 'FREE'), None)
            head_first = next((i for i, r in enumerate(line) if r['head_distance_mm'] is not None
                               and r['head_distance_mm'] < 5.0), None)
            beam_first = next((i for i, r in enumerate(line) if r['beam_distance_mm'] is not None
                               and r['beam_distance_mm'] < 5.0), None)
            limits.append({
                'azimuth_deg': line[0]['azimuth_deg'], 'plate_z_mm': line[0]['plate_z_mm'],
                'free_tilt_from_0_deg': None if first == 0 else
                (tilts[-1] if first is None else tilts[first - 1]),
                'limited_by': None if first is None else line[first]['state'],
                'primary_pair': None if first is None else line[first]['critical_pair'],
                'head_first_violation_tilt_deg': None if head_first is None else tilts[head_first],
                'beam_first_violation_tilt_deg': None if beam_first is None else tilts[beam_first],
                'beam_excluded_by_bound': line[0]['beam_excluded_by_bound'],
                'resolution_deg': lat.dt, 'machine_fingerprint': fp})
    with (out / 'simplified_limits.csv').open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(limits[0]))
        writer.writeheader()
        writer.writerows(limits)
    states = Counter(r['state'] for r in nodes)
    by_insp = Counter((r['state'], r['inspection']) for r in nodes)
    mixed_primary = Counter(r['critical_pair'] for r in nodes if r['state'] == 'MIXED')
    detail = Counter((r['state'], r['state_detail']) for r in nodes
                     if r['state'] in ('HEAD_TO_BED', 'BEAM_TO_BED', 'MIXED'))
    limited = Counter(r['limited_by'] for r in limits)
    scene = cm.scene_geometry(profile)
    ev = bs.PoseEvaluator(profile, smap.settings)
    idx, direct, beam = build_grid(nodes, lat)
    draw_polar(lat, idx, direct, beam, out / 'simplified_polar_map.png', fp)
    head_pts = read_boundary_points(base / 'task_02_07_02' / fp / 'all' / 'boundary_points.csv')
    beam_pts = read_boundary_points(base / 'task_02_07_02' / fp / 'beam_swept' /
                                    'boundary_points.csv')
    z41 = lat.z0 + round((41.0 - lat.z0) / lat.dz) * lat.dz
    ia210 = int(round(((210.0 - lat.a0) % 360.0) / lat.da)) % lat.na
    poses = [((0.0, 0.0, 20.0), '#2e7d32', 'asztal vízszintes (Z = 20)')]
    line210 = [nodes[(ia210 * lat.nt + it) * lat.nz + int(round((z41 - lat.z0) / lat.dz))]
               for it in range(lat.nt)]
    i = next((k for k, r in enumerate(line210) if r['head_distance_mm'] is not None
              and r['head_distance_mm'] < 5), None)
    if i:
        poses.append(((210.0, tilts[i - 1], z41), '#e65100',
                      f'utolsó szabad dőlés a fej előtt (210°, Z {z41:.0f}, {tilts[i - 1]:g}°)'))
    best = None                                  # 210°: smallest beam-violating tilt over Z
    for iz in range(lat.nz):
        line_b = [nodes[(ia210 * lat.nt + it) * lat.nz + iz] for it in range(lat.nt)]
        j = next((k for k, r in enumerate(line_b) if r['beam_distance_mm'] is not None
                  and r['beam_distance_mm'] < 5), None)
        if j is not None and (best is None or j < best[0]):
            best = (j, lat.z0 + iz * lat.dz)
    if best:
        j, zb = best
        poses.append(((210.0, tilts[j], zb), '#0d47a1',
                      f'első híd–asztal hézagsértés (210°, Z {zb:.0f}, {tilts[j]:g}°)'))
    draw_topview(scene, ev, head_pts, beam_pts, poses, out / 'simplified_topview.png', fp)
    draw_sideview(lat, idx, direct, beam, scene, ev, nodes, out / 'simplified_sideview.png', fp)
    summary = {
        'study': 'TASK-02.7.4', 'identity': smap.identity, 'notes': list(sm.NOTES),
        'qualification': bs.QUALIFICATION,
        'user_excluded': {'label': sm.USER_EXCLUSION_LABEL, 'components': list(sm.USER_EXCLUDED),
                          'basis': 'felhasználói megerősítés 2026-11-24: nem tudnak összeérni a '
                                   'vizsgált szerkezettel (tervezői kizárás, nem bizonyítás)'},
        'not_fully_validated': [u for u in scene['unchecked']
                                if u['component'] not in sm.USER_EXCLUDED],
        'beam_bound': smap.bound, 'pair_pass_z_max_mm': lat.z0 + smap.pass_limit_index() * lat.dz,
        'consistency': smap.consistency(), 'densified_nodes_used': smap.densified,
        'nodes': len(nodes), 'states': dict(states),
        'states_by_inspection': {f'{k[0]}|{k[1]}': v for k, v in sorted(by_insp.items())},
        'collision_detail': {f'{k[0]}|{k[1]}': v for k, v in sorted(detail.items())},
        'mixed_primary_pair': dict(mixed_primary),
        'limits_lines': len(limits), 'limits_by': {str(k): v for k, v in limited.items()},
        'pair_seconds': json.loads(smap.db.execute(
            "SELECT value FROM meta WHERE key='pair_seconds'").fetchone()[0]),
        'wall_time_s': round(time.time() - started, 1), 'memory': bs.memory_mb()}
    (out / 'simplified_summary.json').write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=float), encoding='utf-8')
    smap.close()
    print(json.dumps({k: summary[k] for k in ('states', 'mixed_primary_pair', 'consistency',
                                              'limits_by')}, ensure_ascii=False), flush=True)
    print(f'KÉSZ · {time.time() - started:.0f} s', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
