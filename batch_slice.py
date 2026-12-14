#!/usr/bin/env python3
"""FiveAxis v2.0.12: sequential STL geometry slicing, not machine qualification.
Run from the repository root with .venv-dev/bin/python -I -B batch_slice.py.
Without positional paths, process the STL files directly in stl/ (if there is none: those in the
repository root, the former place), ordered by name without case.
"""
import argparse
import csv
import gc
import gzip
import hashlib
import json
import math
import shutil
import sqlite3
import sys
import tempfile
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('stl', nargs='*', type=Path, help='optional individual STL paths')
    ap.add_argument('--layer-height', type=float, default=0.2)
    ap.add_argument('--line-width', type=float, default=0.4)
    ap.add_argument('--infill', type=float, default=20.0)
    ap.add_argument('--save-paths', action='store_true', help='also export full point CSV.gz (can be large)')
    ap.add_argument('--normalize-geometry', action='store_true',
                    help='opt-in GEOMETRY-REPAIR-01 mesh + section normalization; every repair, '
                         'rejection and identity is written to <model>/normalization.json')
    ap.add_argument('--robust-geometry', action='store_true',
                    help='opt-in GEOMETRY-REPAIR-02 shared preprocessing: coordinate validation, the '
                         'GEOMETRY-REPAIR-01 rules under a topology certificate and a deviation audit, '
                         'winding consensus audit and planar arrangement of failed sections; written to '
                         '<model>/geometry_preprocess.json (exclusive with --normalize-geometry)')
    ap.add_argument('--geometry-mode', choices=('legacy', 'normalized', 'robust'), default=None,
                    help='GEOMETRY-INTEGRATION-01 geometry mode: legacy (default; unchanged output), '
                         'normalized (= --normalize-geometry), robust (= --robust-geometry); normalized '
                         'and robust add the unified section validity (<model>/section_validity.json and '
                         'the section_* columns)')
    ap.add_argument('--knowledge-store', type=Path, default=None,
                    help='explicit knowledge collection: append the geometry observations of every '
                         'prepared or refused model (with provenance, without duplicates) to this '
                         'GeometryKnowledgeStore (SQLite schema 2; never the learning database)')
    ap.add_argument('--perimeter-normalization', action='store_true',
                    help='opt-in PERIMETER-ROBUSTNESS-01: perimeter insets rejected only for edges below '
                         'the contour tolerance are normalized under a certificate; every event and every '
                         'topology change of the inset is written to <model>/perimeter_normalization.json')
    ap.add_argument('--out-root', type=Path, default=None,
                    help='parent of the run folder (default: headless_results/batch_slice)')
    args = ap.parse_args()
    if args.normalize_geometry and args.robust_geometry:
        ap.error('--normalize-geometry and --robust-geometry are exclusive')
    alias = 'normalized' if args.normalize_geometry else 'robust' if args.robust_geometry else None
    if alias is not None and args.geometry_mode not in (None, alias):
        ap.error(f'--geometry-mode {args.geometry_mode} contradicts the {alias} alias flag')
    mode = args.geometry_mode or alias or 'legacy'
    args.normalize_geometry, args.robust_geometry = mode == 'normalized', mode == 'robust'
    h, w, infill = args.layer_height, args.line_width, args.infill
    if not all(map(math.isfinite, (h, w, infill))) or not (0 < h <= w and 0 <= infill <= 100):
        ap.error('Require finite 0 < layer-height <= line-width and 0 <= infill <= 100')
    root = Path.cwd().resolve()
    active = root / 'versions/v2.0.12/source'
    if not (active / 'core/slicer.py').is_file():
        ap.error('Run from the FiveAxis-Slicer repository root with v2.0.12 source present')
    sys.path.insert(0, str(active))
    from core import model_errors, slicer
    from core.mesh_io import load_stl
    from core.model_files import discover_models
    from core.path import export_csv
    from core.slicing import extrusion_math as em
    from core.slicing.section_service import SectionService
    if active not in Path(slicer.__file__).resolve().parents:
        raise RuntimeError('Unexpected slicer source origin')
    paths = args.stl or discover_models(root)
    paths = list(dict.fromkeys(p.resolve() for p in paths))
    if not paths:
        ap.error('No STL files found in stl/ or in the repository root')
    out_root = root / 'headless_results' / 'batch_slice' if args.out_root is None else args.out_root.resolve()
    out = out_root / datetime.now().strftime('run_%Y%m%d_%H%M%S_%f')
    out.mkdir(parents=True, exist_ok=False)
    settings = dict(layer_height=h, line_width=w, infill=infill, filament_diameter=1.75,
                    include_travel=True, tool_tilt_deg=0.0,
                    cross_section_model=em.ROUNDED_RECTANGULAR_V1,
                    perimeter_placement=slicer.PERIMETER_HALF_WIDTH_INSET)
    metadata = {'contract': 'BATCH_SLICE_GEOMETRY_V1', 'source': str(slicer.__file__),
                'slicer_sha256': digest(Path(slicer.__file__)), 'settings': settings,
                'machine_validation': 'NOT_RUN', 'physical_qualification': 'NOT_QUALIFIED',
                'learning_db_write': False, 'first_layer_infill_percent': slicer.FIRST_LAYER_INFILL_PERCENT,
                'path_step_mm': slicer.PATH_FOLLOW_STEP_MM}
    policy = None
    if args.normalize_geometry:
        from core.slicing import geometry_normalization as gn
        policy = gn.NormalizationPolicy()
        metadata['geometry_normalization'] = {'policy': policy.to_json(), 'policy_sha256': policy.sha256(),
                                              'rules': gn.knowledge_records()}
    robust = None
    if args.robust_geometry:
        from core.slicing import geometry_preprocess as gp
        robust = gp.RobustnessPolicy()
        metadata['geometry_preprocess'] = {'policy': robust.to_json(), 'policy_sha256': robust.sha256(),
                                           'rules': gp.knowledge_records()}
    pn = None
    if args.perimeter_normalization:
        from core.slicing import perimeter_normalization as pn
        perimeter_policy = pn.PerimeterNormalizationPolicy()
        metadata['perimeter_normalization'] = {'policy': perimeter_policy.to_json(),
                                               'policy_sha256': perimeter_policy.sha256(),
                                               'rules': pn.knowledge_records()}
    gi = store = None
    if mode != 'legacy' or args.knowledge_store is not None:
        from core.slicing import geometry_integration as gi
        from core.slicing.planar_contours import ContourTopologyError
        metadata['geometry_mode'] = mode
        metadata['geometry_integration'] = {'version': gi.VERSION,
                                            'module_sha256': gi.module_sha256(),
                                            'section_validity_rule': gi.RULE}
    if args.knowledge_store is not None:
        from core.slicing import geometry_knowledge as gk
        store = gk.GeometryKnowledgeStore(args.knowledge_store)
        metadata['knowledge_store'] = str(args.knowledge_store.resolve())
    write_json(out / 'run.json', metadata)
    fields = ['model', 'stl_sha256', 'status', 'faces', 'layers', 'segments', 'points',
              'perimeter_mm', 'infill_mm', 'travel_mm', 'filament_mm', 'volume_mm3',
              'slice_seconds', 'error']
    if policy is not None:
        fields += ['normalization_changed', 'mesh_repairs_applied', 'mesh_repairs_rejected',
                   'section_events_accepted', 'section_events_rejected', 'max_deviation_mm',
                   'original_geometry_sha256', 'normalized_geometry_sha256']
    if robust is not None:
        fields += ['preprocess_decision', 'preprocess_violations', 'mesh_repairs_applied',
                   'section_events_accepted', 'section_events_rejected', 'winding_audit_failed',
                   'arrangement_reconstructed', 'arrangement_rejected', 'max_mesh_deviation_mm',
                   'max_section_deviation_mm', 'error_codes', 'original_geometry_sha256',
                   'prepared_geometry_sha256']
    if mode != 'legacy':
        fields += ['geometry_mode', 'section_validity', 'section_reason', 'section_layer',
                   'section_codes']
    if gi is not None:                # GEOMETRY-CLOSEOUT-02: core.model_errors category
        fields += ['error_category']
    if store is not None:
        fields += ['knowledge_error']
    if pn is not None:
        fields += ['perimeter_sections_normalized', 'perimeter_vertices_removed',
                   'perimeter_max_deviation_mm', 'perimeter_sections_rejected',
                   'perimeter_vanished_islands', 'perimeter_topology_changes']
    failed = storage_failed = 0
    with (out / 'models.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for i, path in enumerate(paths, 1):
            target = out / f'{i:03d}_{path.stem}'
            target.mkdir()
            row = {'model': str(path), 'status': 'ERROR'}
            segs = mesh = None
            mesh_record = normalizer = diagnostics = pre_record = None
            preparation = error = validity = perimeter = sections = None
            try:
                print(f'[{i}/{len(paths)}] {path.name}', flush=True)
                if path.suffix.lower() != '.stl':
                    raise model_errors.ModelInputError('UNSUPPORTED_FILE_TYPE', 'Not an STL file')
                if not path.is_file():
                    raise FileNotFoundError('Not an existing STL file')
                row['stl_sha256'] = digest(path)
                mesh = load_stl(path)
                row['faces'] = len(mesh.faces)
                extra = {}
                if gi is not None:          # GEOMETRY-INTEGRATION-01: the shared mode API
                    preparation = gi.prepare(mesh, mode, source={'file': path.name,
                                                                 'file_sha256': row['stl_sha256']},
                                             policy=policy if mode == 'normalized' else robust)
                    mesh = preparation.mesh
                    extra = preparation.planar_kwargs()
                    normalizer = extra.get('section_normalization')
                    if mode == 'normalized':
                        mesh_record = preparation.record['mesh_normalization']
                    elif mode == 'robust':
                        pre_record = preparation.record['preprocess']
                if pn is not None:
                    perimeter = pn.PerimeterNormalizer(perimeter_policy)
                    extra = {**extra, 'perimeter_normalization': perimeter}
                t = time.perf_counter()
                # ADAPT-01.5: automatic, only for sections the slicer rejects
                sections = (SectionService() if preparation is None
                            else preparation.section_service())
                segs = slicer.generate_planar_segments(mesh, **settings, **extra,
                                                       section_service=sections)
                row['slice_seconds'] = round(time.perf_counter() - t, 3)
                if not segs or not any(s.extruding and len(s.points) > 1 for s in segs):
                    raise model_errors.ModelGeometryError('NO_EXTRUDING_SEGMENTS',
                                                          'No extruding segments generated')
                cols = ['perimeter_mm', 'infill_mm', 'travel_mm', 'filament_mm', 'volume_mm3', 'segments', 'points']
                layers = defaultdict(lambda: dict.fromkeys(cols, 0))
                a_fil = em.filament_area_mm2(1.75)
                for s in segs:
                    r = layers[int(s.layer_id)]
                    r['segments'] += 1
                    r['points'] += len(s.points)
                    kind = {'PERIMETER':'perimeter_mm','INFILL':'infill_mm','TRAVEL':'travel_mm'}.get(s.motion_type)
                    if kind is None:
                        raise ValueError(f'Unexpected motion type: {s.motion_type}')
                    ps = s.points
                    r[kind] += math.fsum(math.dist((a.x,a.y,a.z),(b.x,b.y,b.z)) for a,b in zip(ps, ps[1:]))
                    if s.extruding and len(ps)>1:
                        de = ps[-1].e - ps[0].e
                        if not math.isfinite(de) or de < 0:
                            raise ValueError('Invalid extrusion delta')
                        r['filament_mm'] += de
                        r['volume_mm3'] += de*a_fil
                row.update({k: sum(r[k] for r in layers.values()) for k in cols})
                row['layers'] = len(layers)
                with (target / 'layers.csv').open('w', newline='', encoding='utf-8') as lf:
                    lw = csv.DictWriter(lf, fieldnames=['layer_id']+cols)
                    lw.writeheader()
                    for lid, r in sorted(layers.items()):
                        lw.writerow({'layer_id':lid, **r})
                if args.save_paths:
                    with tempfile.TemporaryDirectory() as tmp:
                        raw = Path(tmp)/'toolpath.csv'
                        export_csv(segs, raw)
                        with raw.open('rb') as src, (target/'toolpath.csv.gz').open('wb') as dst:
                            with gzip.GzipFile(filename='', fileobj=dst, mode='wb', compresslevel=6, mtime=0) as gz:
                                shutil.copyfileobj(src,gz,1024*1024)
                row['status'] = 'SLICED_GEOMETRY_ONLY'
            except Exception as exc:
                error = exc
                row['error'] = f'{type(exc).__name__}: {exc}'
                diagnostics = getattr(exc, 'diagnostics', None)
                if not isinstance(diagnostics, list):     # a typed geometry refusal names its codes
                    diagnostics = [{'code': c} for c in model_errors.geometry_codes(exc)] or None
                if robust is not None and pre_record is None:
                    pre_record = getattr(exc, 'record', None)      # GeometryPreprocessError
                failed += 1
            if sections is not None and sections.log:      # internal evidence, refused ones too
                write_json(target / 'section_corrections.json', sections.log)
            category = None if error is None else model_errors.category(error)
            if gi is not None:
                row['error_category'] = category or ''
            if mesh_record is not None:
                section = normalizer.to_json()
                mesh_counts = [c for c in mesh_record['counts'].values()]
                section_counts = [c for c in section['counts'].values()]
                row.update({
                    'normalization_changed': mesh_record['changed'] or bool(section['events']),
                    'mesh_repairs_applied': sum(c.get('APPLIED', 0) for c in mesh_counts),
                    'mesh_repairs_rejected': sum(c.get('REJECTED', 0) for c in mesh_counts),
                    'section_events_accepted': sum(c.get('ACCEPTED', 0) for c in section_counts),
                    'section_events_rejected': sum(c.get('LAYER_REJECTED', 0) for c in section_counts),
                    'max_deviation_mm': max(mesh_record['max_deviation_mm'],
                                            section['max_accepted_deviation_mm']),
                    'original_geometry_sha256': mesh_record['original']['geometry_sha256'],
                    'normalized_geometry_sha256': mesh_record['normalized']['geometry_sha256']})
                write_json(target/'normalization.json', {
                    'mesh': mesh_record, 'section': section, 'status': row['status'],
                    'error': row.get('error'),
                    'error_diagnostics': None if diagnostics is None else [
                        {k: v for k, v in d.items() if k != 'degrees'} for d in diagnostics]})
            if pre_record is not None:
                section = None if normalizer is None else normalizer.to_json()
                mesh_counts = list(pre_record.get('mesh_normalization', {}).get('counts', {}).values())
                inner = {} if section is None else section['section_normalization']['counts']
                arrangement = {} if section is None else section['arrangement']['counts']
                accepted = {'failed_sections', 'attempted', 'not_eligible', 'CONSISTENT', 'RECONSTRUCTED'}
                row.update({
                    'preprocess_decision': pre_record.get('decision', pre_record.get('status')),
                    'preprocess_violations': ';'.join(pre_record.get('violations', [])
                                                      or pre_record['validation'].get('codes', [])),
                    'mesh_repairs_applied': sum(c.get('APPLIED', 0) for c in mesh_counts),
                    'section_events_accepted': sum(c.get('ACCEPTED', 0) for c in inner.values()),
                    'section_events_rejected': sum(c.get('LAYER_REJECTED', 0) for c in inner.values()),
                    'winding_audit_failed': 0 if section is None else section['winding_consensus_audit']['failed'],
                    'arrangement_reconstructed': arrangement.get('RECONSTRUCTED', 0),
                    'arrangement_rejected': sum(v for k, v in arrangement.items() if k not in accepted),
                    'max_mesh_deviation_mm': pre_record.get('max_mesh_deviation_mm', 0.0),
                    'max_section_deviation_mm': 0.0 if section is None else section['max_accepted_deviation_mm'],
                    'error_codes': ';'.join(sorted({d['code'] for d in diagnostics or ()})),
                    'original_geometry_sha256': pre_record.get('original', {}).get('geometry_sha256'),
                    'prepared_geometry_sha256': pre_record.get('prepared', {}).get('geometry_sha256')})
                write_json(target/'geometry_preprocess.json', {
                    'preprocess': pre_record, 'section': section, 'status': row['status'],
                    'error': row.get('error'),
                    'error_diagnostics': None if diagnostics is None else [
                        {k: v for k, v in d.items() if k != 'degrees'} for d in diagnostics]})
            if perimeter is not None:     # PERIMETER-ROBUSTNESS-01
                record = perimeter.to_json()
                counts = record['counts']
                row.update({
                    'perimeter_sections_normalized': counts.get('sections_normalized', 0),
                    'perimeter_vertices_removed': counts.get('vertices_removed', 0),
                    'perimeter_max_deviation_mm': record['max_deviation_mm'],
                    'perimeter_sections_rejected': counts.get('sections_rejected', 0),
                    'perimeter_vanished_islands': counts.get('VANISHED_ISLAND', 0),
                    'perimeter_topology_changes': sum(len(e['changes'])
                                                      for e in record['topology_changes'])})
                write_json(target/'perimeter_normalization.json', {
                    'record': record, 'status': row['status'], 'error': row.get('error')})
            if mode != 'legacy':          # GEOMETRY-INTEGRATION-01: unified section validity
                if row['status'] == 'SLICED_GEOMETRY_ONLY' or isinstance(error, ContourTopologyError):
                    validity = gi.planar_validity(mode, error=error, layers=row.get('layers'))
                    row.update({'section_validity': validity['verdict'],
                                'section_reason': validity['reason'] or '',
                                'section_layer': validity['level'].get('layer', ''),
                                'section_codes': ';'.join(validity['codes'])})
                else:
                    row['section_validity'] = 'NOT_EVALUATED'
                row['geometry_mode'] = mode
                write_json(target/'section_validity.json', {'geometry_mode': mode, 'record': validity,
                                                            'status': row['status'], 'error': row.get('error')})
            if store is not None:
                rel = out.relative_to(root) if root in out.parents else out
                provenance = dict(task='batch_slice', source_ref=f'{rel.as_posix()}/{target.name}',
                                  tool=f'batch_slice.py --geometry-mode {mode}'
                                       + ('' if pn is None else ' --perimeter-normalization'),
                                  code={'batch_slice_sha256': digest(Path(__file__).resolve()),
                                        'slicer_sha256': metadata['slicer_sha256'],
                                        'geometry_integration_sha256': gi.module_sha256()})
                # GEOMETRY-CLOSEOUT-02: only a finished run or a typed geometry refusal is
                # evidence about a model; an input, I/O or program error is not. A storage
                # fault is reported, and the other models go on.
                knowledge = None
                try:
                    if category not in (None, model_errors.GEOMETRY):
                        pass
                    elif preparation is not None:
                        section = None if normalizer is None else normalizer.to_json()
                        first = None if not diagnostics else {k: v for k, v in diagnostics[0].items()
                                                              if k in ('code', 'layer', 'slice_z_mm')}
                        knowledge = gi.collect(store, preparation, section=section,
                                               validity=[validity] if validity else (), model=path.name,
                                               status=row['status'], first_fault=first,
                                               perimeter=None if perimeter is None else perimeter.to_json(),
                                               **provenance)
                    else:                 # GEOMETRY-CLOSEOUT-01: a model the mode refused
                        rejected = gi.rejection(path, mode, error)
                        if rejected is not None:
                            knowledge = gi.collect_rejection(store, rejected, **provenance)
                except (gk.KnowledgeStoreError, sqlite3.Error, OSError) as exc:
                    storage_failed += 1
                    row['knowledge_error'] = f'{type(exc).__name__}: {exc}'
                    print(f"  KNOWLEDGE STORE {row['knowledge_error']}", flush=True)
                if knowledge is not None:
                    write_json(target/'knowledge.json', knowledge)
            write_json(target/'summary.json', row)
            writer.writerow(row)
            f.flush()
            print(f"  {row['status']} {row.get('error','')}", flush=True)
            del segs, mesh
            gc.collect()
    if store is not None:
        try:
            counts = store.counts()
        except sqlite3.Error as exc:
            storage_failed += 1
            counts = f'{type(exc).__name__}: {exc}'
        write_json(out / 'knowledge_store.json', {'store': str(args.knowledge_store.resolve()),
                                                  'counts': counts,
                                                  **({'storage_errors': storage_failed}
                                                     if storage_failed else {})})
        store.close()
    print(f'Results: {out} | total={len(paths)} errors={failed}'
          + (f' storage_errors={storage_failed}' if storage_failed else ''), flush=True)
    return 1 if failed or storage_failed else 0

if __name__ == '__main__':
    sys.exit(main())
