#!/usr/bin/env python3
"""EVOLVE-02A – bounded steady-state evolutionary 5D travel-path optimizer (headless).

Commands (output: headless_results/evolve_02a/<machine_fingerprint>/...)
  preflight   read-only: profile SHA, API, TASK-02.7.6B engine / sources / Klipper unchanged
              → PREFLIGHT.json (BLOCKED / INCOMPATIBLE_API ⇒ exit 2, nothing changed)
  gate1       gate I: API pass-through, targeted fixed-head regression (02.7.6A.1 cases),
              hidden_interior_clearance rejection, UNRESOLVED / missing geometry / identity,
              fixed ends / E = 0 / duplicates, unit tests → gates/gate1.json
  run         one optimization run → <run_id>/ (BASELINE, run_config, elite_paths, best_path,
              progress_summary, metrics, checkpoint, verification, EVOLVE-02A_REPORT.md);
              SIGINT / SIGTERM → checkpoint, exit 130; --resume continues a compatible run
  gate2       gate II: 20 and 100 candidates on 3 problems, serial vs parallel identity
  interrupt   SIGINT + resume; foreign machine / objective / rule refused
  gate3       gate III: final runs (≤ 500 candidates or 30 min each), fresh verification,
              benchmark, interrupt test, full regression, verify → gates/gate3.json
  tests       every existing test suite with exit codes
  verify      protected sources / profile / TASK-02.7.6B engine / Klipper files unchanged
  report      EVOLVE-02A_REPORT.md
No G-code, no machine motion, no change to the validator, profile, kinematics, geometry or
Klipper files; no unbounded evolution; nothing starts EVOLVE-02B or PATH-POST-01.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import resource
import shutil
import signal
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
for p in (str(SOURCE), str(ROOT / 'scripts')):
    if p not in sys.path:
        sys.path.insert(0, p)

import task_02_07_06b as t6b                                       # noqa: E402
from core.learning import evolve_operators as ops                  # noqa: E402
from core.learning import evolve_path as ep                        # noqa: E402
from core.machine import motion_5d as m5                           # noqa: E402

FP = m5.EXPECTED_FINGERPRINT
HR = ROOT / 'headless_results'
OUT_BASE = Path(os.environ.get('EVOLVE_02A_OUT_BASE', HR / 'evolve_02a' / FP))
INSTR_NAME = 'EVOLVE-02A_TELJES_Codex_utasitas.md'
# docs/instructions/ first, then the legacy root location; a missing file is recorded
# (instructions_complete = False), it does not stop the preflight (SOURCE-VALIDATION)
INSTR = next((p for p in (ROOT / 'docs' / 'instructions' / INSTR_NAME, ROOT / INSTR_NAME)
              if p.is_file()), None)
GATES = OUT_BASE / 'gates'
B6 = HR / 'task_02_07_06b' / FP / 'm5d-3f392b44ff9ec0e297c9'
S = 'versions/v2.0.11/source/core'
PROFILE_JSON = 'versions/v2.0.11/config/fiveaxis_machine_geometry_v1_2.json'
NEW_FILES = (f'{S}/learning/evolve_path.py', f'{S}/learning/evolve_operators.py',
             f'{S}/learning/test_evolve_path.py', 'scripts/evolve_02a.py',
             'scripts/evolve_02a_report.py')
INSPECTED = {
    'motion_5d.py (TASK-02.7.6B)': f'{S}/machine/motion_5d.py',
    'motion_5d_bound.py (GEOM_BOUND_5D_V1)': f'{S}/machine/motion_5d_bound.py',
    'motion_bound.py (GEOM_BOUND_V2)': f'{S}/machine/motion_bound.py',
    'motion_transition.py (TASK-02.7.6A)': f'{S}/machine/motion_transition.py',
    'machine_geometry.py': f'{S}/machine/machine_geometry.py',
    'kinematics.py': f'{S}/machine/kinematics.py',
    'TASK-02.7.6B report': str((B6 / 'TASK-02_07_06B_REPORT.md').relative_to(ROOT)),
    'v1.2 profile JSON': PROFILE_JSON,
}
B6_NEW_FILES = (f'{S}/machine/motion_5d.py', f'{S}/machine/motion_5d_bound.py',
                f'{S}/machine/test_motion_5d.py', 'scripts/task_02_07_06b.py')
B6_EVIDENCE = ('regression_results.json', 'benchmark.json', 'determinism.json',
               'motion_5d_summary.json', 'GEOMETRY_BASELINE_CHECK.json', 'VERIFY.json',
               'violations_tier_10000.jsonl', 'TASK-02_07_06B_REPORT.md')
REQUIRED_RUN_FILES = ('BASELINE.json', 'run_config.json', 'elite_paths.json', 'best_path.json',
                      'progress_summary.json', 'metrics.json', 'checkpoint.json',
                      'verification.json', 'EVOLVE-02A_REPORT.md')
STOP = {'flag': False, 'signal': None}
EXIT_INTERRUPTED, EXIT_INCOMPATIBLE, EXIT_BLOCKED, EXIT_NO_SEED, EXIT_EXISTS = 130, 3, 2, 5, 4


def utc():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


sha256 = t6b.sha256
rj = ep.read_json


def wj(path, data):
    return ep.atomic_write_json(path, data)


def rel(p):
    try:
        return str(Path(p).resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def _on_signal(signum, _frame):
    STOP['flag'], STOP['signal'] = True, signum


def rusage():
    s = resource.getrusage(resource.RUSAGE_SELF)
    c = resource.getrusage(resource.RUSAGE_CHILDREN)
    div = 1024 * 1024 if sys.platform == 'darwin' else 1024
    return {'cpu_self_s': s.ru_utime + s.ru_stime, 'cpu_children_s': c.ru_utime + c.ru_stime,
            'rss_peak_self_mb': round(s.ru_maxrss / div, 1),
            'rss_peak_children_mb': round(c.ru_maxrss / div, 1)}


class _EngineHolder:
    """What the TASK-02.7.6B regression helpers need (``.engine``)."""

    def __init__(self, engine):
        self.engine = engine


# ---------------------------------------------------------------------------
# preflight (read-only, spec §1 / gate 1)
# ---------------------------------------------------------------------------

def cmd_preflight(_args=None, quiet=False):
    eng = m5.engine_for()
    api = ep.api_check(eng)
    base6 = rj(B6 / 'GEOMETRY_BASELINE_CHECK.json') or {}
    ver6 = rj(B6 / 'VERIFY.json') or {}
    summ6 = rj(B6 / 'motion_5d_summary.json') or {}
    inspected = {k: {'path': v, 'exists': (ROOT / v).is_file(),
                     'sha256': sha256(ROOT / v) if (ROOT / v).is_file() else None}
                 for k, v in INSPECTED.items()}
    prot = {}
    for k, r in t6b.PROTECTED.items():
        now = sha256(ROOT / r) if (ROOT / r).is_file() else None
        prot[k] = {'path': r, 'b6_baseline': base6.get('protected_sha256', {}).get(k),
                   'now': now}
        prot[k]['unchanged'] = now == prot[k]['b6_baseline']
    b6files = {f: {'b6': ver6.get('new_files', {}).get(f),
                   'now': sha256(ROOT / f) if (ROOT / f).is_file() else None}
               for f in B6_NEW_FILES}
    for v in b6files.values():
        v['unchanged'] = v['b6'] == v['now']
    b6_engine = summ6.get('method', {}).get('engine_sha256')
    kl_now, kl_b6 = t6b.klipper_state(), base6.get('klipper_files')
    checks = {
        'instructions_complete': INSTR is not None and INSTR.read_text(
            encoding='utf-8').rstrip('\n').splitlines()[-1:] == ['END EVOLVE-02A'],
        'profile_sha256': sha256(ROOT / PROFILE_JSON) == m5.EXPECTED_CONFIG_SHA256,
        'machine_fingerprint': eng.identity['machine_fingerprint'] == FP,
        'api': api['status'] == ep.OK,
        'geometry_a_baseline': bool(eng.baseline['passed']),
        'inspected_sources_exist': all(v['exists'] for v in inspected.values()),
        'protected_unchanged_since_6b': all(v['unchanged'] for v in prot.values()),
        'motion_5d_sources_unchanged_since_6b': all(v['unchanged'] for v in b6files.values()),
        'engine_sha256_equals_6b': eng.engine_sha256 == b6_engine,
        'klipper_unchanged_since_6b': kl_now == kl_b6,
    }
    b = eng.baseline
    status = ep.OK if all(checks.values()) else (
        ep.INCOMPATIBLE_API if api['status'] == ep.INCOMPATIBLE_API else ep.BLOCKED)
    prev = rj(OUT_BASE / 'PREFLIGHT.json')
    out = {
        'created_utc': utc(), 'task': 'EVOLVE-02A', 'status': status, 'checks': checks,
        'api': api, 'identity': eng.identity, 'engine_sha256': eng.engine_sha256,
        'engine_sha256_6b': b6_engine, 'method': eng.method,
        'physical_model': {
            'beam': b['beam'], 'beam_rule': 'beam_y = head_y + 10 mm; GantryBeam(axis="x", '
            'head_offset_mm=-10); beam spans X (420 mm), travels in Y; world +Z down',
            'beam_checks': {k: b['checks'][k] for k in (
                'beam_spans_x_travels_y_offset_minus10', 'registry_beam_follows_head_y_plus_10',
                'registry_head_parts_translate_with_head_xy', 'world_z_down')},
            'actuator_limits_mm': b['actuator_limits_mm'], 'max_tilt_deg': b['max_tilt_deg'],
            'workspace_mm': [list(eng.ws_x), list(eng.ws_y)],
            'nozzle_tip_world_z_mm': b['nozzle_tip_world_z_mm'],
            'missing_geometry': b['missing_geometry'],
            'klipper_note': 'a Klipper printer.cfg szándékosan egyszerűsített, a virtuális '
                            'gépet nem módosítja (CONFIG-SYNC-01 rev1)'},
        'numeric_conditions': {'F1': 'libm sin/cos/tan ≤ 1e-15 (feltevés)',
                               'F2': 'FK + doboztávolság ≤ EVAL_MARGIN 1e-9 mm (feltevés)'},
        'qualification': m5.QUALIFICATION, 'controller_execution': m5.CONTROLLER_EXECUTION,
        'inspected': inspected, 'protected': prot, 'motion_5d_sources': b6files,
        'b6_evidence': {f: sha256(B6 / f) for f in B6_EVIDENCE if (B6 / f).is_file()},
        'klipper_files': kl_now,
        # the first preflight snapshot is the reference for the final verify
        'source_snapshot': (prev or {}).get('source_snapshot') or t6b.source_snapshot(),
        'source_snapshot_created_utc': (prev or {}).get('source_snapshot_created_utc') or utc(),
    }
    wj(OUT_BASE / 'PREFLIGHT.json', out)
    if not quiet:
        for k, v in checks.items():
            print('OK ' if v else 'BAD', k)
        print('preflight', status)
    return 0 if status == ep.OK else EXIT_BLOCKED


# ---------------------------------------------------------------------------
# one optimization run
# ---------------------------------------------------------------------------

def build_config(args):
    cfg = ep.default_run_config(args.problem, seed=args.seed, candidate_budget=args.budget,
                                label=args.label or '')
    cfg['max_wall_seconds'] = float(args.wall)
    cfg['patience'] = int(args.patience)
    cfg['segment_eval_budget'] = int(args.segment_budget)
    for item in args.weight or []:
        k, v = item.split('=')
        cfg['objective']['weights'][k] = float(v)
    return cfg


def run_id_of(cfg, identity_sha256):
    c = json.loads(json.dumps(cfg))
    c['objective'].pop('normalisation', None)
    return 'ev2a-' + ep.sha({'cfg': c, 'identity': identity_sha256})[:20]


def _compact_seed_record(c, ev):
    return {'candidate_id': c.candidate_id, 'origin': c.origin, 'status': ev['status'],
            'reason': ev['reason'], 'objectives': ev['objectives'],
            'waypoints': [list(w) for w in c.waypoints],
            'segments': [{k: s[k] for k in ('segment_id', 'status', 'certificates',
                                            'certified_slack_lb_mm')} for s in ev['segments']]}


def _ckpt(out, opt, status, wall_used, complete=False, extra=None):
    data = {'status': status, 'complete': bool(complete), 'wall_used_s': wall_used,
            'written_utc': utc(), 'state': opt.state(), **(extra or {})}
    data['state_sha256'] = ep.sha(data['state'])
    wj(out / 'checkpoint.json', data)


def verify_fresh(problem, run_cfg, members, identity_sha256):
    """Fresh, cache-free TASK-02.7.6B engine; every segment of every stored path."""
    eng = m5.Motion5DEngine()                    # new instance, not the engine_for cache
    res = []
    all_ok = True
    for name, cand, ev in members:
        recs = [ep.evaluate_segment(eng, q0, q1, cand.context) for q0, q1 in cand.segments()]
        ev2 = ep.evaluate_candidate(cand, problem, identity_sha256, recs, run_cfg['objective'],
                                    ep.model_coverage(eng))
        same_status = ev2['status'] == ev['status'] == ep.FEASIBLE_MODEL
        same_segs = [s['segment_id'] for s in ev2['segments']] == \
            [s['segment_id'] for s in ev['segments']]
        same_obj = ev2['objectives'] == ev['objectives']
        ok = same_status and same_segs and same_obj and all(ep.segment_feasible(r) for r in recs)
        all_ok &= ok
        res.append({'name': name, 'candidate_id': cand.candidate_id, 'ok': ok,
                    'status': ev2['status'], 'same_status': same_status,
                    'same_segment_ids': same_segs, 'same_objectives': same_obj,
                    'segments': len(recs),
                    'certificates': [r['certificate'] for r in recs] if name == 'best' else None,
                    'segment_status': Counter(r['status'] for r in recs)})
    return {'engine': 'fresh Motion5DEngine() (no segment cache, same profile / rule)',
            'engine_sha256': eng.engine_sha256, 'paths': res, 'passed': all_ok,
            'segments_checked': sum(r['segments'] for r in res)}


def _objective_delta(base, best):
    out = {}
    for k in ep.OBJECTIVES:
        b, n = base[k], best[k]
        better = (n < b) if ep.MINIMISE[k] else (n > b)
        out[k] = {'baseline': b, 'best': n, 'delta': n - b,
                  'rel_pct': None if b == 0 else 100.0 * (n - b) / abs(b),
                  'direction': 'min' if ep.MINIMISE[k] else 'max',
                  'change': 'IMPROVED' if better and abs(n - b) > 1e-12 else
                  ('UNCHANGED' if abs(n - b) <= 1e-12 else 'WORSE')}
    return out


def stored_bytes(out):
    return {p.name: p.stat().st_size for p in sorted(out.iterdir()) if p.is_file()}


def persistent_rejected_check(out, keep_ids, baseline_ids):
    """No rejected candidate's path is persisted: every stored PATH (waypoint list) belongs
    to the elite / best; the reject cache holds only [id, reason, expiry] triples and the
    history only best ids (each one was admitted as best when recorded)."""
    bad = []
    el = rj(out / 'elite_paths.json')
    for m in el['members']:
        if m['candidate']['candidate_id'] not in keep_ids:
            bad.append(('elite_paths.json', m['candidate']['candidate_id']))
        if m['evaluation']['status'] != ep.FEASIBLE_MODEL:
            bad.append(('elite_paths.json:not_feasible', m['candidate']['candidate_id']))
    bp = rj(out / 'best_path.json')
    if bp['candidate']['candidate_id'] not in keep_ids or \
            bp['evaluation']['status'] != ep.FEASIBLE_MODEL:
        bad.append(('best_path.json', bp['candidate']['candidate_id']))
    st = rj(out / 'checkpoint.json')['state']
    for m in st['archive']['members'] + [st['archive']['best']]:
        if m['candidate']['candidate_id'] not in keep_ids or \
                m['evaluation']['status'] != ep.FEASIBLE_MODEL:
            bad.append(('checkpoint.json:archive', m['candidate']['candidate_id']))
    for e in st['rejects']['entries']:
        if len(e) != 3 or not isinstance(e[0], str) or not isinstance(e[2], int):
            bad.append(('checkpoint.json:rejects', str(e)[:60]))
    return {'passed': not bad, 'unexpected': bad[:20],
            'reject_cache_entries': len(st['rejects']['entries']),
            'note': 'a BASELINE.json a kiinduló jelöltek tömör eredményét tartja (bizonyíték); '
                    'az elutasítás-cache csak azonosítót, okot és lejáratot tárol'}


def cmd_run(args):
    """Returns (exit code, run dir)."""
    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    STOP['flag'] = False
    t_start = time.time()
    ru0 = rusage()
    eng = m5.engine_for()
    api = ep.api_check(eng)
    problem = ep.synthetic_problems()[args.problem]
    if args.rule:
        problem = ep.PathProblem(problem.name, problem.start_q, problem.goal_q,
                                 ep.PathContext(rule=args.rule), problem.max_waypoints,
                                 problem.seeds, problem.description)
    cfg = build_config(args)
    evaluator = ep.PoolEvaluator(eng, args.processes) if args.processes > 1 else \
        ep.SerialEvaluator(eng)
    try:
        opt = ep.Optimizer(eng, problem, cfg, evaluator)
        run_id = run_id_of(cfg, opt.identity_sha256)
        out = Path(args.resume_dir) if args.resume_dir else OUT_BASE / run_id
        if api['status'] != ep.OK:
            out.mkdir(parents=True, exist_ok=True)
            wj(out / 'progress_summary.json', {'status': api['status'], 'api': api})
            print('BLOCKED', api['status'])
            return EXIT_BLOCKED, out
        wall_used = 0.0
        ck = rj(out / 'checkpoint.json')
        if ck is not None:
            if ck.get('complete') and not args.resume_dir:
                print('kész futás már létezik:', rel(out))
                return 0, out
            if not (args.resume or args.resume_dir):
                print('befejezetlen futás létezik; --resume szükséges:', rel(out))
                return EXIT_EXISTS, out
            stored_cfg = rj(out / 'run_config.json')['run_config']
            cfg['objective']['normalisation'] = stored_cfg['objective'].get('normalisation')
            why = opt.compatible(ck['state'])
            if ck.get('state_sha256') != ep.sha(ck['state']):
                why.append('CHECKPOINT_HASH')
            if why:
                print('INCOMPATIBLE_RUN', why)
                return EXIT_INCOMPATIBLE, out
            if ck.get('complete'):
                print('a futás már kész:', rel(out))
                return 0, out
            opt.load_state(ck['state'])
            wall_used = float(ck.get('wall_used_s', 0.0))
            print(f'folytatás: generáció {opt.generation}, '
                  f'{opt.counters.candidate_evaluations} jelölt')
            resumed = True
        else:
            resumed = False
            out.mkdir(parents=True, exist_ok=True)
            recs, feas = opt.baseline()
            seeds_json = [_compact_seed_record(PathCandidateFrom(r['candidate']), r['evaluation'])
                          for r in recs]
            base = {'created_utc': utc(), 'run_id': run_id, 'problem': problem.to_json(),
                    'api': api, 'identity': opt.ident, 'model_coverage': opt.coverage,
                    'seeds': seeds_json,
                    'direct_move_assumed_feasible': False,
                    'qualification': ep.QUALIFICATION,
                    'controller_execution': ep.CONTROLLER_EXECUTION}
            if not feas:
                base['status'] = ep.NO_FEASIBLE_SEED
                wj(out / 'BASELINE.json', base)
                wj(out / 'progress_summary.json', {'status': ep.NO_FEASIBLE_SEED})
                print(ep.NO_FEASIBLE_SEED)
                return EXIT_NO_SEED, out
            c0, ev0, nrm = ep.baseline_normalisation(feas, problem.max_waypoints)
            cfg['objective']['normalisation'] = nrm
            base.update(status='OK', baseline_candidate=c0.to_json(), baseline_evaluation=ev0,
                        baseline_F=ep.scalar_fitness(ev0['objectives'], cfg['objective']),
                        normalisation=nrm)
            wj(out / 'BASELINE.json', base)
            wj(out / 'run_config.json', {
                'created_utc': utc(), 'run_id': run_id, 'run_config': cfg,
                'run_config_sha256': ep.sha(cfg), 'identity': opt.ident,
                'processes_not_hashed': args.processes,
                'acceptance_formula': ep.EliteArchive.__doc__,
                'fitness_formula': ep.scalar_fitness.__doc__,
                'objective_definitions': ep.__doc__.split('Objectives')[1]})
            opt.start(feas)
            _ckpt(out, opt, 'RUNNING', 0.0)
        t_loop = time.time()
        stop = None
        while True:
            stop = opt.stop_check(wall_used + (time.time() - t_loop), STOP['flag'])
            if stop is not None:
                break
            if not opt.step():
                stop = ep.STOP_SEGMENTS
                break
            _ckpt(out, opt, 'RUNNING', wall_used + (time.time() - t_loop))
            h = opt.history[-1]
            if not args.quiet:
                print(f"gen {h['generation']:3d} cand {h['candidate_evaluations']:4d} "
                      f"seg {h['segment_evaluations']:5d} F {h['best_F']:.5f} "
                      f"elite {h['elite_count']:2d}" + (' *' if h['improved_best'] else ''),
                      flush=True)
        wall_used += time.time() - t_loop
        base = rj(out / 'BASELINE.json')
        if stop == ep.STOP_INTERRUPTED:
            _ckpt(out, opt, 'INTERRUPTED', wall_used, complete=False,
                  extra={'signal': STOP['signal']})
            wj(out / 'progress_summary.json', progress(opt, base, 'INTERRUPTED', stop, wall_used))
            print('INTERRUPTED – checkpoint mentve, folytatható (--resume)')
            return EXIT_INTERRUPTED, out
        # -- finish: fresh verification, files, then the completed checkpoint last
        members = [('best', opt.archive.best['candidate'], opt.archive.best['evaluation'])] + [
            (f'elite_{i}', m['candidate'], m['evaluation'])
            for i, m in enumerate(opt.archive.sorted_members())]
        ver = verify_fresh(problem, cfg, members, opt.identity_sha256)
        ver['created_utc'] = utc()
        best = opt.archive.best
        wj(out / 'elite_paths.json', {'elite_cap': cfg['elite_cap'],
                                      'elite_count': len(opt.archive.members),
                                      'members': opt.archive.to_json()['members']})
        wj(out / 'best_path.json', {
            'candidate': best['candidate'].to_json(), 'evaluation': best['evaluation'],
            'F': best['F'], 'segment_certificates': ver['paths'][0]['certificates'],
            'status': ep.FEASIBLE_MODEL, 'qualification': ep.QUALIFICATION,
            'controller_execution': ep.CONTROLLER_EXECUTION,
            'physical_motion_permit': ep.PHYSICAL_MOTION_PERMIT,
            'note': 'modellbeli megfelelőség; nem fizikai mozgási engedély, nem G-code'})
        wj(out / 'verification.json', ver)
        ru1 = rusage()
        prog = progress(opt, base, 'COMPLETE', stop, wall_used)
        wj(out / 'progress_summary.json', prog)
        _ckpt(out, opt, 'FINALIZING', wall_used, complete=False)
        keep = {m['candidate'].candidate_id for m in opt.archive.members.values()} | \
            {best['candidate'].candidate_id}
        rej = persistent_rejected_check(out, keep, {s['candidate_id'] for s in base['seeds']})
        metrics = {
            'created_utc': utc(), 'run_id': out.name, 'problem': problem.name,
            'processes': args.processes, 'resumed': resumed,
            'wall_s': wall_used, 'process_wall_s': time.time() - t_start,
            'cpu': {k: ru1[k] - ru0.get(k, 0) if k.startswith('cpu') else ru1[k] for k in ru1},
            'counters': opt.counters.to_json(),
            'paths_per_s': opt.counters.candidate_evaluations / max(wall_used, 1e-9),
            'segment_evaluations_per_s': opt.counters.segment_evaluations / max(wall_used, 1e-9),
            'cache': {'segment_cache_size': len(opt.cache), 'segment_cache_max': opt.cache.maxsize,
                      'segment_cache_evictions': opt.cache.evictions,
                      'segment_cache_hit_rate': opt.counters.cache_hits /
                      max(1, opt.counters.cache_hits + opt.counters.segment_evaluations),
                      'reject_cache_size': len(opt.rejects),
                      'reject_cache_max': opt.rejects.maxsize},
            'history': opt.history,
            'improvement_per_generation': [
                {'generation': h['generation'], 'delta_F': h['best_F'] - p['best_F']}
                for p, h in zip(opt.history, opt.history[1:])],
            'best_F_monotone': all(b['best_F'] <= a['best_F'] for a, b in
                                   zip(opt.history, opt.history[1:])),
            'objective_change': prog['objective_change'],
            'persistent_rejected_check': rej,
            'store_rejected_details': cfg['store_rejected_details'],
        }
        wj(out / 'metrics.json', metrics)
        write_run_report(out)
        metrics['stored_bytes'] = stored_bytes(out)
        metrics['stored_bytes_total'] = sum(metrics['stored_bytes'].values())
        wj(out / 'metrics.json', metrics)
        _ckpt(out, opt, 'COMPLETE', wall_used, complete=True,
              extra={'stop_reason': stop, 'verification_passed': ver['passed']})
        missing = [f for f in REQUIRED_RUN_FILES if not (out / f).is_file()]
        print(f"{problem.name}: {prog['result']} ({stop}), best F {best['F']:.5f}, "
              f"elite {len(opt.archive.members)}, verify {ver['passed']}, missing {missing}")
        return (0 if ver['passed'] and not missing else 1), out
    finally:
        evaluator.close()


def PathCandidateFrom(d):
    return ep.PathCandidate.from_json(d)


def progress(opt, base, status, stop, wall_used):
    b = opt.archive.best
    base_obj = base['baseline_evaluation']['objectives']
    improved = b['F'] < base['baseline_F'] - opt.ocfg['best_epsilon']
    return {'written_utc': utc(), 'status': status, 'stop_reason': stop,
            'result': ep.IMPROVED if improved else ep.PLATEAU,
            'generation': opt.generation, 'counters': opt.counters.to_json(),
            'wall_used_s': wall_used, 'baseline_F': base['baseline_F'], 'best_F': b['F'],
            'best_id': b['candidate'].candidate_id, 'elite_count': len(opt.archive.members),
            'objective_change': _objective_delta(base_obj, b['evaluation']['objectives']),
            'best_F_series': [h['best_F'] for h in opt.history],
            'qualification': ep.QUALIFICATION,
            'controller_execution': ep.CONTROLLER_EXECUTION}


def write_run_report(out):
    base, cfg, prog = rj(out / 'BASELINE.json'), rj(out / 'run_config.json'), \
        rj(out / 'progress_summary.json')
    met, ver, best = rj(out / 'metrics.json'), rj(out / 'verification.json'), \
        rj(out / 'best_path.json')
    L = [f"# EVOLVE-02A futás `{out.name}` – {base['problem']['name']}", '',
         f"- Eredmény: **{prog['result']}** (megállás: `{prog['stop_reason']}`), generáció "
         f"{prog['generation']}, jelölt {prog['counters']['candidate_evaluations']}, "
         f"szegmens {prog['counters']['segment_evaluations']}",
         f"- Minősítés: **{ep.QUALIFICATION}** · vezérlő: **{ep.CONTROLLER_EXECUTION}** · "
         'modellbeli FEASIBLE_MODEL ≠ fizikai mozgási engedély; nincs G-code',
         f"- Friss, cache nélküli újraellenőrzés: **{'PASS' if ver['passed'] else 'FAIL'}** "
         f"({ver['segments_checked']} szegmens)",
         f"- F: baseline {prog['baseline_F']:.5f} → best {prog['best_F']:.5f}", '',
         '| Cél | Irány | Baseline | Best | Változás |', '|---|---|---|---|---|']
    for k, v in prog['objective_change'].items():
        L.append(f"| {k} | {v['direction']} | {v['baseline']:.4f} | {v['best']:.4f} | "
                 f"{v['change']} ({v['delta']:+.4f}) |")
    wp = best['candidate']['waypoints']
    L += ['', f"Legjobb pálya ({len(wp)} belső pont, `{best['candidate']['candidate_id']}`):",
          '', '```', f"start {base['problem']['start_q']}"] + [f'  wp  {w}' for w in wp] + \
        [f"goal  {base['problem']['goal_q']}", '```', '',
         f"Mérőszám: `{ep.REL_METRIC}`; hiányzó geometria: "
         f"{', '.join(base['model_coverage']['missing_geometry'])}.", '']
    (out / 'EVOLVE-02A_REPORT.md').write_text('\n'.join(L), encoding='utf-8')


# ---------------------------------------------------------------------------
# gate I
# ---------------------------------------------------------------------------

def _cmp_rec(rec, ev):
    return (rec['status'] == ev.status and rec['certificates'] == ev.certificates and
            rec['flag_bits'] == ev.flag_bits and rec['segment_id'] == ev.segment_id and
            rec['certified_slack_lb_mm'] == ev.certified_slack_lb_mm and
            rec['observed_min_slack_mm'] == ev.observed_min_slack_mm)


def cmd_gate1(args):
    t0 = time.time()
    rc = cmd_preflight(quiet=True)
    pre = rj(OUT_BASE / 'PREFLIGHT.json')
    items = {'preflight': pre['status'] == ep.OK}
    detail = {'preflight_checks': pre['checks']}
    if not items['preflight']:
        wj(GATES / 'gate1.json', {'status': 'BLOCKED', 'items': items, 'detail': detail})
        print('gate I BLOCKED')
        return rc
    eng = m5.engine_for()
    holder = _EngineHolder(eng)
    # 1 pass-through: the adapter returns the unchanged evaluate_motion_5d result
    rows, ok_all = [], True
    for stage, name, seg, expect, extra in t6b.stage_cases(holder):
        if name == 'profile_mismatch':
            continue                        # adapter always stamps the engine identity
        ev = m5.evaluate_motion_5d(seg, engine=eng)
        rec = ep.evaluate_segment(eng, seg.q0, seg.q1,
                                  ep.PathContext(rule=seg.rule, clearance_mm=seg.clearance_mm),
                                  with_metric=False)
        same = _cmp_rec(rec, ev)
        feas_ok = ep.segment_feasible(rec) == (ev.status == m5.NO_DETECTED_VIOLATION and all(
            ev.certificates[c] is True for c in m5.CERTIFICATES))
        labels = rec['qualification'] == 'NOT_QUALIFIED' and \
            rec['controller_execution'] == 'NOT_ESTABLISHED'
        ok = same and feas_ok and labels
        ok_all &= ok
        rows.append({'case': name, 'rule': seg.rule, 'status': ev.status, 'identical': same,
                     'feasible_rule_ok': feas_ok, 'labels_unchanged': labels})
    items['api_pass_through'] = ok_all
    detail['pass_through'] = rows
    # 2 targeted fixed-head regression (02.7.6A.1 cases via the 02.7.6B helpers)
    p = t6b.pool(args.processes)
    try:
        reg = t6b.fixed_head_regression(holder, p)
    finally:
        p.terminate()
        p.join()
    reg6 = (rj(B6 / 'regression_results.json') or {}).get('fixed_head_a1', {})
    items['targeted_regression'] = bool(reg['passed']) and reg['targets'] == reg6.get('targets')
    detail['targeted_regression'] = {k: reg[k] for k in (
        'evaluations', 'seconds', 'targets', 'expected_targets', 'targets_ok',
        'max_abs_min_slack_diff_mm', 'requalified_331_min_certified_lb_mm', 'passed',
        'by_kind')}
    detail['targeted_regression']['status_differences'] = len(reg['status_differences'])
    detail['targeted_regression']['equals_6b_record'] = reg['targets'] == reg6.get('targets')
    # 3 hidden interior clearance: direct and embedded → always rejected
    probs = ep.synthetic_problems()
    P1 = probs['P1_hidden_interior']
    cfg = ep.default_run_config(P1.name)
    opt = ep.Optimizer(eng, P1, cfg)
    direct = P1.candidate((), opt.identity_sha256, 'direct')
    (c, ev_d), = opt.evaluate_many([direct])
    lifted_s = (30.0, 200.0, 30.0, 18.0, 24.0)
    lifted_g = (390.0, 200.0, 18.0, 30.0, 24.0)
    Pe = ep.PathProblem('embedded_hidden', lifted_s, lifted_g)
    opt_e = ep.Optimizer(eng, Pe, cfg)
    emb = Pe.candidate((P1.start_q, P1.goal_q), opt_e.identity_sha256, 'embedded')
    (_, ev_e), = opt_e.evaluate_many([emb])
    adm, why = opt.archive.consider(direct, ev_d)
    items['hidden_interior_rejected'] = (ev_d['status'] == ep.REJECTED and
                                         ev_d['reason'] == m5.CLEARANCE_VIOLATION and
                                         ev_e['status'] == ep.REJECTED and
                                         ev_e['reason'] == m5.CLEARANCE_VIOLATION and
                                         not adm and why == 'NOT_FEASIBLE')
    detail['hidden_interior'] = {'direct': {'status': ev_d['status'], 'reason': ev_d['reason']},
                                 'embedded': {'status': ev_e['status'], 'reason': ev_e['reason'],
                                              'segment_status': [s['status'] for s in
                                                                 ev_e['segments']]},
                                 'archive_admission': [adm, why]}
    # 4 UNRESOLVED (real POSE_AMBIGUOUS), strict missing geometry, identity, labels
    Pp = ep.PathProblem('pose_ambiguous', (210, 210, 30, 40, 50), (150, 250, 60, 45, 30),
                        ep.PathContext(rule=m5.POSE_LINEAR_5D))
    opt_p = ep.Optimizer(eng, Pp, cfg)
    (_, ev_p), = opt_p.evaluate_many([Pp.candidate((), opt_p.identity_sha256)])
    strict = m5.Motion5DEngine(settings=m5.Motion5DSettings(strict_missing_geometry=True))
    Pz = ep.PathProblem('strict_missing', (100, 100, 60, 60, 60), (120, 110, 61, 60, 60))
    opt_z = ep.Optimizer(strict, Pz, cfg)
    (_, ev_z), = opt_z.evaluate_many([Pz.candidate((), opt_z.identity_sha256)])
    opt_n = ep.Optimizer(eng, Pz, cfg)
    (_, ev_n), = opt_n.evaluate_many([Pz.candidate((), opt_n.identity_sha256)])
    bad_id = Pz.candidate((), '0' * 64)
    (_, ev_i), = opt_n.evaluate_many([bad_id])
    adm_list = [opt_p.archive.consider(Pp.candidate((), opt_p.identity_sha256), ev_p),
                opt_z.archive.consider(Pz.candidate((), opt_z.identity_sha256), ev_z),
                opt_n.archive.consider(bad_id, ev_i)]
    items['unresolved_missing_identity_rejected'] = (
        ev_p['reason'] == m5.UNRESOLVED and ev_z['reason'] == m5.UNRESOLVED and
        ev_n['status'] == ep.FEASIBLE_MODEL and ev_i['reason'].startswith('STRUCTURE') and
        'IDENTITY_MISMATCH' in ev_i['reason'] and not any(a for a, _ in adm_list) and
        ev_n['qualification'] == 'NOT_QUALIFIED' and
        ev_n['controller_execution'] == 'NOT_ESTABLISHED' and
        not ev_n['physical_motion_permit'] and
        len(ev_n['model_coverage']['missing_geometry']) == 7)
    detail['unresolved_missing_identity'] = {
        'pose_ambiguous': ev_p['reason'], 'strict_missing_geometry': ev_z['reason'],
        'same_move_default_settings': ev_n['status'], 'wrong_identity': ev_i['reason'],
        'admissions': adm_list, 'model_coverage_missing': ev_n['model_coverage'][
            'missing_geometry']}
    # 5 fixed ends / E = 0 / duplicates / boundaries
    good = opt.archive
    seeds = [P1.candidate(w, opt.identity_sha256) for w in P1.seeds]
    evs = opt.evaluate_many(seeds)
    moved = ep.PathCandidate((30.0, 200.0, 20.0, 8.0, 14.000001), P1.goal_q, P1.seeds[0],
                             P1.context, opt.identity_sha256)
    e_nonzero = ep.PathCandidate(P1.start_q, P1.goal_q, P1.seeds[0],
                                 ep.PathContext(extrusion_mm=0.1), opt.identity_sha256)
    too_many = P1.candidate(tuple((30.0 + i, 200.0, 40.0, 40.0, 40.0) for i in range(13)),
                            opt.identity_sha256)
    out_of_ws = P1.candidate(((30.0, 200.0, 50.0, 38.0, 44.0), (430.0, 200.0, 50.0, 50.0, 44.0)),
                             opt.identity_sha256)
    ev_s = opt.evaluate_many([moved, e_nonzero, too_many, out_of_ws])
    nrm = ep.baseline_normalisation([x for x in evs if x[1]['status'] == ep.FEASIBLE_MODEL],
                                    P1.max_waypoints)[2]
    cfg['objective']['normalisation'] = nrm
    first = good.consider(*evs[0])
    dup = good.consider(*evs[0])
    items['fixed_ends_e0_duplicates_bounds'] = (
        'ENDPOINT_CHANGED' in ev_s[0][1]['reason'] and 'NOT_E0_TRAVEL' in ev_s[1][1]['reason'] and
        'TOO_MANY_WAYPOINTS' in ev_s[2][1]['reason'] and ev_s[3][1]['reason'] == m5.AXIS_LIMIT and
        first[0] and dup == (False, 'DUPLICATE'))
    detail['fixed_ends_e0_duplicates_bounds'] = {
        'endpoint_moved_1e-6': ev_s[0][1]['reason'], 'extrusion_0.1': ev_s[1][1]['reason'],
        '13_waypoints': ev_s[2][1]['reason'], 'x_430': ev_s[3][1]['reason'],
        'first_admission': first, 'duplicate': dup}
    # 6 unit tests
    log = GATES / 'unit_test_evolve_path.log'
    GATES.mkdir(parents=True, exist_ok=True)
    with open(log, 'w') as f:
        urc = subprocess.run([sys.executable, '-m', 'unittest', '-v', 'test_evolve_path'],
                             cwd=str(SOURCE / 'core' / 'learning'), stdout=f,
                             stderr=subprocess.STDOUT).returncode
    ran = [ln for ln in log.read_text().splitlines() if ln.startswith('Ran ')]
    items['unit_tests'] = urc == 0
    detail['unit_tests'] = {'returncode': urc, 'ran': ran[-1] if ran else None,
                            'log': rel(log)}
    status = 'PASS' if all(items.values()) else 'FAIL'
    wj(GATES / 'gate1.json', {'created_utc': utc(), 'status': status, 'items': items,
                              'detail': detail, 'seconds': time.time() - t0})
    for k, v in items.items():
        print('OK ' if v else 'BAD', k)
    print('gate I', status)
    return 0 if status == 'PASS' else 1


# ---------------------------------------------------------------------------
# gate II / III helpers
# ---------------------------------------------------------------------------

def run_args(problem, budget, processes=1, label='', seed=20261126, wall=1800.0, patience=12,
             segment_budget=4000, resume=False, resume_dir=None, weight=None, rule=None,
             quiet=True):
    return argparse.Namespace(problem=problem, budget=budget, processes=processes, label=label,
                              seed=seed, wall=wall, patience=patience,
                              segment_budget=segment_budget, resume=resume,
                              resume_dir=resume_dir, weight=weight, rule=rule, quiet=quiet)


def run_cli(a, timeout=None):
    """Run in a subprocess (clean signal handling, own RSS / CPU)."""
    cmd = [sys.executable, str(ROOT / 'scripts' / 'evolve_02a.py'), 'run', '--problem',
           a.problem, '--budget', str(a.budget), '--processes', str(a.processes), '--seed',
           str(a.seed), '--wall', str(a.wall), '--patience', str(a.patience),
           '--segment-budget', str(a.segment_budget), '--quiet']
    if a.label:
        cmd += ['--label', a.label]
    if a.resume:
        cmd += ['--resume']
    if a.resume_dir:
        cmd += ['--resume-dir', str(a.resume_dir)]
    for w in a.weight or []:
        cmd += ['--weight', w]
    if a.rule:
        cmd += ['--rule', a.rule]
    return cmd


def run_dir_for(a):
    eng = m5.engine_for()
    cfg = build_config(a)
    problem = ep.synthetic_problems()[a.problem]
    if a.rule:
        problem = ep.PathProblem(problem.name, problem.start_q, problem.goal_q,
                                 ep.PathContext(rule=a.rule), problem.max_waypoints,
                                 problem.seeds, problem.description)
    ident = ep.run_identity(eng, cfg['objective'], problem.context.rule,
                            problem.context.clearance_mm)
    return OUT_BASE / run_id_of(cfg, ident['identity_sha256'])


def run_and_load(a):
    out = run_dir_for(a)
    rc = subprocess.run(run_cli(a), cwd=ROOT).returncode
    return rc, out


def summary_of(out):
    prog, el, ver, met = rj(out / 'progress_summary.json'), rj(out / 'elite_paths.json'), \
        rj(out / 'verification.json'), rj(out / 'metrics.json')
    return {'run_dir': rel(out), 'result': prog['result'], 'stop_reason': prog['stop_reason'],
            'generations': prog['generation'], 'counters': prog['counters'],
            'baseline_F': prog['baseline_F'], 'best_F': prog['best_F'], 'best_id': prog['best_id'],
            'elite': [(m['candidate']['candidate_id'], m['F']) for m in el['members']],
            'elite_count': el['elite_count'], 'verification_passed': ver['passed'],
            'best_F_monotone': met['best_F_monotone'],
            'persistent_rejected_check': met['persistent_rejected_check']['passed'],
            'objective_change': prog['objective_change'], 'wall_s': met['wall_s'],
            'paths_per_s': met['paths_per_s'], 'stored_bytes_total': met['stored_bytes_total'],
            'files_complete': all((out / f).is_file() for f in REQUIRED_RUN_FILES),
            'best_series': [h['best_F'] for h in met['history']]}


def cmd_gate2(args):
    t0 = time.time()
    probs = list(ep.synthetic_problems())
    res, items = {}, {}
    for name in probs:
        r20 = run_and_load(run_args(name, 20, 1, 'gate2-20'))
        s100 = run_and_load(run_args(name, 100, 1, 'gate2-100-serial'))
        p100 = run_and_load(run_args(name, 100, args.processes, 'gate2-100-parallel'))
        ss = {k: summary_of(o) for k, (rc, o) in (('20', r20), ('100_serial', s100),
                                                   ('100_parallel', p100))}
        rcs = {'20': r20[0], '100_serial': s100[0], '100_parallel': p100[0]}
        a, b = ss['100_serial'], ss['100_parallel']
        same = (a['elite'] == b['elite'] and a['best_id'] == b['best_id'] and
                a['best_series'] == b['best_series'] and
                {k: v for k, v in a['counters'].items() if k != 'cache_hits'} ==
                {k: v for k, v in b['counters'].items() if k != 'cache_hits'})
        ops_used = set(a['counters']['operators'])
        res[name] = {'runs': ss, 'exit_codes': rcs, 'serial_equals_parallel': same,
                     'operators_used': sorted(ops_used)}
        items[f'{name}:runs_ok'] = all(v == 0 for v in rcs.values())
        items[f'{name}:seed_validated'] = all(s['counters']['candidate_evaluations'] > 0
                                              for s in ss.values())
        items[f'{name}:serial_equals_parallel'] = same
        items[f'{name}:best_monotone'] = all(s['best_F_monotone'] for s in ss.values())
        items[f'{name}:elite_le_16'] = all(s['elite_count'] <= 16 for s in ss.values())
        items[f'{name}:fresh_verification'] = all(s['verification_passed'] for s in ss.values())
        items[f'{name}:no_rejected_persisted'] = all(s['persistent_rejected_check']
                                                     for s in ss.values())
        items[f'{name}:mutation_crossover_shortcut'] = {'perturb', 'crossover', 'shortcut'} <= \
            ops_used
        items[f'{name}:files_complete'] = all(s['files_complete'] for s in ss.values())
    status = 'PASS' if all(items.values()) else 'FAIL'
    wj(GATES / 'gate2.json', {'created_utc': utc(), 'status': status, 'items': items,
                              'problems': res, 'seconds': time.time() - t0})
    for k, v in items.items():
        print('OK ' if v else 'BAD', k)
    print('gate II', status)
    return 0 if status == 'PASS' else 1


def cmd_interrupt(args):
    """SIGINT → checkpoint → resume; foreign machine / objective / rule refused."""
    t0 = time.time()
    a = run_args('P1_hidden_interior', 100, args.processes, 'interrupt-test')
    out = run_dir_for(a)
    if out.exists():
        shutil.rmtree(out)
    proc = subprocess.Popen(run_cli(a), cwd=ROOT)
    gen_at = None
    while proc.poll() is None:
        ck = rj(out / 'checkpoint.json') if (out / 'checkpoint.json').is_file() else None
        if ck and ck['state']['generation'] >= 3:
            gen_at = ck['state']['generation']
            proc.send_signal(signal.SIGINT)
            break
        time.sleep(0.2)
    rc_int = proc.wait()
    ck = rj(out / 'checkpoint.json')
    prog = rj(out / 'progress_summary.json')
    interrupted = {'exit_code': rc_int, 'signal_at_generation': gen_at,
                   'checkpoint_status': ck['status'], 'checkpoint_complete': ck['complete'],
                   'checkpoint_generation': ck['state']['generation'],
                   'progress_status': prog['status'] if prog else None,
                   'state_hash_ok': ck['state_sha256'] == ep.sha(ck['state'])}
    # foreign machine fingerprint in a copy of the checkpoint
    foreign = OUT_BASE / f'{out.name}_foreign_copy'
    if foreign.exists():
        shutil.rmtree(foreign)
    shutil.copytree(out, foreign)
    fck = rj(foreign / 'checkpoint.json')
    fck['state']['identity']['payload']['machine_fingerprint'] = '0' * 20
    fck['state']['identity']['identity_sha256'] = ep.sha(fck['state']['identity']['payload'])
    fck['state_sha256'] = ep.sha(fck['state'])
    wj(foreign / 'checkpoint.json', fck)
    rc_foreign = subprocess.run(run_cli(run_args('P1_hidden_interior', 100, 1, 'interrupt-test',
                                                 resume_dir=foreign)), cwd=ROOT).returncode
    shutil.rmtree(foreign)
    rc_obj = subprocess.run(run_cli(run_args('P1_hidden_interior', 100, 1, 'interrupt-test',
                                             resume_dir=out,
                                             weight=['rel_path_len_mm=2.0'])),
                            cwd=ROOT).returncode
    rc_rule = subprocess.run(run_cli(run_args('P1_hidden_interior', 100, 1, 'interrupt-test',
                                              resume_dir=out, rule=m5.POSE_LINEAR_5D)),
                             cwd=ROOT).returncode
    ck_after_refusals = rj(out / 'checkpoint.json')
    untouched = ck_after_refusals['state_sha256'] == ck['state_sha256']
    rc_resume = subprocess.run(run_cli(run_args('P1_hidden_interior', 100, args.processes,
                                                'interrupt-test', resume=True)),
                               cwd=ROOT).returncode
    resumed = summary_of(out)
    # reference: identical configuration except the label, uninterrupted (gate II run)
    ref_dir = run_dir_for(run_args('P1_hidden_interior', 100, args.processes,
                                   'gate2-100-parallel'))
    ref = summary_of(ref_dir) if (ref_dir / 'progress_summary.json').is_file() else None
    same = ref is not None and resumed['elite'] == ref['elite'] and \
        resumed['best_id'] == ref['best_id'] and resumed['best_series'] == ref['best_series']
    items = {'sigint_exit_130': rc_int == EXIT_INTERRUPTED,
             'checkpoint_not_complete': ck['complete'] is False and
             ck['status'] == 'INTERRUPTED',
             'foreign_machine_refused': rc_foreign == EXIT_INCOMPATIBLE,
             'changed_objective_refused': rc_obj == EXIT_INCOMPATIBLE,
             'changed_rule_refused': rc_rule == EXIT_INCOMPATIBLE,
             'refusals_left_checkpoint_untouched': untouched,
             'resume_completes': rc_resume == 0 and resumed['verification_passed'],
             'resumed_equals_uninterrupted': same}
    status = 'PASS' if all(items.values()) else 'FAIL'
    wj(GATES / 'interrupt.json', {'created_utc': utc(), 'status': status, 'items': items,
                                  'interrupted': interrupted,
                                  'exit_codes': {'foreign': rc_foreign, 'objective': rc_obj,
                                                 'rule': rc_rule, 'resume': rc_resume},
                                  'resumed': resumed, 'reference': ref,
                                  'note': 'a szegmens-cache csak RAM-ban él, ezért a folytatás '
                                          'után a cache_hits / segment_evaluations eltérhet; '
                                          'az elit, a legjobb és az F-idősor azonos',
                                  'seconds': time.time() - t0})
    for k, v in items.items():
        print('OK ' if v else 'BAD', k)
    print('interrupt', status)
    return 0 if status == 'PASS' else 1


FINAL_SEEDS = (20261126, 314159, 271828)


def cmd_final(args):
    """Final development trial: ≤ 500 candidates or 30 min per run; every problem with the
    primary seed + (user request: "many generations") two more independent RNG seeds."""
    t0 = time.time()
    res = {}
    for name in ep.synthetic_problems():
        for seed in FINAL_SEEDS:
            a = run_args(name, 500, args.processes, f'final-s{seed}', seed=seed, wall=1800.0,
                         patience=args.patience)
            rc, out = run_and_load(a)
            s = summary_of(out)
            s['exit_code'] = rc
            s['seed'] = seed
            res[f'{name}|{seed}'] = s
            print(name, seed, s['result'], s['stop_reason'], round(s['baseline_F'], 5), '→',
                  round(s['best_F'], 5), 'cand', s['counters']['candidate_evaluations'],
                  f"{s['wall_s']:.0f}s", flush=True)
    wj(GATES / 'final_runs.json', {'created_utc': utc(), 'runs': res,
                                   'seconds': time.time() - t0,
                                   'limits': {'candidate_budget': 500, 'max_wall_seconds': 1800,
                                              'patience': args.patience,
                                              'elite_cap': 16, 'max_waypoints': 12}})
    return 0 if all(s['exit_code'] == 0 and s['verification_passed'] for s in res.values()) \
        else 1


def cmd_tests(args):
    spec = importlib.util.spec_from_file_location('ex', ROOT / 'scripts' /
                                                  'task_02_07_06a_1_export.py')
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    ex.TEST_DIR = OUT_BASE / f'tests_{utc()}'
    rc = ex.cmd_tests(None)
    res = json.loads((ex.TEST_DIR / 'test_exit_codes.json').read_text())
    wj(GATES / 'full_regression.json', {'directory': rel(ex.TEST_DIR), **res,
                                        'result': 'PASS' if rc == 0 else 'FAIL'})
    return rc


def cmd_verify(_args):
    pre = rj(OUT_BASE / 'PREFLIGHT.json')
    cmd_preflight(quiet=True)
    now = rj(OUT_BASE / 'PREFLIGHT.json')
    snap_now = t6b.source_snapshot()
    snap0 = pre['source_snapshot']
    changed = sorted(f for f in set(snap0) | set(snap_now)
                     if snap0.get(f) != snap_now.get(f) and f not in NEW_FILES)
    b6_now = {f: sha256(B6 / f) for f in B6_EVIDENCE if (B6 / f).is_file()}
    checks = {**{k: v for k, v in now['checks'].items()},
              'no_other_source_changed_since_preflight': not changed,
              'b6_evidence_unchanged': b6_now == pre['b6_evidence'],
              'klipper_unchanged_since_preflight': now['klipper_files'] == pre['klipper_files']}
    out = {'created_utc': utc(), 'checks': checks, 'changed_sources': changed,
           'new_files': {f: sha256(ROOT / f) for f in NEW_FILES if (ROOT / f).is_file()},
           'result': 'PASS' if all(checks.values()) else 'FAIL'}
    wj(GATES / 'VERIFY.json', out)
    for k, v in checks.items():
        print('OK ' if v else 'BAD', k)
    return 0 if out['result'] == 'PASS' else 1


def cmd_gate3(args):
    items = {}
    fr = rj(GATES / 'final_runs.json')
    if fr is None:
        cmd_final(args)
        fr = rj(GATES / 'final_runs.json')
    runs = fr['runs'].values()
    items['final_runs_exit_0'] = all(r['exit_code'] == 0 for r in runs)
    items['within_limits'] = all(r['counters']['candidate_evaluations'] <= 500 and
                                 r['wall_s'] <= 1800 for r in runs)
    items['fresh_verification'] = all(r['verification_passed'] for r in runs)
    items['best_monotone'] = all(r['best_F_monotone'] for r in runs)
    items['elite_le_16'] = all(r['elite_count'] <= 16 for r in runs)
    items['no_rejected_persisted'] = all(r['persistent_rejected_check'] for r in runs)
    it = rj(GATES / 'interrupt.json')
    items['interrupt_resume_refusal'] = bool(it and it['status'] == 'PASS')
    g2 = rj(GATES / 'gate2.json')
    items['determinism (gate II serial = parallel)'] = bool(g2 and all(
        v for k, v in g2['items'].items() if k.endswith('serial_equals_parallel')))
    g1 = rj(GATES / 'gate1.json')
    items['unit_tests (atomic save, cache invalidation)'] = bool(g1 and g1['items']['unit_tests'])
    full = rj(GATES / 'full_regression.json')
    items['full_regression'] = bool(full and full['all_exit_zero'] and
                                    full['source_unchanged_during_tests'])
    rc = cmd_verify(args)
    items['verify'] = rc == 0
    status = 'PASS' if all(items.values()) else 'FAIL'
    quality = Counter(r['result'] for r in runs)
    wj(GATES / 'gate3.json', {'created_utc': utc(), 'status': status, 'items': items,
                              'quality_results': dict(quality)})
    for k, v in items.items():
        print('OK ' if v else 'BAD', k)
    print('gate III', status, dict(quality))
    return 0 if status == 'PASS' else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['preflight', 'gate1', 'run', 'gate2', 'interrupt',
                                        'final', 'gate3', 'tests', 'verify', 'report'])
    ap.add_argument('--problem', default='P1_hidden_interior')
    ap.add_argument('--budget', type=int, default=20)
    ap.add_argument('--processes', type=int, default=3)
    ap.add_argument('--seed', type=int, default=20261126)
    ap.add_argument('--label', default='')
    ap.add_argument('--wall', type=float, default=1800.0)
    ap.add_argument('--patience', type=int, default=12)
    ap.add_argument('--segment-budget', dest='segment_budget', type=int, default=4000)
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--resume-dir', dest='resume_dir')
    ap.add_argument('--weight', action='append')
    ap.add_argument('--rule')
    ap.add_argument('--quiet', action='store_true')
    args = ap.parse_args(argv)
    if args.budget > 500 or args.wall > 1800:
        print('a keret legfeljebb 500 jelölt / 1800 s')
        return 2
    if args.command == 'run':
        rc, _ = cmd_run(args)
        return rc
    if args.command == 'report':
        spec = importlib.util.spec_from_file_location(
            'evolve_02a_report', ROOT / 'scripts' / 'evolve_02a_report.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.write_report(OUT_BASE, GATES)
    fn = {'preflight': cmd_preflight, 'gate1': cmd_gate1, 'gate2': cmd_gate2,
          'interrupt': cmd_interrupt, 'final': cmd_final, 'gate3': cmd_gate3,
          'tests': cmd_tests, 'verify': cmd_verify}[args.command]
    return fn(args)


if __name__ == '__main__':
    sys.exit(main())
