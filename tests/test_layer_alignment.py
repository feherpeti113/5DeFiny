"""TASK-MATH-11: second-layer alignment (array scoring, exact stop, tool-axis fast path).

The oracle ``reference_align`` is the pre-M11 ``_align_second_layer`` copied literally
(PathPoint copies per candidate, ``max``), with the exhaustive reference coverage of
TASK-MATH-09 and the untouched per-point ``_triangle_tool_axis`` chain.
"""

import hashlib
import math
from pathlib import Path
import struct
import sys
import unittest
from dataclasses import replace

import numpy as np
import trimesh

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':
    sys.path.insert(0, str(SOURCE))
    from core import slicer
    from core.path import PathPoint, PathSegment
    from core.slicing import point_grid as pg

W = 0.4
SEED = 20261129


# ---------------------------------------------------------------- reference (pre-M11)
def ref_project(points, tilt_deg=0.0, rotation_deg=0.0):
    """Literal pre-M11 ``_project_bed_xy``."""
    if len(points) == 0:
        return np.empty((0, 2), dtype=float)
    xy = np.asarray([[point.x, point.y] for point in points], dtype=float)
    z = np.asarray([point.z for point in points], dtype=float)
    tilt = math.radians(float(tilt_deg))
    rotation = math.radians(float(rotation_deg))
    direction = np.array([math.cos(rotation), math.sin(rotation)], dtype=float)
    along = xy @ direction
    across = xy - along[:, None] * direction
    projected_along = along * math.cos(tilt) + z * math.sin(tilt)
    return across + projected_along[:, None] * direction


def ref_tool_axes(slicer, segments, tool_tilt_deg, orientation_layers):
    """Literal pre-M11 ``_apply_triangle_tool_axes`` (per-point reference chain)."""
    orientation_layers = frozenset(int(layer) for layer in orientation_layers)
    result, last_azimuth = [], 0.0
    for segment in segments:
        points = list(segment.points)
        if segment.points and segment.points[0].layer in orientation_layers:
            updated = []
            for index, point in enumerate(points):
                normal, last_azimuth = slicer._triangle_tool_axis(
                    points, index, last_azimuth, tool_tilt_deg)
                updated.append(replace(point, nx=float(normal[0]), ny=float(normal[1]),
                                       nz=float(normal[2])))
            points = updated
        result.append(segment.with_points(points))
    return result


def reference_align(slicer, pg, segments, line_width, bed_tilt_deg=0.0,
                    bed_rotation_deg=0.0, tool_tilt_deg=None, orientation_layers=None):
    """Pre-M11 algorithm; returns (segments, alignment, all candidate scores)."""
    if tool_tilt_deg is None:
        tool_tilt_deg = slicer.FIXED_TOOL_TILT_DEG
    if orientation_layers is None:
        orientation_layers = slicer.DEFAULT_ORIENTATION_LAYERS
    orientation_layers = tuple(sorted({int(layer) for layer in orientation_layers}))
    previous = slicer._segment_points(segments, 0)
    current = slicer._segment_points(segments, 1)
    if not previous or not current:
        return segments, {
            'overlap': 0.0, 'original_overlap': 0.0, 'shift': (0.0, 0.0),
            'minimum': slicer.MIN_LAYER_OVERLAP, 'bed_tilt_deg': float(bed_tilt_deg),
            'bed_rotation_deg': float(bed_rotation_deg),
            'tool_tilt_deg': float(tool_tilt_deg),
            'orientation_layers': orientation_layers}, []
    cover = pg.coverage_exhaustive
    support_radius = max(line_width, 1e-6)
    previous_xy = ref_project(previous, bed_tilt_deg, bed_rotation_deg)
    current_xy = ref_project(current, bed_tilt_deg, bed_rotation_deg)
    original_overlap = cover(current_xy, previous_xy, support_radius)
    previous_center = np.mean([[p.x, p.y] for p in previous], axis=0)
    current_center = np.mean([[p.x, p.y] for p in current], axis=0)
    center_shift = previous_center - current_center
    shift_length = float(np.linalg.norm(center_shift))
    if shift_length > slicer.MAX_LAYER_SHIFT:
        center_shift *= slicer.MAX_LAYER_SHIFT / shift_length
    limit = slicer.MAX_LAYER_SHIFT
    candidates = [np.array([0.0, 0.0]), center_shift]
    for x in np.linspace(-limit, limit, 9):
        for y in np.linspace(-limit, limit, 9):
            candidate = np.array([x, y], dtype=float)
            if np.linalg.norm(candidate) <= limit + 1e-9:
                candidates.append(candidate)
    scores = [cover(ref_project([replace(p, x=p.x + s[0], y=p.y + s[1]) for p in current],
                                bed_tilt_deg, bed_rotation_deg), previous_xy, support_radius)
              for s in candidates]
    best = max(range(len(candidates)), key=scores.__getitem__)     # first maximum
    best_shift = candidates[best]
    adjusted = [replace(p, x=p.x + best_shift[0], y=p.y + best_shift[1]) for p in current]
    overlap = cover(ref_project(adjusted, bed_tilt_deg, bed_rotation_deg), previous_xy,
                    support_radius)
    result = []
    for segment in segments:
        points = [replace(p, x=p.x + best_shift[0], y=p.y + best_shift[1])
                  if p.layer == 1 else p for p in segment.points]
        result.append(segment.with_points(points))
    result = ref_tool_axes(slicer, result, tool_tilt_deg, orientation_layers)
    return result, {
        'overlap': overlap, 'original_overlap': original_overlap,
        'shift': (float(best_shift[0]), float(best_shift[1])),
        'minimum': slicer.MIN_LAYER_OVERLAP, 'bed_tilt_deg': float(bed_tilt_deg),
        'bed_rotation_deg': float(bed_rotation_deg), 'tool_tilt_deg': float(tool_tilt_deg),
        'orientation_layers': orientation_layers}, scores


def digest(segments):
    """Values bitwise (incl. -0.0) and Python types of every PathPoint field."""
    h = hashlib.sha256()
    for s in segments:
        h.update(repr((s.kind, s.segment_id, s.island_id, s.layer_id, s.motion_type,
                       s.extruding, s.extrusion_model)).encode())
        for p in s.points:
            values = (p.x, p.y, p.z, p.nx, p.ny, p.nz, p.e, p.f)
            h.update(struct.pack('<q8d', p.layer, *values))
            h.update(','.join(type(v).__name__ for v in values).encode())
    return h.hexdigest()


# ---------------------------------------------------------------- fixtures
def stacked(offset=(0.0, 0.0), size=10.0, h=0.5):
    """Two equal boxes, the upper one (layer 1) displaced by ``offset``."""
    a = trimesh.creation.box((size, size, h))
    a.apply_translation((0, 0, h / 2))
    b = trimesh.creation.box((size, size, h))
    b.apply_translation((offset[0], offset[1], 1.5 * h))
    return trimesh.util.concatenate([a, b])


def ring_pair(sections=600, r0=10.0, r1=10.6, h=0.5):
    """Dense layer-0 ring under a wider layer-1 ring: no candidate reaches 1.0."""
    a = trimesh.creation.cylinder(radius=r0, height=h, sections=sections)
    a.apply_translation((0, 0, h / 2))
    b = trimesh.creation.cylinder(radius=r1, height=h, sections=sections)
    b.apply_translation((0, 0, 1.5 * h))
    return trimesh.util.concatenate([a, b])


def hole_island():
    sys.path.insert(0, str(ROOT / 'tests'))
    from test_perimeter_offset import frame_mesh
    island = trimesh.creation.box((2, 2, 1.0))
    island.apply_translation((10, 10, 0.5))
    return trimesh.util.concatenate([frame_mesh(), island])


def capture(slicer, mesh, **kw):
    """Slice; return the segments handed to ``_align_second_layer`` and the output."""
    box = {}
    original = slicer._align_second_layer

    def spy(segments, *args, **kwargs):
        box['call'] = (segments, args, kwargs)
        return original(segments, *args, **kwargs)
    slicer._align_second_layer = spy
    if hasattr(slicer, 'ALIGNMENT_LEGACY_VERTEX_SHIFT'):   # TASK-MATH-11B: legacy explicit
        kw.setdefault('alignment_policy', slicer.ALIGNMENT_LEGACY_VERTEX_SHIFT)
    try:
        out = slicer.generate_planar_segments(mesh, line_width=W, path_step_mm=5.0,
                                              return_alignment=True, **kw)
    finally:
        slicer._align_second_layer = original
    return box['call'], out


def points_segment(PathPoint, PathSegment, layer, xy, z):
    return PathSegment('external_perimeter',
                       tuple(PathPoint(layer, float(x), float(y), float(z)) for x, y in xy),
                       island_id=0, layer_id=layer, extruding=True)


class KernelTest(unittest.TestCase):
    def assert_same(self, segments, **kw):
        got, got_al = slicer._align_second_layer(segments, W, **kw)
        ref, ref_al, scores = reference_align(slicer, pg, segments, W, **kw)
        self.assertEqual(digest(got), digest(ref))
        self.assertEqual(repr(got_al), repr(ref_al))
        return got_al, scores

    def layers(self, xy0, xy1, z1=0.5):
        return [points_segment(PathPoint, PathSegment, 0, xy0, 0.0),
                points_segment(PathPoint, PathSegment, 1, xy1, z1)]

    def test_tool_axes_fast_path_bitwise(self):
        rng = np.random.default_rng(SEED)
        lengths = [1, 2, 3, 4, 5, 6, 7, 8, 13, 40, 2100]        # 2100 > one chunk
        for n in lengths:
            for kind in ('random', 'collinear', 'duplicates', 'circle'):
                if kind == 'random':
                    xyz = rng.normal(size=(n, 3)) * [5, 5, 0.01]
                elif kind == 'collinear':
                    xyz = np.column_stack([np.linspace(0, 1, n), 2 * np.linspace(0, 1, n),
                                           np.zeros(n)])
                elif kind == 'duplicates':
                    xyz = np.repeat(rng.normal(size=((n + 2) // 3, 3)), 3, axis=0)[:n]
                else:
                    t = np.linspace(0, 2 * np.pi, n)
                    xyz = np.column_stack([10 * np.cos(t), 10 * np.sin(t), np.zeros(n)])
                pts = [PathPoint(1, *map(float, p)) for p in xyz]
                for tilt, last in ((5.0, 0.0), (20.0, 1.25)):
                    ref, azimuth = [], last
                    for index in range(n):
                        normal, azimuth = slicer._triangle_tool_axis(pts, index, azimuth, tilt)
                        ref.append(tuple(float(v) for v in normal))
                    got, got_az = slicer._segment_tool_axes(pts, last, tilt)
                    self.assertEqual(struct.pack(f'<{3 * n}d', *sum(got, ())),
                                     struct.pack(f'<{3 * n}d', *sum(ref, ())), (n, kind))
                    self.assertEqual(struct.pack('<d', got_az), struct.pack('<d', azimuth))

    def test_apply_tool_axes_chain_across_segments(self):
        rng = np.random.default_rng(SEED + 1)
        segments = []
        for layer, n in ((1, 9), (1, 2), (0, 7), (1, 1), (2, 12), (1, 30)):
            xyz = rng.normal(size=(n, 3))
            segments.append(PathSegment('external_perimeter' if n > 2 else 'infill',
                                        tuple(PathPoint(layer, *map(float, p)) for p in xyz),
                                        layer_id=layer))
        for layers in ((1,), (1, 2), ()):
            got = slicer._apply_triangle_tool_axes(segments, 5.0, orientation_layers=layers)
            ref = ref_tool_axes(slicer, segments, 5.0, layers)
            self.assertEqual(digest(got), digest(ref), layers)

    def test_perfect_overlap_stops_at_zero_shift(self):
        ring = [(10 * math.cos(t), 10 * math.sin(t)) for t in np.linspace(0, 6, 40)]
        segments = self.layers(ring, ring)
        al, scores = self.assert_same(segments)
        self.assertEqual((al['shift'], al['overlap'], al['original_overlap']),
                         ((0.0, 0.0), 1.0, 1.0))
        scorer = slicer._ShiftScorer(slicer._segment_points(segments, 1),
                                     slicer._project_bed_xy(slicer._segment_points(segments, 0)),
                                     W, 0.0, 0.0)
        candidates = slicer._second_layer_shift_candidates(
            slicer._segment_points(segments, 0), slicer._segment_points(segments, 1))
        self.assertEqual(len(candidates), 51)
        self.assertEqual(slicer._best_shift(candidates, scorer), (0, 1.0))
        self.assertEqual(scorer.evaluated, 1)                   # exact stop at the bound

    def test_equal_score_tie_keeps_first_candidate(self):
        for support in ([(-1, 0), (1, 0)], [(1, 0), (-1, 0)]):
            al, scores = self.assert_same(self.layers(support, [(0, 0), (10, 10)]))
            self.assertEqual(al['shift'], (-1.0, 0.0))
            self.assertEqual(al['overlap'], 0.5)
            self.assertEqual(scores.count(0.5), 2)              # (−1, 0) and (1, 0) tie

    def test_no_overlap_all_zero_keeps_zero_shift(self):
        al, scores = self.assert_same(self.layers([(0, 0), (1, 0)], [(20, 0), (21, 0)]))
        self.assertEqual((al['shift'], al['overlap']), ((0.0, 0.0), 0.0))
        self.assertEqual(set(scores), {0.0})

    def test_best_shift_equals_max(self):
        class Scripted:
            def __init__(self, scores):
                self.scores, self.evaluated = scores, 0

            def score(self, _shift):
                self.evaluated += 1
                return self.scores[self.evaluated - 1]

        rng = np.random.default_rng(SEED + 2)
        cases = [[0.2, 1.0, 1.0, 0.5], [0.3, 0.9, 0.9], [0.0] * 5, [1.0, 1.0]]
        cases += [list(rng.integers(0, 4, size=rng.integers(1, 9)) / 3) for _ in range(200)]
        for scores in cases:
            scorer = Scripted(scores)
            index, best = slicer._best_shift([None] * len(scores), scorer)
            expected = max(range(len(scores)), key=scores.__getitem__)
            self.assertEqual((index, best), (expected, scores[expected]))
            stop = scores.index(1.0) + 1 if 1.0 in scores else len(scores)
            self.assertEqual(scorer.evaluated, stop)

    def test_empty_and_sparse_support(self):
        lone = [points_segment(PathPoint, PathSegment, 0, [(0, 0), (1, 0)], 0.0)]
        got, al = slicer._align_second_layer(lone, W)
        self.assertIs(got, lone)                                # disabled path untouched
        self.assertEqual(repr(al), repr(reference_align(slicer, pg, lone, W)[1]))
        al, _ = self.assert_same(self.layers([(0.3, 0.1)], [(0, 0), (1.9, 0.1), (5, 5)]))
        self.assertEqual(al['overlap'], 1 / 3)

    def test_random_clouds_match_reference(self):
        rng = np.random.default_rng(SEED + 3)
        for case in range(10):
            n0, n1 = (200, 190) if case % 2 else (rng.integers(3, 40), rng.integers(3, 40))
            xy0 = rng.uniform(-8, 8, size=(n0, 2))
            xy1 = xy0[rng.integers(0, n0, size=n1)] + rng.normal(0, 0.6, size=(n1, 2)) \
                + rng.uniform(-1.5, 1.5, size=2)
            kw = {'bed_tilt_deg': float(rng.uniform(0, 45)),
                  'bed_rotation_deg': float(rng.uniform(-180, 180))} if case % 3 else {}
            self.assert_same(self.layers(xy0, xy1, z1=float(rng.uniform(0.1, 1.0))), **kw)

    def test_one_support_index_per_call(self):
        built = []
        original = slicer._point_grid.SupportGrid

        class Counting(original):
            def __init__(self, *args, **kw):
                built.append(1)
                super().__init__(*args, **kw)
        rng = np.random.default_rng(SEED + 4)
        slicer._point_grid.SupportGrid = Counting
        try:
            for trial in range(2):                            # no index survives a call
                xy0 = rng.uniform(-8, 8, size=(220, 2))
                xy1 = rng.uniform(-8, 8, size=(220, 2)) + 30   # far: no early stop
                built.clear()
                al, scores = self.assert_same(self.layers(xy0, xy1))
                self.assertGreaterEqual(220 * 220, pg.GRID_MIN_PAIRS)
                self.assertEqual(len(built), 1)
                self.assertEqual(len(scores), 51)
        finally:
            slicer._point_grid.SupportGrid = original

    def test_inset_shift_audit(self):
        self.assertEqual(slicer._inset_shift_audit((0.0, 0.0), 0.2)['status'],
                         'INSET_PRESERVED')
        audit = slicer._inset_shift_audit((-0.6, 0.8), 0.2)
        self.assertEqual(audit['status'], 'INSET_NOT_GUARANTEED')
        self.assertAlmostEqual(audit['centreline_inset_lower_bound_mm'], -0.8, places=15)


class SlicerFixtureTest(unittest.TestCase):
    """Real slicer runs: captured pre-alignment segments, oracle, post-alignment geometry."""

    def run_case(self, mesh, h, **kw):
        (segments, args, kwargs), (out, al) = capture(slicer, mesh, layer_height=h, **kw)
        got, got_al = slicer._align_second_layer(segments, *args, **kwargs)
        ref, ref_al, scores = reference_align(slicer, pg, segments, *args, **kwargs)
        self.assertEqual(digest(got), digest(ref))
        self.assertEqual(repr(got_al), repr(ref_al))
        self.assertEqual(al['shift'], ref_al['shift'])
        before = [p for s in segments for p in s.points if p.layer == 1]
        after = [p for s in got for p in s.points if p.layer == 1]
        sx, sy = ref_al['shift']
        self.assertTrue(all(b.x + sx == a.x and b.y + sy == a.y and b.z == a.z and b.e == a.e
                            for b, a in zip(before, after)))      # pure translation, same E
        for s in out:
            if not s.extruding:
                self.assertEqual({p.e for p in s.points}, {0.0} if s.kind == 'travel'
                                 else {s.points[0].e})
        return got_al, al, scores, out

    def test_known_displacement_both_modes(self):
        for mode in slicer.PERIMETER_PLACEMENTS:
            got_al, al, scores, out = self.run_case(stacked((1.0, 0.0)), 0.5,
                                                    perimeter_placement=mode,
                                                    include_travel=True)
            self.assertEqual(got_al['overlap'], 1.0)
            self.assertLessEqual(math.dist(al['shift'], (-1.0, 0.0)), W)
            if mode == slicer.PERIMETER_HALF_WIDTH_INSET:
                audit = al['perimeter']['second_layer_shift']
                norm = math.hypot(*al['shift'])
                self.assertEqual(audit['status'], 'INSET_NOT_GUARANTEED')
                self.assertEqual(audit['centreline_inset_lower_bound_mm'], 0.2 - norm)
                xs = [p.x for s in out if s.kind == 'external_perimeter' and s.layer_id == 1
                      for p in s.points]
                inset = min(min(xs) - (-4.0), 6.0 - max(xs))   # layer-1 material x ∈ [−4, 6]
                self.assertGreaterEqual(inset, 0.2 - norm - 1e-12)
                self.assertLess(inset, 0.0)                    # real conflict, reported
            else:
                self.assertNotIn('perimeter', al)

    def test_no_overlap_and_cap(self):
        got_al, al, scores, _ = self.run_case(stacked((15.0, 0.0)), 0.5)
        self.assertEqual((got_al['shift'], got_al['overlap'], set(scores)),
                         ((0.0, 0.0), 0.0, {0.0}))
        got_al, al, scores, _ = self.run_case(stacked((2.2, 0.0)), 0.5)
        self.assertEqual(scores.index(max(scores)), 1)          # capped centre shift wins
        self.assertLessEqual(math.hypot(*got_al['shift']), slicer.MAX_LAYER_SHIFT + 1e-12)

    def test_tilted_bed_frame(self):
        tilt = math.degrees(math.atan(0.5))
        for rotation, expected in ((0.0, (-0.5, 0.0)), (90.0, (0.0, -0.5))):
            got_al, *_ = self.run_case(stacked(h=1.0), 1.0, bed_tilt_deg=tilt,
                                       bed_rotation_deg=rotation)
            self.assertEqual(got_al['shift'], expected)
            self.assertEqual(got_al['overlap'], 1.0)
            self.assertLess(got_al['original_overlap'], 1.0)

    def test_hole_island_both_modes(self):
        # Known objective limitation (kept, not repaired): the score counts raw contour
        # vertices; the side-face diagonal crossings move between layers, so on this
        # vertical prism the centre shift (0, −5/27) wins in BOUNDARY_V0. The inset rings
        # have no collinear vertices: zero shift there.
        for mode in slicer.PERIMETER_PLACEMENTS:
            got_al, al, scores, _ = self.run_case(hole_island(), 0.5, perimeter_placement=mode)
            if mode == slicer.PERIMETER_HALF_WIDTH_INSET:
                self.assertEqual(got_al['shift'], (0.0, 0.0))
                self.assertEqual(al['perimeter']['second_layer_shift']['status'],
                                 'INSET_PRESERVED')
            else:
                self.assertEqual(scores.index(max(scores)), 1)
                self.assertEqual(got_al['shift'][0], 0.0)
                self.assertAlmostEqual(got_al['shift'][1], -5 / 27, places=12)

    def test_dense_grid_case_and_single_layer(self):
        got_al, al, scores, _ = self.run_case(ring_pair(), 0.5)
        self.assertEqual(len(scores), 51)
        self.assertLess(max(scores), 1.0)                      # all 51 evaluated
        mesh = trimesh.creation.box((10, 10, 1.0))
        (segments, args, kwargs), (out, al) = capture(slicer, mesh, layer_height=1.0)
        got, got_al = slicer._align_second_layer(segments, *args, **kwargs)
        self.assertIs(got, segments)
        self.assertEqual(got_al['shift'], (0.0, 0.0))

    def test_invalid_inputs_unchanged(self):
        mesh = trimesh.creation.box((4, 4, 1.0))
        for kw in ({'bed_tilt_deg': 46.0}, {'bed_rotation_deg': math.nan},
                   {'tool_tilt_deg': -1.0}):
            with self.assertRaises(ValueError):
                slicer.generate_planar_segments(mesh, layer_height=0.5, **kw)
        with self.assertRaises(ValueError):
            slicer.measure_layer_overlap([], line_width=0.0)


CHILD_CASES = ('KernelTest', 'SlicerFixtureTest')


class ActiveLayerAlignmentTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_layer_alignment(self):
        cp.verify_child(self, __file__, timeout=900)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveLayerAlignmentTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveLayerAlignmentTests, CHILD_CASES)
