"""Selectable machine profiles with config-v1.2 as the development default.

``legacy``     – the built-in v2.0.11 geometry, available by explicit selection.
``config-v1.2`` – built from ``config/fiveaxis_machine_geometry_v1_2.json``:
                 Z carriages at (0,0), (400,0), (200,360), plate centre
                 (210, 210), XY 0…420, Z +7…300 (joint centre), plate top 20 mm above the
                 joints, 400×400×5 mm plate, head box
                 30×50×70 mm, gantry X420×Y20×Z20 spanning X and moving in Y.
                 The head is 10 mm toward −Y from the beam center line.

Frames. The configuration world has +Z *down*; the kinematic model keeps its
+Z-up frame with the nozzle plane at Z = 0. Each actuator value q is the
down-positive ball-joint Z reading (joint model Z = −q). X and Y are
shared. ``z_model = z_tip_world − z_world`` once the nozzle tip's world Z is
known; until then nothing given in absolute world Z (the gantry) is placed.
Part coordinates are plate-local, with Z = 0 on the plate top and positive Z
along its normal. The plate top is offset from the joint plane along that
normal. The world-Z component of the offset therefore changes with tilt.

The telescope rays are body-fixed. The configuration says they point to the
plate centre, so the profile takes their directions at the level home pose
from the plate centre toward each carriage. The resulting rays are not 120°
apart (the old profile's assumption). Nothing else is derived.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np

try:
    from . import machine_config as mc
    from . import machine_geometry as mg
    from .collision import CollisionWorld
    from .kinematics import GantryBeam, MachineSimulator, MechanicalGeometry, TriPointBed
    from . import kinematics as _kinematics
except ImportError:  # unittest discovery loads machine modules top-level
    import machine_config as mc
    import machine_geometry as mg
    from collision import CollisionWorld
    from kinematics import GantryBeam, MachineSimulator, MechanicalGeometry, TriPointBed
    import kinematics as _kinematics

LEGACY, CONFIG_V1_2 = 'legacy', 'config-v1.2'
DEFAULT_PROFILE = CONFIG_V1_2
PROFILE_ENV = 'FIVEAXIS_MACHINE_PROFILE'
FROM_CONFIG = object()   # nozzle tip world Z: take head.nozzle_tip_world_z_mm from the file
PROFILES = (LEGACY, CONFIG_V1_2)


@dataclass
class MachineProfile:
    name: str
    machine: MachineSimulator
    registry: Optional[mg.MachineGeometryRegistry]
    world: CollisionWorld
    items: List[mc.ConfigItem] = field(default_factory=list)
    unresolved: List[str] = field(default_factory=list)
    config: Optional[mc.MachineConfig] = None
    nozzle_tip_world_z_mm: Optional[float] = None

    def fresh_machine(self) -> MachineSimulator:
        """A new machine with this profile's geometry (for workers/evaluators)."""
        if self.name == LEGACY:
            return MachineSimulator()
        return build_machine(self.config)

    def model_to_world(self, points) -> np.ndarray:
        """Kinematic model (Z up, nozzle plane 0) → configuration world (Z down)."""
        points = np.array(points, dtype=float, copy=True)
        if self.name == LEGACY:
            return points
        if self.nozzle_tip_world_z_mm is None:
            raise ValueError('A fúvókacsúcs világ-Z helyzete nincs megadva.')
        points[..., 2] = self.nozzle_tip_world_z_mm - points[..., 2]
        return points

    def world_to_model(self, points) -> np.ndarray:
        """Configuration world (Z down) → nozzle-referenced kinematics (Z up)."""
        points = np.array(points, dtype=float, copy=True)
        if self.name == LEGACY:
            return points
        points[..., 2] = mc.world_z_to_internal(points[..., 2], self.nozzle_tip_world_z_mm)
        return points


def legacy_profile() -> MachineProfile:
    """Construct the historical built-in machine and its collision world."""
    return MachineProfile(LEGACY, MachineSimulator(), None, CollisionWorld())


def telescope_rail_angles(points, center) -> Tuple[float, float, float]:
    """Body-fixed ray angles that point from ``center`` to each carriage at home."""
    points = np.asarray(points, dtype=float)
    center = np.asarray(center, dtype=float)
    return tuple(float(math.degrees(math.atan2(p[1] - center[1], p[0] - center[0])))
                 for p in points)


class ProfileError(ValueError):
    """The machine profile is missing, incomplete or invalid.

    Callers must not fall back to built-in default motion limits silently.
    """


def _required_limits(section, key, name):
    limits = (section or {}).get(key)
    if isinstance(limits, dict):
        pair = (limits.get('min'), limits.get('max'))
    elif isinstance(limits, (list, tuple)) and len(limits) == 2:
        pair = tuple(limits)
    else:
        raise ProfileError(f'{name}: hiányzó mozgási határ (a profil nem teljes).')
    try:
        low, high = (float(v) for v in pair)
    except (TypeError, ValueError):
        raise ProfileError(f'{name}: a határ nem szám: {pair!r}.') from None
    if not (math.isfinite(low) and math.isfinite(high) and low < high):
        raise ProfileError(f'{name}: érvénytelen határ {pair!r} (véges, min < max kell).')
    return low, high


def home_actuator_mm(data) -> Optional[float]:
    """Joint Z that puts the level plate top at ``bed.top_face_world_z_mm_at_home``.

    World +Z down: joint world Z = q (+ tip offset); plate top = joint − offset.
    None if the file does not give both the home plate height and the tip Z.
    """
    bed, head = data.get('bed') or {}, data.get('head') or {}
    top, tip = bed.get('top_face_world_z_mm_at_home'), head.get('nozzle_tip_world_z_mm')
    if top is None or tip is None:
        return None
    offset = float(bed.get('plate_top_above_ball_joint_center_mm') or 0.0)
    return float(top) - float(tip) + offset


def gantry_beam(data, workspace) -> Optional[GantryBeam]:
    """TASK-02.6.1 beam model from ``gantry`` (None if the file gives no head offset).

    The beam spans ``spans_axis`` and travels with the head along
    ``travel_axis``. The head's travel along the beam (centre ± length/2) must
    be exactly the configured CoreXY limits of the span axis; any mismatch is a
    ProfileError.
    """
    gantry = data.get('gantry') or {}
    if gantry.get('head_offset_from_beam_mm') is None:
        return None
    spans, travel = gantry.get('spans_axis'), gantry.get('travel_axis')
    if spans not in ('x', 'y') or travel not in ('x', 'y') or spans == travel:
        raise ProfileError(f'gantry: érvénytelen híd-irány (átível: {spans}, mozog: {travel}).')
    try:
        length = float(gantry.get('span_length_mm',
                                  (gantry.get('bounding_box_mm') or {})[spans]))
        beam = GantryBeam(length_mm=length, center_mm=float(gantry['beam_center_world_mm']),
                          head_offset_mm=float(gantry['head_offset_from_beam_mm']),
                          axis=spans)
    except (KeyError, TypeError, ValueError) as exc:
        raise ProfileError(f'gantry: hiányos vagy hibás híd-adat: {exc}') from None
    local = gantry.get('head_local_limits_mm')
    if local is not None and not np.allclose(local, (-length / 2.0, length / 2.0)):
        raise ProfileError(f'gantry.head_local_limits_mm {local} ≠ ±{length / 2.0:g} mm '
                           '(a híd fele hossza).')
    span_limits = workspace[0] if spans == 'x' else workspace[1]
    if not np.allclose(beam.head_limits, span_limits):
        raise ProfileError(f'A fej {spans.upper()}-tartománya a hídon {beam.head_limits} ≠ a '
                           f'CoreXY {spans.upper()}-határ {span_limits}; a konvenciót nem írom '
                           'át automatikusan.')
    return beam


def build_machine(config: mc.MachineConfig) -> MachineSimulator:
    data = config.data
    z = data['z_actuators']
    bed = data['bed']
    corexy = data['corexy']
    actuator = _required_limits(z, 'limits_mm', 'z_actuators.limits_mm')
    workspace = (_required_limits(corexy, 'x_limits_mm', 'corexy.x_limits_mm'),
                 _required_limits(corexy, 'y_limits_mm', 'corexy.y_limits_mm'))
    hardware = (_kinematics._Z_MIN_MM, _kinematics._Z_MAX_MM)
    if actuator[0] < hardware[0] or actuator[1] > hardware[1]:
        # TriPointBed.actuator_limits would clip silently to the built-in range.
        raise ProfileError(f'z_actuators.limits_mm {actuator} kívül esik a szimulátor '
                           f'{hardware} tartományán; csendes levágás nem megengedett.')
    points = np.asarray(z['positions_xy_mm'], dtype=float)
    center = (float(bed['center_world_mm']['x']), float(bed['center_world_mm']['y']))
    telescopes = z.get('telescopes') or {}
    if not (telescopes.get('axis_in_bed_plane') and telescopes.get('points_to_bed_center')):
        raise ValueError('A konfiguráció nem adja meg, hogy a teleszkópok az asztal '
                         'középpontjára mutatnak; a sínirányok nem határozhatók meg.')
    if telescopes.get('length_bounds_mm') is not None:
        raise ValueError('Teleszkóp-hosszkorlátok még nem támogatottak a profilban.')
    geometry = MechanicalGeometry(rail_angles_deg=telescope_rail_angles(points, center))
    platform = bed['size_mm']
    machine_bed = TriPointBed(
        points=points, platform_width=float(platform['x']),
        platform_depth=float(platform['y']),
        actuator_min=actuator[0], actuator_max=actuator[1],
        mechanical_geometry=geometry, level_plate_center_xy=center,
        max_tilt=30.0, enforce_max_tilt=True,
        plate_top_above_joints_mm=float(bed.get('plate_top_above_ball_joint_center_mm') or 0.0))
    machine = MachineSimulator(bed=machine_bed, workspace_x=workspace[0],
                               workspace_y=workspace[1], beam=gantry_beam(data, workspace))
    machine.set_head_xy(*center)
    home = home_actuator_mm(data)
    if home is None:
        home = 0.0
    if not actuator[0] <= home <= actuator[1]:
        raise ProfileError(f'A kiinduló helyzet (Z = {home:g} mm) kívül esik a '
                           f'{actuator[0]:g}…{actuator[1]:g} mm aktuátorhatáron.')
    machine_bed.set_actuators([home, home, home])
    return machine


def config_profile(path=mc.CONFIG_V1_2_PATH, *,
                   nozzle_tip_world_z_mm=FROM_CONFIG) -> MachineProfile:
    """The configuration profile; the legacy profile is not touched.

    ``nozzle_tip_world_z_mm``: default = the file's ``head.nozzle_tip_world_z_mm``
    (derived from the logged movement, see its ``_source``); ``None`` = unknown.
    """
    config = mc.load_machine_config(path)
    if nozzle_tip_world_z_mm is FROM_CONFIG:
        value = (config.data.get('head') or {}).get('nozzle_tip_world_z_mm')
        nozzle_tip_world_z_mm = None if value is None else float(value)
    if not config.z_down:
        raise ValueError('Ez a profil a +Z lefelé konvenciót igényli (séma 1.2).')
    machine = build_machine(config)
    registry = mg.MachineGeometryRegistry.default(machine)
    items = mc.apply_machine_config(registry, config, machine,
                                    nozzle_tip_world_z_mm=nozzle_tip_world_z_mm,
                                    heater_from_head_bbox=True)
    head = registry.get('head_cover').geometry
    size = tuple(head.local_max - head.local_min)
    center_z = float((head.local_max[2] + head.local_min[2]) / 2.0)
    # The built-in head checks (material, plate) use the same configured box.
    world = CollisionWorld(heater_block_size=size, heater_block_offset_z=center_z,
                           head_cover_size=size, head_cover_offset_z=center_z,
                           component_geometry=registry, check_nozzle_plate_penetration=True)
    unresolved = [
        'Asztal XY-eltolódása és yaw-ja döntéskor: UNKNOWN szabadságfok',
        'A híd X-eltolása névlegesen 0; a pontos rögzítés később vizsgálandó',
        'A fűtőblokk névleges geometriája a fejdoboz',
        'Váz: 12 mért profil, középpont (210, 210), világ-Z [−56, 470]; a profilok egyedi helye nincs igazolva (APPROXIMATE)',
        'Keretoszlopok, Z-kocsik, teleszkópok geometriája: MISSING',
        'A teljes fúvókatest és a söpört térfogat ellenőrzéséhez hiányoznak az adatok',
    ]
    if nozzle_tip_world_z_mm is None:
        unresolved.append('A fúvókacsúcs világ-Z helyzete hiányzik; a híd nincs elhelyezve.')
    if config.data['bed'].get('orientation_at_home') != 'MACHINE_AXES_ALIGNED_USER_CONFIRMED':
        unresolved.append('Az asztal otthoni yaw-ja a modellben 0°, megerősítésre vár.')
    return MachineProfile(CONFIG_V1_2, machine, registry, world, items, unresolved, config,
                          nozzle_tip_world_z_mm)


def motion_limits(profile: MachineProfile) -> dict:
    """Motion limits the whole program uses for this profile (one source)."""
    machine = profile.machine
    bed = machine.bed
    return {
        'profile': profile.name,
        'actuator_mm': tuple(float(v) for v in bed.actuator_limits),
        'workspace_x_mm': tuple(float(v) for v in machine.workspace_x),
        'workspace_y_mm': tuple(float(v) for v in machine.workspace_y),
        'max_tilt_deg': float(bed.max_tilt),
        'max_tilt_enforced': bool(bed.enforce_max_tilt),
        'plate_top_above_joints_mm': float(getattr(bed, 'plate_top_above_joints_mm', 0.0)),
        'source': (str(profile.config.path) if profile.config is not None
                   else 'beépített (MachineSimulator)'),
    }


def validate_profile(profile: MachineProfile) -> MachineProfile:
    """Raise ProfileError unless every subsystem can use this profile as is."""
    problems = []
    machine = getattr(profile, 'machine', None)
    if machine is None or getattr(machine, 'bed', None) is None:
        raise ProfileError(f'{profile.name}: nincs gépmodell.')
    if profile.world is None:
        problems.append('nincs ütközési világ')
    bed = machine.bed
    raw = (float(bed.actuator_min), float(bed.actuator_max))
    effective = tuple(float(v) for v in bed.actuator_limits)
    if not all(math.isfinite(v) for v in raw) or raw[0] >= raw[1]:
        problems.append(f'érvénytelen aktuátorhatár {raw}')
    elif effective != raw:
        problems.append(f'az aktuátorhatár {raw} csendben {effective}-ra szűkülne')
    for axis, pair in (('X', machine.workspace_x), ('Y', machine.workspace_y)):
        low, high = (float(v) for v in pair)
        if not (math.isfinite(low) and math.isfinite(high) and low < high):
            problems.append(f'érvénytelen {axis} munkatér {pair}')
    if not (math.isfinite(float(bed.max_tilt)) and bed.max_tilt > 0):
        problems.append(f'érvénytelen dőléshatár {bed.max_tilt}')
    if profile.name != LEGACY:
        if profile.config is None:
            problems.append('hiányzik a konfiguráció')
        else:
            data = profile.config.data
            try:
                configured = _required_limits(data.get('z_actuators'), 'limits_mm',
                                              'z_actuators.limits_mm')
                if configured != raw:
                    problems.append(f'a gép aktuátorhatára {raw} ≠ konfiguráció {configured}')
            except ProfileError as exc:
                problems.append(str(exc))
            offset = (data.get('bed') or {}).get('plate_top_above_ball_joint_center_mm')
            if offset is not None and not math.isclose(
                    float(offset), float(bed.plate_top_above_joints_mm)):
                problems.append('a csukló–asztalfelület eltolás eltér a konfigurációtól')
    try:
        valid, errors = bed.validate_actuators()
        if not valid:
            problems.append('a kiinduló helyzet érvénytelen: ' + '; '.join(errors))
    except Exception as exc:  # pragma: no cover - defensive
        problems.append(f'a kiinduló helyzet nem ellenőrizhető: {exc}')
    if problems:
        raise ProfileError(f'A(z) {profile.name} gépprofil nem használható: '
                           + '; '.join(problems))
    return profile


def load_active_profile(name: Optional[str] = None, **kwargs) -> MachineProfile:
    """Load and validate; every failure becomes ProfileError (no silent fallback)."""
    name = resolve_profile_name(name)
    try:
        profile = load_profile(name, **kwargs)
    except ProfileError:
        raise
    except Exception as exc:
        raise ProfileError(f'A(z) {name} gépprofil nem tölthető be: '
                           f'{type(exc).__name__}: {exc}') from exc
    return validate_profile(profile)


SELECTED_EXPLICIT, SELECTED_ENVIRONMENT, SELECTED_DEFAULT = 'explicit', 'environment', 'default'


def resolve_profile_selection(explicit: Optional[str] = None, environ=None) -> Tuple[str, str]:
    """(name, source) of the selection; the one rule of GUI, headless and libraries.

    Order: explicit argument (anything but ``None``) → ``$FIVEAXIS_MACHINE_PROFILE``
    (when the variable exists) → ``DEFAULT_PROFILE`` (config-v1.2). An empty or unknown
    name is *not* replaced by a default: ``load_profile`` rejects it with ProfileError, so
    the legacy profile is only ever used when it is named explicitly.
    """
    import os
    environ = os.environ if environ is None else environ
    if explicit is not None:
        return explicit, SELECTED_EXPLICIT
    if PROFILE_ENV in environ:
        return environ[PROFILE_ENV], SELECTED_ENVIRONMENT
    return DEFAULT_PROFILE, SELECTED_DEFAULT


def resolve_profile_name(explicit: Optional[str] = None, environ=None) -> str:
    """Selection order: explicit argument → $FIVEAXIS_MACHINE_PROFILE → config-v1.2."""
    return resolve_profile_selection(explicit, environ)[0]


def select_profile(selection=None) -> MachineProfile:
    """Validated profile for library callers: ``None`` / name / ``MachineProfile``.

    ``None`` follows the shared selection rule. A profile object is validated, not
    reloaded, so callers that already hold the engine's profile keep its identity.
    """
    if isinstance(selection, MachineProfile):
        return validate_profile(selection)
    if selection is not None and not isinstance(selection, str):
        raise ProfileError(f'Gépprofil-név vagy MachineProfile kell, nem {type(selection).__name__}.')
    return load_active_profile(selection)


def profile_identity(profile: MachineProfile, machine=None, *, world=None) -> dict:
    """Configuration identifier and fingerprints of a profile (JSON-safe).

    ``machine`` may be a copy (state isolation). A separate collision world can
    be supplied to report the geometry actually used. The config ID always
    identifies the registered profile.
    """
    try:
        from . import path_point_evaluator as ppe
    except ImportError:
        import path_point_evaluator as ppe
    import hashlib
    import json
    machine = profile.machine if machine is None else machine
    config_sha = profile.config.sha256 if profile.config is not None else None
    profile_machine = ppe.machine_config_fingerprint(profile.machine)
    profile_world = ppe.world_fingerprint(profile.world)
    payload = {'profile': profile.name, 'config_sha256': config_sha,
               'machine': profile_machine, 'world': profile_world}
    config_id = 'mcfg-' + hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]
    used = ppe.machine_config_fingerprint(machine)
    overridden_world = world is not None and world is not profile.world
    used_world = ppe.world_fingerprint(world) if overridden_world else profile_world
    identity = {
        'machine_profile': profile.name,
        'profile_config_id': config_id,
        'config_sha256': config_sha,
        'profile_source': (str(profile.config.path) if profile.config is not None
                           else 'beépített (MachineSimulator)'),
        'profile_machine_fingerprint': profile_machine,
        'machine_fingerprint': used,
        'world_fingerprint': used_world,
        'matches_profile': used == profile_machine and used_world == profile_world,
    }
    if overridden_world:
        identity['profile_world_fingerprint'] = profile_world
    return identity


FRAME_CONTRACT = 'EXFIX_01_COORDINATE_FRAMES_V1'


def plate_frame(profile: MachineProfile, motors=None) -> dict:
    """The separate Z quantities of one bed pose (a fresh machine; nothing is moved).

    * actuator q (Z1–Z3): ball-joint centre Z, down-positive, measured from the
      nozzle-tip world Z; joint machine Z = −q.
    * machine frame: the kinematic model (X/Y CoreXY, +Z up, nozzle-tip plane Z = 0);
      ``kinematics.py`` calls its points "world".
    * configuration world (config profiles only): +Z down,
      z_world = nozzle_tip_world_z_mm − z_machine.
    * plate-local frame: origin at the plate-top centre, Z = 0 on the plate top,
      +Z along the plate normal.
    * joint → plate offset: ``plate_top_above_joints_mm`` along the plate normal; its
      machine-Z component is offset · n_z, so it changes with tilt.
    """
    machine = profile.fresh_machine()
    bed = machine.bed
    if motors is not None:
        bed.set_actuators(np.asarray(motors, dtype=float))
    q = np.asarray(bed.motors, dtype=float).copy()
    state = bed.forward_kinematics()
    top = np.asarray(state.reference_point_world, dtype=float)
    normal = np.asarray(state.normal, dtype=float)
    joints = np.asarray(bed.carriage_joints(), dtype=float)
    offset = float(bed.plate_top_above_joints_mm)
    frame = {
        'contract': FRAME_CONTRACT, 'profile': profile.name,
        'actuators_q_mm': q.tolist(),
        'joint_machine_z_mm': joints[:, 2].tolist(),
        'plate_top_center_machine_mm': top.tolist(),
        'plate_normal_machine': normal.tolist(),
        'tilt_deg': float(state.tilt_deg), 'azimuth_deg': float(state.rotation_deg),
        'joint_to_plate_offset_mm': offset,
        'joint_to_plate_distance_along_normal_mm': [float(np.dot(top - j, normal))
                                                    for j in joints],
        'joint_to_plate_offset_machine_z_mm': offset * float(normal[2]),
        'nozzle_tip_machine_z_mm': 0.0,
    }
    if profile.name != LEGACY and profile.nozzle_tip_world_z_mm is not None:
        frame['nozzle_tip_world_z_mm'] = float(profile.nozzle_tip_world_z_mm)
        frame['joint_world_z_mm'] = profile.model_to_world(joints)[:, 2].tolist()
        frame['plate_top_center_world_z_mm'] = float(profile.model_to_world(top)[2])
    return frame


def coordinate_frames(profile: MachineProfile) -> dict:
    """Named coordinate contract of a profile (EXFIX-01): JSON-safe, profile untouched."""
    machine = profile.fresh_machine()
    bed = machine.bed
    home = [float(v) for v in bed.motors]
    config = profile.config.data if profile.config is not None else {}
    tip = profile.nozzle_tip_world_z_mm if profile.name != LEGACY else None
    tip_source = str((config.get('head') or {}).get('nozzle_tip_world_z_source') or '')
    world = None
    if profile.name != LEGACY:
        world = {'z_direction': 'lefelé pozitív (+Z le)',
                 'relation': 'z_world = nozzle_tip_world_z_mm − z_machine; X, Y közös',
                 'nozzle_tip_world_z_mm': tip,
                 'plate_top_world_z_at_home_config_mm':
                     (config.get('bed') or {}).get('top_face_world_z_mm_at_home')}
    return {
        'contract': FRAME_CONTRACT,
        'actuator_q': {
            'symbols': 'Z1, Z2, Z3', 'unit': 'mm',
            'meaning': 'gömbcsukló-középpont Z-je, lefelé pozitív, a fúvókacsúcs világ-Z-jéhez '
                       'mérve',
            'to_machine_z': 'z_joint_machine = −q',
            'limits_mm': [float(v) for v in bed.actuator_limits], 'home_mm': home},
        'machine_frame': {
            'axes': 'X, Y = CoreXY; +Z felfelé', 'z_zero': 'fúvókacsúcs síkja',
            'note': 'a kinematics.py „world” pontjai ebben a keretben vannak',
            'workspace_x_mm': [float(v) for v in machine.workspace_x],
            'workspace_y_mm': [float(v) for v in machine.workspace_y]},
        'config_world_frame': world,
        'plate_local_frame': {
            'origin': 'asztalfelület középpontja', 'z_zero': 'asztalfelület',
            'plus_z': 'asztalnormális', 'xy': 'az asztal síkjában (vízszintes otthoni pózban '
                                             'a gép X/Y tengelyeivel párhuzamos)',
            'plate_size_mm': [float(bed.platform_width), float(bed.platform_depth)]},
        'nozzle_reference': {
            'tcp': 'fúvókacsúcs', 'machine_z_mm': 0.0, 'world_z_mm': tip,
            'source': tip_source.split(' ', 1)[0] if tip_source else
            ('beépített (legacy: nincs konfigurációs világ)' if profile.name == LEGACY
             else 'UNKNOWN')},
        'joint_to_plate_offset': {
            'distance_mm': float(bed.plate_top_above_joints_mm),
            'direction': 'asztalnormális mentén (nem állandó világ-Z eltolás)',
            'machine_z_component': 'offset · n_z = offset · cos(dőlés)'},
        'tilt_limit': {'max_tilt_deg': float(bed.max_tilt),
                       'enforced': bool(bed.enforce_max_tilt)},
        'home': plate_frame(profile, home),
    }


def profile_report(profile: MachineProfile, machine=None, *, world=None) -> dict:
    """Identity + motion limits + collision setup, written into every result."""
    try:
        from . import path_point_evaluator as ppe
    except ImportError:
        import path_point_evaluator as ppe
    machine = profile.machine if machine is None else machine
    world = profile.world if world is None else world
    bed = machine.bed
    report = profile_identity(profile, machine, world=world)
    report.update({
        'actuator_limits_mm': [float(v) for v in bed.actuator_limits],
        'actuator_reference': 'gömbcsukló-középpont (Z1–Z3)',
        'workspace_x_mm': [float(v) for v in machine.workspace_x],
        'workspace_y_mm': [float(v) for v in machine.workspace_y],
        'plate_top_above_joints_mm': float(getattr(bed, 'plate_top_above_joints_mm', 0.0)),
        'max_tilt_deg': float(bed.max_tilt),
        'max_tilt_enforced': bool(getattr(bed, 'enforce_max_tilt', False)),
        'coordinate_frame': ('kinematikai modell: +Z felfelé, a fúvókasík Z = 0; '
                             'Z1–Z3 a csukló lefelé pozitív értéke'),
        'plate_local_z_reference': 'asztalfelület Z = 0, +Z az asztal normálja mentén',
        'coordinate_frames': coordinate_frames(profile),
    })
    if profile.name != LEGACY:
        tip_z = profile.nozzle_tip_world_z_mm
        report['nozzle_tip_world_z_mm'] = tip_z
        report['world_frame_note'] = ('a konfiguráció világa +Z lefelé; '
                                      'world_z = nozzle_tip_world_z_mm − model_z'
                                      if tip_z is not None else
                                      'a konfiguráció világa +Z lefelé; a fúvókareferencia ismeretlen')
    if world is not None:
        report['collision_geometry_coverage'] = ppe.geometry_coverage(world)
    registry = getattr(world, 'component_geometry', None)
    if registry is not None:
        report['collision_parts'] = {
            spec.component_id: {'status': spec.status, 'clearance_mm': spec.clearance_mm}
            for spec in registry}
        report['clearance_pair_rule'] = mg.CLEARANCE_PAIR_RULE
        report['clearance_tolerance_mm'] = registry.clearance_tolerance_mm
    return report


def load_profile(name: Optional[str] = None, **kwargs) -> MachineProfile:
    """Unvalidated profile by name (``None``: shared selection rule).

    An unknown, empty or non-string name raises ProfileError (a ValueError): there is
    no fallback to another profile.
    """
    name = resolve_profile_name(name)
    if name == LEGACY:
        return legacy_profile()
    if name == CONFIG_V1_2:
        return config_profile(**kwargs)
    raise ProfileError(f'Ismeretlen gépprofil: {name!r} (választható: {", ".join(PROFILES)}); '
                       'nincs visszaesés más profilra.')


QUALIFIED, NOT_QUALIFIED = 'QUALIFIED', 'NOT_QUALIFIED'


def collision_safety_qualification(profile: MachineProfile) -> dict:
    """Qualify collision safety only on verified geometry.

    QUALIFIED needs physically validated mechanics and every registered part
    MODELED from measured, physically validated geometry. Anything else –
    approximate boxes, user-supplied bounding boxes, missing parts – leaves
    the profile NOT_QUALIFIED; its collision results are diagnostics only.
    """
    registry = profile.registry or mg.MachineGeometryRegistry.default(profile.machine)
    verified, unverified = [], []
    for spec in registry:
        ok = (spec.status == mg.MODELED and spec.credibility == mg.CRED_MEASURED
              and spec.physically_validated)
        (verified if ok else unverified).append(
            (spec.component_id, spec.status, spec.credibility))
    mechanics = bool(profile.machine.bed.mechanical_geometry.validated)
    verdict = QUALIFIED if (mechanics and not unverified) else NOT_QUALIFIED
    reasons = []
    if not mechanics:
        reasons.append('a mechanika nincs fizikailag validálva')
    if unverified:
        reasons.append(f'{len(unverified)} alkatrész geometriája nem igazolt')
    if profile.name == CONFIG_V1_2 and profile.nozzle_tip_world_z_mm is None:
        reasons.append('a fúvókacsúcs világ-Z helyzete hiányzik')
    return {'profile': profile.name, 'verdict': verdict, 'reasons': reasons,
            'verified': verified, 'unverified': unverified}
