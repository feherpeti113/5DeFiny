"""EVOLVE-03 – evolutionary optimisation of conforming, extruding 5D deposition programs.

Optimisation layer ONLY. Every quantity comes from the unchanged public APIs:
  * contour → 5D mapping, seam anchors and the travel PathIR: EVOLVE-02B
    (``evolve_layer_travel.build_layer_travel_problem`` / ``path_ir`` / ``check_path_ir``);
  * full contour traversal, E(s), deposition evidence and the chronological workpiece
    check: PATH-BRIDGE-01B/01C (``deposition_path.build_deposition_path`` with
    ``reference_pathir`` and ``evaluate_deposition_path``);
  * machine certificates: TASK-02.7.6B via the PATH-BRIDGE calls.

Degrees of freedom (taken from that API, nothing else is varied): the seam (start vertex)
of every closed contour. The PATH-BRIDGE API fixes the contour order (original contour
list), the traversal direction (nesting depth: outer CCW, holes CW), the bead / process
parameters and the travel interpolation (direct JOINT_LINEAR_5D whenever the process tip
clearance moves the anchors). A candidate therefore is ``seams`` – one vertex index per
contour – and is re-evaluated from scratch (build + chronological evaluation) every time;
a positive record of another candidate is never reused.

Objectives (OBJECTIVE_VERSION): travel_mm – plate-frame length of all E = 0 TRAVEL
operations (exact for a fixed bed pose, the only case accepted); min_certified_slack_mm –
the smallest 02.7.6B certified clearance lower bound over all emitted operations
(maximised). The scalar F = travel_mm drives the never-worsening best-so-far; elite
admission is the EVOLVE-02A EliteArchive formula (duplicate / ε-dominated / degraded /
strict-dominance removal / cap 16 / best never evicted) on these two objectives.
Material volume, E, contour coverage, support and workpiece evidence are hard
constraints, never objectives: a candidate that loses material can not win.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
import json
import math
from pathlib import Path
import time

import numpy as np

from ..machine import motion_5d as m5
from ..slicing import deposition_path as dp
from ..slicing import deposition_process as proc
from ..slicing import reference_layer_sequence as rls
from ..slicing import reference_plane_slicing as rps
from . import evolve_layer_travel as lt
from . import evolve_operators as ops
from . import evolve_path as ep

VERSION = 'EVOLVE_03_SEAM_V1'
OBJECTIVE_VERSION = 'EVOLVE_03_OBJ_V1'
OBJECTIVES = ('travel_mm', 'min_certified_slack_mm')
MINIMISE = {'travel_mm': True, 'min_certified_slack_mm': False}
EPSILON = {'travel_mm': 1e-6, 'min_certified_slack_mm': 1e-6}
BEST_EPSILON_MM = 1e-6                 # a reported improvement is larger than this
MAX_SCALAR_DEGRADATION_MM = 100.0      # elite diversity window around the best F
VOLUME_TOLERANCE_MM3 = 1e-9            # summation-order roundoff only
ELITE_CAP = ep.ELITE_CAP_MAX           # 16
CACHE_MAX = 4096
FEASIBLE = ep.FEASIBLE_MODEL
REJECTED = 'REJECTED'
IMPROVED = 'IMPROVED'
NOT_IMPROVED = 'NOT_IMPROVED'
NO_DOF = 'NO_OPTIMIZABLE_DEGREES_OF_FREEDOM'
OPERATORS = ('seam_shift', 'seam_jump', 'seam_nearest', 'crossover')
OPERATOR_WEIGHTS = (3.0, 2.0, 2.0, 1.5)
CLEAR = ('NO_PRIOR_MATERIAL', 'MODEL_WORKPIECE_CLEAR')


def sha(obj):
    return lt.sha(obj)


file_sha256 = lt.file_sha256


def module_sha256():
    return file_sha256(__file__)


@dataclass(frozen=True)
class SeamCandidate:
    task_sha256: str
    seams: tuple
    origin: str = 'reference'

    @property
    def candidate_id(self):
        return 'sc-' + sha({'task': self.task_sha256, 'seams': list(self.seams)})[:16]

    def to_json(self):
        return {'candidate_id': self.candidate_id, 'task_sha256': self.task_sha256,
                'seams': list(self.seams), 'origin': self.origin}


@dataclass(frozen=True)
class TaskSpec:
    """Everything a (worker) process needs to rebuild the same problem."""
    stl_path: str
    process: dict
    step_mm: float = 0.2
    mode: str = rls.S0_PLANAR_XY
    layers: tuple = (0,)
    name: str = 'evolve_03'
    sequence_extra: tuple = ()          # extra SequenceParams fields as (name, value) pairs


def process_params(spec_process):
    fields = {f.name for f in dataclasses.fields(proc.ProcessParams)}
    return proc.ProcessParams(**{k: v for k, v in spec_process.items() if k in fields})


class SeamProblem:
    """One reference STL, one VIS-03 layer window, explicit process parameters."""

    def __init__(self, spec, engine=None):
        self.spec = spec
        self.engine = engine if engine is not None else m5.engine_for('config-v1.2')
        if self.engine.profile.name != 'config-v1.2':
            raise ValueError('EVOLVE-03 requires the explicit config-v1.2 profile')
        from ..mesh_io import load_stl
        self.stl_path = Path(spec.stl_path)
        self.params = process_params(spec.process)
        self.md = rps.prepare_mesh(load_stl(self.stl_path))
        kw = {'mode': spec.mode, 'step_mm': spec.step_mm, **dict(spec.sequence_extra)}
        self.seq = rls.validate_sequence(rls.generate_sequence(
            self.md, 'evolve_03:' + self.stl_path.name, rls.SequenceParams(**kw)), self.md)
        self.placement = lt.ModelPlacement.from_mesh(self.md)
        self.mapper = lt.ContourMapper(self.engine)
        self.model = {'name': self.stl_path.name, 'mesh_sha256': lt.mesh_sha256(self.md),
                      'source_file_sha256': file_sha256(self.stl_path)}
        self.layers = tuple(spec.layers)
        self.base = lt.build_layer_travel_problem(
            spec.name, self.engine, self.mapper, self.md, self.model, self.seq,
            {'layers': list(self.layers)}, placement=self.placement)
        # every vertex state of every contour (02B mapper), to place any seam anchor
        self.points, self.states = [], []
        for i in self.layers:
            layer = self.seq.layers[i]
            orient = self.mapper.orientation(layer.plane_normal)
            for contour in layer.slice_result.contours:
                pts = self.placement.model_to_plate(contour.points)
                res, states = self.mapper.map_contour(pts, orient, keep_states=True)
                if res['status'] != lt.MAPPED:
                    raise ValueError(f"contour not mapped: {res['status']}")
                self.points.append(np.asarray(pts, dtype=float))
                self.states.append([tuple(s) for s in states])
        self.sizes = tuple(len(p) for p in self.points)
        self.contour_ids = tuple(c.contour_id for c in self.base.contours)
        self.reference_seams = tuple(a.vertex_index for a in self.base.anchors)
        self.supports = tuple((self.seq.layers[i].layer_id, dp.build_plate_support(self.engine))
                              for i in self.layers[:1] if i == 0)
        self.task = {
            'version': VERSION, 'objective_version': OBJECTIVE_VERSION,
            'objectives': {k: ('min' if MINIMISE[k] else 'max') for k in OBJECTIVES},
            'epsilon': EPSILON, 'best_epsilon_mm': BEST_EPSILON_MM,
            'volume_tolerance_mm3': VOLUME_TOLERANCE_MM3,
            'stl_sha256': self.model['source_file_sha256'],
            'mesh_sha256': self.model['mesh_sha256'], 'sequence': self.base.sequence,
            'window': list(self.layers), 'placement': self.placement.to_json(),
            'machine': lt.machine_record(self.engine), 'process': self.params.to_json(),
            'height_equality_rule': dp.height_equality_rule(),
            'deposition_algorithm_sha256': dp._algorithm_hashes(),
            'evolve_deposition_sha256': module_sha256(),
            'interpolation': m5.JOINT_LINEAR_5D,
            'supports': [k for k, _ in self.supports],
            'contours': [{'contour_id': c.contour_id, 'points_sha256': c.points_sha256,
                          'vertices': n, 'nesting_depth': c.nesting_depth}
                         for c, n in zip(self.base.contours, self.sizes)],
        }
        self.task_sha256 = sha(self.task)
        self._cache = {}
        self._reference_volume = None

    # -- candidates ------------------------------------------------------------------
    def candidate(self, seams, origin='reference'):
        return SeamCandidate(self.task_sha256, tuple(int(s) for s in seams), origin)

    @property
    def reference(self):
        return self.candidate(self.reference_seams, 'reference')

    def seams_valid(self, cand):
        return (isinstance(cand, SeamCandidate) and cand.task_sha256 == self.task_sha256
                and len(cand.seams) == len(self.sizes)
                and all(type(s) is int and 0 <= s < n for s, n in zip(cand.seams, self.sizes)))

    # -- 02B PathIR carrying the seams into PATH-BRIDGE --------------------------------
    def path_ir(self, seams):
        anchors = [lt.ContourAnchor(cid, int(v), tuple(float(x) for x in self.points[k][v]),
                                    self.states[k][v])
                   for k, (cid, v) in enumerate(zip(self.contour_ids, seams))]
        refs = {c.contour_id: c for c in self.base.contours}
        base = {'name': self.base.name, 'model': self.model, 'sequence':
                self.base.sequence['sequence_id'], 'window': list(self.layers),
                'placement': self.placement.to_json()}
        travels, results = [], []
        for k, (a, b) in enumerate(zip(anchors, anchors[1:])):
            same = refs[a.contour_id].layer_index == refs[b.contour_id].layer_index
            tid = 'trv-' + sha({'base': base, 'from': a.to_json(), 'to': b.to_json(),
                                'k': k})[:16]
            problem = ep.PathProblem(
                name=f'{self.base.name}:T{k}', start_q=a.q, goal_q=b.q,
                seeds=tuple(ops.retract_seed(a.q, b.q, d) for d in self.base.lifts_mm),
                description=f'{a.contour_id}[{a.vertex_index}] → {b.contour_id}[{b.vertex_index}]')
            travels.append(lt.TravelSpec(tid, k, lt.INTRA_LAYER if same else lt.INTER_LAYER,
                                         a.contour_id, b.contour_id, problem))
            opt = ep.Optimizer(self.engine, problem, ep.default_run_config(problem.name))
            _, feasible = opt.baseline()
            c0, ev0, nrm = ep.baseline_normalisation(feasible, problem.max_waypoints)
            results.append({'candidate': c0.to_json(), 'segments': ev0['segments'],
                            'status': lt.MODEL_MACHINE_VALIDATED,
                            'objectives': ev0['objectives'], 'F': None, 'baseline_F': None,
                            'normalisation': nrm})
        problem = dataclasses.replace(self.base, anchors=anchors, travels=travels)
        return lt.path_ir(problem, results, lt.qualify_plan(
            [r['status'] for r in results], True, True))

    def resolver(self):
        refs = {}
        for i in self.layers:
            for r in lt.contour_refs(self.seq, self.seq.layers[i]):
                refs[r.contour_id] = r.points_sha256
        return lambda c: refs.get(c['contour_id'])

    # -- evaluation -------------------------------------------------------------------
    def evaluate_full(self, cand):
        """Fresh build + chronological evaluation. Returns (record, plan, error)."""
        if not self.seams_valid(cand):
            return None, None, 'INVALID_CANDIDATE'
        pir = self.path_ir(cand.seams)
        if lt.check_path_ir(pir, self.resolver()):
            return None, None, 'SEAM_PATHIR_INVALID'
        plan = dp.build_deposition_path(
            self.seq, self.placement, self.params, self.engine, mesh_data=self.md,
            stl_path=self.stl_path, layer_indices=self.layers, reference_pathir=pir)
        if plan.failure is not None:
            return None, plan, 'PLAN_' + str(plan.failure.get('reason'))
        if tuple(c.start_vertex for c in plan.contours) != cand.seams:
            return None, plan, 'SEAM_NOT_APPLIED'
        ev = dp.evaluate_deposition_path(plan, dp.GeometryContext(self.engine, self.supports))
        return json.loads(json.dumps(ev.to_json())), plan, None

    def reference_volume(self):
        if self._reference_volume is None:
            record, _, err = self.evaluate_full(self.reference)
            if err is not None or record['failure'] is not None:
                raise ValueError(f"reference program is not a complete E>0 program: "
                                 f"{err or record['failure'].get('reason')}")
            self._reference_volume = record['deposited_volume_mm3']
        return self._reference_volume

    def validate(self, cand, record, expected_volume=None):
        """B-validation of a serialised PATH-BRIDGE record; returns (status, reason, obj)."""
        if record is None:
            return REJECTED, 'NO_RECORD', None
        ident = record.get('identity') or {}
        try:
            dp.validate_deposition_record(record, ident)
        except ValueError as exc:
            return REJECTED, ('RECORD_CHECKSUM' if 'checksum' in str(exc)
                              else 'RECORD_IDENTITY'), None
        machine = ident.get('machine') or {}
        task_machine = self.task['machine']
        if (ident.get('model_mesh_sha256') != self.task['mesh_sha256']
                or ident.get('stl_sha256') != self.task['stl_sha256']
                or ident.get('process') != self.task['process']
                or ident.get('height_equality_rule') != self.task['height_equality_rule']
                or ident.get('deposition_algorithm_sha256')
                != self.task['deposition_algorithm_sha256']
                or machine.get('engine_sha256') != task_machine['engine_sha256']
                or machine.get('machine_fingerprint') != task_machine['machine_fingerprint']
                or (ident.get('sequence') or {}).get('id') != self.task['sequence']['sequence_id']
                or list((ident.get('sequence') or {}).get('layers', ())) != self.task['window']):
            return REJECTED, 'FOREIGN_TASK_IDENTITY', None
        if record.get('failure') is not None or record.get('status') != 'MODEL_EVALUATED':
            return REJECTED, 'UNRESOLVED:' + str((record.get('failure') or {}).get('reason')), None
        if record['status_summary'].get('overall') != 'MODEL_EVALUATED_COMPLETE':
            return REJECTED, 'INCOMPLETE', None
        if record.get('physical') != m5.QUALIFICATION:
            return REJECTED, 'QUALIFICATION_CHANGED', None
        operations = record['operations']
        kinds = [o['op'] for o in operations]
        if not kinds or kinds[0] != 'START' or kinds[-1] != 'STOP' or \
                set(kinds[1:-1]) - {'EXTRUDE', 'TRAVEL'}:
            return REJECTED, 'OPERATION_SEQUENCE', None
        text = json.dumps([record['status'], record['status_summary']['overall']])
        if any(label in text for label in dp.FORBIDDEN_LABELS):
            return REJECTED, 'FORBIDDEN_LABEL', None
        # chronological E and volume
        volume = 0.0
        for a, b in zip(operations, operations[1:]):
            if a['e_end_filament_mm'] != b['e_start_filament_mm']:
                return REJECTED, 'E_DISCONTINUOUS', None
        for o in operations[1:-1]:
            if o['op'] == 'TRAVEL' and (o['delta_filament_mm'] != 0.0
                                        or o['delta_volume_mm3'] != 0.0):
                return REJECTED, 'TRAVEL_EXTRUDES', None
            if o['op'] == 'EXTRUDE':
                if not o['delta_filament_mm'] > 0.0 or not o['delta_volume_mm3'] > 0.0:
                    return REJECTED, 'EXTRUDE_WITHOUT_MATERIAL', None
                volume += o['delta_volume_mm3']
        if abs(volume - record['deposited_volume_mm3']) > VOLUME_TOLERANCE_MM3:
            return REJECTED, 'VOLUME_RECORD_MISMATCH', None
        if expected_volume is not None and \
                abs(record['deposited_volume_mm3'] - expected_volume) > VOLUME_TOLERANCE_MM3:
            return REJECTED, 'MATERIAL_CHANGED', None
        # PathEvidence of every emitted operation
        slack = []
        for o in operations[1:-1]:
            kin = o.get('kinematics') or {}
            if kin.get('status') != m5.NO_DETECTED_VIOLATION or not all(
                    (kin.get('certificates') or {}).get(c) is True for c in m5.CERTIFICATES):
                return REJECTED, 'KINEMATIC_EVIDENCE', None
            if (o.get('workpiece_collision') or {}).get('status') not in CLEAR:
                return REJECTED, 'WORKPIECE_EVIDENCE', None
            if o['op'] == 'EXTRUDE':
                dep = o.get('deposition') or {}
                curve = o.get('curve') or {}
                if dep.get('status') != proc.ESTIMATED or curve.get('rule') != m5.JOINT_LINEAR_5D:
                    return REJECTED, 'DEPOSITION_EVIDENCE', None
            slack.append(float(kin['certified_slack_lb_mm']))
        # topology: contour order, closed full cycles starting at the seam
        by_contour = {}
        order = []
        for o in operations[1:-1]:
            if o['op'] == 'EXTRUDE':
                if o['contour_id'] not in by_contour:
                    order.append(o['contour_id'])
                by_contour.setdefault(o['contour_id'], []).append(
                    (o['curve']['vertex_from'], o['curve']['vertex_to']))
        if tuple(order) != self.contour_ids:
            return REJECTED, 'CONTOUR_ORDER_OR_COVERAGE', None
        for k, cid in enumerate(self.contour_ids):
            edges = by_contour[cid]
            if (edges[0][0] != cand.seams[k] or edges[-1][1] != cand.seams[k]
                    or any(a[1] != b[0] for a, b in zip(edges, edges[1:]))
                    or len({e[0] for e in edges}) != len(edges)):
                return REJECTED, 'CONTOUR_NOT_CLOSED_FROM_SEAM', None
        # objectives
        travel = 0.0
        for o in operations[1:-1]:
            if o['op'] != 'TRAVEL':
                continue
            q0, q1 = o['q0'], o['q1']
            if list(q0[2:]) != list(q1[2:]):
                return REJECTED, 'TRAVEL_METRIC_UNSUPPORTED', None
            travel += math.hypot(q1[0] - q0[0], q1[1] - q0[1])  # fixed bed: plate = XY
        objectives = {'travel_mm': travel, 'min_certified_slack_mm': min(slack)}
        return FEASIBLE, None, objectives

    def evaluate(self, cand, use_cache=True):
        """Compact evaluation; the cache is keyed by (task hash, candidate id)."""
        key = (self.task_sha256, getattr(cand, 'candidate_id', None))
        if use_cache and key in self._cache:
            return self._cache[key]
        t0 = time.perf_counter()
        record, _, error = self.evaluate_full(cand)
        if error is not None:
            out = {'status': REJECTED, 'reason': error, 'objectives': None}
        else:
            status, reason, obj = self.validate(cand, record, self.reference_volume())
            out = {'status': status, 'reason': reason, 'objectives': obj,
                   'record_sha256': record['content_sha256'],
                   'volume_mm3': record['deposited_volume_mm3'],
                   'filament_mm': record['deposited_filament_mm'],
                   'operations': {k: [o['op'] for o in record['operations']].count(k)
                                  for k in ('EXTRUDE', 'TRAVEL')}}
        out.update({'candidate': cand.to_json() if isinstance(cand, SeamCandidate) else None,
                    'task_sha256': self.task_sha256,
                    'seconds': round(time.perf_counter() - t0, 4)})
        if use_cache:
            if len(self._cache) >= CACHE_MAX:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = out
        return out

    def cache_get(self, task_sha256, candidate_id):
        """Foreign task hashes are refused, never translated."""
        if task_sha256 != self.task_sha256:
            raise ValueError('FOREIGN_TASK_HASH')
        return self._cache.get((task_sha256, candidate_id))

    # -- exact geometric optimum of the travel objective (independent check) ---------------
    def travel_optimum(self):
        """Dynamic programme over the fixed contour chain on the plate points (same layer =
        same tip offset, so the plate distance equals the contour-point distance)."""
        if len(self.points) < 2:
            return {'travel_mm': 0.0, 'seams': list(self.reference_seams)}
        cost = np.zeros(len(self.points[0]))
        back = []
        for a, b in zip(self.points, self.points[1:]):
            d = np.linalg.norm(a[:, None, :2] - b[None, :, :2], axis=2) + cost[:, None]
            back.append(np.argmin(d, axis=0))
            cost = d.min(axis=0)
        last = int(np.argmin(cost))
        seams = [last]
        for arg in reversed(back):
            seams.append(int(arg[seams[-1]]))
        return {'travel_mm': float(cost[last]), 'seams': list(reversed(seams)),
                'method': 'exact DP over vertex anchors (geometry only; PATH-BRIDGE decides '
                          'feasibility)'}


# ---------------------------------------------------------------------------
# elite archive (EVOLVE-02A admission formula on the EVOLVE-03 objectives)
# ---------------------------------------------------------------------------

def _minform(obj):
    return [obj[k] if MINIMISE[k] else -obj[k] for k in OBJECTIVES]


def eps_dominates(a, b):
    return all(x <= y + EPSILON[k] for k, x, y in zip(OBJECTIVES, _minform(a), _minform(b)))


def strictly_dominates(a, b):
    xa, xb = _minform(a), _minform(b)
    return all(x <= y for x, y in zip(xa, xb)) and any(
        x < y - EPSILON[k] for k, x, y in zip(OBJECTIVES, xa, xb))


def scalar_f(obj):
    return obj['travel_mm']


class SeamEliteArchive:
    def __init__(self, cap=ELITE_CAP):
        if not 0 < cap <= ELITE_CAP:
            raise ValueError('elite cap 1…16')
        self.cap = cap
        self.members = {}
        self.best = None

    def sorted_members(self):
        return sorted(self.members.values(), key=lambda m: (m['F'], m['candidate']['candidate_id']))

    def consider(self, evaluation):
        if evaluation.get('status') != FEASIBLE:
            return False, 'NOT_FEASIBLE'
        cid = evaluation['candidate']['candidate_id']
        if cid in self.members or (self.best and self.best['candidate']['candidate_id'] == cid):
            return False, 'DUPLICATE'
        obj = evaluation['objectives']
        F = scalar_f(obj)
        for m in self.members.values():
            if eps_dominates(m['objectives'], obj):
                return False, 'DOMINATED'
        if self.best is not None and F > self.best['F'] + MAX_SCALAR_DEGRADATION_MM:
            return False, 'DEGRADED'
        entry = {'candidate': evaluation['candidate'], 'objectives': obj, 'F': F,
                 'record_sha256': evaluation.get('record_sha256')}
        for k in [k for k, m in self.members.items() if strictly_dominates(obj, m['objectives'])]:
            del self.members[k]
        self.members[cid] = entry
        improved = self.best is None or F < self.best['F'] - BEST_EPSILON_MM
        if improved:
            self.best = entry
        best_id = self.best['candidate']['candidate_id']
        while len(self.members) > self.cap:
            victim = max((m for k, m in self.members.items() if k != best_id),
                         key=lambda m: (m['F'], m['candidate']['candidate_id']))
            del self.members[victim['candidate']['candidate_id']]
        return True, 'IMPROVED_BEST' if improved else 'ADMITTED'

    def to_json(self):
        return {'cap': self.cap, 'members': self.sorted_members(), 'best': self.best}


# ---------------------------------------------------------------------------
# operators (new: seam technology); deterministic per (seed, generation, index)
# ---------------------------------------------------------------------------

def propose(rng, parents, best, problem):
    sizes = problem.sizes
    pool = parents or [best]
    parent = pool[int(rng.integers(len(pool)))]['candidate']['seams']
    weights = np.asarray(OPERATOR_WEIGHTS)
    op = OPERATORS[int(rng.choice(len(OPERATORS), p=weights / weights.sum()))]
    seams = list(parent)
    k = int(rng.integers(len(sizes)))
    if op == 'seam_shift':
        step = int(rng.integers(1, max(2, sizes[k] // 4) + 1)) * (1 if rng.random() < 0.5 else -1)
        seams[k] = (seams[k] + step) % sizes[k]
    elif op == 'seam_jump':
        seams[k] = int(rng.integers(sizes[k]))
    elif op == 'seam_nearest':
        # seam of contour k nearest to the end (= seam) of the previous contour, or for the
        # first contour nearest to the next contour's seam
        if k > 0:
            ref = problem.points[k - 1][seams[k - 1]]
        else:
            ref = problem.points[1][seams[1]] if len(sizes) > 1 else problem.points[0][seams[0]]
        seams[k] = int(np.argmin(np.linalg.norm(problem.points[k][:, :2] - ref[:2], axis=1)))
    else:  # crossover
        other = pool[int(rng.integers(len(pool)))]['candidate']['seams']
        seams = [a if rng.random() < 0.5 else b for a, b in zip(parent, other)]
    return problem.candidate(seams, op)


# ---------------------------------------------------------------------------
# evolution (serial or process pool; admission always in deterministic child order)
# ---------------------------------------------------------------------------

_WORKER = {}


def _worker_init(spec):
    _WORKER['problem'] = SeamProblem(spec)


def _worker_eval(seams):
    problem = _WORKER['problem']
    return problem.evaluate(problem.candidate(seams), use_cache=False)


def search_space(problem):
    return int(np.prod(problem.sizes, dtype=object))


def run_evolution(problem, *, seed, budget, processes=1, batch=8, log=None):
    """Bounded evolution from the reference program. Returns a JSON-able result."""
    t_start = time.perf_counter()
    archive = SeamEliteArchive()
    ref_eval = problem.evaluate(problem.reference)
    if ref_eval['status'] != FEASIBLE:
        return {'status': 'BLOCKED_REFERENCE_NOT_FEASIBLE', 'reference': ref_eval}
    archive.consider(ref_eval)
    seen = {problem.reference.candidate_id}
    evaluations, history, rejected = 1, [], {}
    accepted_total = 0
    eval_seconds = [ref_eval['seconds']]
    space = search_space(problem)
    pool = None
    if processes > 1:
        import multiprocessing as mp
        pool = mp.get_context('spawn').Pool(processes, _worker_init, (problem.spec,))
    stop = 'BUDGET'
    generation = 0
    try:
        while evaluations < budget:
            generation += 1
            want = min(batch, budget - evaluations)
            children, index, attempts = [], 0, 0
            parents = archive.sorted_members()
            while len(children) < want and attempts < 64 * want and len(seen) < space:
                rng = ops.child_rng(seed, generation, index)
                index += 1
                child = propose(rng, parents, archive.best, problem)
                if child.candidate_id in seen:
                    attempts += 1
                    continue
                seen.add(child.candidate_id)
                children.append(child)
            if not children:
                stop = 'SEARCH_SPACE_EXHAUSTED' if len(seen) >= space else 'NO_NEW_CANDIDATES'
                break
            if pool is None:
                results = [problem.evaluate(c) for c in children]
            else:
                results = pool.map(_worker_eval, [c.seams for c in children])
                for c, r in zip(children, results):
                    if r['task_sha256'] != problem.task_sha256:     # foreign worker state
                        r.update({'status': REJECTED, 'reason': 'FOREIGN_TASK_HASH',
                                  'objectives': None})
                    r['candidate'] = c.to_json()        # keep the operator origin
            gen_acc = 0
            gen_rej = {}
            for r in results:
                evaluations += 1
                eval_seconds.append(r['seconds'])
                if r['status'] != FEASIBLE:
                    gen_rej[r['reason']] = gen_rej.get(r['reason'], 0) + 1
                    rejected[r['reason']] = rejected.get(r['reason'], 0) + 1
                    continue
                ok, why = archive.consider(r)
                gen_acc += ok
                if not ok:
                    gen_rej['ARCHIVE_' + why] = gen_rej.get('ARCHIVE_' + why, 0) + 1
            accepted_total += gen_acc
            history.append({'generation': generation, 'evaluated': len(results),
                            'admitted': gen_acc, 'not_admitted': gen_rej,
                            'best_F': archive.best['F'],
                            'best_objectives': archive.best['objectives'],
                            'best_candidate': archive.best['candidate']['candidate_id'],
                            'elite_size': len(archive.members),
                            'wall_s': round(time.perf_counter() - t_start, 3)})
            if log:
                log(f"gen {generation}: eval {evaluations}/{budget} best F "
                    f"{archive.best['F']:.6f} elite {len(archive.members)}")
        if evaluations >= space and stop == 'BUDGET':
            stop = 'SEARCH_SPACE_EXHAUSTED'
    finally:
        if pool is not None:
            pool.close()
            pool.join()
    ref_obj = ref_eval['objectives']
    best = archive.best
    if len(problem.sizes) < 2:
        status = NO_DOF
    elif best['F'] < scalar_f(ref_obj) - BEST_EPSILON_MM:
        status = IMPROVED
    else:
        status = NOT_IMPROVED
    seconds = sorted(eval_seconds)
    p95 = seconds[max(0, math.ceil(0.95 * len(seconds)) - 1)]
    return {
        'status': status, 'stop_reason': stop, 'seed': seed, 'budget': budget,
        'processes': processes, 'batch': batch, 'evaluations': evaluations,
        'unique_candidates': len(seen), 'search_space': space,
        'admitted_total': accepted_total + 1, 'rejected_by_reason': rejected,
        'reference': {'candidate': ref_eval['candidate'], 'objectives': ref_obj,
                      'F': scalar_f(ref_obj), 'volume_mm3': ref_eval['volume_mm3'],
                      'record_sha256': ref_eval['record_sha256']},
        'best': best, 'elite': archive.sorted_members(),
        'improvement': {'travel_mm': scalar_f(ref_obj) - best['F'],
                        'travel_rel': ((scalar_f(ref_obj) - best['F']) / scalar_f(ref_obj)
                                       if scalar_f(ref_obj) > 0 else 0.0),
                        'min_slack_delta_mm': best['objectives']['min_certified_slack_mm']
                        - ref_obj['min_certified_slack_mm']},
        'travel_optimum': problem.travel_optimum(),
        'history': history,
        'timing': {'wall_s': round(time.perf_counter() - t_start, 3),
                   'eval_p95_s': p95, 'eval_median_s': seconds[len(seconds) // 2]},
        'task_sha256': problem.task_sha256,
    }


def reverify(spec, members):
    """Fresh engine (new Motion5DEngine, not the cached one), fresh problem, no cache: every
    final candidate is rebuilt and re-evaluated with all evidence."""
    from ..machine import machine_profiles as mp
    engine = m5.Motion5DEngine(mp.load_active_profile('config-v1.2'), m5.Motion5DSettings())
    problem = SeamProblem(spec, engine=engine)
    out = []
    for m in members:
        cand = problem.candidate(m['candidate']['seams'], m['candidate'].get('origin', 'final'))
        r = problem.evaluate(cand, use_cache=False)
        out.append({'candidate_id': cand.candidate_id, 'status': r['status'],
                    'reason': r['reason'], 'objectives': r['objectives'],
                    'same_objectives': r['objectives'] == m['objectives'],
                    'same_record': r.get('record_sha256') == m.get('record_sha256'),
                    'task_sha256_equal': problem.task_sha256 == m['candidate']['task_sha256']})
    return out
