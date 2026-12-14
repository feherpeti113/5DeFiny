"""TASK-MATH-17 – bounded global route optimisation (contour order + seams + E = 0 travel).

Scope (GLOBAL_ROUTE_V1, explicit opt-in; nothing calls it by default)
-----------------------------------------------------------------------
Degrees of freedom, and nothing else:

* the ORDER of closed contours, restricted by a precedence relation: contours of different
  layers keep the layer order, and contours of the same island (connected by containment
  in one layer: an outer contour and the holes / inner contours it contains) keep their
  ORIGINAL relative order. Independent islands of one layer may be permuted;
* the SEAM (start = end vertex) of every closed contour, one of its existing vertices.

Fixed: every contour's vertices, direction (winding), closure, per-edge material and the
per-vertex machine state (local orientation), layer placement, the tool-axis law and the
travel interpolation of the consumer. A candidate never adds, drops or splits deposition.

Objective (OBJECTIVE_VERSION ``M17_E0_TRAVEL_XY_V1``, millimetres): the total plate-frame XY
length of the E = 0 travel legs between consecutive contours, each leg running from the
seam vertex of one contour to the seam vertex of the next (centreline, LOD-0 vertices).
For the single-layer S0 windows the live consumer supports, this equals the EVOLVE-03
``travel_mm`` of the machine record (fixed bed pose: plate XY = head XY). It is a
geometric length, NOT machine time and NOT a safety measure.

Canonical arithmetic: a leg is ``sqrt(dx*dx + dy*dy)`` with IEEE double operations, the
route cost is the left-to-right sum. The seam dynamic programme accumulates in the same
order, and floating-point addition is monotone, so its minimum equals the minimum of the
canonical cost over all seam tuples of that order (bit-exact, not approximate).

Search: an exhaustive enumeration of the admissible orders (each with the exact seam DP)
when their number is at most ``exact_order_limit`` – optimality is then claimed for the
admissible space only; otherwise a deterministic best-improvement local search over
relocate / swap moves from the baseline order (BEST_KNOWN, optimality not proven).

Acceptance: the baseline is the incumbent. A candidate is accepted only when the
independent validator (the live consumer) returns FEASIBLE and its validated objective is
smaller than the validated baseline objective by more than ``EPS_MM``. Ties keep the
earlier candidate (baseline first, then enumeration / generation order). Candidates are
validated in ascending geometric cost within ``validation_budget``; an unresolved,
rejected or blocked candidate is never accepted, and without a feasible improvement the
unchanged baseline is returned with its own status.

Live consumer (``RouteProblem``): the EVOLVE-03 ``SeamProblem`` builds the PATH-BRIDGE plan
for the candidate's seams in the original order (02B PathIR → ``build_deposition_path``);
for a changed order the contour traversals are re-sequenced, every incoming E = 0 travel is
rebuilt as a direct JOINT_LINEAR_5D move with a FRESH 02.7.6B certificate, the plan carries
``identity.route_transform`` (it can never pass as the source plan) and is re-evaluated
chronologically (``evaluate_deposition_path``: new material history, new workpiece checks),
then B-validated by the unchanged EVOLVE-03 ``SeamProblem.validate`` for the new order.
"""
from __future__ import annotations

import copy
import dataclasses
from dataclasses import dataclass
import json
import math
import time

import numpy as np

VERSION = 'GLOBAL_ROUTE_V1'
OBJECTIVE_VERSION = 'M17_E0_TRAVEL_XY_V1'
OBJECTIVE_UNITS = 'mm'
EPS_MM = 1e-9                      # strict-improvement threshold (float sums of ≪ 1e6 mm)
EXACT_ORDER_LIMIT = 5040           # 7! admissible orders, each with the exact seam DP
LOCAL_BUDGET = 2000                # seam-DP evaluations of the local search
VALIDATION_BUDGET = 6              # live validations besides the baseline

EXACT = 'EXACT_ENUMERATION'
HEURISTIC = 'BEST_KNOWN_LOCAL_SEARCH'
OPTIMAL_IN_SPACE = 'OPTIMAL_IN_ADMISSIBLE_SPACE'
NOT_PROVEN = 'NOT_PROVEN'

FEASIBLE = 'FEASIBLE'
REJECTED = 'REJECTED'
UNRESOLVED = 'UNRESOLVED'
IMPROVED = 'IMPROVED'
NOT_IMPROVED = 'NOT_IMPROVED'
NO_DOF = 'NO_OPTIMIZABLE_DEGREES_OF_FREEDOM'
BASELINE_UNRESOLVED = 'BASELINE_NOT_FEASIBLE'
GEOMETRIC_ONLY = 'GEOMETRIC_ONLY_NOT_VALIDATED'


class RouteError(ValueError):
    def __init__(self, code, detail=''):
        super().__init__(f'{code}: {detail}' if detail else code)
        self.code = code


# ---------------------------------------------------------------------------
# instance
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RouteInstance:
    """Contours as vertex arrays (plate frame, XY used), a precedence relation (a, b):
    contour a must come before contour b, and the baseline route."""

    points: tuple
    precedence: frozenset
    baseline_order: tuple
    baseline_seams: tuple
    labels: tuple = ()

    def __post_init__(self):
        pts = []
        for p in self.points:
            a = np.array(p, dtype=float)
            if a.ndim != 2 or a.shape[0] < 1 or a.shape[1] not in (2, 3) \
                    or not np.isfinite(a).all():
                raise RouteError('INVALID_CONTOUR', 'finite (n, 2|3) vertex arrays required')
            a.setflags(write=False)
            pts.append(a)
        object.__setattr__(self, 'points', tuple(pts))
        n = len(pts)
        if n < 1:
            raise RouteError('EMPTY_INSTANCE')
        prec = frozenset((int(a), int(b)) for a, b in self.precedence)
        if any(not (0 <= a < n and 0 <= b < n) or a == b for a, b in prec):
            raise RouteError('INVALID_PRECEDENCE', 'indices out of range or self-loop')
        object.__setattr__(self, 'precedence', prec)
        order = tuple(int(i) for i in self.baseline_order)
        if sorted(order) != list(range(n)):
            raise RouteError('INVALID_BASELINE', 'baseline order is not a permutation')
        if not admissible(prec, order):
            raise RouteError('INVALID_BASELINE', 'baseline order violates the precedence')
        seams = tuple(self.baseline_seams)
        if len(seams) != n or any(type(s) not in (int, np.int64) or not 0 <= s < len(p)
                                  for s, p in zip(seams, pts)):
            raise RouteError('INVALID_BASELINE', 'one seam vertex index per contour')
        object.__setattr__(self, 'baseline_order', order)
        object.__setattr__(self, 'baseline_seams', tuple(int(s) for s in seams))
        if self.labels and len(self.labels) != n:
            raise RouteError('INVALID_LABELS')
        # acyclic: the baseline is a topological order of the relation (checked above)

    @property
    def size(self):
        return len(self.points)

    def to_json(self):
        return {'contours': [{'vertices': int(len(p)),
                              'label': self.labels[i] if self.labels else i}
                             for i, p in enumerate(self.points)],
                'precedence': sorted(list(p) for p in self.precedence),
                'baseline_order': list(self.baseline_order),
                'baseline_seams': list(self.baseline_seams)}


def admissible(precedence, order):
    position = {c: k for k, c in enumerate(order)}
    return all(position[a] < position[b] for a, b in precedence)


def leg_mm(a, b):
    """Canonical E = 0 leg length between two vertices (plate XY, IEEE double ops)."""
    dx = float(b[0]) - float(a[0])
    dy = float(b[1]) - float(a[1])
    return math.sqrt(dx * dx + dy * dy)


def route_cost(instance, order, seams):
    """Canonical objective: left-to-right sum of the legs. ``seams`` is indexed by contour."""
    total = 0.0
    for a, b in zip(order, order[1:]):
        total += leg_mm(instance.points[a][seams[a]], instance.points[b][seams[b]])
    return total


def _pairwise(a, b):
    dx = b[None, :, 0] - a[:, None, 0]
    dy = b[None, :, 1] - a[:, None, 1]
    return np.sqrt(dx * dx + dy * dy)          # elementwise: same bits as leg_mm


def seam_dp(instance, order):
    """Exact seam choice for a fixed order. Ties: the lowest vertex index (np.argmin)."""
    pts = [instance.points[c] for c in order]
    cost = np.zeros(len(pts[0]))
    back = []
    for a, b in zip(pts, pts[1:]):
        d = cost[:, None] + _pairwise(a, b)
        arg = np.argmin(d, axis=0)
        back.append(arg)
        cost = d[arg, np.arange(d.shape[1])]
    last = int(np.argmin(cost))
    chosen = [last]
    for arg in reversed(back):
        chosen.append(int(arg[chosen[-1]]))
    chosen.reverse()
    seams = [None] * instance.size
    for c, s in zip(order, chosen):
        seams[c] = s
    return float(cost[last]), tuple(seams)


def admissible_orders(instance):
    """Lexicographic enumeration of the precedence-respecting orders (generator)."""
    n = instance.size
    preds = {b: set() for b in range(n)}
    for a, b in instance.precedence:
        preds[b].add(a)
    order, used = [], [False] * n

    def rec():
        if len(order) == n:
            yield tuple(order)
            return
        placed = set(order)
        for c in range(n):
            if not used[c] and preds[c] <= placed:
                used[c] = True
                order.append(c)
                yield from rec()
                order.pop()
                used[c] = False
    yield from rec()


def count_admissible(instance, limit):
    """Number of admissible orders, or None when it exceeds ``limit``."""
    k = 0
    for _ in admissible_orders(instance):
        k += 1
        if k > limit:
            return None
    return k


# ---------------------------------------------------------------------------
# geometric search
# ---------------------------------------------------------------------------

def _candidate(instance, order, seams, cost, origin):
    return {'order': list(order), 'seams': list(seams), 'geometric_mm': cost, 'origin': origin}


def search_exact(instance):
    """All admissible orders with the exact seam DP; ranked candidates (one per order)."""
    ranked = []
    for k, order in enumerate(admissible_orders(instance)):
        cost, seams = seam_dp(instance, order)
        ranked.append((cost, k, _candidate(instance, order, seams, cost, 'enumeration')))
    ranked.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in ranked], len(ranked)


def _neighbours(instance, order):
    n = len(order)
    seen = set()
    for i in range(n):                                   # relocate
        rest = order[:i] + order[i + 1:]
        for j in range(n):
            if j == i:
                continue
            cand = rest[:j] + (order[i],) + rest[j:]
            if cand != order and cand not in seen and admissible(instance.precedence, cand):
                seen.add(cand)
                yield cand
    for i in range(n):                                   # swap
        for j in range(i + 1, n):
            cand = list(order)
            cand[i], cand[j] = cand[j], cand[i]
            cand = tuple(cand)
            if cand not in seen and admissible(instance.precedence, cand):
                seen.add(cand)
                yield cand


def search_local(instance, budget=LOCAL_BUDGET):
    """Deterministic best-improvement local search from the baseline order."""
    order = instance.baseline_order
    cost, seams = seam_dp(instance, order)
    visited = {order: (cost, seams)}
    evaluations = 1
    trail = [order]
    while evaluations < budget:
        best = None
        for cand in _neighbours(instance, order):
            if cand not in visited:
                if evaluations >= budget:
                    break
                visited[cand] = seam_dp(instance, cand)
                evaluations += 1
            c_cost, _ = visited[cand]
            if c_cost < (cost if best is None else best[0]) - EPS_MM:
                best = (c_cost, cand)
        if best is None:
            break
        cost, order = best[0], best[1]
        trail.append(order)
    ranked = sorted(((c, k, o, s) for k, (o, (c, s)) in enumerate(visited.items())),
                    key=lambda item: (item[0], item[1]))
    return [_candidate(instance, o, s, c, 'local_search') for c, _, o, s in ranked], \
        evaluations, len(trail) - 1


# ---------------------------------------------------------------------------
# optimisation with validation
# ---------------------------------------------------------------------------

def optimize(instance, validator=None, *, exact_order_limit=EXACT_ORDER_LIMIT,
             local_budget=LOCAL_BUDGET, validation_budget=VALIDATION_BUDGET):
    """Bounded route optimisation. ``validator(order, seams) -> dict(status, objective_mm,
    reason, ...)`` is the independent feasibility check (None: geometric result only)."""
    t0 = time.perf_counter()
    base_order, base_seams = instance.baseline_order, instance.baseline_seams
    base_cost = route_cost(instance, base_order, base_seams)
    n_orders = count_admissible(instance, exact_order_limit)
    seam_space = math.prod(len(p) for p in instance.points)
    out = {'version': VERSION, 'objective_version': OBJECTIVE_VERSION,
           'units': OBJECTIVE_UNITS, 'eps_mm': EPS_MM, 'instance': instance.to_json(),
           'baseline': {'order': list(base_order), 'seams': list(base_seams),
                        'geometric_mm': base_cost},
           'admissible_orders': n_orders if n_orders is not None else f'>{exact_order_limit}',
           'seam_tuples_per_order': seam_space}
    if instance.size < 2 or ((n_orders or 2) == 1 and seam_space == 1):
        out.update(status=NO_DOF, method=None, optimality=NOT_PROVEN, accepted=None,
                   best_geometric=out['baseline'], validations=[],
                   seconds=round(time.perf_counter() - t0, 4))
        if validator is not None:
            out['baseline']['validation'] = validator(base_order, base_seams)
        return out
    if n_orders is not None:
        ranked, evaluated = search_exact(instance)
        out.update(method=EXACT, optimality=OPTIMAL_IN_SPACE, orders_evaluated=evaluated,
                   local_moves=None)
    else:
        ranked, evaluated, moves = search_local(instance, local_budget)
        out.update(method=HEURISTIC, optimality=NOT_PROVEN, orders_evaluated=evaluated,
                   local_moves=moves)
    best = ranked[0]
    if not best['geometric_mm'] < base_cost - EPS_MM:
        best = {**out['baseline'], 'origin': 'baseline'}
    out['best_geometric'] = best
    improving = [c for c in ranked if c['geometric_mm'] < base_cost - EPS_MM]
    out['improving_candidates'] = len(improving)
    if validator is None:
        out.update(status=GEOMETRIC_ONLY, accepted=None, validations=[],
                   seconds=round(time.perf_counter() - t0, 4))
        return out
    base_val = validator(base_order, base_seams)
    out['baseline']['validation'] = base_val
    validations, accepted = [], None
    for cand in improving[:validation_budget]:
        val = validator(tuple(cand['order']), tuple(cand['seams']))
        validations.append({**cand, 'validation': val})
        if (base_val.get('status') == FEASIBLE and val.get('status') == FEASIBLE
                and val['objective_mm'] < base_val['objective_mm'] - EPS_MM):
            accepted = {**cand, 'validation': val}
            break
    out['validations'] = validations
    out['validation_budget'] = validation_budget
    if base_val.get('status') != FEASIBLE:
        status = BASELINE_UNRESOLVED                     # baseline kept with its own status
        accepted = None
    else:
        status = IMPROVED if accepted is not None else NOT_IMPROVED
    out.update(status=status, accepted=accepted,
               result=accepted if accepted is not None else
               {**out['baseline'], 'origin': 'baseline'},
               seconds=round(time.perf_counter() - t0, 4))
    return out


def brute_force(instance):
    """Independent oracle for tiny instances: every admissible order × every seam tuple,
    canonical cost; returns (min cost, number of routes)."""
    import itertools
    best, routes = math.inf, 0
    for order in admissible_orders(instance):
        for seams in itertools.product(*(range(len(p)) for p in instance.points)):
            routes += 1
            best = min(best, route_cost(instance, order, seams))
    return best, routes


# ---------------------------------------------------------------------------
# precedence from containment (islands)
# ---------------------------------------------------------------------------

def _inside(point, polygon):
    """Even-odd test; None when the point lies on an edge (ambiguous → conservative)."""
    x, y = float(point[0]), float(point[1])
    inside = False
    n = len(polygon)
    for i in range(n):
        x0, y0 = float(polygon[i][0]), float(polygon[i][1])
        x1, y1 = float(polygon[(i + 1) % n][0]), float(polygon[(i + 1) % n][1])
        cross = (x1 - x0) * (y - y0) - (y1 - y0) * (x - x0)
        if cross == 0.0 and min(x0, x1) <= x <= max(x0, x1) and min(y0, y1) <= y <= max(y0, y1):
            return None
        if (y0 > y) != (y1 > y):
            xi = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
            if x < xi:
                inside = not inside
    return inside


def island_precedence(points, layer_of, baseline_order):
    """Keep layer order; inside one layer keep the original relative order of contours that
    are connected by containment (an island); independent islands stay free."""
    n = len(points)
    position = {c: k for k, c in enumerate(baseline_order)}
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for a in range(n):
        for b in range(a + 1, n):
            if layer_of[a] != layer_of[b]:
                continue
            rel = (_inside(points[b][0], points[a]), _inside(points[a][0], points[b]))
            if None in rel or True in rel:            # contained or ambiguous: same island
                parent[find(a)] = find(b)
    pairs = set()
    for a in range(n):
        for b in range(n):
            if a == b or position[a] > position[b]:
                continue
            if layer_of[a] != layer_of[b] or find(a) == find(b):
                pairs.add((a, b))
    islands = {}
    for i in range(n):
        islands.setdefault(find(i), []).append(i)
    return frozenset(pairs), sorted(sorted(v) for v in islands.values())


# ---------------------------------------------------------------------------
# live consumer: EVOLVE-03 SeamProblem + PATH-BRIDGE chronological evaluation
# ---------------------------------------------------------------------------

FILAMENT_TOLERANCE_MM = 1e-9      # summation-order roundoff of the cumulative E only


def material_signature(record):
    """Per contour: the multiset of extruded edges with their machine states, the
    per-edge deposition estimate (volume AND filament of the estimate) and the committed
    volume – all independent of seam start and contour order.

    E semantics: ``e_start/e_end_filament_mm`` are CUMULATIVE; ``delta_filament_mm`` is
    their difference, so a different order changes it in the last ulps. It is therefore
    not part of the signature; the per-edge estimate is, and the total E is compared with
    ``FILAMENT_TOLERANCE_MM``."""
    out = {}
    for o in record['operations']:
        if o['op'] != 'EXTRUDE':
            continue
        c = o['curve']
        out.setdefault(o['contour_id'], []).append(json.dumps([
            c['vertex_from'], c['vertex_to'], c['q0'], c['q1'], c['rule'],
            o['delta_volume_mm3'], o.get('deposition')], sort_keys=True))
    return {k: sorted(v) for k, v in out.items()}


class RouteProblem:
    """Opt-in adapter over one EVOLVE-03 ``SeamProblem`` (single S0 layer window)."""

    def __init__(self, seam_problem):
        from . import evolve_deposition as ed
        from ..slicing import deposition_path as dp
        self.ed, self.dp = ed, dp
        self.sp = seam_problem
        if len(seam_problem.layers) != 1:
            raise RouteError('LIVE_SINGLE_LAYER_ONLY',
                             'the EVOLVE-03 travel metric rejects Z-changing travel')
        refs = seam_problem.base.contours
        layer_of = [r.layer_index for r in refs]
        baseline = tuple(range(len(refs)))
        precedence, self.islands = island_precedence(seam_problem.points, layer_of, baseline)
        self.instance = RouteInstance(tuple(seam_problem.points), precedence, baseline,
                                      tuple(seam_problem.reference_seams),
                                      tuple(r.contour_id for r in refs))
        self.reference_volume = seam_problem.reference_volume()
        self._baseline_signature = None

    def _plan(self, seams):
        sp, ed, dp = self.sp, self.ed, self.dp
        cand = sp.candidate(seams, 'M17')
        if not sp.seams_valid(cand):
            return None, 'INVALID_CANDIDATE'
        from . import evolve_layer_travel as lt
        pir = sp.path_ir(cand.seams)
        if lt.check_path_ir(pir, sp.resolver()):
            return None, 'SEAM_PATHIR_INVALID'
        plan = dp.build_deposition_path(
            sp.seq, sp.placement, sp.params, sp.engine, mesh_data=sp.md,
            stl_path=sp.stl_path, layer_indices=sp.layers, reference_pathir=pir)
        if plan.failure is not None:
            return None, 'PLAN_' + str(plan.failure.get('reason'))
        if tuple(c.start_vertex for c in plan.contours) != cand.seams:
            return None, 'SEAM_NOT_APPLIED'
        return plan, None

    def resequence(self, plan, order):
        """Plan with the contours in ``order`` and fresh direct travel between them."""
        dp = self.dp
        if tuple(order) == tuple(range(len(plan.contours))):
            return plan
        limit = int(plan.identity['limits']['max_segments'])
        used = sum(len(c.curves) for c in plan.contours)
        contours, prev = [], None
        for k in order:
            c = plan.contours[k]
            incoming = () if prev is None else dp._travel_segments(
                self.sp.engine, prev.q_end, c.q_start, None, limit - used)
            used += len(incoming)
            contours.append(dataclasses.replace(c, incoming=incoming))
            prev = c
        transform = {'version': VERSION, 'objective_version': OBJECTIVE_VERSION,
                     'source_plan_digest': plan._source_stamp,
                     'order': [plan.contours[k].ref.contour_id for k in order],
                     'travel': 'direct JOINT_LINEAR_5D, fresh 02.7.6B certificate'}
        return dp.DepositionPlan({**plan.identity, 'route_transform': transform},
                                 plan.process_params, tuple(contours), None)

    def validate(self, order, seams):
        """Fresh build → resequence → chronological evaluation → EVOLVE-03 B-validation."""
        t0 = time.perf_counter()
        sp, ed, dp = self.sp, self.ed, self.dp
        order, seams = tuple(int(c) for c in order), tuple(int(s) for s in seams)
        row = {'order': list(order), 'seams': list(seams)}
        if sorted(order) != list(range(self.instance.size)) or \
                not admissible(self.instance.precedence, order):
            return {**row, 'status': REJECTED, 'reason': 'ORDER_NOT_ADMISSIBLE',
                    'objective_mm': None}
        plan, error = self._plan(seams)
        if error is not None:
            return {**row, 'status': REJECTED, 'reason': error, 'objective_mm': None}
        try:
            plan = self.resequence(plan, order)
        except dp.ContourUnresolved as exc:
            return {**row, 'status': UNRESOLVED, 'reason': 'TRAVEL_' + str(exc),
                    'objective_mm': None}
        ev = dp.evaluate_deposition_path(plan, dp.GeometryContext(sp.engine, sp.supports))
        record = json.loads(json.dumps(ev.to_json()))
        view = copy.copy(sp)
        view.contour_ids = tuple(sp.contour_ids[k] for k in order)
        vcand = ed.SeamCandidate(sp.task_sha256, tuple(seams[k] for k in order), 'M17')
        status, reason, obj = view.validate(vcand, record, self.reference_volume)
        out = {**row, 'record_sha256': record['content_sha256'],
               'volume_mm3': record['deposited_volume_mm3'],
               'filament_mm': record['deposited_filament_mm'],
               'route_transform': 'route_transform' in record['identity'],
               'first_extrude_contour': next((o['contour_id'] for o in record['operations']
                                              if o['op'] == 'EXTRUDE'), None),
               'travel_workpiece': sorted({(o.get('workpiece_collision') or {}).get('status')
                                           for o in record['operations']
                                           if o['op'] == 'TRAVEL'}),
               'seconds': round(time.perf_counter() - t0, 3)}
        if status != ed.FEASIBLE:
            return {**out, 'status': REJECTED, 'reason': reason, 'objective_mm': None}
        signature = material_signature(record)
        if self._baseline_signature is None:             # the EVOLVE-03 reference record
            base_record, _, base_err = sp.evaluate_full(sp.reference)
            if base_err is not None:
                return {**out, 'status': REJECTED, 'reason': 'BASELINE_' + base_err,
                        'objective_mm': None}
            self._baseline_signature = (material_signature(base_record),
                                        base_record['deposited_filament_mm'])
        if signature != self._baseline_signature[0]:
            return {**out, 'status': REJECTED, 'reason': 'MATERIAL_SIGNATURE_CHANGED',
                    'objective_mm': None}
        if abs(record['deposited_filament_mm'] - self._baseline_signature[1]) \
                > FILAMENT_TOLERANCE_MM:
            return {**out, 'status': REJECTED, 'reason': 'FILAMENT_TOTAL_CHANGED',
                    'objective_mm': None}
        return {**out, 'status': FEASIBLE, 'reason': None,
                'objective_mm': obj['travel_mm'],
                'min_certified_slack_mm': obj['min_certified_slack_mm']}

    def optimize(self, **kwargs):
        result = optimize(self.instance, self.validate, **kwargs)
        result['machine_identity'] = dict(self.sp.engine.identity)
        return result
