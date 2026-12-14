"""STRAND-01: deterministic identities, strand records and the strand dependency graph (opt-in).

Layers describe geometry, not the order of deposition. This module gives every REGION, LAYER,
SECTION, ISLAND, STRAND and EXECUTION a deterministic identity, builds strand records with the
existing generators, finds what every strand stands on, and keeps the result as a dependency
graph. ORIENTATION and POSE identities and candidates come from ``strand_orientation``.
No existing module is changed; nothing here has a live caller.

Identities (``ID_SCHEME``): prefix + the first 24 hex digits of SHA-256 over a canonical JSON
document. Floats enter as ``float.hex`` (bit exact), arrays as the SHA-256 of their float64
bytes. No identity contains a list position, a layer number or an execution order:

  region     mesh + the region's definition (whole model, or a region_slicing record);
  layer      mesh + region + its two boundary planes (height, slope; plate frame);
  section    layer + where it was cut (share, level) + its rings (canonical);
  island     section + its rings (an outer ring and its holes, canonical);
  strand     kind, open/closed, the canonical centreline (bead tops), thickness, normals, width
             and cross-section model – a closed loop is the same strand from any seam and in
             either direction, an open one from either end; the seam and the direction belong
             to the execution;
  execution  the ordered (strand, start vertex, direction, orientation) list and the policy.
The source positions (rls ``layer_id`` ``seq-…-L0007``, layer index, bead index) are kept as
attributes only.

Strands come from ``layer_toolpath`` (section → half-width inset → hole-aware infill; seams by
MATH-07), for any family of planes: the S0/S1/S2 reference sequences (``layers_from_sequence``,
one plane per layer, tilted planes included), ``adaptive_layers`` families or the regions of
``region_slicing`` (every region with its own planes, hence independently tilted islands).
Spatial strands (normal varying along the strand) come from M19 bead records
(``strands_from_m19``) or any polyline with segment normals.

Support (``DepositionParams``, all PROVISIONAL, from the owner's STRAND-01 table; width and layer
height of the active slicing profile): along every strand, at samples ``sample_mm`` apart, the
bottom of the bead (top − thickness along its normal) and its width across the strand are taken.
A bead of another strand whose top surface passes within ``contact_tolerance`` of that bottom
covers the part of the width that lies over it (the exact intersection of the across-line with the
bead's footprint, a capsule of half its width around its centreline, in its own top plane); the
plate covers what lies on it. Overlap ratio = covered width / width. A sample is supported if the
ratio ≥ ``min_overlap`` (50 %), preferred if ≥ ``preferred_overlap`` (75 %). Unsupported runs:
between two supported places a bridge (≤ ``bridge_mm``, 5 mm), at a free end a cantilever
(≤ ``cantilever_mm``, 0.5 mm); a strand may not start on an unsupported place, so an open strand
whose both ends are unsupported, or a loop that is nowhere supported, is rejected. A run whose
length is within one sample of a limit is UNRESOLVED (the sampling decides nothing there); such
strands are sampled again four times finer once. The rounded cross-section (M06
ROUNDED_RECTANGULAR_V1) gives the volume; the overlap counts the full width.

Graph: SUPPORT edges from every strand that touches the bottom of another (with the covered
area), SHADOW edges from the nearest material along the normal under every sample whose width is
not fully covered (deposited later it could not be reached; equal gaps go to the lower segment
number), ANCHOR edges from the loop an open end is held by. Built from all strands at once,
never in generation order. The conventional order (layer by layer, the beads of a layer as
generated) is checked against it with M17 ``global_route.admissible``. The search uses an XY/Z
index of the bead segments (``_Material``): contact only looks at tops within the tolerance of
the bottom point, the nearest material below is searched cell layer by cell layer downwards
until nothing nearer can follow; both give what a search over every segment gives
(test_strand_integration ``test_support_index_misses_nothing``).

Nothing here is a machine command; physical status NOT_QUALIFIED.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
import time
from typing import Optional

import numpy as np

from core.learning import global_route as _route
from . import adaptive_layers as al
from . import extrusion_math as em
from . import layer_toolpath as lt
from . import strand_orientation as so

VERSION = 'STRAND_GRAPH_V1'
ID_SCHEME = 'FIVEAXIS_STRAND_IDS_V1'
SUPPORT_RULE = 'OVERLAP_RATIO_CAPSULE_V1'
PERIMETER, INFILL, SPATIAL = lt.PERIMETER, lt.INFILL, 'SPATIAL'
SUPPORT, SHADOW, ANCHOR = 'SUPPORT', 'SHADOW', 'ANCHOR'
ACCEPTED, REJECTED, UNRESOLVED = 'ACCEPTED', 'REJECTED', 'UNRESOLVED'
ON_BED, PREFERRED, MINIMUM, BRIDGED = 'ON_BED', 'SUPPORTED_PREFERRED', 'SUPPORTED_MIN', 'BRIDGED'
PROHIBITED = 'PROHIBITED'
PHYSICAL_STATUS = 'NOT_QUALIFIED'
_CHUNK = 64
_PAIRS = 250_000                 # samples × candidate segments per numpy block
_GRID_MM = 2.0                   # support index: XY cell
_ZGRID_MM = 1.0                  # support index: Z cell (tops, with the slope of the bead)


class StrandError(ValueError):
    def __init__(self, code, **detail):
        self.code = code
        self.detail = {'code': code, **detail}
        super().__init__(f'Strand: {code}' + (f' {detail}' if detail else ''))


# ------------------------------------------------------------------ identities
def _sha(data) -> str:
    text = json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False)
    return hashlib.sha256(text.encode('ascii')).hexdigest()


def stable_id(prefix, payload) -> str:
    return f'{prefix}-' + _sha({'scheme': ID_SCHEME, 'kind': prefix, **payload})[:24]


def array_sha256(values) -> str:
    a = np.ascontiguousarray(np.asarray(values, dtype='<f8'))
    h = hashlib.sha256(repr(a.shape).encode('ascii'))
    h.update(a.tobytes())
    return h.hexdigest()


def plane_key(plane) -> list:
    return [float(plane.height).hex(), float(plane.gx).hex(), float(plane.gy).hex()]


def _drop_closing(points):
    p = np.asarray(points, dtype=float)
    if len(p) > 1 and np.array_equal(p[0], p[-1]):
        p = p[:-1]
    return p


def loop_order(points):
    """Canonical order of a closed ring (no closing point): (vertex order, segment order).

    Start at the lexicographically smallest vertex; go the way whose next vertex is the smaller.
    Segment i of the canonical ring joins its vertices i and i + 1; in the source ring segment j
    joins vertices j and j + 1."""
    p = np.asarray(points, dtype=float)
    n = len(p)
    start = int(np.lexsort(p.T[::-1])[0])
    forward = (start + np.arange(n)) % n
    backward = (start - np.arange(n)) % n
    if n > 2 and tuple(p[backward[1]]) < tuple(p[forward[1]]):
        return backward, (backward - 1) % n
    return forward, forward


def canonical_loop(points):
    p = _drop_closing(points)
    return p[loop_order(p)[0]]


def ring_digest(ring) -> str:
    return array_sha256(canonical_loop(np.asarray(ring, dtype=float)))


def region_id(mesh_sha256, definition) -> str:
    return stable_id('reg', {'mesh': mesh_sha256, 'definition': definition})


def layer_id(mesh_sha256, region, lower, upper) -> str:
    return stable_id('lay', {'mesh': mesh_sha256, 'region': region, 'lower': plane_key(lower),
                             'upper': plane_key(upper)})


def section_id(layer, share, level, rings) -> str:
    return stable_id('sec', {'layer': layer, 'share': float(share).hex(),
                             'level': float(level).hex(),
                             'rings': sorted(ring_digest(r) for r in rings)})


def island_id(section, rings) -> str:
    return stable_id('isl', {'section': section,
                             'rings': sorted(ring_digest(r) for r in rings)})


def strand_id(kind, closed, points, thickness, normals, width, cross_section) -> str:
    """``points``: the vertices (a closed strand without its closing point); ``normals``: one per
    segment (a closed strand has as many segments as vertices) or one for all."""
    points = np.asarray(points, dtype=float)
    thickness = np.broadcast_to(np.asarray(thickness, dtype=float), (len(points),))
    normals = np.asarray(normals, dtype=float).reshape(-1, 3)
    planar = bool(np.abs(normals - normals[0]).max() <= 0.0)
    if closed:
        vertices, segments = loop_order(points)
        p, t = points[vertices], thickness[vertices]
        n = normals[:1] if planar else normals[segments]
    elif tuple(points[-1]) < tuple(points[0]):
        p, t, n = points[::-1], thickness[::-1], normals[:1] if planar else normals[::-1]
    else:
        p, t, n = points, thickness, normals[:1] if planar else normals
    return stable_id('str', {'strand_kind': kind, 'closed': bool(closed),
                             'centreline': array_sha256(p), 'thickness': array_sha256(t),
                             'normals': array_sha256(n), 'width': float(width).hex(),
                             'cross_section': cross_section, 'points': 'BEAD_TOP_PLATE_FRAME'})


def execution_id(policy, steps) -> str:
    return stable_id('exe', {'policy': policy, 'steps': [list(s) for s in steps]})


# ------------------------------------------------------------------ deposition parameters
@dataclass(frozen=True)
class DepositionParams:
    nozzle_mm: float = 0.4
    width_mm: float = 0.4
    layer_height_mm: float = 0.2
    cross_section: str = em.ROUNDED_RECTANGULAR_V1
    preferred_overlap: float = 0.75
    min_overlap: float = 0.50
    cantilever_mm: float = 0.5
    bridge_mm: float = 5.0
    unsupported_initiation: str = PROHIBITED
    contact_tolerance_ratio: float = 0.25          # × layer height (bead_scheduling: 0.25·step)
    anchor_on_loops: bool = True                   # an open end against a loop of its surface
    sample_mm: float = 0.1
    source: tuple = (('width_mm', 'default'), ('layer_height_mm', 'default'))

    def __post_init__(self):
        for name in ('nozzle_mm', 'width_mm', 'layer_height_mm', 'cantilever_mm', 'bridge_mm',
                     'sample_mm'):
            v = getattr(self, name)
            if not math.isfinite(v) or v <= 0:
                raise StrandError('INVALID_PARAMETER', field=name, value=v)
        if not 0.0 < self.min_overlap <= self.preferred_overlap <= 1.0:
            raise StrandError('INVALID_PARAMETER', field='overlap')
        if self.unsupported_initiation != PROHIBITED:
            raise StrandError('INVALID_PARAMETER', field='unsupported_initiation')
        em.bead_area_mm2(self.cross_section, self.width_mm, self.layer_height_mm)

    @property
    def contact_tolerance_mm(self):
        return self.contact_tolerance_ratio * self.layer_height_mm

    def to_json(self):
        d = asdict(self)
        d['source'] = dict(self.source)
        d.update(version=VERSION, support_rule=SUPPORT_RULE,
                 contact_tolerance_mm=self.contact_tolerance_mm,
                 status='PROVISIONAL: owner values (STRAND-01); support limits require '
                        'physical calibration')
        return d

    def sha256(self):
        return _sha(self.to_json())

    @classmethod
    def from_slicing_profile(cls, root=None, slicing_id=None, **overrides):
        """Width and layer height of the active (or the given) slicing profile; the program
        defaults if the profile stores none."""
        from core.machine import profile_store as ps
        store = ps.ProfileStore(root)
        active = store.read_active() if slicing_id is None else None
        rid = slicing_id or (active or {}).get('slicing_id') or ps.DEFAULT_ID
        record = store.get(ps.SLICING, rid)
        values = record.values or {}
        out = {}
        source = []
        for key in ('width_mm', 'layer_height_mm'):
            stored = values.get('extrusion_width_mm' if key == 'width_mm' else key)
            if stored is not None:
                out[key] = float(stored)
                source.append((key, f'slicing profile {rid} r{record.revision}'))
            else:
                source.append((key, f'program default (slicing profile {rid} stores none)'))
        return cls(**{**out, **overrides, 'source': tuple(source)})


# ------------------------------------------------------------------ records
@dataclass(frozen=True)
class RegionRecord:
    region_id: str
    label: object
    definition: dict

    def to_json(self):
        return asdict(self)


@dataclass(frozen=True)
class LayerRecord:
    layer_id: str
    region_id: str
    lower: dict
    upper: dict
    nominal_mm: float
    normal: tuple
    tilt_deg: float
    azimuth_deg: float
    reference_height_mm: float           # upper plane above the plate origin
    source: dict

    def to_json(self):
        return asdict(self)


@dataclass(frozen=True)
class SectionRecord:
    section_id: str
    layer_id: str
    region_id: str
    status: str
    share: Optional[float]
    level_mm: Optional[float]
    island_ids: tuple
    rings: int
    tried: tuple = ()

    def to_json(self):
        return asdict(self)


@dataclass(frozen=True)
class IslandRecord:
    island_id: str
    section_id: str
    layer_id: str
    region_id: str
    area_mm2: float
    holes: int
    lost: bool
    rings: int

    def to_json(self):
        return asdict(self)


@dataclass(eq=False)
class StrandRecord:
    strand_id: str
    kind: str
    closed: bool
    points: np.ndarray                   # (n, 3) bead tops, plate frame, in generation order
    thickness: np.ndarray                # (n,) along the normal
    normals: np.ndarray                  # (n - 1, 3) per segment
    width_mm: float
    cross_section: str
    layer_id: Optional[str]
    section_id: Optional[str]
    island_id: Optional[str]
    region_id: Optional[str]
    source: dict
    volume_mm3: float = 0.0
    support: dict = field(default_factory=dict)
    candidates: list = field(default_factory=list)

    @property
    def length_mm(self):
        return float(np.linalg.norm(np.diff(self.points, axis=0), axis=1).sum())

    @property
    def planar(self):
        n = self.normals
        return bool(len(n) == 0 or np.abs(n - n[0]).max() <= 1e-12)

    def to_json(self, geometry=False):
        out = {'strand_id': self.strand_id, 'kind': self.kind, 'closed': self.closed,
               'vertices': int(len(self.points)), 'length_mm': round(self.length_mm, 6),
               'width_mm': self.width_mm, 'cross_section': self.cross_section,
               'thickness_mm': [round(float(self.thickness.min()), 9),
                                round(float(self.thickness.max()), 9)],
               'planar': self.planar, 'layer_id': self.layer_id, 'section_id': self.section_id,
               'island_id': self.island_id, 'region_id': self.region_id, 'source': self.source,
               'volume_mm3': round(self.volume_mm3, 9),
               'support': {k: v for k, v in self.support.items() if k != 'ratio'},
               'orientation_candidates': [c.to_json() for c in self.candidates]}
        if geometry:
            out['points'] = self.points.tolist()
            out['normals'] = self.normals.tolist()
        return out


def make_strand(kind, closed, points, thickness, normals, width, cross_section, *, layer=None,
                section=None, island=None, region=None, source=None, volume=0.0):
    points = np.asarray(points, dtype=float)
    if closed:
        keep = len(points) - (1 if np.array_equal(points[0], points[-1]) else 0)
        loop = np.vstack([points[:keep], points[:1]])
        thickness = np.asarray(thickness, dtype=float)
        thickness = np.r_[thickness[:keep], thickness[:1]] if thickness.ndim else thickness
        points = loop
    normals = np.asarray(normals, dtype=float).reshape(-1, 3)
    if len(normals) == 1:
        normals = np.repeat(normals, len(points) - 1, axis=0)
    if len(points) < 2 or len(normals) != len(points) - 1:
        raise StrandError('INVALID_STRAND', vertices=len(points), normals=len(normals))
    thickness = np.broadcast_to(np.asarray(thickness, dtype=float), (len(points),)).copy()
    ident_points = points[:-1] if closed else points
    sid = strand_id(kind, closed, ident_points, thickness[:len(ident_points)], normals, width,
                    cross_section)
    return StrandRecord(sid, kind, bool(closed), points, thickness, normals, float(width),
                        cross_section, layer, section, island, region, dict(source or {}),
                        float(volume))


# ------------------------------------------------------------------ reference surfaces
def plane_through(origin, normal):
    """``adaptive_layers.Plane`` (z = height + g·xy, plate frame) through a point."""
    o, n = np.asarray(origin, dtype=float), np.asarray(normal, dtype=float)
    if n[2] <= 0:
        raise StrandError('DOWNWARD_NORMAL', normal=n.tolist())
    g = -n[:2] / n[2]
    return al.Plane(float(o[2] - g @ o[:2]), float(g[0]), float(g[1]))


def layers_from_sequence(sequence, placement):
    """S0/S1/S2 reference layers (``reference_layer_sequence``) as layers of the plate frame:
    every plane is the top of a layer whose bottom is the plane before it (the bed for the first).
    Returns [(TrialLayer, source)]; the rls positional ``layer_id`` stays in the source."""
    out, lower = [], al.BED
    for layer in sequence.layers:
        origin = placement.model_to_plate(np.asarray(layer.plane_origin, dtype=float))
        upper = plane_through(origin, layer.plane_normal)
        out.append((al.TrialLayer(layer.index, lower, upper),
                    {'kind': 'REFERENCE_LAYER_SEQUENCE', 'mode': sequence.params.mode,
                     'sequence_id': sequence.sequence_id, 'source_layer_id': layer.layer_id,
                     'index': layer.index, 'direction_id': layer.direction_id,
                     'tilt_deg': layer.tilt_deg, 'geometric_status': layer.geometric_status}))
        lower = upper
    return out


# ------------------------------------------------------------------ model
class StrandModel:
    """Regions, layers, sections, islands and strands of one model, by identity."""

    def __init__(self, mesh_sha256, params: DepositionParams, settings: lt.PathSettings):
        self.mesh_sha256 = mesh_sha256
        self.params = params
        self.settings = settings
        self.regions, self.layers, self.sections, self.islands = {}, {}, {}, {}
        self.strands = {}
        self.order = []                  # strand ids in generation (conventional) order
        self.steps = []                  # (region id, layer id, section id) in step order
        self.geometry = {}               # section id -> layer_geometry result (plate tools)
        self.trial_layers = {}           # layer id -> TrialLayer
        self.section_corrections = {}    # section id -> evidence of ADAPT-01.5, refused too
        self.graph = None
        self.timings = {}

    def region(self, label, definition):
        rid = region_id(self.mesh_sha256, definition)
        self.regions.setdefault(rid, RegionRecord(rid, label, definition))
        return rid

    def add_strand(self, strand):
        if strand.strand_id in self.strands:
            raise StrandError('DUPLICATE_STRAND', strand_id=strand.strand_id,
                              source=strand.source)
        self.strands[strand.strand_id] = strand
        self.order.append(strand.strand_id)

    def summary(self):
        kinds = Counter(s.kind for s in self.strands.values())
        return {'version': VERSION, 'id_scheme': ID_SCHEME, 'mesh_sha256': self.mesh_sha256,
                'regions': len(self.regions), 'layers': len(self.layers),
                'sections': dict(Counter(s.status for s in self.sections.values())),
                'islands': len(self.islands), 'strands': dict(sorted(kinds.items())),
                'strand_length_mm': round(sum(s.length_mm for s in self.strands.values()), 6),
                'volume_mm3': round(sum(s.volume_mm3 for s in self.strands.values()), 6),
                'params': self.params.to_json(), 'path_settings': self.settings.to_json(),
                'timings_s': {k: round(v, 3) for k, v in self.timings.items()}}


def build(vertices, faces, tolerance, steps, *, mesh_sha256, params=None, settings=None,
          normalizer=None, region_definitions=None, belongs=None, sections=None):
    """Strand model of a mesh lying on the plate.

    ``steps``: [(region label, TrialLayer, source dict)] – the layers of every region in their
    own order (any family: rls, adaptive, region_slicing). ``belongs(label)``: the
    ``layer_geometry`` region test for that region (None: whole model). ``sections``: the section
    service of ``layer_geometry`` (None: as before); its evidence is in ``section_corrections``."""
    params = DepositionParams() if params is None else params
    settings = lt.PathSettings(width_mm=params.width_mm, model=params.cross_section) \
        if settings is None else settings
    if settings.width_mm != params.width_mm or settings.model != params.cross_section:
        raise StrandError('SETTINGS_MISMATCH', width=settings.width_mm, model=settings.model)
    model = StrandModel(mesh_sha256, params, settings)
    started = time.perf_counter()
    anchors = {}
    for label, layer, source in steps:
        definition = (region_definitions or {}).get(label, {'kind': 'WHOLE_MODEL'}
                                                    if label in (None, 0) else
                                                    {'kind': 'REGION', 'label': label})
        rid = model.region(label, definition)
        lid = layer_id(mesh_sha256, rid, layer.lower, layer.upper)
        upper = layer.upper
        model.layers.setdefault(lid, LayerRecord(
            lid, rid, layer.lower.to_json(), upper.to_json(), float(layer.nominal_mm),
            tuple(float(v) for v in upper.normal), float(upper.tilt_deg),
            float(upper.azimuth_deg), float(upper.height), dict(source or {})))
        model.trial_layers[lid] = layer
        test = None if belongs is None else belongs(label)
        g = lt.layer_geometry(vertices, faces, tolerance, layer, settings, normalizer,
                              belongs=test, region=label if test is not None else 0,
                              sections=sections)
        if g['status'] != lt.OK:
            sid = stable_id('sec', {'layer': lid, 'status': g['status'],
                                    'tried': [[t['share'], t['code']] for t in g['tried']]})
            model.sections[sid] = SectionRecord(sid, lid, rid, g['status'], None, None, (), 0,
                                                tuple(json.dumps(t) for t in g['tried']))
            model.steps.append((rid, lid, sid))
            if g.get('corrections'):
                model.section_corrections[sid] = g['corrections']
            continue
        level = layer.section_level(g['share'])
        sid = section_id(lid, g['share'], level, g['rings'])
        island_ids = []
        for i, isl in enumerate(g['islands']):
            rings = [r for r, o in zip(g['rings'], g['owner']) if o == i]
            iid = island_id(sid, rings)
            island_ids.append(iid)
            model.islands[iid] = IslandRecord(iid, sid, lid, rid, float(isl['area_mm2']),
                                              int(isl['holes']), bool(isl.get('lost')),
                                              len(rings))
        model.sections[sid] = SectionRecord(sid, lid, rid, g['status'], float(g['share']),
                                            float(level), tuple(island_ids), len(g['rings']),
                                            tuple(json.dumps(t) for t in g['tried']))
        model.geometry[sid] = g
        if g.get('corrections'):
            model.section_corrections[sid] = g['corrections']
        model.steps.append((rid, lid, sid))
        path, anchors[label] = lt.layer_path(layer, g, anchors.get(label), settings)
        if path is None:
            continue
        normal = tuple(float(v) for v in upper.normal)
        for b, (kind, isl) in enumerate(zip(path.kinds, path.islands)):
            rows = np.flatnonzero(path.bead == b)
            strand = make_strand(kind, kind == PERIMETER, path.points[rows],
                                 path.thickness[rows], normal, params.width_mm,
                                 params.cross_section, layer=lid, section=sid,
                                 island=island_ids[isl], region=rid,
                                 source={**{k: v for k, v in (source or {}).items()
                                            if k in ('kind', 'mode', 'source_layer_id',
                                                     'index', 'sequence_id')},
                                         'generator': lt.VERSION, 'layer_index': layer.index,
                                         'bead': b},
                                 volume=float(path.volume[rows].sum()))
            model.add_strand(strand)
    model.timings['build'] = time.perf_counter() - started
    return model


# ------------------------------------------------------------------ spatial strands
def spatial_strand(points, segment_normals, width, thickness, *, cross_section=None, kind=SPATIAL,
                   source=None, region=None):
    """A strand whose normal may change along it (one normal per segment)."""
    return make_strand(kind, False, points, thickness, segment_normals, width,
                       cross_section or em.ROUNDED_RECTANGULAR_V1, region=region,
                       source=source)


def strands_from_m19(model, width=None, cross_section=None, statuses=None):
    """M19 paths as strands and chains: ``(strands, chains)``.

    Consecutive EXTRUDE operations of a path whose bead tops join (``top_end`` of one is
    ``top_start`` of the next, bit for bit) form one strand. At a knot of the M18 surface the
    tops do not join (the normal jumps, the top is ± h/2 along another normal) and M19 records a
    KNOT_TRANSITION (E = 0, TRANSITION_UNVALIDATED); the path goes on as the next strand of the
    same chain. ``chains[path_id]``: its strand ids in path order and M19's transitions. M19's
    verdict of every operation stays in the strand's source (``m19_statuses``): it is a separate
    certificate, the support verdict of this module does not replace it. ``statuses``: only
    operations with these M19 statuses (None: all, the geometry is the same)."""
    by_path = defaultdict(list)
    for op in model.operations:
        if op.get('op') == 'KNOT_TRANSITION' or (
                op.get('op') == 'EXTRUDE' and (statuses is None or op.get('status') in statuses)):
            by_path[op['path_id']].append(op)
    strands, chains = [], {}
    for path_id in sorted(by_path):
        pieces, transitions, current = [], [], []
        for op in by_path[path_id]:
            if op['op'] == 'KNOT_TRANSITION':
                transitions.append({'operation_id': op.get('operation_id'),
                                    'status': op.get('status'), 'reason': op.get('reason'),
                                    'from_patch': op.get('from_patch'),
                                    'to_patch': op.get('to_patch'), 'at_xy': op.get('at_xy'),
                                    'normal_jump_deg': op.get('normal_jump_deg'),
                                    'delta_e_mm': op.get('delta_e_mm')})
                if current:
                    pieces.append(current)
                current = []
                continue
            if current and current[-1]['geometry']['top_end'] != op['geometry']['top_start']:
                pieces.append(current)
                current = []
            current.append(op)
        if current:
            pieces.append(current)
        ids = []
        for k, ops in enumerate(pieces):
            g = [o['geometry'] for o in ops]
            points = [g[0]['top_start']] + [x['top_end'] for x in g]
            heights = [g[0]['bead_height_normal_mm']] + [x['bead_height_normal_mm'] for x in g]
            closed = len(pieces) == 1 and len(ops) > 2 and points[0] == points[-1]
            w = width if width is not None else g[0]['width_mm']
            source = {'generator': 'NONPLANAR_DEPOSITION_V1 (M19)', 'path_id': path_id,
                      'piece': k, 'layer_index': ops[0].get('layer_index'),
                      'patches': sorted({o.get('patch') for o in ops}),
                      'operation_ids': [o.get('operation_id') for o in ops],
                      'm19_statuses': [o.get('status') for o in ops]}
            if closed:
                strand = make_strand(SPATIAL, True, points[:-1], heights[:-1],
                                     [x['normal'] for x in g], w,
                                     cross_section or em.ROUNDED_RECTANGULAR_V1, source=source)
            else:
                strand = spatial_strand(points, [x['normal'] for x in g], w, heights,
                                        cross_section=cross_section, source=source)
            strands.append(strand)
            ids.append(strand.strand_id)
        chains[path_id] = {'strands': ids, 'transitions': transitions}
    return strands, chains


# ------------------------------------------------------------------ support
def _capsule_interval(q2, l2, length, r):
    """[lo, hi] of s with q2 + s·l2 inside the capsule of radius r around (0,0)–(length,0)
    (vectorised; empty: lo > hi)."""
    qx, qy, lx, ly = q2[..., 0], q2[..., 1], l2[..., 0], l2[..., 1]
    big = np.inf
    with np.errstate(divide='ignore', invalid='ignore'):
        # rectangle 0 ≤ x ≤ length, |y| ≤ r
        a, b = (-r - qy) / ly, (r - qy) / ly
        ylo = np.where(np.abs(ly) > 1e-15, np.minimum(a, b), np.where(np.abs(qy) <= r, -big, big))
        yhi = np.where(np.abs(ly) > 1e-15, np.maximum(a, b), np.where(np.abs(qy) <= r, big, -big))
        a, b = (0.0 - qx) / lx, (length - qx) / lx
        inside = (qx >= 0.0) & (qx <= length)
        xlo = np.where(np.abs(lx) > 1e-15, np.minimum(a, b), np.where(inside, -big, big))
        xhi = np.where(np.abs(lx) > 1e-15, np.maximum(a, b), np.where(inside, big, -big))
        lo, hi = np.maximum(ylo, xlo), np.minimum(yhi, xhi)
        aa = lx * lx + ly * ly
        for cx in (0.0, length):
            dx = qx - cx
            bb = 2.0 * (dx * lx + qy * ly)
            cc = dx * dx + qy * qy - r * r
            disc = bb * bb - 4.0 * aa * cc
            root = np.sqrt(np.maximum(disc, 0.0))
            ok = (disc >= 0.0) & (aa > 1e-30)
            dlo = np.where(ok, (-bb - root) / (2.0 * aa), big)
            dhi = np.where(ok, (-bb + root) / (2.0 * aa), -big)
            empty = lo > hi
            lo = np.where(empty, dlo, np.where(dlo <= dhi, np.minimum(lo, dlo), lo))
            hi = np.where(empty, dhi, np.where(dlo <= dhi, np.maximum(hi, dhi), hi))
    return lo, hi


def _union_length(lo, hi, half):
    """Covered length of [−half, half] by the intervals of every row."""
    lo, hi = np.clip(lo, -half, half), np.clip(hi, -half, half)
    hi = np.where(hi > lo, hi, lo)
    order = np.argsort(lo, axis=1, kind='stable')
    lo, hi = np.take_along_axis(lo, order, 1), np.take_along_axis(hi, order, 1)
    reach = np.maximum.accumulate(hi, axis=1)
    before = np.concatenate([np.full((len(lo), 1), -half), reach[:, :-1]], axis=1)
    return np.maximum(0.0, hi - np.maximum(lo, before)).sum(axis=1)


class _Material:
    """Every bead segment of the model, for the support search (plate frame).

    Index: cells of ``_GRID_MM`` in XY and ``_ZGRID_MM`` in Z. A segment is in every cell that
    its footprint (± its half width) and the heights of its top surface there can reach: the
    top plane over the footprint widened by ``reach`` (the largest half width of a strand that
    may stand on it) and 1 mm, at the slope of its normal. A query returns a superset of the
    segments whose top surface passes through the queried box."""

    def __init__(self, strands):
        rows = []
        for k, s in enumerate(strands):
            for j in range(len(s.points) - 1):
                rows.append((k, s.points[j], s.points[j + 1], s.normals[j], s.width_mm / 2.0,
                             s.closed))
        self.owner = np.array([r[0] for r in rows], dtype=np.int64)
        self.a = np.array([r[1] for r in rows]).reshape(-1, 3)
        self.b = np.array([r[2] for r in rows]).reshape(-1, 3)
        self.n = np.array([r[3] for r in rows]).reshape(-1, 3)
        self.r = np.array([r[4] for r in rows])
        self.loop = np.array([r[5] for r in rows], dtype=bool)
        d = self.b - self.a
        self.length = np.linalg.norm(d, axis=1)
        self.e1 = d / np.where(self.length > 0, self.length, 1.0)[:, None]
        self.e2 = np.cross(self.n, self.e1)
        reach = max((s.width_mm / 2.0 for s in strands), default=0.0)
        slope = np.linalg.norm(self.n[:, :2], axis=1) / np.maximum(self.n[:, 2], 1e-9)
        margin = (self.r + reach + 1.0) * slope
        self.zlo = np.minimum(self.a[:, 2], self.b[:, 2]) - margin
        self.zhi = np.maximum(self.a[:, 2], self.b[:, 2]) + margin
        low = np.minimum(self.a[:, :2], self.b[:, :2]) - self.r[:, None]
        high = np.maximum(self.a[:, :2], self.b[:, :2]) + self.r[:, None]
        self.cells = defaultdict(list)
        lo, hi = np.floor(low / _GRID_MM).astype(int), np.floor(high / _GRID_MM).astype(int)
        zl, zh = np.floor(self.zlo / _ZGRID_MM).astype(int), \
            np.floor(self.zhi / _ZGRID_MM).astype(int)
        for i in range(len(self.a)):
            for x in range(lo[i, 0], hi[i, 0] + 1):
                for y in range(lo[i, 1], hi[i, 1] + 1):
                    for z in range(zl[i], zh[i] + 1):
                        self.cells[(x, y, z)].append(i)
        self.lowest = int(zl.min(initial=0))

    def near(self, low, high, z_low, z_high):
        lo, hi = np.floor(np.asarray(low) / _GRID_MM).astype(int), \
            np.floor(np.asarray(high) / _GRID_MM).astype(int)
        zl, zh = int(math.floor(z_low / _ZGRID_MM)), int(math.floor(z_high / _ZGRID_MM))
        found = set()
        for x in range(lo[0], hi[0] + 1):
            for y in range(lo[1], hi[1] + 1):
                for z in range(max(zl, self.lowest), zh + 1):
                    found.update(self.cells.get((x, y, z), ()))
        return np.array(sorted(found), dtype=np.int64)


def _samples(strand, step):
    """Sample points along a strand: (top, tangent, normal, thickness, length each)."""
    p = strand.points
    seg = np.diff(p, axis=0)
    length = np.linalg.norm(seg, axis=1)
    pieces = np.maximum(1, np.ceil(length / step).astype(int))
    which = np.repeat(np.arange(len(seg)), pieces)
    t = (np.arange(len(which)) - np.repeat(np.cumsum(pieces) - pieces, pieces) + 0.5) \
        / np.repeat(pieces, pieces)
    top = p[which] + t[:, None] * seg[which]
    h = strand.thickness[which] + t * (strand.thickness[which + 1] - strand.thickness[which])
    tangent = seg[which] / np.where(length[which] > 0, length[which], 1.0)[:, None]
    return top, tangent, strand.normals[which], h, (length / pieces)[which], which


def _hits(q, l, nc, cand, material, half):
    """Per (sample, segment): the gap along the sample's normal from its bottom point to the
    segment's top plane, the chord [lo, hi] of the across-line (projected along the normal onto
    that plane) inside the segment's footprint, and whether there is one."""
    A, n_p = material.a[cand], material.n[cand]
    denom = nc @ n_p.T                                            # (S, C)
    ok = denom > 1e-6
    with np.errstate(divide='ignore', invalid='ignore'):
        gap = np.einsum('sck,ck->sc', q[:, None, :] - A[None], n_p) / denom
        qp = q[:, None, :] - gap[..., None] * nc[:, None, :]
        lp = l[:, None, :] - (np.einsum('sk,ck->sc', l, n_p) / denom)[..., None] \
            * nc[:, None, :]
    rel = qp - A[None]
    e1, e2 = material.e1[cand][None], material.e2[cand][None]
    q2 = np.stack([(rel * e1).sum(-1), (rel * e2).sum(-1)], -1)
    l2 = np.stack([(lp * e1).sum(-1), (lp * e2).sum(-1)], -1)
    lo, hi = _capsule_interval(q2, l2, material.length[cand][None], material.r[cand][None])
    lo, hi = np.clip(lo, -half, half), np.clip(hi, -half, half)
    return gap, lo, hi, ok & (hi > lo)


def _shadow_below(q, l, nc, best, seg, seen, own, material, half, tol, z_start):
    """Nearest material under loose samples (gap > tolerance along the normal), searched one
    layer of index cells at a time downwards from ``z_start``; ``best`` / ``seg`` (gap, segment)
    are updated in place, equal gaps going to the lower segment number. A sample stops looking
    once its best hit lies at or above the top of the cells still to come: everything there is
    lower, so farther along its normal."""
    layer = int(math.floor(z_start / _ZGRID_MM))
    while layer >= material.lowest:
        top_edge = (layer + 1) * _ZGRID_MM
        with np.errstate(invalid='ignore'):
            hit_z = np.where(np.isfinite(best), q[:, 2] - best * nc[:, 2], -np.inf)
        active = np.flatnonzero(hit_z < top_edge)
        if not len(active):
            return
        qa, la, na = q[active], l[active], nc[active]
        # where the lines through the bottom points along the normal cross this cell layer
        t = np.clip(np.stack([(qa[:, 2] - top_edge) / na[:, 2],
                              (qa[:, 2] - layer * _ZGRID_MM) / na[:, 2]]), 0.0, None)
        at = np.concatenate([qa - t[0][:, None] * na, qa - t[1][:, None] * na])
        pad = half + 1.0
        cand = material.near(at[:, :2].min(axis=0) - pad, at[:, :2].max(axis=0) + pad,
                             layer * _ZGRID_MM, layer * _ZGRID_MM)
        if len(cand):
            cand = cand[(material.owner[cand] != own)
                        & ~np.isin(cand, np.fromiter(seen, dtype=np.int64, count=len(seen)))]
        if len(cand):
            seen.update(cand.tolist())
            block = max(1, _PAIRS // len(cand))
            for s in range(0, len(active), block):
                rows = active[s:s + block]
                gap, _, _, hit = _hits(q[rows], l[rows], nc[rows], cand, material, half)
                g = np.where(hit & (gap > tol), gap, np.inf)
                k = g.argmin(axis=1)                  # cand is sorted: the lowest of equals
                value = g[np.arange(len(rows)), k]
                better = (value < best[rows]) | ((value == best[rows]) & np.isfinite(value)
                                                 & (cand[k] < seg[rows]))
                best[rows[better]] = value[better]
                seg[rows[better]] = cand[k[better]]
        layer -= 1


def coverage(strand, own, material, params, step):
    """Per sample: overlap ratio, and per sample the covering / shadowing strands."""
    top, tangent, normal, h, each, _ = _samples(strand, step)
    bottom = top - h[:, None] * normal
    across = np.cross(normal, tangent)
    across /= np.linalg.norm(across, axis=1)[:, None]
    half, tol = strand.width_mm / 2.0, params.contact_tolerance_mm
    # contact: P = bottom − gap·normal lies on the other top plane with |gap| ≤ tol, so
    # |P_z − bottom_z| ≤ tol; P is within half·|projected across-line| of that bead's footprint,
    # inside the margin its index heights were widened by (``_Material``)
    zpad = tol + 1e-6
    ratio = np.zeros(len(top))
    sunk = np.zeros(len(top))
    contact = defaultdict(float)
    shadow = defaultdict(int)
    work = [(start, min(start + _CHUNK, len(top))) for start in range(0, len(top), _CHUNK)]
    while work:
        start, stop = work.pop()
        sl = slice(start, stop)
        q, l, nc = bottom[sl], across[sl], normal[sl]
        ends = np.concatenate([q - half * l, q + half * l])
        z_low, z_high = float(q[:, 2].min()) - zpad, float(q[:, 2].max()) + zpad
        cand = material.near(ends[:, :2].min(axis=0) - 1.0, ends[:, :2].max(axis=0) + 1.0,
                             z_low, z_high)
        if len(cand):
            cand = cand[(material.owner[cand] != own) & (material.zlo[cand] <= z_high)
                        & (material.zhi[cand] >= z_low)]
        if stop - start > 8 and (stop - start) * len(cand) > _PAIRS:
            middle = (start + stop) // 2                  # fewer samples, fewer candidates
            work += [(start, middle), (middle, stop)]
            continue
        # the plate (z = 0) holds what is on it or would be in it (a layer whose lower plane
        # dips below the plate: its thickness is clipped there, recorded as penetration)
        with np.errstate(divide='ignore', invalid='ignore'):
            lz = l[:, 2]
            edge = (tol - q[:, 2]) / lz
            on = q[:, 2] <= tol
            blo = np.where(np.abs(lz) > 1e-15, np.where(lz > 0, -np.inf, edge),
                           np.where(on, -np.inf, np.inf))
            bhi = np.where(np.abs(lz) > 1e-15, np.where(lz > 0, edge, np.inf),
                           np.where(on, np.inf, -np.inf))
        sunk[sl] = np.maximum(0.0, -(q[:, 2] - half * np.abs(l[:, 2])))
        gap_under = None
        if not len(cand):
            ratio[sl] = _union_length(blo[:, None], bhi[:, None], half) / (2 * half)
        else:
            gap, lo, hi, hit = _hits(q, l, nc, cand, material, half)
            touching = hit & (np.abs(gap) <= tol)
            lo_c = np.where(touching, lo, np.inf)
            hi_c = np.where(touching, hi, -np.inf)
            cover = _union_length(np.concatenate([lo_c, blo[:, None]], 1),
                                  np.concatenate([hi_c, bhi[:, None]], 1), half)
            ratio[sl] = cover / (2 * half)
            owners = material.owner[cand]
            widths = np.where(touching, hi - lo, 0.0) * each[sl][:, None]
            for c in np.flatnonzero(touching.any(axis=0)):
                contact[int(owners[c])] += float(widths[:, c].sum())
            gap_under = np.where(hit & (gap > tol), gap, np.inf)
        loose = np.flatnonzero(ratio[sl] < 1.0 - 1e-9)
        if not len(loose):
            continue
        best, seg = np.full(len(loose), np.inf), np.full(len(loose), -1, dtype=np.int64)
        if gap_under is not None:
            nearest = gap_under[loose].argmin(axis=1)
            best = gap_under[loose, nearest]
            seg = np.where(np.isfinite(best), cand[nearest], -1)
        _shadow_below(q[loose], l[loose], nc[loose], best, seg, set(cand.tolist()), own,
                      material, half, tol, z_low)
        for o in material.owner[seg[seg >= 0]]:
            shadow[int(o)] += 1
    return ratio, each, dict(contact), dict(shadow), float(sunk.max(initial=0.0))


def anchors(strand, own, material, params):
    """Loops (closed strands) of the same surface that an open strand's ends run against.

    MATH-05 stops an infill line at the width's clearance from the inset ring, so its end cap
    touches the side of that perimeter (``bead_scheduling.spans``: "it is held there too"). An end
    within half its width + half the loop's width + the contact tolerance of a loop segment whose
    top lies in the same surface is ANCHORED: the stretch from there to the first support is a
    bridge, the strand may start there, and the loop must be deposited first."""
    out = ([], [])
    if strand.closed or not params.anchor_on_loops:
        return out
    tol = params.contact_tolerance_mm
    for side, k in ((0, 0), (1, -1)):
        p, n = strand.points[k], strand.normals[k]
        reach = strand.width_mm / 2.0 + float(material.r.max(initial=0.0)) + tol
        cand = material.near(p[:2] - reach, p[:2] + reach, float(p[2]) - tol - 1.0,
                             float(p[2]) + tol + 1.0)
        if not len(cand):
            continue
        cand = cand[(material.owner[cand] != own) & material.loop[cand]
                    & (np.abs((p - material.a[cand]) @ n) <= tol)
                    & (material.n[cand] @ n >= 1.0 - 1e-9)]
        a, e1, length = material.a[cand], material.e1[cand], material.length[cand]
        t = np.clip(((p - a) * e1).sum(1), 0.0, length)
        dist = np.linalg.norm(p - (a + t[:, None] * e1), axis=1)
        hit = dist <= strand.width_mm / 2.0 + material.r[cand] + tol
        out[side].extend(sorted({int(o) for o in material.owner[cand[hit]]}))
    return out


def _runs(flags, cyclic):
    """[(first, last)] index runs of True; a run across the end of a cyclic array is one."""
    idx = np.flatnonzero(flags)
    if not len(idx):
        return []
    breaks = np.flatnonzero(np.diff(idx) != 1)
    runs = [(int(a), int(b)) for a, b in zip(np.r_[idx[0], idx[breaks + 1]],
                                             np.r_[idx[breaks], idx[-1]])]
    if cyclic and len(runs) > 1 and runs[0][0] == 0 and runs[-1][1] == len(flags) - 1:
        first, last = runs.pop(0), runs.pop()
        runs.append((last[0], first[1] + len(flags)))
    return runs


def classify(strand, ratio, each, params, step, anchored=(False, False)):
    """Support verdict of one strand from its per-sample overlap ratios.

    ``anchored``: (first end, last end) run against a loop of the same surface (``anchors``)."""
    loose = ratio < params.min_overlap - 1e-12
    n = len(ratio)
    out = {'samples': int(n), 'sample_mm': step, 'min_ratio': round(float(ratio.min()), 6),
           'preferred_share': round(float(np.mean(ratio >= params.preferred_overlap - 1e-12)),
                                    6),
           'supported_share': round(float(np.mean(~loose)), 6), 'bridges_mm': [],
           'cantilevers_mm': [], 'admissible_starts': [], 'reasons': [],
           'anchored_ends': [bool(a) for a in anchored]}
    if not loose.any():
        out['class'] = PREFERRED if (ratio >= params.preferred_overlap - 1e-12).all() \
            else MINIMUM
        out['admissible_starts'] = ['ANY'] if strand.closed else ['FIRST', 'LAST']
        out['verdict'] = ACCEPTED
        return out
    unresolved, rejected = [], []

    def judge(length, limit, kind):
        if length + step <= limit + 1e-9:
            return
        too_long = length - step > limit + 1e-9
        (rejected if too_long else unresolved).append(
            f'{kind}_{"TOO_LONG" if too_long else "NEAR_LIMIT"}')

    if strand.closed:
        if loose.all():
            out.update(**{'class': REJECTED, 'verdict': REJECTED, 'reasons': ['FLOATING_LOOP']})
            return out
        starts = ['ANY_SUPPORTED']
        for a, b in _runs(loose, True):
            length = float(np.r_[each, each][a:b + 1].sum())
            out['bridges_mm'].append(round(length, 6))
            judge(length, params.bridge_mm, 'BRIDGE')
    else:
        held = (not loose[0] or anchored[0], not loose[-1] or anchored[-1])
        starts = [name + ('' if not loose[k] else '_ANCHORED')
                  for k, name in ((0, 'FIRST'), (-1, 'LAST')) if held[k]]
        for a, b in _runs(loose, False):
            length = float(each[a:b + 1].sum())
            ends = [k for k, touch in ((0, a == 0), (1, b == n - 1)) if touch]
            # a stretch is a bridge if both of its ends are held (support or anchor)
            if all(anchored[k] for k in ends):
                out['bridges_mm'].append(round(length, 6))
                judge(length, params.bridge_mm, 'BRIDGE')
            else:
                out['cantilevers_mm'].append(round(length, 6))
                judge(length, params.cantilever_mm, 'CANTILEVER')
        if not starts:
            rejected.append('UNSUPPORTED_INITIATION')
    out['admissible_starts'] = starts
    out['class'] = BRIDGED
    out['reasons'] = sorted(set(rejected + unresolved))
    out['verdict'] = REJECTED if rejected else UNRESOLVED if unresolved else ACCEPTED
    return out


@dataclass
class StrandGraph:
    nodes: list
    edges: list                          # (parent, child, kind, weight)
    graph_id: str
    acyclic: bool
    cycle_nodes: list
    verdicts: dict

    def parents(self, child, kinds=(SUPPORT, SHADOW, ANCHOR)):
        return sorted({p for p, c, k, _ in self.edges if c == child and k in kinds})

    def precedence(self):
        return {(p, c) for p, c, _, _ in self.edges}

    def check_order(self, order):
        """M17 ``admissible`` on the strand order, and the violated edges."""
        position = {s: k for k, s in enumerate(order)}
        missing = sorted(set(self.nodes) - set(position))
        index = {s: k for k, s in enumerate(self.nodes)}
        pairs = frozenset((index[p], index[c]) for p, c in self.precedence())
        ordered = [index[s] for s in order if s in index]
        ok = not missing and _route.admissible(pairs, ordered)
        violations = sorted((p, c, k) for p, c, k, _ in self.edges
                            if p in position and c in position and position[p] > position[c])
        return {'admissible': bool(ok), 'missing': missing, 'violations': violations}

    def summary(self):
        kinds = Counter(k for _, _, k, _ in self.edges)
        return {'graph_id': self.graph_id, 'nodes': len(self.nodes),
                'edges': dict(sorted(kinds.items())), 'acyclic': self.acyclic,
                'cycle_nodes': len(self.cycle_nodes),
                'verdicts': dict(sorted(Counter(self.verdicts.values()).items()))}


def _acyclic(nodes, edges):
    indeg = Counter()
    children = defaultdict(list)
    for p, c, _, _ in edges:
        if p != c:
            indeg[c] += 1
            children[p].append(c)
    ready = sorted(n for n in nodes if indeg[n] == 0)
    seen = 0
    while ready:
        n = ready.pop()
        seen += 1
        for c in children[n]:
            indeg[c] -= 1
            if indeg[c] == 0:
                ready.append(c)
    return seen == len(nodes), sorted(n for n in nodes if indeg[n] > 0)


def build_graph(model: StrandModel, *, refine=True):
    """Support of every strand and the dependency graph (all strands at once)."""
    started = time.perf_counter()
    params = model.params
    ids = sorted(model.strands)
    strands = [model.strands[s] for s in ids]
    material = _Material(strands)
    edges = []
    for k, s in enumerate(strands):
        step = params.sample_mm
        ratio, each, contact, shadow, sunk = coverage(s, k, material, params, step)
        held = anchors(s, k, material, params)
        flags = (bool(held[0]), bool(held[1]))
        verdict = classify(s, ratio, each, params, step, flags)
        if refine and verdict['verdict'] == UNRESOLVED:
            step = params.sample_mm / 4.0
            ratio, each, contact, shadow, sunk = coverage(s, k, material, params, step)
            verdict = classify(s, ratio, each, params, step, flags)
            verdict['refined'] = True
        if sunk > params.contact_tolerance_mm:
            verdict['plate_penetration_mm'] = round(sunk, 6)     # modelled thickness not real
        on_bed = bool(abs(float((s.points - s.thickness[:, None]
                                 * np.r_[s.normals, s.normals[-1:]])[:, 2].max()))
                      <= params.contact_tolerance_mm) and not contact
        if on_bed and verdict['verdict'] == ACCEPTED:
            verdict['class'] = ON_BED
        verdict['parents_support'] = len(contact)
        s.support = verdict
        for p, area in sorted(contact.items()):
            edges.append((ids[p], s.strand_id, SUPPORT, round(area, 9)))
        for p, count in sorted(shadow.items()):
            if p not in contact:
                edges.append((ids[p], s.strand_id, SHADOW, int(count)))
        for p in sorted(set(held[0]) | set(held[1])):
            if p not in contact:
                edges.append((ids[p], s.strand_id, ANCHOR, 0))
    acyclic, cycle = _acyclic(ids, edges)
    gid = stable_id('grf', {'nodes': ids, 'edges': sorted([p, c, k] for p, c, k, _ in edges),
                            'params': params.sha256()})
    model.graph = StrandGraph(ids, edges, gid, acyclic, cycle,
                              {s.strand_id: s.support['verdict'] for s in strands})
    model.timings['graph'] = time.perf_counter() - started
    return model.graph


# ------------------------------------------------------------------ executions
def conventional_execution(model):
    """Layer by layer in the given step order, the beads of a layer as generated, from their
    generated start (the planar slicer's order)."""
    steps = [(s, 0, False) for s in model.order]
    return {'execution_id': execution_id('CONVENTIONAL_LAYER_ORDER', steps),
            'policy': 'CONVENTIONAL_LAYER_ORDER', 'strands': list(model.order)}


def unit_edges(model, kinds=(SUPPORT,)):
    """Strand edges merged to (layer, island) units: {(parent unit, child unit)}."""
    unit = {sid: (s.layer_id, s.island_id) for sid, s in model.strands.items()}
    return {(unit[p], unit[c]) for p, c, k, _ in model.graph.edges
            if k in kinds and unit[p] != unit[c]}


# ------------------------------------------------------------------ orientations
def section_points(model, section):
    """Points of a section's rings on its upper plane (bead-top level), plate frame."""
    g = model.geometry[section.section_id]
    upper = model.trial_layers[section.layer_id].upper
    lift = upper.level * upper.normal
    return {i: np.concatenate([np.asarray(r, dtype=float) @ upper.frame[:2] + lift
                               for r, o in zip(g['rings'], g['owner']) if o == i])
            for i in range(len(g['islands']))}


def attach_orientations(model, evaluator, *, strands=True, limit=None):
    """Orientation candidates of every section and island (computed) and strand (planar:
    inherited from its island; spatial: per station). Returns {entity id: [Candidate]}."""
    started = time.perf_counter()
    out = {}
    done = 0
    for rid, lid, sid in model.steps:
        section = model.sections[sid]
        if section.status != lt.OK:
            continue
        if limit is not None and done >= limit:
            break
        done += 1
        layer = model.layers[lid]
        normal = np.asarray(layer.normal)
        by_island = section_points(model, section)
        everything = np.concatenate(list(by_island.values()))
        out[sid] = evaluator.candidates(sid, everything, normal, layer.reference_height_mm)
        for i, iid in enumerate(section.island_ids):
            out[iid] = evaluator.candidates(iid, by_island[i], normal,
                                            layer.reference_height_mm)
    if strands:
        for sid in model.order:
            s = model.strands[sid]
            if s.island_id in out and s.planar:
                s.candidates = evaluator.inherited(sid, out[s.island_id], s.points,
                                                   model.layers[s.layer_id].reference_height_mm)
                out[sid] = s.candidates
    model.timings['orientations'] = time.perf_counter() - started
    return out


def spatial_orientations(model_strands, evaluator, chains=None):
    """Variable orientation along spatial strands (``station_profile`` per strand) and along
    chains of strands (``chain_profile``, e.g. the M19 paths of ``strands_from_m19``)."""
    out = {s.strand_id: so.station_profile(evaluator, s.strand_id, s.points, s.normals)
           for s in model_strands}
    by_id = {s.strand_id: s for s in model_strands}
    for path_id, chain in sorted((chains or {}).items()):
        if len(chain['strands']) < 2:
            continue
        pieces = [(sid, by_id[sid].points, by_id[sid].normals) for sid in chain['strands']]
        out[f'chain:{path_id}'] = so.chain_profile(evaluator, f'chain:{path_id}', pieces,
                                                   chain['transitions'])
    return out
