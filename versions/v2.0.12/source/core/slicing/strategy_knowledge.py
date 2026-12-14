"""SLICE-TRIAL-01: the slicing strategies of a model as observations of the geometry knowledge store.

``observations`` turns what ``scripts/slice_trial_01_toolpaths.py`` wrote about a model into
observations: how the layers were planned, every plan of the region search, also the refused ones
with the reason and the conditions, the toolpaths that were made and read back, and the sections
that could not be resolved. ``collect`` adds them, all or nothing. A strategy that was accepted
is still only computed: physical status NOT_QUALIFIED.
"""
from __future__ import annotations

import json

from . import adaptive_layers as al
from . import layer_toolpath as lt
from . import region_slicing as rs

TASK = 'SLICE-TRIAL-01'
ACCEPTED, REJECTED, FEASIBLE = 'STRATEGY_ACCEPTED', 'STRATEGY_REJECTED', 'STRATEGY_FEASIBLE'
LEANS, LEVEL, UNRESOLVED = 'LAYERS_LEAN', 'LAYERS_STAY_LEVEL', 'SECTION_UNRESOLVED'
KINDS = {'layer_policy': al.VERSION + '_POLICY', 'path_settings': lt.VERSION + '_SETTINGS',
         'region_policy': rs.VERSION + '_POLICY'}

RULES = [
    {'rule': al.VERSION, 'level': 'model', 'action': 'PLAN_LAYERS',
     'defect': 'none: undersides that a level layer cannot carry',
     'detection': 'surface samples that overhang more than support_angle_deg against the layer '
                  'that reaches them',
     'accept_if': ['leaning saves at least min_gain of the overhang', 'the machine allows every '
                   'plane where it has material', 'the deposited part does not tip over',
                   'no plane dips into deposited material'],
     'reject_if': ['thickness outside min_gap_ratio … 2 − min_gap_ratio of the step'],
     'tolerance': 'parameter set', 'deviation_bound_mm': '0 (the model is not changed)',
     'topology': 'unchanged'},
    {'rule': lt.VERSION, 'level': 'model', 'action': 'MAKE_TOOLPATH',
     'defect': 'none', 'detection': 'validated section, half-width inset and hole-aware infill of '
                                    'every layer, judged in build order',
     'accept_if': ['the whole volume is covered', 'nothing hangs', 'the machine reaches every '
                   'layer and every transition', 'clear of everything deposited before'],
     'reject_if': ['UNRESOLVED_SECTIONS', rs.COVERAGE, 'FEATURES_THINNER_THAN_THE_BEAD',
                   rs.THICKNESS, 'SUPPORT_NEEDED', 'MACHINE', 'TRANSITION', 'UNSTABLE'],
     'tolerance': 'raster of cell_mm (parameter set)',
     'deviation_bound_mm': '0.2 of a layer when a section is cut elsewhere (recorded)',
     'topology': 'unchanged'},
    {'rule': rs.VERSION, 'level': 'model', 'action': 'DECOMPOSE',
     'defect': 'none: islands that are far apart or want different directions',
     'detection': 'connected material between reference planes where islands split or merge',
     'accept_if': ['cheapest feasible plan of a bounded beam search'],
     'reject_if': [rs.COVERAGE, rs.INTERFACE, rs.THICKNESS, rs.DEPOSITED, rs.OWN_MATERIAL,
                   rs.ORDER, rs.NO_SEPARATION],
     'tolerance': 'cells of the grid (parameter set)',
     'deviation_bound_mm': '0 (the model is not changed)', 'topology': 'unchanged'}]


def knowledge_records():
    return json.loads(json.dumps(RULES))


def verified(result):
    """Was this toolpath read back and found to be what was computed?"""
    v = result.get('verification')
    return bool(v and v['rows'] == v['rows_expected'] > 0 and not v['problems']
                and abs(v['filament_end_mm'] - v['filament_expected_mm'])
                <= 1e-4 * max(v['filament_expected_mm'], 1.0)
                and v['beads_checked'] and v['poses_checked']
                and v['largest_distance_from_the_tip_plane_mm'] < 1e-3)


def observations(plan, results, run):
    """``plan``: terv.json; ``results``: the osszefoglalo.json of the ways; ``run``: run.json."""
    geometry = plan['geometry']
    base = {'model': plan['model'], 'model_file_sha256': plan['model_file_sha256'],
            'original_geometry_sha256': plan['original_geometry_sha256'],
            'prepared_geometry_sha256': geometry['prepared_geometry_sha256'],
            'mode': geometry['mode']}
    where = {'profile': run['profile'],
             'orientation_matrix': plan['orientation']['matrix']}
    out = []

    def add(outcome, rule, policy, evidence, **more):
        out.append(dict(base, outcome=outcome, rule_id=rule, policy_sha256=policy,
                        evidence={**evidence, 'conditions': where}, **more))
    layers = plan['adaptive']
    add(LEANS if layers['leans'] else LEVEL, al.VERSION, run['layer_policy_sha256'],
        {'kind': 'layer_plan', **{k: v for k, v in layers.items()
                                  if k not in ('policy', 'policy_sha256', 'refusals')},
         'refusals': len(layers['refusals'])})
    regions = plan.get('regions')
    for entry in (regions or {}).get('log', []):
        if entry['op'] in (rs.KEEP, rs.BACKTRACK) and entry['level']:
            continue                                        # no new plan
        add(FEASIBLE if entry['feasible'] else REJECTED, rs.VERSION, regions['policy_sha256'],
            {'kind': 'region_plan', 'cell_mm': regions['cell_mm'],
             'layer_policy_sha256': run['layer_policy_sha256'], **entry})
    for result in results:
        tried = next((t for t in (regions or {}).get('tried', [])
                      if t['folder'] == result['folder']), None)
        if verified(result):
            add(ACCEPTED if result['accepted'] else REJECTED, lt.VERSION,
                run['path_settings_sha256'],
                {'kind': 'toolpath', 'way': result['way'], 'reasons': result['reasons'],
                 'layer_policy_sha256': run['layer_policy_sha256'], 'summary': result['summary'],
                 'support_places': result['support_places'][:50],
                 'worse_than_level': tried and tried['worse_than_level'],
                 'operations': tried and tried['plan']['operations'],
                 'verification': result['verification']})
        for u in result['unresolved']:
            add(UNRESOLVED, lt.VERSION, run['path_settings_sha256'],
                {'kind': 'toolpath_section', 'way': result['way'], 'codes': u['codes'],
                 'box': u['box'], 'region': u['region'],
                 'layer_policy_sha256': run['layer_policy_sha256']},
                layer=u['layer'], slice_z_mm=float(u['height_mm']))
    return out


def collect(store, plan, results, run, *, source_ref, tool=None):
    """Add what is known about one model, all or nothing."""
    items = observations(plan, results, run)
    with store.transaction():
        rules = store.register_rules(knowledge_records(), TASK)
        for name in ('layer_policy', 'path_settings'):
            store.register_parameters(KINDS[name], run[name],
                                      expected_sha256=run[name + '_sha256'])
        if plan.get('regions'):
            store.register_parameters(KINDS['region_policy'], plan['regions']['policy'],
                                      expected_sha256=plan['regions']['policy_sha256'])
        collection = store.collection(task=TASK, source_ref=source_ref, tool=tool,
                                      code=run['code'])
        new = sum(store.add_observation(task=TASK, source_ref=source_ref,
                                        collection_id=collection, **item) for item in items)
    return {'rules': rules, 'collection_id': collection, 'observations': len(items),
            'observations_added': new, 'observations_already_known': len(items) - new}
