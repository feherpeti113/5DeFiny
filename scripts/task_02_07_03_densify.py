#!/usr/bin/env python3
"""TASK-02.7.3 follow-up – run the proposed densification and evaluate it.

1. Boundary-adjacent uniform cells of the 02.7.2 'all' search: every G2 node
   evaluated, compared with the inferred state, hidden changes bisected.
2. 1° azimuth runs (made with task_02_07_02_boundary_search.py, names
   dens_az_*): compared with the 5° 'all' map at the shared directions and
   checked against linear interpolation between 5° neighbours.

  .venv-dev/bin/python scripts/task_02_07_03_densify.py --processes 4
"""
import argparse
import csv
import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
_SAVED = list(sys.path)
sys.path.insert(0, str(SOURCE))
try:
    import core                                                     # noqa: E402
    from core.machine import boundary_search as bs                  # noqa: E402
    from core.machine import densify as dn                          # noqa: E402
    from core.machine import machine_profiles as mp                 # noqa: E402
finally:
    sys.path[:] = _SAVED
if SOURCE not in Path(core.__file__).resolve().parents:
    raise ImportError(f'A core csomag nem az aktív forrásból jött: {core.__file__}')


def read_map(path):
    out = {}
    with Path(path).open(encoding='utf-8') as handle:
        for row in csv.DictReader(handle):
            key = (round(float(row['azimuth_deg']), 3), round(float(row['plate_z_mm']), 3))
            value = row['free_tilt_from_0_deg']
            out[key] = {'free': None if value in ('', None) else float(value),
                        'exact': row['exact'] == 'True', 'limit': row['limit_cause']}
    return out


def compare_azimuth(base_map, fine_map, tol):
    """Shared 5° directions must agree; 1° directions vs linear interpolation."""
    shared, mismatch, interp = 0, [], []
    zs = sorted({z for _, z in fine_map})
    azs = sorted({a for a, _ in fine_map})
    for (a, z), row in fine_map.items():
        if abs(a / 5.0 - round(a / 5.0)) < 1e-9 and (a, z) in base_map:
            shared += 1
            b = base_map[(a, z)]['free']
            f = row['free']
            if (b is None) != (f is None) or (b is not None and abs(b - f) > tol):
                mismatch.append({'azimuth_deg': a, 'plate_z_mm': z, 'base': b, 'fine': f})
    for z in zs:
        for a in azs:
            lo, hi = 5.0 * math.floor(a / 5.0), 5.0 * math.ceil(a / 5.0)
            if lo == hi or (lo, z) not in fine_map or (hi, z) not in fine_map:
                continue
            f, flo, fhi = fine_map[(a, z)]['free'], fine_map[(lo, z)]['free'], \
                fine_map[(hi, z)]['free']
            if None in (f, flo, fhi):
                continue
            guess = flo + (fhi - flo) * (a - lo) / (hi - lo)
            interp.append((abs(f - guess), a, z, f, guess, min(flo, fhi)))
    interp.sort(reverse=True)
    below = [x for x in interp if x[3] < x[5] - tol]     # dips below both 5° neighbours
    return {'shared_cells': shared, 'shared_mismatches': len(mismatch),
            'mismatch_examples': mismatch[:10], 'intermediate_cells': len(interp),
            'interp_error_max_deg': interp[0][0] if interp else 0.0,
            'interp_error_over_0_5deg': sum(1 for x in interp if x[0] > 0.5),
            'interp_error_over_1deg': sum(1 for x in interp if x[0] > 1.0),
            'dips_below_both_neighbours': len(below),
            'dip_max_deg': max((x[5] - x[3] for x in below), default=0.0),
            'worst': [{'azimuth_deg': a, 'plate_z_mm': z, 'fine_free_tilt': f,
                       'interpolated': g, 'error': e} for e, a, z, f, g, _ in interp[:10]]}


def main(argv=None):
    parser = argparse.ArgumentParser(description='TASK-02.7.3 sűrítés')
    parser.add_argument('--processes', type=int, default=1)
    parser.add_argument('--budget', type=int, default=None)
    parser.add_argument('--source', default='all')
    parser.add_argument('--searches', type=Path,
                        default=ROOT / 'headless_results' / 'task_02_07_02')
    parser.add_argument('--out', type=Path, default=ROOT / 'headless_results' / 'task_02_07_03')
    args = parser.parse_args(argv)
    started = time.time()
    profile = mp.load_active_profile(mp.CONFIG_V1_2)
    fp = bs.identity(profile)['machine_fingerprint']
    out = args.out / fp / 'densify'
    job = dn.CellDensification(args.searches / fp / args.source, out, mp.CONFIG_V1_2,
                               processes=args.processes)
    status = job.run(budget=args.budget)
    summary = {'status': status, 'cells': job.summary(), 'memory': bs.memory_mb()}
    job.close()
    base_map = read_map(args.searches / fp / args.source / 'tilt_map.csv')
    azimuth = {}
    for run in sorted((args.searches / fp).glob('dens_az_*')):
        tilt_map = run / 'tilt_map.csv'
        if not tilt_map.is_file():
            azimuth[run.name] = {'status': 'missing'}
            continue
        run_summary = json.loads((run / 'summary.json').read_text(encoding='utf-8'))
        azimuth[run.name] = {
            'search_config_id': run_summary['search_config_id'],
            'boundary_points': run_summary['boundary_points'],
            'verification': run_summary['verification'],
            'generations': run_summary['generations'],
            'timings_s': run_summary['timings_s'],
            'comparison': compare_azimuth(base_map, read_map(tilt_map), tol=0.1)}
    summary['azimuth'] = azimuth
    summary['wall_time_s'] = round(time.time() - started, 1)
    (out / 'densify_summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False,
                                                         default=float), encoding='utf-8')
    cells = summary['cells']
    print(f'KÉSZ ({status}) · cellák {cells["cells"]} · minták {cells["evaluated"]} · '
          f'eltérés {cells["disagree"]} · felezett {cells["bisected_transitions"]}', flush=True)
    for name, item in azimuth.items():
        c = item.get('comparison', {})
        print(f'{name}: közös {c.get("shared_cells")} eltérés {c.get("shared_mismatches")} · '
              f'interp. max {c.get("interp_error_max_deg")}', flush=True)
    return 0 if status == 'complete' else 2


if __name__ == '__main__':
    sys.exit(main())
