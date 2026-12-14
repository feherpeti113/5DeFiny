"""STRAND-02: strand scheduling and bounded generational optimisation (opt-in, no live caller).

Input: a STRAND-01 ``StrandModel`` with its graph (``strand_graph.build_graph``) and the orientation
candidates of its sections / islands / strands (``strand_orientation``). Nothing here changes a
strand, a layer, a section or an island; the geometry, the graph and the orientation candidates
are computed once (``StaticCache``) and every candidate execution refers to them.

Three separate statuses
-----------------------
* LOCAL (STRAND-01, unchanged): the support verdict of a strand against all strands of the model
  (``OVERLAP_RATIO_CAPSULE_V1``): ACCEPTED, REJECTED or UNRESOLVED. It says nothing about whether
  the material under the strand can itself be deposited.
* TRANSITIVE BUILDABILITY (``buildability``): in a topological order of the graph a strand is
  BUILDABLE when it is locally ACCEPTED and all of its SUPPORT / ANCHOR parents are buildable. If
  one of them is not, its support is evaluated again with the same kernels (``coverage``,
  ``anchors``, ``classify``) against the material that can be deposited, every strand that cannot
  be removed from the support index: if the strand is still ACCEPTED it is
  BUILDABLE_ALTERNATIVE_SUPPORT (its effective parents are the ones found then), else
  BLOCKED_BY_PARENT, with the parents that are missing and the root causes (the locally rejected,
  unresolved or excluded strands it depends on). SHADOW parents are order, not support: a missing
  SHADOW parent blocks nothing. Support across a missing section is never assumed: only material
  that touches the bottom of a bead within the contact tolerance supports it (STRAND-01), there
  are no ORDER links around UNRESOLVED sections (``bead_scheduling.units_of`` has them; they are
  dropped here). The passes repeat until no status changes.
* EXECUTION READINESS (``ExecutionEvaluator``): a strand of one execution is READY if it is
  executable on its own (a qualified orientation, thickness within the profile range, no
  extruding orientation change inside it), all its effective parents (and the policy of the mode)
  come before it, it does not stand more than ``ahead`` above the lowest strand not yet deposited,
  and no deposited material near the nozzle / under the head stands above its tip plane by more
  than ``bead_scheduling.Reach`` allows. Heights are taken along the tool axis of the strand
  being deposited (plate Z for a vertical axis, so planar layers are checked exactly as
  ``bead_scheduling`` does); the horizontal distances stay plate-XY boxes (an approximation for
  tilted axes: the collision of the moving machine is certified in STRAND-03, not here). Strands that are not executable are removed first and
  buildability is propagated again without them (``executable``): what stands on them is
  BLOCKED_BY_PARENT for execution.

Orientations: only qualified candidates are selected: NOMINAL (tool axis = surface normal),
``deposition = KERNEL_VALIDATED``, status FEASIBLE. GRID candidates (``NOT_QUALIFIED_DEVIATED``) stay
in the records for research and are never selected. Between strands the bed turns with E = 0 (stop
and turn; time from the PROVISIONAL dynamics, motion not certified: STRAND-03); a strand whose
normal changes along it would need an extruding orientation change: BLOCKED_TRANSITION (M19
TRANSITION_UNVALIDATED, M20 BLOCKED_TRANSITION).

Scheduling modes (STRAND-00 §5.3: the DAG plus POLICY edges; the policy is part of the record)
-------------------------------------------------------------------------------------------
* CONVENTIONAL: every strand of reference surface k before those of k + 1, in an island the
  perimeters before the infill; the default execution is ``strand_graph.conventional_execution``
  (the planar slicer's order) without the strands that cannot be executed.
* REGIONAL: scheduling regions are chains of islands (a region is cut where its islands split or
  merge – the SPLIT rule of ``region_slicing`` applied to the islands of the strand graph); inside a
  region layer by layer, a region is continued while ``bead_scheduling.Scheduler.advance`` allows
  (bounded advance and ``Reach``), then the next region in region order.
* CROSS_LAYER: only the DAG and ``ahead``: ``bead_scheduling.Scheduler`` unchanged (cost-based
  pick, ``ahead`` from ``dry_runs``), on units whose dependencies are the strand graph's.
* HYBRID: a rule per region: regions that stand on the bed LAYER (one layer front shared by
  all of them, in step order: a LAYER unit is taken only when no LAYER unit of an earlier step is
  left), the others REGION (as in REGIONAL). With every region on the bed it is CONVENTIONAL.
Units are expanded to strands in generation order. Every result is checked independently:
M17 ``admissible`` on (effective DAG ∪ POLICY) pairs, plus the sequential checks above.

Generations (``optimise``)
--------------------------
Generation 0: one execution per mode. Then ``generations`` × ``children`` candidates, each from one
parent of the current non-dominated set (round robin over the modes) with 1–3 mutations of the
active variables V01–V10 (``VARIABLES``), drawn by a PCG64 generator seeded from the parent's id
and the child's place (deterministic). V11–V32 are carried unchanged as INACTIVE. A candidate whose
execution was seen before is a duplicate and is not evaluated again. A child inherits the parent's
geometry, graph and orientation caches by reference and the parent's per-position results: only
the positions between the first and the last changed one (and the leg after it) are evaluated
again, which is exact because the deposited set is the same outside that window (checked against
a full evaluation, ``ExecutionEvaluator.evaluate(..., parent=None)``). Objectives (all minimised,
estimates, PROVISIONAL): time s, actuator travel mm (|ΔZ1| + |ΔZ2| + |ΔZ3|), orientation changes,
E = 0 XY travel mm, extrusion interruptions. Every non-dominated candidate is kept; the ranking
inside the front is lexicographic in that order. No exhaustive search.

Nothing here is a machine command; physical status NOT_QUALIFIED.
"""
from __future__ import annotations

import copy
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, replace
import hashlib
import heapq
import json
import math
import time
from typing import Optional

import numpy as np

from core.learning import global_route as _route
from core.machine import machine_dynamics as _dyn
from . import adaptive_layers as al
from . import bead_scheduling as bs
from . import layer_toolpath as lt
from . import strand_graph as sg
from . import strand_orientation as so

VERSION = 'STRAND_SCHEDULE_V1'
PHYSICAL_STATUS = 'NOT_QUALIFIED'

CONVENTIONAL, REGIONAL, CROSS_LAYER, HYBRID = 'CONVENTIONAL', 'REGIONAL', 'CROSS_LAYER', 'HYBRID'
MODES = (CONVENTIONAL, REGIONAL, CROSS_LAYER, HYBRID)
LAYER_RULE, REGION_RULE = 'LAYER', 'REGION'

BUILDABLE = 'BUILDABLE'
BUILDABLE_ALTERNATIVE = 'BUILDABLE_ALTERNATIVE_SUPPORT'
BLOCKED_BY_PARENT = 'BLOCKED_BY_PARENT'
NOT_BUILDABLE_REJECTED = 'NOT_BUILDABLE_LOCAL_REJECTED'
NOT_BUILDABLE_UNRESOLVED = 'NOT_BUILDABLE_LOCAL_UNRESOLVED'
NOT_BUILDABLE_CYCLE = 'NOT_BUILDABLE_SUPPORT_CYCLE'   # mutual support has no order
EXCLUDED = 'NOT_EXECUTABLE'
BUILT = (BUILDABLE, BUILDABLE_ALTERNATIVE)

READY = 'READY'
NO_ORIENTATION = 'NO_ORIENTATION_CANDIDATES'
NO_QUALIFIED = 'NO_QUALIFIED_ORIENTATION'
THICKNESS = 'THICKNESS_OUT_OF_RANGE'
BLOCKED_TRANSITION = 'BLOCKED_TRANSITION'
ORDER, POLICY, AHEAD, NOZZLE, HEAD = 'ORDER', 'POLICY', 'AHEAD', 'NOZZLE_REACH', 'HEAD_REACH'
EXECUTABLE, REJECTED, DUPLICATE = 'EXECUTABLE', 'REJECTED', 'DUPLICATE'

VARIABLES = (
    ('V01', 'STRAND_ORDER', 'strand deposition order'),
    ('V02', 'TRAVERSAL_DIRECTION', 'strand traversal direction'),
    ('V03', 'SEAM', 'seam position (start vertex of a loop)'),
    ('V04', 'ISLAND_ORDER', 'island order'),
    ('V05', 'SECTION_ORDER', 'section order'),
    ('V06', 'REGION_ORDER', 'region order'),
    ('V07', 'GROUPING', 'strand grouping (unit visit split / merged)'),
    ('V08', 'SUPPORT_ALTERNATIVE', 'alternative physically valid support dependencies'),
    ('V09', 'TABLE_TILT', 'table tilt angle (qualified candidates only)'),
    ('V10', 'TABLE_AZIMUTH', 'table tilt azimuth (qualified candidates only)'),
)
ACTIVE = tuple(v for v, _, _ in VARIABLES)
INACTIVE = tuple(f'V{k:02d}' for k in range(11, 33))
INACTIVE_NOTE = ('carried unchanged (INACTIVE_PRESERVED); the repository has no catalogue of '
                 'V11–V32 (EXMATH-00 lists genes under other names): names are an owner input')


class ScheduleError(ValueError):
    def __init__(self, code, **detail):
        super().__init__(f'{code}: {detail}' if detail else code)
        self.code, self.detail = code, detail


def _sha(data) -> str:
    text = json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


# ------------------------------------------------------------------ parameters
@dataclass(frozen=True)
class ScheduleParams:
    thickness_min_mm: float = 0.05          # owner STRAND-02: local layer / strand thickness
    thickness_max_mm: float = 0.30
    deposition_speed_mm_s: Optional[float] = None   # None: the dynamics' nominal minimum (60)
    continuity_gap_ratio: float = 2.0       # a travel longer than this × width interrupts
    lift_margin_mm: float = 1.0             # bead_scheduling.BeadPolicy.margin_mm
    regional_ahead_mm: Optional[float] = None   # None: the largest BeadPolicy.ahead_mm
    generations: int = 6
    children: int = 8
    seed: int = 20261211
    min_mutations: int = 1
    max_mutations: int = 3
    retries: int = 12

    def __post_init__(self):
        if not 0.0 < self.thickness_min_mm <= self.thickness_max_mm:
            raise ScheduleError('INVALID_PARAMETER', field='thickness')
        if not 1 <= self.min_mutations <= self.max_mutations <= 3:
            raise ScheduleError('INVALID_PARAMETER', field='mutations')
        for name in ('continuity_gap_ratio', 'lift_margin_mm'):
            if not math.isfinite(getattr(self, name)) or getattr(self, name) < 0:
                raise ScheduleError('INVALID_PARAMETER', field=name)
        if self.generations < 0 or self.children < 1 or self.retries < 1:
            raise ScheduleError('INVALID_PARAMETER', field='budget')

    def to_json(self):
        return {'version': VERSION, **asdict(self),
                'status': {'thickness': 'PROVISIONAL (owner STRAND-02 range)',
                           'deposition_speed_mm_s': 'PROVISIONAL (machine_dynamics nominal)',
                           'continuity_gap_ratio': 'ASSUMED', 'lift_margin_mm': 'ASSUMED'}}

    def sha256(self):
        return _sha(self.to_json())


def variable_catalogue():
    return {'active': [{'variable': v, 'name': n, 'meaning': m} for v, n, m in VARIABLES],
            'inactive': list(INACTIVE), 'inactive_note': INACTIVE_NOTE}


# ------------------------------------------------------------------ buildability
@dataclass
class Buildability:
    status: dict                     # strand id -> BUILDABLE | … | BLOCKED_BY_PARENT | …
    edges: list                      # effective (parent, child, kind) between buildable strands
    blocked_by: dict                 # strand id -> missing SUPPORT / ANCHOR parents
    roots: dict                      # strand id -> root causes (not buildable on their own)
    alternative: dict                # strand id -> verdict found without the missing parents
    reevaluated: int
    passes: int
    seconds: float

    def summary(self):
        roots = Counter(r for rs in self.roots.values() for r in rs)
        return {'status': dict(sorted(Counter(self.status.values()).items())),
                'effective_edges': dict(sorted(Counter(k for _, _, k in self.edges).items())),
                'reevaluated': self.reevaluated, 'passes': self.passes,
                'root_causes': len(roots), 'seconds': round(self.seconds, 3)}


def _topological(nodes, edges):
    """Kahn's order, ties by id (deterministic)."""
    indeg, children = Counter(), defaultdict(list)
    for p, c, _, _ in edges:
        if p != c:
            indeg[c] += 1
            children[p].append(c)
    ready = [n for n in nodes if indeg[n] == 0]
    heapq.heapify(ready)
    out = []
    while ready:
        n = heapq.heappop(ready)
        out.append(n)
        for c in children[n]:
            indeg[c] -= 1
            if indeg[c] == 0:
                heapq.heappush(ready, c)
    if len(out) != len(nodes):
        raise ScheduleError('GRAPH_CYCLE', nodes=len(nodes) - len(out))
    return out


def cycle_members(nodes, edges):
    """Nodes of the strongly connected components with more than one node (Tarjan,
    iterative)."""
    children = defaultdict(list)
    for p, c, *_ in edges:
        if p != c:
            children[p].append(c)
    index, low, on, stack, out, counter = {}, {}, set(), [], set(), [0]
    for root in nodes:
        if root in index:
            continue
        work = [(root, 0)]
        while work:
            v, i = work.pop()
            if i == 0:
                index[v] = low[v] = counter[0]
                counter[0] += 1
                stack.append(v)
                on.add(v)
            kids = children[v]
            if i < len(kids):
                work.append((v, i + 1))
                w = kids[i]
                if w not in index:
                    work.append((w, 0))
                elif w in on:
                    low[v] = min(low[v], index[w])
                continue
            for w in kids:
                if w in on and index[w] > index[v]:
                    low[v] = min(low[v], low[w])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                if len(comp) > 1:
                    out.update(comp)
    return out


class _View:
    """The support index with some strands taken out (their segments count as the queried
    strand's own, which every kernel query skips).

    ``shadows=False``: the same index for the overlap ratios, without the downward search for
    shadowing material under loose samples (``_shadow_below`` stops at once). The ratios, hence
    the verdict, are those of the full search; only the SHADOW record is left out. Over a
    removed part of the model that search would walk every cell layer down to the plate."""

    def __init__(self, material, gone):
        self.material, self.gone = material, gone

    def of(self, own, shadows=True):
        view = copy.copy(self.material)
        view.owner = np.where(self.gone[self.material.owner], own, self.material.owner)
        if not shadows:
            view.near = self.material.near           # the index keeps its own lowest layer
            view.lowest = math.inf
        return view


def _support(model, strand, own, view, params, refine=True):
    step = params.sample_mm
    ratio, each, contact, shadow, _ = sg.coverage(strand, own, view, params, step)
    held = sg.anchors(strand, own, view, params)
    flags = (bool(held[0]), bool(held[1]))
    verdict = sg.classify(strand, ratio, each, params, step, flags)
    if refine and verdict['verdict'] == sg.UNRESOLVED:
        step = params.sample_mm / 4.0
        ratio, each, contact, shadow, _ = sg.coverage(strand, own, view, params, step)
        verdict = sg.classify(strand, ratio, each, params, step, flags)
        verdict['refined'] = True
    return verdict, contact, shadow, held, (ratio, step)


def buildability(model, exclude=(), *, material=None, refine=True):
    """Transitive buildability of every strand of ``model`` (its graph must exist).
    ``exclude``: strands that will not be deposited whatever their support (not executable)."""
    started = time.perf_counter()
    graph = model.graph
    if graph is None:
        raise ScheduleError('NO_GRAPH')
    ids = list(graph.nodes)
    index = {s: k for k, s in enumerate(ids)}
    params = model.params
    if material is None:
        material = sg._Material([model.strands[s] for s in ids])
    cyclic = cycle_members(ids, graph.edges) if not graph.acyclic else set()
    order = _topological(ids, [e for e in graph.edges
                               if e[0] not in cyclic and e[1] not in cyclic])
    by_child = defaultdict(lambda: defaultdict(list))
    for p, c, kind, _ in graph.edges:
        by_child[c][kind].append(p)
    exclude = set(exclude)
    hard = {}
    for s in ids:
        verdict = graph.verdicts[s]
        if s in exclude:
            hard[s] = EXCLUDED
        elif s in cyclic:
            hard[s] = NOT_BUILDABLE_CYCLE
        elif verdict == sg.REJECTED:
            hard[s] = NOT_BUILDABLE_REJECTED
        elif verdict != sg.ACCEPTED:
            hard[s] = NOT_BUILDABLE_UNRESOLVED
    gone = np.zeros(len(ids), dtype=bool)
    for s in hard:
        gone[index[s]] = True
    status, found, blocked_by, roots = dict(hard), {}, {}, {}
    counter = Counter()

    def evaluate(s, view, missing):
        k = index[s]
        verdict, _, _, _, _ = _support(model, model.strands[s], k, view.of(k, shadows=False),
                                       params, refine)
        counter['reevaluated'] += 1
        if verdict['verdict'] != sg.ACCEPTED:
            return None
        # accepted: once more with the shadow search, for the SHADOW parents of the record
        verdict, contact, shadow, held, _ = _support(model, model.strands[s], k, view.of(k),
                                                     params, refine)
        return {'without': missing, 'verdict': {
            key: verdict[key] for key in ('class', 'min_ratio', 'supported_share',
                                          'preferred_share', 'bridges_mm', 'cantilevers_mm',
                                          'admissible_starts')},
            'support': sorted(ids[p] for p in contact),
            'anchor': sorted({ids[p] for p in held[0] + held[1]} - {ids[p] for p in contact}),
            'shadow': sorted(ids[p] for p in shadow if p not in contact)}

    def block(s, missing):
        status[s] = BLOCKED_BY_PARENT
        found.pop(s, None)
        gone[index[s]] = True
        blocked_by[s] = missing
        roots[s] = frozenset().union(*(roots.get(p, {p}) for p in missing))

    passes = 0
    while True:
        passes += 1
        view = _View(material, gone)
        for s in order:                   # parents first: their status is final here
            if s in hard or status.get(s) == BLOCKED_BY_PARENT:
                continue
            parents = by_child[s][sg.SUPPORT] + by_child[s][sg.ANCHOR]
            missing = sorted(p for p in parents if gone[index[p]])
            if not missing:
                status[s] = BUILDABLE
                found.pop(s, None)
                continue
            alt = evaluate(s, view, missing)
            if alt is None:
                block(s, missing)
            else:
                status[s] = BUILDABLE_ALTERNATIVE
                found[s] = alt
        # verification: every alternative against everything that is gone now (material that
        # is not a parent cannot hold a strand, but is checked as well); repeat if one fails
        view = _View(material, gone)
        failed = [s for s in order if status[s] == BUILDABLE_ALTERNATIVE
                  and evaluate(s, view, found[s]['without']) is None]
        for s in failed:
            block(s, found[s]['without'])
        if not failed or passes >= 8:
            break
    reevaluated = counter['reevaluated']
    for s, v in list(status.items()):
        if v != BLOCKED_BY_PARENT:
            blocked_by.pop(s, None)
            roots.pop(s, None)
    edges = []
    for p, c, kind, _ in graph.edges:
        if status[p] in BUILT and status[c] in BUILT and c not in found:
            edges.append((p, c, kind))
    for c, alt in found.items():
        for kind, key in ((sg.SUPPORT, 'support'), (sg.ANCHOR, 'anchor'),
                          (sg.SHADOW, 'shadow')):
            edges += [(p, c, kind) for p in alt[key] if status[p] in BUILT]
        kept = {p for p, cc, _ in edges if cc == c}
        edges += [(p, c, sg.SHADOW) for p in by_child[c][sg.SHADOW]
                  if status[p] in BUILT and p not in kept]
    return Buildability(status, sorted(set(edges)), blocked_by,
                        {s: sorted(r) for s, r in roots.items()}, found, reevaluated, passes,
                        time.perf_counter() - started)


# ------------------------------------------------------------------ orientations
def qualified(candidate) -> bool:
    """A candidate that may be selected: NOMINAL, kernel-validated deposition, feasible."""
    return (candidate.get('kind') == so.NOMINAL and candidate.get('status') == so.FEASIBLE
            and candidate.get('deposition') == so.KERNEL_VALIDATED)


def _candidate_rows(strand, orientations):
    """Candidate records of a strand: its own, else those of its island, else its section."""
    if strand.candidates:
        return [c.to_json() for c in strand.candidates], 'STRAND'
    for key, level in ((strand.strand_id, 'STRAND'), (strand.island_id, 'ISLAND'),
                       (strand.section_id, 'SECTION')):
        if key is not None and key in orientations:
            return list(orientations[key]), level
    return [], None


# ------------------------------------------------------------------ static cache
class StaticCache:
    """Geometry, graph, orientations and dependency structure of one model: computed once,
    shared by reference by every candidate (inherited)."""

    def __init__(self, model, orientations, pose_evaluator, dynamics, params=None, *,
                 material=None, bead_policy=None, layer_policy=None, settings=None):
        started = time.perf_counter()
        if model.graph is None:
            raise ScheduleError('NO_GRAPH')
        self.model, self.graph = model, model.graph
        self.params = ScheduleParams() if params is None else params
        self.pose = pose_evaluator
        self.dynamics = dynamics
        self.bead_policy = bs.BeadPolicy() if bead_policy is None else bead_policy
        self.layer_policy = al.LayerPolicy(step_mm=model.params.layer_height_mm) \
            if layer_policy is None else layer_policy
        self.settings = model.settings if settings is None else settings
        self.reach = bs.Reach.of(pose_evaluator.machine, self.bead_policy.margin_mm)
        self.counters = defaultdict(Counter)        # cache -> hits / misses
        self.ids = list(self.graph.nodes)
        self.index = {s: k for k, s in enumerate(self.ids)}
        self.strands = [model.strands[s] for s in self.ids]
        n = len(self.ids)
        self.material = sg._Material(self.strands) if material is None else material
        # -- geometry (plate frame)
        self.top = np.array([float(s.points[:, 2].max()) for s in self.strands])
        self.low = np.array([s.points[:, :2].min(axis=0) for s in self.strands]).reshape(n, 2)
        self.high = np.array([s.points[:, :2].max(axis=0) for s in self.strands]).reshape(n, 2)
        self.length = np.array([s.length_mm for s in self.strands])
        self.closed = np.array([s.closed for s in self.strands], dtype=bool)
        speed = self.params.deposition_speed_mm_s or dynamics.xy_nominal_mm_s[0]
        accel = min(dynamics.x_accel_mm_s2, dynamics.y_accel_mm_s2)
        self.deposition_speed = float(speed)
        self.deposit_s = np.array([_dyn.trapezoid_time_s(l, speed, accel) for l in self.length])
        steps = {lid: k for k, (_, lid, _) in enumerate(model.steps)}
        self.layer_rank = np.array([steps.get(s.layer_id, -1) for s in self.strands])
        self.kind_rank = np.array([0 if s.kind == sg.PERIMETER else 1 for s in self.strands])
        units = {}
        self.unit = np.array([units.setdefault((s.layer_id, s.island_id)
                                               if s.island_id is not None else s.strand_id,
                                               len(units)) for s in self.strands])
        self.unit_keys = [None] * len(units)
        for key, u in units.items():
            self.unit_keys[u] = key
        sections = {}
        self.section = np.array([sections.setdefault(s.section_id or s.strand_id, len(sections))
                                 for s in self.strands])
        # -- orientations: qualified (selectable) and the rest (research)
        self.orientation_rows, self.orientation_level = [], []
        self.qualified, self.reason = [], [None] * n
        self.research = Counter()
        for k, s in enumerate(self.strands):
            rows, level = _candidate_rows(s, orientations)
            self.counters['orientation']['hits' if rows else 'misses'] += 1
            self.orientation_rows.append(rows)
            self.orientation_level.append(level)
            good = [c for c in rows if qualified(c)]
            self.qualified.append(good)
            for c in rows:
                if c.get('kind') != so.NOMINAL:
                    self.research[(c.get('kind'), c.get('status'), c.get('deposition'))] += 1
            if not rows:
                self.reason[k] = NO_ORIENTATION
            elif not good:
                self.reason[k] = NO_QUALIFIED
            thick = s.thickness
            if self.reason[k] is None and (
                    float(thick.min()) < self.params.thickness_min_mm - 1e-9
                    or float(thick.max()) > self.params.thickness_max_mm + 1e-9):
                self.reason[k] = THICKNESS
            if self.reason[k] is None and not s.planar and len(so.stations(
                    s.normals, pose_evaluator.policy.station_tolerance_deg)) > 1:
                self.reason[k] = BLOCKED_TRANSITION
        self.orientation_ids = sorted({c['orientation_id'] for q in self.qualified for c in q})
        self.orientation_index = {o: k for k, o in enumerate(self.orientation_ids)}
        self._frames = {}
        # -- buildability: transitive, then without the strands that cannot be executed
        self.build = buildability(model, material=self.material)
        excluded = {self.ids[k] for k, r in enumerate(self.reason) if r is not None}
        self.executable = buildability(model, excluded, material=self.material) \
            if excluded else self.build
        self.schedulable = np.array([self.executable.status[s] in BUILT for s in self.ids])
        # -- effective dependencies between schedulable strands
        edges = [(self.index[p], self.index[c], kind) for p, c, kind in self.executable.edges]
        self.edge_parent = np.array([e[0] for e in edges], dtype=np.int64)
        self.edge_child = np.array([e[1] for e in edges], dtype=np.int64)
        self.edge_kind = np.array([e[2] for e in edges], dtype=object)
        self.parents = defaultdict(list)
        self.children = defaultdict(list)
        for e, (p, c, kind) in enumerate(edges):
            self.parents[c].append((p, kind, e))
            self.children[p].append((c, kind, e))
        self._endpoint = {}
        self._heights = {}
        self._points = np.concatenate([s.points for s in self.strands]) if n else np.zeros((0, 3))
        self._starts = np.cumsum([0] + [len(s.points) for s in self.strands[:-1]]) if n else \
            np.zeros(0, dtype=np.int64)
        self._support_flags = {}
        self._held = {}
        self.regions = None
        self.seconds = time.perf_counter() - started

    # -- orientation frames and machine states
    def frame(self, orientation):
        oid = orientation['orientation_id']
        if oid in self._frames:
            self.counters['frame']['hits'] += 1
            return self._frames[oid]
        self.counters['frame']['misses'] += 1
        offsets, centre, basis, _, _ = self.pose.space._frame(orientation['tilt_deg'],
                                                              orientation['azimuth_deg'])
        d = np.asarray(orientation['tool_axis'], dtype=float)
        self._frames[oid] = (np.asarray(offsets, dtype=float), np.asarray(centre, dtype=float),
                             np.asarray(basis, dtype=float), d)
        return self._frames[oid]

    def heights(self, orientation):
        """Per strand: its highest point along the tool axis of ``orientation`` – how far it
        stands above the nozzle's plane (plate Z when the axis is vertical: ``top``)."""
        oid = orientation['orientation_id']
        if oid in self._heights:
            self.counters['height']['hits'] += 1
            return self._heights[oid]
        self.counters['height']['misses'] += 1
        d = np.asarray(orientation['tool_axis'], dtype=float)
        if d[0] == 0.0 and d[1] == 0.0 and d[2] == 1.0:
            out = self.top
        else:
            out = np.maximum.reduceat(self._points @ d, self._starts) if len(self._points) \
                else np.zeros(0)
        self._heights[oid] = out
        return out

    def vertical(self, orientation):
        d = orientation['tool_axis']
        return d[0] == 0.0 and d[1] == 0.0 and d[2] == 1.0

    def state(self, point, orientation):
        """(X, Y, Z1, Z2, Z3) with the tip at ``point`` (plate frame) in ``orientation``: the
        targets and actuator law of ``PoseEvaluator.inherited`` / ``apply_local_target``."""
        offsets, centre, basis, d = self.frame(orientation)
        world = centre + (np.asarray(point, dtype=float)
                          + self.pose.policy.tip_clearance_mm * d) @ basis.T
        motors = offsets + (world[2] - self.pose.tip_z)
        return np.array([world[0], world[1], *motors])

    def endpoints(self, k, start, reverse, choice):
        """(entry point, exit point, entry state, exit state) of strand ``k`` from vertex
        ``start`` (loops), reversed or not, in its qualified orientation number ``choice``."""
        key = (k, int(start), bool(reverse), int(choice))
        hit = self._endpoint.get(key)
        if hit is not None:
            self.counters['endpoint']['hits'] += 1
            return hit
        self.counters['endpoint']['misses'] += 1
        s = self.strands[k]
        if s.closed:
            a = b = s.points[int(start) % (len(s.points) - 1)]
        else:
            a, b = (s.points[-1], s.points[0]) if reverse else (s.points[0], s.points[-1])
        o = self.qualified[k][int(choice)]
        out = (a, b, self.state(a, o), self.state(b, o))
        self._endpoint[key] = out
        return out

    # -- support details that mutations need (computed on demand, cached)
    def support_flags(self, k):
        """Per vertex of a loop: may it start there (its sample is supported)."""
        if k in self._support_flags:
            self.counters['support']['hits'] += 1
            return self._support_flags[k]
        self.counters['support']['misses'] += 1
        s = self.strands[k]
        verdict = s.support or {}
        n = len(s.points) - 1 if s.closed else len(s.points)
        if verdict.get('class') in (sg.PREFERRED, sg.MINIMUM, sg.ON_BED) and \
                self.ids[k] not in self.executable.alternative:
            flags = np.ones(n, dtype=bool)
        else:
            gone = np.array([self.executable.status[i] not in BUILT for i in self.ids])
            _, _, _, _, (ratio, step) = _support(self.model, s, k,
                                                 _View(self.material, gone).of(k, False),
                                                 self.model.params)
            _, _, _, _, _, which = sg._samples(s, step)
            ok = ratio >= self.model.params.min_overlap - 1e-12
            flags = np.zeros(n, dtype=bool)
            idx = np.arange(len(which))
            first = {int(w): int(i) for w, i in zip(which[::-1], idx[::-1])}
            last = {int(w): int(i) for w, i in zip(which, idx)}
            for v in range(n):          # both samples next to the vertex (either direction)
                after, before = first.get(v), last.get((v - 1) % n)
                flags[v] = after is not None and before is not None and \
                    bool(ok[after]) and bool(ok[before])
        self._support_flags[k] = flags
        return flags

    def held(self, k):
        """(loops holding the first end, loops holding the last end) of an open strand."""
        if k in self._held:
            self.counters['support']['hits'] += 1
            return self._held[k]
        self.counters['support']['misses'] += 1
        gone = np.array([self.executable.status[i] not in BUILT for i in self.ids])
        out = sg.anchors(self.strands[k], k, _View(self.material, gone).of(k), self.model.params)
        self._held[k] = (set(out[0]), set(out[1]))
        return self._held[k]

    def starts(self, k):
        """Admissible starts of an open strand: 0 (its first point), 1 (its last point)."""
        s = self.strands[k]
        alt = self.executable.alternative.get(self.ids[k])
        names = (alt['verdict'] if alt else s.support).get('admissible_starts', [])
        return [e for e, name in ((0, 'FIRST'), (1, 'LAST'))
                if any(n == name or n == name + '_ANCHORED' for n in names)]

    def releasable(self, k, released=frozenset()):
        """ANCHOR parents of strand ``k`` whose edge may be released (V08): every end it holds
        is supported from below, or held by another loop that stays."""
        s = self.strands[k]
        if s.closed:
            return []
        anchors = [p for p, kind, _ in self.parents.get(k, ()) if kind == sg.ANCHOR
                   and (p, k) not in released]
        if not anchors:
            return []
        alt = self.executable.alternative.get(self.ids[k])
        names = (alt['verdict'] if alt else s.support).get('admissible_starts', [])
        loose = [any(n == name + '_ANCHORED' for n in names) or
                 not any(n == name for n in names) for name in ('FIRST', 'LAST')]
        held = self.held(k)
        out = []
        for p in anchors:
            ok = True
            for end in (0, 1):
                if p in held[end] and loose[end]:
                    others = {q for q in held[end] if q != p and (q, k) not in released
                              and self.schedulable[q]}
                    ok &= bool(others)
            if ok:
                out.append(p)
        return out

    def summary(self):
        reasons = Counter(r for r in self.reason if r is not None)
        return {'strands': len(self.ids), 'schedulable': int(self.schedulable.sum()),
                'not_executable': dict(sorted(reasons.items())),
                'buildability': self.build.summary(),
                'executable': self.executable.summary(),
                'orientations_selectable': len(self.orientation_ids),
                'orientation_levels': dict(Counter(self.orientation_level)),
                'research_candidates': {' / '.join(map(str, k)): v
                                        for k, v in sorted(self.research.items(), key=str)},
                'reach': self.reach.to_json(), 'deposition_speed_mm_s': self.deposition_speed,
                'seconds': round(self.seconds, 3)}


# ------------------------------------------------------------------ units and regions
class UnitPlan:
    """The islands (units) of the schedulable strands as ``bead_scheduling`` units whose
    dependencies are the strand graph's, and the scheduling regions (island chains)."""

    def __init__(self, cache: StaticCache):
        model = cache.model
        steps = []
        labels = {rid: k for k, rid in enumerate(sorted(model.regions))}
        for rid, lid, sid in model.steps:
            g = model.geometry.get(sid) or {'status': model.sections[sid].status, 'tried': []}
            steps.append((labels[rid], model.trial_layers[lid], g))
        raw = bs.units_of(steps)
        self.lists = None
        keys = {}
        position = 0
        for (rid, lid, sid) in model.steps:
            section = model.sections[sid]
            if section.status != lt.OK:
                position += 1
                continue
            for i, iid in enumerate(section.island_ids):
                keys[(lid, iid)] = position
                position += 1
        wanted = sorted({cache.unit[k] for k in np.flatnonzero(cache.schedulable)})
        self.units, self.of_unit, self.strands = [], {}, []
        for u in wanted:
            key = cache.unit_keys[u]
            if not isinstance(key, tuple) or key not in keys:
                raise ScheduleError('SPATIAL_STRANDS_NEED_STRAND_LEVEL_ORDER', unit=str(key))
            src = raw[keys[key]]
            unit = replace(src, id=len(self.units), parents={}, children=[])
            self.of_unit[u] = unit.id
            self.units.append(unit)
        order = {s: k for k, s in enumerate(cache.model.order)}
        members = defaultdict(list)
        for k in np.flatnonzero(cache.schedulable):
            members[self.of_unit[cache.unit[k]]].append(int(k))
        self.strands = [sorted(members[u.id], key=lambda k: order[cache.ids[k]])
                        for u in self.units]
        self.unit_of_strand = {k: u for u, ks in enumerate(self.strands) for k in ks}
        for p, c, kind in zip(cache.edge_parent, cache.edge_child, cache.edge_kind):
            up, uc = self.unit_of_strand[int(p)], self.unit_of_strand[int(c)]
            if up != uc:
                bs._link(self.units[uc], self.units[up],
                         bs.SHADOW if kind == sg.SHADOW else bs.SUPPORT)
        self._check_acyclic()
        self._regions(cache)

    def _check_acyclic(self):
        edges = [(p, u.id, 'U', 0) for u in self.units for p in u.parents]
        _topological([u.id for u in self.units], edges)

    def _regions(self, cache):
        """Island chains: a unit continues the region of its only SUPPORT unit-parent if it is
        that parent's only SUPPORT unit-child (``region_slicing`` SPLIT where islands split or
        merge)."""
        sup_parents = {u.id: [p for p, (k, _) in u.parents.items() if k == bs.SUPPORT]
                       for u in self.units}
        sup_children = defaultdict(list)
        for c, ps in sup_parents.items():
            for p in ps:
                sup_children[p].append(c)
        region = {}
        for u in sorted(self.units, key=lambda u: (u.layer.index, u.top, u.id)):
            ps = sup_parents[u.id]
            if len(ps) == 1 and len(sup_children[ps[0]]) == 1 and ps[0] in region:
                region[u.id] = region[ps[0]]
            else:
                region[u.id] = u.id
        groups = defaultdict(list)
        for u, r in region.items():
            groups[r].append(u)
        back = {mine: u for u, mine in self.of_unit.items()}
        defs = {}
        for r, us in groups.items():
            islands = sorted(cache.unit_keys[back[u]][1] for u in us)
            defs[r] = sg.region_id(cache.model.mesh_sha256,
                                   {'kind': 'ISLAND_CHAIN_V1', 'islands': islands})
        names = sorted(set(defs.values()))
        self.region_ids = names
        self.region = np.array([names.index(defs[region[u.id]]) for u in self.units])
        # region order: topological over region edges, ties by the lowest top, then id
        redges = {(int(self.region[p]), int(self.region[u.id]))
                  for u in self.units for p in u.parents if self.region[p] != self.region[u.id]}
        low = defaultdict(lambda: math.inf)
        for u in self.units:
            low[int(self.region[u.id])] = min(low[int(self.region[u.id])], u.top)
        indeg, kids = Counter(), defaultdict(list)
        for a, b in redges:
            indeg[b] += 1
            kids[a].append(b)
        ready = [(low[r], names[r], r) for r in range(len(names)) if indeg[r] == 0]
        heapq.heapify(ready)
        rank = {}
        while ready:
            _, _, r = heapq.heappop(ready)
            rank[r] = len(rank)
            for b in kids[r]:
                indeg[b] -= 1
                if indeg[b] == 0:
                    heapq.heappush(ready, (low[b], names[b], b))
        if len(rank) != len(names):
            raise ScheduleError('REGION_CYCLE', regions=len(names) - len(rank))
        self.region_rank = np.array([rank[r] for r in range(len(names))])
        on_bed = set()
        for u in self.units:
            if not sup_parents[u.id] and u.layer.lower == al.BED:
                on_bed.add(int(self.region[u.id]))
        self.rules = [LAYER_RULE if r in on_bed else REGION_RULE for r in range(len(names))]
        self.strand_region = np.full(len(cache.ids), -1)
        for u, ks in enumerate(self.strands):
            self.strand_region[ks] = self.region[u]

    def expand(self, unit_order):
        return [k for u in unit_order for k in self.strands[u]]

    def summary(self):
        return {'units': len(self.units), 'regions': len(self.region_ids),
                'rules': dict(Counter(self.rules)),
                'unit_edges': sum(len(u.parents) for u in self.units)}


# ------------------------------------------------------------------ executions
@dataclass(frozen=True)
class Execution:
    mode: str
    order: tuple                     # strand indices of the static cache
    start: tuple                     # (strand index, start vertex) pairs that differ from 0
    reverse: tuple                   # strand indices traversed backwards
    choice: tuple                    # (strand index, qualified orientation number) ≠ 0
    released: frozenset              # released ANCHOR edges (parent, child) – V08
    policy: tuple                    # (('ahead_mm', x), ('rules', …)) – part of the record

    def starts(self):
        return dict(self.start)

    def choices(self):
        return dict(self.choice)

    def steps(self, cache):
        st, rv, ch = self.starts(), set(self.reverse), self.choices()
        return [(cache.ids[k], st.get(k, 0), k in rv,
                 cache.qualified[k][ch.get(k, 0)]['orientation_id']) for k in self.order]

    def execution_id(self, cache):
        return sg.execution_id(f'{VERSION}/{self.mode}', self.steps(cache))

    def steps_id(self, cache):
        """The physical execution without its policy: two candidates with the same steps are
        duplicates whatever their mode."""
        return sg.stable_id('stp', {'steps': [list(s) for s in self.steps(cache)]})

    def policy_json(self):
        return {k: v for k, v in self.policy}


def policy_constraints(cache, plan, mode, policy):
    """[(group per strand, rank per strand)]: in every group the ranks may not decrease along
    an execution (strands of group −1 are free)."""
    n = len(cache.ids)
    if mode == CONVENTIONAL:
        return [(np.zeros(n, dtype=np.int64), cache.layer_rank),
                (cache.unit.astype(np.int64), cache.kind_rank)]
    if mode == CROSS_LAYER or plan is None:
        return []
    if mode == REGIONAL:
        return [(plan.strand_region.astype(np.int64), cache.layer_rank)]
    rules = dict(policy).get('rules') or ()
    group = np.where(plan.strand_region >= 0, plan.strand_region + 1, -1)
    for r, rule in enumerate(rules):
        if rule == LAYER_RULE:
            group[plan.strand_region == r] = 0
    return [(group.astype(np.int64), cache.layer_rank)]


def check_policy(order, constraints):
    """Number of places where a policy rank decreases inside its group."""
    order = np.asarray(order, dtype=np.int64)
    bad = 0
    for group, rank in constraints:
        g, r = group[order], rank[order]
        keep = g >= 0
        g, r = g[keep], r[keep]
        sort = np.argsort(g, kind='stable')
        g, r = g[sort], r[sort]
        same = g[1:] == g[:-1]
        bad += int(np.count_nonzero(same & (r[1:] < r[:-1])))
    return bad


# ------------------------------------------------------------------ mode drivers
def _drive(plan, cache, ahead, key, allow=None, fallback=None):
    """A forward schedule of units with ``bead_scheduling.Scheduler`` (dry, no stack): among the
    ready units that ``Scheduler.advance`` and ``allow`` admit, the one with the smallest
    ``key``; otherwise the ready unit with the smallest ``fallback`` (default: the lowest, as
    ``Scheduler.pick``), counted FORCED."""
    s = bs.Scheduler(plan.units, cache.settings, cache.layer_policy, cache.bead_policy,
                     cache.reach, ahead, None, plan.lists)
    s.tolerance = 1e-4
    last = None
    if fallback is None:
        def fallback(g):
            return (s.top[g], g)
    while not s.done.all():
        if not s.ready:
            raise ScheduleError('NO_READY_UNIT')
        options = []
        for g in sorted(s.ready):
            if allow is not None and not allow(g, s):
                continue
            adv, ok = s.advance(g)
            if ok:
                options.append((key(g, last), g, adv))
        if options:
            _, g, adv = min(options)
            op = None
        else:
            g = min(s.ready, key=fallback)
            adv, _ = s.advance(g)
            s.forced += 1
            op = bs.FORCED
        s.commit(g, op=op, ahead=adv)
        last = g
    return s


def schedule_mode(cache, plan, mode):
    """The generation-0 execution of a mode and its record."""
    started = time.perf_counter()
    bp = cache.bead_policy
    record = {'mode': mode}
    if mode == CONVENTIONAL:
        order = [cache.index[s] for s in cache.model.order
                 if cache.schedulable[cache.index[s]]]
        policy = (('ahead_mm', None), ('edges', 'DAG+LAYER_FRONT+PERIMETER_FIRST'))
        compat = sg.conventional_execution(cache.model)
        record['strand_01_execution_id'] = compat['execution_id']
        record['equals_strand_01_conventional'] = \
            [cache.ids[k] for k in order] == compat['strands']
    else:
        if plan.lists is None:
            plan.lists = bs.neighbours(plan.units, cache.reach)
        if mode == CROSS_LAYER:
            dry, _ = bs.dry_runs(plan.units, cache.settings, cache.layer_policy, bp, cache.reach)
            ahead = dry[0]['ahead_mm']
            s = bs.Scheduler(plan.units, cache.settings, cache.layer_policy, bp, cache.reach,
                             ahead, None, plan.lists)
            s.run()
            record['dry_runs'] = [{k: r[k] for k in ('ahead_mm', 'estimated_between_s',
                                                     'forced')} for r in dry]
            policy = (('ahead_mm', ahead), ('edges', 'DAG+AHEAD'))
        else:
            ahead = cache.params.regional_ahead_mm
            if ahead is None:
                ahead = max(bp.ahead_mm)
            region, rank = plan.region, plan.region_rank
            rules = tuple(plan.rules) if mode == HYBRID else \
                tuple(REGION_RULE for _ in plan.rules)
            # the step-order rank of a unit: the layer front of the LAYER rule (CONVENTIONAL's)
            front_rank = np.array([int(cache.layer_rank[ks[0]]) for ks in plan.strands])
            layered = np.array([rules[int(region[g])] == LAYER_RULE
                                for g in range(len(plan.units))], dtype=bool)

            def key(g, last):
                r = int(region[g])
                same = 0 if last is not None and int(region[last]) == r else 1
                if layered[g]:
                    return (0, int(front_rank[g]), g)
                return (1, same, int(rank[r]), plan.units[g].top, g)

            def allow(g, s):
                """LAYER-rule units only at the front: no LAYER-rule unit of an earlier step
                is still pending."""
                if not layered[g]:
                    return True
                pending = layered & ~s.done
                return not (pending & (front_rank < front_rank[g])).any()

            def fallback(g):
                return (int(front_rank[g]), g)
            if mode == HYBRID:
                s = _drive(plan, cache, ahead, key, allow, fallback)
            else:
                s = _drive(plan, cache, ahead, key)
            policy = (('ahead_mm', ahead), ('edges', 'DAG+LAYER_FRONT(region)' if
                                            mode == REGIONAL else 'DAG+RULE_PER_REGION'),
                      ('rules', rules))
        result = s.result()
        record['unit_labels'] = result['labels']
        record['forced'] = result['forced']
        record['unit_estimated_between_s'] = result['estimated_between_s']
        order = plan.expand([e['unit'] for e in s.order if plan.units[e['unit']].ok])
    execution = Execution(mode, tuple(int(k) for k in order), (), (), (), frozenset(), policy)
    record['seconds'] = time.perf_counter() - started
    return execution, record


# ------------------------------------------------------------------ evaluation
@dataclass
class Evaluation:
    leg_s: np.ndarray
    leg_xy: np.ndarray
    leg_act: np.ndarray
    leg_lift: np.ndarray
    change: np.ndarray
    interrupt: np.ndarray
    reach: np.ndarray                # 0 ok, 1 nozzle, 2 head (per position)
    ahead_bad: int
    order_bad: int
    policy_bad: int
    missing: int
    window: tuple
    reused: int
    seconds: float
    totals: dict = field(default_factory=dict)

    @property
    def executable(self):
        return not (self.ahead_bad or self.order_bad or self.policy_bad or self.missing
                    or int(np.count_nonzero(self.reach)))

    def reasons(self):
        out = {}
        for name, value in ((ORDER, self.order_bad), (POLICY, self.policy_bad),
                            (AHEAD, self.ahead_bad), ('MISSING', self.missing),
                            (NOZZLE, int(np.count_nonzero(self.reach == 1))),
                            (HEAD, int(np.count_nonzero(self.reach == 2)))):
            if value:
                out[name] = value
        return out


class ExecutionEvaluator:
    """Objectives and readiness of executions; a child's evaluation reuses its parent's
    per-position results outside the changed window."""

    def __init__(self, cache: StaticCache, plan: Optional[UnitPlan] = None):
        self.cache, self.plan = cache, plan
        self._constraints = {}
        self.gap = cache.params.continuity_gap_ratio * cache.model.params.width_mm

    def constraints(self, execution):
        key = (execution.mode, execution.policy)
        if key not in self._constraints:
            self._constraints[key] = policy_constraints(self.cache, self.plan, execution.mode,
                                                        execution.policy)
        return self._constraints[key]

    def signature(self, execution):
        """Per position: (strand, start, reverse, choice) – what decides its legs."""
        st, rv, ch = execution.starts(), set(execution.reverse), execution.choices()
        order = np.asarray(execution.order, dtype=np.int64)
        return np.stack([order, np.array([st.get(k, 0) for k in execution.order]),
                         np.array([k in rv for k in execution.order], dtype=np.int64),
                         np.array([ch.get(k, 0) for k in execution.order])], axis=1)

    def _leg(self, prev, cur, sig_prev, sig_cur, done_mask, highest):
        c = self.cache
        _, exit_p, _, exit_q = c.endpoints(int(prev), *sig_prev[1:])
        entry_p, _, entry_q, _ = c.endpoints(int(cur), *sig_cur[1:])
        o = c.qualified[int(cur)][int(sig_cur[3])]
        if c.vertical(o):
            height = c.top
            zmax = max(float(exit_p[2]), float(entry_p[2]))
        else:           # heights along the tool axis of the strand that follows
            height = c.heights(o)
            d = np.asarray(o['tool_axis'], dtype=float)
            zmax = max(float(exit_p @ d), float(entry_p @ d))
            highest = math.inf
        lift = 0.0
        tall = done_mask & (height > zmax + 1e-6) if highest > zmax + 1e-6 else None
        if tall is not None and tall.any():
            idx = np.flatnonzero(tall)
            hx, hy = c.reach.head_mm
            lo = c.low[idx] - (hx, hy)
            hi = c.high[idx] + (hx, hy)
            seg = np.linspace(exit_p[:2], entry_p[:2],
                              max(2, int(math.ceil(math.dist(exit_p[:2], entry_p[:2]))) + 1))
            inside = ((seg[None, :, 0] >= lo[:, None, 0]) & (seg[None, :, 0] <= hi[:, None, 0])
                      & (seg[None, :, 1] >= lo[:, None, 1])
                      & (seg[None, :, 1] <= hi[:, None, 1])).any(axis=1)
            if inside.any():
                lift = float(height[idx[inside]].max()) - zmax + c.params.lift_margin_mm
        q0, q1 = exit_q, entry_q
        if lift > 0.0:
            up = np.array([0.0, 0.0, lift, lift, lift])
            moves = ((q0, q0 + up), (q0 + up, q1 + up), (q1 + up, q1))
        else:
            moves = ((q0, q1),)
        seconds = sum(_dyn.joint_linear_time_s(a, b, c.dynamics)['time_s'] for a, b in moves)
        act = float(sum(np.abs(b[2:] - a[2:]).sum() for a, b in moves))
        xy = math.hypot(*(q1[:2] - q0[:2]))
        change = c.qualified[int(prev)][int(sig_prev[3])]['orientation_id'] != \
            c.qualified[int(cur)][int(sig_cur[3])]['orientation_id']
        return seconds, xy, act, lift, change, (xy > self.gap or lift > 0.0 or change)

    def _reach(self, k, done_mask, ahead, choice=0):
        """0, or 1 (NOZZLE) / 2 (HEAD): deposited material that stands above strand ``k`` –
        along its tool axis – closer than the ``bead_scheduling.Reach`` bounds (plate-XY
        boxes)."""
        c = self.cache
        bound_head = c.reach.head_free_mm if ahead is None else min(ahead, c.reach.head_free_mm)
        height = c.heights(c.qualified[k][int(choice)])
        tall = done_mask & (height > height[k] + 1e-6)
        if not tall.any():
            return 0
        idx = np.flatnonzero(tall)
        dx = np.maximum(0.0, np.maximum(c.low[idx, 0] - c.high[k, 0], c.low[k, 0] - c.high[idx, 0]))
        dy = np.maximum(0.0, np.maximum(c.low[idx, 1] - c.high[k, 1], c.low[k, 1] - c.high[idx, 1]))
        above = height[idx] - height[k]
        if (np.maximum(dx, dy) < c.reach.nozzle_mm).any():
            return 1
        head = (dx < c.reach.head_mm[0]) & (dy < c.reach.head_mm[1])
        if (head & (above > bound_head + 1e-9)).any():
            return 2
        return 0

    def evaluate(self, execution, parent=None, parent_execution=None):
        """Objectives and checks; with ``parent`` (its ``Evaluation``) only the changed window
        is evaluated again."""
        started = time.perf_counter()
        c = self.cache
        order = np.asarray(execution.order, dtype=np.int64)
        m = len(order)
        sig = self.signature(execution)
        pos = np.full(len(c.ids), -1, dtype=np.int64)
        pos[order] = np.arange(m)
        ahead = execution.policy_json().get('ahead_mm')
        # -- window
        if parent is not None and len(parent.leg_s) == m:
            psig = self.signature(parent_execution)
            diff = np.flatnonzero((psig != sig).any(axis=1))
            if not len(diff):
                a, b = m, -1
            else:
                a, b = int(diff[0]), int(diff[-1])
            ev = Evaluation(parent.leg_s.copy(), parent.leg_xy.copy(), parent.leg_act.copy(),
                            parent.leg_lift.copy(), parent.change.copy(),
                            parent.interrupt.copy(), parent.reach.copy(), 0, 0, 0, 0, (a, b),
                            0, 0.0)
            legs = range(max(1, a), min(m, b + 2)) if b >= a else range(0)
            checks = range(a, b + 1) if b >= a else range(0)
            ev.reused = m - len(checks)
            c.counters['position']['hits'] += m - len(checks)
            c.counters['position']['misses'] += len(checks)
        else:
            ev = Evaluation(np.zeros(m), np.zeros(m), np.zeros(m), np.zeros(m),
                            np.zeros(m, dtype=bool), np.zeros(m, dtype=bool),
                            np.zeros(m, dtype=np.int8), 0, 0, 0, 0, (0, m - 1), 0, 0.0)
            legs, checks = range(1, m), range(m)
            c.counters['position']['misses'] += m
        legs, checks = set(legs), set(checks)
        todo = sorted(legs | checks)
        prefix_top = np.maximum.accumulate(c.top[order]) if m else np.zeros(0)
        done = np.zeros(len(c.ids), dtype=bool)
        if todo:
            done[order[:todo[0]]] = True
        for t, k in enumerate(todo):
            s = int(order[k])
            if k in checks:
                plain = c.vertical(c.qualified[s][int(sig[k, 3])])
                ev.reach[k] = 0 if k == 0 or (plain and prefix_top[k - 1] <= c.top[s] + 1e-6) \
                    else self._reach(s, done, ahead, int(sig[k, 3]))
            if k in legs:
                (ev.leg_s[k], ev.leg_xy[k], ev.leg_act[k], ev.leg_lift[k], ev.change[k],
                 ev.interrupt[k]) = self._leg(order[k - 1], s, sig[k - 1], sig[k], done,
                                              float(prefix_top[k - 1]))
            done[s] = True
            if t + 1 < len(todo) and todo[t + 1] > k + 1:
                done[order[k + 1:todo[t + 1]]] = True
        # -- order, policy and ahead (whole execution, vectorised)
        released = execution.released
        if len(c.edge_parent):
            keep = np.array([(int(p), int(ch)) not in released for p, ch in
                             zip(c.edge_parent, c.edge_child)]) if released else \
                np.ones(len(c.edge_parent), dtype=bool)
            pp, pc = pos[c.edge_parent[keep]], pos[c.edge_child[keep]]
            ev.order_bad = int(np.count_nonzero((pp < 0) | (pc < 0) | (pp >= pc)))
        ev.missing = int(np.count_nonzero(c.schedulable)) - m
        ev.policy_bad = check_policy(order, self.constraints(execution))
        if ahead is not None and m:
            tops = c.top[order]
            lowest = np.minimum.accumulate(tops[::-1])[::-1]
            far = tops - lowest
            ev.ahead_bad = int(np.count_nonzero(
                far > min(ahead, c.reach.beam_free_mm) + 1e-9))
        ev.totals = self.totals(execution, ev)
        ev.seconds = time.perf_counter() - started
        return ev

    def totals(self, execution, ev):
        c = self.cache
        order = np.asarray(execution.order, dtype=np.int64)
        ch = execution.choices()
        used = Counter(c.qualified[k][ch.get(k, 0)]['orientation_id'] for k in execution.order)
        azimuths = sorted({round(float(c.qualified[k][ch.get(k, 0)]['azimuth_deg']), 9)
                           for k in execution.order})
        tilts = sorted({round(float(c.qualified[k][ch.get(k, 0)]['tilt_deg']), 9)
                        for k in execution.order})
        deposit = float(c.deposit_s[order].sum())
        return {'time_s': deposit + float(ev.leg_s.sum()), 'deposition_s': deposit,
                'move_s': float(ev.leg_s.sum()), 'actuator_mm': float(ev.leg_act.sum()),
                'orientation_changes': int(ev.change.sum()), 'travel_mm': float(ev.leg_xy.sum()),
                'interruptions': int(ev.interrupt.sum()), 'lifts': int((ev.leg_lift > 0).sum()),
                'lift_mm': float(ev.leg_lift.sum()), 'strands': len(order),
                'extruded_mm': float(c.length[order].sum()),
                'orientation_ids': dict(sorted(used.items())), 'azimuths_deg': azimuths,
                'tilts_deg': tilts}


def objectives(totals):
    return (totals['time_s'], totals['actuator_mm'], totals['orientation_changes'],
            totals['travel_mm'], totals['interruptions'])


def dominates(a, b, eps=1e-9):
    return all(x <= y + eps for x, y in zip(a, b)) and any(x < y - eps for x, y in zip(a, b))


def front(candidates):
    """The non-dominated candidates, ranked lexicographically by the objectives."""
    good = [c for c in candidates if c.status == EXECUTABLE]
    out = [c for c in good if not any(dominates(o.objectives, c.objectives)
                                      for o in good if o is not c)]
    return sorted(out, key=lambda c: (c.objectives, c.generation_id))


def validate(cache, plan, execution):
    """Independent check of an execution: M17 ``admissible`` on the effective DAG (released
    anchors removed) ∪ the policy written out as pairs, every schedulable strand once."""
    order = list(execution.order)
    nodes = sorted(set(order))
    index = {k: i for i, k in enumerate(nodes)}
    pairs = set()
    for p, ch in zip(cache.edge_parent, cache.edge_child):
        if (int(p), int(ch)) not in execution.released:
            pairs.add((index.get(int(p), -1), index.get(int(ch), -1)))
    missing = sorted(set(np.flatnonzero(cache.schedulable).tolist()) - set(order))
    bad_nodes = any(-1 in pr for pr in pairs)
    pairs = {pr for pr in pairs if -1 not in pr}
    for group, rank in policy_constraints(cache, plan, execution.mode, execution.policy):
        by = defaultdict(lambda: defaultdict(list))
        for k in order:
            if group[k] >= 0:
                by[int(group[k])][int(rank[k])].append(index[k])
        for ranks in by.values():
            keys = sorted(ranks)
            for lo, hi in zip(keys, keys[1:]):
                pairs.update((a, b) for a in ranks[lo] for b in ranks[hi])
    ok = _route.admissible(frozenset(pairs), [index[k] for k in order])
    return {'admissible': bool(ok) and not bad_nodes, 'pairs': len(pairs),
            'missing': len(missing), 'duplicates': len(order) - len(nodes)}


# ------------------------------------------------------------------ mutations
class Mutator:
    """The operators of V01–V10 on an execution; each returns (execution, record) or None."""

    def __init__(self, cache: StaticCache, plan: Optional[UnitPlan], evaluator):
        self.cache, self.plan, self.evaluator = cache, plan, evaluator
        self.attempts = defaultdict(Counter)

    def _window(self, execution, k, pos, constraints, released):
        """Positions strand ``k`` may move to (the DAG and the policy)."""
        c = self.cache
        lo, hi = 0, len(execution.order) - 1
        for p, kind, _ in c.parents.get(k, ()):
            if (p, k) not in released and pos[p] >= 0:
                lo = max(lo, int(pos[p]) + 1)
        for ch, kind, _ in c.children.get(k, ()):
            if (k, ch) not in released and pos[ch] >= 0:
                hi = min(hi, int(pos[ch]) - 1)
        order = np.asarray(execution.order, dtype=np.int64)
        for group, rank in constraints:
            if group[k] < 0:
                continue
            same = group[order] == group[k]
            before = np.flatnonzero(same & (rank[order] < rank[k]))
            after = np.flatnonzero(same & (rank[order] > rank[k]))
            if len(before):
                lo = max(lo, int(before.max()) + 1)
            if len(after):
                hi = min(hi, int(after.min()) - 1)
        here = int(pos[k])
        # the moved strand leaves its place: positions after it shift by one
        return lo, hi, here

    @staticmethod
    def _move(order, i, j):
        order = list(order)
        k = order.pop(i)
        order.insert(j, k)
        return tuple(order)

    def _valid(self, execution):
        ev = self.evaluator
        order = np.asarray(execution.order, dtype=np.int64)
        pos = np.full(len(self.cache.ids), -1, dtype=np.int64)
        pos[order] = np.arange(len(order))
        c = self.cache
        keep = np.array([(int(p), int(ch)) not in execution.released for p, ch in
                         zip(c.edge_parent, c.edge_child)], dtype=bool) \
            if execution.released else np.ones(len(c.edge_parent), dtype=bool)
        pp, pc = pos[c.edge_parent[keep]], pos[c.edge_child[keep]]
        return not np.count_nonzero(pp >= pc) and \
            not check_policy(order, ev.constraints(execution))

    def v01(self, ex, rng, released=None):
        c = self.cache
        released = ex.released if released is None else released
        order = ex.order
        pos = np.full(len(c.ids), -1, dtype=np.int64)
        pos[list(order)] = np.arange(len(order))
        cons = self.evaluator.constraints(ex)
        for _ in range(16):
            i = int(rng.integers(len(order)))
            k = order[i]
            lo, hi, here = self._window(ex, k, pos, cons, released)
            # target index in the list without k: [lo, hi] measured before removal
            lo_t, hi_t = lo, hi
            if hi_t < lo_t or hi_t == lo_t == here:
                continue
            j = int(rng.integers(lo_t, hi_t + 1))
            if j == here:
                continue
            new = self._move(order, i, j if j < i else j)
            out = replace(ex, order=new)
            if self._valid(out):
                return out, {'variable': 'V01', 'operator': 'MOVE_STRAND',
                             'strand': c.ids[k], 'from': i, 'to': j}
        return None

    def v02(self, ex, rng):
        c = self.cache
        rv = set(ex.reverse)
        for _ in range(16):
            k = ex.order[int(rng.integers(len(ex.order)))]
            if c.closed[k]:
                new = rv ^ {k}
            else:
                starts = c.starts(k)
                end = 0 if k in rv else 1              # flipping: the other end starts
                if end not in starts:
                    continue
                new = rv ^ {k}
            return replace(ex, reverse=tuple(sorted(new))), {
                'variable': 'V02', 'operator': 'FLIP_DIRECTION', 'strand': c.ids[k],
                'reversed': k in new}
        return None

    def v03(self, ex, rng):
        c = self.cache
        st = ex.starts()
        loops = [k for k in ex.order if c.closed[k] and len(c.strands[k].points) > 3]
        if not loops:
            return None
        for _ in range(16):
            k = loops[int(rng.integers(len(loops)))]
            flags = c.support_flags(k)
            n = len(flags)
            here = st.get(k, 0)
            ok = np.flatnonzero(flags)
            ok = ok[ok != here]
            if not len(ok):
                continue
            if rng.random() < 0.5:                     # NEAREST to where the nozzle comes from
                i = ex.order.index(k)
                if i == 0:
                    continue
                prev = ex.order[i - 1]
                sig = self.evaluator.signature(ex)[i - 1]
                _, exit_p, _, _ = c.endpoints(prev, *sig[1:])
                pts = c.strands[k].points[:n]
                v = int(ok[np.argmin(np.linalg.norm(pts[ok, :2] - exit_p[:2], axis=1))])
                op = 'NEAREST_SEAM'
            else:
                shift = int(rng.integers(1, max(2, n // 4) + 1)) * (1 if rng.random() < .5
                                                                     else -1)
                v = int(ok[np.argmin((ok - (here + shift)) % n)])
                op = 'SHIFT_SEAM'
            if v == here:
                continue
            st2 = dict(st)
            if v:
                st2[k] = v
            else:
                st2.pop(k, None)
            return replace(ex, start=tuple(sorted(st2.items()))), {
                'variable': 'V03', 'operator': op, 'strand': c.ids[k], 'from': here, 'to': v}
        return None

    def _blocks(self, order, key):
        """Maximal runs of equal ``key`` along the order: [(key, first, last)]."""
        out = []
        for i, k in enumerate(order):
            v = key[k]
            if out and out[-1][0] == v:
                out[-1][2] = i
            else:
                out.append([v, i, i])
        return out

    def _swap_blocks(self, ex, a, b):
        order = list(ex.order)
        (_, a0, a1), (_, b0, b1) = a, b
        new = order[:a0] + order[b0:b1 + 1] + order[a1 + 1:b0] + order[a0:a1 + 1] + \
            order[b1 + 1:]
        return replace(ex, order=tuple(new))

    def _block_mutation(self, ex, rng, key, variable, operator, same=None, adjacent=True):
        c = self.cache
        blocks = self._blocks(ex.order, key)
        pairs = []
        for i in range(len(blocks) - 1):
            js = [i + 1] if adjacent else range(i + 1, min(len(blocks), i + 6))
            for j in js:
                if blocks[i][0] == blocks[j][0]:
                    continue
                if same is not None and same[ex.order[blocks[i][1]]] != \
                        same[ex.order[blocks[j][1]]]:
                    continue
                pairs.append((i, j))
        if not pairs:
            return None
        for _ in range(16):
            i, j = pairs[int(rng.integers(len(pairs)))]
            out = self._swap_blocks(ex, blocks[i], blocks[j])
            if self._valid(out):
                return out, {'variable': variable, 'operator': operator,
                             'first': c.ids[ex.order[blocks[i][1]]],
                             'second': c.ids[ex.order[blocks[j][1]]],
                             'strands': [blocks[i][2] - blocks[i][1] + 1,
                                         blocks[j][2] - blocks[j][1] + 1]}
        return None

    def v04(self, ex, rng):
        c = self.cache
        return self._block_mutation(ex, rng, c.unit, 'V04', 'SWAP_ISLANDS', same=c.section,
                                    adjacent=False)

    def v05(self, ex, rng):
        return self._block_mutation(ex, rng, self.cache.section, 'V05', 'SWAP_SECTIONS')

    def v06(self, ex, rng):
        if self.plan is None:
            return None
        return self._block_mutation(ex, rng, self.plan.strand_region, 'V06', 'SWAP_REGIONS')

    def v07(self, ex, rng):
        c = self.cache
        blocks = self._blocks(ex.order, c.unit)
        units = defaultdict(list)
        for b in blocks:
            units[b[0]].append(b)
        split = [b for b in blocks if len(units[b[0]]) == 1 and b[2] > b[1]]
        merge = [u for u, bs_ in units.items() if len(bs_) > 1]
        for _ in range(16):
            if merge and (not split or rng.random() < 0.5):
                u = merge[int(rng.integers(len(merge)))]
                parts = units[u]
                order = list(ex.order)
                moved = [k for b in parts[1:] for k in order[b[1]:b[2] + 1]]
                taken = set(moved)
                rest = [k for k in order if k not in taken]
                first = moved[0]
                at = rest.index(order[parts[0][2]]) + 1
                new = rest[:at] + moved + rest[at:]
                out = replace(ex, order=tuple(new))
                op = 'MERGE_UNIT_VISIT'
            elif split:
                b = split[int(rng.integers(len(split)))]
                order = list(ex.order)
                cut = int(rng.integers(b[1] + 1, b[2] + 1))
                tail = order[cut:b[2] + 1]
                nxt = next((x for x in blocks if x[1] == b[2] + 1), None)
                if nxt is None:
                    continue
                new = order[:cut] + order[nxt[1]:nxt[2] + 1] + tail + order[nxt[2] + 1:]
                out = replace(ex, order=tuple(new))
                op = 'SPLIT_UNIT_VISIT'
                first = tail[0]
            else:
                return None
            if self._valid(out):
                return out, {'variable': 'V07', 'operator': op, 'strand': c.ids[first]}
        return None

    def v08(self, ex, rng):
        c = self.cache
        candidates = [k for k in ex.order if not c.closed[k]
                      and any(kind == sg.ANCHOR for _, kind, _ in c.parents.get(k, ()))]
        if not candidates:
            return None
        for _ in range(16):
            k = candidates[int(rng.integers(len(candidates)))]
            free = c.releasable(k, ex.released)
            if not free:
                continue
            p = free[int(rng.integers(len(free)))]
            released = ex.released | {(p, k)}
            moved = self.v01(replace(ex, released=released), rng, released)
            if moved is None:
                continue
            out, rec = moved
            return out, {'variable': 'V08', 'operator': 'RELEASE_ANCHOR_AND_MOVE',
                         'parent': c.ids[p], 'strand': c.ids[k], 'move': rec}
        return None

    def _orientation(self, ex, rng, variable):
        c = self.cache
        ch = ex.choices()
        options = []
        for k in ex.order:
            q = c.qualified[k]
            if len(q) < 2:
                continue
            cur = q[ch.get(k, 0)]
            for j, o in enumerate(q):
                differs = (o['tilt_deg'] != cur['tilt_deg']) if variable == 'V09' else \
                    (o['azimuth_deg'] != cur['azimuth_deg'])
                if j != ch.get(k, 0) and differs:
                    options.append((k, j))
        self.attempts[variable]['qualified_alternatives'] = len(options)
        if not options:
            return None
        k, j = options[int(rng.integers(len(options)))]
        ch2 = dict(ch)
        if j:
            ch2[k] = j
        else:
            ch2.pop(k, None)
        return replace(ex, choice=tuple(sorted(ch2.items()))), {
            'variable': variable, 'operator': 'SELECT_QUALIFIED_ORIENTATION',
            'strand': c.ids[k], 'orientation_id': c.qualified[k][j]['orientation_id']}

    def v09(self, ex, rng):
        return self._orientation(ex, rng, 'V09')

    def v10(self, ex, rng):
        return self._orientation(ex, rng, 'V10')

    def mutate(self, ex, rng, count):
        """``count`` mutations, each on the result of the one before."""
        records = []
        current = ex
        if not ex.order:
            return ex, records
        for _ in range(count):
            order = list(ACTIVE)
            rng.shuffle(order)
            for variable in order:
                self.attempts[variable]['tried'] += 1
                out = getattr(self, variable.lower())(current, rng)
                if out is None:
                    self.attempts[variable]['not_applicable'] += 1
                    continue
                current, rec = out
                self.attempts[variable]['applied'] += 1
                records.append(rec)
                break
        return current, records


# ------------------------------------------------------------------ generations
@dataclass
class Candidate:
    generation_id: str
    execution_id: str
    steps_id: str
    generation: int
    mode: str
    parents: tuple
    mutations: tuple
    seed: Optional[str]
    execution: Execution
    evaluation: Evaluation
    status: str
    reasons: dict
    seconds: float
    inherited: dict

    @property
    def objectives(self):
        return objectives(self.evaluation.totals)

    def to_json(self):
        t = self.evaluation.totals
        return {'generation_id': self.generation_id, 'execution_id': self.execution_id,
                'steps_id': self.steps_id, 'generation': self.generation, 'mode': self.mode,
                'parents': list(self.parents), 'mutations': list(self.mutations),
                'seed': self.seed, 'status': self.status, 'reasons': self.reasons,
                'policy': {k: (list(v) if isinstance(v, tuple) else v)
                           for k, v in self.execution.policy},
                'released_anchors': len(self.execution.released),
                'objectives': {'time_s': round(t['time_s'], 6),
                               'actuator_mm': round(t['actuator_mm'], 6),
                               'orientation_changes': t['orientation_changes'],
                               'travel_mm': round(t['travel_mm'], 6),
                               'interruptions': t['interruptions']},
                'totals': {k: (round(v, 6) if isinstance(v, float) else v)
                           for k, v in t.items()},
                'window': list(self.evaluation.window), 'reused_positions':
                    self.evaluation.reused, 'evaluation_s': round(self.evaluation.seconds, 4),
                'seconds': round(self.seconds, 4), 'inherited': self.inherited,
                'variables': {v: 'ACTIVE' for v in ACTIVE} | {v: 'INACTIVE_PRESERVED'
                                                              for v in INACTIVE}}


def generation_id(execution_id, released, cache):
    return sg.stable_id('gen', {'execution_id': execution_id,
                                'released': sorted([cache.ids[p], cache.ids[c]]
                                                   for p, c in released)})


def _rng(seed, parent, generation, child, attempt):
    text = f'{seed}|{parent}|{generation}|{child}|{attempt}'
    value = int(hashlib.sha256(text.encode('utf-8')).hexdigest()[:16], 16)
    return np.random.Generator(np.random.PCG64(value)), text


def optimise(cache, plan, roots, *, say=None):
    """Generation 0 from ``roots`` ({mode: (Execution, record)}), then the bounded generations.
    Returns {'candidates', 'front', 'stats'}."""
    started = time.perf_counter()
    params = cache.params
    evaluator = ExecutionEvaluator(cache, plan)
    mutator = Mutator(cache, plan, evaluator)
    inherited = {'graph_id': cache.graph.graph_id, 'mesh_sha256': cache.model.mesh_sha256,
                 'static_cache': 'shared by reference'}
    seen, candidates, by_id = {}, [], {}
    duplicates = Counter()
    for mode in MODES:
        if mode not in roots:
            continue
        execution, record = roots[mode]
        t0 = time.perf_counter()
        ev = evaluator.evaluate(execution)
        exe = execution.execution_id(cache)
        steps = execution.steps_id(cache)
        cand = Candidate(generation_id(exe, execution.released, cache), exe, steps, 0, mode, (),
                         (), None, execution, ev, EXECUTABLE if ev.executable else REJECTED,
                         ev.reasons(), time.perf_counter() - t0,
                         {**inherited, 'from_parent': None, 'same_steps_as': seen.get(steps),
                          'mode_record': {k: v for k, v in record.items() if k != 'seconds'}})
        seen.setdefault(steps, cand.generation_id)
        candidates.append(cand)
        by_id[cand.generation_id] = cand
    for g in range(1, params.generations + 1):
        current = front(candidates)
        per_mode = defaultdict(list)
        for c in current:
            per_mode[c.mode].append(c)
        for mode in MODES:              # a mode with nothing in the front: its best
            if mode not in per_mode:
                mine = [c for c in candidates if c.mode == mode and c.status == EXECUTABLE]
                if mine:
                    per_mode[mode].append(min(mine, key=lambda c: (c.objectives,
                                                                   c.generation_id)))
        lineup = []
        depth = max((len(v) for v in per_mode.values()), default=0)
        for i in range(depth):
            for mode in MODES:
                if i < len(per_mode.get(mode, ())):
                    lineup.append(per_mode[mode][i])
        if not lineup:
            break
        for child in range(params.children):
            parent = lineup[child % len(lineup)]
            t0 = time.perf_counter()
            made = None
            for attempt in range(params.retries):
                rng, text = _rng(params.seed, parent.generation_id, g, child, attempt)
                count = int(rng.integers(params.min_mutations, params.max_mutations + 1))
                execution, records = mutator.mutate(parent.execution, rng, count)
                if not records:
                    duplicates['no_mutation'] += 1
                    continue
                steps = execution.steps_id(cache)
                if steps in seen:
                    duplicates['steps_seen'] += 1
                    continue
                made = (execution, records, execution.execution_id(cache), steps, text)
                break
            if made is None:
                continue
            execution, records, exe, steps, text = made
            ev = evaluator.evaluate(execution, parent.evaluation, parent.execution)
            gid = generation_id(exe, execution.released, cache)
            cand = Candidate(gid, exe, steps, g, parent.mode, (parent.generation_id,), tuple(records),
                             text, execution, ev, EXECUTABLE if ev.executable else REJECTED,
                             ev.reasons(), time.perf_counter() - t0,
                             {**inherited, 'from_parent': parent.generation_id,
                              'positions_reused': ev.reused,
                              'window': list(ev.window)})
            seen[steps] = gid
            candidates.append(cand)
            by_id[gid] = cand
        if say is not None:
            say(f'generáció {g}: {len(candidates)} jelölt, front {len(front(candidates))}')
    best = front(candidates)
    counters = {name: dict(v) for name, v in cache.counters.items()}
    hits = sum(v.get('hits', 0) for v in counters.values())
    misses = sum(v.get('misses', 0) for v in counters.values())
    stats = {'candidates': len(candidates),
             'executable': sum(c.status == EXECUTABLE for c in candidates),
             'rejected': sum(c.status == REJECTED for c in candidates),
             'duplicates_avoided': dict(duplicates), 'front': len(best),
             'mutation_attempts': {v: dict(mutator.attempts[v]) for v in ACTIVE},
             'cache': counters,
             'cache_hit_rate': round(hits / (hits + misses), 6) if hits + misses else None,
             'seconds': round(time.perf_counter() - started, 3)}
    return {'candidates': candidates, 'front': best, 'stats': stats, 'evaluator': evaluator}
