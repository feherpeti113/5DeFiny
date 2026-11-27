"""EVOLVE-01 / FIX-01.3: prove why the engine cube-test result changed.

Builds isolated copies of the active ``core/machine`` package in which the
kinematics group and the collision module are taken either from the TASK-04
reference commit or from the working tree, then runs the *same* cube test
(same ``calibration.py``, same ``path_point_evaluator.py``, same parameters)
in a fresh interpreter for each variant:

    A = old kinematics + old collision   (TASK-04 state)
    B = new kinematics + old collision
    C = old kinematics + new collision
    D = new kinematics + new collision   (current working tree)

Nothing in the repository is modified; variants live in ``--work`` (temp).

Usage::

    .venv-dev/bin/python scripts/evolve01_fix01_cube_ablation.py --out result.json
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MACHINE_REL = 'versions/v2.0.11/source/core/machine'
MACHINE = ROOT / MACHINE_REL
REFERENCE_COMMIT = '34d84e5'
# Files that changed together with the new machine geometry (kinematics group).
KINEMATICS_GROUP = ('kinematics.py', 'build_plate_transform.py', 'calibration_sweep.py',
                    'meshpoint_limits.py')
COLLISION_GROUP = ('collision.py',)
VARIANTS = {'A': ('old', 'old'), 'B': ('new', 'old'), 'C': ('old', 'new'), 'D': ('new', 'new')}
CUBE_PARAMETERS = dict(layer_height=25.0, spacing_mm=25.0, tilt_step_deg=15.0,
                       azimuth_step_deg=45.0)
TASK04_REFERENCE = {'UNKNOWN': 1840, 'COLLISION': 200, 'UNREACHABLE': 460}

_WORKER = r'''
import hashlib, json, sys
machine_dir, root, params, indices = sys.argv[1], sys.argv[2], json.loads(sys.argv[3]), json.loads(sys.argv[4])
sys.path[:0] = [machine_dir, root]
import numpy as np
import calibration, collision, kinematics
import path_point_evaluator as ppe
path = calibration.generate_calibration_path(calibration.calibration_mesh(), **params)
targets = path.targets
h = hashlib.sha256()
for t in targets:
    h.update(np.round(np.array([t.x, t.y, t.z, t.nx, t.ny, t.nz], dtype=float), 9).tobytes())
machine = kinematics.MachineSimulator()
engine = ppe.PathPointEvaluator(machine, collision.CollisionWorld())
selected = range(len(targets)) if indices is None else indices
report = ppe.evaluate_calibration_path(path, engine, indices=selected)
samples = [[r.status, r.kinematic_status, r.collision_status, list(r.collision_kinds),
            r.kinematic_error] for r in report.results]
print(json.dumps({
    'input_hash': h.hexdigest(), 'targets': len(targets), 'indices': list(selected),
    'rules_version': ppe.RULES_VERSION,
    'machine_fingerprint': ppe.machine_config_fingerprint(machine),
    'world_fingerprint': ppe.world_fingerprint(engine.world),
    'coverage': engine._coverage(),
    'workspace': [list(machine.workspace_x), list(machine.workspace_y)],
    'actuator_points': np.asarray(machine.bed.points, dtype=float).round(6).tolist(),
    'summary': report.summary(), 'samples': samples,
}))
'''


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _git_show(commit: str, rel: str) -> bytes:
    return subprocess.run(['git', 'show', f'{commit}:{rel}'], cwd=ROOT, check=True,
                          capture_output=True).stdout


def reference_available(commit: str = REFERENCE_COMMIT) -> bool:
    try:
        _git_show(commit, f'{MACHINE_REL}/kinematics.py')
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def build_variant(dest: Path, kinematics: str, collision: str,
                  commit: str = REFERENCE_COMMIT) -> Path:
    """Copy the working-tree machine package, then swap in reference files."""
    target = dest / f'kin-{kinematics}_col-{collision}' / 'machine'
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(MACHINE, target, ignore=shutil.ignore_patterns('__pycache__', '*.bak*'))
    for group, choice in ((KINEMATICS_GROUP, kinematics), (COLLISION_GROUP, collision)):
        if choice == 'old':
            for name in group:
                (target / name).write_bytes(_git_show(commit, f'{MACHINE_REL}/{name}'))
    return target


def run_variant(machine_dir: Path, indices=None, params=CUBE_PARAMETERS) -> dict:
    result = subprocess.run(
        [sys.executable, '-E', '-c', _WORKER, str(machine_dir), str(ROOT),
         json.dumps(params), json.dumps(None if indices is None else list(indices))],
        cwd=str(machine_dir), check=True, capture_output=True, text=True)
    data = json.loads(result.stdout.strip().splitlines()[-1])
    data['file_hashes'] = {name: _sha(machine_dir / name)
                           for name in KINEMATICS_GROUP + COLLISION_GROUP
                           + ('path_point_evaluator.py', 'calibration.py')}
    return data


def transitions(a: dict, b: dict) -> dict:
    """Per-sample status transitions a → b (same indices)."""
    counter = Counter()
    for sa, sb in zip(a['samples'], b['samples']):
        if sa[0] != sb[0]:
            counter[f'{sa[0]}->{sb[0]}'] += 1
    return dict(counter)


def collision_kinds(data: dict) -> dict:
    return dict(Counter(kind for s in data['samples'] for kind in s[3]))


def run_ablation(work: Path, indices=None, commit: str = REFERENCE_COMMIT) -> dict:
    results = {}
    for name, (kin, col) in VARIANTS.items():
        results[name] = run_variant(build_variant(work, kin, col, commit), indices)
    summary = {name: {
        'kinematics': VARIANTS[name][0], 'collision': VARIANTS[name][1],
        'status': data['summary']['status'],
        'kinematic': data['summary']['kinematic_reachability'],
        'collision_status': data['summary']['collision'],
        'collision_kinds': collision_kinds(data),
        'input_hash': data['input_hash'], 'rules_version': data['rules_version'],
        'machine_fingerprint': data['machine_fingerprint'],
        'world_fingerprint': data['world_fingerprint'], 'coverage': data['coverage'],
        'workspace': data['workspace'], 'actuator_points': data['actuator_points'],
        'file_hashes': data['file_hashes'],
    } for name, data in results.items()}
    return {
        'reference_commit': commit, 'parameters': CUBE_PARAMETERS,
        'samples': len(results['A']['samples']), 'variants': summary,
        'transitions': {'A->B': transitions(results['A'], results['B']),
                        'A->C': transitions(results['A'], results['C']),
                        'A->D': transitions(results['A'], results['D']),
                        'B->D': transitions(results['B'], results['D']),
                        'C->D': transitions(results['C'], results['D'])},
        'same_input': len({d['input_hash'] for d in results.values()}) == 1,
        'same_rules': len({d['rules_version'] for d in results.values()}) == 1,
        'same_evaluator': len({d['file_hashes']['path_point_evaluator.py']
                               for d in results.values()}) == 1,
        'raw': results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--work', type=Path, default=None)
    parser.add_argument('--commit', default=REFERENCE_COMMIT)
    args = parser.parse_args()
    if not reference_available(args.commit):
        print(f'BLOCKED: a {args.commit} referencia-commit nem érhető el')
        return 2
    with tempfile.TemporaryDirectory(prefix='fix01-ablation-') as tmp:
        work = args.work or Path(tmp)
        report = run_ablation(work, commit=args.commit)
    status_a = report['variants']['A']['status']
    report['task04_reproduced'] = status_a == TASK04_REFERENCE
    report['verdict'] = 'REPRODUCED' if report['task04_reproduced'] else 'NOT_REPRODUCED'
    raw = report.pop('raw')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False))
    args.out.with_suffix('.samples.json').write_text(json.dumps(
        {k: v['samples'] for k, v in raw.items()}))
    print(json.dumps({k: v for k, v in report.items() if k != 'variants'}, indent=1))
    for name, data in report['variants'].items():
        print(name, data['kinematics'], data['collision'], data['status'], data['collision_kinds'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
