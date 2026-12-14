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
                  (``orientation_for_layer``, or ``ModelRamp`` for the preset 'model':
                  only as much tilt per layer as the width of the model and the step
                  allow); a schedule is never claimed optimal.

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
import math
import struct
import time
from typing import List, Optional, Tuple

import numpy as np

from core import mesh_identity
from . import reference_plane_slicing as rps
from . import section_corrections as sc

S0_PLANAR_XY = 'S0_PLANAR_XY'
S1_FIXED_TILT = 'S1_FIXED_TILT'
S2_VARIABLE_TILT = 'S2_VARIABLE_TILT'
MODES = (S0_PLANAR_XY, S1_FIXED_TILT, S2_VARIABLE_TILT)
S2_PRESETS = ('ramp', 'crossing', 'model')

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
    s2_min_gap_ratio: float = 0.5          # S2 model: thinnest place of a layer / step
    corrections: sc.SectionCorrections = field(default_factory=sc.SectionCorrections)  # off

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
        if not 0.0 < self.s2_min_gap_ratio < 1.0:
            raise ValueError('S2: a legvékonyabb réteg aránya legyen 0 és 1 között')
        if self.max_layers < 0:
            raise ValueError('max_layers ≥ 0')
        if not isinstance(self.corrections, sc.SectionCorrections):
            raise ValueError('corrections: SectionCorrections kell')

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
            elif self.s2_preset == 'model':
                d.update(s2_min_gap_ratio=round(float(self.s2_min_gap_ratio), 9),
                         s2_azimuth_hold_layers=int(self.s2_azimuth_hold_layers))
        if self.corrections.enabled:
            d['section_corrections'] = self.corrections.canonical()
        return d

    def to_json(self) -> dict:
        return {**self.canonical(), 'extrusion': self.extrusion.to_json(),
                'step_meaning': 'vizualizációs metszetköz a síknormális mentén, '
                                'nem gyártási rétegvastagság'}


def orientation_for_layer(params: SequenceParams, k: int) -> Tuple[int, float]:
    """(direction index 1…72, tilt °) of layer k – deterministic, never 'optimal'."""
    if params.mode == S2_VARIABLE_TILT and params.s2_preset == 'model':
        raise ValueError('a modellhez igazított rámpa a modelltől is függ (ModelRamp)')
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


class ModelRamp:
    """S2 preset 'model': 0 → target tilt, as fast as the layers of THIS model allow.

    Plane k rises by g_k = tan t_k · (cos φ_k, sin φ_k) per mm against XY, seen from the pivot,
    and the next pivot is step / cos t_k higher. At the XY offset r from the pivot the next
    plane is therefore step / cos t_k − (g_{k+1} − g_k) · r above plane k. The change is
    limited so that this is between ``s2_min_gap_ratio`` and 2 − ``s2_min_gap_ratio`` times
    step / cos t_k for every vertex of the model. So no two planes cross over the model,
    neighbours or not (the distances add up).

    At the target tilt the direction turns by 5° every ``s2_azimuth_hold_layers`` layers if
    such a turn is within the limit; otherwise it stays.
    """

    def __init__(self, params: SequenceParams, mesh_data):
        self.params = params
        self._xy = mesh_data.vertices[:, :2] - np.asarray(mesh_data.pivot_xy)
        self._schedule = [(int(params.direction_index), 0.0)]
        self._held = 0                       # layers since the last change of the direction
        self._reaches = {}
        self._turn = None                    # the next direction, None = not decided yet

    @staticmethod
    def _heading(direction):
        phi = math.radians(rps.direction_azimuth(direction))
        return np.array([math.cos(phi), math.sin(phi)])

    def _reach(self, vector):
        """max |r · vector| over the model."""
        key = tuple(vector.tolist())
        if key not in self._reaches:
            self._reaches[key] = float(np.abs(self._xy @ vector).max())
        return self._reaches[key]

    def _allowed(self, tilt):
        return ((1.0 - self.params.s2_min_gap_ratio) * self.params.step_mm
                / math.cos(math.radians(tilt)))

    def next_tilt(self, direction, tilt) -> float:
        """The largest tilt the layer after one of this tilt may have, up to the target."""
        target = float(self.params.tilt_deg)
        reach = self._reach(self._heading(direction))
        if reach <= 0.0:
            return target
        steeper = math.degrees(math.atan(math.tan(math.radians(tilt))
                                         + self._allowed(tilt) / reach))
        return max(tilt, min(target, math.floor(steeper * 1e6) / 1e6))

    @property
    def tilt_rate_deg(self) -> float:
        """Tilt of the first layer that is not horizontal: about the change per layer."""
        return self.next_tilt(int(self.params.direction_index), 0.0)

    def _next_direction(self, direction, tilt):
        following = direction % rps.DIRECTION_COUNT + 1
        change = math.tan(math.radians(tilt)) * (self._heading(following)
                                                 - self._heading(direction))
        return following if self._reach(change) <= self._allowed(tilt) else direction

    def _append(self):
        direction, tilt = self._schedule[-1]
        target = float(self.params.tilt_deg)
        if tilt < target:
            self._schedule.append((direction, self.next_tilt(direction, tilt)))
            return
        self._held += 1
        if target > 0.0 and self._held >= int(self.params.s2_azimuth_hold_layers):
            if self._turn is None:
                self._turn = self._next_direction(direction, tilt)
            if self._turn != direction:
                direction, self._turn, self._held = self._turn, None, 0
        self._schedule.append((direction, tilt))

    def __call__(self, k) -> Tuple[int, float]:
        while len(self._schedule) <= k:
            self._append()
        return self._schedule[k]


# ---------------------------------------------------------------------------
# Section cache
# ---------------------------------------------------------------------------

# TASK-MATH-04. Schema V1 was the rounded tuple (model id, direction, round(tilt, 9),
# round(z, 9), round(max tilt, 9)); it gave one key to different planes. V2 keys the
# exact inputs of ``rps.slice_mesh``.
SLICE_CACHE_SCHEMA = 'FIVEAXIS_SLICE_CACHE_V2'
_PLANE_VECTORS = ('origin', 'normal', 'u', 'v')
_DIRECTION = struct.Struct('<q')
_PLANE_FLOATS = struct.Struct('<14d')       # tilt, z, origin, normal, u, v
_CONTEXT_FLOATS = struct.Struct('<2d')      # max tilt, relative distance tolerance
_CONTOUR_META = struct.Struct('<?ddq')      # closed, length, area, nesting depth


class UncacheableSliceInput(ValueError):
    """A slice input has no exact cache identity (NaN, ±inf, inexact or malformed)."""


def _exact_float(value, name):
    """``value`` as a finite float64 without any rounding, else UncacheableSliceInput."""
    if type(value) is float or type(value) is np.float64:            # fast path
        if value - value == 0.0:                                     # finite
            return value
        raise UncacheableSliceInput(f'{name}: not a finite float64 ({value!r})')
    if isinstance(value, (bool, np.bool_)):
        raise UncacheableSliceInput(f'{name}: not a real number')
    try:
        binary64 = float(value)
    except (TypeError, ValueError) as exc:
        raise UncacheableSliceInput(f'{name}: not a real number') from exc
    if not math.isfinite(binary64) or binary64 != value:
        raise UncacheableSliceInput(f'{name}: not a finite exact float64 ({value!r})')
    return binary64


def _plane_bits(plane) -> bytes:
    """Every field of the ReferencePlane passed to ``slice_mesh`` as raw IEEE-754 bits.

    Little-endian int64 direction and 14 little-endian float64 values (the ``<f8``
    convention of the TASK-MATH-03 mesh hash): lossless, −0.0 ≠ 0.0. The plane object
    is part of the cached result (direction, tilt, Z, origin and the in-plane basis
    u, v fix contour coordinates and orientation), so planes that describe the same
    point set but differ in any field get different keys.
    """
    if not isinstance(plane, rps.ReferencePlane):
        raise UncacheableSliceInput('a SliceCache key needs a ReferencePlane')
    direction = plane.direction_index
    if isinstance(direction, (bool, np.bool_)) or not isinstance(direction, (int, np.integer)):
        raise UncacheableSliceInput('direction_index must be an integer')
    values = [_exact_float(plane.tilt_deg, 'tilt_deg'),
              _exact_float(plane.z_level_mm, 'z_level_mm')]
    for name in _PLANE_VECTORS:
        vec = tuple(getattr(plane, name))
        if len(vec) != 3:
            raise UncacheableSliceInput(f'{name} must have three components')
        values.extend(_exact_float(x, name) for x in vec)
    return _DIRECTION.pack(int(direction)) + _PLANE_FLOATS.pack(*values)


@dataclass(frozen=True)
class SliceCacheKey:
    """Exact identity of one ``rps.slice_mesh(mesh, plane, max_tilt_deg=…)`` call.

    ``payload`` = ASCII schema, NUL, ASCII algorithm version, NUL, mesh SHA-256 (hex),
    NUL, ``_plane_bits(plane)``, ``<f8`` max tilt, ``<f8`` relative tolerance. The
    variable-length fields never contain NUL and the tail has a fixed size, so the
    encoding is injective; key equality compares the whole payload.
    """
    digest: str                         # 'slk-' + SHA-256(payload)
    payload: bytes
    mesh_sha256: str                    # TASK-MATH-03 representation hash
    algorithm: str
    schema: str = SLICE_CACHE_SCHEMA


def slice_cache_key(mesh_sha256, plane, max_tilt_deg) -> SliceCacheKey:
    """Deterministic exact key; raises UncacheableSliceInput for non-finite input.

    Contents: cache schema, slice algorithm version, the TASK-MATH-03 mesh
    representation hash, every ReferencePlane field as an exact float64, the max tilt
    (it decides ``usable`` and a warning) and the relative distance tolerance. Model
    labels, sequence ids and display settings are not slice inputs and are excluded.
    """
    if not mesh_identity.is_sha256(mesh_sha256):
        raise UncacheableSliceInput('a SliceCache key needs a complete mesh SHA-256')
    algorithm = rps.SLICE_ALGORITHM_VERSION
    payload = b''.join((
        SLICE_CACHE_SCHEMA.encode('ascii'), b'\0', algorithm.encode('ascii'), b'\0',
        mesh_sha256.encode('ascii'), b'\0', _plane_bits(plane),
        _CONTEXT_FLOATS.pack(_exact_float(max_tilt_deg, 'max_tilt_deg'),
                             _exact_float(rps._REL_TOL, 'relative tolerance'))))
    return SliceCacheKey('slk-' + hashlib.sha256(payload).hexdigest(), payload, mesh_sha256,
                         algorithm)


def _result_matches_key(result, key) -> bool:
    try:
        return slice_cache_key(result.mesh_sha256, result.plane, result.max_tilt_deg) == key
    except (UncacheableSliceInput, AttributeError):
        return False


_SCALAR_RESULT_FIELDS = ('status', 'usable', 'segment_count', 'touching_vertices',
                         'coplanar_faces', 'open_chains', 'nonmanifold_edges',
                         'max_tilt_deg', 'mesh_sha256')


def _frozen_array(array):
    a = np.ascontiguousarray(array)
    return (a.dtype.str, tuple(int(n) for n in a.shape), a.tobytes())


def _thawed_array(frozen):
    dtype, shape, data = frozen
    return np.frombuffer(data, dtype=dtype).reshape(shape).copy()


@dataclass(frozen=True)
class _CacheEntry:
    """Private immutable snapshot (bytes and tuples) of one SliceResult."""
    schema: str
    key: SliceCacheKey
    plane: 'rps.ReferencePlane'
    contours: tuple                     # (points, points_2d, closed, length, area, depth)
    warnings: tuple
    scalars: tuple                      # values of _SCALAR_RESULT_FIELDS
    content_sha256: str
    nbytes: int

    @staticmethod
    def content_digest(key, plane, contours, warnings, scalars) -> str:
        # repr() of str/int/bool/float tuples is exact (shortest round-trip floats).
        h = hashlib.sha256(key.payload)
        h.update(_plane_bits(plane))
        h.update(repr((warnings, scalars)).encode('utf-8'))
        for points, points_2d, closed, length, area, depth in contours:
            for dtype, shape, data in (points, points_2d):
                h.update(f'{dtype}{shape}'.encode('ascii'))
                h.update(data)
            h.update(_CONTOUR_META.pack(closed, length, area, depth))
        return h.hexdigest()

    @classmethod
    def freeze(cls, key, result) -> '_CacheEntry':
        contours = tuple((_frozen_array(c.points), _frozen_array(c.points_2d), bool(c.closed),
                          float(c.length_mm), float(c.area_mm2), int(c.nesting_depth))
                         for c in result.contours)
        warnings = tuple(str(w) for w in result.warnings)
        scalars = tuple(getattr(result, name) for name in _SCALAR_RESULT_FIELDS)
        nbytes = sum(len(p[2]) + len(q[2]) for p, q, *_ in contours)
        return cls(SLICE_CACHE_SCHEMA, key, result.plane, contours, warnings, scalars,
                   cls.content_digest(key, result.plane, contours, warnings, scalars), nbytes)

    def intact(self) -> bool:
        try:
            return self.content_sha256 == self.content_digest(
                self.key, self.plane, self.contours, self.warnings, self.scalars)
        except Exception:                                      # noqa: BLE001 – corrupt entry
            return False

    def thaw(self) -> 'rps.SliceResult':
        """A fresh, fully writable SliceResult equal to the stored computation."""
        contours = [rps.Contour(_thawed_array(p), _thawed_array(q), closed, length, area,
                                depth)
                    for p, q, closed, length, area, depth in self.contours]
        return rps.SliceResult(self.plane, contours, warnings=list(self.warnings),
                               **dict(zip(_SCALAR_RESULT_FIELDS, self.scalars)))


class SliceCache:
    """LRU cache of SliceResults under exact ``SliceCacheKey`` identities (schema V2).

    Storage contract: ``put`` stores a private immutable snapshot and never keeps the
    caller's object; ``get`` returns a new writable copy, so no caller can change a
    stored section. An entry is only a hit if its schema, its complete key and its
    content digest match; anything else (legacy tuple keys, schema V1 entries, foreign
    or modified snapshots) is evicted and counted as a miss, and the caller recomputes.
    Eviction: least recently used beyond ``max_entries``.
    """

    def __init__(self, max_entries=4096):
        self.max_entries = int(max_entries)
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0
        self.rejected = 0           # stored entries refused at lookup (stale/corrupt)
        self.refused_puts = 0       # results that do not belong to their key
        self.uncacheable = 0        # inputs without exact identity (computed uncached)
        self._bytes = 0

    key = staticmethod(slice_cache_key)

    def get(self, key):
        if not isinstance(key, SliceCacheKey) or key.schema != SLICE_CACHE_SCHEMA:
            self.misses += 1
            return None
        entry = self._data.get(key.digest)
        if entry is None:
            self.misses += 1
            return None
        if not (isinstance(entry, _CacheEntry) and entry.schema == SLICE_CACHE_SCHEMA
                and entry.key == key and entry.intact()):
            self._evict(key.digest)
            self.rejected += 1
            self.misses += 1
            return None
        self._data.move_to_end(key.digest)
        self.hits += 1
        return entry.thaw()

    def put(self, key, result) -> bool:
        """Store a snapshot of ``result``; refuses (False) a result of another input."""
        if not isinstance(key, SliceCacheKey) or key.schema != SLICE_CACHE_SCHEMA:
            raise TypeError('SliceCache.put needs a current SliceCacheKey')
        if not _result_matches_key(result, key):
            self.refused_puts += 1
            return False
        self._evict(key.digest)
        entry = _CacheEntry.freeze(key, result)
        self._data[key.digest] = entry
        self._bytes += entry.nbytes
        while len(self._data) > self.max_entries:
            self._evict(next(iter(self._data)))
        return True

    def _evict(self, digest):
        entry = self._data.pop(digest, None)
        if isinstance(entry, _CacheEntry):
            self._bytes -= entry.nbytes

    def clear(self):
        self._data.clear()
        self._bytes = 0

    def __len__(self):
        return len(self._data)

    def approx_bytes(self) -> int:
        """Stored contour array bytes (keys and Python object overhead excluded)."""
        return self._bytes

    def stats(self) -> dict:
        return {'entries': len(self._data), 'hits': self.hits, 'misses': self.misses,
                'max_entries': self.max_entries, 'rejected': self.rejected,
                'refused_puts': self.refused_puts, 'uncacheable': self.uncacheable,
                'approx_bytes': self._bytes, 'schema': SLICE_CACHE_SCHEMA}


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
    # ADAPT-01: correction → record (for the runtime log only), and the original section on the
    # planned plane if ``slice_result`` is a corrected one
    section_corrections: dict = field(default_factory=dict)
    planned_slice_result: Optional['rps.SliceResult'] = None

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
    mesh_sha256: Optional[str] = None
    mesh_fingerprint_version: Optional[str] = None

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
            'mesh_sha256': self.mesh_sha256,
            'mesh_fingerprint_version': self.mesh_fingerprint_version,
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


def sequence_id_for(mesh_sha256, params: SequenceParams, max_tilt_deg) -> str:
    settings = params.canonical()
    for key in ('step_mm', 'tilt_deg', 's2_tilt_rate_deg', 's2_min_gap_ratio'):
        if key in settings:
            settings[key] = float(getattr(params, key))
    return 'seq-' + mesh_identity.context_sha256(
        mesh_sha256, parameters={'kind': 'REFERENCE_LAYER_SEQUENCE', 'settings': settings,
                                 'max_tilt_deg': float(max_tilt_deg)})


def require_matching_mesh(sequence, mesh_data):
    """Check the captured representation and its sequence settings at a live boundary."""
    actual = (mesh_data.representation_sha256 if isinstance(mesh_data, rps.MeshData)
              else mesh_identity.representation_sha256(mesh_data))
    expected = getattr(sequence, 'mesh_sha256', None)
    if (getattr(sequence, 'mesh_fingerprint_version', None) != mesh_identity.REPRESENTATION_VERSION
            or not mesh_identity.is_sha256(expected)):
        raise mesh_identity.ModelIdentityError('LEGACY_UNVERIFIABLE', expected, actual)
    if actual != expected:
        raise mesh_identity.ModelIdentityError('MODEL_FINGERPRINT_MISMATCH', expected, actual)
    expected_sequence = sequence_id_for(actual, sequence.params, sequence.max_tilt_deg)
    if sequence.sequence_id != expected_sequence:
        raise mesh_identity.ModelIdentityError(
            'MODEL_CONTEXT_MISMATCH', expected_sequence, sequence.sequence_id)
    if sequence.model_id != 'mdl-' + actual:
        raise mesh_identity.ModelIdentityError(
            'MODEL_CONTEXT_MISMATCH', 'mdl-' + actual, sequence.model_id)
    if not np.array_equal(sequence.bounds, mesh_data.bounds):
        raise mesh_identity.ModelIdentityError(
            'MODEL_CONTEXT_MISMATCH', np.asarray(mesh_data.bounds).tolist(),
            np.asarray(sequence.bounds).tolist())
    for layer in sequence.layers:
        source_hash = getattr(layer.slice_result, 'mesh_sha256', None)
        if not mesh_identity.is_sha256(source_hash):
            raise mesh_identity.ModelIdentityError('LEGACY_UNVERIFIABLE', actual, source_hash)
        if source_hash != actual:
            raise mesh_identity.ModelIdentityError('MODEL_FINGERPRINT_MISMATCH', actual, source_hash)
    return actual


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
        # The positional label is retained for callers of the previous API.
        mesh_sha256 = mesh_data.representation_sha256
        self.model_id = 'mdl-' + mesh_sha256
        self.params = params
        self.max_tilt_deg = float(max_tilt_deg)
        self.cache = cache
        self.sequence = LayerSequence(sequence_id_for(mesh_sha256, params, max_tilt_deg),
                                      self.model_id, params, self.max_tilt_deg,
                                      np.array(mesh_data.bounds, dtype=float),
                                      mesh_sha256=mesh_sha256,
                                      mesh_fingerprint_version=mesh_identity.REPRESENTATION_VERSION)
        self._pivot = np.array([*mesh_data.pivot_xy, 0.0])
        self._tol = rps._REL_TOL * max(mesh_data.diagonal, 1.0)
        self._z = None
        self._t0 = None
        self.done = False
        self.model_ramp = (ModelRamp(params, mesh_data) if params.mode == S2_VARIABLE_TILT
                           and params.s2_preset == 'model' else None)

    def _orientation(self, k):
        return (self.model_ramp(k) if self.model_ramp is not None
                else orientation_for_layer(self.params, k))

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
            direction, tilt = self._orientation(k)
            nrm = self._normal(direction, tilt)
            if self._z is None:                       # first plane: step above the lowest vertex
                s_min = float(np.min((md.vertices - self._pivot) @ nrm))
                self._z = (s_min + self.params.step_mm) / nrm[2]
            else:
                pd, pt = self._orientation(k - 1)
                self._z += self.params.step_mm / self._normal(pd, pt)[2]
            origin = self._pivot + np.array([0.0, 0.0, self._z])
            if float(np.max((md.vertices - origin) @ nrm)) <= self._tol:
                self._finish(complete=True)            # nothing of the model above this plane
                return False
            t_start = time.perf_counter()
            # The key is derived from the very plane object slice_mesh receives, so the
            # cache can neither alter nor approximate the computation inputs.
            plane = rps.ReferencePlane.make(direction, tilt, self._z, md.pivot_xy)
            key = None
            result = None
            if self.cache is not None:
                try:
                    key = SliceCache.key(seq.mesh_sha256, plane, self.max_tilt_deg)
                except UncacheableSliceInput:
                    self.cache.uncacheable += 1
                else:
                    result = self.cache.get(key)
            hit = result is not None
            if result is None:
                result = rps.slice_mesh(md, plane, max_tilt_deg=self.max_tilt_deg)
                seq.slice_calls += 1
                if key is not None:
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

    def finish(self, on_progress=None) -> LayerSequence:
        """Run to the end (if not cancelled), validate and return the sequence.
        ``on_progress``: see ``validate_sequence``."""
        while self.step(64):
            pass
        seq = self.sequence
        seq.generation_s = time.perf_counter() - self._t0 if self._t0 is not None else 0.0
        if self.params.corrections.enabled:                      # ADAPT-01
            self._correct_degenerate()
        validate_sequence(seq, self.md, on_progress=on_progress)
        return seq


    def _correct_degenerate(self):
        """Sections that cannot be chained, before the sequence is validated: the one validation
        then judges the sections in use, against the planned planes."""
        from . import section_service
        layers = self.sequence.layers
        for k, layer in enumerate(layers):
            result = layer.slice_result
            if result.status != rps.DEGENERATE_SLICE:
                continue
            under = layers[k - 1] if k else None
            below = under and (under.planned_slice_result or under.slice_result).plane
            section = section_service.correct_degenerate(
                self.md, result, self.params.corrections, layer.section_corrections,
                bounds=sc.layer_bounds(result.plane, below, self.params.step_mm),
                max_tilt_deg=self.max_tilt_deg)
            if section is not None:
                layer.planned_slice_result, layer.slice_result = result, section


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
    order = np.lexsort((p2[:, 1], p2[:, 0])).tolist()
    xs, ys = p2[:, 0].tolist(), p2[:, 1].tolist()       # plain floats: the same arithmetic

    def half(indices):
        out = []
        for i in indices:
            x, y = xs[i], ys[i]
            while len(out) >= 2:
                o, a = out[-2], out[-1]
                if (xs[a] - xs[o]) * (y - ys[o]) - (ys[a] - ys[o]) * (x - xs[o]) > 0:
                    break
                out.pop()
            out.append(i)
        return out

    lower, upper = half(order), half(order[::-1])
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
    per_lo, per_up = [0] * len(lo2), [0] * len(up2)
    if lo2 and up2:
        low = np.array([b.min(axis=0) for b in up2])
        high = np.array([b.max(axis=0) for b in up2])
        for i, a in enumerate(lo2):              # only where the bounding boxes meet
            near = ((low <= a.max(axis=0)) & (a.min(axis=0) <= high)).all(axis=1)
            for j in np.flatnonzero(near):
                if _polygons_overlap(a, up2[j]):
                    per_lo[i] += 1
                    per_up[j] += 1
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


def pairs_hold(seq: LayerSequence, index) -> bool:
    """Is every pair of this layer that was VALID when the sequence was validated still VALID
    with the sections in use now (GEOMETRY-REPAIR-03)? Changes nothing."""
    tol = rps._REL_TOL * max(float(np.linalg.norm(seq.bounds[1] - seq.bounds[0])), 1.0)
    return all(_analyse_pair(seq.layers[p.lower_index], seq.layers[p.upper_index], seq.bounds,
                             tol).status == PAIR_VALID
               for p in seq.pairs[max(0, index - 1):index + 1] if p.status == PAIR_VALID)


def validate_sequence(seq: LayerSequence, md: 'rps.MeshData' = None,
                      on_progress=None) -> LayerSequence:
    """``on_progress(done, total)`` is called now and then; it may raise to stop the check."""
    step = on_progress or (lambda done, total: None)
    if md is not None:
        require_matching_mesh(seq, md)
    t0 = time.perf_counter()
    bounds = seq.bounds
    tol = rps._REL_TOL * max(float(np.linalg.norm(bounds[1] - bounds[0])), 1.0)
    layers = seq.layers
    seq.pairs = []
    for a, b in zip(layers, layers[1:]):
        seq.pairs.append(_analyse_pair(a, b, bounds, tol))
        step(len(seq.pairs), 2 * len(layers))
    # non-adjacent check: section k against every plane j ≥ k + 2 (both directions)
    L = len(layers)
    seq.nonadjacent_violations = []
    seq.nonadjacent_checked = max(0, (L - 1) * (L - 2) // 2)
    if L > 2:
        O = np.array([l.plane_origin for l in layers])
        N = np.array([l.plane_normal for l in layers])
        off = np.einsum('ij,ij->i', O, N)
        worst = {}
        for k, l in enumerate(layers):
            step(L + k, 2 * L)
            pts = l.points()
            if not len(pts):
                continue
            pts = pts[_hull_indices(l.slice_result.plane.to_plane_coords(pts))]
            S = pts @ N.T - off                                  # (P_k, L) signed distances
            # later plane j must lie above section k (dist < 0); earlier plane below
            bad = np.where(np.arange(L) > k, S.max(axis=0), -S.min(axis=0))
            bad[max(0, k - 1):k + 2] = 0.0
            for j in np.flatnonzero(bad > tol):
                a, b = (k, int(j)) if k < j else (int(j), k)
                worst[(a, b)] = min(worst.get((a, b), 0.0), -float(bad[j]))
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


def write_metrics_csv(rows, path, *, profile_identity=None):
    import csv
    identity = {key: profile_identity[key] for key in
                ('machine_profile', 'profile_config_id', 'config_sha256',
                 'machine_fingerprint', 'world_fingerprint')} if profile_identity else {}
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=[*LayerSequence.METRIC_COLUMNS, *identity])
        w.writeheader()
        for r in rows:
            w.writerow({**r, **identity})
