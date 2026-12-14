"""CONFIG-SYNC-01 – read-only import of a Klipper printer.cfg (control parameters only).

Nothing here writes a file, talks to a printer or changes the FiveAxis machine
profile. The physical geometry stays in the active machine profile; this module only
reads the Klipper *control* configuration into a typed, validated structure
(``KlipperControlConfig``) so it can be compared with the profile
(``klipper_profile_sync``).

Parsing follows Klipper's ``configfile`` semantics as far as they matter here:

* ``[include x]`` is expanded in place, relative to the including file; glob patterns
  are allowed. A missing non-glob include is an ERROR in Klipper – it is reported as
  MISSING here and no substitute data is invented.
* A section that appears again is merged; a later option overrides an earlier one
  (every override is recorded with file and line).
* Full-line comments start with ``#`` or ``;``; inline comments need whitespace before
  ``#`` / ``;``. Indented lines continue the previous option. Option names are
  lower-cased (Python ``configparser``), section names are kept.
* The ``#*# <-- SAVE_CONFIG -->`` block is parsed last and overrides the body (Klipper
  autosave). An autosave option that is also set in the body is reported as a
  conflict.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import asdict, dataclass, field
import glob as _glob
import hashlib
import math
import os
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple

SAVE_CONFIG_MARKER = '#*# <---------------------- SAVE_CONFIG ---------------------->'
FOUND, MISSING, COMMENTED = 'FOUND', 'MISSING', 'COMMENTED'
ORIGIN_BODY, ORIGIN_SAVE = 'config', 'save_config'
Z_STEPPERS = ('stepper_z', 'stepper_z1', 'stepper_z2', 'stepper_z3')

_HEADER = re.compile(r'^\[([^\]]+)\]')
_COMMENTED_INCLUDE = re.compile(r'^\s*[#;]+\s*\[include\s+([^\]]+)\]')
_FORCE_MOVE = re.compile(r'FORCE_MOVE\s+STEPPER=([A-Za-z0-9_]+)', re.IGNORECASE)


class KlipperConfigError(ValueError):
    """The configuration cannot be read at all (e.g. the main file is missing)."""


# ---------------------------------------------------------------------------
# Raw layer: sections, options, provenance
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OptionValue:
    value: str
    file: str
    line: int
    origin: str = ORIGIN_BODY


@dataclass(frozen=True)
class SourceFile:
    path: str
    status: str                     # FOUND / MISSING / COMMENTED
    sha256: Optional[str]
    included_from: Optional[str]
    line: Optional[int]
    pattern: Optional[str] = None


@dataclass(frozen=True)
class Override:
    section: str
    option: str
    old: OptionValue
    new: OptionValue


@dataclass
class RawKlipperConfig:
    root: str
    files: List[SourceFile] = field(default_factory=list)
    sections: 'OrderedDict[str, OrderedDict[str, OptionValue]]' = field(
        default_factory=OrderedDict)
    section_sources: Dict[str, List[Tuple[str, int]]] = field(default_factory=dict)
    overrides: List[Override] = field(default_factory=list)
    save_config: Dict[str, Dict[str, str]] = field(default_factory=dict)
    save_config_conflicts: List[Tuple[str, str]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def get(self, section, option):
        sec = self.sections.get(section)
        return None if sec is None else sec.get(option)

    def has(self, section):
        return section in self.sections

    @property
    def missing_includes(self) -> List[SourceFile]:
        return [f for f in self.files if f.status == MISSING]

    @property
    def complete(self) -> bool:
        return not self.missing_includes


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _strip_inline_comment(text):
    """Remove an inline comment (``#`` or ``;`` preceded by whitespace)."""
    m = re.search(r'\s[#;]', text)
    return (text[:m.start()] if m else text).rstrip()


def _split_body_and_autosave(text):
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if ln.strip() == SAVE_CONFIG_MARKER:
            body = lines[:i]
            auto = []
            for a in lines[i + 1:]:
                s = a.lstrip()
                if s.startswith('#*#'):
                    auto.append(s[3:][1:] if s[3:4] == ' ' else s[3:])
                elif s:
                    auto.append(a)            # Klipper would reject this; keep visible
            return body, auto, i + 1
    return lines, [], None


class _Parser:
    def __init__(self, raw: RawKlipperConfig):
        self.raw = raw
        self.visited = set()

    def _set(self, section, option, value: OptionValue):
        sec = self.raw.sections.setdefault(section, OrderedDict())
        old = sec.get(option)
        if old is not None and old.value != value.value or old is not None and old.file != value.file:
            self.raw.overrides.append(Override(section, option, old, value))
        sec[option] = value

    def parse_lines(self, lines, filename, origin, first_line=1, base_dir=None):
        section = None
        option = None
        buf = []
        start = 0

        def flush():
            nonlocal option, buf
            if section is not None and option is not None:
                value = '\n'.join(buf).strip('\n')
                self._set(section, option, OptionValue(value, filename, start, origin))
            option, buf = None, []

        for idx, line in enumerate(lines):
            lineno = first_line + idx
            stripped = line.strip()
            if origin == ORIGIN_BODY:
                m = _COMMENTED_INCLUDE.match(line)
                if m:
                    self.raw.files.append(SourceFile(
                        str((Path(base_dir) / m.group(1).strip()).resolve())
                        if base_dir else m.group(1).strip(),
                        COMMENTED, None, filename, lineno, m.group(1).strip()))
            if not stripped or stripped.startswith(('#', ';')):
                continue
            if line[:1] in (' ', '\t'):
                if option is None:
                    self.raw.warnings.append(f'{filename}:{lineno}: behúzott sor opció nélkül')
                    continue
                buf.append(_strip_inline_comment(stripped))
                continue
            h = _HEADER.match(stripped)
            if h:
                flush()
                name = h.group(1).strip()
                if name.startswith('include ') and origin == ORIGIN_BODY:
                    section = None
                    self.include(name[len('include '):].strip(), filename, lineno, base_dir)
                    continue
                section = name
                self.raw.sections.setdefault(section, OrderedDict())
                self.raw.section_sources.setdefault(section, []).append((filename, lineno))
                continue
            if section is None:
                if origin != ORIGIN_SAVE:     # SAVE_CONFIG header text before the first section
                    self.raw.warnings.append(
                        f'{filename}:{lineno}: opció szakasz nélkül: {stripped}')
                continue
            flush()
            m = re.match(r'([^:=]+?)\s*[:=]\s*(.*)$', stripped)
            if not m:
                self.raw.warnings.append(f'{filename}:{lineno}: nem értelmezhető sor: {stripped}')
                continue
            option = m.group(1).strip().lower()
            buf = [_strip_inline_comment(m.group(2))]
            start = lineno
        flush()

    def include(self, pattern, parent, lineno, base_dir):
        base = Path(base_dir)
        full = str(base / pattern)
        if any(c in pattern for c in '*?['):
            matches = sorted(_glob.glob(full))
            if not matches:
                self.raw.files.append(SourceFile(full, MISSING, None, parent, lineno, pattern))
                self.raw.warnings.append(f'{parent}:{lineno}: az include-minta nem talált '
                                         f'fájlt: {pattern}')
            for m in matches:
                self.read_file(m, parent, lineno, pattern)
            return
        if not os.path.isfile(full):
            self.raw.files.append(SourceFile(str(Path(full).resolve()), MISSING, None, parent,
                                             lineno, pattern))
            self.raw.warnings.append(
                f'{parent}:{lineno}: hiányzó include: {pattern} (Klipper ezzel nem indulna; '
                'helyettesítő adat nincs)')
            return
        self.read_file(full, parent, lineno, pattern)

    def read_file(self, path, parent=None, lineno=None, pattern=None, *, root=False):
        path = str(Path(path).resolve())
        if path in self.visited:
            self.raw.warnings.append(f'körkörös include kihagyva: {path}')
            return
        self.visited.add(path)
        text = Path(path).read_text(encoding='utf-8', errors='replace')
        self.raw.files.append(SourceFile(path, FOUND, _sha256(path), parent, lineno, pattern))
        body, auto, auto_line = _split_body_and_autosave(text)
        self.parse_lines(body, path, ORIGIN_BODY, 1, os.path.dirname(path))
        if auto:
            if not root:
                self.raw.warnings.append(f'{path}: SAVE_CONFIG blokk include-olt fájlban')
            body_values = {(s, o): v for s, opts in self.raw.sections.items()
                           for o, v in opts.items()}
            before = len(self.raw.overrides)
            self.parse_lines(auto, path, ORIGIN_SAVE, auto_line + 1, os.path.dirname(path))
            for ov in self.raw.overrides[before:]:
                if ov.new.origin == ORIGIN_SAVE and (ov.section, ov.option) in body_values:
                    self.raw.save_config_conflicts.append((ov.section, ov.option))
            for s, opts in self.raw.sections.items():
                for o, v in opts.items():
                    if v.origin == ORIGIN_SAVE:
                        self.raw.save_config.setdefault(s, {})[o] = v.value


def read_raw_config(path) -> RawKlipperConfig:
    """Parse ``path`` and its includes without touching anything."""
    path = Path(path)
    if not path.is_file():
        raise KlipperConfigError(f'A Klipper-konfiguráció nem található: {path}')
    raw = RawKlipperConfig(str(path.resolve()))
    _Parser(raw).read_file(path, root=True)
    return raw


# ---------------------------------------------------------------------------
# Typed control configuration
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Issue:
    level: str                      # ERROR / WARNING / INFO
    section: Optional[str]
    option: Optional[str]
    message: str


def _num(name, value, *, positive=False, integer=False):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f'{name}: szám kell, kaptam {type(value).__name__}')
    if not math.isfinite(float(value)):
        raise ValueError(f'{name}: nem véges')
    if integer and int(value) != value:
        raise ValueError(f'{name}: egész kell')
    if positive and value <= 0:
        raise ValueError(f'{name}: pozitív kell')
    return value


@dataclass(frozen=True)
class PrinterLimits:
    kinematics: Optional[str]
    max_velocity: Optional[float]
    max_accel: Optional[float]
    max_z_velocity: Optional[float]
    max_z_accel: Optional[float]
    square_corner_velocity: Optional[float]

    def __post_init__(self):
        for n in ('max_velocity', 'max_accel', 'max_z_velocity', 'max_z_accel'):
            _num(n, getattr(self, n), positive=True)
        _num('square_corner_velocity', self.square_corner_velocity)


@dataclass(frozen=True)
class DriverConfig:
    kind: Optional[str]
    run_current: Optional[float]
    hold_current: Optional[float]
    interpolate: Optional[bool]
    stealthchop_threshold: Optional[float]


@dataclass(frozen=True)
class StepperConfig:
    name: str
    step_pin: Optional[str]
    dir_pin: Optional[str]
    enable_pin: Optional[str]
    rotation_distance: Optional[float]
    microsteps: Optional[int]
    full_steps_per_rotation: Optional[int]
    full_steps_source: str          # 'config' / 'klipper_default'
    gear_ratio: Optional[Tuple[Tuple[float, float], ...]]
    position_min: Optional[float]
    position_max: Optional[float]
    position_endstop: Optional[float]
    position_endstop_origin: Optional[str]
    endstop_pin: Optional[str]
    homing_speed: Optional[float]
    driver: Optional[DriverConfig]

    def __post_init__(self):
        _num('rotation_distance', self.rotation_distance, positive=True)
        _num('microsteps', self.microsteps, positive=True, integer=True)
        _num('full_steps_per_rotation', self.full_steps_per_rotation, positive=True,
             integer=True)
        for n in ('position_min', 'position_max', 'position_endstop', 'homing_speed'):
            _num(n, getattr(self, n))
        if (self.position_min is not None and self.position_max is not None
                and self.position_min >= self.position_max):
            raise ValueError(f'{self.name}: position_min ≥ position_max')

    @property
    def dir_inverted(self) -> Optional[bool]:
        return None if self.dir_pin is None else self.dir_pin.lstrip('^~').startswith('!')

    @property
    def gear_factor(self) -> float:
        f = 1.0
        for a, b in self.gear_ratio or ():
            f *= a / b
        return f

    @property
    def steps_per_mm(self) -> Optional[float]:
        if None in (self.rotation_distance, self.microsteps, self.full_steps_per_rotation):
            return None
        return self.full_steps_per_rotation * self.microsteps * self.gear_factor / \
            self.rotation_distance


@dataclass(frozen=True)
class ZTiltConfig:
    z_positions: Tuple[Tuple[float, float], ...]
    points: Tuple[Tuple[float, float], ...]
    speed: Optional[float]
    horizontal_move_z: Optional[float]
    retries: Optional[int]
    retry_tolerance: Optional[float]

    def __post_init__(self):
        for p in self.z_positions + self.points:
            if len(p) != 2:
                raise ValueError('z_tilt: X,Y párok kellenek')
            for v in p:
                _num('z_tilt koordináta', v)


@dataclass(frozen=True)
class ExtruderConfig:
    stepper: StepperConfig
    nozzle_diameter: Optional[float]
    filament_diameter: Optional[float]
    min_temp: Optional[float]
    max_temp: Optional[float]

    def __post_init__(self):
        _num('nozzle_diameter', self.nozzle_diameter, positive=True)
        _num('filament_diameter', self.filament_diameter, positive=True)


@dataclass(frozen=True)
class ProbeConfig:
    kind: str
    x_offset: Optional[float]
    y_offset: Optional[float]
    z_offset: Optional[float]
    z_offset_origin: Optional[str]


@dataclass(frozen=True)
class KlipperControlConfig:
    """Control parameters read from Klipper; never the physical machine geometry."""
    root: str
    files: Tuple[SourceFile, ...]
    printer: PrinterLimits
    steppers: Tuple[StepperConfig, ...]
    z_steppers: Tuple[str, ...]
    z_tilt: Optional[ZTiltConfig]
    extruder: Optional[ExtruderConfig]
    probe: Optional[ProbeConfig]
    safe_z_home_xy: Optional[Tuple[float, float]]
    bed_mesh_min: Optional[Tuple[float, float]]
    bed_mesh_max: Optional[Tuple[float, float]]
    heater_bed_max_temp: Optional[float]
    input_shaper: Optional[Dict[str, str]]
    z_channel_evidence: Dict[str, Tuple[str, ...]]
    save_config: Dict[str, Dict[str, str]]
    save_config_conflicts: Tuple[Tuple[str, str], ...]
    overrides: Tuple[Override, ...]
    issues: Tuple[Issue, ...]

    @property
    def complete(self) -> bool:
        return not any(f.status == MISSING for f in self.files)

    @property
    def import_status(self) -> str:
        if any(i.level == 'ERROR' for i in self.issues):
            return 'ERROR'
        return 'COMPLETE' if self.complete else 'INCOMPLETE'

    def stepper(self, name) -> Optional[StepperConfig]:
        return next((s for s in self.steppers if s.name == name), None)

    def to_json(self) -> dict:
        def conv(o):
            if isinstance(o, dict):
                return {k: conv(v) for k, v in o.items()}
            if isinstance(o, (list, tuple)):
                return [conv(v) for v in o]
            return o
        out = conv(asdict(self))
        out['import_status'] = self.import_status
        out['steps_per_mm'] = {s.name: s.steps_per_mm for s in self.steppers}
        if self.extruder is not None:
            out['steps_per_mm']['extruder'] = self.extruder.stepper.steps_per_mm
        out['dir_inverted'] = {s.name: s.dir_inverted for s in self.steppers}
        return out


class _Reader:
    def __init__(self, raw: RawKlipperConfig):
        self.raw = raw
        self.issues: List[Issue] = []

    def text(self, section, option):
        v = self.raw.get(section, option)
        return None if v is None else v.value.strip()

    def origin(self, section, option):
        v = self.raw.get(section, option)
        return None if v is None else v.origin

    def float(self, section, option):
        t = self.text(section, option)
        if t is None or t == '':
            return None
        try:
            return float(t)
        except ValueError:
            self.issues.append(Issue('ERROR', section, option, f'nem szám: {t!r}'))
            return None

    def int(self, section, option):
        f = self.float(section, option)
        if f is None:
            return None
        if int(f) != f:
            self.issues.append(Issue('ERROR', section, option, f'egész kell: {f}'))
            return None
        return int(f)

    def bool(self, section, option):
        t = self.text(section, option)
        if t is None:
            return None
        if t.lower() in ('true', '1', 'yes', 'on'):
            return True
        if t.lower() in ('false', '0', 'no', 'off'):
            return False
        self.issues.append(Issue('ERROR', section, option, f'nem logikai érték: {t!r}'))
        return None

    def pairs(self, section, option):
        t = self.text(section, option)
        if t is None:
            return None
        out = []
        for ln in t.replace('\r', '').split('\n'):
            ln = ln.strip()
            if not ln:
                continue
            try:
                parts = [float(x) for x in ln.split(',')]
            except ValueError:
                self.issues.append(Issue('ERROR', section, option, f'hibás pár: {ln!r}'))
                continue
            if len(parts) != 2:
                self.issues.append(Issue('ERROR', section, option, f'X,Y pár kell: {ln!r}'))
                continue
            out.append(tuple(parts))
        return tuple(out)

    def pair(self, section, option):
        p = self.pairs(section, option)
        if p is None:
            return None
        if len(p) != 1:
            self.issues.append(Issue('ERROR', section, option, 'egyetlen X,Y pár kell'))
            return None
        return p[0]

    def gear_ratio(self, section):
        t = self.text(section, 'gear_ratio')
        if t is None:
            return None
        out = []
        for part in t.split(','):
            try:
                a, b = (float(x) for x in part.split(':'))
            except ValueError:
                self.issues.append(Issue('ERROR', section, 'gear_ratio', f'hibás: {t!r}'))
                return None
            out.append((a, b))
        return tuple(out)

    def stepper(self, name, driver_section=None):
        full = self.int(name, 'full_steps_per_rotation')
        source = 'config'
        if full is None:
            full, source = 200, 'klipper_default'
        driver = None
        for kind in ('tmc2209', 'tmc2208', 'tmc2130', 'tmc5160', 'tmc2240', 'tmc2660'):
            sec = f'{kind} {driver_section or name}'
            if self.raw.has(sec):
                driver = DriverConfig(kind, self.float(sec, 'run_current'),
                                      self.float(sec, 'hold_current'),
                                      self.bool(sec, 'interpolate'),
                                      self.float(sec, 'stealthchop_threshold'))
                break
        try:
            return StepperConfig(
                name=name, step_pin=self.text(name, 'step_pin'),
                dir_pin=self.text(name, 'dir_pin'), enable_pin=self.text(name, 'enable_pin'),
                rotation_distance=self.float(name, 'rotation_distance'),
                microsteps=self.int(name, 'microsteps'), full_steps_per_rotation=full,
                full_steps_source=source, gear_ratio=self.gear_ratio(name),
                position_min=self.float(name, 'position_min'),
                position_max=self.float(name, 'position_max'),
                position_endstop=self.float(name, 'position_endstop'),
                position_endstop_origin=self.origin(name, 'position_endstop'),
                endstop_pin=self.text(name, 'endstop_pin'),
                homing_speed=self.float(name, 'homing_speed'), driver=driver)
        except (TypeError, ValueError) as exc:
            self.issues.append(Issue('ERROR', name, None, str(exc)))
            return None


def _z_channel_evidence(raw: RawKlipperConfig) -> Dict[str, Tuple[str, ...]]:
    """Which macros drive which Z stepper (FORCE_MOVE) – naming evidence only."""
    ev: Dict[str, List[str]] = {}
    for name, opts in raw.sections.items():
        if not name.startswith('gcode_macro '):
            continue
        g = opts.get('gcode')
        if g is None:
            continue
        desc = opts.get('description')
        for st in _FORCE_MOVE.findall(g.value):
            label = name[len('gcode_macro '):]
            if desc is not None:
                label += f' ({desc.value.strip()})'
            ev.setdefault(st, []).append(label)
    return {k: tuple(v) for k, v in sorted(ev.items())}


def load_klipper_config(path) -> KlipperControlConfig:
    """Read-only import: ``printer.cfg`` + includes + SAVE_CONFIG → typed structure."""
    raw = read_raw_config(path)
    r = _Reader(raw)
    for f in raw.missing_includes:
        r.issues.append(Issue('WARNING', None, None,
                              f'hiányzó include: {f.pattern} (hivatkozik: '
                              f'{os.path.basename(f.included_from or "")}:{f.line}); '
                              'helyettesítő adat nincs'))
    for w in raw.warnings:
        if 'hiányzó include' not in w:
            r.issues.append(Issue('INFO', None, None, w))
    for s, o in raw.save_config_conflicts:
        r.issues.append(Issue('WARNING', s, o, 'SAVE_CONFIG érték ütközik a törzsben megadottal'))
    try:
        printer = PrinterLimits(r.text('printer', 'kinematics'),
                                r.float('printer', 'max_velocity'),
                                r.float('printer', 'max_accel'),
                                r.float('printer', 'max_z_velocity'),
                                r.float('printer', 'max_z_accel'),
                                r.float('printer', 'square_corner_velocity'))
    except (TypeError, ValueError) as exc:
        r.issues.append(Issue('ERROR', 'printer', None, str(exc)))
        printer = PrinterLimits(r.text('printer', 'kinematics'), None, None, None, None, None)
    if not raw.has('printer'):
        r.issues.append(Issue('ERROR', 'printer', None, 'nincs [printer] szakasz'))
    names = [n for n in ('stepper_x', 'stepper_y') + Z_STEPPERS if raw.has(n)]
    steppers = tuple(s for s in (r.stepper(n) for n in names) if s is not None)
    z_steppers = tuple(n for n in Z_STEPPERS if raw.has(n))
    z_tilt = None
    if raw.has('z_tilt'):
        try:
            z_tilt = ZTiltConfig(r.pairs('z_tilt', 'z_positions') or (),
                                 r.pairs('z_tilt', 'points') or (), r.float('z_tilt', 'speed'),
                                 r.float('z_tilt', 'horizontal_move_z'),
                                 r.int('z_tilt', 'retries'),
                                 r.float('z_tilt', 'retry_tolerance'))
        except (TypeError, ValueError) as exc:
            r.issues.append(Issue('ERROR', 'z_tilt', None, str(exc)))
        if z_tilt is not None and len(z_tilt.z_positions) != len(z_steppers):
            r.issues.append(Issue('WARNING', 'z_tilt', 'z_positions',
                                  f'{len(z_tilt.z_positions)} pozíció, de {len(z_steppers)} '
                                  'Z-léptető'))
    extruder = None
    if raw.has('extruder'):
        st = r.stepper('extruder')
        try:
            extruder = ExtruderConfig(st, r.float('extruder', 'nozzle_diameter'),
                                      r.float('extruder', 'filament_diameter'),
                                      r.float('extruder', 'min_temp'),
                                      r.float('extruder', 'max_temp')) if st else None
        except (TypeError, ValueError) as exc:
            r.issues.append(Issue('ERROR', 'extruder', None, str(exc)))
    probe = None
    for kind in ('bltouch', 'probe', 'beacon', 'cartographer'):
        if raw.has(kind):
            probe = ProbeConfig(kind, r.float(kind, 'x_offset'), r.float(kind, 'y_offset'),
                                r.float(kind, 'z_offset'), r.origin(kind, 'z_offset'))
            break
    z = next((s for s in steppers if s.name == 'stepper_z'), None)
    if (z is not None and z.endstop_pin and 'z_virtual_endstop' in z.endstop_pin
            and z.position_endstop is not None):
        r.issues.append(Issue(
            'WARNING', 'stepper_z', 'position_endstop',
            f'position_endstop = {z.position_endstop:g} ({z.position_endstop_origin}) és '
            f'probe:z_virtual_endstop együtt; a Z-nullpont forrását élő gépen kell igazolni'
            + (f' (szonda z_offset = {probe.z_offset:g})' if probe and probe.z_offset
               is not None else '')))
    shaper = None
    if raw.has('input_shaper'):
        shaper = {k: v.value for k, v in raw.sections['input_shaper'].items()}
    return KlipperControlConfig(
        root=raw.root, files=tuple(raw.files), printer=printer, steppers=steppers,
        z_steppers=z_steppers, z_tilt=z_tilt, extruder=extruder, probe=probe,
        safe_z_home_xy=r.pair('safe_z_home', 'home_xy_position'),
        bed_mesh_min=r.pair('bed_mesh', 'mesh_min'), bed_mesh_max=r.pair('bed_mesh', 'mesh_max'),
        heater_bed_max_temp=r.float('heater_bed', 'max_temp'), input_shaper=shaper,
        z_channel_evidence=_z_channel_evidence(raw), save_config=raw.save_config,
        save_config_conflicts=tuple(raw.save_config_conflicts),
        overrides=tuple(raw.overrides), issues=tuple(r.issues))
