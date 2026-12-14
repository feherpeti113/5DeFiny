"""TASK-02.1: central registry of the real machine part geometry.

Every physical part of the machine is a :class:`ComponentSpec` with

* a unique id, a geometry source (kind, path, content hash, version),
* a local coordinate frame (mesh vertices, mm) and a rigid *mount* transform
  from that frame into its motion group's frame,
* a motion group that defines how the group frame follows the machine state
  (fixed frame, CoreXY carriage, CoreXY beam, Z1/Z2/Z3 carriages, tilted
  build plate, radial telescopes),
* a credibility level, unit, safety clearance and coverage status
  ``MISSING`` / ``APPROXIMATE`` / ``MODELED``.

Nothing physical is invented. Parts whose dimensions are unknown are
registered as ``MISSING`` (no geometry); the legacy head boxes of
:class:`collision.CollisionWorld` and the nominal 400 mm plate surface are
``APPROXIMATE`` with the source they came from. Real parts are added later
with :func:`load_stl_geometry`.

The registry is also the collision provider of ``CollisionWorld``
(``CollisionWorld(component_geometry=registry)``): world AABBs are only a
broad phase, a contact needs an exact triangle intersection or a computed
triangle distance below the clearance. Degrees of freedom of the mechanism
that are not physically validated are reported as ``UNKNOWN`` – in
particular the XY drift and yaw of the bed that the radial closure produces.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field, replace
import hashlib
import json
import math
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

try:
    from .build_plate_transform import BuildPlateTransform
except ImportError:  # unittest discovery loads machine modules top-level
    from build_plate_transform import BuildPlateTransform

# Coverage status (same words as path_point_evaluator / EVOLVE-01).
MISSING, APPROXIMATE, MODELED = 'MISSING', 'APPROXIMATE', 'MODELED'
STATUSES = (MISSING, APPROXIMATE, MODELED)
_STATUS_RANK = {MISSING: 0, APPROXIMATE: 1, MODELED: 2}

# Credibility of the geometry itself.
CRED_NONE = 'NONE'                  # nothing known
CRED_ESTIMATED = 'ESTIMATED'        # placeholder / legacy box of unknown origin
CRED_NOMINAL = 'NOMINAL'            # nominal value from the machine profile
CRED_CAD = 'CAD'                    # CAD/STL of the part, not measured on the machine
CRED_MEASURED = 'MEASURED'          # measured on the physical machine
CREDIBILITY = (CRED_NONE, CRED_ESTIMATED, CRED_NOMINAL, CRED_CAD, CRED_MEASURED)

# Geometry source kinds.
SRC_NONE, SRC_LEGACY, SRC_PROFILE, SRC_STL = 'NONE', 'LEGACY_AABB', 'MACHINE_PROFILE', 'STL'
SRC_CONFIG = 'MACHINE_CONFIG'       # user-supplied collision configuration (JSON)
SOURCE_KINDS = (SRC_NONE, SRC_LEGACY, SRC_PROFILE, SRC_STL, SRC_CONFIG)

# Motion groups.
FIXED = 'FIXED'                     # machine frame (frame, posts, rails)
XY_CARRIAGE = 'XY_CARRIAGE'         # follows the CoreXY head X and Y
XY_BEAM = 'XY_BEAM'                 # follows one CoreXY axis (needs beam_axis)
Z_CARRIAGE = ('Z_CARRIAGE_1', 'Z_CARRIAGE_2', 'Z_CARRIAGE_3')
BED = 'BED'                         # rigid with the tilted build plate
TELESCOPE = ('TELESCOPE_1', 'TELESCOPE_2', 'TELESCOPE_3')
MOTION_GROUPS = (FIXED, XY_CARRIAGE, XY_BEAM, *Z_CARRIAGE, BED, *TELESCOPE)

# Degree-of-freedom validation words.
DOF_VALIDATED, DOF_UNKNOWN = 'VALIDATED', 'UNKNOWN'

UNIT_TO_MM = {'mm': 1.0, 'cm': 10.0, 'm': 1000.0, 'in': 25.4, 'inch': 25.4}
MAX_EXTENT_MM = 5000.0      # larger parts are a unit/data error for this machine
_RIGID_TOL = 1e-9
_TOUCH_TOL_MM = 1e-9
# Pair clearance rule (TASK-02.5): the required gap of two parts is the larger
# of their clearances, not the sum.
CLEARANCE_PAIR_RULE = 'max'

# Which EVOLVE-01 / TASK-04 coverage name each part contributes to.
EVOLVE_GROUP_OF = {
    'nozzle': 'head', 'heater_block': 'head', 'head_cover': 'head',
    'build_plate': 'build_plate',
    'corexy_beam': 'gantry',
    'machine_frame': 'machine_structure', 'frame_posts': 'machine_structure',
    'z_carriage_1': 'machine_structure', 'z_carriage_2': 'machine_structure',
    'z_carriage_3': 'machine_structure',
    'telescope_1': 'machine_structure', 'telescope_2': 'machine_structure',
    'telescope_3': 'machine_structure',
}


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class GeometrySource:
    """Where a part geometry comes from (never inferred)."""
    kind: str = SRC_NONE
    path: Optional[str] = None
    sha256: Optional[str] = None
    version: Optional[str] = None
    note: Optional[str] = None

    def __post_init__(self):
        if self.kind not in SOURCE_KINDS:
            raise ValueError(f'Ismeretlen geometriaforrás: {self.kind}')


class ComponentGeometry:
    """Validated, immutable triangle mesh of one part in its local frame (mm)."""

    def __init__(self, vertices, faces, *, watertight: Optional[bool] = None):
        vertices = np.array(vertices, dtype=float, copy=True)
        faces = np.array(faces, copy=True)
        if vertices.ndim != 2 or vertices.shape[1] != 3 or not len(vertices):
            raise ValueError('A geometriának legalább egy 3D csúcspontja kell legyen.')
        if not np.isfinite(vertices).all():
            raise ValueError('A geometria nem véges (NaN/inf) csúcspontot tartalmaz.')
        if faces.ndim != 2 or faces.shape[1] != 3 or not len(faces):
            raise ValueError('A geometriának legalább egy háromszöglapja kell legyen.')
        if not np.issubdtype(faces.dtype, np.integer):
            if not np.all(np.equal(np.mod(faces, 1), 0)):
                raise ValueError('A lapindexek egész számok legyenek.')
        faces = faces.astype(np.int64)
        if faces.min() < 0 or faces.max() >= len(vertices):
            raise ValueError('A lapindex a csúcspontlistán kívülre mutat.')
        extent = vertices.max(axis=0) - vertices.min(axis=0)
        if float(extent.max()) > MAX_EXTENT_MM:
            raise ValueError(f'A geometria kiterjedése ({extent.max():.1f} mm) '
                             f'nagyobb {MAX_EXTENT_MM:.0f} mm-nél: mértékegységhiba?')
        triangles = vertices[faces]
        areas = 0.5 * np.linalg.norm(np.cross(triangles[:, 1] - triangles[:, 0],
                                              triangles[:, 2] - triangles[:, 0]), axis=1)
        keep = areas > 1e-12
        if not keep.any():
            raise ValueError('A geometria minden háromszöge elfajult (nulla terület).')
        self.vertices = vertices
        self.faces = faces[keep]
        self.degenerate_faces_removed = int((~keep).sum())
        self.watertight = watertight
        self.vertices.setflags(write=False)
        self.faces.setflags(write=False)
        self.local_min = vertices.min(axis=0)
        self.local_max = vertices.max(axis=0)
        self.sha256 = hashlib.sha256(
            np.round(vertices, 9).tobytes() + self.faces.tobytes()).hexdigest()

    @property
    def triangle_count(self):
        return len(self.faces)

    @property
    def nbytes(self):
        return int(self.vertices.nbytes + self.faces.nbytes)


def box_geometry(size, center=(0.0, 0.0, 0.0)) -> ComponentGeometry:
    """Axis-aligned box (12 triangles) in the local frame."""
    size = np.asarray(size, dtype=float)
    center = np.asarray(center, dtype=float)
    if size.shape != (3,) or center.shape != (3,) or not np.isfinite(size).all() \
            or not np.isfinite(center).all() or np.any(size <= 0):
        raise ValueError('A doboz mérete három pozitív véges szám legyen.')
    h = size / 2.0
    v = np.array([[x, y, z] for x in (-h[0], h[0]) for y in (-h[1], h[1])
                  for z in (-h[2], h[2])]) + center
    f = [[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
         [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]]
    return ComponentGeometry(v, f, watertight=True)


def merge_geometries(parts: Sequence[ComponentGeometry]) -> ComponentGeometry:
    """One mesh from several (non-overlapping) bodies, same local frame."""
    vertices, faces, offset = [], [], 0
    for part in parts:
        vertices.append(part.vertices)
        faces.append(part.faces + offset)
        offset += len(part.vertices)
    if not vertices:
        raise ValueError('Legalább egy geometria szükséges.')
    watertight = all(part.watertight for part in parts)
    return ComponentGeometry(np.vstack(vertices), np.vstack(faces), watertight=watertight)


def profile_frame_geometry(outer_size, profile_size) -> Tuple[ComponentGeometry, List[dict]]:
    """Cuboid edge frame of 12 square profiles, origin = outer bounding box centre.

    4 vertical profiles over the full height at the corners; 4 X and 4 Y
    profiles at the top and bottom between them (no overlap, end cuts not
    modelled). Every outer face lies on the outer bounding box. Returns the
    mesh and the list of profiles (id, axis, centre, size) for reporting.
    """
    outer = np.asarray(outer_size, dtype=float)
    p = float(profile_size)
    if outer.shape != (3,) or not np.isfinite(outer).all() or np.any(outer <= 0) \
            or not (math.isfinite(p) and p > 0) or np.any(outer <= 2 * p):
        raise ValueError('A külső méret minden irányban nagyobb legyen két profilszélességnél.')
    h, c = outer / 2.0, p / 2.0
    profiles = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            profiles.append(('Z', (sx * (h[0] - c), sy * (h[1] - c), 0.0), (p, p, outer[2])))
    for sz in (-1, 1):
        for sy in (-1, 1):
            profiles.append(('X', (0.0, sy * (h[1] - c), sz * (h[2] - c)),
                             (outer[0] - 2 * p, p, p)))
        for sx in (-1, 1):
            profiles.append(('Y', (sx * (h[0] - c), 0.0, sz * (h[2] - c)),
                             (p, outer[1] - 2 * p, p)))
    meshes = [box_geometry(size, center) for _, center, size in profiles]
    table = [{'id': f'profile_{i + 1:02d}', 'axis': axis, 'center_mm': list(center),
              'size_mm': list(size)} for i, (axis, center, size) in enumerate(profiles)]
    return merge_geometries(meshes), table


def rectangle_geometry(width, depth) -> ComponentGeometry:
    """Zero-thickness rectangle in the local XY plane (a surface, not a body)."""
    w, d = float(width) / 2.0, float(depth) / 2.0
    if not (w > 0 and d > 0 and math.isfinite(w) and math.isfinite(d)):
        raise ValueError('A téglalap mérete pozitív véges szám legyen.')
    v = [[-w, -d, 0.0], [w, -d, 0.0], [w, d, 0.0], [-w, d, 0.0]]
    return ComponentGeometry(v, [[0, 1, 2], [0, 2, 3]], watertight=False)


def load_stl_geometry(path, *, units: str = 'mm', version: Optional[str] = None
                      ) -> Tuple[ComponentGeometry, GeometrySource]:
    """Load one part STL in its own local frame; unsafe data raises ``ValueError``.

    The file content hash is the source identity. Units must be stated;
    vertices are converted to mm. Non-watertight meshes are accepted (a
    surface can still be an obstacle) but recorded as such.
    """
    import trimesh

    path = Path(path)
    if units not in UNIT_TO_MM:
        raise ValueError(f'Ismeretlen mértékegység: {units!r} '
                         f'(támogatott: {", ".join(UNIT_TO_MM)})')
    if path.suffix.lower() != '.stl':
        raise ValueError(f'Csak STL alkatrészgeometria tölthető be: {path.name}')
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ValueError(f'Az STL nem olvasható: {exc}') from exc
    if not data:
        raise ValueError('Az STL fájl üres.')
    try:
        mesh = trimesh.load(path, file_type='stl', force='mesh', process=False)
    except Exception as exc:  # trimesh raises many types on corrupt files
        raise ValueError(f'Hibás STL: {type(exc).__name__}: {exc}') from exc
    vertices = np.asarray(getattr(mesh, 'vertices', ()), dtype=float)
    faces = np.asarray(getattr(mesh, 'faces', ()))
    if vertices.size == 0 or faces.size == 0:
        raise ValueError('Az STL nem tartalmaz háromszöget.')
    try:   # STL repeats vertices per facet; merge a copy only to judge closure
        watertight = bool(trimesh.Trimesh(vertices, faces, process=True).is_watertight)
    except Exception:  # noqa: BLE001 - closure is informative only
        watertight = False
    geometry = ComponentGeometry(vertices * UNIT_TO_MM[units], faces, watertight=watertight)
    source = GeometrySource(kind=SRC_STL, path=str(path),
                            sha256=hashlib.sha256(data).hexdigest(), version=version,
                            note=f'egység: {units}; {geometry.triangle_count} háromszög; '
                                 f'zárt: {geometry.watertight}')
    return geometry, source


# --------------------------------------------------------------------------
# Rigid transforms
# --------------------------------------------------------------------------

def _check_rigid(matrix, name='rögzítési transzformáció'):
    matrix = np.asarray(matrix, dtype=float)
    if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
        raise ValueError(f'A {name} véges 4×4 mátrix legyen.')
    rotation = matrix[:3, :3]
    if (not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-9)
            or abs(np.linalg.det(rotation) - 1.0) > 1e-9
            or not np.allclose(matrix[3], (0, 0, 0, 1), atol=_RIGID_TOL)):
        raise ValueError(f'A {name} nem merev test transzformáció '
                         '(ortonormált forgatás, det = +1, eltolás).')
    return matrix


def translation(xyz) -> np.ndarray:
    matrix = np.eye(4)
    matrix[:3, 3] = np.asarray(xyz, dtype=float)
    return matrix


def apply_transform(matrix, points) -> np.ndarray:
    points = np.asarray(points, dtype=float)
    return points @ matrix[:3, :3].T + matrix[:3, 3]


# --------------------------------------------------------------------------
# Component specification
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class ComponentSpec:
    """One machine part. ``geometry`` is None exactly when status is MISSING."""
    component_id: str
    name: str
    motion_group: str
    status: str = MISSING
    credibility: str = CRED_NONE
    source: GeometrySource = field(default_factory=GeometrySource)
    geometry: Optional[ComponentGeometry] = None
    mount: np.ndarray = field(default_factory=lambda: np.eye(4))
    local_frame: str = ''                 # what the local axes / origin mean
    units: str = 'mm'
    clearance_mm: Optional[float] = None  # required free gap to other parts
    beam_axis: Optional[str] = None       # XY_BEAM only: 'x' (spans X) or 'y'
    length_scaled: bool = False           # TELESCOPE: local X scaled by length
    physically_validated: bool = False
    missing_data: Tuple[str, ...] = ()
    notes: str = ''
    # Values a source supplied that cannot be used yet (unverified reference,
    # unknown sign/convention). Recorded, never applied to the geometry.
    reference_data: Tuple[Tuple[str, object], ...] = ()

    def __post_init__(self):
        if not self.component_id or not self.component_id.replace('_', '').isalnum():
            raise ValueError(f'Érvénytelen komponensazonosító: {self.component_id!r}')
        if self.motion_group not in MOTION_GROUPS:
            raise ValueError(f'Ismeretlen mozgási csoport: {self.motion_group}')
        if self.status not in STATUSES:
            raise ValueError(f'Ismeretlen geometriaállapot: {self.status}')
        if self.credibility not in CREDIBILITY:
            raise ValueError(f'Ismeretlen hitelességi szint: {self.credibility}')
        if self.units != 'mm':
            raise ValueError('A regiszterben minden geometria mm-ben van '
                             '(betöltéskor kell átváltani).')
        object.__setattr__(self, 'mount', _check_rigid(self.mount))
        if (self.geometry is None) != (self.status == MISSING):
            raise ValueError(f'{self.component_id}: MISSING állapot pontosan akkor, '
                             'ha nincs geometria.')
        if self.status == MODELED and (self.source.kind != SRC_STL
                                       or self.credibility not in (CRED_CAD, CRED_MEASURED)):
            raise ValueError(f'{self.component_id}: MODELED csak STL/CAD vagy mért '
                             'geometriával adható.')
        if self.physically_validated and self.credibility != CRED_MEASURED:
            raise ValueError(f'{self.component_id}: fizikai validáció csak mért '
                             'geometriával.')
        if self.geometry is not None:
            if self.clearance_mm is None or not math.isfinite(self.clearance_mm) \
                    or self.clearance_mm < 0:
                raise ValueError(f'{self.component_id}: geometriához nemnegatív '
                                 'biztonsági hézag (mm) kell.')
        if self.motion_group == XY_BEAM and self.beam_axis not in (None, 'x', 'y'):
            raise ValueError('A kereszthíd tengelye "x" vagy "y" lehet.')
        if self.length_scaled and self.motion_group not in TELESCOPE:
            raise ValueError('Hosszskálázás csak teleszkópnál értelmezett.')

    def fingerprint_payload(self):
        return {
            'id': self.component_id, 'group': self.motion_group, 'status': self.status,
            'credibility': self.credibility, 'source': [self.source.kind, self.source.sha256,
                                                        self.source.version],
            'geometry': None if self.geometry is None else self.geometry.sha256,
            'mount': np.round(self.mount, 9).tolist(), 'clearance': self.clearance_mm,
            'beam_axis': self.beam_axis, 'length_scaled': self.length_scaled,
            'validated': self.physically_validated,
            'reference': [[k, v] for k, v in self.reference_data],
        }


def _legacy_head_specs():
    """The head boxes CollisionWorld already uses, labelled as what they are."""
    try:
        from .collision import CollisionWorld
    except ImportError:
        from collision import CollisionWorld
    world = CollisionWorld()
    source = GeometrySource(kind=SRC_LEGACY, path='core/machine/collision.py',
                            version='CollisionWorld defaults',
                            note='Ismeretlen eredetű, nem mért közelítő doboz')
    parts = (('nozzle', 'Fúvóka', world.nozzle_size, world.nozzle_offset_z),
             ('heater_block', 'Fűtőblokk', world.heater_block_size,
              world.heater_block_offset_z),
             ('head_cover', 'Nyomtatófej-burkolat', world.head_cover_size,
              world.head_cover_offset_z))
    return [ComponentSpec(
        component_id=cid, name=name, motion_group=XY_CARRIAGE, status=APPROXIMATE,
        credibility=CRED_ESTIMATED, source=source,
        geometry=box_geometry(size, (0.0, 0.0, offset)),
        local_frame='Origó a fúvókacsúcs (head.x, head.y, head.z), tengelyek a gépi tengelyekkel párhuzamosak',
        clearance_mm=0.0,
        missing_data=('valós CAD/STL geometria', 'mért méretek', 'biztonsági hézag'),
        notes='A CollisionWorld meglévő AABB-je; a hézag 0, mert nincs megadva.')
        for cid, name, size, offset in parts]


def default_machine_specs(machine=None) -> List[ComponentSpec]:
    """Registry content from the data that exists today (nothing invented)."""
    plate_w = plate_d = None
    if machine is not None:
        plate_w, plate_d = machine.bed.platform_width, machine.bed.platform_depth
    specs = _legacy_head_specs()
    if plate_w is not None:
        specs.append(ComponentSpec(
            component_id='build_plate', name='Dönthető tárgyasztal', motion_group=BED,
            status=APPROXIMATE, credibility=CRED_NOMINAL,
            source=GeometrySource(kind=SRC_PROFILE, version='MECHANICAL_VALIDATION.md',
                                  note=f'{plate_w:g}×{plate_d:g} mm nyomtatási felület'),
            geometry=rectangle_geometry(plate_w, plate_d),
            local_frame='BuildPlateTransform: origó az asztalközéppont, Z az asztalnormál',
            clearance_mm=0.0,
            missing_data=('asztalvastagság', 'asztaltartó és fűtőlap geometriája',
                          'rögzítőelemek'),
            notes='Csak a felső felület (vastagság nélkül).'))
    else:
        specs.append(ComponentSpec('build_plate', 'Dönthető tárgyasztal', BED,
                                   missing_data=('asztalméret',)))
    specs += [
        ComponentSpec('corexy_beam', 'CoreXY kereszthíd', XY_BEAM,
                      local_frame='A kereszthíd tengelyiránya és magassága ismeretlen',
                      missing_data=('kereszthíd iránya (X vagy Y)', 'keresztmetszet',
                                    'hossz', 'magasság a fúvókához képest')),
        ComponentSpec('machine_frame', 'Gépváz', FIXED,
                      local_frame='Gépi koordináta-rendszer',
                      missing_data=('vázprofilok helye és mérete',),
                      notes='A régi 40 mm-es keretadat (LEGACY_FRAME_POST_BOUNDS_'
                            'UNVALIDATED) nem használható, lásd SPHERE-FIX-01.'),
        ComponentSpec('frame_posts', 'Keretoszlopok', FIXED,
                      local_frame='Gépi koordináta-rendszer',
                      missing_data=('oszlopok helye, keresztmetszete és magassága',)),
    ]
    for index in range(3):
        specs.append(ComponentSpec(
            f'z_carriage_{index + 1}', f'Z{index + 1} kocsi', Z_CARRIAGE[index],
            local_frame='Origó a kocsi gömbcsuklója, gépi tengelyek',
            missing_data=('kocsitest geometriája', 'csukló helye a kocsitesten')))
    for index in range(3):
        specs.append(ComponentSpec(
            f'telescope_{index + 1}', f'T{index + 1} radiális teleszkóp', TELESCOPE[index],
            local_frame='Origó a belső (asztali) csukló, +X a Z-kocsi felé, Z az asztalnormál; '
                        'hosszskálázott geometriánál X ∈ [0, 1] a teljes hossz',
            missing_data=('teleszkópcsövek keresztmetszete', 'belső/külső cső hossza',
                          'csatlakozási sugarak (jelenleg 0)')))
    return specs


# --------------------------------------------------------------------------
# Machine pose → group frames
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class GroupFrame:
    matrix: Optional[np.ndarray]           # group → world, None when undeterminable
    length_mm: Optional[float] = None      # telescopes
    error: Optional[str] = None


def _telescope_frames(machine):
    bed = machine.bed
    state = bed.forward_kinematics(require_validated=False)
    normal = state.normal / np.linalg.norm(state.normal)
    frames = []
    for inner, outer in zip(state.platform_joints_world, state.slider_joints_world):
        axis = outer - inner
        length = float(np.linalg.norm(axis))
        if length <= 1e-9:
            frames.append(GroupFrame(None, length, 'A teleszkóp hossza nulla.'))
            continue
        x = axis / length
        z = normal - (normal @ x) * x
        if np.linalg.norm(z) <= 1e-9:
            frames.append(GroupFrame(None, length, 'A teleszkóp merőleges az asztalra.'))
            continue
        z /= np.linalg.norm(z)
        y = np.cross(z, x)
        matrix = np.eye(4)
        matrix[:3, :3] = np.column_stack((x, y, z))
        matrix[:3, 3] = inner
        frames.append(GroupFrame(matrix, length))
    return frames, state


def group_frames(machine, beam_axes: Dict[str, Optional[str]] = None) -> Dict[str, GroupFrame]:
    """Group → world transforms for the current machine state (no mutation)."""
    frames = {FIXED: GroupFrame(np.eye(4))}
    head = np.array([machine.head.x, machine.head.y, machine.head.z], dtype=float)
    frames[XY_CARRIAGE] = GroupFrame(translation(head))
    for group, joint in zip(Z_CARRIAGE, machine.bed.carriage_joints()):
        frames[group] = GroupFrame(translation(joint))
    try:
        transform = BuildPlateTransform.from_bed(machine.bed)
        frames[BED] = GroupFrame(transform.matrix)
        telescopes, _ = _telescope_frames(machine)
        for group, frame in zip(TELESCOPE, telescopes):
            frames[group] = frame
    except ValueError as exc:
        error = f'Kinematikai pózhiba: {exc}'
        frames[BED] = GroupFrame(None, error=error)
        for group in TELESCOPE:
            frames[group] = GroupFrame(None, error=error)
    return frames


def _beam_frame(machine, axis):
    if axis not in ('x', 'y'):
        return GroupFrame(None, error='A kereszthíd iránya nincs megadva.')
    travel = 'y' if axis == 'x' else 'x'
    beam = getattr(machine, 'beam', None)
    # TASK-02.6.1: the beam position comes from the kinematic beam model (head offset).
    value = getattr(machine.head, travel)
    if beam is not None and beam.axis == axis:
        value = beam.position(value)
    return GroupFrame(translation((0.0, value, 0.0) if axis == 'x' else (value, 0.0, 0.0)))


# --------------------------------------------------------------------------
# Exact triangle tests (vectorized over paired triangles)
# --------------------------------------------------------------------------

def _dot(a, b):
    return np.einsum('...i,...i->...', a, b)


def triangles_intersect(a, b, tol=_TOUCH_TOL_MM):
    """(K,3,3) × (K,3,3) → (K,) closed-set intersection by separating axes.

    Axes: both normals, the 9 edge×edge crosses and the 6 in-plane edge
    normals (coplanar case). Any separating axis proves disjointness; a
    zero-length axis never separates.
    """
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    ea = np.stack([a[:, 1] - a[:, 0], a[:, 2] - a[:, 1], a[:, 0] - a[:, 2]], axis=1)
    eb = np.stack([b[:, 1] - b[:, 0], b[:, 2] - b[:, 1], b[:, 0] - b[:, 2]], axis=1)
    na = np.cross(ea[:, 0], ea[:, 1])
    nb = np.cross(eb[:, 0], eb[:, 1])
    axes = [na[:, None], nb[:, None],
            np.cross(ea[:, :, None], eb[:, None, :]).reshape(len(a), 9, 3),
            np.cross(na[:, None], ea), np.cross(na[:, None], eb)]
    axes = np.concatenate(axes, axis=1)                         # (K, 17, 3)
    lengths = np.linalg.norm(axes, axis=2)
    usable = lengths > 1e-12
    unit = np.where(usable[..., None], axes / np.where(usable, lengths, 1.0)[..., None], 0.0)
    pa = np.einsum('kvi,kai->kav', a, unit)                     # (K, 17, 3)
    pb = np.einsum('kvi,kai->kav', b, unit)
    separated = (pa.max(axis=2) < pb.min(axis=2) - tol) | (pb.max(axis=2) < pa.min(axis=2) - tol)
    return ~np.any(separated & usable, axis=1)


def _point_triangle_distance(p, a, b, c):
    """Distance of points p (K,3) to triangles (a,b,c) (K,3) – Ericson 5.1.5."""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    bp = p - b
    d3, d4 = _dot(ab, bp), _dot(ac, bp)
    cp = p - c
    d5, d6 = _dot(ab, cp), _dot(ac, cp)
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4
    denom = va + vb + vc
    safe = np.where(np.abs(denom) > 1e-300, denom, 1.0)
    v = vb / safe
    w = vc / safe
    closest = a + ab * v[:, None] + ac * w[:, None]             # interior
    def put(mask, value):
        np.copyto(closest, value, where=mask[:, None])
    t_ab = d1 / np.where(np.abs(d1 - d3) > 1e-300, d1 - d3, 1.0)
    t_ac = d2 / np.where(np.abs(d2 - d6) > 1e-300, d2 - d6, 1.0)
    t_bc = (d4 - d3) / np.where(np.abs((d4 - d3) + (d5 - d6)) > 1e-300,
                                (d4 - d3) + (d5 - d6), 1.0)
    # Ericson returns early in the order A, B, AB, C, AC, BC, interior; the
    # last write wins here, so apply the regions in the reverse order.
    put((va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0), b + (c - b) * t_bc[:, None])
    put((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + ac * t_ac[:, None])
    put((d6 >= 0) & (d5 <= d6), c)
    put((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + ab * t_ab[:, None])
    put((d3 >= 0) & (d4 <= d3), b)
    put((d1 <= 0) & (d2 <= 0), a)
    return np.linalg.norm(p - closest, axis=1)


def _segment_distance(p1, q1, p2, q2):
    """Distance between segments p1q1 and p2q2 (K,3) – Ericson 5.1.9."""
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, f = _dot(d1, d1), _dot(d2, d2), _dot(d2, r)
    c, b = _dot(d1, r), _dot(d1, d2)
    eps = 1e-18
    denom = a * e - b * b
    s = np.where(denom > eps, np.clip((b * f - c * e) / np.where(denom > eps, denom, 1.0),
                                      0.0, 1.0), 0.0)
    s = np.where(a <= eps, 0.0, s)
    t = np.where(e > eps, (b * s + f) / np.where(e > eps, e, 1.0), 0.0)
    s = np.where(t < 0.0, np.where(a > eps, np.clip(-c / np.where(a > eps, a, 1.0), 0, 1), 0.0), s)
    s = np.where(t > 1.0, np.where(a > eps, np.clip((b - c) / np.where(a > eps, a, 1.0), 0, 1),
                                   0.0), s)
    t = np.clip(t, 0.0, 1.0)
    return np.linalg.norm((p1 + d1 * s[:, None]) - (p2 + d2 * t[:, None]), axis=1)


def triangle_distances(a, b):
    """Exact distance of paired triangles (K,3,3); 0 for intersecting pairs."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    result = np.full(len(a), np.inf)
    hit = triangles_intersect(a, b)
    result[hit] = 0.0
    rest = ~hit
    if rest.any():
        A, B = a[rest], b[rest]
        best = np.full(len(A), np.inf)
        for i in range(3):
            best = np.minimum(best, _point_triangle_distance(A[:, i], B[:, 0], B[:, 1], B[:, 2]))
            best = np.minimum(best, _point_triangle_distance(B[:, i], A[:, 0], A[:, 1], A[:, 2]))
            for j in range(3):
                best = np.minimum(best, _segment_distance(A[:, i], A[:, (i + 1) % 3],
                                                          B[:, j], B[:, (j + 1) % 3]))
        result[rest] = best
    return result


# --------------------------------------------------------------------------
# Pose results and collision provider
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class PlacedComponent:
    component_id: str
    triangles: np.ndarray        # (M,3,3) world, read-only
    aabb_min: np.ndarray
    aabb_max: np.ndarray
    clearance_mm: float
    status: str


@dataclass(frozen=True)
class ComponentContact:
    kind: str                    # component_intersection / component_clearance
    component_a: str
    component_b: str
    distance_mm: float
    required_clearance_mm: float
    aabb_min: np.ndarray
    aabb_max: np.ndarray


@dataclass(frozen=True)
class ComponentCheckResult:
    contacts: Tuple[ComponentContact, ...] = ()
    aabb_only: Tuple[Tuple[str, str, float], ...] = ()     # broad phase only, no contact
    distances: Tuple[Tuple[str, str, float], ...] = ()     # checked pairs
    unchecked: Tuple[Tuple[str, str], ...] = ()            # (component, reason)
    pairs_checked: int = 0
    # TASK-02.6.1: pairs whose whole near region lies in their declared
    # mechanical connection zone (mount), with the zone reason.
    zone_contacts: Tuple[Tuple[str, str, str], ...] = ()


@dataclass(frozen=True)
class ConnectionZone:
    """Where two mechanically joined parts may touch (TASK-02.6.1).

    The box is given in ``motion_group``'s frame. A pair is accepted only if
    the whole region where the two parts come closer than the required
    clearance lies inside this box (grown by the clearance); any proximity
    outside it is a ``connection_zone_violation``.
    """
    motion_group: str
    local_min: Tuple[float, float, float]
    local_max: Tuple[float, float, float]
    reason: str

    def payload(self):
        return [self.motion_group, [round(float(v), 9) for v in self.local_min],
                [round(float(v), 9) for v in self.local_max]]


class _BoundedCache:
    """LRU of placed component triangles, bounded by entries and bytes."""

    def __init__(self, max_entries=64, max_bytes=64 * 1024 * 1024):
        self.max_entries, self.max_bytes = int(max_entries), int(max_bytes)
        self._items = OrderedDict()
        self.bytes = 0
        self.hits = self.misses = 0

    def get(self, key):
        item = self._items.get(key)
        if item is None:
            self.misses += 1
            return None
        self._items.move_to_end(key)
        self.hits += 1
        return item

    def put(self, key, value):
        size = int(value.triangles.nbytes)
        if size > self.max_bytes:
            return                                   # never cache oversized items
        old = self._items.pop(key, None)
        if old is not None:
            self.bytes -= int(old.triangles.nbytes)
        self._items[key] = value
        self.bytes += size
        while len(self._items) > self.max_entries or self.bytes > self.max_bytes:
            _, evicted = self._items.popitem(last=False)
            self.bytes -= int(evicted.triangles.nbytes)

    def __len__(self):
        return len(self._items)

    def clear(self):
        self._items.clear()
        self.bytes = 0


# Pairs whose touching is the mechanism itself, with the reason.
DEFAULT_ALLOWED_CONTACTS = {
    frozenset(('nozzle', 'build_plate')): 'A fúvókacsúcs a nyomtatási ponton érinti az asztalt.',
    **{frozenset((f'telescope_{i}', f'z_carriage_{i}')): f'T{i} csuklója a Z{i} kocsin.'
       for i in (1, 2, 3)},
    **{frozenset((f'telescope_{i}', 'build_plate')): f'T{i} belső csuklója az asztalon.'
       for i in (1, 2, 3)},
    frozenset(('corexy_beam', 'head_cover')): 'A fej a kereszthídon fut.',
    frozenset(('corexy_beam', 'heater_block')): 'A fej a kereszthídon fut.',
    frozenset(('corexy_beam', 'nozzle')): 'A fej a kereszthídon fut.',
}


class MachineGeometryRegistry:
    """Central part registry; also the ``CollisionWorld`` component provider."""

    def __init__(self, specs: Iterable[ComponentSpec] = (), *,
                 allowed_contacts: Dict[frozenset, str] = None,
                 cache_entries: int = 64, cache_bytes: int = 64 * 1024 * 1024,
                 pair_chunk: int = 20000, broadphase_cells: int = 2_000_000,
                 clearance_tolerance_mm: float = 0.0):
        self._specs: Dict[str, ComponentSpec] = OrderedDict()
        # A pair violates its clearance only below ``required - tolerance``
        # (numeric tolerance; 0 keeps the strict pre-TASK-02.5 comparison).
        self.clearance_tolerance_mm = float(clearance_tolerance_mm)
        # TASK-02.6.1: explicit mechanical connection zones (pair → ConnectionZone).
        self.connection_zones: Dict[frozenset, ConnectionZone] = {}
        self.allowed_contacts = dict(DEFAULT_ALLOWED_CONTACTS if allowed_contacts is None
                                     else allowed_contacts)
        self.cache = _BoundedCache(cache_entries, cache_bytes)
        self.pair_chunk = int(pair_chunk)
        self.broadphase_cells = int(broadphase_cells)
        for spec in specs:
            self.register(spec)

    @classmethod
    def default(cls, machine=None, **kwargs):
        return cls(default_machine_specs(machine), **kwargs)

    # -- content -------------------------------------------------------------
    def register(self, spec: ComponentSpec, *, replace_existing: bool = False):
        if not isinstance(spec, ComponentSpec):
            raise TypeError('ComponentSpec szükséges.')
        if spec.component_id in self._specs and not replace_existing:
            raise ValueError(f'A komponens már szerepel: {spec.component_id}')
        self._specs[spec.component_id] = spec
        self.cache.clear()
        return spec

    def attach_stl(self, component_id, path, *, units='mm', credibility=CRED_CAD,
                   clearance_mm, mount=None, version=None, physically_validated=False,
                   beam_axis=None, length_scaled=None):
        """Replace a part's geometry with an STL (status MODELED)."""
        old = self.get(component_id)
        geometry, source = load_stl_geometry(path, units=units, version=version)
        spec = replace(old, geometry=geometry, source=source, status=MODELED,
                       credibility=credibility, clearance_mm=clearance_mm,
                       mount=old.mount if mount is None else mount,
                       physically_validated=physically_validated,
                       beam_axis=old.beam_axis if beam_axis is None else beam_axis,
                       length_scaled=(old.length_scaled if length_scaled is None
                                      else length_scaled))
        return self.register(spec, replace_existing=True)

    def get(self, component_id) -> ComponentSpec:
        try:
            return self._specs[component_id]
        except KeyError:
            raise KeyError(f'Ismeretlen komponens: {component_id}') from None

    def __iter__(self):
        return iter(self._specs.values())

    def __len__(self):
        return len(self._specs)

    def ids(self):
        return tuple(self._specs)

    def missing(self) -> Tuple[str, ...]:
        return tuple(s.component_id for s in self if s.status == MISSING)

    def coverage(self) -> Dict[str, str]:
        return {s.component_id: s.status for s in self}

    def fingerprint(self) -> str:
        payload = {'specs': [s.fingerprint_payload() for s in self],
                   'allowed': sorted(sorted(pair) for pair in self.allowed_contacts)}
        if self.clearance_tolerance_mm:   # absent when 0: earlier fingerprints stay
            payload['clearance_rule'] = [CLEARANCE_PAIR_RULE, self.clearance_tolerance_mm]
        if self.connection_zones:         # absent when none: earlier fingerprints stay
            payload['connection_zones'] = sorted(
                [sorted(pair), zone.payload()] for pair, zone in self.connection_zones.items())
        text = json.dumps(payload, sort_keys=True)
        return 'geo-' + hashlib.sha256(text.encode()).hexdigest()[:20]

    def evolve_coverage(self, machine=None) -> Dict[str, str]:
        """Worst status per TASK-04 coverage name (head, build_plate, ...).

        A part whose world pose cannot be determined (e.g. the beam axis is
        unknown) counts as MISSING: it cannot be checked.
        """
        result: Dict[str, str] = {}
        for spec in self:
            group = EVOLVE_GROUP_OF.get(spec.component_id)
            if group is None:
                continue
            status = spec.status
            if status != MISSING and spec.motion_group == XY_BEAM and spec.beam_axis is None:
                status = MISSING
            if group not in result or _STATUS_RANK[status] < _STATUS_RANK[result[group]]:
                result[group] = status
        return result

    # -- degrees of freedom ----------------------------------------------------
    @staticmethod
    def degrees_of_freedom(machine) -> Dict[str, Dict[str, Dict[str, object]]]:
        """Computed values of each motion group and whether they are validated.

        Only physically validated mechanics make a DOF ``VALIDATED``. The XY
        drift and yaw of the bed are what the radial model *computes*; nothing
        proves the real mechanism constrains them the same way, so they stay
        ``UNKNOWN`` together with the rest of the unvalidated linkage.
        """
        validated = bool(machine.bed.mechanical_geometry.validated)
        word = DOF_VALIDATED if validated else DOF_UNKNOWN
        dofs: Dict[str, Dict[str, Dict[str, object]]] = {
            FIXED: {},
            XY_CARRIAGE: {'x': {'value': float(machine.head.x), 'validation': word},
                          'y': {'value': float(machine.head.y), 'validation': word}},
            XY_BEAM: {'travel_axis': {'value': None, 'validation': DOF_UNKNOWN}},
        }
        for group, joint in zip(Z_CARRIAGE, machine.bed.carriage_joints()):
            dofs[group] = {'z': {'value': float(joint[2]),
                                 'validation': word}}
        try:
            state = machine.bed.forward_kinematics(require_validated=False)
            center = state.reference_point_world
            bed_values = {'tilt_deg': state.tilt_deg, 'tilt_direction_deg': state.rotation_deg,
                          'center_z': float(center[2]), 'center_x': float(center[0]),
                          'center_y': float(center[1]), 'yaw_deg': state.yaw_deg}
            lengths = [t.length_current for t in state.telescopes]
        except ValueError:
            bed_values = dict.fromkeys(('tilt_deg', 'tilt_direction_deg', 'center_z',
                                        'center_x', 'center_y', 'yaw_deg'))
            lengths = [None] * 3
        dofs[BED] = {name: {'value': value,
                            # XY drift and yaw: never assumed constrained.
                            'validation': (DOF_UNKNOWN if name in ('center_x', 'center_y',
                                                                   'yaw_deg') else word)}
                     for name, value in bed_values.items()}
        for group, length in zip(TELESCOPE, lengths):
            dofs[group] = {'length_mm': {'value': length, 'validation': word},
                           'in_plate_plane': {'value': True, 'validation': word}}
        return dofs

    # -- placement -------------------------------------------------------------
    def _frames(self, machine):
        frames = group_frames(machine)
        return frames

    def place(self, machine, component_id, frames=None) -> Tuple[Optional[PlacedComponent],
                                                                 Optional[str]]:
        """World triangles of one part, or (None, reason)."""
        spec = self.get(component_id)
        if spec.geometry is None:
            return None, 'MISSING: nincs geometria'
        frames = frames if frames is not None else self._frames(machine)
        if spec.motion_group == XY_BEAM:
            frame = _beam_frame(machine, spec.beam_axis)
        else:
            frame = frames[spec.motion_group]
        if frame.matrix is None:
            return None, frame.error or 'A világtranszformáció nem határozható meg.'
        key = (component_id, spec.geometry.sha256, np.round(frame.matrix, 9).tobytes(),
               np.round(spec.mount, 9).tobytes(),
               None if not spec.length_scaled else round(frame.length_mm, 9))
        cached = self.cache.get(key)
        if cached is not None:
            return cached, None
        vertices = spec.geometry.vertices
        if spec.length_scaled:
            vertices = vertices * np.array([frame.length_mm, 1.0, 1.0])
        world = apply_transform(frame.matrix @ spec.mount, vertices)
        triangles = world[spec.geometry.faces]
        triangles.setflags(write=False)
        placed = PlacedComponent(component_id, triangles, world.min(axis=0), world.max(axis=0),
                                 float(spec.clearance_mm), spec.status)
        self.cache.put(key, placed)
        return placed, None

    def world_vertices(self, machine, component_id) -> Optional[np.ndarray]:
        placed, _ = self.place(machine, component_id)
        return None if placed is None else placed.triangles.reshape(-1, 3)

    # -- collision ---------------------------------------------------------------
    def _pair_distance(self, first: PlacedComponent, second: PlacedComponent, margin):
        """Exact minimum triangle distance up to ``margin`` (inf when farther)."""
        ta, tb = first.triangles, second.triangles
        amin, amax = ta.min(axis=1) - margin, ta.max(axis=1) + margin
        bmin, bmax = tb.min(axis=1), tb.max(axis=1)
        # Only triangles that reach the other part's (margin-expanded) box.
        keep_a = np.all((amin <= second.aabb_max) & (amax >= second.aabb_min), axis=1)
        keep_b = np.all((bmin <= first.aabb_max + margin) & (bmax >= first.aabb_min - margin),
                        axis=1)
        ia, ib = np.flatnonzero(keep_a), np.flatnonzero(keep_b)
        if not len(ia) or not len(ib):
            return math.inf
        best = math.inf
        rows = max(1, self.broadphase_cells // len(ib))
        for start in range(0, len(ia), rows):
            block = ia[start:start + rows]
            overlap = np.all((amin[block, None] <= bmax[None, ib])
                             & (amax[block, None] >= bmin[None, ib]), axis=2)
            pa, pb = np.nonzero(overlap)
            for chunk in range(0, len(pa), self.pair_chunk):
                sa = block[pa[chunk:chunk + self.pair_chunk]]
                sb = ib[pb[chunk:chunk + self.pair_chunk]]
                distance = float(triangle_distances(ta[sa], tb[sb]).min())
                best = min(best, distance)
                if best == 0.0:
                    return 0.0
        return best

    def check(self, machine) -> ComponentCheckResult:
        """Check every non-allowed pair of parts from different motion groups.

        AABB overlap is only the broad phase: it is reported in ``aabb_only``
        when no exact contact follows. Parts without geometry or pose are
        listed in ``unchecked`` (their pairs are not evaluated).
        """
        frames = self._frames(machine)
        placed, unchecked = [], []
        for spec in self:
            item, reason = self.place(machine, spec.component_id, frames)
            if item is None:
                unchecked.append((spec.component_id, reason))
            else:
                placed.append((spec, item))
        contacts, aabb_only, distances, zone_contacts = [], [], [], []
        pairs = 0
        for i in range(len(placed)):
            spec_a, a = placed[i]
            for spec_b, b in placed[i + 1:]:
                if spec_a.motion_group == spec_b.motion_group:
                    continue                      # one rigid body
                if frozenset((spec_a.component_id, spec_b.component_id)) in \
                        self.allowed_contacts:
                    continue
                required = max(a.clearance_mm, b.clearance_mm)
                gap = np.maximum(np.maximum(a.aabb_min - b.aabb_max, b.aabb_min - a.aabb_max),
                                 0.0)
                aabb_distance = float(np.linalg.norm(gap))
                if aabb_distance > required:
                    continue                      # broad phase: clearly apart
                pair = frozenset((spec_a.component_id, spec_b.component_id))
                zone = self.connection_zones.get(pair)
                if zone is not None and self._inside_zone(zone, a, b, required, frames):
                    zone_contacts.append((a.component_id, b.component_id, zone.reason))
                    continue                      # mount: the joint itself
                pairs += 1
                distance = self._pair_distance(a, b, required)
                distances.append((a.component_id, b.component_id, distance))
                if distance <= _TOUCH_TOL_MM or (
                        required > 0 and distance < required - self.clearance_tolerance_mm):
                    kind = ('component_intersection' if distance <= _TOUCH_TOL_MM
                            else 'component_clearance')
                    if zone is not None:
                        kind = 'connection_zone_violation'
                    contacts.append(ComponentContact(
                        kind, a.component_id, b.component_id, distance, required,
                        np.maximum(a.aabb_min, b.aabb_min) if aabb_distance == 0
                        else np.minimum(a.aabb_min, b.aabb_min),
                        np.minimum(a.aabb_max, b.aabb_max) if aabb_distance == 0
                        else np.maximum(a.aabb_max, b.aabb_max)))
                elif aabb_distance == 0.0:
                    aabb_only.append((a.component_id, b.component_id, distance))
        return ComponentCheckResult(tuple(contacts), tuple(aabb_only), tuple(distances),
                                    tuple(unchecked), pairs, tuple(zone_contacts))

    @staticmethod
    def _inside_zone(zone, a, b, required, frames, tol=1e-9):
        """True if every point where ``a`` and ``b`` are closer than ``required``
        lies in the zone (grown by ``required``). Uses the parts' world AABBs,
        which is exact for axis-aligned boxes and conservative otherwise."""
        near_min = np.maximum(a.aabb_min, b.aabb_min) - required
        near_max = np.minimum(a.aabb_max, b.aabb_max) + required
        if np.any(near_min > near_max):
            return True                           # not near at all
        frame = frames.get(zone.motion_group)
        if frame is None or frame.matrix is None:
            return False
        corners = np.array([[x, y, z] for x in (zone.local_min[0], zone.local_max[0])
                            for y in (zone.local_min[1], zone.local_max[1])
                            for z in (zone.local_min[2], zone.local_max[2])], dtype=float)
        world = apply_transform(frame.matrix, corners)
        zone_min, zone_max = world.min(axis=0) - required, world.max(axis=0) + required
        return bool(np.all(near_min >= zone_min - tol) and np.all(near_max <= zone_max + tol))
