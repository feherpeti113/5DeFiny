"""Prior-bead chronology, collision witnesses and limited model certificates."""
import unittest

import numpy as np

from core.machine.motion_5d import engine_for
from core.slicing.deposition_geometry import (
    BeadSegment, MODEL_WORKPIECE_CLEAR, NO_PRIOR_MATERIAL, WorkpieceModel,
    WORKPIECE_COLLISION, WORKPIECE_COLLISION_UNRESOLVED,
)


class PriorBeads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = engine_for('config-v1.2')

    def move(self, first=(210., 210., 20.), last=(210., 210., 20.)):
        q0 = (*first[:2], *(first[2],) * 3)
        q1 = (*last[:2], *(last[2],) * 3)
        return self.engine.segment(q0, q1)

    def bead(self, op='extrude-1', start=(-.5, 0., 0.), end=(.5, 0., 0.)):
        return BeadSegment(op, 'layer-7', start, end, (0., 0., 1.), .4, .2)

    def test_only_prior_deposited_material_blocks_travel(self):
        # Z1..Z3 = 19.9: the plate is 0.1 mm higher than at the tip plane, so the tip
        # crosses the prior bead (plate z -0.2..0) 0.1 mm below its top.
        model = WorkpieceModel()
        travel = self.move((206., 210., 19.9), (214., 210., 19.9))
        self.assertEqual(model.check_segment(self.engine, travel).status, NO_PRIOR_MATERIAL)
        self.assertTrue(model.deposit(self.bead()))
        collision = model.check_segment(self.engine, travel)
        self.assertEqual(collision.status, WORKPIECE_COLLISION)
        self.assertEqual(collision.reason, 'NOZZLE_TIP_INSIDE_PRIOR_BEAD')
        self.assertEqual(collision.witness.deposited_operation_id, 'extrude-1')
        self.assertEqual(collision.witness.deposited_layer_id, 'layer-7')
        self.assertEqual(collision.witness.component, 'nozzle_tip')
        self.assertGreater(collision.witness.u, 0.)
        self.assertLess(collision.witness.u, 1.)
        self.assertAlmostEqual(collision.witness.point_plate_mm[2], -0.1, places=9)
        self.assertEqual(model.stats()['segments'], 1)

    def test_registry_nozzle_box_below_the_tip_is_not_a_collision(self):
        # The registry nozzle box (2x2x4 mm, centred on the tip) reaches 2 mm below the
        # tip; only the part above the tip plane is a nozzle body for the workpiece check.
        model = WorkpieceModel()
        model.deposit(self.bead())
        bodies, tip = WorkpieceModel.head_bodies(self.engine, (210., 210., 20., 20., 20.))
        self.assertAlmostEqual(float(bodies['nozzle'][..., 2].min()), float(tip[2]), places=12)
        raw = self.engine.bodies_at((210., 210., 20., 20., 20.))['nozzle']
        self.assertAlmostEqual(float(raw[..., 2].min()), float(tip[2]) - 2.0, places=9)
        # tip skimming the bead top: touching, not interior -> never a clearance proof
        skim = model.check_segment(self.engine, self.move((206., 210., 20.), (214., 210., 20.)))
        self.assertEqual(skim.status, WORKPIECE_COLLISION_UNRESOLVED)
        self.assertIsNone(skim.witness)
        # 0.05 mm above the bead top: the swept head bounds are disjoint -> model clear
        above = model.check_segment(self.engine, self.move((206., 210., 20.05),
                                                           (214., 210., 20.05)))
        self.assertEqual(above.status, MODEL_WORKPIECE_CLEAR)
        self.assertEqual(above.reason, 'STATIONARY_PLATE_SWEEP_DISJOINT')

    def test_stationary_plate_disjoint_sweep_has_interval_bound(self):
        model = WorkpieceModel()
        model.deposit(self.bead())
        travel = self.move((180., 150., 20.), (230., 150., 20.))
        result = model.check_segment(self.engine, travel)
        self.assertEqual(result.status, MODEL_WORKPIECE_CLEAR)
        self.assertEqual(result.sampled_states, 2)

    def test_translating_plate_is_bounded_but_tilting_plate_stays_unresolved(self):
        model = WorkpieceModel()
        model.deposit(self.bead())
        # one common Z shift: the plate only translates -> whole-interval sweep bound
        shift = model.check_segment(self.engine, self.move((180., 150., 20.), (230., 150., 21.)))
        self.assertEqual(shift.status, MODEL_WORKPIECE_CLEAR)
        self.assertEqual(shift.reason, 'TRANSLATING_PLATE_SWEEP_DISJOINT')
        # Z1 alone changes: the plate tilts -> samples alone never certify the interval
        tilt = self.engine.segment((180., 150., 20., 20., 20.), (230., 150., 21., 20., 20.))
        result = model.check_segment(self.engine, tilt)
        self.assertEqual(result.status, WORKPIECE_COLLISION_UNRESOLVED)
        self.assertEqual(result.reason, 'CONTINUOUS_SEPARATION_UNPROVEN')
        self.assertIsNone(result.witness)

    def test_outer_box_overlap_cannot_prove_solid_collision(self):
        model = WorkpieceModel()
        model.deposit(self.bead(start=(-5., -5., 0.), end=(5., 5., 0.)))
        move = self.move((206., 214., 20.), (206., 214., 20.))
        result = model.check_segment(self.engine, move)
        self.assertEqual(result.status, WORKPIECE_COLLISION_UNRESOLVED)
        self.assertIsNone(result.witness)

    def test_continuing_bead_contact_is_local_and_never_hides_a_tip_collision(self):
        model = WorkpieceModel()
        model.deposit(self.bead(start=(-.1, 0., 0.), end=(0., 0., 0.)))
        pending = self.bead('extrude-2', (0., 0., 0.), (.1, 0., 0.))
        # tip ON the prior bead top (zero clearance): touching -> unresolved, nothing added
        touching = self.move((210., 210., 20.), (210.1, 210., 20.))
        local = model.check_segment(self.engine, touching, kind='EXTRUDE', pending_bead=pending)
        self.assertEqual(local.status, WORKPIECE_COLLISION_UNRESOLVED)
        self.assertEqual(local.prior_segments, 1)
        self.assertEqual(model.stats()['segments'], 1)
        # positive tip clearance: the continuation is separated in the model
        lifted = self.move((210., 210., 20.05), (210.1, 210., 20.05))
        clear = model.check_segment(self.engine, lifted, kind='EXTRUDE', pending_bead=pending)
        self.assertEqual(clear.status, MODEL_WORKPIECE_CLEAR)
        # a tip below the prior bead top is a collision even for the continuing bead
        sunk = self.move((209.95, 210., 19.95), (210.1, 210., 19.95))
        check = model.check_segment(self.engine, sunk, kind='EXTRUDE', pending_bead=pending)
        self.assertEqual(check.status, WORKPIECE_COLLISION)
        self.assertEqual(check.reason, 'NOZZLE_TIP_INSIDE_PRIOR_BEAD')

    def test_head_collision_cannot_receive_nozzle_contact_treatment(self):
        model = WorkpieceModel()
        model.deposit(self.bead(start=(-.1, 0., 12.), end=(0., 0., 12.)))
        pending = self.bead('extrude-2', (0., 0., 12.), (.1, 0., 12.))
        result = model.check_segment(self.engine, self.move(), kind='EXTRUDE', pending_bead=pending)
        self.assertEqual(result.status, WORKPIECE_COLLISION)
        self.assertEqual(result.witness.component, 'head_cover')

    def test_tilted_bead_cross_section_is_placed_relative_to_layer_normal(self):
        normal = (0., -.6, .8)
        bead = BeadSegment('inclined', 'tilted', (0., 0., 2.), (2., 0., 2.), normal, .6, .4)
        box = bead.box()
        top = np.array((1., 0., 2.))
        np.testing.assert_allclose(box.center, top - .2 * np.array(normal))
        np.testing.assert_allclose(box.axes.T @ box.axes, np.eye(3), atol=1e-14)
        distances = (box.corners() - top) @ normal
        np.testing.assert_allclose((distances.min(), distances.max()), (-.4, 0.), atol=1e-14)

    def test_deposit_limit_keeps_active_prior_geometry(self):
        model = WorkpieceModel(max_segments=1)
        self.assertTrue(model.deposit(self.bead()))
        prior = model.stats()
        self.assertFalse(model.deposit(self.bead('extrude-2')))
        self.assertEqual(model.stats(), prior)
        sunk = self.move((210., 210., 19.9), (210., 210., 19.9))
        self.assertEqual(model.check_segment(self.engine, sunk).status, WORKPIECE_COLLISION)

    def test_bucket_limit_rejects_oversized_bead_and_bounds_queries(self):
        model = WorkpieceModel(max_buckets_per_segment=8, max_query_buckets=1)
        self.assertFalse(model.deposit(self.bead(start=(-40., 0., 0.), end=(40., 0., 0.))))
        self.assertTrue(model.deposit(self.bead()))
        check = model.check_segment(self.engine, self.move())
        self.assertEqual(check.status, WORKPIECE_COLLISION_UNRESOLVED)
        self.assertEqual(check.reason, 'RESOURCE_LIMIT')

    def test_rejects_invalid_bead_geometry(self):
        for end, width, height in (((0., 0., 0.), .4, .2), ((1., 0., 1.), .4, .2),
                                   ((1., 0., 0.), -1., .2), ((1., 0., 0.), .4, float('inf'))):
            with self.subTest(end=end, width=width, height=height), self.assertRaises(ValueError):
                BeadSegment('wrong', 'layer-1', (0., 0., 0.), end, (0., 0., 1.), width, height)
