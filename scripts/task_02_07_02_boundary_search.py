#!/usr/bin/env python3
"""TASK-02.7.2 – run / resume the generational boundary search and export it.

Examples:
  # full search, active profile (config-v1.2), every checkable plate partner
  .venv-dev/bin/python scripts/task_02_07_02_boundary_search.py --processes 4
  # beam-plate only with the TASK-02.7.1 beam positions (comparison run)
  .venv-dev/bin/python scripts/task_02_07_02_boundary_search.py --scope corexy_beam \
      --beam-head-y 0:420:10 --z-range -20 120 --name beam_02_7_1

A run stores everything in <out>/<machine fingerprint>/<name>/search.sqlite and
can be interrupted (Ctrl+C or --budget) and resumed with the same command.
"""
import argparse
import csv
import json
import os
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
    from core.machine import machine_profiles as mp                 # noqa: E402
finally:
    sys.path[:] = _SAVED
if SOURCE not in Path(core.__file__).resolve().parents:
    raise ImportError(f'A core csomag nem az aktív forrásból jött: {core.__file__}')


def parse_y(text):
    lo, hi, step = (float(v) for v in text.split(':'))
    n = int(round((hi - lo) / step))
    return tuple(lo + i * step for i in range(n + 1))


def write_csv(path, rows):
    if not rows:
        path.write_text('', encoding='utf-8')
        return
    keys = []
    for row in rows:
        keys += [k for k in row if k not in keys]
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=keys)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict, tuple))
                                 else v) for k, v in row.items()})


def generation_summary(store):
    out = {}
    for gen, code, n in store.db.execute(
            'SELECT generation, code, COUNT(*) FROM samples GROUP BY generation, code'):
        out.setdefault(f'G{gen}', {})[bs.state_label(code)] = n
    out['G1_mixed_cells'] = store.db.execute('SELECT COUNT(*) FROM cells').fetchone()[0]
    out['G3_transitions'] = store.db.execute('SELECT COUNT(*) FROM transitions').fetchone()[0]
    return out


def select_for_verification(records, limit):
    """Deterministic: per (direction, transition type) the lowest tilt, then evenly spaced."""
    chosen, seen = [], set()
    order = sorted(range(len(records)), key=lambda i: (
        records[i]['azimuth_deg'], records[i]['from_state'], records[i]['to_state'],
        records[i]['tilt_deg'], records[i]['plate_z_mm']))
    for i in order:
        r = records[i]
        key = (r['azimuth_deg'], r['from_state'], r['to_state'])
        if key not in seen:
            seen.add(key)
            chosen.append(i)
    if len(chosen) > limit:
        step = len(chosen) / float(limit)
        chosen = [chosen[int(k * step)] for k in range(limit)]
    else:
        taken = set(chosen)
        rest = [i for i in order if i not in taken]
        if rest and limit > len(chosen):
            step = max(1, len(rest) // (limit - len(chosen)))
            chosen += rest[::step][:limit - len(chosen)]
    return sorted(chosen)


def main(argv=None):
    parser = argparse.ArgumentParser(description='TASK-02.7.2 generációs határfelület-keresés')
    parser.add_argument('--profile', default=None, help='gépprofil (alap: aktív profil)')
    parser.add_argument('--scope', default='', help='partner alkatrészek vesszővel (alap: mind)')
    parser.add_argument('--beam-head-y', default=None, help='explicit fej-Y lista lo:hi:lépés')
    parser.add_argument('--z-range', type=float, nargs=2, default=None)
    parser.add_argument('--azimuth-range', type=float, nargs=2, default=(0.0, 360.0))
    parser.add_argument('--tilt-range', type=float, nargs=2, default=None)
    parser.add_argument('--azimuth-step0', type=float, default=15.0,
                        help='G0 iránylépés (a G2 lépés egész többszöröse)')
    parser.add_argument('--azimuth-step2', type=float, default=5.0, help='G2 iránylépés')
    parser.add_argument('--processes', type=int, default=1)
    parser.add_argument('--budget', type=int, default=None, help='megszakítás ennyi kiértékelés után')
    parser.add_argument('--verify-limit', type=int, default=150)
    parser.add_argument('--name', default=None)
    parser.add_argument('--out', type=Path, default=ROOT / 'headless_results' / 'task_02_07_02')
    args = parser.parse_args(argv)

    # TASK-02.7.2 names config-v1.2 as the active profile; --profile or
    # FIVEAXIS_MACHINE_PROFILE override it (the shared rule would fall back to legacy).
    profile_name = mp.resolve_profile_name(args.profile or os.environ.get(mp.PROFILE_ENV)
                                           or mp.CONFIG_V1_2)
    settings = bs.SearchSettings(
        scope=tuple(s for s in args.scope.split(',') if s),
        beam_head_y=parse_y(args.beam_head_y) if args.beam_head_y else None,
        z_range=tuple(args.z_range) if args.z_range else None,
        azimuth_range=tuple(args.azimuth_range),
        tilt_range=tuple(args.tilt_range) if args.tilt_range else None,
        azimuth_step0=args.azimuth_step0, azimuth_step2=args.azimuth_step2,
        verify_limit=args.verify_limit)
    probe = bs.identity(mp.load_active_profile(profile_name))
    name = args.name or (args.scope.replace(',', '+') or 'all')
    out = args.out / probe['machine_fingerprint'] / name
    started = time.time()
    search = bs.BoundarySearch(profile_name, out, settings, processes=args.processes)
    print(f'TASK-02.7.2 · profil={profile_name} gép={probe["machine_fingerprint"]} '
          f'keresés={search.config_id} · {out}', flush=True)
    status = search.run(budget=args.budget)
    timings = search.store.meta('timings') or {}
    summary = {
        'study': 'TASK-02.7.2', 'status': status, 'qualification': bs.QUALIFICATION,
        'identity': search.identity, 'search_config_id': search.config_id,
        'settings': settings.to_json(), 'lattice': search.lattice.to_json(),
        'partners': [{'component': p.component_id, 'mode': p.mode, 'boxes': len(p.boxes),
                      'required_mm': p.required, 'reason': p.reason}
                     for p in search.evaluator.partners],
        'planned_or_joint_contacts': search.evaluator.allowed,
        'unchecked_components': search.evaluator.unchecked,
        'generations': generation_summary(search.store),
        'evaluations_this_run': search.evaluations,
        'timings_s': timings,
    }
    if status != 'complete':
        summary['memory'] = bs.memory_mb()
        (out / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False),
                                          encoding='utf-8')
        print(f'MEGSZAKÍTVA ({search.evaluations} kiértékelés) – ugyanezzel a paranccsal '
              f'folytatható.', flush=True)
        return 2

    t0 = time.time()
    records = search.boundary_records()
    for record, pose in zip(records, search.details(records)):
        record['pose'] = pose
    timings['G4_records'] = time.time() - t0
    t0 = time.time()
    chosen = select_for_verification(records, settings.verify_limit)
    verification = []
    for i in chosen:
        v = bs.verify_record(search.evaluator, records[i])
        records[i]['verification'] = v
        verification.append(v['ok'])
    timings['G4_verification'] = time.time() - t0
    t0 = time.time()
    tilt_map, z_intervals, coverage = bs.build_maps(search)
    timings['maps'] = time.time() - t0
    search.store.set_meta('timings', timings)
    search.store.db.commit()

    by_type = {}
    for r in records:
        key = f'{r["from_state"]} -> {r["to_state"]}'
        by_type[key] = by_type.get(key, 0) + 1
    causes = {}
    for r in records:
        key = f'{r["to_state"]}|{r["cause"]}'
        causes[key] = causes.get(key, 0) + 1
    contour = {}
    for r in records:
        point = (r.get('pose') or {}).get('critical_contour_point')
        if point and r['to_state'].startswith('COLLISION'):
            label = point['label'].split('@')[0]
            contour[f'{r["cause"]}|{label}'] = contour.get(f'{r["cause"]}|{label}', 0) + 1
    multi_z = sum(1 for row in z_intervals if row['interval_count'] > 1)
    unknown_nodes = search.store.db.execute(
        'SELECT COUNT(*) FROM samples WHERE code=4').fetchone()[0]
    summary.update({
        'boundary_points': len(records), 'transition_types': by_type,
        'boundary_causes': causes, 'critical_contour_points': contour,
        'verification': {'checked': len(chosen), 'passed': sum(verification),
                         'failed': len(verification) - sum(verification)},
        'coverage': coverage, 'unknown_nodes': unknown_nodes,
        'lines_with_multiple_valid_z_intervals': multi_z,
        'result_sha256': bs.result_hash(search.store),
        'memory': bs.memory_mb(), 'timings_s': timings,
        'wall_time_this_run_s': time.time() - started,
    })
    flat = []
    for r in records:
        pose = r.get('pose') or {}
        crit = pose.get('critical_contour_point') or {}
        high = pose.get('highest_contour_point') or {}
        flat.append({
            'axis': r['axis'], 'azimuth_deg': r['azimuth_deg'], 'tilt_deg': r['tilt_deg'],
            'plate_z_mm': r['plate_z_mm'], 'from_state': r['from_state'],
            'to_state': r['to_state'], 'cause': r['cause'],
            'plate_center_world_mm': pose.get('plate_center_world_mm'),
            'yaw_deg': pose.get('yaw_deg'), 'actuators_mm': r['actuators_inner_mm'],
            'critical_contour_label': crit.get('label'), 'critical_contour_world_mm':
            crit.get('world_mm'), 'critical_contour_distance_mm': crit.get('distance_mm'),
            'highest_contour_label': high.get('label'), 'highest_contour_world_mm':
            high.get('world_mm'), 'min_margin_inner_mm': r['min_margin_inner_mm'],
            'min_margin_outer_mm': r['min_margin_outer_mm'],
            'distances_inner_mm': r['distances_inner_mm'],
            'uncertainty': r['uncertainty'], 'generation': r['generation'],
            'search_config_id': r['search_config_id'],
            'machine_fingerprint': r['machine_fingerprint'],
            'verified': (r.get('verification') or {}).get('ok'),
        })
    write_csv(out / 'boundary_points.csv', flat)
    with (out / 'boundary_points.jsonl').open('w', encoding='utf-8') as handle:
        for r in records:
            handle.write(json.dumps(r, ensure_ascii=False, default=float) + '\n')
    write_csv(out / 'tilt_map.csv', tilt_map)
    write_csv(out / 'z_intervals.csv', z_intervals)
    (out / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False,
                                                 default=float), encoding='utf-8')
    search.store.close()
    ok = summary['verification']['failed'] == 0
    print(f'KÉSZ · határpont {len(records)} · ellenőrzés {summary["verification"]} · '
          f'hash {summary["result_sha256"][:16]} · {time.time() - started:.0f} s', flush=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
