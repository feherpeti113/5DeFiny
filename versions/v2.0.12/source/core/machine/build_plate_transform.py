"""Rigid build-plate transforms shared by kinematics, rendering and collision checks."""
from dataclasses import dataclass
import math

import numpy as np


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
    def from_bed(cls, bed, reference_point=None, motors=None):
        """Use the translation and orientation of the closed radial linkage."""
        radial_center, radial_basis, _ = bed._radial_pose(motors)
        center, basis = bed._plate_pose(radial_center, radial_basis)
        x_axis, y_axis, z_axis = basis.T.copy()
        if reference_point is None:
            reference_point = center
        reference_point = np.asarray(reference_point, dtype=float).copy()
        if reference_point.shape != (3,) or not np.isfinite(reference_point).all():
            raise ValueError('A tárgyasztal referencia-pontja legyen véges 3D pont.')
        tilt = math.degrees(math.atan2(math.hypot(*z_axis[:2]), z_axis[2]))
        rotation = 0.0 if tilt <= 1e-9 else math.degrees(
            math.atan2(z_axis[1], z_axis[0])) % 360.0
        return cls(reference_point, x_axis, y_axis, z_axis, tilt, rotation)

    @property
    def yaw_deg(self):
        """Signed heading of the platform X axis around world Z."""
        return math.degrees(math.atan2(self.x_axis[1], self.x_axis[0]))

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
