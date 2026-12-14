"""Rigid pose of three coplanar, body-fixed radial axes."""

import numpy as np


_GEOMETRY_EPSILON = 128 * np.finfo(float).eps


def _cross_2d(first, second):
    return first[0] * second[1] - first[1] * second[0]


def _perpendicular(vector):
    return np.array([-vector[1], vector[0]])


def solve_radial_pose(carriage_joints, directions):
    """Return the common origin, body basis and positive radial coordinates.

    Each fixed world joint lies on its corresponding unit ray, expressed in
    body XY coordinates. The rays enclose the origin, and the body Z axis
    points toward positive world Z.
    """
    joints = np.asarray(carriage_joints, dtype=float)
    rays = np.asarray(directions, dtype=float)
    if joints.shape != (3, 3) or not np.isfinite(joints).all():
        raise ValueError('Három véges Z-kocsicsukló szükséges.')
    if (rays.shape != (3, 2) or not np.isfinite(rays).all()
            or not np.allclose(np.linalg.norm(rays, axis=1), 1.0,
                               rtol=0.0, atol=_GEOMETRY_EPSILON)):
        raise ValueError('Három véges radiális egységvektor szükséges.')

    crosses = np.array([_cross_2d(rays[0], rays[1]),
                        _cross_2d(rays[1], rays[2]),
                        _cross_2d(rays[2], rays[0])])
    if not (np.all(crosses > _GEOMETRY_EPSILON)
            or np.all(crosses < -_GEOMETRY_EPSILON)):
        raise ValueError('A radiális tengelyeknek körül kell fogniuk az asztal középpontját.')

    edges = joints[1:] - joints[0]
    scale = float(np.max(np.linalg.norm(edges, axis=1)))
    if not np.isfinite(scale) or scale == 0.0:
        raise ValueError('A Z-kocsicsuklók nem határoznak meg asztalsíkot.')
    first, second = edges / scale
    normal = np.cross(first, second)
    if abs(normal[2]) <= _GEOMETRY_EPSILON:
        raise ValueError('A Z-kocsicsuklók nem határoznak meg felfelé néző asztalsíkot.')
    normal *= np.sign(normal[2]) / np.linalg.norm(normal)
    x_axis = first / np.linalg.norm(first)
    y_axis = np.cross(normal, x_axis)
    plane_basis = np.column_stack((x_axis, y_axis))
    planar_edges = np.stack((first, second)) @ plane_basis

    # For chord P0--Pi, the prescribed signed angle places the origin on
    # the circle centered at (chord + cot(angle) * perpendicular(chord))/2.
    # The circles already meet at P0. Subtract their equations to find the
    # direction of the second intersection, then solve for its distance.
    cotangents = (np.dot(rays[0], rays[1]) / crosses[0],
                  -np.dot(rays[0], rays[2]) / crosses[2])
    twice_centers = np.array([edge + cotangent * _perpendicular(edge)
                              for edge, cotangent in zip(planar_edges, cotangents)])
    intersection_axis = _perpendicular(twice_centers[1] - twice_centers[0])
    intersection_length = np.linalg.norm(intersection_axis)
    if intersection_length <= _GEOMETRY_EPSILON * np.max(np.linalg.norm(twice_centers, axis=1)):
        raise ValueError('A radiális tengelyek közös origója nem határozható meg egyértelműen.')
    intersection_axis /= intersection_length
    planar_center = np.dot(twice_centers[0], intersection_axis) * intersection_axis

    relative_joints = np.vstack((np.zeros(2), planar_edges)) - planar_center
    radii = np.linalg.norm(relative_joints, axis=1)
    if np.any(radii <= _GEOMETRY_EPSILON):
        raise ValueError('A radiális teleszkóp eléri az origót vagy irányt vált.')
    first_direction = relative_joints[0] / radii[0]
    cosine = np.dot(rays[0], first_direction)
    sine = _cross_2d(rays[0], first_direction)
    rotation = np.array([[cosine, -sine], [sine, cosine]])
    if not np.allclose(relative_joints, radii[:, None] * (rays @ rotation.T),
                       rtol=0.0, atol=_GEOMETRY_EPSILON):
        raise ValueError('A Z-kocsicsuklók nem érhetők el a radiális teleszkóptengelyeken.')

    center = joints[0] + scale * (plane_basis @ planar_center)
    basis = np.column_stack((plane_basis @ rotation, normal))
    return center, basis, scale * radii
