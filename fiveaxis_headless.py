#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FiveAxis: headless kinematic + optional conservative collision replay.

Usage from the FiveAxis project root (next to main.py):
    python3 fiveaxis_headless.py --calibration
    python3 fiveaxis_headless.py slicer_runtime_0031.log slicer_runtime_0032.log
    python3 fiveaxis_headless.py slicer_runtime_0032.log --collision none --summary-only
    python3 fiveaxis_headless.py --generate 2025 --collision none
    python3 fiveaxis_headless.py --generate 50000 --collision pose

This program does NOT import Qt, start the slicer GUI, draw geometry, edit source,
or move hardware. STL checks are tip-vs-object approximations, not complete tool collisions.
It re-solves each logged calibration_sample against the CURRENT project code,
or generates independent 5D X/Y/Z1/Z2/Z3 mesh samples without any logs.

TASK-02.4: the machine (kinematics, motion limits, joint offset) and the
collision world come from a validated machine profile (``--profile``, or the
``FIVEAXIS_MACHINE_PROFILE`` environment variable; default ``config-v1.2``), the
same profile system the GUI uses. A broken profile is an error; nothing falls
back silently to built-in limits. Non-legacy results go to their own folder.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import nullcontext
import csv
import json
import math
import os
from pathlib import Path
import re
import sys
import time
from datetime import datetime, timezone

FIELDS = [
    'source_log', 'source_line', 'index', 'layer',
    'local_x_mm', 'local_y_mm', 'local_z_mm',
    'requested_tilt_deg', 'requested_azimuth_deg', 'virtual_z_enabled',
    'status', 'kinematic_ok', 'collision_checked', 'pose_collision', 'collision',
    'collision_kinds', 'minimum_distance_mm', 'error',
    'head_x_mm', 'head_y_mm', 'head_z_mm',
    'z1_mm', 'z2_mm', 'z3_mm',
    'actual_tilt_deg', 'actual_azimuth_deg',
    'position_error_mm', 'orientation_error_deg',
    'logged_error', 'logged_collision_checked', 'logged_collision', 'logged_position_error_mm',
    'logged_orientation_error_deg', 'logged_minimum_distance_mm',
    'stl_checked', 'stl_tip_collision', 'stl_tip_local_z_mm',
    'stl_surface_min_z_mm', 'stl_surface_max_z_mm', 'stl_error',
]

VERSION_NAME_RE = re.compile(r'v?(\d+(?:\.\d+)+)')
LEGACY_PROFILE = 'legacy'
PROFILE_ENV = 'FIVEAXIS_MACHINE_PROFILE'
# Only for help texts: the backend's machine_profiles.resolve_profile_name decides.
DEFAULT_PROFILE_HELP = 'config-v1.2'
# Status suffix of a target reached only by moving the nozzle Z (--virtual-z).
NOZZLE_Z_SHIFTED_SUFFIX = '_NOZZLE_Z_SHIFTED'
SHIFTABLE_STATUSES = ('VALID', 'KINEMATIC_OK')
# Sampling cap of --generate (a legacy sampling choice, not a machine limit).
GENERATE_TILT_SAMPLING_CAP_DEG = 36.0
TARGET_TOLERANCE = 1e-6
# GEOMETRY-INTEGRATION-01: geometry modes of the STL (core.slicing.geometry_integration.MODES)
GEOMETRY_MODES = ('legacy', 'normalized', 'robust')


def parser():
    p = argparse.ArgumentParser(
        description='FiveAxis numerikus kalibráció és napló-visszajátszás GUI nélkül.')
    p.add_argument('logs', nargs='*', type=Path, help='Opcionális JSONL .log fájlok (visszajátszáshoz)')
    calibration = p.add_argument_group('Napló nélküli kalibrációs kocka')
    calibration.add_argument('--calibration', action='store_true',
                             help='Teljes kinematikai rácsvizsgálat fix fúvókamagassággal')
    calibration.add_argument('--calibration-layer-height', type=float, default=2.0,
                             help='Rétegmagasság mm-ben (alap: 2)')
    calibration.add_argument('--calibration-spacing', type=float, default=5.0,
                             help='XY mintaköz mm-ben (alap: 5)')
    calibration.add_argument('--calibration-min-tilt', type=float, default=0.0,
                             help='Legkisebb dőlés fokban (alap: 0)')
    calibration.add_argument('--calibration-max-tilt', type=float, default=20.0,
                             help='Legnagyobb dőlés fokban (alap: 20)')
    calibration.add_argument('--calibration-tilt-step', type=float, default=5.0,
                             help='Dőlés köztes lépése fokban (alap: 5)')
    calibration.add_argument('--calibration-azimuth-step', type=float, default=30.0,
                             help='Azimut legnagyobb lépése fokban (alap: 30)')
    p.add_argument('--stl', type=Path, default=None, help='Opcionális STL modell a tárgyasztalon')
    p.add_argument('--stl-offset', type=float, nargs=3, default=(0., 0., 0.), metavar=('X','Y','Z'), help='STL eltolás a tárgyasztal lokális rendszerében [mm]')
    p.add_argument('--stl-clearance', type=float, default=0.0, help='Fúvókacsúcs és STL biztonsági ráhagyás [mm]')
    p.add_argument('--geometry-mode', choices=GEOMETRY_MODES, default='legacy',
                   help='GEOMETRY-INTEGRATION-01: az STL geometriai előkészítése (legacy = '
                        'változatlan; normalized = GR-01; robust = GR-02). Érvénytelen geometria '
                        'esetén a futás kimenet nélkül hibával leáll; a csúcs-STL vizsgálat '
                        'konzervatívan az eredeti STL-felületet használja.')
    p.add_argument('--knowledge-store', type=Path, default=None,
                   help='Opcionális geometriai tudástár (SQLite, schema 2): a futás geometriai '
                        'megfigyelései explicit módon ide kerülnek (a tanulási DB-t nem érinti).')
    p.add_argument('--generate', type=int, default=0, metavar='N',
                   help='N darab új X/Y/Z1/Z2/Z3 mesh-állapot számítása napló nélkül')
    p.add_argument('--project', type=Path, default=None,
                   help='FiveAxis projektgyökér vagy közvetlen core/machine forráskönyvtár')
    p.add_argument('--out', type=Path, default=None,
                   help='Kimeneti mappa (alap: headless_results; nem legacy profilnál '
                        'headless_results/<profil>)')
    p.add_argument('--profile', default=None,
                   help=f'Gépprofil (sorrend: --profile → ${PROFILE_ENV} → '
                        f'{DEFAULT_PROFILE_HELP}). A legacy csak kifejezett választással.')
    p.add_argument('--collision', choices=('pose', 'none'),
                   help='pose: gépgeometria (naplónál és --generate esetén alap); none: csak kinematika')
    p.add_argument('--virtual-z', choices=('log', 'on', 'off'), default='log',
                   help='log: a napló virtual_z_mode_changed eseménye alapján')
    p.add_argument('--z-min', type=float, default=None,
                   help='Z-aktuátor minimum szűkítése; enélkül a gépprofil értéke')
    p.add_argument('--z-max', type=float, default=None,
                   help='Z-aktuátor maximum szűkítése; enélkül a gépprofil értéke')
    p.add_argument('--max-points', type=int, default=0,
                   help='Minták legfeljebb ennyi/log (0 = mindegyik)')
    p.add_argument('--summary-only', action='store_true',
                   help='Visszajátszáskor csak JSON összesítő készül')
    p.add_argument('--progress', type=int, default=5000,
                   help='Előrehaladási üzenetek gyakorisága (0 = kikapcsolva)')
    return p


def discover_project(root):
    """Use the declared release or a direct source directory."""
    root = Path(root).expanduser().resolve()
    if (root / 'VERSION').is_file() and (root / 'versions').is_dir():
        version = VERSION_NAME_RE.fullmatch((root / 'VERSION').read_text(encoding='utf-8').strip())
        if version is None:
            raise ValueError(f'Hibás FiveAxis verziószám: {root / "VERSION"}')
        return root / 'versions' / f'v{version[1]}' / 'source'
    if (root / 'core/machine/kinematics.py').is_file():
        return root
    candidates = []
    for p in (root / 'versions').glob('v*/source/core/machine/kinematics.py'):
        version = VERSION_NAME_RE.fullmatch(p.parents[3].name)
        if version:
            numbers = tuple(int(v) for v in version[1].split('.'))
            candidates.append((numbers, p.parents[2]))
    if not candidates:
        return root
    return max(candidates, key=lambda item: item[0])[1]


def backend_version(project):
    if project.name == 'source' and project.parent.parent.name == 'versions':
        version = VERSION_NAME_RE.fullmatch(project.parent.name)
        if version:
            return version[1]
    version_file = project / 'VERSION'
    if version_file.is_file():
        version = VERSION_NAME_RE.fullmatch(version_file.read_text(encoding='utf-8').strip())
        if version:
            return version[1]
    return None


def report_path(path, outdir):
    """Use paths relative to the report directory so extracted reports stay portable."""
    return Path(os.path.relpath(Path(path).resolve(), outdir.resolve())).as_posix()


def machine_geometry(machine):
    return {
        'workspace_x_mm': list(machine.workspace_x),
        'workspace_y_mm': list(machine.workspace_y),
        'z_carriage_xy_mm': machine.bed.points.tolist(),
        'plate_size_mm': [machine.bed.platform_width, machine.bed.platform_depth],
    }


def load_backend(project):
    project = project.expanduser().resolve()
    if not (project / 'core' / 'machine' / 'kinematics.py').is_file():
        raise RuntimeError(
            f'A projekt nem található: {project}. Add meg a --project útvonalat; '
            'a szkriptet a FiveAxis főkönyvtárából is futtathatod.')
    # Python-importot explicit a projektgyökérből végezzük. Nincs Qt-import.
    sys.path.insert(0, str(project))
    from core.machine import kinematics
    if Path(kinematics.__file__).resolve().parent != project / 'core' / 'machine':
        raise RuntimeError(f'A betöltött gépmodell forrása eltér a kért projekttől: {project}')
    # CollisionWorld nem kötelező a --collision none futtatáshoz.
    try:
        from core.machine.collision import CollisionWorld
    except ImportError:
        CollisionWorld = None
    return kinematics.MachineSimulator, CollisionWorld


def requested_profile(name=None):
    """Fallback for releases *without* a profile system, where the built-in
    legacy machine is the only supported explicit selection."""
    return name if name is not None else os.environ.get(PROFILE_ENV, DEFAULT_PROFILE_HELP)


class ProfileBackend:
    """Machine and collision world of one validated machine profile.

    Every headless run builds its machine here, so kinematics, motion limits,
    the joint-to-plate offset and the collision geometry match the GUI. The
    profile is selected and validated by the shared service in
    ``core.machine.machine_profiles`` (``resolve_profile_name`` and
    ``load_active_profile``), exactly as in the GUI.

    Sources (TASK-02.4.2): a profile name, a loaded ``MachineProfile``
    (``profile=``) or a loaded machine object (``machine=``, ``world=``).
    Machines handed out are copies, so caller state stays untouched.
    """

    def __init__(self, project=None, name=None, *, profile=None, machine=None, world=None):
        import copy
        self._copy = copy.deepcopy
        self.machine_object = None
        if profile is not None or machine is not None:
            if project is not None:
                load_backend(project)
            self._init_from_objects(name, profile, machine, world)
            return
        MachineSimulator, CollisionWorld = load_backend(project)
        self.CollisionWorld = CollisionWorld
        if (Path(project) / 'core' / 'machine' / 'machine_profiles.py').is_file():
            from core.machine import machine_profiles as mp
        else:
            mp = None
        self.mp = mp
        if mp is None:
            # Older releases have no profile system: only the built-in machine.
            self.name = requested_profile(name)
            if self.name != LEGACY_PROFILE:
                raise RuntimeError(f'A(z) {project} verzióhoz explicit legacy profil kell.')
            self.profile = None
            self._new_machine = MachineSimulator
            self.world = CollisionWorld() if CollisionWorld is not None else None
            return
        self.name = mp.resolve_profile_name(name)
        # ProfileError on a broken profile: never a silent fallback.
        self.profile = mp.load_active_profile(self.name)
        self._new_machine = self.profile.fresh_machine
        self.world = self.profile.world

    def _init_from_objects(self, name, profile, machine, world):
        import importlib
        if profile is not None:
            self.mp = importlib.import_module(type(profile).__module__)
            self.profile = self.mp.validate_profile(profile)
            self.name = profile.name
            if name is not None and name != profile.name:
                raise ValueError(f'A megadott profilnév ({name}) nem egyezik a '
                                 f'profilobjektuméval ({profile.name}).')
            self.world = profile.world if world is None else world
            base = profile.machine if machine is None else machine
        elif name is not None:
            # A named profile + a loaded machine: identity from the shared
            # service; ``matches_profile`` in the report says if they agree.
            from core.machine import machine_profiles as mp
            self.mp = mp
            self.profile = mp.load_active_profile(name)
            self.name = self.profile.name
            self.world = self.profile.world if world is None else world
            base = machine
        else:
            self.mp, self.profile = None, None
            self.name = 'betöltött gépobjektum'
            self.world = world
            base = machine
        self.machine_object = base
        self._new_machine = lambda: self._copy(base)

    def new_machine(self, z_min=None, z_max=None):
        """A fresh profile machine; ``--z-min/--z-max`` may only narrow it."""
        machine = self._new_machine()
        bed = machine.bed
        low, high = (float(v) for v in bed.actuator_limits)
        if z_min is not None:
            if z_min < low:
                raise ValueError(f'--z-min {z_min:g} a(z) {self.name} profil {low:g} mm-es '
                                 'minimuma alatt van; a profil határa nem bővíthető.')
            bed.actuator_min = float(z_min)
        if z_max is not None:
            if z_max > high:
                raise ValueError(f'--z-max {z_max:g} a(z) {self.name} profil {high:g} mm-es '
                                 'maximuma fölött van; a profil határa nem bővíthető.')
            bed.actuator_max = float(z_max)
        if bed.actuator_min >= bed.actuator_max:
            raise ValueError('Z minimum nagyobb/egyenlő a maximumnál')
        return machine

    def metadata(self, machine):
        """Profile identity, fingerprints and limits written into every summary."""
        if self.profile is not None:
            if self.world is not self.profile.world and hasattr(self.mp, 'DEFAULT_PROFILE'):
                return self.mp.profile_report(self.profile, machine, world=self.world)
            return self.mp.profile_report(self.profile, machine)
        bed = machine.bed
        info = {
            'machine_profile': self.name,
            'profile_config_id': None,
            'profile_source': ('betöltött gépobjektum' if self.machine_object is not None
                               else 'beépített (MachineSimulator)'),
            'actuator_limits_mm': [float(v) for v in bed.actuator_limits],
            'actuator_reference': 'gömbcsukló-középpont (Z1–Z3)',
            'plate_top_above_joints_mm': float(getattr(bed, 'plate_top_above_joints_mm', 0.0)),
            'max_tilt_deg': float(bed.max_tilt),
            'max_tilt_enforced': bool(getattr(bed, 'enforce_max_tilt', False)),
        }
        try:
            from core.machine import path_point_evaluator as ppe
            info['machine_fingerprint'] = ppe.machine_config_fingerprint(machine)
            info['world_fingerprint'] = ppe.world_fingerprint(self.world)
        except Exception:  # pragma: no cover - older releases
            pass
        return info


def default_out(args, base):
    """Legacy keeps its historic folder; other profiles never overwrite it."""
    if args.out is not None:
        return args.out
    return base if args.profile == LEGACY_PROFILE else base / args.profile


class STLHeightIndex:
    """STL triangle XY grid: exact intersections of vertical local rays with
    triangles (not AABB-only). No rtree dependency. Used as a conservative
    tip-vs-model proxy; not a complete nozzle-body or swept-path checker.
    """
    def __init__(self, path, offset=(0, 0, 0)):
        import numpy as np
        import trimesh
        path = Path(path).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() != '.stl':
            raise FileNotFoundError(f'Nem található STL: {path}')
        mesh = trimesh.load(str(path), file_type='stl', force='mesh', process=False)
        if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces):
            raise ValueError('Az STL nem tartalmaz érvényes háromszöghálót')
        vertices = np.asarray(mesh.vertices, dtype=np.float64)
        if not np.isfinite(vertices).all():
            raise ValueError('Az STL nem véges koordinátákat tartalmaz')
        # Match core.mesh_io.normalize_mesh_to_bed: only Z is normalized.
        vertices = vertices.copy()
        vertices[:, 2] -= float(vertices[:, 2].min())
        vertices += np.asarray(offset, dtype=np.float64)
        self.triangles = vertices[np.asarray(mesh.faces, dtype=np.int64)]
        self.bounds = [vertices.min(axis=0).tolist(), vertices.max(axis=0).tolist()]
        lo, hi = vertices[:, :2].min(axis=0), vertices[:, :2].max(axis=0)
        span = np.maximum(hi - lo, 1e-8)
        self.origin, self.span = lo, span
        self.nx = self.ny = 64
        self.cells = {}
        for i, t in enumerate(self.triangles):
            a = np.clip(np.floor((t[:, :2].min(axis=0)-lo) / span * 64).astype(int), 0, 63)
            b = np.clip(np.floor((t[:, :2].max(axis=0)-lo) / span * 64).astype(int), 0, 63)
            for ix in range(int(a[0]), int(b[0])+1):
                for iy in range(int(a[1]), int(b[1])+1):
                    self.cells.setdefault((ix, iy), []).append(i)
        self.path = str(path)
        self.faces = len(mesh.faces)

    def vertical_heights(self, x, y):
        import numpy as np
        u = (np.asarray((x, y))-self.origin) / self.span
        if (u < 0).any() or (u > 1).any():
            return None
        key = tuple(np.clip(np.floor(u * 64).astype(int), 0, 63))
        ids = self.cells.get(key)
        if not ids:
            return None
        t = self.triangles[ids]
        x0, y0 = t[:, 0, 0], t[:, 0, 1]
        x1, y1 = t[:, 1, 0], t[:, 1, 1]
        x2, y2 = t[:, 2, 0], t[:, 2, 1]
        den = (y1-y2)*(x0-x2)+(x2-x1)*(y0-y2)
        good = np.abs(den) > 1e-12
        den = np.where(good, den, 1.)
        a = ((y1-y2)*(x-x2)+(x2-x1)*(y-y2))/den
        b = ((y2-y0)*(x-x2)+(x0-x2)*(y-y2))/den
        c = 1.-a-b
        mask = good & (a >= -1e-8) & (b >= -1e-8) & (c >= -1e-8)
        if not mask.any():
            return None
        z = a[mask]*t[mask, 0, 2]+b[mask]*t[mask, 1, 2]+c[mask]*t[mask, 2, 2]
        return float(z.min()), float(z.max())

    def check_tip(self, machine, clearance):
        import numpy as np
        local = np.asarray(machine.bed.world_to_local(machine.nozzle_position()), dtype=float)
        heights = self.vertical_heights(float(local[0]), float(local[1]))
        row = dict(stl_checked=True, stl_tip_collision=False,
                   stl_tip_local_z_mm=float(local[2]),
                   stl_surface_min_z_mm='', stl_surface_max_z_mm='', stl_error='')
        if heights is None:
            return row
        zmin, zmax = heights
        # Vertical-tip overlap with surface envelope; this is deliberately
        # conservative for concave / hollow meshes, not exact solid occupancy.
        collision = zmin-clearance <= local[2] <= zmax+clearance
        row.update(stl_tip_collision=bool(collision),
                   stl_surface_min_z_mm=zmin, stl_surface_max_z_mm=zmax)
        return row


def prepare_stl_geometry(args, outdir):
    """GEOMETRY-INTEGRATION-01: validate and prepare the STL in ``--geometry-mode`` through the
    shared API of the selected project (fail closed: invalid geometry raises before any
    output). The tip check keeps the ORIGINAL STL surface: a repair only removes or collapses
    faces within its audited bound, so the original is the conservative obstacle. Returns the
    short summary stored in the run summaries."""
    from core.slicing import geometry_integration as gi
    path = Path(args.stl).expanduser().resolve()
    prep = gi.prepare_file(path, args.geometry_mode)
    identity = prep.identity()
    record = {'contract': 'HEADLESS_GEOMETRY_PREPARATION_V1', 'geometry_mode': args.geometry_mode,
              'stl': path.name, 'identity': identity, 'decision': prep.decision,
              'obstacle_mesh': 'ORIGINAL_STL',
              'obstacle_note': 'A csúcs-STL vizsgálat az eredeti STL-felületet használja '
                               '(konzervatív: a javítás csak lapot távolít el vagy von össze, '
                               'auditált korláton belül).',
              'physical_status': 'NOT_QUALIFIED', 'preparation': prep.record}
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / 'geometry_preparation.json').write_text(
        json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    summary = {'geometry_mode': args.geometry_mode, 'decision': prep.decision,
               'record': 'geometry_preparation.json', 'obstacle_mesh': 'ORIGINAL_STL',
               'max_mesh_deviation_mm': prep.record.get('max_mesh_deviation_mm'),
               **identity}
    if args.knowledge_store is not None:
        from core.slicing import geometry_knowledge as gk
        import hashlib
        with gk.GeometryKnowledgeStore(args.knowledge_store) as store:
            summary['knowledge'] = gi.collect(
                store, prep, task='fiveaxis_headless', source_ref=str(outdir.resolve()),
                tool='fiveaxis_headless.py --geometry-mode', model=path.name,
                status=prep.decision, code={
                    'fiveaxis_headless_sha256': hashlib.sha256(
                        Path(__file__).read_bytes()).hexdigest(),
                    'geometry_integration_sha256': gi.module_sha256()})
            summary['knowledge']['store'] = str(Path(args.knowledge_store).resolve())
    return summary


def add_stl_check(row, machine, stl_index, clearance):
    if stl_index is None or not row.get('kinematic_ok'):
        return row
    try:
        stl_row = stl_index.check_tip(machine, clearance)
        row.update(stl_row)
        if stl_row['stl_tip_collision']:
            if row.get('status') in {'VALID', 'KINEMATIC_OK'} or str(
                    row.get('status')).endswith(NOZZLE_Z_SHIFTED_SUFFIX):
                row['status'] = 'STL_TIP_INTERFERENCE_APPROX'
            row['collision'] = True
            row['collision_kinds'] = (str(row.get('collision_kinds') or '') + '; STL_TIP').strip('; ')
        elif row.get('status') == 'KINEMATIC_OK':
            row['status'] = 'STL_TIP_CLEAR_APPROX'
    except Exception as exc:
        row.update(stl_checked=False, stl_error=f'{type(exc).__name__}: {exc}')
        if row.get('status') in {'VALID', 'KINEMATIC_OK'} or str(
                row.get('status')).endswith(NOZZLE_Z_SHIFTED_SUFFIX):
            row['status'] = 'UNKNOWN'
    return row


def parse_sample(obj):
    pos = obj['local_position']
    if not isinstance(pos, (list, tuple)) or len(pos) != 3:
        raise ValueError('local_position: három koordináta kell')
    x, y, z = (float(v) for v in pos)
    tilt = float(obj['requested_tilt'])
    az = float(obj['requested_azimuth'])
    if not all(math.isfinite(v) for v in (x, y, z, tilt, az)):
        raise ValueError('Nem véges koordináta/szög')
    return (x, y, z, tilt, az)


def normal_from_angles(tilt, az, np):
    tilt, az = math.radians(tilt), math.radians(az)
    return np.array([math.sin(tilt) * math.cos(az),
                     math.sin(tilt) * math.sin(az), math.cos(tilt)], dtype=float)


def safe_number(v):
    if v is None:
        return ''
    try:
        n = float(v)
        return n if math.isfinite(n) else ''
    except (OverflowError, TypeError, ValueError):
        return ''


def calculate(machine, world, xyz_angles, virtual_z, collision_mode, np):
    x, y, z, tilt, az = xyz_angles
    result = dict(status='UNKNOWN', kinematic_ok=False, collision_checked=False,
                  pose_collision='', collision='', collision_kinds='', minimum_distance_mm='',
                  error='', head_x_mm='', head_y_mm='', head_z_mm='',
                  z1_mm='', z2_mm='', z3_mm='', actual_tilt_deg='',
                  actual_azimuth_deg='', position_error_mm='',
                  orientation_error_deg='')
    local = np.array((x, y, z), dtype=float)
    requested_normal = normal_from_angles(tilt, az, np)
    try:
        machine.apply_local_target(local, requested_normal,
                                   nozzle_z=0.0, auto_nozzle_z=virtual_z)
        head = machine.nozzle_position()
        build_transform = getattr(machine, 'build_plate_transform', None)
        if build_transform is None:
            real_local = machine.bed.world_to_local(head)
            real_normal = machine.bed.normal()
            actual_tilt, actual_az = machine.bed.orientation()
        else:
            transform = build_transform()
            real_local = transform.world_to_local(head)
            real_normal = transform.z_axis
            actual_tilt, actual_az = transform.tilt_deg, transform.rotation_deg
        position_error = float(np.linalg.norm(real_local - local))
        orientation_error = math.degrees(math.atan2(
            np.linalg.norm(np.cross(real_normal, requested_normal)),
            np.dot(real_normal, requested_normal)))
        target_reached = max(position_error, orientation_error) <= TARGET_TOLERANCE
        motors = np.asarray(machine.bed.motors, dtype=float)
        result.update(
            kinematic_ok=target_reached,
            status='KINEMATIC_OK' if target_reached else 'TARGET_MISMATCH',
            error='' if target_reached else 'A pozíció vagy orientáció eltér a kért értéktől.',
            head_x_mm=float(head[0]), head_y_mm=float(head[1]),
            head_z_mm=float(head[2]),
            z1_mm=float(motors[0]), z2_mm=float(motors[1]), z3_mm=float(motors[2]),
            actual_tilt_deg=float(actual_tilt), actual_azimuth_deg=float(actual_az),
            position_error_mm=position_error,
            orientation_error_deg=orientation_error)
    except (ValueError, FloatingPointError) as exc:
        message = str(exc)
        kind = 'OUT_OF_LIMITS' if ('kívül' in message or 'határ' in message
                                   or 'range' in message.lower()) else 'UNREACHABLE'
        result.update(status=kind, error=message[:1500])
        return result
    except Exception as exc:
        result.update(status='ERROR', error=f'{type(exc).__name__}: {exc}'[:1500])
        return result
    if collision_mode == 'pose' and result['kinematic_ok']:
        try:
            # Diagnosztika a meglévő gépgeometriával. Feltöltött STL és lerakott
            # anyag hiányában ez NEM teljes pálya-ütközésvizsgálat.
            report = world.check_pose(machine, check_future=False)
            kinds = sorted({contact.kind for contact in report.contacts
                            if not getattr(contact, 'allowed', False)})
            result.update(
                collision_checked=True, pose_collision=bool(report.collided),
                collision=bool(report.collided),
                collision_kinds='; '.join(kinds),
                minimum_distance_mm=safe_number(report.minimum_distance_mm),
                status='COLLISION' if report.collided else 'VALID')
        except Exception as exc:
            result.update(status='UNKNOWN', error=f'CollisionCheck: {type(exc).__name__}: {exc}'[:1500])
    # TASK-02.4.2: a nozzle Z moved by --virtual-z is never a silent success.
    shift = result.get('head_z_mm')
    if result['kinematic_ok'] and isinstance(shift, float) and abs(shift) > 1e-12:
        note = f'Fúvóka-Z eltolva a Z-határ miatt: {shift:+.6f} mm (--virtual-z)'
        result['error'] = f"{result['error']}; {note}" if result['error'] else note
        if result['status'] in SHIFTABLE_STATUSES:
            result['status'] += NOZZLE_Z_SHIFTED_SUFFIX
    return result


def summarize_one(log, args, backend, np, outdir, stl_index=None):
    count = Counter()
    start = time.perf_counter()
    machine = backend.new_machine(args.z_min, args.z_max)
    world = backend.world if args.collision == 'pose' else None
    # Nem módosítjuk a gyártási projektkonfigurációt, csak a memóriabeli példányt.
    cfg = dict(z_min_mm=float(machine.bed.actuator_min),
               z_max_mm=float(machine.bed.actuator_max),
               max_tilt_deg=float(machine.bed.max_tilt),
               **machine_geometry(machine))
    profile_info = backend.metadata(machine)
    logical_virtual_z = False
    # Külön fájlonként ugyanolyan néven futtatható, determinisztikus output.
    safe_stem = ''.join(c if (c.isalnum() or c in '-_') else '_'
                        for c in log.stem)
    output_csv = outdir / f'{safe_stem}_headless.csv'
    output_json = outdir / f'{safe_stem}_summary.json'
    seen = set()
    with (
        log.open('r', encoding='utf-8', errors='replace') as inp,
        (nullcontext() if args.summary_only else output_csv.open('w', encoding='utf-8', newline='')) as output,
    ):
        writer = csv.DictWriter(output, fieldnames=FIELDS) if output is not None else None
        if writer is not None:
            writer.writeheader()
        for source_line, line in enumerate(inp, 1):
            try:
                o = json.loads(line)
            except ValueError:
                count['invalid_json_lines'] += 1
                continue
            if not isinstance(o, dict) or not isinstance(o.get('event'), str):
                count['invalid_event_lines'] += 1
                continue
            event = o.get('event')
            if event == 'virtual_z_mode_changed':
                if isinstance(o.get('enabled'), bool):
                    logical_virtual_z = o['enabled']
                    count['virtual_z_changes'] += 1
                else:
                    count['invalid_event_lines'] += 1
                continue
            if event != 'calibration_sample':
                count['other_events'] += 1
                continue
            if args.max_points > 0 and count['processed'] >= args.max_points:
                count['truncated'] += 1
                break
            count['processed'] += 1
            auto_z = logical_virtual_z if args.virtual_z == 'log' else args.virtual_z == 'on'
            logged_error = o.get('error') or ''
            logged_collision = o.get('collision')
            logged_checked = o.get('collision_checked', isinstance(logged_collision, bool)) is True
            row = {}
            if writer is not None:
                row.update(source_log=log.name, source_line=source_line,
                           index=o.get('index', ''), layer=o.get('layer', ''),
                           virtual_z_enabled=auto_z,
                           logged_error=logged_error,
                           logged_collision_checked=logged_checked,
                           logged_collision=logged_collision if isinstance(logged_collision, bool) else '',
                           logged_position_error_mm=safe_number(o.get('position_error_mm')),
                           logged_orientation_error_deg=safe_number(o.get('orientation_error_deg')),
                           logged_minimum_distance_mm=safe_number(o.get('minimum_distance_mm')))
            try:
                parsed = parse_sample(o)
                if writer is not None:
                    x, y, z, tilt, az = parsed
                    row.update(local_x_mm=x, local_y_mm=y, local_z_mm=z,
                               requested_tilt_deg=tilt, requested_azimuth_deg=az)
                seen.add(parsed)
                row.update(calculate(machine, world, parsed, auto_z, args.collision, np))
                add_stl_check(row, machine, stl_index, args.stl_clearance)
            except (KeyError, OverflowError, TypeError, ValueError) as exc:
                count['malformed_samples'] += 1
                row.update(status='ERROR', error=f'Bemenet: {exc}')
            status = row.get('status', 'ERROR')
            count[f'status_{status}'] += 1
            if row.get('kinematic_ok'):
                count['kinematic_ok'] += 1
            if row.get('collision_checked'):
                count['pose_checked_points'] += 1
                if row['pose_collision']:
                    count['pose_collisions'] += 1
                if logged_checked and isinstance(logged_collision, bool) and not logged_error:
                    count['comparable_pose_points'] += 1
                    if row['pose_collision'] != logged_collision:
                        count['pose_disagreements'] += 1
            if row.get('collision') is True:
                count['collisions_found'] += 1
            if row.get('stl_checked'):
                count['stl_checked_points'] += 1
            if row.get('stl_tip_collision'):
                count['stl_tip_interference_points'] += 1
            if o.get('collision') is True:
                count['logged_collisions'] += 1
            if logged_error:
                count['logged_errors'] += 1
            if writer is not None:
                writer.writerow({field: row.get(field, '') for field in FIELDS})
            if args.progress > 0 and count['processed'] % args.progress == 0:
                elapsed = max(time.perf_counter() - start, 1e-9)
                print(f'[{log.name}] {count["processed"]:,} pont / '
                      f'{elapsed:.1f} s / {count["processed"] / elapsed:.1f} pont/s',
                      file=sys.stderr, flush=True)
    elapsed = time.perf_counter() - start
    summary = {
        'backend_version': args.backend_version,
        'paths_relative_to': 'summary_directory',
        'input_log': report_path(log, outdir),
        'output_csv': output_csv.name if writer is not None else None,
        'output_summary': output_json.name,
        'processed_points': count['processed'],
        'sample_limit': args.max_points or None,
        'sample_limit_reached': bool(count['truncated']),
        'unique_coordinate_angle_tuples': len(seen),
        'kinematic_ok': count['kinematic_ok'],
        'pose_checked_points': count['pose_checked_points'],
        'computed_pose_collisions': count['pose_collisions'],
        'comparable_pose_points': count['comparable_pose_points'],
        'pose_collision_disagreements': count['pose_disagreements'],
        'computed_collisions': count['collisions_found'],
        'logged_collisions': count['logged_collisions'],
        'logged_errors': count['logged_errors'],
        'status_counts': {name.removeprefix('status_'): value
                          for name, value in sorted(count.items()) if name.startswith('status_')},
        'invalid_json_lines': count['invalid_json_lines'],
        'invalid_event_lines': count['invalid_event_lines'],
        'malformed_samples': count['malformed_samples'],
        'virtual_z_changes': count['virtual_z_changes'],
        'mode': args.collision,
        'stl': report_path(stl_index.path, outdir) if stl_index else None,
        'stl_checked_points': count['stl_checked_points'],
        'stl_tip_interference_points': count['stl_tip_interference_points'],
        'virtual_z_control': args.virtual_z,
        'project_config': cfg,
        'machine_profile': profile_info,
        'elapsed_seconds': round(elapsed, 4),
        'samples_per_second': round(count['processed'] / max(elapsed, 1e-9), 2),
        'notes': [
            'A kalibrációs mintákat a megjelölt verzió gépmodellje számolja újra.',
            'A pose ellenőrzés a gépgeometria közelítő, statikus vizsgálata. Az opcionális STL-csúcspróba külön eredményt ad.',
            'A közösen kiértékelt mintáknál mindkét pózvizsgálat eredménye ismert, és a naplózott célpont hibamentes.',
            'A napló sikertelen célpontnál az előző érvényes póz ütközését is rögzítheti.',
            'Az eltérő projektverziók/geometriák eredményei eltérhetnek a naplózott értékektől.',
            'A CSV-export a kinematikai hibás pontokat is tartalmazza. A póz- és STL-vizsgálat a sikeres célpontoknál fut.',
        ],
        'completed_utc': datetime.now(timezone.utc).isoformat(),
    }
    output_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding='utf-8')
    return summary


def halton(index, base):
    """Deterministic low-discrepancy coordinate within [0, 1)."""
    result = 0.0
    factor = 1.0 / base
    while index:
        index, digit = divmod(index, base)
        result += digit * factor
        factor /= base
    return result


def simulate_generated(args, backend, np, outdir, stl_index=None):
    """Sample actual five-axis states (X,Y,Z1,Z2,Z3) without any logs.

    The 5-D low-discrepancy coordinates are x, y, average actuator height,
    tilt and azimuth. These map to physically coupled Z1/Z2/Z3, avoiding a
    dense 5D Cartesian grid while exploring many distinct bed orientations.
    Invalid motor limit states remain in the CSV for diagnostics.
    """
    count = Counter()
    start = time.perf_counter()
    machine = backend.new_machine(args.z_min, args.z_max)
    world = backend.world if args.collision == 'pose' else None
    bed = machine.bed
    zlo, zhi = (float(v) for v in bed.actuator_limits)   # effective profile limits
    xlo, xhi = (float(x) for x in machine.workspace_x)
    ylo, yhi = (float(y) for y in machine.workspace_y)
    if not all(map(math.isfinite, [zlo, zhi, xlo, xhi, ylo, yhi, bed.max_tilt])):
        raise ValueError('Nem véges géphatár; add meg a véges beállításokat.')
    if zlo >= zhi or xlo >= xhi or ylo >= yhi or bed.max_tilt < 0:
        raise ValueError('Hibás Z-, XY- vagy dőlési munkatérhatár.')
    max_sampled_tilt = min(float(bed.max_tilt), GENERATE_TILT_SAMPLING_CAP_DEG)
    out_csv = outdir / 'fiveaxis_mesh_generated.csv'
    out_json = outdir / 'fiveaxis_mesh_generated_summary.json'
    fields = ['index', 'x_mm', 'y_mm', 'z1_mm', 'z2_mm', 'z3_mm',
              'bed_z_at_xy_mm', 'tilt_deg', 'azimuth_deg', 'status',
              'kinematic_ok', 'collision_checked', 'pose_collision', 'collision',
              'collision_kinds', 'minimum_distance_mm', 'error',
              'stl_checked', 'stl_tip_collision', 'stl_tip_local_z_mm',
              'stl_surface_min_z_mm', 'stl_surface_max_z_mm', 'stl_error']
    unique_orientations = set()
    with out_csv.open('w', encoding='utf-8', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for i in range(args.generate):
            # Independent orientation and height coordinates, rather than
            # repeating just 25 fixed Z1/Z2/Z3 combinations.
            x = xlo + (xhi - xlo) * halton(i + 1, 2)
            y = ylo + (yhi - ylo) * halton(i + 1, 3)
            h = zlo + (zhi - zlo) * halton(i + 1, 5)
            requested_tilt = max_sampled_tilt * halton(i + 1, 7)
            requested_az = 360.0 * halton(i + 1, 11)
            offsets = bed._tilt_offsets(requested_tilt, requested_az)
            motors = np.asarray(offsets, dtype=float) + h
            row = dict(index=i, x_mm=x, y_mm=y,
                       z1_mm=float(motors[0]), z2_mm=float(motors[1]),
                       z3_mm=float(motors[2]), bed_z_at_xy_mm='',
                       tilt_deg=requested_tilt, azimuth_deg=requested_az,
                       status='UNKNOWN', kinematic_ok=False,
                       collision_checked=False, pose_collision='', collision='',
                       collision_kinds='', minimum_distance_mm='', error='')
            valid_motors, reasons = bed.validate_actuators(motors)
            if not valid_motors:
                row.update(status='OUT_OF_LIMITS', error='; '.join(reasons))
            else:
                try:
                    bed.set_actuators(motors)
                    machine.set_head_xy(x, y)
                    machine.head.z = 0.0
                    state_ok, reasons = machine.validate_state()
                    actual_tilt, actual_az = bed.orientation()
                    if actual_tilt > float(bed.max_tilt) + 1e-7:
                        state_ok = False
                        reasons = tuple(reasons) + ('Asztaldőlés meghaladja a maximumot',)
                    if not state_ok:
                        row.update(status='OUT_OF_LIMITS', error='; '.join(reasons))
                    else:
                        unique_orientations.add((round(actual_tilt, 7), round(actual_az, 7)))
                        row.update(status='KINEMATIC_OK', kinematic_ok=True,
                                   tilt_deg=float(actual_tilt),
                                   azimuth_deg=float(actual_az),
                                   bed_z_at_xy_mm=float(bed.z_at(x, y)))
                        if world is not None:
                            try:
                                report = world.check_pose(machine, check_future=False)
                                contacts = sorted({c.kind for c in report.contacts
                                                   if not getattr(c, 'allowed', False)})
                                row.update(collision_checked=True,
                                           pose_collision=bool(report.collided),
                                           collision=bool(report.collided),
                                           collision_kinds='; '.join(contacts),
                                           minimum_distance_mm=safe_number(report.minimum_distance_mm),
                                           status='COLLISION' if report.collided else 'VALID')
                            except Exception as exc:
                                row.update(status='UNKNOWN',
                                           error=f'CollisionCheck: {type(exc).__name__}: {exc}'[:1000])
                except Exception as exc:
                    row.update(status='ERROR', error=f'{type(exc).__name__}: {exc}'[:1000])
            add_stl_check(row, machine, stl_index, args.stl_clearance)
            writer.writerow(row)
            count['processed'] += 1
            count['status_' + row['status']] += 1
            if row['kinematic_ok']:
                count['kinematic_ok'] += 1
            if row['collision_checked']:
                count['pose_checked_points'] += 1
                if row['pose_collision']:
                    count['pose_collisions'] += 1
            if row['collision'] is True:
                count['collisions_found'] += 1
            if row.get('stl_checked'):
                count['stl_checked_points'] += 1
            if row.get('stl_tip_collision'):
                count['stl_tip_interference_points'] += 1
            if args.progress and (i + 1) % args.progress == 0:
                elapsed = max(time.perf_counter() - start, 1e-9)
                print(f'[MESH] {i+1:,}/{args.generate:,} állapot / '
                      f'{elapsed:.1f} s / {(i+1)/elapsed:.1f} pont/s',
                      file=sys.stderr, flush=True)
    elapsed = time.perf_counter() - start
    summary = {
        'backend_version': args.backend_version,
        'paths_relative_to': 'summary_directory',
        'mode': 'generate_5d_machine_states',
        'sampling_method': 'deterministic_halton_x_y_zavg_tilt_azimuth',
        'sampled_points': count['processed'],
        'requested_points': args.generate,
        'distinct_valid_bed_orientations': len(unique_orientations),
        'z_limits_mm': [zlo, zhi],
        **machine_geometry(machine),
        'max_bed_tilt_deg': float(bed.max_tilt),
        'sampled_tilt_range_deg': [0.0, max_sampled_tilt],
        'machine_profile': backend.metadata(machine),
        'collision_mode': args.collision,
        'stl': report_path(stl_index.path, outdir) if stl_index else None,
        'stl_faces': stl_index.faces if stl_index else 0,
        'stl_bounds_local_mm': stl_index.bounds if stl_index else None,
        'stl_offset_mm': list(args.stl_offset),
        'stl_clearance_mm': args.stl_clearance,
        **({'geometry_preparation': args.geometry_summary}
           if getattr(args, 'geometry_summary', None) else {}),
        'stl_checked_points': count['stl_checked_points'],
        'stl_tip_interference_points': count['stl_tip_interference_points'],
        'status_counts': {key.removeprefix('status_'): value
                          for key, value in sorted(count.items())
                          if key.startswith('status_')},
        'kinematic_ok': count['kinematic_ok'],
        'pose_checked_points': count['pose_checked_points'],
        'computed_pose_collisions': count['pose_collisions'],
        'computed_collisions': count['collisions_found'],
        'elapsed_seconds': round(elapsed, 4),
        'samples_per_second': round(count['processed'] / max(elapsed, 1e-9), 2),
        'csv': out_csv.name,
        'notes': [
            'A vizsgálat nem olvas logot; saját 5D gépállapotokat generál.',
            'A Halton mintavételezés nem teljes/kimerítő 5D térháló, hanem ritka mintavétel.',
            'A --collision none esetén a KINEMATIC_OK nem jelent ütközésmentességet.',
            'A --collision pose közelítő, nem valós STL- és síngeometriai ütközésvizsgálat.',
            'Az STL ellenőrzés csak a fúvókacsúcs vetületét és a háromszög-felületek függőleges metszeteit vizsgálja; nem teljes, hitelesített testütközés.',
            'Különálló statikus állapotok; nem ellenőrzi az állapotok közötti mozgást.',
            'A projekt verziójából betöltött alaphatárok a --z-min/--z-max paraméterrel felülírhatók a memóriában.',
        ],
        'completed_utc': datetime.now(timezone.utc).isoformat(),
    }
    out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding='utf-8')
    return summary


def simulate_calibration(args, backend):
    from core.machine.calibration import calibration_mesh, generate_calibration_path
    from core.machine.calibration_sweep import run_calibration_sweep

    start = time.perf_counter()
    machine = backend.new_machine(args.z_min, args.z_max)
    settings = dict(layer_height=args.calibration_layer_height,
                    spacing_mm=args.calibration_spacing,
                    min_tilt_deg=args.calibration_min_tilt,
                    max_tilt_deg=args.calibration_max_tilt,
                    tilt_step_deg=args.calibration_tilt_step,
                    azimuth_step_deg=args.calibration_azimuth_step)
    mesh = calibration_mesh()
    path = generate_calibration_path(mesh, **settings)
    next_progress = args.progress

    def report_progress(processed, total):
        nonlocal next_progress
        if processed >= next_progress:
            elapsed = max(time.perf_counter() - start, 1e-9)
            print(f'[KALIBRÁCIÓ] {processed:,}/{total:,} pont / '
                  f'{elapsed:.1f} s / {processed / elapsed:.1f} pont/s',
                  file=sys.stderr, flush=True)
            next_progress = (processed // args.progress + 1) * args.progress

    result = run_calibration_sweep(path, machine, progress=report_progress if args.progress else None)
    elapsed = time.perf_counter() - start
    summary = {
        **result,
        'backend_version': args.backend_version,
        'mode': 'calibration_cube',
        'collision_mode': 'none',
        'virtual_z_control': 'off',
        'pose_checked_points': 0,
        'cube_size_mm': mesh.extents.tolist(),
        'settings': settings,
        'z_limits_mm': list(machine.bed.actuator_limits),
        **machine_geometry(machine),
        'machine_profile': backend.metadata(machine),
        'elapsed_seconds': round(elapsed, 4),
        'samples_per_second': round(result['processed_points'] / max(elapsed, 1e-9), 2),
        'completed_utc': datetime.now(timezone.utc).isoformat(),
    }
    output = args.out / 'calibration_headless_summary.json'
    output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'[KALIBRÁCIÓ] {summary["processed_points"]:,} pont; '
          f'kinematika OK: {summary["kinematic_ok"]:,}; hibás: {summary["failure_count"]:,}; '
          f'{elapsed:.2f} s; {summary["samples_per_second"]:.1f} pont/s')
    print(f' JSON: {output.resolve()}')


def main(argv=None):
    args = parser().parse_args(argv)
    if not math.isfinite(args.stl_clearance) or args.stl_clearance < 0 or not all(math.isfinite(v) for v in args.stl_offset):
        raise ValueError('Hibás STL offset vagy ráhagyás')
    if args.max_points < 0 or args.progress < 0 or args.generate < 0:
        raise ValueError('--max-points, --progress és --generate nem lehet negatív')
    if any(value is not None and not math.isfinite(value) for value in (args.z_min, args.z_max)):
        raise ValueError('A Z-aktuátor határai legyenek végesek')
    if (args.geometry_mode != 'legacy' or args.knowledge_store is not None) and args.stl is None:
        raise ValueError('A --geometry-mode és a --knowledge-store csak --stl mellett használható.')
    if sum((bool(args.logs), args.generate > 0, args.calibration)) != 1:
        raise ValueError('Válassz egy futtatást a .log fájlok, a --generate N és a --calibration közül.')
    if args.calibration:
        if args.collision == 'pose' or args.stl is not None or args.virtual_z == 'on' or args.max_points:
            raise ValueError('A --calibration teljes kinematikai futást végez fix Z-vel és STL nélkül.')
        args.collision = 'none'
        args.virtual_z = 'off'
    else:
        args.collision = args.collision or 'pose'
        if args.generate and args.summary_only:
            raise ValueError('A --summary-only a napló-visszajátszás kapcsolója.')
    logs = [p.expanduser().resolve() for p in args.logs]
    for p in logs:
        if not p.is_file():
            raise FileNotFoundError(f'Nem található a napló: {p}')
    args.project = discover_project(args.project or Path(__file__).resolve().parent)
    args.backend_version = backend_version(args.project)
    backend = ProfileBackend(args.project, args.profile)   # shared selection + validation
    args.profile = backend.name
    if args.collision == 'pose' and backend.world is None:
        raise RuntimeError('A kiválasztott projektben nincs CollisionWorld; használj --collision none kapcsolót')
    args.out = default_out(args, Path('headless_results'))
    args.geometry_summary = None
    if args.stl is not None and (args.geometry_mode != 'legacy'
                                 or args.knowledge_store is not None):
        args.geometry_summary = prepare_stl_geometry(args, args.out)
    import numpy as np
    stl_index = STLHeightIndex(args.stl, args.stl_offset) if args.stl is not None else None
    args.out.mkdir(parents=True, exist_ok=True)
    print('FiveAxis HEADLESS: nincs GUI, 3D render vagy hardware-vezérlés.', flush=True)
    if stl_index:
        print(f'STL betöltve: {stl_index.path} | {stl_index.faces} háromszög | offset={args.stl_offset}', flush=True)
    if args.geometry_summary:
        g = args.geometry_summary
        print(f'Geometria: {g["geometry_mode"]} | döntés: {g["decision"]} | '
              f'eltérés ≤ {g["max_mesh_deviation_mm"]} mm | rekord: {g["record"]}', flush=True)
    print(f'Projekt: {args.project.resolve()} | verzió={args.backend_version or "ismeretlen"} | '
          f'profil={backend.name} | collision={args.collision} | virtual_z={args.virtual_z}',
          flush=True)
    if args.calibration:
        simulate_calibration(args, backend)
        return 0
    if args.generate > 0:
        s = simulate_generated(args, backend, np, args.out, stl_index)
        print(f'[GENERÁLT MESH] {s["sampled_points"]:,} pont; '
              f'kinematika OK: {s["kinematic_ok"]:,}; ütközés: {s["computed_collisions"]:,}; '
              f'{s["elapsed_seconds"]:.2f} s; '
              f'{s["samples_per_second"]:.1f} pont/s')
        print(f' CSV: {(args.out / s["csv"]).resolve()}\n'
              f' JSON: {(args.out / "fiveaxis_mesh_generated_summary.json").resolve()}')
        return 0
    results = []
    for log in logs:
        s = summarize_one(log, args, backend, np, args.out, stl_index)
        results.append(s)
        print(f'[{log.name}] {s["processed_points"]:,} pont; kinematika OK: '
              f'{s["kinematic_ok"]:,}; ütközés: {s["computed_collisions"]:,}; '
              f'{s["elapsed_seconds"]:.2f} s; '
              f'{s["samples_per_second"]:.1f} pont/s', flush=True)
        if s['output_csv'] is not None:
            print(f' CSV: {(args.out / s["output_csv"]).resolve()}', flush=True)
        print(f' JSON: {(args.out / s["output_summary"]).resolve()}', flush=True)
    overall = {
        'backend_version': args.backend_version,
        'paths_relative_to': 'summary_directory',
        'mode': args.collision,
        'machine_profile': args.profile,
        # EXFIX-01: the full identity / fingerprints / limits, as in every run summary.
        'machine_profile_identity': backend.metadata(backend.new_machine(args.z_min, args.z_max)),
        'total_points': sum(s['processed_points'] for s in results),
        'total_seconds': round(sum(s['elapsed_seconds'] for s in results), 4),
        'pose_checked_points': sum(s['pose_checked_points'] for s in results),
        'computed_pose_collisions': sum(s['computed_pose_collisions'] for s in results),
        'comparable_pose_points': sum(s['comparable_pose_points'] for s in results),
        'pose_collision_disagreements': sum(s['pose_collision_disagreements'] for s in results),
        **({'geometry_preparation': args.geometry_summary} if args.geometry_summary else {}),
        'runs': results,
    }
    combined = args.out / 'fiveaxis_headless_overall.json'
    combined.write_text(json.dumps(overall, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'Összesítés: {combined.resolve()}')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (Exception, KeyboardInterrupt) as exc:
        print(f'HIBA: {type(exc).__name__}: {exc}', file=sys.stderr)
        sys.exit(130 if isinstance(exc, KeyboardInterrupt) else 1)
