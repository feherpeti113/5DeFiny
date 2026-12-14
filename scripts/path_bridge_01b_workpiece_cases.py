"""PATH-BRIDGE-01B GATE-III reference cases on the v2.0.12 machine model (config-v1.2).

Plate frame: Z1 = Z2 = Z3 = 20 mm puts the plate top at the nozzle-tip plane (plate-local
z 0 at the tip). A larger common Z value lowers the plate (tip above the material), a
smaller one raises it (tip below the material top). Every machine move used here is first
checked by the unchanged TASK-02.7.6B engine (NO_DETECTED_VIOLATION + four certificates).
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import sys


def workpiece_cases(engine=None):
    from core.machine import motion_5d as motion
    from core.slicing import deposition_geometry as wp

    if engine is None:
        engine = motion.engine_for('config-v1.2')
    assert engine.profile.name == 'config-v1.2'
    filament_area = math.pi * (1.75 / 2) ** 2           # explicit test parameter, not a default

    def machine_move(first, last, extrusion_mm=0.0, motors=None):
        q0 = (first[0], first[1], *(motors[0] if motors else (first[2],) * 3))
        q1 = (last[0], last[1], *(motors[1] if motors else (last[2],) * 3))
        move = engine.segment(q0, q1, extrusion_mm=extrusion_mm)
        ev = engine.evaluate(move)
        assert ev.status == motion.NO_DETECTED_VIOLATION, ev.status
        assert all(ev.certificates[key] is True for key in motion.CERTIFICATES)
        return move, {'q0': list(q0), 'q1': list(q1), 'machine_certificate': ev.certificate()}

    def bead(name, start, end, layer='reference-layer'):
        return wp.BeadSegment(name, layer, start, end, (0., 0., 1.), .4, .2)

    def deposit(model, piece, clearance=0.05):
        """Extrude the bead with the tip `clearance` above its top, check, then commit."""
        length = math.dist(piece.p0, piece.p1)
        first = (210. + piece.p0[0], 210. + piece.p0[1], 20. + clearance - piece.p0[2])
        last = (210. + piece.p1[0], 210. + piece.p1[1], 20. + clearance - piece.p1[2])
        volume = length * piece.width_mm * piece.height_mm
        move, meta = machine_move(first, last, volume / filament_area)
        check = model.check_segment(engine, move, kind='EXTRUDE', pending_bead=piece)
        recorded = (check.status in (wp.NO_PRIOR_MATERIAL, wp.MODEL_WORKPIECE_CLEAR)
                    and model.deposit(piece))
        return {**meta, 'check_before_commit': check.to_json(), 'recorded': recorded,
                'prior_segments_seen': check.prior_segments,
                'bead': {'operation_id': piece.operation_id, 'p0': piece.p0, 'p1': piece.p1,
                         'width_mm': piece.width_mm, 'height_mm': piece.height_mm,
                         'volume_mm3': volume, 'filament_mm': volume / filament_area}}

    out = {'geometry_version': wp.WORKPIECE_GEOMETRY_VERSION, 'nozzle_rule': wp.NOZZLE_BODY_RULE,
           'profile': engine.identity,
           'scope': 'korábban lerakott, téglalap-keresztmetszetű modellszálak a fúvókacsúcs '
                    '(pont), a csúcs feletti fúvókadoboz, a fűtőblokk és a fejburkolat ellen'}

    # 1 chronology: a bead is invisible before its own commit, visible afterwards
    model = wp.WorkpieceModel()
    crossing, crossing_meta = machine_move((206., 210., 19.9), (214., 210., 19.9))
    before = model.check_segment(engine, crossing)
    first = deposit(model, bead('seed', (-.5, 0., 0.), (.5, 0., 0.)))
    after = model.check_segment(engine, crossing)
    assert before.status == wp.NO_PRIOR_MATERIAL and first['recorded']
    assert after.status == wp.WORKPIECE_COLLISION
    assert after.reason == 'NOZZLE_TIP_INSIDE_PRIOR_BEAD' and 0.0 < after.witness.u < 1.0
    out['chronology_and_proven_tip_collision'] = {
        **crossing_meta, 'before_deposition': before.to_json(), 'deposition': first,
        'after_deposition': after.to_json(),
        'proof': 'a fúvókacsúcs PONTJA szigorúan a korábbi szál belsejében van '
                 '(alakfüggetlen; minden fúvóka tartalmazza a saját csúcsát)'}

    # 2 E = 0 travel against the prior bead: skimming the top (touch) stays unresolved,
    #   0.05 mm above it the whole interval is separated in the model
    skim, skim_meta = machine_move((206., 210., 20.), (214., 210., 20.))
    above, above_meta = machine_move((206., 210., 20.05), (214., 210., 20.05))
    r_skim, r_above = model.check_segment(engine, skim), model.check_segment(engine, above)
    assert r_skim.status == wp.WORKPIECE_COLLISION_UNRESOLVED
    assert r_above.status == wp.MODEL_WORKPIECE_CLEAR
    out['e0_travel_over_prior_bead'] = {
        'touching_top': {**skim_meta, 'check': r_skim.to_json()},
        'clearance_0_05': {**above_meta, 'check': r_above.to_json()}}

    # 3 the registry nozzle box (2 mm below the tip) would have reported a collision here
    bodies, tip = wp.WorkpieceModel.head_bodies(engine, above.q0)
    raw = engine.bodies_at(above.q0)['nozzle']
    out['nozzle_placeholder'] = {
        'registry_box_z_model_mm': [float(raw[..., 2].min()), float(raw[..., 2].max())],
        'clipped_box_z_model_mm': [float(bodies['nozzle'][..., 2].min()),
                                   float(bodies['nozzle'][..., 2].max())],
        'tip_z_model_mm': float(tip[2]),
        'note': 'a regiszter (és a 02.7.6B) fúvókadoboza változatlan; csak a munkadarab-'
                'ellenőrzés nem tekinti fúvókának a csúcs alatti részt'}

    # 4 head body (model box) collision: a tall prior bead reaches the head cover
    tall = wp.WorkpieceModel()
    assert tall.deposit(wp.BeadSegment('tall-wall', 'reference-layer', (-1., 0., 12.),
                                       (1., 0., 12.), (0., 0., 1.), .4, .2))
    head_move, head_meta = machine_move((210., 210., 20.05), (210., 210., 20.05))
    r_head = tall.check_segment(engine, head_move)
    assert r_head.status == wp.WORKPIECE_COLLISION and r_head.witness.component == 'head_cover'
    out['head_cover_model_box_collision'] = {**head_meta, 'check': r_head.to_json(),
                                             'proof': 'modellezett (befoglaló, APPROXIMATE) '
                                                      'fejburkolat-doboz belseje'}

    # 5 translation (one common Z shift) is bounded; a tilting move stays unresolved
    shift, shift_meta = machine_move((180., 150., 20.), (230., 150., 21.))
    tilt, tilt_meta = machine_move((180., 150., 20.), (230., 150., 20.),
                                   motors=((20., 20., 20.), (21., 20., 20.)))
    r_shift, r_tilt = model.check_segment(engine, shift), model.check_segment(engine, tilt)
    assert r_shift.status == wp.MODEL_WORKPIECE_CLEAR
    assert r_tilt.status == wp.WORKPIECE_COLLISION_UNRESOLVED
    out['translating_plate_bounded'] = {**shift_meta, 'check': r_shift.to_json()}
    out['tilting_plate_unresolved'] = {**tilt_meta, 'check': r_tilt.to_json(),
                                       'reason': 'a ritka mintavétel nem tanúsít folytonos '
                                                 'mentességet billenő asztalnál'}

    # 6 continuing bead: touching is unresolved and adds nothing; tip inside is a collision
    adj = wp.WorkpieceModel()
    seed = deposit(adj, bead('local-seed', (-.1, 0., 0.), (0., 0., 0.)))
    pending = bead('local-next', (0., 0., 0.), (.1, 0., 0.))
    touching, touching_meta = machine_move((210., 210., 20.), (210.1, 210., 20.))
    sunk, sunk_meta = machine_move((209.95, 210., 19.95), (210.1, 210., 19.95))
    r_touch = adj.check_segment(engine, touching, kind='EXTRUDE', pending_bead=pending)
    r_sunk = adj.check_segment(engine, sunk, kind='EXTRUDE', pending_bead=pending)
    assert r_touch.status == wp.WORKPIECE_COLLISION_UNRESOLVED
    assert r_sunk.status == wp.WORKPIECE_COLLISION and adj.stats()['segments'] == 1
    out['continuing_bead'] = {'prior': seed, 'touching': {**touching_meta,
                                                          'check': r_touch.to_json()},
                              'tip_below_prior_top': {**sunk_meta, 'check': r_sunk.to_json()},
                              'committed_after_failures': adj.stats()['segments']}

    # 7 resource limits: a rejected commit leaves the active index intact; a too wide
    #   query is RESOURCE_LIMIT (unresolved), never "clear"
    limited = wp.WorkpieceModel(max_segments=1)
    assert limited.deposit(bead('only', (-.5, 0., 0.), (.5, 0., 0.)))
    snapshot = limited.stats()
    rejected = limited.deposit(bead('second', (20., 0., 0.), (21., 0., 0.)))
    query = wp.WorkpieceModel(max_query_buckets=1)
    assert query.deposit(bead('query-seed', (-.5, 0., 0.), (.5, 0., 0.)))
    r_query = query.check_segment(engine, crossing)
    assert not rejected and limited.stats() == snapshot
    assert r_query.status == wp.WORKPIECE_COLLISION_UNRESOLVED and r_query.reason == 'RESOURCE_LIMIT'
    out['resource_limit'] = {'rejected_commit': not rejected,
                             'index_preserved': limited.stats() == snapshot,
                             'query_limit': r_query.to_json()}
    out['index_after_cases'] = model.stats()
    return out


if __name__ == '__main__':
    project = Path(sys.argv[1] if len(sys.argv) > 1 else '.').resolve()
    sys.path.insert(0, str(project / 'versions/v2.0.12/source'))
    print(json.dumps(workpiece_cases(), indent=2, sort_keys=True, allow_nan=False, default=str))
