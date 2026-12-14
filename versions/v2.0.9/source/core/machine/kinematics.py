"""Small, explicit kinematic model used by the v2.0.9 visual simulator."""
from dataclasses import dataclass, field
import math
import importlib.util
from pathlib import Path
import sys
import numpy as np

try:
    from .build_plate_transform import BuildPlateTransform
except ImportError:  # direct file loading used by root-level optimizer tests
    _transform_path = Path(__file__).with_name('build_plate_transform.py')
    _transform_spec = importlib.util.spec_from_file_location(
        '_fiveaxis_build_plate_transform', _transform_path)
    if _transform_spec is None or _transform_spec.loader is None:
        raise ImportError(f'Nem tölthető be a tárgyasztal-transzformáció: {_transform_path}')
    _transform_module = importlib.util.module_from_spec(_transform_spec)
    sys.modules[_transform_spec.name] = _transform_module
    _transform_spec.loader.exec_module(_transform_module)
    BuildPlateTransform = _transform_module.BuildPlateTransform


def _vector_length(vector):
    """Return a 3D vector length without dispatching to BLAS/LAPACK."""
    vector = np.asarray(vector, dtype=float)
    return math.sqrt(float(np.dot(vector, vector)))


def default_motor_points(radius=100.0, center=(20.0, 20.0)):
    """Place the three Z motors on a 120-degree circle in the XY plane."""
    angles = np.radians((-90.0, 30.0, 150.0))
    cx, cy = center
    return np.column_stack((cx + radius * np.cos(angles),
                            cy + radius * np.sin(angles)))


@dataclass
class CoreXYGantry:
    """CoreXY carriage model; A/B are belt motor coordinates."""
    x: float = 20.0
    y: float = 20.0
    a: float = 0.0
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


@dataclass
class TriPointBed:
    """Rigid platform carried by three independent telescopic Z legs.

    The three motor values describe the attachment-point heights of one
    rigid plane.  The platform is never triangulated as a deformable sheet:
    its corners are reconstructed from one rigid pose and the legs connect
    fixed base points to that pose.
    """
    points: np.ndarray = field(default_factory=default_motor_points)
    motors: np.ndarray = field(default_factory=lambda: np.zeros(3, dtype=float))
    platform_width: float = 40.0
    platform_depth: float = 40.0
    motor_radius: float = 100.0
    actuator_min: float = -20.0
    actuator_max: float = 200.0
    max_tilt: float = 45.0

    @property
    def center_xy(self):
        """The platform center is fixed above the centroid of the Z axes."""
        return self.points.mean(axis=0)

    @property
    def reference_point_world(self):
        """Explicit machine rotation reference, independent of STL bounds."""
        return np.array([
            float(self.center_xy[0]), float(self.center_xy[1]),
            float(self.z_at(*self.center_xy)),
        ])

    def build_plate_transform(self, reference_point=None):
        """Return the shared actuator-derived rigid-plate transform."""
        return BuildPlateTransform.from_bed(self, reference_point)

    def plane(self):
        # Positive actuator values mean extension away from the fixed head,
        # therefore the rigid platform moves down in the world Z direction.
        x0, y0 = self.points[0]
        x1, y1 = self.points[1]
        x2, y2 = self.points[2]
        z0, z1, z2 = -self.motors
        determinant = (x0 * (y1 - y2) + x1 * (y2 - y0)
                       + x2 * (y0 - y1))
        if abs(float(determinant)) <= 1e-12:
            raise ValueError('A Z-aktuátor pontok nem határoznak meg síkot.')
        a = (z0 * (y1 - y2) + z1 * (y2 - y0) + z2 * (y0 - y1)) / determinant
        b = (x0 * (z1 - z2) + x1 * (z2 - z0) + x2 * (z0 - z1)) / determinant
        c = (x0 * (y1 * z2 - y2 * z1)
             + x1 * (y2 * z0 - y0 * z2)
             + x2 * (y0 * z1 - y1 * z0)) / determinant
        return float(a), float(b), float(c)

    def z_at(self, x, y):
        a, b, c = self.plane()
        return a * float(x) + b * float(y) + c

    def normal(self):
        a, b, _ = self.plane()
        vector = np.array([-a, -b, 1.0])
        return vector / _vector_length(vector)

    def validate_actuators(self, motors=None):
        """Validate all three actuator values without changing the bed."""
        values = np.asarray(self.motors if motors is None else motors,
                            dtype=float)
        errors = []
        if values.shape != (3,) or not np.isfinite(values).all():
            return False, ('Z1/Z2/Z3 értékeinek három véges számnak kell lenniük',)
        for index, value in enumerate(values, 1):
            if value < self.actuator_min - 1e-9 or value > self.actuator_max + 1e-9:
                errors.append(
                    f'Z{index}={value:.3f} mm kívül esik a '
                    f'{self.actuator_min}..{self.actuator_max} mm határon')
        return not errors, tuple(errors)

    def set_actuators(self, motors):
        """Atomically set Z1/Z2/Z3 or reject the complete new state."""
        values = np.asarray(motors, dtype=float)
        valid, errors = self.validate_actuators(values)
        if not valid:
            raise ValueError('; '.join(errors))
        self.motors[:] = values
        return self.motors.copy()

    def _tilt_offsets(self, tilt_angle, rotation_angle):
        angle = float(tilt_angle)
        if not 0.0 <= angle <= self.max_tilt:
            raise ValueError(
                f'Asztaldőlés kívül esik a határon: 0..{self.max_tilt}°')
        rotation = float(rotation_angle) % 360.0
        direction = np.array([math.cos(math.radians(rotation)),
                              math.sin(math.radians(rotation))])
        slope = math.tan(math.radians(angle))
        return slope * ((self.points - self.center_xy) @ direction)

    def set_pose(self, center_z, tilt_angle, rotation_angle):
        """Set one rigid bed pose and solve all three actuator positions.

        ``center_z`` is the world-Z position of the platform centroid.  The
        actuator convention remains positive-downward, therefore the solved
        actuator values are the negative world heights at the motor points.
        """
        offsets = self._tilt_offsets(tilt_angle, rotation_angle)
        motors = offsets - float(center_z)
        try:
            return self.set_actuators(motors)
        except ValueError as exc:
            raise ValueError('A célállapot nem érhető el: ' + str(exc)) from exc

    def set_tilt(self, tilt_angle, rotation_angle):
        """Tilt the rigid bed by driving the three Z legs.

        ``rotation_angle`` selects the down-slope direction in the XY plane.
        Positive actuator values move the bed towards negative world Z. Manual
        tilt keeps a convenient common offset, while physical target solving
        may use the configured negative actuator range.
        """
        offsets = self._tilt_offsets(tilt_angle, rotation_angle)
        # Manual tilt keeps a stable common offset for readable controls.
        return self.set_pose(float(offsets.min()), tilt_angle, rotation_angle)

    def orientation(self):
        """Return the current rigid-bed tilt and down-slope direction."""
        a, b, _ = self.plane()
        tilt = math.degrees(math.atan(math.hypot(a, b)))
        if tilt <= 1e-9:
            rotation = 0.0
        else:
            # z(x,y) slopes down in the opposite direction to its gradient.
            rotation = math.degrees(math.atan2(-b, -a)) % 360.0
        return tilt, rotation

    def down_slope_direction(self):
        """Unit XY vector pointing in the direction where the bed goes down."""
        _, rotation = self.orientation()
        angle = math.radians(rotation)
        return np.array([math.cos(angle), math.sin(angle)])

    def platform_corners(self):
        """Return four corners of the rigid platform in world coordinates."""
        center_x, center_y = self.center_xy
        half_width = self.platform_width / 2.0
        half_depth = self.platform_depth / 2.0
        corners = np.array([
            [center_x - half_width, center_y - half_depth],
            [center_x + half_width, center_y - half_depth],
            [center_x + half_width, center_y + half_depth],
            [center_x - half_width, center_y + half_depth],
        ])
        return np.array([[x, y, self.z_at(x, y)] for x, y in corners])

    def leg_segments(self):
        """Return fixed-base and moving-platform endpoints for the three legs."""
        top = np.column_stack((self.points, -self.motors))
        base = np.column_stack((self.points, np.zeros(len(self.points))))
        return list(zip(base, top))

    def local_to_world(self, points):
        """Transform bed-local XYZ points into the fixed world frame."""
        return self.build_plate_transform().local_to_world(points)

    def world_to_local(self, points):
        """Transform fixed-world XYZ points back into the bed-local frame."""
        return self.build_plate_transform().world_to_local(points)


@dataclass
class InvertedCupHead:
    """XY carriage with a visual inverted-cup tool and two tilt axes."""
    x: float = 20.0
    y: float = 20.0
    z: float = 0.0

    def tool_axis(self):
        """The tool remains vertical; bed orientation is driven by Z1/Z2/Z3."""
        return np.array([0.0, 0.0, 1.0])


@dataclass
class MachineSimulator:
    gantry: CoreXYGantry = field(default_factory=CoreXYGantry)
    bed: TriPointBed = field(default_factory=TriPointBed)
    head: InvertedCupHead = field(default_factory=InvertedCupHead)
    workspace_x: tuple = (0.0, 40.0)
    workspace_y: tuple = (0.0, 40.0)

    def set_head_xy(self, x, y):
        self.gantry.set_xy(x, y)
        self.head.x, self.head.y = self.gantry.x, self.gantry.y

    def build_plate_transform(self, reference_point=None):
        """Return the actuator-derived transform used by all machine geometry."""
        return self.bed.build_plate_transform(reference_point)

    def nozzle_position(self):
        return np.array([self.head.x, self.head.y, self.head.z], dtype=float)

    def validate_state(self):
        """Return validity and diagnostic messages for the simulated state."""
        errors = []
        actuators_valid, actuator_errors = self.bed.validate_actuators()
        if not actuators_valid:
            errors.extend(actuator_errors)
        if not (self.workspace_x[0] <= self.head.x <= self.workspace_x[1]):
            errors.append('A fúvóka X pozíciója munkatéren kívül van')
        if not (self.workspace_y[0] <= self.head.y <= self.workspace_y[1]):
            errors.append('A fúvóka Y pozíciója munkatéren kívül van')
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
        normal /= max(_vector_length(normal), 1e-12)
        if normal[2] < 0.0:
            normal *= -1.0
        tilt = float(np.degrees(np.arccos(np.clip(normal[2], -1.0, 1.0))))
        rotation = float(np.degrees(np.arctan2(normal[1], normal[0])) % 360.0)
        old_motors = self.bed.motors.copy()
        old_head = self.nozzle_position()
        try:
            self.bed.set_tilt(tilt, rotation)
            center_z = self.bed.z_at(*self.bed.center_xy)
            probe_world = self.bed.local_to_world(local_point)
            if auto_nozzle_z:
                offsets = self.bed._tilt_offsets(tilt, rotation)
                base_center_z = center_z - float(probe_world[2])
                base_motors = offsets - base_center_z
                lower = float(np.max(base_motors - self.bed.actuator_max))
                upper = float(np.min(base_motors - self.bed.actuator_min))
                if lower > upper + 1e-9:
                    raise ValueError(
                        'A célpont nem fér el a Z-aktuátorok tartományában')
                nozzle_z = min(max(float(nozzle_z), lower), upper)
            nozzle_z = float(nozzle_z)
            desired_center_z = center_z + float(nozzle_z) - float(probe_world[2])
            self.bed.set_pose(desired_center_z, tilt, rotation)
            world = self.bed.local_to_world(local_point)
            self.set_head_xy(float(world[0]), float(world[1]))
            self.head.z = float(nozzle_z)
            valid, errors = self.validate_state()
            if not valid:
                raise ValueError('; '.join(errors))
        except (ValueError, FloatingPointError):
            self.bed.motors[:] = old_motors
            self.set_head_xy(old_head[0], old_head[1])
            self.head.z = old_head[2]
            raise
        return {
            'world_position': self.nozzle_position(),
            'tilt': tilt,
            'rotation': rotation,
            'nozzle_z': nozzle_z,
            'motors': self.bed.motors.copy(),
        }

    def snapshot(self):
        bed_normal = self.bed.normal()
        tool_axis = self.head.tool_axis()
        tilt_angle, rotation_angle = self.bed.orientation()
        head_projection_z = self.bed.z_at(self.head.x, self.head.y)
        normal_deviation = math.degrees(math.acos(float(np.clip(
            abs(np.dot(tool_axis, bed_normal)), -1.0, 1.0))))
        # Angle between a line and a plane: 0° means parallel to the table,
        # 90° means perpendicular to it.  This is the CAM-facing value.
        angle_to_bed = 90.0 - normal_deviation
        valid, validation_errors = self.validate_state()
        return {'x': self.head.x, 'y': self.head.y, 'z': self.head.z,
                'nozzle_position': self.nozzle_position(),
                'bed_z': self.bed.z_at(self.head.x, self.head.y),
                'tilt_angle': tilt_angle,
                'rotation_angle': rotation_angle,
                'bed_normal': bed_normal, 'tool_axis': tool_axis,
                'head_projection_z': head_projection_z,
                'bed_down_slope_direction': self.bed.down_slope_direction(),
                'head_angle_to_bed': angle_to_bed,
                'head_deviation_from_bed_normal': normal_deviation,
                'state_valid': valid,
                'validation_errors': validation_errors,
                'motor_a': self.gantry.a, 'motor_b': self.gantry.b}
