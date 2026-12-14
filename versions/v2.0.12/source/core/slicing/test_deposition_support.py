"""FUNCTIONAL-DEMO-03: unified cross-section semantics and prior-bead support of the planar
process model (core.slicing.deposition_process, opt-in additions only)."""
from dataclasses import replace
import json
import math
from types import SimpleNamespace as NS
import unittest

import numpy as np

from core.slicing import deposition_process as process
from core.slicing import extrusion_math as m06

LEGACY_KEYS = [
    'status', 'reason', 'material_length_mm', 'height_interval_mm', 'planned_height_mm',
    'tip_clearance_interval_mm', 'tip_gap_from_support_mm', 'footprint_padding_mm',
    'support_source_id', 'support_status', 'tip_contact_status', 'volume_mm3', 'filament_mm',
    'invalid_parameters', 'version', 'volume_unit', 'extrusion_unit', 'material_length_frame',
    'cross_section_model', 'process_calibration']
W, H, D = 0.4, 0.2, 1.75
UP = (0.0, 0.0, 1.0)


def params(model=process.RECTANGULAR_BEAD, **kw):
    return replace(process.ProcessParams(0.4, W, H, D, 0.05), cross_section_model=model, **kw)


def support(prior, model, z=10.2, h=H):
    """prior = [(id, (x0, y0), (x1, y1)), ...] accepted beads with their top in plane z."""
    beads = [(i, (*a, z), (*b, z), h) for i, a, b in prior]
    return process.PriorBeadSupport.from_beads(z, beads, 'test-accepted', model, W)


class UnifiedCrossSectionTests(unittest.TestCase):
    def setUp(self):
        self.flat = process.FlatSupport(10.0, (-5, -5, 10, 10), 'fixture-plate')
        self.a, self.b = (0.0, 0.0, 10.2), (3.0, 4.0, 10.2)

    def evaluate(self, prm, sup=None, a=None, b=None, pb=3e-12, ob=1e-12, normal=UP):
        return process.evaluate_deposition_segment(
            prm, a or self.a, b or self.b, normal, self.flat if sup is None else sup,
            position_bound_mm=pb, orientation_bound_deg=ob)

    def test_default_record_is_the_legacy_record(self):
        ev = self.evaluate(params())
        record = ev.to_json()
        self.assertEqual(list(record), LEGACY_KEYS)
        self.assertEqual(record['cross_section_model'], process.RECTANGULAR_BEAD)
        h0, h1 = ev.planned_height_mm
        legacy = W * (h0 + (h1 - h0) / 2.0) * 5.0
        self.assertEqual(ev.volume_mm3, legacy)
        self.assertEqual(ev.filament_mm, legacy / (math.pi * (D / 2.0) * (D / 2.0)))

    def test_m06_models_use_the_slicer_kernel_bitwise(self):
        for model in process.M06_MODELS:
            with self.subTest(model=model):
                ev = self.evaluate(params(model))
                self.assertEqual(ev.status, process.ESTIMATED)
                section = m06.CrossSection.make(model, W, ev.planned_height_mm[0], D)
                self.assertEqual(ev.volume_mm3, section.volume_mm3(5.0))
                self.assertEqual(ev.filament_mm, section.filament_mm(5.0))
                record = ev.to_json()
                self.assertEqual(record['cross_section_model'], model)
                self.assertEqual(record['cross_section_kernel'], m06.KERNEL_VERSION)
                self.assertEqual(record['support_status'], 'FULL_FOOTPRINT')
                json.dumps(record, allow_nan=False)

    def test_rectangular_models_agree_and_rounded_is_the_stadium(self):
        legacy = self.evaluate(params())
        rect = self.evaluate(params(m06.RECTANGULAR_V1))
        rounded = self.evaluate(params(m06.ROUNDED_RECTANGULAR_V1))
        self.assertAlmostEqual(rect.filament_mm, legacy.filament_mm, delta=4e-16 * legacy.filament_mm)
        h = rounded.planned_height_mm[0]
        self.assertAlmostEqual(legacy.filament_mm / rounded.filament_mm,
                               W * h / (h * (W - h) + math.pi * h * h / 4.0), places=12)
        self.assertEqual(rounded.footprint_padding_mm, legacy.footprint_padding_mm)

    def test_rounded_domain_and_unknown_models_never_emit_material(self):
        thick = params(m06.ROUNDED_RECTANGULAR_V1, extrusion_width_mm=0.2, layer_height_mm=0.3)
        ev = self.evaluate(thick, a=(0, 0, 10.3), b=(3, 4, 10.3))
        self.assertEqual(ev.status, process.BLOCKED_PROCESS_PARAMETERS)
        self.assertEqual(ev.reason, 'CROSS_SECTION_MODEL_DOMAIN')
        self.assertIsNone(ev.filament_mm)
        for model in ('ROUNDED', '', None):
            with self.subTest(model=model):
                ev = self.evaluate(params(model))
                self.assertEqual(ev.status, process.BLOCKED_PROCESS_PARAMETERS)
                self.assertEqual(ev.invalid_parameters, ('cross_section_model',))
                self.assertIsNone(ev.filament_mm)

    def test_support_face_width_follows_the_model(self):
        self.assertEqual(process.support_face_width_mm(process.RECTANGULAR_BEAD, W, H), W)
        self.assertEqual(process.support_face_width_mm(m06.RECTANGULAR_V1, W, H), W)
        self.assertEqual(process.support_face_width_mm(m06.ROUNDED_RECTANGULAR_V1, W, H), W - H)
        self.assertEqual(process.support_face_width_mm(m06.ROUNDED_RECTANGULAR_V1, W, W), 0.0)
        for bad in (('X', W, H), (m06.RECTANGULAR_V1, 0.0, H), (m06.RECTANGULAR_V1, W, -H)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                process.support_face_width_mm(*bad)


class PriorBeadSupportTests(unittest.TestCase):
    a, b = (0.0, 0.0, 10.4), (2.0, 0.0, 10.4)

    def evaluate(self, prm, sup, a=None, b=None, pb=3e-12, ob=1e-12, normal=UP):
        return process.evaluate_deposition_segment(
            prm, a or self.a, b or self.b, normal, sup, position_bound_mm=pb,
            orientation_bound_deg=ob)

    def test_exactly_stacked_bead_is_fully_covered_for_both_models(self):
        for model in (process.RECTANGULAR_BEAD, *process.M06_MODELS):
            with self.subTest(model=model):
                sup = support([('acc-1', (0.0, 0.0), (2.0, 0.0))], model)
                ev = self.evaluate(params(model), sup)
                self.assertEqual(ev.status, process.ESTIMATED)
                self.assertEqual(ev.support_status, 'FULL_COVER')
                self.assertEqual(ev.support_source_id, 'test-accepted')
                detail = ev.to_json()['support_detail']
                self.assertEqual(detail['rule'], process.SUPPORT_COVER_RULE)
                self.assertEqual(detail['planned']['status'], 'ACCEPTED')
                self.assertEqual(detail['planned']['candidates'], ['acc-1'])
                self.assertEqual(detail['under_tip_bound']['status'], 'ACCEPTED')
                self.assertAlmostEqual(ev.planned_height_mm[0], H, places=12)
                json.dumps(ev.to_json(), allow_nan=False)

    def test_tip_bound_beyond_the_rule_margin_is_unknown_not_rejected(self):
        sup = support([('acc-1', (0.0, 0.0), (2.0, 0.0))], m06.RECTANGULAR_V1)
        ev = self.evaluate(params(m06.RECTANGULAR_V1), sup, pb=1e-6)
        self.assertEqual(ev.status, process.DEPOSITION_UNRESOLVED)
        self.assertEqual(ev.reason, 'SUPPORT_UNDER_TIP_BOUND_UNPROVEN')
        self.assertEqual(ev.support_status, 'SUPPORT_UNKNOWN')
        self.assertIsNone(ev.filament_mm)
        missing = self.evaluate(params(m06.RECTANGULAR_V1), sup, pb=None)
        self.assertEqual(missing.reason, 'CONTINUOUS_TIP_BOUND_REQUIRED')

    def test_partial_and_missing_support_are_rejected_with_a_witness(self):
        sup = support([('acc-1', (0.0, 0.1), (2.0, 0.1))], m06.RECTANGULAR_V1)
        ev = self.evaluate(params(m06.RECTANGULAR_V1), sup)
        self.assertEqual(ev.status, process.DEPOSITION_UNRESOLVED)
        self.assertEqual(ev.reason, 'PARTIAL_SUPPORT')
        self.assertEqual(ev.support_status, 'UNSUPPORTED')
        planned = ev.to_json()['support_detail']['planned']
        self.assertAlmostEqual(planned['covered_fraction'], 0.75, places=12)
        self.assertLess(planned['witness_xy'][1], -0.1)
        self.assertIsNone(ev.filament_mm)
        far = support([('acc-9', (5.0, 5.0), (7.0, 5.0))], m06.RECTANGULAR_V1)
        ev = self.evaluate(params(m06.RECTANGULAR_V1), far)
        self.assertEqual(ev.reason, 'NO_PRIOR_MATERIAL_BELOW')
        self.assertEqual(ev.support_status, 'UNSUPPORTED')

    def test_rounded_flats_do_not_bridge_two_adjacent_beads(self):
        prior = [('acc-l', (0.0, -0.2), (2.0, -0.2)), ('acc-r', (0.0, 0.2), (2.0, 0.2))]
        rect = self.evaluate(params(m06.RECTANGULAR_V1), support(prior, m06.RECTANGULAR_V1))
        self.assertEqual((rect.status, rect.support_status), (process.ESTIMATED, 'FULL_COVER'))
        rounded = self.evaluate(params(m06.ROUNDED_RECTANGULAR_V1),
                                support(prior, m06.ROUNDED_RECTANGULAR_V1))
        self.assertEqual(rounded.reason, 'PARTIAL_SUPPORT')
        self.assertEqual(rounded.support_status, 'UNSUPPORTED')
        self.assertAlmostEqual(
            rounded.to_json()['support_detail']['planned']['covered_fraction'], 0.0, places=12)

    def test_tilted_normal_and_plane_mismatch_fail_closed(self):
        sup = support([('acc-1', (0.0, 0.0), (2.0, 0.0))], m06.RECTANGULAR_V1)
        ev = self.evaluate(params(m06.RECTANGULAR_V1), sup, a=(0, 0, 10.4), b=(1, 0, 10.35),
                           normal=(0.05, 0.0, 1.0))
        self.assertEqual(ev.reason, 'DIRECTIONAL_SUPPORT_UNPROVEN')
        high = self.evaluate(params(m06.RECTANGULAR_V1), sup, a=(0, 0, 10.8), b=(2, 0, 10.8))
        self.assertEqual(high.reason, 'HEIGHT_OUTSIDE_PROCESS_WINDOW')
        with self.assertRaises(ValueError):
            process.PriorBeadSupport.from_beads(
                10.2, [('x', (0, 0, 10.2), (1, 0, 10.21), H)], 's', m06.RECTANGULAR_V1, W)
        with self.assertRaises(ValueError):            # duplicate identifiers
            process.PriorBeadSupport(10.2, (('x', ((0, 0), (1, 0), (1, 1))),
                                            ('x', ((0, 0), (1, 0), (1, 1)))), 's')
        with self.assertRaises(ValueError):            # clockwise face
            process.PriorBeadSupport(10.2, (('x', ((0, 0), (1, 1), (1, 0))),), 's')
        record = sup.to_json()
        self.assertEqual((record['kind'], record['rule'], record['faces']),
                         (process.PRIOR_BEAD_SUPPORT, process.SUPPORT_COVER_RULE, 1))

    def test_decision_equals_the_m19_history_rule(self):
        """The planar cover decision is TASK-MATH-19 ``_History.support`` on a flat patch."""
        from core.slicing import nonplanar_deposition as m19
        cases = {
            'stack': ([((0, 0), (2, 0))], ((0, 0), (2, 0))),
            'shift': ([((0, 0.1), (2, 0.1))], ((0, 0), (2, 0))),
            'adjacent': ([((0, -0.2), (2, -0.2)), ((0, 0.2), (2, 0.2))], ((0, 0), (2, 0))),
            'gap': ([((0, 0), (0.9, 0)), ((1.0, 0), (2, 0))], ((0, 0), (2, 0))),
            'cross': ([((x, -1), (x, 1)) for x in (0.2, 0.61, 1.02, 1.43, 1.84)],
                      ((0, 0), (2, 0))),
            'none': ([((5, 5), (6, 5))], ((0, 0), (2, 0))),
        }
        for name, (prior, (p, q)) in cases.items():
            with self.subTest(case=name):
                hist = m19._History(m19.DepositionPolicy(), bases=())
                faces = []
                for i, (s, e) in enumerate(prior):
                    top = process.bead_face_xy((*s, 0.2), (*e, 0.2), W)
                    corners = np.vstack([np.column_stack((top, np.full(4, z)))
                                         for z in (0.0, 0.2)])
                    hist.commit(f'p{i}', NS(corners=corners, top_xy=top, patch=0,
                                            slab=NS(index=0), layer_index=0), 'ACCEPTED')
                    faces.append((f'p{i}', top))
                bottom = process.bead_face_xy((*p, 0.2), (*q, 0.2), W)
                geom = NS(patch=0, layer_index=1, bottom_xy=bottom,
                          bottom=np.column_stack((bottom, np.full(4, 0.2))),
                          corners=np.vstack([np.column_stack((bottom, np.full(4, z)))
                                             for z in (0.2, 0.4)]),
                          slab=NS(lower=0.2))
                expected = hist.support(geom, NS(slopes=[0.0], values=[0.0]))
                got = process.PriorBeadSupport(0.2, tuple(faces), 'm19-equivalence').cover(bottom)
                self.assertEqual((got['status'], got['reason']),
                                 (expected['status'], expected['reason']))
                for key in ('residual_area_xy_mm2', 'covered_fraction', 'witness_xy',
                            'unsupported_area_xy_mm2'):
                    self.assertEqual(got.get(key), expected.get(key), key)


if __name__ == '__main__':
    unittest.main()
