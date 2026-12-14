"""EVOLVE-02A – deterministic candidate generation (mutation, crossover, shortcut, repair).

Every operator changes only the interior waypoints: the start / goal states, the
interpolation rule, E = 0 and the profile are fixed (the PathProblem builds the
child). Operators only PROPOSE; validation is always the unchanged TASK-02.7.6B
checker on every segment of the child (cached segments are bit-identical
content under the same identity).

RNG: one numpy PCG64 generator per child, seeded by SeedSequence([seed,
generation, child_index]) – the run state is therefore (seed, next generation),
and a serial and a parallel run propose identical children.
"""
from __future__ import annotations

import numpy as np

OPERATORS = ('perturb', 'coord_step', 'z_shift', 'insert', 'delete', 'merge', 'shortcut',
             'crossover')


def child_rng(seed, generation, index):
    return np.random.Generator(np.random.PCG64(np.random.SeedSequence(
        [int(seed), int(generation), int(index)])))


def default_operator_config():
    return {
        'operator_weights': {'perturb': 3.0, 'coord_step': 2.0, 'z_shift': 1.5, 'insert': 1.5,
                             'delete': 1.0,
                             'merge': 0.75, 'shortcut': 1.5, 'crossover': 1.5},
        'p_best_parent': 0.4,
        'sigma_mm': {'X': 15.0, 'Y': 15.0, 'Z1': 4.0, 'Z2': 4.0, 'Z3': 4.0},
        'step_scales': [1.0, 0.3, 0.1],
        'coord_steps_mm': [0.5, 1.0, 2.0, 5.0, 10.0],
        'search_box_mm': {'X': [0.0, 420.0], 'Y': [0.0, 420.0], 'Z1': [7.0, 150.0],
                          'Z2': [7.0, 150.0], 'Z3': [7.0, 150.0]},
        'round_mm': 1e-3,
        'repair_scale': 0.5,
    }


_AX = ('X', 'Y', 'Z1', 'Z2', 'Z3')


def _clean(q, cfg):
    box, r = cfg['search_box_mm'], cfg['round_mm']
    out = []
    for a, v in zip(_AX, q):
        lo, hi = box[a]
        v = min(max(float(v), lo), hi)
        v = round(v / r) * r
        out.append(float(round(v, 6)))
    return tuple(out)


def _sigma(cfg):
    return np.array([cfg['sigma_mm'][a] for a in _AX])


def _pick_parent(rng, parents, best, cfg):
    if not parents or rng.random() < cfg['p_best_parent']:
        return best
    return parents[int(rng.integers(len(parents)))]


def _choose_op(rng, cfg, n_wp, max_wp, n_parents):
    ok = {'perturb': n_wp > 0, 'coord_step': n_wp > 0, 'z_shift': n_wp > 0,
          'insert': n_wp < max_wp,
          'delete': n_wp > 0, 'merge': n_wp >= 2, 'shortcut': n_wp > 0,
          'crossover': n_parents >= 2}
    names = [o for o in OPERATORS if ok[o] and cfg['operator_weights'].get(o, 0) > 0]
    if not names:
        return 'insert'
    w = np.array([cfg['operator_weights'][o] for o in names], float)
    return names[int(rng.choice(len(names), p=w / w.sum()))]


def propose(rng, parents, best, problem, cfg):
    """(operator, child waypoints, parent ids, meta) – deterministic for a given rng."""
    parent = _pick_parent(rng, parents, best, cfg)
    wp = [tuple(w) for w in parent.waypoints]
    n, max_wp = len(wp), problem.max_waypoints
    op = _choose_op(rng, cfg, n, max_wp, len(parents))
    pids = [parent.candidate_id]
    meta = {'parent_wp': wp, 'repairable': False}
    nodes = [problem.start_q] + wp + [problem.goal_q]
    if op == 'perturb':
        i = int(rng.integers(n))
        scale = float(cfg['step_scales'][int(rng.integers(len(cfg['step_scales'])))])
        delta = rng.normal(0.0, 1.0, 5) * _sigma(cfg) * scale
        new = list(wp)
        new[i] = _clean(np.array(wp[i]) + delta, cfg)
        meta.update(repairable=True, index=i, delta=delta.tolist(), kind='move')
        return op, tuple(new), pids, meta
    if op == 'coord_step':
        i = int(rng.integers(n))
        a = int(rng.integers(5))
        step = float(cfg['coord_steps_mm'][int(rng.integers(len(cfg['coord_steps_mm'])))])
        step *= -1.0 if rng.random() < 0.5 else 1.0
        delta = np.zeros(5)
        delta[a] = step
        new = list(wp)
        new[i] = _clean(np.array(wp[i]) + delta, cfg)
        meta.update(repairable=True, index=i, delta=delta.tolist(), kind='move')
        return op, tuple(new), pids, meta
    if op == 'z_shift':
        # common Z1–Z3 shift of one waypoint = plate height change without tilt change
        i = int(rng.integers(n))
        step = float(cfg['coord_steps_mm'][int(rng.integers(len(cfg['coord_steps_mm'])))])
        step *= -1.0 if rng.random() < 0.5 else 1.0
        delta = np.array([0.0, 0.0, step, step, step])
        new = list(wp)
        new[i] = _clean(np.array(wp[i]) + delta, cfg)
        meta.update(repairable=True, index=i, delta=delta.tolist(), kind='move')
        return op, tuple(new), pids, meta
    if op == 'insert':
        j = int(rng.integers(n + 1))                     # between nodes[j] and nodes[j+1]
        mid = 0.5 * (np.array(nodes[j]) + np.array(nodes[j + 1]))
        delta = rng.normal(0.0, 1.0, 5) * _sigma(cfg) * 0.5
        new = list(wp)
        new.insert(j, _clean(mid + delta, cfg))
        meta.update(repairable=True, index=j, delta=delta.tolist(), kind='insert',
                    base=mid.tolist())
        return op, tuple(new), pids, meta
    if op == 'delete':
        i = int(rng.integers(n))
        new = wp[:i] + wp[i + 1:]
        return op, tuple(new), pids, meta
    if op == 'merge':
        i = int(rng.integers(n - 1))
        m = _clean(0.5 * (np.array(wp[i]) + np.array(wp[i + 1])), cfg)
        new = wp[:i] + [m] + wp[i + 2:]
        return op, tuple(new), pids, meta
    if op == 'shortcut':
        N = n + 2
        i = int(rng.integers(N - 2))                     # keep nodes[i] and nodes[j]
        j = int(rng.integers(i + 2, N))
        keep = nodes[:i + 1] + nodes[j:]
        return op, tuple(keep[1:-1]), pids, meta
    # crossover: prefix of A + suffix of B (new connecting segment is re-validated)
    others = [p for p in parents if p.candidate_id != parent.candidate_id]
    other = others[int(rng.integers(len(others)))]
    wb = [tuple(w) for w in other.waypoints]
    i = int(rng.integers(n + 1))
    j = int(rng.integers(len(wb) + 1))
    new = wp[:i] + wb[j:]
    if len(new) > max_wp:
        new = new[:max_wp]
    pids.append(other.candidate_id)
    meta.update(cut_a=i, cut_b=j)
    return op, tuple(new), pids, meta


def repair(rng, meta, problem, cfg):
    """Smaller-step retry of a failed move / insert from the SAME feasible parent."""
    if not meta.get('repairable'):
        return None
    wp = [tuple(w) for w in meta['parent_wp']]
    s = cfg['repair_scale']
    delta = np.array(meta['delta']) * s
    if meta['kind'] == 'move':
        i = meta['index']
        new = list(wp)
        new[i] = _clean(np.array(wp[i]) + delta, cfg)
        return tuple(new)
    if meta['kind'] == 'insert':
        j = meta['index']
        new = list(wp)
        new.insert(j, _clean(np.array(meta['base']) + delta, cfg))
        if len(new) > problem.max_waypoints:
            return None
        return tuple(new)
    return None


def retract_seed(start_q, goal_q, lift_mm):
    """Conservative user-style seed: lower the plate by ``lift_mm`` on all three
    actuators (world +Z down ⇒ away from the nozzle), travel, raise again. The seed is
    only a PROPOSAL – it must be validated by the 5D checker like any candidate."""
    s, g = list(start_q), list(goal_q)
    a = tuple(s[:2] + [v + lift_mm for v in s[2:]])
    b = tuple(g[:2] + [v + lift_mm for v in g[2:]])
    return (a, b)


__all__ = ['OPERATORS', 'child_rng', 'default_operator_config', 'propose', 'repair',
           'retract_seed']
