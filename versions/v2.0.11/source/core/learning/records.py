"""EVOLVE-01: one learning sample and the rules that normalize it.

Rules
-----
* Every value that a source does not provide stays ``None`` (stored as SQL
  ``NULL`` = unknown). Nothing is filled in by inference.
* ``status`` is one of SAFE / COLLISION / UNREACHABLE / UNKNOWN.
  FIX-01 (schema v2): ``status = SAFE`` means *physically* safe and needs
  ``evidence_level = PHYSICALLY_VALIDATED``; an engine-verified collision-free
  result on a fully modelled virtual machine is ``safety_class =
  SIMULATION_SAFE`` with ``status = UNKNOWN``. Before FIX-01 the rule was:
  SAFE is accepted only from a verified source (the TASK-04 shared
  engine, which itself refuses SAFE while geometry is missing). A SAFE-like
  verdict from any legacy source (``VALID``, ``KINEMATIC_OK``, legacy
  meshpoint ``SAFE``/``NEAR_MISS``, ``collision: false`` in a log) becomes
  UNKNOWN; the original wording is kept in ``source_status``.
* Non-finite or implausible numbers mark the sample ``valid = 0`` with a
  reason; the sample is still stored so nothing is silently lost.
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields
import hashlib
import json
import math
from typing import Any, Dict, Iterable, Optional, Tuple

SAFE, COLLISION, UNREACHABLE, UNKNOWN = 'SAFE', 'COLLISION', 'UNREACHABLE', 'UNKNOWN'
PHYSICALLY_VALIDATED, SIMULATION_VERIFIED, UNVERIFIED = (
    'PHYSICALLY_VALIDATED', 'SIMULATION_VERIFIED', 'UNVERIFIED')
PHYSICAL_SAFE, SIMULATION_SAFE = 'PHYSICAL_SAFE', 'SIMULATION_SAFE'
STATUSES = (SAFE, COLLISION, UNREACHABLE, UNKNOWN)

# Source wordings that are evidence of a kinematic limit.
_UNREACHABLE_WORDS = {
    'UNREACHABLE', 'ACTUATOR_LIMIT', 'WORKSPACE_LIMIT', 'SURFACE_INACCESSIBLE',
    'LIMIT_VIOLATION', 'KINEMATIC_FAILURE', 'KINEMATIC_UNREACHABLE',
}
_COLLISION_WORDS = {'COLLISION', 'POSE_COLLISION', 'MOTION_COLLISION'}

# Test types
CUBE, SPHERE, STL_PATH, MECHANICAL_LIMIT, MESHPOINT, MESH_SWEEP = (
    'cube', 'sphere', 'stl_path', 'mechanical_limit', 'meshpoint', 'mesh_sweep')
TEST_TYPES = (CUBE, SPHERE, STL_PATH, MECHANICAL_LIMIT, MESHPOINT, MESH_SWEEP)

GRID_SPACING_MM = 1.0           # meshpointLIMITS grid
GRID_ALIGNMENT_MM = 1e-6
PLAUSIBLE_ABS_MM = 10_000.0     # beyond this a coordinate is a data error
_HASH_DECIMALS = 6


def normalize_status(raw: Any, *, verified: bool) -> str:
    """Map any source verdict onto the four learning statuses (never guessing SAFE)."""
    if raw is None:
        return UNKNOWN
    word = str(raw).strip().upper()
    if word in _COLLISION_WORDS:
        return COLLISION
    if word in _UNREACHABLE_WORDS:
        return UNREACHABLE
    if word == SAFE and verified:
        return SAFE
    return UNKNOWN


def classify_error_text(message: Optional[str]) -> Optional[str]:
    """Kinematic wording of a free-text error from the legacy logs/CSVs."""
    if not message:
        return None
    text = str(message)
    if any(t in text for t in ('Z1', 'Z2', 'Z3', 'aktuátor', 'határon')):
        return 'ACTUATOR_LIMIT'
    if 'munkatéren' in text:
        return 'WORKSPACE_LIMIT'
    if 'Alsó félgömb' in text or 'lefelé' in text:
        return 'SURFACE_INACCESSIBLE'
    if 'Ütközés' in text or 'ütközés' in text:
        return 'COLLISION'
    return None


def to_float(value: Any) -> Tuple[Optional[float], bool]:
    """(float or None, ok). Empty/None → (None, True); NaN/inf/garbage → (None, False)."""
    if value is None:
        return None, True
    if isinstance(value, str):
        value = value.strip()
        if value == '' or value.lower() in ('none', 'null'):
            return None, True
    if isinstance(value, bool):
        return float(value), True
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None, False
    if not math.isfinite(number):
        return None, False
    return number, True


def to_bool(value: Any) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ('true', '1', 'yes', 'igen'):
        return True
    if text in ('false', '0', 'no', 'nem'):
        return False
    return None


def _round(values, decimals=_HASH_DECIMALS):
    return [None if v is None else round(float(v), decimals) for v in values]


def digest(payload: Any) -> str:
    text = json.dumps(payload, sort_keys=True, separators=(',', ':'), default=str)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:24]


def state_json(motors=None, head=None) -> Optional[str]:
    """Serialized machine state; None when nothing is known."""
    if motors is None and head is None:
        return None
    return json.dumps({
        'motors': None if motors is None else [float(v) for v in motors],
        'head': None if head is None else [float(v) for v in head],
    }, separators=(',', ':'))


def corexy_from_xy(x: Optional[float], y: Optional[float]):
    """CoreXY belt coordinates with the same rule as ``CoreXYGantry.set_xy``."""
    if x is None or y is None:
        return None, None
    return x + y, x - y


@dataclass
class SampleRecord:
    """One test case. ``None`` = unknown."""
    test_type: str
    origin: str                       # who produced it: engine / log / csv / synthetic ...
    seq: int                          # position inside the run (stable for resume)
    status: str = UNKNOWN
    source_status: Optional[str] = None
    verified: bool = False            # True only for shared-engine results
    # FIX-01 (schema v2): PHYSICALLY_VALIDATED / SIMULATION_VERIFIED / UNVERIFIED
    evidence_level: Optional[str] = None
    # PHYSICAL_SAFE (status SAFE) / SIMULATION_SAFE (status stays UNKNOWN) / None
    safety_class: Optional[str] = None
    generation: Optional[str] = None
    stl_id: Optional[str] = None
    model_version: Optional[str] = None
    local_x: Optional[float] = None
    local_y: Optional[float] = None
    local_z: Optional[float] = None
    normal_x: Optional[float] = None
    normal_y: Optional[float] = None
    normal_z: Optional[float] = None
    machine_x: Optional[float] = None
    machine_y: Optional[float] = None
    machine_z: Optional[float] = None
    corexy_a: Optional[float] = None
    corexy_b: Optional[float] = None
    z1: Optional[float] = None
    z2: Optional[float] = None
    z3: Optional[float] = None
    tilt_deg: Optional[float] = None
    azimuth_deg: Optional[float] = None
    actual_tilt_deg: Optional[float] = None
    actual_azimuth_deg: Optional[float] = None
    position_error_mm: Optional[float] = None
    orientation_error_deg: Optional[float] = None
    prev_state_json: Optional[str] = None
    next_state_json: Optional[str] = None
    motion_type: Optional[str] = None
    layer_id: Optional[int] = None
    segment_id: Optional[str] = None
    island_id: Optional[str] = None
    extruding: Optional[bool] = None
    kinematic_status: Optional[str] = None
    collision_status: Optional[str] = None
    collision_kind: Optional[str] = None
    obstacle_id: Optional[str] = None
    obstacle_distance_mm: Optional[float] = None
    missing_geometry: Optional[str] = None
    reason: Optional[str] = None
    config_id: Optional[str] = None
    rules_version: Optional[str] = None
    software_version: Optional[str] = None
    run_utc: Optional[str] = None
    source_ref: Optional[str] = None  # file:line, engine cache key, ...
    engine_key: Optional[str] = None  # TASK-04 cache key when produced by the engine
    path_group: Optional[str] = None  # samples of one physical path (split unit)
    extra: Dict[str, Any] = field(default_factory=dict)
    invalid_reasons: list = field(default_factory=list)

    # ------------------------------------------------------------------
    NUMERIC = ('local_x', 'local_y', 'local_z', 'normal_x', 'normal_y', 'normal_z',
               'machine_x', 'machine_y', 'machine_z', 'corexy_a', 'corexy_b',
               'z1', 'z2', 'z3', 'tilt_deg', 'azimuth_deg', 'actual_tilt_deg',
               'actual_azimuth_deg', 'position_error_mm', 'orientation_error_deg',
               'obstacle_distance_mm')

    def set_number(self, name: str, value: Any) -> None:
        """Store a numeric field; garbage becomes unknown + invalid flag."""
        number, ok = to_float(value)
        if not ok:
            self.invalid_reasons.append(f'nem véges szám: {name}={value!r}')
        setattr(self, name, number)

    def finalize(self) -> 'SampleRecord':
        """Validate, normalize and derive (never inventing a verdict)."""
        for name in self.NUMERIC:
            value = getattr(self, name)
            if value is not None:
                number, ok = to_float(value)
                if not ok:
                    self.invalid_reasons.append(f'nem véges szám: {name}')
                setattr(self, name, number)
        if self.status not in STATUSES:
            self.source_status = self.source_status or str(self.status)
            self.status = normalize_status(self.status, verified=self.verified)
        if self.evidence_level is None:
            self.evidence_level = SIMULATION_VERIFIED if self.verified else UNVERIFIED
        if not self.verified:
            self.evidence_level = UNVERIFIED
            if self.safety_class == SIMULATION_SAFE:
                self.safety_class = None
        if self.status == SAFE and self.evidence_level != PHYSICALLY_VALIDATED:
            # A simulated "no collision" is not a physical SAFE (FIX-01.2).
            self.source_status = self.source_status or SAFE
            self.status = UNKNOWN
        if self.safety_class == PHYSICAL_SAFE and (self.status != SAFE or
                                                   self.evidence_level != PHYSICALLY_VALIDATED):
            self.safety_class = None
        for name in ('local_x', 'local_y', 'local_z', 'machine_x', 'machine_y',
                     'machine_z', 'z1', 'z2', 'z3'):
            value = getattr(self, name)
            if value is not None and abs(value) > PLAUSIBLE_ABS_MM:
                self.invalid_reasons.append(f'valószerűtlen érték: {name}={value}')
        normal = (self.normal_x, self.normal_y, self.normal_z)
        if all(v is not None for v in normal):
            length = math.sqrt(sum(v * v for v in normal))
            if not 0.999 <= length <= 1.001:
                self.invalid_reasons.append(f'nem egységnyi normálvektor (|n|={length:.6f})')
        if self.tilt_deg is not None and not -1e-9 <= self.tilt_deg <= 180.0 + 1e-9:
            self.invalid_reasons.append(f'dőlésszög tartományon kívül: {self.tilt_deg}')
        if self.corexy_a is None and self.machine_x is not None and self.machine_y is not None:
            self.corexy_a, self.corexy_b = corexy_from_xy(self.machine_x, self.machine_y)
        if self.motion_type is not None:
            self.motion_type = str(self.motion_type).upper()
        for name in ('segment_id', 'island_id'):
            value = getattr(self, name)
            if value is not None:
                setattr(self, name, str(value))
        return self

    # ------------------------------------------------------------------
    def grid_key(self):
        if None in (self.local_x, self.local_y, self.local_z):
            return None, None, None, None
        key = tuple(round(v / GRID_SPACING_MM) * GRID_SPACING_MM
                    for v in (self.local_x, self.local_y, self.local_z))
        aligned = max(abs(a - b) for a, b in zip(key, (self.local_x, self.local_y,
                                                        self.local_z))) <= GRID_ALIGNMENT_MM
        return key[0], key[1], key[2], int(aligned)

    def state_key(self) -> Optional[str]:
        """Digest of the previous machine state (the relevant state of a move)."""
        if self.prev_state_json is None:
            return None
        state = json.loads(self.prev_state_json)
        return digest({k: None if v is None else _round(v) for k, v in state.items()})

    def sample_hash(self) -> str:
        """Identity of the *situation* (for duplicate detection).

        Engine samples reuse the TASK-04 cache key, which already contains
        location, orientation, previous state, nearby material, obstacle
        geometry and configuration. Other samples hash what they know;
        unknown parts stay ``None`` so they cannot collide with known ones.
        """
        if self.engine_key:
            return 'e:' + self.engine_key[:40]
        normal = (self.normal_x, self.normal_y, self.normal_z)
        orientation = (_round(normal, 9) if None not in normal
                       else _round((self.tilt_deg, self.azimuth_deg)))
        return 'l:' + digest({
            'cfg': self.config_id, 'type': self.test_type,
            'local': _round((self.local_x, self.local_y, self.local_z)),
            'machine': _round((self.z1, self.z2, self.z3, self.machine_x, self.machine_y)),
            'orient': orientation, 'state': self.state_key(),
            'motion': self.motion_type,
        })

    def as_row(self) -> Dict[str, Any]:
        row = {f.name: getattr(self, f.name) for f in fields(self)
               if f.name not in ('extra', 'invalid_reasons', 'engine_key')}
        row['verified'] = int(bool(self.verified))
        row['extruding'] = None if self.extruding is None else int(bool(self.extruding))
        gx, gy, gz, aligned = self.grid_key()
        row.update(grid_x=gx, grid_y=gy, grid_z=gz, grid_aligned=aligned,
                   state_key=self.state_key(), sample_hash=self.sample_hash(),
                   valid=0 if self.invalid_reasons else 1,
                   invalid_reason='; '.join(self.invalid_reasons) or None,
                   extra_json=json.dumps(dict(self.extra, engine_key=self.engine_key)
                                         if self.engine_key else self.extra,
                                         ensure_ascii=False, default=str)
                   if (self.extra or self.engine_key) else None)
        return row


def _json_value(value) -> str:
    """``json.dumps`` text of None / str / finite float (fast path helper)."""
    if value is None:
        return 'null'
    if isinstance(value, str):
        return json.dumps(value)
    return repr(float(value))


class LocalSampleHasher:
    """:meth:`SampleRecord.sample_hash` for non-engine samples sharing one
    configuration, test type, normal and motion type (no previous state).

    FAST-CUBE-01 stores ~10⁶ samples per run; this builds the identical JSON
    text without the dict + ``json.dumps`` round trip. Equality with the
    reference is a unit test.
    """

    def __init__(self, *, config_id, test_type, normal, motion_type, state_key=None):
        self._head = '{"cfg":%s,"local":[' % _json_value(config_id)
        self._tail = '],"motion":%s,"orient":[%s],"state":%s,"type":%s}' % (
            _json_value(motion_type),
            ','.join('null' if v is None else repr(round(float(v), 9)) for v in normal),
            _json_value(state_key), _json_value(test_type))

    def __call__(self, local, machine) -> str:
        """``local`` (3) and ``machine`` (z1, z2, z3, machine_x, machine_y):
        finite floats or ``None``."""
        text = ''.join((
            self._head,
            ','.join(['null' if v is None else repr(round(v, _HASH_DECIMALS)) for v in local]),
            '],"machine":[',
            ','.join(['null' if v is None else repr(round(v, _HASH_DECIMALS))
                      for v in machine]),
            self._tail))
        return 'l:' + hashlib.sha256(text.encode('utf-8')).hexdigest()[:24]


def local_sample_hash(*, config_id, test_type, local, machine, normal, motion_type,
                      state_key=None) -> str:
    return LocalSampleHasher(config_id=config_id, test_type=test_type, normal=normal,
                             motion_type=motion_type, state_key=state_key)(
        [None if v is None else float(v) for v in local],
        [None if v is None else float(v) for v in machine])


def join_names(names: Iterable[str]) -> Optional[str]:
    names = [str(n) for n in names if n]
    return ','.join(sorted(set(names))) if names else None
