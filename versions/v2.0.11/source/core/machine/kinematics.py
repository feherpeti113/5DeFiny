"""Three fixed-XY Z carriages with a rigid, three-ray radial platform.

The simulator uses nominal attachment geometry until the machine is measured.
"""
from __future__ import annotations

from dataclasses import InitVar, dataclass, field
import math
import importlib.util
from pathlib import Path
import sys
import numpy as np

_LENGTH_EPSILON_MM = 1e-9
_Z_MIN_MM = -50.0
_Z_MAX_MM = 300.0
_ACTUATOR_ROUNDOFF_MM = 32 * np.finfo(float).eps * _Z_MAX_MM
_WORKSPACE_SIZE_MM = 400.0
_WORKSPACE_ROUNDOFF_MM = 32 * np.finfo(float).eps * _WORKSPACE_SIZE_MM
_WORKSPACE_CENTER_MM = _WORKSPACE_SIZE_MM / 2.0
_MACHINE_CARRIAGE_XY_MM = ((-8.0, 80.0), (416.0, 80.0), (200.0, 420.0))

try:
    from .build_plate_transform import BuildPlateTransform
    from .radial_geometry import solve_radial_pose
except ImportError:  # direct file loading used by standalone machine tests
    def _load_machine_module(name):
        path = Path(__file__).with_name(f'{name}.py')
        spec = importlib.util.spec_from_file_location(f'_fiveaxis_{name}', path)
        if spec is None or spec.loader is None:
            raise ImportError(f'Nem tölthető be a gépmodell modulja: {path}')
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module

    BuildPlateTransform = _load_machine_module('build_plate_transform').BuildPlateTransform
    solve_radial_pose = _load_machine_module('radial_geometry').solve_radial_pose


def default_motor_points(radius=100.0, center=(150.0, 150.0)):
    """Build an ideal 120-degree fixture for standalone TriPointBed models."""
    angles = np.radians((-90.0, 30.0, 150.0))
    cx, cy = center
    return np.column_stack((cx + radius * np.cos(angles),
                            cy + radius * np.sin(angles)))


@dataclass
class MechanicalGeometry:
    """Body-fixed rays and nominal inner attachment radii, in T1–T3 order.

    Legacy measurements remain available as profile data. The radial model
    derives the origin and pose from the joints and has free axial travel.
    """
    rail_origin_xy: tuple[float, float] | None = None
    rail_angles_deg: tuple[float, float, float] = (-90.0, 30.0, 150.0)
    slider_min_mm: float | None = None
    slider_max_mm: float | None = None
    telescope_length_min_mm: tuple[float | None, ...] = (None, None, None)
    telescope_length_max_mm: tuple[float | None, ...] = (None, None, None)
    rail_alignment_tolerance_mm: float | None = None
    rotation_reference_world: tuple[float, float, float] | None = None
    validated: bool = False
    required_measurements: tuple[str, ...] = (
        'radiális tengelyirányok és belső csatlakozási pontok az asztalon',
        'Z-kocsik gömbcsukló-középpontjai a gép koordinátarendszerében',
        'három Z-aktuátor nullpontja és tényleges lökete',
    )
    platform_attachment_radii_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def rail_directions(self):
        angles = np.radians(np.asarray(self.rail_angles_deg, dtype=float))
        if angles.shape != (3,) or not np.isfinite(angles).all():
            raise ValueError('Három véges radiális sínirány szükséges.')
        return np.column_stack((np.cos(angles), np.sin(angles)))

    def attachment_radii(self):
        radii = np.asarray(self.platform_attachment_radii_mm, dtype=float)
        if radii.shape != (3,) or not np.isfinite(radii).all() or np.any(radii < 0):
            raise ValueError('Három véges, nemnegatív asztali csatlakozási sugár szükséges.')
        return radii


@dataclass(frozen=True)
class TelescopeState:
    """Length between one telescope's carriage and platform attachment, in mm."""
    length_current: float
    length_min: float | None
    length_max: float | None
    status: str


@dataclass(frozen=True)
class KinematicState:
    """Forward-kinematic state shared by UI, collision and path following."""
    actuators: np.ndarray
    slider_positions: np.ndarray
    slider_joints_world: np.ndarray
    platform_joints_world: np.ndarray
    telescopes: tuple[TelescopeState, ...]
    reference_point_world: np.ndarray
    normal: np.ndarray
    basis: np.ndarray
    center_z: float
    tilt_deg: float
    rotation_deg: float
    yaw_deg: float
    mechanical_status: str
    valid: bool = True
    errors: tuple[str, ...] = ()

    @property
    def spherical_joint_distances(self):
        return np.array([telescope.length_current for telescope in self.telescopes])


@dataclass
class CoreXYGantry:
    """CoreXY carriage model; A/B are belt motor coordinates."""
    x: float = _WORKSPACE_CENTER_MM
    y: float = _WORKSPACE_CENTER_MM
    a: float = 2 * _WORKSPACE_CENTER_MM
    b: float = 0.0
    steps_per_mm: float = 80.0

    def set_xy(self, x, y):
        self.x, self.y = float(x), float(y)
        self.a = self.x + self.y
        self.b = self.x - self.y

    def set_motors(self, a, b):
        self.a, self.b = float(a), float(b)
        self.x = (self.a + self.b) / 2.0
        self.y = (self.a - self.b) / 2.0


@dataclass(frozen=True)
class GantryBeam:
    """CoreXY cross beam carrying the head (TASK-02.6.1).

    The beam spans ``axis`` ('x' or 'y'), travels along the other XY axis
    together with the head and never rotates. ``head_offset_mm`` = head −
    beam centre line along the travel axis (constant). The head may move along
    the beam only between its physical ends: ``center_mm ± length_mm / 2``
    (beam-local −L/2 … +L/2).
    """
    length_mm: float
    center_mm: float
    head_offset_mm: float
    axis: str = 'x'
    tolerance_mm: float = 1e-9

    def __post_init__(self):
        if self.axis not in ('x', 'y'):
            raise ValueError('A kereszthíd X vagy Y irányban ível át.')
        values = (self.length_mm, self.center_mm, self.head_offset_mm)
        if not all(math.isfinite(float(v)) for v in values) or self.length_mm <= 0:
            raise ValueError('A kereszthíd hossza pozitív, a helyzete véges legyen.')

    @property
    def travel_axis(self):
        return 'y' if self.axis == 'x' else 'x'

    def position(self, head_travel):
        """Beam centre line on the travel axis: head − offset."""
        return float(head_travel) - float(self.head_offset_mm)

    def head_local(self, head_span):
        """Head coordinate along the beam (beam centre = 0)."""
        return float(head_span) - float(self.center_mm)

    @property
    def head_limits(self):
        half = float(self.length_mm) / 2.0
        return (float(self.center_mm) - half, float(self.center_mm) + half)

    def head_allowed(self, head_span):
        half = float(self.length_mm) / 2.0
        return abs(self.head_local(head_span)) <= half + self.tolerance_mm


@dataclass
class TriPointBed:
    """Rigid bed carried on three body-fixed rays through its passive center."""

    points: np.ndarray | None = None
    motors: np.ndarray = field(default_factory=lambda: np.zeros(3, dtype=float))
    platform_width: float = 100.0
    platform_depth: float = 100.0
    motor_radius: float = 100.0
    actuator_min: float = _Z_MIN_MM
    actuator_max: float = _Z_MAX_MM
    max_tilt: float = 45.0  # UI and calibration sweep range.
    mechanical_geometry: MechanicalGeometry = field(default_factory=MechanicalGeometry)
    slider_positions: InitVar[np.ndarray | None] = None
    require_validated_mechanics: bool = False
    level_plate_center_xy: tuple[float, float] | None = None
    enforce_max_tilt: bool = False
    # TASK-02.3: perpendicular distance from the ball-joint plane up to the plate
    # top, applied along the plate normal (0 = legacy: the surface is the joint plane).
    plate_top_above_joints_mm: float = 0.0

    def __post_init__(self, slider_positions):
        points = default_motor_points(self.motor_radius) if self.points is None else self.points
        self.points = np.asarray(points, dtype=float).copy()
        if self.points.shape != (3, 2) or not np.isfinite(self.points).all():
            raise ValueError('Három véges XY Z-kocsipont szükséges.')
        self.motors = np.asarray(self.motors, dtype=float)
        if self.motors.shape != (3,):
            raise ValueError('Három Z-aktuátorérték szükséges.')
        self.plate_top_above_joints_mm = float(self.plate_top_above_joints_mm)
        if not math.isfinite(self.plate_top_above_joints_mm):
            raise ValueError('A csuklósík és az asztalfelület távolsága legyen véges.')
        self._level_plate_alignment = None
        if self.level_plate_center_xy is not None:
            center_xy = np.asarray(self.level_plate_center_xy, dtype=float)
            if center_xy.shape != (2,) or not np.isfinite(center_xy).all():
                raise ValueError('A vízszintes asztalközéppont két véges koordináta.')
            radial_center, radial_basis, _ = self._solve_radial_pose(np.zeros(3))
            offset = radial_basis.T @ (np.r_[center_xy, 0.0] - radial_center)
            if self.plate_top_above_joints_mm:
                offset = offset + np.array([0.0, 0.0, self.plate_top_above_joints_mm])
            self._level_plate_alignment = (offset, radial_basis.T)
        if slider_positions is not None:
            self._check_slider_positions(slider_positions, self._radial_pose()[2])

    @property
    def center_xy(self):
        return self.reference_point_world[:2]

    @property
    def reference_point_world(self):
        center, basis, _ = self._radial_pose()
        return self._plate_pose(center, basis)[0]

    @property
    def actuator_limits(self):
        """Intersect a caller's operating range with the machine travel."""
        return max(_Z_MIN_MM, self.actuator_min), min(_Z_MAX_MM, self.actuator_max)

    def carriage_joints(self, motors=None):
        """Convert down-positive joint Z readings to model coordinates (+Z up)."""
        values = np.asarray(self.motors if motors is None else motors, dtype=float)
        return np.column_stack((self.points, -values))

    def _solve_radial_pose(self, motors):
        center, basis, radii = solve_radial_pose(
            self.carriage_joints(motors), self.rail_directions())
        if self.enforce_max_tilt:
            tilt, _ = self._orientation_from_normal(basis[:, 2])
            if tilt > self.max_tilt + 1e-9:
                raise ValueError(f'A {tilt:.3f}°-os dőlés meghaladja a {self.max_tilt:g}°-os határt.')
        for index, length in enumerate(radii - self.mechanical_geometry.attachment_radii(), 1):
            if length <= _LENGTH_EPSILON_MM:
                raise ValueError(f'T{index}: a teleszkóp hossza eléri a nullát vagy irányt vált.')
        return center, basis, radii

    def _radial_pose(self, motors=None):
        values = np.asarray(self.motors if motors is None else motors, dtype=float)
        valid, errors = self.validate_actuators(values)
        if not valid:
            raise ValueError('; '.join(errors))
        return self._solve_radial_pose(values)

    def _plate_pose(self, radial_center, radial_basis):
        """Place the build surface rigidly on the radial linkage.

        The radial pose is the ball-joint plane; the surface lies
        ``plate_top_above_joints_mm`` above it along the plate normal.
        """
        if self._level_plate_alignment is None:
            if self.plate_top_above_joints_mm:
                return (radial_center + self.plate_top_above_joints_mm * radial_basis[:, 2],
                        radial_basis)
            return radial_center, radial_basis
        offset, rotation = self._level_plate_alignment
        return radial_center + radial_basis @ offset, radial_basis @ rotation

    def _slider_positions(self):
        return self._radial_pose()[2]

    def build_plate_transform(self, reference_point=None, motors=None):
        return BuildPlateTransform.from_bed(self, reference_point, motors)

    def plane(self, motors=None):
        """Plate top surface z = a·x + b·y + c (the joint plane shifted along the normal)."""
        center, basis, _ = self._radial_pose(motors)
        normal = basis[:, 2]
        a, b = -normal[:2] / normal[2]
        c = center[2] - np.dot([a, b], center[:2])
        if self.plate_top_above_joints_mm:
            c = c + self.plate_top_above_joints_mm / normal[2]
        return float(a), float(b), float(c)

    def z_at(self, x, y, motors=None):
        a, b, c = self.plane(motors)
        return a * float(x) + b * float(y) + c

    def normal(self, motors=None):
        return self._radial_pose(motors)[1][:, 2]

    def rail_origin(self):
        return self._radial_pose()[0][:2]

    def rail_directions(self):
        return self.mechanical_geometry.rail_directions()

    def platform_joints_world(self, reference_point=None, motors=None):
        """Return the inner ends of the three telescopes in world coordinates."""
        center, basis, _ = self._radial_pose(motors)
        if reference_point is not None:
            reference_point = np.asarray(reference_point, dtype=float)
            plate_center, _ = self._plate_pose(center, basis)
            if (reference_point.shape != (3,) or not np.isfinite(reference_point).all()
                    or not np.allclose(reference_point, plate_center, rtol=0.0,
                                       atol=_LENGTH_EPSILON_MM)):
                raise ValueError('A csuklók referenciája a megoldott asztalközéppont.')
        return self._platform_joints_world(center, basis)

    def _platform_joints_world(self, center, basis):
        local = self.mechanical_geometry.attachment_radii()[:, None] * self.rail_directions()
        return center + local @ basis[:, :2].T

    @staticmethod
    def _check_slider_positions(positions, radii):
        values = np.asarray(positions, dtype=float)
        if values.shape != (3,) or not np.isfinite(values).all():
            raise ValueError('Három véges radiális csúszkakoordináta szükséges.')
        if not np.allclose(values, radii, rtol=0.0, atol=_LENGTH_EPSILON_MM):
            raise ValueError('A megadott csúszkahelyzetek eltérnek a fix Z-kocsik '
                             'radiális tengelyein számított helyzetektől.')

    def validate_sliders(self, positions=None):
        try:
            radii = self.slider_positions
            if positions is not None:
                self._check_slider_positions(positions, radii)
        except ValueError as exc:
            return False, (str(exc),)
        return True, ()

    def set_slider_positions(self, positions):
        """Check a proposed passive coordinate against the solved position."""
        radii = self.slider_positions
        self._check_slider_positions(positions, radii)
        return radii

    def telescope_states(self, motors=None, slider_positions=None):
        return self.forward_kinematics(motors, slider_positions).telescopes

    def validate_mechanical_state(self, motors=None, sliders=None,
                                  require_validated=None):
        try:
            self.forward_kinematics(motors, sliders, require_validated)
        except ValueError as exc:
            return False, (str(exc),)
        return True, ()

    def _kinematic_state(self, values, pose, slider_positions, require_validated):
        strict = (self.require_validated_mechanics if require_validated is None
                  else require_validated)
        if strict:
            raise ValueError('A fizikai szerelési méretek még nincsenek validálva.')
        radial_center, radial_basis, radii = pose
        center, basis = self._plate_pose(radial_center, radial_basis)
        if slider_positions is not None:
            self._check_slider_positions(slider_positions, radii)
        normal = basis[:, 2]
        tilt, rotation = self._orientation_from_normal(normal)
        joints = self._platform_joints_world(radial_center, radial_basis)
        carriages = self.carriage_joints(values)
        telescopes = tuple(TelescopeState(float(length), None, None, 'NOT_VALIDATED')
                           for length in np.linalg.norm(carriages - joints, axis=1))
        return KinematicState(
            actuators=values.copy(), slider_positions=radii,
            slider_joints_world=carriages, platform_joints_world=joints,
            telescopes=telescopes, reference_point_world=center,
            normal=normal, basis=basis, center_z=float(center[2]), tilt_deg=tilt,
            rotation_deg=rotation, yaw_deg=math.degrees(math.atan2(basis[1, 0], basis[0, 0])),
            mechanical_status='NOT_VALIDATED')

    def forward_kinematics(self, motors=None, slider_positions=None,
                           require_validated=None):
        """Solve the rigid bed pose and passive telescope positions."""
        values = np.asarray(self.motors if motors is None else motors, dtype=float)
        return self._kinematic_state(values, self._radial_pose(values),
                                     slider_positions, require_validated)

    def inverse_kinematics(self, center_z, tilt_angle, rotation_angle,
                           slider_positions=None, require_validated=None):
        """Solve actuator heights from the bed center Z and normal."""
        center_z = float(center_z)
        if not math.isfinite(center_z):
            raise ValueError('Az asztalközéppont Z-koordinátája legyen véges.')
        try:
            offsets = self._tilt_offsets(tilt_angle, rotation_angle)
            radial_center, radial_basis, radii = self._solve_radial_pose(offsets)
            plate_center, _ = self._plate_pose(radial_center, radial_basis)
            # A common change to the three motor values translates Z only.
            shift = plate_center[2] - center_z
            values = offsets + shift
            rounded = self._snap_actuator_roundoff(values)
            if not np.array_equal(rounded, values):
                return self.forward_kinematics(rounded, slider_positions, require_validated)
            valid, errors = self.validate_actuators(values)
            if not valid:
                raise ValueError('; '.join(errors))
            radial_center[2] -= shift
            return self._kinematic_state(values, (radial_center, radial_basis, radii),
                                         slider_positions, require_validated)
        except ValueError as exc:
            raise ValueError('A célállapot nem érhető el: ' + str(exc)) from exc

    def validate_actuators(self, motors=None):
        """Validate each actuator against the shared travel interval."""
        values = np.asarray(self.motors if motors is None else motors, dtype=float)
        if values.shape != (3,) or not np.isfinite(values).all():
            return False, ('Z1/Z2/Z3 értékeinek három véges számnak kell lenniük',)
        lower, upper = self.actuator_limits
        errors = tuple(
            f'Z{index}={value:.3f} mm kívül esik a {lower}..{upper} mm határon'
            for index, value in enumerate(values, 1)
            if value < lower or value > upper)
        return not errors, errors

    def _snap_actuator_roundoff(self, values):
        lower, upper = self.actuator_limits
        clipped = np.clip(values, lower, upper)
        return np.where(np.abs(values - clipped) <= _ACTUATOR_ROUNDOFF_MM, clipped, values)

    def _set_state(self, state):
        self.motors[:] = state.actuators
        return self.motors.copy()

    def set_actuators(self, motors):
        return self._set_state(self.forward_kinematics(motors))

    def _tilt_offsets(self, tilt_angle, rotation_angle):
        angle, rotation = float(tilt_angle), float(rotation_angle)
        if not 0.0 <= angle < 90.0 or not math.isfinite(rotation):
            raise ValueError('Felfelé néző asztalsík és véges dőlésirány szükséges.')
        rotation = math.radians(rotation % 360.0)
        down = np.array([math.cos(rotation), math.sin(rotation)])
        return math.tan(math.radians(angle)) * ((self.points - self.points.mean(axis=0)) @ down)

    def set_pose(self, center_z, tilt_angle, rotation_angle):
        return self._set_state(self.inverse_kinematics(center_z, tilt_angle, rotation_angle))

    def set_tilt(self, tilt_angle, rotation_angle):
        """Choose a common actuator shift in range for a manual tilt."""
        offsets = self._tilt_offsets(tilt_angle, rotation_angle)
        lower, upper = self.actuator_limits
        min_shift, max_shift = lower - offsets.min(), upper - offsets.max()
        if min_shift > max_shift + _ACTUATOR_ROUNDOFF_MM:
            raise ValueError('A dőlés nem fér el a Z-aktuátorok tartományában.')
        shift = float(np.clip(-offsets.min(), min_shift, max_shift))
        return self.set_actuators(self._snap_actuator_roundoff(offsets + shift))

    @staticmethod
    def _orientation_from_normal(normal):
        tilt = math.degrees(math.atan2(math.hypot(*normal[:2]), normal[2]))
        rotation = (0.0 if tilt <= 1e-9 else
                    math.degrees(math.atan2(normal[1], normal[0])) % 360.0)
        return tilt, rotation

    def orientation(self):
        return self._orientation_from_normal(self.normal())

    def down_slope_direction(self):
        _, rotation = self.orientation()
        angle = math.radians(rotation)
        return np.array([math.cos(angle), math.sin(angle)])

    def platform_corners(self):
        half_width = self.platform_width / 2.0
        half_depth = self.platform_depth / 2.0
        local = np.array([[-half_width, -half_depth, 0.0],
                          [half_width, -half_depth, 0.0],
                          [half_width, half_depth, 0.0],
                          [-half_width, half_depth, 0.0]])
        return self.local_to_world(local)

    def leg_segments(self):
        """Return the vertical actuators and their in-plane telescope segments."""
        state = self.forward_kinematics()
        carriages = state.slider_joints_world
        bases = np.column_stack((self.points, np.zeros(3)))
        return [*zip(bases, carriages), *zip(carriages, state.platform_joints_world)]

    def local_to_world(self, points):
        return self.build_plate_transform().local_to_world(points)

    def world_to_local(self, points):
        return self.build_plate_transform().world_to_local(points)


# Keep the constructor's optional slider input while exposing a derived property.
TriPointBed.slider_positions = property(TriPointBed._slider_positions)


@dataclass
class InvertedCupHead:
    """XY carriage with a visual inverted-cup tool and two tilt axes."""
    x: float = _WORKSPACE_CENTER_MM
    y: float = _WORKSPACE_CENTER_MM
    z: float = 0.0

    def tool_axis(self):
        """The tool remains vertical; bed orientation is driven by Z1/Z2/Z3."""
        return np.array([0.0, 0.0, 1.0])


def _machine_bed():
    return TriPointBed(points=_MACHINE_CARRIAGE_XY_MM,
                       platform_width=_WORKSPACE_SIZE_MM,
                       platform_depth=_WORKSPACE_SIZE_MM,
                       level_plate_center_xy=(_WORKSPACE_CENTER_MM, _WORKSPACE_CENTER_MM))


@dataclass
class MachineSimulator:
    gantry: CoreXYGantry = field(default_factory=CoreXYGantry)
    bed: TriPointBed = field(default_factory=_machine_bed)
    head: InvertedCupHead = field(default_factory=InvertedCupHead)
    workspace_x: tuple = (0.0, _WORKSPACE_SIZE_MM)
    workspace_y: tuple = (0.0, _WORKSPACE_SIZE_MM)
    # TASK-02.6.1: optional CoreXY beam (None = legacy, no beam model).
    beam: GantryBeam | None = None

    def beam_position(self):
        """Current beam centre line on its travel axis (None without a beam model)."""
        if self.beam is None:
            return None
        return self.beam.position(getattr(self.head, self.beam.travel_axis))

    def set_head_xy(self, x, y):
        self.gantry.set_xy(x, y)
        self.head.x, self.head.y = self.gantry.x, self.gantry.y

    def _snap_workspace_roundoff(self, xy):
        """Keep computed edge targets inside the inclusive XY workspace."""
        clipped = np.clip(xy, (self.workspace_x[0], self.workspace_y[0]),
                          (self.workspace_x[1], self.workspace_y[1]))
        return np.where(np.abs(xy - clipped) <= _WORKSPACE_ROUNDOFF_MM, clipped, xy)

    def build_plate_transform(self, reference_point=None):
        """Return the actuator-derived transform used by all machine geometry."""
        return self.bed.build_plate_transform(reference_point)

    def forward_kinematics(self, motors=None, slider_positions=None):
        """Forward kinematics shared by visualization and collision checks."""
        return self.bed.forward_kinematics(motors, slider_positions)

    def inverse_kinematics(self, center_z, tilt_angle, rotation_angle,
                           slider_positions=None):
        """Solve the rigid radial linkage for a requested height and normal."""
        return self.bed.inverse_kinematics(
            center_z, tilt_angle, rotation_angle, slider_positions)

    def nozzle_position(self):
        return np.array([self.head.x, self.head.y, self.head.z], dtype=float)

    def validate_state(self):
        """Return validity and diagnostic messages for the simulated state."""
        errors = []
        mechanical_valid, mechanical_errors = self.bed.validate_mechanical_state()
        if not mechanical_valid:
            errors.extend(mechanical_errors)
        if not (self.workspace_x[0] <= self.head.x <= self.workspace_x[1]):
            errors.append('A fúvóka X pozíciója munkatéren kívül van')
        if not (self.workspace_y[0] <= self.head.y <= self.workspace_y[1]):
            errors.append('A fúvóka Y pozíciója munkatéren kívül van')
        if self.beam is not None:
            along = getattr(self.head, self.beam.axis)
            if not self.beam.head_allowed(along):
                low, high = self.beam.head_limits
                errors.append(f'A fej {self.beam.axis.upper()} = {along:g} mm a kereszthíd '
                              f'végein túl van ({low:g}…{high:g} mm; lokálisan '
                              f'{self.beam.head_local(along):+g} mm)')
        return not errors, tuple(errors)

    def apply_local_target(self, local_point, normal, nozzle_z=0.0,
                           auto_nozzle_z=False):
        """Solve one local XYZ+normal target in the fixed world frame.

        The local point belongs to the rigid workpiece.  The bed orientation
        comes from ``normal`` and the common actuator offset is then solved so
        the target reaches the requested nozzle Z. With ``auto_nozzle_z`` the
        head Z is shifted to the nearest valid value when the requested Z
        would violate an actuator limit. Any limit violation rolls the
        complete machine state back and raises ``ValueError``.
        """
        local_point = np.asarray(local_point, dtype=float)
        normal = np.asarray(normal, dtype=float)
        if (local_point.shape != (3,) or not np.isfinite(local_point).all()
                or normal.shape != (3,) or not np.isfinite(normal).all()
                or not np.any(normal)):
            raise ValueError('Véges 3D célpont és nemzérus normálvektor szükséges.')
        if normal[2] < 0.0:
            normal = -normal
        tilt, rotation = self.bed._orientation_from_normal(normal)

        offsets = self.bed._tilt_offsets(tilt, rotation)
        radial_center, radial_basis, _ = self.bed._solve_radial_pose(offsets)
        center, basis = self.bed._plate_pose(radial_center, radial_basis)
        probe_world = center + basis @ local_point
        base_motors = offsets + probe_world[2]
        nozzle_z = float(nozzle_z)
        if not math.isfinite(nozzle_z):
            raise ValueError('A fúvóka Z-koordinátája legyen véges.')
        if auto_nozzle_z:
            lower_limit, upper_limit = self.bed.actuator_limits
            lower = float(np.max(base_motors - upper_limit))
            upper = float(np.min(base_motors - lower_limit))
            if lower > upper + _ACTUATOR_ROUNDOFF_MM:
                raise ValueError('A célpont nem fér el a Z-aktuátorok tartományában')
            nozzle_z = min(max(nozzle_z, lower), upper)

        old_motors = self.bed.motors.copy()
        old_gantry = (self.gantry.x, self.gantry.y, self.gantry.a, self.gantry.b)
        old_head = (self.head.x, self.head.y, self.head.z)
        try:
            self.bed.set_actuators(self.bed._snap_actuator_roundoff(base_motors - nozzle_z))
            self.set_head_xy(*self._snap_workspace_roundoff(probe_world[:2]))
            self.head.z = nozzle_z
            valid, errors = self.validate_state()
            if not valid:
                raise ValueError('; '.join(errors))
        except Exception:
            if self.bed.motors.flags.writeable:
                self.bed.motors[:] = old_motors
            self.gantry.x, self.gantry.y, self.gantry.a, self.gantry.b = old_gantry
            self.head.x, self.head.y, self.head.z = old_head
            raise
        return {
            'world_position': self.nozzle_position(),
            'tilt': tilt,
            'rotation': rotation,
            'nozzle_z': nozzle_z,
            'motors': self.bed.motors.copy(),
            'slider_positions': self.bed.slider_positions,
            'mechanical_status': 'NOT_VALIDATED',
            'mechanical_profile_validated': False,
        }

    def snapshot(self):
        tool_axis = self.head.tool_axis()
        valid, validation_errors = self.validate_state()
        try:
            kinematic_state = self.forward_kinematics()
        except ValueError:
            kinematic_state = None
            bed_normal = np.full(3, np.nan)
            tilt_angle = rotation_angle = head_projection_z = float('nan')
            sliders = np.full(3, np.nan)
        else:
            bed_normal = kinematic_state.normal
            tilt_angle = kinematic_state.tilt_deg
            rotation_angle = kinematic_state.rotation_deg
            center = kinematic_state.reference_point_world
            head_projection_z = float(center[2] - np.dot(
                bed_normal[:2], [self.head.x - center[0], self.head.y - center[1]]
            ) / bed_normal[2])
            sliders = kinematic_state.slider_positions
        normal_deviation = math.degrees(math.acos(float(np.clip(
            abs(np.dot(tool_axis, bed_normal)), -1.0, 1.0))))
        angle = math.radians(rotation_angle)
        return {'x': self.head.x, 'y': self.head.y, 'z': self.head.z,
                'nozzle_position': self.nozzle_position(),
                'bed_z': head_projection_z,
                'tilt_angle': tilt_angle,
                'rotation_angle': rotation_angle,
                'yaw_deg': None if kinematic_state is None else kinematic_state.yaw_deg,
                'bed_normal': bed_normal, 'tool_axis': tool_axis,
                'head_projection_z': head_projection_z,
                'bed_down_slope_direction': np.array([math.cos(angle), math.sin(angle)]),
                'head_angle_to_bed': 90.0 - normal_deviation,
                'head_deviation_from_bed_normal': normal_deviation,
                'slider_positions': sliders,
                'mechanical_status': 'NOT_VALIDATED',
                'mechanical_profile_validated': False,
                'kinematic_state': kinematic_state,
                'state_valid': valid,
                'validation_errors': validation_errors,
                'motor_a': self.gantry.a, 'motor_b': self.gantry.b}
