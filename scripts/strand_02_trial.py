"""STRAND-02 trial: strand scheduling modes and bounded generations on real models.

    .venv/bin/python -B scripts/strand_02_trial.py STL … [--run NAME]
        [--orientations RUN] [--baseline RUN] [--generations N] [--children N]

Every model is laid on its best side and prepared exactly as in SLICE-TRIAL-01/02 and
STRAND-01 (``slice_trial_01_toolpaths.load``), sliced into the planar layers of SLICE-TRIAL-02
and turned into strands with their support graph (``strand_01_trial.strand_model``,
``strand_graph.build_graph``). Then, headless, with the active machine profile:

1  static orientation cache: the section / island candidates of the STRAND-01 run
   (``orientations_planar.jsonl.gz``), used only if its code, orientation policy, tilt map,
   dynamics, profile and input files equal the present ones and a spot check (islands and their
   sections recomputed here) gives the same records; otherwise everything is recomputed.
2  buildability: local verdict, transitive status (BUILDABLE / ALTERNATIVE / BLOCKED_BY_PARENT /
   NOT_BUILDABLE_…), execution readiness (qualified NOMINAL orientation, thickness 0.05–0.30 mm,
   no unvalidated extruding transition).
3  the four modes (CONVENTIONAL, REGIONAL, CROSS_LAYER, HYBRID): order, M17 validation,
   evaluation; CONVENTIONAL against the STRAND-01 conventional execution and the PLANAR travel of
   SLICE-TRIAL-02.
4  bounded generations (1–3 mutations of V01–V10 per child, deterministic seeds), the Pareto
   front, incremental against full evaluation on the front.

The STL files are only read; everything is written under headless_results/strand_02/<run>/.
No G-code, no machine motion, no knowledge store. Physical status NOT_QUALIFIED.
"""
import argparse
from collections import Counter
import csv
from datetime import datetime
import gzip
import json
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
sys.path.insert(0, str(ROOT / 'versions' / f'v{VERSION}' / 'source'))
sys.path.insert(0, str(ROOT / 'scripts'))

import numpy as np                                                        # noqa: E402

import slice_trial_01_toolpaths as base                                   # noqa: E402
import strand_01_trial as s01                                             # noqa: E402
from core import mesh_identity                                            # noqa: E402
from core.machine import machine_dynamics as mdyn                         # noqa: E402
from core.machine import machine_profiles as mp                           # noqa: E402
from core.slicing import adaptive_layers as al                            # noqa: E402
from core.slicing import bead_scheduling as bs                            # noqa: E402
from core.slicing import layer_toolpath as lt                             # noqa: E402
from core.slicing import strand_graph as sg                               # noqa: E402
from core.slicing import strand_orientation as so                         # noqa: E402
from core.slicing import strand_schedule as ss                            # noqa: E402

TASK = 'STRAND-02'
ORIENTATIONS = ROOT / 'headless_results' / 'strand_01' / 'trial_20261210'
BASELINE = s01.BASELINE
SPOT_CHECKS = 6
say, dump, jsonl = s01.say, s01.dump, s01.jsonl


def read_jsonl(path):
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        return [json.loads(line) for line in f]


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False)


def code_hashes():
    return {name: mesh_identity.file_sha256(Path(m.__file__)) for name, m in (
        ('strand_graph', sg), ('strand_orientation', so), ('machine_dynamics', mdyn),
        ('layer_toolpath', lt), ('bead_scheduling', bs), ('strand_schedule', ss),
        ('strand_01_trial', s01), ('strand_02_trial', sys.modules[__name__]))}


# ------------------------------------------------------------------ orientation cache
def cache_identity(source, profile, orientation_policy, tilt_map, dynamics, code):
    """Is the STRAND-01 orientation run valid for this run? {check: (theirs, ours, equal)}."""
    path = source / 'run.json'
    if not path.is_file():
        return {'run.json': ('MISSING', str(path), False)}, {}
    run = json.loads(path.read_text(encoding='utf-8'))
    checks = {'profile': (run.get('profile'), profile.name),
              'orientation_policy': (canonical(run.get('orientation_policy')),
                                     canonical(orientation_policy.to_json())),
              'tilt_map': (canonical(run.get('tilt_map')),
                           canonical(tilt_map.to_json() if tilt_map else None)),
              'dynamics_sha256': (run.get('dynamics_sha256'), dynamics.sha256())}
    for name in ('strand_graph', 'strand_orientation', 'machine_dynamics', 'layer_toolpath',
                 'bead_scheduling'):
        checks[f'code:{name}'] = (run.get('code', {}).get(name), code[name])
    return {k: (a, b, a == b) for k, (a, b) in checks.items()}, run.get('inputs', {})


def spot_check(smodel, rows, evaluator, count=SPOT_CHECKS):
    """Recompute ``count`` islands (evenly over the build) and their sections."""
    owners = []
    for _, lid, sid in smodel.steps:
        section = smodel.sections[sid]
        if section.status == lt.OK:
            owners += [(lid, sid, i, iid) for i, iid in enumerate(section.island_ids)]
    picks = [owners[int(k)] for k in np.linspace(0, len(owners) - 1, min(count, len(owners)))]
    out = []
    for lid, sid, i, iid in picks:
        layer = smodel.layers[lid]
        normal = np.asarray(layer.normal)
        points = sg.section_points(smodel, smodel.sections[sid])
        mine = evaluator.candidates(iid, points[i], normal, layer.reference_height_mm)
        section = evaluator.candidates(sid, np.concatenate(list(points.values())), normal,
                                       layer.reference_height_mm)
        out.append({'island_id': iid, 'section_id': sid,
                    'island_equal': canonical([c.to_json() for c in mine])
                    == canonical(rows.get(iid)),
                    'section_equal': canonical([c.to_json() for c in section])
                    == canonical(rows.get(sid))})
    return out


def orientations(smodel, model, evaluator, source, identity, inputs, folder):
    """{entity id: [candidate records]} and the record of where they came from."""
    started = time.perf_counter()
    record = {'source': str(source.relative_to(ROOT)), 'identity': {
        k: {'equal': v[2]} for k, v in identity.items()}}
    name = model['name']
    ok = all(v[2] for v in identity.values()) and inputs.get(name) == model['sha256']
    record['input_equal'] = inputs.get(name) == model['sha256']
    path = source / Path(name).stem / 'orientations_planar.jsonl.gz'
    rows = None
    if ok and path.is_file():
        rows = {r['entity_id']: r['candidates'] for r in read_jsonl(path)}
        wanted = set(smodel.islands) | {sid for _, _, sid in smodel.steps
                                        if smodel.sections[sid].status == lt.OK}
        record['entities'] = {'cached': len(rows), 'wanted': len(wanted),
                              'missing': len(wanted - set(rows)),
                              'extra': len(set(rows) - wanted)}
        checks = spot_check(smodel, rows, evaluator)
        record['spot_check'] = checks
        if wanted - set(rows) or not all(c['island_equal'] and c['section_equal']
                                         for c in checks):
            rows = None
    if rows is None:
        record['used'] = 'RECOMPUTED'
        found = sg.attach_orientations(smodel, evaluator, strands=False)
        rows = {k: [c.to_json() for c in v] for k, v in found.items()}
        (folder / 'orientations_recomputed.flag').write_text('1\n', encoding='utf-8')
    else:
        record['used'] = 'STRAND_01_CACHE'
    record['seconds'] = round(time.perf_counter() - started, 2)
    return rows, record


# ------------------------------------------------------------------ one model
def blocked_rows(cache):
    model = cache.model
    rows = []
    for k, sid in enumerate(cache.ids):
        s = cache.strands[k]
        built, exe = cache.build.status[sid], cache.executable.status[sid]
        if built == ss.BUILDABLE and exe == ss.BUILDABLE and cache.reason[k] is None:
            continue
        rows.append({'strand_id': sid, 'kind': s.kind, 'layer_id': s.layer_id,
                     'island_id': s.island_id, 'z_mm': round(float(s.points[:, 2].min()), 4),
                     'length_mm': round(s.length_mm, 4),
                     'local_verdict': model.graph.verdicts[sid],
                     'local_reasons': (s.support or {}).get('reasons', []),
                     'transitive': built, 'execution': exe, 'readiness': cache.reason[k],
                     'blocked_by': cache.executable.blocked_by.get(sid, []),
                     'roots': cache.executable.roots.get(sid, []),
                     'alternative_support': (cache.executable.alternative.get(sid) or {})
                     .get('support')})
    return rows


def mode_row(name, mode, ex, record, evaluation, check, seconds):
    t = evaluation.totals
    return {'model': name, 'mode': mode, 'strands': len(ex.order),
            'executable': evaluation.executable, 'reasons': evaluation.reasons(),
            'admissible': check['admissible'], 'policy_pairs': check['pairs'],
            'time_s': round(t['time_s'], 3), 'deposition_s': round(t['deposition_s'], 3),
            'move_s': round(t['move_s'], 3), 'actuator_mm': round(t['actuator_mm'], 3),
            'orientation_changes': t['orientation_changes'],
            'travel_mm': round(t['travel_mm'], 4), 'interruptions': t['interruptions'],
            'lifts': t['lifts'], 'lift_mm': round(t['lift_mm'], 3),
            'extruded_mm': round(t['extruded_mm'], 3),
            'orientation_ids': len(t['orientation_ids']), 'azimuths_deg': t['azimuths_deg'],
            'tilts_deg': t['tilts_deg'],
            'unit_labels': record.get('unit_labels'), 'forced': record.get('forced'),
            'ahead_mm': dict(ex.policy).get('ahead_mm'),
            'schedule_s': round(record['seconds'], 3), 'evaluation_s': round(seconds, 3)}


def trial(path, out, profile, machine, settings, policy, evaluator, dynamics, params, source,
          identity, inputs, args):
    model = base.load(path, profile, machine, settings, policy)
    name = model['name']
    folder = out / path.stem
    folder.mkdir(parents=True, exist_ok=True)
    say(f'  {name}: {len(model["faces"])} lap, magasság {model["samples"].height:.2f} mm')
    record = {'model': name, 'file_sha256': model['sha256'],
              'height_mm': model['samples'].height, 'faces': int(len(model['faces']))}
    timings = {}
    started = time.perf_counter()
    steps = [(0, layer, {'kind': 'PLANAR'})
             for layer in al.planar_layers(model['samples'].height, policy.step_mm)]
    smodel = s01.strand_model(model, steps)
    s01.dump_corrections(smodel, folder)
    timings['strands_s'] = round(time.perf_counter() - started, 2)
    started = time.perf_counter()
    graph = sg.build_graph(smodel)
    timings['graph_s'] = round(time.perf_counter() - started, 2)
    record['graph'] = graph.summary()
    say(f'    {len(smodel.strands)} szál, gráf {timings["graph_s"]} s')
    rows, record['orientations'] = orientations(smodel, model, evaluator, source, identity,
                                                inputs, folder)
    timings['orientations_s'] = record['orientations']['seconds']
    say(f'    orientációk: {record["orientations"]["used"]} '
        f'({record["orientations"]["seconds"]} s)')
    started = time.perf_counter()
    cache = ss.StaticCache(smodel, rows, evaluator, dynamics, params)
    plan = ss.UnitPlan(cache)
    timings['static_cache_s'] = round(time.perf_counter() - started, 2)
    record['static_cache'] = cache.summary()
    record['plan'] = plan.summary()
    blocked = blocked_rows(cache)
    jsonl(folder / 'blocked_strands.jsonl.gz', blocked)
    record['blocked'] = {
        'rows': len(blocked),
        'transitive': dict(Counter(r['transitive'] for r in blocked)),
        'execution': dict(Counter(r['execution'] for r in blocked)),
        'readiness': dict(Counter(r['readiness'] for r in blocked if r['readiness'])),
        'roots': len({x for r in blocked for x in r['roots']}),
        'blocked_by_parent_kinds': dict(Counter(r['kind'] for r in blocked
                                                if r['execution'] == ss.BLOCKED_BY_PARENT))}
    say(f'    ütemezhető {int(cache.schedulable.sum())}/{len(cache.ids)}, '
        f'{record["blocked"]["execution"]}')
    # -- the four modes
    roots, modes = {}, []
    evaluator_full = ss.ExecutionEvaluator(cache, plan)
    for mode in ss.MODES:
        ex, rec = ss.schedule_mode(cache, plan, mode)
        t0 = time.perf_counter()
        ev = evaluator_full.evaluate(ex)
        check = ss.validate(cache, plan, ex)
        roots[mode] = (ex, rec)
        row = mode_row(name, mode, ex, rec, ev, check, time.perf_counter() - t0)
        row['execution_id'] = ex.execution_id(cache)
        if mode == ss.CONVENTIONAL:
            row['strand_01_execution_id'] = rec['strand_01_execution_id']
            row['equals_strand_01_conventional'] = rec['equals_strand_01_conventional']
        modes.append(row)
        say(f'    {mode}: {row["time_s"]} s becsült, travel {row["travel_mm"]} mm, '
            f'váltás {row["orientation_changes"]}, {row["reasons"] or "OK"}')
    record['modes'] = modes
    timings['modes_s'] = round(sum(r['schedule_s'] + r['evaluation_s'] for r in modes), 2)
    # B1: conventional travel against the PLANAR row of SLICE-TRIAL-02
    planar = s01.baseline_row(args.baseline, name)
    conv = modes[0]
    if planar is not None:
        theirs = float(planar['travel_mm'])
        record['b1'] = {'conventional_travel_mm': conv['travel_mm'],
                        'slice_trial_02_planar_travel_mm': theirs,
                        'difference_mm': round(conv['travel_mm'] - theirs, 4),
                        'relative': round((conv['travel_mm'] - theirs) / theirs, 9),
                        'all_strands': conv['strands'] == len(smodel.strands)}
        beads = s01.baseline_row(args.baseline, name, 'BEADS')
        if beads is not None:
            record['b1']['slice_trial_02_beads_travel_mm'] = float(beads['travel_mm'])
    # -- generations
    started = time.perf_counter()
    result = ss.optimise(cache, plan, roots, say=lambda text: say(f'    {text}'))
    timings['generations_s'] = round(time.perf_counter() - started, 2)
    front_ids = {c.generation_id for c in result['front']}
    jsonl(folder / 'candidates.jsonl.gz',
          [{**c.to_json(), 'front': c.generation_id in front_ids} for c in result['candidates']])
    # incremental against full on the front (and every generation-0 root)
    started = time.perf_counter()
    full = ss.ExecutionEvaluator(cache, plan)
    worst, mismatched = 0.0, []
    checked = [c for c in result['candidates'] if c.generation_id in front_ids
               or c.generation == 0]
    for c in checked:
        f = full.evaluate(c.execution)
        diff = max(abs(a - b) for a, b in zip(ss.objectives(f.totals), c.objectives))
        worst = max(worst, diff)
        if diff or f.reasons() != c.evaluation.reasons():
            mismatched.append(c.generation_id)
    record['incremental_vs_full'] = {'checked': len(checked), 'worst_difference': worst,
                                     'mismatched': mismatched,
                                     'seconds': round(time.perf_counter() - started, 2)}
    stats = result['stats']
    record['generations'] = {**stats, 'front_ids': sorted(front_ids),
                             'params': params.to_json()}
    record['front'] = [{'generation_id': c.generation_id, 'mode': c.mode,
                        'generation': c.generation, 'parents': list(c.parents),
                        'mutations': [f'{m["variable"]}:{m["operator"]}' for m in c.mutations],
                        'objectives': c.to_json()['objectives']} for c in result['front']]
    best = {}
    for c in result['candidates']:
        if c.status == ss.EXECUTABLE and (c.mode not in best or c.objectives
                                         < best[c.mode].objectives):
            best[c.mode] = c
    record['best_per_mode'] = {m: {'generation_id': c.generation_id,
                                   'generation': c.generation,
                                   'objectives': c.to_json()['objectives'],
                                   'against_root': {
                                       k: round(v - r, 6) for (k, v), r in zip(
                                           c.to_json()['objectives'].items(),
                                           ss.objectives(next(
                                               x for x in result['candidates']
                                               if x.generation == 0 and x.mode == m)
                                               .evaluation.totals))}}
                               for m, c in best.items()}
    record['timings_s'] = {**timings, 'strand_model': {k: round(v, 2)
                                                       for k, v in smodel.timings.items()}}
    dump(folder / 'summary.json', record)
    return record, modes, result


def write_tables(out, records):
    with (out / 'modes.csv').open('w', newline='', encoding='utf-8') as f:
        keys = ['model', 'mode', 'strands', 'executable', 'reasons', 'admissible', 'time_s',
                'deposition_s', 'move_s', 'actuator_mm', 'orientation_changes', 'travel_mm',
                'interruptions', 'lifts', 'lift_mm', 'extruded_mm', 'orientation_ids',
                'azimuths_deg', 'tilts_deg', 'ahead_mm', 'forced', 'unit_labels',
                'schedule_s', 'evaluation_s', 'execution_id']
        w = csv.DictWriter(f, keys, extrasaction='ignore')
        w.writeheader()
        for _, modes, _ in records:
            for row in modes:
                w.writerow({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list))
                                else v) for k, v in row.items()})
    with (out / 'generations.csv').open('w', newline='', encoding='utf-8') as f:
        keys = ['model', 'generation_id', 'generation', 'mode', 'parents', 'status', 'reasons',
                'mutations', 'front', 'time_s', 'actuator_mm', 'orientation_changes',
                'travel_mm', 'interruptions', 'lifts', 'orientation_ids', 'azimuths_deg',
                'window', 'reused_positions', 'evaluation_s', 'seconds', 'seed',
                'same_steps_as', 'execution_id', 'steps_id']
        w = csv.DictWriter(f, keys)
        w.writeheader()
        for record, _, result in records:
            front_ids = {c.generation_id for c in result['front']}
            for c in result['candidates']:
                d = c.to_json()
                t = d['totals']
                w.writerow({'model': record['model'], 'generation_id': c.generation_id,
                            'generation': c.generation, 'mode': c.mode,
                            'parents': ' '.join(c.parents), 'status': c.status,
                            'reasons': json.dumps(c.reasons),
                            'mutations': ' '.join(f'{m["variable"]}:{m["operator"]}'
                                                  for m in c.mutations),
                            'front': c.generation_id in front_ids,
                            'time_s': round(t['time_s'], 3),
                            'actuator_mm': round(t['actuator_mm'], 3),
                            'orientation_changes': t['orientation_changes'],
                            'travel_mm': round(t['travel_mm'], 3),
                            'interruptions': t['interruptions'], 'lifts': t['lifts'],
                            'orientation_ids': len(t['orientation_ids']),
                            'azimuths_deg': json.dumps(t['azimuths_deg']),
                            'window': json.dumps(d['window']),
                            'reused_positions': d['reused_positions'],
                            'evaluation_s': d['evaluation_s'], 'seconds': d['seconds'],
                            'seed': c.seed or '',
                            'same_steps_as': (c.inherited or {}).get('same_steps_as') or '',
                            'execution_id': c.execution_id, 'steps_id': c.steps_id})


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('stl', nargs='+', type=Path)
    ap.add_argument('--run', default=None)
    ap.add_argument('--orientations', type=Path, default=ORIENTATIONS)
    ap.add_argument('--baseline', type=Path, default=BASELINE)
    ap.add_argument('--generations', type=int, default=ss.ScheduleParams().generations)
    ap.add_argument('--children', type=int, default=ss.ScheduleParams().children)
    args = ap.parse_args()
    profile = mp.load_active_profile()
    settings, policy = lt.PathSettings(), al.LayerPolicy(step_mm=0.2)
    machine = al.LayerMachine(profile, policy.tip_clearance_mm)
    tilt_map, why = so.load_tilt_map(profile)
    dynamics = mdyn.load_dynamics(profile)
    orientation_policy = so.OrientationPolicy()
    evaluator = so.PoseEvaluator(machine, tilt_map, orientation_policy, dynamics)
    params = ss.ScheduleParams(generations=args.generations, children=args.children)
    code = code_hashes()
    identity, inputs = cache_identity(args.orientations, profile, orientation_policy, tilt_map,
                                      dynamics, code)
    out = ROOT / 'headless_results' / 'strand_02' / (
        args.run or datetime.now().strftime('trial_%Y%m%d_%H%M%S'))
    out.mkdir(parents=True, exist_ok=args.run is not None)
    say(f'futás: {out}')
    run = {'task': TASK, 'profile': profile.name, 'started': datetime.now().isoformat(),
           'path_settings_sha256': settings.sha256(), 'layer_policy': policy.to_json(),
           'deposition': sg.DepositionParams().to_json(),
           'orientation_policy': orientation_policy.to_json(),
           'dynamics': dynamics.to_json(), 'dynamics_sha256': dynamics.sha256(),
           'tilt_map': tilt_map.to_json() if tilt_map else {'refused': why},
           'schedule_params': params.to_json(), 'schedule_params_sha256': params.sha256(),
           'variables': ss.variable_catalogue(),
           'bead_policy': bs.BeadPolicy().to_json() if hasattr(bs.BeadPolicy(), 'to_json')
           else str(bs.BeadPolicy()),
           'orientation_cache': {'source': str(args.orientations), 'identity': {
               k: {'theirs': v[0], 'ours': v[1], 'equal': v[2]} for k, v in identity.items()}},
           'baseline': str(args.baseline), 'inputs': {}, 'errors': [],
           'physical_status': sg.PHYSICAL_STATUS, 'code': code}
    records = []
    for k, path in enumerate(args.stl, 1):
        path = path.resolve()
        say(f'[{k}/{len(args.stl)}] {path.name}')
        run['inputs'][path.name] = mesh_identity.file_sha256(path)
        try:
            records.append(trial(path, out, profile, machine, settings, policy, evaluator,
                                 dynamics, params, args.orientations, identity, inputs, args))
        except Exception as exc:
            run['errors'].append({'model': path.name, 'error': f'{type(exc).__name__}: {exc}'})
            traceback.print_exc()
        run['finished'] = datetime.now().isoformat()
        dump(out / 'run.json', run)
    write_tables(out, records)
    say(f'kész: {len(records)} modell, {len(run["errors"])} hiba')
    return 1 if run['errors'] else 0


if __name__ == '__main__':
    sys.exit(main())
