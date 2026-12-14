"""GEOMETRY-INTEGRATION-01 - selectable geometry modes and one section validity contract for
the planar, reference-plane and nonplanar slicers.

Nothing here changes a default: ``legacy`` is the unchanged behaviour of every workflow (the
loaded mesh object, each slicer's native validator; bit-identical to every earlier run).

Modes (``MODES``)
-----------------
legacy      no preparation; each slicer keeps its native section validator.
normalized  GEOMETRY-REPAIR-01: ``normalize_mesh`` (the 8 rules) + ``SectionNormalizer``.
robust      GEOMETRY-REPAIR-02: ``prepare_geometry`` (finite coordinates, the GR-01 rules
            under the topology certificate and the deviation audit) + ``RobustSectionNormalizer``
            (winding consensus, exact planar arrangement of failed sections).
``prepare(mesh, mode)`` returns one ``GeometryPreparation`` whose ``mesh`` every slicer
receives (``planar_kwargs()``, ``mesh_data()``); invalid input in a validated mode raises
(fail closed, never forced).

Section validity (``SECTION_VALIDITY_V1``)
------------------------------------------
One record for a section of any slicer: native status (kept), ``verdict`` VALID / EMPTY /
REJECTED, ``reason`` AMBIGUOUS_MATERIAL / WINDING_CONSENSUS / INVALID_TOPOLOGY / DEGENERATE /
UNRESOLVED, the codes and ``usable``. In ``normalized`` and ``robust`` mode every slicer's
section must pass the SAME section rules as the planar slicer of that mode:

* planar: the slicer itself with ``planar_kwargs()`` (a failure is ``ContourTopologyError``);
* reference plane: the native status AND the planar section pipeline
  (``slicer._slice_contours`` with the mode's section normalizer, ``preserve_order=False``,
  tau of the model) applied to the mesh in the plane frame (u, v, n) - computed with the very
  expressions of ``rps.slice_mesh`` (``to_plane_coords``, ``signed_distance``); the frame is
  right-handed, so face orientation, point events and the winding rules carry over exactly;
* nonplanar (M18): the native status (its sections are validated by the unchanged
  ``connect_segments`` in XY parameter space, which never accepts a crossing) AND, in robust
  mode, the winding consensus of its rings: every ring edge, oriented by its source face on the
  local surface patch (normal m = (-s d_x, -s d_y, 1)), must run along its ring
  (``geometry_arrangement.ring_orientation_audit``, the planar audit).

A native rejection is never upgraded and the unified check can only reject: ambiguous
material (a region with winding outside {0, 1}) is REJECTED in every validated mode.
``legacy`` reports the native status in the same vocabulary but adds no check (the reference
plane chain builder then still marks crossing sections usable - the documented legacy
behaviour). The record is geometry only: physical status NOT_QUALIFIED.
"""

import hashlib
import json
import math
import sqlite3
from dataclasses import dataclass, field, replace
from fractions import Fraction
from pathlib import Path

import numpy as np

from core import mesh_identity, model_errors
from . import geometry_arrangement as ga
from . import geometry_knowledge as gk
from . import geometry_normalization as gn
from . import geometry_preprocess as gp
from .planar_contours import ContourTopologyError

VERSION = 'GEOMETRY_INTEGRATION_V1'
PREPARATION_CONTRACT = 'GEOMETRY_MODE_PREPARATION_V1'
VALIDITY_CONTRACT = 'SECTION_VALIDITY_RECORD_V1'
SECTION_VALIDITY = 'SECTION_VALIDITY_V1'
PHYSICAL_STATUS = 'NOT_QUALIFIED'

LEGACY, NORMALIZED, ROBUST = 'legacy', 'normalized', 'robust'
MODES = (LEGACY, NORMALIZED, ROBUST)
DEFAULT_MODE = LEGACY
MODE_LABELS = {LEGACY: 'Eredeti (legacy)', NORMALIZED: 'Normalizált (GR-01)',
               ROBUST: 'Robusztus (GR-02)'}
MODE_RULES = {LEGACY: (), NORMALIZED: tuple(gn.RULE_IDS),
              ROBUST: tuple(gn.RULE_IDS) + tuple(gp.RULE_IDS)}

PLANAR, REFERENCE_PLANE, NONPLANAR = 'planar', 'reference_plane', 'nonplanar'
VALID, EMPTY, REJECTED = 'VALID', 'EMPTY', 'REJECTED'
AMBIGUOUS_MATERIAL = 'AMBIGUOUS_MATERIAL'
WINDING_CONSENSUS = 'WINDING_CONSENSUS'
INVALID_TOPOLOGY = 'INVALID_TOPOLOGY'
DEGENERATE = 'DEGENERATE'
UNRESOLVED = 'UNRESOLVED'
REASONS = (AMBIGUOUS_MATERIAL, WINDING_CONSENSUS, INVALID_TOPOLOGY, DEGENERATE, UNRESOLVED)

_TOPOLOGY_CODES = frozenset({
    # planar_contours.connect_segments
    'SELF_INTERSECTION', 'INTERSECTING_CONTOURS', 'OVERLAPPING_EDGE', 'DUPLICATE_EDGE',
    'BRANCHED_GRAPH', 'OPEN_CHAIN', 'ZERO_LENGTH_EDGE', 'INVALID_ENDPOINT',
    'INVALID_CONTOUR_TOPOLOGY', 'AMBIGUOUS_VERTEX', 'CONTACT',
    # geometry_arrangement verdicts (robust planar pipeline)
    'ARRANGEMENT_TOUCHING_AT_POINT', 'ARRANGEMENT_OPEN_ORIENTED_CHAIN',
    'ARRANGEMENT_AMBIGUOUS_VERTEX', 'ARRANGEMENT_UNORIENTED_SEGMENT',
    'ARRANGEMENT_ZERO_LENGTH_SEGMENT', 'ARRANGEMENT_NOT_VALIDATED', 'ARRANGEMENT_INVALID_INPUT',
    'ARRANGEMENT_ARRANGEMENT_INCONSISTENT',
    # nonplanar_layers flags; model refusal raised only for a mesh that is not a closed
    # 2-manifold (nonplanar_model_validity)
    'OPEN_OR_BRANCHED', 'XY_COLLISION', 'UNSUPPORTED_MESH'})
_DEGENERATE_CODES = frozenset({'DEGENERATE_SLICE', 'DEGENERATE_CONTOUR', 'COINCIDENT_FACE',
                               'TANGENT_POINT', 'TANGENT_EDGE', 'TANGENT_LOOP'})

RULE = {
    'rule': SECTION_VALIDITY, 'level': 'section', 'action': 'CLASSIFY',
    'defect': 'a section accepted by one slicer and rejected by another (different validity '
              'semantics for planar, reference-plane and nonplanar sections)',
    'detection': 'normalized/robust mode: native status AND the planar section pipeline of the '
                 'mode (reference plane: on the mesh in the plane frame; nonplanar robust: '
                 'winding consensus of the rings against their source faces on the surface '
                 'patch)',
    'accept_if': ['native status valid', 'the section rules of the mode accept the section '
                  '(every region winding 0 or 1 in robust mode)'],
    'reject_if': ['AMBIGUOUS_MATERIAL', 'WINDING_CONSENSUS', 'INVALID_TOPOLOGY', 'DEGENERATE',
                  'UNRESOLVED (a native rejection is never upgraded)'],
    'tolerance': 'tau of the model (planar contour tolerance); predicates of the section rules',
    'deviation_bound_mm': '0 (classification only; the displayed section is the native one)',
    'topology': 'unchanged (classification only)'}
INTRODUCED_BY = {**{r: 'GEOMETRY-REPAIR-01' for r in gn.RULE_IDS},
                 **{r: 'GEOMETRY-REPAIR-02' for r in gp.RULE_IDS},
                 SECTION_VALIDITY: 'GEOMETRY-INTEGRATION-01'}


def knowledge_records():
    """GEOMETRY-REPAIR-01 + GEOMETRY-REPAIR-02 catalogue (unchanged) + SECTION_VALIDITY_V1."""
    return gp.knowledge_records() + [json.loads(json.dumps(RULE))]


def check_mode(mode):
    if mode not in MODES:
        raise ValueError(f'unknown geometry mode {mode!r}; one of {", ".join(MODES)}')
    return mode


def reason_of(codes):
    """Reason class of a rejection from its codes (most specific first)."""
    codes = set(codes)
    if 'ARRANGEMENT_AMBIGUOUS_MATERIAL' in codes:
        return AMBIGUOUS_MATERIAL
    if 'WINDING_CONSENSUS' in codes:
        return WINDING_CONSENSUS
    if codes & _TOPOLOGY_CODES:
        return INVALID_TOPOLOGY
    if codes & _DEGENERATE_CODES:
        return DEGENERATE
    return UNRESOLVED


def _record(slicer, mode, *, native_status, verdict, codes=(), native_usable=None,
            checks=(), level=None, details=None, usable=None):
    codes = sorted(set(codes))
    return {'contract': VALIDITY_CONTRACT, 'version': VERSION, 'rule': SECTION_VALIDITY,
            'slicer': slicer, 'mode': mode, 'native_status': native_status,
            'native_usable': native_usable, 'checks': list(checks), 'verdict': verdict,
            'reason': reason_of(codes) if verdict == REJECTED else None, 'codes': codes,
            'usable': bool(verdict == VALID if usable is None else usable),
            'level': level or {}, 'details': details or {},
            'physical_status': PHYSICAL_STATUS}


def _codes(exc):
    return sorted({d.get('code') for d in getattr(exc, 'diagnostics', ()) or ()
                   if isinstance(d, dict) and d.get('code')})


# ------------------------------------------------------------------ preparation
def file_source(path):
    path = Path(path)
    return {'file': path.name, 'file_sha256': mesh_identity.file_sha256(path)}


def _identity(mesh):
    return {'representation_sha256': mesh_identity.representation_sha256(mesh),
            'geometry_sha256': mesh_identity.geometry_sha256(mesh)}


@dataclass
class GeometryPreparation:
    """What every slicer receives in one geometry mode."""

    mode: str
    mesh: object
    original: object
    record: dict
    policy: object = None
    prepared: object = field(default=None, repr=False)      # gp.PreparedGeometry (robust)
    _mesh_data: object = field(default=None, repr=False)

    @property
    def decision(self):
        return self.record['decision']

    @property
    def policy_sha256(self):
        return None if self.policy is None else self.policy.sha256()

    def section_normalizer(self):
        """A fresh section rule object of this mode (None in legacy mode)."""
        if self.mode == NORMALIZED:
            return gn.SectionNormalizer(self.policy)
        if self.mode == ROBUST:
            return gp.RobustSectionNormalizer(self.policy)
        return None

    def planar_kwargs(self):
        normalizer = self.section_normalizer()
        return {} if normalizer is None else {'section_normalization': normalizer}

    def mesh_data(self):
        """``reference_plane_slicing.MeshData`` of ``mesh`` (reference-plane / nonplanar)."""
        if self._mesh_data is None:
            if self.prepared is not None:
                self._mesh_data = self.prepared.mesh_data()
            else:
                from . import reference_plane_slicing as rps
                self._mesh_data = rps.prepare_mesh(self.mesh)
        return self._mesh_data

    def identity(self):
        """Original / prepared geometry identities (computed lazily in legacy mode)."""
        if self.record.get('original') is None:
            ident = _identity(self.mesh)
            self.record['original'] = ident
            self.record['prepared'] = {**ident, 'is_original_object': True}
        source = self.record.get('source') or {}
        return {'mode': self.mode, 'policy_sha256': self.policy_sha256,
                'file_sha256': source.get('file_sha256'),
                'original_geometry_sha256': self.record['original']['geometry_sha256'],
                'prepared_geometry_sha256': self.record['prepared']['geometry_sha256']}

    def reference_plane_validator(self):
        """Callable ``(mesh_data, slice_result) -> (slice_result', record)`` for the GUI and
        scripts; None in legacy mode (native behaviour, nothing replaced)."""
        if self.mode == LEGACY:
            return None
        return SectionValidator(self.mode, self.policy)

    def section_service(self, **options):
        """ADAPT-01.5: the corrections of failed sections under the rules of this mode."""
        from .section_service import SectionService
        return SectionService(mode=self.mode, policy=self.policy, **options)

    def summary_text(self):
        """Short Hungarian status line."""
        label = MODE_LABELS[self.mode]
        if self.mode == LEGACY:
            return f'Geometria: {label} – nincs előfeldolgozás.'
        decision = {'UNCHANGED': 'változatlan', 'CHANGED': 'javítva', 'ACCEPTED': 'javítva',
                    'REJECTED': 'javítás elvetve (eredeti háló)'}.get(self.decision,
                                                                      self.decision)
        deviation = self.record.get('max_mesh_deviation_mm') or 0.0
        return (f'Geometria: {label} – háló {decision}'
                + (f', eltérés ≤ {deviation:.3g} mm' if deviation else '') + '.')


def prepare(mesh, mode=DEFAULT_MODE, *, source=None, policy=None):
    """Prepare ``mesh`` (trimesh-like; never modified) for ``mode``."""
    check_mode(mode)
    base = {'contract': PREPARATION_CONTRACT, 'version': VERSION, 'mode': mode,
            'rules': list(MODE_RULES[mode]), 'source': source,
            'physical_status': PHYSICAL_STATUS}
    if mode == LEGACY:
        if policy is not None:
            raise ValueError('legacy mode takes no policy')
        record = {**base, 'decision': 'NOT_APPLIED', 'policy_sha256': None, 'original': None,
                  'prepared': None, 'max_mesh_deviation_mm': 0.0}
        return GeometryPreparation(LEGACY, mesh, mesh, record)
    if mode == NORMALIZED:
        policy = (gn.NormalizationPolicy() if policy is None else policy).validate()
        normalized, mesh_record = gn.normalize_mesh(mesh, policy)
        record = {**base, 'decision': 'CHANGED' if mesh_record['changed'] else 'UNCHANGED',
                  'policy': policy.to_json(), 'policy_sha256': policy.sha256(),
                  'original': mesh_record['original'],
                  'prepared': {**mesh_record['normalized'],
                               'is_original_object': normalized is mesh},
                  'max_mesh_deviation_mm': float(mesh_record['max_deviation_mm']),
                  'mesh_normalization': mesh_record}
        return GeometryPreparation(NORMALIZED, normalized, mesh, record, policy)
    policy = (gp.RobustnessPolicy() if policy is None else policy).validate()
    prepared = gp.prepare_geometry(mesh, policy, source=source)        # raises if invalid
    pre = prepared.record
    record = {**base, 'decision': pre['decision'], 'policy': pre['policy'],
              'policy_sha256': pre['policy_sha256'], 'original': pre['original'],
              'prepared': pre['prepared'],
              'max_mesh_deviation_mm': float(pre['max_mesh_deviation_mm']), 'preprocess': pre}
    return GeometryPreparation(ROBUST, prepared.mesh, mesh, record, policy, prepared)


def prepare_file(path, mode=DEFAULT_MODE, *, policy=None):
    """``core.mesh_io.load_stl`` + file identity + ``prepare``."""
    from core.mesh_io import load_stl
    path = Path(path)
    mesh = load_stl(path)
    return prepare(mesh, mode, source=file_source(path), policy=policy)


# ------------------------------------------------------------------ planar
def _planar_checks(mode):
    return ['connect_segments'] + {LEGACY: [], NORMALIZED: ['SectionNormalizer'],
                                   ROBUST: ['RobustSectionNormalizer']}[mode]


def planar_validity(mode, *, error=None, layers=None):
    """Model-level record of a planar slicer run (``generate_planar_segments`` raises at the
    first rejected section, so a REJECTED record names that layer). Only a
    ``ContourTopologyError`` is a verdict on a section; any other error is a ``TypeError``."""
    check_mode(mode)
    if error is None:
        return _record(PLANAR, mode, native_status='VALID', verdict=VALID,
                       checks=_planar_checks(mode), level={'layers': layers})
    if not isinstance(error, ContourTopologyError):
        raise TypeError(f'not a section verdict: {type(error).__name__}')
    diagnostics = [d for d in error.diagnostics if isinstance(d, dict)]
    first = diagnostics[0] if diagnostics else {}
    return _record(PLANAR, mode, native_status='ContourTopologyError', verdict=REJECTED,
                   codes=_codes(error) or ['ContourTopologyError'], checks=_planar_checks(mode),
                   level={'layer': first.get('layer'), 'slice_z_mm': first.get('slice_z_mm')},
                   details={'message': str(error)[:300]})


# ------------------------------------------------------------------ reference plane
def plane_frame_triangles(mesh_data, plane):
    """Triangles of ``mesh_data`` in the plane frame (u, v, signed distance): the very
    expressions of ``rps.slice_mesh`` (``to_plane_coords`` and ``signed_distance``)."""
    vertices = mesh_data.vertices
    frame = np.column_stack((plane.to_plane_coords(vertices), plane.signed_distance(vertices)))
    return frame[mesh_data.faces]


def section_rings(mesh_data, plane, normalizer):
    """``(rings, candidate faces, tau)``: the planar section pipeline (``slicer._slice_contours``)
    on the mesh in the frame of ``plane``; raises ``ContourTopologyError``. The candidates are
    exactly the triangles that can give a cut or a point event (|w| <= epsilon or crossing)."""
    from core import slicer
    tau = gn.contour_tolerance(mesh_data.bounds)
    epsilon = tau * 0.1
    triangles = plane_frame_triangles(mesh_data, plane)
    w = triangles[:, :, 2]
    candidates = triangles[(w.min(axis=1) <= epsilon) & (w.max(axis=1) >= -epsilon)]
    try:
        rings = slicer._slice_contours(candidates, 0.0, tau, preserve_order=False,
                                       diagnostic_z=plane.z_level_mm,
                                       section_normalization=normalizer)
    except ContourTopologyError as exc:
        exc.candidate_faces = int(len(candidates))
        raise
    return rings, int(len(candidates)), tau


class SectionValidator:
    """Reference-plane sections under the planar section rules of one mode."""

    def __init__(self, mode, policy=None):
        self.mode = check_mode(mode)
        if mode == LEGACY:
            raise ValueError('legacy mode has no added section check')
        self.policy = policy
        self.calls = 0

    def _normalizer(self):
        if self.mode == NORMALIZED:
            return gn.SectionNormalizer(self.policy or gn.NormalizationPolicy())
        return gp.RobustSectionNormalizer(self.policy)

    def record(self, mesh_data, result):
        return reference_plane_validity(self.mode, mesh_data, result,
                                        normalizer=self._normalizer())

    def __call__(self, mesh_data, result):
        """``(slice_result', record)``: a REJECTED section gets ``usable=False`` and one
        warning in a NEW SliceResult (cached results are never mutated)."""
        self.calls += 1
        record = self.record(mesh_data, result)
        return apply_to_slice_result(result, record), record


def reference_plane_validity(mode, mesh_data, result, *, normalizer=None):
    """``SECTION_VALIDITY_V1`` record of one ``rps.SliceResult`` of ``mesh_data``."""
    from . import reference_plane_slicing as rps
    check_mode(mode)
    plane = result.plane
    level = {'plane_index': plane.plane_index, 'direction_index': plane.direction_index,
             'tilt_deg': plane.tilt_deg, 'z_level_mm': plane.z_level_mm}
    native, native_usable = result.status, bool(result.usable)
    native_verdict = {rps.VISIBLE_SLICE: VALID, rps.MULTI_CONTOUR_SLICE: VALID,
                      rps.EMPTY_SLICE: EMPTY}.get(native, REJECTED)
    native_codes = [] if native_verdict != REJECTED else [native]
    if mode == LEGACY or native_verdict != VALID:
        return _record(REFERENCE_PLANE, mode, native_status=native, verdict=native_verdict,
                       codes=native_codes, native_usable=native_usable, checks=['native'],
                       level=level, usable=native_usable)
    if normalizer is None:
        normalizer = (gn.SectionNormalizer() if mode == NORMALIZED
                      else gp.RobustSectionNormalizer())
    checks = ['native', 'planar_section_pipeline:' + type(normalizer).__name__]
    details = {'tau_mm': gn.contour_tolerance(mesh_data.bounds), 'candidate_faces': 0}
    try:
        rings, details['candidate_faces'], _ = section_rings(mesh_data, plane, normalizer)
    except ContourTopologyError as exc:
        details['candidate_faces'] = exc.candidate_faces
        details['section_rules'] = _normalizer_summary(normalizer)
        return _record(REFERENCE_PLANE, mode, native_status=native, verdict=REJECTED,
                       codes=_codes(exc), native_usable=native_usable, checks=checks,
                       level=level, details=details, usable=False)
    details.update(rings=len(rings), section_rules=_normalizer_summary(normalizer))
    return _record(REFERENCE_PLANE, mode, native_status=native, verdict=VALID,
                   native_usable=native_usable, checks=checks, level=level, details=details,
                   usable=native_usable)


def _normalizer_summary(normalizer):
    data = normalizer.to_json()
    if 'winding_consensus_audit' in data:
        audit = data['winding_consensus_audit']
        return {'events': len(data['section_normalization']['events']),
                'winding_consensus': {k: audit[k] for k in ('sections', 'consistent',
                                                            'failed')},
                'arrangement': data['arrangement']['counts']}
    return {'events': len(data['events'])}


def apply_to_slice_result(result, record):
    """A new SliceResult: unchanged when the record keeps it usable, else ``usable=False``
    and one warning naming the unified verdict."""
    if record['usable'] == bool(result.usable) or record['verdict'] != REJECTED:
        return result
    warning = (f'{MODE_LABELS[record["mode"]]}: a metszet érvénytelen – {record["reason"]} '
               f'({", ".join(record["codes"])})')
    return replace(result, usable=False, warnings=list(result.warnings) + [warning])


def apply_to_layer_sequence(sequence, validator, mesh_data):
    """Unified validity of every layer of a validated ``rls.LayerSequence``: a REJECTED section
    adds the flag ``SECTION_<reason>`` and turns GEOMETRY_OK into UNRESOLVED (the rls status of
    a section that cannot be checked); GEOMETRY_INVALID stays. Returns the records.

    ADAPT-01.1 (robust mode): a layer whose small overlap is united keeps its status and gets
    the united section; its record here stays the verdict on the original section. ADAPT-01.4:
    the same for a layer whose contour graph was rebuilt. GEOMETRY-REPAIR-03: the same for its
    two steps, if the pairs of the layer also hold with the new section. Which correction is
    tried, and in what order: ``section_service``."""
    from . import reference_layer_sequence as rls
    from . import section_corrections as sc
    from . import section_service
    corrections = sequence.params.corrections
    unite = corrections.unite_small_overlaps and validator.mode == ROBUST
    records, united = [], []
    for layer in sequence.layers:
        made = sc.proven(layer)
        record = validator.record(mesh_data, layer.planned_slice_result if made
                                  else layer.slice_result)
        records.append(record)
        if layer.section_corrections.get(sc.SMALL_OVERLAP_UNION, {}).get('status') == sc.ACCEPTED:
            united.append(record['level'])          # applied to the sequence before
            continue
        if made:
            continue
        if record['verdict'] == REJECTED and layer.slice_result.status in (
                'VISIBLE_SLICE', 'MULTI_CONTOUR_SLICE'):
            section = section_service.correct_rejected(
                mesh_data, layer.slice_result, record['reason'], corrections,
                layer.section_corrections, robust=validator.mode == ROBUST,
                policy=getattr(validator, 'policy', None))
            if section is not None:
                before = layer.planned_slice_result, layer.slice_result
                layer.planned_slice_result = layer.planned_slice_result or layer.slice_result
                layer.slice_result = section
                refused = [r for r in (layer.section_corrections.get(k, {}) for k in (
                    sc.ORIENTATION_RETRY, sc.LOCAL_CONTOUR_REPAIR)) if r.get('status') == sc.ACCEPTED]
                if not refused or rls.pairs_hold(sequence, layer.index):
                    if not sc.proven(layer):
                        united.append(record['level'])
                    continue
                layer.planned_slice_result, layer.slice_result = before
                refused[0].update(status=sc.REFUSED, reason='LAYER_PAIR_NOT_VALID')
            flag = 'SECTION_' + record['reason']
            if flag not in layer.warning_flags:
                layer.warning_flags = list(layer.warning_flags) + [flag]
            if layer.geometric_status == rls.GEOMETRY_OK:
                layer.geometric_status = rls.UNRESOLVED
    sequence.section_validity = {'mode': validator.mode, 'rule': SECTION_VALIDITY,
                                 'rejected_layers': [r['level'] for r in records
                                                     if r['verdict'] == REJECTED]}
    if unite:
        sequence.section_validity['united_layers'] = united
    return records


# ------------------------------------------------------------------ nonplanar
def _orientation_sign(triangle, a, b, normal):
    """sign((f x (b - a)) . m), f the face normal of ``triangle`` (vertex order), m the
    surface normal; float when clear, else exact (Fractions of the stored floats)."""
    t = np.asarray(triangle, dtype=float)
    f = np.cross(t[1] - t[0], t[2] - t[0])
    d = np.asarray(b, dtype=float) - np.asarray(a, dtype=float)
    m = np.asarray(normal, dtype=float)
    value = float(np.dot(np.cross(f, d), m))
    scale = float(np.abs(f).sum() * np.abs(d).sum() * np.abs(m).sum())
    if math.isfinite(value) and abs(value) > 1e-9 * scale:
        return 1 if value > 0 else -1
    T = [[Fraction(float(c)) for c in row] for row in t.tolist()]
    e1 = [T[1][k] - T[0][k] for k in range(3)]
    e2 = [T[2][k] - T[0][k] for k in range(3)]
    F = [e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2],
         e1[0] * e2[1] - e1[1] * e2[0]]
    D = [Fraction(float(b[k])) - Fraction(float(a[k])) for k in range(3)]
    M = [Fraction(float(c)) for c in m.tolist()]
    C = [F[1] * D[2] - F[2] * D[1], F[2] * D[0] - F[0] * D[2], F[0] * D[1] - F[1] * D[0]]
    exact = sum(C[k] * M[k] for k in range(3))
    return (exact > 0) - (exact < 0)


def nonplanar_layer_validity(mode, layer, mesh_data, profile, *, tolerance=None):
    """``SECTION_VALIDITY_V1`` record of one ``nonplanar_layers.NonplanarLayer``."""
    from . import nonplanar_layers as npl
    check_mode(mode)
    level = {'layer_index': layer.index, 'offset_mm': layer.offset_mm,
             'layer_id': layer.layer_id}
    if layer.status == npl.EMPTY:
        return _record(NONPLANAR, mode, native_status=layer.status, verdict=EMPTY,
                       checks=['native'], level=level)
    if layer.status != npl.VALID:
        codes = list(layer.flags) + [d.get('code') for d in layer.diagnostics
                                     if isinstance(d, dict) and d.get('code')]
        return _record(NONPLANAR, mode, native_status=layer.status, verdict=REJECTED,
                       codes=codes or [layer.status], checks=['native'], level=level)
    if mode != ROBUST:
        return _record(NONPLANAR, mode, native_status=layer.status, verdict=VALID,
                       checks=['native'], level=level)
    tau = gn.contour_tolerance(mesh_data.bounds) if tolerance is None else float(tolerance)
    faces, vertices = mesh_data.faces, mesh_data.vertices
    dx, dy = profile.direction
    rings, oriented, unoriented = [], [], 0
    for contour in layer.contours:
        xyz = contour.xyz
        n = len(xyz)
        rings.append([tuple(float(c) for c in p) for p in contour.xy])
        for i in range(n):
            a, b = xyz[i], xyz[(i + 1) % n]
            slope = profile.slopes[int(contour.segment_patch[i])]
            normal = (-slope * dx, -slope * dy, 1.0)
            sign = _orientation_sign(vertices[faces[int(contour.segment_face[i])]], a, b, normal)
            pa, pb = (float(a[0]), float(a[1])), (float(b[0]), float(b[1]))
            if sign == 0:
                unoriented += 1
            oriented.append((pa, pb) if sign >= 0 else (pb, pa))
    audit = ga.ring_orientation_audit(rings, oriented, tau)
    consistent = bool(audit['consistent']) and not unoriented
    details = {'tau_mm': tau, 'rings': len(rings), 'unoriented_segments': unoriented,
               **{k: audit[k] for k in ('along', 'against', 'unmatched')}}
    if consistent:
        return _record(NONPLANAR, mode, native_status=layer.status, verdict=VALID,
                       checks=['native', gp.WINDING_CONSENSUS_AUDIT], level=level,
                       details=details)
    return _record(NONPLANAR, mode, native_status=layer.status, verdict=REJECTED,
                   codes=['WINDING_CONSENSUS'], checks=['native', gp.WINDING_CONSENSUS_AUDIT],
                   level=level, details=details)


def nonplanar_model_validity(mode, error):
    """Record of a nonplanar build that refused the whole model (``NonplanarError``, e.g.
    UNSUPPORTED_MESH: not a closed 2-manifold): REJECTED for every section of the model; the
    native status (UNRESOLVED) is kept and never upgraded. Any other error: ``TypeError``."""
    from . import nonplanar_layers as npl
    check_mode(mode)
    if not isinstance(error, npl.NonplanarError):
        raise TypeError(f'not a nonplanar refusal: {type(error).__name__}')
    return _record(NONPLANAR, mode, native_status=error.status, verdict=REJECTED,
                   codes=[error.code], checks=['native'], level={'model': True},
                   details={'message': str(error)[:300],
                            'diagnostics': {k: v for k, v in error.diagnostics.items()
                                            if isinstance(v, (str, int, float))}})


def nonplanar_sequence_validity(mode, sequence, mesh_data, profile):
    return [nonplanar_layer_validity(mode, layer, mesh_data, profile)
            for layer in sequence.layers]


# ------------------------------------------------------------------ knowledge
def observations(preparation, *, section=None, validity=(), model=None, status=None,
                 first_fault=None, perimeter=None):
    """``add_observation`` keyword sets (without task / source) of one preparation, its
    section rule record, any SECTION_VALIDITY_V1 records and (``perimeter``) the
    ``PerimeterNormalizer`` record of the planar run."""
    mode = preparation.mode
    if mode == ROBUST:
        out = gk.observations_from_preprocess(preparation.record['preprocess'], section,
                                              model=model, status=status,
                                              first_fault=first_fault)
    elif mode == NORMALIZED:
        source = preparation.record.get('source') or {}
        out = gk.observations_from_normalization(
            preparation.record['mesh_normalization'], section, model=model, status=status,
            first_fault=first_fault, file_sha256=source.get('file_sha256'))
    else:
        ident = preparation.identity()
        out = [{'model': model, 'model_file_sha256': ident['file_sha256'],
                'original_geometry_sha256': ident['original_geometry_sha256'],
                'prepared_geometry_sha256': ident['prepared_geometry_sha256'],
                'policy_sha256': None, 'rule_id': None, 'outcome': status or 'LEGACY',
                'evidence': {'kind': 'model', 'first_fault': first_fault}}]
    base = {k: out[0][k] for k in ('model', 'model_file_sha256', 'original_geometry_sha256',
                                   'prepared_geometry_sha256', 'policy_sha256')}
    for record in validity:
        level = record.get('level') or {}
        out.append(dict(base, rule_id=SECTION_VALIDITY,
                        outcome=record['verdict'] + ('_' + record['reason']
                                                     if record.get('reason') else ''),
                        layer=level.get('layer', level.get('layer_index')),
                        slice_z_mm=level.get('slice_z_mm', level.get('z_level_mm')),
                        evidence={k: record[k] for k in ('slicer', 'native_status', 'checks',
                                                         'codes', 'usable', 'level',
                                                         'details')}))
    if perimeter is not None:
        from . import perimeter_normalization as pn
        out += pn.observations(perimeter, **{k: base[k] for k in base if k != 'policy_sha256'})
    for item in out:
        item['mode'] = mode
    return out


def collect(store, preparation, *, task, source_ref, tool, section=None, validity=(),
            model=None, status=None, first_fault=None, code=None, perimeter=None):
    """Explicit collection into a ``GeometryKnowledgeStore``: catalogue, parameter set, one
    provenance record and the observations, in one transaction. Returns counts; repeated
    evidence adds nothing but a provenance link."""
    items = observations(preparation, section=section, validity=validity, model=model,
                         status=status, first_fault=first_fault, perimeter=perimeter)
    parameters = []
    if preparation.policy is not None:
        parameters.append((mode_policy_kind(preparation.mode), preparation.policy.to_json(),
                           preparation.policy_sha256))
    if perimeter is not None:
        from . import perimeter_normalization as pn
        parameters.append((pn.POLICY_KIND, perimeter['policy'], perimeter['policy_sha256']))
    return _store(store, items, parameters, task=task, source_ref=source_ref, tool=tool,
                  code=code, perimeter=perimeter is not None)


def _store(store, items, parameters, *, task, source_ref, tool, code, perimeter=False):
    rules = {'inserted': 0, 'unchanged': 0}
    with store.transaction():
        catalogue = [([entry], INTRODUCED_BY[entry['rule']]) for entry in knowledge_records()]
        if perimeter:
            from . import perimeter_normalization as pn
            catalogue.append((pn.knowledge_records(), pn.INTRODUCED_BY))
        for entries, introduced_by in catalogue:
            result = store.register_rules(entries, introduced_by)
            rules = {k: rules[k] + result[k] for k in rules}
        for kind, values, digest in parameters:
            store.register_parameters(kind, values, expected_sha256=digest)
        collection_id = store.collection(task=task, source_ref=source_ref, tool=tool,
                                         code={'integration': VERSION, **(code or {})})
        new = sum(store.add_observation(task=task, source_ref=source_ref,
                                        collection_id=collection_id, **item)
                  for item in items)
    return {'rules': rules, 'collection_id': collection_id, 'observations': len(items),
            'observations_added': new, 'observations_already_known': len(items) - new}


def rejection(path, mode, error):
    """What can be recorded of an STL that ``prepare_file(path, mode)`` refused with ``error``;
    None if that is not a geometry verdict of a validated mode. A verdict is a
    ``model_errors.ModelGeometryError`` with verified codes: never a bare ``ValueError``, an
    unreadable or malformed file, a storage or a program error."""
    path = Path(path)
    codes = model_errors.geometry_codes(error)
    if mode == LEGACY or not codes:
        return None
    try:
        source = file_source(path)
    except OSError:
        return None
    return {'mode': check_mode(mode), 'source': source, 'model': path.name,
            'error': type(error).__name__, 'codes': list(codes), 'message': str(error)[:300],
            'preprocess': error.record if isinstance(error, gp.GeometryPreprocessError)
            else None}


def collect_rejection(store, rejected, *, task, source_ref, tool, code=None):
    """Store one ``rejection`` record like ``collect`` does (same counts)."""
    base = {'mode': rejected['mode'], 'model': rejected['model'],
            'model_file_sha256': rejected['source']['file_sha256']}
    record, parameters = rejected['preprocess'], []
    if record is not None:
        items = [{**item, **base} for item in gk.observations_from_preprocess(
            record, model=rejected['model'])]
        parameters.append((mode_policy_kind(ROBUST), record['policy'],
                           record['policy_sha256']))
    else:
        items = [{**base, 'rule_id': None, 'outcome': REJECTED,
                  'evidence': {'kind': 'model', 'first_fault': None,
                               **{k: rejected[k] for k in ('error', 'codes', 'message')}}}]
    return _store(store, items, parameters, task=task, source_ref=source_ref, tool=tool,
                  code=code)


def mode_policy_kind(mode):
    return {NORMALIZED: 'GEOMETRY_NORMALIZATION_POLICY', ROBUST: 'GEOMETRY_ROBUSTNESS_POLICY'
            }.get(mode, 'NONE')


def lookup(store_path, geometry_sha256):
    """Read-only retrieval for the GUI: summary of a geometry, or None (no readable store, no
    observation). Never creates or modifies the store."""
    path = Path(store_path)
    if not path.is_file():
        return None
    try:
        with gk.GeometryKnowledgeStore.open_readonly(path) as store:
            summary = store.geometry_summary(geometry_sha256=geometry_sha256)
    except (gk.KnowledgeStoreError, sqlite3.Error, OSError, ValueError):
        return None                            # also a damaged file: the GUI goes on
    return summary if summary['observations'] else None


def module_sha256():
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
