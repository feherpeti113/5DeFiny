"""TASK-02.1 / CFG: load the user's machine geometry configuration (JSON).

The configuration supplies part dimensions that were missing from the
registry. It is *not* a validated safety envelope and some of its values
come from an older machine version, so it is applied conservatively:

* ``APPLIED``           – unambiguous part geometry, placed in the part's own
                          frame (head bounding box, bed thickness, clearances);
* ``STORED_NOT_USED``   – supplied, but the pose/sign/convention needed to use
                          it is unknown (gantry pose, v1.1 joint offset, …);
* ``CONFLICT``          – differs from the active kinematic machine profile;
                          the kinematics are **never** changed from here;
* ``MATCHES``           – equals the active profile;
* ``NOT_PROVIDED``      – null / UNKNOWN in the file.

Nothing marked UNKNOWN is turned into a usable value.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

try:
    from . import machine_geometry as mg
except ImportError:  # unittest discovery loads machine modules top-level
    import machine_geometry as mg

SUPPORTED_SCHEMAS = ('1.1', '1.2')
CONFIG_DIR = Path(__file__).resolve().parents[3] / 'config'
DEFAULT_CONFIG_PATH = CONFIG_DIR / 'machine_geometry_config.json'          # schema 1.1
CONFIG_V1_2_PATH = CONFIG_DIR / 'fiveaxis_machine_geometry_v1_2.json'     # schema 1.2

APPLIED, STORED, CONFLICT, MATCHES, NOT_PROVIDED = (
    'APPLIED', 'STORED_NOT_USED', 'CONFLICT', 'MATCHES', 'NOT_PROVIDED')


@dataclass(frozen=True)
class MachineConfig:
    data: Dict[str, Any]
    path: Optional[str]
    sha256: str

    @property
    def schema_version(self):
        return self.data['schema_version']

    @property
    def z_down(self) -> bool:
        convention = self.data.get('coordinate_convention') or {}
        return convention.get('z_axis_positive_direction') == 'down'

    @property
    def truncated(self) -> bool:
        return str(self.data.get('input_completeness', '')).startswith('TRUNCATED')


@dataclass(frozen=True)
class ConfigItem:
    key: str
    outcome: str
    detail: str


def _number(value, name, *, positive=False, allow_none=False):
    if value is None and allow_none:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(float(value)):
        raise ValueError(f'{name}: véges szám szükséges, kapott: {value!r}')
    value = float(value)
    if positive and value <= 0:
        raise ValueError(f'{name}: pozitív szám szükséges, kapott: {value}')
    return value


def _box(section, name):
    box = section.get('bounding_box_mm') if section else None
    if box is None:
        return None
    return tuple(_number(box.get(axis), f'{name}.bounding_box_mm.{axis}', positive=True)
                 for axis in ('x', 'y', 'z'))


def _validate(data):
    if not isinstance(data, dict):
        raise ValueError('A gépkonfiguráció JSON-objektum legyen.')
    if str(data.get('schema_version')) not in SUPPORTED_SCHEMAS:
        raise ValueError(f'Nem támogatott sémaverzió: {data.get("schema_version")!r}')
    if data.get('units') != 'mm':
        raise ValueError(f'A konfiguráció mértékegysége mm legyen, kapott: {data.get("units")!r}')
    head, bed = data.get('head') or {}, data.get('bed') or {}
    _box(head, 'head')
    _box(head.get('heater_block') or {}, 'head.heater_block')
    _box(data.get('gantry') or {}, 'gantry')
    _number(head.get('nozzle_tip_to_head_bottom_distance_mm'),
            'head.nozzle_tip_to_head_bottom_distance_mm', allow_none=True)
    _number(head.get('nozzle_diameter_mm'), 'head.nozzle_diameter_mm', positive=True,
            allow_none=True)
    size = bed.get('size_mm') or {}
    for axis in ('x', 'y', 'thickness'):
        if axis in size:
            _number(size[axis], f'bed.size_mm.{axis}', positive=True, allow_none=True)
    offset = _number(bed.get('plate_top_above_ball_joint_center_mm'),
                     'bed.plate_top_above_ball_joint_center_mm', allow_none=True)
    if offset is not None and offset < 0:
        raise ValueError('bed.plate_top_above_ball_joint_center_mm nem lehet negatív '
                         '(a felület a csuklósík fölött van).')
    _frame_structure(data.get('frame') or {})
    _clearance_policy(data.get('collision_clearance'))
    clearance = (data.get('frame') or {}).get('minimum_clearance_mm')
    if clearance is not None and _number(clearance, 'frame.minimum_clearance_mm') < 0:
        raise ValueError('frame.minimum_clearance_mm nem lehet negatív.')
    positions = (data.get('z_actuators') or {}).get('positions_xy_mm')
    if positions is not None:
        array = np.asarray(positions, dtype=float)
        if array.shape != (3, 2) or not np.isfinite(array).all():
            raise ValueError('z_actuators.positions_xy_mm három véges XY pont legyen.')
    return data


def _frame_structure(frame):
    """Validated profile-frame description, or None if the file gives none.

    Returns (outer (x, y, z), profile size, local xy limits, placement dict).
    Placement values may be None: then the frame cannot be put in the world.
    """
    outer = _box({'bounding_box_mm': frame.get('outer_bounding_box_mm')}, 'frame.outer') \
        if frame.get('outer_bounding_box_mm') is not None else None
    if outer is None:
        return None
    section = frame.get('profile_cross_section_mm') or {}
    a = _number(section.get('a'), 'frame.profile_cross_section_mm.a', positive=True)
    b = _number(section.get('b'), 'frame.profile_cross_section_mm.b', positive=True)
    if not math.isclose(a, b):
        raise ValueError('frame: csak négyzetes profil támogatott.')
    if frame.get('profile_count') != 12:
        raise ValueError('frame.profile_count: a téglatest-élváz 12 profilból áll.')
    if min(outer) <= 2 * a:
        raise ValueError('frame: a külső méret legyen nagyobb két profilszélességnél.')
    limits = frame.get('local_xy_limits_mm') or {}
    for index, axis in enumerate(('x', 'y')):
        pair = limits.get(axis)
        if pair is None:
            continue
        low, high = (_number(v, f'frame.local_xy_limits_mm.{axis}') for v in pair)
        if not math.isclose(high - low, outer[index]):
            raise ValueError(f'frame.local_xy_limits_mm.{axis}: a tartomány ({high - low:g}) '
                             f'nem egyezik a külső mérettel ({outer[index]:g}).')
        if not math.isclose(low + high, 0.0, abs_tol=1e-9):
            raise ValueError(f'frame.local_xy_limits_mm.{axis}: az XY-nullpont a váz '
                             'középpontja, a tartomány legyen szimmetrikus.')
    placement = frame.get('world_placement') or {}
    center = placement.get('center_xy_world_mm')
    if center is not None:
        center = (_number(center.get('x'), 'frame.world_placement.center_xy_world_mm.x'),
                  _number(center.get('y'), 'frame.world_placement.center_xy_world_mm.y'))
    top = _number(placement.get('top_face_world_z_mm'),
                  'frame.world_placement.top_face_world_z_mm', allow_none=True)
    bottom = _number(placement.get('bottom_face_world_z_mm'),
                     'frame.world_placement.bottom_face_world_z_mm', allow_none=True)
    if top is not None and bottom is not None and not math.isclose(bottom - top, outer[2]):
        raise ValueError('frame.world_placement: alsó − felső sík ≠ a váz Z-mérete '
                         '(világ +Z lefelé).')
    return outer, a, limits, {'center_xy': center, 'top_z': top, 'bottom_z': bottom}


def _clearance_policy(section):
    """Validated (clearance, tolerance, planned pairs), or None if not given."""
    if section is None:
        return None
    value = _number(section.get('structural_clearance_mm'),
                    'collision_clearance.structural_clearance_mm')
    if value < 0:
        raise ValueError('collision_clearance.structural_clearance_mm nem lehet negatív.')
    rule = section.get('pair_rule')
    if rule != mg.CLEARANCE_PAIR_RULE:
        raise ValueError(f'collision_clearance.pair_rule: csak {mg.CLEARANCE_PAIR_RULE!r} '
                         f'támogatott (a pár hézaga a nagyobbik), kapott: {rule!r}.')
    if section.get('applies_to', 'all_registered_components') != 'all_registered_components':
        raise ValueError('collision_clearance.applies_to: csak all_registered_components.')
    tolerance = _number(section.get('numeric_tolerance_mm', 0.0),
                        'collision_clearance.numeric_tolerance_mm')
    if tolerance < 0 or (value > 0 and tolerance >= value):
        raise ValueError('collision_clearance.numeric_tolerance_mm: 0 ≤ tűrés < hézag.')
    pairs = []
    for pair in section.get('planned_contact_pairs') or []:
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                or not all(isinstance(v, str) and v for v in pair) or pair[0] == pair[1]):
            raise ValueError(f'collision_clearance.planned_contact_pairs: hibás pár {pair!r}.')
        pairs.append(frozenset(pair))
    return value, tolerance, tuple(pairs)


def load_machine_config(path=DEFAULT_CONFIG_PATH) -> MachineConfig:
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ValueError(f'A gépkonfiguráció nem olvasható: {exc}') from exc
    try:
        data = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f'Hibás gépkonfiguráció (JSON): {exc}') from exc
    return MachineConfig(_validate(data), str(path), hashlib.sha256(raw).hexdigest())


def config_from_dict(data: Dict[str, Any]) -> MachineConfig:
    text = json.dumps(data, sort_keys=True).encode()
    return MachineConfig(_validate(data), None, hashlib.sha256(text).hexdigest())


def _source(config, note):
    return mg.GeometrySource(kind=mg.SRC_CONFIG, path=config.path, sha256=config.sha256,
                             version=f'schema {config.schema_version}', note=note)


def _unknown(value):
    return value is None or (isinstance(value, str) and 'UNKNOWN' in value.upper())


def apply_machine_config(registry: 'mg.MachineGeometryRegistry', config: MachineConfig,
                         machine, *, nozzle_tip_world_z_mm: Optional[float] = None,
                         heater_from_head_bbox: bool = False) -> List[ConfigItem]:
    """Apply the usable part of ``config`` to ``registry``; report every item.

    ``machine`` is only read (to detect conflicts with the active profile).
    ``nozzle_tip_world_z_mm`` is the nozzle tip in the configuration's world
    Z; without it nothing given in absolute world Z (the gantry) can be
    placed relative to the kinematic model, whose nozzle plane is Z = 0.
    ``heater_from_head_bbox`` uses the configuration's (unconfirmed) heater
    box = head box instead of the legacy heater box.
    """
    data, items = config.data, []
    head = data.get('head') or {}

    # --- head body: bounding box above the nozzle tip --------------------------
    box = _box(head, 'head')
    gap = head.get('nozzle_tip_to_head_bottom_distance_mm')
    offset = head.get('nozzle_tip_xy_offset_from_head_center_mm') or {}
    if box and gap is not None and head.get('nozzle_tip_to_head_bottom_direction') == \
            'below_head_bottom' and offset.get('x') is not None and offset.get('y') is not None:
        # The tip lies below the head bottom; in the active model the head is
        # on the +Z side of the tip (toward which the legacy head boxes point).
        center = (-float(offset['x']), -float(offset['y']), float(gap) + box[2] / 2.0)
        old = registry.get('head_cover')
        registry.register(replace(
            old, status=mg.APPROXIMATE, credibility=mg.CRED_NOMINAL,
            source=_source(config, f'fej befoglaló doboza {box[0]:g}×{box[1]:g}×{box[2]:g} mm'),
            geometry=mg.box_geometry(box, center), clearance_mm=0.0,
            missing_data=('valós CAD/STL fejgeometria (a doboz csak befoglaló)',
                          'fej–asztal biztonsági hézag'),
            notes='Befoglaló doboz, alja 10 mm-rel a fúvókacsúcs fölött. '
                  'A „lefelé” a fúvóka felőli irány (aktív modellben −Z).'),
            replace_existing=True)
        items.append(ConfigItem('head.bounding_box_mm', APPLIED,
                                f'head_cover = {box} mm, alja +{float(gap):g} mm a csúcs fölött'))
    else:
        items.append(ConfigItem('head.bounding_box_mm', NOT_PROVIDED,
                                'a doboz vagy a fúvókához viszonyított helye hiányzik'))
    heater = head.get('heater_block') or {}
    heater_box = _box(heater, 'heater')
    if heater_from_head_bbox and heater_box and box and np.allclose(heater_box, box) \
            and gap is not None:
        old = registry.get('heater_block')
        registry.register(replace(
            old, status=mg.APPROXIMATE, credibility=mg.CRED_NOMINAL,
            source=_source(config, 'fűtőblokk = fejdoboz (megerősítésre vár)'),
            geometry=registry.get('head_cover').geometry, clearance_mm=0.0,
            missing_data=('a fűtőblokk valós mérete és helye',),
            notes='A konfiguráció a fejdobozzal azonosnak adja meg, megerősítésre vár.'),
            replace_existing=True)
        items.append(ConfigItem('head.heater_block', APPLIED,
                                'fejdobozzal azonos (konfiguráció szerint, megerősítésre vár)'))
    elif heater.get('same_as_head_bbox_requires_confirmation') or \
            heater.get('offset_from_head_frame_mm') is None:
        old = registry.get('heater_block')
        registry.register(replace(old, reference_data=old.reference_data + (
            ('config.heater_block.bounding_box_mm', list(_box(heater, 'heater') or ())),
            ('config.heater_block.status', 'megerősítésre vár, eltolás: null'))),
            replace_existing=True)
        items.append(ConfigItem('head.heater_block', STORED,
                                'megerősítésre vár és nincs eltolás; a régi közelítő doboz marad'))
    if head.get('nozzle_diameter_mm') is not None:
        old = registry.get('nozzle')
        registry.register(replace(old, reference_data=old.reference_data + (
            ('config.nozzle_diameter_mm', float(head['nozzle_diameter_mm'])),)),
            replace_existing=True)
        items.append(ConfigItem('head.nozzle_diameter_mm', STORED,
                                'a fúvóka-ütközőtest mérete nem változik tőle'))

    # --- bed --------------------------------------------------------------------
    bed = data.get('bed') or {}
    size = bed.get('size_mm') or {}
    width, depth, thickness = size.get('x'), size.get('y'), size.get('thickness')
    profile = (float(machine.bed.platform_width), float(machine.bed.platform_depth))
    if width is not None and depth is not None:
        same = np.allclose((width, depth), profile)
        items.append(ConfigItem('bed.size_mm', MATCHES if same else CONFLICT,
                                f'konfiguráció {width:g}×{depth:g}, profil '
                                f'{profile[0]:g}×{profile[1]:g} mm'))
    if thickness is not None and width is not None and depth is not None \
            and np.allclose((width, depth), profile):
        old = registry.get('build_plate')
        registry.register(replace(
            old, status=mg.APPROXIMATE, credibility=mg.CRED_NOMINAL,
            source=_source(config, f'asztal {width:g}×{depth:g}×{thickness:g} mm'),
            geometry=mg.box_geometry((width, depth, thickness), (0.0, 0.0, -thickness / 2.0)),
            clearance_mm=0.0,
            missing_data=('fűtőlap, tartókeret, rögzítők', 'mért méretek'),
            notes='Tömör lap a nyomtatási felület alatt; a felület a lokális Z = 0.'),
            replace_existing=True)
        items.append(ConfigItem('bed.size_mm.thickness', APPLIED,
                                f'build_plate = {width:g}×{depth:g}×{thickness:g} mm tömb'))
    offset = bed.get('plate_top_above_ball_joint_center_mm')
    if offset is not None:
        active = float(getattr(machine.bed, 'plate_top_above_joints_mm', 0.0))
        items.append(ConfigItem(
            'bed.plate_top_above_ball_joint_center_mm',
            MATCHES if np.isclose(active, offset) else CONFLICT,
            f'konfiguráció {offset:g} mm, aktív kinematika {active:g} mm '
            '(az asztal normálisa mentén)'))
    center = bed.get('center_world_mm') or {}
    if center.get('x') is not None:
        level = machine.bed.level_plate_center_xy
        same = level is not None and np.allclose((center['x'], center['y']), level)
        items.append(ConfigItem('bed.center_world_mm', MATCHES if same else CONFLICT,
                                f'konfiguráció ({center["x"]:g}, {center["y"]:g}), aktív profil '
                                f'{tuple(level) if level is not None else None}; '
                                'a kinematika nem változik'))

    # --- XY limits ----------------------------------------------------------------
    corexy = data.get('corexy') or {}
    for axis, active in (('x', machine.workspace_x), ('y', machine.workspace_y)):
        limits = corexy.get(f'{axis}_limits_mm')
        if limits is not None:
            same = np.allclose(limits, active)
            items.append(ConfigItem(f'corexy.{axis}_limits_mm', MATCHES if same else CONFLICT,
                                    f'konfiguráció {list(limits)}, aktív munkatér {list(active)} '
                                    f'(vonatkozik: {corexy.get("limits_apply_to")})'))
    if corexy.get('head_clearance_mm') is not None:
        old = registry.get('head_cover')
        registry.register(replace(old, reference_data=old.reference_data + (
            ('config.corexy.head_clearance_mm', float(corexy['head_clearance_mm'])),)),
            replace_existing=True)
        items.append(ConfigItem('corexy.head_clearance_mm', STORED,
                                'nem derül ki, mihez képest értendő (vázhoz, határhoz?)'))

    # --- Z actuators and telescopes ----------------------------------------------
    z = data.get('z_actuators') or {}
    if z.get('positions_xy_mm') is not None:
        same = np.allclose(z['positions_xy_mm'], machine.bed.points)
        items.append(ConfigItem('z_actuators.positions_xy_mm', MATCHES if same else CONFLICT,
                                f'konfiguráció {z["positions_xy_mm"]}, aktív '
                                f'{machine.bed.points.tolist()}'))
    limits = z.get('limits_mm') or {}
    if limits:
        same = np.allclose((limits.get('min'), limits.get('max')),
                           machine.bed.actuator_limits)
        items.append(ConfigItem('z_actuators.limits_mm', MATCHES if same else CONFLICT,
                                f'konfiguráció {limits}, aktív {machine.bed.actuator_limits}'))
    offset_z = z.get('ball_joint_center_z_offset_from_carriage_reference_mm')
    if offset_z is not None:
        reference = (('config.ball_joint_z_offset_mm', float(offset_z)),
                     ('config.ball_joint_offset_sign', z.get('ball_joint_offset_sign')))
        detail = ('A Z-érték a gömbcsukló középpontja.' if str(config.schema_version) == '1.2'
                  else f'{offset_z:g} mm, de az előjel ismeretlen')
        for index in (1, 2, 3):
            old = registry.get(f'z_carriage_{index}')
            registry.register(replace(old, reference_data=old.reference_data + reference),
                              replace_existing=True)
        items.append(ConfigItem('z_actuators.ball_joint_center_z_offset', STORED, detail))
    telescopes = z.get('telescopes') or {}
    if telescopes:
        consistent = bool(telescopes.get('axis_in_bed_plane')) and \
            bool(telescopes.get('points_to_bed_center'))
        items.append(ConfigItem('z_actuators.telescopes', MATCHES if consistent else CONFLICT,
                                'tengely az asztal síkjában, a közös középpont felé; '
                                f'hosszkorlát: {telescopes.get("length_bounds_mm")}'))
    items.append(ConfigItem('z_actuators.xy_drift_and_yaw_constraints',
                            MATCHES if z.get('xy_drift_and_yaw_constraints') == 'UNRESOLVED'
                            else STORED,
                            'a regiszter ezeket a szabadságfokokat UNKNOWN-nak jelöli'))

    # --- gantry --------------------------------------------------------------------
    gantry = data.get('gantry') or {}
    gantry_box = _box(gantry, 'gantry')
    placed = False
    if gantry_box is not None and config.z_down and gantry.get('spans_axis') in ('x', 'y') \
            and gantry.get('travel_axis') in ('x', 'y') \
            and gantry.get('spans_axis') != gantry.get('travel_axis') \
            and gantry.get('bottom_world_z_mm') is not None:
        placed = _place_gantry(registry, config, gantry, gantry_box, corexy,
                               nozzle_tip_world_z_mm, items)
    if gantry_box is not None and not placed:
        old = registry.get('corexy_beam')
        registry.register(replace(old, reference_data=old.reference_data + (
            ('config.gantry.bounding_box_mm', list(gantry_box)),
            ('config.gantry.bottom_world_z_mm', gantry.get('bottom_world_z_mm')),
            ('config.gantry.motion_attachment', gantry.get('motion_attachment')),
            ('config.gantry.z_convention_verified',
             gantry.get('z_value_coordinate_convention_verified')))),
            replace_existing=True)
        reasons = []
        if config.z_down and gantry.get('travel_axis') and nozzle_tip_world_z_mm is None:
            reasons.append('a fúvókacsúcs világ-Z helyzete nincs megadva, így a híd '
                           'nem köthető a kinematikai modellhez')
        if _unknown(gantry.get('motion_attachment')):
            reasons.append('mozgási csatlakozás ismeretlen')
        if gantry.get('xy_pose_or_anchor_mm') is None:
            reasons.append('XY rögzítés nincs megadva')
        if not gantry.get('z_value_coordinate_convention_verified') and not config.z_down:
            reasons.append('a Z-konvenció nincs ellenőrizve (az aktív modellben z = −50 '
                           'a fúvókacsúcs alatt lenne)')
        items.append(ConfigItem('gantry.bounding_box_mm', STORED,
                                'MISSING marad: ' + '; '.join(reasons)))

    if placed and gantry.get('head_connection') == 'derived_envelope_intersection':
        _apply_head_connection(registry, gantry, items)

    # --- frame ---------------------------------------------------------------------
    frame = data.get('frame') or {}
    clearance = frame.get('minimum_clearance_mm')
    if clearance is not None:
        for cid in ('machine_frame', 'frame_posts'):
            registry.register(replace(registry.get(cid), clearance_mm=float(clearance)),
                              replace_existing=True)
        items.append(ConfigItem('frame.minimum_clearance_mm', APPLIED,
                                f'{clearance:g} mm a vázelemeken'))
    structure = _frame_structure(frame)
    if structure is not None:
        _apply_frame(registry, config, frame, structure, nozzle_tip_world_z_mm, items)
    elif frame.get('collision_primitives') is None:
        items.append(ConfigItem('frame.collision_primitives', NOT_PROVIDED,
                                'a váz MISSING marad'))

    # --- policy ----------------------------------------------------------------------
    policy = data.get('collision_policy') or {}
    if policy.get('nozzle_contact_exception') == 'ONLY_INTENDED_CONTACT_REGION' and \
            policy.get('planned_contact_region') is None:
        items.append(ConfigItem('collision_policy.planned_contact_region', NOT_PROVIDED,
                                'a fúvóka–asztal érintkezés jelenleg a teljes párra '
                                'engedélyezett; a tervezett érintkezési tartomány hiányzik'))
    if policy.get('safe_path_requires_swept_volume_check'):
        items.append(ConfigItem('collision_policy.safe_path_requires_swept_volume_check',
                                STORED, 'a check_motion mintavételez, söpört térfogatot nem '
                                        'számol; mozgásra SAFE ezért nem igazolható'))
    if config.z_down:
        items.append(ConfigItem('coordinate_convention.z_axis_positive_direction', APPLIED,
                                'világ +Z lefelé; a belső modell +Z felfelé: '
                                'z_belső = z_fúvókacsúcs − z_világ'))
    elif _unknown((data.get('coordinate_convention') or {}).get('z_axis_positive_direction')):
        items.append(ConfigItem('coordinate_convention', NOT_PROVIDED,
                                'a világ- és Z-konvenció nincs ellenőrizve'))
    if not data.get('frame'):
        items.append(ConfigItem('frame', NOT_PROVIDED, 'a váz MISSING marad'))
    if not data.get('collision_policy'):
        items.append(ConfigItem('collision_policy', NOT_PROVIDED,
                                'a beépített konzervatív szabályok érvényesek'))
    if config.truncated:
        items.append(ConfigItem('integration_notes', NOT_PROVIDED,
                                'a bemenet csonka volt; a további megjegyzések hiányoznak'))
    # --- structural clearance (TASK-02.5) ------------------------------------------
    policy = _clearance_policy(data.get('collision_clearance'))
    if policy is not None:
        value, tolerance, planned = policy
        for spec in list(registry):
            registry.register(replace(spec, clearance_mm=value), replace_existing=True)
        registry.clearance_tolerance_mm = tolerance
        for pair in planned:
            unknown = sorted(pair - set(registry.ids()))
            if unknown:
                raise ValueError(f'collision_clearance.planned_contact_pairs: ismeretlen '
                                 f'alkatrész {unknown}.')
            if pair not in registry.allowed_contacts:
                registry.allowed_contacts[pair] = ('Tervezett anyaglerakási érintkezés '
                                                   '(collision_clearance); külön vizsgálva.')
        registry.cache.clear()
        items.append(ConfigItem(
            'collision_clearance.structural_clearance_mm', APPLIED,
            f'{value:g} mm minden alkatrészen; párszabály: {mg.CLEARANCE_PAIR_RULE} '
            f'(nem összeg); tűrés {tolerance:g} mm; tervezett érintkezés, kivéve: '
            + ', '.join('–'.join(sorted(p)) for p in planned)))
    return items


def _apply_frame(registry, config, frame, structure, nozzle_z, items):
    """Profile frame: geometry is built from the measured sizes; it enters the
    collision check only when its world pose is fully given (never assumed)."""
    outer, profile, limits, placement = structure
    geometry, profiles = mg.profile_frame_geometry(outer, profile)
    credibility = mg.CRED_MEASURED if frame.get('dimension_credibility') == 'MEASURED' \
        else mg.CRED_NOMINAL
    size = f'{outer[0]:g}×{outer[1]:g}×{outer[2]:g} mm'
    reference = (
        ('config.frame.outer_bounding_box_mm', list(outer)),
        ('config.frame.profile_mm', [profile, profile]),
        ('config.frame.profile_count', 12),
        ('config.frame.local_xy_limits_mm', {k: list(v) for k, v in limits.items()}),
        ('config.frame.dimension_credibility', frame.get('dimension_credibility')),
        ('config.frame.geometry_sha256', geometry.sha256),
    )
    missing = []
    if placement['center_xy'] is None:
        missing.append('a váz középpontjának világ-XY helyzete (a ±293 mm a váz saját '
                       'koordinátarendszere; a munkatér 0…420, az asztalközép X210 Y210)')
    if placement['top_z'] is None and placement['bottom_z'] is None:
        missing.append('a váz felső vagy alsó síkjának világ-Z értéke az asztal-nullponthoz '
                       'képest (+Z lefelé; Z = [0, 526] nem vehető automatikusan)')
    if nozzle_z is None:
        missing.append('a fúvókacsúcs világ-Z helyzete')
    old = registry.get('machine_frame')
    layout_note = ('12 profil a külső befoglaló téglatest élein: 4 függőleges teljes '
                   'magasságban, 4-4 X és Y irányú alul és felül közöttük; a profilok '
                   'egyedi helye és a végvágások nincsenek modellezve.')
    if missing:
        registry.register(replace(
            old, reference_data=old.reference_data + reference,
            missing_data=tuple(missing) + ('az egyes profilok pontos helye',),
            notes=f'Mért külső méret {size}, {profile:g}×{profile:g} mm profil; a geometria '
                  'elkészült, de elhelyezés nélkül nem vizsgálható. ' + layout_note),
            replace_existing=True)
        items.append(ConfigItem('frame.outer_bounding_box_mm', STORED,
                                f'{size}, 12 × {profile:g}×{profile:g} mm profil (MEASURED); '
                                'MISSING marad, hiányzik: ' + '; '.join(missing)))
        return
    top = placement['top_z'] if placement['top_z'] is not None \
        else placement['bottom_z'] - outer[2]
    center_world_z = top + outer[2] / 2.0          # world +Z down
    center = (placement['center_xy'][0], placement['center_xy'][1],
              float(world_z_to_internal(center_world_z, nozzle_z)))
    clearance = old.clearance_mm
    if clearance is None:
        policy = _clearance_policy(config.data.get('collision_clearance'))
        clearance = None if policy is None else policy[0]
    registry.register(replace(
        old, status=mg.APPROXIMATE, credibility=credibility,
        source=_source(config, f'profilváz {size}, 12 × {profile:g}×{profile:g} mm'),
        geometry=geometry, mount=mg.translation(center),
        clearance_mm=0.0 if clearance is None else clearance,
        local_frame='Origó a váz külső befoglaló dobozának közepe, gépi tengelyek',
        reference_data=old.reference_data + reference + (
            ('derived.center_internal_mm', list(center)),
            ('derived.clearance_defaulted_to_zero', clearance is None)),
        missing_data=('az egyes profilok pontos helye',),
        notes=f'Mért külső méret {size}. ' + layout_note),
        replace_existing=True)
    items.append(ConfigItem('frame.outer_bounding_box_mm', APPLIED,
                            f'machine_frame: {len(profiles)} profil, középpont (belső) '
                            f'{tuple(round(v, 6) for v in center)} mm'))


def world_z_to_internal(z_world, nozzle_tip_world_z_mm):
    """Z-down configuration world → Z-up kinematic model (nozzle plane = 0)."""
    if nozzle_tip_world_z_mm is None:
        raise ValueError('A fúvókacsúcs világ-Z helyzete nincs megadva.')
    return float(nozzle_tip_world_z_mm) - np.asarray(z_world, dtype=float)


def _place_gantry(registry, config, gantry, box, corexy, nozzle_z, items):
    spans, travel = gantry['spans_axis'], gantry['travel_axis']
    span_axis = 0 if spans == 'x' else 1
    limits = corexy.get(f'{spans}_limits_mm')
    length = gantry.get('span_length_mm', box[span_axis])
    if nozzle_z is None or limits is None or gantry.get('xy_pose_or_anchor_mm') is not None:
        return False
    if not math.isclose(float(length), box[span_axis]) or \
            not math.isclose(float(length), float(limits[1]) - float(limits[0])):
        return False
    # Z-down world: the top is "above" (more negative) the bottom face.
    bottom = float(world_z_to_internal(gantry['bottom_world_z_mm'], nozzle_z))
    center = [0.0, 0.0, bottom + box[2] / 2.0]
    center[span_axis] = (float(limits[0]) + float(limits[1])) / 2.0
    offset = gantry.get('head_offset_from_beam_mm')
    beam_center = gantry.get('beam_center_world_mm')
    if beam_center is not None and not math.isclose(float(beam_center), center[span_axis]):
        raise ValueError(f'gantry.beam_center_world_mm {beam_center:g} ≠ a CoreXY '
                         f'{spans}-tartomány közepe {center[span_axis]:g}.')
    confirmed = bool(gantry.get('dimensions_confirmed_by_user'))
    missing = ['a híd valós keresztmetszete (csak befoglaló doboz; a profilvégek nincsenek '
               'modellezve)' if confirmed else 'a híd valós keresztmetszete (csak befoglaló doboz)',
               'a híd Y-végeinek megfogása (sínek, kocsik) – nincs adat']
    if offset is None:
        missing.insert(0, f'a híd {travel.upper()}-eltolása a fejközépponthoz képest '
                          '(0-nak vett)')
    old = registry.get('corexy_beam')
    registry.register(replace(
        old, status=mg.APPROXIMATE, credibility=mg.CRED_NOMINAL,
        source=_source(config, f'híd {box[0]:g}×{box[1]:g}×{box[2]:g} mm, '
                               f'{spans} irányban átível, {travel} irányban mozog'
                               + (', felhasználó által megerősített méretek' if confirmed else '')),
        geometry=mg.box_geometry(box, center), clearance_mm=0.0,
        beam_axis=spans,
        local_frame=(f'Gépi tengelyek; {travel.upper()}-ben a híd középvonala (híd '
                     f'{travel.upper()} = fej {travel.upper()} − ({offset:g}) mm), {spans} '
                     'irányban rögzített' if offset is not None else
                     f'Gépi tengelyek; a keret {travel} irányban a fejjel együtt mozog'),
        missing_data=tuple(missing),
        notes=(f'Átívelés: {spans} = {limits[0]:g}…{limits[1]:g} mm (a {length:g} mm-es '
               f'hossz megegyezik a {spans} munkatérrel). Alsó sík: világ Z = '
               f'{gantry["bottom_world_z_mm"]:g} mm (+Z lefelé), belső z = {bottom:g} mm.'),
        reference_data=old.reference_data + (
            ('derived.span_anchor', f'{spans} {limits[0]:g}…{limits[1]:g} mm a munkatérből'),
            ('derived.travel_offset_from_head_mm', 0.0 if offset is None else -float(offset)),
            ('config.gantry.head_offset_from_beam_mm', offset),
            ('config.gantry.dimensions_confirmed_by_user', confirmed),
            ('input.nozzle_tip_world_z_mm', float(nozzle_z)))),
        replace_existing=True)
    items.append(ConfigItem('gantry.bounding_box_mm', APPLIED,
                            f'corexy_beam: belső z {bottom:g}…{bottom + box[2]:g} mm, '
                            f'{spans} {limits[0]:g}…{limits[1]:g}, a fejjel {travel} irányban; '
                            + (f'a híd {travel.upper()}-eltolását 0-nak vettük: nincs megadva'
                               if offset is None else
                               f'fej {travel.upper()} = híd {travel.upper()} {offset:+g} mm '
                               '(a kinematika számolja)')))
    return True


HEAD_PARTS = ('head_cover', 'heater_block', 'nozzle')


def _apply_head_connection(registry, gantry, items):
    """TASK-02.6.1: replace the blanket beam–head exceptions with a derived zone.

    Zone (head frame) = head part envelope ∩ beam, both from the configuration
    (no invented carriage geometry). Parts that do not overlap the beam get no
    exception at all (normal clearance check).
    """
    offset = gantry.get('head_offset_from_beam_mm')
    beam = registry.get('corexy_beam')
    if offset is None or beam.geometry is None or beam.beam_axis not in ('x', 'y'):
        return
    for part in HEAD_PARTS:
        registry.allowed_contacts.pop(frozenset(('corexy_beam', part)), None)
    beam_min = np.array(beam.geometry.local_min, dtype=float)
    beam_max = np.array(beam.geometry.local_max, dtype=float)
    travel = 1 if beam.beam_axis == 'x' else 0
    span = 1 - travel
    shift = np.zeros(3)
    shift[travel] = -float(offset)                         # beam − head on the travel axis
    zones = []
    for part in HEAD_PARTS:
        spec = registry.get(part)
        if spec.geometry is None:
            continue
        vertices = mg.apply_transform(spec.mount, spec.geometry.vertices)
        head_min, head_max = vertices.min(axis=0), vertices.max(axis=0)
        low = np.maximum(head_min, beam_min + shift)
        high = np.minimum(head_max, beam_max + shift)
        low[span], high[span] = head_min[span], head_max[span]   # head always on the beam
        if np.any(low >= high):
            continue                                       # no overlap: no exception
        registry.connection_zones[frozenset(('corexy_beam', part))] = mg.ConnectionZone(
            mg.XY_CARRIAGE, tuple(map(float, low)), tuple(map(float, high)),
            f'{part} a hídon fut (csatlakozási zóna: fejburok ∩ híd)')
        zones.append(f'{part}: x {low[0]:g}…{high[0]:g}, y {low[1]:g}…{high[1]:g}, '
                     f'z {low[2]:g}…{high[2]:g} (fejkeret)')
    registry.cache.clear()
    items.append(ConfigItem('gantry.head_connection', APPLIED,
                            'a híd–fej általános kivétele helyett csatlakozási zóna; '
                            + ('; '.join(zones) if zones else 'nincs átfedés')))


def registry_from_config(machine, path=DEFAULT_CONFIG_PATH, *, nozzle_tip_world_z_mm=None,
                         heater_from_head_bbox=False, **kwargs):
    """Default registry + the usable part of the configuration file."""
    registry = mg.MachineGeometryRegistry.default(machine, **kwargs)
    config = load_machine_config(path)
    return registry, apply_machine_config(
        registry, config, machine, nozzle_tip_world_z_mm=nozzle_tip_world_z_mm,
        heater_from_head_bbox=heater_from_head_bbox), config
