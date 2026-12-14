"""RUNTIME-LOG-01: what the runtime log says about a finished layer sequence (no Qt).

Every layer that is not GEOMETRY_OK is named with its reason; layers with the same reasons share
one entry. The text only repeats the verdicts of ``reference_layer_sequence`` and of the section
validity; it judges nothing itself.
"""
from core.slicing import reference_layer_sequence as rls
from core.slicing import section_corrections as sc

MAX_LISTED = 20             # entries of ``problems``
MAX_RANGES = 15             # '105–106, 240' in the message
MAX_PARTNERS = 5            # crossed layers named per layer
SECTION_REASONS = {'AMBIGUOUS_MATERIAL': 'nem egyértelmű, hol van anyag',
                   'WINDING_CONSENSUS': 'a körüljárási szabályok ellentmondanak egymásnak',
                   'INVALID_TOPOLOGY': 'hibás kontúr (például önmetsző vagy nyitott)',
                   'DEGENERATE': 'elfajult metszet', 'UNRESOLVED': 'nem dönthető el'}


def ranges(numbers):
    """``[1, 2, 3, 7]`` → ``'1–3, 7'``."""
    runs = []
    for n in sorted(numbers):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    text = [str(a) if a == b else f'{a}–{b}' for a, b in runs[:MAX_RANGES]]
    return ', '.join(text + (['…'] if len(runs) > MAX_RANGES else []))


def _pair_reason(pair, other):
    """Reason text of a pair that is not valid, seen from the layer whose neighbour is
    ``other``; None if it only repeats what the layer's own section already says."""
    neighbour = f'a szomszédos réteg ({other.index + 1}.)'
    if pair.status == rls.GEOMETRY_INVALID:
        what = ('felcserélődött a sorrendjük' if 'ORDER_REVERSED' in pair.flags
                else 'keresztezik egymást')
        return (f'a szomszédos réteggel ({other.index + 1}.) {what} '
                f'({pair.min_distance_mm:.3f} mm)')
    if 'ZERO_LOCAL_DISTANCE' in pair.flags:
        return f'a szomszédos réteggel ({other.index + 1}.) összeér'
    if 'DEGENERATE_SLICE' in other.warning_flags:
        return f'{neighbour} metszete hibás'
    if 'EMPTY_SLICE' in other.warning_flags:
        return f'{neighbour} metszete üres'
    return None


def reasons(sequence, layer, crossed=()):
    """Why ``layer`` is not GEOMETRY_OK, as short Hungarian texts."""
    out = []
    for flag in layer.warning_flags:
        if flag == 'EMPTY_SLICE':
            out.append('üres metszet')
        elif flag == 'DEGENERATE_SLICE':
            out.append(': '.join(['hibás metszet', *(
                ['; '.join(layer.slice_result.warnings)] if layer.slice_result.warnings
                else [])]))
        elif flag == 'TILT_ABOVE_PROFILE_MAX':
            out.append(f'a dőlés ({layer.tilt_deg:g}°) nagyobb a gépprofil határánál '
                       f'({sequence.max_tilt_deg:g}°)')
        elif flag == 'NONADJACENT_CROSSING':
            out.append(f'távolabbi réteget keresztez ({ranges(crossed)})')
        elif flag.startswith('SECTION_'):
            code = flag[len('SECTION_'):]
            out.append(f'elutasított metszet: {SECTION_REASONS.get(code, "")} ({code})')
        elif flag not in ('ADJACENT_PAIR_INVALID', 'ADJACENT_PAIR_UNRESOLVED'):
            out.append(flag)
    for pair in sequence.pairs[max(0, layer.index - 1):layer.index + 1]:
        if pair.status != rls.PAIR_VALID:
            other = pair.lower_index + pair.upper_index - layer.index
            text = _pair_reason(pair, sequence.layers[other])
            if text:
                out.append(text)
    return out or list(layer.warning_flags)


def tilt_text(sequence):
    """How far the ramp fitted to the model got; '' for any other sequence."""
    params = sequence.params
    if (params.mode != rls.S2_VARIABLE_TILT or params.s2_preset != 'model'
            or not sequence.layers):
        return ''
    reached = max(sequence.layers, key=lambda l: l.tilt_deg)        # the first of the steepest
    if reached.tilt_deg >= params.tilt_deg:
        return f'a dőlés a(z) {reached.index + 1}. rétegtől {params.tilt_deg:g}°'
    return f'a dőlés {reached.tilt_deg:.2f}°-ig jutott (cél: {params.tilt_deg:g}°)'


def repair_text(sequence):
    """What the automatic corrections did and what is left, for the line under the layers;
    '' if they are off. The counts: ``section_corrections.repair_counts``."""
    if not sequence.params.corrections.enabled or not sequence.layers:
        return ''
    n = sc.repair_counts(sequence)
    parts = [f'{n["contour_repairs"]} kontúrjavítás']
    if made := n['rebuilt_sections'] + n['reoriented_sections']:
        parts.append(f'{made} újraépített metszet')
    return ' · '.join(parts + [f'{n["unresolved_layers"]} ellenőrizetlen réteg'])


def start_fields(params, tilt_rate_deg=None):
    """Settings of a layer generation that starts now."""
    e = params.extrusion
    tilt = '' if params.mode == rls.S0_PLANAR_XY else f', dőlés {params.tilt_deg:g}°'
    if tilt_rate_deg is not None:
        tilt += f' (a modellhez igazítva, rétegenként legfeljebb {tilt_rate_deg:.3g}°)'
    return {'message': f'Szeletelés indul: {params.mode}, lépésköz {params.step_mm:g} mm{tilt}',
            'settings': {**params.canonical(), 'extrusion_width_mm': e.extrusion_width_mm,
                         'layer_height_mm': e.layer_height_mm,
                         'max_overhang_ratio': e.max_overhang_ratio}}


def result_fields(sequence, seconds):
    """Outcome of a finished or cancelled generation."""
    bad = [l for l in sequence.layers if l.geometric_status == rls.GEOMETRY_INVALID]
    open_ = [l for l in sequence.layers
             if l.geometric_status not in (rls.GEOMETRY_OK, rls.GEOMETRY_INVALID)]
    crossed = {}
    for a, b, _ in sequence.nonadjacent_violations:
        for one, other in ((a, b), (b, a)):
            known = crossed.setdefault(one, [])
            if len(known) < MAX_PARTNERS:
                known.append(other + 1)
    n = len(sequence.layers)
    texts = [f'{len(group)} {name} ({ranges(l.index + 1 for l in group)})'
             for group, name in ((bad, 'hibás'), (open_, 'nem ellenőrizhető')) if group]
    message = (f'Szeletelés {"megszakítva" if sequence.cancelled else "kész"}: {n} réteg, '
               f'{seconds:.1f} s; ' + ('; '.join(texts) or (
                   'nincs hibás réteg' if n else 'nem keletkezett réteg')))
    if tilt := tilt_text(sequence):
        message += f'; {tilt}'
    corrections = {}
    if sequence.params.corrections.enabled:                  # ADAPT-01: shown nowhere else
        records = sc.records(sequence)
        corrections = {'section_corrections': {**sc.summary(sequence), 'records': records}}
        for kind, name in ((sc.SMALL_OVERLAP_UNION, 'önátfedés egyesítve'),
                           (sc.COPLANAR_RESAMPLING, 'vágósík áthelyezve'),
                           (sc.CONTOUR_GRAPH_REBUILD, 'kontúrgráf újraépítve'),
                           (sc.ORIENTATION_RETRY, 'háromszögirány helyreállítva'),
                           (sc.LOCAL_CONTOUR_REPAIR, 'kontúr helyben javítva')):
            at = [r['layer'] for r in records
                  if (r['correction'], r['status']) == (kind, sc.ACCEPTED)]
            if at:
                message += f'; {name}: {len(at)} réteg ({ranges(at)})'
        if n:
            message += f'; összesen: {n} réteg · {repair_text(sequence)}'
    groups = {}
    for l in sorted(bad + open_, key=lambda l: l.index):
        why = tuple(reasons(sequence, l, crossed.get(l.index, ())))
        groups.setdefault((l.geometric_status, why), []).append(l)
    listed = list(groups.items())[:MAX_LISTED]
    problems = len(bad) + len(open_)
    return {'message': message, 'sequence_id': sequence.sequence_id,
            'status': sequence.status(), 'complete': sequence.complete,
            'seconds': round(seconds, 3), 'check_seconds': round(sequence.validation_s, 3),
            'layers': n, 'layers_ok': n - problems, 'layers_invalid': len(bad),
            'layers_unresolved': len(open_),
            'problems': [{'layers': ranges(l.index + 1 for l in group), 'status': status,
                          'z_mm': [round(float(l.z_level_mm), 3) for l in (group[0], group[-1])],
                          'reasons': list(why)} for (status, why), group in listed],
            'problem_layers_not_listed': problems - sum(len(g) for _, g in listed),
            **corrections}
