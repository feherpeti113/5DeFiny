#!/usr/bin/env python3
"""TASK-02.7.3 – inspection coverage maps of a TASK-02.7.2 search (read-only).

  .venv-dev/bin/python scripts/task_02_07_03_coverage_maps.py
  .venv-dev/bin/python scripts/task_02_07_03_coverage_maps.py --search all --beam-search beam_swept

Outputs: headless_results/task_02_07_03/<machine fingerprint>/<search>/
  coverage_nodes.csv.gz   every lattice node: inspection, class, generation, pose,
                          critical part, min distance, uncertainty, fingerprints
  coverage_boundaries.csv G3 boundary points (BOUNDARY_CONFIRMED, full_check flag)
  coverage_cells.csv      G0 cells: uniform / mixed
  coverage_summary.json   counts, uncertain zones, densification candidates
  polar_tilt_by_z.png, polar_z_by_tilt.png, topview.png, sideview.png
"""
import argparse
import csv
import json
import math
import os
import sys
import time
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
finally:
    sys.path[:] = _SAVED
if SOURCE not in Path(core.__file__).resolve().parents:
    raise ImportError(f'A core csomag nem az aktív forrásból jött: {core.__file__}')

import matplotlib                                                   # noqa: E402
matplotlib.use('Agg')
import matplotlib.pyplot as plt                                     # noqa: E402
from matplotlib.colors import ListedColormap                        # noqa: E402
from matplotlib.patches import Patch, Rectangle, Polygon           # noqa: E402
from matplotlib.lines import Line2D                                # noqa: E402

GRID_CLASSES = ['DIRECT_VALID', 'INFERRED_VALID', 'CLEARANCE_LIMIT', 'CONTACT_COLLISION',
                'OUT_OF_LIMITS', 'UNKNOWN_GEOMETRY', 'NOT_EXAMINED']
CMAP = ListedColormap([cm.COLORS[c] for c in GRID_CLASSES])
LABELS_HU = {'DIRECT_VALID': 'DIRECT_VALID – közvetlenül vizsgált, szabad',
             'INFERRED_VALID': 'INFERRED_VALID – következtetett, szabad',
             'CLEARANCE_LIMIT': 'CLEARANCE_LIMIT – 5 mm-es hézagsértés',
             'CONTACT_COLLISION': 'CONTACT_COLLISION – tényleges érintkezés',
             'OUT_OF_LIMITS': 'OUT_OF_LIMITS – aktuátor-/dőléshatár',
             'UNKNOWN_GEOMETRY': 'UNKNOWN_GEOMETRY – nem dönthető el',
             'NOT_EXAMINED': 'NOT_EXAMINED – nem vizsgált'}


def legend_handles(with_boundary=True):
    handles = [Patch(color=cm.COLORS[c], label=LABELS_HU[c]) for c in GRID_CLASSES[:-1]]
    handles.append(Patch(facecolor='none', edgecolor='k', hatch='///',
                         label='halvány = következtetett (nem kiértékelt) nem szabad cella;\n'
                               'sötét pontsor benne = G0 közvetlen minták'))
    if with_boundary:
        handles.append(Line2D([], [], marker='.', ls='', color='k',
                              label='BOUNDARY_CONFIRMED – G3 felezett határ'))
        handles.append(Line2D([], [], marker='*', ls='', color='#00bcd4', markersize=9,
                              label='teljes ütközésvizsgálattal ellenőrzött határ'))
    return handles


def class_index(cov):
    grid = cov.class_grid()
    idx = np.zeros(grid.shape, dtype=float)
    for i, name in enumerate(GRID_CLASSES):
        idx[grid == name] = i
    return idx


def draw_polar(cov, idx, boundaries, path, mode):
    lat = cov.lattice
    az = lat.a0 + np.arange(lat.na) * lat.da
    th_edges = np.radians(np.append(az - lat.da / 2.0, az[-1] + lat.da / 2.0))
    if mode == 'tilt_by_z':
        slices = [-5.0, 11.0, 41.0, 81.0, 121.0, 161.0, 201.0, 241.0]
        title = 'Poláris lefedettség: szög = dőlésirány, sugár = dőlés [°], szelet = asztalközép Z'
    else:
        slices = [0.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0]
        title = 'Poláris lefedettség: szög = dőlésirány, sugár = asztalközép Z [mm], szelet = dőlés'
    fig, axes = plt.subplots(2, 4, subplot_kw={'projection': 'polar'}, figsize=(20, 11))
    for ax, value in zip(axes.flat, slices):
        if mode == 'tilt_by_z':
            k = int(round((value - lat.z0) / lat.dz))
            data = idx[:, :, k]                                   # (na, nt)
            direct = cov.direct[:, :, k]
            r = lat.t0 + np.arange(lat.nt) * lat.dt
            r_edges = np.clip(np.append(r - lat.dt / 2.0, r[-1] + lat.dt / 2.0), 0, None)
            label = f'Z = {lat.z0 + k * lat.dz:.0f} mm'
            pts = [b for b in boundaries if b['axis'] == 'tilt'
                   and abs(b['plate_z_mm'] - (lat.z0 + k * lat.dz)) < 1e-6]
            pr = [b['tilt_deg'] for b in pts]
        else:
            k = int(round((value - lat.t0) / lat.dt))
            data = idx[:, k, :]                                   # (na, nz)
            direct = cov.direct[:, k, :]
            z = lat.z0 + np.arange(lat.nz) * lat.dz
            r_edges = np.append(z - lat.dz / 2.0, z[-1] + lat.dz / 2.0) - (lat.z0 - lat.dz / 2.0)
            label = f'dőlés = {lat.t0 + k * lat.dt:g}°'
            pts = [b for b in boundaries if b['axis'] == 'z'
                   and abs(b['tilt_deg'] - (lat.t0 + k * lat.dt)) < 1e-6]
            pr = [b['plate_z_mm'] - (lat.z0 - lat.dz / 2.0) for b in pts]
        T, R = np.meshgrid(th_edges, r_edges, indexing='ij')
        shown = np.ma.masked_where(~direct & (data >= 2), data)
        faded = np.ma.masked_where(direct | (data < 2), data)
        ax.pcolormesh(T, R, faded, cmap=CMAP, vmin=-0.5, vmax=len(GRID_CLASSES) - 0.5,
                      alpha=0.45, shading='flat', edgecolors='none',
                      antialiased=False, rasterized=True)
        ax.pcolormesh(T, R, shown, cmap=CMAP, vmin=-0.5, vmax=len(GRID_CLASSES) - 0.5,
                      shading='flat', edgecolors='none', antialiased=False, rasterized=True)
        if pts:
            th = np.radians([b['azimuth_deg'] for b in pts])
            ax.scatter(th, pr, s=1.2, c='k', lw=0)
            chk = [i for i, b in enumerate(pts) if b['full_check']]
            if chk:
                ax.scatter(th[chk], np.array(pr)[chk], s=40, marker='*', c='#00bcd4',
                           edgecolors='k', linewidths=0.3, zorder=5)
        ax.set_title(label, fontsize=11)
        ax.set_theta_zero_location('E')
        ax.set_theta_direction(1)
        if mode == 'z_by_tilt':
            ticks = [0, 50, 100, 150, 200, 250, 300]
            ax.set_yticks([t - (lat.z0 - lat.dz / 2.0) for t in ticks])
            ax.set_yticklabels([f'{t}' for t in ticks], fontsize=7)
        ax.tick_params(labelsize=7)
    for ax in list(axes.flat)[len(slices):]:
        ax.axis('off')
    fig.legend(handles=legend_handles(), loc='lower center', ncol=3, fontsize=9, frameon=False)
    fig.suptitle(f'{title}\n0° = +X, 90° = +Y (az asztal lejtésének iránya) · '
                 f'gép {cov.identity["machine_fingerprint"]} · {cov.search_config_id}',
                 fontsize=12)
    fig.tight_layout(rect=(0, 0.07, 1, 0.93))
    fig.savefig(path, dpi=110)
    plt.close(fig)


def draw_topview(cov, scene, boundaries, ev, path):
    fig, ax = plt.subplots(figsize=(12, 12))
    frame = scene['partners'].get('machine_frame', {}).get('boxes', [])
    for lo, hi in frame:
        ax.add_patch(Rectangle((lo[0], lo[1]), hi[0] - lo[0], hi[1] - lo[1], fc='#eeeeee',
                               ec='#9e9e9e', lw=0.6))
    styles = {'heater_block': ('#ef6c00', 'fej söpört tartománya (fűtőblokk / fejburok)'),
              'corexy_beam': ('#1565c0', 'híd söpört tartománya')}
    for cid, (color, label) in styles.items():
        boxes = scene['partners'].get(cid, {}).get('boxes', [])
        for lo, hi in boxes:
            ax.add_patch(Rectangle((lo[0], lo[1]), hi[0] - lo[0], hi[1] - lo[1], fill=False,
                                   ec=color, lw=2.0, ls='--', label=label))
    poses = [((0.0, 0.0, 20.0), '#2e7d32', 'asztal vízszintes (Z = 20)')]
    lat = cov.lattice
    z41 = lat.z0 + round((41.0 - lat.z0) / lat.dz) * lat.dz
    for azimuth, color in ((0.0, '#f9a825'), (210.0, '#e65100')):
        first = first_transitions(boundaries, azimuth, z41)
        if 'clearance' in first:
            poses.append(((azimuth, first['clearance_inner'], z41), color,
                          f'első hézagsértés: {azimuth:g}° irány, Z {z41:.0f}, '
                          f'{first["clearance_inner"]:.2f}° (szabad oldal)'))
    for (a, t, z), color, label in poses:
        outline = cm.plate_outline(ev, a, t, z)
        if outline is not None:
            ax.add_patch(Polygon(outline[:, :2], closed=True, fill=False, ec=color, lw=2,
                                 label=label))
    pts = [(b['critical_contour_world_mm'], b['to_state']) for b in boundaries
           if b['critical_contour_world_mm']]
    for state, color, label in (('COLLISION:CLEARANCE', '#f9a825',
                                 'kritikus kontúrpont – első hézagsértés'),
                                ('COLLISION:INTERSECTION', '#c62828',
                                 'ütköző pont – első érintkezés')):
        xy = np.array([p[0][:2] for p in pts if p[1] == state])
        if len(xy):
            ax.scatter(xy[:, 0], xy[:, 1], s=3, c=color, alpha=0.35, lw=0, label=label)
    joints = np.array(scene['joints_xy'])
    for i, (x, y) in enumerate(joints, 1):
        ax.add_patch(Rectangle((x - 12, y - 12), 24, 24, fill=False, ec='#6a1b9a', lw=1.5,
                               ls=':'))
        ax.annotate(f'Z{i} gömbcsukló (XY ismert)\nZ-kocsi: geometria MISSING',
                    (x, y), xytext=(x + 15, y - 30 if y > 200 else y + 18), fontsize=8,
                    color='#6a1b9a')
    centre = np.array(scene['bed_center_xy'])
    for x, y in joints:                    # profile: telescopes point to the bed centre
        ax.plot([x, centre[0]], [y, centre[1]], color='#6a1b9a', ls='--', lw=1)
    ax.plot([], [], color='#6a1b9a', ls='--',
            label='teleszkóp tengelye (csukló → asztalközép, a profilból); geometria MISSING')
    ax.text(-75, 485, 'Vázoszlopok (frame_posts): geometria és pontos hely nem ismert – '
            'nincs berajzolva', fontsize=9, color='#6a1b9a')
    ax.text(-75, 470, 'Szürke: a 12 vázprofil (APPROXIMATE). Fúvóka–asztal: tervezett érintkezés.',
            fontsize=9, color='#424242')
    handles, labels = ax.get_legend_handles_labels()
    uniq = dict(zip(labels, handles))
    ax.legend(uniq.values(), uniq.keys(), loc='lower left', fontsize=8, markerscale=5)
    ax.set_xlim(-95, 515)
    ax.set_ylim(-95, 515)
    ax.set_aspect('equal')
    ax.set_xlabel('világ X [mm]')
    ax.set_ylabel('világ Y [mm]')
    ax.grid(alpha=0.3)
    ax.set_title(f'Felülnézet: asztalkontúr, söpört tartományok, kritikus pontok\n'
                 f'gép {cov.identity["machine_fingerprint"]} · {cov.search_config_id}')
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def first_transitions(boundaries, azimuth, plate_z):
    line = sorted((b for b in boundaries if b['axis'] == 'tilt'
                   and abs(b['azimuth_deg'] - azimuth) < 1e-6
                   and abs(b['plate_z_mm'] - plate_z) < 1e-6), key=lambda b: b['tilt_deg'])
    out = {}
    for b in line:
        for key, ok in (('clearance', b['to_state'] == 'COLLISION:CLEARANCE'),
                        ('contact', b['to_state'] == 'COLLISION:INTERSECTION'),
                        ('limit', b['to_state'] == 'OUT_OF_LIMITS'
                         and b['from_state'] == 'VALID')):
            if ok and key not in out:
                out[key] = b['tilt_deg']
                out[key + '_inner'] = b['inner_tilt_deg']
                out[key + '_outer'] = b['interval'][1] if b['interval'][0] == \
                    b['inner_tilt_deg'] else b['interval'][0]
    return out


def draw_sideview(cov, idx, scene, boundaries, beam_boundaries, ev, path):
    lat = cov.lattice
    head = scene['partners']['heater_block']['boxes'][0]
    beam = scene['partners']['corexy_beam']['boxes'][0]
    head_bottom = max(head[0][2], head[1][2])
    beam_bottom, beam_top = max(beam[0][2], beam[1][2]), min(beam[0][2], beam[1][2])
    fig, axes = plt.subplots(2, 2, figsize=(18, 13))
    for col, azimuth in enumerate((0.0, 210.0)):
        ax = axes[0, col]
        ax.axhline(0.0, color='k', lw=1.2, label='fúvókacsúcs Z = 0')
        ax.axhspan(*scene['nozzle_z_range'], color='k', alpha=0.08)
        ax.axhline(head_bottom, color='#ef6c00', lw=1.2, label=f'fej alja Z = {head_bottom:g}')
        ax.axhline(head_bottom + 5.0, color='#ef6c00', lw=0.8, ls=':',
                   label=f'5 mm-es hézag a fej alatt (Z = {head_bottom + 5:g})')
        ax.axhspan(beam_top, beam_bottom, color='#1565c0', alpha=0.15,
                   label=f'híd {beam_top:g}…{beam_bottom:g} (alsó sík NEM mért)')
        ax.axhline(beam_bottom + 5.0, color='#1565c0', lw=0.8, ls=':',
                   label=f'5 mm-es hézag a híd alatt (Z = {beam_bottom + 5:g})')
        curves = [(azimuth, 0.0, -5.0, '#2e7d32', 'legmagasabb szabad vízszintes (Z −5)')]
        z_ref = 41.0
        first = first_transitions(boundaries, azimuth, lat.z0 + round((z_ref - lat.z0) / lat.dz)
                                  * lat.dz)
        if 'clearance' in first:
            curves.append((azimuth, first['clearance_outer'], z_ref, '#f9a825',
                           f'első hézagsértés (Z {z_ref:g}, {first["clearance"]:.2f}°)'))
        if 'contact' in first:
            curves.append((azimuth, first['contact_outer'], z_ref, '#c62828',
                           f'első érintkezés (Z {z_ref:g}, {first["contact"]:.2f}°)'))
        z_lim = 201.0
        lim = first_transitions(boundaries, azimuth, lat.z0 + round((z_lim - lat.z0) / lat.dz)
                                * lat.dz)
        if 'limit' in lim:
            curves.append((azimuth, lim['limit_inner'], z_lim, '#616161',
                           f'utolsó elérhető dőlés az aktuátorhatár előtt (Z {z_lim:g}, '
                           f'{lim["limit_inner"]:.2f}°)'))
        if beam_boundaries and col == 1:
            hits = [b for b in beam_boundaries if b['axis'] == 'tilt'
                    and abs(b['azimuth_deg'] - 210.0) < 1e-6
                    and b['from_state'] == 'VALID' and b['to_state'] == 'COLLISION:CLEARANCE']
            if hits:
                low = min(hits, key=lambda b: (b['tilt_deg'], b['plate_z_mm']))
                outer = low['interval'][1] if low['interval'][0] == low['inner_tilt_deg'] \
                    else low['interval'][0]
                curves.append((210.0, outer, low['plate_z_mm'], '#1565c0',
                               f'híd–asztal első hézagsértés (csak híd; Z {low["plate_z_mm"]:.0f}, '
                               f'{low["tilt_deg"]:.2f}°)'))
        for a, t, z, color, label in curves:
            section = cm.plate_section(ev, a, t, z)
            if section is not None:
                ax.plot(section[0], section[1], color=color, lw=2, label=label)
        ax.set_ylim(270, -90)
        ax.set_xlim(-320, 320)
        ax.set_xlabel(f'vízszintes távolság az asztalközéptől a {azimuth:g}°-os lejtésirányban [mm]')
        ax.set_ylabel('világ Z [mm] (+Z lefelé, fent a magasabb)')
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8, loc='lower left')
        ax.set_title(f'Metszet a {azimuth:g}°-os dőlésirányban: asztal felső síkja')
        ax = axes[1, col]
        ia = int(round(((azimuth - lat.a0) % 360.0) / lat.da))
        data = idx[ia]                                             # (nt, nz)
        direct = cov.direct[ia]
        t = lat.t0 + np.arange(lat.nt) * lat.dt
        z = lat.z0 + np.arange(lat.nz) * lat.dz
        te = np.append(t - lat.dt / 2, t[-1] + lat.dt / 2)
        ze = np.append(z - lat.dz / 2, z[-1] + lat.dz / 2)
        shown = np.ma.masked_where(~direct & (data >= 2), data)
        faded = np.ma.masked_where(direct | (data < 2), data)
        ax.pcolormesh(te, ze, faded.T, cmap=CMAP, vmin=-0.5, vmax=len(GRID_CLASSES) - 0.5,
                      alpha=0.45, edgecolors='none', antialiased=False, rasterized=True)
        ax.pcolormesh(te, ze, shown.T, cmap=CMAP, vmin=-0.5, vmax=len(GRID_CLASSES) - 0.5,
                      edgecolors='none', antialiased=False, rasterized=True)
        pts = [b for b in boundaries if abs(b['azimuth_deg'] - azimuth) < 1e-6]
        ax.scatter([b['tilt_deg'] for b in pts], [b['plate_z_mm'] for b in pts], s=2, c='k', lw=0)
        chk = [b for b in pts if b['full_check']]
        ax.scatter([b['tilt_deg'] for b in chk], [b['plate_z_mm'] for b in chk], s=60, marker='*',
                   c='#00bcd4', edgecolors='k', linewidths=0.3, zorder=5)
        ax.set_ylim(z[-1] + lat.dz, z[0] - lat.dz)
        ax.set_xlabel('dőlés [°]')
        ax.set_ylabel('asztalközép világ-Z [mm]')
        ax.set_title(f'Állapottérkép a {azimuth:g}°-os dőlésirányban (dőlés × Z)')
        if col == 1:
            ax.legend(handles=legend_handles(), fontsize=7, loc='lower right')
    fig.suptitle(f'Oldalnézet / metszet · gép {cov.identity["machine_fingerprint"]} · '
                 f'{cov.search_config_id}', fontsize=12)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description='TASK-02.7.3 lefedettségi térképek')
    parser.add_argument('--profile', default=None)
    parser.add_argument('--search', default='all')
    parser.add_argument('--beam-search', default='beam_swept')
    parser.add_argument('--searches', type=Path,
                        default=ROOT / 'headless_results' / 'task_02_07_02')
    parser.add_argument('--out', type=Path, default=ROOT / 'headless_results' / 'task_02_07_03')
    args = parser.parse_args(argv)
    started = time.time()
    profile_name = mp.resolve_profile_name(args.profile or os.environ.get(mp.PROFILE_ENV)
                                           or mp.CONFIG_V1_2)
    profile = mp.load_active_profile(profile_name)
    ident = bs.identity(profile)
    base = args.searches / ident['machine_fingerprint']
    cov = cm.SearchCoverage(base / args.search, profile)
    beam_boundaries = None
    if args.beam_search and (base / args.beam_search / 'search.sqlite').is_file():
        beam = cm.SearchCoverage(base / args.beam_search, profile)
        beam_boundaries = beam.boundaries()
        beam.close()
    out = args.out / ident['machine_fingerprint'] / args.search
    out.mkdir(parents=True, exist_ok=True)
    print(f'TASK-02.7.3 · {cov.search_config_id} · {out}', flush=True)

    counts = cov.counts()
    boundaries = cov.boundaries()
    risky_cells, risky_nodes = cov.boundary_adjacent_inferred()
    jumps = cov.azimuth_jumps(1.0)
    cov.write_nodes(out / 'coverage_nodes.csv.gz')
    with (out / 'coverage_boundaries.csv').open('w', encoding='utf-8', newline='') as handle:
        keys = list(boundaries[0]) + ['class', 'machine_fingerprint', 'search_config_id']
        writer = csv.DictWriter(handle, fieldnames=keys)
        writer.writeheader()
        for b in boundaries:
            writer.writerow({**{k: json.dumps(v) if isinstance(v, (list, dict)) else v
                                for k, v in b.items()},
                             'class': 'BOUNDARY_CONFIRMED',
                             'machine_fingerprint': ident['machine_fingerprint'],
                             'search_config_id': cov.search_config_id})
    lat = cov.lattice
    with (out / 'coverage_cells.csv').open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['azimuth_deg', 'tilt_deg', 'plate_z_mm', 'cell', 'class', 'refined_g2'])
        for ia, it, iz, code in cov.uniform_cells:
            a, t, z = lat.value(ia, it, iz)
            writer.writerow([a, t, z, 'uniform', cm.node_class(code, False), False])
        for ia, it, iz in cov.mixed_cells:
            a, t, z = lat.value(ia, it, iz)
            writer.writerow([a, t, z, 'mixed', 'MIXED', True])
    idx = class_index(cov)
    ev = bs.PoseEvaluator(profile, bs.SearchSettings())
    scene = cm.scene_geometry(profile)
    draw_polar(cov, idx, boundaries, out / 'polar_tilt_by_z.png', 'tilt_by_z')
    draw_polar(cov, idx, boundaries, out / 'polar_z_by_tilt.png', 'z_by_tilt')
    draw_topview(cov, scene, boundaries, ev, out / 'topview.png')
    draw_sideview(cov, idx, scene, boundaries, beam_boundaries, ev, out / 'sideview.png')
    uniform_by_class = {}
    for *_, code in cov.uniform_cells:
        name = cm.node_class(code, False)
        uniform_by_class[name] = uniform_by_class.get(name, 0) + 1
    summary = {
        'study': 'TASK-02.7.3', 'source_search': str(base / args.search),
        'identity': ident, 'search_config_id': cov.search_config_id,
        'qualification': bs.QUALIFICATION, 'counts': counts,
        'uniform_cells_by_class': uniform_by_class,
        'boundaries': {'total': len(boundaries),
                       'full_check': sum(b['full_check'] for b in boundaries)},
        'boundary_adjacent_inferred': {'cells': risky_cells, 'nodes': risky_nodes},
        'azimuth_jumps_over_1deg': {'lines': len(jumps),
                                    'max_jump_deg': max((j[2] for j in jumps), default=0.0),
                                    'examples': jumps[:20]},
        'unchecked_components': scene['unchecked'], 'joint_or_planned_contacts': scene['allowed'],
        'scene': scene, 'wall_time_s': round(time.time() - started, 1),
        'memory': bs.memory_mb(),
    }
    (out / 'coverage_summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False,
                                                          default=float), encoding='utf-8')
    cov.close()
    print(json.dumps({k: summary[k] for k in ('counts', 'boundaries',
                                              'boundary_adjacent_inferred')}, ensure_ascii=False),
          flush=True)
    print(f'KÉSZ · {time.time() - started:.0f} s', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
