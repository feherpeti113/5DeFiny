"""FAST-CUBE-01 verification: old vs new fast cube sweep, and storage at scale.

1. Kinematic identity: the previous ``calibration_sweep.py`` (``--baseline-rev``,
   default ``:`` = the git index, i.e. the version before FAST-CUBE-01 was
   staged; or ``--baseline-file``) and the current one are run on identical
   inputs. Their result dicts must be equal (the new keys ``completed`` /
   ``cancelled`` aside) and, sample by sample, the status codes, Z1/Z2/Z3
   arrays and workspace flags handed to the new sink must equal what the old
   ``_check_positions`` computed.
2. ``--persist``: one full stored run (learning DB + JSONL) with timing, peak
   memory and file sizes; planned = DB rows = JSONL sample lines is checked.

Run from the project root:  python scripts/fast_cube01_verify.py [--persist]
"""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'
SWEEP = f'versions/v{VERSION}/source/core/machine/calibration_sweep.py'
sys.path.insert(0, str(SOURCE))

from core.machine import calibration_sweep as new  # noqa: E402
from core.machine.calibration import calibration_mesh, generate_calibration_path  # noqa: E402
from core.machine.kinematics import (MachineSimulator, MechanicalGeometry,  # noqa: E402
                                     TriPointBed)


def load_baseline(rev, file):
    if file is None:
        text = subprocess.run(['git', 'show', f'{rev}{SWEEP}'], cwd=ROOT, check=True,
                              capture_output=True, text=True).stdout
        handle = tempfile.NamedTemporaryFile('w', suffix='.py', delete=False)
        handle.write(text)
        handle.close()
        file = handle.name
    spec = importlib.util.spec_from_file_location('baseline_calibration_sweep', file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, file


def historical_machine():
    rail_angles = (-90., 30., 150.)
    radians = np.radians(rail_angles)
    points = 150. + 100. * np.column_stack((np.cos(radians), np.sin(radians)))
    bed = TriPointBed(points=points, platform_width=100., platform_depth=100.,
                      actuator_min=-50., actuator_max=300.,
                      mechanical_geometry=MechanicalGeometry(rail_angles_deg=rail_angles))
    return MachineSimulator(bed=bed, workspace_x=(0., 300.), workspace_y=(0., 300.))


def limited_machine():
    machine = MachineSimulator()
    center_x, center_y = machine.build_plate_transform().reference_point[:2]
    machine.workspace_x = (center_x - 60.0, center_x + 100.0)
    machine.workspace_y = (center_y - 70.0, center_y + 200.0)
    machine.bed.actuator_min, machine.bed.actuator_max = -50.0, 120.0
    return machine


def unvalidated_machine():
    machine = MachineSimulator()
    machine.bed.require_validated_mechanics = True
    return machine


GUI_DEFAULT = dict(spacing_mm=5.0, layer_height=2.0, min_tilt_deg=0.0, max_tilt_deg=20.0,
                   tilt_step_deg=5.0, azimuth_step_deg=30.0)
CASES = [
    ('gui_default', MachineSimulator, GUI_DEFAULT),
    ('historical_run_0034', historical_machine, GUI_DEFAULT),
    ('actuator_and_workspace_limits', limited_machine,
     dict(spacing_mm=2.0, layer_height=5.0, min_tilt_deg=0.0, max_tilt_deg=30.0,
          tilt_step_deg=10.0, azimuth_step_deg=45.0)),
    ('unvalidated_mechanics', unvalidated_machine,
     dict(spacing_mm=10.0, layer_height=10.0, min_tilt_deg=5.0, max_tilt_deg=15.0,
          tilt_step_deg=5.0, azimuth_step_deg=60.0)),
]


def compare_case(baseline, name, make_machine, settings):
    path = generate_calibration_path(calibration_mesh(), **settings)
    machine = make_machine()
    snapshot = copy.deepcopy((machine.bed.motors, machine.gantry.__dict__, machine.head.__dict__))
    recorded = []
    original = baseline._check_positions

    def spy(machine_, positions, orientation):
        out = original(machine_, positions, orientation)
        recorded.append(tuple(np.array(v, copy=True) for v in out))
        return out

    baseline._check_positions = spy
    try:
        started = time.perf_counter()
        old = baseline.run_calibration_sweep(path, machine)
        old_seconds = time.perf_counter() - started
    finally:
        baseline._check_positions = original
    batches = []
    started = time.perf_counter()
    result = new.run_calibration_sweep(path, machine, sample_sink=batches.append)
    new_seconds = time.perf_counter() - started
    plain = new.run_calibration_sweep(path, machine)
    computed = [b for b in batches if b.actuators is not None]
    per_sample_equal = len(computed) == len(recorded) and all(
        np.array_equal(b.status, r[0]) and np.array_equal(b.actuators, r[1])
        and np.array_equal(b.outside_x, r[2]) and np.array_equal(b.outside_y, r[3])
        for b, r in zip(computed, recorded))
    indices = np.concatenate([b.sample_index for b in batches]) if batches else np.array([])
    stripped = {k: v for k, v in result.items() if k not in ('completed', 'cancelled')}
    after = (machine.bed.motors, machine.gantry.__dict__, machine.head.__dict__)
    return {
        'case': name, 'settings': settings, 'samples': len(path.targets),
        'status_counts': result['status_counts'],
        'result_dict_equal': stripped == old,
        'sink_does_not_change_result': plain == result,
        'per_sample_arrays_equal': per_sample_equal,
        'batches_compared': len(computed),
        'every_sample_once': sorted(indices.tolist()) == list(range(len(path.targets))),
        'completed_flag': result['completed'],
        'machine_unchanged': (np.array_equal(snapshot[0], after[0])
                              and snapshot[1] == after[1] and snapshot[2] == after[2]),
        'old_seconds': round(old_seconds, 3), 'new_with_sink_seconds': round(new_seconds, 3),
    }


def persist_run(settings, directory):
    from core.learning.adapters import FastCubeRecorder, read_fast_cube_log
    from core.learning.database import LearningDatabase
    directory = Path(directory)
    path = generate_calibration_path(calibration_mesh(), **settings)
    machine = MachineSimulator()
    db_path = directory / 'fast_cube01_learning.sqlite'
    recorder = FastCubeRecorder(db_path, directory / 'logs', machine=machine, path=path,
                                settings=settings, software_version=VERSION).open()
    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    started = time.perf_counter()
    result = new.run_calibration_sweep(path, machine, sample_sink=recorder)
    sweep_done = time.perf_counter()
    summary = recorder.finish(result)
    elapsed = time.perf_counter() - started
    rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    with LearningDatabase(db_path) as db:
        stored = db.count('run_id=?', (summary['run_id'],))
        state = dict(db.run_state(summary['run_id']))
    logged = sum(1 for _ in read_fast_cube_log(summary['detail_log']))
    scale = 1 if sys.platform == 'darwin' else 1024   # ru_maxrss: bytes on macOS
    return {
        'settings': settings, 'planned': len(path.targets), 'db_rows': stored,
        'jsonl_sample_lines': logged, 'state': summary['state'], 'run_state': state,
        'seconds_total': round(elapsed, 1),
        'seconds_until_sweep_returned': round(sweep_done - started, 1),
        'samples_per_second': round(stored / elapsed),
        'build_seconds': summary['build_seconds'], 'insert_seconds': summary['insert_seconds'],
        'peak_rss_mb': round(rss_after * scale / 1e6, 1),
        'peak_rss_before_mb': round(rss_before * scale / 1e6, 1),
        'db_mb': round(db_path.stat().st_size / 1e6, 1),
        'jsonl_mb': round(Path(summary['detail_log']).stat().st_size / 1e6, 1),
        'db_bytes_per_sample': round(db_path.stat().st_size / max(1, stored)),
        'jsonl_bytes_per_sample': round(Path(summary['detail_log']).stat().st_size
                                        / max(1, logged)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--baseline-rev', default=':')
    parser.add_argument('--baseline-file')
    parser.add_argument('--persist', action='store_true',
                        help='also store one GUI-default run (~10⁶ samples)')
    parser.add_argument('--persist-dir', help='where the DB/JSONL go (default: temp)')
    parser.add_argument('--output', help='write the JSON report here')
    args = parser.parse_args()
    baseline, baseline_file = load_baseline(args.baseline_rev, args.baseline_file)
    report = {'baseline': args.baseline_file or f'git {args.baseline_rev}{SWEEP}',
              'cases': [compare_case(baseline, *case) for case in CASES]}
    for case in report['cases']:
        print(json.dumps(case), flush=True)
    if args.persist:
        directory = args.persist_dir or tempfile.mkdtemp(prefix='fast_cube01_')
        report['persist'] = persist_run(GUI_DEFAULT, directory)
        print(json.dumps(report['persist']), flush=True)
    if args.output:
        Path(args.output).write_text(json.dumps(report, indent=2), encoding='utf-8')
    checks = [all(c[k] for k in ('result_dict_equal', 'sink_does_not_change_result',
                                 'per_sample_arrays_equal', 'every_sample_once',
                                 'completed_flag', 'machine_unchanged'))
              for c in report['cases']]
    if 'persist' in report:
        p = report['persist']
        checks.append(p['state'] == 'COMPLETED'
                      and p['planned'] == p['db_rows'] == p['jsonl_sample_lines'])
    print('ALL CHECKS PASSED' if all(checks) else 'CHECK FAILED')
    return 0 if all(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
