"""STRAND-01: provisional machine dynamics (speeds and accelerations), kept apart from the geometry.

The validated machine geometry (``config/fiveaxis_machine_geometry_v1_2.json``) is not touched.
The dynamics of a machine profile live in their own file,
``config/machine_dynamics/<machine_profile>.json`` (contract FIVEAXIS_MACHINE_DYNAMICS_V1), which
names the profile and the SHA-256 of the geometry file it was written for; a profile whose geometry
file differs is refused (``DynamicsError('GEOMETRY_CONFIG_MISMATCH')``), so dynamics never silently
move to another machine. Values can be overridden for one run (``MachineDynamics.overridden``); the
record then says which.

Every value is PROVISIONAL: given by the owner, not measured, and it requires physical calibration.
Jerk, the extruder flow limit and the controller's time law are unknown, so nothing here is a time
certificate: M20 keeps TIME_LAW_UNRESOLVED.

Estimate (``joint_linear_time_s``): a JOINT_LINEAR move q(t) = q0 + u(t)·(q1 − q0) over
q = (X, Y, Z1, Z2, Z3), with one trapezoidal law for u (no jerk limit). Limits: the XY resultant
speed, the X and Y accelerations, each Z actuator's speed and acceleration. Then
u' ≤ min v_i / |Δq_i| and u'' ≤ min a_i / |Δq_i|, and the time of the trapezoid over u ∈ [0, 1]
is exact for that law. It is an estimate for comparing poses (ESTIMATE_PROVISIONAL), not a motion
certificate.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
from pathlib import Path
from typing import Optional, Tuple

CONTRACT = 'FIVEAXIS_MACHINE_DYNAMICS_V1'
DYNAMICS_DIR = Path(__file__).resolve().parents[3] / 'config' / 'machine_dynamics'
PROVISIONAL, OVERRIDDEN = 'PROVISIONAL', 'OVERRIDDEN'
TIME_LAW = 'TRAPEZOID_JOINT_LINEAR_PROVISIONAL_V1'
ESTIMATE = 'ESTIMATE_PROVISIONAL'
UNKNOWN_QUANTITIES = ('jerk_mm_s3', 'extruder_volumetric_flow_mm3_s', 'controller_time_law')
_FIELDS = ('xy_nominal_mm_s', 'xy_max_resultant_mm_s', 'x_accel_mm_s2', 'y_accel_mm_s2',
           'z_nominal_mm_s', 'z_max_mm_s', 'z_accel_mm_s2')


class DynamicsError(ValueError):
    def __init__(self, code, **detail):
        self.code = code
        self.detail = {'code': code, **detail}
        super().__init__(f'Gépdinamika: {code}' + (f' {detail}' if detail else ''))


def _positive(name, value):
    v = float(value)
    if not math.isfinite(v) or v <= 0.0:
        raise DynamicsError('INVALID_VALUE', field=name, value=value)
    return v


@dataclass(frozen=True)
class MachineDynamics:
    machine_profile: str
    xy_nominal_mm_s: Tuple[float, float] = (60.0, 120.0)
    xy_max_resultant_mm_s: float = 120.0
    x_accel_mm_s2: float = 18000.0
    y_accel_mm_s2: float = 12000.0
    z_nominal_mm_s: Tuple[float, float] = (10.0, 25.0)
    z_max_mm_s: Tuple[float, float, float] = (25.0, 25.0, 25.0)
    z_accel_mm_s2: Tuple[float, float, float] = (2000.0, 2000.0, 2000.0)
    geometry_config_sha256: Optional[str] = None
    source: str = ''
    status: dict = field(default_factory=lambda: dict.fromkeys(_FIELDS, PROVISIONAL))

    def __post_init__(self):
        pairs = {'xy_nominal_mm_s': 2, 'z_nominal_mm_s': 2, 'z_max_mm_s': 3, 'z_accel_mm_s2': 3}
        for name, count in pairs.items():
            values = tuple(_positive(name, v) for v in getattr(self, name))
            if len(values) != count:
                raise DynamicsError('INVALID_VALUE', field=name, value=getattr(self, name))
            object.__setattr__(self, name, values)
        for name in ('xy_max_resultant_mm_s', 'x_accel_mm_s2', 'y_accel_mm_s2'):
            object.__setattr__(self, name, _positive(name, getattr(self, name)))
        lo, hi = self.xy_nominal_mm_s
        if lo > hi or hi > self.xy_max_resultant_mm_s:
            raise DynamicsError('NOMINAL_ABOVE_MAXIMUM', axis='XY')
        lo, hi = self.z_nominal_mm_s
        if lo > hi or hi > min(self.z_max_mm_s):
            raise DynamicsError('NOMINAL_ABOVE_MAXIMUM', axis='Z')
        if set(self.status) != set(_FIELDS):
            raise DynamicsError('INVALID_STATUS', status=self.status)

    # -- records
    def to_json(self) -> dict:
        out = {'contract': CONTRACT, **asdict(self)}
        out['status'] = dict(sorted(self.status.items()))
        out['unknown'] = list(UNKNOWN_QUANTITIES)
        out['time_law'] = TIME_LAW
        return out

    def sha256(self) -> str:
        text = json.dumps(self.to_json(), sort_keys=True, separators=(',', ':'))
        return hashlib.sha256(text.encode('utf-8')).hexdigest()

    @property
    def provisional(self) -> bool:
        return any(s != 'MEASURED' for s in self.status.values())

    def overridden(self, **values) -> 'MachineDynamics':
        """A copy with some values replaced for one run; their status becomes OVERRIDDEN."""
        unknown = sorted(set(values) - set(_FIELDS))
        if unknown:
            raise DynamicsError('UNKNOWN_FIELD', fields=unknown)
        status = dict(self.status)
        status.update(dict.fromkeys(values, OVERRIDDEN))
        data = {**{k: getattr(self, k) for k in _FIELDS}, **values}
        return MachineDynamics(self.machine_profile, **data,
                               geometry_config_sha256=self.geometry_config_sha256,
                               source=self.source, status=status)

    @classmethod
    def from_json(cls, data: dict) -> 'MachineDynamics':
        if not isinstance(data, dict) or data.get('contract') != CONTRACT:
            raise DynamicsError('CONTRACT_MISMATCH', contract=getattr(data, 'get', dict)(
                'contract'))
        try:
            xy, z = data['xy'], data['z_actuators']
            values = dict(
                xy_nominal_mm_s=tuple(xy['nominal_speed_mm_s']),
                xy_max_resultant_mm_s=xy['max_resultant_speed_mm_s'],
                x_accel_mm_s2=xy['acceleration_mm_s2']['x'],
                y_accel_mm_s2=xy['acceleration_mm_s2']['y'],
                z_nominal_mm_s=tuple(z['nominal_speed_mm_s']),
                z_max_mm_s=tuple(z['max_speed_mm_s'][k] for k in ('z1', 'z2', 'z3')),
                z_accel_mm_s2=tuple(z['acceleration_mm_s2'][k] for k in ('z1', 'z2', 'z3')))
        except (KeyError, TypeError) as exc:
            raise DynamicsError('MISSING_FIELD', missing=str(exc)) from None
        file_status = data.get('status', PROVISIONAL)
        if file_status not in (PROVISIONAL, 'MEASURED'):
            raise DynamicsError('INVALID_STATUS', status=file_status)
        return cls(str(data['machine_profile']), **values,
                   geometry_config_sha256=data.get('geometry_config_sha256'),
                   source=str(data.get('source', '')),
                   status=dict.fromkeys(_FIELDS, file_status))


def dynamics_path(machine_profile: str) -> Path:
    return DYNAMICS_DIR / f'{machine_profile}.json'


def load_dynamics(profile=None, *, machine_profile: Optional[str] = None,
                  path=None) -> MachineDynamics:
    """The dynamics of a machine profile (a ``MachineProfile`` or its name).

    With a ``MachineProfile`` the geometry file must be the one the dynamics were written for."""
    name = machine_profile or getattr(profile, 'name', None) or 'config-v1.2'
    source = Path(path) if path is not None else dynamics_path(name)
    if not source.is_file():
        raise DynamicsError('NO_DYNAMICS_FOR_PROFILE', machine_profile=name, path=str(source))
    try:
        data = json.loads(source.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise DynamicsError('UNREADABLE', path=str(source), reason=str(exc)[:120]) from None
    dynamics = MachineDynamics.from_json(data)
    if dynamics.machine_profile != name:
        raise DynamicsError('MACHINE_PROFILE_MISMATCH', expected=name,
                            actual=dynamics.machine_profile)
    config = getattr(profile, 'config', None)
    if config is not None and dynamics.geometry_config_sha256 != config.sha256:
        raise DynamicsError('GEOMETRY_CONFIG_MISMATCH', expected=config.sha256,
                            actual=dynamics.geometry_config_sha256)
    return dynamics


# ------------------------------------------------------------------ estimate
def trapezoid_time_s(distance, v_max, a_max) -> float:
    """Time over ``distance`` from rest to rest with speed ≤ v_max and |acceleration| ≤ a_max."""
    d, v, a = abs(float(distance)), float(v_max), float(a_max)
    if d == 0.0:
        return 0.0
    if v * v / a >= d:                       # never reaches v_max: triangle
        return 2.0 * math.sqrt(d / a)
    return d / v + v / a


def joint_linear_time_s(q0, q1, dynamics: MachineDynamics) -> dict:
    """Estimated time of a JOINT_LINEAR move between (X, Y, Z1, Z2, Z3) states (see module doc)."""
    q0, q1 = [float(v) for v in q0], [float(v) for v in q1]
    if len(q0) != 5 or len(q1) != 5 or not all(map(math.isfinite, q0 + q1)):
        raise DynamicsError('INVALID_STATE', q0=q0, q1=q1)
    dq = [b - a for a, b in zip(q0, q1)]
    speed, accel, limiting = math.inf, math.inf, {}
    xy = math.hypot(dq[0], dq[1])
    rows = [('XY', xy, dynamics.xy_max_resultant_mm_s, None),
            ('X', abs(dq[0]), None, dynamics.x_accel_mm_s2),
            ('Y', abs(dq[1]), None, dynamics.y_accel_mm_s2)]
    rows += [(f'Z{i + 1}', abs(dq[2 + i]), dynamics.z_max_mm_s[i], dynamics.z_accel_mm_s2[i])
             for i in range(3)]
    for axis, d, v, a in rows:
        if d == 0.0:
            continue
        if v is not None and v / d < speed:
            speed, limiting['speed'] = v / d, axis
        if a is not None and a / d < accel:
            accel, limiting['acceleration'] = a / d, axis
    if speed == math.inf and accel == math.inf:
        return {'time_s': 0.0, 'status': ESTIMATE, 'time_law': TIME_LAW, 'limiting': {}}
    if accel == math.inf:                    # only the XY resultant (pure XY needs X or Y accel)
        raise DynamicsError('NO_ACCELERATION_LIMIT')
    return {'time_s': trapezoid_time_s(1.0, speed, accel), 'status': ESTIMATE,
            'time_law': TIME_LAW, 'limiting': limiting,
            'provisional': dynamics.provisional}
