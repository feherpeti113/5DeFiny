#!/usr/bin/env python3
"""Measure the v2.0.12 PATH-BRIDGE-01B API on bounded disjoint-contour fixtures."""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import resource
import statistics
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions/v2.0.12/source'
SCALES = (1, 4, 100)
FIXTURE_VERSION = 'DISJOINT_BOX_CONTOURS_ON_BUILD_PLATE_V2'
LAYER_HEIGHT_MM = 0.2


def benchmark_case(count):
    """Construct a real VIS-03 layer from independent thin watertight boxes."""
    import trimesh

    from core.learning.evolve_layer_travel import ModelPlacement
    from core.slicing.reference_layer_sequence import (
        S0_PLANAR_XY, SequenceParams, generate_sequence, validate_sequence,
    )
    from core.slicing.reference_plane_slicing import prepare_mesh

    meshes = []
    columns = math.ceil(math.sqrt(count))
    for i in range(count):
        box = trimesh.creation.box(extents=(2, 2, 0.4))
        box.apply_translation((4.0 * (i % columns), 4.0 * (i // columns), 0.2))
        meshes.append(box)
    data = prepare_mesh(trimesh.util.concatenate(meshes))
    sequence = generate_sequence(data, f'pb01b-bench-{count}', SequenceParams(
        mode=S0_PLANAR_XY, step_mm=LAYER_HEIGHT_MM, max_layers=1,
    ))
    validate_sequence(sequence, data)
    if len(sequence.layers) != 1 or sequence.layers[0].contour_count != count:
        raise RuntimeError('Benchmark fixture generated an unexpected contour count')
    # GUI placement rule: the boxes stand on the modelled build plate
    return data, sequence, ModelPlacement.from_mesh(data)


def _failure_location(failure):
    if failure is None:
        return None
    fields = ('reason', 'intent', 'layer_id', 'contour_id')
    return {name: failure[name] for name in fields if name in failure}


def _worker(count, payload_out=None):
    sys.path.insert(0, str(SOURCE))
    from core.machine.motion_5d import engine_for
    from core.slicing.deposition_path import (
        GeometryContext, build_deposition_path, build_plate_support, evaluate_deposition_path,
    )
    from core.slicing.deposition_process import ProcessParams

    start = perf_counter()
    data, sequence, placement = benchmark_case(count)
    params = ProcessParams(nozzle_diameter_mm=0.4, extrusion_width_mm=0.42,
                           layer_height_mm=LAYER_HEIGHT_MM, filament_diameter_mm=1.75,
                           tip_clearance_mm=0.1)
    engine = engine_for('config-v1.2')
    support = build_plate_support(engine)
    geometry = GeometryContext(engine, supports=((sequence.layers[0].layer_id, support),))
    initialized = perf_counter()
    plan = build_deposition_path(sequence, placement, params, engine, mesh_data=data)
    planned = perf_counter()
    evaluated = evaluate_deposition_path(plan, geometry)
    evaluated_at = perf_counter()
    payload = evaluated.to_json()
    data_bytes = json.dumps(payload, sort_keys=True, separators=(',', ':'),
                            allow_nan=False, ensure_ascii=False).encode('utf-8')
    serialized = perf_counter()
    if payload_out is not None:
        payload_out.write_bytes(data_bytes)
    operation_kinds = Counter(operation.get('op', operation.get('kind', 'UNKNOWN'))
                              for operation in payload.get('operations', []))
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform != 'darwin':
        rss *= 1024
    return {
        'measurement': 'COMPLETED', 'requested_contours': count,
        'planned_contours': len(plan.contours),
        'planned_contour_segments': sum(len(contour.curves) for contour in plan.contours),
        'planned_travel_segments': sum(len(contour.incoming) for contour in plan.contours),
        'planning_status': plan.status, 'planning_failure': _failure_location(plan.failure),
        'evaluation_status': evaluated.status,
        'evaluation_failure': _failure_location(evaluated.failure),
        'operation_kinds': operation_kinds, 'workpiece_index': evaluated.workpiece_stats,
        'deposited_volume_mm3': evaluated.deposited_volume_mm3,
        'deposited_filament_mm': evaluated.deposited_filament_mm,
        'machine_fingerprint': engine.identity['machine_fingerprint'],
        'profile_sha256': engine.identity['config_sha256'],
        'engine_sha256': engine.engine_sha256,
        'deposition_algorithm_sha256': plan.identity['deposition_algorithm_sha256'],
        'initialization_seconds': initialized - start,
        'build_seconds': planned - initialized,
        'evaluation_seconds': evaluated_at - planned,
        'serialization_seconds': serialized - evaluated_at,
        'runtime_seconds': serialized - start, 'peak_rss_bytes': rss,
        'archived_bytes': len(data_bytes), 'archive_sha256': sha256(data_bytes).hexdigest(),
    }


def _measure(count, timeout, payload_out=None):
    command = [sys.executable, '-B', str(Path(__file__).resolve()), '--worker', str(count)]
    if payload_out is not None:
        command.extend(('--payload-out', str(payload_out)))
    env = {**os.environ, 'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '1',
           'VECLIB_MAXIMUM_THREADS': '1'}
    try:
        child = subprocess.run(command, capture_output=True, text=True, env=env,
                               timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return {'measurement': 'TIMEOUT', 'requested_contours': count,
                'runtime_cap_seconds': timeout}
    if child.returncode != 0:
        return {'measurement': 'FAILED', 'requested_contours': count,
                'exit_code': child.returncode, 'diagnostic': child.stderr[-4000:]}
    try:
        return json.loads(child.stdout)
    except ValueError:
        return {'measurement': 'FAILED', 'requested_contours': count,
                'diagnostic': child.stdout[-4000:]}


def _summarize(count, runs, expected_repeats):
    observed = [run for run in runs if run['measurement'] == 'COMPLETED']
    durations = sorted(run['runtime_seconds'] for run in observed)
    full_measurement = len(observed) == expected_repeats
    p95 = durations[math.ceil(0.95 * len(durations)) - 1] if full_measurement else None
    hashes = {run['archive_sha256'] for run in observed}
    return {
        'contours': count, 'expected_repeats': expected_repeats,
        'completed_repeats': len(observed), 'runtime_p95_seconds': p95,
        'runtime_median_seconds': statistics.median(durations) if durations else None,
        'peak_rss_bytes': max((run['peak_rss_bytes'] for run in observed), default=None),
        'repeat_payloads_equal': len(hashes) == 1 if full_measurement else None,
        'full_planning_scale_covered': full_measurement and all(
            run['planned_contours'] == count for run in observed),
        'full_chronology_at_scale': full_measurement and all(
            run['evaluation_failure'] is None for run in observed),
        'measurements': runs,
    }


def _parallel_replay(rows, directory, timeout):
    serial = {row['contours']: row['measurements'][0] for row in rows
              if row['contours'] in (1, 4) and row['completed_repeats']}
    parallel_files = {count: directory / f'parallel-{count}.json' for count in serial}
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = {count: executor.submit(_measure, count, timeout, parallel_files[count])
                   for count in serial}
        comparisons = []
        for count, future in futures.items():
            actual = future.result()
            same = (actual['measurement'] == 'COMPLETED'
                    and (directory / f'serial-{count}.json').read_bytes()
                    == parallel_files[count].read_bytes())
            comparisons.append({
                'contours': count, 'same_payload_bytes': same,
                'serial_sha256': serial[count]['archive_sha256'],
                'parallel_sha256': actual.get('archive_sha256'),
                'parallel_measurement': actual['measurement'],
            })
    return comparisons


def run_benchmark(scales=SCALES, *, repeat_count=3, timeout=90.0):
    """Measure serial repeats first, then isolated workers for deterministic replay."""
    rows = []
    with TemporaryDirectory(prefix='path-bridge-01b-bench-') as directory:
        directory = Path(directory)
        for count in scales:
            runs = []
            for repetition in range(repeat_count):
                payload_out = None
                if repetition == 0 and count in (1, 4):
                    payload_out = directory / f'serial-{count}.json'
                result = _measure(count, timeout, payload_out)
                runs.append(result)
                if result['measurement'] != 'COMPLETED':
                    break
            rows.append(_summarize(count, runs, repeat_count))
        comparisons = _parallel_replay(rows, directory, timeout)

    measured = all(row['repeat_payloads_equal'] and row['full_planning_scale_covered']
                   for row in rows)
    deterministic = len(comparisons) == 2 and all(row['same_payload_bytes'] for row in comparisons)
    source_identities = {
        tuple(sorted(run['deposition_algorithm_sha256'].items()))
        for row in rows for run in row['measurements']
        if run['measurement'] == 'COMPLETED'
    }
    same_source = len(source_identities) == 1
    return {
        'status': 'PASS' if measured and deterministic and same_source else 'PARTIAL',
        'fixture': FIXTURE_VERSION, 'seed': None,
        'environment': {'python': platform.python_version(), 'system': platform.system(),
                        'machine': platform.machine()},
        'fixture_description': ('One real S0 section of disjoint 2 mm boxes on a 4 mm grid, '
                                'standing on the modelled build plate'),
        'fixture_process': {'support': 'config-v1.2 build plate top face (plate z 0)',
                            'layer_height_mm': LAYER_HEIGHT_MM, 'tip_clearance_mm': 0.1},
        'evaluated_scope': 'Model evaluation retains the actual chronological stop in each run',
        'chronology_status': ('PASS' if all(row['full_chronology_at_scale'] for row in rows)
                              else 'PARTIAL'),
        'same_deposition_source_in_all_completed_runs': same_source,
        'p95_method': 'nearest rank across all requested completed serial repetitions',
        'runtime_scope': ('fixture preparation, profile initialization, building, evaluation '
                          'and in-memory JSON serialization'),
        'size_scope': 'UTF-8 compact sorted model evaluation JSON, excluding measurement metadata',
        'rss_scope': 'fresh worker process high-water mark, including interpreter/dependencies',
        'limits': {'timeout_per_worker_seconds': timeout, 'max_contours': max(SCALES)},
        'scaled': rows, 'serial_parallel': comparisons,
    }


def _write_result(path, result):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(result, file, indent=2, ensure_ascii=False, allow_nan=False)
            file.write('\n')
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scale', type=int, choices=SCALES, action='append',
                        help='Measure this scale. May be repeated. Default: 1, 4, 100.')
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--timeout', type=float, default=90.0)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--worker', type=int, choices=SCALES, help=argparse.SUPPRESS)
    parser.add_argument('--payload-out', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(_worker(args.worker, args.payload_out), allow_nan=False))
        return
    if not 1 <= args.repeats <= 5 or not 0 < args.timeout <= 120.0:
        parser.error('Expected one to five repeats and a timeout greater than 0 up to 120 seconds')
    result = run_benchmark(args.scale or SCALES, repeat_count=args.repeats, timeout=args.timeout)
    if args.out:
        _write_result(args.out, result)
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == '__main__':
    main()
