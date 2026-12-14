"""Rigid build-plate transforms shared by kinematics, rendering and collision checks."""
from dataclasses import dataclass
import math

import numpy as np


def _length(vector):
    vector = np.asarray(vector, dtype=float)
    return math.sqrt(float(np.dot(vector, vector)))


@dataclass(frozen=True)
class BuildPlateTransform:
    """World transform of the rigid plate around an explicit machine point.

    The reference point belongs to the machine plate. It is intentionally
    independent from any STL bounding-box center. Local geometry attached to
    the plate, including paths and deposited material, uses this transform.
    """

    reference_point: np.ndarray
    x_axis: np.ndarray
    y_axis: np.ndarray
    z_axis: np.ndarray
    tilt_deg: float
    rotation_deg: float

    @classmethod
    def from_bed(cls, bed, reference_point=None):
        """Build a transform directly from the current actuator-derived plane."""
        a, b, _ = bed.plane()
        z_axis = np.array([-a, -b, 1.0], dtype=float)
        z_axis /= _length(z_axis)
        x_axis = np.array([1.0, 0.0, a], dtype=float)
        x_axis /= _length(x_axis)
        y_axis = np.cross(z_axis, x_axis)
        y_axis /= _length(y_axis)
        if reference_point is None:
            reference_point = np.array([
                float(bed.center_xy[0]),
                float(bed.center_xy[1]),
                float(bed.z_at(*bed.center_xy)),
            ])
        reference_point = np.asarray(reference_point, dtype=float).copy()
        if reference_point.shape != (3,) or not np.isfinite(reference_point).all():
            raise ValueError('A tárgyasztal referencia-pontja legyen véges 3D pont.')
        tilt = math.degrees(math.atan(math.hypot(a, b)))
        rotation = 0.0 if tilt <= 1e-9 else math.degrees(
            math.atan2(-b, -a)) % 360.0
        return cls(reference_point, x_axis, y_axis, z_axis, tilt, rotation)

    @property
    def matrix(self):
        """Return a homogeneous local-to-world transform matrix."""
        matrix = np.eye(4, dtype=float)
        matrix[:3, :3] = np.column_stack((self.x_axis, self.y_axis, self.z_axis))
        matrix[:3, 3] = self.reference_point
        return matrix

    def local_to_world(self, points):
        local = np.asarray(points, dtype=float)
        scalar = local.ndim == 1
        local = np.atleast_2d(local)
        basis = np.column_stack((self.x_axis, self.y_axis, self.z_axis))
        world = self.reference_point + local @ basis.T
        return world[0] if scalar else world

    def world_to_local(self, points):
        world = np.asarray(points, dtype=float)
        scalar = world.ndim == 1
        world = np.atleast_2d(world)
        basis = np.column_stack((self.x_axis, self.y_axis, self.z_axis))
        local = (world - self.reference_point) @ basis
        return local[0] if scalar else local

    def transform_mesh(self, mesh):
        """Return a transformed mesh copy without mutating the source mesh."""
        transformed = mesh.copy()
        transformed.vertices = self.local_to_world(mesh.vertices)
        return transformed
