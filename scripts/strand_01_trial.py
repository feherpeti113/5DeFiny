"""STRAND-01 trial: strands, orientations and the strand dependency graph on real models.

    .venv/bin/python -B scripts/strand_01_trial.py STL … [--run NAME] [--sequences NAME …]
        [--baseline RUN] [--max-candidates N] [--no-graph NAME …]

Every model is laid on its best side and prepared exactly as in SLICE-TRIAL-01/02
(``slice_trial_01_toolpaths.load``: build_orientation, geometry_integration ROBUST, the robust
section normalizer). Then, headless, with the active machine profile:

1  PLANAR: the planar layers of SLICE-TRIAL-02 (``al.planar_layers``) as strands
   (``strand_graph.build``); their totals are compared with the PLANAR row of the baseline run
   (``osszehasonlitas.csv``): the conventional layer-by-layer compatibility.
2  graph: support of every strand (OVERLAP_RATIO_CAPSULE_V1, the owner's provisional limits),
   SUPPORT / SHADOW / ANCHOR edges, acyclicity, the conventional order against the graph (M17
   ``admissible``); the edges merged to (layer, island) units against
   ``bead_scheduling.dependencies`` of the same layers.
3  orientations: candidates (nominal + sampler grid within the deviation) of every section and
   island, with poses, clearance and the TASK-02.7.2 tilt map; planar strands inherit.
4  sequences (``--sequences``): the S1 (10°) and S2 (ramp, 10°) reference sequences of
   ``reference_layer_sequence`` as strand layers, their tilts and the nominal feasibility per
   height.
Once per run: an M19 bead path across a knot of an M18 ridge as a chain of strands, with its
orientation profile (variable orientation along a spatial path).

The STL files are only read; everything is written under headless_results/strand_01/<run>/.
No G-code, no machine motion, no knowledge store. Physical status NOT_QUALIFIED.
"""
import argparse
from collections import Counter
import csv
from datetime import datetime
import gzip
import json
import math
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
sys.path.insert(0, str(ROOT / 'versions' / f'v{VERSION}' / 'source'))
sys.path.insert(0, str(ROOT / 'scripts'))

import numpy as np                                                        # noqa: E402
import trimesh                                                            # noqa: E402

import slice_trial_01_toolpaths as base                                   # noqa: E402
from core import mesh_identity                                            # noqa: E402
from core.learning import evolve_layer_travel as tr                       # noqa: E402
from core.machine import machine_dynamics as mdyn                         # noqa: E402
from core.machine import machine_profiles as mp                           # noqa: E402
from core.slicing import adaptive_layers as al                            # noqa: E402
from core.slicing import bead_scheduling as bs                            # noqa: E402
from core.slicing import deposition_process as dp                         # noqa: E402
from core.slicing import geometry_integration as gi                       # noqa: E402
from core.slicing import geometry_preprocess as gp                        # noqa: E402
from core.slicing import layer_toolpath as lt                             # noqa: E402
from core.slicing import nonplanar_deposition as npd                      # noqa: E402
from core.slicing import nonplanar_layers as m18                          # noqa: E402
from core.slicing import reference_layer_sequence as rls                  # noqa: E402
from core.slicing import reference_plane_slicing as rps                   # noqa: E402
from core.slicing import section_service as ss                            # noqa: E402
from core.slicing import strand_graph as sg                               # noqa: E402
from core.slicing import strand_orientation as so                         # noqa: E402

TASK = 'STRAND-01'
BASELINE = ROOT / 'headless_results' / 'slice_trial_02' / 'beads_20261209_084522'


def say(text):
    print(f'{datetime.now():%H:%M:%S} {text}', flush=True)


def dump(path, data):
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, allow_nan=False,
                               default=lambda x: x.tolist() if hasattr(x, 'tolist') else str(x))
                    + '\n', encoding='utf-8')


def jsonl(path, rows):
    with gzip.open(path, 'wt', encoding='utf-8', compresslevel=4) as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, allow_nan=False,
                               default=lambda x: x.tolist() if hasattr(x, 'tolist') else str(x))
                    + '\n')


def baseline_row(baseline, name, way='PLANAR'):
    path = baseline / 'osszehasonlitas.csv'
    if not path.is_file():
        return None
    with path.open(newline='', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            if row['model'] == name and row['way'] == way:
                return row
    return None


# ------------------------------------------------------------------ parts
def strand_model(model, steps, normalizer=True):
    vertices, faces = model['vertices'], model['faces']
    policy = model['prepared'].policy
    return sg.build(vertices, faces, model['tolerance'], steps,
                    mesh_sha256=rps.prepare_mesh(model['prepared'].mesh).representation_sha256,
                    params=sg.DepositionParams(width_mm=model['settings'].width_mm,
                                               cross_section=model['settings'].model),
                    settings=model['settings'],
                    normalizer=(lambda: gp.RobustSectionNormalizer(policy)) if normalizer
                    else None,
                    sections=ss.SectionService(mode=gi.ROBUST if normalizer else gi.LEGACY,
                                               policy=policy if normalizer else None))


def dump_corrections(smodel, folder):
    """ADAPT-01.5: internal evidence of corrected and refused sections, if there are any."""
    if smodel.section_corrections:
        dump(folder / 'metszetjavitasok.json', smodel.section_corrections)


def totals(smodel):
    by_kind = Counter()
    for s in smodel.strands.values():
        by_kind[s.kind] += s.length_mm
    sections = Counter(s.status for s in smodel.sections.values())
    return {'layers': len(smodel.steps), 'layers_ok': sections.get(lt.OK, 0),
            'layers_unresolved': len(smodel.steps) - sections.get(lt.OK, 0),
            'islands': len(smodel.islands), 'strands': len(smodel.strands),
            'perimeter_mm': round(by_kind[sg.PERIMETER], 4),
            'infill_mm': round(by_kind[sg.INFILL], 4),
            'volume_cm3': round(sum(s.volume_mm3 for s in smodel.strands.values()) / 1000.0, 4)}


def compare(mine, row):
    if row is None:
        return {'baseline': 'MISSING'}
    out = {}
    for key in ('layers', 'layers_ok', 'layers_unresolved', 'perimeter_mm', 'infill_mm',
                'volume_cm3'):
        theirs = float(row[key])
        out[key] = {'strands': mine[key], 'baseline': theirs,
                    'difference': round(mine[key] - theirs, 6)}
    return out


def graph_part(smodel, model):
    started = time.perf_counter()
    graph = sg.build_graph(smodel)
    seconds = time.perf_counter() - started
    strands = list(smodel.strands.values())
    reasons = Counter(r for s in strands for r in s.support['reasons'])
    conventional = sg.conventional_execution(smodel)
    check = graph.check_order(conventional['strands'])
    bridges = sorted((b for s in strands for b in s.support['bridges_mm']), reverse=True)
    rejected = [s for s in strands if s.support['verdict'] == sg.REJECTED]
    heights = sorted(round(float(s.points[:, 2].min()), 1) for s in rejected)
    out = {'summary': graph.summary(), 'seconds': round(seconds, 2),
           'classes': dict(Counter(s.support['class'] for s in strands)),
           'verdicts_by_kind': {k: dict(Counter(s.support['verdict'] for s in strands
                                                if s.kind == k))
                                for k in sorted({s.kind for s in strands})},
           'reasons': dict(reasons), 'refined': sum(bool(s.support.get('refined'))
                                                    for s in strands),
           'plate_penetration': sum('plate_penetration_mm' in s.support for s in strands),
           'anchored_strands': sum(any(s.support['anchored_ends']) for s in strands),
           'longest_bridges_mm': bridges[:10],
           'rejected_heights_mm': {'count': len(heights), 'min': heights[0] if heights else None,
                                   'max': heights[-1] if heights else None,
                                   'by_height': dict(Counter(heights).most_common(15))},
           'conventional': {'execution_id': conventional['execution_id'],
                            'admissible': check['admissible'],
                            'violations': len(check['violations']),
                            'violations_by_kind': dict(Counter(k for _, _, k in
                                                               check['violations'])),
                            'missing': len(check['missing'])}}
    # the same layers as bead_scheduling units
    started = time.perf_counter()
    geoms = [smodel.geometry.get(sid) or {'status': smodel.sections[sid].status, 'tried': []}
             for _, _, sid in smodel.steps]
    layers = [smodel.trial_layers[lid] for _, lid, _ in smodel.steps]
    units = bs.units_of([(0, layer, g) for layer, g in zip(layers, geoms)])
    bs.dependencies(units, model['low'], model['high'], smodel.settings, model['policy'])
    key = {}
    for u in units:
        if u.ok:
            _, lid, sid = smodel.steps[u.layer.index]
            key[u.id] = (lid, smodel.sections[sid].island_ids[u.island])
    theirs = {kind: {(key[p], key[u.id]) for u in units if u.ok
                     for p, (k, _) in u.parents.items() if k == kind and p in key}
              for kind in (bs.SUPPORT, bs.SHADOW)}
    mine = {kind: sg.unit_edges(smodel, (kind,)) for kind in (sg.SUPPORT, sg.SHADOW,
                                                               sg.ANCHOR)}
    reach = {}
    children = {}
    for a, b in theirs[bs.SUPPORT] | theirs[bs.SHADOW]:
        children.setdefault(a, set()).add(b)

    def reachable(a):
        if a not in reach:
            seen, stack = set(), [a]
            while stack:
                for nxt in children.get(stack.pop(), ()):
                    if nxt not in seen:
                        seen.add(nxt)
                        stack.append(nxt)
            reach[a] = seen
        return reach[a]
    support_all = mine[sg.SUPPORT] | mine[sg.ANCHOR]
    out['units'] = {
        'units': sum(u.ok for u in units), 'seconds': round(time.perf_counter() - started, 2),
        'bead_scheduling_support': len(theirs[bs.SUPPORT]),
        'bead_scheduling_shadow': len(theirs[bs.SHADOW]),
        'strand_support': len(mine[sg.SUPPORT]), 'strand_shadow': len(mine[sg.SHADOW]),
        'support_common': len(theirs[bs.SUPPORT] & mine[sg.SUPPORT]),
        'support_only_bead_scheduling': len(theirs[bs.SUPPORT] - mine[sg.SUPPORT]),
        'support_only_strands': len(mine[sg.SUPPORT] - theirs[bs.SUPPORT]),
        'strand_support_or_anchor_implied': sum(b in reachable(a) or (a, b) in
                                                theirs[bs.SUPPORT] for a, b in support_all),
        'strand_support_or_anchor': len(support_all),
        'strand_shadow_implied': sum(b in reachable(a) for a, b in mine[sg.SHADOW])}
    return graph, out


def orientation_part(smodel, evaluator, folder, label):
    started = time.perf_counter()
    found = sg.attach_orientations(smodel, evaluator)
    seconds = time.perf_counter() - started
    rows, nominal, any_feasible, tilt_map = [], Counter(), Counter(), Counter()
    kinds = {sid: 'SECTION' for sid in smodel.sections}
    kinds.update({iid: 'ISLAND' for iid in smodel.islands})
    by_height = []
    for entity, cands in found.items():
        kind = kinds.get(entity, 'STRAND')
        if kind == 'STRAND':
            continue
        nominal[(kind, cands[0].status, cands[0].reasons[:1] and cands[0].reasons[0])] += 1
        any_feasible[(kind, any(c.feasible for c in cands))] += 1
        for c in cands:
            tilt_map[(c.orientation.kind, c.tilt_map['status'])] += 1
        if kind == 'SECTION':
            by_height.append((cands[0].reference_height_mm, cands[0].orientation.tilt_deg,
                              cands[0].status, sum(c.feasible for c in cands), len(cands)))
        rows.append({'entity_id': entity, 'entity_kind': kind,
                     'candidates': [c.to_json() for c in cands]})
    jsonl(folder / f'orientations_{label}.jsonl.gz', rows)
    strands = [c for sid in smodel.order for c in found.get(sid, ())]
    ids = Counter(c.orientation.orientation_id for c in strands if c.feasible)
    return {'seconds': round(seconds, 2), 'evaluations': evaluator.evaluations,
            'nominal': {' / '.join(map(str, k)): v for k, v in sorted(nominal.items(),
                                                                       key=str)},
            'any_feasible': {f'{k[0]} {k[1]}': v for k, v in sorted(any_feasible.items(),
                                                                    key=str)},
            'tilt_map': {' / '.join(k): v for k, v in sorted(tilt_map.items())},
            'strand_candidates': len(strands), 'distinct_feasible_orientations': len(ids),
            'sections_by_height': [list(r) for r in sorted(by_height)[:: max(
                1, len(by_height) // 12)]]}


def sequence_part(model, mode, tilt, evaluator, folder):
    md = rps.prepare_mesh(model['prepared'].mesh)
    seq = rls.generate_sequence(md, model['name'], rls.SequenceParams(
        mode=mode, step_mm=model['policy'].step_mm, tilt_deg=tilt, direction_index=1))
    place = tr.ModelPlacement.from_mesh(md)
    layers = sg.layers_from_sequence(seq, place)
    vertices = place.model_to_plate(md.vertices)
    started = time.perf_counter()
    policy = model['prepared'].policy
    smodel = sg.build(vertices, np.asarray(md.faces), model['tolerance'],
                      [(0, layer, src) for layer, src in layers],
                      mesh_sha256=md.representation_sha256,
                      params=sg.DepositionParams(width_mm=model['settings'].width_mm,
                                                 cross_section=model['settings'].model),
                      settings=model['settings'],
                      normalizer=lambda: gp.RobustSectionNormalizer(policy),
                      sections=ss.SectionService(mode=gi.ROBUST, policy=policy))
    seconds = time.perf_counter() - started
    worst = 0.0
    for s in smodel.strands.values():
        worst = max(worst, float(np.abs(smodel.trial_layers[s.layer_id].upper
                                        .above(s.points)).max()))
    plane_error = max(float(np.abs(layer.upper.normal - ref.plane_normal).max())
                      for (layer, _), ref in zip(layers, seq.layers))
    out = {'mode': mode, 'tilt_deg': tilt, 'sequence_id': seq.sequence_id,
           'sequence_status': seq.status() if callable(getattr(seq, 'status', None)) else None,
           'layers': len(layers), 'build_seconds': round(seconds, 2),
           'tilts_deg': sorted({round(layer.upper.tilt_deg, 3) for layer, _ in layers})[:20],
           'plane_normal_max_error': plane_error, 'strand_off_plane_max_mm': worst,
           **totals(smodel)}
    if evaluator is not None:
        out['orientations'] = orientation_part(smodel, evaluator, folder, mode)
    return out


def m19_chain(evaluator, folder):
    """An M19 path across the knot of an M18 ridge (slope 0.1) at 60 mm: a chain of strands."""
    mesh = trimesh.creation.box((30.0, 30.0, 70.0))
    mesh.apply_translation((0.0, 0.0, 35.0))
    md = rps.prepare_mesh(mesh)
    seq = m18.build_sequence(md, m18.ProfileField((1.0, 0.0), (-15.0, 0.0, 15.0),
                                                  (-1.5, 0.0, -1.5)), spacing_mm=0.2)
    k = min(range(len(seq.layers)), key=lambda i: abs(seq.layers[i].offset_mm - 60.0))
    pp = dp.ProcessParams(nozzle_diameter_mm=0.4, extrusion_width_mm=0.4, layer_height_mm=0.2,
                          filament_diameter_mm=1.75, tip_clearance_mm=0.05)
    plan = npd.evaluate_plan(seq, md, pp, [npd.PathInput(
        'cross', k, ((-3.0, 8.0), (-1.0, 8.0), (3.0, 8.0)))])
    strands, chains = sg.strands_from_m19(plan)
    profiles = sg.spatial_orientations(strands, evaluator, chains)
    chain = profiles['chain:cross']
    record = {'layer': k, 'm19_plan_status': plan.summary.get('plan_status'),
              'strands': [s.to_json(geometry=True) for s in strands], 'chains': chains,
              'profile': {'variable_orientation': chain['variable_orientation'],
                          'stations': [{'station': st['station'], 'piece': st['piece'],
                                        'normal': st['normal'],
                                        'candidates': [c.to_json() for c in st['candidates']]}
                                       for st in chain['stations']],
                          'junctions': chain['junctions']}}
    dump(folder / 'm19_chain.json', record)
    j = chain['junctions'][0]
    return {'strands': len(strands), 'link': j.get('link'), 'kind': j['kind'],
            'normal_change_deg': j['normal_change_deg'],
            'shared_feasible_orientations': len(j['shared_feasible_orientations']),
            'extruding_transition': j['extruding_transition'],
            'stop_and_turn_s': (j.get('stop_and_turn') or {}).get('time_s'),
            'stations_feasible': [sum(c.feasible for c in st['candidates'])
                                  for st in chain['stations']],
            'tilt_map': [st['candidates'][0].tilt_map['status'] for st in chain['stations']]}


# ------------------------------------------------------------------ one model
def trial(path, out, profile, machine, settings, policy, evaluator, args):
    model = base.load(path, profile, machine, settings, policy)
    folder = out / path.stem
    folder.mkdir(parents=True, exist_ok=True)
    say(f'  {model["name"]}: {len(model["faces"])} lap, magasság '
        f'{model["samples"].height:.2f} mm')
    record = {'model': model['name'], 'file_sha256': model['sha256'],
              'height_mm': model['samples'].height, 'faces': int(len(model['faces']))}
    started = time.perf_counter()
    steps = [(0, layer, {'kind': 'PLANAR'})
             for layer in al.planar_layers(model['samples'].height, policy.step_mm)]
    smodel = strand_model(model, steps)
    dump_corrections(smodel, folder)
    record['planar'] = {'build_seconds': round(time.perf_counter() - started, 2),
                        **totals(smodel)}
    record['planar']['compared_with_slice_trial_02'] = compare(
        record['planar'], baseline_row(args.baseline, model['name']))
    say(f'    PLANAR: {record["planar"]["strands"]} szál, '
        f'{record["planar"]["build_seconds"]} s')
    jsonl(folder / 'ids_planar.jsonl.gz', [
        {'kind': 'REGION', **r.to_json()} for r in smodel.regions.values()] + [
        {'kind': 'LAYER', **r.to_json()} for r in smodel.layers.values()] + [
        {'kind': 'SECTION', **r.to_json()} for r in smodel.sections.values()] + [
        {'kind': 'ISLAND', **r.to_json()} for r in smodel.islands.values()])
    if model['name'] not in args.no_graph and path.stem not in args.no_graph:
        _, record['graph'] = graph_part(smodel, model)
        say(f'    gráf: {record["graph"]["summary"]}, {record["graph"]["seconds"]} s')
    record['orientations'] = orientation_part(smodel, evaluator, folder, 'planar')
    say(f'    orientációk: {record["orientations"]["seconds"]} s, '
        f'{record["orientations"]["nominal"]}')
    jsonl(folder / 'strands_planar.jsonl.gz', [smodel.strands[s].to_json()
                                               for s in smodel.order])
    if model['name'] in args.sequences or path.stem in args.sequences:
        record['sequences'] = []
        for mode, tilt in ((rls.S1_FIXED_TILT, 10.0), (rls.S2_VARIABLE_TILT, 10.0)):
            record['sequences'].append(sequence_part(model, mode, tilt, evaluator, folder))
            say(f'    {mode}: {record["sequences"][-1]["strands"]} szál')
    record['timings_s'] = {k: round(v, 2) for k, v in smodel.timings.items()}
    dump(folder / 'summary.json', record)
    return record


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('stl', nargs='+', type=Path)
    ap.add_argument('--run', default=None)
    ap.add_argument('--baseline', type=Path, default=BASELINE)
    ap.add_argument('--sequences', nargs='*', default=[], help='models with S1/S2 runs')
    ap.add_argument('--no-graph', nargs='*', default=[], help='models without the graph')
    ap.add_argument('--max-candidates', type=int, default=so.OrientationPolicy().max_candidates)
    args = ap.parse_args()
    profile = mp.load_active_profile()
    settings, policy = lt.PathSettings(), al.LayerPolicy(step_mm=0.2)
    machine = al.LayerMachine(profile, policy.tip_clearance_mm)
    tilt_map, why = so.load_tilt_map(profile)
    dynamics = mdyn.load_dynamics(profile)
    orientation_policy = so.OrientationPolicy(max_candidates=args.max_candidates)
    evaluator = so.PoseEvaluator(machine, tilt_map, orientation_policy, dynamics)
    out = ROOT / 'headless_results' / 'strand_01' / (
        args.run or datetime.now().strftime('trial_%Y%m%d_%H%M%S'))
    out.mkdir(parents=True, exist_ok=args.run is not None)
    say(f'futás: {out}')
    run = {'task': TASK, 'profile': profile.name, 'started': datetime.now().isoformat(),
           'path_settings': settings.to_json(), 'path_settings_sha256': settings.sha256(),
           'layer_policy': policy.to_json(), 'deposition': sg.DepositionParams().to_json(),
           'orientation_policy': orientation_policy.to_json(),
           'dynamics': dynamics.to_json(), 'dynamics_sha256': dynamics.sha256(),
           'tilt_map': tilt_map.to_json() if tilt_map else {'refused': why},
           'baseline': str(args.baseline.relative_to(ROOT)) if args.baseline.is_relative_to(
               ROOT) else str(args.baseline),
           'inputs': {}, 'errors': [], 'physical_status': sg.PHYSICAL_STATUS,
           'code': {name: mesh_identity.file_sha256(Path(m.__file__)) for name, m in (
               ('strand_graph', sg), ('strand_orientation', so), ('machine_dynamics', mdyn),
               ('layer_toolpath', lt), ('bead_scheduling', bs),
               ('strand_01_trial', sys.modules[__name__]))}}
    say('M19 lánc (gerinc, 60 mm)')
    run['m19_chain'] = m19_chain(evaluator, out)
    rows = []
    for k, path in enumerate(args.stl, 1):
        path = path.resolve()
        say(f'[{k}/{len(args.stl)}] {path.name}')
        run['inputs'][path.name] = mesh_identity.file_sha256(path)
        try:
            rows.append(trial(path, out, profile, machine, settings, policy, evaluator, args))
        except Exception as exc:
            run['errors'].append({'model': path.name, 'error': f'{type(exc).__name__}: {exc}'})
            traceback.print_exc()
        run['finished'] = datetime.now().isoformat()
        dump(out / 'run.json', run)
    say(f'kész: {len(rows)} modell, {len(run["errors"])} hiba')
    return 1 if run['errors'] else 0


if __name__ == '__main__':
    sys.exit(main())
