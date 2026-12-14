"""Opt-in normalization of perimeter offset rings (PERIMETER-ROBUSTNESS-01).

Nothing here runs unless a caller passes a ``PerimeterNormalizer``:
``perimeter_offset.offset_rings(..., normalizer=None)`` and
``slicer.generate_planar_segments(..., perimeter_normalization=None)`` are unchanged, and with a
normalizer every section that MATH-10 (``PERIMETER_OFFSET_MITER_V1``) accepts is returned
unchanged, bit for bit.

The defect
----------
Moving a convex boundary inwards by d shortens an edge of length l to
l - d (tan(a/2) + tan(b/2)) (a, b: turn angles at its ends). When this is close to zero, or when
the neighbouring offset edges trim an edge almost completely, the exact inset polygon has a real,
positive edge of length <= tau (the contour tolerance). The kernel is exact and keeps it; the
output validation (``connect_segments``) welds points closer than tau and reports the edge as
``ZERO_LENGTH_EDGE``. The ring, its nesting and its area are fine; only its resolution is finer
than the contour model. It is neither a rounding fault nor a vanishing feature.

Three different things, kept apart
----------------------------------
* ``OFFSET_EXACT_DUPLICATE_VERTEX_V1`` (recorded; MATH-10 behaviour): distinct exact vertices
  that round to the same float point; no geometry is lost.
* ``OFFSET_RESIDUAL_EDGE_V1`` (the normalization): a weld cluster of ``connect_segments`` (same
  ``_node_clusters``, same tau, diameter <= tau) that is one run of consecutive vertices of one
  ring is reduced to one of its own vertices. Unlike a section cut from a mesh, the order of the
  vertices is known exactly, so nothing is guessed. A vertex is removed only where the boundary
  turns left or goes straight (material on the left): the ring then only moves INTO the material,
  so the clearance d of MATH-10 holds without a tolerance and no coordinate is invented. Every
  removed vertex lies within tau of the kept one.
* ``OFFSET_TOPOLOGY_CHANGE_V1`` (classification only): an island without a centreline
  (VANISHED_ISLAND), a split island, merged or opened holes, and rings below the resolution that
  MATH-10 drops (DROPPED_RING). These are legitimate results of the inset, decided by the
  kernel; they are reported per layer, never changed.

Anything else stays rejected with the MATH-10 error (``OFFSET_AMBIGUOUS_CONTACT_V1``): near
contacts of different rings or of distant parts of one ring (a neck or wall within tau of
closing), clusters wider than tau, crossings, touching boundaries.

Acceptance (``OFFSET_REGION_CERTIFICATE_V1``)
--------------------------------------------
A normalized section must pass, in addition to the unchanged MATH-10 validation: same number of
rings, orientation and nesting as the intended (un-normalized) inset region; deviation <= tau;
every edge at distance >= d from the material boundary (up to the float rounding allowance) and
not crossing it; every ring inside the material; every material boundary outside the inset region
(so holes and voids are kept). Geometry only; physical status NOT_QUALIFIED.
"""

import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from itertools import combinations

import numpy as np

from . import perimeter_offset as po
from .planar_contours import ContourTopologyError, _node_clusters, nesting
from .planar_infill import validate_rings
from .reference_plane_slicing import _inside, _shoelace

VERSION = 'PERIMETER_NORMALIZATION_V1'
RECORD_CONTRACT = 'PERIMETER_NORMALIZATION_RECORD_V1'
POLICY_KIND = 'PERIMETER_NORMALIZATION_POLICY'
INTRODUCED_BY = 'PERIMETER-ROBUSTNESS-01'
PHYSICAL_STATUS = 'NOT_QUALIFIED'

EXACT_DUPLICATE = 'OFFSET_EXACT_DUPLICATE_VERTEX_V1'
RESIDUAL_EDGE = 'OFFSET_RESIDUAL_EDGE_V1'
TOPOLOGY_CHANGE = 'OFFSET_TOPOLOGY_CHANGE_V1'
CERTIFICATE = 'OFFSET_REGION_CERTIFICATE_V1'
AMBIGUOUS_CONTACT = 'OFFSET_AMBIGUOUS_CONTACT_V1'

ELIGIBLE_CODE = 'INVALID_OFFSET_RING:ZERO_LENGTH_EDGE'
ACCEPTED, REJECTED, REPORTED = 'ACCEPTED', 'REJECTED', 'REPORTED'

RULES = (
    {'rule': EXACT_DUPLICATE, 'level': 'offset', 'action': 'MERGE',
     'defect': 'distinct exact vertices of an inset ring that round to the same float point',
     'detection': 'consecutive bitwise equal float vertices after rounding',
     'accept_if': ['always (existing MATH-10 behaviour); recorded'],
     'reject_if': [], 'tolerance': 'exact', 'deviation_bound_mm': '1 ulp of the coordinate',
     'topology': 'unchanged'},
    {'rule': RESIDUAL_EDGE, 'level': 'offset', 'action': 'REMOVE_VERTEX',
     'defect': 'inset edge of length in (0, tau]: a source edge almost consumed by the offset; '
               'connect_segments welds it and reports ZERO_LENGTH_EDGE',
     'detection': 'MATH-10 output validation fails with ZERO_LENGTH_EDGE only; weld clusters of '
                  'the output vertices (_node_clusters, tau)',
     'accept_if': ['cluster diameter <= tau', 'the cluster is one run of consecutive vertices '
                   'of one ring', 'at least 3 vertices remain',
                   'every removed vertex is a left or straight turn (material left), so the '
                   'ring moves only into the material', 'OFFSET_REGION_CERTIFICATE_V1'],
     'reject_if': ['any other validation code', 'cluster wider than tau',
                   'members of two rings or not consecutive', 'no removable vertex',
                   'certificate violation'],
     'tolerance': 'tau (contour tolerance of the model)',
     'deviation_bound_mm': 'cluster diameter (<= tau), inwards',
     'topology': 'ring vertex count decreases; rings, holes and islands unchanged'},
    {'rule': TOPOLOGY_CHANGE, 'level': 'offset', 'action': 'CLASSIFY',
     'defect': 'the inset region has other components or holes than the material',
     'detection': 'source islands and holes matched to the output rings by containment',
     'accept_if': ['reported per layer: VANISHED_ISLAND, SPLIT_ISLAND, MERGED_HOLES, '
                   'OPENED_HOLE, DROPPED_RING'],
     'reject_if': [], 'tolerance': '-', 'deviation_bound_mm': '0 (classification only)',
     'topology': 'decided by the MATH-10 kernel; unchanged'},
    {'rule': CERTIFICATE, 'level': 'offset', 'action': 'VALIDATE',
     'defect': 'a normalized ring that leaves the intended inset region',
     'detection': 'independent of the kernel: ring count, orientation, nesting, deviation, '
                  'edge-to-boundary distance, containment both ways',
     'accept_if': ['no violation'],
     'reject_if': ['RING_COUNT', 'ORIENTATION', 'NESTING', 'NEW_VERTEX', 'DEVIATION',
                   'CLEARANCE', 'OUTSIDE_MATERIAL', 'VOID_COVERED'],
     'tolerance': 'tau (deviation); clearance_allowance_ulps ulp (clearance)',
     'deviation_bound_mm': 'tau', 'topology': 'must equal the un-normalized inset'},
    {'rule': AMBIGUOUS_CONTACT, 'level': 'offset', 'action': 'REJECT_ONLY',
     'defect': 'inset boundaries within tau of each other that are not one short edge (closing '
               'neck, touching rings, wide cluster, crossing)',
     'detection': 'MATH-10 validation codes and weld clusters',
     'accept_if': [], 'reject_if': ['always: whether they meet cannot be decided at tau'],
     'tolerance': 'tau', 'deviation_bound_mm': '-', 'topology': 'unchanged (rejected)'},
)
RULE_IDS = tuple(r['rule'] for r in RULES)


def knowledge_records():
    """The rule catalogue as JSON-ready dictionaries (copies)."""
    return [json.loads(json.dumps(r)) for r in RULES]


@dataclass(frozen=True)
class PerimeterNormalizationPolicy:
    """``residual_edges``: apply OFFSET_RESIDUAL_EDGE_V1 (False: observe only).
    ``clearance_allowance_ulps``: float rounding allowance of the certified clearance, in ulps
    of the largest coordinate."""

    residual_edges: bool = True
    clearance_allowance_ulps: int = 64

    def validate(self):
        if not isinstance(self.residual_edges, bool):
            raise ValueError('residual_edges must be a bool')
        n = self.clearance_allowance_ulps
        if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= 4096:
            raise ValueError('clearance_allowance_ulps must be an integer in 0..4096')
        return self

    def to_json(self):
        return {'version': VERSION, 'offset_version': po.OFFSET_VERSION, **asdict(self)}

    def sha256(self):
        encoded = json.dumps(self.to_json(), sort_keys=True, separators=(',', ':'))
        return hashlib.sha256(encoded.encode('ascii')).hexdigest()


# ------------------------------------------------------------------ geometry
def _key(point):
    """Float point as connect_segments sees it (-0.0 == 0.0)."""
    return float(point[0]) or 0.0, float(point[1]) or 0.0


def _turn(a, v, b):
    """(cross, dot) of the edges a->v and v->b; exact on Fractions."""
    x1, y1, x2, y2 = v[0] - a[0], v[1] - a[1], b[0] - v[0], b[1] - v[1]
    return x1 * y2 - y1 * x2, x1 * x2 + y1 * y2


def _turn_size(a, v, b):
    """Monotone exact measure of the turn angle at v (0 straight ... 2 reversal); unlike an
    area it does not depend on how far away the neighbours are."""
    cross, dot = _turn(a, v, b)
    l1 = (v[0] - a[0]) ** 2 + (v[1] - a[1]) ** 2
    l2 = (b[0] - v[0]) ** 2 + (b[1] - v[1]) ** 2
    sine2 = cross * cross / (l1 * l2)
    return sine2 if dot >= 0 else 2 - sine2


def collapse_run(before, run, after):
    """Reduce the consecutive exact vertices ``run`` to one of them.

    Repeatedly removes the vertex with the smallest turn among those where the boundary turns
    left or goes straight (ties: the lexicographically largest). Returns
    ``(kept, removed, area_loss)`` or None when no vertex can be removed inwards."""
    chain, removed, loss = list(run), [], 0
    while len(chain) > 1:
        candidates = []
        for k, v in enumerate(chain):
            a = chain[k - 1] if k else before
            b = chain[k + 1] if k + 1 < len(chain) else after
            cross, dot = _turn(a, v, b)
            if cross > 0 or (cross == 0 and dot > 0):
                candidates.append((_turn_size(a, v, b), (-v[0], -v[1]), k, cross))
        if not candidates:
            return None
        _, _, k, cross = min(candidates)
        loss += cross / 2
        removed.append(chain.pop(k))
    return chain[0], removed, loss


def _point_segment(p, a, b):
    d = b - a
    t = np.clip(((p - a) * d).sum(-1) / (d * d).sum(-1), 0.0, 1.0)
    return np.linalg.norm(p - (a + t[..., None] * d), axis=-1)


def _side(a, b, p):
    return ((b[..., 0] - a[..., 0]) * (p[..., 1] - a[..., 1])
            - (b[..., 1] - a[..., 1]) * (p[..., 0] - a[..., 0]))


def boundary_clearance(rings, source, reach):
    """Smallest distance between the edges of ``rings`` and the edges of ``source`` (both open
    vertex arrays); 0.0 if any pair crosses, ``inf`` if no pair is within ``reach``."""
    a = np.concatenate(source)
    b = np.concatenate([np.roll(r, -1, axis=0) for r in source])
    low, high = np.minimum(a, b) - reach, np.maximum(a, b) + reach
    best = math.inf
    for ring in rings:
        for p, q in zip(ring, np.roll(ring, -1, axis=0)):
            near = np.flatnonzero(np.all(low <= np.maximum(p, q), axis=1)
                                  & np.all(high >= np.minimum(p, q), axis=1))
            if not len(near):
                continue
            c, d = a[near], b[near]
            if np.any((_side(c, d, p) * _side(c, d, q) < 0)
                      & (_side(p, q, c) * _side(p, q, d) < 0)):
                return 0.0
            best = min(best, float(min(_point_segment(p, c, d).min(), _point_segment(q, c, d).min(),
                                       _point_segment(c, p, q).min(),
                                       _point_segment(d, p, q).min())))
    return best


def _contains(rings, point):
    """Even-odd membership of a point in the region bounded by ``rings``."""
    return sum(bool(_inside(point - r[0], r - r[0])) for r in rings) % 2 == 1


def _areas(rings):
    return [_shoelace(r - r[0]) for r in rings]


def _is_cyclic_subsequence(part, whole):
    position = {_key(p): i for i, p in enumerate(whole)}
    indices = [position.get(_key(p)) for p in part]
    if None in indices:
        return False
    descents = sum(1 for x, y in zip(indices, indices[1:] + indices[:1]) if y <= x)
    return descents <= 1


def certificate(intended, output, source, distance, tolerance, *, deviation,
                allowance_ulps=64):
    """``OFFSET_REGION_CERTIFICATE_V1`` of normalized rings.

    ``intended`` the un-normalized float rings of the inset and ``output`` the normalized ones
    in the same order; ``source`` the material rings; all open vertex arrays. ``deviation`` is
    the largest distance of a removed vertex from the vertex that replaces it."""
    violations = []
    scale = max(float(np.abs(r).max()) for r in source) + distance
    allowance = allowance_ulps * math.ulp(scale)
    out = {'rule': CERTIFICATE, 'distance_mm': distance, 'tolerance_mm': tolerance,
           'clearance_allowance_mm': allowance, 'deviation_mm': deviation}
    if len(intended) != len(output):
        violations.append('RING_COUNT')
    else:
        before, after = _areas(intended), _areas(output)
        if any((x > 0) != (y > 0) for x, y in zip(before, after)):
            violations.append('ORIENTATION')
        if nesting(intended, before) != nesting(output, after):
            violations.append('NESTING')
        if not all(_is_cyclic_subsequence(n, i) for i, n in zip(intended, output)):
            violations.append('NEW_VERTEX')
        out['area_mm2'] = [math.fsum(before), math.fsum(after)]
    if not deviation <= tolerance:
        violations.append('DEVIATION')
    clearance = boundary_clearance(output, source, 2.0 * distance)
    out['clearance_mm'] = None if math.isinf(clearance) else clearance
    if not clearance >= distance - allowance:
        violations.append('CLEARANCE')
    if not all(_contains(source, r[0]) for r in output):
        violations.append('OUTSIDE_MATERIAL')
    if any(_contains(output, r[0]) for r in source):
        violations.append('VOID_COVERED')
    return {**out, 'violations': violations, 'status': REJECTED if violations else ACCEPTED}


def topology_changes(source, areas, depths, output, owners):
    """Differences between the material (``source`` rings) and its inset (``output`` rings,
    ``owners`` = source island of each): islands without centreline, split islands, merged and
    opened holes. Every entry names the source rings."""
    _, parents = nesting(source, areas)
    out_areas = _areas(output)
    out_depths, _ = nesting(output, out_areas)
    parts = Counter(o for o, depth in zip(owners, out_depths) if depth % 2 == 0)
    changes = []
    for k, depth in enumerate(depths):
        if depth % 2 == 0 and parts[k] != 1:
            ring = source[k]
            perimeter = float(np.sum(np.linalg.norm(ring - np.roll(ring, 1, axis=0), axis=1)))
            changes.append({'change': 'SPLIT_ISLAND' if parts[k] else 'VANISHED_ISLAND',
                            'island': k, 'parts': parts[k], 'area_mm2': abs(float(areas[k])),
                            'mean_half_width_mm': abs(float(areas[k])) / perimeter,
                            'bounds_mm': [ring.min(axis=0).tolist(), ring.max(axis=0).tolist()]})
    image = defaultdict(list)
    for k, depth in enumerate(depths):
        if depth % 2 == 0 or not parts[parents[k]]:
            continue                                   # island, or hole of a vanished island
        around = [i for i, ring in enumerate(output)
                  if _inside(source[k][0] - ring[0], ring - ring[0])]
        inner = min(around, key=lambda i: abs(out_areas[i]), default=None)
        if inner is None or out_depths[inner] % 2 == 0 or owners[inner] != parents[k]:
            changes.append({'change': 'OPENED_HOLE', 'island': parents[k], 'hole': k,
                            'area_mm2': abs(float(areas[k]))})
        else:
            image[inner].append(k)
    changes += [{'change': 'MERGED_HOLES', 'island': owners[i], 'holes': holes}
                for i, holes in sorted(image.items()) if len(holes) > 1]
    return changes


# ------------------------------------------------------------------ normalizer
class PerimeterNormalizer:
    """Offset normalization for one slicing call; records every decision.

    Passed as ``normalizer`` to ``perimeter_offset.offset_rings`` or as
    ``perimeter_normalization`` to ``slicer.generate_planar_segments``."""

    def __init__(self, policy=None):
        self.policy = (PerimeterNormalizationPolicy() if policy is None else policy).validate()
        self.events = []
        self.topology = []
        self.counts = Counter()
        self.max_deviation_mm = 0.0
        self.area_loss_mm2 = 0.0
        self.min_clearance_margin_mm = None
        self._level = {'layer': None, 'slice_z_mm': None}
        self._pending = None

    def at(self, layer, slice_z):
        """Name the section of the next ``offset_rings`` call."""
        self._flush()
        self._level = {'layer': layer, 'slice_z_mm': None if slice_z is None else float(slice_z)}
        return self

    def _flush(self):
        """A normalized section that MATH-10 rejected afterwards (never expected) is recorded
        as rejected."""
        if self._pending is not None:
            event, self._pending = self._pending, None
            self.counts['sections'] += 1
            self.counts['sections_rejected'] += 1
            self.events.append({**event, 'status': REJECTED, 'reason': 'MATH10_CHECK'})

    def _reject(self, error, reason, **evidence):
        self.counts['sections'] += 1
        self.counts['sections_rejected'] += 1
        rule = RESIDUAL_EDGE if reason in ('NOT_REMOVABLE', 'CERTIFICATE', 'NOT_VALIDATED',
                                           'DISABLED') else AMBIGUOUS_CONTACT
        codes = sorted({d['code'] for d in error.diagnostics})
        self.events.append({'rule': rule, 'status': REJECTED, 'reason': reason, 'codes': codes,
                            **self._level, **evidence})
        raise po.PerimeterOffsetError(list(error.diagnostics) + [
            {'component': None, 'code': 'PERIMETER_NORMALIZATION_' + reason, 'layer': None,
             'slice_z_mm': None}]) from error

    def resolve(self, exact_rings, error, source, distance, tolerance):
        """Validated normalized float rings (MATH-10 form) of a section whose output validation
        failed with ``error``; raises ``PerimeterOffsetError`` when the rule does not apply."""
        self._flush()
        if not self.policy.residual_edges:
            self._reject(error, 'DISABLED')
        if {d['code'] for d in error.diagnostics} != {ELIGIBLE_CODE}:
            self._reject(error, 'NOT_ELIGIBLE')
        # the exact rings MATH-10 emits, without the vertices it merges by rounding
        rings = []
        for ring in exact_rings:
            if not po._emit([ring], tolerance)[0]:
                continue
            floats = [_key(p) for p in ring]
            rings.append([p for i, p in enumerate(ring) if floats[i] != floats[i - 1]])
        intended = [np.array([(float(x), float(y)) for x, y in ring]) for ring in rings]
        where = defaultdict(list)
        for r, ring in enumerate(rings):
            for i, p in enumerate(ring):
                where[_key(p)].append((r, i))
        points = sorted(where)
        representative, ambiguous = _node_clusters(points, tolerance)
        groups = defaultdict(list)
        for point in points:
            groups[representative[point]].append(point)
        if ambiguous:
            self._reject(error, 'WIDE_CLUSTER', xy=sorted(ambiguous)[:4])
        remove, merges = [set() for _ in rings], []
        for node in sorted(groups):
            members = groups[node]
            positions = [pos for m in members for pos in where[m]]
            if len(positions) < 2:
                continue
            r = positions[0][0]
            count = len(rings[r])
            index = {i for _, i in positions}
            starts = [i for i in index if (i - 1) % count not in index]
            if any(q != r for q, _ in positions) or len(starts) != 1:
                self._reject(error, 'NEAR_CONTACT', xy=list(node), members=len(positions))
            run = [(starts[0] + k) % count for k in range(len(index))]
            diameter = max(math.dist(p, q) for p, q in combinations(members, 2))
            result = (collapse_run(rings[r][run[0] - 1], [rings[r][i] for i in run],
                                   rings[r][(run[-1] + 1) % count])
                      if count - len(run) + 1 >= 3 else None)
            if result is None:
                self._reject(error, 'NOT_REMOVABLE', xy=list(node), members=len(positions))
            kept, removed, loss = result
            remove[r].update(i for i in run if rings[r][i] is not kept)
            merges.append({'ring': r, 'xy': list(_key(kept)), 'members': len(run),
                           'diameter_mm': diameter,
                           'deviation_mm': max(math.dist(_key(p), _key(kept)) for p in removed),
                           'area_loss_mm2': float(loss)})
        normalized = [[p for i, p in enumerate(ring) if i not in remove[r]]
                      for r, ring in enumerate(rings)]
        output, dropped, _ = po._emit(normalized, tolerance)
        try:
            if dropped:
                raise ContourTopologyError([{'component': dropped[0], 'code': 'RING_LOST'}])
            validate_rings(output, tolerance)
        except ContourTopologyError as exc:
            self._reject(error, 'NOT_VALIDATED',
                         validation_codes=sorted({d['code'] for d in exc.diagnostics}))
        deviation = max((m['deviation_mm'] for m in merges), default=0.0)
        check = certificate(intended, [np.array([(float(x), float(y)) for x, y in ring])
                                       for ring in normalized],
                            source, distance, tolerance, deviation=deviation,
                            allowance_ulps=self.policy.clearance_allowance_ulps)
        if check['violations']:
            self._reject(error, 'CERTIFICATE', certificate=check)
        self._pending = {'rule': RESIDUAL_EDGE, **self._level, 'merges': merges,
                         'deviation_mm': deviation,
                         'area_loss_mm2': math.fsum(m['area_loss_mm2'] for m in merges),
                         'codes': [ELIGIBLE_CODE], 'certificate': check}
        return output

    def finish(self, source, areas, depths, exact_rings, dropped, output, owners, info):
        """Called by ``offset_rings`` for every section that is returned."""
        self.counts['sections'] += 1
        if self._pending is not None:
            event, self._pending = self._pending, None
            check = event['certificate']
            self.counts['sections_normalized'] += 1
            self.counts['vertices_removed'] += sum(m['members'] - 1 for m in event['merges'])
            self.max_deviation_mm = max(self.max_deviation_mm, event['deviation_mm'])
            self.area_loss_mm2 += event['area_loss_mm2']
            margin = math.inf if check['clearance_mm'] is None else \
                check['clearance_mm'] - check['distance_mm']
            if self.min_clearance_margin_mm is None or margin < self.min_clearance_margin_mm:
                self.min_clearance_margin_mm = margin
            self.events.append({**event, 'status': ACCEPTED})
            info['normalized_vertices'] = sum(m['members'] - 1 for m in event['merges'])
        kept = [ring for i, ring in enumerate(exact_rings) if i not in set(dropped)]
        self.counts['exact_duplicates'] += sum(po._float_points(ring)[1] for ring in kept)
        changes = topology_changes(source, areas, depths, output, owners)
        for index in dropped:
            points = np.array([(float(x), float(y)) for x, y in exact_rings[index]])
            changes.append({'change': 'DROPPED_RING', 'vertices': len(points),
                            'area_mm2': abs(float(_shoelace(points - points[0]))),
                            'bounds_mm': [points.min(axis=0).tolist(),
                                          points.max(axis=0).tolist()]})
        if changes:
            self.counts.update(c['change'] for c in changes)
            self.topology.append({**self._level, 'changes': changes})

    def to_json(self):
        self._flush()
        margin = self.min_clearance_margin_mm
        return {'contract': RECORD_CONTRACT, 'version': VERSION, 'policy': self.policy.to_json(),
                'policy_sha256': self.policy.sha256(), 'rules': list(RULE_IDS),
                'counts': dict(sorted(self.counts.items())),
                'max_deviation_mm': self.max_deviation_mm, 'area_loss_mm2': self.area_loss_mm2,
                'min_clearance_margin_mm': None if margin is None or math.isinf(margin) else margin,
                'events': list(self.events), 'topology_changes': list(self.topology),
                'physical_status': PHYSICAL_STATUS}


# ------------------------------------------------------------------ knowledge
def observations(record, *, model=None, model_file_sha256=None, original_geometry_sha256=None,
                 prepared_geometry_sha256=None, mode=None):
    """``GeometryKnowledgeStore.add_observation`` keyword sets (without task / source) of one
    ``PerimeterNormalizer.to_json`` record: every accepted and rejected event with its
    certificate, and the topology changes of every layer."""
    base = {'model': model, 'model_file_sha256': model_file_sha256,
            'original_geometry_sha256': original_geometry_sha256,
            'prepared_geometry_sha256': prepared_geometry_sha256,
            'policy_sha256': record['policy_sha256'], 'mode': mode}
    out = []
    for event in record['events']:
        level = {'layer': event['layer'], 'slice_z_mm': event['slice_z_mm']}
        out.append({**base, **level, 'rule_id': event['rule'], 'outcome': event['status'],
                    'deviation_mm': event.get('deviation_mm'),
                    'evidence': {'kind': 'offset_event', **{
                        k: v for k, v in event.items()
                        if k not in ('rule', 'status', 'layer', 'slice_z_mm', 'deviation_mm',
                                     'certificate')}}})
        if 'certificate' in event:
            check = event['certificate']
            out.append({**base, **level, 'rule_id': CERTIFICATE, 'outcome': check['status'],
                        'deviation_mm': check['deviation_mm'],
                        'evidence': {'kind': 'offset_certificate', **{
                            k: v for k, v in check.items() if k not in ('rule', 'status')}}})
    for entry in record['topology_changes']:
        for change in entry['changes']:
            out.append({**base, 'layer': entry['layer'], 'slice_z_mm': entry['slice_z_mm'],
                        'rule_id': TOPOLOGY_CHANGE, 'outcome': REPORTED,
                        'evidence': {'kind': 'offset_topology', **change}})
    if record['counts'].get('exact_duplicates'):
        out.append({**base, 'rule_id': EXACT_DUPLICATE, 'outcome': ACCEPTED,
                    'evidence': {'kind': 'count',
                                 'vertices': record['counts']['exact_duplicates']}})
    return out
