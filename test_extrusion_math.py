"""TASK-MATH-06 – extrusion cross-section kernel: analytic matrix and invariants.

Expected values come from an independent 50-digit Decimal computation of the
stadium area (rectangle (w − h)·h plus a disc of diameter h) and the filament disc,
not from the code under test.
"""

import csv
from decimal import Decimal, getcontext
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import trimesh


ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    from core import slicer
    from core.machine import calibration
    from core.path import export_csv
    from core.slicing import extrusion_math as em

getcontext().prec = 50
PI = Decimal('3.14159265358979323846264338327950288419716939937510')
WIDTHS = (0.30, 0.40, 0.45, 0.60, 0.80)
HEIGHTS = (0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40)
DIAMETERS = (1.75, 2.85)
LENGTHS = (0.0, 1.0, 10.0, 100.0, 1000.0)
REL = 1e-14


def ref_area(model, w, h):
    w, h = Decimal(w), Decimal(h)
    if model == 'RECTANGULAR_V1':
        return w * h
    return (w - h) * h + PI * (h / 2) ** 2          # stadium: rectangle + disc


def ref_filament_area(d):
    return PI * (Decimal(d) / 2) ** 2


def close(a, b, rel=REL):
    return abs(Decimal(a) - Decimal(b)) <= Decimal(rel) * max(abs(Decimal(b)), Decimal('1e-300'))


def box(height=2.0):
    mesh = trimesh.creation.box((10.0, 10.0, height))
    mesh.apply_translation((0.0, 0.0, height / 2.0))
    return mesh


class KernelMatrixTests(unittest.TestCase):
    def test_full_matrix_against_independent_reference(self):
        valid = invalid = 0
        for model in em.MODELS:
            for w in WIDTHS:
                for h in HEIGHTS:
                    if model == em.ROUNDED_RECTANGULAR_V1 and h > w:
                        with self.assertRaises(em.ExtrusionModelError) as raised:
                            em.CrossSection.make(model, w, h, 1.75)
                        self.assertEqual(raised.exception.code, 'ROUNDED_HEIGHT_EXCEEDS_WIDTH')
                        invalid += 1
                        continue
                    for d in DIAMETERS:
                        sec = em.CrossSection.make(model, w, h, d)
                        self.assertTrue(close(sec.bead_area_mm2, ref_area(model, w, h)))
                        self.assertTrue(close(sec.filament_area_mm2, ref_filament_area(d)))
                        for length in LENGTHS:
                            v_ref = ref_area(model, w, h) * Decimal(length)
                            e_ref = v_ref / ref_filament_area(d)
                            if length == 0.0:
                                self.assertEqual(sec.volume_mm3(length), 0.0)
                                self.assertEqual(sec.filament_mm(length), 0.0)
                            else:
                                self.assertTrue(close(sec.volume_mm3(length), v_ref))
                                self.assertTrue(close(sec.filament_mm(length), e_ref))
                            valid += 1
        # 2 models × 5 widths × 7 heights; the rounded model rejects h > w (0.40 > 0.30)
        self.assertEqual(invalid, 1)
        self.assertEqual(valid, (35 + 34) * 2 * 5)

    def test_rounded_never_exceeds_rectangle_and_is_positive(self):
        for w in WIDTHS:
            for h in HEIGHTS:
                if h > w:
                    continue
                rect = em.bead_area_mm2(em.RECTANGULAR_V1, w, h)
                rnd = em.bead_area_mm2(em.ROUNDED_RECTANGULAR_V1, w, h)
                self.assertGreater(rnd, 0.0)
                self.assertLessEqual(rnd, rect)
                # exact deficit (1 − π/4)·h² from the two removed corners
                self.assertTrue(close(rect - rnd, (1 - PI / 4) * Decimal(h) ** 2, 1e-12))

    def test_height_equal_width_is_a_disc(self):
        for w in WIDTHS:
            self.assertTrue(close(em.bead_area_mm2(em.ROUNDED_RECTANGULAR_V1, w, w),
                                  PI * Decimal(w) ** 2 / 4))

    def test_area_tends_to_zero_with_height(self):
        w = 0.4
        previous = math.inf
        for k in range(1, 12):
            h = w * 10.0 ** -k
            area = em.bead_area_mm2(em.ROUNDED_RECTANGULAR_V1, w, h)
            self.assertLess(area, previous)
            self.assertLessEqual(area, w * h)
            self.assertTrue(close(area / h, Decimal(w) - (1 - PI / 4) * Decimal(h), 1e-12))
            previous = area
        self.assertLess(previous, 1e-11)

    def test_linearity_inverse_square_and_volume_identity(self):
        for model in em.MODELS:
            a = em.CrossSection.make(model, 0.45, 0.2, 1.75)
            b = em.CrossSection.make(model, 0.45, 0.2, 2.85)
            for length in (1.0, 10.0, 100.0, 1000.0):
                self.assertTrue(close(a.volume_mm3(length), Decimal(a.volume_mm3(1.0)) * Decimal(length)))
                self.assertTrue(close(a.filament_mm(length) / b.filament_mm(length),
                                      (Decimal(2.85) / Decimal(1.75)) ** 2, 1e-13))
                self.assertTrue(close(a.filament_mm(length) * a.filament_area_mm2,
                                      a.volume_mm3(length), 1e-15))

    def test_splitting_a_segment_keeps_the_material(self):
        for model in em.MODELS:
            sec = em.CrossSection.make(model, 0.4, 0.25, 1.75)
            for total, pieces in ((1.0, 7), (100.0, 400), (1000.0, 4000)):
                parts = [total / pieces] * pieces
                split = math.fsum(sec.filament_mm(p) for p in parts)
                self.assertTrue(close(split, sec.filament_mm(math.fsum(parts)), 1e-13))

    def test_rectangular_reproduces_the_historical_formula_bitwise(self):
        for w in WIDTHS:
            for h in HEIGHTS:
                for d in DIAMETERS:
                    sec = em.CrossSection.make(em.RECTANGULAR_V1, w, h, d)
                    area = math.pi * (d / 2) ** 2
                    for length in (0.0, 0.1, 1.0, 3.7, 1000.0):
                        self.assertEqual(sec.filament_mm(length), length * w * h / area)

    def test_invalid_inputs_are_rejected(self):
        bad = (0.0, -0.1, math.nan, math.inf, -math.inf, True, '0.4', None)
        for value in bad:
            for args in ((value, 0.2, 1.75), (0.4, value, 1.75), (0.4, 0.2, value)):
                for model in em.MODELS:
                    with self.subTest(model=model, args=args), \
                            self.assertRaises(em.ExtrusionModelError):
                        em.CrossSection.make(model, *args)
        sec = em.CrossSection.make(em.ROUNDED_RECTANGULAR_V1, 0.4, 0.2, 1.75)
        for length in (-1.0, math.nan, math.inf, True):
            with self.assertRaises(em.ExtrusionModelError):
                sec.filament_mm(length)
        with self.assertRaises(em.ExtrusionModelError) as raised:
            em.CrossSection.make('ROUNDED_V0', 0.4, 0.2, 1.75)
        self.assertEqual(raised.exception.code, 'UNKNOWN_CROSS_SECTION_MODEL')

    def test_h_above_w_is_never_clamped(self):
        with self.assertRaises(em.ExtrusionModelError) as raised:
            em.bead_area_mm2(em.ROUNDED_RECTANGULAR_V1, 0.4, 0.41)
        self.assertEqual(raised.exception.diagnostics['height_mm'], 0.41)
        # The rectangle accepts h > w (explicit model choice, nothing implicit).
        self.assertEqual(em.bead_area_mm2(em.RECTANGULAR_V1, 0.4, 0.41), 0.4 * 0.41)
        # A rounding allowance from z coordinates admits h = w + allowance unchanged …
        allowance = em.z_rounding_allowance(100.0)
        h = 0.4 + allowance
        area = em.bead_area_mm2(em.ROUNDED_RECTANGULAR_V1, 0.4, h, allowance)
        self.assertEqual(area, h * (0.4 - h) + math.pi * h * h / 4.0)
        # … but nothing beyond it, and the allowance itself is bounded.
        with self.assertRaises(em.ExtrusionModelError):
            em.bead_area_mm2(em.ROUNDED_RECTANGULAR_V1, 0.4, math.nextafter(h, 1.0), allowance)
        with self.assertRaises(em.ExtrusionModelError):
            em.bead_area_mm2(em.ROUNDED_RECTANGULAR_V1, 0.4, 0.4, 1e-6)


class GeneratorIntegrationTests(unittest.TestCase):
    def test_default_is_rectangular_and_explicit_rectangular_is_identical(self):
        mesh = box()
        default = slicer.generate_planar_segments(mesh, layer_height=0.5, path_step_mm=1.0)
        explicit = slicer.generate_planar_segments(mesh, layer_height=0.5, path_step_mm=1.0,
                                                   cross_section_model='RECTANGULAR_V1')
        self.assertEqual(em.DEFAULT_MODEL, em.RECTANGULAR_V1)
        strip = lambda segs: [(s.kind, s.extrusion_model,
                               [(p.layer, p.x, p.y, p.z, p.nx, p.ny, p.nz, p.e, p.f)
                                for p in s.points]) for s in segs]
        self.assertEqual(strip(default), strip(explicit))

    def test_models_change_only_the_material(self):
        mesh = box(2.1)                                   # partial last layer 0.1 mm
        runs = {m: slicer.generate_planar_segments(mesh, layer_height=0.4, infill=40.0,
                                                    include_travel=True, path_step_mm=0.5,
                                                    cross_section_model=m,
                                                    return_alignment=True)
                for m in em.MODELS}
        (rect, meta_r), (rnd, meta_n) = runs[em.RECTANGULAR_V1], runs[em.ROUNDED_RECTANGULAR_V1]
        self.assertEqual(len(rect), len(rnd))
        layers = list(slicer._planar_layers(0.0, 2.1, 0.4))
        area_f = float(ref_filament_area(1.75))
        for a, b in zip(rect, rnd):
            self.assertEqual((a.kind, a.motion_type, a.extruding, a.layer_id, a.island_id),
                             (b.kind, b.motion_type, b.extruding, b.layer_id, b.island_id))
            self.assertEqual([(p.layer, p.x, p.y, p.z, p.nx, p.ny, p.nz, p.f) for p in a.points],
                             [(p.layer, p.x, p.y, p.z, p.nx, p.ny, p.nz, p.f) for p in b.points])
            if b.motion_type == 'TRAVEL':
                self.assertFalse(b.extruding)
                self.assertIsNone(b.extrusion_model)
                self.assertTrue(all(p.e == 0.0 for p in b.points))
                continue
            self.assertEqual(b.extrusion_model, em.ROUNDED_RECTANGULAR_V1)
            self.assertEqual(a.extrusion_model, em.RECTANGULAR_V1)
            h = layers[b.layer_id][1]
            length = math.fsum(math.dist((p.x, p.y, p.z), (q.x, q.y, q.z))
                               for p, q in zip(b.points, b.points[1:]))
            expected = float(ref_area('ROUNDED_RECTANGULAR_V1', 0.4, h)) * length / area_f
            self.assertAlmostEqual(b.points[-1].e - b.points[0].e, expected, delta=1e-9)
        self.assertAlmostEqual(layers[-1][1], 0.1, delta=1e-12)     # MATH-01 h_actual
        self.assertEqual(meta_n['extrusion']['cross_section_model'], em.ROUNDED_RECTANGULAR_V1)
        self.assertEqual(meta_n['extrusion']['kernel'], em.KERNEL_VERSION)
        # one cross-section per distinct thickness, not one per segment
        self.assertEqual(meta_n['extrusion']['distinct_cross_sections'], 2)
        self.assertGreater(meta_n['extrusion']['filament_calls'], 100)
        self.assertEqual(meta_r['extrusion']['cross_section_model'], em.RECTANGULAR_V1)

    def test_rounded_rejects_layers_thicker_than_the_strand(self):
        with self.assertRaises(em.ExtrusionModelError) as raised:
            slicer.generate_planar_segments(box(), layer_height=0.5, line_width=0.4,
                                            cross_section_model=em.ROUNDED_RECTANGULAR_V1)
        self.assertEqual(raised.exception.code, 'ROUNDED_HEIGHT_EXCEEDS_WIDTH')
        self.assertEqual(raised.exception.diagnostics['layer'], 0)
        with self.assertRaises(em.ExtrusionModelError):
            calibration.generate_mesh_raster_segments(
                box(), layer_height=0.5, line_width=0.4,
                cross_section_model=em.ROUNDED_RECTANGULAR_V1)
        with self.assertRaises(em.ExtrusionModelError):
            slicer.generate_planar_segments(box(), cross_section_model='ELLIPTIC')

    def test_raster_uses_the_same_kernel(self):
        mesh = box(2.0)
        rect = calibration.generate_mesh_raster_segments(mesh, layer_height=0.4, infill=30.0,
                                                         path_step_mm=0.5)
        rnd = calibration.generate_mesh_raster_segments(
            mesh, layer_height=0.4, infill=30.0, path_step_mm=0.5,
            cross_section_model=em.ROUNDED_RECTANGULAR_V1)
        ratio = float(ref_area('ROUNDED_RECTANGULAR_V1', 0.4, 0.4) / ref_area('RECTANGULAR_V1', 0.4, 0.4))
        for a, b in zip(rect, rnd):
            self.assertEqual([(p.x, p.y, p.z) for p in a.points], [(p.x, p.y, p.z) for p in b.points])
            if a.extruding:
                self.assertAlmostEqual((b.points[-1].e - b.points[0].e),
                                       (a.points[-1].e - a.points[0].e) * ratio, delta=1e-9)
        self.assertEqual({s.extrusion_model for s in rnd if s.extruding}, {em.ROUNDED_RECTANGULAR_V1})

    def test_csv_states_the_model(self):
        segments = slicer.generate_planar_segments(box(1.0), layer_height=0.25, include_travel=True,
                                                   cross_section_model=em.ROUNDED_RECTANGULAR_V1)
        with tempfile.TemporaryDirectory() as directory:
            filename = Path(directory) / 'out.csv'
            export_csv(segments, filename)
            with filename.open(newline='', encoding='utf-8') as stream:
                rows = list(csv.DictReader(stream))
        self.assertEqual({r['extrusion_model'] for r in rows if r['extruding'] == 'True'},
                         {em.ROUNDED_RECTANGULAR_V1})
        self.assertEqual({r['extrusion_model'] for r in rows if r['motion_type'] == 'TRAVEL'}, {''})


class ActiveExtrusionMathTests(unittest.TestCase):
    def test_active_extrusion_math(self):
        result = subprocess.run([sys.executable, '-E', '-B', __file__, '-v'],
                                cwd=SOURCE, capture_output=True, text=True, timeout=600)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


def load_tests(loader, _tests, _pattern):
    if __name__ != '__main__':
        return loader.loadTestsFromTestCase(ActiveExtrusionMathTests)
    return unittest.TestSuite(loader.loadTestsFromTestCase(case)
                              for case in (KernelMatrixTests, GeneratorIntegrationTests))


if __name__ == '__main__':
    unittest.main()
