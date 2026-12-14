"""CONFIG-SYNC-01 – compare a Klipper control configuration with a FiveAxis profile.

The active machine profile stays the only source of the simulated geometry. This
module only *classifies* every comparable parameter:

MATCH                 equal (within the stated tolerance)
DIFFERENT             both sides give a value and they differ
UNMAPPED              no unambiguous correspondence between the two models yet
MISSING               one side has no data
REQUIRES_MEASUREMENT  only a physical measurement on the machine can decide

Nothing is written back: neither the profile nor the Klipper files are changed, and a
DIFFERENT / REQUIRES_MEASUREMENT row in a safety relevant category means the full
motion cannot be called safe (``motion_safety = NOT_ESTABLISHED``).

Interpretation (CONFIG-SYNC-01 requirement clarification, 2026-11-25)
-----------------------------------------------------------------------
The Klipper printer.cfg is an intentionally simplified machine configuration; it does
not have to agree with the FiveAxis profile in kinematics or motion limits. The FiveAxis
profile stays the primary source of the virtual machine and the five-axis kinematics;
the import only reads the control / motor / pin / extruder definitions. Therefore every
row keeps its original comparison ``status`` (the raw data, unchanged) and additionally
gets an ``interpretation``:

MATCH                        equal
EXPECTED_CONFIG_DIFFERENCE   intentional kinematic / geometric / motion-limit / naming
                             difference between the two systems – not a sync error
CONTROL_ONLY                 control definition read from Klipper, no profile counterpart
MISSING_DEFINITION           the Klipper side has no such definition (reported separately)
IMPORT_ISSUE                 missing include / import problem (reported separately)
PHYSICAL_VERIFICATION        only relevant for physical execution (wiring, dir, zero point)
SYNC_ERROR                   a real disagreement in the imported control data

``config_sync_status`` is decided by import problems and SYNC_ERROR rows only. The
virtual motion never depends on Klipper (``virtual_motion_depends_on_klipper`` is
False). ``physical_execution`` (= ``motion_safety``) keeps the original conservative
rule on the raw status: no physical G-code suitability follows from this import.

Conventions used for the comparison (stated, not assumed silently):
* Klipper Z is the nozzle-to-bed distance; +Z moves the bed away from the nozzle.
* Profile actuator value q is the ball-joint centre world Z, world +Z down; the level
  plate top is ``plate_top_above_joints`` above the joints, the nozzle tip is at world
  Z ``nozzle_tip_world_z``. Both therefore increase when the bed goes down (same sign).
  If Klipper Z = 0 meant "level plate top at the nozzle tip", q = Z + offset − tip
  (HYPOTHESIS – the zero point needs a measurement).
* ``z_tilt.z_positions`` are listed in the order stepper_z, stepper_z1, stepper_z2
  (Klipper). They are the bed pivot points; the profile positions are ball-joint
  centres. Leadscrew-to-joint offsets are unknown.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import itertools
import math
from typing import List, Optional

import numpy as np

try:
    from . import klipper_config as kc
    from . import machine_profiles as mp
except ImportError:  # unittest discovery loads machine modules top-level
    import klipper_config as kc
    import machine_profiles as mp

MATCH = 'MATCH'
DIFFERENT = 'DIFFERENT'
UNMAPPED = 'UNMAPPED'
MISSING = 'MISSING'
REQUIRES_MEASUREMENT = 'REQUIRES_MEASUREMENT'
STATUSES = (MATCH, DIFFERENT, UNMAPPED, MISSING, REQUIRES_MEASUREMENT)
NOT_ESTABLISHED = 'NOT_ESTABLISHED'
CONSISTENT = 'CONSISTENT'
TOL_MM = 1e-6

SAFETY_CATEGORIES = ('xy_limits', 'z_channels', 'z_positions', 'z_convention', 'z_range',
                     'tilt')

# -- interpretation (rev1) ---------------------------------------------------------
INTERPRETATION_REVISION = 'rev1-2026-11-25'
EXPECTED_CONFIG_DIFFERENCE = 'EXPECTED_CONFIG_DIFFERENCE'
CONTROL_ONLY = 'CONTROL_ONLY'
MISSING_DEFINITION = 'MISSING_DEFINITION'
IMPORT_ISSUE = 'IMPORT_ISSUE'
PHYSICAL_VERIFICATION = 'PHYSICAL_VERIFICATION'
SYNC_ERROR = 'SYNC_ERROR'
INTERPRETATIONS = (MATCH, EXPECTED_CONFIG_DIFFERENCE, CONTROL_ONLY, MISSING_DEFINITION,
                   IMPORT_ISSUE, PHYSICAL_VERIFICATION, SYNC_ERROR)
# config_sync_status values
SYNC_OK = 'SYNC_OK'
SYNC_INCOMPLETE = 'SYNC_INCOMPLETE'
SYNC_FAILED = 'SYNC_ERROR'
SYNC_IMPORT_ERROR = 'IMPORT_ERROR'
# the profile is primary for these: a difference is intentional, never a sync error
KINEMATIC_CATEGORIES = ('kinematics', 'xy_limits', 'z_positions', 'z_range', 'tilt', 'bed')
CONVENTION_KEYS = ('z_channels.naming', 'z.sign')
# control-side questions that only a measurement on the real machine can settle
PHYSICAL_KEYS = ('z_channels.order', 'z_channels.physical_wiring', 'z_steppers.dir_pin',
                 'z.zero_point')


def interpret_row(r) -> str:
    """Interpretation of one comparison row; ``r.status`` itself is never changed."""
    if r.category == 'import':
        return MATCH if r.status == MATCH else IMPORT_ISSUE
    if r.status == MATCH:
        return MATCH
    if r.status == MISSING:
        return CONTROL_ONLY if r.klipper is not None and r.profile is None \
            else MISSING_DEFINITION
    if r.key in PHYSICAL_KEYS:
        return PHYSICAL_VERIFICATION
    if r.category in KINEMATIC_CATEGORIES or r.key in CONVENTION_KEYS:
        return EXPECTED_CONFIG_DIFFERENCE
    return SYNC_ERROR


@dataclass(frozen=True)
class ParamRow:
    key: str
    category: str
    klipper: object
    profile: object
    status: str
    note: str = ''
    safety_relevant: bool = False
    interpretation: str = ''              # rev1; '' only before compare() finishes

    def __post_init__(self):
        if self.status not in STATUSES:
            raise ValueError(f'ismeretlen státusz: {self.status}')
        if self.interpretation and self.interpretation not in INTERPRETATIONS:
            raise ValueError(f'ismeretlen értelmezés: {self.interpretation}')


@dataclass
class ZChannelMapping:
    klipper_steppers: List[str]
    klipper_positions: List[List[float]]
    profile_names: List[str]
    profile_positions: List[List[float]]
    assignment: List[int]                     # klipper i → profile assignment[i]
    order_matches: bool
    unique: bool
    translation_fit_rms_mm: float
    rigid_fit_rms_mm: float
    rigid_fit_rotation_deg: float
    rigid_fit_translation_mm: List[float]
    pair_distances_klipper_mm: List[float]
    pair_distances_profile_mm: List[float]
    klipper_naming: dict

    def to_json(self):
        return asdict(self)


@dataclass
class SyncReport:
    profile: str
    klipper_root: str
    import_status: str
    rows: List[ParamRow] = field(default_factory=list)
    z_mapping: Optional[ZChannelMapping] = None
    profile_qualification: str = mp.NOT_QUALIFIED
    import_issues: List[dict] = field(default_factory=list)

    # The virtual machine (GUI motion, simulation, collision) is driven by the FiveAxis
    # profile alone; nothing in it reads this report.
    virtual_motion_depends_on_klipper = False

    def counts(self) -> dict:
        """Original comparison status counts (raw data, unchanged by rev1)."""
        c = {s: 0 for s in STATUSES}
        for r in self.rows:
            c[r.status] += 1
        return c

    def interpreted_counts(self) -> dict:
        c = {s: 0 for s in INTERPRETATIONS}
        for r in self.rows:
            c[r.interpretation] += 1
        return c

    def rows_interpreted(self, interpretation) -> List[ParamRow]:
        return [r for r in self.rows if r.interpretation == interpretation]

    def expected_differences(self) -> List[ParamRow]:
        return self.rows_interpreted(EXPECTED_CONFIG_DIFFERENCE)

    def sync_errors(self) -> List[ParamRow]:
        return self.rows_interpreted(SYNC_ERROR)

    def missing_definitions(self) -> List[ParamRow]:
        return self.rows_interpreted(MISSING_DEFINITION)

    def physical_verifications(self) -> List[ParamRow]:
        return self.rows_interpreted(PHYSICAL_VERIFICATION)

    @property
    def config_sync_status(self) -> str:
        """Import/control-data sync only; intentional kinematic differences never count."""
        if self.import_status == 'ERROR' or any(
                i.get('level') == 'ERROR' for i in self.import_issues):
            return SYNC_IMPORT_ERROR
        if self.sync_errors():
            return SYNC_FAILED
        if self.import_status != 'COMPLETE' or self.rows_interpreted(IMPORT_ISSUE):
            return SYNC_INCOMPLETE
        return SYNC_OK

    @property
    def virtual_motion_source(self) -> str:
        return f'FiveAxis-profil: {self.profile}'

    def safety_blockers(self) -> List[ParamRow]:
        """Rows that keep the *physical* execution unproven (raw status, conservative):
        an expected configuration difference still blocks a physical safety claim."""
        return [r for r in self.rows if r.safety_relevant and r.status != MATCH]

    @property
    def physical_execution(self) -> str:
        """CONSISTENT only if every safety relevant row matches and the import is
        complete; anything else: the full physical motion must not be called safe."""
        if self.safety_blockers() or self.import_status != 'COMPLETE':
            return NOT_ESTABLISHED
        return CONSISTENT

    @property
    def motion_safety(self) -> str:
        """Original name of :attr:`physical_execution` (kept for the rev0 data)."""
        return self.physical_execution

    @property
    def full_motion_safe_claim_allowed(self) -> bool:
        return (self.physical_execution == CONSISTENT
                and self.profile_qualification == mp.QUALIFIED)

    def row(self, key) -> Optional[ParamRow]:
        return next((r for r in self.rows if r.key == key), None)

    def to_json(self) -> dict:
        return {'profile': self.profile, 'klipper_root': self.klipper_root,
                'import_status': self.import_status, 'counts': self.counts(),
                'motion_safety': self.motion_safety,
                'full_motion_safe_claim_allowed': self.full_motion_safe_claim_allowed,
                'profile_qualification': self.profile_qualification,
                'safety_blockers': [r.key for r in self.safety_blockers()],
                'z_mapping': None if self.z_mapping is None else self.z_mapping.to_json(),
                'rows': [_json_row(r) for r in self.rows],
                'interpretation': {
                    'revision': INTERPRETATION_REVISION,
                    'primary_source': self.virtual_motion_source,
                    'counts': self.interpreted_counts(),
                    'config_sync_status': self.config_sync_status,
                    'virtual_motion_depends_on_klipper':
                        self.virtual_motion_depends_on_klipper,
                    'physical_execution': self.physical_execution,
                    'expected_differences': [r.key for r in self.expected_differences()],
                    'sync_errors': [r.key for r in self.sync_errors()],
                    'missing_definitions': [r.key for r in self.missing_definitions()],
                    'import_issues': list(self.import_issues),
                    'physical_verification': [r.key for r in self.physical_verifications()]}}


def _json_row(r: ParamRow):
    def conv(v):
        if isinstance(v, np.ndarray):
            return v.tolist()
        if isinstance(v, (tuple, list)):
            return [conv(x) for x in v]
        if isinstance(v, (np.floating, np.integer)):
            return v.item()
        return v
    d = asdict(r)
    d['klipper'], d['profile'] = conv(r.klipper), conv(r.profile)
    return d


def _close(a, b, tol=TOL_MM):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


def _pair_status(k, p, tol=TOL_MM):
    if k is None and p is None:
        return MISSING
    if k is None or p is None:
        return MISSING
    return MATCH if all(_close(a, b, tol) for a, b in zip(k, p)) else DIFFERENT


def _rigid_fit(src, dst):
    """2D rotation + translation (Kabsch) mapping src onto dst; (rms, angle°, t)."""
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    cs, cd = src.mean(axis=0), dst.mean(axis=0)
    H = (src - cs).T @ (dst - cd)
    U, _, Vt = np.linalg.svd(H)
    R = Vt.T @ U.T
    if np.linalg.det(R) < 0:                    # no reflection
        Vt[-1] *= -1
        R = Vt.T @ U.T
    t = cd - R @ cs
    res = (R @ src.T).T + t - dst
    return (float(np.sqrt((res ** 2).sum(axis=1).mean())),
            float(math.degrees(math.atan2(R[1, 0], R[0, 0]))), t)


def z_channel_mapping(cfg: kc.KlipperControlConfig, profile) -> Optional[ZChannelMapping]:
    if cfg.z_tilt is None or not cfg.z_tilt.z_positions:
        return None
    kpos = np.asarray(cfg.z_tilt.z_positions, float)
    ppos = np.asarray(profile.machine.bed.points, float)
    if len(kpos) != len(ppos):
        return None
    best, scores = None, []
    for perm in itertools.permutations(range(len(ppos))):
        d = ppos[list(perm)]
        diff = (d - d.mean(axis=0)) - (kpos - kpos.mean(axis=0))
        s = float(np.sqrt((diff ** 2).sum(axis=1).mean()))
        scores.append(s)
        if best is None or s < best[1]:
            best = (list(perm), s)
    scores.sort()
    unique = len(scores) < 2 or scores[1] - scores[0] > 1.0
    rms, ang, t = _rigid_fit(kpos, ppos[best[0]])
    names = [f'Z{i + 1}' for i in range(len(ppos))]

    def pd(p):
        return [float(np.linalg.norm(p[i] - p[j]))
                for i, j in itertools.combinations(range(len(p)), 2)]
    return ZChannelMapping(
        klipper_steppers=list(cfg.z_steppers[:len(kpos)]), klipper_positions=kpos.tolist(),
        profile_names=names, profile_positions=ppos.tolist(), assignment=best[0],
        order_matches=best[0] == list(range(len(ppos))), unique=unique,
        translation_fit_rms_mm=best[1], rigid_fit_rms_mm=rms, rigid_fit_rotation_deg=ang,
        rigid_fit_translation_mm=[float(x) for x in t],
        pair_distances_klipper_mm=pd(kpos), pair_distances_profile_mm=pd(ppos[best[0]]),
        klipper_naming={k: list(v) for k, v in cfg.z_channel_evidence.items()})


def compare(cfg: kc.KlipperControlConfig, profile) -> SyncReport:
    """Classify the Klipper control parameters against ``profile`` (read-only)."""
    m = profile.machine
    bed = m.bed
    data = profile.config.data if profile.config is not None else {}
    head = data.get('head') or {}
    bedd = data.get('bed') or {}
    za = data.get('z_actuators') or {}
    rep = SyncReport(profile.name, cfg.root, cfg.import_status)
    try:
        rep.profile_qualification = mp.collision_safety_qualification(profile)['verdict']
    except Exception:                                    # pragma: no cover - defensive
        rep.profile_qualification = mp.NOT_QUALIFIED
    add = rep.rows.append

    # -- import itself --------------------------------------------------------
    missing = [f.pattern for f in cfg.files if f.status == kc.MISSING]
    add(ParamRow('import.includes', 'import', [f.pattern or f.path for f in cfg.files
                                                if f.status == kc.FOUND],
                 None, MISSING if missing else MATCH,
                 ('hiányzó include: ' + ', '.join(missing) + ' – helyettesítő adat nincs; a '
                  'feltöltött készlet nem azonos azzal, amivel a Klipper elindulna')
                 if missing else 'minden include megvan'))

    # -- kinematics / XY --------------------------------------------------------
    corexy = 'corexy' in data or profile.name == mp.LEGACY
    add(ParamRow('printer.kinematics', 'kinematics', cfg.printer.kinematics,
                 'corexy' if corexy else None,
                 MATCH if cfg.printer.kinematics == 'corexy' and corexy else
                 (MISSING if cfg.printer.kinematics is None else DIFFERENT)))
    for axis, ws in (('x', m.workspace_x), ('y', m.workspace_y)):
        st = cfg.stepper(f'stepper_{axis}')
        k = None if st is None else (st.position_min, st.position_max)
        p = (float(ws[0]), float(ws[1]))
        note = ('profil: corexy.limits_apply_to = '
                f"{(data.get('corexy') or {}).get('limits_apply_to', '–')}; ")
        if k is not None and None not in k:
            note += (f'eltérés min {k[0] - p[0]:+g} mm, max {k[1] - p[1]:+g} mm. A profilt '
                     'nem írom át: a Klipper-határ a vezérlési, a profil a geometriai munkatér')
        add(ParamRow(f'stepper_{axis}.position_min/max', 'xy_limits', k, p,
                     MISSING if k is None or None in k else _pair_status(k, p), note, True))
        add(ParamRow(f'stepper_{axis}.position_endstop', 'xy_limits',
                     None if st is None else st.position_endstop, None, UNMAPPED,
                     'a profil világkeretének origója UNKNOWN_UNVERIFIED; a Klipper-nullpont és '
                     'a profil 0 egyezése nincs igazolva', True))
    gantry = data.get('gantry') or {}
    add(ParamRow('gantry.spans/travel', 'kinematics', None,
                 (gantry.get('spans_axis'), gantry.get('travel_axis')) if gantry else None,
                 UNMAPPED,
                 'a Klipper CoreXY nem írja le, melyik tengelyt íveli át a híd; a profil '
                 'értéke felhasználói megerősítésből származik'))

    # -- Z channels -------------------------------------------------------------
    zm = z_channel_mapping(cfg, profile)
    rep.z_mapping = zm
    if zm is None:
        add(ParamRow('z_tilt.z_positions', 'z_positions', None, bed.points.tolist(), MISSING,
                     'nincs [z_tilt] z_positions (vagy eltérő a Z-léptetők száma)', True))
    else:
        add(ParamRow('z_channels.order', 'z_channels',
                     [f'{s}@{tuple(p)}' for s, p in zip(zm.klipper_steppers,
                                                         zm.klipper_positions)],
                     [f'{zm.profile_names[j]}@{tuple(zm.profile_positions[j])}'
                      for j in zm.assignment],
                     MATCH if zm.order_matches and zm.unique else DIFFERENT,
                     'elrendezés szerinti párosítás (z_tilt sorrend = stepper_z, z1, z2): '
                     + ', '.join(f'{s} → {zm.profile_names[j]}'
                                 for s, j in zip(zm.klipper_steppers, zm.assignment))
                     + ('' if zm.unique else ' – NEM egyértelmű'), True))
        add(ParamRow('z_channels.physical_wiring', 'z_channels', zm.klipper_naming, None,
                     REQUIRES_MEASUREMENT,
                     'a melyik motor melyik oszlopot emeli kérdést csak a TEST_Z0…TEST_Z2 '
                     '(FORCE_MOVE) makrókkal a gépen lehet igazolni', True))
        add(ParamRow('z_channels.naming', 'z_channels',
                     ['Z0 (stepper_z)', 'Z1 (stepper_z1)', 'Z2 (stepper_z2)'],
                     zm.profile_names, DIFFERENT,
                     'a Klipper-makrók 0-tól, a profil 1-től számoz: stepper_z = makró „Z0” = '
                     'profil Z1 (a fenti párosítás szerint) – csak elnevezés'))
        for i, s in enumerate(zm.klipper_steppers):
            j = zm.assignment[i]
            k, p = tuple(zm.klipper_positions[i]), tuple(zm.profile_positions[j])
            add(ParamRow(f'z_tilt.z_positions[{s}]', 'z_positions', k, p,
                         _pair_status(k, p),
                         f'{zm.profile_names[j]}: ΔX {k[0] - p[0]:+g} mm, ΔY {k[1] - p[1]:+g} mm',
                         True))
        add(ParamRow('z_positions.frame_offset', 'z_positions',
                     [round(d, 3) for d in zm.pair_distances_klipper_mm],
                     [round(d, 3) for d in zm.pair_distances_profile_mm],
                     MATCH if zm.rigid_fit_rms_mm <= 0.5 else REQUIRES_MEASUREMENT,
                     f'merevtest-illesztés maradéka {zm.rigid_fit_rms_mm:.2f} mm RMS '
                     f'(forgatás {zm.rigid_fit_rotation_deg:+.2f}°): a két pontháromszög '
                     + ('egy eltolással/forgatással fedésbe hozható' if zm.rigid_fit_rms_mm <= 0.5
                        else 'NEM csak koordináta-eltolásban tér el – a csuklók/forgáspontok '
                             'helyét mérni kell'), True))
    add(ParamRow('z_positions.reference_point', 'z_positions',
                 'Klipper z_tilt: az ágy forgáspontja (pivot)',
                 za.get('z_reference', 'UNKNOWN (legacy)'), REQUIRES_MEASUREMENT,
                 'a profil a gömbcsukló-középpontot, a Klipper a forgáspontot adja; a vezérorsó '
                 '(motor) tengelye és a csukló közti eltolás nincs megadva', True))
    zs = [cfg.stepper(n) for n in cfg.z_steppers]
    inv = {s.name: s.dir_inverted for s in zs if s is not None}
    add(ParamRow('z_steppers.dir_pin', 'z_convention', inv, None,
                 REQUIRES_MEASUREMENT,
                 ('vegyes invertálás ' if len(set(inv.values())) > 1 else '')
                 + '– a profil nem tartalmaz irányadatot; hogy +Z mindhárom oszlopon az asztalt '
                   'süllyeszti-e, gépen kell ellenőrizni', True))
    rd = {s.name: (s.rotation_distance, s.microsteps) for s in zs if s is not None}
    add(ParamRow('z_steppers.rotation_distance/microsteps', 'drive', rd, None,
                 MATCH if len(set(rd.values())) == 1 else DIFFERENT,
                 'a három Z-hajtás egymással ' + ('azonos' if len(set(rd.values())) == 1
                                                   else 'NEM azonos')
                 + '; a profilban nincs hajtásadat (csak a vezérlési struktúrában tárolva)'))

    # -- Z sign, zero, range -------------------------------------------------------
    offset = float(getattr(bed, 'plate_top_above_joints_mm', 0.0))
    tip = profile.nozzle_tip_world_z_mm
    add(ParamRow('z.sign', 'z_convention',
                 '+Z: az asztal távolodik a fúvókától', '+q: a csukló (asztal) lefelé, világ +Z le',
                 MATCH if profile.name != mp.LEGACY else UNMAPPED,
                 'a két konvenció azonos irányú (fogalmi egyezés; a bekötés iránya külön sor)',
                 True))
    zst = cfg.stepper('stepper_z')
    zero_k = {'position_endstop': None if zst is None else zst.position_endstop,
              'position_endstop_origin': None if zst is None else zst.position_endstop_origin,
              'probe_z_offset': None if cfg.probe is None else cfg.probe.z_offset,
              'endstop_pin': None if zst is None else zst.endstop_pin}
    hyp = (f'q = Z + {offset:g} − {tip:g}' if tip is not None else None)
    add(ParamRow('z.zero_point', 'z_convention', zero_k,
                 {'actuator_reference': za.get('z_reference', 'joint (legacy)'),
                  'plate_top_above_joints_mm': offset, 'nozzle_tip_world_z_mm': tip,
                  'hypothesis': hyp},
                 REQUIRES_MEASUREMENT,
                 'HIPOTÉZIS: Klipper Z = 0, ha a vízszintes asztal felső lapja a fúvókacsúcsnál '
                 f'van → {hyp}. A szonda-eltolás és a SAVE_CONFIG position_endstop együttes '
                 'hatását élő gépen kell mérni', True))
    if zst is not None and zst.position_min is not None and zst.position_max is not None \
            and tip is not None:
        lo, hi = (float(v) for v in bed.actuator_limits)
        k_in_q = (zst.position_min + offset - tip, zst.position_max + offset - tip)
        add(ParamRow('stepper_z.position_min/max', 'z_range',
                     (zst.position_min, zst.position_max), (lo - offset + tip, hi - offset + tip),
                     DIFFERENT if not (_close(k_in_q[0], lo, 1e-6) and _close(k_in_q[1], hi, 1e-6))
                     else MATCH,
                     f'a profil aktuátorhatára q ∈ [{lo:g}, {hi:g}] mm a hipotézis szerint '
                     f'Klipper Z ∈ [{lo - offset + tip:g}, {hi - offset + tip:g}]; a Klipper '
                     f'[{zst.position_min:g}, {zst.position_max:g}] = q ∈ [{k_in_q[0]:g}, '
                     f'{k_in_q[1]:g}] – a Klipper-tartomány túllépheti a mechanikai határt',
                     True))
    else:
        add(ParamRow('stepper_z.position_min/max', 'z_range',
                     None if zst is None else (zst.position_min, zst.position_max),
                     [float(v) for v in bed.actuator_limits], UNMAPPED,
                     'a fúvókacsúcs világ-Z helyzete vagy a Klipper-határ hiányzik', True))
    add(ParamRow('bed.max_tilt_deg', 'tilt', None, float(bed.max_tilt), MISSING,
                 'a Klipper nem korlátozza a Z-motorok különbségét (z_tilt csak szintez, '
                 'FORCE_MOVE bármit megenged); a 30°-os határ csak a szimulációban él', True))

    # -- motion limits / drives (profile has none) ----------------------------------
    p = cfg.printer
    for key, val in (('max_velocity', p.max_velocity), ('max_accel', p.max_accel),
                     ('max_z_velocity', p.max_z_velocity), ('max_z_accel', p.max_z_accel),
                     ('square_corner_velocity', p.square_corner_velocity)):
        add(ParamRow(f'printer.{key}', 'motion_limits', val, None, MISSING,
                     'a gépprofil nem tartalmaz sebesség-/gyorsuláskorlátot; csak a vezérlési '
                     'struktúrában tárolva'))
    for s in cfg.steppers:
        if s.name in ('stepper_x', 'stepper_y'):
            add(ParamRow(f'{s.name}.rotation_distance/microsteps', 'drive',
                         {'rotation_distance': s.rotation_distance, 'microsteps': s.microsteps,
                          'full_steps_per_rotation': s.full_steps_per_rotation,
                          'steps_per_mm': s.steps_per_mm}, None, MISSING,
                         'hajtásadat csak a Klipperben'))

    # -- extruder / nozzle ------------------------------------------------------
    e = cfg.extruder
    pn = head.get('nozzle_diameter_mm')
    add(ParamRow('extruder.nozzle_diameter', 'extruder', None if e is None else e.nozzle_diameter,
                 pn, MISSING if e is None or e.nozzle_diameter is None or pn is None else
                 (MATCH if _close(e.nozzle_diameter, pn) else DIFFERENT)))
    add(ParamRow('extruder.filament_diameter', 'extruder',
                 None if e is None else e.filament_diameter, None, MISSING,
                 'a profil nem tárol filamentátmérőt'))
    if e is not None:
        add(ParamRow('extruder.steps', 'extruder',
                     {'rotation_distance': e.stepper.rotation_distance,
                      'gear_ratio': e.stepper.gear_ratio, 'microsteps': e.stepper.microsteps,
                      'full_steps_per_rotation': e.stepper.full_steps_per_rotation,
                      'full_steps_source': e.stepper.full_steps_source,
                      'steps_per_mm': e.stepper.steps_per_mm}, None, MISSING,
                     'extruder-hajtás csak a Klipperben'))
    add(ParamRow('heater_block.geometry', 'extruder', None,
                 (head.get('heater_block') or {}).get('bounding_box_mm'), MISSING,
                 'a Klipper nem ír le fűtőblokk-geometriát; a profilban névleges (= fejdoboz)'))

    # -- bed / homing / probe -------------------------------------------------------
    center = bedd.get('center_world_mm')
    pc = (float(center['x']), float(center['y'])) if center else \
        tuple(float(v) for v in bed.level_plate_center_xy) if \
        getattr(bed, 'level_plate_center_xy', None) is not None else None
    add(ParamRow('safe_z_home.home_xy_position', 'bed', cfg.safe_z_home_xy, pc,
                 MISSING if cfg.safe_z_home_xy is None or pc is None else
                 _pair_status(cfg.safe_z_home_xy, pc),
                 'a printer.cfg megjegyzése szerint ez az ágy közepe; a profil asztalközéppontja '
                 f'{pc}'))
    size = (float(bed.platform_width), float(bed.platform_depth))
    add(ParamRow('bed.size_mm', 'bed', None, size, MISSING,
                 'a Klipper nem tárol asztalméretet'))
    if cfg.bed_mesh_min is not None and cfg.bed_mesh_max is not None and pc is not None:
        lo = (pc[0] - size[0] / 2, pc[1] - size[1] / 2)
        hi = (pc[0] + size[0] / 2, pc[1] + size[1] / 2)
        inside = all(lo[i] <= cfg.bed_mesh_min[i] and cfg.bed_mesh_max[i] <= hi[i]
                     for i in range(2))
        add(ParamRow('bed_mesh.mesh_min/max', 'bed', (cfg.bed_mesh_min, cfg.bed_mesh_max),
                     (lo, hi), UNMAPPED,
                     ('a hálótartomány a profil asztalán belül van' if inside else
                      'a hálótartomány KILÓG a profil asztaláról')
                     + ' (szondakoordináta, nem fúvóka)'))
    if cfg.probe is not None:
        add(ParamRow(f'{cfg.probe.kind}.offsets', 'bed',
                     (cfg.probe.x_offset, cfg.probe.y_offset, cfg.probe.z_offset), None, MISSING,
                     'a szonda nincs a gépprofilban'))
    rep.rows = [replace(r, interpretation=interpret_row(r)) for r in rep.rows]
    rep.import_issues = [{'level': i.level, 'message': i.message}
                         for i in getattr(cfg, 'issues', ())]
    return rep
