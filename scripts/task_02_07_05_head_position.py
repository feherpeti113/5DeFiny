#!/usr/bin/env python3
"""TASK-02.7.5 – head-position dependent boundary search.

  .venv-dev/bin/python scripts/task_02_07_05_head_position.py --processes 4

For a few representative head XY points the TASK-02.7.2 generational search
(G0–G3) is run with the head and beam placed at that XY (the beam follows the
head). Reference (read-only): 02.7.2 'all' search, 02.7.4 simplified nodes.
Output: headless_results/task_02_07_05/<fp>/
  head_position.sqlite            study DB (positions, node states, limits)
  positions/<name>/search.sqlite  resumable per-position searches (+ pair_samples)
  head_position_limits.csv, head_position_summary.json,
  comparison_polar.png, gain_map.png, positions_topview.png
"""
import argparse
import csv
import json
import math
import random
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
    from core.machine import head_position_search as hp             # noqa: E402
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
from matplotlib.patches import Patch, Rectangle                     # noqa: E402

FP = 'c69fab729cff2435e904'
REF_SEARCH = ROOT / 'headless_results' / 'task_02_07_02' / FP / 'all'
REF_NODES = ROOT / 'headless_results' / 'task_02_07_04' / FP / 'simplified_nodes.csv'
OUT = ROOT / 'headless_results' / 'task_02_07_05' / FP
POSITIONS = {'C': (210.0, 210.0), 'SW': (30.0, 30.0), 'SE': (390.0, 30.0),
             'NW': (30.0, 390.0), 'NE': (390.0, 390.0), 'N': (210.0, 390.0)}
Z_SPAN = 160.0          # −23 … 137 mm: the last reference collision is at 127 mm
COLLISION = ('HEAD_TO_BED', 'BEAM_TO_BED', 'MIXED', 'OTHER_PAIR')

VIEW = ['FREE', 'NEWLY_FREE', 'HEAD_TO_BED', 'BEAM_TO_BED', 'MIXED_HEAD', 'MIXED_BEAM',
        'OUT_OF_LIMITS', 'UNKNOWN']
COLORS = ['#2e7d32', '#00e5ff', '#e65100', '#1565c0', '#8e24aa', '#283593', '#757575',
          '#000000']
LABELS = {'FREE': 'szabad (a „fej bárhol” modellben is)',
          'NEWLY_FREE': 'ÚJ: szabad ebben a fejpozícióban (korábban kizárt)',
          'HEAD_TO_BED': 'HEAD_TO_BED – a fej az első korlát',
          'BEAM_TO_BED': 'BEAM_TO_BED – a híd az egyetlen korlát',
          'MIXED_HEAD': 'MIXED – mindkettő sért, a fej a szűkebb',
          'MIXED_BEAM': 'MIXED – mindkettő sért, a híd a szűkebb',
          'OUT_OF_LIMITS': 'OUT_OF_LIMITS – aktuátor-/dőléshatár', 'UNKNOWN': 'UNKNOWN'}
CMAP = ListedColormap(COLORS)
BANNER = ('NOT_SAFE · NOT_FULLY_VALIDATED (vázoszlopok: MISSING) · Z-kocsik és teleszkópok: '
          'USER_EXCLUDED_FROM_ACTIVE_COLLISION_MAP (tervezői kizárás, nem bizonyítás)')


def write_csv(path, rows):
    with path.open('w', encoding='utf-8', newline='') as handle:
        w = csv.DictWriter(handle, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def num(v):
    return None if v in ('', None) else float(v)


def load_reference(lat):
    """02.7.4 class + head/beam distance of every lattice node (row order ia, it, iz)."""
    shape = (lat.na, lat.nt, lat.nz)
    cls = np.full(shape, -1, dtype=np.int8)
    dh = np.full(shape, np.nan)
    db = np.full(shape, np.nan)
    primary = np.zeros(shape, dtype=bool)          # True: beam primary
    with REF_NODES.open(encoding='utf-8') as handle:
        for n, row in enumerate(csv.DictReader(handle)):
            ia, rem = divmod(n, lat.nt * lat.nz)
            it, iz = divmod(rem, lat.nz)
            if row['machine_fingerprint'] != FP:
                raise RuntimeError('A 02.7.4 referencia más géphez tartozik.')
            cls[ia, it, iz] = hp.CLASS_CODE[row['state']]
            dh[ia, it, iz] = num(row['head_distance_mm']) if row['head_distance_mm'] else np.nan
            db[ia, it, iz] = num(row['beam_distance_mm']) if row['beam_distance_mm'] else np.nan
            primary[ia, it, iz] = row['critical_pair'] == 'BEAM_TO_BED'
    if n + 1 != cls.size or (cls < 0).any():
        raise RuntimeError('A 02.7.4 referencia hiányos.')
    return cls, dh, db, primary


def load_ref_exact():
    out = {}
    with (REF_SEARCH / 'tilt_map.csv').open(encoding='utf-8') as handle:
        for row in csv.DictReader(handle):
            out[(round(float(row['azimuth_deg']), 3), round(float(row['plate_z_mm']), 3))] = \
                num(row['free_tilt_from_0_deg'])
    return out


def view_code(state, primary_pair, ref_state):
    if state == 'FREE':
        return VIEW.index('NEWLY_FREE' if ref_state in COLLISION else 'FREE')
    if state == 'MIXED':
        return VIEW.index('MIXED_BEAM' if primary_pair == 'BEAM_TO_BED' else 'MIXED_HEAD')
    return VIEW.index(state) if state in VIEW else VIEW.index('UNKNOWN')


def run_position(name, xy, args, ref, ref_cov, store, settings, log):
    ref_cls, ref_dh, ref_db, ref_beam_primary = ref
    lat_ref = ref_cov.lattice
    out_dir = OUT / 'positions' / name
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    search = hp.HeadPositionSearch(mp.CONFIG_V1_2, out_dir, xy, settings, args.processes,
                                   log=lambda m: log(f'  [{name}] {m}'))
    lat = search.lattice
    if (lat.na, lat.nt, lat.da, lat.dt, lat.dz) != (lat_ref.na, lat_ref.nt, lat_ref.da,
                                                    lat_ref.dt, lat_ref.dz) \
            or abs(lat.z0 - lat_ref.z0) > 1e-9:
        raise RuntimeError('A fejpozíciós rács nem illeszkedik a referencia rácsra.')
    status = search.run(args.budget)
    search_seconds = time.time() - t0
    if status != 'complete':
        search.store.close()
        return {'status': status}
    ev = search.evaluator
    touch, tol = ev.touch, ev.tolerance
    nz = lat.nz
    # -- direct pass on every node the reference marked as collision ----------
    t1 = time.time()
    done = {(r[0], r[1], r[2]): r for r in store.db.execute(
        'SELECT ia, it, iz, state, primary_pair, state_detail, d_head, d_beam, d_other '
        'FROM node_states WHERE position=?', (name,))}
    todo = [tuple(int(v) for v in idx) for idx in zip(*np.nonzero(
        np.isin(ref_cls[:, :, :nz], [hp.CLASS_CODE[c] for c in COLLISION])))
        if tuple(int(v) for v in idx) not in done]
    log(f'  [{name}] közvetlen ellenőrzés: {len(todo)} referencia-ütközési rácspont')
    cov = cm.SearchCoverage(out_dir, search.profile)
    search_state = cov.filled
    rows = []
    for ia, it, iz, code, d_head, d_beam, d_other, other in hp.evaluate_direct(search, todo):
        cls, pair, pcode = hp.classify(code, d_head, d_beam, d_other, touch, tol)
        rows.append((name, ia, it, iz, hp.CLASSES[ref_cls[ia, it, iz]], cls, pair,
                     None if cls in ('FREE', 'OUT_OF_LIMITS', 'UNKNOWN')
                     else bs.STATE_NAMES[pcode][1], d_head, d_beam, d_other,
                     bs.state_label(int(search_state[ia, it, iz]))))
    store.db.executemany('INSERT OR IGNORE INTO node_states VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                         rows)
    # direct-pass time accumulates over resumed runs (a resumed run adds ~0)
    key = f'direct_seconds/{name}'
    prev = store.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
    direct_total = (json.loads(prev[0]) if prev else 0.0) + time.time() - t1
    store.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, json.dumps(direct_total)))
    store.db.commit()
    # -- full state grid at this head position ------------------------------
    shape = (lat.na, lat.nt, nz)
    state = np.where(ref_cls[:, :, :nz] == hp.CLASS_CODE['OUT_OF_LIMITS'],
                     hp.CLASS_CODE['OUT_OF_LIMITS'], hp.CLASS_CODE['FREE']).astype(np.int8)
    beam_primary = np.zeros(shape, dtype=bool)
    head_v = np.zeros(shape, dtype=np.int8)
    beam_v = np.zeros(shape, dtype=np.int8)
    search_code_of = {}
    checks = Counter()
    for ia, it, iz, ref_s, cls, pair, detail, d_head, d_beam, d_other, s_state in \
            store.db.execute('SELECT ia, it, iz, reference_state, state, primary_pair, '
                             'state_detail, d_head, d_beam, d_other, search_state FROM '
                             'node_states WHERE position=?', (name,)):
        state[ia, it, iz] = hp.CLASS_CODE[cls]
        beam_primary[ia, it, iz] = pair == 'BEAM_TO_BED'
        head_v[ia, it, iz] = hp.pair_state(d_head, touch, tol)
        beam_v[ia, it, iz] = hp.pair_state(d_beam, touch, tol)
        own = bs.VALID if cls == 'FREE' else (bs.OUT_OF_LIMITS if cls == 'OUT_OF_LIMITS'
                                               else None)
        sc = int(search_state[ia, it, iz])
        key = 'direct' if cov.direct[ia, it, iz] else 'inferred'
        if own is None:
            own = max(head_v[ia, it, iz], beam_v[ia, it, iz])
        checks[f'{key}_checked'] += 1
        if sc != own:
            checks[f'{key}_mismatch'] += 1
    # monotonicity: every search sample vs the 02.7.2 'all' search
    ref_code = ref_cov.filled[:, :, :nz]
    mono_bad = Counter()
    for ia, it, iz, code in search.store.db.execute('SELECT ia, it, iz, code FROM samples'):
        rc = int(ref_code[ia, it, iz])
        if rc in (bs.OUT_OF_LIMITS, bs.VALID):
            if code != rc:
                mono_bad['changed_valid_or_limit'] += 1
        elif code == bs.OUT_OF_LIMITS or code > rc:
            mono_bad['worse_than_reference'] += 1
    checks['monotonic_violations'] = sum(mono_bad.values())
    # -- boundary verification with registry.check ---------------------------
    trans = list(search.store.db.execute(
        'SELECT axis, ia, it, iz, lo, hi, code_lo, code_hi FROM transitions'))
    rnd = random.Random(20261124 + sum(map(ord, name)))
    sample = rnd.sample(trans, min(args.verify_limit, len(trans)))
    v_ok = 0
    t2 = time.time()
    for axis, ia, it, iz, lo, hi, c_lo, c_hi in sample:
        a, t, z = lat.value(ia, it, iz)
        poses = [(a, lo, z), (a, hi, z)] if axis == 'tilt' else [(a, t, lo), (a, t, hi)]
        if all(hp.verify_pose(ev, *p)['ok'] for p in poses):
            v_ok += 1
    verify_seconds = time.time() - t2
    # -- line limits ----------------------------------------------------------
    tilt_rows, _, info = bs.build_maps(search)
    exact = {(round(r['azimuth_deg'], 3), round(r['plate_z_mm'], 3)): r['free_tilt_from_0_deg']
             for r in tilt_rows}
    ref_exact = args.ref_exact
    tilts = [lat.t0 + i * lat.dt for i in range(lat.nt)]
    limit_rows = []
    for ia in range(lat.na):
        a = round((lat.a0 + ia * lat.da) % 360.0, 3)
        for iz in range(nz):
            z = round(lat.z0 + iz * lat.dz, 3)
            names = [hp.CLASSES[c] for c in state[ia, :, iz]]
            ref_names = [hp.CLASSES[c] for c in ref_cls[ia, :, iz]]
            free, limited, h1, b1, act1 = hp.line_limits(names, head_v[ia, :, iz],
                                                         beam_v[ia, :, iz], tilts)
            rfree, rlimited, *_ = hp.line_limits(ref_names, [0] * lat.nt, [0] * lat.nt, tilts)
            if limited == 'MIXED':
                k = names.index('MIXED')
                limited = 'MIXED_BEAM_PRIMARY' if beam_primary[ia, k, iz] else 'MIXED_HEAD_PRIMARY'
            if rlimited == 'MIXED':
                k = ref_names.index('MIXED')
                rlimited = ('MIXED_BEAM_PRIMARY' if ref_beam_primary[ia, k, iz]
                            else 'MIXED_HEAD_PRIMARY')
            fe, rfe = exact.get((a, z)), ref_exact.get((a, z))
            limit_rows.append({
                'position': name, 'azimuth_deg': a, 'plate_z_mm': z,
                'reference_free_tilt_deg': rfree, 'free_tilt_deg': free,
                'gain_deg': None if free is None else free - (rfree or 0.0),
                'reference_free_tilt_exact_deg': rfe, 'free_tilt_exact_deg': fe,
                'gain_exact_deg': None if fe is None else round(fe - (rfe or 0.0), 4),
                'reference_limited_by': rlimited, 'limited_by': limited,
                'head_first_violation_deg': h1, 'beam_first_violation_deg': b1,
                'actuator_limit_first_deg': act1})
    store.db.executemany(
        'INSERT OR REPLACE INTO limits VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        [tuple(r.values()) for r in limit_rows])
    # -- summary --------------------------------------------------------------
    ref_sub = ref_cls[:, :, :nz]
    newly = int(((state == hp.CLASS_CODE['FREE']) &
                 np.isin(ref_sub, [hp.CLASS_CODE[c] for c in COLLISION])).sum())
    counts = Counter(hp.CLASSES[c] for c in state.ravel())
    mixed_beam = int((beam_primary & (state == hp.CLASS_CODE['MIXED'])).sum())
    lines_by = Counter(r['limited_by'] for r in limit_rows)
    gains = [r['gain_exact_deg'] for r in limit_rows
             if r['reference_limited_by'] not in (None, 'OUT_OF_LIMITS')
             and r['gain_exact_deg'] is not None]

    def all_directions(key):
        best = (None, None)
        for iz in range(nz):
            z = round(lat.z0 + iz * lat.dz, 3)
            vals = [r[key] for r in limit_rows if r['plate_z_mm'] == z]
            m = min((v if v is not None else -1.0) for v in vals)
            if best[0] is None or m > best[0]:
                best = (m, z)
        return {'tilt_deg': best[0], 'plate_z_mm': best[1]}

    samples = search.store.db.execute('SELECT COUNT(*) FROM samples').fetchone()[0]
    summary = {
        'head_xy_mm': list(xy), 'beam_y_mm': ev.beam_y(), 'search_config_id': search.config_id,
        'status': status, 'z_range_mm': [lat.z0, lat.z0 + (nz - 1) * lat.dz],
        'node_states': dict(counts), 'newly_free_nodes': newly,
        'mixed_beam_primary_nodes': mixed_beam,
        'lines_limited_by': {str(k): v for k, v in lines_by.items()},
        'beam_first_lines': lines_by.get('BEAM_TO_BED', 0) + lines_by.get('MIXED_BEAM_PRIMARY', 0),
        'gain_exact_deg': {'lines': len(gains), 'mean': float(np.mean(gains)) if gains else None,
                           'median': float(np.median(gains)) if gains else None,
                           'max': max(gains) if gains else None,
                           'zero_gain_lines': sum(1 for g in gains if abs(g) < 1e-9)},
        'all_directions_best': all_directions('free_tilt_exact_deg'),
        'reference_all_directions_best': all_directions('reference_free_tilt_exact_deg'),
        'checks': {**dict(checks), 'monotonic_detail': dict(mono_bad),
                   'verified_boundaries': f'{v_ok}/{len(sample)}'},
        'search_info': info, 'samples': samples, 'transitions': len(trans),
        'timings': {**(search.store.meta('timings') or {}), 'wall_this_run_s': search_seconds,
                    'direct_s': direct_total, 'verify_s': verify_seconds},
    }
    store.db.execute('INSERT OR REPLACE INTO positions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                     (name, xy[0], xy[1], ev.beam_y(), search.config_id, status,
                      summary['timings'].get('total'), summary['timings']['direct_s'], samples,
                      len(trans), int(sum(checks[k] for k in ('direct_checked',
                                                             'inferred_checked'))),
                      json.dumps(summary)))
    store.db.commit()
    cov.close()
    search.store.close()
    grid = np.vectorize(lambda s, p, r: view_code(hp.CLASSES[s], 'BEAM_TO_BED' if p else None,
                                                  hp.CLASSES[r]))(state, beam_primary, ref_sub)
    return {'summary': summary, 'grid': grid, 'limits': limit_rows, 'lattice': lat}


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------

def polar_axes_data(lat):
    az = lat.a0 + np.arange(lat.na) * lat.da
    th = np.radians(np.append(az - lat.da / 2, az[-1] + lat.da / 2))
    r = lat.t0 + np.arange(lat.nt) * lat.dt
    r_edges = np.clip(np.append(r - lat.dt / 2, r[-1] + lat.dt / 2), 0, None)
    return np.meshgrid(th, r_edges, indexing='ij')


def draw_comparison(results, ref_grid, lat, path):
    slices = [-5.0, 21.0, 41.0, 61.0, 81.0]
    cols = [('„fej bárhol” (02.7.4)', ref_grid)] + [
        (f'{n}: fej ({r["summary"]["head_xy_mm"][0]:.0f}, {r["summary"]["head_xy_mm"][1]:.0f})',
         r['grid']) for n, r in results.items()]
    T, R = polar_axes_data(lat)
    fig, axes = plt.subplots(len(slices), len(cols), subplot_kw={'projection': 'polar'},
                             figsize=(3.4 * len(cols), 3.5 * len(slices) + 1.6))
    for i, zv in enumerate(slices):
        k = int(round((zv - lat.z0) / lat.dz))
        for j, (title, grid) in enumerate(cols):
            ax = axes[i, j]
            ax.pcolormesh(T, R, grid[:, :, k], cmap=CMAP, vmin=-0.5, vmax=len(VIEW) - 0.5,
                          shading='flat', edgecolors='none', antialiased=False, rasterized=True)
            ax.set_theta_zero_location('E')
            ax.set_ylim(0, 30)
            ax.set_yticks([10, 20, 30])
            ax.set_yticklabels(['10°', '20°', '30°'], fontsize=6)
            ax.set_xticks(np.radians(range(0, 360, 90)))
            ax.set_xticklabels(['0°', '90°', '180°', '270°'], fontsize=6)
            if i == 0:
                ax.set_title(title, fontsize=9, pad=14)
            if j == 0:
                ax.text(-0.35, 0.5, f'Z = {zv:.0f} mm', transform=ax.transAxes, rotation=90,
                        va='center', fontsize=10)
    fig.legend(handles=[Patch(color=c, label=LABELS[v]) for v, c in zip(VIEW[:7], COLORS)],
               loc='lower center', ncol=4, fontsize=9, frameon=False)
    fig.suptitle('TASK-02.7.5 – mozgástartomány: „fej bárhol” vs. tényleges fejpozíció\n'
                 '(szög = asztal-dőlésirány, sugár = dőlés; ' + BANNER + ')', fontsize=10)
    fig.tight_layout(rect=(0, 0.05, 1, 0.95))
    fig.savefig(path, dpi=110)
    plt.close(fig)


def draw_gain(results, lat, path):
    names = list(results)
    fig, axes = plt.subplots(2, math.ceil(len(names) / 2), figsize=(6.2 * math.ceil(len(names) / 2),
                                                                     10.5), squeeze=False)
    nz = next(iter(results.values()))['lattice'].nz
    extent = (lat.a0 - lat.da / 2, lat.a0 + (lat.na - 0.5) * lat.da,
              lat.z0 - lat.dz / 2, lat.z0 + (nz - 0.5) * lat.dz)
    im = None
    for ax, name in zip(axes.flat, names):
        rows = results[name]['limits']
        gain = np.full((nz, lat.na), np.nan)
        beam_first = np.zeros((nz, lat.na), dtype=bool)
        for r in rows:
            ia = int(round(((r['azimuth_deg'] - lat.a0) % 360.0) / lat.da))
            iz = int(round((r['plate_z_mm'] - lat.z0) / lat.dz))
            if r['reference_limited_by'] not in (None, 'OUT_OF_LIMITS') \
                    and r['gain_exact_deg'] is not None:
                gain[iz, ia] = r['gain_exact_deg']
            beam_first[iz, ia] = r['limited_by'] in ('BEAM_TO_BED', 'MIXED_BEAM_PRIMARY')
        im = ax.imshow(gain, origin='lower', aspect='auto', extent=extent, cmap='viridis',
                       vmin=0, vmax=30, interpolation='nearest')
        zz, aa = np.nonzero(beam_first)
        ax.scatter(lat.a0 + aa * lat.da, lat.z0 + zz * lat.dz, s=7, marker='s',
                   facecolors='none', edgecolors='#ff1744', lw=0.7)
        s = results[name]['summary']
        ax.set_title(f'{name}: fej ({s["head_xy_mm"][0]:.0f}, {s["head_xy_mm"][1]:.0f}), '
                     f'híd Y {s["beam_y_mm"]:.0f}', fontsize=10)
        ax.set_xlabel('dőlésirány (°)')
        ax.set_ylabel('asztalközép Z (mm)')
        ax.set_xticks(range(0, 361, 45))
    for ax in axes.flat[len(names):]:
        ax.axis('off')
    fig.colorbar(im, ax=axes, shrink=0.6, label='a 0°-tól folytonosan szabad dőlés növekedése (°)')
    fig.suptitle('Dőlésnövekedés a „fej bárhol” modellhez képest (csak a korábban fej/híd által '
                 'korlátozott vonalak; piros keret: itt a híd az első korlát)\n' + BANNER,
                 fontsize=10)
    fig.savefig(path, dpi=110, bbox_inches='tight')
    plt.close(fig)


def draw_topview(results, path):
    fig, ax = plt.subplots(figsize=(8.5, 9))
    ax.add_patch(Rectangle((10, 10), 400, 400, fill=False, lw=1.5, ec='#424242',
                           label='asztallap (vízszintes)'))
    ax.add_patch(Rectangle((0, 0), 420, 420, fill=False, lw=1, ls='--', ec='#9e9e9e',
                           label='a fej mozgástartománya'))
    for name, r in results.items():
        s = r['summary']
        x, y = s['head_xy_mm']
        ax.add_patch(Rectangle((0, s['beam_y_mm'] - 10), 420, 20, color='#1565c0', alpha=0.12))
        ax.add_patch(Rectangle((x - 15, y - 25), 30, 50, color='#e65100', alpha=0.7))
        g = s['gain_exact_deg']['median']
        ax.annotate(f'{name}\nmedián +{g:.1f}°\nhíd első: {s["beam_first_lines"]} vonal',
                    (x, y), textcoords='offset points', xytext=(0, 30), ha='center', fontsize=8)
    ax.plot([], [], color='#1565c0', alpha=0.4, lw=8, label='híd (Y = fej Y + 10)')
    ax.plot([], [], color='#e65100', lw=8, label='fejburok 30×50 mm')
    ax.set_xlim(-30, 450)
    ax.set_ylim(-30, 520)
    ax.set_aspect('equal')
    ax.set_xlabel('X (mm) – Z1→Z2')
    ax.set_ylabel('Y (mm) – Z1→Z3')
    ax.legend(loc='center', bbox_to_anchor=(0.5, 0.3), fontsize=8)
    ax.set_title('TASK-02.7.5 – vizsgált fejpozíciók (felülnézet)\n'
                 + BANNER.replace(' · Z-kocsik', '\nZ-kocsik'), fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('--processes', type=int, default=1)
    ap.add_argument('--positions', nargs='*', default=list(POSITIONS),
                    help='név (C, SW, …) vagy NÉV=x,y')
    ap.add_argument('--budget', type=int, default=None)
    ap.add_argument('--verify-limit', type=int, default=60)
    args = ap.parse_args(argv)
    started = time.time()
    log = lambda m: print(m, flush=True)                                  # noqa: E731
    profile = bs._load_profile(mp.CONFIG_V1_2)
    ref_cov = cm.SearchCoverage(REF_SEARCH, profile)
    lat_ref = ref_cov.lattice
    settings = bs.SearchSettings(**{**dict(ref_cov.settings),
                                    'scope': tuple(ref_cov.settings['scope']),
                                    'azimuth_range': tuple(ref_cov.settings['azimuth_range']),
                                    'z_range': (lat_ref.z0, lat_ref.z0 + Z_SPAN)})
    log('Referencia betöltése (02.7.4 rácspontok) …')
    ref = load_reference(lat_ref)
    args.ref_exact = load_ref_exact()
    identity = {**bs.identity(profile), 'reference_search_config_id': ref_cov.search_config_id,
                'engine_sha256': bs.engine_sha256(), 'module_sha256': hp.module_sha256(),
                'settings': {k: v for k, v in settings.to_json().items()
                             if k not in bs.RUNTIME_ONLY_SETTINGS}}
    OUT.mkdir(parents=True, exist_ok=True)
    store = hp.ResultStore(OUT / 'head_position.sqlite', identity)
    positions = {}
    for item in args.positions:
        if '=' in item:
            n, xy = item.split('=')
            positions[n] = tuple(float(v) for v in xy.split(','))
        else:
            positions[item] = POSITIONS[item]
    results = {}
    for name, xy in positions.items():
        log(f'Fejpozíció {name} = {xy}')
        r = run_position(name, xy, args, ref, ref_cov, store, settings, log)
        if 'summary' not in r:
            log(f'  [{name}] megszakítva ({r["status"]}); újraindítással folytatható.')
            store.close()
            return 2
        s = r['summary']
        log(f'  [{name}] kész: új szabad {s["newly_free_nodes"]}, híd első {s["beam_first_lines"]} '
            f'vonal, medián +{s["gain_exact_deg"]["median"]}°, ellenőrzés {s["checks"]}')
        results[name] = r
    nz = next(iter(results.values()))['lattice'].nz
    ref_grid = np.vectorize(lambda c, p: view_code(hp.CLASSES[c], 'BEAM_TO_BED' if p else None,
                                                   'FREE'))(ref[0][:, :, :nz], ref[3][:, :, :nz])
    draw_comparison(results, ref_grid, lat_ref, OUT / 'comparison_polar.png')
    draw_gain(results, lat_ref, OUT / 'gain_map.png')
    draw_topview(results, OUT / 'positions_topview.png')
    rows = [dict(r, machine_fingerprint=FP) for res in results.values() for r in res['limits']]
    write_csv(OUT / 'head_position_limits.csv', rows)
    summary = {
        'study': 'TASK-02.7.5', 'identity': identity, 'notes': list(sm.NOTES),
        'qualification': bs.QUALIFICATION,
        'user_excluded': {'label': sm.USER_EXCLUSION_LABEL, 'components': list(sm.USER_EXCLUDED)},
        'not_fully_validated': [u for u in bs.PoseEvaluator(profile).unchecked
                                if u['component'] not in sm.USER_EXCLUDED],
        'beam_follows_head': 'head_y = beam_y − 10 (aktív profil kinematikája)',
        'positions': {n: r['summary'] for n, r in results.items()},
        'wall_time_this_run_s': round(time.time() - started, 1), 'memory_this_run': bs.memory_mb(),
    }
    (OUT / 'head_position_summary.json').write_text(json.dumps(summary, indent=1,
                                                               ensure_ascii=False),
                                                    encoding='utf-8')
    store.set_meta('summary', summary)
    store.close()
    ref_cov.close()
    log(f'Kész: {OUT} ({summary["wall_time_this_run_s"]} s)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
