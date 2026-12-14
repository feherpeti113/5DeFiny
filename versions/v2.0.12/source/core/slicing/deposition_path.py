"""Controller-independent VIS-03 contour traversal and chronological deposition."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from math import atan2, degrees, isfinite
from pathlib import Path

import numpy as np

from .. import mesh_identity
from ..learning import evolve_layer_travel as travel
from ..learning import evolve_path as evolve
from ..machine import motion_5d
from . import deposition_geometry as growth
from . import deposition_process as process
from . import reference_layer_sequence as layers

PATHIR_VERSION = 'PATH_BRIDGE_01B_V1'
FOLLOW_CERTIFICATE = 'FIXED_BED_POSE_AFFINE_BOUND_V1'
GEOMETRY_RESOLVED = 'GEOMETRY_RESOLVED'
UNRESOLVED = 'UNRESOLVED'
NOT_EVALUATED = 'NOT_EVALUATED'
FORBIDDEN_LABELS = ('PRINTABLE', 'SAFE', 'READY_FOR_GCODE', 'GCODE_READY',
                    'PRINT_TRAVEL_VALIDATED')

# --- PATH-BRIDGE-01C: numeric equality of the two bead-end heights --------------------------
# Three separate notions, only the first one is defined here:
#   1. numeric comparison threshold (this rule): float roundoff between two values that
#      describe ONE nominal deposition level;
#   2. geometric margins (deposition_geometry._MARGIN_MM, the process in-plane test);
#   3. technological tolerance (ProcessParams.layer_height_tolerance_mm, process window).
# The threshold is the process model's own NUMERIC_MARGIN_MM: deposition_process already
# rejects a bead whose out-of-plane component |(b − a)·n| exceeds it (INVALID_DEPOSITION_
# DIRECTION), i.e. for a flat layer it bounds exactly this end-height difference. It is an
# absolute bound (rtol = 0) and never a permitted layer-thickness deviation.
HEIGHT_NUMERIC_EQ_VERSION = 'HEIGHT_NUMERIC_EQ_V1'
HEIGHT_NUMERIC_TOLERANCE_MM = process.NUMERIC_MARGIN_MM
HEIGHT_EQUAL_EXACT = 'EQUAL_EXACT'
HEIGHT_EQUAL_NUMERIC = 'EQUAL_WITHIN_NUMERIC_TOLERANCE'
HEIGHT_DIFFERENT = 'HEIGHT_DIFFERENT'
HEIGHT_INPUT_INVALID = 'HEIGHT_INPUT_INVALID'
NOMINAL_LEVEL_UNPROVEN = 'NOMINAL_LEVEL_UNPROVEN'
_FLAT_NORMAL = (0.0, 0.0, 1.0)


def height_equality_rule():
    """Identity of the rule; part of every plan identity (and so of every record hash)."""
    return {'version': HEIGHT_NUMERIC_EQ_VERSION, 'tolerance_mm': HEIGHT_NUMERIC_TOLERANCE_MM,
            'rtol': 0.0, 'boundary': 'inclusive (abs_diff <= tolerance)',
            'canonical_height': 'max(h0, h1): the bead prism covers both end heights'}


@dataclass(frozen=True)
class NominalLevelContext:
    """Separate evidence that two end heights belong to ONE nominal deposition level: the
    same layer, a flat (horizontal) layer plane, and an accepted process estimate of the
    supported model version for this very bead. Numeric closeness alone proves nothing."""

    start_layer_id: str
    end_layer_id: str
    layer_normal: tuple
    process_status: str
    process_version: str

    def problems(self):
        found = []
        if (not isinstance(self.start_layer_id, str) or not self.start_layer_id
                or self.start_layer_id != self.end_layer_id):
            found.append('NOT_ONE_LAYER')
        try:
            normal = tuple(float(v) for v in self.layer_normal)
        except (TypeError, ValueError):
            normal = None
        if normal != _FLAT_NORMAL:
            found.append('NOT_A_FLAT_LAYER')
        if self.process_status != process.ESTIMATED:
            found.append('NO_ACCEPTED_PROCESS_ESTIMATE')
        if self.process_version != process.PROCESS_VERSION:
            found.append('PROCESS_VERSION_MISMATCH')
        return tuple(found)


@dataclass(frozen=True)
class HeightComparison:
    status: str
    h0_mm: float | None
    h1_mm: float | None
    abs_diff_mm: float | None
    canonical_height_mm: float | None
    reason: str | None = None

    @property
    def same(self):
        return self.status in (HEIGHT_EQUAL_EXACT, HEIGHT_EQUAL_NUMERIC)

    def to_json(self):
        return {**asdict(self), 'same': self.same, 'rule': HEIGHT_NUMERIC_EQ_VERSION,
                'tolerance_mm': HEIGHT_NUMERIC_TOLERANCE_MM, 'unit': 'mm'}


def same_nominal_bead_height(h0_mm, h1_mm, context):
    """HEIGHT_NUMERIC_EQ_V1: are the two planned bead-end heights one nominal height?

    Order of decisions: finite positive inputs → proven one-level context → absolute
    difference against HEIGHT_NUMERIC_TOLERANCE_MM (inclusive). A larger difference stays
    HEIGHT_DIFFERENT (no clamping, no interpolation). The heights are never rewritten; the
    canonical value max(h0, h1) only sizes the modeled bead prism conservatively."""
    values = []
    for value in (h0_mm, h1_mm):
        if not process._finite_real(value):
            return HeightComparison(HEIGHT_INPUT_INVALID, None, None, None, None,
                                    'NON_FINITE_HEIGHT')
        values.append(float(value))
    h0, h1 = values
    if h0 <= 0.0 or h1 <= 0.0:
        return HeightComparison(HEIGHT_INPUT_INVALID, h0, h1, None, None, 'NON_POSITIVE_HEIGHT')
    if not isinstance(context, NominalLevelContext):
        return HeightComparison(NOMINAL_LEVEL_UNPROVEN, h0, h1, None, None, 'MISSING_CONTEXT')
    problems = context.problems()
    if problems:
        return HeightComparison(NOMINAL_LEVEL_UNPROVEN, h0, h1, None, None, problems[0])
    diff = abs(h1 - h0)
    if diff == 0.0:
        return HeightComparison(HEIGHT_EQUAL_EXACT, h0, h1, 0.0, h0)
    if diff <= HEIGHT_NUMERIC_TOLERANCE_MM:
        return HeightComparison(HEIGHT_EQUAL_NUMERIC, h0, h1, diff, max(h0, h1))
    return HeightComparison(HEIGHT_DIFFERENT, h0, h1, diff, None, 'ABOVE_NUMERIC_TOLERANCE')


@dataclass(frozen=True)
class ContinuityLimits:
    position_mm: float = 1e-5
    orientation_deg: float = 1e-5
    max_segments: int = 10_000

    def __post_init__(self):
        if (not isfinite(self.position_mm) or self.position_mm <= 0
                or not isfinite(self.orientation_deg) or self.orientation_deg <= 0
                or type(self.max_segments) is not int or self.max_segments <= 0):
            raise ValueError('Invalid contour tolerance or segment limit')


@dataclass(frozen=True)
class Curve5D:
    """One original straight contour edge, parameterized by contour arc length (mm)."""

    vertex_from: int
    vertex_to: int
    s0_mm: float
    s1_mm: float
    plate_start: tuple
    plate_end: tuple
    q0: tuple
    q1: tuple
    position_bound_mm: float
    orientation_bound_deg: float

    def to_json(self):
        return {
            'vertex_from': self.vertex_from, 'vertex_to': self.vertex_to,
            's0_mm': self.s0_mm, 's1_mm': self.s1_mm,
            'q0': self.q0, 'q1': self.q1, 'rule': motion_5d.JOINT_LINEAR_5D,
            'bound_method': FOLLOW_CERTIFICATE,
            'position_bound_mm': self.position_bound_mm,
            'orientation_bound_deg': self.orientation_bound_deg,
        }


@dataclass(frozen=True)
class ContourTraversal:
    ref: travel.ContourRef
    start_vertex: int
    direction: str
    reversed_from_reference: bool
    normal: tuple
    degenerate_edges: tuple
    curves: tuple[Curve5D, ...]
    certificates: tuple[dict, ...]
    incoming: tuple[TravelSegment, ...] = ()

    @property
    def q_start(self):
        return self.curves[0].q0

    @property
    def q_end(self):
        return self.curves[-1].q1

    def reference_record(self):
        return {**self.ref.to_json(), 'start_vertex': self.start_vertex,
                'direction': self.direction,
                'reversed_from_reference': self.reversed_from_reference,
                'normal_plate': self.normal, 'degenerate_edges': self.degenerate_edges,
                'curve_count': len(self.curves), 'covered_mm': self.curves[-1].s1_mm,
                'closed_q': self.q_start == self.q_end}


@dataclass(frozen=True)
class TravelSegment:
    q0: tuple
    q1: tuple
    certificate: dict


@dataclass(frozen=True)
class DepositionPlan:
    identity: dict
    process_params: process.ProcessParams
    contours: tuple[ContourTraversal, ...]
    failure: dict | None
    _source_stamp: str = field(init=False, repr=False)

    def __post_init__(self):
        object.__setattr__(self, '_source_stamp', self._geometry_digest())

    def _geometry_digest(self):
        return evolve.sha({'identity': self.identity, 'failure': self.failure,
                           'contours': [evolve.sha(asdict(c)) for c in self.contours]})

    @property
    def status(self):
        return GEOMETRY_RESOLVED if self.failure is None else UNRESOLVED

    def continuity_record(self):
        return {
            'status': self.status, 'identity': self.identity,
            'contours': [contour.reference_record() for contour in self.contours],
            'segments': [{
                'contour_id': contour.ref.contour_id, 'curve': curve.to_json(),
                'kinematics': kin,
            } for contour in self.contours for curve, kin in zip(
                contour.curves, contour.certificates)],
            'travel_segments': [{
                'to_contour': contour.ref.contour_id, 'q0': move.q0, 'q1': move.q1,
                'extrusion_volume_mm3': 0.0, 'extrusion_filament_mm': 0.0,
                'kinematics': move.certificate,
            } for contour in self.contours for move in contour.incoming],
            'failure': self.failure, 'physical': motion_5d.QUALIFICATION,
            'controller_execution': motion_5d.CONTROLLER_EXECUTION,
        }


class ContourUnresolved(ValueError):
    def __init__(self, reason, **evidence):
        super().__init__(reason)
        self.record = {'status': UNRESOLVED, 'reason': reason, **evidence}


def _machine(engine):
    return {**dict(engine.identity), 'engine_sha256': engine.engine_sha256,
            'settings': engine.settings.to_json()}


def _check_motion(engine, q0, q1):
    result = evolve.evaluate_segment(engine, q0, q1, evolve.PathContext(), with_metric=False)
    evidence = {**result['certificate'], 'reason': result['reason'],
                'unchecked_components': result['unchecked_components']}
    if not evolve.segment_feasible(result):
        raise ContourUnresolved('MACHINE_SEGMENT_REJECTED', kinematics=evidence)
    return evidence


def _selection(sequence, indices):
    selected = tuple(range(len(sequence.layers))) if indices is None else tuple(indices)
    if (not sequence.complete or sequence.cancelled or not selected
            or any(type(i) is not int for i in selected)
            or selected[0] < 0 or selected[-1] >= len(sequence.layers)
            or selected != tuple(range(selected[0], selected[-1] + 1))):
        raise ValueError('A complete VIS sequence and a contiguous layer window are required')
    return selected


def _sequence_record(sequence, selected):
    records = []
    for i in selected:
        layer = sequence.layers[i]
        if layer.index != i or layer.sequence_id != sequence.sequence_id:
            raise ValueError('Layer order or sequence identity mismatch')
        records.append({
            'layer_id': layer.layer_id, 'normal': layer.plane_normal, 'origin': layer.plane_origin,
            'geometry': layer.geometric_status, 'previous_layer_id': layer.previous_layer_id,
            'contours': [ref.to_json() for ref in travel.contour_refs(sequence, layer)],
        })
    selected_set = set(selected)
    pairs = [(pair.lower_index, pair.upper_index, pair.status) for pair in sequence.pairs
             if pair.lower_index in selected_set and pair.upper_index in selected_set]
    identity = {'id': sequence.sequence_id, 'model_id': sequence.model_id,
                'params': sequence.params.to_json(), 'max_tilt_deg': sequence.max_tilt_deg,
                'layers': selected, 'layer_sha256': evolve.sha({'layers': records, 'pairs': pairs})}
    return identity, records, {(lo, hi): status for lo, hi, status in pairs}


def _reference_data(reference, engine, seq_id, selected, refs, mesh_sha, placement):
    if reference is None:
        return {}, {}, None
    if not isinstance(reference, dict):
        raise ValueError('Invalid EVOLVE-02B PathIR')
    model = reference.get('model') or {}
    source_hash = model.get('mesh_sha256')
    if (model.get('mesh_fingerprint_version') != mesh_identity.REPRESENTATION_VERSION
            or not mesh_identity.is_sha256(source_hash)):
        raise mesh_identity.ModelIdentityError('LEGACY_UNVERIFIABLE', mesh_sha, source_hash)
    if source_hash != mesh_sha:
        raise mesh_identity.ModelIdentityError('MODEL_FINGERPRINT_MISMATCH', mesh_sha, source_hash)
    expected_machine = travel.machine_record(engine)
    expected_context = {'sequence_id': seq_id, 'layers': selected,
                        'placement': placement.to_json(), 'machine': expected_machine}
    source_context = {
        'sequence_id': (reference.get('sequence') or {}).get('sequence_id'),
        'layers': (reference.get('window') or {}).get('layers'),
        'placement': reference.get('placement'),
        'machine': {k: (reference.get('machine') or {}).get(k) for k in expected_machine},
    }
    expected_context_hash = mesh_identity.context_sha256(mesh_sha, parameters=expected_context)
    source_context_hash = mesh_identity.context_sha256(source_hash, parameters=source_context)
    if source_context_hash != expected_context_hash:
        raise mesh_identity.ModelIdentityError(
            'MODEL_CONTEXT_MISMATCH', expected_context_hash, source_context_hash)
    ref_order = [ref['contour_id'] for row in refs for ref in row['contours']]
    point_hash = {ref['contour_id']: ref['points_sha256'] for row in refs for ref in row['contours']}
    if travel.check_path_ir(reference, lambda ref: point_hash.get(ref['contour_id'])):
        raise ValueError('EVOLVE-02B PathIR failed its content or contour checks')
    if ([op['contour_id'] for op in reference['operations'] if op['op'] == 'CONTOUR']
            != ref_order):
        raise ValueError('EVOLVE-02B PathIR baseline differs from this input')
    anchors = {op['contour_id']: int(op['start_vertex']) for op in reference['operations']
               if op['op'] == 'CONTOUR'}
    moves = {op['to_contour']: op for op in reference['operations'] if op['op'] == 'TRAVEL'}
    return anchors, moves, reference['content_sha256']


def _tip_targets(points, normal, clearance):
    return points + np.asarray(normal) * clearance


def _fixed_pose_contour(mapper, targets, normal, limits):
    orient = mapper.orientation(normal)
    mapping, states = mapper.map_contour(targets, orient, keep_states=True)
    if mapping['status'] != travel.MAPPED:
        raise ContourUnresolved(mapping['status'], mapping=mapping)
    motors = states[0][2:]
    pose = mapper.bed.forward_kinematics(np.asarray(motors))
    theta = pose.basis @ normal
    angle = degrees(atan2(float(np.linalg.norm(theta[:2])), float(theta[2])))
    # Fixed motors imply a fixed rigid-bed FK transform on the entire segment.
    # Both target and actual plate-local tip positions are affine in u.
    # The norm of their affine difference is at most the larger endpoint norm.
    # Angular error is constant under that same fixed pose. The roundoff margin
    # reflects the nominal double-precision model scale, not machine uncertainty.
    q = [tuple(state[:2]) + tuple(motors) for state in states]
    tips = np.array([(state[0], state[1], mapper.tip_z) for state in q])
    actual = (tips - pose.reference_point_world) @ pose.basis
    margin = 64 * np.finfo(float).eps * max(1.0, float(np.max(np.abs(tips))),
                                          float(np.max(np.abs(targets))),
                                          float(np.max(np.abs(pose.reference_point_world))))
    error = np.linalg.norm(actual - targets, axis=1) + margin
    angle += degrees(64 * np.finfo(float).eps)
    if (not np.isfinite(error).all() or not isfinite(angle)
            or max(error) > limits.position_mm or angle > limits.orientation_deg):
        raise ContourUnresolved('CONTOUR_FOLLOW_BOUND', max_position_mm=float(max(error)),
                                orientation_deg=angle)
    return q, error, angle


def _curves_for_contour(contour, ref, points, normal, mapper, seam, clearance, limits, remaining):
    if (not contour.closed or len(points) < 3 or not np.isfinite(points).all()
            or not isfinite(contour.area_mm2) or contour.area_mm2 == 0):
        raise ContourUnresolved('OPEN_OR_DEGENERATE_CONTOUR')
    if not 0 <= seam < len(points):
        raise ContourUnresolved('INVALID_SEAM_VERTEX')
    ccw = ref.nesting_depth % 2 == 0
    step = 1 if (contour.area_mm2 > 0) == ccw else -1
    vertices = [(seam + step * i) % len(points) for i in range(len(points))]
    edges = list(zip(vertices, vertices[1:] + vertices[:1]))
    valid, degenerate = [], []
    for start, end in edges:
        if np.array_equal(points[start], points[end]):
            degenerate.append((start, end))
        else:
            valid.append((start, end))
    if len(valid) < 3:
        raise ContourUnresolved('DEGENERATE_CONTOUR')
    if len(valid) > remaining:
        raise ContourUnresolved('RESOURCE_LIMIT', limit='max_segments')
    q, errors, angle = _fixed_pose_contour(mapper, _tip_targets(points, normal, clearance),
                                           normal, limits)
    curves = []
    length = 0.0
    for start, end in valid:
        edge_length = float(np.linalg.norm(points[end] - points[start]))
        curve = Curve5D(start, end, length, length + edge_length, tuple(points[start]),
                        tuple(points[end]), q[start], q[end],
                        float(max(errors[start], errors[end])), angle)
        curves.append(curve)
        length = curve.s1_mm
    if any(a.q1 != b.q0 for a, b in zip(curves, curves[1:] + curves[:1])):
        raise ContourUnresolved('DISCONTINUOUS_Q')
    return tuple(curves), tuple(degenerate), ccw, step


def _travel_segments(engine, start_q, end_q, legacy, remaining):
    nodes = (start_q, end_q)
    if legacy is not None and legacy['rule'] != motion_5d.JOINT_LINEAR_5D:
        raise ContourUnresolved('REFERENCE_INTERPOLATION_MISMATCH')
    if legacy is not None:
        ref_start = evolve.q_from_hex(legacy['start_q_hex'])
        ref_end = evolve.q_from_hex(legacy['goal_q_hex'])
        # A process clearance changes the contour anchor. Reuse reference interior
        # waypoints only with the exact original endpoints; otherwise revalidate direct travel.
        if start_q == ref_start and end_q == ref_end:
            nodes = (start_q, *(evolve.q_from_hex(w) for w in legacy['waypoints_hex']), end_q)
    if len(nodes) - 1 > remaining:
        raise ContourUnresolved('RESOURCE_LIMIT', limit='max_segments')
    return tuple(TravelSegment(a, b, _check_motion(engine, a, b))
                 for a, b in zip(nodes, nodes[1:]))


def build_deposition_path(sequence, placement, process_params, engine, *, mesh_data,
                          stl_path=None, layer_indices=None, reference_pathir=None,
                          limits=ContinuityLimits()):
    """Generate and certify a full geometrical traversal of each selected contour.

    02B anchor order comes from the original contour list (first vertex, then
    nearest seam to the previous anchor), or a checked, current PathIR. Emission
    of material is a subsequent, chronological decision. No approach move is
    implied by START: its first state must be reached externally in the model.
    """
    if evolve.api_check(engine)['status'] != evolve.OK:
        raise ValueError('Explicit, matching config-v1.2 model and 02.7.6B API required')
    if (not isinstance(placement, travel.ModelPlacement) or len(placement.offset) != 3
            or not all(isfinite(v) for v in placement.offset)
            or placement.scale != 1.0 or placement.rule != travel.PLACEMENT_RULE):
        raise ValueError('Expected an explicit translation-only ModelPlacement')
    if not isinstance(process_params, process.ProcessParams):
        raise TypeError('Expected explicit ProcessParams')
    mesh_hash = layers.require_matching_mesh(sequence, mesh_data)
    selected = _selection(sequence, layer_indices)
    seq_id, ref_records, pairs = _sequence_record(sequence, selected)
    stl_hash = None
    if stl_path is not None:
        from ..mesh_io import load_stl
        from .reference_plane_slicing import prepare_mesh
        stl_path = Path(stl_path)
        stl_hash = travel.file_sha256(stl_path)
        stl_mesh_hash = travel.mesh_sha256(prepare_mesh(load_stl(stl_path)))
        if stl_mesh_hash != mesh_hash:
            raise mesh_identity.ModelIdentityError(
                'MODEL_FINGERPRINT_MISMATCH', mesh_hash, stl_mesh_hash)
        ending_hash = travel.file_sha256(stl_path)
        if ending_hash != stl_hash:
            raise mesh_identity.ModelIdentityError('FILE_FINGERPRINT_MISMATCH', stl_hash, ending_hash)
    anchors, moves, previous_hash = _reference_data(
        reference_pathir, engine, sequence.sequence_id, selected, ref_records, mesh_hash, placement)
    identity = {
        'machine': _machine(engine), 'model_mesh_sha256': mesh_hash, 'stl_sha256': stl_hash,
        'mesh_fingerprint_version': mesh_identity.REPRESENTATION_VERSION,
        'sequence': seq_id, 'placement': placement.to_json(),
        'deposition_algorithm_sha256': _algorithm_hashes(),
        'reference_pathir_sha256': previous_hash, 'limits': asdict(limits),
        'process': process_params.to_json(),
        'height_equality_rule': height_equality_rule(),
    }
    clearance = (0.0 if 'tip_clearance_mm' in process_params.invalid_parameters()
                 else float(process_params.tip_clearance_mm))
    mapper = travel.ContourMapper(engine)
    prev_anchor = None
    traversals = []
    last_layer = None
    total = 0
    location = {}
    try:
        for i, ref_row in zip(selected, ref_records):
            layer = sequence.layers[i]
            location = {'layer_id': layer.layer_id, 'layer_index': i}
            if (layer.geometric_status != layers.GEOMETRY_OK or not ref_row['contours']
                    or (last_layer is not None and pairs.get((last_layer, i)) != layers.PAIR_VALID)):
                raise ContourUnresolved('LAYER_REJECTED_GEOMETRY', layer_status=layer.geometric_status,
                                        warning_flags=tuple(layer.warning_flags))
            normal = np.asarray(layer.plane_normal, dtype=float)
            norm = np.linalg.norm(normal)
            if normal.shape != (3,) or not np.isfinite(norm) or norm <= 0:
                raise ContourUnresolved('INVALID_LAYER_NORMAL')
            normal /= norm
            for contour, ref in zip(layer.slice_result.contours, travel.contour_refs(sequence, layer)):
                location['contour_id'] = ref.contour_id
                points = placement.model_to_plate(contour.points)
                if (not contour.closed or len(points) < 3 or not np.isfinite(points).all()):
                    raise ContourUnresolved('OPEN_OR_DEGENERATE_CONTOUR')
                seam = anchors.get(ref.contour_id)
                if seam is None:
                    seam = 0 if prev_anchor is None else int(
                        np.argmin(np.linalg.norm(points - prev_anchor, axis=1)))
                remaining = limits.max_segments - total
                curves, degenerate, ccw, step = _curves_for_contour(
                    contour, ref, points, normal, mapper, seam, clearance, limits, remaining)
                incoming = () if not traversals else _travel_segments(
                    engine, traversals[-1].q_end, curves[0].q0, moves.get(ref.contour_id),
                    remaining - len(curves))
                certificates = tuple(_check_motion(engine, curve.q0, curve.q1) for curve in curves)
                traversals.append(ContourTraversal(
                    ref, seam, 'CCW' if ccw else 'CW', step < 0, tuple(normal), degenerate,
                    curves, certificates, incoming))
                total += len(curves) + len(incoming)
                prev_anchor = points[seam]
            last_layer = i
    except ContourUnresolved as exc:
        return DepositionPlan(identity, process_params, tuple(traversals), {**location, **exc.record})
    return DepositionPlan(identity, process_params, tuple(traversals), None)


def _algorithm_hashes():
    return {name: travel.file_sha256(Path(__file__).with_name(name + '.py'))
            for name in ('deposition_path', 'deposition_process', 'deposition_geometry')
            if Path(__file__).with_name(name + '.py').is_file()}


def build_plate_support(engine):
    """The build-plate top face as a support surface, taken from the modelled plate body of
    the active profile (plate frame, +Z up). It is the only support that exists without a
    deposited-material support model: layers above the first one need an explicit, real
    support declaration, otherwise their deposition stays DEPOSITION_UNRESOLVED."""
    corners = engine.plate_local.corners()
    top = float(corners[:, 2].max())
    lo, hi = corners[:, :2].min(axis=0), corners[:, :2].max(axis=0)
    return process.FlatSupport(top, (float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1])),
                               f'{engine.profile.name}:build_plate:top_face')


@dataclass(frozen=True)
class GeometryContext:
    engine: motion_5d.Motion5DEngine
    supports: tuple[tuple[str, process.FlatSupport], ...] = ()
    cell_size_mm: float = 4.0
    max_beads: int = 10_000

    def __post_init__(self):
        supports = tuple(self.supports)
        keys = [key for key, _ in supports]
        if len(set(keys)) != len(keys) or any(
                not isinstance(key, str) or not isinstance(surface, process.FlatSupport)
                for key, surface in supports):
            raise ValueError('A layer may have one declared support surface')
        object.__setattr__(self, 'supports', tuple(sorted(supports)))


@dataclass(frozen=True)
class DepositionEvaluation:
    identity: dict
    operations: tuple[dict, ...]
    process_estimates: tuple[dict, ...]
    workpiece_stats: dict
    failure: dict | None
    deposited_volume_mm3: float
    deposited_filament_mm: float
    contour_refs: tuple[dict, ...]

    @property
    def status(self):
        return 'MODEL_EVALUATED' if self.failure is None else UNRESOLVED

    def status_summary(self):
        """The six separate result axes (never merged into one 'printable' label)."""
        emitted = [op for op in self.operations if op['op'] in ('EXTRUDE', 'TRAVEL')]
        extrude = [op for op in emitted if op['op'] == 'EXTRUDE']
        reason = (self.failure or {}).get('reason')
        kin_ok = all(op['kinematics'].get('status') == motion_5d.NO_DETECTED_VIOLATION and
                     all(op['kinematics'].get('certificates', {}).get(c) is True
                         for c in motion_5d.CERTIFICATES) for op in emitted)
        if reason in ('MACHINE_SEGMENT_REJECTED', 'MACHINE_CERTIFICATE_INVALID'):
            kin = 'VIOLATION_OR_UNRESOLVED'
        else:
            kin = motion_5d.NO_DETECTED_VIOLATION if kin_ok else UNRESOLVED
        bounds = [op['curve'] for op in extrude]
        follow = {'status': UNRESOLVED if reason == 'CONTOUR_FOLLOW_BOUND' else (
                      'BOUNDED' if bounds else NOT_EVALUATED),
                  'method': FOLLOW_CERTIFICATE,
                  'max_position_bound_mm': max((b['position_bound_mm'] for b in bounds),
                                               default=None),
                  'max_orientation_bound_deg': max((b['orientation_bound_deg'] for b in bounds),
                                                   default=None)}
        wp = {}
        for op in emitted:
            st = op['workpiece_collision'].get('status')
            wp[st] = wp.get(st, 0) + 1
        wp_status = ((self.failure or {}).get('workpiece_collision', {}).get('status')
                     if reason in (growth.WORKPIECE_COLLISION,
                                   growth.WORKPIECE_COLLISION_UNRESOLVED)
                     else ('MODEL_CLEAR_FOR_COMMITTED_OPERATIONS' if emitted else NOT_EVALUATED))
        dep = ((self.failure or {}).get('deposition') or {}).get('status')
        summary = {
            'KINEMATICS': {'status': kin, 'emitted_segments': len(emitted),
                           'scope': 'modelled machine bodies only (TASK-02.7.6B)'},
            'CONTOUR_FOLLOW': follow,
            'EXTRUSION': {'status': (process.BLOCKED_PROCESS_PARAMETERS
                                     if reason == process.BLOCKED_PROCESS_PARAMETERS
                                     else process.ESTIMATED if extrude else NOT_EVALUATED),
                          'committed_volume_mm3': self.deposited_volume_mm3,
                          'committed_filament_mm': self.deposited_filament_mm,
                          'units': {'volume': 'mm3', 'E': 'mm_filament (feedstock length)'},
                          'calibration': 'NOT_QUALIFIED'},
            'DEPOSITION': {'status': (dep if dep and dep != process.ESTIMATED else
                                      process.ESTIMATED if extrude else NOT_EVALUATED),
                           'committed_segments': len(extrude),
                           'stop_reason': (((self.failure or {}).get('deposition') or {})
                                           .get('reason')),
                           'qualification': 'NOT_QUALIFIED'},
            'WORKPIECE_COLLISION': {'status': wp_status, 'per_operation': wp,
                                    'geometry': growth.WORKPIECE_GEOMETRY_VERSION},
            'PHYSICAL': {'status': motion_5d.QUALIFICATION,
                         'controller_execution': motion_5d.CONTROLLER_EXECUTION},
            'overall': ('MODEL_EVALUATED_COMPLETE' if self.failure is None
                        else 'INCOMPLETE_' + str(reason)),
        }
        assert not any(label in json_text for label in FORBIDDEN_LABELS
                       for json_text in (str(summary['overall']),))
        return summary

    def to_json(self):
        body = {
            'pathir_version': PATHIR_VERSION,
            'kind': 'DEPOSITION_PLAN',
            'status': self.status,
            'identity': self.identity,
            'frames': {'contour': 'plate XYZ mm, +Z up',
                       'kinematics': 'model XYZ mm, +Z up, vertical tool',
                       'world': 'profile world +Z down',
                       'q': 'X,Y,Z1,Z2,Z3 in mm; Z actuators positive downward',
                       's': 'contour-local material arc length in mm; starts at the seam',
                       'filament': 'mm_feedstock', 'volume': 'mm3'},
            'operations': self.operations,
            'contours': self.contour_refs,
            'failure': self.failure,
            'workpiece_scope': 'prior modeled bead prisms only; support face is process evidence',
            'workpiece_stats': self.workpiece_stats,
            'deposited_volume_mm3': self.deposited_volume_mm3,
            'deposited_filament_mm': self.deposited_filament_mm,
            'status_summary': self.status_summary(),
            'physical': motion_5d.QUALIFICATION,
            'controller_execution': motion_5d.CONTROLLER_EXECUTION,
        }
        # Normalize Python tuples and NumPy scalar subclasses to the JSON shape.
        body['content_sha256'] = evolve.sha(body)
        return body


def validate_deposition_record(record, expected_identity, *, require_current=True):
    """Check evidence against live identity, or explicitly read historical evidence."""
    if (not isinstance(record, dict) or record.get('pathir_version') != PATHIR_VERSION
            or record.get('kind') != 'DEPOSITION_PLAN'
            or not isinstance(record.get('identity'), dict)
            or not isinstance(expected_identity, dict)):
        raise ValueError('Incompatible deposition PathIR identity')
    identity = record['identity']
    if require_current:
        expected = expected_identity.get('model_mesh_sha256')
        actual = identity.get('model_mesh_sha256')
        if (identity.get('mesh_fingerprint_version') != mesh_identity.REPRESENTATION_VERSION
                or expected_identity.get('mesh_fingerprint_version') != mesh_identity.REPRESENTATION_VERSION
                or not mesh_identity.is_sha256(actual)):
            raise mesh_identity.ModelIdentityError('LEGACY_UNVERIFIABLE', expected, actual)
        if actual != expected:
            raise mesh_identity.ModelIdentityError('MODEL_FINGERPRINT_MISMATCH', expected, actual)
    expected_context, actual_context = evolve.sha(expected_identity), evolve.sha(identity)
    if actual_context != expected_context:
        raise mesh_identity.ModelIdentityError('MODEL_CONTEXT_MISMATCH', expected_context, actual_context)
    body = {key: value for key, value in record.items() if key != 'content_sha256'}
    if record.get('content_sha256') != evolve.sha(body):
        raise ValueError('Deposition PathIR content checksum mismatch')


def _operation(identity_sha, index, kind, e0, e1, volume=0.0, **record):
    return {'operation_id': f'op-{identity_sha[:16]}-{index:06d}', 'op': kind,
            'e_start_filament_mm': e0, 'e_end_filament_mm': e1,
            'delta_filament_mm': e1 - e0, 'delta_volume_mm3': volume, **record}


def _matches_certificate(segment, certificate, engine):
    return (evolve.segment_feasible(certificate)
            and certificate.get('segment_id') == segment.content_id()
            and certificate.get('rule') == segment.rule
            and certificate.get('engine_sha256') == engine.engine_sha256
            and certificate.get('machine_fingerprint') == engine.identity['machine_fingerprint'])


def _scope_estimates(plan, supports):
    estimates = []
    for contour in plan.contours:
        support = supports.get(contour.ref.layer_id)
        for curve in contour.curves:
            estimate = process.evaluate_deposition_segment(
                plan.process_params, curve.plate_start, curve.plate_end, contour.normal, support,
                position_bound_mm=curve.position_bound_mm,
                orientation_bound_deg=curve.orientation_bound_deg)
            estimates.append(estimate)
    return tuple(estimates)


def evaluate_deposition_path(plan, geometry_context):
    """Evaluate in chronological order and stop at the first unresolved operation.

    Process estimates for geometric contours are conditional diagnostics. Only
    a committed EXTRUDE increments the serialized deposited E or the index.
    Build and evaluate use the same JOINT_LINEAR_5D machine interpolation.
    """
    engine = geometry_context.engine
    if plan._geometry_digest() != plan._source_stamp:
        raise ValueError('Deposition plan geometry or evidence was altered')
    if (evolve.api_check(engine)['status'] != evolve.OK or _machine(engine) != plan.identity['machine']
            or _algorithm_hashes() != plan.identity['deposition_algorithm_sha256']
            or plan.process_params.to_json() != plan.identity['process']
            or plan.identity.get('height_equality_rule') != height_equality_rule()):
        raise ValueError('Deposition plan differs from the active engine or process identity')
    supports = dict(geometry_context.supports)
    if set(supports) - {c.ref.layer_id for c in plan.contours}:
        raise ValueError('Support refers to a layer outside the verified plan')
    estimates = _scope_estimates(plan, supports)
    index = growth.WorkpieceModel(cell_size_mm=geometry_context.cell_size_mm,
                                  max_segments=geometry_context.max_beads)
    identity = {
        **plan.identity, 'support_surfaces': {k: v.to_json() for k, v in supports.items()},
        'workpiece': {'version': growth.WORKPIECE_GEOMETRY_VERSION,
                      'cell_size_mm': geometry_context.cell_size_mm,
                      'max_beads': geometry_context.max_beads},
    }
    identity_sha = evolve.sha(identity)
    operations = []
    cursor = None
    e = volume = 0.0
    failure = None
    estimate_i = 0
    estimate_log = []
    clear = {growth.NO_PRIOR_MATERIAL, growth.MODEL_WORKPIECE_CLEAR}
    for contour in plan.contours:
        loc = {'contour_id': contour.ref.contour_id, 'layer_id': contour.ref.layer_id}
        if cursor is None:
            operations.append(_operation(identity_sha, len(operations), 'START', e, e,
                                         q=contour.q_start, **loc))
            cursor = contour.q_start
        for move in contour.incoming:
            segment = engine.segment(move.q0, move.q1, extrusion_mm=0.0)
            detail = {**loc, 'q0': move.q0, 'q1': move.q1, 'rule': segment.rule,
                      'kinematics': move.certificate,
                      'workpiece_collision': {'status': NOT_EVALUATED}}
            if not _matches_certificate(segment, move.certificate, engine):
                failure = {**detail, 'intent': 'TRAVEL', 'reason': 'MACHINE_CERTIFICATE_INVALID'}
                break
            check = index.check_segment(engine, segment)
            detail['workpiece_collision'] = check.to_json()
            if cursor != move.q0 or check.status not in clear:
                failure = {**detail, 'intent': 'TRAVEL',
                           'reason': 'DISCONTINUOUS_Q' if cursor != move.q0 else check.status}
                break
            operations.append(_operation(identity_sha, len(operations), 'TRAVEL', e, e,
                                         **detail))
            cursor = move.q1
        if failure is not None:
            break
        for curve, kin in zip(contour.curves, contour.certificates):
            estimate = estimates[estimate_i]
            estimate_i += 1
            detail = {**loc, 'curve': curve.to_json(), 'kinematics': kin,
                      'deposition': estimate.to_json(),
                      'workpiece_collision': {'status': NOT_EVALUATED}}
            if cursor != curve.q0 or estimate.status != process.ESTIMATED:
                failure = {**detail, 'intent': 'EXTRUDE',
                           'reason': 'DISCONTINUOUS_Q' if cursor != curve.q0 else estimate.status}
                break
            # HEIGHT_NUMERIC_EQ_V1 (PATH-BRIDGE-01C) replaces the exact float equality.
            height = same_nominal_bead_height(
                *estimate.planned_height_mm,
                NominalLevelContext(contour.ref.layer_id, contour.ref.layer_id, contour.normal,
                                    estimate.status, estimate.to_json()['version']))
            if height.status != HEIGHT_EQUAL_EXACT:
                detail['height_comparison'] = height.to_json()  # visible wherever the rule acted
            if not height.same:
                failure = {**detail, 'intent': 'EXTRUDE', 'reason': 'VARIABLE_HEIGHT_BEAD_UNRESOLVED'}
                break
            try:
                bead = growth.BeadSegment(
                    f'op-{identity_sha[:16]}-{len(operations):06d}', contour.ref.layer_id,
                    curve.plate_start, curve.plate_end, contour.normal,
                    plan.process_params.extrusion_width_mm, height.canonical_height_mm)
            except ValueError as error:
                failure = {**detail, 'intent': 'EXTRUDE', 'reason': 'BEAD_GEOMETRY_UNRESOLVED',
                           'detail': str(error)}
                break
            segment = engine.segment(curve.q0, curve.q1, extrusion_mm=estimate.filament_mm)
            if not _matches_certificate(segment, kin, engine):
                failure = {**detail, 'intent': 'EXTRUDE', 'reason': 'MACHINE_CERTIFICATE_INVALID'}
                break
            check = index.check_segment(engine, segment, kind='EXTRUDE', pending_bead=bead)
            detail['workpiece_collision'] = check.to_json()
            if check.status not in clear:
                failure = {**detail, 'intent': 'EXTRUDE', 'reason': check.status}
                break
            next_e = e + estimate.filament_mm
            next_volume = volume + estimate.volume_mm3
            if not isfinite(next_e) or not isfinite(next_volume) or next_e <= e or next_volume <= volume:
                failure = {**detail, 'intent': 'EXTRUDE', 'reason': 'MATERIAL_ACCUMULATION_LIMIT'}
                break
            if not index.deposit(bead):
                failure = {**detail, 'intent': 'EXTRUDE', 'reason': 'RESOURCE_LIMIT'}
                break
            operations.append(_operation(identity_sha, len(operations), 'EXTRUDE', e, next_e,
                                         estimate.volume_mm3, **detail))
            e, volume = next_e, next_volume
            cursor = curve.q1
        if failure is not None:
            break
    failure = failure or plan.failure
    if failure is not None:
        operations.append(_operation(identity_sha, len(operations), UNRESOLVED, e, e, **failure))
    if cursor is not None:
        operations.append(_operation(identity_sha, len(operations), 'STOP', e, e, q=cursor))
    i = 0
    for contour in plan.contours:
        for curve in contour.curves:
            estimate_log.append({'contour_id': contour.ref.contour_id,
                                 'layer_id': contour.ref.layer_id,
                                 'vertex_from': curve.vertex_from, 'vertex_to': curve.vertex_to,
                                 **estimates[i].to_json()})
            i += 1
    return DepositionEvaluation(identity, tuple(operations), tuple(estimate_log),
                                index.stats(), failure, volume, e,
                                tuple(contour.reference_record() for contour in plan.contours))
