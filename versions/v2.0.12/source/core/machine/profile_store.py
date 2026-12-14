"""GUI-01.2: stored machine and slicing profiles with immutable numeric IDs.

Layout under the project data root (``<project>/profiles``)::

    profiles/machines/000.json        machine profile records (000 = default)
    profiles/slicing/000.json         slicing profile records (000 = program defaults)
    profiles/<kind>/history/<id>/r0001.json   every saved revision, written once
    profiles/active_profiles.json     the last selected machine and slicing IDs

A machine record does not describe a machine. It names one profile of the shared
service ``core.machine.machine_profiles`` (``machine_profile``: ``config-v1.2`` or the
``legacy`` alias), which alone resolves, builds and validates the machine; geometry,
limits, config IDs and fingerprints are never stored or changed here. A slicing record
holds the GUI settings (the keys of FIVEAXIS_GUI_SETTINGS_V1 except ``machine_profile``)
and a separate reference to a machine record.

Rules: IDs are three digits, given once and never changed or reused; display names are
unique per kind (case and surrounding spaces ignored); every explicit save makes a new
revision (and a write-once history file); built-in records (machine 000 and 001, slicing
000) are protected; every write is atomic (temporary file + ``os.replace`` / ``os.link``);
a missing, unreadable or invalid record or selection is an error, never replaced by
another record. The module imports neither Qt nor numpy.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
import datetime as _dt
import hashlib
import json
import os
from pathlib import Path
import re
import uuid
from typing import Callable, Dict, List, Optional

MACHINE, SLICING = 'machine', 'slicing'
KIND_DIRS = {MACHINE: 'machines', SLICING: 'slicing'}
KIND_TITLES = {MACHINE: 'gépprofil', SLICING: 'szeletelési profil'}
CONTRACTS = {MACHINE: 'FIVEAXIS_MACHINE_PROFILE_RECORD_V1',
             SLICING: 'FIVEAXIS_SLICING_PROFILE_V1'}
ACTIVE_CONTRACT = 'FIVEAXIS_ACTIVE_PROFILES_V1'
ACTIVE_FILE = 'active_profiles.json'
SETTINGS_CONTRACT = 'FIVEAXIS_GUI_SETTINGS_V1'
DEFAULT_ID = '000'
LEGACY_ID = '001'
ID_PATTERN = re.compile(r'^\d{3}$')
MAX_ID = 999
# The 29 keys of FIVEAXIS_GUI_SETTINGS_V1 (GUI-01.1); ``machine_profile`` is the machine
# reference, the other 28 are the slicing / UI settings of a slicing profile.
SETTINGS_V1_KEYS = (
    'machine_profile', 'extrusion_width_mm', 'layer_height_mm', 'max_overhang_pct',
    'sequence_mode', 's2_preset', 'sequence_step_mm', 'max_layers', 'geometry_mode',
    'calibration_spacing_mm', 'calibration_layer_height_mm', 'calibration_min_tilt_deg',
    'calibration_max_tilt_deg', 'calibration_tilt_step_deg', 'calibration_azimuth_step_deg',
    'headless_collision', 'headless_stl_clearance_mm', 'view_layout', 'machine_view',
    'show_contour', 'show_plane', 'show_normal', 'show_neighbours', 'show_rose',
    'layer_display', 'show_invalid_layers', 'show_prev_projection', 'stl_opacity_pct',
    'geometry_collect')
MACHINE_KEY = 'machine_profile'
# Built-in records (written once when missing, never overwritten, protected).
BUILTIN_MACHINES = {
    DEFAULT_ID: ('config-v1.2 (alapértelmezett)', 'config-v1.2',
                 'A fejlesztési alapprofil: config/fiveaxis_machine_geometry_v1_2.json.'),
    LEGACY_ID: ('legacy (régi beépített gép)', 'legacy',
                'A v2.0.11 beépített gépe; csak kifejezett választással.'),
}
BUILTIN_SLICING = {
    DEFAULT_ID: ('Alapértelmezett (program-alapértékek)',
                 'A program indításkori beállításai; nem tárol értékeket, ezért mindig '
                 'a futó program alapértékeit jelenti.'),
}


class ProfileStoreError(ValueError):
    """A profile file or selection is missing, unreadable, invalid or may not be written."""


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def name_key(name: str) -> str:
    """Display names are unique per kind regardless of case and surrounding spaces."""
    return ' '.join(str(name).split()).casefold()


def content_sha256(data: dict) -> str:
    """Hash of a record without its bookkeeping (revision, times, hash)."""
    body = {k: v for k, v in data.items()
            if k not in ('revision', 'created_utc', 'saved_utc', 'content_sha256')}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode('utf-8')).hexdigest()


def _dump(data) -> bytes:
    return (json.dumps(data, indent=1, ensure_ascii=False, allow_nan=False) + '\n').encode(
        'utf-8')


def _fsync_dir(directory: Path):
    try:
        fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_temp(path: Path, payload: bytes) -> Path:
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp')
    try:
        with open(tmp, 'xb') as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def atomic_replace(path: Path, data) -> None:
    """Write JSON so that readers see the old or the new file, never a partial one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _write_temp(path, _dump(data))
    try:
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    _fsync_dir(path.parent)


def atomic_create(path: Path, data) -> None:
    """Like ``atomic_replace`` but never overwrites: FileExistsError if ``path`` exists."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _write_temp(path, _dump(data))
    try:
        os.link(tmp, path)            # atomic and exclusive
    finally:
        tmp.unlink(missing_ok=True)
    _fsync_dir(path.parent)


@dataclass(frozen=True)
class ProfileRecord:
    kind: str
    data: dict
    path: Optional[Path] = None

    @property
    def id(self) -> str:
        return self.data['id']

    @property
    def name(self) -> str:
        return self.data['name']

    @property
    def revision(self) -> int:
        return self.data['revision']

    @property
    def builtin(self) -> bool:
        return bool(self.data.get('builtin'))

    @property
    def protected(self) -> bool:
        return bool(self.data.get('protected'))

    @property
    def machine_profile(self) -> Optional[str]:
        """Machine records: the name for ``machine_profiles`` (the shared resolver)."""
        return self.data.get('machine_profile')

    @property
    def values(self) -> Optional[dict]:
        """Slicing records: the settings (None for 000 = the program defaults)."""
        values = self.data.get('values')
        return None if values is None else copy.deepcopy(values)

    @property
    def machine_ref(self) -> Optional[dict]:
        ref = self.data.get('machine_ref')
        return None if ref is None else dict(ref)

    def label(self) -> str:
        return f'{self.id} · {self.name}'

    def summary(self) -> dict:
        return {'id': self.id, 'name': self.name, 'revision': self.revision}


def validate_record(kind: str, data, stem: Optional[str] = None) -> dict:
    """Return ``data`` if it is a well-formed record of ``kind``; else ProfileStoreError."""
    title = KIND_TITLES[kind]
    if not isinstance(data, dict):
        raise ProfileStoreError(f'A(z) {title} nem JSON-objektum.')
    problems = []
    if data.get('contract') != CONTRACTS[kind]:
        problems.append(f'contract ≠ {CONTRACTS[kind]}')
    if data.get('kind') != kind:
        problems.append(f'kind ≠ {kind}')
    rid = data.get('id')
    if not isinstance(rid, str) or not ID_PATTERN.match(rid):
        problems.append(f'érvénytelen azonosító: {rid!r}')
    elif stem is not None and rid != stem:
        problems.append(f'az azonosító ({rid}) nem a fájlnév ({stem}.json)')
    name = data.get('name')
    if not isinstance(name, str) or not name.strip():
        problems.append('üres megjelenítési név')
    revision = data.get('revision')
    if type(revision) is not int or revision < 1:
        problems.append(f'érvénytelen revízió: {revision!r}')
    for key in ('builtin', 'protected'):
        if not isinstance(data.get(key), bool):
            problems.append(f'{key} nem logikai érték')
    if kind == MACHINE:
        base = data.get('machine_profile')
        if not isinstance(base, str) or not base:
            problems.append('hiányzik a machine_profile (a machine_profiles neve)')
    else:
        values = data.get('values')
        if values is None:
            if rid != DEFAULT_ID:
                problems.append('csak a 000 profil lehet értékek nélküli (program-alapértékek)')
        elif not isinstance(values, dict) or MACHINE_KEY in values:
            problems.append('a values objektum kell, machine_profile nélkül')
        ref = data.get('machine_ref')
        if ref is not None and not (isinstance(ref, dict) and isinstance(
                ref.get('machine_profile'), str) and (ref.get('id') is None or (
                isinstance(ref.get('id'), str) and ID_PATTERN.match(ref['id'])))):
            problems.append(f'érvénytelen machine_ref: {ref!r}')
    if problems:
        raise ProfileStoreError(f'Hibás {title} ({rid if isinstance(rid, str) else "?"}): '
                                + '; '.join(problems))
    return data


def settings_document_values(document) -> dict:
    """The values of a FIVEAXIS_GUI_SETTINGS_V1 document (ProfileStoreError otherwise)."""
    if not isinstance(document, dict) or document.get('contract') != SETTINGS_CONTRACT:
        raise ProfileStoreError(f'Nem {SETTINGS_CONTRACT} beállításfájl.')
    values = document.get('values')
    if not isinstance(values, dict):
        raise ProfileStoreError('A beállításfájl „values” mezője nem objektum.')
    machine = values.get(MACHINE_KEY)
    if machine is not None and not isinstance(machine, str):
        raise ProfileStoreError('A machine_profile érték nem szöveg.')
    return values


class ProfileStore:
    """Machine and slicing profile records under ``root`` (``None``: built-ins only, read only)."""

    def __init__(self, root=None, *, software_version: str = '2.0.12'):
        self.root = None if root is None else Path(root)
        self.software_version = software_version
        self.problems: List[str] = []          # invalid files met by the last listing
        self.kept_invalid_selection: Optional[Path] = None   # set by write_active

    # -- paths -----------------------------------------------------------------
    @property
    def writable(self) -> bool:
        return self.root is not None

    def directory(self, kind: str) -> Path:
        return self.root / KIND_DIRS[kind]

    def path(self, kind: str, rid: str) -> Path:
        return self.directory(kind) / f'{rid}.json'

    def history_path(self, kind: str, rid: str, revision: int) -> Path:
        return self.directory(kind) / 'history' / rid / f'r{revision:04d}.json'

    @property
    def active_path(self) -> Optional[Path]:
        return None if self.root is None else self.root / ACTIVE_FILE

    def _require_writable(self):
        if self.root is None:
            raise ProfileStoreError('Nincs írható profiltár (csak a beépített profilok '
                                    'érhetők el).')

    # -- built-ins ---------------------------------------------------------------
    def _builtin(self, kind: str, rid: str, identity: Optional[dict] = None) -> dict:
        now = utc_now()
        if kind == MACHINE:
            name, base, note = BUILTIN_MACHINES[rid]
            data = {'contract': CONTRACTS[MACHINE], 'kind': MACHINE, 'id': rid, 'name': name,
                    'revision': 1, 'builtin': True, 'protected': True,
                    'machine_profile': base, 'description': note,
                    'identity_at_save': identity}
        else:
            name, note = BUILTIN_SLICING[rid]
            data = {'contract': CONTRACTS[SLICING], 'kind': SLICING, 'id': rid, 'name': name,
                    'revision': 1, 'builtin': True, 'protected': True,
                    'settings_contract': SETTINGS_CONTRACT, 'values': None,
                    'machine_ref': None, 'description': note}
        data.update(created_utc=now, saved_utc=now, software_version=self.software_version)
        data['content_sha256'] = content_sha256(data)
        return data

    def builtin_ids(self, kind: str):
        return tuple(BUILTIN_MACHINES if kind == MACHINE else BUILTIN_SLICING)

    def ensure_layout(self, identity_of: Optional[Callable[[str], Optional[dict]]] = None):
        """Create the folders and the missing built-in records (never overwrites).

        ``identity_of(machine_profile)`` may give the shared service's identity
        (config ID, fingerprints) to keep in a new built-in machine record. Returns the
        created paths.
        """
        self._require_writable()
        created = []
        for kind in (MACHINE, SLICING):
            directory = self.directory(kind)
            if not directory.is_dir():
                directory.mkdir(parents=True, exist_ok=True)
                created.append(directory)
            for rid in self.builtin_ids(kind):
                path = self.path(kind, rid)
                if path.exists():
                    continue
                identity = None
                if kind == MACHINE and identity_of is not None:
                    identity = identity_of(BUILTIN_MACHINES[rid][1])
                data = self._builtin(kind, rid, identity)
                try:
                    atomic_create(path, data)
                except FileExistsError:
                    continue
                atomic_create(self.history_path(kind, rid, 1), data)
                created.append(path)
        return created

    # -- reading -------------------------------------------------------------------
    def _read(self, kind: str, path: Path) -> ProfileRecord:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            raise ProfileStoreError(f'Nem található: {path}') from None
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProfileStoreError(f'Nem olvasható: {path} ({type(exc).__name__}: {exc})') \
                from None
        return ProfileRecord(kind, validate_record(kind, data, path.stem), path)

    def records(self, kind: str) -> List[ProfileRecord]:
        """Valid records sorted by ID; invalid files are listed in ``self.problems``."""
        self.problems = []
        if self.root is None:
            return [ProfileRecord(kind, self._builtin(kind, rid))
                    for rid in self.builtin_ids(kind)]
        directory = self.directory(kind)
        if not directory.is_dir():
            return []
        out, names = [], {}
        for path in sorted(directory.glob('*.json')):
            if not ID_PATTERN.match(path.stem):
                continue
            try:
                record = self._read(kind, path)
            except ProfileStoreError as exc:
                self.problems.append(str(exc))
                continue
            key = name_key(record.name)
            if key in names:
                self.problems.append(f'Ismétlődő név: „{record.name}” ({names[key]}, '
                                     f'{record.id})')
            names.setdefault(key, record.id)
            out.append(record)
        return out

    def get(self, kind: str, rid: str) -> ProfileRecord:
        if not isinstance(rid, str) or not ID_PATTERN.match(rid):
            raise ProfileStoreError(f'Érvénytelen {KIND_TITLES[kind]}-azonosító: {rid!r}')
        if self.root is None:
            if rid in self.builtin_ids(kind):
                return ProfileRecord(kind, self._builtin(kind, rid))
            raise ProfileStoreError(f'Nincs {KIND_TITLES[kind]} ezzel az azonosítóval: {rid} '
                                    '(nincs profiltár)')
        return self._read(kind, self.path(kind, rid))

    def machine_record_for(self, machine_profile: str) -> Optional[ProfileRecord]:
        """The built-in machine record of a ``machine_profiles`` name (or None)."""
        for rid, (_name, base, _note) in BUILTIN_MACHINES.items():
            if base == machine_profile:
                try:
                    return self.get(MACHINE, rid)
                except ProfileStoreError:
                    return None
        return None

    # -- writing -------------------------------------------------------------------
    def _check_name(self, kind: str, name, own_id: Optional[str] = None) -> str:
        if not isinstance(name, str) or not name.strip():
            raise ProfileStoreError('A profilnév nem lehet üres.')
        name = ' '.join(name.split())
        for record in self.records(kind):
            if record.id != own_id and name_key(record.name) == name_key(name):
                raise ProfileStoreError(f'Már van ilyen nevű {KIND_TITLES[kind]}: '
                                        f'{record.label()}')
        return name

    def _next_id(self, kind: str) -> str:
        used = [int(p.stem) for p in self.directory(kind).glob('*.json')
                if ID_PATTERN.match(p.stem)]
        history = self.directory(kind) / 'history'
        if history.is_dir():          # an ID is never given twice, even if its file is gone
            used += [int(p.name) for p in history.iterdir() if ID_PATTERN.match(p.name)]
        number = max(used + [int(r) for r in self.builtin_ids(kind)]) + 1
        if number > MAX_ID:
            raise ProfileStoreError(f'Elfogytak a {KIND_TITLES[kind]}-azonosítók.')
        return f'{number:03d}'

    def create(self, kind: str, name: str, body: dict) -> ProfileRecord:
        """A new record (revision 1) with the next free ID; ``body`` = the kind's fields."""
        self._require_writable()
        name = self._check_name(kind, name)
        now = utc_now()
        for _ in range(5):
            rid = self._next_id(kind)
            data = {'contract': CONTRACTS[kind], 'kind': kind, 'id': rid, 'name': name,
                    'revision': 1, 'builtin': False, 'protected': False,
                    **copy.deepcopy(body),
                    'created_utc': now, 'saved_utc': now,
                    'software_version': self.software_version}
            data['content_sha256'] = content_sha256(data)
            validate_record(kind, data, rid)
            try:
                atomic_create(self.path(kind, rid), data)
            except FileExistsError:
                continue                   # another instance took this ID: take the next
            atomic_create(self.history_path(kind, rid, 1), data)
            return ProfileRecord(kind, data, self.path(kind, rid))
        raise ProfileStoreError('Nem sikerült új azonosítót foglalni.')

    def duplicate(self, kind: str, rid: str, name: str) -> ProfileRecord:
        source = self.get(kind, rid)
        body = {k: v for k, v in source.data.items() if k not in (
            'contract', 'kind', 'id', 'name', 'revision', 'builtin', 'protected',
            'created_utc', 'saved_utc', 'software_version', 'content_sha256')}
        if kind == SLICING and body.get('values') is None:
            raise ProfileStoreError('A 000 profil nem tárol értékeket: a jelenlegi '
                                    'beállításokat mentsd új profilként.')
        body['derived_from'] = {'id': source.id, 'revision': source.revision}
        return self.create(kind, name, body)

    def save(self, kind: str, rid: str, base_revision: int, *, name: Optional[str] = None,
             changes: Optional[dict] = None) -> ProfileRecord:
        """Explicit save: a new revision of an unprotected record (optimistic check)."""
        self._require_writable()
        current = self.get(kind, rid)
        if current.protected:
            raise ProfileStoreError(f'A(z) {current.label()} védett profil; mentsd új '
                                    'profilként.')
        if current.revision != base_revision:
            raise ProfileStoreError(f'A(z) {current.label()} közben megváltozott (revízió '
                                    f'{current.revision}, a szerkesztett {base_revision}).')
        data = copy.deepcopy(current.data)
        if name is not None:
            data['name'] = self._check_name(kind, name, own_id=rid)
        for key, value in (changes or {}).items():
            if key in ('contract', 'kind', 'id', 'revision', 'builtin', 'protected',
                       'created_utc', 'saved_utc', 'content_sha256'):
                raise ProfileStoreError(f'A(z) {key} mező nem módosítható.')
            data[key] = copy.deepcopy(value)
        data['revision'] = current.revision + 1
        data['saved_utc'] = utc_now()
        data['software_version'] = self.software_version
        data['content_sha256'] = content_sha256(data)
        validate_record(kind, data, rid)
        atomic_create(self.history_path(kind, rid, data['revision']), data)
        atomic_replace(self.path(kind, rid), data)
        return ProfileRecord(kind, data, self.path(kind, rid))

    # -- slicing presets from FIVEAXIS_GUI_SETTINGS_V1 files --------------------------
    def slicing_body(self, values: dict, machine_ref: Optional[dict], **extra) -> dict:
        """Fields of a slicing record: the settings without the machine, and the machine."""
        values = {k: copy.deepcopy(v) for k, v in values.items() if k != MACHINE_KEY}
        return {'settings_contract': SETTINGS_CONTRACT, 'values': values,
                'machine_ref': machine_ref, **extra}

    def machine_ref_for(self, machine_profile: Optional[str]) -> Optional[dict]:
        if machine_profile is None:
            return None
        record = self.machine_record_for(machine_profile)
        return {'id': record.id if record is not None else None,
                'machine_profile': machine_profile}

    def import_settings_file(self, path, name: Optional[str] = None) -> ProfileRecord:
        """A slicing profile from a FIVEAXIS_GUI_SETTINGS_V1 file; the file is only read.

        Nothing is dropped: the 28 settings go to ``values``, ``machine_profile`` to
        ``machine_ref`` and the whole document, byte hash included, to ``source``. A file
        already imported (same SHA-256) gives the existing record back.
        """
        path = Path(path)
        try:
            raw = path.read_bytes()
            document = json.loads(raw.decode('utf-8'))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProfileStoreError(f'A beállításfájl nem olvasható: {path} '
                                    f'({type(exc).__name__}: {exc})') from None
        values = settings_document_values(document)
        digest = hashlib.sha256(raw).hexdigest()
        for record in self.records(SLICING):
            if (record.data.get('source') or {}).get('sha256') == digest:
                return record
        known = set(SETTINGS_V1_KEYS)
        source = {'kind': 'FIVEAXIS_GUI_SETTINGS_V1_FILE', 'file': path.name,
                  'path': str(path.resolve()), 'sha256': digest, 'size': len(raw),
                  'imported_utc': utc_now(), 'document': document,
                  'missing_keys': [k for k in SETTINGS_V1_KEYS if k not in values],
                  'unknown_keys': sorted(k for k in values if k not in known)}
        body = self.slicing_body(values, self.machine_ref_for(values.get(MACHINE_KEY)),
                                 source=source)
        return self.create(SLICING, name or path.stem, body)

    @staticmethod
    def settings_document(record: ProfileRecord, *, saved_utc: Optional[str] = None) -> dict:
        """A FIVEAXIS_GUI_SETTINGS_V1 document of a slicing record (export, round trip)."""
        if record.kind != SLICING or record.values is None:
            raise ProfileStoreError('Csak értékeket tároló szeletelési profil exportálható.')
        ref = record.machine_ref or {}
        values = {}
        if ref.get('machine_profile') is not None:
            values[MACHINE_KEY] = ref['machine_profile']
        values.update(record.values)
        source = record.data.get('source') or {}
        document = source.get('document') or {}
        return {'contract': SETTINGS_CONTRACT,
                'software_version': document.get('software_version',
                                                 record.data.get('software_version')),
                'saved_utc': saved_utc or document.get('saved_utc', record.data['saved_utc']),
                'values': {k: values[k] for k in _ordered(values, document.get('values'))}}

    # -- the last selection ---------------------------------------------------------
    def read_active(self) -> Optional[Dict[str, Optional[str]]]:
        """{'machine_id', 'slicing_id'} or None (nothing selected yet); invalid → error."""
        path = self.active_path
        if path is None or not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProfileStoreError(f'A profilválasztás nem olvasható: {path} '
                                    f'({type(exc).__name__}: {exc})') from None
        if not isinstance(data, dict) or data.get('contract') != ACTIVE_CONTRACT:
            raise ProfileStoreError(f'A profilválasztás nem {ACTIVE_CONTRACT}: {path}')
        out = {}
        for key in ('machine_id', 'slicing_id'):
            value = data.get(key)
            if value is not None and not (isinstance(value, str) and ID_PATTERN.match(value)):
                raise ProfileStoreError(f'A profilválasztás {key} mezője érvénytelen: '
                                        f'{value!r}')
            out[key] = value
        return out

    def write_active(self, machine_id: Optional[str], slicing_id: Optional[str]) -> dict:
        """Atomic; an invalid file there is kept beside (``kept_invalid_selection``)."""
        self._require_writable()
        for value in (machine_id, slicing_id):
            if value is not None and not ID_PATTERN.match(str(value)):
                raise ProfileStoreError(f'Érvénytelen azonosító: {value!r}')
        data = {'contract': ACTIVE_CONTRACT, 'machine_id': machine_id,
                'slicing_id': slicing_id, 'saved_utc': utc_now(),
                'software_version': self.software_version}
        self.kept_invalid_selection = self._keep_invalid_selection()
        atomic_replace(self.active_path, data)
        return data

    def _keep_invalid_selection(self) -> Optional[Path]:
        """An unreadable / invalid selection file is never lost: before it is replaced it
        gets a second name (hard link, exclusive) ``active_profiles.json.invalid-<UTC>``."""
        path = self.active_path
        if not path.exists():
            return None
        try:
            self.read_active()
            return None
        except ProfileStoreError:
            pass
        stamp = utc_now().replace(':', '').replace('-', '')
        for n in range(1, 1000):
            kept = path.with_name(f'{path.name}.invalid-{stamp}' + (f'-{n}' if n > 1 else ''))
            try:
                os.link(path, kept)
            except FileExistsError:
                continue
            _fsync_dir(path.parent)
            return kept
        raise ProfileStoreError(f'A hibás profilválasztás nem menthető el: {path}')


def _ordered(values: dict, original) -> list:
    """Keys in the original document's order, then the canonical order, then the rest."""
    order = list(original) if isinstance(original, dict) else []
    order += [k for k in SETTINGS_V1_KEYS if k not in order]
    order += [k for k in values if k not in order]
    return [k for k in order if k in values]
