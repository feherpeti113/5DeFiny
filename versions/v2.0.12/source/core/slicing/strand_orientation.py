"""STRAND-01: bed orientations and poses of sections, islands and strands (opt-in, no live caller).

A deposited surface (a section, one island of it, a strand, or one station of a spatial strand)
has a surface normal n in the plate frame. The tool axis is vertical; the bed (Z1/Z2/Z3) tilts the
part under it. An ORIENTATION is one bed tilt and azimuth; its tool axis in the plate frame is
d = Rᵀ·(0, 0, 1), R the plate pose of that orientation. Candidates of a surface:

* NOMINAL: the orientation with d = n (EVOLVE-02B ``solve_plate_orientation``, the profile IK;
  residual ≤ 1e-9°). This is what every validated deposition kernel assumes (M06/M19/M20,
  PATH-BRIDGE: tool perpendicular to the layer): ``deposition = KERNEL_VALIDATED``.
* GRID: the nodes of the existing orientation sampling (``orientation_range.
  AdaptiveOrientationSampler.angle_grid``; by default the tilt step of ``adaptive_layers``, 2.5°,
  and the sampler's azimuth step, 30°) whose tool axis lies within ``max_deviation_deg`` of n.
  The machine can hold them, but no deposition kernel models a tool that is not perpendicular to
  the surface: ``deposition = NOT_QUALIFIED_DEVIATED``. The deviation limit is PROVISIONAL.

Orientation identity: ``ori-`` + SHA-256 of the convention and the bed (tilt, azimuth) only, both
rounded to 1e-9° (azimuth 0 when the bed is level). It does not depend on where the surface is,
which layer it belongs to or when it is deposited.

Pose of a candidate (``PoseEvaluator.evaluate``): the targets are the bead tops plus the tip
clearance along d. Their machine states come from the profile IK of ``kinematics`` exactly as
``apply_local_target`` does it (radial pose of the orientation, common actuator shift); the extreme
targets along the machine X, Y and Z are then mapped by ``ContourMapper.map_point`` (IK + an
independent FK round trip) – the scheme of ``adaptive_layers.LayerMachine.layer``. Stored: tilt,
azimuth, surface normal, tool axis, deviation, reference height, Z1/Z2/Z3 (one value each when the
plate stands still, else the range), the plate-top centre height (world, +Z down) and the
clearance (``LayerMachine.slack``: machine bodies against the plate with the head anywhere in the
XY rectangle of the targets). When the plate stands still while the head moves (nominal, planar)
that clearance holds for the whole entity (``STATIC_WHOLE_ENTITY``); when the actuators must move
(a deviated tool over a planar surface) it is evaluated at the extreme poses only
(``EXTREME_POSES``) and is no proof in between. Motion between poses is not certified here
(02.7.6B ``Motion5DEngine`` is the certificate, in a later task).

Tilt map (TASK-02.7.2 ``boundary_search.build_maps``, ``tilt_map.csv``): loaded only if its
recorded machine / world / registry fingerprints and config are those of the active profile.
For a candidate the map is read at the bracketing lattice nodes (azimuth, plate height): VALID
only if every bracketing node holds the tilt inside a valid interval (rounding and inexact
interval ends give UNKNOWN). The map is a "head anywhere" envelope of the checked parts, so VALID
says no checked machine part violates its clearance wherever the head is; NOT_VALID is no proof of
a collision for the actual head positions. Between azimuth nodes it is not bisected (02.7.5:
≤ 0.73 mm), so it is recorded beside the computed clearance, never instead of it.

Spatial strands: a strand whose normal changes along it is split into STATIONS (consecutive
segments whose normals stay within ``station_tolerance_deg``); every station has its own
candidates. Moving the bed between stations while extruding is not validated (M19
TRANSITION_UNVALIDATED, M20 BLOCKED_TRANSITION); the provisional dynamics give only an estimate of
the pose change time.

Nothing here is a machine command; physical status NOT_QUALIFIED.
"""
from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
from pathlib import Path
from typing import Optional

import numpy as np

from core.learning import evolve_layer_travel as _travel
from core.machine import boundary_search as _bs
from core.machine import machine_dynamics as _dyn
from core.machine import machine_profiles as _mp
from core.machine import orientation_range as _orange

VERSION = 'STRAND_ORIENTATION_V1'
CONVENTION = ('BED_TILT_AZIMUTH_V1: (tilt, azimuth) of TriPointBed._tilt_offsets / '
              'inverse_kinematics; azimuth = direction the plate descends (bed.orientation()), '
              '0° = +X, 90° = +Y; tool axis vertical; d = Rᵀ·(0,0,1) in the plate frame')
NOMINAL, GRID = 'NOMINAL', 'GRID'
FEASIBLE, NOT_FEASIBLE, UNRESOLVED = 'FEASIBLE', 'NOT_FEASIBLE', 'UNRESOLVED'
KERNEL_VALIDATED, NOT_QUALIFIED_DEVIATED = 'KERNEL_VALIDATED', 'NOT_QUALIFIED_DEVIATED'
STATIC_WHOLE_ENTITY, EXTREME_POSES = 'STATIC_WHOLE_ENTITY', 'EXTREME_POSES'
INHERITED_BOUND = 'INHERITED_FROM_CONTAINING_ENTITY'
TILT_MAP_VALID, TILT_MAP_NOT_VALID = 'TILT_MAP_VALID', 'TILT_MAP_NOT_VALID'
TILT_MAP_UNKNOWN, TILT_MAP_OUT_OF_RANGE = 'TILT_MAP_UNKNOWN', 'TILT_MAP_OUT_OF_RANGE'
TILT_MAP_NOT_LOADED = 'TILT_MAP_NOT_LOADED'
TILT_MAP_DIR = (Path(__file__).resolve().parents[5] / 'headless_results' / 'task_02_07_02')
PHYSICAL_STATUS = 'NOT_QUALIFIED'
_ANGLE_QUANTUM = 9                       # decimals of a degree in the orientation identity
_EZ = np.array([0.0, 0.0, 1.0])


class OrientationError(ValueError):
    def __init__(self, code, **detail):
        self.code = code
        self.detail = {'code': code, **detail}
        super().__init__(f'Orientáció: {code}' + (f' {detail}' if detail else ''))


def _sha(data) -> str:
    text = json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False)
    return hashlib.sha256(text.encode('ascii')).hexdigest()


def _angle_deg(a, b) -> float:
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    return math.degrees(math.atan2(float(np.linalg.norm(np.cross(a, b))), float(a @ b)))


def _unit(v):
    v = np.asarray(v, dtype=float)
    n = float(np.linalg.norm(v))
    if v.shape != (3,) or not np.isfinite(v).all() or n < 1e-12:
        raise OrientationError('INVALID_NORMAL', normal=np.asarray(v).tolist())
    return v / n


# ------------------------------------------------------------------ identity
def orientation_key(tilt_deg, azimuth_deg):
    """(tilt, azimuth) as they enter the identity: rounded to 1e-9°, azimuth 0 if level."""
    t = round(float(tilt_deg), _ANGLE_QUANTUM)
    if not math.isfinite(t) or t < 0.0:
        raise OrientationError('INVALID_TILT', tilt=tilt_deg)
    a = 0.0 if t == 0.0 else round(float(azimuth_deg) % 360.0, _ANGLE_QUANTUM) % 360.0
    return (t + 0.0, a + 0.0)


def orientation_id(tilt_deg, azimuth_deg) -> str:
    t, a = orientation_key(tilt_deg, azimuth_deg)
    return 'ori-' + _sha({'kind': 'ORIENTATION', 'convention': 'BED_TILT_AZIMUTH_V1',
                          'tilt_deg': repr(t), 'azimuth_deg': repr(a)})[:24]


def pose_id(machine_fingerprint, orientation_identity, motors) -> str:
    """A bed pose: the orientation and the three actuators (not the head XY)."""
    m = [repr(round(float(v), 9) + 0.0) for v in motors]
    return 'pos-' + _sha({'kind': 'POSE', 'machine': machine_fingerprint,
                          'orientation_id': orientation_identity, 'z_mm': m})[:24]


# ------------------------------------------------------------------ policy
@dataclass(frozen=True)
class OrientationPolicy:
    max_deviation_deg: float = 5.0        # PROVISIONAL: tool axis off the surface normal
    sampler_tilt_step_deg: float = 2.5    # adaptive_layers.LayerPolicy.tilt_step_deg
    sampler_azimuth_step_deg: float = 30.0   # AdaptiveOrientationSampler.azimuth_step_deg
    max_candidates: int = 13              # nominal + the nearest grid nodes
    tip_clearance_mm: float = 0.05        # adaptive_layers.LayerMachine default
    station_tolerance_deg: float = 0.5    # spatial strand: one station while normals agree
    clearance_tolerance_mm: float = 1e-9

    def __post_init__(self):
        for name in ('max_deviation_deg', 'sampler_tilt_step_deg', 'sampler_azimuth_step_deg',
                     'tip_clearance_mm', 'station_tolerance_deg'):
            v = getattr(self, name)
            if not math.isfinite(v) or v < 0.0:
                raise OrientationError('INVALID_POLICY', field=name, value=v)
        if self.sampler_tilt_step_deg <= 0 or self.sampler_azimuth_step_deg <= 0 \
                or self.max_candidates < 1:
            raise OrientationError('INVALID_POLICY', field='steps/max_candidates')

    def to_json(self):
        return {'version': VERSION, **asdict(self),
                'status': {'max_deviation_deg': 'PROVISIONAL (no deposition kernel for a '
                                                'deviated tool; owner decision)'}}

    def sha256(self):
        return _sha(self.to_json())


# ------------------------------------------------------------------ tilt map
class TiltMapError(OrientationError):
    pass


class TiltMap:
    """The TASK-02.7.2 direction × plate_z tilt map of the active profile (read only)."""

    def __init__(self, directory=None, profile=None, *, identity=None):
        identity = identity if identity is not None else (
            _bs.identity(profile) if profile is not None else None)
        if identity is None:
            raise TiltMapError('IDENTITY_REQUIRED')
        root = Path(directory) if directory is not None else \
            TILT_MAP_DIR / identity['machine_fingerprint'] / 'all'
        summary_path, csv_path = root / 'summary.json', root / 'tilt_map.csv'
        if not summary_path.is_file() or not csv_path.is_file():
            raise TiltMapError('TILT_MAP_MISSING', path=str(root))
        summary = json.loads(summary_path.read_text(encoding='utf-8'))
        recorded = summary.get('identity', {})
        keys = ('machine_profile', 'machine_fingerprint', 'world_fingerprint',
                'registry_fingerprint', 'profile_config_id', 'config_sha256')
        stale = {k: (recorded.get(k), identity.get(k)) for k in keys
                 if recorded.get(k) != identity.get(k)}
        if stale:
            raise TiltMapError('TILT_MAP_IDENTITY_MISMATCH', differences=stale)
        if summary.get('status') != 'complete':
            raise TiltMapError('TILT_MAP_INCOMPLETE', status=summary.get('status'))
        lat = summary['lattice']
        self.a0, self.da, self.na = float(lat['a0']), float(lat['da']), int(lat['na'])
        self.t0, self.dt, self.nt = float(lat['t0']), float(lat['dt']), int(lat['nt'])
        self.z0, self.dz, self.nz = float(lat['z0']), float(lat['dz']), int(lat['nz'])
        self.cyclic = bool(lat['cyclic'])
        self.identity = {k: recorded[k] for k in keys}
        self.search_config_id = summary.get('search_config_id')
        self.path = root
        raw = csv_path.read_bytes()
        self.csv_sha256 = hashlib.sha256(raw).hexdigest()
        self._nodes = {}
        for row in csv.DictReader(raw.decode('utf-8').splitlines()):
            ia = int(round((float(row['azimuth_deg']) - self.a0) / self.da))
            iz = int(round((float(row['plate_z_mm']) - self.z0) / self.dz))
            self._nodes[(ia % self.na, iz)] = (
                [tuple(map(float, iv)) for iv in json.loads(row['valid_intervals_deg'])],
                row['exact'] == 'True', int(row['unknown_samples']))
        if len(self._nodes) != self.na * self.nz:
            raise TiltMapError('TILT_MAP_INCOMPLETE', nodes=len(self._nodes),
                               expected=self.na * self.nz)

    def to_json(self):
        return {'path': str(self.path), 'identity': self.identity,
                'search_config_id': self.search_config_id, 'csv_sha256': self.csv_sha256,
                'lattice': {'a0': self.a0, 'da': self.da, 'na': self.na, 't0': self.t0,
                            'dt': self.dt, 'nt': self.nt, 'z0': self.z0, 'dz': self.dz,
                            'nz': self.nz},
                'scope': 'HEAD_ANYWHERE_ENVELOPE (checked parts only; azimuth not bisected, '
                         '02.7.5: ≤ 0.73 mm between nodes)'}

    def node_state(self, ia, iz, tilt):
        """VALID / NOT_VALID / UNKNOWN of one lattice node at a tilt, and the margin (°)."""
        intervals, exact, unknown = self._nodes[(ia % self.na, iz)]
        slack = 1e-4 + (0.0 if exact else self.dt / 2.0)    # CSV rounding, midpoint ends
        for lo, hi in intervals:
            starts_level = lo == self.t0 == 0.0 and tilt >= 0.0     # the lattice starts level
            if (lo + slack <= tilt or starts_level) and tilt <= hi - slack:
                return 'VALID', min(tilt - lo, hi - tilt)
            if lo - slack <= tilt <= hi + slack:
                return 'UNKNOWN', 0.0
        return ('UNKNOWN' if unknown else 'NOT_VALID'), 0.0

    @staticmethod
    def _brackets(value, origin, step, count, cyclic):
        """The lattice nodes around a value (one node if it is on one)."""
        x = (value - origin) / step
        if abs(x - round(x)) <= 1e-9:
            lo = hi = int(round(x))
        else:
            lo = int(math.floor(x))
            hi = lo + 1
        if cyclic:
            return [lo % count, hi % count]
        if lo < 0 or hi > count - 1:
            return None
        return [lo, hi]

    def status(self, tilt_deg, azimuth_deg, plate_z_low, plate_z_high=None):
        """Tilt map verdict for a bed orientation over a range of plate-top heights (world)."""
        high = plate_z_low if plate_z_high is None else plate_z_high
        azimuths = self._brackets(float(azimuth_deg) % 360.0, self.a0, self.da, self.na,
                                  self.cyclic)
        lo = self._brackets(float(plate_z_low), self.z0, self.dz, self.nz, False)
        hi = self._brackets(float(high), self.z0, self.dz, self.nz, False)
        out = {'status': TILT_MAP_OUT_OF_RANGE, 'nodes': 0, 'margin_deg': None}
        if lo is None or hi is None or float(tilt_deg) > self.t0 + (self.nt - 1) * self.dt + 1e-9:
            return out
        states, margin = [], math.inf
        for ia in sorted(set(azimuths)):
            for iz in range(min(lo), max(hi) + 1):
                s, m = self.node_state(ia, iz, float(tilt_deg))
                states.append(s)
                margin = min(margin, m)
        out['nodes'] = len(states)
        if 'NOT_VALID' in states:
            out['status'] = TILT_MAP_NOT_VALID
        elif 'UNKNOWN' in states:
            out['status'] = TILT_MAP_UNKNOWN
        else:
            out.update(status=TILT_MAP_VALID, margin_deg=round(margin, 6))
        return out


def load_tilt_map(profile, directory=None):
    """The tilt map of the profile, or None with the reason (stale or missing maps are refused;
    a profile without machine geometry has no map identity at all)."""
    try:
        return TiltMap(directory, profile), None
    except TiltMapError as exc:
        return None, exc.detail
    except _mp.ProfileError as exc:
        return None, {'code': 'TILT_MAP_NO_IDENTITY', 'reason': str(exc)[:200]}


# ------------------------------------------------------------------ orientations
@dataclass(frozen=True)
class Orientation:
    orientation_id: str
    kind: str
    tilt_deg: float
    azimuth_deg: float
    tool_axis: tuple                      # plate frame: the direction that is vertical
    plate_normal: tuple                   # world (+Z up) plate normal of this bed pose
    actuator_span_mm: float
    reachable: bool
    reason: Optional[str] = None
    lattice: Optional[tuple] = None       # (tilt step index, azimuth step index) of the sampler

    def to_json(self):
        d = asdict(self)
        d['tool_axis'] = [float(v) for v in self.tool_axis]
        d['plate_normal'] = [float(v) for v in self.plate_normal]
        d['exact'] = {'tilt_hex': float(self.tilt_deg).hex(),
                      'azimuth_hex': float(self.azimuth_deg).hex()}
        return d


class OrientationSpace:
    """Bed orientations of the active profile: nominal ones of normals and the sampler grid."""

    def __init__(self, machine, policy: OrientationPolicy = None):
        self.machine = machine                 # adaptive_layers.LayerMachine
        self.bed = machine.engine.bed
        self.policy = OrientationPolicy() if policy is None else policy
        sampler = _orange.AdaptiveOrientationSampler()
        sampler.tilt_step_deg = self.policy.sampler_tilt_step_deg
        sampler.azimuth_step_deg = self.policy.sampler_azimuth_step_deg
        self.azimuths, self.tilts = sampler.angle_grid(float(self.bed.max_tilt))
        self._grid = {}
        self._nominal = {}

    def _frame(self, tilt, azimuth):
        bed = self.bed
        offsets = bed._tilt_offsets(tilt, azimuth)
        lo, hi = bed.actuator_limits
        span = float(np.ptp(offsets))
        centre, basis, _ = bed._solve_radial_pose(offsets)
        centre, basis = bed._plate_pose(centre, basis)
        return offsets, centre, basis, span, span <= (hi - lo) + 1e-9

    @staticmethod
    def plate_normal(tilt, azimuth):
        t, a = math.radians(tilt), math.radians(azimuth)
        return (math.sin(t) * math.cos(a), math.sin(t) * math.sin(a), math.cos(t))

    def grid_node(self, it, ia) -> Orientation:
        key = (int(it), int(ia))
        if key not in self._grid:
            tilt, azimuth = float(self.tilts[it]), float(self.azimuths[ia])
            t, a = orientation_key(tilt, azimuth)
            try:
                _, _, basis, span, ok = self._frame(t, a)
                axis = tuple(float(v) for v in basis.T @ _EZ)
                reason = None if ok else 'ACTUATOR_SPAN'
            except ValueError as exc:
                axis, span, ok, reason = (0.0, 0.0, 1.0), math.inf, False, str(exc)[:120]
            self._grid[key] = Orientation(orientation_id(t, a), GRID, t, a, axis,
                                          self.plate_normal(t, a), span, ok, reason, key)
        return self._grid[key]

    def nominal(self, normal) -> Orientation:
        n = _unit(normal)
        key = tuple(float(v).hex() for v in n)
        if key not in self._nominal:
            solved = self.machine.mapper.orientation(n)
            if solved['status'] != _travel.MAPPED:
                self._nominal[key] = Orientation('ori-UNREACHABLE', NOMINAL, math.nan, math.nan,
                                                 tuple(n.tolist()), (0.0, 0.0, 1.0), math.inf,
                                                 False, solved.get('reason') or solved['status'])
            else:
                t, a = orientation_key(solved['tilt_deg'], solved['rotation_deg'])
                _, _, basis, span, ok = self._frame(solved['tilt_deg'], solved['rotation_deg'])
                self._nominal[key] = Orientation(
                    orientation_id(t, a), NOMINAL, float(solved['tilt_deg']),
                    float(solved['rotation_deg']), tuple(n.tolist()),
                    tuple(float(v) for v in solved['plate_normal']), span, ok,
                    None if ok else 'ACTUATOR_SPAN')
        return self._nominal[key]

    def within(self, normal, max_deviation_deg=None):
        """Grid orientations whose tool axis is within the deviation of ``normal``, nearest
        first (ties: lower tilt, then lower azimuth)."""
        n = _unit(normal)
        dev = self.policy.max_deviation_deg if max_deviation_deg is None else max_deviation_deg
        surface_tilt = _angle_deg(n, _EZ)
        out = []
        for it, tilt in enumerate(self.tilts):
            if abs(tilt - surface_tilt) > dev + 1.0:      # the yaw of the linkage is < 1°
                continue
            for ia in range(len(self.azimuths)):
                o = self.grid_node(it, ia)
                if not o.reachable:
                    continue
                d = _angle_deg(o.tool_axis, n)
                if d <= dev + 1e-9:
                    out.append((round(d, 9), it, ia, o))
                if tilt == 0.0:                           # one level orientation only
                    break
        return [(o, d) for d, _, _, o in sorted(out, key=lambda r: r[:3])]

    def candidates(self, normal):
        """[(Orientation, deviation °)]: the nominal first, then the grid, unique ids, capped."""
        nominal = self.nominal(normal)
        out, seen = [(nominal, 0.0)], {nominal.orientation_id}
        for o, d in self.within(normal):
            if o.orientation_id not in seen and len(out) < self.policy.max_candidates:
                out.append((o, d))
                seen.add(o.orientation_id)
        return out


# ------------------------------------------------------------------ poses
@dataclass(frozen=True)
class PoseRecord:
    pose_id: str
    orientation_id: str
    z_mm: tuple                           # Z1, Z2, Z3 (actuators, +down, profile limits)
    plate_z_world_mm: float               # plate-top centre, world (+Z down)

    def to_json(self):
        return {'pose_id': self.pose_id, 'orientation_id': self.orientation_id,
                'z_mm': list(self.z_mm), 'plate_z_world_mm': self.plate_z_world_mm}


@dataclass(frozen=True)
class Candidate:
    entity_id: str
    orientation: Orientation
    surface_normal: tuple
    deviation_deg: float
    reference_height_mm: Optional[float]
    status: str
    reasons: tuple = ()
    poses: tuple = ()
    z_range_mm: Optional[tuple] = None    # ((min, max) of Z1, Z2, Z3)
    xy_range_mm: Optional[tuple] = None   # head ((x_min, y_min), (x_max, y_max))
    plate_z_world_mm: Optional[tuple] = None
    clearance_mm: Optional[float] = None
    clearance_pair: Optional[str] = None
    clearance_scope: Optional[str] = None
    tilt_map: dict = field(default_factory=lambda: {'status': 'NOT_EVALUATED'})
    deposition: str = KERNEL_VALIDATED
    max_round_trip_mm: Optional[float] = None

    @property
    def feasible(self):
        return self.status == FEASIBLE

    def to_json(self):
        return {'entity_id': self.entity_id, 'orientation_id': self.orientation.orientation_id,
                'kind': self.orientation.kind, 'tilt_deg': self.orientation.tilt_deg,
                'azimuth_deg': self.orientation.azimuth_deg,
                'surface_normal': [float(v) for v in self.surface_normal],
                'tool_axis': [float(v) for v in self.orientation.tool_axis],
                'deviation_deg': self.deviation_deg,
                'reference_height_mm': self.reference_height_mm, 'status': self.status,
                'reasons': list(self.reasons), 'poses': [p.to_json() for p in self.poses],
                'z_range_mm': None if self.z_range_mm is None else
                [list(r) for r in self.z_range_mm],
                'xy_range_mm': None if self.xy_range_mm is None else
                [list(r) for r in self.xy_range_mm],
                'plate_z_world_mm': None if self.plate_z_world_mm is None else
                list(self.plate_z_world_mm),
                'clearance_mm': self.clearance_mm, 'clearance_pair': self.clearance_pair,
                'clearance_scope': self.clearance_scope, 'tilt_map': self.tilt_map,
                'deposition': self.deposition, 'max_round_trip_mm': self.max_round_trip_mm}


class PoseEvaluator:
    """Candidates of entities on the active profile (``LayerMachine`` + optional tilt map)."""

    def __init__(self, machine, tilt_map: Optional[TiltMap] = None,
                 policy: OrientationPolicy = None, dynamics=None):
        self.machine = machine
        self.space = OrientationSpace(machine, policy)
        self.policy = self.space.policy
        self.tilt_map = tilt_map
        self.dynamics = dynamics
        self.profile = machine.engine.profile
        self.fingerprint = _bs.identity(self.profile)['machine_fingerprint']
        self.tip_z = machine.mapper.tip_z
        self.evaluations = 0

    def _plate_z_world(self, motors):
        state = self.machine.engine.bed.forward_kinematics(np.asarray(motors, dtype=float))
        return float(self.profile.model_to_world(
            np.array([[0.0, 0.0, state.center_z]]))[0, 2])

    def evaluate(self, entity_id, orientation: Orientation, points, normal,
                 reference_height=None, deviation=0.0) -> Candidate:
        """One candidate: the machine states of the extreme targets, clearance, tilt map."""
        self.evaluations += 1
        n = _unit(normal)
        base = dict(entity_id=entity_id, orientation=orientation,
                    surface_normal=tuple(float(v) for v in n), deviation_deg=float(deviation),
                    reference_height_mm=None if reference_height is None
                    else float(reference_height),
                    deposition=KERNEL_VALIDATED if orientation.kind == NOMINAL
                    else NOT_QUALIFIED_DEVIATED)
        if not orientation.reachable:
            return Candidate(**base, status=NOT_FEASIBLE,
                             reasons=('ORIENTATION:' + str(orientation.reason),))
        pts = np.atleast_2d(np.asarray(points, dtype=float))
        d = np.asarray(orientation.tool_axis, dtype=float)
        targets = pts + self.policy.tip_clearance_mm * d
        bed = self.machine.engine.bed
        offsets, centre, basis, _, _ = self.space._frame(orientation.tilt_deg,
                                                         orientation.azimuth_deg)
        world = centre + targets @ basis.T
        picks = sorted({int(f(world[:, k])) for f in (np.argmin, np.argmax) for k in (0, 1, 2)})
        orient = {'status': _travel.MAPPED, 'plate_normal': list(orientation.plate_normal),
                  'layer_normal': d.tolist()}
        states, worst_trip = [], 0.0
        for i in picks:
            q, info = self.machine.mapper.map_point(targets[i], orient)
            if q is None:
                return Candidate(**base, status=NOT_FEASIBLE,
                                 reasons=(str(info['reason'] or info['status']),))
            worst_trip = max(worst_trip, float(info['pos_err_mm']))
            states.append(q)
        states = np.array(states)
        motor_sets = sorted({tuple(round(float(v), 9) for v in s[2:]) for s in states})
        xy = np.array([states[:, :2].min(axis=0), states[:, :2].max(axis=0)])
        clearance, pair = math.inf, None
        for m in motor_sets:
            s, p = self.machine.slack(m, xy)
            if s < clearance:
                clearance, pair = s, p
        scope = STATIC_WHOLE_ENTITY if len(motor_sets) == 1 else EXTREME_POSES
        poses = tuple(PoseRecord(pose_id(self.fingerprint, orientation.orientation_id, m),
                                 orientation.orientation_id, m, self._plate_z_world(m))
                      for m in motor_sets)
        zs = np.array([p.z_mm for p in poses])
        plate = (min(p.plate_z_world_mm for p in poses), max(p.plate_z_world_mm for p in poses))
        tilt_map = ({'status': TILT_MAP_NOT_LOADED} if self.tilt_map is None else
                    self.tilt_map.status(orientation.tilt_deg, orientation.azimuth_deg, *plate))
        reasons, status = [], FEASIBLE
        if clearance < -self.policy.clearance_tolerance_mm:
            status, reasons = NOT_FEASIBLE, ['CLEARANCE:' + str(pair)]
        elif self.machine.engine.unsupported or self.machine.engine.blocked:
            status, reasons = UNRESOLVED, ['MACHINE_MODEL_BLOCKED']
        return Candidate(**base, status=status, reasons=tuple(reasons), poses=poses,
                         z_range_mm=tuple((float(zs[:, k].min()), float(zs[:, k].max()))
                                          for k in range(3)),
                         xy_range_mm=tuple(tuple(float(v) for v in r) for r in xy),
                         plate_z_world_mm=plate, clearance_mm=float(clearance),
                         clearance_pair=pair, clearance_scope=scope, tilt_map=tilt_map,
                         max_round_trip_mm=worst_trip)

    def candidates(self, entity_id, points, normal, reference_height=None):
        """Every candidate orientation of a planar entity, nominal first."""
        return [self.evaluate(entity_id, o, points, normal, reference_height, d)
                for o, d in self.space.candidates(normal)]

    def inherited(self, entity_id, container, points, reference_height=None):
        """Candidates of an entity lying inside ``container`` on the same surface: the feasible
        orientations of the container, with this entity's own actuator values. The clearance of
        the container is a lower bound for its part (smaller head rectangle, same plate poses for
        a static plate), so it is inherited as such."""
        out = []
        pts = np.atleast_2d(np.asarray(points, dtype=float))
        for c in container:
            if not c.feasible:
                out.append(Candidate(**{**c.__dict__, 'entity_id': entity_id,
                                        'reasons': c.reasons + ('CONTAINER_NOT_FEASIBLE',)}))
                continue
            o = c.orientation
            d = np.asarray(o.tool_axis, dtype=float)
            offsets, centre, basis, _, _ = self.space._frame(o.tilt_deg, o.azimuth_deg)
            world = centre + (pts + self.policy.tip_clearance_mm * d) @ basis.T
            # apply_local_target: motors = offsets + world z − tip z, the head under the target
            z = offsets[None, :] + (world[:, 2] - self.tip_z)[:, None]
            motors = sorted({tuple(round(float(v), 9) for v in m)
                             for m in (z[int(world[:, 2].argmin())],
                                       z[int(world[:, 2].argmax())])})
            poses = tuple(PoseRecord(pose_id(self.fingerprint, o.orientation_id, m),
                                     o.orientation_id, m, self._plate_z_world(m)) for m in motors)
            zs = np.array([p.z_mm for p in poses])
            out.append(Candidate(**{**c.__dict__, 'entity_id': entity_id,
                                    'reference_height_mm': reference_height, 'poses': poses,
                                    'z_range_mm': tuple((float(zs[:, k].min()),
                                                         float(zs[:, k].max()))
                                                        for k in range(3)),
                                    'xy_range_mm': None,
                                    'clearance_scope': INHERITED_BOUND}))
        return out


# ------------------------------------------------------------------ spatial strands
def stations(normals, tolerance_deg):
    """[(first segment, last segment, unit normal)]: runs of segments whose normals stay within
    ``tolerance_deg`` of the run's first normal."""
    normals = np.atleast_2d(np.asarray(normals, dtype=float))
    out, start = [], 0
    for k in range(1, len(normals) + 1):
        if k == len(normals) or _angle_deg(normals[k], normals[start]) > tolerance_deg:
            out.append((start, k - 1, _unit(normals[start])))
            start = k
    return out


def _parts_of(points, segment_normals, tolerance_deg, piece=None):
    """Stations of one polyline: [(piece, segments, points, normal)]."""
    points = np.atleast_2d(np.asarray(points, dtype=float))
    return [(piece, [a, b], points[a:b + 2], n)
            for a, b, n in stations(segment_normals, tolerance_deg)]


def _profile(evaluator, entity_id, parts, links):
    """Candidates per station and the junctions between consecutive stations. ``links``: one
    entry per junction (None inside a strand, the chain link record between strands)."""
    rows = []
    for k, (piece, segments, pts, n) in enumerate(parts):
        rows.append({'station': k, 'piece': piece, 'segments': segments, 'normal': n.tolist(),
                     'candidates': evaluator.candidates(f'{entity_id}#S{k}', pts, n),
                     '_ends': (pts[0], pts[-1])})
    junctions = []
    for (left, right), link in zip(zip(rows, rows[1:]), links):
        shared = sorted({c.orientation.orientation_id for c in left['candidates'] if c.feasible}
                        & {c.orientation.orientation_id for c in right['candidates']
                           if c.feasible})
        row = {'between': [left['station'], right['station']],
               'kind': 'WITHIN_STRAND' if link is None else 'CHAIN_LINK',
               'normal_change_deg': _angle_deg(left['normal'], right['normal']),
               'shared_feasible_orientations': shared,
               'extruding_transition': 'BLOCKED_TRANSITION'}
        if link is not None:
            row['link'] = link
        nominal = [r['candidates'][0] for r in (left, right)]
        if evaluator.dynamics is not None and all(c.feasible for c in nominal):
            q = []
            for c, at in zip(nominal, (left['_ends'][1], right['_ends'][0])):
                o = c.orientation
                q0, _ = evaluator.machine.mapper.map_point(
                    at + evaluator.policy.tip_clearance_mm * np.asarray(o.tool_axis),
                    {'status': _travel.MAPPED, 'plate_normal': list(o.plate_normal),
                     'layer_normal': list(o.tool_axis)})
                q.append(q0)
            if all(v is not None for v in q):
                row['stop_and_turn'] = {'q0': [float(v) for v in q[0]],
                                        'q1': [float(v) for v in q[1]],
                                        **_dyn.joint_linear_time_s(q[0], q[1],
                                                                   evaluator.dynamics)}
        junctions.append(row)
    for r in rows:
        del r['_ends']
    return {'entity_id': entity_id, 'stations': rows, 'junctions': junctions,
            'variable_orientation': len({tuple(r['normal']) for r in rows}) > 1}


def station_profile(evaluator: PoseEvaluator, strand_id, points, segment_normals):
    """Variable orientation along a spatial strand: candidates per station and the junctions.

    ``points`` (n + 1, 3) bead tops, ``segment_normals`` (n, 3). At every junction the shared
    feasible orientations are listed; changing the bed there while extruding is BLOCKED (no
    validated E > 0 transition law), with an E = 0 stop it is a separate move whose provisional
    time is estimated from the nominal poses at the junction (the end of the station before,
    the start of the one after)."""
    parts = _parts_of(points, segment_normals, evaluator.policy.station_tolerance_deg)
    return _profile(evaluator, strand_id, parts, [None] * (len(parts) - 1))


def chain_profile(evaluator: PoseEvaluator, chain_id, pieces, links=()):
    """Variable orientation along a chain of strands (an M19 path cut at the knots of its
    surface): ``pieces`` [(strand id, points, segment normals)] in path order, ``links`` the
    record between consecutive pieces (M19 KNOT_TRANSITION). Every piece gives its stations."""
    parts, joins = [], []
    links = list(links) + [None] * max(0, len(pieces) - 1 - len(links))
    for k, (sid, points, normals) in enumerate(pieces):
        own = _parts_of(points, normals, evaluator.policy.station_tolerance_deg, sid)
        if parts:
            joins.append(links[k - 1] if links[k - 1] is not None else {'between_strands': True})
        joins += [None] * (len(own) - 1)
        parts += own
    return _profile(evaluator, chain_id, parts, joins)
