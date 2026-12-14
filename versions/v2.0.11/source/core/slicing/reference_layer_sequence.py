"""TASK-02.7.6B.VIS-03 – reference layer sequences (visual validation only).

A layer sequence is an ordered list of reference planes of the VIS-01 plane system
(``reference_plane_slicing``: 72 directed tilt directions, tilt 0–30°) cut through ONE
prepared mesh. Every layer's section is computed by ``rps.slice_mesh`` (unchanged);
this module only places the planes, caches the sections and checks the geometric
relation of the layers. Nothing here moves the machine, uses the kinematics, the
collision checks or GEOM_BOUND_V2, and nothing is a print path or G-code.

Slicing modes
-------------
S0_PLANAR_XY      horizontal parallel planes (tilt 0) – the comparison reference;
S1_FIXED_TILT     one direction j and tilt t for every layer – parallel planes;
S2_VARIABLE_TILT  direction and tilt per layer from a deterministic schedule
                  (``orientation_for_layer``); a schedule is never claimed optimal.

Placement (all modes): plane k has normal n_k (rps convention) and passes through the
pivot (x_c, y_c, z_k), (x_c, y_c) = model XY bounding-box centre. The first plane lies
``step`` above the lowest model vertex along n_0; then z_{k+1} = z_k + step / cos t_k,
i.e. the next plane's pivot is ``step`` above plane k along n_k. For S0/S1 the layer
distance along the normal is therefore exactly ``step`` everywhere. Generation stops
before the first plane that has no model vertex above it, or at ``max_layers``.
``step`` is a visual sectioning resolution, not a print layer height.

Geometric relation of adjacent layers (lower L, upper U)
--------------------------------------------------------
Local layer distance: δ(p) = −dist_U(p) for p on L's section, δ(q) = dist_L(q) for q
on U's section (dist_X = signed distance to plane X along its normal). δ > 0 means
"U lies above L there". δ is affine on each plane, so its extremes over a section
region lie on the section polygon's vertices: min/max over the contour points are
EXACT for the polygonal section (no sampling). The intersection line of the two
planes passes through a section region iff δ changes sign on that region's outer
contour; a crossing of the infinite planes outside every section is NOT an error.

Pair status:  GEOMETRY_INVALID  δ < 0 somewhere on real section material (the planes
                                cross inside the model or the order is reversed);
              UNRESOLVED        order not provable (δ ≈ 0, degenerate or both empty);
              VALID             δ > 0 on both sections (order proven geometrically).
Non-adjacent layers are checked too: a later plane must not pass below an earlier
section (and vice versa); violations make both layers GEOMETRY_INVALID.

Layer status: GEOMETRY_INVALID if any of its checks fails, UNRESOLVED if its section is
empty/degenerate or an adjacent pair is unresolved, otherwise GEOMETRY_OK. GEOMETRY_OK
is only a geometric check – manufacturability stays NOT_EVALUATED (the 30 % extrusion
overhang rule needs real extrusion paths and is only parametrised here).
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
import time
from typing import List, Optional, Tuple

import numpy as np

from . import reference_plane_slicing as rps

S0_PLANAR_XY = 'S0_PLANAR_XY'
S1_FIXED_TILT = 'S1_FIXED_TILT'
S2_VARIABLE_TILT = 'S2_VARIABLE_TILT'
MODES = (S0_PLANAR_XY, S1_FIXED_TILT, S2_VARIABLE_TILT)
S2_PRESETS = ('ramp', 'crossing')

PAIR_VALID = 'VALID'
GEOMETRY_INVALID = 'GEOMETRY_INVALID'
UNRESOLVED = 'UNRESOLVED'
GEOMETRY_OK = 'GEOMETRY_OK'
NOT_VALIDATED = 'NOT_VALIDATED'
NOT_EVALUATED = 'NOT_EVALUATED'          # manufacturability – always, in this task

HARD_LAYER_CAP = 5000
_PARALLEL_EPS = 1e-12


# ---------------------------------------------------------------------------
# Parameters
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExtrusionParams:
    """Prepared for the 30 % overhang rule; NOT applied to the visual step."""
    extrusion_width_mm: float = 0.4
    layer_height_mm: float = 0.2
    max_overhang_ratio: float = 0.30

    def __post_init__(self):
        for name in ('extrusion_width_mm', 'layer_height_mm'):
            v = getattr(self, name)
            if not math.isfinite(v) or v <= 0:
                raise ValueError(f'{name} legyen pozitív, kaptam: {v}')
        if not 0.0 <= self.max_overhang_ratio <= 1.0:
            raise ValueError('max_overhang_ratio: 0…1')

    @property
    def nominal_overhang_mm(self) -> float:
        return self.extrusion_width_mm * self.max_overhang_ratio

    def to_json(self) -> dict:
        return {**asdict(self), 'nominal_overhang_mm': round(self.nominal_overhang_mm, 9),
                'manufacturability_status': NOT_EVALUATED,
                'note': 'névleges oldalirányú túlnyúlás = extrusion_width × max_overhang_ratio; '
                        'nem alkalmazva a vizuális metszetközre, valódi anyaglerakási '
                        'átfedés nincs ellenőrizve'}


@dataclass(frozen=True)
class SequenceParams:
    mode: str = S0_PLANAR_XY
    step_mm: float = 2.0
    direction_index: int = 1               # S1: the direction, S2: start direction
    tilt_deg: float = 0.0                  # S1: the tilt, S2: target tilt
    s2_preset: str = 'ramp'
    s2_tilt_rate_deg: float = 1.0          # S2 ramp: tilt change per layer
    s2_azimuth_hold_layers: int = 2        # S2 ramp: layers per 5° azimuth step
    max_layers: int = 0                    # 0 = up to the model top
    extrusion: ExtrusionParams = field(default_factory=ExtrusionParams)

    def __post_init__(self):
        if self.mode not in MODES:
            raise ValueError(f'ismeretlen szeletelési mód: {self.mode}')
        if not math.isfinite(self.step_mm) or self.step_mm <= 0:
            raise ValueError('a metszeti lépésköz legyen pozitív')
        rps.direction_azimuth(self.direction_index)            # range check
        lo, hi = rps.TILT_RANGE_DEG
        if not lo <= float(self.tilt_deg) <= hi:
            raise ValueError(f'dőlés: {lo:g}…{hi:g}°')
        if self.s2_preset not in S2_PRESETS:
            raise ValueError(f'ismeretlen S2 sorozat: {self.s2_preset}')
        if not self.s2_tilt_rate_deg > 0 or self.s2_azimuth_hold_layers < 1:
            raise ValueError('S2: pozitív dőlésváltozás és ≥ 1 réteg/azimutlépés kell')
        if self.max_layers < 0:
            raise ValueError('max_layers ≥ 0')

    def canonical(self) -> dict:
        """The parameters that define the geometry (used for the deterministic id)."""
        d = {'mode': self.mode, 'step_mm': round(float(self.step_mm), 9),
             'max_layers': int(self.max_layers)}
        if self.mode == S1_FIXED_TILT:
            d.update(direction_index=int(self.direction_index),
                     tilt_deg=round(float(self.tilt_deg), 9))
        elif self.mode == S2_VARIABLE_TILT:
            d.update(direction_index=int(self.direction_index),
                     tilt_deg=round(float(self.tilt_deg), 9), s2_preset=self.s2_preset)
            if self.s2_preset == 'ramp':
                d.update(s2_tilt_rate_deg=round(float(self.s2_tilt_rate_deg), 9),
                         s2_azimuth_hold_layers=int(self.s2_azimuth_hold_layers))
        return d

    def to_json(self) -> dict:
        return {**self.canonical(), 'extrusion': self.extrusion.to_json(),
                'step_meaning': 'vizualizációs metszetköz a síknormális mentén, '
                                'nem gyártási rétegvastagság'}


def orientation_for_layer(params: SequenceParams, k: int) -> Tuple[int, float]:
    """(direction index 1…72, tilt °) of layer k – deterministic, never 'optimal'."""
    if params.mode == S0_PLANAR_XY:
        return 1, 0.0
    d0, t = int(params.direction_index), float(params.tilt_deg)
    if params.mode == S1_FIXED_TILT:
        return d0, t
    if params.s2_preset == 'ramp':
        # tilt 0 → target at s2_tilt_rate_deg per layer, then the azimuth turns one 5°
        # direction every s2_azimuth_hold_layers layers at the target tilt
        rate = float(params.s2_tilt_rate_deg)
        ramp = int(math.ceil(t / rate - 1e-12)) if t > 0 else 0
        if k <= ramp:
            return d0, round(min(t, k * rate), 9)
        turn = (k - ramp) // int(params.s2_azimuth_hold_layers)
        return (d0 - 1 + turn) % rps.DIRECTION_COUNT + 1, t
    # 'crossing': deliberately crossing test sequence (period 6): flat, steep, opposite
    phase = k % 6
    tilt = rps.TILT_RANGE_DEG[1]
    if phase < 2:
        return d0, 0.0
    if phase < 4:
        return d0, tilt
    return (d0 - 1 + rps.PLANE_COUNT) % rps.DIRECTION_COUNT + 1, tilt


# ---------------------------------------------------------------------------
# Section cache
# ---------------------------------------------------------------------------

class SliceCache:
    """LRU cache of SliceResults keyed by (model id, direction, tilt, Z, max tilt)."""

    def __init__(self, max_entries=4096):
        self.max_entries = int(max_entries)
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(model_id, direction, tilt, z, max_tilt):
        return (model_id, int(direction), round(float(tilt), 9), round(float(z), 9),
                round(float(max_tilt), 9))

    def get(self, key):
        r = self._data.get(key)
        if r is not None:
            self._data.move_to_end(key)
            self.hits += 1
        else:
            self.misses += 1
        return r

    def put(self, key, result):
        self._data[key] = result
        self._data.move_to_end(key)
        while len(self._data) > self.max_entries:
            self._data.popitem(last=False)

    def clear(self):
        self._data.clear()

    def __len__(self):
        return len(self._data)

    def stats(self) -> dict:
        return {'entries': len(self._data), 'hits': self.hits, 'misses': self.misses,
                'max_entries': self.max_entries}


# ---------------------------------------------------------------------------
# Layers
# ---------------------------------------------------------------------------

@dataclass
class Layer:
    layer_id: str
    sequence_id: str
    index: int                              # 0-based order in the sequence
    plane_id: int                           # full plane 1…36
    direction_id: int                       # directed tilt direction 1…72
    azimuth_deg: float
    tilt_deg: float
    z_level_mm: float                       # Z of the pivot point
    plane_origin: Tuple[float, float, float]
    plane_normal: Tuple[float, float, float]
    slice_result: 'rps.SliceResult'
    previous_layer_id: Optional[str]
    geometric_status: str = NOT_VALIDATED
    warning_flags: List[str] = field(default_factory=list)
    manufacturability_status: str = NOT_EVALUATED
    compute_ms: float = 0.0
    cache_hit: bool = False

    @property
    def contour_count(self) -> int:
        return self.slice_result.contour_count

    @property
    def contour_length_mm(self) -> float:
        return self.slice_result.total_length_mm

    @property
    def contour_area_mm2(self) -> Optional[float]:
        """Net section area (outer − holes); None when an open chain makes it undefined."""
        r = self.slice_result
        if r.open_chains:
            return None
        return float(sum(abs(c.area_mm2) * (1 if c.nesting_depth % 2 == 0 else -1)
                         for c in r.contours if c.closed))

    @property
    def slice_status(self) -> str:
        return self.slice_result.status

    def points(self) -> np.ndarray:
        cs = self.slice_result.contours
        return np.vstack([c.points for c in cs]) if cs else np.zeros((0, 3))

    def approx_bytes(self) -> int:
        return int(sum(c.points.nbytes + c.points_2d.nbytes for c in self.slice_result.contours))

    def to_json(self, contours=True, decimals=4) -> dict:
        r = self.slice_result
        area = self.contour_area_mm2
        out = {'layer_id': self.layer_id, 'sequence_id': self.sequence_id, 'index': self.index,
               'plane_id': self.plane_id, 'direction_id': self.direction_id,
               'azimuth_deg': self.azimuth_deg, 'tilt_deg': self.tilt_deg,
               'z_level_mm': round(self.z_level_mm, 9),
               'plane_origin': [round(x, 9) for x in self.plane_origin],
               'plane_normal': [round(x, 12) for x in self.plane_normal],
               'contour_count': self.contour_count,
               'open_chains': r.open_chains,
               'contour_length_mm': round(self.contour_length_mm, 6),
               'contour_area_mm2': None if area is None else round(area, 6),
               'previous_layer_id': self.previous_layer_id,
               'slice_status': r.status, 'geometric_status': self.geometric_status,
               'warning_flags': list(self.warning_flags),
               'slice_warnings': list(r.warnings),
               'manufacturability_status': self.manufacturability_status}
        if contours:
            out['contours'] = [{'closed': c.closed, 'nesting_depth': c.nesting_depth,
                                'length_mm': round(c.length_mm, 6),
                                'area_mm2': round(c.area_mm2, 6),
                                'xyz': np.round(c.points, decimals).tolist()}
                               for c in r.contours]
        return out


@dataclass
class LayerPair:
    lower_index: int
    upper_index: int
    lower_id: str
    upper_id: str
    status: str
    flags: List[str]
    min_distance_mm: Optional[float]
    max_distance_mm: Optional[float]
    distance_sign: str                      # POSITIVE / NEGATIVE / MIXED / ZERO / NONE
    parallel: bool
    line_point: Optional[Tuple[float, float, float]]
    line_direction: Optional[Tuple[float, float, float]]
    line_in_bbox: bool
    line_bbox_segment: Optional[Tuple[Tuple[float, ...], Tuple[float, ...]]]
    line_crosses_section: bool
    contour_count_change: int
    splits: int
    merges: int
    appeared: int
    vanished: int
    delta_tilt_deg: float
    delta_azimuth_deg: float
    normal_angle_deg: float

    def to_json(self) -> dict:
        d = asdict(self)
        for k in ('min_distance_mm', 'max_distance_mm'):
            if d[k] is not None:
                d[k] = round(d[k], 9)
        for k in ('delta_tilt_deg', 'delta_azimuth_deg', 'normal_angle_deg'):
            d[k] = round(d[k], 9)
        if d['line_point'] is not None:
            d['line_point'] = [round(x, 6) for x in d['line_point']]
            d['line_direction'] = [round(x, 12) for x in d['line_direction']]
        if d['line_bbox_segment'] is not None:
            d['line_bbox_segment'] = [[round(x, 6) for x in p] for p in d['line_bbox_segment']]
        return d


@dataclass
class LayerSequence:
    sequence_id: str
    model_id: str
    params: SequenceParams
    max_tilt_deg: float
    bounds: np.ndarray
    layers: List[Layer] = field(default_factory=list)
    pairs: List[LayerPair] = field(default_factory=list)
    nonadjacent_violations: List[Tuple[int, int, float]] = field(default_factory=list)
    nonadjacent_checked: int = 0
    complete: bool = False
    cancelled: bool = False
    generation_s: float = 0.0
    validation_s: float = 0.0
    slice_calls: int = 0
    cache_hits: int = 0

    def __len__(self):
        return len(self.layers)

    def layer(self, i) -> Layer:
        return self.layers[i]

    def pair_counts(self) -> dict:
        c = {PAIR_VALID: 0, GEOMETRY_INVALID: 0, UNRESOLVED: 0}
        for p in self.pairs:
            c[p.status] += 1
        return c

    def layer_counts(self) -> dict:
        c = {GEOMETRY_OK: 0, GEOMETRY_INVALID: 0, UNRESOLVED: 0, NOT_VALIDATED: 0}
        for l in self.layers:
            c[l.geometric_status] += 1
        return c

    def status(self) -> str:
        """Sequence-level geometric verdict (never a manufacturability claim)."""
        if not self.layers:
            return UNRESOLVED
        pc, lc = self.pair_counts(), self.layer_counts()
        if pc[GEOMETRY_INVALID] or lc[GEOMETRY_INVALID] or self.nonadjacent_violations:
            return GEOMETRY_INVALID
        if pc[UNRESOLVED] or lc[UNRESOLVED] or lc[NOT_VALIDATED] or not self.complete:
            return UNRESOLVED
        return GEOMETRY_OK

    def approx_bytes(self) -> int:
        return sum(l.approx_bytes() for l in self.layers)

    def summary(self) -> dict:
        def stats(vals):
            vals = [v for v in vals if v is not None]
            if not vals:
                return None
            return {'min': round(min(vals), 6), 'max': round(max(vals), 6),
                    'mean': round(float(np.mean(vals)), 6)}
        pairs = self.pairs
        return {
            'sequence_id': self.sequence_id, 'model_id': self.model_id,
            'mode': self.params.mode, 'params': self.params.to_json(),
            'max_tilt_deg': self.max_tilt_deg, 'complete': self.complete,
            'cancelled': self.cancelled, 'layer_count': len(self.layers),
            'pair_count': len(pairs), 'pairs': self.pair_counts(),
            'layers': self.layer_counts(),
            'slice_status_counts': {s: sum(1 for l in self.layers if l.slice_status == s)
                                    for s in rps.STATUSES},
            'nonadjacent_pairs_checked': self.nonadjacent_checked,
            'nonadjacent_violations': len(self.nonadjacent_violations),
            'sequence_status': self.status(),
            'manufacturability_status': NOT_EVALUATED,
            'contour_length_mm': stats([l.contour_length_mm for l in self.layers]),
            'contour_area_mm2': stats([l.contour_area_mm2 for l in self.layers]),
            'contour_count': stats([float(l.contour_count) for l in self.layers]),
            'layer_distance_mm': {
                'min': None if not any(p.min_distance_mm is not None for p in pairs) else
                round(min(p.min_distance_mm for p in pairs if p.min_distance_mm is not None), 6),
                'max': None if not any(p.max_distance_mm is not None for p in pairs) else
                round(max(p.max_distance_mm for p in pairs if p.max_distance_mm is not None), 6)},
            'orientation_change': {
                'max_delta_tilt_deg': round(max((abs(p.delta_tilt_deg) for p in pairs),
                                                default=0.0), 6),
                'max_delta_azimuth_deg': round(max((abs(p.delta_azimuth_deg) for p in pairs),
                                                   default=0.0), 6),
                'max_normal_angle_deg': round(max((p.normal_angle_deg for p in pairs),
                                                  default=0.0), 6),
                'total_normal_angle_deg': round(sum(p.normal_angle_deg for p in pairs), 6)},
            'contour_events': {k: sum(getattr(p, k) for p in pairs)
                               for k in ('splits', 'merges', 'appeared', 'vanished')},
            'generation_s': round(self.generation_s, 6),
            'validation_s': round(self.validation_s, 6),
            'slice_calls': self.slice_calls, 'cache_hits': self.cache_hits,
            'approx_section_bytes': self.approx_bytes()}

    def to_json(self, contours=True) -> dict:
        return {**self.summary(),
                'bounds_mm': np.round(self.bounds, 6).tolist(),
                'layer_records': [l.to_json(contours=contours) for l in self.layers],
                'pair_records': [p.to_json() for p in self.pairs],
                'nonadjacent_violation_records': [
                    {'lower_index': a, 'upper_index': b, 'min_distance_mm': round(d, 9)}
                    for a, b, d in self.nonadjacent_violations[:500]]}

    METRIC_COLUMNS = ('sequence_id', 'mode', 'layer_id', 'index', 'plane_id', 'direction_id',
                      'azimuth_deg', 'tilt_deg', 'z_level_mm', 'slice_status',
                      'geometric_status', 'contour_count', 'open_chains',
                      'contour_length_mm', 'contour_area_mm2', 'pair_status_to_previous',
                      'min_distance_to_previous_mm', 'max_distance_to_previous_mm',
                      'delta_tilt_deg', 'delta_azimuth_deg', 'normal_angle_deg',
                      'contour_count_change', 'splits', 'merges', 'warning_flags',
                      'manufacturability_status', 'compute_ms', 'cache_hit')

    def metric_rows(self) -> List[dict]:
        rows = []
        prev_pair = {p.upper_index: p for p in self.pairs}
        for l in self.layers:
            p = prev_pair.get(l.index)
            area = l.contour_area_mm2
            rows.append({
                'sequence_id': self.sequence_id, 'mode': self.params.mode,
                'layer_id': l.layer_id, 'index': l.index, 'plane_id': l.plane_id,
                'direction_id': l.direction_id, 'azimuth_deg': l.azimuth_deg,
                'tilt_deg': l.tilt_deg, 'z_level_mm': round(l.z_level_mm, 6),
                'slice_status': l.slice_status, 'geometric_status': l.geometric_status,
                'contour_count': l.contour_count, 'open_chains': l.slice_result.open_chains,
                'contour_length_mm': round(l.contour_length_mm, 6),
                'contour_area_mm2': '' if area is None else round(area, 6),
                'pair_status_to_previous': p.status if p else '',
                'min_distance_to_previous_mm': '' if not p or p.min_distance_mm is None
                else round(p.min_distance_mm, 6),
                'max_distance_to_previous_mm': '' if not p or p.max_distance_mm is None
                else round(p.max_distance_mm, 6),
                'delta_tilt_deg': round(p.delta_tilt_deg, 6) if p else '',
                'delta_azimuth_deg': round(p.delta_azimuth_deg, 6) if p else '',
                'normal_angle_deg': round(p.normal_angle_deg, 6) if p else '',
                'contour_count_change': p.contour_count_change if p else '',
                'splits': p.splits if p else '', 'merges': p.merges if p else '',
                'warning_flags': '|'.join(l.warning_flags),
                'manufacturability_status': l.manufacturability_status,
                'compute_ms': round(l.compute_ms, 3), 'cache_hit': l.cache_hit})
        return rows


def sequence_id_for(model_id, params: SequenceParams, max_tilt_deg) -> str:
    key = json.dumps({'model': model_id, 'params': params.canonical(),
                      'max_tilt_deg': round(float(max_tilt_deg), 9)}, sort_keys=True)
    return 'seq-' + hashlib.sha1(key.encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# Builder (incremental, cancellable)
# ---------------------------------------------------------------------------

class LayerSequenceBuilder:
    """Computes the layers one by one (``step``) so a GUI can interleave events."""

    def __init__(self, mesh_data: 'rps.MeshData', model_id: str, params: SequenceParams, *,
                 max_tilt_deg=rps.DEFAULT_MAX_TILT_DEG, cache: Optional[SliceCache] = None):
        if not isinstance(mesh_data, rps.MeshData):
            mesh_data = rps.prepare_mesh(mesh_data)
        self.md = mesh_data
        self.model_id = model_id or 'mdl-unnamed'
        self.params = params
        self.max_tilt_deg = float(max_tilt_deg)
        self.cache = cache
        self.sequence = LayerSequence(sequence_id_for(self.model_id, params, max_tilt_deg),
                                      self.model_id, params, self.max_tilt_deg,
                                      np.array(mesh_data.bounds, dtype=float))
        self._pivot = np.array([*mesh_data.pivot_xy, 0.0])
        self._tol = rps._REL_TOL * max(mesh_data.diagonal, 1.0)
        self._z = None
        self._t0 = None
        self.done = False

    @property
    def limit(self) -> int:
        return min(self.params.max_layers or HARD_LAYER_CAP, HARD_LAYER_CAP)

    def cancel(self):
        if not self.done:
            self.sequence.cancelled = True
            self.done = True

    def _normal(self, direction, tilt):
        phi, t = math.radians(rps.direction_azimuth(direction)), math.radians(tilt)
        return np.array([math.sin(t) * math.cos(phi), math.sin(t) * math.sin(phi), math.cos(t)])

    def step(self, n=1) -> bool:
        """Compute up to ``n`` more layers; returns False when generation has ended."""
        if self.done:
            return False
        if self._t0 is None:
            self._t0 = time.perf_counter()
        seq, md = self.sequence, self.md
        for _ in range(int(n)):
            k = len(seq.layers)
            if k >= self.limit:
                self._finish(complete=True)
                return False
            direction, tilt = orientation_for_layer(self.params, k)
            nrm = self._normal(direction, tilt)
            if self._z is None:                       # first plane: step above the lowest vertex
                s_min = float(np.min((md.vertices - self._pivot) @ nrm))
                self._z = (s_min + self.params.step_mm) / nrm[2]
            else:
                pd, pt = orientation_for_layer(self.params, k - 1)
                self._z += self.params.step_mm / self._normal(pd, pt)[2]
            origin = self._pivot + np.array([0.0, 0.0, self._z])
            if float(np.max((md.vertices - origin) @ nrm)) <= self._tol:
                self._finish(complete=True)            # nothing of the model above this plane
                return False
            t_start = time.perf_counter()
            key = None
            result = None
            if self.cache is not None:
                key = SliceCache.key(self.model_id, direction, tilt, self._z, self.max_tilt_deg)
                result = self.cache.get(key)
            hit = result is not None
            if result is None:
                plane = rps.ReferencePlane.make(direction, tilt, self._z, md.pivot_xy)
                result = rps.slice_mesh(md, plane, max_tilt_deg=self.max_tilt_deg)
                seq.slice_calls += 1
                if self.cache is not None:
                    self.cache.put(key, result)
            else:
                seq.cache_hits += 1
            plane = result.plane
            seq.layers.append(Layer(
                layer_id=f'{seq.sequence_id}-L{k:04d}', sequence_id=seq.sequence_id, index=k,
                plane_id=plane.plane_index, direction_id=plane.direction_index,
                azimuth_deg=plane.azimuth_deg, tilt_deg=plane.tilt_deg,
                z_level_mm=plane.z_level_mm, plane_origin=tuple(plane.origin),
                plane_normal=tuple(plane.normal), slice_result=result,
                previous_layer_id=seq.layers[-1].layer_id if seq.layers else None,
                compute_ms=(time.perf_counter() - t_start) * 1e3, cache_hit=hit))
        return True

    def _finish(self, complete):
        self.sequence.complete = bool(complete) and not self.sequence.cancelled
        self.done = True

    def finish(self) -> LayerSequence:
        """Run to the end (if not cancelled), validate and return the sequence."""
        while self.step(64):
            pass
        seq = self.sequence
        seq.generation_s = time.perf_counter() - self._t0 if self._t0 is not None else 0.0
        validate_sequence(seq, self.md)
        return seq


def generate_sequence(mesh_data, model_id, params: SequenceParams, *,
                      max_tilt_deg=rps.DEFAULT_MAX_TILT_DEG, cache=None) -> LayerSequence:
    return LayerSequenceBuilder(mesh_data, model_id, params, max_tilt_deg=max_tilt_deg,
                                cache=cache).finish()


# ---------------------------------------------------------------------------
# Geometry helpers (numpy only)
# ---------------------------------------------------------------------------

def _hull_indices(p2):
    """Indices of the 2D convex hull (monotone chain); all points if fewer than 3."""
    n = len(p2)
    if n < 3:
        return np.arange(n)
    order = np.lexsort((p2[:, 1], p2[:, 0]))

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for i in order:
        while len(lower) >= 2 and cross(p2[lower[-2]], p2[lower[-1]], p2[i]) <= 0:
            lower.pop()
        lower.append(i)
    for i in order[::-1]:
        while len(upper) >= 2 and cross(p2[upper[-2]], p2[upper[-1]], p2[i]) <= 0:
            upper.pop()
        upper.append(i)
    return np.array(sorted(set(lower[:-1] + upper[:-1])))


def _points_in_polygon(pts, poly, chunk=512):
    """Even-odd test of many 2D points against one polygon (vectorised, chunked)."""
    out = np.zeros(len(pts), dtype=bool)
    xi, yi = poly[:, 0][None, :], poly[:, 1][None, :]
    xj, yj = np.roll(poly[:, 0], 1)[None, :], np.roll(poly[:, 1], 1)[None, :]
    for s in range(0, len(pts), chunk):
        x = pts[s:s + chunk, 0][:, None]
        y = pts[s:s + chunk, 1][:, None]
        crossing = (yi > y) != (yj > y)
        with np.errstate(divide='ignore', invalid='ignore'):
            xt = (xj - xi) * (y - yi) / (yj - yi) + xi
        out[s:s + chunk] = (np.count_nonzero(crossing & (x < xt), axis=1) % 2) == 1
    return out


def _edges_cross(a, b, chunk=256):
    """True if a proper crossing exists between the edges of closed polygons a and b."""
    b0, b1 = b[None, :, :], np.roll(b, -1, axis=0)[None, :, :]

    def orient(p, q, r):
        return (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - \
            (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])
    a_next = np.roll(a, -1, axis=0)
    for s in range(0, len(a), chunk):
        a0, a1 = a[s:s + chunk, None, :], a_next[s:s + chunk, None, :]
        o1, o2 = orient(a0, a1, b0), orient(a0, a1, b1)
        o3, o4 = orient(b0, b1, a0), orient(b0, b1, a1)
        if np.any((o1 * o2 < 0) & (o3 * o4 < 0)):
            return True
    return False


def _polygons_overlap(a, b) -> bool:
    if (a[:, 0].max() < b[:, 0].min() or b[:, 0].max() < a[:, 0].min() or
            a[:, 1].max() < b[:, 1].min() or b[:, 1].max() < a[:, 1].min()):
        return False
    if _points_in_polygon(a[:1], b)[0] or _points_in_polygon(b[:1], a)[0]:
        return True
    return _edges_cross(a, b) or bool(_points_in_polygon(a, b).any()) or \
        bool(_points_in_polygon(b, a).any())


def _outer_contours(layer: Layer):
    return [c for c in layer.slice_result.contours if c.closed and c.nesting_depth % 2 == 0]


def _contour_events(lower: Layer, upper: Layer):
    """Match outer section regions of the upper layer (projected orthogonally onto the
    lower plane) with those of the lower layer: splits, merges, appearances, vanishes."""
    lo = _outer_contours(lower)
    up = _outer_contours(upper)
    plane = lower.slice_result.plane
    lo2 = [c.points_2d for c in lo]
    up2 = [plane.to_plane_coords(c.points) for c in up]
    links = [(i, j) for i, a in enumerate(lo2) for j, b in enumerate(up2)
             if _polygons_overlap(a, b)]
    per_lo = [sum(1 for i, _ in links if i == k) for k in range(len(lo2))]
    per_up = [sum(1 for _, j in links if j == k) for k in range(len(up2))]
    return {'splits': sum(1 for n in per_lo if n >= 2),
            'merges': sum(1 for n in per_up if n >= 2),
            'appeared': sum(1 for n in per_up if n == 0),
            'vanished': sum(1 for n in per_lo if n == 0)}


def _plane_line(o1, n1, o2, n2):
    d = np.cross(n1, n2)
    nd = float(np.linalg.norm(d))
    if nd < _PARALLEL_EPS:
        return None, None
    d = d / nd
    A = np.vstack([n1, n2, d])
    b = np.array([n1 @ o1, n2 @ o2, 0.0])
    return np.linalg.solve(A, b), d


def _clip_line_to_box(p, d, lo, hi):
    t0, t1 = -np.inf, np.inf
    for i in range(3):
        if abs(d[i]) < 1e-15:
            if p[i] < lo[i] or p[i] > hi[i]:
                return None
            continue
        a, b = (lo[i] - p[i]) / d[i], (hi[i] - p[i]) / d[i]
        t0, t1 = max(t0, min(a, b)), min(t1, max(a, b))
    if t0 > t1:
        return None
    return tuple(map(float, p + t0 * d)), tuple(map(float, p + t1 * d))


def _wrap180(a):
    return (a + 180.0) % 360.0 - 180.0


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _analyse_pair(lower: Layer, upper: Layer, bounds, tol) -> LayerPair:
    o1, n1 = np.asarray(lower.plane_origin), np.asarray(lower.plane_normal)
    o2, n2 = np.asarray(upper.plane_origin), np.asarray(upper.plane_normal)
    flags = []
    deltas = []
    crosses_section = False
    for layer, o, n, sign in ((lower, o2, n2, -1.0), (upper, o1, n1, 1.0)):
        for c in layer.slice_result.contours:
            dc = sign * ((c.points - o) @ n)
            deltas.append(dc)
            if c.closed and c.nesting_depth % 2 == 0 and dc.min() < -tol and dc.max() > tol:
                crosses_section = True
    lp, ld = _plane_line(o1, n1, o2, n2)
    parallel = lp is None
    seg = None if parallel else _clip_line_to_box(lp, ld, bounds[0], bounds[1])
    lower_r, upper_r = lower.slice_result, upper.slice_result
    if lower_r.empty:
        flags.append('LOWER_EMPTY')
    if upper_r.empty:
        flags.append('UPPER_EMPTY')
    degenerate = lower_r.status == rps.DEGENERATE_SLICE or upper_r.status == rps.DEGENERATE_SLICE
    if lower_r.status == rps.DEGENERATE_SLICE:
        flags.append('LOWER_DEGENERATE')
    if upper_r.status == rps.DEGENERATE_SLICE:
        flags.append('UPPER_DEGENERATE')
    if deltas:
        allv = np.concatenate(deltas)
        dmin, dmax = float(allv.min()), float(allv.max())
        sign = ('POSITIVE' if dmin > tol else 'NEGATIVE' if dmax < -tol else
                'MIXED' if dmin < -tol and dmax > tol else 'ZERO')
    else:
        dmin = dmax = None
        sign = 'NONE'
    if parallel:
        flags.append('PLANES_PARALLEL')
    elif crosses_section:
        flags.append('PLANES_CROSS_THROUGH_SECTION')
    else:
        flags.append('PLANES_CROSS_OUTSIDE_SECTIONS')       # not an error by itself
    if dmin is None:
        status = UNRESOLVED
        flags.append('BOTH_EMPTY')
    elif dmin < -tol:
        status = GEOMETRY_INVALID
        flags.append('ORDER_REVERSED' if dmax < -tol else 'LOCAL_DISTANCE_NEGATIVE')
    elif degenerate:
        status = UNRESOLVED
    elif dmin <= tol:
        status = UNRESOLVED
        flags.append('ZERO_LOCAL_DISTANCE')
    else:
        status = PAIR_VALID
    ev = _contour_events(lower, upper)
    change = upper.contour_count - lower.contour_count
    if change:
        flags.append('CONTOUR_COUNT_CHANGED')
    for k, f in (('splits', 'CONTOUR_SPLIT'), ('merges', 'CONTOUR_MERGE'),
                 ('appeared', 'CONTOUR_APPEARED'), ('vanished', 'CONTOUR_VANISHED')):
        if ev[k]:
            flags.append(f)
    cosang = float(np.clip(n1 @ n2, -1.0, 1.0))
    return LayerPair(
        lower.index, upper.index, lower.layer_id, upper.layer_id, status, flags, dmin, dmax,
        sign, parallel, None if parallel else tuple(map(float, lp)),
        None if parallel else tuple(map(float, ld)), seg is not None, seg, crosses_section,
        change, ev['splits'], ev['merges'], ev['appeared'], ev['vanished'],
        upper.tilt_deg - lower.tilt_deg, _wrap180(upper.azimuth_deg - lower.azimuth_deg),
        math.degrees(math.acos(cosang)))


def validate_sequence(seq: LayerSequence, md: 'rps.MeshData' = None) -> LayerSequence:
    t0 = time.perf_counter()
    bounds = seq.bounds
    tol = rps._REL_TOL * max(float(np.linalg.norm(bounds[1] - bounds[0])), 1.0)
    layers = seq.layers
    seq.pairs = [_analyse_pair(a, b, bounds, tol) for a, b in zip(layers, layers[1:])]
    # non-adjacent check: section k against every plane j ≥ k + 2 (both directions)
    L = len(layers)
    seq.nonadjacent_violations = []
    seq.nonadjacent_checked = max(0, (L - 1) * (L - 2) // 2)
    if L > 2:
        O = np.array([l.plane_origin for l in layers])
        N = np.array([l.plane_normal for l in layers])
        off = np.einsum('ij,ij->i', O, N)
        hulls = []
        for l in layers:
            pts = l.points()
            if len(pts):
                p2 = l.slice_result.plane.to_plane_coords(pts)
                pts = pts[_hull_indices(p2)]
            hulls.append(pts)
        S = [h @ N.T - off if len(h) else None for h in hulls]   # (P_k, L) signed distances
        worst = {}
        for k in range(L):
            if S[k] is None:
                continue
            col_min = S[k].min(axis=0)
            col_max = S[k].max(axis=0)
            for j in range(L):
                if abs(j - k) < 2:
                    continue
                # later plane j must lie above section k (dist < 0); earlier plane below
                bad = col_max[j] if j > k else -col_min[j]
                if bad > tol:
                    a, b = (k, j) if k < j else (j, k)
                    worst[(a, b)] = min(worst.get((a, b), 0.0), -float(bad))
        seq.nonadjacent_violations = sorted((a, b, d) for (a, b), d in worst.items())
    # layer status
    by_layer = {l.index: [] for l in layers}
    for p in seq.pairs:
        by_layer[p.lower_index].append(p)
        by_layer[p.upper_index].append(p)
    crossing = {}
    for a, b, _ in seq.nonadjacent_violations:
        crossing.setdefault(a, set()).add(b)
        crossing.setdefault(b, set()).add(a)
    for l in layers:
        flags = []
        r = l.slice_result
        if r.empty:
            flags.append('EMPTY_SLICE')
        if r.status == rps.DEGENERATE_SLICE:
            flags.append('DEGENERATE_SLICE')
        if l.tilt_deg > seq.max_tilt_deg + 1e-9:
            flags.append('TILT_ABOVE_PROFILE_MAX')
        ps = by_layer[l.index]
        if any(p.status == GEOMETRY_INVALID for p in ps):
            flags.append('ADJACENT_PAIR_INVALID')
        if any(p.status == UNRESOLVED for p in ps):
            flags.append('ADJACENT_PAIR_UNRESOLVED')
        if l.index in crossing:
            flags.append('NONADJACENT_CROSSING')
        if 'TILT_ABOVE_PROFILE_MAX' in flags or 'ADJACENT_PAIR_INVALID' in flags or \
                'NONADJACENT_CROSSING' in flags:
            status = GEOMETRY_INVALID
        elif flags:
            status = UNRESOLVED
        else:
            status = GEOMETRY_OK
        l.geometric_status = status
        l.warning_flags = flags
    seq.validation_s = time.perf_counter() - t0
    return seq


# ---------------------------------------------------------------------------
# Output records
# ---------------------------------------------------------------------------

def validation_record(seq: LayerSequence) -> dict:
    """Validation result of one sequence (pairs, non-adjacent crossings, layer states)."""
    return {'sequence_id': seq.sequence_id, 'model_id': seq.model_id,
            'mode': seq.params.mode, 'summary': seq.summary(),
            'pairs': [p.to_json() for p in seq.pairs],
            'nonadjacent_violations': [
                {'lower_index': a, 'upper_index': b, 'min_distance_mm': round(d, 9)}
                for a, b, d in seq.nonadjacent_violations[:500]],
            'nonadjacent_violations_total': len(seq.nonadjacent_violations),
            'layers': [{'layer_id': l.layer_id, 'index': l.index,
                        'slice_status': l.slice_status,
                        'geometric_status': l.geometric_status,
                        'warning_flags': list(l.warning_flags),
                        'manufacturability_status': l.manufacturability_status}
                       for l in seq.layers],
            'rules': {
                'local_distance': 'δ(p) = −dist_upper(p) az alsó metszeten, δ(q) = '
                                  'dist_lower(q) a felső metszeten; szélsőérték a '
                                  'kontúrcsúcsokon (affin függvény) – pontos, nem mintavétel',
                'VALID': 'δ > 0 mindkét metszeten',
                'GEOMETRY_INVALID': 'δ < 0 valódi metszeti anyagon (kereszteződés / fordított '
                                    'sorrend), vagy nem szomszédos rétegek kereszteződése',
                'UNRESOLVED': 'δ ≈ 0, degenerált vagy üres metszet – nem igazolható',
                'outside_crossing': 'a végtelen síkok metszeten kívüli kereszteződése '
                                    'önmagában nem hiba (PLANES_CROSS_OUTSIDE_SECTIONS)',
                'manufacturability': NOT_EVALUATED}}


def write_metrics_csv(rows, path):
    import csv
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=list(LayerSequence.METRIC_COLUMNS))
        w.writeheader()
        for r in rows:
            w.writerow(r)
