"""KIN-02: kinematic reference configurations and regression analysis.

Steps (each writes into ``--out``; the repository is never modified):

``extract``  read the rejected samples from the EVOLVE-01 database (read-only)
             and build one shared input set (local targets + mesh states).
``run``      evaluate the same inputs in fresh interpreters on
             * KIN-OLD  – reference commit 34d84e5 kinematics group,
             * KIN-NEW  – working-tree kinematics group,
             each twice (reproducibility), with the fast and the detailed
             solver, plus the 8 single-factor geometry combinations on the new
             code (carriage positions × plate alignment × workspace size).
``analyze``  fast vs detailed, old vs new, factor attribution, FK/IK round
             trip, actuator limits, stored-verdict reproduction → JSON + CSV.
``store``    back up the database, register KIN-OLD / KIN-NEW and insert the
             reproducible results (never SAFE, nothing deleted or changed).

Usage::

    .venv-dev/bin/python scripts/kin02_kinematic_reference.py all --db DB --out DIR
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LEARNING = ROOT / 'versions/v2.0.11/source/core/learning'
KR_PATH = LEARNING / 'kinematic_reference.py'
sys.path.insert(0, str(ROOT / 'scripts'))
import evolve01_fix01_cube_ablation as ablation  # noqa: E402  (variant builder)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


kr = _load('kin02_kr', KR_PATH)

REFERENCE_COMMIT = ablation.REFERENCE_COMMIT
REJECTED_SOURCE = ('COLLISION', 'OUT_OF_LIMITS', 'ACTUATOR_LIMIT', 'SURFACE_INACCESSIBLE',
                   'TILT_OUT_OF_LIMITS', 'UNREACHABLE')
KINEMATIC_SOURCE = ('OUT_OF_LIMITS', 'ACTUATOR_LIMIT', 'UNREACHABLE')
REJECTED_WHERE = (f"source_status IN ({','.join(repr(s) for s in REJECTED_SOURCE)}) "
                  "OR status IN ('COLLISION','UNREACHABLE')")
# fiveaxis_headless.simulate_generated parameters of the stored mesh sweep
# (headless_results/fiveaxis_mesh_generated_summary.json).
MESH_GENERATION = {'workspace_mm': 300.0, 'z_min': -50.0, 'z_max': 300.0,
                   'max_sampled_tilt_deg': 36.0}
CONFIGS = {'KIN-OLD': 'old', 'KIN-NEW': 'new'}

_WORKER = r'''
import json, sys, time, importlib.util
machine_dir, kr_path, inputs, spec_json, out = sys.argv[1:6]
sys.path.insert(0, machine_dir)
import numpy as np
import kinematics, calibration_sweep
spec = importlib.util.spec_from_file_location('kin02_kr', kr_path)
kr = importlib.util.module_from_spec(spec); spec.loader.exec_module(kr)
data = np.load(inputs, allow_pickle=False)
factor = json.loads(spec_json)
make = lambda: kr.build_machine(kinematics, factor)
started = time.time()
detailed = kr.evaluate_local_detailed(make(), data['local_xyz'], data['local_normal'])
t_detailed = time.time() - started
started = time.time()
fast = kr.evaluate_local_fast(make(), calibration_sweep, data['local_xyz'], data['local_normal'])
t_fast = time.time() - started
states = kr.evaluate_states(make(), data['states'])
arrays = {}
for prefix, result in (('local_', detailed), ('state_', states)):
    for key, value in result.items():
        arrays[prefix + key] = value.astype(str) if key == 'message' else value
arrays['fast_status'] = fast['status']
arrays['fast_actuators'] = fast['actuators']
np.savez_compressed(out, **arrays)
machine = make()
try:
    import path_point_evaluator as ppe
    fingerprint = ppe.machine_config_fingerprint(machine)
except Exception as exc:
    fingerprint = f'unavailable: {exc}'
print(json.dumps({'descriptor': kr.geometry_descriptor(machine),
                  'ppe_machine_fingerprint': fingerprint,
                  'seconds_detailed': t_detailed, 'seconds_fast': t_fast}))
'''


# --------------------------------------------------------------------------
# extract
# --------------------------------------------------------------------------

def halton(index, base):
    """Copy of ``fiveaxis_headless.halton`` (deterministic, [0, 1))."""
    result, factor = 0.0, 1.0 / base
    while index:
        index, digit = divmod(index, base)
        result += digit * factor
        factor /= base
    return result


def mesh_state(index: int):
    g = MESH_GENERATION
    i = index + 1
    return (g['workspace_mm'] * halton(i, 2), g['workspace_mm'] * halton(i, 3),
            g['z_min'] + (g['z_max'] - g['z_min']) * halton(i, 5),
            g['max_sampled_tilt_deg'] * halton(i, 7), 360.0 * halton(i, 11))


def extract(db_path: Path, out: Path, every: int = 1) -> dict:
    conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        'SELECT sample_id, test_type, origin, source_status, status, kinematic_status, '
        'collision_kind, local_x, local_y, local_z, normal_x, normal_y, normal_z, tilt_deg, '
        'azimuth_deg, machine_x, machine_y, z1, z2, z3, extra_json, duplicate_of, split, '
        f'path_group, valid FROM samples WHERE {REJECTED_WHERE} ORDER BY sample_id').fetchall()
    total_samples = conn.execute('SELECT COUNT(*) FROM samples').fetchone()[0]
    rows = rows[::every]  # every > 1 only for smoke tests
    conn.close()
    meta, local_xyz, local_normal, states = [], [], [], []
    mesh_input_check = Counter()
    for r in rows:
        item = {k: r[k] for k in ('sample_id', 'test_type', 'origin', 'source_status', 'status',
                                  'kinematic_status', 'collision_kind', 'duplicate_of',
                                  'split', 'path_group', 'valid')}
        item['stored_z'] = None if r['z1'] is None else [r['z1'], r['z2'], r['z3']]
        if r['test_type'] == 'mesh_sweep':
            index = int(json.loads(r['extra_json'] or '{}').get('index'))
            state = mesh_state(index)
            same_xy = (r['machine_x'] is not None and abs(state[0] - r['machine_x']) <= 1e-9
                       and abs(state[1] - r['machine_y']) <= 1e-9)
            mesh_input_check['xy_match' if same_xy else 'xy_mismatch'] += 1
            item.update(kind='state', row=len(states), mesh_index=index)
            states.append(state)
        elif None not in (r['local_x'], r['local_y'], r['local_z']) and (
                None not in (r['normal_x'], r['normal_y'], r['normal_z'])
                or None not in (r['tilt_deg'], r['azimuth_deg'])):
            if r['normal_x'] is not None:
                normal = (r['normal_x'], r['normal_y'], r['normal_z'])
                item['orientation_source'] = 'normal'
            else:
                normal = tuple(kr.normals_from_angles([r['tilt_deg']], [r['azimuth_deg']])[0])
                item['orientation_source'] = 'tilt_azimuth'
            item.update(kind='local', row=len(local_xyz))
            local_xyz.append((r['local_x'], r['local_y'], r['local_z']))
            local_normal.append(normal)
        else:
            item.update(kind='none', row=None)
        meta.append(item)
    arrays = {'local_xyz': np.asarray(local_xyz, float).reshape(-1, 3),
              'local_normal': np.asarray(local_normal, float).reshape(-1, 3),
              'states': np.asarray(states, float).reshape(-1, 5)}
    h = hashlib.sha256()
    for key in sorted(arrays):
        h.update(key.encode())
        h.update(np.ascontiguousarray(arrays[key]).tobytes())
    out.mkdir(parents=True, exist_ok=True)
    np.savez(out / 'inputs.npz', **arrays)
    info = {'db': str(db_path), 'db_total_samples': total_samples,
            'rejected_where': REJECTED_WHERE, 'rejected_samples': len(meta),
            'kinds': dict(Counter(m['kind'] for m in meta)),
            'local_targets': len(local_xyz), 'mesh_states': len(states),
            'unique_local_orientations': int(len(np.unique(arrays['local_normal'], axis=0))),
            'mesh_input_check': dict(mesh_input_check), 'mesh_generation': MESH_GENERATION,
            'input_hash': h.hexdigest(), 'every': every}
    (out / 'samples.json').write_text(json.dumps(meta))
    (out / 'extract.json').write_text(json.dumps(info, indent=1))
    return info


# --------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------

def jobs():
    yield 'KIN-OLD.r1', 'old', None
    yield 'KIN-OLD.r2', 'old', None
    yield 'KIN-NEW.r1', 'new', None
    yield 'KIN-NEW.r2', 'new', None
    for spec in kr.all_factor_specs():
        yield f'factor-{kr.spec_label(spec)}', 'new', spec


def run(out: Path, workers: int = 4, work: Path | None = None) -> dict:
    if not ablation.reference_available(REFERENCE_COMMIT):
        raise SystemExit(f'BLOCKED: a {REFERENCE_COMMIT} referencia-commit nem érhető el')
    tmp = tempfile.TemporaryDirectory(prefix='kin02-')
    base = work or Path(tmp.name)
    dirs = {'old': ablation.build_variant(base, 'old', 'new'),
            'new': ablation.build_variant(base, 'new', 'new')}
    hashes = {k: {name: ablation._sha(d / name) for name in ablation.KINEMATICS_GROUP
                  + ('radial_geometry.py',)} for k, d in dirs.items()}
    inputs = out / 'inputs.npz'

    def one(job):
        name, code, spec = job
        started = time.time()
        result = subprocess.run(
            [sys.executable, '-E', '-c', _WORKER, str(dirs[code]), str(KR_PATH), str(inputs),
             json.dumps(spec), str(out / f'{name}.npz')],
            cwd=str(dirs[code]), capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f'{name}: {result.stderr[-2000:]}')
        meta = json.loads(result.stdout.strip().splitlines()[-1])
        meta.update(code=code, spec=spec, wall_seconds=round(time.time() - started, 1))
        print(f'{name} kész ({meta["wall_seconds"]} s)', flush=True)
        return name, meta

    with ThreadPoolExecutor(max_workers=workers) as pool:
        metas = dict(pool.map(one, list(jobs())))
    info = {'reference_commit': REFERENCE_COMMIT, 'file_hashes': hashes, 'jobs': metas,
            'python': sys.version.split()[0], 'numpy': np.__version__}
    (out / 'run.json').write_text(json.dumps(info, indent=1))
    tmp.cleanup()
    return info


# --------------------------------------------------------------------------
# analyze
# --------------------------------------------------------------------------

def _same(a, b):
    return np.array_equal(a, b, equal_nan=True) if a.dtype.kind == 'f' else np.array_equal(a, b)


def _names(codes):
    return [kr.STATUS_NAMES[c] for c in codes]


def _matrix(a, b):
    return {f'{x}->{y}': n for (x, y), n in sorted(Counter(zip(_names(a), _names(b))).items())}


def config_record(info_run, name):
    meta = info_run['jobs'][f'{name}.r1']
    code = meta['code']
    descriptor = meta['descriptor']
    payload = {'descriptor': descriptor, 'files': info_run['file_hashes'][code],
               'source': REFERENCE_COMMIT if code == 'old' else 'working-tree'}
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]
    return {'name': name, 'version': f'{name}@{payload["source"]}#{fingerprint}',
            'kinematic_fingerprint': fingerprint, 'ppe_machine_fingerprint':
            meta['ppe_machine_fingerprint'], **payload}


def cause_text(m, old, new, factor):
    """Traceable cause of one rejected sample (Hungarian wording, stable codes)."""
    if m['kind'] == 'none':
        return 'NEM_ÉRTÉKELHETŐ', 'hiányzó lokális XYZ vagy orientáció a forrásban'
    if old == 'ERROR' or new == 'ERROR':
        return 'HIBA', 'a megoldó kivételt dobott (ld. üzenet)'
    old_r, new_r = old in ('ACTUATOR_LIMIT', 'WORKSPACE_LIMIT', 'UNREACHABLE', 'TILT_LIMIT'), \
        new in ('ACTUATOR_LIMIT', 'WORKSPACE_LIMIT', 'UNREACHABLE', 'TILT_LIMIT')
    if new_r and not old_r:
        return 'GEOMETRIA_ÚJ_ELUTASÍT', f'új geometria: {factor}'
    if old_r and not new_r:
        return 'GEOMETRIA_ÚJ_ELFOGAD', f'új geometria: {factor}'
    if old_r and new_r:
        return 'KINEMATIKA_MINDKÉT_KONFIG', f'{old} / {new}'
    source = m['source_status']
    if source == 'COLLISION' or m['status'] == 'COLLISION':
        return 'ÜTKÖZÉSI_MODELL', f'kinematikailag elérhető mindkét konfigurációban; ' \
            f'tárolt ütközés: {m["collision_kind"] or "ismeretlen"}'
    if source == 'SURFACE_INACCESSIBLE':
        return 'FELÜLETI_SZABÁLY', 'alsó félgömb (lefelé néző felületi normál), nem gépgeometria'
    if source == 'TILT_OUT_OF_LIMITS':
        return 'DŐLÉSI_SZABÁLY', 'felületi normál dőlése > max_tilt (45°), mindkét konfigurációban azonos'
    return 'NEM_REPRODUKÁLT', f'tárolt {source}, de mindkét konfigurációban kinematikailag elérhető'


def analyze(out: Path) -> dict:
    meta = json.loads((out / 'samples.json').read_text())
    info_run = json.loads((out / 'run.json').read_text())
    extract_info = json.loads((out / 'extract.json').read_text())
    res = {name: dict(np.load(out / f'{name}.npz', allow_pickle=False))
           for name in info_run['jobs']}
    report = {'extract': extract_info, 'configs': {n: config_record(info_run, n)
                                                    for n in CONFIGS}}
    # Reproducibility: two independent interpreters, bit-identical arrays.
    reproducible = {}
    for name in CONFIGS:
        r1, r2 = res[f'{name}.r1'], res[f'{name}.r2']
        diff = [k for k in r1 if not _same(r1[k], r2[k])]
        reproducible[name] = {'identical': not diff, 'different_arrays': diff}
    report['reproducibility'] = reproducible
    # Code equivalence: new code with old parameters == old code (and new == NNN).
    equivalence = {}
    for name, label in (('KIN-OLD', 'ooo'), ('KIN-NEW', 'NNN')):
        a, b = res[f'{name}.r1'], res[f'factor-{label}']
        status_keys = ('local_status', 'fast_status', 'state_status')
        equivalence[f'{name}=={label}'] = {
            'status_identical': {k: bool(np.array_equal(a[k], b[k])) for k in status_keys},
            'status_differences': {k: int(np.sum(a[k] != b[k])) for k in status_keys},
            'max_motor_diff_mm': float(np.nanmax(np.abs(np.r_[
                a['local_motors'] - b['local_motors'], a['state_motors'] - b['state_motors']]),
                initial=0.0)) if len(a['local_motors']) else 0.0,
        }
    report['code_equivalence'] = equivalence
    # Fast vs detailed, per configuration (local targets only).
    fast_detailed = {}
    flipped = res['KIN-NEW.r1']['local_normal_flipped']
    for name in CONFIGS:
        r = res[f'{name}.r1']
        det, fast = r['local_status'], r['fast_status']
        agree = det == fast
        both_ok = (det == kr.OK) & (fast == kr.OK)
        diff = np.abs(r['local_motors'] - r['fast_actuators'])[both_ok]
        cand = np.abs(r['local_candidate_motors'] - r['fast_actuators'])
        cand = cand[np.isfinite(cand).all(axis=1)]
        disagreements = Counter()
        for k in np.flatnonzero(~agree):
            cls = ('lefelé_néző_normál' if flipped[k] else 'egyéb')
            disagreements[f'{cls}: {kr.STATUS_NAMES[fast[k]]}(gyors) vs '
                          f'{kr.STATUS_NAMES[det[k]]}(részletes)'] += 1
        fast_detailed[name] = {
            'samples': int(len(det)), 'agree': int(agree.sum()),
            'agree_upward_normals': int(agree[~flipped].sum()),
            'upward_normals': int((~flipped).sum()),
            'matrix': _matrix(fast, det),
            'disagreements': dict(disagreements),
            'max_actuator_diff_ok_mm': float(diff.max()) if diff.size else None,
            'max_candidate_actuator_diff_mm': float(cand.max()) if cand.size else None,
            'seconds_fast': info_run['jobs'][f'{name}.r1']['seconds_fast'],
            'seconds_detailed': info_run['jobs'][f'{name}.r1']['seconds_detailed'],
        }
    report['fast_vs_detailed'] = fast_detailed
    # Round trip and actuator limits.
    checks = {}
    for name in CONFIGS:
        r = res[f'{name}.r1']
        limits = tuple(info_run['jobs'][f'{name}.r1']['descriptor']['actuator_limits_mm'])
        local = {k[6:]: v for k, v in r.items() if k.startswith('local_')}
        state = {k[6:]: v for k, v in r.items() if k.startswith('state_')}
        checks[name] = {
            'local_roundtrip': kr.roundtrip_summary(local),
            'state_roundtrip': kr.roundtrip_summary(state),
            'local_actuator_limits': kr.actuator_limit_check(local['status'],
                                                             local['candidate_motors'], limits),
            'state_actuator_limits': kr.actuator_limit_check(state['status'],
                                                             state['candidate_motors'], limits),
            'fast_actuator_limits': kr.actuator_limit_check(r['fast_status'],
                                                            r['fast_actuators'], limits),
            'local_status': dict(Counter(_names(r['local_status']))),
            'state_status': dict(Counter(_names(r['state_status']))),
        }
    report['checks'] = checks
    # Per-sample attribution.
    old, new = res['KIN-OLD.r1'], res['KIN-NEW.r1']
    patterns = {kr.spec_label(spec): None for spec in kr.all_factor_specs()}
    local_patterns = {lab: res[f'factor-{lab}']['local_status'] for lab in patterns}
    state_patterns = {lab: res[f'factor-{lab}']['state_status'] for lab in patterns}
    local_cause = kr.factor_causes(local_patterns) if len(old['local_status']) else []
    state_cause = kr.factor_causes(state_patterns) if len(old['state_status']) else []
    rows = []
    summary = defaultdict(Counter)
    by_cause = Counter()
    reproduction = defaultdict(Counter)
    stored_z = defaultdict(list)
    for m in meta:
        kind, i = m['kind'], m['row']
        if kind == 'none':
            o = n = of = nf = '-'
            factor = '-'
        else:
            prefix = 'local_' if kind == 'local' else 'state_'
            o = kr.STATUS_NAMES[old[prefix + 'status'][i]]
            n = kr.STATUS_NAMES[new[prefix + 'status'][i]]
            of = kr.STATUS_NAMES[old['fast_status'][i]] if kind == 'local' else '-'
            nf = kr.STATUS_NAMES[new['fast_status'][i]] if kind == 'local' else '-'
            factor = (local_cause if kind == 'local' else state_cause)[i]
            if m['stored_z'] is not None:
                cand = old[prefix + 'candidate_motors'][i]
                if np.isfinite(cand).all():
                    stored_z[m['test_type']].append(float(np.max(np.abs(cand - m['stored_z']))))
            if m['source_status'] in KINEMATIC_SOURCE:
                for cfg, value in (('KIN-OLD', o), ('KIN-NEW', n)):
                    hit = value in ('ACTUATOR_LIMIT', 'WORKSPACE_LIMIT', 'UNREACHABLE',
                                    'TILT_LIMIT')
                    reproduction[f'{m["test_type"]}:{m["source_status"]}'][
                        f'{cfg}:{"reprodukált" if hit else "nem"}'] += 1
        code, text = cause_text(m, o, n, factor)
        summary[f'{m["test_type"]}:{m["source_status"]}'][code] += 1
        by_cause[code] += 1
        rows.append([m['sample_id'], m['test_type'], m['origin'], m['source_status'],
                     m['status'], kind, o, n, of, nf, factor, code, text,
                     m['duplicate_of'] is not None])
    report['attribution'] = {
        'by_cause': dict(by_cause.most_common()),
        'by_source': {k: dict(v.most_common()) for k, v in sorted(summary.items())},
        'factor_causes': {
            'local': dict(Counter(c for c in local_cause if c != 'none')),
            'state': dict(Counter(c for c in state_cause if c != 'none'))},
        'transition_local': _matrix(old['local_status'], new['local_status']),
        'transition_state': _matrix(old['state_status'], new['state_status']),
    }
    report['stored_verdict_reproduction'] = {k: dict(v) for k, v in sorted(reproduction.items())}
    report['stored_actuator_reproduction_old'] = {
        k: {'n': len(v), 'max_abs_diff_mm': max(v), 'within_1e-6': sum(x <= 1e-6 for x in v)}
        for k, v in stored_z.items()}
    with (out / 'kin02_per_sample.csv').open('w', newline='', encoding='utf-8') as handle:
        writer = csv.writer(handle)
        writer.writerow(['sample_id', 'test_type', 'origin', 'source_status', 'status', 'kind',
                         'kin_old_detailed', 'kin_new_detailed', 'kin_old_fast', 'kin_new_fast',
                         'factor_cause', 'cause_code', 'cause', 'duplicate'])
        writer.writerows(rows)
    (out / 'kin02_results.json').write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return report


# --------------------------------------------------------------------------
# store
# --------------------------------------------------------------------------

def _db_modules():
    sys.path.insert(0, str(LEARNING.parent))
    from learning import database, records, audit  # noqa: E402
    return database, records, audit


def build_records(out: Path, name: str, config_id: str, records, reproducible: bool,
                  report: dict):
    """One record per evaluated, non-duplicate rejected sample for ``name``."""
    meta = json.loads((out / 'samples.json').read_text())
    r = dict(np.load(out / f'{name}.r1.npz', allow_pickle=False))
    fast_ok = report['fast_vs_detailed'][name]
    with (out / 'kin02_per_sample.csv').open(encoding='utf-8') as handle:
        rows = {m['sample_id']: m for m in csv.DictReader(handle)}
    descriptor = report['configs'][name]['descriptor']
    with np.load(out / 'inputs.npz') as data:
        inputs = dict(data)
    out_records = []
    for seq, m in enumerate(x for x in meta if x['kind'] != 'none' and x['duplicate_of'] is None):
        i, local = m['row'], m['kind'] == 'local'
        prefix = 'local_' if local else 'state_'
        code = int(r[prefix + 'status'][i])
        status_name = kr.STATUS_NAMES[code]
        fast_name = kr.STATUS_NAMES[int(r['fast_status'][i])] if local else None
        agree = (not local) or fast_name == status_name
        verified = reproducible and agree and code != kr.ERROR
        status = {'ACTUATOR_LIMIT': 'UNREACHABLE', 'WORKSPACE_LIMIT': 'UNREACHABLE',
                  'UNREACHABLE': 'UNREACHABLE'}.get(status_name, 'UNKNOWN')
        kin_status = {'OK': 'KINEMATIC_OK', 'TILT_LIMIT': 'TILT_POLICY'}.get(status_name,
                                                                            status_name)
        reasons = []
        if not reproducible:
            reasons.append('két független futás eltér')
        if local and not agree:
            reasons.append(f'gyors ({fast_name}) ≠ részletes ({status_name})')
        message = str(r[prefix + 'message'][i])
        rec = records.SampleRecord(
            test_type=m['test_type'], origin=f'engine:{kr.KIN02_RULES}', seq=seq,
            status=status, verified=verified, generation='KIN-02',
            kinematic_status=kin_status, collision_status='NOT_CHECKED',
            config_id=config_id, rules_version=kr.KIN02_RULES, software_version='2.0.11',
            source_ref=f'sample:{m["sample_id"]}', path_group=m['path_group'],
            reason='; '.join([message] + reasons) if (message or reasons) else None,
            extra={'source_sample_id': m['sample_id'], 'kin02_config': name,
                   'source_status': m['source_status'], 'fast_status': fast_name,
                   'cause_code': rows[str(m['sample_id'])]['cause_code'],
                   'factor_cause': rows[str(m['sample_id'])]['factor_cause'],
                   'normal_flipped': bool(r[prefix + 'normal_flipped'][i]),
                   'ik_roundtrip_mm': _num(r[prefix + 'ik_roundtrip_mm'][i]),
                   'candidate_motors': [_num(v) for v in r[prefix + 'candidate_motors'][i]],
                   'workspace_mm': descriptor['workspace_x_mm'][1]})
        if local:
            rec.local_x, rec.local_y, rec.local_z = (float(v) for v in inputs['local_xyz'][i])
            rec.normal_x, rec.normal_y, rec.normal_z = (float(v) for v in
                                                        inputs['local_normal'][i])
        else:
            x, y, h, tilt, azimuth = (float(v) for v in inputs['states'][i])
            rec.tilt_deg, rec.azimuth_deg = tilt, azimuth
            rec.extra['mesh_state'] = {'x': x, 'y': y, 'h': h}
            rec.machine_x, rec.machine_y = x, y
        motors = r[prefix + 'motors'][i]
        if np.isfinite(motors).all():
            rec.z1, rec.z2, rec.z3 = (float(v) for v in motors)
            head = r[prefix + 'head'][i]
            rec.machine_x, rec.machine_y, rec.machine_z = (float(v) for v in head)
            if local:
                rec.tilt_deg = _num(r['local_actual_tilt_deg'][i])
                rec.azimuth_deg = _num(r['local_actual_azimuth_deg'][i])
            rec.actual_tilt_deg = _num(r[prefix + 'actual_tilt_deg'][i])
            rec.actual_azimuth_deg = _num(r[prefix + 'actual_azimuth_deg'][i])
            rec.position_error_mm = _num(r[prefix + 'position_error_mm'][i])
            rec.orientation_error_deg = _num(r[prefix + 'orientation_error_deg'][i])
        out_records.append(rec)
    return out_records


def _num(value):
    value = float(value)
    return value if math.isfinite(value) else None


def store(db_path: Path, out: Path, *, backup: bool = True) -> dict:
    database, records, audit = _db_modules()
    report = json.loads((out / 'kin02_results.json').read_text())
    result = {}
    if backup:
        result['backup'] = str(audit.backup(db_path))
    db = database.LearningDatabase(db_path)
    try:
        before = db.count()
        active_before = db.get_meta('active_config')
        for name in CONFIGS:
            cfg = report['configs'][name]
            config_id = db.register_config(
                machine_fingerprint=cfg['kinematic_fingerprint'],
                rules_version=kr.KIN02_RULES,
                coverage={'kinematics': 'APPROXIMATE', 'collision_geometry': 'MISSING'},
                required=('kinematics', 'collision_geometry'),
                description=json.dumps({'version': cfg['version'], 'source': cfg['source'],
                                        'descriptor': cfg['descriptor'], 'files': cfg['files'],
                                        'ppe_machine_fingerprint':
                                            cfg['ppe_machine_fingerprint']},
                                       sort_keys=True))
            run_id = f'kin02-{name}-{report["extract"]["input_hash"][:12]}'
            existing = db.count('run_id = ?', (run_id,))
            reproducible = report['reproducibility'][name]['identical']
            recs = build_records(out, name, config_id, records, reproducible, report)
            db.start_run(test_type='kinematic_reference', origin=f'engine:{kr.KIN02_RULES}',
                         run_id=run_id, generation='KIN-02', config_id=config_id,
                         software_version='2.0.11', rules_version=kr.KIN02_RULES,
                         parameters={'config': cfg['version'], 'nozzle_z': 0.0,
                                     'auto_nozzle_z': False,
                                     'input_hash': report['extract']['input_hash']})
            inserted = 0
            for start in range(0, len(recs), 5000):
                inserted += db.insert_samples(run_id, recs[start:start + 5000])
            with db.conn:
                # Same split as the source sample (same location → no leakage);
                # not the active configuration (that is the user's decision).
                db.conn.execute(
                    'UPDATE samples SET split = (SELECT s.split FROM samples s WHERE '
                    "s.sample_id = json_extract(samples.extra_json, '$.source_sample_id')), "
                    "config_current = 0, version_mismatch = 'config' WHERE run_id = ?",
                    (run_id,))
            db.finish_run(run_id)
            result[name] = {'config_id': config_id, 'run_id': run_id, 'records': len(recs),
                            'inserted': inserted, 'already_present': existing,
                            'verified': sum(r.verified for r in recs)}
        result['rows_before'] = before
        result['rows_after'] = db.count()
        result['active_config_unchanged'] = db.get_meta('active_config') == active_before
        result['safe_rows'] = db.count("status = 'SAFE'")
        result['kin02_status'] = {f'{r[0]}:{r[1]}:{r[2]}': r[3] for r in db.conn.execute(
            "SELECT json_extract(extra_json, '$.kin02_config'), status, kinematic_status, "
            "COUNT(*) FROM samples WHERE generation = 'KIN-02' GROUP BY 1, 2, 3")}
    finally:
        db.close()
    (out / 'store.json').write_text(json.dumps(result, indent=1, ensure_ascii=False))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('step', choices=('extract', 'run', 'analyze', 'store', 'all'))
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--no-store', action='store_true')
    parser.add_argument('--every', type=int, default=1, help='csak füstteszthez')
    args = parser.parse_args()
    steps = (['extract', 'run', 'analyze'] + ([] if args.no_store else ['store'])
             if args.step == 'all' else [args.step])
    for step in steps:
        started = time.time()
        if step == 'extract':
            value = extract(args.db, args.out, args.every)
        elif step == 'run':
            value = run(args.out, args.workers)
            value = {k: v['wall_seconds'] for k, v in value['jobs'].items()}
        elif step == 'analyze':
            value = analyze(args.out)
            value = {k: value[k] for k in ('reproducibility', 'code_equivalence')}
            value['by_cause'] = json.loads((args.out / 'kin02_results.json').read_text())[
                'attribution']['by_cause']
        else:
            value = store(args.db, args.out)
        print(step, round(time.time() - started, 1), 's', json.dumps(value, ensure_ascii=False,
                                                                     default=str)[:3000],
              flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
