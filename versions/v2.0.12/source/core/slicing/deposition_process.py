"""Plate-frame deposition quantities for PATH-BRIDGE-01B.

The supported model uses a straight bead-top segment over an explicitly
present horizontal support surface. A convex footprint test applies to the
whole segment. The tilted case reports a geometric axial height interval when
available, with deposition unresolved until directional support is established.

FUNCTIONAL-DEMO-03 (opt-in; the default inputs give bit-identical results and records):

* Cross-section semantics. ``ProcessParams.cross_section_model`` may also name a
  TASK-MATH-06 model (``RECTANGULAR_V1``, ``ROUNDED_RECTANGULAR_V1``). Volume and filament
  then come from the M06 kernel (``extrusion_math.CrossSection``, h = planned mean height),
  the same function the planar slicer uses for its E, so a toolpath and its process estimate
  share one material model. ``RECTANGULAR_BEAD_V1`` (default) keeps its own expression.
  The collision prism of a bead stays the rectangular ``deposition_geometry.BeadSegment``
  (it encloses the M06 stadium, so it is an envelope for collision only).
* Prior-bead support. ``PriorBeadSupport`` is the horizontal plane of the top faces of
  previously ACCEPTED beads (the caller registers only accepted material). It is decided
  with the TASK-MATH-19 rule FULL_BOTTOM_FACE_COVER_V1, using the M19 convex-subtraction
  helpers unchanged: the bead's bottom face must be covered by the union of the faces up to
  pieces no wider than NUMERIC_MARGIN_MM. Faces follow the cross-section model
  (``support_face_width_mm``): width w for the rectangular models, the flat w − h of the M06
  stadium for ROUNDED_RECTANGULAR_V1. The planned face is decided first (PARTIAL_SUPPORT with a
  verified witness ⇒ support_status UNSUPPORTED); then the face enlarged by the continuous tip
  bound must be covered as well (otherwise SUPPORT_UNKNOWN). Unlike the flat-plate footprint
  test, the rule covers the bead's bottom face only, not the nozzle neighbourhood.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
from numbers import Real
from typing import Optional, Tuple

import numpy as np

from . import extrusion_math as _m06          # TASK-MATH-06 cross-section kernel


PROCESS_VERSION = 'FLAT_SUPPORT_RECTANGULAR_BEAD_V1'
RECTANGULAR_BEAD = 'RECTANGULAR_BEAD_V1'
CONTACT_RULE = 'LOCAL_TIP_TO_BEAD_TOP_V1'
INTERPOLATION = 'JOINT_LINEAR_5D'
ESTIMATED = 'ESTIMATED'
DEPOSITION_UNRESOLVED = 'DEPOSITION_UNRESOLVED'
BLOCKED_PROCESS_PARAMETERS = 'BLOCKED_PROCESS_PARAMETERS'
ZERO_LENGTH = 'ZERO_LENGTH'
NUMERIC_MARGIN_MM = 1e-9
# FUNCTIONAL-DEMO-03 (opt-in)
M06_MODELS = (_m06.RECTANGULAR_V1, _m06.ROUNDED_RECTANGULAR_V1)
CROSS_SECTION_MODELS = (RECTANGULAR_BEAD,) + M06_MODELS
PRIOR_BEAD_SUPPORT = 'PRIOR_ACCEPTED_BEAD_TOP_FACES_V1'
SUPPORT_COVER_RULE = 'FULL_BOTTOM_FACE_COVER_V1'          # TASK-MATH-19 rule, reused
MAX_SUPPORT_PIECES = 4096                                 # TASK-MATH-19 DepositionPolicy default

Interval = Tuple[float, float]


def _finite_real(value):
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _vector(values, size):
    try:
        items = tuple(values)
    except TypeError:
        return None
    if len(items) != size or not all(_finite_real(value) for value in items):
        return None
    return tuple(float(value) for value in items)


@dataclass(frozen=True)
class ProcessParams:
    """Explicit modeled inputs. None marks a missing process measurement or value."""

    nozzle_diameter_mm: Optional[float] = None
    extrusion_width_mm: Optional[float] = None
    layer_height_mm: Optional[float] = None
    filament_diameter_mm: Optional[float] = None
    tip_clearance_mm: Optional[float] = None
    layer_height_tolerance_mm: float = 0.01
    tip_clearance_tolerance_mm: float = 0.01
    max_orientation_error_deg: float = 0.1
    cross_section_model: str = RECTANGULAR_BEAD
    contact_rule: str = CONTACT_RULE
    interpolation: str = INTERPOLATION

    def invalid_parameters(self):
        positive = ('nozzle_diameter_mm', 'extrusion_width_mm', 'layer_height_mm',
                    'filament_diameter_mm')
        nonnegative = ('tip_clearance_mm', 'layer_height_tolerance_mm',
                       'tip_clearance_tolerance_mm', 'max_orientation_error_deg')
        invalid = []
        for name in positive + nonnegative:
            value = getattr(self, name)
            if (not _finite_real(value) or value < 0 or
                    (name in positive and value == 0)):
                invalid.append(name)
        if ('max_orientation_error_deg' not in invalid and
                self.max_orientation_error_deg >= 90.0):
            invalid.append('max_orientation_error_deg')
        for name, supported in (('cross_section_model', CROSS_SECTION_MODELS),
                                ('contact_rule', (CONTACT_RULE,)),
                                ('interpolation', (INTERPOLATION,))):
            if getattr(self, name) not in supported:
                invalid.append(name)
        return tuple(invalid)

    def to_json(self):
        fields = asdict(self)
        for name, value in fields.items():
            if _finite_real(value):
                fields[name] = float(value)
            elif value is not None and not isinstance(value, (str, bool)):
                fields[name] = str(value)
        return {
            **fields, 'version': PROCESS_VERSION,
            'extrusion_unit': 'mm_filament', 'volume_unit': 'mm3',
            'distance_frame': 'plate_mm_z_up',
        }


@dataclass(frozen=True)
class FlatSupport:
    """Known present support face with a rectangular XY domain in plate coordinates."""

    z_mm: float
    bounds_xy_mm: Tuple[float, float, float, float]  # xmin, ymin, xmax, ymax
    source_id: str

    def __post_init__(self):
        bounds = _vector(self.bounds_xy_mm, 4)
        if (not _finite_real(self.z_mm) or bounds is None or
                not bounds[0] < bounds[2] or not bounds[1] < bounds[3] or
                not isinstance(self.source_id, str) or not self.source_id.strip()):
            raise ValueError('FlatSupport requires a finite face and its source identifier')
        object.__setattr__(self, 'z_mm', float(self.z_mm))
        object.__setattr__(self, 'bounds_xy_mm', bounds)

    def to_json(self):
        return {**asdict(self), 'frame': 'plate_mm_z_up', 'kind': 'FLAT_RECTANGLE_V1'}


def support_face_width_mm(cross_section_model, width_mm, height_mm):
    """Width of the flat top (and bottom) face of a straight bead of this cross-section model:
    w for the rectangular models; w − h for the M06 stadium (ROUNDED_RECTANGULAR_V1: a w × h
    rectangle whose sides are half-discs of diameter h), 0 when h ≥ w (no flat face)."""
    if not _finite_real(width_mm) or not _finite_real(height_mm) or width_mm <= 0 \
            or height_mm <= 0:
        raise ValueError('A support face requires a finite, positive width and height')
    if cross_section_model in (RECTANGULAR_BEAD, _m06.RECTANGULAR_V1):
        return float(width_mm)
    if cross_section_model == _m06.ROUNDED_RECTANGULAR_V1:
        return float(width_mm - height_mm) if height_mm < width_mm else 0.0
    raise ValueError(f'Unknown cross-section model: {cross_section_model!r}')


def bead_face_xy(start_xyz, end_xyz, face_width_mm, extension_mm=0.0):
    """CCW XY rectangle of a straight bead face: centreline start → end (lengthened by
    ``extension_mm`` at both ends), ``face_width_mm`` wide."""
    p = np.asarray(start_xyz, dtype=float)[:2]
    q = np.asarray(end_xyz, dtype=float)[:2]
    length = math.hypot(*(q - p))
    if (not np.isfinite(p).all() or not np.isfinite(q).all() or not math.isfinite(length)
            or length == 0.0 or not _finite_real(face_width_mm) or face_width_mm <= 0
            or not _finite_real(extension_mm) or extension_mm < 0):
        raise ValueError('A bead face requires a finite, non-degenerate centreline and width')
    t = (q - p) / length
    side = np.array([-t[1], t[0]]) * (face_width_mm / 2.0)
    p, q = p - t * extension_mm, q + t * extension_mm
    return np.array([p - side, q - side, q + side, p + side])


@dataclass(frozen=True)
class PriorBeadSupport:
    """Top faces of previously ACCEPTED beads in one horizontal plane (plate frame, +Z up).

    ``faces`` = ((operation_id, ((x, y), ...)), ...): convex CCW polygons in the plane
    z = ``z_mm``. Only accepted material may be registered (the caller's evaluation decides
    acceptance); pending, rejected and unresolved beads never support. Build it with
    ``from_beads`` to get the faces of the cross-section model and the plane check."""

    z_mm: float
    faces: Tuple[Tuple[str, Tuple[Tuple[float, float], ...]], ...]
    source_id: str
    max_support_pieces: int = MAX_SUPPORT_PIECES

    def __post_init__(self):
        if (not _finite_real(self.z_mm) or not isinstance(self.source_id, str)
                or not self.source_id.strip() or type(self.max_support_pieces) is not int
                or self.max_support_pieces < 1):
            raise ValueError('PriorBeadSupport requires a finite plane and its source identifier')
        faces, ids = [], set()
        for item in self.faces:
            ident, poly = item
            poly = np.asarray(poly, dtype=float)
            if (not isinstance(ident, str) or not ident or ident in ids or poly.ndim != 2
                    or poly.shape[1] != 2 or len(poly) < 3 or not np.isfinite(poly).all()):
                raise ValueError('Each support face needs a unique identifier and a polygon')
            x, y = poly[:, 0], poly[:, 1]
            if 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) <= 0.0:
                raise ValueError('Support faces must be counter-clockwise with positive area')
            ids.add(ident)
            faces.append((ident, tuple((float(u), float(v)) for u, v in poly)))
        object.__setattr__(self, 'z_mm', float(self.z_mm))
        object.__setattr__(self, 'faces', tuple(faces))
        polys = [np.array(poly) for _, poly in faces]
        object.__setattr__(self, '_polys', polys)
        object.__setattr__(self, '_lo', np.array([p.min(axis=0) for p in polys]).reshape(-1, 2))
        object.__setattr__(self, '_hi', np.array([p.max(axis=0) for p in polys]).reshape(-1, 2))

    @classmethod
    def from_beads(cls, z_mm, beads, source_id, cross_section_model, width_mm):
        """beads = ((operation_id, top_start_xyz, top_end_xyz, height_mm), ...) of ACCEPTED
        straight beads; both top ends must lie in the plane z_mm (|Δz| ≤ NUMERIC_MARGIN_MM).
        A bead without a flat face (stadium with h ≥ w) contributes no face."""
        faces = []
        for ident, start, end, height in beads:
            if max(abs(float(start[2]) - z_mm), abs(float(end[2]) - z_mm)) > NUMERIC_MARGIN_MM:
                raise ValueError(f'Bead {ident} does not lie in the support plane')
            face = support_face_width_mm(cross_section_model, width_mm, height)
            if face > 0.0:
                faces.append((ident, bead_face_xy(start, end, face)))
        return cls(z_mm, tuple(faces), source_id)

    def to_json(self):
        digest = hashlib.sha256(json.dumps(
            [[i, [[float(u).hex(), float(v).hex()] for u, v in p]] for i, p in self.faces],
            separators=(',', ':')).encode('ascii')).hexdigest()
        return {'z_mm': self.z_mm, 'source_id': self.source_id, 'faces': len(self.faces),
                'faces_sha256': digest, 'max_support_pieces': self.max_support_pieces,
                'frame': 'plate_mm_z_up', 'kind': PRIOR_BEAD_SUPPORT,
                'rule': SUPPORT_COVER_RULE, 'material': 'previously accepted beads only'}

    def cover(self, bottom_xy):
        """FULL_BOTTOM_FACE_COVER_V1 (TASK-MATH-19 ``_History.support`` decision on one plane,
        with the M19 helpers): ACCEPTED, REJECTED (verified uncovered witness) or UNRESOLVED."""
        from . import nonplanar_deposition as _m19   # lazy: M19 imports this module
        bottom = np.asarray(bottom_xy, dtype=float)
        margin = NUMERIC_MARGIN_MM
        lo, hi = bottom.min(axis=0), bottom.max(axis=0)
        near = np.flatnonzero(np.all(self._lo <= hi + margin, axis=1)
                              & np.all(lo <= self._hi + margin, axis=1))
        candidates = [(self.faces[i][0], self._polys[i]) for i in near]
        if not candidates:
            return {'status': 'REJECTED', 'reason': 'NO_PRIOR_MATERIAL_BELOW',
                    'covered_fraction': 0.0, 'witness_xy': [float(v) for v in bottom.mean(axis=0)]}
        pieces = [bottom]
        for _, poly in candidates:
            pieces = [part for piece in pieces for part in _m19._subtract(piece, poly)]
            if len(pieces) > self.max_support_pieces:
                return {'status': 'UNRESOLVED', 'reason': 'BUDGET_EXHAUSTED',
                        'support_pieces': len(pieces)}
            if not pieces:
                break
        area = _m19._area(bottom)
        wide = [p for p in pieces if _m19._width(p) > margin]
        residual = math.fsum(_m19._area(p) for p in pieces)
        out = {'candidates': sorted(ident for ident, _ in candidates),
               'bottom_area_xy_mm2': area, 'residual_area_xy_mm2': residual,
               'covered_fraction': max(0.0, 1.0 - residual / area) if area > 0 else None}
        if not wide:
            return {**out, 'status': 'ACCEPTED',
                    'reason': 'FULL_COVER' if not pieces else 'FULL_COVER_WITHIN_MARGIN'}
        witness = max(wide, key=_m19._area).mean(axis=0)
        if _m19._outside_all(witness, [poly for _, poly in candidates]):
            return {**out, 'status': 'REJECTED', 'reason': 'PARTIAL_SUPPORT',
                    'unsupported_area_xy_mm2': math.fsum(_m19._area(p) for p in wide),
                    'witness_xy': [float(v) for v in witness]}
        return {**out, 'status': 'UNRESOLVED', 'reason': 'COVER_WITNESS_UNVERIFIED'}


@dataclass(frozen=True)
class ProcessEvidence:
    status: str
    reason: Optional[str] = None
    material_length_mm: Optional[float] = None
    height_interval_mm: Optional[Interval] = None
    planned_height_mm: Optional[Interval] = None
    tip_clearance_interval_mm: Optional[Interval] = None
    tip_gap_from_support_mm: Optional[Interval] = None
    footprint_padding_mm: Optional[float] = None
    support_source_id: Optional[str] = None
    support_status: str = 'NOT_EVALUATED'
    tip_contact_status: str = 'NOT_EVALUATED'
    volume_mm3: Optional[float] = None
    filament_mm: Optional[float] = None
    invalid_parameters: Tuple[str, ...] = ()
    # FUNCTIONAL-DEMO-03 (opt-in): written only when they differ from the default record
    cross_section_model: str = RECTANGULAR_BEAD
    support_detail: Optional[dict] = None

    def to_json(self):
        fields = asdict(self)
        model = fields.pop('cross_section_model')
        detail = fields.pop('support_detail')
        body = {
            **fields, 'version': PROCESS_VERSION,
            'volume_unit': 'mm3', 'extrusion_unit': 'mm_filament',
            'material_length_frame': 'plate_mm_z_up',
            'cross_section_model': model,
            'process_calibration': 'NOT_QUALIFIED',
        }
        if model != RECTANGULAR_BEAD:
            body['cross_section_kernel'] = _m06.KERNEL_VERSION
        if detail is not None:
            body['support_detail'] = detail
        return body


def evaluate_deposition_segment(params, start_plate_xyz, end_plate_xyz, layer_normal,
                                support=None, *, position_bound_mm=None,
                                orientation_bound_deg=None):
    """Estimate volume and filament for a geometrically supported interval.

    Endpoints describe the planned bead top. The planned tip is displaced by
    tip_clearance_mm along the deposition normal. The caller supplies a
    whole-interval bound for that tip and normal under the selected interpolation.
    Positive evidence uses geometric support only. The emitted-path gate checks
    the machine sweep and the already deposited material independently.
    ``support`` is a FlatSupport or (FUNCTIONAL-DEMO-03) a PriorBeadSupport.
    """
    a = _vector(start_plate_xyz, 3)
    b = _vector(end_plate_xyz, 3)
    normal = _vector(layer_normal, 3)
    model = getattr(params, 'cross_section_model', RECTANGULAR_BEAD)
    model = model if isinstance(model, str) and model in CROSS_SECTION_MODELS else RECTANGULAR_BEAD
    if a is None or b is None or normal is None or math.hypot(*normal) == 0.0:
        return ProcessEvidence(DEPOSITION_UNRESOLVED, 'INVALID_PLATE_FRAME_GEOMETRY',
                               cross_section_model=model)

    length = math.dist(a, b)
    if not math.isfinite(length):
        return ProcessEvidence(DEPOSITION_UNRESOLVED, 'INVALID_PLATE_FRAME_GEOMETRY',
                               cross_section_model=model)
    if length == 0.0:
        return ProcessEvidence(ZERO_LENGTH, 'NO_MATERIAL_TRAVEL', material_length_mm=0.0,
                               volume_mm3=0.0, filament_mm=0.0, cross_section_model=model)

    values = {'material_length_mm': length, 'cross_section_model': model}
    invalid = params.invalid_parameters() if isinstance(params, ProcessParams) else ('params',)
    if invalid:
        return ProcessEvidence(BLOCKED_PROCESS_PARAMETERS, 'MISSING_OR_INVALID_PROCESS_INPUT',
                               invalid_parameters=invalid, **values)
    if not isinstance(support, (FlatSupport, PriorBeadSupport)):
        return ProcessEvidence(DEPOSITION_UNRESOLVED, 'SUPPORT_SURFACE_REQUIRED', **values)
    values['support_source_id'] = support.source_id

    norm = math.hypot(*normal)
    n = tuple(v / norm for v in normal)
    if n[2] <= 0 or abs(sum((y - x) * v for x, y, v in zip(a, b, n))) > NUMERIC_MARGIN_MM:
        return ProcessEvidence(DEPOSITION_UNRESOLVED, 'INVALID_DEPOSITION_DIRECTION', **values)
    # Distance from the bead top to the support along the planned deposition
    # direction. Both the numerator and the path are affine in the segment.
    heights = (a[2] - support.z_mm, b[2] - support.z_mm)
    nominal = tuple(sorted(value / n[2] for value in heights))
    if not all(math.isfinite(height) for height in nominal):
        return ProcessEvidence(DEPOSITION_UNRESOLVED, 'INVALID_SUPPORT_HEIGHT', **values)
    values['planned_height_mm'] = nominal
    if n != (0.0, 0.0, 1.0):
        return ProcessEvidence(DEPOSITION_UNRESOLVED, 'DIRECTIONAL_SUPPORT_UNPROVEN', **values)

    if (not _finite_real(position_bound_mm) or position_bound_mm < 0.0 or
            not _finite_real(orientation_bound_deg) or orientation_bound_deg < 0.0 or
            orientation_bound_deg > params.max_orientation_error_deg):
        return ProcessEvidence(DEPOSITION_UNRESOLVED,
                               'CONTINUOUS_TIP_BOUND_REQUIRED', **values)

    error_mm = position_bound_mm + NUMERIC_MARGIN_MM
    angle_rad = math.radians(orientation_bound_deg)
    normal_cos = math.cos(angle_rad)
    low = nominal[0] - error_mm
    high = (nominal[1] + error_mm) / normal_cos
    if not math.isfinite(low) or not math.isfinite(high):
        return ProcessEvidence(DEPOSITION_UNRESOLVED, 'INVALID_SUPPORT_HEIGHT', **values)
    values['height_interval_mm'] = low, high
    if (low <= 0 or low < params.layer_height_mm - params.layer_height_tolerance_mm or
            high > params.layer_height_mm + params.layer_height_tolerance_mm):
        return ProcessEvidence(DEPOSITION_UNRESOLVED, 'HEIGHT_OUTSIDE_PROCESS_WINDOW', **values)

    clearance = params.tip_clearance_mm
    clearance_interval = clearance - error_mm, clearance + error_mm
    gap = low + clearance, high + clearance / normal_cos
    if not all(math.isfinite(value) for value in (*clearance_interval, *gap)):
        return ProcessEvidence(DEPOSITION_UNRESOLVED, 'INVALID_TIP_GAP', **values)
    values['tip_clearance_interval_mm'] = clearance_interval
    values['tip_gap_from_support_mm'] = gap
    if clearance < error_mm or error_mm > params.tip_clearance_tolerance_mm:
        return ProcessEvidence(DEPOSITION_UNRESOLVED, 'TIP_CONTACT_CLEARANCE_UNPROVEN', **values)
    values['tip_contact_status'] = 'LOCAL_CLEARANCE_BOUNDED'
    mean_height = nominal[0] + (nominal[1] - nominal[0]) / 2.0

    if isinstance(support, PriorBeadSupport):
        # FUNCTIONAL-DEMO-03: TASK-MATH-19 FULL_BOTTOM_FACE_COVER_V1 on the plane of the
        # accepted prior beads. Stage 1 decides the planned bottom face; stage 2 the face
        # enlarged by the continuous tip bound (the rule's own margin handles roundoff).
        try:
            face = support_face_width_mm(model, params.extrusion_width_mm, mean_height)
        except ValueError:
            face = 0.0
        if face <= 0.0:
            return ProcessEvidence(DEPOSITION_UNRESOLVED, 'NO_FLAT_BOTTOM_FACE',
                                   support_status='SUPPORT_UNKNOWN', **values)
        inflation = position_bound_mm + gap[1] * math.tan(angle_rad)
        if not math.isfinite(inflation):
            return ProcessEvidence(DEPOSITION_UNRESOLVED, 'INVALID_SUPPORT_FOOTPRINT', **values)
        values['footprint_padding_mm'] = inflation
        planned = support.cover(bead_face_xy(a, b, face))
        detail = {'rule': SUPPORT_COVER_RULE, 'kind': PRIOR_BEAD_SUPPORT,
                  'bottom_face_width_mm': face, 'planned': planned}
        if planned['status'] != 'ACCEPTED':
            values['support_detail'] = detail
            return ProcessEvidence(
                DEPOSITION_UNRESOLVED, planned['reason'],
                support_status='UNSUPPORTED' if planned['status'] == 'REJECTED'
                else 'SUPPORT_UNKNOWN', **values)
        if inflation > 0.0:
            bounded = support.cover(bead_face_xy(a, b, face / normal_cos + 2.0 * inflation,
                                                 inflation))
            detail['under_tip_bound'] = {**bounded, 'inflation_mm': inflation}
            if bounded['status'] != 'ACCEPTED':
                values['support_detail'] = detail
                return ProcessEvidence(DEPOSITION_UNRESOLVED,
                                       'SUPPORT_UNDER_TIP_BOUND_UNPROVEN',
                                       support_status='SUPPORT_UNKNOWN', **values)
        values['support_detail'] = detail
        support_status = 'FULL_COVER'
    else:
        # This padding covers every bead station and the modeled projection of
        # the nozzle's local contact neighborhood. The support rectangle is convex.
        radius = max(params.extrusion_width_mm, params.nozzle_diameter_mm) / 2.0
        padding = radius / normal_cos + error_mm + gap[1] * math.tan(angle_rad)
        if not math.isfinite(padding):
            return ProcessEvidence(DEPOSITION_UNRESOLVED, 'INVALID_SUPPORT_FOOTPRINT', **values)
        values['footprint_padding_mm'] = padding
        xmin, ymin, xmax, ymax = support.bounds_xy_mm
        if (min(a[0], b[0]) - padding < xmin or max(a[0], b[0]) + padding > xmax or
                min(a[1], b[1]) - padding < ymin or max(a[1], b[1]) + padding > ymax):
            return ProcessEvidence(DEPOSITION_UNRESOLVED, 'FULL_SUPPORT_FOOTPRINT_UNPROVEN',
                                   support_status='FOOTPRINT_NOT_CONTAINED', **values)
        support_status = 'FULL_FOOTPRINT'

    if model != RECTANGULAR_BEAD:
        # FUNCTIONAL-DEMO-03: the planar slicer's M06 kernel, h = planned mean height.
        try:
            section = _m06.CrossSection.make(model, params.extrusion_width_mm, mean_height,
                                             params.filament_diameter_mm)
            volume = section.volume_mm3(length)
            filament = section.filament_mm(length)
        except _m06.ExtrusionModelError:
            return ProcessEvidence(BLOCKED_PROCESS_PARAMETERS, 'CROSS_SECTION_MODEL_DOMAIN',
                                   invalid_parameters=('cross_section_model',), **values)
        if (not math.isfinite(volume) or volume <= 0.0 or not math.isfinite(filament)
                or filament <= 0.0):
            return ProcessEvidence(BLOCKED_PROCESS_PARAMETERS, 'VOLUME_MODEL_NUMERIC_LIMIT',
                                   **values)
        return ProcessEvidence(ESTIMATED, support_status=support_status,
                               volume_mm3=volume, filament_mm=filament, **values)

    volume = params.extrusion_width_mm * mean_height * length
    filament_radius = params.filament_diameter_mm / 2.0
    filament_area = math.pi * filament_radius * filament_radius
    if not math.isfinite(volume) or not math.isfinite(filament_area) or filament_area <= 0:
        return ProcessEvidence(BLOCKED_PROCESS_PARAMETERS, 'VOLUME_MODEL_NUMERIC_LIMIT', **values)
    filament = volume / filament_area
    if not math.isfinite(filament) or filament <= 0.0:
        return ProcessEvidence(BLOCKED_PROCESS_PARAMETERS, 'VOLUME_MODEL_NUMERIC_LIMIT', **values)

    return ProcessEvidence(ESTIMATED, support_status=support_status,
                           volume_mm3=volume, filament_mm=filament, **values)
