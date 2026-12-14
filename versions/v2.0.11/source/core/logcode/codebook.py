"""Central, versioned code dictionary (LOG-CODE-01).

Every status / error code already used by the studies is listed here with its
ORIGINAL value and meaning; nothing is renumbered. Codes live in namespaces
(``<source>.<kind>``) because the same kind name means different things in
different databases (e.g. ``origin`` 0 = ``none`` in the TASK-02.7.5
validation DB, but ``endpoint_bound`` in the TASK-02.7.6A transition DB).

Each namespace has a ``base``; ``global_id = base + value`` (enums) or
``base + bit index`` (flags) is unique over the whole dictionary. The
dictionary is append-only: a later version may add namespaces or values, never
change an existing (namespace, value) → name. Unknown values decode to an
explicit ``UNKNOWN<ns:value>`` label (forward compatible), unknown flag bits to
``UNKNOWN_BIT_<k>``; the raw integer is always kept.
"""
from __future__ import annotations

import hashlib
import json

CODEBOOK_VERSION = 2
# v1 → v2 (TASK-02.7.6A.1, append-only): t0276a.flag bits 32768 / 65536,
# namespaces t02761.geo_method / t02761.reason / t02761.stratum, source kind
# 'requalification_02761'. No existing (namespace, value) changed.

ENGINE_STATES = {0: 'VALID', 1: 'COLLISION:CLEARANCE', 2: 'COLLISION:INTERSECTION',
                 3: 'OUT_OF_LIMITS', 4: 'UNKNOWN'}

# namespace → (kind, base, {value: name}, sources)
_SPEC = {
    # boundary_search.py state codes (search samples, probes, transition samples)
    'engine.sample_state': ('enum', 1000, ENGINE_STATES,
                            ['core/machine/boundary_search.py STATE_NAMES']),
    # head_position_search.py CLASSES / CLASS_CODE (TASK-02.7.4 / 02.7.5 7-class labels)
    'hp.class': ('enum', 2000, {0: 'FREE', 1: 'HEAD_TO_BED', 2: 'BEAM_TO_BED', 3: 'MIXED',
                                4: 'OUT_OF_LIMITS', 5: 'UNKNOWN', 6: 'OTHER_PAIR'},
                 ['core/machine/head_position_search.py CLASSES']),
    # TASK-02.7.5 final validation.sqlite → codes
    'v0275.state': ('enum', 3000, {0: 'FREE', 1: 'HEAD_TO_BED', 2: 'BEAM_TO_BED',
                                   3: 'OUT_OF_LIMITS', 4: 'UNKNOWN'},
                    ['validation.sqlite codes kind=state']),
    'v0275.pair': ('enum', 3100, {0: 'None', 1: 'HEAD_TO_BED', 2: 'BEAM_TO_BED', 3: 'OTHER'},
                   ['validation.sqlite codes kind=pair']),
    'v0275.origin': ('enum', 3200, {0: 'none', 1: 'search_sample', 2: 'direct_pass_02_7_5',
                                    3: 'validation_direct'},
                     ['validation.sqlite codes kind=origin']),
    'v0275.raw': ('enum', 3300, ENGINE_STATES, ['validation.sqlite codes kind=raw']),
    # TASK-02.7.6A transitions.sqlite → codes (and motion_transition.py constants)
    't0276a.status': ('enum', 4000, {0: 'NO_DETECTED_VIOLATION', 1: 'CLEARANCE_VIOLATION',
                                     2: 'INTERSECTION', 3: 'ACTUATOR_LIMIT', 4: 'UNRESOLVED'},
                      ['transitions.sqlite codes kind=status', 'motion_transition.STATUSES']),
    't0276a.rule': ('enum', 4100, {0: 'JOINT_LINEAR', 1: 'POSE_LINEAR'},
                    ['transitions.sqlite codes kind=rule', 'motion_transition.RULES']),
    't0276a.axis': ('enum', 4200, {0: 'azimuth', 1: 'tilt', 2: 'z'},
                    ['transitions.sqlite codes kind=axis']),
    't0276a.pair': ('enum', 4300, {0: 'None', 1: 'HEAD_TO_BED', 2: 'BEAM_TO_BED', 3: 'OTHER'},
                    ['transitions.sqlite codes kind=pair', 'motion_transition.PAIRS']),
    't0276a.sample_code': ('enum', 4400, ENGINE_STATES,
                           ['transitions.sqlite codes kind=sample_code']),
    't0276a.origin': ('enum', 4500, {0: 'endpoint_bound', 1: 'adaptive', 2: 'case'},
                      ['transitions.sqlite codes kind=origin']),
    't0276a.flag': ('flags', 4600, {1: 'CLEARANCE', 2: 'INTERSECTION', 4: 'ACTUATOR',
                                    8: 'UNKNOWN', 16: 'UNBOUNDED', 32: 'BUDGET', 64: 'TIE',
                                    128: 'ENDPOINT_MISMATCH', 256: 'INTERIOR_DIP',
                                    512: 'ACT_NONMONOTONIC',
                                    # TASK-02.7.6A certify phase (appended, script CERT_FLAGS)
                                    1024: 'GEOMETRY_OK', 2048: 'ACTUATOR_OK',
                                    4096: 'MECHANICS_OK', 8192: 'INTERPOLATION_CHECKED',
                                    16384: 'KINEMATIC_UNCHECKED',
                                    # TASK-02.7.6A.1 (appended, motion_bound.FLAGS_V2)
                                    32768: 'SEPARATION_CERTIFICATE',
                                    65536: 'GEOM_V1_ONLY'},
                    ['transitions.sqlite codes kind=flag', 'motion_transition.FLAGS',
                     'task_02_07_06a_transitions.CERT_FLAGS', 'motion_bound.FLAGS_V2']),
    # TASK-02.7.6A.1 requalification.sqlite / transitions_v2.fxcb
    't02761.geo_method': ('enum', 4700, {0: 'NONE', 1: 'ENDPOINT_SPEED_V2',
                                         2: 'ADAPTIVE_SPEED_V2', 3: 'ADAPTIVE_SEPARATION_V2',
                                         4: 'SAMPLE_VIOLATION'},
                          ['task_02_07_06a_1_requalify.GEO_METHODS']),
    't02761.reason': ('enum', 4800, {0: 'NONE', 1: 'BOUND_NOT_CLOSED_AT_MIN_DU',
                                     2: 'SAMPLE_BUDGET', 3: 'ENDPOINT_MISMATCH',
                                     4: 'UNKNOWN_PART', 5: 'BOUND_ERROR',
                                     6: 'KINEMATIC_UNCHECKED', 7: 'ENDPOINT_UNDEFINED',
                                     8: 'VIOLATION'},
                      ['task_02_07_06a_1_requalify.REASONS']),
    't02761.stratum': ('enum', 4900, {0: 'random', 1: 'near_boundary', 2: 'nonmonotonic',
                                      3: 'separation'},
                       ['task_02_07_06a_1_requalify.STRATA']),
}

# source DB `codes` table kind → namespace (per known source)
SOURCE_KINDS = {
    'validation_0275': {'state': 'v0275.state', 'pair': 'v0275.pair',
                        'origin': 'v0275.origin', 'raw': 'v0275.raw'},
    'transitions_0276a': {'status': 't0276a.status', 'rule': 't0276a.rule',
                          'axis': 't0276a.axis', 'pair': 't0276a.pair',
                          'sample_code': 't0276a.sample_code', 'flag': 't0276a.flag',
                          'origin': 't0276a.origin'},
    'requalification_02761': {'status': 't0276a.status', 'rule': 't0276a.rule',
                              'axis': 't0276a.axis', 'pair': 't0276a.pair',
                              'flag': 't0276a.flag', 'origin': 't0276a.origin',
                              'geo_method': 't02761.geo_method', 'reason': 't02761.reason',
                              'stratum': 't02761.stratum'},
}

# coded columns of the TASK-02.7.6A tables (table → column → namespace)
COLUMN_CODES_0276A = {
    'grid_transitions': {'axis': 't0276a.axis', 'status': 't0276a.status',
                         'flags': 't0276a.flag', 'min_pair': 't0276a.pair',
                         'origin': 't0276a.origin', 'geo_status': 't0276a.status',
                         'geo_flags': 't0276a.flag'},
    'kinematic_checks': {'axis': 't0276a.axis', 'prev_status': 't0276a.status',
                         'prev_flags': 't0276a.flag', 'new_status': 't0276a.status'},
    'nodes': {'code': 'engine.sample_state', 'stored_state': 'v0275.state'},
    'transition_detail': {'worst_code': 'engine.sample_state'},
    'case_transitions': {'flags': 't0276a.flag'},
    'control_metrics': {'axis': 't0276a.axis'},
    'samples': {'code': 't0276a.sample_code', 'pair': 't0276a.pair'},
}

# TASK-02.7.6A.1 transitions_v2.fxcb
COLUMN_CODES_02761 = {
    'grid_transitions_v2': {'axis': 't0276a.axis', 'status': 't0276a.status',
                            'flags': 't0276a.flag', 'geo_status': 't0276a.status',
                            'geo_flags': 't0276a.flag', 'geo_method': 't02761.geo_method',
                            'reason': 't02761.reason', 'old_status': 't0276a.status',
                            'old_flags': 't0276a.flag', 'old_geo_status': 't0276a.status',
                            'old_origin': 't0276a.origin'},
}


class CodebookError(ValueError):
    pass


class Codebook:
    def __init__(self, spec=None, version=CODEBOOK_VERSION):
        self.version = version
        self.ns = {}
        for name, (kind, base, codes, sources) in (spec or _SPEC).items():
            self.ns[name] = {'kind': kind, 'base': int(base),
                             'codes': {int(k): str(v) for k, v in codes.items()},
                             'sources': list(sources)}
        self._check()

    def _check(self):
        """Unique global ids; flags are single bits; bases leave room (< 100 ids)."""
        seen = {}
        for name, n in self.ns.items():
            for value in n['codes']:
                if n['kind'] == 'flags':
                    if value <= 0 or value & (value - 1):
                        raise CodebookError(f'{name}: {value} nem egyetlen bit')
                    gid = n['base'] + value.bit_length() - 1
                else:
                    if value < 0 or value >= 100:
                        raise CodebookError(f'{name}: {value} kívül esik 0…99-en')
                    gid = n['base'] + value
                if gid in seen:
                    raise CodebookError(f'ütköző globális kód {gid}: {seen[gid]} és {name}')
                seen[gid] = (name, value)
        self.global_ids = seen

    # -- decode ------------------------------------------------------------------
    def name(self, namespace, value):
        n = self.ns.get(namespace)
        if n is None:
            return f'UNKNOWN<{namespace}:{value}>'
        value = int(value)
        if n['kind'] == 'flags':
            return '|'.join(self.flag_names(namespace, value)) or 'NONE'
        return n['codes'].get(value, f'UNKNOWN<{namespace}:{value}>')

    def flag_names(self, namespace, value):
        n = self.ns[namespace]
        out, rest = [], int(value)
        for bit, label in sorted(n['codes'].items()):
            if rest & bit:
                out.append(label)
                rest &= ~bit
        k = 0
        while rest:
            if rest & 1:
                out.append(f'UNKNOWN_BIT_{k}')
            rest >>= 1
            k += 1
        return out

    def is_known(self, namespace, value):
        n = self.ns.get(namespace)
        if n is None:
            return False
        if n['kind'] == 'flags':
            known = 0
            for bit in n['codes']:
                known |= bit
            return int(value) & ~known == 0
        return int(value) in n['codes']

    def global_id(self, namespace, value):
        n = self.ns[namespace]
        if n['kind'] == 'flags':
            raise CodebookError('jelzőmezőnek bitenként van globális kódja')
        return n['base'] + int(value) if int(value) in n['codes'] else None

    # -- identity / versioning --------------------------------------------------------
    def to_json(self):
        return {'version': self.version,
                'namespaces': {k: {'kind': v['kind'], 'base': v['base'],
                                   'codes': {str(c): s for c, s in sorted(v['codes'].items())},
                                   'sources': v['sources']} for k, v in self.ns.items()}}

    @classmethod
    def from_json(cls, data):
        spec = {k: (v['kind'], v['base'], {int(c): s for c, s in v['codes'].items()},
                    v.get('sources', [])) for k, v in data['namespaces'].items()}
        return cls(spec, data['version'])

    def sha256(self):
        return hashlib.sha256(json.dumps(self.to_json(), sort_keys=True).encode()).hexdigest()

    def extends(self, older):
        """True if this dictionary keeps every (namespace, value) → name of ``older``."""
        for name, n in older.ns.items():
            mine = self.ns.get(name)
            if mine is None or mine['kind'] != n['kind'] or mine['base'] != n['base']:
                return False
            for value, label in n['codes'].items():
                if mine['codes'].get(value) != label:
                    return False
        return True

    def verify_source_codes(self, source, rows):
        """Compare a source DB ``codes`` table (kind, code, name) with the dictionary."""
        kinds = SOURCE_KINDS[source]
        problems = []
        for kind, code, label in rows:
            ns = kinds.get(kind)
            if ns is None:
                problems.append(f'ismeretlen kind: {kind}')
                continue
            want = self.ns[ns]['codes'].get(int(code))
            if want != label:
                problems.append(f'{kind}={code}: forrás {label!r}, szótár {want!r}')
        return problems


DEFAULT = Codebook()
