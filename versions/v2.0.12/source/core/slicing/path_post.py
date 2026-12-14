"""PATH-POST-01 – deterministic post-processing of verified 5D deposition paths.

Input: a serialised PATH-BRIDGE deposition record (``DepositionEvaluation.to_json()``,
pathir_version PATH_BRIDGE_01B_V1) of ANY producer – EVOLVE-03 seam candidates today,
EVOLVE-04/05 later – plus a producer-neutral provenance block. This module plans no
motion, certifies no motion and models no material on its own: kinematics are the
TASK-02.7.6B certificates issued through ``deposition_path``, material and the growing
workpiece are PATH-BRIDGE-01B/01C. Nothing here writes G-code or addresses a controller.

1. POST-IR (``PATH_POST_01_IR_V1``) – a streamed, line-oriented, lossless re-encoding of a
   record: one canonical JSON object per line (sorted keys, no NaN/Inf, UTF-8, '\\n').
     H  header   – version, units, frames, identity (machine / profile / engine / STL /
                   mesh / sequence / process), provenance, source evidence id, contour table
     D  defaults – first value of an evidence family (curve, kinematics, deposition,
                   workpiece_collision, height_comparison); later lines store differences
     S  segment  – one operation (START / TRAVEL / EXTRUDE / UNRESOLVED / STOP); point k is
                   the end state of operation k, the start state is the previous end state
                   (stored only if it differs), E is cumulative (``e``), the increment is
                   derived (``e1 − e0``) unless it differs bit-for-bit
     T  trailer  – record tail, consistency report, metrics, SHA-256 of all previous lines
   Decoding rebuilds the source record byte-exactly: its ``content_sha256`` must match.
   Optional gzip (mtime 0, deterministic). Reading is a single forward pass with O(1)
   state (no point table, no record in memory).
2. ``ConsistencyChecker`` – streaming checks: missing / duplicate points, zero-length
   segments, discontinuities, non-finite values, extrusion deviations, contour closure,
   layer order and connections, kinematic / follow-bound / workpiece / deposition evidence.
3. ``simplify_plan`` / ``prove_simplification`` – EXACT_COLLINEAR_MERGE_V1, the only
   simplification: consecutive edges of one contour are merged only if every interior
   joint state AND plate point lies EXACTLY (rational arithmetic on the float values) on
   the straight segment of the run. Every merged segment is re-certified by the existing
   engine, the whole simplified plan is re-evaluated chronologically by PATH-BRIDGE, and
   the result is accepted only with an equivalence proof; otherwise the source is kept.
4. ``verify_stream`` – fresh-engine re-verification of every emitted segment of an IR
   file, resumable through an atomic checkpoint bound to the IR content hash.
5. ``pareto_flags`` – multi-objective view; no single solution is selected here.
"""

from __future__ import annotations

import dataclasses
from fractions import Fraction
import gzip
import hashlib
import io
import json
import math
import os
from pathlib import Path

from ..learning import evolve_path as evolve
from ..machine import motion_5d
from . import deposition_path as dp
from . import deposition_process as process

POST_IR_VERSION = 'PATH_POST_01_IR_V1'
KIND = 'POST_PATH'
SOURCE_PATHIR_VERSIONS = (dp.PATHIR_VERSION,)
CONSISTENCY_VERSION = 'PATH_POST_01_CONSISTENCY_V1'
SIMPLIFY_VERSION = 'EXACT_COLLINEAR_MERGE_V1'
VERIFY_VERSION = 'PATH_POST_01_STREAM_VERIFY_V1'
# Summation-order roundoff only (identical to EVOLVE-03 VOLUME_TOLERANCE_MM3); never a
# process, material or safety tolerance.
VOLUME_ROUNDOFF_MM3 = 1e-9
FAMILIES = ('curve', 'kinematics', 'deposition', 'workpiece_collision', 'height_comparison')
TAIL_KEYS = ('status', 'failure', 'workpiece_stats', 'deposited_volume_mm3',
             'deposited_filament_mm', 'status_summary')
EMITTED = ('TRAVEL', 'EXTRUDE')
MARKERS = ('START', 'STOP')
CLEAR = ('NO_PRIOR_MATERIAL', 'MODEL_WORKPIECE_CLEAR')
UNITS = {'length': 'mm', 'angle': 'deg', 'q': 'mm (X, Y, Z1, Z2, Z3)',
         'E': 'mm_filament (feedstock length, cumulative)', 'volume': 'mm3',
         'arc_length_s': 'mm (contour-local, from the seam)'}
IR_FRAMES = {
    'q': 'machine joint state X, Y, Z1, Z2, Z3 in mm; Z actuators positive downward '
         '(profile config-v1.2)',
    'p': 'plate (workpiece-local) frame, mm, +Z up: planned bead top-centre line of an '
         'EXTRUDE segment = contour point of the VIS-03 slice after ModelPlacement',
    'world': 'profile world frame, +Z down: not stored (derivable only through the '
             'profile forward kinematics; never invented here)',
    'interpolation': motion_5d.JOINT_LINEAR_5D,
}
LINE_SCHEMA = {
    'H': 'header', 'D': 'evidence family defaults {f, v}',
    'S': 'operation {i, op, q (end state), e (cumulative E end), [e0], [df], [dv], [c] '
         'contour index, [d]=1 start state = previous end state, [f] family deltas '
         '{s: changed, r: removed}, [x] other fields verbatim, [p] plate points [p0, p1]}',
    'T': 'trailer',
}
FORBIDDEN_LABELS = dp.FORBIDDEN_LABELS
PHYSICAL = 'NOT_QUALIFIED / NOT_VALIDATED'      # model evidence only, never a machine release
_MISSING = object()


class PostIRError(ValueError):
    def __init__(self, code, detail=''):
        super().__init__(f'{code}: {detail}' if detail else code)
        self.code = code


def canonical(obj):
    try:
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                          allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise PostIRError('NON_SERIALISABLE_OR_NON_FINITE', str(exc)) from None


def same(a, b):
    """Bit-exact JSON equality (1 ≠ 1.0, 0.0 ≠ -0.0)."""
    return canonical(a) == canonical(b)


def _reject_constant(name):
    raise PostIRError('NON_FINITE_VALUE', name)


def _loads(text):
    return json.loads(text, parse_constant=_reject_constant)


# ---------------------------------------------------------------------------
# provenance (producer neutral: EVOLVE-03 now, EVOLVE-04 / 05 later)
# ---------------------------------------------------------------------------

def check_provenance(p):
    if not isinstance(p, dict):
        raise PostIRError('PROVENANCE_INVALID', 'not a dict')
    for key in ('producer', 'producer_version'):
        if not isinstance(p.get(key), str) or not p[key]:
            raise PostIRError('PROVENANCE_INVALID', key)
    objectives = p.get('objectives') or {}
    sense = p.get('objective_sense') or {}
    if not isinstance(objectives, dict) or not isinstance(sense, dict) or \
            set(objectives) != set(sense):
        raise PostIRError('PROVENANCE_INVALID', 'objectives / objective_sense')
    for name, value in objectives.items():
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or not math.isfinite(value) or sense[name] not in ('min', 'max')):
            raise PostIRError('PROVENANCE_INVALID', f'objective {name}')
    canonical(p)
    return p


def identity_summary(identity):
    machine = identity.get('machine') or {}
    seq = identity.get('sequence') or {}
    return {
        'machine_profile': machine.get('machine_profile'),
        'machine_fingerprint': machine.get('machine_fingerprint'),
        'config_sha256': machine.get('config_sha256'),
        'engine_sha256': machine.get('engine_sha256'),
        'registry_fingerprint': machine.get('registry_fingerprint'),
        'world_fingerprint': machine.get('world_fingerprint'),
        'stl_sha256': identity.get('stl_sha256'),
        'model_mesh_sha256': identity.get('model_mesh_sha256'),
        'sequence_id': seq.get('id'), 'layers': seq.get('layers'),
        'process_version': (identity.get('process') or {}).get('version'),
        'height_equality_rule': (identity.get('height_equality_rule') or {}).get('version'),
        'deposition_algorithm_sha256': identity.get('deposition_algorithm_sha256'),
    }


def check_source_record(record):
    if not isinstance(record, dict) or record.get('pathir_version') not in SOURCE_PATHIR_VERSIONS:
        raise PostIRError('SOURCE_VERSION', str(record.get('pathir_version')
                                                if isinstance(record, dict) else type(record)))
    try:
        dp.validate_deposition_record(record, record.get('identity'), require_current=False)
    except ValueError as exc:
        raise PostIRError('SOURCE_CHECKSUM' if 'checksum' in str(exc) else 'SOURCE_IDENTITY',
                          str(exc)) from None
    if not isinstance(record.get('operations'), list) or not isinstance(record.get('contours'), list):
        raise PostIRError('SOURCE_STRUCTURE')
    overall = str((record.get('status_summary') or {}).get('overall'))
    if any(label in overall or label == record.get('status') for label in FORBIDDEN_LABELS):
        raise PostIRError('FORBIDDEN_LABEL')
    canonical(record)


# ---------------------------------------------------------------------------
# consistency (streaming)
# ---------------------------------------------------------------------------

def _finite_tree(value):
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(_finite_tree(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return all(_finite_tree(v) for v in value)
    return True


def _is_q(q):
    return (isinstance(q, (list, tuple)) and len(q) == 5
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in q))


class ConsistencyChecker:
    """Feed operations in order, then ``finish(tail)``. O(contours) state."""

    MAX_FINDINGS = 64

    def __init__(self, head):
        identity = head.get('identity') or {}
        self.limits = identity.get('limits') or {}
        machine = identity.get('machine') or {}
        self.engine_sha = machine.get('engine_sha256')
        self.fingerprint = machine.get('machine_fingerprint')
        self.contours = {c['contour_id']: c for c in head.get('contours', ())}
        self.order = [c['contour_id'] for c in head.get('contours', ())]
        self.findings = []
        self.counts = {}
        self.ops = {}
        self.i = 0
        self.cursor = None
        self.e = None
        self.volume = 0.0
        self.travel_xy = 0.0
        self.travel_fixed_bed = True
        self.extrude_length = 0.0
        self.min_slack = None
        self.seen_stop = False
        self.unresolved = False
        self.layer_index = None
        self.current = None              # running contour group
        self.done_contours = []
        self.travel_since_contour = False

    def _flag(self, code, **detail):
        self.counts[code] = self.counts.get(code, 0) + 1
        if len(self.findings) < self.MAX_FINDINGS:
            self.findings.append({'code': code, 'operation_index': self.i, **detail})

    def _close_group(self):
        g = self.current
        if g is None:
            return
        self.current = None
        cid = g['contour_id']
        ref = self.contours.get(cid)
        if cid in self.done_contours:
            self._flag('CONTOUR_SPLIT', contour_id=cid)
        self.done_contours.append(cid)
        if g['first_vertex'] != g['last_vertex'] or not same(g['q_start'], g['q_end']):
            self._flag('CONTOUR_NOT_CLOSED', contour_id=cid)
        if ref is not None:
            if g['first_vertex'] != ref.get('start_vertex'):
                self._flag('CONTOUR_SEAM_MISMATCH', contour_id=cid)
            if g['count'] != ref.get('curve_count') or not same(g['s_end'], ref.get('covered_mm')):
                self._flag('CONTOUR_COVERAGE_MISMATCH', contour_id=cid,
                           curves=g['count'], covered_mm=g['s_end'])

    def feed(self, op):
        kind = op.get('op')
        self.ops[kind] = self.ops.get(kind, 0) + 1
        if not _finite_tree(op):
            self._flag('NON_FINITE_VALUE')
        if self.i == 0 and kind != 'START':
            self._flag('SEQUENCE', detail='first operation is not START')
        if self.seen_stop:
            self._flag('SEQUENCE', detail='operation after STOP')
        if kind not in MARKERS + EMITTED + (dp.UNRESOLVED,):
            self._flag('UNKNOWN_OPERATION', op=kind)
        e0, e1 = op.get('e_start_filament_mm'), op.get('e_end_filament_mm')
        df, dv = op.get('delta_filament_mm'), op.get('delta_volume_mm3')
        if not all(isinstance(v, (int, float)) for v in (e0, e1, df, dv)):
            self._flag('E_MISSING')
        else:
            if self.e is not None and not same(e0, self.e):
                self._flag('E_DISCONTINUOUS', e_expected=self.e, e_start=e0)
            if not same(df, e1 - e0):
                self._flag('E_DELTA_MISMATCH')
            if e1 < e0:
                self._flag('E_DECREASING')
            self.e = e1
        if kind in MARKERS:
            q = op.get('q')
            if not _is_q(q):
                self._flag('MISSING_POINT', op=kind)
            elif kind == 'STOP' and self.cursor is not None and not same(q, self.cursor):
                self._flag('DISCONTINUITY', op=kind)
            if (isinstance(df, (int, float)) and df != 0.0) or (isinstance(dv, (int, float))
                                                                and dv != 0.0):
                self._flag('MARKER_EXTRUDES', op=kind)
            if kind == 'START':
                self.cursor = q
            else:
                self._close_group()
                self.seen_stop = True
        elif kind == 'TRAVEL':
            self._close_group()
            self.travel_since_contour = True
            self._emitted(op, op.get('q0'), op.get('q1'))
            if df != 0.0 or dv != 0.0:
                self._flag('TRAVEL_EXTRUDES')
        elif kind == 'EXTRUDE':
            self._extrude(op, df, dv, e0, e1)
        elif kind == dp.UNRESOLVED:
            self.unresolved = True
        self.i += 1

    def _emitted(self, op, q0, q1):
        if not _is_q(q0) or not _is_q(q1):
            self._flag('MISSING_POINT', op=op.get('op'))
            return False
        if self.cursor is None or not same(q0, self.cursor):
            self._flag('DISCONTINUITY', op=op.get('op'))
        if same(q0, q1):
            self._flag('ZERO_LENGTH_SEGMENT', op=op.get('op'))
        kin = op.get('kinematics') or {}
        if (kin.get('status') != motion_5d.NO_DETECTED_VIOLATION
                or not all((kin.get('certificates') or {}).get(c) is True
                           for c in motion_5d.CERTIFICATES)
                or kin.get('rule') != motion_5d.JOINT_LINEAR_5D):
            self._flag('KINEMATIC_EVIDENCE', op=op.get('op'))
        if kin.get('engine_sha256') != self.engine_sha or \
                kin.get('machine_fingerprint') != self.fingerprint:
            self._flag('FOREIGN_ENGINE_EVIDENCE', op=op.get('op'))
        slack = kin.get('certified_slack_lb_mm')
        if isinstance(slack, (int, float)):
            self.min_slack = slack if self.min_slack is None else min(self.min_slack, slack)
        if (op.get('workpiece_collision') or {}).get('status') not in CLEAR:
            self._flag('WORKPIECE_EVIDENCE', op=op.get('op'))
        if op.get('op') == 'TRAVEL':
            if list(q0[2:]) == list(q1[2:]):
                self.travel_xy += math.hypot(q1[0] - q0[0], q1[1] - q0[1])
            else:
                self.travel_fixed_bed = False
        self.cursor = q1
        return True

    def _extrude(self, op, df, dv, e0, e1):
        curve = op.get('curve') or {}
        dep = op.get('deposition') or {}
        cid = op.get('contour_id')
        ref = self.contours.get(cid)
        if ref is None:
            self._flag('UNKNOWN_CONTOUR', contour_id=cid)
        if not self._emitted(op, curve.get('q0'), curve.get('q1')):
            return
        if curve.get('rule') != motion_5d.JOINT_LINEAR_5D:
            self._flag('INTERPOLATION_MISMATCH')
        pb, ob = curve.get('position_bound_mm'), curve.get('orientation_bound_deg')
        if (not isinstance(pb, (int, float)) or not isinstance(ob, (int, float))
                or pb > self.limits.get('position_mm', -1)
                or ob > self.limits.get('orientation_deg', -1)):
            self._flag('FOLLOW_BOUND_EXCEEDED')
        if dep.get('status') != process.ESTIMATED:
            self._flag('DEPOSITION_EVIDENCE')
        hc = op.get('height_comparison')
        if hc is not None and hc.get('same') is not True:
            self._flag('HEIGHT_EVIDENCE')
        length = dep.get('material_length_mm')
        if not isinstance(length, (int, float)) or length <= 0.0:
            self._flag('ZERO_LENGTH_SEGMENT', op='EXTRUDE', material=True)
        else:
            self.extrude_length += length
        if not (isinstance(df, (int, float)) and df > 0.0 and isinstance(dv, (int, float))
                and dv > 0.0):
            self._flag('EXTRUDE_WITHOUT_MATERIAL')
        else:
            if not same(e1, e0 + dep.get('filament_mm', math.nan)) or \
                    not same(dv, dep.get('volume_mm3')):
                self._flag('E_ESTIMATE_MISMATCH')
            self.volume += dv
        # contour grouping, closure, arc length and layer order
        g = self.current
        if g is not None and g['contour_id'] != cid:
            self._close_group()
            g = None
        if g is None:
            if self.done_contours and not self.travel_since_contour:
                self._flag('MISSING_CONNECTION', contour_id=cid)
            self.travel_since_contour = False
            expected = len(self.done_contours)
            if expected >= len(self.order) or self.order[expected] != cid:
                self._flag('CONTOUR_ORDER', contour_id=cid)
            if ref is not None:
                li = ref.get('layer_index')
                if self.layer_index is not None and isinstance(li, int) and li < self.layer_index:
                    self._flag('LAYER_ORDER', contour_id=cid)
                self.layer_index = li
                if ref.get('layer_id') != op.get('layer_id'):
                    self._flag('LAYER_MISMATCH', contour_id=cid)
            g = self.current = {'contour_id': cid, 'first_vertex': curve.get('vertex_from'),
                                'q_start': curve.get('q0'), 'count': 0, 'vertices': set(),
                                's_end': curve.get('s0_mm'), 'last_vertex': None}
            if curve.get('s0_mm') != 0.0:
                self._flag('ARC_DISCONTINUOUS', contour_id=cid)
        if g['last_vertex'] is not None and curve.get('vertex_from') != g['last_vertex']:
            self._flag('CONTOUR_EDGE_GAP', contour_id=cid)
        if not same(curve.get('s0_mm'), g['s_end']):
            self._flag('ARC_DISCONTINUOUS', contour_id=cid)
        if curve.get('vertex_from') in g['vertices']:
            self._flag('DUPLICATE_POINT', contour_id=cid, vertex=curve.get('vertex_from'))
        g['vertices'].add(curve.get('vertex_from'))
        g['count'] += 1
        g['last_vertex'] = curve.get('vertex_to')
        g['s_end'] = curve.get('s1_mm')
        g['q_end'] = curve.get('q1')

    def finish(self, tail):
        self._close_group()
        if not self.seen_stop:
            self._flag('SEQUENCE', detail='no STOP')
        if tail.get('failure') is None:
            missing = [c for c in self.order if c not in self.done_contours]
            if missing:
                self._flag('CONTOUR_MISSING', contours=missing)
        vol = tail.get('deposited_volume_mm3')
        if not isinstance(vol, (int, float)) or abs(self.volume - vol) > VOLUME_ROUNDOFF_MM3:
            self._flag('VOLUME_TOTAL_MISMATCH', summed=self.volume, recorded=vol)
        if self.e is None or not same(self.e, tail.get('deposited_filament_mm')):
            self._flag('E_TOTAL_MISMATCH')
        overall = str((tail.get('status_summary') or {}).get('overall'))
        if any(label in overall for label in FORBIDDEN_LABELS):
            self._flag('FORBIDDEN_LABEL')
        complete = (tail.get('failure') is None and not self.unresolved
                    and tail.get('status') == 'MODEL_EVALUATED'
                    and overall == 'MODEL_EVALUATED_COMPLETE')
        status = ('INCONSISTENT' if self.counts else 'CONSISTENT' if complete
                  else 'CONSISTENT_INCOMPLETE')
        return {
            'version': CONSISTENCY_VERSION, 'status': status, 'complete': complete,
            'finding_counts': dict(sorted(self.counts.items())), 'findings': self.findings,
            'metrics': self.metrics(),
        }

    def metrics(self):
        return {'operations': dict(sorted(self.ops.items())),
                'travel_mm': self.travel_xy if self.travel_fixed_bed else None,
                'travel_metric': ('plate XY, fixed bed pose' if self.travel_fixed_bed
                                  else 'UNSUPPORTED (bed pose changes during a travel)'),
                'extrude_material_length_mm': self.extrude_length,
                'deposited_volume_sum_mm3': self.volume, 'final_e_filament_mm': self.e,
                'min_certified_slack_mm': self.min_slack,
                'contours_covered': len(self.done_contours)}


def check_record(record):
    """Consistency report of a full in-memory record (same checker as the stream)."""
    head = {k: v for k, v in record.items() if k not in ('operations', 'content_sha256')}
    checker = ConsistencyChecker(head)
    for op in record['operations']:
        checker.feed(op)
    return checker.finish({k: record.get(k) for k in TAIL_KEYS})


# ---------------------------------------------------------------------------
# POST-IR encoding / decoding
# ---------------------------------------------------------------------------

class _State:
    def __init__(self, head, prefix):
        self.i = 0
        self.e = 0.0
        self.cursor = None
        self.defaults = {}
        self.prefix = prefix
        self.contour_list = [(c['contour_id'], c['layer_id']) for c in head['contours']]
        self.contour_index = {cid: (k, lid) for k, (cid, lid) in enumerate(self.contour_list)}


def _op_id_prefix(record):
    ops = record['operations']
    if ops and isinstance(ops[0].get('operation_id'), str):
        parts = ops[0]['operation_id'].split('-')
        if len(parts) == 3 and parts[0] == 'op':
            return parts[1]
    return ''


def _encode_op(op, st, plate):
    lines = []
    o = dict(op)
    kind = o.pop('op')
    line = {'t': 'S', 'i': st.i, 'op': kind}
    oid = o.pop('operation_id', _MISSING)
    if oid is _MISSING or oid != f'op-{st.prefix}-{st.i:06d}':
        line['id'] = None if oid is _MISSING else oid
    e0 = o.pop('e_start_filament_mm')
    e1 = o.pop('e_end_filament_mm')
    df = o.pop('delta_filament_mm')
    dv = o.pop('delta_volume_mm3')
    if not same(e0, st.e):
        line['e0'] = e0
    line['e'] = e1
    if not same(df, e1 - e0):
        line['df'] = df
    if not same(dv, 0.0):
        line['dv'] = dv
    cid = o.get('contour_id', _MISSING)
    if cid is not _MISSING and cid in st.contour_index and \
            o.get('layer_id', _MISSING) == st.contour_index[cid][1]:
        line['c'] = st.contour_index[cid][0]
        del o['contour_id'], o['layer_id']
    end = None
    if kind in MARKERS and 'q' in o:
        end = o.pop('q')
    elif kind == 'TRAVEL' and 'q0' in o and 'q1' in o:
        if st.cursor is not None and same(o['q0'], st.cursor):
            del o['q0']
            line['d'] = 1
        end = o.pop('q1')
    elif kind == 'EXTRUDE' and isinstance(o.get('curve'), dict) and 'q1' in o['curve'] \
            and 'q0' in o['curve']:
        curve = dict(o['curve'])
        if st.cursor is not None and same(curve['q0'], st.cursor):
            del curve['q0']
            line['d'] = 1
        end = curve.pop('q1')
        o['curve'] = curve
    if end is not None:
        line['q'] = end
    fam = {}
    for name in FAMILIES:
        if isinstance(o.get(name), dict):
            value = o.pop(name)
            base = st.defaults.get(name)
            if base is None:
                base = st.defaults[name] = value
                lines.append(canonical({'t': 'D', 'f': name, 'v': value}))
            enc = {'s': {k: v for k, v in value.items() if k not in base or not same(base[k], v)}}
            removed = sorted(k for k in base if k not in value)
            if removed:
                enc['r'] = removed
            fam[name] = enc
    if fam:
        line['f'] = fam
    if o:
        line['x'] = o
    if plate is not None:
        line['p'] = plate
    st.e = e1
    if end is not None:
        st.cursor = end
    st.i += 1
    lines.append(canonical(line))
    return lines


def _decode_op(line, st):
    if line.get('i') != st.i:
        raise PostIRError('OPERATION_INDEX', f"expected {st.i}, got {line.get('i')}")
    kind = line['op']
    op = dict(line.get('x', {}))
    op['op'] = kind
    op['operation_id'] = line['id'] if 'id' in line else f'op-{st.prefix}-{st.i:06d}'
    e0 = line['e0'] if 'e0' in line else st.e
    e1 = line['e']
    op['e_start_filament_mm'] = e0
    op['e_end_filament_mm'] = e1
    op['delta_filament_mm'] = line['df'] if 'df' in line else e1 - e0
    op['delta_volume_mm3'] = line['dv'] if 'dv' in line else 0.0
    if 'c' in line:
        try:
            op['contour_id'], op['layer_id'] = st.contour_list[line['c']]
        except (IndexError, TypeError):
            raise PostIRError('CONTOUR_INDEX', str(line['c'])) from None
    for name, enc in line.get('f', {}).items():
        base = st.defaults.get(name)
        if base is None:
            raise PostIRError('DEFAULTS_MISSING', name)
        removed = set(enc.get('r', ()))
        value = {k: v for k, v in base.items() if k not in removed}
        value.update(enc['s'])
        op[name] = value
    end = line.get('q')
    if end is not None:
        if kind in MARKERS:
            op['q'] = end
        elif kind == 'TRAVEL':
            op['q1'] = end
            if line.get('d'):
                op['q0'] = st.cursor
        elif kind == 'EXTRUDE':
            op['curve'] = dict(op.get('curve', {}))
            op['curve']['q1'] = end
            if line.get('d'):
                op['curve']['q0'] = st.cursor
        else:
            raise PostIRError('UNEXPECTED_POINT', kind)
        st.cursor = end
    st.e = e1
    st.i += 1
    return op, line.get('p')


def plate_points_from_plan(plan, record):
    """{operation index: [p0, p1]} for every EXTRUDE, matched 1:1 to the plan curves."""
    curves = [c for contour in plan.contours for c in contour.curves]
    out = {}
    k = 0
    for i, op in enumerate(record['operations']):
        if op['op'] != 'EXTRUDE':
            continue
        if k >= len(curves):
            raise PostIRError('PLAN_RECORD_MISMATCH', 'more EXTRUDE than plan curves')
        c = curves[k]
        cj = op['curve']
        if (cj['vertex_from'] != c.vertex_from or cj['vertex_to'] != c.vertex_to
                or not same(cj['q0'], list(c.q0)) or not same(cj['q1'], list(c.q1))):
            raise PostIRError('PLAN_RECORD_MISMATCH', f'operation {i}')
        out[i] = [[float(v) for v in c.plate_start], [float(v) for v in c.plate_end]]
        k += 1
    return out


def encode_record(record, provenance, *, plate_points=None):
    """Yield the canonical POST-IR lines (without '\\n') of one source record."""
    check_source_record(record)
    check_provenance(provenance)
    head = {k: v for k, v in record.items()
            if k not in ('operations', 'content_sha256') and k not in TAIL_KEYS}
    prefix = _op_id_prefix(record)
    checker = ConsistencyChecker(head)
    header = {
        't': 'H', 'version': POST_IR_VERSION, 'kind': KIND, 'units': UNITS,
        'frames': IR_FRAMES, 'line_schema': LINE_SCHEMA,
        'source': {'pathir_version': record['pathir_version'],
                   'content_sha256': record['content_sha256'],
                   'operations': len(record['operations'])},
        'identity_summary': identity_summary(record['identity']),
        'provenance': provenance, 'record_head': head, 'op_id_prefix': prefix,
        'verification': {'source_status': record.get('status'),
                         'source_overall': (record.get('status_summary') or {}).get('overall'),
                         'evidence_id': record['content_sha256'],
                         'source_physical': record.get('physical'),
                         'physical': PHYSICAL,
                         'controller_execution': motion_5d.CONTROLLER_EXECUTION},
        'not_gcode': True,
    }
    digest = hashlib.sha256()

    def emit(text):
        digest.update(text.encode('utf-8') + b'\n')
        return text

    yield emit(canonical(header))
    st = _State(head, prefix)
    for i, op in enumerate(record['operations']):
        checker.feed(op)
        for text in _encode_op(op, st, (plate_points or {}).get(i)):
            yield emit(text)
    tail = {k: record.get(k) for k in TAIL_KEYS}
    consistency = checker.finish(tail)
    yield canonical({'t': 'T', 'operations': st.i, 'record_tail': tail,
                     'consistency': consistency, 'stream_sha256': digest.hexdigest()})


def _text_lines(path):
    path = Path(path)
    with open(path, 'rb') as raw:
        magic = raw.read(2)
    opener = gzip.open if magic == b'\x1f\x8b' else open
    with opener(path, 'rb') as f, io.TextIOWrapper(f, encoding='utf-8', newline='\n') as text:
        yield from text


def iter_ir(path):
    """Forward pass with O(1) state: ('H', header) · ('S', op, plate) … · ('T', trailer).

    Raises PostIRError for any structural, canonical-form or content-hash deviation."""
    source = _text_lines(path)
    try:
        yield from _iter_lines(source)
    finally:
        source.close()


def _iter_lines(source):
    digest = hashlib.sha256()
    st = header = trailer = None
    for n, raw_line in enumerate(source):
        if trailer is not None:
            raise PostIRError('DATA_AFTER_TRAILER')
        if not raw_line.endswith('\n'):
            raise PostIRError('TRUNCATED_LINE', f'line {n}')
        text = raw_line[:-1]
        try:
            obj = _loads(text)
        except json.JSONDecodeError as exc:
            raise PostIRError('MALFORMED_LINE', f'line {n}: {exc}') from None
        if not isinstance(obj, dict) or canonical(obj) != text:
            raise PostIRError('NON_CANONICAL_LINE', f'line {n}')
        t = obj.get('t')
        if n == 0:
            if t != 'H' or obj.get('version') != POST_IR_VERSION or obj.get('kind') != KIND:
                raise PostIRError('HEADER', 'missing header or unsupported version')
            check_provenance(obj.get('provenance'))
            header = obj
            st = _State(obj['record_head'], obj.get('op_id_prefix', ''))
            digest.update(raw_line.encode('utf-8'))
            yield 'H', header
            continue
        if t == 'T':
            if obj.get('stream_sha256') != digest.hexdigest():
                raise PostIRError('STREAM_HASH_MISMATCH')
            if obj.get('operations') != st.i or st.i != header['source']['operations']:
                raise PostIRError('OPERATION_COUNT')
            trailer = obj
            yield 'T', trailer
            continue
        digest.update(raw_line.encode('utf-8'))
        if t == 'D':
            if obj.get('f') not in FAMILIES or obj['f'] in st.defaults or \
                    not isinstance(obj.get('v'), dict):
                raise PostIRError('DEFAULTS_INVALID', str(obj.get('f')))
            st.defaults[obj['f']] = obj['v']
        elif t == 'S':
            op, plate = _decode_op(obj, st)
            yield 'S', op, plate
        else:
            raise PostIRError('UNKNOWN_LINE_TYPE', str(t))
    if header is None:
        raise PostIRError('HEADER', 'empty stream')
    if trailer is None:
        raise PostIRError('MISSING_TRAILER')


def load_record(path):
    """Rebuild the source record; its content hash must equal the header evidence id."""
    header = trailer = None
    ops, plates = [], {}
    for item in iter_ir(path):
        if item[0] == 'H':
            header = item[1]
        elif item[0] == 'S':
            if item[2] is not None:
                plates[len(ops)] = item[2]
            ops.append(item[1])
        else:
            trailer = item[1]
    record = {**header['record_head'], 'operations': ops, **trailer['record_tail']}
    record['content_sha256'] = evolve.sha(record)
    if record['content_sha256'] != header['source']['content_sha256']:
        raise PostIRError('RECORD_HASH_MISMATCH')
    return header, record, trailer, plates


def write_ir(path, lines, *, compress=False):
    """Atomic streamed write. Returns sizes and the SHA-256 of the uncompressed content."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f'.tmp{os.getpid()}')
    digest = hashlib.sha256()
    raw_bytes = 0
    with open(tmp, 'wb') as f:
        sink = gzip.GzipFile(filename='', mode='wb', fileobj=f, mtime=0, compresslevel=9) \
            if compress else f
        try:
            for text in lines:
                data = text.encode('utf-8') + b'\n'
                digest.update(data)
                raw_bytes += len(data)
                sink.write(data)
        finally:
            if compress:
                sink.close()
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return {'path': str(path), 'content_sha256': digest.hexdigest(),
            'content_bytes': raw_bytes, 'file_bytes': path.stat().st_size,
            'compressed': compress}


def content_sha256(path):
    digest = hashlib.sha256()
    for raw_line in _text_lines(path):
        digest.update(raw_line.encode('utf-8'))
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# lossless simplification: EXACT_COLLINEAR_MERGE_V1
# ---------------------------------------------------------------------------

def _param(a, b, c):
    """The rational t with b = a + t (c − a) exactly, or None (floats are rationals)."""
    t = None
    for ai, bi, ci in zip(a, b, c):
        fa, fb, fc = Fraction(float(ai)), Fraction(float(bi)), Fraction(float(ci))
        d = fc - fa
        if d == 0:
            if fb != fa:
                return None
            continue
        tt = (fb - fa) / d
        if t is None:
            t = tt
        elif tt != t:
            return None
    return t


def exact_collinear_run(curves):
    """True iff every interior vertex of the run lies exactly on the segment from the run
    start to the run end, in joint space AND in the plate frame, strictly ordered, with
    one fixed bed pose (Z1..Z3) along the run."""
    if len(curves) < 2:
        return False
    motors = tuple(curves[0].q0[2:])
    if any(tuple(c.q0[2:]) != motors or tuple(c.q1[2:]) != motors for c in curves):
        return False
    if any(a.q1 != b.q0 or a.vertex_to != b.vertex_from for a, b in zip(curves, curves[1:])):
        return False
    q_start, q_end = curves[0].q0, curves[-1].q1
    p_start, p_end = curves[0].plate_start, curves[-1].plate_end
    last = Fraction(0)
    for c in curves[:-1]:
        tq = _param(q_start, c.q1, q_end)
        tp = _param(p_start, c.plate_end, p_end)
        if tq is None or tp is None or not last < tq < 1 or not 0 < tp < 1:
            return False
        last = tq
    return True


def simplify_plan(plan, engine):
    """Merge exact-collinear consecutive edges of each contour (never across the seam,
    never across contours). Returns (new_plan or None, groups, rejection or None)."""
    if plan.failure is not None:
        return None, [], 'SOURCE_PLAN_UNRESOLVED'
    groups, contours = [], []
    for contour in plan.contours:
        curves, certs = contour.curves, contour.certificates
        out, out_certs = [], []
        j = 0
        while j < len(curves):
            k = j
            while k + 1 < len(curves) and exact_collinear_run(curves[j:k + 2]):
                k += 1
            if k == j:
                out.append(curves[j])
                out_certs.append(certs[j])
            else:
                run = curves[j:k + 1]
                merged = dp.Curve5D(
                    run[0].vertex_from, run[-1].vertex_to, run[0].s0_mm, run[-1].s1_mm,
                    run[0].plate_start, run[-1].plate_end, run[0].q0, run[-1].q1,
                    max(c.position_bound_mm for c in run),          # conservative
                    max(c.orientation_bound_deg for c in run))
                try:
                    cert = dp._check_motion(engine, merged.q0, merged.q1)   # fresh certificate
                except dp.ContourUnresolved as exc:
                    return None, groups, 'MERGED_SEGMENT_NOT_CERTIFIED:' + str(exc)
                out.append(merged)
                out_certs.append(cert)
                groups.append({'contour_id': contour.ref.contour_id,
                               'layer_id': contour.ref.layer_id,
                               'vertices': [run[0].vertex_from] + [c.vertex_to for c in run],
                               'source_edges': len(run),
                               'merged_curve_index': len(out) - 1})
            j = k + 1
        contours.append(dataclasses.replace(contour, curves=tuple(out),
                                             certificates=tuple(out_certs)))
    if not groups:
        return None, [], None
    transform = {'version': SIMPLIFY_VERSION, 'source_plan_digest': plan._source_stamp,
                 'groups_sha256': evolve.sha(groups), 'merged_groups': len(groups)}
    new_plan = dp.DepositionPlan({**plan.identity, 'post_transform': transform},
                                 plan.process_params, tuple(contours), None)
    return new_plan, groups, None


def _extrudes_by_contour(record):
    out = {}
    for op in record['operations']:
        if op['op'] == 'EXTRUDE':
            out.setdefault(op['contour_id'], []).append(op)
    return out


def prove_simplification(source, simplified, groups):
    """Equivalence proof of a simplified record against its source record.

    Motion: unchanged TRAVEL segments; every merged EXTRUDE spans exactly the source
    states and its interior source states lie exactly on it (re-checked here on the
    serialised values). Material: per group and in total, volume equal up to summation
    roundoff, cumulative E likewise (roundoff / filament area). Workpiece: same layer,
    width and normal; every source bead height and the merged bead height are one
    nominal height under HEIGHT_NUMERIC_EQ_V1 (flat-ended boxes on one line ⇒ the union
    is the merged box). Evidence: the simplified record is complete and consistent, and
    its certified minimum slack is not lower than the source's."""
    checks = {}
    src_c, new_c = check_record(source), check_record(simplified)
    checks['source_consistent_complete'] = src_c['status'] == 'CONSISTENT'
    checks['simplified_consistent_complete'] = new_c['status'] == 'CONSISTENT'
    travel_src = [(o['q0'], o['q1']) for o in source['operations'] if o['op'] == 'TRAVEL']
    travel_new = [(o['q0'], o['q1']) for o in simplified['operations'] if o['op'] == 'TRAVEL']
    checks['travel_segments_identical'] = same(travel_src, travel_new)
    process_json = source['identity']['process']
    area = math.pi * process_json['filament_diameter_mm'] ** 2 / 4.0
    e_roundoff = VOLUME_ROUNDOFF_MM3 / area
    src_by, new_by = _extrudes_by_contour(source), _extrudes_by_contour(simplified)
    group_rows = []
    ok_groups = True
    for g in groups:
        src_ops = [o for o in src_by.get(g['contour_id'], ())
                   if o['curve']['vertex_from'] in g['vertices'][:-1]]
        new_ops = [o for o in new_by.get(g['contour_id'], ())
                   if o['curve']['vertex_from'] == g['vertices'][0]
                   and o['curve']['vertex_to'] == g['vertices'][-1]]
        row = {'contour_id': g['contour_id'], 'vertices': g['vertices']}
        if len(src_ops) != g['source_edges'] or len(new_ops) != 1:
            row['ok'] = False
            row['reason'] = 'GROUP_NOT_FOUND'
            group_rows.append(row)
            ok_groups = False
            continue
        m = new_ops[0]
        span = (same(m['curve']['q0'], src_ops[0]['curve']['q0'])
                and same(m['curve']['q1'], src_ops[-1]['curve']['q1']))
        last = Fraction(0)
        on_line = True
        for o in src_ops[:-1]:
            t = _param(m['curve']['q0'], o['curve']['q1'], m['curve']['q1'])
            if t is None or not last < t < 1:
                on_line = False
                break
            last = t
        v_src = math.fsum(o['delta_volume_mm3'] for o in src_ops)
        f_src = math.fsum(o['deposition']['filament_mm'] for o in src_ops)
        dv = abs(m['delta_volume_mm3'] - v_src)
        dfil = abs(m['deposition']['filament_mm'] - f_src)
        ctx = dp.NominalLevelContext(m['layer_id'], m['layer_id'],
                                     tuple(next(c['normal_plate'] for c in simplified['contours']
                                                if c['contour_id'] == m['contour_id'])),
                                     m['deposition']['status'], m['deposition']['version'])
        h_new = max(m['deposition']['planned_height_mm'])
        heights = all(dp.same_nominal_bead_height(max(o['deposition']['planned_height_mm']),
                                                  h_new, ctx).same for o in src_ops)
        arc = (same(m['curve']['s0_mm'], src_ops[0]['curve']['s0_mm'])
               and same(m['curve']['s1_mm'], src_ops[-1]['curve']['s1_mm']))
        row.update({'span_identical': span, 'interior_exactly_on_segment': on_line,
                    'volume_abs_diff_mm3': dv, 'filament_abs_diff_mm': dfil,
                    'nominal_height_equal': heights, 'arc_length_identical': arc,
                    'source_ops': len(src_ops)})
        row['ok'] = (span and on_line and dv <= VOLUME_ROUNDOFF_MM3 and dfil <= e_roundoff
                     and heights and arc)
        ok_groups &= row['ok']
        group_rows.append(row)
    checks['groups_equivalent'] = ok_groups and bool(groups)
    dvol = abs(simplified['deposited_volume_mm3'] - source['deposited_volume_mm3'])
    de = abs(simplified['deposited_filament_mm'] - source['deposited_filament_mm'])
    checks['total_volume_equal_roundoff'] = dvol <= VOLUME_ROUNDOFF_MM3
    checks['total_e_equal_roundoff'] = de <= e_roundoff
    cov_src = {c['contour_id']: c['covered_mm'] for c in source['contours']}
    cov_new = {c['contour_id']: c['covered_mm'] for c in simplified['contours']}
    checks['coverage_identical'] = same(cov_src, cov_new)
    seams_src = [c['start_vertex'] for c in source['contours']]
    checks['seams_identical'] = seams_src == [c['start_vertex'] for c in simplified['contours']]
    s_src, s_new = src_c['metrics']['min_certified_slack_mm'], new_c['metrics']['min_certified_slack_mm']
    checks['certified_slack_not_lower'] = (s_src is not None and s_new is not None
                                           and s_new >= s_src)
    checks['same_layer_width_normal'] = same(source['identity']['process'],
                                             simplified['identity']['process'])
    status = 'LOSSLESS_PROVEN' if all(checks.values()) else 'REJECTED'
    return {'version': SIMPLIFY_VERSION, 'status': status, 'checks': checks,
            'groups': group_rows,
            'deltas': {'volume_mm3': dvol, 'filament_mm': de,
                       'e_roundoff_bound_mm': e_roundoff,
                       'volume_roundoff_bound_mm3': VOLUME_ROUNDOFF_MM3,
                       'min_certified_slack_mm': [s_src, s_new],
                       'travel_mm': [src_c['metrics']['travel_mm'], new_c['metrics']['travel_mm']],
                       'operations': [src_c['metrics']['operations'],
                                      new_c['metrics']['operations']]}}


# ---------------------------------------------------------------------------
# fresh-engine stream verification (resumable)
# ---------------------------------------------------------------------------

def _write_checkpoint(path, data):
    evolve.atomic_write_json(path, data)


def verify_stream(path, engine, *, checkpoint=None, every=16, stop_after=None):
    """Re-certify every TRAVEL / EXTRUDE of an IR file with ``engine`` (TASK-02.7.6B through
    the PATH-BRIDGE call) and compare with the stored evidence, while the consistency
    checker runs over the same single pass. A checkpoint (bound to the IR content hash)
    lets an interrupted verification resume; earlier segments are still decoded and
    consistency-checked, only their engine re-certification is skipped."""
    ir_sha = content_sha256(path)
    start_index, done, mismatches, resumed = 0, 0, [], None
    if checkpoint is not None and Path(checkpoint).is_file():
        cp = evolve.read_json(checkpoint)
        if cp.get('version') != VERIFY_VERSION or cp.get('ir_sha256') != ir_sha:
            raise PostIRError('CHECKPOINT_FOREIGN')
        start_index, done, mismatches = cp['next_index'], cp['verified'], cp['mismatches']
        resumed = start_index
    checker = header = None
    checked_now = 0
    machine_ok = None
    for item in iter_ir(path):
        if item[0] == 'H':
            header = item[1]
            checker = ConsistencyChecker(header['record_head'])
            ident = header['record_head']['identity']['machine']
            machine_ok = (ident.get('engine_sha256') == engine.engine_sha256
                          and ident.get('machine_fingerprint')
                          == engine.identity['machine_fingerprint'])
            continue
        if item[0] == 'T':
            report = checker.finish(item[1]['record_tail'])
            result = {'version': VERIFY_VERSION, 'ir_sha256': ir_sha,
                      'status': ('VERIFIED' if machine_ok and not mismatches
                                 and report['status'] == 'CONSISTENT'
                                 and report == item[1]['consistency'] else 'MISMATCH'),
                      'engine_matches_identity': machine_ok, 'segments_verified': done,
                      'mismatches': mismatches, 'consistency': report,
                      'trailer_consistency_equal': report == item[1]['consistency'],
                      'resumed_from_index': resumed}
            if checkpoint is not None and Path(checkpoint).is_file():
                Path(checkpoint).unlink()
            return result
        op = item[1]
        index = checker.i
        checker.feed(op)
        if op['op'] not in EMITTED or index < start_index:
            continue
        q0, q1 = (op['q0'], op['q1']) if op['op'] == 'TRAVEL' else \
            (op['curve']['q0'], op['curve']['q1'])
        try:
            fresh = dp._check_motion(engine, tuple(q0), tuple(q1))
        except dp.ContourUnresolved as exc:
            fresh = exc.record
        if not same(json.loads(canonical(fresh)), op.get('kinematics')):
            mismatches.append({'operation_index': index, 'op': op['op']})
        done += 1
        checked_now += 1
        if checkpoint is not None and done % every == 0:
            _write_checkpoint(checkpoint, {'version': VERIFY_VERSION, 'ir_sha256': ir_sha,
                                           'next_index': index + 1, 'verified': done,
                                           'mismatches': mismatches})
        if stop_after is not None and checked_now >= stop_after:
            if checkpoint is not None:
                _write_checkpoint(checkpoint, {'version': VERIFY_VERSION, 'ir_sha256': ir_sha,
                                               'next_index': index + 1, 'verified': done,
                                               'mismatches': mismatches})
            return {'version': VERIFY_VERSION, 'ir_sha256': ir_sha, 'status': 'INTERRUPTED',
                    'segments_verified': done, 'next_index': index + 1}
    raise PostIRError('MISSING_TRAILER')


# ---------------------------------------------------------------------------
# multi-objective view (no single selection)
# ---------------------------------------------------------------------------

def _better_eq(a, b, sense):
    return a <= b if sense == 'min' else a >= b


def pareto_flags(solutions, sense):
    """solutions: [{'id', 'objectives': {...}}]; exact (no ε) Pareto dominance on the
    declared objectives. Returns {id: {'pareto_front': bool, 'dominated_by': [...]}}."""
    out = {}
    for s in solutions:
        dominated_by = []
        for o in solutions:
            if o['id'] == s['id']:
                continue
            ge = all(_better_eq(o['objectives'][k], s['objectives'][k], v) for k, v in sense.items())
            gt = any(o['objectives'][k] != s['objectives'][k] for k in sense)
            if ge and gt:
                dominated_by.append(o['id'])
        out[s['id']] = {'pareto_front': not dominated_by, 'dominated_by': sorted(dominated_by)}
    return out
