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


def asa_clean(value):
    """JSON-safe copy (numpy values, non-finite floats → None)."""
    import numpy as np
    if isinstance(value, dict):
        return {str(k): asa_clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [asa_clean(v) for v in value]
    if isinstance(value, np.ndarray):
        return asa_clean(value.tolist())
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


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
    ap.add_argument('--adaptive-strand-scheduling', action='store_true',
                    help='STRAND-03 "Adaptive Strand Scheduling – Experimental" (off by default): '
                         'split the contour loops of a layer window into resumable segments, '
                         'simulate and compare the build orders (the GUI backend); preview / '
                         'simulation only, written to <model>/adaptive_strand_scheduling/, no G-code')
    ap.add_argument('--adaptive-first-layer', type=int, default=0,
                    help='first layer of the adaptive window (index of the layer sequence)')
    ap.add_argument('--adaptive-layers', type=int, default=3, help='layers of the adaptive window')
    ap.add_argument('--adaptive-prior-layers', type=int, default=1,
                    help='layers below the window declared deposited')
    ap.add_argument('--adaptive-s2x', choices=('on', 'off'), default=None,
                    help='PERF-02: the S2X radial tilt research strategy (default on, as STRAND-03)')
    ap.add_argument('--adaptive-tilt', choices=('on', 'off'), default=None,
                    help='PERF-02: the TILT research alternative (default: as --adaptive-s2x); with '
                         'both off no radial research candidate is prepared')
    ap.add_argument('--adaptive-search', choices=('reference', 'pruned'), default=None,
                    help='PERF-02: transition route search: reference = every route planned '
                         '(STRAND-03); pruned = OUTSIDE skipped where a lower bound proves that it '
                         'cannot win (the choice is the same; default since the PERF-02 closeout)')
    ap.add_argument('--adaptive-plan-cache', type=int, default=None,
                    help='PERF-02: entries of the bounded LRU of planned transitions (0: off)')
    ap.add_argument('--adaptive-s3', choices=('off', 'on'), default='off',
                    help='STRAND-04: S3_DYNAMIC, the dynamic segment order inside a layer '
                         '(a separate experiment; default off: the output is unchanged)')
    ap.add_argument('--adaptive-s3-bounds', default=None, metavar='C,B,D,K,E',
                    help='STRAND-04 search bounds: candidates, beam, depth, backtrack, '
                         'expansions (default 5,3,4,3,4000)')
    ap.add_argument('--adaptive-s4', choices=('off', 'on'), default='off',
                    help='STRAND-05: S4_MULTILAYER, the dynamic segment order across layers '
                         '(a separate experiment, preview only; default off: the output is '
                         'unchanged)')
    ap.add_argument('--adaptive-s4-lookahead', type=int, default=1, metavar='W',
                    help='STRAND-05: layers above the lowest unfinished one a step may come from '
                         '(W, ASSUMED measurement bound; 0: the layer boundary of S3)')
    ap.add_argument('--adaptive-s4-max-height-mm', type=float, default=None,
                    help='STRAND-05: optional bound of the plate-frame height (mm, z up) a step '
                         'may stand above the top of the lowest unfinished layer')
    ap.add_argument('--adaptive-s4-bounds', default=None, metavar='C,B,D,K,E',
                    help='STRAND-05 search bounds (default the NORMAL values 5,3,4,3,4000)')
    ap.add_argument('--placement', choices=('original', 'auto', 'manual'), default=None,
                    help='PERF-02 base face / initial placement before slicing: original (the model '
                         'as loaded; the default without --adaptive-strand-scheduling, output '
                         'unchanged), auto (a stable base is proposed; the default of the adaptive '
                         'mode) or manual (--base-face or --base-down); written to '
                         '<model>/placement.json, applied once to the slicing and the adaptive run')
    ap.add_argument('--base-face', type=int, default=None,
                    help='manual base: index of a face of the loaded (prepared) mesh')
    ap.add_argument('--base-down', default=None,
                    help='manual base: x,y,z direction of the loaded mesh that goes to the bed')
    args = ap.parse_args()
    if (args.base_face is not None or args.base_down is not None) and args.placement != 'manual':
        ap.error('--base-face / --base-down need --placement manual')
    placement_mode = args.placement or ('auto' if args.adaptive_strand_scheduling else 'original')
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
    adaptive = asa = rps = None
    if args.adaptive_strand_scheduling:      # STRAND-03: experimental, preview only
        from core.slicing import adaptive_strand_scheduling as asa
        from core.slicing import reference_plane_slicing as rps
        try:
            adaptive = asa.AdaptiveParams(enabled=True, first_layer=args.adaptive_first_layer,
                                          layers=args.adaptive_layers,
                                          prior_layers=args.adaptive_prior_layers,
                                          layer_height_mm=h, width_mm=w, infill_percent=infill)
            adaptive = asa.with_switches(
                adaptive, s2x=None if args.adaptive_s2x is None else args.adaptive_s2x == 'on',
                tilt=None if args.adaptive_tilt is None else args.adaptive_tilt == 'on',
                search=args.adaptive_search or asa.DEFAULT_SEARCH,
                plan_cache=(asa.DEFAULT_PLAN_CACHE if args.adaptive_plan_cache is None
                            else args.adaptive_plan_cache))
            if args.adaptive_s3 == 'on':              # STRAND-04
                dyn = asa.DynamicParams()
                if args.adaptive_s3_bounds:
                    c, b, d, k, e = (int(v) for v in args.adaptive_s3_bounds.split(','))
                    dyn = asa.DynamicParams(candidates=c, beam=b, depth=d, backtrack=k,
                                            max_expansions=e)
                adaptive = asa.with_dynamic(adaptive, dyn)
            elif args.adaptive_s3_bounds:
                raise ValueError('--adaptive-s3-bounds needs --adaptive-s3 on')
            if args.adaptive_s4 == 'on':              # STRAND-05
                search = asa.DynamicParams()
                if args.adaptive_s4_bounds:
                    c, b, d, k, e = (int(v) for v in args.adaptive_s4_bounds.split(','))
                    search = asa.DynamicParams(candidates=c, beam=b, depth=d, backtrack=k,
                                               max_expansions=e)
                adaptive = asa.with_multilayer(adaptive, asa.MultilayerParams(
                    layer_lookahead=args.adaptive_s4_lookahead,
                    max_height_mm=args.adaptive_s4_max_height_mm, search=search))
            elif args.adaptive_s4_bounds or args.adaptive_s4_max_height_mm is not None \
                    or args.adaptive_s4_lookahead != 1:
                raise ValueError('--adaptive-s4-* options need --adaptive-s4 on')
        except (asa.AdaptiveError, ValueError) as exc:
            ap.error(f'adaptive strand scheduling: {exc}')
        print(f'ADAPTIVE research switches: {adaptive.research_switches()} · search '
              f"{'pruned' if adaptive.transitions.outside_pruning else 'reference'} · plan cache "
              f'{adaptive.transitions.plan_cache_entries}'
              + ('' if adaptive.multilayer is None else
                 f' · S4_MULTILAYER W={adaptive.multilayer.layer_lookahead}'), flush=True)
        metadata['adaptive_strand_scheduling'] = {
            'version': asa.VERSION, 'mode': asa.MODE_TITLE, 'export': asa.EXPORT_POLICY,
            'physical_status': asa.PHYSICAL_STATUS, 'params': adaptive.to_json(),
            'params_sha256': adaptive.sha256(), 'code_sha256': asa.code_sha256(),
            'research_switches': adaptive.research_switches()}
    bp = placement_request = None
    if placement_mode != 'original' or args.placement is not None:
        from core.slicing import base_placement as bp
        from core.slicing import build_orientation as _bo
        from core.machine import machine_profiles as _mp
        try:
            placement_request = bp.PlacementRequest.parse(placement_mode, args.base_face,
                                                          args.base_down)
        except bp.PlacementError as exc:
            ap.error(f'placement: {exc}')
        placement_volume = _bo.build_volume(_mp.load_active_profile())
        metadata['placement'] = {'version': bp.VERSION, 'request': placement_request.to_json(),
                                 'policy_sha256': bp.PlacementPolicy().sha256(),
                                 'build_volume_mm': list(placement_volume),
                                 'default': args.placement is None}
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
    if bp is not None:
        fields += ['placement_mode', 'placement_status', 'placement_origin',
                   'placement_selected', 'placement_rotation_deg', 'placement_seconds',
                   'placement_error']
    if adaptive is not None:
        fields += ['adaptive_status', 'adaptive_strategies', 'adaptive_compliant',
                   'adaptive_pareto', 'adaptive_outcome', 'adaptive_digest', 'adaptive_seconds',
                   'adaptive_error']
        if adaptive.multilayer is not None:  # STRAND-05: only with S4 on (else unchanged)
            fields += ['adaptive_s4_status', 'adaptive_s4_category', 'adaptive_s4_crossing']
    failed = storage_failed = adaptive_failed = 0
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
                if bp is not None:          # PERF-02: placed once, before every use
                    t = time.perf_counter()
                    row['placement_mode'] = placement_request.mode
                    try:
                        placed = bp.choose(mesh, placement_request, volume=placement_volume,
                                           width_mm=w)
                    except bp.PlacementError as exc:
                        row['placement_status'] = 'REFUSED'
                        row['placement_error'] = str(exc)
                        row['placement_seconds'] = round(time.perf_counter() - t, 3)
                        raise
                    mesh = placed.apply(mesh)
                    summary = placed.summary()
                    row.update({'placement_status': summary['status'],
                                'placement_origin': summary['origin'],
                                'placement_selected': summary['selected'],
                                'placement_rotation_deg': summary['rotation_deg'],
                                'placement_seconds': round(time.perf_counter() - t, 3)})
                    write_json(target / 'placement.json', asa_clean(placed.record))
                    print(f"  PLACEMENT {summary['status']} {summary['origin']} "
                          f"{summary['selected']} {summary['reason']}", flush=True)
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
            if adaptive is not None:      # STRAND-03: the same backend as the GUI
                if row['status'] != 'SLICED_GEOMETRY_ONLY':
                    row['adaptive_status'] = 'NOT_RUN_SLICE_FAILED'
                else:
                    t = time.perf_counter()
                    rel = out.relative_to(root) if root in out.parents else out
                    try:
                        result = asa.run(rps.prepare_mesh(mesh), adaptive.sequence_params(),
                                         adaptive, geometry_mode=mode,
                                         policy=None if preparation is None else preparation.policy,
                                         model_name=path.name, store=store,
                                         placement=None if bp is None else placed.summary(),
                                         source_ref=f'{rel.as_posix()}/{target.name}',
                                         tool='HEADLESS batch_slice.py --adaptive-strand-scheduling')
                        written = asa.write_outputs(result, target / 'adaptive_strand_scheduling')
                        row.update({
                            'adaptive_status': 'SIMULATED_PREVIEW_ONLY',
                            'adaptive_strategies': len(result.results),
                            'adaptive_compliant': sum(r.status == asa.COMPLIANT
                                                      for r in result.results),
                            'adaptive_pareto': ';'.join(r.name for r in result.front),
                            'adaptive_outcome': ';'.join(f"{k}={v['status']}"
                                                         for k, v in result.outcome.items()),
                            'adaptive_digest': written['digest']})
                        if result.multilayer is not None:     # STRAND-05
                            ml = result.multilayer
                            row.update({
                                'adaptive_s4_status': ml['status'],
                                'adaptive_s4_category': ml['category'] or '',
                                'adaptive_s4_crossing': int(bool(ml['boundary_crossing_plan']))})
                    except asa.AdaptiveError as exc:    # e.g. a window above the model
                        row['adaptive_status'] = 'NOT_APPLICABLE'
                        row['adaptive_error'] = f'{exc.code}: {exc.detail}'
                    except Exception as exc:
                        adaptive_failed += 1
                        row['adaptive_status'] = 'ERROR'
                        row['adaptive_error'] = f'{type(exc).__name__}: {exc}'
                    row['adaptive_seconds'] = round(time.perf_counter() - t, 3)
                    print(f"  ADAPTIVE {row['adaptive_status']} {row.get('adaptive_error') or ''}",
                          flush=True)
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
          + (f' storage_errors={storage_failed}' if storage_failed else '')
          + (f' adaptive_errors={adaptive_failed}' if adaptive_failed else ''), flush=True)
    return 1 if failed or storage_failed or adaptive_failed else 0

if __name__ == '__main__':
    sys.exit(main())
