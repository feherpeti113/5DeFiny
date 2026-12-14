"""ADAPT-01.5 - one section service for every consumer of layer sections.

The order and the eligibility of the corrections ADAPT-01.1 / 01.2 / 01.4 are defined here once;
the algorithms, their limits and their proofs stay in ``section_corrections``,
``contour_graph``, ``mesh_orientation`` and ``local_repair``. No Qt, no drawing.

Order (as the GUI had it)
    DEGENERATE_SLICE (cannot be chained)   1. faces in the plane confirmed and the layer bounds
                                              known: COPLANAR_RESAMPLING_V1
                                           2. CONTOUR_GRAPH_REBUILD_V1
    regular, but rejected by the rules     1. robust mode, AMBIGUOUS_MATERIAL:
    of the geometry mode                      SMALL_OVERLAP_UNION_V1
                                           2. CONTOUR_GRAPH_REBUILD_V1
    both, still refused                    3. faces of a cut surface disagree: the same with the
    (GEOMETRY-REPAIR-03)                      proven orientation, ORIENTATION_RETRY_V1
                                           4. material or vertex ambiguous:
                                              LOCAL_CONTOUR_REPAIR_V1
    everything else                        untouched
Each correction runs at most once per cut: the records of a cut are the memory of what was tried.
A refused section stays what it was; nothing is bridged, filled, or united between solids.

Consumers
    layer sequences   ``correct_degenerate`` before and ``correct_rejected`` after the check of the
                      layer pairs, which is separate and only sees planes and contours.
    one plane         ``SectionService.section``: the requested plane is kept exactly. A plane that
                      contains faces has no defined section, and what lies just below it is a
                      statement about a layer; without layer bounds it stays unresolved.
    planar slicers    ``SectionService.rings``: called only when the slicer's own cut failed or
                      went through faces in the plane (``check_cut``), so all other layers are bit
                      for bit what they were. Returns rings of the form of
                      ``slicer._slice_contours`` or raises the slicer's own error again.

``planned`` is the plane the caller asked for, ``sampled`` the one that was cut. Outcomes of
single planes may be kept in a ``SectionCache`` under ``section_key``: mesh, plane, bounds,
sampling, corrections and their limits, geometry mode and policy, tilt limit and the versions of
the algorithms. Physical status: NOT_QUALIFIED.
"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from . import contour_graph as cg
from . import geometry_arrangement as ga
from . import geometry_integration as gi
from . import geometry_normalization as gn
from . import geometry_preprocess as gp
from . import local_repair
from . import mesh_orientation
from . import reference_plane_slicing as rps
from . import section_corrections as sc
from .planar_contours import ContourTopologyError, connect_segments

VERSION = 'SECTION_SERVICE_V2'          # V2: GEOMETRY-REPAIR-03
VALID, EMPTY, UNRESOLVED = 'VALID', 'EMPTY', 'UNRESOLVED'
EXACT_PLANE, LAYER_SHARES = 'EXACT_PLANE', 'LAYER_SHARES'               # sampling
NO_LAYER_BOUNDS, COPLANAR_FACES = 'NO_LAYER_BOUNDS', 'COPLANAR_FACES'
REGULAR = (rps.VISIBLE_SLICE, rps.MULTI_CONTOUR_SLICE)


# ------------------------------------------------------------------ order and eligibility
def correct_degenerate(mesh_data, result, corrections, records, *, bounds=None,
                       max_tilt_deg=rps.DEFAULT_MAX_TILT_DEG, policy=None):
    """The corrected section of a DEGENERATE_SLICE, or None; fills ``records``."""
    if result.status != rps.DEGENERATE_SLICE:
        return None
    if corrections.resample_coplanar and result.coplanar_faces \
            and sc.COPLANAR_RESAMPLING not in records:
        if bounds is None:
            records[sc.COPLANAR_RESAMPLING] = {
                'contract': sc.CONTRACT, 'correction': sc.COPLANAR_RESAMPLING,
                'status': sc.REFUSED, 'reason': NO_LAYER_BOUNDS,
                'original_status': result.status, 'coplanar_faces': result.coplanar_faces,
                'original_plane': result.plane.to_json(), 'physical_status': sc.PHYSICAL_STATUS}
            return None                            # see 'one plane' above
        section, records[sc.COPLANAR_RESAMPLING] = sc.resample_layer(
            mesh_data, result, None, None, corrections, max_tilt_deg, policy, bounds=bounds)
        if section is not None:
            return section
    return _rebuild(mesh_data, result, corrections, records)


def correct_rejected(mesh_data, result, reason, corrections, records, *, robust, policy=None):
    """The corrected section of a regular section that the rules reject for ``reason``, or None."""
    if result.status not in REGULAR:
        return None
    if corrections.unite_small_overlaps and robust and reason == gi.AMBIGUOUS_MATERIAL \
            and sc.SMALL_OVERLAP_UNION not in records:
        section, union = sc.unite_reference_section(mesh_data, result, corrections, policy)
        if union is not None:
            records[sc.SMALL_OVERLAP_UNION] = union
        if section is not None:
            return section
    return _rebuild(mesh_data, result, corrections, records)


def _rebuild(mesh_data, result, corrections, records):
    """The steps that start from the mesh again, each only if those before were refused."""
    if not corrections.rebuild_contour_graph:
        return None
    if sc.CONTOUR_GRAPH_REBUILD not in records:
        section, records[sc.CONTOUR_GRAPH_REBUILD] = cg.rebuild_section(mesh_data, result)
        if section is not None:
            return section
    reason, flipped = records[sc.CONTOUR_GRAPH_REBUILD]['reason'], None
    if corrections.restore_orientation and sc.ORIENTATION_RETRY not in records:
        section, record, flipped = _restore_orientation(mesh_data, result)
        if record is not None:
            records[sc.ORIENTATION_RETRY] = record
            reason = record['reason']
        if section is not None:
            return section
    if corrections.repair_local_contours and sc.LOCAL_CONTOUR_REPAIR not in records \
            and reason in (ga.AMBIGUOUS_MATERIAL, ga.AMBIGUOUS_VERTEX):
        section, records[sc.LOCAL_CONTOUR_REPAIR] = local_repair.repair_section(
            mesh_data, result, corrections, flipped=flipped)
        return section
    return None


def _restore_orientation(mesh_data, result):
    """``(section or None, record or None, turned faces)``: the section read with the faces that
    are proven to be stored the wrong way around (``mesh_orientation``); no record if no
    cut surface has any."""
    faces = cg.cut_graph(mesh_data, result.plane)[4]
    flipped, evidence = mesh_orientation.of(mesh_data).flipped(faces)
    if not evidence:
        return None, None, None
    record = {'contract': sc.CONTRACT, 'correction': sc.ORIENTATION_RETRY, 'status': sc.REFUSED,
              'reason': None, 'original_status': result.status, 'surfaces': evidence,
              'turned_faces': int(len(flipped)), 'physical_status': sc.PHYSICAL_STATUS}
    if not len(flipped):
        return None, {**record, 'reason': mesh_orientation.SIDE_NOT_PROVEN}, None
    record['turned_cut_faces'] = int(np.isin(faces, flipped).sum())
    section, rebuilt = cg.rebuild_section(mesh_data, result, flipped)
    record['rebuild'] = rebuilt
    if section is None:
        return None, {**record, 'reason': rebuilt['reason']}, flipped
    if result.status in REGULAR:                   # turning a face moves nothing
        depths = [Counter(c.nesting_depth for c in r.contours if c.closed)
                  for r in (result, section)]
        change = sc._net_area(section) - sc._net_area(result)
        record['area_change_mm2'] = change
        allowed = 3 * rebuilt['tolerance_mm'] * result.total_length_mm + 1e-9
        if depths[0] != depths[1] or abs(change) > allowed:
            return None, {**record, 'reason': 'GEOMETRY_CHANGES'}, flipped
    return section, {**record, 'status': sc.ACCEPTED, 'reason': 'FACES_STORED_REVERSED',
                     'deviation_mm': rebuilt['deviation_mm']}, flipped


# ------------------------------------------------------------------ planes of planar slicers
@dataclass(frozen=True)
class FramePlane(rps.ReferencePlane):
    """A plane of any azimuth in a fixed frame (rows u, v, n): the plane coordinates are those of
    the frame, so contours of parallel planes are over each other."""

    @classmethod
    def at(cls, frame, level):
        u, v, n = (np.asarray(a, dtype=float) for a in frame)
        tilt = float(np.degrees(np.arctan2(np.hypot(n[0], n[1]), n[2])))
        return cls(0, tilt, float(level) / float(n[2]), tuple((n * level).tolist()),
                   tuple(n.tolist()), tuple(u.tolist()), tuple(v.tolist()))

    def moved(self, z, pivot):
        """The parallel plane through ``(*pivot, z)``."""
        level = float(np.asarray(self.normal) @ np.array([*pivot, z]))
        return self.at((self.u, self.v, self.normal), level)

    @property
    def plane_index(self):
        return 0                                   # not one of the reference planes

    @property
    def azimuth_deg(self):
        return float(np.degrees(np.arctan2(self.normal[1], self.normal[0]))) % 360.0


def horizontal_plane(z):
    """XY coordinates as they are."""
    return FramePlane.at(np.eye(3), z)


# ------------------------------------------------------------------ outcome and cache
@dataclass
class SectionOutcome:
    status: str                                    # VALID / EMPTY / UNRESOLVED
    section: object                                # the section in use; the original if refused
    original: object                               # on the planned plane, never modified
    validity: Optional[dict]                       # record of the geometry mode on ``original``
    reason: Optional[str] = None                   # why it is UNRESOLVED
    codes: tuple = ()
    records: dict = field(default_factory=dict)    # correction -> record, refused ones too

    @property
    def planned(self):
        return self.original.plane

    @property
    def sampled(self):
        return self.section.plane

    @property
    def corrected(self):
        return self.section is not self.original and self.status == VALID

    def evidence(self):
        """For the internal logs."""
        return {'service': VERSION, 'status': self.status, 'reason': self.reason,
                'codes': list(self.codes), 'planned_plane': self.planned.to_json(),
                'sampled_plane': self.sampled.to_json(), 'records': list(self.records.values()),
                'physical_status': sc.PHYSICAL_STATUS}


class SectionCache:
    """A few outcomes that were costly, under their complete ``section_key``; copies in and out.
    Threads may share it: what is stored never changes, only the table is locked."""

    def __init__(self, max_entries=64):
        self.max_entries, self._data = int(max_entries), OrderedDict()
        self.hits = 0
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            if key not in self._data:
                return None
            self._data.move_to_end(key)
            self.hits += 1
            stored = self._data[key]
        return copy.deepcopy(stored)

    def put(self, key, outcome):
        stored = copy.deepcopy(outcome)
        with self._lock:
            self._data[key] = stored
            while len(self._data) > self.max_entries:
                self._data.popitem(last=False)

    def __contains__(self, key):
        return key in self._data

    def __len__(self):
        return len(self._data)


def section_key(mesh_sha256, plane, bounds, *, mode, policy, corrections, max_tilt_deg):
    """Identity of one outcome: everything that can change the geometry, floats exactly."""
    def exact(value):
        if isinstance(value, dict):
            return {k: exact(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [exact(v) for v in value]
        return float(value).hex() if isinstance(value, (float, np.floating)) else value
    slab, share = bounds if bounds is not None else (None, None)
    payload = {
        'versions': [VERSION, rps.SLICE_ALGORITHM_VERSION, sc.CONTRACT, gi.VERSION,
                     mesh_orientation.VERSION],
        'mesh_sha256': mesh_sha256, 'frame': type(plane).__name__,
        'plane': [plane.direction_index, plane.tilt_deg, plane.z_level_mm, plane.origin,
                  plane.normal, plane.u, plane.v],
        'bounds': None if slab is None else [
            [p.height, p.gx, p.gy] for p in (slab.lower, slab.upper)] + [slab.pivot, share],
        'sampling': EXACT_PLANE if bounds is None else LAYER_SHARES,
        'corrections': corrections.canonical(), 'mode': mode,
        'policy_sha256': None if policy is None else policy.sha256(),
        'max_tilt_deg': float(max_tilt_deg), 'relative_tolerance': rps._REL_TOL}
    return hashlib.sha256(json.dumps(exact(payload), sort_keys=True).encode()).hexdigest()


# ------------------------------------------------------------------ service
class SectionService:
    """Sections of one mesh under one geometry mode, with the automatic corrections."""

    def __init__(self, mesh_data=None, *, mode=gi.LEGACY, policy=None, corrections=sc.AUTOMATIC,
                 max_tilt_deg=rps.DEFAULT_MAX_TILT_DEG, cache=None):
        self.mode, self.policy = gi.check_mode(mode), policy
        self._robust_policy = policy if mode == gi.ROBUST else None
        self.corrections, self.max_tilt_deg = corrections, float(max_tilt_deg)
        self.cache = cache
        self.mesh_data, self._source = mesh_data, None
        self.log = []                              # evidence of every failed cut of ``rings``

    def normalizer(self, *, unite=False):
        """Fresh section rules of the mode; ``unite``: with ADAPT-01.1 in robust mode."""
        if self.mode == gi.NORMALIZED:
            return gn.SectionNormalizer(self.policy)
        if self.mode == gi.ROBUST:
            return (sc.OverlapUnitingNormalizer(self.corrections, self.policy) if unite
                    else gp.RobustSectionNormalizer(self.policy))
        return None

    def bind(self, vertices, faces):
        """Use this mesh. Prepared once, and only when a cut has failed."""
        source = (np.asarray(vertices, dtype=float), np.asarray(faces))
        if self._source is None or not all(
                a is b or np.array_equal(a, b) for a, b in zip(source, self._source)):
            self.mesh_data = rps.prepare_mesh(vertices=source[0], faces=source[1])
            self._source = tuple(a.copy() for a in source)
        return self

    # -- one plane
    def section(self, plane, *, bounds=None, failure=None):
        """``SectionOutcome`` of ``plane``. ``bounds``: ``(TrialLayer, share)``, the real layer in
        the coordinates of the mesh and where in it the plane lies (0: its top), None if there is
        no layer. ``failure``: the ``ContourTopologyError`` of a planar slicer for this cut; the
        section counts as rejected even if the reference-plane rules would take it."""
        key = None
        if self.cache is not None and failure is None:
            key = section_key(self.mesh_data.representation_sha256, plane, bounds,
                              mode=self.mode, policy=self.policy, corrections=self.corrections,
                              max_tilt_deg=self.max_tilt_deg)
            known = self.cache.get(key)
            if known is not None:
                return known
        original = rps.slice_mesh(self.mesh_data, plane, max_tilt_deg=self.max_tilt_deg)
        validity = gi.reference_plane_validity(self.mode, self.mesh_data, original,
                                               normalizer=self.normalizer())
        records, section = {}, None
        if original.status == rps.EMPTY_SLICE:
            return SectionOutcome(EMPTY, original, original, validity)
        if validity['verdict'] == gi.VALID and failure is None:
            return SectionOutcome(VALID, original, original, validity)
        if original.status == rps.DEGENERATE_SLICE:
            section = correct_degenerate(self.mesh_data, original, self.corrections, records,
                                         bounds=bounds, max_tilt_deg=self.max_tilt_deg,
                                         policy=self._robust_policy)
        else:
            section = correct_rejected(self.mesh_data, original, validity['reason'],
                                       self.corrections, records,
                                       robust=self.mode == gi.ROBUST, policy=self._robust_policy)
        codes = tuple(gi._codes(failure) if failure is not None else validity['codes'])
        reason = validity['reason'] or gi.reason_of(codes)
        outcome = SectionOutcome(UNRESOLVED if section is None else VALID, section or original,
                                 original, validity, None if section is not None else reason,
                                 codes, records)
        if key is not None:
            self.cache.put(key, outcome)
        return outcome

    def revalidated(self, section):
        """SECTION_VALIDITY_V1 record of a corrected section (proven where it was made)."""
        plane = section.plane
        return gi._record(gi.REFERENCE_PLANE, self.mode, native_status=section.status,
                          verdict=gi.VALID, native_usable=True, checks=['revalidated_section'],
                          level={'plane_index': plane.plane_index,
                                 'direction_index': plane.direction_index,
                                 'tilt_deg': plane.tilt_deg, 'z_level_mm': plane.z_level_mm})

    # -- planar slicers
    def check_cut(self, triangles, level, epsilon, *, layer=None):
        """A planar cut through faces in the plane has no defined section. The planar slicer skips
        such faces and can then chain the walls below and above them into a hole that does not
        exist. The robust rules find that out by the orientation of the walls; for the other modes
        it is a ``ContourTopologyError`` here, as it is a DEGENERATE_SLICE in the GUI."""
        if self.mode == gi.ROBUST or not len(triangles):
            return
        flat = int((np.abs(np.asarray(triangles)[:, :, 2] - level) <= epsilon).all(axis=1).sum())
        if flat:
            raise ContourTopologyError([{
                'component': 0, 'code': COPLANAR_FACES, 'layer': layer, 'slice_z_mm': float(level),
                'vertex_count': 0, 'edge_count': 0, 'faces': flat}])

    def rings(self, failure, plane, *, bounds=None, layer=None):
        """``(closed rings, outcome)`` of a cut that failed with ``failure`` in a planar slicer,
        in the frame of ``plane`` (a ``FramePlane``); raises ``failure`` again if the section
        stays unresolved. ``outcome.sampled`` is the plane the rings lie on."""
        outcome = self.section(plane, bounds=bounds, failure=failure)
        rings = None
        if outcome.status == VALID:
            tolerance = gn.contour_tolerance(self.mesh_data.bounds)
            try:
                if outcome.sampled != outcome.planned:          # cut like any other layer
                    rules = self.normalizer(unite=True)
                    rings = gi.section_rings(self.mesh_data, outcome.sampled, rules)[0]
                    if getattr(rules, 'unions', None):
                        outcome.records[sc.SMALL_OVERLAP_UNION] = rules.unions[-1]
                else:
                    rings = connect_segments(cg._pieces(
                        [c.points_2d.tolist() for c in outcome.section.contours]), tolerance,
                        layer=layer, slice_z=plane.z_level_mm, preserve_order=False)
            except ContourTopologyError as again:
                outcome.status, outcome.reason = UNRESOLVED, 'CORRECTED_SECTION_NOT_VALID'
                outcome.codes = tuple(gi._codes(again))
        elif outcome.status == EMPTY:
            outcome.status, outcome.reason = UNRESOLVED, 'EMPTY_REFERENCE_SECTION'
        self.log.append({'layer': layer, **outcome.evidence()})
        if not rings:
            raise failure
        return rings, outcome
