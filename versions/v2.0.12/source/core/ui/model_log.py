"""RUNTIME-LOG-02: what the runtime log says about a loaded model (no Qt).

The text only repeats the record of the geometry preparation; it judges nothing itself.
"""
from collections import Counter
from pathlib import Path

# rules of core.slicing.geometry_normalization: (done, what could not be repaired)
REPAIRS = {
    'EXACT_DUPLICATE_VERTEX_V1': ('azonos csúcs összevonva', 'azonos csúcs'),
    'NEAR_DUPLICATE_VERTEX_WELD_V1': ('közeli csúcscsoport összevonva', 'közeli csúcscsoport'),
    'COLLAPSED_FACE_V1': ('összeesett háromszög törölve', 'összeesett háromszög'),
    'DANGLING_FLAP_FACE_V1': ('kilógó háromszög törölve', 'él kettőnél több háromszöggel')}


def file_facts(path):
    """Size of an STL file and the triangles in it (binary or ASCII, decided as ``load_stl``
    does); {} if it cannot be read."""
    try:
        with Path(path).open('rb') as source:
            head = source.read(84)
            size = source.seek(0, 2)
            count = int.from_bytes(head[80:84], 'little')
            if len(head) < 84 or size != 84 + 50 * count:
                source.seek(0)
                count = source.read().lower().count(b'endfacet')
    except OSError:
        return {}
    return {'file_bytes': size, 'file_triangles': count}


def size_text(size_mm):
    return ' × '.join(f'{v:.1f}' for v in size_mm) + ' mm'


def repairs(mesh, preparation, facts):
    """What the load and the geometry preparation changed (``done``), gave back
    (``discarded``) and could not repair (``not_repaired``), as short Hungarian texts."""
    out = {'done': [], 'discarded': [], 'not_repaired': []}
    original = mesh if preparation is None else preparation.original
    left_out = facts.get('file_triangles', 0) - len(original.faces)
    if left_out > 0:                                    # core.mesh_io.load_stl, every mode
        out['done'].append(f'{left_out} nulla területű vagy ismétlődő háromszög törölve')
    if preparation is None:
        return out
    record = preparation.record.get('preprocess') or preparation.record
    steps = (record.get('mesh_normalization') or {}).get('repairs') or []
    target = out['discarded' if preparation.decision == 'REJECTED' else 'done']
    for rule, n in Counter(s['rule'] for s in steps if s['status'] == 'APPLIED').items():
        target.append(f'{n} {REPAIRS.get(rule, (rule,))[0]}')
    for (rule, reason), n in Counter((s['rule'], s.get('reason')) for s in steps
                                     if s['status'] == 'REJECTED').items():
        out['not_repaired'].append(f'{n} {REPAIRS.get(rule, (rule,))[-1]} ({reason})')
    return out


def _repair_text(mode, repaired, deviation_mm, violations):
    texts = []
    if repaired['done']:
        texts.append('javítva: ' + ', '.join(repaired['done'])
                     + (f' (eltérés ≤ {deviation_mm:.3g} mm)' if deviation_mm else ''))
    if repaired['discarded']:
        texts.append('javítás elvetve, az eredeti háló maradt: '
                     + ', '.join(map(str, violations or repaired['discarded'])))
    if repaired['not_repaired']:
        texts.append('nem javítható: ' + ', '.join(repaired['not_repaired']))
    return '; '.join(texts) or ('nem javított rajta (eredeti mód)' if mode == 'legacy'
                                else 'nem kellett javítani')


def loaded_fields(name, mesh, preparation, facts):
    """One loaded model (at scale 1); the caller adds the times."""
    mode = 'legacy' if preparation is None else preparation.mode
    size = [round(float(v), 3) for v in mesh.extents]
    repaired = repairs(mesh, preparation, facts)
    record = {} if preparation is None else preparation.record
    deviation = record.get('max_mesh_deviation_mm') or 0.0
    violations = (record.get('preprocess') or {}).get('violations')
    return {'message': f'STL betöltve: {name}, {size_text(size)}, {len(mesh.faces)} háromszög; '
                       + _repair_text(mode, repaired, deviation, violations),
            'model': name, 'geometry_mode': mode, 'size_mm': size, 'scale': 1.0, **facts,
            'repairs': {k: v for k, v in repaired.items() if v},
            'max_deviation_mm': deviation}
