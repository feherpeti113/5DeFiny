"""RUNTIME-LOG-02: what the runtime log says about a finished headless run (no Qt).

The counts come from the summary the run wrote. Every point has exactly one status there, so the
four groups add up to all points; a status not listed here is never called good.
"""
import json
from collections import Counter
from pathlib import Path

SUMMARIES = {'calibration': 'calibration_headless_summary.json',
             'generate': 'fiveaxis_mesh_generated_summary.json',
             'stl': 'fiveaxis_mesh_generated_summary.json',
             'replay': 'fiveaxis_headless_overall.json'}
GROUPS = {
    'good': ('VALID', 'KINEMATIC_OK', 'STL_TIP_CLEAR_APPROX'),
    'unreachable': ('OUT_OF_LIMITS', 'UNREACHABLE', 'TARGET_MISMATCH',      # fiveaxis_headless
                    'ACTUATOR_LIMIT', 'WORKSPACE_LIMIT',                    # calibration_sweep
                    'SURFACE_INACCESSIBLE', 'TILT_OUT_OF_LIMITS'),    # sphere_fast_calibration
    'colliding': ('COLLISION', 'STL_TIP_INTERFERENCE_APPROX')}
_GROUP_OF = {status: group for group, statuses in GROUPS.items() for status in statuses}


def point_counts(statuses):
    """Points per group of ``{status: points}``."""
    out = Counter(dict.fromkeys((*GROUPS, 'undecided'), 0))
    for status, n in statuses.items():
        out[_GROUP_OF.get(status, 'undecided')] += n
    return {'points': sum(out.values()), **out}


def counts_text(counts, collision_checked):
    """``'400 pont: 250 jó, 143 elérhetetlen, 7 ütközik'``; a point is called good only if its
    collision was checked as well."""
    texts = [f'{counts["good"]} {"jó" if collision_checked else "elérhető"}',
             f'{counts["unreachable"]} elérhetetlen']
    if collision_checked or counts['colliding']:
        texts.append(f'{counts["colliding"]} ütközik')
    if counts['undecided']:
        texts.append(f'{counts["undecided"]} nem dönthető el')
    return (f'{counts["points"]} pont: ' + ', '.join(texts)
            + ('' if collision_checked else ' (a gép ütközését nem vizsgálta)'))


def result_fields(mode, label, out):
    """Outcome of the successful run ``mode`` in the folder ``out``."""
    summary = json.loads((Path(out) / SUMMARIES[mode]).read_text(encoding='utf-8'))
    runs = summary['runs'] if mode == 'replay' else [summary]
    statuses = Counter()
    for run in runs:
        statuses.update(run['status_counts'])
    counts = point_counts(statuses)
    checked = summary['mode' if mode == 'replay' else 'collision_mode'] == 'pose'
    stl = runs[0].get('stl') if runs else None
    fields = {**counts, 'status_counts': dict(sorted(statuses.items())),
              'collision_checked': checked}
    if stl:
        fields.update(model=Path(stl).name, clearance_mm=runs[0].get('stl_clearance_mm'),
                      geometry_mode=(runs[0].get('geometry_preparation') or {}).get(
                          'geometry_mode', 'legacy'))
    return {'message': f'{label} kész: ' + (f'{Path(stl).name}, ' if stl else '')
                       + counts_text(counts, checked), **fields}
