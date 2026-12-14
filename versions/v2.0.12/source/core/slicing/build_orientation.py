"""Automatic build orientation: which side of a model should lie on the bed.

Opt-in; nothing calls it unless asked. The mesh it is given is never changed: the result is a
transform (a rotation, then a move that puts the model on the middle of the bed), and
``BuildOrientation.oriented`` applies it to a copy.

Independent of the tilt of the machine: the model is turned before slicing, as if by hand, so
any rotation up to 180° is allowed. The machine only gives the size of its build volume
(``build_volume``).

How a side is chosen (``find_orientation``)
-------------------------------------------
1. Flat directions: normals that a large area of the surface shares. Only surface that can lie
   on the bed counts, i.e. nothing of the model is further out in that direction.
2. Candidates: these directions, the model as it is, and the other axis directions.
3. Every candidate gets its contact area: downward faces whose corners are all within
   ``contact_tolerance_mm`` of the lowest point. Holes and parts above the bed have no such
   face, so they do not count. The model as it is and the best ``max_candidates`` others are
   examined further:
   * first layer: the section at half a layer height, holes excluded, and the part of it that
     a line of ``line_width_mm`` can print;
   * stability: where the centre of mass is above the convex hull of the contact;
   * build volume: the model may also be turned about the vertical axis to fit in;
   * support: surface that overhangs by more than ``support_angle_deg`` from the vertical.
4. A candidate is refused if it does not fit, touches the bed too little, its first layer has
   open contours instead of the contact or cannot be printed, or its centre of mass is not
   above the contact.
5. The usable contact is the smaller of contact area and printable first layer. The largest
   wins, but an orientation whose support would fill more than ``max_support_ratio`` of the
   box around the model only if there is no other. Values within ``equal_ratio`` count as
   equal; then the least support, the lowest model and the smallest rotation decide.

The support volume is an upper bound (columns down to the bed), good for comparing the
orientations of one model. Nothing here says that a part can be manufactured.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field

import numpy as np

from core import mesh_identity
from . import geometry_knowledge as gk
from . import reference_layer_sequence as rls
from . import reference_plane_slicing as rps

VERSION = 'BUILD_ORIENTATION_V1'
TASK = 'SLICE-TRIAL-01'
POLICY_KIND = 'BUILD_ORIENTATION_POLICY'
SELECTED, NOT_SELECTED, NOT_ELIGIBLE = 'SELECTED', 'NOT_SELECTED', 'NOT_ELIGIBLE'
NO_ELIGIBLE = 'NO_ELIGIBLE_ORIENTATION'
OUT_OF_VOLUME, SMALL_CONTACT, OPEN_FIRST_LAYER, NO_FIRST_LAYER, UNSTABLE = (
    'OUT_OF_BUILD_VOLUME', 'CONTACT_TOO_SMALL', 'FIRST_LAYER_NOT_CLOSED',
    'FIRST_LAYER_NOT_PRINTABLE', 'UNSTABLE')
ORIGINAL, FLAT, AXIS = 'ORIGINAL', 'FLAT_SURFACE', 'AXIS'

RULE = {
    'rule': VERSION, 'level': 'model', 'action': 'SELECT_ORIENTATION',
    'defect': 'none: a model may be given in an orientation that prints badly',
    'detection': 'planar surface directions on the outside of the model, the original and the '
                 'axis orientations; contact area, printable first layer, centre of mass, '
                 'build volume and overhang of each',
    'accept_if': ['largest usable contact = min(contact area, printable first layer)',
                  'above max_support_ratio only if there is no other',
                  'equal within equal_ratio: least support, lowest, smallest rotation'],
    'reject_if': [OUT_OF_VOLUME, SMALL_CONTACT, OPEN_FIRST_LAYER, NO_FIRST_LAYER, UNSTABLE],
    'tolerance': 'contact_tolerance_mm, normal_tolerance_deg (parameter set)',
    'deviation_bound_mm': '0 (rigid motion; the source file is not changed)',
    'topology': 'unchanged'}


def knowledge_records():
    return [json.loads(json.dumps(RULE))]


@dataclass(frozen=True)
class OrientationPolicy:
    layer_height_mm: float = 0.2
    line_width_mm: float = 0.4
    contact_tolerance_mm: float = 0.05
    normal_tolerance_deg: float = 1.0       # two directions closer than this are one candidate
    min_contact_mm2: float = 10.0
    support_angle_deg: float = 45.0
    max_support_ratio: float = 0.5          # support / box around the model
    equal_ratio: float = 0.95
    max_directions: int = 300               # flat directions whose contact is computed
    max_candidates: int = 12                # examined further, besides the original

    def __post_init__(self):
        for name in ('layer_height_mm', 'line_width_mm', 'contact_tolerance_mm',
                     'normal_tolerance_deg', 'min_contact_mm2', 'max_support_ratio'):
            if not (math.isfinite(getattr(self, name)) and getattr(self, name) > 0):
                raise ValueError(f'{name}: véges pozitív szám kell')
        if not 0 < self.support_angle_deg < 90:
            raise ValueError('support_angle_deg: 0 és 90 között')
        if not 0 < self.equal_ratio <= 1:
            raise ValueError('equal_ratio: 0 és 1 között')
        if self.max_directions < 1 or self.max_candidates < 1:
            raise ValueError('legalább egy irány és egy jelölt kell')

    def to_json(self):
        return {'version': VERSION, **asdict(self)}

    def sha256(self):
        return gk.parameters_sha256(self.to_json())


def build_volume(profile):
    """(x, y, z) size in mm of what can be printed on the level bed of a machine profile: the
    part of the plate the head reaches on both sides of its middle, and the travel of the bed.
    The tilt limit of the machine is not used."""
    machine, bed = profile.machine, profile.machine.bed
    size = []
    for middle, width, (low, high) in zip(
            bed.center_xy, (bed.platform_width, bed.platform_depth),
            (machine.workspace_x, machine.workspace_y)):
        size.append(float(2.0 * min(width / 2.0, middle - low, high - middle)))
    return (*size, float(bed.actuator_limits[1] - bed.plate_top_above_joints_mm))


def rotation_to_bed(down):
    """The shortest rotation that turns the direction ``down`` of the model to (0, 0, −1)."""
    d = np.asarray(down, dtype=float)
    d = d / np.linalg.norm(d)
    cosine = -d[2]
    if cosine > 1.0 - 1e-14:
        return np.eye(3)
    if cosine < -1.0 + 1e-14:
        return np.diag([1.0, -1.0, -1.0])
    axis = np.cross(d, (0.0, 0.0, -1.0))
    k = np.array([[0.0, -axis[2], axis[1]], [axis[2], 0.0, -axis[0]], [-axis[1], axis[0], 0.0]])
    r = np.eye(3) + k + k @ k / (1.0 + cosine)
    whole = np.round(r)
    return (whole if np.abs(r - whole).max() < 1e-12 else r) + 0.0


# ------------------------------------------------------------------ the surface
class _Surface:
    """What the orientations of one mesh have in common."""

    def __init__(self, mesh):
        self.md = mesh if isinstance(mesh, rps.MeshData) else rps.prepare_mesh(mesh)
        v, f = self.md.vertices, self.md.faces
        self.vertices, self.faces = v, f
        a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
        cross = np.cross(b - a, c - a)
        double = np.linalg.norm(cross, axis=1)
        self.area = double / 2.0
        self.normal = cross / np.where(double > 0, double, 1.0)[:, None]
        self.centroid = (a + b + c) / 3.0
        total = float(self.area.sum())
        # A closed surface has no net area vector; only then does it enclose a volume.
        closed = np.linalg.norm(cross.sum(axis=0)) / 2.0 <= 1e-6 * total
        origin = v.mean(axis=0)
        six = np.einsum('ij,ij->i', a - origin, np.cross(b - origin, c - origin))
        volume = float(six.sum()) / 6.0
        if closed and abs(volume) > 1e-9 * total * self.md.diagonal:
            if volume < 0:                                  # inside out
                self.normal = -self.normal
            weight, points, self.mass_source = six, (a + b + c + origin) / 4.0, 'VOLUME'
            self.volume_mm3 = abs(volume)
        else:
            weight, points, self.mass_source = self.area, self.centroid, 'SURFACE'
            self.volume_mm3 = None
        self.centre_of_mass = (weight[:, None] * points).sum(axis=0) / weight.sum()

    def outermost(self, policy):
        """Faces that may lie on the bed: in the direction of the face nothing is much further
        out. (An estimate that may keep too many, but loses none.)"""
        count = 1024                                        # Fibonacci sphere
        k = np.arange(count) + 0.5
        z = 1.0 - 2.0 * k / count
        phi = k * math.pi * (3.0 - math.sqrt(5.0))
        radius = np.sqrt(1.0 - z * z)
        sphere = np.column_stack((radius * np.cos(phi), radius * np.sin(phi), z))
        extreme = np.unique(np.concatenate([np.argmax(self.vertices @ sphere[s:s + 32].T, axis=0)
                                            for s in range(0, count, 32)]))
        points = self.vertices[extreme].T
        slack = (policy.contact_tolerance_mm
                 + math.sin(math.radians(policy.normal_tolerance_deg)) * self.md.diagonal)
        own = np.einsum('ij,ij->i', self.normal, self.centroid)
        keep = np.zeros(len(self.faces), dtype=bool)
        for s in range(0, len(keep), 16384):
            part = slice(s, s + 16384)
            keep[part] = (self.normal[part] @ points).max(axis=1) <= own[part] + slack
        return keep & (self.area > 0)

    def flat_directions(self, policy):
        """Directions (unit vectors) that a large outer area faces, the largest first."""
        faces = np.flatnonzero(self.outermost(policy))
        if not len(faces):
            return np.zeros((0, 3))
        normal, area = self.normal[faces], self.area[faces]
        cells = np.round(normal, 4) + 0.0                   # about 0.006°
        order = np.lexsort(cells.T)
        begins = np.r_[True, (np.diff(cells[order], axis=0) != 0).any(axis=1)]
        cell = np.cumsum(begins) - 1
        size = np.bincount(cell, weights=area[order])
        mean = np.column_stack([np.bincount(cell, weights=area[order] * normal[order, i])
                                for i in range(3)])
        mean /= np.linalg.norm(mean, axis=1)[:, None]
        limit = math.cos(math.radians(policy.normal_tolerance_deg))
        chosen = np.zeros((0, 3))
        for i in np.argsort(-size, kind='stable')[:20 * policy.max_directions]:
            if len(chosen) >= policy.max_directions:
                break
            if not len(chosen) or (chosen @ mean[i]).max() < limit:
                near = (normal @ mean[i]) > 1.0 - 1e-7      # the same cell and its neighbours
                d = (area[near, None] * normal[near]).sum(axis=0)
                chosen = np.vstack((chosen, d / np.linalg.norm(d)))
        return chosen

    def planar_regions(self, directions, policy, limit=20):
        """The largest flat regions of these directions: faces of one plane. ``outermost``: the
        model can be laid on it; otherwise ``protrusion_mm`` of the model is beyond it."""
        regions = []
        for d in directions:
            flat = np.flatnonzero(self.normal @ d > 1.0 - 1e-6)
            if not len(flat):
                continue
            offset = self.centroid[flat] @ d
            order = np.argsort(offset, kind='stable')
            steps = np.diff(offset[order]) > policy.contact_tolerance_mm
            plane = np.r_[0, np.cumsum(steps)]
            far = float((self.vertices @ d).max())
            for k, size in enumerate(np.bincount(plane, weights=self.area[flat[order]])):
                if size >= policy.min_contact_mm2:
                    out = far - float(offset[order][plane == k].max())
                    regions.append({'normal': d.tolist(), 'area_mm2': float(size),
                                    'protrusion_mm': max(0.0, out),
                                    'outermost': out <= policy.contact_tolerance_mm})
        regions.sort(key=lambda r: -r['area_mm2'])
        return regions[:limit], len(regions)

    def contact(self, down, policy):
        """(faces that touch the bed when ``down`` points to it, their area)."""
        height = self.vertices @ down
        near = height >= height.max() - policy.contact_tolerance_mm
        touching = np.flatnonzero(near[self.faces].all(axis=1))
        facing = self.normal[touching] @ down
        touching, facing = touching[facing > 0.5], facing[facing > 0.5]
        return touching, float((self.area[touching] * facing).sum())


    def roles(self, rotation, policy):
        """(faces that touch the bed, True for every face that needs support)."""
        touching, _ = self.contact(-rotation[2], policy)
        over = self.normal @ rotation[2] < -math.cos(math.radians(policy.support_angle_deg))
        over[touching] = False
        return touching, over


# ------------------------------------------------------------------ one candidate
def _printable_share(rings, width):
    """Share of the even-odd region of closed rings that a line of this width can fill without
    leaving it: what discs of the width inside the region cover, on a grid of a quarter line."""
    points = np.vstack(rings)
    low, size = points.min(axis=0), np.ptp(points, axis=0)
    pixel = max(width / 4.0, float(size.max()) / 4000.0)
    rows, columns = (int(n) + 10 for n in size[::-1] / pixel)
    start = np.vstack(rings) - low
    end = np.vstack([np.roll(r, -1, axis=0) for r in rings]) - low
    start, end = start / pixel + 4.0, end / pixel + 4.0
    # Edge by edge, the pixel rows it crosses and the first pixel centre right of it.
    first = np.ceil(np.minimum(start[:, 1], end[:, 1]) - 0.5).astype(int)
    count = np.ceil(np.maximum(start[:, 1], end[:, 1]) - 0.5).astype(int) - first
    edge = np.repeat(np.arange(len(start)), count)
    row = first[edge] + np.arange(len(edge)) - np.repeat(np.cumsum(count) - count, count)
    a, b = start[edge], end[edge]
    x = a[:, 0] + (row + 0.5 - a[:, 1]) / (b[:, 1] - a[:, 1]) * (b[:, 0] - a[:, 0])
    column = np.ceil(x - 0.5).astype(int)
    toggles = np.bincount(row * columns + column, minlength=rows * columns) % 2 == 1
    inside = np.logical_xor.accumulate(toggles.reshape(rows, columns), axis=1)
    if not inside.any():
        return 0.0
    across = max(1, round(width / pixel))
    disc = [(i, j) for i in range(across) for j in range(across)
            if across < 4 or not {i, j} <= {0, across - 1}]
    core = np.ones((rows - across, columns - across), dtype=bool)
    for i, j in disc:
        core &= inside[i:i + core.shape[0], j:j + core.shape[1]]
    filled = np.zeros_like(inside)
    for i, j in disc:
        filled[i:i + core.shape[0], j:j + core.shape[1]] |= core
    return float(np.count_nonzero(filled) / np.count_nonzero(inside))


def _first_layer(surface, rotation, bottom, policy):
    """Section of the model at half a layer height above the bed."""
    level = bottom + policy.layer_height_mm / 2.0
    up = rotation[2]
    plane = rps.ReferencePlane(1, 0.0, level, tuple(up * level), tuple(up),
                               tuple(rotation[0]), tuple(rotation[1]))
    section = rps.slice_mesh(surface.md, plane)
    closed = [c for c in section.contours if c.closed]
    sign = [1.0 if c.nesting_depth % 2 == 0 else -1.0 for c in closed]
    area = max(0.0, sum(s * abs(c.area_mm2) for s, c in zip(sign, closed)))
    share = _printable_share([c.points_2d for c in closed], policy.line_width_mm) if closed else 0.0
    return {'section_mm2': area, 'printable_mm2': share * area, 'coverage': share,
            'islands': sum(s > 0 for s in sign), 'holes': sum(s < 0 for s in sign),
            'open_chains': section.open_chains, 'status': section.status}


def _stability(surface, rotation, bottom, touching):
    """How far inside the convex hull of the contact the centre of mass is (negative: outside)
    and the angle by which the model would have to be tipped to fall over."""
    centre = rotation @ surface.centre_of_mass
    height = float(centre[2] - bottom)
    points = surface.vertices[np.unique(surface.faces[touching])] @ rotation[:2].T
    margin = None
    if len(points) >= 3:
        hull = points[rls._hull_indices(points)]
        middle = hull.mean(axis=0)
        hull = hull[np.argsort(np.arctan2(*(hull - middle).T[::-1]), kind='stable')]
        edge = np.roll(hull, -1, axis=0) - hull
        length = np.linalg.norm(edge, axis=1)
        edge, start = edge[length > 0], hull[length > 0]
        if len(edge) >= 3:
            to = centre[:2] - start
            margin = float(((edge[:, 0] * to[:, 1] - edge[:, 1] * to[:, 0])
                            / length[length > 0]).min())
    return {'margin_mm': margin, 'centre_of_mass_height_mm': height,
            'tip_angle_deg': None if margin is None else math.degrees(
                math.atan2(margin, max(height, 1e-9)))}


def _yaw(xy, volume):
    """Turn about the vertical axis that fits the model in: 0 if it fits as it is or not at all."""
    def excess(points):
        return max(np.ptp(points[:, 0]) - volume[0], np.ptp(points[:, 1]) - volume[1])
    if excess(xy) <= 0:
        return 0
    hull = xy[rls._hull_indices(xy)]
    turns = []
    for angle in range(90):
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        turns.append((excess(hull @ np.array([[c, s], [-s, c]])), angle))
    smallest, angle = min(turns)
    return angle if smallest <= 0 else 0


def _place(surface, down, volume):
    """(rotation, yaw, lowest, highest corner, True if it fits in) with this direction down."""
    rotation = rotation_to_bed(down)
    turned = surface.vertices @ rotation.T
    yaw = _yaw(turned[:, :2], volume)
    if yaw:
        c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        rotation = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]) @ rotation
        turned = surface.vertices @ rotation.T
    low, high = turned.min(axis=0), turned.max(axis=0)
    return rotation, yaw, low, high, bool((high - low <= np.array(volume) + 1e-6).all())


def _may_be_good(surface, down, volume, policy):
    """Quick look at a direction: the model fits in and stands on this side."""
    rotation, _, low, _, fits = _place(surface, down, volume)
    if not fits:
        return False
    touching, _ = surface.contact(-rotation[2], policy)
    margin = _stability(surface, rotation, low[2], touching)['margin_mm']
    return margin is not None and margin > 0


def _candidate(surface, down, source, volume, policy):
    rotation, yaw, low, high, fits = _place(surface, down, volume)
    _, area = surface.contact(-rotation[2], policy)
    move = np.array([-(low[0] + high[0]) / 2.0, -(low[1] + high[1]) / 2.0, -low[2]])
    touching, over = surface.roles(rotation, policy)
    stability = _stability(surface, rotation, low[2], touching)
    height = surface.centroid[over] @ rotation[2] - low[2]
    flat = surface.area[over] * -(surface.normal[over] @ rotation[2])
    size = (high - low).tolist()
    reasons = []
    if not fits:
        reasons.append(OUT_OF_VOLUME)
    if area < policy.min_contact_mm2:
        reasons.append(SMALL_CONTACT)
    if stability['margin_mm'] is None or stability['margin_mm'] <= 0:
        reasons.append(UNSTABLE)
    first = _first_layer(surface, rotation, low[2], policy)
    if first['open_chains'] and first['printable_mm2'] < policy.equal_ratio * area:
        reasons.append(OPEN_FIRST_LAYER)
    elif first['printable_mm2'] < policy.min_contact_mm2:
        reasons.append(NO_FIRST_LAYER)
    support = float((flat * height).sum())
    angle = math.degrees(math.acos(min(1.0, max(-1.0, (np.trace(rotation) - 1.0) / 2.0))))
    matrix = np.eye(4)
    matrix[:3, :3], matrix[:3, 3] = rotation, move
    return {'source': source, 'down': (-rotation[2] + 0.0).tolist(),
            'rotation_deg': angle, 'yaw_deg': yaw, 'matrix': (matrix + 0.0).tolist(),
            'size_mm': size, 'contact_mm2': area, 'first_layer': first,
            'usable_contact_mm2': min(area, first['printable_mm2']),
            'stability': stability,
            'support': {'overhang_mm2': float(surface.area[over].sum()),
                        'volume_upper_mm3': support,
                        'share_of_box': support / float(np.prod(size))},
            'reasons': reasons}


def _choose(eligible, policy):
    def keep(pool, value, slack):
        limit = min(map(value, pool)) / policy.equal_ratio + slack
        return [c for c in pool if value(c) <= limit]
    pool = [c for c in eligible
            if c['support']['share_of_box'] <= policy.max_support_ratio] or eligible
    most = max(c['usable_contact_mm2'] for c in pool)
    pool = [c for c in pool if c['usable_contact_mm2'] >= policy.equal_ratio * most]
    box = float(np.prod(pool[0]['size_mm']))
    pool = keep(pool, lambda c: c['support']['volume_upper_mm3'], 1e-3 * box)
    pool = keep(pool, lambda c: c['size_mm'][2], policy.layer_height_mm)
    return min(pool, key=lambda c: (round(c['rotation_deg'], 3), c['id']))


# ------------------------------------------------------------------ the result
@dataclass
class BuildOrientation:
    record: dict
    selected: dict                          # the candidate to use
    original: dict                          # the model as it is
    surface: _Surface = field(repr=False, default=None)
    policy: OrientationPolicy = OrientationPolicy()

    @property
    def matrix(self):
        return np.array(self.selected['matrix'])

    @property
    def changed(self):
        """The model is turned, not only moved."""
        return self.record['turned']

    def oriented(self, mesh, candidate=None):
        """A turned and centred copy of ``mesh`` (MeshData or trimesh), standing on z = 0."""
        matrix = np.array((candidate or self.selected)['matrix'])
        vertices = np.asarray(mesh.vertices) @ matrix[:3, :3].T + matrix[:3, 3] + 0.0
        vertices[:, 2] -= vertices[:, 2].min()
        if isinstance(mesh, rps.MeshData):
            return rps.MeshData(vertices, mesh.faces)
        import trimesh
        return trimesh.Trimesh(vertices, np.array(mesh.faces), process=False)


def find_orientation(mesh, volume, policy=None):
    """Choose the side a mesh should lie on. ``volume``: ``build_volume`` of the machine, or any
    (x, y, z) in mm. If no candidate is eligible, the model stays as it is
    (``record['status'] == NO_ELIGIBLE``)."""
    policy = OrientationPolicy() if policy is None else policy
    volume = tuple(float(v) for v in volume)
    if len(volume) != 3 or not all(math.isfinite(v) and v > 0 for v in volume):
        raise ValueError('a munkatér három pozitív méret')
    surface = _Surface(mesh)
    flat = surface.flat_directions(policy)
    limit = math.cos(math.radians(policy.normal_tolerance_deg))
    directions, sources = [np.array([0.0, 0.0, -1.0])], [ORIGINAL]
    axes = [s * np.eye(3)[i] for i in range(3) for s in (-1.0, 1.0)]
    for d, source in [(d, FLAT) for d in flat] + [(a, AXIS) for a in axes]:
        # As it is = exactly as it is; a better flat side 0.5° away is a candidate of its own.
        near = directions[1:] if source == FLAT else directions
        if not near or (np.array(near) @ d).max() < limit:
            directions.append(d)
            sources.append(source)
    if len(directions) > 1 and directions[1] @ directions[0] > 1.0 - 1e-14:
        del directions[1], sources[1]
    contact = [surface.contact(d, policy)[1] for d in directions]
    others = sorted(range(1, len(directions)), key=lambda i: (-contact[i], i))
    examined = [_candidate(surface, directions[i], sources[i], volume, policy)
                for i in [0, *others[:policy.max_candidates]]]
    if all(c['reasons'] for c in examined):
        # The largest sides are all refused: a smaller one may still be good.
        smaller = [i for i in others[policy.max_candidates:]
                   if contact[i] >= policy.min_contact_mm2
                   and _may_be_good(surface, directions[i], volume, policy)]
        for i in smaller[:policy.max_candidates]:
            examined.append(_candidate(surface, directions[i], sources[i], volume, policy))
            if not examined[-1]['reasons']:
                break
    for k, c in enumerate(examined):
        c['id'] = f'C{k:02d}'
    eligible = [c for c in examined if not c['reasons']]
    selected = _choose(eligible, policy) if eligible else examined[0]
    for c in examined:
        c['outcome'] = (NOT_ELIGIBLE if c['reasons'] else
                        SELECTED if c is selected else NOT_SELECTED)
    regions, count = surface.planar_regions(flat, policy)
    record = {'version': VERSION, 'status': SELECTED if eligible else NO_ELIGIBLE,
              'selected': selected['id'], 'turned': selected['rotation_deg'] > 0.0,
              'policy': policy.to_json(), 'policy_sha256': policy.sha256(),
              'build_volume_mm': list(volume), 'faces': len(surface.faces),
              'centre_of_mass': surface.centre_of_mass.tolist(),
              'centre_of_mass_source': surface.mass_source, 'volume_mm3': surface.volume_mm3,
              'planar_regions': regions, 'planar_region_count': count,
              'directions_considered': len(directions), 'candidates': examined,
              'physical_status': gk.PHYSICAL_STATUS}
    return BuildOrientation(record, selected, examined[0], surface, policy)


# ------------------------------------------------------------------ geometry knowledge
def observations(orientation, mesh, *, model=None, file_sha256=None):
    """One observation per examined candidate, and one for the model if none was eligible."""
    record = orientation.record
    base = {'rule_id': VERSION, 'model': model, 'model_file_sha256': file_sha256,
            'original_geometry_sha256': mesh_identity.geometry_sha256(mesh),
            'policy_sha256': record['policy_sha256']}
    common = {k: record[k] for k in ('build_volume_mm', 'centre_of_mass', 'volume_mm3',
                                     'centre_of_mass_source')}
    after = mesh_identity.geometry_sha256(orientation.oriented(mesh))
    out = []
    for c in record['candidates']:
        prepared = after if c['id'] == record['selected'] else None
        out.append(dict(base, outcome=c['outcome'], prepared_geometry_sha256=prepared,
                        evidence={'kind': 'build_orientation', **common, **{
                            k: v for k, v in c.items() if k != 'outcome'}}))
    if record['status'] == NO_ELIGIBLE:
        out.append(dict(base, outcome=NO_ELIGIBLE, prepared_geometry_sha256=after,
                        evidence={'kind': 'build_orientation_model', **common,
                                  'candidates': len(record['candidates'])}))
    return out


def collect(store, orientation, mesh, *, source_ref, task=TASK, tool=None, code=None, model=None,
            file_sha256=None):
    """Add the candidates of one model to a ``GeometryKnowledgeStore``, all or nothing."""
    items = observations(orientation, mesh, model=model, file_sha256=file_sha256)
    with store.transaction():
        rules = store.register_rules(knowledge_records(), task)
        store.register_parameters(POLICY_KIND, orientation.record['policy'],
                                  expected_sha256=orientation.record['policy_sha256'])
        collection_id = store.collection(task=task, source_ref=source_ref, tool=tool, code=code)
        new = sum(store.add_observation(task=task, source_ref=source_ref,
                                        collection_id=collection_id, **item) for item in items)
    return {'rules': rules, 'collection_id': collection_id, 'observations': len(items),
            'observations_added': new, 'observations_already_known': len(items) - new}
