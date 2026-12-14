"""TASK-02.7.3 – inspection coverage of a TASK-02.7.2 boundary search.

Read-only: the search database is opened with ``mode=ro``; nothing in the
kinematics, the limits, the profiles, the search engine or the learning
database is written. The geometry used for the drawings comes from the active
profile (component registry, kinematics) through the 02.7.2 pose evaluator.

Coverage classes of a lattice node (G2 lattice of the search):

    DIRECT_VALID       evaluated pose, VALID
    INFERRED_VALID     not evaluated; inside a G0 cell whose 8 evaluated
                       corners are all VALID (the search's own assumption)
    CLEARANCE_LIMIT    COLLISION, 0 < d < required clearance
    CONTACT_COLLISION  COLLISION, real intersection / contact
    OUT_OF_LIMITS      actuator / tilt / mechanical limit
    UNKNOWN_GEOMETRY   not decidable (missing or unplaceable geometry)
    NOT_EXAMINED       neither evaluated nor inside a uniform cell (gap)

Non-valid classes keep the inspection type (direct / inferred) in a separate
column. Boundary points (G3 bisection) are BOUNDARY_CONFIRMED; the ones also
re-checked with the full ``registry.check`` carry ``full_check=True``.
"""
from __future__ import annotations

import csv
import gzip
import json
import math
import sqlite3
from pathlib import Path

import numpy as np

try:
    from . import boundary_search as bs
except ImportError:  # unittest discovery from this directory
    import boundary_search as bs

CLASSES = ('DIRECT_VALID', 'INFERRED_VALID', 'CLEARANCE_LIMIT', 'CONTACT_COLLISION',
           'OUT_OF_LIMITS', 'UNKNOWN_GEOMETRY', 'BOUNDARY_CONFIRMED', 'NOT_EXAMINED')
CLASS_OF_CODE = {bs.CLEARANCE: 'CLEARANCE_LIMIT', bs.INTERSECTION: 'CONTACT_COLLISION',
                 bs.OUT_OF_LIMITS: 'OUT_OF_LIMITS', bs.UNKNOWN: 'UNKNOWN_GEOMETRY'}
COLORS = {'DIRECT_VALID': '#2e7d32', 'INFERRED_VALID': '#a5d6a7',
          'CLEARANCE_LIMIT': '#f9a825', 'CONTACT_COLLISION': '#c62828',
          'OUT_OF_LIMITS': '#616161', 'UNKNOWN_GEOMETRY': '#6a1b9a',
          'BOUNDARY_CONFIRMED': '#000000', 'NOT_EXAMINED': '#ffffff'}


class CoverageError(RuntimeError):
    pass


def node_class(code, direct):
    if code == bs.NOT_EVALUATED:
        return 'NOT_EXAMINED'
    if code == bs.VALID:
        return 'DIRECT_VALID' if direct else 'INFERRED_VALID'
    return CLASS_OF_CODE[int(code)]


class SearchCoverage:
    """Coverage view of one finished 02.7.2 search directory."""

    def __init__(self, search_dir, profile):
        self.dir = Path(search_dir)
        path = self.dir / 'search.sqlite'
        if not path.is_file():
            raise CoverageError(f'Nincs keresési adatbázis: {path}')
        self.db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        meta = {k: json.loads(v) for k, v in self.db.execute('SELECT key, value FROM meta')}
        self.identity = meta['identity']
        self.search_config_id = meta['search_config_id']
        self.settings = meta['settings']
        current = bs.identity(profile)
        for key in ('machine_fingerprint', 'world_fingerprint', 'registry_fingerprint',
                    'profile_config_id', 'config_sha256'):
            if current.get(key) != self.identity.get(key):
                raise CoverageError(f'A keresés más géphez tartozik ({key}: '
                                    f'{self.identity.get(key)} ≠ {current.get(key)}).')
        done = {r[0] for r in self.db.execute('SELECT step FROM progress')}
        if not {'G0', 'G1', 'G2', 'G3'} <= done:
            raise CoverageError(f'A keresés nem teljes (kész: {sorted(done)}).')
        lat = dict(meta['lattice'])
        lat['ratio'] = tuple(lat['ratio'])
        self.lattice = bs.Lattice(**lat)
        self.profile = profile
        self.required = None
        self._load()

    def close(self):
        self.db.close()

    # -- lattice state --------------------------------------------------------
    def _load(self):
        lat = self.lattice
        shape = (lat.na, lat.nt, lat.nz)
        self.code = np.full(shape, bs.NOT_EVALUATED, dtype=np.int8)
        self.generation = np.full(shape, -1, dtype=np.int8)
        self.margin = np.full(shape, np.nan, dtype=np.float32)
        self.cause_id = np.full(shape, -1, dtype=np.int16)
        self.causes = []
        index = {}
        for ia, it, iz, code, gen, margin, cause in self.db.execute(
                'SELECT ia, it, iz, code, generation, min_margin, cause FROM samples'):
            self.code[ia, it, iz] = code
            self.generation[ia, it, iz] = gen
            if margin is not None:
                self.margin[ia, it, iz] = margin
            if cause is not None:
                if cause not in index:
                    index[cause] = len(self.causes)
                    self.causes.append(cause)
                self.cause_id[ia, it, iz] = index[cause]
        self.direct = self.code >= 0
        self.filled = self.code.copy()
        self.cell_of = np.full(shape + (3,), -1, dtype=np.int16)   # owning uniform G0 cell
        self.uniform_cells, self.mixed_cells = [], []
        ra, rt, rz = lat.ratio
        a_cells = range(0, lat.na, ra) if lat.cyclic else range(0, lat.na - 1, ra)
        for ia in a_cells:
            ib = (ia + ra) % lat.na
            for it in range(0, lat.nt - 1, rt):
                for iz in range(0, lat.nz - 1, rz):
                    corners = self.code[np.ix_([ia, ib], [it, it + rt], [iz, iz + rz])]
                    if corners.min() < 0:
                        continue
                    if corners.min() != corners.max():
                        self.mixed_cells.append((ia, it, iz))
                        continue
                    self.uniform_cells.append((ia, it, iz, int(corners.min())))
                    for da in range(ra + 1):
                        ja = (ia + da) % lat.na if lat.cyclic else ia + da
                        block = self.filled[ja, it:it + rt + 1, iz:iz + rz + 1]
                        owner = self.cell_of[ja, it:it + rt + 1, iz:iz + rz + 1]
                        mask = block == bs.NOT_EVALUATED
                        block[mask] = corners.min()
                        owner[mask] = (ia, it, iz)
        self.inferred = (~self.direct) & (self.filled >= 0)

    def class_grid(self):
        """Coverage class name of every lattice node (object array)."""
        out = np.empty(self.code.shape, dtype=object)
        for code in (bs.VALID, bs.CLEARANCE, bs.INTERSECTION, bs.OUT_OF_LIMITS, bs.UNKNOWN):
            out[(self.filled == code) & self.direct] = node_class(code, True)
            out[(self.filled == code) & ~self.direct] = node_class(code, False)
        out[self.filled == bs.NOT_EVALUATED] = 'NOT_EXAMINED'
        return out

    def boundaries(self, records_csv=None):
        """G3 boundary points (+ full-check flag from boundary_points.csv)."""
        verified = {}
        path = Path(records_csv) if records_csv else self.dir / 'boundary_points.csv'
        if path.is_file():
            with path.open(encoding='utf-8') as handle:
                for row in csv.DictReader(handle):
                    key = (row['axis'], round(float(row['azimuth_deg']), 6),
                           round(float(row['tilt_deg']), 6), round(float(row['plate_z_mm']), 6))
                    verified[key] = row
        lat = self.lattice
        out = []
        for axis, ia, it, iz, lo, hi, c_lo, c_hi in self.db.execute(
                'SELECT axis, ia, it, iz, lo, hi, code_lo, code_hi FROM transitions '
                'ORDER BY axis, ia, it, iz, lo'):
            a, t, z = lat.value(ia, it, iz)
            inner_hi = c_hi < c_lo
            inner = hi if inner_hi else lo
            if axis == 'tilt':
                key = ('tilt', round(a, 6), round(inner, 6), round(z, 6))
                t_mid, z_mid = (lo + hi) / 2.0, z
            else:
                key = ('z', round(a, 6), round(t, 6), round(inner, 6))
                t_mid, z_mid = t, (lo + hi) / 2.0
            row = verified.get(key, {})
            inner_t, inner_z = (inner, z) if axis == 'tilt' else (t, inner)
            out.append({'axis': axis, 'azimuth_deg': a, 'tilt_deg': t_mid, 'plate_z_mm': z_mid,
                        'inner_tilt_deg': inner_t, 'inner_plate_z_mm': inner_z,
                        'interval': [lo, hi], 'from_state': bs.state_label(min(c_lo, c_hi)),
                        'to_state': bs.state_label(max(c_lo, c_hi)),
                        'cause': row.get('cause') or None,
                        'critical_contour_world_mm': json.loads(row['critical_contour_world_mm'])
                        if row.get('critical_contour_world_mm') else None,
                        'full_check': row.get('verified') == 'True',
                        'uncertainty_tilt_deg': (hi - lo) / 2.0 if axis == 'tilt' else 0.0,
                        'uncertainty_z_mm': (hi - lo) / 2.0 if axis == 'z' else 0.0})
        return out

    # -- summaries --------------------------------------------------------------
    def counts(self):
        grid = self.class_grid()
        names, n = np.unique(grid.astype(str), return_counts=True)
        by_class = {str(k): int(v) for k, v in zip(names, n)}
        return {'lattice_nodes': int(self.code.size), 'direct': int(self.direct.sum()),
                'inferred': int(self.inferred.sum()),
                'not_examined': int((self.filled < 0).sum()),
                'by_class': by_class,
                'uniform_cells': len(self.uniform_cells), 'mixed_cells': len(self.mixed_cells)}

    def boundary_adjacent_inferred(self):
        """Inferred nodes in uniform cells that share a face with a mixed cell."""
        risky = set(self.boundary_adjacent_cells())
        owners = self.cell_of[self.inferred]
        if not len(owners):
            return len(risky), 0
        keys, n = np.unique(owners, axis=0, return_counts=True)
        count = int(sum(c for k, c in zip(keys, n) if tuple(int(v) for v in k) in risky))
        return len(risky), count

    def boundary_adjacent_cells(self):
        """Uniform G0 cells sharing a face with a mixed cell (sorted)."""
        lat = self.lattice
        ra, rt, rz = lat.ratio
        mixed = set(self.mixed_cells)
        risky = set()
        for ia, it, iz, _ in self.uniform_cells:
            neighbours = [((ia + ra) % lat.na if lat.cyclic else ia + ra, it, iz),
                          ((ia - ra) % lat.na if lat.cyclic else ia - ra, it, iz),
                          (ia, it + rt, iz), (ia, it - rt, iz), (ia, it, iz + rz),
                          (ia, it, iz - rz)]
            if any(n in mixed for n in neighbours):
                risky.add((ia, it, iz))
        return sorted(risky)

    def azimuth_jumps(self, threshold_deg=1.0):
        """(az, z) lines where the first non-VALID tilt jumps between neighbouring
        directions by more than ``threshold_deg`` (5° direction step too coarse)."""
        lat = self.lattice
        tilts = lat.t0 + np.arange(lat.nt) * lat.dt
        first = np.full((lat.na, lat.nz), np.nan)
        for ia in range(lat.na):
            for iz in range(lat.nz):
                line = self.filled[ia, :, iz]
                if line[0] != bs.VALID:
                    continue
                bad = np.flatnonzero(line != bs.VALID)
                first[ia, iz] = tilts[bad[0]] if len(bad) else np.nan
        nxt = np.roll(first, -1, axis=0) if lat.cyclic else first[1:]
        cur = first if lat.cyclic else first[:-1]
        jump = np.abs(nxt - cur)
        mask = jump > threshold_deg
        rows = [((lat.a0 + ia * lat.da) % 360.0, lat.z0 + iz * lat.dz, float(jump[ia, iz]))
                for ia, iz in zip(*np.nonzero(mask))]
        return rows

    # -- data output -------------------------------------------------------------
    def node_rows(self):
        lat = self.lattice
        grid = self.class_grid()
        fp = self.identity['machine_fingerprint']
        ra, rt, rz = lat.ratio
        cell_unc = {'azimuth_deg': lat.da * ra / 2.0, 'tilt_deg': lat.dt * rt / 2.0,
                    'z_mm': lat.dz * rz / 2.0}
        required = self.required_clearance()
        for ia in range(lat.na):
            for it in range(lat.nt):
                for iz in range(lat.nz):
                    a, t, z = lat.value(ia, it, iz)
                    direct = bool(self.direct[ia, it, iz])
                    if direct:
                        src = (ia, it, iz)
                        gen = int(self.generation[src])
                        unc = {'azimuth_deg': 0.0, 'tilt_deg': 0.0, 'z_mm': 0.0}
                        margin = self.margin[src]
                        dmin = None if math.isnan(margin) else round(float(margin) + required, 6)
                    else:
                        owner = tuple(int(v) for v in self.cell_of[ia, it, iz])
                        src = owner if owner[0] >= 0 else None
                        gen = 0 if src else None
                        unc, dmin = cell_unc, None
                    cause = None
                    if src is not None and self.cause_id[src] >= 0:
                        cause = self.causes[self.cause_id[src]]
                    yield {'inspection': 'direct' if direct else
                           ('inferred' if grid[ia, it, iz] != 'NOT_EXAMINED' else 'none'),
                           'class': grid[ia, it, iz], 'generation': gen,
                           'azimuth_deg': round(a, 6), 'tilt_deg': round(t, 6),
                           'plate_z_mm': round(z, 6), 'critical_part': cause,
                           'min_distance_mm': dmin,
                           'uncertainty_azimuth_deg': unc['azimuth_deg'],
                           'uncertainty_tilt_deg': unc['tilt_deg'],
                           'uncertainty_z_mm': unc['z_mm'],
                           'machine_fingerprint': fp, 'search_config_id': self.search_config_id}

    def required_clearance(self):
        if self.required is None:
            ev = bs.PoseEvaluator(self.profile, bs.SearchSettings())
            values = {p.required for p in ev.partners}
            self.required = max(values) if values else 0.0
            if len(values) > 1:
                raise CoverageError('Eltérő hézagok: a min. távolság nem számolható egyértelműen.')
        return self.required

    def write_nodes(self, path):
        keys = None
        with gzip.open(path, 'wt', encoding='utf-8', newline='') as handle:
            writer = None
            for row in self.node_rows():
                if writer is None:
                    keys = list(row)
                    writer = csv.DictWriter(handle, fieldnames=keys)
                    writer.writeheader()
                writer.writerow(row)


# ---------------------------------------------------------------------------
# Geometry for the drawings (active profile, through the 02.7.2 evaluator)
# ---------------------------------------------------------------------------

def scene_geometry(profile):
    """Known and missing geometry in world XY / Z (config frame, +Z down)."""
    ev = bs.PoseEvaluator(profile, bs.SearchSettings())
    to_world = profile.model_to_world

    def world_aabb(box):
        lo, hi = box.aabb()
        pts = to_world(np.array([lo, hi]))
        return pts.min(axis=0).tolist(), pts.max(axis=0).tolist()

    parts = {}
    for p in ev.partners:
        parts[p.component_id] = {'mode': p.mode,
                                 'boxes': [world_aabb(b) for b in p.boxes]}
    machine = profile.fresh_machine()
    bed = machine.bed
    joints = [[float(x), float(y)] for x, y in bed.points]
    rails = bed.rail_directions()
    nozzle, _ = profile.registry.place(machine, 'nozzle')
    tip = to_world(nozzle.triangles.reshape(-1, 3))
    centre = (profile.config.data.get('bed') or {}).get('center_world_mm') \
        if profile.config is not None else None
    bed_xy = [float(centre['x']), float(centre['y'])] if centre else \
        to_world(bed.reference_point_world[None])[0, :2].tolist()
    return {'partners': parts, 'unchecked': ev.unchecked, 'allowed': ev.allowed,
            'bed_center_xy': bed_xy,
            'joints_xy': joints, 'rail_directions_xy': np.asarray(rails)[:, :2].tolist(),
            'nozzle_tip_world_z': float(profile.nozzle_tip_world_z_mm or 0.0),
            'nozzle_z_range': [float(tip[:, 2].min()), float(tip[:, 2].max())],
            'workspace': [list(machine.workspace_x), list(machine.workspace_y)]}


def plate_outline(evaluator, azimuth, tilt, plate_z):
    """World corners of the plate top face at a pose (None if unreachable)."""
    code, _ = evaluator.set_pose(azimuth, tilt, plate_z)
    if code is not None:
        return None
    plate = evaluator.plate_box()
    labels, pts = bs.plate_contour(plate, evaluator.machine.bed.normal(), per_edge=0)
    return evaluator.profile.model_to_world(pts[:4])


def plate_section(evaluator, azimuth, tilt, plate_z, samples=81):
    """Plate-top profile along the descent direction through the centre.

    Returns (s, world_z): s = signed horizontal distance from the plate-top
    centre along the azimuth (mm), world_z of the top surface there.
    """
    code, _ = evaluator.set_pose(azimuth, tilt, plate_z)
    if code is not None:
        return None
    plate = evaluator.plate_box()
    normal = evaluator.machine.bed.normal()
    frame, half = bs.plate_frame(plate, normal)
    top = plate.center + frame[:, 2] * half[2]
    a = math.radians(azimuth)
    v = np.array([math.cos(a), math.sin(a), 0.0])
    v = v - (v @ frame[:, 2]) * frame[:, 2]
    v /= np.linalg.norm(v)
    lx, ly = v @ frame[:, 0], v @ frame[:, 1]
    reach = min(half[0] / abs(lx) if abs(lx) > 1e-12 else math.inf,
                half[1] / abs(ly) if abs(ly) > 1e-12 else math.inf)
    u = np.linspace(-reach, reach, samples)
    pts = top + u[:, None] * v
    world = evaluator.profile.model_to_world(pts)
    centre = evaluator.profile.model_to_world(top[None])[0]
    horizontal = (world[:, :2] - centre[:2]) @ np.array([math.cos(a), math.sin(a)])
    return horizontal, world[:, 2]
